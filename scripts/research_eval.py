"""研究盲測封包。只在研究筆記內新增 freeze.json，不呼叫模型或研究寫入。"""
from __future__ import annotations

import argparse
from dataclasses import asdict
import hashlib
import json
import os
from pathlib import Path
import sys

NOTES = Path(__file__).resolve().parents[1] / "library/private/research_notes"
# 防止常見的整包誤拷。檔內有無舊判讀、未來消息仍須人工檢視。
REVIEW_ONLY = {"report.md", "criteria.md", "comparison.md", "verification.md",
               "freeze.json", "checks.json", "cases.md"}


def _ordinary(path: Path) -> None:
    if path.is_symlink() or getattr(path, "is_junction", lambda: False)():
        raise ValueError(f"封包不接受連結或接合點 {path.name}")


def _digest(path: Path) -> str:
    _ordinary(path)
    if not path.is_file():
        raise ValueError(f"缺少一般檔案 {path.name}")
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _inventory(folder: Path) -> dict[str, str]:
    _ordinary(folder)
    if not folder.is_dir():
        raise ValueError(f"缺少材料目錄 {folder.name}")

    def fail(error):
        raise error

    result = {}
    for root, dirs, files in os.walk(folder, onerror=fail):
        for name in dirs:
            _ordinary(Path(root) / name)
        for name in files:
            path = Path(root) / name
            result[path.relative_to(folder).as_posix()] = _digest(path)
    return result


def _freeze(case: Path) -> dict:
    packet = case / "input"
    files = _inventory(packet)
    excluded = [k for k in files if Path(k).name.lower() in REVIEW_ONLY]
    if excluded:
        raise ValueError(f"移出評測資料或舊答案 {sorted(excluded)}")
    if len(files) < 2 or "PROMPT.md" not in files:
        raise ValueError("input 需包含 PROMPT.md 與研究材料")
    criteria = case.parent / "criteria.md"
    for text in (criteria, packet / "PROMPT.md"):
        _ordinary(text)
        if not text.read_text(encoding="utf-8-sig").strip():
            raise ValueError(f"{text.name} 不得空白")
    record = {"criteria_sha256": _digest(criteria), "sha256": files}
    with (case / "freeze.json").open("x", encoding="utf-8") as stream:
        json.dump(record, stream, ensure_ascii=False, indent=2, sort_keys=True)
        stream.write("\n")
    return {"status": "frozen", "files": len(files)}


def _quotes(packet: Path, files: dict[str, str], report: Path) -> dict:
    """重用偵探核引邏輯，只用本輪清單，不能回退到今天的文件庫。"""
    from alpha.detective import verify_report
    from alpha.detective_search import index_citations
    from alpha.providers.detective import listed_files

    allowed = listed_files(packet)
    if not allowed:
        raise ValueError("偵探核引需要原包 MANIFEST.md 與准讀清單")
    sources = {}
    for relative in files:
        path = packet / relative
        if path.name not in allowed:
            continue
        if path.name in sources:
            raise ValueError(f"引文無法區分同名檔案 {path.name}")
        sources[path.name] = path

    def read_lines(name):
        if name in sources:
            return sources[name].read_text(encoding="utf-8-sig").splitlines()
        return None

    text = report.read_text(encoding="utf-8-sig")
    checks = verify_report(text, read_lines, allowed)
    return {"checked": len(checks), "index_citations": index_citations(text),
            "issues": [asdict(c) for c in checks if c.status != "ok" or not c.in_manifest]}


def _check(case: Path, copy: Path | None, report: Path | None) -> dict:
    manifest = case / "freeze.json"
    _ordinary(manifest)
    record = json.loads(manifest.read_text(encoding="utf-8-sig"))
    if not isinstance(record, dict) or not isinstance(record.get("sha256"), dict):
        raise ValueError("缺少封存清單 sha256")
    expected = record["sha256"]
    if "PROMPT.md" not in expected or len(expected) < 2:
        raise ValueError("封存清單缺少提示或材料")
    packet = copy if copy is not None else case / "input"
    actual = _inventory(packet)
    missing = sorted(expected.keys() - actual.keys())
    added = sorted(actual.keys() - expected.keys())
    changed = sorted(k for k in expected.keys() & actual.keys() if expected[k] != actual[k])
    criteria = "unrecorded"  # 舊偵探包只封存材料
    if "criteria_sha256" in record:
        path = case.parent / "criteria.md"
        criteria = "match" if path.is_file() and _digest(path) == record["criteria_sha256"] else "changed"
    status = "match" if criteria == "match" else "inputs_only"
    if missing or added or changed or criteria == "changed":
        status = "drift"
    result = {"status": status, "criteria": criteria, "files": len(actual),
              "missing": missing, "added": added, "changed": changed}
    if report is not None and status != "drift":
        result["quotes"] = _quotes(packet, actual, report)
    return result


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    freeze = commands.add_parser("freeze", help="封存這一輪的輸入與事前評法")
    check = commands.add_parser("check", help="核對封存清單，逐檔列出差異")
    for sub in (freeze, check):
        sub.add_argument("case", type=Path, help="研究筆記下的 <實驗>/<題目> 目錄")
    check.add_argument("--copy", type=Path, help="改核對另一份 input 副本")
    check.add_argument("--report", type=Path, help="另核對偵探原卷的引文，僅讀封包來源")
    args = parser.parse_args(argv)
    try:
        case = args.case.resolve(strict=True)
        root = NOTES.resolve()
        if not case.is_relative_to(root) or len(case.relative_to(root).parts) < 2:
            raise ValueError("題目目錄應在 library/private/research_notes/<實驗>/ 下")
        result = _freeze(case) if args.command == "freeze" else _check(case, args.copy, args.report)
    except (OSError, ValueError) as error:
        print(f"無法封存或核對，{error}", file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False))
    quotes = result.get("quotes")
    if quotes and (not quotes["checked"] or quotes["issues"] or quotes["index_citations"]):
        return 1
    return 0 if result["status"] in {"frozen", "match"} else 1


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    raise SystemExit(main())
