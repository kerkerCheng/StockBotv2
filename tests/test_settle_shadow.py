"""程式歸位的影子、判定獨立、#209 歷史回補（Phase 9E Step 9E.5）。

守的事：
- `settle.mode` 是封閉字彙 off／shadow／on；**on 在 9E.10 之前一律拒載**；影子期的起日與天數必填（INV-2、INV-5）。
- 影子只記：⑩c 寫標旗時每一對多一格「程式會不會歸位」與原因（封閉字彙），**任何等待的狀態一筆都不變**。
- 判定佇列預設不印預篩結論（verdict、理由、引文，連「有沒有標」都不印）；`--show-prescreen` 才印，印過的那幾對之後的判定記成看過。
- 判定紀錄抄那一對當時的「會不會歸位」；量測只數沒看過預篩的判定。
- #209 回補：等待還開著的才補、每天上限照文件數、新到舊、同一天第二次不多排、回補開的醒來不算今日醒。
- 心跳那一行：期滿前「第 N 天／28」、期滿「歸位影子期滿，等你看」。
"""
from __future__ import annotations

import copy
import json
from datetime import date

import pytest

from crons import heartbeat
from engine_b import event_watch as ew
from engine_b import semantic_prescreen as sp

from test_semantic_watch import SIVERS, _fired_semantic, _fresh, _lead, _semantic

SHADOW = {"mode": "shadow", "shadow_from": "2026-12-11", "shadow_days": 28, "sample_rate": 0.05,
          "reverted_classes": []}


def _write_cfg(tmp_path, monkeypatch, **over):
    path = tmp_path / "event_watch.json"
    path.write_text(json.dumps({"enabled": True, **over}, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(ew, "CONFIG_PATH", path)


# ---------------------------------------------------------------------------
# 設定：三個值、on 拒載、影子期必填
# ---------------------------------------------------------------------------

def test_settle_defaults_to_off_and_shadow_needs_start_and_days(tmp_path, monkeypatch) -> None:
    _write_cfg(tmp_path, monkeypatch)
    assert ew.load_config()["settle"]["mode"] == "off"
    _write_cfg(tmp_path, monkeypatch, settle=SHADOW)
    cfg = ew.load_config()["settle"]
    assert (cfg["mode"], cfg["shadow_from"], cfg["shadow_days"]) == ("shadow", "2026-12-11", 28)
    for broken in ({**SHADOW, "shadow_days": None}, {**SHADOW, "shadow_days": 0}, {**SHADOW, "shadow_from": ""},
                   {**SHADOW, "mode": "maybe"}, {**SHADOW, "sample_rate": 1.5},
                   {**SHADOW, "reverted_classes": "mops:other"}):
        _write_cfg(tmp_path, monkeypatch, settle=broken)
        with pytest.raises(ew.EventWatchError):
            ew.load_config()


def test_mode_on_is_refused_until_step_9e10(tmp_path, monkeypatch) -> None:
    """`on` 的程式路徑要到 9E.10 才寫進來：設定檔先寫 on 一律拒載，⑩c 一則都不寫（fail closed）。"""
    _write_cfg(tmp_path, monkeypatch, settle={**SHADOW, "mode": "on"})
    with pytest.raises(ew.EventWatchError, match="9E.10"):
        ew.load_config()
    data, batch = _apply_setup(tmp_path, n=1)
    monkeypatch.setattr(ew, "load_watches", lambda *a, **k: data)
    saved = []
    monkeypatch.setattr(ew, "save_watches", lambda *a, **k: saved.append(1))
    result_path, batch_path = tmp_path / "r.json", tmp_path / "b.json"
    result_path.write_text(json.dumps({"run_id": "r1", "flags": [_flag(batch["items"][0])]}), encoding="utf-8")
    batch_path.write_text(json.dumps(batch), encoding="utf-8")
    assert sp.cmd_apply(result_path=result_path, batch_path=batch_path, run_id="r1") == 1
    assert saved == [] and "semantic_flags" not in data["watches"][0]


def test_backfill_cap_must_be_a_non_negative_int(tmp_path, monkeypatch) -> None:
    _write_cfg(tmp_path, monkeypatch, backfill_docs_per_day=-1)
    with pytest.raises(ew.EventWatchError):
        ew.load_config()
    _write_cfg(tmp_path, monkeypatch)
    assert ew.load_config()["backfill_docs_per_day"] == ew.DEFAULT_BACKFILL_DOCS_PER_DAY


# ---------------------------------------------------------------------------
# 只記會怎麼歸：原因字彙、類別、影子不改狀態
# ---------------------------------------------------------------------------

def test_settle_cell_reasons_cover_the_vocabulary() -> None:
    off = {**SHADOW, "mode": "off"}
    assert ew.settle_cell("likely_unrelated", complete=True, cls="mops:other", settle=off) is None
    reverted = {**SHADOW, "reverted_classes": ["edgar:8-K"]}
    cases = [("likely_touches", True, "mops:other", SHADOW, "likely_touches"),
             ("cannot_tell", True, "mops:other", SHADOW, "cannot_tell"),
             ("likely_unrelated", False, "mops:other", SHADOW, "segments_incomplete"),
             ("likely_unrelated", True, None, SHADOW, "class_unknown"),
             ("likely_unrelated", True, "edgar:8-K", reverted, "class_reverted"),
             ("likely_unrelated", True, "edgar:10-Q", reverted, "unrelated")]
    for verdict, complete, cls, settle, reason in cases:
        cell = ew.settle_cell(verdict, complete=complete, cls=cls, settle=settle)
        assert cell == {"would": reason == "unrelated", "reason": reason, "class": cls, "mode": "shadow"}
    assert {c[-1] for c in cases} == set(ew.SETTLE_REASONS)


def test_settle_class_is_the_mechanical_definition() -> None:
    mops = {"source": "mops:3363.TWO", "title": "上詮 重訊 2026-12-01：澄清媒體報導"}
    assert ew.settle_class(mops) == "mops:insider_or_clarification"
    assert ew.settle_class({"source": "edgar:AXTI", "form_type": "8-k"}) == "edgar:8-K"
    assert ew.settle_class({"source": "edgar:AXTI"}) is None                 # 沒有 form_type＝分不出
    assert ew.settle_class({"source": "mfn:sivers-semiconductors"}) == "source:mfn"
    assert ew.settle_class({}) is None


def _apply_setup(tmp_path, n=3):
    data = _fresh()
    _fired_semantic(data, n)
    items = []
    for i in range(n):
        path = tmp_path / f"L{i}.txt"
        path.write_text("The CW DFB laser array\nentered   volume production in Q3.", encoding="utf-8")
        items.append({"watch_id": data["watches"][i]["watch_id"], "lead_id": f"L{i}", "text_path": str(path),
                      "settle_class": "source:mfn"})
    return data, {"run_id": "r1", "items": items}


def _flag(item, verdict="likely_touches", quote="entered volume production", **over):
    return {"watch_id": item["watch_id"], "lead_id": item["lead_id"], "verdict": verdict, "quote": quote,
            "note": "x", "session_id": "s1", **over}


def test_shadow_apply_records_the_cell_and_changes_no_state(tmp_path) -> None:
    data, batch = _apply_setup(tmp_path, n=3)
    before = copy.deepcopy([{k: w.get(k) for k in ("status", "woken_by", "consumed_leads", "reactivations",
                                                     "judgments", "judgment")} for w in data["watches"]])
    items = batch["items"]
    result = {"run_id": "r1", "flags": [_flag(items[0], "likely_unrelated", None),
                                        _flag(items[1]),
                                        _flag(items[2], "cannot_tell", None)]}
    summary = sp.apply(data, batch, result, run_id="r1", settle=SHADOW)
    after = [{k: w.get(k) for k in ("status", "woken_by", "consumed_leads", "reactivations", "judgments", "judgment")}
             for w in data["watches"]]
    assert after == before                                  # 影子：一筆狀態都沒變
    cells = [ew.pair_flag(w, f"L{i}")["settle"] for i, w in enumerate(data["watches"])]
    assert [(c["would"], c["reason"]) for c in cells] == [(True, "unrelated"), (False, "likely_touches"),
                                                          (False, "cannot_tell")]
    assert summary["settle_would"] == 1 and summary["settle_mode"] == "shadow"
    assert all(ew.wake_screen(w) is None and w["status"] == "fired" for w in data["watches"])


def test_off_records_no_cell(tmp_path) -> None:
    data, batch = _apply_setup(tmp_path, n=1)
    sp.apply(data, batch, {"run_id": "r1", "flags": [_flag(batch["items"][0], "likely_unrelated", None)]},
             run_id="r1", settle={**SHADOW, "mode": "off"})
    assert "settle" not in ew.pair_flag(data["watches"][0], "L0")


def test_prepare_carries_the_class_but_the_prompt_does_not(tmp_path, monkeypatch) -> None:
    from crons import llm_step

    data = _fresh()
    _fired_semantic(data, 1)
    leads = {"L0": _lead(raw_text="Sivers entered volume production of the CW DFB laser array.")}
    batch = sp.prepare(data, leads, run_id="r1", text_dir=tmp_path,
                       fetcher=lambda lead: (lambda: lead["raw_text"]))
    assert batch["items"][0]["settle_class"] == "source:mfn"
    assert "source:mfn" not in llm_step.compose_prescreen_prompt(batch["items"])


# ---------------------------------------------------------------------------
# 判定紀錄：抄會不會歸位、看過預篩
# ---------------------------------------------------------------------------

def test_judgment_copies_the_cell_and_is_blind_by_default(tmp_path) -> None:
    data, batch = _apply_setup(tmp_path, n=2)
    sp.apply(data, batch, {"run_id": "r1", "flags": [_flag(i, "likely_unrelated", None) for i in batch["items"]]},
             run_id="r1", settle=SHADOW)
    first, second = data["watches"]
    ew.mark_prescreen_shown(second, ["L1"])                 # 佇列 --show-prescreen 印過 L1
    blind = ew.judge(data, first["watch_id"], touches=False, note="只是股權")
    saw = ew.judge(data, second["watch_id"], touches=True, note="量產", quote="entered volume production")
    assert blind["prescreen_settle"]["would"] is True and blind["saw_prescreen"] is False
    assert saw["saw_prescreen"] is True and saw["prescreen_verdict"] == "likely_unrelated"
    c = ew.prescreen_agreement(data, today=date.today())
    assert (c["judged"], c["agreed"], c["said_unrelated_judged_yes"], c["saw_prescreen"]) == (1, 1, 0, 1)


def test_judge_wake_copies_the_cell_too() -> None:
    watch = {"watch_id": "ew_w", "kind": "entity_filing_signal", "status": "fired", "wake_lead": "P1",
             "entities": ["co:axt"], "consumed_leads": ["E1"], "expires": "2027-01-01",
             "woken_by": {"lead_id": "E1", "screen": "pending", "at": "2026-12-11T00:00:00+00:00", "matched": ["E1"]}}
    data = {"watches": [watch]}
    cell = ew.settle_cell("likely_unrelated", complete=True, cls="edgar:8-K", settle=SHADOW)
    ew.flag(data, "ew_w", lead_id="E1", verdict="likely_unrelated", settle=cell)
    assert ew.wake_screen(watch) == "held_unrelated"         # 影子：照舊擋著等互動
    judgment = ew.judge_wake(data, "ew_w", touches=False, note="信用合約")
    assert judgment["prescreen_settle"] == cell and judgment["saw_prescreen"] is False


def test_flag_refuses_a_reason_outside_the_vocabulary(tmp_path) -> None:
    data, _batch = _apply_setup(tmp_path, n=1)
    with pytest.raises(ew.EventWatchError):
        ew.flag(data, data["watches"][0]["watch_id"], lead_id="L0", verdict="likely_unrelated",
                settle={"would": True, "reason": "looks_fine"})


# ---------------------------------------------------------------------------
# 判定佇列：預設不印預篩結論
# ---------------------------------------------------------------------------

NOTE, QUOTE = "只是信用合約修訂的理由句", "Amendment No. 3 to the Credit Agreement"


def _queue_data():
    semantic = {"watch_id": "ew_s", "kind": ew.SEMANTIC_KIND, "status": "fired", "condition": "量產或客戶具名",
                "source_ref": "thesis:x.md#1", "entities": [SIVERS], "consumed_leads": ["D1", "D2"],
                "expires": "2027-01-01",
                "woken_by": {"kind": ew.SEMANTIC_KIND, "lead_id": "D1", "at": "2026-12-11T00:00:00+00:00",
                             "matched": ["D1", "D2"], "shared_entities": [SIVERS]},
                "semantic_flags": {"D1": {"lead_id": "D1", "verdict": "likely_unrelated", "note": NOTE, "quote": QUOTE},
                                   "D2": {"lead_id": "D2", "verdict": "likely_touches", "note": NOTE, "quote": QUOTE}}}
    held = {"watch_id": "ew_w", "kind": "entity_filing_signal", "status": "fired", "wake_lead": "P1",
            "entities": ["co:axt"], "consumed_leads": ["E1"], "expires": "2027-01-01",
            "woken_by": {"lead_id": "E1", "screen": "pending", "at": "2026-12-11T00:00:00+00:00", "matched": ["E1"]},
            "semantic_flags": {"E1": {"lead_id": "E1", "verdict": "likely_unrelated", "note": NOTE, "quote": QUOTE}}}
    return {"schema_version": 1, "watches": [semantic, held]}


def _run_queue(monkeypatch, capsys, data, *argv):
    from engine_b import leads as leads_mod

    store = {"leads": {k: {"title": f"文件 {k}", "url": f"https://example.test/{k}", "source": "mfn:x"}
                       for k in ("D1", "D2", "E1", "P1")}}
    monkeypatch.setattr(leads_mod, "load", lambda *a, **k: store)
    monkeypatch.setattr(ew, "load_watches", lambda *a, **k: data)
    saved = []
    monkeypatch.setattr(ew, "save_watches", lambda *a, **k: saved.append(1))
    assert ew.main(list(argv)) == 0
    return capsys.readouterr().out, saved


@pytest.mark.parametrize("command", ["semantic-queue", "wake-queue"])
def test_queues_print_no_prescreen_by_default(monkeypatch, capsys, command) -> None:
    data = _queue_data()
    out, saved = _run_queue(monkeypatch, capsys, data, command)
    for word in ("likely_", "cannot_tell", "預篩：", "預篩（", "還沒標", NOTE, QUOTE):
        assert word not in out, word
    assert saved == [] and all("prescreen_shown" not in w for w in data["watches"])   # 預設照舊唯讀


def test_show_prescreen_prints_and_marks_what_was_shown(monkeypatch, capsys) -> None:
    data = _queue_data()
    out, saved = _run_queue(monkeypatch, capsys, data, "semantic-queue", "--show-prescreen")
    assert "likely_unrelated" in out and NOTE in out and "likely_touches" in out
    assert saved == [1] and set(data["watches"][0]["prescreen_shown"]) == {"D1", "D2"}
    assert "prescreen_shown" not in data["watches"][1]          # 沒印的那一條不算看過
    judgment = ew.judge(data, "ew_s", touches=False, note="無關", lead_id="D1")
    assert judgment["saw_prescreen"] is True


# ---------------------------------------------------------------------------
# #209 回補
# ---------------------------------------------------------------------------

def _backfill_data():
    data = _fresh()
    a = _semantic(data, source_ref="thesis:thesis/sivers_v4_lane_memo.md#1",
                  disproof_ref="thesis:thesis/sivers_v4_lane_memo.md#1")
    b = _semantic(data, source_ref="thesis:thesis/sivers_v4_lane_memo.md#2",
                  disproof_ref="thesis:thesis/sivers_v4_lane_memo.md#2")
    ended = _semantic(data, source_ref="thesis:thesis/sivers_v4_lane_memo.md#3",
                      disproof_ref="thesis:thesis/sivers_v4_lane_memo.md#3")
    # A：舊的醒法只記了叫醒它的 D0（判過、回 active），同一刻比中的 D1–D3 被吞（#209）；另有一份標過旗的 D9 不算吞
    a["consumed_leads"] = ["D0", "D1", "D2", "D3", "D9"]
    a["reactivations"] = [{"at": "2026-11-01T00:00:00+00:00", "woken_by": {"lead_id": "D0"}}]
    a["judgments"] = [{"lead_id": "D0", "touches": "no", "at": "2026-11-01T00:00:00+00:00"}]
    a["semantic_flags"] = {"D9": {"lead_id": "D9", "verdict": "cannot_tell"}}
    b["consumed_leads"] = ["D2", "DX"]                       # DX 不在線索帳
    ended["consumed_leads"] = ["D4"]
    ended["status"] = "consumed"                              # 已結束的不回補
    leads = {f"D{i}": _lead(first_seen=f"2026-11-0{i + 1}T00:00:00+00:00") for i in range(10)}
    return data, leads, a, b, ended


def test_backfill_wakes_open_waits_newest_first_with_a_daily_doc_cap() -> None:
    data, leads, a, b, ended = _backfill_data()
    assert ew.unrecorded_leads(a) == ["D1", "D2", "D3"] and ew.unrecorded_leads(ended) == ["D4"]
    day, stamp = date(2026, 12, 12), "2026-12-12T01:00:00+00:00"      # 台北 09:00
    first = ew.backfill_209(data, leads, today=day, limit=2, now=stamp)
    assert (first["docs"], first["pairs"], first["opened"]) == (2, 3, 2)          # D3、D2（D2 比中 A 與 B）
    # 剩下的含不在線索帳的那一份（照數、另標原因，不排）
    assert (first["remaining_docs"], first["remaining_pairs"], first["missing_docs"], first["missing_pairs"]) == \
        (2, 2, 1, 1)
    assert a["status"] == "fired" and a["woken_by"]["matched"] == ["D3", "D2"]
    assert a["woken_by"]["reason"] == ew.BACKFILL_REASON and set(a["woken_by"]["backfill"]) == {"D3", "D2"}
    assert b["status"] == "fired" and b["woken_by"]["lead_id"] == "D2"
    assert ended["status"] == "consumed" and "woken_by" not in ended or ended.get("woken_by") is None
    assert ew.pending_leads(a) == ["D3", "D2"]

    again = ew.backfill_209(data, leads, today=day, limit=2, now=stamp)              # 同一天第二次 sync：不多排
    assert (again["docs"], again["already_today"]) == (0, 2)
    nxt = ew.backfill_209(data, leads, today=date(2026, 12, 13), limit=2,           # 隔天：D1 併進 A 這一次醒來
                          now="2026-12-13T01:00:00+00:00")
    assert nxt["docs"] == 1 and a["woken_by"]["matched"] == ["D3", "D2", "D1"]
    assert ew.backfill_pending(data) == {"DX": [b["watch_id"]]}                     # 只剩不在帳上的那一份


def test_backfilled_pairs_go_down_the_same_judge_path_and_tally() -> None:
    data, leads, a, _b, _ended = _backfill_data()
    ew.backfill_209(data, leads, today=date(2026, 12, 12), limit=3)
    ew.flag(data, a["watch_id"], lead_id="D3", verdict="likely_touches", quote="q")
    ew.flag(data, a["watch_id"], lead_id="D2", verdict="likely_unrelated")
    ew.judge(data, a["watch_id"], touches=False, note="無關", lead_id="D2")
    assert a["status"] == "fired"                                  # 還有 D3、D1 沒判
    ew.judge(data, a["watch_id"], touches=False, note="無關", lead_id="D1")
    ew.judge(data, a["watch_id"], touches=False, note="無關", lead_id="D3")
    assert a["status"] == "active" and ew.unrecorded_leads(a) == []
    tally = ew.backfill_tally(data)
    assert (tally["pairs"], tally["likely_touches"], tally["judged"], tally["touches"]) == (4, 1, 3, 0)


def test_backfill_wake_is_not_counted_as_woken_today() -> None:
    data, leads, a, _b, _ended = _backfill_data()
    ew.backfill_209(data, leads, today=date.today(), limit=1)
    assert a["status"] == "fired"
    from datetime import datetime

    assert not heartbeat._woke_on(a, datetime.now().astimezone().date())


# ---------------------------------------------------------------------------
# 心跳那一行
# ---------------------------------------------------------------------------

def test_shadow_line_counts_and_says_wait_for_you_after_expiry(tmp_path) -> None:
    data, batch = _apply_setup(tmp_path, n=2)
    sp.apply(data, batch, {"run_id": "r1", "flags": [_flag(i, "likely_unrelated", None) for i in batch["items"]]},
             run_id="r1", settle=SHADOW)
    for w in data["watches"]:
        for entry in w["semantic_flags"].values():
            entry["at"] = "2026-12-12T00:00:00+00:00"
    ew.judge(data, data["watches"][0]["watch_id"], touches=True, note="其實觸及", quote="entered volume production")
    data["watches"][1]["prescreen_shown"] = {"L1": "2026-12-12T01:00:00+00:00"}
    ew.judge(data, data["watches"][1]["watch_id"], touches=False, note="看過才判的")
    line = ew.settle_shadow_line(data, settle=SHADOW, today=date(2026, 12, 12))
    assert line.startswith("歸位影子第 2 天／28")
    assert "程式會歸位 2 對、其中已有獨立判定 1 對" in line
    assert f"改判觸及 1 對〔{data['watches'][0]['watch_id']}〕" in line and "看過預篩不計 1 筆" in line
    late = ew.settle_shadow_line(data, settle=SHADOW, today=date(2027, 1, 8))
    assert late.startswith("**歸位影子期滿（第 29 天／28），等你看**")
    assert "#209 回補剩 0 對" in line
