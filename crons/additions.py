"""「今天多了什麼」三格＋候選狀態移動（Phase 9E Step 9E.2；方向來源 §0.1 第 10 條）。

短版頂端（`crons/daily_brief.py::drain_head_line` 的下一行）與 research-drain 收尾摘要第一段共用這一支
（`python -m crons.additions`），不各自數（L16）。三個數都由程式從帳上數、零 LLM：

- **入圖包 +N**：這段期間鑄的入圖提案編號（待辦池 `type == ra_admission`、`added_at` 在期間內）。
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
from typing import Any, Iterable, Mapping, Sequence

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


def admissions_in(items: Iterable[Mapping[str, Any]], since: datetime, until: datetime) -> list[tuple[int, str]]:
    return [(int(i.get("n")), str(i.get("title") or "")) for i in items
            if i.get("type") == "ra_admission" and i.get("n") is not None and _inside(i.get("added_at"), since, until)]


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
                     key=lambda r: (r.created_at, r.brief_id))
    if not visible or visible[-1].retracted:
        return None
    return visible[-1]


def _declared(brief: Any) -> str | None:
    state = getattr(brief, "candidate_state", None) if brief is not None else None
    return state.effective if state is not None else None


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


def _load_briefs() -> dict[str, list[Any]]:
    from alpha.providers.briefs import BRIEF_DIR, read_brief_records

    out: dict[str, list[Any]] = {}
    if BRIEF_DIR.is_dir():
        for path in sorted(BRIEF_DIR.glob("*.jsonl")):
            records, _errors = read_brief_records(path.stem)
            if records:
                out[path.stem] = list(records)
    return out


def collect(*, today: date, now: datetime, send_dir: Path = SEND_DIR) -> Additions:
    """讀帳數一次（待辦池、等待帳、敘事帳）；每一本帳讀不到各自記下，不帶走其他格。"""
    since, note = period_start(today=today, now=now, send_dir=send_dir)
    out = Additions(since=since, until=now, since_note=note)
    try:
        from engine_b import todo as todo_mod

        out.admissions = admissions_in(todo_mod.load().get("items") or [], since, now)
    except Exception as exc:  # noqa: BLE001
        out.unread.append(f"入圖包（待辦池 {type(exc).__name__}）")
    try:
        from engine_b import event_watch as ew

        out.touched = touched_in(ew.load_watches().get("watches") or [], since, now)
    except Exception as exc:  # noqa: BLE001
        out.unread.append(f"等待觸及（等待帳 {type(exc).__name__}）")
    try:
        out.rewrites, out.format_only, out.moves = narrative_changes(_load_briefs(), since, now)
    except Exception as exc:  # noqa: BLE001
        out.unread.append(f"敘事換版與候選狀態移動（敘事帳 {type(exc).__name__}）")
    return out


def _state_word(state: str | None) -> str:
    if state is None:
        return "沒有敘事"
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


def lines(add: Additions) -> list[str]:
    """短版頂端那幾行（第一個 `### ` 之前——`notifications/publisher.py` 依 `### ` 切訊息，這裡不新增標題）。"""
    def cell(name: str, n: int, sign: str = "") -> str:
        return f"{name} 未讀到" if any(u.startswith(name) for u in add.unread) else f"{name} {sign}{n}"

    head_cells = [cell("入圖包", len(add.admissions), "+"), cell("敘事換版", len(add.rewrites)),
                  cell("等待觸及", len(add.touched))]
    since_text = add.since.astimezone().strftime("%m-%d %H:%M")
    all_zero = not add.unread and not (add.admissions or add.rewrites or add.touched)
    first = (f"今天沒有新增（{since_text} 之後：入圖包、敘事換版、等待觸及都是 0）" if all_zero
             else f"今天多了什麼（{since_text} 之後）：" + "｜".join(head_cells))
    moves_cell = ("候選狀態移動 未讀到" if any(u.startswith("敘事換版") for u in add.unread)
                  else f"候選狀態移動 {len(add.moves)}")
    out = [first + f"｜{moves_cell}"]
    if add.admissions:
        out.append("-# 入圖包：" + _listing([f"[{n}] {_short(title)}" for n, title in add.admissions]))
    if add.rewrites:
        out.append("-# 敘事換版：" + _listing([f"{t}（新引 {k} 份）" for t, k in add.rewrites]))
    if add.touched:
        out.append("-# 等待觸及：" + _listing([f"{w} {_short(note, 24)}" for w, note in add.touched]))
    if add.moves:
        out.append("-# 候選狀態移動：" + _listing([f"{t} {_state_word(a)}→{_state_word(b)}" for t, a, b in add.moves]))
    notes = []
    if add.format_only:
        notes.append(f"只補格式或規則的換版 {len(add.format_only)} 檔不算進敘事換版")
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
