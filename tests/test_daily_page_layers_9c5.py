"""Phase 9C Step 9C.5：每日頁短版底下兩塊——「今天的事碰到圖上哪一層」與「浮出來、圖上還沒有的層」。

- 碰到哪一層：照抄每日摘要準備那一步寫的 `impact_<日期>.json`（同一批、不重跑 `impact()`），照節點分組；每一則歸到一格，
  格數加起來＝當天那一批（INV-3）。
- 圖上還沒有的層：仍在停放、登記了 `missing_layer_name` 的線索照層名分組；離開停放就消失；不鑄號。
- 讀不到＝缺席（寫理由），與「今天沒有」不同形（L13）。
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from engine_b.lead_refs import validate_ref_updates
from webapp.contracts import STATE_SCHEMA_VERSIONS
from webapp.daily import (build_daily_artifact, layer_names_from, lead_sentence, missing_layer_block, touched_block)

ROOT = Path(__file__).resolve().parent.parent
DAY = date(2026, 12, 9)


def _row(lead_id: str, *, readings=None, named=(), absence=None, gap=False, title="t") -> dict:
    return {"lead_id": lead_id, "title": title, "readings": dict(readings or {}), "nodes_named": list(named),
            "absence_kind": absence, "language_gap": gap}


IMPACT = {"schema": "lead-impact-v1", "date": "2026-12-09", "error": None, "rows": [
    _row("lead_aaaaaaaa1111", readings={"tech:pd": ["co:x@supply_side"]}, gap=True),
    _row("lead_bbbbbbbb2222", readings={"tech:pd": ["name"]}, named=["tech:laser"]),
    _row("lead_cccccccc3333", absence="no_entities", gap=True),
    _row("lead_dddddddd4444", absence="hub_only"),
    _row("lead_eeeeeeee5555", absence="untouched"),
    _row("lead_ffffffff6666"),   # 碰到敘事或在盯條件、沒碰到層
]}
LEADS = {
    "lead_aaaaaaaa1111": {"title": "Eng title", "refs": {"radar_fact": "環宇 11 月營收年增 92%。第二句不要。"}},
    "lead_bbbbbbbb2222": {"title": "Laser maker ships 200G parts"},
}


def test_touched_groups_by_node_in_layer_order_and_every_lead_lands_in_one_cell() -> None:
    block = touched_block(IMPACT, day=DAY, leads=LEADS, layer_names={"tech:pd": "光偵測器", "tech:laser": "雷射"},
                          layer_order=["tech:laser", "tech:pd"])
    assert block["absence"] is None
    assert [g["node"] for g in block["groups"]] == ["tech:laser", "tech:pd"]          # 結構表層序，不是則數排名
    pd = block["groups"][1]
    assert pd["name"] == "光偵測器" and pd["count"] == 2
    assert pd["leads"][0] == {"lead_id": "lead_aaaaaaaa1111", "short": "lead_aaaaaaaa", "text": "環宇 11 月營收年增 92%"}
    assert block["groups"][0]["leads"][0]["text"] == "Laser maker ships 200G parts"   # 沒有事實欄退回標題
    c = block["counts"]
    assert c == {"leads": 6, "layer": 2, "no_entities": 1, "hub_only": 1, "untouched": 1, "other_only": 1, "language_gap": 2}
    assert c["layer"] + c["no_entities"] + c["hub_only"] + c["untouched"] + c["other_only"] == c["leads"]


def test_node_missing_from_structure_table_prints_its_id() -> None:
    block = touched_block(IMPACT, day=DAY, leads={}, layer_names={}, layer_order=[])
    assert {g["name"] for g in block["groups"]} == {"tech:pd", "tech:laser"}


def test_absent_or_broken_impact_file_is_absence_not_an_empty_day() -> None:
    gone = touched_block(None, day=DAY, leads={}, layer_names={})
    assert gone["absence"]["kind"] == "upstream_unavailable" and "impact_2026-12-09.json" in gone["absence"]["reason"]
    broken = touched_block({**IMPACT, "error": "OSError: boom"}, day=DAY, leads={}, layer_names={})
    assert "OSError: boom" in broken["absence"]["reason"]
    quiet = touched_block({**IMPACT, "rows": [_row("lead_x", absence="untouched")]}, day=DAY, leads={}, layer_names={})
    assert quiet["absence"] is None and quiet["groups"] == [] and quiet["counts"]["untouched"] == 1


def test_lead_sentence_takes_the_first_sentence_and_caps_length() -> None:
    assert lead_sentence({"refs": {"radar_fact": "甲。乙"}}) == "甲"
    long = lead_sentence({"title": "字" * 200})
    assert len(long) == 90 and long.endswith("…")
    assert lead_sentence(None, "fallback") == "fallback"


def _parked(name, *, first_seen, source="x:a", parent=None, status="parked", title="T"):
    refs = {"missing_layer_name": name}
    if parent:
        refs["missing_layer_parent"] = parent
    return {"status": status, "first_seen": first_seen, "source": source, "title": title, "refs": refs}


def test_missing_layers_group_by_name_and_leave_when_the_lead_leaves_parked() -> None:
    leads = {
        "lead_111111111111": _parked("CPO 光引擎", first_seen="2026-12-01T00:00:00Z", parent="tech:cpo", title="舊的"),
        "lead_222222222222": _parked("cpo光引擎", first_seen="2026-12-08T00:00:00Z", source="web_radar:new", title="新的"),
        "lead_333333333333": _parked("CPO 光引擎", first_seen="2026-11-20T00:00:00Z", title="最舊"),
        "lead_444444444444": _parked("玻璃基板", first_seen="2026-12-03T00:00:00Z"),
        "lead_555555555555": _parked("玻璃基板", first_seen="2026-12-09T00:00:00Z", status="pending"),   # 已離開停放
        "lead_666666666666": {"status": "parked", "first_seen": "2026-12-09T00:00:00Z", "refs": {}},      # 沒標
    }
    block = missing_layer_block(leads, layer_names={"tech:cpo": "共封裝光學"})
    assert block["absence"] is None and block["tagged"] == 4
    assert block["note"].startswith("要不要拆由你點名；系統不鑄號") and block["declined"] == []
    cpo, glass = block["groups"]                       # 最新一則的首見日新的先
    assert cpo["reask"] is None
    assert cpo["count"] == 3 and cpo["latest"] == "2026-12-08" and cpo["sources"] == 2
    assert cpo["parents"] == [{"node": "tech:cpo", "name": "共封裝光學"}]
    assert [t["text"] for t in cpo["titles"]] == ["新的", "舊的"]
    assert glass["count"] == 1 and glass["latest"] == "2026-12-03"
    leads["lead_444444444444"]["status"] = "pending"
    assert [g["name"] for g in missing_layer_block(leads, layer_names={})["groups"]] == ["CPO 光引擎"]


def test_unreadable_lead_store_is_absence() -> None:
    block = missing_layer_block(None, layer_names={})
    assert block["absence"]["kind"] == "upstream_unavailable" and block["groups"] == []


# ---------------------------------------------------------------------------
# 讀②修正 C（2026-12-10；使用者：「拆層提案很多欸，要怎麼清比較好」）：不拆就收起來，新線索點名同一層才列回來
# ---------------------------------------------------------------------------

def test_declined_layer_folds_away_until_a_newer_lead_names_it(tmp_path) -> None:
    from datetime import datetime, timezone

    from engine_b import missing_layers as ml

    ledger = tmp_path / "decisions.jsonl"
    ml.record("CPO 光引擎", "不拆", "使用者 12-10：大廠自己做", path=ledger,
              now=datetime(2026, 12, 10, 1, 0, tzinfo=timezone.utc))
    leads = {"lead_111111111111": _parked("CPO 光引擎", first_seen="2026-12-01T00:00:00Z"),
             "lead_444444444444": _parked("玻璃基板", first_seen="2026-12-03T00:00:00Z")}
    decisions = ml.latest_by_key(ml.load(ledger)[0])
    block = missing_layer_block(leads, layer_names={}, decisions=decisions)
    assert [g["name"] for g in block["groups"]] == ["玻璃基板"]
    assert block["declined"] == [{"name": "CPO 光引擎", "count": 1, "at": "2026-12-10", "why": "使用者 12-10：大廠自己做"}]
    assert block["tagged"] == 1
    # 之後又有一則（空白與大小寫不同也算同一層）：列回來重問，帶上次不拆的日子與理由
    leads["lead_777777777777"] = _parked("cpo光引擎", first_seen="2026-12-12T00:00:00Z")
    again = missing_layer_block(leads, layer_names={}, decisions=decisions)
    cpo = next(g for g in again["groups"] if g["name"] in ("CPO 光引擎", "cpo光引擎"))
    assert cpo["count"] == 2 and cpo["reask"] == {"at": "2026-12-10", "why": "使用者 12-10：大廠自己做", "new_since": 1}
    assert again["declined"] == []
    # 撤回（追加一列，不改舊列）：馬上列回來、不帶重問
    ml.record("CPO 光引擎", "撤回", "使用者改主意", path=ledger)
    undone = missing_layer_block({"lead_111111111111": leads["lead_111111111111"]}, layer_names={},
                                 decisions=ml.latest_by_key(ml.load(ledger)[0]))
    assert [g["reask"] for g in undone["groups"]] == [None] and undone["declined"] == []
    assert len(ledger.read_text(encoding="utf-8").splitlines()) == 2


def test_unreadable_decisions_show_everything_and_say_so() -> None:
    leads = {"lead_111111111111": _parked("CPO 光引擎", first_seen="2026-12-01T00:00:00Z")}
    block = missing_layer_block(leads, layer_names={}, decisions=None, decisions_problem="OSError")
    assert len(block["groups"]) == 1 and "不拆的紀錄讀不到：OSError" in block["note"]


def test_decline_needs_a_name_and_a_reason(tmp_path) -> None:
    import pytest

    from engine_b import missing_layers as ml

    for name, decision, why in (("", "不拆", "x"), ("層", "不拆", " "), ("層", "刪掉", "x")):
        with pytest.raises(ValueError):
            ml.record(name, decision, why, path=tmp_path / "d.jsonl")
    assert not (tmp_path / "d.jsonl").exists()


def test_daily_contract_bumped_and_missing_blocks_are_absence_not_empty() -> None:
    assert STATE_SCHEMA_VERSIONS["daily"] == "stockbot-app/daily/2"
    payload = build_daily_artifact(day=DAY, brief_md="短版")
    assert payload["schema_version"] == "stockbot-app/daily/2"
    assert payload["touched"]["absence"]["kind"] == "upstream_unavailable"
    assert payload["missing_layers"]["absence"]["kind"] == "upstream_unavailable"


def test_layer_names_from_structure_table_layers() -> None:
    names, order = layer_names_from([{"id": "tech:a", "name": "甲"}, {"id": "tech:b"}, {"name": "沒 id"}])
    assert names == {"tech:a": "甲", "tech:b": "tech:b"} and order == ["tech:a", "tech:b"]


def test_materialize_daily_reads_the_same_impact_file_and_injected_leads(tmp_path: Path) -> None:
    from webapp.materialize import materialize_daily
    from webapp.store import StateArtifactStore

    beat = tmp_path / "heartbeat"
    beat.mkdir()
    (beat / "brief_2026-12-09.md").write_text("短版", encoding="utf-8")
    (beat / "impact_2026-12-09.json").write_text(json.dumps(IMPACT, ensure_ascii=False), encoding="utf-8")
    leads = {**LEADS, "lead_777777777777": _parked("玻璃基板", first_seen="2026-12-03T00:00:00Z")}
    _path, payload = materialize_daily(store=StateArtifactStore(tmp_path / "state"), day=DAY, heartbeat_dir=beat,
                                       leads=leads)
    assert payload["touched"]["counts"]["leads"] == 6
    assert {g["node"] for g in payload["touched"]["groups"]} == {"tech:pd", "tech:laser"}   # 結構表讀不到：印節點 id
    assert [g["name"] for g in payload["missing_layers"]["groups"]] == ["玻璃基板"]
    assert payload["freshness_identity"]


def test_missing_layer_ref_keys_are_registered_strings() -> None:
    assert validate_ref_updates({"missing_layer_name": "CPO 光引擎", "missing_layer_parent": "tech:cpo"}) == {
        "missing_layer_name": "CPO 光引擎", "missing_layer_parent": "tech:cpo"}
    with pytest.raises(Exception):
        validate_ref_updates({"missing_layer_name": ["not", "a", "string"]})


def test_both_skills_tell_the_parker_to_fill_the_two_fields() -> None:
    for skill in ("research-drain", "lead-intake"):
        text = (ROOT / "skills" / skill / "SKILL.md").read_text(encoding="utf-8")
        assert "missing_layer_name" in text and "missing_layer_parent" in text, skill
        assert "系統不鑄號" in text, skill


def test_daily_page_renders_both_blocks_with_their_empty_and_absent_forms() -> None:
    js = (ROOT / "webapp" / "static" / "app.js").read_text(encoding="utf-8")
    body = js[js.index("async function renderDaily"):]
    body = body[:body.index("\nasync function ")] if "\nasync function " in body[1:] else body
    assert "renderTouched(payload.touched)" in body and "renderMissingLayers(payload.missing_layers)" in body
    assert body.index("renderTouched(") > body.index("brief.markdown")                    # 短版在上
    touched = js[js.index("function renderTouched"):js.index("function renderMissingLayers")]
    assert "今天沒有" in touched and "t.absence.reason" in touched and "'#/graph/'" in touched
    missing = js[js.index("function renderMissingLayers"):js.index("async function renderDaily")]
    assert "目前沒有" in missing and "系統不鑄號" in missing
