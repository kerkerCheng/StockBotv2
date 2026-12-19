"""三條線做深卡的 HTML 版——給人讀的那一面（Phase 9B Step 9B.3；plan `docs/plans/2026-12-07-001-feat-phase9b-three-lines-card-plan.md`）。

2026-12-07 使用者讀過四張文字卡：「內容ok 但呈現方式字有點過多…前提警示太多 其實我不會細看 講重要的就好」。所以這一面：

- **一把倍數尺**（① 安全墊與 ③ 每個做滿情境排在同一條橫軸，現價＝1 倍）、**一張營收階梯**（② 現價要求的營收，對實績、指引、共識、
  做滿）、兩面旗、財報三陷阱；情境的算法、假設的理由、口徑、寫卡時的核對收進摺疊。
- **固定的「不是什麼」那幾條不印**——每張卡都一樣的字沒有人讀；它們留在 view 的 `this_is_not` 與文字版（`three_lines.render_card`，
  給模型讀的防呆）。這裡只印**這張卡自己的**缺口、過期、與寫了說明才收的核對差異。
- **不多主張**：卡上每一個數都來自 `alpha.providers.three_lines.card_view` 的 view。這裡只排版、換單位、估字寬，不做三條線的任何算術
  （唯一的顯示用比例：稀釋股數 ÷ 基本股數）。除了觀測到的現價，沒有每股價位；三條線並排、不相除。

純函式、零 I/O：同樣的 view 兩次輸出一字不差。`card_fragment` 只用故事頁片段白名單裡的標籤與屬性（`alpha.narrative.story_page`），
顏色與字級只用 class（APP 的安全標頭擋行內樣式）——之後嵌進 APP 個股頁的故事裡（拆進四節，9C；plan 修訂 A5）不必另寫一套；`CARD_CSS` 只用 APP 的色票變數。
`card_page` 是自帶色票的單檔網頁（截圖、離線看用），色票的值由測試釘在 `webapp/static/styles.css` 上。
"""
from __future__ import annotations

import html
import math
from typing import Any, Mapping, Sequence

from . import three_lines as core
from .story_kit import WIDTH, text_width, time_bars

_PAD = 2            # 圖沒有外框，左右只留一點（長條的圓角不被切到）
_NAME = 13          # 一列的名字
_VALUE = 14         # 一列的數字（粗體）
_SMALL = 11         # 刻度字
_LINE = 18          # 名字折成兩行時，第二行往下的距離（這一列跟著長這麼多）。原 16：2026-12-09 卡進 APP 手機寬自檢，
#                     13px 中文的字框高約 17.1，兩行差 1.1px 就碰到（3167.TW 三處）——估算的字框量不到，只能多留白（同 story_kit 12-08）
_PLOT = WIDTH - 2 * _PAD
_NUMBER_CHARS = frozenset("0123456789.,%–-")   # 折行時不從中間切開的一串數字（區間的「–」也算）

#: 可否取消的封閉字彙（`three_lines.CANCELLABILITY`）印成的字
CANCELLABILITY_WORDS: Mapping[str, str] = {
    "cancellable": "可取消", "non_cancellable": "不可取消", "take_or_pay": "照付不議", "prepaid": "已預付",
    "mixed": "部分可取消", "not_disclosed": "沒揭露",
}


# ---------------------------------------------------------------- 字與數的寫法

def _f(value: float) -> str:
    """座標寫法固定（一位小數、去尾零）：同樣的輸入兩次輸出一字不差。"""
    text = f"{value:.1f}".rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text


def _esc(text: object) -> str:
    return html.escape(str(text), quote=True)


def _trim(text: str) -> str:
    """去掉小數的尾零（20.0 → 20、5.50 → 5.5）；沒有小數點的不動。"""
    return text.rstrip("0").rstrip(".") if "." in text else text


def _join(low: str, high: str, tail: str = "") -> str:
    """區間印成「下限–上限」；上下限相等（輸入本身是單點）只印一個。"""
    return f"{low}{tail}" if low == high else f"{low}–{high}{tail}"


def _pct(value: float) -> str:
    return _trim(f"{value * 100:.2f}") + "%"


def _pct_span(span: Mapping[str, Any]) -> str:
    return _join(_trim(f"{span['low'] * 100:.2f}"), _trim(f"{span['high'] * 100:.2f}"), "%")


def _ratio_span(span: Mapping[str, Any]) -> str:
    # 一百倍以上（共識淨利率趨近零時常見）小數只是雜訊，還會把手機寬的表撐出橫捲（IQE.L 2026-12-19：454.55–666.67 倍）
    digits = 0 if max(abs(span["low"]), abs(span["high"])) >= 100 else 2
    return _join(f"{span['low']:.{digits}f}", f"{span['high']:.{digits}f}", " 倍")


def _times_span(span: Mapping[str, Any]) -> str:
    return _join(f"{span['low']:g}", f"{span['high']:g}", " 倍")


_UNITS: tuple[tuple[float, str], ...] = ((1e12, "兆"), (1e8, "億"), (1e4, "萬"))


def _scale(values: Sequence[float]) -> tuple[float, str]:
    """一組金額共用的單位：照最大的那一個取（同一張圖、同一行算式裡不混用億和萬）。"""
    top = max((abs(float(v)) for v in values), default=0.0)
    return next(((size, word) for size, word in _UNITS if top >= size), (1.0, ""))


def _amount(value: float, scale: tuple[float, str]) -> tuple[str, str]:
    """(數字, 單位字)。換成共用單位會印成 0 的小數目，改用它自己的單位。"""
    size, word = scale
    if value and abs(value) / size < 0.005:
        size, word = _scale([value])
    shown = value / size
    digits = 2 if abs(shown) < 100 else 1 if abs(shown) < 1000 else 0
    return _trim(f"{shown:,.{digits}f}"), word


def _money(value: float, scale: tuple[float, str]) -> str:
    return "".join(_amount(value, scale))


def _money_span(low: float, high: float, scale: tuple[float, str]) -> str:
    (a, unit_a), (b, unit_b) = _amount(low, scale), _amount(high, scale)
    if low == high:
        return a + unit_a
    return f"{a}–{b}{unit_b}" if unit_a == unit_b else f"{a}{unit_a}–{b}{unit_b}"


def _shares(value: float) -> str:
    if abs(value) >= 1e8:
        return f"{value / 1e8:,.2f}億股"
    return f"{value / 1e4:,.0f}萬股" if abs(value) >= 1e4 else f"{value:,.0f} 股"


def _gone(cell: Mapping[str, Any]) -> bool:
    return cell.get("absence_kind") is not None


def _cash_scale(view: Mapping[str, Any]) -> tuple[float, str]:
    """現金那幾格共用的單位（整張卡提到現金的地方都用它：同一筆錢不一下寫萬、一下寫億）。"""
    return _scale([cell["value"] for cell in view["traps"]["cash"].values() if cell.get("form") == "fact"])


def _clip(text: str, width: float, size: int = _NAME) -> str:
    """放不下就截斷加「…」（全名照樣在圖的 aria-label 與摺疊的表裡）。"""
    if text_width(text, size) <= width:
        return text
    while text and text_width(text + "…", size) > width:
        text = text[:-1]
    return text + "…"


# ---------------------------------------------------------------- 圖的共用零件

def _figure(height: float, label: str, body: Sequence[str], caption: str) -> str:
    words = label.replace("<", "＜").replace(">", "＞")  # svg 的 title 只放字（`story_page.SVG_TEXT_ONLY`）
    return "\n".join([
        "<figure>",
        f'<svg viewBox="0 0 {WIDTH} {_f(height)}" role="img" aria-label="{_esc(label)}">',
        f"<title>{_esc(words)}</title>",
        *body,
        "</svg>",
        f"<figcaption>{_esc(caption)}</figcaption>",
        "</figure>",
    ])


def _wrap(text: str, width: float, size: int = _NAME) -> list[str]:
    """放得下就一行；放不下折成兩行（優先斷在「、，／：」與空白之後、「（」之前），第二行再放不下才截斷加「…」。

    情境名要和故事第 6 題用同一組字（Phase 9B Step 9B.4 定版，2026-12-08），所以折行、不縮短。"""
    if text_width(text, size) <= width:
        return [text]
    cut = len(text)
    while cut > 1 and text_width(text[:cut], size) > width:
        cut -= 1
    for i in range(cut, max(1, cut * 2 // 3), -1):  # 只在後三分之一找好斷點，免得第一行太短
        if text[i - 1] in "、，,／/：: " or text[i] in "（(":
            cut = i
            break
    else:  # 沒有好斷點時不從數字中間切開（2026-12-09 3167.TW：「常態淨利率 9.9–14.」｜「1%」）——退到那串數字的開頭
        start = cut
        while start > 1 and text[start - 1] in _NUMBER_CHARS and text[start] in _NUMBER_CHARS:
            start -= 1
        if start > 1:
            cut = start
    first, rest = text[:cut].rstrip(), text[cut:].lstrip()
    return [first, _clip(rest, width, size)] if rest else [first]


def _row_head(name: str, value: str, y: float, *, strong: bool = False, quiet: bool = False) -> tuple[list[str], float]:
    """一列的字：名字靠左、數字靠右（數字那一欄上下對齊，一眼掃得完）。字級住 class（樣式表蓋得過屬性）。

    名字放不下就折成兩行（第二行在數字下面，不和數字同一行）→ 回 (svg 片段, 這一列多佔的高度)。"""
    room = _PLOT - text_width(value, _VALUE) * 1.08 - 10
    name_cls = "tl-n tl-b" if strong else "tl-n"
    value_cls = "tl-n tl-q" if quiet else "tl-v"
    # 字寬是估的：名字留一成的餘裕（粗體再多一點），寧可早一點折、不疊到數字上
    lines = _wrap(name, room / (1.16 if strong else 1.09))
    out = [f'<text x="{_PAD}" y="{_f(y + k * _LINE)}" class="{name_cls}">{_esc(line)}</text>' for k, line in enumerate(lines)]
    out.append(f'<text x="{WIDTH - _PAD}" y="{_f(y)}" text-anchor="end" class="{value_cls}">{_esc(value)}</text>')
    return out, (len(lines) - 1) * _LINE


# ---------------------------------------------------------------- ①③ 倍數尺

_ROW = 44
_TRACK_H = 10
_STEPS: tuple[float, ...] = (0.25, 0.5, 1, 2, 2.5, 5, 10, 20, 25, 50, 100, 250, 500, 1000)


def _line_rows(view: Mapping[str, Any]) -> list[tuple[str, Mapping[str, Any]]]:
    lines = view["lines"]
    return [("① 安全墊", lines["floor"])] + [(f"③ {row['name']}", row["ratio"]) for row in lines["ceiling"]]


def lines_figure(view: Mapping[str, Any]) -> str:
    """① 安全墊與 ③ 每個做滿情境，排在同一條「現價的幾倍」橫軸上；每一列的軌道上有一根現價（1 倍）的刻度。"""
    rows = _line_rows(view)
    spans = [cell["value"] for _name, cell in rows if not _gone(cell)]
    top = max([1.0] + [float(span["high"]) for span in spans])
    step = next((s for s in _STEPS if math.ceil(top / s - 1e-9) <= 6), _STEPS[-1])
    x_max = max(step * math.ceil(top / step - 1e-9), 1.25)

    def x_of(value: float) -> float:
        return _PAD + min(max(float(value), 0.0), x_max) / x_max * _PLOT

    body: list[str] = []
    said: list[str] = []
    y0 = 2.0
    for name, cell in rows:
        value = "算不出來" if _gone(cell) else _ratio_span(cell["value"])
        said.append(f"{name} {value}")
        head, extra = _row_head(name, value, y0 + 14, quiet=_gone(cell))
        body += head
        track_y = y0 + 22 + extra
        y0 += _ROW + extra
        body.append(f'<rect class="tl-track" x="{_PAD}" y="{_f(track_y)}" width="{_PLOT}" height="{_TRACK_H}" rx="5"></rect>')
        if not _gone(cell):
            low, high = x_of(cell["value"]["low"]), x_of(cell["value"]["high"])
            if high - low < 8:  # 單點、或窄到看不出是一段：畫一顆（外面一圈底色，壓在刻度上也看得清）
                center = min(max((low + high) / 2, _PAD + 5.5), WIDTH - _PAD - 5.5)
                body.append(f'<circle class="tl-range tl-dot" cx="{_f(center)}" cy="{_f(track_y + _TRACK_H / 2)}" '
                            'r="5.5"></circle>')
            else:
                body.append(f'<rect class="tl-range" x="{_f(low)}" y="{_f(track_y)}" width="{_f(high - low)}" '
                            f'height="{_TRACK_H}" rx="5"></rect>')
        now = x_of(1.0)
        body.append(f'<line class="tl-now" x1="{_f(now)}" y1="{_f(track_y - 4)}" x2="{_f(now)}" '
                    f'y2="{_f(track_y + _TRACK_H + 4)}"></line>')

    base = y0 + 10
    count = int(round(x_max / step))
    ticks = [(1.0, "現價", True)]
    for k in range(count + 1):
        if abs(k * step - 1.0) > 1e-9:
            ticks.append((k * step, _trim(f"{k * step:.2f}") + (" 倍" if k == count else ""), False))
    placed: list[tuple[float, float]] = []
    for value, word, strong in ticks:  # 「現價」先放；撞到它的刻度字略過
        width = text_width(word, _SMALL) * 1.08
        left = min(max(x_of(value) - width / 2, 0.0), WIDTH - width)
        if any(left < b + 5 and left + width > a - 5 for a, b in placed):
            continue
        placed.append((left, left + width))
        body.append(f'<text x="{_f(left + width / 2)}" y="{_f(base)}" text-anchor="middle" '
                    f'class="{"tl-ax tl-b" if strong else "tl-ax tl-q"}">{_esc(word)}</text>')

    credit = view["basis"]["cash_credit"]
    cash = ("沒有計入現金" if _gone(credit) or not credit.get("value")
            else f"都含自有淨現金 {_money(credit['value'], _cash_scale(view))}")
    caption = f"圖上倍數是試算股價除以現價，直線是現價（1 倍）。色塊兩端是不同假設的結果，{cash}。跨過直線表示部分組合才足以支撐現價。"
    return _figure(base + 5, "約現價的幾倍（現價＝1 倍）：" + "；".join(said), body, caption)


# ---------------------------------------------------------------- ② 營收階梯

_STEP_H = 40
_BAR_H = 8


def _latest_actual(view: Mapping[str, Any]) -> tuple[str, float] | None:
    """卡上逐年營收裡最新的一年（事實、同一個幣別）：(會計年度, 營收)。"""
    currency = view["basis"]["currency"]
    best: tuple[str, float] | None = None
    for entry in view.get("inputs") or ():
        path = str(entry.get("path") or "")
        if not (path.startswith("margin_history.years[") and path.endswith("].revenue")):
            continue
        if entry.get("form") != "fact" or not entry.get("period_end") or entry.get("currency") not in (None, currency):
            continue
        if best is None or str(entry["period_end"]) > best[0]:
            best = (str(entry["period_end"]), float(entry["value"]))
    if best is None:
        return None
    series = view["flags"]["peak_margin"].get("series") or ()
    label = next((row["fiscal_label"] for row in series if row.get("period_end") == best[0]), best[0][:7])
    return str(label), best[1]


def _hints(reason: str) -> tuple[str, str]:
    """可選的人工短註「【共用】」或「【低端／高端】」。不從內文猜來源。"""
    if not reason.startswith("【") or "】" not in reason:
        return "", ""
    tags = reason[1:reason.index("】")].split("／")
    if len(tags) > 2 or any(not t.strip() or len(t) > 9 for t in tags):
        return "", ""
    return tags[0].strip(), tags[-1].strip()


def _without_hint(reason: str) -> str:
    if _hints(reason)[0]:
        return reason.partition("】")[2].strip() or reason
    return reason


def _reasons(view: Mapping[str, Any]) -> dict[str, str]:
    return {str(e.get("path")): e["reason"] for e in view.get("inputs") or ()
            if e.get("form") == "assumption" and e.get("reason")}


def _reverse_hint(multiple: Mapping[str, Any], margin: Mapping[str, Any] | None) -> str:
    """支撐同一股價，較高的本益比與淨利率對應較低的營收需求。"""
    def parts(end: str) -> str:
        m = f"{multiple[end]:g} 倍"
        return m + (f" × {_pct(margin[end])}" if margin else "")
    left, right = parts("high"), parts("low")
    if left == right:
        return f"本益比 {left}"
    return f"本益比與淨利率　左 {left}　右 {right}" if margin else f"只換本益比　左 {left}　右 {right}"


def _ladder_rows(view: Mapping[str, Any]) -> list[tuple[str, float, float, bool, str]]:
    """(名字, 下限, 上限, 是不是「現價要求」, 兩端條件)；順序＝已經做到 → 公司說 → 市場猜 → 現價要求 → 做滿。"""
    paid = view["lines"]["paid_for"]
    basis = view["basis"]
    rows: list[tuple[str, float, float, bool, str]] = []
    actual = _latest_actual(view)
    if actual is not None:
        rows.append((f"{actual[0]} 實績", actual[1], actual[1], False, ""))
    versus = {str(item["reference"]): item for item in paid["versus"]}
    for key in ("guidance", "consensus_revenue"):
        if key in versus:
            ref = versus[key]["reference_value"]
            rows.append((str(versus[key]["label"]), float(ref["low"]), float(ref["high"]), False, ""))
    normal = paid["asked_revenue_normal_margin"]
    if not _gone(normal):
        rows.append((f"現價要求｜常態淨利率 {_pct_span(basis['normal_net_margin'])}",
                     float(normal["value"]["low"]), float(normal["value"]["high"]), True,
                     _reverse_hint(basis["normal_multiple"], basis["normal_net_margin"])))
    by_consensus = paid["asked_revenue_consensus_margin"]
    if not _gone(by_consensus):
        rate = (by_consensus.get("detail") or {}).get("consensus_net_margin")
        tail = f" {_pct(rate)}" if rate is not None else ""
        rows.append((f"現價要求｜共識淨利率{tail}", float(by_consensus["value"]["low"]), float(by_consensus["value"]["high"]), True,
                     _reverse_hint(basis["normal_multiple"], None)))
    reasons = _reasons(view)
    hints = {f"ceiling:{entry['name']}": _hints(reasons.get(f"ceiling[{i}].revenue", ""))
             for i, entry in enumerate(view["lines"]["ceiling"])}
    for item in paid["versus"]:
        if str(item["reference"]).startswith("ceiling:"):
            ref = item["reference_value"]
            left, right = hints.get(item["reference"], ("", ""))
            note = left if left == right else f"左 {left}　右 {right}"
            rows.append((str(item["label"]), float(ref["low"]), float(ref["high"]), False, note))
    return rows


def ladder_figure(view: Mapping[str, Any]) -> str:
    """② 現價要求的營收（標色），和最近一年實績、公司指引、共識、各個做滿情境的營收放在同一刻度比較。"""
    rows = _ladder_rows(view)
    basis = view["basis"]
    scale = _scale([high for _n, _l, high, _s, _note in rows])
    top = max((high for _n, _l, high, _s, _note in rows), default=0.0) or 1.0

    def x_of(value: float) -> float:
        return _PAD + 2 + min(max(value, 0.0), top) / top * (_PLOT - 4)

    body: list[str] = []
    said: list[str] = []
    y0 = 2.0
    for name, low, high, strong, note in rows:
        value = _money_span(low, high, scale)
        said.append(f"{name} {value}")
        head, extra = _row_head(name, value, y0 + 14, strong=strong)
        body += head
        if note:
            said.append(note)
            extra += _LINE
            body.append(f'<text x="{_PAD}" y="{_f(y0+14+extra)}" class="tl-ax tl-q">{_esc(_clip(note, _PLOT, _SMALL))}</text>')
        bar_y = y0 + 21 + extra
        y0 += _STEP_H + extra
        ink = "tl-hi" if strong else "tl-bar"
        start, stop = x_of(low), x_of(high)
        mid = bar_y + _BAR_H / 2
        body.append(f'<rect class="tl-track" x="{_PAD}" y="{_f(mid-1)}" width="{_PLOT}" height="2"></rect>')
        if stop - start >= 2:
            body.append(f'<rect class="{ink}" x="{_f(start)}" y="{_f(mid-2)}" width="{_f(stop-start)}" height="4"></rect>')
        for point in ([start, stop] if stop - start >= 2 else [stop]):
            # 端點不移位，留在共同刻度上。
            body.append(f'<circle class="{ink}" cx="{_f(point)}" cy="{_f(mid)}" r="3.5"></circle>')
    bottom = y0 - 6
    paid_base = basis["paid_base"]
    how = (f"現價要求的營收＝出價 {_money(paid_base['value'], _scale([paid_base['value']]))} ÷ 本益比 "
           f"{_times_span(basis['normal_multiple'])} ÷ 淨利率" if not _gone(paid_base) else "現價要求的營收由出價反推")
    caption = f"{how}。藍色是現價要求。單點標一個金額，兩點連線標範圍。金額單位 {basis['currency']}。"
    return _figure(bottom + 2, f"營收（{basis['currency']}）：" + "；".join(said), body, caption)


# ---------------------------------------------------------------- 個股頁頂端那一列（Phase 9C 讀① 修訂）

def _consensus_revenue(view: Mapping[str, Any]) -> Mapping[str, Any] | None:
    return next((item for item in view["lines"]["paid_for"].get("versus") or () if item.get("reference") == "consensus_revenue"),
                None)


def _year_word(item: Mapping[str, Any] | None) -> str:
    """「明年（FY2028，到 2028-06）」——明年是相對標籤，會計年度與截止月跟著共識那一列走。"""
    if not item:
        return "明年"
    label, end = item.get("fiscal_label"), str(item.get("fiscal_period_end") or "")[:7]
    inner = "，".join(bit for bit in (label, f"到 {end}" if end else None) if bit)
    return f"明年（{inner}）" if inner else "明年"


def _versus(span: Mapping[str, float], value: float, reference: str) -> str:
    """區間對一個數（`reference` 是那個數印出來的樣子）：「高於明年共識的 155.5億」——只比大小，不算差幾成
    （這一面不做三條線的算術）。"""
    if span["low"] > value:
        return f"高於明年共識的 {reference}"
    if span["high"] < value:
        return f"低於明年共識的 {reference}"
    return f"明年共識的 {reference} 在這個區間裡"


def ceiling_needs(view: Mapping[str, Any]) -> list[dict[str, Any]]:
    """③ 每個做滿情境要的營收與淨利率，各自和共識、卡上的逐年財報並排（2026-12-09 使用者讀①：「這邊說長約內容已定價，
    但三條線那邊說長約做滿能到 2x？」——COHR 的 2 倍除了長約，還要淨利率 22–25%，比共識高、財報五年沒到過，卡上看不出來）。

    回 `[{name, ratio, needs: [一句, …]}]`。只比大小、不判定、不算差幾成；共識只有「明年」那一年，更遠的年度卡上沒有就照說。"""
    lines = view["lines"]
    consensus = _consensus_revenue(view)
    rate = (lines["paid_for"]["asked_revenue_consensus_margin"].get("detail") or {}).get("consensus_net_margin")
    series = [row for row in view["flags"]["peak_margin"].get("series") or () if row.get("net_margin") is not None]
    revenues = [float(row["ratio"]["detail"]["revenue"]["high"]) for row in lines["ceiling"]
                if (row["ratio"].get("detail") or {}).get("revenue")]
    if consensus:
        revenues.append(float(consensus["reference_value"]["high"]))
    scale = _scale(revenues or [0.0])
    out: list[dict[str, Any]] = []
    for row in lines["ceiling"]:
        detail = row["ratio"].get("detail") or {}
        needs: list[str] = []
        revenue, margin = detail.get("revenue"), detail.get("net_margin")
        if revenue:
            bits = [f"營收 {_money_span(revenue['low'], revenue['high'], scale)}"]
            if consensus:
                ref = float(consensus["reference_value"]["high"])
                bits += [_versus(revenue, ref, _money(ref, scale)), "更遠年度的共識卡上沒有"]
            else:
                bits.append("卡上沒有共識營收可以比")
            needs.append("，".join(bits[:2]) + "".join(f"；{bit}" for bit in bits[2:]))
        if margin:
            bits = [f"淨利率 {_pct_span(margin)}",
                    _versus(margin, rate, _pct(rate)) if rate is not None else "共識淨利率算不出來"]
            if series:
                best = max(series, key=lambda r: r["net_margin"])
                years = (series[0]["fiscal_label"] if len(series) == 1
                         else f"{series[0]['fiscal_label']}–{series[-1]['fiscal_label']}")
                bits.append(f"卡上財報 {years} 最高 {_pct(best['net_margin'])}（{best['fiscal_label']}）"
                            + ("，沒有一年到過" if margin["low"] > best["net_margin"] else ""))
            needs.append("，".join(bits[:2]) + "".join(f"；{bit}" for bit in bits[2:]))
        out.append({"name": str(row["name"]), "ratio": None if _gone(row["ratio"]) else _ratio_span(row["ratio"]["value"]),
                    "reason": row["ratio"].get("reason") if _gone(row["ratio"]) else None, "needs": needs})
    return out


def card_summary(view: Mapping[str, Any]) -> dict[str, Any]:
    """個股頁頂端那一列（2026-12-09 使用者讀①：已定價與三條線講的是同一件事，合成一列）：
    ① 低谷約現價幾倍；② 現價要的營收是「明年（哪個會計年度、到哪一天）」共識的幾倍——即現價買到哪一年；③ 每個做滿情境的倍數與它要的
    （`ceiling_needs`）。全部是卡上已經算好的數，只排版。算不出來的那一條照說為什麼，不留空。"""
    lines = view["lines"]
    floor = lines["floor"]
    paid = lines["paid_for"]
    consensus = _consensus_revenue(view)
    if consensus:
        ratio = consensus["normal_margin"]["value"]
        # 照印出來的兩位小數比（印 0.83–1.00 卻說「跨過 1」會對不上）
        if round(ratio["high"], 2) <= 1:
            meaning = "不超過 1：明年共識做到，現價就站得住"
        elif round(ratio["low"], 2) > 1:
            meaning = "超過 1：要比明年共識做得多，現價才站得住"
        elif round(ratio["low"], 2) == 1:
            meaning = "從 1 倍起，低端約等於明年共識，另一端需要更多營收"
        else:
            meaning = "跨過 1：明年共識做到可能就夠、也可能不夠"
        paid_text = (f"現價要的營收＝{_year_word(consensus)}共識營收的 {_ratio_span(ratio)}"
                     f"（常態淨利率 {_pct_span(view['basis']['normal_net_margin'])}，本益比 {_times_span(view['basis']['normal_multiple'])}）。{meaning}。")
        rate = (paid["asked_revenue_consensus_margin"].get("detail") or {}).get("consensus_net_margin")
        if consensus.get("consensus_margin") and rate is not None:
            paid_text += f"若維持共識淨利率 {_pct(rate)}，則需共識營收的 {_ratio_span(consensus['consensus_margin']['value'])}。"
    elif _gone(paid["asked_revenue_normal_margin"]):
        paid_text = f"現價要的營收算不出來：{paid['asked_revenue_normal_margin'].get('reason')}"
    else:
        paid_text = "卡上沒有明年的共識營收可以比"
    return {
        "floor": f"算不出來：{floor.get('reason')}" if _gone(floor) else f"低谷情境約現價的 {_ratio_span(floor['value'])}",
        "paid": paid_text,
        "ceilings": ceiling_needs(view),
    }


#: 沒有卡時「已定價嗎」那一句（修訂 A9：系統只剩卡一個來源，沒卡就照說，不退回舊尺）。
NO_CARD_PRICED_LINE = "還沒有三條線卡"


def priced_in_line(view: Mapping[str, Any]) -> dict[str, Any]:
    """「已定價嗎」的**唯一來源**（Phase 9C 修訂 A9，2026-12-09 舊尺全拆）：三條線卡的 ②——現價要的營收是哪一年共識的幾倍。
    短版 ③、完整心跳、候選板與「可開」起始門都照這一份（L16）。`view`＝`alpha.providers.three_lines.card_view` 的回答。

    回 `{has_card, measurable, line, card_id, revision}`：沒卡 `has_card=False`（不擋可開）；卡讀不到 `measurable=False`；
    ② 算得出來（有明年共識可以比、或現價要的營收算得出來）`measurable=True`，`line` 是 `card_summary` 的那一句。"""
    status = view.get("status")
    head = {"card_id": view.get("card_id"), "revision": view.get("revision")}
    if status == "no_card":
        return {"has_card": False, "measurable": None, "line": NO_CARD_PRICED_LINE, **head}
    if status != "ok":
        return {"has_card": True, "measurable": False,
                "line": f"三條線卡讀不到：{view.get('reason') or '沒說為什麼'}", **head}
    asked = view["lines"]["paid_for"]["asked_revenue_normal_margin"]
    measurable = _consensus_revenue(view) is not None or not _gone(asked)
    # 軌別跟著走（修訂 A11）：起始門「分軌」那一項要比敘事的軌別和卡的軌別
    track = (view.get("track") or {}).get("value")
    return {"has_card": True, "measurable": measurable, "line": card_summary(view)["paid"], "track": track, **head}


# ---------------------------------------------------------------- 各節

def _head(view: Mapping[str, Any]) -> list[str]:
    price = view["price"]
    bits = [f'<span class="tl-pill">{_esc(view["track"]["label"])}</span>']
    # 亮起來的旗在卡頭先講一聲（細節在旗那一塊）；沒亮、查不到的不佔卡頭。週期高峰利潤不亮燈（2026-12-08 使用者選 C），不在這裡
    if view["flags"]["supply_clock"].get("raised") is True:
        bits.append('<span class="tl-chip tl-chip-on"><span class="tl-ic">▲</span>供給時鐘撞車</span>')
    if _gone(price):
        bits.append(f"<span>現價{_esc(core._line_text(price))}</span>")
    else:
        bits.append(f"<span>現價 {_esc(core._line_text(price))}（{_esc(price.get('as_of') or '日期不明')}）</span>")
    if view.get("revision") is not None:
        bits.append(f"<span>第 {_esc(view['revision'])} 版（{_esc(str(view.get('created_at') or '')[:10])}）</span>")
    out = ["<header>", f"<h2>{_esc(view.get('ticker'))} 三條線賠率卡</h2>", f'<p class="tl-meta">{"".join(bits)}</p>']
    if view.get("revision_reason"):
        out.append(f'<p class="tl-sub">這一版改了什麼：{_esc(view["revision_reason"])}</p>')
    out.append("</header>")
    return out


def _gaps(view: Mapping[str, Any], notes: Sequence[str]) -> list[str]:
    """只印這張卡自己的：缺口、過期、寫了說明才收的差異有幾條。固定的「不是什麼」不在這裡（模組說明）。"""
    items = [str(note) for note in view.get("caveats") or ()]
    stale = view.get("stale") or {}
    if stale.get("state") and stale["state"] != "fresh":
        items.append(f"可能過期（{stale['state']}）：{stale.get('detail')}")
    old_price = stale.get("price") or {}
    if old_price.get("stale"):
        when = (f"是 {old_price['age_days']} 天前（{old_price.get('as_of')}）的舊價" if old_price.get("age_days") is not None
                else "沒有日期，不知道它多舊")
        items.append(f"現價{when}——卡上每一個比例都照它算")
    explained = [note for note in notes if "寫了說明才收" in note]
    if explained:
        items.append(f"寫卡時有 {len(explained)} 項核對差異是寫了說明才收的：說明在最下面的摺疊裡")
    if not items:
        return []
    out = ['<ul class="tl-gaps">']
    for item in items:  # 引擎的缺口句是「哪裡缺：所以怎麼算」——前半句當標題，後半句小字
        title, mark, rest = item.partition("：")
        out.append(f'<li><b>{_esc(title)}</b><span class="tl-sub">{_esc(rest)}</span></li>' if mark and rest
                   else f"<li><b>{_esc(item)}</b></li>")
    out.append("</ul>")
    return out


_FACTORS = (("revenue", "營收"), ("net_margin", "淨利率"), ("multiple", "本益比"))


def _case_notes(path: str, detail: Mapping[str, Any], reasons: Mapping[str, str],
                conditions: Sequence[str], scale: tuple[float, str]) -> str:
    """數字和理由都取自同一情境。沿用常態倍數的判斷依據由卡提供，不能靠數值相同推斷。"""
    changed = [word for key, word in _FACTORS if detail.get(key) and detail[key]["low"] != detail[key]["high"]]
    title = "看數字依據與條件"
    if len(changed) == 1:
        title = f"只變{changed[0]}，看依據與條件"
    elif changed:
        title = f"同時改變{'、'.join(changed)}，看依據"
    items = []
    for key, word in _FACTORS:
        span = detail.get(key)
        reason = _without_hint(reasons.get(f"{path}.{key}", ""))
        if key == "multiple" and detail.get("multiple_basis") in ("常態區間", "常態區間下緣"):
            normal = _without_hint(reasons.get("normal.multiple", ""))
            reason = f"沿用{detail['multiple_basis']}。{normal or '未附常態倍數理由。'}"
        if not span and not reason:
            continue
        if span:
            if key == "revenue":
                value = _money_span(span["low"], span["high"], scale)
            else:
                value = _pct_span(span) if key == "net_margin" else _times_span(span)
            word += " " + value
        items.append(f"<li><b>{_esc(word)}</b><span>{_esc(reason or '未附理由。')}</span></li>")
    items.extend(f"<li>{_esc(line)}</li>" for line in conditions)
    if not items:
        return ""
    return (f'<tr><td colspan="4"><details><summary>{_esc(title)}</summary>'
            f'<ul class="tl-why">{"".join(items)}</ul></details></td></tr>')


def _change(ratio: float) -> str:
    """由已算好的相對現價倍數改用漲跌幅表示，避免與本益比混讀。"""
    if ratio == 1:
        return "持平"
    delta = (ratio - 1) * 100
    if round(abs(delta)) == 0:
        return "高不到 1%" if delta > 0 else "低不到 1%"
    return f"{delta:+,.0f}%".replace("-", "−")


def _how_table(view: Mapping[str, Any]) -> list[str]:
    """每組乘式下方就地展開數字依據，不必去另一份清單找同名情境。"""
    lines = view["lines"]
    reasons = _reasons(view)
    scenarios: list[tuple[str, Mapping[str, Any], list[str], str]] = []
    floor_detail = lines["floor"].get("detail") or {}
    scenarios.append(("① 安全墊", lines["floor"], [f"情境：{floor_detail['scenario']}"] if floor_detail.get("scenario") else [],
                      "floor"))
    needs = ceiling_needs(view)
    for i, row in enumerate(lines["ceiling"]):
        scenarios.append((f"③ {row['name']}", row["ratio"],
                          [f"要成立：{row['requires']}", f"什麼時候看得出來：{row['by']}",
                           *(f"和共識比｜{line}" for line in needs[i]["needs"])], f"ceiling[{i}]"))
    amounts = [float(cell["detail"]["revenue"]["high"]) for _, cell, _, _ in scenarios
               if (cell.get("detail") or {}).get("revenue")]
    scale = _scale(amounts)
    out = ['<div class="tw"><table>', '<thead><tr><th>營收</th><th>淨利率</th><th>本益比</th>'
           '<th class="r">較現價</th></tr></thead>', '<tbody>']
    for name, cell, conditions, path in scenarios:
        detail = cell.get("detail") or {}
        out.append(f'<tr><td colspan="4"><b>{_esc(name)}</b></td></tr>')
        ends = ("low", "high") if detail.get("revenue") else ()
        if ends and all(detail[k]["low"] == detail[k]["high"] for k, _ in _FACTORS):
            ends = ("low",)
        for end in ends:
            cells = []
            for key, value in (("revenue", _money(detail["revenue"][end], scale)),
                               ("net_margin", _pct(detail["net_margin"][end])),
                               ("multiple", f"{detail['multiple'][end]:g} 倍")):
                source = f"{path}.{key}"
                if key == "multiple" and detail.get("multiple_basis") in ("常態區間", "常態區間下緣"):
                    source = "normal.multiple"
                pos = 0 if end == "low" or (key == "multiple" and detail.get("multiple_basis") == "常態區間下緣") else 1
                hint = _hints(reasons.get(source, ""))[pos]
                note = f'<br><span class="tl-sub">{_esc(hint)}</span>' if hint else ""
                cells.append(f"<td>{_esc(value)}{note}</td>")
            result = "算不出來" if _gone(cell) else _change(cell["value"][end])
            out.append(f'<tr>{"".join(cells)}<td class="r"><b>{_esc(result)}</b></td></tr>')
        out.append(_case_notes(path, detail, reasons, conditions, scale))
    out += ["</tbody>", "</table></div>"]
    credit = view["basis"]["cash_credit"]
    cap = view["basis"]["diluted_market_cap"]
    if not _gone(cap) and not _gone(credit):
        cash = f"加回 {_money(credit['value'], _cash_scale(view))} 現金，再" if credit["value"] else "不計現金，"
        out.append(f'<p class="tl-sub">前三欄相乘後{_esc(cash)}除以稀釋後市值 {_esc(_money(cap["value"], scale))}。'
                   '末欄是試算股價相對現價的漲跌幅，未折現。</p>')
    return out


def _lines_section(view: Mapping[str, Any]) -> list[str]:
    out = ["<section>", "<h3>① 撿錯掉到哪、③ 做滿到哪</h3>", lines_figure(view)]
    for name, cell in _line_rows(view):
        if _gone(cell):
            out.append(f'<p class="tl-sub">{_esc(name)}算不出來：{_esc(cell.get("reason"))}</p>')
    out += _how_table(view)
    out.append("</section>")
    return out


def _paid_section(view: Mapping[str, Any]) -> list[str]:
    paid = view["lines"]["paid_for"]
    out = ["<section>", "<h3>② 現價已經結帳多少</h3>"]
    normal = paid["asked_revenue_normal_margin"]
    if _gone(normal):
        out += [f'<p class="tl-sub">算不出來：{_esc(normal.get("reason"))}</p>', "</section>"]
        return out
    versus = {str(item["reference"]): item for item in paid["versus"]}
    by_consensus = paid["asked_revenue_consensus_margin"]
    rate = (by_consensus.get("detail") or {}).get("consensus_net_margin")
    multiple, margin = view["basis"]["normal_multiple"], view["basis"]["normal_net_margin"]
    income = paid["asked_net_income"]["value"]
    scale = _scale([normal["value"]["high"]])
    out.append('<p>把現價固定，倒推一年要賺多少、要賣多少。本益比給得越高，需要的淨利越少。淨利率越高，需要的營收也越少。</p>')
    out += ['<div class="tw"><table>', '<thead><tr><th>支撐現價的條件</th><th class="r">營收低端</th><th class="r">營收高端</th></tr></thead>', '<tbody>']
    # 營收低端用高本益比、高淨利率。直接讀卡的兩端，不拿四捨五入過的數字再算。
    comparisons = [
        ("本益比", f"{multiple['high']:g} 倍", f"{multiple['low']:g} 倍"),
        ("所需淨利", _money(income["low"], scale), _money(income["high"], scale)),
        ("常態淨利率", _pct(margin["high"]), _pct(margin["low"])),
        ("所需營收", _money(normal["value"]["low"], scale), _money(normal["value"]["high"], scale)),
    ]
    if not _gone(by_consensus) and rate is not None:
        comparisons.append((f"共識淨利率 {_pct(rate)}\n所需營收",
                            _money(by_consensus["value"]["low"], scale), _money(by_consensus["value"]["high"], scale)))
    for label, left, right in comparisons:
        heading = "<br>".join(_esc(line) for line in label.splitlines())
        out.append(f'<tr><th>{heading}</th><td class="r">{_esc(left)}</td><td class="r">{_esc(right)}</td></tr>')
    out += ["</tbody>", "</table></div>"]
    lead = []
    for key in ("consensus_revenue", "guidance"):  # 結論只對共識與指引各說一句；對各個做滿情境的在圖上與「看數字」
        item = versus.get(key)
        if item is None:
            continue
        other = ""
        if item.get("consensus_margin"):
            how = f"照共識淨利率 {_pct(rate)} 算" if rate is not None else "照共識淨利率算"
            other = f'<span class="tl-sub">{_esc(how)}：{_esc(_ratio_span(item["consensus_margin"]["value"]))}</span>'
        lead.append(f'<li><span>照常態淨利率，所需營收是{_esc(item["label"])}的 <b>{_esc(_ratio_span(item["normal_margin"]["value"]))}</b>'
                    f"</span>{other}</li>")
    if lead:
        out += ['<ul class="tl-lead">', *lead, "</ul>"]
    out.append(ladder_figure(view))
    if _gone(by_consensus):
        out.append(f'<p class="tl-sub">共識淨利率那一把尺算不出來：{_esc(by_consensus.get("reason"))}</p>')
    if paid["versus"]:
        out += ["<details>", "<summary>看數字</summary>", '<div class="tw">', "<table>",
                '<thead><tr><th>所需營收是幾倍</th><th class="r">常態淨利率</th><th class="r">共識淨利率</th></tr>'
                "</thead>", "<tbody>"]
        for item in paid["versus"]:
            second = _ratio_span(item["consensus_margin"]["value"]) if item.get("consensus_margin") else "—"
            out.append(f'<tr><td>{_esc(item["label"])}</td><td class="r">{_esc(_ratio_span(item["normal_margin"]["value"]))}</td>'
                       f'<td class="r">{_esc(second)}</td></tr>')
        out += ["</tbody>", "</table>", "</div>", "</details>"]
    out.append("</section>")
    return out


def _clock_block(clock: Mapping[str, Any]) -> list[str]:
    raised = clock.get("raised")
    if raised is True:
        chip = '<span class="tl-chip tl-chip-on"><span class="tl-ic">▲</span>撞車</span>'
        meaning = "對手最早的新產能，不晚於本檔的驗證"
    elif raised is False:
        chip = '<span class="tl-chip">沒撞</span>'
        meaning = "本檔的驗證，早於對手最早的新產能"
    else:
        chip = '<span class="tl-chip tl-chip-na">查不到</span>'
        meaning = str(clock.get("reason") or "日期查不到")
    out = ['<div class="tl-flag">', f'<p class="tl-flag-head"><b>供給時鐘</b>{chip}</p>', f"<p>{_esc(meaning)}</p>"]
    rows = []
    rival, mine = clock.get("earliest_rival"), clock.get("own_qualification")
    if rival:
        rows.append(("對手最早", rival.get("date"), rival.get("who")))
    if mine:
        rows.append(("本檔驗證", mine.get("date"), mine.get("what")))
    if rows:
        out += ['<table class="tl-kv">', "<tbody>"]
        out += [f'<tr><th>{_esc(k)}</th><td class="when">{_esc(when or "日期不明")}</td><td>{_esc(what or "")}</td></tr>'
                for k, when, what in rows]
        out += ["</tbody>", "</table>"]
    out.append("</div>")
    return out


def _peak_block(view: Mapping[str, Any]) -> list[str]:
    peak = view["flags"]["peak_margin"]
    series = [row for row in peak.get("series") or () if row.get("net_margin") is not None]
    # 不亮燈、三個數並排（2026-12-08 使用者選 C）：最新完整年度、分析師估明年、之前各年的中位數——差多少讀的人一眼比，
    # 不印倍數與「差幾個百分點」（那兩個留在 json 與文字卡）；是不是高峰由故事「夢醒」那一節判斷
    out = ['<div class="tl-flag">', '<p class="tl-flag-head"><b>週期高峰利潤</b></p>']
    nxt = peak.get("consensus_next") or {}
    rows: list[tuple[str, str, str]] = []  # (名字, 哪一年, 已跳脫的值)
    newest = peak.get("latest")
    if newest:
        rows.append(("最新一年", str(newest["fiscal_label"]), f"<b>{_esc(_pct(newest['net_margin']))}</b>"))
    if nxt.get("net_margin") is not None:
        count = f"·{nxt['analyst_count']} 家" if nxt.get("analyst_count") is not None else ""
        rows.append(("分析師估", f"{nxt.get('fiscal_label') or '明年'}{count}", f"<b>{_esc(_pct(nxt['net_margin']))}</b>"))
    else:
        rows.append(("分析師估", "明年", "算不出來"))
    if not peak.get("absence_kind"):
        rows.append(("歷史中位數", f"之前 {peak['baseline_years']} 年", _esc(_pct(peak["baseline_median"]))))
    out += ['<table class="tl-kv">', "<tbody>"]
    out += [f'<tr><th>{_esc(k)}</th><td class="when">{_esc(when)}</td><td class="r">{value}</td></tr>' for k, when, value in rows]
    out += ["</tbody>", "</table>"]
    if nxt.get("net_margin") is None:
        out.append(f'<p class="tl-sub">分析師估明年算不出來：{_esc(nxt.get("reason") or "沒有共識")}</p>')
    else:  # 口徑標出來（2026-12-08 使用者照推薦）：美股的分析師數多半不含一次性項目，和財報的淨利率不是同一把尺
        out.append('<p class="tl-sub">分析師預估的淨利率由共識 EPS 與營收推回。歷年數字取自財報，做滿情境另有各自的淨利率假設。</p>')
    if peak.get("absence_kind"):
        out.append(f'<p class="tl-sub">歷史中位數比不出來：{_esc(peak.get("reason"))}</p>')
    if series:
        latest = str((peak.get("latest") or series[-1])["fiscal_label"])
        out.append(time_bars([(str(row["fiscal_label"]), round(float(row["net_margin"]) * 100, 1)) for row in series], "%",
                             latest, highlight_label="最新一年", label="逐年淨利率",
                             caption=f"逐年淨利率（{view['basis']['net_margin_definition']}），由舊到新。"))
    out.append("</div>")
    return out


def _trap_row(title: str, main: Sequence[str], sub: Sequence[str]) -> list[str]:
    """一個陷阱一列：`main` 是已經跳脫過的幾小段（可以帶 <b>；一小段不在中間斷行），`sub` 是純文字的小字。"""
    out = ['<div class="tl-trap">', f'<p class="tl-k">{_esc(title)}</p>', "<div>",
           f'<p class="tl-main">{"".join(f"<span>{part}</span>" for part in main)}</p>']
    out += [f'<p class="tl-sub">{_esc(line)}</p>' for line in sub if line]
    out += ["</div>", "</div>"]
    return out


def _fact(cell: Mapping[str, Any]) -> bool:
    return cell.get("form") == "fact"


def _state(cell: Mapping[str, Any]) -> str:
    return "沒有" if cell.get("form") == "none" else "查不到"


def _traps_section(view: Mapping[str, Any]) -> list[str]:
    rows = _trap_rows(view)
    return ["<section>", "<h3>財報三陷阱</h3>", *rows["cash"], *rows["ownership"], *rows["orders"], "</section>"]


def _trap_rows(view: Mapping[str, Any]) -> dict[str, list[str]]:
    """財報三陷阱的三列（現金、股權、訂單），各自一段——拆進故事時訂單接買方、現金與股權接夢醒（`card_blocks`）。"""
    traps, basis = view["traps"], view["basis"]
    currency = basis["currency"]
    rows: dict[str, list[str]] = {}

    # 現金：自有淨現金一個數＋它是怎麼扣出來的
    cash = traps["cash"]
    scale = _cash_scale(view)
    own = basis["own_net_cash"]
    if _gone(own):
        main = [f"自有淨現金算不出來：{_esc(own.get('reason'))}"]
    else:
        main = [f"自有淨現金 <b>{_esc(_money(own['value'], scale))} {_esc(currency)}</b>"]
        if own["value"] < 0:
            main.append("淨負債：三條線不計現金")
    terms, nothing, unknown = [], [], []
    for key, sign, word in (("unrestricted_cash", "", "現金"), ("short_term_investments", "＋ ", "短期投資"),
                            ("customer_deposits", "− ", "客戶預收款"), ("interest_bearing_debt", "− ", "有息負債")):
        cell = cash[key]
        if _fact(cell):
            terms.append(f"{sign}{word} {_money(cell['value'], scale)}")
        else:
            (nothing if cell.get("form") == "none" else unknown).append(word)
    share = traps["ownership"]["attributable_share"]
    formula = " ".join(terms)
    if _fact(share):
        formula += f"，× 歸屬母公司 {_pct(share['value'])}"
    sub = [formula]
    extra = []
    if nothing:
        extra.append(f"沒有：{'、'.join(nothing)}")
    if unknown:
        extra.append(f"查不到：{'、'.join(unknown)}")
    restricted = cash["restricted_cash"]
    extra.append(f"受限現金 {_money(restricted['value'], scale)}，不算" if _fact(restricted) else f"受限現金：{_state(restricted)}")
    sub.append("；".join(extra))
    rows["cash"] = _trap_row("現金", main, sub)

    # 股權：稀釋、歸屬、贖回條款
    own_cells = traps["ownership"]
    basic, extra_shares, redeem = own_cells["basic_shares"], own_cells["dilutive_shares"], own_cells["redemption_terms"]
    main, sub = [], []
    # 「還沒發的」寫在標籤上（2026-12-08 試排 B）：故事講的多半是已經發出去的股數（例如兩年多三成），
    # 各卡納入的工具不同，不能在股數旁列出所有可能的工具，讓人以為都已算入。
    if _fact(basic) and _fact(extra_shares) and basic["value"]:
        main.append(f"還沒發的股數 <b>+{_esc(_pct(extra_shares['value'] / basic['value']))}</b>")
        sub.append(f"基本 {_shares(basic['value'])} ＋ 卡內計入、還沒發的 {_shares(extra_shares['value'])}。實際稀釋視發行或轉換而定。")
    elif _fact(basic):
        main.append(f"還沒發的股數：{_state(extra_shares)}")
        sub.append(f"基本 {_shares(basic['value'])}" + (f"；{extra_shares.get('reason')}" if extra_shares.get("form") == "absent" else ""))
    else:
        main.append(f"基本股數：{_state(basic)}")
    if _fact(share):
        main.append(f"歸屬母公司 {_esc(_pct(share['value']))}")
    elif share.get("form") == "none":
        main.append("沒有少數股權")
    else:
        main.append("歸屬比例查不到")
        sub.append(f"歸屬比例查不到：{share.get('reason')}")
    if _fact(redeem):
        main.append("贖回條款：有")
        sub.append(str(redeem.get("summary") or ""))
    else:
        main.append(f"贖回條款：{_state(redeem)}")
        if redeem.get("form") == "absent":
            sub.append(f"贖回條款查不到：{redeem.get('reason')}")
    rows["ownership"] = _trap_row("股權", main, sub)

    # 訂單：集中度、在手訂單、可否取消
    orders = traps["orders"]
    main, sub = [], []
    for key, word in (("top_customer_share", "最大客戶"), ("top3_customer_share", "前三大")):
        cell = orders[key]
        when = f"（{cell['fiscal_label']}）" if cell.get("fiscal_label") else ""  # 全年還是單季（9B.4 定版；沒寫的舊卡不印）
        main.append(f"{word} {_esc(_pct(cell['value']))}{_esc(when)}" if _fact(cell) else f"{word}{_state(cell)}")
        if cell.get("form") == "absent":
            sub.append(f"{word}查不到：{cell.get('reason')}")
    backlog = orders["backlog"]
    if _fact(backlog):
        main.append(f"在手訂單 {_esc(_money(backlog['value'], _scale([backlog['value']])))} {_esc(currency)}")
    else:
        main.append(f"在手訂單{_state(backlog)}")
        if backlog.get("form") == "absent":
            sub.append(f"在手訂單查不到：{backlog.get('reason')}")
    cancel = orders["cancellability"]
    if _fact(cancel):
        main.append(_esc(CANCELLABILITY_WORDS.get(str(cancel.get("choice")), str(cancel.get("choice")))))
    else:
        main.append(f"可否取消：{_state(cancel)}")
        if cancel.get("form") == "absent":
            sub.append(f"可否取消查不到：{cancel.get('reason')}")
    rows["orders"] = _trap_row("訂單", main, sub)
    return rows


def _more(view: Mapping[str, Any], notes: Sequence[str]) -> list[str]:
    """最下面的摺疊：口徑、假設的理由、寫卡時的核對、版本。"""
    basis = view["basis"]
    currency = basis["currency"]
    out = ['<details class="tl-more">', "<summary>口徑、假設的理由、寫卡時的核對</summary>", "<h4>口徑</h4>", "<ul>",
           f"<li>財報幣別 {_esc(currency)}；資產負債表日 {_esc(basis['balance_sheet_period_end'])}；"
           f"淨利率＝{_esc(basis['net_margin_definition'])}</li>"]
    cap, credit, paid_base = basis["diluted_market_cap"], basis["cash_credit"], basis["paid_base"]
    if not (_gone(cap) or _gone(credit) or _gone(paid_base)):
        scale = _scale([cap["value"]])
        out.append(f"<li>稀釋後市值 {_esc(_money(cap['value'], scale))} − 計入的現金 {_esc(_money(credit['value'], scale))} ＝ 出價 "
                   f"{_esc(_money(paid_base['value'], scale))}（{_esc(currency)}）</li>")
    else:
        out += [f"<li>{_esc(cell.get('label'))}算不出來：{_esc(cell.get('reason'))}</li>" for cell in (cap, credit, paid_base)
                if _gone(cell)]
    units = basis["listed_units"]
    ratio = (units.get("detail") or {}).get("ordinary_per_listed_unit")
    if _gone(units):
        out.append(f"<li>掛牌單位數算不出來：{_esc(units.get('reason'))}</li>")
    elif ratio != 1:
        out.append(f"<li>1 個掛牌單位＝{ratio:g} 股普通股</li>")
    out += ["</ul>", "<h4>假設的理由</h4>", "<ul>",
            f"<li><b>軌別：{_esc(view['track']['label'])}</b>　{_esc(view['track']['reason'])}</li>",
            f"<li><b>常態倍數 {_esc(_times_span(basis['normal_multiple']))}</b>　{_esc(_without_hint(basis['normal_multiple']['reason']))}</li>",
            f"<li><b>常態淨利率 {_esc(_pct_span(basis['normal_net_margin']))}</b>　{_esc(basis['normal_net_margin']['reason'])}</li>",
            "</ul>"]
    clock = view["flags"]["supply_clock"]
    written = [(word, row) for word, row in (("對手最早", clock.get("earliest_rival")), ("本檔驗證", clock.get("own_qualification")))
               if row and row.get("as_written")]
    if written:
        out += ["<h4>供給時鐘的日期，原文怎麼寫</h4>", "<ul>",
                *(f"<li>{_esc(word)} {_esc(row.get('date'))}：{_esc(row['as_written'])}</li>" for word, row in written), "</ul>"]
    forms: dict[str, int] = {}
    for entry in view.get("inputs") or ():
        if entry.get("parts"):  # 幾格相加的合計不另算一格
            continue
        forms[entry["form"]] = forms.get(entry["form"], 0) + 1
    out += ["<h4>寫卡時的核對</h4>", "<ul>",
            f"<li>事實 {forms.get('fact', 0)} 格（附逐字出處）、假設 {forms.get('assumption', 0)} 格（附理由）、"
            f"查過沒有 {forms.get('none', 0)} 格、查不到 {forms.get('absent', 0)} 格</li>",
            *(f"<li>{_esc(note)}</li>" for note in notes), "</ul>"]
    if view.get("card_id"):
        out.append(f'<p class="tl-sub">卡號 {_esc(view["card_id"])}。逐格出處：three-lines show {_esc(view.get("ticker"))} --format json</p>')
    out.append("</details>")
    return out


def card_fragment(view: Mapping[str, Any]) -> str:
    """一張做深卡的 HTML 片段（`<article class="tl-card">…`）。`view`＝`card_view` 回的、`status == "ok"` 的那一份。"""
    notes = core.check_notes(view.get("check_summary"))
    parts = ['<article class="tl-card">', *_head(view), *_gaps(view, notes), *_lines_section(view), *_paid_section(view),
             "<section>", "<h3>兩面旗</h3>", *_clock_block(view["flags"]["supply_clock"]), *_peak_block(view),
             "</section>", *_traps_section(view), *_more(view, notes), "</article>"]
    return "\n".join(parts)


#: 卡拆成四塊、各接在故事頁講同一件事的那一節後面（Phase 9B plan 修訂 A5：2026-12-08 使用者讀試排 B「可以先訂一版」；
#: 9C 用 APP 的真實頁面驗過才定版）。鍵＝故事頁那一節的 id（題號），值＝那一塊的灰框標題；順序＝故事頁 v4 的節序。
CARD_BLOCK_PLACES: tuple[tuple[str, str], ...] = (
    ("q6", "三條線賠率卡・照當天的價格現算"),
    ("q7", "三條線賠率卡・供給時鐘"),
    ("q8", "三條線賠率卡・財報三陷阱：訂單"),
    ("q12", "三條線賠率卡・財報三陷阱：現金與股權、週期高峰利潤"),
)


def card_blocks(view: Mapping[str, Any]) -> dict[str, str]:
    """卡拆成四塊（各自一個 `<article class="tl-card">`，卡的樣式照套）：鍵照 `CARD_BLOCK_PLACES`。

    q6＝卡頭、這張卡自己的缺口、①③ 尺、② 營收階梯、口徑與假設的摺疊（夢多大）；q7＝供給時鐘（對手）；q8＝訂單（買方）；
    q12＝現金與股權、週期高峰利潤（夢醒）。內容和 `card_fragment` 同一批函式產生、一個字都不另寫；接進 APP、頁首那一行連結、
    拿掉第 9 題的「已定價嗎」灰框是 9C 的事——9C 照鍵接，不必自己拆 HTML（試排 B 是照結構拆的）。"""
    notes = core.check_notes(view.get("check_summary"))
    rows = _trap_rows(view)

    def block(*parts: str) -> str:
        return "\n".join(['<article class="tl-card">', *parts, "</article>"])

    return {
        "q6": block(*_head(view), *_gaps(view, notes), *_lines_section(view), *_paid_section(view), *_more(view, notes)),
        "q7": block("<section>", *_clock_block(view["flags"]["supply_clock"]), "</section>"),
        "q8": block("<section>", "<h3>財報三陷阱：訂單</h3>", *rows["orders"], "</section>"),
        "q12": block("<section>", "<h3>財報三陷阱：現金與股權</h3>", *rows["cash"], *rows["ownership"], "</section>",
                     "<section>", *_peak_block(view), "</section>"),
    }


# ---------------------------------------------------------------- 樣式與單檔網頁

#: 卡的樣式：只用 APP 的色票變數（`webapp/static/styles.css`），不寫死顏色；先照手機寬排。
CARD_CSS = """
.tl-card { --tl-plane: var(--bg); display: flex; flex-direction: column; gap: 26px; margin: 0; font-size: 15px;
  line-height: 1.6; color: var(--text); }
.tl-card * { box-sizing: border-box; }
.tl-card h2, .tl-card h3, .tl-card h4, .tl-card p, .tl-card ul, .tl-card figure, .tl-card table { margin: 0; }
.tl-card h2 { font-size: 21px; line-height: 1.35; font-weight: 700; }
.tl-card h3 { font-size: 16px; line-height: 1.45; font-weight: 700; }
.tl-card h4 { font-size: 12.5px; font-weight: 700; color: var(--muted); }
.tl-card header, .tl-card section { display: flex; flex-direction: column; gap: 10px; min-width: 0; }
.tl-card header { gap: 6px; }
.tl-card ul { padding-left: 1.2em; }
.tl-card b { font-weight: 700; }
.tl-card .tl-meta { display: flex; flex-wrap: wrap; align-items: center; gap: 4px 10px; font-size: 13px; color: var(--muted); }
.tl-card .tl-pill { padding: 0 9px; border: 1px solid var(--border); border-radius: 999px; font-size: 12.5px; line-height: 1.7;
  color: var(--text); white-space: nowrap; }
.tl-card .tl-sub { font-size: 12.5px; line-height: 1.6; color: var(--muted); font-weight: 400; }
.tl-card .tl-gaps { list-style: none; display: flex; flex-direction: column; gap: 6px; padding: 8px 12px;
  border-left: 3px solid var(--viz-warning); border-radius: 0 8px 8px 0; background: var(--surface);
  font-size: 13.5px; line-height: 1.5; }
.tl-card .tl-gaps li { display: flex; flex-direction: column; }
.tl-card .tl-gaps b { font-weight: 600; }
.tl-card .tl-lead { list-style: none; padding: 0; display: flex; flex-direction: column; gap: 8px; }
.tl-card .tl-lead li { display: flex; flex-direction: column; }
.tl-card .tl-lead b { font-size: 18px; white-space: nowrap; }
.tl-card figure { display: flex; flex-direction: column; gap: 8px; min-width: 0; }
.tl-card figcaption { font-size: 12.5px; line-height: 1.6; color: var(--muted); }
.tl-card svg { display: block; width: 100%; max-width: 560px; height: auto; color: var(--text); font-size: 12px; }
.tl-card svg text { fill: currentColor; }
.tl-card svg text.muted, .tl-card svg .tl-q { fill: var(--muted); }
.tl-card svg .tl-n { font-size: 13px; }
.tl-card svg .tl-v { font-size: 14px; font-weight: 700; }
.tl-card svg .tl-b { font-weight: 700; }
.tl-card svg .tl-ax { font-size: 11px; }
.tl-card svg .tl-track { fill: var(--border); }
.tl-card svg .tl-range { fill: var(--viz-s1); }
.tl-card svg .tl-dot { stroke: var(--tl-plane); stroke-width: 2; }
.tl-card svg .tl-now { stroke: var(--text); stroke-width: 1.5; }
.tl-card svg .tl-bar { fill: var(--viz-muted); }
.tl-card svg .tl-bar-soft { fill: color-mix(in srgb, var(--viz-muted) 40%, var(--tl-plane)); }
.tl-card svg .tl-hi { fill: var(--viz-s1); }
.tl-card svg .tl-hi-soft { fill: color-mix(in srgb, var(--viz-s1) 42%, var(--tl-plane)); }
.tl-card svg .bar { fill: var(--viz-muted); }
.tl-card svg .bar-alt { fill: var(--viz-s1); }
.tl-card svg .axis { stroke: var(--viz-axis); }
.tl-card details { font-size: 13px; line-height: 1.6; color: var(--muted); }
.tl-card details > summary { cursor: pointer; width: fit-content; }
.tl-card details > * + * { margin-top: 8px; }
.tl-card details li { margin-top: 4px; }
.tl-card details b { color: var(--text); }
.tl-card .tl-why { list-style: none; padding: 0; }
.tl-card .tl-why li { display: flex; flex-direction: column; margin-top: 8px; }
.tl-card .tw { overflow-x: auto; min-width: 0; }
.tl-card table { border-collapse: collapse; width: 100%; font-size: 13px; line-height: 1.5; }
.tl-card th, .tl-card td { text-align: left; vertical-align: top; padding: 5px 10px 5px 0; border-bottom: 1px solid var(--border); }
.tl-card th { font-size: 12px; font-weight: 700; color: var(--muted); }
.tl-card td.r, .tl-card th.r { text-align: right; padding-right: 0; padding-left: 10px; white-space: nowrap;
  font-variant-numeric: tabular-nums; }
.tl-card .tl-flag { display: flex; flex-direction: column; gap: 6px; padding-top: 10px; border-top: 1px solid var(--border); }
.tl-card .tl-flag-head { display: flex; flex-wrap: wrap; align-items: center; gap: 4px 8px; }
.tl-card .tl-chip { display: inline-flex; align-items: center; gap: 4px; padding: 0 9px; border: 1px solid var(--border);
  border-radius: 999px; font-size: 12.5px; line-height: 1.7; white-space: nowrap; color: var(--text); }
.tl-card .tl-chip-on { border-color: var(--viz-warning); }
.tl-card .tl-chip-on .tl-ic { color: var(--viz-warning); font-size: 10px; }
.tl-card .tl-chip-na { border-style: dashed; color: var(--muted); }
.tl-card .tl-kv { font-size: 13.5px; }
.tl-card .tl-kv th { width: 4.6em; white-space: nowrap; font-size: 12.5px; }
.tl-card .tl-kv td.when { width: 6.6em; white-space: nowrap; font-variant-numeric: tabular-nums; color: var(--muted); }
.tl-card .tl-trap { display: grid; grid-template-columns: 2.6em 1fr; gap: 0 10px; padding-top: 10px;
  border-top: 1px solid var(--border); }
.tl-card .tl-trap > div { display: flex; flex-direction: column; gap: 3px; min-width: 0; }
.tl-card .tl-k { font-size: 13px; font-weight: 700; color: var(--muted); padding-top: 1px; }
.tl-card .tl-main { display: flex; flex-wrap: wrap; gap: 0 16px; }
.tl-card .tl-more { padding-top: 12px; border-top: 1px solid var(--border); }
""".strip()

#: 單檔網頁自帶的色票（值必須等於 `webapp/static/styles.css` 的——`tests/test_three_lines_page.py` 釘著）
PAGE_TOKENS: Mapping[str, Mapping[str, str]] = {
    "dark": {"--bg": "#0e1116", "--surface": "#161b22", "--border": "#2b333d", "--text": "#e6edf3", "--muted": "#9aa7b4",
             "--dim": "#6f7d8c", "--viz-s1": "#3987e5", "--viz-warning": "#fab219", "--viz-axis": "#383835",
             "--viz-muted": "#898781"},
    "light": {"--bg": "#f6f8fa", "--surface": "#ffffff", "--border": "#d8dee4", "--text": "#1f2328", "--muted": "#57606a",
              "--dim": "#7a828b", "--viz-s1": "#2a78d6", "--viz-warning": "#fab219", "--viz-axis": "#c3c2b7",
              "--viz-muted": "#898781"},
}
THEMES: tuple[str, ...] = ("auto", "dark", "light")

_PAGE_BASE = """
html { -webkit-text-size-adjust: 100%; }
body { margin: 0; background: var(--bg); color: var(--text);
  font: 15px/1.55 -apple-system, BlinkMacSystemFont, "Segoe UI", "Noto Sans TC", "PingFang TC", "Microsoft JhengHei",
    system-ui, sans-serif; }
main { padding: 16px; max-width: 560px; margin: 0 auto; }
""".strip()


def _tokens(theme: str) -> str:
    def block(name: str) -> str:
        return ":root { " + " ".join(f"{key}: {value};" for key, value in PAGE_TOKENS[name].items()) + " }"

    if theme == "auto":  # 跟著裝置的深淺色走（和 APP 一樣：預設深色）
        return f"{block('dark')}\n@media (prefers-color-scheme: light) {{ {block('light')} }}"
    return block(theme)


def card_page(view: Mapping[str, Any], *, theme: str = "auto") -> str:
    """單檔網頁：片段＋自帶的色票與樣式（一個 `<style>`，沒有任何 script、沒有對外連結）。`theme` 可以釘成深色或淺色（截圖用）。"""
    if theme not in THEMES:
        raise ValueError(f"theme 要是 {list(THEMES)} 之一，收到 {theme!r}")
    scheme = "dark light" if theme == "auto" else theme
    return "\n".join([
        "<!doctype html>",
        '<html lang="zh-Hant">',
        "<head>",
        '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        f'<meta name="color-scheme" content="{scheme}">',
        f"<title>{_esc(view.get('ticker'))} 三條線賠率卡</title>",
        f"<style>\n{_tokens(theme)}\n{_PAGE_BASE}\n{CARD_CSS}\n</style>",
        "</head>",
        "<body>",
        "<main>",
        card_fragment(view),
        "</main>",
        "</body>",
        "</html>",
        "",
    ])


__all__ = ["CANCELLABILITY_WORDS", "CARD_CSS", "NO_CARD_PRICED_LINE", "PAGE_TOKENS", "THEMES", "card_fragment", "card_page",
           "ladder_figure", "lines_figure", "priced_in_line"]
