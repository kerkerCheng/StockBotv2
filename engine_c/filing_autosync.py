"""daily ②c：財報過了法定期限、庫裡還沒有那一期時自動補（2026-12-15 使用者「Ok go」）。

三個來源：台股季報股數（`tw_share_capital`）、日本（`edinet_history`）、韓國（`dart_history`）。判「落後」住各自的模組
（`tw_share_capital.lagging`、`filing_freshness` 的 `lagging_due`——與心跳那幾行同一支，L16），這裡只決定今天要不要補、
補完記一筆。事發：三個入口原本只准互動跑，「落後」只印在完整心跳段 1；11-15～12-15 日本 12 檔、韓國 7 檔、台股 1 季
落後一個月沒人跑（「漏抓補得回來」對資料成立，對用它的三條線卡不成立）。

要不要補（每個來源各自判）：
- 沒有落後的檔 → 不連網；
- 有落後、而且其中有一期的期限在「上一次補」當天或之後（＝過了期限還沒為它補過）→ 補；
- 都補過了仍落後（對方還沒交，例：6594.T 年報 9-30 才交）→ 每 `RECHECK_DAYS` 天重查一次，其餘日子只記「仍落後、哪天再查」。
「上一次補」＝本檔自己的紀錄與模組最近一輪正式寫入（互動跑的也算）取較晚。

補的範圍是那個來源的整份名冊，不只落後的那幾檔：日本按日期掃書類一覧、台股一次抓全市場，多一檔幾乎不多花；
而且模組的「上一輪報告」是整份名冊的（心跳印的拒寫數、「只出單體財報」都讀它），只跑幾檔會把其他檔的紀錄蓋掉。

只走各模組的 sync（日韓：CLI `--sync`；台股：`sync_latest`）——不回補、不整檔重建、不全部重抓。寫入身分照 daily
子行程的 `STOCKBOT_WRITER_OWNER=scheduled`；排程 drain 的身分在這裡與日韓模組各擋一次（sandbox review 只放行 daily）。
錯誤訊息先遮掉兩把 key 再印（`fetchers.edinet.redact`／`fetchers.opendart.redact`）。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

STATE_PATH = ROOT / "library" / "private" / "engine_c" / "filing_autosync.json"
#: 補過仍落後（對方還沒交）時多久重查一次。
RECHECK_DAYS = 7
LABELS: Mapping[str, str] = {"tw": "台股季報股數", "jp": "日本", "kr": "韓國"}


@dataclass(frozen=True)
class Source:
    key: str
    #: () -> [{"ticker", "period", "due"}]：已過法定期限、庫裡還沒有那一期的檔（零網路）
    lagging: Callable[[], list[Mapping[str, str]]]
    #: () -> 模組自己最近一輪正式寫入的日期（台股沒有這份紀錄＝None）
    module_last: Callable[[], date | None]
    #: () -> (成功與否, 一句摘要)；只走 sync
    sync: Callable[[], tuple[bool, str]]


def decide(lagging: Sequence[Mapping[str, str]], last: date | None, today: date) -> tuple[bool, str]:
    """(要不要補, 一句原因)。純函式。"""
    if not lagging:
        return False, "沒有落後"
    names = "、".join(str(x["ticker"]) for x in lagging[:8]) + ("…" if len(lagging) > 8 else "")
    if last is None:
        return True, f"落後 {len(lagging)} 檔（{names}），還沒補過"
    fresh = [x for x in lagging if date.fromisoformat(str(x["due"])) >= last]
    if fresh:
        return True, f"落後 {len(lagging)} 檔（{names}），其中 {len(fresh)} 檔過了期限還沒補過"
    again = last + timedelta(days=RECHECK_DAYS)
    if today >= again:
        return True, f"仍落後 {len(lagging)} 檔（{names}），{RECHECK_DAYS} 天重查"
    return False, f"仍落後 {len(lagging)} 檔（{names}）：{last} 補過、對方還沒交，{again} 再查"


def _local_date(stamp: Any) -> date | None:
    try:
        return datetime.fromisoformat(str(stamp)).astimezone().date()
    except (TypeError, ValueError):
        return None


def load_state(path: Path = STATE_PATH) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _redact(text: Any) -> str:
    from fetchers import edinet, opendart

    out = str(text)
    out = edinet.redact(out, (os.environ.get("EDINET_API_KEY") or "").strip() or None)
    return opendart.redact(out, (os.environ.get("OPENDART_API_KEY") or "").strip() or None)


def default_sources(today: date) -> list[Source]:
    from engine_c import dart_history, edinet_history, tw_share_capital
    from engine_c.db import get_conn
    from engine_c.monthly_revenue import registry_taiwan_tickers

    def freshness(module, universe) -> list[Mapping[str, str]]:
        conn = get_conn()
        try:
            return module.filing_freshness(conn, universe(), today=today)["lagging_due"]
        finally:
            conn.close()

    def tw_lagging() -> list[Mapping[str, str]]:
        conn = get_conn()
        try:
            return tw_share_capital.lagging(conn, registry_taiwan_tickers(), today=today)
        finally:
            conn.close()

    def tw_sync() -> tuple[bool, str]:
        conn = get_conn()
        try:
            report = tw_share_capital.sync_latest(conn, today=today)
        finally:
            conn.close()
        failed = report.get("failed") or []
        missing = sorted({t for q in report.get("quarters") or () for t in q.get("missing") or ()})
        return (not failed, f"寫入 {report.get('written', 0)} 筆｜看到 {report.get('seen', 0)}"
                + (f"｜失敗 {len(failed)} 次" if failed else "") + (f"｜表上沒有 {'、'.join(missing)}" if missing else ""))

    def cli_sync(module, name: str) -> Callable[[], tuple[bool, str]]:
        def run() -> tuple[bool, str]:
            code = module.main(["--sync"])
            return code == 0, f"{name} --sync exit {code}"
        return run

    def module_last(module) -> Callable[[], date | None]:
        return lambda: _local_date((module.last_run_summary() or {}).get("generated_at"))

    return [Source("tw", tw_lagging, lambda: None, tw_sync),
            Source("jp", lambda: freshness(edinet_history, edinet_history.jp_universe), module_last(edinet_history),
                   cli_sync(edinet_history, "edinet_history")),
            Source("kr", lambda: freshness(dart_history, dart_history.kr_universe), module_last(dart_history),
                   cli_sync(dart_history, "dart_history"))]


def run(today: date, *, sources: Sequence[Source], state_path: Path = STATE_PATH,
        dry_run: bool = False) -> dict[str, Any]:
    """逐來源判、要補的補；一個來源出錯不帶走其他來源。回傳每個來源一格的摘要。"""
    state = load_state(state_path)
    out: dict[str, Any] = {"date": today.isoformat(), "dry_run": dry_run, "sources": {}}
    for src in sources:
        row: dict[str, Any] = {"label": LABELS.get(src.key, src.key)}
        try:
            lagging = list(src.lagging())
            ours = _local_date((state.get(src.key) or {}).get("attempted"))
            theirs = src.module_last()
            last = max((d for d in (ours, theirs) if d is not None), default=None)
            go, why = decide(lagging, last, today)
            row.update(lagging=len(lagging), last=last.isoformat() if last else None, ran=go and not dry_run, why=why)
            if go and not dry_run:
                ok, summary = src.sync()
                row.update(outcome="ok" if ok else "failed", summary=_redact(summary))
                state[src.key] = {"attempted": datetime.now().astimezone().isoformat(timespec="seconds"),
                                  "outcome": row["outcome"], "why": why}
            else:
                row["outcome"] = "would_sync" if go else "skipped"
        except Exception as exc:  # noqa: BLE001 — 一個來源壞掉只算它自己
            row.update(outcome="error", error=_redact(f"{type(exc).__name__}: {exc}")[:300])
            if not dry_run:
                state[src.key] = {"attempted": datetime.now().astimezone().isoformat(timespec="seconds"),
                                  "outcome": "error"}
        out["sources"][src.key] = row
    if not dry_run:
        state_path.parent.mkdir(parents=True, exist_ok=True)
        state_path.write_text(json.dumps(state, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return out


def render(result: Mapping[str, Any]) -> str:
    parts = []
    for row in result["sources"].values():
        text = f"{row['label']}：{row.get('why') or row.get('error')}"
        if row.get("outcome") in ("ok", "failed"):
            text += f" → {'補了' if row['outcome'] == 'ok' else '補失敗'}（{row.get('summary')}）"
        elif row.get("outcome") == "would_sync":
            text += " → 會補（乾跑）"
        elif row.get("outcome") == "error":
            text += " → 出錯"
        parts.append(text)
    return "財報落後自動補｜" + "｜".join(parts)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m engine_c.filing_autosync",
                                     description="財報過了法定期限、庫裡還沒有那一期時自動補（daily ②c）")
    parser.add_argument("--dry-run", action="store_true", help="只判要不要補、不連網、不寫紀錄")
    args = parser.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")
    if not args.dry_run:
        from engine_b.writer_lock import INTERACTIVE_OWNER, SCHEDULED_OWNER, WriterOwnerRefused, env_owner

        try:
            env_owner((INTERACTIVE_OWNER, SCHEDULED_OWNER))
        except WriterOwnerRefused as exc:
            print(f"filing_autosync：{exc}", file=sys.stderr)
            return 2
    today = datetime.now().astimezone().date()
    result = run(today, sources=default_sources(today), dry_run=args.dry_run)
    print(render(result))
    print(json.dumps(result, ensure_ascii=False))
    return 1 if any(r.get("outcome") in ("failed", "error") for r in result["sources"].values()) else 0


if __name__ == "__main__":
    raise SystemExit(main())
