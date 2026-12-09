"""個股頁 S5b／S5c（2026-10-08）：圖住哪一塊、量測模式只讀不寫。

前端沒有 JS 測試環境（本機無 node）；這裡只鎖住「哪一塊畫哪張圖」「量測只在 `?selfcheck=1` 才跑、不連網」這兩個不該悄悄變的事，
畫得對不對由 headless Edge 的 `?selfcheck=1&w=390` 機械量測（溢出 0、字重疊 0）與截圖檢查。
"""
from __future__ import annotations

import re
from pathlib import Path

from test_webapp_static_js import KEEP_UNTIL_9C6, NOT_ON_STOCK_PAGE

ROOT = Path(__file__).resolve().parents[1]
SOURCE = (ROOT / "webapp" / "static" / "app.js").read_text(encoding="utf-8")


def _body(name: str) -> str:
    start = SOURCE.index(f"function {name}(")
    nxt = re.search(r"\n(?:async )?function |\nconst [A-Z_]+ =", SOURCE[start + 10:])
    return SOURCE[start: start + 10 + (nxt.start() if nxt else len(SOURCE))]


def test_the_ruler_sits_with_priced_in_and_the_revenue_bars_with_in_numbers() -> None:
    """2026-10-08 使用者：「對我來說都是營收，一起看最好」——營收柱與「出現在數字裡了嗎」放在一起。2026-11-28 舊版個股頁
    （十三塊的 B6／B3）刪除、同日系統現值拆進各節：參考尺在已定價嗎那一題的展開（故事頁第 9 題）、營收柱在出現在數字裡了嗎
    那一題的展開（故事頁第 2 題）。"""
    # 2026-12-09（Phase 9C Step 9C.3）：參考尺與營收柱都不再畫——「已定價嗎」改由三條線卡與快篩回答（plan 9C.3 第 2 點）；
    # 函式到 9C.6 才拆（`KEEP_UNTIL_9C6`），個股頁走不到它們由 `test_webapp_static_js` 的走查守
    assert {"rulerChart", "revenueBars", "marketMultiples", "pricedInPlain"} <= KEEP_UNTIL_9C6 & NOT_ON_STOCK_PAGE
    for name in ("systemPieces", "shortPage", "priceRow", "stockPage"):
        assert "rulerChart(" not in _body(name) and "revenueBars(" not in _body(name), name


def test_the_charts_only_copy_audit_values() -> None:
    """參考尺的四個數與營收序列都照抄三題（materialize 端算好）；前端不算百分位、不算年增。"""
    ruler = _body("rulerChart")
    assert ":own_history_pctile" in ruler and ":cohort_median" in ruler
    assert "det.min" in ruler and "det.median" in ruler and "det.max" in ruler and "det.multiple_today" in ruler
    bars = _body("revenueBars")
    assert ":in_numbers_series" in bars and "p.yoy" in bars
    assert "det.currency" in bars       # 幣別由序列自己帶（alpha.three_questions._series_currency），這裡只翻成中文


def test_the_ruler_puts_every_mark_on_one_line_with_end_ticks() -> None:
    """2026-10-08 使用者（電腦上看）：「同組中位根本沒在線上」「最高跟最低是不是應該也要有線」——整把尺一條線，
    自家範圍的兩端、中位都有刻度線，同組中位的菱形畫在同一條線上（不另起一列）。"""
    ruler = _body("rulerChart")
    assert "'ruler-axis'" in ruler and "'ruler-end'" in ruler and "'ruler-median'" in ruler
    assert "[det.min, det.max].forEach" in ruler                       # 兩端各一條刻度線
    assert "ruler-cohort-line" not in ruler and "Y2" not in ruler       # 同組中位不再另起一列
    assert "chartWidth()" in ruler                                      # 照內容欄的寬 1:1 出圖（電腦上不縮在左邊）


def test_bar_charts_have_a_y_axis_named_for_the_series_and_no_legend_underneath() -> None:
    """2026-10-08 使用者：「柱狀圖直接用 Y 軸（雲端四大現金資本支出…）然後標量就好了，下面那一坨小字不用」。
    四張柱狀圖（錨、NVIDIA、吃到多少、營收）都走 `barChart`：左上是軸名與單位、左邊是刻度，圖下不放說明字。"""
    chart = _body("barChart")
    assert "'chart-axis-title'" in chart and "'chart-tick'" in chart and "barTicks(" in chart
    assert "chart-legend" not in chart
    for fn in ("anchorBars", "captureFigure", "revenueBars"):
        body = _body(fn)
        assert "barChart(" in body and "chart-legend" not in body, fn


def test_the_demand_anchor_lives_in_the_numbers_and_only_copies_the_materialized_series() -> None:
    """個股頁 S3a（2026-10-08）：「錨的變化」照抄 materialize 的 `demand_anchor`——前端不加總、不換算、不算年增；
    圖下不放字；沒有就照印缺席的原因。2026-11-28 舊版個股頁（B2）刪除時搬進新版（使用者 11-27 以為新版已經有——不讓它跟著
    舊版消失）；同日放在講市場多大的那一節（故事頁第 6 題、短故事「什麼在放量」那一格）的一個展開。"""
    assert "anchorFigures" in KEEP_UNTIL_9C6 & NOT_ON_STOCK_PAGE        # 9C.3 不再畫、9C.6 才拆；留著的照抄規則照驗
    figures = _body("anchorFigures")
    assert "payload.demand_anchor" in figures and "demand.absence.reason" in figures
    bars = _body("anchorBars")
    for copied in ("p.value", "p.period", ".yoy", "s.components"):
        assert copied in bars, f"錨圖少照抄了 {copied}"
    for arithmetic in ("value / ", "value - ", " / prior", "reduce((", "Math.pow"):
        assert arithmetic not in bars, f"錨圖不得自己算：{arithmetic}"
    # 2026-10-29 使用者（「這三個折疊起來的可不可以消化過再給我」）：可知日、推算的是哪幾家、代理說明、走到哪個錨
    # 是給查核的出處——不再上畫面（照舊在 artifact 與 API）；細節只留研究寫的這條鏈怎麼走。
    detail = _body("chainDetail")
    assert "argument:chain" in detail and "argumentSection(line)" in detail
    for gone in ("payload.demand_anchor", "last.known_on", "last.derived", "s.proxy", "demand.anchors"):
        assert gone not in detail, f"錨的出處不再上畫面：{gone}"


def test_the_capture_chart_lives_in_the_numbers_and_only_copies_the_materialized_ratio() -> None:
    """個股頁 S3b（2026-10-08）：「吃到多少」照抄 materialize 的 `capture`（比值、季均價、可知日都在 `alpha.capture` 算好）；
    前端不換匯、不相除——只有柱高的座標換算；沒有就照印原因。2026-11-28 舊版個股頁（B2）刪除時搬進數字與出處（同上）。"""
    assert "captureFigure" in KEEP_UNTIL_9C6 & NOT_ON_STOCK_PAGE        # 9C.3 不再畫、9C.6 才拆
    figure = _body("captureFigure")
    for copied in ("payload.capture", "p.per_billion", "cap.absence.reason"):
        assert copied in figure, f"吃到多少少照抄了 {copied}"
    for arithmetic in ("revenue_usd /", "/ p.anchor", "* 1e9", "/ last.per_usd", "Math.pow"):
        assert arithmetic not in figure, f"吃到多少不得自己算：{arithmetic}"
    # 換匯的季均價與可知日 2026-10-29 起不上畫面（同上：給查核的出處，照舊在 artifact 與 API）
    detail = _body("chainDetail")
    for gone in ("payload.capture", "last.per_usd", "last.known_on", "cap.revenue_source"):
        assert gone not in detail, f"吃到多少的出處不再上畫面：{gone}"


def test_diagrams_show_as_images_in_b4_and_on_the_layer_page_labelled_as_illustration() -> None:
    """示意圖由 materialize 檢查過、編成 data URI；前端只用 <img> 顯示，不把 SVG 原碼塞進頁面（SVG 在 img 裡不執行任何東西）。
    2026-10-08 使用者：「我想知道它出現在示意圖的哪一個地方」——坐的那幾格疊一個框（位置換算，不改圖），上方一句列出是哪幾格；
    頁首「做什麼」講的那幾格（押的格）粗框加「押在這裡」，其餘坐的格細虛線。手畫的圖沒有位置表：照實說標不出，不是不印。"""
    # Phase 8 Step 8.2 把 B4 的示意圖抽成 `pageDiagrams`；2026-11-28 起一處呼叫（`systemPieces` 的 diagram）：沒做深的檔直接印在
    # 短故事「坐在哪幾層」那一格、做過故事頁的收在第 1 題（它在哪一格）的一個展開——判準照留、主詞改成這一處
    # 2026-12-09（Phase 9C Step 9C.3）：個股頁不再畫示意圖（plan 9C.3 第 2 點；`pageDiagrams` 到 9C.6 才拆）；
    # 層頁照舊印（`renderLayerNote`，下面那段）
    assert "pageDiagrams" in KEEP_UNTIL_9C6 & NOT_ON_STOCK_PAGE
    assert "pageDiagrams(" not in _body("stockPage") and "pageDiagrams(" not in _body("systemPieces")
    shared = _body("pageDiagrams")
    assert "payload.diagrams" in shared
    assert "payload.what_it_does" in shared and "what.focus" in shared            # 粗框跟頁首講的是同一份（L16）
    figure = _body("diagramFigure")
    assert "document.createElement('img')" in figure and "img.src = d.src" in figure
    assert "innerHTML" not in figure and "示意｜" in figure and "出處" in figure
    assert "d.boxes" in figure and "'diagram-mark'" in figure and "diagram-mark-also" in figure
    assert "這裡`" in figure and "在這張圖的" in figure and "圖上也在" in figure
    assert "Array.isArray(d.boxes)" in figure and "標不出在哪一格" in figure
    layer = _body("renderLayerNote")
    assert "row.diagrams" in layer and "diagramFigure(d, [row.node]" in layer


def test_the_header_says_what_it_makes_and_where_it_sits_in_the_diagram() -> None:
    """2026-10-08 使用者：「這個公司在做甚麼東西是我們關注的，甚至可以寫在最前面…像 COHR 就寫個 CW DFB 雷射」——
    公司名下面第一行照印 materialize 組好的「做什麼」（`webapp.materialize.what_it_does`）；前端不挑節點、不組句子。"""
    detail = _body("renderDetail")
    assert detail.index("whatLine(payload)") < detail.index("headerLine(payload)") < detail.index("priceTopBlock(payload)")
    what = _body("whatLine")
    for copied in ("payload.what_it_does", "what.line", "what.where_line", "what.absence"):
        assert copied in what, f"做什麼少照抄了 {copied}"
    for composed in ("node_name", ".rides", "seats", "join("):
        assert composed not in what, f"做什麼的句子要在 materialize 組，不在前端：{composed}"


def test_selfcheck_runs_only_on_request_and_never_touches_the_network() -> None:
    assert re.search(r"if \(/\[\?&\]selfcheck=1\\b/\.test\(window\.location\.search\)\) setTimeout\(selfCheck, 0\);", SOURCE)
    check = _body("selfCheck")
    for forbidden in ("fetch(", "getJSON(", "XMLHttpRequest", "localStorage", "sendBeacon"):
        assert forbidden not in check, forbidden
    assert "text_overlaps" in check and "page_overflow_px" in check


def test_the_path_ladder_lives_in_b2_and_only_copies_the_materialized_lines() -> None:
    """個股頁 S3c（2026-10-09）：B2「路徑上各層」照抄 materialize 的 `path_layers`——年增在 `alpha.path_layers` 算好；
    前端不算年增、不排序。2026-10-29 使用者（「這三個折疊起來的可不可以消化過再給我」）：消化成句——押的格那幾條路每條
    一句（「錢怎麼走到它：A → B → C」，層名用中文名），其餘只寫起點、不再收在展開裡；缺席原因、代表公司的理由不上畫面。"""
    # 2026-11-28 舊版個股頁（B2）刪除：路徑只在沒做深的檔；2026-12-09（Phase 9C Step 9C.3）沒做深的頁也不再畫（逐格的灰框拿掉，
    # plan 9C.3 第 3 點；`pathSentences` 到 9C.6 才拆）
    assert "pathSentences" in KEEP_UNTIL_9C6 and "function pathFigure(" not in SOURCE
    assert "pathSentences(" not in _body("systemPieces") and "pathSentences(" not in _body("shortPage")
    fig = _body("pathSentences")
    for copied in ("payload.path_layers", "h.latest.yoy", "p.focus", "nodeLabel(node, h.name)", "錢怎麼走到它"):
        assert copied in fig, f"路徑上各層少照抄了 {copied}"
    for forbidden in (".sort(", "value / ", "/ prior", "reduce((", "drill("):
        assert forbidden not in fig, f"路徑上各層不得自己算、排或再收進展開：{forbidden}"
    detail = _body("chainDetail")
    assert "payload.path_layers" not in detail and "r.why" not in detail and "latest.missing" not in detail
