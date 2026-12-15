"""daily ②c 財報落後自動補（`engine_c/filing_autosync.py`，2026-12-15 使用者「Ok go」）。

要驗的是三件事：①沒落後不連網；②過了期限還沒補過就補、補過仍落後只每 7 天重查（6594.T 那種對方遲交的不天天重跑）；
③一個來源壞掉不帶走其他來源、錯誤訊息裡沒有 key、排程 drain 的身分連入口都過不去。
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from engine_c import filing_autosync as fa

TODAY = date(2026, 12, 15)
LATE = [{"ticker": "6594.T", "period": "2026-09-30", "due": "2026-11-14"}]


@pytest.mark.parametrize("lagging,last,go,word", [
    ([], None, False, "沒有落後"),
    (LATE, None, True, "還沒補過"),
    (LATE, date(2026, 11, 10), True, "過了期限還沒補過"),      # 上次補在期限之前
    (LATE, date(2026, 11, 14), True, "過了期限還沒補過"),      # 期限當天補的也要再補一次（當天可能還沒上架）
    (LATE, date(2026, 12, 10), False, "2026-12-17 再查"),     # 補過、對方還沒交
    (LATE, date(2026, 12, 8), True, "7 天重查"),
])
def test_decide(lagging, last, go, word) -> None:
    got, why = fa.decide(lagging, last, TODAY)
    assert got is go and word in why, why


def _source(key, lagging, *, module_last=None, ok=True, calls=None, boom=None):
    def sync():
        calls.append(key)
        if boom:
            raise RuntimeError(boom)
        return ok, f"{key} 補了"
    return fa.Source(key, lambda: lagging, lambda: module_last, sync)


def test_only_lagging_sources_sync_and_the_state_remembers(tmp_path: Path) -> None:
    calls: list[str] = []
    state = tmp_path / "s.json"
    sources = [_source("tw", [], calls=calls), _source("jp", LATE, calls=calls),
               _source("kr", LATE, module_last=date(2026, 12, 15), calls=calls)]   # 韓國今天互動跑過
    out = fa.run(TODAY, sources=sources, state_path=state)
    assert calls == ["jp"]
    assert [out["sources"][k]["outcome"] for k in ("tw", "jp", "kr")] == ["skipped", "ok", "skipped"]
    assert json.loads(state.read_text(encoding="utf-8"))["jp"]["outcome"] == "ok"
    calls.clear()
    again = fa.run(TODAY, sources=sources, state_path=state)                 # 同一天再跑：補過了、不重跑
    assert calls == [] and "再查" in again["sources"]["jp"]["why"]


def test_dry_run_neither_syncs_nor_writes(tmp_path: Path) -> None:
    calls: list[str] = []
    out = fa.run(TODAY, sources=[_source("jp", LATE, calls=calls)], state_path=tmp_path / "s.json", dry_run=True)
    assert calls == [] and out["sources"]["jp"]["outcome"] == "would_sync" and not (tmp_path / "s.json").exists()


def test_one_broken_source_does_not_take_the_others_and_keys_are_redacted(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("EDINET_API_KEY", "EDINETSECRET123")
    monkeypatch.setenv("OPENDART_API_KEY", "DARTSECRET456")
    calls: list[str] = []
    sources = [_source("jp", LATE, calls=calls, boom="HTTP 500 for ?Subscription-Key=EDINETSECRET123"),
               _source("kr", LATE, calls=calls, ok=False)]
    out = fa.run(TODAY, sources=sources, state_path=tmp_path / "s.json")
    assert calls == ["jp", "kr"]
    assert out["sources"]["jp"]["outcome"] == "error" and out["sources"]["kr"]["outcome"] == "failed"
    text = fa.render(out) + json.dumps(out, ensure_ascii=False) + (tmp_path / "s.json").read_text(encoding="utf-8")
    assert "EDINETSECRET123" not in text and "DARTSECRET456" not in text


def test_the_drain_identity_is_refused_before_any_network(monkeypatch, capsys) -> None:
    monkeypatch.setenv("STOCKBOT_WRITER_OWNER", "scheduled_drain")

    def forbidden(*_a, **_k):
        raise AssertionError("排程 drain 的身分不得走到判斷或連網")

    monkeypatch.setattr(fa, "default_sources", forbidden)
    assert fa.main([]) == 2
    assert "scheduled_drain" in capsys.readouterr().err


@pytest.mark.parametrize("module_name", ["edinet_history", "dart_history"])
def test_jp_kr_entries_refuse_the_drain_identity_before_fetching(module_name, monkeypatch) -> None:
    import importlib

    module = importlib.import_module(f"engine_c.{module_name}")
    monkeypatch.setenv("STOCKBOT_WRITER_OWNER", "scheduled_drain")

    def forbidden(*_a, **_k):
        raise AssertionError("身分不收就不得連網")

    monkeypatch.setattr(module, "run", forbidden)
    assert module.main(["--sync"]) == 2
    monkeypatch.setenv("STOCKBOT_WRITER_OWNER", "scheduled")              # daily 的子行程照常往下走
    with pytest.raises(AssertionError, match="不得連網"):
        module.main(["--sync"])
