"""短評 v2（Phase 3 Step 3.4）：契約、寫入當下的前提、敘事來源的 watch。

每一條拒收規則都有一條會紅的測試；登記 hook 的每一種路徑（新登、連結、換版、撤回、處置）都有夾具。
寫入當下才成立的檢查（讀圖現行、供給側、watch active、稽核行有值）住寫入端——這裡用注入的 `WriteContext`，
不連圖、不讀真實 ledger、不寫 `event_watches.json`。
"""
from __future__ import annotations

import copy
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from alpha.errors import ContractViolation
from alpha.narrative import RECORD_VERSION_V1, RECORD_VERSION_V2, brief_record, parse_brief_record
from alpha.providers.briefs import WriteContext, read_brief_records, write_brief
from engine_b import event_watch as ew
from engine_b.narrative_watches import attributed_watches
from engine_b.queue_segments import SEGMENT_BY_KEY, classify_watch
from tests.fixtures_track import track_for

TODAY = date.today()
FAR = (TODAY + timedelta(days=200)).isoformat()
CO, T = "co:axt", "AXTI"
OTHER = "co:coherent"
READ = "sr_" + "a" * 16


#: 已定價那一格的新寫法（Phase 9C 修訂 A9：只照三條線卡 ②，舊尺的記號新寫拒收）
PRICED_NEW = "已定價：現價大致只結帳到 FY2027 共識（三條線卡 ②），長約做滿那一段沒算進去。"


def _slots(priced=PRICED_NEW,
           position="坐在 InP 基板這一層，最新一季營收年增 {in_numbers_latest}（{in_numbers_as_of}）。",
           wmbt="必須為真：六吋良率拉上來；錯的訊號是客戶改用住友。") -> dict:
    ev = ["graph://x"]
    return {"demand": {"text": "Coherent 預付產能。", "evidence_refs": ev},
            "position": {"text": position, "evidence_refs": ev},
            "bottleneck": {"text": "三家供應、產能同時補不上。", "evidence_refs": ev},
            "priced_in": {"text": priced, "evidence_refs": ev},
            "our_bet": {"text": "賭層的量：InP 基板供給補不上。", "evidence_refs": ev},
            "what_must_be_true": {"text": wmbt, "evidence_refs": ev},
            "when": {"text": "{next_checkpoint_date} 的財報。", "evidence_refs": ev}}


def _disproof(condition="若 JX 在 2026-12-31 前宣布新產能投產則供給缺口消失，本敘事的量的賭注不成立", **over) -> dict:
    item = {"condition": condition, "check_frequency": "每季", "action_48h": "重寫敘事並重看讀圖",
            "entities": [CO], "expires": FAR, "source": "self", "link_source_ref": None}
    item.update(over)
    return item


#: 「不要」預設附的依據（修訂 A10：新寫的不要要指得回敘事的某一句或卡的某一格）——指 `_slots()` 我們賭什麼那一格的逐字
PASS_BASIS = [{"slot": "our_bet", "quote": "InP 基板供給補不上"}]


def _record(*, state="open", watch_id=None, reason=None, rides=None, disproof=None, answers=None, slots=None,
            supersedes=None, acks=(), stamp=None, basis=None, track="a_track", **kw) -> dict:
    basis = (PASS_BASIS if state == "pass" else None) if basis is None else basis
    slots = slots or _slots()
    return brief_record(
        company_id=CO, ticker=T, slots=slots, record_version=RECORD_VERSION_V2,
        rides=[{"node": "tech:x", "unit": "layer", "reading_id": READ}] if rides is None else rides,
        disproof=[_disproof()] if disproof is None else disproof,
        answers=answers or {"priced_in": "yes", "in_numbers": "yes"},
        # 修訂 A11：新寫的可開要先分軌（`fixtures_track`）；測沒分軌就傳 track=None
        candidate_state={"state": state, "watch_id": watch_id, "reason": reason, **({"basis": basis} if basis else {}),
                         **track_for(slots, state, track)},
        supersedes_id=supersedes, acknowledged_touched=list(acks),
        created_at=stamp or datetime.now(timezone.utc), **kw)


def _reading(supply=(CO,), demand=(OTHER,)):
    return SimpleNamespace(angles={"supply_side": [(c, "supplies_to", "tech:x") for c in supply],
                                   "demand_side": [(c, "depends_on", "tech:x") for c in demand]})


def _tq(**absent) -> dict:
    def row(key, value=1.0):
        kind = absent.get(key)
        return {"key": key, "value": None if kind else value, "absence_kind": kind}
    return {"priced_in": [row("own_history_pctile", 88.0), row("cohort_median"), row("rel_return_30d"),
                          row("rel_return_90d")],
            "in_numbers": [row("in_numbers_series", [{"yoy": 1.0}])]}


#: 三條線卡的 ②（`alpha.three_lines_page.priced_in_line` 的回答）——修訂 A9 起已定價的唯一依據
CARD_OK = {"has_card": True, "measurable": True,
           "line": "現價要的營收＝明年（FY2027，到 2027-12）共識營收的 1.20–1.50 倍——超過 1：要比明年共識做得多，現價才站得住"}
CARD_GONE = {"has_card": True, "measurable": False, "line": "現價要的營收算不出來：卡上沒有正常淨利率"}
NO_CARD = {"has_card": False, "measurable": None, "line": "還沒有三條線卡"}
CARD_UNREADABLE = {"unreadable": True, "has_card": None, "measurable": None, "line": "三條線卡帳讀不到（OSError: x）"}


def _ctx(*, status="current", kind="volume", watches=None, tq=None, reading=None, lifecycle=None,
         card=None) -> WriteContext:
    return WriteContext(
        today=TODAY,
        reading_rows=[{"node": "tech:x", "unit": "layer", "reading_id": READ, "status": status, "kind": kind}],
        readings_by_id={READ: reading or _reading()},
        three_questions=tq if tq is not None else _tq(cohort_median="not_yet_recorded", rel_return_30d="not_yet_recorded",
                                                      rel_return_90d="not_yet_recorded"),
        watches={"schema_version": 1, "watches": list(watches or [])}, lifecycle=lifecycle or {}, priced_card=card)


def _write(tmp_path: Path, record: dict, ctx: WriteContext) -> dict:
    return write_brief(record, ctx=ctx, directory=tmp_path / "briefs", watches_path=tmp_path / "w.json")


def _wake_brief(ctx: WriteContext, company=CO, *, kind="date") -> dict:
    extra = {"until": (TODAY + timedelta(days=30)).isoformat()} if kind == "date" else {"entities": [company]}
    return ew.add_watch(ctx.watches, kind=kind, wake_brief=company, expires=FAR, **extra)


# ---------------------------------------------------------------------------
# 契約（靜態）
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("mutate, message", [
    (lambda kw: kw.update(slots=_slots(priced="已定價：session_judgment {own_history_pctile}")), "禁字"),
    (lambda kw: kw.update(slots=_slots(priced="{own_history_pctile} 對了值 {payoff}")), "未登記"),
    (lambda kw: kw.update(slots=_slots(priced="{own_history_pctile} {assumption:revenue_growth[total]}")), "v2 沒有帶參數"),
    (lambda kw: kw.update(slots=_slots(position="坐在 InP 基板這一層")), "in_numbers_latest"),
    (lambda kw: kw.update(slots=_slots(wmbt="現價 {price} 以下才成立")), "不得有價格"),
    (lambda kw: kw.update(disproof=[_disproof(entities=["AXTI"])]), "co:"),
    (lambda kw: kw.update(disproof=[_disproof(expires=None)]), "expires"),
    (lambda kw: kw.update(state="missing"), "watch_id"),
    (lambda kw: kw.update(state="pass"), "reason"),
    (lambda kw: kw.update(state="held"), "held"),
    (lambda kw: kw.update(rides=[]), "rides"),
])
def test_v2_content_rules_refuse_at_the_type_layer(mutate, message) -> None:
    kw: dict = {}
    mutate(kw)
    with pytest.raises(ContractViolation, match=message):
        _record(**kw)


def test_v2_priced_in_allows_omitting_own_history_pctile() -> None:
    """Phase 9A Step 9A.1：解除舊三年 P/S 百分位硬擋，允許改用前瞻倍數與三條線表述；舊紀錄含該 placeholder 仍可解析。"""
    rec = _record(slots=_slots(priced="遠期 P/E 15.5x，現價大致只結帳到 FY28 共識，2028 後長約未計價。"))
    assert rec["slots"][3]["key"] == "priced_in"
    legacy = _record(slots=_slots(priced="自家三年 {own_history_basis} 第 {own_history_pctile} 百分位。"))
    assert "{own_history_pctile}" in legacy["slots"][3]["text"]


def test_v2_id_covers_the_structured_fields_and_v1_ids_ignore_them() -> None:
    stamp = datetime(2026, 9, 30, tzinfo=timezone.utc)
    a = _record(stamp=stamp)
    b = _record(stamp=stamp, disproof=[_disproof(check_frequency="每月")])
    assert a["brief_id"] != b["brief_id"]
    assert a["record_version"] == RECORD_VERSION_V2 and "candidate_state" in a
    v1 = brief_record(company_id=CO, ticker=T, created_at=stamp,
                      slots={k: {"text": "x", "evidence_refs": ["e"]} for k in
                             ("demand", "supply", "bottleneck", "market_view", "our_bet", "if_right_if_wrong", "when")})
    assert v1["record_version"] == RECORD_VERSION_V1 and "candidate_state" not in v1
    assert parse_brief_record(v1).candidate_state is None


# ---------------------------------------------------------------------------
# 寫入當下
# ---------------------------------------------------------------------------

def test_a_valid_open_brief_writes_and_registers_its_disproof(tmp_path: Path) -> None:
    ctx = _ctx()
    out = _write(tmp_path, _record(), ctx)
    assert len(out["registered"]) == 1
    watch = ctx.watches["watches"][0]
    assert watch["source_ref"] == f"brief:{out['brief_id']}#1" and ew.expiry_class(watch) == "rewrite"
    assert (tmp_path / "w.json").exists()


@pytest.mark.parametrize("ctx_kw, message", [
    ({"status": "stale"}, "只有 current／stale_low"),
    ({"kind": "neither"}, "判讀是 neither"),            # 2026-11-03 起 undecided 可開；neither（換得掉）照擋
    ({"reading": _reading(supply=(OTHER,), demand=(CO,))}, "需求側"),
    ({"card": CARD_GONE}, "三條線卡的 ② 算不出來"),        # 修訂 A9：取代「組中位數有值就要引用 {cohort_median}」
])
def test_write_time_preconditions_refuse_with_the_reason(tmp_path: Path, ctx_kw, message) -> None:
    with pytest.raises(ContractViolation, match=message):
        _write(tmp_path, _record(), _ctx(**ctx_kw))
    assert not (tmp_path / "briefs").exists()


_LATER = (TODAY + timedelta(days=400)).isoformat()


@pytest.mark.parametrize("record_kw, message", [
    ({"disproof": [_disproof(condition=f"若 JX 在 {_LATER} 前宣布新產能投產則供給缺口消失，本敘事的量的賭注不成立",
                             expires=(TODAY + timedelta(days=30)).isoformat())]}, "早於條件自己寫的日期"),
    ({"disproof": [_disproof(entities=[CO, "co:no_such_company_xyz"])]}, "registry 解析不到"),
    ({"disproof": [_disproof(link_source_ref="reading:sr_" + "c" * 16 + "#9")]}, "沒有在盯的 watch"),
    ({"disproof": [_disproof(source="sr_" + "c" * 16)]}, "不是任何讀圖 id"),
    ({"rides": [{"node": "tech:x", "unit": "layer", "reading_id": "sr_" + "b" * 16}]}, "現行讀圖不是"),
    # Phase 4 Step 4.7d（Phase 3 R2 探針）：同一版裡兩條反證只差空白——正規化後相同，拒收並指出是第幾條
    ({"disproof": [_disproof(), _disproof(condition="若 JX 在  2026-12-31 前宣布新產能投產則供給缺口消失，本敘事的量的賭注不成立 ")]},
     r"disproof\[2\]：與 disproof\[1\] 是同一個條件"),
])
def test_write_time_disproof_and_ride_checks_refuse_with_the_reason(tmp_path: Path, record_kw, message) -> None:
    """R2-a N7：寫入端這幾條原本只有手動驗過。"""
    with pytest.raises(ContractViolation, match=message):
        _write(tmp_path, _record(**record_kw), _ctx())
    assert not (tmp_path / "briefs").exists()


def test_two_different_disproofs_in_one_version_are_accepted(tmp_path: Path) -> None:
    """4.7d 的對照組：條件不同就照寫入（去重只比正規化後的條件文字，不比相似度）。"""
    other = _disproof(condition="若客戶在 2026-12-31 前公告第二家基板供應商通過驗證，本敘事的量的賭注不成立")
    out = _write(tmp_path, _record(disproof=[_disproof(), other]), _ctx())
    assert len(out["registered"]) == 2


def test_a_rewrite_supersedes_the_latest_brief_not_an_older_one(tmp_path: Path) -> None:
    """2026-10-08 failure log #56（讀圖那一側的對稱面）：換版只取代最新那一筆；取代更舊的一版拒收、說出最新是哪一筆。"""
    from alpha.providers.briefs import append_brief_record

    t0 = datetime(2026, 10, 8, tzinfo=timezone.utc)
    first = _record(state="pass", reason="不要：測試第一版", stamp=t0)
    append_brief_record(first, directory=tmp_path)
    second = _record(state="pass", reason="不要：測試第二版", supersedes=first["brief_id"], stamp=t0 + timedelta(hours=1))
    append_brief_record(second, directory=tmp_path)
    stale = _record(state="pass", reason="不要：測試第三版", supersedes=first["brief_id"], stamp=t0 + timedelta(hours=2))
    with pytest.raises(ContractViolation, match=second["brief_id"]):
        append_brief_record(stale, directory=tmp_path)
    append_brief_record(_record(state="pass", reason="不要：測試第三版", supersedes=second["brief_id"],
                                stamp=t0 + timedelta(hours=2)), directory=tmp_path)
    records, _ = read_brief_records(T, directory=tmp_path)
    assert len(records) == 3, "被拒收的那一筆沒有寫進 ledger"


def test_retracting_a_v2_closes_its_active_watches(tmp_path: Path) -> None:
    ctx = _ctx()
    first = _write(tmp_path, _record(), ctx)
    watch = ctx.watches["watches"][0]
    target = read_brief_records(T, directory=tmp_path / "briefs")[0][0]
    retract = brief_record(company_id=CO, ticker=T, created_at=datetime.now(timezone.utc) + timedelta(seconds=1),
                           slots=[{"key": s.key, "text": s.text, "evidence_refs": list(s.evidence_refs)} for s in target.slots],
                           supersedes_id=first["brief_id"], retracted=True, record_version=target.record_version,
                           rides=[r.as_dict() for r in target.rides], disproof=[d.as_dict() for d in target.disproof],
                           answers=target.answers.as_dict(), candidate_state=target.candidate_state.as_dict())
    _write(tmp_path, retract, ctx)
    assert watch["status"] == "consumed" and watch["closed"]["note"].startswith("retracted by")


def test_stale_low_counts_as_current(tmp_path: Path) -> None:
    _write(tmp_path, _record(), _ctx(status="stale_low"))


def test_priced_unmeasurable_only_when_the_card_cannot_answer(tmp_path: Path) -> None:
    """修訂 A9（2026-12-09 舊尺全拆）：已定價答量不到只看三條線卡——有卡而 ② 算得出來就拒收；② 算不出來、沒卡、
    沒載入照收；舊尺的稽核行有值不再讓量不到非法；卡的帳讀不到 fail closed。"""
    rec = _record(answers={"priced_in": "unmeasurable", "in_numbers": "yes"})
    with pytest.raises(ContractViolation, match="照卡寫已定價那一格"):
        _write(tmp_path, rec, _ctx(card=CARD_OK))
    _write(tmp_path / "gone", rec, _ctx(card=CARD_GONE))
    _write(tmp_path / "none", rec, _ctx(card=NO_CARD))
    _write(tmp_path / "unloaded", rec, _ctx())
    _write(tmp_path / "old_ruler", rec, _ctx(tq=_tq()))               # 自家三年與組中位數都有值——不再算數
    with pytest.raises(ContractViolation, match="fail closed"):
        _write(tmp_path / "unreadable", rec, _ctx(card=CARD_UNREADABLE))


def test_open_answering_priced_needs_the_card_to_answer(tmp_path: Path) -> None:
    """failure log #131 的對稱面（修訂 A9 改看三條線卡）：可開答 yes／no 而卡的 ② 算不出來就拒收（候選板每天用同一個
    函式重驗）；卡算得出來、沒卡都照收；不是可開不擋；舊尺的稽核行全部缺席不再擋。"""
    with pytest.raises(ContractViolation, match="open：已定價答 yes，但三條線卡的 ② 算不出來"):
        _write(tmp_path, _record(), _ctx(card=CARD_GONE))
    with pytest.raises(ContractViolation, match="open：已定價答 no，但三條線卡的 ② 算不出來"):
        _write(tmp_path, _record(answers={"priced_in": "no", "in_numbers": "yes"}), _ctx(card=CARD_GONE))
    _write(tmp_path / "ok", _record(), _ctx(card=CARD_OK))
    _write(tmp_path / "none", _record(), _ctx(card=NO_CARD))
    _write(tmp_path / "pass", _record(state="pass", reason="換得掉"), _ctx(card=CARD_GONE))
    all_absent = _tq(own_history_pctile="upstream_unavailable", cohort_median="not_yet_recorded",
                     rel_return_30d="not_yet_recorded", rel_return_90d="not_yet_recorded")
    _write(tmp_path / "old_ruler", _record(), _ctx(tq=all_absent))


@pytest.mark.parametrize("slot, text", [
    ("priced", "已定價：自家三年 {own_history_basis} 的第 {own_history_pctile} 百分位。"),
    ("priced", "已定價：組中位數 {cohort_median}。"),
    ("wmbt", "必須為真：倍數回到自家三年的中段。"),
    ("reason", "不要：不是因為非邊緣，是層換得掉"),
    ("reason", "缺 X：structural_score_q1 是 null、不在瓶頸排序內"),   # 9D.7：AEHR 頁那一句的寫法
    ("wmbt", "必須為真：瓶頸排序回到前段。"),
])
def test_retired_rule_marks_are_refused_in_every_slot_and_the_reason(tmp_path: Path, slot, text) -> None:
    """修訂 A9 ⑮：舊尺的 placeholder、「自家三年」、「非邊緣」新寫一律拒收（任何一格與候選理由）；舊紀錄照讀。
    9D.7 起「瓶頸排序」「structural_score」（Phase 0 退役的跨檔排序與它的分數）同一張表。"""
    rec = (_record(state="pass", reason=text) if slot == "reason" else _record(slots=_slots(**{slot: text})))
    assert parse_brief_record(rec).brief_id == rec["brief_id"]                 # 型別層照收（舊紀錄照讀）
    with pytest.raises(ContractViolation, match="退役|舊尺|已拆的邊緣門檻"):
        _write(tmp_path, rec, _ctx())


def test_in_numbers_yes_must_cite_a_placeholder_that_has_a_value(tmp_path: Path) -> None:
    """2026-10-14：{in_numbers_latest}（營收年增）與 {in_numbers_mix_latest}（占比）拆開後的補償控制（L15）——只有占比序列的
    公司答 yes 卻引用年增，印出來是（尚無）；型別層兩個都收（舊紀錄照讀），寫入端要引用到有值的那個。"""
    mix_only = _tq(cohort_median="not_yet_recorded", rel_return_30d="not_yet_recorded", rel_return_90d="not_yet_recorded")
    mix_only["in_numbers"] = [
        {"key": "in_numbers_series", "value": None, "absence_kind": "upstream_unavailable"},
        {"key": "in_numbers_mix_series", "value": [{"as_of": "2026-06-30", "revenue_mix": {"a": 0.6}}], "absence_kind": None}]
    with pytest.raises(ContractViolation, match="在稽核區沒有值.*in_numbers_mix_latest"):
        _write(tmp_path, _record(), _ctx(tq=mix_only))                # 預設那格引用 {in_numbers_latest}
    mix_slot = _slots(position="Microelectronics 占營收 {in_numbers_mix_latest}（{in_numbers_mix_as_of}）。")
    _write(tmp_path / "b", _record(slots=mix_slot), _ctx(tq=mix_only))
    rec = _record(slots=mix_slot)                                     # 型別層：只引用占比也算有引用
    with pytest.raises(ContractViolation, match="有值的是 \\{in_numbers_latest\\}"):
        _write(tmp_path / "c", rec, _ctx())                           # 反過來：只有營收序列卻引用占比，一樣拒收


def test_relative_group_return_stays_off_the_first_screen(tmp_path: Path) -> None:
    """2026-09-30 使用者定案（plan §14 #43／#44）：相對組漲幅只在稽核區，不上首屏。

    ①首屏字彙沒有它——寫進任何一格都拒收；②它有值時不再強迫已定價那格引用它（原本兩頭都擋：寫入端要引用、
    型別層又不收，組內 15 檔的敘事寫不進去）；③它有值不讓 unmeasurable 變非法——那一題的主參照是自家歷史。"""
    from alpha.narrative.contracts import placeholder_vocab

    # 直接守字彙：格式檢查今天也會擋帶數字的鍵，但那是另一條規則——不能讓這條靠它（變異實測過會空轉）。
    assert not {"rel_return_30d", "rel_return_90d"} & set(placeholder_vocab(RECORD_VERSION_V2))
    for slot in ("priced", "wmbt"):
        with pytest.raises(ContractViolation):
            _record(slots=_slots(**{slot: "{own_history_pctile}，相對組 {rel_return_30d}"}))
    only_rel = _tq(cohort_median="not_yet_recorded")                  # 相對組漲幅兩行有值、組中位數缺席
    _write(tmp_path, _record(), _ctx(tq=only_rel))                    # 已定價那格沒引用相對漲幅 → 照樣寫得進去
    absent_main = _tq(own_history_pctile="upstream_unavailable", cohort_median="upstream_unavailable")
    _write(tmp_path / "b", _record(answers={"priced_in": "unmeasurable", "in_numbers": "yes"}),
           _ctx(tq=absent_main))


def test_declared_history_not_comparable_is_what_the_writer_checks_unmeasurable_against(tmp_path: Path) -> None:
    """R2-a N3（Step 3.6 接上）：宣告「歷史不可比」→ 寫入端用宣告後重算的三題驗 unmeasurable。修訂 A9 起已定價不看三題
    （只看三條線卡），重算照接、驗的是出現在數字裡那一題。"""
    rec = _record(answers={"priced_in": "yes", "in_numbers": "unmeasurable"},
                  history_not_comparable={"since": "2026-01-01", "reason": "剛轉型：營收結構換了", "source": "self"})
    plain = _ctx()                                                    # 營收序列那一行有值、沒有重算 → 拒收
    with pytest.raises(ContractViolation, match="量得到就要答"):
        _write(tmp_path, rec, plain)
    seen = []
    declared = _ctx()
    declared.three_questions_reload = lambda hnc: (seen.append(hnc), _tq(
        in_numbers_series="insufficient_evidence", cohort_median="not_yet_recorded",
        rel_return_30d="not_yet_recorded", rel_return_90d="not_yet_recorded"))[1]
    _write(tmp_path, rec, declared)
    assert seen and seen[0]["since"] == "2026-01-01"


def test_missing_must_point_at_this_companys_active_wake_brief_watch(tmp_path: Path) -> None:
    ctx = _ctx()
    mine = _wake_brief(ctx)
    other = _wake_brief(ctx, company=OTHER)
    thesis = ew.add_watch(ctx.watches, kind=ew.SEMANTIC_KIND, disproof_ref="thesis:m.md#1", source_ref="thesis:m.md#1",
                          expires=FAR, entities=[CO], condition="x" * 30, check_frequency="每季", action_48h="複查")
    for wid, message in ((other["watch_id"], "wake_brief=co:axt"), (thesis["watch_id"], "wake_brief=co:axt"),
                         ("ew_nope", "不存在")):
        with pytest.raises(ContractViolation, match=message):
            _write(tmp_path, _record(state="missing", watch_id=wid), ctx)
    mine["status"] = "consumed"
    with pytest.raises(ContractViolation, match="不是 active"):
        _write(tmp_path, _record(state="missing", watch_id=mine["watch_id"]), ctx)
    fresh = _wake_brief(ctx)
    _write(tmp_path, _record(state="missing", watch_id=fresh["watch_id"]), ctx)


def test_missing_after_filing_needs_a_live_brief_watch_and_an_ack_for_the_old_one(tmp_path: Path) -> None:
    """奇鋐 12/30：新公告叫醒舊問，同公司的線索等待不能接手敘事。"""
    ctx = _ctx()
    old = _wake_brief(ctx, kind="entity_filing_signal")
    first = _write(tmp_path, _record(state="missing", watch_id=old["watch_id"]), ctx)
    old.update(status="fired", consumed_leads=["lead_filing"])
    lead = ew.add_watch(ctx.watches, kind="entity_filing_signal", wake_lead="lead_filing",
                        expires=FAR, entities=[CO])
    ack = {"watch_id": old["watch_id"], "disposition": "still_holds",
           "note": "公告僅證實法人設立，客戶仍未具名。"}

    def revision(watch, acks):
        return _record(supersedes=first["brief_id"], state="missing", watch_id=watch["watch_id"], acks=acks)

    before = copy.deepcopy(ctx.watches)
    for watch, message in ((old, "不是 active"), (lead, f"wake_brief={CO}")):
        with pytest.raises(ContractViolation, match=message):
            _write(tmp_path, revision(watch, [ack]), ctx)
    assert ctx.watches == before

    fresh = _wake_brief(ctx, kind="entity_filing_signal")
    with pytest.raises(ContractViolation, match="acknowledged_touched 沒處置"):
        _write(tmp_path, revision(fresh, []), ctx)
    records, errors = read_brief_records(T, directory=tmp_path / "briefs")
    assert not errors and [b.brief_id for b in records] == [first["brief_id"]]
    assert old["status"] == "fired" and fresh["status"] == "active"

    result = _write(tmp_path, revision(fresh, [ack]), ctx)
    records, errors = read_brief_records(T, directory=tmp_path / "briefs")
    assert not errors and [b.brief_id for b in records] == [first["brief_id"], result["brief_id"]]
    assert records[-1].candidate_state.watch_id == fresh["watch_id"]
    saved = {w["watch_id"]: w for w in ew.load_watches(tmp_path / "w.json")["watches"]}
    closed = saved[old["watch_id"]]
    assert closed["status"] == "consumed" and closed["closed"]["brief_id"] == result["brief_id"]
    assert closed["closed"]["disposition"] == ack["disposition"]
    assert saved[lead["watch_id"]]["status"] == "active"
    assert [wid for wid, w in saved.items() if w.get("wake_brief") == CO and w["status"] == "active"] == [
        fresh["watch_id"]]


def test_a_condition_already_watched_is_linked_not_registered_twice(tmp_path: Path) -> None:
    ctx = _ctx()
    cond = "若客戶在 2026-12-31 前改用第二家基板供應商則單一來源的論點不成立並需要重讀"
    existing = ew.add_watch(ctx.watches, kind=ew.SEMANTIC_KIND, disproof_ref=f"reading:{READ}#1",
                            source_ref=f"reading:{READ}#1", expires=FAR, entities=[CO], condition=cond,
                            check_frequency="每季", action_48h="重讀", node="tech:x")
    with pytest.raises(ContractViolation, match="只填 link_source_ref"):
        _write(tmp_path, _record(disproof=[_disproof(condition=cond, source=READ)]), ctx)
    out = _write(tmp_path, _record(disproof=[_disproof(condition=cond, source=READ,
                                                       link_source_ref=existing["source_ref"])]), ctx)
    assert out["registered"] == [] and out["linked"] == [existing["source_ref"]]
    assert len(ctx.watches["watches"]) == 1          # 搬讀圖反證不產生第二筆 watch


def test_a_condition_already_watched_by_a_layer_note_is_linked_too(tmp_path: Path) -> None:
    """2026-10-07 S4a（R2 M10）：層說明主張在盯的條件——敘事同條件只准連結，不登第二筆（同一條件會被叫醒兩次）。"""
    ctx = _ctx()
    cond = "若任一 IDM 公告自建磊晶產能足以自給、不再外包磊晶，則外包磊晶放量的論點不成立並需要重讀"
    ref = "layer_note:ln_aaaaaaaaaaaaaaaa#1"
    existing = ew.add_watch(ctx.watches, kind=ew.SEMANTIC_KIND, disproof_ref=ref, source_ref=ref, expires=FAR,
                            entities=[CO], condition=cond, check_frequency="每季", action_48h="重讀",
                            node="mat:inp_epiwafer")
    with pytest.raises(ContractViolation, match="只填 link_source_ref"):
        _write(tmp_path, _record(disproof=[_disproof(condition=cond, source=READ)]), ctx)
    out = _write(tmp_path, _record(disproof=[_disproof(condition=cond, source=READ,
                                                       link_source_ref=existing["source_ref"])]), ctx)
    assert out["registered"] == [] and out["linked"] == [ref]
    assert len(ctx.watches["watches"]) == 1


def test_open_is_refused_while_an_attributed_watch_waits_for_judgment(tmp_path: Path) -> None:
    ctx = _ctx()
    w = ew.add_watch(ctx.watches, kind=ew.SEMANTIC_KIND, disproof_ref=f"reading:{READ}#2",
                     source_ref=f"reading:{READ}#2", expires=FAR, entities=[OTHER],
                     condition="讀圖反證：客戶端出現第二家供應商並通過驗證", check_frequency="每季",
                     action_48h="重讀", node="tech:x")
    w["status"] = "fired"
    with pytest.raises(ContractViolation, match="醒來待判"):
        _write(tmp_path, _record(), ctx)


# ---------------------------------------------------------------------------
# 換版、撤回、處置
# ---------------------------------------------------------------------------

#: 換版時改了字的反證（日期往後）——條件文字不同，舊的照舊收、新的另登（沿用只認逐字相同，2026-11-27）
_CHANGED = "若 JX 在 2027-03-31 前宣布新產能投產則供給缺口消失，本敘事的量的賭注不成立"
_SUMITOMO = "若住友在 2026-12-31 前宣布六吋 InP 量產則量的論點削弱"


def test_supersede_closes_only_active_watches_and_the_next_write_must_acknowledge(tmp_path: Path) -> None:
    ctx = _ctx()
    first = _write(tmp_path, _record(disproof=[_disproof(), _disproof(condition=_SUMITOMO)]), ctx)
    w1, w2 = ctx.watches["watches"]
    w2["status"] = "fired"                                   # 第二條醒了
    assert classify_watch(w2) == "narrative_rewrite"
    with pytest.raises(ContractViolation, match="acknowledged_touched 沒處置"):
        _write(tmp_path, _record(supersedes=first["brief_id"], disproof=[_disproof(condition=_CHANGED)]), ctx)
    second = _write(tmp_path, _record(supersedes=first["brief_id"], disproof=[_disproof(condition=_CHANGED)], acks=[
        {"watch_id": w2["watch_id"], "disposition": "thesis_changed", "note": "住友 9/30 公告量產，已改寫量的賭注"}]), ctx)
    assert w1["status"] == "consumed" and w1["closed"]["note"].startswith("superseded")
    assert w2["status"] == "consumed" and w2["judgment"]["handled"]["verb"] == "thesis_changed"
    assert "quote" not in w2["judgment"]                      # R2-a C5：作者 note 不是文件逐字，不得進 quote（L12／L18）
    assert w2["judgment"]["note"].startswith("住友")
    assert second["registered"] and second["relinked"] == []


def test_scheduled_rewrite_appends_research_and_updates_only_brief_watches(tmp_path, monkeypatch):
    from engine_b import writer_lock as lock
    from engine_b.narrative_watches import link_breaks

    ctx = _ctx(lifecycle={"other": {"status": "active"}})
    ref = f"reading:{READ}#1"
    watched = ew.add_watch(ctx.watches, kind=ew.SEMANTIC_KIND, disproof_ref=ref, source_ref=ref,
                           expires=FAR, entities=[CO], condition=_SUMITOMO, check_frequency="每季",
                           action_48h="重讀", node="tech:x")
    linked = _disproof(condition=_SUMITOMO, source=READ, link_source_ref=ref)
    first = _write(tmp_path, _record(disproof=[_disproof(), linked]), ctx)
    original = Path(first["path"]).read_bytes()
    external = _wake_brief(ctx, company=OTHER)
    untouched = copy.deepcopy(external)
    monkeypatch.setenv(lock.OWNER_ENV, lock.DRAIN_OWNER)
    monkeypatch.setenv(lock.BORROW_ENV, "test-borrow")
    # 重讀後舊條件已收掉。先驗照抄會失敗，再依新讀圖換版。
    current = "sr_" + "b" * 16
    ctx.reading_rows[0]["reading_id"] = current
    ctx.readings_by_id[current] = _reading()
    watched["status"] = "consumed"
    with pytest.raises(ContractViolation, match="現行讀圖") as exc:
        _write(tmp_path, _record(supersedes=first["brief_id"], disproof=[linked]), ctx)
    assert "沒有在盯的 watch" in str(exc.value)
    assert Path(first["path"]).read_bytes() == original
    slots = _slots(wmbt="必須為真：客戶採用六吋規格，若客戶改採其他規格就重看。")
    slots["our_bet"]["text"] = "押六吋基板出貨，供給仍追不上客戶的需求。"
    second = _write(tmp_path, _record(author=lock.DRAIN_OWNER, supersedes=first["brief_id"],
                                      rides=[{"node": "tech:x", "unit": "layer", "reading_id": current}],
                                      slots=slots, disproof=[_disproof(condition=_CHANGED)]), ctx)
    records, errors = read_brief_records(T, directory=tmp_path / "briefs")
    assert not errors and [r.brief_id for r in records] == [first["brief_id"], second["brief_id"]]
    assert Path(second["path"]).read_bytes().startswith(original)
    assert records[-1].author == lock.DRAIN_OWNER and not records[-1].restates
    assert records[-1].rides[0].reading_id == current
    assert link_breaks(records[:1], watches=ctx.watches["watches"])[0]["reason"] == "closed"
    assert not link_breaks(records[-1:], watches=ctx.watches["watches"])
    assert second["consumed"] == first["registered"] and len(second["registered"]) == 1
    assert ctx.watches["watches"][-1]["expires"] == FAR
    assert external == untouched and ctx.lifecycle == {"other": {"status": "active"}}


def test_a_rewrite_keeps_the_watch_of_a_condition_that_did_not_change(tmp_path: Path) -> None:
    """2026-11-27 使用者「沿用編號直接做完吧」：條件逐字相同的反證改掛到新版——id 不變、不收舊開新；位置變了照文字對
    （舊第 2 條成了新第 1 條）；條件改了字的照舊收舊開新。"""
    ctx = _ctx()
    first = _write(tmp_path, _record(disproof=[_disproof(), _disproof(condition=_SUMITOMO)]), ctx)
    w1, w2 = ctx.watches["watches"]
    second = _write(tmp_path, _record(supersedes=first["brief_id"],
                                      disproof=[_disproof(condition=_SUMITOMO), _disproof(condition=_CHANGED)]), ctx)
    new = second["brief_id"]
    assert second["relinked"] == [w2["watch_id"]] and len(second["registered"]) == 1
    assert w2["status"] == "active" and w2["source_ref"] == w2["disproof_ref"] == f"brief:{new}#1"
    assert w2["relinks"][-1]["from"] == f"brief:{first['brief_id']}#2" and w2["relinks"][-1]["to"] == f"brief:{new}#1"
    assert w2["note"].startswith(f"敘事 {new}") and w2["quote_locator"].startswith("narrative disproof[1]")
    assert w1["status"] == "consumed" and second["consumed"] == [w1["watch_id"]]
    assert len(ctx.watches["watches"]) == 3                 # 只多了改字的那一條


def test_a_kept_condition_takes_the_new_versions_dates_and_remembers_the_old_ones(tmp_path: Path) -> None:
    """沿用的條件照新版的到期日與頻率走（先照登記同一套規則驗），舊值記在 `relinks[].previous`。"""
    ctx = _ctx()
    first = _write(tmp_path, _record(), ctx)
    (watch,) = ctx.watches["watches"]
    later = (TODAY + timedelta(days=300)).isoformat()
    second = _write(tmp_path, _record(supersedes=first["brief_id"],
                                      disproof=[_disproof(expires=later, check_frequency="每月")]), ctx)
    assert second["relinked"] == [watch["watch_id"]] and second["registered"] == [] and second["consumed"] == []
    assert watch["expires"] == later and watch["check_frequency"] == "每月"
    previous = watch["relinks"][-1]["previous"]
    assert previous["expires"] == FAR and previous["check_frequency"] == "每季" and "condition" not in previous


def test_a_woken_watch_is_not_kept_it_still_has_to_be_acknowledged(tmp_path: Path) -> None:
    """醒來（fired）的舊 watch 是上一段的處置工作，不沿用：照舊要在 `acknowledged_touched` 處置，新版另登一條。"""
    ctx = _ctx()
    first = _write(tmp_path, _record(), ctx)
    (watch,) = ctx.watches["watches"]
    watch["status"] = "fired"
    second = _write(tmp_path, _record(supersedes=first["brief_id"], acks=[
        {"watch_id": watch["watch_id"], "disposition": "still_holds", "note": "叫醒它的文件與這條無關，條件照舊"}]), ctx)
    assert second["relinked"] == [] and len(second["registered"]) == 1 and watch["status"] == "consumed"


def test_a_kept_condition_still_passes_the_registration_rules(tmp_path: Path) -> None:
    """沿用不能比新登記寬：新版的值過不了登記規則（例：牽涉誰寫成代號、沒有 co:*），一樣在 append 之前拒收。"""
    ctx = _ctx()
    first = _write(tmp_path, _record(), ctx)
    (watch,) = ctx.watches["watches"]
    from engine_b.narrative_watches import _relink_same_condition

    item = SimpleNamespace(condition=watch["condition"], check_frequency="每季", action_48h="重寫敘事",
                           entities=["AXTI"], expires=TODAY + timedelta(days=100))
    with pytest.raises(ew.EventWatchError, match="co:"):
        _relink_same_condition(ctx.watches, older=[first["brief_id"]], ref="brief:ib_next#1", item=item,
                               confirm=False, quote_locator="q", note="n", brief_id="ib_next", claimed=set())
    assert watch["source_ref"] == f"brief:{first['brief_id']}#1" and "relinks" not in watch


def test_retraction_never_keeps_a_watch(tmp_path: Path) -> None:
    """撤回不沿用：舊版還在等的全收（沿用只發生在換新版）。"""
    ctx = _ctx()
    first = _write(tmp_path, _record(), ctx)
    (watch,) = ctx.watches["watches"]
    target = read_brief_records(T, directory=tmp_path / "briefs")[0][0]
    retract = brief_record(company_id=CO, ticker=T, created_at=datetime.now(timezone.utc) + timedelta(seconds=1),
                           slots=[{"key": s.key, "text": s.text, "evidence_refs": list(s.evidence_refs)} for s in target.slots],
                           supersedes_id=first["brief_id"], retracted=True, record_version=target.record_version,
                           rides=[r.as_dict() for r in target.rides], disproof=[d.as_dict() for d in target.disproof],
                           answers=target.answers.as_dict(), candidate_state=target.candidate_state.as_dict())
    out = _write(tmp_path, retract, ctx)
    assert out["relinked"] == [] and watch["status"] == "consumed" and "relinks" not in watch


def test_a_past_expiry_brief_watch_not_yet_marked_by_daily_is_not_swallowed_by_supersede(tmp_path: Path) -> None:
    """R2-a C4：daily 還沒跑時，已過 expires 的 `brief:` watch 仍是 active——換版不得把它當「還在等」收掉。"""
    ctx = _ctx()
    first = _write(tmp_path, _record(), ctx)
    watch = ctx.watches["watches"][0]
    watch["expires"] = (TODAY - timedelta(days=1)).isoformat()
    assert watch["status"] == "active"
    with pytest.raises(ContractViolation, match="acknowledged_touched 沒處置"):
        _write(tmp_path, _record(supersedes=first["brief_id"]), ctx)
    _write(tmp_path, _record(supersedes=first["brief_id"], acks=[
        {"watch_id": watch["watch_id"], "disposition": "retired", "note": "條件已過期、本版不再依賴"}]), ctx)
    assert watch["status"] == "expired" and watch["expiry_resolution"]["kind"] == "narrative_rewritten"
    assert "closed" not in watch                              # 不是被換版 consumed 掉的


@pytest.mark.parametrize("change", ["until_arrived", "past_expiry"])
def test_candidate_state_refuses_a_wait_that_has_already_woken_or_expired_by_date(tmp_path: Path, change) -> None:
    """R2-a C4：`candidate_state` 不得指向一筆照日期已醒／已到期、只是 daily 還沒標記的 watch。"""
    ctx = _ctx()
    w = _wake_brief(ctx)
    if change == "until_arrived":
        w["until"] = TODAY.isoformat()
    else:
        w["expires"] = (TODAY - timedelta(days=1)).isoformat()
    with pytest.raises(ContractViolation, match="不是 active"):
        _write(tmp_path, _record(state="missing", watch_id=w["watch_id"]), ctx)


def test_retract_does_not_swallow_a_touched_watch_and_rewriting_after_retract_still_acknowledges(tmp_path: Path) -> None:
    ctx = _ctx()
    first = _write(tmp_path, _record(), ctx)
    watch = ctx.watches["watches"][0]
    watch["status"] = "consumed"
    watch["judgment"] = {"touches": "yes", "handled": None, "note": "n", "quote": "q"}
    target = read_brief_records(T, directory=tmp_path / "briefs")[0][0]
    retract = brief_record(company_id=CO, ticker=T, created_at=datetime.now(timezone.utc) + timedelta(seconds=1),
                           slots=[{"key": s.key, "text": s.text, "evidence_refs": list(s.evidence_refs)} for s in target.slots],
                           supersedes_id=first["brief_id"], retracted=True, record_version=target.record_version,
                           rides=[r.as_dict() for r in target.rides], disproof=[d.as_dict() for d in target.disproof],
                           answers=target.answers.as_dict(), candidate_state=target.candidate_state.as_dict())
    _write(tmp_path, retract, ctx)
    assert watch["judgment"]["handled"] is None               # 撤回不吞觸及
    with pytest.raises(ContractViolation, match="acknowledged_touched 沒處置"):
        _write(tmp_path, _record(stamp=datetime.now(timezone.utc) + timedelta(seconds=2)), ctx)
    _write(tmp_path, _record(stamp=datetime.now(timezone.utc) + timedelta(seconds=3), acks=[
        {"watch_id": watch["watch_id"], "disposition": "still_holds", "note": "判定後確認條件其實沒發生"}]), ctx)
    assert watch["judgment"]["handled"]["verb"] == "still_holds"


def test_a_watch_registration_failure_is_refused_before_the_ledger_is_touched(tmp_path: Path) -> None:
    """R2-a C1：條件不到 20 字的反證過得了契約與寫入前提，但 `add_watch` 會拒——必須在 append 之前拒收。"""
    ctx = _ctx()
    before = copy.deepcopy(ctx.watches)
    with pytest.raises(ContractViolation, match="預演失敗"):
        _write(tmp_path, _record(disproof=[_disproof(condition="JX 宣布新產能投產")]), ctx)
    assert read_brief_records(T, directory=tmp_path / "briefs")[0] == []
    assert ctx.watches == before and not (tmp_path / "w.json").exists()
    _write(tmp_path, _record(), ctx)                          # 修好之後同一家照常寫得進去


def test_open_fails_closed_when_the_thesis_lifecycle_cannot_be_read(tmp_path: Path) -> None:
    """R2-a C3：lifecycle 讀不到＝thesis 來源的 watch 歸屬不到本檔，醒來待判也擋不住——可開要 fail closed。"""
    ctx = _ctx()
    ctx.lifecycle = None
    with pytest.raises(ContractViolation, match="lifecycle 讀不到"):
        _write(tmp_path, _record(), ctx)
    _write(tmp_path, _record(state="pass", reason="換得掉"), ctx)   # 只擋可開


def test_rerunning_the_same_record_does_not_register_twice(tmp_path: Path) -> None:
    ctx = _ctx()
    rec = _record()
    _write(tmp_path, rec, ctx)
    with pytest.raises(ContractViolation, match="重複"):
        _write(tmp_path, rec, ctx)
    assert len(ctx.watches["watches"]) == 1


def test_new_v1_writes_are_refused(tmp_path: Path) -> None:
    v1 = brief_record(company_id=CO, ticker=T, slots={k: {"text": "x", "evidence_refs": ["e"]} for k in
                      ("demand", "supply", "bottleneck", "market_view", "our_bet", "if_right_if_wrong", "when")})
    with pytest.raises(ContractViolation, match="一律 v2"):
        _write(tmp_path, v1, _ctx())


# ---------------------------------------------------------------------------
# wake_brief 的兩條路、歸屬
# ---------------------------------------------------------------------------

def test_a_wake_brief_date_watch_fires_into_narrative_rewrite_not_hypothesis_check() -> None:
    data = {"watches": []}
    w = ew.add_watch(data, kind="date", wake_brief=CO, until=TODAY.isoformat(), expires=FAR)
    fired = ew.check_watches(data, today=TODAY)
    assert fired and w["status"] == "fired"
    assert classify_watch(w) == "narrative_rewrite" != "fired_hypothesis_check"
    assert ew.wake_target(w)["kind"] == "brief"


def test_an_expired_wake_brief_is_rewrite_class_and_never_mints_a_watch_decision() -> None:
    data = {"watches": []}
    w = ew.add_watch(data, kind="entity_filing_signal", wake_brief=CO, entities=[CO],
                     expires=(TODAY - timedelta(days=1)).isoformat())
    ew.mark_expired(data, today=TODAY)
    assert w["status"] == "expired" and ew.expiry_class(w) == "rewrite" != "decision"
    assert classify_watch(w) == "narrative_rewrite"
    assert ew.expiry_counters(data, today=TODAY)["expiry_rewrite_pending"] == 1


def test_wake_brief_is_exclusive_and_limited_to_its_kinds() -> None:
    data = {"watches": []}
    with pytest.raises(ew.EventWatchError):
        ew.add_watch(data, kind="date", wake_brief=CO, wake_pq2=5, until=FAR, expires=FAR)
    with pytest.raises(ew.EventWatchError):
        ew.add_watch(data, kind="fact_verification", wake_brief=CO, fact="x", entities=[CO], expires=FAR)
    with pytest.raises(ew.EventWatchError):
        ew.add_watch(data, kind="date", wake_brief="co:not_a_company", until=FAR, expires=FAR)


def test_attribution_is_by_source_not_by_entities_or_candidate_state() -> None:
    watches = [
        {"watch_id": "a", "source_ref": "thesis:thesis/axt.md#3", "entities": ["co:jx_advanced_metals"]},
        {"watch_id": "b", "source_ref": "reading:sr_other#1", "entities": [CO]},        # entities 有本檔、來源不是
        {"watch_id": "c", "wake_brief": CO},
        {"watch_id": "d", "wake_brief": OTHER},
        {"watch_id": "e", "source_ref": "brief:ib_x#1"},
    ]
    lifecycle = {"axt_inp": {"ticker": T, "memo": "thesis/axt.md", "status": "active"}}
    got = {w["watch_id"] for w in attributed_watches(CO, T, watches=watches, lifecycle=lifecycle, brief_ids=["ib_x"])}
    assert got == {"a", "c", "e"}


def test_the_narrative_rewrite_segment_has_a_consumer_that_mentions_it() -> None:
    seg = SEGMENT_BY_KEY["narrative_rewrite"]
    assert seg.cost == "research" and "research-drain" in seg.consumer
    skill = (Path(__file__).resolve().parents[1] / "skills" / "research-drain" / "SKILL.md").read_text(encoding="utf-8")
    assert "narrative_rewrite" in skill and "acknowledged_touched" in skill
    rewrite = skill.split("python -m alpha brief <T> --add spec.json", 1)[1].split("- ⓓ", 1)[0]
    assert all(term in rewrite for term in ("A3 研究敘事", "supersedes_id", "獨立 thesis", "人工核准"))


def test_disproof_counts_counts_new_narrative_conditions_once_and_links_not_at_all() -> None:
    from engine_b.disproof import disproof_counts

    brief = parse_brief_record(_record(disproof=[_disproof(), _disproof(
        condition="讀圖反證：客戶改用第二家供應商並通過驗證（連結既有）", link_source_ref=f"reading:{READ}#1")]))
    watches = [{"watch_id": "w1", "kind": ew.SEMANTIC_KIND, "status": "active",
                "source_ref": f"brief:{brief.brief_id}#1", "condition": brief.disproof[0].condition}]
    counts = disproof_counts(watches, lifecycle={}, readings={}, briefs=[brief])
    assert counts["expected"] == 1 and counts["watching"] == 1 and counts["unwatched"] == 0


def test_a_raw_excerpt_ref_must_point_to_a_file(tmp_path: Path) -> None:
    """批次二 E12（failure log #50）：`library/raw/<檔名>` 引用寫入時要指得回檔（證據清單照這個路徑列）。"""
    slots = _slots()
    slots["position"]["evidence_refs"] = ["graph://x", "library/raw/__no_such_short_check_excerpt__.txt"]
    with pytest.raises(ContractViolation, match="library/raw 找不到"):
        _write(tmp_path, _record(slots=slots), _ctx())


# ---------------------------------------------------------------------------
# 量級（選填格；2026-11-18 使用者「量獨立一個」）
# ---------------------------------------------------------------------------

_MAGNITUDE = ("①成長拆解：量、價、組合各占多少——無法量：沒揭露片數。②量的天花板：基期 × 產能倍數 × 單價 × 稼動率，"
              "約是近四季營收 {revenue_ttm} 的 4 倍。③供給時鐘：別家新產能 2027 下半年開出。"
              "④兩因子並排：天花板 4 倍｜現價買到 FY2027 的共識（三條線卡 ②），不相乘。")


def _with_magnitude(text: str = _MAGNITUDE) -> dict:
    slots = _slots()
    slots["magnitude"] = {"text": text, "evidence_refs": ["graph://x"]}
    return slots


def test_magnitude_is_optional_and_old_versions_without_it_still_parse() -> None:
    assert parse_brief_record(_record()).slot("magnitude") is None          # 沒寫照收（選填）
    with_it = parse_brief_record(_record(slots=_with_magnitude()))
    assert with_it.slot("magnitude").text == _MAGNITUDE
    keys = [s.key for s in with_it.slots]
    assert keys.index("what_must_be_true") < keys.index("magnitude") < keys.index("when")    # 前因後果的順序


def test_seven_required_slots_are_still_required() -> None:
    slots = _with_magnitude()
    del slots["what_must_be_true"]
    with pytest.raises(ContractViolation, match="七格缺一不可"):
        _record(slots=slots)


def test_magnitude_refuses_the_current_price() -> None:
    with pytest.raises(ContractViolation, match="不得有現價"):
        _record(slots=_with_magnitude("天花板 4 倍，現價 {price}。"))


def test_magnitude_writes_and_refuses_an_undated_position_word(tmp_path: Path) -> None:
    out = _write(tmp_path, _record(slots=_with_magnitude()), _ctx())
    assert out["brief_id"]
    bad = _with_magnitude("④兩因子並排：天花板 4 倍｜倍數已在歷史高檔。")
    with pytest.raises(ContractViolation, match="位置結論"):
        _write(tmp_path / "again", _record(slots=bad), _ctx())
    # 沒講價格或倍數的句子不查（「產能利用率在高檔」講的是工廠，不是估值）
    ok = _with_magnitude("②量的天花板：產能利用率已在高檔，天花板約是近四季營收 {revenue_ttm} 的 4 倍。")
    _write(tmp_path / "third", _record(slots=ok), _ctx())
