"""個股頁頁首「做什麼」（schema B0；2026-10-08 使用者：「這個公司在做甚麼東西是我們關注的…像 COHR 就寫個 CW DFB 雷射，
一目了然」）。

`webapp.materialize.what_it_does`：敘事宣告的押的格優先；沒宣告時列圖上它供貨或開發的節點並說敘事還沒宣告（兩個來源分開寫，L12）。
圖這一輪讀不到不是「圖上沒有」（INV-3）。「在示意圖的哪一格」隨個股頁示意圖於 Phase 9C Step 9C.6 拆掉。"""
from __future__ import annotations

from webapp.materialize import what_it_does

CW = {"node": "tech:cw_dfb_laser", "node_name": "High-power CW DFB laser", "unit": "layer", "unit_label": "層",
      "reading_id": "sr_x"}


def _view(rides: list | None = None) -> dict:
    datum = ({"status": "available", "value": rides} if rides
             else {"status": "missing", "absence_kind": "not_yet_recorded", "value": None})
    return {"bet": {"lines": [{"key": "rides", "datum": datum}]}}


def test_the_declared_bet_comes_first() -> None:
    what = what_it_does(_view([CW]), ["tech:eml", "tech:cw_dfb_laser", "tech:pluggable_transceiver"], {})
    assert what["source"] == "rides" and what["line"] == "押在：High-power CW DFB laser（層）"
    assert what["focus"] == ["tech:cw_dfb_laser"]
    assert "where_line" not in what and "where" not in what          # 示意圖那一句 9C.6 拆掉：它指向的區塊已不在頁上


def test_without_a_declared_bet_it_lists_the_graph_nodes_and_says_the_bet_is_not_declared() -> None:
    seats = ["tech:a", "tech:b", "tech:c", "tech:pluggable_transceiver"]
    what = what_it_does(_view(), seats, {"tech:a": "Alpha node"})
    assert what["source"] == "seats"
    assert what["line"] == "圖上它供貨或開發：Alpha node、tech:b、tech:c 等共 4 個（敘事還沒宣告押哪一格）"
    few = what_it_does(_view(), ["tech:a"], {"tech:a": "Alpha node"})
    assert few["line"] == "圖上它供貨或開發：Alpha node（敘事還沒宣告押哪一格）"


def test_chinese_node_names_come_first_when_the_label_table_has_them() -> None:
    """2026-10-29 使用者（手機截圖）：頁首印英文的層名看不懂——`labels_zh`（`alpha.node_labels`）有中文名就先用，
    押的格與圖上的節點同一個規則；沒有中文名的照圖上的名字（不猜）。"""
    zh = {"tech:cw_dfb_laser": "高功率 CW DFB 雷射"}
    assert what_it_does(_view([CW]), [], {}, zh)["line"] == "押在：高功率 CW DFB 雷射（層）"
    seats = what_it_does(_view(), ["tech:cw_dfb_laser", "tech:b"], {"tech:b": "B node"}, zh)
    assert seats["line"] == "圖上它供貨或開發：高功率 CW DFB 雷射、B node（敘事還沒宣告押哪一格）"


def test_nothing_known_is_a_named_absence_and_an_unread_graph_is_not_nothing() -> None:
    nothing = what_it_does(_view(), [], {})
    assert nothing["line"] is None and nothing["absence"]["kind"] == "not_yet_recorded"
    unread = what_it_does(_view(), None, {})
    assert unread["line"] is None and unread["absence"]["kind"] == "upstream_unavailable" and "讀不到" in unread["absence"]["reason"]
    # 圖讀不到但敘事有押的格：押的格照印（rides 不靠這一輪的圖）
    assert what_it_does(_view([CW]), None, {})["line"] == "押在：High-power CW DFB laser（層）"
