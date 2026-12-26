"""找帳號（Phase 9D Step 9D.4）：上限 fail closed、記帳、三條路、影子試用、提名單。

全部走假的傳輸層——**不呼叫真的 API**（plan §1 9D.4 第 9 點）。唯一碰到 `fetchers.x_api` 內部的一支測試把 `urlopen`
換成會丟錯的假貨，驗錯誤訊息不帶 token 與查詢字。
"""
from __future__ import annotations

import ast
import hashlib
import json
import urllib.error
from datetime import date, datetime, timedelta, timezone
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


@pytest.fixture(autouse=True)
def _no_writer_identity(monkeypatch: pytest.MonkeyPatch) -> None:
    """測試從哪個身分的行程被跑起來都一樣（排程研究的行程帶 `STOCKBOT_WRITER_OWNER=scheduled_drain`）；
    要驗無人值守的那幾支自己 setenv。"""
    monkeypatch.delenv(ss.OWNER_ENV, raising=False)


def write_config(tmp_path: Path, **over: Any) -> Path:
    section = {**json.loads(json.dumps(BASE)), **over}
    path = tmp_path / "harvest_config.json"
    path.write_text(json.dumps({"x_accounts": {"handles": ["OwnA"]}, "x_scout": section}), encoding="utf-8")
    return path


class FakeClient:
    """假的 `fetchers.x_api`：記下每一次呼叫，回事先給的資料。"""

    def __init__(self, *, total: int = 3, posts: list[dict[str, Any]] | None = None,
                 timeline: list[dict[str, Any]] | None = None, trail: dict[str, Any] | None = None,
                 error: str | None = None, truncated: bool = False,
                 pages: list[dict[str, Any]] | None = None, raise_exc: BaseException | None = None):
        self.total, self.posts, self.timeline, self.trail, self.error = total, posts, timeline, trail, error
        self.truncated, self.pages, self.raise_exc = truncated, pages, raise_exc
        self.calls: list[tuple[str, Any]] = []

    def _maybe_fail(self) -> None:
        if self.raise_exc is not None:
            raise self.raise_exc
        if self.error:
            raise XApiError(self.error)

    def count_all(self, query: str, *, start_time: str, end_time: str, max_pages: int) -> dict[str, Any]:
        self.calls.append(("count_all", {"query": query, "start": start_time, "end": end_time, "max_pages": max_pages}))
        self._maybe_fail()
        return {"total": self.total, "requests": 1, "truncated": self.truncated}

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
        if self.pages is not None:                    # 一頁一頁給：{"posts": [...], "next_token": ...}
            return self.pages.pop(0)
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
    """[1045]：一次性 10、每月 15。公開 repo 的禁字不得是人名或信箱。
    單價 2026-12-13 用餘額電表核過（9D.10）：核過的就是這三個數——改任何一個都要重核。
    每週那一步與前三個影子帳號是使用者 2026-12-13 讀完第一輪報告後開的（「影子帳號可以」）；後兩個是他同日晚上讀完缺口字的結果後加的
    （「影子可以加」）。加帳號＝他再選一次，不是改這條測試。"""
    cfg = ss.load_config()
    assert (cfg["enabled"], cfg["unit_prices_verified"]) == (True, True)
    assert cfg["unit_prices"] == {"post_read": 0.005, "user_read": 0.01, "counts_request": 0.01}
    assert (cfg["one_time_cap_usd"], cfg["monthly_cap_usd"]) == (10, 15)
    assert cfg["shadow_accounts"] == ["qq_timmy", "latent_value7", "outerninth", "bluejay87476298", "leoskie_l"]
    # 一週最壞：每個帳號 SHADOW_MAX_PAGES 頁 × 每頁則數 × 讀一則的單價——五個帳號一個月（五個週一）也在每月上限裡
    weekly_worst = len(cfg["shadow_accounts"]) * ss.SHADOW_MAX_PAGES * cfg["max_posts_per_query"] * cfg["unit_prices"]["post_read"]
    assert weekly_worst * 5 <= cfg["monthly_cap_usd"]
    # 缺口搜尋字 9D.10 填（使用者要補的散熱、電力、台日供應鏈排最前，接著是「拆」的 15 層）：每一組都過得了送出前那一關、不重複
    gaps = cfg["gap_queries"]
    assert len(gaps) == len(set(gaps)) == 18
    assert all(ss.check_query(f"{q} -is:retweet", cfg) for q in gaps)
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
    code, lines = ss.weekly(session, today=TODAY)
    assert code == 0 and not any("上限" in line for line in lines)
    assert [c[0] for c in client.calls] == ["get_user_id", "get_user_posts_page"]
    # 這個月每月那一桶差 0.01 就滿：快取了 user id，讀一頁最壞 20 × 0.005 = 0.10 放不下 → 一個請求都不送
    seed_runs(tmp_path, {"at": NOW.isoformat(), "bucket": "monthly", "cost_usd": 14.99 - ss.spent(runs(tmp_path), "monthly", now=NOW),
                         "result": "ok"})
    state = json.loads((tmp_path / "scout" / "state.json").read_text(encoding="utf-8"))
    session.now = lambda: NOW + timedelta(days=7)
    client.calls.clear()
    code, lines = ss.weekly(session, today=TODAY + timedelta(days=7))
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


def test_reservation_comes_first_and_settled_one_is_not_double_counted(tmp_path: Path) -> None:
    client = FakeClient(total=0)
    ss.backfill(make_session(tmp_path, client), [EVENT], VOCAB)
    rows = runs(tmp_path)
    assert [r["result"] for r in rows] == ["reserved", "ok"] and rows[0]["call_id"] == rows[1]["call_id"]
    assert rows[0]["cost_usd"] == pytest.approx(0.03)                                    # 送之前照最壞佔位
    assert ss.spent(rows, "one_time", now=NOW) == pytest.approx(0.01)                    # 有結果就只算結果
    assert ss.unsettled(rows) == 0


def test_reservation_without_result_counts_at_worst_and_blocks(tmp_path: Path) -> None:
    """R2 F1：送出後行程被砍＝只剩佔位那一列。照最壞算進已花，下一次逼近上限就擋。"""
    seed_runs(tmp_path, {"at": NOW.isoformat(), "bucket": "one_time", "cost_usd": 9.98, "result": "reserved",
                         "call_id": "dead"})
    client = FakeClient()
    with pytest.raises(ss.BudgetExhausted):
        ss.backfill(make_session(tmp_path, client), [EVENT], VOCAB)
    assert client.calls == []
    line = ss.heartbeat_line(scout_dir=tmp_path / "scout", config_path=tmp_path / "harvest_config.json", now=NOW)
    assert "1 次送出後沒記到結果（照最壞記帳）" in line and "一次性回推 $9.98／10" in line


@pytest.mark.parametrize("exc", [KeyboardInterrupt(), RuntimeError("body with secret")])
def test_any_exception_after_sending_is_booked_at_worst(tmp_path: Path, exc: BaseException) -> None:
    client = FakeClient(raise_exc=exc)
    with pytest.raises(type(exc)):
        ss.backfill(make_session(tmp_path, client), [EVENT], VOCAB)
    rows = runs(tmp_path)
    assert [r["result"] for r in rows] == ["reserved", "error"]
    assert rows[-1]["error"] == f"unhandled:{type(exc).__name__}" and "secret" not in json.dumps(rows)
    assert rows[-1]["cost_usd"] == pytest.approx(0.03) and ss.unsettled(rows) == 0


def test_unreadable_ledger_sends_nothing(tmp_path: Path) -> None:
    """R2 F2：帳有讀不懂的行＝上限算不準 → 一個請求都不送；每週那一步印停下的原因、exit 0。"""
    (tmp_path / "scout").mkdir()
    (tmp_path / "scout" / "runs.jsonl").write_text('{"bucket": "one_time", "cost_usd": 9.9, "result": "ok"\n',
                                                   encoding="utf-8")
    client = FakeClient()
    with pytest.raises(ss.LedgerUnreadable):
        ss.backfill(make_session(tmp_path, client), [EVENT], VOCAB)
    session = make_session(tmp_path, client, shadow_accounts=["shadowguy"])
    (tmp_path / "scout" / "state.json").write_text(json.dumps({"user_ids": {"shadowguy": "4242"}}), encoding="utf-8")
    code, lines = ss.weekly(session, today=TODAY)
    assert code == 0 and lines[-1].startswith("⚠ 花費帳有讀不懂的行、停下等你")
    assert client.calls == []
    assert "⚠ 帳有 1 行讀不懂（讀懂之前不送）" in ss.heartbeat_line(
        scout_dir=tmp_path / "scout", config_path=tmp_path / "harvest_config.json", now=NOW)


def test_ledger_lock_busy_refuses_and_stale_lock_is_cleared(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """R2 F5：另一個行程拿著帳鎖就不送；鎖檔太舊＝持有的行程死了，拿掉再拿。"""
    import os

    monkeypatch.setattr(ss, "LOCK_WAIT_SECONDS", 0.2)
    lock = tmp_path / "scout" / ".runs.lock"
    lock.parent.mkdir(parents=True)
    lock.write_text("999\n", encoding="ascii")
    client = FakeClient(total=0)
    with pytest.raises(ss.LedgerBusy):
        ss.backfill(make_session(tmp_path, client), [EVENT], VOCAB)
    assert client.calls == [] and not (tmp_path / "scout" / "runs.jsonl").exists()
    old = lock.stat().st_mtime - ss.LOCK_STALE_SECONDS - 5
    os.utime(lock, (old, old))
    assert ss.backfill(make_session(tmp_path, client), [EVENT], VOCAB)["counts"] == {"no_one_earlier": 1}
    assert not lock.exists()                                                             # 用完就放


def test_windows_lock_permission_error_waits_and_settle_failure_keeps_the_result(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """R2 覆核 N2：鎖檔正被刪時 Windows 丟 PermissionError——當成有人拿著、等到時限就不送；
    記結果那一步拿不到鎖（OSError）不蓋掉已拿到的結果，佔位照最壞算。"""
    from contextlib import contextmanager

    monkeypatch.setattr(ss, "LOCK_WAIT_SECONDS", 0.2)

    def denied(*_a: Any, **_k: Any) -> int:
        raise PermissionError("delete pending")

    monkeypatch.setattr(ss.os, "open", denied)                 # 鎖檔本身不在（stat 回 FileNotFoundError）也照等
    client = FakeClient(total=0)
    with pytest.raises(ss.LedgerBusy):
        ss.backfill(make_session(tmp_path, client), [EVENT], VOCAB)
    assert client.calls == []
    monkeypatch.undo()

    session = make_session(tmp_path, FakeClient(total=0))
    real_lock = ss.Session.ledger_lock
    uses = {"n": 0}

    @contextmanager
    def second_fails(self: ss.Session):  # type: ignore[no-untyped-def]
        uses["n"] += 1
        if uses["n"] == 2:
            raise PermissionError("race")
        with real_lock(self):
            yield

    monkeypatch.setattr(ss.Session, "ledger_lock", second_fails)
    assert ss.backfill(session, [EVENT], VOCAB)["counts"] == {"no_one_earlier": 1}          # 結果照用
    rows = runs(tmp_path)
    assert [r["result"] for r in rows] == ["reserved"] and ss.unsettled(rows) == 1
    assert ss.spent(rows, "one_time", now=NOW) == pytest.approx(0.03)                        # 照最壞算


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


def test_truncated_zero_count_is_not_no_one(tmp_path: Path) -> None:
    """R2 F4：計數翻頁被截斷時 0 不算「沒有人先講」——照樣讀一頁；那一列也不算查完。"""
    client = FakeClient(total=0, truncated=True, posts=[])
    session = make_session(tmp_path, client)
    assert ss.backfill(session, [EVENT], VOCAB)["counts"] == {"searched": 1}
    assert [c[0] for c in client.calls] == ["count_all", "search_all"]
    counted = [r for r in runs(tmp_path) if r["endpoint"] == "counts_all" and r["result"] == "ok"]
    assert ss._done_keys(counted) == set()  # noqa: SLF001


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
    # 窗口是整天（UTC）：同一天重跑得到同一個窗口
    assert (client.calls[0][1]["start"], client.calls[0][1]["end"]) == ("2026-09-15T00:00:00Z", "2026-12-13T23:59:59Z")
    cands = ss._read_jsonl(tmp_path / "scout" / "candidates.jsonl")[0]  # noqa: SLF001
    assert [(c["handle"], c["has_checkable"]) for c in cands] == [("a", True), ("b", False)]   # 兩則都記
    # 2026-12-13 使用者選 A：從缺口找改記每月那一桶（一次性那一桶花滿也不擋它；它自己被每月上限擋）
    assert {r["bucket"] for r in runs(tmp_path)} == {"monthly"}
    # R2 F6：同一天重跑不再付錢、不灌候選
    client.calls.clear()
    assert ss.gap(session)["counts"] == {"already_searched": 1} and client.calls == []
    assert len(ss._read_jsonl(tmp_path / "scout" / "candidates.jsonl")[0]) == 2  # noqa: SLF001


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
    assert ss.trail(session, "@Seed", max_posts=10)["counts"] == {"hits": 2, "quoted": 1, "replied_to": 1}
    cands = ss._read_jsonl(tmp_path / "scout" / "candidates.jsonl")[0]  # noqa: SLF001
    assert [(c["handle"], c["relation"], c["via"]) for c in cands] == [("alice", "quoted", "seed"),
                                                                       ("bob", "replied_to", "seed")]
    row = [r for r in runs(tmp_path) if r["endpoint"] == "user_posts_with_references"][0]
    assert row["worst_usd"] == pytest.approx(3 * 10 * 0.005 + 3 * 10 * 0.01)
    assert client.calls[0] == ("get_user_id", {"handle": "seed", "user_agent": x_api.SCOUT_USER_AGENT})
    # 同一個帳號再摸一次：候選同一筆只寫一次（R2 F6）
    assert ss.trail(session, "seed", max_posts=10)["counts"] == {"hits_already_known": 2, "quoted": 1, "replied_to": 1}
    assert len(ss._read_jsonl(tmp_path / "scout" / "candidates.jsonl")[0]) == 2  # noqa: SLF001


# ---------------------------------------------------------------- 每週那一步、影子試用


@pytest.mark.parametrize("over, needle", [
    ({"enabled": False}, "關著"),
    ({"weekly_weekday": 3}, "不是設定的那一天"),
    ({"unit_prices_verified": False}, "單價還沒用電表核過"),
])
def test_weekly_off_sends_nothing(tmp_path: Path, over: dict[str, Any], needle: str) -> None:
    client = FakeClient(timeline=[{"id": "1"}])
    session = make_session(tmp_path, client, shadow_accounts=["shadowguy"], **over)
    code, lines = ss.weekly(session, today=TODAY)
    # 在每週那一步的門口就停（只印一行原因），不是走進去才被 Session.call 的第二道擋下
    assert code == 0 and len(lines) == 1 and lines[0].startswith("找帳號每週那一步：") and needle in lines[0]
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
    code, lines = ss.weekly(session, today=TODAY)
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


def test_shadow_timeline_paginates_resumes_and_holds_since_id_while_truncated(tmp_path: Path,
                                                                              monkeypatch: pytest.MonkeyPatch) -> None:
    """R2 F3：翻到上限還有下一頁＝截斷：印出來、since_id 不推進、斷點存起來，下次從斷點接著抓；翻完才推進。"""
    monkeypatch.setattr(ss, "SHADOW_MAX_PAGES", 2)
    pages = [{"posts": [{"id": "300"}, {"id": "299"}], "next_token": "t1"},
             {"posts": [{"id": "298"}], "next_token": "t2"},
             {"posts": [{"id": "297"}], "next_token": None},
             {"posts": [{"id": "301"}], "next_token": None}]
    client = FakeClient(pages=pages)
    session = make_session(tmp_path, client, shadow_accounts=["shadowguy"])
    code, lines = ss.weekly(session, today=TODAY)
    assert code == 0 and lines[0].startswith("⚠ 影子試用 shadowguy：新貼文 3 則，還有更早的沒抓完")
    state = json.loads((tmp_path / "scout" / "state.json").read_text(encoding="utf-8"))
    assert "shadowguy" not in (state.get("since_ids") or {})                              # 截斷不推進
    assert state["shadow_resume"]["shadowguy"] == {"since_id": None, "start_time": "2026-12-07T00:00:00Z",
                                                   "pagination_token": "t2", "newest_id": "300"}
    timeline = [r for r in runs(tmp_path) if r["endpoint"] == "user_posts" and r["result"] == "ok"]
    assert [r["returned"]["next_token"] for r in timeline] == [True, True]                # 帳上看得出還有下一頁
    # 下一次：從斷點接（同一個起點、帶 token），翻完才把 since_id 推到最新那則
    session.now = lambda: NOW + timedelta(days=7)
    client.calls.clear()
    code, lines = ss.weekly(session, today=TODAY + timedelta(days=7))
    assert lines == ["影子試用 shadowguy：新貼文 2 則"]
    sent = [c[1] for c in client.calls if c[0] == "get_user_posts_page"]
    assert [(s["pagination_token"], s["start_time"], s["since_id"]) for s in sent] == [
        ("t2", "2026-12-07T00:00:00Z", None), (None, None, "300")]
    state = ss._load_state(session.scout_dir)
    assert state["since_ids"] == {"shadowguy": "301"} and state["shadow_resume"] == {}
    assert [p["post_id"] for p in ss.read_shadow_posts(session.scout_dir)[0]] == ["300", "299", "298", "297", "301"]


def test_shadow_borrows_only_after_everyone_and_never_skips_page_6(tmp_path):
    # 高力在第 108 則。兩個帳號同時超出，先跑完第三個帳號再輪流分。
    def page(n, more):
        posts = [{"id":str(n-i)} for i in range(20)]
        return {"posts":posts,"next_token":str(n-20) if more else None}
    pages = ([page(500-20*i,True) for i in range(5)] + [page(1000-20*i,True) for i in range(5)]
             + [page(2000,False), page(400,True), page(900,True), page(380,False), page(880,True)])
    s = make_session(tmp_path, FakeClient(pages=pages),shadow_accounts=["a","b","c"])
    _, lines = ss.weekly(s,today=TODAY)
    sent = [r["handle"] for r in runs(tmp_path) if r["result"]=="reserved" and r["endpoint"]=="user_posts"]
    assert "".join(sent) == "aaaaabbbbbcabab"
    assert any(r["handle"]=="a" and r["post_id"]=="393" for r in ss.read_shadow_posts(s.scout_dir)[0])
    state = ss._load_state(s.scout_dir)
    assert state["since_ids"] == {"a":"500","c":"2000"}
    assert state["shadow_resume"]["b"]["pagination_token"]=="860" and "沒抓完" in lines[1]
    state.pop("last_weekly")
    ss._save_state(s.scout_dir,state)
    s.client.calls.clear()
    assert ss.weekly(s,today=TODAY)[1] == lines
    assert not s.client.calls


def test_locked_weekly_limit_explains_the_stop_without_sending(tmp_path, monkeypatch):
    s = make_session(tmp_path, FakeClient(), shadow_accounts=["a"])
    ss._save_state(s.scout_dir, {"user_ids": {"a": "11"}})
    # 進鎖才看到預扣額度已滿。
    monkeypatch.setattr(s, "rows", lambda: [])
    for i in range(5):
        ss._append(s.runs_path, dict(at=NOW.isoformat(), route="weekly", endpoint="user_posts",
                                     result="reserved", bucket="monthly", handle="a", call_id=str(i), cost_usd=.1))
    _, lines = ss.weekly(s, today=TODAY)
    assert not s.client.calls and "本週影子試收頁數已用完" in lines[-1] and "單價" not in lines[-1]


def test_reserved_and_failed_pages_count_across_same_week_retry(tmp_path,monkeypatch):
    monkeypatch.setattr(ss,"SHADOW_MAX_PAGES",2)
    s=make_session(tmp_path, FakeClient(error="http_503"),shadow_accounts=["a"])
    ss._save_state(s.scout_dir,{"user_ids":{"a":"11"}})
    seed_runs(tmp_path,dict(at=NOW.isoformat(),result="reserved",call_id="crash",route="weekly",
                            endpoint="user_posts",bucket="monthly",handle="a",cost_usd=.1))
    with pytest.raises(XApiError):
        ss.weekly(s,today=TODAY)
    s.client.calls.clear()
    assert "尚未查新" in ss.weekly(s,today=TODAY)[1][0]
    assert not s.client.calls
    assert ss.spent(runs(tmp_path),"monthly",now=NOW)==pytest.approx(.2)


def test_no_cursor_failed_token_preserves_first_window(tmp_path):
    s=make_session(tmp_path,FakeClient(error="http_400"),shadow_accounts=["a"])
    base="2026-11-30T00:00:00Z"
    ss._save_state(s.scout_dir,{"user_ids":{"a":"11"},"shadow_resume":{"a":{
        "since_id":None,"newest_id":"80","pagination_token":"old","start_time":base}}})
    with pytest.raises(XApiError):
        ss.weekly(s,today=TODAY)
    s.client=FakeClient(pages=[{"posts":[{"id":"90"}]}, {"posts":[]}])
    ss.weekly(s,today=TODAY)
    assert s.client.calls[0][1]["start_time"]==base
    assert s.client.calls[0][1]["pagination_token"] is None
    assert s.client.calls[1][1]["since_id"]=="90"


def test_finish_backlog_without_extra_page_reports_fresh_unknown(tmp_path,monkeypatch):
    monkeypatch.setattr(ss,"SHADOW_MAX_PAGES",1)
    s=make_session(tmp_path,FakeClient(timeline=[{"id":"80"}]),shadow_accounts=["a"])
    ss._save_state(s.scout_dir,{"user_ids":{"a":"11"},"shadow_resume":{"a":{
        "since_id":"30","newest_id":"90","pagination_token":"old","start_time":None}}})
    assert "尚未查新" in ss.weekly(s,today=TODAY)[1][0]
    assert ss._load_state(s.scout_dir)["since_ids"]=={"a":"90"}
    assert len(s.client.calls)==1
    assert "1 戶尚未查新、0 戶未翻完" in ss.heartbeat_line(
        scout_dir=s.scout_dir, config_path=tmp_path / "harvest_config.json", now=NOW)


def test_stuck_token_preserves_position_and_leaves_pages_for_others(tmp_path):
    pages = [{"posts": [], "next_token": "x"}, {"posts": [], "next_token": "x"},
             {"posts": [{"id": "8"}]}]
    s = make_session(tmp_path, FakeClient(pages=pages), shadow_accounts=["a", "b"])
    _, lines = ss.weekly(s, today=TODAY)
    assert "分頁未前進" in lines[0] and "新貼文 1 則" in lines[1]
    state = ss._load_state(s.scout_dir)
    assert state["shadow_resume"]["a"]["pagination_token"] == "x"
    assert state["since_ids"] == {"b": "8"}


def test_last_page_after_503_goes_to_unfinished_read(tmp_path):
    class Client(FakeClient):
        def get_user_posts_page(self, user_id, **kwargs):
            self.calls.append((user_id, kwargs["since_id"]))
            n = len(self.calls)
            if n == 24:
                raise XApiError("http_503")
            return {"posts": [{"id": "1200" if n == 25 else str(1000 - n)}],
                    "next_token": None if n in {5, 10, 15, 19, 23, 25} else str(n)}

    handles = list("abcde")
    s = make_session(tmp_path, Client(), shadow_accounts=handles)
    ss._save_state(s.scout_dir, {"user_ids": {h: h for h in handles}, "since_ids": dict.fromkeys(handles, "1"),
        "shadow_resume": {"a": dict(since_id="1", start_time=None, pagination_token="old", newest_id="1050")}})
    with pytest.raises(XApiError):
        ss.weekly(s, today=TODAY)
    assert "last_weekly" not in ss._load_state(s.scout_dir)
    _, lines = ss.weekly(s, today=TODAY)
    assert s.client.calls[-2:] == [("a", "1050"), ("a", "1050")]
    assert len(s.client.calls) == 25 and not any("尚未查新" in line for line in lines)
    assert ss._load_state(s.scout_dir)["since_ids"]["a"] == "1200"


def test_shared_page_503_rotates_even_when_first_account_has_not_advanced(tmp_path):
    class Client(FakeClient):
        def get_user_posts_page(self, user_id, **kwargs):
            self.calls.append((user_id, kwargs["since_id"]))
            n = len(self.calls)
            if n == 24:
                raise XApiError("http_503")
            return {"posts": [{"id": str(1100 + n)}], "next_token": None if n in (10, 15, 19, 23, 25) else str(n)}

    handles = list("abcde")
    s = make_session(tmp_path, Client(), shadow_accounts=handles)
    ss._save_state(s.scout_dir, {"user_ids": {h: h for h in handles}, "since_ids": dict.fromkeys(handles, "1"),
        "shadow_resume": {"b": dict(since_id="1", start_time=None, pagination_token="old", newest_id="1050")}})
    with pytest.raises(XApiError):
        ss.weekly(s, today=TODAY)
    ss.weekly(s, today=TODAY)
    assert len(s.client.calls) == 25 and s.client.calls[-2:] == [("a", "1"), ("b", "1110")]
    state = ss._load_state(s.scout_dir)
    assert state["shadow_resume"]["a"]["pagination_token"] == "5"
    assert state["since_ids"]["b"] == "1125"


def test_first_503_same_week_does_not_charge_another_fresh_read(tmp_path):
    handles = list("abcde")
    s = make_session(tmp_path, FakeClient(error="http_503"), shadow_accounts=handles)
    ss._save_state(s.scout_dir, {"user_ids": {h: h for h in handles}})
    with pytest.raises(XApiError):
        ss.weekly(s, today=TODAY)
    s.client = FakeClient(pages=[{"posts": [], "next_token": None if i in {1, 11, 16, 21, 24} else str(i)}
                                 for i in range(1, 25)])
    _, lines = ss.weekly(s, today=TODAY)
    assert "".join(args["user_id"] for _, args in s.client.calls) == "abbbbbcccccdddddeeeeebbb"
    assert not any("⚠" in line for line in lines)


def test_no_successful_page_still_reports_all_unread_after_retries(tmp_path):
    handles = list("abcde")
    config = tmp_path / "harvest_config.json"
    s = make_session(tmp_path, FakeClient(error="http_503"), shadow_accounts=handles)
    ss._save_state(s.scout_dir, {"user_ids": {h: h for h in handles}, "last_weekly": "2026-12-07",
                                 "shadow_run": {"date": "2026-12-07", "accounts": {}}})
    for _ in range(25):
        with pytest.raises(XApiError):
            ss.weekly(s, today=TODAY)
        assert "5 戶尚未查新" in ss.heartbeat_line(scout_dir=s.scout_dir, config_path=config, now=NOW)
    for _ in range(2):
        assert sum("尚未查新" in line for line in ss.weekly(s, today=TODAY)[1]) == 5
        assert "5 戶尚未查新" in ss.heartbeat_line(scout_dir=s.scout_dir, config_path=config, now=NOW)
    assert len(s.client.calls) == 25


def test_transient_error_keeps_resume_token_and_first_start(tmp_path):
    s = make_session(tmp_path, FakeClient(error="http_503"), shadow_accounts=["a"])
    ss._save_state(s.scout_dir, {"user_ids": {"a": "1"}})
    with pytest.raises(XApiError):
        ss.weekly(s, today=TODAY)
    assert ss._load_state(s.scout_dir)["shadow_resume"]["a"]["start_time"] == "2026-12-07T00:00:00Z"
    resume = dict(since_id="1", start_time=None, pagination_token="old", newest_id="9")
    ss._save_state(s.scout_dir, {"user_ids": {"a": "1"}, "since_ids": {"a": "1"}, "shadow_resume": {"a": resume}})
    with pytest.raises(XApiError):
        ss.weekly(s, today=TODAY)
    assert ss._load_state(s.scout_dir)["shadow_resume"]["a"] == resume


def test_shadow_refetch_does_not_rewrite_posts_already_kept(tmp_path: Path) -> None:
    """R2 覆核 N1：斷點作廢後從 since_id 重翻，前一次寫過的那幾則回來——不重寫、照計數印出來。"""
    client = FakeClient(pages=[{"posts": [{"id": "151"}, {"id": "150"}], "next_token": None}])
    session = make_session(tmp_path, client, shadow_accounts=["shadowguy"])
    (tmp_path / "scout").mkdir()
    (tmp_path / "scout" / "state.json").write_text(json.dumps({
        "user_ids": {"shadowguy": "4242"}, "since_ids": {"shadowguy": "100"}}), encoding="utf-8")
    ss._append(tmp_path / "scout" / "shadow_posts.jsonl", {"handle": "shadowguy", "post_id": "150"})  # noqa: SLF001
    code, lines = ss.weekly(session, today=TODAY)
    assert lines[0] == "影子試用 shadowguy：新貼文 1 則（之前抓過的 1 則不重寫）"
    assert [p["post_id"] for p in ss.read_shadow_posts(tmp_path / "scout")[0]] == ["150", "151"]


def test_shadow_resume_token_that_fails_is_dropped(tmp_path: Path) -> None:
    """斷點作廢（token 過期之類）：丟錯、不卡死——下次從 since_id 重新翻。"""
    client = FakeClient(error="http_400")
    session = make_session(tmp_path, client, shadow_accounts=["shadowguy"])
    (tmp_path / "scout").mkdir()
    (tmp_path / "scout" / "state.json").write_text(json.dumps({
        "user_ids": {"shadowguy": "4242"}, "since_ids": {"shadowguy": "100"},
        "shadow_resume": {"shadowguy": {"since_id": "100", "start_time": None, "pagination_token": "old",
                                        "newest_id": "150"}}}), encoding="utf-8")
    with pytest.raises(XApiError):
        ss.weekly(session, today=TODAY)
    state = json.loads((tmp_path / "scout" / "state.json").read_text(encoding="utf-8"))
    assert state["shadow_resume"] == {} and state["since_ids"] == {"shadowguy": "100"}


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
                       "query.bottleneck.company_name_forms",
                       # 只拿互動與 Daily 身分常數，辨識每週付費路徑，不碰線索帳
                       "engine_b.writer_lock", "engine_b.writer_lock.INTERACTIVE_OWNER",
                       "engine_b.writer_lock.SCHEDULED_OWNER"}


def test_weekly_only_pulls_shadow_accounts_and_never_searches(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """2026-12-13 使用者同意關掉：每週那一步不再順便對新證實的事件倒著找（機械組的搜尋字第一輪已知搜不到東西）。
    無人值守走到的端點只剩查帳號 id 與讀它的貼文——不讀線索與等待、不計數、不搜尋。"""
    monkeypatch.setattr(ss, "_load_map_inputs", lambda: pytest.fail("每週那一步不該讀線索與等待"))
    client = FakeClient(total=5, posts=[{"id": "1", "username": "x", "created_at": "2026-11-01T00:00:00Z"}],
                        timeline=[{"id": "7", "text": "hi", "created_at": "2026-12-13T00:00:00Z"}])
    session = make_session(tmp_path, client, shadow_accounts=["shadowguy"])
    code, lines = ss.weekly(session, today=TODAY)
    assert code == 0 and lines == ["影子試用 shadowguy：新貼文 1 則"]
    assert [c[0] for c in client.calls] == ["get_user_id", "get_user_posts_page"]
    assert {r["endpoint"] for r in runs(tmp_path)} == {"user_lookup", "user_posts"}
    assert not (tmp_path / "scout" / "candidates.jsonl").exists()
    # 沒有影子帳號時這一步什麼都不送，照樣記今天跑過
    quiet = FakeClient()
    (tmp_path / "quiet").mkdir()
    code, lines = ss.weekly(make_session(tmp_path / "quiet", quiet), today=TODAY)
    assert (code, lines, quiet.calls) == (0, [], [])
    assert ss._load_state(tmp_path / "quiet" / "scout") == {"last_weekly": "2026-12-14"}  # noqa: SLF001


# ---------------------------------------------------------------- 提名單


def _cand(cid: str, handle: str, event: str | None, days: int | None) -> dict[str, Any]:
    return {"candidate_id": cid, "handle": handle, "event_id": event, "days_early": days, "route": "backfill",
            "text": f"{handle} on {event}"}


def test_nominations_have_no_score_fixed_order_and_skip_unjudged() -> None:
    # 件數刻意不單調（amy 3、bob 2、zed 4）：照件數排（升或降）都排不出字母序（R2 F9）
    cands = [_cand("z1", "zed", "e1", 5), _cand("z2", "zed", "e2", 9), _cand("z3", "zed", "e3", 1),
             _cand("z4", "zed", "e7", 2),
             _cand("a1", "amy", "e1", 3), _cand("a2", "amy", "e4", 2), _cand("a3", "amy", "e4", 7),
             _cand("a4", "amy", "e8", 1), _cand("a1", "amy", "e1", 3),                      # 同一筆寫了兩次
             _cand("b0", "bob", "e1", 4), _cand("b1", "bob", "e2", 6), _cand("b2", "bob", "e3", 8),
             _cand("c1", "cat", "e9", 30), _cand("l1", "late", "e5", -3), _cand("l2", "late", "e6", -1),
             _cand("n1", "", "e1", 3)]                                                       # 判過但對不到帳號
    marks = [{"candidate_id": cid, "mark": "yes"}
             for cid in ("z1", "z2", "z3", "z4", "a1", "a2", "a3", "a4", "b0", "b1", "b2", "l1", "l2", "n1")]
    marks += [{"candidate_id": "b0", "mark": "no"}, {"candidate_id": "x", "mark": "maybe"}]   # 最新一筆為準；字彙外不收
    result = ss.nominations(cands, marks)
    assert [e["handle"] for e in result["front"]] == ["amy", "bob", "zed"]                   # 字母序，不照件數
    assert [e["early_events"] for e in result["front"]] == [3, 2, 4]                         # amy 的 e4 兩筆只算一件
    assert len(result["front"][0]["yes"]) == 4                                               # 重複寫的那一筆只算一次
    assert result["front"][1]["no"] == 1                                                     # bob 的 b0 最後判 no
    assert [e["handle"] for e in result["rest"]] == ["late"]                                 # 晚於一手的不算早
    assert result["unjudged"] == 1                                                           # cat 沒判過、不進任何一段
    assert result["judged_no_handle"] == 1                                                   # 不靜默丟（INV-3）
    flat = json.dumps(result, ensure_ascii=False)
    assert "score" not in flat and "rank" not in flat


def test_printed_nominations_name_only_accounts_with_a_yes(capsys: pytest.CaptureFixture[str]) -> None:
    """其餘那一行只點名有 yes 的帳號，yes 0 的印個數（2026-12-13 第一輪把幾百個 yes 0 印成一行、讀不了；不靜默丟，INV-3）。"""
    cands = [_cand("l1", "late", "e5", -3), _cand("q1", "quiet", "e1", 2), _cand("r1", "rare", "e1", 4)]
    marks = [{"candidate_id": "l1", "mark": "yes"}, {"candidate_id": "q1", "mark": "no"},
             {"candidate_id": "r1", "mark": "partial"}]
    ss._print_nominations(ss.nominations(cands, marks))  # noqa: SLF001
    out = capsys.readouterr().out
    assert "late yes 1" in out and "另有 2 個帳號 yes 0" in out
    assert "quiet" not in out and "rare" not in out


def test_page_summary_counts_without_ranking(tmp_path: Path) -> None:
    """成績單頁那一塊：只計數（幾件事有人先講、幾個帳號、誰中兩件）；缺口那條路的 yes 不算早；設定讀不到＝absence、不印成 0。"""
    config = write_config(tmp_path, enabled=True, shadow_accounts=["a", "b"])
    scout = tmp_path / "scout"
    for cand in (_cand("z1", "zed", "e1", 5), _cand("z2", "zed", "e2", 9), _cand("a1", "amy", "e1", 3),
                 _cand("l1", "late", "e3", -2), _cand("g1", "gil", None, None) | {"route": "gap"}):
        ss._append(scout / "candidates.jsonl", cand)  # noqa: SLF001
    for cid in ("z1", "z2", "a1", "l1", "g1"):
        ss.mark(scout, cid, "yes", by="tester", now=NOW)
    got = ss.page_summary(scout_dir=scout, config_path=config)
    assert (got["shadow_accounts"], got["enabled"], got["absence"]) == (["a", "b"], True, None)
    assert got["backfill"] == {"events": 3, "posts": 4, "unjudged": 0, "events_with_early": 2,
                               "accounts_with_early": 2, "early_twice": ["zed"]}
    flat = json.dumps(got, ensure_ascii=False)
    assert "score" not in flat and "rank" not in flat
    assert ss.page_summary(scout_dir=scout, config_path=tmp_path / "nope.json")["absence"]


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


def test_yes_without_landing_is_counted_until_it_has_one(tmp_path: Path) -> None:
    """判成「是」的不能停在判讀帳（INV-3／INV-4；使用者 2026-12-13：「我在意的是flow 不漏」）：
    沒有事件的兩條路每一則「是」都要有去向，沒有的照數印出來。倒著找的「是」不算——它的去向就是那個事件。"""
    scout = tmp_path / "scout"
    config = write_config(tmp_path)
    rows = [_cand("g1", "gil", None, None) | {"route": "gap"}, _cand("g2", "gil", None, None) | {"route": "gap"},
            _cand("g3", "hal", None, None) | {"route": "gap"}, _cand("t1", "tom", None, None) | {"route": "trail"},
            _cand("b1", "bob", "e1", 3)]
    for row in rows:
        ss._append(scout / "candidates.jsonl", row)  # noqa: SLF001
    assert ss.unlanded(scout) == ([], 0)                                                     # 還沒判：不算
    for cid, verdict in (("g1", "yes"), ("g2", "yes"), ("g3", "partial"), ("t1", "yes"), ("b1", "yes")):
        ss.mark(scout, cid, verdict, by="tester", now=NOW)
    assert [c["candidate_id"] for c in ss.unlanded(scout)[0]] == ["g1", "g2", "t1"]           # 部分與倒著找的不算
    # 2026-12-14：這個數住待做清單的一格（tests/test_todo_ledger.py），心跳找帳號那一行不再帶（同一件事只印一次）
    assert "還沒有去向" not in ss.heartbeat_line(scout_dir=scout, config_path=config, now=NOW)
    assert not hasattr(ss, "short_lines")

    ss.land(scout, "g1", "lead", "lead_abc", by="tester", now=NOW)
    ss.land(scout, "t1", "skip", "同一則新聞稿的轉貼", by="tester", now=NOW)
    assert [c["candidate_id"] for c in ss.unlanded(scout)[0]] == ["g2"]
    ss.mark(scout, "g2", "partial", by="tester", now=NOW)                                    # 改判成不是「是」：不再欠去向
    assert ss.unlanded(scout) == ([], 0)


@pytest.mark.parametrize(("cid", "landing", "ref"), [
    ("g1", "done", "lead_abc"),          # 字彙外
    ("g1", "skip", "  "),                # 沒有依據的「不追」＝靜默丟
    ("g1", "lead", "一筆線索"),           # lead 要帶 lead id
    ("g9", "have", "庫裡有"),             # 沒有這一筆候選
    ("g3", "have", "庫裡有"),             # 沒判成 yes
])
def test_landing_rejects_what_would_hide_a_drop(tmp_path: Path, cid: str, landing: str, ref: str) -> None:
    scout = tmp_path / "scout"
    for row in (_cand("g1", "gil", None, None) | {"route": "gap"}, _cand("g3", "hal", None, None) | {"route": "gap"}):
        ss._append(scout / "candidates.jsonl", row)  # noqa: SLF001
    ss.mark(scout, "g1", "yes", by="tester", now=NOW)
    ss.mark(scout, "g3", "partial", by="tester", now=NOW)
    with pytest.raises(ValueError):
        ss.land(scout, cid, landing, ref, by="tester", now=NOW)
    assert not (scout / "landings.jsonl").exists()
    assert [c["candidate_id"] for c in ss.unlanded(scout)[0]] == ["g1"]


def test_unreadable_landing_ledger_is_said_not_zeroed(tmp_path: Path, monkeypatch, capsys) -> None:
    scout = tmp_path / "scout"
    ss._append(scout / "candidates.jsonl", _cand("g1", "gil", None, None) | {"route": "gap"})  # noqa: SLF001
    ss.mark(scout, "g1", "yes", by="tester", now=NOW)
    (scout / "landings.jsonl").write_text("{broken\n", encoding="utf-8")
    waiting, bad = ss.unlanded(scout)
    assert ([c["candidate_id"] for c in waiting], bad) == (["g1"], 1)      # 壞行數照回；待做清單那一格拿它印「未讀到」
    monkeypatch.setattr(ss, "SCOUT_DIR", scout)
    assert ss.main(["nominate", "--unlanded", "g1"]) == 2
    assert json.loads(capsys.readouterr().out)["unread"] == 1


# ---------------------------------------------------------------- 無人值守的身分（2026-12-14 使用者「go A」）


def _unattended_owners() -> tuple[str, ...]:
    from engine_b.writer_lock import DRAIN_OWNER, SCHEDULED_OWNER

    return (DRAIN_OWNER, SCHEDULED_OWNER, "someone_new")


@pytest.mark.parametrize("route", ["backfill", "gap", "trail"])
def test_unattended_identity_cannot_send_any_paid_route_but_weekly(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                   route: str) -> None:
    """研究的一輪清去向，換來的收緊（L15）：無人值守的身分下，倒著找、從缺口找、順藤摸瓜**不送、不佔位、不記帳**。
    白名單——daily、排程研究、認不得的身分都擋；每週那一步（daily ①a 自己就是無人值守）照送。
    變異：拿掉 `Session.call` 開頭那一段 → 三條路各送出去、帳上多了佔位，本條紅。"""
    send = {"backfill": lambda s: ss.backfill(s, [EVENT], VOCAB), "gap": ss.gap,
            "trail": lambda s: ss.trail(s, "seed", max_posts=10)}[route]
    for n, owner in enumerate(_unattended_owners()):
        monkeypatch.setenv(ss.OWNER_ENV, owner)
        client = FakeClient(total=3, posts=[{"id": "1", "username": "x", "created_at": "2026-11-01T00:00:00Z"}])
        root = tmp_path / f"u{n}"
        root.mkdir()
        session = make_session(root, client, gap_queries=["glass substrate"])
        with pytest.raises(ss.UnattendedRefused) as caught:
            send(session)
        assert owner in str(caught.value) and route in str(caught.value)
        assert client.calls == [] and not (root / "scout" / "runs.jsonl").exists()
        assert not (root / "scout" / "candidates.jsonl").exists()

    # 每週那一步：同一個無人值守的身分照送（它是 daily 的步驟）
    from engine_b.writer_lock import INTERACTIVE_OWNER, SCHEDULED_OWNER

    monkeypatch.setenv(ss.OWNER_ENV, SCHEDULED_OWNER)
    weekly_client = FakeClient(timeline=[{"id": "7", "text": "hi", "created_at": "2026-12-13T00:00:00Z"}])
    (tmp_path / "w").mkdir()
    code, lines = ss.weekly(make_session(tmp_path / "w", weekly_client, shadow_accounts=["shadowguy"]), today=TODAY)
    assert code == 0 and lines == ["影子試用 shadowguy：新貼文 1 則"]
    # 互動身分與沒標身分（你自己在終端機跑）：照送
    for n, owner in enumerate((INTERACTIVE_OWNER, None)):
        monkeypatch.setenv(ss.OWNER_ENV, owner) if owner else monkeypatch.delenv(ss.OWNER_ENV, raising=False)
        client = FakeClient(total=0)
        root = tmp_path / f"i{n}"
        root.mkdir()
        send(make_session(root, client, gap_queries=["glass substrate"]))
        assert client.calls, f"{owner!r} 應該送得出去"


def test_unlanded_preview_and_selected_originals_share_current_list(tmp_path, monkeypatch, capsys):
    from engine_b.writer_lock import DRAIN_OWNER

    scout = tmp_path / "scout"
    monkeypatch.setattr(ss, "SCOUT_DIR", scout)
    long = "甲" * 100 + "\n乙廠另有設備交付計畫。\u2028僅轉述。"
    for cid, route, body in [("g1", "gap", long), ("g2", "trail", "丙" * 100),
                             ("g3", "gap", "已登記的舊件"), ("g4", "backfill", "另案回找")]:
        ss._append(scout / "candidates.jsonl", dict(candidate_id=cid, text=body, route=route, post_id=cid,
                                                   handle="source", post_published_at=None, found_at=NOW.isoformat()))
        ss.mark(scout, cid, "yes", by="tester", now=NOW)
    ss.land(scout, "g3", "skip", "同一則公告", by="tester", now=NOW)
    monkeypatch.setenv(ss.OWNER_ENV, DRAIN_OWNER)
    original = {p: p.read_bytes() for p in scout.iterdir()}
    cmd = ["nominate", "--unlanded"]
    assert ss.main(cmd) == 0
    preview = capsys.readouterr().out
    assert "乙廠" not in preview and preview.count("預覽") == 1
    assert ss.main([*cmd, "g2", "g1", "g1"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["unread"] == 0 and result["unavailable"] == []
    assert [x["candidate_id"] for x in result["candidates"]] == ["g2", "g1"]
    row = result["candidates"][1]
    assert row["text"] == long and row["post_id"] == "g1"
    assert row["post_published_at"] is None and row["found_at"] == NOW.isoformat()
    assert ss.main([*cmd, "g1", "g3", "g4", "gone"]) == 2
    partial = json.loads(capsys.readouterr().out)
    assert partial["unavailable"] == ["g3", "g4", "gone"]
    assert [x["candidate_id"] for x in partial["candidates"]] == ["g1"]
    with pytest.raises(SystemExit):
        ss.main([*cmd, "g1", "--land", "g1", "skip", "意外混用"])
    assert original == {p: p.read_bytes() for p in scout.iterdir()}


def test_unattended_identity_can_land_but_cannot_change_a_judgment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                   capsys: pytest.CaptureFixture[str]) -> None:
    """排程那一輪在找帳號只做得了兩件事：讀還沒有去向的、記去向（每一種都帶依據）。改判讀會讓一則「是」不留去向就離開計數——拒收。
    它記的去向帳上一定寫它的身分（`--by` 蓋不掉）。變異：拿掉 `mark` 開頭那一段 → 判讀被改、那一則從計數消失，本條紅。"""
    from engine_b.writer_lock import DRAIN_OWNER

    scout = tmp_path / "scout"
    monkeypatch.setattr(ss, "SCOUT_DIR", scout)
    for row in (_cand("g1", "gil", None, None) | {"route": "gap"}, _cand("g2", "gil", None, None) | {"route": "gap"}):
        ss._append(scout / "candidates.jsonl", row)  # noqa: SLF001
    ss.mark(scout, "g1", "yes", by="tester", now=NOW)
    ss.mark(scout, "g2", "yes", by="tester", now=NOW)

    monkeypatch.setenv(ss.OWNER_ENV, DRAIN_OWNER)
    with pytest.raises(ss.UnattendedRefused):
        ss.mark(scout, "g1", "no", by="tester", now=NOW)
    assert ss.main(["nominate", "--mark", "g1", "no"]) == 2
    assert "不得改判讀" in capsys.readouterr().err
    assert [r["mark"] for r in ss._read_jsonl(scout / "judgments.jsonl")[0]] == ["yes", "yes"]  # noqa: SLF001
    assert [c["candidate_id"] for c in ss.unlanded(scout)[0]] == ["g1", "g2"]

    assert ss.main(["nominate", "--unlanded"]) == 0                                           # 唯讀：照列
    assert "還沒有去向 2 則" in capsys.readouterr().out
    assert ss.main(["nominate", "--land", "g1", "skip", "同一則新聞稿的轉貼", "--by", "interactive"]) == 0
    assert ss.main(["nominate", "--land", "g2", "skip", "  "]) == 2                           # 沒有依據照樣拒收
    landed = ss._read_jsonl(scout / "landings.jsonl")[0]  # noqa: SLF001
    assert [(r["candidate_id"], r["landing"], r["by"]) for r in landed] == [("g1", "skip", DRAIN_OWNER)]
    assert [c["candidate_id"] for c in ss.unlanded(scout)[0]] == ["g2"]


def test_cli_refuses_a_paid_route_under_an_unattended_identity(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                               capsys: pytest.CaptureFixture[str]) -> None:
    """命令列：被擋的是拒絕（exit 2、stderr 說身分與那條路），不是「已達上限、停下等你」那種 exit 0。"""
    from engine_b.writer_lock import DRAIN_OWNER

    client = FakeClient(total=3)
    session = make_session(tmp_path, client, gap_queries=["glass substrate"])
    monkeypatch.setattr(ss, "load_config", lambda *_a, **_k: session.cfg)
    monkeypatch.setattr(ss, "Session", lambda **_k: session)
    monkeypatch.setattr(ss, "own_handles", lambda *_a, **_k: set())
    monkeypatch.setenv(ss.OWNER_ENV, DRAIN_OWNER)
    assert ss.main(["gap"]) == 2
    err = capsys.readouterr().err
    assert DRAIN_OWNER in err and "gap" in err and "沒有送" in err
    assert client.calls == [] and not (tmp_path / "scout" / "runs.jsonl").exists()
    assert ss.main(["gap", "--dry-run"]) == 0 and client.calls == []                          # 乾跑不送，照舊可以


def test_post_text_with_unicode_line_separators_stays_one_row(tmp_path: Path) -> None:
    """貼文原文帶 U+2028／U+2029／U+0085 時那一列不得被從中間切開（2026-12-13 回推 537 筆實際撞到 1 筆）。"""
    scout = tmp_path / "scout"
    odd = _cand("u1", "uma", "e1", 3) | {"text": "first\u2028second\u2029third\u0085fourth"}
    ss._append(scout / "candidates.jsonl", odd)  # noqa: SLF001
    ss._append(scout / "candidates.jsonl", _cand("u2", "uma", "e2", 4))  # noqa: SLF001
    rows, bad = ss._read_jsonl(scout / "candidates.jsonl")  # noqa: SLF001
    assert (bad, [r["candidate_id"] for r in rows]) == (0, ["u1", "u2"])
    assert rows[0]["text"] == odd["text"]
    ss.mark(scout, "u1", "yes", by="tester", now=NOW)                                        # 判得到那一筆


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
    # 擋下之後又送成一次（例如上限調高後）：最後一列有結果的不是擋下 → 不亮（佔位不算結果；R2 F8）
    seed_runs(tmp_path, {"at": NOW.isoformat(), "bucket": "one_time", "cost_usd": 0.01, "result": "reserved", "call_id": "c9"},
              {"at": NOW.isoformat(), "bucket": "one_time", "cost_usd": 0.01, "result": "ok", "call_id": "c9"})
    assert "已達上限" not in ss.heartbeat_line(scout_dir=tmp_path / "scout", config_path=config, now=NOW)
    # 每月那一桶上個月被擋，這個月已經重新計：不亮
    seed_runs(tmp_path, {"at": "2026-11-30T23:00:00+00:00", "bucket": "monthly", "cost_usd": 0, "result": "budget_exhausted"})
    assert "已達上限" not in ss.heartbeat_line(scout_dir=tmp_path / "scout", config_path=config, now=NOW)
    # 一條路改記別桶之後，它在舊桶留下的「被擋下」不再亮（2026-12-13：從缺口找在一次性那一桶被擋、之後改記每月）；
    # 還記這一桶的路被擋照亮
    seed_runs(tmp_path, {"at": NOW.isoformat(), "bucket": "one_time", "route": "gap", "cost_usd": 0, "result": "budget_exhausted"})
    assert "已達上限" not in ss.heartbeat_line(scout_dir=tmp_path / "scout", config_path=config, now=NOW)
    seed_runs(tmp_path, {"at": NOW.isoformat(), "bucket": "one_time", "route": "backfill", "cost_usd": 0, "result": "budget_exhausted"})
    assert "**已達上限、停下等你**（一次性）" in ss.heartbeat_line(scout_dir=tmp_path / "scout", config_path=config, now=NOW)
    seed_runs(tmp_path, {"at": NOW.isoformat(), "bucket": "monthly", "route": "gap", "cost_usd": 0, "result": "budget_exhausted"})
    assert "（一次性、每月）" in ss.heartbeat_line(scout_dir=tmp_path / "scout", config_path=config, now=NOW)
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


# ---------------------------------------------------------------- 9D.10：憑證、清單、電表


class NoTokenClient(FakeClient):
    def bearer_token(self) -> str:
        raise XApiError("missing_x_bearer_token")


def test_missing_credential_books_nothing_and_sends_nothing(tmp_path: Path) -> None:
    """9D.10：環境裡沒有 token 時，原本是先佔位、送出時才發現沒有憑證、照最壞記一筆沒發生的花費。憑證不在就不佔位。"""
    client = NoTokenClient()
    session = make_session(tmp_path, client)
    with pytest.raises(ss.CredentialMissing) as caught:
        ss.backfill(session, [EVENT], VOCAB)
    assert "missing_x_bearer_token" in str(caught.value) and "沒有記帳" in str(caught.value)
    assert client.calls == [] and runs(tmp_path) == []
    assert ss.spent(runs(tmp_path), "one_time", now=NOW) == 0
    # 每週那一步：印一行原因、exit 0、不記今天跑過（下次同一批重來）
    weekly = make_session(tmp_path, NoTokenClient(), shadow_accounts=["shadowa"])
    code, lines = ss.weekly(weekly, today=TODAY)
    assert code == 0 and lines == ["⚠ 憑證讀不到、停下等你：X API 憑證讀不到（missing_x_bearer_token）——沒有送、沒有記帳"]
    assert runs(tmp_path) == [] and "last_weekly" not in ss._load_state(tmp_path / "scout")  # noqa: SLF001


def test_default_client_loads_repo_env_without_overriding(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / ".env").write_text("X_BEARER_TOKEN=from-file\n", encoding="utf-8")
    monkeypatch.setattr(ss, "ROOT", tmp_path)
    monkeypatch.setenv("X_BEARER_TOKEN", "placeholder")     # 先設再刪：收尾時 monkeypatch 才會把 .env 載進來的值清掉
    monkeypatch.delenv("X_BEARER_TOKEN")
    assert ss._default_client() is x_api and x_api.bearer_token() == "from-file"  # noqa: SLF001
    monkeypatch.setenv("X_BEARER_TOKEN", "from-shell")                           # 已經在環境裡的不覆蓋
    ss._default_client()  # noqa: SLF001
    assert x_api.bearer_token() == "from-shell"


EVENT_B = {**EVENT, "event_id": "lead:L2#n:oe", "source_id": "L2", "primary_published_at": "2026-10-20"}


def test_plan_picks_events_orders_them_and_keeps_the_mechanical_query(tmp_path: Path) -> None:
    client = FakeClient(total=0)
    session = make_session(tmp_path, client)
    plan = [{"event_id": "lead:L2#n:oe", "query": '"optical engine" (ramp OR yield)'},
            {"event_id": "lead:gone#n:x", "query": "anything"},
            {"event_id": "lead:L1#n:oe"}]
    result = ss.backfill(session, [EVENT, EVENT_B], VOCAB, plan=plan)
    assert result["counts"] == {"no_one_earlier": 2, "plan_event_unknown": 1, "query_overridden": 1}
    assert [c[1]["query"] for c in client.calls] == [
        '"optical engine" (ramp OR yield) -is:retweet',                         # 清單的順序、清單的字（補上 -is:retweet）
        '("Optical Engine" OR "光引擎") AAA -is:retweet']                       # 沒寫 query 的照機械的
    booked = [r for r in runs(tmp_path) if r["result"] == "ok"]
    assert booked[0]["query_mechanical"] == '("Optical Engine" OR "光引擎") AAA -is:retweet'   # 換過的字照記原本那一串
    assert "query_mechanical" not in booked[1]
    assert [r["event_id"] for r in booked] == ["lead:L2#n:oe", "lead:L1#n:oe"]
    # 清單上的字一樣過查詢字那一關
    refused = ss.backfill(make_session(tmp_path, FakeClient()), [EVENT], VOCAB,
                          plan=[{"event_id": "lead:L1#n:oe", "query": "SecretProject optics"}])
    assert refused["counts"] == {"query_overridden": 1, "query_refused": 1}


def test_plan_file_shape_is_checked(tmp_path: Path) -> None:
    good = tmp_path / "plan.json"
    good.write_text(json.dumps([{"event_id": "lead:L1#n:oe", "query": "q", "note": "為什麼換"}]), encoding="utf-8")
    assert ss.load_plan(good)[0]["event_id"] == "lead:L1#n:oe"
    for bad in ({"event_id": "x"}, [{"query": "q"}], [{"event_id": "x", "query": "  "}], [{"event_id": 3}]):
        path = tmp_path / "bad.json"
        path.write_text(json.dumps(bad), encoding="utf-8")
        with pytest.raises(ValueError):
            ss.load_plan(path)


class MeterClient:
    def __init__(self, balance: float, usage: list[int]):
        self.balance, self.usage = balance, usage

    def get_credits(self) -> dict[str, float]:
        return {"total_balance": self.balance, "prepaid_balance": self.balance, "free_balance": 0.0}

    def get_daily_usage(self, days: int) -> list[dict[str, Any]]:
        return [{"date": f"2026-12-{i + 1:02d}", "resources": n} for i, n in enumerate(self.usage)]


def test_meter_prints_balance_usage_and_runway() -> None:
    lines = ss.meter_lines(MeterClient(2.42, [40, 60]), post_price=0.005)
    assert lines[0] == "X API 餘額 $2.42（儲值 $2.42、贈送 $0.00）"
    assert "近 2 天讀了 100 個資源（日均 50；2026-12-01～2026-12-02，UTC 日）：40 60" == lines[1]
    assert lines[2] == "照日均與讀一則 $0.005 粗估：一天約 $0.25，餘額約可再撐 10 天——**該儲值了**"
    assert "該儲值了" not in ss.meter_lines(MeterClient(25.0, [40, 60]), post_price=0.005)[2]     # 100 天：不提醒
    assert ss.meter_lines(MeterClient(1.0, []), post_price=0.005)[-1] == "近 14 天沒有用量紀錄"
    assert len(ss.meter_lines(MeterClient(1.0, [0, 0]), post_price=0.005)) == 2                   # 用量 0：不除以零


def test_cli_meter_reads_without_booking(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                         capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr(ss, "SCOUT_DIR", tmp_path / "scout")
    monkeypatch.setattr(ss, "CONFIG_PATH", write_config(tmp_path, enabled=False, unit_prices_verified=False))
    monkeypatch.setattr(ss, "_default_client", lambda: MeterClient(2.42, [50]))
    assert ss.main(["meter"]) == 0
    assert "X API 餘額 $2.42" in capsys.readouterr().out
    assert not (tmp_path / "scout").exists()                                     # 讀電表不記帳、不建資料夾

    class Down:
        def get_credits(self) -> dict[str, float]:
            raise XApiError("http_503")

    monkeypatch.setattr(ss, "_default_client", lambda: Down())
    assert ss.main(["meter"]) == 1
    assert "電表讀不到：http_503" in capsys.readouterr().err


def test_usage_endpoints_parse_and_refuse_odd_shapes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("X_BEARER_TOKEN", "t")
    seen: list[tuple[str, dict[str, Any], str]] = []

    def fake_get(path: str, params: dict[str, Any], token: str, *, user_agent: str) -> dict[str, Any]:
        seen.append((path, params, user_agent))
        if path == "/usage/credits":
            return {"data": {"free_balance": 0.0, "free_grants": [], "prepaid_balance": 2.42, "total_balance": 2.42}}
        return {"data": {"daily_project_usage": {"project_id": "1", "usage": [
            {"date": "2026-12-02T00:00:00.000Z", "usage": "63"}, {"date": "2026-12-01T00:00:00.000Z", "usage": "72"}]}}}

    monkeypatch.setattr(x_api, "_get", fake_get)
    assert x_api.get_credits() == {"total_balance": 2.42, "prepaid_balance": 2.42, "free_balance": 0.0}
    assert x_api.get_daily_usage(2) == [{"date": "2026-12-01", "resources": 72}, {"date": "2026-12-02", "resources": 63}]
    assert [s[0] for s in seen] == ["/usage/credits", "/usage/tweets"]
    assert all(s[2] == x_api.SCOUT_USER_AGENT for s in seen)                     # 不帶專案名
    monkeypatch.setattr(x_api, "_get", lambda *_a, **_k: {"data": {"total_balance": "n/a"}})
    with pytest.raises(XApiError, match="credits_shape_unexpected"):
        x_api.get_credits()
    with pytest.raises(XApiError, match="usage_days_out_of_range"):
        x_api.get_daily_usage(0)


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

@pytest.mark.parametrize("owner", ["scheduled_drain", "unknown"])
def test_only_daily_can_run_weekly_unattended(tmp_path, monkeypatch, owner):
    monkeypatch.setenv(ss.OWNER_ENV, owner)
    client = FakeClient(timeline=[])
    s = make_session(tmp_path, client, shadow_accounts=["shadowguy"])
    _, lines = ss.weekly(s, today=TODAY)
    assert owner in "".join(lines)
    assert not client.calls and not s.runs_path.exists()
    assert ss._load_state(s.scout_dir) == {}
    monkeypatch.setenv(ss.OWNER_ENV, "interactive")
    monkeypatch.setattr(ss, "SHADOW_MAX_PAGES", 1)
    ss._save_state(s.scout_dir, {"user_ids": {"shadowguy": "42"}})
    client.raise_exc = KeyboardInterrupt()
    with pytest.raises(KeyboardInterrupt):
        ss.weekly(s, today=TODAY)
    monkeypatch.setenv(ss.OWNER_ENV, owner)
    before = ss._load_state(s.scout_dir)
    assert "last_weekly" not in before
    assert owner in "".join(ss.weekly(s, today=TODAY)[1])
    assert ss._load_state(s.scout_dir) == before


def test_first_page_abort_preserves_first_window_for_every_account_next_week(tmp_path):
    handles = list("abcde")
    s = make_session(tmp_path, FakeClient(raise_exc=KeyboardInterrupt()), shadow_accounts=handles)
    ss._save_state(s.scout_dir, {"user_ids": {h: h for h in handles}})
    with pytest.raises(KeyboardInterrupt):
        ss.weekly(s, today=TODAY)
    s.now = lambda: NOW + timedelta(days=7)
    s.client = FakeClient(timeline=[{"id": "210"}])
    ss.weekly(s, today=TODAY + timedelta(days=7))
    starts = [(args["user_id"], args["start_time"]) for _, args in s.client.calls if args["start_time"]]
    assert starts == [(h, "2026-12-07T00:00:00Z") for h in handles]
    assert len(ss.read_shadow_posts(s.scout_dir)[0]) == 5
