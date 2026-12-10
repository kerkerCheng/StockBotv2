"""engine_b/missing_layers.py — 「圖上還沒有的層」的不拆紀錄（Phase 9C Step 9C.5 讀②修正 C，2026-12-10）。

使用者 12-10 讀完 APP 每日頁：「拆層提案很多欸，要怎麼清比較好」。那一塊（`webapp/daily.py::missing_layer_block`）只會長、
不會消——某一層入圖、或點名它的線索離開停放才消。這裡補一條「不拆」的路：

- 使用者點名哪幾層不拆（一行回覆），研究 session 照他的話**追加**一列（append-only；改主意是再追加一列「撤回」，不改舊列）；
- 那一層從每日頁收起來，只留一句「已說不拆 N 層」；
- **之後又有新線索點名同一層，就列回來重問**，附上次不拆的日子與理由——每個等待都有到期，這裡的到期是新證據，不是日子（INV-2）。

不鑄 pq2（決定由使用者口頭下，這只是帳；不是系統主動提案）、不改線索狀態、不動圖、不擋任何研究。
帳住 `library/private/research/`（不進 Git；由 private backup 的 files.zip 涵蓋）。

用法：
    python -m engine_b.missing_layers decline --name "<層名>" --why "<一句理由>"   # 不拆
    python -m engine_b.missing_layers undo --name "<層名>" --why "<一句理由>"      # 撤回不拆（列回來）
    python -m engine_b.missing_layers list                                          # 每一層最後一次的決定
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DECISIONS_PATH = ROOT / "library" / "private" / "research" / "missing_layer_decisions.jsonl"
SCHEMA = "missing-layer-decision-v1"
#: 封閉字彙：不拆＝收起來（新線索點名就列回來）；撤回＝馬上列回來。
DECISIONS: tuple[str, ...] = ("不拆", "撤回")


def layer_key(name: Any) -> str:
    """同一層的鍵：去空白、不分大小寫（每日頁分組與不拆紀錄用同一支，L16）。"""
    return "".join(str(name or "").split()).casefold()


def load(path: Path = DECISIONS_PATH) -> tuple[list[dict[str, Any]], list[str]]:
    """(每一列, 讀不懂的行)。沒有檔＝([], [])；整份讀不到就 raise（呼叫端說讀不到，不當成「沒有人說過不拆」）。"""
    if not path.is_file():
        return [], []
    rows: list[dict[str, Any]] = []
    problems: list[str] = []
    for number, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not raw.strip():
            continue
        try:
            row = json.loads(raw)
        except ValueError:
            problems.append(f"第 {number} 行不是 JSON")
            continue
        if not isinstance(row, dict) or row.get("decision") not in DECISIONS or not layer_key(row.get("name")):
            problems.append(f"第 {number} 行欄位不對")
            continue
        rows.append(row)
    return rows, problems


def latest_by_key(rows: Iterable[Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    """每一層最後一次的決定（照寫入順序；append-only，後寫的蓋前寫的）。"""
    out: dict[str, dict[str, Any]] = {}
    for row in rows:
        out[layer_key(row.get("name"))] = dict(row)
    return out


def record(name: str, decision: str, why: str, *, path: Path = DECISIONS_PATH,
           now: datetime | None = None) -> dict[str, Any]:
    """追加一列。層名與理由都必填——理由指得回使用者那一句話或研究判斷（L18：標籤要指得回原始證據）。"""
    if decision not in DECISIONS:
        raise ValueError(f"decision 必須是 {DECISIONS} 之一：{decision!r}")
    if not layer_key(name):
        raise ValueError("層名不可為空")
    if not str(why or "").strip():
        raise ValueError("理由不可為空（寫使用者那一句話，或不拆的研究判斷）")
    row = {"schema": SCHEMA, "name": str(name).strip(), "key": layer_key(name), "decision": decision,
           "why": str(why).strip(), "at": (now or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat()}
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    return row


def _instant(raw: Any) -> datetime | None:
    try:
        moment = datetime.fromisoformat(str(raw))
    except (TypeError, ValueError):
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def new_since(decision: Mapping[str, Any] | None, seen: Sequence[Any]) -> int | None:
    """這一層的線索裡，有幾則是在最後一次「不拆」之後才首見的 → None＝沒有說過不拆（或最後一次是撤回），照常列。
    首見時間讀不懂的算新的（寧可多問一次）。"""
    if not decision or decision.get("decision") != "不拆":
        return None
    cut = _instant(decision.get("at"))
    if cut is None:
        return len(seen)
    count = 0
    for raw in seen:
        moment = _instant(raw)
        if moment is None or moment > cut:
            count += 1
    return count


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    for command, help_text in (("decline", "不拆（收起來；新線索點名就列回來）"), ("undo", "撤回不拆（馬上列回來）")):
        one = sub.add_parser(command, help=help_text)
        one.add_argument("--name", required=True, help="層名（照每日頁那一塊印的）")
        one.add_argument("--why", required=True, help="一句理由")
    sub.add_parser("list", help="每一層最後一次的決定")
    args = parser.parse_args(argv)
    if args.command in ("decline", "undo"):
        row = record(args.name, "不拆" if args.command == "decline" else "撤回", args.why)
        print(json.dumps(row, ensure_ascii=False))
        return 0
    rows, problems = load()
    for key, row in sorted(latest_by_key(rows).items()):
        print(f"{row['decision']}｜{row['name']}｜{str(row.get('at'))[:10]}｜{row.get('why')}")
    for problem in problems:
        print(f"⚠ {problem}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
