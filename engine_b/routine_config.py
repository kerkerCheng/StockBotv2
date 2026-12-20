"""Daily routine 的 deterministic budget 與 tracked-universe 設定。"""
from __future__ import annotations

import json
import re
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping


ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG = ROOT / "config" / "daily_routine.json"
DEFAULT_LIFECYCLE = ROOT / "thesis" / "lifecycle.json"


def load_config(path: Path = DEFAULT_CONFIG) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if payload.get("schema_version") != "1":
        raise ValueError("daily routine config schema_version 必須是 1")
    pq1 = payload.get("pq1")
    if not isinstance(pq1, dict):
        raise ValueError("daily routine config 缺少 pq1")
    limit = pq1.get("drain_limit_per_run")
    # ⚠ **0 自 2026-09-17（Phase 2 Step 2.2／D12）起合法，意思是「daily 不做研究」。**
    # 它原本被拒絕，理由是「0 會被讀成無上限」——那是一個表示承載兩種語意（L12）。
    # 修法不是放寬也不是收緊，是**先分開再各自定規則**：
    #   0        → 研究層關閉（研究只在互動 session；D12）
    #   1..20    → daily 每輪最多做幾件研究
    #   其餘     → 仍然拒絕（負數、布林、非整數、>20）
    # 「0 不得被讀成無上限」這道保護沒有消失，只是從「拒絕這個值」換成**證明它選不出任何工作**
    # ——見 `tests/test_engine_b_cli.py::test_drain_limit_zero_selects_nothing_of_every_kind`。
    # 那比原本強：原本只擋住寫下 0，擋不住任何一個把 limit 當「沒有上限」用的消費端。
    if isinstance(limit, bool) or not isinstance(limit, int) or not 0 <= limit <= 20:
        raise ValueError("pq1.drain_limit_per_run 必須是 0..20 的整數（0＝daily 不做研究）")
    # 分類層（D12 三層的中間那層）的每日硬上限（Phase 2 Step 2.3，2026-09-19）。
    # ⚠ **缺 `triage` 整段是合法的**：它是後加的，舊 config 仍要能載入——
    # 消費端拿不到就用 `DEFAULT_TRIAGE_LIMIT`。但**寫了就要合法**，
    # 打錯的數字比沒有更危險（它看起來像有 cap）。
    triage = payload.get("triage")
    if triage is not None:
        if not isinstance(triage, dict):
            raise ValueError("daily routine config 的 triage 必須是 object")
        limit = triage.get("daily_limit")
        # 0 ＝ daily 不做分類（與 pq1.drain_limit_per_run 的 0 同形，理由見上）。
        if isinstance(limit, bool) or not isinstance(limit, int) or not 0 <= limit <= 200:
            raise ValueError("triage.daily_limit 必須是 0..200 的整數（0＝daily 不做分類）")
    sources = pq1.get("tracked_ticker_sources")
    if not isinstance(sources, dict):
        raise ValueError("pq1.tracked_ticker_sources 必須是 object")
    for key in ("thesis_lifecycle", "decision_cohorts", "theme_core_companies"):
        if not isinstance(sources.get(key), bool):
            raise ValueError(f"tracked_ticker_sources.{key} 必須是 boolean")
    return payload


def _positive_number(block: Mapping[str, Any], key: str, where: str, *, allow_zero: bool = False) -> float:
    value = block.get(key)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{where}.{key} 必須是數字")
    if value < 0 or (value == 0 and not allow_zero):
        raise ValueError(f"{where}.{key} 必須 {'≥' if allow_zero else '>'} 0")
    return float(value)


def load_theme_scan(path: Path = DEFAULT_CONFIG) -> dict[str, Any]:
    """`theme_scan` 區塊（Phase 1 Step 1.8）：`nudge_after_days` 必須是 1..60 的整數。缺整段 → 預設 7。"""
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    block = payload.get("theme_scan")
    if block is None:
        return {"nudge_after_days": 7}
    if not isinstance(block, dict):
        raise ValueError("daily routine config 的 theme_scan 必須是 object")
    days = block.get("nudge_after_days")
    if isinstance(days, bool) or not isinstance(days, int) or not 1 <= days <= 60:
        raise ValueError("theme_scan.nudge_after_days 必須是 1..60 的整數")
    return {"nudge_after_days": days}


def load_discovery_map(path: Path = DEFAULT_CONFIG) -> dict[str, Any]:
    """`discovery_map` 區塊（Phase 9D Step 9D.3）：發現地圖兩個到期提醒的日期與門檻（`engine_b.discovery_map.reminders`）。

    **缺整段或寫錯就 raise**：提醒沒有日期就是一個沒有到期的等待（INV-2），而打錯的日期看起來像有提醒。
    `answered`：使用者回答之後填那一天（YYYY-MM-DD），那一個提醒就不再印；沒回答是 null。"""
    from engine_b.discovery_map import REMINDER_KEYS

    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    block = payload.get("discovery_map")
    if not isinstance(block, dict):
        raise ValueError("daily routine config 缺 discovery_map 段（發現地圖兩個到期提醒的日期與門檻）")
    out: dict[str, Any] = {}
    for key in ("claim_ledger_review_on", "stance_review_on"):
        try:
            out[key] = date.fromisoformat(str(block.get(key)))
        except ValueError:
            raise ValueError(f"discovery_map.{key} 必須是 YYYY-MM-DD") from None
    floor = block.get("stance_min_confirmed")
    if isinstance(floor, bool) or not isinstance(floor, int) or not 1 <= floor <= 1000:
        raise ValueError("discovery_map.stance_min_confirmed 必須是 1..1000 的整數")
    out["stance_min_confirmed"] = floor
    answered = block.get("answered")
    if not isinstance(answered, dict) or set(answered) != set(REMINDER_KEYS):
        raise ValueError(f"discovery_map.answered 必須恰好有 {list(REMINDER_KEYS)} 兩鍵（沒回答填 null）")
    out["answered"] = {}
    for key in REMINDER_KEYS:
        raw = answered[key]
        if raw is None:
            out["answered"][key] = None
            continue
        try:
            out["answered"][key] = date.fromisoformat(str(raw))
        except ValueError:
            raise ValueError(f"discovery_map.answered.{key} 必須是 null 或 YYYY-MM-DD") from None
    return out


def load_schedule(path: Path = DEFAULT_CONFIG) -> dict[str, Any]:
    """`schedule` 區塊——**排程時間的唯一來源**（Phase 1 Step 1.2a，A1）。

    Windows 工作由 `scripts/register_daily_task.py` 從這裡導出，`crons/daily_task.py` 每次開跑
    再拿實際註冊值與這裡比對（2026-09-12 事故：兩個 SSOT 沒有機械連結，只改了排程器）。
    寫錯就 raise——打錯的時間比沒有更危險，它看起來像有排程。
    """
    payload = json.loads(path.read_text(encoding="utf-8"))
    schedule = payload.get("schedule")
    if not isinstance(schedule, dict):
        raise ValueError("daily routine config 缺 schedule 區塊")
    tz = schedule.get("timezone")
    try:
        from zoneinfo import ZoneInfo

        ZoneInfo(str(tz))
    except Exception as exc:  # noqa: BLE001
        raise ValueError(f"schedule.timezone 不是合法時區：{tz!r}") from exc
    raw = str(schedule.get("daily_local_time") or "")
    parts = raw.split(":")
    if len(parts) != 2 or not all(p.isdigit() and len(p) == 2 for p in parts) \
            or not (0 <= int(parts[0]) <= 23 and 0 <= int(parts[1]) <= 59):
        raise ValueError(f"schedule.daily_local_time 必須是 HH:MM：{raw!r}")
    if not str(schedule.get("task_name") or "").strip():
        raise ValueError("schedule.task_name 不可為空")
    limit = schedule.get("execution_time_limit_minutes")
    if isinstance(limit, bool) or not isinstance(limit, int) or not 30 <= limit <= 720:
        raise ValueError("schedule.execution_time_limit_minutes 必須是 30..720 的整數")
    _positive_number(schedule, "expected_duration_minutes", "schedule")
    _positive_number(schedule, "guard_margin_minutes", "schedule", allow_zero=True)
    _positive_number(schedule, "harvest_stale_hours", "schedule")
    return schedule


#: `llm.executor` 的封閉字彙。一個開關同時管 triage 與語意預篩，也是 R2-a 的回滾開關。
LLM_EXECUTORS = ("none", "claude", "codex")
#: `llm.claude_effort` 的封閉字彙（`claude --effort` 收的值）。**必填、沒有預設**：不帶 `--effort` 就是 CLI 的預設，
#: 而 CLI 升版會悄悄改掉它——2026-10-28 實測 2.1.281→2.1.311 由 high 變 medium，雷達一輪由 4–9 則掉到 1 則。
CLAUDE_EFFORTS = ("low", "medium", "high", "xhigh", "max")
#: `llm.step_models` 可按步覆寫模型的封閉步驟名（Phase 9A Step 9A.4：預設空 dict 全部繼承頂層 `opus + xhigh`）。
LLM_STEP_TASKS = ("triage", "prescreen", "poll", "digest", "radar", "lead_split")
#: 線索分流（Phase 9E Step 9E.6）的數字住 `lead_split` 段（SSOT），`load_llm` 投影成 `llm.lead_split_<鍵>`——
#: daily 的平行與總時限機制（9E.4）照 `llm.<task>_*` 讀，不另寫一套。段缺席時用這組預設（缺它不該讓其他 LLM 步驟一起停）。
LEAD_SPLIT_LLM_KEYS: dict[str, Any] = {"chunk_size": 15, "parallel": 2, "timeout_minutes": 10, "total_minutes": 15}
_STEP_MODEL_KEYS = frozenset({"claude_model", "claude_effort"})
#: T2 輪詢（daily ⑩e）的每次呼叫 timeout 與每次幾條等待；config 沒寫時用這兩個值。
#: 每次 1 條是刻意的（R2 條件 1）：⑩g 只認負責這條的那一次呼叫搜過的東西，一次多條就驗不出同一次呼叫裡的照抄。
POLL_LLM_DEFAULTS: dict[str, Any] = {"poll_timeout_minutes": 3, "poll_chunk_size": 1,
                                     # 每日摘要（2026-10-07）：一輪一次、零工具；沒寫就用 5 分鐘
                                     "digest_timeout_minutes": 5,
                                     # 預篩平行與總時限（Phase 9E Step 9E.4）：每日硬上限的單位由份數改成分鐘
                                     "prescreen_parallel": 4, "prescreen_total_minutes": 25}


def load_llm(path: Path = DEFAULT_CONFIG, *, repo_root: Path = ROOT) -> dict[str, Any]:
    """`llm` 區塊（C6）：daily 裡 LLM 步驟的執行者、模型、timeout 與 cwd。

    ⚠ `cwd` 必須在 repo 之外（第 4 輪 N4-2）：cwd 在 git 工作樹裡時 CLI 會往上找到 `.git` 跑 git
    取 gitStatus、並載入使用者的自動記憶——那些是沒記進收據、卻會影響輸出的輸入（L12）。
    `library/private/` 也在工作樹內，不算。違反就 raise（fail closed），不自動改到別處。
    回傳的 dict 另帶解析好的 `cwd_path`／`claude_path_resolved`。
    """
    payload = json.loads(path.read_text(encoding="utf-8"))
    llm = payload.get("llm")
    if not isinstance(llm, dict):
        raise ValueError("daily routine config 缺 llm 區塊")
    executor = llm.get("executor")
    if executor not in LLM_EXECUTORS:
        raise ValueError(f"llm.executor 必須是 {LLM_EXECUTORS} 之一：{executor!r}")
    # Codex 沒有 Claude 相依。保留手動切回的設定時仍驗證完整性，切到 Claude 必填。
    model = llm.get("claude_model")
    require_claude = executor != "codex" or "claude_model" in llm or "claude_effort" in llm
    if require_claude and (not isinstance(model, str) or not model.strip()):
        raise ValueError("llm.claude_model 不可為空（模型只住這裡）")
    if require_claude and llm.get("claude_effort") not in CLAUDE_EFFORTS:
        raise ValueError(f"llm.claude_effort 必須是 {CLAUDE_EFFORTS} 之一（不寫＝CLI 預設，升版會悄悄改）："
                         f"{llm.get('claude_effort')!r}")
    llm = dict(llm)
    # T2 輪詢（2026-10-06）的兩格沒寫就用預設：缺它們不該讓 triage 與預篩一起停（LLM 設定壞掉會停掉全部 LLM 步驟）；
    # 寫了就照下面同一套驗——打錯的數字比沒有更危險。
    for key, default in POLL_LLM_DEFAULTS.items():
        llm.setdefault(key, default)
    for key in ("triage_parallel", "poll_parallel"):
        value = llm.setdefault(key, 1)
        if type(value) is not int or value not in (1, 2):
            raise ValueError(f"llm.{key} 只允許 1 或 2")
    if type(llm["poll_chunk_size"]) is not int or llm["poll_chunk_size"] != 1:
        raise ValueError("llm.poll_chunk_size 必須為 1，輪詢逐題核對搜尋紀錄")
    split = payload.get("lead_split") if isinstance(payload.get("lead_split"), dict) else {}
    for key, default in LEAD_SPLIT_LLM_KEYS.items():
        llm[f"lead_split_{key}"] = split.get(key, default)
    for key in ("triage_timeout_minutes", "prescreen_timeout_minutes", "poll_timeout_minutes", "digest_timeout_minutes",
                "prescreen_total_minutes", "lead_split_timeout_minutes", "lead_split_total_minutes"):
        _positive_number(llm, key, "llm")
    for key in ("triage_chunk_size", "prescreen_chunk_size", "poll_chunk_size", "prescreen_parallel",
                "lead_split_chunk_size", "lead_split_parallel"):
        chunk = llm.get(key)
        if isinstance(chunk, bool) or not isinstance(chunk, int) or chunk < 1:
            raise ValueError(f"llm.{key} 必須是 ≥1 的整數")
    import os

    raw_cwd = llm.get("cwd")
    if raw_cwd is None:
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        cwd = Path(base) / "StockBotv2" / "llm_cwd"
    elif isinstance(raw_cwd, str) and raw_cwd.strip():
        cwd = Path(os.path.expandvars(raw_cwd))
    else:
        raise ValueError("llm.cwd 必須是 null 或非空字串")
    cwd = cwd.resolve()
    repo = repo_root.resolve()
    if cwd == repo or repo in cwd.parents:
        raise ValueError(f"llm.cwd 必須在 repo 之外（現為 {cwd}）——工作樹內 CLI 會跑 git、載入自動記憶")
    raw_claude = llm.get("claude_path")
    if raw_claude is None:
        claude = Path.home() / ".local" / "bin" / "claude.exe"
    elif isinstance(raw_claude, str) and raw_claude.strip():
        claude = Path(os.path.expandvars(raw_claude))
    else:
        raise ValueError("llm.claude_path 必須是 null 或非空字串")
    raw_step_models = llm.get("step_models")
    normalized_step_models: dict[str, dict[str, str]] = {}
    if raw_step_models is not None:
        if not isinstance(raw_step_models, dict):
            raise ValueError("llm.step_models 必須是 object")
        for task, override in raw_step_models.items():
            if task not in LLM_STEP_TASKS:
                raise ValueError(f"llm.step_models 包含未知步驟：{task!r}（只允許 {LLM_STEP_TASKS}）")
            if not isinstance(override, dict):
                raise ValueError(f"llm.step_models.{task} 必須是 object")
            extra_keys = set(override) - _STEP_MODEL_KEYS
            if extra_keys:
                raise ValueError(f"llm.step_models.{task} 包含不認識的鍵：{sorted(extra_keys)}")
            entry: dict[str, str] = {}
            if "claude_model" in override and override["claude_model"] is not None:
                step_model = override["claude_model"]
                if not isinstance(step_model, str) or not step_model.strip():
                    raise ValueError(f"llm.step_models.{task}.claude_model 不可為空")
                entry["claude_model"] = step_model.strip()
            if "claude_effort" in override and override["claude_effort"] is not None:
                step_effort = override["claude_effort"]
                if step_effort not in CLAUDE_EFFORTS:
                    raise ValueError(f"llm.step_models.{task}.claude_effort 必須是 {CLAUDE_EFFORTS} 之一：{step_effort!r}")
                entry["claude_effort"] = step_effort
            if entry:
                normalized_step_models[task] = entry
    resolved = dict(llm)
    resolved["step_models"] = normalized_step_models
    resolved["cwd_path"] = cwd
    resolved["claude_path_resolved"] = claude
    return resolved


def load_radar(path: Path = DEFAULT_CONFIG) -> dict[str, Any]:
    """`radar` 區塊（外部雷達，Phase 7 Step 7.0f）：`enabled`、`max_items`（每日上限，1..20）、`timeout_minutes`。

    **沒有這一段＝關閉**：這是新增的無人值守能力，要明寫打開才跑（也是回滾開關之一；另一個是 `llm.executor=none`）。
    ⚠ 與 `triage_daily_limit` 的方向相反是刻意的：那裡讀不到就退回有上限的預設（拆煞車最危險）；這裡讀不到就不開能力。
    寫了但不合法就 raise——打錯的數字比沒有更危險，因為它看起來像有設定。"""
    payload = json.loads(path.read_text(encoding="utf-8"))
    radar = payload.get("radar")
    if radar is None:
        return {"enabled": False, "max_items": 5, "timeout_minutes": 10.0, "configured": False,
                "market_topics": [], "max_market_items": 0}
    if not isinstance(radar, dict):
        raise ValueError("radar 區塊必須是 object")
    if not isinstance(radar.get("enabled"), bool):
        raise ValueError("radar.enabled 必須是 true 或 false")
    max_items = radar.get("max_items")
    if isinstance(max_items, bool) or not isinstance(max_items, int) or not 1 <= max_items <= 20:
        raise ValueError(f"radar.max_items 必須是 1..20 的整數：{max_items!r}")
    timeout = _positive_number(radar, "timeout_minutes", "radar")
    # 市場大事（2026-10-07 使用者：「我們還是必須知道 AI CAPEX 整個市場的大事，不能見樹不見林」）：
    # 不限在盯公司的市場層廣搜。沒寫＝不搜（舊行為）；寫了就要合法——打錯的數字比沒有更危險。
    topics = radar.get("market_topics", [])
    # 上限 10（2026-10-28：8 → 10，加四個區段的「瓶頸供應鏈財報」題）——與 max_market_items 的上限同一個數，每題一則收得完
    if not isinstance(topics, list) or not all(isinstance(t, str) and t.strip() for t in topics) or len(topics) > 10:
        raise ValueError("radar.market_topics 必須是最多 10 個非空字串的清單")
    max_market = radar.get("max_market_items", 0)
    if isinstance(max_market, bool) or not isinstance(max_market, int) or not 0 <= max_market <= 10:
        raise ValueError(f"radar.max_market_items 必須是 0..10 的整數：{max_market!r}")
    if max_market < len(topics):
        # 2026-10-20：prompt 要「每題挑一則」，上限少於題數＝寫了做不到的數字（第 5 題加進來時上限只到 4）
        raise ValueError(f"radar.max_market_items（{max_market}）少於 market_topics 題數（{len(topics)}）——每題一則收不完")
    return {"enabled": radar["enabled"], "max_items": max_items, "timeout_minutes": float(timeout), "configured": True,
            "market_topics": [t.strip() for t in topics], "max_market_items": max_market}


def _hhmm(raw: Any, where: str) -> tuple[int, int]:
    parts = str(raw or "").split(":")
    if len(parts) != 2 or not all(p.isdigit() and len(p) == 2 for p in parts) \
            or not (0 <= int(parts[0]) <= 23 and 0 <= int(parts[1]) <= 59):
        raise ValueError(f"{where} 必須是 HH:MM：{raw!r}")
    return int(parts[0]), int(parts[1])


#: 排程 drain「停放」能收的副檔名（封閉字彙）：只有文件。程式、設定、資料檔沒 commit 時 drain 照舊整輪不跑。
PARK_SUFFIXES = ("txt", "md")
#: 停放範圍的寫法：字面目錄＋`/*.<副檔名>`（目錄不收萬用字元、不收 `..`；`*` 只在檔名、不跨目錄）。
_PARK_GLOB = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*(?:/[A-Za-z0-9_][A-Za-z0-9_.-]*)*/\*\.(?:"
                        + "|".join(PARK_SUFFIXES) + ")")


def load_drain(path: Path = DEFAULT_CONFIG) -> dict[str, Any]:
    """`drain` 區塊（排程 drain，B 試跑；2026-12-06 使用者同意）：daily 收工後觸發 Windows 工作，由它在另一個行程
    無人值守跑一輪 research-drain（`crons/scheduled_drain.py`）。

    **沒有這一段＝關閉**（同 `radar`：新增的無人值守能力要明寫打開才跑）。寫了但不合法就 raise——打錯的值比沒有更危險。
    試跑期 `trial_from`／`trial_until` 必填：**每個等待都必須有到期**，到期就不再觸發、心跳改印「等你回顧」，不自己續排。
    只有選 Claude 時才驗證 Claude 模型、effort 與路徑。
    回傳的 dict 另帶 `configured`、解析好的 `claude_path_resolved`、`trial_from_date`／`trial_until_date`、`cutoff`。"""
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    block = payload.get("drain")
    if block is None:
        return {"configured": False, "enabled": False}
    if not isinstance(block, dict):
        raise ValueError("drain 區塊必須是 object")
    if not isinstance(block.get("enabled"), bool):
        raise ValueError("drain.enabled 必須是 true 或 false")
    if block.get("executor", "claude") not in ("codex", "claude"):
        raise ValueError("drain.executor 只接受 codex 或 claude")
    if not str(block.get("task_name") or "").strip():
        raise ValueError("drain.task_name 不可為空")
    cutoff = _hhmm(block.get("trigger_cutoff_local"), "drain.trigger_cutoff_local")
    from datetime import date as _date

    try:
        start = _date.fromisoformat(str(block.get("trial_from")))
        until = _date.fromisoformat(str(block.get("trial_until")))
    except ValueError as exc:
        raise ValueError("drain.trial_from／trial_until 必須是 YYYY-MM-DD（試跑一定要有到期）") from exc
    if until < start:
        raise ValueError(f"drain.trial_until（{until}）早於 trial_from（{start}）")
    timeout = block.get("timeout_minutes")
    if isinstance(timeout, bool) or not isinstance(timeout, int) or not 30 <= timeout <= 600:
        raise ValueError(f"drain.timeout_minutes 必須是 30..600 的整數：{timeout!r}")
    limit = block.get("execution_time_limit_minutes")
    if isinstance(limit, bool) or not isinstance(limit, int) or not timeout + 10 <= limit <= 720:
        raise ValueError(f"drain.execution_time_limit_minutes 必須是 {timeout + 10}..720 的整數"
                         f"（Windows 工作的保險，至少比 timeout 多 10 分）：{limit!r}")
    import os

    claude = None
    if block.get("executor", "claude") == "claude":
        model = block.get("claude_model")
        if not isinstance(model, str) or not model.strip():
            raise ValueError("drain.claude_model 不可為空")
        if block.get("claude_effort") not in CLAUDE_EFFORTS:
            raise ValueError(f"drain.claude_effort 必須是 {CLAUDE_EFFORTS} 之一（不寫＝CLI 預設，升版會悄悄改）："
                             f"{block.get('claude_effort')!r}")
        raw_claude = block.get("claude_path")
        if raw_claude is None:
            claude = Path.home() / ".local" / "bin" / "claude.exe"
        elif isinstance(raw_claude, str) and raw_claude.strip():
            claude = Path(os.path.expandvars(raw_claude))
        else:
            raise ValueError("drain.claude_path 必須是 null 或非空字串")
    park = block.get("park_untracked")
    if park is not None:
        # 選填（沒寫＝不停放，working tree 有任何沒 commit 的東西就照舊擋）。寫了就要合法——它放寬的是一道 guard。
        if not isinstance(park, dict) or not isinstance(park.get("enabled"), bool):
            raise ValueError("drain.park_untracked 必須是 object，且 enabled 是 true 或 false")
        globs = park.get("globs")
        if (not isinstance(globs, list) or not globs
                or not all(isinstance(glob, str) and _PARK_GLOB.fullmatch(glob) for glob in globs)):
            raise ValueError("drain.park_untracked.globs 必須是非空 list，每條是「字面目錄/*.副檔名」"
                             f"（副檔名限 {PARK_SUFFIXES}——只停放文件，不停放程式或設定）：{globs!r}")
        idle = park.get("idle_minutes")
        if isinstance(idle, bool) or not isinstance(idle, int) or not 30 <= idle <= 1440:
            raise ValueError(f"drain.park_untracked.idle_minutes 必須是 30..1440 的整數：{idle!r}")
    # 短版跟著 drain 走（2026-12-10，Phase 9C Step 9C.5 讀②修正）：三欄成組必填——drain 一開，daily ⑲ 就把寄送讓給 drain 收尾，
    # 沒有照寄時刻與照寄的工作，drain 卡住那天就一則都不寄（L13：成功與失敗不得同形）。
    wrap_up = _hhmm(block.get("wrap_up_local"), "drain.wrap_up_local")
    deadline = _hhmm(block.get("brief_deadline_local"), "drain.brief_deadline_local")
    if wrap_up >= deadline:
        raise ValueError(f"drain.wrap_up_local（{block.get('wrap_up_local')}）必須早於 brief_deadline_local"
                         f"（{block.get('brief_deadline_local')}）——收工時刻在照寄之後，照寄那一則一定寫「還在跑」")
    if not str(block.get("brief_deadline_task_name") or "").strip():
        raise ValueError("drain.brief_deadline_task_name 不可為空（照寄的 Windows 工作）")
    if str(block.get("brief_deadline_task_name")).strip() == str(block.get("task_name")).strip():
        raise ValueError("drain.brief_deadline_task_name 不可與 drain.task_name 相同")
    resolved = dict(block)
    resolved.update(configured=True, claude_path_resolved=claude, trial_from_date=start, trial_until_date=until,
                    cutoff=cutoff, wrap_up=wrap_up, brief_deadline=deadline)
    return resolved


#: 分類層每日上限的預設值——**config 沒寫 `triage` 整段時用它**。
#: ⚠ 刻意不是「無上限」：拿不到設定時退回無上限，等於在最不確定的時候拆掉煞車。
DEFAULT_TRIAGE_LIMIT = 30


def triage_daily_limit(path: Path = DEFAULT_CONFIG) -> int:
    """分類層每輪最多 triage 幾則。讀不到設定檔或沒寫 `triage` 就回 `DEFAULT_TRIAGE_LIMIT`。

    ⚠ **讀不到不等於沒有上限**（見上）。config 寫了但不合法時 `load_config` 會 raise，
    那是對的——打錯的數字比沒有更危險，因為它看起來像有 cap。
    """
    try:
        payload = load_config(path)
    except (OSError, ValueError):
        return DEFAULT_TRIAGE_LIMIT
    triage = payload.get("triage")
    if not isinstance(triage, dict):
        return DEFAULT_TRIAGE_LIMIT
    limit = triage.get("daily_limit")
    if isinstance(limit, bool) or not isinstance(limit, int):
        return DEFAULT_TRIAGE_LIMIT
    return limit


def lifecycle_tickers(path: Path = DEFAULT_LIFECYCLE) -> frozenset[str]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return frozenset()
    tickers: set[str] = set()
    for entry in payload.values() if isinstance(payload, dict) else ():
        if not isinstance(entry, Mapping) or entry.get("status") == "retired":
            continue
        ticker = str(entry.get("ticker") or "").strip().upper()
        if ticker:
            tickers.add(ticker)
    return frozenset(tickers)


def theme_core_tickers() -> frozenset[str]:
    """`config/themes.txt` 每個主題的「核心公司」。

    加這個來源的理由：先前 tracked 只由 thesis lifecycle ＋ 未結案 cohort 導出，
    於是 COHR／LITE 這種「已列為 cpo 主題核心公司、EDGAR watch 也在抓它們的 filing」
    的標的，因為沒有 active cohort 而在排序上等於未追蹤——2026-08-12 實測，Lumentum
    當日的 tier-1 8-K 因此只拿到 6 分，被一則已兩度判定無用的總體評論（12 分）擠出
    當輪 pq1。harvest 花錢抓進來、排序又把它壓下去，是兩個 authority 互相矛盾。
    """
    try:
        from engine_b.themes import load_themes

        return frozenset(
            ticker.strip().upper()
            for theme in load_themes().values()
            for ticker in theme.tickers
            if ticker.strip()
        )
    except Exception:
        # themes.txt 缺失或格式錯誤時安全降級；其餘來源仍可提供 tracked universe。
        return frozenset()


def us_edgar_candidates(tickers: Iterable[str]) -> frozenset[str]:
    """從 tracked universe 篩出「SEC EDGAR 可能有申報」的 ticker。

    EDGAR 只有美國註冊人；外國發行人（IQE.L、SIVE.ST、2330.TW）放進 watch 只會每天
    產生一筆找不到 CIK 的 fetch_failed。兩個確定性排除訊號：

    1. 交易所後綴（含 `.`）——Yahoo／provider 對非美國掛牌一律加後綴。
    2. registry 的 `market_currency` 非 USD。

    刻意不用 `execution_venue`：registry 中 AVGO／NVDA／TSLA／CCXI 等美股該欄皆為
    None，拿它當判準會把真正的美股全部濾掉。

    已知限制：美股本身帶 `.` 的（如 BRK.B）會被誤排除。目前 universe 沒有這種標的；
    真的需要時走 `extra_tickers` 手動補，而不是放寬這條規則。
    """
    from identity.registry import get_registry

    registry = get_registry()
    out: set[str] = set()
    for raw in tickers:
        ticker = str(raw or "").strip().upper()
        if not ticker or "." in ticker:
            continue
        company_id = registry.company_id_for_ticker(ticker)
        company = registry.company(company_id) if company_id else None
        currency = str(getattr(company, "market_currency", None) or "").upper()
        if currency and currency != "USD":
            continue
        out.add(ticker)
    return frozenset(out)


def edgar_watch_tickers(
    watch: Mapping[str, Any],
    *,
    tracked: frozenset[str] = frozenset(),
    narratives: frozenset[str] = frozenset(),
    waits: frozenset[str] = frozenset(),
) -> list[str]:
    """EDGAR watch 的實際監看清單。

    `derive_from_tracked` 開啟時，把 tracked universe 中的美股**併入**手動清單，而不是
    取代它。理由是 fail-safe：derivation 的上游（thesis lifecycle、Decision store、
    themes.txt）任何一個暫時讀不到都會讓 tracked 縮小，若採取代語意就會靜默停止監看
    既有標的——而漏掉的 filing 不會有人發現。手動清單因此是**下限**，derivation 只補
    「已追蹤卻沒 watcher」這一側的漂移（CCXI 與 META 就是這樣漏掉的，見 §10.11）。

    `derive_from_narratives`（2026-11-07，Phase 7 failure log #133）：現行 v2 敘事的美股也併入——研究物件 09-22 由
    thesis 換成敘事，tracked 沒跟上，敘事寫的反證因此叫不醒（MXL、PSIX、POWI 的第三季 10-Q 申報了沒人讀）。
    **只進 EDGAR 監看，不進 tracked**：tracked 同時是 pq1 的排序加權，敘事的公司不因此往前排。
    `derive_from_waits`（同日，L17 對稱面）：還在盯的語意等待在等誰的申報——讀圖、層筆記的反證多半等的是客戶
    （Corning、Bloom Energy、Dover…），那幾家沒有敘事，只補敘事就只修了發現它的那一例。
    """
    manual = {str(t).strip().upper() for t in (watch.get("tickers") or []) if str(t).strip()}
    derived: set[str] = set()
    if watch.get("derive_from_tracked"):
        derived |= us_edgar_candidates(tracked)
    if watch.get("derive_from_narratives"):
        derived |= us_edgar_candidates(narratives)
    if watch.get("derive_from_waits"):
        derived |= us_edgar_candidates(waits)
    return sorted(manual | derived)


def narrative_tickers() -> frozenset[str]:
    """現行 v2 敘事的研究代號——「現行那一版」與個股頁同一個選法（`current_v2_briefs`；L16）。"""
    from alpha.providers.stories import current_v2_briefs

    return frozenset(
        ticker for brief in current_v2_briefs()
        if (ticker := str(getattr(brief, "ticker", "") or "").strip().upper())
    )


def waiting_tickers() -> frozenset[str]:
    """還在盯（active／fired）的語意等待，實體在名冊上的研究代號——與 `semantic_unreachable` 數的是同一群 watch。
    實體查不到名冊就不算（INV-1：不憑名字猜）。"""
    from engine_b import event_watch as ew
    from identity.registry import get_registry

    registry = get_registry()
    out: set[str] = set()
    for watch in ew.load_watches()["watches"]:
        if watch.get("kind") != ew.SEMANTIC_KIND or watch.get("status") not in ("active", "fired"):
            continue
        for entity in watch.get("entities") or ():
            company = registry.company(str(entity))
            if ticker := str(getattr(company, "research_ticker", "") or "").strip().upper():
                out.add(ticker)
    return frozenset(out)


def edgar_watch_scope(watch: Mapping[str, Any]) -> tuple[list[str], list[str]]:
    """EDGAR 監看的實際清單＋沒讀到的推導來源——harvest 與 `event_watch.primary_coverage` 共用（L16：監看範圍
    只有一個定義；兩邊各算一次時，叫不叫得醒的計數會和真的有沒有抓脫鉤）。

    三個推導來源**各自** fail-safe：一個讀不到只少它那一份，不讓其他來源或手動清單跟著縮小；沒讀到的寫進第二個回傳值，
    由呼叫端說出來（INV-3）。"""
    failures: list[str] = []
    derived: dict[str, frozenset[str]] = {}
    sources = (("derive_from_tracked", "tracked", lambda: discover_tracked_tickers(load_config())),
               ("derive_from_narratives", "narratives", narrative_tickers),
               ("derive_from_waits", "waits", waiting_tickers))
    for flag, name, derive in sources:
        if not watch.get(flag):
            continue
        try:
            derived[name] = frozenset(derive())
        except Exception as exc:  # noqa: BLE001 — 上游讀不到只少這一份
            failures.append(f"{flag}：{type(exc).__name__}: {exc}")
    return edgar_watch_tickers(watch, **derived), failures


def mops_watch_tickers(
    watch: Mapping[str, Any],
    *,
    registry_tickers: frozenset[str] = frozenset(),
) -> list[str]:
    """MOPS 重訊 watch 的實際監看清單（ROADMAP Phase 6）。

    與 `edgar_watch_tickers` 同一個 fail-safe 語意：手動清單是**下限**，derivation 只補
    「registry 有這家台股、卻沒人在看它的重訊」這一側的漂移。

    ⚠ 這裡的 derivation 來源刻意是 **registry 而不是 tracked universe**：tracked 會因為
    thesis lifecycle／cohort 讀不到而縮小，而**重訊漏抓一天就永久漏**（MOPS 的
    opendata 只有前一營業日那一批），所以監看範圍不該跟著會縮的東西走。
    """
    manual = {str(t).strip().upper() for t in (watch.get("tickers") or []) if str(t).strip()}
    if not watch.get("derive_from_registry"):
        return sorted(manual)
    taiwan = {
        ticker for ticker in registry_tickers
        if str(ticker).strip().upper().endswith((".TW", ".TWO"))
    }
    return sorted(manual | taiwan)


def cohort_tickers(rows: Iterable[Mapping[str, Any]]) -> frozenset[str]:
    terminal = {"promoted", "rejected", "expired"}
    return frozenset(
        ticker
        for row in rows
        if str(row.get("lifecycle_status") or "") not in terminal
        if (ticker := str(row.get("research_ticker") or "").strip().upper())
    )


def discover_tracked_tickers(
    config: Mapping[str, Any],
    *,
    lifecycle_path: Path = DEFAULT_LIFECYCLE,
) -> frozenset[str]:
    sources = config["pq1"]["tracked_ticker_sources"]
    tickers: set[str] = set()
    if sources["thesis_lifecycle"]:
        tickers.update(lifecycle_tickers(lifecycle_path))
    if sources["decision_cohorts"]:
        try:
            from decision_lab.bootstrap import open_readonly_store

            store = open_readonly_store()
            try:
                rows = store.list_operational_cohorts(
                    as_of=datetime.now(timezone.utc).isoformat()
                )
            finally:
                store.close()
            tickers.update(cohort_tickers(rows))
        except Exception:
            # Private store 尚未建立或暫時不可讀時，lifecycle 仍可提供安全降級。
            pass
    if sources["theme_core_companies"]:
        tickers.update(theme_core_tickers())
    return frozenset(tickers)
