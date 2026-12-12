"""Decision Cohort 與 paper events 的 private transactional store——**frozen 2026-09-22（G12）**。

Phase 0 Step 0b.4：研究側（intake／context／coverage／execution／workflow）退役後，本類別只剩
歷史檔案館的角色：schema 不動、資料不刪、寫入方法留著但**無呼叫端**（結案 gate：
`grep record_live_choice(` 呼叫端＝0）。live 收據改住 `library/trades/trade_log.jsonl`
（`scripts/record_trade.py`），資本硬擋改住 `risk/hard_caps.py`；`record_live_choice`／
`record_live_fill` 因此直接拒絕（A5 不得有第二個 current-state authority）。

2026-12-12（Phase 9D Step 9D.7）：沒有任何呼叫端（含測試）的方法刪掉（讀者表
`docs/reports/2026-12-12-phase9d-cleanup-readers.md` 第 2 節）；留下來的方法原文一字未改，
兩個拒絕樁照留——呼叫它們該得到 FrozenStoreError，不是 AttributeError。
"""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from storage.relational import (
    connect_sqlite,
    immediate_transaction,
    validate_private_destination,
)

from .models import LifecycleResult
from shared.redaction import sensitive_payload_path


class FrozenStoreError(RuntimeError):
    """舊 Decision Store 已凍結（2026-09-22，G12）：live 選擇與成交回報不再寫進舊店。"""


class DecisionStoreAbsent(FileNotFoundError):
    """唯讀入口找不到舊店 DB 檔——明確缺席，不是空店（唯讀入口不建庫）。"""


_SCHEMA_PATH = Path(__file__).with_name("schema.sql")
_SCHEMA_VERSION = "9"

def _canonical_json(payload: Mapping[str, Any]) -> str:
    sensitive = sensitive_payload_path(payload)
    if sensitive is not None:
        raise ValueError(f"secret-bearing payload rejected at {sensitive}")
    return json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _time(value: str, field: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (AttributeError, ValueError) as exc:
        raise ValueError(f"{field} must be an ISO-8601 timestamp") from exc
    if parsed.tzinfo is None:
        raise ValueError(f"{field} must include timezone")
    return parsed.astimezone(timezone.utc)


def _timestamp(value: str, field: str) -> str:
    return _time(value, field).isoformat()


@dataclass(frozen=True)
class CohortRecord:
    cohort_id: str
    dedupe_key: str
    company_id: str | None
    research_ticker: str | None


@dataclass(frozen=True)
class EventRecord:
    event_id: str
    cohort_id: str
    event_type: str
    payload_digest: str
    observed_at: str


class DecisionStore:
    """SQLite v1 authority；不提供 destructive reset。"""

    def __init__(self, conn: sqlite3.Connection, path: Path):
        self._conn = conn
        self.path = path

    @classmethod
    def open(
        cls,
        path: Path,
        *,
        private_root: Path,
        repo_root: Path,
    ) -> "DecisionStore":
        resolved = validate_private_destination(
            path,
            private_root=private_root,
            repo_root=repo_root,
        )
        private = private_root.resolve()
        marker = validate_private_destination(
            private / "decision_lab_authority.json",
            private_root=private,
            repo_root=repo_root,
        )
        marker_exists = marker.is_file()
        if marker_exists and not resolved.is_file():
            raise RuntimeError(
                "Decision Store authority is missing; restore the database before opening"
            )
        is_new = not resolved.exists()
        conn = connect_sqlite(resolved, create=is_new)
        try:
            if is_new:
                conn.executescript(_SCHEMA_PATH.read_text(encoding="utf-8"))
                conn.commit()
            integrity = conn.execute("PRAGMA integrity_check").fetchone()
            version_row = conn.execute(
                "SELECT value FROM decision_store_meta WHERE key = 'schema_version'"
            ).fetchone()
            if integrity is None or str(integrity[0]) != "ok" or version_row is None:
                raise RuntimeError("Decision Store authority is invalid")
            if str(version_row["value"]) != _SCHEMA_VERSION:
                raise RuntimeError(
                    "Decision Store schema version mismatch; use an explicit migration or empty bootstrap"
                )
            if not marker_exists:
                marker.parent.mkdir(parents=True, exist_ok=True)
                marker_temp = marker.with_suffix(".tmp")
                marker_temp.write_text(
                    _canonical_json(
                        {
                            "schema": "decision-store-authority-v1",
                            "database": resolved.relative_to(private).as_posix(),
                            "schema_version": _SCHEMA_VERSION,
                        }
                    )
                    + "\n",
                    encoding="utf-8",
                )
                os.replace(marker_temp, marker)
        except BaseException:
            conn.close()
            raise
        return cls(conn, resolved)

    @classmethod
    def open_readonly(cls, path: Path) -> "DecisionStore":
        """連線層強制唯讀（`mode=ro`）——凍結後所有讀取端的唯一入口（Phase 1 Step 1.1）。

        刻意繞過 `open()` 會寫的每一步：新庫 `executescript`、`PRAGMA journal_mode = WAL`、
        authority marker、以及 `connect_sqlite` 的 `mkdir`。可寫連線在最後一個 handle 關閉時
        還會 checkpoint，把 `-wal` 併回 `.db`——那正是「用法唯讀、檔案卻被改」的路徑。
        DB 檔不存在 → `DecisionStoreAbsent`，不建空庫；任何寫入方法 → `sqlite3.OperationalError`。
        """
        resolved = Path(path).resolve()
        if not resolved.is_file():
            raise DecisionStoreAbsent(f"Decision Store 不存在（唯讀入口不建庫）：{resolved}")
        conn = sqlite3.connect(
            f"{resolved.as_uri()}?mode=ro",
            uri=True,
            check_same_thread=False,
        )
        conn.row_factory = sqlite3.Row
        try:
            integrity = conn.execute("PRAGMA integrity_check").fetchone()
            version_row = conn.execute(
                "SELECT value FROM decision_store_meta WHERE key = 'schema_version'"
            ).fetchone()
            if integrity is None or str(integrity[0]) != "ok" or version_row is None:
                raise RuntimeError("Decision Store authority is invalid")
            if str(version_row["value"]) != _SCHEMA_VERSION:
                raise RuntimeError(
                    "Decision Store schema version mismatch; use an explicit migration or empty bootstrap"
                )
        except BaseException:
            conn.close()
            raise
        return cls(conn, resolved)

    def close(self) -> None:
        self._conn.close()

    def table_names(self) -> set[str]:
        rows = self._conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        ).fetchall()
        return {str(row["name"]) for row in rows}

    def ensure_cohort(
        self,
        *,
        dedupe_key: str,
        company_id: str | None,
        research_ticker: str | None,
    ) -> CohortRecord:
        if not dedupe_key.strip():
            raise ValueError("dedupe_key is required")
        cohort_id = "dc_" + _digest(dedupe_key)[:32]
        with immediate_transaction(self._conn):
            already = self._conn.execute(
                "SELECT 1 FROM decision_cohorts WHERE dedupe_key = ?", (dedupe_key,)
            ).fetchone()
            self._conn.execute(
                """
                INSERT OR IGNORE INTO decision_cohorts (
                    cohort_id, dedupe_key, company_id, research_ticker
                ) VALUES (?, ?, ?, ?)
                """,
                (cohort_id, dedupe_key, company_id, research_ticker),
            )
            row = self._conn.execute(
                """
                SELECT cohort_id, dedupe_key, company_id, research_ticker
                FROM decision_cohorts WHERE dedupe_key = ?
                """,
                (dedupe_key,),
            ).fetchone()
        assert row is not None
        if row["company_id"] != company_id or row["research_ticker"] != research_ticker:
            raise ValueError("dedupe_key already belongs to a different identity")
        # 同公司重複 cohort 偵測（ROADMAP 2026-09-02 清項；2026-07-30 [74]/[75] 實例）：
        # claim-keyed 與 company-keyed 兩把 dedupe_key 會替同一家公司開兩個 cohort。
        # 只在**新建**時警告（append-only、不回溯清理，重複讀取不重複吵）；
        # 警告不阻擋——建第二個 cohort 有正當情境（如舊 cohort 已 terminal）。
        if already is None and company_id:
            siblings = [
                str(r["cohort_id"])
                for r in self._conn.execute(
                    "SELECT cohort_id FROM decision_cohorts"
                    " WHERE company_id = ? AND cohort_id != ?",
                    (company_id, cohort_id),
                )
            ]
            if siblings:
                print(
                    f"⚠ 同公司既有 cohort：{company_id} 已有 {siblings}——"
                    "確認不是 claim-keyed/company-keyed 重複再繼續"
                    "（Decision Store append-only，建了不回收）",
                    file=sys.stderr,
                )
        return CohortRecord(**dict(row))

    def append_event(
        self,
        *,
        cohort_id: str,
        event_type: str,
        payload: Mapping[str, Any],
        observed_at: str,
    ) -> EventRecord:
        if not event_type.strip() or not observed_at.strip():
            raise ValueError("event_type and observed_at are required")
        observed_at = _timestamp(observed_at, "observed_at")
        payload_json = _canonical_json(payload)
        payload_digest = _digest(payload_json)
        identity = _canonical_json(
            {
                "cohort_id": cohort_id,
                "event_type": event_type,
                "payload_digest": payload_digest,
                "observed_at": observed_at,
            }
        )
        event_id = "de_" + _digest(identity)[:32]
        with immediate_transaction(self._conn):
            self._conn.execute(
                """
                INSERT OR IGNORE INTO decision_events (
                    event_id, cohort_id, event_type, payload_json,
                    payload_digest, observed_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    event_id,
                    cohort_id,
                    event_type,
                    payload_json,
                    payload_digest,
                    observed_at,
                ),
            )
            row = self._conn.execute(
                """
                SELECT event_id, cohort_id, event_type, payload_digest, observed_at
                FROM decision_events
                WHERE cohort_id = ? AND event_type = ?
                  AND payload_digest = ? AND observed_at = ?
                """,
                (cohort_id, event_type, payload_digest, observed_at),
            ).fetchone()
        assert row is not None
        return EventRecord(**dict(row))

    def open_live_positions(self) -> list[dict[str, Any]]:
        """目前仍開著的 alpha live 部位（有 fill 且 cohort 未終結），按 cohort 聚合。

        判準刻意是「**這個 cohort 有沒有 live fill**」而不是曝險占比：alpha 單筆
        上限本來就是 5%，沿用 beta 的 20% 集中度門檻等於再造一個永遠不觸發的閘門
        （L14 第 4 點的「恆滅」）。

        同一 cohort 的多筆 fill 以股數加權平均成本合併；`entry_price` 因此是持有
        成本而非單筆成交價。終結（promoted／rejected／expired）的 epoch 不算開著——
        `revised` 會開新 epoch，仍視為持有中。
        """

        rows = self._conn.execute(
            """
            SELECT f.fill_id AS fill_id, f.decision_id AS decision_id,
                   f.shares AS shares, f.price AS price, f.currency AS currency,
                   f.executed_at AS executed_at,
                   d.cohort_id AS cohort_id,
                   c.company_id AS company_id, c.research_ticker AS research_ticker,
                   ch.selected_weight AS selected_weight
            FROM live_execution_reports f
            JOIN system_decisions d ON d.decision_id = f.decision_id
            JOIN decision_cohorts c ON c.cohort_id = d.cohort_id
            LEFT JOIN live_choices ch ON ch.choice_id = f.choice_id
            ORDER BY f.executed_at
            """
        ).fetchall()

        terminal = {"promoted", "rejected", "expired"}
        open_status: dict[str, bool] = {}
        for row in self._conn.execute(
            """
            SELECT cohort_id, status FROM probe_lifecycle_epochs
            WHERE (cohort_id, epoch) IN (
                SELECT cohort_id, MAX(epoch) FROM probe_lifecycle_epochs GROUP BY cohort_id
            )
            """
        ):
            open_status[str(row["cohort_id"])] = str(row["status"]) not in terminal

        merged: dict[str, dict[str, Any]] = {}
        for row in rows:
            cohort_id = str(row["cohort_id"])
            # 沒有 lifecycle epoch 的 cohort 視為仍開著：fill 存在就是持有的證據，
            # 缺 epoch 是登記不全，不該讓部位從監控中消失（fail open 只作用於
            # 「要不要看它」，不影響任何 authority）。
            if not open_status.get(cohort_id, True):
                continue
            shares = float(row["shares"])
            price = float(row["price"])
            entry = merged.get(cohort_id)
            if entry is None:
                merged[cohort_id] = {
                    "cohort_id": cohort_id,
                    "company_id": row["company_id"],
                    "ticker": row["research_ticker"],
                    "shares": shares,
                    "entry_price": price,
                    "currency": str(row["currency"]),
                    "first_executed_at": str(row["executed_at"]),
                    "last_executed_at": str(row["executed_at"]),
                    "fill_count": 1,
                    "selected_weight": (
                        float(row["selected_weight"])
                        if row["selected_weight"] is not None
                        else None
                    ),
                }
                continue
            total = entry["shares"] + shares
            if total > 0:
                entry["entry_price"] = (
                    entry["entry_price"] * entry["shares"] + price * shares
                ) / total
            entry["shares"] = total
            entry["last_executed_at"] = str(row["executed_at"])
            entry["fill_count"] += 1
            if row["selected_weight"] is not None:
                entry["selected_weight"] = float(row["selected_weight"])
        return list(merged.values())

    def capital_expression_counters(self) -> dict[str, Any]:
        """兩個常駐計數器：系統至今**輸出過**多少資本，以及**驗證過**多少判斷。

        它們存在的理由不是報表好看，是為了讓「開發迴圈有沒有進展」每天自己出現在
        使用者眼前。2026-08-13 的 audit 發現同一個診斷被正確寫下四次卻從未改到
        binding constraint，成因是判準住在要人主動想起來去讀的文件裡（D16：入口是
        使用者的一次動作，出口不該也要求使用者記得）。只要這兩個數字還是 0，
        每天的 brief 都會說出來。

        - ``live_range_nonzero``：歷來 ``live_supported_range`` 上界 > 0 的 decision 數。
          ⚠ **這是歷史欄位**：2026-08-28（U7）之後的 decision 不再有 supported range，
          所以這個數字從此只會反映 U7 之前的 128 筆，不再增長。保留它是為了讓歷史可讀，
          不是當現況指標；首屏已改用 ``eligible_cohorts``（研究完整度）。
        - ``measured_outcomes``：``outcome_envelopes`` 中 ``absolute_return`` 非 null 的
          筆數。0 代表「系統的判斷準不準」永遠無法用證據回答。
        """

        try:  # lazy import：避免 store 為了一個版本字串而依賴 policy 載入器
            from risk.policy import load_policy

            current_calculator = str(load_policy()["probe_lane"]["calculator_version"])
        except Exception:  # noqa: BLE001 — 取不到版本只降級，不阻斷 brief
            current_calculator = None

        decisions = 0
        live_nonzero = 0
        current_decisions = 0
        current_live_nonzero = 0
        for row in self._conn.execute(
            "SELECT payload_json, calculator_version FROM system_decisions"
        ):
            decisions += 1
            is_current = (
                current_calculator is not None
                and str(row["calculator_version"]) == current_calculator
            )
            if is_current:
                current_decisions += 1
            try:
                sizing = json.loads(row["payload_json"]).get("sizing") or {}
                upper = (sizing.get("live_supported_range") or (0, 0))[1]
            except (ValueError, TypeError, IndexError, KeyError):
                continue
            if isinstance(upper, (int, float)) and not isinstance(upper, bool) and upper > 0:
                live_nonzero += 1
                if is_current:
                    current_live_nonzero += 1
        outcomes = self._conn.execute(
            "SELECT COUNT(*) AS total,"
            " SUM(CASE WHEN absolute_return IS NOT NULL THEN 1 ELSE 0 END) AS measured"
            " FROM outcome_envelopes"
        ).fetchone()
        # ⚠ `outcome_envelopes` 只在人工 `close` 之後才有列，而 close 是終結性動作
        # （probe 結案），不會為了量測而跑。2026-08-15 實測：8 筆 envelope 有 6 筆
        # 來自三個沒有 ticker 的廢棄 cohort（atomic_claim 缺失的空 signal 殘骸），
        # 它們永遠算不出報酬。於是 brief 每天喊「已量測 0/8」，而真相是 9 個有
        # Shadow 錨點的 cohort **全部可量測**、7/9 超額為正。
        #
        # 一個由垃圾撐起分母、且方向與事實相反的計數器，比沒有計數器更糟——它讓人
        # 以為系統從未被驗證過（L14 說常駐計數器是防呆，但接錯資料源的計數器是反向
        # 防呆）。Shadow 錨點才是報酬量測的真實前提：
        # `absolute_return = current_price / shadow.price - 1`，完全不經過 close。
        # 「上線標的數」必須按 cohort 取**最新**一筆 decision，不能數歷來 decision。
        # 2026-08-15：`live_range_nonzero_current` 是 9/16，但那 7 筆零值全是 AXT／
        # LITE／IQE／NVDA 的舊版本——decision 依 point-in-time 契約永不回寫，於是每
        # reassess 一次分母就 +1，**改進反而讓比率變難看**。按 cohort 去重後真實
        # 狀態是 3/13。分母混合「當前狀態」與「歷史軌跡」是壞指標的典型形狀（L12）。
        # 以**公司**為單位，不是以 cohort 為單位。2026-08-15 第二次踩同一個坑：
        # 首屏一度顯示「上線標的 8/13」，讀起來像有 5 個卡住，實際上那 5 個是
        # 3 個 atomic_claim 缺失的空 signal 殘骸、1 個未上市無 ticker 的 Agility、
        # 以及 co:lumentum 的重複舊 cohort——**沒有一個是研究做了卻卡住的**。
        # 分母若含永遠不可能上線的東西，這個指標就會謊報「還有救得回來的標的」。
        # 無 company_id 的 cohort 一律不計；同公司多 cohort 取最新 decision。
        # `research_status` 是 U7 之後的欄位；`paper_status` 是它 U7 之前的名字，
        # 兩者的「研究做完整了」值分別是 READY 與 ELIGIBLE。舊 decision 不回寫，
        # 所以兩個都要讀（KTD4）。
        latest: dict[str, tuple[str, str]] = {}
        for row in self._conn.execute(
            """
            SELECT c.company_id AS company_id, d.effective_at AS at,
                   COALESCE(
                       json_extract(d.payload_json, '$.sizing.research_status'),
                       json_extract(d.payload_json, '$.sizing.paper_status')
                   ) AS status
            FROM decision_cohorts c
            JOIN system_decisions d ON d.cohort_id = c.cohort_id
            WHERE c.company_id IS NOT NULL
            """
        ):
            company = str(row["company_id"])
            at = str(row["at"] or "")
            if company not in latest or at > latest[company][0]:
                latest[company] = (at, str(row["status"] or ""))
        # ⚠ 新舊判準分開數，不要合成一個數字。`READY` 由 U7 之後的嚴重度判準產生，
        # `ELIGIBLE` 由 U7 之前的資本判準產生——把兩者加起來，等於讓計數器在中途換定義，
        # 而換定義造成的跳升會被讀成研究進展（同 2026-08-15 那次「分母混合當前狀態與
        # 歷史軌跡」的壞指標形狀）。合計只在渲染時明講「另有 K 檔為 U7 前判準」。
        eligible_n = sum(1 for _, status in latest.values() if status == "READY")
        legacy_eligible_n = sum(1 for _, status in latest.values() if status == "ELIGIBLE")
        # 以公司為單位是對的，但不能因此把重複 cohort 藏起來——那會讓指標變乾淨、
        # 問題變隱形（ROADMAP 的「Engine D cohort 重複」backlog 就永遠不會有人發現）。
        # 同公司多 cohort 仍必須在 brief 現形，只是不再汙染上線比率的分母。
        # 只算**同時有多個 active probe** 的公司。2026-08-15 實測：co:lumentum 的兩個
        # cohort 中，舊的 probe 早已 `expired`——那本身就是終結狀態，`close` 會拒絕
        # 再結一次，ROADMAP 也明訂 Decision Store append-only、不回溯清理。
        # 提醒一個沒有任何合法動作可做的狀態，只會變成每天都在的背景雜訊，
        # 使用者學會略過它之後，真正需要合併的那天也不會被看見。
        duplicates = tuple(
            str(row["company_id"])
            for row in self._conn.execute(
                "SELECT c.company_id AS company_id, COUNT(*) AS n"
                " FROM decision_cohorts c"
                " JOIN probe_projection p ON p.cohort_id = c.cohort_id"
                " WHERE c.company_id IS NOT NULL AND p.status = 'active'"
                " GROUP BY c.company_id HAVING n > 1"
                " ORDER BY c.company_id"
            )
        )
        # 無 identity 的殘骸同理：不計進分母，但要數得出來——它們仍在汙染
        # outcome_envelopes（8 筆有 6 筆來自它們）。
        orphans = self._conn.execute(
            "SELECT COUNT(*) AS n FROM decision_cohorts WHERE company_id IS NULL"
        ).fetchone()
        # 同樣以公司為單位：無 identity 的 cohort 其 Shadow 恆為 `unavailable`
        # （沒有 ticker 就沒有價格），計進分母只會讓「可量測比率」永遠到不了 100%。
        measurable = self._conn.execute(
            "SELECT COUNT(DISTINCT c.company_id) AS n FROM shadow_observations s"
            " JOIN decision_cohorts c ON c.cohort_id = s.cohort_id"
            " WHERE c.company_id IS NOT NULL"
            " AND s.status = 'observed' AND s.price IS NOT NULL"
        ).fetchone()
        anchored = self._conn.execute(
            "SELECT COUNT(DISTINCT c.company_id) AS n FROM shadow_observations s"
            " JOIN decision_cohorts c ON c.cohort_id = s.cohort_id"
            " WHERE c.company_id IS NOT NULL"
        ).fetchone()
        # live 路徑計數（2026-09-02）：brief 的 live 入口段落此前把「至今 0 筆」寫死在
        # render 字串裡（2026-08-18 當時實測值），使用者走完第一筆 choice→fill 後
        # footer 仍喊 0——「現況數字會過期，判準不會」的程式版違規。改由這裡動態取。
        live_choice_n = self._conn.execute(
            "SELECT COUNT(*) AS n FROM live_choices"
        ).fetchone()
        live_fill_n = self._conn.execute(
            "SELECT COUNT(*) AS n FROM live_execution_reports"
        ).fetchone()
        return {
            "decisions": decisions,
            "live_range_nonzero": live_nonzero,
            "outcomes": int(outcomes["total"] or 0),
            "measured_outcomes": int(outcomes["measured"] or 0),
            # 可量測 = 有 Shadow 價格錨、算得出報酬的 cohort；分母是有 Shadow 記錄的
            # 全部 cohort（含 `unavailable`，那些多半是無 ticker 的未上市或殘骸）。
            "shadow_measurable_cohorts": int(measurable["n"] or 0),
            "shadow_anchored_cohorts": int(anchored["n"] or 0),
            # 上線標的數：使用者實際要盯的廣度指標（ROADMAP 新 workstream 第一條）。
            # 分母是「有 identity 的公司數」，不含無 company_id 的殘骸與重複 cohort。
            "eligible_cohorts": eligible_n,
            # U7 之前判準的殘量，分開呈現。它只會隨 reassess 遞減，不會增加。
            "legacy_eligible_cohorts": legacy_eligible_n,
            "total_cohorts": len(latest),
            # 不進分母，但必須現形，否則修好指標等於把缺陷藏起來。
            "duplicate_cohort_companies": duplicates,
            "orphan_cohorts": int(orphans["n"] or 0),
            # ⚠ 分母只有在**新 decision 產生**時才會長。2026-08-14 一個 daily session
            # 讀到「0/73」後推論「gate 還是壞的，做完那三件事若仍是 0 就重新診斷」——
            # 那會是假陰性：既有 decision 依 point-in-time 契約永不回寫，計數器本來
            # 就不會因為修好 gate 而改變。這是我自己犯的 L12：把「機制從未產出」與
            # 「修好後尚無新 decision」壓在同一個 0 上。
            # 現在拆開：current_* 只算現行 calculator 骨架下的 decision。
            "calculator_version": current_calculator,
            "decisions_current_calculator": current_decisions,
            "live_range_nonzero_current": current_live_nonzero,
            "live_choices": int(live_choice_n["n"] or 0),
            "live_fills": int(live_fill_n["n"] or 0),
        }

    def table_count(self, table: str) -> int:
        if table not in self.table_names():
            raise ValueError(f"unknown table: {table}")
        row = self._conn.execute(f'SELECT COUNT(*) AS count FROM "{table}"').fetchone()
        return int(row["count"])

    def latest_variant_perception_for_company(
        self, company_id: str
    ) -> dict[str, Any] | None:
        """跨該公司所有 cohort 取最新未被 supersede 的 variant perception。

        Lane Memo 的入口是 company_id 不是 cohort_id（2026-09-02 cohort 是終點——
        memo 是渲染視圖，thesis 的家在 cohort），所以這裡替視圖做反查。"""
        row = self._conn.execute(
            """
            SELECT t.thesis_id, t.cohort_id, t.variant_perception, t.created_at
            FROM cohort_thesis t
            JOIN decision_cohorts c ON c.cohort_id = t.cohort_id
            WHERE c.company_id = ?
              AND NOT EXISTS (
                SELECT 1 FROM cohort_thesis n WHERE n.supersedes_id = t.thesis_id
              )
            ORDER BY t.created_at DESC, t.thesis_id DESC
            LIMIT 1
            """,
            (company_id,),
        ).fetchone()
        return dict(row) if row is not None else None

    def _work_order_lifecycle(
        self,
        item: Mapping[str, Any],
        *,
        checkpoints_by_ticker: Mapping[str, Any],
        today: Any = None,
    ) -> dict[str, Any]:
        """判斷一張 work order 現在還算不算 live 的 pq1 工作。

        事發（2026-08-25）：drain 把 COHR 一張 2026-07-22 的 work order 當成 live
        USER-GO 每輪發出。實測該 cohort 有 4 張同世代 work order（catalyst 全空、
        expiry 全是 2026-07-25），而 COHR **現行** probe 的到期日是 2027-02-28 且
        catalyst 已填——發出來的是被 supersede 的舊世代。同時 MRVL／SHA0.DE 看起來
        「逾期」，實際只是 `expiry` 取了 `probe_lane.review_hours`（72 小時）的預設值
        而 catalyst 從未填寫。同一個 `expiry` 欄位承載「該回頭看一眼」與「催化劑截止」
        兩種語意，下游二選一必錯（L12）。

        ⚠ **排除只在能證明的時候發生。** `expired` 需要結構化催化劑日期才能與
        「`expiry` 被設在催化劑之前」的假逾期分辨；查不到 ticker 的 checkpoints 時
        一律保留並標記，不得默默排除——那正是 `action_card` 註解記錄過的 AXT 災難
        （expiry 比自己的催化劑早三個月，自動關會關掉一個還在跑的 thesis）。
        """
        from shared.catalyst_state import assess_entry

        assessment_id = str(item["assessment_id"])
        cohort_id = str(item["cohort_id"])
        row = self._conn.execute(
            """
            SELECT ca.catalyst, ca.disproof, ca.expiry, dc.research_ticker
              FROM coverage_assessments ca
              JOIN decision_cohorts dc ON dc.cohort_id = ca.cohort_id
             WHERE ca.assessment_id = ?
            """,
            (assessment_id,),
        ).fetchone()
        if row is None:
            return {"state": "unknown", "withheld_reason": None, "notes": []}

        # Supersede 是確定性比對，不牽涉語意判斷，因此可以無條件排除。
        latest = self._conn.execute(
            """
            SELECT coverage_assessment_id FROM system_decisions
             WHERE cohort_id = ?
             ORDER BY effective_at DESC, decision_id DESC LIMIT 1
            """,
            (cohort_id,),
        ).fetchone()
        if latest is not None and str(latest["coverage_assessment_id"]) != assessment_id:
            return {
                "state": "superseded",
                "withheld_reason": "superseded_by_newer_decision",
                "notes": [
                    "這張 work order 綁的 assessment 已被同 cohort 更新的 decision 取代；"
                    "補它的 blocker 是在為一個不再生效的 context 做功。"
                ],
            }

        ticker = str(row["research_ticker"] or "")
        checkpoints = checkpoints_by_ticker.get(ticker) or ()
        verdict = assess_entry(
            {
                "catalyst": row["catalyst"],
                "disproof": row["disproof"],
                "expiry": row["expiry"],
            },
            today=today,
            checkpoints=checkpoints,
        )
        state = verdict["state"]
        if state == "expired" and not checkpoints:
            return {
                "state": "expired_unverifiable",
                "withheld_reason": None,
                "notes": [
                    f"`expiry` {verdict['expiry']} 已過，但 {ticker or '該 cohort'} 沒有結構化"
                    "催化劑日期，無法分辨真逾期與「expiry 早於催化劑」的假逾期——"
                    "依 fail-safe 保留。補法：把該 cohort 加進 thesis/catalyst_calendar.json。"
                ],
            }
        if state == "expired":
            return {
                "state": "expired",
                "withheld_reason": "catalyst_window_lapsed",
                "notes": [
                    f"催化劑 {verdict['next_catalyst']} 已過且 `expiry` {verdict['expiry']} 到期，"
                    "屬 thesis 有效期問題，應由人決定 close 或 extend，不是繼續補 blocker。"
                ],
            }
        return {"state": state, "withheld_reason": None, "notes": list(verdict["problems"])}

    def rank_work_orders(
        self,
        *,
        capacity: int = 5,
        checkpoints_by_ticker: Mapping[str, Any] | None = None,
        today: Any = None,
    ) -> dict[str, list[dict[str, Any]]]:
        if capacity < 0:
            raise ValueError("capacity must be non-negative")
        checkpoints_by_ticker = checkpoints_by_ticker or {}
        authorized: set[str] = set()
        for event in self._conn.execute(
            """
            SELECT payload_json FROM decision_events
            WHERE event_type = 'research_work_order_queued'
            """
        ):
            payload = json.loads(event["payload_json"])
            work_order_id = payload.get("work_order_id")
            if isinstance(work_order_id, str) and work_order_id:
                authorized.add(work_order_id)
        rows = []
        withheld = []
        for row in self._conn.execute(
                """
                SELECT work_order_id, assessment_id, cohort_id, context_digest,
                       blockers_json, expiry,
                       decision_relevance, falsifiability, information_value,
                       status, created_at
                FROM research_work_orders
                WHERE status IN ('queued', 'researching')
                ORDER BY CASE status WHEN 'researching' THEN 0 ELSE 1 END,
                         decision_relevance DESC,
                         falsifiability DESC,
                         expiry ASC,
                         information_value DESC,
                         created_at ASC,
                         work_order_id ASC
                """
            ):
            item = dict(row)
            # v1.2 legacy rows were born as queued.  Only an explicit user-go
            # dispatch event grants pq1 research authority.
            if str(item["work_order_id"]) not in authorized:
                continue
            item["blockers"] = list(json.loads(item.pop("blockers_json"))["items"])
            lifecycle = self._work_order_lifecycle(
                item, checkpoints_by_ticker=checkpoints_by_ticker, today=today
            )
            # 任何會改變輸出的輸入都必須出現在該輸出自己的證據欄位裡（L12）：
            # 被擋下的不是消失，而是移到 `withheld` 並帶上理由。
            item["lifecycle_state"] = lifecycle["state"]
            item["lifecycle_notes"] = lifecycle["notes"]
            if lifecycle["withheld_reason"]:
                item["withheld_reason"] = lifecycle["withheld_reason"]
                withheld.append(item)
                continue
            rows.append(item)
        return {
            "selected": rows[:capacity],
            "backlog": rows[capacity:],
            "withheld": withheld,
        }

    def get_decision(self, decision_id: str) -> dict[str, Any]:
        row = self._conn.execute(
            """
            SELECT decision_id, cohort_id, decision_digest, request_digest,
                   context_digest, policy_version, calculator_version,
                   payload_json, effective_at
            FROM system_decisions WHERE decision_id = ?
            """,
            (decision_id,),
        ).fetchone()
        if row is None:
            raise KeyError(f"decision not found: {decision_id}")
        result = dict(row)
        result["payload"] = json.loads(result.pop("payload_json"))
        return result

    def latest_decision_for_cohort(
        self, cohort_id: str, *, as_of: str | None = None
    ) -> dict[str, Any] | None:
        if as_of is None:
            row = self._conn.execute(
                """
                SELECT decision_id FROM system_decisions
                WHERE cohort_id = ?
                ORDER BY effective_at DESC, decision_id DESC LIMIT 1
                """,
                (cohort_id,),
            ).fetchone()
        else:
            row = self._conn.execute(
                """
                SELECT decision_id FROM system_decisions
                WHERE cohort_id = ? AND effective_at <= ?
                ORDER BY effective_at DESC, decision_id DESC LIMIT 1
                """,
                (cohort_id, _timestamp(as_of, "as_of")),
            ).fetchone()
        return self.get_decision(str(row["decision_id"])) if row is not None else None

    def latest_signal_payload(self, cohort_id: str) -> dict[str, Any]:
        """讀取 cohort 最近一筆原始 Signal，供 explicit reassessment 使用。"""

        row = self._conn.execute(
            """
            SELECT payload_json FROM decision_events
            WHERE cohort_id = ? AND event_type = 'qualified_signal'
            ORDER BY observed_at DESC, event_id DESC LIMIT 1
            """,
            (cohort_id,),
        ).fetchone()
        if row is None:
            raise KeyError(f"signal not found for cohort: {cohort_id}")
        return dict(json.loads(row["payload_json"]))

    def list_operational_cohorts(self, *, as_of: str) -> list[dict[str, Any]]:
        """Today brief 專用唯讀列舉；不暴露 event/context private payload。"""

        cutoff = _timestamp(as_of, "as_of")
        rows = self._conn.execute(
            """
            SELECT cohort_id, company_id, research_ticker, created_at
            FROM decision_cohorts
            ORDER BY created_at, cohort_id
            """
        ).fetchall()
        result: list[dict[str, Any]] = []
        for row in rows:
            try:
                signal = self.latest_signal_payload(str(row["cohort_id"]))
            except KeyError:
                # 舊版／單元測試可由 decision 直接建立 cohort，沒有 qualified_signal。
                # 顯示 hint 是 additive；缺席時維持原 summary contract。
                signal = {}
            identity_hints = signal.get("identity_hints") or {}
            latest = self.latest_decision_for_cohort(
                str(row["cohort_id"]), as_of=cutoff
            )
            lifecycle = self.current_lifecycle(str(row["cohort_id"]))
            result.append(
                {
                    "cohort_id": row["cohort_id"],
                    "company_id": row["company_id"],
                    "research_ticker": row["research_ticker"],
                    # 未上市／無 ticker 的 company 仍可能依設計保持 unresolved。
                    # hint 只供 brief 顯示 exact 研究對象，不提升 identity authority。
                    "company_id_hint": identity_hints.get("company_id"),
                    "research_ticker_hint": identity_hints.get("research_ticker"),
                    "latest_decision_id": (
                        latest["decision_id"] if latest is not None else None
                    ),
                    "lifecycle_status": lifecycle.status,
                    "review_due_at": lifecycle.review_due_at,
                }
            )
        return result

    def record_live_choice(
        self,
        *,
        decision_id: str,
        selected_weight: float,
        decided_at: str,
        reason: str | None = None,
        confirmation_ref: str | None = None,
        approved_action_id: str | None = None,
        force_override: bool = False,
        user_sized: bool = False,
    ) -> str:
        """frozen 2026-09-22（G12）：live 選擇不再寫進舊店，呼叫一律拒絕。

        歷史唯一一筆 `live_choices` 留作稽核。新的成交收據住 `library/trades/trade_log.jsonl`
        （`scripts/record_trade.py`），5% 單筆與 ETF 槓桿 cap 由 `risk/hard_caps.py` 在寫入前檢查
        ——那三個 blocker 碼（`single_position_nav_cap_reached`／`etf_leverage_nominal_cap_reached`／
        `etf_leverage_effective_cap_reached`）與七天凍結時效原本住在這裡，隨研究側一起搬走。
        簽名保留是為了讓歷史 payload 與文件指得回來。
        """
        del selected_weight, decided_at, reason, confirmation_ref, approved_action_id
        del force_override, user_sized
        raise FrozenStoreError(
            f"Decision Store is frozen (2026-09-22, G12): the live choice for {decision_id} must be "
            "recorded via scripts/record_trade.py (trade_log), which enforces the hard caps in risk/hard_caps.py"
        )

    def record_live_fill(
        self,
        *,
        decision_id: str,
        execution_ref: str,
        shares: float,
        price: float,
        currency: str,
        executed_at: str,
    ) -> str:
        """frozen 2026-09-22（G12）：成交回報不再寫進舊店，呼叫一律拒絕（見 `record_live_choice`）。"""
        del execution_ref, shares, price, currency, executed_at
        raise FrozenStoreError(
            f"Decision Store is frozen (2026-09-22, G12): the live fill for {decision_id} must be "
            "recorded via scripts/record_trade.py (trade_log)"
        )

    def current_lifecycle(self, cohort_id: str) -> LifecycleResult:
        row = self._conn.execute(
            """
            SELECT cohort_id, epoch, status, review_due_at, terminal_event_id
            FROM probe_lifecycle_epochs WHERE cohort_id = ?
            ORDER BY epoch DESC LIMIT 1
            """,
            (cohort_id,),
        ).fetchone()
        if row is None:
            cohort = self._conn.execute(
                "SELECT 1 FROM decision_cohorts WHERE cohort_id = ?", (cohort_id,)
            ).fetchone()
            if cohort is None:
                raise KeyError(f"cohort not found: {cohort_id}")
            return LifecycleResult(cohort_id, 1, "active", None, None)
        return LifecycleResult(
            cohort_id=str(row["cohort_id"]),
            epoch=int(row["epoch"]),
            status=str(row["status"]),
            review_due_at=row["review_due_at"],
            lifecycle_event_id=row["terminal_event_id"],
        )

    def lifecycle_invariant_violations(self) -> list[str]:
        violations: list[str] = []
        rows = self._conn.execute(
            """
            SELECT e.cohort_id, e.epoch, e.status, o.outcome_id
            FROM probe_lifecycle_epochs e
            LEFT JOIN outcome_envelopes o
              ON o.cohort_id = e.cohort_id AND o.epoch = e.epoch
            """
        )
        terminal = {"promoted", "rejected", "expired", "revised"}
        for row in rows:
            if row["status"] in terminal and row["outcome_id"] is None:
                violations.append(
                    f"terminal_without_outcome:{row['cohort_id']}:{row['epoch']}"
                )
            if row["status"] not in terminal and row["outcome_id"] is not None:
                violations.append(
                    f"outcome_on_nonterminal:{row['cohort_id']}:{row['epoch']}"
                )
        return violations
