"""Materialized Analyst View 的**契約**：一份 artifact 長什麼樣、什麼時候算 stale、什麼時候 fail closed。

## 產品 invariant（本層是它的可執行形式）

> **LLM changes cognition; APP reads cognition.**

`AlphaInvestmentView`（canonical read model）與 `AnalystView`（消費者投影）都是**組裝**出來的：
它們會讀 Neo4j、Engine C SQLite、三本 private ledger，跑 fundamental／valuation／implied-return／
refresh 四個模型。實測一次約 4.2 秒。**那不是一條 HTTP request 該做的事**——不只是慢，而是
「點一下就重跑一次研究」讓 request path 有能力改變（或看起來改變）系統對一家公司的認知。

所以：**materialize 與 serve 是兩條不同的責任鏈**。

```
authority（圖／Engine C／ledger）
      ↓  python -m webapp materialize   ← 唯一會跑模型的地方
AlphaInvestmentView → AnalystView → MaterializedArtifact（JSON 檔）
      ↓  python -m webapp serve         ← 只做 read + parse + validate
HTTP GET
```

## 四條硬要求

1. **artifact 不是 authority。** 它是 derived cache：刪掉它不會失去任何真相，重跑
   materialize 就會回來。它**不得**被任何人當成資料來源回寫。
2. **atomic write。** 先寫 `<name>.tmp-<pid>` 再 `os.replace`——半份 JSON 永遠不會被讀到。
3. **malformed／partial 一律 fail closed。** 解析失敗、schema_version 不符、digest 對不上、
   必要欄位缺席 → `ArtifactUnavailable`，**不回半份、不即時重建**。
   「讀不到」與「這檔沒有研究結論」是兩件事，不得同形（L12）。
4. **stale 是狀態不是錯誤。** 過期的 artifact 照樣回，但明確標成 stale ＋ 年齡；
   **request path 絕不因為 stale 就重建**——那正是「點一下就重跑研究」的後門。
"""
from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Mapping

#: artifact 的 schema 版本。**讀取端硬性比對**：版本不符 ＝ fail closed，不嘗試相容。
#: 相容性靠重跑 materialize 取得，而那是廉價且可重建的（L10：拿得回來的東西不背相容包袱）。
ARTIFACT_SCHEMA_VERSION = "stockbot-app/analyst-view/1"

#: 一份 artifact 的必要欄位。缺任何一個都是 partial write 或版本漂移 → fail closed。
REQUIRED_FIELDS: tuple[str, ...] = (
    "schema_version", "analyst_view_schema_version", "source_schema_version",
    "ticker", "company_id", "company_label", "generated_at", "as_of", "point_in_time_mode",
    "research_context_digest", "freshness_identity", "content_digest",
    "readiness", "refresh", "overview", "view", "materializer",
)

#: **state artifact**（跨標的的單一 JSON，不是 per-ticker）的 kind → schema 版本。
#: 這是**封閉字彙**：新 kind 必須先在這裡登記，store 才認得（`STATE_KINDS` 由此導出，
#: 不另抄一份）。
#: ⚠ 2026-09-22（Phase 0 Step 0a.2）：`basket`（籃子 filter／首選）與 `multi_year`（要幾倍）
#: 兩個 kind 退役，9 → 7（ROADMAP Phase 0／G1、G3）。**de-register 就是「入口移除」**：
#: store 從此拒收這兩種，`webapp status` 也不再列它們。產生它們的模組（`webapp/basket.py`、
#: `briefing/multi_year.py`）留到 0b 才刪——先斷 import，再刪模組。
#: 磁碟上既有的兩份 artifact 不刪（`library/private/` 是 ignored derived cache，plan 不碰它），
#: 只是從今天起沒有人讀得到它們。
#: ⚠ 2026-09-23（Phase 0 Step 0b.3）：`ranking`（跨標的瓶頸排序：首選、兩份序、產業分組）→ `structure_table`
#: （逐邊結構事實，不排序、不設門檻、沒有名次）。kind 數不變，仍是 7；磁碟上的 `ranking.json` 同上處置。
#: ⚠ 2026-09-26（Phase 2 Step 2.6）：`coverage`（覆蓋掃描＋重複節點候選）→ `graph_walk`（走圖九型問句；
#: 沒人供應／建模待補／重複節點成為第 7–9 型）。kind 數不變，仍是 7；磁碟上的 `coverage.json` 同上處置。
#: 2026-09-29（Phase 3 Step 3.6）：新增 `candidates`（候選狀態板：五組＋附組、三題與四盞燈 rollup）→ 8。
#: 它接手的是 Phase 0 退役的籃子頁留下的位置，但**不是**把 `basket` 改名回來：沒有 filter 分數、沒有首選。
STATE_SCHEMA_VERSIONS: dict[str, str] = {
    "structure_table": "stockbot-app/structure_table/1",
    "beta": "stockbot-app/beta/1",
    # /2（2026-10-01 Phase 4 Step 4.4c）：多一段 `layer_stats`（層計數器 ①②③）。
    "graph_walk": "stockbot-app/graph_walk/2",
    # ⚠ 2026-12-06（Phase 9A Step 9A.3）：`watches`（2.33 MB APP 孤兒快取；前端已於 10-28 併進首頁不再消費）退役。
    # 真實等待帳本 `library/leads/event_watches.json` 100% 保留不動，只停掉未消費的 derived cache。
    # /2（2026-10-02 Phase 5 Step 5.2）：多 `lanes`（live／paper／history）、`theme_cohort`、`price_budget`；`rows` 仍是 history。
    # /3（2026-10-06 多主題等權組 S1）：`theme_cohort` 改成 `{mode, cohorts: [...], absence}`；每一列只跟自己所屬的組比，
    # 非組員列帶 `theme_cohort_absence`，lane 摘要的 `theme_cohort_excess.absent` 依缺席種類逐檔列名。
    "positions": "stockbot-app/positions/3",
    # /2（2026-10-02 Phase 5 Step 5.4）：多 `predictions`（圖預測對錯表）。
    "structure_readings": "stockbot-app/structure_readings/2",
    # ⚠ 2026-12-06（Phase 9A Step 9A.3）：舊 `account_scorecard`（每日抓 200 檔價、濾掉 95% 技術貼文、bonus 零接線）退役；
    # 2026-12-12 由下面的 `discovery_map`（Phase 9D Step 9D.3）接手——不抓價、不排名。
    # /2（2026-10-30 等回落的價格叫醒＋缺 X 三分法）：列多 `pulled_back`／`missing_kind`／`document_requests`，counts 多
    # `priced_wait_pulled_back`、`priced_wait_unknown`、`missing_asked`、`missing_fetchable_unasked`、`missing_unclassified`，
    # 板多 `document_requests_check`，清單多 `kind=pulled_back`。
    # /3（2026-11-01 邊緣門檻的遲滯＋在門檻上計數器）：列多 `edge_pending`、`edge.on_threshold`／`edge.prior`，counts 多
    # `not_edge_pending`、`on_threshold`，板多 `on_threshold[]`、`on_threshold_band`。
    # /4（2026-11-01 只差已定價；failure log #123）：等回落列多 `open_gaps`（假設改宣告可開時前提逐項的失效理由，
    # 空＝只差已定價），counts 多 `priced_wait_priced_only`、`priced_wait_priced_only_unknown`。
    # /5（2026-11-01 等回落的重開條件；failure log #124）：等回落列多 `reopen`（現況與一句 line）、`reopen_missing`、
    # `wake_by`（reopen｜pulled_back）；counts 多 `priced_wait_reopen_met`／`_reopen_unknown`／`_no_reopen`／
    # `_reopen_not_computed`；清單多 `kind=reopen_met`、`kind=no_reopen`；寫了可比對重開條件的列不再出 `kind=pulled_back`。
    # /6（2026-11-03 敘事 stale ②④）：列多 `rewrite_reading_changes`／`reading_change_unchecked`，清單多
    # `kind=reading_kind`／`supply_count`，板多 `reading_change_check`。
    # /7（2026-11-03 盲點修法第 18＋16 條：可開分起始與加碼兩道門）：`groups` 少 `priced_wait`（舊的等回落讀成可開）；列少
    # `pulled_back`／`open_gaps`／`reopen`／`reopen_missing`／`wake_by`，多 `declared_retired`（當時寫的退役字）、
    # `addon_unchecked`（深挖清單還沒查的項目）；counts 少 `priced_wait_*`、多 `addon_unchecked`；清單少
    # `kind=pulled_back`／`reopen_met`／`no_reopen`。舊 /6 的形狀照它讀不對，所以升版（舊 artifact 讀成不可用，重跑 materialize）。
    # /8（2026-11-03 盲點修法第 10 條②：逾期型反證）：列多 `deadline_disproof`（這一版敘事標 deadline 的反證條數；沒有 v2 敘事＝null），
    # counts 多 `no_deadline`（可開與已持有裡一條都沒有的檔數；持股讀不到＝null）。
    # 2026-11-04（第 18＋16 條 R2）：列多 `declared_retired_label`（退役宣告值的中文，畫面印「敘事宣告」用）——加法欄、不升版：
    # 舊 /8 artifact 沒有它時畫面退回印 `declared_retired` 原字，不會印成讀法。
    # 2026-11-10（何時格的裁決點已過；failure log #150）：列多 `checkpoint_passed`、counts 多 `checkpoint_passed`、
    # 清單多 `kind=checkpoint`、板多 `checkpoint_check`——加法欄、不升版：讀的一方（⑤）把沒有這一格讀成「沒核（舊板）」。
    # 2026-12-03（組變了；failure log #164 第 3 次）：列多 `cohort_changed`、counts 多 `cohort_changed`、清單多 `kind=cohort`、
    # 板多 `cohort_check`——加法欄、不升版：讀的一方（⑤）把沒有這一格讀成「沒算（舊板）」。
    # /9（2026-12-09 Phase 9C 修訂 A10：起始門機械化）：起始門每一檔有 v2 敘事的都驗——列多 `start_gate`（四項過不過）、
    # `gate_blocked_at`（沒過的那幾項短標）、`pass_basis`（不要的理由指到哪裡；空＝舊紀錄沒指）；附組多 `gate_blocked`
    # （敘事說不要、門沒過——**`groups.pass` 從此不含它們**）；counts 多 `gate_blocked`、`pass_no_basis`。
    # 「不要」那一組的意思變了，舊 /8 照新讀法會把門沒過的檔數成不要、不可開數成 0（L12），所以升版。
    # /10（2026-12-09 Phase 9C 修訂 A11：分軌）：起始門第一項從「會死嗎」換成「分軌」、四項改名（`start_gate.items` 的鍵與短標變了）；
    # 列多 `track`／`track_label`／`track_basis`（分軌與依據）與 `rule_gaps`（照現行規則寫的嗎；空＝現行）；counts 多 `rule_current`。
    # 舊 /9 的 `will_it_die` 項照新讀法會被當成不認得的項（L12），所以升版。
    # /11（2026-12-09 Phase 9C 修訂 A11：照顧得來的才上頁）：列（含 `no_narrative`）多 `page_gaps`（做完還差哪幾樣，
    # `alpha.candidates.page_gaps`；空＝做完、才有個股頁）與 `light`（名單上的燈與字，`list_light`）；板多 `names`
    # （代號 → 名單上印的名字）、`list_lights`、`page_gap_labels`；counts 多 `done`。首頁名單只讀這一份——舊 /10 沒有燈，
    # 照新讀法會整份落成「沒做深」（L12），所以升版、讀到舊板就說讀不到。
    "candidates": "stockbot-app/candidates/11",
    # 2026-10-07（個股頁 plan S4b）：層說明的純文字閱讀頁——ledger 全文、出處與文件自宣告、每條主張的 watch 狀態、
    # 哪幾頁連過來 → 9。不做版面與示意圖（S5）。
    "layer_notes": "stockbot-app/layer_notes/1",
    # 2026-10-07（使用者指示：心跳太雜）：「每日」頁——Discord 那一則（短版）照抄 daily ⑱ 寫的檔 → 10。
    # 完整心跳五段不進 APP（同日使用者：「不需要給我看的…拿掉」），留在 heartbeat 目錄給互動 session。
    "daily": "stockbot-app/daily/2",
    # 2026-12-09（Phase 9C Step 9C.4；plan §0.2）：首頁最上面的大買家健康度條——需求錨序列各自最新一季的值、年增、可知日與
    # 缺哪一家（`webapp.buyer_health`；照抄 `alpha.providers.demand_anchor.anchor_context`）。只印不判、不亮燈。
    "buyer_health": "stockbot-app/buyer_health/1",
    # 2026-12-12（Phase 9D Step 9D.3）：成績單頁「誰在指路」——來源人 × 層的發現地圖（`engine_b.discovery_map`）與
    # 「最早提到它的管道」小表（`webapp.discovery_map`）。純導出、不取價、不排名 → 10。
    "discovery_map": "stockbot-app/discovery_map/1",
}
STATE_KINDS: tuple[str, ...] = tuple(STATE_SCHEMA_VERSIONS)

#: state artifact 的必要欄位。內容欄位（rows／sectors…）由各 kind 自己定義；這裡只鎖
#: 「每一份都答得出：是哪一種、何時生成、什麼視角、誰是 authority、有沒有被改過」。
STATE_REQUIRED_FIELDS: tuple[str, ...] = (
    "schema_version", "kind", "generated_at", "as_of", "point_in_time",
    "authority", "freshness_identity", "content_digest", "materializer",
)

#: 預設新鮮度上限（小時）。可用 `STOCKBOT_APP_MAX_AGE_HOURS` 覆寫。
#: ⚠ 這是**呈現用的年齡門檻**，不是資料正確性的判準——真正的「什麼變了」由 refresh 引擎
#: 在 materialize 當下算好並寫進 artifact（`refresh.overall`）。年齡只回答「這份快照多舊」。
DEFAULT_MAX_AGE_HOURS = 24.0

FRESH = "fresh"
STALE = "stale"


class ArtifactUnavailable(RuntimeError):
    """artifact 讀不到／不完整／版本不符。**這不是「這檔沒有研究結論」**，兩者不得同形。"""

    def __init__(self, ticker: str, reason: str) -> None:
        super().__init__(f"{ticker}: {reason}")
        self.ticker = ticker
        # state artifact 的主詞是 kind 不是 ticker；兩個名字指同一個值。
        self.subject = ticker
        self.reason = reason


def canonical_digest(payload: Mapping[str, Any]) -> str:
    """對 artifact 內容算 SHA-256（排除 `content_digest` 自己）。partial write 與人手改檔都會被抓到。"""
    body = {k: v for k, v in payload.items() if k != "content_digest"}
    text = json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def freshness_identity(*, ticker: str, as_of: str | None, point_in_time_mode: str,
                       research_context_digest: str | None, source_schema_version: str,
                       readiness_state: str, refresh_overall: str) -> str:
    """**這份 artifact 是在什麼認知狀態下產生的**——一個可比對的身分。

    兩次 materialize 若 identity 相同，代表 point-in-time 視角、研究 context digest、read model
    版本、readiness 與 refresh 整體狀態都沒變。它**不是** content digest：內容可能因現價變動而
    改變，但認知狀態沒變。分開兩個 digest 是刻意的——「價格動了」與「我們的判斷該重看了」
    是兩件事，共用一個訊號就會讓其中一件永遠讀不出來（L12）。
    """
    text = json.dumps({
        "ticker": ticker, "as_of": as_of, "point_in_time_mode": point_in_time_mode,
        "research_context_digest": research_context_digest,
        "source_schema_version": source_schema_version,
        "readiness_state": readiness_state, "refresh_overall": refresh_overall,
    }, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def state_freshness_identity(*, kind: str, as_of: str | None, identity: Any) -> str:
    """state artifact 的**認知狀態身分**。與 per-ticker 的 `freshness_identity` 同一個用途：
    兩次 materialize 若 identity 相同，代表「我們的判斷該重看了」這件事沒發生——即使
    content digest 因為文件計數或時戳而不同（L12：兩個訊號分開）。
    每種 kind 自己決定 identity 裡放什麼；本函式只負責把它變成可比對的雜湊。
    """
    text = json.dumps({"kind": kind, "as_of": as_of, "identity": identity},
                      ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def max_age_hours() -> float:
    raw = os.environ.get("STOCKBOT_APP_MAX_AGE_HOURS")
    if not raw:
        return DEFAULT_MAX_AGE_HOURS
    try:
        value = float(raw)
    except ValueError:
        return DEFAULT_MAX_AGE_HOURS
    return value if value > 0 else DEFAULT_MAX_AGE_HOURS


@dataclass(frozen=True, slots=True)
class Freshness:
    """artifact 的年齡狀態。**純算術**：`now − generated_at` 與一個宣告好的門檻，沒有判斷。"""

    state: str
    age_seconds: float
    generated_at: datetime
    max_age_hours: float

    @property
    def age_hours(self) -> float:
        return self.age_seconds / 3600.0

    def to_dict(self) -> dict[str, Any]:
        return {"state": self.state, "age_seconds": round(self.age_seconds, 3),
                "age_hours": round(self.age_hours, 3),
                "generated_at": self.generated_at.isoformat(),
                "max_age_hours": self.max_age_hours,
                "rule": f"age > {self.max_age_hours}h ＝ stale。**stale 不會觸發重建**——"
                        "重建是 materialize 的責任，不是 HTTP request 的。"}


def freshness_of(generated_at: datetime, *, now: datetime | None = None,
                 limit_hours: float | None = None) -> Freshness:
    limit = max_age_hours() if limit_hours is None else limit_hours
    moment = now or datetime.now(timezone.utc)
    if generated_at.tzinfo is None:
        generated_at = generated_at.replace(tzinfo=timezone.utc)
    age = (moment - generated_at).total_seconds()
    return Freshness(state=STALE if age > limit * 3600.0 else FRESH, age_seconds=age,
                     generated_at=generated_at, max_age_hours=limit)


# ---------------------------------------------------------------------------
# APP 自己的程式新不新（Phase 6 Step 6.7b；Phase 5 #11）
# ---------------------------------------------------------------------------
# 事發（2026-10-02 Phase 5 Step 5.2）：長駐 APP（09-10 起跑）一直用 09-10 的程式——之後加的四個 GET 回 404、
# positions 自 schema /2 起回 503，畫面上沒有任何東西說「我是舊的」。正式部署負責重啟，後端落後時提示
# 會自己出現（L14：常駐計數器，不是要人記得的段落）。
# ⚠ **request path 規則**：只讀本機後端程式，無 subprocess、無網路，亦不執行讀到的內容。

# 前端由 StaticFiles 每次讀取，資料由 artifact 更新。只比對實際載入的後端程式版本。
CODE_FINGERPRINT_SCOPE = "webapp/**/*.py（略過 __pycache__、static），比對路徑與內容"


def code_fingerprint(root: str) -> dict[str, Any]:
    """不能只看最新時間。回復舊內容、保留時間部署與刪檔都須能辨別。"""
    newest, count = 0.0, 0
    version = hashlib.sha256()
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(n for n in dirnames if n not in {"__pycache__", "static"})
        for name in sorted(filenames):
            if not name.endswith(".py"):
                continue
            path = os.path.join(dirpath, name)
            try:
                with open(path, "rb") as source:
                    mtime = os.fstat(source.fileno()).st_mtime
                    digest = hashlib.sha256(source.read()).digest()
            except OSError:
                continue
            version.update(os.path.relpath(path, root).encode("utf-8") + b"\0" + digest)
            newest, count = max(newest, mtime), count + 1
    return {"files": count, "version": version.hexdigest(), "newest_mtime": newest,
            "newest_at": datetime.fromtimestamp(newest).astimezone().isoformat(timespec="minutes") if count else None}


def code_snapshot(root: str) -> dict[str, Any]:
    """APP 啟動時記一次：指紋＋啟動時間（本地時區、到分）。"""
    return {**code_fingerprint(root), "started_at": datetime.now().astimezone().isoformat(timespec="minutes")}


def code_status(loaded: Mapping[str, Any], root: str) -> dict[str, Any]:
    """只回報版本相符與否，不洩漏路徑。"""
    current = code_fingerprint(root)
    stale = not current["files"] or current["version"] != loaded.get("version")
    return {"stale": stale, "started_at": loaded.get("started_at"),
            "loaded": {"files": loaded.get("files"), "newest_at": loaded.get("newest_at")},
            "current": {"files": current["files"], "newest_at": current["newest_at"]},
            "scope": CODE_FINGERPRINT_SCOPE}


def validate_artifact(ticker: str, payload: Any) -> Mapping[str, Any]:
    """讀取端的 fail-closed 檢查。通過才回 payload；否則 `ArtifactUnavailable`＋逐字理由。"""
    if not isinstance(payload, Mapping):
        raise ArtifactUnavailable(ticker, "artifact 不是物件（可能是半份寫入或被改壞）")
    missing = [f for f in REQUIRED_FIELDS if f not in payload]
    if missing:
        raise ArtifactUnavailable(ticker, f"artifact 缺必要欄位 {missing}——partial write 一律拒收")
    version = payload.get("schema_version")
    if version != ARTIFACT_SCHEMA_VERSION:
        raise ArtifactUnavailable(
            ticker, f"artifact schema {version!r} 與本版 {ARTIFACT_SCHEMA_VERSION!r} 不符——"
                    "請重跑 `python -m webapp materialize`（artifact 是可重建的 cache，不是 authority）")
    stored = payload.get("content_digest")
    actual = canonical_digest(payload)
    if stored != actual:
        raise ArtifactUnavailable(ticker, "artifact content_digest 對不上——內容在寫入後被改過或寫到一半")
    if str(payload.get("ticker") or "").upper() != ticker.upper():
        raise ArtifactUnavailable(ticker, f"artifact 內的 ticker 是 {payload.get('ticker')!r}——檔名與內容不一致")
    return payload


def validate_state_artifact(kind: str, payload: Any) -> Mapping[str, Any]:
    """state artifact 讀取端的 fail-closed 檢查——與 `validate_artifact` 同一套紀律，主詞是 kind。"""
    if kind not in STATE_SCHEMA_VERSIONS:
        raise ArtifactUnavailable(
            kind, f"未登記的 state kind {kind!r}——封閉字彙只有 {sorted(STATE_SCHEMA_VERSIONS)}")
    if not isinstance(payload, Mapping):
        raise ArtifactUnavailable(kind, "artifact 不是物件（可能是半份寫入或被改壞）")
    missing = [f for f in STATE_REQUIRED_FIELDS if f not in payload]
    if missing:
        raise ArtifactUnavailable(kind, f"artifact 缺必要欄位 {missing}——partial write 一律拒收")
    if payload.get("kind") != kind:
        raise ArtifactUnavailable(kind, f"artifact 內的 kind 是 {payload.get('kind')!r}——檔名與內容不一致")
    version = payload.get("schema_version")
    expected = STATE_SCHEMA_VERSIONS[kind]
    if version != expected:
        raise ArtifactUnavailable(
            kind, f"artifact schema {version!r} 與本版 {expected!r} 不符——"
                  f"請重跑 `python -m webapp materialize --{kind.replace('_', '-')}`（artifact 是可重建的 cache，不是 authority）")
    if payload.get("content_digest") != canonical_digest(payload):
        raise ArtifactUnavailable(kind, "artifact content_digest 對不上——內容在寫入後被改過或寫到一半")
    return payload


def decision_reference(decision):
    """個人比較基準。改選、同版改理由或改期限都要重核，不使研究本身失效。"""
    if not isinstance(decision, Mapping) or not all(decision.get(k) for k in ("date", "brief_id", "choice", "why")):
        return None
    return canonical_digest({k: decision.get(k) for k in ("date", "brief_id", "choice", "why", "until", "recorded_at")})


def focus_rows(board):
    return [r for r in board_rows(board) if r.get("ticker") and
            (r.get("attention") or {}).get("level") in ("core", "observe")]


def focus_roster(board):
    return {r["ticker"]: [r.get("company_id"), r.get("brief_id"), r["attention"]["level"]]
            for r in focus_rows(board)}


def early_owner(row, day):
    """只辨認當日主體，讓同公司換版時可提示待核，不能用它取用舊理由。"""
    return canonical_digest({"day": str(day), "company": row.get("company_id"), "ticker": row.get("ticker")})


def early_subject(row, day):
    """薄卡連回當日原列的核對碼。關注設定與個人決定不參與。"""
    return canonical_digest({"owner": early_owner(row, day), "edition": {k: row.get(k) for k in (
        "brief_id", "story_id", "reason_story", "reason", "side", "declared", "gate_blocked_at",
        "track", "track_label", "missing_label", "watch", "confirm")}})


def board_rows(payload: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """候選板（candidates）artifact 的每一列：四組＋附組＋沒有敘事的（修訂 A11）。首頁名單（請求路徑）與撤頁（物化）共用這一個走法。"""
    rows = [row for group in (*(payload.get("groups") or {}).values(), *(payload.get("side_groups") or {}).values())
            for row in group if isinstance(row, Mapping)]
    return rows + [row for row in payload.get("no_narrative") or () if isinstance(row, Mapping)]


__all__ = [
    "ARTIFACT_SCHEMA_VERSION", "ArtifactUnavailable", "DEFAULT_MAX_AGE_HOURS", "FRESH",
    "Freshness", "REQUIRED_FIELDS", "STALE", "STATE_KINDS", "STATE_REQUIRED_FIELDS",
    "STATE_SCHEMA_VERSIONS", "board_rows", "canonical_digest", "freshness_identity", "freshness_of",
    "max_age_hours", "state_freshness_identity", "validate_artifact", "validate_state_artifact",
]
