"""個股頁 S5b／S5c（2026-10-08）：圖住哪一塊、量測模式只讀不寫。

前端沒有 JS 測試環境（本機無 node）；這裡只鎖住「哪一塊畫哪張圖」「量測只在 `?selfcheck=1` 才跑、不連網」這兩個不該悄悄變的事，
畫得對不對由 headless Edge 的 `?selfcheck=1&w=390` 機械量測（溢出 0、字重疊 0）與截圖檢查。
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = (ROOT / "webapp" / "static" / "app.js").read_text(encoding="utf-8")


def _body(name: str) -> str:
    start = SOURCE.index(f"function {name}(")
    nxt = re.search(r"\n(?:async )?function |\nconst [A-Z_]+ =", SOURCE[start + 10:])
    return SOURCE[start: start + 10 + (nxt.start() if nxt else len(SOURCE))]


def test_diagrams_show_as_images_on_the_layer_page_labelled_as_illustration() -> None:
    """示意圖由 materialize 檢查過、編成 data URI；前端只用 <img> 顯示，不把 SVG 原碼塞進頁面（SVG 在 img 裡不執行任何東西）。
    2026-10-08 使用者：「我想知道它出現在示意圖的哪一個地方」——那一層的格疊一個框（位置換算，不改圖），上方一句列出是哪幾格。
    手畫的圖沒有位置表：照實說標不出，不是不印。個股頁的示意圖（`pageDiagrams`）9C.3 不再畫、9C.6 拆掉；層頁照舊印。"""
    figure = _body("diagramFigure")
    assert "document.createElement('img')" in figure and "img.src = d.src" in figure
    assert "innerHTML" not in figure and "示意｜" in figure and "出處" in figure
    assert "d.boxes" in figure and "'diagram-mark'" in figure and "在這裡`" in figure
    assert "Array.isArray(d.boxes)" in figure and "標不出在哪一格" in figure
    layer = _body("renderLayerNote")
    assert "row.diagrams" in layer and "diagramFigure(d, [row.node]" in layer


def test_the_header_says_what_it_makes() -> None:
    """2026-10-08 使用者：「這個公司在做甚麼東西是我們關注的，甚至可以寫在最前面…像 COHR 就寫個 CW DFB 雷射」——
    公司名下面第一行照印 materialize 組好的「做什麼」（`webapp.materialize.what_it_does`）；前端不挑節點、不組句子。"""
    detail = _body("renderDetail")
    assert detail.index("whatLine(payload)") < detail.index("headerLine(payload)") < detail.index("priceTopBlock(payload)")
    what = _body("whatLine")
    for copied in ("payload.what_it_does", "what.line", "what.absence"):
        assert copied in what, f"做什麼少照抄了 {copied}"
    for composed in ("node_name", ".rides", "seats", "join("):
        assert composed not in what, f"做什麼的句子要在 materialize 組，不在前端：{composed}"


def test_selfcheck_runs_only_on_request_and_never_touches_the_network() -> None:
    assert re.search(r"if \(/\[\?&\]selfcheck=1\\b/\.test\(window\.location\.search\)\) setTimeout\(selfCheck, 0\);", SOURCE)
    check = _body("selfCheck")
    for forbidden in ("fetch(", "getJSON(", "XMLHttpRequest", "localStorage", "sendBeacon"):
        assert forbidden not in check, forbidden
    assert "text_overlaps" in check and "page_overflow_px" in check


