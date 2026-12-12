"""找帳號（Phase 9D Step 9D.4）：上限 fail closed、記帳、三條路、影子試用、提名單。

全部走假的傳輸層——**不呼叫真的 API**（plan §1 9D.4 第 9 點）。唯一碰到 `fetchers.x_api` 內部的一支測試把 `urlopen`
換成會丟錯的假貨，驗錯誤訊息不帶 token 與查詢字。
"""
from __future__ import annotations

import ast
import hashlib
import json
import urllib.error
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

import pytest

from engine_b import source_scout as ss
from engine_b.discovery_map import Inputs, LayerHits, build
from fetchers import x_api
from fetchers.x_api import XApiError

ROOT = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 12, 14, 3, 0, tzinfo=timezone.utc)          # 星期一（ISO 1）
TODAY = date(2026, 12, 14)

BASE = {
    "enabled": True, "unit_prices_verified": True, "one_time_cap_usd": 10, "monthly_cap_usd": 15,
    "unit_prices": {"post_read": 0.005, "user_read": 0.01, "counts_request": 0.01},
    "window_days_before_primary": 90, "max_posts_per_query": 20, "weekly_weekday": 1,
    "shadow_accounts": [], "gap_queries": [], "query_forbidden_terms": ["secretproject"],
}


def write_config(tmp_path: Path, **over: Any) -> Path:
    section = {**json.loads(json.dumps(BASE)), **over}
    path = tmp_path / "harvest_config.json"
    path.write_text(json.dumps({"x_accounts": {"handles": ["OwnA"]}, "x_scout": section}), encoding="utf-8")
    return path


class FakeClient:
    """假的 `fetchers.x_api`：記下每一次呼叫，回事先給的資料。"""

    def __init__(self, *, total: int = 3, posts: list[dict[str, Any]] | None = None,
                 timeline: list[dict[str, Any]] | None = None, trail: dict[str, Any] | None = None,
                 error: str | None = None):
        self.total, self.posts, self.timeline, self.trail, self.error = total, posts, timeline, trail, error
        self.calls: list[tuple[str, Any]] = []

    def _maybe_fail(self) -> None:
        if self.error:
            raise XApiError(self.error)

    def count_all(self, query: str, *, start_time: str, end_time: str, max_pages: int) -> dict[str, Any]:
        self.calls.append(("count_all", {"query": query, "start": start_time, "end": end_time, "max_pages": max_pages}))
        self._maybe_fail()
        return {"total": self.total, "requests": 1, "truncated": False}

    def search_all(self, query: str, *, start_time: str, end_time: str, max_results: int) -> dict[str, Any]:
        self.calls.append(("search_all", {"query": query, "max_results": max_results}))
        self._maybe_fail()
        posts = list(self.posts or [])
        return {"posts": posts, "posts_returned": len(posts), "users_returned": len({p.get("username") for p in posts})}

    def get_user_id(self, handle: str, *, user_agent: str) -> str:
        self.calls.append(("get_user_id", {"handle": handle, "user_agent": user_agent}))
        self._maybe_fail()
        return "4242"

    def get_user_posts_page(self, user_id: str, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(("get_user_posts_page", {"user_id": user_id, **kwargs}))
        self._maybe_fail()
        return {"posts": list(self.timeline or []), "next_token": None}

    def get_user_posts_with_references(self, user_id: str, *, max_results: int) -> dict[str, Any]:
        self.calls.append(("get_user_posts_with_references", {"user_id": user_id, "max_results": max_results}))
        self._maybe_fail()
        return self.trail or {"posts": [], "referenced": [], "users": {}, "posts_returned": 0,
                              "referenced_returned": 0, "users_returned": 0}


def make_session(tmp_path: Path, client: FakeClient, *, confirm: bool = False, **over: Any) -> ss.Session:
    cfg = ss.load_config(write_config(tmp_path, **over))
    return ss.Session(cfg=cfg, scout_dir=tmp_path / "scout", client=client, confirm_unverified=confirm,
                      now=lambda: NOW, sleep=lambda _s: None)


def runs(tmp_path: Path) -> list[dict[str, Any]]:
    return ss._read_jsonl(tmp_path / "scout" / "runs.jsonl")[0]  # noqa: SLF001


def seed_runs(tmp_path: Path, *rows: dict[str, Any]) -> None:
    for row in rows:
        ss._append(tmp_path / "scout" / "runs.jsonl", row)  # noqa: SLF001


VOCAB = ss.Vocab(node_names={"n:oe": "Optical Engine"}, zh_labels={"n:oe": "光引擎"},
                 company_forms=lambda cid: ("AAA Corp", "AAA") if cid == "co:aaa" else ())
EVENT = {"event_id": "lead:L1#n:oe", "kind": "admitted_lead", "source_id": "L1", "node": "n:oe",
         "company_ids": ["co:aaa"], "primary_published_at": "2026-11-20"}


def inputs_fixture() -> Inputs:
    leads = {
        "L1": {"status": "applied", "refs": {"trace_original_date": "2026-11-20"},
               "entities": {"company_ids": ["co:aaa", "AAA"]}, "published_at": "2026-11-01"},
        "L2": {"status": "applied", "refs": {}, "entities": {}},                               # 一手日期讀不到
        "L5": {"status": "applied", "refs": {"research_action_id": "ra_mixed"}, "entities": {}},  # 包裡日期不一
        "L3": {"status": "applied", "refs": {"trace_original_date": "2026-10-01"}, "entities": {}},  # 對不到層
        "L4": {"status": "pending", "refs": {"trace_original_date": "2026-11-30"}},              # 不是已入圖
        "J1": {"status": "triaged_go", "published_at": "2026-11-25T03:00:00Z"},
    }
    watches = [
        {"watch_id": "w1", "node": "n:oe", "entities": ["AAA", "co:aaa"],
         "judgments": [{"touches": "yes", "lead_id": "J1"}]},
        {"watch_id": "w2", "node": "n:oe", "judgments": [{"touches": "yes", "lead_id": "nope"}]},
        {"watch_id": "w3", "node": "n:oe", "poll": {"hits": [{"url": "https://x", "judged": {"touches": "yes"}}]}},
        {"watch_id": "w4", "node": "n:oe", "judgments": [{"touches": "no", "lead_id": "J1"}]},
    ]

    def layers_of(lead: dict[str, Any]) -> LayerHits:
        return LayerHits() if lead.get("lead_id") == "L3" else LayerHits(nodes=("n:oe",))

    return Inputs(leads=leads, watches=watches, layers_of=layers_of, node_names={"n:oe": "Optical Engine"},
                  ra_doc_ids={"ra_mixed": ["d1", "d2"]}, sourcedoc_by_id={"d1": "2026-10-05", "d2": "2023-05-09"})


# ---------------------------------------------------------------- 設定 fail closed


def test_real_config_is_closed_and_capped_as_approved() -> None:
    """[1045]：一次性 10、每月 15；9D.10 用電表核之前關著、單價標未核。公開 repo 的禁字不得是人名或信箱。"""
    cfg = ss.load_config()
    assert (cfg["enabled"], cfg["unit_prices_verified"]) == (False, False)
    assert (cfg["one_time_cap_usd"], cfg["monthly_cap_usd"]) == (10, 15)
    assert cfg["shadow_accounts"] == [] and cfg["gap_queries"] == []
    assert all("@" not in t for t in cfg["query_forbidden_terms"])


@pytest.mark.parametrize("mutate, needle", [
    (lambda c: c.pop("x_scout"), "沒有 x_scout"),
    (lambda c: c["x_scout"].pop("monthly_cap_usd"), "缺鍵"),
    (lambda c: c["x_scout"].update(enabled="false"), "boolean"),
    (lambda c: c["x_scout"].update(one_time_cap_usd=0), "0–100"),
    (lambda c: c["x_scout"].update(monthly_cap_usd=True), "0–100"),
    (lambda c: c["x_scout"].update(unit_prices={"post_read": 0.005}), "剛好有"),
    (lambda c: c["x_scout"].update(max_posts_per_query=500), "10–100"),
    (lambda c: c["x_scout"].update(shadow_accounts=["not a handle!"]), "shadow_accounts"),
    (lambda c: c["x_scout"].update(gap_queries=["mail me at a.b@c.io"]), "信箱"),
])
def test_config_fails_closed(tmp_path: Path, mutate: Any, needle: str) -> None:
    data = json.loads(write_config(tmp_path).read_text(encoding="utf-8"))
    mutate(data)
    path = tmp_path / "bad.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match=needle):
        ss.load_config(path)


# ---------------------------------------------------------------- 上限與記帳


def test_counts_worst_case_is_pages_times_price() -> None:
    assert [ss.counts_pages(d) for d in (1, 31, 32, 90)] == [1, 1, 2, 3]


def test_one_time_bucket_fails_closed_before_sending(tmp_path: Path) -> None:
    seed_runs(tmp_path, {"at": NOW.isoformat(), "bucket": "one_time", "cost_usd": 9.80, "result": "ok"})
    client = FakeClient(total=5, posts=[{"id": "1", "username": "x", "created_at": "2026-11-01T00:00:00Z"}])
    session = make_session(tmp_path, client)
    with pytest.raises(ss.BudgetExhausted):
        ss.backfill(session, [EVENT], VOCAB)
    # 計數最壞 3 × 0.01 = 0.03 放得下；讀一頁最壞 20 ×（0.005＋0.01）= 0.30 放不下 → 沒送
    assert [c[0] for c in client.calls] == ["count_all"]
    assert client.calls[0][1]["max_pages"] == 3
    last = runs(tmp_path)[-1]
    assert last["result"] == "budget_exhausted" and last["endpoint"] == "search_all"
    assert last["worst_usd"] == pytest.approx(0.30) and last["cost_usd"] == 0
    assert runs(tmp_path)[-2]["worst_usd"] == pytest.approx(0.03)


def test_monthly_bucket_is_separate_and_resets_by_month(tmp_path: Path) -> None:
    # 上個月花滿、一次性花滿：都不擋每月這個月
    seed_runs(tmp_path, {"at": "2026-11-30T23:00:00+00:00", "bucket": "monthly", "cost_usd": 15.0, "result": "ok"},
              {"at": NOW.isoformat(), "bucket": "one_time", "cost_usd": 10.0, "result": "ok"})
    client = FakeClient(timeline=[{"id": "9", "text": "hi", "created_at": "2026-12-13T00:00:00Z"}])
    session = make_session(tmp_path, client, shadow_accounts=["shadowguy"])
    code, lines = ss.weekly(session, today=TODAY, load_inputs=lambda: Inputs(leads={}, watches=[],
                                                                                  layers_of=lambda _l: LayerHits()),
                            load_vocab_fn=lambda _i: VOCAB)
    assert code == 0 and not any("上限" in line for line in lines)
    assert [c[0] for c in client.calls] == ["get_user_id", "get_user_posts_page"]
    # 這個月每月那一桶差 0.01 就滿：快取了 user id，讀一頁最壞 20 × 0.005 = 0.10 放不下 → 一個請求都不送
    seed_runs(tmp_path, {"at": NOW.isoformat(), "bucket": "monthly", "cost_usd": 14.99 - ss.spent(runs(tmp_path), "monthly", now=NOW),
                         "result": "ok"})
    state = json.loads((tmp_path / "scout" / "state.json").read_text(encoding="utf-8"))
    state.pop("last_weekly")
    (tmp_path / "scout" / "state.json").write_text(json.dumps(state), encoding="utf-8")
    client.calls.clear()
    code, lines = ss.weekly(session, today=TODAY, load_inputs=lambda: pytest.fail("上限擋下後不該再往下走"),
                            load_vocab_fn=lambda _i: VOCAB)
    assert code == 0 and client.calls == []
    assert any(line.startswith("⚠ 已達上限、停下等你") for line in lines)
    assert "⚠" in ss.heartbeat_line(scout_dir=tmp_path / "scout", config_path=tmp_path / "harvest_config.json", now=NOW)


def test_error_is_booked_at_worst_case_and_reraised(tmp_path: Path) -> None:
    client = FakeClient(error="http_503")
    session = make_session(tmp_path, client)
    with pytest.raises(XApiError):
        ss.backfill(session, [EVENT], VOCAB)
    row = runs(tmp_path)[-1]
    assert (row["result"], row["error"]) == ("error", "http_503")
    assert row["cost_usd"] == pytest.approx(row["worst_usd"]) == pytest.approx(0.03)


def test_unverified_prices_refuse_without_the_flag(tmp_path: Path) -> None:
    client = FakeClient()
    session = make_session(tmp_path, client, unit_prices_verified=False)
    with pytest.raises(ss.PricesUnverified):
        ss.backfill(session, [EVENT], VOCAB)
    assert client.calls == [] and not (tmp_path / "scout" / "runs.jsonl").exists()
    flagged = make_session(tmp_path, client, confirm=True, unit_prices_verified=False)
    ss.backfill(flagged, [EVENT], VOCAB)
    assert client.calls


def test_x_api_error_text_carries_no_token_and_no_query(monkeypatch: pytest.MonkeyPatch) -> None:
    secret = "SECRET-TOKEN-xyz"
    monkeypatch.setenv("X_BEARER_TOKEN", secret)

    def boom(req: Any, timeout: float) -> Any:
        assert req.get_header("User-agent") == x_api.SCOUT_USER_AGENT          # 不帶專案名
        raise urllib.error.HTTPError(req.full_url, 401, f"bad {secret}", {}, None)  # type: ignore[arg-type]

    monkeypatch.setattr(x_api.urllib.request, "urlopen", boom)
    with pytest.raises(XApiError) as caught:
        x_api.count_all("optical engine AAA", start_time="2026-01-01T00:00:00Z", end_time="2026-02-01T00:00:00Z",
                        max_pages=1)
    assert str(caught.value) == "http_401"
    assert secret not in str(caught.value) and "optical" not in str(caught.value)

    def transport(req: Any, timeout: float) -> Any:
        raise urllib.error.URLError(f"down {secret}")

    monkeypatch.setattr(x_api.urllib.request, "urlopen", transport)
    with pytest.raises(XApiError) as caught:
        x_api.search_all("q", start_time="a", end_time="b", max_results=10)
    assert secret not in str(caught.value)


# ---------------------------------------------------------------- 倒著找


def test_events_from_admitted_leads_and_touched_watches_skip_with_reasons() -> None:
    events, skipped = ss.scout_events(inputs_fixture())
    assert [(e["event_id"], e["primary_published_at"]) for e in events] == [
        ("watch:w1", "2026-11-25"), ("lead:L1#n:oe", "2026-11-20")]                     # 新到舊
    assert events[0]["company_ids"] == ["co:aaa"] and events[1]["company_ids"] == ["co:aaa"]   # 只留 co: 那一種
    assert skipped == {"admitted_lead_no_layer": 1, "admitted_lead_no_primary_date": 1,
                       "admitted_lead_primary_date_ambiguous": 1,                        # 和「讀不到」分開（L12）
                       "touched_watch_no_primary_date": 2}                               # 不靜默丟（INV-3）


def test_query_and_window_are_mechanical() -> None:
    assert ss.event_query(EVENT, VOCAB) == '("Optical Engine" OR "光引擎") AAA -is:retweet'
    assert ss.event_window("2026-11-20", 90) == ("2026-08-22T00:00:00Z", "2026-11-19T23:59:59Z")
    assert ss.event_query({**EVENT, "node": "n:unknown"}, VOCAB) is None                  # 沒有層的字就不搜
    # 括號裡的短寫法拆出來、長說明丟掉；全形括號一樣
    assert ss.layer_terms("Indium Phosphide (InP) epitaxial wafer (laser and photodetector epi)") == [
        "Indium Phosphide epitaxial wafer", "InP"]
    assert ss.layer_terms("PCB optical inspection (AOI / AVI)") == ["PCB optical inspection", "AOI", "AVI"]
    assert ss.layer_terms("近封裝光學（NPO）") == ["近封裝光學", "NPO"]
    assert ss.layer_terms(None) == []


def test_zero_count_is_recorded_and_never_paid_twice(tmp_path: Path) -> None:
    client = FakeClient(total=0)
    session = make_session(tmp_path, client)
    first = ss.backfill(session, [EVENT], VOCAB)
    assert first["counts"] == {"no_one_earlier": 1}
    assert [c[0] for c in client.calls] == ["count_all"]
    assert runs(tmp_path)[-1]["returned"]["total"] == 0                                   # 「沒有人先講」本身是一列
    client.calls.clear()
    assert ss.backfill(session, [EVENT], VOCAB)["counts"] == {"already_searched": 1} and client.calls == []


def test_hits_land_in_candidates_with_days_early_and_own_account(tmp_path: Path) -> None:
    posts = [{"id": "11", "username": "OwnA", "text": "AAA optical engine ramp", "created_at": "2026-11-10T08:00:00Z"},
             {"id": "12", "username": "stranger", "text": "光引擎", "created_at": "2026-09-01T00:00:00Z"}]
    client = FakeClient(total=2, posts=posts)
    session = make_session(tmp_path, client)
    assert ss.backfill(session, [EVENT], VOCAB, own={"owna"})["counts"] == {"hits": 2, "searched": 1}
    cands = ss._read_jsonl(tmp_path / "scout" / "candidates.jsonl")[0]  # noqa: SLF001
    assert [(c["handle"], c["days_early"], c["own_account"], c["route"]) for c in cands] == [
        ("owna", 10, True, "backfill"), ("stranger", 80, False, "backfill")]
    assert runs(tmp_path)[-1]["cost_usd"] == pytest.approx(2 * 0.005 + 2 * 0.01)        # 照回傳數算，不照最壞


def test_query_with_email_or_forbidden_term_is_never_sent(tmp_path: Path) -> None:
    cfg = ss.load_config(write_config(tmp_path))
    for bad in ("optics a.b@example.com", "SecretProject optics"):
        with pytest.raises(ss.QueryRefused):
            ss.check_query(bad, cfg)
    vocab = ss.Vocab(node_names={"n:oe": "SecretProject engine"}, zh_labels={}, company_forms=lambda _c: ())
    client = FakeClient()
    assert ss.backfill(make_session(tmp_path, client), [EVENT], vocab)["counts"] == {"query_refused": 1}
    assert client.calls == []


def test_dry_run_sends_nothing_and_lists_the_queries(tmp_path: Path) -> None:
    client = FakeClient()
    result = ss.backfill(make_session(tmp_path, client, unit_prices_verified=False), [EVENT], VOCAB, dry_run=True)
    assert result["planned"] == [{"event_id": "lead:L1#n:oe", "primary_published_at": "2026-11-20",
                                  "query": '("Optical Engine" OR "光引擎") AAA -is:retweet',
                                  "window": ["2026-08-22T00:00:00Z", "2026-11-19T23:59:59Z"]}]
    assert client.calls == [] and not (tmp_path / "scout").exists()


# ---------------------------------------------------------------- 從缺口找、順藤摸瓜


def test_gap_marks_checkable_without_filtering(tmp_path: Path) -> None:
    posts = [{"id": "1", "username": "a", "text": "shipping 800G modules next quarter", "created_at": "2026-12-01T00:00:00Z"},
             {"id": "2", "username": "b", "text": "big things coming", "created_at": "2026-12-02T00:00:00Z"}]
    client = FakeClient(total=2, posts=posts)
    session = make_session(tmp_path, client, gap_queries=["glass substrate"])
    assert ss.gap(session)["counts"] == {"hits": 2, "searched": 1}
    assert client.calls[0][1]["query"] == "glass substrate -is:retweet"
    cands = ss._read_jsonl(tmp_path / "scout" / "candidates.jsonl")[0]  # noqa: SLF001
    assert [(c["handle"], c["has_checkable"]) for c in cands] == [("a", True), ("b", False)]   # 兩則都記


def test_trail_records_quoted_and_replied_authors_with_worst_case_3n(tmp_path: Path) -> None:
    trail = {"posts": [{"id": "p1", "referenced": [{"type": "quoted", "id": "r1"}, {"type": "replied_to", "id": "r2"}]},
                       {"id": "p2", "referenced": [{"type": "replied_to", "id": "r3"}]}],
             "referenced": [{"id": "r1", "author_id": "u1", "text": "quoted text", "created_at": "2026-12-01T00:00:00Z"},
                            {"id": "r2", "author_id": "u2", "text": "reply target", "created_at": "2026-12-02T00:00:00Z"},
                            {"id": "r3", "author_id": "u0", "text": "self thread", "created_at": "2026-12-03T00:00:00Z"}],
             "users": {"u1": "Alice", "u2": "bob", "u0": "seed"}, "posts_returned": 2, "referenced_returned": 3,
             "users_returned": 3}
    client = FakeClient(trail=trail)
    session = make_session(tmp_path, client)
    assert ss.trail(session, "@Seed", max_posts=10)["counts"] == {"quoted": 1, "replied_to": 1}
    cands = ss._read_jsonl(tmp_path / "scout" / "candidates.jsonl")[0]  # noqa: SLF001
    assert [(c["handle"], c["relation"], c["via"]) for c in cands] == [("alice", "quoted", "seed"),
                                                                       ("bob", "replied_to", "seed")]
    row = [r for r in runs(tmp_path) if r["endpoint"] == "user_posts_with_references"][0]
    assert row["worst_usd"] == pytest.approx(3 * 10 * 0.005 + 3 * 10 * 0.01)
    assert client.calls[0] == ("get_user_id", {"handle": "seed", "user_agent": x_api.SCOUT_USER_AGENT})


# ---------------------------------------------------------------- 每週那一步、影子試用


@pytest.mark.parametrize("over, needle", [
    ({"enabled": False}, "關著"),
    ({"weekly_weekday": 3}, "不是設定的那一天"),
    ({"unit_prices_verified": False}, "單價還沒用電表核過"),
])
def test_weekly_off_sends_nothing(tmp_path: Path, over: dict[str, Any], needle: str) -> None:
    client = FakeClient(timeline=[{"id": "1"}])
    session = make_session(tmp_path, client, shadow_accounts=["shadowguy"], **over)
    code, lines = ss.weekly(session, today=TODAY, load_inputs=lambda: pytest.fail("不該讀帳"),
                            load_vocab_fn=lambda _i: VOCAB)
    assert code == 0 and needle in lines[0]
    assert client.calls == [] and not (tmp_path / "scout").exists()


def _lead_registry_digest() -> str:
    from engine_b import leads

    path = Path(leads.DEFAULT_LEADS_PATH)
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else "absent"


def test_shadow_posts_never_reach_the_lead_registry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """哨兵：lead registry 與等待 registry 的寫入端一被碰就炸；registry 檔前後逐位元相同。"""
    from engine_b import event_watch, leads

    def tripwire(*_a: Any, **_k: Any) -> None:
        raise AssertionError("影子貼文碰到了 registry 的寫入端")

    for name in ("save", "register", "triage", "advance", "requeue_for_triage", "record_run", "annotate_refs"):
        monkeypatch.setattr(leads, name, tripwire)
    monkeypatch.setattr(event_watch, "save_watches", tripwire)
    before = _lead_registry_digest()
    timeline = [{"id": "101", "text": "HBM base die moving to foundry", "created_at": "2026-12-12T00:00:00Z"},
                {"id": "99", "text": "older", "created_at": "2026-12-10T00:00:00Z"}]
    client = FakeClient(timeline=timeline)
    session = make_session(tmp_path, client, shadow_accounts=["ShadowGuy"])
    code, lines = ss.weekly(session, today=TODAY, load_inputs=inputs_fixture, load_vocab_fn=lambda _i: VOCAB)
    assert code == 0, lines
    assert _lead_registry_digest() == before
    shadow, bad = ss.read_shadow_posts(tmp_path / "scout")
    assert bad == 0 and [(p["handle"], p["post_id"]) for p in shadow] == [("shadowguy", "101"), ("shadowguy", "99")]
    state = json.loads((tmp_path / "scout" / "state.json").read_text(encoding="utf-8"))
    assert state["since_ids"] == {"shadowguy": "101"} and state["last_weekly"] == "2026-12-14"
    page = [c for c in client.calls if c[0] == "get_user_posts_page"][0][1]
    assert page["user_agent"] == x_api.SCOUT_USER_AGENT and page["since_id"] is None
    assert page["start_time"] == "2026-12-07T00:00:00Z"
    assert all(r["bucket"] == "monthly" for r in runs(tmp_path))                          # 每週那一步記每月那一桶


def test_source_scout_imports_no_registry_writer() -> None:
    """影子貼文沒有任何一條路進 lead registry、叫醒等待或進 triage：模組根本不 import 那些模組。"""
    tree = ast.parse((ROOT / "engine_b" / "source_scout.py").read_text(encoding="utf-8"))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
            imported.update(f"{node.module}.{a.name}" for a in node.names)
        elif isinstance(node, ast.Import):
            imported.update(a.name for a in node.names)
    project = {m for m in imported if m.split(".")[0] in {"engine_b", "engine_a", "engine_c", "crons", "fetchers",
                                                          "identity", "query", "webapp", "scripts", "loader"}}
    assert project == {"fetchers", "fetchers.x_api", "fetchers.x_api.XApiError", "fetchers.x_api.SCOUT_USER_AGENT",
                       "fetchers.x_api.COUNTS_DAYS_PER_PAGE", "engine_b", "engine_b.discovery_map",
                       "identity.registry", "identity.registry.get_registry", "query.bottleneck",
                       "query.bottleneck.company_name_forms"}


def test_weekly_backfills_only_events_it_has_not_seen(tmp_path: Path) -> None:
    client = FakeClient(total=0)
    session = make_session(tmp_path, client)
    (tmp_path / "scout").mkdir()
    (tmp_path / "scout" / "state.json").write_text(json.dumps({"weekly_seen_events": ["lead:L1#n:oe"]}), encoding="utf-8")
    code, lines = ss.weekly(session, today=TODAY, load_inputs=inputs_fixture, load_vocab_fn=lambda _i: VOCAB)
    assert code == 0
    assert len([c for c in client.calls if c[0] == "count_all"]) == 1                      # 只有 watch:w1
    assert "1／2 件" in lines[-1]
    state = json.loads((tmp_path / "scout" / "state.json").read_text(encoding="utf-8"))
    assert state["weekly_seen_events"] == ["lead:L1#n:oe", "watch:w1"]


# ---------------------------------------------------------------- 提名單


def _cand(cid: str, handle: str, event: str | None, days: int | None) -> dict[str, Any]:
    return {"candidate_id": cid, "handle": handle, "event_id": event, "days_early": days, "route": "backfill",
            "text": f"{handle} on {event}"}


def test_nominations_have_no_score_fixed_order_and_skip_unjudged() -> None:
    cands = [_cand("z1", "zed", "e1", 5), _cand("z2", "zed", "e2", 9), _cand("z3", "zed", "e3", 1),
             _cand("a1", "amy", "e1", 3), _cand("a2", "amy", "e4", 2), _cand("a3", "amy", "e4", 7),
             _cand("b1", "bob", "e1", 4), _cand("c1", "cat", "e9", 30), _cand("l1", "late", "e5", -3),
             _cand("l2", "late", "e6", -1)]
    marks = [{"candidate_id": cid, "mark": "yes"} for cid in ("z1", "z2", "z3", "a1", "a2", "a3", "b1", "l1", "l2")]
    marks += [{"candidate_id": "b1", "mark": "no"}, {"candidate_id": "x", "mark": "maybe"}]   # 最新一筆為準；字彙外不收
    result = ss.nominations(cands, marks)
    assert [e["handle"] for e in result["front"]] == ["amy", "zed"]                          # 字母序，不照件數
    assert [e["early_events"] for e in result["front"]] == [2, 3]                            # amy 的 e4 兩筆只算一件
    assert [e["handle"] for e in result["rest"]] == ["bob", "late"]                          # 晚於一手的不算早
    assert result["rest"][0]["no"] == 1 and result["rest"][0]["yes"] == []
    assert result["unjudged"] == 1                                                           # cat 沒判過、不進任何一段
    flat = json.dumps(result, ensure_ascii=False)
    assert "score" not in flat and "rank" not in flat


def test_mark_appends_and_rejects_unknown(tmp_path: Path) -> None:
    scout = tmp_path / "scout"
    ss._append(scout / "candidates.jsonl", _cand("k1", "kim", "e1", 3))  # noqa: SLF001
    ss.mark(scout, "k1", "partial", by="tester", now=NOW)
    ss.mark(scout, "k1", "yes", by="tester", now=NOW)
    assert [r["mark"] for r in ss._read_jsonl(scout / "judgments.jsonl")[0]] == ["partial", "yes"]  # noqa: SLF001
    with pytest.raises(ValueError):
        ss.mark(scout, "nope", "yes", by="tester", now=NOW)
    with pytest.raises(ValueError):
        ss.mark(scout, "k1", "great", by="tester", now=NOW)


# ---------------------------------------------------------------- 心跳那一行


def test_heartbeat_line_reads_both_buckets_and_flags(tmp_path: Path) -> None:
    config = write_config(tmp_path, enabled=False, unit_prices_verified=False, shadow_accounts=["a", "b"])
    assert ss.heartbeat_line(scout_dir=tmp_path / "scout", config_path=config, now=NOW) == (
        "找帳號：本月 $0.00／15｜一次性回推 $0.00／10｜影子試用 2 個帳號｜上次每週那一步 還沒跑過"
        "（每週那一步關著）｜單價還沒用電表核過")
    seed_runs(tmp_path, {"at": NOW.isoformat(), "bucket": "one_time", "cost_usd": 1.234, "result": "ok"},
              {"at": NOW.isoformat(), "bucket": "one_time", "cost_usd": 0, "result": "budget_exhausted"})
    line = ss.heartbeat_line(scout_dir=tmp_path / "scout", config_path=config, now=NOW)
    assert line.startswith("⚠ 找帳號：") and "一次性回推 $1.23／10" in line and "**已達上限、停下等你**（一次性）" in line
    broken = tmp_path / "broken.json"
    broken.write_text("{}", encoding="utf-8")
    assert "設定讀不到" in ss.heartbeat_line(scout_dir=tmp_path / "scout", config_path=broken, now=NOW)


def test_heartbeat_section_one_carries_the_line_and_survives_its_failure(tmp_path: Path,
                                                                         monkeypatch: pytest.MonkeyPatch) -> None:
    from crons import heartbeat as hb

    monkeypatch.setattr(ss, "SCOUT_DIR", tmp_path / "scout")
    monkeypatch.setattr(ss, "CONFIG_PATH", write_config(tmp_path, enabled=False))
    section = hb.build_freshness(now=NOW, state_dir=None, leads_path=tmp_path / "no_leads.json")
    assert any(line.startswith("找帳號：本月 $0.00／15") for line in section.lines), section.lines

    def boom(**_k: Any) -> str:
        raise RuntimeError("x")

    monkeypatch.setattr(ss, "heartbeat_line", boom)
    section = hb.build_freshness(now=NOW, state_dir=None, leads_path=tmp_path / "no_leads.json")
    assert "找帳號：**這一行組不出來**（RuntimeError）" in section.lines


def test_cli_spend_and_weekly_closed_are_zero_network(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                      capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr(ss, "SCOUT_DIR", tmp_path / "scout")
    monkeypatch.setattr(ss, "CONFIG_PATH", write_config(tmp_path, enabled=False))
    monkeypatch.setattr(ss, "_default_client", lambda: pytest.fail("關著不得拿傳輸層"))
    monkeypatch.setattr(x_api, "_get", lambda *_a, **_k: pytest.fail("關著不得連網"))
    assert ss.main(["spend"]) == 0
    assert ss.main(["weekly"]) == 0
    out = capsys.readouterr().out
    assert "本月 $0.00／15" in out and "關著（x_scout.enabled=false）" in out
    assert not (tmp_path / "scout").exists()


# ---------------------------------------------------------------- 發現地圖的影子區


def test_discovery_map_shadow_area_is_separate_from_official_accounts() -> None:
    base = Inputs(leads={"L1": {"source": "x:official", "published_at": "2026-12-01", "status": "triaged_go"}},
                  watches=[], layers_of=lambda _l: LayerHits(nodes=("n:oe",)), node_names={"n:oe": "Optical Engine"},
                  shadow_posts=[{"handle": "Shadow", "post_id": "5", "text": "optical engine", "published_at": "2026-12-02"},
                                {"handle": "shadow", "post_id": "5", "text": "dup", "published_at": "2026-12-02"},
                                {"handle": "", "post_id": "6"}])
    payload = build(base)
    assert [p["handle"] for p in payload["people"]] == ["official"]                          # 正式帳號區沒有影子
    shadow = payload["shadow"]
    assert [p["handle"] for p in shadow["people"]] == ["shadow"]
    assert (shadow["posts"], shadow["posts_unreadable"]) == (1, 1)                           # 同一則抓兩次只算一次
    assert [r["layer"] for r in shadow["rows"]] == ["n:oe"]
    assert build(Inputs(leads={}, watches=[], layers_of=lambda _l: LayerHits()))["shadow"] == {
        "people": [], "rows": [], "posts": 0, "posts_unreadable": 0}
