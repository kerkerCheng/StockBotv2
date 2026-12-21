"""個股頁只複製一次閱讀請求。研究判斷留在互動對話。"""
from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]
SOURCE = (ROOT / "webapp" / "static" / "app.js").read_text(encoding="utf-8")


def _function(name: str) -> str:
    return SOURCE.split(f"function {name}(", 1)[1].split("\nfunction ", 1)[0]


def test_single_reading_request_only_uses_existing_payload():
    detail = _function("renderDetail")
    assert detail.count("reviewButton(payload)") == 1
    assert "readingDates(payload)" in detail
    for old in ("askClaudeButton", "deepDiveButton", "reading-more", "複製看前簡報指令"):
        assert old not in SOURCE
    assert "Codex 或 Claude Code" in _function("reviewButton")
    prompt = _function("reviewPrompt")
    for text in ("我要看這檔", "自行判斷", "不改候選狀態", "不入圖", "不改 thesis",
                 "不寫資本決定", "不下單", "不使用付費來源"):
        assert text in prompt
    for term in ("研究備註", "重看條件和期限", "回讀個股頁", "未寫入", "等我確認"):
        assert term in prompt
    for name in ("reviewButton", "reviewPrompt", "readingDates"):
        for forbidden in ("fetch(", "api(", "XMLHttpRequest", "generated_at"):
            assert forbidden not in _function(name)
    skill = "skills/stock-story/SKILL.md"
    assert skill in prompt and "## 我要看這檔" in (ROOT / skill).read_text(encoding="utf-8")
    assert "不改關注設定" in prompt and "補到的舊原件" in prompt
    assert "並列入核心" not in SOURCE
    assert "均不改關注" in (ROOT / skill).read_text(encoding="utf-8")


def test_daily_and_story_share_reading_intent():
    daily = (ROOT / "skills/daily-brief/SKILL.md").read_text(encoding="utf8")
    story = (ROOT / "skills/stock-story/SKILL.md").read_text(encoding="utf8")
    assert "加查並列核心" not in daily and "只作加查，不改關注" in daily
    assert "均不改關注" in story and "語意不明維持原設定" in story
    assert "不改關注設定" in _function("reviewPrompt")


def test_only_marked_chapters_are_moved_after_the_hero():
    fold = _function("foldChapters")
    assert fold.index("hero.after(...article.querySelectorAll(':scope > section.read-first'))") < fold.index("section.before(chapter)")
    assert "cloneNode" not in fold and "innerHTML" not in fold
    assert "共識淨利率" in _function("priceRow") and "常態淨利率" in _function("priceRow")


@pytest.mark.skipif(not shutil.which("node"), reason="需要 Node.js 執行剪貼簿測試")
def test_copy_and_blocked_clipboard_show_the_same_versioned_request():
    code = SOURCE[SOURCE.index("function readingDates("):SOURCE.index("/* ---------- 共用：導覽")]
    script = """
const assert = require('node:assert/strict');
const window = {location: {search: '?ask=1'}};
let copied;
const navigator = {clipboard: {async writeText(text) {copied = text;}}};
function el(tag, cls, textContent) {
  return {tag, textContent, children: [], setAttribute(){}, select(){},
    appendChild(child) { this.children.push(child); },
    querySelector(kind) {return this.children.find(c => c.tag === kind);},
    addEventListener(name, fn) {this[name] = fn;}
  };
}
""" + code + """
(async () => {
  const p = {ticker:'DEMO', story_page:{written_on:'2026-04-12', page_id:'sp_a', stale:true},
             price_top:{current:{date:'2026-04-15'}}};
  const box = reviewButton(p);
  const [button, status, preview] = box.children;
  assert.equal(button.textContent, '我要看這檔');
  assert.equal(copied, undefined);
  await button.click();
  assert.equal(copied, preview.textContent);
  for (const s of ['DEMO','2026-04-12','2026-04-15','sp_a','待核對']) assert.ok(copied.includes(s));
  assert.ok(status.textContent.includes('已複製'));
  navigator.clipboard = undefined;
  await button.click();
  await button.click();
  assert.ok(status.textContent.includes('手動複製'));
  assert.equal(box.children.filter(e=>e.tag === 'textarea').length, 1);
  assert.equal(box.querySelector('textarea').value, copied);
  assert.equal(readingDates({}), '尚無長版 · 收盤 日期不明');
  p.story_page.absence = {};
  p.price_top.absence = {};
  assert.equal(readingDates(p), '長版讀不到 · 收盤 日期不明');
  for (const s of ['sp_a', '2026-04-12', '2026-04-15']) assert.ok(!reviewPrompt(p).includes(s));
  console.log(JSON.stringify({done:true}));
})().catch(e => {console.error(e); process.exitCode = 1;});
"""
    result = subprocess.run(["node", "-"], input=script, capture_output=True, encoding="utf-8", timeout=10)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["done"]


def test_research_recap_precedes_the_chart_and_only_reads_page_values():
    detail = _function("renderDetail")
    assert detail.index("app.appendChild(recap)") < detail.index("priceTopBlock(payload)")
    recap = _function("researchRecap")
    assert "candidateHeading(view)" in recap and "row.research_on" in recap
    assert "row.research_note" in recap and "row.note" not in recap
    assert "if (!blocked)" in recap and "row.reason_story" in recap
    assert "row.reason_story" not in _function("candidateLine")
    assert "innerHTML" not in recap and "fetch(" not in recap
    short = _function("shortPage")
    assert "c.watch_id === item.watch_id && c.until === item.date" in short
    assert "candidateWatchLine(row.watch)" in short


def test_compact_story_preserves_warnings_waits_and_card_jump():
    page = _function("stockPage")
    assert page.index("waitBadge(") < page.index("foldChapters(")
    assert "if (!title) return" in _function("foldChapters")
    short = _function("shortPage")
    assert "!lines.card.possibly_stale" in short and "!lines.screen.absence" in short
    assert "row?.confirm_summary" in short and "item.state === 'active'" in short
    assert "confirmLines({ confirm: active }" in short and "confirmBrief(row)" in short
    jump = _function("priceRow")
    assert jump.index("chapter.open = true") < jump.index("firstCard.scrollIntoView")
