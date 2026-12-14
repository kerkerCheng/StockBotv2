"""有包的線索不停放（2026-12-14 使用者「改吧」）。

事發：[1048] 的來源線索被排程從 researching 直接停放（包已備好、等核准），complete-ra 把停放讀成「我們決定不要」拒收；
同日盤點另有 Tower 7 月 6-K 那則——包早已入圖，線索停放。停放只留給沒有包的線索：寫入端擋、存量由
`reconcile_action_leads` 改回包決定的那一站、Lifecycle 稽核數存量（應恆為 0）。
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from crons import daily_brief
from engine_b import leads, todo_ledger

RA_OPEN = "ra_" + "a" * 32
RA_PUSHED = "ra_" + "b" * 32
RA_DROPPED = "ra_" + "c" * 32


def _pool(ref_id: str, *, n: int, resolution: str | None = None) -> dict:
    return {"n": n, "type": "ra_admission", "ref_id": ref_id, "resolution": resolution}


POOL = [_pool(RA_OPEN, n=1048), _pool(RA_DROPPED, n=1047, resolution="drop")]
STATES = {RA_OPEN: "pushed", RA_PUSHED: "pushed", RA_DROPPED: "partial"}


def _facts(ra: str):
    return STATES.get(ra), list(POOL)


@pytest.fixture
def facts(monkeypatch):
    monkeypatch.setattr(leads, "_action_facts", _facts)


def _researching(store: dict, url: str) -> str:
    lead_id, _ = leads.register(store, source="mops:3711", url=url, title="日月光投控重訊")
    leads.triage(store, lead_id, go=True, tier=1, reason="具名買方")
    leads.advance(store, lead_id, "researching")
    return lead_id


# --- 判法 ------------------------------------------------------------------

@pytest.mark.parametrize("ra,state,pool,expected", [
    (RA_OPEN, "pushed", POOL, ("awaiting", "action_prepared", 1048)),      # ① 待辦池未結：先等 complete-ra
    (RA_PUSHED, "pushed", POOL, ("in_graph", "applied", None)),            # ② 已入圖、池裡沒有（7 月那種）
    (RA_DROPPED, "partial", POOL, None),                                   # ③ 你 drop 了：沒有包
    ("ra_" + "d" * 32, "ready", [], ("awaiting", "action_prepared", None)),  # ④ prepare 完、還沒鑄號
    ("ra_" + "e" * 32, "expired", [], None),                               # ⑤ 過期
    ("ra_" + "f" * 32, None, [], None),                                    # ⑤ 讀不到
])
def test_live_action_binding_reads_only_the_package_state_and_the_pool(ra, state, pool, expected) -> None:
    got = leads.live_action_binding({"research_action_id": ra}, action_state=state, pool_items=pool)
    assert (None if got is None else (got["where"], got["target"], got["pq2"])) == expected


def test_no_package_no_binding() -> None:
    assert leads.live_action_binding({}, action_state="pushed", pool_items=POOL) is None


# --- 寫入端 ----------------------------------------------------------------

def test_parking_a_lead_whose_package_awaits_approval_is_refused(facts) -> None:
    """[1048] 的形狀：包在待辦池等核准，停放被擋、指路到 action_prepared。"""
    store = leads.empty_store()
    lead_id = _researching(store, "https://mops/1048")
    with pytest.raises(leads.LeadStateError, match="action_prepared") as exc:
        leads.advance(store, lead_id, "parked", ref={"research_action_id": RA_OPEN,
                                                     "trace_status": "original_obtained",
                                                     "parked_reason": "三段都做完"})
    assert "[1048]" in str(exc.value)
    assert store["leads"][lead_id]["status"] == "researching", "擋下就不得寫進任何東西"


def test_parking_a_lead_whose_package_is_in_graph_is_refused(facts) -> None:
    """Tower 7 月 6-K 的形狀：包早已入圖，停放被擋、指路到 reconcile。"""
    store = leads.empty_store()
    lead_id = _researching(store, "https://edgar/tsem")
    store["leads"][lead_id]["refs"]["research_action_id"] = RA_PUSHED
    with pytest.raises(leads.LeadStateError, match="reconcile-action-leads"):
        leads.advance(store, lead_id, "parked", ref={"trace_status": "original_obtained"})


def test_parking_after_the_package_was_dropped_still_works(facts) -> None:
    """你 drop 掉的包＝沒有包：照樣能停放（帳上現有一則這種，這條擋寫錯最先壞的就是它）。"""
    store = leads.empty_store()
    lead_id = _researching(store, "https://mops/1047")
    leads.advance(store, lead_id, "parked", ref={"research_action_id": RA_DROPPED,
                                                 "trace_status": "original_obtained"})
    assert store["leads"][lead_id]["status"] == "parked"


def test_parking_without_a_package_does_not_look_anything_up(monkeypatch) -> None:
    def boom(_ra):
        raise AssertionError("沒有 research_action_id 就不該查包")

    monkeypatch.setattr(leads, "_action_facts", boom)
    store = leads.empty_store()
    lead_id = _researching(store, "https://x/plain")
    leads.advance(store, lead_id, "parked", ref={"trace_status": "not_pursued"})
    assert store["leads"][lead_id]["status"] == "parked"


def test_preparing_the_package_is_still_the_way_forward(facts) -> None:
    store = leads.empty_store()
    lead_id = _researching(store, "https://mops/ok")
    leads.advance(store, lead_id, "action_prepared", ref={"research_action_id": RA_OPEN})
    leads.advance(store, lead_id, "applied")
    assert store["leads"][lead_id]["status"] == "applied"


# --- 存量：改回包決定的那一站 ----------------------------------------------

def _parked_with(store: dict, url: str, ra: str) -> str:
    lead_id, _ = leads.register(store, source="s", url=url, title="t")
    lead = store["leads"][lead_id]
    lead["status"] = "parked"   # 寫入端已擋：存量只能直接造
    lead["refs"].update({"research_action_id": ra, "parked_reason": "三段都做完"})
    return lead_id


def test_reconcile_moves_each_parked_lead_to_the_station_its_package_says() -> None:
    store = leads.empty_store()
    awaiting = _parked_with(store, "https://mops/1048", RA_OPEN)
    in_graph = _parked_with(store, "https://edgar/tsem", RA_PUSHED)
    dropped = _parked_with(store, "https://mops/1047", RA_DROPPED)

    result = leads.reconcile_action_leads(store, facts=_facts, at="2026-12-14T10:30:00+00:00")

    status = {lid: store["leads"][lid]["status"] for lid in (awaiting, in_graph, dropped)}
    assert status == {awaiting: "action_prepared", in_graph: "applied", dropped: "parked"}
    assert result["examined"] == 3 and len(result["moved"]) == 2
    moved = store["leads"][awaiting]
    assert moved["transitions"][-1] == {"at": "2026-12-14T10:30:00+00:00", "from": "parked",
                                        "to": "action_prepared", "via": leads.RECONCILE_VIA}
    assert moved["reconciled"][-1]["pq2"] == 1048
    assert moved["refs"]["parked_reason"] == "三段都做完", "原本的停放理由照留"
    # 改到已備包的，接著照常結案（action_prepared → applied 是表上的路）
    leads.advance(store, awaiting, "applied")
    assert leads.reconcile_action_leads(store, facts=_facts)["moved"] == [], "第二次跑什麼都不動"


def test_reconciled_moves_are_bookkeeping_not_research() -> None:
    """改站不是研究到終局（L14-5）：待做清單的處理數與每日訊息①都不把它算進去。"""
    now = datetime(2026, 12, 14, 12, tzinfo=timezone.utc)
    moment = (now - timedelta(hours=1)).isoformat()

    def store_with(move: dict | None) -> dict:
        store = leads.empty_store()
        lead_id, _ = leads.register(store, source="s", url="https://x/1", title="t")
        lead = store["leads"][lead_id]
        lead["status"] = "action_prepared"
        lead["refs"]["research_action_id"] = RA_OPEN
        if move:
            lead["transitions"] = [move]
        return store

    bookkeeping = {"at": moment, "from": "researching", "to": "action_prepared", "via": leads.RECONCILE_VIA}
    research = {"at": moment, "from": "researching", "to": "action_prepared"}
    window = {"since": now - timedelta(days=1), "until": now, "watches": []}
    assert todo_ledger.terminal_counts(leads_store=store_with(bookkeeping), **window)["todo.leads"] == 0
    assert todo_ledger.terminal_counts(leads_store=store_with(research), **window)["todo.leads"] == 1
    assert (daily_brief.processing_lines(store_with(bookkeeping), now=now, hours=24, held=0)
            == daily_brief.processing_lines(store_with(None), now=now, hours=24, held=0))
    assert (daily_brief.processing_lines(store_with(research), now=now, hours=24, held=0)
            != daily_brief.processing_lines(store_with(None), now=now, hours=24, held=0))
