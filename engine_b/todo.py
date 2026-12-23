"""統一待辦池（廣義 pq2）——所有需要使用者決策的事，一個編號空間。

設計原則（2026-07-26 校正）：
- **單一核准收件匣：** prepared Research Action 入圖、決策複查、thesis 到期、
  Sheet-only 持股與手動 authority 問題收斂到這一個池。Raw／triaged leads 屬 pq1 工作佇列，
  routine 先自動 trace＋extract；只有 prepared 結果才進 pq2，避免同一題問使用者兩次。
- **編號持久：** `n` 在項目首次進池時指派，直到 resolve 才釋放。**不因排序或當日
  狀態重算**——否則你隔天回「3 go」會指到別的東西（正確性風險，不只是體驗問題）。
- **池是狀態，report 是敘事：** daily brief 不留檔；稽核價值由本池的 append-only
  `log`（何時提出、你怎麼決定、理由）承擔。
- 本模組只做池的機制（純標準庫）；各來源的蒐集在 CLI／composer 層注入，避免
  engine_b 反向依賴 Engine A/C/D。

pq1／pq2 定義見 CONCEPTS.md。
"""
from __future__ import annotations

import json
import os
import re
import sys
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from engine_b.writer_lock import require_interactive_owner

SCHEMA_VERSION = "1"

_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_POOL_PATH = _ROOT / "library" / "leads" / "todo_pool.json"

# 項目類型 → 該類型的 `go` 代表什麼動作（type-aware dispatch 的權威對照）。
# ⚠ **2026-09-22（Phase 0 Step 0a.4）：`decision_review` 與 `sheet_only_holding` 改成 legacy 標記。**
# 兩個 kind **不刪 key**——池裡的歷史項目仍是這兩個 type，讀取端必須認得（否則舊項目會變成
# 「查不到了」，而那不是合法 lifecycle，INV-3）；`GO_AUTHORIZATION` 的鍵也由測試斷言與這裡一致。
# 停的是**鑄號**：`SOURCE_COLLECTORS` 不再登記 decisions collector，所以不會再有新項目進來。
ITEM_TYPES: dict[str, str] = {
    "lead_research": "（legacy）已移回自動 pq1，不再建立新項目",
    "ra_admission": "核准入圖（Research Action apply）",
    "decision_review": "（legacy）機制退役（Phase 0／G12），不再建立新項目",
    # 2026-10-07 使用者（「隔離一區讓我知道 也不要讓我直接 go 提供文件才算 go」）：10-06 起 trace_requires_user 一律是
    # 「向你要文件」，所以這個類型＝向你要文件——不在「待你決定」裡、`todo dispatch` 必須附 `--doc` 才排回 pq1。
    "source_trace_review": "向你要文件：提供文件才算 go（`todo dispatch <n> --doc <檔案或網址>` 排回 pq1 讀完交報告）；拿不到就 drop",
    "thesis_lifecycle": "本機複查 thesis 並手動更新 lifecycle.json",
    "sheet_only_holding": "（legacy）機制退役（Phase 0），不再建立新項目；Sheet 有而敘事沒有的持股改列候選板「已持有、缺敘事」（Phase 3）",
    "engine_c_observation": "核准把人工觀測寫入 Engine C append-only ledger",
    "thesis_mutation": "核准 thesis lifecycle 變更（revise／retire／watch）",
    "watch_decision": ("假設型等沒有自己複查週期的 watch 到期、沒對照到：續等（resolve <n> --verb pending --until <日期>）、"
                       "放棄（drop）；研究後發現已發生 → go（receipt 帶 outcome:touched＋研究結果、--quote 原文）。"
                       "thesis／讀圖的反證到期不在這裡——併進 thesis 複查與節點重讀"),
    "manual": "依 hint 執行",
}

# 每個 pq2 類型的 `go` 究竟授權什麼、以及**最相鄰的哪一步不在授權內**。
#
# ⚠ 「不含」欄不是修辭。`AGENTS.md` 反覆寫過同一件事（研究 `go` 不代表入圖、
# 入圖 `go` 不代表 thesis mutation、任何 `go` 都不代表 live），但那些句子散在政策檔裡，
# 每個消費端都得自己回想一次——而回想錯的方向永遠是「以為授權比較寬」。
# 分類有 SSOT 就要跟著資料走到需要它的地方（L16）：掛在 item 上，brief 就不必記得。
#
# 鍵必須與 `ITEM_TYPES` 完全一致，由 `tests/test_engine_b_todo.py` 斷言——
# 新增一個類型時會被強迫決定它的授權邊界，而不是預設繼承某個較寬的。
GO_AUTHORIZATION: dict[str, tuple[str, str]] = {
    "lead_research": ("（legacy）不再建立新項目", "任何 authority mutation"),
    "ra_admission": ("exact graph admission（Research Action apply）", "thesis mutation 與 live"),
    "decision_review": ("（legacy）不再建立新項目", "任何 authority mutation"),
    "source_trace_review": ("提供文件才算 go：你給文件、我讀完交報告", "付費、提高 evidence tier 與入圖"),
    "thesis_lifecycle": ("本機複查該 thesis；go／drop 後它名下列出的反證續盯到下一個核查點、判定觸及的標已處置並續盯（A7）",
                         "自動改 lifecycle 或入圖"),
    "sheet_only_holding": ("（legacy）不再建立新項目", "任何部位動作"),
    "engine_c_observation": ("寫入 Engine C append-only ledger", "入圖與 thesis mutation"),
    "thesis_mutation": ("該筆 thesis lifecycle 變更", "入圖與 live"),
    # Phase 1 Step 1.7（定案 #4）：永不列入常規授權——它真正要你答的是續等或放棄，自動 go 會讓重問消失。
    "watch_decision": ("記下研究結論「條件已被觸及」（附研究結果與原文）→ 交給假設對照接手（watch 回 fired）",
                       "任何 authority mutation（入圖、Engine C 判讀、thesis mutation、live）；"
                       "研究本身不在 go 裡（要研究就在互動 session 說）；條件沒被觸及不得 go（續等或 drop）"),
    "manual": ("依 hint 執行的 exact 動作", "hint 未載明的任何動作"),
}


def go_authorization(item_type: str) -> dict[str, str]:
    """回傳這個類型的 `go` 授權邊界，供決策行的「go = …，不含 …」使用。"""

    authorizes, excludes = GO_AUTHORIZATION.get(
        item_type, ("依 hint 執行的 exact 動作", "hint 未載明的任何動作")
    )
    return {"go_authorizes": authorizes, "go_excludes": excludes}


def go_plain(item_type: str) -> dict[str, str]:
    """同一條邊界的白話版（`GO_PLAIN`）；不認得的類型退回 manual 那一條（與 `go_authorization` 的預設同一個方向）。"""

    authorizes, excludes = GO_PLAIN.get(item_type, GO_PLAIN["manual"])
    return {"go": authorizes, "excludes": excludes}


# 同一條邊界的白話版——給手機上的短版（2026-10-28 使用者核可的排版：「go＝把這一包寫進圖／不含：改敘事或 thesis、下單」）。
# 不是另一套授權：範圍與上表逐條相同，只把 authority 術語換成動作（入圖＝寫進圖、live＝下單）；「不含」仍逐項寫出最相鄰的
# 未授權動作（AGENTS「決策行的不含欄」）。鍵必須與 GO_AUTHORIZATION 一致（測試守）。
GO_PLAIN: dict[str, tuple[str, str]] = {
    "lead_research": ("（舊類型，不再建立）", "任何寫入"),
    "ra_admission": ("把這一包寫進圖", "改敘事或 thesis、下單"),
    "decision_review": ("（舊類型，不再建立）", "任何寫入"),
    "source_trace_review": ("你給文件、我讀完交報告", "付費、提高證據等級、寫進圖"),
    "thesis_lifecycle": ("我複查這份 thesis，名下反證續盯到下一個核查點", "自動改 thesis 狀態、寫進圖"),
    "sheet_only_holding": ("（舊類型，不再建立）", "任何部位動作"),
    "engine_c_observation": ("把這筆判讀記進只能追加的帳本", "寫進圖、改 thesis"),
    "thesis_mutation": ("改這份 thesis 的狀態", "寫進圖、下單"),
    "watch_decision": ("記下「條件已被觸及」，交給假設對照",
                       "寫進圖、判讀寫入、改 thesis、下單；研究本身不在 go 裡"),
    "manual": ("照這一項寫明的動作做", "沒寫明的任何動作"),
}


VERBS = ("go", "drop", "pending")

_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_GIT_COMMIT_RE = re.compile(r"^[0-9a-f]{40}$")


class TodoError(ValueError):
    """未知編號、未知類型或非法操作。"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def empty_pool() -> dict[str, Any]:
    return {"schema_version": SCHEMA_VERSION, "next_n": 1, "items": [], "log": []}


def load(path: Path | str = DEFAULT_POOL_PATH) -> dict[str, Any]:
    p = Path(path)
    from engine_b.registry_io import load as load_snapshot
    data = load_snapshot(p, empty_pool())
    if not isinstance(data, dict) or "items" not in data:
        raise ValueError(f"todo pool 格式非法：{p}")
    data.setdefault("schema_version", SCHEMA_VERSION)
    data.setdefault("next_n", 1)
    data.setdefault("items", [])
    data.setdefault("log", [])
    return data


def save(pool: Mapping[str, Any], path: Path | str = DEFAULT_POOL_PATH) -> None:
    """Atomic 寫檔，沿用 repo 慣例（tempfile + fsync + os.replace）。"""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    handle = tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=p.parent,
        prefix=f".{p.name}.stage-", suffix=".tmp", delete=False,
    )
    temp_path = Path(handle.name)
    try:
        with handle:
            json.dump(pool, handle, ensure_ascii=False, sort_keys=True, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        from engine_b.registry_io import replace
        replace(temp_path, p, pool)
    finally:
        temp_path.unlink(missing_ok=True)


def active_items(pool: Mapping[str, Any]) -> list[dict[str, Any]]:
    """未 resolve 的項目，依編號排序。"""
    return sorted(
        (i for i in pool["items"] if not i.get("resolved_at")),
        key=lambda i: i["n"],
    )


#: 「向你要文件」的 pq2 類型（2026-10-07 使用者：「隔離一區讓我知道 也不要讓我直接 go 提供文件才算 go」）。
#: 唯一判斷住這裡（L16）：心跳、每日訊息、快照都用 `document_requests()`／`actionable_items()`，不各自比對 type。
DOCUMENT_REQUEST_TYPES = frozenset({"source_trace_review"})


def is_document_request(item: Mapping[str, Any]) -> bool:
    return str(item.get("type")) in DOCUMENT_REQUEST_TYPES


def _awaiting_user(pool: Mapping[str, Any]) -> list[dict[str, Any]]:
    """球在使用者手上的全部項目；已 dispatch 的 pq1 job 仍 active 但不重複詢問，等世界（waiting_on）的也不算。"""

    return [
        item for item in active_items(pool)
        if not item.get("waiting_on")
        and item.get("dispatch_status") not in {
            "queued", "researching", "awaiting_approval"
        }
    ]


def actionable_items(pool: Mapping[str, Any]) -> list[dict[str, Any]]:
    """尚需使用者**決定**的項目（「球在你」的唯一來源）。

    2026-10-07 起不含「向你要文件」：那一區另列（`document_requests`），因為它要的是你手上的文件，
    不是一個 go／drop 的決定——使用者原話「隔離一區讓我知道 也不要讓我直接 go 提供文件才算 go」。"""

    items = [item for item in _awaiting_user(pool) if not is_document_request(item)]
    if not any(i["type"] == "ra_admission" and (i.get("recommendation") or {}).get("verb") == "go"
               for i in items):
        return items
    # 心跳和短版都從這裡取建議。抽查中斷或發現缺陷時，不把舊的 go 複製給使用者。
    # 不改原建議、人工決定權或結案紀錄。覆核結果只讀既有抽查帳。
    from engine_b import admission_audit

    try:
        rows, problems = admission_audit.load_ledger()
    except (OSError, ValueError):
        rows, problems = [], ["讀取失敗"]
    pending = {s["n"] for s in admission_audit.audit_states(pool["items"], rows)
               if s["state"] == "sampled_unreviewed"}
    defects = {r.n: r.defects[0] for r in rows if r.verdict == "有缺陷"}
    for idx, item in enumerate(items):
        rec = item.get("recommendation") or {}
        if item["type"] != "ra_admission" or rec.get("verb") != "go":
            continue
        n = item["n"]
        if n in defects or n in pending or problems:
            why = "抽查帳無法核對" if problems else "抽查待核"
            if n in defects:
                why = "抽查有缺陷，待更正：" + defects[n][:120]
            items[idx] = {**item, "recommendation": {"judgment": why + "。暫不建議核准"}}
    return items


def document_requests(pool: Mapping[str, Any]) -> list[dict[str, Any]]:
    """向你要文件、而且還沒提供的那幾筆（隔離一區；提供文件才算 go，`todo dispatch <n> --doc …`）。"""

    return [item for item in _awaiting_user(pool) if is_document_request(item)]


#: 同時開著的文件請求上限 K（2026-10-30 使用者「好 可以」定 5：注意力預算，照 G7 每日硬上限的形狀；failure log #117）。
#: **程式只印不擋**：上限由 research-drain 執行（額度滿了只在敘事標 `missing_kind=user_document`、不鑄）。
DOCUMENT_REQUEST_DISPLAY_LIMIT = 5


def _flips_state(item: Mapping[str, Any]) -> bool:
    return str(item.get("flips_state") or "").strip().lower() in {"1", "true", "yes"}


def document_request_order(items: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """③b 的順序：拿到就能翻候選狀態（可開／不要）的先，再按開口時間（最早開的先）——不是分數，不跨檔比研究價值。"""
    return sorted((dict(i) for i in items),
                  key=lambda i: (not _flips_state(i), str(i.get("added_at") or ""), int(i["n"])))


def group_document_requests(items: Iterable[Mapping[str, Any]]) -> list[tuple[str, list[dict[str, Any]]]]:
    """按管道分組（元大／凱基／嘉信／IB…，lead ref `trace_review_channel`）；沒標的歸「未標管道」。保持傳入順序。"""
    groups: dict[str, list[dict[str, Any]]] = {}
    for item in items:
        groups.setdefault(str(item.get("channel") or "未標管道"), []).append(dict(item))
    return list(groups.items())


def document_request_subject(item: Mapping[str, Any]) -> str:
    """分組行裡的主詞：標題開頭的「公司（代號）」；沒有括號就取標題前 12 字——不印 `co:*`（AGENTS：不假設使用者能還原主詞）。"""
    title = " ".join(str(item.get("title") or "").split()).removeprefix("向你要文件：")
    match = re.match(r"^(.{1,28}?[（(][^）)]{1,12}[）)])", title)        # 「CECO Environmental（CECO）」要裝得下
    return match.group(1) if match else title[:12]


def document_request_cell(item: Mapping[str, Any]) -> str:
    """分組行的一格：`[n] 主詞 搜「…」 日期區間`（搜尋字與日期區間來自 lead refs；沒標就只印主詞）。"""
    bits = [f"[{item['n']}] {document_request_subject(item)}"]
    if item.get("search"):
        bits.append(f"搜「{item['search']}」")
    if item.get("window"):
        bits.append(str(item["window"]))
    if _flips_state(item):
        bits.append("拿到能翻候選狀態")
    return " ".join(bits)


def _resolution_verb(item: Mapping[str, Any]) -> str | None:
    res = item.get("resolution")
    return str(res.get("verb")) if isinstance(res, Mapping) else (str(res) if res else None)


def document_request_scorecard(pool: Mapping[str, Any], *, state_by_company: Mapping[str, str] | None
                               ) -> dict[str, int | None]:
    """文件請求計分（ROADMAP「缺 X 三分法與文件請求上限」⑤，2026-10-30）——只數池裡 `source_trace_review` 的終局，不判好壞：
    開了／你給了（`user_document`）／沒有（drop）／還在等（未結案）／讀完交報告（dispatch completed）／之後候選狀態不再是缺 X
    （結案且標了公司的，對照候選板現行分組——只對照、不證明是文件解的）／未標公司（算不進最後一格的）。
    `state_by_company`＝None 時最後一格回 None（候選板沒讀到＝未算，不是 0）。"""
    items = [i for i in pool.get("items") or () if is_document_request(i)]
    out: dict[str, int | None] = {
        "opened": len(items), "given": sum(1 for i in items if i.get("user_document")),
        "dropped": sum(1 for i in items if _resolution_verb(i) == "drop"),
        "waiting": sum(1 for i in items if not i.get("resolved_at")),
        "reported": sum(1 for i in items if i.get("dispatch_status") == "completed"),
        "untagged": sum(1 for i in items if not i.get("company_id")),
    }
    tagged = [i for i in items if i.get("company_id") and i.get("resolved_at")]
    out["state_changed"] = (None if state_by_company is None else
                            sum(1 for i in tagged if state_by_company.get(str(i["company_id"])) not in (None, "missing")))
    return out


def _key(item_type: str, ref_id: str) -> tuple[str, str]:
    return (item_type, ref_id)


def upsert(
    pool: dict[str, Any],
    *,
    item_type: str,
    ref_id: str,
    title: str,
    hint: str = "",
    source: str = "",
    at: str | None = None,
) -> dict[str, Any]:
    """加入或更新一個項目。冪等：同 (type, ref_id) 已在池中且未 resolve 就只更新
    顯示欄位、**保留原編號**（編號持久是本池的核心不變式）。"""
    if item_type not in ITEM_TYPES:
        raise TodoError(f"未知項目類型：{item_type}")
    if not str(ref_id).strip():
        raise TodoError("ref_id 不可為空")
    for item in pool["items"]:
        if _key(item["type"], item["ref_id"]) == _key(item_type, ref_id) and not item.get("resolved_at"):
            item["title"] = title or item["title"]
            if hint:
                item["hint"] = hint
            return item
    item = {
        "n": int(pool["next_n"]),
        "type": item_type,
        "ref_id": str(ref_id),
        "title": title,
        "hint": hint or ITEM_TYPES[item_type],
        "source": source,
        "added_at": at or _now(),
        "resolved_at": None,
        "resolution": None,
        "reason": None,
    }
    pool["next_n"] = int(pool["next_n"]) + 1
    pool["items"].append(item)
    return item


def get(pool: Mapping[str, Any], n: int) -> dict[str, Any]:
    for item in pool["items"]:
        if item["n"] == int(n) and not item.get("resolved_at"):
            return item
    raise TodoError(f"編號 {n} 不存在或已處理")


#: 寫在編號上的建議（2026-10-08 使用者：「待我決定的批次回覆 一樣就要給我單行可複製建議的操作」）。
RECOMMENDATION_KEY = "recommendation"
#: 入圖包的第一行（盲點修法第 20 條②，2026-11-03；使用者 11-02「我很相信你的建議，你該怎麼替我把關?」）：包裡要你判斷的
#: 那一句（「這算不算」），沒有判斷成分的宣告 `MECHANICAL`。寫在建議裡、跟著建議覆蓋；**未宣告一律當要你判斷**
#: （AGENTS gate 判準「未宣告一律當 judgment」）。短版 ③、心跳段 3、`todo list` 都由 `judgment_text` 印同一句（L16）。
JUDGMENT_KEY = "judgment"
MECHANICAL = "純機械"
JUDGMENT_TYPES = frozenset({"ra_admission"})


def judgment_text(item: Mapping[str, Any]) -> str | None:
    """入圖包第一行要印的字；不是入圖包回 None。沒寫的照說沒寫——它會自己現形，不是空白。"""
    if str(item.get("type") or "") not in JUDGMENT_TYPES:
        return None
    said = " ".join(str((item.get(RECOMMENDATION_KEY) or {}).get(JUDGMENT_KEY) or "").split())
    if said == MECHANICAL:
        return f"{MECHANICAL}（沒有要你判斷的成分）"
    return f"要你判斷：{said}" if said else "要你判斷：沒寫（未宣告一律當要你判斷）"


def recommend(pool: Mapping[str, Any], n: int, verb: str, *, reason: str, judgment: str | None = None,
              at: str | None = None) -> dict[str, Any]:
    """鑄號的 session 把它對這個編號的建議寫上去（動詞＋一句理由）；心跳與 daily 短版照抄，組出可直接複製的批次那一行。

    **建議不是授權**：不 resolve、不改任何狀態，使用者回 go／drop 才算數。理由要答得出「go 會讓哪個數字變」，drop 要附
    查過 pool 現值的查證命令（AGENTS「建議只由 ground truth 導出」）。向你要文件那一區不收建議——提供文件才算 go。
    同一個編號再寫一次＝覆蓋（建議跟著最新的研究走），舊的那筆留在 `history`。
    入圖包（`JUDGMENT_TYPES`）必帶 `judgment`：要你判斷的一句，或 `MECHANICAL`；其他類型不收（只有入圖包有這一行）。"""
    if verb not in VERBS:
        raise TodoError(f"建議的動詞只收 {VERBS}（收到 {verb!r}）")
    text = " ".join(str(reason or "").split())
    if not text:
        raise TodoError("建議要附一句理由（go 會讓哪個數字變；drop 附查證命令）")
    item = get(pool, n)
    if item.get("type") == "source_trace_review":
        raise TodoError(f"[{n}] 是向你要文件：提供文件才算 go，不寫建議")
    said = " ".join(str(judgment or "").split())
    if str(item.get("type") or "") in JUDGMENT_TYPES:
        if not said:
            raise TodoError(f"[{n}] 是入圖包：要附「要你判斷的一句」（--judgment），沒有判斷成分就標 --mechanical")
    elif said:
        raise TodoError(f"[{n}] 不是入圖包：「要你判斷的一句」只寫在入圖包上")
    old = item.get(RECOMMENDATION_KEY)
    if old:
        item.setdefault("history", []).append({"at": at or _now(), "event": "recommendation_replaced", "old": old})
    item[RECOMMENDATION_KEY] = {"verb": verb, "reason": text, "at": at or _now(), **({JUDGMENT_KEY: said} if said else {})}
    return item


def _receipt_fields(receipt: str) -> dict[str, str]:
    """解析 `key:value;key:value` receipt；拒絕空值與重複欄位。"""

    fields: dict[str, str] = {}
    for part in receipt.split(";"):
        key, separator, value = part.partition(":")
        key = key.strip()
        value = value.strip()
        if not separator or not key or not value:
            raise TodoError("receipt 必須是非空的 key:value（多欄以分號分隔）")
        if key in fields:
            raise TodoError(f"receipt 欄位重複：{key}")
        fields[key] = value
    return fields


def _validate_go_receipt(item: Mapping[str, Any], receipt: str) -> None:
    """依 pq2 類型驗證完成 receipt；推薦或 transcript 都不是 authority。"""

    item_type = str(item["type"])
    if item_type == "lead_research":
        raise TodoError("legacy lead 不得在 pq2 go；請先執行 todo sync 移回 pq1")
    if item_type in {"decision_review", "sheet_only_holding"}:
        # ⚠ 2026-09-23（Phase 0 Step 0b.4）：兩個 legacy kind 的 go 語意（dispatch／reassess／
        # decision receipt）隨 decision_lab 研究側退役。池裡若還有歷史項目只能 drop。
        raise TodoError(f"{item_type} 是 legacy 型（Phase 0 機制退役）：不得 go；歷史項目請 drop")

    if item_type == "thesis_mutation":
        raise TodoError(
            "thesis_mutation 不得 bare go；請用 "
            "`todo complete-thesis-mutation <編號>` 執行寫入"
        )

    if item_type == "engine_c_observation":
        raise TodoError(
            "engine_c_observation 不得 bare go；請用 "
            "`todo complete-observation <編號>` 執行寫入並取得 observation receipt"
        )

    if item_type == "source_trace_review":
        if item.get("dispatch_status") not in {"completed", "parked"}:
            raise TodoError("source_trace_review 不得 bare go；請先 dispatch 並完成 pq1 checkpoint")
        if not receipt.strip() or receipt != item.get("dispatch_receipt"):
            raise TodoError("source_trace_review receipt 必須等於 terminal pq1 checkpoint receipt")
        if item.get("dispatch_status") == "completed" and not (
            receipt.startswith("action:ra_") or receipt.startswith("graph:")
        ):
            # 兩條入圖路徑都可結案；graph: 的實體存在性已在
            # checkpoint_source_trace_review 驗過（extractions/<doc_id>.json 必須存在，
            # 且 lead 必須 applied），此處只認前綴，不重複那道檢查。
            raise TodoError(
                "completed source_trace_review 必須附 action:<ra_id> 或 graph:<source_doc> receipt"
            )
        if item.get("dispatch_status") == "parked" and not receipt.startswith("trace:"):
            raise TodoError("parked source_trace_review 必須附 trace outcome receipt")
        return

    if item_type == "watch_decision":
        raise TodoError("watch_decision 的 go 由 resolve 依 watch 狀態驗證（_resolve_watch_decision），不走這裡")

    frozen = item.get(FROZEN_SPEC_KEY)
    if frozen:
        # Phase 3 Step 3.3：帶凍結 spec 的 manual 項（主題等權組成分）——go 之後唯一的寫入入口是 complete-*，
        # 它讀**凍結的那一份**、比對 digest 才寫。bare go（或手打一個 authority:…;ref:… receipt）證明不了
        # 使用者 go 的就是寫進去的那一份（比照 engine_c_observation／ra_admission）。
        # 指令跟著 kind 走（2026-10-08 R2 非阻擋 #1：名冊批次加入之後，原本寫死的 complete-theme-cohort 會把人導錯）
        command = _FROZEN_SPEC_COMMANDS.get(str(frozen.get("kind")), "complete-<kind>")
        raise TodoError(
            f"[{item.get('n')}] 帶凍結 spec（{frozen.get('kind')}）：不得 bare go；請用 "
            f"`todo {command} <編號>` 讀凍結 spec、比對 digest 後寫入並結案")

    if not receipt.strip():
        raise TodoError(f"{item_type} go 必須附 underlying authority receipt")
    fields = _receipt_fields(receipt)

    if item_type == "ra_admission":
        # ⚠ 2026-09-23（Phase 0 Step 0b.4）：receipt 不再帶 `cohort`——Decision cohort handoff
        # 隨 decision_lab 研究側退役；入圖本身已 durable，pq2 授權的就是入圖。
        if set(fields) != {"action", "digest", "commit"}:
            raise TodoError("ra_admission receipt 必須含 action、digest、commit")
        if fields["action"] != item["ref_id"]:
            raise TodoError("ra_admission receipt 的 action 不符 exact pq2 item")
        if not _SHA256_RE.fullmatch(fields["digest"]):
            raise TodoError("ra_admission receipt digest 必須是 64 位 sha256")
        if fields["commit"] != "not_required" and not _GIT_COMMIT_RE.fullmatch(fields["commit"]):
            raise TodoError("ra_admission receipt commit 必須是 40 位 Git SHA 或 not_required")
        completion = item.get("completion_authority") or {}
        if (
            completion.get("action_digest") != fields["digest"]
            or completion.get("commit") != fields["commit"]
        ):
            raise TodoError("請用 todo complete-ra 驗證 apply／publish 後再結案")
        return

    if item_type == "thesis_lifecycle":
        if set(fields) != {"lifecycle", "commit"}:
            raise TodoError("thesis_lifecycle receipt 必須含 lifecycle 與 commit")
        if fields["lifecycle"] != item["ref_id"] or not _GIT_COMMIT_RE.fullmatch(fields["commit"]):
            raise TodoError("thesis_lifecycle receipt 必須對應 exact thesis 與 40 位 Git SHA")
        return

    if item_type == "manual":
        if set(fields) != {"authority", "ref"}:
            raise TodoError("manual receipt 必須含 authority:<kind>;ref:<underlying_id>")
        return


    raise TodoError(f"尚未定義 {item_type} 的 go receipt contract")


def resolve(
    pool: dict[str, Any],
    n: int,
    verb: str,
    *,
    reason: str = "",
    receipt: str = "",
    at: str | None = None,
    until: str | None = None,
    trigger: str | None = None,
    event_type: str | None = None,
    quote: str | None = None,
    watch: str | None = None,
    _skip_receipt_validation: bool = False,
) -> dict[str, Any]:
    """以動詞處理一個編號。`pending` 不 resolve（明確 defer，留在池中）。

    `pending` 可帶 `until`（日期）或 `trigger`（事件描述）。帶了觸發條件的項目會被
    歸入「等事件」而非「等你決定」——它仍在池中可稽核，但在觸發之前不佔用決策注意力。
    這是使用者明確表達的等待，優先於由 blocker 自動推導的分類。
    ⚠ 2026-09-26（Phase 2 Step 2.9a）：`trigger` 必須同時帶 `until`，或 `watch`（一筆會叫醒這個編號的
    Event Watch：`wake_pq2`＝這個編號、仍在等、有到期）——散文 trigger 沒有到期（INV-2）。
    既有未結案項目不回溯改寫（它們在寫入當下合法）。
    """
    if verb not in VERBS:
        raise TodoError(f"未知動詞：{verb}（可用：{', '.join(VERBS)}）")
    item = get(pool, n)
    # 已由人提供文件的追源案可在原 checkpoint 交收據結案。排程不能代行其餘 pq2 決定。
    if not (item["type"] == "source_trace_review" and verb == "go" and not _skip_receipt_validation):
        require_interactive_owner()
    if (until or trigger or event_type) and verb != "pending":
        raise TodoError("until／trigger／event-type 只適用於 pending")
    if item["type"] == "watch_decision":
        if _skip_receipt_validation:
            raise TodoError("watch_decision 沒有 complete-* 入口")
        return _resolve_watch_decision(pool, item, verb, reason=reason, receipt=receipt, quote=quote, at=at,
                                       until=until, trigger=trigger, event_type=event_type)
    if quote:
        raise TodoError("--quote 只用在 watch_decision 的 go（outcome:touched 的原文）")
    if verb == "go" and not _skip_receipt_validation:
        # 只有已完成 underlying 寫入的 complete-* 入口才略過——它自己就是收據來源。
        _validate_go_receipt(item, receipt)
    if event_type and not trigger:
        raise TodoError("event-type 必須搭配人類可讀的 trigger")
    if watch and verb != "pending":
        raise TodoError("--watch 只適用於 pending")
    if verb == "pending" and trigger and not until and not watch:
        # Phase 1 待決 #13（Phase 2 Step 2.9a）：只帶散文 trigger 的等待沒有到期——事件永遠不發生就永遠躺在
        # 「等事件」（INV-2：每個等待都必須有到期）。兩種正確寫法都讓它會自己回來。
        raise TodoError(
            f"pending --trigger 必須同時帶到期或綁一筆會叫醒它的 watch（INV-2：每個等待都要有到期）：\n"
            f"  ① python -m engine_b.todo resolve {item['n']} --verb pending --trigger \"{trigger}\" --until <日期>\n"
            f"  ② python -m engine_b.event_watch add ... --wake-pq2 {item['n']} --expires <日期>，再\n"
            f"     python -m engine_b.todo resolve {item['n']} --verb pending --trigger \"{trigger}\" --watch <ew_id>")
    if watch:
        _check_bound_watch(item, watch)
    stamp = at or _now()
    if verb == "pending":
        item["deferred_at"] = stamp
        if until or trigger or watch:
            item["waiting_on"] = {
                "until": until or None,
                "trigger": trigger or None,
                "reason": reason or None,
                "set_at": stamp,
                **({"event_type": event_type} if event_type else {}),
                **({"watch_id": watch} if watch else {}),
            }
        else:
            # 無條件 pending 的語意是「尚待人工決定」，不是沿用上一輪的外部事件。
            # 舊行為會保留既有 waiting_on，讓一個已知可由人現在判斷的項目永久躺在
            # 「等事件」區；人工判讀因而被錯當成外部觸發。明確不帶 until／trigger
            # 時清除舊條件，保留 stable 編號並回到決策佇列。
            item.pop("waiting_on", None)
    else:
        item.pop("waiting_on", None)
        item["resolved_at"] = stamp
        item["resolution"] = verb
        item["reason"] = reason or None
        item["receipt"] = receipt or None
        if item["type"] == "thesis_lifecycle" and verb in ("go", "drop"):
            _mark_disproof_handled(item, verb, stamp)
        if item["type"] == "engine_c_observation" and verb == "drop":
            # 提案是 content-addressed 的凍結物件：drop 就是對這一份的決定——提案跟著結案，下次 sync 才不會換號重生
            # （2026-10-14 取代鏈 A 補的對稱面；觀測提案原本也會換號重生）
            from engine_c import pending_observations

            try:
                record = pending_observations.read(str(item["ref_id"]))
                if record is not None and record.get("state") == "pending":
                    pending_observations.mark_dropped(str(item["ref_id"]), reason=reason or "使用者 drop")
            except pending_observations.ProposalError:
                pass                                   # ref_id 不是提案形狀（舊資料）：drop 本身照樣成立
    pool["log"].append({
        "at": stamp, "n": item["n"], "type": item["type"],
        "ref_id": item["ref_id"], "verb": verb, "reason": reason or None,
        "receipt": receipt or None,
    })
    return item


_WATCH_DECISION_EVIDENCE_KEYS = frozenset({"lead", "report", "watch"})
_WATCH_DECISION_OUTCOMES = ("touched", "not_touched")
#: report 收據只收研究產出所在的目錄（R2-b NB-5：`report:AGENTS.md` 這種「存在但不是研究結果」的檔案不算）
_WATCH_DECISION_REPORT_ROOTS = ("docs/reports/", "thesis/")   # R2-b 第三輪 NB3-6：library/private 的 state 檔含所有 watch_id


def _validate_watch_decision_go(receipt: str, *, quote: str | None, watch: Mapping[str, Any]) -> dict[str, str]:
    """`watch_decision` 的 go＝「研究結論：條件已被觸及」（R2-b B2）。收據要**指得回這次到期之後的研究結果**：

    - `outcome:touched` 必填（`not_touched` 不是 go：續等或 drop）；`--quote` 必填（文件逐字；L18）。
    - 至少一項 `lead:<id>`（leads store 有、且**首次出現**不早於這次到期日）／`report:<路徑>`（在
      `_WATCH_DECISION_REPORT_ROOTS` 之下的 `.md`、內文提到這個 watch_id）／`watch:<id>`（不是自己、非 consumed、建立不早於到期日）。
    """
    if not receipt.strip():
        raise TodoError('watch_decision 的 go 必須附研究結論與結果：--receipt "outcome:touched;report:<路徑>" '
                        '--quote "<原文>"（批次語法的 bare go 一律拒絕；條件沒被觸及就續等或 drop）')
    fields = _receipt_fields(receipt)
    unknown = set(fields) - _WATCH_DECISION_EVIDENCE_KEYS - {"outcome"}
    if unknown:
        raise TodoError(f"watch_decision go receipt 不認得的欄位：{sorted(unknown)}（只收 outcome／lead／report／watch）")
    outcome = fields.get("outcome")
    if outcome not in _WATCH_DECISION_OUTCOMES:
        raise TodoError("watch_decision go receipt 必須帶 outcome:touched（研究結論：條件已被觸及）")
    if outcome == "not_touched":
        raise TodoError("條件沒被觸及不是 go：續等用 resolve <n> --verb pending --until <日期>，放棄用 --verb drop")
    if not set(fields) & _WATCH_DECISION_EVIDENCE_KEYS:
        raise TodoError("go 必須附研究結果：lead:<id>／report:<路徑>／watch:<id>")
    if not str(quote or "").strip():
        raise TodoError("outcome:touched 必須附 --quote（文件逐字；L18：標籤要指得回原文）")
    since = str(watch.get("expires") or "")
    if "lead" in fields:
        from engine_b import leads as leads_mod

        lead = (leads_mod.load().get("leads") or {}).get(fields["lead"])
        if lead is None:
            raise TodoError(f"watch_decision receipt 的 lead 不存在：{fields['lead']}")
        # 只認 first_seen：追源重排會改寫 decided_at，舊 lead 會被騙成「剛研究過」（R2-b 重審 NB2-3）
        first_seen = str(lead.get("first_seen") or "")
        if first_seen[:10] < since:
            raise TodoError(f"receipt 的 lead {fields['lead']} 首次出現 {first_seen[:10] or '（無）'} 早於這次到期 {since}"
                            "——要指研究這次到期時找到的產出（或改附 report:）")
    if "report" in fields:
        rel = fields["report"].replace("\\", "/")
        path = (_ROOT / rel).resolve()
        if (not rel.startswith(_WATCH_DECISION_REPORT_ROOTS) or not rel.endswith(".md")
                or not path.is_relative_to(_ROOT.resolve()) or not path.is_file()):
            raise TodoError(f"watch_decision receipt 的 report 必須是 {'／'.join(_WATCH_DECISION_REPORT_ROOTS)} "
                            f"之下存在的檔案：{fields['report']}")
        # 報告要寫到這個 watch（NB2-3：lifecycle.json、兩個月前的報告都會通過「存在」這一關）
        try:
            body = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            body = ""
        if str(watch.get("watch_id")) not in body:
            raise TodoError(f"receipt 的 report 內文沒有提到 {watch.get('watch_id')}——研究結果要寫明它回答的是哪一個等待")
    if "watch" in fields:
        from engine_b import event_watch

        if fields["watch"] == watch.get("watch_id"):
            raise TodoError("receipt 的 watch 不能是這個到期的 watch 自己")
        new = next((w for w in event_watch.load_watches().get("watches") or []
                    if w.get("watch_id") == fields["watch"]), None)
        if new is None or new.get("status") == "consumed" or str(new.get("created_at") or "")[:10] < since:
            raise TodoError(f"receipt 的 watch {fields['watch']} 必須存在、未 consumed、建立不早於這次到期 {since}")
    return fields


def watch_id_of(item: Mapping[str, Any]) -> str:
    """`watch_decision` 的 ref_id 是 `<watch_id>@<expires>`（每個到期事件恰好一個編號）。"""
    return str(item.get("ref_id") or "").split("@", 1)[0]


def _check_bound_watch(item: Mapping[str, Any], watch_id: str) -> None:
    """`pending --watch <ew_id>`：那筆 watch 必須真的會叫醒這個編號（`wake_pq2`＝它、仍在等）。

    綁一筆不會叫醒它的 watch 等於沒綁——事件發生了這個編號也不會回來（INV-4：producer 指得出 consumer）。
    watch 自己有到期（`event_watch.add_watch` 強制），所以這條等待也有到期（INV-2）。
    """
    from engine_b import event_watch

    watch = next((w for w in event_watch.load_watches().get("watches") or ()
                  if w.get("watch_id") == watch_id), None)
    if watch is None:
        raise TodoError(f"--watch {watch_id} 不在 Event Watch registry")
    if int(watch.get("wake_pq2") or 0) != int(item["n"]):
        raise TodoError(f"--watch {watch_id} 叫醒的不是 [{item['n']}]（它的 wake_pq2={watch.get('wake_pq2')}）——"
                        f"先建一筆 `python -m engine_b.event_watch add ... --wake-pq2 {item['n']} --expires <日期>`")
    if watch.get("status") != "active":
        raise TodoError(f"--watch {watch_id} 現況是 {watch.get('status')}，不是在等的 watch")


def _watch_decision_stale(watch: Mapping[str, Any] | None, event_expires: str) -> str | None:
    """這個編號對應的到期事件還在不在（R2-b NB-3）。回傳過時的理由，還在就回 None。"""
    from engine_b import event_watch

    if watch is None:
        return "watch 已不在 registry"
    if watch.get("expiry_resolution"):
        return f"這次到期已處置過（{watch['expiry_resolution'].get('kind')}）"
    if event_expires and str(watch.get("expires")) != event_expires:
        return f"watch 的到期日已變成 {watch.get('expires')}（續等過）"
    if watch.get("status") == "active" and event_watch.past_expiry(watch):
        return None
    if watch.get("status") != "expired":
        return f"watch 現況 {watch.get('status')}"
    return None


def _resolve_watch_decision(pool: dict[str, Any], item: dict[str, Any], verb: str, *, reason: str,
                            receipt: str, quote: str | None, at: str | None, until: str | None,
                            trigger: str | None, event_type: str | None) -> dict[str, Any]:
    """`watch_decision` 的三個動詞（Phase 1 Step 1.7；R2-b 修訂）——**等待只住 registry，不得同時掛在 pq2 的 `waiting_on`**。

    - `pending --until <日期>`＝續等：watch 以新到期日回 active（歷史附加），這個編號結案（`resolution=renewed`）、
      receipt 記新到期日。bare `pending`、`--trigger`、`--event-type` 拒收（L12）；來源已不是現行時拒收（NB-4）。
    - `drop`：watch 記 `expiry_resolution: dropped`。
    - `go`：研究結論「條件已被觸及」（`_validate_watch_decision_go`）→ `event_watch.record_touched`，接手路徑與 judge 同形（B2）。
    - 編號對應的到期事件已過時（watch 已處置／續等過／不在）→ 只准 `drop`，結案成 `stale_event`、不動 registry（NB-3）。
    ⚠ `_mark_source_cleared` 永不自動 resolve，所以結案在這同一個動作裡明確做。
    """
    from engine_b import event_watch

    stamp = at or _now()
    watch_id = watch_id_of(item)
    event_expires = str(item.get("ref_id") or "").partition("@")[2]
    data = event_watch.load_watches()
    watch = next((w for w in data["watches"] if w.get("watch_id") == watch_id), None)
    stale = _watch_decision_stale(watch, event_expires)
    if stale is not None:
        if verb != "drop":
            raise TodoError(f"編號 {item['n']} 對應的到期事件已過時：{stale}——只能 drop 結案（不動 registry）")
        return _close_watch_decision(pool, item, verb, resolution="stale_event", receipt=f"stale:{stale}",
                                     reason=reason, stamp=stamp)
    # 到期當天收集時 watch 還是 active——只標這一筆（NB-9：互動 resolve 不掃整份 registry）
    event_watch.mark_expired(data, only=watch_id)
    try:
        if verb == "pending":
            if trigger or event_type or not until:
                raise TodoError("watch_decision 的 pending 必須帶 --until <日期>：python -m engine_b.todo resolve "
                                f"{item['n']} --verb pending --until <日期>（續等住 registry，不在 pq2 掛等待；"
                                "批次語法帶不了日期；--trigger／--event-type 不適用）；要放棄就 drop")
            from engine_b.disproof import source_is_current

            if not source_is_current(watch):
                raise TodoError("來源已不是現行（memo 換版／thesis retired／讀圖已被取代）——這個條件沒有對象了，drop 即可")
            event_watch.renew(data, watch_id, until=until, n=item["n"])
            resolution, final_receipt = "renewed", f"renewed_until:{until}"
        elif verb == "drop":
            event_watch.resolve_expiry(data, watch_id, {"kind": "dropped", "n": item["n"],
                                                        "reason": reason or None})
            resolution, final_receipt = "drop", None
        else:
            _validate_watch_decision_go(receipt, quote=quote, watch=watch)
            from engine_b.disproof import source_is_current

            if not source_is_current(watch):
                # 續等已有這一道，go 是對稱面（R2-b 重審 NB2-1）：來源換版後判定觸及，沒有任何複查項目接得住
                raise TodoError("來源已不是現行（或 lifecycle 讀不到）——這個條件沒有對象了，drop 即可")
            event_watch.record_touched(data, watch_id, quote=str(quote), note=reason, n=item["n"], receipt=receipt)
            resolution, final_receipt = "go", receipt
    except (event_watch.EventWatchError, ValueError) as exc:
        raise TodoError(str(exc)) from exc
    event_watch.save_watches(data)
    return _close_watch_decision(pool, item, verb, resolution=resolution, receipt=final_receipt,
                                 reason=reason, stamp=stamp)


def _close_watch_decision(pool: dict[str, Any], item: dict[str, Any], verb: str, *, resolution: str,
                          receipt: str | None, reason: str, stamp: str) -> dict[str, Any]:
    item.pop("waiting_on", None)
    item.pop("deferred_at", None)
    item["resolved_at"] = stamp
    item["resolution"] = resolution
    item["reason"] = reason or None
    item["receipt"] = receipt
    pool["log"].append({"at": stamp, "n": item["n"], "type": item["type"], "ref_id": item["ref_id"],
                        "verb": verb, "reason": reason or None, "receipt": receipt})
    return item


#: `awaiting_approval` 的工單在等哪一個 pq2 編號。**結構化欄位，不是 receipt 字串。**
#: 過渡期仍會讀既有 receipt 裡的 `manual_todo:<n>`（那是人手寫的），但新寫入一律走這裡。
AWAITING_GATE_KEY = "awaiting_gate"

#: receipt 裡人手寫的舊式 pointer。只用於讀取既有資料，不是寫入格式。
_LEGACY_GATE_PATTERN = re.compile(r"manual_todo:(\d+)")


def gate_pointer(item: Mapping[str, Any]) -> dict[str, Any] | None:
    """這張工單在等哪個 pq2 編號？回傳 `{"n": int, "origin": ...}` 或 None。

    `origin` 誠實記錄這個 pointer 是**結構化欄位**還是**從舊 receipt 解析出來的**——
    後者是過渡相容，不該被當成同等可靠的紀錄（解析自由字串本來就會漏）。
    """

    structured = item.get(AWAITING_GATE_KEY)
    if isinstance(structured, Mapping) and structured.get("n") is not None:
        return {"n": int(structured["n"]), "origin": "structured"}
    if isinstance(structured, int):
        return {"n": int(structured), "origin": "structured"}
    match = _LEGACY_GATE_PATTERN.search(str(item.get("dispatch_receipt") or ""))
    if match:
        return {"n": int(match.group(1)), "origin": "legacy_receipt"}
    return None


def set_awaiting_gate(pool: dict[str, Any], n: int, gate_n: int | None) -> dict[str, Any]:
    """記錄／清掉這張工單在等的 pq2 編號。"""

    item = get(pool, n)
    if gate_n is None:
        item.pop(AWAITING_GATE_KEY, None)
        return item
    gate_n = int(gate_n)
    if gate_n == int(n):
        raise TodoError(f"[{n}] 不能等自己")
    get(pool, gate_n)  # 指不到的編號直接拋——pointer 必須解析得到（INV-4）
    item[AWAITING_GATE_KEY] = {"n": gate_n, "set_at": _now()}
    return item


def gated_items(pool: Mapping[str, Any]) -> list[dict[str, Any]]:
    """所有停在 `awaiting_approval` 的工單，附上它等的 gate 現況。

    三種結果，下一步完全不同——這正是原本被壓成同一個狀態的三件事：
    - `waiting`：pointer 指得到、那個編號還沒 resolve → 真的在等你，不必動。
    - `gate_resolved`：pointer 指得到、但那個編號**已經 resolve** → gate 沒了，
      工單卻還掛著。下一步是完成 pq1 checkpoint 拿 terminal receipt，不是直接收掉
      （2026-09-10 實測：兩張工單 reassess 後都浮出**不同的**新缺口）。
    - `no_pointer`：說不出在等誰 ＝ 沒有到期，也沒有人會叫醒它（INV-2／INV-4）。
    """

    by_n = {int(i["n"]): i for i in pool.get("items", []) if i.get("n") is not None}
    out: list[dict[str, Any]] = []
    for item in active_items(pool):
        if item.get("dispatch_status") != "awaiting_approval":
            continue
        pointer = gate_pointer(item)
        if pointer is None:
            state = "no_pointer"
            gate = None
        else:
            gate = by_n.get(pointer["n"])
            if gate is None:
                state = "no_pointer"
            elif gate.get("resolution"):
                state = "gate_resolved"
            else:
                state = "waiting"
        out.append({
            "n": int(item["n"]),
            "title": item.get("title"),
            "ref_id": item.get("ref_id"),
            "state": state,
            "gate_n": (pointer or {}).get("n"),
            "gate_origin": (pointer or {}).get("origin"),
            "gate_resolution": (gate or {}).get("resolution"),
            "gate_resolved_at": (gate or {}).get("resolved_at"),
            "dispatch_updated_at": item.get("dispatch_updated_at"),
        })
    return out


#: 常規授權不動的兩種項目：使用者明示 pending 的、與在等世界的（見 config/standing_authorization.json _doc）。
_STANDING_SKIP_DISPATCH = frozenset({"queued", "researching", "awaiting_approval", "completed", "parked"})


def standing_go_candidates(
    pool: Mapping[str, Any],
    *,
    authorization: Any,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """常規授權（佇列段 2b）的成員與被跳過者。判準全部機械：

    - 類型在 `authorized`（config/standing_authorization.json 是唯一 SSOT）；
    - 不在 pq1 in-flight、沒有 terminal receipt；
    - **沒有** `deferred_at`（使用者明示 pending——常規授權不替使用者改決定）；
    - **沒有** `waiting_on`（在等世界——常規授權買的是注意力，不是讓事情發生）；
    - `source_trace_review` 的 hint 含付費字樣者跳過（付費取得永遠要 exact 金額核准）。

    ⚠ 2026-09-23（Phase 0 Step 0b.4）：原本還有 `decision_review` 的「go 會讓哪個數字變」判定
    （work order／user_decision blocker／brief 讀不到就跳過）；該 kind 隨 decision_lab 研究側退役，
    `config/standing_authorization.json` 早已把它列在 `never`（Step 0a.1）。
    """

    candidates: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    for item in active_items(pool):
        item_type = str(item["type"])
        if not authorization.is_authorized(item_type):
            continue
        if item.get("dispatch_status") in _STANDING_SKIP_DISPATCH:
            continue
        # 先判「等世界」再判「使用者 pending」：`pending --trigger` 兩個欄位都會設，更具體的理由要先講。
        if item.get("waiting_on"):
            skipped.append({"n": item["n"], "reason": "在等世界（waiting_on）——常規授權買的是注意力，不是讓事情發生"})
            continue
        if item.get("deferred_at"):
            skipped.append({"n": item["n"], "reason": "使用者明示 pending（deferred_at）——常規授權不替使用者改決定"})
            continue
        tokens = authorization.skip_hint_tokens(item_type)
        text = f"{item.get('title') or ''}｜{item.get('hint') or ''}"
        if tokens and any(tok in text for tok in tokens):
            skipped.append({"n": item["n"], "reason": "hint 提及付費／訂閱——付費取得永遠要 exact 金額核准"})
            continue
        candidates.append(item)
    return candidates, skipped


def standing_go(
    pool: dict[str, Any],
    *,
    leads_path: Path | str | None = None,
    at: str | None = None,
    dry_run: bool = False,
    authorization: Any = None,
) -> dict[str, Any]:
    """段 2b 的 consumer：對常規授權類別執行「使用者本來會下的那個 go」，一個都不多。

    source_trace_review → `dispatch_source_trace_review`（requeue 回 pq1）。這是 pq2 既有的 go
    語意，本函式只是把「誰按的」從使用者換成 config——receipt 一樣、gate 一樣、不含入圖與 authority 寫入。
    ⚠ 2026-09-23（Phase 0 Step 0b.4）：`decision_review → advance_decision_review` 那條分支隨研究側退役。
    """

    from engine_b.leads import DEFAULT_LEADS_PATH

    if authorization is None:
        from engine_b import standing_authorization as sa

        authorization = sa.load()
    stamp = at or _now()
    candidates, skipped = standing_go_candidates(pool, authorization=authorization)
    result: dict[str, Any] = {
        "candidates": [int(it["n"]) for it in candidates], "skipped": skipped,
        "done": [], "failed": [], "dry_run": dry_run, "config": str(getattr(authorization, "path", "")),
    }
    if dry_run:
        return result
    for item in candidates:
        n = int(item["n"])
        item_type = str(item["type"])
        try:
            if item_type == "source_trace_review":
                outcome = dispatch_source_trace_review(pool, n, leads_path=leads_path or DEFAULT_LEADS_PATH, at=stamp)
                verb_outcome = "dispatched"
                receipt = str(item.get("dispatch_ref") or "")
            else:  # config 驗過封閉性，這裡理論上到不了
                raise TodoError(f"[{n}] 類型 {item_type} 在 authorized 卻沒有 consumer 分支")
        except Exception as exc:  # noqa: BLE001 — 單筆失敗不擋其餘，但要現形
            result["failed"].append({"n": n, "reason": f"{type(exc).__name__}: {exc}"})
            continue
        pool["log"].append({
            "at": stamp, "n": n, "type": item_type, "ref_id": item["ref_id"],
            "verb": "standing_go",
            "reason": f"常規授權（{Path(str(getattr(authorization, 'path', ''))).name}）：{item_type} 的 go 只是注意力 gate；outcome={verb_outcome}",
            "receipt": receipt,
        })
        result["done"].append({"n": n, "type": item_type, "outcome": verb_outcome, "receipt": receipt})
    return result


def dispatch_source_trace_review(
    pool: dict[str, Any],
    n: int,
    *,
    leads_path: Path | str,
    at: str | None = None,
    document: str | None = None,
) -> dict[str, Any]:
    """向你要文件：**提供文件才算 go**（2026-10-07 使用者）——把文件記在 lead 上、排回 pq1 讀完交報告，不先 resolve。

    沒附文件一律拒收（不再有「go＝我自己再追一次」：10-06 起這個類型要的是使用者手上的文件，
    自己再追只會重查同樣查不到的東西——10-07 常規授權自動 go 掉 [717][718] 就是這樣）。"""

    from engine_b import leads

    require_interactive_owner()
    item = get(pool, n)
    if item["type"] != "source_trace_review":
        raise TodoError(f"[{n}] 不是 source_trace_review")
    doc = validate_user_document(document, n=n)
    store = leads.load(leads_path)
    stamp = at or _now()
    lead = leads.requeue_trace(
        store,
        str(item["ref_id"]),
        trigger="user_document",
        reason=f"使用者提供文件（{doc}）：排回 pq1 讀完交報告；不接受 claim、不提高 tier、不入圖",
        requeued_at=stamp,
    )
    leads.annotate_refs(store, str(item["ref_id"]), refs={"trace_user_document": doc})
    leads.save(store, leads_path)
    item["dispatch_status"] = "queued"
    item["dispatch_ref"] = f"lead:{lead['lead_id']}"
    item["dispatched_at"] = stamp
    item["user_document"] = doc
    item.pop("deferred_at", None)
    item.pop("waiting_on", None)
    pool["log"].append({
        "at": stamp,
        "n": int(n),
        "type": item["type"],
        "ref_id": item["ref_id"],
        "verb": "pq1_queued",
        "reason": "使用者提供文件才算 go：排回 pq1 讀完交報告",
        "receipt": item["dispatch_ref"],
        "document": doc,
    })
    return {"item": item, "lead": lead}


_URL_RE = re.compile(r"^https?://", re.IGNORECASE)


def validate_user_document(document: str | None, *, n: int | None = None, root: Path = _ROOT) -> str:
    """「提供文件才算 go」的那份文件：網址，或真的存在的檔案。

    放在 repo 裡的檔必須在 `library/private/` 底下（建議 `library/private/inbox/`）：券商報告、法說 memo 多半是付費或
    私人文件，不得進 Git（AGENTS：push 前 `library/private` 必須沒被追蹤）。repo 外的檔照絕對路徑記。"""

    label = f"[{n}] " if n is not None else ""
    raw = str(document or "").strip()
    if not raw:
        raise TodoError(f"{label}向你要文件：提供文件才算 go——`python -m engine_b.todo dispatch <編號> --doc <檔案路徑或網址>`；"
                        "拿不到就 drop（2026-10-07 使用者：「不要讓我直接 go 提供文件才算 go」）")
    if _URL_RE.match(raw):
        return raw
    path = Path(raw)
    if not path.is_absolute():
        path = root / path
    if not path.is_file():
        raise TodoError(f"{label}找不到文件：{raw}——提供文件才算 go，檔案要真的在")
    resolved = path.resolve()
    try:
        rel = resolved.relative_to(Path(root).resolve())
    except ValueError:
        return str(resolved)
    posix = rel.as_posix()
    if not posix.startswith("library/private/"):
        raise TodoError(f"{label}{posix} 在 repo 的追蹤區——使用者提供的文件請放 library/private/inbox/（私人文件不得進 Git）")
    return posix


def checkpoint_source_trace_review(
    pool: dict[str, Any],
    n: int,
    *,
    leads_path: Path | str,
    to_status: str,
    receipt: str,
    reason: str = "",
    at: str | None = None,
) -> dict[str, Any]:
    """Checkpoint trace pq1；prepared action 或誠實 parked receipt 才可結案。"""

    from engine_b import leads

    if to_status not in {"researching", "completed", "parked"}:
        raise TodoError(f"source_trace_review 不支援 checkpoint：{to_status}")
    if not receipt.strip():
        raise TodoError("pq1 checkpoint 必須附 receipt")
    item = get(pool, n)
    if item["type"] != "source_trace_review" or not item.get("dispatch_ref"):
        raise TodoError(f"[{n}] 尚未 dispatch source-trace pq1")
    store = leads.load(leads_path)
    lead = store["leads"].get(str(item["ref_id"]))
    if lead is None:
        raise TodoError("source_trace_review 對應 lead 不存在")
    if to_status == "completed":
        if lead.get("status") not in {"action_prepared", "applied"}:
            raise TodoError("completed trace lead 尚未 action_prepared／applied")
        refs = lead.get("refs") or {}
        action_id = str(refs.get("research_action_id") or "")
        source_doc = str(refs.get("source_doc") or "")
        # 兩條入圖路徑，各自要求自己的完整 receipt——不是二選一放寬，是分開後兩邊都更嚴。
        #
        # (a) Research Action：prepare→apply 流程（intake.application），receipt 是 ra_ id。
        # (b) loader.load_to_neo4j：repo 內既有的正規入圖路徑，但**不產生 RA id**，
        #     於是 2026-08-15 的 COHR／MTSI 兩筆逐字稿入圖後結不了案——圖裡資料是
        #     真的、lead 已 applied、commit 也在，卻被擋在 receipt 格式上。那是
        #     gate 攔格式而不是攔風險（L15 第 1 條），正確的入圖路徑就該結得了案。
        #
        # (b) 的門檻刻意比 (a) 高一項：除了 receipt 與 refs 一致，還要求
        # extractions/<doc_id>.json 實際存在。receipt 因此指向一個可稽核的實體，
        # 而不只是一個字串——否則放寬解析就會變成放寬判準（L15 第 5 條）。
        # 另要求 lead 必須是 applied：loader 路徑沒有 prepared 中間態，
        # 停在 action_prepared 就代表根本還沒載入。
        if receipt.startswith("graph:"):
            doc_id = receipt[len("graph:"):]
            if not doc_id or doc_id != source_doc:
                raise TodoError("graph receipt 必須是 graph:<lead refs 的 source_doc>")
            if lead.get("status") != "applied":
                raise TodoError("graph receipt 要求 lead 已 applied（loader 無 prepared 中間態）")
            # ⚠ 問的是「有沒有抽取依據」，不是「有沒有這個檔名」。206 個 doc_id 中有
            # 11 個的 `extractions/<doc_id>.json` 不存在（檔名與 doc_id 不同），
            # 拼檔名會把它們全部誤報成無依據（L15：gate 攔下的不是它想攔的東西）。
            from loader.extraction_index import exists as _extraction_exists

            if not _extraction_exists(doc_id):
                raise TodoError(
                    f"找不到 doc_id={doc_id} 的抽取檔，graph receipt 無可稽核依據"
                )
        elif receipt != f"action:{action_id}" or not action_id.startswith("ra_"):
            raise TodoError(
                "completed trace receipt 必須是 action:<ra_id>（RA 路徑）"
                "或 graph:<source_doc>（loader 入圖路徑）"
            )
    elif to_status == "parked":
        trace_status = str((lead.get("refs") or {}).get("trace_status") or "")
        if lead.get("status") != "parked" or receipt != f"trace:{trace_status}":
            raise TodoError("parked trace receipt 必須對應 lead 的 trace_status")
    elif lead.get("status") != "researching":
        raise TodoError("researching checkpoint 需要 lead 已進 researching")

    stamp = at or _now()
    item["dispatch_status"] = to_status
    item["dispatch_receipt"] = receipt
    item["dispatch_updated_at"] = stamp
    if to_status != "awaiting_approval":
        # 離開 awaiting_approval 就沒有 gate 可等了——留著會變成過期的 pointer。
        item.pop(AWAITING_GATE_KEY, None)
    pool["log"].append({
        "at": stamp,
        "n": int(n),
        "type": item["type"],
        "ref_id": item["ref_id"],
        "verb": f"pq1_{to_status}",
        "reason": reason or None,
        "receipt": receipt,
    })
    if to_status in {"completed", "parked"}:
        resolve(
            pool,
            n,
            "go",
            reason=reason or f"source trace pq1 {to_status}",
            receipt=receipt,
            at=stamp,
        )
    return {"item": item, "lead": lead}


def apply_batch(
    pool: dict[str, Any],
    parsed: Mapping[str, Iterable[int]],
    *,
    reason: str = "",
    at: str | None = None,
) -> dict[str, list[int]]:
    """套用 `engine_b.batch.parse_batch_reply` 的結果。

    回 {"applied": [...], "failed": [...]}；單一編號失敗不中斷其餘（部分成功是
    可接受的——未處理的仍留在池裡，下次 brief 會再出現）。
    """
    applied: list[int] = []
    failed: list[int] = []
    for verb, numbers in parsed.items():
        for n in numbers:
            try:
                resolve(pool, n, verb, reason=reason, at=at)
                applied.append(int(n))
            except TodoError:
                failed.append(int(n))
    return {"applied": sorted(applied), "failed": sorted(failed)}


def _read_action_for_completion(action_id: str) -> dict[str, Any]:
    from intake.actions import read_action

    return read_action(action_id)


def _declared_focus_for_action(action_id: str) -> str | None:
    """讀 RA 自報的 focus_company_id；讀不到就回 None（由呼叫端決定怎麼辦）。"""

    try:
        from intake.actions import read_action

        action = read_action(action_id) or {}
    except Exception:
        return None
    # compaction 後 payload 為 None，focus 會被提升到 record 頂層。
    declared = str(
        (action.get("payload") or {}).get("focus_company_id")
        or action.get("focus_company_id")
        or ""
    ).strip()
    return declared or None


def _lead_context_for_action(
    action_id: str, *, action_digest: str, leads_path: Path | str
) -> dict[str, str]:
    from engine_b.leads import load as load_leads

    store = load_leads(leads_path)
    # 帶著 lead_id 一起走：id 是 dict 的 key，不在值裡（先前只取 values() 就拿不到）。
    pairs = [
        (str(lead_id), lead) for lead_id, lead in store["leads"].items()
        if (lead.get("refs") or {}).get("research_action_id") == action_id
    ]
    matches = [lead for _lead_id, lead in pairs]
    if not matches:
        # 從 decision gap work order 產出的 RA 沒有來源 lead——它的 focus 由 RA
        # 自己聲明（見 intake.actions 的 focus_company_id）。lead
        # receipt 對這類 RA 不存在，不能當成缺漏；action digest 已在呼叫端驗過。
        declared = _declared_focus_for_action(action_id)
        if declared:
            return {"company_id": declared, "title": ""}
        raise TodoError(
            f"找不到綁定 {action_id} 的 lead receipt，且該 RA 未自報 focus_company_id"
        )
    # ⚠ 這裡**自己記帳，不向呼叫端索取**（2026-09-11 改）。
    #
    # 先前這三段是檢查：lead 必須已經是 applied、必須已帶 action_digest、必須已帶唯一
    # focus_company_id——否則報錯。但呼叫端到這一步已經通過 digest 比對、state=pushed/applied、
    # 每份 document receipt 與 report receipt 都 complete 的驗證：**RA 確實落地了是既成事實**，
    # 把它記進 lead 是簿記，不是判斷。要求呼叫端先手動做，造成兩個實測後果：
    #   ① 2026-09-11 三筆 RA 各失敗兩次才補齊（先補 action_digest、再補 focus_company_id）；
    #   ② 更糟的是反向——[363] 由另一條走廊結案時沒人補，三條 lead 就卡在 action_prepared
    #      十天，而 `queue_segments` 把它歸成「等 pq2 入圖核准」所以稽核照過。
    # 兩者是同一個缺陷的兩端：結案走廊不負責 lead 簿記。加偵測只會讓孤兒**被看見**；
    # 讓結案自己記帳，孤兒才**不可能產生**（修法層級：根除）。
    declared_focus = (_declared_focus_for_action(action_id) or "").strip()
    recorded = {
        str((lead.get("refs") or {}).get("focus_company_id") or "").strip()
        for lead in matches
    } - {""}
    if len(recorded) > 1:
        raise TodoError(f"來源 lead 的 focus_company_id 不一致：{sorted(recorded)}")
    if recorded and declared_focus and recorded != {declared_focus}:
        # 兩個 authority 互相矛盾時不得靜默挑一個——那正是 L15 的 authority laundering。
        raise TodoError(
            f"lead 的 focus_company_id（{sorted(recorded)[0]}）與 RA 自報的"
            f"（{declared_focus}）不符——不猜，請先確認哪一個是對的")
    focus = (sorted(recorded)[0] if recorded else declared_focus)
    if not focus:
        raise TodoError(
            f"{action_id} 既沒有 lead 帶 focus_company_id，RA 也未自報——無法決定 focus company")

    # ⚠ **只補空白，不覆寫不符的值。** 已經帶著「別的 digest」的 lead 代表它綁在另一個
    # 已核准版本上——那是衝突，不是漏記；蓋過去就是讓引用去尋找能通過的權威（L15）。
    conflicting = [
        lead_id for lead_id, lead in pairs
        if str((lead.get("refs") or {}).get("action_digest") or "").strip()
        not in ("", action_digest)
    ]
    if conflicting:
        raise TodoError(
            "來源 lead 帶的 action_digest 與本次核准內容不符（不覆寫，請先確認綁錯了哪一個）："
            + "、".join(conflicting))

    stale = [(lead_id, lead) for lead_id, lead in pairs if lead.get("status") != "applied"]
    illegal = [(i, l) for i, l in stale if l.get("status") != "action_prepared"]
    if illegal:
        # `parked` 是「我們決定不要」的終局，`triaged_go`／`researching` 代表根本還沒備妥 RA。
        # 這兩種都不是簿記漏掉，是真的狀態不對——不得自動推進。
        raise TodoError(
            "來源 lead 的狀態不合法（只有 action_prepared 可由本函式推進到 applied）："
            + "、".join(f"{i}={l.get('status')}" for i, l in illegal))

    missing_refs = [
        lead_id for lead_id, lead in pairs
        if not str((lead.get("refs") or {}).get("action_digest") or "").strip()
        or not str((lead.get("refs") or {}).get("focus_company_id") or "").strip()
    ]
    if stale or missing_refs:
        from engine_b.leads import advance as advance_lead
        from engine_b.leads import annotate_refs, save as save_leads

        for lead_id, lead in pairs:
            refs = lead.get("refs") or {}
            patch = {}
            if not str(refs.get("action_digest") or "").strip():
                patch["action_digest"] = action_digest
            if not str(refs.get("focus_company_id") or "").strip():
                patch["focus_company_id"] = focus
            if patch:
                annotate_refs(store, lead_id, refs=patch)
            if lead.get("status") == "action_prepared":
                advance_lead(store, lead_id, "applied")
        save_leads(store, leads_path)
    companies = {focus}
    # lead title 是入圖當下對「這是什麼」最接近的一句話；帶下去當 atomic_claim，
    # 讓 cohort 自己記得住當初的判斷，而不必事後翻 intake 報告反推。
    titles = [str(lead.get("title") or "").strip() for lead in matches]
    return {
        "company_id": companies.pop(),
        "title": next((title for title in titles if title), ""),
    }


def complete_engine_c_observation(
    pool: dict[str, Any],
    n: int,
    *,
    at: str | None = None,
) -> dict[str, Any]:
    """核准後才把提案內容寫入 append-only ledger，並以 observation_id 結案。

    寫入動作刻意收在這裡而不是留在 CLI：讓「取得使用者對 exact 編號的核准」與
    「實際落 authority」是同一個動作，中間沒有可以繞過的路徑。
    """

    from engine_c import pending_observations
    from engine_c.db import get_conn
    from engine_c.manual_observations import append_manual_observation, append_relation

    require_interactive_owner()
    item = get(pool, n)
    if item["type"] != "engine_c_observation":
        raise TodoError(f"[{n}] 不是 engine_c_observation")
    proposal_id = str(item["ref_id"])
    record = pending_observations.read(proposal_id)
    if record is None:
        raise TodoError(f"找不到提案 {proposal_id}")
    if record.get("state") != "pending":
        raise TodoError(f"提案 {proposal_id} 已是 {record.get('state')}，不可重複寫入")

    payload = dict(record["payload"])
    if payload.get("kind") == "relation":
        # 判斷欄位的取代／並存關係（2026-10-14 取代鏈 A）：使用者 go 的就是凍結的這一份；核准收據跟著關係走
        conn = get_conn()
        try:
            relation_ids = append_relation(
                conn, observation_id=payload["observation_id"], target_ids=payload["target_ids"],
                relation=payload["relation"], reason=payload["reason"], author=payload["author"],
                approval_ref=f"proposal:{proposal_id};pq2:[{n}]")
        finally:
            conn.close()
        pending_observations.mark_applied(proposal_id, relation_ids=relation_ids)
        receipt = f"relations:{','.join(relation_ids)};proposal:{proposal_id}"
        resolve(pool, n, "go", reason="使用者核准後寫入 Engine C 取代關係", receipt=receipt, at=at,
                _skip_receipt_validation=True)
        return {"relation_ids": relation_ids, "receipt": receipt}
    conn = get_conn()
    try:
        observation_id = append_manual_observation(
            conn,
            ticker=payload["ticker"],
            field_name=payload["field_name"],
            value=payload["value"],
            source_ref=payload["source_ref"],
            as_of=payload["as_of"],
            author=payload["author"],
            supersedes_id=payload.get("supersedes_id"),
        )
    finally:
        conn.close()
    pending_observations.mark_applied(proposal_id, observation_id=observation_id)

    receipt = f"observation:{observation_id};proposal:{proposal_id}"
    resolve(pool, n, "go", reason="使用者核准後寫入 Engine C ledger",
            receipt=receipt, at=at, _skip_receipt_validation=True)
    return {"observation_id": observation_id, "receipt": receipt}


#: 帶凍結 spec 的 manual 項目把 spec 放在這個鍵（Phase 3 Step 3.3：主題等權組成分）。
FROZEN_SPEC_KEY = "frozen_spec"
#: 凍結 spec 的 kind → go 之後唯一的寫入指令（bare go 拒收時印給人看；2026-10-08 加名冊批次）。
_FROZEN_SPEC_COMMANDS: dict[str, str] = {
    "theme_cohort": "complete-theme-cohort",
    "registry_batch": "complete-registry-batch",
}


def propose_theme_cohort(pool: dict[str, Any], spec: Mapping[str, Any], *, at: str | None = None,
                         directory: Any = None) -> dict[str, Any]:
    """研究步驟提主題等權組成分：驗證 spec、成員身分解析，**凍結進一個 manual pq2 編號**（spec＋digest）。

    同一份 spec 重提得到同一個編號（ref_id 含 digest）；改了任何一個字就是另一個編號——核准綁的是內容。
    """
    from alpha.errors import ContractViolation
    from alpha.providers.theme_cohorts import read_cohort_records, resolve_excluded, resolve_members
    from alpha.theme_cohort import spec_digest, validate_spec

    try:
        clean = validate_spec(spec)
    except ContractViolation as exc:
        raise TodoError(f"theme cohort spec 不合法：{exc}") from exc
    problems = resolve_members(clean)
    if problems:
        raise TodoError("成員身分解析不到（INV-1，不猜）：" + "；".join(problems))
    # 排除名單也要指得到名冊公司（failure log #114）：組落地前，閉環與敘事寫入端靠它擋組外新鏈公司的第一份敘事
    problems = resolve_excluded(clean, require_declared=True)
    if problems:
        raise TodoError("排除名單沒寫清楚是哪幾家名冊公司：" + "；".join(problems))
    # 取代的那一版必須在同一個題材的紀錄裡（failure log #162）：寫入端只收同題材的 supersedes_id，鑄號端以前沒驗——
    # [934] 改了題材名，使用者 go 之後才被寫入端拒收。組紀錄以題材名為鍵，改名就斷了取代鏈
    if clean.get("supersedes_id"):
        existing, _ = read_cohort_records(clean["theme"], directory=directory)
        if not any(r.cohort_id == clean["supersedes_id"] for r in existing):
            raise TodoError(f"supersedes_id {clean['supersedes_id']} 不在「{clean['theme']}」這個題材的紀錄裡——"
                            "題材名要沿用被取代的那一版（組紀錄以題材名為鍵）")
    digest = spec_digest(clean)
    tickers = "、".join(m["ticker"] for m in clean["members"])
    item = upsert(
        pool, item_type="manual", ref_id=f"theme_cohort:{digest[:16]}",
        title=f"主題等權組成分（{clean['theme']}，{len(clean['members'])} 檔等權）：{tickers}",
        hint=("go 後跑 `python -m engine_b.todo complete-theme-cohort <編號>`——讀凍結 spec、比對 digest、寫 "
              "theme cohort ledger 並結案；bare go 拒收。go 只定「已定價②③的對照組是誰」，不含任何排序、尺寸或買賣"),
        source="theme_cohort", at=at)
    item[FROZEN_SPEC_KEY] = {"kind": "theme_cohort", "spec": clean, "digest": digest}
    return item


def complete_theme_cohort(pool: dict[str, Any], n: int, *, at: str | None = None,
                          directory: Any = None, registry: Any = None) -> dict[str, Any]:
    """使用者對 exact 編號 go 之後：讀凍結 spec → 比對 digest → 寫 theme cohort ledger → 以
    `authority:theme_cohort;ref:<cohort_id>` 結案。任何一步不符就拒收，ledger 一行都不寫。"""
    from datetime import date as _date

    from alpha.errors import ContractViolation
    from alpha.providers.theme_cohorts import append_cohort_record
    from alpha.theme_cohort import cohort_record, spec_digest

    require_interactive_owner()
    item = get(pool, n)
    if item["type"] != "manual":
        raise TodoError(f"[{n}] 不是 manual 型（主題等權組成分是帶凍結 spec 的 manual 項）")
    frozen = item.get(FROZEN_SPEC_KEY) or {}
    if frozen.get("kind") != "theme_cohort":
        raise TodoError(f"[{n}] 沒有凍結的 theme cohort spec——不是由 add-theme-cohort 鑄的號")
    if item.get("resolved_at") or item.get("resolution"):
        raise TodoError(f"[{n}] 已結案（{item.get('resolution')}），不得寫入")
    spec = frozen.get("spec") or {}
    try:
        recomputed = spec_digest(spec)
    except ContractViolation as exc:
        raise TodoError(f"[{n}] 凍結 spec 不合法：{exc}") from exc
    if recomputed != frozen.get("digest") or not str(item.get("ref_id", "")).endswith(recomputed[:16]):
        raise TodoError(f"[{n}] 凍結 spec 的 digest 不符——spec 在鑄號之後被改過，拒收")
    stamp = at or _now()
    decided = _date.fromisoformat(stamp[:10])
    record = cohort_record(spec, pq2_ref=int(n), decided_on=decided)
    try:
        append_cohort_record(record, directory=directory, registry=registry)
    except ContractViolation as exc:
        raise TodoError(f"[{n}] 寫入拒收：{exc}") from exc
    receipt = f"authority:theme_cohort;ref:{record['cohort_id']}"
    resolve(pool, n, "go", reason="使用者核准後寫入主題等權組 ledger（凍結 spec、digest 相符）",
            receipt=receipt, at=at, _skip_receipt_validation=True)
    return {"cohort_id": record["cohort_id"], "theme": record["theme"], "receipt": receipt,
            "members": [m["ticker"] for m in record["members"]]}


def propose_registry_batch(pool: dict[str, Any], spec: Mapping[str, Any], *, at: str | None = None,
                           registry_path: Any = None) -> dict[str, Any]:
    """名冊批次登記（2026-10-08，ROADMAP「名冊候選分層與批次登記」A）：驗證條目、**凍結進一個 manual pq2 編號**（spec＋digest）。

    spec＝`{"reason": "<這一批為什麼現在登記>", "entries": [<registry_batch.draft_entry 的草稿，人可改>]}`。
    同一份 spec 重提得到同一個編號；改了任何一個字就是另一個編號——核准綁的是內容（比照主題等權組）。"""
    from engine_b import registry_batch as rb

    reason = " ".join(str(spec.get("reason") or "").split())
    entries = list(spec.get("entries") or [])
    if not reason:
        raise TodoError("名冊批次要附一句 reason（這一批為什麼現在登記、它們在哪幾則 lead 的供給側）")
    problems = rb.validate_batch(entries, registry_path=registry_path)
    if problems:
        raise TodoError("名冊批次驗不過（一筆都不鑄）：" + "；".join(problems))
    clean = {"reason": reason, "entries": entries}
    digest = rb.spec_digest(clean)
    names = "、".join(f"{e.get('display_name')}（{e.get('research_ticker') or '私人'}）" for e in entries)
    item = upsert(
        pool, item_type="manual", ref_id=f"registry_batch:{digest[:16]}",
        title=f"名冊批次登記 {len(entries)} 家：{names}",
        hint=("go 後跑 `python -m engine_b.todo complete-registry-batch <編號>`——讀凍結 spec、比對 digest、整批重新驗證、"
              "寫 config/company_identity.json，並重算 lead 身分與停放等待；bare go 拒收。go 只登記身分（INV-1），"
              "不含入圖、不含任何候選狀態或買賣；代號別名會進資本歸屬的代號解析"),
        source="registry_batch", at=at)
    item[FROZEN_SPEC_KEY] = {"kind": "registry_batch", "spec": clean, "digest": digest}
    return item


def complete_registry_batch(pool: dict[str, Any], n: int, *, at: str | None = None, registry_path: Any = None,
                            leads_path: Any = None, watch_path: Any = None) -> dict[str, Any]:
    """使用者對 exact 編號 go 之後：讀凍結 spec → 比對 digest → **對當下的名冊**整批重新驗證 → 寫名冊 →
    同一個動作重算 lead 身分與停放等待 → 以 `authority:registry_batch;ref:<digest16>` 結案。任何一步不符就拒收、名冊一行都不寫。"""
    from engine_b import event_watch as ew
    from engine_b import leads as leads_mod
    from engine_b import registry_batch as rb
    from identity.registry import get_registry

    require_interactive_owner()
    item = get(pool, n)
    if item["type"] != "manual":
        raise TodoError(f"[{n}] 不是 manual 型（名冊批次是帶凍結 spec 的 manual 項）")
    frozen = item.get(FROZEN_SPEC_KEY) or {}
    if frozen.get("kind") != "registry_batch":
        raise TodoError(f"[{n}] 沒有凍結的名冊批次 spec——不是由 add-registry-batch 鑄的號")
    if item.get("resolved_at") or item.get("resolution"):
        raise TodoError(f"[{n}] 已結案（{item.get('resolution')}），不得寫入")
    spec = frozen.get("spec") or {}
    digest = rb.spec_digest(spec)
    if digest != frozen.get("digest") or not str(item.get("ref_id", "")).endswith(digest[:16]):
        raise TodoError(f"[{n}] 凍結 spec 的 digest 不符——spec 在鑄號之後被改過，拒收")
    entries = list(spec.get("entries") or [])
    problems = rb.validate_batch(entries, registry_path=registry_path)
    if problems:
        raise TodoError(f"[{n}] 名冊在鑄號之後變了、這一批現在驗不過（一筆都不寫）：" + "；".join(problems))
    rb.write_entries(entries, registry_path=registry_path)
    get_registry.cache_clear()
    store = leads_mod.load(leads_path) if leads_path is not None else leads_mod.load()
    watch_data = ew.load_watches(watch_path) if watch_path is not None else ew.load_watches()
    rescan = rb.after_registry_change(store, watch_data)
    if leads_path is not None:
        leads_mod.save(store, leads_path)
    else:
        leads_mod.save(store)
    if watch_path is not None:
        ew.save_watches(watch_data, watch_path)
    else:
        ew.save_watches(watch_data)
    receipt = f"authority:registry_batch;ref:{digest[:16]}"
    resolve(pool, n, "go", reason="使用者核准後寫入名冊（凍結 spec、digest 相符、整批重新驗證）",
            receipt=receipt, at=at, _skip_receipt_validation=True)
    history = _new_listing_history([e.get("research_ticker") for e in entries], reason=f"registry_batch:{digest[:16]}")
    return {"receipt": receipt, "registered": [e["company_id"] for e in entries], **rescan,
            "engine_c_history": history,
            "next": "commit config/company_identity.json（名冊是版本控制內的 authority）"}


def _new_listing_history(tickers: Any, *, reason: str) -> dict[str, Any]:
    """名冊寫完之後補新台股的 Engine C 歷史（Phase 7 批次二 E1，failure log #81）。`tickers=None`＝從資料判
    （名冊上一筆歷史都沒有、沒試過的台股）。**失敗只寫進收據、不擋名冊**——名冊已經寫了（INV-3：照數印出來）。
    測試由 conftest 的 autouse fixture 換掉這一支（不打 MOPS、不寫正式庫）。"""
    try:
        from engine_c.new_listing_history import backfill_new_listings

        return backfill_new_listings(tickers, reason=reason)
    except Exception as exc:  # noqa: BLE001
        return {"outcome": "error", "reason": reason, "error": f"{type(exc).__name__}: {exc}"[:300]}


def complete_thesis_mutation(
    pool: dict[str, Any],
    n: int,
    *,
    at: str | None = None,
) -> dict[str, Any]:
    """核准後才把提案寫入 lifecycle.json，並以 thesis 狀態結案。"""

    from thesis.pending_lifecycle import apply_proposal

    require_interactive_owner()
    item = get(pool, n)
    if item["type"] != "thesis_mutation":
        raise TodoError(f"[{n}] 不是 thesis_mutation")
    proposal_id = str(item["ref_id"])
    try:
        result = apply_proposal(proposal_id)
    except Exception as exc:
        raise TodoError(str(exc)) from exc

    receipt = f"thesis:{result['thesis_id']}:{result['status']};proposal:{proposal_id}"
    resolve(pool, n, "go", reason="使用者核准後寫入 thesis lifecycle",
            receipt=receipt, at=at, _skip_receipt_validation=True)
    return result | {"receipt": receipt}


def complete_ra_admission(
    pool: dict[str, Any],
    n: int,
    *,
    action_digest: str,
    company_id: str | None = None,
    ticker: str | None = None,
    leads_path: Path | str | None = None,
    at: str | None = None,
) -> dict[str, Any]:
    """驗證 RA 已完整 apply/publish 後才 resolve pq2。

    ⚠ 2026-09-23（Phase 0 Step 0b.4）：原本這裡還會建立（或沿用）Decision Shadow cohort 並把
    `cohort:<dc_…>` 寫進 receipt；Decision handoff 隨 decision_lab 研究側退役，receipt 只剩
    `action;digest;commit`。入圖本身已 durable，pq2 授權的就是入圖。

    此 completion point 不綁 Codex 或 Claude Code；任何本機 agent 在收到使用者
    對 exact item 的明確核准後，都走同一組 authority 與 receipt 檢查。
    """

    require_interactive_owner()
    item = get(pool, n)
    if item["type"] != "ra_admission":
        raise TodoError(f"[{n}] 不是 ra_admission")
    action_id = str(item["ref_id"])
    digest = action_digest.strip().lower()
    if not _SHA256_RE.fullmatch(digest):
        raise TodoError("--digest 必須是完整 64 位 sha256")
    action = _read_action_for_completion(action_id)
    if action.get("action_digest") != digest:
        raise TodoError("Research Action digest 不符 exact 核准內容")
    # 2026-10-01 Phase 4 Step 4.2d：apply 只能經固定入口 `scripts/apply_ra_admission.py`，它在 apply 前把
    # `approval={pq2_n, digest, at}` 寫進紀錄的 execution。這裡比對那個戳記——沒有戳記、或戳記上的編號／digest
    # 不是這一個，就是 apply 繞過了入口（例：對話裡直接呼叫私有函式），不准結案。
    approval = (action.get("execution") or {}).get("approval") or {}
    if approval.get("pq2_n") != int(n) or approval.get("digest") != digest:
        raise TodoError(
            "Research Action 缺少本編號的 approval 戳記——apply 必須經 "
            f"`python scripts/apply_ra_admission.py --pq2 {n} --digest <digest>`（編號與 digest 都要對上）")

    git = action.get("git") or {}
    if action.get("state") == "pushed" and git.get("status") == "pushed":
        commit = str(git.get("commit") or "").lower()
        if not _GIT_COMMIT_RE.fullmatch(commit):
            raise TodoError("pushed Research Action 缺少有效 commit receipt")
    elif action.get("state") == "applied" and git.get("status") == "not_required":
        commit = "not_required"
    else:
        raise TodoError("Research Action 尚未完成 apply 與 publish（或 local-only durable apply）")
    execution = action.get("execution") or {}
    if any(row.get("status") != "complete" for row in execution.get("documents") or []):
        raise TodoError("Research Action document receipts 尚未 complete")
    if (execution.get("report") or {}).get("status") != "complete":
        raise TodoError("Research Action report receipt 尚未 complete")

    from engine_b.leads import DEFAULT_LEADS_PATH
    lead_context = _lead_context_for_action(
        action_id,
        action_digest=digest,
        leads_path=leads_path or DEFAULT_LEADS_PATH,
    )
    recorded_company = lead_context["company_id"]
    if company_id and company_id.strip() != recorded_company:
        raise TodoError("--company-id 與 applied lead 的 focus_company_id 不符")
    target_company = recorded_company
    del ticker  # 保留參數只為呼叫端相容；Decision handoff 退役後不再用它
    stamp = at or _now()
    receipt = f"action:{action_id};digest:{digest};commit:{commit}"
    item["completion_authority"] = {
        "action_digest": digest,
        "commit": commit,
        "company_id": target_company,
        "verified_at": stamp,
    }
    resolved = resolve(
        pool,
        n,
        "go",
        reason="Research Action durable apply／publish 完成",
        receipt=receipt,
        at=stamp,
    )
    # E1（#81）：入圖包的名冊條目隨包手寫、完成時讀不出新增了哪幾家——從資料判（一筆歷史都沒有、沒試過的台股）
    history = _new_listing_history(None, reason=f"ra:{action_id}")
    return {"item": resolved, "action": action_id, "receipt": receipt, "engine_c_history": history}


def retire_legacy_pq1_items(
    pool: dict[str, Any], *, at: str | None = None
) -> int:
    """把舊版 raw lead／Weekly research topic 移回 pq1；保留稽核。"""
    stamp = at or _now()
    retired = 0
    for item in active_items(pool):
        legacy_lead = item["type"] == "lead_research"
        legacy_weekly = (
            item["type"] == "manual"
            and str(item.get("title") or "").startswith("Weekly topic：")
        )
        if not (legacy_lead or legacy_weekly):
            continue
        item["resolved_at"] = stamp
        item["resolution"] = "migrated_to_pq1"
        item["reason"] = "triage PASS 後由 routine 自動 trace/extract；prepared RA 才進 pq2"
        pool["log"].append({
            "at": stamp,
            "n": item["n"],
            "type": item["type"],
            "ref_id": item["ref_id"],
            "verb": "migrated_to_pq1",
            "reason": item["reason"],
        })
        retired += 1
    return retired


# 舊 import 相容；新程式使用語意較完整的名稱。
retire_legacy_lead_research = retire_legacy_pq1_items


def _dropped_before(pool: Mapping[str, Any], row: Mapping[str, Any]) -> bool:
    """該 (type, ref_id) 是否已被使用者明確 drop 過。"""
    key = _key(str(row["type"]), str(row["ref_id"]))
    return any(
        _key(item["type"], item["ref_id"]) == key
        and item.get("resolved_at")
        and item.get("resolution") == "drop"
        for item in pool["items"]
    )


def sync(
    pool: dict[str, Any],
    incoming: Iterable[Mapping[str, Any]],
    *,
    at: str | None = None,
    healthy_sources: Iterable[str] | None = None,
    reconciled: dict[str, Any] | None = None,
) -> dict[str, int]:
    """把各來源蒐集到的項目 upsert 進池。

    `reconciled`：呼叫端已在**收集之前**跑過 thesis 反證對帳時傳入它的結果，這裡就不再跑（CLI 的順序；R2-b NB-3：
    memo 在到期當天換版時，先收集會先鑄一個之後結不了案的編號）。

    `incoming` 每筆需有 type／ref_id／title，可選 hint／source。已 resolve 的
    (type, ref_id) 會重新進池（代表它又出現了，例如同一條 lead 再次需要追源）——這是
    刻意的：resolve 表示「當時處理過」，不是永久黑名單。

    唯一例外是 `ra_admission`：Research Action 是 content-addressed 凍結物件，
    digest 固定、內容不會自行改變，所以 `drop` 一個 exact action_id 就是永久
    決定。若不排除，apply 永遠失敗的 RA（例如撞 DuplicateUrlError 而停在
    `partial`）會每次 sync 都取得新編號，把待辦池洗成噪音。要重新提出必須重跑
    prepare，那會產生新的 action_id 與 digest，自然重新進池。
    """
    added = 0
    stamp = at or _now()
    incoming = list(incoming)
    seen_keys = {_key(str(row["type"]), str(row["ref_id"])) for row in incoming}
    for row in incoming:
        if str(row["type"]) == "ra_admission" and _dropped_before(pool, row):
            continue
        before = len(pool["items"])
        item = upsert(
            pool,
            item_type=str(row["type"]),
            ref_id=str(row["ref_id"]),
            title=str(row.get("title") or ""),
            hint=str(row.get("hint") or ""),
            source=str(row.get("source") or ""),
            at=stamp,
        )
        if len(pool["items"]) > before:
            added += 1
        # 圖影響一句話跟著項目走（L16）；collector 沒算出來就維持缺席。
        if row.get("graph_impact"):
            item["graph_impact"] = str(row["graph_impact"])
        # 被同一個 session 宣告取代的入圖包（failure log #3）：建議 drop——收據是 prepare --supersedes 寫在紀錄上的，不是推論
        if row.get("superseded_by") and (item.get(RECOMMENDATION_KEY) or {}).get("verb") != "drop":
            recommend(pool, int(item["n"]), "drop",
                      reason=f"已被 {row['superseded_by']} 取代（prepare --supersedes 的收據）；apply 會拒收這一筆",
                      judgment=MECHANICAL if str(item.get("type") or "") in JUDGMENT_TYPES else None, at=stamp)
        # 同理：標的歸屬。既有 item 在下一次 sync 一併補上（upsert 是同一條路）。
        if row.get("company_id"):
            item["company_id"] = str(row["company_id"])
        if row.get("ticker"):
            item["ticker"] = str(row["ticker"])
        # 向你要文件的管道、搜尋字、日期區間、拿到能不能翻候選狀態（缺 X 三分法 ④，2026-10-30）：既有 item 下一次 sync 一併補上
        for key in ("channel", "search", "window", "flips_state"):
            if row.get(key):
                item[key] = str(row[key])
        # 反證被判觸及（C3）：item 記下它涵蓋的 watch_id；有新的觸及時，若它躺在「等事件」區就叫回來
        # （比照 `watch_wake`）——否則觸及會安靜地躺在等事件那一區。
        if row.get("disproof_watch_ids"):
            known = set(item.get("disproof_watch_ids") or ())
            item["disproof_watch_ids"] = sorted(known | set(row["disproof_watch_ids"]))
            # 只有「判定觸及」是事件、要把延後的項目叫回；到期與一併續盯的只附掛——否則使用者明示的延後被單純的
            # 到期拉回、還記成「反證被判觸及」（R2-b 第三輪 NB3-5a；L12）
            fresh = sorted(set(row.get("disproof_touched_ids") or ()) - known)
            if fresh and (item.get("waiting_on") or item.get("deferred_at")):
                prior = dict(item.get("waiting_on") or {})
                item.pop("waiting_on", None)
                item.pop("deferred_at", None)
                pool["log"].append({
                    "at": stamp, "n": item["n"], "type": item["type"], "ref_id": item["ref_id"],
                    "verb": "disproof_touch", "reason": f"反證被判觸及：{', '.join(fresh)}",
                    "receipt": None, "prior_waiting_on": prior,
                })

    _wake_passed_until(pool, stamp=stamp)

    reconcile = reconciled if reconciled is not None else _reconcile_disproof()

    cleared, uncleared = _mark_source_cleared(
        pool, seen_keys, healthy_sources, stamp=stamp
    )

    watch_woken, watch_counts = _check_event_watches(pool, stamp=stamp)

    # ⚠ 2026-09-23（Phase 0 Step 0b.4）：`reactivated`／`waiting_refreshed`／`system_internal_retired`／
    # `churn_suppressed` 四個計數器隨 decision_review collector 退役——它們唯一的輸入
    # （event_link／derived waiting_on／system_internal_only／residual_digest）都只由那個 collector 產生。
    return {
        "added": added,
        "source_cleared": cleared,
        "source_returned": uncleared,
        "watch_woken": watch_woken,
        "watch_counters": watch_counts,
        "disproof_reconcile": reconcile,
        "active": len(active_items(pool)),
    }


def _wake_passed_until(pool: dict[str, Any], *, stamp: str) -> int:
    """`pending --until <日期>` 的日期過了 → 叫回「球在你」（R2-b 第三輪 NB3-5b；INV-2：每個等待都要有到期，
    到期是重問）。原本 `waiting_on.until` 沒有任何程式讀，過了日期仍永遠躺在「等事件」。冪等（清掉就不再命中）。"""
    from engine_b import event_watch

    today = event_watch._today().isoformat()   # 排程時區的今天（Step 2.9c；與 watch 到期同一個定義）
    woken = 0
    for item in active_items(pool):
        until = str((item.get("waiting_on") or {}).get("until") or "")[:10]
        if not until or until >= today:
            continue
        prior = dict(item["waiting_on"])
        item.pop("waiting_on", None)
        item.pop("deferred_at", None)
        pool["log"].append({"at": stamp, "n": item["n"], "type": item["type"], "ref_id": item["ref_id"],
                            "verb": "waiting_until_passed", "reason": f"等到 {until} 的日期已過：重問",
                            "receipt": None, "prior_waiting_on": prior})
        woken += 1
    return woken


def _reconcile_disproof() -> dict[str, Any] | None:
    """thesis 反證對帳（Phase 1 Step 1.5）：在 watch 比對之前跑，這一輪新登記的條件同一輪就開始比對。

    fail-soft：失敗回 None（呼叫端照實印「對帳沒跑」），不阻斷 sync。"""
    try:
        from engine_b import disproof
        from engine_b import event_watch

        data = event_watch.load_watches()
        summary = disproof.reconcile_thesis_disproof(data)
        if summary["registered"] or summary["consumed"] or summary.get("relinked"):
            event_watch.save_watches(data)
        return summary
    except Exception:  # noqa: BLE001
        return None


def _missing_layer_loop(pool: dict[str, Any], pool_path: str | Path, result: Mapping[str, Any]) -> dict[str, Any]:
    """缺層閉環（Phase 9D Step 9D.5；`engine_b.decompose_proposals.run_layer_loop`）：`todo sync` 的最後一步。
    只在預設池上跑——別的池（測試、暫存回放）不碰真的 lead 登記與缺層帳。fail-soft：失敗回 `{"error"}`，照實印、不阻斷 sync。"""
    if Path(pool_path).resolve() != Path(DEFAULT_POOL_PATH).resolve():
        return {"skipped": "池不是預設那一份（測試或暫存池），不碰真的缺層帳"}
    try:
        from engine_b.decompose_proposals import run_layer_loop

        active = (result.get("watch_counters") or {}).get("active")
        return run_layer_loop(pool, watches=active if isinstance(active, int) else None)
    except Exception as exc:  # noqa: BLE001
        return {"error": f"{type(exc).__name__}: {str(exc)[:200]}"}


def _mark_disproof_handled(item: Mapping[str, Any], verb: str, stamp: str) -> None:
    """`thesis_lifecycle` 結案（go／drop）時，把它涵蓋的反證 watch 標 `judgment.handled`（C3）。

    best-effort：寫不進去就大聲說——下一次 sync 會因同一條觸及再出一筆，等待不會消失（只是多問一次）。"""
    ids = set(item.get("disproof_watch_ids") or ())
    if not ids:
        return
    try:
        from engine_b import disproof, event_watch

        data = event_watch.load_watches()
        # 觸及 → handled＋（memo 仍現行）續盯；到期 → 續到下一個核查點（設計 B；NB2-5）
        outcome = disproof.after_thesis_review(data, sorted(ids), n=item.get("n"), verb=verb, stamp=stamp)
        event_watch.save_watches(data)
        for err in outcome["errors"]:
            print(f"⚠ 複查後續盯失敗：{err}", file=sys.stderr)
    except Exception as exc:  # noqa: BLE001
        print(f"⚠ 反證 watch 標 handled 失敗（下一次 sync 會再出一筆）：{type(exc).__name__}: {exc}",
              file=sys.stderr)


def _check_event_watches(pool: dict[str, Any], *, stamp: str) -> tuple[int, dict]:
    """Event Watch T0＋T1 檢查（fail-soft）：fired watch 把對應 pq2 項的
    waiting_on 翻回「等你決定」。喚醒是簿記，不自動 go（見 engine_b/event_watch.py）。"""

    try:
        from engine_b import event_watch
        from engine_b.leads import load as load_leads

        data = event_watch.load_watches()
        if not data["watches"]:
            return 0, {}
        try:
            leads = load_leads()["leads"]
            leads_ok = True
        except Exception:
            leads = {}
            leads_ok = False
        # 先收喚醒目標已不在的（NB2-12），它們才不會被比對、叫醒一個沒人接的東西
        orphaned = _close_orphaned_waits(data, pool, leads if leads_ok else None)
        fired = event_watch.check_watches(data, leads=leads)
        # #209 歷史回補（Phase 9E Step 9E.5 第 5 點）：被吞掉的文件排回判定（叫醒、不判定）；每日上限由 registry 自己數——
        # daily 的 ⑩ 先跑就先用掉當天的額度，互動 session 的 sync 之後再跑也不會多排。線索帳讀不到就不排（全會被當成不在帳上）。
        backfill: dict[str, Any] | None = None
        if leads_ok:
            try:
                backfill = event_watch.backfill_209(data, leads)
            except Exception as exc:  # noqa: BLE001 — 回補失敗不帶走 sync；照實記進回傳
                backfill = {"error": f"{type(exc).__name__}: {exc}"}
        # 也收「先前已 fired、但由別的呼叫端觸發而本函式沒看到」的 pq2 型 watch。
        # 2026-09-08 實測：triage 路徑先把 ew_0002（喚醒 [134]）標成 fired 存檔；本函式
        # 之後每天 check 時它已不是 active，永遠不會再回到 fired 清單——掛了一週。
        # check 的回傳只含「這一次新觸發的」，consumer 卻該掃 status 本身。
        fresh_ids = {w["watch_id"] for w in fired}
        backlog = [
            dict(w) for w in data["watches"]
            if w.get("status") == "fired" and w.get("wake_pq2")
            and w["watch_id"] not in fresh_ids
        ]
        woken = 0
        # 到期處置（Phase 1 Step 1.7，A3／A7）：pq2 型 → 它指向的未結案編號翻回「球在你」（不另鑄號）；
        # wake_reading → 只記處置（讀圖自己的到期由 needs_reread 重問）；thesis／讀圖來源的反證 → 列進 thesis 複查與
        # 節點重讀（不在這裡處置）；假設型等 → 收集器鑄 watch_decision；追源型 → consume-fired 轉終局。
        for watch in data["watches"]:
            if watch.get("status") != "expired":
                continue
            resolution = watch.get("expiry_resolution") or {}
            if event_watch.expiry_class(watch) == "reading":
                if not resolution:
                    event_watch.resolve_expiry(data, watch["watch_id"], {"kind": "reading_expiry",
                                                                         "node": watch.get("wake_reading")})
                continue
            if not watch.get("wake_pq2") or (resolution and resolution.get("kind") != "requeued_to_pq2"):
                continue
            # 依編號現況判斷（冪等，R2-b 重審 NB2-13）：registry 已記 requeued、pool 還沒存到就崩潰的話，
            # 下一輪照樣翻回；使用者在到期**之後**自己又 pending 的不動。
            n = int(watch["wake_pq2"])
            item = next((it for it in pool["items"] if it["n"] == n and not it.get("resolved_at")), None)
            expired_at = str(watch.get("expired_at") or watch.get("expires") or "")
            if item is not None and (item.get("waiting_on") or item.get("deferred_at")):
                set_at = str((item.get("waiting_on") or {}).get("set_at") or item.get("deferred_at") or "")
                if not set_at or set_at <= expired_at:
                    prior = dict(item.get("waiting_on") or {})
                    item.pop("waiting_on", None)
                    item.pop("deferred_at", None)
                    pool["log"].append({
                        "at": stamp, "n": n, "type": item["type"], "ref_id": item["ref_id"],
                        "verb": "watch_expired", "reason": f"event watch {watch['watch_id']} 到期：它等的事件沒發生",
                        "receipt": None, "prior_waiting_on": prior,
                    })
            if not resolution:
                event_watch.resolve_expiry(data, watch["watch_id"], {
                    "kind": "requeued_to_pq2" if item is not None else "pq2_item_gone", "n": n})
        for watch in fired + backlog:
            if not watch.get("wake_pq2"):
                # 假設型 fact-check 到點：沒有 pq2 可翻醒——停在 fired 現形於
                # 計數器（fired_unconsumed），agent 對照＋verify 後以
                # `event_watch consume` 收掉。刻意不自動 consume：對照是研究
                # 動作，收據要留在假設層。
                continue
            n = int(watch["wake_pq2"])
            item = next(
                (it for it in pool["items"]
                 if it["n"] == n and not it.get("resolved_at")),
                None,
            )
            if item is not None and (item.get("waiting_on") or item.get("deferred_at")):
                prior = dict(item.get("waiting_on") or {})
                item.pop("waiting_on", None)
                item.pop("deferred_at", None)
                item["watch_wake"] = watch.get("woken_by")
                pool["log"].append({
                    "at": stamp,
                    "n": n,
                    "type": item["type"],
                    "ref_id": item["ref_id"],
                    "verb": "watch_wake",
                    "reason": f"event watch {watch['watch_id']} 觸發（{watch['kind']}）",
                    "receipt": json.dumps(watch.get("woken_by") or {}, ensure_ascii=False),
                    "prior_waiting_on": prior,
                })
                woken += 1
            event_watch.consume_fired(data, watch["watch_id"])
        event_watch.save_watches(data)
        return woken, {**event_watch.counters(data), "orphan_closed": len(orphaned), "backfill_209": backfill}
    except Exception:
        # watch 檢查失敗不阻斷 sync；缺席時計數器不出現即是訊號。
        return 0, {}


def _close_orphaned_waits(data: dict[str, Any], pool: Mapping[str, Any],
                          leads: Mapping[str, Any] | None) -> list[str]:
    """喚醒目標只有一個、而那個目標已結案的 active watch → `consumed`＋收據（Phase 1 Step 1.10；NB2-12）。

    - `wake_pq2` 指向**已結案**的編號 → `pq2_item_gone`（編號不存在的不收：那是資料錯，由 audit Orphans 現形）
    - `wake_lead` 指向 applied／triaged_no_go 的 lead → `lead_closed`（lead 不存在的不收，理由同上；`leads` 讀不到
      〔None〕就整個不動追源型——空的與讀不到是兩件事）
    帶了第二個喚醒目標（假設、讀圖、反證）的不收：還有東西會接。"""
    from engine_b import event_watch

    resolved = {int(it["n"]): str(it.get("resolution")) for it in pool["items"] if it.get("resolved_at")}
    closed: list[str] = []
    for watch in list(data["watches"]):
        if (watch.get("status") != "active" or watch.get("hypothesis_ref") or watch.get("wake_reading")
                or watch.get("disproof_ref") or (bool(watch.get("wake_pq2")) == bool(watch.get("wake_lead")))):
            continue
        if watch.get("wake_pq2"):
            n = int(watch["wake_pq2"])
            if n in resolved:
                event_watch.close_orphan(data, watch["watch_id"], kind="pq2_item_gone", n=n,
                                         note=f"要叫醒的 pq2 [{n}] 已 {resolved[n]}——醒了也沒有東西會接")
                closed.append(str(watch["watch_id"]))
        elif leads is not None:
            lead = leads.get(str(watch["wake_lead"]))
            if lead is not None and lead.get("status") in ("applied", "triaged_no_go"):
                event_watch.close_orphan(data, watch["watch_id"], kind="lead_closed", lead_id=str(watch["wake_lead"]),
                                         note=f"要排回 pq1 的 lead 已 {lead.get('status')}——醒了也沒有東西會接")
                closed.append(str(watch["watch_id"]))
            elif lead is not None and _lead_terminal_without_wait(lead):
                # 批次二 E8（#62）：停在終局、觸發寫「無」（`trace_trigger_kind=none`）——醒了排回 pq1 也沒有東西要追；
                # ew_0020 掛在 contradicts＋none 的 lead 名下，T2 輪詢三次掛的都是它已取得的申報。擴 `lead_closed` 的認定，不新增收法。
                refs = lead.get("refs") or {}
                event_watch.close_orphan(data, watch["watch_id"], kind="lead_closed", lead_id=str(watch["wake_lead"]),
                                         note=f"lead 停在終局 {refs.get('trace_status')}、明示不等——醒了也沒有東西會接")
                closed.append(str(watch["watch_id"]))
    return closed


def _lead_terminal_without_wait(lead: Mapping[str, Any]) -> bool:
    from engine_b.lead_refs import get_trace_status_registry
    from engine_b.leads import TRACE_NO_WAIT

    refs = lead.get("refs") or {}
    if lead.get("status") != "parked" or refs.get("trace_trigger_kind") != TRACE_NO_WAIT:
        return False
    try:
        return get_trace_status_registry().is_terminal(str(refs.get("trace_status") or ""))
    except Exception:  # noqa: BLE001 — 讀不到終局字彙就不收（寧可多盯，不靜默收掉）
        return False


def _mark_source_cleared(
    pool: dict[str, Any],
    seen_keys: set[tuple[str, str]],
    healthy_sources: Iterable[str] | None,
    *,
    stamp: str,
) -> tuple[int, int]:
    """標記「來源已成功執行但不再產出此項」的完成候選；**永不自動 resolve**。

    來源消失是推論，不是收據——`AGENTS.md` 的 provider-neutral 契約要求 pq2 的
    結案綁定使用者明確核准。這裡只把項目移出決策注意力並附上證據，關閉仍走
    `todo resolve <n> --verb drop`。

    只有 `healthy_sources` 明確列出的來源才判定；collector 失敗那一輪不列入，
    因此斷線不會被誤讀成「全部做完了」。
    """

    healthy = frozenset(healthy_sources or ())
    if not healthy:
        return 0, 0
    covered_types = {
        item_type
        for source, types in SOURCE_ITEM_TYPES.items()
        if source in healthy
        for item_type in types
    }
    cleared = 0
    returned = 0
    for item in active_items(pool):
        if item["type"] not in covered_types:
            continue
        dispatch_in_flight = item.get("dispatch_status") in {
            "queued", "researching", "awaiting_approval",
        }
        if dispatch_in_flight:
            # Collector 不再產出 row，不能覆蓋 work order 自己更強的 current-state
            # authority。特別是 awaiting_approval 代表已知還有 exact gate；若此時標成
            # 「很可能完成，可 drop」，會直接把尚未寫入的 graph／ledger 修正藏掉。
            if item.get("source_cleared"):
                prior = dict(item.pop("source_cleared"))
                pool["log"].append({
                    "at": stamp,
                    "n": item["n"],
                    "type": item["type"],
                    "ref_id": item["ref_id"],
                    "verb": "source_returned",
                    "reason": "pq1 work order 尚在進行或等待 exact gate，撤銷完成候選標記",
                    "receipt": item.get("dispatch_receipt"),
                    "prior_source_cleared": prior,
                })
                returned += 1
            continue
        present = _key(str(item["type"]), str(item["ref_id"])) in seen_keys
        if present and item.get("source_cleared"):
            # 來源又產出它了（例如新證據把 decision 推回 REVIEW）：撤銷標記。
            prior = dict(item.pop("source_cleared"))
            pool["log"].append({
                "at": stamp,
                "n": item["n"],
                "type": item["type"],
                "ref_id": item["ref_id"],
                "verb": "source_returned",
                "reason": "來源再次產出此項，撤銷完成候選標記",
                "receipt": None,
                "prior_source_cleared": prior,
            })
            returned += 1
            continue
        if present or item.get("source_cleared"):
            continue
        item["source_cleared"] = {
            "at": stamp,
            "source_healthy": True,
            "reason": "來源本輪成功執行，但不再產出此項；很可能已完成",
        }
        pool["log"].append({
            "at": stamp,
            "n": item["n"],
            "type": item["type"],
            "ref_id": item["ref_id"],
            "verb": "source_cleared",
            "reason": "來源本輪成功執行，但不再產出此項",
            "receipt": None,
        })
        cleared += 1
    return cleared, returned


# ── 來源蒐集（lazy import，避免 engine_b 反向依賴 Engine A/C/D）─────────────

def _fail_soft(collector: Any) -> list[dict[str, Any]]:
    """任何例外都回空清單——不讓池因為 Neo4j／Sheet／網路不通就整個壞掉。"""

    try:
        return list(collector())
    except Exception:
        return []


def collect_from_leads() -> list[dict[str, Any]]:
    """Raw／triaged leads 不屬 pq2；保留函式作相容面，永遠回空。"""
    return []


def collect_from_source_trace_reviews() -> list[dict[str, Any]]:
    """Fail-soft 外皮，維持既有呼叫面；健康狀態請改用 collect_all_with_health。"""

    return _fail_soft(_collect_source_trace_rows)


def _collect_source_trace_rows() -> list[dict[str, Any]]:
    """只有需要人類 authority 的 parked trace 才進 pq2；其餘仍屬 pq1/backlog。"""

    from engine_b.leads import load, trace_backlog

    out: list[dict[str, Any]] = []
    for row in trace_backlog(load()):
        if not row["requires_user"]:
            continue
        item: dict[str, Any] = {
            "type": "source_trace_review",
            "ref_id": row["lead_id"],
            "title": str(
                row.get("review_title")
                or f"追原報告／來源 access — {row['title'] or row['lead_id']}"
            ),
            "hint": str(
                row.get("review_hint")
                or "提供文件才算 go：把文件給我（放 library/private/inbox/ 或貼路徑），我讀完交報告；拿不到就 drop。"
                "不接受 claim、不入圖。若需付費，另核准 exact 金額／方案。"
            ),
            "source": "source_trace",
        }
        # 缺 X 三分法 ④（2026-10-30）：公司、管道、搜尋字、日期區間、拿到能不能翻候選狀態——跟著 lead refs 走到
        # 狀態塊的「已開口」與 ③b 的分組行（L16）。**有寫才帶**：沒標的 item 不出現這幾個鍵（分組行印「未標管道」、
        # 段 3 印「未標公司」），collector 列的形狀對既有來源一字不變。
        for key, src in (("company_id", "review_company"), ("channel", "review_channel"), ("search", "review_search"),
                         ("window", "review_window"), ("flips_state", "review_flips_state")):
            if row.get(src):
                item[key] = str(row[src])
        out.append(item)
    return out


def collect_from_research_actions() -> list[dict[str, Any]]:
    """Fail-soft 外皮，維持既有呼叫面；健康狀態請改用 collect_all_with_health。"""

    return _fail_soft(_collect_research_action_rows)


def _ra_graph_impact(action: Mapping[str, Any]) -> str:
    """一句話回答「核准這個 RA 對圖的影響是什麼」（2026-08-31 使用者要求）。

    **數的是圖的增量，不是文件大小**（2026-10-08，Phase 7 failure log #17）：讀 prepare 當下對圖算好、凍結在紀錄裡的
    `merge_side_effect_check.increment`（唯一 owner `loader.merge_side_effects.graph_increment`）——「新增 a 節點、b 邊、c claims
    （另 x 筆已在圖上或逐字保留）」。之前數凍結 payload 裡每份抽取**宣告**的節點／邊／claims：抽取檔會重新宣告引用到的既有節點、
    更正走廊整份重宣告，於是 [699] 印 +19 節點、20 邊、12 claims，實際新增 3、4、4（L12）。
    2026-10-08 之前的紀錄沒有 `increment`：節點用各文件的 `new_nodes` 聯集、邊用證據等級預告裡的新邊（`before=None`）——
    兩樣當時就對圖算過；claims 當時沒算，照實寫「claims 增量未記錄」。連這兩樣都沒有才退回宣告數，並寫明那是宣告數。
    並列 origin＋tier。解析失敗回空字串（fail-soft：影響行缺席，密度契約其餘不變）。

    ⚠ 兩個 key 都要認：draft（`library/leads/action_drafts/*.json`）用字串
    `extraction_json`，但 prepare 凍結後正規化成 dict `extraction`。本函式原本只讀前者，
    於是對**所有真實 RA** 都回空字串——2026-08-31 上線當天實測 328 個池內項目
    `graph_impact` 出現 0 次。這是 L13「管子只接了一頭」：機制寫好了，但讀的欄位
    不是消費端手上那份資料。
    """

    try:
        from loader.merge_side_effects import increment_line

        payload = action.get("payload") or {}
        n_nodes = n_edges = n_claims = 0
        origins: list[str] = []
        for doc in payload.get("documents") or []:
            raw = doc.get("extraction_json")
            if raw is None:
                raw = doc.get("extraction")
            ex = json.loads(raw) if isinstance(raw, str) else (raw or {})
            n_nodes += len(ex.get("nodes") or [])
            n_edges += len(ex.get("edges") or [])
            n_claims += len(ex.get("claims") or [])
            src = ex.get("source_doc") or {}
            origin = str(src.get("origin_entity") or "").strip()
            tier = src.get("evidence_tier")
            if origin:
                origins.append(f"{origin}（tier {tier}）" if tier else origin)
        if not (n_nodes or n_edges or n_claims):
            return ""
        check = action.get("merge_side_effect_check") or {}
        line = increment_line(check.get("increment"))
        if line is None or line.startswith("增量無法核對"):
            legacy = _legacy_increment_line(check)
            if legacy and line is not None:
                # 新收據但這次增量沒算出來、節點與證據預告有算到：照舊收據的精度印，並說出來（R2 2026-10-08 非阻擋 #5）
                legacy = f"{legacy}——這一筆的精確增量沒算出來"
            line = legacy or (
                f"文件宣告 {n_nodes} 節點、{n_edges} 邊、{n_claims} claims（不是增量：prepare 時沒對圖算）"
                if line is None else f"{line}：{n_nodes} 節點、{n_edges} 邊、{n_claims} claims")
        parts = [line]
        if origins:
            parts.append("來源：" + "、".join(dict.fromkeys(origins)))
        return "｜".join(parts)
    except Exception:
        return ""


def _legacy_increment_line(check: Mapping[str, Any]) -> str | None:
    """2026-10-08 之前的 prepare 收據：節點增量當時就對圖算過（`new_nodes`）；邊只記到**證據等級會變**的新邊
    （`before=None`）——沒有證據等級的新邊不在裡面（[692] 回放：收據 7 條、實際 9 條），所以寫「至少」；claims 沒算。"""
    documents = check.get("documents") or []
    evidence = check.get("evidence") or {}
    if not documents or any(d.get("status") != "checked" for d in documents) or evidence.get("status") != "checked":
        return None
    nodes = {n for d in documents for n in d.get("new_nodes") or ()}
    edges = [c for c in evidence.get("changes") or () if c.get("before") is None]
    return f"新增 {len(nodes)} 節點、至少 {len(edges)} 邊（舊收據：邊只記到有證據等級的、claims 增量未記錄）"


def _collect_research_action_rows() -> list[dict[str, Any]]:
    """等核准入圖的 Research Action → 經典 pq2。"""
    from intake.actions import iter_actions

    rows: list[dict[str, Any]] = []
    for action in iter_actions():
        if action.get("state") in {
            "ready", "applying", "partial", "ready_for_approval", "partial_apply"
        }:
            action_id = str(action.get("action_id") or action.get("id") or "")
            # RA 自己聲明的 focus company 優先。從 lead 來的 RA 由綁定 lead 提供
            # focus，但 decision gap work order 產出的 RA 根本沒有 lead 可綁——先前
            # 那類 RA 一律判成「未聲明 focus」而卡住，即使 cohort 早就指名了公司。
            declared = str(
                (action.get("payload") or {}).get("focus_company_id") or ""
            ).strip()
            try:
                from engine_b.leads import load as load_leads

                lead_store = load_leads()
                focuses = sorted({
                    str((lead.get("refs") or {}).get("focus_company_id") or "").strip()
                    for lead in lead_store["leads"].values()
                    if (lead.get("refs") or {}).get("research_action_id") == action_id
                } - {""})
            except Exception:
                focuses = []
            # 判定只住 `intake.focus.resolve_focus`（prepare 用同一個；failure log #3）：兩個來源說得不一樣就不猜、交還人工。
            from intake.focus import resolve_focus

            focus, blocker = resolve_focus(declared, focuses)
            handoff_hint = blocker or (
                f"核准 exact graph delta；focus company：{focus}。"
                "RA 內其他公司只作 evidence／relationship context，不自動建 cohort。"
            )
            superseded_by = (action.get("superseded_by") or {}).get("action_id")
            if superseded_by:
                # 同一個 session 宣告過被新版取代：apply 會拒收這一筆（failure log #3）
                handoff_hint = (f"已被 `{superseded_by}` 取代（同一個 session 換了新版）——drop 這一筆、不要 go；"
                                "apply 會拒收它")
            title = (
                action.get("slug")
                or action.get("title")
                or ((action.get("payload") or {}).get("report") or {}).get("title")
                or (action.get("review") or {}).get("title")
                or "Research Action"
            )
            row: dict[str, Any] = {
                "type": "ra_admission",
                "ref_id": action_id,
                "title": str(title),
                "hint": handoff_hint,
                "source": "research_action",
            }
            impact = _ra_graph_impact(action)
            if impact:
                row["graph_impact"] = impact
            if superseded_by:
                row["superseded_by"] = str(superseded_by)
            rows.append(row)
    return [r for r in rows if r["ref_id"]]


def _collect_engine_c_observation_rows() -> list[dict[str, Any]]:
    """待核准的 Engine C 人工觀測提案 → pq2。"""
    from engine_c.pending_observations import iter_pending

    rows: list[dict[str, Any]] = []
    for record in iter_pending():
        payload = record.get("payload") or {}
        if payload.get("kind") == "relation":
            # 判斷欄位的取代／並存關係（2026-10-14 取代鏈 A）——同一道 Engine C 判讀寫入 gate
            verb = "取代" if payload.get("relation") == "supersedes" else "與它們並存"
            rows.append({
                "type": "engine_c_observation",
                "ref_id": str(record["proposal_id"]),
                "title": f"Engine C 取代關係：{payload.get('ticker')} / {payload.get('field_name')}（同一期間兩筆生效，定哪一筆算數）",
                "hint": (
                    "核准後以 `todo complete-observation <編號>` 寫入取代關係（既有兩筆一字不改，只記哪一筆不再生效）；"
                    f"{payload.get('observation_id')} {verb} {'、'.join(payload.get('target_ids') or ())}；"
                    f"理由：{str(payload.get('reason'))[:120]}"
                ),
                "source": "engine_c",
            })
            continue
        rows.append({
            "type": "engine_c_observation",
            "ref_id": str(record["proposal_id"]),
            "title": (
                f"Engine C 觀測：{payload.get('ticker')} / {payload.get('field_name')}"
            ),
            "hint": (
                "核准後以 `todo complete-observation <編號>` 寫入 append-only ledger；"
                f"as_of={payload.get('as_of')}；來源={str(payload.get('source_ref'))[:80]}"
            ),
            "source": "engine_c",
        })
    return rows


def _collect_thesis_mutation_rows() -> list[dict[str, Any]]:
    """待核准的 thesis lifecycle 變更提案 → pq2。

    與 `thesis_lifecycle` 的差別：那是「這條 thesis 到期了，去複查」；這是「複查
    完了，主張它該轉成某個狀態」。前者由到期檢查產生，後者由研究結論產生。
    """
    from thesis.pending_lifecycle import iter_pending

    rows: list[dict[str, Any]] = []
    for record in iter_pending():
        payload = record.get("payload") or {}
        rows.append({
            "type": "thesis_mutation",
            "ref_id": str(record["proposal_id"]),
            "title": (
                f"thesis {payload.get('thesis_id')}："
                f"{payload.get('from_status')} → {payload.get('to_status')}"
            ),
            "hint": (
                "核准後以 `todo complete-thesis-mutation <編號>` 寫入 lifecycle.json；"
                f"理由：{str(payload.get('rationale'))[:120]}"
            ),
            "source": "thesis",
        })
    return rows


def collect_from_lifecycle() -> list[dict[str, Any]]:
    """Fail-soft 外皮，維持既有呼叫面；健康狀態請改用 collect_all_with_health。"""

    return _fail_soft(_collect_lifecycle_rows)


def _collect_lifecycle_rows() -> list[dict[str, Any]]:
    """到期／review_required／反證被判觸及的 thesis → 本機複查待辦（同一 thesis 只會有一筆，理由合併）。

    反證被判觸及（C3／A5，Phase 1 Step 1.5）：row 帶 `disproof_watch_ids`，`sync` 寫到 item 上；使用者對這一筆
    `go`／`drop` 時，同一個動作把那些 watch 標 `judgment.handled`——觸及的等待由這一筆接住，不會消失。"""
    from crons.thesis_freshness_check import lifecycle_due_detail, touched_disproof_by_thesis

    touched = touched_disproof_by_thesis()
    return [
        {
            "type": "thesis_lifecycle",
            "ref_id": tid,
            "title": f"thesis {tid}：{why}",
            "source": "lifecycle",
            **({"disproof_watch_ids": ids} if ids else {}),
            **({"disproof_touched_ids": sorted(str(w["watch_id"]) for w in touched.get(tid, []))}
               if touched.get(tid) else {}),
        }
        for tid, why, ids in lifecycle_due_detail(strict=True)
    ]


def _collect_watch_expiry_rows() -> list[dict[str, Any]]:
    """沒有自己複查週期的 watch（假設型等）到期、還沒處置 → `watch_decision`（Phase 1 Step 1.7；設計 B：thesis／讀圖
    來源的語意條件不在這裡——`expiry_class` 回 `thesis_review`／`reread`，重問併進 thesis 複查與節點重讀）。

    **每個到期事件恰好一個編號**：ref_id＝`<watch_id>@<expires>`——續等會改 `expires`，所以再到期是新的事件、
    新的編號；同一次到期重跑 sync 不重鑄。**用 `expires` 不用 `expired_at`**：CLI 的 sync 先收集、後由
    `check_watches` 標到期，到期當天收集時 watch 還是 active——這裡照日期認，當天就出編號，而且標記前後
    ref_id 相同（用 `expired_at` 會在標記後換 key、重鑄一號）。
    標題不得只寫 `co:*` 或 watch_id（使用者要不展開就知道主詞）。"""
    from engine_b import event_watch

    rows: list[dict[str, Any]] = []
    for watch in event_watch.load_watches().get("watches") or []:
        expired = watch.get("status") == "expired" or (
            watch.get("status") == "active" and event_watch.past_expiry(watch))
        if not expired or watch.get("expiry_resolution"):
            continue
        if event_watch.expiry_class(watch) != "decision":
            continue
        when = str(watch.get("expires"))
        rounds = len(watch.get("renewals") or []) + 1
        nth = f"（第 {rounds} 次到期）" if rounds > 1 else ""
        target = (f"假設 {watch.get('hypothesis_ref')}" if watch.get("hypothesis_ref")
                  else f"{','.join(str(e) for e in (watch.get('entities') or [])[:3])}")
        title = (f"等待到期、沒有對照到{nth}：{event_watch.condition_label(watch.get('fact') or watch.get('condition') or watch.get('note'))}"
                 f"（{target}）")
        rows.append({
            "type": "watch_decision",
            "ref_id": f"{watch['watch_id']}@{when}",
            "title": title,
            "hint": ("續等：python -m engine_b.todo resolve <編號> --verb pending --until <日期>｜放棄：drop｜"
                     "要研究就在互動 session 說；研究後已發生才 go（receipt 帶 outcome:touched＋內文提到這個 watch 的報告、"
                     "--quote 原文）"),
            "source": "watch_expiry",
        })
    return rows


def collect_all() -> list[dict[str, Any]]:
    return collect_all_with_health().rows


def _attach_go_authorization(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """把授權邊界掛到每一列，讓 collector 不必各自記得（L16）。

    掛在這裡而不是各個 collector：新增 collector 時不會有人記得補這兩個欄位，
    而漏掉時的預設會是「沒有邊界」——最危險的那個方向。
    """

    for row in rows:
        row.update(go_authorization(str(row.get("type") or "")))
    return rows


# 哪個 collector 負責哪些 pq2 類型。只有來源健康時，「該類型的 item 沒出現在
# incoming」才可解讀成「它完成了」；`manual` 沒有 collector，永遠不自動標記。
SOURCE_ITEM_TYPES: dict[str, frozenset[str]] = {
    "research_actions": frozenset({"ra_admission"}),
    "source_trace": frozenset({"source_trace_review"}),
    "lifecycle": frozenset({"thesis_lifecycle"}),
    # ⚠ 2026-09-22（Step 0a.4）：`"decisions": {"decision_review", "sheet_only_holding"}` 已移除。
    # 兩個 legacy kind 從此**沒有 collector**——與 `manual` 同形：缺席不代表完成（見上方 docstring）。
    "engine_c_observations": frozenset({"engine_c_observation"}),
    "thesis_mutations": frozenset({"thesis_mutation"}),
    "watch_expiry": frozenset({"watch_decision"}),
}


@dataclass(frozen=True)
class SourceCollection:
    """蒐集結果 ＋ 哪些來源真的成功執行過。

    四個 collector 都是 fail-soft（任何例外回空清單），這在斷線時是對的，但也
    製造了一個致命歧義：「來源成功執行、這個項目確實完成了」與「Neo4j 掛了、
    什麼都讀不到」在 sync 眼中長得一模一樣。少了 `healthy` 這個訊號，任何
    「來源消失就結案」的邏輯都會在斷線那次把整個池安靜清空。
    """

    rows: list[dict[str, Any]]
    healthy: frozenset[str]


# 待辦來源的唯一登記表。`collect_all_with_health` 與測試都由它導出，
# 因為手維護兩份清單的後果已經發生過：測試逐一 monkeypatch collector 名稱，
# 新增第 5、6 個 collector 時沒人記得更新，於是那兩個未被 patch 的 collector
# **讀到真實 private runtime 狀態**，測試從此隨 daily 產出漂移而恆紅
# （2026-08-13 發現）。恆紅的測試會讓整套 suite 失去鑑別力——下次真的壞掉時
# 是「2 failed」，沒人分得出差別（L13：成功與失敗在同一個訊號上同形）。
#
# 以「屬性名」而非函式物件登記，是為了讓 monkeypatch 能生效：collector 在
# 呼叫當下才由模組 globals 解析。
# ⚠ **2026-09-22（Phase 0 Step 0a.4）：`("decisions", "_collect_decision_rows")` 已從登記表移除。**
# 這一行就是「池子停止鑄 decision_review／sheet_only_holding 號」的唯一開關：collector 不在
# 登記表上就不會被呼叫，也永遠不會進 `healthy`——於是 `_mark_source_cleared` 一筆都不判定
# （它只看 healthy 列出的來源），**池裡既有的 17 筆歷史項目不會被自動標記或結案**。
# 它們在 Step 0c 由使用者授權的批次 `drop` 關閉，理由「機制退役」。
SOURCE_COLLECTORS: tuple[tuple[str, str], ...] = (
    ("research_actions", "_collect_research_action_rows"),
    ("source_trace", "_collect_source_trace_rows"),
    ("lifecycle", "_collect_lifecycle_rows"),
    ("engine_c_observations", "_collect_engine_c_observation_rows"),
    ("thesis_mutations", "_collect_thesis_mutation_rows"),
    # 2026-09-24 R2-b 兩輪 NO_GO 都曾回滾停登記；RB-1／RB-2／NB2 修好、到期成批改設計 B 後重新啟用（plan §0.7）。
    ("watch_expiry", "_collect_watch_expiry_rows"),
)


def collect_all_with_health() -> SourceCollection:
    """⚠ 2026-09-22（Step 0a.4）：`include_decisions` 參數已移除。

    原本它預設 `True`，呼叫端要主動關掉才不鑄 decision 型號。現在**只有一條路**——
    登記表上沒有 decisions collector，所以沒有開關可以把它打開（L15：權限要 deterministic，
    不留一個「傳個參數就回來了」的旁門）。
    """
    rows: list[dict[str, Any]] = []
    healthy: set[str] = set()
    sources: list[tuple[str, Any]] = [
        (name, globals()[attr]) for name, attr in SOURCE_COLLECTORS
    ]
    for name, collector in sources:
        try:
            collected = collector()
        except Exception:
            # 失敗就是失敗：不進 healthy，該來源的項目本輪一律不判定完成。
            continue
        rows += collected
        healthy.add(name)
    return SourceCollection(
        rows=_attach_go_authorization(rows), healthy=frozenset(healthy)
    )


# ── CLI ────────────────────────────────────────────────────────────────────

def _waiting_label(item: Mapping[str, Any]) -> str:
    waiting = item.get("waiting_on") or {}
    parts = [p for p in (waiting.get("until"), waiting.get("trigger")) if p]
    return "；".join(str(p) for p in parts) or "未指定觸發條件"


def _item_line(item: Mapping[str, Any]) -> str:
    if item.get("dispatch_status"):
        flag = (
            f"（pq1 {item['dispatch_status']}：{item.get('dispatch_ref')}；"
            "無需再次 go）"
        )
    else:
        flag = "（已 defer）" if item.get("deferred_at") else ""
    # 決策行（AGENTS.md 2026-08-29 定案）：第一行就要能決定要不要展開——
    # 做什麼（title）＋ go 授權什麼／不含什麼（GO_AUTHORIZATION，L16：分類跟著資料走）。
    # 已 dispatch 的項目不吃 go，不重複授權邊界。
    line = f"  [{item['n']}] {item['title']}{flag}"
    judged = judgment_text(item)
    if judged:                               # 入圖包的第一行：要你判斷的一句（盲點修法第 20 條②）
        line += f"\n        ↳ {judged}"
    if not item.get("dispatch_status"):
        scope = go_authorization(str(item.get("type") or ""))
        line += f"\n        ↳ go＝{scope['go_authorizes']}；不含{scope['go_excludes']}"
        # 圖影響一句話（2026-08-31 使用者要求）：核准了什麼、對圖加了什麼，
        # 不展開密度欄位也能決定。sync 時由凍結 payload 計算（L16：跟著資料走）。
        impact = str(item.get("graph_impact") or "").strip()
        if impact:
            line += f"\n        ↳ 圖影響：{impact}"
    # hint 是密度契約的內容（TL;DR），先前在 CLI 完全不顯示＝資訊遺失；
    # 決策行契約是改閱讀順序不減密度，故一併收在決策行下面。
    hint = str(item.get("hint") or "").strip()
    if hint and not item.get("dispatch_status"):
        line += f"\n        ↳ {hint}"
    return line


def _last_checkpoint(
    pool: Mapping[str, Any], n: int, verb: str
) -> dict[str, Any] | None:
    """取該編號最後一筆指定 verb 的 log。checkpoint 自己寫的理由比任何泛用
    提示準確——它知道 pq1 到底停在什麼 gate 上。"""

    for entry in reversed(pool.get("log") or []):
        if entry.get("n") == int(n) and entry.get("verb") == verb:
            return dict(entry)
    return None


def _render(pool: Mapping[str, Any]) -> str:
    items = active_items(pool)
    if not items:
        return "（待辦池已清空）"
    # 「等你決定」與「等世界發生某件事」分開呈現。後者仍在池中可稽核，
    # 但不佔用決策注意力——這是待辦池訊噪比的主要來源。
    # 第三區：來源已不再產出、很可能已完成的項目。它們既不需要你決定，也不是在
    # 等世界發生什麼——只是等你確認關閉。混進前兩區會讓池子看起來比實際更忙。
    cleared = [i for i in items if i.get("source_cleared")]
    rest = [i for i in items if not i.get("source_cleared")]
    # 已 dispatch 的項目先前混在決策佇列裡，區標寫「回覆用編號 go｜drop｜pending」
    # 而項目自己寫「無需再次 go」，自相矛盾；而且 awaiting_approval（pq1 做完、
    # 等人工 gate）與 queued（還沒開始）長得一模一樣，兩者對使用者的意義完全不同。
    # explicit waiting_on 是使用者／已完成研究對「下一個可執行觸發」的較新判斷，
    # 必須優先於舊 dispatch_status。否則一個已確認只能等 filing 的 work order，
    # 仍會因先前的 awaiting_approval 被錯列成「等人工 gate」。
    waiting = [i for i in rest if i.get("waiting_on")]
    rest = [i for i in rest if i not in waiting]
    gated = [i for i in rest if i.get("dispatch_status") == "awaiting_approval"]
    in_flight = [
        i for i in rest if i.get("dispatch_status") in {"queued", "researching"}
    ]
    rest = [i for i in rest if i not in gated and i not in in_flight]
    deciding = rest

    lines: list[str] = []
    if deciding:
        lines += ["待辦事項統整（回覆用編號；`<編號…> go｜drop｜pending`）", ""]
        by_type: dict[str, list[dict[str, Any]]] = {}
        for item in deciding:
            by_type.setdefault(item["type"], []).append(item)
        for item_type, group in by_type.items():
            lines.append(f"## {item_type} — {ITEM_TYPES[item_type]}")
            lines += [_item_line(item) for item in group]
            lines.append("")
    else:
        lines += ["待辦事項統整：目前沒有需要你決定的項目。", ""]

    if gated:
        # ⚠ 這一段原本把兩件事寫成同一句「等人工 gate」：真的在等你核准，以及
        # gate 早就 resolve 了卻沒人回頭動這張工單（2026-09-10 實測 [311]／[411]）。
        # 分開講，因為下一步不同——後者要完成 checkpoint，不是等你。
        gate_state = {row["n"]: row for row in gated_items(pool)}
        lines.append(
            f"## pq1 已交回，等人工 gate（{len(gated)} 項；不吃 go／drop／pending）"
        )
        for item in gated:
            state = gate_state.get(int(item["n"]), {})
            suffix = ""
            if state.get("state") == "gate_resolved":
                suffix = (
                    f"　⚠ 它等的 [{state['gate_n']}] 已 {state['gate_resolution']}"
                    "——gate 已消失，下一步是完成 pq1 checkpoint 並以 terminal receipt 結案"
                )
            elif state.get("state") == "no_pointer":
                suffix = "　⚠ 說不出在等哪個編號——這個等待沒有到期（INV-2）"
            lines.append(f"  [{item['n']}] {item['title']}{suffix}")
            checkpoint = _last_checkpoint(pool, item["n"], "pq1_awaiting_approval")
            reason = str((checkpoint or {}).get("reason") or "").strip()
            receipt = str((checkpoint or {}).get("receipt") or "").strip()
            if reason:
                lines.append(f"        ↳ {reason}")
            if receipt:
                lines.append(f"        ↳ packet：{receipt}")
            lines.append(f"        ↳ work order：{item.get('dispatch_ref')}")
        lines.append("")

    if in_flight:
        lines.append(f"## pq1 進行中（{len(in_flight)} 項，不需動作）")
        for item in in_flight:
            lines.append(
                f"  [{item['n']}] {item['title']}"
                f"（{item.get('dispatch_status')}：{item.get('dispatch_ref')}）"
            )
        lines.append("")

    if waiting:
        lines.append(f"## 等事件（{len(waiting)} 項，觸發前不需動作）")
        for item in waiting:
            lines.append(f"  [{item['n']}] {item['title']}")
            lines.append(f"        ↳ 等：{_waiting_label(item)}")
        lines.append("")

    if cleared:
        numbers = " ".join(str(item["n"]) for item in cleared)
        lines.append(
            f"## 已完成，待確認關閉（{len(cleared)} 項；確認無誤可回 `{numbers} drop`）"
        )
        for item in cleared:
            lines.append(f"  [{item['n']}] {item['title']}")
            lines.append(
                f"        ↳ {(item.get('source_cleared') or {}).get('reason', '')}"
            )
        lines.append("")
    return "\n".join(lines).rstrip()


def main(argv: list[str] | None = None) -> int:
    import argparse
    import sys

    ap = argparse.ArgumentParser(description="統一待辦池（廣義 pq2）")
    ap.add_argument("--pool", default=str(DEFAULT_POOL_PATH))
    sub = ap.add_subparsers(dest="command", required=True)

    p_list = sub.add_parser("list", help="列出待辦（不同步）")
    p_list.add_argument("--json", action="store_true")

    p_sync = sub.add_parser("sync", help="從各來源同步後列出")
    # ⚠ 2026-09-22（Step 0a.4）：`--no-decisions` 已移除——decisions collector 不在登記表上，
    # 沒有東西可以跳過，留著一個沒有作用的旗標會讓讀者以為預設是「有跑」。
    p_sync.add_argument("--json", action="store_true")

    p_standing = sub.add_parser(
        "standing-go",
        help="佇列段 2b：對常規授權類別（config/standing_authorization.json）執行使用者本來會下的 go；預設只列候選",
    )
    p_standing.add_argument("--run", action="store_true", help="實際 dispatch；預設只列出候選與跳過者")
    p_standing.add_argument("--leads", default="")
    p_standing.add_argument("--json", action="store_true")

    p_rec = sub.add_parser("recommend", help="鑄號的 session 寫建議（動詞＋一句理由）；心跳與 daily 短版組出可複製的批次那一行")
    p_rec.add_argument("numbers", nargs="+")
    p_rec.add_argument("--verb", required=True, choices=VERBS)
    p_rec.add_argument("--reason", required=True, help="一句理由：go 會讓哪個數字變；drop 附查過 pool 現值的查證命令")
    p_judge = p_rec.add_mutually_exclusive_group()
    p_judge.add_argument("--judgment", help="入圖包必填其一：包裡要你判斷的那一句（「這算不算」）")
    p_judge.add_argument("--mechanical", action="store_true", help="入圖包必填其一：沒有要你判斷的成分（純機械）")

    p_res = sub.add_parser("resolve", help="處理編號：go／drop／pending")
    p_res.add_argument("numbers", nargs="+")
    p_res.add_argument("--verb", required=True, choices=VERBS)
    p_res.add_argument("--reason", default="")
    p_res.add_argument("--receipt", default="")
    p_res.add_argument("--quote", default=None,
                       help="watch_decision 的 go 專用：outcome:touched 的文件原文逐字（L18）")
    p_res.add_argument(
        "--until", default=None,
        help="pending 專用：等到哪個日期（如 2026-08-27）。設了就歸入「等事件」，不再佔決策注意力。",
    )
    p_res.add_argument(
        "--trigger", default=None,
        help="pending 專用：等哪個事件（如「S-4 公開」）。必須同時帶 --until 或 --watch（INV-2：每個等待都要有到期）。",
    )
    p_res.add_argument(
        "--watch", default=None, metavar="EW_ID",
        help="pending 專用：綁一筆會叫醒這個編號的 Event Watch（wake_pq2＝這個編號、仍在等；到期由那筆 watch 承擔）。",
    )
    p_res.add_argument(
        "--event-type",
        default=None,
        choices=("decision_evidence_delta",),
        help="把人類 trigger 綁到可執行事件；目前支援 decision_evidence_delta。",
    )

    p_dispatch = sub.add_parser(
        "dispatch", help="把 decision／source-trace review 的 go checkpoint 成 pq1 job"
    )
    p_dispatch.add_argument("numbers", nargs="+")
    p_dispatch.add_argument("--leads", default="")
    p_dispatch.add_argument("--doc", default="",
                            help="向你要文件：使用者提供的文件（檔案路徑或網址）——提供文件才算 go；一次只能配一個編號")

    p_work = sub.add_parser("work", help="更新已 dispatch 的 source_trace_review pq1 job")
    p_work.add_argument("number", type=int)
    p_work.add_argument(
        "--to", required=True,
        choices=("researching", "awaiting_approval", "completed", "parked"),
    )
    p_work.add_argument("--receipt", required=True)
    p_work.add_argument("--reason", default="")
    p_work.add_argument("--leads", default="")
    p_work.add_argument(
        "--awaiting-gate", type=int, default=None,
        help="進 awaiting_approval 時：它在等哪個 pq2 編號（結構化 pointer，不要寫進 receipt）",
    )

    sub.add_parser(
        "gated",
        help="列出停在 awaiting_approval 的工單，並分辨『真的在等你』與『gate 已消失』",
    ).add_argument("--json", action="store_true")

    p_complete_obs = sub.add_parser(
        "complete-observation",
        help="核准後把 Engine C 觀測提案寫入 append-only ledger 並結案",
    )
    p_complete_obs.add_argument("number", type=int)

    p_add_tc = sub.add_parser(
        "add-theme-cohort",
        help="把主題等權組成分 spec 凍結進一個 manual pq2 編號（研究步驟用；互動專用）",
    )
    p_add_tc.add_argument("--spec", required=True,
                          help="spec JSON 檔（theme／members／excluded／reason；excluded 每項 {name, reason, company_ids}）")

    p_complete_tc = sub.add_parser(
        "complete-theme-cohort",
        help="核准後讀凍結 spec、比對 digest、寫主題等權組 ledger 並結案（bare go 拒收）",
    )
    p_complete_tc.add_argument("number", type=int)

    p_add_rb = sub.add_parser(
        "add-registry-batch",
        help="把名冊批次登記的條目凍結進一個 manual pq2 編號（研究步驟用；互動專用；起草見 engine_b.cli onboard-candidates --draft）",
    )
    p_add_rb.add_argument("--spec", required=True, help="spec JSON 檔（reason／entries）")

    p_complete_rb = sub.add_parser(
        "complete-registry-batch",
        help="核准後讀凍結 spec、比對 digest、整批重新驗證、寫名冊，並重算 lead 身分與停放等待（bare go 拒收）",
    )
    p_complete_rb.add_argument("number", type=int)

    p_complete_tm = sub.add_parser(
        "complete-thesis-mutation",
        help="核准後把 thesis lifecycle 變更寫入 lifecycle.json 並結案",
    )
    p_complete_tm.add_argument("number", type=int)

    p_complete_ra = sub.add_parser(
        "complete-ra",
        help="驗證 RA durable apply／publish 後結案 exact pq2 item",
    )
    p_complete_ra.add_argument("number", type=int)
    p_complete_ra.add_argument("--digest", required=True)
    p_complete_ra.add_argument("--company-id", default="")
    p_complete_ra.add_argument("--ticker", default="")
    p_complete_ra.add_argument("--leads", default="")

    p_batch = sub.add_parser("batch", help="套用批次語法，如 '1 3 go 4 drop'")
    p_batch.add_argument("reply")

    p_add = sub.add_parser("add", help="手動加入待辦")
    p_add.add_argument("title")
    p_add.add_argument("--hint", default="")
    p_add.add_argument("--ref", default="")
    p_add.add_argument("--company-id", default="",
                       help="co:*（名冊）；帶了之後 pending 會被每檔閉環認成使用者 defer（alpha.closure.deferred_tickers）")

    args = ap.parse_args(argv)
    if args.command in {"resolve", "batch", "dispatch"} or args.command.startswith("complete-"):
        require_interactive_owner()
    pool = load(args.pool)

    if args.command == "list":
        print(json.dumps(active_items(pool), ensure_ascii=False, indent=2)
              if args.json else _render(pool))
        return 0

    if args.command == "sync":
        retired = retire_legacy_pq1_items(pool)
        reconciled = _reconcile_disproof()  # 先對帳再收集（R2-b NB-3）
        collected = collect_all_with_health()
        result = sync(
            pool, collected.rows, healthy_sources=collected.healthy, reconciled=reconciled,
        )
        # 缺層閉環（Phase 9D Step 9D.5）：加在既有步驟最後、不動前面的順序（9E 影子在量 sync 的前段）
        result["missing_layer_loop"] = _missing_layer_loop(pool, args.pool, result)
        save(pool, args.pool)
        if args.json:
            print(json.dumps({**result, "items": active_items(pool)},
                             ensure_ascii=False, indent=2))
        else:
            migration = f"；移回 pq1 {retired}" if retired else ""
            wc = result.get("watch_counters") or {}
            watch_line = ""
            if wc:
                watch_line = (
                    f"；watch {wc.get('active', 0)} 筆"
                    f"（T1 {wc.get('t1_date', 0)}／T0 {wc.get('t0_passive', 0)}"
                    f"／可輪詢 {wc.get('t2_pollable', 0)}"
                    f"，本輪喚醒 {result.get('watch_woken', 0)}"
                    + (f"，收掉叫醒目標已結案的 {wc['orphan_closed']}" if wc.get("orphan_closed") else "")
                    + "）"
                )
                bf = wc.get("backfill_209")
                if isinstance(bf, dict):     # 9E.5 第 5 點：每天一行，0 也印（剩幾對是常駐計數）
                    watch_line += (f"；#209 回補沒跑（{bf['error']}）" if bf.get("error") else
                                   f"；#209 回補今天排回 {bf['docs']} 份文件 {bf['pairs']} 對（上限 {bf['limit']} 份、"
                                   f"今天先前已排 {bf['already_today']} 份），剩 {bf['remaining_docs']} 份 {bf['remaining_pairs']} 對"
                                   + (f"（文件不在線索帳 {bf['missing_docs']} 份 {bf['missing_pairs']} 對，不排）"
                                      if bf.get("missing_docs") else ""))
            rc = result.get("disproof_reconcile")
            reconcile_line = ("；反證對帳沒跑（失敗）" if rc is None else
                              "；⚠ 反證對帳：lifecycle 讀不到，本輪不動任何等待" if rc.get("lifecycle_unreadable") else
                              f"；反證對帳：登記 {len(rc['registered'])}、收掉 {len(rc['consumed'])}"
                              f"、sidecar 不符 {len(rc['sidecar_mismatch'])}"
                              + (f"、沒有結構化反證 {len(rc['no_structured'])}（由 Step 1.6 補登記）"
                                 if rc["no_structured"] else "")
                              + (f"、⚠ 對帳錯誤 {len(rc.get('errors') or [])}"
                                 if rc.get("errors") else ""))
            print(
                f"（新增 {result['added']}，目前 {result['active']} 項待辦"
                f"{migration}{watch_line}{reconcile_line}）\n"
            )
            from engine_b.decompose_proposals import loop_line

            print(loop_line(result["missing_layer_loop"]))
            print(_render(pool))
        return 0

    if args.command == "standing-go":
        from engine_b.leads import DEFAULT_LEADS_PATH

        outcome = standing_go(pool, leads_path=args.leads or DEFAULT_LEADS_PATH, dry_run=not args.run)
        if args.run:
            save(pool, args.pool)
        if args.json:
            print(json.dumps(outcome, ensure_ascii=False, indent=2))
        else:
            if outcome["dry_run"]:
                print(f"段2b 常規授權候選 {len(outcome['candidates'])} 項：{outcome['candidates'] or '—'}"
                      f"｜跳過 {len(outcome['skipped'])}（加 --run 執行）")
            else:
                done = [f"[{row['n']}]→{row['outcome']}" for row in outcome["done"]]
                print(f"段2b 常規授權：候選 {len(outcome['candidates'])}｜執行 {len(outcome['done'])}"
                      f"（{'、'.join(done) or '—'}）｜跳過 {len(outcome['skipped'])}｜失敗 {len(outcome['failed'])}")
            for row in outcome["skipped"]:
                print(f"  · [{row['n']}] 跳過：{row['reason']}")
            for row in outcome["failed"]:
                print(f"  ✗ [{row['n']}] {row['reason']}", file=sys.stderr)
        return 1 if outcome["failed"] else 0


    if args.command == "recommend":
        failures = 0
        for raw in args.numbers:
            try:
                recommend(pool, int(raw), args.verb, reason=args.reason,
                          judgment=MECHANICAL if args.mechanical else args.judgment)
                print(f"✓ [{raw}] 建議 {args.verb}")
            except (TodoError, ValueError) as exc:
                failures += 1
                print(f"✗ [{raw}]：{exc}", file=sys.stderr)
        save(pool, args.pool)
        return 1 if failures else 0

    if args.command == "resolve":
        failures = 0
        for raw in args.numbers:
            try:
                done = resolve(
                    pool, int(raw), args.verb,
                    reason=args.reason, receipt=args.receipt,
                    until=args.until, trigger=args.trigger,
                    event_type=args.event_type, quote=args.quote, watch=args.watch,
                )
                suffix = ""
                if done.get("resolution") == "stale_event":
                    suffix = f"（到期事件已過時，只結案編號：{done.get('receipt')}）"
                elif done.get("resolution") == "renewed":
                    suffix = f"（續等到 {args.until}：watch 回 active，這個編號結案——等待只住 registry）"
                elif args.verb == "pending" and (args.until or args.trigger):
                    suffix = f"（等：{args.until or args.trigger}" + (f"｜綁 {args.watch}" if args.watch else "") + "）"
                print(f"✓ [{raw}] → {args.verb}{suffix}")
            except (TodoError, ValueError) as exc:
                failures += 1
                print(f"✗ [{raw}]：{exc}", file=sys.stderr)
        save(pool, args.pool)
        return 1 if failures else 0

    if args.command == "gated":
        rows = gated_items(pool)
        if getattr(args, "json", False):
            print(json.dumps(rows, ensure_ascii=False, indent=2))
            return 0
        if not rows:
            print("沒有工單停在 awaiting_approval。")
            return 0
        label = {
            "waiting": "真的在等你核准",
            "gate_resolved": "⚠ gate 已消失（下一步：完成 pq1 checkpoint 並結案）",
            "no_pointer": "⚠ 說不出在等哪個編號——沒有到期（INV-2）",
        }
        for state in ("gate_resolved", "no_pointer", "waiting"):
            group = [r for r in rows if r["state"] == state]
            if not group:
                continue
            print(f"\n## {label[state]}（{len(group)} 項）")
            for row in group:
                gate = f"等 [{row['gate_n']}]" if row["gate_n"] else "無 pointer"
                origin = row["gate_origin"] or "—"
                print(f"  [{row['n']}] {row['title']}")
                print(f"        ↳ {gate}（pointer 來源：{origin}）"
                      f"｜最後更新 {row['dispatch_updated_at']}")
        return 0

    if args.command in {"dispatch", "work"}:
        from engine_b.leads import DEFAULT_LEADS_PATH

        failures = 0
        if args.command == "dispatch":
            if args.doc and len(args.numbers) != 1:
                print("✗ --doc 一次只能配一個編號（一份文件對一個要求）", file=sys.stderr)
                return 2
            for raw in args.numbers:
                try:
                    item = get(pool, int(raw))
                    if item["type"] == "source_trace_review":
                        result = dispatch_source_trace_review(
                            pool,
                            int(raw),
                            leads_path=args.leads or DEFAULT_LEADS_PATH,
                            document=args.doc or None,
                        )
                    else:
                        raise TodoError(
                            f"[{raw}] 類型 {item['type']} 不支援 pq1 dispatch"
                        )
                    save(pool, args.pool)
                    print(f"✓ [{raw}] → pq1 queued {result['item']['dispatch_ref']}")
                except (TodoError, KeyError, ValueError) as exc:
                    failures += 1
                    print(f"✗ [{raw}]：{exc}", file=sys.stderr)
        else:
            try:
                item = get(pool, args.number)
                if item["type"] == "source_trace_review":
                    result = checkpoint_source_trace_review(
                        pool,
                        args.number,
                        leads_path=args.leads or DEFAULT_LEADS_PATH,
                        to_status=args.to,
                        receipt=args.receipt,
                        reason=args.reason,
                    )
                else:
                    raise TodoError(
                        f"[{args.number}] 類型 {item['type']} 不支援 pq1 checkpoint"
                    )
                save(pool, args.pool)
                print(f"✓ [{args.number}] pq1 → {args.to} ({args.receipt})")
            except (TodoError, KeyError, ValueError) as exc:
                failures += 1
                print(f"✗ [{args.number}]：{exc}", file=sys.stderr)
        return 1 if failures else 0

    if args.command == "complete-observation":
        try:
            result = complete_engine_c_observation(pool, args.number)
            save(pool, args.pool)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0
        except TodoError as exc:
            print(f"✗ [{args.number}]：{exc}", file=sys.stderr)
            return 2

    if args.command == "add-theme-cohort":
        try:
            spec = json.loads(Path(args.spec).read_text(encoding="utf-8"))
            item = propose_theme_cohort(pool, spec)
            save(pool, args.pool)
            print(f"✓ [{item['n']}] {item['title']}｜digest {item[FROZEN_SPEC_KEY]['digest'][:16]}")
            return 0
        except (TodoError, OSError, ValueError) as exc:
            print(f"✗ add-theme-cohort：{exc}", file=sys.stderr)
            return 2

    if args.command == "complete-theme-cohort":
        try:
            result = complete_theme_cohort(pool, args.number)
            save(pool, args.pool)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0
        except TodoError as exc:
            print(f"✗ [{args.number}]：{exc}", file=sys.stderr)
            return 2

    if args.command == "add-registry-batch":
        try:
            spec = json.loads(Path(args.spec).read_text(encoding="utf-8"))
            item = propose_registry_batch(pool, spec)
            save(pool, args.pool)
            print(f"✓ [{item['n']}] {item['title']}｜digest {item[FROZEN_SPEC_KEY]['digest'][:16]}")
            return 0
        except (TodoError, OSError, ValueError) as exc:
            print(f"✗ add-registry-batch：{exc}", file=sys.stderr)
            return 2

    if args.command == "complete-registry-batch":
        try:
            result = complete_registry_batch(pool, args.number)
            save(pool, args.pool)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0
        except (TodoError, OSError, ValueError) as exc:
            print(f"✗ [{args.number}]：{exc}", file=sys.stderr)
            return 2

    if args.command == "complete-thesis-mutation":
        try:
            result = complete_thesis_mutation(pool, args.number)
            save(pool, args.pool)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0
        except TodoError as exc:
            print(f"✗ [{args.number}]：{exc}", file=sys.stderr)
            return 2

    if args.command == "complete-ra":
        try:
            result = complete_ra_admission(
                pool,
                args.number,
                action_digest=args.digest,
                company_id=args.company_id or None,
                ticker=args.ticker or None,
                leads_path=args.leads or None,
            )
            save(pool, args.pool)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0
        except (TodoError, KeyError, OSError, ValueError) as exc:
            print(f"✗ [{args.number}]：{exc}", file=sys.stderr)
            return 1

    if args.command == "batch":
        from engine_b.batch import parse_batch_reply

        parsed = parse_batch_reply(args.reply)
        if not parsed:
            print("無法解析批次語法（需要「數字…動詞」配對）", file=sys.stderr)
            return 1
        outcome = apply_batch(pool, parsed)
        save(pool, args.pool)
        print(json.dumps(outcome, ensure_ascii=False))
        return 0 if not outcome["failed"] else 1

    if args.command == "add":
        # 每檔閉環的「使用者已 defer」只讀結構化的 company_id／ticker；decision_lab 退役後沒有任何產生端會寫它
        # （Phase 7 failure log #18）。身分走名冊（INV-1），讀不到就不寫。
        if args.company_id:
            from identity.registry import get_registry

            if not get_registry().has_company(args.company_id):
                print(f"✗ --company-id {args.company_id} 不在名冊（INV-1）；沒有寫入", file=sys.stderr)
                return 2
        before_next_n = int(pool["next_n"])
        was = {it["n"]: (it["title"], it.get("hint") or "") for it in pool["items"]}
        item = upsert(
            pool, item_type="manual",
            ref_id=args.ref or f"manual:{pool['next_n']}",
            title=args.title, hint=args.hint, source="manual",
        )
        if args.company_id:
            item["company_id"] = args.company_id
        save(pool, args.pool)
        if int(pool["next_n"]) == before_next_n:
            # upsert 是冪等的（同 type+ref_id 未 resolve 就更新原項），但那代表**沒有鑄新號**，
            # 而且原本的 title／hint 已被覆蓋。不說出來的話，呼叫者會以為自己拿到了新編號。
            old_title, old_hint = was.get(item["n"], ("", ""))
            print(f"⚠ 未鑄新號：(manual, {item['ref_id']}) 已在池中且未 resolve，改成更新既有 [{item['n']}]。")
            if old_title and old_title != item["title"]:
                print(f"  ↳ 原 title 已被覆蓋：{old_title}")
            if args.hint and old_hint and old_hint != (item.get("hint") or ""):
                print(f"  ↳ 原 hint 已被覆蓋：{old_hint}")
            print("  ↳ 要另鑄一個編號，請換一個 --ref。")
        print(f"✓ 已加入 [{item['n']}] {item['title']}")
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
