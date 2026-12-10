"""每檔閉環（research-drain 佇列段 5）的機器工單、終局判定與下一檔選取——2026-09-09 研究閉環 P3。

## 這一層回答什麼

> 哪些 tracked／已 materialize 的標的還沒到終局？終局有幾檔？下一檔該補誰、為什麼是它？

工單不是新分類：它**照抄** analyst view artifact 的 `readiness.blocker_details`（每格帶 `absence_kind`／`settled`），
那正是「這一檔還缺什麼」的機器清單（L16：分類已經存在，跟著資料走到消費端）。本模組只做三件確定性的事：
判終局、算計數、排下一檔。

## 終局（closure）——「做完」必須是機器查得出來的

| 終局 | 判準 |
|---|---|
| `ready` | readiness 是 `ready`／`ready_with_flags` |
| `settled` | readiness `blocked`，但每一個 blocker 都 `settled=true`（刻意不主張／方法不適用／能力不存在）——這是誠實的答案，不是失敗 |
| `awaiting_report` | 建模目標期間（共識 `0y`）**已經結束但財報還沒公布**——這一段期間裡這一檔在結構上服務不了（2026-09-12 補） |
| （未到終局） | 至少一個 blocker 未 settled，且目標期間尚未結束 |

⚠ **`awaiting_report` 與 `settled` 的差別是出口，不是嚴格程度。** `settled` 是「這已經是答案，
不用動作」；`awaiting_report` 是「現在沒有人能動，但它會自己解開」——財報公布並被記成基期觀測後，
共識的 `0y` 往前滾，旗標自動消失。**所以它不需要另外的到期日，出口寫在判定本身裡**（INV-2）。
它也不是放寬：那幾檔的 readiness 一格都沒變好，變的只有「gate 要不要每輪再問你一次」。

⚠ 「掛在 pq2 編號上」在 v1 只**計數**不算終局：artifact 不帶 pq2 連結，要硬推會變成第二份對照表。

## 下一檔選取（確定性；寫在程式不寫在 skill 散文）

依序比較，先分出高下者定案：
1. **有同期 EPS 共識**（Engine C `consensus_estimates`）——沒有共識連兩桿拆解都做不了
2. **forward EPS 共識為正**——v1 只有本益比法，虧損公司等 P6
3. **產業能加一**——該檔所屬產業目前**沒有** ready 檔（分散度優先於主線，2026-09-09 使用者定案）
4. **有帶 substitutability 的結構邊**——沒有的排後（2026-09-23 前是瓶頸排序名次；排序退役）
5. ticker 字典序（tie-break，讓結果可重現）

**深度優先**由 skill 執行：第 N 檔未到終局不開第 N+1 檔，除非它卡在 pq2 或世界。本模組只給順序。

## 不做的事

不寫任何 authority、不重算任何判讀、不呼叫 LLM；讀不到某個來源就把那一欄留 `None` 並在 notes 說明，不補 0。
"""
from __future__ import annotations

from datetime import date

from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping, Sequence

READY_STATES: frozenset[str] = frozenset({"ready", "ready_with_flags"})

#: 選取規則的**可讀版本**——與 `_sort_key` 一一對應；drain／skill 印這個，不另寫一份。
#: ⚠ 2026-10-07（Phase 7 Step 7.0g-2）：「有同期 EPS 共識」「forward EPS 共識為正（v1 只有本益比法）」兩條退役（Phase 0 殭屍）。
NEXT_PICK_RULE: tuple[str, ...] = (
    "使用者沒有明示 defer（pq2 有 deferred_at 的往後排，仍列出不藏）",
    "產業能加一（所屬產業尚無 ready 檔）",
    "有帶 substitutability 的結構邊（沒有的排後；結構表讀不到的居中）",
    "已有基期觀測（缺的要另外找一手年報／決算短信，實測成本約 3 倍）",
    "ticker 字典序",
)


@dataclass(frozen=True, slots=True)
class BacklogRow:
    ticker: str
    readiness: str
    open_panels: tuple[str, ...]
    settled_panels: tuple[str, ...]
    absence_kinds: Mapping[str, str] = field(default_factory=dict)
    # ⚠ 2026-10-07（Phase 7 Step 7.0g-2）：`has_consensus`／`forward_eps_positive` 兩欄退役——它們餵的兩條排序
    # （「有同期 EPS 共識」「forward EPS 為正」）理由引用的 `alpha/fundamental/bridge.py` 在 Phase 0 已刪（殭屍），
    # 而它們讓有共識的大型股排在前面，與決定紀錄 G4（預算從深挖大公司移到列舉薄層的供應商）相反。
    sector: str | None = None
    #: 結構表上這檔有沒有任何一條帶 `substitutability` 的向下邊。`None`＝結構表讀不到。
    #: ⚠ 2026-09-23（Step 0b.3）之前這一格是 `bottleneck_rank`（可行動排序名次）；排序退役後
    #: 只剩它原本真正在回答的那件事——「這檔寫得出有資訊的 Q1 嗎」。
    has_structure_edge: bool | None = None
    has_base_observation: bool | None = None
    #: 這一檔在 pq2 有未結案且被使用者明示 defer 的項目。
    #: **它不是啟發法，是使用者的一句話**，所以排在四條研究判準之前。
    user_deferred: bool = False
    #: 建模目標期間**已經結束、但財報還沒公布**時，這裡是那個期間的期末日（ISO）。
    #: `None` ＝不在這個狀態（期末在未來，或讀不到共識）。
    #: ⚠ 判定用到「今天」，所以它由 provider 算好帶進來——`alpha/closure.py` 保持無時鐘。
    awaiting_report_since: str | None = None
    generated_at: str | None = None
    #: 閉環母體（2026-10-07，Phase 7 Step 7.0g-2；plan A4、failure log #22 選項②）：封閉字彙 `POPULATIONS`。
    #: provider 用 `population_for` 算好帶進來（要讀候選板、結構表、lifecycle）。**預設 `in`**＝沒算或讀不到時
    #: 留在母體——寧可多排一檔，不因為讀不到就退出（INV-3）。
    population: str = "in"
    #: 母體外那幾檔的理由（逐檔列名用：非倍率附市值與覆蓋、邊緣沒座位附上次短檢查日）。
    population_reason: str | None = None
    #: 邊緣沒座位：「坐哪一層」短檢查到期了嗎（90 天內有 v2 敘事＝查過）。用到今天，所以 provider 算（本檔無時鐘）。
    short_check_due: bool | None = None
    #: 等主題組（2026-10-08，Phase 7 failure log #26）：這一檔**還沒有任何 v2 敘事**、而且被一個還沒落地的主題等權組提案
    #: （pq2 凍結的 spec）點名——成員，或 2026-10-30 起排除名單的 `company_ids`（#114）→ 那個 pq2 編號。
    #: plan 7.1 ④：那條鏈的組要在第一份敘事之前定義（已定價的相對比較才有事先登記的
    #: 參照）；10-05 散熱四檔照閉環佇列寫了敘事、組晚落地，驗收⑤不成立。provider 讀待辦池算好帶進來（本檔不讀檔）。
    awaiting_cohort: int | None = None
    #: 等入圖（2026-10-08，Phase 7 failure log #51）：邊緣沒座位、短檢查結論①補供貨邊——focus 是這一檔的 `ra_admission`
    #: 還在 pq2 → 那個 pq2 編號。原本只認得②③的出口（90 天內有 v2 敘事），①掛了 pq2 之後仍顯示「短檢查到期」、被當成
    #: 可自主推進——下一個 session 會重做同一個短檢查。provider 讀待辦池＋RA 紀錄算好帶進來（本檔不讀檔）。
    awaiting_admission: int | None = None

    @property
    def queued(self) -> bool:
        """在不在段 5 的佇列裡（`rank_backlog`／`closure_gate`／`open_profile` 都讀這一格）。

        母體內：照舊「未到終局」。非倍率：永遠不排（它的文件進層說明當證據，不寫敘事）。
        邊緣沒座位：短檢查到期才排（沒查過、或上次查超過 90 天）——每個等待都有到期（INV-2）；
        短檢查結論①的入圖包還在 pq2 時不排（出口是那個編號：go＋apply 之後它有座位、自己進母體；drop 了又到期）。
        等主題組：組落地前不排（它的出口是那個 pq2 編號：go＋complete 之後自動回到佇列；drop 了也回來）。
        """
        if self.awaiting_cohort is not None:
            return False
        if self.population in ("non_multiple", "not_buyable"):
            return False
        if self.population == "edge_no_seat":
            return bool(self.short_check_due) and self.awaiting_admission is None
        return self.terminal is None

    @property
    def terminal(self) -> str | None:
        """三種終局，不是兩種。

        `awaiting_report` 是 2026-09-12 補的第三種：目標期間（＝基期後一個會計年度，
        也就是共識的 `0y`）**已經結束但財報還沒公布**。這一段期間裡這一檔在結構上就是
        服務不了的——`HorizonAssumption` 契約要求 `horizon_end > created_at`（INV-2：
        寫下時就已經過去的等待不是判斷），而目標期末已經在過去。

        ⚠ 兩邊各自都對，錯的是把兩件事壓在同一個表示上：共識的 `0y` 標籤在財報公布前
        會一直指向已結束的那一年（provider 的慣例），而 horizon 要求未來（契約）。
        L12 的處方是**先分開再各自定規則**，不是放寬其中一邊——放寬 horizon 等於憑空
        編一個期末，改用 `+1y` 當目標則會讓基期與目標之間跳過一個未公布年度。

        ⚠ 它與 `settled` 的差別是**出口**：`settled` 是「這已經是答案」，本狀態是
        「現在沒人能動，但它會自己解開」——財報公布並被記成基期觀測之後，`0y` 往前滾，
        這個旗標就自動消失。所以它不需要另外的到期日；出口寫在判定本身裡。
        """
        if self.readiness in READY_STATES:
            return "ready"
        if not self.open_panels and self.settled_panels:
            return "settled"
        if self.awaiting_report_since:
            return "awaiting_report"
        return None


# ---------------------------------------------------------------------------
# 純函式：終局／排序／摘要
# ---------------------------------------------------------------------------

def target_period_end_in_artifact(payload: Mapping[str, Any]) -> str | None:
    """artifact 自己帶的建模目標期末（ISO）；沒有就 `None`。**不推導、不 parse 散文**。

    ⚠ **它與共識 `0y` 的期末是同一個數**，這是量出來的不是假設的：2026-09-19 對 73 檔
    逐檔比對 `headline.context.period_end` 與 `_target_period_ends()`（共識 `0y`），
    **73/73 相同、0 例外、兩邊都沒有的 0 檔**。兩者本來就同源
    （`alpha/fundamental/model.py` 的 `target = actuals.period.shifted(1)`）。
    """
    # ⚠ **這個函式的兩個呼叫端餵進來的形狀不同**，而它必須兩種都認得：
    #   `collect_backlog`  → 完整 artifact：`payload["view"]["headline"]`
    #   `webapp.materialize._overview` → analyst view 本身：`payload["headline"]`
    # 2026-09-19 第一版只認得前者，於是 materialize 寫進 `closure_terminal` 的仍然
    # 回不出第三種終局——**而 `period_end` 那一格明明已經在 artifact 裡了**。
    # 這正是 L17-1：機制只認得寫它的人當時手上那個案例，而且它不會壞、不會報錯。
    nested = payload.get("view")
    headline = (nested or {}).get("headline") if isinstance(nested, Mapping) else None
    if not isinstance(headline, Mapping):
        headline = payload.get("headline")
    context = (headline or {}).get("context") if isinstance(headline, Mapping) else None
    raw = (context or {}).get("period_end") if isinstance(context, Mapping) else None
    return str(raw)[:10] if raw else None


def row_from_artifact(ticker: str, payload: Mapping[str, Any], *,
                      today: date | None = None) -> BacklogRow:
    """從一份 analyst view artifact 抄出工單列（不推論、不 parse 散文）。

    ⚠ **`today` 給了才判得出第三種終局**（`awaiting_report`）。不給就留 `None`——
    那不是「未結束」，是「沒問過時鐘」，該檔會照舊算成未到終局（寧可多排一檔，INV-3）。

    事發 2026-09-19：這個函式先前**結構上只可能回兩種終局**，因為它拿不到目標期末；
    而 `webapp/materialize.py` 那一行的註解逐字寫著「ready／settled／None」
    ——**把缺陷寫成了規格**。後果是 `webapp status` 說「等財報 4 檔（會自己解開）」，
    而同一批資料在 APP 被 `_group_of` 歸進「還沒做」。同一個分類、兩條路徑、兩個答案（L16）。
    修法不是讓 APP 自己算一份，是**把它缺的那一格送到它手上**——而那一格
    （`headline.context.period_end`）artifact 裡本來就有。
    """
    readiness = payload.get("readiness") or {}
    details = readiness.get("blocker_details") or []
    open_panels = tuple(str(d["panel"]) for d in details if not d.get("settled"))
    settled_panels = tuple(str(d["panel"]) for d in details if d.get("settled"))
    kinds = {str(d["panel"]): str(d.get("absence_kind") or "") for d in details}
    awaiting: str | None = None
    if today is not None:
        end = target_period_end_in_artifact(payload)
        if end:
            try:
                awaiting = end if date.fromisoformat(end) <= today else None
            except ValueError:
                awaiting = None
    return BacklogRow(
        ticker=ticker, readiness=str(readiness.get("state") or "blocked"),
        open_panels=open_panels, settled_panels=settled_panels, absence_kinds=kinds,
        awaiting_report_since=awaiting,
        generated_at=str(payload.get("generated_at") or "") or None,
    )


def pending_cohort_members(pool: Mapping[str, Any], resolve: Any = None) -> dict[str, int]:
    """還沒落地的主題等權組提案點名的檔（成員**與排除名單**）→ 那個 pq2 編號（failure log #26／#114）。純函式，只讀待辦池的
    結構化欄位：未結案、`frozen_spec.kind == "theme_cohort"` 的項目（`engine_b.todo.propose_theme_cohort` 凍結的 spec）。
    同一檔出現在兩個未落地的提案裡取編號小的（先提的那個）。

    排除名單：新鏈的「第一份敘事」以鏈計、不以檔計——組外的公司同樣要等組落地（#26 第 2 次）。它讀 excluded 條目的
    `company_ids`（2026-10-30 起鑄號必填），`resolve(company_id)` 由 provider 給（查名冊的 research ticker；讀不到回 None
    ——那一家就不算，不猜）；沒給 `resolve`、或舊 spec 沒有 `company_ids`，排除名單照舊不算。"""
    out: dict[str, int] = {}
    for item in sorted((i for i in (pool.get("items") or ()) if not i.get("resolved_at")), key=lambda i: i["n"]):
        frozen = item.get("frozen_spec") or {}
        if frozen.get("kind") != "theme_cohort":
            continue
        spec = frozen.get("spec") or {}
        for member in spec.get("members") or ():
            ticker = str(member.get("ticker") or "").upper()
            if ticker:
                out.setdefault(ticker, int(item["n"]))
        if resolve is None:
            continue
        for entry in spec.get("excluded") or ():
            for company_id in entry.get("company_ids") or ():
                ticker = str(resolve(str(company_id)) or "").upper()
                if ticker:
                    out.setdefault(ticker, int(item["n"]))
    return out


def pending_admission_focus(pool: Mapping[str, Any], focus_ticker: Any) -> dict[str, int]:
    """還沒結案的 `ra_admission` → 它 focus 的那一檔（research ticker）→ pq2 編號（failure log #51）。純函式：
    `focus_ticker(ref_id)` 由 provider 給（讀 RA 紀錄的 `payload.focus_company_id` 再查名冊），讀不到回 None——那一號就不算，
    那一檔維持「短檢查到期」（不猜）。同一檔有兩包取編號小的（先鑄的那個）。"""
    out: dict[str, int] = {}
    for item in sorted((i for i in (pool.get("items") or ()) if not i.get("resolved_at")), key=lambda i: i["n"]):
        if item.get("type") != "ra_admission" or not item.get("ref_id"):
            continue
        ticker = focus_ticker(str(item["ref_id"]))
        if ticker:
            out.setdefault(str(ticker).upper(), int(item["n"]))
    return out


def sectors_with_ready(rows: Iterable[BacklogRow]) -> frozenset[str]:
    return frozenset(r.sector for r in rows if r.terminal == "ready" and r.sector)


def _sort_key(row: BacklogRow, ready_sectors: frozenset[str]) -> tuple:
    # True 排前面；None（讀不到）排在 False 之前、True 之後
    def _flag(value: bool | None) -> int:
        return 0 if value is True else (1 if value is None else 2)

    return (
        # 第 0 條（2026-09-11）：「使用者剛說先不要」與「系統排第一」不得同時成立（L12）。
        # 往後排、**不過濾**——藏起來會讓「沒做」與「不存在」同形（INV-3）。
        # 它排在研究判準之前，因為那幾條是機器對研究價值的啟發法，而這一條是
        # 使用者的明示指示；讓啟發法蓋過指示，方向就反了。
        1 if row.user_deferred else 0,
        # 只有「產業已知、且該產業還沒有 ready 檔」才算能加一；產業未知（不在排序內）不給分散度加分
        0 if (row.sector and row.sector not in ready_sectors) else 1,
        _flag(row.has_structure_edge),
        # 成本維度（2026-09-11 使用者定案）：**只破平手**——放在四條判準之後、ticker 之前。
        # 不放在 ticker 之後：那一格永遠碰不到（ticker 唯一），會變成看起來生效的死設定。
        # 它不是「先做簡單的」——前四條的相對順序一格都沒動；它只在前四條完全同分時，
        # 讓順序不再對「這一檔要不要另外去找一手年報」盲目（實測成本差約 3 倍）。
        _flag(row.has_base_observation),
        row.ticker,
    )


def rank_backlog(rows: Sequence[BacklogRow]) -> list[BacklogRow]:
    """在佇列裡的列（`BacklogRow.queued`），依 NEXT_PICK_RULE 排序。到終局的、母體外的不在裡面。"""
    ready_sectors = sectors_with_ready(rows)
    pending = [r for r in rows if r.queued]
    return sorted(pending, key=lambda r: _sort_key(r, ready_sectors))


#: 閉環母體的封閉字彙（2026-10-07，Phase 7 Step 7.0g-2；plan A4、failure log #22 選項②）。
#: in＝已持有 ∪ 有 thesis（使用者明示）∪（邊緣或量不到 ∩ 供給側有座位）∪ 現行候選（缺 X／可開；舊的等回落讀成可開）；
#: non_multiple＝需求錨大買家／超大型權值（2026-12-06 Phase 9A 起；100 億市值門檻開著時另含非邊緣）、沒持有、沒有 thesis、
#: 不是現行候選——不寫敘事，它的文件進層說明當在位者或客戶的證據；
#: edge_no_seat＝邊緣或量不到但圖上沒有供貨座位——做一次「坐哪一層」短檢查，90 天後重問；
#: not_buyable＝邊緣或量不到但買不到（`config/execution_access.json` 的例外；2026-11-19 使用者「可以做」，688818.SS）——
#: 11-03 起不寫個股敘事、只當層證據；例外過了重查日就照市場規則算、自己回母體（INV-2）。
POPULATIONS: tuple[str, ...] = ("in", "non_multiple", "edge_no_seat", "not_buyable")
#: 現行候選（這幾個狀態本身就是「還在研究」，不論邊緣與座位都留在母體）。候選板的列照讀法給狀態
#: （`CandidateState.effective`，2026-11-03 起等回落併回可開），這裡不必認得退役的字。
_CANDIDATE_STATES_IN: frozenset[str] = frozenset({"missing", "open"})
#: 邊緣沒座位的短檢查多久重問一次（天）。
SHORT_CHECK_DAYS = 90


def population_for(*, held: bool | None, has_thesis: bool | None, candidate_state: str | None,
                   edge_state: str | None, has_seat: bool | None, edge_pending: bool | None = None,
                   buyable: bool | None = None, hard_gate_enabled: bool = True,
                   is_mega_anchor: bool = False) -> tuple[str, str]:
    """→ (母體, 理由代碼)。**每一檔各自判的是非題，不跨檔比較**（G2）。純函式。

    讀不到（None）的那一格一律往「留在母體」那一邊倒：邊緣判定讀不到 → in；座位讀不到 → in——
    不因為讀不到就退出（INV-3）。
    2026-12-06 Phase 9A Step 9A.2：`hard_gate_enabled=False` 時拆除 100 億市值／12 家分析師排除門檻，
    不再因 `edge_state == "not_edge"` 踢出母體；僅 `is_mega_anchor=True`（需求錨大買家與超大型 Beta 核心權值）
    退出 Alpha 做深母體（`non_multiple` / `mega_anchor`）。
    """
    if held:
        return "in", "held"
    if has_thesis:
        return "in", "thesis"
    if candidate_state in _CANDIDATE_STATES_IN:
        return "in", "candidate"
    if is_mega_anchor:
        return "non_multiple", "mega_anchor"
    if hard_gate_enabled and edge_state == "not_edge":
        if edge_pending:
            return "in", "not_edge_pending"
        return "non_multiple", "not_edge"
    if buyable is False:
        return "not_buyable", "not_buyable"
    if edge_state in ("edge", "unmeasurable") or (not hard_gate_enabled and edge_state == "not_edge"):
        if has_seat is False:
            return "edge_no_seat", "no_supply_seat"
        return "in", ("seat" if has_seat else "seat_unknown")
    return "in", "edge_unknown"


def explain_pick(row: BacklogRow, ready_sectors: frozenset[str]) -> str:
    parts = [
        *(["⚠ 使用者已 defer 相關 pq2——已往後排，仍列出"] if row.user_deferred else []),
        *(["邊緣但圖上沒有供貨座位——這一輪做「坐哪一層」短檢查（補供貨邊、開發中、或不坐任何層）"]
          if row.population == "edge_no_seat" else []),
        (f"產業「{row.sector}」尚無 ready 檔" if row.sector and row.sector not in ready_sectors
         else (f"產業「{row.sector}」已有 ready 檔" if row.sector else "產業未知（結構表上沒有它走得到錨的邊）")),
        ("有帶 substitutability 的結構邊" if row.has_structure_edge
         else ("結構表未讀到" if row.has_structure_edge is None else "沒有帶 substitutability 的結構邊")),
        ("已有基期觀測" if row.has_base_observation
         else ("基期觀測未讀到" if row.has_base_observation is None else "無基期觀測（要先找一手年報）")),
    ]
    return "；".join(parts)


def summarize(rows: Sequence[BacklogRow]) -> dict[str, Any]:
    # 終局三種只數母體內的列（7.0g-2）：母體外的檔不是「做完了」，是「不在這個佇列」——分開列，不混進終局數。
    inside = [r for r in rows if r.population == "in"]
    ready = [r for r in inside if r.terminal == "ready"]
    settled = [r for r in inside if r.terminal == "settled"]
    awaiting = [r for r in inside if r.terminal == "awaiting_report"]
    ready_sectors = sectors_with_ready(rows)
    all_sectors = {r.sector for r in rows if r.sector}
    ranked = rank_backlog(rows)
    nxt = ranked[0] if ranked else None
    return {
        "total": len(rows),
        "ready": sorted(r.ticker for r in ready),
        "settled": sorted(r.ticker for r in settled),
        "awaiting_report": sorted(r.ticker for r in awaiting),
        "awaiting_report_detail": {r.ticker: r.awaiting_report_since for r in
                                   sorted(awaiting, key=lambda x: x.ticker)},
        "terminal_count": len(ready) + len(settled) + len(awaiting),
        "open_count": len(ranked),
        # 母體外逐檔列名、附理由（7.0g-2；#22 選項②「其餘退出閉環母體並印出退出數」）
        "outside": {
            "non_multiple": [[r.ticker, r.population_reason] for r in sorted(rows, key=lambda x: x.ticker)
                             if r.population == "non_multiple"],
            "edge_no_seat_checked": [[r.ticker, r.population_reason] for r in sorted(rows, key=lambda x: x.ticker)
                                     if r.population == "edge_no_seat" and not r.short_check_due],
            # failure log #51：短檢查結論①補供貨邊、入圖包還在 pq2——不排，出口在那個編號上
            "edge_no_seat_awaiting_admission": [[r.ticker, r.awaiting_admission]
                                                for r in sorted(rows, key=lambda x: x.ticker)
                                                if r.population == "edge_no_seat" and r.short_check_due
                                                and r.awaiting_admission is not None],
            # 2026-11-19：買不到（例外寫明、還沒過重查日）——不寫敘事；理由附重查日，過了自己回母體
            "not_buyable": [[r.ticker, r.population_reason] for r in sorted(rows, key=lambda x: x.ticker)
                            if r.population == "not_buyable"],
        },
        # 等主題組（failure log #26）：不排、也不算可推進數；逐檔列名附 pq2 編號（出口在那個編號上）
        "awaiting_cohort": [[r.ticker, r.awaiting_cohort] for r in sorted(rows, key=lambda x: x.ticker)
                            if r.awaiting_cohort is not None],
        "sectors_with_ready": sorted(ready_sectors),
        "sectors_seen": sorted(all_sectors),
        "next": None if nxt is None else {
            "ticker": nxt.ticker,
            "open_panels": list(nxt.open_panels),
            "absence_kinds": {p: nxt.absence_kinds.get(p) for p in nxt.open_panels},
            "why": explain_pick(nxt, ready_sectors),
        },
        "queue": [r.ticker for r in ranked[:10]],
        "rule": list(NEXT_PICK_RULE),
    }


#: 未到終局那一批「卡在哪」的彙總欄位。**刻意只用 `_sort_key` 已經在讀的那幾個**——
#: 新造一組分類就會是 L16 說的「我需要一個分類，系統有，但我手上的介面沒帶」的第二份。
OPEN_PROFILE_FIELDS: tuple[tuple[str, str], ...] = (
    ("no_bottleneck_edge", "沒有帶 substitutability 的結構邊"),
    # ⚠ 2026-10-07（7.0g-2）：「沒有同期 EPS 共識」「forward EPS 共識非正」兩項隨 EPS 排序退役
    ("no_base_observation", "沒有基期觀測（要先自己找一手年報／決算短信，實測成本約 3 倍）"),
    ("user_deferred", "使用者已 defer 相關 pq2（已往後排，仍列出）"),
    ("edge_no_seat_due", "邊緣但沒有供貨座位、短檢查到期（坐哪一層）"),
)


def open_profile(rows: Sequence[BacklogRow], *, skip: Iterable[str] = ()) -> dict[str, Any]:
    """未到終局的那批各自卡在哪——**計數器要自己出現，不能靠人記得去查**（L14）。

    事發（2026-09-11）：段5 一次卡在 60 檔時，執行者得自己去讀 Neo4j export 才算得出
    「59 檔的 Q1 結構分是 None」。那個數字每輪都該在眼前，因為它決定的不是「還有幾檔」，
    而是**剩下的檔寫得出有資訊的判斷嗎**——`has_structure_edge is False` 代表這檔沒有任何
    帶 substitutability 的結構邊，硬寫判斷只會得到「2 軸 unknown ＋ 2 軸只靠行情快照」。

    ⚠ 三個計數**可以重疊**（同一檔可能同時沒共識又不在排序內），所以不相加、不算百分比。
    ⚠ `None` 是「讀不到」不是「否」：只數明確為否的那些（Missing != Zero，L12）。
    """
    skip_set = {str(t).upper() for t in skip}
    open_rows = [r for r in rows if r.queued and r.ticker.upper() not in skip_set]
    return {
        "open_count": len(open_rows),
        "no_bottleneck_edge": sorted(r.ticker for r in open_rows if r.has_structure_edge is False),
        "no_base_observation": sorted(
            r.ticker for r in open_rows if r.has_base_observation is False),
        "user_deferred": sorted(r.ticker for r in open_rows if r.user_deferred),
        "edge_no_seat_due": sorted(r.ticker for r in open_rows if r.population == "edge_no_seat"),
    }


def render_open_profile(profile: Mapping[str, Any]) -> list[str]:
    """把 `open_profile` 印成人看得懂的幾行。空集合仍然印出來——0 也是資訊。"""
    total = int(profile.get("open_count") or 0)
    if not total:
        return ["未到終局 0 檔"]
    out = []
    for key, label in OPEN_PROFILE_FIELDS:
        hit = list(profile.get(key) or [])
        out.append(f"{label}：{len(hit)}／{total} 檔")
    return out


def render_outside(summary: Mapping[str, Any]) -> list[str]:
    """母體外逐檔列名（7.0g-2）。**0 也印**——「沒有人退出」與「沒算」不得同形（L13）。"""
    outside = summary.get("outside") or {}
    non = list(outside.get("non_multiple") or ())
    checked = list(outside.get("edge_no_seat_checked") or ())
    admission = list(outside.get("edge_no_seat_awaiting_admission") or ())
    not_buyable = list(outside.get("not_buyable") or ())
    cohort = list(summary.get("awaiting_cohort") or ())
    return [
        (f"母體外·非倍率 {len(non)} 檔（不寫敘事；它的文件進層說明當在位者或客戶證據；每次 materialize 重算，翻回邊緣就回母體）"
         + ("：" + "、".join(f"{t}（{why}）" for t, why in non) if non else "")),
        (f"母體外·邊緣沒座位、{SHORT_CHECK_DAYS} 天內已做過短檢查 {len(checked)} 檔"
         + ("：" + "、".join(f"{t}（{why}）" for t, why in checked) if checked else "")),
        # failure log #51：①補供貨邊的入圖包還在 pq2——go＋apply 之後有座位、自己進母體；drop 了短檢查又到期
        (f"母體外·邊緣沒座位、短檢查結論①補供貨邊、等入圖 {len(admission)} 檔"
         + ("：" + "、".join(f"{t}（[{n}]）" for t, n in admission) if admission else "")),
        # failure log #26：組落地前不寫第一份敘事；出口在那個 pq2 編號上
        (f"等主題組 {len(cohort)} 檔（還沒寫過敘事、主題組提案還在 pq2——組落地前不排，go＋complete 之後自動回佇列）"
         + ("：" + "、".join(f"{t}（[{n}]）" for t, n in cohort) if cohort else "")),
        # 2026-11-19：買不到不寫個股敘事（11-03）——它的文件只當層證據；例外過了重查日自己回母體
        (f"母體外·買不到 {len(not_buyable)} 檔（不寫敘事；文件只當層證據；名冊例外過了重查日就回母體）"
         + ("：" + "、".join(f"{t}（{why}）" for t, why in not_buyable) if not_buyable else "")),
    ]


def render_on_threshold(inputs: Mapping[str, Any] | None) -> list[str]:
    """「在門檻上」那一行（ROADMAP「邊緣門檻的遲滯與在門檻上計數器」，2026-11-01）：候選板那一格照抄——檔數、帶寬、名單；
    **0 也印**；板上沒有這一格或讀不到印「未算」＋理由（INV-3）。只計數、不排序、不改門檻。"""
    from .candidates import on_threshold_line

    data = dict(inputs or {})
    entries = data.get("entries")
    if entries is None:
        return [f"在門檻上：未算（{data.get('absence') or '候選板沒有這一格'}）"]
    band = data.get("band") or "上限 ±1 家或 ±10%"
    names = "、".join(on_threshold_line(e) for e in entries if isinstance(e, Mapping))
    return [f"在門檻上 {len(entries)} 檔（{band}；只計數、不排序、不改門檻——翻出去的檔連續兩次才列撤回建議）"
            + (f"：{names}" if names else "")]


def render_awaiting_report(summary: Mapping[str, Any], *, today: date | None = None) -> list[str]:
    """等財報那幾檔：逐檔印目標期末與**已經過了幾天**。

    ⚠ 刻意不設「逾期幾天算異常」的門檻——那會是一個憑空的數字（L14）。印出天數讓讀的人
    自己判斷：正常的申報空窗是三到七週，而 6594.T 這種申報延期案會一路長出去，
    那個差別在天數上一眼就看得出來，不需要一個會誤報的閾值。
    """
    detail = dict(summary.get("awaiting_report_detail") or {})
    if not detail:
        return []
    ref = today or date.today()
    out = []
    for ticker in sorted(detail):
        ended = detail[ticker]
        try:
            days = (ref - date.fromisoformat(str(ended)[:10])).days
            out.append(f"{ticker}（目標期間 {ended} 結束，已過 {days} 天）")
        except (TypeError, ValueError):
            out.append(f"{ticker}（目標期間 {ended} 結束）")
    return out


def render_summary(summary: Mapping[str, Any], *, notes: Sequence[str] = ()) -> str:
    nxt = summary.get("next")
    # ⚠ 三種終局分開印：把「等財報」混進 ready 會讓「到終局 N」被讀成「N 檔可以看」。
    awaiting = list(summary.get("awaiting_report") or [])
    parts = f"ready {len(summary['ready'])}／settled {len(summary['settled'])}"
    if awaiting:
        parts += f"／等財報 {len(awaiting)}"
    outside = summary.get("outside") or {}
    n_non, n_checked = len(outside.get("non_multiple") or ()), len(outside.get("edge_no_seat_checked") or ())
    n_adm = len(outside.get("edge_no_seat_awaiting_admission") or ())
    n_buy = len(outside.get("not_buyable") or ())
    line = (
        f"段5 每檔閉環：到終局 {summary['terminal_count']}（{parts}）"
        f"／未到終局 {summary['open_count']}"
        f"／母體外 {n_non + n_checked + n_adm + n_buy}（非倍率 {n_non}、邊緣沒座位已查 {n_checked}、等入圖 {n_adm}、"
        f"買不到 {n_buy}）"
        f"｜有 ready 檔的產業 {len(summary['sectors_with_ready'])}／{len(summary['sectors_seen'])}"
    )
    if nxt:
        line += (f"｜下一檔：{nxt['ticker']}（{nxt['why']}；缺：{'、'.join(nxt['open_panels']) or '—'}）")
    else:
        line += "｜下一檔：—（全部到終局）"
    if notes:
        line += "｜未讀到：" + "；".join(notes)
    return line


# ---------------------------------------------------------------------------
# 以下兩個 helper 接受已開好的 conn／registry 物件，不 import 任何 I/O 模組——
# 真正讀檔／連線的 `collect_backlog()` 住 `alpha/providers/closure.py`（alpha 核心層保持純淨）。
# ---------------------------------------------------------------------------

def deferred_tickers(pool: Mapping[str, Any], resolve: Any) -> frozenset[str]:
    """pq2 裡**未結案且使用者明示 defer** 的項目對應到哪些 ticker。

    只讀結構化欄位（`ticker`／`company_id`），**不 parse 標題**——標題裡的 `co:xxx：`
    前綴是散文，去 parse 它就是 L16 禁的那件事（同一個理由讓 `closure_gate` 的
    `--skip` 是呼叫端顯式宣告而不是 gate 自己猜）。舊項目在下一次 `todo sync`
    upsert 時補上欄位；在那之前它們就是讀不到，**寧可少排也不要猜錯**。

    `resolve` 是 company_id → ticker 的解析函式（registry），失敗回 None。
    """
    out: set[str] = set()
    for item in pool.get("items") or ():
        if item.get("resolved_at") or item.get("resolution"):
            continue
        if not item.get("deferred_at"):
            continue
        ticker = str(item.get("ticker") or "").strip()
        if not ticker and item.get("company_id"):
            ticker = str(resolve(str(item["company_id"])) or "").strip()
        if ticker:
            out.add(ticker.upper())
    return frozenset(out)


def _base_observation_tickers(conn: Any) -> frozenset[str]:
    """有 `fiscal_year_results` 基期觀測的 ticker 集合（Engine C 人工 ledger）。

    這是 `NEXT_PICK_RULE` 倒數第二格（ticker 之前）的成本代理：沒有基期觀測的檔，
    session 要自己去找一手年報／決算短信／業績發表，2026-09-10 實測工具呼叫數差約 3 倍。
    ⚠ 它只回答「基期在不在手上」，不回答基期對不對——後者是研究判斷，不進排序鍵。
    """
    rows = conn.execute(
        "SELECT DISTINCT ticker FROM manual_fields WHERE field_name = 'fiscal_year_results'"
    ).fetchall()
    return frozenset(str(r[0]).upper() for r in rows if r and r[0])


# ⚠ 2026-10-07（Phase 7 Step 7.0g-2）：`_consensus_flags`（有 EPS 共識／forward EPS 為正）隨兩條 EPS 排序退役——理由引用的 `alpha/fundamental/bridge.py` 在 Phase 0 已刪。


def _target_period_ends(tickers: Iterable[str], conn: Any) -> dict[str, str | None]:
    """ticker → 建模目標期間（共識 `0y`）的期末日 ISO；讀不到回 `None`。

    ⚠ 為什麼用共識的 `0y` 而不是「基期觀測 +1 年」：兩者在資料上是同一個期間
    （`alpha/fundamental/model.py` 的 `target = actuals.period.shifted(1)`），而 `0y`
    就在 `_consensus_flags` 已經在讀的那張表裡。**新造一份期間推導就會是 L16 說的
    「我需要一個分類，系統有，但我手上的介面沒帶」的第二份**。

    ⚠ 讀不到一律回 `None`（不是「未結束」）：`None` 會讓 `awaiting_report_since` 留空、
    該檔照舊算成未到終局——寧可多排一檔，也不要把「讀不到」靜默算成終局（INV-3）。
    """
    #: `eps` 優先，`revenue` 只在**完全沒有 eps 列**時補位。
    #: ⚠ 為什麼需要補位（2026-09-13）：零賣方 EPS 覆蓋的標的只有 revenue 列，
    #: 於是它們**結構上永遠進不了 `awaiting_report`**——即使會計年度早就結束。
    #: 實測 ENA.V（Enablence，會計年度 2026-06-30 結束、已過 75 天、零分析師覆蓋）
    #: 被當成「還可以推進」排在工單上，而世界上沒有任何人能推進它：年報還沒公布。
    #: ⚠ 補位是安全的，而且是量出來的不是猜的：全庫 71 檔同時有 eps 與 revenue 的 `0y` 列，
    #: **兩者的 `fiscal_period_end` 不一致的有 0 檔**——它們本來就是同一個會計年度的兩個指標。
    #: ⚠ **eps 永遠贏**：補位只在 eps 缺席時發生，所以既有 71 檔的行為逐位不變（L15-4）。
    rows = conn.execute(
        "SELECT ticker, snapshot_date, metric, fiscal_period_end "
        "FROM consensus_estimates WHERE metric IN ('eps', 'revenue') AND relative_label = '0y'"
    ).fetchall()
    latest: dict[tuple[str, str], tuple[str, str | None]] = {}
    for ticker, snap, metric, period_end in rows:
        key = (str(ticker).upper(), str(metric))
        snap = str(snap)
        if key not in latest or snap > latest[key][0]:
            latest[key] = (snap, str(period_end)[:10] if period_end else None)

    def _pick(ticker: str) -> str | None:
        t = ticker.upper()
        for metric in ("eps", "revenue"):
            hit = latest.get((t, metric))
            if hit is not None and hit[1]:
                return hit[1]
        return None

    return {t: _pick(t) for t in tickers}


def _sector_and_structure_edge(table_payload: Mapping[str, Any], registry: Any,
                               anchor_to_sector: Mapping[str, str]) -> dict[str, tuple[str | None, bool]]:
    """ticker → (產業組, 有沒有帶 substitutability 的結構邊)。讀 `structure_table` state artifact。

    ⚠ 2026-09-23（Step 0b.3）之前這裡讀 ranking artifact 的 `sectors[*].actionable_ranks` 拿名次與產業；
    排序退役後產業由列上的 `demand_anchor` 經 `config/sector_anchors.json` 對照，名次沒有了。
    同一檔多列：產業取第一個對得到的錨；結構邊只要任一列 `substitutability` 有值就是 True。
    """
    out: dict[str, tuple[str | None, bool]] = {}
    for row in table_payload.get("rows") or []:
        company_id = str(row.get("company_id") or "")
        ticker = None
        try:
            ticker = registry.research_ticker(company_id)
        except Exception:  # noqa: BLE001
            ticker = None
        if not ticker:
            continue
        ticker = str(ticker).upper()
        anchor = row.get("demand_anchor")
        sector = anchor_to_sector.get(str(anchor)) if anchor else None
        has_edge = row.get("substitutability") is not None
        prev = out.get(ticker)
        out[ticker] = ((prev[0] if prev and prev[0] else sector), bool((prev[1] if prev else False) or has_edge))
    return out


# ---------------------------------------------------------------------------
# 閉包 gate（P7-c，2026-09-10）——**「這一段做完了沒」必須是機器回答的**
# ---------------------------------------------------------------------------
#
# 事發（2026-09-09，git log 可查）：skill Step 5 把段 5 的閉包條件寫成「到終局檔數在本輪
# 至少 +1」。那一句同時承載兩種語意（L12）：**進度下限**（不准開三檔各補一格）與
# **停止條件**（滿足就算做完）。執行者讀成後者——`23:18→23:28` 做完 LITE 一檔，`23:33`
# 就轉去段 4 收工，段 5 還剩 67 檔。skill 自己的開場白是「停止條件若能在任意時刻被滿足，
# 它就不是停止條件」，這次是**被滿足得太早**。
#
# 修法是先把兩種語意分開，再讓程式回答其中一種：
#   - 停止條件 → 本函式（`open_count == 0`）
#   - 進度下限 → 留在 skill，一輪 0 檔到終局要報告原因，不得靜默宣告 noop
#
# ⚠ **深度優先是「同時開幾檔」的上限（1），不是「一輪做幾檔」的上限（無上限）。**
# 兩者被混為一談正是「我是不是要說七十幾次繼續」的來源。

#: gate 的三種結果。`unknown` 存在的唯一理由是 fail closed——**讀不到 artifact 不得算閉包**
#: （INV-3：「查不到了」不是合法 lifecycle）。
GATE_STATES: tuple[str, ...] = ("closed", "open", "unknown")


@dataclass(frozen=True, slots=True)
class GateResult:
    """段 5 閉包判定。`state` 直接對應 CLI 的 exit code：closed=0／open=1／unknown=2。"""

    state: str
    open_count: int
    #: 這一輪還可以自己往前推的（未到終局，且不在 skip 裡）
    actionable: tuple[str, ...]
    #: 呼叫端顯式宣告「本輪推不動」的（卡 pq2／卡世界）。**gate 不自己猜**——
    #: pq2 歸屬今天只存在於 `todo_pool.json` 的散文標題裡，去 parse 它就是 L16 禁的那件事。
    skipped: tuple[str, ...]
    next_ticker: str | None
    reason: str


def closure_gate(rows: Sequence[BacklogRow], *, skip: Iterable[str] = ()) -> GateResult:
    """段 5 閉包成立嗎？**不看「本輪做了幾檔」**——只看還剩幾檔可做。"""
    if not rows:
        return GateResult("unknown", 0, (), (), None,
                          "讀不到任何 analyst view artifact——fail closed，不得當成閉包")
    skip_set = {str(t).upper() for t in skip}
    ranked = rank_backlog(rows)
    actionable = tuple(r.ticker for r in ranked if r.ticker.upper() not in skip_set)
    skipped = tuple(r.ticker for r in ranked if r.ticker.upper() in skip_set)
    if actionable:
        return GateResult("open", len(ranked), actionable, skipped, actionable[0],
                          f"還有 {len(actionable)} 檔可自主推進——不得宣告 noop、不得拉長 loop 間隔")
    if skipped:
        return GateResult("closed", len(ranked), (), skipped, None,
                          f"剩下的 {len(skipped)} 檔都已顯式標為卡 pq2／卡世界")
    return GateResult("closed", 0, (), (), None, "每一檔都到終局")

# ---------------------------------------------------------------------------
# 品質計數器（P7-b，2026-09-10）——**衝檔數最容易犧牲的東西，要自己出現**
# ---------------------------------------------------------------------------
#
# ⚠ 2026-09-23（Phase 0 Step 0b.1b，C／H 組）：估值那一半（`QualityScore`／`_find_attribution`／
# `score_quality`——隱含報酬正負分布、倍數校準 vs 折溢價主張、校準價漂移）整組退役；它們讀的
# `overview.implied_return` 與兩桿拆解已隨估值鏈消失。**它們要防的事沒有退役**（模板化判斷在 readiness
# 上看起來跟真的一模一樣），接手的是 Phase 5 的量測。留下的計數器全部讀 Engine C 觀測（A2）：
# 股數對不上、基期 EPS 對不上帳、重複觀測、共識矛盾。

#: 快照流通股數 vs 財報稀釋加權平均的容忍帶。**兩者本來就不同**（加權平均 vs 期末、
#: 稀釋 vs 流通），差距應該在個位數百分比；差到 2 倍以上就不是口徑差異，是至少一邊錯了。
#: 界線刻意開到 [0.5, 2.0] 而不是 [0.67, 1.5]：全庫 40 檔可比的只有 AXTI 落在 0.67
#: （現金增資使稀釋加權平均低於期末流通股數，**合理**）。
#: **會誤報的防呆本身就是過度工程（L16-4）**，所以界線放到誤報為 0 的地方；
#: 3105.TWO 的 5.25 倍離界線仍有兩倍餘裕，鑑別力沒有損失。
SHARE_COUNT_TOLERANCE: tuple[float, float] = (0.5, 2.0)


def share_count_mismatches(
    pairs: Mapping[str, tuple[float | None, float | None]]
) -> tuple[tuple[str, float, float, float], ...]:
    """`{ticker: (快照流通股數, 財報稀釋股數)}` → 超出容忍帶的那幾檔（含比值）。

    ⚠ 這是 2026-09-12 記下的那一列：`packet.deterministic.market.market_cap` ＝
    `price × shares_outstanding`，而快照股數錯了**沒有任何東西會報錯**——
    倍數（價 ÷ 每股盈餘）不受影響，所以錯誤只在「拿市值做比較」時才現形，
    而那正是沒人會當場察覺的地方（L17：不會壞、不會報錯、測試不會紅）。
    對照物一直都在：有 `fiscal_year_results` 觀測就有一個獨立來源的股數。

    ⚠ **偵測要有常駐消費端才算做完**（L17-3③）。它掛在 `closure-gate` 的品質計數器上，
    因為 skill 已規定每輪必跑那一支——掛上去它才會**自己出現**。
    """
    low, high = SHARE_COUNT_TOLERANCE
    out: list[tuple[str, float, float, float]] = []
    for ticker in sorted(pairs):
        snapshot_shares, filed_shares = pairs[ticker]
        if not snapshot_shares or not filed_shares:
            continue
        ratio = float(filed_shares) / float(snapshot_shares)
        if low <= ratio <= high:
            continue
        out.append((ticker, float(snapshot_shares), float(filed_shares), ratio))
    return tuple(out)


def render_share_count_mismatches(rows: Sequence[tuple[str, float, float, float]]) -> list[str]:
    """常駐一行。**沒有命中就誠實說 0**，不靜默消失（否則「沒有問題」與「沒有跑」同形）。"""
    low, high = SHARE_COUNT_TOLERANCE
    if not rows:
        return [f"快照股數與財報對不上：0 檔（容忍帶 [{low}, {high}]；"
                "有基期觀測的標的才比得了）"]
    return [f"⚠⚠ 快照股數與財報對不上：{len(rows)} 檔——"
            + "、".join(f"{t} 比值 {r:.2f}（快照 {s:,.0f} vs 財報 {f:,.0f}）"
                        for t, s, f, r in rows)
            + f"。容忍帶 [{low}, {high}]；超出就不是口徑差異，是**至少一邊錯了**。"
            "EPS 分母一律用財報的加權平均；而 **packet 的 market_cap 在這幾檔會拒絕輸出數字**"
            "（絕對不是靜默給錯的值）。"]


def share_count_uncompared(
    pairs: Mapping[str, tuple[float | None, float | None]],
    reasons: Mapping[str, str] | None = None,
) -> tuple[tuple[str, str], ...]:
    """比不了的逐檔＋理由（2026-10-07，Phase 7 Step 7.0g-1）。

    ⚠ 2026-10-05 failure log #20：6680.HK 的快照股數只算 H 股（市值低估約 5.7 倍），而這個檢查當時
    「沒有財報股數就跳過」——比不了與「比過、沒問題」同形（INV-3）。所以比不了的要逐檔列出。
    港股另標一句：名冊沒有記 A 股那一邊，A＋H 判不出來——照實印，不猜。
    """
    out: list[tuple[str, str]] = []
    for ticker in sorted(pairs):
        snapshot_shares, filed_shares = pairs[ticker]
        if snapshot_shares and filed_shares:
            continue
        reason = (reasons or {}).get(ticker) or (
            "快照沒有股數" if not snapshot_shares else "沒有財報股數（無生效基期觀測）")
        if ticker.upper().endswith(".HK"):
            reason += "；港股：快照可能只含 H 股（名冊沒有 A 股那一邊，判不出 A＋H）"
        out.append((ticker, reason))
    return tuple(out)


def render_share_count_coverage(compared: int, uncompared: Sequence[tuple[str, str]]) -> list[str]:
    """常駐一行：比了幾檔、比不了幾檔（依理由分組、逐檔列）。母體＝全部個股頁，不跟閉環母體走（7.0g-1）。"""
    if not uncompared:
        return [f"股數比對覆蓋：全部個股頁 {compared} 檔都比得了"]
    groups: dict[str, list[str]] = {}
    for ticker, why in uncompared:
        groups.setdefault(why, []).append(ticker)
    return [f"股數比對覆蓋：比了 {compared} 檔；比不了 {len(uncompared)} 檔——"
            + "；".join(f"{why} {len(ts)} 檔：{'、'.join(ts)}" for why, ts in groups.items())]


#: 營收量級檢查的容忍帶（2026-10-07，Phase 7 Step 7.0g-1；failure log #23）。
#: 比的是**同一家公司的兩個獨立量級**：個股頁印的近四季營收（快照的值＋builder 貼上的幣別標籤）對基期觀測的
#: 年營收，各自換成美元。帶子刻意寬：近四季對上一個會計年度，營收成長合法地可以到幾倍；而幣別或單位貼錯
#: 至少差 7 倍（CNY、HKD 對 USD），多半 30 倍以上（TWD、JPY、KRW、GBp）。UMC 修法前印「2,507 億 USD」
#: 對 20-F 基期 75.7 億 USD＝33 倍。⚠ 帶子內的標錯抓不到（EUR、GBP 對 USD 這類 1.1–1.4 倍）——說明行照實寫。
REVENUE_MAGNITUDE_BAND: tuple[float, float] = (0.2, 5.0)


def revenue_magnitude_mismatches(
    pairs: Mapping[str, Mapping[str, Any]]
) -> tuple[tuple[str, float, str, float, str, float], ...]:
    """`{ticker: {printed_value, printed_currency, printed_usd, base_value, base_currency, base_usd}}`
    → 超出帶子的那幾檔：`(ticker, 印出的值, 標籤幣別, 基期年營收, 基期幣別, 比值)`。

    兩邊的美元值由 materialize 用同一個 FX 快取算好（一輪只打一次外部）；本函式只比、不換匯、不看時鐘。
    """
    low, high = REVENUE_MAGNITUDE_BAND
    out: list[tuple[str, float, str, float, str, float]] = []
    for ticker in sorted(pairs):
        p = pairs[ticker]
        printed_usd, base_usd = p.get("printed_usd"), p.get("base_usd")
        if not (isinstance(printed_usd, (int, float)) and printed_usd > 0
                and isinstance(base_usd, (int, float)) and base_usd > 0):
            continue
        ratio = float(printed_usd) / float(base_usd)
        if low <= ratio <= high:
            continue
        out.append((ticker, float(p["printed_value"]), str(p["printed_currency"]),
                    float(p["base_value"]), str(p["base_currency"]), ratio))
    return tuple(out)


def revenue_magnitude_uncompared(pairs: Mapping[str, Mapping[str, Any]]) -> tuple[tuple[str, str], ...]:
    """比不了的逐檔＋理由（讀不到快照、沒有生效基期、缺匯率、標籤答不出幣別……）——跳過不得安靜（INV-3）。"""
    out: list[tuple[str, str]] = []
    for ticker in sorted(pairs):
        p = pairs[ticker]
        printed_usd, base_usd = p.get("printed_usd"), p.get("base_usd")
        if (isinstance(printed_usd, (int, float)) and printed_usd > 0
                and isinstance(base_usd, (int, float)) and base_usd > 0):
            continue
        out.append((ticker, str(p.get("missing") or "缺值（理由沒有宣告）")))
    return tuple(out)


def render_revenue_magnitude(
    pairs: Mapping[str, Mapping[str, Any]] | None, *, absence: str | None = None,
) -> list[str]:
    """常駐兩行：命中（沒有命中也印 0）＋覆蓋。`pairs is None` → 只印缺席理由（materialize 還沒算、artifact 讀不到）。"""
    low, high = REVENUE_MAGNITUDE_BAND
    if pairs is None:
        return [f"營收量級（個股頁印的近四季營收 vs 基期年營收）：沒有跑——{absence or '理由未宣告'}"]
    rows = revenue_magnitude_mismatches(pairs)
    uncompared = revenue_magnitude_uncompared(pairs)
    compared = len(pairs) - len(uncompared)
    if rows:
        head = (f"⚠⚠ 營收量級對不上：{len(rows)} 檔——"
                + "、".join(f"{t} 比值 {r:.1f}（個股頁 {pv:,.0f} {pc} vs 基期 {bv:,.0f} {bc}）"
                            for t, pv, pc, bv, bc, r in rows)
                + f"。帶子 [{low}, {high}]：成長到不了這麼遠，多半是幣別或單位貼錯（failure log #23）。")
    else:
        head = (f"營收量級對不上：0 檔（帶子 [{low}, {high}]；EUR、GBP 對 USD 這類 1.1–1.4 倍的標錯在帶子內，抓不到）")
    if uncompared:
        groups: dict[str, list[str]] = {}
        for ticker, why in uncompared:
            groups.setdefault(why, []).append(ticker)
        cover = (f"營收量級覆蓋：比了 {compared} 檔；比不了 {len(uncompared)} 檔——"
                 + "；".join(f"{why} {len(ts)} 檔：{'、'.join(ts)}" for why, ts in groups.items()))
    else:
        cover = f"營收量級覆蓋：全部個股頁 {compared} 檔都比得了"
    return [head, cover]


#: 基期觀測自我對帳的門檻。**兩個條件都要成立**才算命中：
#: 絕對差 > 0.01（財報印出的每股盈餘通常只到小數第二位，半步就是 0.005）
#: **且** 相對差 > 1%。只用相對差會在 EPS 很小時全部誤報（實測 NBIS 0.04 的半步是 ±12.5%）；
#: 只用絕對差會在 EPS 很大時放過真的問題。實測 64 檔 live 基期觀測：
#: 只用相對差 1% → 9 檔命中，其中 8 檔純粹是四捨五入；兩個條件並用 → **1 檔**（CRWV）。
#: **會誤報的防呆本身就是過度工程（L16-4）。**
BASE_EPS_RECONCILE_ABS = 0.01
BASE_EPS_RECONCILE_REL = 0.01


def base_eps_reconciliation_gaps(
    payloads: Mapping[str, Mapping[str, Any]]
) -> tuple[tuple[str, str, float, float, float], ...]:
    """基期觀測自己的 `diluted_eps` 與 `net_income_attributable ÷ diluted_shares` 對不對得上。

    ⚠ **這一個檢查同時抓到四種東西**，而它們先前各自被發現、各自手動處理：
    ①特別股股息（ORCL）②稀釋 EPS 分子調整（4979.TWO，IAS 33）
    ③**停業單位**（NBIS：20-F 表頭 0.33 含 +72.7 百万停業單位，繼續營業是 0.04——**差 8.3 倍**）
    ④其他參與分配證券（CRWV：−2.75 vs −2.6766，成因未查）。

    前三種在橋上各有（或刻意沒有）自己的 driver；但**寫基期的人有沒有注意到**這件事
    先前完全靠人。NBIS 那一筆若照抄表頭 0.33，整條橋會差一個量級而不會有任何東西報錯。

    回傳 `(ticker, basis, 財報印的 EPS, 由淨利÷股數導出的 EPS, 相對差)`。
    """
    out: list[tuple[str, str, float, float, float]] = []
    for ticker in sorted(payloads):
        payload = payloads[ticker]
        for basis in ("gaap", "non_gaap"):
            block = payload.get(basis)
            if not isinstance(block, Mapping):
                continue
            reported = block.get("diluted_eps")
            net = block.get("net_income_attributable")
            shares = block.get("diluted_shares")
            if not (isinstance(reported, (int, float)) and reported
                    and isinstance(net, (int, float)) and isinstance(shares, (int, float)) and shares):
                continue
            implied = float(net) / float(shares)
            if abs(implied - float(reported)) <= BASE_EPS_RECONCILE_ABS:
                continue
            rel = implied / float(reported) - 1.0
            if abs(rel) <= BASE_EPS_RECONCILE_REL:
                continue
            out.append((ticker, basis, float(reported), implied, rel))
    return tuple(out)


def render_base_eps_reconciliation(rows: Sequence[tuple[str, str, float, float, float]]) -> list[str]:
    """常駐一行。沒命中也印，否則「沒有問題」與「沒有跑」同形（L13-2）。"""
    if not rows:
        return [f"基期觀測的 EPS 自我對帳：0 檔對不上"
                f"（門檻：絕對差 > {BASE_EPS_RECONCILE_ABS} **且** 相對差 > {BASE_EPS_RECONCILE_REL:.0%}）"]
    return [f"⚠ 基期觀測的 EPS 對不上自己的淨利÷股數：{len(rows)} 檔——"
            + "、".join(f"{tk}/{b} 財報印 {rep:.4f} vs 導出 {imp:.4f}（{rel:+.2%}）"
                        for tk, b, rep, imp, rel in rows)
            + "。四種常見成因：**特別股股息／稀釋 EPS 分子調整（IAS 33）／停業單位／"
            "其他參與分配證券**。前兩種橋上有 driver（`preferred_dividends`、"
            "`diluted_eps_numerator_adjustment`）；**停業單位沒有 driver**，"
            "基期要整筆改採繼續營業口徑（照抄表頭 EPS 會差一個量級）。"]


def duplicate_live_observations(
    groups: Mapping[tuple[str, str, str], Sequence[str]]
) -> tuple[tuple[str, str, str, tuple[str, ...]], ...]:
    """同一個 `(ticker, field_name, as_of)` 有多於一筆「生效」、**而且不是登記過的刻意並存**的那幾組。

    典型長法是「`xbrl_backfill` 先寫一筆最小組合，之後有人寫完整版但沒有指向它」——`supersedes_id` 是單值欄位
    （而且帶 FK），一筆新紀錄只能關掉一條鏈。2026-09-13 起寫入端會擋下新的
    （`engine_c/manual_observations.py::_reject_unlinked_duplicate`）；**2026-10-14 起合併得了**（ROADMAP「人工觀測的
    取代鏈收多值」，使用者選 A）：取代關係表一筆可以關掉多筆、也記刻意並存——機械欄位用
    `python -m engine_c.observation_relations add`，判斷欄位同一個命令只建提案、走 pq2。
    這個計數器照樣常駐：它歸零之後，下一組重複一長出來就會自己出現（L14）。
    """
    out: list[tuple[str, str, str, tuple[str, ...]]] = []
    for key in sorted(groups):
        ids = tuple(str(i) for i in groups[key])
        if len(ids) > 1:
            out.append((key[0], key[1], key[2], ids))
    return tuple(out)


def render_duplicate_live_observations(
    rows: Sequence[tuple[str, str, str, tuple[str, ...]]], *, parallel: int = 0
) -> list[str]:
    """常駐一行。沒命中也印（否則「沒有問題」與「沒有跑」同形）；登記過的刻意並存另外寫幾組、不算重複。"""
    tail = f"（另有 {parallel} 組是登記過的刻意並存，不算）" if parallel else ""
    if not rows:
        return [f"同一期間有多筆生效觀測：0 組{tail}"]
    fields = sorted({r[1] for r in rows})
    return [f"⚠ 同一期間有多筆生效觀測：{len(rows)} 組（{len(fields)} 個欄位：{'、'.join(fields)}）{tail}——"
            + "、".join(f"{tk}/{fn}@{ao}({len(ids)})" for tk, fn, ao, ids in rows)
            + "。合併：機械欄位 `python -m engine_c.observation_relations add <新> --supersedes <舊…>`；"
            "判斷欄位同一個命令只建提案、`python -m engine_b.todo sync` 鑄號、使用者 go 後 `todo complete-observation`。"
            "讀取端照寫衝突、不挑一個。"]


#: 兩條共識矛盾規則各自的容忍帶。
#: A（共識自己的兩列）：2%——`0y.estimate_avg` 與 `+1y.year_ago_actual` 講的是**同一個會計年度**，
#: 理論上應該逐位相等，2% 只是容忍 provider 的四捨五入。
#: B（共識 vs 我們的基期觀測）：3%——營收沒有合法的口徑差異，所以容忍帶只留給單位換算的殘差。
CONSENSUS_SELF_TOLERANCE = 0.02
CONSENSUS_BASE_TOLERANCE = 0.03


def consensus_self_contradictions(
    series: Mapping[str, Sequence[Mapping[str, Any]]]
) -> tuple[tuple[str, str, float, float, float], ...]:
    """規則 A：`0y.estimate_avg` 與 `+1y.year_ago_actual` 對不上 ＝ 兩列不是同一串數字。

    ⚠ 實測 CDNS（2026-09-12）：0y EPS **4.80568**（13 位分析師，GAAP）
    vs +1y 的 `year_ago_actual` **8.14245**（25 位，non-GAAP），差 **69.4%**。
    兩列相除會得到「一年成長 +98.6%」——**完全是口徑切換的假象，而沒有任何欄位會報錯**。

    回傳 `(ticker, metric, 0y 估計, +1y 的 year_ago_actual, 相對差)`。
    """
    out: list[tuple[str, str, float, float, float]] = []
    for ticker in sorted(series):
        rows = series[ticker]
        by = {(str(r.get("metric")), str(r.get("relative_label"))): r for r in rows}
        for metric in sorted({str(r.get("metric")) for r in rows}):
            cur, nxt = by.get((metric, "0y")), by.get((metric, "+1y"))
            if not cur or not nxt:
                continue
            estimate, prior = cur.get("estimate_avg"), nxt.get("year_ago_actual")
            if not isinstance(estimate, (int, float)) or not estimate:
                continue
            if not isinstance(prior, (int, float)):
                continue
            drift = float(prior) / float(estimate) - 1.0
            if abs(drift) > CONSENSUS_SELF_TOLERANCE:
                out.append((ticker, metric, float(estimate), float(prior), drift))
    return tuple(out)


def consensus_base_contradictions(
    series: Mapping[str, Sequence[Mapping[str, Any]]],
    bases: Mapping[str, Mapping[str, Any]],
) -> tuple[tuple[str, float, float, float], ...]:
    """規則 B：共識的 `year_ago_actual` 與**我們自己的基期觀測**對不上（只看營收）。

    ⚠ **判定權威不在這裡**，是 `alpha/fundamental/compare.py` 的 `unreconciled_base`
    （2026-09-07 Coverage Pilot 補）。這一層只負責讓它**每輪自己出現**（L17-3③）。

    ⚠⚠ **只看營收，刻意不看 EPS。** 實測 40 檔有基期觀測的標的，EPS 側有 **20 檔**對不上，
    而絕大多數是已知且合法的 GAAP vs non-GAAP（或股票股利使 provider 依 IAS 33 追溯調整基期）。
    **恆亮的警報等於零鑑別力（L14-4）**，所以 EPS 側不進計數器。
    營收沒有合法的口徑差異——對不上就是**合併範圍或年度對錯了**。

    ⚠ **幣別 guard 是必要的，不是保險**：TSM 的共識是 TWD、基期觀測記的是 USD，
    比值 31.37 只是匯率。沒有 guard 它會多報一檔，而那一檔不是資料錯誤。

    回傳 `(ticker, 共識的 year_ago_actual, 我們的基期營收, 比值)`。
    """
    out: list[tuple[str, float, float, float]] = []
    for ticker in sorted(series):
        base = bases.get(ticker)
        if not isinstance(base, Mapping):
            continue
        filed = base.get("revenue")
        if not isinstance(filed, (int, float)) or not filed:
            continue
        for row in series[ticker]:
            if str(row.get("relative_label")) != "0y" or str(row.get("metric")) != "revenue":
                continue
            actual = row.get("year_ago_actual")
            if not isinstance(actual, (int, float)) or not actual:
                continue
            cons_ccy, base_ccy = row.get("currency"), base.get("currency")
            if cons_ccy and base_ccy and str(cons_ccy).upper() != str(base_ccy).upper():
                continue                  # 幣別不同 → 差異是匯率不是口徑（TSM），不報
            ratio = float(actual) / float(filed)
            if abs(ratio - 1.0) <= CONSENSUS_BASE_TOLERANCE:
                continue
            out.append((ticker, float(actual), float(filed), ratio))
    return tuple(out)


def render_consensus_contradictions(
    rule_a: Sequence[tuple[str, str, float, float, float]],
    rule_b: Sequence[tuple[str, float, float, float]],
) -> list[str]:
    """常駐兩行（一條規則一行）。沒命中也印，否則「沒有問題」與「沒有跑」同形。"""
    lines: list[str] = []
    if rule_a:
        lines.append(
            f"⚠⚠ 共識序列自我矛盾（0y 估計 ≠ +1y 的 year_ago_actual）：{len(rule_a)} 組——"
            + "、".join(f"{tk}/{m} {est:,.4g} vs {prior:,.4g}（{d:+.1%}）"
                        for tk, m, est, prior, d in rule_a)
            + "。**這兩列不是同一串數字**（口徑或樣本不同），"
            "不得相除當成成長率；先拿 year_ago_actual 去對一手財報確認口徑。")
    else:
        lines.append(f"共識序列自我矛盾（0y 估計 ≠ +1y 的 year_ago_actual）：0 組"
                     f"（容忍帶 {CONSENSUS_SELF_TOLERANCE:.0%}）")
    if rule_b:
        lines.append(
            f"⚠⚠ 共識的基期對不上我們的基期觀測（只看營收）：{len(rule_b)} 檔——"
            + "、".join(f"{tk} 共識 {a:,.0f} vs 我們 {f:,.0f}（比值 {r:.4f}）"
                        for tk, a, f, r in rule_b)
            + "。**營收沒有合法的口徑差異**，所以這不是 GAAP／non-GAAP，"
            "而是**合併範圍或年度對錯了**（判定權威：`compare.py::unreconciled_base`）。"
            "⚠ 不要用 provider 的 growth 欄位——它是「估計 ÷ 這個錯的基期」。"
            "⚠ EPS 側刻意不進本計數器：實測 20 檔對不上，絕大多數是合法的 GAAP vs non-GAAP，"
            "做成警報就是恆亮的零鑑別力（L14-4）。")
    else:
        lines.append(f"共識的基期對不上我們的基期觀測（只看營收）：0 檔"
                     f"（容忍帶 {CONSENSUS_BASE_TOLERANCE:.0%}；幣別不同一律跳過）")
    return lines


__all__ = [
    "GATE_STATES", "NEXT_PICK_RULE", "READY_STATES",
    "deferred_tickers",
    "BacklogRow", "GateResult", "closure_gate", "explain_pick",
    "rank_backlog", "render_summary", "row_from_artifact",
    "sectors_with_ready", "summarize",
]
