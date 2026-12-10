"""每檔閉環的 I/O 收集端（alpha/providers 是 alpha 底下唯一准碰外部世界的子套件）。

讀幾個來源，各自 fail-soft：analyst view artifact（必要）、Engine C 基期觀測（選）、structure_table state＋registry（選）、
候選板 state（選；閉環母體要的邊緣判定、持有、候選狀態）、thesis lifecycle（選）、敘事 ledger（選；短檢查日）。
⚠ 2026-10-07（Phase 7 Step 7.0g-2）：EPS 共識那一份退役（兩條 EPS 排序是 Phase 0 殭屍）；加閉環母體的取數。
純函式（終局、排序、摘要）住 `alpha/closure.py`；本檔只負責把資料送進去。
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from alpha.closure import (
    BacklogRow,
    SHORT_CHECK_DAYS,
    _base_observation_tickers,
    _sector_and_structure_edge,
    deferred_tickers,
    pending_admission_focus,
    pending_cohort_members,
    population_for,
    row_from_artifact,
)


def collect_backlog(*, artifact_dir: Path | None = None, state_dir: Path | None = None,
            conn: Any = None) -> tuple[list[BacklogRow], list[str]]:
    """讀 artifact（必要）＋基期觀測（選）＋結構表的產業、結構邊與供貨座位（選）＋閉環母體的輸入（選）。回 (rows, notes)。"""
    from webapp.store import ArtifactStore, StateArtifactStore, resolve_state_dir

    notes: list[str] = []
    store = ArtifactStore(artifact_dir)
    rows: list[BacklogRow] = []
    for ticker, payload, _fresh, reason in store.read_all():
        if payload is None:
            notes.append(f"{ticker} artifact 壞掉：{reason}")
            continue
        rows.append(row_from_artifact(ticker, payload, today=date.today()))
    if not rows:
        return [], notes + ["尚無 materialized analyst view（python -m webapp materialize --registry-listed）"]

    # 基期觀測：Engine C。讀不到時留 None（＝「未讀到」），不是 False——False 會把整批推到最後面（L12）。
    base_obs: frozenset[str] | None = None
    try:
        if conn is None:
            from engine_c.db import get_conn

            conn = get_conn()
        base_obs = _base_observation_tickers(conn)
    except Exception as exc:  # noqa: BLE001
        notes.append(f"Engine C 基期觀測讀不到：{type(exc).__name__}")

    # 目標期間是不是已經結束（＝財報空窗）**現在由 `row_from_artifact` 自己判**（2026-09-19）：
    # artifact 的 `headline.context.period_end` 就是那一格，而它與共識 `0y` 的期末實測
    # **73/73 相同、0 例外**。先前這裡另查一次 Engine C，等於同一個分類有兩份實作——
    # 而 APP 端拿不到這一份，於是「等財報」在 APP 變成「還沒做」（L16）。
    # ⚠ **時鐘仍然住在這一層**：`row_from_artifact` 只在收到 `today` 時才判，純函式不看時鐘。

    # 產業與結構邊：structure_table state ＋ registry ＋ config/sector_anchors.json（錨→產業的 SSOT）
    sector_edge: dict[str, tuple[str | None, bool]] = {}
    seats: frozenset[str] | None = None
    state_store = StateArtifactStore(resolve_state_dir(artifact_dir, state_dir))
    try:
        payload, _fresh = state_store.read("structure_table")
        from identity import get_registry

        sector_edge = _sector_and_structure_edge(payload, get_registry(), _anchor_to_sector())
        seats = supply_seats(payload, get_registry())
        newer = seats_older_than_graph(payload.get("generated_at"))
        if newer is not None:
            seats = None
            notes.append(f"座位表（structure_table {payload.get('generated_at')}）比最近一次寫圖（{newer.isoformat(timespec='minutes')}）舊——"
                         "座位當讀不到、全部留在母體；先跑 python -m webapp materialize --structure-table")
    except Exception as exc:  # noqa: BLE001
        notes.append(f"structure_table state 讀不到：{type(exc).__name__}")

    # 閉環母體的輸入（7.0g-2）：候選板（邊緣判定、持有、候選狀態）＋ thesis lifecycle。讀不到 → 該格 None → 留在母體。
    board: dict[str, dict[str, Any]] = {}
    board_day: str | None = None
    try:
        cand, _fresh = state_store.read("candidates")
        board, board_day = board_inputs(cand)
    except Exception as exc:  # noqa: BLE001
        notes.append(f"候選板 state 讀不到，本輪閉環母體照舊（全部留在母體）：{type(exc).__name__}")
    thesis: frozenset[str] | None = None
    try:
        from engine_b.routine_config import DEFAULT_LIFECYCLE, lifecycle_tickers

        thesis = frozenset(str(x).upper() for x in lifecycle_tickers(DEFAULT_LIFECYCLE))
    except Exception as exc:  # noqa: BLE001
        notes.append(f"thesis lifecycle 讀不到：{type(exc).__name__}")
    today = date.today()

    # pq2 的使用者 defer：讀結構化欄位，讀不到就是空集合（不猜、不 parse 標題）
    deferred: frozenset[str] = frozenset()
    try:
        from engine_b.todo import load as load_pool
        from identity import get_registry

        registry = get_registry()      # 讀不到 → 三格整批不套、寫進 notes（不讓每一家各自安靜地回 None）

        def _resolve(company_id: str) -> str | None:
            return _research_ticker(company_id, registry)

        pool = load_pool()
        deferred = deferred_tickers(pool, _resolve)
        # 等主題組（failure log #26／#114）：還沒落地的組提案點名的檔——成員與排除名單（沒寫過敘事的才算，見下面）
        pending_cohort = pending_cohort_members(pool, _resolve)
        # 等入圖（failure log #51）：短檢查結論①的 ra_admission 還在 pq2——⑤「邊緣卻沒敘事」讀同一份（pending_admission_tickers）
        pending_admission = pending_admission_tickers(pool, registry)
    except Exception as exc:  # noqa: BLE001
        pending_cohort, pending_admission = {}, {}
        notes.append(f"pq2 待辦池讀不到，本輪不套「使用者已 defer」「等主題組」「等入圖」：{type(exc).__name__}")

    enriched: list[BacklogRow] = []
    for r in rows:
        awaiting = r.awaiting_report_since      # 已由 row_from_artifact 判好，這裡只照抄
        sector, has_edge = sector_edge.get(r.ticker.upper(), (None, (False if sector_edge else None)))
        info = board.get(r.ticker.upper()) or {}
        edge_info = info.get("edge") or {}
        population, code = population_for(
            held=info.get("held") if board else None,
            has_thesis=(None if thesis is None else r.ticker.upper() in thesis),
            candidate_state=info.get("candidate_state"),
            edge_state=info.get("edge_state"),
            has_seat=(None if seats is None else r.ticker.upper() in seats),
            edge_pending=info.get("edge_pending"),
            buyable=(info.get("access") or {}).get("buyable"),
            hard_gate_enabled=edge_info.get("hard_gate_enabled", True),
            is_mega_anchor=bool(edge_info.get("is_mega_anchor", False)))
        reason, due = population_detail(population, code, info, board_day=board_day,
                                        last_brief=_last_brief_day(r.ticker) if population == "edge_no_seat" else None,
                                        today=today)
        # 組要在第一份敘事之前定義（plan 7.1 ④）：已經寫過 v2 敘事的檔不受影響（之後的重寫不是「第一份」）
        cohort_n = pending_cohort.get(r.ticker.upper())
        if cohort_n is not None and _last_brief_day(r.ticker) is not None:
            cohort_n = None
        enriched.append(BacklogRow(
            ticker=r.ticker, readiness=r.readiness, open_panels=r.open_panels, settled_panels=r.settled_panels,
            absence_kinds=r.absence_kinds,
            sector=sector, has_structure_edge=has_edge,
            has_base_observation=(None if base_obs is None else r.ticker.upper() in base_obs),
            user_deferred=r.ticker.upper() in deferred,
            awaiting_report_since=awaiting,
            generated_at=r.generated_at,
            population=population, population_reason=reason, short_check_due=due,
            awaiting_cohort=cohort_n,
            awaiting_admission=(pending_admission.get(r.ticker.upper()) if population == "edge_no_seat" else None),
        ))
    return enriched, notes


def first_narrative_awaiting_cohort(ticker: str) -> int | None:
    """這一檔還沒有任何 v2 敘事、而且被一個還沒落地的主題組提案點名（成員或排除名單）→ 那個 pq2 編號；否則 None
    （failure log #26／#114）。

    敘事寫入端（`python -m alpha brief <T> --add`）與閉環佇列讀同一份資料（`alpha.closure.pending_cohort_members`）。
    待辦池讀不到 → None（不擋；佇列那一端同樣照舊——讀不到不是「組已落地」，但擋寫入要有收據）。
    """
    if _last_brief_day(ticker) is not None:
        return None
    try:
        from engine_b.todo import load as load_pool

        return pending_cohort_members(load_pool(), _research_ticker).get(str(ticker).upper())
    except Exception:  # noqa: BLE001
        return None


def pending_admission_tickers(pool: Any, registry: Any = None) -> dict[str, int]:
    """等入圖（failure log #51）：還沒結案的 `ra_admission` focus 的那一檔 → pq2 編號。閉環佇列與 ⑤「邊緣卻沒敘事」
    （`engine_b.todo_ledger`）讀這一份（L16；2026-11-04 300757.SZ：⑤ 照舊叫人寫一份要等入圖才寫得了的敘事）。
    focus 讀 RA 紀錄的 `payload.focus_company_id` 再查名冊；讀不到那一號就不算（不猜）。
    被 `prepare --supersedes` 取代的那一號也不算——apply 會拒收它（2026-12-05：[1025] 被 [1027] 取代，⑤ 註記照舊印 [1025]）。"""
    from intake.actions import read_action

    def _focus_ticker(ref_id: str) -> str | None:
        try:
            action = read_action(ref_id)
            if (action.get("superseded_by") or {}).get("action_id"):
                return None
            return _research_ticker(str(action["payload"].get("focus_company_id") or ""), registry)
        except Exception:  # noqa: BLE001
            return None

    return pending_admission_focus(pool, _focus_ticker)


def _research_ticker(company_id: str, registry: Any = None) -> str | None:
    """名冊的 research ticker；讀不到回 None（那一家就不算，不猜）。`collect_backlog` 先讀好名冊再傳進來。"""
    try:
        if registry is None:
            from identity import get_registry

            registry = get_registry()
        return getattr(registry.company(company_id), "research_ticker", None)
    except Exception:  # noqa: BLE001
        return None


#: 寫圖的落點：入圖收據（graph-complete 時寫）與圖遷移紀錄。檔案 mtime＝寫圖完成的時間。
_GRAPH_WRITE_DIRS: tuple[Path, ...] = (
    Path(__file__).resolve().parents[2] / "library" / "private" / "intake_state",
    Path(__file__).resolve().parents[2] / "library" / "private" / "graph_migrations",
)


def seats_older_than_graph(generated_at: Any, dirs: tuple[Path, ...] = _GRAPH_WRITE_DIRS) -> datetime | None:
    """座位表（structure_table）產生之後又寫過圖 → 回最近一次寫圖時間；否則 None。

    事發 2026-10-17（failure log #77）：daily 05:46 算的座位表撐到晚上，[773][774] 入圖讓 PWIL、Ligent 有了座位，
    閘門卻照舊表把它們判「邊緣沒座位」、印 closed——state 的新鮮度只看產生多久，不看之後有沒有寫圖。
    產生時間讀不出來也算過期（往留在母體那邊倒，INV-3）。
    """
    stamps = [p.stat().st_mtime for d in dirs if d.is_dir() for p in d.glob("*.json")]
    if not stamps:
        return None
    latest = datetime.fromtimestamp(max(stamps), tz=timezone.utc)
    try:
        generated = datetime.fromisoformat(str(generated_at))
    except ValueError:
        return latest
    if generated.tzinfo is None:
        generated = generated.replace(tzinfo=timezone.utc)
    return latest if latest > generated else None


def supply_seats(structure_payload: Any, registry: Any) -> frozenset[str]:
    """結構表上**供給側**有座位的 research ticker：`relation == "supplies_to"` 的列（7.0g-2）。

    `depends_on`／`constrained_by` 是買方那一側，不算座位；`develops`／`invests_in` 結構表本來就不收
    （只有開發中或只有投資邊的公司會落到「邊緣沒座位」，由短檢查分辨，plan §6b 的 L11-6 ④）。
    供貨目標（`bottleneck`＝邊的 dst）是公司的也不算：座位是坐在層或插槽上，判準只有 `is_seat_edge` 一份（L16）——
    2026-11-11 267270.KS 只有供 PSI、ERock 的公司對公司邊，閉包留它在母體、讀圖面板卻永遠補不上（L17 當下修）。
    """
    from alpha.providers.structure_readings import is_seat_edge

    out: set[str] = set()
    for row in (structure_payload or {}).get("rows") or ():
        if row.get("relation") != "supplies_to":
            continue
        if not is_seat_edge(str(row.get("company_id") or ""), "supplies_to", str(row.get("bottleneck") or "")):
            continue
        ticker = registry.research_ticker(str(row.get("company_id") or ""))
        if ticker:
            out.add(str(ticker).upper())
    return frozenset(out)


def board_inputs(candidates_payload: Any) -> tuple[dict[str, dict[str, Any]], str | None]:
    """候選板 artifact → `{ticker: {held, candidate_state, edge_state, edge}}`（7.0g-2）。**照抄 artifact，不重算**（L16）。

    候選狀態取列所在的組（open／missing／pass／held）；附組（例：邊緣量不到）的列取它宣告的狀態（照讀法——舊的等回落是 open）。
    沒有敘事那幾檔（`no_narrative`）只有邊緣判定。
    """
    payload = candidates_payload or {}
    out: dict[str, dict[str, Any]] = {}

    def _put(row: Any, group: str | None) -> None:
        ticker = str(row.get("ticker") or "").upper()
        if not ticker:
            return
        edge = row.get("edge") if isinstance(row.get("edge"), dict) else None
        entry = out.setdefault(ticker, {"held": False, "candidate_state": None, "edge_state": None, "edge": None,
                                        "edge_pending": False})
        if group == "held":
            entry["held"] = True
        state = group if group not in (None, "held") else row.get("declared")
        if state and not entry["candidate_state"]:
            entry["candidate_state"] = state
        if edge is not None:
            entry["edge"], entry["edge_state"] = edge, edge.get("state")
        # 買得到嗎（2026-11-19）：候選板沒有敘事的列附的那一格照抄（L16）；舊 artifact 沒有＝None＝留在母體
        if isinstance(row.get("access"), dict):
            entry["access"] = row["access"]
        # 遲滯（2026-11-01）：候選板說「今天才翻成非邊緣、待確認」就照抄——母體不自己重判
        if row.get("edge_pending"):
            entry["edge_pending"] = True

    for group, rows_ in (payload.get("groups") or {}).items():
        for row in rows_ or ():
            _put(row, str(group))
    for rows_ in (payload.get("side_groups") or {}).values():
        for row in rows_ or ():
            _put(row, None)
    for row in payload.get("no_narrative") or ():
        _put(row, None)
    return out, (str(payload.get("today")) if payload.get("today") else None)


def on_threshold_inputs(state_store: Any) -> dict[str, Any]:
    """closure-gate 印「在門檻上」要的那一格：候選板 artifact 的 `on_threshold[]` 與帶寬**照抄**（L16）。
    讀不到或板上沒有這一格 → `entries=None`＋理由（印「未算」，不是 0；INV-3）。"""
    try:
        payload, _fresh = state_store.read("candidates")
    except Exception as exc:  # noqa: BLE001
        return {"entries": None, "band": None, "absence": f"候選板 state 讀不到：{type(exc).__name__}"}
    entries = payload.get("on_threshold")
    if entries is None:
        return {"entries": None, "band": None, "absence": "候選板沒有這一格（舊 artifact，重跑 materialize --candidates）"}
    return {"entries": [dict(e) for e in entries], "band": payload.get("on_threshold_band"), "absence": None,
            "board_day": payload.get("today")}


def population_detail(population: str, code: str, info: Any, *, board_day: str | None,
                      last_brief: date | None, today: date) -> tuple[str | None, bool | None]:
    """→ (逐檔列名用的理由, 短檢查是否到期)。時鐘住這一層（`alpha/closure.py` 無時鐘）。"""
    if population == "non_multiple":
        edge = (info or {}).get("edge") or {}
        # 2026-12-06（Phase 9A）起 100 億市值門檻停用，母體外只剩需求錨大買家／超大型權值（`population_for` 的 `mega_anchor`）——
        # 理由照它寫，不再印「非邊緣：市值、分析師」（那是停用的門檻；門檻開著時的舊路照留）。
        if code == "mega_anchor" or edge.get("is_mega_anchor"):
            return "需求錨大買家／大型 Beta 核心權值——只進大買家健康度觀測，不進 Alpha 做深", None
        # 標籤只在敘事列上有；沒有敘事的列只有數值——從數值照印（2026-10-07：曾把 103 億美元印成「市值未知」，L18）
        usd = edge.get("market_cap_usd")
        cap = edge.get("market_cap_label") or (f"{usd / 1e9:.1f}B USD" if isinstance(usd, (int, float)) else "市值未知")
        cov = edge.get("analyst_count")
        return f"非邊緣：{cap}、分析師 {cov if cov is not None else '未知'} 位（判定 {board_day or '日期未知'}）", None
    if population == "edge_no_seat":
        if last_brief is None:
            return "從沒做過短檢查", True
        age = (today - last_brief).days
        due = age > SHORT_CHECK_DAYS
        nxt = date.fromordinal(last_brief.toordinal() + SHORT_CHECK_DAYS).isoformat()
        return (f"上次短檢查 {last_brief.isoformat()}（已過 {age} 天，到期重問）" if due
                else f"上次短檢查 {last_brief.isoformat()}，{nxt} 重問"), due
    if population == "not_buyable":
        access = (info or {}).get("access") or {}
        why = access.get("why") or "名冊例外寫買不到"
        return f"{why}；{access.get('recheck_by') or '重查日未知'} 重查", None
    return None, None


def _last_brief_day(ticker: str) -> date | None:
    """這一檔最新一份 v2 敘事的寫入日（短檢查的完成證據）。讀不到回 None＝當作沒查過（寧可多排一檔，INV-3）。"""
    try:
        from alpha.narrative.contracts import RECORD_VERSION_V2
        from alpha.providers import briefs as briefs_provider

        records, _errors = briefs_provider.read_brief_records(ticker)
    except Exception:  # noqa: BLE001
        return None
    days: list[date] = []
    for rec in records:
        if getattr(rec, "record_version", None) != RECORD_VERSION_V2:
            continue
        raw = str(getattr(rec, "created_at", "") or "")[:10]
        try:
            days.append(date.fromisoformat(raw))
        except ValueError:
            continue
    return max(days) if days else None



def _anchor_to_sector() -> dict[str, str]:
    """錨→產業對照。SSOT 是 `config/sector_anchors.json`；讀不到就回空（全部落入「產業未知」，不猜）。"""
    import json

    path = Path(__file__).resolve().parents[2] / "config" / "sector_anchors.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {str(anchor): str(sector)
            for sector, anchors in (data.get("sectors") or {}).items()
            for anchor in (anchors or [])}


__all__ = ["collect_backlog", "on_threshold_inputs"]
