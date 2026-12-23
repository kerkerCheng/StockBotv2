"""engine_b.impact（雷達精進 C1，2026-10-21）：一則 lead 碰到哪幾份敘事、讀圖、在盯條件——確定性、零 LLM。"""
from __future__ import annotations

import json
from types import SimpleNamespace as NS

import pytest

from engine_b import impact as im


def _co(cid, name, *aliases):
    return NS(company_id=cid, display_name=name, name_aliases=tuple(aliases))


COMPANIES = {c.company_id: c for c in (
    _co("co:kaori", "Kaori Heat Treatment Co., Ltd.", "Kaori"),
    _co("co:bloom", "Bloom Energy Corporation", "Bloom Energy"),
    _co("co:mtar", "MTAR Technologies Limited", "MTAR"),
    _co("co:hubco", "Hubco Corp.", "Hubco"),
)}


def _brief(ticker, cid, *, rides=(), slots=(("demand", "需求格沒有點名誰"),), disproof=()):
    return NS(brief_id=f"ib_{ticker}", ticker=ticker, company_id=cid,
              rides=tuple(NS(node=n, unit="layer", reading_id=rid) for n, rid in rides),
              slots=tuple(NS(key=k, text=t) for k, t in slots),
              disproof=tuple(NS(link_source_ref=r) for r in disproof))


READINGS = {
    "tech:hot_box": NS(reading_id="sr_hot", angles={
        "supply_side": (("co:mtar", "supplies_to", "tech:hot_box"),),
        "demand_side": (("co:bloom", "depends_on", "tech:hot_box"),)}),
    "tech:bphe": NS(reading_id="sr_bphe", angles={"supply_side": (("co:kaori", "supplies_to", "tech:bphe"),)}),
}
WATCHES = [
    {"watch_id": "ew_1", "kind": "semantic_condition", "status": "active", "entities": ["co:mtar"],
     "source_ref": "reading:sr_hot#1", "condition": "MTAR 熱箱份額下降"},
    {"watch_id": "ew_2", "kind": "semantic_condition", "status": "active", "entities": ["co:kaori"],
     "source_ref": "brief:ib_8996.TW#1", "condition": "高力 PHE 客戶流失", "condition_role": "confirm"},
]


def _ctx(briefs, *, watches=WATCHES, node_names=None, monkeypatch=None):
    return im.Context(briefs=list(briefs), readings=READINGS, watches=watches, companies=COMPANIES, shared=frozenset(),
                      node_names=node_names or {"tech:hot_box": "SOFC hot box (Hot Box)", "tech:bphe": "Brazed plate heat exchanger (BPHE)"},
                      lifecycle=None)


BRIEFS = [
    _brief("8996.TW", "co:kaori", rides=(("tech:bphe", "sr_bphe"),),
           slots=(("demand", "最大客戶是 Bloom Energy，占營收約三成"), ("position", "板式熱交換器"))),
    _brief("MTARTECH.NS", "co:mtar", rides=(("tech:hot_box", "sr_hot"),)),
    _brief("ZZZ", "co:zzz", rides=(("tech:hot_box", "sr_hot"),)),
]


def test_a_lead_touches_its_own_company_the_readings_it_sits_on_and_the_cells_that_name_it_in_that_order(monkeypatch) -> None:
    monkeypatch.setattr(im, "HUB_SHARE", 1.1)
    ctx = _ctx(BRIEFS)
    row = im.impact({"lead_id": "L1", "title": "MTAR wins larger SOFC hot box share from Bloom Energy"}, ctx)
    assert list(row["narratives"]) == ["MTARTECH.NS", "ZZZ", "8996.TW"]                      # own → rides → 只有某一格
    assert row["narratives"]["MTARTECH.NS"][0] == "own" and row["narratives"]["ZZZ"] == ["rides:tech:hot_box"]
    assert row["narratives"]["8996.TW"] == ["slot:demand<co:bloom>"]
    assert row["readings"] == {"tech:hot_box": ["co:bloom@demand_side", "co:mtar@supply_side", "name"]}
    assert [w["watch_id"] for w in row["watches"]] == ["ew_1"] and row["watches"][0]["role"] == "反證"
    assert row["watches"][0]["owners"] == ["MTARTECH.NS", "ZZZ"]       # 歸屬問 attributed_watches：騎 sr_hot 的兩份
    assert row["absence_kind"] is None


def test_given_and_scanned_entities_stay_in_two_columns(monkeypatch) -> None:
    monkeypatch.setattr(im, "HUB_SHARE", 1.1)
    row = im.impact({"lead_id": "L2", "title": "Kaori supplies Bloom Energy", "entities": {"company_ids": ["co:kaori"]},
                     "refs": {"radar_company_ids": ["co:mtar"]}}, _ctx(BRIEFS))
    assert row["entities_given"] == ["co:kaori", "co:mtar"] and row["entities_scanned"] == ["co:bloom"]


def test_a_hub_entity_is_only_counted_not_expanded(monkeypatch) -> None:
    """樞紐：單獨就碰到 ≥ HUB_SHARE 現行敘事——不展開，只印數字（不做會恆亮，L14-4）。"""
    many = [_brief(f"T{i}", f"co:t{i}", slots=(("demand", "客戶是 Hubco"),)) for i in range(10)]
    neutral = [_brief(f"N{i}", f"co:n{i}") for i in range(30)]          # 撐起現行敘事總數：門檻＝43×10%≈4.3 份
    ctx = _ctx(BRIEFS + many + neutral)
    assert "co:hubco" in ctx.hubs and "co:mtar" not in ctx.hubs
    row = im.impact({"lead_id": "L3", "title": "Hubco and MTAR sign hot box deal"}, ctx)
    assert row["hub_entities"] == ["co:hubco"] and not any(t.startswith("T") for t in row["narratives"])
    assert row["hub_only_counts"]["narratives"] == 10 and "MTARTECH.NS" in row["narratives"]
    only_hub = im.impact({"lead_id": "L4", "title": "Hubco reports quarterly results"}, ctx)
    assert only_hub["absence_kind"] == "hub_only" and not only_hub["narratives"]


def test_a_reading_disproof_entity_is_not_a_reading_touch() -> None:
    readings = {"tech:x": NS(reading_id="sr_x", angles={"supply_side": ()}, disproof=(NS(entities=("co:kaori",)),))}
    ctx = im.Context(briefs=[], readings=readings, watches=[], companies=COMPANIES, shared=frozenset(), node_names={})
    assert im.impact({"lead_id": "L5", "title": "Kaori"}, ctx)["readings"] == {}


@pytest.mark.parametrize("title, fact, gap", [
    ("Microsoft exits Nscale deal over UK power delays", "Microsoft 因英國電網延誤退出 Nscale 資料中心合作", False),   # 雷達：英文標題＋繁中事實
    ("关键就在内存控制器挪进了底层芯片", None, True),                                                             # 主要是中文、對不到節點
    ("关键是 SOFC hot box 的份额", None, False),                                                                         # 對到節點名就不算
])
def test_the_language_gap_flag_only_fires_when_the_text_is_mainly_cjk_and_no_node_matched(monkeypatch, title, fact, gap) -> None:
    monkeypatch.setattr(im, "HUB_SHARE", 1.1)
    lead = {"lead_id": "L6", "title": title, "refs": {"radar_fact": fact} if fact else {}}
    assert im.impact(lead, _ctx(BRIEFS))["language_gap"] is gap


@pytest.mark.parametrize("text, hit", [
    ("Samsung to make the NVHBM base die at TSMC", True),          # 10-21 漏抓回放：左邊黏著大寫
    ("custom HBM4E stacks", True), ("two CPOs per switch", False),   # 右邊接數字算；CPO 不是這個 fixture 的節點
    ("HBMs are sold out", True), ("hbm demand", False),              # 複數 s 算；全小寫不算（縮寫要大寫）
    ("XHBMX", False), ("the 3HBM rumor", False),                     # 右邊接字母、左邊接數字照舊不算
    ("an EHBM thing", False), ("ABCHBM", False),                      # 前綴只准恰好兩個大寫（全庫回放 EPIC、CHANNELS 誤報）
])
def test_an_all_caps_abbreviation_matches_inside_a_product_name_but_not_inside_a_word(monkeypatch, text, hit) -> None:
    monkeypatch.setattr(im, "HUB_SHARE", 1.1)
    ctx = _ctx(BRIEFS, node_names={"tech:hbm": "High Bandwidth Memory (HBM)"})
    assert ("tech:hbm" in im.node_mentions(text, ctx)) is hit


def test_no_entities_and_untouched_are_declared_not_silent(monkeypatch) -> None:
    monkeypatch.setattr(im, "HUB_SHARE", 1.1)
    ctx = _ctx(BRIEFS)
    assert im.impact({"lead_id": "L7", "title": "A random headline about weather"}, ctx)["absence_kind"] == "no_entities"
    lines = im.render(im.impact({"lead_id": "L7", "title": "A random headline about weather"}, ctx))
    assert "沒有點名任何名冊公司或節點" in lines[-1]


def _parked(lead_id, at, reason, title="MTAR wins larger SOFC hot box share"):
    return {"lead_id": lead_id, "status": "parked", "title": title, "refs": {"parked_reason": reason},
            "transitions": [{"at": "2026-10-01T00:00:00+00:00", "to": "researching"}, {"at": at, "to": "parked"}]}


def test_a_lead_parked_since_c4_without_disposing_its_watches_is_counted_until_the_reason_names_them(monkeypatch) -> None:
    """C4：停放理由要逐條處置對照列出的在盯條件；寫簡寫 ew_1 也算（截掉日期尾綴，#92 同一件事），但 ew_12 不算 ew_1。"""
    monkeypatch.setattr(im, "HUB_SHARE", 1.1)
    ctx = _ctx(BRIEFS)
    store = {
        "L_new": _parked("L_new", "2026-10-21T03:00:00+00:00", "MTAR 自述、等一手"),
        "L_ok": _parked("L_ok", "2026-10-22T03:00:00+00:00", "對照：ew_1 不相關（講的是新廠，不是份額）"),
        "L_near": _parked("L_near", "2026-10-22T03:00:00+00:00", "對照：ew_12 等一手"),
        "L_old": _parked("L_old", "2026-10-19T03:00:00+00:00", "舊的，不回溯"),
    }
    rows = im.undisposed(store, ctx)
    assert {(r["lead_id"], r["watch_id"]) for r in rows} == {("L_new", "ew_1"), ("L_near", "ew_1")}


@pytest.mark.parametrize("reason, missing", [
    ("對照 ew_0694/0695/1286 未觸及", False), ("ew_0694/0695、無關", False),
    ("0694/0695", True), ("ew_0694/06950", True), ("ew_0694 另見 0695", True),
    ("ew_0694/0695/12", True), ("ew_0694/0695_2026-10-21", True),
])
def test_watch_shorthand_needs_a_prefixed_list_of_complete_numbers(monkeypatch, reason, missing):
    monkeypatch.setattr(im, "HUB_SHARE", 1.1)
    ctx = _ctx(BRIEFS, watches=[{**WATCHES[0], "watch_id": "ew_0695_2026-10-21"}])
    row = _parked("L", "2026-10-22T03:00:00+00:00", reason)
    assert bool(im.undisposed({"L": row}, ctx)) is missing


def test_a_watch_registered_after_the_park_is_not_demanded_of_that_park_reason(monkeypatch) -> None:
    """2026-10-23 L17：停放之後才登記的條件不算未處置（否則每多寫一份讀圖，舊停放就多幾筆＝量到研究量）；
    缺時戳的照算；再次停放以最後一次為準，那時已存在就要處置。"""
    monkeypatch.setattr(im, "HUB_SHARE", 1.1)
    watches = [{**WATCHES[0], "created_at": "2026-10-23T05:00:00+00:00"},
               {**WATCHES[0], "watch_id": "ew_3", "created_at": "2026-10-20T05:00:00+00:00"},
               {**WATCHES[0], "watch_id": "ew_4"}]
    ctx = _ctx(BRIEFS, watches=watches)
    store = {"L_before": _parked("L_before", "2026-10-22T03:00:00+00:00", "MTAR 自述、等一手"),
             "L_after": _parked("L_after", "2026-10-23T06:00:00+00:00", "MTAR 自述、等一手")}
    rows = {(r["lead_id"], r["watch_id"]) for r in im.undisposed(store, ctx)}
    assert rows == {("L_before", "ew_3"), ("L_before", "ew_4"),
                    ("L_after", "ew_1"), ("L_after", "ew_3"), ("L_after", "ew_4")}


def test_a_repark_keeps_the_dispositions_written_in_the_earlier_park_reason(monkeypatch) -> None:
    """2026-10-27 L17-2：再次停放把前次理由移進 trace_history；那裡逐條寫過的處置仍然算數（覆蓋改聯集）。
    前次沒寫到的照算。"""
    monkeypatch.setattr(im, "HUB_SHARE", 1.1)
    watches = [WATCHES[0], {**WATCHES[0], "watch_id": "ew_3"}]
    ctx = _ctx(BRIEFS, watches=watches)
    lead = _parked("L_re", "2026-10-27T03:00:00+00:00", "誤醒（2026-10-27）：照原終局重新停放")
    lead["trace_history"] = [{"at": "2026-10-27T03:00:00+00:00", "parked_reason": "對照：ew_1 不相關（講的是新廠）"}]
    rows = {(r["lead_id"], r["watch_id"]) for r in im.undisposed({"L_re": lead}, ctx)}
    assert rows == {("L_re", "ew_3")}


def test_no_recent_parked_lead_means_the_counter_does_not_even_load_the_context(monkeypatch) -> None:
    def boom():
        raise AssertionError("沒有 C4 之後停放的 lead，不該載入對照")

    monkeypatch.setattr(im, "load_context", boom)
    assert im.undisposed({"L_old": _parked("L_old", "2026-10-19T03:00:00+00:00", "x")}) == []


def test_one_heartbeat_computes_the_undisposed_pairs_once_per_store(monkeypatch) -> None:
    """2026-11-03 當下修：心跳的快照、⑤、段 3 各算一次（占九成時間）。範圍內同一份 store 只算一次、回的是複本；
    內容不同就重算；自己給 ctx 照算；範圍外每次照算（長駐行程不會拿到舊的對照）。"""
    monkeypatch.setattr(im, "HUB_SHARE", 1.1)
    ctx = _ctx(BRIEFS)
    monkeypatch.setattr(im, "load_context", lambda: ctx)
    calls = []
    real = im._undisposed
    monkeypatch.setattr(im, "_undisposed", lambda store, c=None, *, since: calls.append(c) or real(store, c, since=since))
    store = {"L_new": _parked("L_new", "2026-10-21T03:00:00+00:00", "MTAR 自述")}
    with im.shared_undisposed():
        first = im.undisposed(store)
        first[0]["watch_id"] = "被改掉"                                       # 回的是複本：改它不影響下一個讀者
        again = im.undisposed({k: dict(v) for k, v in store.items()})       # 另一個 dict、同樣內容
        assert again == [{"lead_id": "L_new", "watch_id": "ew_1"}] and len(calls) == 1
        im.undisposed({**store, "L_two": _parked("L_two", "2026-10-22T03:00:00+00:00", "x")})
        im.undisposed(store, ctx)
        assert len(calls) == 3
    im.undisposed(store)
    im.undisposed(store)
    assert len(calls) == 5


def test_the_heartbeat_line_prints_zero_or_the_pairs_with_a_way_to_fix_them(monkeypatch) -> None:
    from crons.heartbeat import _undisposed_line

    monkeypatch.setattr(im, "HUB_SHARE", 1.1)
    ctx = _ctx(BRIEFS)
    store = {"L_new": _parked("L_new", "2026-10-21T03:00:00+00:00", "MTAR 自述")}
    line = _undisposed_line(leads=store, ctx=ctx)
    assert line.startswith("**停放沒交代碰到的等待 1 筆**") and "L_new×ew_1" in line and "engine_b.impact --lead" in line
    assert _undisposed_line(leads={}, ctx=ctx).startswith("停放沒交代碰到的等待 0 筆")


def test_render_caps_each_list_and_says_how_many_more(monkeypatch) -> None:
    monkeypatch.setattr(im, "HUB_SHARE", 1.1)
    briefs = [_brief(f"R{i}", f"co:r{i}", rides=(("tech:hot_box", "sr_hot"),)) for i in range(5)]
    row = im.impact({"lead_id": "L8", "title": "MTAR"}, _ctx(briefs))
    text = "\n".join(im.render(row, limit=3))
    assert "另 2 份" in text and "R0" in text and "R4" not in text


def _cli_data(monkeypatch, tmp_path, store):
    monkeypatch.setattr(im, "HUB_SHARE", 1.1)
    watches = [{**WATCHES[0], "watch_id": f"ew_{i:04d}", "condition": f"等原件 {i}"} for i in range(1, 6)]
    ctx = _ctx(BRIEFS, watches=[*watches, WATCHES[1]])
    calls = []
    path = tmp_path / "leads.json"
    path.write_text(json.dumps({"leads": store}), encoding="utf-8")
    monkeypatch.setattr("engine_b.leads.DEFAULT_LEADS_PATH", path)
    monkeypatch.setattr(im, "load_context", lambda **kw: calls.append(kw) or ctx)
    return ctx, calls


def test_cli_shares_the_question_not_the_verdict(monkeypatch, capsys, tmp_path):
    store = {"L1": {"title": "MTAR"}, "L2": {"title": "MTAR and Kaori"}, "L3": {"title": "rain"}}
    ctx, calls = _cli_data(monkeypatch, tmp_path, store)
    args = ["--lead", "L1", "--lead", "L2", "--lead", "L3"]
    assert im.main(args) == 0
    text = capsys.readouterr().out
    assert calls == [{"require_watches": True}]
    assert text.count("等原件 5") == 1 and text.count("ew_0005") == 3
    assert "ew_2" not in text.split("L2｜")[0] and "高力 PHE 客戶流失" in text
    assert "L3｜" in text and "沒有點名" in text
    assert "11 組" in text and "6 條" in text and "另 2 條" not in text
    assert im.main(args + ["--json"]) == 0
    assert json.loads(capsys.readouterr().out) == [
        im.impact(dict(v, lead_id=k), ctx) for k, v in store.items()]
    assert im.main(args + ["--lead", "missing"]) != 0
    assert not capsys.readouterr().out
    assert im.main(["--lead", "L1", "--lead", "L1"]) == 0
    repeated = capsys.readouterr().out
    assert "1 則線索，10 組對照，5 條等待" in repeated and "含 1 列重複輸入" in repeated


def test_cli_unanswered_groups_use_the_same_pairs_as_closing(monkeypatch, capsys, tmp_path):
    at = "2026-12-23T04:29:57+00:00"
    store = {"L1": _parked("L1", at, "ew_0001 不相關"),
             "L2": _parked("L2", at, "ew_0001/0002/0003/0004 等一手"),
             "L3": {"status": "triaged_go", "title": "MTAR"}}
    store["L1"]["trace_history"] = [{"parked_reason": "ew_0004 等一手"}]
    ctx, _ = _cli_data(monkeypatch, tmp_path, store)
    assert im.main(["--undisposed"]) == 0
    text = capsys.readouterr().out
    assert "2 則" in text and "4 組" in text
    assert "ew_0001" not in text and "ew_0004" not in text and "L3" not in text
    assert "L1｜ew_0002、ew_0003、ew_0005" in text and "L2｜ew_0005" in text
    assert im.main(["--undisposed", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == im.undisposed(store, ctx)


def test_cli_cannot_report_empty_on_missing_registry(monkeypatch, capsys, tmp_path):
    def missing(**kw):
        raise ValueError("等待名冊缺失或格式錯誤")

    _cli_data(monkeypatch, tmp_path, {"L1": {"title": "MTAR"}})
    (tmp_path / "leads.json").unlink()
    assert im.main(["--undisposed"]) != 0
    assert not capsys.readouterr().out
    (tmp_path / "leads.json").write_text('{"leads": {}}', encoding="utf-8")
    assert im.main(["--undisposed", "--json"]) == 0
    assert capsys.readouterr().out.strip() == "[]"
    monkeypatch.setattr(im, "load_context", missing)
    for args in (["--undisposed"], ["--lead", "L1"]):
        assert im.main(args) != 0
        reply = capsys.readouterr()
        assert not reply.out and "未核" in reply.err
