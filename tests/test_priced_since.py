"""已定價變動常駐計數器（ROADMAP；failure log #94；2026-10-21 使用者「已定價計數器 go」）。

Phase 9C 修訂 A9（2026-12-09 舊尺全拆）起，已定價那一格只剩一個來源——三條線卡的 ②（`alpha.three_lines_page.priced_in_line`）；
舊尺「判斷日的自家三年百分位 → 今天」（記下／回算）整段拿掉。

守的事：①判斷日＝最後一次真的改判的那一版——換騎、只換引用不算改判；②判斷日以來報酬的基準＝寫入端記下的那一根收盤
（`priced_at_write.as_of`），沒記下退回 `knowable_bar_day`，**不拿今天的值頂替**（INV-6）；③寫入端自動記下 `priced_at_write`、
不收手寫、不進 id；④已定價那一格與候選理由的位置詞沒寫日期就拒收（只擋寫入，舊紀錄照讀）；⑤起始門的已定價那一條只看卡
（有卡而 ② 算得出來不准答量不到、答是／否要卡算得出來；沒卡、沒載入不擋）；⑥心跳與短版只印不判、卡的計數 0 也印。

⚠ 2026-11-03（盲點修法第 18＋16 條）等回落併回可開：`_rec` 預設造的是 11-03 前的等回落**舊紀錄**——讀的路徑照讀（讀成可開、
判斷鍵照當時寫的字）；寫入端的測試改寫可開（新寫的等回落拒收，見 test_open_two_gates）。
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from alpha.candidates import CARD_NOT_LOADED_LINE, judgment_version, priced_since
from alpha.errors import ContractViolation
from alpha.narrative import RECORD_VERSION_V2, brief_record, parse_brief_record
from alpha.narrative.contracts import new_brief_id, undated_position_claims
from alpha.providers.briefs import WriteContext, read_brief_records, write_brief
from alpha.providers.candidates import derive_row, open_preconditions
from engine_b import event_watch as ew
from webapp.contracts import STATE_SCHEMA_VERSIONS
from tests.fixtures_track import track_for

CO, T = "co:axt", "AXTI"
READ = "sr_" + "a" * 16
TODAY = date(2026, 10, 21)
EDGE = {"state": "edge", "label": "邊緣", "reasons": ["within_edge"], "market_cap_usd": 4.8e9, "analyst_count": 5}
HELD_NONE = {"status": "ok", "by_company": {}, "unresolved": [], "beta_excluded": 0, "zero_shares": 0}
PRICED = "已定價：現價大致只結帳到 FY2027 共識（三條線卡 ②）。"
CARD = {"has_card": True, "measurable": True, "line": "現價要的營收是 FY2027 共識的 1.3 倍", "card_id": "tl_x",
        "revision": 1}
NO_CARD = {"has_card": False, "measurable": None, "line": "還沒有三條線卡"}
CARD_GONE = {"has_card": True, "measurable": False, "line": "三條線卡讀不到：假設檔壞了"}
BARS = [(date(2026, 9, 28), 100.0), (date(2026, 10, 14), 90.0), (date(2026, 10, 20), 77.85)]


def _slots(priced=PRICED, bottleneck="三家供應、產能同時補不上。") -> dict:
    ev = ["graph://x"]
    return {"demand": {"text": "Coherent 預付產能。", "evidence_refs": ev},
            "position": {"text": "坐在基板層，年增 {in_numbers_latest}（{in_numbers_as_of}）。", "evidence_refs": ev},
            "bottleneck": {"text": bottleneck, "evidence_refs": ev},
            "priced_in": {"text": priced, "evidence_refs": ev},
            "our_bet": {"text": "賭層的量。", "evidence_refs": ev},
            "what_must_be_true": {"text": "擴產沒提前。", "evidence_refs": ev},
            "when": {"text": "{next_checkpoint_date} 財報。", "evidence_refs": ev}}


#: 舊紀錄的重開條件（test_reopen 借用；2026-11-03 隨等回落退役，舊紀錄照讀）
REOPEN = {"text": "回到 70 以下或自家三年百分位 70 以下就重開：那是 Q2 營收跳升前的估值", "price_at_or_below": 70.0,
          "own_pctile_at_or_below": 70.0}


def _rec(*, at: datetime, state="priced_wait", watch_id="ew_wait", reason="寫入時第 88 百分位", priced=PRICED,
         answers=None, supersedes=None, evidence="graph://x", priced_at_write=None, bottleneck=None,
         reopen=None, disproof=(), track="a_track") -> dict:
    # 預設造 11-03 前的等回落舊紀錄（理由是當時的寫法，只走 parse 與讀的路徑）；寫入端的測試走 `_fresh`
    slots = _slots(priced=priced, **({"bottleneck": bottleneck} if bottleneck else {}))
    slots["demand"]["evidence_refs"] = [evidence]
    rec = brief_record(company_id=CO, ticker=T, slots=slots, record_version=RECORD_VERSION_V2,
                       rides=[{"node": "tech:x", "unit": "layer", "reading_id": READ}], disproof=list(disproof),
                       answers=answers or {"priced_in": "yes", "in_numbers": "yes"},
                       candidate_state={"state": state, "watch_id": watch_id, "reason": reason,
                                        **({"reopen": reopen} if reopen else {}),
                                        **track_for(slots, state, track)},     # 修訂 A11：可開先分軌
                       supersedes_id=supersedes, created_at=at)
    if priced_at_write is not None:
        rec["priced_at_write"] = priced_at_write
    return rec


def _at(month: int, day: int) -> datetime:
    return datetime(2026, month, day, 4, tzinfo=timezone.utc)       # 台北 12:00，同一個日子


def _chain() -> list:
    """09-29 判等回落（同一筆等待）→ 10-15 重寫理由（改判）→ 10-20 換騎（只換引用，內容一字不改）。"""
    a = _rec(at=_at(9, 29), reason="寫入時第 90 百分位")
    b = _rec(at=_at(10, 15), reason="寫入時第 87 百分位", supersedes=a["brief_id"])
    c = _rec(at=_at(10, 20), reason="寫入時第 87 百分位", supersedes=b["brief_id"], evidence="graph://y")
    return [parse_brief_record(r) for r in (a, b, c)]


# ---- 判斷日 ----

def test_a_reride_is_not_a_new_judgment_but_rewriting_the_reason_is() -> None:
    a, b, c = _chain()
    assert judgment_version([a, b, c], c).brief_id == b.brief_id              # 10-20 換騎 → 判斷日仍是 10-15
    d = parse_brief_record(_rec(at=_at(10, 21), priced="已定價：寫這句的 2026-10-21 當天，現價要的營收是 FY2027 共識的 1.3 倍。",
                                reason="寫入時第 87 百分位", supersedes=c.brief_id))
    assert judgment_version([a, b, c, d], d).brief_id == d.brief_id           # 已定價那一格的文字一改就重置


def test_a_missing_or_pass_reason_edit_is_not_a_new_priced_judgment_but_a_state_change_is() -> None:
    """2026-10-21 使用者照推薦：理由與在等的 watch 只在等回落時算改判（缺 X／不要的理由多半是證據，不是價格判斷）。"""
    a = parse_brief_record(_rec(at=_at(10, 6), state="missing", reason="缺：客戶沒具名"))
    b = parse_brief_record(_rec(at=_at(10, 19), state="missing", reason="缺：客戶已具名一家，量級未揭露",
                                supersedes=a.brief_id))
    assert judgment_version([a, b], b).brief_id == a.brief_id
    c = parse_brief_record(_rec(at=_at(10, 20), state="pass", reason="不要：層判 neither", supersedes=b.brief_id))
    assert judgment_version([a, b, c], c).brief_id == c.brief_id               # 狀態本身改了照算改判


_UNSET = object()


def _derive(records, *, card=_UNSET, bars=None):
    def bars_at(ticker, today):
        return bars if bars is not None else BARS

    tq = {"priced_in": [], "in_numbers": [{"key": "in_numbers_series", "value": [1], "absence_kind": None}],
          "will_it_die": []}
    watches = [{"watch_id": "ew_wait", "kind": "date", "status": "active", "wake_brief": CO,
                "until": "2026-11-14", "expires": "2027-01-31"}]
    return derive_row(T, CO, records=records, today=TODAY, reading_rows={("tech:x", "layer"): {
        "node": "tech:x", "unit": "layer", "reading_id": READ, "status": "current", "kind": "volume"}},
        watches=watches, lifecycle={}, edge=EDGE, three_questions=tq, held=HELD_NONE, bars_at=bars_at,
        priced_card=CARD if card is _UNSET else card)


def test_the_line_is_the_card_and_the_return_since_the_bar_the_writer_had() -> None:
    """舊版本沒記下收盤那一根：基準退回 knowable_bar_day（判斷日 10-15 台北 12:00 → 手上最後一根是 10-14）。"""
    row = _derive(_chain())
    info = row["priced_since"]
    assert info["judgment_day"] == "2026-10-15" and info["card"] == CARD
    assert info["return_since"] == pytest.approx(77.85 / 90.0 - 1)
    assert info["line"] == ("已定價答是 AXTI｜現價要的營收是 FY2027 共識的 1.3 倍｜判斷日 10-15｜判斷日以來 −13.5%（調整後收盤）")
    assert row["priced_in_card"] == CARD                                       # 短版 ③ 與心跳照抄這一份，不另算
    for gone in ("then", "now", "then_source", "wait_since"):                   # 修訂 A9：舊尺的記下／回算整段拿掉
        assert gone not in info
    assert "百分位" not in info["line"] and "回算" not in info["line"]
    # 讀成可開、走同一道起始門：這條舊鏈沒寫反證、沒分軌（修訂 A11）——起始門不過，進「不可開・敘事說可開」（不是靜默放行）
    assert (row["declared"], row["declared_retired"], row["side"]) == ("open", "priced_wait", "precondition_failed")
    assert any("沒寫反證" in p for p in row["preconditions"]) and any("還沒分軌" in p for p in row["preconditions"])


@pytest.mark.parametrize("card, says", [(None, CARD_NOT_LOADED_LINE), (NO_CARD, "還沒有三條線卡"),
                                        (CARD_GONE, "三條線卡讀不到：假設檔壞了")])
def test_no_card_or_not_loaded_is_said_not_left_blank(card, says) -> None:
    line = _derive(_chain(), card=card)["priced_since"]["line"]
    assert f"｜{says}｜判斷日 10-15" in line and "None" not in line


def test_a_recorded_bar_wins_and_a_reride_does_not_move_it() -> None:
    snap = {"recorded_on": "2026-10-15", "value": 90.1, "basis": "P/S", "as_of": "2026-09-28"}
    a = _rec(at=_at(10, 15), priced_at_write=snap)
    b = _rec(at=_at(10, 20), supersedes=a["brief_id"], evidence="graph://y", priced_at_write={**snap, "as_of": "2026-10-19"})
    row = _derive([parse_brief_record(a), parse_brief_record(b)])
    assert row["priced_since"]["return_since"] == pytest.approx(77.85 / 100.0 - 1)   # 基準＝判斷那版記下的 09-28


def test_a_transient_unreadable_snapshot_falls_back_to_the_knowable_bar() -> None:
    snap = {"recorded_on": "2026-10-15", "value": None, "absence_kind": "upstream_unavailable",
            "reason": "寫入當下讀不到三題稽核區"}
    row = _derive([parse_brief_record(_rec(at=_at(10, 15), priced_at_write=snap))])
    assert row["priced_since"]["return_since"] == pytest.approx(77.85 / 90.0 - 1)


def test_a_version_written_before_the_daily_run_only_knew_the_bar_before_yesterday() -> None:
    """R2 D1：daily 05:30（台北）才抓前一天收盤——00:38 寫的版本手上最後一根是前前一天（美股那天收盤甚至還不存在）。"""
    from alpha.providers.candidates import knowable_bar_day

    assert knowable_bar_day(datetime(2026, 10, 16, 16, 38, tzinfo=timezone.utc)) == date(2026, 10, 15)   # 台北 10-17 00:38
    assert knowable_bar_day(datetime(2026, 10, 17, 4, 0, tzinfo=timezone.utc)) == date(2026, 10, 16)     # 台北 10-17 12:00
    early = _rec(at=datetime(2026, 10, 16, 16, 38, tzinfo=timezone.utc))
    bars = [*BARS[:2], (date(2026, 10, 15), 85.0), (date(2026, 10, 16), 80.0), BARS[2]]
    row = _derive([parse_brief_record(early)], bars=bars)
    assert row["priced_since"]["judgment_day"] == "2026-10-17"
    assert row["priced_since"]["return_since"] == pytest.approx(77.85 / 85.0 - 1)   # 基準 10-15，不是 10-16


def test_no_bars_prints_no_return_and_a_v1_brief_gets_no_line() -> None:
    row = _derive(_chain(), bars=[])
    assert row["priced_since"]["return_since"] is None and "判斷日以來" not in row["priced_since"]["line"]
    brief = parse_brief_record(_rec(at=_at(10, 15), answers={"priced_in": "unmeasurable", "in_numbers": "yes"}))
    out = priced_since(T, brief, brief, judgment_day="2026-10-15", card=NO_CARD, return_since=None)
    assert out["line"] == "已定價答量不到 AXTI｜還沒有三條線卡｜判斷日 10-15"


def test_the_line_never_carries_an_action_or_a_lamp() -> None:
    line = _derive(_chain())["priced_since"]["line"]
    for word in ("回落了", "該", "燈", "買", "賣", "門檻"):
        assert word not in line


# ---- 寫入端 ----

def _ctx(card=None):
    tq = {"priced_in": [{"key": "own_history_pctile", "value": 88.0, "absence_kind": None, "basis": "P/S",
                         "as_of": "2026-10-20", "detail": {"multiple_today": 4.2}}],
          "in_numbers": [{"key": "in_numbers_series", "value": [{"yoy": 1.0}], "absence_kind": None}]}
    today = date.today()
    watches = {"schema_version": 1, "watches": []}
    ctx = WriteContext(today=today, reading_rows=[{"node": "tech:x", "unit": "layer", "reading_id": READ,
                                                   "status": "current", "kind": "volume"}],
                       readings_by_id={READ: SimpleNamespace(angles={"supply_side": [(CO, "supplies_to", "tech:x")],
                                                                     "demand_side": []})},
                       three_questions=tq, watches=watches, lifecycle={}, priced_card=card)
    wake = ew.add_watch(ctx.watches, kind="date", wake_brief=CO, expires=(today + timedelta(days=200)).isoformat(),
                        until=(today + timedelta(days=30)).isoformat())
    return ctx, wake["watch_id"]


#: 新寫的可開要過起始門：反證已寫下且有到期（2026-11-03 第 18＋16 條）
FRESH_DISPROOF = {"condition": "若 JX 在 2026-12-31 前宣布新產能投產則供給缺口消失，量的賭注不成立", "check_frequency": "每季",
                  "action_48h": "重寫", "entities": [CO], "source": "self", "link_source_ref": None}


def _fresh(watch_id, **kw) -> dict:
    # 新寫入：2026-11-03 起寫不出等回落（併回可開）——寫可開、帶一條有到期的反證；理由照舊可寫（位置詞規則照驗）
    expires = (date.today() + timedelta(days=200)).isoformat()
    return _rec(at=datetime.now(timezone.utc), **{"state": "open", "watch_id": None, "reason": None,
                                                  "disproof": ({**FRESH_DISPROOF, "expires": expires},), **kw})


def test_the_writer_records_the_bar_it_had_and_it_does_not_change_the_id(tmp_path: Path) -> None:
    """`priced_at_write` 是稽核紀錄（判斷日以來報酬的基準那一根），不上任何畫面；不進 id。"""
    ctx, wid = _ctx()
    record = _fresh(wid)
    out = write_brief(record, ctx=ctx, directory=tmp_path / "b", watches_path=tmp_path / "w.json")
    (saved,), _ = read_brief_records(T, directory=tmp_path / "b")
    assert saved.priced_at_write.as_of == "2026-10-20"
    assert out["brief_id"] == record["brief_id"] == new_brief_id({**record, "priced_at_write": {"value": 1}})


def test_a_handwritten_snapshot_is_refused(tmp_path: Path) -> None:
    ctx, wid = _ctx()
    record = _fresh(wid, priced_at_write={"recorded_on": "2026-10-21", "value": 10.0})
    with pytest.raises(ContractViolation, match="不收手寫"):
        write_brief(record, ctx=ctx, directory=tmp_path / "b", watches_path=tmp_path / "w.json")


MULT = "現價要的營收是 FY2027 共識的 1.3 倍"


@pytest.mark.parametrize("field, text, refused", [
    ("priced", f"已定價：價格已在高檔，{MULT}。", True),
    ("priced", f"已定價：寫這句的 2026-10-20 當天價格在高檔，{MULT}。", False),
    ("reason", "價格在偏貴那一端，等回落", True),
    ("reason", f"寫入時{MULT}，等回落", False),
    ("bottleneck", "只有高端產品線缺貨。", False),                         # 位置詞規則只看已定價那一格與理由
    ("priced", f"已定價：在自己歷史的最貴那一端，{MULT}。", True),          # R2：MXL 同模板漏擋
    ("reason", "價格在自家歷史最貴那一端不是改判理由", True),
    ("reason", "缺：Q2 營益率落在指引下緣以上的證據", False),                  # 理由沒講價格的句子不檢查（R2）
    ("priced", f"已定價：法說會當天之後股價在高檔，{MULT}。", True),        # 單獨的「當天」不是寫入日
    # 2026-12-02 同義詞（L16）：4991.TWO「落在自己三年區間的上段」過了寫入端；回放時 3563.TW「低段」、七處「偏高」同型
    ("priced", "已定價：倍數落在自己三年區間的上段。", True),
    ("priced", "沒有已定價：營收在加速、倍數卻在自己歷史的低段。", True),
    ("reason", "已定價寫成一句（倍數在自己的歷史裡偏高，翻倍條件寫得更嚴）", True),
    ("reason", "已定價寫成一句（寫這句的 2026-11-20 當天倍數在自己的歷史裡偏高）", False),
    ("priced", f"已定價：{MULT}；CPO 光纖套件 2026 下半年開始量產，量還沒出現在數字裡。", False),  # 上半／下半講時間
])
def test_an_undated_position_word_is_refused_only_where_the_price_is_judged(tmp_path, field, text, refused) -> None:
    ctx, wid = _ctx()
    kw = {"priced": {"priced": text}, "reason": {"reason": text}, "bottleneck": {"bottleneck": text}}[field]
    record = _fresh(wid, **kw)
    if refused:
        with pytest.raises(ContractViolation, match="位置結論"):
            write_brief(record, ctx=ctx, directory=tmp_path / "b", watches_path=tmp_path / "w.json")
    else:
        write_brief(record, ctx=ctx, directory=tmp_path / "b", watches_path=tmp_path / "w.json")


@pytest.mark.parametrize("text, refused", [
    ("9 月營收年增 {in_numbers_latest}（{in_numbers_as_of}），三家供應。", True),          # 3081.TWO 12-02：佔位字已填 10 月
    ("第三季營收年增 {in_numbers_latest}（{in_numbers_as_of} 那一季），三家供應。", True),   # 420770.KQ
    ("最新一期（2026 年 3 月止的半年）年增 {in_numbers_latest}，三家供應。", True),       # 4182.T
    ("營收年增 {in_numbers_latest}（{in_numbers_as_of}），2026 年 7 到 9 月的年增一月比一月高。", False),  # 期別在後、講的是過去
    ("本季總營收年增 {in_numbers_latest}（{in_numbers_as_of}），三家供應。", False),       # 相對說法跟著最新一期走
])
def test_a_period_written_next_to_the_latest_placeholder_is_refused(tmp_path, text, refused) -> None:
    """failure log #137 同族（2026-12-02）：佔位字每天重填最新一期，旁邊寫死的期別凍在寫入那天——每一格都查。"""
    ctx, wid = _ctx()
    record = _fresh(wid, bottleneck=text)
    if refused:
        with pytest.raises(ContractViolation, match="把期別寫死"):
            write_brief(record, ctx=ctx, directory=tmp_path / "b", watches_path=tmp_path / "w.json")
    else:
        write_brief(record, ctx=ctx, directory=tmp_path / "b", watches_path=tmp_path / "w.json")


def test_an_old_record_with_a_position_word_or_the_old_ruler_still_parses() -> None:
    """規則只在寫入端：放進 parse 路徑，舊紀錄會解析失敗、從候選板上安靜消失（INV-3）。"""
    old = _rec(at=_at(10, 5), priced="已定價：在自家三年的高檔，第 {own_history_pctile}。")
    assert parse_brief_record(old).brief_id == old["brief_id"]
    assert undated_position_claims("高檔") and not undated_position_claims("這一句偏低是量測偏差")


# ---- 對稱面：起始門每天用寫入端同一條 ----

@pytest.mark.parametrize("answer, card, failed", [
    ("unmeasurable", CARD, "三條線卡的 ② 算得出來"),        # 有卡而 ② 算得出來，不准答量不到
    ("yes", CARD_GONE, "三條線卡的 ② 算不出來"),             # 答是／否，依據要讀得到
    ("unmeasurable", CARD_GONE, None),
    ("unmeasurable", NO_CARD, None),                          # 沒卡不擋（124 檔不回補）
    ("yes", None, None),                                      # 這一輪沒載入不擋（列上照說）
])
def test_the_start_gate_checks_the_priced_answer_against_the_card_only(answer, card, failed) -> None:
    brief = parse_brief_record(_rec(at=_at(10, 15), state="open", watch_id=None, reason=None,
                                    answers={"priced_in": answer, "in_numbers": "yes"}))
    tq = {"priced_in": [{"key": k, "value": 1.0, "absence_kind": None}           # 舊尺的稽核行有值也不參與
                        for k in ("own_history_pctile", "cohort_median", "rel_return_30d", "rel_return_90d")],
          "in_numbers": [{"key": "in_numbers_series", "value": [1], "absence_kind": None}]}
    out = open_preconditions(brief, reading_rows={("tech:x", "layer"): {"reading_id": READ, "status": "current",
                                                                       "kind": "volume"}},
                             three_questions=tq, blocking=(), breaks=(), card=card)
    priced = [f for f in out if "三條線卡" in f or "已定價" in f]
    assert (any(failed in f for f in priced) if failed else priced == []), out


def test_todays_price_does_not_ride_into_the_precondition_text() -> None:
    """Phase 9D Step 9D.7（9C 結案 R2 F6）：卡 ② 那一句含當天現價算出的倍數；失效理由會進候選列的 `preconditions`、
    再進候選板的新鮮度身分——價格動了不算認知變了（L12），所以兩天的價不同、失效理由要一字不差。"""
    from alpha.providers.briefs import priced_in_card_problems

    def card(span):
        return {"has_card": True, "measurable": True, "line": f"現價要的營收＝FY2027 共識營收的 {span} 倍——超過 1"}

    monday, tuesday = (priced_in_card_problems("unmeasurable", card(s)) for s in ("1.20–1.40", "1.90–2.10"))
    assert monday == tuesday and len(monday) == 1
    assert "倍" not in monday[0] and "三條線卡的 ② 算得出來" in monday[0]


# ---- 心跳與短版 ----

def _artifact(tmp_path: Path, open_rows) -> Path:
    import json

    state = tmp_path / "state"
    state.mkdir(parents=True)
    payload = {"schema_version": STATE_SCHEMA_VERSIONS["candidates"], "kind": "candidates",
               "generated_at": "2026-10-20T22:00:00+00:00",
               "groups": {"open": open_rows, "missing": []}, "side_groups": {}, "counts": {}}
    (state / "candidates.json").write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return state


def test_the_heartbeat_prints_zero_and_each_open_row_with_its_card_line(tmp_path, monkeypatch) -> None:
    """心跳段 2 印可開那幾檔的已定價脈絡（候選板組好的那一句照抄）＋卡的計數（資料品質計數器，0 也印、不設門檻）。"""
    from crons import heartbeat as hb

    row = _derive(_chain())
    monkeypatch.setattr(hb, "_load_state", lambda state_dir, kind: (None, SimpleNamespace(reason="未讀到", kind="x"))
                        if state_dir is None else (__import__("json").loads((state_dir / "candidates.json")
                                                                            .read_text(encoding="utf-8")), None))
    assert hb._open_priced_lines(None) == ["可開的已定價脈絡：未讀到（x）"]
    empty = hb._open_priced_lines(_artifact(tmp_path / "a", []))
    assert empty[0].startswith("可開 0 的已定價脈絡") and empty[-1] == "  三條線卡：有卡 0（② 算得出來 0）｜還沒有卡 0"
    no_card = {**row, "ticker": "BBB", "priced_in_card": NO_CARD}
    unloaded = {**row, "ticker": "CCC", "priced_in_card": None}
    lines = hb._open_priced_lines(_artifact(tmp_path / "b", [row, no_card, unloaded]))
    assert lines[0].startswith("可開 3") and lines[1].strip() == row["priced_since"]["line"]
    assert lines[-1] == "  三條線卡：有卡 1（② 算得出來 1）｜還沒有卡 1｜**這一輪沒載入 1**"
    for word in ("該", "燈", "買", "賣", "百分位"):
        assert word not in "\n".join(lines)
    assert not hasattr(hb, "priced_wait_short_lines") and not hasattr(hb, "_priced_wait_lines")


def test_a_handwritten_snapshot_is_refused_even_on_a_retraction(tmp_path: Path) -> None:
    ctx, wid = _ctx()
    first = _fresh(wid)
    write_brief(first, ctx=ctx, directory=tmp_path / "b", watches_path=tmp_path / "w.json")
    retraction = brief_record(company_id=CO, ticker=T, slots=_slots(), record_version=RECORD_VERSION_V2,
                              rides=[{"node": "tech:x", "unit": "layer", "reading_id": READ}],
                              answers={"priced_in": "yes", "in_numbers": "yes"},
                              candidate_state={"state": "priced_wait", "watch_id": wid, "reason": "寫入時第 88 百分位"},
                              supersedes_id=first["brief_id"], retracted=True)
    with pytest.raises(ContractViolation, match="不收手寫"):
        write_brief({**retraction, "priced_at_write": {"recorded_on": "2026-10-21", "value": 1.0}}, ctx=ctx,
                    directory=tmp_path / "b", watches_path=tmp_path / "w.json")


# ---- 等回落的價格叫醒（failure log #116，2026-10-30）——2026-11-03 隨等回落併回可開退役 ----

def test_a_close_below_the_last_declaration_no_longer_wakes_anything() -> None:
    """已定價不擋可開（第 18＋16 條），價格動了不再叫研究重寫：收盤低於最後宣告那天（10-14 收 90 → 10-20 收 77.85）——
    `rewrite[]` 不多一條、整板清單沒有已回落／重開那三種、counts 沒有 `priced_wait_*`；判斷日以來照印（脈絡，不是叫醒）。"""
    from alpha.candidates import assemble_board
    from alpha.providers.candidates import board_rewrite

    row = _derive(_chain())
    assert row["priced_since"]["return_since"] < 0 and "判斷日以來 −13.5%" in row["priced_since"]["line"]
    assert not any("已回落" in r or "重開" in r for r in row["rewrite"])
    assert not {"pulled_back", "reopen", "reopen_missing", "wake_by", "open_gaps"} & set(row)
    listed = board_rewrite([row], [])
    assert not [b for b in listed if b["kind"] in ("pulled_back", "reopen_met", "no_reopen")]
    board = assemble_board([row], universe=[T], held=HELD_NONE, narrative_rewrite=listed)
    assert not [k for k in board["counts"] if k.startswith("priced_wait")]
