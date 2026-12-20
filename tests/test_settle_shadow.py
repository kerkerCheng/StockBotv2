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

def _same_version(tmp_path, monkeypatch):
    """同版對照使用真的預篩批次，孤立的旗標或引文沒有足夠證據算同版。"""
    monkeypatch.setattr(sp, "TEXT_DIR", tmp_path)
    data = _fresh()
    _fired_semantic(data, 2)
    live = {}
    for i, w in enumerate(data["watches"]):
        lid = "lead_" + str(i) * 32
        w["woken_by"]["lead_id"] = lid
        live[lid] = _lead(lead_id=lid, source="mops:1234.TW", company_id=None, url=f"https://example.org/news/{i}",
                          raw_text="The CW DFB laser array entered volume production in Q3.")
    return data, sp.prepare(data, live, run_id="r1", text_dir=tmp_path), live


def test_judgment_copies_the_cell_and_is_blind_by_default(tmp_path, monkeypatch) -> None:
    data, batch, live = _same_version(tmp_path, monkeypatch)
    sp.apply(data, batch, {"run_id": "r1", "flags": [_flag(i, "likely_unrelated", None) for i in batch["items"]]},
             run_id="r1", settle=SHADOW)
    first, second = data["watches"]
    ew.mark_prescreen_shown(second, [ew.current_lead(second)])
    blind = ew.judge(data, first["watch_id"], touches=False, note="只是股權", leads=live)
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
    assert judgment["prescreen_settle"] == cell
    # R2 B1：叫醒佇列的母體本身就透露預篩結論——沒加 --show-prescreen 也記成看過、量測不計
    assert judgment["saw_prescreen"] is True and judgment["saw_prescreen_why"] == ew.WAKE_QUEUE_POPULATION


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

def test_shadow_line_counts_and_says_wait_for_you_after_expiry(tmp_path, monkeypatch) -> None:
    data, batch, live = _same_version(tmp_path, monkeypatch)
    sp.apply(data, batch, {"run_id": "r1", "flags": [_flag(i, "likely_unrelated", None) for i in batch["items"]]},
             run_id="r1", settle=SHADOW)
    for w in data["watches"]:
        for entry in w["semantic_flags"].values():
            entry["at"] = "2026-12-12T00:00:00+00:00"
    ew.judge(data, data["watches"][0]["watch_id"], touches=True, note="其實觸及", quote="entered volume production", leads=live)
    data["watches"][1]["prescreen_shown"] = {ew.current_lead(data["watches"][1]): "2026-12-12T01:00:00+00:00"}
    ew.judge(data, data["watches"][1]["watch_id"], touches=False, note="看過才判的")
    line = ew.settle_shadow_line(data, settle=SHADOW, today=date(2026, 12, 12), backfill_limit=40)
    assert line.startswith("歸位影子第 2 天／28")
    assert "程式會歸位 2 對、其中已有獨立判定 1 對" in line
    assert f"改判觸及 1 對〔{data['watches'][0]['watch_id']}〕" in line and "看過預篩不計 1 筆（其中叫醒類 0" in line
    late = ew.settle_shadow_line(data, settle=SHADOW, today=date(2027, 1, 8), backfill_limit=40)
    assert late.startswith("**歸位影子期滿（第 29 天／28），等你看**")
    assert "#209 回補剩 0 對" in line and "整條收掉沒逐份判 0 份（0 條；敘事收尾 0、判觸及 0）" in line
    paused = ew.settle_shadow_line(data, settle=SHADOW, today=date(2026, 12, 12), backfill_limit=0)
    assert "#209 回補暫停（每天 0 份）、剩 0 對" in paused       # 關著就說關著，不是每天一樣的「剩 N 對」


# ---------------------------------------------------------------------------
# 2026-12-11 R2（9E.4＋9E.5 NO_GO）之後補的：沒被測試守著的五個變異、手動回 active、敘事整條收掉
# ---------------------------------------------------------------------------

def test_show_prescreen_also_marks_docs_that_arrived_while_awake(monkeypatch, capsys) -> None:
    """M3：印了「醒著之後才到」那幾份的結論，也要記成看過。"""
    data = _queue_data()
    semantic = data["watches"][0]
    monkeypatch.setattr(ew, "fresh_matches",
                        lambda watch, store: [("D3", [SIVERS])] if watch is semantic else [])
    out, _saved = _run_queue(monkeypatch, capsys, data, "semantic-queue", "--show-prescreen")
    assert "D3（醒著之後才到）" in out and "D3" in semantic["prescreen_shown"]


def test_wake_queue_show_prescreen_marks_the_current_doc(monkeypatch, capsys) -> None:
    """M4：叫醒佇列印了現在輪到的那一份的結論，也要記成看過（判定另外一律記看過，見 B1）。"""
    data = _queue_data()
    _out, saved = _run_queue(monkeypatch, capsys, data, "wake-queue", "--show-prescreen")
    assert saved == [1] and set(data["watches"][1]["prescreen_shown"]) == {"E1"}


def test_docs_matched_in_a_wake_are_not_swallowed_before_judging() -> None:
    """M5：9E.4 之後的醒法——同一刻比中的都在 `matched`，還沒判也不是 #209 吞掉的，不回補。"""
    data = _fresh()
    watch = _semantic(data)
    watch["status"] = "fired"
    watch["consumed_leads"] = ["D0", "D5"]
    watch["woken_by"] = {"kind": ew.SEMANTIC_KIND, "lead_id": "D0", "matched": ["D0", "D5"],
                         "at": "2026-12-11T00:00:00+00:00"}
    assert ew.unrecorded_leads(watch) == [] and ew.backfill_pending(data) == {}
    assert ew.pending_leads(watch) == ["D0", "D5"]                       # 它們在判定佇列裡，不在回補裡


def test_backfill_daily_cap_counts_by_the_taipei_day() -> None:
    """M10：daily 05:30 台北＝前一天 UTC；每日上限照排程時區的日期數。"""
    data, leads, *_rest = _backfill_data()
    ew.backfill_209(data, leads, today=date(2026, 12, 12), limit=1, now="2026-12-11T21:30:00+00:00")
    assert ew.backfilled_on(data, date(2026, 12, 12)) == {"D3"}
    assert ew.backfilled_on(data, date(2026, 12, 11)) == set()


def test_backfill_leaves_wake_kinds_alone() -> None:
    """M15：只回補語意等待；叫醒類（追源／讀圖）沒紀錄的配對是沒量的剩餘，不排（R2 S3）。"""
    data = _fresh()
    data["watches"].append({"watch_id": "ew_w", "kind": "entity_filing_signal", "status": "active", "wake_lead": "P1",
                            "entities": ["co:axt"], "consumed_leads": ["E1"], "expires": "2027-01-01"})
    assert ew.unrecorded_leads(data["watches"][0]) == ["E1"] and ew.backfill_pending(data) == {}


def test_manual_reactivate_refuses_a_semantic_wait_with_unjudged_docs() -> None:
    """S1：手動回 active 會把沒判的文件算成看過——拒收；逐份判完自己回 active。叫醒類照舊可以（放行本身的語意）。"""
    data = _queue_data()
    with pytest.raises(ew.EventWatchError, match="2 份文件沒判"):
        ew.reactivate(data, "ew_s", note="手動")
    assert data["watches"][0]["status"] == "fired"
    ew.judge(data, "ew_s", touches=False, note="無關", lead_id="D1")
    ew.judge(data, "ew_s", touches=False, note="無關", lead_id="D2")
    assert data["watches"][0]["status"] == "active"
    ew.reactivate(data, "ew_w")
    assert data["watches"][1]["status"] == "active"


@pytest.mark.parametrize("disposition, judge_d1, unjudged, attributed", [
    ("still_holds", True, ["D2"], None),
    ("still_holds", False, ["D1", "D2"], None),
    ("thesis_changed", False, ["D1", "D2"], None),       # 兩份都沒判：看不出是哪一份讓 thesis 變了，不掛（覆核 F1）
    ("thesis_changed", True, [], "D2"),                  # D1 判過無關、只剩 D2：掛在 D2，不是叫醒它的 D1
])
def test_narrative_ack_records_each_doc_it_closes_without_judging(disposition, judge_d1, unjudged, attributed) -> None:
    """B2：敘事改寫整條收掉醒著的語意等待時，沒逐份判的文件逐份記下（不是判過觸及），計數器數得到。"""
    from engine_b import narrative_watches as nw

    data = _queue_data()
    semantic = data["watches"][0]
    semantic["source_ref"] = "brief:SIVE.ST#d1"
    if judge_d1:
        ew.judge(data, "ew_s", touches=False, note="無關", lead_id="D1")          # D1 逐份判過
    assert nw._apply_ack(data, "ew_s", disposition, "敘事照舊", "br_y") == "fired"
    assert semantic["status"] == "consumed" and semantic["closed"]["unjudged_leads"] == unjudged
    if disposition == "thesis_changed":
        assert semantic["judgment"]["lead_id"] == attributed
    n = len(unjudged)
    assert ew.closed_unjudged_counts(data) == {"watches": int(n > 0), "docs": n, "narrative_ack": n, "judge_touches": 0}
    assert f"整條收掉沒逐份判 {n} 份（{int(n > 0)} 條；敘事收尾 {n}、判觸及 0）" in ew.settle_shadow_line(
        data, settle=SHADOW, today=date(2026, 12, 12), backfill_limit=40)


def test_judging_one_doc_touched_records_the_rest_it_closes() -> None:
    """覆核 F1：判一份觸及就整條收掉——同一次醒來其餘沒判的逐份記下、計數器數得到；先把其餘判完就沒有剩。"""
    data = _queue_data()
    ew.judge(data, "ew_s", touches=True, note="觸及", quote="entered volume production", lead_id="D1")
    semantic = data["watches"][0]
    assert semantic["status"] == "consumed" and semantic["judgment"]["unjudged_leads"] == ["D2"]
    assert ew.closed_unjudged_counts(data) == {"watches": 1, "docs": 1, "narrative_ack": 0, "judge_touches": 1}
    assert "敘事收尾 0、判觸及 1" in ew.settle_shadow_line(data, settle=SHADOW, today=date(2026, 12, 12),
                                                         backfill_limit=40)
    ordered = _queue_data()
    ew.judge(ordered, "ew_s", touches=False, note="無關", lead_id="D2")
    ew.judge(ordered, "ew_s", touches=True, note="觸及", quote="entered volume production", lead_id="D1")
    assert ordered["watches"][0]["judgment"]["unjudged_leads"] == []
    assert ew.closed_unjudged_counts(ordered)["docs"] == 0


def test_backfill_tally_counts_docs_closed_by_judging_one_touched() -> None:
    data, leads, a, _b, _ended = _backfill_data()
    ew.backfill_209(data, leads, today=date(2026, 12, 12), limit=3)
    first = ew.pending_leads(a)[0]
    ew.judge(data, a["watch_id"], touches=True, note="觸及", quote="entered volume production", lead_id=first)
    tally = ew.backfill_tally(data)
    assert (tally["judged"], tally["touches"]) == (1, 1)
    assert tally["closed_unjudged"] == len(a["judgment"]["unjudged_leads"]) >= 1


def test_real_config_shadow_starts_after_the_day_it_landed() -> None:
    """覆核 F3：讀真的 config——9E.5 在 12-11 10:10 落地、當天 daily 早已跑完，影子起日不得早於 12-12（R2 N3）；
    `on` 在 9E.10 之前由 loader 拒載（另有測試），這裡只守起日與天數。"""
    settle = ew.load_config()["settle"]
    assert settle["mode"] == "shadow"
    assert date.fromisoformat(str(settle["shadow_from"])) >= date(2026, 12, 12)
    assert int(settle["shadow_days"]) == 28


def test_real_config_backfill_is_the_reviewed_daily_load() -> None:
    """覆核 F3：#209 回補 12-11 R2 NO_GO 之後關過（每天 0 份），F1／F3 修好、窄範圍覆核 GO 之後同日開回 40。
    這個值是排程 drain 每天多判的量（40 份文件約 300～600 對）——改它要在同一個 commit 改這一條、說明為什麼，不要只改 config。"""
    assert int(ew.load_config()["backfill_docs_per_day"]) == 40


def test_backfill_tally_counts_docs_closed_by_a_narrative_rewrite_apart() -> None:
    from engine_b import narrative_watches as nw

    data, leads, a, _b, _ended = _backfill_data()
    a["source_ref"] = "brief:SIVE.ST#d1"
    ew.backfill_209(data, leads, today=date(2026, 12, 12), limit=3)
    ew.judge(data, a["watch_id"], touches=False, note="無關", lead_id="D3")
    nw._apply_ack(data, a["watch_id"], "still_holds", "敘事照舊", "br_y")
    tally = ew.backfill_tally(data)
    assert (tally["judged"], tally["closed_unjudged"]) == (1, 2)                # D2、D1 整條收掉、沒逐份判
