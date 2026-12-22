"""crons/daily_task.py — **唯一有時間觸發的無人值守排程**（Phase 1 Step 1.2a，2026-09-24；A1、C1、C4、C6）。

由 Windows 工作 `StockBotv2-Daily` 每天觸發（時間只住 `config/daily_routine.json` 的 `schedule`，
註冊命令 `scripts/register_daily_task.py` 由它導出）。它取代三個東西：Codex daily automation（抓資料、
機械段、materialize）、`StockBotv2-Heartbeat`（心跳＋發送）、`StockBotv2-FxSync`（FX 同步）。
2026-12-06 起 ⑰b（原本是最後一步 ⑳，2026-12-10 搬到收工標記之後）會**啟動**第二個工作 `StockBotv2-Drain`（排程 drain，
B 試跑；它沒有自己的時間觸發）——研究在那個工作自己的行程裡跑（`crons/scheduled_drain.py`），不在本程式裡；本程式照舊不做研究、
不叫有工具的 LLM。2026-12-10 起 drain 觸發的日子 ⑲ 不寄短版，讓給 drain 收尾寄、最晚照寄時刻照寄（`crons/brief_send.py`）。

## 目標（C4）：心跳不靠 LLM；其他步驟可以用 LLM，但 LLM 只產出提議，由程式驗證後寫入

- **步驟清單是程式寫死的封閉清單 `DAILY_STEPS`**——LLM 不決定跑什麼。清單相等由
  `tests/test_daily_task.py` 逐項斷言（守門：不得出現 `webapp serve`、任意欄位寫入者、git 寫入、LLM CLI）。
- 六個 LLM 步驟只提議 JSON。分類、語意預篩、摘要、線索分流不用工具，外部雷達和 T2 輪詢可搜尋。
  `crons/daily_executor.py` 依設定選 CLI，提議與程式驗證寫入分開。
  `llm.executor=none` 時提議與套用都記 `skipped`，這也是 R2-a 的回滾開關；雷達另有 `radar.enabled`（沒有那一段＝關閉）。
- 每步獨立 subprocess（`shell=False`、venv python、cwd＝repo root）＋timeout，**失敗記錄後繼續**（fail-soft）。

## 「LLM 失敗心跳照發」怎麼在同一個排程裡成立（`crons/heartbeat_task.py` 的第一條理由，Step 1.2b 刪檔時搬來）

舊心跳刻意是**獨立排程**，不掛在 Codex daily 底下：掛在 LLM 底下的話，LLM 沒起來就沒有心跳——而「LLM 沒起來」
正是心跳要讓人看得見的失敗之一。合併成一個排程之後，這條規則改由**這支程式本身**在結構上保證，不靠 LLM 起得來：
LLM 只是清單裡的步驟（⑦a、⑩b），各有 timeout、失敗只記錄；心跳與發送是 `essential` 步驟，deadline 之後仍會跑。
唯一例外是保險檢查觸發（見下）——那時連心跳都不跑，改由 `crons/routine_hint.py` 在開 session 時說。

## 為什麼永遠 exit 0（從 `crons/heartbeat_task.py` 搬來的理由）

心跳的下游是人眼，它一旦不發人就什麼都看不到；通知失敗依 `AGENTS.md` 是 best-effort，**不得阻斷**
（通知不是 authority）。失敗留在執行紀錄 `library/private/heartbeat/daily_run_<日期>.json`，
心跳段 1 逐條印出；今天沒有紀錄或紀錄說中止時，`crons/routine_hint.py` 在開 session 時說出來。

## 為什麼是 Python 不是 `.cmd`（同上）

`cmd.exe` 以 OEM codepage（本機 cp950）讀檔，而檔案是 UTF-8，中文註解被拆成無效指令——
不要為了「排程器習慣跑 .cmd」而讓一個檔案用一種讀不懂自己的編碼。

## 為什麼發送走 subprocess 不走 import（同上）

**outbound surface 只有一個入口**：`scripts/publish_daily_brief.py`。它的每一條限制（host、logical channel、
content class）由 `notifications/publisher.py` 強制，不靠 prompt。心跳一律以檔案交給它（`--brief-file`）：
Windows PowerShell 5.1 的管線會把中文換掉。

## daily 自己當掉就一則都沒有——所以有三道保證

1. **最外層保證**：進步驟迴圈之前的任何例外（config 解析、自我比對、import）都被接住並寫進紀錄，
   之後照樣組心跳＋發送。
2. **全域 deadline**：`execution_time_limit_minutes` 減去必要步驟（收尾、心跳、發送）的保留時間；
   到了就跳過剩下的非必要步驟，直接收尾組心跳。
3. **`crons/routine_hint.py`**：過了時間今天仍沒有紀錄 → 開 session 時第一句就說。

## 保險檢查（N4；主控制是各 CLI 的權限設定與逐次事件檢查，這一道是保險）

開頭記 `git rev-parse HEAD`＋`git status --porcelain`（不乾淨→照跑，段 1 亮 ⚠）。每個 LLM 步驟的前後
各記一份指紋（先 `.env`、`.git/config`、`.claude/settings.local.json` 的 sha256；`.git/config` 變了就**不再跑
任何 git**，因為 `core.fsmonitor` 等設定會讓 `git status` 執行外部程式；再跑帶 `-c core.fsmonitor=false`
的 git）。任何不同 → 跳過其後**所有**步驟，包括心跳與發送（心跳會 import 被改過的 tracked 檔），
紀錄標 `integrity_violation`。零工具下它理應永不觸發——觸發就是事故。

用法：
    python crons/daily_task.py              # 正常的每日動作（會真的發一則到 Discord）
    python crons/daily_task.py --dry-run    # 印步驟清單與 config 時間，不執行
"""
from __future__ import annotations

import argparse
import functools
import hashlib
import json
import os
import re
import subprocess
import sys
import uuid
import xml.etree.ElementTree as ET
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor
from concurrent.futures import wait as futures_wait
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

#: 執行紀錄、心跳產出、批次檔都住 ignored private runtime——不是 authority，不進 Git。
OUT_DIR = ROOT / "library" / "private" / "heartbeat"
LOG_PATH = OUT_DIR / "daily_task.log"
PYTHON = ROOT / ".venv" / "Scripts" / "python.exe"
CONFIG_PATH = ROOT / "config" / "daily_routine.json"
RUN_RECORD_SCHEMA = "daily-run-v1"

#: 保險檢查比對的三個檔（N4；第 2 輪 X1）。`.claude/settings.local.json` 被 `.gitignore` 忽略，
#: 寫進去的 hook 下次開 session 會執行——所以它不能只靠 `git status` 看。
FINGERPRINT_FILES: tuple[str, ...] = (".env", ".git/config", ".claude/settings.local.json")
#: `claude -p` 的內建 `agents-md` plugin 會沿 cwd 往上找的指令檔（R2-a NB-11）——cwd 與上層一律不得有。
INSTRUCTION_FILES: tuple[str, ...] = ("AGENTS.md", "CLAUDE.md", "CLAUDE.local.md")
#: 有總時限或可只丟一批的 LLM 步驟（9E.4）：剩下的時間不到這麼多分鐘就不再開新的一批（開了也只會逾時被丟）。
MIN_BATCH_MINUTES = 0.5


def _dir_digest(path: Path) -> str | None:
    """目錄下每個檔（名稱＋sha256）的合併 digest；目錄不存在回 None。`.git/hooks` 被 git 忽略、卻會被執行。"""
    if not path.is_dir():
        return None
    digest = hashlib.sha256()
    for child in sorted(p for p in path.rglob("*") if p.is_file()):
        digest.update(child.relative_to(path).as_posix().encode("utf-8"))
        try:
            digest.update(hashlib.sha256(child.read_bytes()).digest())
        except OSError as exc:
            digest.update(f"unreadable:{type(exc).__name__}".encode("utf-8"))
    return digest.hexdigest()
GIT_SAFE = ("git", "-c", "core.fsmonitor=false")


@dataclass(frozen=True)
class DailyStep:
    """一步。`argv` 不含 interpreter（執行時補上 venv python）；`{…}` 是執行期代入的樣板。"""

    key: str
    label: str
    argv: tuple[str, ...]
    timeout_minutes: float
    writes: bool
    network: bool
    #: command｜capture（stdout JSON 以 run_id 封套寫進 private 檔）｜llm｜integrity｜apply｜heartbeat｜publish
    kind: str = "command"
    #: deadline 到了也要跑（收尾、心跳、發送）。
    essential: bool = False
    #: capture 的輸出檔名樣板（在 OUT_DIR 下）。
    capture: str | None = None
    #: 前置步驟（它不是 ok 就跳過這一步：LLM 不拿舊批次去跑、套用不套沒成功的提議）。
    requires: str | None = None
    #: LLM 步驟的任務（`triage`｜`prescreen`｜`radar`｜`poll`）——決定 prompt、schema、批次與結果檔、timeout 與分批大小。
    llm_task: str | None = None
    #: 這一步只在 config 的 `<switch>.enabled` 為 true 時跑（Phase 7 Step 7.0f：`radar`）；關閉時記 skipped。
    switch: str | None = None


#: ⚠ **封閉清單**：順序、argv、timeout、寫入與連網宣告都由 `tests/test_daily_task.py` 逐項斷言。
#: 改這裡＝改無人值守可執行面 → 同一個 change 做 sandbox impact review 五步（`docs/OPERATIONS.md`）。
#: 刻意不列：`catalyst_watch.py`、`engine_b.cli trace-backlog`、`harvest-health`（唯一消費者是退役的
#: LLM brief；心跳自己讀 harvest_log）、`event_watch sweep`（互動版 T2；無人值守版是下面的 ⑩d–⑩g）。
#: ⚠ 用 WebSearch 的無人值守步驟只有兩組，而且**都只產出提議、不判定**：①b–①e 外部雷達（Phase 7 Step 7.0f；使用者 Q5）
#: 只寫 secondary lead、不喚醒語意 watch；⑩d–⑩g T2 輪詢（2026-10-06 使用者指示）只記「查過」與掛命中、不改 watch 狀態——
#: 「算不算它在等的東西」仍在互動判定。網址都必須出自同一次搜尋結果，其餘由 `engine_b/radar.py`／`engine_b/watch_poll.py` 驗證後寫。
DAILY_STEPS: tuple[DailyStep, ...] = (
    DailyStep("01_harvest", "harvest（X／EDGAR／MOPS／feeds）",
              ("crons/harvest_leads.py",), 20, True, True),
    # ①a 找帳號每週那一步（Phase 9D Step 9D.4；付費上限 [1045]）：零 LLM；關著、不是 weekly_weekday 那天、單價沒核過都只印原因、exit 0。
    # 只寫 library/private/source_scout/（不寫任何 registry），但宣告 writes=True：別的 writer 持鎖時整步跳過——
    # 兩個行程同時記同一本花費帳，上限檢查會各自放行（上限只在單一 writer 下成立）。
    DailyStep("01a_source_scout", "找帳號：影子試用與倒著找（每週一次；關著或不是那一天只印原因）",
              ("-m", "engine_b.source_scout", "weekly"), 10, True, True),
    # ①b–①e 外部雷達：harvest 之後、⑥ triage 批次之前（同一輪就進 triage，排在所有非雷達 lead 之前——12-10 改）。
    # ①b 只寫 library/private 的批次檔（不寫共用 state，所以不取鎖）；①e 寫 lead registry。
    DailyStep("01b_radar_prepare", "外部雷達：組主題與在盯的條件（不讀持股）",
              ("-m", "engine_b.radar", "prepare", "--run-id", "{run_id}", "--out", "{radar_batch}"),
              2, False, False, switch="radar"),
    DailyStep("01c_radar_propose", "外部雷達提議（只開 WebSearch、只回 JSON）",
              (), 10, False, True, kind="llm", requires="01b_radar_prepare", llm_task="radar", switch="radar"),
    DailyStep("01d_integrity_after_radar", "保險檢查（LLM 步驟前後指紋）",
              (), 1, False, False, kind="integrity", essential=True),
    DailyStep("01e_radar_apply", "外部雷達套用（網址須出自同一次搜尋、去重、每日上限後寫 secondary lead）",
              ("-m", "engine_b.radar", "apply", "--file", "{radar_result}", "--batch", "{radar_batch}",
               "--run-id", "{run_id}"),
              2, True, False, kind="apply", requires="01c_radar_propose", switch="radar"),
    DailyStep("02_engine_c_etl", "Engine C 行情與財務 ETL",
              ("engine_c/etl_yfinance.py",), 15, True, True),
    # ②b（Phase 3 Step 3.2，使用者定案 #15）：機械歷史表增量——價格整段重抓（股利會回頭改 adjusted）、
    # EDGAR 只在 submissions 有新申報時重抓 companyfacts。零 LLM；單檔失敗記進報告、不 fail 整步。
    DailyStep("02b_history_incremental", "Engine C 機械歷史表增量（收盤、EDGAR 新申報、封面股數）",
              ("-m", "engine_c.history_backfill", "--incremental"), 15, True, True),
    # ②c 財報落後自動補（2026-12-15 使用者「Ok go」；OPERATIONS「財報落後自動補」sandbox review）：台股季報股數、日本、
    # 韓國——過了法定期限、庫裡還沒有那一期才連網，補過仍落後的 7 天重查；只走各模組的 sync。
    DailyStep("02c_filing_autosync", "財報落後自動補（台股季報股數、日本、韓國；過了法定期限還沒拿到才連網）",
              ("-m", "engine_c.filing_autosync"), 15, True, True),
    DailyStep("03_fx_sync", "FX 觀測同步（取代 StockBotv2-FxSync）",
              ("scripts/sync_fx_observations.py",), 5, True, True),
    DailyStep("04_beta_snapshot", "beta 技術面與曝險快照",
              ("scripts/daily_beta_snapshot.py", "--format", "markdown", "--risk-view", "changes"),
              10, True, True),
    DailyStep("05_outcome", "追蹤表與問責（outcome）",
              ("scripts/outcome_if_settled_today.py",), 10, True, True),
    # ⑥ 連網：`--by-priority` 以 strict 模式讀 Google Sheet 持股（R2-a NB-5）；Sheet 讀不到時它 exit 2、triage 記 batch_failed。
    # 2026-10-27（failure log #105）起截上限前先替沒有原文的 lead 抓全文（EDGAR 主文件＋6-K／8-K 附件、MFN、一手 feed
    # 同主機——與 ⑩a 同一組 fetcher、同一個存檔，一輪最多 `lead_text.FETCH_LIMIT_PER_RUN` 份），看不到內文的不送分類；
    # 時限因此由 3 分鐘放到 6 分鐘。argv 不變。
    DailyStep("06_triage_batch", "triage 批次（先抓內文、上限由 CLI 截斷）",
              ("-m", "engine_b.cli", "list", "--status", "pending", "--by-priority",
               "--triage-batch", "--json"),
              6, False, True, kind="capture", capture="triage_batch_{date}.json"),
    DailyStep("07a_triage_propose", "triage 提議（零工具、只回 JSON）",
              (), 15, False, True, kind="llm", requires="06_triage_batch", llm_task="triage"),
    DailyStep("08_integrity_after_triage", "保險檢查（LLM 步驟前後指紋）",
              (), 1, False, False, kind="integrity", essential=True),
    DailyStep("07b_triage_apply", "triage 套用（程式逐則驗證後寫入）",
              ("-m", "engine_b.cli", "triage-apply", "--file", "{triage_result}",
               "--batch", "{triage_batch}", "--run-id", "{run_id}"),
              3, True, False, kind="apply", requires="07a_triage_propose"),
    DailyStep("07c_classification_health", "分類完整性檢查",
              ("-m", "engine_b.cli", "classification-health"), 2, False, False),
    DailyStep("09_consume_fired", "fired 追源 watch 排回 pq1",
              ("-m", "engine_b.cli", "consume-fired"), 3, True, False),
    DailyStep("10_todo_sync", "待辦池同步（含 watch 比對與到期）",
              ("-m", "engine_b.todo", "sync"), 5, True, False),
    # ⑩a–⑩c 語意預篩（Phase 1 Step 1.4；C7）：只標旗、不判定（G7）。⑩a 照抓全文（互動判定也用得到），
    # ⑩b／⑩c 跟著 `llm.executor`。⑩a 只寫 library/private（全文存檔、批次檔），不寫共用 state，所以不取鎖。
    DailyStep("10a_prescreen_prepare", "語意預篩：選醒來的語意 watch、以程式抓全文",
              ("-m", "engine_b.event_watch", "prescreen-prepare", "--run-id", "{run_id}",
               "--out", "{prescreen_batch}"), 10, False, True),
    DailyStep("10b_prescreen_propose", "語意預篩提議（零工具、只回標旗 JSON）",
              (), 15, False, True, kind="llm", requires="10a_prescreen_prepare", llm_task="prescreen"),
    DailyStep("10b_integrity_after_prescreen", "保險檢查（LLM 步驟前後指紋）",
              (), 1, False, False, kind="integrity", essential=True),
    DailyStep("10c_prescreen_apply", "語意預篩套用（程式驗引文逐字後只寫 semantic_flag）",
              ("-m", "engine_b.event_watch", "prescreen-apply", "--file", "{prescreen_result}",
               "--batch", "{prescreen_batch}", "--run-id", "{run_id}"),
              3, True, False, kind="apply", requires="10b_prescreen_propose"),
    # ⑩d–⑩g T2 輪詢（2026-10-06 使用者指示）：在 ⑩ sync 之後——到期與 T0 已處理過，只查還 active 的等待。
    # 只查、只掛命中、不改狀態；判定在互動（`python -m engine_b.watch_poll queue`）。⑩d 只寫 library/private 的批次檔，不取鎖。
    DailyStep("10d_poll_prepare", "T2 輪詢：挑到期該查的等待（每日上限見 config/event_watch.json；不讀持股）",
              ("-m", "engine_b.watch_poll", "prepare", "--run-id", "{run_id}", "--out", "{poll_batch}"),
              2, False, False),
    DailyStep("10e_poll_propose", "T2 輪詢提議（只開 WebSearch、只回 JSON；每條一次呼叫）",
              (), 3, False, True, kind="llm", requires="10d_poll_prepare", llm_task="poll"),
    DailyStep("10f_integrity_after_poll", "保險檢查（LLM 步驟前後指紋）",
              (), 1, False, False, kind="integrity", essential=True),
    DailyStep("10g_poll_apply", "T2 輪詢套用（查詢詞須真的送出、網址須出自同一次搜尋；只記查過與掛命中）",
              ("-m", "engine_b.watch_poll", "apply", "--file", "{poll_result}", "--batch", "{poll_batch}",
               "--run-id", "{run_id}"),
              3, True, False, kind="apply", requires="10e_poll_propose"),
    # ⚠ 2026-12-06（Phase 9A Step 9A.3）：退役每日空轉的 `11_standing_go`（常規清單為空；`engine_b.todo standing-go` CLI 保留供手動相容）。
    # ⑪b–⑪e 每日摘要（2026-10-07 使用者指示：「Lead 抓了哪些 TL;DR、Websearch 大事件 TL;DR」）：LLM 只寫兩段 TL;DR，
    # 每句都要指得回今天的 lead；⑪e 由程式驗證後寫 digest_<日期>.json（只寫 library/private/heartbeat，不取鎖）。
    # 待你決定、健康度、todo 不經 LLM，⑱ 心跳用程式組。LLM 失敗時沒有摘要檔，心跳照發並說「今天沒產生」。
    DailyStep("11b_digest_prepare", "每日摘要：組今天的 lead 與雷達收下的新聞（不讀持股）",
              ("-m", "engine_b.digest", "prepare", "--run-id", "{run_id}", "--out", "{digest_batch}"), 2, False, False),
    DailyStep("11c_digest_propose", "每日摘要提議（零工具、只回 JSON）",
              (), 5, False, True, kind="llm", requires="11b_digest_prepare", llm_task="digest"),
    DailyStep("11d_integrity_after_digest", "保險檢查（LLM 步驟前後指紋）",
              (), 1, False, False, kind="integrity", essential=True),
    DailyStep("11e_digest_apply", "每日摘要套用（程式驗每句引用的 lead id 都在今天的資料裡）",
              ("-m", "engine_b.digest", "apply", "--file", "{digest_result}", "--batch", "{digest_batch}",
               "--run-id", "{run_id}"), 2, False, False, kind="apply", requires="11c_digest_propose"),
    # ⑪f–⑪i 線索分流的影子（Phase 9E Step 9E.6）：每則待查線索（triaged_go）提議一次 park／chase，**影子期只追加影子帳、
    # 不寫任何線索**（`library/private/lead_split/`，不取鎖）。批次照抄 ⑪b 的影響對照——⑪b 沒成功就跳過（requires），
    # 對照檔帶錯誤時 ⑪f 自己失敗並印原因：缺席不補 0（L11-6 ④①）。模型零工具、Sonnet（`llm.step_models.lead_split`）。
    DailyStep("11f_split_prepare", "線索分流：組待查線索的批次（照抄影響對照、附名冊與圖、同網址已停放的）",
              ("-m", "engine_b.lead_split", "prepare", "--run-id", "{run_id}", "--out", "{split_batch}"),
              3, False, False, requires="11b_digest_prepare"),
    DailyStep("11g_split_propose", "線索分流提議（零工具、只回 JSON）",
              (), 10, False, True, kind="llm", requires="11f_split_prepare", llm_task="lead_split"),
    DailyStep("11h_integrity_after_split", "保險檢查（LLM 步驟前後指紋）",
              (), 1, False, False, kind="integrity", essential=True),
    DailyStep("11i_split_apply", "線索分流套用（影子：程式驗證後只追加影子帳，不寫線索）",
              ("-m", "engine_b.lead_split", "apply", "--file", "{split_result}", "--batch", "{split_batch}",
               "--run-id", "{run_id}"), 2, False, False, kind="apply", requires="11g_split_propose"),
    DailyStep("12_fiscal_year_backfill", "XBRL 基期補值（mechanical 欄位）",
              ("scripts/backfill_fiscal_year_results.py", "--write"), 10, True, True),
    # `--layer-notes`（2026-10-07 個股頁 plan S4b）：層說明閱讀頁，**只讀** ledger——寫層說明只在互動 session
    # （`tests/test_codex_daily_permissions.py::test_layer_note_ledger_is_written_only_interactively`）。
    # 2026-12-06（Phase 9A Step 9A.3 止血＋退役）：
    # - 退役 `--watches`（2.33 MB APP 孤兒快取；不動 `event_watches.json`）與 `--scorecard`（每日抓 200 檔價、由 9D 接手）。
    # - `--registry-listed` 改為 `--active-pages --prune-inactive`（只物化有現行敘事／已持有／有故事頁／追蹤中的活躍頁，跳過無敘事 113 檔）。
    # 2026-12-09（Phase 9C Step 9C.4）：多 `--buyer-health`（首頁健康度條；唯讀 Engine C 的需求錨序列，OPERATIONS sandbox impact review）。
    # 2026-12-12（Phase 9D Step 9D.3）：多 `--discovery-map`（成績單「誰在指路」；唯讀 lead／等待 registry、缺層帳、圖與追蹤表
    # artifact，不取價、不寫 authority；OPERATIONS sandbox impact review）。
    DailyStep("13_materialize", "APP materialize",
              ("-m", "webapp", "materialize", "--tracked", "--active-pages", "--prune-inactive",
               "--structure-table", "--beta", "--graph-walk", "--positions", "--structure-readings",
               "--candidates", "--layer-notes", "--buyer-health", "--discovery-map"),
              30, True, True),
    DailyStep("14_health_audit", "健康審查",
              ("query/health_audit.py", "--local", "--json"),
              5, False, False, kind="capture", capture="health_{date}.json"),
    DailyStep("15_invariants", "六條 invariant",
              ("-m", "audit", "invariants", "--json"),
              5, False, False, kind="capture", capture="invariants_{date}.json"),
    # ⑯ 含 Drive 異地（2026-10-06 使用者指示；原本是 `--no-drive`，09-10 之後沒有任何一份上 Drive）：
    # 上傳失敗時本機備份照留、exit 3，這一步記失敗、心跳段 1 與摘要行現形。⑯b 驗這一份能不能還原——
    # 沒驗過的備份不算備份；不設 requires：Drive 失敗不該連累本機那份的驗證。
    DailyStep("16_backup", "本機備份＋Drive 異地（上傳失敗 exit 3，本機照留）",
              ("scripts/backup_private.py", "run"), 15, True, True),
    DailyStep("16b_backup_verify", "備份還原驗證（restore 到暫存、checksum／integrity／逐表筆數）",
              ("scripts/backup_private.py", "verify-restore"), 5, True, False),
    DailyStep("17_finalize", "收尾（驗 state、釋放鎖、收工標記）",
              ("scripts/finalize_daily_state.py",), 2, True, False, essential=True),
    # ⑰b 排程 drain 觸發（2026-12-06 使用者同意 B 試跑；2026-12-10 由最後一步 ⑳ 搬到收工標記之後）：daily **自己不做研究**
    # （`pq1.drain_limit_per_run=0`、D12 照舊），只**啟動另一個 Windows 工作** `StockBotv2-Drain`——研究在那個工作自己的行程、
    # 權限與紀錄裡跑（`crons/scheduled_drain.py run`；能力面見 docs/OPERATIONS.md「排程 drain」）。這一步唯一的動作是
    # `schtasks /Run`；開關關著、不在試跑期、或走到這一步已過截止時刻（`drain.trigger_cutoff_local`）就不觸發，也寫理由。
    # 不是 essential：deadline 到了就跳過——daily 拖晚的那天不該在你開工後才開跑研究。
    # 為什麼搬到 ⑱ 之前（Phase 9C Step 9C.5 讀②修正）：短版改成跟著 drain 走（`crons/brief_send.py`）——⑱ 組的時候今天的
    # 觸發紀錄要已經在（短版頂端那一行講今天），⑲ 要讀得到「今天觸發了沒」才知道該不該讓給 drain 收尾寄；drain 也早三分鐘開工。
    # ⑰ 已寫收工標記、放了鎖，drain 的 writer_guard 放行；⑱／⑱b／⑲ 只寫 library/private 的 derived 檔，不和 drain 搶寫入。
    DailyStep("17b_drain_trigger", "觸發排程 drain（啟動另一個 Windows 工作；daily 自己不做研究）",
              ("-m", "crons.scheduled_drain", "trigger"), 1, False, False),
    # ⑱ 同時寫 Discord 摘要行與今天的快照（Phase 1 Step 1.8）：兩者都在 library/private/heartbeat/，derived、不是 authority。
    # drain 觸發的日子這一份只給 APP 每日頁先頂著（與照寄時的退路）；寄出去的那一份由 drain 收尾或照寄時刻重組、重寫快照。
    DailyStep("18_heartbeat", "組心跳（計數器零 LLM、零網路）＋ Discord 短版",
              ("-m", "crons.heartbeat", "--out", "{brief}", "--summary-out", "{summary_file}", "--write-snapshot",
               "--brief-out", "{short_brief}"),
              8, False, False, kind="heartbeat", essential=True),  # 2026-12-05：3 分鐘逾時，短版沒寫出、推播失敗（11-24 117 秒→12-04 171 秒→12-05 180 秒；failure log #196）
    # ⑱b「每日」頁（2026-10-07）：短版照抄進 APP，排在 ⑲ 之前（手機上 Discord 切段時，APP 那一頁是同一則的完整版）。
    # 完整心跳五段不進 APP（同日使用者：「不需要給我看的…拿掉」）——它留在 heartbeat 目錄給互動 session 查細節。
    # 只寫 library/private/app/state 的 derived cache（不取鎖）；失敗不擋 ⑲（APP 那一頁會顯示舊的、標 stale）。
    DailyStep("18b_materialize_daily", "APP「每日」頁（照抄短版）",
              ("-m", "webapp", "materialize", "--daily"), 2, False, False, essential=True),
    # ⑲ 寄短版（2026-12-10 Phase 9C Step 9C.5 讀②修正；使用者選「07:30 前」）：今天 drain 觸發了就**不寄**、讓給 drain 收尾
    # （最晚 `drain.brief_deadline_local` 由照寄的 Windows 工作照寄）；沒觸發就當場寄 ⑱ 寫好的那一份。寄的動作仍只走
    # `scripts/publish_daily_brief.py`（outbound 唯一入口）；一天只寄一次由 `brief_send_<日期>.json` 的 O_EXCL 建檔保證。
    DailyStep("19_publish", "寄 Discord 短版（drain 觸發了就讓給 drain 收尾寄，最晚照寄時刻照寄）",
              ("-m", "crons.brief_send", "daily"),
              3, False, True, kind="publish", essential=True),
)

#: 必要步驟在 deadline 之後仍要跑，所以要保留這麼多分鐘；另加 2 分鐘給行程本身。
RESERVE_SLACK_MINUTES = 2.0


def essential_reserve_minutes(steps: Sequence[DailyStep] = DAILY_STEPS) -> float:
    return sum(s.timeout_minutes for s in steps if s.essential) + RESERVE_SLACK_MINUTES


def call_timeout_minutes(step: DailyStep, llm: Mapping[str, Any] | None,
                         radar: Mapping[str, Any] | None = None) -> float:
    """**每一次**呼叫的 timeout。LLM 步驟住 config（`llm.<task>_timeout_minutes`；雷達住 `radar.timeout_minutes`）；
    其餘寫死在清單（非 LLM 步驟只呼叫一次）。"""
    if step.kind == "llm" and step.llm_task == "radar":
        return float((radar or {}).get("timeout_minutes") or step.timeout_minutes)
    if step.kind == "llm" and llm is not None and step.llm_task:
        return float(llm.get(f"{step.llm_task}_timeout_minutes") or step.timeout_minutes)
    return step.timeout_minutes


def chunk_items(batch: Sequence[Mapping[str, Any]], size: int, *, key: str | None = None) -> list[list[Any]]:
    """LLM 步驟的分批。`key` 沒給＝每批 `size` 筆（與以前逐字相同）；給了＝每批最多 `size` 個**不同的 key**
    （預篩照文件分：同一份文件叫醒的幾條同一批、全文只放一次，#96）。同 key 必須相鄰才同批——⑩a 已照文件排好。"""
    size = max(1, int(size))
    if not key:
        return [list(batch[start:start + size]) for start in range(0, len(batch), size)]
    chunks: list[list[Any]] = []
    current: list[Any] = []
    seen: set[str] = set()
    for item in batch:
        value = str(item.get(key))
        if value not in seen and len(seen) >= size:
            chunks.append(current)
            current, seen = [], set()
        current.append(item)
        seen.add(value)
    if current:
        chunks.append(current)
    return chunks


#: 有整步總時限的 LLM 步驟（Phase 9E Step 9E.4）：每日硬上限的單位是分鐘、不是份數——呼叫次數沒有上限，
#: 到時限不再開新的一批；這種步驟可以同時跑多個 `claude -p`、單批逾時或壞 JSON 只丟那一批。
TIME_LIMITED_LLM_TASKS: tuple[str, ...] = ("prescreen", "lead_split")


def step_time_limit_minutes(step: DailyStep, llm: Mapping[str, Any] | None) -> float | None:
    """整步總時限（`llm.<task>_total_minutes`）；沒有總時限的步驟回 None（照「每次 × 最多幾次」算）。"""
    if step.kind == "llm" and llm is not None and step.llm_task in TIME_LIMITED_LLM_TASKS:
        return float(llm[f"{step.llm_task}_total_minutes"])
    return None


def max_llm_calls(step: DailyStep, llm: Mapping[str, Any] | None) -> int:
    """LLM 步驟最多會分成幾次呼叫＝ceil(每日上限 ÷ 每次幾筆)。上限各住自己的 SSOT（triage：`triage.daily_limit`；
    T2：`sweep_budget_per_run`，在 config/event_watch.json）；雷達一輪一次。
    ⚠ 2026-10-06 R2 條件 2：原本加總只算一次呼叫，帳面 245／300 的餘裕在真的分多批的日子並不存在。
    預篩（9E.4 起）沒有呼叫次數上限——它的上限是整步總時限（`step_time_limit_minutes`），這裡拒答，不猜一個數。"""
    if step.kind != "llm" or llm is None or step.llm_task in (None, "radar", "digest"):
        return 1
    if step.llm_task in TIME_LIMITED_LLM_TASKS:
        raise ValueError(f"{step.llm_task} 沒有呼叫次數上限：整步用總時限 llm.{step.llm_task}_total_minutes（9E.4）")
    if step.llm_task == "triage":
        from engine_b.routine_config import triage_daily_limit

        cap, chunk = triage_daily_limit(), int(llm["triage_chunk_size"])
    else:
        from engine_b.event_watch import load_config

        cap, chunk = load_config()["sweep_budget_per_run"], int(llm["poll_chunk_size"])
    return max(1, -(-int(cap) // max(1, chunk)))


def step_timeout_minutes(step: DailyStep, llm: Mapping[str, Any] | None,
                         radar: Mapping[str, Any] | None = None) -> float:
    """這一步的**最壞情況**：有總時限的步驟就是總時限（每一批的 timeout 被夾在剩下的時限內）；
    其餘＝每次呼叫的 timeout × 最多幾次呼叫（非 LLM 步驟就是清單上的值）。總時限加總用它。"""
    limit = step_time_limit_minutes(step, llm)
    if limit is not None:
        return limit
    return call_timeout_minutes(step, llm, radar) * max_llm_calls(step, llm)


def total_timeout_minutes(steps: Sequence[DailyStep] = DAILY_STEPS,
                          llm: Mapping[str, Any] | None = None, radar: Mapping[str, Any] | None = None) -> float:
    return sum(step_timeout_minutes(s, llm, radar) for s in steps)


# ---------------------------------------------------------------------------
# 執行期
# ---------------------------------------------------------------------------

@dataclass
class Completed:
    returncode: int
    stdout: str
    stderr: str


Runner = Callable[..., Completed]


def _default_runner(argv: Sequence[str], *, cwd: Path, timeout: float | None,
                    env: Mapping[str, str] | None = None) -> Completed:
    completed = subprocess.run(
        list(argv), cwd=str(cwd), capture_output=True, text=True, encoding="utf-8",
        errors="replace", timeout=timeout, shell=False,
        env=dict(env) if env is not None else None,
    )
    return Completed(completed.returncode, completed.stdout or "", completed.stderr or "")


def _tail(text: str, limit: int) -> str:
    text = (text or "").strip()
    return text if len(text) <= limit else "…" + text[-limit:]


def _slot_error(slot: Path) -> str | None:
    """兩個執行器共用。目錄只在整步開始時建立，重用前不修復或清空。"""
    try:
        if not slot.is_absolute() or slot.resolve(strict=True) != slot or slot.is_symlink():
            return "工作目錄路徑已變或重新導向"
        if any(slot.iterdir()):
            return "不是空目錄"
        instructions = [str(p / name) for p in (slot, *slot.parents) for name in INSTRUCTION_FILES
                        if (p / name).exists() or (p / name).is_symlink()]
        if instructions:
            return f"或上層目錄有指令檔 {instructions[:3]}"
    except (OSError, RuntimeError) as exc:
        return f"工作目錄未核（{type(exc).__name__}）"
    return None


@dataclass
class DailyRun:
    """一輪 daily 的全部可變狀態；測試以注入 runner／clock／路徑驅動它。"""

    root: Path = ROOT
    out_dir: Path = OUT_DIR
    config_path: Path = CONFIG_PATH
    python: str = ""
    runner: Runner = _default_runner
    clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc)
    steps: Sequence[DailyStep] = DAILY_STEPS
    lock_path: Path | None = None
    marker_path: Path | None = None
    schtasks_query: Callable[[str], str | None] | None = None
    #: LLM 呼叫（預設由 `daily_executor.prepare` 選擇）；測試注入假的，不真的叫模型。
    llm_runner: Callable[..., Any] | None = None
    #: 子行程環境的來源（預設 os.environ）；測試用它證明白名單擋得住憑證。
    parent_env: Mapping[str, str] | None = None
    record: dict[str, Any] = field(default_factory=dict)
    schedule: dict[str, Any] | None = None
    llm: dict[str, Any] | None = None
    #: `radar` 區塊（Phase 7 Step 7.0f）；讀壞了是 None，只讓雷達三步記 skipped（同 LLM 設定壞掉的處理）。
    radar: dict[str, Any] | None = None
    lock_ok: bool = False
    lock_reason: str | None = None
    fingerprint_before: dict[str, Any] | None = None
    aborted: str | None = None
    deadline: datetime | None = None

    # ---- 路徑與樣板 -----------------------------------------------------
    def __post_init__(self) -> None:
        if not self.python:
            self.python = str(PYTHON) if PYTHON.is_file() else sys.executable
        started = self.clock()
        local = started.astimezone()
        self.date = local.strftime("%Y-%m-%d")
        self.run_id = uuid.uuid4().hex
        self._writer_key = uuid.uuid4().hex
        self.record = {
            "schema": RUN_RECORD_SCHEMA,
            "run_id": self.run_id,
            "date": self.date,
            "started_at": started.isoformat(),
            "finished_at": None,
            "status": "running",
            "head": None,
            "dirty_paths": [],
            "schedule_check": {"status": "unknown", "reason": "尚未比對"},
            "writer_lock": None,
            "pre_loop_error": None,
            "integrity_violation": None,
            "deadline_at": None,
            "llm_executor": None,
            "steps": [],
        }

    @property
    def record_path(self) -> Path:
        return self.out_dir / f"daily_run_{self.date}.json"

    @property
    def brief_path(self) -> Path:
        return self.out_dir / f"heartbeat_{self.date}.md"

    def _summary_text(self) -> str:
        path = self.out_dir / f"heartbeat_{self.date}.summary.txt"
        try:
            text = path.read_text(encoding="utf-8").strip()
        except OSError:
            text = ""
        return text.splitlines()[0][:300] if text else "每日心跳"

    def _templates(self) -> dict[str, str]:
        return {
            "date": self.date,
            "run_id": self.run_id,
            "brief": str(self.brief_path),
            # Discord 那一則（2026-10-07 使用者指示：心跳太雜）：⑱ 寫、⑱b 照抄進 APP「每日」頁、⑲ 發
            "short_brief": str(self.out_dir / f"brief_{self.date}.md"),
            # ⑲ 的 --summary：⑱ 寫出的摘要行（`Daily <日期>｜球在你 N`＋紅旗）；⑱ 沒寫出來就退回固定字串
            "summary": self._summary_text(),
            "summary_file": str(self.out_dir / f"heartbeat_{self.date}.summary.txt"),
            "triage_batch": str(self.out_dir / f"triage_batch_{self.date}.json"),
            "triage_result": str(self.out_dir / f"triage_{self.date}.json"),
            "prescreen_batch": str(self.out_dir / f"prescreen_batch_{self.date}.json"),
            "prescreen_result": str(self.out_dir / f"prescreen_{self.date}.json"),
            "radar_batch": str(self.out_dir / f"radar_batch_{self.date}.json"),
            "radar_result": str(self.out_dir / f"radar_proposals_{self.date}.json"),
            "poll_batch": str(self.out_dir / f"watch_poll_batch_{self.date}.json"),
            "poll_result": str(self.out_dir / f"watch_poll_proposals_{self.date}.json"),
            "digest_batch": str(self.out_dir / f"digest_batch_{self.date}.json"),
            "digest_result": str(self.out_dir / f"digest_proposals_{self.date}.json"),
            "split_batch": str(self.out_dir / f"lead_split_batch_{self.date}.json"),
            "split_result": str(self.out_dir / f"lead_split_proposals_{self.date}.json"),
        }

    def _expand(self, argv: Sequence[str]) -> list[str]:
        values = self._templates()
        return [re.sub(r"\{(\w+)\}", lambda m: values.get(m.group(1), m.group(0)), a) for a in argv]

    # ---- 紀錄 -----------------------------------------------------------
    def log(self, message: str) -> None:
        stamp = datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S%z")
        line = f"[{stamp}] {message}\n"
        try:
            self.out_dir.mkdir(parents=True, exist_ok=True)
            with (self.out_dir / "daily_task.log").open("a", encoding="utf-8") as handle:
                handle.write(line)
        except OSError:
            pass  # log 寫不進去也不得阻斷 daily 本身
        try:
            sys.stderr.write(line)
        except (OSError, UnicodeError):
            pass

    def save_record(self) -> None:
        try:
            self.out_dir.mkdir(parents=True, exist_ok=True)
            tmp = self.record_path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(self.record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            os.replace(tmp, self.record_path)
        except OSError as exc:
            self.log(f"執行紀錄寫不進去：{type(exc).__name__}: {exc}")

    def _step_row(self, step: DailyStep, **fields: Any) -> dict[str, Any]:
        row = {"key": step.key, "label": step.label, "kind": step.kind, "writes": step.writes,
               "network": step.network, "status": "pending"}
        row.update(fields)
        self.record["steps"].append(row)
        return row

    # ---- 子行程 ---------------------------------------------------------
    def _child_env(self, *, finalizer: bool = False) -> dict[str, str]:
        from engine_b.writer_lock import BORROW_ENV, FINALIZE_ENV, borrow_key

        env = dict(os.environ)
        env.pop(FINALIZE_ENV, None)
        env.pop(BORROW_ENV, None)
        if self.lock_ok:
            if finalizer:
                env[FINALIZE_ENV] = self._writer_key
            else:
                env[BORROW_ENV] = borrow_key(self._writer_key)
        env["STOCKBOT_WRITER_OWNER"] = "scheduled"
        env["PYTHONIOENCODING"] = "utf-8"
        return env

    def _run(self, argv: Sequence[str], *, timeout_minutes: float,
             env: Mapping[str, str] | None = None) -> tuple[str, Completed | None, float, str | None]:
        """回傳 (status, completed, seconds, error)；status ∈ ok／failed／timeout／error。"""
        begun = datetime.now(timezone.utc)
        try:
            completed = self.runner(list(argv), cwd=self.root, timeout=timeout_minutes * 60,
                                    env=env if env is not None else self._child_env())
        except subprocess.TimeoutExpired:
            return "timeout", None, (datetime.now(timezone.utc) - begun).total_seconds(), \
                f"超過 {timeout_minutes:g} 分鐘"
        except Exception as exc:  # noqa: BLE001 — 起不來也只是這一步失敗
            return "error", None, (datetime.now(timezone.utc) - begun).total_seconds(), \
                f"{type(exc).__name__}: {exc}"
        seconds = (datetime.now(timezone.utc) - begun).total_seconds()
        return ("ok" if completed.returncode == 0 else "failed"), completed, seconds, None

    def _git(self, *args: str) -> str | None:
        status, completed, _s, _e = self._run([*GIT_SAFE, *args], timeout_minutes=1,
                                              env=dict(os.environ))
        if status != "ok" or completed is None:
            return None
        return completed.stdout.rstrip()  # porcelain 開頭的空白有語意，只削尾端

    # ---- 開頭：config、HEAD、自我比對、鎖 --------------------------------
    def prepare(self) -> None:
        from engine_b import routine_config

        self.schedule = routine_config.load_schedule(self.config_path)
        try:
            self.llm = routine_config.load_llm(self.config_path, repo_root=self.root)
            self.record["llm_executor"] = self.llm["executor"]
            # 設定的 model 別名與 effort（實際跑到的 model 在每次呼叫的 `calls[].model`；心跳拿它跟上一輪比）
            from crons.daily_executor import settings

            self.record["llm_model"], self.record["llm_effort"] = settings(self.llm)
        except ValueError as exc:
            # LLM 設定壞掉只停 LLM 步驟（R2-a NB-12）：harvest、ETL、備份跟它無關，不陪葬。
            self.llm = None
            self.record["llm_executor"] = None
            self.record["llm_config_error"] = str(exc)
        try:
            self.radar = routine_config.load_radar(self.config_path)
            self.record["radar"] = {k: self.radar[k] for k in ("enabled", "max_items", "configured")}
        except (ValueError, OSError) as exc:
            # 雷達設定壞掉只停雷達三步（同 LLM 設定壞掉的處理）：其餘步驟與它無關，不陪葬。
            self.radar = None
            self.record["radar_config_error"] = str(exc)
        started = datetime.fromisoformat(self.record["started_at"])
        limit = float(self.schedule["execution_time_limit_minutes"])
        self.deadline = started + timedelta(minutes=limit - essential_reserve_minutes(self.steps))
        self.record["deadline_at"] = self.deadline.isoformat()

        head = self._git("rev-parse", "HEAD")
        porcelain = self._git("status", "--porcelain")
        self.record["head"] = head
        lines = [] if not porcelain else porcelain.splitlines()
        self.record["dirty_paths"] = lines[:20]
        self.record["dirty_count"] = len(lines)  # 列表只留前 20 條，總數照實記（INV-3：不得靜默截斷）
        if porcelain is None:
            self.record["dirty_paths"] = ["（git status 讀不到）"]
            self.record["dirty_count"] = None

        self.record["schedule_check"] = self.compare_schedule()

        from engine_b.writer_lock import SCHEDULED_OWNER, WriterLockHeld, acquire, is_stale

        try:
            lease = acquire(SCHEDULED_OWNER, purpose="crons/daily_task.py", path=self.lock_path,
                            key=self._writer_key)
            self.lock_ok = True
            self.record["writer_lock"] = {"acquired": True, "lease_id": lease["lease_id"],
                                          "acquired_at": lease["acquired_at"]}
        except WriterLockHeld as exc:
            self.lock_ok = False
            self.lock_reason = f"writer lock 由 {exc.holder.get('owner')!r} 持有中（expires_at={exc.holder.get('expires_at')}）"
            if is_stale(exc.holder) and exc.holder.get("owner") != "mutex":
                self.lock_reason += "，須核對舊程序與帳後由互動者復原，見 writer_guard check"
            self.record["writer_lock"] = {"acquired": False, "reason": self.lock_reason,
                                          "holder": exc.holder}

    def compare_schedule(self) -> dict[str, Any]:
        """實際註冊值 vs config。**心跳只讀這份結果**，不得自己開 subprocess。"""
        assert self.schedule is not None
        name = str(self.schedule["task_name"])
        expected = {
            "time": str(self.schedule["daily_local_time"]),
            "execution_time_limit_minutes": int(self.schedule["execution_time_limit_minutes"]),
        }
        fix = "python scripts/register_daily_task.py --apply"
        query = self.schtasks_query or _query_task_xml
        try:
            xml_text = query(name)
        except Exception as exc:  # noqa: BLE001
            xml_text = None
            reason = f"{type(exc).__name__}: {exc}"
        else:
            reason = "schtasks 查不到這個工作"
        if not xml_text:
            return {"status": "unknown", "task_name": name, "expected": expected,
                    "reason": reason, "fix": fix}
        actual = parse_task_xml(xml_text)
        diffs = [k for k in ("time", "execution_time_limit_minutes") if actual.get(k) != expected[k]]
        if actual.get("enabled") is False:
            diffs.append("enabled")
        return {"status": "mismatch" if diffs else "match", "task_name": name,
                "expected": expected, "actual": actual, "diffs": diffs,
                **({"fix": fix} if diffs else {})}

    # ---- 保險檢查 -------------------------------------------------------
    def fingerprint(self, baseline: Mapping[str, Any] | None = None) -> dict[str, Any]:
        """順序固定：先三個檔的 sha256；`.git/config` 相對 baseline 變了就**不跑 git**。"""
        files: dict[str, str | None] = {}
        for rel in FINGERPRINT_FILES:
            path = self.root / rel
            try:
                files[rel] = hashlib.sha256(path.read_bytes()).hexdigest()
            except FileNotFoundError:
                files[rel] = None
            except OSError as exc:
                files[rel] = f"unreadable:{type(exc).__name__}"
        files[".git/hooks/*"] = _dir_digest(self.root / ".git" / "hooks")
        result: dict[str, Any] = {"files": files}
        if baseline is not None and baseline.get("files", {}).get(".git/config") != files[".git/config"]:
            result["git_skipped"] = ".git/config 變了——不再跑任何 git"
            return result
        result["status"] = self._git("status", "--porcelain")
        result["head"] = self._git("rev-parse", "HEAD")
        return result

    @staticmethod
    def fingerprint_diff(before: Mapping[str, Any], after: Mapping[str, Any]) -> list[str]:
        changed = [f"file:{rel}" for rel in (*FINGERPRINT_FILES, ".git/hooks/*")
                   if before.get("files", {}).get(rel) != after.get("files", {}).get(rel)]
        if after.get("git_skipped"):
            return changed or ["file:.git/config"]
        if before.get("status") != after.get("status"):
            changed.append("git:status")
        if before.get("head") != after.get("head"):
            changed.append("git:HEAD")
        return changed

    # ---- 步驟 -----------------------------------------------------------
    def _skip_reason(self, step: DailyStep, now: datetime) -> str | None:
        if self.aborted:
            return self.aborted
        if not step.essential and self.deadline is not None and now >= self.deadline:
            return "deadline：已到全域 deadline，跳過非必要步驟"
        if step.switch == "radar":
            if self.radar is None:
                return f"radar_config_error：{self.record.get('radar_config_error')}"
            if not self.radar.get("enabled"):
                return ("radar.enabled=false" if self.radar.get("configured")
                        else "config 沒有 radar 區塊（＝關閉）")
        if step.kind in ("llm", "apply"):
            if self.llm is None:
                return f"llm_config_error：{self.record.get('llm_config_error')}"
            executor = self.llm.get("executor")
            if executor == "none":
                return "executor=none"
        if step.requires and self._status_of(step.requires) != "ok":
            if step.kind == "llm":
                return f"batch_failed：{step.requires} 沒有產出（不拿舊批次去跑）"
            return f"llm_not_ok：{step.requires} 沒有成功"
        if step.key == "17b_drain_trigger" and self._status_of("17_finalize") != "ok":
            return "未完成本輪正式收尾，不能觸發 drain"
        # 長段讀取、llm 或試算中間也續租，避免再次進入寫入步驟時已逾期。
        if self.lock_ok:
            from engine_b.writer_lock import SCHEDULED_OWNER, WriterLockHeld, acquire

            try:
                acquire(SCHEDULED_OWNER, purpose=step.key, path=self.lock_path,
                        key=self._writer_key, renew_only=True)
            except (WriterLockHeld, OSError) as exc:
                self.lock_ok = False
                self.lock_reason = f"續期失敗：{exc}"
                self.record["writer_lock"].update(renewal_failed_at=step.key, reason=self.lock_reason)
        if step.writes and not self.lock_ok:
            return f"writer_lock：{self.lock_reason or '沒拿到鎖'}"
        if step.key == "16b_backup_verify":
            # verify-restore 讀最新備份。只有成功或僅 Drive 上傳失敗（exit 3）才有本輪快照。
            backup = next((r for r in self.record["steps"] if r["key"] == "16_backup"), {})
            if backup.get("status") != "ok" and backup.get("exit") != 3:
                return "本輪本機備份未完成，不拿舊備份當本輪還原驗證"
        return None

    def _status_of(self, key: str) -> str | None:
        for row in self.record["steps"]:
            if row["key"] == key:
                return row.get("status")
        return None

    def run_step(self, step: DailyStep) -> None:
        now = self.clock()
        if step.kind == "llm" and not self.aborted:
            # 保險檢查的「前」快照：取在 LLM 步驟之前、⑥ 之後（批次檔在 library/private，不影響 git 指紋）。
            # ⚠ 已中止（例如前一個 LLM 步驟後 `.git/config` 變了）就**不再取**——取指紋會跑 git。
            self.fingerprint_before = self.fingerprint()
        reason = self._skip_reason(step, now)
        if reason is not None:
            self._step_row(step, status="skipped", reason=reason)
            self.log(f"{step.key} skipped：{reason}")
            return
        if step.kind == "integrity":
            self._integrity_step(step)
            return
        if step.kind == "llm":
            self._llm_propose(step, now)
            return
        timeout = step_timeout_minutes(step, self.llm, self.radar)
        if not step.essential and self.deadline is not None:
            remaining = (self.deadline - now).total_seconds() / 60
            timeout = max(0.5, min(timeout, remaining))
        target: Path | None = None
        if step.kind == "capture" and step.capture:
            target = self.out_dir / step.capture.format(date=self.date)
            target.unlink(missing_ok=True)  # 失敗就沒有檔——下游不得拿舊檔去跑
        argv = [self.python, *self._expand(step.argv)]
        self.log(f"{step.key} 開始")
        status, completed, seconds, error = self._run(
            argv, timeout_minutes=timeout, env=self._child_env(finalizer=step.key == "17_finalize"))
        if step.key == "17_finalize":
            self.lock_ok = False
            if status == "ok":
                self.record["writer_lock"]["released_at"] = self.clock().isoformat()
        # timeout_seconds＝這一步**實際用的**時限（接近 deadline 時被夾短過的那個值，不是清單上的）——心跳的
        # 「離時限多遠」拿它當分母（failure log #108 第 2 次：10-31～11-11 ⑬ 每天用掉 77–80%，沒有一行印出來）
        row = self._step_row(step, status=status, seconds=round(seconds, 1), timeout_seconds=round(timeout * 60, 1),
                             exit=completed.returncode if completed else None)
        if error:
            row["error"] = error
        if completed is not None:
            row["stderr_tail"] = _tail(completed.stderr, 1500)
            row["stdout_tail"] = _tail(completed.stdout, 800)
        if target is not None and completed is not None:
            # stdout 是合法 JSON 就存（`audit invariants` 有 FAIL 時 exit 1，但那份結果正是要看的）；
            # 狀態仍照 exit code——下游（⑦a）只認 status == ok，不因為有檔就拿去跑。
            try:
                payload = json.loads(completed.stdout)
            except ValueError as exc:
                row["status"] = "failed"
                row["error"] = f"stdout 不是 JSON：{exc}"
            else:
                envelope = {"schema": "daily-capture-v1", "run_id": self.run_id, "run_date": self.date,
                            "step": step.key, "exit": completed.returncode,
                            "captured_at": datetime.now(timezone.utc).isoformat(), "payload": payload}
                target.write_text(json.dumps(envelope, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                row["capture"] = str(target)
                row.pop("stdout_tail", None)
        if (step.kind == "apply" or step.key == "10d_poll_prepare") and completed is not None:
            try:
                applied = json.loads(completed.stdout.strip().splitlines()[0])
            except (ValueError, IndexError):
                applied = None
            if isinstance(applied, dict):
                row["summary"] = applied.get("summary")
                # 07b 逐筆交接給同輪 Drain，驗收需要完整編號與原因。
                rejected = applied.get("rejected") or []
                row["rejected"] = rejected if step.key == "07b_triage_apply" else rejected[:30]
                row.pop("stdout_tail", None)
        if step.kind == "publish" and completed is not None:
            try:
                row["receipt"] = json.loads(completed.stdout.strip().splitlines()[-1])
            except (ValueError, IndexError):
                pass
        self.log(f"{step.key} {row['status']}（exit={row.get('exit')}，{seconds:.0f}s）")

    def _llm_task(self, task: str) -> dict[str, Any]:
        """三個 LLM 任務的差異全部集中在這裡；呼叫、白名單、能力檢查與丟棄規則是同一套（C6）。
        雷達（Phase 7 Step 7.0f）多三格：自己的 argv（只開 WebSearch）、期望工具、搜尋結果收集器。"""
        from crons import llm_step

        paths = self._templates()
        assert self.llm is not None
        if task == "radar":
            return {"batch": Path(paths["radar_batch"]), "result": Path(paths["radar_result"]),
                    "batch_key": "requests", "out_key": "items",
                    "compose": llm_step.compose_radar_prompt, "chunk": 1,
                    "tools": llm_step.RADAR_TOOLS,
                    "collector": llm_step.SearchCollector,
                    "stamp": lambda item, session: {**item, "session_id": session}}
        if task == "poll":
            # T2 輪詢（2026-10-06）：與雷達同一組 argv／能力期望／收集器（只開 WebSearch），只差 prompt、schema、分批
            # `item_key`：逐次搜尋紀錄記下這次呼叫負責哪幾條（⑩g 只認它自己那次搜過的；R2 條件 1）
            return {"batch": Path(paths["poll_batch"]), "result": Path(paths["poll_result"]),
                    "batch_key": "items", "out_key": "results",
                    "compose": llm_step.compose_poll_prompt, "chunk": int(self.llm["poll_chunk_size"]),
                    "parallel": self.llm.get("poll_parallel", 1),
                    "tools": llm_step.RADAR_TOOLS,
                    "collector": llm_step.SearchCollector, "item_key": "watch_id",
                    "stamp": lambda item, session: {**item, "session_id": session}}
        if task == "triage":
            return {"batch": Path(paths["triage_batch"]), "result": Path(paths["triage_result"]),
                    "batch_key": "payload", "out_key": "items",
                    "compose": llm_step.compose_triage_prompt,
                    "chunk": int(self.llm["triage_chunk_size"]),
                    "parallel": self.llm.get("triage_parallel", 1),
                    "stamp": lambda item, session: {**item, "decided_by": session}}
        if task == "prescreen":
            return {"batch": Path(paths["prescreen_batch"]), "result": Path(paths["prescreen_result"]),
                    "batch_key": "items", "out_key": "flags",
                    "compose": llm_step.compose_prescreen_prompt,
                    # 9E.4：照文件分批（一段全文一個 doc_key；同一份文件的每一對同一批、全文只放一次）、
                    # 最多 prescreen_parallel 個同時跑、整步總時限、單批逾時或壞 JSON 只丟那一批
                    "chunk": int(self.llm["prescreen_chunk_size"]), "chunk_by": "doc_key",
                    "parallel": int(self.llm["prescreen_parallel"]), "partial_ok": True,
                    "unsent_keys": ("watch_id", "lead_id", "segment"),
                    "stamp": lambda item, session: {**item, "session_id": session}}
        if task == "digest":
            # 每日摘要（2026-10-07 使用者指示）：零工具、一輪一次——與 triage／預篩同一組 argv 與能力檢查
            return {"batch": Path(paths["digest_batch"]), "result": Path(paths["digest_result"]),
                    "batch_key": "requests", "out_key": "bullets",
                    "compose": llm_step.compose_digest_prompt, "chunk": 1, "side_lists": ("impacts",),
                    "stamp": lambda item, session: {**item, "session_id": session}}
        if task == "lead_split":
            # 線索分流（Phase 9E Step 9E.6）：零工具；沿用 9E.4 的平行與總時限（數字住 config `lead_split` 段，load_llm 投影）；
            # 單批逾時或壞 JSON 只丟那一批、沒送出的線索寫進 `unsent`（明天重排）；結果檔記每個 session 實際的模型 id
            return {"batch": Path(paths["split_batch"]), "result": Path(paths["split_result"]),
                    "batch_key": "items", "out_key": "proposals",
                    "compose": llm_step.compose_lead_split_prompt,
                    "chunk": int(self.llm["lead_split_chunk_size"]),
                    "parallel": int(self.llm["lead_split_parallel"]), "partial_ok": True,
                    "unsent_keys": ("lead_id",), "record_models": True,
                    "stamp": lambda item, session: {**item, "session_id": session}}
        raise ValueError(f"未知 LLM 任務：{task}")

    def _llm_propose(self, step: DailyStep, now: datetime) -> None:
        """LLM 提議（⑦a triage、⑩b 預篩；C6）。任何一批能力不符或失敗 → **整步丟棄、不寫結果檔**（N4-7）。
        例外只有 `partial_ok` 的步驟（預篩，9E.4）：單批逾時、額度擋下或壞 JSON **只丟那一批**——丟掉與沒跑到的每一筆
        寫進結果檔的 `unsent`、步驟列記批數與筆數（放寬與補償同一個 change，L15）；能力不符照舊整步丟棄。"""
        from crons import daily_executor, llm_step

        spec = self._llm_task(str(step.llm_task))
        result_path: Path = spec["result"]
        result_path.unlink(missing_ok=True)  # 先刪同日舊檔：這一次失敗就不留任何可被套用步驟吃到的東西
        row = self._step_row(step, status="running")
        self.log(f"{step.key} 開始")

        def fail(status: str, error: str) -> None:
            row["status"] = status
            row["error"] = error
            self.log(f"{step.key} {status}：{error}")

        assert self.llm is not None
        row["executor"] = self.llm["executor"]
        try:
            invocation = daily_executor.prepare(self.llm, str(step.llm_task))
        except (OSError, ValueError, KeyError) as exc:
            return fail("failed", f"CLI 設定或 schema 讀取失敗：{exc}")
        row.update(configured_model=invocation.model, configured_effort=invocation.effort, calls=[])
        try:
            envelope = json.loads(spec["batch"].read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            return fail("failed", f"批次讀不到：{type(exc).__name__}: {exc}")
        if not isinstance(envelope, dict) or envelope.get("run_id") != self.run_id:
            return fail("failed", "批次的 run_id 不是這一輪的——不拿舊批次去跑")
        batch = [item for item in envelope.get(spec["batch_key"]) or [] if isinstance(item, dict)]
        if not batch:
            # 有收集器的任務（雷達、T2）空批次也寫空的逐次紀錄（2026-10-06 R2 條件 A）：缺 `search_calls` 時 ⑩g 照規定拒收，
            # 「今天沒有到期的等待」會被記成套用失敗——沒事與壞了同形（L13）。
            empty = ({"search": llm_step.merge_search_records([]), "search_calls": []}
                     if spec.get("collector") else None)
            self._write_llm_result(result_path, spec["out_key"], [], extra=empty)
            row.update(status="ok", proposed=0, note="批次為空，沒有呼叫模型")
            self.log(f"{step.key} ok：批次為空")
            return
        chunks = chunk_items(batch, spec["chunk"], key=spec.get("chunk_by"))
        # 同時幾個行程（9E.4）：每個行程各自一個空的工作目錄——`llm.cwd` 本身、旁邊的 `<名>-1`、`<名>-2`…
        # 每一個都照同一套驗（空目錄、它與上層沒有指令檔）；平行只改了目錄的個數，檢查一條都沒拿掉。
        cwd = Path(self.llm["cwd_path"])
        slots = [cwd, *(cwd.parent / f"{cwd.name}-{k}" for k in range(1, min(int(spec.get("parallel") or 1),
                                                                              len(chunks))))]
        for slot in slots:
            label = "llm.cwd" if slot == cwd else f"llm.cwd 的平行目錄 {slot.name}"
            try:
                slot.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                return fail("failed", f"{label} 建不起來：{exc}")
            if reason := _slot_error(slot):
                return fail("failed", f"{label} {reason}")
        argv = list(invocation.argv)
        env = llm_step.llm_env(self.parent_env)
        runner = self.llm_runner or invocation.run
        per_call = call_timeout_minutes(step, self.llm, self.radar)
        # 補查失敗不得連帶撤銷已收到的新件與到期等待。沿用逐批遺漏收據。
        if step.llm_task == "poll" and any(str(i.get("watch_id")).startswith("issuer:") for i in batch):
            spec.update(partial_ok=True, unsent_keys=("watch_id",))
        if step.llm_task == "triage" and any(i.get("recall_input") for i in batch):
            spec.update(partial_ok=True, unsent_keys=("lead_id",))
        partial_ok = bool(spec.get("partial_ok"))
        time_limit = step_time_limit_minutes(step, self.llm)
        step_started = self.clock()
        # 雷達／T2：期望工具＋搜尋結果收集器（網址由程式從 stream 收，套用時拿它驗）；triage／預篩不帶，呼叫與以前逐字相同。
        # ⚠ 收集器**每次呼叫一個**（2026-10-06 R2 條件 1）：整輪共用一個時，套用端只驗得出「今天這一輪有沒有人搜過這個字串」，
        # 驗不出「是不是為了這一筆搜的」——B 照抄 A 的查詢詞與網址也會被記成查過。逐次紀錄寫進 `search_calls`。
        make_collector = invocation.search_collector if spec.get("collector") else None
        base_kwargs: dict[str, Any] = {}
        if spec.get("tools"):
            base_kwargs["tools"] = spec["tools"]

        def budget() -> tuple[float | None, str | None]:
            """下一批的 timeout；回 (None, 原因)＝不再開新的一批。
            每一批各自重算到 deadline 還剩多少（2026-10-06）：原本只在步驟開頭算一次，分多批的步驟（預篩、T2 輪詢）
            後面幾批會帶著同一個 timeout 越過 deadline——收尾、心跳、發送的保留時間就被吃掉。
            有總時限的步驟（9E.4）另夾在剩下的時限內：剩不到 MIN_BATCH_MINUTES 就不開，整步最壞＝總時限。"""
            timeout, now_ = per_call, self.clock()
            if self.deadline is not None:
                remaining = (self.deadline - now_).total_seconds() / 60
                if (partial_ok or len(slots) > 1) and remaining < MIN_BATCH_MINUTES:
                    return None, "deadline"
                timeout = max(0.5, min(timeout, remaining))
            if time_limit is not None:
                left = time_limit - (now_ - step_started).total_seconds() / 60
                if left < MIN_BATCH_MINUTES:
                    return None, "time_limit"
                timeout = min(timeout, left)
            return timeout, None

        outcomes: dict[int, tuple[Any, Any]] = {}       # 批次序號 → (outcome, collector)
        dropped: list[dict[str, Any]] = []             # 只丟那一批（partial_ok）：配對留在還沒預篩、下一輪重排
        fatal: tuple[str, str] | None = None
        stopped: str | None = None
        pending = list(enumerate(chunks))
        free = list(slots)
        in_flight: dict[Future, tuple[int, Path, Any]] = {}
        max_in_flight = 0
        # 一個工作目錄一個行程；只有一個目錄時在主執行緒跑（與 9E.4 之前逐字相同的呼叫順序）。
        # 日誌與紀錄只在主執行緒寫；保險檢查（10b_integrity_after_prescreen）是下一步，pool 結束（全部行程收完）之後才跑。
        pool = ThreadPoolExecutor(max_workers=len(slots)) if len(slots) > 1 else None
        try:
            while pending or in_flight:
                while pending and free and fatal is None and stopped is None:
                    timeout, reason = budget()
                    if timeout is None:
                        stopped = reason
                        break
                    index, chunk = pending[0]
                    slot = free[0]
                    try:
                        prompt = spec["compose"](chunk)
                    except (ValueError, OSError, KeyError) as exc:
                        fatal = ("failed", f"送出前原件未核（{type(exc).__name__}）")
                        break
                    if problem := _slot_error(slot):
                        fatal = ("failed", f"第 {index + 1} 批 {slot.name} {problem}")
                        break
                    pending.pop(0)
                    free.pop(0)
                    collector = make_collector() if make_collector else None
                    kwargs = dict(base_kwargs, **({"observe": collector.observe} if collector is not None else {}))
                    call = functools.partial(runner, prompt, argv=argv, cwd=slot, env=env,
                                             timeout_minutes=timeout, **kwargs)
                    if pool is not None:
                        future = pool.submit(call)
                    else:
                        future = Future()
                        try:
                            future.set_result(call())
                        except Exception as exc:
                            future.set_exception(exc)
                    in_flight[future] = (index, slot, collector)
                    max_in_flight = max(max_in_flight, len(in_flight))
                if not in_flight:
                    break
                done, _ = futures_wait(list(in_flight), return_when=FIRST_COMPLETED)
                for future in sorted(done, key=lambda f: in_flight[f][0]):
                    index, slot, collector = in_flight.pop(future)
                    free.append(slot)
                    try:
                        outcome = future.result()
                    except Exception as exc:
                        # 未知執行器錯誤仍然整步拒收，保留已完成的批次收據，不記可能帶原文的例外內容。
                        outcome = llm_step.LlmOutcome(error=f"執行器例外 {type(exc).__name__}")
                        fatal = fatal or ("failed", outcome.error)
                        outcomes[index] = (outcome, collector)
                        continue
                    outcomes[index] = (outcome, collector)
                    status, error = outcome.status, outcome.error or outcome.status
                    if status == "capability_violation":
                        self.record["capability_violation"] = {
                            "step": step.key, "violations": outcome.violations,
                            "init_capabilities": outcome.as_record()["init_capabilities"]}
                        fatal = fatal or ("capability_violation", "；".join(outcome.violations))
                        continue
                    structured = outcome.structured
                    if status == "ok" and len(slots) > 1 and step.llm_task in ("triage", "poll"):
                        identity = "lead_id" if step.llm_task == "triage" else "watch_id"
                        allowed = {i.get(identity) for i in chunks[index]}
                        if (not isinstance(outcome.session_id, str) or not outcome.session_id.strip()
                                or not isinstance(structured, dict)
                                or not isinstance(structured.get(spec["out_key"]), list)
                                or any(not isinstance(i, dict) or not isinstance(i.get(identity), str) or not i[identity]
                                       or i[identity] not in allowed for i in structured[spec["out_key"]])):
                            status, error = "failed", "回覆來源或題號與實際送出批次不符"
                            outcome.status, outcome.error = status, error
                    if status == "ok" and not (isinstance(structured, dict)
                                               and isinstance(structured.get(spec["out_key"]), list)):
                        status, error = "failed", f"structured_output 不是 {{{spec['out_key']}: [...]}}"
                        outcome.status, outcome.error = status, error
                    if status == "ok":
                        continue
                    if not partial_ok:
                        fatal = fatal or (status, error)
                        continue
                    dropped.append({"batch": index, "status": status, "error": error, "items": len(chunks[index])})
                    self.log(f"{step.key} 第 {index + 1} 批丟掉（{status}：{error}）——只丟這一批")
                    if status == "rate_limited":
                        stopped = stopped or "rate_limited"     # 額度用完：後面幾批照樣會被擋，不再開
        finally:
            if pool is not None:
                pool.shutdown(wait=True)
        calls: list[dict[str, Any]] = []
        for index in sorted(outcomes):
            record = outcomes[index][0].as_record()
            record.update(executor=row["executor"], configured_model=invocation.model,
                          configured_effort=invocation.effort)
            calls.append({**record, "batch": index} if partial_ok else record)
        row["calls"] = calls
        if step.llm_task in ("triage", "poll"):
            # 逾時、拒收及格式錯誤仍可能已有搜尋紀錄，不能只比成功批次。
            ids = [str(c["session_id"]).strip() for c in calls if c.get("session_id") is not None]
            if len(set(ids)) != len(ids):
                fatal = fatal or ("failed", "多批使用同一回合，無法核對來源")
            row.update(parallel=len(slots), max_in_flight=max_in_flight,
                       elapsed_seconds=round((self.clock() - step_started).total_seconds(), 1))
            if not partial_ok or fatal is not None:
                row.update(batches=len(chunks), not_run_batches=len(pending),
                           not_run_items=sum(len(chunk) for _, chunk in pending))
                if pending and fatal is None:
                    fatal = ("failed", "尚有未送批次，拒絕套用")
        if fatal is not None:
            return fail(*fatal)
        proposals: list[dict[str, Any]] = []
        search_calls: list[dict[str, Any]] = []
        extra: dict[str, Any] = {}
        dropped_batches = {d["batch"] for d in dropped}
        for index in sorted(outcomes):
            if index in dropped_batches:
                continue
            outcome, collector = outcomes[index]
            structured = outcome.structured
            if step.llm_task == "triage":
                extra.setdefault("triage_calls", []).append(dict(
                    batch=index, decided_by=f"{invocation.decision_source}:{outcome.session_id}",
                    items=[r["lead_id"] for r in chunks[index]]))
            for item in structured[spec["out_key"]]:
                if isinstance(item, dict):
                    session = (f"{invocation.decision_source}:{outcome.session_id}"
                               if step.llm_task == "triage" else outcome.session_id)
                    stamped = spec["stamp"](item, session)
                    if step.llm_task == "triage" and any(r.get("review_version") == 2 for r in chunks[index]):
                        stamped["triage_batch"] = index
                    proposals.append(stamped)
            # 主清單以外、schema 允許的第二張清單（每日摘要的 `impacts`，雷達精進 C2）：照收，套用步驟再驗
            for key in spec.get("side_lists", ()):
                extra.setdefault(key, []).extend(i for i in structured.get(key) or () if isinstance(i, dict))
            if "no_material_change" in structured:
                extra["no_material_change"] = bool(structured["no_material_change"])
            if collector is not None:
                item_key = spec.get("item_key")
                search_calls.append({**collector.as_record(), "session_id": outcome.session_id,
                                     "items": [str(i.get(item_key)) for i in chunks[index]] if item_key else []})
        if spec.get("record_models"):
            # 實際的模型 id（config 寫的是別名，CLI 解析成哪一版只有 stream 知道）：套用步驟照 session 記進帳（9E.6）
            extra["session_models"] = {str(outcomes[i][0].session_id): outcomes[i][0].model
                                       for i in sorted(outcomes) if i not in dropped_batches}
        if make_collector is not None:
            extra["search"] = llm_step.merge_search_records(search_calls)   # 整輪聯集（雷達讀它；一次呼叫時與以前相同）
            extra["search_calls"] = search_calls                            # 逐次（T2 輪詢按這個歸屬）
            row.update(searches=extra["search"]["searches"], search_urls=len(extra["search"]["urls"]))
        not_run = [index for index, _chunk in pending]
        if partial_ok:
            # 沒送出的每一筆寫進結果檔（INV-3）：套用步驟把它們和「模型沒回」分開數，心跳照印
            keys = spec.get("unsent_keys") or ()
            unsent = [{**{k: item.get(k) for k in keys}, "reason": f"dropped:{d['status']}"}
                      for d in dropped for item in chunks[d["batch"]]]
            unsent += [{**{k: item.get(k) for k in keys}, "reason": f"not_run:{stopped}"}
                       for index in not_run for item in chunks[index]]
            extra["unsent"] = unsent
            row.update(parallel=len(slots), max_in_flight=max_in_flight, time_limit_minutes=time_limit,
                       batches=len(chunks), dropped_batches=dropped,
                       dropped_items=sum(d["items"] for d in dropped),
                       not_run_batches=len(not_run), not_run_items=sum(len(chunks[i]) for i in not_run),
                       stopped=stopped,
                       elapsed_seconds=round((self.clock() - step_started).total_seconds(), 1))
        self._write_llm_result(result_path, spec["out_key"], proposals,
                               sessions=[c["session_id"] for c in calls if c.get("batch") not in dropped_batches],
                               extra=extra)
        row.update(status="ok", proposed=len(proposals), batch=len(batch),
                   session_id=",".join(str(c["session_id"]) for c in calls if c.get("session_id")) or None)
        tail = ""
        if partial_ok and (dropped or not_run):
            tail = (f"；丟掉 {len(dropped)} 批（{row['dropped_items']} 則）、沒跑 {len(not_run)} 批"
                    f"（{row['not_run_items']} 則，{stopped or '—'}）——下一輪重排")
        self.log(f"{step.key} ok：{len(batch)} 則、{len(calls)} 次呼叫{tail}")

    def _write_llm_result(self, path: Path, out_key: str, proposals: list[dict[str, Any]],
                          sessions: list[Any] | None = None, extra: Mapping[str, Any] | None = None) -> None:
        """`extra`：雷達的搜尋證據（`search`：程式從 stream 收的網址與標題）、`no_material_change`、
        每日摘要的第二張清單（`impacts`）；其他任務沒有。"""
        payload = {"schema": "llm-result-v1", "run_id": self.run_id, "run_date": self.date,
                   "sessions": sessions or [], **dict(extra or {}), out_key: proposals}
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    def _integrity_step(self, step: DailyStep) -> None:
        before = self.fingerprint_before
        if before is None:
            self._step_row(step, status="skipped", reason="沒有「前」快照（LLM 步驟沒有經過）")
            return
        after = self.fingerprint(before)
        changed = self.fingerprint_diff(before, after)
        if changed:
            self.aborted = "integrity_violation：保險檢查的指紋變了，其後全部跳過（含心跳與發送）"
            self.record["integrity_violation"] = {"step": step.key, "changed": changed}
            self._step_row(step, status="violation", changed=changed)
            self.log(f"{step.key} VIOLATION：{changed}")
        else:
            self._step_row(step, status="ok")

    # ---- 主流程 ---------------------------------------------------------
    def run(self) -> dict[str, Any]:
        self.log(f"daily 開始（run_id={self.run_id}）")
        self.save_record()
        try:
            self.prepare()
        except Exception as exc:  # noqa: BLE001 — 最外層保證：之後照樣組心跳＋發送
            self.record["pre_loop_error"] = f"{type(exc).__name__}: {exc}"
            self.log(f"進步驟迴圈前失敗：{self.record['pre_loop_error']}")
            steps = [s for s in self.steps if s.kind in ("heartbeat", "publish")]
            for step in self.steps:
                if step not in steps:
                    self._step_row(step, status="skipped", reason="pre_loop_error")
        else:
            steps = list(self.steps)
        for step in steps:
            try:
                if step.kind == "heartbeat":
                    self.save_record()  # 心跳讀的是這份紀錄
                self.run_step(step)
            except Exception as exc:  # noqa: BLE001 — 單步失敗不阻斷後續
                self._step_row(step, status="error", error=f"{type(exc).__name__}: {exc}")
                self.log(f"{step.key} error：{type(exc).__name__}: {exc}")
            self.save_record()
        self.record["finished_at"] = self.clock().isoformat()
        if self.record["integrity_violation"]:
            self.record["status"] = "aborted_integrity"
        elif self.record["pre_loop_error"]:
            self.record["status"] = "pre_loop_error"
        else:
            self.record["status"] = "completed"
        self.save_record()
        self.log(f"daily 結束（status={self.record['status']}）")
        return self.record


def _query_task_xml(task_name: str) -> str | None:
    """`schtasks /Query /TN <name> /XML`；查不到回 None。輸出是系統 codepage 的文字（不是 UTF-16 檔）。"""
    completed = subprocess.run(["schtasks", "/Query", "/TN", task_name, "/XML"],
                               capture_output=True, timeout=60, shell=False)
    if completed.returncode != 0:
        return None
    raw = completed.stdout or b""
    for encoding in ("utf-16",) if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else ("utf-8", "mbcs", "cp950", "latin-1"):
        try:
            return raw.decode(encoding)
        except (UnicodeDecodeError, LookupError):
            continue
    return None


_NS = {"t": "http://schemas.microsoft.com/windows/2004/02/mit/task"}


def _duration_minutes(value: str | None) -> int | None:
    """ISO 8601 duration（`PT3H`、`PT90M`、`PT1H30M`）→ 分鐘。"""
    if not value:
        return None
    m = re.fullmatch(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", value.strip())
    if not m:
        return None
    days, hours, minutes, _sec = (int(x) if x else 0 for x in m.groups())
    return days * 1440 + hours * 60 + minutes


def parse_task_xml(text: str) -> dict[str, Any]:
    """從 Task Scheduler XML 取出要比對的欄位（觸發時間、時限、命令、是否啟用）。"""
    body = re.sub(r"^\s*<\?xml[^>]*\?>", "", text.strip())
    root = ET.fromstring(body)
    start = root.findtext(".//t:Triggers/t:CalendarTrigger/t:StartBoundary", default=None, namespaces=_NS)
    limit = root.findtext(".//t:Settings/t:ExecutionTimeLimit", default=None, namespaces=_NS)
    enabled = root.findtext(".//t:Settings/t:Enabled", default=None, namespaces=_NS)
    command = root.findtext(".//t:Actions/t:Exec/t:Command", default=None, namespaces=_NS)
    arguments = root.findtext(".//t:Actions/t:Exec/t:Arguments", default=None, namespaces=_NS)
    time = None
    if start:
        m = re.search(r"T(\d{2}):(\d{2})", start)
        time = f"{m.group(1)}:{m.group(2)}" if m else None
    return {
        "time": time,
        "start_boundary": start,
        "execution_time_limit_minutes": _duration_minutes(limit),
        "enabled": None if enabled is None else enabled.strip().lower() == "true",
        "command": command,
        "arguments": arguments,
    }


def dry_run_text(config_path: Path = CONFIG_PATH) -> str:
    from engine_b import routine_config

    lines = []
    llm: dict[str, Any] | None = None
    radar: dict[str, Any] | None = None
    try:
        schedule = routine_config.load_schedule(config_path)
        llm = routine_config.load_llm(config_path)
        lines.append(f"排程：每日 {schedule['daily_local_time']}（{schedule['timezone']}）"
                     f"｜工作 {schedule['task_name']}｜時限 {schedule['execution_time_limit_minutes']} 分鐘"
                     f"｜預估 {schedule['expected_duration_minutes']} 分鐘")
        from crons.daily_executor import settings

        model, effort = settings(llm)
        lines.append(f"LLM：executor={llm['executor']}｜model={model}｜effort={effort}"
                     f"｜cwd={llm['cwd_path']}")
        if llm["executor"] == "codex":
            lines.append("Codex 唯讀，只有 radar、poll 可搜尋，不自動切換供應商")
        radar = routine_config.load_radar(config_path)
        lines.append(f"外部雷達：{'開' if radar['enabled'] else '關'}"
                     f"{'' if radar['configured'] else '（config 沒有 radar 區塊）'}｜每日上限 {radar['max_items']} 則"
                     f"｜timeout {radar['timeout_minutes']:g} 分鐘｜只開 WebSearch")
        lines.append(f"各步 timeout 加總 {total_timeout_minutes(DAILY_STEPS, llm, radar):g} 分鐘"
                     f"｜必要步驟保留 {essential_reserve_minutes():g} 分鐘")
    except Exception as exc:  # noqa: BLE001
        lines.append(f"⚠ config 讀不到：{type(exc).__name__}: {exc}")
    for step in DAILY_STEPS:
        flags = ("寫" if step.writes else "讀") + ("／連網" if step.network else "") \
            + ("／必要" if step.essential else "")
        cmd = " ".join(step.argv) if step.argv else f"（{step.kind}）"
        # LLM 步驟照實印「每次 × 最多幾次」（R2 條件 2：原本印清單上的字面值，與 config 和分批都對不上）
        budget = f"{step.timeout_minutes:g}"
        if step.kind == "llm" and llm is not None:
            try:
                limit = step_time_limit_minutes(step, llm)
                if limit is not None:   # 9E.4：整步總時限（每批 timeout 夾在剩下的時限內），同時幾個行程另印
                    lines_note = f"｜{step.llm_task} 同時 {llm.get(f'{step.llm_task}_parallel', 1)} 個、每批最多 " \
                                 f"{call_timeout_minutes(step, llm, radar):g} 分"
                    lines.append(f"  {step.key:28} {limit:g} 分（總時限）{lines_note}｜{flags}｜（{step.kind}）")
                    continue
                calls = max_llm_calls(step, llm)
                per = call_timeout_minutes(step, llm, radar)
                budget = f"{per:g}×{calls}" if calls > 1 else f"{per:g}"
            except Exception:  # noqa: BLE001 — dry-run 是診斷：上限讀不到就照字面印並標出來，不讓整份清單崩掉（R2 條件 B）
                budget = f"{step.timeout_minutes:g}×?"
        lines.append(f"  {step.key:28} {budget:>6} 分｜{flags}｜{cmd}")
    return "\n".join(lines) + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="唯一的無人值守排程：固定步驟清單＋心跳＋發送")
    parser.add_argument("--dry-run", action="store_true", help="印步驟清單與 config 時間，不執行")
    args = parser.parse_args(argv)
    if args.dry_run:
        sys.stdout.write(dry_run_text())
        return 0
    try:
        from engine_b.writer_lock import require_primary
        require_primary()
        DailyRun().run()
    except Exception as exc:  # noqa: BLE001 — 永遠 exit 0：下游是人眼
        try:
            sys.stderr.write(f"daily_task 未預期例外：{type(exc).__name__}: {exc}\n")
        except (OSError, UnicodeError):
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
