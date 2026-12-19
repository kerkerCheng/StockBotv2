"""三條線做深卡的取數層（Phase 9B Step 9B.2）：兩道機械核對、append-only 帳本、寫入入口、給 9C 的 view、過期判定、CLI。

plan：`docs/plans/2026-12-07-001-feat-phase9b-three-lines-card-plan.md` Step 9B.2。
測試只用記憶體資料庫與 `tmp_path`（出處檔、帳本都在裡面），不讀寫任何真的私有帳本、不碰正式的 Engine C。
"""
from __future__ import annotations

import copy
import json
import sqlite3
from datetime import date, datetime, timezone
from types import SimpleNamespace

import pytest

from alpha import three_lines as core
from alpha.errors import ContractViolation
from alpha.providers import three_lines as provider
from identity.registry import ListedUnitRatio
from tests import fixtures_three_lines as fx

TODAY = date(2026, 12, 7)
NOW = datetime(2026, 12, 7, 3, 0, tzinfo=timezone.utc)
CONFIG = {"yardstick": {"low": 15, "high": 25}, "cross_check_tolerance": 0.10, "margin_history_min_years": 5,
          "stale_after_days": 14, "revenue_multiple_bounds": {"low": 0.1, "high": 20}}
WATCHES = {"watches": [{"watch_id": "w_fixture_rival", "status": "watching"}, {"watch_id": "w_fixture_own", "status": "watching"}]}
LEASES = 50e6
MILLION = 1_000_000


class FakeCompany(SimpleNamespace):
    def ordinary_per_listed_unit_on(self, day):
        """同 `identity.registry.CompanyIdentity`：`day` 那天生效的那一段；比第一段還早＝None。"""
        hit = None
        for entry in self.ordinary_per_listed_unit:
            if entry.effective_from is None or entry.effective_from <= day:
                hit = entry
        return hit


class FakeRegistry:
    """代號 →（company_id, 報價單位, 結算幣別[, 掛牌單位比率的各段]）。"""

    def __init__(self, companies: dict[str, tuple]):
        self._companies = companies

    def company_id_for_ticker(self, ticker: str) -> str | None:
        return self._companies[ticker][0] if ticker in self._companies else None

    def research_ticker(self, company_id: str) -> str | None:
        return next((ticker for ticker, row in self._companies.items() if row[0] == company_id and not ticker.islower()), None)

    def company(self, company_id: str):
        for cid, unit, currency, *ratios in self._companies.values():
            if cid == company_id:
                return FakeCompany(market_quote_unit=unit, market_currency=currency,
                                   ordinary_per_listed_unit=tuple(ratios[0]) if ratios else ())
        return None


def registry(**override) -> FakeRegistry:
    companies = {name: (f"co:{name.lower().replace('.', '_')}", "USD", "USD") for name in fx.case_names()}
    companies["case.a"] = companies["CASE.A"]  # 別名：解析得到公司，但不是名冊上的研究代號
    companies.update(override)
    return FakeRegistry(companies)


@pytest.fixture(autouse=True)
def _interactive_identity(monkeypatch):
    """測試不繼承跑測試的那個行程的寫入身分（排程研究自己跑測試時，這個變數是 scheduled_drain）。"""
    monkeypatch.delenv(provider.OWNER_ENV, raising=False)


@pytest.fixture()
def conn():
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    db.executescript("""
        CREATE TABLE financial_snapshots (ticker TEXT, snapshot_date TEXT, bar_date TEXT, price_kind TEXT, price REAL,
            shares_outstanding INTEGER, cash_and_equivalents REAL, total_debt REAL, lease_liabilities REAL,
            financial_currency TEXT);
        CREATE TABLE consensus_estimates (ticker TEXT, snapshot_date TEXT, metric TEXT, relative_label TEXT,
            fiscal_period_end TEXT, fiscal_label TEXT, estimate_avg REAL, analyst_count INTEGER, currency TEXT,
            source TEXT, fetched_at TEXT, estimate_low REAL, estimate_high REAL);
        CREATE TABLE fundamental_history (ticker TEXT, metric TEXT, period_start TEXT, period_end TEXT, filed TEXT,
            accession TEXT, form TEXT, value REAL, currency TEXT, unit_scale INTEGER, derived TEXT, tag TEXT, source TEXT,
            fetched_at TEXT);
    """)
    yield db
    db.close()


def values_of(spec: dict) -> dict[str, float | None]:
    return {entry["path"]: entry.get("value") for entry in core.spec_inputs(spec)}


def add_history(db, ticker: str, metric: str, period_end: str, value: float, *, currency: str = "USD", form: str = "10-Q",
                filed: str = "2026-11-05") -> None:
    db.execute("INSERT INTO fundamental_history VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
               (ticker, metric, None, period_end, filed, f"acc-{metric}-{period_end}-{filed}", form, value, currency, 1, None,
                "us-gaap:Tag", "sec.companyfacts", "2026-12-06T06:00:00"))


def seed(db, name: str = "CASE.A", *, price: float | None = None, cash: float | None = None, debt: float | None = None,
         shares: float | None = None, lease: float | None = LEASES, currency: str = "USD", snapshot: bool = True,
         history: bool = True) -> None:
    """Engine C 裡和這份假設檔對得上的一組列：快照（現金、總債含租賃、股數、現價）、同期現金、封面股數、明年共識。"""
    spec = fx.case_spec(name)
    known = values_of(spec)
    market = fx.case_market(name)
    cash = known["cash.unrestricted_cash"] if cash is None else cash
    borrowings = (known["cash.interest_bearing_debt"] or 0.0) if debt is None else debt
    shares = known["ownership.basic_shares"] if shares is None else shares
    if snapshot:
        db.execute("INSERT INTO financial_snapshots VALUES (?,?,?,?,?,?,?,?,?,?)",
                   (name, "2026-12-06", "2026-12-04", "close", market["price"]["value"] if price is None else price, shares, cash,
                    borrowings + (lease or 0.0), lease, currency))
    if history:
        add_history(db, name, "cash", fx.BS_END, cash, currency=currency)
        add_history(db, name, "shares_outstanding_cover", "2026-11-02", shares, currency="shares")
    for metric, obs in (("revenue", market["revenue_next"]), ("eps", market["eps_next"])):
        db.execute("INSERT INTO consensus_estimates VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                   (name, "2026-12-07", metric, "+1y", obs["fiscal_period_end"], obs["fiscal_label"], obs["value"],
                    obs["analyst_count"], "USD", f"yfinance.{metric}_estimate", "2026-12-07T06:00:00",
                    obs.get("estimate_low"), obs.get("estimate_high")))
    db.commit()


def check(spec, root, db, **kwargs) -> provider.SpecReport:
    kwargs.setdefault("registry", registry())
    kwargs.setdefault("watch_loader", lambda: WATCHES)
    kwargs.setdefault("config", CONFIG)
    kwargs.setdefault("today", TODAY)
    return provider.check_spec(spec, root=root, conn=db, **kwargs)


def add(spec, root, db, **kwargs) -> tuple[dict, provider.SpecReport]:
    kwargs.setdefault("registry", registry())
    kwargs.setdefault("watch_loader", lambda: WATCHES)
    kwargs.setdefault("config", CONFIG)
    kwargs.setdefault("now", NOW)
    kwargs.setdefault("path", root / "cards.jsonl")
    return provider.add_card(spec, root=root, conn=db, **kwargs)


def ready(tmp_path, db, name: str = "CASE.A", **seeding) -> dict:
    """出處檔寫好、Engine C 對得上的一份假設檔。"""
    spec = fx.case_spec(name)
    fx.write_docs(tmp_path, spec)
    seed(db, name, **seeding)
    return spec


def found(report: provider.SpecReport, code: str) -> list[str]:
    return [finding.message for finding in report.findings if finding.code == code]


def recon(report: provider.SpecReport) -> dict[str, dict]:
    return {row["item"]: row for row in report.reconciliation}


# ---------------------------------------------------------------------------
# check：乾淨的假設檔
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("name", fx.case_names())
def test_a_clean_spec_passes_both_checks_and_nothing_is_written(tmp_path, conn, name) -> None:
    spec = ready(tmp_path, conn, name)
    before, files = conn.total_changes, sorted(p.name for p in tmp_path.rglob("*") if p.is_file())
    report = check(spec, tmp_path, conn)
    assert report.findings == [], [finding.line() for finding in report.findings]
    assert report.quotes_checked == len(fx.sources(spec)) > 15
    assert {item: row["status"] for item, row in recon(report).items()} == {
        "cash": "matched", "customer_deposits": "scale_only", "debt": "matched", "shares": "matched"}
    assert list(recon(report)) == [item for item in provider.RECON_ITEMS if item in recon(report)]  # 照卡上的閱讀順序
    assert recon(report)["cash"]["best"]["same_period"] is True  # 有同期的財報數字就先比同期的
    # Engine C 沒有客戶預收款：金額沒得比，但它和對過帳的現金同一份出處檔、同一個倍率——倍率有旁證，不必印「沒核」
    assert recon(report)["customer_deposits"]["scale_evidence"] == "same_doc"
    assert {row["status"] for row in report.reconciliation} <= set(provider.RECON_STATUS)
    assert report.company_id == f"co:{name.lower().replace('.', '_')}" and report.unexplained == []
    assert json.loads(json.dumps(report.as_dict()))["errors"] == []
    assert conn.total_changes == before and sorted(p.name for p in tmp_path.rglob("*") if p.is_file()) == files


def test_check_never_reads_the_price(tmp_path, conn) -> None:
    """蒐證中可以跑 `check`：報告裡沒有現價、沒有市值、沒有三條線。空跑檢查：把快照的價格改成天價，報告一個字都不變。"""
    spec = ready(tmp_path, conn)
    first = check(spec, tmp_path, conn).as_dict()
    conn.execute("UPDATE financial_snapshots SET price = 987654.321")
    assert check(spec, tmp_path, conn).as_dict() == first
    text = json.dumps(first, ensure_ascii=False)
    assert "244.3" not in text and "987654" not in text and "price" not in text


# ---------------------------------------------------------------------------
# 第一道：引文逐字核對
# ---------------------------------------------------------------------------

def doc_of(spec: dict, path: str) -> str:
    node = spec
    for step in path.split("."):
        node = node[step]
    return node["source"]["doc"]


def test_quote_must_be_in_the_document_verbatim(tmp_path, conn) -> None:
    spec = ready(tmp_path, conn)
    spec["cash"]["customer_deposits"]["source"]["quote"] = "Customer deposits and contract liabilities were 333"
    report = check(spec, tmp_path, conn)
    assert len(found(report, "E-QUOTE")) == 1 and "cash.customer_deposits：引文不在" in found(report, "E-QUOTE")[0]
    with pytest.raises(ContractViolation, match="引文不在"):
        add(spec, tmp_path, conn)
    assert not (tmp_path / "cards.jsonl").exists()


def test_whitespace_and_width_differences_do_not_count(tmp_path, conn) -> None:
    """原文斷行、表格對齊的空白、全形字不算差異——比的是字，不是排版。"""
    spec = ready(tmp_path, conn)
    target = tmp_path / doc_of(spec, "cash.unrestricted_cash")
    text = target.read_text(encoding="utf-8")
    target.write_text(text.replace("Cash and cash equivalents 1,750", "Cash and cash\n    equivalents |   $   | １,７５０")
                      .replace("Customer deposits and contract liabilities 333", "Customer deposits\nand contract liabilities\t333"),
                      encoding="utf-8")
    spec["cash"]["unrestricted_cash"]["source"]["quote"] = "Cash and cash equivalents | $ | 1,750"
    assert check(spec, tmp_path, conn).findings == []


@pytest.mark.parametrize("text, quote, needle", [
    ("1,751", None, "沒有以完整的一個數出現在引文裡"),          # 數字和引文對不上
    ("750", None, "沒有以完整的一個數出現在引文裡"),            # 抄短（少了前面一截）
    ("1,750", "Cash and cash equivalents … 1,750", "同一段"),   # 列名和數字被刪節號隔開
    ("1,750", "equivalents 1,750", None),                       # 短引文但列名還在同一段：收
])
def test_number_must_be_whole_and_next_to_its_label(tmp_path, conn, text, quote, needle) -> None:
    spec = ready(tmp_path, conn)
    fact = spec["cash"]["unrestricted_cash"]
    fact["text"] = text
    if quote is not None:
        fact["source"]["quote"] = quote
    seed_cash = values_of(spec)["cash.unrestricted_cash"]
    conn.execute("UPDATE financial_snapshots SET cash_and_equivalents=?", (seed_cash,))
    conn.execute("UPDATE fundamental_history SET value=? WHERE metric='cash'", (seed_cash,))
    messages = found(check(spec, tmp_path, conn), "E-QUOTE")
    if needle is None:
        assert messages == []
    else:
        assert len(messages) == 1 and needle in messages[0] and "cash.unrestricted_cash" in messages[0]


def test_a_truncated_number_is_caught_even_though_the_text_contains_it(tmp_path, conn) -> None:
    """差一千倍的那種錯：原文是 1,750,000（千元），假設檔抄成 1,750 還配百萬——拿掉空白的全文「含有」這句引文，邊界比對才抓得到。"""
    spec = ready(tmp_path, conn)
    target = tmp_path / doc_of(spec, "cash.unrestricted_cash")
    target.write_text(target.read_text(encoding="utf-8").replace("Cash and cash equivalents 1,750",
                                                                  "Cash and cash equivalents 1,750,000"), encoding="utf-8")
    messages = found(check(spec, tmp_path, conn), "E-QUOTE")
    assert len(messages) == 1 and "不是以完整的一個數" in messages[0] and "不能抄短" in messages[0]
    fact = spec["cash"]["unrestricted_cash"]
    fact.update(text="1,750,000", scale=1e3)
    fact["source"]["quote"] = "Cash and cash equivalents 1,750,000"
    report = check(spec, tmp_path, conn)  # 照原文抄、倍率寫千：同一個數，引文與對帳都過
    assert report.errors == [] and found(report, "E-QUOTE") == [] and recon(report)["cash"]["status"] == "matched"
    # ……但同一份檔的其他金額寫的是百萬：倍率不一致要寫一句說明（這份夾具的表真的混了兩種單位）
    assert [finding.code for finding in report.warnings] == ["W-SCALE"]


NOT_FIRST_HAND = "不是 library/raw/ 的一手節錄"


@pytest.mark.parametrize("doc, needle", [
    ("docs/notes.md", NOT_FIRST_HAND),
    ("library/private/alpha/three_lines/handmade.md", NOT_FIRST_HAND),      # 手工卡、敘事：我們自己寫的
    ("library/private/story_pages/CASE.A/page.html", NOT_FIRST_HAND),       # 故事頁
    ("library/private/research_notes/case_a_pack.md", NOT_FIRST_HAND),      # 蒐證包、研究筆記
    ("library/private/broker_reports/2026-10-08_x/report.txt", NOT_FIRST_HAND),  # 券商報告只指路、不當證據（L8）
    ("library/private/case_a_10q_full.txt", NOT_FIRST_HAND),                # 私有區的全文：存成節錄再引用
    ("library/intake/case_a.md", NOT_FIRST_HAND),
    ("library/raw", NOT_FIRST_HAND),
    ("library/raw/../../docs/notes.md", "相對路徑"),
    ("/etc/passwd", "相對路徑"),
    ("library/raw/not_saved_yet.md", "找不到這個檔"),
    ("library/raw/scan.pdf", "不是文字節錄"),
])
def test_evidence_must_be_a_first_hand_excerpt_in_the_library(tmp_path, conn, doc, needle) -> None:
    """出處檔的分類和敘事逐句核對同一條（`classify_ref` 的 `raw`）：只有 `library/raw/` 的文字節錄算原文。"""
    spec = ready(tmp_path, conn)
    for extra in ("docs/notes.md", "library/private/alpha/three_lines/handmade.md", "library/private/story_pages/CASE.A/page.html",
                  "library/private/research_notes/case_a_pack.md", "library/private/broker_reports/2026-10-08_x/report.txt",
                  "library/private/case_a_10q_full.txt", "library/intake/case_a.md", "library/raw/scan.pdf"):
        (tmp_path / extra).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / extra).write_text("Cash and cash equivalents 1,750\n", encoding="utf-8")
    spec["cash"]["unrestricted_cash"]["source"]["doc"] = doc
    messages = found(check(spec, tmp_path, conn), "E-QUOTE")
    assert len(messages) == 1 and needle in messages[0], messages


def test_quote_must_come_from_the_original_lines_not_from_our_own_notes(tmp_path, conn) -> None:
    """節錄檔裡有我們自己寫的行（檔頭的標示行、NOTE 段、改寫）：引文只對原文——從自己的註記抄來的數，拿註記當原文就一定對得上。
    哪幾種行算我們的，判法和敘事逐句核對同一份（`alpha.providers.fact_checks.file_lines`）。"""
    spec = ready(tmp_path, conn)
    target = tmp_path / doc_of(spec, "cash.customer_deposits")
    clean, line = target.read_text(encoding="utf-8"), "Customer deposits and contract liabilities 333"
    assert clean.count(line) == 1
    for ours in (f"NOTE: {line}",                                # 標示行
                 f"NOTE: 我們的整理\n{line}",                     # NOTE 段的續行
                 f"Research excerpt (our summary):\n{line}"):     # 改寫段
        target.write_text(clean.replace(line, ours), encoding="utf-8")
        messages = found(check(spec, tmp_path, conn), "E-QUOTE")
        assert len(messages) == 1 and "cash.customer_deposits：引文只出現在" in messages[0] and "我們自己寫的行" in messages[0], ours
        with pytest.raises(ContractViolation, match="我們自己寫的行"):
            add(spec, tmp_path, conn)
    target.write_text("Excerpt: paraphrased, not verbatim\n\n" + clean, encoding="utf-8")  # 檔頭宣告整份是改寫
    messages = found(check(spec, tmp_path, conn), "E-QUOTE")
    assert messages and all("我們自己寫的行" in message for message in messages)
    # 沿用同一份判法的慣例：NOTE 段續行裡引號內的字是逐字原文（節錄檔常這樣引 8-K 的原句），照收
    target.write_text(clean.replace(line, f'NOTE: 我們的整理\n10-Q 的表寫 "{line}"'), encoding="utf-8")
    assert check(spec, tmp_path, conn).findings == []
    target.write_text(clean, encoding="utf-8")
    assert check(spec, tmp_path, conn).findings == []


def test_a_number_that_is_whole_only_in_our_own_note_is_caught(tmp_path, conn) -> None:
    """原文的表是千元（1,750,000），我們的 NOTE 整理成百萬（1,750）：照 NOTE 抄數、倍率配百萬，算出來剛好對——但那個數不是原文的。
    完整的數連同列名要在**原文**裡找得到，不是在整份檔裡。"""
    spec = ready(tmp_path, conn)
    target = tmp_path / doc_of(spec, "cash.unrestricted_cash")
    clean, line = target.read_text(encoding="utf-8"), "Cash and cash equivalents 1,750"
    assert clean.count(line) == 1
    target.write_text(clean.replace(line, f"{line},000\n\nNOTE: 我們的整理（百萬美元）\n{line}"), encoding="utf-8")
    messages = found(check(spec, tmp_path, conn), "E-QUOTE")
    assert len(messages) == 1 and "cash.unrestricted_cash" in messages[0] and "不是以完整的一個數" in messages[0]


def test_short_quotes_and_unquoted_dates_are_refused(tmp_path, conn) -> None:
    spec = ready(tmp_path, conn)
    spec["orders"]["top_customer_share"]["source"]["quote"] = "of 12"
    spec["supply_clock"]["rivals"][0]["as_written"] = "in the fourth quarter of 2027"
    spec["ownership"]["redemption_terms"] = {"summary": "子公司特別股 2029 年起可贖回",
                                             "source": {"doc": doc_of(spec, "orders.backlog"),
                                                        "quote": "holders may require the Company to redeem the preferred units"}}
    messages = found(check(spec, tmp_path, conn), "E-QUOTE")
    assert len(messages) == 3
    assert any("orders.top_customer_share：引文太短" in m for m in messages)
    assert any("supply_clock.rivals[0]：as_written" in m for m in messages)
    assert any("ownership.redemption_terms：引文不在" in m for m in messages)
    fx.write_docs(tmp_path, {"only": spec["ownership"]["redemption_terms"], "rest": fx.case_spec()})
    spec["orders"]["top_customer_share"]["source"]["quote"] = fx.case_spec()["orders"]["top_customer_share"]["source"]["quote"]
    spec["supply_clock"]["rivals"][0]["as_written"] = "by October 2027"
    assert check(spec, tmp_path, conn).findings == []


def test_a_none_claim_needs_its_searched_document_in_the_library(tmp_path, conn) -> None:
    """「查過、沒有」在算術上是 0（讓現金變多）：查的那份文件不在庫裡，這個 0 沒有人能複核——拒收。「查不到」只印警告。"""
    spec = ready(tmp_path, conn)
    spec["cash"]["restricted_cash"]["none"]["searched"] = [{"doc": "library/raw/never_saved.md", "where": "Note 2"}]
    spec["orders"]["top3_customer_share"]["absent"]["searched"] = [{"doc": "library/raw/also_missing.md", "where": "Note 15"}]
    report = check(spec, tmp_path, conn)
    assert len(found(report, "E-SEARCHED")) == 1 and "cash.restricted_cash" in found(report, "E-SEARCHED")[0]
    assert len(found(report, "W-SEARCHED")) == 1 and "orders.top3_customer_share" in found(report, "W-SEARCHED")[0]
    assert [finding.code for finding in report.errors] == ["E-SEARCHED"]


# ---------------------------------------------------------------------------
# 第二道：和 Engine C 對帳
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("path, item, scale", [
    ("cash.unrestricted_cash", "cash", 1e9), ("cash.unrestricted_cash", "cash", 1e3),
    ("cash.interest_bearing_debt", "debt", 1e9), ("cash.interest_bearing_debt", "debt", 1e3),
    ("ownership.basic_shares", "shares", 1e3),
])
def test_a_wrong_scale_is_caught_by_reconciliation(tmp_path, conn, path, item, scale) -> None:
    """`scale` 少寫或多寫三個 0：契約與引文核對都過（字是對的），算式照跑、結果差一千倍——第二道就是為它存在的。"""
    spec = ready(tmp_path, conn)
    block, name = path.split(".")
    spec[block][name]["scale"] = scale
    assert core.validate_spec(spec) == []
    report = check(spec, tmp_path, conn)
    # 金額另外還有一條不靠 Engine C 的檢查會響：同一份出處檔的倍率不一致（W-SCALE）。股數不是金額，只有對帳抓得到。
    assert report.errors == [] and [finding.code for finding in report.warnings] == (
        ["W-RECON"] if item == "shares" else ["W-RECON", "W-SCALE"])
    assert report.unexplained == report.warnings
    row = recon(report)[item]
    assert row["status"] == "mismatch" and row["best"]["rel_diff"] > 0.99 and row["explained"] is False
    assert all(other["status"] in ("matched", "scale_only") for key, other in recon(report).items() if key != item)
    assert "scale 填錯會差一千倍" in report.warnings[0].message and f'"recon:{item}"' in report.warnings[0].message
    with pytest.raises(ContractViolation, match="對帳對不上或倍率有疑問、又沒寫說明"):
        add(spec, tmp_path, conn)
    assert not (tmp_path / "cards.jsonl").exists()


@pytest.mark.parametrize("off, status", [(0.92, "matched"), (1.09, "matched"), (0.88, "mismatch"), (1.13, "mismatch")])
def test_tolerance_is_a_relative_gap_from_the_config(tmp_path, conn, off, status) -> None:
    spec = fx.case_spec()
    fx.write_docs(tmp_path, spec)
    cash = values_of(spec)["cash.unrestricted_cash"]
    seed(conn, cash=cash * off)
    assert recon(check(spec, tmp_path, conn))["cash"]["status"] == status
    loose = recon(check(spec, tmp_path, conn, config={**CONFIG, "cross_check_tolerance": 0.5}))["cash"]
    assert loose["status"] == "matched" and loose["tolerance"] == 0.5


def test_cash_is_compared_under_each_reasonable_definition(tmp_path, conn) -> None:
    """Engine C 的快照現金含短期投資：假設檔列出幾種加總互比，最接近的那一對對上就算——口徑不同不是錯。"""
    spec = fx.case_spec()
    spec["cash"]["short_term_investments"] = fx.fact("500", 1e6, label="Short-term investments", doc=doc_of(spec, "cash.unrestricted_cash"))
    fx.write_docs(tmp_path, spec)
    seed(conn, cash=2_250 * MILLION, history=False)  # 只有快照：1,750＋500
    row = recon(check(spec, tmp_path, conn))["cash"]
    assert row["status"] == "matched" and row["best"]["spec"] == "不受限現金＋短期投資" and row["best"]["same_period"] is False
    assert [variant["label"] for variant in row["spec"]] == ["不受限現金", "不受限現金＋短期投資"]
    add_history(conn, "CASE.A", "cash", fx.BS_END, 1_750 * MILLION)  # 同期的現金及約當現金：1,750
    row = recon(check(spec, tmp_path, conn))["cash"]
    assert row["status"] == "matched" and row["best"]["spec"] == "不受限現金" and row["best"]["same_period"] is True
    add_history(conn, "CASE.A", "cash", fx.BS_END, 9_999 * MILLION, currency="EUR", filed="2026-11-09")  # 別的幣別：不拿來比
    assert recon(check(spec, tmp_path, conn))["cash"]["best"]["engine_value"] == 1_750 * MILLION


def test_latest_filing_of_the_same_period_wins(tmp_path, conn) -> None:
    spec = fx.case_spec()
    fx.write_docs(tmp_path, spec)
    seed(conn, snapshot=False)
    add_history(conn, "CASE.A", "cash", fx.BS_END, 4_000 * MILLION, filed="2026-12-01", form="10-Q/A")  # 更正申報
    row = recon(check(spec, tmp_path, conn))["cash"]
    assert row["status"] == "mismatch" and row["best"]["engine_value"] == 4_000 * MILLION and "10-Q/A" in row["best"]["engine"]


def test_debt_reconciles_with_and_without_leases(tmp_path, conn) -> None:
    """Engine C 的總債含租賃負債：分得開就扣掉再比；分不開（快照沒有租賃那一格）就對不上——寫一句說明才收。"""
    spec = ready(tmp_path, conn, "CASE.B")  # 沒有借款（none）；快照總債＝租賃負債
    row = recon(check(spec, tmp_path, conn))["debt"]
    assert row["status"] == "matched" and row["best"]["engine_value"] == 0.0 and "扣租賃負債" in row["best"]["engine"]
    conn.execute("UPDATE financial_snapshots SET lease_liabilities = NULL")
    report = check(spec, tmp_path, conn)
    assert recon(report)["debt"]["status"] == "mismatch" and len(report.unexplained) == 1
    with pytest.raises(ContractViolation, match="有息負債對不上"):
        add(spec, tmp_path, conn)
    spec["explain"] = {"recon:debt": "ok"}
    report = check(spec, tmp_path, conn)
    assert len(report.unexplained) == 1 and "太短，不算" in report.unexplained[0].message  # 「ok」不算說明
    spec["explain"] = {"recon:debt": "Engine C 的總債是營業租賃負債（Note 9），公司沒有銀行借款與公司債"}
    report = check(spec, tmp_path, conn)
    assert report.errors == [] and report.unexplained == [] and [f.code for f in report.warnings] == ["W-RECON"]
    assert recon(report)["debt"]["explained"] is True and "已寫說明" in report.warnings[0].message
    record, _report = add(spec, tmp_path, conn)
    assert record["check_summary"]["explained"] == spec["explain"]
    kept = {row["item"]: row for row in record["check_summary"]["reconciliation"]}["debt"]
    assert kept["status"] == "mismatch" and kept["explain"] == spec["explain"]["recon:debt"]  # 帳上留著「當時差多少、為什麼收」


def test_explain_is_only_accepted_for_a_real_mismatch(tmp_path, conn) -> None:
    """對得上還寫 explain＝預先寫好的豁免：拒收。explain 不是萬用通行證。"""
    spec = ready(tmp_path, conn)
    spec["explain"] = {"recon:cash": "先寫起來放著，免得之後對不上被擋下來"}
    report = check(spec, tmp_path, conn)
    assert [finding.code for finding in report.errors] == ["E-EXPLAIN"] and "recon:cash" in report.errors[0].message
    spec["explain"] = {"recon:everything": "全部都確認過了沒有問題請放行"}
    assert [finding.code for finding in check(spec, tmp_path, conn).errors] == ["E-EXPLAIN"]


def test_no_second_source_is_reported_as_not_checked_never_as_passed(tmp_path, conn) -> None:
    """Engine C 沒有這一檔的數字：每一項都印「沒核」（INV-5：沒量到的不算過）；不擋寫入，但帳上記著沒核。
    連申報類別都判不出來，掛牌單位比率只能推定為 1、又沒有快照的股數可以佐證——也說出來（W-UNIT），三條線不照它算。"""
    spec = fx.case_spec()
    fx.write_docs(tmp_path, spec)
    report = check(spec, tmp_path, conn)
    assert report.errors == [] and [finding.code for finding in report.warnings] == ["W-NOCHECK"] * 4 + ["W-UNIT"]
    assert {row["status"] for row in report.reconciliation} == {"not_checked"} and report.unexplained == []
    assert [row["item"] for row in report.reconciliation] == ["cash", "customer_deposits", "debt", "shares"]
    assert "推定的 1、還沒有佐證" in found(report, "W-UNIT")[0]
    record, _report = add(spec, tmp_path, conn)
    assert [row["status"] for row in record["check_summary"]["reconciliation"]] == ["not_checked"] * 4
    assert len(record["check_summary"]["warnings"]) == 5


def test_declared_absence_on_the_spec_side_is_not_checked_either(tmp_path, conn) -> None:
    spec = ready(tmp_path, conn)
    spec["cash"]["interest_bearing_debt"] = fx.absent("provider_missing", "Note 8 Debt", "借款明細沒有揭露",
                                                      doc=doc_of(spec, "cash.unrestricted_cash"))
    report = check(spec, tmp_path, conn)
    assert recon(report)["debt"]["status"] == "not_checked" and "宣告缺席" in recon(report)["debt"]["reason"]
    assert [finding.code for finding in report.warnings] == ["W-NOCHECK"]
    # 缺席的那一格沒有數、也就沒有倍率可言：警告不說「scale 沒人把關」，卡頭「倍率只有引文一個依據」那一行也不列它
    assert report.warnings[0].message == "有息負債沒對帳：假設檔的有息負債宣告缺席"
    record, _report = add(spec, tmp_path, conn)
    assert core.check_notes(record["check_summary"]) == []
    assert "查不到，自有淨現金算不出來" in core.render_card(view_of("CASE.A", tmp_path, conn))  # 缺口寫在「這張卡的缺口」


NO_SECOND_SOURCE = "——這一項的 scale 沒有第二個來源把關（引文沒有自帶單位字，也沒有和對過帳的金額出自同一份出處檔、同一個倍率）"


def test_a_cell_with_a_number_is_never_silenced_by_its_absent_neighbour(tmp_path, conn) -> None:
    """R2：短期投資是連同現金一起比的。現金宣告缺席時它沒有可比的組合，但它自己有數、倍率照樣沒人把關——
    照樣印「沒核」、卡頭照樣列它；安靜的只有自己沒有數的那一格（現金）。"""
    spec = ready(tmp_path, conn)
    balance = doc_of(spec, "cash.interest_bearing_debt")
    spec = with_investments(spec, "500", 1e6, doc="library/raw/case_a_investments.md")
    spec["cash"]["unrestricted_cash"] = fx.absent("provider_missing", "Balance Sheets", "現金與約當現金沒有單獨列示", doc=balance)
    fx.write_docs(tmp_path, spec)
    report = check(spec, tmp_path, conn)
    assert report.errors == [] and found(report, "W-NOCHECK") == [
        "現金沒對帳：假設檔的不受限現金宣告缺席",
        "短期投資沒對帳：假設檔的不受限現金宣告缺席（短期投資是連同現金一起比的）" + NO_SECOND_SOURCE]
    rows = recon(report)
    assert (rows["cash"]["status"], rows["cash"]["has_number"]) == ("not_checked", False)
    assert (rows["short_term_investments"]["status"], rows["short_term_investments"]["has_number"]) == ("not_checked", True)
    assert rows["short_term_investments"]["spec"] == []  # 沒有可比的組合——所以不能拿「有沒有組合」當「有沒有數」
    record, _report = add(spec, tmp_path, conn)
    assert core.check_notes(record["check_summary"]) == [
        "寫卡時沒有第二個來源可核的項：短期投資——這幾格的倍率（scale）只有引文一個依據"]

    worded = copy.deepcopy(spec)  # 引文自帶單位字：倍率有旁證，就不是「沒核」
    worded["cash"]["short_term_investments"]["source"]["quote"] = "short-term investments of $500 million"
    fx.write_docs(tmp_path, worded)
    report = check(worded, tmp_path, conn)
    assert found(report, "W-NOCHECK") == ["現金沒對帳：假設檔的不受限現金宣告缺席"]
    assert (recon(report)["short_term_investments"]["status"], recon(report)["short_term_investments"]["scale_evidence"]) == (
        "scale_only", "unit_word")
    # 帳上的舊列沒有記「這一格有沒有數」：當它有數（寧可多印一行，不替它安靜）
    old = {"reconciliation": [{"item": "debt", "label": "有息負債", "status": "not_checked", "spec": []}]}
    assert core.check_notes(old) == ["寫卡時沒有第二個來源可核的項：有息負債——這幾格的倍率（scale）只有引文一個依據"]


@pytest.mark.parametrize("broken", [
    {"text": "about 4 billion", "scale": 1e6, "currency": "USD", "period_end": fx.BS_END,
     "source": {"doc": "library/raw/case_a_10q.md", "quote": "Total debt about 4 billion"}},
    {"sum": [fx.fact("4,350", 1e6, label="Total debt", doc="library/raw/case_a_10q.md")]},
])
def test_a_cell_that_failed_to_read_is_not_called_a_declared_absence(tmp_path, conn, broken) -> None:
    """沒讀成的那一格（原字不是數、sum 只有一格）自己已經報了 ERROR；對帳那一行說「沒有讀成」，不說成「宣告缺席」。"""
    spec = ready(tmp_path, conn)
    spec["cash"]["interest_bearing_debt"] = broken
    fx.write_docs(tmp_path, spec)
    report = check(spec, tmp_path, conn)
    assert "E-FACT" in [finding.code for finding in report.errors]
    assert found(report, "W-NOCHECK") == ["有息負債沒對帳：假設檔的有息負債沒有讀成（見這一格自己的 ERROR）"]
    assert recon(report)["debt"]["has_number"] is False


def test_currencies_are_compared_never_converted(tmp_path, conn) -> None:
    spec = fx.case_spec()
    fx.write_docs(tmp_path, spec)
    seed(conn, currency="EUR")  # Engine C 的財報幣別是歐元；假設檔寫美元
    report = check(spec, tmp_path, conn)
    assert any("財報幣別是 USD" in message and "EUR" in message for message in found(report, "W-CURRENCY"))
    rows = recon(report)
    assert rows["cash"]["status"] == "not_checked" and rows["debt"]["status"] == "not_checked"  # 不同幣別的數不拿來比
    assert rows["shares"]["status"] == "matched"                                                  # 股數沒有幣別
    report = check(spec, tmp_path, conn, registry=registry(**{"CASE.A": ("co:case_a", "CAD", "CAD")}))
    assert any("結算幣別是 CAD" in message and "算不出來" in message for message in found(report, "W-CURRENCY"))
    assert report.errors == []


# ---------------------------------------------------------------------------
# 第二道的洞（R2 F1）：Engine C 比不到的金額，倍率要有別的東西把關
# ---------------------------------------------------------------------------

def with_investments(spec: dict, text: str, scale: float, *, doc: str | None = None, quote: str | None = None) -> dict:
    """加一格短期投資（預設和現金同一份出處檔）。"""
    fact = fx.fact(text, scale, label="Short-term investments", doc=doc or doc_of(spec, "cash.unrestricted_cash"))
    if quote is not None:
        fact["source"]["quote"] = quote
    spec["cash"]["short_term_investments"] = fact
    return spec


def seed_cash_and_investments(db) -> None:
    """快照的現金含短期投資 2,250；同期的現金及約當現金 1,750（10-Q 申報人）。"""
    seed(db, cash=2_250 * MILLION, history=False)
    add_history(db, "CASE.A", "cash", fx.BS_END, 1_750 * MILLION)
    add_history(db, "CASE.A", "shares_outstanding_cover", "2026-11-02", fx.case_shares("CASE.A"), currency="shares")
    db.commit()


def test_short_term_investments_are_reconciled_on_their_own(tmp_path, conn) -> None:
    """現金那一項取「最接近的一對」：不受限現金自己對得上就過，短期投資的倍率錯一千倍它看不到——所以短期投資自己成一項。"""
    spec = with_investments(fx.case_spec(), "500", 1e6)
    fx.write_docs(tmp_path, spec)
    seed_cash_and_investments(conn)
    report = check(spec, tmp_path, conn)
    assert report.findings == [], [finding.line() for finding in report.findings]
    rows = recon(report)
    assert list(rows) == ["cash", "short_term_investments", "customer_deposits", "debt", "shares"]
    assert rows["cash"]["best"]["spec"] == "不受限現金" and rows["short_term_investments"]["status"] == "matched"
    assert rows["short_term_investments"]["best"]["spec"] == "不受限現金＋短期投資"
    assert [c["source"] for c in rows["short_term_investments"]["engine"]] == ["engine_c.financial_snapshots.cash_and_equivalents"]

    wrong = with_investments(fx.case_spec(), "500", 1e9, doc="library/raw/case_a_investments.md")  # 多寫三個 0（另一份出處檔）
    fx.write_docs(tmp_path, wrong)
    assert core.validate_spec(wrong) == []
    report = check(wrong, tmp_path, conn)
    assert report.errors == [] and [finding.code for finding in report.warnings] == ["W-RECON"]
    assert recon(report)["cash"]["status"] == "matched"  # 現金那一項照樣對得上——洞就在這裡
    row = recon(report)["short_term_investments"]
    assert row["status"] == "mismatch" and row["best"]["rel_diff"] > 0.99 and row["explained"] is False
    assert '"recon:short_term_investments"' in report.warnings[0].message and report.unexplained == report.warnings
    with pytest.raises(ContractViolation, match="短期投資對不上"):
        add(wrong, tmp_path, conn)
    assert not (tmp_path / "cards.jsonl").exists()


def test_investments_without_a_snapshot_fall_back_to_scale_evidence(tmp_path, conn) -> None:
    """短期投資能比的只有快照的「現金含短期投資」。沒有快照：金額沒核——倍率有旁證才不印「沒核」。"""
    seed_cash_and_investments(conn)
    conn.execute("DELETE FROM financial_snapshots")
    alone = with_investments(fx.case_spec(), "500", 1e9, doc="library/raw/case_a_investments.md")
    fx.write_docs(tmp_path, alone)
    report = check(alone, tmp_path, conn)
    row = recon(report)["short_term_investments"]
    assert row["status"] == "not_checked" and "沒有可用的快照" in row["reason"] and "scale_evidence" not in row
    assert any("短期投資沒對帳" in message and "引文沒有自帶單位字" in message for message in found(report, "W-NOCHECK"))
    beside_cash = with_investments(fx.case_spec(), "500", 1e6)  # 和對過帳的現金同一份檔、同一個倍率
    fx.write_docs(tmp_path, beside_cash)
    report = check(beside_cash, tmp_path, conn)
    row = recon(report)["short_term_investments"]
    assert (row["status"], row["scale_evidence"]) == ("scale_only", "same_doc")
    assert not any("短期投資" in message for message in found(report, "W-NOCHECK"))
    worded = with_investments(fx.case_spec(), "500", 1e6, doc="library/raw/case_a_investments.md",
                              quote="short-term investments of $500 million")
    fx.write_docs(tmp_path, worded)
    row = recon(check(worded, tmp_path, conn))["short_term_investments"]
    assert (row["status"], row["scale_evidence"]) == ("scale_only", "unit_word")
    assert set(provider.SCALE_EVIDENCE) == {"same_doc", "unit_word"}


def test_cash_reconciled_through_the_snapshot_already_covers_the_investments(tmp_path, conn) -> None:
    """沒有同期的財報數字時，現金那一項最接近的一對就是「現金＋短期投資 ↔ 快照」——那一列已經是短期投資的結果，不重複再比一次。"""
    spec = with_investments(fx.case_spec(), "500", 1e6)
    fx.write_docs(tmp_path, spec)
    seed(conn, cash=2_250 * MILLION, history=False)
    add_history(conn, "CASE.A", "shares_outstanding_cover", "2026-11-02", fx.case_shares("CASE.A"), currency="shares")
    report = check(spec, tmp_path, conn)
    assert report.findings == [] and "short_term_investments" not in recon(report)
    assert recon(report)["cash"]["best"]["spec"] == "不受限現金＋短期投資" and recon(report)["cash"]["best"]["with_investments"] is True
    spec["cash"]["short_term_investments"]["scale"] = 1e9  # 多寫三個 0：現金那一項自己就對不上（再加上同檔倍率不一致）
    report = check(spec, tmp_path, conn)
    assert {finding.code for finding in report.warnings} == {"W-RECON", "W-SCALE"} and len(report.unexplained) >= 2


def test_same_period_cash_is_never_paired_with_cash_plus_investments(tmp_path, conn) -> None:
    """同期的「現金及約當現金」不含短期投資。現金少寫三個 0、短期投資又剛好和真的現金差不多大時，「現金＋短期投資」會和它湊成一對——不配。"""
    spec = with_investments(fx.case_spec(), "1,700", 1e6)
    spec["cash"]["unrestricted_cash"]["scale"] = 1e3  # 1,750 百萬寫成 1,750 千
    fx.write_docs(tmp_path, spec)
    seed(conn, snapshot=False)  # 只有同期的現金 1,750 百萬
    row = recon(check(spec, tmp_path, conn))["cash"]
    assert [variant["label"] for variant in row["spec"]] == ["不受限現金", "不受限現金＋短期投資"]
    assert row["status"] == "mismatch" and row["best"]["spec"] == "不受限現金" and row["best"]["rel_diff"] > 0.99


def test_customer_deposits_have_no_second_source_so_their_scale_needs_evidence(tmp_path, conn) -> None:
    """客戶預收款是減項（少寫三個 0＝自有淨現金與安全墊偏高），Engine C 卻沒有這一項。
    同一份出處檔的金額倍率要一致——不一致要寫一句說明才收；這一條不靠 Engine C。"""
    spec = ready(tmp_path, conn)
    balance = doc_of(spec, "cash.unrestricted_cash")
    spec["cash"]["customer_deposits"]["scale"] = 1e3  # 333 百萬寫成 333 千：契約與引文核對都過
    assert core.validate_spec(spec) == []
    report = check(spec, tmp_path, conn)
    assert report.errors == [] and [finding.code for finding in report.warnings] == ["W-NOCHECK", "W-SCALE"]
    assert recon(report)["customer_deposits"]["status"] == "not_checked"  # 倍率和對過帳的現金不一樣：沒有旁證
    key, warning = f"scale:{balance}", report.warnings[1]
    assert report.unexplained == [warning] and warning.samples == (key,) and f'"{key}"' in warning.message
    assert "×1,000：cash.customer_deposits" in warning.message and "×1,000,000：cash.unrestricted_cash" in warning.message
    with pytest.raises(ContractViolation, match="倍率有疑問、又沒寫說明"):
        add(spec, tmp_path, conn)
    assert not (tmp_path / "cards.jsonl").exists()
    spec["explain"] = {key: "ok"}
    assert "太短，不算" in check(spec, tmp_path, conn).unexplained[0].message
    spec["explain"] = {key: "這一列抄自附註的表（千元），其餘是資產負債表（百萬元）"}
    report = check(spec, tmp_path, conn)
    assert report.errors == [] and report.unexplained == [] and "已寫說明" in report.warnings[1].message
    record, _report = add(spec, tmp_path, conn)
    assert record["check_summary"]["explained"] == spec["explain"]
    clean = fx.case_spec()
    clean["explain"] = {key: "先寫起來放著，免得之後倍率被擋下來"}
    report = check(clean, tmp_path, conn)
    assert [finding.code for finding in report.errors] == ["E-EXPLAIN"] and "沒有對應的差異" in report.errors[0].message


def test_deposits_cited_from_another_document_need_a_unit_word_or_stay_unchecked(tmp_path, conn) -> None:
    """另一份出處檔、表格裡的數（沒有單位字）：沒有任何東西能替它的倍率作保——印「沒核」（不擋寫入，帳上與卡頭都記著）。
    引文自帶單位字就有旁證；單位字和 scale 對不上則是契約直接拒收。"""
    seed(conn)
    spec = fx.case_spec()
    spec["cash"]["customer_deposits"] = fx.fact("333", 1e6, label="Customer deposits and contract liabilities",
                                                doc="library/raw/case_a_note7.md")
    fx.write_docs(tmp_path, spec)
    report = check(spec, tmp_path, conn)
    assert [finding.code for finding in report.findings] == ["W-NOCHECK"] and report.unexplained == []
    assert "客戶預收款沒對帳" in report.warnings[0].message and "引文沒有自帶單位字" in report.warnings[0].message
    assert recon(report)["customer_deposits"]["status"] == "not_checked"
    spec["cash"]["customer_deposits"]["source"]["quote"] = "customer deposits and contract liabilities of $333 million"
    fx.write_docs(tmp_path, spec)
    report = check(spec, tmp_path, conn)
    assert report.findings == [] and recon(report)["customer_deposits"]["scale_evidence"] == "unit_word"
    spec["cash"]["customer_deposits"]["scale"] = 1e3
    assert [finding.code for finding in check(spec, tmp_path, conn).errors] == ["E-SCALE"]


def test_amounts_with_their_own_unit_word_stand_apart_from_the_table(tmp_path, conn) -> None:
    """引文自帶單位字的金額各憑自己的引文：不拿去和同一份檔的表格數比倍率，也不能替表格裡的數作保（它的倍率不是從表頭來的）。"""
    seed(conn)
    spec = fx.case_spec()
    annual = doc_of(spec, "orders.backlog")
    spec["orders"]["backlog"] = fx.fact("2.7", 1e9, label="RPO", doc=annual, period_end="2026-06-30")
    spec["orders"]["backlog"]["source"]["quote"] = "remaining performance obligations of $2.7 billion"
    fx.write_docs(tmp_path, spec)
    assert check(spec, tmp_path, conn).findings == []  # 同一份檔的歷年營收是百萬（表格）；這一句是十億（內文）——不算不一致
    cash = spec["cash"]["unrestricted_cash"]
    cash["source"]["quote"] = "cash and cash equivalents of $1,750 million"
    fx.write_docs(tmp_path, spec)
    spec["cash"]["interest_bearing_debt"] = fx.none("Balance Sheets; Note 8 Debt", "夾具：這一段拿掉借款，只留現金可以作保",
                                                    doc=doc_of(spec, "cash.customer_deposits"))
    conn.execute("UPDATE financial_snapshots SET total_debt = lease_liabilities")
    report = check(spec, tmp_path, conn)
    assert recon(report)["cash"]["status"] == "matched" and recon(report)["customer_deposits"]["status"] == "not_checked"
    assert [finding.code for finding in report.findings] == ["W-NOCHECK"]


def test_only_a_reconciled_amount_can_vouch_for_its_neighbours(tmp_path, conn) -> None:
    """「同一份出處檔、同一個倍率」的旁證只有**對過帳的**金額給得起：現金自己對不上（就算寫了說明）的時候，它旁邊的客戶預收款沒有旁證。"""
    spec = fx.case_spec("CASE.B")  # 沒有借款：能作保的只有現金
    fx.write_docs(tmp_path, spec)
    seed(conn, "CASE.B", cash=5 * MILLION)  # Engine C 的現金差很多
    rows = recon(check(spec, tmp_path, conn))
    assert rows["cash"]["status"] == "mismatch" and rows["customer_deposits"]["status"] == "not_checked"
    spec["explain"] = {"recon:cash": "Engine C 這一期的現金是上一季的舊數，公司季後收到一筆大額預收款"}
    report = check(spec, tmp_path, conn)
    assert recon(report)["cash"]["explained"] is True and recon(report)["customer_deposits"]["status"] == "not_checked"
    assert report.unexplained == [] and [finding.code for finding in report.warnings] == ["W-RECON", "W-NOCHECK"]


# ---------------------------------------------------------------------------
# 幾格相加（sum）：兩道核對逐格做，合計只當一個數去對帳
# ---------------------------------------------------------------------------

def split_debt(spec: dict, *texts: str, scale: float = 1e6, docs: tuple[str, ...] = ()) -> dict:
    """把有息負債換成幾格相加（預設都抄自資產負債表那一份檔）。"""
    balance = doc_of(spec, "cash.unrestricted_cash")
    labels = ("Short-term borrowings", "Current portion of long-term debt", "Long-term debt")
    spec["cash"]["interest_bearing_debt"] = {"sum": [
        fx.fact(text, scale, label=labels[index], doc=docs[index] if docs else balance) for index, text in enumerate(texts)]}
    return spec


def test_a_summed_amount_reconciles_as_one_number_and_every_part_is_quoted(tmp_path, conn) -> None:
    seed(conn)  # Engine C 的總債照夾具原本那一個數（4,350 百萬）
    spec = split_debt(fx.case_spec(), "3,000", "350", "1,000")
    fx.write_docs(tmp_path, spec)
    report = check(spec, tmp_path, conn)
    assert report.findings == [] and report.quotes_checked == 21  # 19 格事實裡的 1 格換成 3 格，三格都核了引文
    debt = recon(report)["debt"]
    assert debt["status"] == "matched" and debt["best"]["spec_value"] == 4350 * MILLION and debt["best"]["rel_diff"] == 0
    assert recon(report)["customer_deposits"]["scale_evidence"] == "same_doc"
    record, _report = add(spec, tmp_path, conn)
    assert record["spec"]["cash"]["interest_bearing_debt"] == spec["cash"]["interest_bearing_debt"]  # 帳上存的是各格，不是合計
    assert "有息負債 43.50億 USD（3 格相加）" in core.render_card(view_of("CASE.A", tmp_path, conn))

    spec["cash"]["interest_bearing_debt"]["sum"][1]["source"]["quote"] = "Current portion of long-term debt 3,500"
    report = check(spec, tmp_path, conn)  # 第二格的引文不在出處檔裡
    assert [finding.code for finding in report.errors] == ["E-QUOTE"]
    assert "cash.interest_bearing_debt.sum[1]：引文不在" in report.errors[0].message
    with pytest.raises(ContractViolation, match="假設檔拒收"):
        add(spec, tmp_path, conn, reason="第二格的引文抄錯了，應該被擋下來")


def test_a_part_with_the_wrong_scale_shows_up_in_the_total_or_in_its_document(tmp_path, conn) -> None:
    """合計對 Engine C 抓大的錯；小的那一格倍率錯了、合計還在容忍內，就靠「同一份出處檔的倍率要一致」抓。"""
    seed(conn)
    spec = split_debt(fx.case_spec(), "3,000", "350", "1,000")
    fx.write_docs(tmp_path, spec)
    spec["cash"]["interest_bearing_debt"]["sum"][0]["scale"] = 1e9  # 最大的一格多三個 0：合計差很多
    report = check(spec, tmp_path, conn)
    assert recon(report)["debt"]["status"] == "mismatch" and sorted(f.code for f in report.unexplained) == ["W-RECON", "W-SCALE"]
    spec["cash"]["interest_bearing_debt"]["sum"][0]["scale"] = 1e6
    spec["cash"]["interest_bearing_debt"]["sum"][1]["scale"] = 1e3  # 350 百萬寫成 350 千：合計 4,000 對 4,350，差 8%，還在容忍內
    report = check(spec, tmp_path, conn)
    assert recon(report)["debt"]["status"] == "matched" and recon(report)["debt"]["best"]["rel_diff"] == pytest.approx(0.0804, abs=1e-3)
    assert [finding.code for finding in report.unexplained] == ["W-SCALE"]
    assert "×1,000：cash.interest_bearing_debt.sum[1]" in report.unexplained[0].message
    with pytest.raises(ContractViolation, match="倍率有疑問、又沒寫說明"):
        add(spec, tmp_path, conn)


def test_a_matched_sum_vouches_for_its_document_only_when_every_part_shares_it(tmp_path, conn) -> None:
    """對上的合計能不能替別的金額的倍率作保：各格同一份檔、同一個倍率才行。分散在幾份檔時，合計差在容忍內擋不住其中一小格
    倍率錯——所以誰也不保。"""
    seed(conn, "CASE.A")
    spec = fx.case_spec()
    note = "library/raw/case_a_note8.md"
    cash = spec["cash"]["unrestricted_cash"]  # 現金改成自帶單位字：能替客戶預收款作保的只剩有息負債
    cash["source"]["quote"] = "cash and cash equivalents of $1,750 million"
    spec["cash"]["customer_deposits"] = fx.fact("333", 1e6, label="Customer deposits and contract liabilities", doc=note)
    split_debt(spec, "3,000", "350", "1,000", docs=(note, note, note))
    fx.write_docs(tmp_path, spec)
    report = check(spec, tmp_path, conn)
    assert report.findings == [] and recon(report)["customer_deposits"]["scale_evidence"] == "same_doc"

    split_debt(spec, "3,000", "350", "1,000", docs=(note, "library/raw/case_a_note9.md", note))
    fx.write_docs(tmp_path, spec)
    report = check(spec, tmp_path, conn)
    assert recon(report)["debt"]["status"] == "matched" and recon(report)["customer_deposits"]["status"] == "not_checked"
    assert [finding.code for finding in report.findings] == ["W-NOCHECK"]

    split_debt(spec, "3,000", "350", "1,000", docs=(note, note, note))
    spec["cash"]["interest_bearing_debt"]["sum"][1]["source"]["quote"] = "Current portion of long-term debt of $350 million"
    fx.write_docs(tmp_path, spec)
    report = check(spec, tmp_path, conn)  # 有一格自帶單位字：它的倍率不是從表頭來的，這個合計也不替表格作保
    assert recon(report)["debt"]["status"] == "matched" and recon(report)["customer_deposits"]["status"] == "not_checked"


def test_summed_deposits_need_scale_evidence_for_every_part(tmp_path, conn) -> None:
    """客戶預收款（Engine C 沒有、金額沒得比）拆成兩列時，倍率的旁證逐格看：有一格沒有，合計就是「沒核」。"""
    spec = ready(tmp_path, conn)
    balance = doc_of(spec, "cash.unrestricted_cash")

    def deposits(second_doc: str, second_quote: str | None = None) -> provider.SpecReport:
        second = fx.fact("161", 1e6, label="Contract liabilities, non-current", doc=second_doc)
        if second_quote:
            second["source"]["quote"] = second_quote
        spec["cash"]["customer_deposits"] = {"sum": [fx.fact("172", 1e6, label="Contract liabilities, current", doc=balance), second]}
        fx.write_docs(tmp_path, spec)
        return check(spec, tmp_path, conn)

    report = deposits(balance)
    assert report.findings == [] and recon(report)["customer_deposits"]["scale_evidence"] == "same_doc"
    assert recon(report)["customer_deposits"]["spec"][0]["value"] == 333 * MILLION
    report = deposits("library/raw/case_a_note7.md")  # 第二格抄自另一份檔的表：沒有東西替它作保
    assert recon(report)["customer_deposits"]["status"] == "not_checked" and [f.code for f in report.findings] == ["W-NOCHECK"]
    report = deposits("library/raw/case_a_note7.md", "non-current contract liabilities of $161 million")
    assert report.findings == [] and recon(report)["customer_deposits"]["scale_evidence"] == "same_doc"  # 一格靠同檔、一格靠單位字
    spec["cash"]["customer_deposits"]["sum"][0]["source"]["quote"] = "current contract liabilities of $172 million"
    fx.write_docs(tmp_path, spec)
    assert recon(check(spec, tmp_path, conn))["customer_deposits"]["scale_evidence"] == "unit_word"  # 兩格都自帶單位字


def test_more_dilutive_shares_than_basic_shares_needs_a_sentence(tmp_path, conn) -> None:
    """稀釋股數沒有第二個來源；多寫三個 0 會讓市值大幾十倍、三條線全部縮水。比基本股數還多就要寫一句說明。"""
    spec = ready(tmp_path, conn)
    spec["ownership"]["dilutive_shares"] = fx.fact("5,813", 1e6, label="Dilutive effect of equity awards",
                                                   doc=doc_of(spec, "cash.unrestricted_cash"), currency=None, period_end=None)
    fx.write_docs(tmp_path, spec)
    report = check(spec, tmp_path, conn)
    assert report.errors == [] and [finding.code for finding in report.warnings] == ["W-SCALE"]
    assert report.warnings[0].samples == ("scale:ownership.dilutive_shares",) and report.unexplained == report.warnings
    assert "比基本股數" in report.warnings[0].message and "基本股數以外的增量" in report.warnings[0].message
    spec["ownership"]["dilutive_shares"]["scale"] = 1e3  # 表上的單位是千股
    assert check(spec, tmp_path, conn).findings == []


# ---------------------------------------------------------------------------
# 營收倍率把關（Phase 9C Step 9C.2；使用者 2026-12-09 第 5 題）：情境營收 ÷ 最新完整年度營收在 0.1–20 倍以外＝寫了說明才收
# ---------------------------------------------------------------------------

def test_scenario_revenue_inside_the_bounds_passes_silently(tmp_path, conn) -> None:
    """CASE.A（照 COHR 的手工卡編）：低谷 1.33–1.57 倍、做滿 2.81–3.09 倍——界內，不多印一個字。"""
    report = check(ready(tmp_path, conn), tmp_path, conn)
    assert not found(report, "W-REVMULT") and not found(report, "W-NOCHECK") and report.findings == []


@pytest.mark.parametrize("path, scale, side", [
    ("ceiling", 1e9, "28.1"),   # 9B 結案審查者的探針：做滿情境的 scale 1e8 → 1e9（營收大十倍）
    ("floor", 1e6, "0.0133"),   # 低谷情境少兩個 0
])
def test_scenario_revenue_off_by_a_scale_needs_a_sentence(tmp_path, conn, path, scale, side) -> None:
    spec = ready(tmp_path, conn)
    node = spec["ceiling"][0]["revenue"] if path == "ceiling" else spec["floor"]["revenue"]
    node["scale"] = scale
    key = "revenue_multiple:" + ("ceiling[0].revenue" if path == "ceiling" else "floor.revenue")
    report = check(spec, tmp_path, conn)
    assert report.errors == [] and [f.code for f in report.warnings] == ["W-REVMULT"]
    warning = report.warnings[0]
    assert warning.samples == (key,) and report.unexplained == [warning]
    assert side in warning.message and "0.1–20 倍以外" in warning.message and "2026-06-30" in warning.message
    with pytest.raises(ContractViolation, match="沒寫說明"):
        add(spec, tmp_path, conn)
    spec["explain"] = {key: "這一版真的照十倍產能寫的：新廠三座都蓋好時的營收"}
    explained = check(spec, tmp_path, conn)
    assert explained.unexplained == [] and "已寫說明" in explained.warnings[0].message
    record, _report = add(spec, tmp_path, conn)
    notes = core.check_notes(record["check_summary"])
    assert any(note.startswith("寫卡時營收假設對最新一年的倍數在界外") and "新廠三座" in note for note in notes)


@pytest.mark.parametrize("path", [
    "floor",     # 9C.2 R2 F1：低谷 scale 1e8 → 1e9——13.3–15.7 倍還在 0.1–20 的界內，倍率那條擋不到
    "ceiling",   # 做滿的數字少一位（scale 只收整級的倍率，1e7 不在裡面，所以錯在數字）——0.281–0.309 倍也還在界內
    "overlap",   # 只重疊一小段：低谷上緣比做滿下緣高 5%、低谷下緣仍在做滿上緣之下——比的是「低谷上緣 vs 做滿下緣」
])
def test_a_floor_above_a_ceiling_needs_a_sentence(tmp_path, conn, path) -> None:
    """低谷的營收上緣高過某個做滿情境的下緣＝寫了說明才收（W-REVORDER）；鍵是那個做滿情境。"""
    spec = ready(tmp_path, conn)
    if path == "floor":
        spec["floor"]["revenue"]["scale"] = 1e9
    elif path == "overlap":
        floor, ceiling = spec["floor"]["revenue"], spec["ceiling"][0]["revenue"]
        floor["high"] = ceiling["low"] * ceiling["scale"] * 1.05 / floor["scale"]
        assert floor["low"] * floor["scale"] < ceiling["high"] * ceiling["scale"]
    else:
        node = spec["ceiling"][0]["revenue"]
        node["low"], node["high"] = node["low"] / 10, node["high"] / 10
    report = check(spec, tmp_path, conn)
    assert not found(report, "W-REVMULT"), "這兩個形狀倍率那條擋不到——擋到的是低谷不比做滿多這一條"
    assert report.errors == [] and [f.code for f in report.warnings] == ["W-REVORDER"]
    warning = report.warnings[0]
    assert warning.samples == ("revenue_order:ceiling[0].revenue",) and report.unexplained == [warning]
    assert "低谷不該比做滿還多" in warning.message
    with pytest.raises(ContractViolation, match="沒寫說明"):
        add(spec, tmp_path, conn)
    spec["explain"] = {"revenue_order:ceiling[0].revenue": "這一版的做滿只算新廠、低谷算的是全公司，口徑不同"}
    assert check(spec, tmp_path, conn).unexplained == []
    record, _report = add(spec, tmp_path, conn)
    notes = core.check_notes(record["check_summary"])
    assert any(note.startswith("寫卡時低谷的營收比做滿（ceiling[0].revenue）還多") and "口徑不同" in note for note in notes)


def test_an_explain_for_a_floor_below_every_ceiling_is_refused(tmp_path, conn) -> None:
    spec = ready(tmp_path, conn)
    spec["explain"] = {"revenue_order:ceiling[0].revenue": "先寫好以防萬一"}
    report = check(spec, tmp_path, conn)
    assert [f.code for f in report.errors] == ["E-EXPLAIN"] and "revenue_order:ceiling[0].revenue" in report.errors[0].message


def test_an_explain_for_a_revenue_multiple_that_is_inside_the_bounds_is_refused(tmp_path, conn) -> None:
    """explain 只收真的在界外的那一格——預先寫好的豁免拒收（和對帳那幾條同一個規矩）。"""
    spec = ready(tmp_path, conn)
    spec["explain"] = {"revenue_multiple:ceiling[0].revenue": "先寫好以防萬一，之後改 scale 不必再補"}
    report = check(spec, tmp_path, conn)
    assert [f.code for f in report.errors] == ["E-EXPLAIN"] and "revenue_multiple:ceiling[0].revenue" in report.errors[0].message


def test_without_a_comparable_year_the_check_says_it_could_not_run(tmp_path, conn) -> None:
    """假設檔沒有一年附出處的營收（剛上市、宣告 absent）：印「這條核對做不了」——不當通過、也不擋（不進 unexplained）。"""
    spec = ready(tmp_path, conn)
    annual = doc_of(spec, "cash.unrestricted_cash")
    spec["margin_history"] = {"years": [], "short_reason": fx.absent("insufficient_evidence", "10-K Item 6",
                                                                     "剛上市，還沒有一個完整會計年度", doc=annual)}
    fx.write_docs(tmp_path, spec)
    report = check(spec, tmp_path, conn)
    assert [f.samples for f in report.warnings if f.code == "W-NOCHECK"] == [("revenue_multiple:base",)]
    assert "這條核對做不了" in found(report, "W-NOCHECK")[0] and report.unexplained == [] and not found(report, "W-REVMULT")


def test_without_bounds_in_the_config_the_check_says_so_and_the_real_config_must_have_them(tmp_path, conn) -> None:
    """傳進來的設定沒有界＝說做不了（不退回一個猜的預設）；正式設定檔缺界或界不成區間＝整個拒讀（fail closed）。"""
    spec = ready(tmp_path, conn)
    bare = {key: value for key, value in CONFIG.items() if key != "revenue_multiple_bounds"}
    report = check(spec, tmp_path, conn, config=bare)
    assert [f.samples for f in report.warnings] == [("revenue_multiple:config",)] and report.unexplained == []
    real = json.loads(provider.CONFIG_PATH.read_text(encoding="utf-8"))
    assert provider.revenue_bounds(real) == (0.1, 20.0)
    for broken in (None, {"low": 20, "high": 0.1}, {"low": 0, "high": 20}, {"low": "0.1", "high": 20}):
        target = tmp_path / "three_lines.json"
        body = {**real, "revenue_multiple_bounds": broken} if broken is not None else {
            key: value for key, value in real.items() if key != "revenue_multiple_bounds"}
        target.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
        with pytest.raises(provider.ThreeLinesSourceError, match="revenue_multiple_bounds"):
            provider.load_config(target)


# ---------------------------------------------------------------------------
# 掛牌單位比率推定為 1 的要有佐證（R2 F3）
# ---------------------------------------------------------------------------

def test_an_assumed_ratio_of_one_needs_the_share_counts_to_agree(tmp_path, conn) -> None:
    """申報類別判不出來、名冊也沒登記比率：「一個掛牌單位＝1 股普通股」只是推定。唯一的佐證是假設檔的基本股數對得上快照的掛牌單位數；
    對不上時分不出是股數錯還是比率不是 1——拒收，寫說明沒有用（以前一句 explain 就能照比率 1 算出差一倍的市值）。"""
    spec = fx.case_spec("CASE.B")
    fx.write_docs(tmp_path, spec)
    seed(conn, "CASE.B", history=False)  # 沒有任何申報紀錄：類別 unknown
    assert provider.listed_unit("CASE.B", "co:case_b", conn, registry(), TODAY) == {
        "value": 1.0, "basis": "assumed", "source": None, "filer_class": "unknown"}
    report = check(spec, tmp_path, conn)
    assert report.findings == [], [finding.line() for finding in report.findings]  # 股數對得上快照：推定站得住
    add(spec, tmp_path, conn)
    view = view_of("CASE.B", tmp_path, conn)
    assert view["lines"]["floor"].get("absence_kind") is None
    assert view["basis"]["listed_units"]["detail"] == {"ordinary_per_listed_unit": 1.0, "ratio_basis": "assumed"}

    # 掛的其實是存託憑證（1 ADS＝2 股）而名冊沒登記：快照的掛牌單位數只有一半、每單位的價格是兩倍
    conn.execute("UPDATE financial_snapshots SET shares_outstanding = shares_outstanding / 2, price = price * 2")
    report = check(spec, tmp_path, conn)
    assert [finding.code for finding in report.errors] == ["E-UNIT"] and found(report, "W-RECON") == []
    assert "推定的 1" in report.errors[0].message and "ordinary_per_listed_unit" in report.errors[0].message
    assert "差 50%" in report.errors[0].message and recon(report)["shares"]["status"] == "mismatch"
    explained = copy.deepcopy(spec)
    explained["explain"] = {"recon:shares": "快照的股數是 ADS 數，一個 ADS 代表兩股普通股"}
    report = check(explained, tmp_path, conn)
    assert [finding.code for finding in report.errors] == ["E-UNIT"] and recon(report)["shares"]["explained"] is False
    with pytest.raises(ContractViolation, match="E-UNIT"):
        add(explained, tmp_path, conn, reason="試著用一句說明帶過掛牌單位比率")
    # 已經在帳上的那一版（寫的時候站得住）：現在站不住了——三條線不照 1 算
    doubted = view_of("CASE.B", tmp_path, conn)
    assert doubted["status"] == "ok" and doubted["lines"]["floor"]["absence_kind"] == "inputs_incompatible"
    assert "推定的 1、站不住" in doubted["lines"]["floor"]["reason"] and "差 50%" in doubted["lines"]["floor"]["reason"]
    assert doubted["basis"]["diluted_market_cap"].get("value") is None
    # 名冊登記了比率：照比率算，和直接掛普通股的那張卡同一個市值
    registered = view_of("CASE.B", tmp_path, conn, registry=ads_registry())
    plain = core.compute_card(spec, fx.case_market("CASE.B"))
    assert registered["basis"]["diluted_market_cap"]["value"] == pytest.approx(plain["basis"]["diluted_market_cap"]["value"])
    assert check(spec, tmp_path, conn, registry=ads_registry()).findings == []

    conn.execute("UPDATE financial_snapshots SET shares_outstanding = NULL")  # 沒有東西可以佐證
    report = check(spec, tmp_path, conn)
    assert report.errors == [] and any("推定的 1、還沒有佐證" in message for message in found(report, "W-UNIT"))
    floor = view_of("CASE.B", tmp_path, conn)["lines"]["floor"]
    assert floor["absence_kind"] == "inputs_incompatible" and "可以佐證" in floor["reason"]


def test_a_recognised_quarterly_filer_is_a_direct_listing_and_keeps_the_explainable_path(tmp_path, conn) -> None:
    """認得出是 10-Q 申報人的不算推定：股數對不上走原來的路（寫一句說明才收），不是拒收。"""
    spec = ready(tmp_path, conn)  # 有 10-Q 的申報紀錄
    assert provider.listed_unit("CASE.A", "co:case_a", conn, registry(), TODAY)["basis"] == "direct_listing"
    conn.execute("UPDATE financial_snapshots SET shares_outstanding = shares_outstanding * 2")
    report = check(spec, tmp_path, conn)
    assert report.errors == [] and [finding.code for finding in report.warnings] == ["W-RECON"]
    view_spec = copy.deepcopy(spec)
    view_spec["explain"] = {"recon:shares": "封面日之後 1 拆 2，快照已經是分割後的股數"}
    add(view_spec, tmp_path, conn)
    assert view_of("CASE.A", tmp_path, conn)["lines"]["floor"].get("absence_kind") is None


# ---------------------------------------------------------------------------
# 自由欄位不得把價格帶進帳（R2 F2）；寫了說明才收的差異要在卡上看得到（R2 F4）
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("where", [(), ("cash", "unrestricted_cash")])
def test_a_note_cannot_carry_a_price_into_the_ledger(tmp_path, conn, where) -> None:
    spec = ready(tmp_path, conn)
    node = spec
    for step in where:
        node = node[step]
    node["note"] = {"target_price": 400, "market_cap": 9.9e10, "seen": 244.3}
    report = check(spec, tmp_path, conn)
    assert {finding.code for finding in report.errors} == {"E-PRICE", "E-SHAPE"} and len(found(report, "E-PRICE")) == 2
    with pytest.raises(ContractViolation, match="假設檔拒收"):
        add(spec, tmp_path, conn)
    assert not (tmp_path / "cards.jsonl").exists()
    node["note"] = "長期投資沒有計入自有淨現金——口徑只收短期投資"
    record, _report = add(spec, tmp_path, conn)
    assert record["spec"] == spec and "244.3" not in (tmp_path / "cards.jsonl").read_text(encoding="utf-8")


def test_gaps_accepted_with_a_sentence_and_unchecked_items_show_on_the_card(tmp_path, conn) -> None:
    """差異寫了說明就能進帳——所以卡上要看得到那句說明，不然「寫一句話就過」和「核過、對得上」在卡上長得一樣。"""
    spec = ready(tmp_path, conn, "CASE.B")
    add(spec, tmp_path, conn)
    assert "寫卡時" not in core.render_card(view_of("CASE.B", tmp_path, conn))  # 都對上的卡：不多印一行
    assert core.check_notes(view_of("CASE.B", tmp_path, conn)["check_summary"]) == []

    conn.execute("UPDATE financial_snapshots SET lease_liabilities = NULL")  # 快照分不出租賃：有息負債對不上
    balance = doc_of(spec, "cash.unrestricted_cash")
    revised = copy.deepcopy(spec)
    revised["cash"]["restricted_cash"] = fx.fact("200", 1e3, label="Restricted cash", doc=balance)  # 同檔不同倍率
    revised["cash"]["customer_deposits"] = fx.fact("10", 1e6, label="Customer deposits", doc="library/raw/case_b_note7.md")
    revised["explain"] = {"recon:debt": "Engine C 的總債是營業租賃負債（Note 9），公司沒有銀行借款與公司債",
                          f"scale:{balance}": "受限現金抄自附註的表（千元），其餘是資產負債表（百萬元）"}
    fx.write_docs(tmp_path, revised)
    _record, report = add(revised, tmp_path, conn, reason="補受限現金；客戶預收款改引附註；有息負債的差異寫說明")
    assert report.unexplained == [] and sorted(f.code for f in report.warnings) == ["W-NOCHECK", "W-RECON", "W-SCALE"]
    view = view_of("CASE.B", tmp_path, conn)
    text = core.render_card(view)
    assert "- ⚠ 寫卡時有息負債對不上 Engine C（差 100%）、寫了說明才收：Engine C 的總債是營業租賃負債（Note 9）" in text
    assert f"- ⚠ 寫卡時倍率有疑問（{balance}）、寫了說明才收：受限現金抄自附註的表（千元）" in text
    assert "- ⚠ 寫卡時沒有第二個來源可核的項：客戶預收款——這幾格的倍率（scale）只有引文一個依據" in text
    assert core.check_notes(view["check_summary"]) == [line[len("- ⚠ "):] for line in text.splitlines() if "寫卡時" in line]
    for junk in (None, [], "x", {"reconciliation": "x", "explained": 3}, {"reconciliation": [None, {"status": "mismatch"}]}):
        assert isinstance(core.check_notes(junk), list)  # 舊列或壞掉的摘要：不 crash


# ---------------------------------------------------------------------------
# 身分與等待
# ---------------------------------------------------------------------------

def test_identity_goes_through_the_registry(tmp_path, conn) -> None:
    spec = ready(tmp_path, conn)
    spec["ticker"] = "NOT.LISTED"
    report = check(spec, tmp_path, conn)
    assert len(found(report, "E-IDENTITY")) == 1 and "不在名冊" in found(report, "E-IDENTITY")[0]
    assert report.company_id is None and report.reconciliation == []
    spec["ticker"] = "case.a"
    report = check(spec, tmp_path, conn)
    assert len(found(report, "E-IDENTITY")) == 1 and "research_ticker 'CASE.A'" in found(report, "E-IDENTITY")[0]


def test_supply_clock_dates_must_be_registered_waits(tmp_path, conn) -> None:
    """日期寫下的那一刻就登記等待（AGENTS：等待不得消失）：registry 找不到＝拒收；registry 讀不到＝沒核（不是通過）。"""
    spec = ready(tmp_path, conn)
    report = check(spec, tmp_path, conn, watch_loader=lambda: {"watches": [{"watch_id": "w_fixture_own"}]})
    assert len(found(report, "E-WATCH")) == 1 and "w_fixture_rival" in found(report, "E-WATCH")[0]
    assert "w_fixture_own" not in found(report, "E-WATCH")[0]
    # 找得到不等於還在等（2026-12-10 SILEX.ST：喚醒敘事的日期 watch 被換版收掉，卡還指著它）
    for status in ("consumed", "expired"):
        report = check(spec, tmp_path, conn, watch_loader=lambda status=status: {"watches": [
            {"watch_id": "w_fixture_rival", "status": "active"}, {"watch_id": "w_fixture_own", "status": status}]})
        assert len(found(report, "E-WATCH")) == 1 and f"w_fixture_own（{status}）" in found(report, "E-WATCH")[0]
    report = check(spec, tmp_path, conn, watch_loader=lambda: {"watches": [
        {"watch_id": "w_fixture_rival", "status": "fired"}, {"watch_id": "w_fixture_own", "status": "active"}]})
    assert found(report, "E-WATCH") == []

    def broken():
        raise OSError("event_watches.json 被鎖住")

    report = check(spec, tmp_path, conn, watch_loader=broken)
    assert report.errors == [] and len(found(report, "W-WATCH")) == 1 and "沒核，不是通過" in found(report, "W-WATCH")[0]


def test_contract_errors_are_reported_together_with_quote_errors(tmp_path, conn) -> None:
    """一次報完：契約的錯與引文的錯同一輪列出來（不必改一個跑一次）。缺區塊時對帳不跑——模型不成形。"""
    spec = ready(tmp_path, conn)
    spec["floor"]["multiple"] = fx.assume(14, 16, "低谷倍數")
    spec["cash"]["customer_deposits"]["text"] = "334"
    report = check(spec, tmp_path, conn)
    assert {finding.code for finding in report.errors} == {"E-MULTIPLE", "E-QUOTE"}
    del spec["track"]
    report = check(spec, tmp_path, conn)
    assert "E-SHAPE" in {finding.code for finding in report.errors} and report.reconciliation == []


# ---------------------------------------------------------------------------
# 帳本與寫入
# ---------------------------------------------------------------------------

RECORD_KEYS = {"card_id", "company_id", "ticker", "brief_id", "created_at", "author", "writer_owner", "revision",
               "revision_reason", "supersedes_id", "spec", "check_summary"}


def test_add_appends_the_spec_and_the_check_summary_and_nothing_derived_from_price(tmp_path, conn) -> None:
    spec = ready(tmp_path, conn)
    before = copy.deepcopy(spec)
    record, report = add(spec, tmp_path, conn)
    ledger = tmp_path / "cards.jsonl"
    lines = ledger.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1 and json.loads(lines[0]) == record and spec == before
    assert set(record) == RECORD_KEYS and record["spec"] == spec
    assert record["revision"] == 1 and record["supersedes_id"] is None and record["revision_reason"] is None
    assert record["card_id"] == provider.card_id("co:case_a", 1, spec) and record["card_id"].startswith("tl_")
    assert record["created_at"] == "2026-12-07T03:00:00+00:00" and record["author"] == "session" and record["writer_owner"] is None
    assert record["brief_id"] == "ib_fixture" and record["ticker"] == "CASE.A" and record["company_id"] == "co:case_a"
    summary = record["check_summary"]
    assert summary["errors"] == 0 and summary["quotes_checked"] == report.quotes_checked and summary["tolerance"] == 0.10
    assert summary["checked_at"] == record["created_at"]
    assert [row["item"] for row in summary["reconciliation"]] == ["cash", "customer_deposits", "debt", "shares"]
    # 帳上沒有價格、沒有算好的三條線——那些每次看的時候現算
    text = lines[0]
    assert "244.3" not in text and '"lines"' not in text and '"price"' not in text and "diluted_market_cap" not in text
    records, errors = provider.read_cards(path=ledger)
    assert records == [record] and errors == []


def test_same_spec_is_refused_and_a_revision_needs_a_reason(tmp_path, conn) -> None:
    """append-only：改假設＝新的一版，舊的一列一個字都不動；改版必附一句理由。"""
    spec = ready(tmp_path, conn)
    first, _report = add(spec, tmp_path, conn)
    ledger = tmp_path / "cards.jsonl"
    original = ledger.read_bytes()
    with pytest.raises(ContractViolation, match="一樣——不必再寫"):
        add(copy.deepcopy(spec), tmp_path, conn, reason="重寫一次同樣的內容看看會怎樣")
    revised = copy.deepcopy(spec)
    revised["floor"]["revenue"] = fx.assume(90, 105, "FY2027 Q1 老本行營收再下修", scale=fx.YI)
    for reason in (None, "", "   ", "下修"):
        with pytest.raises(ContractViolation, match="改版要附一句理由"):
            add(revised, tmp_path, conn, reason=reason)
    assert ledger.read_bytes() == original
    second, _report = add(revised, tmp_path, conn, reason="低谷營收下修：FY2027 Q1 老本行年減 8%")
    assert ledger.read_bytes().startswith(original) and len(ledger.read_text(encoding="utf-8").splitlines()) == 2
    assert second["revision"] == 2 and second["supersedes_id"] == first["card_id"] and second["card_id"] != first["card_id"]
    assert second["revision_reason"] == "低谷營收下修：FY2027 Q1 老本行年減 8%"
    current, errors = provider.current_cards(path=ledger)
    assert current == {"co:case_a": second} and errors == []
    assert provider.card_history("co:case_a", path=ledger) == [first, second]
    back, _report = add(copy.deepcopy(spec), tmp_path, conn, reason="改回第一版的低谷營收：下修的依據被更正")
    assert back["revision"] == 3 and back["spec"] == first["spec"] and back["card_id"] != first["card_id"]


def test_scheduled_card_requires_the_assigned_ticker(tmp_path, conn, monkeypatch):
    from types import SimpleNamespace
    from identity import registry as identity
    from alpha.providers import story_pages
    from engine_b import auto_deep as auto, leads, writer_lock as lock

    spec = ready(tmp_path, conn)
    store = leads.empty_store()
    when = NOW.astimezone(auto.TPE)
    monkeypatch.setenv(lock.OWNER_ENV, lock.DRAIN_OWNER)
    monkeypatch.setattr(identity, "get_registry", registry)
    monkeypatch.setattr(lock, "require_writer", lambda: {"lease_id": "lease"})
    monkeypatch.setattr(auto, "_session", lambda: (when, {}, "lease"))
    monkeypatch.setattr(story_pages, "current_brief", lambda t: SimpleNamespace(brief_id="ib_fixture"))
    monkeypatch.setattr(story_pages, "current_pages", lambda: ({}, []))
    monkeypatch.setattr(leads, "load", lambda: store)
    with pytest.raises(ContractViolation, match="排程寫卡拒收"):
        add(spec, tmp_path, conn)
    assert not (tmp_path / "cards.jsonl").exists()
    auto._register(store, "CASE.A", "查買方季報是否揭露供應合約", when, "lease")
    record, _ = add(spec, tmp_path, conn)
    assert record["writer_owner"] == lock.DRAIN_OWNER


def test_unattended_identities_cannot_write_cards(tmp_path, conn, monkeypatch) -> None:
    """沒有合法持鎖及本輪登記的排程不得寫卡。

    白名單、不是黑名單：認不得的身分也不收。排程研究以 auto 權限跑、拿得到 shell，所以這道擋在寫入路徑上，不靠權限清單。"""
    from engine_b.writer_lock import DRAIN_OWNER, INTERACTIVE_OWNER, SCHEDULED_OWNER

    spec = ready(tmp_path, conn)
    for owner in (DRAIN_OWNER, SCHEDULED_OWNER, "someone_new"):
        monkeypatch.setenv(provider.OWNER_ENV, owner)
        with pytest.raises(ContractViolation, match="無人值守的排程（daily、排程研究）不得寫三條線卡"):
            add(spec, tmp_path, conn)
        assert not (tmp_path / "cards.jsonl").exists()
        assert check(spec, tmp_path, conn).findings == []  # 唯讀的檢查不擋
    monkeypatch.setenv(provider.OWNER_ENV, INTERACTIVE_OWNER)
    record, _report = add(spec, tmp_path, conn)
    assert record["writer_owner"] == INTERACTIVE_OWNER


def test_entry_is_in_no_unattended_allowlist() -> None:
    """sandbox impact review 步驟 4：`three-lines` 不進任何無人值守的固定步驟、提示或放行清單——寫卡只有互動 session 叫得到。"""
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    rules = root / ".codex" / "rules" / "stockbot-automations.rules"
    haystacks = {
        "codex rules": rules.read_text(encoding="utf-8") if rules.is_file() else "",
        "daily 固定步驟": (root / "crons" / "daily_task.py").read_text(encoding="utf-8"),
        "排程研究": (root / "crons" / "scheduled_drain.py").read_text(encoding="utf-8"),
        "專案 allow": json.dumps(json.loads((root / ".claude" / "settings.json").read_text(encoding="utf-8")).get("permissions") or {}),
    }
    for name, text in haystacks.items():
        assert "three-lines" not in text and "three_lines" not in text, name


def test_damaged_ledger_lines_are_reported_not_swallowed(tmp_path, conn) -> None:
    spec = ready(tmp_path, conn)
    record, _report = add(spec, tmp_path, conn)
    ledger = tmp_path / "cards.jsonl"
    good = ledger.read_text(encoding="utf-8")
    broken = {**record, "revision": "2"}
    ledger.write_text(good + "{not json\n" + json.dumps({"card_id": "tl_x"}) + "\n\n" + json.dumps(broken) + "\n"
                      + json.dumps([1, 2]) + "\n" + json.dumps({**record, "spec": "gone"}) + "\n", encoding="utf-8")
    records, errors = provider.read_cards(path=ledger)
    assert records == [record] and len(errors) == 5
    assert errors[0].startswith("cards.jsonl:2:") and "缺 company_id" in errors[1] and "revision" in errors[2]
    assert "不是 object" in errors[3] and "缺 spec" in errors[4]
    revised = copy.deepcopy(spec)
    revised["track"]["reason"] = "改一個字試試看"
    with pytest.raises(ContractViolation, match="有 5 行讀不懂"):
        add(revised, tmp_path, conn, reason="壞帳上不追加：這一筆不該寫進去")
    assert ledger.read_text(encoding="utf-8").count("\n") == good.count("\n") + 6
    view = provider.card_view("CASE.A", today=TODAY, path=ledger, conn=conn, registry=registry(), config=CONFIG)
    assert view["status"] == "ok" and len(view["ledger_errors"]) == 5  # 讀得懂的那一版照印，壞行寫在旁邊


def test_secret_looking_content_is_refused(tmp_path, conn) -> None:
    spec = ready(tmp_path, conn)
    spec["note"] = "api_key=sk_live_0123456789abcdef"
    with pytest.raises(ContractViolation, match="像密鑰"):
        add(spec, tmp_path, conn)
    assert not (tmp_path / "cards.jsonl").exists()


def test_missing_ledger_is_an_empty_ledger(tmp_path) -> None:
    assert provider.read_cards(path=tmp_path / "none.jsonl") == ([], [])
    assert provider.list_cards(today=TODAY, path=tmp_path / "none.jsonl") == {
        "cards": [], "ledger_errors": [], "generated_on": "2026-12-07"}
    assert provider.CARDS_PATH.as_posix().endswith("library/private/alpha/three_line_cards.jsonl")


# ---------------------------------------------------------------------------
# view（給 9C 的介面）
# ---------------------------------------------------------------------------

def view_of(ticker, tmp_path, db, **kwargs) -> dict:
    kwargs.setdefault("registry", registry())
    kwargs.setdefault("config", CONFIG)
    kwargs.setdefault("today", TODAY)
    return provider.card_view(ticker, path=tmp_path / "cards.jsonl", conn=db, **kwargs)


@pytest.mark.parametrize("name", fx.case_names())
def test_view_recomputes_the_card_from_the_ledger_and_todays_market(tmp_path, conn, name) -> None:
    spec = ready(tmp_path, conn, name)
    record, _report = add(spec, tmp_path, conn)
    ledger = tmp_path / "cards.jsonl"
    stored, changes = ledger.read_bytes(), conn.total_changes
    view = view_of(name, tmp_path, conn)
    expected = core.compute_card(spec, fx.case_market(name))
    assert view["schema_version"] == "three_lines_card/1" == core.CARD_SCHEMA and view["status"] == "ok"
    assert view["lines"] == expected["lines"] and view["flags"] == expected["flags"] and view["traps"] == expected["traps"]
    assert view["basis"] == expected["basis"] and view["caveats"] == expected["caveats"]
    assert view["price"]["value"] == pytest.approx(fx.case_market(name)["price"]["value"]) and view["price"]["as_of"] == "2026-12-04"
    assert (view["card_id"], view["revision"], view["created_at"]) == (record["card_id"], 1, record["created_at"])
    assert view["this_is_not"] == list(core.CARD_THIS_IS_NOT) and view["stale"]["state"] == "fresh"
    assert view["check_summary"] == record["check_summary"] and view["ledger_errors"] == [] and view["generated_on"] == "2026-12-07"
    assert json.loads(json.dumps(view)) == view  # 純 JSON：9C 直接存成 artifact
    assert core.render_card(view).startswith(f"三條線賠率卡｜{name}｜第 1 版（2026-12-07）｜現價")
    assert ledger.read_bytes() == stored and conn.total_changes == changes  # 看卡不寫任何東西


def test_view_follows_the_price_without_touching_the_ledger(tmp_path, conn) -> None:
    """三條線每次看的時候現算：價格變了，卡上的比例跟著變；帳本一個位元都不動。"""
    spec = ready(tmp_path, conn, "CASE.D")
    add(spec, tmp_path, conn)
    ledger = tmp_path / "cards.jsonl"
    stored = ledger.read_bytes()
    before = view_of("CASE.D", tmp_path, conn)
    conn.execute("UPDATE financial_snapshots SET price = price * 2, bar_date = '2026-12-11'")
    after = view_of("CASE.D", tmp_path, conn, today=date(2026, 12, 12))
    assert after["price"]["value"] == pytest.approx(before["price"]["value"] * 2) and after["price"]["as_of"] == "2026-12-11"
    cash = before["basis"]["cash_credit"]["value"]
    cap = before["basis"]["diluted_market_cap"]["value"]
    low = before["lines"]["floor"]["value"]["low"]
    assert after["lines"]["floor"]["value"]["low"] == pytest.approx((low * cap) / (2 * cap))  # 分子（低谷價值＋現金）不變、分母加倍
    assert after["basis"]["cash_credit"]["value"] == cash and ledger.read_bytes() == stored


def swap_currency(node, old: str, new: str):
    if isinstance(node, dict):
        return {key: (new if key == "currency" and value == old else swap_currency(value, old, new)) for key, value in node.items()}
    if isinstance(node, list):
        return [swap_currency(value, old, new) for value in node]
    return node


def test_view_converts_the_quote_unit_and_never_the_currency(tmp_path, conn) -> None:
    """報便士、財報用英鎊：現價經名冊換成英鎊再算（不換差 100 倍）。財報幣別和結算幣別不同：三條線宣告算不出來，不換匯。"""
    pounds = swap_currency(fx.case_spec("CASE.B"), "USD", "GBP")
    fx.write_docs(tmp_path, pounds)
    seed(conn, "CASE.B", price=5_143.0, currency="GBP")  # 51.43 英鎊＝5,143 便士
    conn.execute("UPDATE consensus_estimates SET currency = 'GBP'")
    london = registry(**{"CASE.B": ("co:case_b", "GBp", "GBP")})
    add(pounds, tmp_path, conn, registry=london)
    view = view_of("CASE.B", tmp_path, conn, registry=london)
    dollars = core.compute_card(fx.case_spec("CASE.B"), fx.case_market("CASE.B"))
    assert view["price"]["value"] == pytest.approx(51.43) and view["price"]["currency"] == "GBP"
    assert view["lines"]["floor"]["value"] == pytest.approx(dollars["lines"]["floor"]["value"])
    assert view["basis"]["diluted_market_cap"]["value"] == pytest.approx(16.9 * fx.YI, rel=1e-6)
    wrong_unit = view_of("CASE.B", tmp_path, conn, registry=registry(**{"CASE.B": ("co:case_b", "GBP", "GBP")}))
    assert wrong_unit["basis"]["diluted_market_cap"]["value"] == pytest.approx(1_690 * fx.YI, rel=1e-6)  # 沒換便士就是差 100 倍
    adr = view_of("CASE.B", tmp_path, conn, registry=registry(**{"CASE.B": ("co:case_b", "USD", "USD")}))
    assert adr["status"] == "ok" and adr["lines"]["floor"]["absence_kind"] == "inputs_incompatible"
    assert "不換算" in adr["lines"]["floor"]["reason"] and adr["lines"]["paid_for"]["versus"] == []
    unknown = view_of("CASE.B", tmp_path, conn, registry=registry(**{"CASE.B": ("co:case_b", "pence", "GBP")}))
    assert unknown["price"]["absence_kind"] == "upstream_unavailable"  # 沒登記的報價單位：fail closed
    assert unknown["lines"]["floor"]["absence_kind"] == "upstream_unavailable"


def ads_registry() -> FakeRegistry:
    """CASE.B 掛的是存託憑證：掛牌起 1 ADS＝1 股，2009-08-10 起 1 ADS＝2 股（HIMX 的形狀）。"""
    segments = [ListedUnitRatio(None, 1.0, "F-6：each ADS represents one ordinary share"),
                ListedUnitRatio(date(2009, 8, 10), 2.0, "6-K：each ADS represents two ordinary shares")]
    return registry(**{"CASE.B": ("co:case_b", "USD", "USD", segments)})


def test_listed_unit_ratio_comes_from_the_registry_for_price_and_for_reconciliation(tmp_path, conn) -> None:
    """掛的是存託憑證（1 ADS＝2 股普通股，名冊有登記）：假設檔寫普通股；市值＝現價 × 普通股 ÷ 2；
    快照的股數是 ADS 數，乘 2 換回普通股才和假設檔比。空跑檢查：把比率當 1，市值多一倍、股數對不上。"""
    spec = fx.case_spec("CASE.B")
    fx.write_docs(tmp_path, spec)
    ordinary = fx.case_shares("CASE.B")
    seed(conn, "CASE.B", shares=ordinary / 2, price=51.43 * 2)  # 快照：ADS 數與每 ADS 的價格
    conn.execute("UPDATE fundamental_history SET value=? WHERE metric='shares_outstanding_cover'", (ordinary,))  # 封面：普通股
    conn.execute("UPDATE consensus_estimates SET estimate_avg = estimate_avg * 2 WHERE metric='eps'")  # 共識 EPS 也是每 ADS 的
    ads = ads_registry()
    report = check(spec, tmp_path, conn, registry=ads)
    assert report.findings == [], [finding.line() for finding in report.findings]
    row = recon(report)["shares"]
    assert row["status"] == "matched" and "掛牌單位 × 2" in row["best"]["engine"] and row["best"]["engine_value"] == ordinary
    add(spec, tmp_path, conn, registry=ads)
    view = view_of("CASE.B", tmp_path, conn, registry=ads)
    plain = core.compute_card(spec, fx.case_market("CASE.B"))
    assert view["basis"]["listed_units"]["value"] == ordinary / 2
    assert view["basis"]["listed_units"]["detail"] == {"ordinary_per_listed_unit": 2.0, "ratio_basis": "registry"}
    assert "each ADS represents two ordinary shares" in view["basis"]["listed_units"]["source"]
    assert view["basis"]["diluted_market_cap"]["value"] == pytest.approx(plain["basis"]["diluted_market_cap"]["value"])
    assert view["lines"]["floor"]["value"] == pytest.approx(plain["lines"]["floor"]["value"])
    assert view["lines"]["paid_for"]["asked_revenue_consensus_margin"]["value"] == pytest.approx(
        plain["lines"]["paid_for"]["asked_revenue_consensus_margin"]["value"])
    # 名冊沒登記比率（當成直接掛牌）：市值多一倍；股數也對不上（快照的 ADS 數 ≠ 假設檔的普通股）
    blind = view_of("CASE.B", tmp_path, conn)
    assert blind["basis"]["diluted_market_cap"]["value"] == pytest.approx(2 * plain["basis"]["diluted_market_cap"]["value"])
    report = check(spec, tmp_path, conn)
    assert recon(report)["shares"]["status"] == "mismatch" and [finding.code for finding in report.warnings] == ["W-RECON"]
    assert "只認這一個" in report.warnings[0].message and "財報封面股數" in report.warnings[0].message
    # 比率分段生效：現價那天早於第一段的生效日＝不算
    early = registry(**{"CASE.B": ("co:case_b", "USD", "USD", [ListedUnitRatio(date(2027, 1, 1), 2.0, "6-K")])})
    floor = view_of("CASE.B", tmp_path, conn, registry=early)["lines"]["floor"]
    assert floor["absence_kind"] == "inputs_incompatible" and "早於名冊第一段" in floor["reason"]


def test_foreign_filer_without_a_registered_ratio_is_never_assumed_to_be_one(tmp_path, conn) -> None:
    """20-F／40-F 發行人、名冊沒登記比率：掛牌的可能是 ADS——三條線不算（不當成 1），`check` 先說出來；股數只和封面的普通股比。"""
    spec = fx.case_spec("CASE.B")
    fx.write_docs(tmp_path, spec)
    seed(conn, "CASE.B", history=False, shares=fx.case_shares("CASE.B") / 2)
    add_history(conn, "CASE.B", "cash", fx.BS_END, 105 * MILLION, form="20-F", filed="2026-10-30")
    add_history(conn, "CASE.B", "shares_outstanding_cover", "2026-10-15", fx.case_shares("CASE.B"), currency="shares", form="20-F",
                filed="2026-10-30")
    report = check(spec, tmp_path, conn)
    assert report.errors == [] and [finding.code for finding in report.warnings] == ["W-UNIT"]
    assert "20-F／40-F 發行人" in report.warnings[0].message and "先補名冊" in report.warnings[0].message
    row = recon(report)["shares"]
    assert row["status"] == "matched" and len(row["engine"]) == 1 and "財報封面股數" in row["best"]["engine"]  # 快照的掛牌單位數不拿來比
    add(spec, tmp_path, conn)
    view = view_of("CASE.B", tmp_path, conn)
    assert view["status"] == "ok" and view["lines"]["floor"]["absence_kind"] == "inputs_incompatible"
    assert "股數換不成掛牌單位" in view["lines"]["floor"]["reason"] and "不猜" in view["lines"]["floor"]["reason"]
    assert view["basis"]["listed_units"]["absence_kind"] == "inputs_incompatible"
    assert view["basis"]["own_net_cash"]["value"] is not None  # 不靠現價的口徑照印


def test_shares_must_match_the_current_count_when_there_is_one(tmp_path, conn) -> None:
    """封面股數是從同一份財報抄的、幾乎一定對得上；封面日之後分割過或大幅增資，只有快照（現在的數）會說話——所以有快照就只認快照。"""
    spec = ready(tmp_path, conn)
    shares = fx.case_shares("CASE.A")
    conn.execute("UPDATE financial_snapshots SET shares_outstanding = ?", (shares * 2,))  # 封面日之後 1 拆 2
    report = check(spec, tmp_path, conn)
    row = recon(report)["shares"]
    assert row["status"] == "mismatch" and row["best"]["rel_diff"] == pytest.approx(0.5) and len(row["engine"]) == 2
    conn.execute("DELETE FROM financial_snapshots")  # 沒有快照：退回和封面比
    row = recon(check(spec, tmp_path, conn))["shares"]
    assert row["status"] == "matched" and "財報封面股數（2026-11-02，10-Q）" in row["best"]["engine"]
    add_history(conn, "CASE.A", "shares_outstanding_cover", "2026-08-01", shares * 3, currency="shares", filed="2026-08-10")
    assert recon(check(spec, tmp_path, conn))["shares"]["status"] == "matched"  # 取離假設檔那個日子最近的封面，不是最舊或最大的


def test_view_says_no_card_and_unreadable_in_different_words(tmp_path, conn) -> None:
    spec = ready(tmp_path, conn)
    none_yet = view_of("CASE.A", tmp_path, conn)
    assert (none_yet["status"], none_yet["absence_kind"]) == ("no_card", "not_yet_recorded")
    assert none_yet["schema_version"] == core.CARD_SCHEMA and none_yet["this_is_not"] and "lines" not in none_yet
    stranger = view_of("NOT.LISTED", tmp_path, conn)
    assert (stranger["status"], stranger["absence_kind"], stranger["company_id"]) == ("no_card", "upstream_unavailable", None)
    record, _report = add(spec, tmp_path, conn)
    strict = view_of("CASE.A", tmp_path, conn, config={**CONFIG, "margin_history_min_years": 9})  # 契約變嚴之後的舊卡
    assert (strict["status"], strict["absence_kind"]) == ("unreadable", "invalidated")
    assert strict["card_id"] == record["card_id"] and "margin_history" in strict["reason"] and "lines" not in strict
    assert {none_yet["status"], strict["status"], view_of("CASE.A", tmp_path, conn)["status"]} == set(provider.CARD_VIEW_STATUS)


def test_view_shows_the_latest_revision(tmp_path, conn) -> None:
    spec = ready(tmp_path, conn)
    add(spec, tmp_path, conn)
    revised = copy.deepcopy(spec)
    revised["floor"]["revenue"] = fx.assume(80, 100, "老本行再下修", scale=fx.YI)
    second, _report = add(revised, tmp_path, conn, reason="低谷營收下修：老本行連兩季年減")
    view = view_of("CASE.A", tmp_path, conn)
    assert view["revision"] == 2 and view["revision_reason"] == second["revision_reason"]
    assert view["supersedes_id"] == second["supersedes_id"] and view["lines"]["floor"]["detail"]["revenue"]["low"] == 80 * fx.YI
    assert "這一版改了什麼：低谷營收下修" in core.render_card(view)


# ---------------------------------------------------------------------------
# 過期判定與清單
# ---------------------------------------------------------------------------

def test_stale_state_has_two_rules_and_three_answers(conn) -> None:
    spec = fx.case_spec()
    fresh = provider.stale_state("CASE.A", spec, conn, TODAY)
    assert fresh["state"] == "fresh" and fresh["age_days"] == 68 and fresh["detail"] is None
    old = provider.stale_state("CASE.A", spec, conn, date(2027, 4, 19))  # 季報：200 天
    assert old["state"] == "period_age" and old["age_days"] == 201 and "200 天" in old["detail"]
    assert provider.stale_state("CASE.A", spec, conn, date(2027, 4, 18))["state"] == "fresh"
    annual = {**spec, "period_kind": "annual"}
    assert provider.stale_state("CASE.A", annual, conn, date(2027, 4, 19))["state"] == "fresh"  # 年報那一組的上限比較長
    add_history(conn, "CASE.A", "shares_outstanding_cover", "2026-11-02", 1.0, currency="shares")
    add_history(conn, "CASE.A", "revenue_quarter", fx.BS_END, 1.0)
    assert provider.stale_state("CASE.A", spec, conn, TODAY)["state"] == "fresh"  # 封面股數的日子不是財報期別
    add_history(conn, "CASE.A", "revenue_quarter", "2026-12-31", 1.0, filed="2027-02-04")
    newer = provider.stale_state("CASE.A", spec, conn, TODAY)
    assert newer["state"] == "newer_filing" and newer["newest_period_end"] == "2026-12-31" and "2026-12-31" in newer["detail"]
    assert provider.stale_state("CASE.B", spec, conn, TODAY)["state"] == "fresh"  # 別檔的財報不算
    assert {fresh["state"], old["state"], newer["state"]} == set(provider.STALE_STATES)


def test_stale_card_still_prints_with_a_warning_line(tmp_path, conn) -> None:
    """過期只印提醒，不擋、不改任何狀態：三條線照算。"""
    spec = ready(tmp_path, conn)
    add(spec, tmp_path, conn)
    add_history(conn, "CASE.A", "cash", "2026-12-31", 1_900 * MILLION, filed="2027-02-04")
    view = view_of("CASE.A", tmp_path, conn)
    assert view["status"] == "ok" and view["stale"]["state"] == "newer_filing" and view["lines"]["floor"]["value"] is not None
    assert "⚠ 可能過期（newer_filing）" in core.render_card(view)


def test_an_old_price_is_called_out_on_the_card(tmp_path, conn) -> None:
    """整張卡的比例都跟著現價：抓價的排程停了，卡不會自己知道——現價舊過設定的天數就在卡頭說，照樣算。"""
    spec = ready(tmp_path, conn)
    add(spec, tmp_path, conn)
    today = view_of("CASE.A", tmp_path, conn)
    assert today["stale"]["price"] == {"as_of": "2026-12-04", "age_days": 3, "stale_after_days": 14, "stale": False}
    assert "⚠ 現價" not in core.render_card(today)
    edge = view_of("CASE.A", tmp_path, conn, today=date(2026, 12, 18))
    assert edge["stale"]["price"]["age_days"] == 14 and edge["stale"]["price"]["stale"] is False  # 剛好到上限不算舊
    late = view_of("CASE.A", tmp_path, conn, today=date(2026, 12, 19))
    assert late["stale"]["price"]["stale"] is True and late["status"] == "ok" and late["lines"] == today["lines"]
    assert "⚠ 現價是 15 天前（2026-12-04）的舊價，超過 14 天" in core.render_card(late)
    strict = view_of("CASE.A", tmp_path, conn, config={**CONFIG, "stale_after_days": 2})
    assert strict["stale"]["price"]["stale"] is True and strict["stale"]["price"]["stale_after_days"] == 2  # 天數來自設定檔
    conn.execute("UPDATE financial_snapshots SET bar_date = NULL")
    undated = view_of("CASE.A", tmp_path, conn)
    assert undated["stale"]["price"] == {"as_of": None, "age_days": None, "stale_after_days": 14, "stale": True}
    assert "⚠ 現價沒有日期，不知道它多舊" in core.render_card(undated)  # 沒有日期的價格不當成新的
    conn.execute("DELETE FROM financial_snapshots")
    gone = view_of("CASE.A", tmp_path, conn)
    assert gone["price"]["absence_kind"] == "not_yet_recorded" and gone["stale"]["price"]["stale"] is False
    assert "⚠ 現價" not in core.render_card(gone)  # 缺席那一格自己會說話，不再多一行「舊」


def test_list_is_by_ticker_and_carries_no_price(tmp_path, conn) -> None:
    for name in ("CASE.C", "CASE.A", "CASE.B"):
        spec = fx.case_spec(name)
        fx.write_docs(tmp_path, spec)
        seed(conn, name)
        add(spec, tmp_path, conn)
    add_history(conn, "CASE.B", "cash", "2026-12-31", 1.0, filed="2027-02-04")
    listing = provider.list_cards(today=TODAY, path=tmp_path / "cards.jsonl", conn=conn)
    assert [row["ticker"] for row in listing["cards"]] == ["CASE.A", "CASE.B", "CASE.C"]  # 照代號，不是排名
    assert [row["stale"]["state"] for row in listing["cards"]] == ["fresh", "newer_filing", "fresh"]
    assert [row["track"] for row in listing["cards"]] == ["b_track", "a_track", "pass_wait"]
    assert all(set(row) == {"ticker", "company_id", "card_id", "revision", "created_at", "brief_id",
                            "balance_sheet_period_end", "track", "stale"} for row in listing["cards"])
    text = json.dumps(listing, ensure_ascii=False)
    assert "price" not in text and "244.3" not in text and "lines" not in text


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def wire_cli(monkeypatch, tmp_path, db) -> None:
    """CLI 走真的函式，只把資料來源換成測試的（出處檔、資料庫、名冊、等待、帳本）。"""
    from alpha import cli

    def with_defaults(real, **defaults):
        def call(*args, **kwargs):
            return real(*args, **{**defaults, **{key: value for key, value in kwargs.items() if value is not None}})
        return call

    common = {"conn": db, "registry": registry(), "config": CONFIG}
    sources = {"root": tmp_path, "watch_loader": lambda: WATCHES, **common}
    ledger = tmp_path / "cards.jsonl"
    monkeypatch.setattr(provider, "check_spec", with_defaults(provider.check_spec, today=TODAY, **sources))
    monkeypatch.setattr(provider, "add_card", with_defaults(provider.add_card, path=ledger, now=NOW, **sources))
    monkeypatch.setattr(provider, "card_view", with_defaults(provider.card_view, today=TODAY, path=ledger, **common))
    monkeypatch.setattr(provider, "list_cards", with_defaults(provider.list_cards, today=TODAY, path=ledger, conn=db))
    monkeypatch.setattr(cli, "_resolve_company", lambda raw: (raw.upper(), f"co:{raw.lower().replace('.', '_')}"))


def spec_file(tmp_path, spec: dict, name: str = "spec.json"):
    target = tmp_path / name
    target.write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")
    return str(target)


def test_cli_check_exit_codes_tell_errors_from_unexplained_gaps(monkeypatch, capsys, tmp_path, conn) -> None:
    from alpha import cli

    spec = ready(tmp_path, conn)
    wire_cli(monkeypatch, tmp_path, conn)
    assert cli.main(["three-lines", "check", spec_file(tmp_path, spec)]) == 0
    out = capsys.readouterr().out
    assert "ERROR 0｜WARN 0｜對帳對不上或倍率有疑問、還沒寫說明 0" in out and "第二道（對 Engine C）現金：對上" in out
    assert "第二道（對 Engine C）客戶預收款：金額沒得比、倍率有旁證（和對過帳的金額同一份出處檔、同一個倍率）" in out
    assert "①" not in out and "244.3" not in out and "約現價" not in out  # check 不印三條線、不印現價
    wrong_scale = copy.deepcopy(spec)
    wrong_scale["cash"]["unrestricted_cash"]["scale"] = 1e9
    assert cli.main(["three-lines", "check", spec_file(tmp_path, wrong_scale)]) == 1
    out = capsys.readouterr().out
    assert "⚠ W-RECON 現金對不上 Engine C" in out and "還沒寫說明 2" in out and "差 99.9%" in out
    assert "⚠ W-SCALE 同一份出處檔 library/raw/case_a_10q.md 的金額用了不一樣的倍率" in out and "›" not in out
    bad_quote = copy.deepcopy(spec)
    bad_quote["cash"]["customer_deposits"]["text"] = "334"
    assert cli.main(["three-lines", "check", spec_file(tmp_path, bad_quote), "--format", "json"]) == 2
    report = json.loads(capsys.readouterr().out)
    assert [row["code"] for row in report["errors"]] == ["E-QUOTE"] and report["ticker"] == "CASE.A"
    assert cli.main(["three-lines", "check", str(tmp_path / "missing.json")]) == 2
    assert "讀不到或不是 JSON" in capsys.readouterr().err
    assert not (tmp_path / "cards.jsonl").exists()  # check 不寫


def test_cli_add_prints_the_receipt_but_never_the_card(monkeypatch, capsys, tmp_path, conn) -> None:
    """`add` 不印三條線：假設檔 → check → add 這三步都看不到由現價導出的數；要看用 `show`。"""
    from alpha import cli

    spec = ready(tmp_path, conn)
    wire_cli(monkeypatch, tmp_path, conn)
    assert cli.main(["three-lines", "add", spec_file(tmp_path, spec)]) == 0
    out = capsys.readouterr().out
    record = json.loads((tmp_path / "cards.jsonl").read_text(encoding="utf-8"))
    assert f"✓ 寫入 CASE.A {record['card_id']}（第 1 版）" in out and "three-lines show CASE.A" in out
    assert "①" not in out and "約現價" not in out and "244.3" not in out and "481" not in out
    assert cli.main(["three-lines", "add", spec_file(tmp_path, spec)]) == 1
    assert "一樣——不必再寫" in capsys.readouterr().err
    revised = copy.deepcopy(spec)
    revised["floor"]["revenue"] = fx.assume(90, 105, "老本行再下修", scale=fx.YI)
    assert cli.main(["three-lines", "add", spec_file(tmp_path, revised)]) == 1
    assert "改版要附一句理由" in capsys.readouterr().err
    assert cli.main(["three-lines", "add", spec_file(tmp_path, revised), "--reason", "低谷營收下修：老本行連兩季年減"]) == 0
    assert "（第 2 版），取代 " + record["card_id"] in capsys.readouterr().out
    assert len((tmp_path / "cards.jsonl").read_text(encoding="utf-8").splitlines()) == 2


def test_cli_show_and_list(monkeypatch, capsys, tmp_path, conn) -> None:
    from alpha import cli

    spec = ready(tmp_path, conn)
    wire_cli(monkeypatch, tmp_path, conn)
    assert cli.main(["three-lines", "show", "CASE.A"]) == 1
    assert "CASE.A：這一檔還沒有三條線卡（not_yet_recorded）" in capsys.readouterr().out
    assert cli.main(["three-lines", "list"]) == 0
    assert "現行 0 張" in capsys.readouterr().out
    add(spec, tmp_path, conn)
    assert cli.main(["three-lines", "show", "case.a"]) == 0
    out = capsys.readouterr().out
    view = provider.card_view("CASE.A")
    assert out.strip() == core.render_card(view) and "① 安全墊：約現價 0.39–0.52 倍" in out
    assert cli.main(["three-lines", "show", "CASE.A", "--format", "json"]) == 0
    assert json.loads(capsys.readouterr().out) == json.loads(json.dumps(view))
    assert cli.main(["three-lines", "list"]) == 0
    out = capsys.readouterr().out
    assert "現行 1 張" in out and "- CASE.A｜第 1 版（2026-12-07）｜資產負債表日 2026-09-30｜軌別 B 軌" in out
    assert "244.3" not in out and "約現價" not in out
    assert cli.main(["three-lines", "list", "--format", "json"]) == 0
    assert [row["ticker"] for row in json.loads(capsys.readouterr().out)["cards"]] == ["CASE.A"]


def test_cli_show_html_writes_the_page_for_people(monkeypatch, capsys, tmp_path, conn) -> None:
    """`--format html`＝給人讀的單檔網頁（`alpha.three_lines_page`）：同一份 view、不寫帳；沒有卡時和文字版一樣回 1、不寫檔。"""
    from alpha import cli, three_lines_page

    spec = ready(tmp_path, conn)
    wire_cli(monkeypatch, tmp_path, conn)
    target = tmp_path / "card.html"
    assert cli.main(["three-lines", "show", "CASE.A", "--format", "html", "--out", str(target)]) == 1
    assert "還沒有三條線卡" in capsys.readouterr().out and not target.exists()
    add(spec, tmp_path, conn)
    ledger = (tmp_path / "cards.jsonl").read_bytes()
    assert cli.main(["three-lines", "show", "CASE.A", "--format", "html", "--out", str(target), "--theme", "light"]) == 0
    assert f"✓ 寫到 {target}" in capsys.readouterr().out
    view = provider.card_view("CASE.A")
    assert target.read_bytes() == three_lines_page.card_page(view, theme="light").encode("utf-8")
    assert cli.main(["three-lines", "show", "CASE.A", "--format", "html"]) == 0
    assert capsys.readouterr().out.strip() == three_lines_page.card_page(view).strip()
    assert (tmp_path / "cards.jsonl").read_bytes() == ledger
