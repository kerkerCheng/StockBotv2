"""為同一份線索包建立唯讀搜尋用的段落。只處理呼叫端已選好的文字，不開檔、不判讀。"""
from __future__ import annotations

import re
from bisect import bisect_right
from collections.abc import Iterable, Iterator

# 只用來定位段落。每個字都留在索引，即使沒有命中任何方向。
_TOPICS = {
    "量": r"revenue|sales|shipments?|orders?|backlog|demand|營收|营收|收入|出貨|出货|需求|訂單|订单|年增|同比",
    "利": r"margin|pricing|price per|product mix|utili[sz]ation|fixed cost|毛利|組合|组合|稼動|稼动|利用率|單價|单价",
    "產": r"capacity|ramp|expan|equipment|construction|relocat|transfer|convert|repurpos|產能|产能|擴產|扩产|投產|投产|設備|设备|搬遷|搬迁",
    "約": r"prepay|deposit|advances?|contract|agreement|commitment|cancel|合約|合同|預付|预付|長約|长协|違約|违约",
    "變": r"qualif|alternative|substitut|replac|standard|merger|acqui[rs]|roadmap|transition|替代|轉換|转换|認證|认证|併購|收購|收购",
    "阻": r"lawsuit|litigat|infring|breach|judicial|landlord|lease expiry|delay|shortage|訴訟|诉讼|侵權|侵权|租約|延期|缺料",
}
_TOPICS = {k: re.compile(p, re.I) for k, p in _TOPICS.items()}

# 以原文詞組反查其他檔。稀有詞只做捷徑，常見詞和沒標籤的字仍可全文查。
_WORD = re.compile(r"[A-Za-z][A-Za-z0-9-]{2,}|[0-9]+[A-Za-z][A-Za-z0-9-]*|[\u3400-\u9fff]{4,}")
_STOP = frozenset("the and for from are was were our this that with have has had not its will which their these "
                  "may can all such any more than also been other year million billion quarter ended".split())
_LOCATOR = re.compile(r"(?<![A-Za-z0-9_.-])(?:SEARCH\.tsv|D[0-9]{3})\s*[:：]\s*\d+", re.I)


def index_citations(report: str) -> list[str]:
    """段落檔號與索引行號都不能替代原檔引文。"""
    return list(dict.fromkeys(_LOCATOR.findall(report)))


def _terms(text: str) -> Iterator[str]:
    prev = ""
    end = 0
    for m in _WORD.finditer(text):
        word = m[0]
        if not word.isascii():
            for i in range(len(word) - 3):
                yield word[i:i + 4]
            prev = ""
        elif word.lower() in _STOP:
            prev = ""
        else:
            if word.isupper() or any(c.isdigit() for c in word):
                yield word.lower()
            if prev and text[end:m.start()] == " ":
                yield prev + " " + word.lower()
            prev = word.lower()
        end = m.end()


def _passages(raw: str) -> Iterator[tuple[int, int, str]]:
    """相鄰短行合併，長行分段並重疊。行號永遠回指原文，包含空行的位移。"""
    words, offsets, numbers = [], [], []
    size = 0
    for n, line in enumerate(raw.splitlines(), 1):
        clean = " ".join(line.split())
        if clean:
            offsets.append(size)
            numbers.append(n)
            words.append(clean)
            size += len(clean) + 1
    text = " ".join(words)
    for start in range(0, len(text), 240):
        end = min(len(text), start + 360)
        yield (numbers[bisect_right(offsets, start) - 1],
               numbers[bisect_right(offsets, end - 1) - 1], text[start:end])
        if end == len(text):
            break


def search_rows(sources: Iterable[tuple[str, str, str | None]]) -> Iterator[str]:
    """輸入為清單順序的（顯示檔名、發布日、本文）。None 代表禁讀的行情。"""
    passages: list[tuple[int, int, int, str]] = []
    docs: dict[str, set[int]] = {}
    for num, (name, published, raw) in enumerate(sources, 1):
        yield f"檔 D{num:03} {published} {name}" + (" [行情禁讀]" if raw is None else "")
        if raw is None:
            continue
        for first, last, text in _passages(raw):
            passages.append((num, first, last, text))
            for key in _terms(text):
                hits = docs.setdefault(key, set())
                if len(hits) <= 6:
                    hits.add(num)
    shared = {k: v for k, v in docs.items() if 2 <= len(v) <= 6}
    for num, first, last, text in passages:
        tags = "".join(k for k, rx in _TOPICS.items() if rx.search(text)) or "-"
        # 每段提示兩個不同的跨檔去向。回搜原詞能讀到其餘所有出處。
        links: dict[tuple[int, ...], str] = {}
        for key in _terms(text):
            if key in shared:
                peers = tuple(sorted(shared[key] - {num}))
                if len(key) > len(links.get(peers, "")):
                    links[peers] = key
        jumps = [f"{key}→" + ",".join(f"D{i:03}" for i in peers)
                 for peers, key in sorted(links.items(), key=lambda p: (len(p[0]), -len(p[1]), p[0]))[:2]]
        suffix = f"\t回查 {len(jumps)}/{len(links)} " + " | ".join(jumps) if jumps else ""
        yield f"D{num:03}:{first}-{last}\t{tags}\t{text}{suffix}"
