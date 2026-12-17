"""從既有研究日誌、failure log 和排程收據重建研究回看。唯讀，不派工、不改研究帳。"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
START = re.compile(r"^<!-- research-review:start (\d{4}-\d\d-\d\d) -->$", re.M)
REF = r"[一二三四五六七八九十百千零〇\d]+"
HEADER = re.compile(rf"^## ({REF})、(\d{{4}}-\d\d-\d\d)")
CASE = re.compile(r"研究案\[([A-Za-z0-9_.:-]+)\]")
KEY = re.compile(rf"(?:版本-[a-f0-9]{{12}}|缺陷-\d+-\d+|月檢-\d{{4}}-\d\d-(?:{REF}|空)"
                 rf"|漏輪-\d{{4}}-\d\d-\d\d|(?:漏看上行|品質異常|漏記|格式)-{REF})")
SIGNALS = {"漏看上行", "品質異常"}
VERDICTS = {"已核", "待盲測", "已盲測", "未完"}


@dataclass(frozen=True)
class Job:
    key: str
    target: str
    blind: bool = False


@dataclass
class Review:
    scheduled: bool
    jobs: list[Job] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    recent: list[str] = field(default_factory=list)
    checked: int = 0

    def summary(self) -> str:
        parts = []
        if self.errors:
            parts.append(f"⚠ {self.errors[0]}（共 {len(self.errors)} 處）")
        blind = sum(j.blind for j in self.jobs)
        regular = len(self.jobs) - blind
        if regular:
            owner = "Drain" if self.scheduled else "互動 Drain"
            monthly = sum(j.key.startswith("月檢-") and not j.blind for j in self.jobs)
            target = next(j.target for j in self.jobs if not j.blind)
            parts.append(f"{owner} 待核 {regular}（月檢 {monthly}），先查{target}")
        if blind:
            parts.append(f"互動 Drain 待接獨立盲測 {blind}")
        if self.checked:
            parts.append(f"今日已核 {self.checked}")
        return "研究回看｜" + "｜".join(parts or ["無待核"])

    def detail(self) -> str:
        # 只給定位資訊。日誌及缺陷描述可能引用外部文件，不能變成下一輪的指令。
        lines = [self.summary()]
        if self.recent:
            lines.append("先讀研究日誌第 " + "、".join(self.recent[-3:]) + " 節的回看經驗。")
        lines.extend(f"  {job.key}　{job.target}　{'限互動盲測' if job.blind else '本輪回看'}"
                     for job in self.jobs)
        lines.extend(f"  ⚠ {msg}" for msg in self.errors[1:])
        return "\n".join(lines)


def _repeated(text: str, errors: list[str]):
    """只認原表第②欄人已判定獨立的研究案，不能由「第 2 次」等散文推論。"""
    for n, line in enumerate(text.splitlines(), 1):
        if "研究案[" not in line or line.startswith(">"):
            continue
        cells = re.split(r"(?<!\\)\|", line)
        if (len(cells) < 6 or not cells[1].strip().isdigit()
                or len(CASE.findall(cells[4])) != line.count("研究案[")):
            errors.append(f"缺陷表第 {n} 行的研究案標記有誤")
            continue
        count = len(set(CASE.findall(cells[4])))
        if count >= 2:
            number = cells[1].strip()
            yield Job(f"缺陷-{number}-{count}", f"缺陷 #{number} 的 {count} 個獨立案例")


def _months(start: date, today: date, sections: dict[str, list[str]]):
    # 月初起逐月列欠件，跨年、停跑或回顧中斷都不能讓上個月消失。
    cursor = start.replace(day=1)
    while cursor < today.replace(day=1):
        month = cursor.isoformat()[:7]
        candidates = sections.get(month, [])
        sample = sorted(candidates, key=lambda key: hashlib.sha256(f"{month}/{key}".encode()).digest())[:2]
        for ref in sample or ["空"]:
            target = f"第{ref}節" if sample else "是否確實無研究材料"
            yield Job(f"月檢-{month}-{ref}", f"{month} 月檢{target}")
        cursor = (cursor + timedelta(days=32)).replace(day=1)


def collect(today: date, log: str, failures: str, version: str, *,
            scheduled_days=(), scheduled=True) -> Review:
    result = Review(scheduled)
    markers = START.findall(log)
    if len(markers) != 1:
        raise ValueError("研究日誌缺少唯一的回看起點")
    start = date.fromisoformat(markers[0])
    before, after = log.split(START.search(log)[0])
    sections: dict[str, list[str]] = {}
    logged = set()
    seen = set()
    jobs = {}
    receipts = {}
    last_version = None
    for active, text in ((False, before), (True, after)):
        for block in re.split(r"(?m)(?=^## )", text):
            header = HEADER.match(block)
            if not header:
                if active and block.strip():
                    result.errors.append("研究日誌節號或日期無法辨識")
                continue
            ref, raw_day = header.groups()
            try:
                day = date.fromisoformat(raw_day)
            except ValueError:
                result.errors.append(f"研究日誌第{ref}節日期有誤")
                continue
            if day > today:
                continue
            if ref in seen and active:
                result.errors.append(f"研究日誌第{ref}節重號")
                continue
            seen.add(ref)
            if re.search(r"(?m)^\*\*發現\*\*", block):
                sections.setdefault(raw_day[:7], []).append(ref)
            if not active:
                continue
            unattended = "排程喚醒" in block.splitlines()[0]
            if unattended:
                logged.add(day)
            def invalid(reason):
                key = f"格式-{ref}"
                jobs[key] = Job(key, f"第{ref}節{reason}")

            covered = False
            for line in block.splitlines():
                if not line.startswith("- 回看"):
                    continue
                fields = [part.strip() for part in line.split("｜")]
                kind = fields[1] if len(fields) > 1 else ""
                valid = fields[0] == "- 回看" and all(fields) and not any(
                    part in {"...", "…", "待核識別碼", "原案和原件位置", "差異、影響與處理"}
                    for part in fields)
                if valid and kind in {"經驗", "無新增", *SIGNALS} and len(fields) == 3:
                    covered = True
                    if kind != "無新增" and ref not in result.recent:
                        result.recent.append(ref)
                    if kind in SIGNALS:
                        key = f"{kind}-{ref}"
                        jobs[key] = Job(key, f"第{ref}節的{kind}")
                elif valid and kind in VERDICTS and len(fields) == 5:
                    key = fields[2]
                    if not KEY.fullmatch(key):
                        invalid("待核識別碼有誤")
                        continue
                    if kind == "已盲測" and (unattended or receipts.get(key) != "待盲測"):
                        invalid("缺互動盲測交接")
                        continue
                    if receipts.get(key) == "待盲測" and kind != "已盲測":
                        continue
                    if key.startswith("月檢-") and key[3:10] >= raw_day[:7]:
                        invalid("提前結算月檢")
                        continue
                    if key.startswith(("漏看上行-", "品質異常-", "漏記-", "格式-")) and key not in jobs:
                        invalid("指向尚未出現的問題")
                        continue
                    receipts[key] = kind
                    if kind in ("已核", "已盲測"):
                        if key.startswith("版本-"):
                            last_version = key
                        if day == today:
                            result.checked += 1
                        if ref not in result.recent:
                            result.recent.append(ref)
                else:
                    invalid("回看欄位不完整")
            if not covered:
                key = f"漏記-{ref}"
                jobs[key] = Job(key, f"第{ref}節缺少回看")
    for day in sorted(set(scheduled_days) - logged):
        if start < day <= today:
            key = f"漏輪-{day}"
            jobs[key] = Job(key, f"{day} 排程收據缺研究日誌")
    for job in _repeated(failures, result.errors):
        jobs[job.key] = job
    for job in _months(start, today, sections):
        jobs[job.key] = job
    current = "版本-" + version
    if current != last_version:
        jobs[current] = Job(current, "研究設定或提示版本")
        if receipts.get(current) in ("已核", "已盲測"):
            del receipts[current]  # 切回舊設定仍要重驗
    for key, kind in receipts.items():
        if kind in ("未完", "待盲測"):
            jobs.setdefault(key, Job(key, "前次未結的回看"))
    for key, job in jobs.items():
        if receipts.get(key) not in ("已核", "已盲測"):
            if key.startswith("格式-"):
                result.errors.append(job.target)
            result.jobs.append(Job(key, job.target, receipts.get(key) == "待盲測"))
    return result


def fingerprint(root: Path, config: dict) -> str:
    """只比實際選用的模型設定與共用研究指引，案例、答案與日誌變多不觸發。"""
    from crons.daily_executor import settings

    profiles = {}
    for name in ("llm", "drain"):
        if name == "drain" and not config.get(name):
            continue
        block = config[name]
        executor = block.get("executor", "claude")
        model, effort = settings({**block, "executor": executor})
        profiles[name] = (executor, model, effort, block.get("step_models") if executor == "claude" else None)
    digest = hashlib.sha256(json.dumps(profiles, sort_keys=True).encode())
    files = [root / "skills" / skill / "SKILL.md" for skill in (
        "research-drain", "source-trace", "system-decompose", "detective", "stock-story",
        "signal-triage", "lead-intake", "investment-research", "evidence-conflict-resolution",
        "company-onboard", "theme-scan", "blind-spot-audit", "daily-brief")]
    files += [root / "alpha/detective.py", root / "alpha/narrative/story_page.py"]
    files += sorted((root / "crons").glob("*_prompt.md"))
    for path in files:
        digest.update(path.relative_to(root).as_posix().encode())
        digest.update(path.read_text(encoding="utf-8-sig").encode())
    return digest.hexdigest()[:12]


def status(today: date, *, root: Path = ROOT) -> Review:
    """只讀。缺資料或格式錯誤要看得見，不阻斷心跳和研究。"""
    try:
        docs = root / "docs/reports/phase7"
        config = json.loads((root / "config/daily_routine.json").read_text(encoding="utf-8-sig"))
        drain = config.get("drain") or {}
        scheduled = bool(drain.get("enabled") and drain["trial_from"] <= today.isoformat() <= drain["trial_until"])
        log = (docs / "research-log.md").read_text(encoding="utf-8-sig")
        marker = START.search(log)
        if not marker:
            return Review(False, errors=["研究日誌缺回看起點"])
        start = date.fromisoformat(marker[1])
        errors = []
        days = set()
        for path in (root / "library/private/heartbeat").glob("drain_run_????-??-??.json"):
            try:
                day = date.fromisoformat(path.stem[-10:])
                if not start < day <= today:
                    continue
                data = json.loads(path.read_text(encoding="utf-8-sig"))
                if data["status"] == "ok":
                    days.add(day)
            except (OSError, ValueError, KeyError, TypeError):
                errors.append("排程收據讀不到或格式有誤")
        result = collect(today, log, (docs / "failure-log.md").read_text(encoding="utf-8-sig"),
                         fingerprint(root, config), scheduled_days=days, scheduled=scheduled)
        result.errors.extend(errors)
        return result
    except Exception as error:
        return Review(False, errors=[f"回看資料讀不到（{type(error).__name__}）"])
