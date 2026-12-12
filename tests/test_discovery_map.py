"""發現地圖（Phase 9D Step 9D.2）：純導出，假帳驅動、不碰真帳。

變異檢查（plan §1 9D.2，必須紅）：拿 `first_seen` 冒充發布日、把 triage 沒過的丟掉不計數、樣本不足照印比例、照命中率排序、讀了任何價格欄。
"""
from __future__ import annotations

import io
import random
import re
import tokenize
from pathlib import Path

from engine_b import discovery_map as dm
from engine_b.discovery_map import Inputs, LayerHits


def lead(lid, handle="alice", *, published="2026-10-01T00:00:00Z", status="parked", first_seen="2026-10-02T00:00:00Z",
         refs=None, source=None):
    return {"lead_id": lid, "source": source or f"x:{handle}", "status": status, "published_at": published,
            "first_seen": first_seen, "refs": refs or {}, "title": lid, "entities": {"company_ids": []}}


def watch(wid, wake, *, status="active", **extra):
    return {"watch_id": wid, "wake_lead": wake, "status": status, **extra}


def inputs(leads, watches=(), *, layers=None, decisions=(), admitted=None, **kw):
    layers = layers or {}

    def layers_of(row):
        value = layers.get(row["lead_id"], ("tech:x",))
        return value if isinstance(value, LayerHits) else LayerHits(nodes=tuple(value))

    return Inputs(leads={l["lead_id"]: l for l in leads}, watches=list(watches), layers_of=layers_of,
                  decisions=list(decisions), node_names={"tech:x": "X layer"}, node_admitted=admitted, **kw)


def person(payload, handle="alice"):
    return next(p for p in payload["people"] if p["handle"] == handle)


def test_route1_trace_original_date_confirms_and_counts_days():
    leads = [lead("l1", refs={"trace_status": "original_obtained", "primary_url": "https://a/x",
                               "trace_original_date": "2026-10-11"})]
    out = dm.build(inputs(leads))
    row = out["rows"][0]
    assert row["outcome"] == "confirmed"
    assert row["confirmed_by"]["route"] == "lead_traced"
    assert row["confirmed_by"]["date_from"] == "trace_original_date"
    assert row["confirmed_by"]["days_early"] == 10


def test_route2_wake_judgment_yes_reads_judged_lead_published_at():
    primary = lead("p1", source="edgar:AAOI", published="2026-11-05")
    post = lead("l1", published="2026-08-18T17:00:00Z")
    w = watch("ew_1", "l1", status="consumed",
              wake_judgments=[{"touches": "no", "lead_id": "p0"}, {"touches": "yes", "lead_id": "p1", "quote": "q"}])
    out = dm.build(inputs([primary, post], [w]))
    row = next(r for r in out["rows"] if r["handle"] == "alice")
    assert row["outcome"] == "confirmed"
    assert row["confirmed_by"]["route"] == "watch_touched"
    assert row["confirmed_by"]["home"] == "wake_judgments"
    assert row["confirmed_by"]["days_early"] == 79
    assert person(out)["watches_touched"] == 1 and person(out)["watches_linked"] == 1


def test_poll_hit_home_counts_as_touched_but_date_is_unknown():
    post = lead("l1", published="2026-07-13T00:00:00Z")
    w = watch("ew_1", "l1", status="consumed", woken_by={"kind": "poll_hit"},
              poll={"hits": [{"url": "https://pr/x", "claimed_published_at": "2026-10-12",
                              "judged": {"touches": "yes", "quote": "q"}}]})
    out = dm.build(inputs([post], [w]))
    row = out["rows"][0]
    assert row["outcome"] == "confirmed"
    assert row["confirmed_by"]["home"] == "poll_hits"
    assert row["confirmed_by"]["days_early"] is None                  # 模型說的日期不算
    assert row["confirmed_by"]["claimed_published_at"] == "2026-10-12"
    days = person(out)["days_early"]
    assert days["known"] == 0 and days["unknown"] == 1 and days["claimed_date_only"] == 1


def test_expired_and_date_woken_are_expired_unconfirmed_lead_closed_is_closed():
    leads = [lead("l1"), lead("l2"), lead("l3"), lead("l4")]
    ws = [watch("ew_1", "l1", status="expired"),
          watch("ew_2", "l2", status="consumed", woken_by={"kind": "date"}),
          watch("ew_3", "l3", status="consumed", closed={"kind": "lead_closed"}),
          watch("ew_4", "l4", status="active")]
    out = dm.build(inputs(leads, ws, layers={"l1": ("tech:a",), "l2": ("tech:b",), "l3": ("tech:c",), "l4": ("tech:d",)}))
    got = {r["layer"]: r["outcome"] for r in out["rows"]}
    assert got == {"tech:a": "expired_unconfirmed", "tech:b": "expired_unconfirmed",
                   "tech:c": "closed_unconfirmed", "tech:d": "waiting"}
    assert person(out)["outcomes_leads"]["no_watch"] == 0


def test_missing_post_date_is_unknown_and_first_seen_is_never_used():
    leads = [lead("l1", published=None, first_seen="2026-09-01T00:00:00Z",
                  refs={"trace_status": "original_obtained", "trace_original_date": "2026-10-11"})]
    out = dm.build(inputs(leads))
    row = out["rows"][0]
    assert row["first_pointed"] is None
    assert row["posts_date_unknown"] == 1
    assert row["confirmed_by"]["days_early"] is None
    p = person(out)
    assert p["posts_date_unknown"] == 1 and p["days_early"]["unknown"] == 1 and p["days_early"]["known"] == 0


def test_missing_primary_date_is_unknown_not_estimated():
    leads = [lead("l1", status="applied", refs={"research_action_id": "ra_1"})]
    out = dm.build(inputs(leads))
    conf = out["rows"][0]["confirmed_by"]
    assert conf["route"] == "lead_admitted" and conf["primary_published_at"] is None and conf["days_early"] is None


def test_later_than_primary_is_negative():
    leads = [lead("l1", published="2026-10-20T00:00:00Z",
                  refs={"trace_status": "original_obtained", "trace_original_date": "2026-10-11"})]
    out = dm.build(inputs(leads))
    assert out["rows"][0]["confirmed_by"]["days_early"] == -9
    assert person(out)["days_early"]["later_than_primary"] == 1


def test_sourcedoc_date_by_id_and_by_url():
    leads = [lead("l1", status="applied", refs={"source_doc": "doc_a"}),
             lead("l2", refs={"trace_status": "original_obtained", "primary_url": "http://www.x.com/p/"})]
    out = dm.build(inputs(leads, layers={"l1": ("tech:a",), "l2": ("tech:b",)},
                          sourcedoc_by_id={"doc_a": "2026-10-05"}, sourcedoc_by_url={"x.com/p": "2026-10-03"}))
    got = {r["layer"]: (r["confirmed_by"]["date_from"], r["confirmed_by"]["days_early"]) for r in out["rows"]}
    assert got == {"tech:a": ("source_doc", 4), "tech:b": ("source_doc_url", 2)}


def test_research_action_manifest_dates_only_when_every_doc_is_the_same_day():
    """9D.4：入圖包的文件清單走到 SourceDoc。全部同一天才用；日期不一或有一份沒日期＝哪一份是一手要人判，照 unknown。"""
    leads = [lead("l1", status="applied", refs={"research_action_id": "ra_same"}),
             lead("l2", status="applied", refs={"research_action_id": "ra_mixed"}),
             lead("l3", status="applied", refs={"research_action_id": "ra_partial"}),
             # refs 上有一個圖裡沒有的網址：日期從包裡的文件來，文件欄就指那一份（R2 F7，L18）
             lead("l4", status="applied", refs={"research_action_id": "ra_same",
                                                "primary_url": "https://example.com/not-in-graph"})]
    out = dm.build(inputs(leads, layers={"l1": ("tech:a",), "l2": ("tech:b",), "l3": ("tech:c",), "l4": ("tech:d",)},
                          sourcedoc_by_id={"d1": "2026-10-05T08:00:00Z", "d2": "2026-10-05", "d3": "2023-05-09",
                                           "d4": None},
                          ra_doc_ids={"ra_same": ["d2", "d1"], "ra_mixed": ["d1", "d3"], "ra_partial": ["d1", "d4"]}))
    got = {r["layer"]: (r["confirmed_by"]["date_from"], r["confirmed_by"]["doc"], r["confirmed_by"]["days_early"])
           for r in out["rows"]}
    assert got == {"tech:a": ("research_action", "d1", 4), "tech:b": (None, None, None), "tech:c": (None, None, None),
                   "tech:d": ("research_action", "d1", 4)}
    probe = inputs([])
    probe.ra_doc_ids, probe.sourcedoc_by_id = {"ra_mixed": ["d1", "d3"]}, {"d1": "2026-10-05", "d3": "2023-05-09"}
    assert dm.research_action_days({"research_action_id": "ra_mixed"}, probe) == ({"2026-10-05", "2023-05-09"}, 0)


def test_triage_no_go_posts_still_count_as_pointed():
    leads = [lead("l1", status="triaged_no_go"), lead("l2", status="parked", published="2026-10-03T00:00:00Z")]
    out = dm.build(inputs(leads))
    row = out["rows"][0]
    assert row["posts"] == 2 and row["posts_no_go"] == 1
    assert row["first_pointed"] == "2026-10-01"
    p = person(out)
    assert p["posts"] == 2 and p["posts_no_go"] == 1


def test_hub_only_leads_are_counted_not_expanded():
    leads = [lead("l1"), lead("l2")]
    out = dm.build(inputs(leads, layers={"l1": LayerHits(nodes=(), hub_only=True),
                                         "l2": LayerHits(nodes=(), language_gap=True)}))
    assert out["rows"] == []
    p = person(out)
    assert p["hub_only"] == 1 and p["posts_no_layer"] == 2 and p["language_gap_no_layer"] == 1


def test_hits_from_impact_uses_names_and_structure_angles_not_hub_counts():
    row = {"nodes_named": ["tech:a"], "readings": {"tech:b": ["co:x@supply_side"]},
           "hub_entities": ["co:nvidia"], "hub_only_counts": {"narratives": 9, "watches": 30, "readings": 4},
           "language_gap": False}
    hits = dm.hits_from_impact(row)
    assert hits.nodes == ("tech:a", "tech:b") and hits.hub_only is True
    hub_only = dm.hits_from_impact({"nodes_named": [], "readings": {}, "hub_entities": ["co:nvidia"],
                                    "hub_only_counts": {"narratives": 3, "watches": 0, "readings": 0}})
    assert hub_only.nodes == () and hub_only.hub_only is True


def test_requeued_lead_and_two_watches_count_once():
    l1 = lead("l1")
    l1["transitions"] = [{"from": "triaged_go", "to": "parked"}, {"from": "parked", "to": "pending"},
                         {"from": "pending", "to": "parked"}]
    ws = [watch("ew_1", "l1"), watch("ew_2", "l1", status="expired")]
    out = dm.build(inputs([l1], ws))
    row = out["rows"][0]
    assert row["posts"] == 1 and row["watch_ids"] == ["ew_1", "ew_2"]
    assert person(out)["posts"] == 1 and person(out)["watches_linked"] == 2
    assert row["outcome"] == "waiting"


def test_two_routes_count_once_earliest_primary_wins():
    primary = lead("p1", source="edgar:Z", published="2026-10-30")
    post = lead("l1", published="2026-10-01T00:00:00Z",
                refs={"trace_status": "original_obtained", "trace_original_date": "2026-10-11"})
    w = watch("ew_1", "l1", status="consumed", wake_judgments=[{"touches": "yes", "lead_id": "p1", "quote": "q"}])
    out = dm.build(inputs([primary, post], [w]))
    p = person(out)
    assert p["outcomes_leads"]["confirmed"] == 1
    row = next(r for r in out["rows"] if r["handle"] == "alice")
    assert row["confirmed_by"]["route"] == "lead_traced" and row["confirmed_by"]["days_early"] == 10


def test_contradicts_is_refuted_count_not_an_outcome():
    out = dm.build(inputs([lead("l1", refs={"trace_status": "contradicts"})]))
    assert out["rows"][0]["outcome"] == "no_watch"
    assert out["rows"][0]["refuted"] == 1 and person(out)["refuted"] == 1


def test_path_finder_earliest_non_x_pointer_credits_nobody():
    leads = [lead("x1", "alice", published="2026-10-05T00:00:00Z", refs={"missing_layer_name": "Layer A"}),
             lead("r1", source="web_radar:power", published="2026-10-01T00:00:00Z", refs={"missing_layer_name": "layer a"}),
             lead("x2", "alice", published="2026-10-01T00:00:00Z", refs={"missing_layer_name": "Layer B"}),
             lead("x3", "bob", published="2026-10-02T00:00:00Z", refs={"missing_layer_name": "Layer B"})]
    decisions = [{"name": "Layer B", "decision": "拆", "leads": ["x3"], "at": "2026-10-10T00:00:00+00:00"}]
    out = dm.build(inputs(leads, layers={k: () for k in ("x1", "r1", "x2", "x3")}, decisions=decisions))
    alice = person(out, "alice")["path_finder"]
    assert alice["n"] == 1 and alice["k"] == 1                       # 只有 Layer B 是她最早點名
    assert person(out, "bob")["path_finder"]["n"] == 0
    layers = {m["name"]: m for m in out["missing_layers"]}
    assert layers["Layer A"]["first_pointer"]["handle"] is None
    assert out["counts"]["missing_layers_first_pointer_not_x"] == 1


def test_missing_layer_fates():
    leads = [lead("a", refs={"missing_layer_name": "A"}), lead("b", refs={"missing_layer_name": "B"}),
             lead("c", status="applied", refs={"missing_layer_name": "C"}), lead("d", refs={"missing_layer_name": "D"}),
             lead("e", first_seen="2026-11-01T00:00:00Z", refs={"missing_layer_name": "E"})]
    decisions = [{"name": "A", "decision": "拆", "leads": ["a"], "at": "2026-10-10T00:00:00+00:00"},
                 {"name": "B", "decision": "不拆", "at": "2026-10-10T00:00:00+00:00"},
                 {"name": "E", "decision": "不拆", "at": "2026-10-10T00:00:00+00:00"}]
    fates = dm.missing_layer_fates({l["lead_id"]: l for l in leads}, decisions)
    assert {fates[k]["name"]: fates[k]["fate"] for k in fates} == {
        "A": "split", "B": "declined", "C": "in_graph", "D": "ask", "E": "ask"}   # E：不拆之後有新線索＝重問


def test_on_graph_then_three_values():
    leads = [lead("l1", published="2026-10-01T00:00:00Z"), lead("l2", published="2026-09-01T00:00:00Z"),
             lead("l3", published="2026-10-01T00:00:00Z")]
    admitted = {"tech:old": None, "tech:new": "2026-11-01T00:00:00+00:00"}
    out = dm.build(inputs(leads, layers={"l1": ("tech:old",), "l2": ("tech:old2",), "l3": ("tech:new",)},
                          admitted={**admitted, "tech:old2": None}))
    got = {r["layer"]: r["on_graph_then"] for r in out["rows"]}
    assert got == {"tech:old": "yes", "tech:old2": "unknown", "tech:new": "no"}
    unread = dm.build(inputs(leads[:1], layers={"l1": ("tech:old",)}, admitted=None))
    assert unread["rows"][0]["on_graph_then"] == "unknown"


def test_small_samples_print_no_ratio_or_median():
    leads = [lead(f"l{i}", refs={"trace_status": "original_obtained", "trace_original_date": "2026-10-05"})
             for i in range(4)]
    out = dm.build(inputs(leads, decisions=()))
    p = person(out)
    assert p["pass_triage_ratio"] is None
    assert p["days_early"]["median"] is None and p["days_early"]["insufficient"] is True
    big = dm.build(inputs(leads + [lead("l9", refs={"trace_status": "original_obtained",
                                                     "trace_original_date": "2026-10-05"})]))
    assert person(big)["pass_triage_ratio"] == 1.0 and person(big)["days_early"]["median"] == 4.0


def test_output_order_is_fixed_not_by_hit_rate():
    # zed 全中、amy 全沒中：照命中率排會把 zed 放前面
    leads = [lead(f"z{i}", "zed", refs={"trace_status": "original_obtained", "trace_original_date": "2026-10-05"})
             for i in range(6)]
    leads += [lead(f"a{i}", "amy", published=f"2026-10-0{i + 1}T00:00:00Z") for i in range(6)]
    layers = {**{f"z{i}": (f"tech:z{i}",) for i in range(6)}, **{f"a{i}": (f"tech:a{i}",) for i in range(6)}}
    first = dm.build(inputs(leads, layers=layers))
    shuffled = list(leads)
    random.Random(7).shuffle(shuffled)
    second = dm.build(inputs(shuffled, layers=layers))
    assert [p["handle"] for p in first["people"]] == ["amy", "zed"]
    assert first == second
    amy_rows = [r["first_pointed"] for r in first["rows"] if r["handle"] == "amy"]
    assert amy_rows == sorted(amy_rows, reverse=True)                # 層照第一次指到的日子新到舊
    assert not any(key in p for p in first["people"] for key in ("score", "rank", "hit_rate"))


def test_confirmed_specific_marks_multi_layer_posts():
    leads = [lead("l1", refs={"trace_status": "original_obtained"})]
    out = dm.build(inputs(leads, layers={"l1": ("tech:a", "tech:b", "tech:c")}))
    assert all(r["confirmed_by"]["post_layers"] == 3 and r["confirmed_specific"] is False for r in out["rows"])
    assert person(out)["confirmed_rows_specific"] == 0


def test_non_x_sources_are_not_people():
    out = dm.build(inputs([lead("l1", source="web_radar:power"), lead("l2", source="edgar:AAOI")]))
    assert out["people"] == [] and out["rows"] == []


def test_line_prints_five_outcomes_minus_no_watch():
    out = dm.build(inputs([lead("l1")], [watch("ew_1", "l1")]))
    assert dm.line(out) == "發現地圖：1 人｜指過 1 層（圖上沒有 0）｜開獎：證實 0、到期未證實 0、收掉未證實 0、還在等 1"


def test_labels_follow_the_closed_vocabularies():
    """畫面字跟著 artifact 走（9D.3）：鍵必須恰好等於封閉字彙，多一個或少一個前端就印出英文鍵（L16）。"""
    assert tuple(dm.OUTCOME_LABELS) == dm.OUTCOMES
    assert tuple(dm.FATE_LABELS) == dm.LAYER_FATES
    assert tuple(dm.ON_GRAPH_LABELS) == dm.ON_GRAPH_THEN
    out = dm.build(inputs([lead("l1")]))
    assert out["labels"] == {"outcomes": dict(dm.OUTCOME_LABELS), "fates": dict(dm.FATE_LABELS),
                             "on_graph_then": dict(dm.ON_GRAPH_LABELS)}


def test_confirmed_leads_by_sector_count_each_lead_once():
    """一則多層貼文被證實，在同一個領域只算一則（9D.3 站隊提醒的門檻不被多層貼文灌水）；沒證實的不算。"""
    leads = [lead("l1", refs={"trace_status": "original_obtained"}), lead("l2")]
    out = dm.build(inputs(leads, layers={"l1": ("tech:a", "tech:b"), "l2": ("tech:a",)},
                          node_sectors={"tech:a": ["光"], "tech:b": ["光", "電"]}))
    assert out["counts"]["confirmed_leads_by_sector"] == {"光": 1, "電": 1}


def test_layers_not_on_graph_adds_missing_layers_and_nodes_absent_then():
    leads = [lead("l1", published="2026-10-01T00:00:00Z", refs={"missing_layer_name": "Hollow core fiber"})]
    out = dm.build(inputs(leads, layers={"l1": ("tech:new", "tech:old")},
                          admitted={"tech:new": "2026-11-01T00:00:00Z", "tech:old": None}))
    p = person(out)
    assert p["layers_missing"] == 1 and p["layers_not_on_graph_then"] == 1 and p["layers_not_on_graph"] == 2


_PRICE = re.compile(r"\b(price|prices|close|closing|ohlc|bars|quote_price|current_price|anchor_price|absolute_return|"
                    r"excess_return|positions|yfinance)\b", re.I)


def test_module_reads_no_price_fields():
    """地圖不量股價（plan §0 第 4 條）：程式裡的字串字面值不得出現任何價格欄名（docstring 也算——它們不該提）。"""
    source = Path(dm.__file__).read_text(encoding="utf-8")
    hits = [tok.string for tok in tokenize.generate_tokens(io.StringIO(source).readline)
            if tok.type == tokenize.STRING and _PRICE.search(tok.string)]
    assert hits == []
