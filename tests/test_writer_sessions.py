"""跨程序驗證，所有鎖與寫入僅能使用隔離目錄。"""
from __future__ import annotations

import multiprocessing
import os
import subprocess
from datetime import timedelta
from pathlib import Path

import pytest

from engine_b import writer_lock as wl


def test_other_interactive_cannot_release(tmp_path, monkeypatch):
    lock = tmp_path / "lock.json"
    monkeypatch.delenv(wl.SESSION_ENV, raising=False)
    monkeypatch.setenv("CODEX_THREAD_ID", "first")
    first = wl.acquire("interactive", path=lock)
    monkeypatch.setenv("CODEX_THREAD_ID", "second")
    assert not wl.release("interactive", path=lock)
    with pytest.raises(wl.WriterLockHeld):
        wl.acquire("interactive", path=lock)
    with pytest.raises(wl.WriterLockHeld), wl.hold("interactive", path=lock):
        pytest.fail()
    monkeypatch.setenv("CODEX_THREAD_ID", "first")
    assert wl.acquire("interactive", path=lock)["lease_id"] == first["lease_id"]
    assert wl.release("interactive", path=lock)


def _race(path, role, key, barrier, queue, runs):
    for n in range(runs):
        barrier.wait(30)
        try:
            lease = wl.acquire(role, path=path, key=key)
        except wl.WriterLockHeld:
            lease = None
        queue.put((n, bool(lease)))
        barrier.wait(30)
        if lease:
            assert wl.release(role, path=path, key=key, lease_id=lease["lease_id"])


@pytest.mark.parametrize("other", ["interactive", "scheduled_drain"])
def test_two_real_processes_exactly_one_winner(tmp_path, other):
    ctx = multiprocessing.get_context("spawn")
    barrier = ctx.Barrier(2)
    results = ctx.Queue()
    path = tmp_path / "race.json"
    runs = 100
    workers = [ctx.Process(target=_race, args=(path, role, str(i), barrier, results, runs))
               for i, role in enumerate(("interactive", other))]
    for proc in workers:
        proc.start()
    try:
        rows = [results.get(timeout=40) for _ in range(runs * 2)]
        for proc in workers:
            proc.join(30)
            assert proc.exitcode == 0
        assert sorted(rows) == [(i, result) for i in range(runs) for result in (False, True)]
        assert not path.exists()
    finally:
        for proc in workers:
            if proc.is_alive():
                proc.terminate()
                proc.join(5)


@pytest.fixture()
def primary(tmp_path, monkeypatch):
    root = tmp_path / "fixture"
    (root / ".git").mkdir(parents=True)
    for key in ("_ROOT", "_PRIMARY"):
        monkeypatch.setattr(wl, key, root)
    monkeypatch.setattr(wl, "LOCK_PATH", root / "library/leads/.writer_lock.json")
    monkeypatch.setenv(wl.SESSION_ENV, "my-session")
    for env in (wl.OWNER_ENV, wl.BORROW_ENV, wl.FINALIZE_ENV):
        monkeypatch.delenv(env, raising=False)
    return root


def test_registry_rejects_stale_snapshots_and_other_checkout(primary, monkeypatch):
    from engine_b.state_files import STATE_PATHS
    owner = wl.INTERACTIVE_OWNER
    for relative, (load, save) in zip(STATE_PATHS, _registry_io(), strict=True):
        path = primary / relative
        before = load(path)
        first = wl.acquire(owner)
        with pytest.raises(wl.WriterOwnerRefused):
            save(before, path)
        fresh, stale = load(path), load(path)
        fresh["x"] = 1
        save(fresh, path)
        with pytest.raises(wl.WriterOwnerRefused):
            save(stale, path)
        fresh["x"] = 2
        save(fresh, path)
        assert wl.release(owner)
        second = wl.acquire(owner)
        assert not wl.release(owner, lease_id=first["lease_id"])
        assert first["lease_id"] != second["lease_id"]
        with pytest.raises(wl.WriterOwnerRefused):
            save(fresh, path)
        with monkeypatch.context() as mp:
            mp.setattr(wl, "_ROOT", primary.parent)
            with pytest.raises(wl.WriterOwnerRefused):
                save(load(path), path)
        assert wl.release(owner)
        assert load(path)["x"] == 2


def _registry_io():
    from engine_b import event_watch, hypotheses, leads, todo
    return ((leads.load, leads.save), (todo.load, todo.save),
            (event_watch.load_watches, event_watch.save_watches),
            (hypotheses.load_store, hypotheses.save_store))


def _interrupt_before_replace(root, index):
    """子程序在寫好副本、正式換檔前中斷，刻意不執行 finally。"""
    from engine_b import registry_io
    from engine_b.state_files import STATE_PATHS
    wl._PRIMARY = wl._ROOT = root
    wl.LOCK_PATH = root / "library/leads/.writer_lock.json"
    path = root / STATE_PATHS[index]
    load, save = _registry_io()[index]
    data = load(path)
    data["unfinished"] = True
    registry_io.replace = lambda *_: os._exit(73)
    save(data, path)


def test_interrupted_registry_never_stages_private_copy_or_blocks_retry(primary, monkeypatch):
    from engine_b.state_files import STATE_PATHS
    from scripts import writer_guard

    # 獨立 Git 目錄，保留正式 .gitignore。只忽略測試目錄裡未提交的規則本身。
    for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR"):
        monkeypatch.delenv(name, raising=False)
    subprocess.run(["git", "init", "-q", "--template="], cwd=primary, check=True)
    (primary / ".gitignore").write_bytes((Path(__file__).resolve().parents[1] / ".gitignore").read_bytes())
    (primary / ".git/info").mkdir(exist_ok=True)
    (primary / ".git/info/exclude").write_text("/.gitignore\n", encoding="utf-8")
    monkeypatch.setattr(writer_guard, "ROOT", primary)
    copies = {}
    for i, (relative, (load, save)) in enumerate(zip(STATE_PATHS, _registry_io(), strict=True)):
        path = primary / relative
        with wl.hold(wl.INTERACTIVE_OWNER):
            save(load(path), path)
            original = path.read_bytes()
            child = multiprocessing.get_context("spawn").Process(
                target=_interrupt_before_replace, args=(primary, i))
            child.start()
            child.join(20)
            if child.is_alive():
                child.terminate()
                child.join()
            assert child.exitcode == 73
        assert path.read_bytes() == original
        [copy] = set(path.parent.glob("*.tmp")) - copies.keys()
        copies[copy] = copy.read_bytes()
        assert b'"unfinished": true' in copies[copy]
        with wl.hold(wl.INTERACTIVE_OWNER):
            new = load(path)
            assert "unfinished" not in new
            new["retry"] = True
            save(new, path)
        assert load(path)["retry"]
    assert {p: p.read_bytes() for p in path.parent.glob("*.tmp")} == copies
    assert writer_guard._dirty_entries() == []
    assert not subprocess.run(["git", "add", "--dry-run", "--", "library/leads"],
                              cwd=primary, capture_output=True, check=True).stdout
    # 舊匿名殘檔、人工草稿及碰巧同名的目錄仍要擋。
    names = ["tmpfc48n698.tmp", ".event_watches.json.research.tmp", "work.py",
             ".event_watches.json.stage-12345678.tmp/inside.md"]
    for name in names:
        other = primary / "library/leads" / name
        other.parent.mkdir(exist_ok=True)
        other.write_text("pending", encoding="utf-8")
    assert set(writer_guard._dirty_entries()) == {("??", "library/leads/" + n) for n in names}


def test_delegated_child_cannot_drop_or_recreate_outer_lease(primary, monkeypatch):
    from engine_b import leads
    key = "per-run-parent-secret"
    token = wl.borrow_key(key)
    owner = wl.DRAIN_OWNER
    lease = wl.acquire(owner, key=key)
    assert token not in str(lease) and key not in str(lease)
    monkeypatch.setenv(wl.BORROW_ENV, token)
    monkeypatch.setenv(wl.OWNER_ENV, owner)
    with wl.hold(owner) as acquired:
        assert not acquired
        assert wl.acquire(owner) == lease
        path = primary / "library/leads/pending_leads.json"
        leads.save(leads.load(path), path)
        assert not wl.release(owner)
    assert wl.release(owner, key=key)
    with pytest.raises(wl.WriterLockHeld):
        wl.acquire(owner)
    wl.acquire(owner, key="next")
    with pytest.raises(wl.WriterLockHeld):
        wl.acquire(owner)
    assert not wl.release(owner, key=key)


def test_expired_writer_after_recovery_cannot_commit(primary, monkeypatch):
    from engine_b import leads
    owner = wl.INTERACTIVE_OWNER
    path = primary / "library/leads/pending_leads.json"
    wl.acquire(owner)
    data = leads.load(path)
    future = wl._now() + timedelta(days=1)
    monkeypatch.setattr(wl, "_now", lambda: future)
    with pytest.raises(wl.WriterOwnerRefused):
        leads.save(data, path)
    wl.recover(wl.fingerprint(), "舊程序已退出、確認尚未落地")
    wl.acquire(owner)
    with pytest.raises(wl.WriterOwnerRefused):
        leads.save(data, path)
    assert not path.exists()


def test_finalizer_does_not_mark_foreign_run(primary, monkeypatch):
    from scripts.finalize_daily_state import finalize_daily_state
    wl.acquire(wl.SCHEDULED_OWNER, key="new")
    monkeypatch.setenv(wl.FINALIZE_ENV, "old")
    marker = primary / "marker"
    result = finalize_daily_state(primary, lock_path=wl.LOCK_PATH, marker_path=marker)
    assert result["status"] == "writer_refused"
    assert not marker.exists() and wl.holder()


def test_missing_renewal_cannot_claim_a_new_lease(tmp_path):
    with pytest.raises(wl.WriterLockHeld):
        wl.acquire("scheduled", key="old", path=tmp_path / "lock", renew_only=True)


def test_ledger_and_long_lived_client_cannot_follow_a_reacquired_handle(primary, monkeypatch):
    ledger = primary / "library/notes.jsonl"
    owner = wl.INTERACTIVE_OWNER
    with pytest.raises(wl.WriterOwnerRefused), wl.append_ledger(ledger):
        pytest.fail()
    wl.acquire(owner)
    with wl.append_ledger(ledger) as f:
        f.write("one\n")
    # 模擬同對話另一程序先放後取，舊程序記住的憑據仍屬前一輪。
    with monkeypatch.context() as mp:
        mp.setattr(wl, "_BOUND", {})
        assert wl.release(owner)
        wl.acquire(owner)
    assert not wl.release(owner)
    with pytest.raises(wl.WriterOwnerRefused), wl.append_ledger(ledger):
        pytest.fail()
    assert ledger.read_text() == "one\n"


def test_daily_children_use_distinct_capabilities(primary, monkeypatch):
    from crons.daily_task import DailyRun
    from scripts.finalize_daily_state import finalize_daily_state
    run = DailyRun(root=primary, out_dir=primary / "heartbeat", lock_path=wl.LOCK_PATH)
    owner = wl.SCHEDULED_OWNER
    with pytest.raises(wl.WriterLockHeld):
        wl.acquire(owner)
    wl.acquire(owner, key=run._writer_key)
    run.lock_ok = True
    child, final = run._child_env(), run._child_env(finalizer=True)
    assert wl.FINALIZE_ENV not in child and wl.BORROW_ENV not in final
    monkeypatch.setenv(wl.OWNER_ENV, owner)
    monkeypatch.setenv(wl.BORROW_ENV, child[wl.BORROW_ENV])
    assert wl.require_writer()["owner"] == owner
    marker = primary / "marker"
    def finish():
        return finalize_daily_state(primary, lock_path=wl.LOCK_PATH, marker_path=marker)
    assert finish()["status"] == "writer_refused" and not marker.exists()
    monkeypatch.delenv(wl.BORROW_ENV)
    monkeypatch.setenv(wl.FINALIZE_ENV, final[wl.FINALIZE_ENV])
    assert finish()["status"] == "state_invalid"  # 空白 fixture
    assert marker.exists() and not wl.holder()


def test_harvest_cannot_open_its_own_scheduled_lock(primary, monkeypatch):
    from crons import harvest_leads
    monkeypatch.setattr("sys.argv", ["harvest_leads", "--leads",
                                    str(primary / "library/leads/pending_leads.json")])
    assert harvest_leads.main() == 3
    assert not wl.holder()


@pytest.mark.parametrize("missing", ["proof", "delegate", "lease_id", "renewed_at", "version",
                                     "owner", "acquired_at", "expires_at"])
def test_incomplete_v2_lock_cannot_be_borrowed_and_can_be_recovered(primary, missing):
    lease = wl.acquire(wl.INTERACTIVE_OWNER)
    del lease[missing]
    wl._write_lock(lease, wl.LOCK_PATH)
    assert wl.is_stale(wl.holder())
    assert not wl.release(wl.INTERACTIVE_OWNER)
    with pytest.raises(wl.WriterLockHeld):
        wl.acquire(wl.INTERACTIVE_OWNER)
    assert wl.recover(wl.fingerprint(), "確認測試程序停止").exists()


def test_old_format_does_not_look_like_a_damaged_v2_lock(primary):
    old = {"owner": "scheduled", "expires_at": (wl._now() + timedelta(hours=1)).isoformat()}
    wl._write_lock(old, wl.LOCK_PATH)
    assert not wl.is_stale(old)
    with pytest.raises(wl.WriterOwnerRefused):
        wl.recover(wl.fingerprint(), "不應接手未到期的舊格式鎖")


@pytest.mark.parametrize("scheduled", [False, True])
def test_alternate_document_root_cannot_authorize_neo4j(primary, monkeypatch, scheduled):
    from intake import application
    from loader import edge_resolution as edges
    alt = primary.parent / "other"
    if scheduled:
        monkeypatch.setenv(wl.OWNER_ENV, wl.DRAIN_OWNER)
        monkeypatch.setenv(wl.BORROW_ENV, wl.borrow_key("parent"))
        wl.acquire(wl.DRAIN_OWNER, key="parent")
        assert wl.require_writer()["owner"] == wl.DRAIN_OWNER
    def forbidden(*args, **kwargs):
        pytest.fail("未經授權不可開始操作")
    monkeypatch.setattr(application, "_prepare_extraction_impl", forbidden)
    monkeypatch.setattr(application, "_driver", forbidden)
    monkeypatch.setattr(edges, "_driver", forbidden)
    with pytest.raises(wl.WriterOwnerRefused):
        application._load_extraction_impl("{}", "repo_full", "test", root=alt)
    with pytest.raises(wl.WriterOwnerRefused):
        application._apply_research_action_impl("ra_"+"a"*32, "b"*64, root=alt, load_document=forbidden)
    with pytest.raises(wl.WriterOwnerRefused):
        edges.project_graph(None, alt)
    with pytest.raises(wl.WriterOwnerRefused):
        edges.project_edge_keys(None, ["a"], alt)
    for args in (["project"], ["approve", "test", "--approved-by", "test", "--approved-at", "today"]):
        monkeypatch.setattr("sys.argv", ["edge_resolution", *args])
        with pytest.raises(wl.WriterOwnerRefused):
            edges.main()
    assert not alt.exists()
