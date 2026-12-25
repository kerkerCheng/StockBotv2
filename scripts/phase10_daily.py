"""手動重放已寄出的短版，不抓外部資料，不載入目前的候選狀態。"""
from __future__ import annotations

import argparse
from datetime import date
from html import escape
import json
from pathlib import Path
import re


def h(value):
    return escape(str(value))


def read(folder, kind, day):
    try:
        data = json.loads((folder / f"{kind}_{day}.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def page(title, kicker, note, body):
    css = """
    *{box-sizing:border-box}body{margin:0;background:#f5f6f3;color:#182f34;font:16px/1.7 system-ui,'Microsoft JhengHei',sans-serif;
    overflow-wrap:anywhere}main{width:min(1030px,93%);margin:26px auto 64px}
    header{background:#123d43;color:#fbfffa;border-radius:18px;padding:24px 30px;margin-bottom:18px}
    header small{color:#a6dfd1;letter-spacing:.09em}h1{font-size:clamp(23px,4vw,34px);line-height:1.3;margin:.35em 0}
    header p{margin:7px 0 0}h2{font-size:20px;margin:0 0 12px;color:#0b605c}strong{color:#105554}
    section{min-width:0;background:#fff;padding:21px 24px;border-radius:15px;margin-bottom:16px}
    .cols{display:grid;grid-template-columns:1.3fr 1fr;gap:16px;align-items:start}
    .cols>div{min-width:0}details{border-top:1px solid #dce5e0;padding:11px 0}
    summary{cursor:pointer}summary::marker{color:#147e76}a{color:#06675f;text-underline-offset:3px}
    small,.note{font-size:14px;color:#475f64}p{margin:6px 0 12px}pre{white-space:pre-wrap;overflow-wrap:anywhere;font:inherit;font-size:14px}
    .warn{background:#fff1df;color:#773708;padding:13px 18px;border-radius:10px;margin:12px 0}
    .label{color:#126560;font-weight:650;font-size:14px;display:block}
    nav{display:flex;flex-wrap:wrap;gap:10px 21px;margin:0 4px 16px;font-size:15px}
    @media(max-width:680px){.cols{display:block}section,header{padding:16px}main{margin-top:12px}}
    """
    return (f'<!doctype html><html lang="zh-Hant"><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            '<meta name="referrer" content="no-referrer">'
            '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'">'
            f'<title>{h(title)}</title><style>{css}</style><main><header><small>{h(kicker)}</small>'
            f'<h1>{h(title)}</h1><p>{h(note)}</p></header>{body}</main></html>')


def grouped_reviews(lines):
    """只有印出的事實逐字相同才合讀，兩邊原條件仍逐條可見。"""
    groups = {}
    for line in lines:
        if not line.startswith("**研究回看** "):
            continue
        who, _, tail = line.removeprefix("**研究回看** ").partition("｜")
        fact, sep, test = tail.partition("。對照原條件｜")
        groups.setdefault(fact if sep else line, []).append((who, test))
    return "".join(
        '<details><summary>' + h("、".join(w for w, _ in items)) + " · " + h(fact) + "</summary>"
        + "".join(f'<p>{h(who)} ｜ {h(test)}</p>' for who, test in items if test) + "</details>"
        for fact, items in groups.items()
    )


def source_html(batch):
    """僅使用已綁定短版的公開標題及連結。沒有封存時，保留原文而不反查磁碟現值。"""
    if "sources" not in batch:
        return '<p class="warn">沒有可核對的來源封存，僅列原短版，不補用其他批次。</p>'
    if not batch["sources"]:
        return '<p class="note">這批沒有可公開並對回原訊的標題與連結。</p>'
    return '<h3>同批來源</h3>' + "".join(
        f'<p><a href="{h(item["url"])}" rel="noreferrer">{h(item["title"])}</a>'
        f' · <small>{h(item["published"] or "原訊發布日未核")}</small></p>'
        for item in batch["sources"])


def research_html(batch):
    if batch.get("research_error"):
        return f'<p class="warn">{h(batch["research_error"])}</p>'
    if not batch.get("research"):
        return ""
    out = ['<section><h2>這輪查核改變了什麼</h2><p class="note">按問題核對影響與下一查。只在證據足夠時改判。'
           '原訊、追查原件與查核分開，補查舊件不算今天的新公告。</p>']
    for group in batch["research"]:
        if len(group) > 1:
            out.append("<h3>同一份申報，分題核對</h3>")
        for item in group:
            label = "補查" if item["supplement"] else "早期" if item["thin"] else "查核"
            where = "短版已列" if item["shown"] else "同批明細"
            links = "".join(f' · <a href="{h(url)}" rel="noreferrer">{title}</a>'
                            for url, title in {item["source"]: "原訊", item["link"]: "追查原件"}.items() if url)
            original = f'原件 {h(item["original"] or "日期未核")} · ' if item["link"] or item["original"] else ""
            note = f'{item["in_focus"]} · 見下方逐檔影響' if item.get("in_focus") else item["note"]
            out.append(f'<p><b>{label}</b> {h(note)}<br><small>{where} · '
                       f'原訊 {h(item["published"] or "發布日未核")} · {original}收件 {h(item["received"])} · '
                       f'查核 {h(item["checked"])}{links}</small></p>')
    return "".join(out) + "</section>"


def thin_html(batch):
    """只展開同一輪封存過的問題，不拿現在的資料補過去。"""
    if batch.get("error"):
        return f'<p class="warn">{h(batch["error"])}</p>'
    rows = batch.get("cards") or []
    if not rows:
        return ""
    parts = ['<section><h2>A 軌早期假設</h2><p>這裡追查有哪些供應商可能接到量。可開仍須另核起始門。</p>']
    for label, subset in (
        ("本期變化", [c for c in rows if c["kind"] == "early" and c["fresh"]]),
        ("追查中與等事件", [c for c in rows if c["kind"] == "early" and not c["fresh"]]),
        ("缺 X 回看 · 有 A 軌假設會標明", [c for c in rows if c["kind"] == "missing"]),
    ):
        if not subset:
            continue
        parts.append(f'<h3>{label}　{len(subset)}</h3>')
        for c in subset:
            parts.append(f'<details><summary>{h(c["name"])}　{h(c["status"])}'
                         f'<span class="label">{h(c["question"] if c["name"] != c["question"] else "")}</span></summary>')
            for k, title in (("change", "補回的證據"), ("checked", "主動追查"), ("confirm", "值得做深"),
                             ("disproof", "推翻假設"), ("context", "原研究與卡點"), ("conditions", "原敘事確認條件"),
                             ("next", "接著查" if c["kind"] == "early" else "起始門尚缺"),
                             ("date", c.get("date_label", "原等待日期"))):
                if c[k]:
                    if k == "change" and c["kind"] == "missing":
                        title = "原本缺什麼"
                    parts.append(f'<p><b>{h(title)}</b>　{h(c[k])}</p>')
                if k == "conditions" and (lines := c.get("original_disproof")):
                    if len(lines) == 1:
                        parts.append(f'<p><b>原敘事反證條件</b>　{h(lines[0])}</p>')
                    else:
                        parts.append(f'<details><summary>原敘事反證條件　{len(lines)} 條</summary><ol>')
                        parts.extend(f'<li>{h(line)}</li>' for line in lines)
                        parts.append('</ol></details>')
            for k, name in (("url", c["source"] or "原件"), ("evidence", "追查來源")):
                if c[k]:
                    parts.append(f'<a rel="noreferrer noopener" target="_blank" href="{h(c[k])}">{h(name)} ↗</a>　')
                elif k == "url" and c["source"]:
                    parts.append(h(c["source"]))
            parts.append("</details>")
    return "".join(parts) + "</section>"


def delivery(folder: Path, day: str):
    """固定對話以此核對寄出的批次。其他當日檔案只供同批對帳，不能用來補來源。"""
    from crons.early_cards import read as read_cards, sent_text
    send = read(folder, "brief_send", day)
    text = sent_text(folder, day, send)
    return text, read_cards(folder, day, text, send=send)


def reading(folder: Path, day: str):
    """固定對話的閱讀材料。只調整閱讀順序，不代替研究判讀或派題。"""
    text, batch = delivery(folder, day)
    packet = {"day": day, "brief": text}
    if "cards" not in batch:
        packet["error"] = batch.get("error") or "此批未附可核的薄卡，僅能對讀實寄短版。"
        return packet

    # 短版只舉前兩題。沿用組稿時的 fresh，不能從今天的等待、日期或曝光次數重算。
    updates, questions = [], []
    for card in batch["cards"]:
        if card["kind"] != "early" or not card["fresh"]:
            continue
        if not card["change"] and not card["checked"]:
            # 原件異動後只准看問題和期限，不能沿另一題補回舊答案。
            questions.append({k: card[k] for k in ("question", "status", "date_label", "date", "next")
                              if k in card})
            continue
        updates.append({k: v for k, v in card.items() if v and k not in ("owner", "subject", "kind", "fresh")})
    packet.update(early_updates=updates, questions_only=questions,
                  other_card_count=len(batch["cards"]) - len(updates) - len(questions))
    # 同一份申報的不同問題、限制及原來源要一起交給閱讀者。shown 不代表問題已答完。
    for key in ("research", "sources", "run_id", "research_error"):
        if key in batch:
            packet[key] = batch[key]
    if "research" not in batch and "research_error" not in batch:
        packet["research_error"] = "此批未附可核的查核明細，僅能用實寄版及同批已核的卡。"
    return packet


def render(folder: Path, day: str):
    text, batch = delivery(folder, day)
    lines = text.splitlines()
    head = lines[0].removeprefix("## ")
    marked = re.split(r"(?m)^### (?=[①②③④⑤])", text)
    ok = len(marked) == 6 and all(a.startswith(b) for a, b in zip(marked[1:], "①②③④⑤"))
    stop = next((s for s in lines if s.startswith("排程 drain")), "未辨識研究收尾，請查原短版")
    body = '<nav><a href="#market">市場</a><a href="#impact">影響與回看</a><a href="#ask">決定與健康</a><a href="#raw">完整原文</a></nav>'
    body += f'<div class="warn">{h(stop.replace("**", ""))}</div>'
    body += research_html(batch) + thin_html(batch)
    if ok:
        cards = f'<pre>{h(marked[1])}\n{h(marked[2])}</pre>' + source_html(batch)
    else:
        cards = '<p class="warn">市場與查核請見完整原文。</p>' + source_html(batch)
    focus = []
    for line in marked[0].splitlines():
        if line.startswith(("**研究回看**", "**追查紀錄**")):
            continue
        if line.startswith(("**", "核過無新增", "另 ")):
            label, _, detail = line[2:].partition("**") if line.startswith("**") else ("", "", line)
            focus.append(f'<p><span class="label">{h(label)}</span>{h(detail)}</p>')
    body += ('<div class="cols"><section id="market"><h2>市場發生什麼變化</h2>'
             '<p class="note">連結只取自寄出時留存的來源。原文中的推估與轉述仍待查核。</p>' + cards +
             '</section><section id="impact"><h2>影響與回看</h2>' + "".join(focus) +
             grouped_reviews(lines) + '</section></div><section id="ask"><h2>決定與健康</h2>')
    if ok:
        for group in (marked[5], marked[3], marked[4]):
            title, _, tail = group.partition("\n")
            body += f'<details{" open" if group == marked[5] else ""}><summary>{h(title)}</summary><pre>{h(tail.strip())}</pre></details>'
    else:
        body += '<p class="warn">未辨識五段，保留原文。</p>'
    body += f'</section><section id="raw"><details{"" if ok else " open"}><summary>完整原文與追查紀錄</summary><pre>{h(text)}</pre></details></section>'
    return page(head, f"STOCKBOT   /   {day}   /   實寄重放",
                "投遞收據已核對 · 僅供回看，未套用後來的研究或個人選擇", body)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("."))
    parser.add_argument("--date", required=True, type=date.fromisoformat)
    parser.add_argument("--reading", action="store_true", help="固定對話用的實寄版與同批更新，輸出 JSON")
    args = parser.parse_args()
    folder, day = args.root / "library/private/heartbeat", args.date.isoformat()
    if args.reading:
        print(json.dumps(reading(folder, day), ensure_ascii=False))
    else:
        print(render(folder, day))


if __name__ == "__main__":
    main()
