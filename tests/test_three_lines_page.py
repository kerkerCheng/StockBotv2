"""三條線做深卡的 HTML 版（`alpha/three_lines_page.py`；Phase 9B Step 9B.3）。

守的是這幾件：片段過故事頁的白名單（之後整塊嵌進 APP 個股頁的故事裡不必另寫一套）、沒有行內樣式與 script、固定的「不是什麼」不印而這張卡自己的
缺口照印、卡上的數就是 view 的數（這一層不做三條線的算術）、缺席分得出「沒有」和「查不到」、單檔網頁的色票等於 APP 的。
"""
from __future__ import annotations

import copy
import re
from pathlib import Path

import pytest

from alpha import three_lines as core
from alpha import three_lines_page as page
from alpha.narrative import story_page
from tests import fixtures_three_lines as fx

ROOT = Path(__file__).resolve().parents[1]


def card(name: str = "CASE.A", *, spec=None, market=None) -> dict:
    return core.compute_card(spec if spec is not None else fx.case_spec(name), market or fx.case_market(name))


FONT_SIZES = {"tl-v": 14, "tl-n": 13, "tl-ax": 11}  # 和 CARD_CSS 裡的字級一樣（下面有一條測試釘著）


def texts(fragment: str) -> list[tuple[float, str, str, int]]:
    """片段裡每個 svg 字：(x, 對齊, 字, 字級)。"""
    found = re.findall(r'<text x="([\d.\-]+)" y="[\d.\-]+"(?: text-anchor="(\w+)")? class="([^"]+)">([^<]*)</text>', fragment)
    return [(float(x), anchor or "start", words, next(FONT_SIZES[c] for c in cls.split() if c in FONT_SIZES))
            for x, anchor, cls, words in found]


# ---------------------------------------------------------------- 片段能放上 APP

@pytest.mark.parametrize("name", fx.case_names())
def test_fragment_passes_the_story_page_whitelist(name: str) -> None:
    fragment = page.card_fragment(card(name))
    root, findings = story_page.parse_fragment(fragment)
    assert not findings, findings
    assert not story_page.whitelist_problems(root), story_page.whitelist_problems(root)
    assert fragment.startswith('<article class="tl-card">') and fragment.endswith("</article>")


@pytest.mark.parametrize("name", fx.case_names())
def test_no_inline_style_no_script_no_outside_link(name: str) -> None:
    view = card(name)
    fragment, whole = page.card_fragment(view), page.card_page(view)
    for text in (fragment, whole):
        assert "style=" not in text and "<script" not in text and "http" not in text and "<link" not in text
    assert "<style" not in fragment and whole.count("<style>") == 1


def test_same_view_gives_the_same_bytes() -> None:
    view = card("CASE.D")
    assert page.card_fragment(view) == page.card_fragment(copy.deepcopy(view))
    assert page.card_page(view, theme="dark") == page.card_page(copy.deepcopy(view), theme="dark")


# ---------------------------------------------------------------- 警示：固定的不印、這張卡自己的照印

def test_fixed_reminders_stay_out_but_this_cards_gaps_stay_in() -> None:
    """2026-12-07 使用者：「前提警示太多 其實我不會細看 講重要的就好」——每張卡都一樣的那幾條不印（view 與文字卡照樣帶）。"""
    view = card("CASE.A")  # 夾具 A 是淨負債：卡上有它自己的缺口
    fragment = page.card_fragment(view)
    assert view["caveats"] and all(note in core.render_card(view) for note in core.CARD_THIS_IS_NOT)
    for note in core.CARD_THIS_IS_NOT:
        assert note not in fragment and note.split("：")[0] not in fragment
    for caveat in view["caveats"]:
        title, _mark, rest = caveat.partition("：")
        assert f"<b>{title}</b>" in fragment and rest in fragment
    assert 'class="tl-gaps"' in fragment and 'class="tl-gaps"' not in page.card_fragment(card("CASE.B"))


def test_stale_price_and_explained_differences_are_said_once_up_front() -> None:
    view = card("CASE.B")
    view["stale"] = {"state": "fresh", "price": {"stale": True, "age_days": 30, "as_of": "2026-11-07", "stale_after_days": 14}}
    view["check_summary"] = {"reconciliation": [{"item": "cash", "label": "現金", "status": "mismatch",
                                                 "best": {"rel_diff": 0.4}, "explain": "快照含受限現金"}], "explained": {}}
    fragment = page.card_fragment(view)
    assert "現價是 30 天前（2026-11-07）的舊價" in fragment
    assert "寫卡時有 1 項核對差異是寫了說明才收的" in fragment and "快照含受限現金" in fragment


# ---------------------------------------------------------------- 卡上的數就是 view 的數

@pytest.mark.parametrize("name", fx.case_names())
def test_three_lines_sit_side_by_side_with_the_views_numbers(name: str) -> None:
    view = card(name)
    figure = page.lines_figure(view)
    floor = view["lines"]["floor"]["value"]
    assert f'{floor["low"]:.2f}' in figure and f'{floor["high"]:.2f}' in figure
    for row in view["lines"]["ceiling"]:
        span = row["ratio"]["value"]
        expected = f'{span["low"]:.2f} 倍' if span["low"] == span["high"] else f'{span["low"]:.2f}–{span["high"]:.2f} 倍'
        assert expected in figure and row["name"] in figure
    assert figure.count('class="tl-track"') == 1 + len(view["lines"]["ceiling"])
    assert figure.count('class="tl-now"') == figure.count('class="tl-track"')  # 每一列都有現價（1 倍）那根刻度
    assert "現價" in figure
    # 並排、不相除：沒有「幾比一」、沒有把上檔除以下檔的字
    fragment = page.card_fragment(view)
    assert not re.search(r"\d\s*[:：]\s*1(?!\d)", fragment) and "賠率 " not in fragment and "目標價" not in fragment


def test_only_the_observed_price_is_a_per_share_number() -> None:
    view = card("CASE.A")
    fragment = page.card_fragment(view)
    assert fragment.count("244.30") == 1 and "現價 244.30 USD（2026-12-04）" in fragment
    assert "每股" not in fragment and "值多少" not in fragment


def test_paid_for_ladder_shows_the_asked_revenue_against_the_references() -> None:
    view = card("CASE.B")  # 夾具 B：有指引、有共識、兩把尺都算得出
    figure = page.ladder_figure(view)
    names = [words for _x, anchor, words, _size in texts(figure) if anchor == "start"]
    assert names[0] == "FY2026 實績" and names[1].startswith("公司指引") and names[2].startswith("明年共識營收")
    assert names[3].startswith("現價要求｜常態淨利率 20–26%") and names[4].startswith("現價要求｜共識淨利率 24%")
    assert names[5] == "做滿：新機台放量"
    assert figure.count('class="tl-hi"') == 2  # 只有「現價要求」那兩列標色
    paid = view["lines"]["paid_for"]
    low, high = paid["asked_revenue_normal_margin"]["value"]["low"], paid["asked_revenue_normal_margin"]["value"]["high"]
    assert f"{page._trim(f'{low / 1e8:.2f}')}–{page._trim(f'{high / 1e8:.2f}')}億" in figure
    fragment = page.card_fragment(view)
    for item in paid["versus"]:
        span = item["normal_margin"]["value"]
        assert f'{span["low"]:.2f}–{span["high"]:.2f} 倍' in fragment


def test_text_stays_inside_the_figure() -> None:
    long_name = "一個名字很長很長的做滿情境用來確認放不下的時候會截斷而不是疊到數字上"
    spec = fx.case_spec("CASE.C")
    spec["ceiling"][0]["name"] = long_name
    view = card("CASE.C", spec=spec)
    for size_class, size in FONT_SIZES.items():
        assert f".tl-card svg .{size_class} {{ font-size: {size}px;" in page.CARD_CSS
    for figure in (page.lines_figure(view), page.ladder_figure(view)):
        found = texts(figure)
        assert len(found) == figure.count("<text ")  # 每一個字都量到了
        for x, anchor, words, size in found:
            width = page.text_width(words, size) * 1.08
            left = x - width if anchor == "end" else x - width / 2 if anchor == "middle" else x
            assert left >= -1 and left + width <= page.WIDTH + 1, (words, left, width)
        rows: dict[str, list[tuple[float, float]]] = {}  # 同一行的字不疊在一起
        for (x, anchor, words, size), y in zip(found, re.findall(r'<text x="[\d.\-]+" y="([\d.\-]+)"', figure)):
            width = page.text_width(words, size) * 1.08
            left = x - width if anchor == "end" else x - width / 2 if anchor == "middle" else x
            rows.setdefault(y, []).append((left, left + width))
        for spans in rows.values():
            spans.sort()
            assert all(a[1] <= b[0] + 0.5 for a, b in zip(spans, spans[1:])), spans
        assert "…" in figure and long_name not in figure.split("</title>")[1]
        assert long_name in figure.split("</title>")[0]  # 全名在 aria-label 與 title


# ---------------------------------------------------------------- 缺席與旗

def test_absent_and_none_read_differently() -> None:
    fragment = page.card_fragment(card("CASE.A"))
    assert "前三大查不到" in fragment and "前三大查不到：只揭露最大客戶，沒有前三大合計" in fragment
    assert "贖回條款：沒有" in fragment and "沒有少數股權" in fragment
    assert "沒有：短期投資" in fragment and "受限現金：沒有" in fragment
    assert "部分可取消" in fragment and "mixed" not in fragment


def test_net_debt_card_says_cash_is_not_counted() -> None:
    view = card("CASE.A")
    assert view["basis"]["own_net_cash"]["value"] < 0
    fragment = page.card_fragment(view)
    assert "淨負債：三條線不計現金" in fragment and "沒有計入現金" in fragment


def test_lines_that_cannot_be_computed_say_so_instead_of_drawing() -> None:
    view = card("CASE.B")
    gone = {"key": "floor", "label": "安全墊", "value": None, "unit": "ratio", "absence_kind": "upstream_unavailable",
            "reason": "現價查不到", "detail": {}}
    view["lines"]["floor"] = gone
    figure = page.lines_figure(view)
    assert "算不出來" in figure and figure.count('class="tl-range') == len(view["lines"]["ceiling"])
    assert "① 安全墊算不出來：現價查不到" in page.card_fragment(view)
    paid = view["lines"]["paid_for"]
    why = "計入的現金已經不小於稀釋後市值——出價 ≤ 0，反推沒有定義"
    for key in ("asked_net_income", "asked_revenue_normal_margin", "asked_revenue_consensus_margin"):
        paid[key] = {"key": key, "value": None, "absence_kind": "method_not_applicable", "reason": why, "detail": {}}
    paid["versus"] = []
    fragment = page.card_fragment(view)
    assert f"算不出來：{why}" in fragment and "現價要求｜" not in fragment


@pytest.mark.parametrize("raised, chip, up_front", [(True, "撞車", True), (False, "沒撞", False), (None, "查不到", False)])
def test_supply_clock_states(raised, chip: str, up_front: bool) -> None:
    view = card("CASE.A")
    clock = dict(view["flags"]["supply_clock"], raised=raised)
    if raised is None:
        clock = {"raised": None, "absence_kind": "provider_missing", "reason": "對手新產能查不到：年報沒有給日期"}
    view["flags"]["supply_clock"] = clock
    fragment = page.card_fragment(view)
    assert f">{chip}</span>" in fragment
    assert ("供給時鐘撞車</span>" in fragment.split("</header>")[0]) is up_front  # 亮了才在卡頭講
    if raised is None:
        assert "對手新產能查不到：年報沒有給日期" in fragment
    else:
        assert "對手甲" in fragment and "2027-10-01" in fragment and "新產品通過客戶驗證" in fragment
        assert "w_fixture_rival" not in fragment  # watch 編號是查核用的，留在 json


def test_peak_margin_puts_three_numbers_side_by_side_without_a_light() -> None:
    """2026-12-08 使用者選 C：不亮燈、沒有門檻字樣；最新一年、分析師估明年、歷史中位數三列並排，逐年那張圖照畫。"""
    view = card("CASE.C")
    peak = view["flags"]["peak_margin"]
    fragment = page.card_fragment(view)
    block = fragment[fragment.index("<b>週期高峰利潤</b>"):]
    block = block[:block.index("</table>")]
    assert "門檻" not in block and "tl-chip" not in block and "週期高峰利潤</span>" not in fragment.split("</header>")[0]
    for name, value in (("最新一年", peak["latest"]["net_margin"]), ("分析師估", peak["consensus_next"]["net_margin"]),
                        ("歷史中位數", peak["baseline_median"])):
        assert f"<th>{name}</th>" in block and page._pct(value) in block, name
    assert "FY2028·4 家" in block and f"之前 {peak['baseline_years']} 年" in block
    negative = fx.case_market("CASE.C")
    negative["eps_next"]["value"] = -0.4
    gone = page.card_fragment(card("CASE.C", market=negative))
    assert "分析師估明年算不出來：明年共識 EPS ≤ 0" in gone  # 算不出來說為什麼，不補 0
    assert fragment.count('class="bar-alt"') == 2 and "最新一年" in fragment  # 圖例一格＋最新那一根
    assert fragment.count('class="bar"') == len(peak["series"]) - 1


# ---------------------------------------------------------------- 單檔網頁

def _app_tokens() -> dict[str, dict[str, str]]:
    """APP 樣式檔裡的色票：深色＝:root，淺色＝深色再套 prefers-color-scheme: light 那幾塊。"""
    css = (ROOT / "webapp" / "static" / "styles.css").read_text(encoding="utf-8")
    light_blocks = re.findall(r"@media \(prefers-color-scheme: light\) \{\s*:root \{(.*?)\}\s*\}", css, flags=re.S)
    rest = re.sub(r"@media \(prefers-color-scheme: light\) \{\s*:root \{.*?\}\s*\}", "", css, flags=re.S)
    pair = re.compile(r"(--[\w-]+):\s*([^;]+);")
    dark = {k: v.strip() for block in re.findall(r":root \{(.*?)\}", rest, flags=re.S) for k, v in pair.findall(block)}
    light = dict(dark)
    for block in light_blocks:
        light.update({k: v.strip() for k, v in pair.findall(block)})
    return {"dark": dark, "light": light}


def test_page_tokens_equal_the_apps() -> None:
    app = _app_tokens()
    for theme, tokens in page.PAGE_TOKENS.items():
        for name, value in tokens.items():
            assert app[theme].get(name) == value, f"{theme} {name}：單檔網頁 {value}、APP {app[theme].get(name)}"


def test_card_css_only_uses_tokens_the_page_defines() -> None:
    used = set(re.findall(r"var\((--[\w-]+)", page.CARD_CSS))
    own = set(re.findall(r"(--tl-[\w-]+)\s*:", page.CARD_CSS))
    for theme in ("dark", "light"):
        assert used - own <= set(page.PAGE_TOKENS[theme]), used - own - set(page.PAGE_TOKENS[theme])
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b|rgb\(", page.CARD_CSS)  # 顏色只用變數


def test_every_class_in_the_fragment_has_a_rule() -> None:
    classes = set()
    for name in fx.case_names():
        for value in re.findall(r'class="([^"]+)"', page.card_fragment(card(name))):
            classes.update(value.split())
    styled = set(re.findall(r"\.([A-Za-z][\w-]*)", page.CARD_CSS))
    assert classes <= styled, classes - styled


def test_page_theme_can_be_pinned() -> None:
    view = card("CASE.B")
    auto, dark, light = (page.card_page(view, theme=theme) for theme in ("auto", "dark", "light"))
    assert "prefers-color-scheme: light" in auto and "prefers-color-scheme" not in dark + light
    assert page.PAGE_TOKENS["dark"]["--bg"] in dark and page.PAGE_TOKENS["light"]["--bg"] in light
    assert page.PAGE_TOKENS["dark"]["--bg"] not in light
    assert auto.startswith("<!doctype html>") and '<meta name="viewport"' in auto and "<title>CASE.B 三條線賠率卡</title>" in auto
    with pytest.raises(ValueError):
        page.card_page(view, theme="sepia")
