"""反證登記與計數（Phase 1 Step 1.5；G7、G8、C3）——**等待只住 Event Watch registry**。

## thesis 的反證怎麼進 registry：`todo sync` 對帳，不掛在任何寫入動作上

memo 換版一律是手改 `thesis/lifecycle.json` 的 `memo`（沒有任何程式寫這一欄；`apply_proposal` 只寫
status／last_checked／next_check），所以「換 memo 的那一刻」沒有程式可以掛 hook。改成每次 `todo sync`
（daily ⑩ 與互動都會跑）對帳一次，**冪等**：

0. **lifecycle 讀不到 → 這一輪什麼都不動**（fail closed，R2-b 重審 RB-1：原本讀不到回 `{}`，所有 thesis 都被當成
   「memo 不是現行」，1.6 手動登記的 16 條被收掉且永遠不會重登）。memo 讀不到或「推翻」節解析不到 → 那一份不動。
1. **條件以文字認、不以位置認**（RB-2／NB2-14）：現行 memo「推翻」節的條目（`disproof_items`）是唯一的位置來源。
   指向這份 memo 的每一筆還在處理中的 watch（`_live`）以正規化文字對回現在的 index——位置變了就改 `source_ref`
   （留 `relinks` 歷史；registry 可重建，L10），文字不在了就收（active／fired → consume；到期未處置 → `source_superseded`）。
   這一步對結構化與手動登記一視同仁。
2. 現行 memo 的 sidecar 有 `disproof_conditions`、且 `memo_sha256` 等於 memo 以**同一算法**（CRLF→LF）重算的值
   → 每一條（以文字對到 memo 的 index）確保有一筆 `_live` 的語意 watch；沒有才登記。hash 不符 → 不登記、
   計數 `thesis_sidecar_mismatch`（fail closed，不猜）。單條登記失敗記進 `errors`，不拖垮整輪。
3. 還在處理中的語意 watch 指向**非現行** memo（換版）或 retired thesis → 收（同 1 的收法）。

`_live`＝在盯（active／fired）、到期待複查（expired 未處置）、觸及待處置（consumed 且判定觸及、未處置）。
已處置的到期（`source_superseded` 等）**不算**——memo A→B→A 換回來時要能重登（NB2-6）。

## 到期與觸及之後（Phase 1 Step 1.7，使用者 2026-09-24 選 B）

thesis 來源的條件到期**不鑄 `watch_decision`**：它以理由列進那份 thesis 的複查項目（`thesis_lifecycle`，同一 thesis
只會有一筆）；使用者對那一筆 `go`／`drop` 時 `after_thesis_review` 把它名下到期的條件續到下一個核查點、把判定觸及的
標 handled 並（memo 仍現行時）開一筆新的續盯——結構化與手動登記的行為一致（NB2-5）。要放棄條件＝改寫 memo。
讀圖來源的條件到期列進該節點的重讀理由，重讀（新讀圖取代）時收掉換新。

## 計數（心跳段 2、audit 共用）——以**條件**為單位，四格加總＝預期（NB2-4）

預期條件＝非 retired thesis 現行 memo「推翻」節的條目＋各節點現行 **v2** 讀圖的 `disproof[]`，以（來源、正規化文字）認。
每個條件落在恰一格，優先序：**觸及待處置**（A5，不得併進未盯）＞**到期待複查**（等 thesis 複查或節點重讀）＞
**在盯**（其中**叫不醒**＝沒有一手來源會產出帶它實體的 lead）＞**未盯**。不在預期裡的觸及另計**孤兒觸及**。
另報 v1 讀圖散文份數（不可機械數）與凍結歷史（舊店 `coverage_assessments` 的反證，不盯）。lifecycle 讀不到 → 標
`lifecycle_unreadable`，thesis 那一半沒算（不是 0）。
"""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from engine_b import event_watch as ew

ROOT = Path(__file__).resolve().parent.parent
LIFECYCLE = ROOT / "thesis" / "lifecycle.json"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def normalize(text: str | None) -> str:
    """去重與比對用的正規化——只處理空白（與預篩引文比對同一個函式）。"""
    from engine_b.semantic_prescreen import normalize_whitespace

    return normalize_whitespace(text)


def load_lifecycle(path: Path = LIFECYCLE) -> dict[str, Any] | None:
    """讀 lifecycle；**讀不到或不是 object 回 None**（不是 `{}`——空的與壞掉的是兩件事，RB-1）。"""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _sidecar(memo_path: Path) -> dict[str, Any] | None:
    path = memo_path.with_suffix(".evidence.json")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def memo_ref(source_ref: str) -> str | None:
    """`thesis:<memo 路徑>#<n>` → memo 路徑；不是 thesis 來源回 None。"""
    if not str(source_ref).startswith("thesis:"):
        return None
    return str(source_ref)[len("thesis:"):].split("#", 1)[0]


def _interval(entry: Mapping[str, Any]) -> int:
    interval = entry.get("check_interval_days")
    return int(interval) if isinstance(interval, (int, float)) and not isinstance(interval, bool) and interval > 0 else 90


def _default_expires(entry: Mapping[str, Any], condition: str, *, today: date) -> str:
    """結構化條目沒寫 expires 時：下一個核查點＋一個核查週期（≈ 今天＋兩個週期），且不早於條件自己寫的日期。"""
    candidate = today + timedelta(days=2 * _interval(entry))
    written = ew.condition_dates(condition)
    if written and max(written) >= candidate:
        candidate = max(written) + timedelta(days=30)
    return candidate.isoformat()


def review_horizon(entry: Mapping[str, Any], *, today: date) -> date:
    """thesis 複查之後條件續盯到哪天：下一個核查點（沒寫或已過就用今天）＋一個核查週期。"""
    try:
        nxt = date.fromisoformat(str(entry.get("next_check"))[:10])
    except ValueError:
        nxt = today
    return max(nxt, today) + timedelta(days=_interval(entry))


def rearm_until(entry: Mapping[str, Any], condition: str, *, today: date) -> date:
    """續盯到哪天：`review_horizon`，且不早於條件自己寫的完整日期＋30 天（同 `_default_expires` 的規則；NB3-1）。"""
    horizon = review_horizon(entry, today=today)
    written = ew.condition_dates(condition)
    return max([horizon, *(d + timedelta(days=30) for d in written)])


def _touched_pending(watch: Mapping[str, Any]) -> bool:
    judgment = watch.get("judgment") or {}
    return judgment.get("touches") == "yes" and not judgment.get("handled")


def _live(watch: Mapping[str, Any]) -> bool:
    """還在處理中：在盯、到期待複查（expired 未處置）、觸及待處置。已處置的到期不算（NB2-6）。"""
    status = watch.get("status")
    if status in ("active", "fired"):
        return True
    if status == "expired":
        return not watch.get("expiry_resolution")
    return status == "consumed" and _touched_pending(watch)


def _relink(watch: dict[str, Any], ref: str) -> None:
    watch["relinks"] = [*(watch.get("relinks") or []), {"at": _now(), "from": watch.get("source_ref"), "to": ref}]
    watch["source_ref"] = ref
    watch["disproof_ref"] = ref


def _retire_watch(data: dict[str, Any], watch: dict[str, Any], note: str) -> bool:
    """來源不再有這個條件：active／fired → consume；到期未處置 → `source_superseded`。觸及待處置的不動（複查項目接著）。"""
    if watch.get("status") in ("active", "fired"):
        _close(watch, note)
        return True
    if watch.get("status") == "expired" and not watch.get("expiry_resolution"):
        ew.resolve_expiry(data, watch["watch_id"], {"kind": "source_superseded", "note": note})
        return True
    return False


def reconcile_thesis_disproof(data: dict[str, Any], *, lifecycle: Mapping[str, Any] | None = None,
                              root: Path = ROOT, today: date | None = None) -> dict[str, Any]:
    """冪等對帳；只改 `data`（呼叫端存檔）。見模組 docstring 0–3。"""
    from thesis.memo_structure import disproof_items, memo_file_sha256

    lifecycle = load_lifecycle() if lifecycle is None else lifecycle
    today = today or ew._today()   # 排程時區的今天（Step 2.9c；與 event_watch 同一個定義）
    summary: dict[str, Any] = {"registered": [], "consumed": [], "relinked": [], "sidecar_mismatch": [],
                               "no_structured": [], "errors": [], "lifecycle_unreadable": False}
    if lifecycle is None:
        summary["lifecycle_unreadable"] = True
        summary["errors"].append({"ref": "thesis/lifecycle.json",
                                  "error": "lifecycle 讀不到——本輪不收、不登記任何 thesis 反證（fail closed）"})
        return summary
    current: dict[str, str] = {}
    retired: dict[str, str] = {}
    semantic = [w for w in data["watches"] if w.get("kind") == ew.SEMANTIC_KIND]
    for tid, entry in lifecycle.items():
        if not isinstance(entry, dict) or not entry.get("memo"):
            continue
        memo = str(entry["memo"])
        if entry.get("status") == "retired":
            retired[memo] = str(tid)
            continue
        current[memo] = str(tid)
        memo_path = root / memo
        try:
            items = [normalize(x) for x in disproof_items(memo_path.read_text(encoding="utf-8"))]
        except OSError:
            summary["errors"].append({"ref": f"thesis:{memo}", "error": "memo 讀不到——本輪不動這份 memo 的等待"})
            continue
        if not items:
            summary["errors"].append({"ref": f"thesis:{memo}",
                                      "error": "memo「推翻」節解析不到條目——本輪不動這份 memo 的等待"})
            continue
        # 1. 條件以文字認位置（對結構化與手動登記一視同仁）
        for watch in semantic:
            if memo_ref(watch.get("source_ref") or "") != memo or not _live(watch):
                continue
            text = normalize(watch.get("condition"))
            if text in items:
                ref = f"thesis:{memo}#{items.index(text) + 1}"
                if watch.get("source_ref") != ref:
                    _relink(watch, ref)
                    summary["relinked"].append(watch["watch_id"])
            elif _retire_watch(data, watch, "memo 原地重產／改寫，條件已不在「推翻」節"):
                summary["consumed"].append(watch["watch_id"])
        # 2. 結構化反證：沒有 _live 的才登記
        sidecar = _sidecar(memo_path)
        conditions = (sidecar or {}).get("disproof_conditions")
        if not conditions:
            summary["no_structured"].append(str(tid))
            continue
        try:
            same = memo_file_sha256(memo_path) == sidecar.get("memo_sha256")
        except OSError:
            same = False
        if not same:
            summary["sidecar_mismatch"].append(str(tid))
            continue
        for cond in conditions:
            if not isinstance(cond, dict):
                continue
            text = normalize(cond.get("condition"))
            if text not in items:
                summary["errors"].append({"ref": f"thesis:{memo}",
                                          "error": f"sidecar 條件不在 memo「推翻」節：{text[:40]}"})
                continue
            ref = f"thesis:{memo}#{items.index(text) + 1}"
            if any(_live(w) and memo_ref(w.get("source_ref") or "") == memo and normalize(w.get("condition")) == text
                   for w in data["watches"] if w.get("kind") == ew.SEMANTIC_KIND):
                continue
            try:
                watch = ew.add_watch(
                    data, kind=ew.SEMANTIC_KIND, disproof_ref=ref, source_ref=ref,
                    expires=str(cond.get("expires") or _default_expires(entry, str(cond.get("condition")), today=today)),
                    entities=list(cond.get("entities") or ()), condition=str(cond.get("condition")),
                    check_frequency=str(cond.get("check_frequency")), action_48h=str(cond.get("action_48h")),
                    quote_locator="memo「推翻」那一節", note=f"todo sync 對帳：thesis {tid} 現行 memo 的第 {ref.rsplit('#', 1)[1]} 條",
                    today=today,
                )
            except ew.EventWatchError as exc:
                # 一條壞掉不得拖垮整輪對帳（R2-b B1-4）
                summary["errors"].append({"ref": ref, "error": str(exc)})
                continue
            summary["registered"].append(watch["watch_id"])
    # 3. 換版／retire
    for watch in semantic:
        memo = memo_ref(watch.get("source_ref") or "")
        if memo is None or memo in current:
            continue
        note = "thesis retired" if memo in retired else "memo 已不是 lifecycle 的現行 memo（superseded）"
        if _retire_watch(data, watch, note):
            summary["consumed"].append(watch["watch_id"])
    return summary


def after_thesis_review(data: dict[str, Any], watch_ids: Sequence[str], *, n: int | None, verb: str, stamp: str,
                        lifecycle: Mapping[str, Any] | None = None, today: date | None = None) -> dict[str, list[str]]:
    """`thesis_lifecycle` 那一筆 go／drop 之後（Phase 1 Step 1.7 設計 B；C3）——只改 `data`，呼叫端存檔。

    - 判定觸及、未處置 → 標 `judgment.handled`；memo 仍現行且同條件沒有別的 `_live` watch → 開一筆新的續盯
      （到期＝`review_horizon`；結構化與手動登記一致，NB2-5）。
    - 到期未處置 → 續到 `review_horizon`（同一筆 watch 回 active、歷史附加）。memo 已不是現行 → 記 `source_superseded`。
    - 還在等（active／fired）而被列進來的（排程到期時一併帶上的，NB3-3）→ 延到 `rearm_until`（只延不縮）。
    lifecycle 讀不到 → **什麼都不做**（觸及也不標 handled：標了就不會再列出，續盯又做不了——那一條會從「在盯」掉到
    「未盯」；留著，下一筆複查項目會再列出，多問一次；R2-b 第三輪 NB3-1）。"""
    lifecycle = load_lifecycle() if lifecycle is None else lifecycle
    today = today or ew._today()   # 排程時區的今天（Step 2.9c）
    out: dict[str, list[str]] = {"handled": [], "rewatched": [], "renewed": [], "extended": [], "superseded": [],
                                 "errors": []}
    ids = set(watch_ids)
    if lifecycle is None:
        out["errors"].append("lifecycle 讀不到——這一筆複查的反證本輪不處理，下一筆複查項目會再列出")
        return out
    by_memo = {str(e.get("memo")): e for e in lifecycle.values()
               if isinstance(e, dict) and e.get("memo") and e.get("status") != "retired"}
    for watch in list(data["watches"]):
        if watch.get("watch_id") not in ids or watch.get("kind") != ew.SEMANTIC_KIND:
            continue
        memo = memo_ref(watch.get("source_ref") or "")
        entry = by_memo.get(memo) if memo else None
        if _touched_pending(watch):
            watch["judgment"]["handled"] = {"n": n, "verb": verb, "at": stamp}
            out["handled"].append(watch["watch_id"])
            if entry is None:
                continue
            text = normalize(watch.get("condition"))
            if any(_live(w) and w is not watch and memo_ref(w.get("source_ref") or "") == memo
                   and normalize(w.get("condition")) == text for w in data["watches"]
                   if w.get("kind") == ew.SEMANTIC_KIND):
                continue
            try:
                new = ew.add_watch(
                    data, kind=ew.SEMANTIC_KIND, disproof_ref=watch["source_ref"], source_ref=watch["source_ref"],
                    expires=rearm_until(entry, str(watch.get("condition")), today=today).isoformat(),
                    entities=list(watch.get("entities") or ()),
                    condition=str(watch.get("condition")), check_frequency=str(watch.get("check_frequency")),
                    action_48h=str(watch.get("action_48h")), quote_locator=str(watch.get("quote_locator") or ""),
                    node=str(watch.get("node") or ""), note=f"thesis 複查（[{n}] {verb}）後續盯；原 {watch['watch_id']}",
                    today=today)
                out["rewatched"].append(new["watch_id"])
            except ew.EventWatchError as exc:
                out["errors"].append(f"{watch['watch_id']}：{exc}")
        elif watch.get("status") in ("active", "fired"):
            if entry is not None:
                ew.extend(data, watch["watch_id"], n=n, note=f"thesis 複查（[{n}] {verb}）一併續盯",
                          until=rearm_until(entry, str(watch.get("condition")), today=today).isoformat())
                out["extended"].append(watch["watch_id"])
        elif watch.get("status") == "expired" and not watch.get("expiry_resolution"):
            if entry is None:
                ew.resolve_expiry(data, watch["watch_id"], {"kind": "source_superseded",
                                                            "note": "thesis 複查時 memo 已不是現行"})
                out["superseded"].append(watch["watch_id"])
                continue
            try:
                ew.renew(data, watch["watch_id"], n=n,
                         until=rearm_until(entry, str(watch.get("condition")), today=today).isoformat())
                out["renewed"].append(watch["watch_id"])
            except ew.EventWatchError as exc:
                out["errors"].append(f"{watch['watch_id']}：{exc}")
    return out


def source_is_current(watch: Mapping[str, Any], *, lifecycle: Mapping[str, Any] | None = None,
                      readings: Mapping[str, Any] | None = None,
                      layer_notes: Mapping[str, Any] | None = None) -> bool:
    """語意 watch 的來源還是不是現行（NB-4、NB2-1）。讀不到 lifecycle → False（fail closed：不能確認就不放行）。

    thesis 來源：memo 是某個非 retired thesis 的現行 memo。讀圖來源：reading_id 是該節點現行讀圖。
    層說明來源（2026-10-07 S4a）：note_id 是該節點現行層說明。其餘（假設型）→ True。"""
    ref = str(watch.get("source_ref") or "")
    memo = memo_ref(ref)
    if memo is not None:
        lifecycle = load_lifecycle() if lifecycle is None else lifecycle
        if lifecycle is None:
            return False
        return any(isinstance(e, dict) and str(e.get("memo")) == memo and e.get("status") != "retired"
                   for e in lifecycle.values())
    if ref.startswith("reading:"):
        reading_id = ref[len("reading:"):].split("#", 1)[0]
        readings = current_readings() if readings is None else readings
        return any(getattr(r, "reading_id", None) == reading_id for r in readings.values())
    if ref.startswith("layer_note:"):
        note_id = ref[len("layer_note:"):].split("#", 1)[0]
        if layer_notes is None:
            from alpha.providers.layer_notes import current_notes

            layer_notes = current_notes()
        return any(getattr(n, "note_id", None) == note_id for n in layer_notes.values())
    return True


def _close(watch: dict[str, Any], note: str) -> None:
    watch["status"] = "consumed"
    watch["closed"] = {"at": _now(), "note": note}


# ---------------------------------------------------------------------------
# 計數
# ---------------------------------------------------------------------------

_PRIORITY = {"touched": 3, "expired": 2, "watching": 1}
#: 加碼條件那一類（Phase 7 Step 7.0d）：**不在 `_PRIORITY` 裡**——它不是反證，反證計數、downside、可開前提都不吃它。
CONFIRM = "confirm"


def _semantic_state(watch: Mapping[str, Any]) -> str | None:
    """語意 watch 的處理狀態（`touched`／`expired`／`watching`；不在處理中回 None）——反證與加碼條件同一套轉換。"""
    if watch.get("kind") != ew.SEMANTIC_KIND:
        return None
    if _touched_pending(watch):
        return "touched"
    if watch.get("status") == "expired" and not watch.get("expiry_resolution"):
        return "expired"
    if watch.get("status") in ("active", "fired"):
        return "watching"
    return None


def watch_category(watch: Mapping[str, Any]) -> str | None:
    """一筆語意 watch 在反證計數裡落哪一格（`touched`／`expired`／`watching`；不在處理中回 None）。
    **心跳段 2、audit、個股頁 downside 共用這一個判定**（Phase 3 Step 3.7 由 `disproof_counts` 抽出；L16）。
    加碼條件（`ew.is_confirm`，Phase 7 Step 7.0d）在處理中時一律落 `CONFIRM`——呼叫端只要不認得這一格就不會把它當反證；
    它自己的三態問 `confirm_state`。"""
    state = _semantic_state(watch)
    if state is None:
        return None
    return CONFIRM if ew.is_confirm(watch) else state


def confirm_state(watch: Mapping[str, Any]) -> str | None:
    """加碼條件的處理狀態（`touched`／`expired`／`watching`；不是加碼條件或不在處理中回 None）。"""
    return _semantic_state(watch) if ew.is_confirm(watch) else None


#: 個股頁與候選板上每條加碼條件的狀態（封閉字彙；Phase 7 Step 7.0d）。**觸及只提醒，不是買進訊號、不改候選狀態**。
CONFIRM_STATES: Mapping[str, str] = {
    "touched": "加碼條件已觸及——提醒，不是買進訊號", "expired": "到期沒發生（該重寫）", "fired": "醒來待判",
    "active": "在盯", "closed": "已收", "unwatched": "未盯",
}


def confirm_counts(watches: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    """心跳段 2 的「加碼條件」一行：在盯（含醒來待判）／觸及待處置／到期待重寫。以 watch 為單位（加碼條件不連結既有 watch，
    一條就是一筆）。"""
    states = [confirm_state(w) for w in watches]
    return {"watching": states.count("watching"), "touched_pending": states.count("touched"),
            "expired_pending": states.count("expired")}


def confirm_rows(current_brief: Any, watches: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """現行敘事每一條加碼條件與它的 watch 狀態（候選板列與個股頁共用）。沒有 watch 的印「未盯」（INV-3）。"""
    if current_brief is None:
        return []
    by_ref = {str(w.get("source_ref") or ""): w for w in watches if ew.is_confirm(w)}
    rows: list[dict[str, Any]] = []
    for index, item in enumerate(getattr(current_brief, "confirm", ()) or (), 1):
        ref = f"brief:{current_brief.brief_id}#c{index}"
        watch = by_ref.get(ref)
        state = confirm_state(watch) if watch is not None else None
        if watch is None:
            key = "unwatched"
        elif state == "watching":
            key = "fired" if watch.get("status") == "fired" else "active"
        else:
            key = state or "closed"
        judgment = (watch or {}).get("judgment") or {}
        until = (watch or {}).get("expires")
        touched_at = str(judgment.get("at"))[:10] if key == "touched" and judgment.get("at") else None
        rows.append({"index": index, "source_ref": ref, "condition": item.condition,
                     "check_frequency": item.check_frequency, "action_48h": item.action_48h,
                     "watch_id": (watch or {}).get("watch_id"), "watch_status": (watch or {}).get("status"),
                     "until": until, "state": key, "state_label": CONFIRM_STATES[key], "touched_at": touched_at,
                     "line": confirm_line(item.condition, key, until=until, touched_at=touched_at)})
    return rows


def confirm_line(condition: str, state: str, *, until: Any = None, touched_at: str | None = None) -> str:
    """一條加碼條件在候選板列與個股頁上印的那一句（plan §4 第 3 項的字）。**整句在這裡組好，前端照印**——
    APP 的 `app.js` 有全檔的部位用語禁字檢查（`tests/test_webapp_beta.py`），前端不自己組這類字，字只住這個封閉字彙旁邊。"""
    if state == "touched":
        return f"加碼條件已觸及：{condition}（{touched_at or '日期不明'}）——提醒，不是買進訊號"
    when = f"（最晚 {until} 到期重問）" if until else ""
    return f"加碼條件：{condition}｜{CONFIRM_STATES[state]}{when}"


def confirm_summary(rows: Sequence[Mapping[str, Any]]) -> str | None:
    """個股頁首屏「錯了怎麼知道」那一塊的一句：還在等的加碼條件幾條（2026-10-29「1815.TWO 真的太長了」——觸及／醒來／
    到期／未盯的照 `confirm_line` 逐條印，在盯的只數）。沒有任何一條在盯＝None。字住這裡的理由同 `confirm_line`。"""
    waiting = sum(1 for r in rows if r.get("state") == "active")
    if not waiting:
        return None
    return (f"加碼條件 {waiting} 條在等，還沒有一條觸及" if waiting == len(rows)
            else f"其餘加碼條件 {waiting} 條在等")


def disproof_pointers(current_brief: Any, watches: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """現行敘事 `disproof[]` 每一條（序號從 1 起）與盯它的 watch：條件、watch 編號、到期日、狀態——賭注句「認錯看第幾條」
    與對帳日曆「反證到期」讀它（A0，2026-11-22）。

    對的是**來源鍵**：自己登記的＝`brief:<brief_id>#<n>`（`register_brief_watches` 寫的那一個），連結的＝`link_source_ref`。
    沒有處理中的 watch 印「未盯」，到期日退回敘事那一條自己寫的（INV-3）。
    ⚠ `downside_rows` 對自己登記的那幾條是對「來源＋條件文字」（位置不算身分，RB-2）——那邊在數條件；這邊在解寫的人
    指的那個序號，所以對位置。"""
    if current_brief is None:
        return []
    live = [(cat, w) for w in watches if (cat := watch_category(w)) is not None and cat != CONFIRM]
    rows: list[dict[str, Any]] = []
    for index, entry in enumerate(getattr(current_brief, "disproof", ()) or (), 1):
        ref = str(entry.link_source_ref) if entry.link_source_ref else f"brief:{current_brief.brief_id}#{index}"
        hits = [(cat, w) for cat, w in live if str(w.get("source_ref") or "") == ref]
        cat, watch = (max(hits, key=lambda h: (_PRIORITY[h[0]], 1 if h[1].get("status") == "fired" else 0))
                      if hits else (None, None))
        if watch is None:
            state = "unwatched"
        elif cat == "watching":
            state = "fired" if watch.get("status") == "fired" else "active"
        else:
            state = str(cat)
        expires = (watch or {}).get("expires") or getattr(entry, "expires", None)
        rows.append({"n": index, "source_ref": ref, "linked": bool(entry.link_source_ref), "condition": entry.condition,
                     "watch_id": (watch or {}).get("watch_id"),
                     "expires": (expires.isoformat() if hasattr(expires, "isoformat") else str(expires)[:10]) if expires else None,
                     "state": state, "state_label": DOWNSIDE_STATES[state]})
    return rows


def condition_key(watch: Mapping[str, Any]) -> tuple[str, str]:
    """（來源, 正規化文字）——條件的身分（計數與 downside 同一個鍵；位置不算身分，RB-2）。"""
    return (str(watch.get("source_ref") or "").split("#", 1)[0], normalize(watch.get("condition")))


def disproof_counts(watches: Sequence[Mapping[str, Any]], *, lifecycle: Mapping[str, Any] | None = None,
                    readings: Mapping[str, Any] | None = None, coverage: frozenset[str] | None = None,
                    frozen_history: int | None = None, root: Path = ROOT,
                    briefs: Sequence[Any] | None = None,
                    layer_notes: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """心跳段 2 與 audit 共用。以條件為單位（見模組 docstring）；`coverage` 沒給 → 叫不醒記 None。

    `briefs`（Phase 3 Step 3.4）：各檔**現行的 v2 敘事**。它們自己新登的反證（`brief:<id>#n`）算進預期；
    以來源鍵連到既有 watch 的（`link_source_ref`）**不另算**——那條條件已在 thesis／讀圖那一邊算過一次。
    沒給就讀 ledger（`current_briefs()`）。"""
    from thesis.memo_structure import disproof_items, memo_file_sha256

    lifecycle = load_lifecycle() if lifecycle is None else lifecycle
    expected: dict[tuple[str, str], str] = {}   # (來源, 正規化文字) → 它在等哪裡
    mismatch: list[str] = []
    unreadable_memos: list[str] = []   # 讀不到或「推翻」節解析不到——它的條件沒算進預期（不是 0；NB3-8）
    for tid, entry in (lifecycle or {}).items():
        if not isinstance(entry, dict) or not entry.get("memo") or entry.get("status") == "retired":
            continue
        memo = str(entry["memo"])
        try:
            text = (root / memo).read_text(encoding="utf-8")
        except OSError:
            unreadable_memos.append(str(tid))
            continue
        items = disproof_items(text)
        if not items:
            unreadable_memos.append(str(tid))
        for item in items:
            expected[(f"thesis:{memo}", normalize(item))] = f"thesis {tid} 複查"
        sidecar = _sidecar(root / memo)
        if sidecar and sidecar.get("disproof_conditions"):
            try:
                if memo_file_sha256(root / memo) != sidecar.get("memo_sha256"):
                    mismatch.append(str(tid))
            except OSError:
                mismatch.append(str(tid))
    for brief in (current_briefs() if briefs is None else briefs):
        for index, entry in enumerate(getattr(brief, "disproof", ()) or (), 1):
            if getattr(entry, "link_source_ref", None):
                continue
            expected[(f"brief:{brief.brief_id}", normalize(entry.condition))] = f"{brief.ticker} 敘事重寫"
    v1_prose = 0
    for key, reading in (readings or {}).items():
        node, unit = key if isinstance(key, tuple) else (key, "layer")
        where = f"{node} 重讀" if unit == "layer" else f"{node}（{unit}）重讀"
        # v2 起有結構化 disproof[]（v3 也是）；只有 v1（或沒寫版本）是散文、不可機械數。
        # ⚠ 2026-09-25 前這裡寫 `endswith("/v2")`——v3 會被誤算成 v1 散文（Step 2.3 的 L11-6 ④）。
        version = str(getattr(reading, "record_version", "") or "")
        if version and not version.endswith("/v1"):
            for entry in tuple(getattr(reading, "disproof", ()) or ()):
                expected[(f"reading:{reading.reading_id}", normalize(getattr(entry, "condition", "")))] = where
        else:
            v1_prose += 1
    # 層說明的主張（2026-10-07 S4a）：與讀圖同一個慣例——呼叫端明確傳入現行的（`current_layer_notes()`）；
    # 沒傳就是沒算（測試不會因為日後真 ledger 有紀錄而變動）。不放進預期，它的 watch 會在這裡被當成「不在預期」而整類跳過（INV-3）。
    for node, note in (layer_notes or {}).items():
        for claim in tuple(getattr(note, "claims", ()) or ()):
            expected[(f"layer_note:{note.note_id}", normalize(getattr(claim, "condition", "")))] = f"{node} 層說明重讀"
    state: dict[tuple[str, str], tuple[str, Mapping[str, Any]]] = {}
    orphan_touched = 0
    for watch in watches:
        cat = watch_category(watch)
        if cat is None or cat == CONFIRM:    # 加碼條件不是反證（Phase 7 Step 7.0d）——它的計數是 `confirm_counts`
            continue
        key = condition_key(watch)
        if lifecycle is None and key[0].startswith("thesis:"):
            continue   # lifecycle 讀不到時 thesis 那一半是「沒算」，不是孤兒（NB3-8）
        if key not in expected and key[0].startswith("brief:") and cat in ("touched", "expired"):
            # 舊版敘事的反證醒來或到期、還沒被重寫處置——它是 narrative_rewrite 的工作，不是孤兒。
            expected[key] = "敘事重寫（舊版）"
        if key not in expected:
            orphan_touched += cat == "touched"
            continue
        if _PRIORITY[cat] > _PRIORITY.get(state.get(key, ("", {}))[0], 0):
            state[key] = (cat, watch)
    by_cat = {cat: [(key, w) for key, (c, w) in state.items() if c == cat] for cat in _PRIORITY}
    return {
        "expected": len(expected),
        "watching": len(by_cat["watching"]),
        "unreachable": (None if coverage is None else
                        sum(1 for _key, w in by_cat["watching"] if not ew.is_reachable(w, coverage))),
        "touched_pending": len(by_cat["touched"]),
        "touched_waits_on": sorted({expected[key] for key, _w in by_cat["touched"]}),
        "expired_pending": len(by_cat["expired"]),
        "unwatched": len(expected) - len(state),
        "orphan_touched": orphan_touched,
        "v1_prose_readings": v1_prose,
        "frozen_history": frozen_history,
        "thesis_sidecar_mismatch": mismatch,
        "memo_unreadable": unreadable_memos,
        "lifecycle_unreadable": lifecycle is None,
    }


#: 個股頁 downside 每條反證的狀態（封閉字彙；plan §8 第 5 點）。**沒有 watch 的一律「未盯」**——
#: 不因為它屬於舊判讀、或來源解析不到就不印（INV-3）。
DOWNSIDE_STATES: Mapping[str, str] = {
    "touched": "觸及待處置", "expired": "到期待複查", "fired": "醒來待判", "active": "在盯", "unwatched": "未盯",
}
#: 反證的出處（封閉字彙）。
#: ⚠ 2026-10-01 Phase 4 Step 4.7a 退役 `judgment`（舊 session assessor 判讀的反證）：反證登記（thesis／讀圖／敘事）
#: 不涵蓋它、沒有來源鍵對得回任何 watch，所以 4.0 基準 63 檔 240 條**永遠印「未盯」**——恆亮的一欄（L14-4）。
#: 判斷檔原樣留（私有、不是 ledger）；要讓某條被盯，走反證登記，不是在這裡印。
DOWNSIDE_SOURCES: Mapping[str, str] = {
    "brief": "敘事自己登記的反證", "link": "敘事連到既有來源的反證", "thesis": "thesis memo 的推翻條件",
    "reading": "押的那份讀圖的反證", "watch_only": "歸屬本檔、但條件不在現行來源裡的 watch",
}


def downside_rows(company_id: str | None, ticker: str, *, records: Sequence[Any], current_brief: Any,
                  watches: Sequence[Mapping[str, Any]], lifecycle: Mapping[str, Any] | None,
                  reading_rows: Mapping[tuple[str, str], Mapping[str, Any]], root: Path | None = None,
                  retracted_cells: Iterable[tuple[str, str | None]] = ()) -> dict[str, Any]:
    """個股頁 downside（Phase 3 Step 3.7）：這家公司名下**每一條反證** → 盯它的 watch id 與狀態；沒有 watch 印「未盯」。

    歸屬用 `engine_b.narrative_watches.attributed_watches`（plan §5 第 8 點，單一 SSOT）；條件落哪一格用
    `watch_category`、條件身分用 `condition_key`——與心跳段 2／audit 的反證計數同一套（L16）。
    `current_brief`：現行 v2 敘事或 None。"""
    from engine_b.narrative_watches import attributed_watches, thesis_memos
    from thesis.memo_structure import disproof_items

    # memo 的位置在**呼叫時**取（預設參數在定義時就綁死，換根目錄的測試會悄悄讀不到 memo、改從 watch_only 列出——3.7 變異檢查）。
    root = ROOT if root is None else root
    brief_ids = [str(getattr(r, "brief_id", "")) for r in records]
    mine = (attributed_watches(str(company_id), ticker, watches=watches, lifecycle=lifecycle,
                               brief_ids=brief_ids, current_brief=current_brief) if company_id else [])
    ranked = [(watch_category(w), w) for w in mine]
    ranked = [(c, w) for c, w in ranked if c is not None and c != CONFIRM]   # downside 只列反證（Phase 7 Step 7.0d）

    def rank(cat: str, watch: Mapping[str, Any]) -> tuple[int, int]:
        # 同一格內醒來待判優先於在盯（同分時不得看 registry 順序；3.7 覆核）。
        return (_PRIORITY[cat], 1 if watch.get("status") == "fired" else 0)

    best: dict[tuple[str, str], tuple[str, Mapping[str, Any]]] = {}
    for cat, w in ranked:
        key = condition_key(w)
        if key not in best or rank(cat, w) > rank(*best[key]):
            best[key] = (cat, w)
    retracted = set(retracted_cells)
    rewrite_needed: list[str] = []
    used: set[str] = set()
    rows: list[dict[str, Any]] = []
    notes: list[str] = []
    #: 讀不到或解析不到的來源（結構化）：rows 空時面板依它宣告 upstream_unavailable，不是「還沒有反證」（3.7 R1；L16）。
    unread: list[dict[str, str]] = []

    def state_of(cat: str | None, watch: Mapping[str, Any] | None) -> str:
        if cat is None or watch is None:
            return "unwatched"
        if cat == "watching":
            return "fired" if watch.get("status") == "fired" else "active"
        return cat

    def row(source: str, source_ref: str | None, condition: str, frequency: Any, action: Any,
            cat: str | None, watch: Mapping[str, Any] | None) -> dict[str, Any]:
        state = state_of(cat, watch)
        return {"source": source, "source_label": DOWNSIDE_SOURCES[source], "source_ref": source_ref,
                "condition": condition, "check_frequency": frequency, "action_48h": action,
                "watch_id": (watch or {}).get("watch_id"), "watch_status": (watch or {}).get("status"),
                "until": (watch or {}).get("expires"), "state": state, "state_label": DOWNSIDE_STATES[state]}

    def emit(source: str, source_ref: str, condition: str, *, frequency: Any = None, action: Any = None,
             exact: str | None = None) -> None:
        if exact is not None:
            # 以來源鍵連到既有 watch 的（`link_source_ref`）：對**完整**來源鍵，不對文字（敘事的措辭可以跟來源不同）。
            hits = [(c, w) for c, w in ranked if str(w.get("source_ref") or "") == exact]
            cat, watch = max(hits, key=lambda h: rank(*h)) if hits else (None, None)
        else:
            cat, watch = best.get((source_ref, normalize(condition)), (None, None))
        if watch is not None:
            used.add(str(watch.get("watch_id")))
            # memo 條目只有文字；L7 的核查頻率與 48 小時動作住在它登記成的那一筆 watch 上——照抄，不留白。
            frequency = frequency if frequency is not None else watch.get("check_frequency")
            action = action if action is not None else watch.get("action_48h")
        rows.append(row(source, exact or source_ref, condition, frequency, action, cat, watch))

    def missed(source: str, text: str) -> None:
        notes.append(text)
        unread.append({"source": source, "reason": text})

    if lifecycle is None:
        missed("thesis", "thesis lifecycle 讀不到——thesis memo 那一半的條件沒列（不是沒有；fail closed）")
    for memo in sorted(thesis_memos(ticker, lifecycle)):
        try:
            items = disproof_items((root / memo).read_text(encoding="utf-8"))
        except OSError:
            missed("thesis", f"memo {memo} 讀不到——它的推翻條件沒列（不是沒有）")
            continue
        if not items:
            missed("thesis", f"memo {memo} 的「推翻」節解析不到——它的條件沒列（不是沒有）")
        for item in items:
            emit("thesis", f"thesis:{memo}", item)
    for index, entry in enumerate(getattr(current_brief, "disproof", ()) or (), 1):
        if entry.link_source_ref:
            emit("link", f"brief:{current_brief.brief_id}#{index}", entry.condition, frequency=entry.check_frequency,
                 action=entry.action_48h, exact=str(entry.link_source_ref))
        else:
            emit("brief", f"brief:{current_brief.brief_id}", entry.condition, frequency=entry.check_frequency,
                 action=entry.action_48h)
    for ride in getattr(current_brief, "rides", ()) or ():
        current = reading_rows.get((ride.node, ride.unit))
        # 三種不同的「沒有」分開說（L12；與 `derive_row` 對稱，L17）：整格撤回、讀不到、已換版——前兩者下一步相反。
        if current is None and ((ride.node, ride.unit) in retracted or (ride.node, None) in retracted):
            notes.append(f"押的讀圖 {ride.reading_id} 那一格已全部撤回——它的反證沒列；先重寫敘事")
            rewrite_needed.append("押的讀圖那一格已全部撤回")
            continue
        if current is None:
            missed("reading", f"押的讀圖 {ride.reading_id} 這次沒有那一格的讀圖列（讀圖 ledger 讀不到或壞行）"
                              "——它的反證沒列；先修讀取，不是重寫敘事")
            continue
        if current.get("reading_id") != ride.reading_id:
            notes.append(f"押的讀圖 {ride.reading_id} 已換版（現行 {current.get('reading_id')}）——它的反證沒列；先重寫敘事")
            rewrite_needed.append("押的讀圖已換版")
            continue
        for entry in current.get("disproof") or ():
            emit("reading", f"reading:{ride.reading_id}", str(entry.get("condition") or ""),
                 frequency=entry.get("check_frequency"), action=entry.get("action_48h"))
    # 歸屬本檔、還在處理中、但條件對不到任何現行來源的 watch——也要現形（例：memo 改寫後還沒對帳的舊條件）。
    for _key, (cat, watch) in sorted(best.items()):
        if str(watch.get("watch_id")) in used:
            continue
        used.add(str(watch.get("watch_id")))
        rows.append(row("watch_only", str(watch.get("source_ref") or ""), str(watch.get("condition") or ""),
                        watch.get("check_frequency"), watch.get("action_48h"), cat, watch))
    # 同一筆 watch 只印一列：敘事以來源鍵連到自家 thesis／騎的讀圖的反證時，兩個來源指的是同一個等待——
    # 印兩列會讓「在盯」多算一次（心跳段 2 的計數也不另算連結）。後到的來源併進 `also`，不丟（2026-09-30 真實資料試跑）。
    merged: list[dict[str, Any]] = []
    by_watch: dict[str, dict[str, Any]] = {}
    for item in rows:
        wid = item.get("watch_id")
        if wid and wid in by_watch:
            by_watch[wid].setdefault("also", []).append(
                {"source": item["source"], "source_label": item["source_label"], "source_ref": item["source_ref"],
                 "condition": item["condition"]})
            continue
        if wid:
            by_watch[str(wid)] = item
        merged.append(item)
    counts = {state: sum(1 for r in merged if r["state"] == state) for state in DOWNSIDE_STATES}
    if unread:
        empty = {"kind": "upstream_unavailable", "reason": unread[0]["reason"]}
    else:
        # 理由照事實組（3.7 覆核：原本寫死「沒有 v2 敘事」，有 v2 敘事但它沒寫反證、或騎的讀圖已換版時是錯的）。
        facts = ["沒有 thesis memo" if not thesis_memos(ticker, lifecycle) else "thesis memo 沒有推翻條件",
                 ("v2 敘事沒有寫自己的反證" if getattr(current_brief, "record_version", None) else "沒有 v2 敘事")]
        reason = "這家公司名下還沒有任何登記的反證（" + "、".join(facts) + "）"
        if rewrite_needed:
            reason += "；" + "、".join(rewrite_needed) + "——先重寫敘事"
        empty = {"kind": "not_yet_recorded", "reason": reason}
    return {"rows": merged, "notes": notes, "counts": counts, "unread": unread, "empty": empty}


def current_briefs(*, verified_history: dict[str, list[str]] | None = None) -> list[Any]:
    """每檔現行的 v2 敘事（最新一筆、未撤回）。讀不到 ledger 回空 list——敘事的反證就不算進預期（不猜）。"""
    try:
        from alpha.narrative.contracts import RECORD_VERSION_V2
        from alpha.providers.briefs import BRIEF_DIR, read_brief_records
    except Exception:  # noqa: BLE001
        return []
    out = []
    if not BRIEF_DIR.is_dir():
        return out
    for path in sorted(BRIEF_DIR.glob("*.jsonl")):
        records, _errors = read_brief_records(path.stem)
        visible = sorted(records, key=lambda r: (r.created_at, r.brief_id))
        if visible and not visible[-1].retracted and visible[-1].record_version == RECORD_VERSION_V2:
            out.append(visible[-1])
            # 額外的交接提示只取同一次讀取的完整歷史，不因補提示重讀或改變現行敘事。
            if (verified_history is not None and not _errors
                    and all(r.ticker == path.stem and r.company_id == visible[-1].company_id for r in visible)):
                verified_history[path.stem] = [r.brief_id for r in records]
    return out


def current_readings() -> dict[tuple[str, str], Any]:
    """各（節點, 單位）現行讀圖（讀 ledger；經 alpha.providers）。v3 起一個節點可以同時有層與插槽兩份現行。"""
    from alpha.providers.structure_readings import known_nodes, read_reading_records
    from alpha.structure_reading import select_readings

    out: dict[tuple[str, str], Any] = {}
    for node in known_nodes():
        records, _errors = read_reading_records(node)
        for unit, reading in select_readings(records, today=date.today()).items():
            out[(node, unit)] = reading
    return out


def current_layer_notes() -> dict[str, Any]:
    """各節點現行的層說明（讀 ledger；經 alpha.providers；2026-10-07 S4a）。"""
    from alpha.providers.layer_notes import current_notes

    return current_notes()


def frozen_history_count() -> int | None:
    """舊店（凍結唯讀）每家最新一份 coverage assessment 裡寫了反證的家數——**不盯**，只印數。"""
    try:
        from decision_lab.bootstrap import open_readonly_store
        from decision_lab.coverage_queries import latest_coverage_assessments

        store = open_readonly_store()
        try:
            rows = latest_coverage_assessments(store._conn)  # noqa: SLF001 — 唯讀連線
        finally:
            store.close()
    except Exception:  # noqa: BLE001 — 讀不到就是 None（沒算不是 0）
        return None
    return sum(1 for row in rows if str(row.get("disproof") or "").strip())


__all__ = ["CONFIRM", "CONFIRM_STATES", "DOWNSIDE_SOURCES", "DOWNSIDE_STATES", "after_thesis_review", "condition_key",
           "confirm_counts", "confirm_line", "confirm_rows", "confirm_state", "current_layer_notes", "current_readings",
           "disproof_counts", "disproof_pointers", "downside_rows", "frozen_history_count", "load_lifecycle",
           "memo_ref", "normalize", "reconcile_thesis_disproof", "review_horizon", "source_is_current",
           "watch_category"]
