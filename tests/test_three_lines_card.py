"""三條線做深卡的計算核（Phase 9B Step 9B.2）：假設檔契約、算術、輸出鐵則、缺席怎麼算、兩面警示旗。

plan：`docs/plans/2026-12-07-001-feat-phase9b-three-lines-card-plan.md` §0 第 2 條（輸出鐵則 a–d）與 Step 9B.2。
全部是純函式測試——不碰資料庫、不碰檔案。四份匿名假設檔（CASE.A–D）在 `tests/fixtures_three_lines.py`，
假設取自 2026-12-06 使用者讀過的四張手工卡；「安全墊」「現價已結帳」兩行要重現手工卡印的數，對不上的兩處寫明原因。
"""
from __future__ import annotations

import copy
import json

import pytest

from alpha import three_lines as core
from alpha.absence import ABSENCE_KINDS
from tests import fixtures_three_lines as fx

CASES = fx.case_names()


def card(name: str = "CASE.A", *, spec: dict | None = None, market: dict | None = None) -> dict:
    return core.compute_card(spec if spec is not None else fx.case_spec(name), market or fx.case_market(name))


def codes(spec) -> list[str]:
    return [finding.code for finding in core.validate_spec(spec)]


def messages(spec) -> str:
    return "\n".join(finding.line() for finding in core.validate_spec(spec))


def refused(spec, code: str, *needles: str) -> None:
    """這份假設檔要被這個代號拒收（訊息裡要指得出是哪一格），而且 `compute_card` 不算。"""
    found = [finding for finding in core.validate_spec(spec) if finding.code == code]
    assert found, (code, messages(spec))
    text = "\n".join(finding.message for finding in found)
    for needle in needles:
        assert needle in text, (needle, text)
    with pytest.raises(core.ThreeLinesInputError):
        core.compute_card(spec, fx.case_market("CASE.A"))


def numbers(node) -> list[float]:
    if isinstance(node, bool):
        return []
    if isinstance(node, (int, float)):
        return [float(node)]
    if isinstance(node, dict):
        return [found for value in node.values() for found in numbers(value)]
    if isinstance(node, list):
        return [found for value in node for found in numbers(value)]
    return []


def keys(node) -> set[str]:
    if isinstance(node, dict):
        return set(node) | {key for value in node.values() for key in keys(value)}
    if isinstance(node, list):
        return {key for value in node for key in keys(value)}
    return set()


# ---------------------------------------------------------------------------
# 契約：形狀對了才算
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("name", CASES)
def test_fixture_specs_pass_the_contract(name) -> None:
    assert core.validate_spec(fx.case_spec(name)) == []


@pytest.mark.parametrize("block", core.SPEC_BLOCKS)
def test_every_required_block_is_required(block) -> None:
    """必填區塊缺一不可——前三塊（cash／ownership／orders）就是財報三陷阱。"""
    spec = fx.case_spec()
    del spec[block]
    refused(spec, "E-SHAPE", f"缺 {block}")


TRAP_FIELDS = (
    "cash.unrestricted_cash", "cash.short_term_investments", "cash.restricted_cash", "cash.customer_deposits",
    "cash.interest_bearing_debt", "ownership.basic_shares", "ownership.dilutive_shares", "ownership.attributable_share",
    "ownership.redemption_terms", "orders.top_customer_share", "orders.top3_customer_share", "orders.backlog",
    "orders.cancellability",
)


@pytest.mark.parametrize("path", TRAP_FIELDS)
@pytest.mark.parametrize("blank", ["missing", "待查", None, "", 0])
def test_every_trap_field_must_be_a_fact_or_an_honest_declaration(path, blank) -> None:
    """財報三陷阱的十三格：每一格要嘛是事實，要嘛宣告「查過、沒有」或「查不到」。留白、寫「待查」、填 0 都拒收。"""
    spec = fx.case_spec()
    block, name = path.split(".")
    if blank == "missing":
        del spec[block][name]
    else:
        spec[block][name] = blank
    refused(spec, "E-SHAPE", path)


def test_trap_fields_are_the_whole_of_the_three_blocks() -> None:
    """上一條的十三格就是三塊的全部——契約多一格，這裡要跟著改（那是刻意的一步）。"""
    spec = fx.case_spec()
    assert {f"{block}.{name}" for block in ("cash", "ownership", "orders") for name in spec[block]} == set(TRAP_FIELDS)


@pytest.mark.parametrize("where, key", [
    ((), "price"), ((), "market_cap"), (("floor",), "target_multiple"), (("cash",), "price_per_share"),
    (("cash", "unrestricted_cash"), "worth"), (("normal",), "valuation"), (("ceiling", 0), "target"),
    (("track",), "MarketCap"),
])
def test_price_fields_are_refused_anywhere(where, key) -> None:
    """假設檔沒有價格——蒐證與填假設的時候才不必看價格；現價由程式在算的當下取。"""
    spec = fx.case_spec()
    node = spec
    for step in where:
        node = node[step]
    node[key] = 244.3
    refused(spec, "E-PRICE", key)
    assert codes(spec) == ["E-PRICE"]  # 一處只報一次（不另外再報一條「不認得的欄位」）


def test_unknown_fields_are_refused_not_ignored() -> None:
    spec = fx.case_spec()
    spec["floor"]["confidence"] = "high"
    refused(spec, "E-SHAPE", "floor.confidence")


@pytest.mark.parametrize("where", [(), ("cash", "unrestricted_cash"), ("guidance",), ("margin_history", "years", 0, "revenue")])
@pytest.mark.parametrize("smuggled", [{"target_price": 400, "market_cap": 9.9e10}, {"p": 244.3}, [244.3], 244.3, True])
def test_note_is_one_sentence_and_nothing_structured_hides_in_it(where, smuggled) -> None:
    """`note` 是唯一沒有形狀的欄位（最上層與每一格事實各一個）：只收字串。收了 object、清單或數字，價格就能夾在裡面寫進帳（R2 F2）。"""
    spec = fx.case_spec("CASE.B")  # CASE.B 的指引是一格事實
    node = spec
    for step in where:
        node = node[step]
    node["note"] = smuggled
    refused(spec, "E-SHAPE", ".".join(str(step) for step in where + ("note",)).replace(".0.", "[0]."), "只收一句話")
    node["note"] = "長期投資 2.72 億沒有計入自有淨現金——口徑只收短期投資"
    assert core.validate_spec(spec) == []
    node["note"] = "長" * (core.NOTE_MAX_CHARS + 1)
    refused(spec, "E-SHAPE", f"最長 {core.NOTE_MAX_CHARS} 個字")


def test_price_like_names_are_found_at_any_depth() -> None:
    """逐塊讀只看得到「讀得到的那幾層」；整份另外掃一次欄名——藏在沒被逐欄檢查的欄位底下也看得到。"""
    spec = fx.case_spec()
    spec["note"] = {"memo": [{"deep": {"Target_Price": 400}}], "market_cap": 9.9e10}
    spec["cash"]["restricted_cash"]["none"]["searched"][0]["price_seen"] = "244.3"
    assert core.price_keys(spec) == ["cash.restricted_cash.none.searched[0].price_seen", "note.memo[0].deep.Target_Price",
                                     "note.market_cap"]
    found = [finding.message for finding in core.validate_spec(spec) if finding.code == "E-PRICE"]
    assert len(found) == 3 and all("假設檔不得有價格" in message for message in found)  # 每一處報一次，不重複
    # `explain` 的鍵是警告代號（裡面有出處檔的路徑），不是欄名：路徑裡剛好有 price、target 不算
    clean = fx.case_spec()
    clean["explain"] = {"scale:library/raw/case_a_price_target_note.md": "這一份的附註表是千元，其餘是百萬元"}
    assert core.price_keys(clean) == [] and core.validate_spec(clean) == []
    assert core.price_keys({"x": {"explain": {"price": 1}}}) == ["x.explain.price"]  # 只有最上層的 explain 不掃


@pytest.mark.parametrize("change, code, needle", [
    (lambda s: s["cash"]["unrestricted_cash"].update(fiscal_label={"p": 244.3}), "E-SHAPE", "cash.unrestricted_cash.fiscal_label"),
    (lambda s: s["orders"]["cancellability"].update(searched=[{"anything": 244.3}]), "E-SHAPE", "orders.cancellability.searched"),
    (lambda s: s["orders"].update(cancellability={"value": "not_disclosed", "source": {"p": 244.3},
                                                  "searched": [{"doc": "library/raw/case_a_10k.md", "where": "Item 1"}]}),
     "E-SHAPE", "orders.cancellability.source"),
    (lambda s: s["margin_history"].update(short_reason={"p": 244.3}), "E-ABSENT", "margin_history.short_reason"),
    (lambda s: s["margin_history"].update(short_reason="244.3"), "E-ABSENT", "margin_history.short_reason"),
    (lambda s: s["cash"]["restricted_cash"]["none"]["searched"][0].update(seen=244.3), "E-SHAPE",
     "cash.restricted_cash.none.searched[0].seen"),
])
def test_no_accepted_field_is_left_unread(change, code, needle) -> None:
    """契約收下的每一個欄位都有人讀：`fiscal_label` 不是指引的時候、`searched` 不是「沒揭露」的時候、`short_reason` 年數夠的時候，
    以前都是「欄名認得、內容沒人看」——和 `note` 同一種洞。"""
    spec = fx.case_spec()
    change(spec)
    refused(spec, code, needle)


def test_multiples_may_only_be_adjusted_conservatively() -> None:
    """使用者 2026-12-07 選「只能往保守調」：安全墊的倍數不得高過常態下緣、做滿的倍數不得高過常態上緣。"""
    spec = fx.case_spec("CASE.A")  # 常態 15–18 倍
    spec["floor"]["multiple"] = fx.assume(14, 16, "低谷倍數")
    refused(spec, "E-MULTIPLE", "floor.multiple", "下緣")
    spec = fx.case_spec("CASE.A")
    spec["ceiling"][0]["multiple"] = fx.assume(15, 19, "題材熱的時候給到 19 倍")
    refused(spec, "E-MULTIPLE", "ceiling[0].multiple", "上緣")
    spec = fx.case_spec("CASE.A")
    spec["floor"]["multiple"] = fx.assume(12, 15, "剛好碰到常態下緣")
    spec["ceiling"][0]["multiple"] = fx.assume(15, 18, "剛好等於常態區間")
    assert core.validate_spec(spec) == []
    del spec["floor"]["multiple"]  # 不寫＝用常態下緣
    view = card(spec=spec)
    assert view["lines"]["floor"]["detail"]["multiple"] == {"low": 15.0, "high": 15.0}
    assert view["lines"]["floor"]["detail"]["multiple_basis"] == "常態區間下緣"


def test_absence_needs_a_search_and_a_known_kind() -> None:
    """沒查過不算「沒有」也不算「缺席」；缺席的種類是封閉字彙。"""
    spec = fx.case_spec()
    spec["cash"]["restricted_cash"] = {"none": {"reason": "沒有"}}
    refused(spec, "E-ABSENT", "cash.restricted_cash", "searched")
    spec = fx.case_spec()
    spec["orders"]["backlog"] = {"absent": {"kind": "provider_missing", "searched": [], "reason": "沒揭露"}}
    refused(spec, "E-ABSENT", "orders.backlog")
    spec = fx.case_spec()
    spec["orders"]["backlog"] = {"absent": {"kind": "unknown", "searched": [{"doc": "library/raw/x.md", "where": "MD&A"}],
                                            "reason": "沒揭露"}}
    refused(spec, "E-ABSENT", "不在缺席的封閉字彙裡")
    spec = fx.case_spec()
    spec["orders"]["backlog"] = {"absent": {"kind": "provider_missing", "searched": [{"doc": "library/raw/x.md", "where": "MD&A"}]}}
    refused(spec, "E-SHAPE", "orders.backlog.absent.reason")
    assert set(ABSENCE_KINDS) >= {"provider_missing", "upstream_unavailable"}


def test_some_fields_cannot_be_declared_away() -> None:
    """帳上現金與基本股數不能是「查過、沒有」；逐年損益只收事實。"""
    spec = fx.case_spec()
    spec["cash"]["unrestricted_cash"] = fx.none("Balance Sheets", "沒有現金", doc="library/raw/x.md")
    refused(spec, "E-SHAPE", "cash.unrestricted_cash", "none")
    spec = fx.case_spec()
    spec["ownership"]["basic_shares"] = fx.none("Cover", "沒有股數", doc="library/raw/x.md")
    refused(spec, "E-SHAPE", "ownership.basic_shares")
    spec = fx.case_spec()
    spec["margin_history"]["years"][0]["net_income"] = fx.absent("provider_missing", "IS", "沒有", doc="library/raw/x.md")
    refused(spec, "E-SHAPE", "margin_history.years[0].net_income")


@pytest.mark.parametrize("change, code, needle", [
    (lambda s: s["cash"]["unrestricted_cash"].update(scale=1e5), "E-FACT", "cash.unrestricted_cash.scale"),
    (lambda s: s["cash"]["unrestricted_cash"].update(scale="million"), "E-FACT", "cash.unrestricted_cash.scale"),
    (lambda s: s["cash"]["unrestricted_cash"].update(text="$1,750"), "E-FACT", "cash.unrestricted_cash.text"),
    (lambda s: s["cash"]["unrestricted_cash"].update(text="1.75 billion"), "E-FACT", "cash.unrestricted_cash.text"),
    (lambda s: s["cash"]["unrestricted_cash"].update(text=1750), "E-FACT", "cash.unrestricted_cash.text"),
    (lambda s: s["cash"]["unrestricted_cash"].pop("source"), "E-FACT", "cash.unrestricted_cash.source"),
    (lambda s: s["cash"]["unrestricted_cash"]["source"].update(quote=" "), "E-FACT", "cash.unrestricted_cash.source"),
    (lambda s: s["cash"]["customer_deposits"].update(currency="EUR"), "E-CURRENCY", "cash.customer_deposits.currency"),
    (lambda s: s["cash"]["customer_deposits"].pop("currency"), "E-CURRENCY", "cash.customer_deposits.currency"),
    (lambda s: s["cash"]["customer_deposits"].update(period_end="2026-06-30"), "E-PERIOD", "cash.customer_deposits.period_end"),
    (lambda s: s["cash"]["customer_deposits"].update(text="(333)"), "E-FACT", "不該是負數"),
    (lambda s: s["ownership"]["basic_shares"].update(text="0"), "E-FACT", "要是正數"),
    (lambda s: s["ownership"]["basic_shares"].update(currency="USD"), "E-FACT", "不該有幣別"),
    (lambda s: s["orders"]["top_customer_share"].update(scale=1), "E-FACT", "比例要在 0 到 1 之間"),
    (lambda s: s.update(currency="usd"), "E-CURRENCY", "三個大寫字母"),
    (lambda s: s.update(schema_version="three_lines_spec/0"), "E-SHAPE", "schema_version"),
    (lambda s: s.update(balance_sheet_period_end="2026/09/30"), "E-SHAPE", "balance_sheet_period_end"),
    (lambda s: s.update(period_kind="monthly"), "E-SHAPE", "period_kind"),
    (lambda s: s.update(explain={"recon:cash": ""}), "E-SHAPE", "explain"),
    (lambda s: s.update(brief_id=7), "E-SHAPE", "brief_id"),
    (lambda s: s["track"].update(value="strong_buy"), "E-SHAPE", "track.value"),
    (lambda s: s["track"].pop("reason"), "E-SHAPE", "track.reason"),
    (lambda s: s["orders"]["cancellability"].update(value="probably_firm"), "E-SHAPE", "orders.cancellability.value"),
    (lambda s: s["orders"].update(cancellability={"value": "not_disclosed"}), "E-ABSENT", "orders.cancellability"),
    (lambda s: s["normal"]["multiple"].update(low=20, high=15), "E-RANGE", "normal.multiple"),
    (lambda s: s["normal"]["multiple"].update(low=0), "E-RANGE", "normal.multiple"),
    (lambda s: s["normal"]["multiple"].pop("reason"), "E-SHAPE", "normal.multiple.reason"),
    (lambda s: s["normal"]["net_margin"].update(low=20, high=22), "E-RANGE", "normal.net_margin"),
    (lambda s: s["floor"]["revenue"].update(scale=1e7), "E-RANGE", "floor.revenue.scale"),
    (lambda s: s["floor"].pop("scenario"), "E-SHAPE", "floor.scenario"),
    (lambda s: s.update(ceiling=[]), "E-SHAPE", "ceiling"),
    (lambda s: s["ceiling"].append(copy.deepcopy(s["ceiling"][0])), "E-SHAPE", "name 不得重複"),
    (lambda s: s["ceiling"][0].pop("requires"), "E-SHAPE", "ceiling[0].requires"),
    (lambda s: s["supply_clock"]["rivals"][0].pop("watch_id"), "E-WATCH", "supply_clock.rivals[0].watch_id"),
    (lambda s: s["supply_clock"]["own_qualification"].update(watch_id=" "), "E-WATCH", "supply_clock.own_qualification"),
    (lambda s: s["supply_clock"]["own_qualification"].update(date="2027Q4"), "E-SHAPE", "supply_clock.own_qualification.date"),
    (lambda s: s["supply_clock"].update(rivals=[]), "E-SHAPE", "supply_clock.rivals"),
    (lambda s: s["margin_history"]["years"].reverse(), "E-SHAPE", "由舊到新"),
    (lambda s: s["margin_history"]["years"][0]["revenue"].update(period_end="2021-06-30"), "E-PERIOD", "margin_history.years[0].revenue"),
])
def test_contract_refuses_malformed_inputs(change, code, needle) -> None:
    spec = fx.case_spec()
    change(spec)
    refused(spec, code, needle)


@pytest.mark.parametrize("bad", [None, [], "spec", 3])
def test_a_spec_that_is_not_an_object_is_a_finding_not_a_crash(bad) -> None:
    assert "E-SHAPE" in codes(bad)
    with pytest.raises(core.ThreeLinesInputError):
        core.compute_card(bad, fx.case_market())


def test_short_margin_history_needs_a_declared_reason() -> None:
    """逐年淨利率不到五年＝拿不到完整的一輪週期：要寫明查過哪裡、為什麼沒有更早的年度。"""
    spec = fx.case_spec()
    spec["margin_history"]["years"] = spec["margin_history"]["years"][-3:]
    refused(spec, "E-ABSENT", "只有 3 年", "short_reason")
    spec["margin_history"]["short_reason"] = fx.absent("insufficient_evidence", "10-K Item 6", "2024 才上市，沒有更早的年度",
                                                       doc="library/raw/case_a_10k.md")
    assert core.validate_spec(spec) == []
    del spec["margin_history"]["short_reason"]
    assert core.validate_spec(spec, min_margin_years=3) == []  # 下限是設定值（config/three_lines.json）
    assert "E-ABSENT" in codes(fx.case_spec()) or "E-ABSENT" in [
        finding.code for finding in core.validate_spec(fx.case_spec(), min_margin_years=6)]


def test_parse_number_reads_what_filings_print_and_nothing_else() -> None:
    assert core.parse_number("1,552,929") == 1_552_929
    assert core.parse_number("(12.3)") == -12.3
    assert core.parse_number("-7") == -7 and core.parse_number("−7") == -7
    assert core.parse_number(" 0.5 ") == 0.5
    assert core.parse_number("１２，３４５") == 12_345 and core.parse_number("（１２．３）") == -12.3  # 全形（日文、中文財報）
    # 台灣財報的抽字：括號和數字之間有空白（富喬 2023 年「本年度淨（損）利 ( 651,195 )」）——照原字收、是負數
    assert core.parse_number("( 651,195 )") == -651_195 and core.parse_number("（ 12.3 ）") == -12.3
    assert core.parse_number("( -5 )") == core.parse_number("(-5)") == -5  # 括號裡再帶負號：不負負得正
    # 瑞典年報的負號是 en dash（SIVE.ST 2020 年報「Profit/loss for the year –195,782 –75,661」）——是負數，也找得到原字
    assert core.parse_number("–195,782") == -195_782
    assert core.number_in_quote("–195,782", "Profit/loss for the year –195,782 –75,661")
    assert not core.bracketed_in_quote("–195,782", "Profit/loss for the year –195,782 –75,661")
    # 半邊括號（結案 R2 F3）：「( 55」原本讀成 +55——正負號讀不出來就拒收
    for bad in ("$5", "5%", "1.2bn", "about 5", "", "1,5 5", None, 5, "十二", "1e6", "1.2.3", "()", "( )", "( 1 2 )", "(1,5 5)",
                "( 55", "55 )", "(55", "55)", "（ 12.3", "12.3 ）"):
        with pytest.raises(core.ThreeLinesInputError):
            core.parse_number(bad)


def test_number_must_stand_whole_in_the_quote() -> None:
    assert core.number_in_quote("17.5", "revenue of 17.5 million")
    assert core.number_in_quote("1,552", "Cash | $ | 1,552 | 909")
    assert core.number_in_quote("(259)", "Net loss (259)")
    assert core.number_in_quote("12", "accounted for 12% of revenue")
    for text, quote in (("17.5", "revenue of 117.5 million"), ("17.5", "revenue of 17.52 million"), ("17.5", "revenue of 17.5.1"),
                        ("1,552", "Cash 1,552,929"), ("1,552", "Cash 21,552"), ("1,552", "Cash 1,552.5"), ("552", "Cash 1,552")):
        assert not core.number_in_quote(text, quote), (text, quote)
    assert not core.number_in_quote("", "anything")


LOSS_ROW = "8200 本年度淨（損）利 ( 651,195 ) ( 21 ) 31,523 1"  # 富喬 112 年度合併綜合損益表（112、111 年度兩欄）


def test_bracketed_number_is_copied_with_its_brackets() -> None:
    """括號是財報的負號。照原字抄（連括號、連裡面的空白）對得上引文與全文；只抄數字＝正負號反了。"""
    assert core.number_in_quote("( 651,195 )", LOSS_ROW) and core.number_in_quote("(651,195)", "Net loss (651,195)")
    assert core.number_in_document("( 651,195 )", LOSS_ROW, "合併綜合損益表\n" + LOSS_ROW + "\n9710 基 本")
    assert core.bracketed_in_quote("651,195", LOSS_ROW) and core.bracketed_in_quote("259", "Net loss (259)")
    assert core.bracketed_in_quote("651,195", "本年度淨（損）利 （651,195）")  # 全形括號
    assert not core.bracketed_in_quote("31,523", LOSS_ROW)       # 同一列裡沒被包住的另一個數
    assert not core.bracketed_in_quote("( 651,195 )", LOSS_ROW)  # 已經連括號抄了
    assert not core.bracketed_in_quote("12", "accounted for 12% (2025: 15%) of revenue")
    assert not core.bracketed_in_quote("15", "accounted for 12% (2025: 15%) of revenue")  # 括號裡還有別的字，不是負數寫法
    assert not core.bracketed_in_quote("15", "accounted for 12 (2025: 15)")           # 只有右邊貼著括號
    assert not core.bracketed_in_quote("259", "issued (259 thousand shares)")         # 只有左邊貼著括號
    assert not core.bracketed_in_quote("259", "Net loss (259) … restated 259")  # 有一次沒被包住：不替模稜兩可的引文下判斷
    assert not core.bracketed_in_quote("", LOSS_ROW) and not core.bracketed_in_quote("651,195", None)
    # 括號裡夾幣別符號（環宇 2025 年度損益表 2024 欄）：只抄數字照樣要擋；連括號抄要對得上引文與全文；沒被包住的 $ 17,469 不動
    usd_row = "8610 母公司業主    $ 17,469   1  ( $ 236,986 ) ( 14 )"
    assert core.bracketed_in_quote("236,986", usd_row) and not core.bracketed_in_quote("17,469", usd_row)
    assert core.number_in_quote("( 236,986 )", usd_row) and core.number_in_quote("17,469", usd_row)
    assert core.number_in_document("( 236,986 )", usd_row, "綜合損益表\n" + usd_row + "\n9750 基本每股盈餘")
    assert not core.bracketed_in_quote("999", LOSS_ROW)  # 引文裡根本沒有這個數：那是另一條規則的事，這裡不說它被包住


def test_a_loss_year_cannot_be_entered_as_a_profit() -> None:
    """2026-12-08 富喬：2023 年虧損 651,195 仟元。修之前唯一收得進去的寫法是不帶括號的正數。"""
    spec = fx.case_spec()
    year = spec["margin_history"]["years"][1]
    year["net_income"]["source"]["quote"] = LOSS_ROW
    year["net_income"]["text"] = "651,195"
    refused(spec, "E-FACT", "margin_history.years[1].net_income.text", "括號")
    for half in ("( 651,195", "651,195 )"):  # 只抄半邊括號：引文與全文都對得上，原本讀成正數（結案 R2 F3）
        year["net_income"]["text"] = half
        refused(spec, "E-FACT", "margin_history.years[1].net_income.text", "括號要成對")
    year["net_income"]["text"] = "( 651,195 )"
    assert core.validate_spec(spec) == []
    parsed = {entry["path"]: entry for entry in core.spec_inputs(spec)}
    assert parsed["margin_history.years[1].net_income"]["value"] == -651_195 * 1e6
    year["net_income"]["text"] = "31,523"  # 同一列的另一欄（上一年度是獲利）照收
    assert core.validate_spec(spec) == []
    # 只擋金額：股數、比例的括號不是負號（「（585,514 仟股）」這種寫法照收）
    shares = spec["ownership"]["basic_shares"]
    shares["source"]["quote"] = f"Shares of common stock outstanding ({shares['text']})"
    assert core.validate_spec(spec) == []


def test_number_must_stand_whole_in_the_document_with_its_label() -> None:
    """差一千倍的那種錯：引文把 1,552,929 抄短成 1,552——拿掉空白的全文照樣「含有」它，所以要連邊界一起比。"""
    document = "Balance Sheets\n| Cash and cash equivalents | $ | 1,552,929 | $ | 909,224 |\n| Total debt | 4,350 |\nRevenues 3,317"
    assert core.number_in_document("1,552,929", "Cash and cash equivalents | $ | 1,552,929", document)
    assert core.number_in_document("1,552,929", "Cash and cash   equivalents|$|1,552,929", document)  # 空白的差異不算
    assert core.number_in_document("909,224", "Cash and cash equivalents | $ | 1,552,929 | $ | 909,224", document)
    assert core.number_in_document("１,５５２,９２９", "Cash and cash equivalents | $ | 1,552,929", document)  # 全形數字
    # 抄短、抄長、少一位、多一位：全部對不上
    assert not core.number_in_document("1,552", "Cash and cash equivalents | $ | 1,552", document)
    assert not core.number_in_document("552,929", "Cash and cash equivalents | $ | 552,929", document)
    assert not core.number_in_document("1,552,92", "Cash and cash equivalents | $ | 1,552,92", document)
    assert not core.number_in_document("909", "Cash and cash equivalents | $ | 1,552,929 | $ | 909", document)
    # 列名和數字要在同一段：刪節號隔開就不算（列名在第一頁、數字在第九頁也會「各自找得到」）
    assert not core.number_in_document("4,350", "Cash and cash equivalents … 4,350", document)
    assert not core.number_in_document("4,350", "Cash and cash equivalents ... | 4,350 |", document)
    assert core.number_in_document("4,350", "Balance Sheets … Total debt | 4,350", document)
    # 只抄一格數字、沒有列名：指不出是哪一列
    assert not core.number_in_document("4,350", "| 4,350 |", document)
    assert not core.number_in_document("3,317", "s 3,317", document)
    # 列名不在原文裡
    assert not core.number_in_document("4,350", "Total borrowings | 4,350", document)
    assert core.number_in_document("3,317", "Revenues 3,317", document)
    # 全形字一個字就是一個詞：韓文年報的「매출액」（三個音節）、中文的「營收」指得出是哪一列（2026-12-10 GIGAVIS 原本被擋）；
    # 只抄一個字＋數字照樣擋，英文仍照字母數算
    cjk = "요약 재무정보\n매출액 52,434,995,936 26,133,336,219\n營收 1,234\n計 5,678\nNet 9,012"
    assert core.number_in_document("26,133,336,219", "매출액 52,434,995,936 26,133,336,219", cjk)
    assert core.number_in_document("1,234", "營收 1,234", cjk)
    assert not core.number_in_document("5,678", "計 5,678", cjk)
    assert not core.number_in_document("9,012", "Net 9,012", cjk)


def test_unit_word_right_after_the_number_gives_its_scale() -> None:
    """引文自己寫了單位的地方，倍率不必問第二個來源。只認緊跟在數字後面、不會認錯的寫法；認不得就是「沒有佐證」，不猜。"""
    for text, quote, scale in (
            ("583", "restricted cash of $583 million", 1e6), ("1.5", "revenue of $1.5 billion to $1.6 billion", 1e9),
            ("36.4", "36.4 Million shares outstanding", 1e6), ("293.5", "RPO of 293.5 mn", 1e6), ("7", "about 7 thousand units", 1e3),
            ("1,750", "現金及約當現金 1,750 千元", 1e3), ("3.5", "合約負債 3.5 億元", 1e8), ("12", "預收款 12 百萬元", 1e6),
            ("3", "庫藏股 3 萬股", 1e4), ("1,234", "売上高 1,234百万円", 1e6), ("2", "借款 2 十億元", 1e9), ("５８３", "$583 million", 1e6)):
        assert core.unit_word_scale(text, quote) == scale, (text, quote)
    for text, quote in (
            ("1,552,929", "Cash and cash equivalents $ 1,552,929 $ 909,224"),  # 表格：單位在表頭，不在數字後面
            ("333", "$333M of contract liabilities"),                          # 單一字母不收（M 也可能是千）
            ("5", "5 千萬元"), ("2", "2 兆元"),                                  # 組得出來、但不在允許的倍率裡
            ("196,958,669", "196,958,669 shares of common stock"),             # 後面的字不是單位
            ("12", "12% of revenue"), ("583", "(in millions) 583"),
            ("583", "$583 million, compared with $583 thousand"),              # 同一個數出現兩次、單位不同：不採信
            ("583", "$1,583 million"), ("", "$583 million"), (None, "$583 million"), ("583", None)):
        assert core.unit_word_scale(text, quote) is None, (text, quote)


def test_scale_must_agree_with_the_unit_word_in_the_quote() -> None:
    """「$583 million」配 scale 1e3＝差一千倍：字都是對的，引文核對會過；這是唯一不必問 Engine C 就抓得到的地方。"""
    spec = fx.case_spec()
    fact = spec["cash"]["restricted_cash"] = fx.fact("583", 1e6, label="Restricted cash", doc="library/raw/case_a_10q.md")
    fact["source"]["quote"] = "restricted cash of $583 million"
    assert core.validate_spec(spec) == []
    assert next(e for e in core.spec_inputs(spec) if e["path"] == "cash.restricted_cash")["unit_word_scale"] == 1e6
    assert all("unit_word_scale" not in e for e in core.spec_inputs(fx.case_spec()))  # 夾具的引文是表格列，沒有單位字
    fact["scale"] = 1e3
    refused(spec, "E-SCALE", "cash.restricted_cash.scale", "×1,000,000", "scale 卻填 1,000")
    shares = spec["ownership"]["basic_shares"]
    fact["scale"], shares["text"], shares["scale"] = 1e6, "196.9", 1e3
    shares["source"]["quote"] = "196.9 million shares of common stock outstanding"
    refused(spec, "E-SCALE", "ownership.basic_shares.scale")  # 股數也核
    share = spec["orders"]["top_customer_share"]
    share["source"]["quote"], shares["scale"] = "largest customer accounted for 12 thousand basis points", 1e6
    assert core.validate_spec(spec) == []  # 比例不看單位字（百分比的 scale 是 0.01）


# ---------------------------------------------------------------------------
# 幾格相加（sum）：財報把一個數拆成幾列時，每一列各抄原字，加總由程式做
# ---------------------------------------------------------------------------

BALANCE = "library/raw/case_a_10q.md"


def loans(*texts: str, scale: float = 1e6, doc: str = BALANCE) -> dict:
    labels = ("Short-term borrowings", "Current portion of long-term debt", "Long-term debt", "Convertible notes")
    return {"sum": [fx.fact(text, scale, label=labels[index], doc=doc) for index, text in enumerate(texts)]}


def entry_of(spec: dict, path: str) -> dict:
    return next(entry for entry in core.spec_inputs(spec) if entry["path"] == path)


def test_sum_adds_the_parts_and_each_part_is_a_fact_of_its_own() -> None:
    """有息負債在財報上是三列：三列各附出處、各自照單格事實的規則核，合計由程式加——不收人心算的合計。"""
    spec = fx.case_spec()
    spec["cash"]["interest_bearing_debt"] = loans("3,000", "350", "1,000")  # 合計 4,350：和夾具原本的那一個數一樣
    assert core.validate_spec(spec) == []
    total = entry_of(spec, "cash.interest_bearing_debt")
    paths = [f"cash.interest_bearing_debt.sum[{index}]" for index in range(3)]
    assert total["form"] == "fact" and total["value"] == 4350e6 and total["parts"] == paths
    assert total["period_end"] == fx.BS_END and total["currency"] == "USD" and "source" not in total
    order = [entry["path"] for entry in core.spec_inputs(spec)]
    assert order[order.index("cash.interest_bearing_debt"):][:4] == ["cash.interest_bearing_debt", *paths]  # 合計在前、組成在後
    for path, value in zip(paths, (3000e6, 350e6, 1000e6)):
        part = entry_of(spec, path)
        assert part["form"] == "fact" and part["value"] == value and part["part_of"] == "cash.interest_bearing_debt"
        assert part["source"]["doc"] == BALANCE and part["period_end"] == fx.BS_END
    summed, single = card(spec=spec), card()
    assert summed["lines"] == single["lines"] and summed["basis"]["own_net_cash"]["value"] == single["basis"]["own_net_cash"]["value"]
    assert summed["traps"]["cash"]["interest_bearing_debt"] == {**single["traps"]["cash"]["interest_bearing_debt"], "summed": 3}
    text = core.render_card(summed)
    assert "有息負債 43.50億 USD（3 格相加）" in text and "格相加）" not in core.render_card(single)
    assert "事實 21 格（附逐字出處）" in text  # 19 格裡的 1 格換成 3 格；合計本身不另算一格


def test_sum_needs_two_or_more_parts_and_only_facts() -> None:
    for bad in ([], [fx.fact("4,350", 1e6, label="Total debt", doc=BALANCE)], "4,350", {"a": 1}, None):
        spec = fx.case_spec()
        spec["cash"]["interest_bearing_debt"] = {"sum": bad}
        refused(spec, "E-FACT", "cash.interest_bearing_debt.sum", "兩格以上")
        assert entry_of(spec, "cash.interest_bearing_debt")["value"] is None
    spec = fx.case_spec()
    spec["cash"]["interest_bearing_debt"] = loans("3,000", "350")
    spec["cash"]["interest_bearing_debt"]["sum"].append(fx.none("Note 8", "沒有可轉債", doc=BALANCE))
    refused(spec, "E-SHAPE", "cash.interest_bearing_debt.sum[2]", "不能宣告 none")
    assert codes(spec) == ["E-SHAPE"]  # 只報這一條——不因為那一格沒有期末日再多報一條「期末日不一樣」
    assert entry_of(spec, "cash.interest_bearing_debt")["value"] is None  # 有一格不成立＝合計沒有值，不拿剩下的湊
    spec["cash"]["interest_bearing_debt"]["sum"][2] = fx.absent("provider_missing", "Note 8", "沒揭露", doc=BALANCE)
    refused(spec, "E-SHAPE", "cash.interest_bearing_debt.sum[2]", "不能宣告 absent")
    assert entry_of(spec, "cash.interest_bearing_debt")["value"] is None
    spec["cash"]["interest_bearing_debt"]["sum"][2] = "待查"
    refused(spec, "E-SHAPE", "cash.interest_bearing_debt.sum[2]")
    assert codes(spec) == ["E-SHAPE"] and entry_of(spec, "cash.interest_bearing_debt")["value"] is None
    spec["cash"]["interest_bearing_debt"]["sum"][2] = loans("600", "400")
    refused(spec, "E-SHAPE", "cash.interest_bearing_debt.sum[2]", "sum 裡不能再放 sum")
    spec["cash"]["interest_bearing_debt"] = {**loans("3,000", "1,350"), "total": "4,350"}
    refused(spec, "E-SHAPE", "cash.interest_bearing_debt.total", "不認得的欄位")
    spec["cash"]["interest_bearing_debt"] = {**loans("3,000", "1,350"), "note": {"why": "x"}}
    refused(spec, "E-SHAPE", "cash.interest_bearing_debt.note", "只收一句話")
    spec["cash"]["interest_bearing_debt"] = {**loans("3,000", "1,350"), "note": "短期借款與長期借款各一列"}
    assert core.validate_spec(spec) == []


def test_sum_parts_follow_every_rule_of_a_single_fact() -> None:
    """相加不是後門：每一格的倍率、單位字、幣別、期末日、正負號，都照單格事實的規則。"""
    spec = fx.case_spec()
    debt = spec["cash"]["interest_bearing_debt"] = loans("3,000", "350", "1,000")
    debt["sum"][1]["scale"] = 1e5
    refused(spec, "E-FACT", "cash.interest_bearing_debt.sum[1].scale")
    debt["sum"][1]["scale"] = 1e6
    debt["sum"][1]["source"]["quote"] = "Current portion of long-term debt of $350 thousand"
    refused(spec, "E-SCALE", "cash.interest_bearing_debt.sum[1].scale", "×1,000")
    debt["sum"][1]["source"]["quote"] = "Current portion of long-term debt of $350 million"
    assert core.validate_spec(spec) == [] and entry_of(spec, "cash.interest_bearing_debt.sum[1]")["unit_word_scale"] == 1e6
    debt["sum"][2]["currency"] = "CNY"
    refused(spec, "E-CURRENCY", "cash.interest_bearing_debt.sum[2].currency")
    debt["sum"][2]["currency"] = "USD"
    debt["sum"][2]["period_end"] = "2026-06-30"  # 現金那一塊的每一格都要是資產負債表日
    refused(spec, "E-PERIOD", "cash.interest_bearing_debt.sum[2].period_end")
    debt["sum"][2]["period_end"] = fx.BS_END
    debt["sum"][0]["text"] = "(3,000)"
    refused(spec, "E-FACT", "cash.interest_bearing_debt.sum[0]", "不該是負數")
    debt["sum"][0]["text"] = "3,000"
    debt["sum"][0]["source"] = {"doc": BALANCE}
    refused(spec, "E-FACT", "cash.interest_bearing_debt.sum[0].source")
    assert entry_of(spec, "cash.interest_bearing_debt")["value"] == 4350e6  # 值算得出來；擋下它的是那一格沒有引文


def test_sum_refuses_mixed_periods_and_a_row_copied_twice() -> None:
    spec = fx.case_spec()
    annual = "library/raw/case_a_10k.md"
    backlog = spec["orders"]["backlog"] = {"sum": [
        fx.fact("1,700", 1e6, label="Backlog, Datacenter", doc=annual, period_end="2026-06-30"),
        fx.fact("1,000", 1e6, label="Backlog, Industrial", doc=annual, period_end="2026-06-30")]}
    assert core.validate_spec(spec) == [] and entry_of(spec, "orders.backlog")["value"] == 2700e6
    assert entry_of(spec, "orders.backlog")["period_end"] == "2026-06-30"
    backlog["sum"][1]["period_end"] = "2026-03-31"  # 在手訂單這一格沒有「整塊的期末日」可以對：各格之間自己要一樣
    refused(spec, "E-PERIOD", "orders.backlog.sum", "2026-03-31、2026-06-30", "不同期的數不相加")
    assert entry_of(spec, "orders.backlog")["value"] is None
    backlog["sum"][1] = copy.deepcopy(backlog["sum"][0])
    refused(spec, "E-FACT", "orders.backlog.sum", "同一列抄了兩次", "第 1 格與第 2 格")
    assert entry_of(spec, "orders.backlog")["value"] is None
    # 同一列多抄幾個字、少抄幾個字、換大小寫與空白，還是同一列（R2：只比「三樣完全一樣」的話，引文多一個字就過）
    for again in ("Backlog, Datacenter 1,700 Total", "Datacenter 1,700", "BACKLOG,  datacenter 1,700"):
        backlog["sum"][1]["source"]["quote"] = again
        refused(spec, "E-FACT", "orders.backlog.sum", "同一列抄了兩次")
        assert codes(spec) == ["E-FACT"] and entry_of(spec, "orders.backlog")["value"] is None
    backlog["sum"][1]["text"] = "1,700.0"  # 寫法不同、同一個數：照樣是同一列
    backlog["sum"][1]["source"]["quote"] = "Backlog, Datacenter 1,700.0"
    backlog["sum"][0]["source"]["quote"] = "Backlog, Datacenter 1,700.0 million"
    refused(spec, "E-FACT", "orders.backlog.sum", "同一列抄了兩次")
    backlog["sum"][0]["source"]["quote"] = "Backlog, Datacenter 1,700"
    backlog["sum"][1]["text"] = "1,700"
    backlog["sum"][1]["source"]["quote"] = "Backlog, Industrial 1,700"  # 同一個數、不同的列：是兩列
    assert core.validate_spec(spec) == [] and entry_of(spec, "orders.backlog")["value"] == 3400e6
    backlog["sum"][1]["source"] = {"doc": "library/raw/case_a_8k.md", "quote": "Backlog, Datacenter 1,700"}
    assert core.validate_spec(spec) == []  # 另一份檔的同一句：機械上分不出是不是同一筆——不擋，靠對帳的總額與讀卡的人
    spec["orders"]["backlog"] = {"sum": [
        fx.fact("900", 1e6, label="Backlog, Datacenter", doc=annual, period_end="2026-06-30"),
        fx.fact("800", 1e6, label="Backlog, Industrial", doc=annual, period_end="2026-06-30"),
        fx.fact("800", 1e6, label="Industrial", doc=annual, period_end="2026-06-30")]}
    refused(spec, "E-FACT", "orders.backlog.sum", "第 2 格與第 3 格")  # 指得出是哪兩格
    assert codes(spec) == ["E-FACT"] and "第 1 格" not in messages(spec)
    # 寧可錯擋：兩列同額、列名一個是另一個的結尾——擋下，訊息說怎麼過（各自多抄一點、抄到互不包含）
    spec["orders"]["backlog"] = {"sum": [
        fx.fact("500", 1e6, label="Loans", doc=annual, period_end="2026-06-30"),
        fx.fact("500", 1e6, label="Other loans", doc=annual, period_end="2026-06-30")]}
    refused(spec, "E-FACT", "orders.backlog.sum", "同一列抄了兩次", "抄到互不包含")
    for part, quote in zip(spec["orders"]["backlog"]["sum"], ("Loans 500 480", "Other loans 500 300")):
        part["source"]["quote"] = quote
    assert core.validate_spec(spec) == [] and entry_of(spec, "orders.backlog")["value"] == 1000e6
    prose = "short-term borrowings of $66.8 million and long-term loans of $15.5 million"  # 同一句話裡的兩個數：是兩格
    spec = fx.case_spec()
    spec["cash"]["interest_bearing_debt"] = {"sum": [
        fx.fact(text, 1e6, label="-", doc=BALANCE) | {"source": {"doc": BALANCE, "quote": prose}} for text in ("66.8", "15.5")]}
    assert core.validate_spec(spec) == [] and entry_of(spec, "cash.interest_bearing_debt")["value"] == pytest.approx(82.3e6)


def test_sum_is_only_taken_where_statements_really_split_a_number() -> None:
    """收 sum 的格子是封閉的一張表；股數與比例也能相加，其餘（歸屬比例、最大客戶、指引、逐年損益）財報上本來就是一個數。"""
    spec = fx.case_spec()
    annual = "library/raw/case_a_10k.md"
    spec["ownership"]["dilutive_shares"] = {"sum": [
        fx.fact("497", 1e3, label="Common stock options", doc=BALANCE, currency=None, period_end=None),
        fx.fact("1,750", 1e3, label="Restricted stock awards", doc=BALANCE, currency=None, period_end=None)]}
    spec["orders"]["top3_customer_share"] = {"sum": [
        fx.fact(text, 0.01, label=f"customer {index} accounted for percent of revenue", doc=annual, currency=None, period_end=None)
        for index, text in enumerate(("26", "14", "11"))]}
    assert core.validate_spec(spec) == []
    assert entry_of(spec, "ownership.dilutive_shares")["value"] == 2_247_000
    assert entry_of(spec, "ownership.dilutive_shares")["currency"] is None
    assert entry_of(spec, "orders.top3_customer_share")["value"] == pytest.approx(0.51)
    out = card(spec=spec)
    assert out["basis"]["diluted_shares"]["value"] == fx.case_shares("CASE.A") + 2_247_000
    assert "前三大占比 51.0%（3 格相加）" in core.render_card(out) and "稀釋股數 224.70萬 股（2 格相加）" in core.render_card(out)
    spec["orders"]["top3_customer_share"]["sum"][0]["text"] = "86"
    refused(spec, "E-FACT", "orders.top3_customer_share.sum", "比例加起來要在 0 到 1 之間")

    assert set(core.SUMMABLE) < set(TRAP_FIELDS) and len(core.SUMMABLE) == 9
    two = {"sum": [fx.fact("10", 0.01, label="first", doc=annual, currency=None, period_end=None),
                   fx.fact("12", 0.01, label="second", doc=annual, currency=None, period_end=None)]}
    for block, name in (("ownership", "attributable_share"), ("orders", "top_customer_share")):
        spec = fx.case_spec()
        spec[block][name] = copy.deepcopy(two)
        refused(spec, "E-SHAPE", f"{block}.{name}", "這一格不收 sum")
    spec = fx.case_spec("CASE.B")
    spec["guidance"] = {"sum": [spec["guidance"], spec["guidance"]], "fiscal_label": "FY2027"}
    refused(spec, "E-SHAPE", "guidance", "這一格不收 sum")
    spec = fx.case_spec()
    year = spec["margin_history"]["years"][0]
    year["revenue"] = {"sum": [year["revenue"], year["net_income"]]}
    refused(spec, "E-SHAPE", "margin_history.years[0].revenue", "這一格不收 sum")


# ---------------------------------------------------------------------------
# 算術：重現手工卡
# ---------------------------------------------------------------------------

def by_hand(name: str) -> dict:
    """同一組輸入，照卡上印的算式用最笨的寫法再算一次（不經計算核）。"""
    case = fx._CASES[name]
    million = 1_000_000
    cap = case["price"] * fx.case_shares(name)
    net_cash = (core.parse_number(case["cash"]) - core.parse_number(case["deposits"])
                - (core.parse_number(case["debt"]) if case["debt"] else 0.0)) * million
    credit = max(net_cash, 0.0)
    base = cap - credit
    floor, normal = case["floor"], case["normal"]
    asked = (base / normal["multiple"][1], base / normal["multiple"][0])
    return {
        "cap": cap, "net_cash": net_cash, "credit": credit, "base": base, "asked": asked,
        "floor": tuple((floor["revenue"][i] * fx.YI * floor["margin"][i] * floor["multiple"][i] + credit) / cap for i in (0, 1)),
        "by_consensus": tuple(value / case["consensus"]["margin"] for value in asked),
        "by_normal": (asked[0] / normal["margin"][1], asked[1] / normal["margin"][0]),
        "ceiling": [tuple((revenue[i] * fx.YI * margin[i] * normal["multiple"][i] + credit) / cap for i in (0, 1))
                    for _label, revenue, margin in case["ceiling"]],
    }


@pytest.mark.parametrize("name", CASES)
def test_three_lines_follow_the_printed_formulas(name) -> None:
    view, want = card(name), by_hand(name)
    basis, lines = view["basis"], view["lines"]
    assert basis["diluted_market_cap"]["value"] == pytest.approx(want["cap"])
    assert basis["own_net_cash"]["value"] == pytest.approx(want["net_cash"])
    assert basis["cash_credit"]["value"] == pytest.approx(want["credit"])
    assert basis["paid_base"]["value"] == pytest.approx(want["base"])
    assert tuple(lines["floor"]["value"].values()) == pytest.approx(want["floor"])
    paid = lines["paid_for"]
    assert tuple(paid["asked_net_income"]["value"].values()) == pytest.approx(want["asked"])
    assert tuple(paid["asked_revenue_consensus_margin"]["value"].values()) == pytest.approx(want["by_consensus"])
    assert tuple(paid["asked_revenue_normal_margin"]["value"].values()) == pytest.approx(want["by_normal"])
    assert [tuple(row["ratio"]["value"].values()) for row in lines["ceiling"]] == [pytest.approx(pair) for pair in want["ceiling"]]
    assert paid["asked_revenue_consensus_margin"]["detail"]["consensus_net_margin"] == pytest.approx(
        fx._CASES[name]["consensus"]["margin"])


def rounded(span: dict, digits: int, unit: float = 1.0) -> tuple[float, float]:
    return round(span["low"] / unit, digits), round(span["high"] / unit, digits)


#: 手工卡和引擎對不上的兩處——**不調假設去湊**（plan Step 9B.3）；差在哪寫在這裡。
HAND_GAPS = {
    ("CASE.B", "paid_revenue_consensus"): "手工卡把出價 15.95 億先捨成 15.9 億再除：15.9÷22÷0.24＝3.01、15.9÷18÷0.24＝3.68；引擎不先捨入",
    ("CASE.C", "floor_high"): "手工卡印 0.51，但照它自己寫的 12.5 億 × 15% × 14 倍＋2.82 億現金只到 0.47；要 15.25 倍才到 0.51——"
                              "那已經高過常態下緣 14 倍，契約不收（倍數只能往保守調）",
}


@pytest.mark.parametrize("name", CASES)
def test_floor_and_paid_for_reproduce_the_hand_cards(name) -> None:
    """plan Step 9B.2 第 4 點：四張手工卡的「安全墊」「現價已結帳」兩行，引擎用同一組假設算得出同樣的數。"""
    hand, lines = fx.HAND[name], card(name)["lines"]
    floor = rounded(lines["floor"]["value"], 2)
    paid = rounded(lines["paid_for"]["asked_revenue_consensus_margin"]["value"], hand["digits"], fx.YI)
    if (name, "floor_high") in HAND_GAPS:
        assert floor[0] == hand["floor"][0] and floor == (0.40, 0.47)
        case = fx._CASES[name]
        credit = (core.parse_number(case["cash"]) - core.parse_number(case["deposits"])) * 1_000_000
        needed = (hand["floor"][1] * case["market_cap"] * fx.YI - credit) / (12.5 * fx.YI * 0.15)
        assert needed == pytest.approx(15.25, abs=0.01) and needed > case["normal"]["multiple"][0]
    else:
        assert floor == hand["floor"]
    if (name, "paid_revenue_consensus") in HAND_GAPS:
        assert paid == (3.02, 3.69)
        assert (round(15.9 / 22 / 0.24, 2), round(15.9 / 18 / 0.24, 2)) == hand["paid_revenue_consensus"]
    else:
        assert paid == hand["paid_revenue_consensus"]
    if "paid_revenue_normal" in hand:
        assert rounded(lines["paid_for"]["asked_revenue_normal_margin"]["value"], 1, fx.YI) == hand["paid_revenue_normal"]


def test_compute_is_deterministic_and_leaves_the_spec_alone() -> None:
    spec, market = fx.case_spec("CASE.D"), fx.case_market("CASE.D")
    before = copy.deepcopy(spec)
    first, second = core.compute_card(spec, market), core.compute_card(spec, market)
    assert first == second and spec == before
    assert json.loads(json.dumps(first)) == first  # 整張卡是純 JSON（9C 直接存成 artifact）


def test_versus_lines_compare_the_asked_revenue_with_each_reference() -> None:
    """現價要求的營收 ÷ 參考營收（共識、指引、做滿）——比例照樣是區間，分母大的那頭配分子小的那頭。"""
    view = card("CASE.B")
    paid = view["lines"]["paid_for"]
    by_normal = paid["asked_revenue_normal_margin"]["value"]
    versus = {row["reference"]: row for row in paid["versus"]}
    assert list(versus) == ["consensus_revenue", "guidance", "ceiling:新機台放量"]
    assert versus["consensus_revenue"]["normal_margin"]["value"] == pytest.approx(
        {"low": by_normal["low"] / 2.30e8, "high": by_normal["high"] / 2.30e8})
    assert versus["guidance"]["reference_value"] == {"low": 150e6, "high": 150e6, "currency": "USD"}
    assert versus["ceiling:新機台放量"]["normal_margin"]["value"] == pytest.approx(
        {"low": by_normal["low"] / 7.0e8, "high": by_normal["high"] / 5.0e8})
    assert "公司指引（FY2027）" in versus["guidance"]["label"]
    assert [row["reference"] for row in card("CASE.A")["lines"]["paid_for"]["versus"]] == ["consensus_revenue", "ceiling:長約滿載"]


# ---------------------------------------------------------------------------
# 輸出鐵則 a–d（plan §0 第 2 條）
# ---------------------------------------------------------------------------

#: 判定、分數、名次、每股價位、「值多少」——卡的任何一層都不得有這種欄名（警示旗 `flags` 是 plan 明定的兩面旗，不在此列）。
BANNED_KEY_WORDS = ("score", "rank", "odds", "verdict", "signal", "rating", "upside", "downside", "cheap", "expensive", "target",
                    "fair", "worth", "per_share", "intrinsic", "midpoint", "expected")


@pytest.mark.parametrize("name", CASES)
def test_iron_rule_a_no_per_share_or_worth_amounts(name) -> None:
    """鐵則 a：除了觀測到的現價，沒有每股價位、沒有「值多少」的金額——安全墊與天花板只講「約現價的幾倍」。"""
    view = card(name)
    lines, price = view["lines"], view["price"]["value"]
    assert lines["floor"]["unit"] == core.UNIT_RATIO
    assert all(row["ratio"]["unit"] == core.UNIT_RATIO for row in lines["ceiling"])
    money = {key for key, one in lines["paid_for"].items() if isinstance(one, dict) and one.get("unit") == core.UNIT_MONEY}
    assert money == {"asked_net_income", "asked_revenue_normal_margin", "asked_revenue_consensus_margin"}  # 都是營業量
    assert [key for key in keys(view) for word in BANNED_KEY_WORDS if word in key.lower()] == []
    cap = view["basis"]["diluted_market_cap"]["value"]
    ratios = [lines["floor"]["value"]] + [row["ratio"]["value"] for row in lines["ceiling"]]
    forbidden = [ratio[end] * scale for ratio in ratios for end in ("low", "high") for scale in (price, cap)]
    seen = numbers(view)
    for amount in forbidden:  # 「幾倍」沒有被乘回成每股價位、也沒有被乘回成「值多少」
        assert not any(value == pytest.approx(amount, rel=1e-9) for value in seen), amount
    assert sum(1 for value in seen if value == pytest.approx(price)) == 1  # 每股的數只有現價自己


@pytest.mark.parametrize("name", CASES)
def test_iron_rule_b_lines_side_by_side_never_divided(name) -> None:
    """鐵則 b：三條線並排、不相除——卡上沒有任何一個數是「天花板 ÷ 安全墊」或「上檔 ÷ 下檔」。"""
    view = card(name)
    floor = view["lines"]["floor"]["value"]
    seen = numbers(view)
    for row in view["lines"]["ceiling"]:
        top = row["ratio"]["value"]
        combined = [top[a] / floor[b] for a in ("low", "high") for b in ("low", "high")]
        combined += [(top[a] - 1) / (1 - floor[b]) for a in ("low", "high") for b in ("low", "high")]
        for value in combined:
            assert not any(found == pytest.approx(value, rel=1e-9) for found in seen), value
    assert set(view["lines"]) == {"floor", "paid_for", "ceiling"}
    assert set(view) == {"ticker", "brief_id", "price", "track", "caveats", "basis", "lines", "flags", "traps", "inputs"}


def test_iron_rule_c_card_says_what_it_is_not_and_track_is_only_a_label() -> None:
    """鐵則 c：卡先印「不是什麼」；軌別是宣告＋理由，不進任何計算。"""
    assert len(core.CARD_THIS_IS_NOT) >= 3 and any("不是目標價" in note for note in core.CARD_THIS_IS_NOT)
    text = core.render_card(card("CASE.A"))
    head, body = text.split("口徑（", 1)
    assert all(note in head for note in core.CARD_THIS_IS_NOT) and "① 安全墊" in body
    views = []
    for track in core.TRACKS:
        spec = fx.case_spec("CASE.A")
        spec["track"] = {"value": track, "reason": "換個軌別看看"}
        views.append(card(spec=spec))
        assert views[-1]["track"] == {"value": track, "label": core.TRACKS[track], "reason": "換個軌別看看"}
    assert all(view["lines"] == views[0]["lines"] and view["flags"] == views[0]["flags"] for view in views)


@pytest.mark.parametrize("name", CASES)
def test_iron_rule_d_everything_is_a_range_and_no_midpoint_is_taken(name) -> None:
    """鐵則 d：三條線全部是區間；程式不取中點、不取平均。"""
    view = card(name)
    lines = view["lines"]
    spans = [lines["floor"]["value"], *[row["ratio"]["value"] for row in lines["ceiling"]],
             *[lines["paid_for"][key]["value"] for key in ("asked_net_income", "asked_revenue_normal_margin",
                                                             "asked_revenue_consensus_margin")]]
    spans += [row[leg]["value"] for row in lines["paid_for"]["versus"] for leg in ("normal_margin", "consensus_margin")]
    seen = numbers(view)
    # 每個案例至少要有一條真的區間——全部收成同一個數時，下面「不取中點」那一句會空過（結案 R2 F5）
    assert any(span["low"] < span["high"] for span in spans), name
    for span in spans:
        assert set(span) == {"low", "high"} and span["low"] <= span["high"]
        if span["low"] < span["high"]:
            middle = (span["low"] + span["high"]) / 2
            assert not any(found == pytest.approx(middle, rel=1e-9) for found in seen), span


# ---------------------------------------------------------------------------
# 缺席怎麼算：不補 0、也不讓缺席幫卡片加分
# ---------------------------------------------------------------------------

DOC = "library/raw/case_d_10q.md"


def test_unknown_subtractive_item_means_no_cash_is_counted() -> None:
    """客戶預收款查不到 → 自有淨現金算不出來 → 三條線一律不計現金（缺席不是 0，否則缺席反而讓安全墊變高）。"""
    full = card("CASE.D")
    spec = fx.case_spec("CASE.D")
    spec["cash"]["customer_deposits"] = fx.absent("provider_missing", "Balance Sheets", "合約負債沒有單獨列示", doc=DOC)
    view = card("CASE.D", spec=spec)
    basis = view["basis"]
    assert basis["own_net_cash"]["absence_kind"] == "upstream_unavailable" and basis["own_net_cash"]["value"] is None
    assert basis["cash_credit"]["value"] == 0.0 and basis["paid_base"]["value"] == basis["diluted_market_cap"]["value"]
    assert any("客戶預收款查不到" in note and "不計現金" in note for note in view["caveats"])
    assert view["lines"]["floor"]["value"]["high"] < full["lines"]["floor"]["value"]["high"]
    as_zero = fx.case_spec("CASE.D")
    as_zero["cash"]["customer_deposits"] = fx.none("Balance Sheets", "沒有預收款", doc=DOC)
    assert card("CASE.D", spec=as_zero)["basis"]["cash_credit"]["value"] > full["basis"]["cash_credit"]["value"] > 0
    for name in ("unrestricted_cash", "interest_bearing_debt"):
        spec = fx.case_spec("CASE.D")
        spec["cash"][name] = fx.absent("provider_missing", "Balance Sheets", "查不到", doc=DOC)
        assert card("CASE.D", spec=spec)["basis"]["cash_credit"]["value"] == 0.0


def test_short_term_investments_restricted_cash_and_attribution() -> None:
    base = card("CASE.D")["basis"]["own_net_cash"]["value"]
    spec = fx.case_spec("CASE.D")
    spec["cash"]["short_term_investments"] = fx.fact("100", 1e6, label="Short-term investments", doc=DOC)
    assert card("CASE.D", spec=spec)["basis"]["own_net_cash"]["value"] == pytest.approx(base + 100e6)
    spec["cash"]["short_term_investments"] = fx.absent("provider_missing", "Balance Sheets", "和長期投資混在一起", doc=DOC)
    view = card("CASE.D", spec=spec)
    assert view["basis"]["own_net_cash"]["value"] == pytest.approx(base)  # 加項查不到：不加
    assert any("短期投資查不到" in note for note in view["caveats"])
    spec = fx.case_spec("CASE.D")
    spec["cash"]["restricted_cash"] = fx.fact("400", 1e6, label="Restricted cash", doc=DOC)
    assert card("CASE.D", spec=spec)["basis"]["own_net_cash"]["value"] == pytest.approx(base)  # 受限現金從來不算
    spec = fx.case_spec("CASE.D")
    spec["ownership"]["attributable_share"] = fx.fact("60", 0.01, label="ownership interest percent", doc=DOC, currency=None,
                                                      period_end=None)
    view = card("CASE.D", spec=spec)
    assert view["basis"]["own_net_cash"]["value"] == pytest.approx(base * 0.6)
    assert view["basis"]["own_net_cash"]["detail"]["attributable_share"] == pytest.approx(0.6)
    spec["ownership"]["attributable_share"] = fx.absent("provider_missing", "Exhibit 21", "持股比例沒揭露", doc=DOC)
    view = card("CASE.D", spec=spec)
    assert view["basis"]["own_net_cash"]["value"] == pytest.approx(base) and any("偏樂觀" in note for note in view["caveats"])


def test_net_debt_is_not_added_and_not_credited() -> None:
    """CASE.A 自有淨現金是負的：計入的現金＝0，出價＝稀釋後市值（定案的口徑不把淨負債加進出價）——卡頭要說這樣偏樂觀。"""
    view = card("CASE.A")
    basis = view["basis"]
    assert basis["own_net_cash"]["value"] == pytest.approx(-2_933e6)
    assert basis["cash_credit"]["value"] == 0.0
    assert basis["paid_base"]["value"] == basis["diluted_market_cap"]["value"]
    assert "不加淨負債" in basis["paid_base"]["basis"]
    assert [note for note in view["caveats"] if "淨負債" in note and "偏樂觀" in note]
    assert "這張卡的缺口：自有淨現金是負的（淨負債）" in core.render_card(view)
    assert not [note for name in ("CASE.B", "CASE.C", "CASE.D") for note in card(name)["caveats"]]  # 淨現金為正的不印


def test_ordinary_shares_become_listed_units_before_meeting_the_price() -> None:
    """財報的股數是普通股、現價與共識 EPS 是掛牌單位的：1 ADS＝2 股時，市值＝現價 × 股數 ÷ 2（不換差一倍），共識淨利率也用掛牌單位數乘。"""
    plain = card("CASE.B")
    market = fx.case_market("CASE.B")
    market["listed_unit"] = {"value": 2.0, "basis": "registry", "source": "名冊 ordinary_per_listed_unit：each ADS represents two ordinary shares"}
    view = card("CASE.B", market=market)
    shares, basis = fx.case_shares("CASE.B"), view["basis"]
    assert basis["diluted_shares"]["value"] == shares and basis["listed_units"]["value"] == shares / 2
    assert basis["listed_units"]["detail"] == {"ordinary_per_listed_unit": 2.0, "ratio_basis": "registry"}
    assert "each ADS represents two ordinary shares" in basis["listed_units"]["source"]
    assert basis["diluted_market_cap"]["value"] == pytest.approx(plain["basis"]["diluted_market_cap"]["value"] / 2)
    rate = view["lines"]["paid_for"]["asked_revenue_consensus_margin"]["detail"]["consensus_net_margin"]
    assert rate == pytest.approx(plain["lines"]["paid_for"]["asked_revenue_consensus_margin"]["detail"]["consensus_net_margin"] / 2)
    assert "掛牌單位數" in core.render_card(view) and "1 個掛牌單位＝2 股普通股" in core.render_card(view)
    assert "掛牌單位數" not in core.render_card(plain) and plain["basis"]["listed_units"]["value"] == shares


@pytest.mark.parametrize("unit, kind", [
    (None, "upstream_unavailable"),
    ({"absence_kind": "inputs_incompatible", "reason": "20-F／40-F 發行人：名冊沒有登記一個掛牌單位＝幾股普通股，不猜"}, "inputs_incompatible"),
    ({"absence_kind": "upstream_unavailable", "reason": "名冊解析不到這個代號"}, "upstream_unavailable"),
    ({"value": 0, "basis": "registry"}, "upstream_unavailable"),
])
def test_without_the_listed_unit_ratio_nothing_is_multiplied_by_price(unit, kind) -> None:
    """比率不知道＝不算：不得當成 1（掛存託憑證的公司會差 2 到 10 倍，而且每一格看起來都很合理）。"""
    market = fx.case_market("CASE.A")
    if unit is None:
        del market["listed_unit"]
    else:
        market["listed_unit"] = unit
    view = card("CASE.A", market=market)
    lines = view["lines"]
    for one in (lines["floor"], lines["ceiling"][0]["ratio"], lines["paid_for"]["asked_net_income"],
                view["basis"]["diluted_market_cap"], view["basis"]["listed_units"]):
        assert one["value"] is None and one["absence_kind"] == kind, one
    assert "股數換不成掛牌單位" in lines["floor"]["reason"]
    assert view["basis"]["diluted_shares"]["value"] == fx.case_shares("CASE.A")  # 普通股數照印
    assert "掛牌單位數 算不出來" in core.render_card(view)


def test_dilution_raises_the_share_count_and_lowers_every_ratio() -> None:
    plain = card("CASE.B")
    spec = fx.case_spec("CASE.B")
    extra = fx.case_shares("CASE.B") // 10
    spec["ownership"]["dilutive_shares"] = fx.fact(f"{extra:,}", 1, label="shares issuable upon conversion", doc=DOC,
                                                   currency=None, period_end=None)
    view = card("CASE.B", spec=spec)
    assert view["basis"]["diluted_shares"]["value"] == fx.case_shares("CASE.B") + extra
    assert view["basis"]["diluted_shares"]["detail"]["dilution"] == "fact"
    assert view["lines"]["floor"]["value"]["high"] < plain["lines"]["floor"]["value"]["high"]
    assert view["lines"]["ceiling"][0]["ratio"]["value"]["high"] < plain["lines"]["ceiling"][0]["ratio"]["value"]["high"]
    spec["ownership"]["dilutive_shares"] = fx.absent("provider_missing", "Note 12", "可轉債的轉換價沒揭露", doc=DOC)
    view = card("CASE.B", spec=spec)
    assert view["basis"]["diluted_shares"]["value"] == fx.case_shares("CASE.B")
    assert any("稀釋股數查不到" in note and "偏樂觀" in note for note in view["caveats"])
    assert plain["caveats"] == []


@pytest.mark.parametrize("price, kind, needle", [
    ({"absence_kind": "provider_missing", "reason": "快照沒有 price"}, "upstream_unavailable", "缺現價"),
    (None, "upstream_unavailable", "缺現價"),
    ({"value": 0, "currency": "USD"}, "upstream_unavailable", "缺現價"),
    ({"value": 244.3, "currency": "EUR", "as_of": "2026-12-04"}, "inputs_incompatible", "不換算"),
    ({"value": 244.3, "as_of": "2026-12-04"}, "inputs_incompatible", "沒寫"),
])
def test_without_a_usable_price_no_line_is_computed(price, kind, needle) -> None:
    """現價缺席、或現價的幣別和財報不同（存託憑證）：三條線全部宣告算不出來——不換算、不猜、不印半張。"""
    market = fx.case_market("CASE.A")
    market["price"] = price
    view = card("CASE.A", market=market)
    lines = view["lines"]
    cells = [lines["floor"], *[row["ratio"] for row in lines["ceiling"]],
             *[lines["paid_for"][key] for key in ("asked_net_income", "asked_revenue_normal_margin",
                                                    "asked_revenue_consensus_margin")],
             view["basis"]["diluted_market_cap"], view["basis"]["paid_base"]]
    for one in cells:
        assert one["value"] is None and one["absence_kind"] == kind and needle in one["reason"], one
    assert lines["paid_for"]["versus"] == []
    assert view["basis"]["own_net_cash"]["value"] is not None  # 不靠現價的口徑照印
    assert "算不出來" in core.render_card(view)


def test_consensus_margin_line_declares_why_it_cannot_be_computed() -> None:
    """共識淨利率＝共識 EPS × 稀釋後股數 ÷ 共識營收：缺一個、是負的、幣別或年度對不上，都宣告、不硬算；常態口徑那一行照印。"""
    def consensus_line(change) -> dict:
        market = fx.case_market("CASE.A")
        change(market)
        paid = card("CASE.A", market=market)["lines"]["paid_for"]
        assert paid["asked_revenue_normal_margin"]["value"] is not None
        return paid["asked_revenue_consensus_margin"]

    negative = consensus_line(lambda m: m["eps_next"].update(value=-0.4))
    assert negative["absence_kind"] == "method_not_applicable"
    missing = consensus_line(lambda m: m.update(eps_next={"absence_kind": "provider_missing", "reason": "沒有 +1y 的 eps 列"}))
    assert missing["absence_kind"] == "upstream_unavailable"
    currency = consensus_line(lambda m: m["revenue_next"].update(currency="EUR"))
    assert currency["absence_kind"] == "inputs_incompatible" and "幣別對不上" in currency["reason"]
    year = consensus_line(lambda m: m["eps_next"].update(fiscal_period_end="2027-06-30", fiscal_label="FY2027"))
    assert year["absence_kind"] == "inputs_incompatible" and "不是同一個會計年度" in year["reason"]
    market = fx.case_market("CASE.A")
    market["revenue_next"]["currency"] = "EUR"
    refs = [row["reference"] for row in card("CASE.A", market=market)["lines"]["paid_for"]["versus"]]
    assert "consensus_revenue" not in refs and refs == ["ceiling:長約滿載"]  # 幣別不同的共識營收不拿來當分母


def test_cash_above_market_cap_makes_the_reverse_line_undefined() -> None:
    spec = fx.case_spec("CASE.D")
    spec["cash"]["unrestricted_cash"] = fx.fact("9,000", 1e6, label="Cash and cash equivalents", doc=DOC)
    view = card("CASE.D", spec=spec)
    assert view["basis"]["paid_base"]["value"] < 0
    paid = view["lines"]["paid_for"]
    assert all(paid[key]["absence_kind"] == "method_not_applicable" for key in (
        "asked_net_income", "asked_revenue_normal_margin", "asked_revenue_consensus_margin"))
    assert paid["versus"] == [] and view["lines"]["floor"]["value"]["low"] > 1  # 安全墊照算（現金本身就超過市值）
    assert "算不出來（method_not_applicable）" in core.render_card(view)
    # 合理性提醒（只印）：現金比整家公司的市值還大很少見，更常見的是哪一格的 scale 多寫了三個 0
    assert [note for note in view["caveats"] if "計入的現金比稀釋後市值還大" in note and "scale" in note]
    assert "⚠ 這張卡的缺口：計入的現金比稀釋後市值還大" in core.render_card(view)
    assert all("計入的現金比稀釋後市值還大" not in note for name in CASES for note in card(name)["caveats"])


# ---------------------------------------------------------------------------
# 兩面警示旗：只印、不擋、不進三條線
# ---------------------------------------------------------------------------

def clock_of(change) -> dict:
    spec = fx.case_spec("CASE.A")
    change(spec["supply_clock"])
    view = card(spec=spec)
    assert view["lines"] == card("CASE.A")["lines"]  # 旗怎麼變，三條線都不變
    return view["flags"]["supply_clock"]


def test_supply_clock_flag_compares_two_dated_events() -> None:
    raised = card("CASE.A")["flags"]["supply_clock"]
    assert raised["raised"] is True and raised["earliest_rival"]["date"] == "2027-10-01"
    assert raised["earliest_rival"]["watch_id"] == "w_fixture_rival" and raised["own_qualification"]["watch_id"] == "w_fixture_own"
    later = clock_of(lambda clock: clock["rivals"][0].update(date="2028-03-31"))
    assert later["raised"] is False and later["rivals"] == 1
    same_day = clock_of(lambda clock: clock["rivals"][0].update(date="2027-12-31"))
    assert same_day["raised"] is True  # 同一天也算撞（≤）
    second = {"who": "對手乙", "date": "2027-06-30", "as_written": "mid-2027", "watch_id": "w_fixture_rival2",
              "source": {"doc": "library/raw/case_a_10k.md", "quote": "a second entrant targets mid-2027"}}
    earliest = clock_of(lambda clock: clock["rivals"].append(second))
    assert earliest["raised"] is True and earliest["earliest_rival"]["who"] == "對手乙" and earliest["rivals"] == 2


def test_supply_clock_absence_is_not_a_clear_flag() -> None:
    """任一邊查不到＝這面旗缺席（`raised` 是 None），不是「沒亮」。查過、沒有對手新產能才是沒亮。"""
    doc = "library/raw/case_a_10k.md"
    none_rivals = clock_of(lambda clock: clock.update(rivals=fx.none("同業年報與法說", "同層沒有人宣布擴產", doc=doc)))
    assert none_rivals["raised"] is False and "查過、沒有" in none_rivals["reason"]
    absent_rivals = clock_of(lambda clock: clock.update(
        rivals=fx.absent("provider_missing", "同業年報", "對手是未上市公司，查不到產能計畫", doc=doc)))
    assert absent_rivals["raised"] is None and absent_rivals["absence_kind"] == "provider_missing"
    absent_own = clock_of(lambda clock: clock.update(
        own_qualification=fx.absent("provider_missing", "法說逐字稿", "公司沒給驗證時程", doc=doc)))
    assert absent_own["raised"] is None and absent_own["absence_kind"] == "provider_missing"
    none_own = clock_of(lambda clock: clock.update(own_qualification=fx.none("年報", "已在量產，沒有待驗證的日子", doc=doc)))
    assert none_own["raised"] is None and none_own["absence_kind"] == "method_not_applicable"
    view = card("CASE.A")
    for flag, word in ((absent_rivals, "缺席"), (absent_own, "缺席"), (none_own, "缺席"), (none_rivals, "沒亮"),
                       (view["flags"]["supply_clock"], "亮")):
        text = core.render_card({**view, "flags": {**view["flags"], "supply_clock": flag}})
        assert f"供給時鐘撞車：{word}（" in text, word


def test_peak_margin_never_lights_and_puts_three_numbers_side_by_side() -> None:
    """週期高峰利潤（2026-12-08 使用者讀過六張卡後選 C）：不亮燈、永遠沒有 `raised`；三個數並排——最新完整年度、
    分析師估明年（和 ② 的共識淨利率是同一個數，不各算一次）、之前各年的中位數；逐年、倍數與差距照附。
    分析師估明年不需要現價；算不出來就說為什麼，不補 0。"""
    view = card("CASE.C")
    peak = view["flags"]["peak_margin"]
    margins = [14 / 533, 55 / 699, 150 / 1012, 181 / 1104, 214 / 1256]
    assert peak["status"] == core.PEAK_MARGIN_MODE == "numbers_only" and "raised" not in peak
    rate = view["lines"]["paid_for"]["asked_revenue_consensus_margin"]["detail"]["consensus_net_margin"]
    nxt = peak["consensus_next"]
    assert nxt["net_margin"] == pytest.approx(rate) and nxt["fiscal_label"] == "FY2028" and nxt["analyst_count"] == 4
    text = core.render_card(view)
    assert "週期高峰利潤（不亮燈，三個數並排）" in text and f"分析師估 FY2028 {rate:.1%}（共識 EPS 口徑·4 家）" in text
    assert "門檻還沒定" not in text
    no_price = fx.case_market("CASE.C")
    no_price["price"] = {"absence_kind": "provider_missing", "reason": "沒有快照"}
    blind = card("CASE.C", market=no_price)
    assert blind["lines"]["paid_for"]["asked_revenue_consensus_margin"].get("absence_kind")  # ② 要現價，算不出來
    assert blind["flags"]["peak_margin"]["consensus_next"]["net_margin"] == pytest.approx(rate)  # 這一塊不要現價，照算
    negative = fx.case_market("CASE.C")
    negative["eps_next"]["value"] = -0.4
    loss_view = card("CASE.C", market=negative)
    gone = loss_view["flags"]["peak_margin"]["consensus_next"]
    assert gone["absence_kind"] == "method_not_applicable" and "≤ 0" in gone["reason"] and "net_margin" not in gone
    assert "分析師估明年：算不出來（明年共識 EPS ≤ 0" in core.render_card(loss_view)
    flat = fx.case_market("CASE.C")  # 打平附近（IQE.L 2026-12-19）：② 的共識淨利率那把尺與這一塊都不算倍數
    flat["eps_next"].update(value=0.0001, estimate_low=-0.3, estimate_high=0.2)
    flat_view = card("CASE.C", market=flat)
    near = flat_view["flags"]["peak_margin"]["consensus_next"]
    assert near["absence_kind"] == "method_not_applicable" and "打平附近" in near["reason"] and "net_margin" not in near
    assert flat_view["lines"]["paid_for"]["asked_revenue_consensus_margin"]["absence_kind"] == "method_not_applicable"
    assert [row["net_margin"] for row in peak["series"]] == pytest.approx(margins)
    assert peak["latest"]["fiscal_label"] == "FY2026" and peak["baseline_years"] == 4
    median = (margins[1] + margins[2]) / 2
    assert peak["baseline_median"] == pytest.approx(median)
    assert peak["multiple_of_baseline"] == pytest.approx(margins[4] / median)
    assert peak["diff_pp"] == pytest.approx((margins[4] - median) * 100)
    loss = card("CASE.A")["flags"]["peak_margin"]  # 基期中位數是虧損：倍數沒有定義，差距照印
    assert loss["baseline_median"] < 0 and loss["multiple_of_baseline"] is None and "沒有定義" in loss["multiple_reason"]
    assert loss["diff_pp"] > 0
    spec = fx.case_spec("CASE.C")
    spec["margin_history"] = {"years": spec["margin_history"]["years"][-1:],
                              "short_reason": fx.absent("insufficient_evidence", "10-K", "剛上市", doc=DOC)}
    short = card("CASE.C", spec=spec)["flags"]["peak_margin"]
    assert short["absence_kind"] == "insufficient_evidence" and short["status"] == core.PEAK_MARGIN_MODE
    assert short["latest"]["fiscal_label"] == "FY2026" and short["consensus_next"]["net_margin"] == pytest.approx(rate)
    assert "之前各年比不出來" in core.render_card(card("CASE.C", spec=spec))


# ---------------------------------------------------------------------------
# 三陷阱與輸入明細、文字版
# ---------------------------------------------------------------------------

def test_concentration_period_is_printed_and_only_takes_a_year_plus_period() -> None:
    """集中度那兩格帶期間（Step 9B.4 定版）：全年還是單季印在卡上；`fiscal_label` 在這兩格只收「年份＋期間」——卡面會印它，
    自由文字（例如夾一個價格）不收。幾格相加的前三大：各格同一個期間，合計才帶它。沒寫期間的舊卡照舊、不印。"""
    spec = fx.case_spec("CASE.C")
    spec["orders"]["top_customer_share"]["fiscal_label"] = "2026Q3 單季"
    view = card("CASE.C", spec=spec)
    assert view["traps"]["orders"]["top_customer_share"]["fiscal_label"] == "2026Q3 單季"
    assert "最大客戶占比 12.0%（2026Q3 單季）" in core.render_card(view)
    for bad in ("第三季，股價 168 元", "最近", "2026 Q3 加上前一季"):
        spec["orders"]["top_customer_share"]["fiscal_label"] = bad
        refused(spec, "E-SHAPE", "集中度的期間")
    assert "fiscal_label" not in card("CASE.C")["traps"]["orders"]["top_customer_share"]

    def part(text: str, who: str, label: str) -> dict:
        return {**fx.fact(text, 0.01, label=who, doc=DOC, currency=None, period_end=None), "fiscal_label": label}

    spec = fx.case_spec("CASE.C")
    spec["orders"]["top3_customer_share"] = {"sum": [part("12", "Customer A", "FY2026 全年"), part("9", "Customer B", "FY2026 全年")]}
    assert card("CASE.C", spec=spec)["traps"]["orders"]["top3_customer_share"]["fiscal_label"] == "FY2026 全年"
    spec["orders"]["top3_customer_share"]["sum"][1]["fiscal_label"] = "2026Q3 單季"
    assert "fiscal_label" not in card("CASE.C", spec=spec)["traps"]["orders"]["top3_customer_share"]  # 期間不一樣：合計不帶

def test_traps_show_fact_none_and_absent_as_three_different_things() -> None:
    traps = card("CASE.B")["traps"]
    assert traps["cash"]["unrestricted_cash"] == {"form": "fact", "kind": "money", "value": 105e6, "currency": "USD",
                                                  "period_end": fx.BS_END}
    assert traps["cash"]["interest_bearing_debt"]["form"] == "none" and traps["cash"]["interest_bearing_debt"]["value"] == 0.0
    assert traps["orders"]["top3_customer_share"] == {"form": "absent", "kind": "fraction", "absence_kind": "provider_missing",
                                                      "reason": "只揭露最大客戶，沒有前三大合計"}
    assert traps["orders"]["cancellability"]["choice"] == "mixed"
    assert set(traps) == {"cash", "ownership", "orders"}
    assert {f"{group}.{name}" for group, block in traps.items() for name in block} == set(TRAP_FIELDS)
    text = core.render_card(card("CASE.B"))
    assert "有息負債：查過、沒有（沒有銀行借款與公司債）" in text
    assert "前三大占比：查不到（provider_missing：只揭露最大客戶，沒有前三大合計）" in text


def test_inputs_list_every_cell_with_its_form_and_source() -> None:
    """卡片帶著每一格輸入：哪些是事實（附逐字出處）、哪些是假設（附理由）、哪些查過沒有、哪些查不到。"""
    spec = fx.case_spec("CASE.A")
    inputs = core.spec_inputs(spec)
    assert inputs == core.spec_inputs(spec) and len({entry["path"] for entry in inputs}) == len(inputs)
    forms = {form: sum(1 for entry in inputs if entry["form"] == form) for form in ("fact", "assumption", "none", "absent")}
    assert forms == {"fact": 19, "assumption": 7, "none": 6, "absent": 1}
    assert sum(forms.values()) == len(inputs)
    for entry in inputs:
        if entry["form"] == "fact":
            assert entry.get("source") or entry.get("searched"), entry["path"]
        elif entry["form"] == "assumption":
            assert entry["reason"] and entry["low"] <= entry["high"], entry["path"]
        else:
            assert entry["searched"] and entry["reason"], entry["path"]
    shown = card("CASE.A")["inputs"]
    assert [entry["path"] for entry in shown] == [entry["path"] for entry in inputs]
    assert "事實 19 格（附逐字出處）、假設 7 格（附理由）、查過沒有 6 格、查不到 1 格" in core.render_card(card("CASE.A"))


def test_render_prints_three_lines_flags_and_traps_with_view_extras() -> None:
    view = {**card("CASE.D"), "revision": 2, "created_at": "2026-12-07T03:00:00+00:00", "revision_reason": "低谷營收下修",
            "stale": {"state": "newer_filing", "detail": "Engine C 已經有 2026-12-31 這一期"}}
    text = core.render_card(view)
    for needle in ("三條線賠率卡｜CASE.D｜第 2 版（2026-12-07）", "軌別：週期時間差", "① 安全墊：約現價 0.20–0.36 倍",
                   "② 現價已結帳", "③ 做滿天花板", "週期頂", "超預期", "警示旗（只印、不擋", "財報三陷阱",
                   "可能過期（newer_filing）", "這一版改了什麼：低谷營收下修", "情境自帶、不高於常態下緣"):
        assert needle in text, needle
    assert "目標價" not in text.replace("不是目標價", "")
