"""個股故事頁的純規則（Phase 8 plan 2026-11-26-001 Step 8.1；`alpha.narrative.story_page`）。

守四件事：
1. **研究 session 寫的 HTML 只有白名單內的東西才收**：行內程式、事件屬性、行內樣式、外部資源、javascript:／data:／http:// 網址
   各自被拒（注入）；而且**拿掉那一道檢查，同一筆注入就會被收**（變異）——證明測試真的靠那一道，不是碰巧紅。
2. 節序、頁首、`#system` 空位、私有字串、宣告形狀（E2–E6）。
3. W 類寫法檢查各自會亮、範例頁不亂亮。
4. 看得到的字：摺疊只算 summary、SVG 的 title 不算、`viewBox` 大小寫照收。
全部用合成的範例頁（`tests/fixtures/story_page/ZZZZ`，虛構公司）；不讀真實的帳。
"""
from __future__ import annotations

import copy
import json
import re
from html.parser import HTMLParser
from pathlib import Path

import pytest

from alpha.narrative import story_page as sp

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "story_page" / "ZZZZ"
HTML = (FIXTURE / "page.html").read_text(encoding="utf-8")
DECL = json.loads((FIXTURE / "page.json").read_text(encoding="utf-8"))
CORPUS = sp.normalize_for_match((FIXTURE / "source_excerpt.txt").read_text(encoding="utf-8"))
NAMES = {"co:zzzz_example": ["範例精密"], "co:pkg_a": ["封裝廠甲"], "co:pkg_b": ["封裝廠乙"]}


def _check(html: str = HTML, decl: dict | None = None, **kw) -> sp.PageCheck:
    return sp.check_page(html, DECL if decl is None else decl, company_names=kw.pop("names", NAMES),
                         quote_corpus=kw.pop("corpus", CORPUS), **kw)


def _codes(result: sp.PageCheck) -> list[str]:
    return [f.code for f in result.findings]


def _messages(result: sp.PageCheck, code: str) -> str:
    return "\n".join(f.message for f in result.findings if f.code == code)


def _inject(snippet: str, *, where: str = "<section id=\"q4\">\n<h2>先賺錢的是低階機台，長期要拼的是高階機台</h2>") -> str:
    assert where in HTML
    return HTML.replace(where, where + "\n" + snippet, 1)

# ---------------------------------------------------------------- 範例頁

def test_example_page_has_no_error_and_only_the_short_page_warning() -> None:
    result = _check()
    assert result.errors == [], [f.line() for f in result.errors]
    assert _codes(result) == ["W1"]                      # 範例頁本來就短；其餘寫法檢查都不該亮
    assert result.wait_keys == frozenset({"w1", "w2"})
    assert result.visible_chars == 1_259                  # 穩定（plan 8.1 驗收）：改了範例頁就照新數改這裡
    assert _check().text == result.text


def test_fragment_check_alone_passes_the_example_page() -> None:
    """物化時的第二道（E1–E4，不需要宣告）。"""
    assert sp.fragment_problems(HTML) == []


def test_visible_text_counts_summary_but_not_the_folded_sources_or_svg_title() -> None:
    html = HTML.replace("<title>誰賣給誰</title>", "<title>只給螢幕閱讀器的標題字</title>")
    root, _problems = sp.parse_fragment(html)
    text = sp.visible_text(root)
    assert "出處" in text                                # summary 看得到
    assert "範例精密年報（虛構）" not in text              # 摺疊裡的不算
    assert "範例精密年報（虛構）" in sp.all_text(root)      # 核引號用的全文要有
    assert "只給螢幕閱讀器的標題字" not in text
    assert "晶片設計公司（最終買家）" in text               # SVG 上的字看得到
    assert "（買方）" in text                              # 來源等級在文字版寫成括號


def test_cold_read_prompt_is_read_only_offline_and_asks_for_six_things() -> None:
    """冷讀的派工提示唯一一份在程式裡（plan §2.8）：讀者只拿到看得到的字；不對外、不寫任何檔、不給投資建議；回六樣。"""
    prompt = sp.cold_read_prompt("C:/x/coldread/PAGE.txt")
    assert prompt.splitlines()[0] == "對外請求不帶 email、不帶個人資訊；本任務不需要對外。"   # AGENTS 的派工第一行
    assert "C:/x/coldread/PAGE.txt" in prompt
    for rule in ("不對外", "不寫任何檔", "不給投資建議", "只讀這一個檔"):
        assert rule in prompt, rule
    headings = [line for line in prompt.splitlines() if line.startswith("### ")]
    assert headings == [f"### {i}. {title}" for i, title in enumerate(sp.COLD_READ_SECTIONS, 1)]
    assert len(sp.COLD_READ_SECTIONS) == 6 and "{" not in prompt          # 沒有沒填到的佔位字


def test_svg_attribute_case_is_accepted() -> None:
    root, _problems = sp.parse_fragment(HTML)
    svg = next(n for n in root.iter() if n.tag == "svg")
    assert svg.attr("viewbox") == "0 0 360 160"          # html.parser 轉小寫；白名單用小寫比對
    assert "viewbox" in sp.SVG_ATTRS
    assert "viewbox" in sp.whitelist_payload()["svg_attrs"]

# ---------------------------------------------------------------- E1：注入

INJECTIONS = {
    "script": "<script>alert(1)</script>",
    "event": "<p onclick=\"alert(1)\">點我</p>",
    "style": "<p style=\"color:red\">紅字</p>",
    "javascript_href": "<p><a href=\"javascript:alert(1)\">連結</a></p>",
    "tab_javascript_href": "<p><a href=\"java&#9;script:alert(1)\">連結</a></p>",
    "img": "<p><img src=\"https://example.com/x.png\"></p>",
    "svg_use_http": "<svg viewBox=\"0 0 10 10\"><use href=\"http://example.com/s.svg#a\"></use></svg>",
    "data_href": "<p><a href=\"data:text/html;base64,PHNjcmlwdD4=\">連結</a></p>",
    "svg_fill_remote_url": "<svg viewBox=\"0 0 10 10\"><rect fill=\"url(https://example.com/p.svg#g)\"></rect></svg>",
    "foreign_object": "<svg viewBox=\"0 0 10 10\"><foreignObject><p>字</p></foreignObject></svg>",
    "comment": "<!-- 註解 -->",
    "iframe": "<iframe src=\"https://example.com\"></iframe>",
    "svg_tag_outside_svg": "<path d=\"M0 0\"></path>",
    "unknown_source_level": "<p>一句<span class=\"src\" data-src=\"券商\">券商</span></p>",
    "data_slot_elsewhere": "<p data-slot=\"system\">字</p>",
    # svg 的 title／desc 是瀏覽器的 HTML 整合點（2026-11-26 R2：Python 3.14 把 title 當 RCDATA，前三筆兩道檢查都放行過）
    "svg_title_javascript_link": f"<svg xmlns=\"{sp.SVG_NAMESPACE}\" viewBox=\"0 0 10 10\"><title>"
                                 "<a href=\"javascript:alert(1)\">x</a></title></svg>",
    "svg_title_script": "<svg viewBox=\"0 0 10 10\"><title><script>alert(1)</script></title></svg>",
    "svg_title_nested_svg": "<svg viewBox=\"0 0 10 10\"><title><svg><rect x=\"1\"></rect></svg></title></svg>",
    "svg_desc_whitelisted_tag": "<svg viewBox=\"0 0 10 10\"><desc><g></g></desc></svg>",
    # CSS 跳脫拼出 url(…)（2026-11-27 結案 R2 C1：三道都放行過、只剩 CSP 擋；Edge 把三種寫法都解成 url(…) 並發出請求）
    "svg_fill_css_escaped_url": "<svg viewBox=\"0 0 10 10\"><rect fill=\"\\75 rl(https://example.com/p.svg#g)\"></rect></svg>",
    "svg_stroke_css_escaped_url": "<svg viewBox=\"0 0 10 10\"><line stroke=\"u\\72 l(/p.svg#g)\"></line></svg>",
    "svg_marker_css_escaped_url": "<svg viewBox=\"0 0 10 10\"><line marker-end=\"\\000075rl(/p.svg#m)\"></line></svg>",
    "svg_fill_src_function": "<svg viewBox=\"0 0 10 10\"><rect fill=\"src(https://example.com/p.svg#g)\"></rect></svg>",
}


@pytest.mark.parametrize("name", sorted(INJECTIONS))
def test_each_injection_is_rejected_by_the_whitelist(name: str) -> None:
    result = _check(_inject(INJECTIONS[name]))
    assert "E1" in _codes(result), (name, [f.line() for f in result.findings])
    assert sp.fragment_problems(_inject(INJECTIONS[name])), name      # 物化時的第二道同樣擋


def test_xmlns_is_only_the_svg_namespace() -> None:
    ok = _inject(f"<svg xmlns=\"{sp.SVG_NAMESPACE}\" viewBox=\"0 0 10 10\"><rect x=\"1\"></rect></svg>")
    assert "E1" not in _codes(_check(ok))
    bad = _inject("<svg xmlns=\"http://example.com/ns\" viewBox=\"0 0 10 10\"></svg>")
    assert "xmlns" in _messages(_check(bad), "E1")


def test_text_attributes_may_say_data_colon_without_being_treated_as_a_url() -> None:
    ok = _inject("<p title=\"data: 2026 年報\">字<span class=\"src\" data-src=\"自述\">自述</span></p>")
    assert "E1" not in _codes(_check(ok))

# ---------------------------------------------------------------- E1：變異（拿掉那一道，同一筆注入就被收）

def test_mutation_tag_whitelist_is_what_rejects_script(monkeypatch) -> None:
    monkeypatch.setattr(sp, "HTML_TAGS", sp.HTML_TAGS | {"script"})
    assert "E1" not in _codes(_check(_inject(INJECTIONS["script"])))


def test_mutation_tag_and_attribute_whitelists_are_what_reject_img(monkeypatch) -> None:
    monkeypatch.setattr(sp, "HTML_TAGS", sp.HTML_TAGS | {"img"})
    assert "E1" in _codes(_check(_inject(INJECTIONS["img"])))           # 標籤放行了，src 屬性還擋著
    monkeypatch.setattr(sp, "GLOBAL_ATTRS", sp.GLOBAL_ATTRS | {"src"})
    assert "E1" not in _codes(_check(_inject(INJECTIONS["img"])))


@pytest.mark.parametrize("name, attr", [("event", "onclick"), ("style", "style")])
def test_mutation_event_and_style_attributes_are_caught_by_two_layers(monkeypatch, name: str, attr: str) -> None:
    """事件屬性與行內樣式各有兩道：一律拒收的那一道、白名單沒有它。拿掉任一道都還擋，兩道都拿掉才收。"""
    whitelist_only = _check(_inject(INJECTIONS[name]))
    assert "E1" in _codes(whitelist_only)
    monkeypatch.setattr(sp, "_forbidden_attribute", lambda _name: None)
    assert "E1" in _codes(_check(_inject(INJECTIONS[name])))            # 白名單還擋著
    monkeypatch.setattr(sp, "GLOBAL_ATTRS", sp.GLOBAL_ATTRS | {attr})
    assert "E1" not in _codes(_check(_inject(INJECTIONS[name])))
    monkeypatch.undo()
    monkeypatch.setattr(sp, "GLOBAL_ATTRS", sp.GLOBAL_ATTRS | {attr})
    assert "E1" in _codes(_check(_inject(INJECTIONS[name])))            # 只放寬白名單：一律拒收那一道還擋著


def test_mutation_javascript_href_is_caught_by_two_layers(monkeypatch) -> None:
    monkeypatch.setattr(sp, "_BAD_SCHEME", re.compile(r"(?!x)x"))       # 永遠不中
    assert "E1" in _codes(_check(_inject(INJECTIONS["javascript_href"])))   # href 只准 https:// 或 # 還擋著
    monkeypatch.setattr(sp, "_SAFE_HREF", re.compile(r".*", re.S))
    assert "E1" not in _codes(_check(_inject(INJECTIONS["javascript_href"])))


def test_mutation_backslash_rule_is_what_rejects_css_escaped_urls(monkeypatch) -> None:
    """跳脫寫法躲得過「url(」的字面比對——擋它的是反斜線那一條；退回沒有反斜線的舊規則，三筆都被收（R2 C1 的原狀）。"""
    escaped = ("svg_fill_css_escaped_url", "svg_stroke_css_escaped_url", "svg_marker_css_escaped_url")
    for name in escaped:
        assert "E1" in _codes(_check(_inject(INJECTIONS[name]))), name
    monkeypatch.setattr(sp, "_BAD_SCHEME", re.compile(r"(?:javascript|vbscript|data|file|blob):|http://"))
    for name in escaped:
        assert "E1" not in _codes(_check(_inject(INJECTIONS[name]))), name
        assert not sp.fragment_problems(_inject(INJECTIONS[name])), name


def test_the_backslash_rule_reaches_the_front_end_unchanged() -> None:
    """前端照 `.meta.json` 的 patterns.bad_scheme 建規則（不另寫一份）；JavaScript 的 RegExp 讀同一段原文要同樣抓到反斜線。"""
    pattern = sp.whitelist_payload()["patterns"]["bad_scheme"]
    assert pattern == sp._BAD_SCHEME.pattern and pattern.endswith("|\\\\")


def test_mutation_url_reference_rule_is_what_rejects_remote_fill(monkeypatch) -> None:
    monkeypatch.setattr(sp, "_LOCAL_URL_REF", re.compile(r".*", re.S))
    monkeypatch.setattr(sp, "_BAD_SCHEME", re.compile(r"(?!x)x"))
    assert "E1" not in _codes(_check(_inject(INJECTIONS["svg_fill_remote_url"])))


def test_svg_title_content_is_parsed_the_way_the_browser_parses_it() -> None:
    """瀏覽器把 svg 的 title 當 HTML 整合點：裡面的 `<script>` 是元素。檢查器要看到同一棵樹。"""
    root, _problems = sp.parse_fragment(INJECTIONS["svg_title_script"])
    title = next(n for n in root.iter() if n.tag == "title")
    assert [e.tag for e in title.elements] == ["script"]


def test_svg_title_with_plain_words_and_an_escaped_less_than_sign_passes() -> None:
    ok = _inject("<svg viewBox=\"0 0 10 10\"><title>營收 &lt; 成本</title><rect x=\"1\"></rect></svg>")
    assert "E1" not in _codes(_check(ok))


def test_mutation_svg_title_markup_is_caught_by_two_layers(monkeypatch) -> None:
    """svg title 裡的標記有兩道：檢查器照瀏覽器讀（標記變成元素、白名單與只放字擋）、字裡像標記的也擋。
    拿掉任一道都還擋，兩道都拿掉才收——那就是 R2 找到時的樣子。"""
    if not hasattr(HTMLParser, "RCDATA_CONTENT_ELEMENTS"):
        pytest.skip("這一版 html.parser 不把 title 當 RCDATA：洞本來就不在")
    snippet = _inject(INJECTIONS["svg_title_script"])
    monkeypatch.setattr(sp._Builder, "RCDATA_CONTENT_ELEMENTS", ("textarea", "title"))   # 回到 3.14 的預設
    assert "E1" in _codes(_check(snippet))                               # 字裡像標記那一道還擋著
    monkeypatch.setattr(sp, "_MARKUP_IN_TEXT", re.compile(r"(?!x)x"))
    assert "E1" not in _codes(_check(snippet))                           # 兩道都拿掉：R2 找到的洞
    monkeypatch.undo()
    monkeypatch.setattr(sp, "_MARKUP_IN_TEXT", re.compile(r"(?!x)x"))
    assert "E1" in _codes(_check(snippet))                               # 只拿掉字那一道：照瀏覽器讀還擋著


def test_mutation_text_only_rule_is_what_rejects_whitelisted_tags_inside_desc(monkeypatch) -> None:
    monkeypatch.setattr(sp, "SVG_TEXT_ONLY", frozenset())
    assert "E1" not in _codes(_check(_inject(INJECTIONS["svg_desc_whitelisted_tag"])))
    assert "svg_text_only" in sp.whitelist_payload()                     # 前端照同一份


def test_every_source_level_has_a_plain_note_for_the_legend() -> None:
    """頁首圖例（app.js storyLegend）照 `source_levels` 的順序印 `source_level_notes`：少一個等級的白話，那個標記在 APP
    就沒有說明而且不報錯（Step 8.5 三份冷讀都抓到「標籤沒有說明」）。"""
    payload = sp.whitelist_payload()
    assert set(payload["source_level_notes"]) == set(payload["source_levels"]) == set(sp.SOURCE_LEVELS)
    assert all(note.strip() for note in payload["source_level_notes"].values())

# ---------------------------------------------------------------- E2：結構

def _swap(a: str, b: str) -> str:
    sections = re.findall(r"<section id=\"(q\d+)\">.*?</section>", HTML, flags=re.S)
    assert a in sections and b in sections
    blocks = {m.group(1): m.group(0) for m in re.finditer(r"<section id=\"(q\d+)\">.*?</section>", HTML, flags=re.S)}
    return HTML.replace(blocks[a], "\0A\0").replace(blocks[b], blocks[a]).replace("\0A\0", blocks[b])


def test_section_order_is_a_contract() -> None:
    assert "順序不對" in _messages(_check(_swap("q2", "q3")), "E2")
    q7 = re.search(r"<section id=\"q7\">.*?</section>\n", HTML, flags=re.S).group(0)
    assert "少了 q7" in _messages(_check(HTML.replace(q7, "")), "E2")
    extra = HTML.replace("<section id=\"bet-kind\">", "<section id=\"q13\"><h2>多的</h2></section>\n<section id=\"bet-kind\">")
    assert "多了 q13" in _messages(_check(extra), "E2")


def test_optional_system_gap_may_be_absent() -> None:
    gap = re.search(r"<section id=\"system-gap\">.*?</section>\n", HTML, flags=re.S).group(0)
    assert "E2" not in _codes(_check(HTML.replace(gap, "")))


def test_hero_is_one_h1_plus_three_or_four_paragraphs() -> None:
    hero_p = re.findall(r"<p>[^<]*</p>", HTML.split("</header>")[0])
    two = HTML.replace(hero_p[2], "").replace(hero_p[3], "")
    assert "頁首只放一個 <h1>" in _messages(_check(two), "E2")
    with_table = HTML.replace("</header>", "<table><tr><td>表</td></tr></table>\n</header>", 1)
    assert "頁首只放一個 <h1>" in _messages(_check(with_table), "E2")
    two_h1 = HTML.replace("<h2>這一層有兩種機台", "<h1>第二個標題</h1><h2>這一層有兩種機台")
    assert "剛好一個 <h1>" in _messages(_check(two_h1), "E2")


@pytest.mark.parametrize("html, needle", [
    (HTML.replace("<h2>缺不缺：", "<p>先寫一段</p><h2>缺不缺："), "#q7 的第一個元素要是 <h2>"),
    (HTML.replace("<h2>合作對象：兩家封裝廠，都不是獨家</h2>",
                  "<h2>合作對象：兩家封裝廠，都不是獨家</h2><p id=\"w1-note\"></p>"), None),   # 只要不撞 id 就沒事
    (HTML.replace("<p>樣板不畫股價圖", "<p id=\"q10\">樣板不畫股價圖"), "id 重複"),
    (_inject("<p/>"), "自閉合"),
    (_inject("<p><strong>沒閉合</p>"), "沒閉合"),
    (_inject("</div>"), "多出來的"),
    ("<div>" + HTML + "</div>", "根元素"),
    (HTML.replace("<article class=\"story-page\">", "<article class=\"other\">"), "根元素"),
])
def test_structure_problems(html: str, needle: str | None) -> None:
    messages = _messages(_check(html), "E2")
    if needle is None:
        assert messages == ""
    else:
        assert needle in messages, messages


def test_sources_must_start_with_summary() -> None:
    assert "#sources" in _messages(_check(HTML.replace("<summary>出處</summary>", "")), "E2")

# ---------------------------------------------------------------- E3、E4

def test_system_slot_must_stay_empty() -> None:
    filled = HTML.replace("<section id=\"system\" data-slot=\"system\"></section>",
                          "<section id=\"system\" data-slot=\"system\"><p>候選狀態：可開</p></section>")
    assert "E3" in _codes(_check(filled))
    unmarked = HTML.replace("<section id=\"system\" data-slot=\"system\">", "<section id=\"system\">")
    assert "data-slot" in _messages(_check(unmarked), "E3")


@pytest.mark.parametrize("snippet", [
    "<p>私有頁在 https://claude.ai/artifact/abc 這裡</p>",
    "<p title=\"library/private/story_pages/x\">字</p>",
    "<p>檔在 C:\\Users\\someone\\x.html</p>",
    "<p><a href=\"https://claude.ai/artifact/abc\">連結</a></p>",
])
def test_private_strings_never_reach_the_page(snippet: str) -> None:
    assert "E4" in _codes(_check(_inject(snippet)))


def test_https_urls_are_not_mistaken_for_drive_letters() -> None:
    assert "E4" not in _codes(_check(_inject("<p>出處 https://example.com/a/b 與 http 字樣<span class=\"src\" "
                                             "data-src=\"網路\">網路</span></p>")))

# ---------------------------------------------------------------- E5、E6：宣告

def _decl(**over) -> dict:
    decl = copy.deepcopy(DECL)
    for key, value in over.items():
        if value is ...:
            decl.pop(key, None)
        else:
            decl[key] = value
    return decl


@pytest.mark.parametrize("over, needle", [
    ({"self_eval": ...}, "宣告少了 self_eval"),
    ({"self_evals": {}}, "不認得的欄位 self_evals"),
    ({"brief_id": "bf_1"}, "brief_id 要是敘事 id"),
    ({"written_on": "2026/11/26"}, "written_on"),
    ({"self_eval": {"1": "full"}}, "self_eval 要有"),
    ({"key_question": 13}, "key_question"),
    ({"key_question": True}, "key_question"),
    ({"prices_seen": ["ZZZZ"], "price_as_of": None}, "price_as_of"),
    ({"quote_sources": ["../secret.txt"]}, "quote_sources"),
    ({"graph_gaps": [{"text": "缺一層", "lead_ids": ["L1"]}]}, "graph_gaps"),
    ({"waits": [{"key": "w1", "kind": "confirm", "watch_id": "ew_1"},
                {"key": "w1", "kind": "date", "watch_id": None}]}, "key 重複"),
    ({"waits": [{"key": "w1", "kind": "hope", "watch_id": None},
                {"key": "w2", "kind": "disproof", "watch_id": None}]}, "kind 要是"),
    ({"waits": [{"key": "w1", "kind": "confirm", "watch_id": "1452"},
                {"key": "w2", "kind": "disproof", "watch_id": None}]}, "ew_"),
    ({"waits": [{"key": "w1", "kind": "confirm", "watch_id": None}]}, "頁上有、宣告沒有：w2"),
    ({"waits": [*DECL["waits"], {"key": "w3", "kind": "date", "watch_id": None}]}, "宣告有、頁上沒有：w3"),
])
def test_declaration_shape(over: dict, needle: str) -> None:
    assert needle in _messages(_check(decl=_decl(**over)), "E5")


@pytest.mark.parametrize("cold, needle", [
    (..., "沒有 cold_read"),
    ({"skipped": "  "}, "理由不能空"),
    ({"skipped": "來不及", "asked": 1}, "只寫"),
    ({"report": "coldread/REPORT.md", "restated_ok": True, "asked": 1, "asked_outside": 2}, "asked_outside"),
    ({"report": "../REPORT.md", "restated_ok": True, "asked": 1, "asked_outside": 0}, "相對路徑"),
    ({"report": "coldread/REPORT.md", "restated_ok": "yes", "asked": 1, "asked_outside": 0}, "restated_ok"),
])
def test_cold_read_record(cold, needle: str) -> None:
    assert needle in _messages(_check(decl=_decl(cold_read=cold)), "E6")


def test_skipped_cold_read_with_a_reason_passes() -> None:
    assert "E6" not in _codes(_check(decl=_decl(cold_read={"skipped": "讀取私有頁面的工具關著"})))


def test_not_a_mapping_declaration() -> None:
    assert "JSON object" in _messages(_check(decl=[]), "E5")   # type: ignore[arg-type]

# ---------------------------------------------------------------- W 類

def test_w2_hero_must_not_point_forward() -> None:
    html = HTML.replace("什麼會讓夢醒：買方延後擴產，或改用另一種檢測方式。", "什麼會讓夢醒見第 12 題。")
    assert "W2" in _codes(_check(html))


def test_w3_the_same_number_four_times() -> None:
    line = "<p>營收 3,300 萬美元<span class=\"src\" data-src=\"自述\">自述</span></p>"
    html = _inject(line * 4)
    w3 = [f for f in _check(html).findings if f.code == "W3"]
    assert w3 and "3300萬美元 ×4" in w3[0].samples
    assert "W3" not in _codes(_check(_inject(line * 3)))
    years = _inject("<p>2026 年、2026 年、2026 年、2026 年<span class=\"src\" data-src=\"自述\">自述</span></p>")
    assert "W3" not in _codes(_check(years))                         # 年份重複是正常的


def test_w4_two_companies_and_it_in_one_sentence() -> None:
    html = _inject("<p>封裝廠甲向範例精密下單，它也向別家買<span class=\"src\" data-src=\"買方\">買方</span>。</p>")
    assert "W4" in _codes(_check(html))
    assert "W4" not in _codes(_check(html, names={}))


def test_w5_system_words_only_allowed_in_the_gap_section() -> None:
    assert "W5" not in _codes(_check())                               # 範例頁的 system-gap 用了「缺 X」「起始門」
    html = _inject("<p>這一檔還沒過起始門，敘事 ib_abcdef 寫它缺 X<span class=\"src\" data-src=\"推一步\">推一步</span></p>")
    samples = [s for f in _check(html).findings if f.code == "W5" for s in f.samples]
    assert any("起始門" in s for s in samples) and any("ib_abcdef" in s for s in samples)
    assert any("缺 X" in s for s in samples)


def test_w6_quotes_must_be_found_in_the_sources() -> None:
    assert "W6" not in _codes(_check())
    html = HTML.replace("「我們明年的封裝產能要比今年多一倍以上」", "「我們明年的封裝產能要比今年多三倍以上」")
    assert "W6" in _codes(_check(html))
    assert "沒核引號" in _messages(_check(corpus=None), "W6")
    english = _inject("<p>\"we will double our packaging capacity next year\"<span class=\"src\" data-src=\"買方\">買方</span></p>")
    assert "W6" in _codes(_check(english))


def test_w6_ellipsis_means_each_part_is_checked() -> None:
    html = HTML.replace("「我們明年的封裝產能要比今年多一倍以上」", "「我們明年的封裝產能…多一倍以上，設備的訂單已經陸續下出去」")
    assert "W6" not in _codes(_check(html))


def test_w7_w8_w9() -> None:
    bare = HTML.replace("<span class=\"src\" data-src=\"自述\">自述</span>。維修與耗材", "。維修與耗材")
    assert "q2" in _messages(_check(bare), "W7")
    assert "W8" in _codes(_check(decl=_decl(key_question=5)))       # 第 5 題自評是 half
    assert "W8" not in _codes(_check())
    assert "W9" in _codes(_check(_inject("<p>這一條已登記<span class=\"src\" data-src=\"推一步\">推一步</span></p>")))


def test_findings_line_for_the_ledger() -> None:
    finding = sp.Finding("W3", "同一個數字出現 4 次以上", ("3300萬美元 ×4",))
    assert finding.line() == "W3 同一個數字出現 4 次以上（1 處）"
    assert not finding.is_error and sp.Finding("E1", "x").is_error

# ---------------------------------------------------------------- v4：一條主線（skill「頁面 v4」，2026-12-08）

_BLOCK = re.compile(r"<(header|section|details) id=\"([^\"]+)\"[^>]*>.*?</\1>\n", flags=re.S)


def _reorder(html: str, order) -> str:
    """把範例頁的節照 `order` 重排（內容一字不動）。"""
    blocks = {m.group(2): m.group(0) for m in _BLOCK.finditer(html)}
    assert set(blocks) == set(order), sorted(set(blocks) ^ set(order))
    head, tail = html.index(">", html.index("<article")) + 2, html.rindex("</article>")
    return html[:head] + "".join(blocks[sid] for sid in order) + html[tail:]


V4_HTML = _reorder(HTML, sp.MAIN_LINE_IDS)
V4_DECL = {**DECL, "checklist_version": "v4"}


def test_v4_sections_follow_the_main_line_and_old_pages_keep_their_order() -> None:
    """節序照宣告的版本核：v4 的頁照主線（夢多大 → 對手、買方、技術岔路 → 夢醒），v2／v3 的頁照題號——帳上的舊頁照收。"""
    assert "E2" not in _codes(_check(V4_HTML, V4_DECL))
    assert "順序不對" in _messages(_check(V4_HTML), "E2")                     # 宣告 v3、卻照主線排
    assert "順序不對" in _messages(_check(HTML, V4_DECL), "E2")               # 宣告 v4、卻照題號排
    assert sp.MAIN_LINE_IDS.index("q6") < sp.MAIN_LINE_IDS.index("q7") < sp.MAIN_LINE_IDS.index("q8") \
        < sp.MAIN_LINE_IDS.index("q5") < sp.MAIN_LINE_IDS.index("q12")
    assert set(sp.MAIN_LINE_IDS) == set(sp.SECTION_IDS)                       # id 不變：APP 的灰框照 id 接、自評照題號


def test_materialize_check_accepts_either_order_but_not_any_order() -> None:
    """物化那一道沒有宣告：兩種節序都收（舊頁不因改版從 APP 消失），其他順序照樣擋。"""
    assert sp.fragment_problems(V4_HTML) == [] and sp.fragment_problems(HTML) == []
    shuffled = _reorder(HTML, [*sp.MAIN_LINE_IDS[:5], "q7", "q6", *sp.MAIN_LINE_IDS[7:]])
    assert "順序不對" in "\n".join(f.message for f in sp.fragment_problems(shuffled) if f.code == "E2")


def _v4_inject(snippet: str, sid: str = "q4") -> str:
    where = re.search(rf"<section id=\"{sid}\">\n<h2>[^<]*</h2>", V4_HTML).group(0)
    return V4_HTML.replace(where, where + "\n" + snippet, 1)


def _src(text: str) -> str:
    return f"<p>{text}<span class=\"src\" data-src=\"推一步\">推一步</span></p>"


def _samples(result: sp.PageCheck, code: str) -> str:
    return "\n".join(s for f in result.findings if f.code == code for s in f.samples)


def test_v4_length_warnings_list_the_longest_first() -> None:
    """W11 節太長、W12 段太長、W13 一段數字太多——只量 v4；照長短由長到短列（使用者：「過長的段落優先檢視」）。"""
    long_para, longer_para = _src("甲" * 130), _src("乙" * 150)
    dense = _src("營收 1 億元、2 億元、3 億元、4 億元、5 億元")
    html = _v4_inject(long_para + longer_para + dense + _src("丙" * 100) * 3)
    found = _check(html, V4_DECL)
    assert "#q4" in _samples(found, "W11")
    w12 = next(f for f in found.findings if f.code == "W12")
    assert w12.samples[0].startswith("155 字｜#q4｜乙") and w12.samples[1].startswith("135 字｜#q4｜甲")  # 來源小標（推一步）算 5 字
    assert "5 個｜#q4" in next(f for f in found.findings if f.code == "W13").samples[0]
    assert not {"W11", "W12", "W13"} & set(_codes(_check(_inject(long_para + longer_para + dense))))   # v3 的頁不量


def test_v4_title_and_hero_have_their_own_caps() -> None:
    long_title = V4_HTML.replace(re.search(r"<h1>[^<]*</h1>", V4_HTML).group(0), "<h1>" + "標" * 41 + "</h1>")
    assert "41 字｜標題" in _samples(_check(long_title, V4_DECL), "W12")
    hero_p = re.findall(r"<p>[^<]*</p>", V4_HTML.split("</header>")[0])[0]
    at_cap = V4_HTML.replace(hero_p, "<p>" + "頁" * 160 + "</p>", 1)
    over = V4_HTML.replace(hero_p, "<p>" + "頁" * 161 + "</p>", 1)
    assert "W12" not in _codes(_check(at_cap, V4_DECL))                     # 頁首一段 160 字是上限、不是 120
    assert "161 字｜#hero" in _samples(_check(over, V4_DECL), "W12")


def test_v4_chart_labels_do_not_count_toward_a_section_but_captions_and_tables_do() -> None:
    labels = "".join(f"<text x=\"10\" y=\"{20 + i}\">{'圖' * 30}</text>" for i in range(30))
    chart = f"<figure><svg viewBox=\"0 0 360 200\">{labels}</svg><figcaption>短</figcaption></figure>"
    assert "W11" not in _codes(_check(_v4_inject(chart), V4_DECL))           # 圖上 900 個字：一眼掃過，不算
    caption = "<figure><svg viewBox=\"0 0 360 20\"></svg><figcaption>" + "說" * 700 + "</figcaption></figure>"
    assert "#q4" in _samples(_check(_v4_inject(caption), V4_DECL), "W11")
    table = "<table><tr><td><p>" + "表" * 700 + "</p></td></tr></table>"
    found = _check(_v4_inject(table), V4_DECL)
    assert "#q4" in _samples(found, "W11") and "W12" not in _codes(found)   # 表算節長、不算段長（格子裡包了 <p> 也一樣）
    events = ("<figure><svg viewBox=\"0 0 360 20\"></svg><ol class=\"events\"><li>" + "事" * 130
              + "</li></ol><figcaption>短</figcaption></figure>")
    assert "W12" not in _codes(_check(_v4_inject(events), V4_DECL))         # 股價圖下的事件清單由節長管、不算段長


def test_v4_counts_the_whole_page_and_repeats_from_three() -> None:
    found = _check(V4_HTML, V4_DECL)
    assert "4,000 到 8,000" in _messages(found, "W1")                        # 範例頁 1,259 字：照 v4 的尺是太少
    line = _src("營收 3,300 萬美元")
    assert "3300萬美元 ×3" in _samples(_check(_v4_inject(line * 3), V4_DECL), "W3")
    assert "W3" not in _codes(_check(_inject(line * 3)))                     # v3 照舊從四次才亮


# ---------------------------------------------------------------- 每頁都一樣的話（Phase 9C 修訂 A9，2026-12-09）
# 使用者 12-09：「已反映…到底是反映到哪一年」「四格的說明每一頁都一樣」——回饋收成每一頁都適用的規則（E7／E8），
# 九頁照規則換版當驗證。

@pytest.mark.parametrize("sentence, flagged", [
    ("市場已反映 AI 光通訊的成長。", True),                                    # 9 頁 12-09 前都有這種句子
    ("股價已定價了大部分的好消息。", True),
    ("現價已反映到 2027 年的共識，長約做滿那一段沒算進去。", False),
    ("現價大致只結帳到 FY27 的共識。", False),                                # FY 兩位數也算寫了年份
    ("已定價嗎？這一題看三條線卡。", False),                                  # 問句「已定價嗎」不是主張
])
def test_e7_a_priced_claim_must_say_up_to_which_year(sentence: str, flagged: bool) -> None:
    found = _check(_inject(_src(sentence)))
    assert ("E7" in _codes(found)) is flagged
    if flagged:
        assert sentence[:10] in _samples(found, "E7") and found.errors


@pytest.mark.parametrize("sentence, flagged", [
    ("四格是：沒人數、已反映、深挖有機會、共識的岔路。", True),
    ("這一檔落在沒人數與深挖有機會之間，不是已反映。", True),                  # 三個格名同句＝在解釋框架
    ("四格的兩條軸是：數得出來嗎、市場知道嗎。", True),
    ("這一檔落在深挖有機會那一格：營收的岔路在 2027 年的長約。", False),       # 只說在哪一格、為什麼——照寫
])
def test_e8_a_sentence_explaining_the_four_cells_is_refused(sentence: str, flagged: bool) -> None:
    found = _check(_inject(_src(sentence)))
    assert ("E8" in _codes(found)) is flagged


def test_e7_e8_skip_the_svg_and_the_off_page_system_gap_section() -> None:
    claim = "市場已反映 AI 光通訊的成長。"
    chart = f"<figure><svg viewBox=\"0 0 360 20\"><text x=\"1\" y=\"10\">{claim}</text></svg><figcaption>短</figcaption></figure>"
    assert not {"E7", "E8"} & set(_codes(_check(_inject(chart))))            # 圖上的字不看（同 W11）
    gap = _inject(_src(claim), where="<section id=\"system-gap\">")
    assert "E7" not in _codes(_check(gap))                                    # 「和系統對不上的」不上頁


def test_mutation_e7_is_what_flags_the_yearless_claim(monkeypatch) -> None:
    html = _inject(_src("市場已反映 AI 光通訊的成長。"))
    monkeypatch.setattr(sp, "priced_claims_without_year", lambda text: [])
    assert "E7" not in _codes(_check(html))


def test_e8_cross_page_flags_only_sentences_in_two_or_more_other_pages() -> None:
    root = sp.parse_fragment(HTML)[0]
    mine = sp.prose_sentences(root)
    assert mine and all(sp.visible_chars(s) >= sp.SHARED_SENTENCE_MIN_CHARS for s in mine)
    shared = mine[0]
    assert sp.shared_sentence_problems(root, {"AAA": [shared]}) == []          # 只和一頁一樣：不算
    (finding,) = sp.shared_sentence_problems(root, {"AAA": [shared], "BBB": [shared], "CCC": ["別的話"]})
    assert finding.code == "E8" and "AAA、BBB" in finding.samples[0]
    assert sp.shared_sentence_problems(root, {}) == []
