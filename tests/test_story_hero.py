"""淺寫頁首（2026-11-27 使用者：沒做深的檔「我看不懂」、不知道要不要做深 → 「預設每一檔都寫一小部分的內容？再來做深？」→「走2」）。

- 住故事紀錄的選填鍵 `hero`（同賭注句：寫了才進紀錄、敘事換版就跟著故事過期）；標題一句＋三到四段，每句句尾帶來源標記；
- 只換頁首時故事其他格與賭注句一字不動（反過來也是）；改故事的字沒帶頁首＝悄悄拿掉，拒收；
- ⑤「頁首還沒寫」只數可開與已持有、有故事、沒有故事頁的列；讀不到是未讀到，不是 0；
- 個股頁：沒做深的檔最前面印頁首，句尾標記畫成標籤；逐句核對把頁首的句子也核。
全部用注入的輸入：tmp 目錄的 ledger、手做的敘事——不讀真實 ledger。
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from alpha.errors import ContractViolation
from alpha.narrative.story import hero_plain, hero_problems
from alpha.providers.stories import (bet_only_spec, current_stories, hero_gaps, hero_only_spec, hero_state,
                                     write_story)
from tests.test_bet_line import BET, T, TODAY, _brief, _Registry, _spec

ROOT = Path(__file__).resolve().parents[1]

HERO = {
    "title": "替高階基板廠做含浸機的小廠，賭的是擴產的量",
    "paragraphs": [
        "它在台灣做電路板與載板用的含浸機，客戶是幾家高階基板廠〔自述〕。",
        "2026 年第三季營收年增一倍半，預收的設備款比一年前多〔自述〕。買方的申報裡寫著向它買機台〔買方〕。",
        "夢在高階基板一路擴產：預收貨款照排程交機、新單接得上，營收就能再翻一倍〔推一步〕。",
        "會讓夢醒的是買方停止擴產，或客戶的申報裡出現第二家供應商〔推一步〕。",
    ],
}


def _write(tmp_path, brief, spec):
    return write_story(brief.ticker, spec, path=tmp_path / "stories.jsonl", registry=_Registry(), today=TODAY,
                       brief_loader=lambda t: ([brief], []))


def _hero(**over) -> dict:
    return {**HERO, **over}


# ---------------------------------------------------------------------------
# 寫入規則
# ---------------------------------------------------------------------------

def test_a_plain_hero_with_a_source_on_every_sentence_passes() -> None:
    assert hero_problems(HERO) == []
    assert "〔" not in hero_plain(HERO["paragraphs"][1]) and "買方的申報" in hero_plain(HERO["paragraphs"][1])


@pytest.mark.parametrize("hero,needle", [
    (_hero(paragraphs=HERO["paragraphs"][:2]), "3 到 4 段"),
    (_hero(paragraphs=[*HERO["paragraphs"], "多一段〔自述〕。"]), "3 到 4 段"),
    (_hero(paragraphs=["它做含浸機。", *HERO["paragraphs"][1:]]), "句尾沒有來源標記"),
    (_hero(paragraphs=["它做含浸機〔自述〕。客戶是基板廠。", *HERO["paragraphs"][1:]]), "句尾沒有來源標記"),
    (_hero(paragraphs=["它做含浸機〔公司說〕。", *HERO["paragraphs"][1:]]), "不在字彙裡"),
    (_hero(title="賭擴產的量〔推一步〕"), "〕不帶來源標記"),
    (_hero(paragraphs=["它的市值 {market_cap}〔自述〕。", *HERO["paragraphs"][1:]]), "佔位字"),
    (_hero(paragraphs=["2026-11-27 公告擴產〔自述〕。", *HERO["paragraphs"][1:]]), "含日期"),
    (_hero(paragraphs=["今年營收翻倍〔自述〕。", *HERO["paragraphs"][1:]]), "相對年份"),
    (_hero(paragraphs=["它" + "很會做機台" * 40 + "〔自述〕。", *HERO["paragraphs"][1:]]), "上限"),
    ({**HERO, "extra": "x"}, "不認得的鍵"),
    ("一段話", "hero 必須是"),
])
def test_each_bad_hero_is_refused_with_a_reason(hero, needle) -> None:
    problems = hero_problems(hero)
    assert any(needle in p for p in problems), problems


def test_a_story_carries_the_hero_and_dropping_it_is_refused(tmp_path) -> None:
    brief = _brief()
    first = _write(tmp_path, brief, _spec(brief, hero=HERO))
    assert first["hero"] == HERO
    assert current_stories(path=tmp_path / "stories.jsonl")[0][brief.brief_id]["hero"]["title"] == HERO["title"]
    with pytest.raises(ContractViolation, match="一樣"):
        _write(tmp_path, brief, _spec(brief, hero=HERO))
    # 其他格一字不差、只少了頁首：不是「一樣」，是拿掉——要說清楚是哪一種
    with pytest.raises(ContractViolation, match="有淺寫頁首"):
        _write(tmp_path, brief, _spec(brief))
    changed = _spec(brief)
    changed["slots"]["events"] = "最近沒有新的事。"
    with pytest.raises(ContractViolation, match="有淺寫頁首"):
        _write(tmp_path, brief, changed)


def test_a_story_without_a_hero_keeps_its_old_id_rule() -> None:
    """沒寫頁首的故事 id 照舊算（選填鍵寫了才進 body）——舊紀錄不會因為多一個恆在的鍵而換 id。"""
    from alpha.providers.stories import story_id

    body = {"slots": {"a": "x"}, "evidence": {}, "candidate": {}}
    assert story_id("ib_a", "2026-11-27T00:00:00+00:00", body) == story_id("ib_a", "2026-11-27T00:00:00+00:00", dict(body))


def test_hero_only_and_bet_only_keep_each_other_word_for_word(tmp_path) -> None:
    brief = _brief()
    path = tmp_path / "stories.jsonl"
    load = {"path": path, "today": TODAY, "brief_loader": lambda t: ([brief], [])}
    with pytest.raises(ContractViolation, match="還沒有故事"):
        hero_only_spec(T, HERO, **load)
    first = _write(tmp_path, brief, _spec(brief, bet=BET))
    spec = hero_only_spec(T, HERO, **load)
    assert spec["slots"] == first["slots"] and spec["bet"] == BET and spec["hero"] == HERO
    second = _write(tmp_path, brief, spec)
    assert second["bet"] == BET and second["hero"] == HERO and second["supersedes_id"] == first["story_id"]
    # 換賭注句時頁首照帶（不帶就會被當成拿掉而拒收）
    new_bet = {**BET, "doubling": "單季營收到 15 億，最晚 2027 年第三季的季報看得到"}
    third = _write(tmp_path, brief, bet_only_spec(T, new_bet, **load))
    assert third["hero"] == HERO and third["bet"] == new_bet


# ---------------------------------------------------------------------------
# ⑤「頁首還沒寫」的判定
# ---------------------------------------------------------------------------

def _row(ticker, group, brief_id, company=None):
    return {"ticker": ticker, "group": group, "brief_id": brief_id, "company_id": company or f"co:{ticker.lower()}"}


def test_only_open_and_held_rows_with_a_story_and_no_page_are_owed() -> None:
    stories = {"ib_a": {"story_id": "st_a"}, "ib_b": {"story_id": "st_b", "hero": HERO},
               "ib_c": {"story_id": "st_c"}, "ib_e": {"story_id": "st_e"}}
    groups = {"open": [_row("AAA", "open", "ib_a"), _row("BBB", "open", "ib_b"), _row("CCC", "open", "ib_c", "co:paged"),
                       _row("DDD", "open", "ib_d")],
              "held": [_row("EEE", "held", "ib_e")],
              "missing": [_row("GGG", "missing", "ib_e")],
              "pass": [_row("FFF", "pass", "ib_a")]}
    pages = {"co:paged"}
    states = {r["ticker"]: hero_state(r, stories=stories, page_companies=pages) for g in groups.values() for r in g}
    assert states == {"AAA": "not_written", "BBB": "written", "CCC": "has_page", "DDD": "no_story",
                      "EEE": "not_written", "FFF": "not_written", "GGG": "not_written"}
    # 缺 X 與不要的檔也有故事、也沒寫頁首，但不欠（要不要做深只問可開與已持有）
    assert [g["ticker"] for g in hero_gaps(groups, stories=stories, page_companies=pages)] == ["AAA", "EEE"]


def test_the_todo_cell_counts_the_same_rows_and_says_when_it_could_not_read() -> None:
    from engine_b.todo_ledger import collect

    stories = {"ib_a": {"story_id": "st_a"}, "ib_b": {"story_id": "st_b", "hero": HERO}}
    board = {"holdings": {"status": "ok"},
             "groups": {"open": [_row("AAA", "open", "ib_a"), _row("BBB", "open", "ib_b")], "held": []}}
    loaders = {"current_stories": lambda: stories, "story_page_companies": lambda: set()}

    def cell(candidates):
        rows = collect(today=TODAY, leads_store={}, watches=[], todo_items=[], hypotheses=[], briefs=None,
                       reading_needs_reread=None, layer_note_reread=None, candidates=candidates,
                       thesis_due=None, loaders=loaders)
        return next(r for r in rows if r.key == "todo.hero")

    found = cell(board)
    assert found.count == 1 and found.work == "AAA"
    missing = cell(None)
    assert missing.count is None and "未讀到" in missing.reason
    old = cell({"holdings": {"status": "ok"}, "groups": {"open": [{"ticker": "AAA", "group": "open"}]}})
    assert old.count is None and "舊版" in old.reason


def test_the_coverage_map_knows_every_hero_state() -> None:
    from alpha.providers.stories import HERO_STATES
    from engine_b import todo_ledger

    mapping = next(v for k, v in vars(todo_ledger).items() if isinstance(v, dict) and "hero:not_written" in v)
    assert {f"hero:{s}" for s in HERO_STATES} <= set(mapping)
    assert mapping["hero:not_written"] == "todo.hero" and mapping["hero:no_story"] == "retired_admin"


# ---------------------------------------------------------------------------
# 讀取端：read model、逐句核對、前端
# ---------------------------------------------------------------------------

def test_the_read_model_carries_the_hero_as_one_datum_not_a_slot() -> None:
    from briefing.alpha_view.builder import _story_slots

    brief = _brief()
    record = {"story_id": "st_" + "1" * 16, "brief_id": brief.brief_id, "created_at": "2026-11-27T08:00:00+00:00",
              "slots": _spec(brief)["slots"], "evidence": {"revenue": ["graph://x"], "events": ["graph://x"]},
              "hero": HERO}
    told = {d.key: d for d in _story_slots(record, brief, {}, today=TODAY)}
    assert told["story:hero"].value == {"title": HERO["title"], "paragraphs": HERO["paragraphs"]}
    assert not isinstance(told["story:hero"].value, str)       # 短故事那一段只收字串的格，不會印第二次
    assert "沒有對外蒐證" in told["story:hero"].reason
    no_hero = {k: v for k, v in record.items() if k != "hero"}
    assert "story:hero" not in {d.key for d in _story_slots(no_hero, brief, {}, today=TODAY)}


def test_the_fact_check_reads_the_hero_sentences_without_the_source_marks() -> None:
    from alpha.narrative.fact_check import brief_text_from_record, build_sentences, where_label

    brief = _brief()
    story = {"story_id": "st_x", "slots": {}, "evidence": {}, "candidate": {}, "hero": HERO}
    rows = [s for s in build_sentences(brief_text_from_record(brief), story=story) if s.where == "story:hero"]
    assert len(rows) >= 6 and not any("〔" in s.text for s in rows)
    assert where_label("story:hero") == "故事：淺寫頁首"


def test_the_stock_page_prints_the_hero_before_the_short_story_and_the_die_line_above_the_lamps() -> None:
    app = (ROOT / "webapp" / "static" / "app.js").read_text(encoding="utf-8")
    def body(name: str) -> str:
        start = app.index(f"function {name}(")
        return app[start:app.index("\n}\n", start)]

    page = body("stockPage")
    # 2026-12-09 讀① 修訂（每一檔同一個骨架）：短版（`shortPage`）在上、下面才是長版故事或淺寫頁首（沒做深的檔）
    assert page.index("shortPage(payload, view") < page.index("heroBlock(view)")
    assert page.index("shortPage(payload, view") < page.index("long.appendChild(article)")
    hero = app[app.index("function heroBlock("):app.index("function storyRules(")]
    assert "story:hero" in hero and "storyLegend()" in hero and "淺寫" in hero
    # 會不會死在上（2026-12-09 Phase 9C Step 9C.3 起在頂端的狀態列，兩種頁都印）；讀① 修訂起燈只在那一排出現一次——
    # 四盞燈的全句與數字的展開不再畫（`questionNumbers` 的 will_it_die 到 9C.6 才拆）
    detail = body("renderDetail")
    assert "lampLine(view)" in body("statusLine") and detail.index("statusLine(view)") < detail.index("stockPage(payload, view)")
    for name in ("systemPieces", "shortPage"):
        assert "questionNumbers(" not in body(name) and "lampsBlock(" not in body(name), name
    css = (ROOT / "webapp" / "static" / "story.css").read_text(encoding="utf-8")
    assert ".story-hero span.src" in css


def test_the_system_values_are_spread_into_the_sections_that_talk_about_the_same_thing() -> None:
    """2026-11-28 使用者：「系統裡的它就融合進整個報告裡面啊…系統裡的它就是報告內容啊 你為何一直要把他們綁在一起 變成一段
    不知道為什麼突然出現的一坨文字？根本無法消化」。沒有「系統裡的它」那一節：每一項拆開（`systemPieces`），照一張表
    （`SYSTEM_PLACES`）放進講同一件事的那一節——故事頁照片段的節 id（`placeInStory`）、沒做深的檔照短故事的格（`shortStory`）——
    接在那一節的字後面、一節一個灰框（`liveBox`）。表上那一節不存在就放進「回頭看」／最後一個灰框，不丟（INV-3）。
    故事頁不印故事自己講過的（11-28「瘦身」那一刀照留）；沒做深的檔一樣都不少。"""
    import re

    app = (ROOT / "webapp" / "static" / "app.js").read_text(encoding="utf-8")

    def body(name: str) -> str:
        start = app.index(f"function {name}(")
        return app[start:app.index("\n}\n", start)]

    for gone in ("systemBlock", "storySystemBlock", "systemNumbers"):
        assert f"function {gone}(" not in app, gone
    code = re.sub(r"(?m)//.*$", "", re.sub(r"/\*.*?\*/", "", app, flags=re.S))
    assert "'系統裡的它'" not in code and "系統裡的它" not in code          # 畫面上沒有這個標題（註解裡留著歷史）
    # 一張表：每一項 → 故事頁的哪一節、短故事的哪幾格；節 id 都是合約上的節（alpha.narrative.story_page.SECTION_IDS）
    from alpha.narrative.story_page import SECTION_IDS
    from alpha.three_lines_page import CARD_BLOCK_PLACES

    # 2026-12-09（Phase 9C Step 9C.3）：做深頁只留七樣——同一個賭注還有誰、三條線卡四塊、押的那一層讀成什麼、確認條件、
    # 反證、四盞燈、和系統對不上的；沒做深的頁不再走這張表（`shallowPage` 自己排）。
    # 同日讀① 修訂（每一檔同一個骨架、同一件事全頁一次）：確認條件與反證搬到每一檔共用的短版（`shortPage` 的「在等什麼」）、
    # 燈只在頂端那一排、和系統對不上的不上頁——長版故事裡只剩同一個賭注還有誰、卡四塊、讀圖一行。
    table = app[app.index("const SYSTEM_PLACES = ["):]
    table = table[:table.index("];")]
    rows = re.findall(r"\['([\w:]+)', '([\w-]+)'\]", table)
    places = dict(rows)
    assert len(rows) == len(places) and set(places.values()) <= set(SECTION_IDS)
    assert places == {"shared": "q3", "card:q6": "q6", "reading": "q7", "card:q7": "q7", "card:q8": "q8",
                      "card:q12": "q12"}
    short = body("shortPage")
    assert "confirmBrief(row)" in short and "disproofBrief(view)" in short and "priceRow(payload" in short
    # 「和系統對不上的」那一節（故事片段自己寫的）不上頁：組頁時拿掉
    assert "article.querySelector('#sp-system-gap')" in body("stockPage") and "gap.remove()" in body("stockPage")
    # 卡的四塊接哪一節只有一份（`CARD_BLOCK_PLACES`，L16）：表上的 card 列照它、一列不多不少
    assert {key: section for key, section in places.items() if key.startswith("card:")} == {
        f"card:{section}": section for section, _title in CARD_BLOCK_PLACES}
    # 第 7 題：讀圖那一行在卡的那一塊前面（plan 9C.3 第 2 點）
    assert list(places).index("reading") < list(places).index("card:q7")
    pieces = body("systemPieces")
    keys = set(re.findall(r"^    (\w+): ", pieces, flags=re.M))
    assert keys == {key for key in places if not key.startswith("card:")}, "每一項都在表上、表上每一項都有元件"
    assert "...cardPieces(payload)" in pieces and "out['card:' + block.section]" in body("cardPieces")
    for gone in ("betLines(", "seatsSentence(", "pathSentences(", "priceFigure(", "timelineDetail(", "pageDiagrams(",
                 "anchorFigures(", "revenueBars(", "rulerChart(", "eventBlock(", "candidateLine("):
        assert gone not in pieces, gone
    assert "'和其他檔一起看（公司）→'" not in body("candidateLine")    # 9C.6：故事頁裡本來就不印、連同參數一起拆
    # 放的方式：故事頁照節 id、找不到放「回頭看」→ 空位 → 片段最後；表外的項目不丟
    place = body("placeInStory")
    assert "'#sp-' + place[1]" in place and "'#sp-bet-kind'" in place and "liveBox(nodes)" in place
    assert "slot.remove()" in place                                       # 合約規定留空的空位用不到就拿掉
    order = body("placeOrder")
    assert "!known.has(key)" in order                                     # 表外的項目接在最後，不丟
    assert "'系統資料 · 依各欄日期'" in body("liveBox")
    page = body("stockPage")
    assert "systemPieces(payload, view)" in page and "placeInStory(article, pieces)" in page
    assert "shortPage(payload, view" in page and "shortStory(" not in page
    css = (ROOT / "webapp" / "static" / "story.css").read_text(encoding="utf-8")
    assert ".sys-live {" in css and ".sys-live-tag {" in css and ".story-page .sys-live figure" in css
    assert ".system-block" not in css and ".system-in-story" not in css


def test_the_cli_hero_only_takes_ticker_and_hero_and_nothing_else(tmp_path, monkeypatch, capsys) -> None:
    import alpha.providers.stories as stories_mod
    from alpha.cli import build_parser

    seen: list[dict] = []
    monkeypatch.setattr(stories_mod, "hero_only_spec",
                        lambda ticker, hero, **_kw: {"ticker": ticker, "brief_id": "ib_a", "hero": hero})
    monkeypatch.setattr(stories_mod, "prepare_story", lambda ticker, spec, **_kw: (seen.append(spec) or {"ticker": ticker}, []))
    run = lambda *argv: (lambda a: a.func(a))(build_parser().parse_args(["stories", *argv]))   # noqa: E731
    good = tmp_path / "good.json"
    good.write_text(json.dumps([{"ticker": T, "hero": HERO}], ensure_ascii=False), encoding="utf-8")
    assert run("--check", str(good), "--hero-only") == 0 and seen[-1]["hero"] == HERO
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps([{"ticker": T, "hero": HERO, "bet": BET}], ensure_ascii=False), encoding="utf-8")
    assert run("--check", str(bad), "--hero-only") == 2
    capsys.readouterr()
    # 兩個旗標一起給：要擋在「一次只用一個」，不是碰巧被賭注句那一關擋掉
    assert run("--check", str(good), "--hero-only", "--bet-only") == 2
    assert "一次只用一個" in capsys.readouterr().err
