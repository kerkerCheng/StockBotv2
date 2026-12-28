"""「今天多了什麼」三格＋候選狀態移動（Phase 9E Step 9E.2；方向來源 §0.1 第 10 條）。

短版頂端（`crons/daily_brief.py::drain_head_line` 的下一行）與 research-drain 收尾摘要第一段共用這一支
（`python -m crons.additions`），不各自數（L16）。三個數都由程式從帳上數、零 LLM：

- **新建入圖包 N**：這段期間鑄的入圖提案編號（待辦池 `type == ra_admission`、`added_at` 在期間內）。含已結案，待核清單另看「待你決定」。
- **敘事換版 N**：這段期間**有新依據的**換版檔數——機械分法：期間結束時的現行版引用了期間開始時那一版沒有的來源
  （`InvestorBrief.evidence_refs`，各格 `evidence_refs` 的聯集）。只補格式或補新規則要求的格（新版沒有新來源）另外數、
  不進這一格（12-10 那一輪 48 版補分軌就是這一種）。敘事帳是 append-only 的 contract，**不為這件事加欄位**。
- **等待觸及 N**：這段期間判定為觸及的條數（語意判定 `judgment.touches == "yes"`＋叫醒判定 `wake_judgments[].touches == "yes"`）。
- **候選狀態移動 N**：期間開始與結束時每一檔**敘事宣告**的候選狀態（`CandidateState.effective`，候選板的 `declared` 同一個欄位）
  不同的檔數——回放只能追加的敘事帳（期間開始那一刻每檔的現行版），不另存快照。起始門由不過變過（例：補分軌）不是改判，不算。

**「這段期間」＝上一則短版真的寄出之後到現在**（寄送紀錄 `heartbeat/brief_send_<日期>.json`，`status == "sent"` 的
`finished_at`；不是日曆日，daily 失敗沒寄的那天往前找）。今天自己那一則不算上一則——同一天重組（APP 每日頁重物化）期間不變。
寄送紀錄 2026-12-11 起才有：找不到就照實說、期間取 24 小時（INV-3：不猜）。
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence

ROOT = Path(__file__).resolve().parents[1]
SEND_DIR = ROOT / "library" / "private" / "heartbeat"
#: 往前找上一則寄出紀錄的天數（daily 連幾天失敗也找得到；再早就照實說找不到）
LOOKBACK_DAYS = 14
#: 找不到上一則寄出時刻時的期間長度
FALLBACK_HOURS = 24
#: 每一格明細最多列幾項（其餘印「另 N」）——手機上一行讀得完
DETAIL_LIMIT = 6


def _stamp(raw: Any) -> datetime | None:
    try:
        moment = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def _inside(raw: Any, since: datetime, until: datetime) -> bool:
    moment = _stamp(raw) if raw else None
    return moment is not None and since < moment <= until


def period_start(*, today: date, now: datetime, send_dir: Path = SEND_DIR) -> tuple[datetime, str | None]:
    """上一則**真的寄出**的時刻（今天之前最近一筆 `status == "sent"`）→（起點, 讀不到時的那一句）。"""
    for back in range(1, LOOKBACK_DAYS + 1):
        path = send_dir / f"brief_send_{(today - timedelta(days=back)).isoformat()}.json"
        if not path.is_file():
            continue
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        moment = _stamp(record.get("finished_at")) if isinstance(record, Mapping) and record.get("status") == "sent" else None
        if moment is not None and moment < now:
            return moment, None
    return now - timedelta(hours=FALLBACK_HOURS), f"上一則寄出時刻沒記到（寄送紀錄 12-11 起才有），期間取 {FALLBACK_HOURS} 小時"


@dataclass
class Additions:
    since: datetime
    until: datetime
    since_note: str | None = None
    admissions: list[tuple[int, str]] = field(default_factory=list)      # (編號, 主詞)
    rewrites: list[tuple[str, int]] = field(default_factory=list)        # (代號, 新引幾份來源)
    format_only: list[str] = field(default_factory=list)                 # 換了版、沒有新來源的代號
    touched: list[tuple[str, str]] = field(default_factory=list)         # (watch id, 判定的那一句)
    moves: list[tuple[str, str, str]] = field(default_factory=list)      # (代號, 舊, 新)
    unread: list[str] = field(default_factory=list)                      # 讀不到的帳（那一格印「未讀到」，不是 0）
    paths: dict[str, list[str]] = field(default_factory=dict)          # 當期逐版宣告，保留日內折返
    path_versions: dict[str, str | None] = field(default_factory=dict)  # 期末敘事，含未改判的換版與撤回
    # 空集合代表已掃描且沒有壞檔。舊重播只帶變動清單，沒有完整掃描結果。
    unread_briefs: set[str] | None = None
    # 本次組報共用同一份候選板。None 代表舊重播未提供，空字典代表核對失敗。
    candidate_board: Mapping[str, Any] | None = field(default=None, repr=False, compare=False)
    # 只在這次組報傳遞原敘事的條件，不再打開一次可能已換版的帳。
    brief_disproof: dict[tuple[str, str, str], tuple[str, ...]] = field(default_factory=dict, repr=False, compare=False)


def _candidate_board(today: date) -> Mapping[str, Any]:
    """只讀已產生的同日名單。無法驗證時，兩個收尾入口都只報已讀部分。"""
    from crons import heartbeat
    from webapp.contracts import board_rows

    try:
        board, why = heartbeat._load_state(None, "candidates")
        if why or not board or board.get("today") != today.isoformat():
            return {}
        rows = board_rows(board)
        tickers = {r["ticker"] for r in rows if r.get("ticker")}
        expected = (board.get("attention_check") or {}).get("total", len(rows))
        if not tickers or len(tickers) != len(rows) or len(rows) != expected:
            return {}
        if "universe" in board and tickers != set(board["universe"]):
            return {}
        return board
    except Exception:  # noqa: BLE001 — 名單失效不能帶走已核實的敘事、等待或入圖包
        return {}


def version_mismatch(add: Additions, row: Mapping[str, Any]) -> bool:
    """候選板是另一時刻產生的。不能將舊卡點、研究問題或故事接到期末敘事上。"""
    ticker = row.get("ticker")
    versions = getattr(add, "path_versions", {})
    if ticker in versions:
        return (row.get("brief_id") or None) != versions[ticker]
    failed = getattr(add, "unread_briefs", None)
    if failed is not None:
        # 整本未讀、單檔未讀、候選板有版號卻缺檔，都不能當成沒有換版。
        return not versions or ticker in failed or bool(row.get("brief_id"))
    if any(msg.startswith("敘事換版") for msg in getattr(add, "unread", ())):
        return True
    # 部分重播資料只有變動清單。已知換過版而無期末版號時也不拼接。
    return (ticker in getattr(add, "paths", {}) or ticker in getattr(add, "format_only", ())
            or any(t == ticker for t, _ in getattr(add, "rewrites", ()))
            or any(t == ticker for t, _, _ in getattr(add, "moves", ())))


def admissions_in(items: Iterable[Mapping[str, Any]], since: datetime, until: datetime) -> list[tuple[int, str]]:
    """建包紀錄只標當時已有的結案，不由此推斷已入圖或仍要核准。"""
    result = []
    for item in items:
        if item.get("type") != "ra_admission" or item.get("n") is None:
            continue
        added = _stamp(item.get("added_at"))
        if added is None or not since < added <= until:
            continue
        resolved = _stamp(item.get("resolved_at"))
        label = "已結案 · " if resolved and added <= resolved <= until else ""
        result.append((int(item["n"]), label + str(item.get("title") or "")))
    return result


def touched_in(watches: Iterable[Mapping[str, Any]], since: datetime, until: datetime) -> list[tuple[str, str]]:
    """語意判定（觸及才寫進 `judgment`）與叫醒判定（`wake_judgments` 逐筆）判觸及、時刻在期間內的。"""
    out = []
    for watch in watches:
        judgments = [watch.get("judgment"), *(watch.get("judgments") or ()), *(watch.get("wake_judgments") or ())]
        for j in judgments:
            if isinstance(j, Mapping) and j.get("touches") == "yes" and _inside(j.get("at"), since, until):
                out.append((str(watch.get("watch_id")), str(j.get("note") or watch.get("condition") or "")))
    return out


def _current(records: Sequence[Any], moment: datetime) -> Any:
    """那一刻生效的那一版（`created_at <= moment`、最新者勝出、最新若是撤回就沒有）——`select_brief` 的時刻版。"""
    visible = sorted((r for r in records if (_stamp(r.created_at) or datetime.max.replace(tzinfo=timezone.utc)) <= moment),
                     key=lambda r: (_stamp(r.created_at), r.brief_id))
    if not visible or visible[-1].retracted:
        return None
    return visible[-1]


def _declared(brief: Any) -> str | None:
    state = getattr(brief, "candidate_state", None) if brief is not None else None
    return getattr(state, "state", state.effective) if state is not None else None


def narrative_changes(by_ticker: Mapping[str, Sequence[Any]], since: datetime, until: datetime
                      ) -> tuple[list[tuple[str, int]], list[str], list[tuple[str, str | None, str | None]]]:
    """→（有新依據的換版, 只補格式或規則的換版, 宣告的候選狀態移動）。一檔一筆，不數版數。"""
    rewrites, format_only, moves = [], [], []
    for ticker in sorted(by_ticker):
        records = by_ticker[ticker]
        before, after = _current(records, since), _current(records, until)
        if any(_inside(r.created_at, since, until) for r in records) and after is not None:
            new_refs = set(after.evidence_refs) - set(before.evidence_refs if before is not None else ())
            if new_refs:
                rewrites.append((ticker, len(new_refs)))
            elif before is None or after.brief_id != before.brief_id:
                format_only.append(ticker)
        old, new = _declared(before), _declared(after)
        if old != new:
            moves.append((ticker, old, new))
    return rewrites, format_only, moves


def research_paths(by_ticker, since: datetime, until: datetime) -> dict[str, list[str]]:
    """只讀當時的宣告。當期新舊兩端相同也保留中間改判，不從今天的候選板回填。"""
    from alpha.narrative.contracts import TRACKS

    def label(brief):
        if not brief or brief.retracted:
            return "沒有敘事"
        state = getattr(brief, "candidate_state", None)
        if not state:
            return "未宣告"
        group = _declared(brief)
        track = TRACKS.get(getattr(state, "track", None))
        base = "研究不要" if group == "pass" else _state_word(group)
        return base + (f"（{track}）" if track else "（未分軌）" if group == "open" else "")

    out = {}
    for ticker, records in sorted(by_ticker.items()):
        changes = [r for r in records if _inside(r.created_at, since, until)]
        if not changes:
            continue
        path = [label(_current(records, since))]
        # 同一刻只認該時刻生效的版本，與 _current 的同刻裁決一致。
        effective = {_stamp(r.created_at): r for r in sorted(changes, key=lambda r: r.brief_id)}
        for _, record in sorted(effective.items()):
            value = label(record)
            if value != path[-1]:
                path.append(value)
        if len(path) > 1:
            out[ticker] = path
    return out


def _load_briefs() -> dict[str, list[Any]]:
    """逐檔讀。檔案存在卻未能完整讀取時保留空列，不把殘缺的歷史當成完整版本。"""
    from alpha.providers.briefs import BRIEF_DIR, read_brief_records

    out: dict[str, list[Any]] = {}
    if BRIEF_DIR.is_dir():
        for path in sorted(BRIEF_DIR.glob("*.jsonl")):
            try:
                records, errors = read_brief_records(path.stem)
                out[path.stem] = [] if errors else list(records)
            except (OSError, ValueError, TypeError, KeyError, AttributeError):
                out[path.stem] = []
    return out


def report_reader(read: Callable[[], dict]) -> Callable[[], dict]:
    """同一則報告共用一次讀取，連失敗也共用。下一則重新讀。"""
    try:
        data = read()
    except Exception as exc:
        # 各區塊在自己的降級邊界處理，避免重讀後半份報告變成另一版。
        error = exc

        def unavailable():
            raise error.with_traceback(None)

        return unavailable
    return lambda: data


def watch_reader() -> Callable[[], dict]:
    from engine_b import event_watch

    return report_reader(lambda: event_watch.load_watches(require_existing=True))


def collect(*, today: date, now: datetime, send_dir: Path = SEND_DIR, load_watches=None) -> Additions:
    """讀帳數一次（待辦池、等待帳、敘事帳）；每一本帳讀不到各自記下，不帶走其他格。"""
    from webapp.contracts import board_rows

    since, note = period_start(today=today, now=now, send_dir=send_dir)
    out = Additions(since=since, until=now, since_note=note)
    try:
        from engine_b import todo as todo_mod

        out.admissions = admissions_in(todo_mod.load().get("items") or [], since, now)
    except Exception as exc:  # noqa: BLE001
        out.unread.append(f"入圖包（待辦池 {type(exc).__name__}）")
    try:
        read = load_watches if load_watches is not None else watch_reader()
        out.touched = touched_in(read()["watches"], since, now)
    except Exception as exc:  # noqa: BLE001
        out.unread.append(f"等待觸及（等待帳 {type(exc).__name__}）")
    out.unread_briefs = set()
    try:
        loaded = _load_briefs()
        out.unread_briefs.update(t for t, records in loaded.items() if not records)
        briefs = {t: recs for t, recs in loaded.items() if recs}
        if not briefs:
            raise ValueError("敘事目錄未取得任何完整檔案")
        out.rewrites, out.format_only, out.moves = narrative_changes(briefs, since, now)
        out.paths = research_paths(briefs, since, now)
        current = {t: _current(records, now) for t, records in briefs.items()}
        out.path_versions = {t: b.brief_id if b else None for t, b in current.items()}
        out.brief_disproof = {
            (t, b.company_id, b.brief_id): tuple(x.condition for x in b.disproof)
            for t, b in current.items() if b and getattr(b, "disproof", ()) and b.ticker == t
        }
    except Exception as exc:  # noqa: BLE001
        out.rewrites, out.format_only, out.moves, out.paths = [], [], [], {}
        out.unread.append(f"敘事換版與候選狀態移動（敘事帳 {type(exc).__name__}）")
    out.candidate_board = _candidate_board(today)
    # 掃目錄看不出整份消失的檔案。只要求有版號的公司，確無敘事的公司不算缺檔。
    if out.path_versions:
        out.unread_briefs.update(r["ticker"] for r in board_rows(out.candidate_board)
                                 if r.get("brief_id") and r["ticker"] not in out.path_versions)
    return out


def _state_word(state: str | None) -> str:
    if state is None:
        return "沒有敘事"
    if state == "priced_wait":
        return "等回落（舊制）"
    try:
        from alpha.providers.candidates import GROUP_LABELS

        return str(GROUP_LABELS.get(state, state))
    except Exception:  # noqa: BLE001
        return state


def _listing(items: Sequence[str]) -> str:
    shown = "、".join(items[:DETAIL_LIMIT])
    return shown + (f"…另 {len(items) - DETAIL_LIMIT}" if len(items) > DETAIL_LIMIT else "")


def _short(text: str, limit: int = 28) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def lines(add: Additions, *, company_details: bool = True) -> list[str]:
    """短版頂端那幾行（第一個 `### ` 之前——`notifications/publisher.py` 依 `### ` 切訊息，這裡不新增標題）。"""
    def cell(name: str, n: int, sign: str = "") -> str:
        return f"{name} 未讀到" if any(u.startswith(name) for u in add.unread) else f"{name} {sign}{n}"

    head_cells = ["新建" + cell("入圖包", len(add.admissions)), cell("敘事換版", len(add.rewrites)),
                  cell("等待觸及", len(add.touched))]
    since_text = add.since.astimezone().strftime("%m-%d %H:%M")
    changed = set(add.paths) | {ticker for ticker, _, _ in add.moves}
    partial = bool(add.path_versions and (add.unread_briefs or add.candidate_board == {}))
    all_zero = not partial and not add.unread and not (add.admissions or add.rewrites or add.touched or changed)
    if partial:
        head_cells[1] = f"敘事換版已核 {len(add.rewrites)} 檔"
        if add.unread_briefs:
            head_cells[1] += f"，另 {len(add.unread_briefs)} 檔未讀到"
        if add.candidate_board == {}:
            head_cells[1] += "，今日候選名單未核實"
    first = (f"今天沒有新增（{since_text} 之後：入圖包、敘事換版、等待觸及都是 0）" if all_zero
             else f"今天多了什麼（{since_text} 之後）：" + "｜".join(head_cells))
    moves_cell = ("期間改判與期末異動 未讀到" if any(u.startswith("敘事換版") for u in add.unread)
                  else f"期間曾改判（含分軌）{len(changed)} 檔｜期末狀態不同 {len(add.moves)} 檔")
    out = [first + "｜" + ("已核部分 " if partial else "") + moves_cell]
    if add.admissions:
        out.append("-# 建包紀錄（需核准的列在「待你決定」）｜" +
                   _listing([f"[{n}] {_short(title)}" for n, title in add.admissions]))
    if add.rewrites and company_details:
        out.append("-# 敘事換版：" + _listing([f"{t}（新引 {k} 份）" for t, k in add.rewrites]))
    if add.touched:
        out.append("-# 等待觸及：" + _listing([f"{w} {_short(note, 24)}" for w, note in add.touched]))
    if add.moves and company_details:
        out.append("-# 期末狀態不同：" + _listing([f"{t} {_state_word(a)}→{_state_word(b)}" for t, a, b in add.moves]))
    notes = []
    if add.format_only:
        notes.append(f"未新增引用的換版 {len(add.format_only)} 檔不算進敘事換版")
    if add.since_note:
        notes.append(add.since_note)
    if add.unread:
        notes.append("讀不到：" + "、".join(add.unread))
    if notes:
        out.append("-# " + "；".join(notes))
    return out


def main(argv: Sequence[str] | None = None) -> int:
    """`python -m crons.additions`：印短版頂端同一組行（research-drain 收尾摘要第一段讀它，不自己數）。只讀帳。"""
    import argparse
    import sys

    parser = argparse.ArgumentParser(prog="python -m crons.additions")
    parser.parse_args(list(argv) if argv is not None else None)
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    now = datetime.now(timezone.utc)
    for line in lines(collect(today=now.astimezone().date(), now=now)):
        print(line)
    return 0


__all__ = ["Additions", "FALLBACK_HOURS", "LOOKBACK_DAYS", "admissions_in", "collect", "lines", "narrative_changes",
           "period_start", "touched_in"]


if __name__ == "__main__":
    raise SystemExit(main())
