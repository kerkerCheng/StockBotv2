"""只在本輪待判的原題帶出現行敘事歸屬，與新聞比對、預篩答案分開。"""
from copy import deepcopy
import json
from types import SimpleNamespace as NS

import pytest

from engine_b import disproof, event_watch as ew, impact, leads, research_handoff as rh, semantic_prescreen as sp
from tests.test_phase10_capacity import KEY, sample
from tests.test_impact import BRIEFS, WATCHES, _ctx


@pytest.fixture
def records(monkeypatch):
    from identity import registry

    def current(*, verified_history):
        verified_history.update({br.ticker: ["prior_" + br.ticker, br.brief_id] for br in BRIEFS})
        return BRIEFS

    names = {br.company_id: br.ticker for br in BRIEFS}
    resolver = NS(research_ticker=names.get)
    monkeypatch.setattr(registry, "get_registry", lambda: resolver)
    monkeypatch.setattr(disproof, "current_briefs", current)
    monkeypatch.setattr(disproof, "load_lifecycle", lambda: {})
    return resolver


def fired(template, key):
    return dict(template, status="fired", woken_by={"lead_id": key},
                semantic_flags={key: {"verdict": "DO_NOT_SHOW"}})


def test_owned_by_two_readings_and_old_questions_not_issuer(records):
    a, b = [fired(w, KEY) for w in WATCHES]
    b.update(source_ref="brief:prior_8996.TW#2", entities=["co:mtar"])
    unknown = dict(a, watch_id="ew_3", source_ref="reading:gone#1", entities=["co:kaori"])
    result = impact.pending_owners([a, b, unknown])
    assert result == {"ew_1": ["MTARTECH.NS", "ZZZ"], "ew_2": ["8996.TW"], "ew_3": []}
    assert result["ew_1"] == _ctx(BRIEFS).watch_owner["ew_1"]


def test_actual_pending_files_only_and_no_second_call_to_poll(records):
    a, b = [fired(w, KEY) for w in WATCHES]
    a["woken_by"]["matched"] = [KEY, "another"]
    a["judgments"] = [{"lead_id": KEY, "touches": "no"}]
    b["status"] = "active"
    assert impact.pending_owners([a, b], document=KEY) == {}
    assert impact.pending_owners([a, b], document="another") == {"ew_1": ["MTARTECH.NS", "ZZZ"]}
    assert impact.pending_owners([a, b]) == {"ew_1": ["MTARTECH.NS", "ZZZ"]}


def test_semantic_queue_actually_labels_a_shared_question_once(monkeypatch, records, capsys):
    watch = fired(WATCHES[0], KEY)
    data = {"watches": [watch]}
    before = deepcopy(data)
    monkeypatch.setattr(ew, "load_watches", lambda: data)
    monkeypatch.setattr(ew, "save_watches", lambda _: pytest.fail("唯讀"))
    monkeypatch.setattr(leads, "load", lambda: {"leads": {}})
    monkeypatch.setattr(ew, "_document_hint", lambda *_: None)
    assert ew.main(["semantic-queue"]) == 0
    view = capsys.readouterr().out
    assert view.count("本題回看敘事") == 1 and "MTARTECH.NS、ZZZ" in view
    assert "DO_NOT_SHOW" not in view and data == before
    watch["source_ref"] = "reading:gone#1"
    assert ew.main(["semantic-queue"]) == 0
    view = capsys.readouterr().out
    assert "未核到現行個股敘事，照原題查" in view and watch["condition"] in view
    assert "MTARTECH.NS" not in view and "DO_NOT_SHOW" not in view


def test_file_handoff_is_exactly_the_pending_subset_without_answer_hints(monkeypatch, tmp_path, records):
    folder = tmp_path / "heartbeat"
    folder.mkdir()
    batch, watches, live, when = sample(monkeypatch, tmp_path / "semantic_text")
    for w, original in zip(watches, WATCHES):
        w["source_ref"] = original["source_ref"]
        w["semantic_flags"] = {KEY: {"verdict": "DO_NOT_SHOW"}}
    # 用加入歸屬的原題重新準備一批，第一題到交接時已經判完。
    watches[0].pop("judgments")
    batch = sp.prepare({}, live, run_id="run", text_dir=tmp_path / "semantic_text",
                       fetcher=lambda _: lambda: "一二三四五六七八九十")
    when = rh.datetime.fromisoformat(batch["handoff"]["at"])
    batch["run_date"] = when.astimezone(rh.TPE).date().isoformat()
    watches[0]["judgments"] = [{"lead_id": KEY, "touches": "no", "at": when.isoformat()}]
    monkeypatch.setattr(ew, "load_watches", lambda **kw: {"watches": watches})
    monkeypatch.setattr(leads, "load", lambda: {"leads": live})
    day = batch["run_date"]
    (folder / f"prescreen_batch_{day}.json").write_text(json.dumps(batch))
    record = dict(date=day, run_id="run", status="completed", started_at=when.isoformat(),
                  writer_lock={"released_at": when.isoformat()},
                  steps=[{"key": k, "status": "ok"} for k in ("10a_prescreen_prepare",
                         "10b_integrity_after_prescreen", "17_finalize")], finished_at=when.isoformat())
    (folder / f"daily_run_{day}.json").write_text(json.dumps(record))
    result = rh.current(day, folder, document=KEY)
    assert result["review_tickers"] == {"ew_1": ["8996.TW"]}
    assert "DO_NOT_SHOW" not in str(result)
    assert not any("review_tickers" in src for src in (rh.current(day, folder), rh.summary(day, folder)))
    live[KEY]["refs"] = {"trace_storage_permission": "local_only"}
    hidden = rh.current(day, folder, document=KEY)
    assert hidden["conditions"] == hidden["review_tickers"] == {}


@pytest.mark.parametrize("issue", ["valid", "mixed_company", "retraction", "broken"])
def test_one_read_of_actual_version_selector_loses_no_original_question(monkeypatch, tmp_path, issue):
    from alpha.narrative.contracts import RECORD_VERSION_V2
    from alpha.providers import briefs
    from identity import registry

    calls = []
    rows = [NS(ticker="8996.TW", brief_id=bid, company_id="co:kaori", record_version=RECORD_VERSION_V2,
               created_at=i, retracted=False) for i, bid in enumerate(["old", "now"])]
    if issue == "mixed_company":
        rows[0].company_id = "co:unknown"
    elif issue == "retraction":
        rows[1].retracted = True
    (tmp_path / "8996.TW.jsonl").touch()
    monkeypatch.setattr(briefs, "BRIEF_DIR", tmp_path)

    def read(t):
        calls.append(t)
        return rows, (["未能讀取另一版"] if issue == "broken" else [])

    monkeypatch.setattr(briefs, "read_brief_records", read)
    monkeypatch.setattr(disproof, "load_lifecycle", lambda: {})
    monkeypatch.setattr(registry, "get_registry", lambda: NS(research_ticker={"co:kaori": "8996.TW"}.get))
    watch = dict(fired(WATCHES[0], KEY), source_ref="brief:old#1")
    assert impact.pending_owners([watch]) == {"ew_1": (["8996.TW"] if issue == "valid" else [])}
    assert calls == ["8996.TW"]
    assert disproof.current_briefs() == ([] if issue == "retraction" else [rows[1]])


def test_old_question_changed_before_reading_does_not_reuse_hint(records):
    a, b = [fired(w, KEY) for w in WATCHES]
    assert impact.pending_owners([a, dict(b, watch_id=a["watch_id"])]) == {"ew_1": []}
    a.update(source_ref="reading:now_different#1")
    assert impact.pending_owners([a]) == {"ew_1": []}
    assert impact.pending_owners([dict(b, kind="date")]) == {}


def test_partial_data_marks_unknown_and_never_guesses_a_company(monkeypatch, records):
    watch = fired(WATCHES[1], KEY)
    records.research_ticker = lambda _: "WRONG"
    assert impact.pending_owners([watch]) == {"ew_2": []}
    monkeypatch.setattr(disproof, "load_lifecycle", lambda: None)
    assert impact.pending_owners([watch]) == {"ew_2": []}
    monkeypatch.setattr(disproof, "load_lifecycle", lambda: (_ for _ in ()).throw(OSError("broken")))
    assert impact.pending_owners([watch]) == {"ew_2": []}
