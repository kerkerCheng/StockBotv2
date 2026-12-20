"""Codex 無人值守 allowlist 已清為 0 條（Phase 1 Step 1.3；C1／C4／C6）。

守的機制：Daily 可交 Codex 提議 JSON，不授予命令前綴。Windows daily（`crons/daily_task.py` 的封閉清單，
由 `tests/test_daily_task.py` 守）。這份 rules 檔留著只為了寫明歷史，**一條 allow 都不得有**。

⚠ 驗的是「Codex 自己的 parser 認不認」，不是「rules 檔裡有沒有那串字」——2026-09-10 事故：文字檢查全綠，
整份 allowlist 卻因語法錯誤根本沒載入（OPERATIONS「文字存在不等於 rule 生效」）。所以舊 12 條逐條丟給
`codex execpolicy check`，而且 parser 找不到時**不 skip 成綠**：恆 skip 的測試與恆綠同形。

原本掛在 rules 上、判準本身沒有退役的斷言（materialize 不含 serve、XBRL 只寫一個欄位、scorecard 的網路上限、
重訊 watcher 的主機、月營收留在互動、機械段不放行 dispatch／resolve）**改主詞**搬到 `tests/test_daily_task.py`。
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / ".codex" / "config.toml"
RULES = ROOT / ".codex" / "rules" / "stockbot-automations.rules"
AGENTS = ROOT / "AGENTS.md"
OPERATIONS = ROOT / "docs" / "OPERATIONS.md"


#: 退役前的 12 條 exact prefix（2026-09-24 之前的 `ALLOWED_PREFIXES`）。**現在每一條都必須不是 allow。**
RETIRED_PREFIXES = (
    (r".venv\Scripts\python.exe", r"crons\harvest_leads.py"),
    (r".venv\Scripts\python.exe", r"engine_c\etl_yfinance.py"),
    (r".venv\Scripts\python.exe", r"scripts\alpha_purity_snapshot.py"),
    (r".venv\Scripts\python.exe", r"scripts\daily_beta_snapshot.py"),
    (r".venv\Scripts\python.exe", "-m", "engine_b.cli", "list"),
    (r".venv\Scripts\python.exe", r"scripts\catalyst_watch.py"),
    (r".venv\Scripts\python.exe", r"scripts\outcome_if_settled_today.py"),
    (r".venv\Scripts\python.exe", "-m", "engine_b.todo", "sync"),
    (r".venv\Scripts\python.exe", "-m", "engine_b.todo", "standing-go"),
    (r".venv\Scripts\python.exe", "-m", "webapp", "materialize"),
    (r".venv\Scripts\python.exe", r"scripts\publish_daily_brief.py"),
    (r".venv\Scripts\python.exe", r"scripts\backfill_fiscal_year_results.py"),
)


def _codex_binary() -> str | None:
    """Codex CLI 的位置——PATH 找不到時再問已知安裝點。

    2026-09-11 實測：只靠 `shutil.which("codex")` 時，本機 execpolicy 測試**永遠 skip**（Codex 以 app bundle
    安裝，可執行檔不在 PATH 上）。恆 skip 的測試與恆綠的測試同形（L13）。
    """
    found = shutil.which("codex")
    if found:
        return found
    bundled = Path.home() / ".codex" / ".sandbox-bin" / "codex.exe"
    return str(bundled) if bundled.exists() else None


CODEX = _codex_binary()


def _execpolicy_check(*command: str) -> dict[str, object]:
    assert CODEX is not None
    proc = subprocess.run(
        [CODEX, "execpolicy", "check", "--rules", str(RULES), "--", *command],
        cwd=ROOT, capture_output=True, text=True, timeout=30, shell=False,
    )
    assert proc.returncode == 0, f"parser 載入不了 rules 檔：{proc.stderr}"
    return json.loads(proc.stdout)


def test_rules_file_has_zero_prefix_rules() -> None:
    rules = RULES.read_text(encoding="utf-8")
    # 只數真的 rule（行首的 `prefix_rule(`），不數檔頭散文——散文刻意寫出歷史
    assert len(re.findall(r"(?m)^\s*prefix_rule\(", rules)) == 0
    assert "0 條" in rules and "不授予命令前綴" in rules


@pytest.mark.skipif(CODEX is None, reason="Codex CLI 未安裝（本機應找得到 app bundle；CI 才會 skip）")
@pytest.mark.parametrize("prefix", RETIRED_PREFIXES)
def test_every_retired_prefix_is_no_longer_allowed_by_the_parser(prefix: tuple[str, ...]) -> None:
    assert _execpolicy_check(*prefix).get("decision") != "allow", prefix


@pytest.mark.skipif(CODEX is None, reason="Codex CLI 未安裝")
@pytest.mark.parametrize(
    "command",
    (
        (r".venv\Scripts\python.exe", r"crons\daily_task.py"),
        (r".venv\Scripts\python.exe", r"scripts\record_mechanical_observation.py"),
        (r".venv\Scripts\python.exe", "-m", "webapp", "serve"),
        ("pwsh", "-File", r"scripts\deploy_webapp.ps1"),
        (r".venv\Scripts\python.exe", "-m", "engine_b.radar", "apply"),
        ("git", "push", "origin", "master"),
        (r".venv\Scripts\python.exe", r"fetchers\edgar.py"),
        (r".venv\Scripts\python.exe", "-m", "engine_b.cli", "triage-apply"),
    ),
)
def test_adjacent_commands_are_not_allowed_either(command: tuple[str, ...]) -> None:
    """新的無人值守入口（daily_task、triage-apply）同樣不得透過 Codex 放行——它們不經 Codex。"""
    assert _execpolicy_check(*command).get("decision") != "allow"


def test_retired_list_matches_the_history_written_in_the_rules_header() -> None:
    """退役清單與 rules 檔頭寫的歷史是同一份（寫錯任何一條，parser 測試驗的就不是真正退役的那條）。"""
    rules = RULES.read_text(encoding="utf-8")
    for prefix in RETIRED_PREFIXES:
        tail = " ".join(prefix[1:])
        assert tail in rules, f"rules 檔頭沒記下退役的 {tail}"


def test_project_does_not_define_an_ignored_permission_profile() -> None:
    assert not CONFIG.exists()


def test_project_memory_defines_common_sandbox_impact_review() -> None:
    """sandbox impact review 的**判準與程序**都必須被寫下來（判準留 AGENTS、程序住 OPERATIONS）。"""
    agents = AGENTS.read_text(encoding="utf-8")
    operations = OPERATIONS.read_text(encoding="utf-8")
    for token in (
        "任何 unattended routine 的 executable surface 變更",
        "不得用 broad permission",
    ):
        assert token in agents, f"AGENTS.md 缺少 sandbox 判準：{token}"
    for token in (
        "`workspace-write` 是路徑邊界",
        "Windows identity／ACL",
        "更新 permission contract test",
        "端到端 smoke test",
        "重啟只會重新載入**已存在**的 rule",
        "Sandbox／private authority 排錯",
        "verification.status=unavailable",
        "skill 有命令而 rules 沒有",
        "相鄰高權限動詞仍未放行",
        "只有 rule 已存在但載入版本仍舊時才需要重啟",
        "Triage classification surface impact",
        "不新增 unattended rule",
        # 2026-09-24：Codex 退出無人值守的那一次 review
        "Phase 1 Step 1.3：triage 併進 daily、Codex 退出無人值守",
    ):
        assert token in operations, token


def test_heartbeat_monthly_revenue_line_reads_no_network() -> None:
    """心跳第 1 段的月營收行必須維持心跳的零網路契約（`sync`／`backfill` 會連 MOPS，不得出現在心跳）。"""
    heartbeat = (ROOT / "crons" / "heartbeat.py").read_text(encoding="utf-8")
    assert "_monthly_revenue_line" in heartbeat and "_tw_share_capital_line" in heartbeat
    # 2026-10-05：台股季報股數同一條契約（`sync_latest`／`backfill` 會連 MOPS t163sb05）。
    for network_entry in ("sync_current", "backfill(", "fetch_monthly_revenue", "sync_latest",
                          "fetch_balance_sheet"):
        assert network_entry not in heartbeat, network_entry


def test_tw_region_revenue_stays_an_interactive_entry_and_the_heartbeat_only_reads() -> None:
    """台股年報地區別（2026-10-14，個股頁 S3d 第二段）與季報股數同性質（MOPS 年報永久可查，L10）：留互動式、不進任何
    無人值守 rule；心跳那一行只讀本機 Engine C——下載 PDF、抽字的入口不得出現在心跳。要改成排程必須重做 sandbox impact
    review（OPERATIONS「台股年報地區別」）。"""
    rules = RULES.read_text(encoding="utf-8")
    assert "tw_region_revenue" not in rules
    assert "tw_region_revenue" not in (ROOT / "crons" / "harvest_leads.py").read_text(encoding="utf-8")
    heartbeat = (ROOT / "crons" / "heartbeat.py").read_text(encoding="utf-8")
    assert "_tw_region_revenue_line" in heartbeat
    for network_entry in ("fetch_document", "list_documents", "pdf_to_text", "backfill("):
        assert network_entry not in heartbeat, network_entry


def test_filing_syncs_reach_daily_only_through_the_autosync_step() -> None:
    """財報落後自動補（2026-12-15 使用者「Ok go」；OPERATIONS「財報落後自動補」重做 10-05 台股季報股數與 10-21 日韓財報
    兩次 sandbox review）：原本三個入口只准互動跑、代價交給心跳段 1 的計數器——那一行一個月沒人讀（日本 12／韓國 7／台股
    1 季落後）。新的邊界：daily 只經 ②c `engine_c.filing_autosync` 這一條固定 argv 碰到它們；rules、harvest 照舊沒有；
    心跳照舊零網路。"""
    from crons.daily_task import DAILY_STEPS

    rules = RULES.read_text(encoding="utf-8")
    harvest = (ROOT / "crons" / "harvest_leads.py").read_text(encoding="utf-8")
    steps = [(s.key, s.argv) for s in DAILY_STEPS if "filing_autosync" in " ".join(s.argv)]
    assert steps == [("02c_filing_autosync", ("-m", "engine_c.filing_autosync"))]
    daily_tokens = " ".join(token for step in DAILY_STEPS for token in step.argv)
    for entry in ("edinet_history", "dart_history", "tw_share_capital", "filing_autosync"):
        assert entry not in rules, entry
        assert entry not in harvest, entry
    for entry in ("edinet_history", "dart_history", "tw_share_capital"):
        assert entry not in daily_tokens, entry             # 直接叫模組不行，只能經 ②c
    heartbeat = (ROOT / "crons" / "heartbeat.py").read_text(encoding="utf-8")
    assert "_jp_kr_filings_line" in heartbeat
    for network_entry in ("fetchers.edinet", "fetchers.opendart", "fetch_csv_zip", "single_account_all",
                          "EDINET_API_KEY", "OPENDART_API_KEY", "import filing_autosync", "filing_autosync import",
                          "sync_latest"):
        assert network_entry not in heartbeat, network_entry           # 提示字可以寫命令，不可以 import 它


def test_the_autosync_step_only_syncs_and_refuses_the_drain_identity() -> None:
    """②c 只走各模組的 sync：日韓的 CLI `--sync`、台股的 `sync_latest`——不回補、不整檔重建、不全部重抓；
    寫入身分只收 interactive／scheduled（排程 drain 在 ②c 與日韓模組的入口、寫入各擋一次）。"""
    source = (ROOT / "engine_c" / "filing_autosync.py").read_text(encoding="utf-8")
    assert 'main(["--sync"])' in source and "sync_latest(conn" in source
    for verb in ('"--backfill"', '"--replace"', '"--refresh"', "backfill(", "replace=True", "refresh_all"):
        assert verb not in source, verb
    for module in ("filing_autosync", "edinet_history", "dart_history"):
        text = (ROOT / "engine_c" / f"{module}.py").read_text(encoding="utf-8")
        assert "env_owner((INTERACTIVE_OWNER, SCHEDULED_OWNER))" in text, module
        assert "DRAIN_OWNER" not in text, module


def test_tagline_ledger_is_written_only_interactively() -> None:
    """首頁介紹 ledger（A3 文字、只 append；2026-10-28 首頁 compact）只由互動 session 寫（`python -m alpha taglines --add`）：
    daily 的步驟清單不得出現寫入子命令；daily ⑬ materialize 只讀（`_taglines_loaded` → `current_taglines`），
    不得碰寫入函式——要讓無人值守寫它必須重做一次 sandbox impact review（OPERATIONS「APP 首頁 compact」）。"""
    from crons.daily_task import DAILY_STEPS

    assert "taglines" not in RULES.read_text(encoding="utf-8")
    tokens = [token for step in DAILY_STEPS for token in step.argv]
    assert "taglines" not in tokens
    reader = (ROOT / "webapp" / "materialize.py").read_text(encoding="utf-8")
    assert "current_taglines" in reader                # 讀的那一端確實接在 materialize（不是沒接線才乾淨）
    assert "write_taglines" not in reader


def test_layer_note_ledger_is_written_only_interactively() -> None:
    """層說明 ledger（A3、append-only；個股頁 plan S4a）只由互動 session 寫（`python -m alpha layer-note --add`）：
    daily 的封閉步驟清單不得出現它；心跳與 `audit invariants`（daily 第 14 步）只讀 ledger 與 registry，
    不得呼叫寫入端——要讓無人值守寫它必須重做一次 sandbox impact review（OPERATIONS「層說明 ledger」）。

    2026-10-07（S4b）：daily ⑬ 多了 `webapp materialize --layer-notes`（閱讀頁，**只讀**）。原本比對的是子字串
    `layer-note`，會把唯讀旗標也算進去——改成比對寫入子命令的 argv 記號 `"layer-note"`（`--layer-notes` 是另一個記號），
    並把閱讀頁那一端（`webapp/materialize.py`、`webapp/layer_notes.py`）也列進「只讀、不得碰寫入函式」。"""
    from crons.daily_task import DAILY_STEPS

    assert "layer-note" not in RULES.read_text(encoding="utf-8")
    tokens = [token for step in DAILY_STEPS for token in step.argv]
    assert "layer-note" not in tokens                  # 寫入子命令不在任何一步的 argv
    assert '"layer-note"' not in (ROOT / "crons" / "daily_task.py").read_text(encoding="utf-8")
    assert "--layer-notes" in tokens                   # 讀的那一端確實在 daily（閱讀頁每天重建，不是沒接線才乾淨）
    heartbeat = (ROOT / "crons" / "heartbeat.py").read_text(encoding="utf-8")
    assert "_layer_note_lines" in heartbeat           # 讀的那一端確實在心跳裡（不是因為沒接線才乾淨）
    readers = heartbeat + "".join((ROOT / "audit" / name).read_text(encoding="utf-8")
                                  for name in ("checks.py", "sources.py"))
    readers += "".join((ROOT / "webapp" / name).read_text(encoding="utf-8")
                       for name in ("materialize.py", "layer_notes.py"))
    assert "materialize_layer_notes" in readers        # 閱讀頁的 materializer 確實在被掃的檔案裡
    for writer in ("write_note", "append_note_record", "register_note_watches"):
        assert writer not in readers, writer
