"""四份正式 registry 共用的讀版與提交檢查。隔離 fixture 不接正式鎖。"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any, Mapping

from . import writer_lock as lock
from .state_files import STATE_PATHS


class Snapshot(dict):
    """版本跟著讀出的資料走，不寫進 JSON。"""
    path: Path
    revision: bytes | None
    lease_id: str | None


def _formal(path: Path) -> bool:
    dest = path.resolve()
    names = {root / relative for root in (lock._ROOT, lock._PRIMARY) for relative in STATE_PATHS}
    if dest not in names and path.absolute() not in names:
        return False
    lock.require_primary()
    if dest not in names or path.is_symlink():
        raise lock.WriterOwnerRefused("正式 registry 不接受重新導向")
    return True


def _revision(raw: bytes) -> bytes:
    return hashlib.sha256(raw).digest()


def load(path: Path, empty: dict[str, Any]) -> dict[str, Any]:
    # 讀取也允許在開發樹，只有寫入能使用正式持有憑據。
    path = path.resolve()
    formal = path in {lock._PRIMARY / relative for relative in STATE_PATHS}
    current = lock.holder() if formal else None
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        raw = None
    obj = json.loads(raw) if raw is not None else empty
    if not formal or not isinstance(obj, dict):
        return obj
    result = Snapshot(obj)
    result.path = path
    result.revision = _revision(raw) if raw is not None else None
    result.lease_id = (current or {}).get("lease_id")
    return result


def replace(temp: Path | str, path: Path, data: Mapping[str, Any]) -> None:
    """同一個 OS 互斥區裡驗代次、比對讀版再 replace，遲到的舊副本不得覆寫。"""
    if not _formal(path):
        os.replace(temp, path)
        return
    owner = lock.env_owner((lock.INTERACTIVE_OWNER, lock.SCHEDULED_OWNER, lock.DRAIN_OWNER))
    next_revision = _revision(Path(temp).read_bytes())
    with lock._exclusive(lock.LOCK_PATH):
        current = lock.holder()
        if not current or not lock.owns(current, owner):
            raise lock.WriterOwnerRefused("正式 registry 寫入需要本輪有效的 writer lock")
        if (not isinstance(data, Snapshot) or data.path != path.resolve()
                or data.lease_id != current["lease_id"]):
            raise lock.WriterOwnerRefused("需要本輪取得鎖後讀出的原始 registry，拒絕跨輪或無來源快照")
        try:
            revision = _revision(path.read_bytes())
        except FileNotFoundError:
            revision = None
        if revision != data.revision:
            raise lock.WriterOwnerRefused("registry 已被更新，重新讀取與核對後才能提交")
        os.replace(temp, path)
        data.revision = next_revision
