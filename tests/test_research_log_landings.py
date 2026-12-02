"""研究日誌「發現」的落點欄是封閉字彙（2026-12-02 使用者「照你說的改完」；規則住 skills/research-drain Step 6）。

事發：2026-12-02 盤點 `docs/reports/phase7/research-log.md` 116 條發現，落點寫了登記 id 的約 18 條；寫成散文承諾
（「下一段做」「下次換版補一句」「等使用者決定」）的 12 條裡確定漏了 4 條——短版 ⑤ 與四條佇列命令只數登記處，
日誌裡的承諾清掉 context 就不見了（INV-2：每個等待都必須有到期；INV-4：producer 指得出 consumer）。

規則：第五十八節起，每條發現寫成「發現｜連到哪個目標｜落在哪」，落在哪只准兩種——
①帶登記 id（研究項 lead、watch、待辦池編號、假說、ROADMAP 列、failure log 編號）；
②以三個結案字之一開頭（已改／只記／負面結果），後面不再帶承諾字。「揭露」「執行面」兩種條目不在此限。
第五十七節以前不追溯（那些由 2026-12-02 鑄的盤點 lead 逐條判）。
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOG = ROOT / "docs" / "reports" / "phase7" / "research-log.md"
FIRST_CHECKED = 58

_DIGITS = dict(zip("零一二三四五六七八九", range(10)))
# ⚠ 「ROADMAP」與「「」分開寫：tests/test_roadmap_refs.py 會把原始碼裡相連的那兩段當成 ROADMAP 列的引用。
CARRIER_RE = re.compile(r"lead_[0-9a-f]{8,}|ew_\d{3,}|\[\d{3,4}\]|hy_\d{4}|failure log ?#\d+|" + "ROADMAP" + "「")
TERMINAL = ("已改", "只記", "負面結果")
PROMISE_RE = re.compile(r"下一段|下一版|下一輪|下次|待查|之後再|之後補|以後再|等使用者|等你|要不要|再查|再看|再排|先記一次")
EXEMPT_PREFIXES = ("揭露", "執行面")


def cn_number(text: str) -> int | None:
    """「五十八」→ 58、「十七」→ 17、「一百零三」→ 103；不是中文數字回 None。"""
    if not text or any(ch not in _DIGITS and ch not in "十百" for ch in text):
        return None
    total, current = 0, 0
    for ch in text:
        if ch in _DIGITS:
            current = _DIGITS[ch]
        else:
            total += (current or 1) * (10 if ch == "十" else 100)
            current = 0
    return total + current


def sections(text: str) -> list[tuple[int, str]]:
    """`## 五十八、…` 起頭的每一節 → (節號, 全文)；標題不是中文節號的略過。"""
    out: list[tuple[int, str]] = []
    for chunk in re.split(r"(?m)^## ", text)[1:]:
        number = cn_number(chunk.split("、", 1)[0].strip())
        if number is not None:
            out.append((number, chunk))
    return out


def findings(section: str) -> list[str]:
    """「**發現**」那一區的每一條（「- 」起頭；兩格縮排的續行接回同一條）。"""
    head = re.search(r"(?m)^\*\*發現\*\*.*$", section)
    if not head:
        return []
    block = section[head.end():]
    end = re.search(r"(?m)^\*\*(?!發現)", block)
    block = block[: end.start()] if end else block
    entries: list[str] = []
    for line in block.splitlines():
        if line.startswith("- "):
            entries.append(line[2:].strip())
        elif entries and line.startswith("  ") and line.strip():
            entries[-1] += line.strip()
    return entries


def landing_problem(entry: str) -> str | None:
    """這一條的落點哪裡不合規；合規回 None。"""
    if entry.lstrip("*").strip().startswith(EXEMPT_PREFIXES):
        return None
    if "｜" not in entry:
        return "沒有落點欄（寫成「發現｜連到哪個目標｜落在哪」）"
    landing = entry.rsplit("｜", 1)[1].strip()
    if CARRIER_RE.search(landing):
        return None
    if landing.startswith(TERMINAL):
        promise = PROMISE_RE.search(landing)
        return f"結案字後面還有承諾字「{promise.group(0)}」——要做的先登記，落點寫 id" if promise else None
    return "落點不是登記 id，也不是以已改／只記／負面結果開頭"


def violations(text: str, first: int = FIRST_CHECKED) -> list[str]:
    out: list[str] = []
    for number, chunk in sections(text):
        if number < first:
            continue
        for entry in findings(chunk):
            problem = landing_problem(entry)
            if problem:
                out.append(f"第 {number} 節：{entry[:60]}… → {problem}")
    return out


def test_parser_reads_the_real_log() -> None:
    """解析器真的讀得到這份日誌（格式改了不得靜默變成 0 條、測試照綠——L13）。"""
    parsed = dict(sections(LOG.read_text(encoding="utf-8")))
    assert len(parsed) >= 57 and max(parsed) >= 57, f"只解析到 {len(parsed)} 節"
    assert len(findings(parsed[57])) >= 5, "第五十七節的發現區應該讀得到至少 5 條"


def test_landings_from_section_58_are_registered_or_closed() -> None:
    problems = violations(LOG.read_text(encoding="utf-8"))
    assert not problems, "研究日誌的落點欄要寫登記 id 或結案字（skills/research-drain Step 6）：\n" + "\n".join(problems)


_HEAD = "## {n}、2026-12-03 上午：research-drain\n\n**做了什麼**：略。\n\n**發現**（連到哪個目標｜落在哪）：\n"
_TAIL = "\n**本段候選狀態移動 0／鑄 ra_admission 0。**\n"


def _log(n: str, *entries: str) -> str:
    return _HEAD.format(n=n) + "".join(f"- {e}\n" for e in entries) + _TAIL


def test_prose_promise_is_rejected() -> None:
    text = _log("五十八", "芯碁第三季說明會是 12-01｜它的最新一場法說｜下一段 drain 讀 12-01 的紀錄、換掉這一句。")
    assert len(violations(text)) == 1


def test_missing_landing_column_is_rejected() -> None:
    assert len(violations(_log("五十八", "沒有任何分隔的一條發現"))) == 1


def test_terminal_word_followed_by_promise_is_rejected() -> None:
    assert len(violations(_log("五十八", "某個發現｜某個目標｜只記，下次換版補一句。"))) == 1


def test_registered_ids_and_terminal_words_pass() -> None:
    text = _log(
        "五十九",
        "AEHR 營收來源那一層不在圖上｜押的那一層｜已鑄 lead_4cc4faadd766791b5c065d34db983811。",
        "錨點格恆亮｜L14｜寫進 " + "ROADMAP" + "「某一列」。",
        "要不要找更快的反證來源｜出場只認反證｜鑄 [1000] 給使用者。",
        "FCC 正式文本｜等事件｜登記 ew_4012（date，2027-01-15）。",
        "某個案例第一次出現｜系統缺點｜failure log #170（案例 1）。",
        "一句措辭錯了｜敘事事實率｜已改：換版 ib_0123456789abcdef。",
        "查了源杰的港交所文件｜InP 基板層的買方｜負面結果，加碼條件照舊等。",
        "**券商首頁固定印價格**｜量測乾淨度｜只記：報告首頁沒有遮的讀法。",
        "揭露：本段看過 AXTI 的收盤價。",
        "執行面：背景批次與前景 annotate 撞檔。",
    )
    assert violations(text) == []


def test_sections_before_58_are_not_checked() -> None:
    text = _log("五十七", "舊寫法｜某個目標｜記在這裡待查。")
    assert violations(text) == []
    assert len(violations(text, first=1)) == 1


def test_cn_number() -> None:
    assert [cn_number(s) for s in ("五十八", "十七", "二十", "一百零三", "九十九")] == [58, 17, 20, 103, 99]
    assert cn_number("附錄") is None and cn_number("") is None
