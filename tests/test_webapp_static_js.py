"""前端沒有建置步驟，所以這裡就是它唯一的編譯器。

`webapp/static/app.js` 是手寫、直接被瀏覽器載入的——**沒有 bundler、沒有 linter、
沒有型別檢查**。少一個括號的後果不是某一格顯示錯誤，是整頁空白；而 pytest 全綠、
`webapp status` 全綠、API 也全綠，因為壞掉的東西在瀏覽器裡。這正是 L13 講的
「成功與失敗在同一個訊號上同形」——所以要驗的是那個**會因為真的壞掉而改變**的東西。

本機沒有 node（`validate_palette.js` 也因此跑不了），所以這裡自己做兩件機械檢查：

1. **括號平衡**——把字串／樣板字串／正則／註解都吃掉之後，`(){}[]` 必須收乾淨。
2. **死函式**——定義了但沒有任何地方呼叫的頂層函式。2026-09-08 就踩過：單檔頁改版後
   `renderHeadline` 與 `renderReadiness` 沒人叫了，內容（算術 vs 判斷的分解、readiness
   判準原文）等於安靜消失，而沒有任何東西會紅。

⚠ 這**不是** JS parser，別把它當成型別檢查。它只擋這兩類「不會有東西報錯」的失敗。
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
APP_JS = ROOT / "webapp" / "static" / "app.js"


def test_screen_keeps_the_series_and_clock_without_changing_the_model() -> None:
    """比較來源已算的同期間數字，不能把單一公司的獲利或日期寫進共用呈現。"""
    source = APP_JS.read_text(encoding="utf-8")
    trend = source.split("function screenHistory(", 1)[1].split("\n}\n", 1)[0]
    for field in ("in_numbers_series", "own_history_pctile", "p.yoy", "window_start",
                  "window_end", "h.median", "h.multiple_today", "absence_kind"):
        assert field in trend
    assert not any(token in trend for token in ("fetch(", "AXTI", "innerHTML"))
    screen = source.split("function screenBlock(", 1)[1].split("\n}\n", 1)[0]
    assert "screenHistory(payload.view, box)" in screen
    for field in ("pe_next", "drawdown_52w", "market_cap", "analyst_count",
                  "cell.reason", "absenceLabel", "screen.absence"):
        assert field in screen
    for retired in ("tl-method", "tl-screen-row", "asked_net_income", "asked_net_margin",
                    "asked_vs_consensus", "其他數字與快篩算法", "快篩統一假設"):
        assert retired not in screen
    assert "out.push(screen, numbers)" in source
    assert "block.section === 'q7'" in source and "dates.append(summary, node)" in source

#: 一個 `/` 若前一個有意義字元是這些，就是正則的開頭而不是除號（標準啟發式）。
_REGEX_PRECEDERS = set("(,=:[!&|?{};+-*%~^<>")


def _strip_literals(source: str) -> str:
    """把註解／字串／樣板字串／正則替換成等長空白，只留結構符號。

    樣板字串裡的 `${...}` 是**真的程式碼**，必須留著——否則 `` `${a(} ` `` 這種錯誤會被吃掉。
    """
    out: list[str] = []
    i, n = 0, len(source)
    template_depth: list[int] = []          # 每一層樣板字串在 `${` 裡的大括號深度（-1 = 字面文字）
    last_significant = ""
    while i < n:
        ch = source[i]
        nxt = source[i + 1] if i + 1 < n else ""
        # ⚠ 樣板字串的字面文字必須**最先**判斷：裡面的 `//`、引號、斜線都只是字，
        #   先問「這是不是註解」會把 `` `${a}` `` 的收尾反引號讀成下一個樣板字串的開頭。
        if template_depth and template_depth[-1] == -1:
            if ch == "\\":
                out.append("  ")
                i += 2
                continue
            if ch == "`":
                template_depth.pop()
                out.append(" ")
                i += 1
                continue
            if ch == "$" and nxt == "{":
                template_depth[-1] = 0
                out.append(" {")            # `${` 之後是真的程式碼，大括號要算
                i += 2
                continue
            out.append(ch if ch == "\n" else " ")
            i += 1
            continue
        if ch == "/" and nxt == "/":
            j = source.find("\n", i)
            j = n if j < 0 else j
            out.append(" " * (j - i))
            i = j
            continue
        if ch == "/" and nxt == "*":
            j = source.find("*/", i + 2)
            j = n if j < 0 else j + 2
            out.append("".join(c if c == "\n" else " " for c in source[i:j]))
            i = j
            continue
        if ch in "'\"":
            j = i + 1
            while j < n and source[j] != ch:
                j += 2 if source[j] == "\\" else 1
            j = min(j + 1, n)
            out.append("".join(c if c == "\n" else " " for c in source[i:j]))
            last_significant = "'"
            i = j
            continue
        if ch == "`":
            template_depth.append(-1)
            out.append(" ")
            i += 1
            continue
        if template_depth:                  # 在 `${...}` 內：大括號要自己數，數到 0 就回字面文字
            if ch == "{":
                template_depth[-1] += 1
            elif ch == "}":
                if template_depth[-1] == 0:
                    template_depth[-1] = -1
                    out.append("}")
                    i += 1
                    continue
                template_depth[-1] -= 1
        if ch == "/" and last_significant in _REGEX_PRECEDERS:
            j = i + 1
            while j < n and source[j] != "/":
                j += 2 if source[j] == "\\" else 1
            j = min(j + 1, n)
            while j < n and source[j].isalpha():
                j += 1
            out.append(" " * (j - i))
            i = j
            continue
        out.append(ch)
        if not ch.isspace():
            last_significant = ch
        i += 1
    return "".join(out)


def test_app_js_brackets_are_balanced() -> None:
    """少一個括號 → 整頁空白，而後端每一項檢查都是綠的。這裡是唯一會紅的地方。

    空跑檢查：在 app.js 尾端加一個 `}` → 這條會紅。
    """
    stripped = _strip_literals(APP_JS.read_text(encoding="utf-8"))
    pairs = {")": "(", "]": "[", "}": "{"}
    stack: list[tuple[str, int]] = []
    line = 1
    for ch in stripped:
        if ch == "\n":
            line += 1
        elif ch in "([{":
            stack.append((ch, line))
        elif ch in ")]}":
            assert stack, f"第 {line} 行多出一個 `{ch}`"
            opener, opened_at = stack.pop()
            assert opener == pairs[ch], (
                f"第 {line} 行的 `{ch}` 對不上第 {opened_at} 行的 `{opener}`"
            )
    assert not stack, f"沒有關閉的括號：{[(c, ln) for c, ln in stack]}"


#: 「這一步只是不畫，函式與資料先留著」（Phase 9C plan §0 第 6 條）：9C.3 個股頁改版後走不到、9C.6 拆掉的函式。
#: 2026-12-10（Step 9C.6）整批拆完，清單只留著當「不准再定義回來」的守衛（`test_the_retired_functions_stay_gone`）。
RETIRED_IN_9C6 = frozenset({
    # 9C.3 不再畫的元件：需求錨與吃到多少、營收條與分部、示意圖、財報隔天反應、「已定價嗎」的參考尺與倍數、舊的股價圖
    "anchorFigures", "captureFigure", "revenueBars", "betShareLines", "mixFigures", "mixDetail", "pageDiagrams",
    "eventBlock", "pricedInPlain", "marketMultiples", "rulerChart", "priceFigure",
    # 沒做深的頁原本逐格的灰框與收合區塊（插槽、名詞、路徑、時間軸）與舊的短故事
    "seatsDetail", "unitGlossary", "pathSentences", "chainDetail", "timelineDetail", "shortStory",
    # 只被上面那些呼叫的小工具
    "anchorBars", "barChart", "barTicks", "labelWidth", "scaleFor", "eventReactionLines", "fmtMultiple",
    "layerNoteLinks", "listOf", "storyRow", "tqLine",
    # 2026-12-09 讀① 修訂（燈只在頂端那一排、「和系統對不上的」不上頁）：四盞燈的全句與數字的展開、三題數字面板、
    # 灰燈的判法、程式數到的對不上，與只被它們呼叫的小工具
    "questionNumbers", "wipeoutUnlitRule", "storyGapLines", "tqNumbers", "tqPoint", "tqValueText",
    "detailList", "keyValueList",
})

#: 9C.3 第 2 點「不再畫的」＋讀① 修訂拿掉的：個股頁（`renderDetail` 往下）不准再走到它們。
NOT_ON_STOCK_PAGE = frozenset({
    "anchorFigures", "captureFigure",                        # demand
    "revenueBars", "betShareLines", "mixFigures", "mixDetail",  # revenue
    "pageDiagrams",                                          # diagram
    "eventBlock", "eventReactionLines",                      # events
    "pricedInPlain", "marketMultiples", "rulerChart",        # priced
    "priceFigure",                                           # 一頁只有一個現價（頂端那一塊）
    "questionNumbers", "wipeoutUnlitRule",                   # 讀①：四盞燈的全句與數字（燈只在頂端那一排）
    "storyGapLines",                                         # 讀①：和系統對不上的
})


def _call_graph(source: str) -> tuple[dict[str, str], str]:
    """頂層函式各自的本體（去掉字串、樣板字面文字、正則與註解後）＋所有函式本體之外的頂層程式碼。

    「呼叫」以名字出現為準（含當成回呼傳出去）——寬鬆的那一邊：只會漏報死函式、不會誤報。"""
    clean = _strip_literals(source)
    starts = [(m.start(), m.group(1)) for m in re.finditer(r"(?m)^(?:async )?function (\w+)\(", clean)]
    bodies: dict[str, str] = {}
    outside: list[str] = []
    prev_end = 0
    for start, name in starts:
        outside.append(clean[prev_end:start])
        depth, j = 0, clean.index("{", clean.index(")", start))
        while j < len(clean):
            depth += {"{": 1, "}": -1}.get(clean[j], 0)
            if depth == 0:
                break
            j += 1
        bodies[name] = clean[start:j + 1]
        prev_end = j + 1
    outside.append(clean[prev_end:])
    return bodies, "".join(outside)


def _reachable(bodies: dict[str, str], roots: set[str]) -> set[str]:
    words = {name: re.compile(rf"\b{re.escape(name)}\b") for name in bodies}
    seen, frontier = set(roots), list(roots)
    while frontier:
        body = bodies.get(frontier.pop(), "")
        for name, word in words.items():
            if name not in seen and word.search(body):
                seen.add(name)
                frontier.append(name)
    return seen


def _entrypoints(bodies: dict[str, str], outside: str) -> set[str]:
    """`boot`／`route` 由 index.html 與 hashchange 呼叫；其餘是頂層程式碼（常數表、事件掛載）直接點名的。"""
    return {"boot", "route"} | {name for name in bodies if re.search(rf"\b{re.escape(name)}\b", outside)}


def test_app_js_has_no_dead_function() -> None:
    """從入口走不到的函式＝內容安靜消失，而沒有任何東西會紅。

    事發 2026-09-08：單檔頁改版後 `renderHeadline`／`renderReadiness` 成了孤兒，
    「算術 vs 判斷的分解」與「readiness 判準原文」整段從畫面上不見了。
    2026-12-09（Phase 9C Step 9C.3）起看「走得到」而不是「名字出現兩次」：只被死函式呼叫的函式也是死的
    （改版前 0 個、改版後 29 個，舊判法只抓得到其中 14 個）。本體從參數的右括號之後找——`barChart({ items, … })`
    參數裡的大括號不是本體（第一版走查就是在這裡漏了 3 個）。
    """
    bodies, outside = _call_graph(APP_JS.read_text(encoding="utf-8"))
    assert len(bodies) > 40, "抓不到函式定義，這條守衛等於沒作用"
    dead = set(bodies) - _reachable(bodies, _entrypoints(bodies, outside))
    assert not dead, f"這些函式從入口走不到：{sorted(dead)}——若是刻意保留，請改成有人消費它"


def test_the_retired_functions_stay_gone() -> None:
    """9C.6 拆掉的元件不准換個地方再定義回來（要回來先改 plan，不是悄悄復活）。"""
    bodies, _outside = _call_graph(APP_JS.read_text(encoding="utf-8"))
    assert not set(bodies) & RETIRED_IN_9C6, sorted(set(bodies) & RETIRED_IN_9C6)


def test_the_stock_page_no_longer_reaches_the_dropped_blocks() -> None:
    """9C.3 第 2 點：需求錨、營收、示意圖、財報隔天反應、「已定價嗎」與舊股價圖不再畫——個股頁往下走不到它們。
    讀① 修訂（2026-12-09）：四盞燈的全句與數字、和系統對不上的也不再畫；每一檔共用的短版（`shortPage`）與三條線一列
    （`priceRow`）、燈的那一排（`lampLine`）走得到。"""
    bodies, _outside = _call_graph(APP_JS.read_text(encoding="utf-8"))
    on_page = _reachable(bodies, {"renderDetail"})
    assert {"priceTopBlock", "statusLine", "lampLine", "stockPage", "shortPage", "priceRow", "screenBlock",
            "cardPieces"} <= on_page
    assert not on_page & NOT_ON_STOCK_PAGE, sorted(on_page & NOT_ON_STOCK_PAGE)


def test_the_reachability_guard_actually_catches_a_chain() -> None:
    """守衛自己也要被驗：只被死函式呼叫的函式要被抓到，被頂層常數點名的不算死。"""
    sample = ("function boot() { a(); }\nfunction a() { return 1; }\n"
              "function deadTop({ x }) { deadInner(x); }\nfunction deadInner(y) { return y; }\n"
              "const TABLE = [cb];\nfunction cb() { return 3; }\n")
    bodies, outside = _call_graph(sample)
    assert set(bodies) - _reachable(bodies, _entrypoints(bodies, outside)) == {"deadTop", "deadInner"}


def test_no_top_level_function_is_declared_twice() -> None:
    """同名的頂層函式，JS 讓後宣告的那一份蓋掉前面的、不報任何錯。

    事發 2026-10-08：個股頁新柱狀圖的 `niceTicks(maxShown)` 撞到資產配置圖原有的 `niceTicks(lo, hi, count)`，
    個股頁整頁「無法載入」——而 pytest、API、`webapp status` 全綠（L13：成功與失敗同形）。死函式守衛抓不到它：
    兩份都「有人呼叫」。同一次掃出 `signedPct` 早就有兩份（剛好行為相同才沒出事）。
    """
    source = APP_JS.read_text(encoding="utf-8")
    names = re.findall(r"^(?:async )?function (\w+)\(", source, flags=re.M)
    assert len(names) > 40, "抓不到函式定義，這條守衛等於沒作用"
    dupes = sorted({name for name in names if names.count(name) > 1})
    assert not dupes, f"這些頂層函式宣告了兩次（後面那一份會蓋掉前面的）：{dupes}"


def test_no_top_level_name_is_declared_twice_across_const_let_and_function() -> None:
    """頂層 `const`／`let` 重複宣告（或和函式同名）不是蓋掉，是整支程式語法錯誤、整頁空白。

    事發 2026-11-26（Phase 8 Step 8.2）：個股頁新框架又宣告了一次畫圖那一段早有的 `const SVG_NS`——上面那條只看 `function`，
    抓不到；是 `node --check` 抓到的。"""
    source = APP_JS.read_text(encoding="utf-8")
    names = re.findall(r"^(?:(?:async )?function (\w+)\(|(?:const|let) (\w+)\s*=)", source, flags=re.M)
    flat = [a or b for a, b in names]
    assert len([n for n in flat if n]) > 60, "抓不到頂層宣告，這條守衛等於沒作用"
    dupes = sorted({name for name in flat if flat.count(name) > 1})
    assert not dupes, f"這些頂層名字宣告了兩次（const／let 重複＝語法錯誤整頁空白）：{dupes}"


def test_app_js_never_parses_strings_into_the_page() -> None:
    """研究 session 寫的故事頁片段會進到這一頁：字串一律走 DOMParser＋白名單重建（`storyFragment`），
    不准用任何把字串當 HTML 直接塞進頁面的寫法（Phase 8 plan 不可越線 4）。註解與字串裡提到不算。"""
    stripped = _strip_literals(APP_JS.read_text(encoding="utf-8"))
    for token in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "createContextualFragment",
                  "srcdoc"):
        assert token not in stripped, token
    assert "DOMParser" in stripped and "storyFragment" in stripped


def test_story_rules_read_only_keys_the_server_sends() -> None:
    """`storyRules` 讀的每個規則鍵都要在 `.meta.json` 的那一份（`whitelist_payload`）裡——拼錯一個字，規則讀不到、
    整頁故事不印，而且不報錯（成功與失敗同形，L13）。反過來，必要的幾條前端都要讀（2026-11-26 R2 補的 svg_text_only）。"""
    from alpha.narrative.story_page import whitelist_payload

    source = APP_JS.read_text(encoding="utf-8")
    body = source.split("function storyRules()", 1)[1].split("\n}\n", 1)[0]
    payload = whitelist_payload()
    keys = set(re.findall(r"\bv\.([a-z_]+)", body))
    pattern_keys = set(re.findall(r"\bp\.([a-z_]+)", body))
    assert keys and pattern_keys, "抓不到 storyRules 讀的鍵，這條守衛等於沒作用"
    assert keys <= set(payload), keys - set(payload)
    assert pattern_keys == set(payload["patterns"]), pattern_keys ^ set(payload["patterns"])
    assert {"html_tags", "svg_tags", "svg_text_only", "text_attrs", "patterns"} <= keys


def test_story_legend_reads_only_keys_the_server_sends() -> None:
    """頁首的來源圖例讀 `.meta.json` 的兩個鍵；拼錯一個字，圖例整排不印而且不報錯（L13）。"""
    from alpha.narrative.story_page import whitelist_payload

    source = APP_JS.read_text(encoding="utf-8")
    body = source.split("function storyLegend()", 1)[1].split("\n}\n", 1)[0]
    keys = set(re.findall(r"\bv\.([a-z_]+)", body))
    assert keys == {"source_levels", "source_level_notes"}, keys
    assert keys <= set(whitelist_payload())
    assert "storyLegend()" in source.split("function storyPageHead(sp)", 1)[1].split("\n}\n", 1)[0]


@pytest.mark.parametrize("broken", ["function f() { return 1;", "const a = [1, 2;"])
def test_the_bracket_checker_actually_catches_things(broken: str) -> None:
    """守衛自己也要被驗（INV-5：未量測的機制不得享有默認信任）。"""
    stripped = _strip_literals(broken)
    assert stripped.count("{") + stripped.count("[") > stripped.count("}") + stripped.count("]")


def test_the_checker_does_not_trip_on_templates_or_regex() -> None:
    """樣板字串與正則裡的括號不算數——會誤報的守衛比沒有守衛更糟（L16 第 4 點）。"""
    sample = "const x = `a${fn({k: 1})}b`; const re = /^#\\/?[(]/; const s = '((';"
    stripped = _strip_literals(sample)
    assert stripped.count("(") == stripped.count(")")
    assert stripped.count("{") == stripped.count("}")
