"""手動重放已寄出的短版，不抓外部資料，不載入目前的候選狀態。"""
from __future__ import annotations

import argparse
import hashlib
from datetime import date
from html import escape
import json
from pathlib import Path
import re
from urllib.parse import urlsplit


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


def source(lid, rows, urls):
    row = rows.get(lid)
    if not row:
        return f'<p class="warn">原始線索未對上 · {h(lid)}</p>'
    url = urls.get(lid)
    link = ""
    try:
        parts = urlsplit(url) if isinstance(url, str) else None
        if parts and parts.scheme == "https" and parts.hostname and not parts.username:
            link = f' · <a href="{h(url)}" rel="noreferrer">當日來源</a>'
    except ValueError:
        pass
    return (f'<p>{h(row.get("title") or "未提供標題")}{link}<br><small>'
            f'{h(row.get("source") or "當日雷達")} · {h(row.get("published_at") or "發布時間未明")}'
            f' · {h(lid)}</small></p>')


def digest_cards(folder, day, brief, run):
    data, batch, radar = [read(folder, key, day) for key in ("digest", "digest_batch", "radar")]
    rid = run.get("run_id")
    if (not rid or any(d.get("run_id") != rid for d in (data, batch))
            or run.get("date") != day or data.get("date") != day or batch.get("run_date") != day):
        return '<p class="warn">查不到同批摘要，請讀原短版。</p>'
    rows = {x["lead_id"]: x for req in batch["requests"] for kind in ("radar", "leads")
            for x in req.get(kind, []) if x.get("lead_id")}
    urls = {}
    if radar.get("run_id") == rid and radar.get("date") == day:
        urls = {x["lead_id"]: x.get("url") for x in radar.get("accepted", []) if x.get("lead_id")}
    cards, supplement = [], []
    for key in ("leads", "events"):
        for item in data.get(key, []):
            text = item["text"]
            ids = item["lead_ids"]
            refs = "".join(source(lid, rows, urls) for lid in ids)
            if not text or not ids or any(lid not in rows for lid in ids):
                cards.append('<p class="warn">一則摘要缺同批出處，請查原短版。</p>')
                continue
            dest = cards if text in brief else supplement
            dest.append(f'<details><summary>{h(text)}</summary>{refs}</details>')
    if supplement:
        cards.append('<h2>同批補讀</h2><p class="note">以下完整句未出現在實寄短版。相同事件可能印過片段。</p>')
        cards.extend(supplement)
    return "".join(cards) or '<p class="warn">沒有可核對的摘要，請查短版。</p>'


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
                             ("next", "接著查" if c["kind"] == "early" else "起始門尚缺"), ("date", "原等待回查")):
                if c[k]:
                    if k == "change" and c["kind"] == "missing":
                        title = "原本缺什麼"
                    parts.append(f'<p><b>{title}</b>　{h(c[k])}</p>')
            for k, name in (("url", c["source"] or "原件"), ("evidence", "追查來源")):
                if c[k]:
                    parts.append(f'<a rel="noreferrer noopener" target="_blank" href="{h(c[k])}">{h(name)} ↗</a>　')
                elif k == "url" and c["source"]:
                    parts.append(h(c["source"]))
            parts.append("</details>")
    return "".join(parts) + "</section>"


def render(folder: Path, day: str):
    text = (folder / f"brief_{day}.md").read_text(encoding="utf-8-sig")
    send = read(folder, "brief_send", day)
    receipt = send.get("receipt") or {}
    if (not text.strip() or send.get("date") != day or send.get("status") != "sent"
            or receipt.get("status") != "sent" or not receipt.get("total_parts")
            or receipt["total_parts"] != receipt.get("sent_parts")
            or hashlib.sha256(text.encode()).hexdigest() != receipt.get("brief_digest")):
        raise ValueError("短版與完整投遞收據未對上，拒絕標為實寄版")
    run = read(folder, "daily_run", day)
    lines = text.splitlines()
    head = lines[0].removeprefix("## ")
    marked = re.split(r"(?m)^### (?=[①②③④⑤])", text)
    ok = len(marked) == 6 and all(a.startswith(b) for a, b in zip(marked[1:], "①②③④⑤"))
    stop = next((s for s in lines if s.startswith("排程 drain")), "未辨識研究收尾，請查原短版")
    body = '<nav><a href="#market">市場</a><a href="#impact">影響與回看</a><a href="#ask">決定與健康</a><a href="#raw">完整原文</a></nav>'
    body += f'<div class="warn">{h(stop.replace("**", ""))}</div>'
    from crons.early_cards import read as read_cards
    body += thin_html(read_cards(folder, day, text, send=send))
    try:
        cards = digest_cards(folder, day, text, run)
    except (KeyError, TypeError, AttributeError, ValueError):
        cards = '<p class="warn">同批來源資料格式不完整，請讀原短版。</p>'
    focus = []
    for line in marked[0].splitlines():
        if line.startswith(("**研究回看**", "**追查紀錄**")):
            continue
        if line.startswith(("**", "核過無新增", "另 ")):
            label, _, detail = line[2:].partition("**") if line.startswith("**") else ("", "", line)
            focus.append(f'<p><span class="label">{h(label)}</span>{h(detail)}</p>')
    body += ('<div class="cols"><section id="market"><h2>市場發生什麼變化</h2>'
             '<p class="note">展開核對同批來源。原文中的推估與轉述仍待查核。</p>' + cards +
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
    args = parser.parse_args()
    print(render(args.root / "library/private/heartbeat", args.date.isoformat()))


if __name__ == "__main__":
    main()
