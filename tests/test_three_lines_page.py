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
def test_card_splits_into_four_blocks_keyed_by_the_story_section(name: str) -> None:
    """修訂 A5（2026-12-08 先訂一版）：卡拆成四塊、各接在夢多大、對手、買方、夢醒後面——鍵照 `CARD_BLOCK_PLACES`，
    每一塊各自過白名單；四塊合起來就是整張卡的內容（同一批函式產生），只少了「兩面旗」那個總標題。"""
    view = card(name)
    blocks = page.card_blocks(view)
    assert list(blocks) == [key for key, _title in page.CARD_BLOCK_PLACES] == ["q6", "q7", "q8", "q12"]
    for key, html_text in blocks.items():
        root, findings = story_page.parse_fragment(html_text)
        assert not findings and not story_page.whitelist_problems(root), key
        assert html_text.startswith('<article class="tl-card">') and html_text.endswith("</article>")
    assert "<header>" in blocks["q6"] and "營收" in blocks["q6"] and 'class="tl-more"' in blocks["q6"]
    assert "<b>供給時鐘</b>" in blocks["q7"] and "週期高峰利潤" not in blocks["q7"]
    assert ">訂單<" in blocks["q8"] and ">現金<" not in blocks["q8"]
    assert ">現金<" in blocks["q12"] and ">股權<" in blocks["q12"] and "<b>週期高峰利潤</b>" in blocks["q12"]
    whole = page.card_fragment(view)
    pieces = re.compile(r'<p class="tl-main">.*?</p>|<b>週期高峰利潤</b>|<b>供給時鐘</b>|<figure>.*?</figure>'
                        r'|<ul class="tl-gaps">.*?</ul>', flags=re.S)  # 缺口段也要在（結案 R2 F6）
    assert "<h3>① 撿錯掉到哪、③ 做滿到哪</h3>" in blocks["q6"] and "<h3>② 現價已經結帳多少</h3>" in blocks["q6"]  # 兩條線都在夢多大
    assert sorted(pieces.findall("".join(blocks.values()))) == sorted(pieces.findall(whole))  # 一塊不少、一塊不重複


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
    names = [words for _x, anchor, words, _size in texts(figure) if anchor == "start" and _size != FONT_SIZES["tl-ax"]]
    assert names[0] == "FY2026 實績" and names[1].startswith("公司指引") and names[2].startswith("明年共識營收")
    assert names[3].startswith("現價要求｜常態淨利率 20–26%") and names[4].startswith("現價要求｜共識淨利率 24%")
    assert names[5] == "做滿：新機台放量"
    assert figure.count('<rect class="tl-hi"') == 2  # 只有「現價要求」那兩列標色
    paid = view["lines"]["paid_for"]
    low, high = paid["asked_revenue_normal_margin"]["value"]["low"], paid["asked_revenue_normal_margin"]["value"]["high"]
    assert f"{page._trim(f'{low / 1e8:.2f}')}–{page._trim(f'{high / 1e8:.2f}')}億" in figure
    fragment = page.card_fragment(view)
    for item in paid["versus"]:
        span = item["normal_margin"]["value"]
        assert f'{span["low"]:.2f}–{span["high"]:.2f} 倍' in fragment


def test_the_top_row_says_which_year_the_price_pays_for_and_what_the_ceiling_needs_beyond_consensus() -> None:
    """2026-12-09 使用者讀①：「為何這邊說長約內容已定價 但三條線那邊說長約做滿能到2x?」「已定價跟三條線需不需要合成一張」——
    個股頁頂端一列：② 現價要的營收是「明年（哪個會計年度、到哪一天）」共識的幾倍；③ 每個做滿情境要的營收與淨利率，各自和
    明年共識、卡上逐年財報並排（只比大小、不算差幾成；更遠年度的共識卡上沒有就照說）。夾具 A 是 COHR 的形狀。"""
    view = card("CASE.A")
    summary = page.card_summary(view)
    paid = next(item for item in view["lines"]["paid_for"]["versus"] if item["reference"] == "consensus_revenue")
    assert paid["fiscal_period_end"] == "2028-06-30"
    assert summary["paid"].startswith(f"現價要的營收＝明年（FY2028，到 2028-06）共識營收的 {page._ratio_span(paid['normal_margin']['value'])}")
    assert "跨過 1" in summary["paid"]                       # 0.78–1.03：照印出來的兩位小數判
    (ceiling,) = summary["ceilings"]
    assert ceiling["name"] == "長約滿載" and ceiling["ratio"] == page._ratio_span(view["lines"]["ceiling"][0]["ratio"]["value"])
    revenue, margin = ceiling["needs"]
    assert revenue == "營收 200–220億，高於明年共識的 155.5億；更遠年度的共識卡上沒有"
    assert margin.startswith("淨利率 22–25%，高於明年共識的 20%；卡上財報 FY2022–FY2026 最高 7.08%（FY2022）")
    assert margin.endswith("沒有一年到過")
    # 同一句也在卡的「怎麼算的、每個情境要什麼條件」裡（卡單獨看也看得到；頂端與卡同一份字）
    assert f"和共識比｜{revenue}" in page.card_blocks(view)["q6"]
    # 共識落在區間裡、財報有一年到過：照說，不說「沒有一年到過」
    d = page.card_summary(card("CASE.D"))["ceilings"][0]["needs"][1]
    assert "明年共識的 33.5% 在這個區間裡" in d
    b = page.card_summary(card("CASE.B"))
    assert "超過 1" in b["paid"] and not b["ceilings"][0]["needs"][1].endswith("沒有一年到過")   # 財報最高 50% > 26%
    for text in (summary["floor"], summary["paid"], revenue, margin):
        assert "目標價" not in text and "值多少" not in text


def test_the_top_row_says_why_when_a_line_cannot_be_computed() -> None:
    market = fx.case_market("CASE.A")
    market["price"] = {"absence_kind": "upstream_unavailable", "reason": "快照沒有現價"}
    summary = page.card_summary(card("CASE.A", market=market))
    assert summary["floor"].startswith("算不出來：缺現價") and summary["paid"].startswith("現價要的營收算不出來：缺現價")
    assert summary["ceilings"][0]["ratio"] is None and summary["ceilings"][0]["reason"].startswith("缺現價")


def test_revenue_ladder_names_both_ends_even_at_a_fixed_margin() -> None:
    # 截圖的兩列看起來都是 8%，其實一個是取整的假設，一個是未取整的共識。
    view = card("CASE.B")
    view["basis"]["normal_multiple"].update(low=12, high=16)
    view["basis"]["normal_net_margin"].update(low=.055, high=.08)
    paid = view["lines"]["paid_for"]
    paid["asked_revenue_normal_margin"]["value"].update(low=60.34e8, high=117e8)
    consensus = paid["asked_revenue_consensus_margin"]
    consensus["detail"]["consensus_net_margin"] = .080266432
    consensus["value"].update(low=60.14e8, high=80.19e8)
    html = page.ladder_figure(view)
    visible = " ".join(t for _, _, t, _ in texts(html))
    assert "常態淨利率 5.5–8%" in visible and "共識淨利率 8.03%" in visible
    assert "60.34–117億" in visible and "60.14–80.19億" in visible
    assert "左 16 倍 × 8%　右 12 倍 × 5.5%" in visible
    assert "只換本益比　左 16 倍　右 12 倍" in visible
    assert "tl-hi-soft" not in html and "tl-bar-soft" not in html
    points = [float(n) for n in re.findall(r'<circle class="tl-hi" cx="([\d.]+)"', html)]
    assert len(points) == 4 and 0 < points[2] <= points[0] < points[3] < points[1] <= page.WIDTH - 3.5
    consensus["value"]["low"] = 60.34e8
    aligned = re.findall(r'<circle class="tl-hi" cx="([\d.]+)"', page.ladder_figure(view))
    assert aligned[0] == aligned[2]


def test_source_hints_follow_each_factor_and_do_not_replace_reasons() -> None:
    spec = fx.case_spec("CASE.A")
    case = spec["ceiling"][0]
    case["revenue"]["reason"] = "【運算增三成／運算增四成】兩個部門分別試算"
    case["net_margin"]["reason"] = "【<實績>】使用已公布數字"
    spec["normal"]["multiple"]["reason"] = "【高獲利年／五年中位】原始比較"
    view = card("CASE.A", spec=spec)
    html = "".join(page._how_table(view)).split("③ ")[-1]
    rows = html.split("<details>")[0]
    assert '200億<br><span class="tl-sub">運算增三成</span>' in rows
    assert '220億<br><span class="tl-sub">運算增四成</span>' in rows
    assert rows.count("&lt;實績&gt;") == 2 and "<實績>" not in html
    assert '15 倍<br><span class="tl-sub">高獲利年' in rows
    assert '18 倍<br><span class="tl-sub">五年中位' in rows
    assert "原始比較" in html and "兩個部門分別試算" in html and "【" not in html
    assert "左 運算增三成　右 運算增四成" in page.ladder_figure(view)
    for reason in ("舊理由", "【三／項／多】", "【／空】", "【不完整"):
        assert page._hints(reason) == ("", "") and page._without_hint(reason) == reason


def test_price_changes_do_not_use_pe_units_or_round_away_small_moves() -> None:
    assert [page._change(x) for x in (0.61, 0.999, 1, 1.001, 1.83, 2)] == [
        "−39%", "低不到 1%", "持平", "高不到 1%", "+83%", "+100%"]


def test_ratios_of_a_hundred_or_more_drop_the_decimals() -> None:
    # 共識淨利率趨近零時倍數上百；兩位小數撐出 320 寬的橫捲（IQE.L 2026-12-19）
    assert page._ratio_span({"low": 454.5454, "high": 666.666}) == "455–667 倍"
    assert page._ratio_span({"low": 1.3249, "high": 4.851}) == "1.32–4.85 倍"
    assert page._ratio_span({"low": 12.3456, "high": 99.994}) == "12.35–99.99 倍"


def test_visible_endpoints_pair_the_right_inputs_and_reverse_only_for_required_revenue() -> None:
    view = card("CASE.A")
    original = copy.deepcopy(view)
    q6 = page.card_blocks(view)["q6"]
    # 情境間可以有各自的摺疊，所有乘式仍須不展開就讀得到。
    visible = re.sub(r"<details>.*?</details>", "", q6, flags=re.S)
    direct, reverse = visible.split("<h3>①")[1].split("<h3>②")
    assert '200億</td><td>22%</td><td>15 倍</td><td class="r"><b>+37%' in direct
    assert '220億</td><td>25%</td><td>18 倍</td><td class="r"><b>+106%' in direct
    assert '本益比</th><td class="r">18 倍</td><td class="r">15 倍' in reverse
    assert '常態淨利率</th><td class="r">22%</td><td class="r">20%' in reverse
    assert '所需營收</th><td class="r">121.5億</td><td class="r">160.4億' in reverse
    assert '共識淨利率 20%<br>所需營收</th><td class="r">133.7億</td><td class="r">160.4億' in reverse
    summary = page.card_summary(view)["paid"]
    assert "常態淨利率 20–22%" in summary and "共識淨利率 20%" in summary and "0.86–1.03 倍" in summary
    assert view == original


def test_each_scenario_carries_its_own_reasons_and_only_inherits_the_actual_multiple_used() -> None:
    spec = fx.case_spec("CASE.C")
    first, second = spec["ceiling"]
    first["revenue"]["reason"] = "第一條 <不可當標籤>"
    second["revenue"]["reason"] = "第二條廠房面積"
    second["multiple"] = {**spec["normal"]["multiple"], "reason": "另取同樣的倍數"}
    spec["floor"].pop("multiple", None)
    spec["normal"]["multiple"]["reason"] = "共用理由"
    view = card("CASE.C", spec=spec)
    original = copy.deepcopy(view)
    html = "".join(page._how_table(view))
    floor, a, b = html.split("③ ")
    assert "沿用常態區間下緣。共用理由" in floor
    assert a.index("20億</td>") < a.index("只變本益比") < a.index("第一條 &lt;不可當標籤&gt;")
    assert "沿用常態區間。共用理由" in a and "另取同樣的倍數" not in a
    assert "第二條廠房面積" in b and "第一條" not in b and "共用理由" not in b
    assert "另取同樣的倍數" in b and "第二條廠房面積" not in a
    assert view == original


def test_multiple_factors_change_together_and_missing_price_keeps_the_reasons() -> None:
    view = card("CASE.A")
    assert "同時改變營收、淨利率、本益比" in "".join(page._how_table(view))
    market = fx.case_market("CASE.A")
    market["price"] = {"absence_kind": "upstream_unavailable", "reason": "沒有收盤價"}
    missing = card("CASE.A", market=market)
    last = "".join(page._how_table(missing)).split("③ ")[-1]
    assert "廠房做滿" in last and "新產能如期開出" in last
    assert "<td>22%</td>" not in last and "同時改變" not in last


def test_endpoints_use_stored_outputs_collapse_single_values_and_keep_missing_data_visible() -> None:
    view = card("CASE.C")
    ceiling = view["lines"]["ceiling"][0]["ratio"]
    ceiling["detail"]["multiple"] = {"low": 14, "high": 14}
    ceiling["value"] = {"low": 1.17, "high": 1.17}  # 呈現端不重算
    fragment = page.card_fragment(view)
    assert fragment.count('20億</td><td>18%</td><td>14 倍</td><td class="r"><b>+17%') == 1
    assert '25億</td><td>19%</td><td>18 倍' in fragment
    market = fx.case_market("CASE.A")
    market["eps_next"]["value"] = -1
    missing = card("CASE.A", market=market)
    assert "<br>所需營收" not in page.card_fragment(missing)
    assert "若維持共識淨利率" not in page.card_summary(missing)["paid"]
    assert "明年共識 EPS ≤ 0" in page.card_fragment(missing)
    market["price"] = {"absence_kind": "upstream_unavailable", "reason": "快照沒有現價"}
    no_price = page.card_fragment(card("CASE.A", market=market))
    assert "支撐現價的條件" not in no_price and "缺現價" in no_price


def test_a_wrapped_name_is_not_cut_inside_a_number() -> None:
    """沒有好斷點時不從數字中間切開（2026-12-09 卡進 APP 手機寬自檢，3167.TW：「常態淨利率 9.9–14.」｜「1%」）——退到那串數字的開頭。"""
    from alpha.story_kit import text_width

    text = "甲乙丙丁戊己庚辛壬癸 12.3–45.6%"
    width = text_width("甲乙丙丁戊己庚辛壬癸 12.3–45", page._NAME) + 0.1     # 照寬度會切在「45」之後
    assert page._wrap(text, width) == ["甲乙丙丁戊己庚辛壬癸", "12.3–45.6%"]
    assert page._wrap("甲乙丙、丁戊己庚辛壬癸子丑寅卯", text_width("甲乙丙、丁戊己庚辛", page._NAME))[0] == "甲乙丙、丁戊己庚辛"


def test_long_scenario_names_wrap_instead_of_being_cut() -> None:
    """情境名要和故事第 6 題同一組字（Step 9B.4 定版）：放不下折成兩行、不截斷；折了的那一列往下長，長條不壓到第二行字。"""
    name = "現有產能做滿兩波調價都落地而且第二代布占比過半"
    spec = fx.case_spec("CASE.C")
    spec["ceiling"][0]["name"] = name
    view, short = card("CASE.C", spec=spec), card("CASE.C")
    for draw in (page.lines_figure, page.ladder_figure):
        figure = draw(view)
        assert "…" not in figure.split("</title>")[1]
        found = texts(figure)
        ys = re.findall(r'<text x="[\d.\-]+" y="([\d.\-]+)"', figure)
        starts = [(words, float(y)) for (_x, anchor, words, _size), y in zip(found, ys) if anchor == "start"]
        pairs = [(a, b) for a, b in zip(starts, starts[1:]) if name in a[0] + b[0]]
        assert len(pairs) == 1 and pairs[0][1][1] - pairs[0][0][1] == page._LINE, starts  # 第二行緊接在下面
        second_y = pairs[0][1][1]
        bars = [float(y) for y in re.findall(r'<rect class="(?:tl-track|tl-hi|tl-bar)[^"]*"[^>]*y="([\d.]+)"', figure)]
        bars += [float(y) for y in re.findall(r'<path class="(?:tl-hi|tl-bar)[^"]*" d="M[\d.\-]+,([\d.\-]+)', figure)]  # 單點畫成 path
        assert bars
        assert all(not (second_y - 12 < y < second_y + 3) for y in bars)  # 長條不壓在第二行字上
        height = lambda svg: float(re.search(r'viewBox="0 0 [\d.]+ ([\d.]+)"', svg).group(1))
        assert height(figure) == height(draw(short)) + page._LINE


def test_text_stays_inside_the_figure() -> None:
    long_name = ("一個名字很長很長的做滿情境用來確認放不下的時候先折成兩行"
                 "第二行還是放不下才截斷而不是疊到數字上也不會一直往下長成三行四行")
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


def test_unissued_shares_and_concentration_period_say_which_kind() -> None:
    """2026-12-08 試排 B：卡上的稀釋是「還沒發的」股數（故事講的多半是已經發的，並排會讀成矛盾）；集中度寫明全年還是單季。"""
    spec = fx.case_spec("CASE.C")
    spec["orders"]["top_customer_share"]["fiscal_label"] = "2026Q3 單季"
    fragment = page.card_fragment(card("CASE.C", spec=spec))
    assert "最大客戶 12%（2026Q3 單季）" in fragment
    spec = fx.case_spec("CASE.A")  # 夾具的稀釋股數都是「沒有」：補一格還沒發的股數
    spec["ownership"]["dilutive_shares"] = fx.fact("1,500,000", 1.0, label="Dilutive effect of stock options",
                                                   doc="library/raw/case_a_10k.md", currency=None, period_end=None)
    view = card("CASE.A", spec=spec)
    assert view["traps"]["ownership"]["dilutive_shares"]["form"] == "fact"
    plain = page.card_fragment(view)
    assert "還沒發的股數 <b>+" in plain and "還沒發的 " in plain and "稀釋 <b>" not in plain
    assert "可轉債、權證、選擇權、RSU" not in plain  # 只報實際納入的股數，不能暗示所有工具都已計入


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
    assert "分析師預估的淨利率由共識 EPS" in fragment and "分析師預估的淨利率由共識 EPS" not in gone  # 口徑標出來（2026-12-08 照推薦）；算不出來就不標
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


def test_the_app_carries_the_card_css_word_for_word() -> None:
    """Phase 9C Step 9C.2：卡的四塊嵌進 APP 個股頁的故事裡——樣式跟著放進 `webapp/static/story.css`，夾在頭尾標記中間、
    和 `CARD_CSS` 一字不差（唯一的家仍是 `CARD_CSS`；APP 那一份是貼上的，這條測試讓兩份不會分岔）。"""
    css = (ROOT / "webapp" / "static" / "story.css").read_text(encoding="utf-8").replace("\r\n", "\n")
    begin = css.index("三條線賠率卡（Phase 9C Step 9C.2）")
    start = css.index("*/", begin) + len("*/")
    end = css.index("/* ---------- 三條線賠率卡 結束 ---------- */")
    assert css[start:end].strip() == page.CARD_CSS.strip()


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
