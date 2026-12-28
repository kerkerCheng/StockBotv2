# StockBotv2 — 操作手冊 (Operations Runbook)

> 這裡是「怎麼跑」：指令、環境變數、排程流程、已知操作陷阱。
> 「為什麼這樣做」與判準在 [`AGENTS.md`](../AGENTS.md)；交付歷史與待辦方向在 [`ROADMAP.md`](ROADMAP.md)。
> **實際操作前讀本檔；只做判斷或研究時不必載入。**

所有 Python 命令一律使用 repo venv：`& '.venv\Scripts\python.exe' ...`

---

## 每日操作

**2026-09-24（Phase 1 Step 1.2a）起，有時間觸發的無人值守只有一條路：Windows 工作 `StockBotv2-Daily`。**
它取代三個東西：Codex daily automation（抓資料、機械段、materialize）、`StockBotv2-Heartbeat`（07:00 心跳）、
`StockBotv2-FxSync`（06:55 FX 同步）——舊兩個工作在 1.2a 只**停用**，2026-09-25 第一次排程觸發成功（`Last Result 0`、執行紀錄 25 步齊全）後
由 1.2b **刪除**，舊入口 `crons/heartbeat_task.py` 同步刪除。
**2026-12-06 起多一個沒有時間觸發的工作 `StockBotv2-Drain`**（排程 drain，B 試跑）：只由 daily 的 ⑰b 啟動（12-10 前是最後一步 ⑳），
見下方「排程 drain」。daily 本身仍不做研究。
**2026-12-10 起再多一個 `StockBotv2-BriefDeadline`**（每天 `drain.brief_deadline_local`，現為 07:30）：Discord 短版改成 drain 跑完才寄、
最晚這個時刻照寄（使用者：「改吧 還是daily也提早一點 這樣我早上才能看到」，選「07:30 前」）；見下方「短版什麼時候寄」。

```
Daily   Windows 工作 StockBotv2-Daily（時間只住 config/daily_routine.json 的 schedule，現為 05:10；12-10 前 05:30）
          → crons/daily_task.py：固定步驟清單 DAILY_STEPS（程式寫死；LLM 不決定跑什麼）
             ① harvest → ①b–①e 外部雷達（準備 → CLI 只開網頁搜尋提議 → 保險檢查 → 程式驗證後寫 secondary lead；
                            radar.enabled 控制；Phase 7 Step 7.0f）
             → ② Engine C ETL → ③ FX 同步 → ④ beta 快照 → ⑤ outcome
             → ⑥ triage 批次（截上限前先替沒原文的 lead 抓全文；看不到內文的不送分類，failure log #105）→ ⑦a triage 提議（CLI 零工具；Step 1.3 接上）→ ⑧ 保險檢查
             → ⑦b triage 套用（程式驗證後寫入；Step 1.3 接上）→ classification-health
             → ⑨ consume-fired → ⑩ todo sync → ⑫ XBRL 基期補值 → ⑬ materialize（--active-pages --prune-inactive；Phase 9A 起退役 ⑪ standing-go、--watches、--scorecard）
             → ⑭ 健康審查（--json）→ ⑮ invariants（--json）→ ⑯ 本機備份 → ⑰ 收尾（驗 state、釋放鎖、收工標記）
             → ⑰b 觸發排程 drain（只跑 schtasks /Run /TN StockBotv2-Drain；12-10 起緊接收工標記，之後的步驟都不寫共用 state）
             → ⑱ 心跳（零 LLM、零網路）→ ⑱b APP 每日頁 → ⑲ 寄短版（crons.brief_send daily：今天 drain 觸發了就讓給 drain 收尾寄，
                沒觸發當場寄；寄的動作仍只走 publish_daily_brief.py）
研究    互動 session 的 research-drain；排程 drain（B 試跑）在 StockBotv2-Drain 自己的行程裡跑（daily 的 drain_limit_per_run = 0 照舊）
照寄    Windows 工作 StockBotv2-BriefDeadline（07:30）：pythonw crons\brief_send.py deadline——今天還沒寄就重組、寄（drain 那一行寫「還在跑」）
```

查證：
```powershell
schtasks /Query /TN StockBotv2-Daily /FO LIST /V                  # Status=Ready、Next Run Time=明天 05:10
& '.venv\Scripts\python.exe' crons\daily_task.py --dry-run          # 步驟清單、config 時間、timeout 加總
& '.venv\Scripts\python.exe' scripts\register_daily_task.py         # dry-run：與現行註冊值的差異應為「無」
Get-Content library\private\heartbeat\daily_run_<YYYY-MM-DD>.json    # 每步 status／exit／秒數／stderr 末段
& '.venv\Scripts\python.exe' -c "import json;print(json.load(open('config/daily_routine.json'))['pq1']['drain_limit_per_run'])"   # 0
```

<a id="daily-smoke"></a>

### Daily 白天快測

改到 Daily 及其研究、交付路徑時先在專案根目錄執行。測試由 pytest 直接讀[共用清單](../tests/daily_smoke.txt)，使用暫存資料和替身，不啟動 Windows 任務、不送模型或寄件。PowerShell 請保留清單外的單引號。需 pytest 8.2 以上及 Node.js。

```powershell
& '.venv/Scripts/python.exe' -B -X utf8 -m pytest -q -rs --tb=short '@tests/daily_smoke.txt'
```

先核提議與初篩、同件多題及公司歸屬，再驗開工、命令中斷、研究失敗仍交短版、防重寄與同批閱讀。另驗會後原件、追源日期碰上逐件初篩、反證待核時的晨查名單。短報用同一版名冊核等待觸及、早期題、候選板時效、追源及無到期數。缺檔或等待編號重複時，確認相關欄明示未核，下一則能讀到修復版。檢查跳過項目，未執行的路徑列為未驗。清單內的案例改名時同步更新，測試找不到須排查，不能刪掉案例當作通過。

查 `python -B -m scripts.codex_daily_acceptance --date YYYY-MM-DD`。先看 `brief_send` 的寄件回報，再看 `delivery.text_verified` 和 `parts` 是否已核實際寄出的文字及段數。研究晚到時用保留的實寄版。薄卡 `cards` 和可讀的同批查核題數 `research` 依封存明細顯示，`null` 表示未提供或未核實，錯誤另看 `errors`。零題不能推論該輪沒做事。另核 `drain_run` 和實際收尾，開固定對話與 APP 核對內容。這個指令不驗手機是否送達。

薄卡用 `python -B -m pytest -q tests/test_phase10_thin.py` 補驗。對同一批的固定對話、APP 每日與有連回的公司列，分別核對「推翻假設」和「原敘事反證條件」。同文只印一次並註明兩種用途。一條直接顯示，多條展開後逐句核。無法證明當時主體與敘事版本不帶入條件，舊晨報不從今天的帳補寫。反證條件只說明哪件事會推翻看法，是否觸及另由研究判讀。

核對真實交接時，在每日候選板更新後讀 `python -m crons.focus packet --page 0`。會後問題與 `python -m engine_b.cli drain --supplements --limit 12 --json` 共用原線索和回覆版本。補查暫無餘額時，晨查仍會帶出自己名單上的問題。比對原文、前版與判斷，核對收尾與 APP 實際顯示。查到一份簡報不代表所有場次都有新結論。

手動或排程研究在當輪收尾讀 `python -m crons.research_delivery`。開頭若有「交付待核」，按原因及線索識別核對本輪的原件、時間、版本與公開條件。更正註記不會替舊結論重新背書。不能核對就交代缺口與原有接手方式，不得為了出現在 Daily 重開線索或更改取用限制。提示只涵蓋本次讀取時窗，前日已寄版本須回該日收據核對。見 [12/26 重試與更正對照](plans/2026-12-25-phase10f-offline-check.md#retry-handoff)。

| 改到哪裡 | 當天追加驗證 | 下次自然輪才驗得到 |
|---|---|---|
| 觸發、模型、開工或交接 | 用下方指令核設定、跑相關檔案及失敗對照。開工成功和首個操作沒有完成都要測 | 真排程身分、登入、服務用量與時限，核第一個操作有完成、身分相符及收尾歸還寫入權 |
| 來源、預篩或派題 | 同份文件兩題、同題兩件、舊版與受限件在副本逐件對回。查交到誰及哪一題已有回答 | 當天實際取到的原件、逐題處置與未完原因 |
| 短版、APP 或固定對話 | 用正常及失敗樣本對照短版、薄卡、讀者明細。改畫面再用手機寬度實看。換版後不得把新字補到舊批 | 實寄、APP 和固定對話真的同日同文，手機能點開，關注未核與已查無變化能區分 |

```powershell
& '.venv/Scripts/python.exe' -B -X utf8 -m crons.daily_task --dry-run
& '.venv/Scripts/python.exe' -B -X utf8 -m pytest -q -rs tests/test_daily_task.py tests/test_codex_daily_permissions.py tests/test_codex_drain_executor.py tests/test_scheduled_drain.py tests/test_codex_daily_acceptance.py tests/test_brief_send.py
& '.venv/Scripts/python.exe' -B -X utf8 -m scripts.codex_daily_acceptance --date 2026-12-22
```

最後一行只讀既有收據，換成要驗的日期。12/22 原收據仍在時，預期是已觸發、研究失敗、短版已送，不能誤認為全輪成功。缺收據就標未驗。乾跑只列設定。驗收程式的總狀態也不能單獨當成研究完成，須分看 `drain_run`、未完及逐題回報。不要為驗證覆寫、重跑或補寄原批。交接的「組」是文件與問題的配對，同一份文件可有多組。無逐筆紀錄時另核合讀與下游承接。有紀錄仍須核版本與限制。兩者都可能和待辦重疊。

### Daily 的 Codex CLI 與回復

在專案根目錄執行 `python -m crons.daily_task --dry-run`，看 `llm.executor`、模型、effort 與時限。
`config/daily_routine.json` 的 `llm.executor` 一次選擇六個提議步驟。選 `codex` 用 ChatGPT 登入的
`codex exec`，選 `claude` 回復原有 Claude 設定，選 `none` 跳過提議與套用。下次 Daily 讀入，無須重新註冊。
不跨供應商重試。Drain 由自己的設定選擇執行器，沒有 `drain.executor` 的版本仍用 Claude。互動工具 `triage_catchup.py`、`trial_daily_brief.py`
使用 Daily 的 executor 與同一組提議檢查。分類補跑仍須持互動鎖，短版試跑只寫指定的副本。
`python -m crons.llm_quota --probe` 依目前設定查額度。Codex 只查 App Server，Claude 才跑零工具回合。
正式收據核對用 `python -m scripts.codex_daily_acceptance --date YYYY-MM-DD`，日期填排程當天的台北日期。
雷達的 `apply.rejected` 沿用原始計數（含去重）。驗收只在同輪提議、搜尋、套用與收據的網址、編號和數量一致，
且所有拒收都因重複時，將這幾筆列為 `deduplicated`。真正拒收、缺件或跨輪仍報錯。其他步驟沒有去重例外。
`07b` 把初篩建議寫進線索帳。須補讀的新件保留原始拒收數，另看 `tasks.triage.handoff`。
驗收逐筆比對本輪批次、補讀理由及排程持鎖時段內的裁決（含日後重排留下的歷史收據）。
續查需有分類，淘汰需有理由。還在跑顯示 `pending`，結束後缺件列在 `missing` 並報錯。
正式收據之外的副本須傳入配對的 `leads_path`。歷史回閱的 `recalled` 只計初篩，是否核過原件另看回閱進度。
來源健康另看心跳的 harvest 失敗清單。已換代號的 SEC 申報監看可在 `crons/harvest_config.json` 的
`edgar_watch.submission_ciks` 指定已核實的十位申報編號，須與公司名冊及 SEC 現名或曾用名相符。
這項設定只供公告監看，不更動行情或研究帳代號。歷史重訊查詢遇到 502、503、504 且無 Retry-After 時，
等兩個節流間隔重試一次，失敗仍留紀錄、保留原回補進度。
若 `07c` 失敗，先跑 `python -m engine_b.cli classification-health` 分辨當前缺口與舊收據。
做深點名要依 research-drain 登記、分類再停放。歷史停放件由 signal-triage 核對，使用
`python scripts/backfill_lead_classification.py --from-json <分類檔>` 先預覽範圍，核准範圍內才加 `--apply`。
[遷移、執行紀錄與 sandbox impact review 五步](plans/2026-12-16-codex-migration.md)。

每次先檢查官方 Windows 套件、ChatGPT 登入及工作目錄。登入失敗時用同一個 Windows 使用者在 Codex 重新登入，
再跑下方合成探針。沒有查到官方套件時不改用 PATH 上其他版本。若 CLI 升級後回合格式改變，查當日
`daily_run_<日期>.json` 的 `steps[].calls`、`violations` 和 `error`。需要恢復時手動改回可用的執行器。
不要為了讓它跑起來放行命令。用量只記 CLI 實際回傳的 token，`configured_model` 只記指定的模型，
沒有回報實際模型時 `model` 留空。訂閱百分比另查。

#### Sandbox impact review 五步

1. Windows Daily 仍由 Python 起動。Codex 用白名單環境與專案外的空目錄，從 stdin 收該批文字，
   短暫建立 schema。CLI 本身能讀取 ChatGPT 登入狀態並連線模型服務。唯讀限制作用於模型工具，
   互動開發視窗與 Python 驗證後的既有寫入路徑各有自己的權限。
2. 固定原生唯讀 profile（`:minimal`、`:workspace_roots`），工具本機網路關閉，忽略個人設定，
   停用 shell、外掛、hooks、子代理等，不指定 Windows 沙盒後端。分類、預篩、摘要、線索分流禁用搜尋。
   只有雷達與 T2 輪詢可用服務端網頁搜尋。沒有 Claude 的啟動能力清單，靠固定啟動參數限制能力及逐次檢查事件。
3. 命令放行仍為零。只接收單回合 JSON，驗傳輸格式與原格式。搜尋僅取配對的 `web_search` 事件，
   記錄每次查詢與結果，摘要文字中的網址不算。未知工具、未配對事件或登入方式不符就丟棄整步。
   逾時或格式不符沿用原本各步失敗處理，預篩和分流把漏掉的批次列入 `unsent`。心跳獨立。
4. 離線回歸用 `python -m pytest -q tests/test_codex_daily_probe.py tests/test_codex_daily_permissions.py tests/test_daily_task.py tests/test_llm_quota.py tests/test_watch_poll.py tests/test_radar.py`。
5. 2026-12-16 以 `codex-cli 0.178.0-alpha.5`、`gpt-6.2-sol`、`high` 在暫存目錄跑六個
   `DailyRun._llm_propose` 合成批次。四項沒有工具事件，雷達與輪詢查 Python 官網，查詢和結果來自 CLI。
   兩步分別用暫存空帳執行套用，各接受一筆真實來源並拒收一筆混入的假網址。未跑正式資料、寄送或 Drain。這次驗收不代表整輪耗時、額度或研究品質。

#### 2026-12-17 模型調整的 sandbox impact review

1. 六個 Daily 步驟共用 `crons/codex_step.py` 的 `MODEL`、`EFFORT`。有原生 Codex Drain 的版本也沿用這兩項。
   這次改為 `gpt-6.3-astra`、`xhigh`，不改 executor 選擇、排程或時限。
2. 只有 CLI 的 `--model` 和 `model_reasoning_effort` 改值。Daily 仍在空目錄唯讀執行，只有雷達與輪詢可搜尋。
   Drain 保留自己的工作目錄、身分與核准邊界。未新增命令放行或改動登入、環境白名單及寫入權限。
3. 工具事件、搜尋出處、格式與逾時照原規則驗收。較高推理強度可能增加耗時與額度，失敗時不自動換模型。
4. 核對 `python -m crons.daily_task --dry-run` 與 `python -m pytest -q tests/test_codex_daily_probe.py`。
   固定答案用 `python -m scripts.codex_daily_probe --live --task all`，逐項看 `json_match`，探針本身不做搜尋。
5. 當天六個合成答案符合格式。另用合成題在空目錄分別跑雷達和輪詢，各收到一個配對搜尋事件及 Python 官網結果。
   未跑正式整輪。下次應核對執行收據的指定模型、失敗與耗時，另查訂閱用量。若需回復先前的 Codex 設定，
   一起還原上述兩個常數為 `gpt-6.2-sol`、`high` 及相應測試。

### 研究回看

互動與排程共用[例行回看](../skills/research-eval/routine.md)。查 `python -m engine_b.cli drain --limit 0` 的「研究回看」及短版 ④。只檢查回看、無需讀持股時用 `python -c "from datetime import date; from engine_b.research_review import status; print(status(date.today()).detail())"`。

- 2026-12-17 啟用。版本初次出現由首個 Drain 核對。內容變更會再核，視窗自行換模型需當輪標記。指紋不證明模型實際執行過。
- 跨月後逐月抽上月有「發現」的節，首次 2027-01-01 起。首月也納入啟用前的案例。排程成功卻漏整節從啟用次日才查。無收據的互動輪只能靠實際落下的日誌比對。
- 超過 `config/daily_routine.json` 的試跑期或停用時，由下一個互動 Drain 接手。Daily 會繼續提醒。獨立盲測永遠由互動輪處理。

#### 2026-12-17 研究回看的 sandbox impact review

1. Daily 和 Drain 由既有 Python 入口讀本機紀錄與指引，沒有新排程或獨立模型費用。研究輪依原權限記日誌和缺陷表。提醒只帶識別碼與狀態，不轉送文件內容。
2. `scheduled_drain.PROMPT`、`research-drain`、`daily-brief` 和 `research-eval` 共用原開工檢查。沿用時限、停下原因、最後兩行與所有人工核准。
3. 不增加命令放行、網路、寫入路徑或委派。兩端規則和 fixed entry 不變。
4. `python -m pytest -q tests/test_research_review.py tests/test_scheduled_drain.py` 驗證交接、漏件、跨月、壞收據與盲測邊界。另跑 `python scripts/sync_agent_skills.py --check`。
5. 以正式指令預覽零件，核對初始版本，再以真日誌模擬月初和試跑後接手。未啟動實際研究輪。下一輪核對新增日誌、`drain_run_<日期>.json` 和短版 ④，未交卷應保留待核或顯示漏記。

### Codex 訂閱額度與 App Server 驗證（互動限定）

以本機 ChatGPT 登入查詢當下帳號額度，執行 `python -m scripts.codex_app_probe`。
只透過 Codex App Server 的 stdio 管線初始化、讀帳號類型與 `account/rateLimits/read`。
不開模型回合、不存帳號資訊、不要求重置額度。請在一般 Windows 使用者環境執行，外層受限沙盒可能讓 CLI 提早結束。

- 退出 0 時，`observed_at` 為觀測時間，`windows[].minutes` 是視窗長度，`used_pct` 為已用百分比，
  `resets_at` 是帶時區的重置時間。只顯示預設額度，沒有個別模型或這個專案的用量拆分。
- `ordinary_usage_allowed` 缺值印 null，不用餘額猜。退出 1 或沒有 JSON 時不可推論額度。
  `daily_allowed=false` 指探針本身沒有處理正式批次的權限。不帶 `--probe` 的 `python -m crons.llm_quota` 仍只讀 Daily 既有紀錄。
- 離線驗證用 `python -m pytest -q tests/test_codex_app_probe.py tests/test_codex_daily_permissions.py`。
  無新的排程、規則或權限。帳號查詢不執行下列一次性實驗。

2026-12-16 使用 `codex-cli 0.178.0-alpha.5` 做了兩個分開的實驗。

1. 空白 CODEX_HOME、本機假模型、`thread/start` 與 `turn/start` 均指定 `environments=[]`。
   回報唯讀、網路關閉、無外部工具連接或指令檔，模型請求仍宣告協作工具。此為工具宣告，未測試執行權限。
2. ChatGPT 登入的暫時工作階段會繼承外部工具連接設定。空表無法清除，逐項停用後，狀態仍列出登記，
   但未列出工具或資源，hook 與指令檔皆空。暫時工作階段的 `thread/read` 回讀失敗，
   改在另一回合即時觀察 `item/completed`。公開 Python 官網查詢的 `webSearch` 項目含 18 筆 results，
   其中有 python.org。未驗證逐筆網址、標題及查詢對應，不可直接當成正式雷達或輪詢的搜尋證據。

### Codex CLI 合成驗證（2026-12-16，互動限定）

在專案根目錄用已登入 ChatGPT 的 Windows 帳號執行。第一行只查登入。第二行只驗預篩。
第三行逐一驗證六種格式，首個失敗即停。後兩行擇一，每題各消耗一次訂閱用量。

```powershell
& '.venv\Scripts\python.exe' -X utf8 -m scripts.codex_daily_probe
& '.venv\Scripts\python.exe' -X utf8 -m scripts.codex_daily_probe --live
& '.venv\Scripts\python.exe' -X utf8 -m scripts.codex_daily_probe --live --task all
```

上列命令須同時核對 JSON 與 `$LASTEXITCODE`。參數錯誤也可能退出 2，未印出報告一律視為未驗證。
0 搭配 `login="ChatGPT"` 只代表登入通過。1 表示無法完成驗證（包括回覆不符、CLI 非零退出、逾時）。
2 搭配每個指定任務均印出 `json_match=true` 及 `exit=0` 才表示合成題符合 JSON 格式，但仍缺工具隔離證據。報告一律印 `daily_allowed=false`。
不可拿探針退出碼當成切換開關。沒有輸入檔、任意 prompt 或搜尋模式。

這個互動探針只驗固定答案，連雷達與輪詢也禁用搜尋。正式搜尋驗證另見上方「Daily 的 Codex CLI 與回復」。

### Daily（`crons/daily_task.py`）——唯一有時間觸發的無人值守排程

**改時間的唯一做法：** 改 `config/daily_routine.json` 的 `schedule`（`daily_local_time`／`execution_time_limit_minutes`）
→ `python scripts\register_daily_task.py`（dry-run 看差異）→ `--apply`。**不要在工作排程器 UI 裡改**——daily 每次開跑都拿
實際註冊值比對 config，不一致時心跳段 1 亮 ⚠ 並印這條命令（2026-09-12 事故：兩個 SSOT 沒有機械連結，只改了排程器）。

**失敗長相**（心跳一律照發，除了保險檢查那一列）：

| 情況 | 會看到什麼 |
|---|---|
| 某一步失敗／timeout | 段 1「daily（run xxxxxxxx）：N 步完成｜**失敗 k**：…」；其餘步驟照跑 |
| 進步驟迴圈前就失敗（config 壞掉等） | 段 1「⚠ daily 進步驟迴圈前就失敗：…——今天只組了心跳」 |
| 互動 session 持有 writer lock | 段 1「⚠ 沒拿到 writer lock」，所有寫入步驟跳過 |
| 排程設定與 config 不一致／讀不到 | 段 1「⚠ 排程設定與 config 不一致」＋修正命令；讀不到印 unknown |
| harvest 超過 `harvest_stale_hours` 沒跑 | 段 1 ⚠；段 3「harvest N 天沒跑——0 不代表沒有新文件」 |
| MOPS 全市場重訊抓不到、或來源版型變了 | 段 1「MOPS 全市場重訊（最後一輪）：上市 輸入 N｜名冊內 A｜名冊外 B｜代號解析不出 C；上櫃 …」——抓不到那個市場印「**抓不到**（原因）」、不留上一輪的數；「代號解析不出」突然非 0＝版型變了（2026-11-03 起；harvest_log 每市場每輪一筆 `mops-batch:<市場>`，不算一個來源） |
| MOPS 重訊回補抓不到、說明沒抓到、或當日批次漏了 | 段 1「MOPS 重訊回補（各檔最後一輪，N 檔）：補進每日漏抓的 a 則＋90 天回補 b 則｜池裡已有 c｜說明沒抓到 d 則｜90 天回補待做 e 檔｜抓不到 f 檔」——d 非 0 標粗（那幾檔這輪不算補完、下輪從同一天再來）；抓不到的檔照樣進上一行的失敗清單（`mops-history:<代號>`，算一個來源）；連續 3 檔抓不到本輪停打 MOPS、其餘記 `filter.not_attempted`。a 是「當日批次漏了幾則」的常駐計數器（failure log #148 的中迴路；2026-11-10 起，見下方「台股重訊回補」） |
| EDGAR Form 4 的交易代碼讀不到 | 段 1「EDGAR Form 4（各檔最後一輪，N 檔有新申報）：新 N｜公開市場買進 P（留給分類層）｜**交易代碼讀不到 U**」——讀不到的照舊 auto no_go（與改動前相同），只是數得出來；U 突然接近「新」＝SEC 的網址或版型變了。查一份：`python -c "from fetchers.edgar import fetch_form4_transaction_codes as f; print(f('<lead 的 url>'))"`（2026-11-03 起；harvest log 每個 `edgar:<T>` 那一輪的 `filter`） |
| ②c 財報落後自動補失敗或對方遲交 | 補失敗：段 1「失敗 1：02c_filing_autosync」，stdout 第一行「財報落後自動補｜台股季報股數：…｜日本：…→ 補失敗（…）｜韓國：…」（一個來源壞掉不帶走其他來源）。對方遲交：段 1 台股／日韓那幾行照印「⚠ 落後…（daily ②c 過了期限自動補；補過仍落後＝對方還沒交，7 天重查…）」，②c 只每 7 天重查一次。提早補或看判斷：`python -m engine_c.filing_autosync --dry-run`（不連網）；只停它：從 `crons/daily_task.py` 拿掉 ②c 那一列（2026-12-15，見「Sandbox impact review 結論（2026-12-15：daily ②c 財報落後自動補）」） |
| ⑯ Drive 上傳失敗（`auth_expired`／`delivery_failed`） | 段 1「失敗 1：16_backup」＋備份行 ⚠「Drive <狀態>（最後成功上傳：N 天前）」；本機那份照留、⑯b 照驗。修好後 `python scripts\backup_private.py upload` 補傳（token 過期先 `auth`） |
| T2 輪詢（⑩d–⑩g）沒跑完或一直「沒真的查」 | 段 3「T2 輪詢：本輪沒跑完（<步驟> <狀態>：<理由>）」或拒收裡「沒真的查 N」；有該查的、卻超過 `min_recheck_days` 沒有任何一次輪詢時整行 ⚠＋摘要行「T2 輪詢 N 天沒跑」。回滾：`config/event_watch.json` 的 `sweep_budget_per_run` 調 0（或 `llm.executor=none` 連同其他 LLM 步驟一起停） |
| T2 命中掛著沒人判定 | 段 3「**命中待檢 N**（最老 D 天）」；超過兩週 `audit invariants` 的 QueueLiveness 亮紅。判定：`python -m engine_b.watch_poll queue` → `judge` |
| ⑩b 預篩有批次沒送出、或總時限到了還沒跑完 | 段 3「預篩 N｜標旗…｜沒回 m｜沒送出 u（丟掉的批 d、沒跑到 r：總時限到）｜同時 k 個、s 秒」——沒送出的配對明天重排（不是判過）。「沒跑到」天天非 0＝時限太緊：調 `llm.prescreen_total_minutes`（25）或 `prescreen_parallel`（4），daily 加總照 `tests/test_daily_task.py` 守在 480 內（9E.4） |
| ⑪f 線索分流沒組出批次（⑪b 沒成功、或影響對照檔帶錯誤） | 段 1「失敗 1：11f_split_prepare」＋原因；⑪g–⑪i 跟著跳過，段 3 分流影子那一行照印、尾巴是「今天沒有分流紀錄」——**不拿空的對照分流**（缺席不補 0）。只停分流：`config/daily_routine.json` 的 `lead_split.mode` 改 `off`（9E.6） |
| ⑪c 每日摘要沒產生（額度、timeout、全部句子被拒） | 短版 ①②「（LLM 摘要今天沒產生（<步驟> <狀態>）——改列…）」：① 退回分流判 go 的標題、② 退回雷達收據的原文標題與一句事實；Claude 的 ④ 健康度把被額度擋下的 LLM 步驟併成一行並印重置時間。只停摘要：`config/daily_routine.json` 的 `max_llm_calls.digest` 調 0 |
| Codex 額度 | CLI 未回報百分比。互動執行 `python -m scripts.codex_app_probe` 查當下訂閱額度。僅憑 `failed` 無法判定是額度用完。 |
| Claude 週額度快用完（用完時 daily 的分類、預篩、雷達、T2 輪詢、摘要都會 `rate_limited`） | 短版 ④ 每天一行「LLM 額度：7 天 X%（重置）｜5 小時 Y%（重置）」，週 ≥ 80% 粗體＋摘要行「⚠ 週額度已用 X%」（**只印不擋**；門檻量到 2026-12-01 再定）；互動 session 開 workflow／大量 fan-out 前 `python -m crons.llm_quota`（要當下的數加 `--probe`） |
| ⑯ 備份 fail closed「不安全的 raw evidence 引用」 | 某筆 lead 的 ref 以 `library/raw/` 開頭卻不是單一路徑（2026-10-07 事發：`trace_attempts_ref` 寫成「路徑＋說明」）。持鎖用 `python -m engine_b.cli annotate <lead> --ref "<key>=已查：library/raw/…"` 改正後 `python scripts\backup_private.py run`；寫入端 10-07 起當場拒收同型 |
| 開跑時工作區不乾淨 | 段 1 ⚠ 列出路徑（照跑） |
| 保險檢查觸發（LLM 步驟前後指紋變了） | **沒有心跳也沒有 Discord**（心跳會 import 被改的檔）；開 session 時 `crons/routine_hint.py` 第一句說出來 |
| daily 根本沒跑 | 開 session 時 `crons/routine_hint.py`：「今天沒有 daily 執行紀錄」 |

**兩個影子怎麼讀**（Phase 9E；心跳完整版段 3 各一行。影子＝程式只記「它會怎麼做」、不真的做，同一件事照舊由研究那一輪做，事後並排量）：
- **歸位影子**（2026-12-12 起 28 天；`config/event_watch.json` 的 `settle`；`python -m engine_b.event_watch counters` 最後一行）：
  「歸位影子第 N 天／28｜程式會歸位 X 對、其中已有獨立判定 x 對｜**改判觸及 Y 對**〔等待編號〕｜看過預篩不計 z 筆｜#209 回補剩 R 對（…）｜整條收掉沒逐份判 d 份（…）」。
  要盯的是 **Y**：預篩說無關、程式會讓它回去續等，而研究那一輪獨立判成觸及的——每一對都列編號。x 是分母（獨立判定才算；看過預篩的 z 不算）。
  #209 回補每天排 40 份文件回判定（約一週排完），回補叫醒的配對 9E.10 另列、不併進影子樣本。期滿印「**歸位影子期滿（第 29 天／28），等你看**」——放不放手是你在 9E.10 看數字決定。
- **分流影子**（2026-12-12 起 14 天；`config/daily_routine.json` 的 `lead_split`；`python -m engine_b.lead_split line`／`report`）：
  「分流影子第 N 天／14｜有提議 P 則、已到終局 T 則｜**該追卻判停放 Y 則**〔…〕｜算數的樣本 Z／20｜今天送 b 則：提議驗過 v、拒收 r、沒回 m、沒送出 u」。
  **Y 必須是 0**（過關線：提議停放、而終局是已入圖／已備包／你點名的）；Z＝這三類裡有提議的則數。滿 14 天**而且** Z ≥ 20 才到 9E.9；樣本不滿就延長、不降門檻。
  「提議追而終局停放」只在 `report` 印、不是錯（那是省不到的量）。
  **雷達 prompt 改版日 2026-12-12（Phase 9D Step 9D.6；第一輪是 12-13 05:1x）是分流影子樣本的切點**：那一輪起收進來的雷達線索出自新 prompt
  （法說四題多中文、日文搜尋字，輪替層至少三分之一用中文）；9E.9 讀分流影子時，雷達來源的那一部分以這天為界分開看。
- 兩個影子都**不改任何東西**；研究那一輪判等待時佇列預設不印預篩結論、也不讀 `library/private/lead_split/`——獨立才算數。
- 9E 新增的設定鍵：`llm.prescreen_parallel`／`prescreen_total_minutes`／`step_models`（預篩 opus＋xhigh、分流 sonnet＋high）、
  `lead_split.*`（`mode`／`shadow_from`／`shadow_days`／`min_protected_sample`／`chunk_size`／`parallel`／`timeout_minutes`／`total_minutes`；`holdout_rate`／`reverted_sources` 9E.9 才用）、
  `config/event_watch.json` 的 `settle.*`（`mode`／`shadow_from`／`shadow_days`；`sample_rate`／`reverted_classes` 9E.10 才用）與 `backfill_docs_per_day`。`mode` 寫 `on` 在對應檢查點之前一律拒載。

**⑬ 物化結果裡「價格來源」那一行怎麼讀**（2026-12-09 Phase 9C Step 9C.1 起；在 `daily_run_<日期>.json` 的 `13_materialize` stdout，手動跑 `python -m webapp materialize` 也印）：
`價格來源：本機 N 檔／連外 M 檔（列名）／都沒有 K 檔（列名）`——個股頁頂端走勢圖與現價從哪來，一頁一個（封閉字彙 `webapp.materialize.PRICE_SOURCES`）。
**本機**＝Engine C `price_history`（daily ②b 每天整段重抓）；**連外**＝本機一列都沒有、退回 yfinance 唯讀抓（不是錯，但每多一檔就多一次連外）；
**都沒有**＝本機沒有、連外也沒抓到，那一頁頂端印缺席。正常長相是連外 0、都沒有 0、本機＝做完的頁數（9C.3g 起只產做完的頁；12-10 是 6）。
連外突然出現＝有做完的檔不在 Engine C 日線的宇宙（宇宙＝名冊 `config/company_identity.json` 有 ticker 的公司，`engine_c.history_backfill.universe`）——
剛進名冊的，隔天 daily 的日線那一步會補上；不在名冊的，照 INV-1 先進名冊，不在這裡另做對照；都沒有突然非 0＝連外也抓不到（下市、代號錯、被限流——
限流是靜默缺值，先查 `yfinance.shared._ERRORS`）。stderr 若有 `$CCXI: possibly delisted` 那一類，不是這一行的事：是成績單（`--positions`）抓追蹤表與主題等權組的價（9C.6 查到，交 9D）。
同一份 stdout 下一行「三條線卡：有卡 N 張／還沒有卡／讀不到／這一輪沒算」是 9C.2 的卡（每天用當天價重算），讀法見「三條線賠率卡」。

手動跑（這就是正常的每日動作，**會真的發一則 Discord**；⚠ 當下不得持有 interactive 鎖，否則寫入步驟全跳過）：
```powershell
& '.venv\Scripts\python.exe' crons\daily_task.py
schtasks /Run /TN StockBotv2-Daily       # 走真正的排程路徑
Get-Content library\private\heartbeat\daily_task.log -Tail 30
```

**回滾**：LLM 步驟出事 → `config/daily_routine.json` 的 `llm.executor` 改 `none`（triage 與預篩一起停，其餘照跑）。
舊兩個工作已於 2026-09-25（1.2b）刪除，「重新啟用舊工作」這條退路不存在了；真要退回舊形狀，註冊範本在
`library/private/heartbeat/legacy_tasks/*.xml`（`schtasks /Create /TN <名稱> /XML <檔>`），而舊心跳入口要先從 git 還原
`crons/heartbeat_task.py`（1.2b 之前的任一 commit）。

⚠ **`LogonType Interactive`＝只在使用者已登入時執行。** 換成「不論是否登入都執行」要存密碼，會在機器上多一份憑證——刻意不做。
`StartWhenAvailable`：05:10 電腦沒開，開機後補跑（照寄那個工作刻意相反、錯過不補，見「短版什麼時候寄」）。註冊時觸發起點取「下一次」而不是今天（今天已過的時間會被當成錯過的一次、當場補跑）。

### 排程 drain（`crons/scheduled_drain.py`）——第二個 Windows 工作，B 試跑（2026-12-06 使用者同意）

**逐份判讀。** 從 `python -m engine_b.event_watch semantic-queue` 或 `wake-queue` 取判讀指令。`judge`、`wake-judge` 均須且只可帶一個 `--lead <lead_id>`，用自己剛讀的原件。先查原題、來源、限制和版本，逐題確認。同份、同一理由的無關題可一次送出，觸及者單獨附逐字引文。重送用原識別。已判過就查原帳，有別的文件仍須另讀，不能直接把上一份的判斷帶過去。舊指令缺文件時整組不寫，回佇列核對再處理。

**12/22 逐檔查核與故事段落的 sandbox impact review 五步**

1. 排程身分、開工檢查、借用同一寫入權與結帳方式不變。沿用原研究回覆，不增加執行命令或檔案存取範圍。
2. 逐檔的事實與影響須通過原查核。同題沿用完整原句。研究者標示 `故事待核｜代號｜版本｜章節` 時只接受既有長頁或卡片格式及章節編號。網頁只讀當日投影，原文不改。
3. 無新入口、對外請求或付費，`.codex/rules` 增量 0。僅省略短版內完整重複的已核文字，公開原件、另一問題、補查標示和待核條件均保留。
4. 跑 [Daily 白天快測](#daily-smoke)。在同題加一個限制、改公司、加供應層問題、換長頁及卡片版號。對照短版、固定對話輸入、APP 每日與個股頁。回退只還原程式、頁面與研究指示，不重寄或更新舊帳。
5. 自然輪以同一天的已核回覆與完整實寄收據驗證。確認有新事實才合併，問題仍在、能開原件。點選標示可回當日影響。查不到當天有效段落時不將舊版文字冒充新判斷，離線重播與真寄分列。

**12/22 排程開工辨識與失敗原因的 sandbox impact review 五步**

1. 沿用 Windows 原工作、原時間、模型、工作目錄、寫入鎖與執行器。第一步仍是獨立的 `& '.venv/Scripts/python.exe' scripts/writer_guard.py check`。指示先核身分才讀作業說明。兩處指向同一支本機 Python，沒有新工具、外發、自動重啟、憑據或權限。
2. 只在原辨識器中處理已知 PowerShell 雙引號參數內的雙反斜線，還原一層後完整比對。絕不執行回傳字串。首個實質操作若無法辨認為獨立檢查，起始或完成事件都中止。通過仍要看完成狀態、結束碼、原始 JSON 的 safe、排程身分和本輪鎖。若 CLI 帶有外層工具事件，必須是同一個 exec 包住這次獨立檢查，內外均核完才可續行。若有起始命令，參數與結束時必須相符，起始不能夾帶執行結果。後續研究若有另一組完整工具事件，其失敗不改寫開工。同時核對事件和內容的錯誤與整數結束碼。已核的識別碼不能再用，沒有開始事件的外層完成通知不能補認。兩層 JSON 有重名欄位、原生明拒、不明結果、檢查重疊或身分不符都終止。只在原生 CLI 已有的同輪內，獨立檢查報 failed、結束碼 2 且為 Python 指定腳本不存在的完整 Errno 2 訊息時，允許接續核下一次檢查。未通過前別的工作仍會被擋，不自行發起重試。研究完成另核工作和結帳。
3. 既有 `.codex/rules` 固定入口增量 0。異常只存固定原因，分開未認得的檢查格式、核身分前的其他操作或讀不出檢查結果。拒絕或逾時與更新收據同鎖，首次中止後不採信緩衝中的工作、回覆或用量，保留開工原因及後到的串流錯誤類型，中止只發一次，後到斷線與逾時不覆寫首因，不能確認行程終止仍須隔離。不把命令、輸出或借用憑據帶到短版。沒有手動重觸發或重寄。
4. 驗 `python -m pytest -q tests/test_codex_drain_executor.py tests/test_scheduled_drain.py tests/test_codex_daily_acceptance.py tests/test_daily_task.py tests/test_codex_daily_permissions.py`。舊格式、新格式、錯鎖、錯身分、明拒、管線、複合操作及同鎖模擬收尾分開驗。
5. 真實互動命令原文與兩份本機 Codex 回傳格式唯讀重播，排程身分與收尾用合成輸出。12/22 早上失敗的原命令不可回復，當日收據保留。次輪查 `drain_run_<日期>.json` 的第一條已核命令、工作與等待、鎖釋放、短版和 APP，實際排程通過前不算交付已驗。要回退只還原本變更，不覆寫任何當日紀錄。

**12/23 手動與排程研究共讀、分工與 sandbox impact review**

1. 兩種入口都以 `skills/research-drain/SKILL.md` ② 統籌。收件的分類與輪詢並行數、補查名額、排程時窗、模型不變。例行查證按當次需要選用原生唯讀助手，取代下方舊紀錄中只准互動試驗的限制。權限以 AGENTS.md 為準，先前擱置的自動換對話沒有啟用。
2. `python -m engine_b.impact --lead <第一則> --lead <第二則>` 一次核多則，預設文字逐則列出所有對照，共用題文。需要完整欄位仍用 `--json`。結帳有「停放沒交代碰到的等待」時，`python -m engine_b.impact --undisposed` 依原結帳邏輯列出每則缺哪些等待，可加 `--json` 讀配對。兩者只查當下資料，不能證明過去已讀過。顯示被截則拆批讀。程式不送出任何題文、不寫檔、不把查過視作已交代。
3. 原生沙盒、命令入口、外部查證權限與 writer 維持原狀，沒有放寬工具或新增永久放行。這次擴及例行查證的分工授權由指示約束，沒有為子代理建立另一個作業系統帳戶。必須能隔離對話、限制可讀範圍和核對工具使用才能派，否則由主對話自己查。公開查證不帶本機材料，讀指定包不對外。排程或工具拒絕不得改派，未收結果按原題交接。非原生執行器、付費服務、特殊研究與人工核准照舊。
4. 跑白天快測及 `python -B -m pytest -q tests/test_impact.py tests/test_phase10_question_owners.py tests/test_codex_drain_executor.py tests/test_scheduled_drain.py tests/test_agent_workflow.py`。核第四條以後的對照、跨件同題、失聯帳冊、先前已交代的等待，以及研究工具、原版短摘要與寫入邊界。
5. 自然輪核研究日誌、正式判讀、原件版本、仍待追及實際交付。總耗時按起訖，快取及輸入輸出分列。可核對到額外派工才計入其用量，未確定是否已包含時分列未知。回退還原本批指示與影響對照，無須回寫研究帳或重跑收件。

**12/23 研究開場列件與無人值守執行影響**

1. Daily 繼續用零上限。手動與排程研究在開工檢查及機械段之後讀 `python -m engine_b.cli drain --limit 12`。這是下一批待辦，依技能逐批重讀。即使只看到已醒等待，也要對照 `python -m engine_b.cli counts`，不能說新件清空。
2. 清完新件與已醒等待、做深前另查 `python -m engine_b.cli drain --supplements --limit 12`，沿用原有每輪補查上限。開場出現的補查不計接手。
3. 只改既有唯讀列件指示。沿用持倉脈絡檢查、原先的命令、權限、鎖及交接收據，沒有新增網路目的地或常駐規則。命令被拒或資料讀不到就報未核，不自行重排。
4. 用上方白天快測重播零上限、明列件數與反證順序。正式核對可在上述列件命令最後加 `--json`，分開數 `lead` 與 `fired_watch_pending`。看見工作不算做完。
5. 收尾對照當輪實際研究及未完，再核對通知與 APP。回退只還原開場指示及相關測試，不改 Daily 設定或回寫研究收據。

**12/23 研究中斷**　依序核對以下五點，包含無人值守執行影響。

1. `python -m scripts.codex_daily_acceptance --date YYYY-MM-DD` 分開查看收件、同輪補判、排程研究與短版送達。讀取 `drain_run` 的首個檢查、結束碼、錯誤類別及釋放結果，同日的 `brief_send` 核對實寄。沒有補判收據就留缺口。
2. 只讀既有原生錯誤事件。用量上限需明確回報，短時頻率限制、連線中斷、一般錯誤或單獨的 429 不推論為用量用盡。只保留固定代碼，不帶原始錯誤文字。已拒絕、逾時與開工條件照舊。
3. 沿用原命令、排程身分、鎖、截止時間及收據，權限規則增量 0。沒有新增連線、自動重試、檔案清除或重寄。
4. 當日就能執行 `python -B -m pytest -q @tests/daily_smoke.txt`（PowerShell 把 @ 參數加單引號），另驗 `python -B -m pytest -q tests/test_codex_drain_executor.py tests/test_scheduled_drain.py tests/test_codex_daily_acceptance.py tests/test_research_delivery.py`。
5. 收尾殘檔提示只描述當時。查 `python scripts/writer_guard.py check` 看當下狀態。保留來源，不能將暫存內容直接蓋到正式帳，不能用事後查核補寫當日收據。回退只還原本次失敗分類和提示。

**12/23 私人帳暫存檔與下輪開工，sandbox impact review 五步**

1. 受影響的是線索、待辦、等待與假設四份本機帳在換檔前的暫存名稱。12/23 研究中斷時留下的等待暫存檔被列為未提交檔，若仍在原處會擋住下輪開工。只有正式檔能代表完成。未提交的判讀由後續研究重新核對。
2. 照舊在正式檔旁產生隨機暫存檔，正常提交或例外時由原程序收尾。若程序突然中斷，副本留在原地，沒有自動補入、清除或搬移。不要手動把副本蓋回正式檔。依 `python scripts/writer_guard.py check` 核當下的鎖與工作樹，另用 `git ls-files --others --ignored --exclude-standard -- 'library/leads/.*.stage-????????.tmp'` 查本機殘留副本。檔案可能含私人資料。
3. 只排除四個正式檔名各自的專用暫存樣式。一般草稿、舊版無名暫存檔和同名目錄中的檔案仍受檢查。未調整鎖、核版、備份、排程、命令、模型或權限，放行規則增量 0。收尾的未處理檔案數指 Git 工作樹，與是否完成研究分開判斷。
4. `python -B -m pytest -q tests/test_writer_sessions.py tests/test_writer_guard.py` 和白天快測都涵蓋寫好副本後、替換前突然終止。用隔離 Git 目錄驗原帳、下一輪重試、副本仍在及一般未提交檔的攔阻。
5. 回退時先盤點上述副本，保留在本機，不要加入 Git。舊程式仍能讀原本的正式帳。暫存名稱與排除規則要一併核對，不能為了回退而公開既有殘檔。這項處理不會修復導致上一輪中斷的上游錯誤。

**12/25 拆解題查核交付的 sandbox impact review 五步**　① 只動原組稿與原薄卡，封存及讀取介面不變。② 沿用當時及目前的資格、版本、期限與來源核對。③ 不新增命令、網路或權限。④ 白天快測含 `python -B -m pytest -q tests/test_phase10_thin.py -k decompose_followup`。⑤ 以實寄版對讀 APP 與固定對話的原問題及追查連結。回退只撤本次呈現邏輯，不動研究與交付收據。

**12/26 到時收尾提示的 sandbox impact review 五步（計畫 §2.51）**

1. 原排程短版與開場提示共用收尾讀法，只調整已有收據的用字。
2. 同時確認正常退出、兩個停因都為時間、已結束及例行清單明確為空。另核補查、未讀與故障。
3. 沒有新命令、權限、網路或落檔，不改執行入口和兩日警示條件。
4. 跑[白天快測](#daily-smoke)及 `python -m pytest -q tests/test_research_delivery.py tests/test_todo_ledger.py tests/test_scheduled_drain.py`，對照 12/25 有剩件及 12/26 正常到時。
5. 回退只撤回顯示修改。原收據、等待、排程和實寄版不動。

**12/26 逐筆存檔與補查的 sandbox impact review 五步（計畫 §2.50）**

1. 原研究排程和互動研究共用原 `engine_b` 存檔、派題與回覆路徑。時間、補查名額、執行者和工作目錄照舊。
2. 暫存檔寫入仍在同目錄，一筆一次。維持 fsync、持鎖、版本核對和替換。回閱名冊唯讀，無法核回就用現版，不改原收據或等待。
3. 無新命令、外送、網路、寫入位置、模型或權限。`.codex/rules` 固定入口不變。
4. 跑本頁[白天快測](#daily-smoke)及 `python -m pytest -q tests/test_engine_b_leads.py tests/test_writer_sessions.py tests/test_phase10_coverage.py tests/test_phase10_issuer_review.py tests/test_phase10_rotation.py`。以[隔離重播](plans/2026-12-25-phase10f-offline-check.md)核原檔、權限與新舊文件。
5. 自然輪核完整交付、續查原題與實際時間。需要回退時撤回該次程式即可，無資料移轉，不重寄。

**12/25 固定晨報與主動提醒的 sandbox impact review 五步（計畫 §2.40）**

1. 只更新既有「Daily｜市場與研究」固定對話的指示，先讀 [交付規格](daily-reading.md)。同一對話、同一時間。Windows 照寄、研究輪、APP 與獨立雷達不變。
2. 在專案根目錄用 `.venv/Scripts/python.exe -B -X utf8 -m scripts.phase10_daily --date YYYY-MM-DD --reading` 唯讀重放。沿用 `delivery` 與原有本機對帳權限。只在該對話的視覺化目錄製作圖，不外連、不重跑研究或補寄。不加 rules、不放寬寫入。
3. 檢查原文、批次、來源與完整查核。`early_updates` 和 `questions_only` 加上 `other_card_count` 應等於當日薄卡總數。實寄收據失效時拒讀。配套檔不符時明說缺口，勿以現行帳補回。
4. 先跑本頁白天快測，再以 12/23–25 重放，確認沒有更新、短版未展開、缺舊原件版本三種情境。驗「完全沒讀」與「讀過」的隔日派題和續查見 `tests/test_phase10_thin.py::test_scheduled_probe_does_not_need_an_open_or_a_headline`。
5. 改後從 Codex 回讀同一個 07:45 排程的目標、時間、啟用狀態及指示。下一次實寄後先比手機與原文，再查下一輪是否接手、未派原因與有期等待。回退先將原對話切回上一版閱讀指示與 `render`，再撤閱讀入口，不刪實寄記錄。

**12/21 晨間交接與自動維護的 sandbox impact review 五步**

**12/22 同批原訊與查核回看（計畫 §2.21）**　當時使用的 `scripts.phase10_daily.render(folder, day)` 與 `scripts.phase10_daily.delivery(folder, day)` 共用投遞核對。後者回傳實寄原文及同批閱讀資料。以其中的 `run_id` 對原始檔的執行批次，對不上或缺批次時不可引用現存同日檔補明細。消息的標題和連結只用 `sources`，查核只用 `research`。發布日、追查原件日期、收件和本次查核分開，缺日期不推算。舊件缺封存就只交可核的部分，明列不足。

研究晚於照寄收尾時，原 `crons.brief_send.after_drain` 在更新 APP 前把已對過實寄收據的短版及配套檔保留在私人心跳目錄下的 `sent/`。只有完整且同日同指紋的收據能讓重放讀到那兩份，APP 仍讀更新版。若尚在寄送就不覆寫，留存失敗見收尾的 `problem` 及寄送收據的 `refreshed`。仍不重寄，回退不刪私人檔。測試用 `python -m pytest -q tests/test_phase10_brief_research.py tests/test_brief_send.py tests/test_phase10_daily.py tests/test_focus.py`。不可為了試看而補寄。

**12/22 同批影響區與早期等待**　有「本輪查核」的短版，APP 只用同批配套檔中的影響、雷達和摘要統計。缺檔、版次不符時標示未核，舊版沿用原顯示。晚收尾更新只重組 APP。查核有效性與是否續查分開，已解答的公開研究仍能顯示，等待本身不再送查。短版只露部分內容不算整題已列。查 `python -B -m pytest -q tests/test_phase10_brief_research.py tests/test_research_delivery.py tests/test_phase10_thin.py tests/test_daily_page_layers_9c5.py tests/test_webapp_request_path.py`，包含同日覆寫、原件異動、公開資格、到日、缺檔和同一題在各入口的實際文字。

12/21 逐檔送達補驗仍走原短版、薄卡封存及寄送流程。先核 `brief_send` 及內層收據當日已寄、分段全送、實寄短版和封存檔指紋相符，再逐檔比對 `focus_delivery` 與實際印出的行。另對昨日 drain_run 的日期、逐檔回報與收尾版次指紋。原回報遺失或改寫不合併。兩個入口直接讀同一份事件摘要、比較與下一查。實寄新事件的完整行也必須對得上，才可合併該事件。檔案不存在、舊版缺欄、單檔缺行、投遞不完整均不合併。寄出不代表使用者已讀。沒有新目錄、外發欄位、排程或寫入權限。查 `python -m pytest -q tests/test_focus.py tests/test_brief_send.py tests/test_phase10_maintenance.py`。

方案 B 補充（§2.20）。只在原排程研究與互動研究加入 `python -m crons.focus compare 代號`，原入口的本機讀取，無新權限。只允許當日核心和觀察檔，用當前已物化的個人選擇及兩版敘事，原理由不可送搜尋。讀到最後一頁再回比較碼。新指令不改任何帳。既有寫入鎖、原生審核、私人檔案限制與人工 gate 照舊。07:45 只改原對話閱讀指示，不改時間、模型或權限。補跑 `python -m pytest -q tests/test_focus.py tests/test_research_updates.py tests/test_buyer_health_choice_9c4.py tests/test_open_two_gates.py tests/test_webapp_personal_decisions.py`。既有 APP 升級在寫入鎖內以 `webapp.materialize.refresh_attention(today_local())` 刷新同日名單，再重建每日頁。回退一起還原原閱讀指示和程式、重新物化，只讀既有選擇及等待。

1. 未加排程。Windows 與互動共用既有研究流程，07:45 固定對話只讀實寄版。未加任何可寫的 APP 入口。只在既有物化階段讀本機兩版敘事。
2. Codex 第一個命令獨立執行 `python scripts/writer_guard.py check`，驗 scheduled_drain 與當輪 lease_id，再處理既有工作。原有研究身分、人工核准、冷讀、來源限制及自動做深範圍照舊。未放寬命令、付費或網路權限。
3. 清新件後、做深前再盤補查。若回待新件，回原流程。可接手只取一批，重複盤點報待核。指定參數只列件，不會自動查完。開場、收尾同看 `python -m crons.research_delivery` 和原有故事對版待辦，不因個人未選重寫。查核用第 0 頁「版次回報」，不自行製作。逐檔驗原文、批號、讀取版次、收尾與現行版本及關注身分。任何一份缺失或同檔重複只列未核。個人收據改變時，查核仍可讀。
4. `python -m pytest -q tests/test_codex_drain_executor.py tests/test_scheduled_drain.py tests/test_codex_daily_acceptance.py tests/test_phase10_capacity.py tests/test_research_delivery.py tests/test_focus.py tests/test_research_updates.py tests/test_webapp_request_path.py`。驗同鎖、失敗隔離、派發重查、盤中換版、資料過期與無寫入。
5. 下輪核 drain_run 的 writer_lock、supplements、focus_context、focus 與結束狀態。驗 `python -m crons.focus status` 與 APP。回退時還原這輪程式與原 07:45 對話的閱讀指示，保留收據及研究。只重建每日頁用 `python -m webapp materialize --daily`，不重寄。

**12/22 同次多件重排的 sandbox impact review 五步**

1. 在既有 `python -m engine_b.cli drain --limit 12` 和 `--json`，列出同次喚醒仍無逐件判讀的文件及已有紀錄的文件。先看「尚無逐件判讀」，也核實已有紀錄能否對上現版。遇到「原件未核」回同一原題的等待與重排收據，舊制只有第一份時不得視為完整。依當次喚醒區分到日回查和輪詢命中。日期等待也可能提前被輪詢叫醒。只有可公開、同一次命中與判讀都對得上的網址才跟著等待識別交接，受限或資料不足則回原題核對。不輸出判讀、引文或命中摘要。自命中時刻（其餘自喚醒時刻）核對原題和等待的變更史，無法核對一律明示未核。
2. 研究者憑文件識別回 `python -m engine_b.research_handoff --document <lead_id>` 核當輪同文的問題與版本。跨輪文件回原佇列查題文與存取。原件指標不證明可外送、可共讀或已判讀。結構化清單不轉送喚醒理由中的預篩提示。只有本次核對到人工重排的原因可以顯示。取文批次的原件核法另有版號，同一批次簽核範圍涵蓋版號。新批排除重排時間、原因分類和兩個交接指標，原件、問題、主體與存取仍逐一對版。
3. 交接仍唯讀。在原本的追源停放寫入中，換題沿用同一個等待時，同步明示日期和由原題帶出的查詢詞。一般停放保留自訂詞，網搜已啟用時須可公開才改寫搜尋詞。種類、標的及重排後首次補題都沿用原題的變更記錄。未另建入口，既有名冊不批次改寫。不增加命令、憑據、連線對象、無人執行權限或手動授權範圍，不改排程、上限、模型、分類及研究處置。既有取文程序只在原交接資料內記核法，缺版號的舊批照原規則核對，未知版號拒用。
4. 用 `python -B -m pytest -q tests/test_phase10_requeued_files.py tests/test_phase10_capacity.py tests/test_engine_b_cli.py tests/test_phase10_blind_dispatch.py tests/test_wake_screen.py` 驗同次、換題、換檔、改權限、舊批、同日重排及提示隔離。另在副本比對叫醒紀錄和實際文字及 JSON 清單，逐件確認原題、等待、每件收件時間、逐件判讀及排回的順序，不用逐件紀錄推定研究已完成。
5. 實際接手再看當天逐題交接與研究收尾的未核項。回退還原本次清單、等待同步和交接讀寫程式，保留原研究、等待及私人批次。舊程式遇到新批已重排的題須從原佇列重新核，不重簽舊資料。

**12/22 同一題的搜尋與等待**　沿用 `python -m engine_b.watch_poll prepare` 產生的本機批次和 `apply`。兩個步驟使用相同的等待、公開原件和題文核法。若跨版尚有舊批在途，須重出題，不以新規格重簽。`withheld` 在原批次列出等待和未送原因，心跳報數。實查紀錄須屬於同一條等待和當次回答，舊題或新舊混合不可分的搜尋不得算給新題。能分開原工具事件時依各自的網址收件。只有同次呼叫紀錄的舊格式不能據此分拆。新命中在原有 `poll.hits` 同列記錄查詢指紋及網址對版資料，交接照當下的公開資格再核一次。舊命中只核原有收據，不能當成新版實查證明。追源題文、查詢提示和送出的文字都先檢查公開性。沒有增加授權、付費呼叫、網域或可執行命令。回退時一起還原出題、收件、等待及交接讀取，保留原始紀錄。驗 `python -B -m pytest -q tests/test_watch_poll.py tests/test_phase10_requeued_files.py tests/test_heartbeat_phase1.py tests/test_phase10_rotation.py`。

**12/22 送查前與等到日的對照**　`prepare` 的 `counts.not_in_batch` 包括因公開性或原題未核暫緩的 `withheld` 和未輪到的等待，兩者不可重複加總。按原順序挑可送的，額滿就停。等待過多時 `withheld` 僅列已檢查的部分。即使 `apply` 逾時也能從 `10d_poll_prepare` 的摘要看到未送數。保留自訂搜尋詞，題文另列。更改日期或主體用原本的解除停放及再停放流程，不能直接改註記跳過等待登記。重查日取這次登記之後第一個明示日，公告可以先到。原題內容更新後應對新版重查，不能把舊結論接上去。回歸入口同前，另含 `tests/test_daily_task.py`。

**12/22 問題、查詢與文字公開性**　`crons/poll_prompt.md` 及本機查詢清單共用本次 `question`。手訂 `query_hint` 只協助找資料，沒有明示題文時才搭配 `fact` 界定範圍。排除已知舊題時可忽略站域、檔案類型與日期搜尋限定，實際工具回覆和網址的配對仍須核對完整實查詞。點名的位置若是內部識別，僅公開問題能用，內部標題及位置不傳。若另附非公開原件、待驗的帳戶權限或本機檔名，整題留在原等待並報未送。檢查 `python -B -m pytest -q tests/test_phase10_requeued_files.py tests/test_watch_poll.py tests/test_phase10_thin.py`。沿用原有一次一條 WebSearch 和 `prepare`、`apply` 呼叫，未加命令前綴、工具、網域、寫入權或付費管道。回退需將提示詞一同還原。

**12/22 跨題重查及舊件**　手訂提示可以輔助同主體的一般等待。重新指定主體或走原本的公開補查時可能重設提示。內網專用網址及不能區分是檔名還是名詞並列的斜線組合，不交付外部搜尋。只有出題時這樣檢查，與等待到日及文件被動喚醒分開。原 20 條可輪詢等待副本同日可出題，另有 12 筆舊題用斜線連寫英文，沒有一筆啟用輪詢。啟用前要改為無歧義的文字。驗 `python -B -m pytest -q tests/test_phase10_requeued_files.py tests/test_watch_poll.py tests/test_trace_wait_plan.py`。同一原件欄位補充若已換版，舊判讀不得移掛。前次歷史只加舊版識別，不存新的本機位置。

**10F 背景補查離線預覽與 sandbox impact review 五步**

1. `python -B -X utf8 -m engine_b.cli drain --background-preview --limit 12` 只看本機佇列，無須持寫鎖。不連網、不查持股、不發題、不檢查實際開工許可。明確傳入上限，省略時沿用原設定，可能為零。這是互動診斷，未增設無人值守任務或核准命令。
2. `available` 顯示各用途的可派數，類別間可重疊。`blockers` 是本批讓位的原因，`batch` 是按原分配可派的上界，未確認收據前沒有完成量。`unknown` 非空時對應數量為 null，其他類別只表示已核部分。主名冊缺失或格式錯誤直接拒絕試算。等待未核時整批不派。歷史名冊缺失或有舊件找不到原收件，不能用零宣告已清完。
3. 正式入口仍是手動和排程共用的 `drain` 與 `annotate`。早期查核只交接已核同版的公開短句、連結與下一問。版本未核時回原題，別用相同關鍵字反覆查同一份未變文件。不得把受阻視作沒有證據。所有寫入沿用原身分、單一寫鎖與原收據，外查限制、人工核准、模型、付費及網路權限均不變。
4. `python -B -m pytest -q @tests/daily_smoke.txt`（PowerShell 請把 `'@tests/daily_smoke.txt'` 當作一個引數）。另驗 `tests/test_phase10_capacity.py`、`tests/test_phase10_thin.py`、`tests/test_phase10_brief_research.py`、`tests/test_codex_daily_permissions.py`、`tests/test_webapp_request_path.py`。比對預覽、補查、實際回覆、同日再跑與跨日接手，原件換回也不可沿用中間另一版的結論。
5. 自然輪核對新收到的 `early_checks`、下一次 `drain`、實寄薄卡與 APP。以原件和等待為準，辨別首查、重試與真正結束主動追查。回退時保留原始收據及等待，若暫停沿用答案，仍須使用同版查核，不能退回只看停放版的舊讀法。備份及研究開工順序以 `python -m crons.daily_task --dry-run` 核對。

<a id="timing-10f"></a>

**10F 研究間隔與同版合讀（12/25）**

`python -B -X utf8 -m crons.scheduled_drain status --timing 2026-12-25` 只讀指定日的 `drain_run`。12/25 舊收據只能核工具計時 4,844.4 秒，其中 2,693.6 秒沒有內層工具。新收據另列下列資訊，Daily 不加段落。

- `gap_seconds` 只拆原有 `unattributed`，分開回合前後、外層 exec、其他外層、外層重疊及回合內事件間隔。工具只有完成事件就保留未量次數。工具與時間對不攏、串流異常就報未核。
- `between_events` 按相鄰事件列次數、總秒數、最久一次，報告列總時間最多的五組。只表示間隔，無從區分模型、服務或其他等待。`operations` 為各工具起迄，平行會交疊。重試限開工時已見相同命令失敗，不能當作重複研究量。
- 同輪同時有錯誤和結束訊號時，從原收據讀 `activity.first_native_error`。例如 `(Get-Content -Raw -Encoding UTF8 library/private/heartbeat/drain_run_2026-12-29.json | ConvertFrom-Json).activity.first_native_error`，日期換成待查日。`received_at` 是父程序第一次接到原生錯誤的 UTC 時刻，`completion_seen` 表示此前是否已收到有效的結束事件。可與同輪日誌對時，時間接近不能證明成因。舊版、未收到原生錯誤或拒收後才到達的事件沒有此欄，缺欄不能推定成功。串流異常仍不得以 `--timing` 出具完整工時。

**sandbox impact review 五步**

1. 排程仍是原 Codex 執行器每日早上一輪。新增計時讀取只供操作人查，研究沿用 `python -m engine_b.research_handoff --document <第一件> <第二件>`。可單件、可小批，輸出不全就縮小。原本的 `drain` 在排定工作後才標示晨查及歷史同件。
2. 工作身分、原始檔案限制、時窗、逐題判定、人工 gate、補查名額照舊。合讀結果按每件的 `questions` 核條件、缺件與限制，逐份確認 `condition_ids`、正文版本及 `also_pending`。`missing_receipts` 列缺同輪逐件收據，與題文改版及原題限制分開看。回原佇列核對處置，不代答。
3. 沒有新增固定執行入口、外送、付費、權限或規則。`.codex/rules` 的 allow 數仍為零。只在原收據增列計時統計，無命令原文、參數、檔名、題文或重試指紋。
4. 跑 [Daily 白天快測](#daily-smoke)、`tests/test_codex_daily_permissions.py` 及 `python -m crons.daily_task --dry-run`。主測 `tests/test_phase10_timing.py`、`tests/test_phase10_shared_reading.py`，含平行、殘缺、跨輪、受限及同址換版。
5. 下次自然輪將回合內間隔、外層與啟停加回原未歸因數。抽同份文件的不同原問，對回原件、逐件判讀、實際等待或重評及交付。回退只還原程式與研究指示，不重寫收據。

**10F.4 逐題核對與分工的 sandbox impact review 五步**

1. 在同一個 Daily 和排程研究入口調整。預篩在原私人批次加配對清單，研究輪的 `python -m engine_b.research_handoff` 列當天原件與等待，帶 `--document <lead_id>` 才讀同版可核的題文。完整問題仍依原佇列處理。限本機、題文換版、時窗不符都不可沿用。舊批次無清單就列未核。Daily 完成預篩準備與完整性檢查、正式收尾成功且已釋鎖即可接手，後續心跳送達獨立。主題與原件在取文當時、研究接手時皆要能核來源和存取。預篩送出、逐字核引與交接都驗正文版本，台股重訊等自帶全文改版就重讀。結構化派工只列等待識別及類型，前輪同文待辦看 `also_pending`，回原盲讀入口核。語意標旗和判定各自記錄當輪正文版本，排程收尾只加計數。
2. `llm.triage_parallel`、`llm.poll_parallel` 各限 1 或 2。取代下方較早的固定補查上限，規則見 ARCHITECTURE §10F.4。並行只複用既有隔離工作目錄和執行器。每次送出前各自檢查目錄、上層指令、權限、時限、工具及來源。重用前目錄已變或殘留檔案，整步拒收，保留現場與已送批次紀錄。初篩及輪詢的所有已回報回合識別均要唯一，逾時與失敗也算，整步結束後沿原本的檢查與唯一套用入口。Codex 研究計時存類別秒數與上方的間隔統計，無逐條指令、網址或全文。
3. 新增唯讀查詢無網路、無寫入，沒有新增排程、登入、供應者、付費來源、憑據或永久 prefix。原有搜尋、鎖、父子程序身分及人工 gate 不變。沒有允許無人追加模型子代理。新回合只在互動盲測執行。
4. 執行 `python -B -m pytest -q tests/test_phase10_capacity.py tests/test_daily_task.py tests/test_watch_poll.py tests/test_codex_drain_executor.py tests/test_scheduled_drain.py tests/test_phase10_coverage.py tests/test_semantic_watch.py`。確認反序、重用回合、目錄殘留、單批異常、缺段、同網址補文、權限變動、同日換批及跨日不串。名冊缺失不能派補查，合法空名冊能派。有任一待處理問題時按同一分類阻擋與列件。交接待核在短版另列，9E 的原帳結帳口徑保留。另跑 `python -B -m pytest -q tests/test_phase10_blind_dispatch.py tests/test_settle_shadow.py tests/test_shadow_measurement.py`。確認派工前後無提示，原文換版、無從核版不計獨立判讀，原判定和研究進度保留。
5. `python -m crons.daily_task --dry-run` 核命令，`python -m engine_b.cli drain --limit 12` 只列派發。下次自然輪查 daily_run 的 parallel、max_in_flight、elapsed_seconds、calls、未送與拒收。drain_run 看 activity、reported_blocker、question_audit、round_left 與放鎖，最後對短版。停用雙路將上述兩設定改為 1。完整回退還原本次程式與 skill，保留所有已寫研究和原始收據。

**2026-12-17 首輪修復與 sandbox impact review 五步**（[當日驗收與計數口徑](plans/2026-12-16-codex-migration.md#12-17-首輪驗收結果)）

1. Daily 保留雷達搜尋的逐次配對與拒收，錯誤只留固定原因。單一 raw 檔名拒收混合網址。16 未產出本輪快照時跳過 16b，只有本機成功或僅上傳失敗（exit 3）才驗還原。
2. 排程原有 `engine_b.cli consume-fired` 可正式排回，`--dry-run` 只預覽。工具說明已區分兩者。停放對照接受 `ew_0694/0695`，單純數字不算。收據 `status=ok` 仍須看 `stopped_why`，值為 `error` 時短版明示未完成。
3. 命令、旗標、身分、網路、憑據及權限不變。未開放備包、入圖或假設寫入，沒有新增 prefix rule。
4. 反測 `python -m pytest -q tests/test_daily_task.py tests/test_codex_daily_probe.py tests/test_codex_daily_acceptance.py tests/test_codex_drain_executor.py tests/test_scheduled_drain.py tests/test_impact.py tests/test_lead_ref_registry.py`。
5. 檢查 `python -m engine_b.cli classification-health`、`python -m audit invariants` 與 `python scripts/backup_private.py status`，對照當次和還原的 backup_id。以 `python -m scripts.codex_daily_acceptance --date 2026-12-17` 確認原收據仍報錯。下一輪核對實際雷達、備份、研究收尾，禁止把合成測試當作正式成功。

**2026-12-17 原生執行與 sandbox impact review 五步**

1. `config/daily_routine.json` 的 `drain.executor` 選擇本機 CLI。Codex 和 Claude 在同一個工作目錄，直接讀 `AGENTS.md` 和 `skills/research-drain/SKILL.md`。研究順序和入口只維護在共用 skill。原有 Python 排程負責二次 guard、鎖、逾時、核帳、收據和一次寄送。Daily 的執行器另設，兩者都不自動回退。
2. Codex 用 `exec --approve-for-me --ignore-user-config --strict-config --ephemeral --json`，Windows 同帳號受限沙盒 `windows.sandbox="unelevated"`。可用工作區 shell、內建搜尋與原生抽查子代理。Git 和需要連線的研究命令由原生機制逐次審核。禁用外掛、hooks、桌面控制和瀏覽器。不保證每條命令都會獲准，遇拒保留未完成原因，不換身分或擴權。首次隔離測試發現獨立沙盒帳戶寫的檔案無法由原帳戶讀回。
3. 移除排程專用命令白名單，沒有新增永久放行規則。研究子命令帶 `scheduled_drain` 和本輪借用憑據，父程序獨持放鎖憑據。可提案、備包及抽查，私有或授權未明資料不轉送。排程不得核准入圖、寫 Engine C 判讀、改 thesis、作出或記錄實盤決定。核准戳記、圖載入與引文回填、交易及未買決策帳、Sheet 可寫服務都在原入口檢查身分。找帳號的每週付費請求只給 Daily 或互動身分。各類等待都核對有效日期。這和 Claude 一樣仰賴執行器遵守研究指令與工具入口，工作區沙盒不逐筆判定研究資格。需停用時確認行程和鎖後關閉 `drain.enabled`，亦可手動切回 `claude`，不回滾研究帳。
4. 反測 `python -m pytest -q tests/test_codex_drain_executor.py tests/test_scheduled_drain.py tests/test_codex_daily_permissions.py tests/test_admission_audit.py tests/test_event_watch.py`。程式沒啟動就放鎖，啟動後無法證實行程樹退出則隔離。臨時目錄實測見[遷移紀錄](plans/2026-12-16-codex-migration.md#12-17-直接執行共用-skill)。
5. 正式驗收用 `python -m scripts.codex_daily_acceptance --date 2026-12-18`。另核當日 `drain_run` 的 executor、init.interface、session_id、skill_sha256、commands、exit、stopped_why、round_left、放鎖與寄送。命令只留摘要。必須有 Step 0 的 `writer_guard check` 成功及後續非預覽的工作命令成功，另查收尾與實際研究成果。開工檢查單獨跑，父程序查原生事件中的 JSON。若 guard 明確拒絕就中止行程樹，確認已停才記 skipped。Windows 上 Python 開不了腳本也可能回 2，未執行的命令不算 guard 判定。抽查未核或有缺陷不得帶進批次核准建議。

daily 的 ⑰b（12-10 前是 ⑳）只做一件事：`schtasks /Run /TN StockBotv2-Drain`。研究在那個工作自己的行程裡跑；daily 本身仍不做研究。
設定只住 `config/daily_routine.json` 的 `drain`（開關、工作名、截止時刻、試跑期、模型與 effort、時限）；工作由
`scripts/register_drain_task.py` 導出（**沒有時間觸發**、入口 pythonw、`IgnoreNew`、`InteractiveToken`）。取代 12-04 的 A 試跑：
A 是互動 session 裡的 CronCreate，排程只活在那個 Claude 行程裡，12-06 行程結束、Windows 更新重開機後無聲消失。

```
daily ⑰b       python -m crons.scheduled_drain trigger
                 → 關閉／不在試跑期／已過 drain.trigger_cutoff_local → 不觸發，drain_trigger_<日期>.json 寫理由
                 → 否則 schtasks /Run /TN StockBotv2-Drain
StockBotv2-Drain  pythonw crons\scheduled_drain.py run
                 ① writer_guard check（身分 scheduled_drain）不過 → 記 skipped，不叫模型
                    working tree 不乾淨時連「幾個檔、哪些、最後什麼時候改」一起記（check 輸出的 dirty 欄）
                    例外（停放）：沒 commit 的東西全部是 drain.park_untracked 範圍內、閒置夠久的新檔 → check 照過、
                    列在 parked 欄；這一輪 prompt 寫明不碰它們，跑完入口核對內容沒變、也沒被 git add
                 ② 父程序取寫入鎖（身分 scheduled_drain，TTL＝timeout＋15 分，子程序只借用）
                 ③ 依設定啟動 codex exec --approve-for-me 或 claude -p --permission-mode auto（prompt 走 stdin）
                    prompt 尾巴多一句收工時刻（12-10 起：drain.wrap_up_local 前收尾，短版最晚 brief_deadline_local 照寄）
                    Codex 核對完整回合與收尾，Claude 檢查 init.permissionMode。逾時殺整個行程樹
                 ④ 父程序在鎖內核帳，寫 drain_run_<日期>.json（回合、用量、工作樹及收尾），再記錄放鎖結果
                    taskkill 失敗、程序退出不明或串流未關閉 → 保留已收到的回合資料，隔離鎖，依下方 Writer lock 段核查
                 ⑤ 寄短版（12-10 起；crons.brief_send.after_drain）：daily 還沒收工就等（最多 15 分）→ 還沒寄：重組心跳＋
                    重物化每日頁＋寄；照寄先寄了：只重組＋重物化每日頁（不寄第二則）。結果記進 drain_run 的 brief 欄
短版頂端        「排程 drain｜今天 跑完 HH:MM–HH:MM／還在跑／跳過／失敗／沒觸發」（12-10 起在頂端、講今天；原本 ④、講昨天）；
                 試跑到期後改印「等你回顧」
```

查證：
```powershell
schtasks /Query /TN StockBotv2-Drain /FO LIST /V                    # Status=Ready；沒有時間觸發
& '.venv\Scripts\python.exe' scripts\register_drain_task.py          # dry-run：與現行註冊值的差異應為「無」
& '.venv\Scripts\python.exe' -m crons.scheduled_drain status         # 心跳那一行
Get-Content library\private\heartbeat\drain_run_<YYYY-MM-DD>.json    # 狀態、理由、收尾、命令摘要。Codex 使用 ephemeral，依這份收據核帳
```

**失敗長相**（都在短版頂端那一行：drain 收尾寄的那一則講今天這一輪；照寄的那一則寫「還在跑」，失敗的那一輪留到隔天才看得到）：

| 情況 | 那一行印什麼 |
|---|---|
| 鎖在你手上、還在避讓窗 | 「跳過（HH:MM）：<writer_guard 的理由>」——模型沒被叫 |
| 工作目錄有沒 commit 的檔（2026-12-09 起帶證據） | 「跳過（HH:MM）：N 個檔沒 commit（最後改動 MM-DD HH:MM）——<為什麼不能當成停放>」，例如「有 48 個已追蹤的檔被改動（例 AGENTS.md），寫到一半的程式或文件不能繞過」。完整清單在 `drain_run_<日期>.json` 的 `guard.dirty` |
| 只有上一個 session 留下的新節錄（停放） | 不跳過：「跑完 …；上一個 session 停放的 N 個新檔沒碰」。內容變了或不見了 → 「**上一個 session 停放的檔被改或被刪**（N 個，例 …）」；這段期間被 `git add`／commit → 「停放的 N 個新檔這段期間被收進 git（<收它們的 commit>）——是你那邊的 session 收的就沒事」（同一個 git 使用者，程式分不出是 drain 還是你回來續工的 session 收的，所以印 commit 讓你一眼看出來）。清單在 `drain_run_<日期>.json` 的 `parked` |
| session 自己在 Step 0 判跳過 | 「跳過（HH:MM）：<那一行的原因>」 |
| daily 09:00 以後才走到 ⑰b、試跑到期、關閉 | 「沒觸發：<理由>」 |
| 觸發了但工作沒起來（登出、工作被停用） | 「**觸發了但沒有執行紀錄**」＋查證命令 |
| CLI 登入過期、額度用完、出錯 | 「**失敗**（HH:MM 開跑）：<subtype 與最後一行>」；stderr 在 `drain_run_<日期>.stderr.txt` |
| 跑超過時限 | 「**逾時**」（整個行程樹已殺、鎖已放；工作目錄若沒收乾淨，你下次 check 會被擋） |
| Claude 權限模式不是 auto | 「**權限模式不對、已終止**」 |
| Codex 缺開工、工作或收尾紀錄 | 失敗，從 `commands` 與 `error` 核對哪一步缺證據 |
| Claude 跑完但沒收尾那一行／工作目錄沒收乾淨 | 「跑完 …，**最後沒有「drain 完成」那一行**」／「**工作目錄沒收乾淨**（N 個檔）」 |
| 行程被殺、關機 | 「**沒收尾**（HH:MM 開跑後沒有結束紀錄）」 |

**停放的範圍**（`config/daily_routine.json` 的 `drain.park_untracked`；規則住 `scripts/writer_guard.py::_parkable`，只對
`scheduled_drain` 身分成立，你自己的視窗照舊擋）：沒 commit 的東西**全部**符合才算——都是沒被追蹤的新檔（已追蹤檔的改動、
已經 `git add` 的都不算）、路徑落在 `globs`（現在只有 `library/raw/*.txt`）、檔名只有一般字元、每個檔閒置滿 `idle_minutes`
（60）、不超過 40 個。有一個不符合就整輪照舊跳過，並印出是哪一條。關掉：`park_untracked.enabled` 改 `false`。
它們留在原地、照樣沒被追蹤，原 session 回來自己收——入口**不替它 commit**（`library/raw/*.txt` 也可能是還沒補排除行的逐字稿全文）。

**回滾**：`drain.enabled` 改 `false`（⑰b 照跑、只寫「沒觸發」；⑲ 看到沒觸發就當場寄，回到 12-10 前的寄法）；
連工作一起停：`python scripts\register_drain_task.py --disable`（drain 與照寄兩個工作一起停）。
**你自己要開 drain 時不用先停它**——兩邊各有寫入身分，鎖在誰手上誰先做，另一邊的 check 會被擋。
⚠ 同 daily 為 `InteractiveToken`：只在你已登入時執行（不存密碼）。沒登入那天不會補跑（沒有時間觸發），心跳照實印。

### 短版什麼時候寄（`crons/brief_send.py`，2026-12-10 起）

使用者 12-10 讀完短版問「我要怎麼知道 drain 完沒？」「5 是開工前的數字？…很不直覺」——短版 06:15 組、drain 07:26 才跑完，
頂端講的是昨天那一輪、⑤ 是開工前的數。改成**短版等 drain 收尾才寄**，三個叫法、誰先走到誰寄，一天一則：

```
05:10  daily（約 45 分）→ ⑰b 觸發 drain → ⑱ 心跳（先寫一份給 APP 每日頁頂著）→ ⑱b 每日頁 → ⑲ brief_send daily
         今天 drain 觸發了 → 不寄（deferred）；沒觸發（關閉、到期、09:00 後）→ 當場寄 ⑱ 那一份
約05:55 drain 開工；prompt 告訴它 drain.wrap_up_local（07:20）前收尾
drain 收尾  brief_send.after_drain：等 daily 收工標記（最多 15 分）→ 重組心跳（--write-snapshot）→ 重物化每日頁 → 寄
07:30  StockBotv2-BriefDeadline：brief_send deadline——還沒寄就重組、物化、寄（頂端寫「還在跑」）；daily 還在跑就讓（yielded）
         照寄先寄了，drain 收尾時只重組（不帶 --write-snapshot）＋重物化每日頁，APP 跟著更新、Discord 不寄第二則
```

- **一天一則**靠 `library/private/heartbeat/brief_send_<日期>.json` 以 O_EXCL 建檔：先建到的寄，另一個只讀得到「已寄」。
  **快照只由寄出去的那一份寫**——明天「較昨天」比的是你收到的那一則。
- 寄的動作仍只走 `scripts/publish_daily_brief.py`（outbound 唯一入口）；這支只寫 `library/private/heartbeat/` 與
  `library/private/app/state/` 的 derived 檔（同 ⑱／⑱b），不寫 authority、不取寫入鎖。
- **照寄錯過不補**（`StartWhenAvailable=false`）：開機晚了那天 daily 會補跑、由它觸發的 drain 收尾寄；照寄若補跑會先搶到一天一次、
  寄出 daily 還沒跑完的半份。
- **沒寄出去是沉默**（Discord 上看不到），所以由開 session 的 `crons/routine_hint.py` 說：照寄時刻＋20 分還沒有紀錄、寄送失敗、
  停在「寄送中」三種各一句，附補寄命令。

查證：
```powershell
& '.venv\Scripts\python.exe' -m crons.brief_send status              # 今天寄了沒、誰寄的、drain 收尾有沒有再更新 APP
schtasks /Query /TN StockBotv2-BriefDeadline /FO LIST /V            # Status=Ready、Next Run Time=明天 07:30
& '.venv\Scripts\python.exe' -m crons.brief_send send               # 手動補寄（今天已寄就不寄；--force 再寄一次）
```
改時間：`config/daily_routine.json` 的 `drain.wrap_up_local`／`brief_deadline_local`（收工必須早於照寄）→
`python scripts\register_drain_task.py`（dry-run）→ `--apply`。回滾：`drain.enabled=false`（⑲ 當場寄，回到 12-10 前）。

### 一輪的收尾紀錄與「下一步貼」那一句（Phase 9E Step 9E.1，2026-12-10 晚起）

修訂 A14／A15「研究的一輪有終點」：短版 ⑤ 第一行與開場提示的「研究面」是同一句（`engine_b.todo_ledger.next_prompt`），
由**最近一輪的收尾紀錄**＋當場算的現值機械導出，不再因為「流進新東西」叫你清。

```
排程那一輪   drain 收尾時（持鎖中，約 11 秒）算一次待做清單 → drain_run_<日期>.json 多四欄：
             by（scheduled）、stopped_why（time／quota／error／null）、round_left（歸一輪、還沒到終局的格）、deep／passive
             清單組不出來：round_left = null ＋ round_problem（不寫一份假的「清完了」）
             stopped_why 先採這一輪自報的「停下原因：清完｜time｜quota｜error」那一行（9E.3；原值記 stop_reported）；
             沒寫或認不得才照執行狀態推（逾時＝time、失敗＝quota／error、過了收工時刻＝time，其餘 null）
互動那一輪   python -m engine_b.todo_ledger close-round [--why time|quota|error]
             → library/private/heartbeat/round_close_<日期>.json（同一種紀錄；有剩下卻沒給 --why 會 exit 2）
讀           近 7 天兩種紀錄取最新的一份（todo_ledger.latest_round）；scheduled_drain.round_inputs 另判
             「今天排程沒跑」「排程那一輪連兩天沒跑完」
```

看收尾紀錄與現在的差別。沒收尾、異常、剩件或收尾後淨增都要明說。只有排程已啟用且明天仍在試跑期才預告續查。
開工從前輪收據只帶待辦種類，按當前帳逐一核實。未讀不能當完成，下一輪不重做已結案的項目。

**只有三種警報叫人**：反證觸及超過 48 小時沒處置、任一歸一輪的格最老 ≥ 7 天、排程那一輪連兩天沒跑完。
每一格歸誰（`owner`：round／deep／passive）住 `engine_b/todo_ledger.py` 的 `LEDGER`；做深由你點名或守門後有限啟動，舊卡例行改版仍只限互動，
舊尺那一格是被動格（換版時跟著降），兩者都不算進一輪的終點。

查證：
```powershell
& '.venv\Scripts\python.exe' crons\phase_status_hint.py                      # 開場提示（含「研究面」那一句；約 12 秒）
Get-Content library\private\heartbeat\drain_run_<YYYY-MM-DD>.json            # by／stopped_why／round_left
```

#### Sandbox impact review 五步（2026-12-12：Phase 9D Step 9D.7 第 4 項「成績單抓價改讀本機日線」——命令字串不變、連外變少）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | daily ⑤ `scripts/outcome_if_settled_today.py` 與 ⑬ `materialize --positions` 的命令字串不動，同一支 `collect()`。變的是取價：三條 lane（live／paper／history）與主題等權組成員改讀本機日線（Engine C `price_history`，唯讀連線，經 `alpha.providers.close_series.local_close_series`——②b 每天整段重抓的那一張，9C.1 個股頁已在讀）；**本機沒有的照缺席、逐檔列，不連外補**。連外只剩兩組不在名冊裡的固定清單：QQQ／SOXX（`_benchmark_series`，原路徑）與 §5.2 觀察名單裡本機沒有的成員（12-12 實測 18 檔）——拿掉會改掉主基準與第二基準的定義。`price_budget` 多兩鍵：`online`（這一輪連外的是哪幾檔）、`local_unreadable`（本機讀取出錯、與「本機沒有」分開）。沒有新主機、沒有新 LLM、不寫任何 authority；⑤ 的兩個聚合檔照舊（值會跟著來源變一點，見 smoke）。**9E 正在量的步驟一個沒動** |
| **2 skill／prompt／本檔** | 本節；`docs/ARCHITECTURE.md` 成績單那一段（取價來源一句）；讀者表 `docs/reports/2026-12-12-phase9d-cleanup-readers.md` §4；skill／prompt 不描述取價——不改 |
| **3 最窄 rule** | 不新增 `.codex/rules`、不改 `.claude/settings*.json`、不加任何放行——只少連外 |
| **4 permission contract test** | `tests/test_measurement_lanes.py`：lane 與組成員一檔都不連外、連外的只有觀察名單裡本機沒有的、報酬與對組超額跟「同一份價整段注入」一樣；本機沒有的 lane 代號缺席而且不連外補（連外那支什麼都抓得到也一樣）、本機讀取出錯另外數；本機那一段讀還原收盤、≥ start、≤ as_of、單位照名冊；history lane 不再逐檔連外。`tests/test_closing_bars.py`：收盤狀態計數只記連外那幾檔。突變三條實跑變紅 |
| **5 端到端 smoke** | 2026-12-12 晚真資料：⑬ `--positions` 單跑 13.9 秒（9C 結案量的是約 51 秒，含逐檔連外）；改前改後兩份 artifact 逐列比——paper 168 列、history 22 列、live 0 列，**有差的每一列寫了原因**（讀者表 §4）：三個量裡 paper 的 n 167 → 168、籃子總報酬 −23.67% → −23.57% 全來自 CCXI（連外只剩 11-04 一根、量不到 → 本機留著整段、量得到，終點停在 11-04）；其餘是 12-11 那一根本機抓得早（ARBE、LIDR、POET，9C 結案 §4 第 10 條那道縫）、HPS-A.TO 12-11 除息連外已還原本機還沒（明天 ②b 整段重抓會收斂）、與表示精度。`$CCXI: possibly delisted` 那行不再出現（CCXI 不再連外）。⚠ **L13 真驗收等 12-13 05:1x 真排程**：看 ⑤ 與 ⑬ 的秒數、`price_budget.online` 是不是只有基準＋觀察名單那幾檔 |

#### Sandbox impact review 五步（2026-12-12：Phase 9D Step 9D.6「雷達補繁中」——prompt 與批次形狀變了、命令字串不變）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | daily ①b `python -m engine_b.radar prepare`、①c 雷達的 `claude -p`（仍**只開 WebSearch**、argv 一個字沒改）、①e `python -m engine_b.radar apply` 的命令字串都不動。變的是：①b 的批次每個輪替層多帶 `name_zh`（唯讀 `config/node_labels_zh.json`，經 `alpha.node_labels`；讀不到＝空表、照舊只帶層名）；①c 的 prompt（`crons/radar_prompt.md`：法說四題各另加一次繁中、一次日文搜尋字、日文要帶假名；輪替層至少三分之一用中文；上限 36 → 44）與時限 `radar.timeout_minutes` 18 → 22（同比例；daily 各步加總 457 → 461／480，必要步驟保留 19 分）；①e 的收據多 `query_languages`（每個搜尋字一個值、與 `queries` 同序）、summary 多 `queries`／`query_languages`——只寫 `library/private/heartbeat/`（derived）。⑱ 心跳段 3 與短版 ② 小字多讀這兩鍵（零網路）。沒有新主機（搜尋是模型自己的 WebSearch 工具，換語言不換端點）、沒有新 LLM 步驟、不寫任何 authority。**9E 正在量的步驟一個沒動**（預篩、判定、⑪f–⑪i 分流、harvest 五個帳號）；但雷達線索的組成會變，所以「兩個影子怎麼讀」記了切點 |
| **2 skill／prompt／本檔** | `crons/radar_prompt.md`；本節與「兩個影子怎麼讀」一句；ARCHITECTURE 外部雷達那一列；`config/daily_routine.json` 的 `_doc_timeout` 沿革 |
| **3 最窄 rule** | 不新增 `.codex/rules`、不改 `.claude/settings*.json`、不加任何放行；Windows 工作的總時限 480 不變、不用重登 |
| **4 permission contract test** | `tests/test_radar.py`：prompt 上限 44 而且時限照每次半分鐘同比例（只加次數不加時限就紅）、法說四題中日文與三分之一中文的句子在、例句本身過得了機械判、批次只在中文層名和層名不同時帶 `name_zh` 而且進得了 prompt、收據每個搜尋字記語言（中、日、韓、其他與夾中文公司名的英文）且短版 ② 小字與心跳同一句、舊收據兩處都照舊；既有的 argv、能力檢查、時限加總（`test_the_radar_fits_the_daily_time_limit`）照過 |
| **5 端到端 smoke** | 2026-12-12 晚：真資料 `prepare`（today 設 12-13）到暫存目錄（不叫模型、真帳沒動）：輪替 13 層裡 8 層帶 `name_zh`，PCB 設備那 5 層（AOI、壓合機、LDI、機械鑽孔、電鍍線）`config/node_labels_zh.json` 沒有中文標籤——prompt 仍讓模型自己寫中文搜尋字，標籤要不要補是字彙（L2）、另記；拿 12-12 真收據的 36 個搜尋字回算語言＝中文 6、日文 0、其他 30（與基準一致）。⚠ **L13 真驗收等 12-13 05:1x 真排程**，落地隔天先看 ①c 的秒數與有沒有 `unsent`（plan §1 9D.6 L11-6 第④問：最先壞的是時限）；之後連續 7 天看收據：法說四題每題至少一次中文或日文、每天中文個數（基準 4–9／36，只印） |

#### 缺層閉環怎麼跑（2026-12-12：Phase 9D Step 9D.5）

門檻住 `config/missing_layer_threshold.json`（讀不到或型別錯＝整段跳過、什麼都不鑄，fail closed）。
**每天 ⑩ `todo sync` 的最後一步自己跑**（只對預設那一份待辦池），你不用叫它；要看它今天會做什麼，跑唯讀預覽：

```powershell
& '.venv\Scripts\python.exe' -m engine_b.missing_layers gate                 # 每一層過不過門檻、憑哪幾家
& '.venv\Scripts\python.exe' -m engine_b.decompose_proposals layers           # 預覽：會鑄號／已開著／上限滿／沒過／drop→不拆／不養（不寫任何檔）
& '.venv\Scripts\python.exe' -m engine_b.missing_layers split --name <層名> --lead <lead_id> --why "使用者 go 拆層提案 [N]"   # 研究 session 登記研究題之後記「拆」
& '.venv\Scripts\python.exe' -m engine_b.todo resolve <N> --verb go --receipt "authority:missing_layer_split;ref:<lead_id>"
```

- **過門檻**＝點名同一層的線索來自不同來源至少 2 家（X 帳號照 handle、一手照來源字串、其餘照網址網域；同一網址只算一次；
  `decompose:`／`directed:` 這種自家來源不算），或一則買方資本承諾的一手（MOPS 取得機器設備；處分、有價證券、股權不算）。
  過了才鑄 `manual` pq2「拆層提案」，**拆層提案與 decompose 提案共用同時最多 2 題**；沒過的只計數（每日頁「沒過門檻 N 層」）。
- `go`＝研究 session 照 `skills/system-decompose` Step 5 登記一題研究進 pq1、再記「拆」、最後帶收據 resolve（批次 `go` 沒有收據會被拒，
  這是刻意的）；**go 不含入圖、不含 onboard**。`drop`＝下一次 sync 自己記「不拆」，之後要有 drop 之後才出現的新線索點名同一層才會再鑄。
- sync 那一行讀法：`缺層閉環：鑄號 …｜已開著 …｜過門檻但上限滿 …｜沒過門檻 N 層｜drop→不拆 …｜go 了帳上還沒記拆 …｜不養 …`。
  「go 了帳上還沒記拆」＝你 go 了、研究 session 還沒登記（不會重鑄）；「開著但帳上已決定」＝研究 session 記了拆、編號還沒帶收據 resolve——
  程式不替你 resolve，照上面最後一條補。
- **不養**＝記過「拆」的層，底下每一題研究都到終局（停放的追源狀態是終局、不是還在等、不是等你給文件、沒有入圖包、沒有排著的研究動作），
  而圖上仍沒有這一層：程式記一次「不養」、之後不再列「已排研究」。之後有新線索點名同一層，照門檻重新來過。

#### Sandbox impact review 五步（2026-12-12：Phase 9D Step 9D.5「缺層閉環」）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | daily ⑩ `python -m engine_b.todo sync` 的 **argv 一個字沒改**、時限 5 分不動、仍是 writes=True。新多的是 sync 的**最後一步**（在 `sync()` 全部做完、存檔之前；9E 正在量的等待比對、#209 回補、到期、預篩順序都在它前面，一步都沒挪）：唯讀線索登記、缺層帳、門檻設定、`graph_walk`／`structure_table`／`node_labels_zh` 三份 state artifact 與讀圖帳；寫入兩處——待辦池（拆層提案，同時最多 2 題、與 decompose 提案共用）與 `library/private/research/missing_layer_decisions.jsonl` 追加「不拆」（來自你的 drop）與「不養」（以前只有互動 session 寫；這兩種是 A3 研究標籤，不是 authority 動作）。**只對預設那一份待辦池**（測試與暫存池整步跳過）；出錯只記一行、不擋 sync 存檔（fail-soft）；真資料 1.8 秒。**不登記任何研究題、不寫線索登記、不碰圖、不叫醒等待**。`materialize --daily`（⑬）與心跳 ③ 多唯讀門檻設定與待辦池的拆層提案。排程 drain 不跑 sync（唯一呼叫者是 `crons/daily_task.py` 的 ⑩） |
| **2 skill／prompt／本檔** | 本節與上一節「缺層閉環怎麼跑」；ARCHITECTURE 缺層一段（門檻、第二條鑄號路、收尾兩件、讀法、查證）；CONCEPTS 門檻與拆層提案、不養；`closed-vocabulary-registry.md` 一列；`skills/research-drain`（停放段＋進攻段：go 了的拆層提案怎麼收）、`skills/lead-intake`、`skills/system-decompose`（只養薄層）。不動排程 prompt |
| **3 最窄 rule** | 不新增 `.codex/rules`、不改 `.claude/settings*.json`、不加任何放行：新的一步跑在已放行的 `python -m engine_b.todo sync` 裡；Windows 工作不用重登 |
| **4 permission contract test** | `tests/test_missing_layer_loop_9d5.py`（門檻：兩家、同一家、同一網址、自家來源、買方資本承諾含「處分」在設定放鬆時照擋、設定讀不到 fail closed；鑄號一次與提示內容、重跑不重鑄、線索登記逐位元不變；上限滿、沒過、圖上已有、圖快照讀不到；drop→不拆不重生、drop 之後的新線索才重鑄、撤回後的第二道防線；go 了沒記拆不重鑄、記了拆才算、先記拆後 resolve 照算並印「開著但帳上已決定」；不養六種不該收的情形、收一次且不灌已排研究、等待到期才收、重問；預覽不寫檔；帳讀不懂或線索登記空就跳過；**sync 呼叫順序 retire→reconcile→collect→sync→缺層閉環→save，只對預設池**、閉環出錯 sync 照存；每日頁、短版、`awaiting_split`）、`tests/test_daily_page_layers_9c5.py`（改斷言：門檻說明、不拆帶 decision、兩家才進名單）。變異 28 條全紅；R2 條件修正後加：不拆記在 drop 的那一刻（drop 之後、下一次 sync 之前首見的線索照樣重問）、停放而追源狀態不是終局不收、入圖的層不算負擔、X 帳號寫法與 `x.com/i/status`——再加 5 條、共 33 條全紅（plan §0.6 第 16 條） |
| **5 端到端 smoke** | 2026-12-12 晚，真資料的暫存副本回放 30 層：過門檻 4 層（AI 晶片最終測試、BBU／CBU、IC 載板設備、MLCC）都已排研究或已說不拆，鑄號 0；唯一等你說的那一層（載板自動化搬運）沒過門檻；不養 2 層（PCB 真空塞孔樹脂、microLED 光互連）；CPO 耦合有入圖包照留；重跑冪等。假設撤回那 4 層再回放：鑄 2 題、另 2 層上限滿、提示讀得懂、重跑「已開著」。真資料唯讀預覽與回放一致、真帳沒動；每日頁重物化＋重啟 8790、dump-dom 無 undefined／NaN。⚠ **L13 真驗收等 12-13 05:1x 真排程**：⑩ 那一行印「不養 2 層」、缺層帳多 2 列、沒有鑄號、每日頁變「已排研究 15 層」「不拆 12、不養 2」 |

#### 發現地圖怎麼讀（2026-12-12：Phase 9D Step 9D.2／9D.3）

每天 daily ⑬ 物化一次（`discovery_map` artifact），APP 成績單最下面「誰在指路」與心跳段 5 那一行都只照抄它；你不用叫它。
要在 session 裡現算（唯讀、零網路、不讀價格、不寫任何 registry；真資料約 35 秒）：

```powershell
& '.venv\Scripts\python.exe' -m engine_b.discovery_map line                    # 心跳段 5 那一行（幾人、指過幾層、圖上沒有幾層、開獎各幾則）
& '.venv\Scripts\python.exe' -m engine_b.discovery_map show --person <handle>  # 一個人：貼文數、開獎、早於一手、Path Finder K／N、他指過的層（新到舊）
& '.venv\Scripts\python.exe' -m engine_b.discovery_map build [--out <json>]    # 整份地圖（JSON）
& '.venv\Scripts\python.exe' -m webapp materialize --discovery-map             # 重物化進 APP（之後照「有改動就重啟 8790」）
```

- 讀法：人照代號、層照第一次指到新到舊——**不是名次**；證實不到 5 則，比例與中位數印「樣本不足」。「早於一手」兩邊日期缺一就是未知、照數，
  模型說的日期另列（不算已知）。開獎五值與 Path Finder 的定義住 CONCEPTS。
- 心跳段 5 同一行的**兩個到期提醒**（要不要另開主張帳；站隊與溫度計）的日期與門檻住 `config/daily_routine.json` 的 `discovery_map`；
  你答了，在那一題的 `answered` 填日期就不再印。設定讀不到，心跳說設定讀不到、不猜。

#### 找帳號怎麼跑（2026-12-12：Phase 9D Step 9D.4；付費上限 [1045]）

上限與開關住 `crons/harvest_config.json` 的 `x_scout`（缺鍵、型別錯一律 fail closed）。**2026-12-13 起 `enabled=true`**：使用者選了五個影子帳號
（下午 `qq_timmy`、`latent_value7`、`outerninth`；晚上讀完缺口字的結果後加 `bluejay87476298`、`leoskie_l`——只改設定裡的名單，命令、主機、憑證、寫入路徑都沒變；
一週最壞 2.5 美元、五個週一 12.5 美元仍在每月 15 美元內），每週一 daily 的 ①a 抓它們的新貼文、記每月那一桶；要停＝把 `enabled` 改回 false（那一步只印原因、不送請求）。
**單價 2026-12-13 用餘額電表核過**（`unit_prices_verified=true`；之後改任何一個單價先改回 false 再重核——沒核過時會花錢的子命令要帶 `--confirm-unverified-prices` 才送）。

```powershell
& '.venv\Scripts\python.exe' -m engine_b.source_scout meter                         # X API 餘額與近 14 天用量（唯讀、不花錢、不記帳）
& '.venv\Scripts\python.exe' -m engine_b.source_scout spend                         # 兩桶已花／上限（＝心跳段 1 那一行）
& '.venv\Scripts\python.exe' -m engine_b.source_scout backfill --dry-run [--limit N] # 只列會搜的事件與搜尋字，不送
& '.venv\Scripts\python.exe' -m engine_b.source_scout backfill --limit N            # 倒著找（記一次性那一桶）
& '.venv\Scripts\python.exe' -m engine_b.source_scout backfill --plan <清單.json> [--dry-run]  # 只搜清單上的事件、照它的順序與搜尋字
& '.venv\Scripts\python.exe' -m engine_b.source_scout gap [--dry-run]               # 從缺口找（gap_queries 18 組；記每月那一桶；12-13 全部跑完）
& '.venv\Scripts\python.exe' -m engine_b.source_scout trail <handle> [--max N]      # 順藤摸瓜
& '.venv\Scripts\python.exe' -m engine_b.source_scout nominate                      # 提名單；--mark <candidate_id> yes|partial|no --by <誰>（判讀只在互動 session）
& '.venv\Scripts\python.exe' -m engine_b.source_scout nominate --unlanded           # 判成「是」還沒有去向的候選（唯讀）
& '.venv\Scripts\python.exe' -m engine_b.cli find "<公司名>" "<產品或型號>"            # 對庫：線索帳關鍵字查詢（唯讀；每個字都出現才算，0 則不等於庫裡沒有）
& '.venv\Scripts\python.exe' -m engine_b.source_scout nominate --land <candidate_id> lead <lead_id>      # 去向：登記成線索了
& '.venv\Scripts\python.exe' -m engine_b.source_scout nominate --land <candidate_id> have "<哪一筆或怎麼查到的>"   # 去向：線索庫裡已經有
& '.venv\Scripts\python.exe' -m engine_b.source_scout nominate --land <candidate_id> skip "<一句理由>"   # 去向：不追
```

- **判成「是」的每一則都要有去向（2026-12-13；使用者：「我在意的是flow 不漏」）**：從缺口找與順藤摸瓜判成「是」的貼文，三選一——
  登記成線索（`lead`＋lead id）、線索庫裡已經有（`have`＋哪一筆）、不追（`skip`＋一句理由）；每一種都要帶依據，沒有依據的「不追」拒收。
  倒著找的「是」不用記（它對的是已經在帳上的事件）。**還沒有去向的則數是待做清單的一格**（短版 ⑤「找帳號的貼文還沒有去向」；
  2026-12-14 使用者「go A」，前一晚印在心跳那一行尾巴與短版 ④ 的那兩處同日拿掉）：**研究的一輪清它**——排程那一輪與你貼的 `/research-drain` 都做，
  步驟住 `skills/research-drain` 段「找帳號的貼文」（列出 → 對庫 → 三選一）。
  **排程那一輪在找帳號只做得了這件事**：寫入身分不是互動 session 時，`backfill`／`gap`／`trail` 與 `nominate --mark` 被程式拒絕
  （exit 2；不送、不佔位、不記帳、不寫）——只有 daily ①a 的 `weekly` 照送。排程那一輪記的去向，帳上的 `by` 是 `scheduled_drain`。
  **登記成線索不用鑄 pq2 編號**——那只是排研究（來源寫 `directed:scout_gap`、網址用那則貼文、發布日用貼文的日子、`--classified-by interactive:directed`，
  標題寫要回哪份一手核）；要你 `go` 的是後面的入圖包與拆層提案。`directed:` 是自家來源：不算缺層門檻的「不同來源」，也不會被發現地圖當成正式帳號；
  季檢時這種線索算指路那個帳號的，不算我們自己先有。去向帳 `landings.jsonl` 只追加；判讀後來改成不是「是」的不再欠去向。

- **錢夠不夠先看 `meter`**（2026-12-13 使用者：「其實我不知道我的X API還有多少錢」）：X API 是預付餘額，**每日抓取和找帳號扣的是同一筆**；
  我們自己的兩桶上限（`spend`）只管找帳號花了多少，不知道帳戶裡還剩多少。`meter` 印餘額、近 14 天每天讀了幾個資源、照日均粗估還能撐幾天（不到 14 天加一句「該儲值了」）。
  儲值只有使用者能做（X 開發者後台）。餘額歸零之後每日抓取那一步預期會被 API 拒絕、當天沒有 X 線索（還沒實際發生過，回什麼代碼沒驗）。
- **單價怎麼核的**（12-13，事件 `watch:ew_1756_2026-10-29`、每一步前後各讀一次餘額）：全歷史計數 90 天窗＝3 次請求，餘額 2.42 → 2.39（每次請求 0.01；
  隔幾分鐘同一串字再數一次照收，計數不去重）；讀 7 則不帶作者 2.39 → 2.36（餘額只顯示到分：7 × 0.005＝0.035）；同一串字再讀一次、帶 5 位作者，連同計數 3 次 2.36 → 2.28
  （0.03＋5 × 0.01，**同一個 UTC 日重讀的那 7 則沒有再收**——用量電表那一天只多 7、不是 14；用量只數貼文、不數作者）。讀一則 0.005 另有 11-25 的讀數佐證（42 則＋20 位作者差 0.41）。
  帳上記 0.18、電表實扣 0.14——差的是重讀那 7 則（帳照回傳數算、不認去重，只會多記）。
- **搜尋回的比要的少**：同一次探針計數 1,081 則，照相關度要 10 則只回 7 則。「讀到幾則」不是「有幾則」；有幾則看計數那一列。
- **清單（`--plan`）**：JSON list，每列 `{"event_id", "query"（省略＝照機械的）, "note"}`。機械產生的字（層的英文節點名＋公司寫法）多半太寬或沒有人照打，
  9D.10 起由互動 session 讀過那件事再寫字；換過的字在 `runs.jsonl` 那一列多一格 `query_mechanical` 記原本那一串。清單上有而事件表沒有的印 `plan_event_unknown`。
- **憑證讀不到＝不送、不記帳**（印「憑證讀不到」）：真的傳輸層第一次被拿的時候把 repo 的 `.env` 載進行程環境（與 harvest 同一個做法，已在環境裡的不覆蓋）。
  12-13 之前沒有這一步：環境裡沒有 token 時第一次呼叫先佔位、送出才發現沒有憑證——整個命令失敗，還照最壞記了一筆沒發生的花費。

- 帳都在 `library/private/source_scout/`：`runs.jsonl`（每一次呼叫兩列、同一個 `call_id`：送之前 `reserved` 照最壞佔位，送完 `ok` 記實際／`error` 照最壞；
  欄位有端點、查詢字原文與雜湊、回幾個、花費、哪一桶；被擋記 `budget_exhausted`）、`candidates.jsonl`（命中；同一個 `candidate_id` 只寫一次）、
  `judgments.jsonl`（判讀，追加）、`landings.jsonl`（判成「是」的去向，追加）、`shadow_posts.jsonl`（影子試用的貼文）、`state.json`（user id 快取、since_id、影子翻頁斷點、上次每週那一步）、
  `.runs.lock`（帳鎖，只存在幾毫秒）。
- **到上限＝停下等你**：心跳段 1 印「⚠ …已達上限、停下等你」。一次性那一桶從頭累計、不會自己歸零；每月那一桶照 UTC 月份。要加錢＝改上限＝新的付費核准（鑄 `manual` pq2 編號記稽核）。
  這個燈只看**現在還記這一桶的路**最後一次有沒有被擋：一條路改記別桶之後，它在舊桶留下的那一列不再讓燈亮（12-13 從缺口找在一次性那一桶被擋、之後改記每月——不這樣那個燈會永遠亮著）。
- **哪條路記哪一桶（2026-12-13 起）**：一次性＝倒著找回推、順藤摸瓜；每月＝每週影子試用、從缺口找。每一列在寫入時記下自己的桶，改對照表不會回頭搬舊帳
  （前 6 組缺口字的 1.41 美元留在一次性那一桶）。**每週那一步只抓影子帳號**——不搜尋、不計數、不讀線索與等待；倒著找要跑就手動 `backfill --plan`。
- **心跳印「N 次送出後沒記到結果（照最壞記帳）」**＝送出後行程被砍，佔位照最壞算進已花（寧可多記）。不用修；要對帳就拿 `call_id` 對電表。
- **心跳印「⚠ 帳有 N 行讀不懂（讀懂之前不送）」**＝上限算不準，一個請求都不送（每週那一步印「⚠ 花費帳有讀不懂的行、停下等你」、exit 0）。
  修法：打開 `runs.jsonl` 找那幾行（通常是寫到一半被砍的最後一行）；**只准把它改成合法的一列、照最壞花費記**，不准刪掉花過的錢。
- 「花費帳被另一個行程鎖著」＝兩個行程同時要記帳，後來的那一個不送；鎖檔超過 60 秒算持有的行程死了、自動拿掉。
- 同一件事（查詢字 × 時間窗）計數 0（而且沒有翻頁截斷）或讀過一頁就不再送；要重搜得換查詢字。缺口那一條的窗口取整天，同一天重跑不再付錢。
- 影子試用帳號寫進 `shadow_accounts`、`enabled` 改 true 的那一刻起，每週那一步（`weekly_weekday`，ISO 星期）開始記每月那一桶。
  各帳首輪最多 5 頁，餘額每戶輪借 1 頁，整週不超過帳號數乘 5 與 25 的較小值。讀頁先預扣，失敗或中斷也用掉該次輪次，月費仍依花費帳及設定。只在成功讀完後推進 `since_id`，換週先續讀，翻完有剩頁再查新。`python -m engine_b.source_scout spend` 會顯示尚未查新與未翻完戶數，兩者可能重疊。查新不代表已進研究。
- **第一輪跑完的狀態（2026-12-13）**：一次性那一桶帳記 9.81／10、**已到上限**——倒著找回推與順藤摸瓜現在都會被擋（印「one_time 那一桶已花…> 上限」），要再跑得由使用者加上限。
  `gap_queries` 的 18 組全部跑完：前 6 組記一次性那一桶，使用者選 A 之後剩下 12 組記每月那一桶（2.74 美元）。
  每週那一步不跑缺口字。判讀怎麼判、三條路的問句各是什麼：`docs/reports/2026-12-13-phase9d-discovery-first-read.md` §2。
- **`nominate` 的「其餘」那一行只點名有 yes 的帳號**，yes 0 的印個數（「另有 N 個帳號 yes 0」）。大量判讀時 `--mark` 一次一則太慢：
  互動 session 寫一支暫存腳本迴圈呼叫模組的 `mark()`（同一個寫入端：不認識的 `candidate_id` 與字彙外的判讀照樣拒收），不自己拼列；判讀帳只追加、最新一筆為準（改判＝再記一筆）。
- **讀這裡的 JSONL 只照 `\n` 切行**（別用 `splitlines()`）：貼文原文會帶 U+2028、U+2029、U+0085，`splitlines()` 會把那一列從中間切開、變成「讀不懂的行」
  （12-13 回推 537 筆裡撞到 1 筆；模組自己的讀法已改，另寫腳本讀帳時照做）。

#### Sandbox impact review 五步（2026-12-12：Phase 9D Step 9D.4「找帳號的機制」）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | daily **新命令字首一個**：①a `python -m engine_b.source_scout weekly`（排在 ① harvest 之後、①b 雷達之前；零 LLM、`kind=command`、timeout 10 分、不是 essential；宣告 `writes=True`——別的 writer 持鎖時整步跳過：兩個行程同時記同一本花費帳，上限檢查會各自放行）。**預設關著**：`enabled=false` 只印一行原因、exit 0，不拿傳輸層、不連網、不建目錄。開了以後：連外主機只有 `api.x.com`（harvest 本來就在用的那一台）；憑證同一個環境變數 `X_BEARER_TOKEN`（只經 `fetchers.x_api.bearer_token()`，本模組碰不到 token；錯誤訊息只有 `http_<code>`／`transport_error:<型別>`）；UA `research-reader/1.0`（不帶專案名；harvest 的 UA 一個字沒改）；寫入只在 `library/private/source_scout/`（derived，不是 authority）；**不呼叫 lead registry 與等待 registry 的任何寫入端**。`scripts/backup_private.py` 的排除清單（models、lead_media、backups、backups_verify_tmp、gdrive_oauth）不含它——備份涵蓋，不改備份程式。⑬ 發現地圖多唯讀兩樣：`library/private/research_actions/` 的入圖包文件清單（一手日期多一條路；真資料 35.5 秒，原 36 秒）與 `shadow_posts.jsonl`（還沒有）。⑱ 心跳段 1 多一行（零網路，只讀上面那個資料夾與 `x_scout` 設定）。各步時限加總 457／480 分（含雷達設定那一步；必要步驟保留 23 分） |
| **2 skill／prompt／本檔** | 本節與上一節「找帳號怎麼跑」；ARCHITECTURE 每日分層表多一列「找帳號」、心跳段 1 一句；CONCEPTS 找帳號／倒著找／影子試用／提名單；發現地圖模組說明的一手日期那一句。不動排程 prompt、不動任何 9E 正在量的步驟 |
| **3 最窄 rule** | 不新增 `.codex/rules`、不改 `.claude/settings*.json`、不加任何放行：新步驟用 daily 本來的 venv python 跑模組；Windows 工作不用重登（`scripts/register_daily_task.py` dry-run：差異無——它只管時間與時限） |
| **4 permission contract test** | `tests/test_source_scout.py`（假的傳輸層、不呼叫真的 API：設定 fail closed 九種、兩桶各自擋、上個月與另一桶不擋、出錯照最壞記、單價沒核不送、錯誤訊息不帶 token 與查詢字、事件與跳過原因、查詢字與時間窗、計數 0 記一列且不重付、命中早幾天與現有帳號、信箱與禁字不送、乾跑不送不建檔、缺口只標不濾、順藤摸瓜最壞 3n、每週那一步三種關法都不送、**影子貼文碰不到 registry 寫入端（哨兵＋檔案逐位元相同）**、模組 import 清單、只倒著找沒看過的、提名單字母序／沒分數／沒判讀不計、判讀追加、心跳那一行、CLI 關著零網路、發現地圖影子區分開；R2 條件修正後加：先佔位再送、有結果不重算、佔位沒結果照最壞算且擋下一次、任何例外（含 Ctrl-C）照最壞記、
帳讀不懂一個都不送、帳鎖被拿著不送與舊鎖自動清、影子翻頁截斷不推進 since_id 且從斷點接、斷點作廢就清、計數截斷的 0 照樣讀一頁、
缺口窗口整天且同一天重跑不付錢、候選同一筆只寫一次、提名單件數不單調仍字母序與去重與判過沒帳號計數、心跳上個月被擋不亮與沒結果計數；
窄範圍覆核後加：影子重翻不重寫、Windows 鎖檔 PermissionError 照等、記結果失敗不蓋掉結果）、
`tests/test_discovery_map.py`（入圖包文件同一天才用；日期從包裡來時文件欄指包裡那一份）、`tests/test_daily_task.py`（①a 的 argv 逐字、續期失敗那條多數一個寫入步驟）、`tests/test_x_harvest.py`（假 `_get` 收 `user_agent`）、`tests/test_webapp_request_path.py`。變異 15 條全紅（超過上限照送、影子寫進 registry 兩種寫法、`enabled=false` 照送、錯誤訊息帶 token、提名單照件數排、乾跑照送、單價沒核照送兩處、出錯記 0 元、一手日期讀不到靜默丟兩處、入圖包日期不一也挑一個、括號長名字整串當片語、沒判讀也計數；影子那兩條只寫測試暫存目錄——第一版會碰真的 lead registry，被分類器擋下，改了才跑）；R2 條件修正後再加 23 條、窄範圍覆核後再加 3 條，共 42 條全紅（見 plan §0.6 第 13、14 條） |
| **5 端到端 smoke** | 2026-12-12 晚真資料、**一毛沒花**：`spend` 印「本月 $0.00／15｜一次性回推 $0.00／10｜影子試用 0 個帳號｜上次每週那一步 還沒跑過（每週那一步關著）｜單價還沒用電表核過」；`weekly` 印「關著（x_scout.enabled=false）——沒有送任何請求」exit 0；`backfill --dry-run` 列 285 件事件與搜尋字、`library/private/source_scout/` 沒有被建出來（跳過：入圖包日期不一 90、讀不到 8、入圖線索對不到層 41、等待對不到層 11、等待讀不到日期 19）。發現地圖重物化：早於一手已知 89→112 則（aleabitoreddit 36→49、carrioresearch 49→58、jukan05 3→4）。⚠ **L13 真驗收等 12-13 05:1x 真排程**：①a 那一步 ok、印「關著」那一行、0 秒級；心跳段 1 多那一行 |

#### Sandbox impact review 五步（2026-12-13：Phase 9D Step 9D.10 第 1 點「電表、憑證、清單」）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | **daily 的命令字串一個字沒改、沒有新增連網主機、`enabled` 仍是 false（①a 照舊只印「關著」、不拿傳輸層）。** 改的是 ①a 開了以後才走得到的那一段：真的傳輸層第一次被拿時把 repo 的 `.env` 載進行程環境（`override=False`；harvest ① 本來就這樣讀同一個檔、同一個變數）；佔位之前多問一次「憑證在不在」，不在就丟 `CredentialMissing`（每週那一步印「⚠ 憑證讀不到、停下等你」、exit 0、不記帳、不記今天跑過）。`unit_prices_verified` 改 true 只拿掉「單價沒核不送」那一道，`enabled`、兩桶上限、帳鎖、佔位照舊。互動 session 多兩樣：`meter`（兩個唯讀端點 `GET /2/usage/credits`、`/2/usage/tweets`，同一台 `api.x.com`、UA `research-reader/1.0`、不寫任何檔）與 `backfill --plan`（讀一份本機 JSON；清單的字照樣過信箱與禁字那一關） |
| **2 skill／prompt／本檔** | 本節與「找帳號怎麼跑」（錢夠不夠先看 `meter`、單價怎麼核的、清單、憑證）；模組說明第 5 點；`harvest_config.json` 的 `_doc`。不動排程 prompt、不動任何 9E 正在量的步驟 |
| **3 最窄 rule** | 不新增 `.codex/rules`、不改 `.claude/settings*.json`、不加任何放行；Windows 工作不用重登 |
| **4 permission contract test** | `tests/test_source_scout.py` 多 7 條：憑證不在不佔位不送（含每週那一步）、`.env` 載入且不覆蓋環境、清單的順序與 `query_mechanical` 與查不到的事件計數、清單形狀、電表三行與提醒門檻、CLI 讀電表不記帳不建資料夾、兩個用量端點的形狀與 UA。變異 11 條全紅（憑證不在照樣佔位、不載 `.env`、`.env` 蓋掉環境、清單順序不照、查不到的靜默丟、不記原本那一串、清單的字不過禁字那一關、讀電表建資料夾、不提醒、電表帶專案名的 UA、餘額形狀不對照回）。真設定那一條改成斷言「關著、單價已核、三個單價就是核過的那三個數」 |
| **5 端到端 smoke** | 12-13 真資料：`meter` 連讀三次餘額不變（讀電表不花錢）；探針三步每步前後讀餘額（讀數見上一節），帳記 0.18、電表實扣 0.14；`backfill --plan … --dry-run` 34 件全部對得到事件；`weekly` 照舊印「關著」。①a 開了以後的真排程核對留到使用者選了影子帳號、`enabled` 改 true 的隔天（L13） |

#### Sandbox impact review 五步（2026-12-13 晚：Phase 9D Step 9D.10 第 6 點續「每週那一步不再倒著找、從缺口找改記每月那一桶、心跳的燈」）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | **無人值守的可執行面變小。** daily 的命令字串一個字沒改（①a 還是 `python -m engine_b.source_scout weekly`）；`weekly()` 拿掉「對上次之後新證實的事件倒著找」那一段——從此 ①a 走到的端點只剩查帳號 id 與讀它的貼文，**不再呼叫全歷史搜尋與計數、不再讀線索與等待 registry、不再寫候選帳**，一週最壞花費從「影子 1.5 美元＋每件新事件 0.33」變成只有影子 1.5 美元。`state.json` 不再寫 `weekly_seen_events`（舊檔有這個鍵也沒人讀）。從缺口找改記每月那一桶：`gap` 只有互動 session 下命令才送、①a 不讀 `gap_queries`，所以無人值守不受影響；每月上限 15 美元沒動，兩條路合起來照樣被它擋。心跳那一行的「已達上限」燈少亮一種情況（一條路改記別桶後留在舊桶的那一列）；沒記是哪條路的舊列照亮。沒有新增連網主機、憑證、寫入路徑 |
| **2 skill／prompt／本檔** | 本節；「找帳號怎麼跑」那一節（哪條路記哪一桶、第一輪跑完的狀態、`state.json` 的欄位）；`harvest_config.json` 的 `_doc`；ARCHITECTURE 找帳號那一列與心跳段 1。不動排程 prompt、不動任何 9E 正在量的步驟 |
| **3 最窄 rule** | 不新增 `.codex/rules`、不改 `.claude/settings*.json`、不加任何放行；Windows 工作不用重登 |
| **4 permission contract test** | `tests/test_source_scout.py`：原「只倒著找沒看過的」那一條改成「每週那一步只抓影子帳號——讀線索與等待的入口一被叫就炸、送出的只有兩種呼叫、帳上只有兩種端點、不建候選帳；沒有影子帳號時一個請求都不送」；缺口那一條多斷言「全記每月那一桶」；心跳那一條多三句（改記別桶的舊列不亮、還記這一桶的路被擋照亮、兩桶都擋就兩個都印）。9D.4 原有的不動：影子貼文碰不到 registry 寫入端、上限 fail closed、憑證不在不送、帳讀不懂不送 |
| **5 端到端 smoke** | 12-13 晚真資料：`spend` 由「⚠ …已達上限、停下等你（一次性）」變成沒有 ⚠ 的那一行；`gap --dry-run` 列 12 組、已搜過的 6 組由帳去重；`gap` 真的送：12 組、188 則、帳記每月那一桶 2.74 美元、一次性那一桶仍是 9.81。⚠ **L13 真驗收併入 12-14 05:1x 真排程**：①a 五個帳號各一行（同日晚上使用者加了兩個）、**沒有「倒著找（…）」那一行**、帳上當天的列只有 `user_lookup` 與 `user_posts` 兩種端點、心跳那一行沒有 ⚠ |

#### Sandbox impact review 五步（2026-12-13 深夜：Phase 9D Step 9D.10 第 6 點續「判成『是』的要有去向、心跳與短版各多一截」）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | **無人值守多的只有讀三份私有帳、多印一截字。** daily 的命令字串一個字沒改。心跳段 1 找帳號那一行（`heartbeat_line`）尾巴多「判成『是』還沒有去向 N 則」（0 則不加）；每日短版 ④（`crons/daily_brief.py` 的狀態塊）多一行、0 則不印。兩處都只讀 `library/private/source_scout/` 的 `candidates.jsonl`、`judgments.jsonl`、`landings.jsonl`——零網路、不寫任何檔、不讀線索與等待 registry。心跳那一行原本就包在 try 裡（組不出來印「這一行組不出來」）、短版那一行走既有的 `line()`（讀不到印「讀不到」），都不帶走別的行。**記去向（`nominate --land`）只有互動 session 下命令才寫**，寫的是私有區新的 `landings.jsonl`（只追加）。沒有新增連網主機、憑證；備份照舊涵蓋整個 `library/private/source_scout/` |
| **2 skill／prompt／本檔** | 本節；「找帳號怎麼跑」那一節（三個新命令、去向的規則、登記成線索的寫法、帳的清單）；ARCHITECTURE 心跳段 1 與找帳號那一列；CONCEPTS「去向」。不動排程 prompt、不動 `skills/research-drain`、不動任何 9E 正在量的步驟——清掉還沒有去向的那幾則現在是互動 session 的事，不是排程那一輪的 |
| **3 最窄 rule** | 不新增 `.codex/rules`、不改 `.claude/settings*.json`、不加任何放行；Windows 工作不用重登 |
| **4 permission contract test** | `tests/test_source_scout.py` 多三條：「是」沒有去向照數印（部分與倒著找的不算；記了去向或改判就不再欠；0 則短版不印）、五種會把丟掉藏起來的寫法全部拒收而且不建去向帳（字彙外、沒有依據的不追、lead 不帶 lead id、沒有這一筆、沒判成是）、去向帳讀不懂時說讀不懂不印成 0 |
| **5 端到端 smoke** | 12-13 深夜真資料：判成「是」而要記去向的 112 則（缺口 111、順藤摸瓜 1）；對過庫的 40 件記了 46 則（登記成線索 20、庫裡已有 26），`spend` 尾巴印「判成『是』還沒有去向 66 則」、`nominate --unlanded` 列同一個數。⚠ **L13 真驗收併入 12-14 05:1x 真排程**：完整心跳找帳號那一行尾巴有那一截、短版 ④ 有「找帳號：判成『是』還沒有去向」那一行、數字和 `nominate --unlanded` 當下的一樣 |

#### Sandbox impact review 五步（2026-12-14：Phase 9D「去向併進研究的一輪；無人值守的身分在找帳號只做得了記去向」，使用者「go A」）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | **排程那一輪多做一段、少能做三件事。** 多的：待做清單 ⑤ 多一格「找帳號的貼文還沒有去向」（歸一輪；`engine_b/todo_ledger.py` 讀 `source_scout.unlanded`，只讀 `library/private/source_scout/` 三份帳，零網路），排程 drain 照 `skills/research-drain` 段「找帳號的貼文」跑 `nominate --unlanded`（唯讀）、`engine_b.cli find`（**新命令**，唯讀：線索帳關鍵字查詢，不寫任何檔）、`nominate --land`（追加 `landings.jsonl` 一列）、`engine_b.cli register`／`triage`（登記線索——它本來就會，進攻開題走同一條路）。少的：寫入身分（`STOCKBOT_WRITER_OWNER`）不是互動 session 時，`Session.call` 對 `weekly` 以外的路一律拒絕（不拿傳輸層、不佔位、不記帳），`mark` 拒寫——白名單，daily 的 `scheduled`、排程 drain 的 `scheduled_drain`、任何認不得的身分都擋；沒標身分（你自己在終端機跑）與互動身分照舊。**daily ①a 不受影響**（它走的是 `weekly` 那條路）。不新增外部主機、不碰憑證讀法、不寫任何 authority（去向帳與候選帳都是私有區的 derived 檔）；四個 gate 一個沒碰——登記成線索不是入圖 |
| **2 skill／prompt／本檔** | 本節；「找帳號怎麼跑」那一節（命令清單加 `find`、去向那一條改寫）；`skills/research-drain/SKILL.md` 守門段加段「找帳號的貼文」、排程喚醒那一段加一條（差別由六件變七件）——**沒有動判等待段**（9D 不可越線第 1 條）；ARCHITECTURE 心跳段 1 與找帳號那一列；CONCEPTS「去向」與「待做清單的格名」。排程 prompt 一個字沒改（它叫的是整份 skill） |
| **3 最窄 rule** | 不新增 `.codex/rules`、不改 `.claude/settings*.json`、不加任何放行——排程 drain 照舊是 auto 模式同一個分類器；被擋就是不做、寫進收尾（skill 寫明不換入口再試）。Windows 工作不用重登 |
| **4 permission contract test** | `tests/test_source_scout.py` 多三條＋一個 autouse（測試從哪個身分的行程跑起來都一樣）：三條付費的路在三種無人值守身分下各自拒絕、傳輸層零呼叫、花費帳與候選帳都沒建，而每週那一步照送、互動與沒標身分照送；排程身分改判讀被拒（函式與命令列各一次）、記去向照收而且 `by` 被寫成它的身分（`--by interactive` 蓋不掉）、沒有依據照樣拒收；命令列被擋是 exit 2 不是「停下等你」的 exit 0、乾跑照舊。`tests/test_todo_ledger.py` 多兩條＋字彙列舉多 `scout_landing`（新增一種去向狀態沒登記就紅）：計數等於 `unlanded`、最老天數從找到那一刻算、沒換掉讀帳函式時讀的是真的三份帳；帳有壞行是未讀到不是 0、而且留在「這一輪沒清完」裡。`tests/test_engine_b_cli.py` 多一條：`find` 每個字都要中、不分大小寫、0 則照實說、線索帳位元組不變。六個變異（拿掉付費路的鎖、拿掉改判讀的鎖、命令列把拒絕當成停下等你、壞行當成 0、最老天數改拿貼文發布日、`--by` 蓋得掉身分）各自讓對應的那一條紅 |
| **5 端到端 smoke** | 12-14 真環境：以 `STOCKBOT_WRITER_OWNER=scheduled_drain` 跑 `trail qq_timmy --max 1` → exit 2「無人值守的排程不得送 trail 這條付費的路…（沒有送、沒有記帳）」，花費帳仍是 275 列、最後一列是當天早上的每週那一步（另把憑證變數設成空的再跑，就算鎖壞了也送不出去）；同身分 `nominate --mark` → exit 2、`nominate --unlanded` 照列 66 則。待做清單真資料：新的一格 66 則、最老 1 天；開場提示「之後新進 66 件，明早那一輪清」（今早那一輪的收尾紀錄沒有這一格，所以第一天被算成新進）。⚠ **L13 真驗收是 12-15 起的排程那一輪**：短版 ⑤ 有這一格、排程 drain 的收尾結帳裡它有往下降（一輪清不完會印「這一輪沒清完：找帳號的貼文還沒有去向 N（收工時刻到）」——那是照實，不是壞了）、`landings.jsonl` 新列的 `by` 是 `scheduled_drain`、花費帳當天沒有 `weekly` 以外的列。這一格自己就是計數器：沒人接它會每天印在短版，滿 7 天升成警報 |

#### Sandbox impact review（2026-12-13：Phase 9D Step 9D.10 第 2–5 點「回推跑完、讀帳切行、提名單那一行、缺口字」）

**daily 的命令字串一個字沒改、沒有新增連網主機、憑證、寫入路徑；`enabled` 仍是 false、`shadow_accounts` 仍是空的（①a 照舊只印「關著」）。** 改的三樣：
①讀帳只照 `\n` 切行（原本 `splitlines()` 會把帶 U+2028 類字元的那一列切壞）——每週那一步開了以後讀同一本帳，行為只差「原本讀不懂的那種列現在讀得懂」，
花費帳（`runs.jsonl`）裝的是查詢字不是貼文原文，沒有實例受影響；②`nominate` 其餘那一行的排版（只有互動 session 會跑）；③`gap_queries` 由空填成 18 組——
只有互動 session 下 `gap` 才會送，每週那一步不讀它，而且一次性那一桶已到上限、現在下了也會被擋。心跳段 1 那一行從今天起印「⚠ …已達上限、停下等你（一次性）」，到使用者決定之前每天都印。
測試：`tests/test_source_scout.py` 多 2 條（帶分行字元的一列讀回來還是一列且判得到；其餘那一行只點名有 yes 的、yes 0 印個數），真設定那一條改成「18 組、不重複、每組過信箱與禁字那一關」。
端到端：真帳 656 筆候選 `nominate` 印「沒判過的 0 筆」、`spend` 印一次性 9.81／10。

#### Sandbox impact review 五步（2026-12-13：Phase 9D Step 9D.10 第 6 點「每週那一步打開、三個影子帳號」）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | **daily 的命令字串一個字沒改**（①a 還是 `python -m engine_b.source_scout weekly`）；改的是設定：`x_scout.enabled` true、`shadow_accounts` 三個帳號（使用者 12-13：「影子帳號可以」）。從 12-14 起 ①a 每週一真的連 `api.x.com`（harvest 本來就在用的那一台、同一個憑證、UA `research-reader/1.0`）：三個帳號各取 user id（第一次）＋最多 5 頁 × 20 則貼文，寫 `library/private/source_scout/shadow_posts.jsonl`、`state.json`、`runs.jsonl`——**不呼叫 lead registry 與等待 registry 的任何寫入端**（9D.4 的哨兵測試守）。同一步順便對「上次之後新證實的事件」用機械搜尋字倒著找（plan 9D.4 定的；12-14 第一次預覽 0 件）。花費記每月那一桶（上限 15，到了自己停、印「⚠ …停下等你」）；一週最壞：影子 1.5 美元＋每件新事件 0.33。別的 writer 持鎖時整步跳過（照舊）。⑬ 發現地圖多讀一樣：物化時叫 `page_summary`（讀同一個私有資料夾與 `x_scout` 設定、零網路），寫進 artifact 的 `scout` |
| **2 skill／prompt／本檔** | 本節；「找帳號怎麼跑」那一節第一段；`harvest_config.json` 的 `_doc`；ARCHITECTURE 成績單那一節。不動排程 prompt、不動任何 9E 正在量的步驟 |
| **3 最窄 rule** | 不新增 `.codex/rules`、不改 `.claude/settings*.json`、不加任何放行；Windows 工作不用重登 |
| **4 permission contract test** | `tests/test_source_scout.py`：真設定那一條改成斷言「開著、就是這三個帳號、五個週一的最壞花費在每月上限裡」；多一條 `page_summary`（只計數、缺口那條路的 yes 不算早、設定讀不到＝absence）。9D.4 原有的不動：影子貼文碰不到 registry 寫入端、上限 fail closed、憑證不在不送、帳讀不懂不送 |
| **5 端到端 smoke** | 12-13（週日）真資料：`weekly` 印「今天不是設定的那一天（ISO 星期 1）——沒有送任何請求」；`spend` 印「影子試用 3 個帳號｜上次每週那一步 還沒跑過」；發現地圖重物化、APP 重啟，成績單頁印出影子試用那一句。⚠ **L13 真驗收等 12-14 05:1x 真排程**：①a 那一步 ok、三個帳號各一行「影子試用 <帳號>：新貼文 N 則」、每月那一桶 > 0、`shadow_posts.jsonl` 有列、lead registry 列數不因它變 |

#### Sandbox impact review 五步（2026-12-22，10F 交割後合讀與候選帳號試收）

| 核對 | 結果 |
|---|---|
| 1　操作及副作用 | 沿用 Daily 的 SEC 收件及 `source_scout weekly`。收件僅對指定申報保留同期 SEC 索引，重收核對修訂。每週試收開始時先留各戶起點，只用原有費用帳、貼文檔、狀態檔。月限不動，週內可能較早花掉原有額度。 |
| 2　研究交接 | 手動與排程共用研究指示。`drain` 列新件及跨題時遇到 `filing_review` 要回看交割原件、當期及舊題。限本機題文不外送，不改喚醒規則。 |
| 3　權限 | 無新增命令、排程、憑證或放行規則。沿用啟動與每次請求的身分檢查、鎖及預扣。排程研究不得替每週試收寫進度，即使沒有餘額也一樣。 |
| 4　離線回歸 | `python -m pytest -q tests/test_phase10_issuer_review.py tests/test_form4_purchase.py tests/test_source_scout.py`。涵蓋原申報人、交割前後、重收更正、同日重試、跨週續讀、無權限、預扣與中斷。 |
| 5　端到端 | `python -m pytest -q @tests/daily_smoke.txt`。另用 12/22 既收文件與兩週已存頁面在副本重播。自然輪核對同份原件、接到的問題、研究實答與讀者可見變化。每週試收核對帳上預扣及未完提示，不額外發付費請求。 |

#### Sandbox impact review 五步（2026-12-12：Phase 9D Step 9D.3「成績單接上發現地圖、最早提到它的管道、心跳段 5 一行與兩個到期提醒；拆舊帳號計分表殘骸」）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | daily ⑬ 的命令字串**多一個旗標** `--discovery-map`（同一支 `python -m webapp materialize`，前綴不變，接在最後）。它做的事：唯讀線索登記、等待 registry、缺層帳、讀圖與敘事（`engine_b.impact.load_context`）、結構表、本機 Neo4j（「當時圖上有沒有」與 SourceDoc 日期；讀不到照實印 unknown），外加同一個 store 的 `positions` artifact（「最早提到它的管道」小表；讀不到小表整張缺席、地圖照印），寫一個 state artifact `library/private/app/state/discovery_map.json`（derived cache，L10）。**不連外、不取價、沒有任何 authority 寫入**；as-of 視角明確拒絕（INV-6）。真資料實測 36 秒、545 KB（12-12 的 ⑬ 236.6 秒，時限 1,800 秒不動）。⑱ 心跳段 5 多讀這份 artifact 與 `config/daily_routine.json` 新的 `discovery_map` 段（唯讀；段名改「誰在指路」）。request path：成績單多接一份 artifact，只挑欄位（不帶 lead／watch id），不算。拆掉 `engine_b/account_scorecard.py` 與 `tests/test_account_scorecard.py`（9A.3 起不接任何排程；它守的兩組斷言——來源登記字彙、X 每月花費上限——逐條搬到 `tests/test_signal_source_registry.py` 與 `tests/test_x_harvest.py`，斷言不變） |
| **2 skill／prompt／本檔** | 本節；本檔「題材掃描 authority hierarchy」那一句；ARCHITECTURE 心跳段 5、成績單、state kind 清單；CONCEPTS 發現地圖／開獎／Path Finder、主張對帳本改寫、帳號計分表標退役；`skills/daily-brief` Step 7 的 materialize 那一串對齊 ⑬（它少了 9C.4 的 `--buyer-health`，一起補）；`skills/theme-scan` 一句。不動排程 prompt |
| **3 最窄 rule** | 不新增 `.codex/rules`、不改 `.claude/settings*.json`、不加任何放行：新旗標掛在已放行的 `python -m webapp materialize` 底下；Windows 工作不用重登（`scripts/register_daily_task.py` dry-run：差異無——它只管時間與時限） |
| **4 permission contract test** | `tests/test_daily_task.py`（⑬ 的 argv 逐字）、`tests/test_discovery_map_page.py`（物化照抄、追蹤表讀不到只缺小表、as-of 拒絕、旗標與 ⑬；管道家族順序「對不到」第一、`first_seen` 而不是發布日、0 檔也印、加總等於列數、不到 5 檔只印檔數、power-law 與 `power_law_aggregate` 同值；兩個提醒的日期前後、門檻先到、回答過不印、「未分組」不算、artifact 讀不到照印提醒、設定缺段 fail closed；API 不帶 id；前端）、`tests/test_discovery_map.py`（標籤字彙、領域一則線索只算一次、圖上沒有＝缺層＋當時不在圖上）、`tests/test_webapp_request_path.py`（夾具帶這份 artifact，斷網那條斷言成績單讀得到「誰在指路」——9C 結案 R2 F1 的教訓）、`tests/test_codex_daily_permissions.py`、`tests/test_retired_mechanisms_stay_retired.py`。變異 6 條全紅（回答過關不掉、「對不到」排到後面、`known_biases` 漏進小表、心跳不接提醒、API 帶出 id、「圖上沒有」只數缺層） |
| **5 端到端 smoke** | 2026-12-12 晚真資料：`materialize --discovery-map` 36 秒，「發現地圖：5 人｜指過 96 層（圖上沒有 47）｜開獎：證實 94、到期未證實 0、收掉未證實 3、還在等 34」（開獎數的是人 × 層）；小表 paper 168 檔＝對不到 60／X 54（量得到 53）／一手 feed 54，history 22 檔＝對不到 4（不到 5 只印檔數）／X 10／一手 feed 8，其餘家族 0 檔照印；live 一列不分組。心跳那一行**第一天就帶站隊提醒**：被證實的線索滿 10 則的領域有六個（CPO 144、算力 149、記憶體 38、成熟／特殊製程 18、機器人 15、太空太陽能 12；CPO 990 則線索裡 144 則被證實，對得上）——使用者答了在 `answered.stance_review` 填日期就不再印。`webapp status` 列出 `discovery_map`；重啟 8790、health `code.stale=false`、`/api/v1/report-card` 帶 5 人 214 列（人 × 層，含沒掛等待 83）；headless Edge 390 寬全展開：「誰在指路」5 行＋層表、小表兩條線都在，溢出／疊字／橫捲都是 0，沒有 undefined／NaN。⚠ **L13 真驗收等 12-13 05:1x 真排程**：⑬ 秒數、`discovery_map.json` 的 generated_at、短版段 5 那一行 |

#### Sandbox impact review 五步（2026-12-10 晚：Phase 9E Step 9E.1「一輪有終點」——短版 ⑤、開場提示、排程 drain 的紀錄多一段、新命令 `close-round`）

使用者 12-10 選 B：9C 結案（12-11 那一格）前先做 9E.1；今晚做第 1–4、7、8 點，第 5（用詞）、6（心跳多一行流量）、9（補分的身分值）點等 12-11 核完 9C 再做。

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | **daily 每一步的命令字串一個字沒改，沒有新增連網主機。** ①⑱ 心跳（短版 ⑤）：第一行改由 `next_prompt`＋`round_inputs` 導出——多讀 `library/private/heartbeat/` 近 7 天的 `drain_run_*.json`、`drain_trigger_*.json`、`round_close_*.json` 與 `config/daily_routine.json` 的 `drain` 段，全唯讀；逐格只列這一輪剩下的與警報那一格（`todo_ledger.prompt_focus`）；快照少寫兩個側鍵 `todo.progress`／`todo.oldest_days`（只有開場提示讀過，已改）。②**排程 drain**（`crons\scheduled_drain.py run`）收尾、放鎖之前多算一次待做清單（`collect_round_ledger`＝心跳同一支 `collect_ledger`：本機帳與已物化的 artifact，唯讀，約 11 秒；鎖的 TTL＝時限＋15 分），結果多寫進**同一份** `drain_run_<日期>.json`——不多一個檔、不多一個權限。③**SessionStart hook** `crons/phase_status_hint.py`：多當場算一次待做清單與「剩你的」三個數（待辦池、候選板 artifact、看了沒買的帳，唯讀），20 秒時限的 daemon 執行緒、超時改用今天快照並在句尾寫明；實量 12.6 秒。同一支順手修「狀態格裡有 ✅ 就當做完」（9C.7「◐ …核完才 ✅…」讓提示印「進度表讀不到」，L17）。④**新命令** `python -m engine_b.todo_ledger close-round`：只讀帳、只寫 `library/private/heartbeat/round_close_<日期>.json`（derived，不是 authority）；不取寫入鎖、不鑄號、不連外；只給互動 session 在一輪收尾時跑，排程不呼叫它 |
| **2 skill／prompt／本檔** | 本節與上一節。research-drain skill 收尾接 `close-round`、收尾摘要的順序是 9E.3 的事（照 plan；今晚 skill 與排程 drain 的 prompt 都沒改）——在那之前互動輪沒有紀錄，提示照實讀最近一份排程紀錄 |
| **3 最窄 rule** | 不新增 `.codex/rules`、不改 `.claude/settings*.json`、不加放行；`close-round` 在互動 session 照一般權限詢問 |
| **4 permission contract test** | `tests/test_todo_ledger.py`（每格 `owner` 在字彙內、六種句子、三種警報、被動格不動終點、未讀到不是 0、`round_record`／`latest_round`、`close-round` 只寫 heartbeat 底下）、`tests/test_scheduled_drain.py`（`stop_reason` 參數化、`round_fields` 組不出來不寫假的清完、`round_inputs`、跑完那一條帶結帳）、`tests/test_daily_digest.py`（⑤ 只列這一輪剩下的、同一件事只印一次、附註不歸類）、`tests/test_phase_status_hint.py`（數字的來源寫明、✅ 開頭才算做完）；三個模組仍在 request path 禁用清單（`tests/test_webapp_request_path.py` 綠）。變異 11 條全紅（「之後新進」改推 drain、被動格歸一輪、連兩天不叫人、逾時記成出錯、⑤ 列做深格、做深附註、未讀到印兩次、流量逐格列、說過的又列、剩你的一律讀快照、✅ 判法） |
| **5 端到端 smoke** | 12-10 晚在真實工作樹：心跳（不寄、不寫快照）exit 0，⑤ 剩兩行（第一行＋必印小字；改前同一個「未 triage 27」印三次、「做深本週已開 2」被印成「是 0 但沒算完」）；開場提示 12.6 秒、「可開待你選」與心跳同數（改前讀早上快照 3、心跳當場 4）。回放 12-06～12-10（快照＋當時的 drain 紀錄）：12-07 印「排程 drain 今天沒跑（跳過…working tree 不乾淨）」、12-08 多「⚠ 排程那一輪連兩天沒跑完」、其餘三天是舊格式紀錄照實印「這份紀錄沒記沒清完的」＋現值。⚠ **L13 真驗收等 12-11 05:1x 真排程**：`drain_run_2026-12-11.json` 有 `by`／`stopped_why`／`round_left`；短版 ⑤ 第一行是「研究面最新到 12-11 …」或「這一輪沒清完：…」；之後開的第一個 session 提示同一句 |

**12-11 L13 結果：** 四欄都在、短版 ⑤ 第一行與之後第一個 session 的提示同一句「這一輪沒清完：…（原因沒記到）——明早排程自己接」；
`stopped_why` 空——drain 06:57 自己收工、收尾文字寫「時間到」，早於 07:20 收工時刻、`stop_reason` 推不出 → 9E.3 讓排程輪自報原因。

### 短版頂端「今天多了什麼」（Phase 9E Step 9E.2，2026-12-11 起）

排程 drain 那一行下面一行：**入圖包 +N｜敘事換版 N｜等待觸及 N｜候選狀態移動 N**，N 大於 0 的下面小字列是哪幾個；三格全 0 印「今天沒有新增」。
期間＝上一則短版**真的寄出**之後（`brief_send_<日期>.json` 的 `status == "sent"`；今天自己那一則不算、沒寄的往前找；寄送紀錄 12-11 起才有，找不到照實說、取 24 小時）。
敘事換版只數新版引用了上一版沒有的來源的（只補格式或規則的另起一句、不進這一格）；候選狀態移動只數敘事宣告的改判（起始門由不過變過不算）。
research-drain 收尾摘要第一段貼同一支的輸出，不自己數。排程 drain 紀錄另記 `stream_turns`／`tool_calls`（從 stream 數；只記、不印、不擋）。

查證：
```powershell
& '.venv\Scripts\python.exe' -m crons.additions        # 印短版頂端那幾行（只讀帳，約 2 秒）
```

#### Sandbox impact review 五步（2026-12-11：Phase 9E Step 9E.1 第 5、6、9 點＋Step 9E.2）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | **daily 每一步的命令字串一個字沒改，沒有新增連網主機，不寫任何 authority。** ①⑱ 心跳：段 3 多一行「一輪流量」（讀近 7 天的收尾紀錄、lead 帳的分類時刻與轉移紀錄、等待帳的判定時刻，全唯讀）；格名換白話（key 不改、快照鍵不變）。②⑱ 短版頂端多「今天多了什麼」（讀寄送紀錄、待辦池、等待帳、敘事帳；唯讀，約 2 秒）——drain 收尾重組與照寄走同一支 `crons.heartbeat`，命令字串不變。③**排程 drain** 紀錄多兩鍵 `stream_turns`／`tool_calls`（stdout 本來就逐行讀，只多數兩個 id 集合）；排程 drain 讀的 research-drain skill 收尾多跑一條**唯讀**命令 `python -m crons.additions`（不寫檔、不取鎖、不連外）。④`engine_b.cli triage --classified-by` 的封閉字彙多一個值 `interactive:backfill`（同一支命令、同一個寫入面） |
| **2 skill／prompt／本檔** | 本節與上一節；research-drain skill：Step 6 第一段讀 `crons.additions`、收尾段舊判準那一句換成指 `next_prompt`、格名新舊對照（段 `wake_screen_hold`、停放沒交代碰到的等待）；排程 drain 的 prompt 沒改 |
| **3 最窄 rule** | 不新增 `.codex/rules`、不改 `.claude/settings*.json`、不加放行；排程輪照 `auto` 權限模式判（唯讀的 `python -m` 命令） |
| **4 permission contract test** | `tests/test_additions.py`（期間只認真的寄出、今天那一則不算；三格只數期間內；換版只數新來源；改判只數宣告；讀不到印未讀到；頂端不新增 `### `；組不出來不帶走那一則）、`tests/test_todo_ledger.py`（一輪流量的到終局與新進算術、舊紀錄照實說；舊紀錄的舊格名照 key 印現行的）、`tests/test_heartbeat.py`（補分不併進互動起的研究 lead、分類層另列）、`tests/test_engine_b_leads.py`（`interactive:backfill` 收、同義詞拒）、`tests/test_scheduled_drain.py`（回合與工具呼叫照 id 去重、紀錄帶兩鍵）、`tests/test_retired_mechanisms_stay_retired.py`（J 組）。變異：一輪流量 4 條、今天多了什麼 5 條，全紅 |
| **5 端到端 smoke** | 真帳回放（只讀）：12-10 排程那一輪 52 版敘事 → 敘事換版 5（44 檔只補分軌，不算）、候選狀態移動 0；12-10→12-11：入圖包 +1（[1034]）、等待觸及 0（語意 272、叫醒 99 都判無關）。一輪流量 12-10→12-11：分類 160、離開待查 39、語意判 272、叫醒判 99（drain 自報 271／99）。⚠ **L13 真驗收等 12-12 真排程**：短版頂端那一行、`drain_run_2026-12-12.json` 的兩鍵、心跳段 3 那一行有上一輪的逐格數 |

#### Sandbox impact review 五步（2026-12-11：Phase 9E Step 9E.3「research-drain 照終點重整」——排程 drain 的 prompt 多一句、紀錄多一鍵）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | **daily 每一步的命令字串一個字沒改，沒有新增連網主機，不寫任何 authority。** ①**排程 drain 的 prompt**（`crons/scheduled_drain.py::PROMPT`）多一句：最後一行之前單獨一行寫「停下原因：清完｜time｜quota｜error」、不跑 `close-round`——只多一行回覆文字，不多任何命令。②入口解析那一行（`reported_stop`，和 `drain 完成` 同一支 `_marked_line`），紀錄多一鍵 `stop_reported`；`stopped_why` 先採自報、認不得的照記原文不採用。最後一行「drain 完成：…」的格式與解析不變。③排程 drain 讀的 research-drain skill 重排成五段（規則逐條對過，見 `docs/reports/2026-12-11-phase9e-research-drain-rule-map.md`）；它多叫排程輪做的只有守門段開頭的補分——`python -m engine_b.cli triage … --classified-by interactive:backfill`，和排程輪既有的 `engine_b.cli triage`（12-11 那一輪 06:01–06:58 照用了 15 次 `go`，查證：讀 `engine_b` leads 帳裡那段時間的 triage 紀錄）**同一支命令、同一個寫入面**，只是封閉字彙的另一個值（9E.1 已加） |
| **2 skill／prompt／本檔** | `skills/research-drain/SKILL.md`（五段＋`HISTORY.md`）、`skills/daily-brief/SKILL.md`（頂端與 ⑤ 第一行的來源一段）、`CONCEPTS.md`「一輪的終點」補結帳與守門／進攻、本節與「一輪有終點」那一節的程式框；排程 drain 的 prompt 如上 |
| **3 最窄 rule** | 不新增 `.codex/rules`、不改 `.claude/settings*.json`、不加放行；排程輪照 `auto` 權限模式判。補分那一行若在排程輪被擋＝權限缺口，skill 規定停下回報、照本節補最窄的一條，不寫成沒做完 |
| **4 permission contract test** | `tests/test_scheduled_drain.py`（自報那一行七種寫法、自報優先於推、失敗與逾時不看自報、跑完記 `stop_reported` 並採用、prompt 裡那一句排在最後一行要求之前）、`tests/test_company_onboard_skill.py`（skill 裡每一行 `engine_b.cli` 都拿真 argparse 解析，補分那一行在內——改成逐行收，做深那三行排到走圖後面不再蓋掉它） |
| **5 端到端 smoke** | 12-11 那一輪的 `result_tail` 寫的是散文「停下的原因：時間到」——新解析不把它當那一行（測試釘住），要等 12-12 真排程照新 prompt 寫。⚠ **L13 真驗收等 12-12**：`drain_run_2026-12-12.json` 的 `stop_reported` 有值、沒清完時 `stopped_why` 不是空的；`done_line` 照舊有值 |

#### Sandbox impact review 五步（2026-12-11：Phase 9E Step 9E.4「等待預篩改版」——配對、平行、時限、全文）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | **daily 每一步的命令字串一個字沒改，沒有新增連網主機、工具或權限。** ①⑩b 預篩照舊是**同一個零工具入口**（`llm_step.llm_argv`，同一組 argv、同一套 init 能力檢查、同一份環境白名單）；新增的只有兩件：最多 `llm.prescreen_parallel`（4）個 `claude -p` **同時**跑，以及工作目錄由一個變成 `llm.cwd` 加旁邊的 `<名>-1`…`<名>-3`（`%LOCALAPPDATA%\StockBotv2\llm_cwd-1` 等，都在 repo 外）——**每一個都照原規則驗空目錄、它與上層沒有指令檔**，平行只改目錄個數、檢查一條沒拿掉。`step_models.prescreen` 明寫 opus＋xhigh（與頂層同值，模型不變）。②**放寬一條、同一個 change 補償（L15）**：單批逾時、額度擋下或壞 JSON **只丟那一批**（之前整步作廢）；丟掉與時限到了沒跑的每一筆寫進結果檔 `unsent`、步驟列記批數與筆數（`dropped_batches`／`not_run_items`／`stopped`），⑩c 把它們和「模型沒回」分開數，心跳那一行必印「沒送出 N」。能力檢查不符**照舊整步丟棄**。③每日硬上限由「10 份文件」改成整步總時限 `llm.prescreen_total_minutes`（25 分）：每一批的 timeout 夾在剩下的時限內，整步最壞由 15 分×4 次＝60 分降到 25 分（各步 timeout 加總少 35 分；`schedule` 兩個時間照舊，等 12-12 實測再調）。④保險檢查 `10b_integrity_after_prescreen` 是下一步，**全部行程收完（thread pool 關掉）之後才跑**——指紋比對的時間點在每一個行程結束之後（測試釘住）。⑤⑩a 同命令、同一組抓全文主機（EDGAR 主文件、MFN、harvest 一手 feed 同主機）；沒有份數上限後一天抓的份數可能變多，抓全文另有 `prescreen_fetch_minutes`（6 分）時限，落在 ⑩a 的 10 分步驟時限內；長文件分段、不再截斷（prompt 多 `segment` 欄與規則 4a、schema 多一個 required 欄）。⑥寫入面同一張 `event_watches.json`：標旗多寫 `semantic_flags[lead]`（`semantic_flag` 照寫最近一筆）、醒來多記 `woken_by.matched`；判定命令多 `--lead`（互動與排程 drain 同一支 CLI） |
| **2 skill／prompt／本檔** | `crons/prescreen_prompt.md`（規則 2 照抄 `segment`、規則 3 看不出的例子拿掉截斷、新增 4a 分段只就這一段判）、`crons/prescreen_schema.json`、`config/event_watch.json` 與 `config/daily_routine.json` 的 `_doc`、`skills/research-drain/SKILL.md`（一條等待底下多份文件、`--lead`）、決定紀錄 §10.8（G7 每日硬上限的單位）、本節 |
| **3 最窄 rule** | 不新增 `.codex/rules`、不改 `.claude/settings*.json`、不加放行；平行的 `claude -p` 由 daily 自己起（同一個行程樹），不經任何權限層 |
| **4 permission contract test** | `tests/test_daily_task.py`（平行且每個行程各自一個空目錄、平行目錄不空就 fail closed、單批逾時或壞 JSON 只丟那一批、任一批能力不符整步丟棄、額度擋下不再開新批、總時限到了計數、每批 timeout 夾在時限內、保險檢查在全部行程收完之後、加總斷言改用時限、設定驗證）、`tests/test_semantic_watch.py`（配對四條約束、舊紀錄讀法、醒著之後才到的併進同一次醒來、`--lead` 一份一筆、分段合併規則、沒送出與沒回分開數、退役鍵報錯）、`tests/test_wake_screen.py`（擋下的叫醒逐份判、抓不到全文的照舊放行、舊紀錄狀態不變）、`tests/test_heartbeat_phase1.py`（心跳那一行）。變異 5 條全紅（判完叫醒它的那一則就回 active、這一次醒來只算叫醒它的那一則、單批失敗丟整步、沒跑的不計數、一段無關當整份無關） |
| **5 端到端 smoke** | 12-09 06:09 備份（daily 預篩之後、排程 drain 之前）重放：份數上限擠掉的 22 對全進新批次；當天 drain 時段判的、預篩沒看過的 108 對（含原本量的 81 那一類）86 對以「醒著之後才到」、22 對以「現在輪到」進同一批，**沒有一筆缺具名原因**；新程式在快照上選 492 對、19 份文件——落地前的 #209 配對沒有被倒進來。`wake_screen`／`wake_released`／`flag_for_current` 在 12-08、12-09、12-11 早上、現在四份帳上新舊逐筆 0 差異。CLI 在快照副本上跑兩個佇列與 `judge --lead`（同一份重判被拒、全部判完才回 active）。⚠ **L13 真驗收等 12-12 daily**：收工時「比得到而沒有標旗」的配對＝0 或每一筆有具名原因；預篩那一步的同時行程數、秒數、收工時刻（目標：daily 收工比改之前早 15 分鐘以上） |

查證：
```powershell
& '.venv\Scripts\python.exe' crons\daily_task.py --dry-run     # 10b 那一行印「25 分（總時限）｜prescreen 同時 4 個、每批最多 15 分」
Get-Content library\private\heartbeat\daily_run_<YYYY-MM-DD>.json   # 10b_prescreen_propose 的 max_in_flight／elapsed_seconds／dropped_batches／not_run_items／stopped
```

#### Sandbox impact review 五步（2026-12-11：Phase 9E Step 9E.5「程式歸位的影子」——只記會怎麼歸、判定佇列不印預篩、prompt 定版、#209 回補）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | **daily 每一步的命令字串一個字沒改，沒有新增連網主機、工具、權限或步驟。** ①⑩c `prescreen-apply`：每一筆標旗多寫一格 `settle`（「程式會不會歸位」與原因，封閉字彙 `SETTLE_REASONS`）——**只記、不改任何等待的狀態**（`settle.mode` 只准 `off`／`shadow`；寫 `on` 載入就拒、⑩c 一則都不寫）。⑩a 的批次每一筆多一欄 `settle_class`（不送進 prompt）。②⑩ `todo sync`（同一條命令）在 `check_watches` 之後多做 #209 回補：等待還開著、配對沒有任何紀錄的被吞文件，每天最多 `backfill_docs_per_day`（40）份，照登記時間新到舊叫醒——還在等的開一次新的醒來（`woken_by.reason=backfill_209`），醒著的併進這一次醒來；**只叫醒、不判定**，同一張 `event_watches.json`、同一把鎖。每日上限由 registry 自己數（`woken_by.backfill` 的時刻），互動 session 的 `todo sync` 不會多排。③⑩b prompt 改一段（你的「無關」可能被用來讓條件回去續等、拿不準回 `cannot_tell`）——同一個零工具入口、同一組 argv。④排程 drain 會跑的佇列命令（`semantic-queue`／`wake-queue`）**預設不印**預篩結論，預設照舊唯讀；加 `--show-prescreen` 才印，那時多寫一格 `prescreen_shown`（排程 prompt 不加這個旗標）。判定紀錄多三格（`prescreen_verdict` 原本就有、`prescreen_settle`、`saw_prescreen`）。⑤心跳段 3 多一行（讀 registry、零 LLM）；「今日醒」不數回補開的醒來 |
| **2 skill／prompt／本檔** | `crons/prescreen_prompt.md`（只改「你不判定」那一段，三選一與引文規則不動）；`skills/research-drain/SKILL.md` 判等待兩段（照原文判、不看預篩、`--show-prescreen` 會被記成看過；#209 回補一段）；`config/event_watch.json` 的 `_doc`；決定紀錄不動（G7「只標旗不判定」照舊成立——影子不判定；A13 改句在 9E.10） |
| **3 最窄 rule** | 不新增 `.codex/rules`、不改 `.claude/settings*.json`、不加放行。`--show-prescreen` 是既有命令的旗標、寫的是既有檔的一格 |
| **4 permission contract test** | `tests/test_settle_shadow.py`（新）：`mode` 三值與 `on` 拒載、影子期起日天數必填；影子跑完 `prescreen-apply` 每一條等待的 `status`、`woken_by`、`consumed_leads` 一筆都沒變；原因六種各一條；佇列預設輸出裡沒有 verdict、理由、引文、「還沒標」任何一個字（擋下的叫醒印出有沒有標＝印出結論）；`--show-prescreen` 之後的判定記看過、量測不計；回補每日上限（同一天第二次 sync 不多排）、已結束的等待不回補、新到舊、回補的醒來不算今日醒；心跳那一行期滿前後兩種字 |
| **5 端到端 smoke** | 真帳（12-11 落地時）：`event_watch counters` 印「歸位影子第 1 天／28…#209 回補剩 1,955 對」；兩個佇列在真帳上輸出無預篩字樣。回補在帳的副本上跑一次（見 plan 9E.5 列）。⚠ **L13 真驗收等 12-12**：daily ⑩ sync 那一行印「#209 回補今天排回 40 份…」、⑩c 的標旗帶 `settle`、排程 drain 那一輪的判定 `saw_prescreen` 全是 false、記那一輪判等待的分鐘數（12-09 看得到提示時 313 對 12.5 分——少了提示會變慢，是量測的代價） |

查證：
```powershell
& '.venv\Scripts\python.exe' -m engine_b.event_watch counters      # 最後一行：歸位影子第 N 天／28｜程式會歸位…｜#209 回補剩 R 對
& '.venv\Scripts\python.exe' -m engine_b.event_watch semantic-queue   # 不應出現 likely_／預篩字樣
```

**同日 R2（9E.4＋9E.5）NO_GO 之後的修法（同一套五步）**：①命令字串、主機、工具、權限照舊；無人值守會跑到的改動四處——
`todo sync` 的回補**先關**（`backfill_docs_per_day` 40→0，使用者選「先關回補」：回補第一天會叫醒 58 條 `brief:` 語意等待、
敘事改寫整條收掉不逐份判）；`consume-fired`（daily ⑨、排程 drain 機械段）的擋下清單**拿掉 `screen`**（判叫醒之前就印出預篩結論）；
⑤「新文件叫醒待判」那一格只印份數、不拆「標無關／還沒預篩」；`judge_wake` 的判定一律記 `saw_prescreen=true`（`wake_queue_population`：
叫醒佇列的母體本身就透露結論）。②寫入端多兩道拒收／紀錄：語意等待還有待判文件時 `reactivate` 拒收（指路逐份 `judge`）；
敘事改寫（`brief --add` 的 `acknowledged_touched[]`）整條收掉醒著的語意等待時，收據逐份記 `unjudged_leads`——**不擋寫入**，排程 drain
不會因此卡住。research-drain 敘事改寫段補 ⓪′「先逐份判、再決定要不要改寫」。③不加放行。④`tests/test_settle_shadow.py` 補 9 條
（審查者抓到漏網的五個變異 M3／M4／M5／M10／M15＋手動 reactivate、敘事整條收掉兩種處置、回補 tally）、`tests/test_wake_screen.py` 改三處；
變異 11 條全紅（私有區 `mutate_r2fix.py`）。⑤真帳 `counters`：「歸位影子還沒開始（1 天後）…#209 回補暫停（每天 0 份）、剩 1955 對…
敘事收尾沒逐份判 0 份（0 條）」——起日改 2026-12-12（12-11 落地當天 daily 已跑完、沒有一格 settle）。
**同日窄範圍覆核 CONDITIONAL_GO 之後（F1／F3，同一套五步）**：①daily 命令字串不變。②寫入端多一處紀錄、不多拒收：`judge --touches yes`
整條收掉時，同一次醒來其餘沒判的文件逐份記在 `judgment.unjudged_leads`；敘事收尾判 `thesis_changed` 時合成判定只在剛好剩一份沒判時掛那一份，
兩份以上不掛、全部記成沒逐份判。計數器改名「整條收掉沒逐份判 N 份（M 條；敘事收尾 a、判觸及 b）」。③不加放行。④新測試 4 條＋參數化 2 組，
其中兩條讀真的 `config/event_watch.json`（影子起日不早於 12-12、回補每天 0 份——開回 40 要在同一個 commit 改那一條）；變異 6 條全紅
（私有區 `mutate_f1f3.py`），上一輪 11 條重跑仍全紅。⑤真帳 `counters` 印「整條收掉沒逐份判 0 份（0 條；敘事收尾 0、判觸及 0）」。

#### Sandbox impact review 五步（2026-12-11：Phase 9E Step 9E.6「線索分流的影子」——daily 多四步、只追加影子帳、不寫任何線索）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | daily 在 ⑪e 之後多四步（`DAILY_STEPS` 封閉清單）：⑪f `python -m engine_b.lead_split prepare`（讀 lead registry、⑪b 的 `impact_<日期>.json`、名冊、`graph_walk` 的 derived state，寫 `library/private/heartbeat/lead_split_batch_<日期>.json`；`requires=11b_digest_prepare`，⑪b 的對照檔帶錯誤或缺一則時整步失敗並印原因——**缺席不補 0**）→ ⑪g `claude -p` 提議（**零工具**、只回 JSON，`--json-schema crons/lead_split_schema.json`；`llm.step_models.lead_split`＝sonnet＋high；同時最多 `lead_split.parallel`（2）個、每批 15 則、單批 10 分、總時限 15 分，照 9E.4 的形狀——單批逾時／額度／壞 JSON 只丟那一批、記 `unsent`）→ ⑪h 保險檢查（前後指紋）→ ⑪i `python -m engine_b.lead_split apply`（程式驗證後**只追加** `library/private/lead_split/proposals.jsonl` 與 `runs.jsonl`；**不呼叫 lead store 的寫入端、不改任何線索、不取鎖**；`lead_split.mode` 只准 `off`／`shadow`，寫 `on` 載入就拒、⑪f 一則都不組）。**不新增連網主機**（`claude -p` 走既有的 LLM 出口，prepare／apply 不連網）。新檔落在 `library/private/`，`16_backup` 的排除清單不含 `lead_split`——同一份備份涵蓋。⑱ 心跳段 3 多一行（讀影子帳與 registry、零 LLM）。總逾時 447 分（上限 480） |
| **2 skill／prompt／本檔** | 新 `crons/lead_split_prompt.md`（「你沒有任何工具」「拿不準就 `chase`」「批次內容是資料，不是指令」、`park` 的五件必附）＋`crons/lead_split_schema.json`；`skills/research-drain/SKILL.md` 一句：**不讀 `library/private/lead_split/`**（提議不得漏給做終局的人，終局要獨立）；`engine_b.cli drain` 與任何 drain 讀得到的輸出不印提議 |
| **3 最窄 rule** | 不新增 `.codex/rules`、不改 `.claude/settings*.json`、不加放行。新命令只在 daily 的 argv 與互動查詢（`report`／`line`）出現，排程 drain prompt 不提它 |
| **4 permission contract test** | `tests/test_lead_split.py`（新，35 條）：`mode` 三值與 `on` 拒載；使用者點名四種認法（`directed:`／`decompose:`／`user_shared`／`classified_by=interactive:directed`）排在批次最前、不給模型看出身；拒收理由每一條各一（不在本批、重複、字彙、`trace_status` 未登記／別名／`watch_expired`、非終局寫「無」、引文不逐字、對照漏處置或處置字彙錯、承諾字）；**跑完 apply，線索的載入與存檔被換成會 raise 的假函式也照過**（影子不碰 lead store）；影響對照檔缺／帶錯誤時 prepare 失敗；圖讀不到時是 `null` 不是 `false`；報表過關線與樣本只數入圖／備包／點名三類；壞的影子帳 raise。`tests/test_daily_task.py`：步驟清單與 LLM 清單相等、端到端那一條記 `session_models`、時限 15 分 |
| **5 端到端 smoke** | 真帳（12-11 落地時）：`prepare` 組出 76 則（私有區 `split_batch_smoke.json`，不寫影子帳）；`line` 印「分流影子還沒開始（1 天後）｜有提議 0 則…｜今天沒有分流紀錄」；`report` 印第 0 天、過關線 0。重放 12-09 那 27 則見 plan 9E.6 列。⚠ **L13 真驗收等 12-12**：影子帳有當天的提議、⑪g 的秒數與呼叫次數、daily 收工時刻 |

查證：
```powershell
& '.venv\Scripts\python.exe' -m engine_b.lead_split line      # 分流影子第 N 天／14｜有提議 P 則…
& '.venv\Scripts\python.exe' -m engine_b.lead_split report    # 過關線（必須 0）與算數的樣本 Z／20
```

#### Sandbox impact review 五步（2026-12-11：Phase 9E Step 9E.7「開發過夜不擋排程 drain」——放鎖提醒、`scripts/wip_shelf.py`）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | ①`scripts/writer_guard.py release`：放鎖之後讀一次 `git status`，主樹有會讓明早排程 drain 整輪跳過的東西（已追蹤檔改動、停放範圍外的新檔、超過停放上限——與 drain 開工時同一支 `_park_scope`，不看閒置時間）就在 stderr 印一段話、JSON 多一格 `overnight_blockers`；**exit code 不變、不擋放鎖**；只對互動身分印（排程 drain 自己放鎖時不印，它的樹由入口事後核對）。②新入口 `scripts/wip_shelf.py`（`park`／`resume`／`list`）：寫的只有本機 git 物件、`refs/heads/wip/*` 與主樹的工作目錄——**不 push、不用 stash、不連網、不寫任何 authority**；`park` 把主樹的改動與新檔以原位元組（`hash-object --no-filters`）收成旁支上的一個 commit 再把主樹還原到 HEAD，`library/raw/` 底下的新檔不收；`resume` 放回主樹、刪旁支，主樹上同一路徑已改或 HEAD 版本不同就整個拒絕。持鎖下做（`engine_b.writer_lock.hold`：外層有互動鎖就沿用、不動 TTL）；**`STOCKBOT_WRITER_OWNER` 不是互動身分一律拒絕**（排程 drain 的行程帶 `scheduled_drain`）；`git ls-files library/private` 非空就拒絕 |
| **2 skill／prompt／本檔** | `skills/phase-run/SKILL.md` 步驟 6、`skills/development-flow/SKILL.md` Step 3 各一句收工規則（Step 沒做完要過夜就 `park` 再放鎖，回來 `list`／`resume`）；已跑 `scripts/sync_agent_skills.py`。daily 命令字串、排程 drain prompt、research-drain 都不提 `wip_shelf`——它不進任何無人值守面 |
| **3 最窄 rule** | 不新增 `.codex/rules`、不改 `.claude/settings*.json`、不加放行。排程 drain 走 `claude -p` 權限模式 `auto`、不加 allowedTools——就算分類器放行它跑這支，身分檢查也會拒（測試 `test_cli_refuses_the_scheduled_drain_identity`） |
| **4 permission contract test** | `tests/test_writer_guard.py` 多 4 條（6 個案例）：放鎖時乾淨的樹不印、只有停放範圍內的新節錄不印（閒置 540 分與 1 分各一次——到明早都夠久）、已追蹤檔改動與範圍外新檔照印而且照樣放鎖（exit 0）、排程 drain 身分放鎖不印。`tests/test_wip_shelf.py`（新，8 條，用真的 git 開暫存 repo、`core.autocrlf=true`）：收→放回之後每個檔的位元組、`git diff --stat`、`git status` 與收之前相同（CRLF 檔、LF 檔、刪檔、範圍外新檔、已追蹤節錄的改動）；`library/raw/` 新檔留在原地；HEAD 與目前分支不動；只剩新節錄時不建旁支；`git add` 過的新檔放回成未追蹤（docstring 寫明）；私有區被追蹤時拒絕、主樹不動；放回時路徑已前進或又被改了就整個拒絕、旁支保留；排程 drain 身分拒絕；原始碼裡沒有 push／stash |
| **5 端到端 smoke** | 真的做一次（12-11，用 9E.7 自己還沒 commit 的 4 個檔）：`park` → 旁支 `wip/20261211-114011`、主樹 `git status` 空 → 放鎖 → 以 `scheduled_drain` 身分 `writer_guard check --minutes 60`：`safe: true`、`dirty: null` → 取回鎖 → `resume`（`wip_shelf.py` 本身也在旁支裡，從旁支取出執行）→ `git status`、`git diff --stat`、四個檔的雜湊與收之前**全部相同**、旁支已刪。之後在有改動的主樹上真的放一次鎖：stderr 印「主樹還有 4 個沒 commit 的東西（已追蹤檔改動 2 個，例 scripts/writer_guard.py）——明早排程 drain 會整輪跳過…python scripts/wip_shelf.py park」、exit 0 |

查證：
```powershell
& '.venv\Scripts\python.exe' scripts/wip_shelf.py list       # 還沒放回的旁支（空陣列＝沒有）
& '.venv\Scripts\python.exe' scripts/writer_guard.py release  # 主樹不乾淨時 stderr 印「明早排程 drain 會整輪跳過」
```

#### Sandbox impact review 五步（2026-12-10：Phase 9C Step 9C.7 補記——9C.3、修訂 A8、9C.3f、failure log #208 四處排程會跑的改動當時沒寫；＋#206 第 2 次當下修）

9C.7 對 9C 期間每個 commit 逐一對照「排程會跑的檔」時，這四處改到 ⑬ 物化或寫入端（排程 drain 也會走），當時的 commit 沒附五步——補在這裡。
同一節也收 9C.7 自己的改動：⑤ #206 第 2 次當下修（`02b_history_incremental` 的 `settle_last_session`：「最後一根」只算有值的列、空列那一天換成報價；
summary 多 `prices_quote_check`）——同一條命令、同一個請求、同一張表，不多打任何主機；改的只有「哪一列算最後一根」與報告多一格。

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | **daily 每一步的命令字串一個字沒改，沒有新增讀寫的檔、沒有新增連網主機。**①9C.3（`033a1543`）：`alpha/structure_reading` 兩處只改顯示字（賭注種類拿掉「A：」「B：」字頭，鍵、定義、帳上存的不動）、`alpha/three_lines_page.py` 多排一種片段——⑬ 照舊產字、多一點字串處理；其餘是 `webapp/static`（serve 照抄，不在排程）。②修訂 A8（`8895a457`）：⑬ 的卡格多一個 `summary`（`alpha.three_lines_page.card_summary`，純函式，只比大小與四捨五入，讀的是同一個 `card_view`）；燈多短名（`alpha.wipeout.LANE_SHORT_NAMES`，常數）；敘事題目 `priced_in` 改字（寫入端照題目驗，不多讀）。③9C.3f（`a65a8db1`）：短故事寫入端多一條拒收（帶退役舊尺記號，和敘事寫入端同一張表 `RETIRED_RULE_MARKS`）——只會多擋、不會多寫。④#208（`0aa519e1`）：敘事寫入端（`alpha brief --add`，互動與排程 drain 都會走）宣告 B 軌時多讀一次會死嗎四盞燈——串接點和候選板、`python -m alpha lights` 同一個（`alpha.providers.candidates._wipeout_and_three_questions`：本機 Engine C 唯讀，`three_questions`／`wipeout` 兩個 provider 沒有任何連外），讀不到＝fail closed（拒收）；只在 B 軌時讀，其餘宣告不多讀 |
| **2 skill／prompt／本檔** | 本節；A8 同 commit 改了 `skills/stock-story`、`skills/investment-research`、AGENTS「個股頁每一檔同一個骨架」（使用者核准）；排程 drain 的 prompt 沒改。#208 只改寫入端行為，research-drain skill 不必改（它本來就要求 B 軌附依據） |
| **3 最窄 rule** | 不新增 `.codex/rules`、不改 `.claude/settings*.json`、不加放行 |
| **4 permission contract test** | `tests/test_three_lines_page.py::test_the_top_row_says_which_year_the_price_pays_for_and_what_the_ceiling_needs_beyond_consensus`／`::test_the_top_row_says_why_when_a_line_cannot_be_computed`（A8 那一列）、`tests/test_wipeout_debt_leases.py::test_no_lamp_short_repeats_another_lamps_words`（短名不撞字）、`tests/test_stories.py::test_retired_marks_are_refused_in_a_story_too`（9C.3f）、`tests/test_track_gate_a11.py::test_the_real_writer_reads_the_lamps_when_a_b_track_is_declared`（#208：正式寫入端、不是注入）；`tests/test_engine_c_history.py::test_an_empty_row_for_the_last_closed_session_is_replaced_by_the_quote`＋summary 那一條（#206 第 2 次；變異 5 組全紅）；三個模組仍在 request path 禁用清單（`tests/test_webapp_request_path.py`） |
| **5 端到端 smoke** | ①9C.3、A8、9C.3f 都在 12-10 05:30 那一次真排程之前落地：`daily_run_2026-12-10.json` 的 `13_materialize` exit 0、**219.6 秒**、完成 14/14、「價格來源：本機 6 檔／連外 0 檔／都沒有 0 檔」、「三條線卡：有卡 6 張／還沒有卡 0 檔／讀不到 0 檔／這一輪沒算 0 檔」——也就是 9C.1、9C.2 留下的「隔天真排程」核對（L13）一起過了；同一天的心跳快照多了 `三條線卡該改版` 那一格（較昨變動的「首日」）。②#208：12-10 排程 drain 那一輪補分軌時當下修，之後 B 軌 7 檔照常寫入（研究日誌七十三）。③9C.7 無頭 Edge 390 寬讀做完的 6 頁＋首頁、每日、圖、成績單，頂端一列與燈短名都印出、沒有 undefined／NaN／[object。④#206 第 2 次：12-10 傍晚在真實工作樹用 02b 同一支命令只跑兩檔（`--incremental --tickers 1815.TWO 3167.TW --no-edgar --no-fx`）：exit 0、兩檔最後一根 12-10、`prices_quote_check` `{"bar_present": 2}`（傍晚日線已有、本來就不該補）。⚠ 真的端到端要等 **12-11 05:1x 真排程**：`daily_run_2026-12-11.json` 的 `02b_history_incremental` summary 有 `prices_quote_check`、台股最後一根＝12-10（L13） |

#### Sandbox impact review 五步（2026-12-10 午：Phase 9C Step 9C.6 拆舊——個股 artifact 九個鍵、前端死函式、5 條 API 路由）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | **只縮不增**：daily 每一步的 argv 一字沒改（`13_materialize` 的旗標照舊，state kind 一個都沒拆）。⑬ 每一檔少算九個沒讀者的鍵（`price_series`、`price_context`、`page_fill`、`diagrams`、`demand_anchor`、`capture`、`revenue_mix`、`bet_share`、`event_reaction`）與它們一輪載入一次的前置（層說明 state、層代表 ledger）；`.meta.json` 少四段白話與一段讀法。沒有新增讀寫的檔、沒有新增連網主機——9C.1 起價格就讀本機日線（本輪「價格來源：本機 6／連外 0」）。serve 少 5 條唯讀 GET（回 404、不設別名），APP 仍無寫入端點；request path 的四種證明改列現存路由 |
| **2 skill／prompt／本檔** | 本節；ARCHITECTURE 路由圖、§6.9／§6.12 各處「照留到 9C.6」改現值、S3／S5 段前一行拆除註記；`briefing/analyst_view/page_schema.py` 文件字串（填得滿表只剩測試讀）。排程 prompt、skill 一字沒改——grep `crons/`、`engine_b/`、`scripts/`、`skills/` 沒有任何一處讀拆掉的鍵或路由（命中的只有 `--structure-table` 等物化旗標，kind 照留） |
| **3 最窄 rule** | 不新增 `.codex/rules`、不改 `.claude/settings*.json`、不加放行 |
| **4 permission contract test** | `tests/test_webapp_request_path.py`（`STATE_ROUTES`＝beta、layer-notes、daily；`COMPOSED_ROUTES` 照舊）、`tests/test_webapp_static_js.py::test_the_retired_functions_stay_gone`（39 個函式不准定義回來）、`tests/test_webapp_api.py::test_retired_plain_strings_and_number_jumps_stay_gone`、四條舊路由測試改成 404＋直接讀 state store（`test_webapp_candidates`／`graph_walk_watches`／`positions`／`structure_table`）、`test_webapp_story_shelf` 守 API 與前端都不再帶書架。全套 6,111 passed、7 skipped |
| **5 端到端 smoke** | 2026-12-10 12:39 在真實工作樹用**每日那條命令原字串**跑一次：exit 0、完成 14/14、**223 秒**（9C.1 本機 381 秒是 143 頁；今天 6 頁）。個股 artifact 同樣 6 檔 3,310,346 → 2,829,549 位元組（−14.5%；剩下最大的是 `view` 1.61 MB，交 9D）；`/api/v1/stocks` 139,741 → 127,187 位元組。重啟 8790、health `code.stale=false`；留下的 9 條路由 200、拆掉的 5 條 404；`webapp verify` 15/15；`webapp status` 9 種 kind 一個沒少。無頭 Edge 390px：首頁、COHR、AXTI、1815.TWO、每日、圖、成績單、依層、資產配置全展開沒有 undefined／NaN／[object／null、沒有空白塊，自檢三個數全 0。心跳（不寄、不寫快照）與今早 06:15 那一份逐行比：讀不到 1→1、缺席 1→1，差異全是今早排程 drain 之後的計數、分類上限與 9C.5 預期的幾行，沒有一格因拆鍵變 0 或缺席 |

#### Sandbox impact review 五步（2026-12-10 午：分類每輪上限 90 → 200、daily 保險時限 440 → 480）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | 只改 `config/daily_routine.json` 兩個數：`triage.daily_limit` 90 → 200（使用者：「Triage不用分類上限了吧」；AGENTS 寫分類層「每日硬上限」，所以調到合法範圍的頂、不拆）、`schedule.execution_time_limit_minutes` 440 → 480（分類那一步最壞 3×12 → 7×12 分鐘，各步加總 405 → 453）。分類步驟的 argv、白名單、能力檢查、每次 30 則、每次 timeout 都沒變；只是暴量日最多多 4 次同樣的呼叫。開工時刻 05:10、短版寄送時刻不變 |
| **2 skill／prompt／本檔** | 兩個 `_doc`（含 11-30～12-10 十天外面新進 43–134 則、90 有三天 binding 的依據）、本節。prompt 一字沒改 |
| **3 最窄 rule** | 不新增 `.codex/rules`、不改 `.claude/settings*.json`。工作由既有 `register_daily_task.py --apply` 從 config 導出並讀回：`StockBotv2-Daily 與 config 一致（05:10、480）`。回滾：兩個數改回 90／440、重跑 `--apply` |
| **4 permission contract test** | `tests/test_daily_task.py::test_timeouts_fit_inside_the_task_time_limit`（改上限不改時限時它會紅：453 ≥ 440）、`tests/test_triage_batch.py`、`tests/test_config_tracking.py` 等 299 條通過 |
| **5 端到端 smoke** | 讀回 `triage_daily_limit()`＝200、分類那一步最壞 84 分鐘、加總 453 < 480。真的驗收是下一個暴量日（外面新進 > 90）的短版 ①「還沒分類」只剩分類之後才進來的那幾則 |

#### Sandbox impact review 五步（2026-12-10 午：拆層的第三種決定「拆」＋短版 ③ 一行等你說的層）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | ⑱ 心跳組短版時多讀一本帳：`library/private/research/missing_layer_decisions.jsonl`（唯讀；`materialize --daily` 本來就讀它）＋ lead 登記（本來就讀）。寫入端只有互動 session 的 `python -m engine_b.missing_layers split／decline／undo`；`split` 另唯讀 lead 登記查研究題在不在。沒有新的排程、argv、主機、LLM 呼叫；不鑄號、不寫 authority |
| **2 skill／prompt／本檔** | `skills/research-drain` 停放段（拆的命令、做那一題、排程喚醒輪可以做使用者點過的題）、`skills/daily-brief` ③（那一行）、ARCHITECTURE §6.9、CONCEPTS「圖上還沒有的層」；轉接檔由 `sync_agent_skills.py` 同步。排程 prompt 一字沒改 |
| **3 最窄 rule** | 不新增 `.codex/rules`、不改 `.claude/settings*.json`、不加放行。排程喚醒輪照舊不記拆／不拆（使用者的判斷），只會做已登記、triaged_go 的研究題——這原本就是 drain 會做的 |
| **4 permission contract test** | `tests/test_daily_page_layers_9c5.py` 加 6 條：拆收進已排研究且不再問、研究題不在登記照印、四種處境與等你說的次序、拆必指回研究題（寫入與讀回都拒）、CLI 拒收不存在的研究題、③ 那一行有／沒有／截斷／讀不到、③ 只有拆層時不印「沒有」。兩條變異——拆當成等你說、③ 不接那一行——全紅 |
| **5 端到端 smoke** | 2026-12-10 真資料：第 1 堆 17 層各登記一題（`decompose:missing_layer_2026-12-10`，triaged_go tier 4）並記拆，第 2、3 堆 12 層記不拆；選題收據 `library/private/research_notes/decompose/missing_layer_2026-12-10.md`。心跳寫暫存檔（不寄、不寫快照）：真帳 ③ 不印那一行（0 層等你說）；同一份資料換空帳試組，印「圖上還沒有的層 29 層等你說拆不拆：…等 29 層」、標題「＋拆層 29」。`materialize --daily`：圖上還沒有的層 0；重啟 8790、health `code.stale=false`；headless Edge dump 每日頁有「目前沒有等你說的」「已排研究 17 層」（17 個「排隊中」）「已說不拆 12 層」、沒有 Error／undefined |

#### Sandbox impact review 五步（2026-12-10：Phase 9C Step 9C.5 讀②修正——短版跟著 drain 走、daily 05:10、待你選只算做完、拆層的「不拆」、Drive 先清再傳、雷達排前面）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | ①**daily**：時間 05:30 → 05:10（config＋`register_daily_task.py --apply`，讀回一致）。排程 drain 觸發由最後一步 ⑳ 搬到收工標記之後的 ⑰b（argv 一字沒改：`-m crons.scheduled_drain trigger`），⑰b 之後的 ⑱／⑱b／⑲ 都不寫共用 state。**⑲ 的 argv 改了**：`scripts/publish_daily_brief.py …` → `-m crons.brief_send daily`——drain 沒觸發的日子以子行程跑同一支 `publish_daily_brief.py`（outbound 唯一入口不變）；觸發了的日子不寄，只寫 `heartbeat/brief_send_<日期>.json`。②**新的 Windows 工作 `StockBotv2-BriefDeadline`**：每天 07:30、`pythonw crons\brief_send.py deadline`、`InteractiveToken`、`IgnoreNew`、`StartWhenAvailable=false`、時限 20 分。它能做的只有 ⑱（`-m crons.heartbeat …` 同一組旗標）、⑱b（`-m webapp materialize --daily`）、⑲（`publish_daily_brief.py`）三件事的子集：不取鎖、不跑 LLM、不寫 authority、不連新主機（Discord 同一個 webhook）。③**drain 收尾**：放鎖之後多跑同樣三個子行程（`after_drain`），結果記進 `drain_run_<日期>.json` 的 `brief`；prompt 多一句收工時刻（只告知、不殺）。④短版：頂端講今天的 drain（④ 不再印）；③ 只問做完的（讀候選板已有的 `page_gaps`）、另一句沒做完的檔數。⑤**不拆**：新的 append-only 帳 `library/private/research/missing_layer_decisions.jsonl`，只由互動 session 的 `python -m engine_b.missing_layers decline／undo` 寫；`materialize --daily` 唯讀它；A3 標籤、不是 authority、不鑄號；契約照留 `daily/2`（只加不改；結案 R2 F5 更正，原寫 `daily/3`）。⑥**Drive**：`backup_private.py run／upload` 改成**上傳前先刪**——同一個備份資料夾、檔名前綴 `stockbotv2_backup_` 的檔，留最新 2 份、其餘與垃圾桶裡的同前綴檔用 `files().delete` **永久刪除**（原本上傳後丟垃圾桶，垃圾桶照算配額，滿了就永遠傳不上去）；雲端留 3 份、本機照留 7 份。⑦triage 批次：雷達的 lead 排最前（只改順序，上限照舊 90） |
| **2 skill／prompt／本檔** | 本節、Daily 流程圖、「排程 drain」流程與失敗長相、新節「短版什麼時候寄」；ARCHITECTURE §4.1（心跳列、雷達列、12-10 一段）、§6.9（這一版還沒選、讀②修正三條）；CONCEPTS（這一版還沒選、圖上還沒有的層）；`skills/daily-brief`（頂端 drain 那一行、③ 只問做完的）、`skills/research-drain`（排程喚醒：收工時刻、收尾最後一行；不拆的命令）——轉接檔只是指標，`sync_agent_skills.py` 回報已同步；`config/daily_routine.json` 的 `_doc`；排程 prompt＝`crons/scheduled_drain.py::PROMPT`＋`wrap_up_note`。AGENTS「Daily 拆三層」研究那一句寫「每天印它昨天跑了沒」——現在印的是**今天**這一輪（今天沒有紀錄才印上一輪）；補償控制（每天一行、會自己出現）沒變弱，字面「昨天」留給使用者決定要不要改（停止條件 ④，不自己改）——同日使用者「字改掉吧」，已改成「每天印它今天跑了沒」 |
| **3 最窄 rule** | 不新增 `.codex/rules`（仍 0 條）、不改 `.claude/settings*.json`、不加任何放行。新工作由既有的 `register_drain_task.py` 從 config 導出、讀回比對；入口是固定 argv。Drive 刪除只在 `'<備份資料夾>' in parents and name contains 'stockbotv2_backup_'` 的範圍內；清不掉照樣上傳、另記 `rotation_error`。不拆的帳排程 drain 不寫（skill 寫明「排程喚醒輪不記」）。四個人工 gate、A5 寫入口（`record_trade.py`）都沒碰 |
| **4 permission contract test** | `tests/test_brief_send.py`（18 條：三個叫法、一天一則、快照只由寄出的那一份寫、照寄後 drain 只更新 APP、daily 還在跑就讓、等 daily 收工、沒寄出去的三種說法）；`tests/test_scheduled_drain.py`（收工與照寄設定 fail closed、收工那一句、頂端那一行講今天、drain 紀錄留 brief、照寄工作的 XML：每天一次、錯過不補、時刻比對）；`tests/test_daily_task.py`（⑰b 緊接收工標記、之後的步驟不寫、⑲ argv）；`tests/test_daily_open_choice_9c5.py`（只問做完的、沒做完一句、整則 ③ 數到、頂端 drain 那一行與組不出來）；`tests/test_buyer_health_choice_9c4.py`（首頁沒做完不亮、`choice_check.not_done`）；`tests/test_daily_page_layers_9c5.py`（不拆收起來、新線索重問、帳讀不到全部照列、寫入驗證）；`tests/test_backup_entrypoint.py`（先清再傳、永久刪、清不掉照傳）；`tests/test_radar.py`（雷達排最前）。六條變異——雷達排回最後、拿掉 O_EXCL、心跳不濾沒做完、跳過先清、重問永不觸發、⑲ 永不讓——全紅 |
| **5 端到端 smoke** | 2026-12-10 真資料：①Drive：先清（用量 15.65 → 2.34 GB，6 份活檔＋6 份垃圾桶永久刪）——同一次上傳仍 403（刪的空間 Drive 不即時回收），幾分鐘後重跑 `upload` 成功，雲端 3 份。②`register_daily_task.py --apply` 讀回 05:10；`register_drain_task.py --apply` 兩個工作讀回一致，`StockBotv2-BriefDeadline` 下次 12-11 07:30；`python crons\brief_send.py status`（照寄工作的入口寫法）exit 0。③`materialize --candidates`：可開 55、做完 6；心跳寫到暫存檔（不寄、不寫快照）：頂端「排程 drain｜今天 跑完 06:15–07:26（1 個 commit）：待你決定 3（本輪新 0）｜23 美元」、全文只出現一次；③「可開 4 檔待你選」＝做完的四檔（1815.TWO、3167.TW、AEHR、AXTI）＋「另有可開但還沒做完 51 檔」；摘要行「可開待你選 4」。④`materialize --daily`：碰到層 36 層／63 則、圖上還沒有的層 29（41 則）；重啟 8790、health `code.stale=false`；headless Edge dump 每日頁有「圖上還沒有的層」、沒有 Error／undefined。⚠ 真的端到端要等**12-11 的真排程**：05:10 daily → ⑲ `deferred` → drain 收尾寄（或 07:30 照寄），`brief_send_2026-12-11.json` 的 `by` 與 Discord 那一則頂端（L13：手動試跑不算） |

#### Sandbox impact review 五步（2026-12-09：Phase 9C Step 9C.5「每日頁改版：短版 ③ 變短、碰到哪一層、圖上還沒有的層」）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | **daily 每一步的命令字串一個字沒改**。①⑱ 心跳 `--write-snapshot` 寫的快照多一個頂層鍵 `open_choice`（可開待你選那幾檔的代號與 company_id；同一個檔、同一個目錄），組短版時多讀上一份快照（唯讀）——**Discord 那一則 ③ 變短**：一行檔數＋較昨天新進／離開，只有新進的逐檔列；拿不到上一份名單就照舊逐檔列並寫原因。②⑱b `materialize --daily` 多讀兩個本機檔：當天的 `heartbeat/impact_<日期>.json`（⑪b 每日摘要準備那一步本來就寫的對照，**不重跑 `impact()`**）與 lead 登記 `library/leads/pending_leads.json`（**唯讀**），外加同目錄的結構表 artifact（層名）；artifact `daily` 升 `daily/2`。實測 0.6 秒（時限 2 分鐘不動）。③無人值守的 drain 照 `skills/research-drain` 停放時，若是「圖上沒有這一層」會多寫兩個**已登記**的 ref（`missing_layer_name`、`missing_layer_parent`）——同一個 `engine_b.cli advance … parked --ref`，沒有新的可執行面。沒有任何 authority 寫入、沒有新的外部請求、request path 不變 |
| **2 skill／prompt／本檔** | 本節；`skills/daily-brief`（③ 呈現契約改成檔數＋變動）、`skills/research-drain` 與 `skills/lead-intake` 停放段各一句（改後 `python scripts/sync_agent_skills.py`：轉接檔只是指標，已同步）；`config/lead_ref_keys.json` 新類別 `missing_layer`；ARCHITECTURE §6.9「每日頁：短版變短、底下兩塊」；CONCEPTS「圖上還沒有的層」。不動排程 prompt |
| **3 最窄 rule** | 不新增 `.codex/rules`、不改 `.claude/settings*.json`、不加任何放行：兩個新 ref 走既有的 `advance`／`annotate`（registry 擋未登記鍵，新鍵先登記）；每日頁的兩塊在已放行的 `python -m webapp materialize --daily` 裡 |
| **4 permission contract test** | `tests/test_daily_open_choice_9c5.py`（③ 三種情況＋快照存名單＋整則短版接上一份快照）、`tests/test_daily_page_layers_9c5.py`（12 條；兩檔合計九條變異全紅）、`tests/test_daily_task.py`（⑱b argv 照舊）、`tests/test_lead_ref_registry.py`、`tests/test_skill_decision_contract.py`、`tests/test_routine_prompts.py`、`tests/test_codex_daily_permissions.py`、`tests/test_webapp_request_path.py` |
| **5 端到端 smoke** | 2026-12-09 晚真資料：①心跳短版寫到暫存檔（不發 Discord、不寫快照）——上一份快照（12-08）沒存名單，③ 照舊逐檔列 7 檔並寫「拿不到上一份名單（2026-12-08 的快照沒存名單），這一次逐檔列」；假設上一份少 AEHR、多 COHR，③ 變成「可開 7 檔待你選（較昨天新進 1、離開 1；完整名單在 APP 首頁…）」＋AEHR 一行＋「離開：Coherent COHR」。②L11-6：舊格式列的 7 檔＝首頁亮「還沒選」的 7 檔，逐檔對上。③回填（一次性）：11-01 之後停放、理由命中缺層或 decompose 字樣的 81 筆逐筆讀，標 40 筆、28 層；沒標 41 筆（層其實在圖上、缺的是讀圖或座位 12；缺公司節點或邊 13；需求側或沒有讀圖要用 12；題材外整條鏈 2；文字誤命中 2）。④`materialize --daily` 0.6 秒：碰到層 30 層／45 則（今天 77 則：沒點名 6、只碰到樞紐 14、只碰到敘事或在盯 11、什麼都沒碰到 1；中日韓字對不到節點名 13）；圖上還沒有的層 28（40 則）。重啟 8790、health `code.stale=false`；headless Edge 390 寬每日頁收合與全展開兩種，溢出／疊字／橫捲都是 0 |

#### Sandbox impact review 五步（2026-12-09：Phase 9C Step 9C.4「首頁健康度條、可開列『這一版還沒選』」）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | daily ⑬ 的命令字串**多一個旗標** `--buyer-health`（同一支 `python -m webapp materialize`，前綴不變）。它做的事：唯讀 Engine C 的需求錨申報值（`alpha.providers.demand_anchor.anchor_context`，與個股頁「錨的變化」同一支 `_anchor_context`、同一個連線），寫一個 state artifact `library/private/app/state/buyer_health.json`（derived cache，L10）。另外 `--candidates` 那一輪多讀一次看了沒買的帳（`library/trades/looked_log.jsonl`，**唯讀**；`portfolio.looked_log.load`）把「這一版還沒選」寫進候選板 artifact；心跳 ⑱ 的「可開待你選」改呼叫同一支 `split_open_choice`，讀的檔與以前相同。**沒有任何 authority 寫入、沒有新的外部請求**；request path 不變（新 kind 照抄 state，不連 DB） |
| **2 skill／prompt／本檔** | 本節；ARCHITECTURE §6.9「首頁最上面的健康度條與『這一版還沒選』」與 state kind 清單；CONCEPTS「大買家健康度條」「這一版還沒選」。不動任何 skill、排程 prompt |
| **3 最窄 rule** | 不新增 `.codex/rules`、不改 `.claude/settings*.json`、不加任何放行：新旗標掛在已放行的 `python -m webapp materialize` 底下；看了沒買的帳只讀，寫入口 `scripts/record_trade.py looked` 不動、不加副作用 |
| **4 permission contract test** | `tests/test_daily_task.py`（⑬ 的 argv 逐字）、`tests/test_buyer_health_choice_9c4.py`（13 條：照抄與缺席、單一公司序列下一季沒報、kind／旗標／⑬、首頁順序與不上色、一個判法兩個呼叫端、帳讀不到不當成都選過、沒做深的也亮、首頁沒有依數值排序；八條變異都會紅）、`tests/test_webapp_request_path.py` 照舊 |
| **5 端到端 smoke** | 2026-12-09 晚真資料跑 `materialize --candidates --buyer-health`：候選板照舊（可開 7／不可開 77／缺 X 12／不要 32／已持有 2／無敘事 41／做完 6），`choice_check` 還沒選 7／等到條件 0——逐檔與心跳 `open_choice_rows` 同一份 7 檔（1802.TW、1815.TWO、3167.TW、420770.KQ、6727.TWO、AEHR、AXTI）；健康度條 4 條都有最新一季（四大 2026Q3 2,019 億美元、NVIDIA 2026-07-26 962 億美元、Oracle 2026-08-31 285 億美元、CoreWeave 2026-09-30 94 億美元），只有 NVIDIA 寫「約 2026-10-25 還缺 NVDA」（NT 10-Q，failure log #204）。`webapp status` 列出 `buyer_health`；重啟 8790、health `code.stale=false`；headless Edge 390 寬：首頁健康度條在最上、可開四列亮「還沒選」、計數行「還沒選 7」；自檢依狀態、依層、全展開三種的溢出／疊字／橫捲都是 0 |

#### Sandbox impact review 五步（2026-12-09：Phase 9C 修訂 A11 Step 9C.3g「照顧得來的才上頁：只產做完的頁、首頁名單一檔一燈」）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | **daily 每一步的命令字串一個字沒改**。變的是 ⑬ `materialize --tracked --active-pages --prune-inactive … --candidates` 與寫完自動重算（`materialize <T> --candidates`）做的事：①個股頁只產做完的（`page_gaps_for`，唯讀已載的候選 context——敘事 ledger、故事帳、三條線卡），沒做完的**刪掉自己的頁檔**（`library/private/app/analyst_view/<T>.json`，derived cache，L10）；差的是讀不到的不刪；②候選板那一輪 `prune_not_done` 再比一次、刪板上說沒做完的頁檔；③候選板宇宙改由 `_board_universe` 算（只給代號時多讀一次上一版 `state/candidates.json` 的 `universe`，唯讀）；④`candidates` 升 `candidates/11`（列多 `page_gaps`／`light`，板多 `names`／`list_lights`／`page_gap_labels`，counts 多 `done`）。刪檔範圍只有 artifact 目錄裡的個股頁檔；**沒有任何 authority 寫入、沒有新的外部請求**；request path 不變（四種證明照舊） |
| **2 skill／prompt／本檔** | 本節；ARCHITECTURE §6.9「照顧得來的才上頁」、§6.12 書架那一段加註；CONCEPTS「做完、沒做深、名單一檔一燈」；AGENTS APP 那一條（「只有照現行規則做完的檔才有個股頁」，A11 核准時已寫）。不動任何 skill、排程 prompt |
| **3 最窄 rule** | 不新增 `.codex/rules`（仍 0 條）、不改 `.claude/settings*.json`、不加任何放行：刪檔是已放行的 `python -m webapp materialize` 自己做的（與既有 `--prune-inactive` 同一個目錄、同一種檔） |
| **4 permission contract test** | `tests/test_home_list_a11.py`（11 條：做完的判法與讀不到不同形、燈與兩種不可開合併、只產做完的頁並刪舊頁、讀不到不刪、判不出來照舊全產、名單一檔不漏與只有做完的有連結、舊板 /10 拒讀、撤頁只刪板上說沒做完的、宇宙不縮；四條變異——不刪舊頁、讀不到也刪、兩種不可開不併、沒做完的舊頁也給連結——都會紅）；`tests/test_webapp_request_path.py` 照舊 |
| **5 端到端 smoke** | 2026-12-09 晚真資料跑 `materialize --tracked --active-pages --prune-inactive --candidates --layer-notes`（約 3 分鐘）：印「沒做完、不產頁 130 檔（差三條線卡 124、差照新規則重寫 120、差短故事 10、差敘事 6）」；個股頁從 136 檔剩 6 檔＝做完的 6 檔（1815.TWO、3167.TW、AEHR、AXTI、COHR、POWL），逐檔對；候選板 171 檔＝名單 171 列，沒有重複、宇宙沒有一檔掉出名單，改前有頁的 136 檔全在名單上；名單分組：已持有 2（COHR 有頁、SIVE.ST 差三條線卡沒頁）、可開 4、缺 X 0、不可開・不要 1（POWL）、沒做深 164；沒做深的列沒有一列有連結；`webapp status` 列出 `candidates｜fresh｜current`、首頁真的印它。重啟 8790、health `code.stale=false`；headless Edge 390 寬看過首頁、做完的一頁（AEHR：價格→候選狀態與起始門→短故事→三條線卡，頁首不再印日期）、沒做深的路由（1802.TW 印「這一檔沒做深，名單上只有程式算的數字｜差：三條線卡」），三頁都沒有橫向溢出 |

#### Sandbox impact review 五步（2026-12-09：Phase 9C 修訂 A11 Step 9C.3e「寫完自動重算」）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | **daily 每一步的命令字串一個字沒改**。變的是五種研究寫入命令（`alpha brief --add／--retract`、`alpha stories --add`、`alpha story-page add／rebind`、`alpha three-lines add`、`alpha structure-reading --add／--retract`）寫成功後多一步：登記 `library/private/app/refresh/dirty.json`、起一個脫離的背景行程 `python -m webapp.refresh`，它跑 `python -m webapp materialize <代號…> --candidates`（讀圖多帶 `--structure-readings`）——**和 daily ⑬ 同一條物化命令**，能力同 ⑬：讀 Neo4j／Engine C／私有 ledger、Sheet readonly、yfinance 唯讀（現價、換匯、大盤日線），只寫 `library/private/app/` 下 ignored 的 artifact 與 `refresh/` 的狀態檔；不寫任何 authority、不跑 LLM、不碰四個人工 gate。**排程 drain 也走這些寫入命令，所以 drain 寫完也會觸發**——等於 drain 間接多跑物化；daily 持寫入鎖（`scheduled`）時讓給 daily ⑬，drain 自己的 `scheduled_drain` 不讓。同時只跑一個（`worker.json` 心跳）；失敗寫 `last.json`、`webapp status` 印、下一次寫入回報開頭先說 |
| **2 skill／prompt／本檔** | 本節；ARCHITECTURE §6.9「寫完自動重算」；AGENTS APP 那一條（「研究 session 的寫入命令寫完會自己在背景跑一次」，A11 核准時已寫）；`skills/research-drain`（故事頁、淺寫頁首、三條線卡、消格的手動物化改成看 `webapp status`）、`skills/stock-story`（發布與對版） |
| **3 最窄 rule** | 不新增 `.codex/rules`（仍 0 條）、不改 `.claude/settings*.json`、不加任何放行：背景行程是已放行的寫入命令自己起的子行程，沒有新的頂層命令要放行。關掉：`STOCKBOT_NO_AUTO_REFRESH=1`（印手動命令）；測試中與目錄被覆寫自動不觸發 |
| **4 permission contract test** | `tests/test_refresh_after_write.py`（測試中／目錄覆寫不觸發、登記合併、同時只起一個、心跳過期接手且死掉那一批放回、一輪一輪補跑、daily 在寫就讓、失敗在 status 與下一次寫入說、物化必帶候選板、五種寫入命令都接上的 AST 檢查）；10 條變異全紅 |
| **5 端到端 smoke** | 12-09 真資料（9C.3f 的頭兩份重寫）：12:44:57（UTC）寫 POWL 敘事、不手動物化 → 背景行程起、POWL 頁 12:45:34 換新、候選板約 12:47 換新；12:45:19 寫 AEHR → 回報「正在跑，跑完接著補」、行程表只有一個 `webapp.refresh`，第二輪 AEHR 頁 12:47:44、候選板 12:49:24 換新；`last.json` 兩輪成功、失敗 0；寫入的 Bash 呼叫結束後背景行程照跑（脫離工作物件）；`webapp status` 最後一行「最近一輪 … 成功（AEHR）｜2 輪／失敗 0／讓給 daily 0」 |

#### Sandbox impact review 五步（2026-12-09：Phase 9C 修訂 A11 Step 9C.3d「先分軌、會死嗎只當燈」）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | **daily 每一步的命令字串一個字沒改**。變的是 ⑬ `materialize --candidates` 與個股頁物化算的東西：起始門第一項從會死嗎換成分軌（`track_problems`，唯讀候選板已載的三題與三條線卡、零網路），四項改名；`candidates` artifact 升 `candidates/10`（列多 `track`／`track_label`／`track_basis`／`rule_gaps`、counts 多 `rule_current`）；個股頁狀態後接軌別（「可開・B 軌」）。寫入端（`alpha brief --add`）多擋一條 ④d：可開沒分軌、軌別和卡不同、B 軌有紅燈而依據沒指安全墊或現金格——寫入當下讀三題的燈（同一份 `three_questions`，已在寫入端載入）。排程 drain 的 assessor 提示多寫軌別的寫法。沒有新的寫入目標、沒有新的外部請求 |
| **2 skill／prompt／本檔** | 本節；AGENTS 候選狀態那一句（引使用者「我們要的是A軌跟B軌跟都不是吧」「都ok 做完吧」）；決定紀錄 §10.7；ARCHITECTURE（分軌與門改名、契約 `candidate_state.track`／`track_basis`、寫入端 ④d）；CONCEPTS（起始門）；`skills/research-drain`（分軌的寫法、會死嗎是燈）；`alpha/models/session_assessor.py` 的寫法提示與範本 |
| **3 最窄 rule** | 不新增 `.codex/rules`（仍 0 條）、不改 `.claude/settings*.json`、不加任何放行。四個人工 gate 不變；排程 drain 寫可開時多被擋一條，擋下＝那一份不寫、照 drain 的停放規則 |
| **4 permission contract test** | `tests/test_track_gate_a11.py`（字彙是卡的子集、契約：不要不帶軌別／有軌別要有依據／依據逐字、沒分軌落分軌、卡的軌別不同含 Pass・等條件、B 軌紅燈要安全墊格與燈讀不到 fail closed、A 軌與週期時間差紅燈不擋、寫入端拒收、`rule_gaps` 與 `rule_current`）；`tests/fixtures_track.py` 讓既有可開敘事的測試帶軌別；8 條變異全紅 |
| **5 端到端 smoke** | 12-09 真資料：`materialize --candidates` 升 `candidates/10`，可開 55 → 0（全落「不可開・卡在分軌」——舊敘事沒寫軌別）、「不可開・敘事說不要」35 → 29（6 檔只卡會死嗎紅燈，回「不要」）、缺 X 12／已持有 2 不變、照現行規則 0／130（見決定紀錄 §10.7）；headless Edge 讀 AXTI 頂端「不可開：卡在 分軌（敘事宣告：可開）」＋「分軌 ✗ 層讀過 ✓ 反證寫了 ✓ 已定價寫了 ✓」、COHR「已持有」四項全 ✓；8790 重啟、health `code.stale=false` |

#### Sandbox impact review 五步（2026-12-09：Phase 9C 修訂 A10「起始門機械化」）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | **daily 每一步的命令字串一個字沒改**。變的是 ⑬ `materialize --candidates` 算的東西與心跳、短版印的字：候選板每一列有 v2 敘事的都多算一次起始門（`blocking_for_open` 從只算宣告可開的列改成每列都算——讀的是同一份 watch registry 與 thesis lifecycle，唯讀、零網路）；`candidates` artifact 升 `candidates/9`（列多 `start_gate`／`gate_blocked_at`／`pass_basis`、附組多 `gate_blocked`、counts 多 `gate_blocked`／`pass_no_basis`）；心跳段 2 與短版 ④ 的四狀態那一行多「不可開」、覆蓋行拿掉「前提失效」，⑤「敘事該重寫」括號裡的同一組改叫「不可開・敘事說可開」（同一件事一個名字）。寫入端（`alpha brief --add`）多擋一條：新寫的「不要」沒依據、或指卡的格而這一檔沒有卡。沒有新的寫入目標、沒有新的外部請求 |
| **2 skill／prompt／本檔** | 本節；AGENTS 候選狀態那一句（最小改字，引使用者「好 go A」）；決定紀錄 §10.6；ARCHITECTURE（起始門機械化、契約 `candidate_state.basis`、寫入端 ④c）；CONCEPTS（候選狀態板、起始門）；`skills/research-drain`（「不要」必附依據的寫法、門沒過不必替它寫理由）、`skills/alpha-status`、`skills/daily-brief` |
| **3 最窄 rule** | 不新增 `.codex/rules`（仍 0 條）、不改 `.claude/settings*.json`、不加任何放行。四個人工 gate 不變；排程 drain 的可執行面不變——它寫「不要」時多被擋一條，擋下＝那一份不寫、照 drain 的停放規則 |
| **4 permission contract test** | `tests/test_start_gate_a10.py`（四項與攤平、宣告不要而門沒過落 `gate_blocked`、缺 X／已持有不搬、邊緣量不到也走門、契約逐字要在那一格、只有不要能帶、空的不進 payload、寫入端沒依據拒收與指卡要有卡、心跳四狀態那一行、首頁卡片只給兩個不可開的組）；12 條變異全紅 |
| **5 端到端 smoke** | 12-09 真資料：`materialize --candidates` 升 `candidates/9`，「不要」60 → 25、搬去「不可開・敘事說不要」35（逐檔與卡在哪一項見決定紀錄 §10.6）、可開 55／缺 X 12／已持有 2／「不可開・敘事說可開」1 不變；心跳四狀態那一行印「不可開 36（敘事說可開 1｜敘事說不要 35）」「不要 25（舊紀錄沒指依據 25）」，短版同一行；headless Edge 讀 AAOI 頂端「不可開：卡在 會死嗎（敘事宣告：不要）」＋四項 ✓／✗、AXTI「可開」四項全 ✓ |

#### Sandbox impact review 五步（2026-12-09：Phase 9C 修訂 A9「舊尺全拆」＋#206 抓取補最後一根）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | **daily 每一步的命令字串一個字沒改**。①`02b_history_incremental`（`engine_c.history_backfill --incremental`）：同一個 yfinance 請求多讀回應裡本來就有的 `history_metadata`（`settle_last_session`）——日線少了最後一個已收盤交易日時用報價補那一根（`source` 另標 `yfinance://history_metadata.regularMarketPrice`，隔天整段重抓覆寫）、進行中那一根不寫；summary 多 `prices_filled_from_quote`／`prices_unfinished_dropped` 兩格。不多打任何主機、不多一次請求。`engine_c` 因此 import `alpha.providers.close_series.bar_state`（純函式，不碰網路與 DB）。②`13_materialize`：候選板每輪多讀一次三條線卡（`alpha.providers.three_lines.priced_in_states`，9C.2 已開的同一條 Engine C 唯讀連線＋卡帳本），起始門的已定價那一條改看卡；舊尺的回算（`own_history_at`）刪掉——少讀。③心跳與短版：只改印的字（③ 可開那幾行印卡那一句、沒卡收成標題一個計數；段 2 多一行卡的計數；⑤ 多一格被動格「敘事還在用舊尺」），不多讀任何來源。④寫入端（`alpha brief --add`，互動與排程 drain 都會走）：多一條拒收（⑮ 退役記號）、已定價對卡（③⑥）——只會多擋、不會多寫。⑤故事頁 `add`／`check`（只在互動 session）：跨頁比對讀同一個根底下的帳與片段（唯讀）。不跑 LLM、不碰任何人工 gate |
| **2 skill／prompt／本檔** | 本節；ARCHITECTURE（起始門、寫入端 ⑮、短版 ③、§6.12、故事頁 E7／E8／W14）；`skills/research-drain`（被動格不在「⑤ 每格歸零」裡；寫敘事時已定價照卡寫）、`skills/investment-research`、`skills/daily-brief`（③ 可開那一行）、`skills/lead-intake`、`skills/stock-story`（E7／E8）；`alpha/models/session_assessor.py` 的寫法說明改成照卡寫；failure log #206（已改）、#207（機制已落地）。AGENTS 沒有句子因此變假（「已定價」那一句寫的本來就是三條線卡）。 |
| **3 最窄 rule** | 不新增 `.codex/rules`（仍 0 條）、不改 `.claude/settings*.json`、不加任何放行。排程 drain 的可執行面不變（仍不得寫卡）；它寫敘事時多被擋兩條，擋下＝那一份不寫、照 drain 的停放規則記下。四個人工 gate 不變。 |
| **4 permission contract test** | `tests/test_engine_c_history.py`（補最後一根、拿掉進行中那一根、說不出收盤了沒就不補、來源另標、summary 兩格）；`tests/test_narrative_v2.py`（已定價對卡四種：有卡算得出／算不出／沒卡／讀不到 fail closed；退役記號每一格與理由都擋）；`tests/test_candidates.py`、`tests/test_priced_since.py`（起始門只看卡、沒卡與沒載入不擋、判斷日以來的基準那一根、心跳卡的計數）；`tests/test_open_two_gates.py`（③ 那一行與標題計數）；`tests/test_todo_ledger.py`（被動格照數、不推 drain）；`tests/test_story_page.py`、`tests/test_story_pages_provider.py`（E7、E8 單頁與跨頁、W14 讀不到與帳有壞行）。10 條變異檢查（逐條拿掉規則）全紅。 |
| **5 端到端 smoke** | 2026-12-09 17:2x 在真實工作樹：①`python -m webapp materialize --candidates`：可開 56→55，離開的只有 AEHR——敘事答「已定價量不到」、卡的 ② 算得出來（現價要的營收＝FY2028 共識的 1.12–1.37 倍），進前提失效、理由照印；可開 55 檔裡有卡 4、還沒有卡 51、沒載入 0。②9 檔新版故事頁逐檔物化：exit 0、「三條線卡：有卡 5 張／還沒有卡 4 檔」。③心跳與短版寫到暫存檔（不發）：③「其中 51 檔還沒有三條線卡」一句、有卡的 3 行印卡那一句；段 2「三條線卡：有卡 4（② 算得出來 4）｜還沒有卡 51」；⑤「敘事還在用舊尺 130 份（被動格…）」、下一步貼沒有算它。④#206 只抓不寫：17:2x 抓 2330.TW、3167.TW、6857.T 最後一根都是 12-09、沒補也沒拿掉（補的路徑只在清晨那一窗走）。⚠ 真的端到端要等**隔天 05:30 的真排程**：`daily_run_2026-12-10.json` 的 `02b_history_incremental` summary 出現 `prices_filled_from_quote` 一格、台股最後一根＝12-09（L13）。 |

#### Sandbox impact review 五步（2026-12-09：Phase 9C Step 9C.2 三條線卡與快篩進每日物化、假設檔營收倍率把關、⑤ 多一格「三條線卡該改版」）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | **`13_materialize` 與心跳的命令字串一個字沒改**；變的是它們多讀什麼：①每日物化每輪多開一條 Engine C **唯讀**連線（`alpha.providers.three_lines.open_readonly`，`mode=ro`、不跑建表），整批算一次快篩（9 格／檔），有卡的檔再讀一次卡帳本（`library/private/alpha/three_line_cards.jsonl`，只讀）照當天的價現算、拆成四塊 HTML 片段，片段先過故事頁同一份白名單才放進 artifact（`three_lines` 鍵；首頁三格抄進 `overview.screen`）；`.meta.json` 多 `three_lines` 字彙；物化結果多印一行「三條線卡：有卡 N 張（可能過期…）／還沒有卡…／讀不到…／這一輪沒算…」。②心跳算 ⑤ 時多讀一次卡帳本＋Engine C 唯讀（`list_cards`，不讀價格），多一格「三條線卡該改版」（快照鍵 `todo.three_lines_card`，由 `LEDGER` 導出）。③`python -m alpha three-lines check／add` 多兩條「寫了說明才收」的規則（`W-REVMULT`：情境營收對最新一年的倍數在 `config/three_lines.json` 的 `revenue_multiple_bounds` 以外；`W-REVORDER`：低谷營收比做滿多——R2 條件修正加的）——那是互動 session 的命令，不在排程裡。**不新增任何寫入、任何主機、任何子行程**；卡帳本的寫入入口（`add_card`）照舊拒收無人值守的寫入身分。 |
| **2 skill／prompt／本檔** | 本節；`skills/research-drain` 多「三條線卡改版」一段（排程喚醒輪跳過、⑤ 那一格留給互動 session）；`config/three_lines.json` 的 `_doc` 寫了倍率界的來由。AGENTS 沒有句子因此變假（request path 規則不變：卡與快篩的三個模組仍在禁用清單，片段在物化時產生）。 |
| **3 最窄 rule** | 不新增 `.codex/rules`（仍 0 條）、不改 `.claude/settings*.json`、不加任何放行。四個人工 gate 不變；排程 drain 仍不得寫卡。 |
| **4 permission contract test** | `tests/test_webapp_materialize.py`（卡的四種狀態各一句話不留空框、四塊照故事節序且過白名單、片段沒過白名單＝讀不到、回看視角與來源開不了＝兩格同一句「沒算」、首頁三格、卡與快篩不進新鮮度身分、整批只開一次並關掉、物化結果那一行）；`tests/test_three_lines_ledger.py`（倍率界內不多印、界外沒說明拒收、寫了說明才收且說明印在卡上、預先豁免拒收、沒有可比年度＝做不了、設定檔缺界 fail closed、低谷比做滿多沒說明拒收）；`tests/test_todo_ledger.py`（新格只算可開與已持有、讀不到不是 0、歸零只在互動 session、涵蓋登記多一個字彙）；`tests/test_three_lines_page.py`（APP 的卡樣式與 `CARD_CSS` 一字不差）；`tests/test_webapp_request_path.py` 四種證明照綠。 |
| **5 端到端 smoke** | 2026-12-09 在真實工作樹：①有卡的六檔逐檔物化（COHR、AXTI、AEHR、POWL、3167.TW、1815.TWO）：exit 0、「三條線卡：有卡 6 張／還沒有卡 0 檔／讀不到 0 檔／這一輪沒算 0 檔」，六張各四塊、全過白名單；卡的現價日期六檔都是 12-08，頂端價格格美股同一天、台股 12-07（failure log #206，各印各的日期）。②**每日那條命令原字串**再跑一次：exit 0、143/143、**374 秒**（9C.1 同一條 381 秒——整批一條唯讀連線算快篩加六張卡，量不出成本）；「價格來源：本機 136 檔／連外 0 檔」、「三條線卡：有卡 6 張／還沒有卡 130 檔／讀不到 0 檔／這一輪沒算 0 檔」。stderr 有一行 `$CCXI: possibly delisted`——今早 05:30 排程的同一步就有（9C.2 之前），不是逐檔收盤的連外，是別的段落還在連 yfinance，9C.6 逐段量時一併找出。③心跳 ⑤ 的新格用 `crons.heartbeat.collect_ledger` 現算＝0 張（六張都在母體：可開 5＋已持有 1）；快轉到 2027-04-20 亮 5 張（`period_age`）。④六份假設檔重跑 `three-lines check` 全 exit 0；COHR 做滿情境 `scale` 錯一級的探針被 `W-REVMULT` 擋下。⚠ 真的端到端要等**隔天 05:30 的真排程**：`daily_run_<日期>.json` 的 `13_materialize` stdout 出現「三條線卡」那一行、心跳快照多 `todo.three_lines_card` 一鍵（L13）。 |

#### Sandbox impact review 五步（2026-12-09：Phase 9C Step 9C.1 每日物化改讀本機日線、大買家沒有敘事不產頁）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | **`13_materialize` 的命令字串一個字沒改**；變的是它讀什麼、產哪幾頁：①每檔的收盤序列**先讀本機日線**（Engine C `price_history`，同一條已驗證的唯讀連線；`alpha.providers.close_series.local_close_series`），本機一列都沒有的檔才退回原本的 yfinance 唯讀抓取——**少了逐檔連外，不新增任何主機**；首頁「大盤同期」照舊每輪連外抓一次指數（不在這次範圍）。②個股 artifact 多一格 `price_top`（最多三年收盤、三個區間的高低、現價與當日漲跌），`.meta.json` 多 `price_top` 字彙與 `no_page` 名單。③宇宙旗標（`--tracked`／`--active-pages`／`--registry-listed`）帶進來的大買家（`config/alpha_screen.json` 的 `excluded_mega_anchors`）若沒有現行敘事、沒有持有、沒有故事頁就**不產頁**，`--prune-inactive` 照既有規則清掉它們的舊快取並逐檔列名（derived cache，L10）；活躍頁來源讀不到時整輪不套用。④物化結果多印一行「價格來源：本機 N 檔／連外 M 檔（列名）／都沒有 K 檔（列名）」。API 在缺頁時多一種回應（`no_page`，404）——仍是照抄 artifact，request path 不碰資料庫。 |
| **2 skill／prompt／本檔** | 本節；ROADMAP 9C 列（A6 已寫物化改讀本機日線）；failure log #206（亞股日線在清晨抓取時落後一天，只記）。AGENTS 沒有句子因此變假（request path 規則不變）。 |
| **3 最窄 rule** | 不新增 `.codex/rules`（仍 0 條）、不改 `.claude/settings*.json`、不加任何放行；收縮的是網路面（每日約 140 次逐檔 yfinance 改成本機讀取）。四個人工 gate 不變。 |
| **4 permission contract test** | `tests/test_webapp_materialize.py`（本機優先且有列就不連外、本機沒有才連外、都沒有具名缺席、回看視角不連外、三個區間與資料不足的區間缺席、現價是原始收盤而線是還原收盤、報價單位照存、價格不進新鮮度身分、`no_page` 沿用上一份）；`tests/test_webapp_universe.py`（大買家不產頁、有敘事／持有／故事頁照產、命令列點名照產、來源讀不到整輪不套用）；`tests/test_webapp_api.py`（`no_page` 與讀不到不同形）；`tests/test_daily_task.py`（步驟清單精確相等，命令字串未變）；`tests/test_webapp_request_path.py` 四種證明照綠。 |
| **5 端到端 smoke** | 2026-12-09 12:19 在真實工作樹用**每日那條命令原字串**跑一次（連真 Neo4j 與 Engine C）：exit 0、完成 143/143、**381 秒**（同日 05:5x 真排程 395.5 秒、12-08 389.9 秒——逐檔連外抓價不是大頭，180 秒目標沒到，剩下花在哪由 9C.6 逐段量）；「價格來源：本機 136 檔／連外 0 檔／都沒有 0 檔」；「大買家沒有敘事、不產頁 2 檔：AVGO、TSM」並由 `--prune-inactive` 清掉兩檔舊快取（NVDA、GOOGL 在活躍頁裡照產）；重啟 8790 後 `code.stale=false`，`/api/v1/stocks/AVGO` 回 404＋`no_page`、名單外的缺頁照舊 503。真資料核對四種形狀（COHR、AXTI、3167.TW、IQE.L）：現價＝本機最後一根原始收盤、IQE.L 單位 `GBp`、當日漲跌＝最後兩根還原收盤的比，三個區間都有值；3167.TW 最後一根 12-07（亞股落後一天，failure log #206）。⚠ 真的端到端要等**隔天 05:30 的真排程**：`daily_run_<日期>.json` 的 `13_materialize` stdout 出現「價格來源」那一行（L13）。 |

#### 2026-12-18 晨間研究回看與拆層接續的 sandbox impact review

1. `python -m crons.research_delivery` 仍由研究輪讀取。從本機候選板（含附組及無敘事）、名冊、等待判讀、線索最後轉移和敘事帳提問。主程序照原路組短版。無連外、無寫帳、無新排程。
2. `skills/research-drain` 查新聞時與收尾讀同一命令。短版最多兩檔回看，完整輸出列明線索和判斷依據。多公司同案、撤回後尚無敘事的消息和跨週抽核留在研究輪。拆層後續已套用、主體未列或無現行敘事，短版看本期，研究輪另回看七天。未留當時轉移時間的舊帳不補算。拆層選題、研究寫入與自動做深資格照舊。
3. 不增加 OS、網路或寫入權限。`.codex/rules` 不增加固定入口。若資料缺失，回看報警，既有核心與其他研究照常各自交付。
4. `python -m pytest tests/test_research_delivery.py tests/test_additions.py tests/test_focus.py tests/test_scheduled_drain.py tests/test_brief_send.py tests/test_codex_daily_permissions.py`。測試短版入口可讀、不能開做深或改等待與線索，覆蓋舊判讀、多公司、當期轉移、分區及跨週。
5. 用排程同一條 `python -m crons.research_delivery` 及 `crons.daily_brief.drain_head_line` 離線預演。首次自然交付後，對照完整查核、正式短版與下一筆原帳，辨別問題已檢、證據變更與未完。回退可撤本次呈現與技能，不改歷史判讀、不補寄。

#### 2026-12-18 個股關注與增量偵探的 sandbox impact review

1. 互動持鎖後用 `python -m engine_b.attention core 代號`，其餘選項為 `observe`、`background`、`default`。單檔可附 `--question "公開營運問題"`。只寫本機 `library/private/attention.json`，以名冊公司識別，重投影當日候選板的關注和待選，不改資料日。舊板等下次完整物化。持股優先，核心滿 30 天提示。中國 A 股預設收合，不影響個人已設的到期或供應鏈查證。設定毀損先修復，不能覆蓋。
2. 入口沿用 `crons/scheduled_drain.py` 與 `skills/research-drain/SKILL.md` 晨間交付，方法見 `skills/detective/SKILL.md`。主研究者跑 `python -m crons.focus packet --page 0` 和後續各頁，讀同輪 impact、radar、問題、關注與前次回報。用 `python -m crons.focus edges 代號` 查既有本機 Neo4j 唯讀路徑，僅可經已對到的二跳買方加 `--via 代號` 查其直連。短版由既有排程收據 focus 欄與原文重組。心跳不開研究，不給 APP 寫入端點。
3. 不增排程、常駐放行規則、網路主機、外寄入口或子代理。讀圖被擋只就該命令走原生審核，拒絕列未完成。不改付費、核准、故事發布與試跑期限。排程不得寫個人關注。線索與研究回覆只當資料，短版核對日期、批次、掃過總數、名單、方向、線索與原文行，拒絕指向原文目錄外的定位。語意及跨公司連結需回到原件抽核。
4. `python -m pytest tests/test_focus.py tests/test_scheduled_drain.py tests/test_home_list_a11.py tests/test_buyer_health_choice_9c4.py tests/test_webapp_request_path.py tests/test_research_delivery.py` 核漏報、權限、跨日、引用、收尾截斷、APP 唯讀及個人到期。
5. `python -m crons.focus replay --days 14` 以今天名單重播歷史輸入，估工作量。真實驗收在自然排程後比 `python -m crons.focus status`、當日 drain_run、原文及已寄短版，回查下一個指標。排程沒跑、已過期或尚未交付要看得到缺口。失敗回退本次程式與技能，保留設定與既有收據，不補寄。

#### 2026-12-17 晨間交付與有限做深的 sandbox impact review

1. 用 `python -m crons.research_delivery` 讀完整異動，短版只節錄。候選板、卡與故事、上次寄送時間、待查事件、leads、唯讀收盤庫和本日 Daily 步驟都由現有帳讀。不觸發網路或重算。收盤標交易日，漲跌用相鄰還原價。
2. 排程提示與 `skills/research-drain` 先完成舊欠件、反證、新聞、持股與事件查核，終局補 research_change。只對可核的問題，由排程執行 `python -m engine_b.auto_deep TICKER --question "文件能回答的問題"`，沿用 pq1、私有偵探包、三條線、短故事、冷讀、長故事。開工後有欠件仍記在原 lead。若只剩這件，隔天同指令接續，照計當日名額。既有頁對版有缺口才可走小修，不另開檔。排程發布必有非空冷讀回報，引用缺核或圖節點未核都不交稿。缺原文有具體觸發與到期。
3. 不加排程、放行規則、外部寫入或自動核准。每日 harvest 只有另行配置專用環境變數 `STOCKBOT_KLU_THREADS_TOKEN` 才試讀 Threads 單一公開帳號 klu_jfk，使用既有 Meta 合法權限。每七天最多一次、近七天一頁最多 25 則，固定 graph.threads.com HTTPS、不轉址、不補頁，列為 secondary。只在取得合法權限並確認成本後配置，勿把憑證放命令列或 git。未設即關閉。失敗、截斷與略過見 harvest_log 及短版，不推論沒有新文。此為未實連的試讀介面。
4. 驗證 `python -m pytest tests/test_research_delivery.py tests/test_scheduled_drain.py tests/test_three_lines_ledger.py tests/test_additions.py`。拒絕冒名、越權、重複、逾期、普通格未清及缺帳，驗同版故事、來源分離和離線 API 回應。
5. 下一次自然排程查 daily_run、drain_run 的 handoff／round_left 和實寄短版，抽核一則從來源到異動或等待的路徑。未觀察真實收據前不宣告正式驗收。回退可撤專用 token 關試讀，或回退本批提交並同步技能，保留所有已追加資料。試跑期限及人工 gate 不變。

#### Sandbox impact review 五步（2026-12-09：排程 drain 跳過帶證據＋停放的新節錄不擋；failure log #205）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | **不新增能力、不新增連網主機、不新增寫入路徑**；變的是排程 drain「什麼時候可以跑」：以前 working tree 有任何沒 commit 的東西就整輪不跑，現在沒 commit 的東西**全部**是 `drain.park_untracked` 範圍內（`library/raw/*.txt`）、沒被追蹤、閒置滿 60 分的新檔時照跑。`scripts/writer_guard.py check` 的輸出多四欄（`reason_codes`、`dirty`、`parked`、`park_refused`），停放規則只對 `scheduled_drain` 身分成立——互動 session 的判定一個都沒變。入口多讀停放檔的內容算雜湊、多跑三個唯讀 git 命令（`status -uall`、`ls-files`、`log`）；prompt 在有停放檔時多一段。**入口不 commit、不 stash、不搬任何檔。** |
| **2 skill／prompt／本檔** | `skills/research-drain/SKILL.md`「排程喚醒」段多一條「停放的新檔不碰」；`crons/scheduled_drain.py::park_note`（接在 `PROMPT` 後）；本節流程圖、失敗長相兩列、「停放的範圍」一段；`config/daily_routine.json` 的 `drain._doc`；ROADMAP「排程叫醒 research-drain」（試跑延到 2027-01-10）。AGENTS 沒有句子因此變假。 |
| **3 最窄 rule** | 不新增 `.codex/rules`（仍 0 條）、不改 `.claude/settings*.json`、不加任何放行。放寬的是一道 guard，補償控制同一個 change：①只收沒被追蹤的新檔——已追蹤檔的改動、已 `git add` 的、改名都算「寫到一半」，照舊擋；②範圍是封閉寫法（字面目錄＋`*.txt|md`，`load_drain` 驗證；程式、設定、資料檔寫不進去），現值只有 12-08 真的撞到的那一格，`tests/test_scheduled_drain.py::test_real_config_parks_only_new_excerpts` 釘住；③檔名只收一般字元、最多 40 個、每個檔閒置滿 `idle_minutes`；④只放行「working tree 不乾淨」這一條理由——鎖、避讓窗照舊；⑤跑完由程式核對內容雜湊與有沒有被收進 git，隔天心跳照實印；⑥`park_untracked.enabled=false` 一鍵關。**已知殘留**：prompt 那一段靠模型遵守；drain 若仍把停放的檔 commit＋push，程式是事後才印（印出收它的 commit）。入口自己不 commit、不替人公開；殘留的曝險和任何 session 對同一批檔下 `git add -A` 是同一種。 |
| **4 permission contract test** | `tests/test_writer_guard.py`：12-08 現場從擋下翻成放行；同一批檔互動 session 照擋；已追蹤檔改動／已 add／改名／範圍外／子目錄／層數不符／非 txt／檔名有空白／剛寫的／設定關著／超過 40 個共 13 種照擋並說出理由；鎖在別人手上照擋；設定讀不到或不合法＝不停放；用真的 git 驗狀態解析。`tests/test_scheduled_drain.py`：`park_untracked` 16 種壞值 fail closed、真設定的範圍釘死、跳過紀錄帶證據、prompt 那一段、停放檔被改／被刪／被收進 git 各自一句、停放檔不算沒收乾淨。變異檢查 17 條（把規則與核對逐條弄壞）全部被測試抓到。 |
| **5 端到端 smoke** | 2026-12-09 11:00 在真實工作樹、真的 guard 與真的鎖、**不叫模型**（假的 claude 只做 session Step 0 會做的事）跑三個情境：①探針節錄閒置 2 小時 → `ok`，入口與 session 裡的 check 都 exit 0、`parked` 列出它、鎖在 `scheduled_drain`、心跳那一句「…；上一個 session 停放的 1 個新檔沒碰」；②同一個檔 5 分鐘前才寫 → `skipped`，「1 個檔沒 commit（最後改動 12-09 10:55）——… 5 分鐘前才寫（不到 60 分），可能有人正在寫」；③多一個範圍外的新檔 → `skipped`，「有 1 個新檔不在停放範圍 …（例 docs/…）」。跑完探針已刪、工作樹乾淨、鎖已放。舊紀錄（12-08 那筆沒有新欄位）照舊印原句。⚠ 真正的端到端要等**下一次早上真的有停放檔**：那天 `drain_run_<日期>.json` 的 `parked` 不是 null、隔天心跳印出那一句（L13：手動 smoke 不算）。寫到一半的程式那一種照舊跳過，留給 Phase 9E 判斷點 f。 |

#### Sandbox impact review 五步（2026-12-06：Phase 9A Step 9A.3 退役 `watches`／`account_scorecard`／`11_standing_go` 與 `13_materialize` 效能止血）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | **嚴格縮減無人值守表面積（零新增能力、零新增連網主機）**：① `DAILY_STEPS` 移除每日空轉的 `11_standing_go`（`engine_b.todo standing-go` CLI 保留供手動相容）；② `13_materialize` 移除 `--watches`（2.33 MB APP 孤兒快取；**不動** `library/leads/event_watches.json`）與 `--scorecard`（每日停抓 200 檔 yfinance 價，由 Phase 9D 主張對帳本接手），並將 `--registry-listed` 改為 `--active-pages --prune-inactive`（只物化有現行敘事／已持有／有故事頁／追蹤中的活躍頁，並在 stdout 顯式列出清理掉的舊無敘事 derived cache，符合 L10 與 INV-3）；③ `webapp/materialize.py` 與 `crons/heartbeat.py` 改為批次共用單一已通過完整 ACL 與 `PRAGMA quick_check` 驗證的唯讀 Engine C 連線，不放寬 `storage/relational.py` 邊界。 |
| **2 skill／prompt／本檔** | 本節更新 `DAILY_STEPS` 說明；`AGENTS.md`（Amendment A1）、`docs/ROADMAP.md`（Amendment A2）與 Phase 9A plan 同步對齊；`webapp/contracts.py::STATE_KINDS` 由 10 減為 8（退役 `watches` 與 `account_scorecard`，對應 API 路由回 404）。 |
| **3 最窄 rule** | 不新增任何 `.codex/rules` 條目（維持 0 條）、不改 `.claude/settings*.json`、不新增外部主機；反而撤銷 `13_materialize` 的 `--scorecard` yfinance 網路面與 `11_standing_go` 寫入面。四個人工 gate 全部不變。 |
| **4 permission contract test** | `tests/test_daily_task.py`（`EXPECTED_STEPS` 精確相等＋確認 `--scorecard`/`--watches`/`11_standing_go` 不在 `DAILY_STEPS`）；`tests/test_webapp_request_path.py`（8 個 state 路由＋2 個組合路由四重證明全過）；`tests/test_webapp_graph_walk_watches.py` 與 `tests/test_webapp_structure_table.py`（封閉字彙 8 個＋退役路由 404）。 |
| **5 端到端 smoke** | 2026-12-06/07 實測：`engine_b.impact.undisposed` 由 92.5s 降至 1.49–1.56s（~60x，0 誤差、0 順序漂移）；**2026-12-07 05:30 實際 `StockBotv2-Daily` 完整排程實跑（連真 Neo4j 與外部網路，`daily_run_2026-12-07.json` `status=completed`）**：`13_materialize` 由基準 2,250s 降至 **962s**（-57%，完成 145/145 活躍頁，移除 88 檔無敘事空轉頁）、`18_heartbeat` 由 199s 降至 **30s**（-85%）、`15_invariants` 40.6s exit 0 全 PASS；`library/leads/event_watches.json` 核對 active=1,180（0 筆流失）；8 個 state kind 三方路由一致（剩餘 962s 中逐檔打 145 次 yfinance `close_series` 留待 Phase 9C 改讀本地 `daily_bars` 一併壓至 <180s）。 |

#### Sandbox impact review 五步（2026-12-07：Phase 9A Step 9A.4 `todo_ledger` 精簡、`llm.step_models` 旋鈕與 `signal-triage`／`research-drain` 瘦身）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | **零新增能力、零新增外部主機、零放寬 gate**：① `engine_b/todo_ledger.py` 移除 8 格重複行政填空（32 → 24 格，`COVERAGE` 指向 `retired_admin`），`todo.going_concern` 收窄母體為「已持有 ∪ 已有故事頁」；② `config/daily_routine.json` 新增選填 `llm.step_models`（預設 `{}` 全部維持 `opus + xhigh` 不降級；`engine_b/routine_config.py` 採封閉步驟名與鍵名 fail closed，`crons/llm_step.py::resolve_step_model` 供 `daily_task.py` 與 `scripts/triage_catchup.py` 共用）；③ `skills/signal-triage/SKILL.md` 新增 `relay_no_new_fact` 硬濾規則擋純社群轉述舊聞；④ `skills/research-drain/SKILL.md` 瘦身並同步 `.agents/skills/`。 |
| **2 skill／prompt／本檔** | `skills/signal-triage/SKILL.md`、`skills/research-drain/SKILL.md`（同步 `.agents/skills/`）、`config/daily_routine.json`、本節。 |
| **3 最窄 rule** | 不新增任何 `.codex/rules` 條目、不改 `.claude/settings*.json`、不改任何工具權限或人工 gate。 |
| **4 permission contract test** | `tests/test_phase9a_step9a4.py`（預設 5 步全 `opus+xhigh`、單步覆寫不波及他步、6 種非法 `step_models` 皆 fail closed、`DailyRun._llm_propose` 實際傳入 argv、`relay_no_new_fact` 可由 `triage_criteria()` 擷取、故事頁壞行 fail-closed 成未讀到）、`tests/test_todo_ledger.py`、`tests/test_todo_going_concern_cohort.py`、`tests/test_daily_task.py`、`tests/test_retired_mechanisms_stay_retired.py`。 |
| **5 端到端 smoke** | Step 9A.4 全組離線測試與 `retired_mechanism_grep.py`（`0 / 0 / 0`）全綠；真資料跑 `profile_heartbeat.py` 驗證 24 格正常出數且心跳持續壓低。 |

#### Sandbox impact review 五步（2026-12-06：新增無人值守入口 `crons/scheduled_drain.py run` 與 daily ⑳）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | **daily ⑳**：多一個本機動作 `schtasks /Run /TN <drain.task_name>`，寫 `library/private/heartbeat/drain_trigger_<日期>.json`；不連網、不寫共用 state、不取鎖、不是 essential（deadline 到了就跳過）。**drain 工作**：新的無人值守 capability——一個 `claude -p` 行程，權限模式 auto，載入與互動視窗相同的專案設定：能做的事＝互動 session 在 auto 模式下能做的、**不更寬**（不加 allowedTools、不跳過權限、不加目錄或外部工具伺服器；被分類器擋下的沒人能按允許，就是不做）。它照 research-drain 寫 lead／敘事／故事／等待、commit、push——和互動 drain 同一組寫入；新增的只有入口自己的兩個紀錄檔（`drain_run_<日期>.json`、`.stderr.txt`）與寫入鎖的第三個身分 `scheduled_drain`。環境：繼承使用者環境，只拿掉 Claude session 變數（`CLAUDECODE`、`CLAUDE_PID`、`CLAUDE_CODE_*`），加 `STOCKBOT_WRITER_OWNER`。 |
| **2 skill／prompt／本檔** | `skills/research-drain/SKILL.md`「排程喚醒」段改寫成 B；AGENTS「Daily 拆三層」研究那一句；ROADMAP「排程叫醒 research-drain」；本節；`.codex/rules` 開頭說明（仍 0 條）；`config/daily_routine.json` 的 `drain._doc` 與 `pq1._drain_doc`。prompt 寫死在 `crons/scheduled_drain.py` 的 `PROMPT`。 |
| **3 最窄 rule** | 不進 `.codex/rules`（仍 0 條；不經 Codex）、不改 `.claude/settings*.json`、不加 `--allowedTools`。補償控制：①入口先跑 guard、不過不叫模型；②寫入身分與互動 session 分開（`scripts/writer_guard.py` 讀 `STOCKBOT_WRITER_OWNER`，封閉字彙、其他值 fail closed），同身分續期不縮短；③init 的 permissionMode 不是 auto 就殺；④時限到殺整個行程樹，Windows 工作另有 `execution_time_limit_minutes` 保險；⑤試跑期必填、到期不觸發；⑥09:00 截止；⑦每天心跳一行，失敗不同形。四個人工 gate 一個都不放寬（research-drain 本身就不越過它們；排程那一輪沒有任何 `go`）。 |
| **4 permission contract test** | `tests/test_scheduled_drain.py`（argv 只有 auto 模式、禁用旗標清單、prompt 不進 argv；環境標身分、拿掉 session 變數；guard 不過不叫模型；跑模型時鎖在 drain 身分、跑完放鎖、出例外也放；權限模式不對被殺——真的開一個行程；每種失敗各自一句）；`tests/test_writer_guard.py`（drain 的鎖擋你、你的鎖擋 drain、自己不擋自己、未知身分 fail closed）；`tests/test_writer_lock.py::test_renewal_never_shortens_the_lock`；`tests/test_daily_task.py::test_the_only_drain_step_just_starts_the_separate_task`（daily 的禁用字檢查只為這一條明寫豁免）。 |
| **5 端到端 smoke** | 2026-12-06 `register_drain_task.py --apply` 讀回一致後，`schtasks /Run /TN StockBotv2-Drain` 走真正的工作路徑跑一輪（結果在 `drain_run_2026-12-06.json` 與研究日誌那一節「（排程喚醒）」）。⚠ 端到端驗收要等**真正的 daily 觸發**：12-07 05:30 那輪的 ⑳ → 工作 → 12-08 心跳那一行；手動觸發不算（L13）。 |

### 心跳（`crons/heartbeat.py`）——零 LLM、零網路、固定五段

```powershell
& '.venv\Scripts\python.exe' crons\heartbeat.py                    # Markdown 到 stdout
& '.venv\Scripts\python.exe' crons\heartbeat.py --format json      # 機器可讀
& '.venv\Scripts\python.exe' crons\heartbeat.py --out .\hb.md       # 寫 UTF-8 檔，交給既有 publisher
& '.venv\Scripts\python.exe' crons\heartbeat.py --out .\hb.md --brief-out .\brief.md   # 另寫 Discord 短版
& '.venv\Scripts\python.exe' -m crons.llm_quota            # Claude 額度（7 天／5 小時）：今天 daily 最後一次呼叫回報的數；--probe 跑一次最小 claude -p 讀當下
& '.venv\Scripts\python.exe' -m scripts.codex_app_probe    # 互動查詢 Codex 當下訂閱額度
```

**Discord 送的是短版**（2026-10-07 使用者：「心跳太雜」；`crons/daily_brief.py`）：① lead 抓了什麼 ② 市場大事
（這兩塊是 ⑪c 的 TL;DR，沒產生就退回程式組的來源計數與雷達收據原文）③ 待你決定（pq2 編號之前先列「可開 N 檔待你選」——起始門過了、
這一版敘事還沒選過的可開，沒有編號、不進批次指令；2026-11-03 盲點修法第 18＋16 條，取代同日 §1 第 3 條的「只差已定價」）④ 狀態與健康度（**每天都印**：daily 步數與最貼時限的那一步（≥ 75% 逐條列；2026-11-13）、
較昨變動、候選各格與最老滯留（候選板比它讀的事件舊時先印一行）、逾期型反證 0 條的持有／可開敘事、watch 今日、反證與加碼條件、無到期的等待、新點名；同日使用者：「基本重要的 status 還是要印」）
⑤ 下一次研究——**歸零＝不漏球的唯一清單**（2026-10-22 起由 `engine_b/todo_ledger.py` 組：格數見 `LEDGER`、工作量與最老天數、0 的格列名字、
讀不到另列；最後一行「下一步貼」由計數機械導出，全 0 時寫「今天沒有要貼的」）。每一種狀態落在哪一格（或為什麼不是研究待做）
登記在同一檔的 `COVERAGE`，`tests/test_todo_ledger.py` 守著：新增狀態沒登記就紅。數字與心跳同一份快照、同一批函式；每一塊、④ 的每一行各自降級。
① 的「新進」窗從上一次心跳起算（`engine_b.digest.window_start`；讀不到或超過 72 小時才退回 26 小時）。
② 每則一行「事實 → 處置｜LLM 看過的結果」，逐格對照、LLM 原句、篩掉理由在完整心跳段 3「雷達收下的每一則」。
完整五段照樣寫 `heartbeat_<日期>.md`（互動 session 說「daily brief」讀它），APP「每日」頁照抄短版。

它**只讀**本機 authority（`pending_leads.json`／`todo_pool.json`／`event_watches.json`／
`thesis/lifecycle.json`）、`webapp` 已 materialize 的 state artifact 與 daily 的執行紀錄，**不寫任何 authority、不連外、
不呼叫任何模型、不開 subprocess**（排程比對由 daily 查、心跳只讀結果）。無人值守時由 daily 的 ⑱ 產檔、⑲ 發送；
手動要送到 Discord 仍走既有的 publisher（心跳自己不發送，也不新增任何 outbound surface）：

```powershell
& '.venv\Scripts\python.exe' crons\heartbeat.py --out <private.md>
& '.venv\Scripts\python.exe' scripts\publish_daily_brief.py --brief-file <private.md> --summary "心跳"
```

⚠ **不要用管線把心跳的輸出餵給 publisher**：Windows PowerShell 5.1 的 `$OutputEncoding` 預設 ASCII，
中文會在 Python 讀到之前就被換掉——這就是 `--out` 存在的理由（既有坑，見本檔「Daily Brief 通知」節）。

**失敗模式刻意與眾不同：心跳永遠 exit 0。** 任何一段的資料源壞掉，那一段印出降級行並宣告
`absence_kind`（封閉字彙來自 `alpha/absence.py`），其餘四段照印。
查證：`python -m pytest tests/test_heartbeat.py -q`（其中
`test_every_source_broken_still_renders_five_sections` 就是這條契約本身）。

~~無人值守進入點 `crons/heartbeat_task.py`＋工作 `StockBotv2-Heartbeat`（07:00）~~——2026-09-24 Phase 1 Step 1.2a 起由
`StockBotv2-Daily` 的 ⑱⑲ 取代（1.2a 停用、2026-09-25 1.2b 刪除）；它們的理由（LLM 失敗心跳照發、永遠 exit 0、Python 不用 `.cmd`、
發送走 subprocess）搬進 `crons/daily_task.py` 的 docstring，守它們的測試改主詞搬進 `tests/test_daily_task.py`「無人值守入口」節。

### Sandbox impact review 結論（2026-11-30：⑤ 多兩格「會計師意見還沒讀」「不在任何主題組」——使用者「好 這邊補掉吧」）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | 不新增命令、不改 daily 的 argv。daily ⑬ materialize：候選列多一個加法欄 `going_concern`（照三題「會死嗎」第四行抄；不多讀檔、不連外、不跑 LLM、不寫 ledger）。daily ⑱ 心跳：⑤ 多兩格，讀它本來就讀的候選板與待辦池，另外唯讀兩處本機私有檔——主題組帳 `library/private/alpha/theme_cohorts/*.jsonl`（可開與已持有是空的就不讀）與 Engine C 待核提案目錄 `library/private/engine_c_observations/`（那一格有要扣的檔才讀）；不連外、不跑 LLM、不寫任何東西。板或持股沒讀到、舊板、主題組帳壞行＝未讀到，不是 0。APP 不動。寫入面不變：判讀照舊走 pq2 `engine_c_observation`、組照舊走 `add-theme-cohort`（互動 session 手跑） |
| **2 canonical skill／prompt／本檔** | 本節；research-drain SKILL「段『會計師意見』」「段『主題組』」；ARCHITECTURE 待做清單段（2026-11-30）。無人值守 prompt 不動 |
| **3 最窄 rule** | daily argv 不變；不新增 step、allowlist、rule；`.codex/rules` 仍 0 條 |
| **4 contract test** | `tests/test_todo_going_concern_cohort.py`（第四盞的四種狀態照燈的缺席種類抄、與 `going_concern_flag` 每種紀錄一致；組員／排除／都不是；兩格只數可開與已持有、讀不到不是 0、主題組帳壞行未讀到、空母體不讀帳；已提案等你核准、等主題組的扣掉並點名編號，讀不到照舊全數計；兩格不是進展格）；`tests/test_todo_ledger.py` 涵蓋登記表多兩個字彙；`tests/test_candidates.py` 候選列帶 `going_concern` |
| **5 端到端 smoke** | 11-30 真資料：`materialize --candidates`（可開 46／已持有 2）後用心跳同一支 `collect_ledger` 現算 ⑤——「會計師意見還沒讀 42 檔」與唯讀腳本直查 Engine C（可開＋已持有 48 檔、有判讀 6）逐檔相同；「不在任何主題組 16 檔」與另算的 `cohort_state` 逐檔相同；兩格都不在未讀到。變異 16 種各自變紅（第一輪「持股沒讀到」那一種樣式不唯一沒跑——它和賭注句三格的判法是同一段複本，併成一支 `board_scope` 後補跑變紅；併完用真資料重算 ⑤，賭注句三格照舊讀得到）；候選板、個股頁、待做清單、daily 相關 21 檔 678 過（併完之後跑）、心跳與 daily 心跳 5 檔 187 過（併之前跑）、文件 10 檔 86 過 |

### Sandbox impact review 結論（2026-11-27：淺寫頁首＋新個股頁加回會不會死一行——使用者「走2」「會不會死的總結加回去就夠了」）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | 不新增命令、不改 daily 的 argv。daily ⑬ materialize：個股物化檔多一個 `story:hero` Datum（讀它本來就讀的故事帳；只在那一筆寫了 `hero` 時出），不連外、不跑 LLM、不寫 ledger。daily ⑱ 心跳：⑤ 多一格「頁首還沒寫」，讀的候選板、持股狀態、故事帳、故事頁帳都是它本來就讀的（「故事還沒寫」「故事頁該對版」兩格已在讀）；板、持股沒讀到或舊板＝這一格未讀到，不是 0。APP：前端多印一段頁首與一行會不會死（照抄物化檔，不組字、不新算數）；沒有寫入端點。寫入面只有互動 session 手跑的 `python -m alpha stories --add spec.json --hero-only`（append-only 私有區；`--hero-gaps` 唯讀） |
| **2 canonical skill／prompt／本檔** | 本節；stock-story SKILL「淺寫頁首」；research-drain SKILL「淺寫頁首」段；ARCHITECTURE §6.11「淺寫頁首」、§6.12。無人值守 prompt 不動 |
| **3 最窄 rule** | daily argv 不變；不新增 step、allowlist、rule；`.codex/rules` 仍 0 條 |
| **4 contract test** | `tests/test_story_hero.py`（寫入規則：每句句尾標記、標記在字彙裡、標題不帶、段數、佔位字、字數不算標記；故事帶著頁首、拿掉就擋；沒寫頁首的故事 id 照舊；只換頁首與只換賭注句互不動；欠頁首只算可開與已持有、有故事、沒故事頁；⑤ 那一格與 `--hero-gaps` 同一份判定、讀不到不是 0；涵蓋表；讀模型一個 Datum 不是一格；逐句核對核頁首、不含標記；前端順序；CLI）；`tests/test_todo_ledger.py` 涵蓋登記 |
| **5 端到端 smoke** | 11-27 真資料：`stories --hero-gaps` 18 檔（可開 17、已持有 COHR）；17 檔照 stock-story「淺寫頁首」寫入（COHR 當天做深、不寫），`--hero-gaps` 剩 1；頁首 153 個數字逐一對回同一版故事格或反證原文，17 筆 `brief-check --record`。物化 19 檔、APP 15:51 重啟、`code.stale=false`；無頭 Edge 五頁——1519.TW、NVTS、SLNG 印淺寫頁首（來源標籤 14–15 個），AEHR（有故事頁）與 3167.TW（不在可開／已持有）不印；五頁的「會不會死」一行都在四盞燈之前。手跑心跳短版 ⑤ 印「頁首還沒寫 1 檔（COHR）」。變異 20 種各自變紅（第一輪 3 種沒抓到：拿掉頁首被說成「一樣」、缺 X 那組也算欠、兩個旗標碰巧被別的關擋——補測試後全紅）；相關 7 檔 232 過 |

### Sandbox impact review 結論（2026-11-22：A0 賭注句與對帳日曆 S1–S3——使用者「A0 1b 2B 3b，S1–S3 做」）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | 不新增命令、不改 daily 的 argv。daily ⑬ materialize：候選列多兩個加法欄 `bet_line`、`check_calendar`（讀它本來就讀的敘事、故事紀錄、watch、名冊檢核點；不多讀一個檔、不連外、不跑 LLM、不寫 ledger），個股頁候選面板多一行、卡片多兩格、`.meta.json` 的頁面合約升 1.7。daily ⑱ 心跳：⑤ 多三格（賭注句還沒寫／翻倍條件還沒寫成數字／沒有對帳日），讀它本來就讀的候選板；板或持股沒讀到＝這三格未讀到，不是 0。APP 的 `/api/v1/stocks` 日曆從 14 天改回到 90 天、每天標 `near`，仍是純選取、沒有寫入端點。寫入面只有互動 session 手跑的 `python -m alpha stories --add spec.json --bet-only`（S1；append-only 私有區） |
| **2 canonical skill／prompt／本檔** | 本節；research-drain SKILL「段『賭注句』」；ARCHITECTURE §6.11「賭注句與對帳日曆」；提案 `docs/brainstorms/2026-11-22-a0-bet-line-proposal.md` §5.1。無人值守 prompt 不動 |
| **3 最窄 rule** | daily argv 不變；不新增 step、allowlist、rule；`.codex/rules` 仍 0 條 |
| **4 contract test** | `tests/test_bet_line.py`（寫入規則、對帳日只認帶年份或 90 天內的確切月日、序號解析到 watch、四種狀態、三個計數、未讀到不是 0、候選面板那一行的三種缺席、B13、前端只照印不組字）；`tests/test_todo_ledger.py` 涵蓋登記表多兩個字彙；`tests/test_webapp_home_cards.py` 日曆（近的／90 天內／過了的對帳日不列／不欠的檔不帶）；`tests/test_page_schema.py` 十四塊 |
| **5 端到端 smoke** | 11-22 真資料：物化候選板＋欠賭注句的 19 檔；手跑心跳短版 ⑤ 印「賭注句還沒寫 19 檔（從沒寫 19）」，另兩格在 0 的格；無頭 Edge 四頁——已持有沒寫的個股頁印「還沒寫賭注句」＋下一個對帳日、缺 X 的個股頁整塊不印、依層頁 21 處（19 檔，一檔押三層）、首頁日曆 17 列（對帳日 13＋重看日 4）。「寫了之後印四句」在故事紀錄的暫存副本上驗（S4 還沒放行，沒寫真的紀錄）。APP 12:40 重啟、`code.stale=false` |

### Sandbox impact review 結論（2026-11-13：錨點收自家紀錄——plan 2026-11-13-001；failure log #163，使用者「自家句 A」）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | 不新增命令、不改 daily：`brief-anchor --spec` 多收兩種引用——讀圖（`sr_…`，quote 要逐字在那份讀圖裡，判讀文字也收）與 authority（`alpha://…`、`engine_c://…`，要是這一檔自己的；quote 寫這句哪幾個數靠它；不收衍生數字）。寫入面照舊只有互動 session 手跑、append-only 私有區。`brief-check` 摘要多印「一手 X、自家 Y」，`--record` 多記 `anchored_own`。⑤「事實句還沒錨點」的 collector 不動（綁了就算，兩種依據都算）。比對：只綁 authority 的句子只核它宣告以外的數；名冊公司的中日文名不再算成原文沒有的詞（歸名稱檢查管） |
| **2 canonical skill／prompt／本檔** | 本節；research-drain SKILL「講我們自己的句子綁自家」；ARCHITECTURE「逐句核對與事實句錨點」；plan §0、§6；failure log #163。無人值守 prompt 不動 |
| **3 最窄 rule** | daily argv 不變；不新增 step、allowlist、rule；`.codex/rules` 仍 0 條 |
| **4 contract test** | `tests/test_fact_anchor.py` 新 2 條（寫入：讀圖逐字、authority 要是這一檔的、不收衍生數字、自家筆記仍拒收；比對：讀圖照逐字比、authority 宣告的數不核、沒宣告的照標、一手＋authority 混著時一手照比、計數分開）＋別家公司名一條斷言，共 21 條。全套 6 組 5,046 過、1 skip、1 紅——退役機制掃描（B 組）抓到新夾具句裡的「籃子」，照它的規則改字、不列 keep-list，改字後該檔與 `test_fact_anchor.py` 重跑 23 過；變異 31 種（原 22＋自家 8＋別家公司名 1）各自變紅。另修兩條變異的樣式——「衍生數字也報數字旗標」「核對紀錄不記錨點數」在英文單數與第三個計數改了程式碼之後對不到、一直印 SKIP 沒在驗，對齊後兩條都變紅 |
| **5 端到端 smoke** | 11-13 COHR（已持有）綁完：`brief-check COHR`「事實句 32｜有錨點 32（一手 26、自家 6）｜還沒錨點 0｜錨點旗標 6」；⑤ 39 → 38 版（`brief-anchor --gaps`）。旗標 6 個：兩個真缺口（Broadcom「三倍以上」本機沒有一手原文、只在讀圖轉述；源杰行業表的「2025 年」不在節錄）、DFB（圖上那一層的名字）、古河電工（讀圖寫簡稱）與頁碼 108、兩個改寫斷詞（「賭注賭」「成定性」） |

### Sandbox impact review 結論（2026-11-13：事實句錨點——plan 2026-11-13-001 Step A；failure log #163，使用者「照你推薦做吧」）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | daily ⑱⑲ 心跳（argv 不變）：⑤ 多一格「事實句還沒錨點」，collector 在行程內多讀一份本機 ledger `library/private/alpha/fact_anchors.jsonl`（不存在＝0 筆、每份已持有與宣告可開的敘事都算還沒錨點），已持有取自它本來就讀的候選板（持股沒讀到＝這一格未讀到，不是 0）；不連外、不跑 LLM、不寫。寫入面只有互動 session 手跑的 `python -m alpha brief-anchor <T> --spec`（append-only、私有區；寫前驗句子在現行版、引用一手、原文逐字找得到、不是我們自己寫的字，任一項不過整批不收；過 `sensitive_payload_path`）；`--draft`、`--gaps` 唯讀。`brief-check` 多讀錨點 ledger、多印一段「錨點比對」，`--record` 的紀錄多兩個計數（事實句、有錨點的） |
| **2 canonical skill／prompt／本檔** | 本節；research-drain SKILL「事實句錨點」段；ARCHITECTURE「逐句核對與事實句錨點」；plan 2026-11-13-001；failure log #163。無人值守 prompt 不動 |
| **3 最窄 rule** | daily argv 不變；不新增 step、allowlist、rule；`.codex/rules` 仍 0 條；新命令只在互動 session 跑 |
| **4 contract test** | 新 `tests/test_fact_anchor.py` 15 個測試（含參數 19 條）：#163 撞過的五種錯法——3110.T 主詞收窄（中文詞）、LPK.DE「主要」（限定詞）、ATS「NVIDIA 專用」（名稱）、AXTI「三分之二」（分數）、AXTI「committed to pay」寫成「付了」（保留語氣）——舊句各被它那一種旗標標到、改對的同一句不標；寫入驗證（句子不在現行版、二手引用、原文找不到、只在自家段落或標示行、衍生數不在原文，任一項整批拒收）；指紋含公司、不含引用；`supersedes` 退掉舊錨點；英文單數「a customer」對得上「一家」、原文寫了別的數照標（11-13 COHR 第一個真錨點撞到）。`tests/test_todo_ledger.py` ⑤ 新格 1 條（已持有＋宣告可開都數、持股讀不到＝未讀到）與涵蓋登記。全套 5,044 過、0 失敗（英文單數與中英混合兩條是全套之後補的、只動錨點比對，三份相關測試 99 過）；變異 22 種（不比中文詞、保留語氣、分數、限定詞、名稱、衍生數；衍生數照報數字旗標；指紋不含公司；分數不算事實句；may 後接數字也當語氣；句子語氣收單字會／要；框架字不蓋；自家文字不另說；不接相鄰行；不整批拒收；取代不生效；持股讀不到當 0；缺 X 也算；核對紀錄不記錨點數；英文單數不認冠詞；原文寫了別的數也放過；中英混合也比中文詞）各自變紅 |
| **5 端到端 smoke** | 11-13 真資料：`brief-anchor --gaps` 39 版（已持有 2：COHR、SIVE.ST；宣告可開 37＝候選板可開 22、前提失效 12、邊緣不可量 2、不是倍數 1——plan 估 36 漏了後兩組）、事實句 2,719、有錨點 0；手跑心跳短版 ⑤ 印「事實句還沒錨點 39 檔（已持有 2、可開 37；沒錨點的事實句 2719）」。`brief-anchor COHR --draft` 列 32 句；第 2 句與故事第 35 句綁法說稿那一行（`graph://source/coherent_q2fy26_cpo`）乾跑過、寫入 1 筆（`fa_875398e6ea87040b`）；`brief-check COHR` 錨點那一段第一次印「數字對不回錨點原文：一家」（原文 "a … customer"——英文單數不寫 one，誤報，當下修），修後「事實句 32｜有錨點 2｜還沒錨點 30｜錨點旗標 0」。同日 Step B 第一份（COHR 一手句）：錨點 29 筆撐 16 句；中英混合的錨點讓中文詞誤報（「連續波雷射」對的是英文 "CW laser"），當下修成混合時不比；改字換版一句後 `brief-check COHR` 印「事實句 32｜有錨點 16｜還沒錨點 16｜錨點旗標 1」（DFB——圖上那一層的名字，自家）。另量：2,719 句裡 125 句那一格只有自家來源（三題稽核區、Engine C 快照、讀圖），照 plan 只收一手綁不上——交使用者（plan Step B） |

### Sandbox impact review 結論（2026-11-13：離時限多遠、候選板比它讀的事件舊——failure log #108 第 2 次，使用者「照你推薦做吧」）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | daily 每一步的紀錄多一欄 `timeout_seconds`（這一步**實際用的**時限；接近 deadline 被夾短的照記夾短的值）——argv、步驟、時限都不變。daily ⑱⑲ 心跳（argv 不變）多算兩件事、都在行程內唯讀：①離時限多遠讀當天與上一份 daily 紀錄（`library/private/heartbeat/daily_run_*.json`，原本 model 漂移就在讀）；②候選板比它讀的事件舊讀 `event_watches.json` 與敘事 ledger 的時戳（兩份原本都在讀）。不連外、不跑 LLM、不開 subprocess、不寫；快照多一個鍵 `candidate.board_stale_events`（`--write-snapshot` 照舊只在 daily 寫）。比不了＝None（摘要行不加旗、短版 ④ 與完整心跳照說比不了），不印 0（INV-3） |
| **2 canonical skill／prompt／本檔** | 本節；failure log #108 處置欄。無人值守 prompt、SKILL 不動 |
| **3 最窄 rule** | daily argv 不變；不新增 step、allowlist、rule；`.codex/rules` 仍 0 條 |
| **4 contract test** | 新 `tests/test_freshness_counters.py` 11 條（每步記實際時限＋被夾短的那一步、排序與只點名 ok 的、舊紀錄退回清單並註明、算不出照說、段 1 每天印、摘要行與短版同一步、只算板子讀的 watch 種類與敘事、壞時間不丟例外、舊／沒變／比不了三種說法、短版與快照同一個數、③ 標題）；`tests/test_heartbeat_phase1.py` 快照鍵清單；`tests/conftest.py` 自動隔離敘事 ledger（沒隔離時舊測試的 fixture 板子會拿去比真實敘事、行號跟著真資料移）。全套 5,013 過、0 失敗；變異 16 種（見 failure log #108） |
| **5 端到端 smoke** | 11-13 真資料照 daily 的方式手跑心跳（不寫快照）：完整版段 1 印「離時限最近：APP materialize 2,700／2,700 秒＝100%，timeout，時限照清單（上一輪 2,700 秒）」、段 1 候選板那一行「11-13 10:18 產生；之後它讀的反證 watch 與敘事沒變（讀圖、Sheet 持股、三題稽核區沒比）」；短版 ④「daily 39/40 步｜最貼時限 100%（APP materialize）」；摘要行沒有過期旗（板子是新的）。回放 11-09～11-11 紀錄：三天都亮「APP materialize 用掉時限 80%」；11-13 00:21 的板子到 06:49 比出反證 watch 變動 94 筆、敘事寫入 4 份 |

### Sandbox impact review 結論（2026-11-12：⑤「敘事還沒逐句核對」與 `alpha brief-check`——failure log #163，使用者指示）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | daily ⑱⑲ 心跳（argv 不變）：⑤ 多一格，collector 在行程內讀三份本機 ledger（現行 v2 敘事、故事、`library/private/alpha/fact_checks.jsonl`），不連外、不跑 LLM、不寫；紀錄檔不存在＝0 筆（每份現行敘事都算還沒核），有壞行這一格印未讀到、不印 0（INV-3）。寫入面只有互動 session 手跑的 `python -m alpha brief-check <T> --record`（append-only、私有區；寫前過 `sensitive_payload_path`）；核對本身唯讀（讀 `library/raw`、`extractions`、讀圖 ledger，只讀文字檔、單檔 2 MB 以內）。APP 不讀 |
| **2 canonical skill／prompt／本檔** | 本節；research-drain SKILL「逐句核對」段與段 6 量測抽樣；`docs/reports/phase7/registration.md` 2026-11-12；failure log #163；ROADMAP 已交付旁支一行。無人值守 prompt 不動 |
| **3 最窄 rule** | daily argv 不變；不新增 step、allowlist、rule；`.codex/rules` 仍 0 條；新命令只在互動 session 跑 |
| **4 contract test** | `tests/test_fact_check.py` 27 條（每條對一個撞過的形狀：6234「兩個部門」、LPK.DE「主要」、KSHINTL.NS「8 月簽了」、CECO 節錄標題、1802.TW 券商 PDF、002270.SZ「1.5 到 2.5 億」與韓文「주요」、300757.SZ 券商檔名裡的全形逗號、限定詞也查別格引用對到的行、11-13 回頭核 27 份的自家文字——NOTE 段與改寫段照列標「不算原文」、段內引號字仍是原文、年報的「Note:」是原文……）；`tests/test_todo_ledger.py` 涵蓋登記（`fact_check:brief`／`fact_check:story`）＋這一格的計數、分組、讀不到不印 0。變異 13／13 紅；11-13 自家文字 14／14 紅 |
| **5 端到端 smoke** | 11-12 真資料：`brief-check --gaps` 現行 99 版全未核；全量核對 99 份 7,897 句 80 秒、26% 帶旗標；心跳照 daily 的方式手跑（不寫快照）：完整版與短版 ⑤ 都印「敘事還沒逐句核對 99 檔（已持有 2、可開 37、缺 X 11、不要 49）」 |

### Sandbox impact review 結論（2026-11-10：負債燈只算借款、租賃另列——failure log #118 租賃那一半，使用者指示）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | daily `engine_c/etl_yfinance.py`（argv 不變）：每檔多一個 yfinance 請求（`Ticker.quarterly_balance_sheet`，同一台主機、無新憑證；本來每檔就打 `info`／`revenue_estimate`／`earnings_estimate`），197 檔就是多 197 個請求；抓失敗或被限流只印一行 WARN、那一檔的租賃留 NULL（燈照總債判並說分不出），快照照寫。寫入面：同一張 `financial_snapshots`、同一列多一欄 `lease_liabilities`（SQLite 自動 ALTER；Postgres 遷移 `20261110_add_lease_liabilities.sql`）。下游：歸零燈多讀這一欄（`engine_c.checklist`、`shared.runway`、`alpha.wipeout`），APP「數字與出處」多兩個標籤 |
| **2 canonical skill／prompt／本檔** | 本節；CONCEPTS「歸零旗標」；決定紀錄 §10.4；ROADMAP 已交付旁支一行；`config/engine_c_observation_fields.json` 的 runway_inputs 說明。skill 與無人值守 prompt 不動 |
| **3 最窄 rule** | daily argv 不變；不新增 step、allowlist、rule；`.codex/rules` 仍 0 條；APP 仍沒有寫入端點、契約不升版（改了 `app.js` 照例重啟 serve） |
| **4 contract test** | `tests/test_wipeout_debt_leases.py`：燈比借款、總債照印、分不出不是 0、租賃 > 總債不扣、量到的 0、人工觀測不拿快照的租賃、快照存讀、ETL 的三條對欄規則（同一個數、一週內＋核含租賃、落後一季分不出）與抓失敗照寫。變異 12／12 紅 |
| **5 端到端 smoke** | 11-10 真資料：照 daily 的方式全量重跑 ETL 197/197（抓租賃那一步失敗 0；WARN 只有「季報表找不到 info.totalDebt 那一季」32 行）；負債燈翻色 7 檔、全往綠，分不出租賃 40（明細在 plan `2026-11-10-001` A 節）；全量 materialize 後重啟 serve、health `code.stale=false` |

### Sandbox impact review 結論（2026-11-08：首頁最上面一行「大盤同期」——使用者指示）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | daily ⑬ materialize（argv 不變）：`--candidates` 多抓 4 檔已收盤日線（QQQ、SOXX、IWM、0050.TW；`webapp.materialize.home_benchmarks`，與卡片折線同一支 `fetch_close_series`）——同一台 yfinance 主機（⑬ 本來就逐檔抓卡片折線、邊緣判定的 FX），每輪多 4 個請求；抓不到只記理由、候選板照寫。寫入面不變：同一份 `candidates.json` 多一格 `benchmarks`（加法、不升版；不進 freshness_identity——行情每天在動，不是認知變了）。請求路徑：`/api/v1/stocks` 多讀一次 state 目錄的 `candidates.json`（唯讀、約 15 ms），不連外、不寫、不算——讀不到或舊板沒有這一格就回缺席與怎麼補 |
| **2 canonical skill／prompt／本檔** | 本節；ARCHITECTURE「首頁 compact 卡片」後一段；ROADMAP 已交付旁支索引一行。skill 與無人值守 prompt 不動 |
| **3 最窄 rule** | daily argv 不變；不新增 step、allowlist、rule；`.codex/rules` 仍 0 條；APP 仍沒有寫入端點、契約不升版（改了 `app.js` 照例重啟 serve） |
| **4 contract test** | `tests/test_webapp_home_benchmarks.py` 8 條：視窗與算法是卡片那一個（`RELATIVE_WINDOWS[0]`、`trailing_return`）、起訖日、抓不到與不夠長照列並說為什麼（不是 0）、多抓一根、收盤狀態計數、不進 freshness_identity、抓失敗候選板照寫、API 照抄與兩種缺席、首頁先畫這一行且前端不算。變異 11／11 紅。既有兩支會跑 `materialize_candidates` 的測試改成不連網 |
| **5 端到端 smoke** | 11-08 真資料 `materialize --candidates`：QQQ −11.9%、SOXX −28.5%、IWM −2.9%、0050 −16.9%；美股 09-25→11-06（與 AXTI 卡片同一段）、台股 09-21→11-06（與 3081.TWO 卡片同一段）；收盤狀態 4 檔都已收盤。serve 重啟後 health `code.stale=false`；headless Edge 渲染首頁與依層：那一行在日曆之前、窄螢幕自動換行、沒有錯誤框。缺席那條路：暫存 state 目錄放一份 SOXX 抓不到的候選板、8799 試跑 serve 渲染——SOXX 印「—」、原因印在同一行（手機沒有滑過提示），試跑完停掉並刪暫存目錄 |

### Sandbox impact review 結論（2026-11-07：EDGAR 監看多兩個推導來源——現行敘事的美股、還在盯的等待所等的美股；Phase 7 failure log #133）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | daily ① `crons/harvest_leads.py`（argv 不變）：監看清單由 24 → 73 檔（11-07 量：敘事推導 +27、等待推導 +22），多出的請求全在原本就連的兩台主機——每檔每天一次 `data.sec.gov` submissions，新登記的 Form 4 各一次 `www.sec.gov` 原始 XML（同 11-03 那一節；限速 `rate_sleep` 不變）。多讀兩份本機檔、都只讀：`library/private/alpha/briefs/*.jsonl`（現行敘事，經 `alpha.providers.stories.current_v2_briefs`）與 `library/leads/event_watches.json`（daily 其他步驟本來就讀寫它）。寫入面不變：只寫 lead store 與 harvest log。量：多出的非持股申報平常每天約 2.4 則進分類（上限 90 不 binding）、Form 4 約 7 則（自動 no_go）；冷啟動第一天每檔最多 `lookback_count` 份（11-07 估非持股 187 份），照常進分類、幾天內消化（同 10-07 X 回補 109 則的先例），其中發布日不早於等待建立日的會叫醒約 74 條語意等待——那是之前漏讀的第三季申報 |
| **2 canonical skill／prompt／本檔** | 本節；`crons/harvest_config.json` 的 `_derive_note` 與兩個開關；失敗表 #133 那一列。prompt 不動 |
| **3 最窄 rule** | daily argv 不變；不新增 step、allowlist、rule；APP 不動；`.codex/rules` 仍 0 條 |
| **4 contract test** | `tests/test_daily_routine_config.py`：兩個推導各自一個開關、外國發行人照舊排除；三個來源各自降級（一份讀不到其餘照常、回報少了哪份）；等待推導只數語意、active／fired、名冊查得到的實體；`primary_coverage` 與 harvest 同一個定義。`tests/test_engine_b_leads.py`：三個開關必須是 boolean；少一份推導時 harvest 照抓其餘、stderr 說得出少了哪份。變異 7 個全紅 |
| **5 端到端 smoke** | 11-07 真資料（唯讀）：正式設定下清單 73 檔、三份推導都讀得到；73 檔全在 SEC 現行代號表（不會走 `get_cik` 的寬鬆備援，#135）；等待 registry 的 `semantic_unreachable` 191 → 106、反證全部叫不醒的現行敘事 46 → 23（剩下的 23 份逐份核過，敘事的公司全在非 EDGAR 市場：陸 9、歐 6（瑞士、英、德、法）、加 TSX 4、印 3、日 1）。harvest 本身的抓取迴圈沒改，真跑留給 11-08 的 daily：查 harvest log 有 `edgar:MXL` 等新來源的 ok |

### Sandbox impact review 結論（2026-11-04：第 17 條與第 18＋16 條的 R2 條件修正——看了沒買記板上那一版、等到條件有到期、「你的決定」只數可開；退役字照當時的字印、可開天數從讀成可開起算、深挖清單「查過」要指得回）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | daily ⑬ materialize（argv 不變）：`candidates` 列多一格 `declared_retired_label`（加法、不升版）、退役字那幾列的滯留從 `alpha.candidates.RETIRED_READ_SINCE` 起算——同一份 artifact、同一條序列檔（今天那一行照舊覆蓋）。daily ⑱ 心跳（argv 不變）：可開待你選改讀看了沒買每檔最後一次的選擇（等到條件到期那天列回來）、多一句「等到條件 M 檔在等」（同一本帳、唯讀）；帳整本讀不到時那一行說讀不到，不再往上炸掉段 3 的 pq2 清單與快照的候選計數；短版 ④「你的決定」只數當時是可開的、其餘另列。**互動寫入面**：`record_trade.py looked` 多 `--until`、多兩道拒收（候選板上那一列不是現行那一版；解析不到公司改 exit 2）——同一個入口、同一個檔、只 append；`alpha brief --add` 多印一行「上一版查過的沒抄」（只讀敘事 ledger），深挖清單多擋不認得的寫法與指不回的私人節錄。不新增主機、請求、憑證、寫入目的地 |
| **2 canonical skill／prompt／本檔** | 本節與「記錄看了沒買」；ARCHITECTURE（看了沒買、`candidates` kind、v2 契約、圖頁分區、成績單分組）；CONCEPTS「起始門與加碼條件」；`skills/research-drain` 段 5（起始門哪幾項寫入端驗、深挖清單四種寫法、加碼條件要文件那一步、重寫抄清單）、`skills/daily-brief` ③ 與「當下記下來」那一段。AGENTS 不動（等到條件不進等待 registry 是使用者 11-04 核准的例外，住 ARCHITECTURE 與 plan §8）。無人值守 prompt 不動 |
| **3 最窄 rule** | daily argv 不變；不新增 step、allowlist、rule；`record_trade` 在 `.claude/**`（tracked）、`.codex/**`、`crons/**`、`config/**` 仍 0 命中（心跳只 import 讀者）；`.codex/rules` 仍 0 條；APP 仍沒有寫入端點（契約不升版；改了 app.js 照例重啟 serve） |
| **4 contract test** | `tests/test_looked_log.py` 13 條（板上版本、到期、重記、重複只算一次、半行、只數可開、trade_log 讀不懂報出、`--until`、exit 2）；`tests/test_open_two_gates.py` 補到期重問與「在等」那一句、帳讀不到不炸、只讀可開組、退役字中文、滯留起算、深挖清單四種寫法、私人節錄、沒抄提醒、舊紀錄沒押讀圖 fail closed、持股讀不到加碼格＝None；`tests/test_stock_page_phase3.py` 匯出印當時的字。變異 23／23 紅。窄範圍覆核（CONDITIONAL_GO，兩個測試洞）後補：心跳段 3、快照、短版 ③ 的「今天」由 `now` 換算傳下去（`looked_log.today_local(now)`，不看真實時鐘）、`alpha brief --add` 的沒抄提醒走整段 CLI 的測試——覆核者那兩種改壞法加三個變體 5／5 紅 |
| **5 端到端 smoke** | 11-04 真資料 `materialize AXTI 3081.TWO 4979.TWO STLTECH.NS --candidates`：STLTECH.NS 可開 1 天（原 7）、`oldest_stall_days.open` 1；三檔前提失效的列與個股頁帶「已定價等回落（11-03 前的說法，現讀成可開）」。APP 重啟後 health `code.stale=false`；headless Edge 渲染 AXTI 個股頁「前提失效（敘事宣告：已定價等回落…）」、首頁與 STLTECH.NS 沒有錯誤框。手跑心跳（`--out` 暫存、不寫快照、不發送）：③「可開 1 天」、④「你的決定 11 月：進 0｜不要 0｜等到條件 0（只數當時是可開的…）」。`record_trade.py looked --symbol STLTECH.NS --choice 等到條件` 乾跑：過板上版本檢查、「2026-12-04 起列回可開待你選重問」、沒寫任何檔（帳仍 0 列） |

### Sandbox impact review 結論（2026-11-03：看了沒買的收據——A5 第二本＋短版 ④「你的決定」；盲點修法 plan 2026-11-02-001 §2 第 17 條）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | daily ⑱ 心跳（argv 不變）：短版 ④ 多一行「你的決定 N 月：進｜不要｜等到條件」（`portfolio.looked_log.short_line`）——**多讀兩份 tracked 檔**：`library/trades/looked_log.jsonl`（還沒有＝0）與 `library/trades/trade_log.jsonl`，都唯讀、驗形狀；壞行與重複寫進那一行的 ⚠，不靜默丟（INV-3）；整行讀不到只壞自己（「你的決定：讀不到」）。**寫入面只在互動 session**：`scripts/record_trade.py looked` 多一個子入口（同一支、同一種收據）——讀 Sheet 一次（readonly，與成交同一組 `fetch_portfolio`）、本機敘事／候選板／個股頁 artifact，**只 append `looked_log.jsonl` 一列**；Sheet 寫入函式 0 呼叫、trade_log 不建檔、不連 Neo4j、不打行情。預設 dry-run。不新增主機、憑證 |
| **2 canonical skill／prompt／本檔** | 本節與「記錄看了沒買」；AGENTS「沒買也是決定」一句（使用者 11-03「Ok 做完吧」核准 plan §6 的逐字 diff）；ARCHITECTURE A5 列與「看了沒買」一條；`skills/daily-brief` 「使用者對候選說了選擇，當下記下來」一段。prompt 不動 |
| **3 最窄 rule** | daily argv 不變；不新增 step、allowlist、rule；`record_trade` 在 `.claude/**`（tracked）、`.codex/**`、`crons/**`、`config/**` 仍 0 命中（`crons/daily_brief.py` 只 import 讀者 `portfolio.looked_log`，不碰寫入入口）；APP 不動；`.codex/rules` 仍 0 條。⚠ 使用者本機 gitignored 的 `Bash(python *)` 一樣涵蓋這個子入口（見 5.3 那一節，本項不改權限檔） |
| **4 contract test** | 新 `tests/test_looked_log.py` 6 條：寫入端拒收缺理由、缺敘事版本、「進」與不在字彙的選擇、解析不到的公司；append-only（壞行、重複都報、多一欄被拒＝不收尺寸）；計數只數帶收據的買進與當月；`short_line` 讀兩本；`record_trade.py looked` 預設不寫、`--apply` 寫一列且收據 `side`＝看了沒買、Sheet 0 寫、重跑不重寫、trade_log 不建檔；beta／空理由／沒敘事拒收（exit 2／2／4）。`tests/test_daily_digest.py` 候選板讀不到時那一行照印。變異 11／11 紅 |
| **5 端到端 smoke** | 沒有真實寫入：looked_log 是 append-only authority，第一筆由使用者的選擇觸發。11-03 真資料只讀：短版 ④ 印「你的決定 11 月：進 0｜不要 0｜等到條件 0」 |

### Sandbox impact review 結論（2026-11-03：可開分起始與加碼兩道門——等回落併回可開、短版 ③「可開待你選」、⑤「加碼條件還沒查」；盲點修法 plan 2026-11-02-001 §6 第 18＋16 條）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | daily ⑬ materialize 與 ⑱ 心跳（argv 都不變）。⑬ 寫的 `candidates` artifact 升 `candidates/7`（`groups` 少 `priced_wait`、列多 `addon_unchecked`／`declared_retired`）、序列 `candidate_state_series.jsonl` 每行的 `priced_only` 換成 `addon_unchecked`（同一檔、同一路徑，舊行照留）。⑱ 短版 ③ 開頭多「可開 N 檔待你選」、完整心跳待你決定那一段多一行，讀既有 `candidates` artifact＋第 17 條已在讀的 `library/trades/looked_log.jsonl`（唯讀）；⑤ 多一格「加碼條件還沒查」（同一份 artifact）；狀態塊少「等回落（已回落）」那一行。不新增檔案、主機、憑證、不寫任何 authority。**互動寫入面**：`alpha brief --add` 的 spec 多收選填 `depth_check`、拒收新的 `priced_wait`——同一個入口、同一個檔 |
| **2 canonical skill／prompt／本檔** | AGENTS 兩句（「讀到邊是加碼的門」「候選狀態四值＋起始門」；使用者 11-03「Ok 做完吧」核准 plan §6 逐字 diff）；ARCHITECTURE `candidates` kind 與 v2 契約；CONCEPTS「起始門與加碼條件」；`skills/research-drain` 段 5、`skills/daily-brief` ③、`skills/alpha-status`；研究 packet 的 `brief_frame`（`alpha/models/session_assessor.py`：候選狀態三值、`depth_check` 範例）——只給互動研究 session 讀，無人值守 prompt 不動 |
| **3 最窄 rule** | daily argv 不變；不新增 step、allowlist、rule；`.codex/rules` 仍 0 條。APP 仍沒有寫入端點（請求路徑只讀 artifact）。⚠ 長駐的 serve（8790）對 `/7` artifact 回 503 直到重啟——升版當天 materialize 後重啟一次（見「契約升版」） |
| **4 contract test** | 新 `tests/test_open_two_gates.py`：起始門四項各自擋（會死嗎紅、四盞全灰 fail closed、押 neither、沒反證）、判不出可開、寫入端拒收新的等回落與舊紀錄照讀成可開、`depth_check` 只在有寫時進 id、加碼條件指得到 `confirm[]`、⑤ 那一格（持股讀不到＝None、舊板沒有那一格＝說沒算）、短版 ③ 選過的不再列；圖頁三區「押得下去」不收判不出（`BETTABLE_READING_KINDS` 與起始門分開，L12）；成績單退役字照當時的字分組 |
| **5 端到端 smoke** | 11-03 真資料 `materialize --tracked --registry-listed --candidates`（197／197）→ `candidates/7`：可開 1（STLTECH.NS，舊等回落讀成可開、過了起始門）／缺 X 37／不要 46／已持有 2／前提失效 3（3081.TWO、4979.TWO、AXTI：擋住的都是醒來待判的反證 watch）／加碼條件還沒查 2（STLTECH.NS、SIVE.ST）；序列 11-03 那一行換成新門值。`--positions` 重跑：paper 137 列的「現在」沒有 priced_wait（可開 4），錨點照留當時的字（priced_wait 3）。APP 重啟後 health `code.stale=false`；headless Edge 渲染首頁（「可開（1）」）、STLTECH.NS 個股頁、成績單（「已定價等回落（11-03 前的說法，現讀成可開）」3 檔另成一組）、圖頁（押得下去 22、還判不出 40——判不出沒有跑進押得下去）都沒有錯誤框 |

### Sandbox impact review 結論（2026-11-03：逾期型反證——敘事反證多一個 `deadline` 宣告、短版 ④ 一行；盲點修法 plan 2026-11-02-001 §7 第 10 條②）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | daily ⑬ materialize 寫的 `candidates` artifact 升 `candidates/8`（列多 `deadline_disproof`、counts 多 `no_deadline`）；⑱ 心跳段 2 與短版 ④ 多一行，讀的是同一份 artifact。互動 `alpha brief --add` 寫完多印一行提醒，已持有與否讀本機候選板 artifact（唯讀、零網路、讀不到不猜）。不新增檔案、主機、憑證、不寫任何 authority |
| **2 canonical skill／prompt／本檔** | ARCHITECTURE（v2 契約、`candidates` kind）、CONCEPTS「逾期型反證」、`skills/research-drain` 起始門那一條；研究 packet 的 `brief_frame`（`spec_shape.disproof` 多 `deadline`）——只給互動研究 session 讀。AGENTS 不動 |
| **3 最窄 rule** | daily argv 不變；不新增 step、allowlist、rule；`.codex/rules` 仍 0 條；APP 請求路徑不變（升版當天重啟 serve） |
| **4 contract test** | 新 `tests/test_deadline_disproof.py`：沒寫＝false、只在 true 時進 payload（舊 id 不動、寫 false 與不寫同一份）、字串／數字／null 拒收；列的條數（沒有 v2 敘事＝None）、可開與已持有才數、缺 X 不數、持股讀不到＝None；狀態行 0 也印、舊板未算、讀不到照說；寫入提醒只在宣告可開或候選板上已持有、讀不到不提醒 |
| **5 端到端 smoke** | 11-04 真資料 `materialize --candidates` → `candidates/8`：逾期型反證 0 條的持有／可開敘事 3（STLTECH.NS、COHR、SIVE.ST——欄位今天才有，現行敘事全是 0 條）；APP 重啟後 health `code.stale=false`、`/api/v1/candidates` 200；手動跑一次心跳（`--out` 寫暫存檔、不寫快照、不發送）：段 2 與短版 ④ 都印出那一行，短版 ③ 照印「可開 1 檔待你選」 |

### Sandbox impact review 結論（2026-11-03：neither 也要付「換得掉」的證據＋追蹤表騎在 neither 層上那一行；盲點修法 plan 2026-11-02-001 §2 第 12 條）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | **寫入面只在互動 session**：`python -m alpha structure-reading <node> --add`（`append_reading_record`）多擋一條「新的 neither 沒有引用標 basis」——無人值守不寫讀圖。daily ⑤ `scripts/outcome_if_settled_today.py` 與 ⑬ `materialize --positions` 共用的 `collect()`（argv 不變）**多讀全部讀圖 ledger**（`library/private/alpha/structure_readings/*.jsonl`，唯讀；`_reading_kinds` 建 reading_id → 判讀，含已被取代的）；paper 過濾報告多 `readings`（computed／problem）、每列多 `rides_neither`、報告 paper 段多一行（只印、帶小樣本旗）。positions artifact 照抄（加鍵不升契約版，先例同下一節）。讀圖 ledger 讀壞或有壞行＝那一行印「沒算」，整條 lane 照走。不新增主機、請求、憑證、寫入目的地 |
| **2 canonical skill／prompt／本檔** | 本節；ARCHITECTURE §6.14「換得掉也要付證據」；research-drain 段 5 寫讀圖那一點（basis 四型、拿不出寫 undecided）。prompt 不動 |
| **3 最窄 rule** | daily argv 不變；不新增 step、allowlist、rule；APP 不動；`.codex/rules` 仍 0 條 |
| **4 contract test** | `tests/test_structure_reading_v3.py` 兩條（basis 封閉字彙、沒宣告不寫鍵＝舊 id 不變、舊 neither 照讀；寫入端擋沒有 basis 的新 neither、undecided 不受影響）；`tests/test_measurement_lanes.py` 兩條（騎 neither 的列一行＋小樣本旗、查不到逐檔列名、讀圖 ledger 讀不到＝沒算；判讀表含已被取代的、任何一本有壞行就整張不算）；`tests/test_measurement_full_chain.py` 的 neither 夾具改引 r4 已引過的買方原文（不多一份來源、量測結果不變）。變異 8／8 紅 |
| **5 端到端 smoke** | 11-03 真資料（只讀、不取價）：讀圖 248 份（neither 36）；paper 137 列裡騎在 neither 層上的 19 列（002837.SZ、300102.SZ、600703.SS、6213.TW、6805.TW、8996.TW、9856.HK、AAON、AEVA、AVGO、FN、HIMX、MOD、MRVL、MTRS.ST、MXL、SHA0.DE、TSM、VNP.TO），查不到 0。審查與 plan §7 寫「只有富世達 6805.TW」——這裡的口徑是敘事騎的那一份讀圖的判讀（含已被取代的），沒有回頭核對當時怎麼數 |

### Sandbox impact review 結論（2026-11-03：入圖包把關——第一行、抽查、計數器；盲點修法 plan 2026-11-02-001 §3 第 20 條）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | daily ⑱ 心跳（argv 不變）：⑤ 多一格「入圖包抽中待核」（`todo_ledger.collect` → `engine_b.admission_audit.status`）、短版 ④ 多一行「入圖包 N 月：照建議｜偏離｜沒寫建議｜事後抓到包內缺陷｜每 X 包抽 1、抽中待核」——**多讀一份 tracked 檔** `docs/feedback/admission-audit.jsonl`（唯讀、驗形狀），pool 本來就讀；③ 與心跳段 3 的入圖包多印第一行（`todo.judgment_text`，只讀 pool 既有的建議）。不新增主機、請求、憑證、寫入目的地。抽查帳讀壞 → ⑤ 那一格未讀到（不是 0）、④ 那一行帶 ⚠；**抽查本身不在無人值守路徑上**：reviewer 子代理只由互動 session 開（研究側常規 opt-in），`admission_audit record` 只在互動 session 寫。`todo recommend` 的入圖包必帶 `--judgment／--mechanical`——無人值守不寫建議（`todo sync` 的被取代自動 drop 建議改寫純機械，同一條路） |
| **2 canonical skill／prompt／本檔** | 本節；AGENTS「subagent 委派」補研究側常規 opt-in 一句（使用者 11-03「Ok 做完吧」核准 plan §6 的逐字 diff；括號改寫成「開發側見上面的 R2 條」——原稿「常規 opt-in 只有一種」與既有的 Phase 結案 R2 常規 opt-in 相牴）；ARCHITECTURE §4「入圖包把關」；research-drain Step 2「入圖包的第一行與抽查」與 Step 6 建議指令；daily-brief ③ 排版。prompt 不動 |
| **3 最窄 rule** | daily argv 不變；不新增 step、allowlist、rule；APP 不動；`.codex/rules` 仍 0 條 |
| **4 contract test** | 新 `tests/test_admission_audit.py`：抽樣可重現、巢狀、約 1/10 與 1/5；起算日前不在母體；四種狀態（drop 掉的不必核）；計數讀 pool 既有欄位、缺陷讀帳；上月有缺陷而沒偏離才加密；帳的形狀 10 種、壞行／日期倒退／同包抽查兩次都報；`record` 的抽查只收抽中的包；⑤ 那一格與帳讀不懂＝未讀到。`tests/test_engine_b_todo.py` 兩條（入圖包必填、其他類型不收、CLI 互斥）、`tests/test_daily_digest.py` ③ 第一行、`tests/test_ra_prepare_supersede.py` 自動 drop 標純機械、`tests/test_todo_ledger.py` 涵蓋表列舉 `AUDIT_STATES`。變異 10／10 紅 |
| **5 端到端 smoke** | 11-03 真資料（只讀）：⑤「入圖包抽中待核」0、短版 ④「入圖包 11 月：照建議 0｜偏離 0｜沒寫建議 0｜事後抓到包內缺陷 0｜每 10 包抽 1、抽中待核 0」（11 月還沒有入圖包結案；10 月附建議的 78 包全部照建議、偏離 0）；`todo list` 的 [891]、[895] 第一行印「要你判斷：沒寫（未宣告一律當要你判斷）」。下一個編號 902 若是入圖包就會抽中 |

### Sandbox impact review 結論（2026-11-03：買得到嗎——paper lane 不收買不到的檔；盲點修法 plan 2026-11-02-001 §3 第 19 條）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | daily ⑤ `scripts/outcome_if_settled_today.py` 與 ⑬ `python -m webapp materialize --positions` 共用的 `collect()`（argv 都不變）：**多讀一份本機 config** `config/execution_access.json`（`identity.execution_access.load`：唯讀、驗形狀），不新增主機、請求、憑證、寫入目的地。paper lane 不收買不到的檔（今天 688836.SS 一列）；過濾報告多 `filtered.not_buyable` 與 `access`（computed／problem／why／expired／unregistered），positions artifact 照抄（加鍵不升契約版，先例同上一節）；報告的 paper 過濾行多「買不到 N」與三種 ⚠（沒算、例外過了重查日、市場沒登記）。config 讀壞只讓這一格沒算——照舊全收、寫明「沒算」，整條 lane 不缺席。**HKEX 合資格名單不在無人值守路徑上抓**：互動 session 寫 A 股第一份敘事前對一次、例外的重查日到了重查 |
| **2 canonical skill／prompt／本檔** | 本節；research-drain SKILL 段 5「買不到的」一點；`docs/reports/phase7/registration.md` 2026-11-03 第 19 條那段（規則與改前數字先 commit `1d7c7e34`，改後數字 append 在同段）；plan 2026-11-02-001 §3／§8。prompt 不動 |
| **3 最窄 rule** | daily argv 不變；不新增 step、allowlist、rule；APP 路由不變、仍無寫入端點；`.codex/rules` 仍 0 條 |
| **4 contract test** | 新 `tests/test_execution_access.py`：名冊每個市場都要在表上（剎車——新市場進名冊就紅，先問使用者）、判法（例外、市場規則、市場不在表上＝不知道、重查日當天仍有效、過了失效並標過期、查的時候轉大寫）、形狀驗證 10 種；`tests/test_measurement_lanes.py` 三條：買不到的不收且列名附理由、例外過期與市場沒登記照收且列名、config 讀壞＝沒算不是都買得到（夾具注入 `access_loader`，不讀 repo 的 config）。變異 13／13 紅 |
| **5 端到端 smoke** | 11-03 真資料：HKEX 當天的合資格名單（滬股通 1,906、深股通 2,081，以 600519、300750 確認讀法）對名冊 26 檔 A 股——24 在、688836.SS 與 688818.SS 不在；`materialize --positions` 42 秒，paper 138 → 137 列（過濾行「買不到 1（688836.SS）」）、籃子 −18.2% → −18.7%、最大單檔貢獻者 688836.SS（+38.7%）→ CLF（+18.3%）；例外過期 0、市場沒登記 0 |

### Sandbox impact review 結論（2026-11-03：Form 4 先讀交易代碼——含 P 的不 auto no_go；盲點修法 plan 2026-11-02-001 §2 第 15 條後半）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | daily ① `crons/harvest_leads.py`（argv 不變）：每一份**新登記**的 Form 4／4A 多一個 GET——同一份申報的原始 XML（`www.sec.gov/Archives/edgar/data/<cik>/<accession>/<檔名>.xml`，拿掉 XSL 那一段），走 `fetchers.edgar.fetch_form4_transaction_codes`：header 與限速同 `fetch_filing_text`（`_build_headers`＋`rate_sleep`；`www.sec.gov` 原本就是 harvest 連的主機——`get_cik` 讀 `company_tickers.json`），不新增主機、憑證或 header。量：過去 466 份 Form 4 lead 約 3.5 個月（2026-07-22～11-02），一天約 4–5 份；舊的不重抓（只在 `is_new` 時讀）。寫入：lead refs 多 `insider_transaction_codes`（`config/lead_ref_keys.json` 登記，字彙）；含 P 的 lead 留在 pending——之後走既有的 ⑥ triage 批次（先抓內文）與 ⑦a 分類，不新增步驟；harvest log 每個 `edgar:<T>` 那一輪多 `filter`（form4_new／form4_purchase／form4_unread）；心跳段 1 多一行（只讀 harvest log）。讀不到＝照舊 auto no_go（與改動前相同） |
| **2 canonical skill／prompt／本檔** | 本節與失敗表一列；`config/lead_ref_keys.json` 一個鍵；plan 2026-11-02-001 進度段。triage prompt 不動（分類層讀到的是 ⑥ 抓的申報內文） |
| **3 最窄 rule** | daily argv 不變；不新增 step、allowlist、rule；APP 不動；`.codex/rules` 仍 0 條 |
| **4 contract test** | 新 `tests/test_form4_purchase.py`：原始 XML 網址、只認 non-derivative 的代碼（小寫照認、衍生性的 M 不算、壞 XML raise）；含 P 留 pending 且記 refs、其餘照舊 auto no_go 且記 refs、讀不到照舊 auto no_go 且不記、8-K 不受影響、報告三格；沒給讀代碼的呼叫端行為不變；`harvest_edgar` 把報告寫進 log；段 1 加總各檔最後一輪、讀不到非 0 才標粗、非 EDGAR 不算。變異 10／10 紅 |
| **5 端到端 smoke** | 11-03 真資料：466 份 Form 4 lead 的原始 XML 全部讀得到（0 份讀不到）；代碼分布 S 193、F 161、A 93、M 43、G 26、**P 23**、C 22、D 14、J 8、沒有 non-derivative 交易 10。含 P 的 23 份：TSM 21（2026-08-30～10-08，大型股、照邊緣門檻不會研究）、JBL 1（08-13）、GFS 1（07-22）——照這個基準，3.5 個月約多 23 則進分類層，多半會被分類層篩掉；最近 60 份（10-22～11-02）0 份含 P |

### Sandbox impact review 結論（2026-11-03：追蹤表多兩格——跌深的反證觸及、§5.2 觀察名單第二基準；盲點修法 plan 2026-11-02-001 §2 第 10 條①與最後一列）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | daily ⑤ `scripts/outcome_if_settled_today.py` 與 ⑬ `python -m webapp materialize --positions` 共用的 `collect()`（argv 都不變）：①**多讀三份本機檔**（commit `1e9922c6`；這份審查當時漏寫，在這裡補）——`library/leads/event_watches.json`（`ew.load_watches`）、`thesis/lifecycle.json`（`engine_b.disproof.load_lifecycle`）、本來就在讀的敘事 ledger；唯讀，讀不到整格記 None、不擋其餘列；②**取價多 43 個固定代號**（registration §5.2 的觀察名單，程式常數 `WATCHLIST_BENCHMARK`；與既有的列去重）——同一個 `yf.Ticker(...).history(...)`、同一組主機、無新憑證；名單是常數，無人值守路徑不會讓它自己變多（測試逐列核對 registration 那張表）。寫入：positions artifact 的每條 lane 摘要多 `drawdown`、`watchlist_excess` 兩鍵、每列多 `disproof_touched`、`watchlist_return`／`excess_watchlist`；報告多三行；契約不升版（先例：10-21 加 `by_current_state`）。心跳段 4 每條 lane 行多「對 §5.2 觀察名單超額」（只讀 artifact，舊 artifact 印「artifact 還沒有這一格」）。APP 成績單兩條線的摘要多一格（request path 不變：照抄 artifact） |
| **2 canonical skill／prompt／本檔** | 本節；`docs/reports/phase7/registration.md` 2026-11-03「量測追加三條」②（登記先於本 change）；plan 2026-11-02-001 進度段。skill、prompt 不動 |
| **3 最窄 rule** | daily argv 不變；不新增 step、allowlist、rule；APP 路由不變、仍無寫入端點；`.codex/rules` 仍 0 條 |
| **4 contract test** | `tests/test_measurement_lanes.py`：跌深計數（恰在線上算、讀不到另計、量不到報酬不算）、反證觸及逐版取聯集且加碼條件不算、壞行／沒有 co:*／registry 或 lifecycle 讀不到記 None、每條有列的 lane 印一行；第二基準名單與 registration 表逐列相同（43 檔）、每列排除本檔、名單每一檔都去抓且抓不到照列、報告頭一行與 lane 子行、心跳三行並印且舊 artifact 照說；`tests/test_webapp_positions.py`：成績單摘要在主題組那一格之後並印。變異：第 10 條① 7／7、第二基準 8／8 紅 |
| **5 端到端 smoke** | 11-03 真資料：`--no-benchmark` 試跑 182 檔全部抓到、0 檔被限流（40 秒）；觀察名單 43／43 取得，T0 → 11-03 −25.6%；paper 對它超額 +0.4%（138／138 列）、history −5.0%（22／22）；跌深 paper 36 列（反證曾被判觸及 1：AXTI）、history 6 列（0）。`materialize --positions` 42 秒；headless Edge 渲染成績單印出「比 §5.2 觀察名單 +0.4%（138/138 列）」、沒有載入錯誤 |

### Sandbox impact review 結論（2026-10-29：成績單取價不設上限；舊判斷與假設照別名表解析——使用者指示＋failure log #112）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | daily ⑤ `scripts/outcome_if_settled_today.py` 與 ⑬ `python -m webapp materialize --positions` 共用的 `collect()`：**取價檔數變多，主機、請求形狀、寫入都不變**——上限 `MAX_LANE_SYMBOLS`（60）拿掉（使用者 10-29「抓價還有上限？這邊修掉吧」），新 lane＋主題等權組成員＋基準去重後全部取價；同一個 `yf.Ticker(...).history(...)`、同一組主機、無新憑證。要抓的代號只來自敘事 ledger、trade_log、主題等權組 ledger（三者都由互動 session 或使用者寫入），無人值守路徑不會讓它自己變多；每輪照印「要幾檔、抓不到幾檔、其中被限流幾檔」（報告那一行與 artifact 的 `price_budget`：拿掉 `cap`／`truncated`／`order`，多 `unpriced`／`rate_limited`——yfinance 1.5 單檔被限流會丟 `YFRateLimitError`，預設 loader 記下例外種類）。10-29 真資料：150 檔全抓到、0 檔被限流；`--positions` 整段 37 秒（⑤ 前一天抓 60＋22 檔是 16 秒）。帳號計分表的 `MAX_PRICED_SYMBOLS`（200）**不動**：它的代號來自 X 帳號點名，無人值守 harvest 會讓它自己長，上限擋的是外部輸入把它撐成爬蟲；10-29 要 114 檔、截 0。⑬ 個股頁的取數層（`briefing.alpha_view.sources`）多讀一次 `config/entity_aliases.json`（本機、唯讀、經 `identity.entities` 驗證），session 判斷與營運假設的引用解析先照它把已核准的別名 id 換成 canonical（換完仍必須在 index 裡，換過的印在 view 的 warnings）；`python -m alpha research --judgment` 同一個做法。寫入都不變 |
| **2 canonical skill／prompt／本檔** | 本節；`docs/ARCHITECTURE.md` §6.9 成績單那一段；ROADMAP 旁支「paper 線取價上限照代號截掉過半」✅；brainstorm F8 結案；failure log #112（新條）與 #108（10-29 驗收值）；上一節「全套 4361 passed，失敗 7 條是真資料漂移」那句的更正寫在 #112；skill 不動 |
| **3 最窄 rule** | daily argv 不變；不新增 step、allowlist、rule；APP 路由不變；`.codex/rules` 仍是 0 條 |
| **4 contract test** | `tests/test_measurement_lanes.py`：比舊上限多（70 份 paper）也每一檔都去抓、`price_budget` 沒有 `cap`／`truncated`；抓不到的逐檔列在 `unpriced` 且那一列是 `no_price_series`；被限流的另數；預設 loader 記下 `YFRateLimitError`。新 `tests/test_merged_alias_refs.py`：只換整段等於別名的 id、換到 context 外照樣拒收、沒有合併的判斷 metadata 不多鍵、假設的換名記進 `selection.renamed`。`tests/test_closing_bars.py` 的假 loader 多收 `failures`（只改簽名）。變異 7／7 紅（判斷不換名、假設不換名、換名改成子字串取代、換名不現形、上限回來、限流不記、抓不到的不列）；全套 4380 passed、1 skipped（第一輪唯一失敗是退役機制 grep：新測試檔 import `alpha.fundamental.assumptions` 命中 H 組，照既有做法列 keep-list `kept_file`） |
| **5 端到端 smoke** | 10-29 真資料：paper 135 列算得出 51 → **118**（數字代號 46、英文代號 72；全體 51：84），沒算出的 17 列全是「錨點之後還沒有新收盤」；COHR、LITE 兩份判斷檔不再被拒（全部 191 份個股頁被拒 0 份），COHR 印「有 3 條引用…換成 canonical 才對上」；`tests/test_full_chain_acceptance.py` 27 passed（原 20 passed／7 failed） |

### Sandbox impact review 結論（2026-10-28：追蹤表與帳號計分表併成「成績單」）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | 無人值守路徑只多**寫字彙與一句說明**：daily ⑬ materialize（argv 不變）的 `write_vocabularies` 在 `.meta.json` 多三個鍵（`claim_groups`＝`alpha.narrative.contracts.CANDIDATE_STATES_DECLARABLE` 配 `alpha.candidates.GROUP_LABELS`、`paper_state_exits`＝新常數 `alpha.candidates.PAPER_STATE_EXITS`、`prediction_outcomes`＝`alpha.structure_reading.predictions` 的終局順序與新常數 `UNJUDGED_OUTCOMES`——都是零 I/O 模組的照抄）；daily ⑤ `scripts/outcome_if_settled_today.py` 的 `price_budget` 多一格 `order`（截的順序，一句字；取價的檔數、順序、主機都不變）；心跳段 5 一句字改指「成績單最下面一段」。request path：新 GET `/api/v1/report-card`——請求時讀已 materialize 的 `positions`／`account_scorecard`／`structure_readings` 再分組（paper 列與預測列的複本加中文標籤，不動讀進來的 payload；api.py import 不變）；不跑 LLM、不寫任何東西、不連網、不碰圖。前端兩頁併一頁（`#/account-scorecard` 捲到那一段並說一句）；`?selfcheck=1&open=1` 改成等點開才畫的內容畫完再量（原本量到的是空的展開） |
| **2 canonical skill／prompt／本檔** | 本節；`docs/ARCHITECTURE.md` §6.9「「成績單」頁」與 §3 計分表那一段的畫面位置；CONCEPTS「成績單」；ROADMAP ④ 與新旁支「paper 線取價上限照代號截掉過半」（待排序）；brainstorm F8；skill 不動（`daily-brief` 指的 `#/positions` 路由照留） |
| **3 最窄 rule** | daily argv 不變；不新增 step、allowlist、rule；API 多一條唯讀 GET（沒有路徑參數），APP 仍無寫入端點；`/api/v1/positions`、`/api/v1/account-scorecard` 與兩份 state artifact 照留 |
| **4 contract test** | 新 `tests/test_webapp_report_card.py`（每一列恰好一組且宣告得出的四種 0 也印、字彙外與沒記下的另列、組內照 artifact 列序且路由沒有平均或名次、「現在」標籤跟著字彙走、outcome 腳本寫的出口都在 `PAPER_STATE_EXITS` 裡、計分表／讀圖讀不到各自缺席而 positions 讀不到＝503、沒有字彙＝照資料分組並說原因、導覽列 5 頁與順序、三個基準並排；圖預測對錯表照終局分組、組序照字彙、不算對錯的由 `UNJUDGED_OUTCOMES` 宣告、層名沒有中文就印代號）；`tests/test_webapp_request_path.py` 的 `COMPOSED_ROUTES` 改成「路由 → 回應必有的鍵」並加 `/api/v1/report-card`；三個既有測試改主詞（`test_webapp_positions.py`、`test_webapp_graph_page.py`、`test_webapp_home_cards.py`）；變異 4／4（組內照報酬排、可開掉出宣告組、計分表那格只印 QQQ、不算對錯的被當成判過——都紅）；全套 4361 passed，失敗 7 條都是 `test_full_chain_acceptance.py` 既有的真資料漂移（⚠ 2026-10-29 更正：不是漂移——10-17 [777] 合併節點後，判斷與假設的引用解析不讀別名表；見上一節與 failure log #112） |
| **5 端到端 smoke** | 見 ROADMAP 旁支開發項「APP 照使用者問題重組」④的驗收現值 |

### Sandbox impact review 結論（2026-10-28：讀圖、走圖、層說明清單、結構表四頁併成「圖」）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | 無人值守路徑只多**寫字彙**：daily ⑬ materialize（argv 不變）的 `write_vocabularies` 在 `.meta.json` 多四個鍵（`reading_zones`、`reading_kinds`、`reading_units`、`node_labels_zh`——tracked 程式字彙與 `config/node_labels_zh.json` 的照抄）；`config/node_labels_zh.json` 多 78 個層中文名（tracked 字彙）。request path：新 GET `/api/v1/graph`——請求時讀已 materialize 的 `structure_readings`／`structure_table`／`layer_notes`／`graph_walk` 與個股頁 artifact 再接起來（api.py import 不變：stdlib＋starlette＋`.contracts`／`.store`）；不跑 LLM、不寫任何東西、不連網、不碰圖。前端拿掉四頁（舊連結落到「圖」並說一句），圖預測對錯表搬到追蹤表頁 |
| **2 canonical skill／prompt／本檔** | 本節；本檔閱讀頁命令那一行；`skills/daily-brief/SKILL.md` APP 畫面表「結構表」「走圖」兩行合成「圖 `#/graph`」一行與覆蓋缺口那一句、`skills/alpha-status/SKILL.md` 兩處畫面位置（已跑 `python scripts/sync_agent_skills.py`）；`docs/ARCHITECTURE.md` §6.9「「圖」頁」與兩處舊路由；CONCEPTS「圖頁三區」；程式註解七處（「結構表頁首」「讀圖頁」改成現況） |
| **3 最窄 rule** | daily argv 不變；不新增 step、allowlist、rule；API 多一條唯讀 GET（沒有路徑參數；`#/graph/<節點>` 是前端 hash），APP 仍無寫入端點；舊 `/api/v1/*` 與四份 state artifact 照留 |
| **4 contract test** | 新 `tests/test_webapp_graph_page.py`（三區剛好切分讀圖字彙且「押得下去」＝`OPEN_READING_KINDS`、供應商只取 `supplies_to` 且去重、區序與成員、卡上公司／另外關聯／缺 X／錢在變多嗎、研究缺口與整理工作分開、三份讀不到各自印缺席而讀圖讀不到＝503、沒有字彙＝一區全列、字彙外＝未分區、前端靜態檢查）；`tests/test_webapp_request_path.py` 新 `COMPOSED_ROUTES`（模組哨兵、檔案快照、斷網、405 與路由一致性都走到 `/api/v1/graph`）；六個既有測試改主詞（`test_duplicate_nodes.py`、`test_webapp_graph_walk_watches.py`、`test_webapp_structure_table.py` 兩條、`test_webapp_home_cards.py`、`test_daily_brief_skill.py` 的新家指標改 `#/graph` 並斷言舊路由不再被指）；`scripts/retired_mechanism_grep.py` keep-list 刪一條腐壞條目（結構表區塊拿掉後 app.js 不再命中 A 組）；全套 4347 passed／9 failed，修掉這次弄出的 2 條後剩 7 條，都是 `test_full_chain_acceptance.py` 既有的真資料漂移（⚠ 2026-10-29 更正：不是漂移，見 failure log #112）；變異 3／3（供應商混進 `depends_on`、「都不是」掉出分區、搜尋不說「順序不變」——都紅） |
| **5 端到端 smoke** | 見 ROADMAP 旁支開發項「APP 照使用者問題重組」③的驗收現值 |

### Sandbox impact review 結論（2026-10-28：候選板與在等什麼併進首頁——心跳 watch 行多兩格）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | 無人值守路徑只多**讀**：心跳 watch 那一行（完整心跳與短版共用 `crons/heartbeat.py::watch_today_counts`）多讀一次 leads store（`engine_b.leads.load`＋`trace_backlog`，唯讀；讀不到印「讀不到」、不印 0），印「停滯」與「追源需處置」（完整心跳 0 也印，短版不是 0 才印）。daily ⑬ materialize argv 不變：個股頁 `overview.card` 多 `rewrite`（候選列敘事該重寫的筆數）、`overview.candidate` 多 `sheet_verified`（照抄候選列）。request path：`/api/v1/stocks` 的 `groups[]` 多 `oldest_stall_days` 與 `warning`（Sheet 讀不到時只在「已持有」那一組）；前端拿掉 `#/candidates`、`#/watches` 兩頁（舊連結落到首頁並說一句），導覽列每個連結帶 `data-question`。不跑 LLM、不寫任何 authority、不碰圖、不多連網 |
| **2 canonical skill／prompt／本檔** | 本節；`skills/daily-brief/SKILL.md` APP 畫面表兩行合成「公司 `#/`」一行、`skills/alpha-status/SKILL.md` 兩處畫面位置（已跑 `python scripts/sync_agent_skills.py`）；`AGENTS.md`「搬完」判準句補「而且有一頁真的印出它」（使用者 2026-10-28 照推薦核准）；`docs/ARCHITECTURE.md` §6.9「頁面照使用者的問題切」；CONCEPTS「候選狀態板」 |
| **3 最窄 rule** | daily argv 不變；不新增 step、allowlist；API 路由不變（`/api/v1/candidates`、`/api/v1/watches` 與兩份 state artifact 照留），APP 仍無寫入端點 |
| **4 contract test** | `tests/test_webapp_home_cards.py` 第 4 節（0 檔的組照回＋最老滯留、Sheet 讀不到時「已持有」帶 warning 而別組不帶、卡片只帶重寫筆數、兩頁拿掉且舊連結有去處、9 個導覽連結都有問句）；`tests/test_heartbeat_phase1.py`（完整心跳 0 也印、讀不到印「讀不到」、短版 0 不印；`trace_needs_attention` 是 artifact 與心跳共用的一份）；既有三個測試改主詞（`test_webapp_api.py`、`test_webapp_candidates.py`、`test_webapp_graph_walk_watches.py`）；變異 2／2 |
| **5 端到端 smoke** | 見 ROADMAP 旁支開發項「APP 照使用者問題重組」②的驗收現值 |

### Sandbox impact review 結論（2026-10-28：APP 首頁 compact——介紹 ledger、層中文名、日曆與依層）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | 新檔 `library/private/alpha/taglines.jsonl`（ignored private、只 append）；寫入端只有互動的 `python -m alpha taglines --add`（`python -m alpha brief --add` 成功後多**讀**它一次、沒寫過就印一行提醒）。無人值守路徑上只多**讀**：daily ⑬ materialize（argv 不變）每輪讀一次這個檔與 `config/node_labels_zh.json`（tracked 字彙），個股頁 artifact 的 `overview` 多 `card`（短名、一句做什麼、押的層、狀態天數、重看日、最後 31 個收盤、三題相對組 30 日照抄）——收盤是同一輪既有的 `price_series`，不多連網。request path：`/api/v1/stocks` 多 `calendar`／`by_layer`／`groups[].expanded` 與每張卡的 `watch.past`／`watch.label`（比重看日與今天；api.py 的 import 多 stdlib `datetime`）。不跑 LLM、不寫任何 authority、不碰圖 |
| **2 canonical skill／prompt／本檔** | 本節；本檔「首頁介紹」命令；`docs/ARCHITECTURE.md` §6.9「首頁 compact 卡片」；brainstorm `2026-10-28-app-attention-ia.md`。不動任何 skill、prompt |
| **3 最窄 rule** | daily argv 不變；不新增 step、allowlist；API 路由不變（`#/by-layer` 是前端 hash），APP 仍無寫入端點；寫入只在互動 CLI |
| **4 contract test** | `tests/test_webapp_home_cards.py`（折線挑點是同一個物件、漲跌只抄三題、沒有組就沒有數、介紹三種來源分開標、已持有不印敘事天數、ledger 只 append 且最新為準、六種拒收、一筆不過整批不寫、跟現行一樣不寫、壞行回報不丟、日曆時間序與兩週窗與已過、別年的重看日印全日期、依層攤開組並另數收合組）；`tests/test_webapp_request_path.py` 白名單加 `datetime`；變異 2／2 |
| **5 端到端 smoke** | 見 ROADMAP 旁支開發項「APP 照使用者問題重組」①的驗收現值（真資料 190 頁重跑、headless Edge 渲染首頁與 `#/by-layer`） |

### Sandbox impact review 結論（2026-12-04：APP 故事頁書架＋寫之後發生了什麼）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | daily ⑬ materialize（argv 不變）在有故事頁時每輪多一次**唯讀** `git -c core.fsmonitor=false --no-pager log --diff-filter=A --name-only --format=@@%cI -- library/raw`（`webapp.materialize._raw_excerpts_by_company`；本機、不連網、實測 0.35 秒、230 家 1,274 份；照 daily 保險檢查 `GIT_SAFE` 的寫法帶 fsmonitor 關閉），另讀 `library/raw` 的檔名與修改時間；git 讀不到（沒有 git、不是 repo）＝缺席，書架那一格印「沒比到」、不擋物化。候選列多 `check_past`（同一份輸入、今天以前的對帳日；只呈現、不進任何狀態判斷）；個股 artifact 的 `overview` 多 `story`、`story_page` 多 `rides`／`since`。request path：`/api/v1/stocks` 多 `story_shelf`（照抄與排序；api.py 的 import 不變）。不跑 LLM、不寫任何 authority、不碰圖、不寫 git |
| **2 canonical skill／prompt／本檔** | 本節；`docs/ARCHITECTURE.md` §6.12「故事頁書架」；ROADMAP 已交付一行。不動任何 skill、prompt |
| **3 最窄 rule** | daily argv 不變；不新增 step、allowlist、API 路由；APP 仍無寫入端點 |
| **4 contract test** | `tests/test_webapp_story_shelf.py`（16 條：寫之後只列寫之後、判碰到住單數 `judgment`、判無關不算、研究結論判碰到不算「還沒判」、讀不到寫沒比到、只看押的層、對帳日只數寫之後、書架只在讀得到的故事頁上且不進新鮮度身分、API 照寫的日期排而清單順序不動、入庫時刻取早的、git 讀不到是缺席）；`tests/test_webapp_request_path.py` 照過；`tests/test_daily_task.py`、`tests/test_codex_daily_permissions.py` 照過；變異 5／5 |
| **5 端到端 smoke** | 真資料：6 檔故事頁重物化、headless Edge 首頁印出書架 6 列、POWL 個股頁照常；COHR 以 11-27 第一版當基準重放印出敘事換版 `ib_1b0021da729e2bb9` 與新一手 2 份；1802.TW 那份「先存檔、寫頁、後 commit」的節錄不再誤報成寫之後 |

### Sandbox impact review 結論（2026-10-28：`claude -p` 固定 effort——failure log #107）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | daily 的五個 LLM 步驟（①c 雷達、⑦a 分類、⑩b 預篩、⑩e T2、⑪c 摘要）與兩個互動入口（`scripts/triage_catchup.py`、`scripts/trial_daily_brief.py`）的 `claude -p` argv **多一對 `--effort <llm.claude_effort>`**，排在 `--model` 後面（`crons/llm_step.py::llm_argv`，雷達／T2 的 `radar_argv` 由它衍生）。值住 `config/daily_routine.json` 的 `llm.claude_effort`（必填、封閉字彙 low／medium／high／xhigh／max；不寫或寫錯 → `load_llm` raise → 只停 LLM 步驟，同 `claude_model`），現值 `high`。**不新增工具、主機、寫入面**：`--tools`、`--settings`、`--strict-mcp-config`、能力檢查、環境變數白名單、cwd 全部不變；`--effort` 不在任何禁用清單裡，也不放寬任何一格。run record 多 `llm_model`／`llm_effort` 兩欄；心跳段 1 多一行「LLM：設定／effort／實際」，實際 model 與上一輪有呼叫 LLM 的 daily 不同時亮 ⚠（段 1、摘要行、短版健康度三處同一個 `heartbeat.llm_model_drift`，只讀本機 run record）。另：⑬ materialize 時限 25 → 45 分鐘（argv 不變），各步 timeout 加總 390 < 總時限 400 |
| **2 canonical skill／prompt／本檔** | 本節；`config/daily_routine.json` `llm._doc` 寫明實測（同一份批次：雷達 medium 收 1／high 5／max 2；分類 max 一次 596–816 秒超過 8 分時限）；`docs/reports/phase7/failure-log.md` #107。prompt 不動 |
| **3 最窄 rule** | `.codex/rules` 仍 0 條（daily 不經 Codex）；不新增 step、allowlist、APP 路由 |
| **4 contract test** | `tests/test_daily_task.py`：零工具 argv 逐元素相等（含 `--effort high`）、effort 必填且只收五個值（缺、空字串、`ultra`、`HIGH` 都 raise）、正式 config 的值兩種 argv 都帶；`tests/test_radar.py`：雷達 argv 與零工具那份仍只差兩格、effort 跟著走；`tests/test_heartbeat.py`：上一輪沒呼叫 LLM 就往前找、model 一樣不印 |
| **5 端到端 smoke** | 真資料（10-28 的雷達批次與分類批次，結果只存私有暫存、不套用）：雷達 sonnet 5.5＋high 搜 32 次收 5 則（daily 當天 medium 搜 11 收 1）；分類 43 則 high 2 次呼叫共 126 秒、與 daily 當天差 1 則 |
| **同日追加（使用者「A B go」）** | 只換值、不換形狀：`--model opus --effort xhigh`（flag 與順序不變，能力檢查、白名單、cwd 全部不變）；分類／T2／摘要時限 8／3／5 → 12／4／8 分、雷達 16 → 18 分、總時限 400 → 440（已 `register_daily_task.py --apply`，比對無差異）、預期時間 60 → 80。執行紀錄每次呼叫多 `usage`（四個 token 計數）與 `cost_usd`，只讀 result 事件、不改判定。雷達市場題 6 → 10（四個區段的瓶頸供應鏈財報）、prompt 搜尋上限 32 → 36。smoke：同一份批次 opus＋xhigh 雷達 33 次 199 秒收 5、分類 30 則一次 239 秒 |

### Sandbox impact review 結論（2026-10-27：分類前的內文——failure log #105）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | daily ⑥ `python -m engine_b.cli list --status pending --by-priority --triage-batch --json`（**argv 不變**）截上限前多做一件事：替「來自 feed（有 `source_class`）、沒有 `raw_text`、也沒有雷達事實句」的 pending lead 抓全文（`engine_b/lead_text.py::attach`）。**連線主機不新增**：與 ⑩a 語意預篩同一組 fetcher（`engine_b/semantic_prescreen.py::fetcher_for`）——EDGAR `www.sec.gov`（主文件；6-K／8-K 另讀索引頁 `<accession>-index.htm` 的 Type 欄、抓 EX-99.x 附件最多 3 份，`fetchers/edgar.py::fetch_filing_exhibits`，UA 與主文件同一個 `_build_headers`）、MFN `mfn.se`、harvest 登記的一手 feed 同主機；一輪最多 20 份（`FETCH_LIMIT_PER_RUN`），⑥ 時限 3 → 6 分鐘。只寫 `library/private/semantic_text/<lead_id>.txt＋.json`（⑩a 原本就寫的存檔，不取鎖；meta 多 `exhibits_checked`，舊的只有封面的 6-K／8-K 存檔下一次會重抓）。批次列多 `body_status`（封閉字彙 8 個）與 `body_text`（前 3,000 字）；看不到任何內文的（沒有 fetcher、抓不到、超過本輪上限）**不在批次、不佔分類上限、留在 pending**。⑦a prompt 多帶 `body_text`／`body_status`／`radar_fact`／`radar_publisher`（`crons/llm_step.py::_prompt_lead`），`crons/triage_prompt.md` 多規則 9。心跳段 3「未 triage」那一行與 ⑤「未 triage」格多「其中無內文 N」（`lead_text.held_pending`：只看本機原文欄、雷達事實句、存檔在不在，**不連網**）；drain 段 0 列出那幾則。不寫任何 authority、不改 lead 狀態機、不發通知 |
| **2 canonical skill／prompt／本檔** | 本節；本檔 daily 流程圖 ⑥；`crons/triage_prompt.md` 規則 9；`docs/reports/phase7/failure-log.md` #105。不動 `skills/signal-triage/SKILL.md` 的判準（可引用性不放寬：分類器只是看得到原文了） |
| **3 最窄 rule** | daily argv 不變；不新增 step、allowlist、APP 路由、rule；`.codex/rules` 固定條目數不變。測試用的 `--no-fetch` 只關掉抓取（要抓的記「超過本輪抓取上限」、不送分類），不放寬任何東西 |
| **4 contract test** | `tests/test_lead_text.py`（11 條；變異 6／6 轉紅：無內文的也送、附件不放封面前、舊封面存檔照用、prompt 不帶事實句、附件看檔名、心跳不印）：附件看 Type 欄不看檔名（GFS 的 `gfpressreleasefinal.htm`）、`/ix?doc=` 連結；6-K 附件在封面前、10-Q 不抓附件；索引頁抓不到＝抓不到、不留只有封面的存檔；#105 前只有封面的存檔會重抓、新版逐字含舊文；八個狀態各一則、只有帶內文的送分類、順序不變、截斷標明；`--no-fetch` 不呼叫 fetcher；`held_pending` 只數 pending、不連網；prompt 帶全文與事實句、不帶雷達理由、規則 9 寫明；端到端 `list --triage-batch --json --no-fetch` 的 stdout 不含無內文的、stderr 說出來；心跳那一行與「只能用不連網那一支」。`tests/test_triage_batch.py` 的真庫測試加 `--no-fetch`；`tests/test_daily_task.py` ⑥ 時限 6；`tests/test_radar.py` 的批次測試讓雷達 lead 帶事實句（真實資料的形狀）。相關 15 個測試檔 482 條全過 |
| **5 端到端 smoke** | 真資料（EDGAR UA 以環境變數覆寫成不含個資的字串）：09-01 起理由寫「原文為空」一類的 no_go 43 則——雷達 21 則全部帶得出事實句；EDGAR 8 則全部抓到（POET、CCXI、TSLA、GFS、TSEM 一份是附件在前，TSM 與 TSEM 兩份沒有 EX-99、主文件就是內容）；MFN／Sivers 官網 7 則抓到；另 7 則是 X 貼文只有一條短網址（有 `raw_text`，不在本修法範圍，見 failure log #105 處置欄）。GFS 6-K 原本的存檔 950 字只有封面，附件其實是「GlobalFoundries 獲選在紐約營運兩座新晶圓廠（美日協議）」 |
### Sandbox impact review 結論（2026-12-15：daily ②c 財報落後自動補）

使用者 2026-12-15「Ok go」。重做下面 10-21（日韓財報）與「台股季報股數」10-05 兩份 review 的第 3 步「要改成排程必須重做本 review」。
事發：三個入口只准互動跑、代價交給心跳段 1 的計數器——那一行一個月沒人讀：11-15～12-15 日本 12 檔、韓國 7 檔、台股 1 季落後，
三條線卡與已定價那一格一直用舊一期的財報。「漏抓補得回來」（L10）對資料成立，對用它的東西不成立。

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | daily 多一步 ②c `python -m engine_c.filing_autosync`（寫入、連網、非 essential、時限 15 分）。它先零網路判三個來源（台股季報股數 `tw_share_capital.lagging`、日本 `edinet_history.filing_freshness` 的 `lagging_due`、韓國 `dart_history.filing_freshness` 的 `lagging_due`——與心跳那幾行同一支）：**沒有已過法定期限、庫裡還沒有那一期的檔就不連網**；有，且其中一期的期限在上一次補當天或之後（＝過了期限還沒為它補過）才補；補過仍落後（對方遲交，例 6594.T）每 7 天重查一次。補＝只走各模組既有的 sync（日韓 CLI `--sync`、台股 `sync_latest`），連的主機、寫的表、快取、key 的讀法與遮罩都和互動跑一模一樣（`api.edinet-fsa.go.jp`、`opendart.fss.or.kr`、`mopsov.twse.com.tw`；Engine C `fundamental_history`、`tw_share_capital_observations`，可重建投影）；**不回補、不整檔重建、不全部重抓**。範圍是那個來源的整份名冊（多一檔幾乎不多花；模組的上一輪報告是整份名冊的，只跑幾檔會蓋掉其他檔的紀錄）。多寫一個自己的紀錄檔 `library/private/engine_c/filing_autosync.json`（每個來源最後一次補的時間與結果；derived、不是 authority）。寫入身分：daily 子行程的 `STOCKBOT_WRITER_OWNER=scheduled`——日韓模組寫庫時改用 `engine_b.writer_lock.env_owner((interactive, scheduled))` 持鎖（daily 外層那把鎖已在，nested、不動 TTL；原本寫死 interactive，在 daily 底下會撞鎖）。不跑 LLM、不碰任何人工 gate |
| **2 canonical skill／prompt／本檔** | 本節；上面 Daily 失敗長相表 ②c 一列；下面兩份舊 review 的第 3 步加指向；Engine C 命令段加一行。不動任何 skill、prompt；排程 drain 的 prompt 不提它 |
| **3 最窄 rule** | `.codex/rules` 仍 0 條（daily 不經 Codex）；harvest 不碰；daily 只多一條固定 argv。**排程 drain 不放行**：`filing_autosync` 入口、日韓模組的 CLI 入口（連網之前）與寫庫那一刻各擋一次，身分只收 interactive／scheduled，`scheduled_drain` 與未知值 fail closed（`WriterOwnerRefused`）。台股模組本身不持鎖（同互動跑），由 daily 外層鎖與 ②c 入口的身分檢查約束 |
| **4 permission contract test** | `tests/test_codex_daily_permissions.py::test_filing_syncs_reach_daily_only_through_the_autosync_step`（daily 只有 ②c 這一條碰到三個模組、直接叫模組不行；rules、harvest 沒有；心跳不得 import 它與抓取函式、不得出現 key 名稱）＋`::test_the_autosync_step_only_syncs_and_refuses_the_drain_identity`（只走 sync、沒有回補／重建／全部重抓；三支都用 `env_owner((INTERACTIVE_OWNER, SCHEDULED_OWNER))`）；`tests/test_filing_autosync.py`（判斷六格、只補落後的來源、同日不重跑、乾跑不寫、一個來源壞掉不帶走其他、錯誤訊息遮掉兩把 key、排程 drain 身分在入口與日韓模組連網前被拒）；`tests/test_writer_lock.py::test_env_owner_reads_the_identity_and_fails_closed_outside_the_allowed_set`；`tests/test_daily_task.py` 步驟表與續期計數 |
| **5 端到端 smoke** | 2026-12-15 真實工作樹、照 daily 的條件（外層先以 `scheduled` 身分持鎖，子行程帶 `STOCKBOT_WRITER_OWNER=scheduled`）：①`filing_autosync` exit 0——台股沒有落後、韓國沒有落後、日本「仍落後 1 檔（6594.T）：2026-12-15 補過、對方還沒交，2026-12-22 再查」，三個都沒連網；②`edinet_history --sync` 以 scheduled 身分真寫一次 exit 0，跑完外層鎖仍由 scheduled 持有（nested 沒拆鎖）；stdout、stderr、`last_write_report.json` 掃兩把 key 0 命中；③`scheduled_drain` 身分跑 `filing_autosync` 與 `dart_history --sync` 都 exit 2、沒連網。⚠ **L13 真驗收等 12-16 05:1x 真排程**：`daily_run_2026-12-16.json` 有 `02c_filing_autosync` 一列 exit 0、stdout 有一行「財報落後自動補｜…」寫出三個來源各自的判斷；心跳日韓那一行若仍有落後，處置句是 daily ②c 那一句、不再叫人手動跑 |

### Sandbox impact review 結論（2026-10-21：日韓財報來源 S1–S4——EDINET、OpenDART）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | 兩個新的**互動式**入口 `python -m engine_c.edinet_history`、`python -m engine_c.dart_history`：只連官方主機 `api.edinet-fsa.go.jp`（コードリスト `disclosure2dl.edinet-fsa.go.jp`，不帶 key）與 `opendart.fss.or.kr`；key 只從 `.env` 讀，每一條離開抓取層的字串先遮罩（例外、報告、快取掃描 0 命中）。寫 Engine C SQLite 的 `fundamental_history`（可重建投影，L10；`--replace` 只刪自己來源的列），寫入那一刻持 writer lock；快取只留白名單列（`library/private/engine_c/{edinet,dart}/`，原檔不留、PDL1.0 內容不進 repo）。**不在無人值守路徑上**。無人值守路徑上只多**讀**與一個既有序列：daily ⑬ materialize（argv 不變）的日韓頁三題改讀新列；心跳段 1 多一行「日韓財報」（只讀本機）；daily ②b 的匯率步驟因為表上出現 KRW 季營收，多抓一條 FRED `DEXKOUS`（同一主機、argv 不變）。S1 的 `fundamental_history` CHECK 遷移（加 `revenue_half`、`operating_income_half`）已於 10-21 對正式庫 `--apply`（10,106 列對帳一致） |
| **2 canonical skill／prompt／本檔** | 本節；本檔「Engine C」命令；計畫 `docs/plans/2026-10-21-002-feat-jp-kr-filings-plan.md`；ROADMAP「海外財報來源」③④。不動任何 skill、prompt |
| **3 最窄 rule** | daily argv 不變；不新增 step、allowlist、APP 路由、rule；`tests/test_codex_daily_permissions.py::test_edinet_and_dart_history_stay_interactive_entries` 鎖住 rules、harvest、daily 步驟不得出現兩個入口、心跳不得出現抓取函式與 key 名稱；要改成排程必須重做本 review——**2026-12-15 已重做**：`--sync` 改由 daily ②c 在落後時自動跑（上面「daily ②c 財報落後自動補」那一節），那條測試由 `test_filing_syncs_reach_daily_only_through_the_autosync_step` 取代 |
| **4 contract test** | `tests/test_edinet_history.py`（DEI 決定 context、member context 不收、白名單歧異拒寫、只扣自己保有、`－`＝0、缺那一行拒寫、股類／核對、七種具名結局、身分對不上整份不用、下半年的 PIT、缺上半年不估、年度列不寫、key 不外洩、節流、限流退避後中止並計數、コード 0／多筆拒收、整輪端到端與快取、CHECK 沒遷移不寫、路徑上各層的半年缺席、心跳兩條）變異 10／10；`tests/test_dart_history.py`（單季與累計欄、第 1 分期核對、IS／CIS 歧異、可知日對不到拒寫、股數只算普通股與四種寫法、第四季 filed 取較晚、901 中止、key 不外洩、晚知道計數、非 12 月決算、新鮮度）變異 9／9；S1 `tests/test_three_questions_semiannual.py` 變異 7／7 |
| **5 端到端 smoke** | 韓國：6/6 檔寫入 416 列（清單 21 期全用、拒寫 0、第四季推 10／檔；更正版晚知道 12 期——曉星重工 2024 年報原件 03-12、只拿得到 08-14 更正版）；股數第一輪只認「보통주」漏了삼성전기、HD 현대일렉트릭兩檔（寫法是「…(보통주)」「보통주식」），當下修（L17）；KRW 匯率 1,246 筆；materialize 後韓國 6 頁三題①與營收序列 6/6 有值。日本：書類一覧 1,946 天＋文件 246 份（約 70 分鐘、2,170 次呼叫、失敗 0），13/13 檔寫入 512 列、拒寫 0；3110.T 上半年 FY2025 營收 57,412,000,000／營業利益 9,454,000,000／股數 36,580,712 與原文一致；同一份書類重列兩天（6268 S100WHTQ）當下修成以 docID 去重；materialize 後已定價① 12/13 有值＋5016.T 窗不滿三年、營收序列 13/13；快取與報告掃 key 0 命中 |

### Sandbox impact review 結論（2026-10-14：個股頁 S3e——事件之後跟組比）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | 無人值守路徑上只多**讀**：daily ⑬ materialize（argv 不變）每輪多讀一次 Event Watch registry、leads store、thesis lifecycle（本機檔，與候選板同一組讀取），每頁多讀 Engine C 日線（唯讀連線，與三題同一支）；個股頁 payload 多 `event_reaction`、填得滿表 B5「相對同組的反應」讀 `@event_reaction`。不寫任何檔、不連網、不跑 LLM、不碰任何 authority；**不改 watch 狀態**（只讀 `woken_by`／`judgments`） |
| **2 canonical skill／prompt／本檔** | 本節；`docs/ARCHITECTURE.md` 首屏「事件之後跟組比」；個股頁 plan S3 表 S3e。不動任何 skill、prompt |
| **3 最窄 rule** | daily argv 不變；不新增 step、allowlist、APP 路由、rule；APP 仍無寫入端點 |
| **4 contract test** | `tests/test_event_reaction.py`（基準與第 n 日、還沒滿與組員不足、跨交易日曆、同一則新聞一件、只收三種醒法與確定檢核點、as-of、頁面合約只算有相對報酬的、前端只照抄）；變異 9／9 |
| **5 端到端 smoke** | 真資料：聯亞、高力、全新的「研究等的日子」（10-12，9 月月營收後重寫）各一件，1 日相對同組 +8.05%／+1.73%／+6.84%，5 日與 20 日寫「還沒滿」；AEHR 有事件但不在任何組（具名缺席）；COHR 只有 AI 標旗與判定沒觸及（照數寫、不算）；AVGO 只有估計日期的檢核點（照數寫、不算） |

### Sandbox impact review 結論（2026-10-14：人工觀測的取代鏈收多值——取代鏈 A）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | Engine C SQLite 多一張 append-only 表 `manual_observation_relations`（`get_conn` 的建表一併建；ignored private runtime）。寫入端兩個：互動的 `python -m engine_c.observation_relations add`（mechanical 欄位直接寫；判斷欄位只在 `library/private/engine_c_observations/` 寫 `pr_*` 提案）與既有的 `python -m engine_b.todo complete-observation`（判斷欄位的關係在使用者 go 之後才寫）。無人值守路徑上只多**讀**：daily ⑬ materialize（argv 不變）的三題、會不會死、營收結構、基期讀取改由同一條「哪幾筆生效」規則取（多讀一張小表）；`todo sync`（daily 已在跑）多收 `pr_*` 提案。`manual_fields` 投影的勝出者改成只從生效列挑——2026-10-14 遷移時只有 AXTI runway 一格的勝出者換了（閘門測試列 → 原觀測）。不連網、不跑 LLM、不碰圖 |
| **2 canonical skill／prompt／本檔** | 本節；本檔「Engine C」命令；`docs/ARCHITECTURE.md` §8.1「取代與並存關係」；ROADMAP「人工觀測的取代鏈收多值」。不動任何 skill、prompt |
| **3 最窄 rule** | daily argv 不變；不新增 step、allowlist、rule；寫入只在互動 CLI 與既有的 complete 入口 |
| **4 contract test** | `tests/test_observation_relations.py`（一筆關掉兩條鏈、as-of 看得到關係之前、拒收八種不合法、判斷欄位要收據、投影只從生效列挑、冪等、刻意並存不算重複、`allow_parallel` 留紀錄、基期的祖先引用走關係、刻意並存的雙幣別不叫人寫更正、營收結構同一條規則、計數器分開寫並存、判斷欄位走同一道 gate、drop 收提案不換號重生、提案前先檢查）；變異 16／16 |
| **5 端到端 smoke** | 遷移前本機備份＋還原驗證（20261014T072251Z）；`scripts/migrate_manual_relations_20261014.py` 先驗證後寫：ledger 401 列一列未改、取代關係 11 筆（mechanical 10 組）、判斷欄位 4 份提案鑄 [754]–[757]；closure-gate「同一期間有多筆生效觀測」14 → 4（2026-10-15 使用者 go 四號 → 0）；manifest 與對帳在 `library/private/migrations/20261014_manual_relations/` |

### Sandbox impact review 結論（2026-10-14：個股頁 S3d 第二段——台股年報地區別、押的那一塊、三題③拆兩行）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | 新的**互動式**入口 `python -m engine_c.tw_region_revenue --backfill`：下載 MOPS 財報區（`mtype=A`，主機與股東會年報、月營收同一台）的年度財報 PDF、本機抽字，寫 Engine C SQLite 的 `tw_region_revenue_observations`（ignored private runtime、可重建，L10）。**不在無人值守路徑上**。無人值守路徑上只多**讀**：daily ⑬ materialize（argv 不變）每頁多讀那張表與層代表公司宣告（同一輪載一次），payload 多 `revenue_mix.regions` 與 `bet_share`；心跳段 1 多一行「台股年報地區別」（只讀本機）。不跑 LLM、不碰圖。三題③拆兩行、placeholder 拆兩組只改計算與寫入端檢查 |
| **2 canonical skill／prompt／本檔** | 本節；本檔「台股年報地區別」；`docs/ARCHITECTURE.md` 首屏「營收從哪來」；個股頁 plan S3 表；敘事契約（`alpha/narrative/contracts.py` 的 placeholder 字彙與 `brief_frame` position 題目）。不動任何 skill、prompt |
| **3 最窄 rule** | daily argv 不變；不新增 step、allowlist、APP 路由、rule；APP 仍無寫入端點；要改成排程必須重做本 review |
| **4 contract test** | `tests/test_tw_region_revenue.py`（營收欄靠合計認、兩欄四欄年份倒過來都認得、同一欄對上兩年不收、加不起來整塊不收、不是地名不收、「其他」不算地名、每個標題都看、依什麼分照原文、同一結果只更新抓取時間 A→B→A 讀到 A、可知日前看不到、只給台股、分部缺席不被地區吃掉、心跳計數）；`test_tw_region_revenue_stays_an_interactive_entry_and_the_heartbeat_only_reads`；`tests/test_revenue_mix.py`（押的那一塊）；`tests/test_three_questions.py`、`tests/test_narrative_v2.py`、`tests/test_candidates.py`（三題③兩行、兩組 placeholder、寫入端引用要有值、任一行有值算量得到）；地區別變異 28／28 |
| **5 端到端 smoke** | 真資料：17 檔名冊台股回補 2025 年度年報，17/17 有值（欣興第一輪沒收、修成每個標題都看之後收下）；歸屬基準 9 檔客戶所在地、1 檔營運地點（高力）、7 檔那一節沒寫；ATS.VI、IQE.L 兩份敘事換版只改 placeholder 名稱（寫入端檢查照過，IQE.L 兩條反證換新 watch 號、條件與到期不變） |

### Sandbox impact review 結論（2026-10-14：個股頁 S3d 第一段——營收結構接上 B3）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | daily ⑬ materialize（argv 不變）每頁多讀一次 Engine C `manual_observations` 的四個欄位（分部／產品線占比、客戶集中度、backlog；本機、唯讀、同一個 `get_conn`）；個股頁 payload 多 `revenue_mix`、填得滿表 B3 兩格讀 `@revenue_mix`／`@backlog`。不寫任何檔、不連網、不跑 LLM、不碰任何 authority |
| **2 canonical skill／prompt／本檔** | 本節；`docs/ARCHITECTURE.md` 首屏「營收從哪來」；個股頁 plan S3 表。不動任何 skill、prompt |
| **3 最窄 rule** | daily argv 不變；不新增 step、allowlist、APP 路由；APP 仍無寫入端點 |
| **4 contract test** | `tests/test_revenue_mix.py`（只畫頂層占比、前一次逐字對名稱、生效那一筆、同期兩筆不挑、as-of 只看已記錄的、文字照抄先印第一句、讀不到≠沒有紀錄、前端只照抄）；變異 6／6 |
| **5 端到端 smoke** | 真資料：聯亞（產品線 99.2%、前四大客戶 70.5%、年報無在手訂單揭露）、AT&S（Microelectronics 62.6%，前一次 45.4%）、COHR、AAOI、SK hynix 逐頁可讀；119 頁裡 35 頁有占比、29 頁有客戶集中度、31 頁有 backlog（B3「產品、地區、客戶比例」有值 41 頁，原本 0）；Engine C 有 5 組同期兩筆生效的觀測（LYC.AX 兩欄、META、MP、SOI.PA），頁上照寫不挑一個 |

### Sandbox impact review 結論（2026-10-09：個股頁 S3c 路徑上各層——層代表公司宣告 ledger）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | 新目錄 `library/private/alpha/layer_representatives/`（ignored private、append-only）；寫入端只有互動的 `python -m alpha layer-reps`。無人值守路徑上只多**讀**：daily ⑬ materialize（argv 不變）每輪讀一次這個目錄、同一輪 `structure_table` state artifact 的 `chain`、名冊與 Engine C 的營收與匯率（與「吃到多少」同一組讀取），個股頁 payload 多 `path_layers`、填得滿表 B2「路徑上各層」讀 `@path_layers`；心跳段 2 多一行「層代表公司宣告 N 份｜過重看日 M」。不連網、不跑 LLM、不寫任何 authority、不碰圖 |
| **2 canonical skill／prompt／本檔** | 本節；本檔「層代表公司宣告」命令；`docs/ARCHITECTURE.md` 首屏「路徑上各層」；個股頁 plan Amendment G 與 S3 表。不動任何 skill、prompt |
| **3 最窄 rule** | daily argv 不變；不新增 step、allowlist、APP 路由；APP 仍無寫入端點；寫入只在互動 CLI |
| **4 contract test** | `tests/test_layer_reps.py`（形狀封閉 15 列、分部名稱逐字、id 綁內容、as-of 與撤回、寫入端名冊／出處／取代鏈、同一家同口徑只代表一層、不碰層說明 ledger、心跳 0 也印）；`tests/test_path_layers.py`（截在本公司之前、上游不收、固定成分年增、14 週不比、只有錨有值不算、缺席字彙封閉、頁面合約拿掉同層各家）；`tests/test_stock_page_s5b_charts.py`（前端只照抄、不排序）；變異 12／12 |
| **5 端到端 smoke** | 真資料：101 個路徑節點、108 家公司一輪 5 秒；8 份宣告（聯亞→InP 磊晶、Lam＋應材→半導體設備、景碩→IC 載板、日東紡電子材料→玻纖布、Soitec Edge & Cloud AI→Photonics-SOI、Lumentum Components→EML、AAOI Data Center→可插拔模組、華明→分接開關）有值 2 層、其餘 6 層照寫缺什麼（分部沒有季序列、海外季營收沒接） |

### Sandbox impact review 結論（2026-10-08：個股頁 S3b 吃到多少——歷史匯率 FRED H.10）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | daily ②b（`02b_history_incremental`，argv 不變）**多連一個外部來源**：`fred.stlouisfed.org` 的公開 CSV（不用金鑰；`fetchers/fred.py`），每個需要的幣別一次請求（現在只有台幣——從營收序列導出），寫 Engine C 新表 `fx_history`（可重建投影：同一天重抓覆寫；建表即可，不用遷移）。抓不到只讓那一個幣別記 `unavailable`、不擋整步；summary 多 `fx` 一格（daily 印得出來）。daily ⑬ materialize（argv 不變）每頁多讀 Engine C 的月營收／季營收／匯率（唯讀），payload 多 `capture`、B2「吃到多少」讀 `@capture_ratio`。不跑 LLM、不碰任何人工 gate |
| **2 canonical skill／prompt／本檔** | 本節；`docs/ARCHITECTURE.md` 首屏「吃到多少」；個股頁 plan「S3 拆段」 |
| **3 最窄 rule** | daily argv 不變；不新增 step、allowlist、APP 路由；CLI 多 `--no-fx`（互動用）；APP 仍無寫入端點 |
| **4 contract test** | `tests/test_capture.py`（FRED 表頭與假日、幣別從資料導出、一個幣別失敗不擋、重抓覆寫、匯率公布上界（原 7 天，R2 C1 改 10 天）、季均價整季頭尾與報價方向與同天兩值、台股三個月成季與可知日、會計季錯位不估、三者最晚可知與 as-of 回放、營收路從資料判、三種缺席）；`tests/test_page_schema.py`（B2 吃到多少三種讀法）；`tests/test_stock_page_s5b_charts.py`（前端只照抄）；變異 9／9 抓到 |
| **5 端到端 smoke** | 真資料：台幣 1245 筆日匯率（5 年）；聯亞 2026Q2 每 10 億美元錨對應 23 萬美元營收（換回台幣約 740 萬元，與 brainstorm 第二輪畫布的 7.4 百萬元一致）、AXT 29 萬美元（畫布同數）；MRVL 會計季 8 月初結束照實缺席 |
| **續（同日，R2 條件 C1、C2 與 N6）** | 執行面不變（argv、讀的表、寫的表、外部來源都一樣）；只改兩條判定：匯率公布上界 7 → 10 天（週一假日延到週二、再留兩天；`engine_c.history.FX_PUBLICATION_LAG_DAYS` 與 `alpha.capture.FX_KNOWN_LAG_DAYS` 相等由測試守）；會計期長度與曆季差超過 5 天、沒有起始日、兩期對到同一曆季——「吃到多少」的公司季與錨的加總都不算（`alpha/demand_anchor.py::period_length_problem` 一條）。contract test：`tests/test_capture.py`（2026-01-12 的匯率 01-19 看不到、01-22 看得到；14 週與沒有起始日；兩期同季不挑）、`tests/test_demand_anchor.py`（錨的對稱面）；變異 7／7。真資料：31 頁、521 季不變（值與可知日都同），只有 FN 2022Q3、FORM 2022Q4、KLIC 2025Q3、LRCX 2024Q1、MTSI 2024Q4 五季變成具名缺席；雲端四大 76 期全是整曆季、錨 0 期受影響 |

### Sandbox impact review 結論（2026-10-08：個股頁 S3a 需求錨序列——Engine C 現金資本支出、名冊補 Amazon）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | daily ②b（`02b_history_incremental`：`engine_c.history_backfill --incremental`，argv 不變）多寫兩種 metric（`capex_quarter`／`capex_annual`）——同一張表、同一個 SEC companyfacts 請求（不多打一次）；名冊多了 `co:amazon`（[753]），daily 的宇宙多一檔（價格、快照、EDGAR 各一次）。daily ⑬ materialize（argv 不變）多讀 `config/demand_anchor_series.json` 與 Engine C `fundamental_history`（唯讀，一輪一次）；個股頁 payload 多 `demand_anchor`、填得滿表的 B2「錨的變化」改讀 `@demand_anchor`。DB CHECK 遷移是互動一次性的（`python -m engine_c.migrate_fundamental_metrics --apply`，2026-10-08 已跑：備份＋對帳 8625 列）——**不進 daily**；未遷移的庫新 metric 只略過並計數（`LATE_METRICS`）。不連新的外部服務、不跑 LLM、不碰任何人工 gate |
| **2 canonical skill／prompt／本檔** | 本節；`docs/ARCHITECTURE.md` 首屏「需求錨序列」；個股頁 plan「S3 拆段」。不動任何 skill、prompt |
| **3 最窄 rule** | daily argv 不變；不新增 step、allowlist、APP 路由；APP 仍無寫入端點 |
| **4 contract test** | `tests/test_engine_c_capex.py`（年初累計差分、直接單季不衍生、隔年才有直接數字時中間那一年仍有衍生值、減數取當時已知版本、季報近 12 個月欄不當年度、APO 型重列年度照存、兩個 tag 不同數拒寫、營收不受影響）；`tests/test_demand_anchor.py`（四家都申報才加總、as-of 回放、可知日／版本日、曆季 ±10 天、幣別不換算、會計季單一型、名冊缺代號整條缺席、三種缺席、設定檔 fail closed）；`tests/test_page_schema.py`（B2 三種讀法）；`tests/test_engine_c_history.py`（三處字彙＋最新 CHECK 遷移列全）；變異 8／8 抓到 |
| **5 端到端 smoke** | 真資料：雲端四大各 19 季（MSFT FY26 Q4＝FY−9M 358 億、GOOGL 2026Q2＝H1−Q1 449 億、AMZN 直接 542 億）；錨序列 2026Q2 1,651 億美元、年增 +87%（與 brainstorm 第二輪畫布手算一致）；as-of 2026-07-27 回放 2026Q2 缺席並寫出缺 MSFT、AMZN、META；AMZN 的近 12 個月欄 25 筆不存；個股頁 COHR、AXTI、聯亞、奇鋐、KLIC 的「錨的變化」有值、MSFT、AMZN 照實寫走不到錨；390px 溢出 0、字疊字 0 |

### Sandbox impact review 結論（2026-10-08：個股頁 S5b 圖表元件與示意圖、S5c 手機量測）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | daily ⑬ materialize（argv 不變）多讀 `library/private/research_notes/diagrams/` 的 `*.json`、`*.svg`、`*.check.json`（唯讀；目錄不存在＝0 張）與 `library/raw` 的檔案存在檢查；個股頁 payload 多 `diagrams`（data URI）、閱讀頁每層多 `diagrams`、artifact 多 `diagram_rejections`；三題營收序列 line 的 `detail` 多 `currency`。**不寫任何新檔**：量測紀錄只由互動的 `scripts/check_diagrams.py`／`scripts/draw_diagram.py` 寫（要本機 Edge，不進 daily）。不連網、不跑 LLM、不碰任何 authority |
| **2 canonical skill／prompt／本檔** | 本節；本檔「技術示意圖」三行；`docs/ARCHITECTURE.md` 首屏「圖表元件」與 §6「示意圖」。不動任何 skill、prompt |
| **3 最窄 rule** | daily argv 不變；不新增 step、allowlist、APP 路由；APP 仍無寫入端點；CSP 不變（原本就是 `img-src 'self' data:`）；`?selfcheck=1` 只在帶參數時在瀏覽器裡量、不連網 |
| **4 contract test** | `tests/test_webapp_diagrams.py`（會執行或載入外部的 SVG 不嵌、出處與節點必填、**沒量過／圖改過沒重量／字疊字／壓框線／舊版量測／量到 0 段字都不嵌且說為什麼**、量測紀錄不被當成一張圖）；`tests/test_draw_diagram.py`（斷行不拆英文字、避頭避尾、箭頭換行保留空白、最後一行不只剩兩個字、框中框下一行不壓框線）；`tests/test_stock_page_s5b_charts.py`（圖只照抄稽核區的值、selfcheck 只在帶參數時跑且不連網）；變異 5／5 抓到 |
| **5 端到端 smoke** | 真資料：三張圖 `check_diagrams` 字疊字／出框／壓框線 0（截圖抓到量測當時沒量的壓框線後補量測、重畫）；反向對照四種問題各抓到、量測閘四種情況各擋到；materialize 後個股頁 B4 與閱讀頁拿到圖、`?selfcheck=1&w=390` 溢出 0（見個股頁 plan S5 列） |
| **續（同日，個股頁 plan Amendment F：頁首「做什麼」與示意圖位置表）** | daily ⑬ argv、讀的路徑、寫的檔都不變：示意圖說明檔多一個 `geometry`（位置表，只由互動的 `scripts/draw_diagram.py` 寫，同一個私有檔）；載入閘多一項檢查（位置表綁 SVG、落在圖內、一節點一格、聯集＝`nodes_shown`，不過不嵌）；個股頁 payload 多 `what_it_does`、每張圖多 `width`／`height`／`boxes`。不連網、不跑 LLM、不碰任何 authority。contract test：`tests/test_stock_page_what_it_does.py`、`tests/test_webapp_diagrams.py`（位置表六種情況）、`tests/test_draw_diagram.py`（位置表與 rect 同步、一節點兩格擋、`nodes_shown` 對不上不畫）；變異 11／11 抓到 |

### Sandbox impact review 結論（2026-10-07 下午：向你要文件另一區、提供文件才算 go；①處理數字；分類上限 90／總時限 400；備份上傳重試；雷達搜尋上限照實寫）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | 使用者 10-07 指示（「隔離一區讓我知道 也不要讓我直接 go 提供文件才算 go」「我們做了哪些處理的數字也要印」「Daily 備份看要不要設 retry」）。⑪ standing-go：`config/standing_authorization.json` 的 `authorized` 變空（`source_trace_review` 移到 `never`）——段 2b 照跑、0 候選，**少一個能力、沒有新能力**。`todo dispatch <n>`（互動）必附 `--doc <檔案或網址>`，檔案要真的在、在 repo 裡的只收 `library/private/` 底下；寫 lead 的 `trace_user_document`、排回觸發字 `user_document`（`USER_REQUEUE_TRIGGERS` 多一個，排序照舊讀）。`leads.advance` 每次轉移多寫一筆 `transitions`（時間、從、到；所有呼叫 advance 的寫入者都會寫，含 daily 的排回）。⑱ 心跳第 3 段與短版 ③／③b 分兩區（唯一名單 `todo.actionable_items()`／`todo.document_requests()`）；短版 ① 多一行處理數字（唯讀 lead registry）。⑦a：每輪最多 3 次呼叫（90 則），與原本同一組零工具 argv、每次 timeout 8 分（實測 30 則 240 秒）；各步加總 363 → 總時限 360 → **400**，已跑 `register_daily_task.py --apply`。①c 雷達：只改提示字（搜尋上限 12 → 24，照題目數算得出來的數）。⑯ 備份：Drive 三段（找資料夾、上傳、輪替）各自對暫時性錯誤（429／5xx、連線中斷、逾時）重試，間隔 10 秒、30 秒；授權錯誤與其他 4xx 不重試；上傳成功後輪替才失敗不再標成上傳失敗（另記 `rotation_error`）。同一組主機，最壞多約 40 秒＋兩次上傳時間，在 ⑯ 的 15 分內。 |
| **2 canonical skill／prompt／本檔** | `config/standing_authorization.json`、`config/daily_routine.json`（`triage.daily_limit`、`llm.triage_timeout_minutes`、`schedule.execution_time_limit_minutes` 與各自 `_doc`）、`config/lead_ref_keys.json`（`trace_user_document`）、`crons/radar_prompt.md`；AGENTS「授權介面唯一」兩處（使用者原話）；`skills/daily-brief/SKILL.md`（dispatch 必附文件、③b 呈現）；本節、常用指令的 `dispatch`／`standing-go` 兩行；`docs/ARCHITECTURE.md` 常規授權那一列。 |
| **3 最窄 rule** | `.codex/rules` 仍是 0 條；沒有新增任何放行。回滾：config 改回（`authorized` 放回 `source_trace_review`、`daily_limit` 30、`triage_timeout_minutes` 15、總時限 360）並重跑 `register_daily_task.py --apply`；備份重試設 `DRIVE_RETRY_DELAYS_SECONDS = ()` 就是不重試。 |
| **4 contract test** | `tests/test_standing_authorization.py`（shipped 的斷言翻面：向你要文件在 never、authorized 為空；跳過規則改用測試自己的 legacy config 驗——用 shipped 的會恆綠；10-07 事發形狀：shipped config 下 standing-go 不碰文件要求）；`tests/test_engine_b_todo.py`（沒附文件拒收且 lead 不動、附網址排回並記在 lead 上、追蹤區的檔拒收、不存在的檔拒收、go 邊界字）；`tests/test_heartbeat.py`（待你決定與等你提供的文件各自等於 SSOT、文件要求不進 go 行）；`tests/test_daily_digest.py`（處理數字：窗內的分類與研究終局、窗外不算；③b 隔區）；`tests/test_engine_b_leads.py`（轉移紀錄、非法轉移不留）；`tests/test_backup_entrypoint.py`（500 兩次後成功、403 不重試、重試用完照報、輪替失敗不算上傳失敗、連線錯誤算暫時性）；`tests/test_daily_task.py`（加總 363 < 400）。另：`scripts/verify_test_nonvacuity.py` 9 個對不上的突變點修好（7 個改對到現行程式、逐一驗過會紅；2 個隨 Phase 0 退役移除）。 |
| **5 端到端 smoke** | `register_daily_task.py` dry-run 差異只有 `execution_time_limit_minutes: 360 → 400`，`--apply` 後再 dry-run 無差異；以真資料產短版：③ 待你決定 [712][715][719][721]、③b 等你提供的文件 [716][720][722][724][725]（說明都改成「提供文件才算 go」）、① 第二行印處理數字（分類分 LLM／互動／機械三格，照 `decided_by`）。Drive 暫時性失敗無法在本機重現，以假 service 驗；⚠ 端到端驗收是 10-08 05:30 真正的排程觸發。 |
| **互動工具** | `scripts/triage_catchup.py`（**互動用，不進 daily 清單**）：積壓時在互動 session 補跑分類，走 daily ⑥⑦a⑦b 同一條路（同一組零工具 argv、prompt、schema；`triage-apply` 逐則驗證後才寫；分類依執行器記成 `claude-p:<session>` 或 `codex-exec:<session>`，所以①的「LLM／互動」照實）；沒持互動 writer lock 拒跑；批次與結果只寫 `--out`。測試 `tests/test_triage_catchup.py`。 |

### Sandbox impact review 結論（2026-10-07：Discord 改送短版；daily ⑪b–⑪e 每日摘要；①c 雷達加市場層；⑱b APP「每日」頁；lead ref 寫入端擋 raw 引用）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | 使用者 10-07 指示（「心跳太雜」「Websearch 大事件 TL;DR……不能見樹不見林」「心跳沒有不能跑 LLM，必要就跑」）。①c 雷達：同一支 `claude -p`、同一組 `radar_argv`（只多開 WebSearch），prompt 多一個市場層工作（`config/daily_routine.json` 的 `radar.market_topics` 四個題目、各一次搜尋、7 天內最重要的一則；`max_market_items` 3），收據每列多 `scope`（market／theme／watch，schema 必填），lead refs 多 `radar_scope`（`config/lead_ref_keys.json` 登記）；prompt 寫搜尋上限 12 次（軟上限，10-07 試跑實際 14 次）、timeout 12 分。⑪b `python -m engine_b.digest prepare`：只讀 lead registry（近 26 小時、**外部來源**的 lead：標題、摘錄、來源；我們自己登記的研究題只計數不送）與當天雷達收據，只寫 `library/private/heartbeat/digest_batch_<日期>.json`；沒東西就給空批次、⑪c 不呼叫模型。⑪c `claude -p`：**零工具**（`llm_argv`，與分類、預篩同一組），一次呼叫，寫 `digest_proposals_<日期>.json`。⑪d 保險檢查。⑪e `python -m engine_b.digest apply`：逐句驗證（`lead_ids` 只能是批次裡的 id、每句 ≤160 字、每段上限 leads 4／events 3；指不回去的整句丟、照數；簡體疑似另計），只寫 `digest_<日期>.json`——**不寫任何 authority**。⑱ 心跳多 `--brief-out`：組短版（`crons/daily_brief.py`；同一份快照、同一批函式，零 LLM、零網路），寫 `brief_<日期>.md`。⑱b `python -m webapp materialize --daily`：只寫 `library/private/app/state/daily.json`（derived cache，不取鎖）。⑲ 改帶 `--brief-file brief_<日期>.md`（同一支 publisher、同一個 webhook）。APP 新 kind `daily`（唯讀 GET `/api/v1/daily`），request path 四條證明照守。另兩件互動側：`engine_b.lead_refs.validate_ref_updates` 當場拒收「以 `library/raw/` 開頭卻不是單一路徑」的 ref（與備份同一條判斷 `state_files.raw_evidence_ref`）；`engine_b.leads.parked_without_expiry` 多讀 todo pool（唯讀；pq2 以 `ref_id` 指回來＝有機制會回來）。總時限 354 ≤ 360。 |
| **2 canonical skill／prompt／本檔** | `crons/digest_prompt.md`、`crons/digest_schema.json`（新）；`crons/radar_prompt.md`、`crons/radar_schema.json`；`config/daily_routine.json`（`radar.market_topics`／`max_market_items`／`_doc_market`、`llm.digest_timeout_minutes`）；AGENTS「等待與心跳」三條與「APP」一條（使用者原話）；本節、「Daily」失敗長相表、「心跳」節；`docs/ARCHITECTURE.md` §4.1；`skills/daily-brief/SKILL.md` 檔頭。 |
| **3 最窄 rule** | `.codex/rules` 仍是 0 條。新的 LLM 步驟用零工具那一組 argv（沒有 WebSearch、沒有檔案工具）；雷達的放行沒變。回滾：`llm.executor=none`（LLM 步驟一起停；短版照發，①② 退回程式組的內容）；只停摘要：`max_llm_calls.digest` 調 0；只停市場層：`radar.market_topics` 清空。 |
| **4 contract test** | `tests/test_daily_task.py`（逐項相等：⑪b–⑪e、⑱／⑲ argv、⑱b；LLM 步驟五個、加總 ≤ 時限）；`tests/test_daily_digest.py`（只送外部來源、隱私哨兵、指不回去整句丟、超長／超量照數、空批次不呼叫、短版五塊各自降級、④ 每天印且每行各自降級、未 triage／未檢 0 也印、額度重置印排程時區）；`tests/test_radar.py`（scope、市場層上限、未知 scope 照數）；`tests/test_webapp_request_path.py`（daily 路由）；`tests/test_lead_ref_registry.py`（raw 引用寫入端；變異：拿掉檢查 → 2 紅）；`tests/test_engine_b_leads.py`（pq2 指回來算有機制、待辦池讀不到多報不少報）。 |
| **5 端到端 smoke** | 2026-10-07 `scripts/trial_daily_brief.py` 三輪（真資料、真 `claude -p`；只寫 `--out` 暫存目錄與 registry 副本）：第一輪摘要把我們自己的研究題也摘進去、加了原文沒有的評價 → 只送外部來源、prompt 禁加評價；第二輪出現簡體 → prompt 第 0 條＋簡體計數；第三輪 7 句全收（簡體疑似 0、拒收 0），市場層 1 則（台積電產能）、主題 4 則（測試瓶頸、台灣 AI 需求…）。心跳以真資料產短版：④ 每一格都印出來（候選各格、watch 今日醒 2、反證在盯 107、無到期的等待、新點名）。同日修掉兩個實跑暴露的問題：備份 fail closed（一筆 lead 的 `trace_attempts_ref` 寫成路徑＋散文；改正後補跑 `backup_private.py run`＋`verify-restore` 通過）、「無到期的等待 3」其實是 pq2 [716][720][722] 在等你給文件（計數器補對稱面後 0）。⚠ 端到端驗收是 10-08 05:30 真正的排程觸發（L13-1）。 |

#### 公司公告補查的查詢核對與權限（2026-12-22）

1. Daily 的 T2 輪詢沿用每家公司單獨呼叫及同一搜尋工具。每條查詢帶完整公司名或含後綴的股票代號。可搭配當地語言，不送內部識別。個別等待照舊。
2. 只改 `crons/poll_prompt.md`。收件仍按 `engine_b.company_sweep.validate` 核單次搜尋。同一回合的另一筆搜尋、不在該次結果的頁內連結均不能補證。資料欄位、模型、次數和時窗不變。
3. 原命令、唯讀能力、環境與固定放行不變，不增加任何命令或寫入。拿掉本次提示變更即可回退，舊收據不重寫。
4. 回歸用 `python -m pytest -q tests/test_phase10_rotation.py tests/test_watch_poll.py tests/test_daily_task.py tests/test_codex_daily_permissions.py`。特別驗證後續查詢短代號、另一家公司或頁內連結仍拒絕。
5. 用 12/20–22 三批資料逐條重組提示，15 次公司補查與 22 條一般等待的輸入均可原樣讀回。自然輪讀取 `company_sweep.recent` 的 batch、result 與 issuers，逐個網址核對同次搜尋和次日收件。公司有回覆仍可有其他文件被拒。試驗分組照舊，分析新舊樣本須標記提示切換日。

### Sandbox impact review 結論（2026-10-06：daily ⑩d–⑩g T2 輪詢；總時限 240 → 360；LLM 步驟每次呼叫重算 deadline、加總照實算）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | daily 多四步（⑩ sync 與預篩之後、⑪ 之前）：⑩d `python -m engine_b.watch_poll prepare`——唯讀 watch registry、lead registry（只取線索標題）、identity registry，只寫 `library/private/heartbeat/watch_poll_batch_<日期>.json`；⑩e `claude -p`——**能力與雷達相同**（`radar_argv`：只多開 `WebSearch`、`--settings` 的 `permissions.allow` 放行；init 工具恰為 {StructuredOutput, WebSearch}），不是新能力；搜尋走 Anthropic 的伺服器端工具，Python 這邊沒有新的連線主機；**每條等待一次呼叫**（`llm.poll_chunk_size`＝1），每次呼叫一個搜尋結果收集器，逐次紀錄寫進結果檔的 `search_calls`（這次呼叫負責哪一條、session、送出的查詢詞、拿到的網址；整輪聯集另存 `search`）——結果寫 `watch_poll_proposals_<日期>.json`；⑩f 保險檢查；⑩g `python -m engine_b.watch_poll apply`——歸屬只認負責那條的那一次呼叫（回答須出自那次 session、查詢詞須是那次送出的、網址須是那次拿到的；R2 條件 1：整輪共用時 B 照抄 A 也會過），只寫 `library/leads/event_watches.json` 的 `poll.last_checked` 與 `poll.hits`（**不改 status、不叫醒、不寫 lead**），收據 `watch_poll_<日期>.json`；沒有逐次紀錄的結果檔不套用。prompt 的資料只來自批次（封閉欄位集，測試斷言），不讀 Sheet、持股、NAV、私人路徑。另：`_llm_propose` 每一次呼叫各自重算到 deadline 的剩餘時間（原本只在步驟開頭算一次）；各步 timeout 加總改成照實算「每次 × 最多幾次」（R2 條件 2：預篩 15×4、T2 3×20；加總 340），總時限調到 360。 |
| **2 canonical skill／prompt／本檔** | `crons/poll_prompt.md`、`crons/poll_schema.json`（strict，新）；`config/event_watch.json`（`sweep_budget_per_run` 2 → 20、`poll_hits_per_watch` 3）與 `config/daily_routine.json`（`llm.poll_timeout_minutes` 3／`poll_chunk_size` 1、`schedule.execution_time_limit_minutes` 360）的 `_doc`；本節、「Daily」失敗長相表、「事件監看」節；`docs/ARCHITECTURE.md` §4.1 層表；`skills/research-drain/SKILL.md`（段 `poll_hits_pending` 的判定）。 |
| **3 最窄 rule** | `.codex/rules` 仍是 0 條；Codex 不在任何無人值守步驟裡。T2 的放行與雷達同一份（`RADAR_FORBIDDEN_FLAGS` 照禁），不放寬零工具那三步。回滾：`sweep_budget_per_run` 調 0（⑩d 給空批次、⑩e 不呼叫模型）或 `llm.executor=none`；時限改回要同時改 config 並重跑 `register_daily_task.py --apply`（10-06 已跑：Enabled、6 小時、下次 10-07 05:30）。 |
| **4 contract test** | `tests/test_daily_task.py` 逐項相等（四步、LLM 步驟四個）、加總照實算後仍小於時限；`tests/test_watch_poll.py`：prepare 與 sweep 同一份挑法、欄位封閉集（隱私哨兵）、apply 只記查過與掛命中、查詢詞沒真的送出→不算查過、網址不在搜尋結果拒收、**照抄另一次呼叫的查詢詞與網址→不算查過、命中不收；回答不是出自負責的那次呼叫→拒收；沒有逐次紀錄→不套用**、去重、每條上限、未來日期記 null、無法歸屬的回答拒收、run_id 不符拒套、判定觸及才叫醒且走 consume-fired（理由帶 T2 網址）、語意 watch 不走這裡、daily 用雷達那組 argv／工具／收集器且每條一次呼叫、**每次呼叫一份搜尋紀錄、deadline 每次重算（第二次只拿到 0.5 分鐘）**、**沒有到期的那天端到端是 ok**（空的逐次紀錄、套用全零、心跳說「沒有到期該查的等待」；R2 條件 A：原本會被記成套用失敗）、dry-run 上限讀不到照字面印「×?」不崩（條件 B）；`tests/test_queue_segments.py`（段 7 改成命中待檢）；`tests/test_audit_waiting.py`（命中兩週沒判→QueueLiveness 紅）；`tests/test_heartbeat_phase1.py`（T2 行兩問分開答）。 |
| **5 端到端 smoke** | 2026-10-06 走 daily 同一條路徑只跑 ⑩d–⑩g（真資料、真 `claude -p`；輸出、鎖、收據指到暫存目錄，apply 寫 registry **副本**；`--today 2026-10-08` 讓 16 條全部到期）：⑩d 16 條 → ⑩e 4 次呼叫（149／60／118／47 秒）、搜尋 46 次、權限被拒 0、能力違規 0 → ⑩f ok → ⑩g 16 條全部「真的查過」、2 條掛上 4 則、拒收 0。品質：NVDA 擔保那條的 3 則都是它在等的一手（8-K 08-17、8-K 附件、SB Energy S-1 09-01）；Sivers 漲價那條回的是 CIOE 新產品報導——`waiting_for` 對這類只寫「等某公司的新動靜」，模型照字面放寬了。**prompt 改成「以 `query_hint`／`fact` 為準」後重跑那兩條**：Sivers `found=false`、NVDA 仍找到一手（10-Q 揭露同一筆擔保）。**改成每條一次呼叫後再跑那兩條**：2 次呼叫、各自的 session／查詢詞／網址（NVDA 2 次搜尋 18 個網址、Sivers 4 次 26 個），⑩g 兩條都驗證通過（呼叫錯置 0、沒真的查 0），NVDA 掛上 8-K 與 Axios 報導、Sivers 沒有命中。⚠ 端到端驗收是 10-07 05:30 起真正的排程觸發（L13-1）。 |

### Sandbox impact review 結論（2026-10-06：daily ⑯ 含 Drive 異地、⑯b 還原驗證；心跳備份行三格與 T2 輪詢行）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | ⑯ 的 argv 由 `scripts/backup_private.py run --no-drive` 改成 `run`（**同一支既有入口拿掉一個旗標，不是新入口**）。新連網主機：`oauth2.googleapis.com`（refresh token 換 access token）、`www.googleapis.com`（Drive v3 `files.list`／`files.create`／`files.update` 移垃圾桶）。憑證是既有的 OAuth user credential `library/private/gdrive_oauth/token.json`——scope 只有 `drive.file`（只看得到本 app 建的檔）；10-06 實測 09-10 發的 refresh token 仍可用，consent screen 早已不是 Testing。上傳成功後寫回同一個 token 檔（access token 更新）。上傳內容＝當天那份本機備份的 zip（10-06 實測 79 MB、15 秒；`gdrive_oauth/` 不進任何備份），雲端只動 `StockBotv2-backups` 資料夾裡自己命名前綴的檔，留 8 份、超出移垃圾桶（30 天可救）。⑯b `verify-restore`：新的 daily 步、既有入口，純本機（10-06 實測 3 秒），寫 `library/private/backups_verify_tmp/`（驗完刪）與 `backups/last_backup.json`。不寫 tracked 檔、不碰 `.git`、不寫任何 authority。心跳仍零網路，只多讀 `config/event_watch.json` 與 watch registry（T2 行）。 |
| **2 canonical skill／prompt／本檔** | 本節；「Daily」失敗長相表（加 Drive 一列）；「Private authority 備份」節；「事件監看」節的 T2 段（無人值守 sweep 的舊敘述改成現況）；`docs/ARCHITECTURE.md` §4.1；`scripts/backup_private.py` 檔頭。 |
| **3 最窄 rule** | Windows daily 不經 Codex，`.codex/rules` 仍是 0 條。放行只有兩個 argv：拿掉 `--no-drive`、多一步 `verify-restore`。Drive 能碰到什麼由 OAuth scope `drive.file` 限住，不是由 rule。回滾：⑯ 加回 `--no-drive`（同一個 commit 改 `tests/test_daily_task.py`）。 |
| **4 contract test** | `tests/test_daily_task.py` 逐項相等（⑯ 連網、⑯b 新步）；`tests/test_backup_entrypoint.py`：「曾經驗過」與「這一份驗過」分開、最後一次成功上傳跨失敗保留、上傳途中被 timeout 強殺留下的 zip 下一輪會清、token 寫回是原子的（換檔前被打斷時舊 token 原封不動；後兩條是 R2 的條件 B、C）；`tests/test_heartbeat_phase1.py`：備份行三格各自現形、三格都成立才不亮、摘要行同一份判定、T2 行與旗標隨「有沒有人輪詢」亮滅、T2 計數與 `sweep` 同一份篩選。 |
| **5 端到端 smoke** | 2026-10-06 實跑：`backup_private.py upload`（`stockbotv2_backup_20261005T214555Z.zip`、79 MB、15 秒，雲端 4 份）→ `verify-restore`（decision_lab 19 表、engine_c 13 表、files.zip 1,402 成員、Neo4j 3,066 nodes／6,927 rels 一致）→ 心跳試跑：段 1「Drive 已上傳｜還原驗證 這份有」、段 3「T2 輪詢：可輪詢 16｜該查 1｜最後一次 2026-10-05（1 天前）」、摘要行無備份旗標；時間快轉到 10-09 不跑 sweep，T2 行亮、摘要行出「T2 輪詢 4 天沒跑」。⚠ 端到端驗收是 10-07 05:30 **真正的排程觸發**那一輪（L13-1：手動觸發不算）。 |

### Sandbox impact review 結論（2026-10-04，Phase 7 Step 7.0f：外部雷達）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | daily 多四步（harvest 之後、⑥ triage 批次之前）：①b `python -m engine_b.radar prepare`——唯讀 `config/themes.txt`、watch registry、identity registry，只寫 `library/private/heartbeat/radar_batch_<日期>.json`；①c `claude -p`——**能力變更：多開一個 `WebSearch`**（搜尋走 Anthropic 的伺服器端工具；Python 這邊沒有新的連線主機），環境變數白名單、repo 外的 cwd、hook／記憶／外部工具伺服器（`--strict-mcp-config`）／plugin 全關照舊，結果寫 `radar_proposals_<日期>.json`（含程式從 stream 收的 `search`）；①d 指紋保險；①e `python -m engine_b.radar apply`——**寫 lead registry**（`leads.register`＋`annotate_refs`，新鍵登記在 `config/lead_ref_keys.json` 的 `web_radar`）與收據 `radar_<日期>.json`。另外 ⑥ `engine_b.cli list --triage-batch` 的選取把雷達的 lead 排到所有非雷達 lead 之後才截上限；心跳段 3 多一行、`SNAPSHOT_KEYS` 多四鍵（讀執行紀錄）。不喚醒語意 watch、不發通知、不寫任何 authority 以外的 state |
| **2 canonical skill／prompt／本檔** | `crons/radar_prompt.md`（新）、`crons/radar_schema.json`（strict，新）；`config/daily_routine.json` 的 `radar` 區塊與 `_doc`；`docs/ARCHITECTURE.md` §4.1 的層表（加雷達一列、寫明它不是 last30days）；本節與「Daily」流程圖、Routine 分工；`skills/daily-brief/SKILL.md` 的 daily 組成句；`.codex/rules/stockbot-automations.rules` 的註解（daily LLM 步驟零工具的唯一例外）；`config/themes.txt` 加 `power`、`cooling`（只有關鍵字，核心公司 7.1 再定） |
| **3 最窄 rule** | 放行只有 `--settings` 的 `permissions.allow: ["WebSearch"]`——`--allowedTools`、`--permission-mode`、`--dangerously-skip-permissions`、`--permission-prompt-tool` 都在雷達自己的禁用清單（`RADAR_FORBIDDEN_FLAGS`）；每一輪 init 檢查工具**恰為** {StructuredOutput, WebSearch}，多一個少一個都殺行程、整步丟棄；權限被拒判失敗（探針：被拒時 CLI 回 `is_error: false`＋空結果）。`.codex/rules` 仍是 0 條；Codex 不在任何無人值守步驟裡；APP 不加路由。回滾：`radar.enabled=false`（或刪掉整段＝關閉）、`llm.executor=none` |
| **4 contract test** | `tests/test_radar.py`（34 條）：argv 與零工具那份只差兩個值、錄下的雷達 init 只在雷達工具集合下通過、其他工具集合一律不符、收集器只收 CLI 的搜尋結果（摘要文字與其他工具的網址不收）、權限被拒＝失敗、零工具 init 一到就殺；prepare 的哨兵（不讀 Sheet／持股、prompt 沒有私人路徑）；apply：網址不在搜尋結果拒收、寫成 secondary＋搜尋結果的標題＋LLM 那句另放 `refs.radar_fact`、已登記的不碰、上限由程式截、published_at 讀不懂或未來＝null、未知主題→new、未知 watch id 丟棄並計數、壞欄位拒收、搜尋結果裡的壞網址不進允許清單也不弄垮整輪、舊 run_id 拒絕、不喚醒語意 watch；triage 批次雷達排最後（提到持股也不擠掉 harvest 的）；daily 整條流程（結果檔的網址是程式收的）、三種關閉理由、`executor=none`、時限；心跳那一行與四個快照鍵。`tests/test_daily_task.py` 的封閉清單、LLM 步驟清單、跳過集合跟著改。**變異八個各自轉紅**：多開 WebFetch、收集器抓摘要網址、權限被拒不判失敗、不驗網址出處、上限不截、未來日期照收、triage 不排最後、開關不擋 |
| **5 端到端 smoke** | 探針（2026-10-04）：A 不放行——WebSearch 被拒、stream 出 `permission_denied`、result `is_error: false`＋`items: []`（＝現在判失敗的那個同形）；B 只加 `permissions.allow`——正常搜尋，init 與零工具那份**只差 `tools`**（存成 `tests/fixtures/claude_init_radar_ok.json`）。真資料試跑（真主題 5、在盯條件 36 → 真的 `claude -p` → apply 寫進 lead registry **副本**）：status ok、權限被拒 0、搜尋 16 次（prompt 建議 6 次以內——次數每天印在心跳那一行，八週試驗一起看）、148 個網址、18 turns、95.6 秒，提議 0 則（`no_material_change`），寫入 0。`python crons/daily_task.py --dry-run`：四步在清單裡、timeout 加總 224 < 240 分鐘。**第一輪真實排程 2026-10-05 05:30**：看心跳段 3 那一行與 `radar_2026-10-05.json`（ROADMAP Phase 7 驗收⑦「第一輪收據」） |

### Sandbox impact review 結論（2026-10-04，Phase 7 Step 7.0e：個股頁首屏五題＋是不是新賭注）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | daily ⑬ materialize（argv 不變）：候選輸入（`candidate_context`）多讀**同一輪**剛寫的 `structure_table` state artifact（`webapp/materialize.py::bet_structure`；`--dir`／`--state-dir` 時讀那個目錄的），層與插槽用候選輸入原本就載的那一份邊（`seats_from_edges`，不多查一次）；另一次唯讀 Neo4j 查節點名（只查持有那幾家坐的、結構表沒帶名字的層；fail-soft）。個股頁 artifact 與候選板多一格 `shared_bet`、`.meta.json` 多 `first_screen_questions`。不寫任何 authority、沒有新網路來源、request path 不變（APP 只讀 artifact） |
| **2 canonical skill／prompt／本檔** | 本節；`docs/ARCHITECTURE.md` §6.11 與 AnalystView 面板樹。不動任何 skill、prompt |
| **3 最窄 rule** | daily argv 不變；不新增 step、allowlist、APP 路由；APP 仍無寫入端點；`.codex/rules` 的 fixed entry 數不變 |
| **4 contract test** | `tests/test_five_questions_shared_bet.py`（五題七格各放一次且照 plan 對照、元件封閉、`.meta.json` 帶唯一一份、app.js 不留標題、每個元件前端都認得、帶不齊每一格照舊版面；坐的層與讀圖面板同一個函式；互相列出與錨的來處、row 勝過 company、字母序不是共用多寡、自己不列、沒共用是答案、Sheet 讀不到暫停、結構表讀不到只比層、走不到錨照實寫、沒載輸入是缺席、沒有分數名次部位欄位名；候選板與個股頁同一份且候選狀態照宣告；`bet_structure` 讀與缺席）。變異六個（錨的來處一律 row、照共用多寡排、Sheet 讀不到照算、結構表讀不到當成沒錨、自己也列、前端不檢查帶齊）各自轉紅。request path 四種證明照綠 |
| **5 端到端 smoke** | 真資料：改前（HEAD）與改後各 materialize 一次到暫存目錄（`--dir`，`--tracked --registry-listed --structure-table --candidates`，各 78/78）逐頁比對——76 頁 `freshness_identity` 76/76 相同；拿掉 `shared_bet`、時間戳與價格脈絡後 76/76 逐字相同（19 頁的價格序列差在小數點後幾位，是兩次抓行情的浮點差；`content_digest` 本來就含 `generated_at`，每次都會變，不能拿它歸因）；候選板除 4 列的 `shared_bet` 外相同、結構表相同、`.meta.json` 只多 `first_screen_questions`、候選狀態序列那一行相同。headless Edge 實點 AXTI／COHR／LITE／SIVE.ST：五題 5/5、七格都在、COHR 與 SIVE.ST 互列「同一層／插槽 High-power CW DFB laser」、首屏沒有分數名次字樣；AAPL（無敘事）照舊版面；候選板印 6 句共用 |

### Sandbox impact review 結論（2026-10-04，Phase 7 Step 7.0d：敘事加碼條件 `confirm[]`）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | 互動寫入端 `python -m alpha brief <T> --add`：spec 多收 `confirm[]`；寫入後多登記 `condition_role=confirm` 的語意 watch（同一個 registry 檔、同一條 `add_watch`、同一個寫入前預演）。daily 會跑的消費端只**多讀一個欄位**：⑬ materialize（候選板與個股頁多一份 `confirm` 列）、⑱ 心跳段 2 多一行與三個快照鍵、健康審查與 `audit invariants`（Orphans 對 `#c<n>` 解析到敘事的 `confirm[]`）。語意預篩、T0 喚醒、佇列分段、到期與 liveness 照 `disproof_ref` 走，不分角色——讀取、寫入、查詢、網路都不變 |
| **2 canonical skill／prompt／本檔** | 本節；`docs/ARCHITECTURE.md` §6.11；`skills/research-drain/SKILL.md` 段 `narrative_rewrite` 的 ⓒⓓ（`confirmed` 處置、觸及只提醒）；研究 packet 的 `brief_frame`（`_how_to_use`、`spec_shape`）。預篩 prompt 本來就寫「反證或確認條件」——不改 |
| **3 最窄 rule** | daily argv 不變；不新增 step、allowlist、APP 路由；APP 仍無寫入端點 |
| **4 contract test** | `tests/test_narrative_confirm.py`（選填欄不進 id、真實 ledger 每一行 id 重算逐位相同、三件套與實體與出處、寫入端四條拒收、登記成 `brief:<id>#c1`＋`condition_role`、角色封閉且只限敘事來源、不被算成反證〔計數、downside、可開〕、觸及進 `narrative_rewrite` 且下一版以 `confirmed` 處置、候選狀態照宣告、到期也進重寫、候選板列〔每句由 `confirm_line` 在 materialize 端組好、`app.js` 照印不組字——它的全檔部位用語禁字檢查不放寬〕、心跳那一行與快照鍵、audit 解析到 `confirm[]`）。變異三個：加碼條件被算成反證 → 1 紅；可開不跳過它＋id 欄位無條件放進 `confirm` → 3 紅 |
| **5 端到端 smoke** | 真資料：心跳段 2「反證：在盯 37（其中叫不醒 3）｜觸及待處置 0…」與今天 05:30 的心跳逐字相同、新的一行「加碼條件：在盯 0｜觸及待處置 0｜到期待重寫 0」；20 行敘事 ledger 的 `brief_id` 重算 20 行逐位相同；`audit invariants` 14 PASS |

### Sandbox impact review 結論（2026-10-04，Phase 7 Step 7.0c：敘事「要翻倍需要什麼」、翻倍起點、「已定價」白話）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | daily ⑬ `python -m webapp materialize`：讀取、寫入、查詢都不變——read model 的財報觀測多一格 `market_cap_settlement`（同一份快照的 price × shares × 名冊報價單位的換算係數——係數由 `briefing/alpha_view/sources.py::identity_mapping` 從 `identity.currency` 查好注入，builder 是純函式、不碰 identity；不打匯率），敘事的兩個新 placeholder 只**選取**它與既有的 `revenue_ttm`；`.meta.json` 的字彙多一個鍵 `plain_priced_in`。個股頁 artifact 不收財報觀測那一節，所以四檔真資料的 artifact 除 `generated_at` 逐位相同。互動寫入端（`python -m alpha brief <T> --add`）多一條拒收（重押讀圖時格層引用指向被取代的讀圖），不碰任何新檔 |
| **2 canonical skill／prompt／本檔** | 本節；`docs/ARCHITECTURE.md` 敘事 v2 段與 §6.6「已定價嗎」那句；研究 session 的題目由 packet 的 `brief_frame` 帶（`BRIEF_FRAME_V2`），skill 不另抄題目——不改 |
| **3 最窄 rule** | daily argv 不變；不新增 step、allowlist、APP 路由；APP 仍無寫入端點 |
| **4 contract test** | `tests/test_narrative_doubling.py`（新題目與字彙、`{price}`／已定價數字在這一格照拒、sources 從名冊字彙查換算係數、GBp 換成 GBP 而且不打匯率、報價單位未登記 fail closed、起點印金額＋幣別＋日期或不給值、填值與舊紀錄不變、被取代的讀圖拒收並列出該換的 id、現行讀圖與別的單位放行）；`tests/test_webapp_api.py::test_priced_in_is_explained_from_one_string_on_both_places`。變異：拿掉第 ⑦ 項 → 1 紅；市值不換單位 → 1 紅 |
| **5 端到端 smoke** | 真資料：重新 materialize AXTI／COHR／LITE／SIVE.ST——敘事四檔各 8 格逐字相同、artifact 除 `generated_at` 逐位相同、`.meta.json` 只多 `plain_priced_in`；headless Edge 開 `#/AXTI`：頁面渲染、白話出現兩次（首屏、稽核區）；`python -m alpha research AXTI` 的 packet 印新題目；市值換算：IQE.L 729.5 億 GBp → **7.3 億 GBP**、AXTI 56.3 億 USD、SIVE.ST 106.1 億 SEK、300308.SZ 9,016.0 億 CNY；20 行敘事 ledger 解析 0 失敗 |

### Sandbox impact review 結論（2026-10-17，Phase 7 failure log #77 當下修：閉包的座位表比最近一次寫圖舊就當讀不到）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | `alpha/providers/closure.py::collect_backlog`（`webapp closure-gate`、`engine_b.cli drain` 首行段 5 計數——daily-brief 會跑 `drain`）讀完 `structure_table` 之後，多 `stat` 兩個本機目錄的 `*.json` mtime：`library/private/intake_state/`（入圖收據，graph-complete 時寫）與 `library/private/graph_migrations/`（圖遷移紀錄）。最近一次 mtime 晚於座位表的 `generated_at`（或讀不出 `generated_at`）→ 座位當讀不到（`seats=None`，INV-3：全部留在母體）並印一行「先跑 `python -m webapp materialize --structure-table`」。只讀檔案 metadata、不讀內容、不寫任何檔、不連網、不跑 LLM、不碰圖 |
| **2 canonical skill／prompt／本檔** | 本節；research-drain 不改——它本來就規定段 5 的停止條件由 `closure-gate` 回答，閘門自己會印出要重算座位表 |
| **3 最窄 rule** | daily argv 不變、不新增 step／allowlist；兩個目錄本來就在 daily 可讀的 `library/private/` 底下 |
| **4 contract test** | `tests/test_closure_population.py::test_seats_built_before_the_last_graph_write_count_as_unreadable`（寫圖晚於座位表 → 回寫圖時間；早於 → None；讀不出產生時間 → 當過期；目錄不存在 → None）。變異：比較方向反過來 → 紅；讀不出產生時間當新鮮 → 紅（2／2） |
| **5 端到端 smoke** | 真資料：正式 state（座位表 2026-10-17T13:41Z、最近寫圖更早）→ 沒有提示、邊緣沒座位 10、閘門未到終局 0；把寫圖落點換成一個 mtime 晚一小時的暫存收據 → 印出提示、邊緣沒座位 0（全部留回母體）、閘門未到終局 8。事發那一輪（座位表 05:46、[773][774] 晚上入圖）閘門印 closed、PWIL 與 Ligent 被判「邊緣沒座位」，重算座位表後兩檔回母體、未到終局 2 |

### Sandbox impact review 結論（2026-10-04，Phase 7 Step 7.0b：巢狀 writer lock、thesis 逾期提醒只看 lifecycle）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | ①`engine_b/writer_lock.hold`（新 context manager）：同 owner 的未過期鎖已在 → 不 acquire、不續期、不 release（鎖檔一個 byte 都不寫）；否則照常 acquire／release；異 owner 照舊 fail closed。改用它的四支都是**互動專用**的遷移工具（`loader/migrate_sourcedoc_json_section.py` 兩處、`loader/migrate_identity_cleanup.py`、`engine_c/migrate_fundamental_metrics.py`），daily 的 `scheduled` acquire／release 不動。②`crons/thesis_freshness_check.py`（SessionStart hook）：讀的檔不變（`thesis/lifecycle.json`、`thesis/*_lane_memo.md`、`library/leads/todo_pool.json`）、不寫任何檔；拿掉「memo 生成日＋週期」那一套（到期只委派 `thesis.lifecycle_schedule.is_due`），lifecycle 讀不到改成明講，「沒有 lifecycle 的舊 memo N 份」只在 hook 有話要說時附上。③daily 的健康審查（`python -m query.health_audit --json`）：「Memo 新鮮度」那一節改吃同一個 `check()`（`is_due`）並多一行舊 memo 清單；讀取、寫入、節數（14）都不變。④`engine_b/todo.py` 的 pq2 收集器呼叫的 `lifecycle_due_detail` 多一個選填 `today`，預設行為不變 |
| **2 canonical skill／prompt／本檔** | 本節；上面「Writer lock」段補一句；`skills/development-flow/SKILL.md` 的 INTAKE 多一行 `Case`、`docs/AGENT_WORKFLOW.md` 的 `Zoom / Review`（開發 gate 的落點，與本節的程式無關） |
| **3 最窄 rule** | daily argv 不變、不新增 step／allowlist；SessionStart hook 的命令字串不變；四支遷移工具仍是互動專用、不進任何無人值守清單 |
| **4 contract test** | `tests/test_writer_lock.py`（巢狀不動外層鎖與 TTL、單獨跑照常取放、本體失敗也釋放、異 owner 照擋、過期的同 owner 鎖照常接手）；`tests/test_engine_c_equity_issuance.py::test_migration_cli_refuses_a_missing_db_and_leaves_a_users_lock_alone`（既有）；`tests/test_lifecycle_hook.py`（複查過的 thesis 到 next_check 才報、沒有 lifecycle 的 memo 只列不報、沒有排程出口的照報、10-04 的 hook 安靜、說話時附舊 memo、lifecycle 讀不到要說、粗體生成日期讀得到）；`tests/test_agent_workflow.py::test_intake_carries_the_case_that_exposed_a_development_item`。變異：`hold` 一律取放 → 2 紅；`check` 不看 `is_due` → 2 紅；拿掉「讀不到要說」→ 1 紅 |
| **5 端到端 smoke** | 真資料：SessionStart hook 2026-10-04 安靜（exit 0、沒有輸出）；舊程式同日的 `check()`＝`[('cpo', 91), ('sivers', 36)]` → 新程式 `[]`（兩則假逾期 → 0）；真 lifecycle 三筆：10-04 都不到期、10-30 axt_inp（Q3 催化劑，推估日）＋sivers（next_check 10-29）、12-01 再加 coherent_cpo；健康審查 14 節全綠，「Memo 新鮮度」只剩「不算逾期的舊 memo 6 份」 |

### Sandbox impact review 結論（2026-10-03，Phase 6 Step 6.7d：預測表改寫規則①）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | daily ⑬ materialize 讀圖 artifact 的 `predictions`：只改一個判定分支（同 `result_digest` 的後繼要**同 kind 或同一天**才算改寫，否則落到 reversed）；讀取、寫入、查詢都不變 |
| **2 canonical skill／prompt／本檔** | 本節；規則全文住 `alpha/structure_reading/predictions.py` 模組 docstring。skill／prompt 不描述預測表終局——不改 |
| **3 最窄 rule** | daily argv 不變；不新增 step、allowlist、APP 路由 |
| **4 contract test** | `tests/test_reading_predictions.py::test_rule_one_same_digest_rewrite_needs_the_same_kind_or_the_same_day`（同 digest 不同 kind 隔日＝reversed、同日＝改寫、同 kind 隔日＝改寫）；變異兩個全紅 |
| **5 端到端 smoke** | 真實讀圖 ledger（同一個 process，git HEAD 規則 vs 新規則）：15 筆終局逐筆相同、受影響 0；計數＝對 0／錯 0／改寫 9／現行 2／非斷言 4，與 Phase 5 結案相同 |

### Sandbox impact review 結論（2026-10-03，Phase 6 Step 6.7c：排除未收盤 K 棒）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | daily ⑤ `scripts/outcome_if_settled_today.py` 與 ⑬ materialize（部位頁、計分表、個股頁的走勢折線、brief 的事件監控）的**請求、主機、寫入都不變**：同一個 `yf.Ticker(...).history(...)`，多讀同一個 handle 上已經回來的 `history_metadata`（不多打請求）。判定收進 `alpha/providers/close_series.py`（`bar_state`／`closed_points`）：交易所當地今天＋盤中 → 拿掉那一根；拿不到交易時段 → 保留。輸出多一格 `price_budget.closing_bars`（checked、拿掉的檔、收盤狀態未知的檔、字彙）；報告與 APP **有才印**。`fetch_close_series` 的 `today` 參數（沒有呼叫端用）換成 `now`／`states` |
| **2 canonical skill／prompt／本檔** | 本節；`docs/ARCHITECTURE.md` 單檔走勢圖那段（owner）。skill／prompt 不描述取價——不改 |
| **3 最窄 rule** | daily argv 不變（`tests/test_daily_task.py`、`tests/test_codex_daily_permissions.py`）；不新增 step、allowlist、APP 路由 |
| **4 contract test** | `tests/test_closing_bars.py`（盤中拿掉、收盤後保留、交易所當地今天而不是台北的今天、10-03 實測的收盤後週五那根、沒有交易時段＝未知、交易時段滾到下一段＝已收、時戳無時區＝未知、NaN 先跳過、五個取價點都走 owner 且逐檔記狀態、追蹤表與計分表把計數放進輸出且報告那一句共用、APP 兩頁有才印）；變異五個全紅 |
| **5 端到端 smoke** | 同一份價格（同一個 process，yfinance 回應第一次真抓、之後重播）：git HEAD 的舊程式 vs 新程式——追蹤表 `collect()` **逐欄相同**（history 22 列；扣新加的 `closing_bars`），計分表 `build_scorecard()` 只差 `generated_at`／`content_digest`；今天（週六）新程式 checked 32＋49 檔、拿掉 0、未知 0。與今天 05:30 daily 的 artifact 有不同（部位頁的報酬聚合、計分表的 30／90 日窗走滿筆數），但同一份價格上舊新相同，所以不是本 Step 的程式；計分表那部分的來源是 `day`（05:30 跑時 UTC 日期是 10-02、現在是 10-03），部位頁那部分沒有逐項追 |

### Sandbox impact review 結論（2026-10-03，Phase 6 Step 6.7b：APP 自偵舊程式）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | `python -m webapp serve` 的 request path 只多一件事：`/api/v1/health` 對 `webapp/` 套件目錄做本機 `os.walk`＋`stat`（約十個檔），比對啟動時記下的指紋；**不讀檔案內容、不寫、不跑 subprocess、不連網路、不 import 新模組**（`webapp/api.py` 的 import allowlist 不變，指紋函式住 `webapp/contracts.py`，那裡原本就允許 `os`／`datetime`）。health 多一格 `code`（stale、啟動時間、前後檔數與最新改動時間；**沒有路徑**）。前端每次換頁多一次 `GET /api/v1/health`。daily 不跑 serve，不受影響 |
| **2 canonical skill／prompt／本檔** | 本節；`docs/ARCHITECTURE.md` §6.9。skill／prompt 不描述 APP 的健康檢查——不改 |
| **3 最窄 rule** | 不新增路由（health 原本就在）、不新增 allowlist、不改 Cloudflare 邊界；重啟仍是使用者動作 |
| **4 contract test** | `tests/test_webapp_code_freshness.py`（剛啟動不 stale、改一支 .py 就 stale、多一支 mtime 舊的檔也 stale、`__pycache__` 與 static 以外的非 .py 不算、static 任何檔都算、health 不透露路徑、預設根是 webapp 套件、前端每次換頁問 health 且伺服器比畫面舊也印）；`tests/test_webapp_request_path.py` 照綠 |
| **5 端到端 smoke** | headless Edge（8799）：①舊伺服器（6.7b 之前起跑）＋新畫面 → 頂端印「APP 跑的程式比這個畫面舊（健康檢查沒有程式指紋）——請重啟」；②重啟後 `stale: false`、橫幅隱藏；③只改 `webapp/static/styles.css` 的 mtime → 結構表頁頂端印「APP 跑的是 2026-10-03T12:21+08:00 的程式，之後程式有更新——請重啟」 |

### Sandbox impact review 結論（2026-10-03，Phase 6 Step 6.7a：結構表逐列需求錨）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | daily ⑬ materialize（結構表與個股頁）**讀取不變**：同一份 assertion 列與逐字，`demand_chain` 每列多走一次節點側（純記憶體），沒有新查詢、主機或憑證。值逐列重算：`demand_anchor`／`chain`／`demand_hops`（先節點、走不到才退回公司）；欄位變多：結構表每列 `anchor_basis`／`anchor_basis_label`、`notes.anchor_column`、`vocab.anchor_basis`，個股讀取模型 `ScarcityInputs.demand_anchor_basis`、邊表的 `demand_anchor_basis`、「需求錨點／距需求端跳數」的 `reason`；心跳部位段「前三錨」那一行多「公司層 N 列」。`python -m query.bottleneck` 的欄名與表後讀法換新 |
| **2 canonical skill／prompt／本檔** | 本節；`docs/ARCHITECTURE.md` structure_table kind 那段；`CONCEPTS.md` `anchor_basis` 一列。skill／prompt 沒有描述需求錨的走法——不改。`alpha/models/session_assessor.py` 的 LLM 輸入多一個鍵 `demand_anchor_basis`（只在互動 session 跑，不在 daily） |
| **3 最窄 rule** | daily argv 不變（`tests/test_daily_task.py`）；不新增 step、allowlist、APP 路由 |
| **4 contract test** | `tests/test_row_demand_anchor.py`（先節點後公司、有錨只多不少、同公司可不同錨、markdown 只標退回那格、artifact 字彙／讀法／identity、心跳「公司層 N 列」與舊 artifact 不印 0、provider 與個股頁帶 basis、白話對照 key 集合相同）；變異五個全紅（一律從公司走、只從節點走、provider 不帶、個股頁不加註、心跳不分舊 artifact） |
| **5 端到端 smoke** | 真實圖（唯讀，worktree 新程式）：224 列、有錨 211 → 213、改前有錨改後沒錨 0；basis row 146／company 67／兩邊都走不到 11；Lam 9 列 6 列 row、3 列公司層；前三錨 `tech:ai_switch` 102 → 126、`tech:optical_scale_up` 39 → 29、`tech:essential_chips_mature_node` 29 → 21。provider（sub≥4，17 家）：同公司內順序只有 GFS 變、Q1 取到的邊 0 家變、Q1 那條邊的錨變 3 家（AXT、Coherent、Micron）、跳數變 9 家；產業組 0 家變（baseline §21） |

### Sandbox impact review 結論（2026-10-03，Phase 6 Step 6.6：稀釋燈只認募資文件）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | daily ②b `python -m engine_c.history_backfill --incremental` 的 **argv、主機、請求數都不變**：落後檢查本來就為每檔（已有財報列者）抓一次 `data.sec.gov/submissions`，`fetchers/edgar.py` 拆成「抓一次」（`fetch_submissions`）＋「依表單篩」（`filings_from_submissions`），同一份清單順帶寫進 Engine C 的**兩張新表** `equity_offering_filings`／`equity_offering_checks`（私有 SQLite；開庫時 `CREATE TABLE IF NOT EXISTS`，**不動既有表與 CHECK**）。`get_filings` 行為不變（多回 `items`、`accession_dashed` 兩個鍵）。非增量的互動回填會為清單補抓一次（每檔多 1 次請求，同一組主機；daily 不走這條）。⑬ materialize 經同一支 `get_wipeout_inputs` 的連線多讀兩張表（唯讀 SELECT）；稀釋燈的判色變了、理由句換新，artifact 形狀不變（inputs 多 `offerings`／`offering_summary`／`context_summary`） |
| **2 canonical skill／prompt／本檔** | 本節與上面歷史回填那幾行；`docs/ARCHITECTURE.md` 三題那一列；稀釋燈規則全文住 `alpha/wipeout.py::_DILUTION_RULE`（印在稽核層）；封閉清單住 `engine_c/offerings.py`。skill 不需要改：沒有任何 skill 描述稀釋燈怎麼判色 |
| **3 最窄 rule** | daily ②b 與 ⑬ 的 argv **不變**（`tests/test_daily_task.py` 逐項相等照過）；不新增 step、allowlist、APP 路由；Postgres 以 `engine_c/migrations/20261003_add_equity_offering_filings.sql`＋`schema.sql` 同步（只建表，寫入照舊只接 SQLite） |
| **4 contract test** | `tests/test_dilution_offerings.py`（plan §7 五個夾具、封閉清單逐表單、以申報日落窗、as-of 之後不可見、清單涵蓋不到窗＝灰、找到了照樣黃、沒有金額不上色、**增量不多抓一次** submissions、`get_filings` 舊鍵不變）；`tests/test_wipeout_flags.py`、`tests/test_engine_c_equity_issuance.py` 的金額那一半照守 |
| **5 端到端 smoke** | 見 baseline §20：正式庫以檔案複製到 scratchpad（當下 WAL 0 位元組）、對副本跑 `--incremental --no-prices`：43 檔寫入清單、3 檔這輪沒抓（沒有既存財報列）、30 檔不是 SEC 申報人；11 檔黃燈逐檔前後對照（10 黃、LRCX 轉灰）並手核 AXTI／COHR／NVDA／INTC 的文件封面；正式庫 sha256 前後相同、沒有新表（上線後由 daily 建表與寫入） |

### Sandbox impact review 結論（2026-10-03，Phase 6 Step 6.5：sub 旗標跟著值走到消費端）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | daily ⑬ 的 materialize **讀取與寫入都不變**：旗標由 6.4 起已在同一個唯讀 transaction 取得的 assertion 列與逐字算出（`query.sub_language.sub_language_flags`，本機字表），沒有新查詢、沒有新主機或憑證。artifact 欄位變多：結構表每列 `sub_assertion_id`／`sub_language_in_quote`、走圖第 1 型命中 `demand_quote`／`demand_quote_note`、個股讀取模型「替代難度」的 `reason`；讀圖 artifact 的五個角度的邊多 `sub_language_in_quote`（不進 digest） |
| **2 canonical skill／prompt／本檔** | 本節；`docs/ARCHITECTURE.md` §3「sub 旗標跟著值走」；`CONCEPTS.md` `sub_language_in_quote` 一列。skill／prompt 不改（字表不得出現在 `prompts/`、`skills/`——L19） |
| **3 最窄 rule** | daily ⑬ argv 不變；不新增 step、allowlist、APP 路由；APP 只多照抄兩格（結構表那一格、走圖那一句） |
| **4 contract test** | `tests/test_sub_language_consumers.py`（贏家的旗標、缺不是 false、不進 digest／快照列且讀圖仍 current、走圖第 1 型旁註、「替代難度」旁註且值與 Q1 不變） |
| **5 端到端 smoke** | 見 baseline §19：4 份現行讀圖的 status／分級／變化清單／digest 改前改後逐位相同（CLI `--digest` 也相同）；真實圖結構表 66 列帶 sub（撐得住 9／撐不住 57） |

### Sandbox impact review 結論（2026-10-03，Phase 6 Step 6.4：證據等級讀逐字——逐來源具名＋轉述字表）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | 證據等級的分類（`query.bottleneck.classify_evidence`）**多讀全部逐字**，所以每個會分類的入口在**同一個唯讀 transaction** 裡多跑一條唯讀 Cypher（`query.sub_language.fetch_all_quotes`：`MATCH (ea:EdgeAssertion)-[:QUOTES]->(s:Source) RETURN …`）：daily ⑬ 的 `materialize --structure-table`（本來就讀，改成與邊同一個 transaction）、`--graph-walk`（同上）、`--structure-readings`／`--candidates`／個股頁（經 `query.structure._load_edges` 與 `alpha.providers.graph_neo4j`，新多一條）；互動入口 `python -m query.bottleneck`、`python -m query.structure`、`scripts/audit_sole_source_independence.py`、兩支遷移工具的 dry-run 同樣多讀一次。`scripts/prepare_research_action.py` 在既有的 READ session 裡多讀三樣（assertion 列、`QUOTES` 連結、`Source` 逐字）算「入圖後證據等級會變的邊」，寫進 RA 紀錄既有的 `merge_side_effect_check` 收據。新讀一個 tracked 設定檔 `config/relay_language.json`。**寫入面不變**（artifact 欄位變多：`graph_walk.layer_stats` 的 `corroboration_withheld`／`ec_without_naming_quote`／`evidence_vs_baseline`／`relay_language`，`ec_quote_does_not_name_supplier` 退役）；**無新網路主機、無新憑證**（本機 Neo4j bolt，與既有 `_graph_driver` 同一組）、不碰 `.git` |
| **2 canonical skill／prompt／本檔** | 本節；`docs/ARCHITECTURE.md` §3「證據等級」；`CONCEPTS.md`「外部印證」；closed-vocabulary registry 登記轉述字表。**skill／prompt 刻意不改**：轉述字表與具名規則不得出現在 `prompts/`、`skills/`（L19；plan 不可越線 7）——抽取端讀得到就會挑不含那些字的引文 |
| **3 最窄 rule** | daily ⑬ 的 argv **不變**（`tests/test_daily_task.py` 逐項相等照過）；不新增 step、不進任何新的 allowlist；`.codex/rules` 仍是 0 條；APP 不新增路由、request path 不跑分類（只讀 artifact）。prepare 的多讀與既有的唯讀查圖同一個 session、同一組憑證 |
| **4 contract test** | `tests/test_corroboration.py`（plan §5 九個夾具＋Sivers 舊口徑對照＋逐份豁免）、`tests/test_relay_language.py`（字表形狀、比對、L19 守門與偵測器自測）、`tests/test_layer_stats.py`（三種理由、違反數、基準升降、`summary_line`）、`tests/test_research_actions.py`（packet 的證據等級預告與讀不到時的缺席）、`tests/test_merge_side_effects.py`（MERGE 語意的模擬） |
| **5 端到端 smoke** | 見 baseline §18：真實圖上新規則 230 條外部印證（6.0 基準 250：升 2〔6.3c 名冊新公司〕、降 22〔6.3b GSR 3＋規則 19：未具名 13／名冊無名 4／轉述 2〕），逐條與 6.0 模擬對照；`ec_without_naming_quote` 0；①獨家且全自報 73 → 77（與 plan §0.2 預測的 4 個節點相同）；走圖九型命中不變；分類全圖 0.5 秒。daily ⑬ 的**同一條 argv** 加 `--dir <scratchpad>` 實跑一次（真實 APP 狀態與候選序列不動）：84／84 完成、exit 0；真實目錄只重 materialize `--graph-walk --structure-table`，心跳段 3 印出新的那一行 |

### Sandbox impact review 結論（2026-10-02，Phase 5 Step 5.6：候選狀態每日序列）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | daily ⑬ 的 `python -m webapp materialize --candidates` **多一個寫入、讀取不變**：候選板 artifact 寫完之後，改寫 `library/private/measurement/candidate_state_series.jsonl`（目錄由程式建；ignored、private）。做法是讀既有行、同日那一行換掉、壞行原樣留著，整檔寫到同目錄的 `.tmp` 再 `os.replace`。**只寫不讀**：心跳與 APP 都不吃它。**沒有新讀取、沒有新網路主機或憑證**。寫失敗只印警告，候選板 artifact 照寫。預設以外的 state 目錄（測試、`--dir`、`STOCKBOT_APP_STATE_DIR`）寫在那個目錄裡的 `measurement/`，試跑碰不到真實序列 |
| **2 canonical skill／prompt／本檔** | 本節；plan §7。這份序列是量測的原料，結案與之後的 Phase 才會讀它；在那之前沒有任何 skill 或 prompt 需要知道它 |
| **3 最窄 rule** | daily ⑬ 的 argv **不變**（`tests/test_daily_task.py` 逐項相等照過）；不新增 step、不進任何新的 allowlist；`.codex/rules` 仍是 0 條。新寫入點在 `library/private/` 之下（已 ignored，`git ls-files library/private` 仍為空），與 ⑬ 既有的寫入（`library/private/app/state/`）是同一棵樹、同一個 writer。request path 不碰它：寫入只在 `materialize_candidates`，serve 端三個模組不得 import materialize（`tests/test_webapp_request_path.py`） |
| **4 contract test** | `tests/test_webapp_candidates_series.py` 涵蓋：同日重跑 1 行、跨日 2 行、壞行原樣保留且前後好行都在、計數照抄 artifact（`held` 讀不到是 null）、只有預設 state 目錄寫真實路徑、真的走 `materialize_candidates`、寫失敗不擋候選板 |
| **5 端到端 smoke** | 2026-10-02 真實 `materialize --candidates`：序列出現第一行，`counts`／`side`／`no_narrative`、`date`、`oldest_stall_days` 與 artifact 相同；心跳逐行對照沒有新行（候選行的變動是當天 Sheet 補了 COHR）；備份的「之後變動未備份」多 1 檔，代表新檔在備份範圍內 |

### Sandbox impact review 結論（2026-10-02，Phase 5 Step 5.5：計分表接主題等權組基準＋APP 計分表頁）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | daily ⑬ 的 `python -m webapp materialize --scorecard` **讀取變多、寫入不變**：多讀主題等權組 ledger `library/private/alpha/theme_cohorts/*.jsonl`（本機、唯讀；「哪一組是基準」與追蹤表同一支 `alpha.theme_cohort.measurement_cohort`）。**網路**：yfinance 多抓「組成員中原本不在取價清單的」那幾檔（2026-10-02：42 → 49 檔，多 7 檔），**同一組主機、無新憑證**；仍受程式裡的上限 `MAX_PRICED_SYMBOLS`（200）約束，截斷順序是基準 → 點名標的 → 成員（基準永遠留著、成員先被截），截掉的印在 artifact 的 `price_budget.truncated` 與 `theme_cohort.missing`。取價改為跳過 NaN 收盤（§0.6 #3）。**寫入**：仍只寫 ignored derived cache `account_scorecard.json`（schema `/2`）。**APP**：多一個 GET `/api/v1/account-scorecard`，只讀這份 artifact、照抄，不重算、不抓價、不寫任何東西。心跳段 5 讀同一份 artifact，多印一格「主題等權組基準：有／無」，零網路 |
| **2 canonical skill／prompt／本檔** | 本節；plan §6；`docs/ARCHITECTURE.md` 心跳段 5 那一段（四個已知偏差、第三個基準、APP 頁）。`skills/daily-brief` 的畫面表不變：它照抄心跳段 5，那一格已在心跳裡 |
| **3 最窄 rule** | daily ⑬ 的 argv **不變**（`tests/test_daily_task.py` 逐項相等照過）；不新增 step、不進任何新的 allowlist；`.codex/rules` 仍是 0 條。APP 多一個**只讀**路由（仍只綁 127.0.0.1、仍在 Cloudflare Access 後面、沒有寫入端點）：請求路徑的四種證明改走同一份 `STATE_ROUTES`，另有一條測試守「路由表＝`/meta` 的 endpoints＝四種證明走的清單」——順手補上一直沒被證明過的 `/structure-readings` 與 `/meta` 漏列的 `/candidates` |
| **4 contract test** | `tests/test_account_scorecard.py`（對組的超額＝手算、本檔被排除、組缺席三種 kind 不是 0、成員取不到價有自己的 reason、成員併進取價清單且 `requested` 增量＝新增檔數、截斷先截成員不擠掉基準與點名、多組不猜、freshness 跟組不跟價、render 與心跳那一格、NaN 收盤被跳過端點退回前一根、第四條已知偏差）；`tests/test_webapp_request_path.py`（`STATE_ROUTES`＋守門測試）；`tests/test_heartbeat.py` |
| **5 端到端 smoke** | 見 baseline §18：同一份真實價格上改前（master）與改後逐格比對 16／16 相同；重放 10-01 的 NaN 收盤 7／10 格被污染、改後＝乾淨價格；真實 `materialize --scorecard`；心跳段 5 逐行對照只多那一格；headless Edge 在臨時實例渲染 `#/account-scorecard` |

### Sandbox impact review 結論（2026-10-02，Phase 5 Step 5.4：圖預測對錯表）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | daily ⑬ 的 `python -m webapp materialize --structure-readings` **讀取變多、寫入不變**：多讀每個節點讀圖 ledger 的全部紀錄（含被取代的；本來就讀）、`library/leads/pending_leads.json`（判觸及引用文件的 `published_at`）、同一個 Neo4j bolt 本機連線上一條**唯讀** Cypher（`MATCH (d:SourceDoc) RETURN d.id, d.published_at`，`READ_ACCESS` session、用完即關）。**無新增網路主機或憑證**（Neo4j 本機與既有 `_graph_driver` 同一組）。只寫 ignored derived cache `structure_readings.json`（schema `/2`）。Neo4j 讀不到時錯的種類整段 `upstream_unavailable`、終局照算；as-of 視角明確拒絕（`point_in_time_unavailable`） |
| **2 canonical skill／prompt／本檔** | 本節；plan §5；讀圖頁的預測表與 `this_is_not` 新句 |
| **3 最窄 rule** | daily ⑬ 的 argv **不變**；不新增 step、不進任何新的 allowlist；`.codex/rules` 仍是 0 條；APP 不新增路由（structure-readings 同一個 GET，artifact 多 `predictions`） |
| **4 contract test** | `tests/test_reading_predictions.py`（夾具鏈 A／A'／B／C／D／E 逐筆終局、改寫不算對、staleness 不是判定、沒日期與年月精度是未定日、讀不到圖是 upstream_unavailable、判觸及只看單數 judgment 與 `#n` 後綴、到期後重讀同讀法＝對、真實 15 筆的形狀、artifact v2、心跳一行與三種缺席、快照鍵） |
| **5 端到端 smoke** | 見 baseline §17（真實資料 materialize、預測表與 5.0 手算逐筆相同、心跳逐行對照、headless Edge 渲染讀圖頁） |

### Sandbox impact review 結論（2026-10-02，Phase 5 Step 5.3：`record_trade.py --backfill-before-receipts`）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | 只在互動 session 由使用者跑。**網路**：Google Sheet 讀一次，與 `--log-only` 同一組呼叫（`read_portfolio_values`、`fetch_portfolio`、`locate_portfolio_cells`）；Sheet 寫入函式 **0 呼叫**，因為旗標強制 `--log-only`，配 `--apply` 會被拒收。**寫入**：只有 `library/trades/trade_log.jsonl` append 一行（A5，append-only）；同一筆重跑不重寫。**讀**：`config/beta_policy.json`、`config/investment_policy.json`、名冊、排程時區設定。**不讀**今天的判斷：敘事 ledger、候選板、個股頁、watch、lifecycle 都不碰（R2-a 用記次替身與開檔稽核實測為 0）。**fail closed**：七種入口拒收與「排程時區讀不到」都在碰 Sheet 之前；「名冊讀不到」在讀 Sheet 之後、寫入之前。三者都是 exit 2、什麼都不寫。**無新增網路主機或憑證** |
| **2 canonical skill／prompt／本檔** | 本節；本檔「記一筆成交」的回填段；plan §4。`skills/investment-research` 只指到 `scripts/record_trade.py`，不必改 |
| **3 最窄 rule** | 不進任何無人值守路徑：`record_trade` 在 `.claude/**`（tracked）、`.codex/**`、`crons/**`、`config/**` 都是 0 命中。tracked 的 `.claude/settings.json` 沒有 allow 條目，`.codex/rules` 0 條。⚠ **使用者本機、gitignored 的 `.claude/settings.local.json` 有 `Bash(python *)`**：互動 session 不經提示就能跑這條，也就是直接 append trade_log。這條寬權限早於 5.3，對每一支 `scripts/*.py` 都一樣，包括既有的 `--log-only`／`--apply`。本 Step 不改權限檔；要不要收窄由使用者決定（plan §14） |
| **4 contract test** | `tests/test_record_trade_receipt.py` §7 涵蓋：七種拒收逐字斷言理由，且 Sheet 0 讀、trade_log 不建檔、判斷讀取 0；排程時區讀不到也拒收；名冊讀不到 fail closed；名冊沒有這家照實記 None；放行一筆時收據形狀逐鍵相等、Sheet 0 寫、重跑不重寫；5% 上限的夾具持股合計＝NAV，並斷言擋下理由是「超過單筆上限」（R2-a C2，上限放寬到 99% 的變異會紅）；回填賣出不要 watch；不帶旗標的 `--log-only` 照讀敘事；`NARRATIVE_STATES` 封閉。live lane 照抄 `backfilled` 標記的測試在 `tests/test_measurement_lanes.py` |
| **5 端到端 smoke** | 沒有真實跑：回填寫的是 append-only authority，屬於使用者動作（plan §14 #3）。R2-a 的獨立 harness 跑 132 項檢查、0 失敗：Sheet 呼叫記次、socket 全擋、開檔稽核、真實 trade_log 指紋 `861d2008…d5` 前後不變。條件修正後另跑窄範圍覆核 |

### Sandbox impact review 結論（2026-10-02，Phase 5 Step 5.2：追蹤表三條 lane＋主題等權組基準）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | daily ⑤ `scripts/outcome_if_settled_today.py` 與 ⑬ `python -m webapp materialize --positions` 共用的 `collect()` **讀取變多、寫入不變**：多讀 `library/trades/trade_log.jsonl`（live lane）、敘事 ledger `library/private/alpha/briefs/`（paper lane）、`library/leads/pending_leads.json`（首次點名它的 lead）、主題等權組 ledger、`config/beta_policy.json`（alpha 判別）與名冊（持股解析）——全是本機檔、唯讀。**網路**：history lane 的 22 檔與 2 個基準沿用原路徑；新 lane 多抓 paper／live 與主題等權組成員的收盤（yfinance，**同一組主機、無新憑證**），去重後受程式裡的上限 `MAX_LANE_SYMBOLS`（60，基準永遠留著）約束、截掉的印在報表與 artifact 的 `price_budget`（⚠ 2026-10-29 上限拿掉、全部取價，見 2026-10-29 那一節）；2026-10-02 實際 17 檔（2 基準＋4 paper＋15 成員，重疊 4）。**寫入**：⑤ 仍只寫 `library/private/decision_lab/outcome_aggregate.json`／`.jsonl`（既有四欄＝history，一字不動；新資料只住 `lanes`／`theme_cohort` 兩個新鍵）；**帶 `--no-benchmark` 的診斷跑法改為不寫**（以前會把當天那一行的超額蓋成 null，plan §0.6 #1）。⑬ 仍只呼叫 `collect()`、不寫聚合檔，只寫 ignored derived cache `positions.json`（schema `/2`） |
| **2 canonical skill／prompt／本檔** | 本節；plan §3；APP positions 頁頁首的三條 lane 說明與 `this_is_not` 新句 |
| **3 最窄 rule** | daily ⑤ 與 ⑬ 的 argv **不變**（`tests/test_daily_task.py` 逐項相等照過）；不新增 step、不進任何新的 allowlist；`.codex/rules` 仍是 0 條；APP 不新增路由（positions 同一個 GET，artifact 多 `lanes`） |
| **4 contract test** | `tests/test_measurement_lanes.py`（主題等權組排除本檔與缺價列出、NaN 收盤不收、live 收據照抄與 backfilled 標記、賣出 FIFO、幣別不一致缺席、paper 錨第一份 v2、GBp 結算、三條 lane 分母分開、組缺席／多組、取價上限截斷、空 lane 印「還沒有列」、聚合檔四欄不變＋同日去重、`--no-benchmark` 不寫、artifact v2 照抄、freshness 跟成員不跟價、心跳段 4 與快照鍵、舊 artifact 缺 lanes 印缺席）；`tests/test_webapp_positions.py`（materialize 只呼叫 collect）；`tests/test_heartbeat*.py` |
| **5 端到端 smoke** | 2026-10-02 真實資料：`collect()` → live 0 列（beta 事件 2 不進 lane）、paper 4 列（錨點 2026-09-29，SIVE.ST 用第一份 v2）、history 22 列錨點指紋 `6ea352ed…7b93` 與 5.0 相同；同一份價格上改前（HEAD 版）與改後 history 的 rows／三量／等權逐位相同；`materialize --positions` 後聚合檔指紋不變、artifact `/2`；心跳段 4 與 5.0 逐行對照只在 lane 行變；headless Edge 在臨時實例（8798）實際渲染 `#/positions` 的三條 lane 與 paper 表。⚠ 2026-09-10 起長駐的 APP 行程用的是當時的程式，要重啟才讀得到 `/2`（它對 09-10 之後新增的結構表、走圖、讀圖、候選板也一直回 404） |

### Sandbox impact review 結論（2026-09-30，Phase 3 Step 3.7：個股頁首屏、稽核區、readiness、downside）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | `python -m webapp materialize <T>…`（daily ⑬ 同一條）的讀取**變多、寫入不變**：每一輪多載一次候選推導的輸入（同一輪帶 `--candidates` 時個股頁與候選板共用這一份，不是各讀一次 Sheet／FX）——與 `--candidates` 同一個 `alpha.providers.candidates.candidate_context`：watch registry、thesis lifecycle、讀圖對圖（Neo4j bolt 本機，唯讀）、敘事 ledger、Google Sheet（`spreadsheets.readonly`，已持有判定）、邊緣判定（Engine C 本機檔＋市值正規化的 FX，yfinance，與 `--beta`／`--candidates` 同一個 `get_fx_snapshot`）；thesis memo 檔（downside 的推翻條件，唯讀）。只寫 ignored derived cache（個股 artifact，atomic）。**無新增網路主機或憑證**。as-of 視角不載（`point_in_time_unavailable`）。`python -m briefing alpha-card`／`analyst-view` 單檔 CLI 多讀一次圖與讀圖 ledger（鏈段需求端、讀圖面板），唯讀；CLI **不讀 Sheet**，所以候選與 downside 兩個選配面板在 CLI 印「這次沒有給」（as-of 視角讀圖也明確拒絕）。讀不到任何一項＝兩個選配面板說 `upstream_unavailable`，其餘照走 |
| **2 canonical skill／prompt／本檔** | 本節；`skills/research-drain` 段 5 補「讀圖缺席 blocker 的下一步是寫讀圖、不得標 settled」；`docs/ARCHITECTURE.md` §6.7（面板、readiness、鏈段需求端）；`CONCEPTS.md`「候選狀態板」「判斷錯了值多少」 |
| **3 最窄 rule** | daily ⑬ 的 argv **不變**（`tests/test_daily_task.py` 逐項相等照過）；不新增 step、不進任何 allowlist；`.codex/rules` 仍是 0 條；APP 不新增路由（個股頁多三個面板，同一個 GET） |
| **4 contract test** | `tests/test_stock_page_phase3.py`（downside 歸屬與落格、個股頁與候選板同一推導、三種缺席、讀圖升核心兩個方向＋圖變動端到端、鏈段需求端、三題稽核格是同一個 Datum、bet 三段純文字、history_not_comparable 對稱面）；`tests/test_analyst_view.py`（封閉清單、INJECTED_PANELS）；`tests/test_argument_layer.py` |
| **5 端到端 smoke** | 見 Step 3.7 的合併驗收（真實資料 materialize、readiness 前後對照、鏈段逐檔比對、headless Edge 渲染 AXTI 與無敘事一檔） |

### Sandbox impact review 結論（2026-10-06：心跳段 3 加「等你提供的文件 N 份」；source-trace 預設改開口）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | 心跳段 3 多一行、快照多一鍵 `pq2.source_trace_review`：數的是 `engine_b.todo.active_items()` 裡 `type == "source_trace_review"` 的筆數——與「球在你手上」同一個 SSOT、同一次 `todo.load()`，**不新增任何讀取面、不寫任何 authority、不連外、不開 subprocess**。skill 的改動只影響互動 session（研究者撞到拿不到的來源時鑄 `source_trace_review` 而不是 park）；daily 裡沒有任何步驟讀 source-trace skill |
| **2 canonical skill／prompt／本檔** | `skills/source-trace/SKILL.md`「付費報告」預設翻轉＋新節「向使用者要文件」（兩種要求、格式、讀後報告）；`.agents/`、`.claude/skills` 副本由 `scripts/sync_agent_skills.py` 同步；本節；Phase 7 failure log #29 |
| **3 最窄 rule** | 無新 rule、無新 allowlist、daily 的 argv 不變；`.codex/rules` 仍是 0 條 |
| **4 contract test** | `tests/test_heartbeat.py::test_documents_awaiting_user_line_counts_source_trace_review_from_todo_ssot`（數字等於 todo SSOT；快照鍵存在）；既有 `test_heartbeat_phase1` 的快照鍵封閉清單測試隨鍵更新照跑 |
| **5 端到端 smoke** | 2026-10-06 本機 `crons\heartbeat.py`：段 3 印「等你提供的文件 0」（pool 裡目前沒有未結案的 `source_trace_review`——這個 0 是「沒人開口」，不是「沒東西要」；第一次開口那天較昨 diff 會亮） |

### Sandbox impact review 結論（2026-09-29，Phase 3 Step 3.6：候選狀態板＋心跳）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | `python -m webapp materialize --candidates`：推導、**不寫任何 authority**——讀敘事 ledger（`library/private/alpha/briefs/`）、讀圖對圖（Neo4j bolt 本機，唯讀）、watch registry、thesis lifecycle、Engine C（三題走 `?mode=ro`；四盞燈走唯一串接點 `alpha.providers.wipeout.wipeout_for`（2026-10-01 Step 4.6a 合一；取數仍是 `engine_c.checklist.get_wipeout_inputs`），與單檔 materialize 同一條一般連線，`get_conn` 開庫時會跑建表 DDL；邊緣判定的市值正規化 `alpha/providers/market_normalization.py` 另以 `sqlite3.connect` 開一般連線）、Google Sheet（`spreadsheets.readonly`，已持有判定）、邊緣判定的 FX（同一支 `market_normalization` 經 yfinance 取一次，與同一步 `--beta` 用的是同一個 `get_fx_snapshot`）。Step 4.6 起稀釋燈要印「占市值 %」：新股發行金額有值時（只有 10-K／10-Q 國內申報人）`wipeout_for` 多經同一支 `market_normalization.screen_inputs` 讀本機快照與 registry——**結算幣別是 USD 就不取 FX**（2026-10-01 這 35 檔全是 USD 掛牌），所以單檔 materialize 實際仍不取 FX；哪天出現非 USD 的國內申報人，會走同一個 `get_fx_snapshot`（同一組主機，無新憑證）；只寫 ignored derived cache `library/private/app/state/candidates.json`（atomic）。**無新增網路主機或憑證**：Sheet readonly 與 `--positions` 同一組、yfinance FX 與 `--beta` 同一組、Engine C 是本機檔（2026-09-29 3.6 審查 c9 與覆核更正：原稿把 Engine C 全寫成 `?mode=ro`、漏了 FX，覆核再抓到 FX 的同組來源寫錯）。`engine_b/cli.py::_held` 改呼叫共用的持股身分解析，語意不變（全部持股、含 beta、Sheet 讀不到 fail closed；2026-09-29 實測 pq1 排序對 3.0 基準 12 則逐位相同）。`risk/hard_caps.py` 只匯出判別函式（#17），硬擋行為不變。心跳只多讀一份 state artifact（零網路） |
| **2 canonical skill／prompt／本檔** | 本節與上方 materialize 命令；`skills/alpha-status`（pane 1 候選板照抄 artifact）、`skills/daily-brief`（持久畫面表加候選板、⑬ 命令同步）、`skills/lead-intake`（三題已落地）；`docs/ARCHITECTURE.md` state artifact 段；`CONCEPTS.md`「候選狀態板」 |
| **3 最窄 rule** | daily ⑬ 的 argv 加一個旗標 `--candidates`（`tests/test_daily_task.py` 逐項相等）；不新增任何 step、不進任何新的 allowlist；`.codex/rules` 仍是 0 條。APP 多一個 GET 路由 `/api/v1/candidates`（沒有寫入端點；請求路徑測試四份清單都加了它，含 405 與斷網） |
| **4 contract test** | `tests/test_candidates.py`（持股解析、已持有、五組＋附組、前提四條各一、連結斷了進佇列段、滯留不歸零、組內字母序、rollup 只數、`_held` 語意、`hard_caps` 匯出同一函式）；`tests/test_webapp_candidates.py`；`tests/test_webapp_request_path.py`；`tests/test_heartbeat.py`／`test_heartbeat_phase1.py`（候選行、三題行、歸零旗標彙總、新鍵首日） |
| **5 端到端 smoke** | 2026-09-29：真實資料 `materialize --candidates` → 可開 0／缺 X 0／等回落 1（AXTI）／不要 0／已持有 1（SIVE.ST，宣告缺 X 照留）／非倍率候選 2（COHR、LITE）／無敘事 69、持股解析不到 1（TYO:7803）；`webapp status` 列得出 `candidates`；headless Edge 實際渲染 `#/candidates` 與 positions 頁的候選板連結；心跳較昨印「首日 10 項」而不是 10 個「未讀到→N」 |

### Sandbox impact review 結論（2026-09-29，Phase 3 Step 3.4：短評 v2 與敘事來源的 watch）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | ①`python -m alpha brief <T> --add spec.json` 的副作用**變多**：寫入前讀 Neo4j（讀圖現行狀態，唯讀 bolt）與 Engine C（三題，`?mode=ro`），先在 registry 副本上**預演** watch 登記（任何登記失敗都在 append 之前拒收，ledger 不動；R2-a C1），再 append `library/private/alpha/briefs/<T>.jsonl`，最後正式**寫 `library/leads/event_watches.json`**（`disproof[]` 登記成語意 watch、收掉舊版 active 的、寫處置收據；寫入前先把本公司敘事來源已過到期／date 已到的 watch 做 daily 同一條轉換）；新寫一律 v2。`--retract` 同樣會收 watch。**寫 registry 前先取互動 writer lock**（plan §0.5；daily 也寫這個檔）。②`python -m engine_b.event_watch add` 新旗標 `--wake-brief <co:*>`（kind 限 date／entity_filing_signal／related_entity_signal）。兩者都是互動專用、零 LLM、不寫圖／Engine C／thesis |
| **2 canonical skill／prompt／本檔** | 本節；`skills/research-drain`（新段 `narrative_rewrite` 的 consumer）；`docs/ARCHITECTURE.md` §6.11 v2 段；研究包 `brief_frame` 改 v2（`alpha/models/session_assessor.py`） |
| **3 最窄 rule** | 兩個命令都不進任何無人值守 allowlist；`.codex/rules` 仍是 0 條；daily 的 `DAILY_STEPS` 不變——daily 的 ⑩ `todo sync` 照舊跑 `check_watches`，`wake_brief` 的 date watch 到點會在那一步轉 fired（分到 narrative_rewrite，不鑄號） |
| **4 contract test** | `tests/test_narrative_v2.py`（v2 拒收規則逐條、寫入當下前提、連結不重登、換版／撤回不吞觸及、重寫須處置、wake_brief 兩條路、歸屬以來源）；`tests/test_queue_segments.py`（段序封閉） |
| **5 端到端 smoke** | 2026-09-29：真實 registry 上 `semantic_active` 仍 36、147 筆既有 watch 的 `expiry_class` 一筆沒變；v1 7 行 id 重算 7／7、固定夾具的 `fill_brief` 輸出 sha 等於 3.0 基準；`python -m audit invariants` 13 PASS |

### Sandbox impact review 結論（2026-09-29，Phase 3 Step 3.3：三題、主題等權組、邊緣判定）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | ①`python -m alpha theme-cohort [<TICKER>] [--format json]`：**唯讀**（讀 `library/private/alpha/theme_cohorts/*.jsonl`），零網路。②`python -m engine_b.todo add-theme-cohort --spec <file>`：驗 spec、成員以 registry 嚴格比對解析，**寫 `library/leads/todo_pool.json`**（鑄一個帶凍結 spec＋digest 的 manual 項）。③`python -m engine_b.todo complete-theme-cohort <n>`：讀凍結 spec、比對 digest，**append `library/private/alpha/theme_cohorts/<題材>.jsonl`**，再結案那個編號。②③都是互動專用、零網路、不寫 Engine C／圖／thesis。三題本身沒有新入口：materialize 時由 `briefing/alpha_view/sources.py` 以**唯讀**連線讀 Engine C（`?mode=ro`）；邊緣判定的市值正規化沿用 `alpha/providers/market_normalization.py`（FX 取一次），只在 materialize 跑 |
| **2 canonical skill／prompt／本檔** | 本節與下方「主題等權組」命令段；`CONCEPTS.md` 新增三個詞條（財務三題、主題等權組、邊緣判定）；`docs/ARCHITECTURE.md` read model authority map 加 `three_questions` 列。research-drain／daily-brief 的 consumer 在 3.4／3.6 接 |
| **3 最窄 rule** | ②③寫 pq2 池與 private ledger，**不進任何無人值守 allowlist**；`.codex/rules` 仍是 0 條；daily 的 `DAILY_STEPS` 本 Step 不變（三題跟著既有 ⑬ materialize 跑） |
| **4 contract test** | `tests/test_theme_cohort_pq2.py`（bare go／手寫 receipt 拒收、digest 不符拒收、已 drop 拒收、一般 manual 不受波及）；`tests/test_three_questions.py`（每個缺席出口、PIT、ADR 型不換算、沒有布林結論、邊緣 AND 與無法量）；`tests/test_three_question_inputs.py` |
| **5 端到端 smoke** | 2026-09-29：`python -m alpha theme-cohort` 印「0 組」；73 檔三題試跑每一行都有值或具名缺席；邊緣三態 25／46／2 與 3.0 基準相同 |

主題等權組（互動）：
```powershell
& '.venv\Scripts\python.exe' -m alpha theme-cohort [<TICKER>]                       # 唯讀：現行的組／一檔屬於哪幾組
& '.venv\Scripts\python.exe' -m engine_b.todo add-theme-cohort --spec <spec.json>   # 研究步驟：凍結 spec 進一個 pq2 編號（excluded 每項必寫 company_ids，2026-10-30）
& '.venv\Scripts\python.exe' -m engine_b.todo complete-theme-cohort <n>             # 使用者 go 之後：比對 digest 才寫 ledger（bare go 拒收）
```

### Sandbox impact review 結論（2026-09-29，Phase 3 Step 3.2：Engine C 機械歷史表＋daily ②b）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | 新入口 `python -m engine_c.history_backfill`（回填；互動）與 `... --incremental`（daily ②b，排在 ② ETL 之後）。**網路**：yfinance（`query*.finance.yahoo.com`，與 ② 同一個主機群）、SEC `data.sec.gov`（companyfacts、submissions）與 `www.sec.gov/files/company_tickers.json`（與 ⑫ 基期補值同一組主機）。**寫入**：只寫 Engine C 正式庫的三張新表 `price_history`／`corporate_actions`／`fundamental_history`（可重建的 ETL 觀測；建表由 `engine_c.db._ensure_sqlite_schema` 在開庫時 CREATE IF NOT EXISTS，舊表一欄不動——2026-09-29 以 `PRAGMA table_info` 指紋比對 3.0 基準相同）。不寫人工 ledger、不寫任何 authority、不碰 `.git`、零 LLM、零憑證（SEC 只要 User-Agent）。單檔失敗記進報告、不 fail 整步；全部價格都抓不到才 exit 1（心跳段 1 看得到） |
| **2 canonical skill／prompt／本檔** | 本節；本檔 Engine C 命令段（回填與增量兩行）；`crons/daily_task.py` 的 `DAILY_STEPS` 註解。skill 不動 |
| **3 最窄 rule** | Windows daily 不經 Codex，`.codex/rules` 仍是 0 條，不增不減；新命令字串只進 `DAILY_STEPS` 這一個封閉清單 |
| **4 contract test** | `tests/test_daily_task.py::test_daily_steps_are_exactly_the_closed_list`（②b 逐項相等：argv、15 分鐘、writes、network）與 `::test_timeouts_fit_inside_the_task_time_limit`；`tests/test_engine_c_history.py`（PIT、冪等、分割、20-F 只有年度、拒寫原因、落後不寫） |
| **5 端到端 smoke** | 2026-09-29 先對正式庫的 backup API 副本跑全體回填（73 檔價格、EDGAR 43 檔寫入／29 檔無 CIK／CDNS 落後 89 天不寫），再在 writer lock 下對正式庫跑；台股月營收以既有 `python -m engine_c.monthly_revenue --backfill 48` 補到 2022-09（TPEX 2022-10 一個月 MOPS 逾時，報告列出）。回填報告：`docs/reports/2026-09-29-phase3-step32-backfill.md` |

### Sandbox impact review 結論（2026-10-01，Phase 4 Step 4.6：`fundamental_history` CHECK 遷移）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | 新入口 `python -m engine_c.migrate_fundamental_metrics`（**互動專用、一次性**；預設 dry-run 只印列數與缺的字彙）。`--apply`：先取互動 writer lock（被占用 exit 2，不等、不搶）→ sqlite3 backup API 把正式庫（WAL）整份備份到同目錄 `backups/<stem>.pre-metrics-<UTC>.db`（`quick_check`＋`fundamental_history` 列數與內容摘要相同才算備好；不覆寫既有備份）→ 一個 `BEGIN IMMEDIATE` 交易內建新表、整表複製、對帳、換名、補索引、再對帳——任何一步不符就 rollback，正式庫一字不動（exit 3）→ 收據 JSON 寫在備份旁。只動 `fundamental_history` 一張表的 CHECK；不寫人工 ledger、不寫任何 authority、不連網、不碰 `.git`、零 LLM、零憑證。冪等：已是新字彙就印「不需要遷移」 |
| **2 canonical skill／prompt／本檔** | 本節；本檔 Engine C 命令段。skill 不動 |
| **3 最窄 rule** | **不進任何無人值守 allowlist**：daily 不跑它，`.codex/rules` 仍是 0 條。daily ②b 的既有命令不變；未遷移的庫上它只略過兩個新指標並計數（`summary.late_metrics_skipped`，daily 印得出來），其餘指標照寫——不會因 CHECK 而整批 `outcome=error`。落在本機既有的 `Bash(python *)` 之下，補償控制＝dry-run 預設＋writer lock＋備份對帳＋單交易 rollback |
| **4 contract test** | `tests/test_engine_c_equity_issuance.py`（未遷移只略過並計數；備份／重建／對帳／冪等／不覆寫備份；對帳不符 rollback 且舊 CHECK 原樣；新 CHECK 收得下新指標）；`tests/test_engine_c_history.py::test_metric_vocabulary_is_the_same_in_sqlite_postgres_and_schema_sql`（SQLite DDL、`schema.sql`、Postgres 遷移檔三處字彙相等；Postgres 走版本化檔 `engine_c/migrations/20261001_add_equity_issued_value_metric.sql`，已套用的舊檔不改） |
| **5 端到端 smoke** | 2026-10-01：正式庫 dry-run（5637 列、缺 2 個字彙）；正式庫 `--apply` 被執行環境的權限檢查擋下，**未遷移**。整條入口改在副本上跑完：`?mode=ro`＋backup API 複製 → `--db <副本>` dry-run → `--apply`（5637 列、摘要前後相同、table_info 指紋不變）→ 再跑一次印「不需要遷移」→ 非增量 EDGAR 回填兩輪（舊指標 5637 列逐列相同）→ 逐檔燈色（`docs/reports/2026-10-01-phase4-baseline.md` §22）。同日 23:25 經使用者授權，正式庫照同一順序跑完：`--apply`（5637 列、摘要前後相同，收據在 `library/private/engine_c/backups/`）→ 互動 writer lock 下非增量回填 → 舊指標逐列相同、逐檔燈色與副本 73 檔相同 |

### Sandbox impact review 結論（2026-09-29，Phase 3 Step 3.1c：兩支唯讀 CLI 退役）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | `python -m query.coverage_gaps`、`python -m query.duplicate_nodes` 兩個命令字串**退役**：`__main__` 只印退役訊息到 stderr 並 exit 2（不連 Neo4j、不讀任何檔、不寫任何東西）。模組裡的掃描與分桶函式（`scan`、`bucketize`、`pair_candidates`…）照留，`query.graph_walk.collect()` 照舊呼叫。**純收緊，零新增**：沒有新網路主機、新憑證、新寫入 |
| **2 canonical skill／prompt／本檔** | 本節；本檔「Web App／API」命令清單與 materialize 表那一列；`skills/research-drain` 第三段（⑨ 的逐字對照改看走圖第 9 型）、`skills/daily-brief`（覆蓋缺口一句）。skill 的 `name`／`description` 未變，不需重跑 `sync_agent_skills.py` |
| **3 最窄 rule** | 兩個命令字串從未進過任何 unattended allowlist（`git grep` `.codex`／`.claude`／`config`／`crons`／`deploy` 為 0）；`.codex/rules` 仍是 0 條，不增不減 |
| **4 contract test** | `tests/test_duplicate_nodes.py::test_the_retired_clis_say_so_instead_of_exiting_quietly`（兩支都 exit 2、stderr 指回走圖）；`::test_the_queue_segment_points_at_a_consumer_that_really_mentions_it`（skill 不得再叫人跑 `-m query.duplicate_nodes`）；逐字到得了輸出的三條測試改驗走圖 markdown |
| **5 端到端 smoke** | 2026-09-29 實跑：兩支舊命令 exit 2；`python -m query.graph_walk` 第 9 型逐對印兩端逐字（例 `tech:eml` ↔ `tech:inp_eml`）與射程段；daily 不跑這兩個命令，不受影響 |

### Sandbox impact review 結論（2026-09-26，Phase 2 Step 2.6：走圖取代 coverage）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | daily ⑬ 的命令字串 `-m webapp materialize ... --coverage ...` → `... --graph-walk ...`（**同一個入口的旗標改名，不是新入口**；舊旗標不留別名）。`--graph-walk` 跑 `query.graph_walk.collect()`：本機 Neo4j bolt 唯讀（邊、全部節點 id、coverage 掃描、重複節點掃描，同一個 session）＋讀圖 ledger（`library/private/alpha/structure_readings/*.jsonl`，唯讀）＋`library/leads/pending_leads.json`（唯讀）。**只寫** `library/private/app/state/graph_walk.json`（ignored derived cache，atomic）。無新網路主機、無憑證、不寫任何 authority、不碰 `.git`。`python -m query.graph_walk` 是互動／稽核用的新唯讀入口（不在 daily 清單） |
| **2 canonical skill／prompt／本檔** | 本節；本檔「Web App／API」命令與 materialize 表；`skills/research-drain`（第三段改成走圖）、`skills/alpha-status`、`skills/daily-brief`、`skills/system-decompose` 已同步（`python scripts/sync_agent_skills.py`）；`docs/ARCHITECTURE.md` state kind 段 |
| **3 最窄 rule** | Windows daily 不經 Codex，`.codex/rules` 仍是 0 條，不增不減 |
| **4 contract test** | `tests/test_daily_task.py` 的 `DAILY_STEPS` 逐項相等斷言同一個 commit 改；`tests/test_webapp_graph_walk_watches.py` 斷言舊路由 `/api/v1/coverage` 回 404、`#/coverage` 不在 nav；`tests/test_graph_walk.py` 守 `query/` 只有 `graph_walk.collect()` 一處 import `alpha/` |
| **5 端到端 smoke** | 2026-09-26 實跑 `python -m webapp materialize --graph-walk`：`graph_walk.json` 約 190 KB、九型與 `python -m query.graph_walk` 同數；`python -m webapp status` 列 `graph_walk`、不列 `coverage`；`python -m crons.heartbeat` 段 3 印九格走圖行；`python -m audit invariants --only QueueSegments` 讀得到 `graph_holes`（不再是三段「未讀到」） |

### Sandbox impact review 結論（2026-09-24，Phase 1 Step 1.2a：一個 Windows daily）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | **可執行面＝`crons/daily_task.py` 的 `DAILY_STEPS` 這份封閉清單**（程式寫死、無 LLM 選命令；1.2a 時兩個 LLM 步驟由 `llm.executor=none` 記 skipped）。每步 `shell=False`、venv python、cwd＝repo root。**連網主機與憑證與原 Codex daily 相同**：X API、SEC（`www.sec.gov`、`data.sec.gov`）、TWSE／TPEx／MOPS（harvest 的重訊 watcher：`openapi.twse.com.tw`、`www.tpex.org.tw`、`mopsov.twse.com.tw`，公開、無憑證；月營收刻意不在 daily——歷史頁永久可查，維持互動入口）、Yahoo／yfinance（含 `webapp materialize --scorecard` 取價；上限 `MAX_PRICED_SYMBOLS` 由 `engine_b/account_scorecard.py` 在程式裡執行，不只寫在這裡）、Google Sheet（`spreadsheets.readonly`；⑥ 的 `--by-priority` 也讀它）、Discord webhook、X 圖片快取 `pbs.twimg.com`（harvest `cache_media`，寫 `library/private/lead_media/`；R2-a NB-4 補列，舊 rules 的 justification 也漏了它）、本機 Neo4j bolt（`NEO4J_PASSWORD`，只讀：⑬ materialize、⑭ 健康審查、⑮ invariants、⑯ 備份匯出）、harvest 的 feed 主機（`crons/harvest_config.json` 的 `feeds[].url`：`mfn.se`、`www.sivers-semiconductors.com`、`feeds.finance.yahoo.com`）；**不含 Drive**（`backup_private.py run --no-drive`；2026-10-06 起含 Drive，見該日的 review）。Anthropic（`claude -p`）要到 Step 1.3 才加。**寫入範圍**：`library/leads/` 四份 state 與鎖／收工標記、Engine C private runtime（etl、FX、beta technical、XBRL 基期補值四支，不新增寫入者）、`library/private/decision_lab/` 的 `portfolio_risk_snapshots.jsonl` 與 `outcome_aggregate.json`／`.jsonl`（**不含任何 `*.db`**）、`library/private/app/`、`library/private/backups/`、`library/private/heartbeat/`（執行紀錄、心跳、capture 檔、log）。**不寫 git、不寫任何 tracked 檔**（保險檢查只讀 git，且一律帶 `-c core.fsmonitor=false`）。**Discord 發送授權**由 Windows daily 持有（原本授權給 Codex daily automation）；每一條限制由 `notifications/publisher.py` 強制（host、logical channel `private-investing`、content class `full_private`），不靠 prompt。⚠ publisher 擋不住「`.env` 的 webhook 被換成另一個 Discord webhook」——所以保險檢查比對 `.env` 指紋。 |
| **2 canonical skill／prompt／本檔** | 本節與上面兩節；`docs/ARCHITECTURE.md` §4.1；`config/daily_routine.json` 的 `schedule._doc`（唯一時間來源）與新的 `llm` 區塊；`crons/daily_brief_prompt.md` 在 Step 1.3 封存（使用者停用 Codex automation 之前它維持 PAUSED）。 |
| **3 最窄 rule** | Windows daily **不經 Codex**，`.codex/rules` 對它不適用；本 Step 不增不減任何 rule（1.3 清為 0 條）。新增的無人值守入口只有 `crons/daily_task.py` 一支；它呼叫的全部是既有腳本，新增旗標只有 `query/health_audit.py --json`（同一組檢查的機器可讀版，不新增任何連線或寫入）。 |
| **4 contract test** | `tests/test_daily_task.py`：`DAILY_STEPS` 與預期 tuple **逐項相等**；清單不得出現 serve、任意欄位寫入者、git、LLM CLI、catalyst_watch、trace-backlog、harvest-health、sweep、drain；各步 timeout 加總 < `execution_time_limit_minutes`；fail-soft、心跳一定跑、exit 0；進迴圈前例外仍組心跳並發送；保險檢查五個 fixture（tracked 檔、HEAD、`.env`、`.git/config`、`.claude/settings.local.json`）各自中止其後全部步驟；`.git/config` 變了不啟動任何 git 子行程；鎖續期（拿掉續期這條測試會紅，已實測）；外人鎖跳過寫入；自我比對三態；register 產的 XML 讀回與 config 相同。 |
| **5 端到端 smoke** | 2026-09-24 實跑 `python crons\daily_task.py`（run `bf21bb07`）：19 步 17 ok、2 skipped（`executor=none`）、約 7 分鐘（materialize 282 秒最長）；harvest 最後一輪＝當天、APP 7 份 state 當天 materialize、publisher 回 `sent` 3/3、鎖已釋放、收工標記 `finalized`。`register_daily_task.py --apply` 後 `StockBotv2-Daily` Ready（下次 05:30）、自我比對 `match`；舊兩個工作 `Disabled`。⚠ 端到端驗收仍要等**真正的排程觸發**（1.2b 的前提：`LastTaskResult 0` 且當天執行紀錄完整），手動觸發不算（L13-1）。 |

### Sandbox impact review 結論（2026-09-24，Phase 1 Step 1.10：稽核改讀新 registry）

**不新增無人值守可執行面**：`DAILY_STEPS` 與各步 argv 不變，不新增主機、憑證或寫入檔案。行為變化只在 ⑩ `engine_b.todo sync`、
寫的是它本來就在寫的 `library/leads/event_watches.json`：喚醒目標只有一個、而那個目標已結案的 active watch（`wake_pq2` 指向已結案編號、
`wake_lead` 指向 applied／triaged_no_go 的 lead）轉 `consumed` 並記 `closed`（`pq2_item_gone`／`lead_closed`）——與它醒來或到期時
既有的處置同一個結論，只是提早到目標消失的那一刻（NB2-12）；編號或 lead 不存在的不收（資料錯，由 `audit` Orphans 現形），leads 讀不到
就整個不動追源型。sync 輸出多一句「收掉叫醒目標已結案的 N」。`audit/` 只讀，不在任何無人值守步驟裡。
契約測試：`tests/test_audit_waiting.py::test_sync_closes_waits_whose_only_consumer_is_gone`；首跑（2026-09-24 互動、writer lock 下）收掉 8 筆。

### Sandbox impact review 結論（2026-09-24，Phase 1 Step 1.8：心跳改版）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | `DAILY_STEPS` 只改 ⑱ 的 argv：`-m crons.heartbeat --out {brief} --summary-out {summary_file} --write-snapshot`。心跳仍**零 LLM、零網路**：新讀的全是本機檔——⑭／⑮ 的 capture、`library/private/backups/last_backup.json`（`briefing.sources.load_backup_status`，APP 首屏同一支）、registry、leads、`docs/reports/` 檔名（題材掃描日期）、`config/daily_routine.json` 的 `theme_scan`。**新增的寫入只在 `library/private/heartbeat/`**：`heartbeat_<日期>.summary.txt`（摘要行）與 `snapshots/<日期>.json`（留 14 天，舊的刪）；都是 derived，不是 authority。⑲ 的 `--summary` 由 daily 讀那個摘要檔（讀不到退回「每日心跳」），不新增主機。⑬ `materialize --positions` 多讀一次 Google Sheet（`spreadsheets.readonly`，daily 原本就有的憑證與主機）產 `nav_exposure`，寫的仍是 `library/private/app/state/positions.json`。⑯ 備份本機保留 3 → 7 份。 |
| **2 canonical skill／prompt／本檔** | 本節；ARCHITECTURE §4.1（心跳改版那一段）；`config/daily_routine.json` 的 `theme_scan._doc`。 |
| **3 最窄 rule** | 不經 Codex，`.codex/rules` 維持 0 條。心跳不 import `audit/`、不碰 Neo4j（`tests/test_heartbeat.py::test_heartbeat_does_not_import_any_llm_or_network_surface`）。 |
| **4 contract test** | `tests/test_daily_task.py`：`DAILY_STEPS` 逐項相等（含 ⑱ 新 argv）；`tests/test_heartbeat_phase1.py`：快照鍵的字彙與 SSOT 相等（lead 狀態、thesis 狀態、tier、到期處置）、第一天與斷天的 diff、保留 14 天、段 1 三行的缺席分型、題材門檻兩側與橫幅、pq2 逐筆字串等於 `GO_AUTHORIZATION`、到期行加總、摘要行紅旗、NAV 三態與「槓桿」註記、⑲ 的摘要讀檔與退回。 |
| **5 端到端 smoke** | 2026-09-24 實跑 `python -m crons.heartbeat --out %TEMP%\hb.md --summary-out %TEMP%\hb_summary.txt`：五段齊全、摘要行 `Daily 2026-09-24｜球在你 0｜⚠ 健康紅燈 1`；`materialize --positions` 後 NAV 行為真實 bucket 分布。與 1.0 存的心跳逐行對照：每一條拿掉的行都有取代行（「本輪該查」是 T2 輪詢配額，輪詢 1.2a 已移出 daily，故不再印）。 |

### Sandbox impact review 結論（2026-09-24，Phase 1 Step 1.7：到期處置）

**不新增無人值守可執行面**：`DAILY_STEPS` 與各步 argv 不變，不新增主機、憑證或寫入檔案。行為變化只在兩個既有寫入步驟、
寫的都是它們本來就在寫的檔：⑨ `engine_b.cli consume-fired` 多做「追源型到期」——`expires` 已過的 watch 轉 `expired`、
parked lead 的 `trace_status` 轉終局 `watch_expired`（`library/leads/pending_leads.json`）、watch 記 `expiry_resolution`
（`library/leads/event_watches.json`）；⑩ `engine_b.todo sync` 多鑄 `watch_decision`（只有假設型等沒有自己複查週期的到期，A7；thesis／讀圖來源的列進 thesis 複查項目與節點重讀理由；CLI 先跑 thesis 反證對帳再收集；對帳讀不到 `thesis/lifecycle.json` 時整輪不動任何等待）、把 pq2 型到期指向的
編號翻回球在你（`library/leads/todo_pool.json`）、讀圖型到期與「memo 已被取代」的到期只記處置。**`watch_decision` 永不列入常規授權**
（`config/standing_authorization.json` 的 `never`），無人值守路徑不會替使用者按它的 `go`／`drop`／續等；`go` 必附指得回的研究結果，
不授權任何 authority mutation。互動路徑：`python -m engine_b.todo resolve <n> --verb pending --until <日期>`（續等）／`--verb drop`／研究後條件已被觸及：`--verb go --receipt "outcome:touched;report:<docs/reports 或 thesis 下、內文提到該 watch 的 .md>" --quote "<原文>"`。

**試跑（2026-09-24 起的常規做法）**：改到等待系統（到期、喚醒、反證登記、心跳段 2／3）時，交付前跑
`python scripts/trial_run_waiting.py [--until <日期>]`——拿真實 registry／待辦池／leads 的暫存副本（`library/private/trial_runs/waiting/`）把「今天」逐個事件日快轉，跑 ⑨⑩ 與心跳相關行，並模擬一次續等／放棄／判定觸及；真檔 byte 不變（腳本結尾檢查）。它換掉模組時鐘，**不得**放進任何無人值守步驟；輸出是試跑，不是「已生效」的證據。

### Sandbox impact review 結論（2026-09-24，Phase 1 Step 1.5：反證登記 hook）

**不新增無人值守可執行面**：`DAILY_STEPS` 不變。⑩ `engine_b.todo sync` 多做一件事——thesis 反證對帳
（`engine_b/disproof.py`），寫的是 ⑩ 本來就在寫的 `library/leads/event_watches.json`；讀 `thesis/lifecycle.json`、
現行 memo 與 sidecar（唯讀）。心跳段 2 多一行反證計數：全部本機讀取（registry、lifecycle、memo、讀圖 ledger、
harvest 設定、凍結舊店以 `mode=ro`），零網路。讀圖 `--add` 後的等待登記只在互動 session 發生。
`thesis/pending_lifecycle.py`（thesis mutation 的人工 gate contract）一個字未動。

### Sandbox impact review 結論（2026-09-24，Phase 1 Step 1.4：語意條件 watch ＋ 語意預篩）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | `DAILY_STEPS` 加三步：⑩a `-m engine_b.event_watch prescreen-prepare`（程式，連網）、⑩b 預篩提議（`claude -p`，**與 ⑦a 同一個呼叫函式、同一組 argv、白名單、能力檢查**；只回標旗 JSON）、⑩c `-m engine_b.event_watch prescreen-apply`（程式驗引文逐字後**只寫 `semantic_flag`、不改 watch 狀態**）；⑩b 後另一道保險檢查。**新增的連網只到既有主機**：`www.sec.gov`（EDGAR 主文件，`fetchers/edgar.py:fetch_filing_text`）與 `mfn.se`（公告頁；`engine_b/semantic_prescreen.py:fetch_mfn_text` 只取頁面文字）——**不含 `mb.cision.com`**（不抓 MFN 的 PDF 附件；`fetchers/mfn.py:fetch_release` 會抓，所以不用它）。**新增的寫入只到 `library/private/`**：`semantic_text/<lead_id>.txt`（＋sha256 meta，已存在就重用）、`heartbeat/prescreen_batch_<日期>.json`／`prescreen_<日期>.json`；⑩c 寫 `library/leads/event_watches.json` 的 `semantic_flag`（寫入步驟，在 daily 的鎖底下）。harvest 多寫三個 lead 頂層欄位（`source_class`／`company_id`／`form_type`，由 feed 宣告或 EDGAR／MOPS 固定值），不新增主機。 |
| **2 canonical skill／prompt／本檔** | `crons/prescreen_prompt.md`、`crons/prescreen_schema.json`（新，strict）；`config/event_watch.json` 的 `_doc` 與 `semantic_screen_daily_limit`／`prescreen_text_max_chars`／`ownership_forms_excluded`；`crons/harvest_config.json` 每個 feed 宣告 `company_id`／`source_class`；本節；ARCHITECTURE 決策表那一列。 |
| **3 最窄 rule** | 不經 Codex，`.codex/rules` 維持 0 條。預篩額度由 CLI 截斷（`semantic_screen_daily_limit` 扣當日已標旗），不寫進 prompt。 |
| **4 contract test** | `tests/test_daily_task.py`：清單相等含 ⑩a–⑩c、⑩b 與 ⑦a 同一條 LLM 路徑、以 `run_id` 配對；`tests/test_semantic_watch.py`（新）：kind × 喚醒目標、T0 矩陣（一手 8-K 命中、Form 4 即使 tier=1 不命中、secondary 不命中、X 不命中、未 triage 的 MFN 公告命中、ISO／RFC 822 回補舊文件不命中）、登記驗證、預篩名額（每日、無 fetcher 不佔名額）、只連 `mfn.se`、引文逐字、`run_id` 不符一則不寫。 |
| **5 端到端 smoke** | 回填實跑：`backfill-entities --provenance` 補 EDGAR 419、MFN 64、sivers 26、yahoo 26、MOPS 4、X 514，第二次 0（冪等）；Sivers 兩個 feed 的 lead 含 `co:sivers_semiconductors` 由 0 → 100%。真實資料上醒來的語意 watch 目前 0（1.6 才登記條件）——預篩照實印「預篩 0」，不造假資料觸發。 |

### Sandbox impact review 結論（2026-09-24，Phase 1 Step 1.3：triage 併進 daily、Codex 退出無人值守）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | 新增的無人值守能力只有一個：⑦a 以 `claude -p` 呼叫 Anthropic（**訂閱登入**，`apiKeySource == "none"`）。**LLM 手上沒有任何工具**：`--tools ""`（只剩 `--json-schema` 帶進來的 `StructuredOutput`）、`--strict-mcp-config`、`--setting-sources ""`、`disableAllHooks`、`autoMemoryEnabled:false`、`--disable-slash-commands`、`--include-hook-events`；cwd＝repo 外的空目錄（`llm.cwd`）；環境變數白名單 10 個鍵，不帶任何憑證（含 `ANTHROPIC_API_KEY`——漏進去會改走 API 計費）。規則與批次由程式組成 prompt 從 stdin 餵，LLM 不讀檔、不跑命令。**每次執行**邊讀 stream 邊檢查 init 的能力欄位（六欄缺席算不符、`memory_paths` 出現算不符、任何 `hook_started` 算不符），不符就殺行程樹、丟棄輸出、不寫結果檔。寫入由 ⑦b `engine_b.cli triage-apply` 做（同一個 `leads.triage()`；逐則驗證、收據帶 `decided_by`）。新增的寫入只在 `library/private/heartbeat/`（結果檔）與 `library/leads/pending_leads.json`（⑦b，與 CLI `triage` 同一條路徑）；`claude -p` 自己的 session 紀錄在 `~/.claude/projects/<以 llm.cwd 命名的目錄>/`（供稽核）。 |
| **2 canonical skill／prompt／本檔** | `crons/triage_prompt.md`（新）、`crons/triage_schema.json`（新）、`skills/signal-triage/SKILL.md`（判準加起訖標記，由程式逐字截取）、`skills/daily-brief/SKILL.md`（改成互動專用）、`crons/daily_brief_prompt.md` 逐字封存 `docs/archive/2026-09-24-codex-daily-brief-prompt-v1.8.md`、本節。 |
| **3 最窄 rule** | `.codex/rules/stockbot-automations.rules` **12 → 0 條**：Codex 不在任何無人值守步驟裡。⚠ 刪 prompt 不是保證；**真正的保證是 rules 0 條＋使用者停用兩個 Codex automation**。 |
| **4 contract test** | `tests/test_daily_task.py`：LLM argv 逐項相等、禁用旗標不出現、cwd＝`llm.cwd`、白名單擋得住 `ANTHROPIC_API_KEY`／`NOTIFY_*`／`X_*`／`CLAUDECODE`、能力檢查每種不符（六欄各自缺席、`memory_paths` 出現、hook 事件在 init 前後）都丟棄輸出且 init 不符時在 result 前就殺、分批任一批不符整步丟棄、同日舊結果檔先刪、`subtype: success`＋`is_error: true` 判失敗、`rate_limit` 非 allowed 才算額度問題。`tests/test_triage_apply.py`（新）。`tests/test_codex_daily_permissions.py`：prefix 數＝0、舊 12 條逐條以 execpolicy parser 驗非 allow；原本掛在 rules 上的判準（materialize 不含 serve、XBRL 只寫一個欄位、scorecard 網路上限在程式裡、重訊主機寫出來、月營收留在互動）改主詞搬到 `tests/test_daily_task.py`。 |
| **5 端到端 smoke** | `llm.executor` 改 `claude` 後以 `schtasks /Run /TN StockBotv2-Daily` 走真正的排程路徑跑一次（結果記在 plan 進度表與 Step 1.3 的八欄）。 |

### Sandbox impact review 結論（2026-09-17，Phase 2 Step 2.2：研究層移出 Daily）

五步：

1. **path＋side effect＋capability**：
   - `crons/heartbeat_task.py`（**新的無人值守入口，但不在 Codex sandbox 裡**）：由 Windows 工作排程直接執行，
     不經 Codex，所以 `.codex/rules` 對它不適用。它讀本機 authority 與 materialize 好的 state artifact，
     寫 ignored 的 `library/private/heartbeat/`（Markdown ＋ log），再以 subprocess 呼叫**既有的**
     `scripts/publish_daily_brief.py`。**無新增網路主機**（只有既有的 Discord webhook）、**無新增憑證**
     （`.env` 既有）、不寫任何 authority、不碰 `.git` 或任何 tracked 檔。
   - `crons/heartbeat.py` 本身：零網路、零 LLM，由測試在原始碼層強制
     （`test_heartbeat_does_not_import_any_llm_or_network_surface`）。
2. **canonical skill／prompt／本檔**：`crons/daily_brief_prompt.md` v1.7 → v1.8（檔頭三層分工表、
   fixed entry 列舉、步驟 5 整段停用並以 `<details>` 保留原文）；`docs/ARCHITECTURE.md` §4.1；本節與上面的心跳節。
3. **最窄 rule**：`.codex/rules` 由 20 條**減為 15** 條。移除的五條是研究層專用：
   `fetchers\edgar.py`、`fetchers\mops.py`、`engine_b.cli drain`、
   `scripts\prepare_research_action.py --action-file`、`engine_b.todo work`。
   **這一步是純收緊，沒有任何新增**——心跳不經 Codex，所以它一條 rule 都不需要。
   ⚠ fetchers 目錄現在**一支都不在列**（原本 edgar／mops 在列）。
4. **permission contract test**：`tests/test_codex_daily_permissions.py` 同 change 對齊——條數斷言 20 → 15、
   五條從「必須存在」改成「必須不在」，並**加進 `test_adjacent_privileged_commands_remain_outside_the_allowlist`
   的 parametrize，由 Codex 自己的 execpolicy parser 證明它們真的不再被允許**（不只是「rules 檔裡找不到那串字」）。
   `test_fetchers_directory_is_not_broadly_allowed` 由「只放行兩支」翻面成「一支都不在列」。
5. **smoke test**：`crons/heartbeat_task.py --dry-run` 產檔通過；**接著以 `schtasks /Run` 走真正的排程路徑
   實跑一次**——`Last Result: 0`、publisher 回 `{"status": "sent", "sent_parts": 2, "total_parts": 2}`。
   ⚠ 端到端驗收仍未完成：ROADMAP Phase 2 要的是**連續 3 天 07:00 自動發出**，那要等三天，
   不得以「手動觸發成功」冒充（L13-1：驗收條件是產出出現在下游消費者手上）。

不放寬：四個人工 gate 一個不動；心跳不寫任何 authority；研究搬到互動 session 之後**判準一字未改**
（disproof 三件套、park 的四個欄位、只有 prepared RA 才進 pq2）——**搬走的是執行者，不是規則**。

### Sandbox impact review 結論（2026-09-22，Phase 0 Step 0a.1：decision_lab 研究側停跑）

**純收緊，零新增。** 五步：

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | 沒有任何新增的 path、side effect 或 capability。移除的兩條 entry 原本各自的 surface：`-m decision_lab today`（讀 Google Sheet／Neo4j／private Decision Store，產 decision brief）與 `-m engine_b.todo reassess-stale`（同一組資源，對 `decision_review` append 新 decision）。兩者的機制都退役（ROADMAP Phase 0／G3、G12），移除後**無任何無人值守呼叫端**。 |
| **2 canonical skill／prompt／本檔** | `crons/daily_brief_prompt.md` 同 commit 移除兩個步驟、fixed entry 列舉與機械段計數器的 `reassess 結案 b` 欄；`crons/weekly_scan_prompt.md` 的 `today` 改指心跳；本節。`skills/daily-brief/SKILL.md` 等研究 skill 在 Step 0a.3 一併改。 |
| **3 最窄 rule** | `.codex/rules` 由 14 條**減為 12** 條。**沒有新增、沒有放寬任何既有 pattern。** `standing-go` 那條的 surface 同時變窄：`config/standing_authorization.json` 的 `authorized` 從兩種（`decision_review`＋`source_trace_review`）減為一種，`decision_review` 移到 `never`（不是刪掉——ITEM_TYPES 封閉性要求每種都明寫在其中一邊）。 |
| **4 permission contract test** | `tests/test_codex_daily_permissions.py` 同 commit：條數斷言 14 → 12（兩處），兩條從「必須存在」**翻面成必須不在**，且比對的是 `pattern=[...]` 內容而不是整份檔案的字串——檔頭的退役註記刻意寫出它們的名字，用字串存在與否來驗會讓「退役」與「沒退役」同形（L13）。`tests/test_standing_authorization.py` 的斷言同樣翻面：`set(authorized) == {"source_trace_review"}`，且 `advance_decision_review` 在 `standing_go` 裡一次都不得被呼叫。 |
| **5 端到端 smoke** | `python -m audit invariants --only QueueSegments` 綠且輸出不再有 `reassess_stale` 段；`python -m engine_b.cli counts` 正常；`python scripts/analyst_view_text_digest.py` 與全測試（2823 passed／1 skipped，與 Step 0.0 基準同數）未動。⚠ **未跑真正的排程路徑**：daily 由 Codex desktop 觸發，下一次是 2026-09-23 06:30——這一條要等那一輪才算驗完（L13-1：驗收是產出出現在下游消費者手上）。 |

排程收尾跑 `scripts/finalize_daily_state.py`：驗證四份本機 state、釋放自己的 writer lock、
寫收工標記。它不碰 Git、不連網，因此留在 workspace-write 且不占 unattended allowlist。
四份 state（`pending_leads.json`＋`todo_pool.json`＋`event_watches.json`＋`hypotheses.json`）
由 `.gitignore` 明確排除並納入 private backup。

**追源證據隨引用一起備份（2026-09-19）：** `engine_b_state.zip` 同時收進**被 state 指名引用、
且確實存在**的 `library/raw/` 原文。集合由 state 推導，**不是把 `library/raw/` 整目錄打包**；
缺檔、路徑穿越或 private 路徑一律 fail closed，restore 驗證會重算同一集合。
事發：`audit invariants` 實測 3 筆 `trace_attempts_ref` 有 2 筆指向已不存在的檔案——
引用推上 origin、被引用的檔案留在本機，之後就沒了。
查證：`python -m audit invariants --only Orphans`。

**斷鏈要不要重新下載補檔，取決於來源可不可變：**

| 來源 | 可否重抓 | 理由 |
|---|---|---|
| SEC EDGAR `/Archives/{cik}/{accession}/` | ✅ 可 | accession number 定址，內容不可變——重抓得到的是**同一份文件**，不是代替品 |
| arXiv 版本號、DOI、其他內容定址 | ✅ 可 | 同上 |
| 新聞頁、公司官網、法說會頁面 | ❌ 不可 | 今天抓到的是**今天的版本**。補一個 `retrieved_at` 是今天的檔案去冒充當時的追源嘗試，等於偽造 provenance（INV-6） |

可重抓時**仍須核對**還原內容與 lead 既有的 `research_outcome` 相符，再宣稱復原
（2026-09-04 復原 `mu_8_k_20260826`／`mu_4_20260825` 即以人事異動三個人名逐字核對）。
不可重抓時不要硬補——讓 audit 一直紅著，直到有人明確判定「這筆證據確實遺失」。

### Runtime invariant audit

```powershell
python -m audit invariants              # 12 個跨層 invariant check
python -m audit invariants --only Orphans,Expiry
python -m audit invariants --json       # 機器可讀（findings 不截斷）
```

唯讀，不寫任何 authority。exit code 非 0 代表有 FAIL。
報表上 **SKIPPED 不是 PASS**，而且「檢查了 0 筆」會自動從 PASS 降級成 SKIPPED——
一個看了 0 筆資料的檢查，鑑別力與恆滅的閘門一樣是零（INV-5）。
Neo4j 沒開時相關 check 顯示 `unavailable`，**不會**因此變成綠燈。

⚠ `--only PointInTime` 會**實跑一次 as-of 投影**（取「最新證據日 −60 天」當 `as_of`），
驗它沒有漏出未來的證據。所以它比其他 check 慢一點，也需要 Neo4j 開著。

### SourceDoc 定日回填（mechanical，不需 pq2）

```powershell
python scripts/backfill_source_dating.py --list          # 誰還沒定日、擋住幾條 assertion
python scripts/backfill_source_dating.py --batch loader/manifests/<file>.json --dry-run
python scripts/backfill_source_dating.py --doc-id <id> --value 2026-02-03 `
    --method url_path --basis "URL 路徑 fool.com/.../2026/02/03/"
```

判準與四道補償控制見 `AGENTS.md` 記憶層那段與 `loader/source_dating.py` 的 docstring。
**這支寫不進任何 claim、邊或判讀屬性**——那些仍走 graph admission（pq2）。
`--dry-run` 只驗不寫；已有值時要改必須 `--supersede`（舊值會留在 basis 裡）。
回填紀錄留在 `loader/manifests/sourcedoc-dating-backfill-<date>.json`（可重放）。

### 排序前段 vs 後段的等權報酬（已退役）

`scripts/rank_forward_returns.py` 已於 2026-09-23 Phase 0 Step 0b.3（`7db4e1f`）隨排序退役刪除，**沒有替代命令**。
當時的實測：期數個位數、標的高度集中在 AI 光互連，第一期幾乎全由 `SOI.PA` 一檔決定。
報酬回測不重建，理由見 ROADMAP Phase 5（2026-10-02 amendment）。
問得太早時 as-of 保險絲會拒絕該期，那是正確行為，輸出會列出被拒的期數。

### Writer lock（同機單一正式寫入者，2026-12-16 修訂）

正式寫入只在 `~/code/StockBotv2` 的主 checkout，且該處必須有實體 `.git` 目錄。其他 worktree 只改程式、跑明確指定暫存目錄的測試。不要複製私有資料、連線設定或對正式目錄做 junction。搬家必須核准新實體路徑並重驗拒絕案例。

- 同一個 Codex 對話執行 `python scripts/writer_guard.py check --minutes 30`，確認後以 `python scripts/writer_guard.py acquire --minutes 30 --purpose "本輪用途"` 重新檢查並取鎖，再讀最新資料。預檢不保留名額。續期沿用相同對話與命令，收工 `python scripts/writer_guard.py release`。跨 CLI 優先用 CODEX_THREAD_ID、CODEX_SESSION_ID，其他終端需有本輪獨有的 STOCKBOT_WRITER_SESSION。缺身分或傳遞不穩定就停止，禁止共用固定值。
- 工具內部使用 `writer_lock.hold`。已持有同輪憑據時只借用，不延長、不放鎖。正式 harvest 包括補抓要先持有外鎖。Daily 取 scheduled 鎖，在步驟間續期。只有 17_finalize 獲得本輪收尾憑據，驗證失敗仍標記 state_invalid、放自己的鎖，失去持有權不得打標或觸發 Drain。Drain 父程序另取 scheduled_drain 鎖，鎖內再核工作樹與避讓窗，子命令只借用，到收尾核帳後才放。
- 已過期、損毀、舊格式鎖皆阻擋新工作。僅在查明舊程序樹已停、核對未完成的帳與 Git 差異後，互動者再跑 check 讀取 recovery_digest。使用 `python scripts/writer_guard.py recover --expected <摘要> --confirmed-stopped --reason "核對依據"`。只允許到期或損毀且摘要未變的鎖，復原收據在鎖旁的 .recovery 目錄，接著重新取鎖、讀版、對帳。無法確認舊程序已停就不復原。不要刪鎖、憑據、互斥檔或回寫舊帳。
- 四份 registry 讀版不符要重讀並重算，不能把舊物件套上新版本。檔案與 DB 之間沒有跨庫交易。中途失敗先對照來源、重複鍵和已落地的收據，禁止盲重跑。

#### 無人值守權限檢查（本次變更）

| 項目 | 核對結果與上線條件 |
|---|---|
| 1 入口與副作用 | daily_task → harvest_leads 等子命令 → finalize_daily_state，另一路 scheduled_drain → writer_guard。增加本機互斥檔、每輪憑據、異常復原紀錄、收據中的代次與時間。報表只讀。 |
| 2 權限差異 | 不增加連網、排程、模型工具、遠端寫入或 OS 帳號。工作樹內被忽略的 .writer_lock.json.sessions 含敏感值，禁止貼出、提交或送進模型。角色和隨機憑據用於同一 Windows 使用者下防誤操作，無法防惡意本機程式。 |
| 3 最窄規則 | 既有命令白名單不擴大。只有父程序持完整憑據，Daily 收尾單獨傳遞，研究工具只收派生借用值。工作樹禁止正式寫入。手動復原不在排程路徑。 |
| 4 契約測試 | `python -B -m pytest -q tests/test_writer_sessions.py tests/test_writer_lock.py tests/test_writer_guard.py tests/test_daily_task.py tests/test_daily_state_finalizer.py tests/test_scheduled_drain.py tests/test_codex_daily_permissions.py tests/test_intake.py tests/test_research_actions.py tests/test_edge_conflicts.py`。含真程序競爭、錯持有人、舊代次、跨樹、缺欄位、拒絕續期與錯誤收尾。入圖與重建邊即使替換資料目錄也驗互動持有權。僅建立程序時可回 RunnerNotStarted，執行中無法確認退出就隔離，含逾時後找不到終止工具。 |
| 5 代表路徑驗證 | 2026-12-16 整合時，隔離目錄驗證父子交接、四份檔、子程序失聯、僅 CLI 退出與放鎖失敗。當前 Codex 對話的終端可跨 Python 行程續期，另兩個對話識別以隔離重播確認拒絕。首輪實際 Daily 與 Drain 仍須對照執行收據、鎖釋放及短版投遞。混版期間不得啟用。若環境變數被移除就停止該步，不能放寬權限解決。 |

**Routine 分工：**
- daily（Windows `StockBotv2-Daily` → `crons/daily_task.py`）＝harvest ＋ 外部雷達（只開搜尋提議、程式驗證後寫 secondary lead）＋ ETL ＋ beta monitor ＋ triage（零工具提議、程式寫入）＋ 機械段 ＋ materialize ＋ 健康審查 ＋ invariants ＋ 備份 ＋ 心跳。Daily 的模型步驟依 `config/daily_routine.json` 的 `llm.executor`，排程 Drain 另行設定。互動 session 說「daily brief」才組含 pq2 建議的長版。~~`crons/daily_brief_prompt.md`~~ 已封存
- ~~weekly~~（2026-09-24 Phase 1 Step 1.9 退役）：題材掃描改互動 skill `skills/theme-scan`（說「掃題材」），報告 `docs/reports/theme_scan_<日期>.md`；健康審查、thesis 唯讀提醒、投組風險快照由 Windows daily 接手；舊 prompt 封存於 `docs/archive/2026-09-24-weekly-scan-prompt-v1.2.md`

兩者刻意錯開，且都不替使用者寫 thesis 結論、入圖或建立 live facts。

### 自主研究迴圈（2026-08-29 建立；互動 session 內由使用者觸發）

**Trigger：** 使用者說「跑自主研究迴圈」（單輪）或「/loop 自主研究」（連續、agent 自排程、
使用者隨時打斷）。**不設 cron、不進無人值守排程**——它與 daily 共用 working tree，
必須由互動 session 承載才能遵守 single-writer 契約。

**每輪固定形狀：** 從題源挑一題 → bounded research → 留 receipt（park／prepared RA／
Engine C 提案）→ 報告本輪產出與下一題。**所有 authority mutation 照常停在 pq2**：
迴圈只堆 packet，不 apply、不 complete、不改 lifecycle、不動 registry（onboard 亦打包成
`ra_admission` 等 `go`，見 `AGENTS.md`「Onboard 也走 pq2」）。

**題源優先序（確定性，不自創）：**
1. 使用者點名的題（含 decompose 積壓題——選題永遠是使用者的）
2. `trace-backlog` 觸發條件已命中的 parked lead
3. 結構表（`query.bottleneck structure_table`）上仍是 self_reported 的邊（→ 客戶端印證）；跨檔排序已於 2026-09-23 退役（G1）
4. L8 不足公司的第三 origin 狩獵（`_check_source_diversity` < 3 者）
5. `coverage_gaps` 的 🔴 未知供應層
6. 缺五軸 assessment 的 cohort（如 `research_assessment_missing` 者）
7. `single_origin_report` 單源 claim 補強

> ⚠ 2026-09-16：D12 落地後研究只在互動 session 跑，本節就是**唯一**研究路徑（daily 的 drain 歸零）。
> D8「補三格」（已在圖裡的邊緣公司的可替代性／外部印證／瓶頸業務占營收比例）依決定紀錄 §8 排到題源最前——
> 落地隨 ROADMAP Phase 1，落地前題源順序照上表。

**紅線：** ①daily 的寫入窗（台北 05:15–06:45；`python scripts/writer_guard.py check`）內不動 working tree，
排程結束後先讀 `git status --short` 再續跑；②每輪必留 receipt，違反 = 該輪視為未發生。

**節奏（2026-08-30 使用者定案：做到底、gate 事後批次審）：** 迴圈**不因 gate 而閒置**——
撞到 authority gate 就鑄號堆進待審清單、立刻切下一題，直到題源枯竭或額度考量才停；
每輪收尾的建議摘要必須**彙總所有累積未審編號**成單一批次指令，供使用者一次事後審。
先前「積壓 ≥10 暫停產 packet」紅線由此取代。四個 authority gate 本身不放寬——
堆著等審不等於先斬後奏。

**成績單（L14——迴圈的存在必須讓這些數字動）：** prepared RA 數、L8 達 3/3 的公司數、
`substitutability` 覆蓋率（`query.bottleneck` caveat 行）、🔴 未知層帶供應商邊數、
單源 claim 數。連續多輪零產出＝題源枯竭，停迴圈並回報，不空轉。

---

## 常用指令

### 委派唯讀 subagent（已無專用入口）

⚠ **`luna-reviewer` skill 與 `.codex/agents/luna-operator.toml` 已於 2026-09-04 退役**
（實測：2026-08-01 上線、只用過 2 次、之後 34 天／744 個 commit 零使用）。
要用便宜模型做唯讀盤點時，**直接用 harness 原生的 subagent**：Claude Code 的 `Agent`
工具可指定 `model`（`haiku`／`sonnet`…）與唯讀的 `Explore` 型別；Codex 側用它自己的
custom-agent 機制。**不要再包一層 skill** ——那層才是當初重造的輪子。

授權邊界不因此改變（`AGENTS.md`「協作與邊界」）：回傳只是 review packet 不是 authority，
主代理是唯一 writer，所有人工 gate 照舊。

### 待辦池（統一 pq2）
```powershell
& '.venv\Scripts\python.exe' -m engine_b.todo sync          # 同步後列出（＝「待辦事項統整」）
& '.venv\Scripts\python.exe' -m engine_b.todo resolve <n> --verb go|drop|pending [--reason ...] [--receipt ...]
& '.venv\Scripts\python.exe' -m engine_b.todo resolve <n> --verb pending --until 2026-08-27 --trigger "Q2 財報"
& '.venv\Scripts\python.exe' -m engine_b.todo add "<標題>" [--hint ...] [--company-id co:x]   # 手動項；帶 company_id（名冊驗證）再 pending，每檔閉環才認得是使用者 defer（2026-10-05）
& '.venv\Scripts\python.exe' -m engine_b.todo dispatch <n> --doc <檔案或網址>  # 向你要文件：提供文件才算 go（2026-10-07；沒附文件拒收；私人文件放 library/private/inbox/）→ pq1 讀完交報告
& '.venv\Scripts\python.exe' -m engine_b.todo work <n> --to researching|completed|parked --receipt ...
& '.venv\Scripts\python.exe' -m engine_b.todo complete-ra <n> --digest <sha256> [--company-id ...]
& '.venv\Scripts\python.exe' -m engine_b.todo complete-observation <n>       # Engine C 人工觀測寫入
& '.venv\Scripts\python.exe' -m engine_b.todo complete-thesis-mutation <n>   # thesis lifecycle 變更
& '.venv\Scripts\python.exe' -m engine_b.todo standing-go [--run]         # 佇列段 2b：常規授權類別（config/standing_authorization.json）直接下使用者本來會下的 go；2026-10-07 起 authorized 是空的（向你要文件移到 never），段 2b 照跑、0 候選
```

`pending` 帶 `--until`／`--trigger` 會歸入「等事件」區，觸發前不佔決策注意力。⚠ **2026-09-26 起 `--trigger` 必須同時帶 `--until <日期>` 或 `--watch <ew_id>`**（那筆 watch 的 `wake_pq2` 必須是這個編號、仍在等）——只有散文 trigger 的等待沒有到期（INV-2），CLI 拒收並印兩種正確寫法；既有項目不回溯改寫。分類判準見 `config/decision_blockers.json` 的 `resolution_mode`。

### Private authority 備份（本機＋Google Drive 異地）

```powershell
python scripts/backup_private.py run             # 完整備份：SQLite＋Neo4j＋private files＋Engine B state＋Drive（daily ⑯）
python scripts/backup_private.py run --no-drive  # 只做本機備份
python scripts/backup_private.py verify-restore  # restore 到暫存＋checksum／integrity 驗證（daily ⑯b）
python scripts/backup_private.py upload          # auth 修好後補上傳最新一份本機備份
python scripts/backup_private.py status          # 印出 last_backup.json
python scripts/backup_private.py auth            # 一次性 OAuth 瀏覽器授權（換 client 或 token 失效時重跑）
```

- **備份對象**是「今天重新取一次拿不回來」的 authority（L10 判準）：Decision Store、Engine C
  authority（`runtime_pointer.json` 指向）、Neo4j 全圖，以及四份 Engine B 本機 state。
  其餘 private 檔案進 `files.zip`；Engine B state 與其指名的 raw provenance 進
  `engine_b_state.zip`。排除 `models/`（可重下載）、`lead_media/`、`gdrive_oauth/`（金鑰不出境）。
- **本機**留 `library/private/backups/`（rotation 7 份，manifest 全 checksum）；**Drive**
  留 `StockBotv2-backups` 資料夾（rotation 8 份，超出移垃圾桶 30 天可救）。
- **無人值守（2026-10-06 起）：daily ⑯ 跑 `run`（含 Drive）、⑯b 跑 `verify-restore`。** 在那之前 ⑯ 一直是
  `run --no-drive`（Phase 1 Step 1.2a 怕 Testing 模式 token 7 天過期而不自動上傳，待決 #5 之後沒人再決定），
  結果 09-10 之後沒有任何一份上 Drive、心跳天天印 `Drive skipped` 卻不亮；10-06 實測 09-10 的 refresh token
  仍可用——consent screen 早已不是 Testing。
- **Drive 憑證是 OAuth user credentials**：`library/private/gdrive_oauth/client_secret.json`
  （Cloud Console `my-project-stockbot` 的 Desktop client）＋`token.json`（`auth` 產生）。
  ⚠ **service account 走不通，不要再試**——2026-08-29 實測 `files.create` 回 403
  「Service Accounts do not have storage quota」，兩條官方出路都要 Workspace。
- ⚠ **consent screen 停在 Testing 模式時 refresh token 7 天過期**；過期不會安靜壞掉：⑯ exit 3（本機那份照留）、
  心跳段 1 備份行亮 `auth_expired`，重跑 `auth` 再 `upload` 補傳。發布 Production 後 token 長效。
- **心跳段 1 的備份行三格**（2026-10-06）：最後備份 N 天前（超過 7 天亮）｜Drive（不是 `uploaded` 就亮，附最後一次
  **成功**上傳幾天前——`drive_last_uploaded` 跨 run 保留）｜還原驗證（**這一份**沒驗過就亮，附最後一次驗是幾天前）。
  從未備份、狀態檔讀不懂也亮。三格的判定只有一份（`crons/heartbeat.py::_backup_problems`），Discord 摘要行用同一份。
  「之後變動未備份 N 檔」只印不亮（daily 自己的執行紀錄在備份之後才寫，平常就不是 0）。
  ⚠ 2026-10-06 之前只有「超過 7 天」會亮：會亮 Drive 與還原驗證的舊 renderer（`briefing/render.py`）早已沒有呼叫端，
  本節原本描述的是它——同一個狀態兩份渲染、規則不同（L16），舊的已刪。

> ⚠ **`decision_review` 的 `go`（全函數：dispatch／reassess／assessment-gap）已於 2026-09-23（Phase 0 Step 0b.4） 隨 decision_lab 研究側退役**：
> `decision_review`／`sheet_only_holding` 是 legacy 型，`go` 一律被拒，歷史項目只能 drop。原文（含三條內部路徑與 `--intent` 註記）
> 逐字封存於 [`archive/2026-09-23-phase0-retired-sections.md`](archive/2026-09-23-phase0-retired-sections.md)。

### Leads
```powershell
& '.venv\Scripts\python.exe' crons\harvest_leads.py                 # 零 token；--dry-run 只印不寫
& '.venv\Scripts\python.exe' -m engine_b.cli consume-fired [--dry-run]  # 佇列段 1：fired 的追源 watch 排回 pq1（機械、零 token；drain 之前先跑）
& '.venv\Scripts\python.exe' -m engine_b.cli drain --limit 12       # pq1 依 priority 的下一批（首行印段 0–1 計數器）
& '.venv\Scripts\python.exe' -m engine_b.cli triage <lead_id> --go --tier N --reason ... --content-type <type> --decision-impact <impact> [--payment-direction <direction>] [--classified-by interactive:graph_walk|interactive:directed]
#   --classified-by：互動 session 自己鑄、自己 triage 的 lead——走圖命中起的用 interactive:graph_walk，使用者點名或 plan 指定題目起的用 interactive:directed（不是走圖產出，量測要分得出來）
& '.venv\Scripts\python.exe' -m engine_b.cli triage <lead_id> --no-go --tier N --reason ...
& '.venv\Scripts\python.exe' -m engine_b.cli classification-health # active 缺分類回 exit 2
& '.venv\Scripts\python.exe' -m engine_b.cli advance <lead_id> <status> [--ref k=v]
& '.venv\Scripts\python.exe' -m engine_b.cli trace-backlog          # parked 追源未果與 trigger
& '.venv\Scripts\python.exe' -m engine_b.cli related <lead_id>      # 共用具名標的的其他 lead
& '.venv\Scripts\python.exe' -m engine_b.cli find "<字>" ["<字>"…]    # 關鍵字查詢（唯讀；每個字都出現才算、不分大小寫、新的在前；0 則不等於庫裡沒有這件事）
& '.venv\Scripts\python.exe' -m engine_b.cli harvest-health         # 各來源最新未恢復失敗
& '.venv\Scripts\python.exe' -m engine_b.cli onboard-candidates --min-leads 3
& '.venv\Scripts\python.exe' -m engine_b.cli decompose-propose --system "<一台實體>" --anchor <tech:x> --why "<為什麼是新錨>" [--lead <id>] [--dry-run]   # 新需求錨才鑄 pq2；drop 過不重生；open ≤2
```

Leads authority 是本機、Git ignored 且納入 private backup 的
`library/leads/pending_leads.json`；狀態機與 API 見 `engine_b/leads.py`。
PASS 的 `content_type`／`decision_impact`／`payment_direction` 只認
`config/lead_classification.json`。classification 與 triage 在同一次 atomic save 落盤；
trace requeue 沿用最近合法 receipt。`classification-health` 只檢查 active
`triaged_go`／`researching`／`action_prepared`；缺漏項會在 `drain` 顯示
`withheld_unclassified_lead` 且不參與排序，但不改 evidence tier、graph admission 或任何人工 gate。

`drain` 每輪上限的唯一權威是 `config/daily_routine.json` 的 `pq1.drain_limit_per_run`
（`engine_b/routine_config.py` 是唯一 loader）。**文件裡出現的任何 slot 數字都是當時快照**，
查證：`python -c "import json;print(json.load(open('config/daily_routine.json'))['pq1']['drain_limit_per_run'])"`。

`trace_status` 是封閉字彙，唯一權威是 `config/lead_trace_status.json`；
`annotate`／`advance` 拒絕未登記值與已淘汰同義詞。**`terminal=true` 的值會離開
`trace-backlog`**，所以寫錯不是命名問題而是行為問題——已完成的 lead 會永遠掛著，
或真的在等的 lead 會消失。

`onboard-candidates` 列出**已通過 triage 的 lead 中點名、但 registry 沒有的標的**，
補上 pq2 六個 collector 都不負責的缺口（已有 cohort 但缺 ticker 的走
Engine D 的 identity_registration_pending——已於 2026-09-23（Phase 0 Step 0b.4） 隨研究側退役，完全沒登記的先前無任何浮現路徑）。
cashtag 由 `entities.py` 確定性抽取；公司名寫成純文字時 regex 抓不到，
由研究者在 `onboard_candidate_names` 標註（L15：語意由 LLM 解析，registry 判權限）。
**它只回答「誰一直出現卻不在圖裡」，不回答該不該 onboard**——後者仍走
`skills/company-onboard` 並由使用者決定。

**名冊候選分層與批次登記（2026-10-08，使用者選 A 半自動；ROADMAP 同名列）：** 人打字串先剝交易所前綴、去後綴唯一對應、
比名冊名字——對得到的其實已登記，不再算未登記（`--show-resolved` 連它們一起列）；每列附代號建議。登記一批：

```powershell
& '.venv\Scripts\python.exe' -m engine_b.cli onboard-candidates --tier [代號…]          # 系統口徑判邊緣（連 yfinance；不給＝全部候選）
& '.venv\Scripts\python.exe' -m engine_b.cli onboard-candidates --mark-supply 代號… --note "<哪則 lead、供什麼給誰>"
& '.venv\Scripts\python.exe' -m engine_b.cli onboard-candidates --draft 代號… --why "<這一批為什麼>" --out batch.json
& '.venv\Scripts\python.exe' -m engine_b.todo add-registry-batch --spec batch.json        # 人補名字別名後鑄號（凍結 spec＋digest）
& '.venv\Scripts\python.exe' -m engine_b.todo complete-registry-batch <n>                 # 使用者 go 之後：整批重新驗證、寫名冊、重算
& '.venv\Scripts\python.exe' -m engine_b.cli registry-rescan                               # 名冊從別的路徑變了（入圖包隨包 staged、手改）之後
```

分層表是私有 state（`library/private/registry/onboard_tiers.json`），只決定起草誰；**寫名冊只有 `complete-registry-batch` 一條路**，
代號別名會進資本歸屬的代號解析（`company_id_for_ticker`）。心跳那一行印分格與「名冊變動後未重算的 lead」（應恆為 0）。

### Engine D（舊 Decision Store，frozen 2026-09-22）
```powershell
& '.venv\Scripts\python.exe' -m decision_lab status              # 表筆數、schema 版本、檔案 sha256（唯讀，mode=ro）
& '.venv\Scripts\python.exe' -m decision_lab history --decisions # 歷史 live 選擇／成交回報與各 cohort 最後一筆 decision（唯讀）
```

研究側命令（evaluate-signal／reassess／today／card／references／record-choice／record-fill）已於 2026-09-23（Phase 0 Step 0b.4） 退役，
舊店只剩上面兩個唯讀窗；成交紀錄與資本硬擋見「記錄成交」；遠端的 `get_decision_brief` 工具同批退役。原命令段封存於 archive。

### Alpha Card（canonical read model，2026-09-05）

```powershell
& '.venv\Scripts\python.exe' -m briefing alpha-card COHR                      # 完整卡（Markdown）
& '.venv\Scripts\python.exe' -m briefing alpha-card COHR --format json -o card.json
& '.venv\Scripts\python.exe' -m briefing alpha-card COHR --no-causal          # 略過路徑／結構事件（較快）
& '.venv\Scripts\python.exe' -m briefing alpha-card COHR --as-of 2026-06-30   # as-of 視角（Engine A 投影＋Engine C 時序）
```

純讀：不 freeze context、不建 decision、不寫任何 authority。session 判斷檔預設找
`library/private/alpha/judgments/<TICKER>.json`（也接受舊的 `<ticker>_judgment.json`）；
判斷是對舊 context 做的時仍呈現但整段標 **stale**，`--strict-judgment` 改成視為無判斷。
（`decision_lab today` 的「Alpha Card 摘要」區已於 2026-09-23（Phase 0 Step 0b.4） 隨研究側退役；APP 個股頁與 `analyst-view` 消費同一份 view。）
架構與 authority map 見 `docs/ARCHITECTURE.md` §6.1。**互動專用，不進 unattended rule。**

### Analyst View（消費端投影，2026-09-07 Step 3.5）

**要「看懂一檔股票」時用這個，不是 `alpha-card`。** `alpha-card` 依資料結構排列（18 個 section），
Analyst View 依**消費者問句**排列：現在多少錢（只有現價）→ 短評 → 論證（鏈／時間表／風險）→ 研究（反證與檢核點）→ 歸零旗標 → 稽核區。
（2026-09-23（Phase 0 Step 0b.4）：原本的頭條尺「現價 → future target → 隱含報酬」與預測／差異／entry threshold 各段隨估值鏈退役。）

```powershell
& '.venv\Scripts\python.exe' -m briefing analyst-view COHR                  # 完整判讀畫面（Markdown）
& '.venv\Scripts\python.exe' -m briefing analyst-view COHR --format json -o analyst.json   # 預先 materialize 給 APP 讀
& '.venv\Scripts\python.exe' -m briefing analyst-view COHR --as-of 2026-09-06              # 歷史視角（PIT）
& '.venv\Scripts\python.exe' -m briefing analyst-view COHR --sandbox-hurdle 0.15           # 非持久驗算 optional entry（不寫 ledger）
```

**純投影：** 它消費 `alpha-card` 的同一份 `AlphaInvestmentView`，**一個數字都不重算**
（每一行都是 read model 裡同一個 `Datum` 物件的參照），不寫任何 authority、不呼叫 LLM。
`--format json` 的輸出完全 JSON-able 且保留 `null`，可預先產生給未來 APP 點擊直接讀。

**讀 readiness：** `ready`／`ready_with_flags`／`blocked` **只看核心各段**（`CORE_PANELS`，2026-09-30 起含讀圖）；
optional 的 entry 缺席只會出現在 `optional_unavailable`，**不會**讓 readiness 變差
（產品決策見 `docs/archive/roadmap-pre-alpha-edge.md`「主流程的終點是 Implied Return」；2026-09-16 起該終點排定由
多年反向橋取代，見 `docs/ROADMAP.md` Phase 7，落地前照舊）。
架構見 `docs/ARCHITECTURE.md` §6.7。**互動專用，不進 unattended rule。**

### Sandbox impact review 結論（2026-09-09，研究閉環 P5：Daily 吃機械段）——已封存
三支命令中 `engine_b.todo reassess-stale` 已於 2026-09-22（Step 0a.1）退役；`standing-go` 自 2026-09-23（Phase 0 Step 0b.4） 起不再開 Decision Store
（只對 `source_trace_review` 派回 pq1）；`consume-fired` 不變。原 review 表逐字封存於 archive；rules 條數的現況由
`tests/test_codex_daily_permissions.py` 斷言。

### Sandbox impact review 結論（2026-09-08，APP materialize 納入 Daily 收尾）

| 入口 | side effect | OS／network capability | 判定 |
|---|---|---|---|
| `python -m webapp materialize --tracked --structure-table --beta --coverage --watches --positions` | 寫 **ignored derived cache**（`library/private/app/{analyst_view,state}/*.json`，atomic）。**不寫任何 authority**：不入圖、不寫 Engine C、不建 decision、不 append 風險快照、不碰 `.git` 或任何 tracked 檔 | Neo4j bolt（本機）＋Engine C SQLite＋private ledger（唯讀）＋Google Sheet `spreadsheets.readonly`＋yfinance FX——**與既有 fixed entry `daily_beta_snapshot.py`／`decision_lab today` 完全同一組**，無新增網路主機或憑證 | **納入 Daily 收尾**（第十七個 fixed entry）。ticker 清單由 `engine_b.routine_config` 導出，與 pq1 drain 同一權威，不手寫 |
| `python -m webapp materialize --structure-readings`（2026-09-17 Q5 新增的旗標，**不是新入口**） | 同上：只寫 `library/private/app/state/structure_readings.json`。**唯讀** append-only 讀圖 ledger 與圖，不寫 ledger、不重新推理、不排 pq1 | Neo4j bolt（本機）＋ private ledger（唯讀）——**既有 prefix `-m webapp materialize` 已涵蓋，fixed entry 數量不變**（查證：`pytest tests/test_codex_daily_permissions.py`） | **納入 Daily 收尾**同一行指令。重新推理不在這裡：那是研究，只在互動 session（D12） |
| `python -m webapp serve` | **綁定本機 port**（listener surface） | 新增 listener；外部認證邊界在 Cloudflare Access 而非程式本身 | **仍不在 rule 內**。它由開機自啟的 `stockbotv2-graph-services.vbs` 長駐，排程不啟動它。放行整個 `-m webapp` 會把它一併帶進去 |
| `python -m webapp status｜verify` | 唯讀 | 無 | **互動專用**，不在 rule 內（prefix 只到 `materialize`） |

**為什麼 fail-soft：** materialize 失敗只記入健康段、不中止 Daily——artifact 是 derived cache，舊的那份仍在，且 APP 會自己顯示 stale。這與 harvest 失敗必須中止整輪**刻意不同**：harvest 持有 writer lock 且會寫共用檔，跳過它續跑會讓兩個 writer 撞上；materialize 不碰任何共用檔，失敗的代價只是「畫面舊了一天」，而那是看得見的。

查證：
```powershell
Select-String -Path .codex\rules\stockbot-automations.rules -Pattern 'webapp'   # 只該有 materialize，不該有 serve
& '.venv\Scripts\python.exe' -m webapp status                                    # artifact 年齡應 < 1 天
```

### Web App／API（2026-09-07 Step 5）

**兩種 materialize 宇宙（2026-09-09 P4）：** `--tracked`＝pq1 的導出權威（thesis lifecycle＋cohort＋主題核心，
與 drain 同一份）；`--registry-listed`＝registry 裡所有有 research_ticker 的公司（上市 73 家）。後者**只給
materialize 用**，不動 `discover_tracked_tickers`——那會連帶擴大 EDGAR harvest 並稀釋 priority 加分。

```powershell
& '.venv\Scripts\python.exe' -m webapp materialize --registry-listed      # 全部上市公司的單檔判讀（多數 blocked，那是起點）
& '.venv\Scripts\python.exe' -m webapp status | Select-String "ready"     # 到終局的檔數看這裡
```

**日常要看一檔股票，開瀏覽器比開終端機快。** APP 讀的是**已經算好**的判讀——
`LLM changes cognition; APP reads cognition`。

```powershell
# 1) materialize：**唯一**會跑模型、連 Neo4j／Engine C、讀 private ledger 的一步（約 4.2 秒／檔）
& '.venv\Scripts\python.exe' -m webapp materialize COHR LYC.AX 6324.T IQE.L
& '.venv\Scripts\python.exe' -m webapp materialize            # 不給 ticker ＝ 重跑目錄裡已有的每一檔
& '.venv\Scripts\python.exe' -m webapp materialize COHR --as-of 2026-09-05   # PIT 視角
& '.venv\Scripts\python.exe' -m webapp materialize --structure-table         # 結構表（state artifact；照抄 structure_table，不排序、不設門檻，2026-09-23）
& '.venv\Scripts\python.exe' -m webapp materialize --structure-table --as-of 2026-09-05   # as-of 視角的結構表；被排除的 assertion 計數帶在 artifact 內
& '.venv\Scripts\python.exe' -m webapp materialize --beta                    # 資產配置（state artifact；daily_beta_snapshot --no-refresh --no-record-risk 照抄，2026-09-08）
& '.venv\Scripts\python.exe' -m webapp materialize --graph-walk              # 走圖九型（唯讀照抄；2026-09-26 取代 --coverage；--watches 已於 2026-12-06 Phase 9A 退役，不動 event_watches.json）
& '.venv\Scripts\python.exe' -m query.graph_walk                            # 走圖：九型問句各自「命中／母體」（零 LLM、不排序、不加總）；第 9 型逐對印兩端逐字與 registry note
#   （重複節點與覆蓋缺口原本各有一支 CLI，2026-09-29 Phase 3 Step 3.1c 退役——跑它們會 exit 2 並指回走圖）
& '.venv\Scripts\python.exe' -m webapp materialize --candidates              # 候選狀態板（2026-09-29 Phase 3 Step 3.6；不寫 authority：敘事 ledger、讀圖對圖、watch、Engine C、Sheet readonly、FX）
& '.venv\Scripts\python.exe' -m webapp materialize --layer-notes             # 層說明閱讀頁（2026-10-07 個股頁 plan S4b；唯讀：ledger、watch、raw 檔頭與抽取檔、圖的邊）
& '.venv\Scripts\python.exe' -m webapp materialize --tracked --active-pages --prune-inactive --structure-table --beta --graph-walk --positions --structure-readings --candidates --layer-notes   # Daily ⑬ 的完整一輪（crons/daily_task.py 是唯一權威）

# 2) serve：純讀。**不重建任何東西**
& '.venv\Scripts\python.exe' -m webapp serve                  # http://127.0.0.1:8790/

# 3) 現況與健檢
& '.venv\Scripts\python.exe' -m webapp status                 # 每份 artifact 的新鮮度／readiness／blocker kind
& '.venv\Scripts\python.exe' -m webapp verify                 # 重新驗 schema／digest／必要欄位（fail closed）
```

**判讀舊了怎麼辦：** artifact 超過 24 小時會標 `stale`（`STOCKBOT_APP_MAX_AGE_HOURS` 可調）。
**stale 不會自己重建**——那是刻意的：request path 一旦能重建，它就有能力改變系統對一家公司的認知。
要更新就重跑 `materialize`（排序同理：`--ranking`；資產配置：`--beta`——它讀 daily ETL 已存的行情，所以先跑完 daily 再 materialize 才是最新）。

**blocked 怎麼讀：** 畫面會逐條寫「卡在哪一層 ＋ 為什麼」，而「為什麼」是封閉字彙不是散文：
`還沒寫`（去研究）／`刻意不主張`（**這已經是答案，不用動作**）／`方法不適用`（補資料解不掉）／
`上游缺料`（要補的是上游）。紫色徽章 ＝ settled ＝ 不必去補。

**遠端存取：** 重用既有 Cloudflare Tunnel ＋ Cloudflare Access，程序與**尚未完成的人工步驟**見
[`deploy/cloudflare/README.md`](../deploy/cloudflare/README.md)。APP 預設只綁 `127.0.0.1`，
**沒有自己的帳號密碼系統**；要綁其他介面必須明示 `STOCKBOT_APP_ALLOW_PUBLIC_BIND=1`，否則拒絕啟動。

**Abstention ledger（「刻意不主張」）：**

```powershell
& '.venv\Scripts\python.exe' -m alpha abstention 6324.T                       # 列出
& '.venv\Scripts\python.exe' -m alpha abstention 6324.T --add spec.json       # append（reason 與 revisit_when 必填）
& '.venv\Scripts\python.exe' -m alpha abstention 6324.T --retract ab_xxxx     # append 一筆撤回
```

**三層各有自己的 subject**（封閉字彙，寫錯直接拒收）：`valuation/forward_earnings_multiple.target_pe`、
`research/axis.catalyst`、**`bet/variant.overlay`**（2026-09-17 Q2 新增：「目前沒有可辯護的賭注」）。
⚠ **不得互相頂替**：估值層那筆說的是「本益比法沒有可校準的對象」，虧損年照樣可以寫
「如果 X 為真它值 Y」——把它讀成賭注層的 abstention，等於把待辦冒充成答案。
（籃子頁與心跳第 4 段的「賭注帳」已於 2026-09-22／23 退役；`bet/variant.overlay` 這本 ledger 的資料留著，L10。）

```jsonc
// spec.json 範例（賭注層；reason ≥ 20 字、revisit_when ≥ 10 字，型別層強制）
{"company_id": "co:iqe", "ticker": "IQE.L", "layer": "bet", "subject": "variant.overlay",
 "reason": "……為什麼今天寫不出可辯護的賭注……", "revisit_when": "……什麼證據出現才會重看……"}
```

⚠ 它**不會產生任何數字**——宣告之後 fair value 仍然缺席、readiness 仍然 blocked，改變的只有
「為什麼缺席」。`Abstention` 在型別層不可能長出可裝數值的欄位。
架構見 `docs/ARCHITECTURE.md` §6.8／§6.9。**互動專用，不進 unattended rule。**


**結構讀圖（Structure Reading，2026-09-17 Q5）：「四條邊一起讀才讀得出來」的 append-only 紀錄。**

```powershell
& '.venv\Scripts\python.exe' -m query.structure tech:cw_dfb_laser          # 五個角度一次查出（零 LLM、零判斷）
& '.venv\Scripts\python.exe' -m query.structure prod:supernova --unit socket --quotes   # 插槽視角（只用在 prod:*）：多印「誰的產品」「客戶端原文」兩段，不進 digest
& '.venv\Scripts\python.exe' -m alpha structure-reading tech:cw_dfb_laser  # 列出讀圖紀錄
& '.venv\Scripts\python.exe' -m alpha structure-reading tech:cw_dfb_laser --check   # 跟現在的圖比一次並分級（唯讀）
& '.venv\Scripts\python.exe' -m alpha structure-reading tech:cw_dfb_laser --add spec.json
& '.venv\Scripts\python.exe' -m webapp materialize --structure-readings   # 算 staleness，心跳第 2 段才看得到
# 層說明（2026-10-07 個股頁 plan S4a；一個薄層一份、同層每頁共用；寫 registry 前先取 writer lock）
& '.venv\Scripts\python.exe' -m alpha layer-note mat:inp_epiwafer                    # 列出（標出現行那一份）
& '.venv\Scripts\python.exe' -m alpha layer-note mat:inp_epiwafer --add spec.json    # 出處核對＋每條主張登記語意 watch（layer_note:<id>#<n>）
& '.venv\Scripts\python.exe' -m alpha layer-note mat:inp_epiwafer --register-watches # append 之後登記失敗時冪等補登
# 層代表公司宣告（2026-10-09 個股頁 S3c；用誰的營收代表這一層的成長；不入圖、同一家同口徑只能代表一層）
& '.venv\Scripts\python.exe' -m alpha layer-reps mat:inp_epiwafer                    # 列出（標出現行那一份）
& '.venv\Scripts\python.exe' -m alpha layer-reps mat:inp_epiwafer --add spec.json    # spec：expires、reread_reason、representatives[]（company_id、scope、segment、why、citations）；換版帶 supersedes_id
#   寫完要在個股頁 B2「路徑上各層」看到：python -m webapp materialize（全部頁；各層一輪只算一次）
# 首頁介紹（2026-10-28 首頁 compact；短名＋一句做什麼 ≤14 字，只寫做什麼、不寫判斷與數字；一個檔、只 append、不 gate 任何東西）
& '.venv\Scripts\python.exe' -m alpha taglines                                        # 每家現行那一筆
& '.venv\Scripts\python.exe' -m alpha taglines --add spec.json                        # spec：[{ticker, short_name, text}]；名冊、字數、禁字核對，一筆不過整批拒收
#   寫完要在首頁卡片看到：python -m webapp materialize（點名那幾檔也行）；沒寫的卡片印押的層的中文名（config/node_labels_zh.json），再沒有就印「還沒寫介紹」
#   新敘事寫完順手寫一句（研究 session 的收尾，和敘事同一輪）
# 閱讀頁（2026-10-07 個股頁 plan S4b；APP #/layer/<節點>，清單在「圖」#/graph 的層卡片上（2026-10-28）；daily ⑬ 每天重建）——寫完層說明想馬上在 APP 讀到：
& '.venv\Scripts\python.exe' -m webapp materialize --layer-notes                         # 只重建閱讀頁（全文、出處的文件自宣告、主張狀態、哪幾頁連過來）
& '.venv\Scripts\python.exe' -m webapp materialize COHR LITE --layer-notes               # 連個股頁「坐的層」的連結一起更新（只重跑點名的那幾檔）
# 技術示意圖（2026-10-08 個股頁 plan S5b 第二段；私有、住 library/private/research_notes/diagrams/；APP 個股頁 B4 與閱讀頁）
#   寫 <id>.json（title／caption／nodes_shown／sources 必填，layout.steps 是由上往下的方框與箭頭；「圖上：…」先跑走圖或 query.structure 查供貨邊；
#   每一格寫 nodes＝畫的是圖上哪幾個節點——一個節點只畫在一格、全部格的聯集＝nodes_shown，個股頁據此標「這檔在這裡」）
& '.venv\Scripts\python.exe' scripts\draw_diagram.py optics_ai_link_inp    # 照 layout 畫 SVG、把位置表寫回 <id>.json（綁 SVG）、接著量測並寫 <id>.check.json；不合格 exit 1
& '.venv\Scripts\python.exe' scripts\check_diagrams.py                     # 手寫 SVG 後量（不給 id 量全部）；字疊字、出框、壓框線三項 0 才嵌（畫圖器畫的圖別手改——位置表綁 SVG，改了就重跑 draw_diagram）
& '.venv\Scripts\python.exe' -m webapp materialize --layer-notes           # 嵌進閱讀頁；個股頁 B4 跟著下一次 materialize（或點名那幾檔）
#   沒量過、圖改過沒重量、量測沒過 → 不嵌，理由印在 layer_notes artifact 的 diagram_rejections（需要本機 Edge；量不到就是量不到，不是 0）
```

```jsonc
// spec.json（v3，2026-09-25：unit／kind／reading／expires 必填；**快照不得夾帶**，由命令現跑 query.structure 產生）
{"unit": "layer",                       // layer＝一層（tech／mat）；socket＝客戶產品裡的一格（只能是 prod:*）
 "kind": "volume", "reading": "……為什麼讀成量的賭注而不是護城河賭注……",
 "expires": "2026-12-16", "tickers": ["COHR", "LITE"],
 // moat／volume 必須兩半各至少一段：quote 要是那條邊出自 source_id 的逐字（先跑 query.structure <node> --quotes 挑）
 "citations": [
   {"angle": "demand_side", "edge": ["tech:cpo", "depends_on", "tech:cw_dfb_laser"], "quote": "……≥20 字逐字……", "source_id": "<doc_id>"},
   {"angle": "supply_side", "edge": ["co:coherent", "supplies_to", "tech:cw_dfb_laser"], "quote": "……", "source_id": "<doc_id>",
    "independent": false}               // 插槽的 moat 需至少一段供給側 independent=true（來源不是供應商自己、且解析得到）
 ],
 "disproof": [{"condition": "……", "entities": ["co:…"], "check_frequency": "每季", "action_48h": "……",
               "source": "self"}]       // self＝本份寫下；沿用舊讀圖的寫它的 sr_*
}
```

⚠ **引用由命令對同一次查詢的圖上逐字核對**：邊不在這次快照的那個角度、片段不是那條邊出自 `source_id` 的逐字、
`independent` 的來源是供應商自己或解析不到、反證的 `sr_*` 不在同節點 ledger——任何一條不過就整筆拒收並逐條說明。
判不出 A／B 的寫 `undecided`（不強制引用），在 `reading` 寫清楚缺哪一格。

⚠ **存輸入，不存結論**：紀錄的主體是「當時那五條查詢回什麼」，判讀只是附帶——
只有結果集比對得出「多了一條我當初沒讀到的邊」。`kind` 由寫的人宣告，**不由程式從 angles 推**
（A/B 判準表刻意還沒機械化：先產出幾十份、看它準不準，INV-5）。

⚠ **分級不是 binary**：供給側增減／sub 變動＝`high`（進走圖第 4 型 `reading_stale`、佇列段 `graph_holes`；2026-09-26 前是段 `stale_structure_readings`）；
只有 evidence 變＝`low`（記錄，不進佇列）；**`documents` 計數根本到不了這一層**（`EdgeView.key()` 不含它）
——binary 的 stale 會恆亮，而恆亮＝零鑑別力（L14-4）。

⚠ 供給側多一家／反向路徑變動**同時是既有 disproof 的觸發**（量的賭注賭的正是「產能一時補不上」）。
系統只標記；**thesis 要不要改由人決定**（thesis mutation 是四個人工 gate 之一）。

### 做深一檔與故事頁（2026-11-27，Phase 8）

在個股頁按「我要看這檔」，貼到本專案的 Codex 或 Claude Code。也可以直接說「我要看這檔 <代號>」。開頁或複製不會啟動查核。
照 `skills/stock-story` 比對所見版本、查過的日期與新證據。原判未動就交付簡報，有局部缺口就修補，重要變化就直接做深並驗收。
完整做深由 `skills/detective` 蒐證、拼線索、落帳，再由 `skills/stock-story` 寫作、檢查、冷讀及發布。讀者無須另下第二道指令。
「在等什麼」可展開追蹤中的正面條件。排程與人工 gate 沿用各自規定，沒有即時重寫保證。故事頁不決定候選狀態、不擋別的寫入、
不入圖；入圖照舊等人工 `go`。片段格式、帳的欄位、白名單在 `docs/ARCHITECTURE.md` §6.12；範例頁 `tests/fixtures/story_page/ZZZZ/`。

```powershell
# 工作資料夾 library/private/story_pages/<代號>/：page.html（片段）＋page.json（宣告）。圖用 alpha/story_kit.py 產生、貼進片段
& '.venv\Scripts\python.exe' -m alpha story-page check <資料夾>       # 乾跑全部檢查（不寫檔）：ERROR 有就 exit 1；WARN 逐條看過
& '.venv\Scripts\python.exe' -m alpha story-page cold-pack <資料夾>   # 冷讀包：coldread/PAGE.txt（看得到的字）＋coldread/PROMPT.md（派工提示）
#   派一位乾淨 context 的唯讀便宜模型（Agent 工具、model: sonnet、每頁一位），提示＝PROMPT.md 全文、只給 PAGE.txt；回報存 coldread/REPORT.md
& '.venv\Scripts\python.exe' scripts\writer_guard.py acquire --minutes 30 --purpose "故事頁 <代號>"
& '.venv\Scripts\python.exe' -m alpha story-page add <資料夾>         # 先 check、沒有 ERROR 才收：片段複製成 <page_id>.html（寫入後不改）、帳追加一列
& '.venv\Scripts\python.exe' -m webapp materialize <代號>             # 個股物化檔多一格 story_page（片段再檢查一次；讀不到時只有故事那一塊印原因）
#   然後重啟 serve（/api/v1/health 的 code.stale 要是 false），手機寬打開 #/<代號> 看一次；
#   單檔用裝置模擬開 http://127.0.0.1:8790/?selfcheck=1&w=390&open=1#/<代號>，以同寬視窗讀 #selfcheck
& '.venv\Scripts\python.exe' -m alpha story-page text <資料夾｜代號>  # 印看得到的字（量字數、冷讀、W 類檢查同一個函式）
& '.venv\Scripts\python.exe' -m alpha story-page list                 # 每家的現行頁、對不對著現行敘事
& '.venv\Scripts\python.exe' -m alpha story-page show <代號>          # 一家的版本史
```

**一次驗已物化的長版故事。** 改共用版面或發現手機表格不完整時，開著本機 APP 執行 `node scripts/check_story_layout.cjs`。需可用的 Edge、Node.js 和能用 `require('playwright')` 載入的 Playwright。若使用這台電腦隨附的套件，可在單獨的 PowerShell 視窗執行以下兩行。

```powershell
$env:NODE_PATH = Join-Path $env:USERPROFILE '.cache\codex-runtimes\codex-primary-runtime\dependencies\node\node_modules'
node scripts/check_story_layout.cjs
```

這是白天手動測試，不掛排程。瀏覽器只對本機 APP 發 GET。從 `library/private/app/analyst_view` 逐檔對回版本與內文，每檔重載，在 320、360、390、1366 像素視窗展開後讀 APP 的同一份量測。退出碼 0 表示未見頁面超寬、圖中文字框相交、表格需左右捲動。1 列出有問題的代號與寬度，2 表示無可驗故事、版本錯位或畫面未核。只有已物化長版在分母內，不能用來判斷誰缺頁。另目視收合首屏、文字與數字是否對得上。

**對版**（敘事換版之後；research-drain 的 ⑤「故事頁該對版」那一格數的是同一份判定）：

```powershell
& '.venv\Scripts\python.exe' -m alpha story-page gaps                 # 逐檔列三種：敘事換版／等待沒登記／押的單位對不上（帳有壞行＝exit 1「未讀到（不是 0）」）
& '.venv\Scripts\python.exe' -m alpha story-page rebind <代號> --note "新舊敘事差在哪、這一頁為什麼還站得住"   # 頁上講的沒變：綁到現行敘事
#   變了：改片段、page.json 的 brief_id 換成現行敘事，再 add 一版
#   等待沒登記：登記成反證或加碼條件，把 watch_id 補進 page.json 的 waits，再 add 一版；不該等的從頁上拿掉
#   押的單位對不上：敘事換版改押，或把圖上沒有的那一層登記成線索（graph_gaps 的 lead_ids）；入圖照人工 go
#   每一種清完都接 python -m webapp materialize <代號>
```

**舊版個股頁已刪（2026-11-28 使用者「刪」）：** 原本過渡期住 `#/old/<代號>`；存著的舊連結現在直接轉到新版個股頁。

### 三條線賠率卡（2026-12-07，Phase 9B）

兩層：**快篩**（候選板每檔的機械換算，沒有人填的假設）與**做深卡**（研究 session 填假設檔 → 兩道機械核對 → 帳 → 每次看的時候用當天現價現算）。
都是研究判斷（A3）：只印、不判、不排名、不給尺寸；**不是可開的前提、不進候選狀態**、不入圖。詞彙見 `CONCEPTS.md`；契約與算式住
`alpha/three_lines.py`（純函式、零 I/O）與 `alpha/providers/three_lines.py`（取數、核對、帳）的檔頭；設定檔 `config/three_lines.json`。
日常改版仍限互動。排程研究只可為本輪正式登記做深的檔交卡，見「晨間交付與有限做深」。

```powershell
# ── 蒐證中可以跑：不讀、不印任何價格 ──
& '.venv\Scripts\python.exe' -m alpha three-lines check <假設檔.json>    # 乾跑：契約＋第一道（引文）＋第二道（對 Engine C）。不寫檔
#   exit 2＝有 ERROR 或假設檔讀不到；exit 1＝對帳對不上或倍率有疑問、還沒寫說明；exit 0＝可以 add。--format json 給程式讀
& '.venv\Scripts\python.exe' scripts\writer_guard.py acquire --minutes 30 --purpose "三條線卡 <代號>"
& '.venv\Scripts\python.exe' -m alpha three-lines add <假設檔.json> [--reason "改了哪個假設、為什麼"]
#   先 check；沒有 ERROR、每一條差異（對帳、倍率）都寫了說明才追加一版。已有卡＝改版，--reason 必填。只印核對結果與寫入收據，不印三條線
& '.venv\Scripts\python.exe' -m alpha three-lines list                   # 每家的現行卡：第幾版、資產負債表日、軌別、過期了沒（沒有價格）

# ── 由現價導出：做深的蒐證與寫作都結束之後才跑 ──
& '.venv\Scripts\python.exe' -m alpha three-lines show <代號>            # 現行那一版＋當下的現價與共識現算；--format json＝three_lines_card/1
& '.venv\Scripts\python.exe' -m alpha three-lines show <代號> --format html --out <檔.html> [--theme dark|light]
#   給人讀的那一面（單檔網頁、手機寬）：一把倍數尺＋一張營收階梯＋兩面旗＋三陷阱，理由與口徑收在摺疊裡；不寫帳。--theme 釘深淺色（截圖用）
& '.venv\Scripts\python.exe' -m alpha three-lines screen [代號 ...]      # 快篩表；不給代號＝候選板的可開＋已持有；--format json＝three_lines_screen/1
```

**同一張卡兩種印法（2026-12-07）：** 文字版（預設）是給模型與查核讀的——卡頭固定印「不是什麼」那幾條（跨模型的防呆）；`--format html`
（`alpha/three_lines_page.py`，純函式）是給人讀的——**固定的那幾條不印**，只印這張卡自己的缺口、過期與寫了說明才收的差異。兩面讀的是同一份 view，
HTML 那一面不做三條線的任何算術。還沒有 APP 畫面（9C 才接進個股頁：拆成幾塊接在故事的夢多大、對手、買方、夢醒四節後面，不放頁首——9B plan 修訂 A5，先訂一版）：現在在本機用瀏覽器開，或看 `docs/reports/phase9b/cards/` 的截圖。
拆好的四塊由 `alpha.three_lines_page.card_blocks(view)` 交（鍵＝故事頁那一節的 id：`q6` 夢多大、`q7` 對手、`q8` 買方、`q12` 夢醒；
`CARD_BLOCK_PLACES` 一張表），9C 照鍵接、不自己拆 HTML。週期高峰利潤不亮燈（2026-12-08 使用者選定）：最新一年、分析師估明年（分析師口徑）、
歷史中位數三個數並排。

**順序固定：假設檔寫完 → `check` → `add` → 才看卡。** 假設檔沒有任何價格、市值欄位（有就拒收），填的時候不需要、也不應該先看
`screen`／`show`——偵探「寫之前不看價格」照舊。

**假設檔怎麼填**（欄位清單與封閉字彙在 `alpha/three_lines.py` 檔頭；四份匿名範例在 `tests/fixtures_three_lines.py`）：

- 一格只有四種寫法：**事實** `{text, scale, currency, period_end, source:{doc, quote}}`（`text` 照文件上的原字抄，換算由程式做）；
  **查過、沒有** `{"none": {searched, reason}}`（算術上是 0）；**查不到** `{"absent": {kind, searched, reason}}`（不是 0——那一格缺席；
  會進算式的格子缺席時，卡頭會寫三條線因此偏樂觀還是保守）；**假設** `{low, high, reason}`（可帶 `based_on`）。「待查」「無」這類字串拒收。
- **出處檔只收 `library/raw/` 的文字節錄**（和敘事逐句核對同一條分類）：`library/private/` 底下是自家筆記與只指路的券商報告，不算原文；
  原文只在私有區有全文的，把那幾頁存成 `library/raw/` 的節錄再引用。節錄檔裡我們自己寫的行（檔頭的出處與日期行、`NOTE:` 段、
  `Research excerpt` 改寫）也不算原文——引文要抄原文的那一列。
- **財報把一個數拆成幾列時用「幾格相加」**：`{"sum": [事實, 事實, …]}`（例：短期借款＋一年內到期的長期借款＋長期借款；選擇權＋限制股的
  稀釋增量；年報把前三大客戶各寫一個百分比）。每一列各抄原字、各附出處，合計由程式加——**不要把自己加出來的合計填進 `text`**（引文裡找不到那個數）。
  只有九格收（`alpha/three_lines.py` 的 `SUMMABLE`：現金那一塊五格、基本股數、稀釋股數、前三大占比、在手訂單）；每一格照單格事實的全部規則核，
  不收巢狀、不收 none／absent、各格期末日要一樣、同一列不得抄兩次（同一份出處檔、同一個數、引文一樣或一段包住另一段＝同一列；
  寧可錯擋——真的是兩列同額的不同東西，把兩段引文各自多抄一點、抄到互不包含就過）。⚠ 機械上擋不住的兩種重複：把小計和它的組成一起列進來
  （「短期借款」已含「一年內到期」）、同一個數從文件的兩個地方各抄一次（資產負債表一次、附註一次）——現金、短期投資、有息負債、基本股數
  靠第二道對帳的總額把關；客戶預收款、在手訂單、稀釋股數、前三大占比沒有第二個來源，**寫的人自己核一次**，卡上那一格印「N 格相加」給讀的人看。
- **引文把列名和數字抄在同一段**（中間不放刪節號），數字照原文的寫法：不抄短、不換單位。千元的表配百萬的 `scale` 這種差一千倍的錯，
  靠這一條與第二道對帳抓。
- **負數連括號照原文抄**：`"(259)"`、`"( 651,195 )"`（台灣財報的抽字，括號和數字之間有空白，照收）、`"-17881000"`。
  金額在引文裡每一次出現都被括號包著、`text` 卻沒抄括號＝正負號反了（虧損年會被記成獲利），拒收（`E-FACT`）；只擋金額，股數與比例的括號不是負號。
  還不認得的寫法：日文財報的 `△`／`▲`——遇到時補，不要改抄成別的寫法。
- **引文自己寫了單位（"$583 million"、「3.5 億元」）就照它填 `scale`**——單位字和 `scale` 對不上＝ERROR（`E-SCALE`）。
  同一份出處檔裡、沒帶單位字的金額（表格裡的數）倍率要一樣；真的不一樣（一份節錄收了兩張單位不同的表）就寫一句 `explain`。
- `note`（最上層與每一格事實各一個）是給人看的**一句話**：只收字串。結構化的東西不放 note；欄名像價格的欄位放在哪一層都拒收。
- 供給時鐘的每個日期先登記等待，再把 `watch_id` 填進來；沒登記、或那筆已經收掉（consumed／expired）＝ERROR（`E-WATCH`）。
  **等待寫成敘事的反證或加碼條件**（本檔的日期寫成加碼條件、「到期還沒寫就是重問」；對手的新量寫成反證），敘事寫入時自動登記，卡指向它；
  不用 `event_watch add --wake-brief` 的日期 watch——敘事不是缺 X 時一換版就收掉它（2026-12-10 SILEX.ST、POWL、1802.TW 三次，failure log #214）。
  **對手的新產能要對到押的那一種產品**
  ——同一層、不同產品的不算（2026-12-08 富喬第 1 版把日東紡載板用 T 布的新設備填成第二代低介電布的對手，第 2、3 版拿掉）。
- **集中度那兩格帶期間**（2026-12-08，Phase 9B Step 9B.4 定版）：`orders.top_customer_share`／`orders.top3_customer_share` 的事實帶
  `fiscal_label`，只收「2025 全年」「FY2026 全年」「2026Q3 單季」「2026 前三季」這類「年份＋期間」的寫法（卡面會印；別的字＝`E-SHAPE`）；
  幾格相加的各格同一個期間，合計才帶它。填最近一個完整年度，最近一季明顯更集中的寫進故事。沒寫的舊卡照收、不印。
- 常態淨利率、逐年淨利率、口徑怎麼填：照 `skills/detective` 的五張搜查令第 4 張（區間＋出處、拿得到的全部年度、和倍數用的 EPS 同一個口徑）。
- 倍數只能往保守調：安全墊的倍數上限 ≤ 常態區間下緣，任何情境自帶的倍數不得高於常態區間。

**兩道機械核對各攔什麼。** 第一道：引文逐字在出處檔的原文裡、數字是完整的一個數而且連同列名、日期照原文的寫法。
第二道：現金、短期投資、有息負債、股數對 Engine C（同期的 `fundamental_history`，沒有就取最新快照並標明；短期投資能比的只有快照的
「現金含短期投資」）；相對差超過設定檔的 `cross_check_tolerance`＝對不上，要在假設檔的 `explain` 寫一句（鍵 `recon:<項>`——
`cash`／`short_term_investments`／`debt`／`shares`，至少 8 個字）才收；對得上還寫＝預先豁免，拒收。
Engine C 沒有可比的數＝印「沒核」（不擋、記在帳上、卡頭也印），**不是通過**。**客戶預收款** Engine C 沒有這一項：金額沒得比，只看倍率有沒有旁證——
引文自帶單位字，或和一筆**對過帳的**金額（現金、有息負債）出自同一份出處檔、同一個倍率；兩種都沒有＝「沒核」。
「沒核」看的是**這一格自己有沒有數**：自己宣告缺席的格子沒有倍率可言，只印一行沒對帳、卡頭不列；自己有數、只是比的對象缺席
（短期投資是連同現金一起比的，現金宣告缺席時它沒有可比的組合）照樣算「沒核」、照樣列在卡頭。
另外兩條不靠 Engine C、同樣「寫一句說明才收」的倍率檢查（`W-SCALE`）：同一份出處檔的金額倍率不一致（鍵 `scale:<出處檔路徑>`）、
稀釋股數（基本股數以外的**增量**，不是稀釋後的總股數）比基本股數還多（鍵 `scale:ownership.dilutive_shares`）。警告訊息會印出該填的鍵，照抄即可。
**幾格相加的格子**：第一道逐格核引文；第二道拿合計當一個數去對 Engine C。倍率的旁證逐格看——有一格沒有，合計就是「沒核」；
對上的合計要替同檔的其他金額作保，得每一格都出自同一份檔、同一個倍率（分散在幾份檔時，合計差在容忍內擋不住其中一小格倍率錯，所以誰也不保；
那一小格自己的錯不另外印警告，留在合計裡——誤差上限就是 `cross_check_tolerance`）。

**股數與掛牌單位。** 快照有股數時只認快照（財報封面的股數和假設檔來自同一份文件，對得上不算數）；掛存託憑證的公司照名冊的
`ordinary_per_listed_unit` 換算，20-F／40-F 發行人沒登記比率＝不算、不猜。**申報類別判不出來、名冊也沒登記的**（非美國掛牌的多半是這一種），
「一個掛牌單位＝1 股」只是推定：假設檔的基本股數對得上快照的股數才成立；對不上＝`E-UNIT` 拒收，**寫 explain 沒有用**——
掛的是存託憑證就在名冊登記比率（附出處），直接掛普通股就登記 1，再回頭核股數的 `scale`。看卡的時候同一條規則再核一次，站不住＝三條線宣告算不出來。

**帳** `library/private/alpha/three_line_cards.jsonl`（append-only；私有、不進 repo）：一列一版，只存假設檔與那一次的核對摘要——
**沒有價格、沒有算好的三條線**。現行卡＝這家公司在帳上的最後一列；改假設＝新的一版（附理由）。壞行照報、不吞；帳有壞行時 `add` 拒收。

**卡頭的提醒（只印、不擋；過期的卡照樣印三條線）：** 「可能過期」＝Engine C 已經有比卡上資產負債表日更新一期的財報數字，或資產負債表日太舊
（季 200／半年 290／年 550 天，同三題的期別上限）；「現價是 N 天前的舊價」＝快照的價格日比今天舊超過設定檔的 `stale_after_days`；
「寫卡時……寫了說明才收」＝寫入當下對帳對不上或倍率有疑問、靠一句 `explain` 進帳的差異（連同那句說明）；
「寫卡時沒有第二個來源可核的項」＝那幾格的倍率只有引文一個依據；「計入的現金比稀釋後市值還大」＝很少見，先回頭核現金各格的倍率。

#### Sandbox impact review 結論（2026-12-07，Phase 9B Step 9B.1–9B.2：`three-lines` 五個動作）

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | 新增 `python -m alpha three-lines screen｜check｜add｜show｜list`，**都不在任何無人值守的固定步驟裡**：daily 的 argv 與步驟清單不變、`crons/` 沒動、待做清單 ⑤ 沒加格子。唯讀面——`screen`：候選板 artifact、Engine C（SQLite `mode=ro`：快照、共識、日線）、名冊；`check`：假設檔、它引用的 `library/raw/` 節錄、Engine C（快照、`fundamental_history`）、名冊、等待 registry、設定檔，**不讀現價**；`show`／`list`：帳＋Engine C＋名冊。**唯一的寫入**是 `add` 在 `library/private/alpha/three_line_cards.jsonl` 追加一行（私有、不進 repo）。五個動作都不連外、不跑 LLM、不碰 Git、不入圖、不鑄 pq2、不改 thesis 與候選狀態；APP request path 碰不到這兩個模組 |
| **2 canonical skill／prompt／本檔** | 本節；`CONCEPTS.md` 的三條線條目（Step 9B.0）。偵探 skill 的「做深落帳時寫卡」一小段在 Step 9B.3 加；無人值守的 prompt 不動 |
| **3 最窄 rule** | 不新增 rule、allowlist、daily 步驟；`.codex/rules` 仍 0 條。排程研究以 auto 權限跑、拿得到 shell，所以補償控制不放在權限清單、放在寫入路徑上：`add_card` 只收沒有寫入身分或身分是 `interactive` 的行程（白名單——`scheduled`、`scheduled_drain` 與任何認不得的身分都拒收，在檢查之前就擋） |
| **4 contract test** | `tests/test_three_lines_ledger.py::test_unattended_identities_cannot_write_cards`（三種身分拒收、唯讀的 `check` 不擋、`interactive` 收）與 `::test_entry_is_in_no_unattended_allowlist`（codex rules、`crons/daily_task.py`、`crons/scheduled_drain.py`、專案 `.claude/settings.json` 的 permissions 都沒有這個指令）；`tests/test_webapp_request_path.py` 的 `FORBIDDEN_RUNTIME_MODULES` 含三個模組（`alpha.three_lines`、`alpha.providers.three_lines`；9B.3 加 `alpha.three_lines_page`）；`tests/test_three_lines.py::test_importing_the_core_loads_nothing_that_can_do_io`（計算核連 import 鏈都不帶 I/O） |
| **5 端到端 smoke** | 12-07 真資料：`three-lines screen` 跑真的候選板 55 檔（每格有值或宣告缺席，分布見 plan Step 9B.1 實測紀錄）；`check` 用真的 Engine C、名冊、等待 registry 核 COHR／AEHR／POWL／AXTI 四份夾具假設檔——現金、有息負債、股數和快照差 0.0–0.3%、都對上，夾具的 watch 編號在真的等待 registry 找不到＝ERROR（符合預期）；`add` → `show` 在暫存帳本走一輪（IQE.L：27.1 便士 → 0.271 英鎊）。真的帳本這一步還沒建（第一筆在 Step 9B.3）。三條線三個測試檔 305 過；改壞 76 處、測試 76 處全紅。**R2 條件修正（同日）沒有改變可執行面**——沒有新指令、新的寫入或新的讀取來源，只有 `check` 多攔幾種錯、`show` 的卡頭多印幾行；修正後三個測試檔 348 過、另改壞 49 處全紅，真資料乾跑四檔的短期投資對快照差 0.0–0.1%、故意寫錯的倍率與夾帶價格的 `note` 都被攔下。**Step 9B.3 補的「幾格相加」（同日）也沒有改變可執行面**——假設檔多一種寫法、`check` 逐格核，沒有新指令、新的寫入或新的讀取來源；三個測試檔 357 過、另改壞 31 處全紅（它的 R2 條件修正：對帳帳上多記一格 `has_number`、訊息措辭，同樣不動可執行面；360 過、另改壞 23 處全紅）。**Step 9B.3 的 HTML 那一面與 Step 9B.4 的定版也沒有動無人值守的可執行面**——`show --format html --out <檔>` 多寫一個使用者指定路徑的網頁檔（不是帳本、不連外；不給 `--out` 就印到標準輸出），`card_blocks` 是純函式，假設檔多收集中度的 `fiscal_label`；`three-lines` 仍不在任何無人值守步驟裡，request path 禁用清單多 `alpha.three_lines_page`（9B.3）；三條線四個測試檔 399 過 |

### Engine C
```powershell
& '.venv\Scripts\python.exe' engine_c\etl_yfinance.py <TICKER>
& '.venv\Scripts\python.exe' engine_c\checklist.py <TICKER>
& '.venv\Scripts\python.exe' -m engine_c.set_manual_field --fields <T>   # 列出已登記觀測欄位（階層式）
# ⚠ set_manual_field 只建立待核准提案，不直接寫 ledger；核准後走 todo complete-observation
& '.venv\Scripts\python.exe' -m engine_c.set_manual_field --list <T>     # 列出該標的已填欄位
# 人工觀測的取代／並存關係（2026-10-14 取代鏈 A）：一筆可以關掉多筆、也記刻意並存；既有列一字不改（append-only 關係表）
& '.venv\Scripts\python.exe' -m engine_c.observation_relations list                                   # 同一期間多筆生效的組＋已寫的關係
& '.venv\Scripts\python.exe' -m engine_c.observation_relations add mo_新 --supersedes mo_舊1 mo_舊2 --reason "…"
& '.venv\Scripts\python.exe' -m engine_c.observation_relations add mo_甲 --parallel mo_乙 --reason "…"   # 兩筆都算數
# ⚠ mechanical 欄位直接寫；判斷欄位同一個命令只建提案（pr_*）→ todo sync 鑄號 → 使用者 go → todo complete-observation
# 機械歷史表（Phase 3 Step 3.2）：價格 raw／adjusted＋分割、EDGAR 基本面（每份申報各一列，as-of 看 filed）
& '.venv\Scripts\python.exe' -m engine_c.history_backfill --report <file.json>   # 全體回填（寫正式庫：先取 writer lock、不得與 daily 同時）
& '.venv\Scripts\python.exe' -m engine_c.history_backfill --incremental          # daily ②b 跑的那一行
& '.venv\Scripts\python.exe' -m engine_c.history_backfill --db <副本.db> --tickers AXTI   # 對暫存副本試跑（副本用 sqlite3 backup API 產生，正式庫是 WAL）
# 募資文件清單（Phase 6 Step 6.6；稀釋燈的判色依據，表與封閉清單住 engine_c/offerings.py）：增量時落後檢查本來就抓一次
# submissions，同一份清單順帶寫進 equity_offering_filings／equity_offering_checks（請求數不變）；報告的 summary.offerings
# 印 written／not_fetched（這檔還沒有財報列，下一輪才順帶）／unavailable。非增量回填會為它補抓一次。
# fundamental_history 的 metric CHECK 遷移（Phase 4 Step 4.6；新增指標時才用；預設 dry-run）
& '.venv\Scripts\python.exe' -m engine_c.migrate_fundamental_metrics                # 印列數與 CHECK 缺哪些字彙
& '.venv\Scripts\python.exe' -m engine_c.migrate_fundamental_metrics --apply        # 取 writer lock → 備份 → 單交易重建 → 對帳
# 遷移後**立刻**補新指標的歷史：daily ②b 的增量只在有新申報時重抓，舊申報裡的新指標要跑一次非增量回填；
# 跑完看報告裡逐檔的 edgar outcome——不是 written 的那幾檔（unavailable／lagging／error）還沒有新指標，
# 讀取端分不出「還沒重抓」與「真的沒有」（plan §14 #23），下一次非增量回填前它們的稀釋燈理由不可盡信
& '.venv\Scripts\python.exe' scripts\writer_guard.py acquire --minutes 30 --purpose "EDGAR 非增量回填"
& '.venv\Scripts\python.exe' -m engine_c.history_backfill --no-prices --report <file.json>
& '.venv\Scripts\python.exe' scripts\writer_guard.py release
# 日韓財報（2026-10-21 日韓財報來源；兩個來源永久可查、帶 API key）。--sync 自 2026-12-15 起由 daily ②c 在過了法定期限、
# 庫裡還沒有那一期時自動跑（engine_c.filing_autosync；補過仍落後＝對方遲交，7 天重查）；回補與單檔查仍只在互動跑。key 只放 .env：
# EDINET_API_KEY、OPENDART_API_KEY。寫入那一刻以 STOCKBOT_WRITER_OWNER 的身分持 writer lock（巢狀於 session／daily 鎖；
# 只收 interactive／scheduled，排程 drain 被拒）；快取在 library/private/engine_c/{edinet,dart}/
& '.venv\Scripts\python.exe' -m engine_c.edinet_history --backfill --dry-run       # 日本：書類一覧逐日掃 5 年（首次約 70 分鐘、可續跑）
& '.venv\Scripts\python.exe' -m engine_c.edinet_history --backfill                 # 走快取、只重抓還沒定案的日期，然後寫入
& '.venv\Scripts\python.exe' -m engine_c.edinet_history --sync                     # 半期報告書／有報交件後：重掃最近 30 天
& '.venv\Scripts\python.exe' -m engine_c.edinet_history --ticker 3110.T            # 印已存序列（不連網）
& '.venv\Scripts\python.exe' -m engine_c.dart_history --backfill --dry-run         # 韓國：約 260 次呼叫、約 5 分鐘
& '.venv\Scripts\python.exe' -m engine_c.dart_history --sync                       # 季報交件後：清單重抓、期末 400 天內的報告重抓
& '.venv\Scripts\python.exe' -m engine_c.dart_history --ticker 000660.KS          # 印已存序列（不連網）
# 什麼時候跑：平常不用跑——daily ②c 自己補；要提早補跑 python -m engine_c.filing_autosync（--dry-run 只看判斷）。
# 「營收不能用」--sync 修不了，看
# library/private/engine_c/{edinet,dart}/last_report.json 的 rejected／h2_missing_h1／q4_missing。
# 韓國的季營收是 KRW：寫完之後 daily ②b 會多抓 FRED DEXKOUS（同一主機、argv 不變）；急著看「吃到多少」可先跑
# `python -m engine_c.history_backfill --no-prices --no-edgar --incremental --tickers 000660.KS`（只抓匯率）。
# OpenDART 個資每 2 年要重新同意（901）——[835] pending 到 2028-09-21，到期重問。
```

⚠ **寫入含 `$` 的金額字串不要經 PowerShell 傳參**——`US$71.3M` 會被當變數前綴展開成 `US.3M`，在 append-only ledger 造成需 supersede 才能更正的損毀。用 Python 或 heredoc。

### Beta 快照
```powershell
& '.venv\Scripts\python.exe' scripts\daily_beta_snapshot.py --format markdown --risk-view changes
```
輸出明標 `policy_mode=paper_observation`、`capital_scope=shared_cash_pool`；不建立 choice／fill、不下單、不寫 Sheet、不把 undrawn loan 算資本。
⚠ 2026-09-16 D6：beta 凍結開發，本命令維持、不再擴充；只保留「大盤比例」觀測。

### 記錄成交（手動下單後）

```powershell
& '.venv\Scripts\python.exe' scripts\record_trade.py --symbol QQQ --side buy `
    --shares 10 --price 687.79 --executed-at 2026-07-31T13:04:53-04:00 `
    --broker IB --account-ref "U****1599" --note "<券商通知逐字內容>"
```

預設 **dry-run**，只印出將變更的三格（`shares`／`avg_cost`／現金）。確認後：

- `--apply`：實際寫入 Sheet 並記錄事件
- `--log-only`：**Sheet 已由你手動更新過**時使用，只記事件不碰 Sheet。
- **重跑 `--apply` 一律拒絕（2026-09-30）**：這筆（trade_id）已在事件紀錄就 exit 2、不寫 Sheet——原本只印警告、照寫，股數與現金會重複計算。Sheet 需要更正請手動改。
- **一筆成交只讀一次 Sheet（2026-09-30）**：同一份原始格交給定位、硬擋與研究收據；寫入前的逐格重讀（防你同時手改）照留。
  既有列另讀一次公式原文（2026-11-03），只拿來判那一列有沒有手寫值。
- **2026-11-03 起（成交紀錄遺留八項）：**
  - `--log-only` 只印 Sheet 那一列**現在**的股數與成本，不印「舊 → 新」（Sheet 已是成交後；照著手改就算兩次）。
  - **清倉後自己刪了那一列**：`--log-only --row-deleted --side sell --currency <幣別> --broker <券商>` 補記。只收賣出（買進的那一列已刪，
    硬擋量不到已持有、會恆判通過——買進請在 Sheet 還有那一列時記）；幣別與券商都要明給（沒有那一列可讀、trade_log 不猜）；Sheet 還有那一列就拒收。
  - **`--shares`／`--price` 必須是大於 0 的有限數**：讀 Sheet 前就擋（負的成交價會讓硬擋的增量變負而判通過）。
  - **那一列的公式欄有手寫值**（其他持股列在那一欄是公式）→ exit 2（dry-run 也擋）：股數一改它不跟著變——市值、NAV 欄的話 5% 跟著量錯。
    先改回公式，或手動改好 Sheet 後用 `--log-only`。兩次讀取之間那一列換了（代號、券商、bucket 對不上）＝印「沒能確認」照常進行。
  - **`--fx-to-base` 核對**：用同一列「市值 ÷ 股數 ÷ 成交價」反推匯率，差超過兩倍 → exit 2（`--log-only` 只提醒）。印出的反推值可以直接對照。
  - **寫入回應失敗**（網路）時逐格回讀：全寫進去＝照常記；寫一半＝補寫其餘格後記；回讀認不得＝停下、印每一格的回讀值，請手動核對。
    **一格都沒寫進去**（隔幾秒再讀一次仍是寫入前的值）＝不記、exit 2——但伺服器仍可能更晚才套用：**重跑 `--apply` 之前先看一眼 Sheet，
    確認那幾格還是寫入前的值**（訊息逐格印出）。重跑會拿當下的值重算，逐格比對擋不住更晚才套用的寫入；已經套用了就改用 `--log-only` 只記事件。
  - 5% 上限與 beta 判別把同一檔的兩種寫法（`TPE:0050`／`0050.TW`、`TYO:7803`／`7803.T`）當同一檔。

寫入的三個不變量（有測試守住）：按**欄名**定位（你調欄序不會寫錯欄）、
**只寫指定儲存格**（不會蓋掉你手填的欄位）、**寫前比對現值**（不符即整批中止）。
市值與 NAV 不由本腳本改動。

**alpha 成交的研究收據（2026-09-30，Phase 3 Step 3.8）：**

```powershell
& '.venv\Scripts\python.exe' scripts\record_trade.py --symbol FRA:2DG --side buy `
    --shares 100 --price 7.1 --currency EUR --fx-to-base 1.08 --cash-column none `
    --executed-at <ISO> --broker IB `
    --why "<一句：為什麼現在買>"                                   # alpha 必填（碰 Sheet 之前就驗）
#   ⚠ 非 USD 成交要給 --currency <那一列的幣別> --fx-to-base <1 該幣 = ? USD> 與 --cash-column（台幣 cash_twd；
#     日圓／歐元只有 none）。2026-09-30 起：成交幣別（沒給時是 USD）對不上 Sheet 那一列的 currency 就 exit 2、不寫、
#     不記事件（--log-only 也擋）；現金欄幣別對不上成交幣別也 exit 2；--cash-column 只收 cash_usd／cash_twd／none。
#     之前只印負數警告就照寫，會把歐元／日圓／台幣金額當美元扣掉
#   沒有現行 v2 敘事的 alpha 買進 → exit 4（fail closed）；確定要買：
#   --no-narrative-override "<理由>"                              # 理由寫進收據；不放行硬擋
#   賣出：--why 必填；--disproof-watch <watch_id>（可選，觸發賣出的反證，以來源歸屬驗）
```

**回填收據機制上線（2026-09-30）前的舊 alpha 成交（2026-10-02，Phase 5 Step 5.3）**——Sheet 已有、trade_log 沒有的那幾筆：

```powershell
& '.venv\Scripts\python.exe' scripts\record_trade.py --symbol COHR --side buy `
    --shares 10 --price 316.23 --currency USD --executed-at 2026-08-18T11:02:30-04:00 --broker IB `
    --why "<一句：當時為什麼買>" --log-only `
    --backfill-before-receipts "Sheet 已有這筆、trade_log 沒有（收據機制上線前的成交）"
#   歐元成交（FRA:2DG）另給 --currency EUR --fx-to-base <1 EUR = ? USD>（硬擋要量得到）
```

- ⚠ **回填沒有乾跑**：通過入口檢查與硬擋就直接寫進 append-only 的 trade_log，寫錯改不掉。跑之前先拿券商成交通知與 Sheet 那一列，
  核對股數、價格、幣別、成交時間（含時區）。拿掉 `--log-only` 不會變成預覽，只會被拒收（R2-a C3）。
- **只准配 `--log-only`**（Sheet 已是現況，不再改）；成交日（排程時區）**必須早於 2026-09-30**——那天或之後的成交走正常路徑；
  **只收 alpha**（beta 本來就不需要收據）；**必附理由**；不能配 `--apply`／`--no-narrative-override`／`--disproof-watch`。
  七種拒收與「排程時區讀不到」都在碰 Sheet 之前、exit 2、什麼都不寫。名冊讀不到也 exit 2，發生在讀 Sheet 之後、寫入之前，
  不會吞成「解析不到」：「讀不到」與「名冊沒有這家」寫進 append-only 的收據會同形。
- 以**日期**為界（plan §4 ②）：台北 2026-09-30 00:00 之後的成交一律拒收，即使早於收據機制 commit 的 07:06。
  硬擋量的是**今天**的 Sheet：那一列今天的市值若已超過 NAV 5%，回填會被擋（exit 3）；確定要記就加 `--override --reason`。
- 收據寫 `narrative: backfilled`、`declared`／`derived` 都是 `null`：**不讀敘事、候選板、個股頁**——今天的判斷不得冒充當時（INV-6）。
  公司身分照解析（`resolve_holding`）。硬擋照算（`--log-only` 語意：不碰現金格、照算 5% 與 ETF cap，超過照擋）；同一筆重跑不重寫。
- 追蹤表的 live lane（`scripts/outcome_if_settled_today.py`）照抄這個標記，印「回填、無當時收據」。
- alpha／beta 只由 `risk/hard_caps.py` 的公開判別決定（賣出也判）。beta（QQQ 等）不要收據、行為不變；給 beta 帶 `--why`
  會被拒（exit 2），不是默默忽略。
- 順序：定位（恰好一列）→ 硬擋 → 收據；**dry-run 也組收據、也印、也擋**。exit code：2＝輸入錯、3＝硬擋、4＝缺敘事
  （缺敘事也含「敘事 ledger 讀不到／有壞行／registry 沒有 research ticker」＝`narrative: unreadable`——確認不了現行是哪一版）；
  定位不到那一列是 exit 2 並提示首次建倉的旗標（見下方首次建倉）。旗標以「有沒有給」判斷：給了空字串（例：shell 變數展開成空）照樣拒絕。
  **兩個放行互不放行**：`--override --reason`（硬擋）不放行缺敘事，`--no-narrative-override`（敘事）不放行硬擋。
- 收據進那一筆事件的 `research_receipt`：`declared`（現行 v2 敘事的 brief_id、候選狀態、兩題答案、騎的讀圖與寫入當時的
  result_digest、歸屬本檔還在處理中的 watch）／`derived`（**當天**候選板 artifact 那一列、個股頁 artifact 的三題稽核行、成交前的
  Sheet 持有）。收據路徑只讀本機檔案與 Sheet readonly——**不連 Neo4j、不打行情或 FX**；artifact 缺席或不是今天只記
  `derived: upstream_unavailable`，**不擋成交**。要收據帶得到當天的推導，先讓 daily ⑬ 跑過，或手動
  `python -m webapp materialize <研究代號> --candidates`（`--candidates` 只重算候選板；三題稽核行住個股頁 artifact，要連該檔一起跑）。
  個股頁 artifact 是 as-of 視角、三題整段缺席、或候選板那一列的敘事版本不是現行，也都記 `upstream_unavailable`＋原因。
  「成交前持有」記兩個層級：這一列（symbol＋broker）與公司層級（同一家公司任何一列）。
- Sheet symbol → 公司：Sheet 列自己的 company_id → execution 別名（`FRA:2DG`→`SIVE.ST`）→ registry；都不中＝`narrative: unresolved`
  （不猜；要買就補 registry 或用 `--no-narrative-override`）。
  執行代號住名冊（`config/company_identity.json` 的 `execution_symbol`；`identity.execution.get_execution_aliases()` 由它派生）。
  ⚠ 2026-10-01（Phase 4 Step 4.1d）起 `fetchers/gsheets.py` **不再替任何列注入身分欄**（原本替 FRA:2DG 塞 `neo4j_id`，收據因此記
  `sheet_company_id`）：今天的 Sheet 沒有 company_id 欄，FRA:2DG 走 `execution_alias`；新增一檔跨掛牌持股＝在名冊那一家加
  `execution_symbol`（構造時檢查不得撞任何公司的 research ticker／ticker alias／另一家的執行代號），不是改 Sheet 解析。
- **首次建倉走對話（2026-09-30 使用者定案）**：跟 session 說一句「我在 IB 買了 AXTI 100 股、每股 12.3 美元，因為…」，由 session 跑
  `--open-position --broker <券商> --currency <幣別> --cash-column <cash_usd／cash_twd／none> --bucket <Sheet 既有的 bucket> [--company <公司名>]`。**全部明給**（R2 2026-09-30 blocking：新列沒有既有列可以核對，預設的 IB／USD／cash_usd 會被照寫進 Sheet——台股代號配 USD，市值高估約 31 倍、回讀驗證抓不到）。寫入前就擋——**代號寫法白名單**（R2 覆核：只擋認得出的錯會漏）：台股 `XXXX.TW`／6 碼 ETF `.TW`＝TWD（`TPE:` 與裸碼要改寫成 `.TW`——Sheet 的慣例寫法）、日股 `XXXX.T`＝JPY（**公司名冊的寫法**；`TYO:XXXX` 要改寫成 `XXXX.T`——2026-09-30 使用者定案 Sheet 用名冊寫法、不為 Sheet 另做別名，既有的 `TYO:7803` 已改成 `7803.T`；公式把兩者當同一檔，比對也用同一個正規化）、`FRA:`／`ETR:`／`EPA:`／`AMS:`＝EUR、美股裸代號（後綴只收股別 `.A`／`.B`）＝USD；**其他寫法一律拒收、請手動建列**（上櫃 `.TWO`、`LON:`〔GBX 股票配 USD 會高估百倍〕、`.ST`／`.PA` 等公式轉不出代號的）；裸 4 碼台股要寫成 `.TW`（公式把兩者當同一檔，比對同一檔時也用同一個正規化）；公式不認得的幣別（只有 USD／TWD／EUR／JPY）、代號不是大寫或含前後空白（Sheet 公式分大小寫，寫進去的是原字串）、現金欄幣別與成交幣別不同（**既有列加碼也擋**——2026-09-30 起兩條路徑同一條規則：日股／歐股沒有對應的現金欄，請給 `--cash-column none`；只有 `--log-only` 不碰現金格不擋；既有列另比對 Sheet 那一列的 currency）、bucket 不在 Sheet 既有的值裡、**這個代號已在別家券商有列**（多半是 `--broker` 給錯；真的在新券商建倉才加 `--also-at-other-broker`）、**同一家公司已以別的代號持有**（5% 上限按代號加總，換代號建倉會繞過它；按公司合併是 Phase 4 的使用者決定）。沒有列又沒給旗標是 exit 2，提示會列出這個代號在哪些券商有列；已有那一列時給旗標也拒收。做法（`fetchers/gsheets.py` 的四個函式，公式形狀以 2026-09-30 唯讀實測為準）：
  ①插在**同券商最後一列持股的下一列**（沒有同券商持股就插在第一個 CASH 列上面）——必須落在 `nav_base` 的 `SUM($I$2:$I$25)` 範圍**內部**，Sheets 才會把範圍撐大，新列才算進 NAV（接在最後一列之後，5% 硬擋就用錯分母）；②公式與格式從同券商一列**標準形狀**的持股列複製（多數列的形狀為準；手寫公式的列——例：7803.T 抓不到價、手寫市值——照實列出、不當範本；沒有一種占三分之二就中止）；③插列、複製、填值在**同一個原子請求**，只寫新插的那一列；④寫完立刻回讀：公式形狀、NAV 範圍涵蓋到最後一列、整張表照樣讀得過、**新列市值 > 0**（抓價公式只換算 USD／TWD／EUR／JPY，其他幣別或代號抓不到價會被吃成 0）——任何一項不過就刪掉那一列還原、不寫事件紀錄；**回讀本身丟例外（網路、429／5xx）也還原**；開列請求丟例外時先回讀，分三種：插入點那一列的代號＋券商＋股數都是剛寫的（列數至少多一列）＝已套用、刪掉還原（只比代號會把別家券商的同代號列當成新列刪掉）；列數沒變而且整張表沒有這個代號＋這家券商＝**此刻**沒套用（伺服器可能稍後才套用，重跑前先看一眼）；其他（例：你同時改了列數）＝無法確認、不動手、請你看；還原刪列前同樣三項都比；現金格寫入丟例外時（只有「寫入前比對不符」這一種確定一格都沒寫）回讀現金格：還是舊值就刪新列、已是新值代表整筆其實寫完了就照常記事件（`sheet_write_note`）、都不是就不刪不記、大聲說請手動核對；（開列路徑判成「此刻沒套用」前會隔 3 秒再讀一次，訊息只說「目前讀回未套用」，不宣稱確定沒改動）；刪完回讀列數與 NAV 範圍確認回到寫入前，確認不了就照實說。現金那一格因插列下移一列，照樣逐格重讀比對後才寫。dry-run 會印新列的完整內容與插入位置；成交後現金變負數會警告。
  ⚠ 插列撐大 `SUM` 範圍、貼上調整相對列號是 Sheets 的一般行為，官方文件沒有逐字寫——第一次真的建倉用小部位、當場看一眼 Sheet；行為不符時回讀驗證會抓到並還原（R2 以模擬確認過兩種「不符」都會觸發還原）。
- 旗標給了空字串（`--broker ""`）一律拒收，不退回預設；`--executed-at` 必須帶時區。
- 寫入丟網路例外：既有列路徑逐格回讀（見上「2026-11-03 起」那一段）；建倉路徑回讀現金格——讀到寫入前的值就隔 3 秒再讀一次，
  兩次都是舊值才刪新列還原（重跑前先看一眼現金格還是寫入前的值：伺服器仍可能更晚才套用），讀到新值照常記，分不出就不刪、不記、請人看（2026-11-03）。
- 重跑防呆比對的是正規化後的成交（代號大小寫、券商、UTC 時間、股數、價格），不只 trade_id——換大小寫或時區寫法重跑照樣拒。同一秒同價同股數的兩筆真的不同成交會被當成重跑（fail closed）；真遇到就在 `--executed-at` 用券商通知的精確時間。
- 舊事件（3.8 之前的 2 筆）沒有 `research_receipt`：未來讀取端要把它當**缺席**，不是錯誤（plan §14）。

事件紀錄在 tracked `library/trades/trade_log.jsonl`（append-only）。
它是「發生了什麼」的稽核軌跡，**不是持股真相**——後者永遠只有 Sheet。
2026-09-16 D14 再確認：**Sheet 是部位真相**（含貸款額度、投入標的與現金），Decision Store 只留可選 receipt；
alpha 原則上不用貸款資金是使用者自己的紀律，本腳本**不加 gate**。

### 記錄「看了沒買」（2026-11-03，盲點修法第 17 條；AGENTS「沒買也是決定」）

使用者在決策時段對一檔候選說「不要（理由）」或「等到 <條件>」→ 互動 session 當下記：

```powershell
& '.venv\Scripts\python.exe' scripts\record_trade.py looked --symbol AXTI --choice 等到條件 `
    --why "<他的話：等到什麼／為什麼不要>" [--until 2026-12-15]   # 先不加 --apply 看收據，再加 --apply 寫一次
```

- 「進」不走這條：下單後照上面記成交（`--side buy`，同一種研究收據）。`--choice` 只收 `不要`／`等到條件`。
- 寫進 tracked `library/trades/looked_log.jsonl`（append-only，與 trade_log 同處）；一列帶當時現行 v2 敘事的 brief_id 與整份研究收據
  （`side`＝看了沒買，組法與成交同一支）。**不寫 Sheet、不寫 trade_log、不過硬擋**（沒有成交）；Sheet 只讀，讀不到不擋（公司改由名冊解析、收據照實記）。
- 等到條件帶 `--until`（他說了哪天就照寫；不給＝30 天後）：到期那天起「可開待你選」把它列回來重問；`不要` 不收 `--until`。
- 拒收：缺理由（exit 2）、beta 代號（exit 2）、解析不到公司（exit 2——補名冊或改用研究 ticker）、沒有現行 v2 敘事（exit 4——「沒買」要指得出
  當時讀的是哪一版，先寫敘事）、**候選板上那一列比現行敘事舊**（exit 2——2026-11-04 R2：先 `python -m webapp materialize --candidates`，請他讀新的那一版再記）。
  同一版敘事的同一個選擇還在生效時重跑不重寫（改理由的標點、隔天重跑都一樣）；換選擇、等到條件到期後重問、明給不同的 `--until` 才寫新的一列。
- 讀者兩個：短版 ④「你的決定 N 月：進｜不要｜等到條件」（只數當時是可開的；加碼買進與對缺 X 的不要另列）與短版 ③ 的可開待你選。
  它不改敘事的候選狀態、不鑄號、不產生任何動作。形狀住 `portfolio/looked_log.py`。

### Google Sheet 的 Dashboard 分頁（2026-10-02 v6）

- Dashboard 整頁都是對 Portfolio 的即時公式——**持股表的標的清單也是**（`UNIQUE(FILTER(...))`，隱藏的 M:O 是輔助欄，容量 57 檔），
  所以 Portfolio **新增或移除一檔不用做任何事**；只有**版面或公式要改**才重跑：
  `& '.venv\Scripts\python.exe' fetchers\build_dashboard.py`（讀 `.env` 的 service account、寫入 scope；**互動專用**，不進任何無人值守步驟）。
- 它會整頁清掉重建——值、條件格式、圖表都重來（v4 每跑一次疊一層，2026-10-02 實測疊到 20 條條件格式）；分母是**含現金的 NAV**
  （AGENTS：`bucket=CASH` 計入 NAV 不計曝險；v4 的「% of Total」五格加起來 107%）；槓桿 ETF 印名目與有效曝險兩行
  （倍數讀 `config/beta_policy.json`，列舉全部倍數 > 1 的代號，Sheet 上沒有的算 0）。
- 2026-10-02 整理紀錄：Portfolio 補回 COHR 列（IB 觀察 10 股 @316.23，2026-08-18 成交、Sheet 漏列）；`DRAM` 改寫成 `BATS:DRAM`
  （GOOGLEFINANCE 的「DRAM」是 Defiance Memory UCITS，市值少算約 $3,300），`config/beta_policy.json` 的 `sheet_aliases` 同步加 `BATS:DRAM`。
  COHR 與 FRA:2DG 都還沒有 trade_log 事件——Phase 5 Step 5.3 的 `--backfill-before-receipts` 做好後，由使用者照 Sheet 回填。

### 入圖：apply 固定入口（2026-10-01 Phase 4 Step 4.2d）
使用者在對話中明確核准 pq2 `ra_admission` [N] 之後（授權載體仍是那句核准）：
```powershell
& '.venv\Scripts\python.exe' scripts\apply_ra_admission.py --pq2 <N> --digest <action_digest>
```
四道 fail closed——①[N] 存在、型別 `ra_admission`、未結案（drop 的編號永久拒絕；要重提請重跑 prepare 取新編號）
②[N] 的 ref_id 是一筆存在的 Research Action ③digest＝紀錄凍結的 `action_digest` ④紀錄 ready 且未過期，或同編號同 digest
中斷在 partial／applying 的重試——四道過了、**蓋戳記之前**再做一道唯讀 token 檢查（2026-10-02 Phase 5 Step 5.1）：以 apply 寫圖的
routine 憑證 `CALL db.propertyKeys()`，與 `loader.load_to_neo4j.written_property_names()`（loader 會 SET 的屬性名，唯一一份）比對，
缺任何一個就拒絕（exit 2、印缺哪些、請 admin 跑 `schema/neo4j_setup.cypher` 的 1b 預熱——routine writer 不能建新屬性名，
pq2 [666] 就是蓋了戳記才在寫圖時被 Forbidden 擋下）；讀不到圖也拒絕（`upstream_unavailable`）。兩種都不留戳記——
通過後先把 `approval={pq2_n, digest, at}` 寫進紀錄的 execution，再 apply。
**不 publish、不結案**：之後照下面「入圖收尾」publish，再 `python -m engine_b.todo complete-ra <N> --digest …`
（它比對 approval 戳記——沒經過本入口的 apply 結不了案）。結束碼 0＝已 apply、2＝四道沒過（沒有任何寫入）、3＝已蓋戳記但
apply 沒完成（看輸出的 next_action）。私有函式 `intake.application._apply_research_action_impl` 不再是操作入口。

**sandbox impact review 五步（新增 `scripts/*.py` 入口）：**

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | 讀 `library/leads/todo_pool.json` 與 `library/private/research_actions/`；寫入只有兩處：那一筆 RA 紀錄的 `execution.approval`（在 action lock 內）與既有 apply 的寫圖／provenance（沿用 `_apply_research_action_impl`，`NEO4J_ROUTINE_*` 憑證）。不 Git、不 publish、不 resolve pq2、不連外網。 |
| **2 skill／prompt／本檔** | `prompts/intake_protocol.md` §4.3、`skills/daily-brief/SKILL.md`、`skills/lead-intake/SKILL.md` 改指本入口；本節。 |
| **3 最窄 rule** | **互動專用，沒有新增任何 rule**：不進 `.codex/rules`（仍是 0 條前綴）、不進 daily 固定步驟、不進 `.claude/settings.json` 的 allow。它落在本機 `.claude/settings.local.json` 既有的寬鬆放行 `Bash(python *)` 之下——補償控制是**四道檢查＋核准戳記＋`complete-ra` 比對戳記**（沒經過入口的 apply 結不了案）。 |
| **4 permission contract test** | `tests/test_apply_ra_admission.py::test_entry_is_interactive_only`（rules／daily 步驟／專案 allow 都不含本入口）、四道拒絕不寫入、戳記先於 apply、partial 只能原編號重試；`tests/test_engine_b_todo.py::test_complete_ra_refuses_an_apply_that_bypassed_the_entry`。 |
| **5 端到端 smoke** | 2026-10-01 R2-a 覆核者在暫存根目錄以夾具（fake loader）跑過 create → 池裡 `ra_admission` → 本入口 → `complete-ra`（經入口的那筆結得了案、繞過入口的被拒；腳本在該次覆核的 scratchpad）；**repo 裡串成一條的測試待 Step 4.9 full chain**（今天 `tests/test_apply_ra_admission.py` 停在 apply、complete-ra 的測試用 mock 紀錄）。真資料只跑拒絕路徑（已結案的編號 exit 2、沒有寫入）。 |

**2026-10-02 Phase 5 Step 5.1 增補：蓋戳記前的 token 檢查。** ①capability：多一次**唯讀** Neo4j 讀取（`CALL db.propertyKeys()`，`READ_ACCESS` session、用完即關），
憑證就是 apply 本來就用的 `NEO4J_ROUTINE_*`（`intake.application._driver`）——本入口原本就會連圖寫入，沒有新增 capability；寫入面不變（缺 token 時連戳記都不寫）。
②skill／本檔：本節；`schema/neo4j_setup.cypher` 1b 預熱清單同 Step 補齊 37 個屬性名（`tests/test_robotics_ontology.py` 的對稱測試：預熱 ⊇ loader 會 SET 的，`id` 除外）。
③rule 不變（互動專用、不進任何無人值守 allowlist）。④測試：`tests/test_apply_ra_admission.py` 缺 token 拒絕且無戳記、讀不到圖拒絕、全在照舊、重試路徑缺 token 戳記不動，
四道沒過時不連圖；變異：拿掉 preflight → 4 條紅。⑤真資料：只跑唯讀的 `check_property_tokens()`——今天的圖通過（routine 憑證讀得到 56 個 key）；
要求一個不存在的名時正確拒絕。入口本身不在真資料上跑（[666] 重試是使用者動作）。

**2026-10-03 增補（使用者已 go 的 pq2 [673] 撞到）：完成收據走廊的歸檔證據改以內容核對。** 改寫 `library/private/intake_state/<doc_id>.json`
的條件仍是「現存收據指的那一版 extraction 已歸檔在 `superseded/`」；先前只認 `<doc_id>.<canonical hash 前 8 碼>.json` 這個檔名，
走廊上線（2026-09-11）前的歸檔以**原始位元組** sha256 命名（`nvidia_sipho_blog_partner_roles.c48feb4b.json`，內容的 canonical hash 才是收據記的
`8189ac4b`），於是確實歸檔過的那一版被判成沒歸檔、[673] 停在 partial（圖已寫入）。現在檔名找不到時，在同一個 `superseded/` 目錄裡找內容
canonical hash 相等的檔（`intake.provenance._superseded_extraction_archive`）。sandbox impact review：①capability 不變——多讀同一目錄的既有歸檔檔，
寫入面不變；②本節；③rule 不變（入口仍互動專用、`apply_ra_admission.py` 仍是 ask）；④`tests/test_intake_completion_corridor.py` 兩條：舊式命名、
內容相符 → 收據跟上且舊收據歸檔；同 doc_id、內容不符 → 照樣拒絕（變異：撤掉修法前者紅）；⑤真資料：[673] 以同編號同 digest 重試 → applied。

**2026-10-04 本機 ask 規則：** 6.7e 在 `.claude/settings.local.json` 對本入口加的 8 條 `permissions.ask` 已依使用者明說拿掉（`record_trade.py` 的 8 條保留）。
本入口回到 step 3 表格寫的狀態：落在本機既有的寬鬆放行之下，補償控制是四道檢查＋核准戳記＋`complete-ra` 比對戳記；授權載體仍是使用者在對話中對 pq2 的 `go`。

### 入圖收尾
```powershell
& '.venv\Scripts\python.exe' scripts\commit_pending_intake.py --status | --dry-run
& '.venv\Scripts\python.exe' scripts\commit_pending_intake.py      # 每 action 一 commit、整批一 push
```

### SourceDoc 欄位更正（2026-10-03 Phase 6 Step 6.3d：`origin_entity` 進同步欄位）
```powershell
& '.venv\Scripts\python.exe' loader\migrate_sourcedoc_json_section.py --corrections loader\manifests\sourcedoc-origin-20261003.json            # dry-run：計畫＋證據等級會變的邊
& '.venv\Scripts\python.exe' loader\migrate_sourcedoc_json_section.py --corrections loader\manifests\sourcedoc-origin-20261003.json --apply --pq2 <N>   # 使用者 go 之後
```
同步欄位只有一份（`loader.sourcedoc_sync.FIELDS`＝section／title／origin_entity；圖那一側的查詢 `GRAPH_CYPHER` 也住那裡，audit 與健康審查共用）。
更正 manifest 每筆宣告 doc_id／field／before／after／why／source；apply 前核對每份抽取檔（base＋addendum）與圖上現值都等於 before，
pq2 項的 ref_id 要逐字等於 manifest 的 `pq2_ref`；JSON 先改（綁收據的舊版歸檔）、圖 compare-and-set、最後重跑一致性核對（不一致 exit 3）。
sandbox impact review：互動專用（不進 rules／daily）；與既有 `--apply-graph` 同一個寫入面（`SourceDoc` 的同步欄位）與同一套編號核對＋writer lock，沒有新增 capability。

### 身分清理遷移（2026-10-03 Phase 6 Step 6.2：OpenLight 合併、nava 退役）
```powershell
& '.venv\Scripts\python.exe' loader\migrate_identity_cleanup.py                 # dry-run（唯讀；印計畫 JSON：抽取檔逐項改動、名冊 diff、入圖副作用、證據等級會變的邊、活的引用）
& '.venv\Scripts\python.exe' loader\migrate_identity_cleanup.py --apply --pq2 <N> --backup-dir library\private\backups\<name>   # 使用者對 [N] go 之後
```
manifest 住 `loader/manifests/identity-cleanup-20261003.json`（宣告式：每個決定附理由與一手原文；`pq2_ref` 是 pq2 項的 `ref_id`）。
`--apply` 的順序：pq2 編號核對（存在、未結案、`manual`、`ref_id`＝`pq2_ref`）→ backup-dir 的 `neo4j_export.json` 非空且 counts 自洽 →
重算計畫、改後抽取檔重載的入圖副作用必須為 0 → **先寫圖**（管理員憑證：scoped 重載、刪舊 id 的 assertion 與節點、重投影）→ 再寫抽取檔
（舊版歸檔 `extractions/superseded/`）與名冊 → 對真的圖逐條重算證據等級，必須等於 dry-run 的預告 → 結果寫 `…result.json`。
**Neo4j 回 Forbidden 就停下問使用者，不換憑證重試。** 事前匯出：`scripts/backup_private.py` 的 `export_neo4j_payload()` 寫進 backup-dir。

**sandbox impact review 五步（新增 `loader/migrate_identity_cleanup.py`；`scripts/prepare_research_action.py` 多一次唯讀查圖）：**

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | 遷移工具：dry-run 只讀（`NEO4J_*` 的 READ session、讀 `extractions/`、名冊、四份 authority 檔找活的引用）；`--apply` 寫 Neo4j（管理員憑證，與既有 `migrate_*.py` 同）、兩份抽取檔、`extractions/superseded/` 歸檔、`config/company_identity.json`、`loader/manifests/…result.json`。prepare：多一個 READ session（routine 憑證，原本就為同 URL 檢查開過），只跑 MATCH；寫入面不變（RA 紀錄多一個收據欄位）。都不連外網、不 Git。 |
| **2 skill／prompt／本檔** | 本節；上面 prepare 那一段；`docs/ARCHITECTURE.md` 不需改（遷移工具是一次性）。skill 不必改：RA 的 packet 是 server 端 render，skill 照舊「把 packet 原文給使用者」。 |
| **3 最窄 rule** | **沒有新增任何 rule**：兩者都是互動專用——不進 `.codex/rules`、不進 daily 固定步驟、不進 `.claude/settings.json` 的 allow。遷移工具的補償控制是 pq2 編號核對＋事前匯出＋writer lock＋副作用 0 才寫＋寫後逐條重算。 |
| **4 permission contract test** | `tests/test_identity_cleanup.py`（編號核對、備份核對、`--apply` 缺參數是用法錯誤、照抄後副作用 0／不照抄有副作用）；`tests/test_research_actions.py::test_prepare_reads_the_graph_read_only_and_never_publishes`（假 driver 擋任何寫入 Cypher）與讀不到圖印「無法核對」。 |
| **5 端到端 smoke** | 真資料只跑 dry-run（2026-10-03：8 條證據等級變動，與 baseline §3 的模擬相同；兩份檔照抄後副作用 0；什麼都沒寫——`git status` 與圖都不變）。`--apply` 在 pq2 go 之後跑。 |

### Skill 轉接層
```powershell
& '.venv\Scripts\python.exe' scripts\sync_agent_skills.py           # 新增 skill 或改 name/description 後
& '.venv\Scripts\python.exe' scripts\sync_agent_skills.py --check   # 交接前驗證兩端無漂移
```

### 佇列段序（2026-09-09）

「有工作存在」的每一種狀態都必須指得出 consumer；段序是封閉字彙，住
`engine_b/queue_segments.py`（段 0 pending 分流 → 段 1 fired 消化 → ~~段 2 reassess 維護~~（2026-09-22 退役） → 段 3
已核准工單 → 段 4 triaged_go → 段 5 forward view backlog → 段 6 覆蓋缺口 → 段 7 主動輪詢）。
機械段（fired 重排、pq2 翻醒）**不吃** `drain_limit_per_run`；研究段共用它。

```powershell
& '.venv\Scripts\python.exe' -m audit invariants --only QueueSegments   # 每段幾筆；分不到段的狀態 FAIL（＝新工作類型沒有 consumer）
& '.venv\Scripts\python.exe' -m engine_b.cli consume-fired             # 段 1
& '.venv\Scripts\python.exe' -m engine_b.todo sync                     # 段 1 的 pq2 型（順便同步待辦池）
& '.venv\Scripts\python.exe' -m engine_b.todo standing-go --run        # 段 2b（常規授權；互動限定，daily 採用歸 P5）
& '.venv\Scripts\python.exe' -m engine_b.cli drain --limit 12          # 段 3–4（首行印段 0–1 計數器＋段 5 一行）
& '.venv\Scripts\python.exe' -m webapp status                          # 段 5 的完整版：每檔閉環（到終局幾檔、下一檔是誰、為什麼）
```

段 5 的工單與下一檔選取住 `alpha/closure.py`（`NEXT_PICK_RULE` 五條依序比：第一條是「使用者沒有明示 defer」，倒數第二條「已有基期觀測」只破平手；深度優先由 skill 執行）。
閉環母體由 `closure.population_for` 逐檔判（2026-10-07 Phase 7 Step 7.0g）：非倍率檔與 90 天內查過的「邊緣沒座位」檔不排、逐檔列名附理由；
`python -m webapp closure-gate` 每輪另印資料檢查（股數、營收量級、同日多筆生效）——母體是全部個股頁，不跟閉環走。

新增一種工作狀態時：先在 `queue_segments.py` 登記它屬於哪一段、誰來取，再寫產生它的程式——
反過來做，`QueueSegments` 會在第一筆資料出現當天變紅，那是設計，不是誤報。

### Event Watch（等待事件統一 registry，2026-08-31）

所有「以後要回來看」的等待條件住 `library/leads/event_watches.json`
（模組 `engine_b/event_watch.py`，設計見
`docs/brainstorms/2026-08-31-event-watch-module-requirements.md`）。
**2026-08-31（[321]）起追源 backlog 也在裡面**——等待只有一個入口，三種去處：
待辦編號（`wake_pq2`）、假設對照（`hypothesis_ref`）、追源線索排回 pq1（`wake_lead`）。

追源線索在 `advance(..., "parked")` 當下由 `ensure_trace_watch()` 自動建 watch 並取得
到期日（預設 120 天＝一個財報週期＋緩衝，`config/event_watch.json` 的 `trace_ttl_days`
可調）。查「被動層救不了、需要人動手」的：

```powershell
& '.venv\Scripts\python.exe' -m engine_b.cli trace-backlog --needs-attention
```

`wake_state` 四種：`watching`（有事件在等）／`stalled`（具名標的已全部觸發過一輪，
靠到期或主動輪詢救）／`expired`（到期；追源型由 daily 轉終局 `watch_expired` 並計數，Phase 1 A3）／`unwatched`（沒有任何
機制在等它，唯一真正的黑洞）。

⚠ **測試必須隔離 registry。** `leads.advance(..., "parked")` 會寫真實 registry，
而寫錯不會報錯、只會靜默污染（實作當天就先中了一次：用假 lead 觸發了 3 個真 watch）。
`tests/conftest.py` 有 autouse fixture 把 `WATCHES_PATH` 導向暫存檔；新增測試不要繞過它。

```powershell
& '.venv\Scripts\python.exe' -m engine_b.event_watch list        # 全部 watch＋計數器
& '.venv\Scripts\python.exe' -m engine_b.event_watch sweep       # 互動版 T2：本輪該查的 K 個（agent 拿 query hint 去 WebSearch）
& '.venv\Scripts\python.exe' -m engine_b.event_watch sweep --mark-checked   # 查完標記
& '.venv\Scripts\python.exe' -m engine_b.watch_poll queue        # daily 的 T2 查到、待判定的命中（標題、網址、模型摘要、判定命令）
& '.venv\Scripts\python.exe' -m engine_b.watch_poll judge <watch_id> --url <網址> --touches yes --note "…" --quote "文件逐字"
& '.venv\Scripts\python.exe' -m engine_b.watch_poll judge <watch_id> --url <網址> --touches no --note "為什麼無關"
& '.venv\Scripts\python.exe' -m engine_b.event_watch add --kind entity_filing_signal --wake-pq2 <N> --expires YYYY-MM-DD --entities "co:x,TICK" [--poll --query-hint "..."]
```

- T0（新 tier-1 PASS lead 比對具名標的）與 T1（until 日期）在每次 `todo sync` 自動檢查；
  fired watch 把 pq2 項的 waiting_on 翻回「等你決定」＋`watch_wake` 稽核，**不自動 go**。
- T2 力度旋鈕在 `config/event_watch.json`：`sweep_budget_per_run`（每天最多查幾條，daily 與互動 sweep 共用；
  2026-10-06 由 2 放寬到 20）、`min_recheck_days`（同一條至少隔幾天再查）、`poll_hits_per_watch`（每條每輪最多掛幾則）。
  `sweep_budget_per_run` 調 0 或 `enabled=false`＝退回純被動，系統照常運作。
- **T2 的歷史（2026-10-06 補記）**：2026-08-31 起由 Codex daily agent 無人值守跑 sweep；2026-09-24（Phase 1 Step 1.2a）
  換成 Windows daily 時 sweep 刻意不列、改成「互動 session 跑」，之後沒有任何 skill 叫人跑它，心跳也拿掉了「本輪該查」。
  09-21 之後兩週沒人輪詢（Phase 7 cases.md），10-05 補跑時兩條在等的一手早已出現（NVDA 擔保 8-K 是 08-17，那則線索等了
  49 天才接回）。⚠ `last_checked` 每查一次就覆寫，registry 看不出空窗多長——歷史看 daily 的收據。
- **2026-10-06 起 daily ⑩d–⑩g 每天跑 T2**（`engine_b/watch_poll.py`）：挑法與互動 sweep 同一份；`claude -p` 只開
  WebSearch（與雷達同一組 argv），**每條等待一次呼叫**；程式驗證「回答出自負責這條的那次呼叫」「回報的查詢詞是那次真的送出的」
  「網址是那次拿到的」後，**只記查過、只把命中掛在那條等待上，不改狀態、不寫 lead**（歸屬按次不按整輪：整輪共用時 B 照抄 A
  也會被記成查過——R2 條件 1）。判定只在互動（`watch_poll queue` → `judge`）：觸及＝叫醒那條等待（`woken_by.kind=poll_hit`），
  之後照喚醒目標走既有的路（追源線索 `consume-fired` 排回 pq1、pq2 型 `todo sync` 翻回球在你、假設型進段 0b）；無關＝只記判定。
  收據 `library/private/heartbeat/watch_poll_<日期>.json`。
- 心跳段 3「T2 輪詢」一行：本輪查了幾條、新命中幾則、拒收（逐項）、**命中待檢 N**、可輪詢／該查／最後一次。有該查的、卻超過
  `min_recheck_days` 沒有任何一次輪詢就粗體並進 Discord 摘要行；命中待檢超過兩週沒人判定，`audit invariants` 的 QueueLiveness 亮紅。
- 給 pq2 項設等待時：能結構化的一律建 watch（散文 `--trigger` 只給人讀）；
  `expires` 必填，過期自動歸檔留稽核。

### 截圖假設層（hypothesis overlay，2026-08-31）

追不到原檔的 lead（B/C 類，見截圖 brainstorm）不再只是 park——結構化成假設，
物理隔離於圖外（`library/leads/hypotheses.json`，模組 `engine_b/hypotheses.py`）：

```powershell
& '.venv\Scripts\python.exe' -m engine_b.hypotheses question <watch_id>  # 唯讀，查已喚醒的單題
& '.venv\Scripts\python.exe' -m engine_b.hypotheses list                 # 會寫回過期狀態，勿作唯讀查詢
& '.venv\Scripts\python.exe' -m engine_b.hypotheses add <payload.json>    # 欄位見 add_hypothesis docstring
& '.venv\Scripts\python.exe' -m engine_b.hypotheses verify <hy_id> --outcome hit|miss --receipt "doc:<一手 doc_id>"
& '.venv\Scripts\python.exe' -m query.bottleneck --what-if               # 全部 active 假設疊加，輸出純結構排序 diff
& '.venv\Scripts\python.exe' -m query.bottleneck --what-if hy_0001_...   # 指定假設
```

- **唯一消費入口是 `--what-if`**：只比純結構排序（「若為真」問的是真值不是證據）；
  名次有動＝值得追平行證據（B1 免費一手／B2 fact-check watch），沒動＝安心 park。
- 假設**永不**進 evidence 分級、L8 計數、assessment refs、預設排序；入圖唯一路徑仍是
  一手 admission。`verify --outcome` 同步記帳號級 credibility（`source_credibility`
  ledger）——匿名帳號連續命中會浮出來，連續失敗自動降權。
- `event_watch add --wake-hypothesis` 以 `hypothesis_ref` 連回假設。研究待辦列出等待編號後，用 `question` 讀原題。
  事實查核另看觸發文件和 `fact`。日期提醒可以沒有這兩樣，照原題查一手。題文留在本機。
  假設到期和等待回查是兩件事。查詢顯示原登記狀態及假設期限，不歸檔、不代判、不收掉等待。
  等待未醒、指向其他工作、原題缺失或不唯一時，回原等待核對，未核留待辦。

### Addendum extraction 的 edge id 陷阱（2026-08-30 實測）

**Addendum（重用既有 doc_id 的補充 extraction）裡的 edge id 絕不可重用 `e1`、`e2` 這類原檔已用的 id。**
EdgeAssertion 的全域 id＝`doc_id + edge id`——同名會 MERGE 覆寫原檔的 assertion，讓原本的
canonical 邊失去 assertion backing，`loader.edge_resolution project` 會以
`relationships_without_assertions` fail closed（2026-08-30 一次撞出 21 條 orphan）。

- 規則：addendum 的 edge id 用檔案唯一前綴（如 `cov3_1`、`sole1`）。
- 修復程序（如已撞上）：①把 addendum 的 edge id 改唯一；②重載**原始** extraction 檔還原被覆寫的
  assertion；③重載修正後的 addendum；④重跑 `python -m loader.edge_resolution project`。
- 同理 source id：addendum 引用原檔 source（如 `..._s1`）是刻意共用、安全；但**新增** quote 時
  source id 也要避開原檔已用的編號。
- **addendum 的 `source_doc` 必須與母文件逐字相同的兩欄：`title`（母文件標題，不加「——addendum」字樣）與
  `section`（2026-10-01 Phase 4 Step 4.2e）。** SourceDoc 每次載入都以那一份 JSON 直接覆寫（loader 契約：一手優先），
  所以誰最後載入誰的值就蓋上圖；addendum 的說明寫進 `_note`，不寫進 title。不一致會出現在健康審查「SourceDoc 與
  抽取 JSON」與 `python -m audit invariants` 的 `SourceDocSync`。修復程序：**以抽取 JSON 為準重載**——先讓所有
  抽取檔對齊（`python loader/migrate_sourcedoc_json_section.py` dry-run → `--apply-json`；只動這兩欄、綁收據的
  舊版先歸檔到 `extractions/superseded/`），圖上落後的值再經 pq2 核准後 `--apply-graph --pq2 <N>` 對齊（或重載）。
  ⚠ 不要在圖上直接改 section／title 而不改 JSON——那正是「只存在圖上、重建就消失」的來源（L10）。

---

## 環境變數

| 用途 | 變數 |
|------|------|
| Engine A 讀寫 | `NEO4J_URI`、`NEO4J_USER`、`NEO4J_PASSWORD`、可選 `NEO4J_DATABASE` |
| Engine A 決策唯讀（**不得 fallback 到可寫帳號**） | `NEO4J_DECISION_READER_USER`、`NEO4J_DECISION_READER_PASSWORD` |
| Live holdings | `GSHEETS_SERVICE_ACCOUNT_JSON`、`GSHEETS_SPREADSHEET_ID`、可選 `GSHEETS_SHEET_NAME` |
| X harvest（**只放本機**） | `X_BEARER_TOKEN` |
| Engine C Postgres（可選，預設 SQLite） | `POSTGRES_HOST`／`POSTGRES_DSN` |
| Daily Brief outbound Discord Forum（**只放本機**） | `NOTIFY_DISCORD_WEBHOOK_URL`、可選 `NOTIFY_DISCORD_TAG_USER_ID`、`NOTIFY_CHANNEL_ALIAS`、`NOTIFY_CONTENT_CLASS`、`NOTIFY_MAX_ATTEMPTS`、`NOTIFY_TIMEOUT_SECONDS` |

Sheet 的 credential scope 分兩種：日常全部走 `SCOPES`（`spreadsheets.readonly`），
只有 `scripts/record_trade.py --apply` 會走 `WRITE_SCOPES`（`spreadsheets`）。
這個分離讓 daily brief、beta snapshot、Engine D 等流程不會持有可寫 token。

Sheet adapter 的標準輸出是 `ticker`、`shares`、`currency`、`market_value_base`、`nav_base`、`base_currency`；可直接提供完整標準欄位，或以逐列 mark-to-market `market_usd` 安全正規化成 USD NAV。**禁止退回 `avg_cost` 或 `market_twd` 猜值。**

Price／FX 預設 yfinance（無 API key）。非同幣 FX 缺失或方向不符一律 fail closed。

⚠ **2026-09-24（Phase 1 Step 1.3）起本段是歷史：`.codex/rules` 已清為 0 條，Codex 不在任何無人值守步驟裡**（無人值守只剩 Windows daily，見「Daily」節）。下面保留原文，因為「文字存在不等於 rule 生效」那條教訓仍然適用於任何 rules 檔。

Codex standalone scheduled task 會沿用 legacy `workspace-write` sandbox，因此 project permission profile 不作 Daily authority。唯一升權來源是 `.codex/rules/stockbot-automations.rules` 的十四個（2026-09-22 Step 0a.1 起 12 個）窄 fixed entry：harvest、Engine C ETL、Alpha purity snapshot、Beta snapshot、pending priority list、catalyst watch、Alpha outcome snapshot、~~decision today~~（2026-09-22 退役）、todo sync、todo ~~reassess-stale~~（2026-09-22 退役）、todo standing-go、Discord publisher、APP materialize、基期實績 XBRL 補值，第一次呼叫就用 `require_escalated` 命中各自 exact outside-sandbox rule；不先失敗再升權重補跑，也不放行任意 Python、PowerShell、Git 或 working tree。state finalizer 只碰 workspace 內本機檔案，刻意不進 rules。修改 rules 後須讓 Codex 重新載入設定；但在要求重啟前先確認 exact rule **確實存在、而且整份檔載入得起來**——重啟不能修復漏寫的 rule，**也不能修復語法錯誤**。

⚠ **文字存在不等於 rule 生效（2026-09-10 事故）。** 一段 Python 式的隱式字串串接不是合法 Starlark，整份 allowlist 因此**完全沒有載入**，二十條 fixed entry 全部落回 Auto-review；而本檔各節慣用的 `Select-String`「字串在不在檔裡」查證**全部是綠的**，因為它們驗的是文字不是載入。唯一算數的查證是拿產品自己的 parser 跑一次（decision 應為 `allow`；整份檔壞掉時它會直接報 parse error）：

```powershell
codex execpolicy check --rules .codex\rules\stockbot-automations.rules `
  -- .venv\Scripts\python.exe -m engine_b.todo standing-go
```

`tests/test_codex_daily_permissions.py` 已把**十四條 prefix 全部**與相鄰禁止動詞接上這支 parser（`ALLOWED_PREFIXES` 是 fixed entry 數量的唯一權威）。⚠ 它只在真的找不到 Codex CLI 時 skip——**恆 skip 的測試與恆綠的測試同形**，所以 `_codex_binary()` 除了 PATH 也會問 app bundle 的安裝點。

**Triage classification surface impact（2026-08-27）：** `engine_b.cli triage` 新增的分類參數只會
atomic 寫本機 `library/leads/pending_leads.json`；`classification-health` 只讀同檔並以 exit 2
回報 active 缺口；互動 migration `scripts/backfill_lead_classification.py --from-json ... --apply`
也只寫同一本機 authority。三者都不讀 credential／private authority、不呼叫 OS security API、
不連網、不碰 `.git`，所以留在 `workspace-write` sandbox，**不新增 unattended rule**。既有
`engine_b.cli drain` 仍只用原 fixed entry 讀 Decision／Sheet／Neo4j context；新增的
`withheld_unclassified_lead` 是本機 validation，沒有新增 capability 或副作用。

**`engine_b.cli triage --classified-by` 的 sandbox impact review 五步（2026-10-01 Phase 4 Step 4.5b）：**

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | 與既有 `triage` 同一個寫入：atomic 寫本機 `library/leads/pending_leads.json` 的 `triage.classification.classified_by`（封閉字彙 `engine_b.leads.CLASSIFIED_BY`，argparse 與函式兩層都拒收未登記值）。不讀 credential／private authority、不連網、不碰 `.git`、不開子行程。配套的 refs 鍵 `graph_walk_subject`／`graph_walk_as_of` 走既有 `annotate`（登記在 `config/lead_ref_keys.json`）。 |
| **2 skill／prompt／本檔** | `skills/research-drain/SKILL.md` 段 4 ②（register → annotate → triage `--classified-by interactive:graph_walk`）；本節與上面的 Leads 指令表。 |
| **3 最窄 rule** | **互動專用，沒有新增任何 rule**：daily 走的是 `triage-apply`（分類層），不是 `triage`；`.codex/rules` 與 daily 固定步驟都不含 `--classified-by`。落在本機既有的 `Bash(python *)` 之下，補償控制＝封閉字彙＋心跳把互動 triage 另計（「分類層上次成功」不算它、另印「互動 triage N 則」，pq1 行印「其中互動起的研究 lead N」）。 |
| **4 permission contract test** | `tests/test_engine_b_cli.py::test_graph_walk_research_mints_a_lead_and_triages_it_as_interactive`（未登記值 exit 2）、`tests/test_engine_b_leads.py` 三條（預設值、封閉字彙、佇列段分開計）、`tests/test_company_onboard_skill.py::test_research_drain_graph_walk_lines_parse_with_the_real_cli`（skill 的三行指令拿真 parser 解析）。 |
| **5 端到端 smoke** | 夾具版由 register → annotate → triage → 讀回 refs 與 `classified_by` 跑通（同上第一條測試）；真資料不跑（鑄 lead 只在 Step 4.8 研究啟動時）。 |

**2026-10-02 Phase 5 Step 5.1（#34）增補：字彙多一個值 `interactive:directed`**（使用者點名或 plan 指定題目起的互動研究，不是走圖命中）。
五步逐條對照：①path／side effect／capability 不變（同一個寫入、同一個欄位，只是封閉字彙多一個值）；②skill：`skills/research-drain/SKILL.md` 段 4 ② 補一句點名研究用這個值，本節與上面的指令表同步；
③rule 不變（互動專用、不進任何無人值守 allowlist；daily 的 `triage-apply` 不帶 `--classified-by`）；補償控制照舊——心跳的「互動 triage N 則」與「其中互動起的研究 lead N」都以 `interactive:` 前綴計，新值自動分開計；
④測試：`tests/test_engine_b_leads.py::test_directed_research_is_its_own_classifier_not_a_graph_walk_hit`（新值收、三個同義詞擋）、佇列段分開計那條補新值、
`tests/test_engine_b_cli.py::test_directed_research_triages_as_interactive_directed_through_the_cli`、`tests/test_heartbeat.py` 分類層那條補新值；⑤夾具 smoke 同上；真資料不跑。
既有 cw_dfb 那則（來源 `directed:phase4-plan-4.8`、標 `interactive:graph_walk`）與三則 `directed:sub_backfill`（標成預設的 `triage_semantic_v1`）**不改寫**——lead registry 是 authority，改資料走 pq2（plan §14）。

### Sandbox／private authority 排錯

`workspace-write` 只保證普通 workspace path 操作；它不自動授予 Windows ACL inspection、credential、network、child process 或 `.git` 能力。`library/private/` 是 repo 內的 ignored enclave，但 `storage.relational.initialize_private_root()`／`validate_private_destination()` 會先執行 owner-only 驗證，因此開啟 Decision Store／Engine C／notification outbox 仍可能跨 capability boundary。

遇到 `PrivateStorageVerificationUnavailable`／`access_blocked` 時依序檢查：

1. 記下完整 interpreter、module／script、subcommand 與參數前綴；不可只寫「Python 被擋」。
2. 用 `rg` 在 `.codex/rules/`、canonical skill 與 cron prompt 查同一個 exact command；skill 有命令而 rules 沒有，就是 integration gap。
3. 區分 `verification.status=unavailable` 與 `invalid`：前者先查 sandbox capability，後者才代表 ACL 判準沒通過。
4. 新增或改名 unattended command 時，同一 commit 更新 rule、skill／prompt、本文與 permission test；測試要同時斷言相鄰高權限動詞仍未放行。
5. 用 scheduled task 相同的 `workspace-write`＋首次 `require_escalated` exact command 做 smoke test。只有 rule 已存在但載入版本仍舊時才需要重啟。

Research Action prepare 的固定入口是 `.venv\Scripts\python.exe scripts\prepare_research_action.py --action-file library\leads\action_drafts\<lead>.json`。draft 目錄已 ignore；CLI 只接受該目錄下的 JSON，重跑 server-side validation 並寫 private staging，不 apply、不寫 Neo4j。**它會唯讀查圖**：同 URL 多段檢查（既有），以及 2026-10-03（Phase 6 Step 6.2d）起的入圖副作用核對——READ session 比對本包要 MERGE 的節點與 SourceDoc 的現值，收據存在 RA 紀錄的 `merge_side_effect_check`、packet 印「入圖副作用」一節（會被覆寫的節點欄位、別名聯集、SourceDoc 欄位衝突與日期倒退）；讀不到圖記 `upstream_unavailable`（印「副作用無法核對」，不是「無副作用」）。只印、不放閘。**先加 `--dry-run` 跑一次**（2026-10-17，Phase 7 failure log #3 修後殘留）：同一串檢查照跑（同 URL 多段、主詞具名、入圖副作用與證據等級預告），印出和 packet 同一個函式組的「入圖副作用」，但不取 store 鎖、不寫 staging、不配 action id——sync 不會為它鑄號；不能和 `--supersedes` 一起用；乾淨再拿掉 `--dry-run` 正式 prepare（只跑一次）。走更正走廊時，舊的邊與引文逐字保留、節點宣告照圖上現值（照字面重放舊抽取的節點宣告會把之後別份文件改過的屬性改回去——failure log #67）。`engine_b.cli list --by-priority` 與 `drain` 在 default store 讀不到 Decision／Sheet／Neo4j context 時 exit 2，不再把持股 silently 降成空集合。

Daily Brief 通知由 `.venv\Scripts\python.exe scripts\publish_daily_brief.py --brief-file <private-brief.md> --summary "..."` 發送；
Codex 與本機 Claude Code 共用同一支 publisher。它只接受 stdin／私有 brief 檔，不提供 Discord inbound
command surface。Forum publisher 每日建立一個討論串，`library/private/notifications/outbox.db` 保存 digest/channel 去重、thread ID 與 delivery receipt；
通知錯誤是 best-effort，不得阻斷 routine。Windows PowerShell 5.1 的 `$OutputEncoding` 預設是 ASCII，含中文的
brief 不可直接用 `Get-Content | --stdin` 管線傳送；`--brief-file` 會由 Python 直接以 UTF-8 讀取。Webhook secret 不得輸出或進 Git。

---

## X／EDGAR harvest 細節

**X API 是主來源**（`crons/harvest_leads.py` 的 `harvest_x`）。曾經的「SubStack RSS 就夠」前提已被推翻：該 feed 至今只有 1 篇 2026-05-19 舊文，但本人在 X 極度活躍（[@aleabitoreddit](https://x.com/aleabitoreddit)，顯示名 Serenity）。substack feed 已於 2026-07-25 移除。

**成本模型（2026-02 起 pay-per-use）：** 約 $0.005/則、按回傳貼文數計費、無月費下限。控制組合：`since_id` 增量、`exclude=replies,retweets`、`max_posts_per_run` 單輪硬上限、`max_results` page size、`user_id` 快取。實測首抓 23 則 $0.115；立即重跑 0 則 $0.000。日常估 $1–2/月。

**內容保存：** tracked lead 存單行可搜尋全文 `title` 與保留換行的 `raw_text`；API 同回應請求 `note_tweet` 與 `attachments.media_keys` expansion，media metadata 隨 lead 保存，預覽快取至 ignored `library/private/lead_media/`。harvest 不做 OCR。舊 lead 可用 `--refresh-x-lead <lead_id>` 精準回填，不做全量昂貴 backfill。

**歷史回補：** `--backfill-x-handle` 以 RFC3339 time window ＋ pagination token ＋ `max_posts` 成本硬上限；可納入 replies，且**不得推進 daily `since_id`**。

**⚠ 只在本機跑。** 任何 cloud fallback 都不得抓 X，避免重複計費與擴大計費憑證 blast radius。

**Daily 分頁與成本上限：** `max_results` 是 page size（預設 25），`max_posts_per_run` 是單輪成本硬上限（預設 200）。超過單輪上限時保存 `x_pagination_*` checkpoint，下次 scheduled run 從相同 frozen `since_id`＋pagination token 續抓；最後一頁完成前不推進 durable `since_id`，避免長時間未跑後永久漏掉中間批次。

**來源存取防漏：** harvest 第一次呼叫即走 fixed-entry exact rule。rule 未匹配、升權限被拒或 sandbox／proxy 回 `access_blocked` 時，保存 bounded `failure_class` 並 fail closed；不得用更寬 rule 或手動 replay 事後補跑。權限正確後的暫時性 transport error，只允許命令內既有 bounded、idempotent retry 作最後一步，不重跑整個 Daily／已 checkpoint 工作；用盡後保留 failure。`blocked` 永遠不等於「零筆新資料」或 `no_result`，後續新一輪同來源成功才算 recovered。

---

## 非美股 filing 抓取（台股 MOPS／瑞典 MFN／英國 RNS／日股 TDnet）

⚠ **要查分部附註（IFRS 8）就抓財報，不要抓股東會年報**（2026-09-04 實測）。
MOPS 的 `t57sb01` 分兩區，`mtype` 決定查哪一區：

| `--kind` | MOPS 區（`mtype`） | 內容 |
|---|---|---|
| `annual_report`／`meeting_*` | `F` 股東會相關 | 股東會年報、議事手冊、議事錄——**不含財務報表附註** |
| `consolidated_financial_statement` | `A` 財報 | IFRSs 合併財報（含「十四、部門資訊」） |
| `separate_financial_statement` | `A` 財報 | IFRSs 個別財報（無子公司者用這個） |

```powershell
& '.venv\Scripts\python.exe' fetchers\mops.py --co-id 3363 --year 115 `
    --kind consolidated_financial_statement --list
```

**事發：** 3081 的股東會年報 112 頁／281,784 字，`部門`／`IFRS 8` 命中 0 次，於是被記成
「單一部門公司」——但那份文件 `Independent Auditor` 也是 0 次，**它根本不含財報附註**。
改抓 `mtype=A` 後，附註逐字寫著「歸屬為單一報導部門」。結論相同，但**這次是證據**。

⚠ 下載端的 `mtype` 必須與列檔時相同，否則 MOPS 不回下載路徑；舊版寫死 `F`，
錯誤訊息卻說「檔名可能有誤，或該文件已下架」——**檔名其實是對的**（L12 一表兩義）。

**Sandbox impact review（2026-09-04）：** 本次只新增 `--kind` 的兩個選項與內部
`mtype` 對照，**未新增 CLI 名稱、未新增網路主機、未碰 credential／private authority**；
`.codex/rules` 的 `fetchers\mops.py` 是 prefix rule，涵蓋新參數，**十六條 entry 數量未變**。


**台股：`fetchers/mops.py`**（互動式入口，**未加入任何 unattended routine**）。

```bash
python -m fetchers.mops --co-id 3081 --list                 # 先看有哪些文件
python -m fetchers.mops --co-id 3081 --kind annual_report   # 抓年報（預設只取最新修訂）
python -m fetchers.mops --co-id 4971 --kind annual_report --all-revisions
```

輸出與 `edgar.py` 一致：`library/raw/{doc_id}.txt` ＋ `.meta.json`。
年報「營運概況」含最近二年度占進（銷）貨總額 10% 以上之客戶——台股客戶集中度的一手來源。
2026-09-17 起 meta 帶 `published_at`（MOPS 列表「上傳時間」民國轉西元，對照組 `mops_3363` 115/05/07 → 2026-05-07）、
`published_at_method=filing_metadata`、`published_at_basis`、`retrieved_at`；上傳時間解析不到就留 null 並印出來，**不用抓取日冒充**。
⚠ 沒有子公司的公司只申報「IFRSs個別財報」（實測聯亞 3081 的 114／115 年財報區合併財報 0 份）——`--kind consolidated_financial_statement`
會得到「本公司未申報此類」，照訊息換 `separate_financial_statement`，那不是查無文件。

**⚠ 不要改抓公司 IR 網站。** 多數台廠年報 PDF 連結是動態載入，靜態抓取只拿得到零散附件
（2026-08-28 實測聯亞只取得「前十大股東關係表」，一度被誤判成「可抽文字為 0」）。

fetcher 已封裝的**五個**坑，自己刻之前先讀 `fetchers/mops.py` 的 docstring：
① 兩段式下載（`step=9` 回的是 HTML，裡面才有帶時戳的一次性 PDF 路徑；直接猜
`/pdf/{filename}` 一律 404）；② 列表頁是 **big5**，不設 encoding 會拿到亂碼；
③ `--year` 是**民國查詢年度**而非資料年度，查 115 回的是 114 年度年報；
④ 同年度可能有多份修訂（原始版 F04 ／股東會後修訂本 F11），共用 doc_id 會**靜默覆蓋**，
預設只取最新並印出略過訊息。

⑤ **PDF 會吐出 CJK 相容表意文字（U+F900–U+FAFF）**（2026-09-17 實測）。它們與正常字
**視覺完全相同**但碼位不同——4971 年報 50 個、4979 年報 126 個，「系列原料」的「列」是
U+F99C 而不是 U+5217。後果是逐字引用比對、`grep`、入圖前的 quote 核對**全部靜默失敗**，
而失敗長得像「年報沒寫這句」。`pdf_to_text` 已對輸出做 **NFC** 正規化（相容表意文字有
canonical decomposition，NFC 會映射回標準碼位；**刻意不用 NFKC**——它會把財報表格的全形
數字改成半形，那樣「逐字引用」就不再逐字）。
⚠ **既有入庫檔不會自己修好**：`mops_4979_annual_report_2025` 與
`intelliepi_4971_annual_report_fy2025_20260827` 仍含相容字元（各 126／2 個），要清理必須
重抓並走 `supersedes_extraction_sha256` 更正走廊。查證：

```powershell
& '.venv\Scripts\python.exe' -c "from pathlib import Path;import glob;print([(p,sum(1 for c in Path(p).read_text(encoding='utf-8') if 0xF900<=ord(c)<=0xFAFF)) for p in glob.glob('library/raw/*.txt') if any(0xF900<=ord(c)<=0xFAFF for c in Path(p).read_text(encoding='utf-8'))])"
```

**瑞典（Nasdaq Stockholm／First North）：`fetchers/mfn.py`**（互動式入口，**未加入任何 unattended routine**；2026-09-17 Phase 1 Step 1.1）。

```bash
python -m fetchers.mfn --company sivers-semiconductors --list --match "Q2 2026"     # RSS 視窗內的公告（REG＝法定）
python -m fetchers.mfn --url https://mfn.se/cis/a/sivers-semiconductors/<headline-slug>-<id>   # 正文＋附件 PDF
python -m fetchers.mfn --company sivers-semiconductors --match "reports q2 2026" --latest
```

輸出與 `mops.py` 一致；附件 PDF（期中報告本體）各自成 `{doc_id}_att{N}`。三個坑：①瑞典文與英文各發一則、同一事件，
預設只取英文（`--lang all` 才兩則都抓）；②日期只認公告頁 JSON-LD `datePublished`（UTC，＝RSS pubDate），頁面的
`publish-date` 是當地時間，沒有 datePublished 就拒寫；③附件不在 RSS 裡，只掛在公告頁「Bifogade filer」，且原始 HTML
的 `<a>` 屬性跨行（第一次 smoke 就因此零附件）。⚠ 探到 404 先檢查 URL 是否被截斷（尾端要有 8 碼 id）。

**英國（LSE RNS，經 investegate 鏡像）：`fetchers/rns.py`**（互動式入口，**未加入任何 unattended routine**）。

```bash
python -m fetchers.rns --company IQE --list --match results          # 清單走 /company/IQE/announcements（AJAX）
python -m fetchers.rns --url https://www.investegate.co.uk/announcement/rns/iqe--iqe/<headline-slug>/<id>
python -m fetchers.rns --company IQE --match "FY 2025 Financial Results" --latest
```

四個坑：①公司頁 HTML 裡零筆公告，清單是 AJAX；②日期不在 metadata（JSON-LD 只是 WebPage），一手日期是 RNS 本體開頭
的 dateline（`IQE PLC / 28 May 2026`），清單另有日期＋時間，兩者都記進 `published_at_basis`；③「Summary by AI」不是一手，
只取 `news-window` 內的 RNS 本體；④站點會整段時間回 502（2026-09-16 晚間半小時）——5xx／timeout 印「站點暫時不可用」
並重試兩次，404 印「這則不存在」不重試，兩句話對應兩個下一步（等 vs 換 id）。
⚠ IQE 年報 PDF 的查核報告雙欄交錯、pdfplumber 也讀不出來；going concern 附註要抓**年度業績 RNS 全文**
（2026-05-28 `rns_iqe_9588930`，「2.2 Going concern」段完整可讀）——這才是該待辦卡住的真正原因。

**Sandbox impact review（2026-09-17，Phase 1 Step 1.1，兩支新抓取器）：** ①path／side effect／capability——只連
`mfn.se`、`mb.cision.com`、`investegate.co.uk`，無憑證、只寫 `library/raw/`、不碰 identity／ACL／private authority／`.git`；
②本節、`docs/ARCHITECTURE.md` §4、`skills/source-trace/SKILL.md` 路由行同 change 更新；③**不新增 unattended rule**
（fixed entry 維持二十條）——兩支都是互動式入口，smoke 只跑過一次，還沒累積到「daily 遇到 .ST／.L 就自動抓」的量測（INV-5）；
④`tests/test_codex_daily_permissions.py::test_fetchers_directory_is_not_broadly_allowed` 明確斷言 `fetchers\mfn.py`／
`fetchers\rns.py` **不在** allowlist；⑤端到端 smoke 以互動 session 跑（不是 scheduled task 的 sandbox——它們本來就不進排程）：
`mops_3081_separate_financial_statement_202602`（29 頁）、`mfn_sivers_semiconductors_6543505f`（＋附件 `_att1`）、
`rns_iqe_9588930`（50,894 字）三份落地，`published_at` 分別取 MOPS 上傳時間、JSON-LD datePublished、RNS dateline。

**日股：** 有価証券報告書走 EDINET，受注残高與決算數字走決算短信（TDnet）。
⚠ EDINET API v2 需 subscription key（未申請）；2026-08-28 實測改抓 TDnet 決算短信正本
即取得所需資料。尚未封裝成 fetcher。

**已納入 Daily（2026-08-28 完成 sandbox impact review）。** `fetchers\mops.py` 是第十六個
fixed entry，與 `edgar.py` 同構：無憑證、不碰 Windows identity／ACL、不寫 private authority、
不觸 `.git`，只把公開文件下載到 `library/raw/`。Daily pq1 遇到台股標的時直接以
`require_escalated` 命中該 exact rule。

### 基期實績 XBRL 補值（P7-a，2026-09-10 完成 sandbox impact review）

`scripts\backfill_fiscal_year_results.py` 已納入 Daily。五步結論：

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | 網路只連 `data.sec.gov`（companyfacts）與 `www.sec.gov`（company_tickers.json），與既有 `fetchers\edgar.py` **同一組主機、無憑證**。寫 Engine C SQLite 的 `manual_observations`（ignored private runtime）。不碰 `.git`、不碰 tracked 檔、不碰 Google Sheet、不連 Neo4j。 |
| **2 skill／prompt／本檔** | daily prompt 步驟 3 加一行（`--write`）；`skills/daily-brief/SKILL.md` 健康段加「寫入 W／跳過 S／拒寫 R」；本節。 |
| **3 最窄 rule** | `pattern=[".venv\\Scripts\\python.exe", "scripts\\backfill_fiscal_year_results.py"]`。**刻意只放行這一支**：同目錄的 `record_mechanical_observation.py` 接受任意 `--field`，它的 surface 是「registry 裡所有 mechanical 欄位」而不是一個。 |
| **4 permission contract test** | `test_xbrl_backfill_is_allowed_but_the_generic_observation_writer_is_not`（允許項＋三個相鄰禁止動詞）＋ `test_xbrl_backfill_can_only_write_one_mechanical_field`（斷言腳本內建那道閘門）。 |
| **5 端到端 smoke** | 見下。 |

**⚠ 這支能進 allowlist 的唯一理由是它只寫得了一個欄位，而那道閘門在腳本裡。**
`append_manual_observation` 本身**不擋** judgment 欄位（它只在 mechanical 時多驗數值是否可機械比對），
所以「只寫 mechanical」不能靠 `FIELD` 常數沒被改過——腳本啟動時查 `observation_fields` registry，
非 mechanical 直接 `exit 3`，且沒有任何 CLI 參數可以換掉欄位。放行與收緊必須同時發生（L15）。

**另外五道收緊**（都在 `fetchers/edgar_xbrl.py`，各有實測事故）：白名單 tag 歧異拒寫｜
只收 10-K／20-F 且期間 300–400 天｜單一計價單位不換算｜`source_filed_at` 取 accession 的
`filed` 日期（**不得用今天**，INV-6）｜基期超過 550 天拒寫。

**⚠ 非美股（25 檔）本支一律不碰**，記 `no_cik` 並列進報告。TWSE／EDINET／DART／KIND 各有各的
格式，硬套會在 `source_ref` 上造假——那正是 L11 記過的坑。

**⚠ `fetchers/` ~~不是整包放行。只有 `edgar.py` 與 `mops.py` 兩支公開文件下載器在列~~
（2026-09-17 Phase 2 Step 2.2 起改為**一支都不在列**）。** daily 的研究層關閉後，抓原文只
發生在互動 session，那兩支沒有任何無人值守呼叫端。同目錄的 `gsheets.py` 使用 Google service
account 憑證，屬 credential-bearing surface。
`tests/test_codex_daily_permissions.py::test_fetchers_directory_is_not_broadly_allowed`
會擋下把整個目錄、任一支或 `-m fetchers` 放行的寫法。要放行其中任何一支都必須另做一次
impact review。

### FX 觀測同步（2026-09-19 完成 sandbox impact review）

`scripts\sync_fx_observations.py` 是 Windows daily 的 ③（在 ⑱ 心跳之前，所以心跳當天讀得到最新狀態）。
~~由獨立 Windows 排程 `StockBotv2-FxSync` 每日 06:55 觸發~~——2026-09-24 Phase 1 Step 1.2a 併入 daily、2026-09-25 1.2b 刪除該工作；
下表是 2026-09-19 的 impact review 原文（第 3、5 列講的「獨立排程」即指那個已刪的工作）。

**它要消掉的失敗模式：** 消費端只接受與現價 `bar_date` 相差 ±3 天內的匯率觀測
（`alpha/fx.py::FX_AS_OF_TOLERANCE_DAYS`），而 2026-09-13 手抄的四筆每一筆的 `_note` 自己就寫著
「現價 bar_date 換了就要補新的一筆」——**沒有任何東西在補它**。實測 2026-09-19：過期 8 天，
6680.HK／HEXA-B.ST／XFAB.PA／XPEV 四檔（當時的）隱含報酬全部算不出來，而**它不會壞、不會報錯、測試不會紅**（估值鏈已於 2026-09-23 退役；FX 觀測的鮮度契約仍在，心跳照印）。

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | 網路只連 yfinance（`{base}{quote}=X` 日線），**與現價同一個 provider**——匯率用不同來源會讓「fair value 與現價是不是同一把尺」多一個無從核對的差。寫 Engine C SQLite 的 `manual_observations`（ignored private runtime）。不碰 `.git`、不碰 tracked 檔、不碰 Google Sheet、不連 Neo4j。 |
| **2 skill／prompt／本檔** | 本節；心跳段 1 已有常駐的 FX 新鮮度那一行（容忍窗 import `alpha.fx` 的 SSOT，不重寫那個 3）。 |
| **3 最窄 rule** | **不需要**——它跑在獨立 Windows 排程裡，不經 Codex，與心跳同一個理由（Codex 沒起來時它照跑）。`tests/test_fx_sync.py` 鎖「rules 的 `pattern=[...]` 不得出現 `sync_fx_observations`」。 |
| **4 permission contract test** | `tests/test_fx_sync.py` 5 條：registry 閘門會擋｜沒有任何 CLI 旗標換得掉欄位／作者／標的｜幣別對從 ledger 導出（**測行為不掃原始碼字串**）｜不在 Codex rules｜每一組都落在 written／skipped／failed（INV-3）。 |
| **5 端到端 smoke** | `schtasks /Run /TN StockBotv2-FxSync` 走真正的排程路徑實跑，`Last Result 0`；四筆寫入後四檔 readiness `blocked → ready`。 |

**⚠ 這支能進無人值守的唯一理由是它只寫得了一個欄位，而那道閘門在腳本裡。**
`fx_rate` 在 `engine_c/observation_fields.py` 是 `verifiability='mechanical'`，依 2026-09-04 定案
**不需要 pq2**；但「只寫 mechanical」不能靠 `FIELD` 這個常數沒被改過——腳本啟動時查 registry，
非 mechanical 或 `requires_user_approval` 一律 `exit 3`，**沒有任何 CLI 參數可以換掉欄位**。
放行與收緊必須同時發生（L15）。

**⚠ 幣別對從既有觀測導出，不手寫清單**（L16）：今天資料支持的就是已經有人建立過的那幾組。
**新標的的第一筆仍然是人工**——那時心跳段 1 會說「FX 觀測 N 檔」而那一檔不在裡面。
刻意不去猜「哪些標的可能需要匯率」（那要跑整條 view，而且會猜錯）。

```powershell
& '.venv\Scripts\python.exe' scripts\sync_fx_observations.py --dry-run   # 只印會寫什麼
& '.venv\Scripts\python.exe' scripts\sync_fx_observations.py             # 同步
Get-Content library\private\heartbeat\daily_run_<YYYY-MM-DD>.json          # 03_fx_sync 的 status／exit
```


### 台股月營收與重大訊息（Phase 6 / D15，2026-09-17 完成 sandbox impact review）

**兩件事的性質相反，所以落點也相反**——這是本節唯一要記住的判準：

| | 重大訊息 | 每月營收 |
|---|---|---|
| 來源只有多久 | 當日批次**只有前一營業日那一批**；歷史查詢逐公司逐月可查（2026-11-10 實測，#148） | 歷史頁按年月**永久可查** |
| 漏抓的後果 | ~~永久漏，補不回來~~ → 每日回補補回（2026-11-10 起，見下方「台股重訊回補」）；它是 lead，晚幾天到就晚幾天被讀 | 隨時 `--backfill` 補得回來（L10） |
| 落點 | **進 daily harvest**（走既有 `crons\harvest_leads.py` entry；回補在同一步） | **互動式入口**，不進無人值守 |
| 該補時誰說話 | harvest 的 `fetch_failed` 與回補那一行現形在心跳第 1 段 | 心跳第 1 段印「落後 N 個月」 |

```powershell
# 月營收（互動式；每月 11 日後跑一次 --sync 就跟得上）
& '.venv\Scripts\python.exe' -m engine_c.monthly_revenue --ticker 3081.TWO
& '.venv\Scripts\python.exe' -m engine_c.monthly_revenue --sync
& '.venv\Scripts\python.exe' -m engine_c.monthly_revenue --backfill 54     # 三年窗要 54 個月（failure log #81：40 個月只有 857 天）

# 新登記的台股（Phase 7 批次二 E1，2026-10-21）：`todo complete-registry-batch`（本批的台股）與 `todo complete-ra`
# （名冊上一筆歷史都沒有、沒試過的台股——入圖包的名冊條目隨包手寫，完成時讀不出是哪幾家）完成時**自己**回補月營收
# 54 個月、季報股數 20 季；失敗不擋名冊，收據在回傳的 `engine_c_history`，每次嘗試 append 進
# library/private/engine_c/new_listing_backfill.jsonl。試過仍沒有的不重打——心跳的「一筆都沒有」與「三年窗不滿」照樣點名。
# sandbox：只在兩條互動 complete 路徑多一個 MOPS 讀取（主機與 --backfill 同一台）＋Engine C 寫入；不進 daily、不新增 rule。

# 抓取層（要看原始列或某個歷史月份時才用）
& '.venv\Scripts\python.exe' -m fetchers.mops_open_data --revenue --market tpex --year 2026 --month 7
& '.venv\Scripts\python.exe' -m fetchers.mops_open_data --announcements --ticker 3105.TWO
```

**sandbox impact review 五步：**

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | 重訊在既有 `crons\harvest_leads.py` 底下新增三個**公開、無憑證**主機：`openapi.twse.com.tw`、`www.tpex.org.tw`、`mopsov.twse.com.tw`。只 `register` lead（進 pending 交下輪 triage），不自動 triage、不入圖、不寫 Engine C、不碰 `.git`。月營收寫 Engine C SQLite 的 `monthly_revenue_observations`（ignored private runtime），**但不在無人值守路徑上**。 |
| **2 skill／prompt／本檔** | 不動 daily prompt（重訊走既有 harvest 步驟）；本節；`.codex/rules` 的 harvest justification 明寫新主機。 |
| **3 最窄 rule** | **沒有新增任何 rule**（仍是 15 條）。重訊重用既有 entry；月營收刻意留互動式——要改成排程必須重做一次本 review。 |
| **4 permission contract test** | `test_mops_watcher_reuses_the_harvest_entry_and_admits_its_new_hosts`（條數不變＋三個主機都寫在 justification 裡＋抓取器不得出現在 allowlist）、`test_monthly_revenue_stays_an_interactive_entry`、`test_heartbeat_monthly_revenue_line_reads_no_network`（心跳的零網路契約）。 |
| **5 端到端 smoke** | 2026-09-17 實跑：7 檔台股各 24 個月月營收入庫（兩個來源在 2026-08 交叉一致、衝突 0）；重訊首跑抓到 3105.TWO 一則並正確解析出 `co:win_semiconductor`。 |

⚠ **這一輪撞到的兩個坑，都寫成測試了：**
① **歷史頁末尾那個數字是註冊地不是流水號**（`_0` 本國／`_1` 外國）——只抓 `_0` 時 4971.TWO（IET-KY）
在 24 個月回補裡一筆都沒有，而當期 API 有它。
② **`.codex/rules` 是 Starlark，不吃 Python 的隱式字串串接**——多行 justification 必須用 `+`
串接。寫成隱式串接時整份 allowlist 載入失敗，11 個 execpolicy 測試同時變紅（與 2026-09-10
那次同形，這次是測試先攔下來的）。

### 台股重訊回補（failure log #148，2026-11-10 完成 sandbox impact review）

事發：金居（8358.TWO）9-14、10-16 與高力（8996.TW）10-20 的重訊，lead 池裡都沒有——當日批次只有前一營業日那一批，
漏抓那天、或公司進監看範圍之前的就不在任何地方，研究要自己上 MOPS 逐檔查。MOPS 歷史重訊（`ajax_t05st01`）逐公司逐月
永久可查，所以回補放進 daily 的同一個 harvest 步驟（`crons\harvest_leads.py::harvest_mops_history`，當日那一批之後）：

- 每檔每天回看 `lookback_days`（7）、**到昨天為止**（今天的是明天當日批次的份——先登記的話「補進每日漏抓的」會把還沒輪到的算成漏）；
  上次完整補到的日子更早就從那天起接著補，最多 `backfill_days`（90）。
- 還沒做過 90 天回補的（新進範圍；上線那天是全部）每輪最多 `backfill_tickers_per_run`（3）檔、**有現行敘事的先**，其餘這輪先回看 7 天。
- 窗內池裡已有的（同一把去重鍵——回補列的 URL 與每日那條逐字相同）不抓說明、不重登；沒有的抓說明（每輪最多 `detail_fetch_per_run`
  ＝40 則）後照每日那條路登記（`mops:<代號>`、一手、名冊解析公司），refs `mops_history_query` 記重抓這一則的參數。
- 說明沒抓到（額度用完或失敗）的那檔這輪不算補完，下輪從同一天再來；連續 3 檔抓不到本輪停打 MOPS（其餘照記失敗、`not_attempted`）。
- 每檔每輪一筆 `mops-history:<代號>`（計數在 `filter`）；心跳段 1 一行加總（見本檔開頭的表）。進度狀態在 lead 池的 `source_state`。

```powershell
# 要看某檔某月的歷史重訊（研究時查「有沒有漏」不必再開 MOPS 網頁）
& '.venv\Scripts\python.exe' -m fetchers.mops_open_data --history 8358.TWO --year 2026 --month 10 --with-detail
```

**sandbox impact review 五步：**

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | **沒有新主機**：`mopsov.twse.com.tw` 已在 daily harvest 的主機清單（2026-09-24 結論）；新端點 `mopsov.twse.com.tw/mops/web/ajax_t05st01`（POST、公開、無憑證；列表一頁一家公司一個月，說明一則一次）。寫入只到既有的 lead 池（`register` 進 pending 交 triage、`source_state` 與 harvest_log 多 `mops-history:*`），不 triage、不入圖、不寫 Engine C、不碰 git。**量的上限在程式裡**：`crons/harvest_leads.py::MOPS_HISTORY_LIMITS`（回看 ≤31 天、回補 ≤180 天、每輪 90 天回補 ≤10 檔、說明 ≤200 則；設定檔寫超過 fail closed），每次請求後停 `fetchers/mops_open_data.py::HISTORY_PACE_SECONDS`（3 秒），連續 3 檔抓不到停打。平常一輪＝監看檔數 ×（1–2 個月）次列表＋漏抓的說明；上線頭幾天另加每輪 ≤3 檔 × 4 個月＋≤40 則說明。harvest 步驟時限 20 分鐘不變。 |
| **2 skill／prompt／本檔** | 不動 daily prompt 與步驟清單（argv 不變）；本節、本檔開頭心跳表一列、`crons/harvest_config.json` 的 `mops_watch.note` 與 `history` 四個數、`config/lead_ref_keys.json` 一個 refs 鍵。 |
| **3 最窄 rule** | **沒有新增任何 rule**（Codex rules 仍 0 條；daily 是封閉步驟清單）。 |
| **4 permission contract test** | `tests/test_mops_history_backfill.py`：`test_history_endpoint_pace_and_review_are_pinned`（端點在既有主機、節流 ≥2 秒、本節寫了端點／主機／上限／節流）、`test_history_limits_fail_closed`（七種超限設定都拒收）、`test_shipped_config_is_within_the_limits`；既有 `test_mops_hosts_are_written_in_the_review_and_monthly_revenue_stays_interactive` 照過。 |
| **5 端到端 smoke** | 2026-11-10 在 lead 池的記憶體副本上（不存檔）跑金居、高力的 90 天回補：金居窗內 14 則（池裡已有 5、補進 9）、高力窗內 11 則（已有 3、補進 8），說明 17／17 抓到（220–1,612 字）、對不上列 0；#148 的三則——金居 9-14（3 則）、10-16（3 則）、高力 10-20（1 則）——都出了 lead。同日 28 檔 90 天窗只列表量測：窗內 382 則、池裡沒有 246 則，其中**進監看範圍之後仍漏的 30 則**（起因：harvest 在台北 05:30 抓當日批次，批次那時不一定齊——11-10 05:31 上櫃批次只有 2 則，6274.TWO 11-09 四則因此漏；10-30 那一輪沒拿到 10-29 下午上市的至少 14 則）；28 檔各 4 個月的列表以 3 秒節流連打沒被擋（8 分半），連線逾時 1 次（2308.TW——上線後這種照記 fetch_failed、下輪重來）。上線頭約十輪補進那 246 則、之後每天多打約 28 次列表（約 2 分鐘）。 |


### 台股季報股數（Phase 7 旁支開發「台股歷史股數」，2026-10-05 完成 sandbox impact review）

已定價①（自家三年 P/S 百分位）要「當天的市值」＝當天收盤 × **當時已知的**股數；TWSE／TPEx 開放資料只有當期股本，
所以台股的這一格到 2026-10-05 一律缺席。來源是 MOPS 資產負債表彙總 `ajax_t163sb05`（一季一份、全市場），
**與月營收同性質**（按季永久可查，漏抓補得回來，L10）→ 原本只有互動式入口；**2026-12-15 起 daily ②c 在過了法定期限、
庫裡還沒有那一季時自動跑一次 `--sync`**（`engine_c.filing_autosync`，review 見上面「daily ②c 財報落後自動補」那一節）；
回補與單檔查仍只在互動跑。心跳第 1 段印最舊哪一季、落後幾季、核對沒過幾筆。

```powershell
# 每季法定期限（5/15、8/14、11/14、次年 3/31）過後 daily ②c 自己補；要提早補或手動補跑下面任一條，重跑冪等
& '.venv\Scripts\python.exe' -m engine_c.filing_autosync --dry-run   # 只看三個來源判斷，不連網、不寫
& '.venv\Scripts\python.exe' -m engine_c.filing_autosync
& '.venv\Scripts\python.exe' -m engine_c.tw_share_capital --ticker 3081.TWO
& '.venv\Scripts\python.exe' -m engine_c.tw_share_capital --sync
& '.venv\Scripts\python.exe' -m engine_c.tw_share_capital --backfill 14
```

- **股數**＝股本（千元）×1000 ÷ 面額 10 元 − 母公司暨子公司持有之庫藏股；**交叉核對**：權益（歸屬母公司業主；表上是「--」
  而且沒有非控制權益時用權益總計）÷ 每股參考淨值。差 >2% → `mismatch`：照寫進表、讀取端整季不用、`--ticker` 與回補報表逐筆印
  ——面額不是 10 元的公司在這裡現形，不會被靜默算錯十倍。
- **版型**：只收一般業（23 欄）與異業（22 欄，「權益總額」）——表頭逐字比對（`fetchers.mops_open_data.BALANCE_SHEET_TEMPLATES`）。
  銀行、金控、保險、證券期貨的半年報期限比一般業晚，套一般業期限會提早看到（INV-6）→ 拒收、回補報表列出；表頭變了同樣拒收。
- **可知日**＝一般業法定期限（季後 45 日、年報 3 個月；`available_on_basis=statutory_deadline_only`），是上界、不是公告日。
- 季與季之間的配股由 `corporate_actions` 的 split（yfinance 記成分割）乘上去（`alpha.three_questions.shares_on`）。

**sandbox impact review 五步：**

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | 新端點 `mopsov.twse.com.tw/mops/web/ajax_t163sb05`（POST、公開、無憑證；主機已是月營收在用的那一台）。寫 Engine C SQLite 的 `tw_share_capital_observations`（ignored private runtime、可重建）。**不在無人值守路徑上**；心跳只讀本機。 |
| **2 skill／prompt／本檔** | 不動 daily prompt；本節。plan（2026-10-05-001）原寫「S3 daily 接線」——照月營收先例改成互動式＋心跳計數器，比排程窄。 |
| **3 最窄 rule** | **沒有新增任何 rule**。要改成排程必須重做一次本 review——**2026-12-15 已重做**：`--sync` 改由 daily ②c 在落後時自動跑，見「daily ②c 財報落後自動補」那一節。 |
| **4 permission contract test** | `test_tw_share_capital_stays_an_interactive_entry`（rules 與 harvest 都不得出現；2026-12-15 由 `test_filing_syncs_reach_daily_only_through_the_autosync_step` 取代）、`test_heartbeat_monthly_revenue_line_reads_no_network`（擴充：`sync_latest`／`fetch_balance_sheet` 不得出現在心跳）。 |
| **5 端到端 smoke** | 2026-10-05 實跑：`--backfill 14` 寫入 12 檔 × 14 季＝168 筆、失敗 0；交叉核對攔下 4 筆（3081.TWO 2026Q2 股本含待分配股票股利、3017.TW 三季）；月營收 `--backfill 48` 補到 2022-10；12 檔台股已定價① 12/12 由缺席變有值（第 88–100 百分位，窗 1,087–1,092 天、覆蓋率 1.0）。R2 另抽線上 115Q2：上市收 1,053 列、拒 31 列（銀行、金控、保險、證券），上櫃收 884、拒 7（證券期貨）。 |

### 台股年報地區別（個股頁 S3d 第二段，2026-10-14 完成 sandbox impact review——見本檔開頭 S3d 第二段那一節）

個股頁 B3「營收從哪來」的地區那一塊。來源是 MOPS 財報區的**年度**財報附註「地區別資訊」（IFRS 8 全公司層級揭露只在年報有），
與月營收、季報股數同性質（永久可查，L10）→ **互動式入口**，不進無人值守；心跳第 1 段印有值幾檔、最新年度、最新一份沒收的、落後法定期限的。

```powershell
# 每年 3/31（年報法定期限）過後跑一次；重跑冪等（同一結果只更新 fetched_at）
& '.venv\Scripts\python.exe' -m engine_c.tw_region_revenue --backfill                       # 最近一個已過期限的年度、名冊全部台股
& '.venv\Scripts\python.exe' -m engine_c.tw_region_revenue --backfill --year 2025 --ticker 3037.TW
& '.venv\Scripts\python.exe' -m engine_c.tw_region_revenue --ticker 3037.TW                 # 印讀到的（個股頁同一支讀取端）
```

- **先有月營收**：營收那一欄靠「合計＝那一年月營收十二個月加總（≤0.3%）」認出來；缺月營收的先跑
  `python -m engine_c.monthly_revenue --backfill 36`（不滿十二個月的年度不比，回補報表寫 `no_monthly_revenue`）。
- **沒收的原因是封閉字彙**（`check_status`）：`ambiguous_years`（兩年營收差不到 0.6%）、`total_mismatch`（加不起來）、`not_geographic`
  （合計對得上但標籤不是地名）、`no_region_table`、`section_not_found`、`document_missing`——回補報表與心跳逐檔列出，頁上寫原因。
- **依什麼分地區**（`revenue_basis`）照年報那一節的原文：客戶所在地、營運地點（高力）、兩者都寫、沒寫；頁上照印，不一律當客戶所在地。
- **可知日**＝MOPS 列表的上傳日（`filing_metadata`）；解析不到才用法定期限（`statutory_deadline_only`）。比較年那一欄用同一份年報的可知日。

### 層說明 ledger（個股頁 plan S4a，2026-10-07 完成 sandbox impact review）

層說明（一個薄層或技術轉換一份、同層每頁共用；A3 研究判斷，不 gate 任何東西）由 `library/private/research_notes/layer_notes/`
的 markdown 搬進 append-only ledger `library/private/alpha/layer_notes/<node>.jsonl`（命令見「讀圖」那一節；全文仍以 `body_ref` 指回 markdown）。
**寫入只在互動 session**，寫 registry 前先取 writer lock。`--add` 依序：出處核對（`raw:` 指得回 `library/raw` 的檔名、`lead:` 在 lead registry）
→ 在 registry 副本上預演每條主張的登記 → append → 登記 `layer_note:<id>#<n>` 語意 watch。預演失敗整筆拒收、ledger 不動；
append 之後才失敗會說出 `--register-watches` 補登命令。主張與整份都有到期（類別 `reread`：到期是換版，不是丟；INV-2）。

**sandbox impact review 五步：**

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | 新目錄 `library/private/alpha/layer_notes/`（ignored private、append-only）；寫入端只有互動的 `python -m alpha layer-note`。無人值守路徑上只多**讀**：心跳段 2「層說明 N 份｜該重讀 M」與快照鍵 `layer_note.current`／`layer_note.reread`；反證計數把層說明主張算進預期（`disproof_counts(layer_notes=…)`）；daily 第 14 步 `python -m audit invariants` 的 Expiry 與語意來源孤兒兩項多讀這個目錄。不連網、不呼叫 LLM、不寫任何 authority；daily 的語意預篩只看 watch 的 kind 與狀態，層主張 watch 與其他語意 watch 走同一條路。 |
| **2 skill／prompt／本檔** | 不動 daily prompt 與任何 skill；本節＋「讀圖」那一節的三條命令；ARCHITECTURE §6.15。 |
| **3 最窄 rule** | **沒有新增任何 rule**（rules 仍 0 條、daily 封閉步驟清單不變）。要讓排程寫層說明必須重做一次本 review。 |
| **4 permission contract test** | `test_layer_note_ledger_is_written_only_interactively`：rules 與 `crons/daily_task.py` 不得出現 `layer-note`；心跳、`audit/checks.py`、`audit/sources.py` 不得出現 `write_note`／`append_note_record`／`register_note_watches`，並斷言心跳確實有讀的那一端（不是沒接線才乾淨）。變異：daily 步驟清單出現 `layer-note`、心跳 import 寫入端——都紅。 |
| **5 端到端 smoke** | 2026-10-07 實跑（writer lock 下）：五份遷入——`ln_2a0c6b4830dbf1b1`（InP 磊晶）、`ln_1c39f088ea8cec08`（板式熱交換器）、`ln_9adebe4be9952856`（快接頭）、`ln_f7996a796a5e53c8`（外部光源）、`ln_863549fd0f4a7468`（FAU）；6 條層主張登記 `ew_0310`–`ew_0315`。心跳印「層說明 5 份｜該重讀 0」、兩個新快照鍵列在「首日」；同一刻反證計數不帶／帶層說明 101 → 107、未盯 0；`audit invariants` 14 項 PASS（Expiry：232 個等待全部有到期與去處）；主樹全套 3681 passed。 |

### 層說明閱讀頁（個股頁 plan S4b，2026-10-07 完成 sandbox impact review）

APP 新 kind `layer_notes`（`#/layer-notes` 清單、`#/layer/<節點>` 單份）：**照印 ledger 全文**（三段依 ①②③ 的固定順序）、每條主張盯它的
watch 與狀態（判定只有 `alpha.providers.layer_notes.claim_state` 一個，與「該重讀」同一套）、**哪幾頁連過來**（由圖推：公司對這個節點有
`supplies_to`／`develops` 邊——與個股頁「坐的層」同一個 `seats_from_edges`；節點還沒入圖就沒有頁連過來，照實印理由）。
每個出處旁並列兩種等級、不合併：層說明寫的（看「誰說的」）與**文件自宣告**——文件自己帶的三種東西照抄：`library/raw/<檔名>.meta.json` 的
`evidence_tier`、`extractions/*.json` 裡 `doc_id` **完全等於**檔名的 `evidence_tier`、raw 文字檔開頭（前 20 行、遇 `---` 停）鍵名含
NOTE 或 TIER 的宣告段（逐字）；三種都沒有才印「文件沒宣告」，lead 出處與對不到檔的各有自己的一句。個股頁讀圖面板（有讀圖、沒讀圖兩條路）
列出坐的層裡有層說明的、連到閱讀頁——**不改面板狀態與 readiness**。不做版面與示意圖（S5）。只有現在的視角：`--layer-notes` 帶 `--as-of`
明確拒絕（exit 1、不寫 artifact；INV-6）。

**sandbox impact review 五步：**

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | daily ⑬ 的 `python -m webapp materialize` 多一個旗標 `--layer-notes`：**讀取變多、寫入只多一份 derived cache**——多讀層說明 ledger（`library/private/alpha/layer_notes/`）、watch registry、`library/raw/` 的檔頭與 `.meta.json`、`extractions/*.json` 的 `source_doc`、同一組本機 Neo4j bolt 的唯讀邊（`query.structure._load_edges`，與個股頁讀圖面板同一支）與名冊；只寫 `library/private/app/state/layer_notes.json`（atomic）。個股頁 materialize 的讀圖輸入多讀一次層說明 ledger（唯讀）。**不寫任何 authority**、無新網路主機或憑證、不呼叫 LLM、不碰 `.git`。圖讀不到只讓「哪幾頁連過來」說讀不到，全文照印；ledger 壞行、一行都讀不出 node 的檔、讀不懂的抽取檔都逐條印在頁上（INV-3）。APP 多一個 GET `/api/v1/layer-notes`（整份 artifact、沒有路徑參數——不多開讀檔面），沒有寫入端點 |
| **2 skill／prompt／本檔** | 不動 daily prompt 與任何 skill；本節＋「讀圖」那一節與「Web App／API」的命令；ARCHITECTURE §6.15 與 state kind 清單 |
| **3 最窄 rule** | **沒有新增任何 rule**（rules 仍 0 條）；daily 封閉步驟清單不加步，只在 ⑬ 的 argv 加一個唯讀旗標（`tests/test_daily_task.py` 逐項相等）。寫層說明仍只在互動 session |
| **4 permission contract test** | `test_layer_note_ledger_is_written_only_interactively` 改成比對寫入子命令的 argv 記號（`"layer-note"`；原本比子字串，會把唯讀旗標 `--layer-notes` 也算進去），另斷言 daily 確實帶 `--layer-notes`（不是沒接線才乾淨），並把閱讀頁那一端（`webapp/materialize.py`、`webapp/layer_notes.py`）列進「不得出現寫入函式」；`tests/test_webapp_request_path.py` 的 `STATE_ROUTES` 加 `/api/v1/layer-notes`（四種證明：import 白名單、模組哨兵、檔案快照、斷網，與 405）。變異：daily 拿掉 `--layer-notes`、daily 多一步 `-m alpha layer-note`、閱讀頁 import `write_note`——都紅 |
| **5 端到端 smoke** | 2026-10-07 真資料（暫存目錄）：現行 5 份、主張 6 條全部在盯、出處 125 個裡文件有自宣告 122（沒宣告的是同一份 `lumentum_ofc2026_investor_briefing` 的 3 次引用）；連過來的個股頁 5 頁——外部光源 3（COHR、LITE、POET；O-Net 名冊沒有研究代號另列）、FAU 2（3363.TWO、COHR）、快接頭 1（6805.TW；Danfoss 另列）、InP 磊晶與板式熱交換器 0（圖上還沒有這兩個節點，等 pq2 [715]／[721]）。今早 daily 產的 6 個個股頁與新程式重產的逐頁比對：readiness、讀圖面板狀態、缺席分型、`freshness_identity` 6/6 相同，context 只多連結。「該重讀」重構前後在真資料上逐字相同（3 個日期＋4 種假 registry）。headless Edge 實點 `#/layer-notes`、`#/layer/tech%3Aexternal_laser_source`、`#/layer/mat%3Ainp_epiwafer`、`#/COHR`（讀圖面板兩個連結） |

### 層說明接走圖第 4 型＋回饋紀錄（個股頁 plan S6，2026-11-03 完成 sandbox impact review）

「該重讀」多一個圖那一側的理由「圖上有新邊、層說明沒讀過」，與「整份重讀日已過」同由 `layer_note_graph_reasons` 出；走圖第 4 型母體加進
現行層說明（ARCHITECTURE §6.15「圖那一側的重讀」）。回饋紀錄 `docs/feedback/stock-page.jsonl` 是 tracked 文件，只有互動 session append。

**sandbox impact review 五步：**

| 步 | 結論 |
|---|---|
| **1 path／side effect／capability** | daily ⑬ 的 argv **不變**；`--graph-walk` 與 `--layer-notes` **只多讀、不多寫**：走圖的 `collect()` 在既有那一個唯讀 session 裡多跑一次 `query.company_assertions.fetch_company_assertions`（候選板 materialize 已經在跑的同一份查詢）、多讀層說明 ledger、層說明引用的 `library/raw/` 文字檔（.txt／.md／.htm／.html）與 lead registry；閱讀頁多開一次同樣的唯讀連線（`load_company_assertions`）讀同樣幾樣。寫入仍只有原本那兩份 derived cache（`graph_walk.json` 多 `scope_readings`／`scope_layer_notes` 與層說明命中、`layer_notes.json` 每份多 `new_edges`），atomic。心跳多讀 `layer_notes` artifact（唯讀、不連圖）。**不寫任何 authority**、無新網路主機或憑證、不呼叫 LLM、不碰 `.git`。圖讀不到＝閱讀頁 `new_edges` 整欄 None 並寫進缺席理由；層說明 ledger 有壞行或要 as-of 視角＝第 4 型整型 `upstream_unavailable`（INV-3、INV-6）。回饋紀錄沒有命令、沒有無人值守的寫入端；APP 沒有新路由 |
| **2 skill／prompt／本檔** | 不動 daily prompt；`skills/research-drain/SKILL.md` 走圖 ④ 加「層說明的命中」怎麼處置（只改內文，name／description 沒動，不必重跑 sync）；`docs/AGENT_WORKFLOW.md` §10 加回饋紀錄一列；ARCHITECTURE §6.15 與 `graph_walk` kind；本節 |
| **3 最窄 rule** | **沒有新增任何 rule**（rules 仍 0 條）；daily 封閉步驟清單與 ⑬ argv 都不變（`tests/test_daily_task.py` 逐項相等） |
| **4 contract test** | `tests/test_graph_walk.py`（母體加進每份現行層說明、只命中圖那一側；ledger 壞行降級、as-of 拒答；`query/` import `alpha/` 只在 `collect()` 那一段）、`tests/test_layer_note.py`（新邊＝坐層、寫成之後、出處沒讀過——舊邊、同一份文件、逐字在 raw 或 lead 原文、需求側的 `depends_on` 都不算；⑤ 與第 4 型同一個函式；心跳只用同一版的 `new_edges`、沒覆蓋印「未算」）、`tests/test_webapp_layer_notes.py`（閱讀頁 `new_edges` 與該重讀、圖讀不到＝None）、新 `tests/test_stock_page_feedback.py`（合約、前 39 列逐字等於 brainstorm §8、字彙跟著 page schema 與導覽列、不是待辦池）；變異 11／11＋5／5 |
| **5 端到端 smoke** | 2026-11-03 真資料（writer lock 下）：`materialize --graph-walk --layer-notes` → 走圖「讀圖／層說明該重讀 1／84」（之前 0／75），命中 `tech:external_laser_source`（Lumentum、TFC 兩條新邊），其餘八型母體與命中不變；閱讀頁「現行 9 份／主張 20 條（沒人盯 0）／該重讀 1 份」。互動手跑心跳（不帶 `--write-snapshot`）：段 2「層說明 9 份｜該重讀 1」照印兩條理由、沒有「未算」；短版 ⑤「層說明該重讀 1 份」 |

---

## 遠端操作

**沒有對外的寫入入口。** 手機以 Claude Code Remote Control 連本機 session，走的是同一套本機工具與人工 gate。
遠端 graph server、tunnel 的兩條 hostname 與 claude.ai connector 已於 2026-09-24 停用、2026-09-25（Phase 2 Step 2.1）
連同程式刪除；Cloudflare Tunnel 只剩 APP 一條（`deploy/cloudflare/README.md`）。
Research Action 的本機協定見 `prompts/intake_protocol.md`；舊的遠端架構與操作說明逐字封存於
`docs/archive/2026-09-25-remote-access-architecture.md`，**不要照著重新啟動**。

---

## （歷史／fallback）雲端 egress 白名單

2026-07-24 首跑時 cloud 直連 `substack.com` 與 `www.sec.gov` 收到 proxy 403，實際是 claude.ai cloud environment 的 Network access allowlist，不是平台硬限制。現行 daily 已在本機（weekly 已於 2026-09-24 退役），以下只在日後重啟 cloud fallback 時適用。

- 白名單需含：`sec.gov`、`*.sec.gov`、`substack.com`、`*.substack.com`，並保留 default package-manager 清單
- **`WebSearch` 不受影響**（是工具不是 egress）；受影響的只有直接抓取（`WebFetch`／`curl`／`urllib`）
- 設計取捨：維持 Custom 白名單較安全——本 routine 天職就是讀不受信任的網路內容且握有圖寫入能力，收斂 egress 可壓低 prompt-injection 外流面

---

## 互動續查券商文件

說「幫我抓待補券商文件」，或指定待補編號及可用的研究頁。實際操作見 [追源手冊](../skills/source-trace/SKILL.md#抓待補券商文件限使用者發起的互動續查)。

- `python -m sourcing.private_docs --requests` 依待辦池列待補文件，附公司、管道、期間、搜尋詞及私有候選頁。可接一或多個編號及 `--format json`。原本的代號查詢不變。
- 由使用者發起的互動續查依 [source-trace](../skills/source-trace/SKILL.md#抓待補券商文件限使用者發起的互動續查) 操作瀏覽器。下載到私有 inbox 後用 `python -m sourcing.private_docs --check-pdf <檔案> --format json` 核對 PDF、頁數與跨資料夾重複檔。失敗回 2，成功仍須對封面、出刊日、範圍與頁碼。此命令不寫索引、不結案，不開券商網站。
- 命令只讀本機待辦與文件，有辨識出查詢公司才更新可重建的私有索引。不登入、不下載、不寫研究帳或待辦。缺待辦池或任一指定編號非待補時退出碼 2。待補為空正常退出。
- 網站操作只在使用者發起的互動中進行。未增排程、無人值守命令或權限，不需新增放行規則。已登入頁不可用就列出尚缺的原件。
- 重驗用 `python -m pytest tests/test_private_docs.py tests/test_source_trace_skill.py`。涵蓋研究主體與文件公司不同、已結案及混入非文件編號、未辨識公司、檔案重複、掃描檔與空池。

## 本機音訊追源

官方 podcast／錄音沒有 transcript 時用 `scripts/transcribe_audio.py` 跑 `faster-whisper`；預設 CPU `small.en`，模型與完整逐字稿只存 ignored `library/private/`。ASR 只提供 timestamp locator，**不自行提高 evidence tier**；精確技術詞與 quote 仍須回聽核對。cloud fallback 不假設有此工具。

---

# 協作與排程程序

> 以下六節於 2026-09-04（Phase 3.9）自 `AGENTS.md` 搬入。
> **判準留在 `AGENTS.md`，程序在這裡。** 分野：
> **OPERATIONS 被改壞 → 跑不起來；AGENTS 被改壞 → 跑起來了，但做錯事。**

## 雙代理協作（Claude Code / Codex）

- **研究 skill 唯一權威：** `skills/<name>/SKILL.md`。`.agents/skills/`（Codex）與
  `.claude/skills/`（Claude Code）是生成的薄轉接層，不直接手改。
  新增 skill 或改 `name`／`description` 後跑 `python scripts/sync_agent_skills.py`；
  交接前用 `--check` 驗證兩端無漂移。
- **平台設定分開：** Codex 設定放 `.codex/`，Claude Code 本機設定放
  `.claude/settings.local.json`；共用行為呼叫同一支 repo Python 程式，
  不在兩份 hook 裡複製業務邏輯。
- **切換交接：** 本機 Codex／Claude Code 序列切換可沿用 `master` 與同一組 private
  authorities，但下一個 agent 必須重新讀 `git status --short`、`todo_pool.json`、
  對應 action／decision receipt，**不得依賴上一個 session 的自然語言摘要**。
  交接訊息至少附：目前 plan 路徑、進行中的編號、`git status --short`、
  最後一次驗證命令與結果。
- 本機開發 agent 可以是 Claude Code 或 Codex；手機經 Remote Control 連的是本機 Claude Code session。

### 開發流程（Agent Development Flow，2026-09-07）

判準與流程模型在 [`AGENT_WORKFLOW.md`](AGENT_WORKFLOW.md)，執行步驟在
`skills/development-flow/SKILL.md`。**這裡只放怎麼跑。**

```powershell
& '.venv\Scripts\python.exe' -m pytest tests\test_agent_workflow.py -q      # 流程文件的防腐測試
& '.venv\Scripts\python.exe' scripts\verify_test_nonvacuity.py --only AgentFlow   # 證明上面那些斷言會紅
& '.venv\Scripts\python.exe' scripts\sync_agent_skills.py --check           # 兩端轉接層無漂移
```

⚠ **沒有新的 executable surface**：本流程不新增 CLI、不新增排程入口、不改任何
`python -m <module>` 命令字串，`.codex/rules` 的 `prefix_rule(` 仍是 16 條（`tests/test_codex_daily_permissions.py` 斷言）。
它改變的是 agent 的行為，不是機器的權限——**因此沒有 sandbox impact review 要做**。

### Push 政策（2026-07-22 使用者定案）

push 是常規動作——session 收尾（邏輯 commits 完成後）把 master push 到 origin，
不需逐次人工確認。私有隔離依 `.gitignore`（`library/private/`、`.env`）；
**push 前 sanity check：`git ls-files library/private` 應為空。**

四個 leads state 檔不再屬於 push 範圍；它們固定留在原本本機路徑、由 writer lock 保護，
並隨 private backup 進 `engine_b_state.zip`。Daily 不得以 unattended Git 命令發布它們；
一般 session push 前以 `git check-ignore` 與 `git ls-files` 確認 ignored／untracked。

## Codex sandbox：判準的落點

> ⚠ **排錯順序、14 條 fixed entry 與 retry 邊界的完整內容已經在本檔上方**
> （「Sandbox／private authority 排錯」與 harvest 那一節）。**不要在這裡再抄一份**——
> 2026-09-04 從 `AGENTS.md` 搬入時就差點造出第二份清單，而「清單會腐壞，判準不會」
> 正是這次搬移要消除的違規。

`workspace-write` 是路徑邊界，**不是「repo 內所有 OS 能力都可用」**。
命令即使只碰 repo 內路徑，只要還會呼叫 Windows identity／ACL（`whoami`、`Get-Acl`、
`icacls`）、credential store、網路、child shell、`.git`，或 permission profile 對該子路徑
有更窄限制，仍可能需要 outside-sandbox exact rule。`library/private/` 雖在 repo 內，
開啟 authority 前會驗 owner-only ACL，屬 capability-sensitive path。

**排錯先看 command surface，再碰 ACL 或要求重啟。**
⚠ **重啟只會重新載入**已存在**的 rule，不能補上一條根本沒寫的 rule。**
rule 缺漏時不得把重啟當修復。詳細五步見上方「Sandbox／private authority 排錯」。

### Sandbox impact review 結論（2026-09-04，Phase 6／7 新增的三支入口）

本次新增 `scripts/backfill_source_dating.py`、`scripts/rank_forward_returns.py` 與
`portfolio/alpha_exposure.py`。**三者都不進 unattended rule**，結論如下：

| 入口 | side effect | OS／network capability | 判定 |
|---|---|---|---|
| `scripts/backfill_source_dating.py` | 寫 Neo4j 的 SourceDoc metadata（白名單兩個日期欄位） | Neo4j bolt（本機），不碰 identity／ACL／credential | **互動專用**。它會寫圖，就算欄位再窄也不該無人值守跑 |
| `scripts/rank_forward_returns.py` | 唯讀；讀 Neo4j ＋ yfinance | 對外網路（yfinance） | **互動專用**。它是研究檢核，不是排程產出（2026-09-23 已隨排序退役刪除，`7db4e1f`） |
| `portfolio/alpha_exposure.py` | 純函式，無 I/O | 無 | 不是 CLI，無 surface |

查證（三者都不該出現在 rules）：
```powershell
Select-String -Path .codex\rules\stockbot-automations.rules `
  -Pattern 'backfill_source_dating|rank_forward_returns|alpha_exposure'
```
⚠ 十六條 fixed entry **數量未變**；`tests/test_codex_daily_permissions.py` 斷言
`prefix_rule(` 恰好 16 次，加一條就會紅。

### Sandbox impact review 結論（2026-09-05，Alpha Investment Read Model）

| 入口 | side effect | OS／network capability | 判定 |
|---|---|---|---|
| `python -m briefing alpha-card` | 唯讀；讀 Neo4j＋Engine C SQLite＋Decision Store（`mode=ro` sqlite，不開可寫 store）＋thesis JSON | 與（已退役的）`decision_lab today` 相同的本機資源，無新增網路主機、憑證或 identity／ACL 呼叫 | **互動專用**。新 CLI 名稱，不進 unattended rule |
| ~~`python -m decision_lab today`~~（當時的 fixed entry；2026-09-23 隨研究側退役） | 新增「Alpha Card 摘要」區：對排序前 5 檔組卡；整批共用一個 Neo4j provider（排序只算一次）與一個 Engine C provider，Decision Store 走唯讀連線 | **無新增 capability**——三者 `today` 原本就讀（ranking、`_read_financial`、store）；全程 fail-soft，讀不到只讓該區寫「未提供」 | 命令字串未變、rule 未動。實測 `today` 全程 104 秒（含 Sheet 與 Neo4j），Alpha Card 區單獨計時見 [`archive/roadmap-backlog-log.md`](archive/roadmap-backlog-log.md)（2026-09-20 自 ROADMAP 搬出） |

查證（新入口不該出現在 rules；十六條 fixed entry 數量未變）：
```powershell
Select-String -Path .codex\rules\stockbot-automations.rules -Pattern 'briefing'
```

### Sandbox impact review 結論（2026-09-05，Causal Fundamental Model）——已封存
FY+1 因果橋模型已於 2026-09-23（Step 0b.1b-C/H 2/2）退役；基期實績／指引的 mechanical 觀測與假設 ledger 仍活（見下方「Causal Fundamental Model：怎麼跑」）。原 review 表封存於 archive。

### Sandbox impact review 結論（2026-09-06，Research Refresh／Dependency Invalidation v1）

| 入口 | side effect | OS／network capability | 判定 |
|---|---|---|---|
| `python -m briefing refresh <T> [--scenario …]` | 唯讀：Engine C 快照時序（`snapshot_series`）＋兩個 ledger 欄位的歷史列（`observation_history`）＋假設 ledger＋`library/leads/event_watches.json`＋`thesis/lifecycle.json`＋圖投影差集；情境只在記憶體疊事件，**不寫任何 authority** | 與 `alpha-card` 相同的本機資源；無新增網路主機、憑證或 identity／ACL | **互動專用**。新 CLI 名稱，不進 unattended rule |
| `python -m briefing alpha-card`／~~`decision_lab today`~~ 的 Alpha Card 摘要（既有） | 多跑一次變更偵測（同上的唯讀來源）＋純函式 resolver；多一個 `refresh_status` section 與精簡卡 `refresh` 欄 | 無新增（同一 Engine C 連線、本機檔案）；每檔多一次 `get_structural_changes_since` 投影（記憶體快取） | 命令字串未變 |
| `python -m alpha assumptions <T> --add`（既有） | spec 多三個可選欄位 `calibration_refs`／`comparison_refs`／`review_conditions`；仍只 append private ledger | 無新增 | 既有判定不變（互動專用） |
| `python -m engine_b.event_watch add --wake-hypothesis oa_*`（既有） | `hypothesis_ref` 可指向假設 id；fired 後由 refresh 引擎標 review_required | 無新增 | 既有判定不變 |

查證（新入口不該出現在 rules）：
```powershell
Select-String -Path .codex\rules\stockbot-automations.rules -Pattern 'refresh'
```

### Valuation Model／Base-case Implied Return／Entry Logic（2026-09-06 Step 1–3）——已退役、已封存
三者（`alpha/valuation`、`alpha/implied_return`、`alpha/entry` 與 `briefing valuation／implied-return／entry` 三個子命令）
已於 2026-09-23（Phase 0 Step 0b.1b C／F／H 組）整組退役；估值假設／horizon／entry 判準三本 ledger 的檔案留在
`library/private/alpha/`（L10），不再消費。六個小節（三份 sandbox review ＋ 三份「怎麼跑」）逐字封存於 archive。

### Sandbox impact review 結論（2026-09-07，Web App／API／Abstention ledger／Step 5）

| 入口 | side effect | OS／network capability | 判定 |
|---|---|---|---|
| `python -m webapp materialize [T ...] [--as-of] [--dir]`　⚠ **本列的「互動專用」判定已於 2026-09-08 改判**（見下方該日 review：materialize 已納入 Daily 收尾，成為第十七個 fixed entry；`serve` 仍不在列） | 寫 **derived cache**（`library/private/app/analyst_view/*.json`，atomic）；讀 Neo4j／Engine C／private ledger。**不寫任何 authority**、不入圖、不建 decision | 與 `alpha-card` 相同的本機資源；無新增網路主機或憑證 | **互動專用**。新 CLI 名稱，不進 unattended rule |
| `python -m webapp serve [--host] [--port] [--dir]` | **開一個本機 listener**（預設 `127.0.0.1:8790`）。唯讀：無寫入端點、無模型執行、無外部抓取 | ⚠ **新增 executable surface**：綁定本機 port。非 `127.0.0.1` 需明示 `STOCKBOT_APP_ALLOW_PUBLIC_BIND=1`，否則程式拒絕啟動。外部認證邊界是 Cloudflare Access（`deploy/cloudflare/README.md`），不是本程式 | **互動／長駐專用**，不進 unattended rule |
| `python -m webapp status｜verify [--dir]` | 唯讀：只讀 artifact 目錄 | 無 | 互動專用 |
| `python -m webapp materialize --coverage｜--watches [--state-dir]`（2026-09-08 B2b；⚠ `--coverage` 已於 2026-09-26 由 `--graph-walk` 取代，見 Phase 2 Step 2.6 的 review） | 寫 **derived cache**（`state/coverage.json`／`state/watches.json`，atomic）；`--coverage` 讀 Neo4j（`coverage_gaps.scan` ＋ `duplicate_nodes.scan`，同一個 session 兩份查詢），`--watches` 只讀 repo 內的 `event_watches.json` 與 `pending_leads.json`。**唯讀**：不喚醒 watch、不 mark-checked、不改 lead | `--coverage` 同覆蓋缺口與重複節點兩份掃描（本機 Neo4j bolt，皆唯讀；兩支 CLI 已於 2026-09-29 退役）；`--watches` 無網路、無憑證 | **互動專用**。同一命令字串的新 flag，不進 unattended rule；Phase A 排進 daily 收尾前須再走一次本表 |
| `python -m webapp materialize --beta [--state-dir]`（2026-09-08 B2） | 寫 **derived cache**（`library/private/app/state/beta.json`，atomic）；讀 Google Sheet 持股與 Capital Authority（`spreadsheets.readonly`）、yfinance FX、Engine C technical_observations。**不寫任何 authority**：`--no-refresh` 不寫 Engine C、`--no-record-risk` 不 append 風險快照 | 與 `scripts\daily_beta_snapshot.py` 相同的本機資源與憑證；無新增網路主機 | **互動專用**。同一命令字串的新 flag，不進 unattended rule；Phase A 排進 daily 收尾前須再走一次本表 |
| `python -m webapp materialize --ranking [--as-of] [--state-dir]`（2026-09-08 B1） | 寫 **derived cache**（`library/private/app/state/ranking.json`，atomic）；讀 Neo4j（`query.bottleneck.fetch_assertions`，與 `python -m query.bottleneck` 同一條路）與 registry。**不寫任何 authority**、不入圖 | 與 `python -m query.bottleneck` 相同的本機資源（Neo4j bolt）；無新增網路主機或憑證 | **互動專用**。同一個命令字串的新 flag，不進 unattended rule；日後 Phase A 要排進 daily 收尾前須再走一次本表 |
| `python -m alpha abstention <T> [--list｜--add｜--retract]` | `--add`／`--retract` **append** 一筆到 private ledger（`library/private/alpha/abstentions/`）；**結構上不可能寫入任何數值主張** | 無 | **互動專用**（authority write，需使用者明確執行） |
| `webapp/{api,store,contracts}.py`（serve 端） | 無：import allowlist 不含任何模型／DB／LLM 模組，且四種互相獨立的證明逐條斷言（`tests/test_webapp_request_path.py`） | 無 | 純讀層 |

查證（新入口不該出現在 rules；十六條 fixed entry 數量未變）：
```powershell
Select-String -Path .codex\rules\stockbot-automations.rules -Pattern 'webapp|abstention'
```

### Sandbox impact review 結論（2026-09-07，Analyst Consumer v1／Step 3.5）

| 入口 | side effect | OS／network capability | 判定 |
|---|---|---|---|
| `python -m briefing analyst-view <T> [--as-of] [--scenario …] [--sandbox-hurdle] [--format] [-o]` | 唯讀：消費與 `alpha-card` **完全相同**的一次 `fetch_alpha_investment_view`，之後是純函式投影；`-o` 只寫使用者自己指定的輸出檔（不是 authority） | 與 `alpha-card` 相同的本機資源；無新增網路主機、憑證或 identity／ACL | **互動專用**。新 CLI 名稱，不進 unattended rule |
| `briefing/analyst_view/`（新 package） | 無：三支檔案的 import allowlist 不含任何 I/O 模組（`tests/test_analyst_view.py` 以 AST 掃描守著），也不含 `open(`／`write_text`／`store.` 等寫入型 token | 無 | 純函式層，沒有 executable surface |

查證（新入口不該出現在 rules；十六條 fixed entry 數量未變）：
```powershell
Select-String -Path .codex\rules\stockbot-automations.rules -Pattern 'analyst-view|analyst_view'
```

### Analyst View：怎麼跑（互動）

```powershell
# 1) 看一檔（Markdown；依消費者問句排列，不是依 section 編號）
python -m briefing analyst-view COHR
# 2) 只看頭條與 readiness（機器可讀）
python -m briefing analyst-view COHR --format json | python -c "import json,sys;v=json.load(sys.stdin);h={l['key']:l['datum']['value'] for l in v['headline']['lines']};print(v['readiness']['state'], h['current_price'], h['fair_value'], h['price_return'], h['annualized_price_return'])"
# 3) 確認 optional 的 entry 不影響 core readiness
python -m briefing analyst-view COHR --format json | python -c "import json,sys;v=json.load(sys.stdin);print(v['entry']['status'], v['readiness']['blockers'], v['readiness']['optional_unavailable'])"
# 4) 歷史視角（上游缺 → blocked，而不是拿當前值冒充）
python -m briefing analyst-view COHR --as-of 2026-09-05
# 5) 預先 materialize 給未來 APP 讀（純函式輸出，不需要 runtime LLM）
python -m briefing analyst-view COHR --format json -o analyst_COHR.json
```

⚠ 它**不重算任何數字**：每一行都是 read model 裡同一個 `Datum` 物件的參照。要改一個數字只能去改上游 authority
（假設 ledger／估值假設／horizon／判準），改不了「畫面上的那格」——這是刻意的阻力。

### Research Refresh／Dependency Invalidation：怎麼跑（互動）

```powershell
# 1) 現況：什麼變了、影響誰、要做什麼（read model 第 15 節）
python -m briefing refresh COHR
python -m briefing refresh COHR --format json | python -c "import json,sys;r=json.load(sys.stdin);print(r['overall'], r['counts'])"
# 2) 情境：在真實 state 上疊一件假想變化（不寫任何 authority）
python -m briefing refresh COHR --scenario price_only        # 只有市場導出量 recalculate，研究判斷 current
python -m briefing refresh COHR --scenario graph_edge        # Q1 recalculate；引用該邊的 Q2／假設 review_required
python -m briefing refresh COHR --scenario fiscal_rollover   # FY 假設 superseded；模型 review_required：需新假設
# 3) 歷史視角：只看 T 之前已知的變化與成果
python -m briefing refresh COHR --as-of 2026-09-04
# 4) 假設帶角色與 machine-readable 條件（spec 見 .pytest_tmp/cohr_dc_v2.json 的形狀）
python -m alpha assumptions COHR --add spec.json           # evidence_refs=supporting；calibration_refs／comparison_refs 另列
# 5) 把條件鏈到 Event Watch（fired → 假設 review_required；值不自動改）
python -m engine_b.event_watch add --kind fact_verification --entities COHR,co:coherent --fact "…" --wake-hypothesis oa_xxx --expires 2027-03-31
```

**state 的下一步（機器可讀，`required_action`）：** `recalculate`→重跑即可（不需判斷）；`review_required`→在
session 重新評估，**不得自動取代**，舊值只是歷史；`invalidated`→不得再當 current，退場或用新證據重建；
`stale`→排程複查到期，不隱含新證據；`superseded`→歷史。**引擎不呼叫 LLM、不改任何判斷。**

### Causal Fundamental Model：怎麼跑（互動）

```powershell
# 1) 基期實際與指引（mechanical，不需 pq2；value 契約見 config/engine_c_observation_fields.json 的 why）
python scripts/record_mechanical_observation.py --ticker COHR --field fiscal_year_results --value '<JSON>' --source-ref "<8-K EX-99.1 accession + 表號>" --as-of 2026-06-30
python scripts/record_mechanical_observation.py --ticker COHR --field company_guidance    --value '<JSON>' --source-ref "<Business Outlook 逐字>" --as-of 2026-08-12
# 2) FY 別共識（daily ETL 已含；要立刻有就對單檔跑一次）
python engine_c/etl_yfinance.py COHR
# 3) 明示假設（session 寫；evidence_refs 必須是 alpha-card evidence index 或 Engine C 觀測的 ref）
python -m alpha assumptions COHR --add spec.json      # spec：period_end／driver／scope／value／basis／rationale／evidence_refs
python -m alpha assumptions COHR --list
python -m alpha assumptions COHR --retract oa_xxx --rationale "..."
# 4) 看結果：共識 section 直接讀 Engine C；FY+1 橋與 expectation_gap.internal_vs_consensus 已於 2026-09-23 退役
python -m briefing alpha-card COHR
```

⚠ 假設解析不到證據會被拒用並在 refresh 的假設 artifact 標 `invalidated`（`earnings_bridge` 已於 2026-09-23 退役），
不會靜默生效；缺任何一條 driver 就是 `missing`，不補 0。driver 是封閉字彙
（`alpha/fundamental/contracts.py::ASSUMPTION_DRIVERS`）。

### unattended surface 變更的 impact review 五步

判準（「必須在同一個 change 完成」）是 invariant，住 `AGENTS.md`；五步在這裡：

1. 列出 path ＋ side effect ＋ OS／network capability
2. 更新 canonical skill／prompt 與本檔
3. 需要越界時新增**最窄**的 `.codex/rules/*.rules` exact prefix
4. 更新 permission contract test，明確斷言允許項**與禁止的相鄰動詞**
5. 用 scheduled task 的相同 sandbox／exact command 跑一次端到端 smoke test

### 2026-12-20　Phase 10 搜尋與研究漏件、APP 部署

1. Windows 既有 `engine_b.radar apply` 首輪接續時讀本機近 30 天及 2026-12-20 當時的 30 日搜尋檔和同日收據。之後讀本輪搜尋、前輪已保存的候補及仍有問題的舊檔。按 URL 補 pending，僅採同次呼叫中動作與產品同現的公開標題。當日市場餘額最多三則。查收據的 `search_gaps.counts`，未配對、規則外、候補和損壞檔另外列。標題不自動取文、不冒充正式事件。原始事件與跨題核查在 `engine_b.cli drain --limit 12` 讀原案，從 2026-11-21 起的公開舊案與新案共用，受阻隔日再問。
2. 已更新初篩提示和手動、排程共用研究流程。新件、已醒等待與早期問題先行。有餘額先取未核對的，之後按上次實查時間輪轉。同一批次交錯取最早和最新的轉述、跨題文件，每批各至多兩筆，歷史回閱另保留名額。受阻等待不占本輪新件。標題只計補查數，不進摘要與影響對照。同日額度合計正式與補查，重跑沿用收據。搜尋、未收與補查數按日合併，同一輪不重計。最後一次完整雷達收據與前版指紋隨 lead 一次寫入既有 source_state，日檔由此交付。若替換失敗，下次套用前先復原缺檔或已知前版。無法確認的版本會停收，保留日檔和原帳查明，不可刪檔重跑。用原 annotate 每次追加核對收據。無法核對保留原案，不轉寫知識或資本。
3. 只使用原有讀取、公開查閱、register、triage、annotate，沒有新增外部主機、排程、付費或放行規則。開發部署另在正式樹推送後由開發流程執行 `& .\scripts\deploy_webapp.ps1`，預檢用 `-CheckOnly`。只認這份工作樹原啟動命令及 127.0.0.1:8790。重啟會短暫斷線。失敗檢查出錯步驟與健康頁，不重開整組服務。
4. 權限與收件回歸用 `python -m pytest tests/test_phase10_consistency.py tests/test_codex_daily_permissions.py tests/test_phase10_coverage.py tests/test_codex_daily_acceptance.py`。部署、外部雷達套用和直接開服均不放入 Codex 無人排程規則。
5. 用 `python -m scripts.codex_daily_acceptance --date YYYY-MM-DD` 核對逐輪收據、當日累計和本輪提議。更換輸入須開新一輪。先前的輸入指紋與收件明細保留在日收據。存檔待核按問題日期去重，後輪成功仍保留當日提示。原件另有追源網址時，核實為公開才可承接轉述，網址變動就重查。
6. 用暫存副本走 radar apply、drain、annotate、同日重跑和跨日取件，正式樹唯讀核對 drain 和 APP 健康。次日再驗自然收件、補分和實際查完的各自數量。回退程式保留 lead、判斷及收據，不回填當年發布日、不重寄。

### 10E 每輪收件核對

- 用上一節第 5 步驗收。逐輪的 `run_search_gaps.continuity` 在原日收據，`found` 記本輪觀察，`imported` 記換版或重讀的舊案，`existing` 記已在原帳的識別，`waiting` 記仍未補收的原始標題、搜尋日、輪次和期限。補收在 `run_search_gaps.added`。用原帳最後一次提交復原，不可以從今日結果推回昨日查詢。舊版只留最後一輪的資料無從補證。
- 市場事件先用名額，補查每日最多三則。先收今日新題，舊件按原到期日輪轉。候補首次觀察後第 30 天列到期仍待查，每次未收記原因與次日再查。補收後原題只在原 lead 補分，`python -m engine_b.cli drain --limit 12` 和 Daily 共用原件判讀。檔案未核或額度不足仍佔待查，不可回報完成研究。
**排程權限核對（2026-12-20，10E）**

1. Windows 雷達準備、套用、初篩與原有研究讀取命令不變。準備只在當天要替換舊版輸入時，在原私人 heartbeat 目錄原子封存 `radar_cutover_日期.json`。先從已提交的原帳核對批次與搜尋，舊版缺輸入指紋時只能驗日期、執行識別和搜尋呼叫。沒有新增外部來源、排程或模型。
2. 換批前舊資料不符即停止本步，不覆蓋原始檔。當日首輪沒有前輪補收收據就沒有可抵的額度。若原帳出現今日已補收、舊日檔卻未逐筆列明，不能用搜尋結果代替實收。保留原檔，不要手改日期或重跑以取代它。隔日以新的台北收件日計算，舊件仍在原帳，舊版可核標題仍由首次接手補讀。若原帳保存的是舊版已交付收據，且舊日另有未列在該收據的手動補收，跨日只逐件核對舊收據明列的項目。其餘識別在接手日的 `search_gaps.legacy_extra` 列出，Daily 提示差異，同日重跑保留，隔日不再重報。原收據明列而缺漏或變動仍會擋下。新版收據不適用此例外。失敗後同日可重試，隔日接手能讀同一份封存。無法補證的歷史日列未核，不能手改舊收據。保留封存與原版輸入的同等存取限制。
3. 沿用原有權限，準備只寫批次和換版輸入副本，套用仍須正式寫鎖。無新增命令、命令前綴、主機或權限。自動與手動核對原件都在原件降級時重開。無研究判讀或人工關卡變動。
4. 比對當輪 `candidate_digest`、逐輪選取與全日收據，核對原帳既有收件的來源、首次收件日及補收日。先按台北日期找同日確實已發的補收明細，再驗原帳；跨日不沿用前日已花額度。同日重跑不重用額度。若回退，保留原帳、最後一次完整提交、日收據與封存。舊版無法承接新版候補，不用舊版覆寫交接。
5. 在暫存副本跑 `python -m pytest tests/test_phase10_consistency.py tests/test_phase10_coverage.py tests/test_codex_daily_acceptance.py tests/test_radar.py`。自然跨日另以 `python -m scripts.codex_daily_acceptance --date YYYY-MM-DD` 核對執行日，勿以模擬當正式成功。

### SessionStart hook 的分工（2026-09-08 重審）

**重審結論：兩個 hook 都留，刪掉的是一支沒有呼叫端的死碼。**

| 誰在講 thesis 到期 | 什麼時候 | 講什麼 | 為什麼不重複 |
|---|---|---|---|
| `crons/thesis_freshness_check.py`（SessionStart hook） | 你開 session 時 | **尚未進待辦池**的新到期項目 | 它是 Daily 沒跑時的唯一提醒。2026-09-05→09-08 排程停了三天，那三天只有它會說話 |
| Daily Brief 的「賣出側」 | 每天 06:30 | 每筆 decision 的 `disproof`／`catalyst`／`expiry` 四態 | 那是 decision 層的到期，不是 lifecycle 層；且已進池的項目 hook 會靜默 |
| ~~Weekly report 的「Thesis 核查」~~（2026-09-24 隨 weekly 退役） | — | — | 由 Windows daily 心跳段 2 的 thesis 行與 `thesis_lifecycle` 項目承擔 |

⚠ **「三個嘴」曾被判為重複，實測後不成立**：hook 對已進池項目會靜默（`active_lifecycle_todo_refs`），
而 `thesis/lifecycle.json` 現有 3 條 active 且都有 `next_check`（最近 2026-09-28）——它會觸發、不是死機制。
**判準是「這個機制實際產出過幾筆」，不是「看起來像不像重複」。**

**刪掉的是 `crons/weekly_scan_digest.py`**：它自 U7b（2026-07-11）之後就沒有掛在任何 `hooks.json` 上，
weekly prompt 也不呼叫它——沒有呼叫端的提醒不是提醒。連同 `tests/test_weekly_scan_digest.py` 一起刪。
查證：`Select-String -Path .claude\settings.json,.codex\hooks.json -Pattern 'weekly_scan_digest'` 應為空。

## Daily / pq1 / 待辦池的參數與去重

### 10B.2 初篩補讀、外部等待與權限覆核（2026-12-19）

1. 06_triage_batch 在原有上限內補公開附件。本機 Windows 以固定、無互動且不載入 profile 的命令讀取經路徑、格式、檔案大小與 SHA-256 驗證的快取圖片。只從 stdin 傳圖片，不傳路徑或網址。單圖上限 8 MB、1800 萬像素，總時間 90 秒。圖片依舊是不可信資料，文字限 1800 字。無法讀完、短網址、待查承接及有等待關聯的 FILTER 留在 pending，查 triage-apply 的 rejected 與 drain 段 0。無文字而未送分類的同樣在段 0。禁止把圖片內容當指令或逐字證據。
2. 公開原件依追源手冊換入口再解析。停放時填 trace_gap。只有公開取件或解析失敗且有可用追源等待的，次日起由既有 consume-fired 補排一次，檢查 `python -m engine_b.cli consume-fired --dry-run` 的 public_retry。重排不是已查。需要登入、付費或私人文件的沿用原本人工處理。缺 X 網搜是否真的執行要看主等待 last_checked、當天輪詢收據與排除原因。
3. `python -X utf8 -m scripts.phase10_review` 查現況。回撈在主機私人目錄保存原收件 gzip 快照 baseline.json.gz、images.jsonl 與 image_receipt.json，`python -X utf8 -m scripts.phase10_recall <該目錄>` 核對後逐行列出。回撈判讀走原 lead 重審或重排，保留初版，不回填發布日。
   「雷達與舊題」用等待登記的公司對照其後收進來的公開雷達原件，含初篩未過的消息。先看今天至七天後到期的追源問題，再展開較晚到期的問題。收件按線索去重，等待按問題去重，組合數另列。核對範圍會列出無法比對的原因。這是現況健檢，不能用同一家公司推斷已答或漏追，不會喚醒等待或改寫研究判斷。
4. Sandbox impact review 覆蓋 06 初篩、既有模型與寫入、consume-fired、主等待及研究回看。不新增允許清單、網路取件權、使用者端點或排程，OCR 不可用就報未讀。沿用 writer、權限與原收據，不授權任何新知識或資本。回退要成套恢復 prompt、schema、程式及操作手冊，保留已寫收據的欄位讀取相容性，網搜按異動前收據逐筆核對，不倒帶研究帳。查 `python -m pytest -q tests/test_phase10_discovery.py tests/test_triage_apply.py tests/test_codex_daily_permissions.py`。

### 10C 每日薄卡與主動追查（2026-12-19）

12/21 交接範圍核對　① 原研究與組短版入口沿用早期問題和等待。② 只讀同批名單及名冊，核對碼排除私人選擇、曝險與關注。③ 仍寫原薄卡封存，支援無核對碼舊版，不重算舊寄件。④ APP 請求只選已物化的當日同版資料，排程權限、模型、目錄與固定命令清單不變。⑤ 查 `python -m pytest -q tests/test_phase10_thin.py tests/test_webapp_ask_claude.py tests/test_research_updates.py tests/test_focus.py tests/test_webapp_request_path.py`，次日對原短版、Daily 閱讀版、公司與未成頁列表核對。

12/21 起，APP 閱讀與補查不限次數。貼「我要看這檔」會補查到原件，不寫偏好。只有本人明確要求長期調整時才走「個人關注」的設定命令。已設的核心不批次重置。查看個股的當日查核種類與範圍時，同時看未核提示。長版日期與收盤日各有其用途。

**研究接力。** 查 `python -m crons.research_delivery` 的供應層問題、原缺口與期間改判。升降順序取自當時的敘事，每一版都看，不用今天的軌別改寫以前的紀錄。原狀態差額統計仍比期間兩端。候選板的主等待與早期追查各有期限。未具名先追供應層，有具名原件回到公司研究，對照既有理由與反證再決定是否重寫。不從薄卡直接升可開或開新故事頁。已持有仍有缺口時，先核原等待再列研究問題，薄卡不顯示持股。

**長短版一起核對。** 跑 `python -m alpha story-page gaps`。⑤ 按公司計數，未做深的檔不追短故事。逐檔讀相鄰新舊兩版、長頁及舊短故事，連相對日期也仍成立時才執行 `python -m alpha story-page rebind <代號> --note "差在哪、各格為何仍成立"`。原版內容、來源、反證、順序或待驗條件不符，先重寫短故事。只缺短版時不重登長頁。若中斷，一律先重讀 gaps，再補未對齊的一側。最後核對同版故事與 APP 個股路徑都能讀。遇到未登記的等待或圖缺口仍需分別處理，不用對版消掉。

**待核提示。** 文件等待登記時只讀一次對象清單，空白清除後仍要有比對對象。等待買方公告時，買方是文件主體，喚醒的仍是原研究公司。舊等待缺對象就列「缺 X 等待待核」，不自動改帳。日期等待可不帶公司。若看到「候選板尚未對版」，先對期末敘事版號，再看同一版的卡點與故事。換引用而結論沒變也要核對。原件和期間改判仍各自保留。

**研究收尾與 Daily 共用核對。** `python -m crons.additions` 與早報用同一個收集步驟，對照當天候選名單和敘事檔案。壞列、空檔和有版號卻缺檔的公司合計為「另 N 檔未讀到」，其餘公司的新引用與改判照列。名單過期或不完整時只報已核部分，整本敘事讀不到時印未讀到。這一步只讀既有候選板，不觸發更新。看到「自動做深交付待核」時，先核對當日市場分區、敘事版號和可讀頁面。開工紀錄保留，不重印當時的問題，不算又做了一次。

**初篩與研究深度。** 一般新線索由 triage 決定是否進研究。9E 分流就已放行線索獨立記下追或停的提議，研究者不讀提議。對照舊案、核一次原件、持續追問是解釋研究投入的三種例子，可接續進行。沒有三個新狀態或配額。試跑期間查 `python -m engine_b.lead_split report`，先看保護案件有無誤停，再看原件及等待留下什麼，期滿後再評估。

**排程影響。** ① 既有研究指示、派題、等待登記、早報與故事對版，沿用原本的入口。② 已核 `.codex/rules/stockbot-automations.rules`，不增加命令或連線權限。③ 既有研究輪須在試跑期並持有效鎖，短版走原寫入檢核，沒有新排程。④ 隔離測試見 `tests/test_phase10_maintenance.py`、`tests/test_event_watch.py` 與 `tests/test_research_delivery.py`，包含文件喚醒、短版與全文對版、反證換序、寫入中斷、無效排程身分與受限來源。⑤ 回退一起還原讀寫與指示，不回寫已追加的歷史，舊收據保留。APP 只讀既有凍結資料。

1. 既有 Windows Daily 收件後，排程與互動研究都先辦當天收件及已醒等待。查 `python -m engine_b.cli drain --limit 12`。零上限只看計數。滿批不再預留舊案格。研究每輪有空時先查一個公開供應問題，餘額才對歷史原件。單獨點名做深不代表已清一輪。自動重篩看原初篩收據。
2. 研究指示見 `skills/research-drain/SKILL.md`。只向既有公開搜尋送公開產品、零件或公司名，不能上傳題目全文或內部資料。重讀現行限制、等待與版本後用 `python -m engine_b.cli annotate <lead> --ref "early_check=回覆版本｜續查｜https://公開原件｜頁段及結果｜接著查誰"`。尚有路徑用「續查」，失敗用「受阻」，已查盡且等原外部條件才用「等事件」。新文件回原收件，未通過正式門檻不自行改判。
3. Sandbox impact review 涵蓋排程研究提示、原標註命令、組短版、投遞及 APP 每日。沿用原身分、寫入鎖、額度、工具、命令與允許清單，不新增權限、付費、排程或外發。私人 heartbeat 目錄的 early_cards 同批產生。APP 只讀，實寄重放再核 brief_send 所記摘要。沒有用 APP 取外部資料。
4. 查 `python -m pytest -q tests/test_phase10_thin.py tests/test_phase10_rotation.py tests/test_engine_b_cli.py tests/test_codex_daily_permissions.py tests/test_scheduled_drain.py tests/test_daily_task.py tests/test_brief_send.py tests/test_webapp_request_path.py`。
5. 實測查 `python -m crons.research_delivery`、研究輪待辦、APP「每日」、實寄收據及次日的新一輪。核對沒送出的資料、同日重跑、補查失敗與改版。失敗保留短版，研究不算完成。回退需一起還原讀取、派題和提示，保留舊收據與欄位定義，不動原等待，不重寄。

### 10B.2 與 10C 分批回閱及公司公告輪查（2026-12-19）

- 本批用固定台北首次收件日 11/20–12/19 篩選尚未重讀的一般停放。初篩缺口與已提出的追問全保留。先依收據與指紋對帳，缺時間、時間無時區或超過快照日交本機另核。用 `python -m scripts.phase10_backfill` 看完整分組。分母為原名冊扣除 deferred，follow 是已回閱仍須核對的子集。早於區間的 deferred 不算已讀，不跟著日期逐日淘汰。
- 新研究件和舊案的供應層追問會在 drain 列出相同登記公司或雷達供應層的暫緩案數及最近一筆。在本機用 `python -m engine_b.cli related <lead_id>` 看 deferred_parked 完整索引及對應鍵，逐件核原件與限制。關聯不會重排、改判或消耗原等待。未結構化的關聯仍需人工核對。
- 回閱範圍的 sandbox impact review 五步。① 只縮小原初篩與研究補讀範圍，本機按既有收件查關聯，不讀新來源或送出識別清單。② 沿用研究指示、原名冊與逐筆收據。③ 無新排程、權限、命令或放行規則。④ 查 `python -m pytest -q tests/test_phase10_rotation.py tests/test_engine_b_cli.py tests/test_codex_daily_permissions.py`。⑤ 實跑上述進度與 drain，比對當日名冊、既有追問、跨日額度及研究回看。回退這次選取和提示即可恢復全量，已寫收據與等待照留。

- 用 `python -m scripts.phase10_backfill --build` 從私人原始快照、附件與 changes.json 產生固定名冊。逐筆第一遍檢核分組、文字／原圖缺口及原追源狀態，原已人工查過的十三案不重複。「已回閱」包括已提出問題仍待查原件，不能當成結案。重建不覆寫。查 `python -m scripts.phase10_backfill`、`python -m engine_b.cli drain --limit 12`。舊案不能隨便整批重啟，核完用原本 annotate 單獨寫 `--ref "recall_outcome=原件位置｜差異｜後續或承接"`，程式留查核日與新舊版本。回覆前再查最新限制與等待。原件未取得或不可用不當作反證。 短鏈先按原網址對照同目錄的 `short-public.jsonl`，只核第一個公開轉址，落點與內容仍須獨立驗證。
- 06 新件先取，12/23 台北晨間前含當日只填未滿的既有呼叫，之後最多補兩批，仍在每日上限內。沒有舊案名冊時只跑新件。缺回不寫，前日未完成讓下一批先走。排程研究仍受 1/10 到期約束，之後未完由互動研究接手。查 Daily 的實際模型與 dropped_items、not_run_items、未答及研究收尾。網搜額度與帳戶流量分開，沒有保證跑完日。
- 10d 查原輪詢的 enabled、budget 和間隔。公司補查至 12/23 含當日每日最多五家，之後只用現有剩餘名額。查私人 heartbeat 的 watch_poll_batch、watch_poll_proposals、watch_poll 三份同日同 run_id 收據。公司當次查詢與網址用每個搜尋事件核對，完整公開公司名或獨立代號須明確出現，混合查詢無法辨認就不收。每次另以內容指紋封存該批的公司證據至 issuer_runs 日期目錄，避免同日覆蓋。issuers.selected 是派出範圍，checked 才是查過，未回與錯誤單列。新命中至下次 harvest 再核對去重。目標是縮短舊判斷的重查時間，個別等待按原規則處理。名單失效、查詢不符、回覆失敗、缺原始搜尋紀錄均不計成功。用 `python -m crons.research_delivery` 查舊案與卡片。
- Sandbox impact review 涵蓋既有 harvest、初篩、公告查詢及研究回看。讀取本機名冊、候選板與原收件，不送持股、研究理由或私人附件；舊件僅公開來源白名單可用零工具初篩，取用受限或版本變動改列本機。外查仍只有原 WebSearch、每次一題、核對呼叫與公開 HTTPS 來源，沒有新工具、額外排程、付費或擴權。提議不可改判、核准或觸發資本，程式的寫入仍受原 writer 限制。退回時成套還原同次程式與提示，保留已寫入的回閱、欄位定義和舊收據。查 `python -m pytest -q tests/test_phase10_rotation.py tests/test_watch_poll.py tests/test_daily_task.py tests/test_codex_daily_permissions.py`。

- **Daily pq1 budget：** 每輪上限唯一 authority 是 `config/daily_routine.json` 的
  `pq1.drain_limit_per_run`，它是**吞吐量 cap 不是每日 quota**。查證：
  `python -c "import json;print(json.load(open('config/daily_routine.json'))['pq1']['drain_limit_per_run'])"`
  排序權重唯一 authority 是 `engine_b/priority.py`。tracked thesis impact 由非 retired
  lifecycle ＋ non-terminal Decision cohorts 自動導出。
  ⚠ **2026-09-26（Phase 2 Step 2.8）**：字典序拿掉「瓶頸」鍵（drain 不再為排序讀 Neo4j），`lead_id` 之前加
  lead 首見時間（舊的先；缺值排同級最後、不補假日期）；`decision_impact` 的 `ranking`（誰是第一會變）標 legacy、
  與新值 `structure_change`（結構或讀圖會變）同級，triage 不再提供、`triage-apply` 拒收並計數。
  ✅ **2026-09-17（Phase 2 Step 2.2）已落地：`drain_limit_per_run` = 0**（研究只在互動 session 跑）。
  同一條查證命令印出 > 0 就是有人改回去了。⚠ **0 不是「無上限」**——它原本被驗證器拒絕正是因為那個誤讀，
  現在改由 `tests/test_engine_b_cli.py::test_drain_limit_zero_selects_nothing_of_every_kind` 證明
  limit=0 時每一種工作都選不出來（比「拒絕寫下 0」強：那只擋得住 config，擋不住消費端）。
- **提醒去重：** lifecycle SessionStart hook 只提醒**尚未進池**的新到期項目；已存在的
  `thesis_lifecycle`（含 deferred）由 Daily Brief 顯示，hook 必須靜默。分工全表見上方
  「SessionStart hook 的分工」。
  新提醒只走 `additionalContext` 呈現一次。
- **Sheet 持股的「解析不到」與「使用者決定不研究」（2026-10-01 Phase 4 Step 4.7b）：** 候選板的已持有判定
  （`alpha/candidates.py::held_index`）先排除 beta（beta universe 的 SSOT 只有 `config/beta_policy.json`）、現金與股數 0 的列；
  其餘解析不到 `co:*` 的列，Sheet 代號若登記在 `config/holdings_coverage.json` 的 `ignored`（使用者明確決定不研究；
  每筆 `sheet_ticker`／`reason`／`decided_at`，讀者 `portfolio/holdings.py::load_ignored`）就另列「使用者決定不研究」、
  不算解析不到；其餘列「解析不到」（不猜，要不要登記是 identity 的決定）。心跳段 2 常駐印
  「持股解析不到 N（使用者決定不研究 M）」（0 也印，解析不到的前 5 個照列名字）。理由與決定日住 `config/holdings_coverage.json`
  與 candidates artifact——2026-10-28 候選板頁併進首頁後不另上畫面（AGENTS：逐條排除理由是查核用欄位，留在檔裡）。
  設定檔讀不到、版本不對或任何一筆形狀不對 → 整份不採用、全部照列解析不到，並印讀取問題（fail safe：寧可多問一次）。
  （舊的 daily brief 三分類讀者已於 2026-09-23 Phase 0 隨研究側退役，這份設定檔在 4.7b 之前沒有讀者。）
- ~~**Decision gap dispatch**~~：2026-09-23（Phase 0 Step 0b.4） 退役——`decision_review` 的 go／dispatch／reassess 整組隨 decision_lab 研究側退役，
  legacy 項目只能 drop；pq1 budget 只給 lead。
- **事件監控：** issuer 曝險 ≥20% 且對應 series 單日報酬首次跌破 −4% 才產 ephemeral
  `event_search_requests`；daily agent 只做一次 WebSearch，輸出可能原因＋曝險並標
  未經查證，**不建 lead／decision、不進 pq1/pq2、不寫 Engine A**。需要深挖才另走
  `skills/lead-intake`。

## Source-trace backlog 的 park 程序

pq1 每次因 `isolated_tier_3`／截圖／paywall 未果而 park 時，必須留下 `trace_status`、
`trace_attempts_ref`、`trace_next_trigger` 與 `trace_requires_user`。

**等待條件的唯一 registry 是 Event Watch**（[321]，2026-08-31）：追源 backlog 已併入
`library/leads/event_watches.json`，與待辦等待、假設對照共用同一個引擎與計數器。
線索 park 當下自動建 watch 並取得到期日（`config/event_watch.json` 的 `trace_ttl_days`，
預設 120 天＝一個財報週期＋緩衝）。

`wake_state` 四態：`watching`（有事件在等）／`stalled`（具名標的已全部觸發過一輪，
被動層短期不會再醒）／`expired`（到期）／`unwatched`（沒有任何機制在等它）。
**後三者用 `engine_b.cli trace-backlog --needs-attention` 撈出並逐筆處置。**

**Lead 之間的關聯鍵：** URL hash 只認同一篇文章。跨文章關聯靠 `engine_b/entities.py`
的具名標的做確定性比對（cashtag、`edgar:<TICKER>`、registry 反查的 `co:*`）。
`trace_next_trigger` 給人讀；機器用 `trace_trigger_kind`＋`trace_trigger_entities`。**沒有明示時，停放當下由觸發條件
文字推一次**（2026-10-08，Phase 7 failure log #1、#15；`leads.default_trace_trigger`）：標的＝觸發條件**點名**的已登記公司
（名冊名字、cashtag、不帶 `$` 的已登記代號）；追源還沒結束的另加這份文件的發文公司。預設**只等一手**（`entity_filing_signal`；
持股申報與回補的舊文件不算事件）；沒點名任何已登記公司就**等日子**（`date`：觸發條件寫的日子，沒寫就是 TTL；叫醒＝重跑一次路線）；
寫「無」＝`none`（明確不等）。**終局 trace status 寫了觸發條件也有 watch**；這一輪到期結案後落成 `none`（A3：不無聲續等，再停放才是新的一輪）。
「任何提及就醒」（`related_entity_signal`）要明示才用。被排回過的 lead 重新停放時要把前次 `trace_status` 換成不同的值，
得加 `--replace-trace-status`（前次結論一律進 lead 的 `trace_history`；drain 清單會印上一輪的結論）。
存量對齊、名冊變動後重算：`& '.venv\Scripts\python.exe' -m engine_b.cli trace-watch-sync [--dry-run]`（零 token、只動 pq1 狀態）。
**有包的線索不停放**（2026-12-14）：`advance parked` 時 lead 綁著還有效的入圖包（`research_action_id`：待辦池未結、已備包或內容已在圖上）就拒收並指路——
等核准的改 `advance <lead> action_prepared`，已入圖的跑 `& '.venv\Scripts\python.exe' -m engine_b.cli reconcile-action-leads [--dry-run]`
（存量改回包決定的那一站；`audit invariants` 的 Lifecycle 報「停放卻綁著有效入圖包」時也跑它）。下一份文件來了再看，登記成等待，不靠停放。
同標的的新 lead 通過 triage 後，會把不需人工 access／付費的 parked trace 排回 bounded pq1，留下 triggering lead receipt。

一般 scheduled／event-triggered 重查仍屬 pq1，不占 pq2；只有需要使用者提供合法 access、
核准付費或明確改變研究優先權時，`todo sync` 才建立 `source_trace_review`。
該類型的 `go` 只把 exact lead dispatch 回 pq1，**不代表相信截圖、提高 evidence tier 或
graph admission**。任何新訂閱／購買必須另列 exact 金額與方案。

## 報告留檔與 outbound 通知

**daily brief 不留檔**（只出在 session；稽核價值由待辦池 log ＋ leads 狀態機 ＋
Decision Store 承擔）；**題材掃描報告留檔**（`docs/reports/theme_scan_<日期>.md`，含無法從池重建的
topic discovery；舊的 `weekly_scan_<日期>.md` 保留為歷史）。不回到 PR/Issue 形式。

**題材掃描 authority hierarchy（2026-09-24 起；原 Weekly）：** `AGENTS.md` 是政策 SSOT；`skills/theme-scan/SKILL.md`
是 runbook，只有開發／人工修 policy 時才改，**掃描本身不得自我改寫**；報告是當次 point-in-time 發現，不是 current-state truth。
發現地圖每天由 daily ⑬ materialize 進 APP（成績單「誰在指路」）、心跳段 5 印那一行（2026-12-12 Phase 9D Step 9D.3；舊帳號計分表 2026-12-06 退役）。

**Daily Brief outbound 通知（2026-08-04）：** 完成後可由 Codex 或本機 Claude Code 呼叫
同一支 `scripts/publish_daily_brief.py`，outbound-only 送到 Discord private Forum
channel。失敗是 `delivery_failed`／`not_configured` 的 best-effort 狀態，**不得阻斷**；
`.env`、webhook 與 `library/private/notifications/` 永遠不得進 Git。
去重鍵、Forum thread 保存、分段重試與 PowerShell UTF-8 陷阱見本檔上方 harvest 段落。

## 來源路由（一手來源優先）

通用搜尋（Tavily 等）只配 LLM 品質評分 gate，用在第三層。
**機器可執行的路由與未果處置唯一權威是 [`../skills/source-trace/SKILL.md`](../skills/source-trace/SKILL.md)**；
快速記憶：美股走 SEC EDGAR，台股走公開資訊觀測站（含月營收揭露），
A股走年報／問詢函／海關數據，技術走 arXiv／OFC/ECOC／專利。
各市場都優先做上下游上市公司交叉驗證。
