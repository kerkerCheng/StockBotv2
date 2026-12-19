"""敘事（短評 v2）的等待——**watch 歸屬的唯一 SSOT**、寫入即登記、換版與撤回收舊、重寫時逐條處置（Phase 3 Step 3.4）。

## 歸屬：以來源判，不以 `entities`

一家公司的 watch＝
- 本公司 thesis（lifecycle 裡 ticker 相同、非 retired）的 `thesis:<memo>#n`；
- 現行敘事 `rides[]` 各讀圖的 `reading:<id>#n`；
- 現行敘事 `disproof[].link_source_ref` 指向的來源（包括沒騎的讀圖，例：COHR 連結 InP 讀圖的反證）；
- 本公司任何一版敘事的 `brief:<brief_id>#n`；
- `wake_brief == 本公司`。

`entities` 記的是**條件牽涉誰**（AXT 的第 3 條反證 entities 是 JX／住友），拿它判歸屬會把別人的條件算成自己的。
**`candidate_state.watch_id` 本身不構成歸屬**——否則「watch 必須歸屬本檔」的驗證是循環定義（plan §5 第 8 點）。

候選狀態推導（3.6）、個股頁 downside（3.7）、成交收據（3.8）與敘事寫入端（`alpha/providers/briefs.py`）都呼叫這裡。

## 換版與撤回不吞掉「該重寫」的 watch

醒來（fired）、被判觸及、到期未判的敘事來源 watch 是**下一次重寫要處置的工作**（佇列段 `narrative_rewrite`）。
換版與撤回只收 active 的；其餘留著，下一次寫入必須在 `acknowledged_touched[]` 逐條處置（不列就拒收）。

## 換版沿用同一條條件的 watch（2026-11-27 使用者「沿用編號直接做完吧」；Phase 8 結案報告 §5 #4）

新版的反證或加碼條件，在舊版有一筆**還在等（active）、條件文字逐字相同、同一種**（反證配反證、加碼條件配加碼條件）的 watch，
就把它改掛到新版的來源鍵（`source_ref`／`disproof_ref` 一起改，`relinks` 留歷史——與 thesis 那一邊 `engine_b.disproof._relink`
同一個欄位），不收舊開新：id 不變，醒來與判讀的歷史跟著走，故事頁的等待與賭注句不必重對號。頻率、48 小時動作、到期日、
牽涉誰照新版的值（先照新登記同一套規則驗，`ew._validate_semantic`），改了的舊值記在那一筆 `relinks` 的 `previous`。
撤回不沿用；醒來、觸及、到期的舊 watch 不沿用（它們是上一段的處置工作）；條件文字有任何不同就照舊收舊開新。
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any, Iterable, Mapping, Sequence

from engine_b import event_watch as ew
from engine_b.queue_segments import is_narrative_watch, narrative_rewrite_state


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _src(watch: Mapping[str, Any]) -> str:
    return str(watch.get("source_ref") or "")


def thesis_memos(ticker: str, lifecycle: Mapping[str, Any] | None) -> set[str]:
    """本公司 thesis 的 memo 路徑（lifecycle 以 ticker 對；retired 的不算）。"""
    wanted = str(ticker).strip().upper()
    return {str(e["memo"]) for e in (lifecycle or {}).values()
            if isinstance(e, Mapping) and e.get("memo") and str(e.get("ticker") or "").upper() == wanted
            and e.get("status") != "retired"}


def attributed_watches(company_id: str, ticker: str, *, watches: Sequence[Mapping[str, Any]],
                       lifecycle: Mapping[str, Any] | None, brief_ids: Iterable[str],
                       current_brief: Any = None) -> list[Mapping[str, Any]]:
    """這家公司的 watch（見模組 docstring 的五條來源）。`current_brief`：現行的 v2 敘事（`InvestorBrief`）或 None。"""
    memo_prefixes = tuple(f"thesis:{m}#" for m in thesis_memos(ticker, lifecycle))
    ride_prefixes = tuple(f"reading:{r.reading_id}#" for r in getattr(current_brief, "rides", ()) or ())
    links = {str(d.link_source_ref) for d in getattr(current_brief, "disproof", ()) or () if d.link_source_ref}
    brief_prefixes = tuple(f"brief:{b}#" for b in brief_ids)
    out = []
    for watch in watches:
        src = _src(watch)
        if (watch.get("wake_brief") == company_id
                or (memo_prefixes and src.startswith(memo_prefixes))
                or (ride_prefixes and src.startswith(ride_prefixes))
                or src in links
                or (brief_prefixes and src.startswith(brief_prefixes))):
            out.append(watch)
    return out


def narrative_watches_of(company_id: str, *, watches: Sequence[Mapping[str, Any]],
                         brief_ids: Iterable[str]) -> list[Mapping[str, Any]]:
    """本公司名下**所有版本**的敘事來源 watch（`brief:` 語意＋`wake_brief`）。"""
    prefixes = tuple(f"brief:{b}#" for b in brief_ids)
    return [w for w in watches if w.get("wake_brief") == company_id or (prefixes and _src(w).startswith(prefixes))]


def pending_rewrite(company_id: str, *, watches: Sequence[Mapping[str, Any]],
                    brief_ids: Iterable[str]) -> list[Mapping[str, Any]]:
    """本公司名下處於「該重寫」狀態（醒來／觸及／到期未判）的敘事來源 watch——下一次寫入必須逐條處置。"""
    return [w for w in narrative_watches_of(company_id, watches=watches, brief_ids=brief_ids)
            if narrative_rewrite_state(w) is not None]


def blocking_for_open(company_id: str, ticker: str, *, watches: Sequence[Mapping[str, Any]],
                      lifecycle: Mapping[str, Any] | None, brief_ids: Iterable[str],
                      current_brief: Any = None, acknowledged: Iterable[str] = ()) -> list[str]:
    """「可開」前提③：歸屬本檔的 watch 裡，還有沒有醒來待判、觸及待處置、到期未判的（敘事來源的已在本版處置的不算）。
    回傳人讀的理由清單（空＝沒有擋的）。"""
    acked = set(acknowledged)
    reasons = []
    if lifecycle is None:
        # R2-a C3：讀不到 lifecycle＝thesis 來源的 watch 歸屬不到本檔——擋不住「醒來待判」就等於 fail open。
        # 與 `engine_b/disproof.py` 對 None 的處理一致：fail closed。
        reasons.append("thesis lifecycle 讀不到——本檔 thesis 來源的反證 watch 無法歸屬，前提③確認不了（fail closed）")
    for w in attributed_watches(company_id, ticker, watches=watches, lifecycle=lifecycle, brief_ids=brief_ids,
                                current_brief=current_brief):
        wid = str(w.get("watch_id"))
        if ew.is_confirm(w):
            # 加碼條件（Phase 7 Step 7.0d）不是反證：觸及只提醒「結構確認了」，不擋可開（plan §4 第 2 點）。
            # 它醒來／觸及／到期照樣是 `narrative_rewrite` 的工作（`pending_rewrite`），只是不在這裡擋。
            continue
        if is_narrative_watch(w):
            state = narrative_rewrite_state(w)
            if state is not None and wid not in acked:
                reasons.append(f"{wid}（敘事來源，{state}，本版沒處置）")
            continue
        judgment = w.get("judgment") or {}
        if w.get("status") == "fired" and w.get("kind") == ew.SEMANTIC_KIND:
            reasons.append(f"{wid}（{_src(w)}：醒來待判）")
        elif judgment.get("touches") == "yes" and not judgment.get("handled"):
            reasons.append(f"{wid}（{_src(w)}：判定觸及、待處置）")
        elif w.get("status") == "expired" and not w.get("expiry_resolution") and w.get("kind") == ew.SEMANTIC_KIND:
            reasons.append(f"{wid}（{_src(w)}：到期未判）")
    return reasons


#: 連結算「還活著」的 watch 狀態：在等（active）或已醒待判（fired，那是來源那一邊的事件，連結本身沒斷）。
LIVE_LINK_STATUSES: frozenset[str] = frozenset({"active", "fired"})


def link_breaks(briefs: Iterable[Any], *, watches: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """現行敘事的連結斷了哪幾條：`disproof[].link_source_ref` 已沒有 active／fired 的 watch（讀圖重讀收掉換新、
    memo 換版、來源到期）。**唯一判定**——佇列段 `narrative_rewrite`、audit、心跳、候選推導都呼叫這裡
    （Phase 3 Step 3.6，R2-a N1，plan 偏差 14）。`briefs`：各檔現行的 v2 敘事（`InvestorBrief`）。"""
    live = {_src(w) for w in watches if w.get("status") in LIVE_LINK_STATUSES}
    by_ref: dict[str, list[Mapping[str, Any]]] = {}
    for w in watches:
        by_ref.setdefault(_src(w), []).append(w)
    out: list[dict[str, Any]] = []
    for brief in briefs:
        for index, item in enumerate(getattr(brief, "disproof", ()) or (), 1):
            ref = getattr(item, "link_source_ref", None)
            if ref and str(ref) not in live:
                reason, label = link_break_reason(by_ref.get(str(ref)) or ())
                out.append({"ticker": brief.ticker, "company_id": brief.company_id, "brief_id": brief.brief_id,
                            "index": index, "link_source_ref": str(ref), "reason": reason, "label": label})
    return out


#: 連結為什麼斷（L12：「來源換版」「來源被判觸及」「來源到期未判」是三件事，下一步不同——前者換成新來源鍵，
#: 後兩者是那條反證本身出事了，要先看來源那一邊的處置）。
LINK_BREAK_REASONS: Mapping[str, str] = {
    "touched": "來源被判觸及、未處置",
    "expired": "來源到期未判",
    "closed": "來源已收掉（讀圖重讀、memo 換版或處置完）",
    "missing": "來源不存在",
}


def link_break_reason(same_ref: Sequence[Mapping[str, Any]]) -> tuple[str, str]:
    """同一個來源鍵的 watch（都不是 active／fired）→ 為什麼斷。取最後登記的那一筆。"""
    if not same_ref:
        return "missing", LINK_BREAK_REASONS["missing"]
    # 同一個來源鍵有多筆時，「還沒處置完」的優先（觸及未處置＞到期未判＞收掉）——較新的一筆收掉了，
    # 不代表較舊那筆的觸及已處置（3.6 覆核）。
    keys = []
    for w in same_ref:
        judgment = w.get("judgment") or {}
        if w.get("status") == "consumed" and judgment.get("touches") == "yes" and not judgment.get("handled"):
            keys.append("touched")
        elif w.get("status") == "expired" and not w.get("expiry_resolution"):
            keys.append("expired")
        else:
            keys.append("closed")
    key = next((k for k in ("touched", "expired") if k in keys), "closed")
    return key, LINK_BREAK_REASONS[key]


def settle_due(data: dict[str, Any], company_id: str, *, brief_ids: Iterable[str], today: date) -> list[str]:
    """本公司敘事來源的 watch 做 daily 會做的時間轉換：已過 `expires` 的 active → expired（`mark_expired` 同一條），
    date 型已到 `until` 的 active → fired（`check_dates` 同一條）。回傳這一次轉換的 id。

    R2-a C4：daily 還沒跑（或 audit 的一天 grace 內）時，已過到期日的 `brief:` watch 仍是 active——換版會把它當成
    「還在等」收掉（consumed、沒有 `expiry_resolution`），「到期未判」就被吞了；`candidate_state` 也會指向一筆其實
    已到期或已醒的等待。寫入端先做同一個轉換，判準與 `todo` 收集器一樣是「照日期認」。"""
    out: list[str] = []
    for watch in narrative_watches_of(company_id, watches=data["watches"], brief_ids=brief_ids):
        if watch.get("status") != "active":
            continue
        if ew.past_expiry(watch, today=today):
            ew.mark_expired(data, today=today, only=str(watch["watch_id"]))
            out.append(str(watch["watch_id"]))
            continue
        if watch.get("kind") == "date":
            try:
                due = date.fromisoformat(str(watch.get("until")))
            except (TypeError, ValueError):
                continue
            if due <= today:
                watch["status"] = "fired"
                watch["woken_by"] = {"kind": "date", "at": _now()}
                out.append(str(watch["watch_id"]))
    return out


# ---------------------------------------------------------------------------
# 寫入後的 hook（由 `alpha/providers/briefs.py` 呼叫：append 之前先在副本上預演一次，append 之後正式跑；冪等）
# ---------------------------------------------------------------------------

#: 敘事「在等」的候選狀態——只有這兩種的敘事有喚醒 watch（`wake_brief`）。⚠ 2026-11-03 等回落併回可開：新紀錄寫不出
#: 等回落（寫入端 ④⁰），`priced_wait` 只剩舊紀錄——它讀成可開，但當時建的喚醒 watch 照舊等到期、醒了叫重寫（重寫時寫不出
#: 等回落，舊紀錄就這樣換掉），所以仍算「在等」：不是接不上的等待（`engine_b.todo_ledger.orphan_wake_briefs` 讀這一份）。
WAITING_STATES = frozenset({"missing", "priced_wait"})


def _close_wake_brief(data: dict[str, Any], company_id: str, note: str, summary: list[str]) -> None:
    """這家公司還 active 的喚醒 watch（`wake_brief`）收掉——敘事撤回或不再等的時候（failure log #34 ⑥）。"""
    for watch in data["watches"]:
        if watch.get("wake_brief") == company_id and watch.get("status") == "active":
            watch["status"] = "consumed"
            watch["closed"] = {"at": _now(), "note": note}
            summary.append(str(watch["watch_id"]))


def _close_active(data: dict[str, Any], prefixes: tuple[str, ...], note: str, summary: list[str]) -> None:
    for watch in data["watches"]:
        if not _src(watch).startswith(prefixes) or watch.get("status") != "active":
            continue
        watch["status"] = "consumed"
        watch["closed"] = {"at": _now(), "note": note}
        summary.append(str(watch["watch_id"]))


def _item_fields(item: Any) -> dict[str, Any]:
    """一條反證／加碼條件寫進 watch 的欄位（與 `add_watch` 存的形狀一致：entities 去空白、排序、去重）。"""
    return {"condition": item.condition, "check_frequency": item.check_frequency, "action_48h": item.action_48h,
            "expires": item.expires.isoformat(),
            "entities": sorted({str(e).strip() for e in item.entities if str(e).strip()})}


def _relink_same_condition(data: dict[str, Any], *, older: Sequence[str], ref: str, item: Any, confirm: bool,
                           quote_locator: str, note: str, brief_id: str, claimed: set[str]) -> str | None:
    """新版這一條在舊版有沒有還在等、條件文字逐字相同、同一種的 watch：有就改掛到 `ref`、回傳 id（見模組 docstring）。
    一筆舊 watch 只配一次（`claimed`）。新版的值先照登記的同一套規則驗——不能比新登記寬。"""
    prefixes = tuple(f"brief:{b}#" for b in older)
    text = str(getattr(item, "condition", "") or "").strip()
    if not prefixes or not text:
        return None
    for watch in data["watches"]:
        wid = str(watch.get("watch_id"))
        if (wid in claimed or watch.get("status") != "active" or not _src(watch).startswith(prefixes)
                or ew.is_confirm(watch) != confirm or str(watch.get("condition") or "").strip() != text):
            continue
        fields = {**_item_fields(item), "quote_locator": quote_locator, "note": note}
        ew._validate_semantic(condition=fields["condition"], entities=fields["entities"], source_ref=ref,
                              disproof_ref=ref, check_frequency=fields["check_frequency"],
                              action_48h=fields["action_48h"], expires=fields["expires"], today=ew._today())
        previous = {k: watch.get(k) for k, v in fields.items() if watch.get(k) != v}
        watch["relinks"] = [*(watch.get("relinks") or []),
                            {"at": _now(), "from": _src(watch), "to": ref, "brief_id": brief_id, "previous": previous}]
        watch.update({**fields, "source_ref": ref, "disproof_ref": ref})
        claimed.add(wid)
        return wid
    return None


def _apply_ack(data: dict[str, Any], watch_id: str, disposition: str, note: str, brief_id: str) -> str:
    """把一條處置寫成那筆 watch 既有的收據：fired → consumed＋closed；觸及 → `judgment.handled`；到期 → `expiry_resolution`。"""
    watch = next((w for w in data["watches"] if w.get("watch_id") == watch_id), None)
    if watch is None:
        raise ew.EventWatchError(f"acknowledged_touched 指向不存在的 watch：{watch_id}")
    state = narrative_rewrite_state(watch)
    receipt = {"at": _now(), "kind": "narrative_ack", "disposition": disposition, "note": note, "brief_id": brief_id}
    if state == "fired":
        if disposition == "thesis_changed" and watch.get("kind") == ew.SEMANTIC_KIND:
            # ⚠ 不寫 `quote`：`judge` 路徑的 quote 是**文件逐字**（L18），作者 note 不是逐字——同一欄承載兩種語意，
            # 下游印成「引文：」就是把作者的話當成原文（R2-a C5，L12）。處置理由只在 `note` 與 `handled`。
            # 掛在哪一份（2026-12-11 9E.5 覆核 F1）：只剩一份沒判時才是它；兩份以上看不出是哪一份讓 thesis 變了，
            # 不掛（`lead_id` 空）、全部記進下面的 `unjudged_leads`——不拿「叫醒它的那一則」充數（同型見 failure log #216）。
            pending = ew.pending_leads(watch)
            watch["judgment"] = {"at": receipt["at"], "touches": "yes", "note": note, "via": "narrative_ack",
                                 "lead_id": pending[0] if len(pending) == 1 else None,
                                 "handled": {"at": receipt["at"], "verb": disposition, "brief_id": brief_id}}
        if watch.get("kind") == ew.SEMANTIC_KIND:
            # 2026-12-11 R2 B2（failure log #209 的對稱面）：這一次醒來比中、還沒有逐份判定的文件，整條收掉時逐份記下——
            # 敘事改寫是整條處置，**不是**逐份判觸及；沒記就和「有人對過條件」同形（L12、INV-3）。`ew.closed_unjudged_counts` 數它。
            receipt["unjudged_leads"] = ew.pending_leads(watch)
        watch["status"] = "consumed"
        watch["closed"] = receipt
    elif state == "touched":
        watch["judgment"]["handled"] = {"at": receipt["at"], "verb": disposition, "brief_id": brief_id, "note": note}
    elif state == "expired":
        ew.resolve_expiry(data, watch_id, {"kind": "narrative_rewritten", "disposition": disposition, "note": note,
                                           "brief_id": brief_id})
    else:
        raise ew.EventWatchError(f"{watch_id} 不在「該重寫」的狀態（{watch.get('status')}），不需要處置")
    return state


def register_brief_watches(record: Any, *, data: dict[str, Any], company_brief_ids: Iterable[str]) -> dict[str, list[str]]:
    """一筆敘事紀錄 append 成功之後：⓪換版時舊版還在等、條件逐字相同的 watch 改掛到這一版（`relinked`，見模組 docstring）；
    ①換版／撤回收掉舊版其餘還 active 的 `brief:` watch（只收 active；加碼條件同一條）；
    ②`acknowledged_touched` 逐條寫處置收據；③這一版 `disproof[]` 沒有 `link_source_ref` 的每條登記一筆語意 watch
    （`brief:<brief_id>#<n>`；同鍵已存在就不重登——改掛過來的就是已存在）；④這一版 `confirm[]` 每條登記一筆加碼條件的
    語意 watch（`brief:<brief_id>#c<n>`、`condition_role=confirm`；Phase 7 Step 7.0d）。`record` 是已解析的 `InvestorBrief`。"""
    summary: dict[str, list[str]] = {"registered": [], "consumed": [], "acknowledged": [], "linked": [],
                                     "confirm_registered": [], "relinked": []}
    brief_id = str(record.brief_id)
    older = [b for b in company_brief_ids if b != brief_id]
    if record.retracted:
        if record.supersedes_id:
            _close_active(data, (f"brief:{record.supersedes_id}#",), f"retracted by {brief_id}", summary["consumed"])
        _close_wake_brief(data, str(record.company_id), f"retracted by {brief_id}", summary["consumed"])
        return summary
    own = [(f"brief:{brief_id}#{index}", item, False, f"narrative disproof[{index}]（source {item.source}）",
            f"敘事 {brief_id}（{record.ticker}）的第 {index} 條反證")
           for index, item in enumerate(record.disproof, 1) if not item.link_source_ref]
    own += [(f"brief:{brief_id}#c{index}", item, True, f"narrative confirm[{index}]（source {item.source}）",
             f"敘事 {brief_id}（{record.ticker}）的第 {index} 條加碼條件——觸及只提醒，不是買進訊號")
            for index, item in enumerate(getattr(record, "confirm", ()) or (), 1)]
    if older:
        claimed: set[str] = set()
        for ref, item, confirm, locator, note in own:
            if any(_src(w) == ref for w in data["watches"]):
                continue
            wid = _relink_same_condition(data, older=older, ref=ref, item=item, confirm=confirm, quote_locator=locator,
                                         note=note, brief_id=brief_id, claimed=claimed)
            if wid:
                summary["relinked"].append(wid)
        _close_active(data, tuple(f"brief:{b}#" for b in older), f"superseded by {brief_id}", summary["consumed"])
    state = getattr(getattr(record, "candidate_state", None), "state", None)
    if state == "missing" and getattr(record.candidate_state, "watch_id", None):
        from engine_b.discovery import enable_missing
        enable_missing(data["watches"], company_id=record.company_id,
                       watch_id=record.candidate_state.watch_id, ticker=record.ticker)
    if state not in WAITING_STATES:
        # 2026-10-22（failure log #34 ⑥）：新版不再缺 X／等回落——那家公司還在等的喚醒 watch 一併收掉；
        # 之前只收 `brief:` 來源，喚醒 watch 沒有 source_ref，KLIC／MXL／HPS-A.TO／FORM 改判「不要」後仍在等。
        _close_wake_brief(data, str(record.company_id), f"{brief_id} 宣告 {state}，不再等", summary["consumed"])
    for ack in record.acknowledged_touched:
        _apply_ack(data, ack.watch_id, ack.disposition, ack.note, brief_id)
        summary["acknowledged"].append(ack.watch_id)
    summary["linked"].extend(str(item.link_source_ref) for item in record.disproof if item.link_source_ref)
    for ref, item, confirm, locator, note in own:
        if any(_src(w) == ref for w in data["watches"]):
            continue
        watch = ew.add_watch(
            data, kind=ew.SEMANTIC_KIND, disproof_ref=ref, source_ref=ref, expires=item.expires.isoformat(),
            entities=list(item.entities), condition=item.condition, check_frequency=item.check_frequency,
            action_48h=item.action_48h, quote_locator=locator, note=note,
            condition_role=ew.CONFIRM_ROLE if confirm else "")
        summary["confirm_registered" if confirm else "registered"].append(str(watch["watch_id"]))
    return summary


__all__ = ["LINK_BREAK_REASONS", "LIVE_LINK_STATUSES", "attributed_watches", "blocking_for_open", "link_break_reason",
           "link_breaks", "narrative_watches_of",
           "pending_rewrite", "register_brief_watches", "settle_due", "thesis_memos"]
