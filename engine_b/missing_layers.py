"""engine_b/missing_layers.py — 「圖上還沒有的層」的不拆紀錄（Phase 9C Step 9C.5 讀②修正 C，2026-12-10）。

使用者 12-10 讀完 APP 每日頁：「拆層提案很多欸，要怎麼清比較好」。那一塊（`webapp/daily.py::missing_layer_block`）只會長、
不會消——某一層入圖、或點名它的線索離開停放才消。這裡補一條「不拆」的路：

- 使用者點名哪幾層不拆（一行回覆），研究 session 照他的話**追加**一列（append-only；改主意是再追加一列「撤回」，不改舊列）；
- 那一層從每日頁收起來，只留一句「已說不拆 N 層」；
- **之後又有新線索點名同一層，就列回來重問**，附上次不拆的日子與理由——每個等待都有到期，這裡的到期是新證據，不是日子（INV-2）。

同日第二條路「拆」（使用者：「第一堆直接先排拆吧 2，3先不用」）：照 `skills/system-decompose` Step 5，替那一層登記一則研究題
（「誰供應這一層、幾家能做、換掉要多久」，`engine_b.cli register --source decompose:…`＋`triage --go`）進 pq1，再在這裡記一列
「拆」並**指回那幾則研究題**（`leads`，L18：標籤指得回原始證據）。那一層從「等你說」移到「已排研究」；研究題由 drain 做，
層入圖、點名它的停放線索被重新處置後，它自然從每日頁消失。

不鑄 pq2（決定由使用者口頭下，這只是帳；不是系統主動提案）、不改線索狀態、不動圖、不擋任何研究。
帳住 `library/private/research/`（不進 Git；由 private backup 的 files.zip 涵蓋）。
每日頁（`webapp/daily.py::missing_layer_block`）與短版 ③（`crons/daily_brief.py`）讀同一支 `parked_groups`／`standing`（L16）。

用法：
    python -m engine_b.missing_layers decline --name "<層名>" --why "<一句理由>"   # 不拆
    python -m engine_b.missing_layers split --name "<層名>" --why "<一句理由>" --lead <研究題 lead_id> [--lead …]   # 拆（已排研究）
    python -m engine_b.missing_layers undo --name "<層名>" --why "<一句理由>"      # 撤回（回到等你說）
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
#: 封閉字彙：不拆＝收起來（新線索點名就列回來）；拆＝已排研究（必附研究題 lead）；撤回＝回到等你說。
DECISIONS: tuple[str, ...] = ("不拆", "撤回", "拆")
#: 一層現在的處境（每日頁與短版 ③ 同一份）：等你說／說過不拆但之後有新線索（重問）／說過不拆／已排研究。
STANDINGS: tuple[str, ...] = ("ask", "reask", "declined", "queued")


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
        if row.get("decision") == "拆" and not _lead_ids(row.get("leads")):
            problems.append(f"第 {number} 行是「拆」卻沒指回研究題")
            continue
        rows.append(row)
    return rows, problems


def _lead_ids(raw: Any) -> list[str]:
    if not isinstance(raw, (list, tuple)):
        return []
    return [str(x).strip() for x in raw if str(x or "").strip()]


def latest_by_key(rows: Iterable[Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    """每一層最後一次的決定（照寫入順序；append-only，後寫的蓋前寫的）。"""
    out: dict[str, dict[str, Any]] = {}
    for row in rows:
        out[layer_key(row.get("name"))] = dict(row)
    return out


def record(name: str, decision: str, why: str, *, path: Path = DECISIONS_PATH,
           now: datetime | None = None, leads: Sequence[str] | None = None) -> dict[str, Any]:
    """追加一列。層名與理由都必填——理由指得回使用者那一句話或研究判斷（L18：標籤要指得回原始證據）。
    「拆」另必附研究題的 lead_id（`leads`）：沒登記研究題就記「拆」＝說排了其實沒排（L13）。"""
    if decision not in DECISIONS:
        raise ValueError(f"decision 必須是 {DECISIONS} 之一：{decision!r}")
    if not layer_key(name):
        raise ValueError("層名不可為空")
    if not str(why or "").strip():
        raise ValueError("理由不可為空（寫使用者那一句話，或不拆的研究判斷）")
    ids = _lead_ids(leads)
    if decision == "拆" and not ids:
        raise ValueError("「拆」必須指回研究題（--lead <lead_id>）：先 engine_b.cli register＋triage --go 登記")
    if decision != "拆" and ids:
        raise ValueError("只有「拆」帶研究題")
    row = {"schema": SCHEMA, "name": str(name).strip(), "key": layer_key(name), "decision": decision,
           "why": str(why).strip(), "at": (now or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat()}
    if ids:
        row["leads"] = ids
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


def parked_groups(leads: Mapping[str, Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    """仍在停放（`status == parked`）、登記了 `missing_layer_name` 的線索照層分組（空白與大小寫不分）→
    `{鍵: {"name", "parents", "rows": [(首見日, lead_id, lead), …]}}`，每組的 rows 新的先。每日頁與短版 ③ 同一支（L16）。"""
    buckets: dict[str, dict[str, Any]] = {}
    for lead_id, lead in leads.items():
        refs = lead.get("refs") or {}
        name = str(refs.get("missing_layer_name") or "").strip()
        if lead.get("status") != "parked" or not name:
            continue
        group = buckets.setdefault(layer_key(name), {"name": name, "parents": [], "rows": []})
        parent = str(refs.get("missing_layer_parent") or "").strip()
        if parent and parent not in group["parents"]:
            group["parents"].append(parent)
        group["rows"].append((str(lead.get("first_seen") or "")[:10], str(lead_id), lead))
    for group in buckets.values():
        group["rows"].sort(key=lambda r: (r[0], r[1]), reverse=True)
    return buckets


def standing(decision: Mapping[str, Any] | None, rows: Sequence[tuple[str, str, Mapping[str, Any]]]
             ) -> tuple[str, int | None]:
    """一層現在的處境 →（`STANDINGS` 之一, 說過不拆之後新來幾則）。沒說過或撤回＝ask；拆＝queued（新線索只是多一份
    研究材料，不重問）；不拆而之後沒有新線索＝declined、有＝reask。"""
    kind = (decision or {}).get("decision")
    if kind == "拆":
        return "queued", None
    fresh = new_since(decision, [r[2].get("first_seen") for r in rows])
    if fresh is None:
        return "ask", None
    return ("declined", 0) if fresh == 0 else ("reask", fresh)


def awaiting(leads: Mapping[str, Mapping[str, Any]], decisions: Mapping[str, Mapping[str, Any]] | None
             ) -> list[dict[str, Any]]:
    """等你說拆不拆的層（ask 與 reask）→ `[{"name", "count", "latest", "reask": 新來幾則或 None}]`，最新的先。
    `decisions` 為 None（帳讀不到）＝每一層都當沒說過——寧可多問，不當成說過（INV-3）。"""
    out = []
    for key, group in parked_groups(leads).items():
        kind, fresh = standing((decisions or {}).get(key), group["rows"])
        if kind in ("ask", "reask"):
            out.append({"name": group["name"], "count": len(group["rows"]), "latest": group["rows"][0][0] or None,
                        "reask": fresh if kind == "reask" else None})
    out.sort(key=lambda g: (g["latest"] or "", g["name"]), reverse=True)
    return out


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    commands = {"decline": ("不拆", "不拆（收起來；新線索點名就列回來）"),
                "split": ("拆", "拆（已排研究；必附研究題 --lead）"),
                "undo": ("撤回", "撤回（回到等你說）")}
    for command, (_decision, help_text) in commands.items():
        one = sub.add_parser(command, help=help_text)
        one.add_argument("--name", required=True, help="層名（照每日頁那一塊印的）")
        one.add_argument("--why", required=True, help="一句理由")
        if command == "split":
            one.add_argument("--lead", action="append", required=True, help="研究題的 lead_id（可重複）")
    sub.add_parser("list", help="每一層最後一次的決定")
    args = parser.parse_args(argv)
    if args.command == "split":
        from engine_b import leads as leads_mod

        known = leads_mod.load().get("leads") or {}
        unknown = [x for x in args.lead if x not in known]
        if unknown:
            print(f"錯誤：lead 登記裡沒有 {', '.join(unknown)}——先 register＋triage --go 再記「拆」", file=sys.stderr)
            return 2
    if args.command in commands:
        try:
            row = record(args.name, commands[args.command][0], args.why, path=DECISIONS_PATH,
                         leads=getattr(args, "lead", None))
        except ValueError as exc:
            print(f"錯誤：{exc}", file=sys.stderr)
            return 2
        print(json.dumps(row, ensure_ascii=False))
        return 0
    rows, problems = load(DECISIONS_PATH)
    for key, row in sorted(latest_by_key(rows).items()):
        tail = f"｜研究題 {', '.join(x[:13] for x in row.get('leads') or [])}" if row.get("leads") else ""
        print(f"{row['decision']}｜{row['name']}｜{str(row.get('at'))[:10]}｜{row.get('why')}{tail}")
    for problem in problems:
        print(f"⚠ {problem}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
