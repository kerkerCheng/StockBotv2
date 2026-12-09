"""個股頁消化成句（2026-10-29 使用者三輪手機截圖回饋；ROADMAP 旁支「個股頁：故事層與依據層」A 段）。

前端沒有 JS 測試環境（本機無 node）；JS 這半邊鎖住「哪一塊印什麼、字從哪裡來」不該悄悄變的事，畫得對不對由 headless Edge 驗。
「APP 是給人看的」：給查核的出處（可知日、watch 編號、代表公司宣告理由）不上首屏，照舊在 artifact 與 API。
"""
from __future__ import annotations

import re
from pathlib import Path

from engine_b.disproof import confirm_summary
from test_webapp_static_js import NOT_ON_STOCK_PAGE

ROOT = Path(__file__).resolve().parents[1]
SOURCE = (ROOT / "webapp" / "static" / "app.js").read_text(encoding="utf-8")


def _body(name: str) -> str:
    start = SOURCE.index(f"function {name}(")
    nxt = re.search(r"\n(?:async )?function |\nconst [A-Z_]+ =", SOURCE[start + 10:])
    return SOURCE[start: start + 10 + (nxt.start() if nxt else len(SOURCE))]


def test_will_it_die_is_one_line_that_copies_the_lamps_and_never_judges_a_colour() -> None:
    """「會不會死我不知道灰字這麼多要幹嘛 燈號跟訊息也不直覺」：一行＝最差那盞的詞＋不是綠的那幾盞的短句（`alpha.wipeout`
    給的 `short`）；沒量到的寫名字（灰不是綠）。前端不從輸入重判顏色。2026-11-28 舊版個股頁刪除、同日系統現值拆進各節：
    一行在兩種頁都印（故事頁第 12 題、短故事「什麼必須為真」那一格）；四盞的全句收在它點下去打開的展開裡（做過故事頁的，
    不是綠的燈另外寫進故事——stock-story skill）。"""
    # 2026-12-09（Phase 9C Step 9C.3）：一行移到頂端的狀態列（`statusLine`，兩種頁都印）。
    # 同日讀① 修訂（「這麼多字在幹嘛 只需要一兩句話或是圖表紅燈吧」「為何我又看到一次」）：燈只在頂端那一排出現一次——
    # 四個色點＋兩三個字（`wipeout_short_names`），不是綠的接一句 `short`；全句與數字的展開不再畫（短版、長版都沒有）
    assert "lampLine(view)" in _body("statusLine")
    for name in ("systemPieces", "shortPage", "stockPage"):
        body = _body(name)
        assert "lampsBlock(" not in body and "questionNumbers(" not in body and "lampLine(" not in body, name
    line = _body("lampLine")
    for copied in ("value.colour", "value.short", "沒查到", "wipeout_short_names", "WIPEOUT_COLOURS[value.colour]",
                   "said.red.concat(said.amber)"):
        assert copied in line, f"會不會死那一排少了 {copied}"
    for judged in ("inputs", "runway", "free_cash_flow", "months", "value.reason"):
        assert judged not in line, f"前端不得自己判燈、也不印全句：{judged}"


def test_disproof_and_confirm_print_only_what_needs_you_and_count_the_rest() -> None:
    """「1815.TWO 真的太長了」：反證與加碼條件在首屏只逐條印要你看的（觸及／醒來／到期／未盯），在盯的只數；
    每一條的全文在「錯了怎麼知道」的展開裡（`downsideDetail`）。加碼條件的字只住 `engine_b/disproof.py`（app.js 禁字）。"""
    disproof = _body("disproofBrief")
    assert "r.state !== 'active'" in disproof and "都在盯" in disproof
    brief = _body("confirmBrief")
    assert "row.confirm_summary" in brief and "confirmLines(" in brief
    assert "加碼" not in SOURCE
    assert confirm_summary([]) is None
    rows = [{"state": "active"}, {"state": "active"}]
    assert confirm_summary(rows) == "加碼條件 2 條在等，還沒有一條觸及"
    assert confirm_summary(rows + [{"state": "touched"}]) == "其餘加碼條件 2 條在等"
    assert confirm_summary([{"state": "touched"}]) is None


def test_rewrite_reasons_are_words_on_the_card_and_the_page_with_the_sentence_in_the_title() -> None:
    """「該重寫為啥沒寫…可以五字一目瞭然嗎」：個股頁那一行印 `rewrite_words`；原句放 title、不丟。
    2026-12-09（Phase 9C 修訂 A11）：首頁卡片（`cardStateLine`）換成名單，名單上做完的檔出事只一個兩三個字的燈「該重寫」
    （`webapp.api._row_lamps`，讀那一頁物化時寫好的 `card.rewrite` 筆數）；理由字在點進去的個股頁。"""
    from webapp.api import _row_lamps

    assert _row_lamps({"card": {"rewrite": 2}}, done=True) == ["該重寫"]
    assert _row_lamps({"card": {"rewrite": 0}}, done=True) == []
    assert _row_lamps({"card": {"rewrite": 2}}, done=False) == []
    line = _body("candidateLine")
    assert "row.rewrite_words" in line and "why.title = (row.rewrite || []).join" in line


def test_absence_sentences_stay_off_the_first_screen() -> None:
    """「營收哪裡來 事件與影響多大…只看到一堆斜體字」：缺席句（`ss-pending`）不上首屏。2026-11-28 舊版個股頁（十三塊）刪除後：
    事件那一塊只有缺席句時整塊不印（`eventBlock`）；需求錨與「吃到多少」的缺席句只在一個展開裡（`systemPieces` 的 demand
    交給 `questionNumbers`，它只開一個 `drill`）。"""
    events = _body("eventBlock")
    assert "ss-pending" in events and "return null" in events
    # 2026-12-09（Phase 9C Step 9C.3）：事件與需求錨整塊不再畫（plan 9C.3 第 2 點；函式到 9C.6 才拆）
    assert {"eventBlock", "anchorFigures", "captureFigure"} <= NOT_ON_STOCK_PAGE
    assert "drill(title" in _body("questionNumbers")
    for name in ("stockPage", "placeInStory", "systemPieces", "shortPage"):
        assert "anchorFigures(" not in _body(name) and "captureFigure(" not in _body(name), name


def test_a_not_edge_page_says_no_narrative_is_by_rule_and_names_its_seats() -> None:
    """非邊緣＝規定不寫敘事（2026-10-28），不是還沒寫：短故事那一格印首頁分組字彙那一句；它坐在哪幾層照印（層名中文、可點）。
    2026-11-28 舊版個股頁（`briefCard` 的非邊緣分支）刪除——這兩件改由新版個股頁的短故事與系統現值負責（沒有敘事的格，
    系統現值收在短故事最後一個灰框）。"""
    # 2026-12-09（Phase 9C Step 9C.3；讀① 修訂後是每一檔共用的短版 `shortPage`）：沒有敘事時印規則那一句（`noNarrativeRule`）＋坐的層
    rule = _body("noNarrativeRule")
    assert "edge_state === 'not_edge'" in rule and "listGroupLabel('not_edge_no_narrative')" in rule
    shallow = _body("shortPage")
    assert "noNarrativeRule(view)" in shallow and "seatsSentence(payload, view)" in shallow
    seats = _body("seatsSentence")
    assert "nodeLabel(node, names[node])" in seats and "'#/graph/'" in seats and "split('｜')[0]" in seats


def test_node_names_have_one_reading_point() -> None:
    """層中文名的讀取點只有 `alpha.node_labels`：候選列（是不是新賭注）與 materialize 都從那裡拿（L16）；前端從 `.meta.json`。"""
    from alpha.node_labels import node_labels_zh
    import webapp.materialize as mat

    assert mat.node_labels_zh is node_labels_zh
    assert "VOCAB.node_labels_zh" in _body("nodeLabel")
    provider = (ROOT / "alpha" / "providers" / "candidates.py").read_text(encoding="utf-8")
    assert "from alpha.node_labels import node_labels_zh" in provider and "結構表逐列錨）" not in provider
