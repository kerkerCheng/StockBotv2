"""故事頁的三張圖（Phase 8 plan 2026-11-26-001 Step 8.4b；`alpha.story_kit`）。

守三件事：
1. **三張圖的輸出各自過得了片段檢查**（寫入與物化兩道用的同一套規則）——圖是研究 session 貼進頁面的，過不了整頁就收不進帳；
   用到的 class 都在 story.css 裡有樣式（否則畫出來是黑塊或看不見）。
2. 同樣的輸入兩次輸出一字不差；空數列回一張寫明「沒有資料」的圖，不丟例外。
3. **讀圖不被騙**：股價是對數刻度（同樣的倍數同樣的高度）、畫到哪一天寫在圖上、那天之後的收盤與事件不畫；
   放不下的字換行、縮字或略過，不疊在一起。
"""
from __future__ import annotations

import itertools
import json
import re
from pathlib import Path

import pytest

from alpha import story_kit as kit
from alpha.narrative import story_page as sp

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "fixtures" / "story_page" / "ZZZZ"
HTML = (FIXTURE / "page.html").read_text(encoding="utf-8")
DECL = json.loads((FIXTURE / "page.json").read_text(encoding="utf-8"))
CORPUS = sp.normalize_for_match((FIXTURE / "source_excerpt.txt").read_text(encoding="utf-8"))
NAMES = {"co:zzzz_example": ["範例精密"], "co:pkg_a": ["封裝廠甲"], "co:pkg_b": ["封裝廠乙"]}

LADDER = kit.ladder_map([["範例精密（檢測機台）"], ["封裝廠甲", "封裝廠乙"], ["晶片設計公司（最終買家）"]],
                        focus="範例精密（檢測機台）")
BARS = kit.time_bars([("2023", 12.5), ("2024", 30.0), ("2025", None), ("2026E", 41.2)], "百萬美元",
                     highlight="2026E", highlight_label="公司財測")
PRICE = kit.price_log([("2025-01-02", 10.0), ("2025-06-02", 20.0), ("2025-12-01", 40.0), ("2026-03-02", 35.0)],
                      [("2025-06-02", "法說上調財測"), ("2026-03-02", "大客戶下單")], "2026-03-31", currency="美元")
GRID_ARGS = (["高階布", "一般布", "載板布"], ["範例精密", "對手甲", "對手乙（日本）", "大陸廠"],
             {("高階布", "範例精密"): "量產", ("高階布", "對手甲"): "量產", ("高階布", "對手乙（日本）"): "少量",
              ("一般布", "範例精密"): "量產", ("一般布", "大陸廠"): "量產", ("一般布", "對手甲"): "沒有",
              ("載板布", "範例精密"): "開發中"})
GRID = kit.maker_grid(*GRID_ARGS, focus="範例精密", bet="高階布")
CLOCK_ROWS = [("一般布的缺口（範例精密估）", "到 2027 上半年", "2027-01", "2027-06", "until"),
              ("對手甲新設備", "2026 年 12 月", "2026-12", "2026-12", "from"),
              ("範例精密泰國廠", "2027 下半年", "2027-07", "2027-12", "from")]
CLOCK = kit.supply_clock(CLOCK_ROWS, "2026-12-08", focus="範例精密泰國廠")
EMPTY = {
    "ladder": kit.ladder_map([]),
    "bars": kit.time_bars([], "億元"),
    "bars_all_missing": kit.time_bars([("2024", None)], "億元"),
    "price": kit.price_log([], [], "2026-01-01"),
    "price_all_after_cutoff": kit.price_log([("2026-02-01", 10.0)], [], "2026-01-01"),
    "grid": kit.maker_grid([], ["甲"], {}),
    "clock": kit.supply_clock([], "2026-12-08"),
}


def _embed(chart: str) -> str:
    """把圖放進範例頁 q6 那一節的標題後面。"""
    start = HTML.index('<section id="q6">')
    end = HTML.index("</h2>", start) + len("</h2>")
    return HTML[:end] + "\n" + chart + HTML[end:]


def _classes(chart: str) -> set[str]:
    return {c for value in re.findall(r'class="([^"]+)"', chart) for c in value.split()}


def _split_svg(chart: str) -> tuple[str, str]:
    """(svg 裡的, svg 外的)：圖下的編號清單是 HTML，樣式寫法和 svg 裡的不同。"""
    start, end = chart.index("<svg"), chart.index("</svg>") + len("</svg>")
    return chart[start:end], chart[:start] + chart[end:]


def _event_items(chart: str) -> list[tuple[str, str, str]]:
    """圖下清單的每一列：(編號, 日期與收盤, 那一句)。"""
    return re.findall(r'<li><span class="n">(\d+)</span><span><span class="p">([^<]*)</span>([^<]*)</span></li>', chart)


def _texts(chart: str) -> list[tuple[float, float, str, str, int]]:
    """單行的 <text>：(x, y, anchor, 字, 字級)。"""
    out = []
    for attrs, body in re.findall(r"<text ([^>]*)>([^<]*)</text>", chart):
        get = dict(re.findall(r'([a-z-]+)="([^"]*)"', attrs))
        out.append((float(get["x"]), float(get["y"]), get.get("text-anchor", "start"), body,
                    int(get.get("font-size", 12))))
    return out


def _box(x: float, y: float, anchor: str, body: str, size: int) -> tuple[float, float, float, float]:
    w = kit.text_width(body, size)
    left = x - w / 2 if anchor == "middle" else (x - w if anchor == "end" else x)
    return left, y - size, left + w, y


def _overlap(a, b) -> bool:
    return not (a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1])

# ---------------------------------------------------------------- 1. 過得了片段檢查

@pytest.mark.parametrize("name, chart", [("ladder", LADDER), ("bars", BARS), ("price", PRICE), ("grid", GRID),
                                         ("clock", CLOCK), *[(f"empty_{k}", v) for k, v in EMPTY.items()]])
def test_each_chart_passes_the_fragment_check(name: str, chart: str) -> None:
    page = _embed(chart)
    assert sp.fragment_problems(page) == [], (name, [f.line() for f in sp.fragment_problems(page)])
    result = sp.check_page(page, DECL, company_names=NAMES, quote_corpus=CORPUS)
    assert result.errors == [], (name, [f.line() for f in result.errors])


def test_every_class_the_charts_use_has_a_style() -> None:
    css = (ROOT / "webapp" / "static" / "story.css").read_text(encoding="utf-8")
    charts = (LADDER, BARS, PRICE, GRID, CLOCK, *EMPTY.values())
    in_svg = set().union(*(_classes(_split_svg(c)[0]) for c in charts))
    outside = set().union(*(_classes(_split_svg(c)[1]) for c in charts))
    assert in_svg and outside, "抓不到 class，這條守衛等於沒作用"
    missing = sorted(c for c in in_svg if f".story-page svg .{c} " not in css)
    missing += sorted(c for c in outside if not re.search(r"\.story-page[^{]*\." + re.escape(c) + r"\b", css))
    assert not missing, f"story.css 沒有這幾個 class 的樣式：{missing}"


def test_svg_title_holds_only_words() -> None:
    """svg 的 title 只放字（2026-11-26 R2 那一條）：公司名裡有角括號也不會變成標記。"""
    chart = kit.ladder_map([["A<script>"], ["B"]], focus="A<script>")
    assert "<script>" not in chart and "&lt;script&gt;" in chart
    assert sp.fragment_problems(_embed(chart)) == []

# ---------------------------------------------------------------- 2. 穩定、空的不丟例外

def test_the_same_input_draws_the_same_bytes() -> None:
    assert kit.ladder_map([["範例精密（檢測機台）"], ["封裝廠甲", "封裝廠乙"], ["晶片設計公司（最終買家）"]],
                          focus="範例精密（檢測機台）") == LADDER
    assert kit.time_bars([("2023", 12.5), ("2024", 30.0), ("2025", None), ("2026E", 41.2)], "百萬美元",
                         highlight="2026E", highlight_label="公司財測") == BARS
    assert kit.price_log([("2025-01-02", 10.0), ("2025-06-02", 20.0), ("2025-12-01", 40.0), ("2026-03-02", 35.0)],
                         [("2025-06-02", "法說上調財測"), ("2026-03-02", "大客戶下單")], "2026-03-31",
                         currency="美元") == PRICE
    assert kit.maker_grid(*GRID_ARGS, focus="範例精密", bet="高階布") == GRID
    assert kit.supply_clock(CLOCK_ROWS, "2026-12-08", focus="範例精密泰國廠") == CLOCK


@pytest.mark.parametrize("name", sorted(EMPTY))
def test_empty_series_say_no_data(name: str) -> None:
    assert "沒有資料" in EMPTY[name]
    assert "畫到 2026-01-01" in EMPTY["price"]

# ---------------------------------------------------------------- 3. 讀圖不被騙

def _polyline(chart: str) -> list[tuple[float, float]]:
    points = re.search(r'<polyline [^>]*points="([^"]+)"', chart).group(1)
    return [tuple(float(v) for v in p.split(",")) for p in points.split()]


def test_price_is_on_a_log_scale() -> None:
    chart = kit.price_log([("2025-01-01", 10.0), ("2025-02-01", 100.0), ("2025-03-01", 1000.0)], [], "2025-03-01")
    (_x1, y1), (_x2, y2), (_x3, y3) = _polyline(chart)
    assert y1 > y2 > y3
    assert abs((y1 - y2) - (y2 - y3)) <= 0.2               # 十倍就是十倍：同樣的高度


def test_nothing_after_as_of_is_drawn_and_the_day_is_written() -> None:
    chart = kit.price_log([("2026-01-02", 10.0), ("2026-02-02", 20.0), ("2026-03-02", 40.0)],
                          [("2026-01-02", "看得到的事"), ("2026-03-02", "之後的事")], "2026-02-15")
    assert len(_polyline(chart)) == 2
    assert "畫到 2026-02-15" in chart and "看得到的事" in chart and "之後的事" not in chart


def test_events_on_the_same_day_are_stacked_not_overlapped() -> None:
    chart = kit.price_log([("2025-01-01", 10.0), ("2025-06-01", 12.0)],
                          [("2025-06-01", "甲"), ("2025-06-01", "乙"), ("2025-06-01", "丙")], "2025-06-30")
    centres = [(float(x), float(y)) for x, y in re.findall(r'<circle [^>]*cx="([^"]+)" cy="([^"]+)"', chart)]
    assert len(centres) == 3
    for (xa, ya), (xb, yb) in itertools.combinations(centres, 2):
        assert abs(xa - xb) >= 16 - 1e-6 or abs(ya - yb) >= 16 - 1e-6       # 直徑 14＋留 2
    assert [(n, words) for n, _p, words in _event_items(chart)] == [("1", "甲"), ("2", "乙"), ("3", "丙")]


def test_events_are_listed_under_the_chart_with_the_close_of_that_day() -> None:
    """2026-11-28 使用者讀 COHR：「走過的路那邊沒有數字，我不知道誰對誰」——那幾句原本接在圖說後面一長串、沒有價位。
    圖下一張清單：編號和圖上的圈一樣、每列有日期與那天的收盤；事件落在休市日就寫取哪一天的收盤。"""
    chart = kit.price_log([("2026-01-02", 10.0), ("2026-02-02", 20.5), ("2026-03-02", 1234.567), ("2026-03-06", 40.0)],
                          [("2026-02-02", "甲"), ("2026-03-01", "乙"), ("2026-03-06", "丙")], "2026-03-31", currency="美元")
    marks = sorted(re.findall(r'<circle class="focus mark"[^>]*></circle>\s*<text [^>]*>(\d+)</text>', chart))
    items = _event_items(chart)
    assert [n for n, _p, _w in items] == marks == ["1", "2", "3"]
    assert items[0] == ("1", "2026-02-02　20.5 美元。", "甲")
    assert items[1] == ("2", "2026-03-01（收盤取 2026-03-02）　1,234.57 美元。", "乙")
    assert items[2] == ("3", "2026-03-06　40 美元。", "丙")
    svg_end, ol, caption = chart.index("</svg>"), chart.index('<ol class="events">'), chart.index("<figcaption>")
    assert svg_end < ol < caption                                  # 清單緊接在圖下、圖說之前
    assert "甲" not in chart[caption:]                              # 圖說不再接那一串
    assert '<ol class="events">' not in kit.price_log([("2026-01-02", 10.0)], [], "2026-03-31")   # 沒有事件就沒有清單


def test_events_stacked_near_the_top_do_not_climb_into_the_as_of_line() -> None:
    """2026-11-27 COHR：高點附近幾件事往上疊，圈疊進「畫到哪一天」那一行（手機寬自檢抓到）——疊不下就改放線下。"""
    chart = kit.price_log([("2026-01-01", 10.0), ("2026-06-01", 40.0), ("2026-06-10", 39.0), ("2026-12-01", 20.0)],
                          [("2026-06-01", "甲"), ("2026-06-02", "乙"), ("2026-06-10", "丙")], "2026-12-01")
    texts = _texts(chart)
    note = next(t for t in texts if t[3].startswith("畫到"))
    marks = [t for t in texts if t[3] in {"1", "2", "3"}]
    assert len(marks) == 3
    assert not any(_overlap(_box(*note), _box(*m)) for m in marks)
    centres = [(float(x), float(y)) for x, y in re.findall(r'<circle [^>]*cx="([^"]+)" cy="([^"]+)"', chart)]
    assert len(centres) == 3 and all(y - 7 >= note[1] for _x, y in centres)       # 圈的上緣不高過那一行的基線
    for (xa, ya), (xb, yb) in itertools.combinations(centres, 2):
        assert abs(xa - xb) >= 16 - 1e-6 or abs(ya - yb) >= 16 - 1e-6


def test_a_single_event_on_the_all_time_high_keeps_clear_of_the_as_of_line() -> None:
    """2026-12-08 大量：只有一件事落在三年最高點，圈沒有往上疊，卻還是碰到「畫到哪一天」那一行——手機寬自檢用的是
    瀏覽器的真實字框（中文字型的上下緣比估算的大），估算的字框量不到；所以圈的上緣要離那一行的基線至少 8 單位。"""
    chart = kit.price_log([("2023-12-01", 50.0), ("2026-10-12", 1085.0), ("2026-12-07", 640.0)],
                          [("2026-10-12", "三年最高")], "2026-12-07")
    note = next(t for t in _texts(chart) if t[3].startswith("畫到"))
    (cy,) = [float(y) for y in re.findall(r'<circle [^>]*cy="([^"]+)"', chart)]
    assert cy - 7 >= note[1] + 8


def test_large_prices_fit_the_axis_and_narrow_ranges_still_have_ticks() -> None:
    def ticks(chart: str) -> list:
        return [t for t in _texts(chart) if t[2] == "end" and t[0] == 36.0]     # 左邊那一欄（plot_left − 4）

    won = kit.price_log([("2025-01-01", 150_000.0), ("2025-12-01", 260_000.0)], [], "2025-12-31", currency="韓元")
    assert ticks(won) and all("萬" in t[3] for t in ticks(won))
    assert all(_box(*t)[0] >= 0 for t in ticks(won))      # 沒有超出左邊
    narrow = kit.price_log([("2025-01-01", 102.0), ("2025-02-01", 108.0)], [], "2025-02-01")
    assert len(ticks(narrow)) >= 2                         # 區間窄到 1–2–5 一條都沒有：印最低與最高


def test_negative_bars_hang_below_zero_and_missing_ones_say_so() -> None:
    chart = kit.time_bars([("Q1", 5.0), ("Q2", -3.0), ("Q3", None), ("Q4", 8.0)], "百萬美元")
    zero = float(re.search(r'<line class="axis" [^>]*y1="([^"]+)"', chart).group(1))
    rects = [(float(y), float(h)) for y, h in re.findall(r'<rect class="bar" [^>]*y="([^"]+)" [^>]*height="([^"]+)"', chart)]
    assert any(abs(y - zero) < 0.2 for y, _h in rects)       # 負的那根從零往下
    assert "—" in chart and "Q3 —" in chart


def test_many_bars_do_not_print_numbers_or_periods_on_top_of_each_other() -> None:
    # 要標的幾根擠在一起：最小、最大、標色的、最新是最後四根（相鄰、高度幾乎一樣、都在邊界內）——不避讓就一定疊
    rows = [(f"{2019 + i // 4}Q{i % 4 + 1}", 5_000.0 + i * 10) for i in range(20)]
    rows += [("2024Q1", 100.0), ("2024Q2", 9_990.0), ("2024Q3", 9_950.0), ("2024Q4", 9_960.0)]
    chart = kit.time_bars(rows, "百萬美元", highlight="2024Q3")
    texts = [t for t in _texts(chart) if not t[3].startswith("單位")]
    assert len([t for t in texts if "," in t[3]]) >= 1                     # 數字有標（不是全略過了）
    boxes = [_box(*t) for t in texts]
    for a, b in itertools.combinations(boxes, 2):
        assert not _overlap(a, b), (a, b)
    assert all(0 <= b[0] and b[2] <= kit.WIDTH for b in boxes)


def test_long_names_wrap_or_shrink_inside_their_box() -> None:
    names = ["一家名字非常非常長的封裝與測試服務公司", "乙", "丙封裝（高階覆晶與晶圓級封裝）", "丁"]
    chart = kit.ladder_map([["主角"], names], focus="主角")
    rects = [tuple(float(v) for v in m) for m in
             re.findall(r'<rect class="tier[^"]*" x="([^"]+)" y="([^"]+)" width="([^"]+)" height="([^"]+)"', chart)]
    checked = 0
    for attrs, inner in re.findall(r"<text ([^>]*)>(.*?)</text>", chart):
        get = dict(re.findall(r'([a-z-]+)="([^"]*)"', attrs))
        size = int(get.get("font-size", 12))
        lines = re.findall(r"<tspan [^>]*>([^<]*)</tspan>", inner) or [inner]
        cx, ty = float(get["x"]), float(get["y"])
        # 同一格：橫向包住字的中心、縱向包住第一行的基線（只看橫向會配到最下面那排一整條的主角格）
        width = next(w for x, y, w, h in rects if x <= cx <= x + w and y <= ty <= y + h)
        assert all(kit.text_width(line, size) <= width - 8 + 0.01 for line in lines), (lines, size, width)
        checked += 1
    assert checked == 5

# ---------------------------------------------------------------- 4. 產品 × 誰在做、供給的時間線（skill「頁面 v4」的兩張背景圖）

def _lines(chart: str) -> list[tuple[float, float, str, str]]:
    """每一行字（含 tspan 的第二行）：(x, 基線 y, anchor, 字)。頁上 svg 的字一律 12px（story.css），照 12px 量。"""
    out = []
    for attrs, inner in re.findall(r"<text ([^>]*)>(.*?)</text>", chart):
        get = dict(re.findall(r'([a-z-]+)="([^"]*)"', attrs))
        x, y, anchor = float(get["x"]), float(get["y"]), get.get("text-anchor", "start")
        spans = re.findall(r'<tspan x="([^"]+)" dy="([^"]+)">([^<]*)</tspan>', inner)
        if not spans:
            out.append((x, y, anchor, inner))
        for sx, dy, words in spans:
            y += float(dy)
            out.append((float(sx), y, anchor, words))
    return out


def _no_text_overlaps(chart: str) -> list:
    boxes = [_box(x, y, anchor, words, 12) for x, y, anchor, words in _lines(chart)]
    assert all(-0.01 <= b[0] and b[2] <= kit.WIDTH + 0.01 for b in boxes), boxes
    return [(a, b) for a, b in itertools.combinations(boxes, 2) if _overlap(a, b)]


def test_grid_marks_have_distinct_shapes_and_a_legend() -> None:
    svg = _split_svg(GRID)[0]
    assert svg.count('<circle class="bar-alt"') == 2               # 主角那一欄兩格量產：主角色
    assert '<path class="bar-alt"' not in svg and '<path class="bar"' in svg     # 少量＝半圓（對手乙）
    assert 'stroke-dasharray="2 2"' in svg                          # 開發中＝虛線圈
    assert all(f">{mark}</text>" in svg for mark in kit.GRID_MARKS)  # 圖例五個都在
    assert '<rect class="focus"' in svg                             # 主角整欄標色
    assert re.search(r'font-weight="700"[^>]*>高階布</text>', svg)   # 押的那一列粗體


def test_an_empty_grid_cell_is_unknown_not_none() -> None:
    """沒填的格是「不知道」（問號），不是「沒有」（一槓）——缺席不壓成零。"""
    chart = kit.maker_grid(["布"], ["甲", "乙"], {("布", "甲"): "量產"}, focus="甲")
    assert "乙不知道" in chart and "乙沒有" not in chart
    assert ">?</text>" in _split_svg(chart)[0].split(">量產</text>")[0]      # 圖例之前（格子裡）就有問號


@pytest.mark.parametrize("cells, needle", [
    ({("布", "甲"): "量产"}, "記號只收"),                 # 簡體、拼錯：不猜
    ({("布", "丙"): "量產"}, "對不到列或欄"),              # 對不到欄：不靜默丟
])
def test_grid_rejects_marks_and_cells_it_cannot_place(cells: dict, needle: str) -> None:
    with pytest.raises(ValueError, match=needle):
        kit.maker_grid(["布"], ["甲", "乙"], cells)


def test_grid_names_wrap_instead_of_overflowing() -> None:
    chart = kit.maker_grid(["第二代低介電玻纖布（低損耗）", "一般電子級玻纖布"],
                           ["主角工業", "日本大廠玻纖", "台灣同業", "南亞塑膠", "大陸廠商們"],
                           {("一般電子級玻纖布", "主角工業"): "量產"}, focus="主角工業")
    assert _no_text_overlaps(chart) == []


def test_colour_key_distinguishes_companies_from_status_and_time() -> None:
    clock = kit.supply_clock(CLOCK_ROWS[1:], "2026-12-08", focus="範例精密泰國廠", focus_label="範例精密", caption="圖說")
    for chart, note in [(GRID, "實心圓都表示量產"), (clock, "長條表示時間")]:
        key = _split_svg(chart)[0].split("</title>")[1].split(note)[0]
        assert note in chart
        assert re.search(r'<rect class="bar-alt"[^>]*></rect>\s*<text [^>]*>範例精密</text>', key)
        assert re.search(r'<rect class="bar"[^>]*></rect>\s*<text [^>]*>其他廠商</text>', key)
        assert _no_text_overlaps(chart) == []
    assert "其他項目" in CLOCK and "其他廠商" not in CLOCK  # 還有缺口，不全是廠商
    assert "其他廠商" not in kit.maker_grid(*GRID_ARGS)
    assert "長條表示時間" not in kit.supply_clock(CLOCK_ROWS, "2026-12-08", focus="表裡沒有這一列")
    assert "長條表示時間" not in kit.supply_clock(CLOCK_ROWS[-1:], "2026-12-08", focus="範例精密泰國廠")
    long_name = kit.maker_grid(["甲"], ["很長的廠商名稱" * 3, "乙"], {}, focus="很長的廠商名稱" * 3)
    assert "本篇公司" in long_name and _no_text_overlaps(long_name) == []


def test_clock_from_runs_to_the_right_edge_and_until_stops_at_its_end() -> None:
    svg = _split_svg(CLOCK)[0]
    rects = re.findall(r'<rect class="([^"]+)" x="([^"]+)" y="([^"]+)" width="([^"]+)"', svg.split(">長條表示時間</text>")[-1])
    rows: dict[float, list[tuple[str, float, float]]] = {}
    for cls, x, y, w in rects:
        rows.setdefault(float(y), []).append((cls, float(x), float(x) + float(w)))
    gap, rival, mine = (sorted(rows[y], key=lambda r: r[1]) for y in sorted(rows))
    assert gap[0][0] == "bar" and gap[0][1] == 10 and gap[-1][0] == "tier"            # 缺口：從左邊畫起，最後一段淺色
    assert gap[-1][2] < 300                                                            # 撐到 2027-06 就停
    assert rival[-1][0] == "bar" and rival[-1][2] > 330                               # 對手的新量：一路畫到右邊
    assert [r[0] for r in mine] == ["focus", "bar-alt"] and mine[-1][2] > 330          # 主角：淺色是 2027 下半年，之後深色
    assert mine[0][1] > rival[-1][1]                                                   # 主角的新量排在對手後面——一眼看得出
    assert svg.count('<polygon class=') == 2                                           # 兩條「從那天起」的箭頭
    assert _no_text_overlaps(CLOCK) == []


def test_clock_rejects_an_unknown_kind_and_reads_year_month() -> None:
    with pytest.raises(ValueError, match="種類只收"):
        kit.supply_clock([("甲", "", "2027-01", "2027-03", "since")], "2026-12-08")
    chart = kit.supply_clock([("甲", "", "2027-02", "2027-02", "until")], "2026-12-08")
    assert "甲 2027-02-01 到 2027-02-28" in chart                                       # 「YYYY-MM」的最晚＝那個月最後一天


def test_today_is_marked_on_every_row_without_crossing_the_names() -> None:
    svg = _split_svg(CLOCK)[0]
    dashes = re.findall(r'<line class="axis" x1="([^"]+)" y1="([^"]+)" x2="[^"]+" y2="([^"]+)" stroke-dasharray', svg)
    assert len(dashes) == len(CLOCK_ROWS)
    names = [y for _x, y, _a, words in _lines(svg) if "｜" in words]
    for _x, top, bottom in dashes:
        assert all(not (float(top) <= y <= float(bottom)) for y in names)              # 虛線只畫在長條那一帶
