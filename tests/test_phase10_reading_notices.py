"""個股維護提示共用物化資料，不把新的工作當成新的個人決定。"""
from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path
import shutil
import subprocess

import pytest
from starlette.testclient import TestClient

from webapp.api import _story_kinds, create_app
from webapp.contracts import canonical_digest
from webapp.materialize import write_vocabularies
from webapp.store import ArtifactStore
from test_home_list_a11 import _board
from test_webapp_story_shelf import _payload, _page

pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="用 Node.js 核對清單與詳頁的可見文字")


def _sample(words, kinds, *, ticker="OPEN1"):
    items = [{"kind": k, "text": "舊題正文與內部識別不進清單", "at": "2026-12-22"} for k in kinds]
    page = _payload(ticker, story=_page(since={"items": items, "absent": []}))
    page["overview"]["card"].update(rewrite=len(words), rewrite_words=words)
    page["content_digest"] = canonical_digest(page)
    return page


@pytest.mark.parametrize(("words", "kinds", "expected"), [
    (["條件醒了 × 15"], ["wait_woken"] * 29, "條件待核 × 15"),
    (["條件醒了", "裁決點過了"], ["wait_woken", "new_primary"], "條件待核、裁決點過了、新原件入庫"),
    (["條件觸及"], ["wait_woken"], "條件觸及、相關問題待核"),
    ([], ["wait_woken"] * 8, "相關問題待核"),
    ([], ["wait_touched", "wait_woken"], "相關條件已觸及、相關問題待核"),
    ([], ["brief_changed", "new_primary"], "新原件入庫、故事待對版"),
    (["重看日到了"], [], "重看日到了"),
    ([], ["unknown"], "故事有後續"),
    ([], [], None),
])
def test_maintenance_on_list_and_detail_is_the_same(tmp_path, words, kinds, expected):
    _board(tmp_path)
    store = ArtifactStore(tmp_path)
    page = _sample(words, kinds)
    old = deepcopy(page)
    assert set(_story_kinds(page)) == set(kinds) - {"unknown"}
    assert page == old
    store.write(page)
    store.write(_sample(["條件醒了"], ["wait_woken"], ticker="OPEN0"))  # 有舊頁但名單明示沒有現行頁
    write_vocabularies(store)
    client = TestClient(create_app(tmp_path))
    rows = {r["ticker"]: r for g in client.get("/api/v1/stocks").json()["list"]["groups"] for r in g["rows"]}
    detail = client.get("/api/v1/stocks/OPEN1").json()
    assert "research_work" not in detail
    assert not rows["OPEN0"]["rewrite_words"] and not rows["OPEN0"]["story_kinds"]
    assert not rows["PF1"]["rewrite_words"] and not rows["PF1"]["story_kinds"]
    for line in _visible(rows["OPEN1"], detail)[:2]:
        if expected:
            assert line.count("研究｜" + expected) == 1
        else:
            assert "研究｜" not in line
    assert rows["PF1"]["lamps"] == ["頁還沒產"]
    assert "舊題正文" not in json.dumps(rows, ensure_ascii=False)
    assert ("該重寫" in rows["OPEN1"]["lamps"]) == bool(words)
    assert ("有新事" in rows["OPEN1"]["lamps"]) == bool(kinds)


def test_legacy_card_and_story_have_independent_fallbacks():
    page = {"overview": {"card": {"rewrite": 2}}}
    row = dict(ticker="OLD", has_page=True, lamps=["該重寫"])
    assert all("敘事待核對" in s for s in _visible(row, page)[:2])
    page = {"overview": {"story": {"lines": ["題文"]}}}
    row["lamps"] = ["有新事"]
    assert all("故事有後續" in s for s in _visible(row, page)[:2])
    assert _story_kinds({"story_page": {"since": "舊版"}}) == []


def _visible(row, page):
    """在相同原頁執行真正的前端函式，逐字比對列表和詳頁。"""
    source = (Path(__file__).parents[1] / "webapp/static/app.js").read_text(encoding="utf-8")
    functions = source[source.index("function personalDecision("):source.index("function listRows(")]
    functions += source[source.index("function researchRecap("):].split("\n}", 1)[0] + "\n}"
    functions += source[source.index("function companyEarly("):source.index("async function renderDaily(")]
    result = subprocess.run(["node", "-"], input="""
function el(tag, cls, text) {
  return {parts:[text || ''], append(...nodes){this.parts.push(...nodes)},
          appendChild(node){this.append(node)}, get textContent(){
            return this.parts.map(p => typeof p === 'string' ? p : p.textContent).join(' ')
          }};
}
const candidateStateRow = r => r, candidateHeading = () => el('h3', 'heading', '缺 X');
""" + functions + "\nconst [row,page] = " + json.dumps([row, page]) + """;
const recap = researchRecap(row,el('div'),pageResearchWork(page));
const update = researchUpdate(row.research_update,row.personal_decision,true);
console.log(JSON.stringify([listRow(row).textContent,recap.textContent,update?.textContent]));
""", capture_output=True, encoding="utf-8", check=True, timeout=12)
    return json.loads(result.stdout)


def test_maintenance_neither_calls_for_action_nor_hides_confirmed_impact():
    page = _sample(["條件醒了 × 15"], ["wait_woken"] * 29)
    row = dict(name="公司", ticker="OPEN1", has_page=True, lamps=["該重寫", "有新事"],
               light="blocked", label="不可開：卡在 反證寫了",
               rewrite_words=["條件醒了 × 15"], story_kinds=["wait_woken"])
    normal = _visible(row, page)
    row["personal_decision"] = dict(expired=True, choice="等到條件", why="等買方公告")
    row["lamps"].append("本版待確認")
    row["research_update"] = dict(day="2026-12-22",
        check=dict(direction="已核", summary="買方已延後", next_step="再核交付日"),
        cumulative=dict(label="理由動搖", summary="交付時點已過", revisit=True))
    material = _visible(row, page)
    for line in normal[:2] + material[:2]:
        assert line.count("條件待核 × 15") == 1
        assert not any(t in line for t in ("有變化待重讀", "該重寫", "有新事"))
    assert "等待到期，可重看" not in normal[0] and "等待到期，可重看" in material[0]
    assert all("不可開：卡在 反證查核" in s for s in (normal[0], material[0]))
    for line in (material[0], material[2]):
        assert all(k in line for k in ("買方已延後", "理由動搖", "交付時點已過", "再核交付日"))


def test_empty_bet_lines_do_not_claim_the_short_story_is_missing():
    """同版有故事但不欠賭注句。已寫、應補、無敘事與舊資料仍各自交代。"""
    source = (Path(__file__).parents[1] / "webapp/static/app.js").read_text(encoding="utf-8")
    script = """
function el(tag, cls, text) {
  return {children:[], text:text || '', appendChild(x){ this.children.push(x); this.text+=x.text }};
}
const candidateStateRow = v => v.row, noNarrativeRule = v => v.rule,
      seatsSentence = () => el('div', '', '所在層'), priceRow = () => el('div'),
      screenBlock = () => el('div'), confirmBrief = () => [], disproofBrief = () => [],
      downsideDetail = () => null;
"""
    for name in ("betLines", "shortPage"):
        script += source[source.index(f"function {name}("):].split("\n}", 1)[0] + "\n}\n"
    script += """
const story = {story_id:'current', brief_id:'current-brief'};
const empty = {state:'stale',owed:false,lines:[]};
const render = (row,rule) => shortPage({}, {row,rule}).blocks[0].text;
console.log(JSON.stringify([
  render({...story,bet_line:empty}),
  render({...story,bet_line:{...empty,state:'not_written'}}),
  render({...story,bet_line:{state:'written',owed:true,lines:['本版已寫']}}),
  render({...story,bet_line:{...empty,owed:true,lines:['這版要補']}}),
  render(null,'依既有規則不寫'),
  render({...story}), render({...story,bet_line:{...empty,owed:true}}),
  render({bet_line:empty}), render({...story,bet_line:{...empty,state:'written'}}),
]));
"""
    result = subprocess.run(["node", "-"], input=script, capture_output=True, encoding="utf-8", check=True, timeout=12)
    stale, optional, normal, required, excluded, *unknown = json.loads(result.stdout)
    assert stale == optional == "供應鏈位置所在層"
    assert normal == "短故事本版已寫" and required == "短故事這版要補"
    assert "依既有規則不寫" in excluded and "所在層" in excluded
    assert all("未核" in text and "所在層" in text for text in unknown)
    assert all("還沒寫短故事" not in text for text in [stale, optional, *unknown])


def test_gate_text_does_not_change_the_gate():
    source = (Path(__file__).parents[1] / "webapp/static/app.js").read_text(encoding="utf-8")
    script = "function el(tag, cls, t){return {t:t || '', appendChild(x){this.t+=x.t}}}\n"
    for name in ("gateLabel", "gateBlock"):
        script += source[source.index(f"function {name}("):].split("\n}", 1)[0] + "\n}\n"
    script += """
for(const ok of [true, false]){
  const items=[{label:'分軌',ok:true},{label:'反證寫了',ok,failed:['原件仍需查核']}];
  console.log(gateBlock({items}).map(i=>i.t).join(' '));
}
"""
    run = subprocess.run(["node", "-"], input=script, capture_output=True, encoding="utf-8", check=True, timeout=12)
    passed, blocked = run.stdout.splitlines()
    assert "反證查核 ✓" in passed and "原件仍需查核" not in passed
    assert "反證查核 ✗" in blocked and "原件仍需查核" in blocked
    assert "分軌 ✓" in passed and "分軌 ✓" in blocked
