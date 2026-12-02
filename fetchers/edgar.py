"""
edgar.py — 依 ticker 從 SEC EDGAR 自動抓 10-K / 10-Q / 8-K。

輸出格式：
    library/raw/{doc_id}.txt       — 純文字（HTML strip 後）
    library/raw/{doc_id}.meta.json — doc metadata，接回 extract pipeline

EDGAR rate limit: < 10 req/s → 每個請求後 sleep 0.2s。
User-Agent header 必須帶聯絡信箱（讀 .env 的 EDGAR_CONTACT_EMAIL）。

用法:
    python fetchers/edgar.py --ticker SIVE --forms 10-K,10-Q --n 2
    python fetchers/edgar.py --ticker COHR --forms 10-K --n 1 --out library/raw
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

# Allow `python fetchers/edgar.py ...` (not just `-m fetchers.edgar`): put repo root
# on sys.path before the `from fetchers.utils import ...` below.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

try:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).resolve().parent.parent / ".env")
except ImportError:
    pass

try:
    import requests
except ImportError:
    print("需要 requests 套件: pip install requests", file=sys.stderr)
    sys.exit(1)

from fetchers.utils import html_to_text, make_doc_id, rate_sleep, write_raw

EDGAR_BASE = "https://data.sec.gov"
EDGAR_SEARCH = "https://efts.sec.gov/LATEST/search-index"
EDGAR_SUBMISSIONS = f"{EDGAR_BASE}/submissions"

# evidence_tier by form type
FORM_TIER: dict[str, int] = {
    "10-K": 1,
    "10-Q": 1,
    "8-K": 1,
    "S-1": 1,
    "20-F": 1,
    "DEF 14A": 2,
}



def _build_headers() -> dict[str, str]:
    email = os.environ.get("EDGAR_CONTACT_EMAIL", "researcher@example.com")
    return {
        "User-Agent": f"StockBotv2 research tool {email}",
        "Accept-Encoding": "gzip, deflate",
        "Host": "data.sec.gov",
    }


def _strip_html(html: str) -> str:
    """filing 主文件的 HTML → 純文字：走共用的 `fetchers.utils.html_to_text`（2026-10-08，Phase 7 failure log #5）。

    事發：原本這裡自己用 regex 把**每個**標籤換成空格、也不還原 entity——MRVL 10-Q 的「u nder the capacity reservation
    agreements」「$ 870.0 &#160;million」、CCXI S-4/A 的「full -scale」都是它造的；從 library/raw 複製的引文因此不是原文件
    的字（L6／L18），兩次都要回原始 HTML 重建。共用那一份早就做對了（行內相連、區塊換行、entity 還原），這裡只多傳表格
    儲存格的分隔（財務表一格一個數字）。
    """
    return html_to_text(html, cell_sep=" ").strip()


def ticker_cik_map() -> dict[str, str]:
    """SEC `company_tickers.json` 的整份 ticker（大寫）→ CIK（10 位補零）。抓不到就 raise——不回空表。

    ⚠ `get_cik` 原本每查一檔就重抓整份（約 1 MB）；批次回填（Phase 3 Step 3.2）一次要查幾十檔，所以抽成一份，
    `get_cik` 的第一段改呼叫它（權威來源與比對規則不變：大寫 ticker 逐字相等）。
    """
    rate_sleep()
    headers = _build_headers()
    headers["Host"] = "www.sec.gov"
    resp = requests.get("https://www.sec.gov/files/company_tickers.json", headers=headers, timeout=15)
    resp.raise_for_status()
    data = resp.json()
    out: dict[str, str] = {}
    for entry in data.values():
        symbol = str(entry.get("ticker", "")).upper()
        if symbol and symbol not in out:
            out[symbol] = str(entry["cik_str"]).zfill(10)
    return out


def get_cik(ticker: str) -> str | None:
    """ticker → CIK（10 位補零格式）。

    company_tickers.json 是 SEC 現行 ticker→CIK 唯一權威，優先查它；browse-edgar 的
    `CIK=<ticker>` 參數會做寬鬆公司搜尋，命中已下市公司的**歷史** ticker（例：CCXI 曾是
    ChemoCentryx 舊代號，2022 年被 Amgen 收購下市後 ticker 被 Churchill Capital Corp XI
    回收，但 browse-edgar 仍優先吐出舊 CIK），只在 company_tickers.json 找不到時才當備援。
    """
    try:
        cik = ticker_cik_map().get(ticker.upper())
        if cik:
            return cik
    except Exception as e:
        print(f"[edgar] company_tickers lookup failed for {ticker}: {e}", file=sys.stderr)

    # Fallback: browse-edgar 寬鬆搜尋（可能命中歷史 ticker，僅在權威來源找不到時使用）
    url = f"https://www.sec.gov/cgi-bin/browse-edgar?company=&CIK={ticker}&type=&dateb=&owner=include&count=1&search_text=&action=getcompany&output=atom"
    headers2 = _build_headers()
    headers2["Host"] = "www.sec.gov"
    rate_sleep()
    try:
        resp2 = requests.get(url, headers=headers2, timeout=15)
        resp2.raise_for_status()
        match = re.search(r"CIK=(\d+)", resp2.text)
        if match:
            print(f"[edgar] WARNING: {ticker} 只在 browse-edgar 寬鬆搜尋命中，未經 company_tickers.json 驗證，CIK 可能是歷史/已下市公司", file=sys.stderr)
            return match.group(1).zfill(10)
    except Exception as e:
        print(f"[edgar] browse-edgar fallback failed for {ticker}: {e}", file=sys.stderr)

    return None


def fetch_submissions(cik: str) -> dict:
    """`data.sec.gov/submissions/CIK##########.json` 一次（**一次請求**）。抓不到就 raise——呼叫端決定要不要吞。

    拆出來是為了讓同一次抓取同時供兩件事用（Phase 6 Step 6.6）：companyfacts 落後檢查要的「最新定期報告申報日」與
    稀釋燈要的「募資文件清單」——daily 的 EDGAR 步驟因此**不增加請求數**。
    """
    rate_sleep()
    resp = requests.get(f"{EDGAR_SUBMISSIONS}/CIK{cik}.json", headers=_build_headers(), timeout=15)
    resp.raise_for_status()
    return resp.json()


def recent_filings(data: dict, cik: str = "") -> list[dict]:
    """submissions JSON 的 `filings.recent` → 每份申報一個 dict（純函式；順序照 SEC 給的，新的在前）。

    ⚠ `recent` 只保證最近約一年或 1000 筆（申報多的大型股可能不到一年）——呼叫端要用 `filed` 的最小值當涵蓋起點，
    不得把「清單裡沒有」讀成「那段時間沒有申報」（INV-6）。`items` 是 8-K 的項目編號、逗號分隔（例 "1.01,3.02,9.01"）。
    """
    recent = data.get("filings", {}).get("recent", {})
    forms = recent.get("form", [])
    dates = recent.get("filingDate", [])
    accessions = recent.get("accessionNumber", [])
    primary_docs = recent.get("primaryDocument", [])
    items = recent.get("items", [])
    company_name = data.get("name", "")
    return [{
        "form_type": form,
        "filed_date": dates[i],
        "accession": accessions[i].replace("-", ""),
        "accession_dashed": accessions[i],
        "items": items[i] if i < len(items) else "",
        "primary_doc": primary_docs[i] if i < len(primary_docs) else "",
        "company_name": company_name,
        "cik": cik,
    } for i, form in enumerate(forms)]


def filings_from_submissions(data: dict, cik: str, form_types: list[str], n: int) -> list[dict]:
    """`recent_filings` 裡最近 n 份指定 form_type 的（純函式；與 `get_filings` 同一個篩法）。"""
    wanted = {f.upper() for f in form_types}
    return [f for f in recent_filings(data, cik) if f["form_type"].upper() in wanted][:n]


def get_filings(cik: str, form_types: list[str], n: int, *, raise_on_error: bool = False) -> list[dict]:
    """取最近 n 份指定 form_type 的 filing metadata（＝`fetch_submissions` 一次＋`filings_from_submissions`）。

    `raise_on_error=True`：抓不到就 raise，而不是回 `[]`——`[]` 同時代表「抓不到」與「沒有這種申報」，
    需要分辨兩者的呼叫端（companyfacts 落後檢查，2026-09-29 Phase 3 Step 3.2）要帶它。
    每筆多帶 `items`（8-K 項目）與 `accession_dashed`（Phase 6 Step 6.6）；既有的鍵不變。
    """
    try:
        data = fetch_submissions(cik)
    except Exception as e:
        if raise_on_error:
            raise
        print(f"[edgar] submissions fetch failed for CIK {cik}: {e}", file=sys.stderr)
        return []
    return filings_from_submissions(data, cik, form_types, n)


def fetch_filing_text(cik: str, accession: str, primary_doc: str) -> str | None:
    """下載 filing 主文件，strip HTML，回傳純文字。"""
    # Archives 路徑在 www.sec.gov，CIK 不補零：/Archives/edgar/data/{cik}/{accession}/
    cik_int = str(int(cik))
    base_url = f"https://www.sec.gov/Archives/edgar/data/{cik_int}/{accession}"
    if primary_doc:
        url = f"{base_url}/{primary_doc}"
    else:
        url = f"{base_url}/{accession}.txt"

    headers = _build_headers()
    headers["Host"] = "www.sec.gov"
    rate_sleep()
    try:
        resp = requests.get(url, headers=headers, timeout=30)
        resp.raise_for_status()
        content = resp.text
        if "<html" in content.lower() or "<HTML" in content:
            return _strip_html(content)
        return content.strip()
    except Exception as e:
        print(f"[edgar] fetch failed for {url}: {e}", file=sys.stderr)
        return None


#: Form 4 的 primary_doc 是 XSL 轉譯頁（…/<accession>/xslF345X06/edgar.xml）；原始 XML 在同一個 accession 底下、拿掉那一段。
_FORM4_XSL_SEGMENT = re.compile(r"/xslF345X\d+/")


def form4_raw_xml_url(url: str) -> str:
    return _FORM4_XSL_SEGMENT.sub("/", url, count=1)


def form4_transaction_codes(xml_text: str) -> list[str]:
    """Form 4 原始 XML 的 non-derivative 交易代碼（排序去重；P＝公開市場或私下買進、S＝賣出、A＝授予、M＝行使……）。
    衍生性那一表不算——選擇權行使、RSU 歸屬不是「花自己的錢在市場上買」。XML 壞了 raise ValueError。"""
    import xml.etree.ElementTree as ET

    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        raise ValueError(f"Form 4 XML 解析失敗：{exc}") from exc
    codes: set[str] = set()
    for txn in root.iter():
        if txn.tag.rsplit("}", 1)[-1] != "nonDerivativeTransaction":
            continue
        for node in txn.iter():
            if node.tag.rsplit("}", 1)[-1] == "transactionCode" and (node.text or "").strip():
                codes.add(node.text.strip().upper())
    return sorted(codes)


def fetch_form4_transaction_codes(url: str) -> list[str] | None:
    """抓 Form 4 原始 XML、回交易代碼（2026-11-03 盲點修法第 15 條後半）；抓不到或解析不了回 None——呼叫端照舊處理並計數（INV-3）。
    header 與限速同 `fetch_filing_text`（SEC 的公平存取規則；不另寫一套）。"""
    headers = _build_headers()
    headers["Host"] = "www.sec.gov"
    rate_sleep()
    try:
        resp = requests.get(form4_raw_xml_url(url), headers=headers, timeout=30)
        resp.raise_for_status()
        return form4_transaction_codes(resp.text)
    except Exception as e:  # noqa: BLE001 — 網路與解析都算讀不到
        print(f"[edgar] Form 4 交易代碼讀不到 {url}: {e}", file=sys.stderr)
        return None


def is_ownership_xsl_url(url: str) -> bool:
    """持股申報（Form 3／4／5）的 XSL 呈現頁網址（`…/<accession>/xslF345X06/…`）。"""
    from urllib.parse import urlsplit

    parts = urlsplit(str(url or ""))
    return parts.netloc == "www.sec.gov" and bool(_FORM4_XSL_SEGMENT.search(parts.path))


def form4_text(xml_text: str) -> str:
    """持股申報原始 XML → 分類器讀得懂的純文字（2026-11-11）。只照抄申報欄位、不加判讀：文件類型、發行人、申報人與身分、
    每筆交易與持有（證券、日期、代碼、取得／處分、股數、每股價、交易後持股、直接／間接）、註腳。XML 壞了 raise ValueError。

    事發：含 P 的 Form 4 留在 pending 是要交給分類層（11-03），但分類取文沒有它的取文方法——每一則都記 `no_fetcher`、
    落到互動 session（11-11 一批 28 則）。"""
    import xml.etree.ElementTree as ET

    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        raise ValueError(f"Form 4 XML 解析失敗：{exc}") from exc
    for node in root.iter():                                  # 去 namespace，下面一律用本地名
        node.tag = node.tag.rsplit("}", 1)[-1]

    def val(node, path: str) -> str:
        found = node.find(path)
        if found is None:
            return ""
        inner = found.find("value")
        return " ".join(str((inner if inner is not None else found).text or "").split())

    lines = [f"Form {val(root, 'documentType') or '?'}（內部人持股申報；SEC 原始 XML 照抄）",
             f"發行人：{val(root, 'issuer/issuerName')}（{val(root, 'issuer/issuerTradingSymbol')}）；申報期間 {val(root, 'periodOfReport')}"]
    for owner in root.findall("reportingOwner"):
        roles = []
        rel = owner.find("reportingOwnerRelationship")
        if rel is not None:
            for flag, label in (("isDirector", "董事"), ("isOfficer", "經理人"), ("isTenPercentOwner", "持股一成以上"),
                                ("isOther", "其他")):
                if val(rel, flag).lower() in ("1", "true"):
                    roles.append(label)
            if val(rel, "officerTitle"):
                roles.append(val(rel, "officerTitle"))
        lines.append(f"申報人：{val(owner, 'reportingOwnerId/rptOwnerName')}（{'、'.join(roles) or '身分沒寫'}）")
    for table, label in (("nonDerivativeTable", "非衍生性"), ("derivativeTable", "衍生性")):
        for row in root.findall(f"{table}/*"):
            after = val(row, "postTransactionAmounts/sharesOwnedFollowingTransaction")
            direct = val(row, "ownershipNature/directOrIndirectOwnership")
            if row.tag.endswith("Holding"):
                lines.append(f"- {label}持有｜{val(row, 'securityTitle')}｜持股 {after}｜{direct}")
                continue
            lines.append(f"- {label}交易｜{val(row, 'securityTitle')}｜{val(row, 'transactionDate')}｜"
                         f"代碼 {val(row, 'transactionCoding/transactionCode')}｜"
                         f"{val(row, 'transactionAmounts/transactionAcquiredDisposedCode')} "
                         f"{val(row, 'transactionAmounts/transactionShares')} 股｜"
                         f"每股 {val(row, 'transactionAmounts/transactionPricePerShare')}｜交易後持股 {after}｜{direct}")
    for note in root.findall("footnotes/footnote"):
        lines.append(f"註腳 {note.get('id', '')}：{' '.join(str(note.text or '').split())}")
    if val(root, "remarks"):
        lines.append(f"備註：{val(root, 'remarks')}")
    return "\n".join(lines)


def fetch_form4_text(url: str) -> str | None:
    """抓持股申報原始 XML、回 `form4_text`；抓不到或解析不了回 None（呼叫端記 `fetch_failed`，INV-3）。
    header 與限速同 `fetch_form4_transaction_codes`。"""
    headers = _build_headers()
    headers["Host"] = "www.sec.gov"
    rate_sleep()
    try:
        resp = requests.get(form4_raw_xml_url(url), headers=headers, timeout=30)
        resp.raise_for_status()
        return form4_text(resp.text)
    except Exception as e:  # noqa: BLE001 — 網路與解析都算讀不到
        print(f"[edgar] Form 4 原文讀不到 {url}: {e}", file=sys.stderr)
        return None


_INDEX_ROW = re.compile(r"<tr[^>]*>(.*?)</tr>", re.S | re.I)
_INDEX_CELL = re.compile(r"<td[^>]*>(.*?)</td>", re.S | re.I)
_INDEX_HREF = re.compile(r'href="(?:/ix\?doc=)?(/Archives/edgar/data/[^"]+)"', re.I)


def parse_filing_index(html: str) -> list[dict[str, str]]:
    """filing 索引頁（`<accession>-index.htm`）的文件表 → `[{document, type, description}]`。

    附件要看 **Type 欄**，不能看檔名：GFS 2026-10-14 6-K 的新聞稿附件叫 `gfpressreleasefinal.htm`，檔名裡沒有 99
    （failure log #105）。表頭列（`<th>`）、沒有連結的列（完整 submission 的空 Type）自然被略過。"""
    rows: list[dict[str, str]] = []
    for row in _INDEX_ROW.findall(html or ""):
        cells = _INDEX_CELL.findall(row)
        if len(cells) < 4:
            continue
        href = _INDEX_HREF.search(cells[2])
        if not href:
            continue
        clean = [html_to_text(c).replace("\xa0", " ").strip() for c in cells]
        rows.append({"document": href.group(1).rsplit("/", 1)[-1], "type": clean[3], "description": clean[1]})
    return rows


def fetch_filing_exhibits(cik: str, accession: str, *, type_prefix: str = "EX-99",
                          limit: int = 3) -> list[tuple[str, str, str]]:
    """Type 以 `type_prefix` 開頭的附件 → `[(type, document, 純文字)]`，照索引頁順序、最多 `limit` 份。

    6-K／8-K 的主文件常常只是封面，新聞稿與財報在附件 99.x（failure log #105：分類器只拿到封面就判 no_go）。
    索引頁抓不到 raise（呼叫端計「抓不到」，不得把只有封面的主文件當成全文）；個別附件抓不到就略過那一份。"""
    cik_int = str(int(cik))
    dashed = f"{accession[:10]}-{accession[10:12]}-{accession[12:]}"
    url = f"https://www.sec.gov/Archives/edgar/data/{cik_int}/{accession}/{dashed}-index.htm"
    headers = _build_headers()
    headers["Host"] = "www.sec.gov"
    rate_sleep()
    resp = requests.get(url, headers=headers, timeout=30)
    resp.raise_for_status()
    out: list[tuple[str, str, str]] = []
    for row in parse_filing_index(resp.text):
        if not row["type"].upper().startswith(type_prefix) or len(out) >= limit:
            continue
        text = fetch_filing_text(cik, accession, row["document"])
        if text and text.strip():
            out.append((row["type"], row["document"], text))
    return out


# 預設截斷：~50k chars ≈ ~12k tokens，10-K 全文常超過 300k chars
# extract.py 的 context window 大約 100k tokens，但整份 10-K 品質很差（法律條文噪音多）
# 建議只抓前 50k chars（Business + MD&A 段落），需要更多時手動 --max-chars
_DEFAULT_MAX_CHARS = 50_000


def fetch_ticker(
    ticker: str,
    form_types: list[str],
    n: int,
    out_dir: Path,
    max_chars: int = _DEFAULT_MAX_CHARS,
) -> list[dict]:
    """
    主入口：抓 ticker 的最近 n 份 filing，寫入 out_dir，回傳 meta 清單。

    max_chars: 每份文件的字符截斷上限（預設 50,000 ≈ 12k tokens）。
               10-K 全文通常 200k-400k chars，全部送給 extract.py 很貴且品質差。
               設 0 或負數 = 不截斷（危險：可能噴幾十萬 tokens）。
    """
    print(f"[edgar] looking up CIK for {ticker}...")
    cik = get_cik(ticker)
    if not cik:
        print(f"[edgar] ERROR: cannot find CIK for ticker '{ticker}'", file=sys.stderr)
        return []

    print(f"[edgar] CIK={cik}, fetching {n} filings of type {form_types}...")
    filings = get_filings(cik, form_types, n)
    if not filings:
        print(f"[edgar] no matching filings found for {ticker}", file=sys.stderr)
        return []

    results = []
    for f in filings:
        print(f"[edgar] downloading {f['form_type']} filed {f['filed_date']}...")
        text = fetch_filing_text(f["cik"], f["accession"], f["primary_doc"])
        if not text:
            print(f"[edgar] WARN: empty document, skipping", file=sys.stderr)
            continue

        original_len = len(text)
        if max_chars > 0 and original_len > max_chars:
            text = text[:max_chars]
            print(
                f"[edgar] ⚠ truncated {original_len:,} → {max_chars:,} chars "
                f"(~{max_chars//4:,} tokens). 若需完整文件加 --max-chars 0（不建議）",
                file=sys.stderr,
            )

        doc_id = make_doc_id(ticker, f["form_type"], f["filed_date"])
        prior_meta = out_dir / f"{doc_id}.meta.json"
        prior_acc = json.loads(prior_meta.read_text(encoding="utf-8")).get("accession") if prior_meta.exists() else None
        if prior_acc and prior_acc != f["accession"]:
            # 同一天同表單的另一份申報：doc_id 帶 accession 尾碼，不共用（2026-12-02：AXTI 8-K 0001437749-26-024882
            # 章程修正與 -024883 Lumentum 產能保留同日申報，共用 axti_8_k_20260729，圖上抽取指 24883、raw 卻是 24882）
            doc_id = f"{doc_id}_{f['accession'][-6:]}"
        meta = {
            "doc_id": doc_id,
            "source_type": "filing",
            "evidence_tier": FORM_TIER.get(f["form_type"].upper(), 2),
            "company": f["company_name"],
            "ticker": ticker.upper(),
            "form_type": f["form_type"],
            "filed_date": f["filed_date"],
            "cik": f["cik"],
            "accession": f["accession"],
            "truncated": original_len > max_chars > 0,
            "original_chars": original_len,
            "url": (
                f"https://www.sec.gov/Archives/edgar/data/"
                f"{int(f['cik'])}/{f['accession']}/{f['primary_doc']}"
            ),
        }
        existing = out_dir / f"{doc_id}.txt"
        if existing.exists() and existing.read_text(encoding="utf-8") != text:
            # 既有 raw 可能是已入圖引文的出處（provenance 以它的位元組比對）——不默默覆寫（2026-10-08，failure log #5：
            # 文字化規則改過，同一份 filing 重抓的文字會跟舊版不同）。要新版請 --out 到別的目錄再對照。
            print(f"[edgar] ⚠ {existing} 已存在且內容不同——保留既有版本（它可能是已入圖引文的出處）；"
                  "要新版文字請用 --out 寫到別的目錄", file=sys.stderr)
            results.append({**meta, "kept_existing_raw": True})
            continue
        txt_path, meta_path = write_raw(doc_id, text, meta, out_dir)
        print(f"[edgar] saved {txt_path.name} ({len(text):,} chars)")
        results.append(meta)

    return results


def main() -> int:
    ap = argparse.ArgumentParser(description="Fetch SEC EDGAR filings for a ticker")
    ap.add_argument("--ticker", required=True, help="股票代號，如 SIVE 或 COHR")
    ap.add_argument(
        "--forms", default="10-K,10-Q",
        help="逗號分隔的 form 類型，預設 10-K,10-Q"
    )
    ap.add_argument("--n", type=int, default=2, help="下載最近 N 份，預設 2")
    ap.add_argument(
        "--out", default="library/raw",
        help="輸出目錄，預設 library/raw"
    )
    ap.add_argument(
        "--max-chars", type=int, default=50_000,
        help="每份文件截斷上限（chars）。預設 50000 ≈ 12k tokens。0=不截斷（危險）",
    )
    args = ap.parse_args()

    form_types = [f.strip() for f in args.forms.split(",")]
    out_dir = Path(args.out)

    results = fetch_ticker(
        ticker=args.ticker,
        form_types=form_types,
        n=args.n,
        out_dir=out_dir,
        max_chars=args.max_chars,
    )

    if results:
        print(f"\n✓ 下載完成：{len(results)} 份文件")
        for m in results:
            print(f"  {m['doc_id']}  ({m['form_type']}, filed {m['filed_date']})")
        print(f"\n下一步（新公司 onboarding）:")
        print(f"  python extract.py --input library/raw/<doc_id>.txt \\")
        print(f"    --source-type filing --evidence-tier 1 \\")
        print(f"    --title '<描述>' --out extractions/<doc_id>.json")
        return 0
    else:
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
