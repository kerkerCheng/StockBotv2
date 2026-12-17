"""故事頁的圖（Phase 8 plan `docs/plans/2026-11-26-001-feat-phase8-story-page-app-plan.md` Step 8.4b；後兩張 2026-12-08 加）。

- `ladder_map`：誰賣給誰——由下往上幾排，主角標色。
- `time_bars`：量或錢的時間長條（可以有負的、可以缺）。
- `price_log`：對數股價折線＋編號事件，圖上寫明畫到哪一天；圖下一張編號清單（編號、日期、那天的收盤、一句）。
- `maker_grid`：產品 × 誰在做——列是產品、欄是廠商，每格一個記號（量產／少量／開發中／沒有／不知道），主角那一欄標色。
- `supply_clock`：供給的時間線——誰的新量哪天開出、缺口撐到哪天，一列一件事，畫一條「今天」。
  後兩張是 skill「頁面 v4」的背景圖與對手那一節的圖：2026-12-08 使用者讀富喬試排頁「怎麼把這麼多產品與這麼多對手的
  background簡潔的一目了然」。⚠ 頁面上 svg 的字一律 12px（`story.css` 的 `.story-page svg text`，蓋過字級屬性），
  所以這兩張只換行、截斷，不靠縮字。

純函式：呼叫的人把數列傳進來，回傳一段 `<figure><svg>…</svg><figcaption>…</figcaption></figure>`（股價圖在 svg 與圖說之間
多一張 `<ol class="events">`）——只用片段白名單裡的標籤與屬性
（`alpha.narrative.story_page`；寫入與物化兩道照樣檢查），顏色只用 class（`webapp/static/story.css`：tier、focus、muted、line、
series-1、bar、bar-alt、grid、axis），寬度照手機（`viewBox` 寬 360）。不抓資料、不讀帳、不看今天的日期；同樣的輸入兩次輸出一字不差。
空數列回一張寫明「沒有資料」的圖，不丟例外。字寬是估的（全形一字＝字級、其餘約 0.6 字級）：放不下就換兩行、再縮字、最後才截斷；
會撞在一起的數字標籤照優先順序放、撞到的略過（值照樣在 aria-label 與圖說裡）。畫完照 skill 用 headless 的 390 寬自檢看一次疊字。
"""
from __future__ import annotations

import html
import math
import re
import unicodedata
from datetime import date, timedelta
from typing import Iterable, Mapping, Sequence

WIDTH = 360
_PAD = 10
_FONT = 12
_SMALL = 11
_MIN_FONT = 9


# ---------------------------------------------------------------- 共用

def _f(value: float) -> str:
    """座標寫法固定（一位小數、去尾零）：同樣的輸入兩次輸出一字不差，檔案也不會被長小數撐大。"""
    text = f"{value:.1f}".rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text


def _esc(text: object) -> str:
    return html.escape(str(text), quote=True)


def text_width(text: str, size: float = _FONT) -> float:
    """估字寬（px）：全形字一個字寬＝字級，其餘約 0.6 字級。只拿來判斷要不要換行、縮字或略過標籤。"""
    return sum(size if unicodedata.east_asian_width(ch) in ("W", "F") else size * 0.6 for ch in text)


def _split2(text: str) -> list[str]:
    """拆成兩行：離一半最近的自然斷點（括號前、空白頓號斜線與右括號後）；沒有就從字寬的一半斷。"""
    half = text_width(text) / 2
    best, best_gap = max(1, len(text) // 2), None
    for i in range(1, len(text)):
        natural = text[i - 1] in " 、／/）)" or text[i] in "（("
        gap = abs(text_width(text[:i]) - half) - (half if natural else 0)
        if best_gap is None or gap < best_gap:
            best, best_gap = i, gap
    return [text[:best].strip() or text[:best], text[best:].strip() or text[best:]]


def _fit(text: str, width: float, *, size: int = _FONT) -> tuple[list[str], int]:
    """放進 `width` 寬：一行 → 兩行 → 縮字 → 截斷（最後一招，加「…」）。回 (各行, 字級)。"""
    if text_width(text, size) <= width:
        return [text], size
    parts = _split2(text) if len(text) > 1 else [text]
    for candidate in range(min(size, _SMALL), _MIN_FONT - 1, -1):
        if max(text_width(p, candidate) for p in parts) <= width:
            return parts, candidate
    clipped = []
    for part in parts:
        while part and text_width(part + "…", _MIN_FONT) > width:
            part = part[:-1]
        clipped.append(part + "…")
    return clipped, _MIN_FONT


def _text(lines: Sequence[str], *, x: float, y: float, size: int, anchor: str = "middle",
          cls: str | None = None, bold: bool = False) -> str:
    """一段字（`y`＝第一行的基線）；兩行用 tspan。"""
    attrs = f'x="{_f(x)}" y="{_f(y)}" text-anchor="{anchor}"'
    if size != _FONT:
        attrs += f' font-size="{size}"'
    if bold:
        attrs += ' font-weight="700"'
    if cls:
        attrs += f' class="{cls}"'
    if len(lines) == 1:
        return f"<text {attrs}>{_esc(lines[0])}</text>"
    spans = [f'<tspan x="{_f(x)}" dy="{_f(0 if i == 0 else size * 1.2)}">{_esc(line)}</tspan>'
             for i, line in enumerate(lines)]
    return f"<text {attrs}>{''.join(spans)}</text>"


def _figure(height: float, label: str, body: Sequence[str], caption: str, after: Sequence[str] = ()) -> str:
    # svg 的 title 只放字、字裡像標記的也擋（`story_page.SVG_TEXT_ONLY`）：名字裡的角括號在 title 裡換成全形
    words = label.replace("<", "＜").replace(">", "＞")
    return "\n".join([
        "<figure>",
        f'<svg viewBox="0 0 {WIDTH} {_f(height)}" role="img" aria-label="{_esc(label)}">',
        f"<title>{_esc(words)}</title>",
        *body,
        "</svg>",
        *after,
        f"<figcaption>{_esc(caption)}</figcaption>",
        "</figure>",
    ])


def _empty(label: str, caption: str | None, note: str | None = None) -> str:
    body = [_text(["沒有資料"], x=WIDTH / 2, y=30, size=_FONT, cls="muted")]
    if note:
        body.append(_text([note], x=WIDTH / 2, y=48, size=10, cls="muted"))
    return _figure(60, f"{label}：沒有資料", body, caption or f"{label}：沒有資料。")


def _num(value: float) -> str:
    """值的寫法：整數加千分位；不是整數的留一位小數。"""
    if abs(value - round(value)) < 1e-9:
        return f"{int(round(value)):,}"
    return f"{value:,.1f}"


def _price(value: float) -> str:
    """收盤的寫法（圖下的編號清單）：千分位、最多兩位小數、去尾零——298.91、660、0.32。"""
    return f"{value:,.2f}".rstrip("0").rstrip(".")


def _short(value: float) -> str:
    """刻度字：一萬以上寫成「20萬」（韓股、日股的價位放得進左邊那一欄）。"""
    if abs(value) >= 10_000:
        return f"{value / 10_000:g}萬"
    return _num(value)


def _clear(box: tuple[float, float, float, float], placed: list[tuple[float, float, float, float]]) -> bool:
    """(左, 上, 右, 下) 跟已經放的都不重疊（留 2px）。"""
    left, top, right, bottom = box
    return all(right + 2 <= a or left - 2 >= c or bottom + 2 <= b or top - 2 >= d for a, b, c, d in placed)

# ---------------------------------------------------------------- 誰賣給誰

_ROW_H = 36
_GAP_Y = 26
_GAP_X = 8
_MAX_PER_ROW = 4


def ladder_map(tiers: Sequence[Sequence[str]], focus: str | Iterable[str] = (), *,
               links: Sequence[tuple[str, str]] | None = None, label: str = "誰賣給誰",
               caption: str | None = None) -> str:
    """誰賣給誰。`tiers` 由下往上給（第 0 排＝貨的起點，最後一排＝最終買家），每排一串名字；`focus` 的格標色。
    `links`＝(賣方, 買方) 成對（只畫買方在上面的）；沒給就把每一排連到上一排的每一格。一排超過四格時收成「另 N 家」
    （全名照樣在 aria-label）。"""
    rows = [[str(n).strip() for n in row if str(n).strip()] for row in tiers]
    rows = [row for row in rows if row]
    if not rows:
        return _empty(label, caption)
    focus_set = {focus} if isinstance(focus, str) else {str(f) for f in focus}
    shown = [row if len(row) <= _MAX_PER_ROW else row[:_MAX_PER_ROW - 1] + [f"另 {len(row) - _MAX_PER_ROW + 1} 家"]
             for row in rows]
    height = _PAD * 2 + len(shown) * _ROW_H + (len(shown) - 1) * _GAP_Y
    boxes: dict[str, list[tuple[float, float, int]]] = {}
    cells: list[str] = []
    for i, row in enumerate(shown):
        top = height - _PAD - (i + 1) * _ROW_H - i * _GAP_Y
        width = (WIDTH - 2 * _PAD - (len(row) - 1) * _GAP_X) / len(row)
        for j, name in enumerate(row):
            left = _PAD + j * (width + _GAP_X)
            cls = "tier focus" if name in focus_set else "tier"
            cells.append(f'<rect class="{cls}" x="{_f(left)}" y="{_f(top)}" width="{_f(width)}" '
                         f'height="{_ROW_H}" rx="4"></rect>')
            lines, size = _fit(name, width - 8)
            first = top + _ROW_H / 2 + size * 0.35 - (size * 0.6 if len(lines) == 2 else 0)
            cells.append(_text(lines, x=left + width / 2, y=first, size=size))
            boxes.setdefault(name, []).append((left + width / 2, top, i))
    pairs: list[tuple[str, str]] = list(links) if links is not None else [
        (low, high) for i in range(len(shown) - 1) for low in shown[i] for high in shown[i + 1]]
    edges: list[str] = []
    for seller, buyer in pairs:
        for sx, stop, si in boxes.get(seller, ()):
            for bx, btop, bi in boxes.get(buyer, ()):
                if bi > si:
                    edges.append(f'<line class="line" x1="{_f(sx)}" y1="{_f(stop)}" x2="{_f(bx)}" '
                                 f'y2="{_f(btop + _ROW_H)}"></line>')
    named = "；".join("、".join(row) for row in reversed(rows))
    return _figure(height, f"{label}（由上往下：{named}）", [*edges, *cells], caption or f"{label}：貨由下往上賣。")

# ---------------------------------------------------------------- 時間長條

_BARS_H = 170
_BARS_BOTTOM = 26


def time_bars(rows: Sequence[tuple[str, float | None]], unit: str, highlight: str | Iterable[str] = (), *,
              highlight_label: str = "標色的那幾根", label: str | None = None, caption: str | None = None) -> str:
    """量或錢的時間長條。`rows`＝(期間, 值) 由舊到新；值可以是負的（從零往下畫）、可以是 None（缺，印「—」）。
    `highlight` 的那幾根換色，圖上一行圖例寫 `highlight_label`（顏色不單獨帶意思）。值的字：六根以內全標，多了只標
    標色的、最新、最大、最小、最舊——撞在一起的照這個順序略過。"""
    data = [(str(k), None if v is None else float(v)) for k, v in rows]
    title = label or f"時間長條（{unit}）"
    present = [i for i, (_k, v) in enumerate(data) if v is not None]
    if not present:
        return _empty(title, caption)
    marked = {highlight} if isinstance(highlight, str) else {str(h) for h in highlight}
    values = [data[i][1] for i in present]
    low, high = min(0.0, min(values)), max(0.0, max(values))
    unit_text = f"單位：{unit}"
    legend_row2 = bool(marked) and text_width(unit_text, _SMALL) + text_width(highlight_label, _SMALL) + 40 > WIDTH - 2 * _PAD
    plot_top = 34 + (14 if legend_row2 else 0)
    plot_bottom = _BARS_H - _BARS_BOTTOM - (_SMALL + 4 if low < 0 else 0)

    def y_of(v: float) -> float:
        return plot_bottom - (v - low) / ((high - low) or 1.0) * (plot_bottom - plot_top)

    zero = y_of(0.0)
    n = len(data)
    slot = (WIDTH - 2 * _PAD) / n
    bar_w = min(36.0, slot * 0.62)
    body = [_text([unit_text], x=_PAD, y=14, size=_SMALL, anchor="start", cls="muted")]
    if marked:
        legend_y = 28 if legend_row2 else 14
        body.append(f'<rect class="bar-alt" x="{_f(WIDTH - _PAD - 10)}" y="{_f(legend_y - 9)}" width="10" height="10" '
                    'rx="2"></rect>')
        body.append(_text([highlight_label], x=WIDTH - _PAD - 14, y=legend_y, size=_SMALL, anchor="end", cls="muted"))
    body.append(f'<line class="axis" x1="{_PAD}" y1="{_f(zero)}" x2="{WIDTH - _PAD}" y2="{_f(zero)}"></line>')
    tops: dict[int, tuple[float, float]] = {}
    for i, (key, value) in enumerate(data):
        cx = _PAD + slot * (i + 0.5)
        if value is None:
            body.append(_text(["—"], x=cx, y=zero - 4, size=_SMALL, cls="muted"))
            continue
        top, bottom = sorted((y_of(value), zero))
        tops[i] = (top, bottom)
        body.append(f'<rect class="{"bar-alt" if key in marked else "bar"}" x="{_f(cx - bar_w / 2)}" y="{_f(top)}" '
                    f'width="{_f(bar_w)}" height="{_f(max(bottom - top, 1.0))}" rx="2"></rect>')
    # 值的字：照優先順序放，撞到的略過
    order = present if n <= 6 else list(dict.fromkeys(
        [i for i in reversed(present) if data[i][0] in marked]
        + [present[-1], max(present, key=lambda i: data[i][1]), min(present, key=lambda i: data[i][1]), present[0]]))
    placed: list[tuple[float, float, float, float]] = []
    for i in order:
        value = data[i][1]
        top, bottom = tops[i]
        cx = _PAD + slot * (i + 0.5)
        y = top - 4 if value >= 0 else bottom + _SMALL
        w = text_width(_num(value), _SMALL)
        box = (cx - w / 2, y - _SMALL, cx + w / 2, y)
        if box[0] >= 0 and box[2] <= WIDTH and _clear(box, placed):
            placed.append(box)
            body.append(_text([_num(value)], x=cx, y=y, size=_SMALL))
    # 期間的字：每 step 根一個（最新那根一定有），貼邊的往裡收
    label_w = max(text_width(k, _SMALL) for k, _v in data)
    step = max(1, math.ceil((label_w + 4) / slot))
    for i, (key, _value) in enumerate(data):
        if (n - 1 - i) % step:
            continue
        w = text_width(key, _SMALL)
        cx = min(max(_PAD + slot * (i + 0.5), w / 2 + 1), WIDTH - w / 2 - 1)
        body.append(_text([key], x=cx, y=_BARS_H - 8, size=_SMALL, cls="muted"))
    aria = f"{title}：" + "、".join(f"{k} {'—' if v is None else _num(v)}" for k, v in data)
    return _figure(_BARS_H, aria, body, caption or f"{title}，由舊到新。")

# ---------------------------------------------------------------- 對數股價

_PRICE_H = 218
_PRICE_LEFT = 40
_PRICE_TOP = 40          # 最高點上的事件圓圈不壓到「畫到哪一天」那一行（原 34：2026-12-08 大量手機寬自檢，最高點的圈
#                          離那一行只剩約 5 單位，Edge 的中文字框就碰到了——估算的字框量不到，只能多留白）
_PRICE_BOTTOM = 26
_MARK_R = 7
_MAX_POINTS = 360


def _day(value: object) -> date:
    return value if isinstance(value, date) else date.fromisoformat(str(value)[:10])


def _log_ticks(lo: float, hi: float, fallback: tuple[float, float]) -> list[float]:
    """1–2–5 刻度，落在 [lo, hi] 裡的；超過五條就隔一條取；不到兩條就印最低與最高（區間很窄時一條都沒有，讀者讀不到價位）。"""
    ticks = [m * 10 ** e for e in range(math.floor(math.log10(lo)) - 1, math.ceil(math.log10(hi)) + 1)
             for m in (1, 2, 5) if lo <= m * 10 ** e <= hi]
    while len(ticks) > 5:
        ticks = ticks[::2]
    return ticks if len(ticks) >= 2 else sorted(set(fallback))


def price_log(closes: Sequence[tuple[object, float | None]], events: Sequence[tuple[object, str]], as_of: object, *,
              currency: str | None = None, label: str = "股價（對數刻度）", caption: str | None = None) -> str:
    """對數股價折線（同樣的高度＝同樣的倍數）。`closes`＝(日期, 收盤)；`as_of` 之後的收盤與事件一律不畫（畫到哪一天寫在圖上）。
    `events`＝(日期, 一句) 在線上標 1、2…，離得太近的往上疊、不疊字；圖下列一張同樣編號的清單：日期、那天的收盤（程式填，
    事件落在休市日就寫取哪一天的收盤）、那一句。2026-11-28 使用者讀 COHR：「走過的路那邊沒有數字，我不知道誰對誰」——
    原本那幾句接在圖說後面一長串、沒有價位，圈和事件對不起來。"""
    cutoff = _day(as_of)
    note = f"畫到 {cutoff.isoformat()}"
    points = sorted((_day(d), float(c)) for d, c in closes
                    if c is not None and float(c) > 0 and _day(d) <= cutoff)
    marks = sorted(((_day(d), str(text)) for d, text in events if _day(d) <= cutoff), key=lambda e: e[0])
    title = f"{label}（{currency}）" if currency else label
    if not points:
        return _empty(title, caption, note=note)
    first, last = points[0][0], points[-1][0]
    days = max((last - first).days, 1)
    lo, hi = min(c for _d, c in points), max(c for _d, c in points)
    log_lo, log_hi = math.log10(lo / 1.06), math.log10(hi * 1.06)
    plot_left, plot_right = _PRICE_LEFT, WIDTH - _PAD
    plot_top, plot_bottom = _PRICE_TOP, _PRICE_H - _PRICE_BOTTOM

    def x_of(day: date) -> float:
        return plot_left + (day - first).days / days * (plot_right - plot_left)

    def y_of(close: float) -> float:
        return plot_bottom - (math.log10(close) - log_lo) / ((log_hi - log_lo) or 1.0) * (plot_bottom - plot_top)

    def nearest(day: date) -> int:
        return min(range(len(points)), key=lambda i: (abs((points[i][0] - day).days), i))

    body = [_text([note], x=WIDTH - _PAD, y=14, size=_SMALL, anchor="end", cls="muted")]
    if currency:
        body.append(_text([f"單位：{currency}"], x=_PAD, y=14, size=_SMALL, anchor="start", cls="muted"))
    for tick in _log_ticks(lo / 1.06, hi * 1.06, (lo, hi)):
        y = y_of(tick)
        body.append(f'<line class="grid" x1="{_f(plot_left)}" y1="{_f(y)}" x2="{_f(plot_right)}" y2="{_f(y)}"></line>')
        body.append(_text([_short(tick)], x=plot_left - 4, y=y + 4, size=10, anchor="end", cls="muted"))
    step = max(1, math.ceil(len(points) / _MAX_POINTS))
    keep = {0, len(points) - 1} | set(range(0, len(points), step)) | {nearest(day) for day, _t in marks}
    line = " ".join(f"{_f(x_of(d))},{_f(y_of(c))}" for i, (d, c) in enumerate(points) if i in keep)
    body.append(f'<polyline class="series-1" stroke-width="2" points="{line}"></polyline>')
    body.append(_text([first.strftime("%Y-%m")], x=plot_left, y=_PRICE_H - 8, size=10, anchor="start", cls="muted"))
    body.append(_text([last.strftime("%Y-%m")], x=plot_right, y=_PRICE_H - 8, size=10, anchor="end", cls="muted"))
    placed: list[tuple[float, float]] = []
    items: list[str] = []
    unit = f" {currency}" if currency else ""

    def taken(x: float, y: float) -> bool:
        return any(abs(x - px) < _MARK_R * 2 + 2 and abs(y - py) < _MARK_R * 2 + 2 for px, py in placed)

    for n, (day, words) in enumerate(marks, 1):
        index = nearest(day)
        x, line_y = x_of(points[index][0]), y_of(points[index][1])
        y = line_y - _MARK_R - 4
        while taken(x, y):
            y -= _MARK_R * 2 + 2
        if y < _PRICE_TOP - _MARK_R - 4:        # 往上疊會壓到「畫到哪一天」那一行（2026-11-27 COHR）：改放線下、往下疊
            y = line_y + _MARK_R + 4
            while taken(x, y):
                y += _MARK_R * 2 + 2
        placed.append((x, y))
        body.append(f'<circle class="focus mark" cx="{_f(x)}" cy="{_f(y)}" r="{_MARK_R}"></circle>')
        body.append(_text([str(n)], x=x, y=y + 3.5, size=10))
        traded, close = points[index]
        when = day.isoformat() if traded == day else f"{day.isoformat()}（收盤取 {traded.isoformat()}）"
        items.append(f'<li><span class="n">{n}</span><span><span class="p">{when}　{_price(close)}{_esc(unit)}。</span>'
                     f"{_esc(words)}</span></li>")
    text = caption or f"{title}：同樣的高度代表同樣的倍數，{note}。"
    aria = f"{title}，{first.isoformat()} 到 {last.isoformat()}，{_num(points[0][1])} 到 {_num(points[-1][1])}；{note}"
    return _figure(_PRICE_H, aria, body, text, after=['<ol class="events">', *items, "</ol>"] if items else ())

# ---------------------------------------------------------------- 產品 × 誰在做

#: 每一格的記號（封閉字彙，也是圖例的順序）。沒填的格畫成「不知道」——不當「沒有」（缺席不壓成零）。
GRID_MARKS: tuple[str, ...] = ("量產", "少量", "開發中", "沒有", "不知道")
_GRID_TOP = 8
_GRID_HEAD = 36
_GRID_ROW = 34
_DOT_R = 6
_LINE_GAP = _FONT * 1.2


def _wrap12(text: str, width: float, max_lines: int = 2) -> list[str]:
    """12px（頁上 svg 的字級）放進 `width`：一行 → 兩行 → 截斷加「…」。不縮字——縮了瀏覽器也照 12px 畫。"""
    lines = [text] if text_width(text) <= width or max_lines < 2 or len(text) < 2 else _split2(text)
    out = []
    for line in lines:
        if text_width(line) > width:
            while line and text_width(line + "…") > width:
                line = line[:-1]
            line += "…"
        out.append(line)
    return out


_KEY_HEIGHT = 26


def _company_key(name: str, others: str, note: str) -> list[str]:
    """顏色只區分主角和其他項目。色票用方塊，與產品進度的圓點分開。"""
    x = _PAD
    parts: list[str] = []
    if text_width(name) + text_width(others) + text_width(note) + 64 > WIDTH - 2 * _PAD:
        name = "本篇公司"
    for cls, words in (("bar-alt", name), ("bar", others)):
        parts.append(f'<rect class="{cls}" x="{_f(x)}" y="7" width="11" height="11" rx="2"></rect>')
        parts.append(_text([words], x=x + 16, y=17, size=_FONT, anchor="start", bold=cls == "bar-alt"))
        x += text_width(words) + 32
    parts.append(_text([note], x=WIDTH - _PAD, y=17, size=_FONT, anchor="end", cls="muted"))
    return parts


def _grid_mark(mark: str, cx: float, cy: float, *, focus: bool) -> list[str]:
    """一格的記號：量產＝實心圓、少量＝左半實心、開發中＝虛線圈、沒有＝一槓、不知道＝問號（形狀不同，不只靠顏色）。"""
    fill = "bar-alt" if focus else "bar"
    ring = f'cx="{_f(cx)}" cy="{_f(cy)}" r="{_DOT_R}"'
    if mark == "量產":
        return [f'<circle class="{fill}" {ring}></circle>']
    if mark == "少量":
        half = f"M{_f(cx)},{_f(cy - _DOT_R)} A{_DOT_R},{_DOT_R} 0 0 0 {_f(cx)},{_f(cy + _DOT_R)} Z"
        return [f'<path class="{fill}" d="{half}"></path>', f'<circle class="line" {ring} stroke-width="1.5"></circle>']
    if mark == "開發中":
        return [f'<circle class="line" {ring} stroke-width="1.5" stroke-dasharray="2 2"></circle>']
    if mark == "沒有":
        return [f'<line class="muted" x1="{_f(cx - 5)}" y1="{_f(cy)}" x2="{_f(cx + 5)}" y2="{_f(cy)}" '
                'stroke-width="1.5"></line>']
    return [_text(["?"], x=cx, y=cy + 4, size=_FONT, cls="muted")]


def maker_grid(products: Sequence[str], makers: Sequence[str], cells: Mapping[tuple[str, str], str], *,
               focus: str | None = None, bet: str | Iterable[str] = (), label: str = "誰做哪一種",
               caption: str | None = None) -> str:
    """產品 × 誰在做。`products` 由上到下（押的那一種放第一列）、`makers` 由左到右（主角放第一欄）；
    `cells`＝{(產品, 廠商): 記號}，記號只收 `GRID_MARKS`，對不到列或欄的格子也不收（都丟 ValueError：拼錯不猜、不靜默丟）；
    沒填的格畫「?」。`focus`＝主角那一欄（整欄標色），`bet`＝押的那幾種產品（列名粗體）。圖下一排圖例。"""
    rows = [str(p).strip() for p in products if str(p).strip()]
    cols = [str(m).strip() for m in makers if str(m).strip()]
    if not rows or not cols:
        return _empty(label, caption)
    bad = sorted({str(v) for v in cells.values() if v not in GRID_MARKS})
    if bad:
        raise ValueError(f"maker_grid 的記號只收 {'／'.join(GRID_MARKS)}（收到 {'、'.join(bad)}）")
    stray = sorted(f"{p}×{m}" for p, m in cells if p not in rows or m not in cols)
    if stray:
        raise ValueError(f"maker_grid 的格子對不到列或欄：{'、'.join(stray)}")
    bets = {bet} if isinstance(bet, str) else {str(b) for b in bet}
    label_w = min(128.0, max(84.0, max(text_width(r) for r in rows) + 6))
    col_w = (WIDTH - 2 * _PAD - label_w) / len(cols)
    body = _company_key(focus, "其他廠商", "實心圓都表示量產") if focus in cols and len(cols) > 1 else []
    top = _GRID_TOP + (_KEY_HEIGHT if body else 0)
    head_bottom = top + _GRID_HEAD
    if focus in cols:
        left = _PAD + label_w + cols.index(focus) * col_w
        body.append(f'<rect class="focus" x="{_f(left + 2)}" y="{top}" width="{_f(col_w - 4)}" '
                    f'height="{_f(_GRID_HEAD + len(rows) * _GRID_ROW)}" rx="6"></rect>')
    for j, maker in enumerate(cols):
        lines = _wrap12(maker, col_w - 6)
        first = head_bottom - 9 - (_LINE_GAP if len(lines) == 2 else 0)
        body.append(_text(lines, x=_PAD + label_w + col_w * (j + 0.5), y=first, size=_FONT, bold=maker == focus))
    for i, product in enumerate(rows):
        top = head_bottom + i * _GRID_ROW
        cy = top + _GRID_ROW / 2
        body.append(f'<line class="grid" x1="{_PAD}" y1="{_f(top)}" x2="{WIDTH - _PAD}" y2="{_f(top)}"></line>')
        lines = _wrap12(product, label_w - 6)
        body.append(_text(lines, x=_PAD, y=cy + 4 - (_LINE_GAP / 2 if len(lines) == 2 else 0), size=_FONT,
                          anchor="start", bold=product in bets))
        for j, maker in enumerate(cols):
            body += _grid_mark(cells.get((product, maker), "不知道"), _PAD + label_w + col_w * (j + 0.5), cy,
                               focus=maker == focus)
    # 圖例：一排放不下就換到第二排
    y = head_bottom + len(rows) * _GRID_ROW + 22
    x = float(_PAD)
    for mark in GRID_MARKS:
        width = 2 * _DOT_R + 4 + text_width(mark)
        if x + width > WIDTH - _PAD:
            x, y = float(_PAD), y + 20
        body += _grid_mark(mark, x + _DOT_R, y - 4, focus=False)
        body.append(_text([mark], x=x + 2 * _DOT_R + 4, y=y, size=_FONT, anchor="start", cls="muted"))
        x += width + 12
    height = y + 10
    aria = f"{label}：" + "；".join(f"{p}——" + "、".join(f"{m}{cells.get((p, m), '不知道')}" for m in cols) for p in rows)
    text = caption or (f"{label}：列是產品、欄是廠商" + (f"；標色的那一欄是{focus}" if focus in cols else "")
                       + ("；粗體的是這一檔押的" if bets & set(rows) else "") + "。")
    return _figure(height, aria, body, text)

# ---------------------------------------------------------------- 供給的時間線

#: 一列的種類：`from`＝從那天起有（新產能、新廠開出；畫到右邊）；`until`＝撐到那天（缺口、報價；從左邊畫到那天）。
CLOCK_KINDS: tuple[str, ...] = ("from", "until")
_CLOCK_TOP = 22
_CLOCK_ROW = 38
_CLOCK_BAR = 10


def _clock_day(value: object, *, end: bool) -> date:
    """日期、或「YYYY-MM」（`end`＝那個月的最後一天）。"""
    if isinstance(value, date):
        return value
    text = str(value).strip()
    if re.fullmatch(r"\d{4}-\d{2}", text):
        year, month = int(text[:4]), int(text[5:7])
        if not end:
            return date(year, month, 1)
        return date(year + (month == 12), month % 12 + 1, 1) - timedelta(days=1)
    return date.fromisoformat(text[:10])


def _half_floor(day: date) -> date:
    return date(day.year, 1 if day.month <= 6 else 7, 1)


def _half_ceil(day: date) -> date:
    floor = _half_floor(day)
    if floor == day:
        return day
    return date(floor.year, 7, 1) if floor.month == 1 else date(floor.year + 1, 1, 1)


def supply_clock(rows: Sequence[tuple[str, str, object, object, str]], as_of: object, *,
                 focus: str | Iterable[str] = (), label: str = "誰的新量哪天到", caption: str | None = None,
                 focus_label: str = "本篇公司") -> str:
    """供給的時間線，一列一件事：`rows`＝(名字, 時間的寫法, 最早, 最晚, 種類)。日期可寫「YYYY-MM」；最早到最晚之間畫淺色
    （「2027 下半年」＝2027-07 到 2027-12：說了時間、還不確定落在哪一天），確定有的那一段畫深色。種類只收 `CLOCK_KINDS`
    （拼錯丟 ValueError）。`focus` 的那幾列（照名字）用主角色、名字粗體，`focus_label` 是圖例上的公司簡稱。
    `as_of` 在每一列畫一段「今天」的虛線。"""
    items = []
    for name, when, lo, hi, kind in rows:
        if kind not in CLOCK_KINDS:
            raise ValueError(f"supply_clock 的種類只收 {'／'.join(CLOCK_KINDS)}（收到 {kind!r}）")
        a, b = sorted((_clock_day(lo, end=False), _clock_day(hi, end=True)))
        items.append((str(name).strip(), str(when).strip(), a, b, kind))
    if not items:
        return _empty(label, caption)
    marked = {focus} if isinstance(focus, str) else {str(f) for f in focus}
    today = _day(as_of)
    start = _half_floor(min([today] + [a for _n, _w, a, _b, _k in items]))
    end = _half_ceil(max([today] + [b for _n, _w, _a, b, _k in items]) + timedelta(days=92))
    if (end - start).days < 540:
        end = _half_ceil(start + timedelta(days=540))
    x0, x1 = float(_PAD), float(WIDTH - _PAD)

    def x_of(day: date) -> float:
        return x0 + min(max((day - start).days, 0), (end - start).days) / (end - start).days * (x1 - x0)

    body: list[str] = []
    names = {item[0] for item in items}
    if names & marked and names - marked:
        other = "其他廠商" if all(row[4] == "from" for row in items) else "其他項目"
        body = _company_key(focus_label.strip() or "本篇公司", other, "長條表示時間")
    offset = _KEY_HEIGHT if body else 0
    axis_y = offset + _CLOCK_TOP + len(items) * _CLOCK_ROW + 2
    marks = [date(y, m, 1) for y in range(start.year, end.year + 1) for m in (1, 7) if start <= date(y, m, 1) <= end]
    for mark in marks:
        body.append(f'<line class="grid" x1="{_f(x_of(mark))}" y1="{offset + _CLOCK_TOP}" x2="{_f(x_of(mark))}" '
                    f'y2="{_f(axis_y)}"></line>')
    for i, (name, when, a, b, kind) in enumerate(items):
        top = offset + _CLOCK_TOP + i * _CLOCK_ROW
        mine = name in marked
        solid, light = ("bar-alt", "focus") if mine else ("bar", "tier")
        bar_y = top + 20
        words = f"{name}｜{when}" if when else name
        body.append(_text(_wrap12(words, x1 - x0, max_lines=1), x=x0, y=top + 14, size=_FONT, anchor="start", bold=mine))
        if kind == "from":
            segments = [(light, x_of(a), x_of(b)), (solid, x_of(b), x1 - 6)]
        else:
            segments = [(solid, x0, x_of(a)), (light, x_of(a), x_of(b))]
        for cls, left, right in segments:
            if right - left >= 0.5:
                body.append(f'<rect class="{cls}" x="{_f(left)}" y="{_f(bar_y)}" width="{_f(right - left)}" '
                            f'height="{_CLOCK_BAR}" rx="2"></rect>')
        if kind == "from":                                  # 一直有：右端一個箭頭
            mid = bar_y + _CLOCK_BAR / 2
            body.append(f'<polygon class="{solid}" points="{_f(x1 - 7)},{_f(bar_y - 3)} {_f(x1)},{_f(mid)} '
                        f'{_f(x1 - 7)},{_f(bar_y + _CLOCK_BAR + 3)}"></polygon>')
        tx = x_of(today)
        body.append(f'<line class="axis" x1="{_f(tx)}" y1="{_f(bar_y - 3)}" x2="{_f(tx)}" '
                    f'y2="{_f(bar_y + _CLOCK_BAR + 3)}" stroke-dasharray="2 2"></line>')
    tx = x_of(today)
    note_w = text_width("今天")
    body.append(_text(["今天"], x=min(max(tx, x0 + note_w / 2), x1 - note_w / 2), y=offset + 14, size=_FONT, cls="muted"))
    body.append(f'<line class="axis" x1="{_f(x0)}" y1="{_f(axis_y)}" x2="{_f(x1)}" y2="{_f(axis_y)}"></line>')
    for mark in marks:
        if mark.month == 1:
            words = str(mark.year)
            w = text_width(words)
            body.append(_text([words], x=min(max(x_of(mark), x0 + w / 2), x1 - w / 2), y=axis_y + 16, size=_FONT,
                              cls="muted"))
    height = axis_y + 24
    aria = f"{label}（今天 {today.isoformat()}）：" + "；".join(
        f"{name} {when or (a.isoformat() + ' 到 ' + b.isoformat())}" for name, when, a, b, _k in items)
    text = caption or f"{label}：深色是確定有的那一段，淺色是說了時間、還不確定落在哪一天；虛線是今天。"
    return _figure(height, aria, body, text)


__all__ = ["CLOCK_KINDS", "GRID_MARKS", "WIDTH", "ladder_map", "maker_grid", "price_log", "supply_clock", "text_width",
           "time_bars"]
