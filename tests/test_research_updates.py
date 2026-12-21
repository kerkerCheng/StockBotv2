from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from crons import research_delivery
from webapp import api, research_updates

DAY = date(2026, 12, 21)
ROW = dict(ticker="T", company_id="co:T", brief_id="new", bet_line={"stake": "產能", "disproof": {"condition": "被取代"}})


def version(key):
    return dict(ticker="T", company_id="co:T", brief_id=key, created_at=f"2026-12-{18 if key == 'old' else 21}T04:30:00+08:00",
                slots=[dict(key="position", text=key)], disproof=key)


def board():
    return dict(today=str(DAY), groups={"open": [ROW]}, personal_decisions={"co:T": {"brief_id": "old"}})


def test_decision_is_never_a_maintenance_trigger():
    pages = {"co:T": dict(ROW)}
    data = board()
    row = dict(ROW, choice={"pending": True}, personal_decision={"new_research": True})
    assert not list(research_delivery.maintenance_questions({"T": row}, pages))
    row["rewrite"] = ["已到核查日"]
    assert "已到核查日" in next(research_delivery.maintenance_questions({"T": row}, pages))
    assert "story-page gaps" in next(research_delivery.maintenance_questions({"T": ROW}, {"co:T": dict(ROW, brief_id="old")}))
    assert "未核" in next(research_delivery.maintenance_questions({"T": ROW}, {"co:T": dict(ROW, ticker="X")}))
    assert data["personal_decisions"]["co:T"]["brief_id"] == "old"


@pytest.mark.parametrize("change", [{}, {"ticker": "X"}, {"company_id": "co:Y"}, {"retracted": True},
                                     {"brief_id": "another"}, {"created_at": "2026-11-15T00:00:00+08:00"},
                                     {"created_at": "2026-12-22T00:00:00+08:00"}, {"slots": None}])
def test_visible_revision_requires_both_versions_and_exact_last_choice(tmp_path, change):
    data = board()
    def lookup(t, key):
        return version(key) if key == "old" else dict(version(key), **change)
    updates = research_updates.build(data, DAY, tmp_path, lookup=lookup)
    view = api._update_for(updates, data, "T", "co:T", "new")
    if change:
        assert view["revision"] is None and "stake" not in view
    else:
        assert view["revision"] == {"date": str(DAY), "sections": ["供應位置", "反證"]}
        assert view["stake"] == "產能" and view["disproof"] == "被取代"
        assert "check" not in view
    assert not api._update_for(updates, data, "T", "co:Z", "new")
    assert not api._update_for(updates, data, "T", "co:T", "newer")
    data["personal_decisions"]["co:T"]["brief_id"] = "another"
    assert not api._update_for(updates, data, "T", "co:T", "new")
    assert "rows" not in research_updates.build(dict(data, as_of=str(DAY)), DAY, tmp_path, lookup=lookup)


def test_no_prior_day_or_stale_app_update(monkeypatch):
    day = str(datetime.now(timezone(timedelta(hours=8))).date())
    payload = dict(as_of=day, research_updates={"date": day, "rows": {"T": {}}})
    freshness = SimpleNamespace(state="fresh")
    monkeypatch.setattr(api, "_state", lambda request: SimpleNamespace(read=lambda kind: (payload, freshness)))
    assert api._today_updates(None, dict(today=day))
    assert not api._today_updates(None, dict(today=day, as_of=day))
    freshness.state = "stale"
    assert not api._today_updates(None, dict(today=day))
    freshness.state = "fresh"
    payload["as_of"] = "2020-01-01"
    assert not api._today_updates(None, dict(today=day))


def test_intraday_story_can_refresh_even_before_daily_publish(monkeypatch):
    from alpha.providers import briefs
    from webapp.materialize import _attach_revisions
    data = board()
    monkeypatch.setattr(briefs, "raw_record", lambda t, key: version(key))
    _attach_revisions(data, DAY)
    view = api._update_for({}, data, "T", "co:T", "new")
    assert view["revision"]["sections"] == ["供應位置", "反證"]
    assert "check" not in view
    old = dict(data["research_revisions"]["rows"]["T"], check={"direction": "維持"}, level="core")
    updates = {"rows": {"T": old}}
    assert "check" not in api._update_for(updates, data, "T", "co:T", "new", "observe")
    assert "check" in api._update_for(updates, data, "T", "co:T", "new", "core")
