"""故事頁書架（2026-12-04 使用者「有做深的需要再app上列到前面？ 然後是不是也要標有沒有過時？」→「APP 照做」）。

四件事各自守：
1. 「寫之後」只列指得回編號、而且真的在寫之後的事（敘事換版、新一手、等待判碰到／醒來還沒判、對帳日過了）；
   讀不到的來源寫「沒比到」，不壓成沒有（L16）。
2. 押的那一層讀圖要重讀、敘事該重寫是**現在的狀態**，照抄；沒押的層不算。
3. 書架只在有故事頁的檔上出現、不進新鮮度身分；API 照寫的日期新到舊排，候選清單本身的順序不動（閱讀順序不是推薦）。
4. 原文節錄的入庫時刻取 git 第一次加入那一筆；沒 commit 的退回修改時間；讀不到＝缺席不是 0。
"""
from __future__ import annotations

import os
import subprocess
from datetime import date, datetime, timedelta, timezone

import pytest
from starlette.testclient import TestClient

from webapp.api import NOTHING_SINCE, create_app
from webapp.materialize import _raw_excerpts_by_company, materialize_view, write_vocabularies
from webapp.store import ArtifactStore
from webapp.story_shelf import shelf_entry, story_since

from test_webapp_home_cards import _with_card_panels
from test_webapp_materialize import fake_view

CO = "co:example"
BASE = "2026-11-27T04:00:00+00:00"
RECORD = {"page_id": "sp_1", "created_at": BASE}


def _since(**kwargs):
    args = {"company_id": CO, "stale": False, "current_brief_id": "nb_now", "current_brief_on": "2026-11-27",
            "watches": [], "raw": {"by_company": {}}}
    args.update(kwargs)
    return story_since(RECORD, **args)


def _kinds(result):
    return [item["kind"] for item in result["items"]]


# ---------------------------------------------------------------------------
# 1. 寫之後
# ---------------------------------------------------------------------------

def test_nothing_after_the_page_means_no_items_and_nothing_absent() -> None:
    result = _since()
    assert result == {"since": BASE, "items": [], "absent": []}


def test_a_new_narrative_version_is_named_with_its_id() -> None:
    result = _since(stale=True, current_brief_id="nb_new", current_brief_on="2026-12-01")
    assert result["items"][0]["kind"] == "brief_changed" and result["items"][0]["refs"] == ["nb_new"]
    assert "2026-12-01" in result["items"][0]["text"]
    assert _since(stale=False, current_brief_id="nb_new")["items"] == []      # 對得上現行版＝不是換版


def test_only_excerpts_added_after_the_page_count_newest_first() -> None:
    files = [{"name": "old_before.md", "added_at": "2026-11-20T00:00:00+00:00"},
             {"name": "a_after.md", "added_at": "2026-11-28T00:00:00+00:00"},
             {"name": "b_after.md", "added_at": "2026-12-02T00:00:00+00:00"},
             {"name": "c_after.md", "added_at": "2026-12-01T00:00:00+00:00"},
             {"name": "d_after.md", "added_at": "2026-11-29T00:00:00+00:00"},
             {"name": "no_stamp.md", "added_at": None}]
    result = _since(raw={"by_company": {CO: files, "co:other": [{"name": "x.md", "added_at": "2026-12-03T00:00:00+00:00"}]}})
    (item,) = result["items"]
    assert item["kind"] == "new_primary"
    assert item["refs"] == ["b_after.md", "c_after.md", "d_after.md", "a_after.md"]
    assert "新一手入庫 4 份" in item["text"] and "等 4 份" in item["text"] and "old_before" not in item["text"]


def test_a_touched_judgment_lives_in_the_singular_field_and_a_no_does_not_count() -> None:
    """`engine_b.event_watch.judge`：判碰到寫 `judgment`（單數）；判無關進 `judgments`、woken_by 清掉、回去等。"""
    touched = {"watch_id": "ew_0101_x", "entities": [CO], "status": "consumed", "condition": "客戶改用第二家",
               "judgment": {"at": "2026-12-01T00:00:00+00:00", "touches": "yes"}}
    before = {**touched, "watch_id": "ew_0102_x", "judgment": {"at": "2026-11-01T00:00:00+00:00", "touches": "yes"}}
    no = {"watch_id": "ew_0103_x", "entities": [CO], "status": "active", "woken_by": None,
          "judgments": [{"at": "2026-12-01T00:00:00+00:00", "touches": "no"}]}
    other = {**touched, "watch_id": "ew_0104_x", "entities": ["co:other"]}
    result = _since(watches=[touched, before, no, other])
    assert _kinds(result) == ["wait_touched"] and result["items"][0]["refs"] == ["ew_0101_x"]
    assert "ew_0101" in result["items"][0]["text"] and "客戶改用第二家" in result["items"][0]["text"]


def test_a_woken_wait_not_yet_judged_is_listed_and_a_research_decision_is_a_touch() -> None:
    woken = {"watch_id": "ew_0201_x", "entities": [CO], "status": "fired", "condition": "新廠量產",
             "woken_by": {"at": "2026-12-02T00:00:00+00:00", "lead_id": "lead_1"}}
    woken_before = {**woken, "watch_id": "ew_0202_x", "woken_by": {"at": "2026-11-20T00:00:00+00:00"}}
    decided = {"watch_id": "ew_0203_x", "entities": [CO], "status": "fired", "condition": "假設型",
               "woken_by": {"kind": "watch_decision", "at": "2026-12-03T00:00:00+00:00", "n": 1019}}
    result = _since(watches=[woken, woken_before, decided])
    assert _kinds(result) == ["wait_woken", "wait_touched"]
    assert result["items"][0]["refs"] == ["ew_0201_x"]
    assert result["items"][1]["refs"] == ["ew_0203_x", "[1019]"]


def test_unread_sources_say_so_instead_of_nothing() -> None:
    """L16：讀不到不是 0。"""
    result = _since(raw=None, watches=None)
    assert result["items"] == [] and len(result["absent"]) == 2
    assert any("等待 registry" in a for a in result["absent"])
    declared = _since(raw={"absence": {"kind": "upstream_unavailable", "reason": "原文節錄的入庫時刻沒讀到（X）"}})
    assert declared["absent"] == ["原文節錄的入庫時刻沒讀到（X）"]
    no_base = story_since({"page_id": "sp_1", "created_at": "壞的"}, company_id=CO, stale=True, current_brief_id="nb_new",
                          current_brief_on="2026-12-01", watches=[], raw={"by_company": {}})
    assert _kinds(no_base) == ["brief_changed"] and no_base["since"] is None and no_base["absent"]


# ---------------------------------------------------------------------------
# 2. 現在的狀態與對帳日
# ---------------------------------------------------------------------------

def _reading(node, status, needs):
    return {"key": f"reading:{node}:layer", "datum": {"key": f"reading:{node}:layer", "dependencies": {
        "reading_id": f"rd_{node.split(':')[-1]}", "status": status, "needs_reread": needs}}}


def _view_with(readings=(), row=None):
    view = _with_card_panels(fake_view("SHELF"), row=row or {})
    view["readings"] = {"key": "readings", "lines": list(readings)}
    return view


def _page(**kwargs):
    page = {"page_id": "sp_1", "created_at": BASE, "written_on": "2026-11-27", "rides": ["tech:ridden"],
            "since": _since()}
    page.update(kwargs)
    return page


def test_only_the_ridden_layer_reading_that_needs_a_reread_is_listed() -> None:
    view = _view_with([_reading("tech:ridden", "stale", True), _reading("tech:other", "stale", True),
                       _reading("tech:ridden_too", "current", True)])
    entry = shelf_entry(_page(rides=["tech:ridden", "tech:ridden_too"]), view, {"rewrite": 0})
    assert entry["lines"] == ["押的那一層讀圖現在要重讀（rd_ridden：圖在讀圖之後變了）",
                              "押的那一層讀圖現在要重讀（rd_ridden_too：等待那一側叫它重讀（客戶出新文件、反證判碰到，或反證等滿一輪））"]
    quiet = shelf_entry(_page(), _view_with([_reading("tech:ridden", "current", False)]), {"rewrite": 0})
    assert quiet["lines"] == [] and quiet["absent"] == []


def test_rewrite_flags_are_copied_with_their_words() -> None:
    entry = shelf_entry(_page(), _view_with(), {"rewrite": 2, "rewrite_words": ["敘事來源醒來", "到期未判"]})
    assert entry["lines"] == ["敘事現在該重寫 2：敘事來源醒來、到期未判"]
    assert shelf_entry(_page(), _view_with(), {"rewrite": None})["lines"] == []


def test_check_days_count_only_after_the_page_newest_first() -> None:
    past = [{"date": "2026-11-20", "kind": "when_slot", "kind_label": "何時格寫的日子", "text": "寫之前就過了"},
            {"date": "2026-11-30", "kind": "checkpoint_registry", "kind_label": "名冊檢核點", "text": "法說會"},
            {"date": "2026-12-02", "kind": "disproof_expiry", "kind_label": "反證到期", "text": "客戶沒下第二單",
             "watch_id": "ew_0301_x"}]
    entry = shelf_entry(_page(), _view_with(row={"check_past": past}), {})
    (line,) = entry["lines"]
    assert line.startswith("寫之後對帳日過了 2 個")
    assert line.index("2026-12-02") < line.index("2026-11-30") and "（ew_0301_x）" in line and "寫之前" not in line


def test_many_woken_waits_fold_into_one_count_line_on_the_shelf() -> None:
    """2026-12-08 使用者：「現在的APP首頁，被故事頁塞滿了」（COHR 一份 8-K 一次叫醒 62 條、一條一行）。
    醒來還沒判超過三條收成一行計數；判碰到的照舊逐條印；三條以內照舊逐條。"""
    woken = [{"watch_id": f"ew_09{i:02d}_x", "entities": [CO], "status": "fired", "condition": f"條件 {i}",
              "woken_by": {"at": f"2026-12-0{1 + i % 3}T00:00:00+00:00"}} for i in range(5)]
    touched = {"watch_id": "ew_0999_x", "entities": [CO], "status": "consumed", "condition": "客戶改用第二家",
               "judgment": {"at": "2026-12-01T00:00:00+00:00", "touches": "yes"}}
    entry = shelf_entry(_page(since=_since(watches=[*woken, touched])), _view_with(), {})
    assert entry["lines"] == ["等待 ew_0999 判碰到了（2026-12-01）：客戶改用第二家",
                              "等待醒來還沒判 5 條（最新 2026-12-03；研究 session 逐條判）"]
    few = shelf_entry(_page(since=_since(watches=woken[:3])), _view_with(), {})
    assert len(few["lines"]) == 3 and all("醒來還沒判（" in line for line in few["lines"])


def test_the_provider_keeps_the_passed_check_days_apart_from_the_calendar() -> None:
    """`alpha.providers.candidates._bet_fields`：同一份輸入，今天以後進日曆、今天以前進 `check_past`——只呈現。"""
    from alpha.bet_line import check_calendar

    days = [{"date": "2026-11-30", "sentence": "過了"}, {"date": "2026-12-20", "sentence": "還沒到"}]
    today = date(2026, 12, 4)
    future = check_calendar(today=today, when_days=days)
    passed = [r for r in check_calendar(today=date.min, when_days=days) if r["date"] < today.isoformat()]
    assert [r["date"] for r in future] == ["2026-12-20"] and [r["date"] for r in passed] == ["2026-11-30"]


# ---------------------------------------------------------------------------
# 3. artifact 與 API
# ---------------------------------------------------------------------------

def test_the_shelf_entry_rides_on_the_overview_only_for_a_readable_page() -> None:
    view = _view_with()
    with_page = materialize_view(view, story_page=_page())
    assert with_page["overview"]["story"]["page_id"] == "sp_1"
    assert with_page["overview"]["story"]["written_on"] == "2026-11-27"
    assert "story" not in materialize_view(view)["overview"]
    assert "story" not in materialize_view(view, story_page={"absence": {"kind": "invalidated", "reason": "x"}})["overview"]
    # 呈現用：不進新鮮度身分
    assert with_page["freshness_identity"] == materialize_view(view)["freshness_identity"]


def _payload(ticker, *, story=None, label="可開", short=None):
    view = _with_card_panels(fake_view(ticker), row={})
    payload = materialize_view(view, story_page=story,
                               tagline={"short_name": short, "text": "做什麼", "created_at": "2026-10-28T00:00:00+00:00"}
                               if short else None)
    payload["overview"]["candidate"] = {"list_group": "open", "label": label, "absence_kind": None}
    from webapp.contracts import canonical_digest

    payload["content_digest"] = canonical_digest({k: v for k, v in payload.items() if k != "content_digest"})
    return payload


def test_api_shelf_is_newest_written_first_and_the_list_order_does_not_move(tmp_path) -> None:
    store = ArtifactStore(tmp_path)
    late = _page(written_on="2026-12-04", created_at="2026-12-04T03:00:00+00:00",
                 since=_since(raw=None))
    rebound = _page(written_on="2026-11-27", created_at="2026-12-01T03:00:00+00:00")
    early = _page(written_on="2026-11-27", created_at=BASE,
                  since=_since(stale=True, current_brief_id="nb_new", current_brief_on="2026-12-01"))
    for payload in (_payload("AAA", story=early, short="甲"), _payload("BBB"), _payload("CCC", story=late),
                    _payload("DDD", story=rebound, label="已持有")):
        store.write(payload)
    write_vocabularies(store)
    body = TestClient(create_app(tmp_path)).get("/api/v1/stocks").json()
    shelf = body["story_shelf"]
    assert [e["ticker"] for e in shelf["entries"]] == ["CCC", "DDD", "AAA"] and shelf["count"] == 3
    by = {e["ticker"]: e for e in shelf["entries"]}
    assert by["DDD"]["lines"] == [NOTHING_SINCE] and by["DDD"]["quiet"] is True and by["DDD"]["state"] == "已持有"
    assert by["DDD"]["version_on"] != by["DDD"]["written_on"]               # 對過版：前端印「現行版」
    assert by["AAA"]["name"] == "甲" and by["AAA"]["lines"][0].startswith("敘事換版") and by["AAA"]["quiet"] is False
    assert all(line.startswith("沒比到：") for line in by["CCC"]["lines"]) and by["CCC"]["quiet"] is False
    assert "不是推薦" in shelf["note"]
    assert [row["ticker"] for row in body["stocks"]] == ["AAA", "BBB", "CCC", "DDD"]   # 候選清單照字母、不被書架帶動


def test_api_without_any_story_page_has_an_empty_shelf(tmp_path) -> None:
    store = ArtifactStore(tmp_path)
    store.write(_payload("AAA"))
    write_vocabularies(store)
    shelf = TestClient(create_app(tmp_path)).get("/api/v1/stocks").json()["story_shelf"]
    assert shelf["entries"] == [] and shelf["count"] == 0


def test_the_front_end_no_longer_draws_the_shelf() -> None:
    """2026-12-09（Phase 9C 修訂 A11，使用者「這一堆日期 你覺得可以嗎？ 要不要用燈號」）：書架併進名單——「寫於／現行版／
    寫之後沒有新東西」不再印給人看；寫之後有新東西只剩名單列上一個「有新事」的燈（API 的 story_shelf 鍵 9C.6 才刪）。"""
    source = (__import__("pathlib").Path(__file__).resolve().parents[1] / "webapp" / "static" / "app.js").read_text(
        encoding="utf-8")
    assert "function renderStoryShelf(" not in source and "data.story_shelf" not in source
    assert "寫之後沒有新東西" not in source


# ---------------------------------------------------------------------------
# 4. 原文節錄的入庫時刻
# ---------------------------------------------------------------------------

def _git(root, *args):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args], cwd=root, check=True,
                   capture_output=True)


def _touch(path, when):
    stamp = when.timestamp()
    os.utime(path, (stamp, stamp))


def test_excerpts_take_the_earlier_of_mtime_and_first_commit(tmp_path, monkeypatch) -> None:
    """先存檔、寫頁、最後才 commit（12-04 實測 1802.TW）→ 修改時間早、取它；clone 或後來改過 → commit 早、取 commit。"""
    import engine_b.event_watch as ew
    import identity.registry as reg

    raw = tmp_path / "library" / "raw"
    raw.mkdir(parents=True)
    _git(tmp_path, "init", "-q")
    (raw / "acme_saved_before.md").write_text("x", encoding="utf-8")
    _touch(raw / "acme_saved_before.md", datetime(2026, 11, 15, tzinfo=timezone.utc))
    (raw / "acme_edited_after.md").write_text("x", encoding="utf-8")
    (raw / "acme_saved_before.meta.json").write_text("{}", encoding="utf-8")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-q", "-m", "one")
    committed = datetime.now(timezone.utc)
    _touch(raw / "acme_edited_after.md", datetime(2030, 1, 1, tzinfo=timezone.utc))
    (raw / "acme_uncommitted.md").write_text("y", encoding="utf-8")
    _touch(raw / "acme_uncommitted.md", datetime(2026, 12, 2, tzinfo=timezone.utc))
    monkeypatch.setattr(reg, "get_registry", lambda: None)
    monkeypatch.setattr(ew, "raw_name_keys", lambda registry: {"acme": frozenset({"co:acme"})})
    monkeypatch.setattr(ew, "raw_entities", lambda name, keys: {"co:acme": "acme"} if name.startswith("acme") else {})
    out = _raw_excerpts_by_company(tmp_path)
    files = {f["name"]: datetime.fromisoformat(f["added_at"]) for f in out["by_company"]["co:acme"]}
    assert set(files) == {"acme_saved_before.md", "acme_edited_after.md", "acme_uncommitted.md"}   # .meta.json 不算一份
    assert files["acme_saved_before.md"] == datetime(2026, 11, 15, tzinfo=timezone.utc)
    assert abs(files["acme_edited_after.md"] - committed) < timedelta(minutes=5)                 # commit 時刻
    assert files["acme_uncommitted.md"] == datetime(2026, 12, 2, tzinfo=timezone.utc)


def test_excerpts_unreadable_is_an_absence_not_zero(tmp_path) -> None:
    out = _raw_excerpts_by_company(tmp_path / "not_a_repo")
    assert "by_company" not in out and out["absence"]["kind"] == "upstream_unavailable"
