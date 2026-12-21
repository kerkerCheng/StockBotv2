---
name: daily-brief
description: >
  互動 session 的每日核准迴路（2026-09-24 起**只在互動 session**；無人值守的每日訊息是 Windows daily
  的心跳）：讀當天 daily 的輸出與待辦池現值，把今日決策與到期 thesis 聚合成一份 action-first 的
  Daily Approval Brief，給 pq2 建議與批次指令。持久現況（結構／資產配置／研究缺口／在等什麼）自 2026-09-08
  起住 APP，Daily 只印較昨變動。使用者用一行批次語法
  （`1 3 7 go 4 drop 5 6 pending`）
  核准。當使用者說「daily brief」「今天有什麼要處理」「跑每日摘要」「有哪些待判斷」「今天需要
  動作嗎」時使用。三道閘門不放寬：graph admission 必經核准、深挖由 priority/使用者驅動但入圖仍
  核准、live 資本永遠人工。本 skill 不下單、不自動入圖。觸發詞：daily brief、
  每日摘要、今天有什麼、待判斷、今天需要動作嗎。
---

# Daily Approval Brief Skill（v2）

> **讀法（2026-12-12 Phase 9D Step 9D.8 重排）：** 四段——① 這份 skill 回答什麼 → ② 現在照做的步驟（Step 1–8） → ③ 每一步的終局 → ④ 不做的；每段第一句是結論。
> 事發經過搬到同資料夾的 [`HISTORY.md`](HISTORY.md)（不自動載入）；含退役機制名稱的退役註記留在原步驟裡當剎車（搬過去會讓 `scripts/retired_mechanism_grep.py` 的白名單變長），④ 列出它們各在哪一步。
> **Step 5 的「待核准項目的內容密度」到「收尾建議摘要是義務」是所有 skill 共用的呈現契約，`AGENTS.md` 指名「不可退讓的一條」住這裡**——「不含」欄逐項寫出最相鄰的未授權動作、不得假設使用者能從 `co:*` ID 或內部術語還原主詞；瘦身時一個字都不刪。

## ① 這份 skill 回答什麼

**使用者在互動 session 說「daily brief」時：讀當天 daily 的輸出與待辦池現值，組一份 action-first 的 brief，給 pq2 建議與一行可複製的批次指令；不重跑 daily 已做的步驟、不下單、不自動入圖。**

### 定位一句話

**每天一份 action-first brief；routine 先把 PASS 線索研究成 prepared RA，使用者只核准完整 pq2。**

系統做便宜的 harvest／triage，再依 priority 自動 drain pq1 到 prepared；人工判斷要不要入圖。
無事時 brief 是一行 `MONITOR`。三道閘門永不自動：graph
admission 必經核准 exact 對象、深挖由 priority 排序但入圖仍核准、live 資本永遠人工。

> **介面是對話，不用 GitHub UI。** 現行排程是 Windows daily（見上）；本機 Claude Code 或 Codex 互動
> session 執行本 skill，直接讀 repo、private runtime 與 `todo_pool.json`。本階段提到 Claude
> 預設就是 Claude Code 本機；遠端操作走 Claude Code Remote Control 連同一個本機 session，
> **沒有對外的寫入入口**（遠端 graph server 與 connector 已於 2026-09-25 Phase 2 Step 2.1 退役）。
> 決策與 private authority 寫入只在本機；所有需要使用者決策的項目一律先進統一待辦池，brief
> 不自行重編號。pq1／pq2 定義見 CONCEPTS.md。

### 只在互動 session；無人值守的每日訊息是 Windows daily（2026-09-24 Phase 1 Step 1.3 起）

>
> **無人值守的每日訊息是 Windows daily**（`StockBotv2-Daily` → `crons/daily_task.py`）：它每天抓資料、跑機械段、
> 外部雷達（依 `llm.executor` 只開網頁搜尋提議、程式驗證後寫 secondary lead）、
> triage（零工具提議、程式驗證後寫入）、materialize、組零 LLM 的心跳並發 Discord——**每天一則**。
> 2026-10-07 起 Discord 那一則是**短版** `brief_<日期>.md`（lead 抓了什麼、市場大事、待你決定、狀態與健康度、下一次研究；
> 前兩塊是 ⑪c 零工具寫的 TL;DR，每句指得回當天的 lead）；完整五段照樣在 `heartbeat_<日期>.md`。
> 2026-10-28 起短版的 Discord 排版：開頭 `## 10-28 Daily｜球在你 N｜⚠ k`（＝討論串標題）、每段 `### ` 一則、說明用 `-# ` 小字、
> 批次指令單獨最後一則（版面規則住 `crons/daily_brief.py` 模組說明，分則規則住 `notifications/publisher.py`）。
> **2026-12-10 起短版等排程 drain 收尾才寄、最晚 07:30 照寄**（`crons/brief_send.py`；daily 05:10 開跑）：開頭那一行之下是
> 「排程 drain｜今天 跑完 HH:MM–HH:MM／還在跑…」——講**今天**這一輪（原本在 ④、講昨天）；所以 ⑤ 是 drain 跑完的數。
> 互動 session 讀 `brief_<日期>.md` 前先 `python -m crons.brief_send status` 看寄的是哪一份（drain 收尾或照寄；照寄後 drain 收尾
> 只重組檔案、Discord 不寄第二則——那時檔案比使用者手上那一則新）。
> **短版頂端與 ⑤ 第一行都是機械導出的（Phase 9E）**：頂端「今天多了什麼」三格＋候選狀態移動讀 `python -m crons.additions`（9E.2）；
> ⑤ 第一行（「研究面最新到…」／「這一輪沒清完：…——明早排程自己接」／「之後新進 N 件」）由 `engine_b.todo_ledger.next_prompt`
> 從最近一輪的收尾紀錄導出（9E.1）——互動 session 給「下一步貼」建議時照它說，**不因為流進新東西叫使用者貼 `/research-drain`**；
> 一輪的終點、收尾的順序（①結帳 →②今天多了什麼 →③決策區塊與批次行 →④否定結果 →⑤守門做了多少）住 `skills/research-drain` ①／⑤。
> Codex 不在任何無人值守步驟裡；舊的 Codex daily prompt 逐字封存於
> `docs/archive/2026-09-24-codex-daily-brief-prompt-v1.8.md`（不得再執行）。
>
> 使用者在互動 session 說「daily brief」時，本 skill：①讀**當天 daily 的輸出**（執行紀錄
> `library/private/heartbeat/daily_run_<日期>.json`、心跳 `heartbeat_<日期>.md`）與待辦池**現值**；
> ②給 pq2 建議與可直接複製的批次指令（呈現契約見下方「待核准項目的內容密度」與「收尾建議摘要是義務」——
> **這兩節是所有 skill 共用的，本次一字未改**）。**不重跑 daily 已做的步驟**；daily 沒跑或某步失敗時，
> 照 `docs/OPERATIONS.md`「Daily」節補跑（整輪 `python crons\daily_task.py`，或只補失敗的那一步）。
> 研究（pq1 source-trace／extract／prepare RA）走 `skills/research-drain`；本檔下方 Step 3 的判準是它沿用的那一份。
> 本檔任何句子與 `AGENTS.md` 衝突時以 `AGENTS.md` 為準。

## ② 現在照做的步驟

每日關注用 `python -m crons.focus status` 讀同日排程收據。核心逐檔核，觀察報重要變化，未檢列出。中國 A 股預設另列背景，保留既有等待與供應鏈查核。「不要」是研究判斷，個人選擇只認原本的決策收據。研究換版與待個人選擇分開，例行查核自動接續。`我要看這檔 代號` 只作加查，不改關注。只有本人明示長期追蹤才另依個股閱讀流程調整。手機晨報先講會改變原假設的證據、時間與未核缺口，同一事件只講一次，逐檔指出差異。沿用同一份查核中的事實、影響、累積理由和下一查。無詳頁或原理由相同也要說新事實。只有標明「值得重看」或原期限到期才提醒重看，「研究更新」不催選，「延續追蹤」不當新消息。核過無新增合併。版本或收尾無法核對不得顯示為維持。待核人選與文件分開，補查列件與實際完成分開。

**八步依序：補 daily 沒跑成的 → triage → 機械段與 pq1 → 決策佇列與到期 → 同步待辦池並照呈現契約組 brief → 使用者回批次指令才 dispatch → 收尾物化 → 預設不發通知。** 每一步做完長什麼樣見 ③。

### Step 1 — 本機資料更新（零 token；Windows daily 每天已做，互動 session 只在它沒跑或失敗時補）

先看 daily 今天有沒有跑完：`library/private/heartbeat/daily_run_<日期>.json` 的每一步 status。
全部補跑用 `& '.venv\Scripts\python.exe' crons\daily_task.py`（⚠ 會發一則 Discord；不得持有 interactive 鎖）；
只補一步時照下列單支命令：

```powershell
& '.venv\Scripts\python.exe' crons\harvest_leads.py
& '.venv\Scripts\python.exe' -m engine_b.cli harvest-health
& '.venv\Scripts\python.exe' engine_c\etl_yfinance.py
& '.venv\Scripts\python.exe' scripts\daily_beta_snapshot.py --format markdown --risk-view changes
```

第一支抓 X＋RSS＋EDGAR watch 新項，以 `since_id`／URL-hash 去重；第二支刷新 Engine C financial snapshots。
第四支對固定 ETF／權值股 universe 刷新 Engine C TechnicalObservation，再由 Engine D 產**目標配置差距
＋相對水位**。**beta 不回答「今天該不該投」**，只回答兩件事：各 sleeve 距目標配置多遠、每檔在什麼水位。
Runtime／JSON 只保留一條
`self_funded_supported_range`：共同可投資現金池固定等於 `Portfolio CASH − cash floor`，cash floor 以上
全部可供 Alpha 與 Beta 使用；2026-08-29 起它就是**可部署現金本身**，不再乘任何 pace 或單輪比例。
不得再推導 5% operating reserve、3% alpha reserve、planned outflows，
也不得恢復 Sheet／household 雙 cash view。Alpha／Beta 如何分配由 `config/target_allocation.json` 的目標配置
比例（錨點不是 gate）、單筆上限與風控另外決定，不能用 cash reserve 偷渡固定 sleeve 比例。
`Capital Authority` 以 `spreadsheets.readonly` 只讀 `cash_floor` 與 `credit_facility`；cash floor 缺失、stale 或 FX
錯誤時，單一 self-funded range fail closed 歸零。`contingent_credit_available` 只顯示為「未動用貸款額度」，
另列已借款與估計利息，明標不算自有現金；
`loan_funded_supported_range=manual_review_required`，且**貸款 tranche 不適用配置建議**，仍走 Capital
Authority 的逐次 explicit manual review。Portfolio cash 仍是自有 cash 唯一 authority，undrawn
credit 不進 NAV／cash／allocation。行情／capital telemetry 不進 pq1，recommendation
不推定 choice／fill，也不推定 draw，且不寫 Google Sheet。fetch／parse 失敗各記 harvest_log；
訊號整組已於 2026-08-29 移除（commit `6aa31de`）——三態動作、RSI／MACD／tier、`signal.baseline_pace`、
單輪 campaign budget 百分比與「每 5 個完整交易日主動提醒一次」的節奏都不得復刻，改名成
「熱度」「節奏」再放回排序或尺寸同樣禁止。查證：
`python -c "import json;print(sorted(json.load(open('config/beta_policy.json'))))"` 不應出現 `signal`。
**解析失敗 ≠ 無新文**。每筆失敗必須保存 `failure_class`；最新一次仍失敗的來源由
`harvest-health` 持續顯示。**來源失敗不得改寫成「零筆」／`no_result`**：保留結構化 failure、讓受影響資料
fail closed；同一來源後續成功才算 recovered。暫時性 transport error 只允許該命令**既有的 bounded、idempotent
retry 作最後一步**（例如 TWSE bounded retry、Discord 每段最多 3 次）；不得重做已 checkpoint 的研究或 authority
mutation。⚠ 2026-09-24（Phase 1 Step 1.3）：原本這裡是 Codex scheduled task 的權限契約（`.codex/rules` 的
fixed entry、首次呼叫就命中 exact rule）——Windows daily 不經 Codex、`.codex/rules` 已清為 0 條，那一整段隨機制退役；
Windows daily 的可執行面是 `crons/daily_task.py` 的封閉步驟清單，由 `tests/test_daily_task.py` 逐項守。
`insufficient_history`／`unavailable`／`stale`
也必須在健康段落明示，並讓受影響那一列的相對水位標為不可信而非靜默消失；
**單檔行情降級不歸零共用 self-funded range**（已無逐檔區間），只有資本 authority 失效或硬擋才歸零。Windows 本機與
scheduled task 一律使用 repo `.venv`，不要依賴父 shell 是否剛好 activate。
Engine C 同一筆 observation 保存 adjusted-close 的 1／5／20-session return；Engine D 呈現的行情心跳與
相對水位**一律取自該商品自身 provider symbol**：TQQQ 不得冒用 QQQ（2026-08-29 實測水位 69% vs 85%），
00631L／006208 不得冒用 0050。這條原本規範訊號基準，訊號拔除後改規範水位。Engine D 再把這些資料組成
Mobile-friendly 燈號。**燈號只表達行情資料狀態，不表達投入建議**，必須配 `行情正常／資料不足／歷史不足`
文字，且不構成 live permission。
每個商品的 1 日漲跌前必須明列商品自身的最新完整交易日 `YYYY-MM-DD`；即使所有 sleeve 都「到位
（區間內、無偏好）」、今天沒有任何配置缺口，主力逐檔行情表仍是每日心跳，不得省略或濃縮成狀態句。
`stale`／`quarantined` 時改列官方 reference 日期與當日漲跌並附降級原因，不得把最近收盤誤稱即時今日行情。
燈號與文字不得在 agent 摘要時省略：🟢 `行情正常`、🔴 `資料不足`、⚪ `歷史不足`。
🟡 與舊語意 `可評估／冷卻／排序中／觀察／暫停新增` 已於 2026-08-29 廢止，不得回填；
若使用者只看到顏色而看不到狀態文字，視為 brief 缺欄。
內部 `etf_leverage.nominal_weight` 的人類標籤固定為「槓桿 ETF 資金占比」；乘上 2x／3x 後的
`effective_weight` 才稱「換算槓桿曝險」，不得再輸出模糊的「名目槓桿」。目標配置比例顯示為
「目標 40.0%｜容忍區間 ±5.0%」，並解釋分母是**已投入的非現金部位**，不是 NAV／現金／單輪預算。
Portfolio risk 另以 ignored append-only JSONL 保存 aggregate snapshot：Daily 只顯示門檻跨越／狀態翻轉，
要完整快照時（互動）用 `--risk-view full --no-record-risk`。硬擋包含 ETF nominal／effective 槓桿 cap、
總曝險 cap、callable debt cap 與 investment policy 的 5% 單筆上限；issuer concentration 與 alpha 總量只警告。
`issuer_loads` 是已知、partial ownership look-through，不是完整 ETF 成分，也不含 Engine A 上游依賴；
coverage 為 `partial` 時一律顯示「已知至少 X%」，不得輸出成完整曝險估計。
若輸出 `event_search_requests`，只對該 packet 做一次 WebSearch，列可能原因、曝險與「未經查證」；不得
建立 lead／pq1／pq2、不得寫 Engine A／C／D authority，深入研究必須另走 lead-intake。

**Alpha live 部位的事件監控是另一條管道：`alpha_position_events`（2026-08-25 補）。** 它由
`alpha/position_events.py` 產出（行情由 `alpha/providers/close_series.py` 取），觸發依據是「**該 cohort 有沒有 live fill**」而非曝險占比——
beta 的 20% 集中度門檻對單筆上限 5% 的 alpha 結構上恆不觸發（L14 第 4 點的「恆滅」）。處置與
`event_search_requests` 完全相同：一次 WebSearch、標未經查證、不建任何 authority。輸出時**必須同時給
單日跌幅與距進場損益**，後者才是使用者實際承受的數字。`alpha_position_events` 為 `null` 代表這個 surface
不提供該能力（如遠端受限 surface），與空 list（有部位但今天沒事）不是同一件事，不得混用。

⚠ **但它現在沒有接上（2026-12-12 Phase 9D Step 9D.8 查）：** 唯一的接口 `briefing/sources.py::fetch_alpha_position_events` 讀的是凍結舊店的 `open_live_positions`，沒有任何呼叫端——每天的 alpha live 部位只有心跳段 4 的回撤，沒有事件 packet。上面的處置規則留給接上之後；在那之前，部位表的監控覆蓋一欄照實寫「不在事件監控內（只印回撤）」，不得寫成覆蓋中（與 `skills/alpha-status` pane 4 第 3 點同一句話）。

### Step 2 — Triage 新 pending leads（依 signal-triage 判準）

```powershell
& '.venv\Scripts\python.exe' -m engine_b.cli list --status pending --by-priority --tracked <已追蹤ticker>
```

default store 的 Google Sheet 持股不可讀時，priority list 必須 exit 2、
fail closed（2026-09-26 起排序不再讀 Neo4j：瓶頸那一鍵隨跨檔排序退役）；不得把持股靜默降成空集合後仍宣稱已依完整 priority 排序。

對每條**新** pending lead 套 `skills/signal-triage/SKILL.md` 五要素判準。判斷完用本機 CLI 寫回，
並帶上 priority flags（供 pq1 排序）；PASS 必須傳
`content_type`／`decision_impact`／必要的 `payment_direction`：

```powershell
& '.venv\Scripts\python.exe' -m engine_b.cli triage <lead_id> --go --tier 3 --reason "<要素>" --content-type <type> --decision-impact <impact> [--payment-direction <direction>] [--classification-reason "<分類理由>"] [--contradiction] [--novelty] [--independent]
& '.venv\Scripts\python.exe' -m engine_b.cli triage <lead_id> --no-go --tier 4 --reason "<為何篩掉>"
& '.venv\Scripts\python.exe' -m engine_b.cli classification-health
```

triage 寬鬆（關聯性與可引用性是硬指標，其餘軟指標命中即 go）；no-go 也記 reason。`tier` 是來源初步
分級，**不是** evidence tier、不影響入圖強度。priority flags（矛盾/反證、新穎、獨立來源）只供 pq1 排序。
PASS classification 的封閉字彙與判準只認 `skills/signal-triage/SKILL.md`／
`config/lead_classification.json`；health 非零必須在健康段逐筆列出。缺分類 lead 不進 drain 排名，
但不得因此隱藏或自動 FILTER。

### Step 3 — 先清機械段，再 pq1 drain（priority，可續跑）

每日短版 ④ 和完整心跳列「研究回看」。Daily 只讀狀態，不開評測。兼跑研究時，依 [Drain](../research-drain/SKILL.md) 接手[例行回看](../research-eval/routine.md)，即使沒有線索也要看。欠件留給下一輪，獨立盲測由互動輪主動提出，不要求使用者另叫 skill。

**機械段（2026-09-09 研究閉環 P5 起由 Daily 每天跑；零 token、不吃 drain_limit_per_run）：**

```powershell
& '.venv\Scripts\python.exe' -m engine_b.cli consume-fired          # 段 1：fired 的追源 watch 排回 pq1（sandbox 內）
& '.venv\Scripts\python.exe' -m engine_b.todo sync                  # 段 1 的 pq2 型翻醒（既有）
& '.venv\Scripts\python.exe' -m engine_b.todo standing-go --run     # 段 2b：常規授權類別（2026-12-06 Phase 9A Step 9A.3 起不在 daily：常規清單為空；CLI 留著手動相容）
```

⚠ 2026-09-22（Phase 0 Step 0a.1）：原本這裡有第三支 `engine_b.todo reassess-stale --run`（段 2）。
段 2 隨 decision_lab 研究側退役，**佇列段序的封閉字彙已移除那一段**，所以它既不是機械段也不再有 rule。

這幾支的輸出數字進 brief 首屏的「今日自動清了 N」計數器（見模板；第三支 2026-12-06 起不在 daily）；skipped 逐筆列理由。**判斷類（forward view、
decision gap 研究）不在 daily 自動做**——LLM 無人值守寫判斷檔的 allowlist 縮不到安全範圍，那是 research-drain 的事。
段序定義見 `engine_b/queue_segments.py`。

```powershell
& '.venv\Scripts\python.exe' -m engine_b.cli drain
```

default store 的 Google Sheet 持股
不可讀時 exit 2，心跳仍輸出，但本輪不得用降級排序選 pq1（Decision work orders 那一半 2026-09-23 隨 Engine D 研究側退役）。

列出接下來可研究的 bounded jobs：依 priority 取 leads（pop triaged_go＋researching；
舊的「使用者已明確 go 的 Decision gap work order 優先」2026-09-23 隨 Engine D 研究側退役）。每輪 limit 由
`config/daily_routine.json` 控制；tracked tickers 預設由 lifecycle＋Decision cohorts 自動導出，
需要臨時覆寫時才傳 `--limit`／`--tracked`。依每輪 limit 自動跑
**pq1＝source-trace＋extraction**（`skills/source-trace`＋`skills/lead-intake` 的研究部分），逐則
checkpoint 狀態。Triage PASS 只授權研究、不授權入圖；prepared RA 進 pq2 後才等待使用者 `go`：

`drain` 命令本身只列 bounded jobs，不會自動完成研究。brief 必須分開報告「本輪實際選中並研究」、
「仍在 `triaged_go` 但因本輪 cap／同分 tie-break 延後」與「未出現在候選（例如尚未 harvest／triage）」；
對延後項目列 score、排序原因與 `first_seen`，不可籠統寫成「沒看到」或「優先度不夠」。

```powershell
& '.venv\Scripts\python.exe' -m engine_b.cli advance <lead_id> researching        # 開始
& '.venv\Scripts\python.exe' -m engine_b.cli advance <lead_id> action_prepared --ref research_action_id=<ra_id>   # prepare 完
```

`source_trace_review`（＝向你要文件，2026-10-07 起）的 `go` **只在使用者提供了文件時成立**：`todo dispatch <n> --doc <檔案或網址>`
（沒附文件一律拒收；使用者原話「不要讓我直接 go 提供文件才算 go」）。它不在「待你決定」裡，呈現時另列「等你提供的文件」一區，
批次 `go` 不收這一區；拿不到就 `drop`。
`engine_b.todo work` 只 checkpoint 已由使用者 exact `go` 且已有 `dispatch_ref` 的 work order；
它不授權 `dispatch`／`resolve`，也不放寬 graph admission 或 live gate：

```powershell
& '.venv\Scripts\python.exe' -m engine_b.todo dispatch <todo_n> --doc library/private/inbox/<使用者給的檔>
& '.venv\Scripts\python.exe' -m engine_b.todo work <todo_n> --to researching --receipt <研究起始ref>
```

⚠ **2026-09-22（Phase 0）：`decision_review` 型的 `go` 已退役。** 原本這裡還有一條路——
把五軸 assessment 交給 Engine D 重新評估、以新 decision receipt 結案。
**整條 Engine D 研究側在 Phase 0 退役**（ROADMAP Phase 0／G12：舊店凍結唯讀、收據改跟著成交事件走），
池子裡未結案的 17 筆在 Step 0c 一次 drop，理由「機制退役」。
**沒有替代流程**：研究的載體是 pq1 lead 與 `source_trace_review`，入圖仍走 `ra_admission`。

⚠ **2026-09-22（Phase 0）：`intent`（paper／research／live）與 `research_status`
（`READY`／`INCOMPLETE`／`DATA_NEEDED`）整組退役**（ROADMAP Phase 0／G12）。
「系統的判斷準不準」改由**追蹤表的等權報酬與三個 power-law 統計量**回答
（`AGENTS.md`「量測」；基準含主題等權籃子），不再有 paper lane、不再有模擬部位。

**下面三段沒有退役，而且它們是 Phase 1 的主角**：反證、催化劑、到期是 `AGENTS.md`
與 L7 的判準（每份 thesis／claim 必帶 `disproof_condition` 三件套），只是承載它的欄位
從 Engine D 的 CLI 旗標換成 thesis／敘事 ledger 自己的欄位。判準一字未改。

**反證是必填，不是選填。** 它只是一句話、不依賴任何外部證據，卻曾是系統第一大
blocker（實測 9 個 cohort 有 4 個卡在缺反證）。研究迴圈產 packet、產 work order，
就是不產那句話——這是產出規格缺一欄，不是證據不足。合格的證偽條件必須**可觀測、有門檻、
有日期**，並依 L7 附上核查頻率與觸發後 48 小時動作：

- ✅「到 2027-06-30，IQE 的 photonics／InP 相關營收未出現連續兩季 YoY 成長 ≥20%」
- ✅「Tower 或任何主要客戶公開宣布第二家合格 InP epiwafer 供應商」
- ❌「thesis 被證明是錯的」（循環，不可觀測）
- ❌「股價下跌 30%」（那是價格，不是 thesis 的證據；thesis 可以對而股價先跌）
- ❌「競爭加劇」（沒有門檻，永遠無法判定觸發）

證偽條件由 agent 起草，但**必須隨 packet 進 pq2 由使用者確認**：讓「想證明 thesis 成立」的
同一個 agent 自己決定自己的證偽門檻，是 L8 形狀的自我報告偏誤，會寫出一個永遠不會響的警報。

**到期必須由催化劑的預期時點決定，不是固定期間。** 催化劑／反證／到期 是
一組：「我預期 X 在 T 之前發生；沒發生就代表時序假設錯了。」硬規則是 **expiry 不得早於
催化劑的預期時點**——實測 co:axt 的 expiry 是 2026-08-09 而催化劑是 2026-11 初的 Q3 10-Q，
催化劑根本不可能在有效期內發生，這種設定保證產生一次假到期。催化劑有明確日期時取
「該日 ＋1～2 週緩衝」；沒有明確日期時取「下一個可能揭露的時點」，通常是下一次財報。

若結果需要 Engine A 入圖、Engine C manual observation、thesis revise／retire 或其他 authority mutation，
先 checkpoint `awaiting_approval` 並把完整 packet 放回 pq2；人工 gate 完成且取得 receipt 後才續作。

pq1 是唯一昂貴階段（web search + 讀文件 + 抽 claim）——priority 決定貴的 token 先花在哪。被 5 小時
限制/中斷後**重跑 drain 從剩下的接**（靠 lead status checkpoint）。有可核准的 graph delta 才 prepare；
若追源未果、原主張被一手資料否定，或結果依 L4 只屬 Engine C 時變 observation，就 park 並記 outcome，
不為了讓每個 PASS 都進 pq2 而製造空 Research Action。drain 最遠到 prepared，**不入圖**。

prepare 前先把「graph delta 涵蓋哪些公司」與「這一包主要在研究哪一家（唯一 focus）」分開（舊稿的「Decision cohort」2026-09-23 隨 Engine D 研究側退役，入圖後不再自動建任何第二個物件）。
把唯一 `focus_company_id` 寫入綁定 lead，並讓 `ra_admission` pq2 的 hint 明列
`focus company：co:x`；RA 內其他公司預設只作 evidence／relationship context，不自動建 cohort。
若沒有唯一 focus，先留 pq1 修正；若確實要追多個投資標的，分開提出各自的包，不由「入圖多家公司」
推定「全部開始投資追蹤」。

有 graph delta 時，把 research-action/v1 request 寫到 ignored
`library/leads/action_drafts/<lead_id>.json`，再用窄 fixed entry 凍結由程式產生的 packet：

```powershell
& '.venv\Scripts\python.exe' scripts\prepare_research_action.py --action-file library\leads\action_drafts\<lead_id>.json
```

這支 CLI 只接受該 draft 目錄、重跑既有 extraction／storage／permission validation 並寫 owner-only private
staging；不 apply、不寫 Neo4j、不建 Decision／live permission。只有回 `status=ready` 才可把 lead checkpoint
成 `action_prepared`。SEC 原文若需 repo fetcher，使用 `fetchers\edgar.py`；台股原文用 `fetchers\mops.py`；其他公開頁可走
WebSearch／Browser（研究只在互動 session，這些都是互動入口）。

每輪 drain 後另列不會被一般 queue 自動撿回的 trace backlog：

```powershell
& '.venv\Scripts\python.exe' -m engine_b.cli trace-backlog
& '.venv\Scripts\python.exe' -m engine_b.cli trace-backlog --needs-attention   # 被動層救不了的
```

一般 event／scheduled trigger 仍回 pq1；只有 `trace_requires_user=true` 才由 `todo sync` 建立
`source_trace_review`。其 `go` 只 dispatch exact lead 回 pq1，不接受 claim、不提高 tier，也不授權付費。

**等待條件的判定與喚醒一律由 Event Watch registry 負責（[321]）**，`leads.py` 沒有第二套引擎。
線索 park 當下自動建 watch 並取得到期日；`trace_next_trigger` 只做人類說明，機器比對用
watch 的 `entities`。`trace_trigger_kind` 仍是 lead 上的寫入端字彙（擋拼字錯誤），但**行為由
`event_watch.WATCH_KINDS` 決定**——`primary_source_signal` 建 watch 時映射到
`entity_filing_signal`（判準相同：tier-1 ＋ 具名標的交集）。消化標記住在 watch 的
`consumed_entities`，不再於 lead refs 留第二份。**沒有明示觸發標的時，停放當下由觸發條件文字推**（2026-10-08）：
標的＝觸發條件點名的公司、預設只等一手；沒點名就等日子；寫「無」＝不等；終局寫了觸發條件也有 watch（細節 `docs/OPERATIONS.md` 追源段）。

**`wake_state` 必須逐筆列出，`stalled`／`expired`／`unwatched` 三種必須當場處置。** 它們代表
被動層救不了——等下去不會有事發生：
- `stalled`：具名標的都觸發過一輪了。靠到期日兜底或開主動輪詢（`poll.eligible`）撈回。
- `expired`：等待到期。追源型由 daily ⑨ 自動轉終局 `watch_expired` 並計數（Phase 1 A3），不需要人決定；之後有新的一手文件會以新 lead 回來。
- `unwatched`：**沒有任何機制在等它**，唯一真正的黑洞。三種誠實處置擇一：(a) 主體已登記但
  沒填進機器欄位 → 補 `trace_trigger_entities` 後重建 watch；(b) 根本沒有可追的 claim
  （原文即該貼文本身）→ 改 terminal `trace_status` 豁免重排；(c) 真的需要人工 access／付費／
  改優先權 → 設 `trace_requires_user=true` 進 pq2。**不得原樣留著。**

brief 的 pq1 進度不得只寫「park」或只列數量。每一筆本輪處理的 `parked` lead 至少列：完整主詞／ticker、
`parked_reason`（自然語言）、`trace_status`、`trace_next_trigger`、`trace_requires_user`，以及「是否產生
prepared RA」（通常為否）。`original_obtained` 也要說明「已取得原文但屬時變 observation／沒有唯一 graph delta」；
`isolated_tier_3`／截圖／paywall 則要說明「缺哪一份可逐字核對的一手原文」。park 不得被簡寫成已入圖或
「已完成」；若沒有任何可核對 reason，視為 brief 缺欄而非正常 park。

### Step 4 — 今日決策佇列、部位與到期 thesis

```powershell
& '.venv\Scripts\python.exe' scripts\catalyst_watch.py
& '.venv\Scripts\python.exe' scripts\outcome_if_settled_today.py
```

⚠ **2026-09-08 起，覆蓋缺口與標的純度不再由 Daily 印出**——它們住 APP（2026-09-26 起覆蓋缺口併進走圖；2026-10-28 走圖頁併進「圖」`#/graph`：研究缺口逐處印、整理工作只印件數），
由收尾的 `-m webapp materialize` 每天更新。`query.bottleneck`／`alpha_purity_snapshot`／
覆蓋缺口掃描從 Daily 的命令清單移除；前兩者仍是
[`skills/alpha-status`](../alpha-status/SKILL.md) 的入口，隨叫隨到；覆蓋缺口由 `python -m query.graph_walk`
（第 7／8 型）承載，原本那支 CLI 已於 2026-09-29 退役。

⚠ **2026-09-22（Phase 0／G1）：跨檔排序整組退役，「較昨變動」的排序基準也一併退役。**
原本 Daily 用 `decision_lab today` 已含的兩份排序與 `ranking_order_snapshots.jsonl` 的前一筆
比對出「首選換人／前五進出」。**排序不再是任何佇列或頁面的輸入**（ROADMAP 硬約束 4），
所以這裡沒有替代基準——**不得改用別的排序來源補回來**。結構表只做稽核。

⚠ **2026-08-19 的教訓仍然成立，只是主詞換了。** 當時的問題是：正確的工作做完了，
產出卻沒有消費端，於是使用者問什麼都答不出來（L13）。**要把一段內容移出 Daily，唯一合法的
前提是它在別處已經讀得到**——這條規則一字未改，順序仍是「APP 先讀得到，Daily 才能不印」。
差別在今天被移走的是**排序本身**，而它不是搬家，是退役：接手的是讀圖與候選狀態板（Phase 2、3）。

第一支是**賣出側**：
把每筆 decision 已經必填的 `disproof`／`catalyst`／`expiry` 從卡片上的散文變成每天被檢查的狀態。
L7 的原話是「欄位有填但沒有後續流程，等於貼了一個永遠不會響的火警警報」——這一支就是那個缺掉的
流程。它是**條件檢查不是訊號**（只回答「你自己寫下的條件今天到了沒」，不預測任何東西），因此不受
「先量測後放閘」限制。輸出四態：`設定不完整`／`已逾期`／`即將到期`／`監控中`，**`設定不完整`
排最前面**——它的到期提醒本身就是假的，先修它才有意義。散文裡的日期**不猜**：只用結構化的
`expiry` 與 `thesis/lifecycle.json` 的 `catalyst_checkpoints`，猜出來的日期會產生「看起來有排程、
其實是編的」提醒，比沒有提醒危險。報表末尾必須顯示「N/M 檔有結構化催化劑日期」——其餘檔的
`expiry 早於催化劑` 錯誤測不到，**沒抓到問題不等於沒有問題**（L13）。

第二支唯讀提供真實 fill、最新已收盤價與 point-in-time 報酬，不 close、不寫 authority。
⚠ 2026-09-22：它原本還 append 當日的**排序**快照當「較昨變動」的基準，那一段隨排序退役。

單檔的完整判讀在 APP 的單檔頁面；需要終端機版本時用
`& '.venv\Scripts\python.exe' -m briefing alpha-card <TICKER>`。


### Step 5 — 同步統一待辦池並組 brief（繁中、exception-first、**穩定編號**）

先同步所有 pq2 來源：

```powershell
& '.venv\Scripts\python.exe' -m engine_b.todo sync
```

`library/leads/todo_pool.json` 是回覆編號的唯一 authority：項目首次進池時取得編號，直到 resolve 才釋放；
**不得依當日排序、section 或模型輸出重新編號**。用池內原編號把決策佇列／等 apply 的 RA／
到期 thesis／有 material evidence-delta 的 probe 組成 brief，每項附明確指令。無事就一行
`MONITOR ＋日期`。

### 待核准項目的內容密度

**每個待核准項目的開頭必須是決策區塊**（2026-08-29 立，2026-09-11 改版面）。

⚠ **版面規定：決策區塊一律用 markdown 清單，不得用表格，也不得用 fenced code block。**
判準是 **markup 種類，不是字數**——決定手機上會不會換行的是渲染方式：表格與 code block
都是橫向捲動（`white-space: pre`），清單與段落才會自適應寬度。
**唯一該用 code fence 的是「要一鍵複製的東西」**（批次行、查證命令），而那些本來就短。

（第一版改版時用過 code fence 與固定字數，兩者都已撤銷——事發見 HISTORY H1。）

每個欄位一個 bullet，**bullet 前面要有欄位標籤**——這樣換行之後仍然讀得懂是哪一欄：

**[N] 動詞＋主詞：這次 go 會讓誰去做什麼**
- 為什麼現在：一個子句
- go＝action type
- 不含：最相鄰但未授權的動作，逗號分隔
- 圖影響：+N 節點、M 邊、K claims（來源，tier）

範例——不展開密度欄位就能決定：

**[14] 補 COHR 的 counter-path 證據**
- 為什麼現在：最弱軸 technical_causal_link，counter_paths 為空
- go＝bounded research
- 不含：入圖、Engine C 寫入、live
- 圖影響：無（研究產出為 assessment，不動圖）

⚠ 決策區塊改的是**閱讀順序**，不是刪內容——下面的密度欄位一項都不減。使用者接受術語，
不能接受的是「要讀完四段才知道要不要動作」。

**「不含」欄逐項寫出最相鄰的未授權動作**（研究 `go` 不含入圖、入圖 `go` 不含 thesis
mutation、任何 `go` 都不含 live），否則使用者要靠記憶區分授權邊界。

**「圖影響」欄固定要有**（2026-08-31 使用者定案）：`ra_admission` 由 `todo list` 的
`圖影響：` 行直接取用——**數的是圖的增量**（2026-10-08，Phase 7 failure log #17：prepare 當下對圖算好、凍結在紀錄裡：
「新增 a 節點、b 邊、c claims（另 x 筆已在圖上或逐字保留）」＋來源與 tier；舊紀錄印「至少 b 邊（舊收據…）」、
讀不到圖印「增量無法核對……文件宣告數」——照抄，不要改寫成宣告數）；其他類型由撰寫者一句話回答「核准後我的圖／authority 多了什麼」；
真的不動圖就寫「無」並說明產出是什麼。使用者要能不展開密度欄位就知道「我核准了什麼、對我的圖有何影響」。

### 這個區塊是所有 skill 共用的，不是 daily-brief 專屬（2026-09-11 使用者定案）

（為什麼共用：見 HISTORY H2。）
凡是要使用者核准的輸出，一律用上面這個區塊，不得另造。

**開發項不鑄號，用「收據行」不用決策行。** 開發項的唯一載體仍是
[`ROADMAP.md`](../../docs/ROADMAP.md)（`AGENTS.md` 2026-08-31 定案，本次未動）；
走常規授權做掉的改動是**事後告知＋可否決**，不是事前請求核准，所以沒有編號可批。
它的區塊少掉 `go＝`（沒有 go 可下），多掉兩格，且必須指得回 ROADMAP：

**（本輪已做）讓「哪些邊有值但沒填」每輪自己出現**
- 為什麼現在：段5 卡 60 檔時，要手算才知道 58 檔算不出結構分
- 會變的數字：closure-gate 印「不在瓶頸排序內 58／59 檔」（先前不存在）
- 修法層級：顯形（失敗仍會發生，但每輪會自己出現）——不做根除是因為「邊該不該有值」
  需要逐邊判斷，還沒有通解；**是加一個機制**（一個計數），拿不掉是因為今天沒有任何既有
  閘門在管這件事，沒有重複的東西可以移除；**錯了最先壞的是那 59 檔的計數本身**——去看過了，
  58 檔確實算不出結構分，只有 1 檔算得出
- 可逆：單一 commit，可 revert
- ROADMAP：無（T0 當下修不進 backlog——做完的東西不需要被排程）

⚠ **裸數字只屬於 pq2 編號空間，開發項不得用裸數字指稱**（2026-09-11 使用者當場抓到）。

（事發：把 ROADMAP 列序號和 pq2 編號寫在同一條批次行，見 HISTORY H3。）

規則：
- **pq2 編號**寫成 `[N]`，N 是純數字。這是唯一能出現在批次行的編號。
- **ROADMAP 條目**一律用**標題引述**，不給序號：
  `ROADMAP「<那一列標題的逐字>」`。序號會隨表格增刪而漂移，本來就不該當識別符。
- 兩者**不得出現在同一條批次行**。開發項要使用者點頭時，用「要不要做 X」的白話問句，
  不是一個可以被誤讀成編號的東西。

⚠ **「修法層級」欄對任何改動類項目都必填**（決策區塊與收據行都算），三檔是
**根除／顯形／個案**，判準與寫法見
[`skills/development-flow/SKILL.md`](../development-flow/SKILL.md) Step 3 第一條。
標「顯形」或「個案」時必須同欄寫出**為什麼不做根除**。研究類項目（go／drop 某個
研究動作）不填這一欄——它們不是修法。

⚠ **標題行、「為什麼現在」、「修法層級」三行不得出現識別符**（2026-09-13 使用者定案）。
識別符＝函式名、檔名、模組名、欄位名、封閉字彙的值、`co:*` ID，以及任何只有讀過原始碼才
還原得出主詞的內部代號。**它們只准出現在「會變的數字」與查證命令裡**——那兩格是給事後查
證用的，不是給當下決定用的。

**寫完自己跑一次這個檢查：把這三行單獨抄給一個沒讀過本 repo 的人，他答得出「這在解決什麼
問題、做完我會看到什麼不一樣」嗎？** 答不出來就**重寫那三行**，不是在後面補一句註解。

理由：使用者要核准的是**行為的改變**，不是實作方式。用實作名稱描述行為，等於要求他先讀
程式碼才能核准——而「不必讀程式碼也能決定」正是這個區塊存在的全部理由，也是
`AGENTS.md`「不得假設使用者能從 `co:*` ID 或內部術語自行還原主詞」那句話的同一條判準。
事發見 HISTORY H4：使用者必須先反問一輪才能開始判斷，那一輪就是這條規則的成本。

⚠ **「會變的數字」與「可逆」兩格不得省略。** 前者是 L14（答不出哪個數字會變就不該做）；
後者是這類改動能走常規授權的**唯一理由**——不可逆的東西不在常規授權範圍內，要另外問。

### 一輪下來，哪一種改動怎麼出現在收尾（2026-09-11 使用者定案）

| 檔次 | 當場做？ | 收尾長什麼樣 | 進 ROADMAP？ |
|---|---|---|---|
| **T0 當下修**（十行內、不動 contract） | 做掉 | 收據行 | **不進**。做完的東西不需要被排程；寫進去只會長出下一批 ✅ 噪音 |
| **T1-a 單選題**（動 contract，但選項寫得出 A/B/C） | 見下方⚠ | 收據行，且必須寫出**被否決的替代方案**與理由 | 只有**原本就在** ROADMAP 的才回去標掉 |
| **T1-b 邊界提案**（選項寫不出來） | 不做 | **決策區塊，當場問** | 進。但那是持久記錄，**不是代替問你** |
| **T2 架構問題** | 不做 | zoom-out 七段 | 進 Phase／Step（要先給五欄 amendment） |

⚠ **T1-a 走常規授權已於 2026-09-11 由使用者核准生效。** 範圍由
`config/standing_authorization.json` 的 `dev_change` 區塊定義（**不以 pq2 item type 為 key**——
開發項不鑄號），四個條件**全部成立**才在範圍內：可逆、不寫任何 authority、
答得出哪個數字會變、已標修法層級。`never` 任一命中就退回當場問：不可逆、authority 寫入、
改 ROADMAP 的 Phase／Step、改 `AGENTS.md` 判準句、**改該 config 本身**（授權範圍不得自我擴張）、
放寬任何既有 gate。唯一 loader 是 `engine_b/standing_authorization.py`。

⚠ **「記進 ROADMAP」不是處置。** 實測（2026-09-11 查證）：`docs/ROADMAP.md` 的開放 backlog
在 2026-09-10 一天新增 16 條，隔天的 session 重新「發現」其中兩條，而其中四條正是當天
卡住它的東西（intake 無更正路徑、unknown 軸卡死、NEXT_PICK_RULE 的兩條）。
**上一輪把下一輪的障礙全記下來了，因為沒有核准管道，下一輪又付了一次全額成本。**
所以 T1 一律當場問；ROADMAP 存在的理由是「使用者不在場時不遺失」，不是「先記著以後再說」。

⚠ **典型量級**（本 session 實測，供估算不是承諾）：一輪 research-drain 產出
**T0 約 2 個、T1 約 4–5 個、T2 0–1 個**。所以收尾的決策區塊通常是個位數，
不會讓使用者面對一張長清單——真的超過 8 個就代表這一輪混進了不該同批處理的東西。

### 系統主動提出的開發項分兩組（2026-11-03；使用者 11-02「17~21 應該都可以照你建議」）

收尾、或回答「推薦做哪些開發」時，**系統主動提出、還沒做的**開發項一律分兩組列：

- **建議現在做**：任一成立——第 2 次以上出現（failure log 指得出兩個 case）、擋住研究、在四個人工 gate 的路徑上、十行內不動 contract 的當下修。
- **建議先記下**：第 1 次出現、而且只是便利（不擋研究、不在 gate 路徑上）——寫進 failure log 等第二個 case；不做、不問要不要做。

每一項附一句「**不做會怎樣**」；寫不出來就不提（它就不是缺陷，是偏好）。使用者回「都做」這類總括的話，**只涵蓋第一組**；
第二組要做，使用者逐項點名（點名＝使用者指示，照常已授權）。
（為什麼「都做」只涵蓋第一組：事發見 HISTORY H5。）


**pq1 排序標籤必附圖例**（2026-08-31 使用者定案）：brief 出現 `候選集合·財務事實` 這類
複合標籤時，同一節開頭固定放一行圖例，不得假設使用者記得字彙表：
`標籤讀法：前段＝答案回來會改什麼（出場條件>候選集合>結構或讀圖會變>只是信心），後段＝材料是什麼（資本承諾/結構事實/財務事實/內部人/情緒）`。
⚠ 舊值 `排序（legacy）` 2026-09-26（Phase 2 Step 2.8）起只留在舊 lead 上、名次與 `結構或讀圖會變` 同級，
新分類不得寫它，**也不得據它做跨檔排序**。
字彙 SSOT 仍是 `config/lead_classification.json`，圖例措辭與其 label 同步。

**區塊依「現在能不能決定」分，不依類型分（2026-08-31 使用者定案）：** 四段固定為
「建議 go／建議 drop／你之前說晚點再決定的／不用動」；`ra_admission`／`source_trace_review`
這些是系統的分類軸，不再拿來當使用者可見的段落標題。同一段內
若有多種類型，用每項自己的「授權範圍」行區分。

⚠ **第三段不得摺疊，也不得併進「不用動」。** 分段依據是 `waiting_on` 是否為空——
為空代表使用者隨時可以決定（只是上次說晚點），必須逐項現形並**附已等待天數**；
`waiting_on` 有值才是真的在等外部事件，那種才可摺疊。`deferred_at` 只影響排序位置，
不影響可見性。

（事發：付費報告 access 與「等事件」混在同一段摺疊，見 HISTORY H6。）
附天數是為了讓拖延自己現形（L14：防呆要會自己出現，不是要人記得）。

### 面向使用者的措辭層（2026-08-31 使用者定案）

同一個張力的第三次調整（前兩次見 HISTORY H7），本次修的是**術語密度本身**。
使用者原話：「我可能 care 這次核准建立了哪兩個公司之間的哪種關係，但他是怎麼在圖裡用
什麼 property 表達，其實我不是很在意。」

1. **判準是「望文生義還是要查表」，不是「內不內部」。** 使用者原話：「`co:axt` 這類
   內部 ID 好像也可以留著……但太長或比較艱澀的 label，我偏好直接能看懂的。」
   所以 `co:axt`／`co:coherent` 本身就是公司名，**留著**，翻譯反而多一層轉換；
   真正要翻的是含縮寫或長蛇形命名的：`tech:uhp_laser` → 超高功率雷射、
   `mat:inp_substrate` → 磷化銦基板、`externally_corroborated` → 客戶端印證、
   `self_reported_costly` → 供應商自報、`research_assessment_missing` → 缺獨立來源、
   `ra_admission` → 入圖核准。翻譯後首次出現以反引號附原始 label，讓使用者能貼回來查圖。
2. **三樣必須留，其餘可省：** pq2 編號（唯一核准介面）、公司全名＋ticker、
   `go` 授權什麼／不含什麼。前兩者是使用者的操作把手，第三者是四個 authority gate 的
   界線——省掉它，使用者就得靠記憶區分「核准入圖」與「核准下單」。
3. **內部機制名稱不出現在使用者可讀區**：`action_digest`、`focus_company_id`、
   `cohort_id`、`work order`、`consumed marker` 等留在 receipt 與 log，不進 brief 正文。

判準：**問「使用者讀到這個詞，要做的決定會不同嗎？」** 不會 → 它是實作細節，收進 receipt。

### 收尾建議摘要是義務（2026-08-30 使用者定案）

每個研究段落、daily／題材掃描報告與較長的互動回覆，結尾必附「建議摘要」——
`go`／`drop`／`pending`／不動各列編號＋一句理由，**最後一行單獨給可直接複製的批次指令**
（如 `252 253 256 257 go 255 pending`），使用者不回讀全文即可複製回覆。

**daily 短版的 ③ 也要有那一行（2026-10-08 使用者：「待我決定的批次回覆 一樣就要給我單行可複製建議的操作」）**：
daily 自己不判斷，只照抄**編號上寫的建議**——所以**鑄號的那個 session 在同一個動作寫建議**：
`python -m engine_b.todo recommend <編號…> --verb go|drop|pending --reason "<一句理由：go 會讓哪個數字變；drop 附查證命令>"`。
**入圖包另帶 `--judgment "<要你判斷的一句>"` 或 `--mechanical`**（2026-11-03 盲點修法第 20 條②；必填其一，不寫拒收）：
包裡要你決定「這算不算」的那一件事寫成一句，全是逐字與指得出位置的事實就標純機械——這一句印在主詞下的**第一行**
（`todo.judgment_text`，短版 ③、心跳段 3、`todo list` 同一句），沒寫的舊包印「要你判斷：沒寫（未宣告一律當要你判斷）」。
互動 session 呈現入圖包時同樣：主詞之後第一行就是這一句。
短版 ③ 一條一塊（2026-10-28 使用者核可的排版）：**[編號] 主詞**、（入圖包）要你判斷的一句、細節一行、`go＝`／`不含：`（白話，取自
`engine_b/todo.py` 的 `GO_PLAIN`——與 `GO_AUTHORIZATION` 同鍵、同範圍，不含欄仍逐項寫最相鄰的未授權動作）、
`圖會變：`（入圖包的 graph_impact）、`建議 go：理由`；批次指令是**整則短版的最後一則、單獨一行 inline code**
（`` `736 737 go 741 drop` ``——Discord 手機上一點就複製；同日使用者：「最後給我一次複製的指令可以用回以前的格式」）。
沒寫建議的編號在 ③ 小字列「沒寫建議」、不進那一行（會自己現形）；向你要文件那一區不收建議（提供文件才算 go）。
建議不是授權——它不 resolve、不改狀態；研究改了結論就再寫一次（覆蓋，舊的留在 history）。

**短版 ③ 開頭是「可開 N 檔待你選」（2026-11-03 盲點修法第 18＋16 條；取代同日早些的「只差已定價」）**：起始門過了、
這一版敘事使用者還沒選過的可開，逐檔一行——可開天數、已定價答案、三條線卡 ② 那一句（沒卡的那幾行不逐行印，標題一句「其中 N 檔還沒有
三條線卡」；2026-12-09 修訂 A9 起不再印自家三年百分位）、判斷日以來漲跌；那是脈絡，
不是建議、不排序。沒有編號、不進批次指令；回法照下一段（進＝下單照成交記；不要／等到條件＝looked）。選了不要的公司不因換版重問；
選了等到條件的到期那天列回來、附上次等的是什麼；單純換版不重問。只用 crons.focus 的共同查核結果說明相對上次決定的累積變化。理由動搖或條件觸及提醒一次，沒有新證據不反覆催問。還在等的另印一句「等到條件 M 檔在等（最近 D 重問）：…」——
這筆等待住看了沒買的帳、不在等待 registry（2026-11-04 使用者核准的例外），所以每天印在這裡（沒有在等就不印）。
讀不到（候選板、看了沒買的紀錄）就印讀不到與原因，不印 0。
**2026-12-09 Phase 9C Step 9C.5 起改成「檔數＋較昨天的變動」**：標題一行「可開 N 檔待你選（較昨天新進 X、離開 Y｜完整名單在 APP 首頁…）」，
只有今天新進的逐檔一行（格式照上一段），離開的列名字；沒變動就寫「較昨天沒有變動」。完整名單在 APP 首頁可開那幾列亮「還沒選」
（與這裡同一支 `portfolio.looked_log.split_open_choice`）。**拿不到上一份名單**（上一份心跳快照讀不到、或那一份還沒存名單）就退回上一段的
逐檔列，標題寫明原因——不靜默少印。昨天的名單存在心跳快照的 `open_choice`（`--write-snapshot` 時寫）。
**2026-12-10 讀②修正 A 起只問做完的**（使用者：「可開待我選是啥意思 是叫我去做深嗎？」）：可開但沒做完（沒有個股頁）的檔不進這一塊、
首頁也不亮「還沒選」，標題下接一句「另有可開但還沒做完 N 檔：在研究佇列（照新規則重寫、短故事、三條線卡），做完才進來問你」——
那是研究 session 的球，不是使用者的；判不出做完沒的照樣問。互動 session 解釋 ③ 時照這個分法說，不要把沒做完的檔推給使用者選。

**圖上還沒有的層等你說拆不拆**（2026-12-10；使用者：「我要手動去翻 app 的每日頁自己去看嗎？」）：可開那一塊之後接一行
「圖上還沒有的層 N 層等你說拆不拆：A（3 則）、B（重問，新 1 則）…等 N 層——回「拆 X」（排進研究）或「X 不拆」；細節在 APP 每日頁」，
③ 標題加「＋拆層 N」。只列還沒說過、撤回、或說過不拆之後又有新線索點名的層（與 APP 每日頁同一支 `engine_b.missing_layers.awaiting`）；
已說拆（排進研究）與說了不拆、之後沒有新線索的不列。每天印到使用者回為止；0 層不印；不占編號、不進批次指令。
互動 session 收到「拆 X」「X 不拆」就照 `skills/research-drain` 停放段那兩條命令記（拆要先登記研究題），記完重物化 `--daily`。

**使用者對候選說了選擇，當下記下來（2026-11-03 盲點修法第 17 條；AGENTS「沒買也是決定」）**：「<代號> 不要（理由）」或
「<代號> 等到 <條件>」→ 互動 session 跑 `python scripts/record_trade.py looked --symbol <代號> --choice 不要|等到條件 --why "<他的話>"`
（等到條件他說了哪天就加 `--until YYYY-MM-DD`，沒說＝30 天後重問；先不加 `--apply` 看收據，再加 `--apply` 寫一次）；「進」＝下單後照
成交記（`record_trade.py --side buy …`）。沒有現行 v2 敘事的檔記不進去（缺敘事版本）——先寫敘事；**候選板上那一列比現行敘事舊也記不進去**
（2026-11-04 R2：記下的必須是他在板上讀的那一版）——先 `python -m webapp materialize --candidates`、請他讀新的那一版再記。這是使用者的決定
（A5），不是研究結論：不改敘事的候選狀態、不鑄號、不給動作；短版 ④「你的決定」那一行數它（只數當時是可開的，加碼買進與對缺 X 的不要另列）。

stable pq2 編號後不得只貼短標題或 `co:*` ID。決策行之下，每一個需要使用者決定的 item 至少包含：

1. 一段一句話 TL;DR，直接寫清楚「誰、對誰、做了什麼」。
2. 完整公司名與 ticker（若有），以及供應商／客戶／產品／材料／技術的角色與方向。
3. 事件成熟度（例如 announcement、sampling、qualification、capacity commitment、volume production、revenue）。
4. 為什麼影響投資判斷；證據來源、反證與不能推論的邊界。
5. `go` 實際授權的 action type：排入 bounded research、exact graph admission、manual observation、thesis review，
   或其他明確 authority mutation；不得只寫「核准」。

**同型項打包（2026-09-02 使用者定案）：** 同一段內若有多個 item 的 action type、授權／不含
邊界與圖影響句**完全相同**（最常見：一批「補客戶端／第三方證據」的 bounded research），
**共用欄位提升到組層級寫一次**，每項只留一行決策行（公司全名＋ticker＋具體要找什麼＋
補的是哪個分組／哪個軸）。五欄密度由「組聲明＋項目行」合計滿足，**不逐項重複樣板**——
2026-09-02 實測 7 個同型項各自重複「go = bounded research，不含入圖…」「圖影響：不直接
改圖…」共燒掉 40+ 行，資訊量為零。⚠ 邊界有任何差異（例如其中一項多了「不含 registry
修正」）就不得併組——寧可獨立一項，也不能讓使用者以為邊界相同。

**每個編號整份 brief 只完整出現一次（2026-09-02 使用者定案）：** 四段（go／drop／晚點再決定／
不用動）是編號的唯一家；「無事項目」不得再複述已在四段出現的編號（2026-09-02 實測
[129][311][359] 出現三次）。收尾「建議摘要」照舊列編號＋一句理由（那是義務），但不重述
內文理由。「無事項目」段只保留四段未涵蓋的零事件聲明；若無獨有內容，整段省略。

內容可以 mobile-friendly，但不能把理解成本轉嫁給使用者。queued／researching／awaiting_approval 的 item
改寫為狀態更新，不再要求使用者重複 `go`。

第一行固定是 `# Daily Brief YYYY-MM-DD (Asia/Taipei)`（Asia/Taipei 當日），讓不同天的 brief 可分辨。
**首屏第二行固定是 watch 計數器**（2026-08-31 定案，L14 常駐計數器）：照抄 `todo sync` 摘要的
「watch N 筆（T1 a／T0 b／可輪詢 c，本輪喚醒 w）」；「等事件」區有項目卻無對應 watch 的逐項點名。
⚠ **[321] 起 registry 同時涵蓋追源，計數器必須加報「停滯 s」**——那是「看起來在等、但被動層
不會再醒」的筆數，是這個機制唯一會安靜失效的地方，必須常駐可見（L14：防呆要自己出現）。
`derived_from_blockers` 的等待項不需要 watch（每次 sync 重新推導），不算缺口。
⚠ 2026-09-23（Phase 0 Step 0b.3）：原本「Pane 1 末尾附 `query.bottleneck --by-sector` 的每產業 top-3」——
產業分組與 top-N 隨跨檔排序退役，`--by-sector` 旗標已不存在；Pane 1 不附任何分組或 top-N。

```
# Daily Brief <YYYY-MM-DD> (Asia/Taipei)

## 需要你動作

### 建議 go（N 項）
[2] AXT（AXTI）— 兩個客戶掏錢綁產能
<一到兩句話：誰對誰做了什麼，用人話，數字要在>
核准後：<圖／authority 多了什麼，一句話>
授權範圍：只是入圖。不含建立投資論點，不含下單。
細節：<成熟度｜一手來源｜缺什麼｜反證邊界，一行內用｜分隔>

### 建議 drop（N 項）
[278][293][295] IQE／Marvell／POET 補佐證 — <為何可關；為何不會換號重生>

### 你之前說晚點再決定的（N 項）— 不得摺疊
[193] Rosenblatt 券商報告 access — 已等 10 天｜要你決定買不買（付費）
[230] Schaeffler 補佐證 — 已等 6 天｜要你決定要不要現在研究
<`waiting_on` 為空＝隨時可決定。逐項列，附已等待天數；deferred_at 只讓它排在
建議 go 之後，不讓它消失>

### 不用動（N 項）
等事件 N 項｜研究進行中 N 項
<只有 `waiting_on` 有值（世界要先發生某事）或系統正在跑的才進這段，可摺疊成一行>
...

## pq1 研究進度（無 pq2 編號）
完成：AXTI 8-K ×3 → prepared `ra_xxx`，已以上方穩定編號 [2] 等核准
park：社群 CPO 推論 → 一手來源未支持，不產空 RA
續跑：尚有 triaged_go ×N
每筆 park 必須附 `parked_reason` 與「是否產生 prepared RA」；trace 四欄
（`trace_status`／`trace_next_trigger`／`trace_requires_user`）**只在非預設值時現形**
（2026-09-02 使用者定案）：`original_obtained`＋無 trigger＋不需使用者＝一句
「已取一手，無後續等待」收掉，不逐欄列——2026-09-02 實測七條 parked lead 六條全是
預設值樣板。**有** trigger、**需要**使用者、或 `partial`／`isolated_tier_3` 的才逐欄展開。
同發行人的同類文件（如一批 Form 4）彙總一行列數量與唯一例外，不逐筆點名。
每筆尚未 drain 的 lead 必須標明「本輪 cap 延後／尚未 harvest／尚未 triage」
等具體原因與 score，不能只列總數。

## 現況：都在 APP，Daily 只講變動（無 pq2 編號）

今日自動清了 N（fired 重排 a／常規授權 go c），機械段剩 M；基期實績補值：寫入 W／跳過 S／拒寫 R（拒寫逐筆列理由）｜每檔閉環：到終局 T／未到終局 U，下一檔 X
<2026-09-09 P5 固定第一行（L14 常駐計數器）：數字照抄三支機械段命令與 `webapp status` 的「每檔閉環」行；沒跑成寫「未跑：<原因>」，不得印 0>

三個持久畫面由收尾的 `-m webapp materialize` 每天更新；**本段只印計數與較昨變動，完整內容一律不重印**。
（2026-10-28：「候選板」「在等什麼」兩頁併進首頁「公司」；「讀圖」「走圖」「層說明」「結構表」四頁併進「圖」——各合成下表一行。）

| 畫面 | 今天 | 較昨 |
|---|---|---|
| 圖 `#/graph` | 結構表 N 條邊（**只印條數；不印首選、不印名次**——2026-09-22 排序退役）；走圖九型各自「命中／母體」（照抄心跳段 3 的走圖行；**不加總、不排序**） | 心跳「較昨變動」的 `走圖 …` 各項 |
| 資產配置 `#/beta` | 6 sleeve：低於 N／高於 N／到位 N | 無門檻跨越 |
| 公司 `#/` | 候選：可開 N／不可開 N（敘事說可開 a｜敘事說不要 b）／缺 X N／不要 N／已持有 N（**0 也印**；2026-11-03 起四組，等回落併回可開；2026-12-09 修訂 A10 起多「不可開」＝起始門沒過；照抄心跳段 2 的候選行，**不排序、不挑首選**）；watch：停滯 N／fired 未消化 N／追源需處置 N（照抄心跳 watch 那一行） | 心跳「較昨變動」的 `候選 …` 各項；fired +1 |

必填規則：

- **有變動才展開，各一行寫清楚「什麼變了」**：sleeve 進出容忍區間、風控門檻被跨過、
  走圖某一型命中增減、watch 由 active 轉 fired／stalled。沒變就只留計數。
  ⚠ **「首選換人」已不是變動項**——沒有首選了（2026-09-22 Phase 0／G1）。「圖」那一列的結構表條數沒有較昨基準。
- ⚠ **APP 若沒被 materialize（收尾那一步失敗），本段必須改印「APP 未更新：<原因>」**，
  不得照印昨天的計數——否則「看不到」與「沒發生」又同形了（L12）。
- 結構表的完整讀法與已知限制、Beta 的逐檔心跳與目標配置表、兩條相關性警告、缺口清單與 watch 清單
  **都住 APP，Daily 不再複述**（2026-09-08 使用者定案；契約見 `AGENTS.md`「Beta 呈現契約」與
  「APP 呈現契約」）。要看完整版本：開 APP，或呼叫 `$alpha-status`（它仍是四 pane 的完整權威）。

## 部位與問責：只印變動（無 pq2 編號）

完整內容住 APP `#/positions`（真實成交、逐檔報酬、常駐計數器、錨點體檢），由收尾 materialize 每天更新。
**Daily 只印今天不一樣的**：新增 fill、disproof 觸發、計數器分子變動、live 樣本數變化。沒有變動就一行帶過。
⚠ 兩種報酬的錨點語意不同（live 以成交價、shadow 以入圖日），**Daily 引用任一數字時必須標明是哪一種**。

TL;DR：<上線標的／可量測／結案歸因常駐計數器；真實部位、錨點樣本效度與監控覆蓋>

| 標的 | 進場 | 現價／損益 | catalyst（何時會知道） | disproof 是否觸發 | lifecycle／監控覆蓋 |
|---|---|---|---|---|---|

逐筆列出 Sheet 持股（APP `positions` artifact；部位真相是 Google Sheet，舊 `live_execution_reports` 凍結唯讀）。**進場價與 disproof 判準必須同列**。監控覆蓋一欄
照實寫：alpha 事件監控目前沒有接上（見 Step 1 末），一律寫「不在事件監控內（只印回撤）」；
接上之後才改記今日是否觸發（未觸發寫「覆蓋中／今日未觸發」）。
已持有部位必須列 disproof 狀態；`None` 或 lifecycle `expired` 要當成缺口提出。

## 賣出側：證偽條件與催化劑（無 pq2 編號）

資料源 `scripts/catalyst_watch.py`。**只印四態計數，加上「設定不完整」與「逾期或即將到期」的逐檔**；
全部監控中就一行帶過（含追蹤檔數與最近一個到期日）。**「N/M 檔有結構化催化劑日期」那一行不得省略**
——其餘檔的「expiry 早於催化劑」測不到，沒抓到問題不等於沒有問題（L13）。


## 低優先（摺疊）
EDGAR Form 4 ×55、較舊 filing——預設摺疊只列數量（要看再展開）

## 無事項目
live 無新成交｜...

---
回覆：`<編號…> go｜drop｜pending`（例：`3 4 go 5 drop`）
```

pq2／lead priority **不使用顏色維度**（顏色曾混淆 triage 與優先度），一律使用明確指令字串。
Form 4 與較舊 filing 一律進「低優先（摺疊）」只列數量——冷啟動 EDGAR seed 偏 Form 4，別淹沒新訊號。

**Beta 的呈現規則整組移到 APP（2026-09-08 使用者定案）：** 目標配置差距表、主力逐檔表、燈號文字、
52 週相對水位、兩條相關性警告都在 `#/beta`，由 `-m webapp materialize --beta` 每天更新。Daily 只在
**門檻被跨越或狀態翻轉**時各印一行（sleeve 進出容忍區間、某檔行情降級、風控門檻跨越）。
**判準一個字都沒改，改的是它住在哪裡**——完整契約見 `AGENTS.md`「Beta 呈現契約」，
呈現細節見 `docs/ARCHITECTURE.md` §8。⚠ 燈號仍不得只靠顏色、`行情正常` 仍不得讀成 `可買進`，
那條在 APP 端一樣成立。

### Step 6 — 批次 dispatch（type-aware）

使用者回 `1 3 7 go 4 drop 5 6 pending`。先讀池中 exact item，再用 deterministic parser 解析，
不自由心證：

Codex／Claude Code 都是可互換的本機 executor，不把 routine、研究或完整 pq2 流程寫死給任一方。收到
使用者對 **exact pq2 item** 的明確核准後，當下 agent 可走完整 type-aware 動作，但必須重新讀
`todo_pool.json` 與 underlying authority；權限與完成狀態綁 action type＋receipt，不綁 provider。上一個 task 的
`memory.md`／transcript 或模型 recommendation 不能授權，也不能證明 item 已執行。兩個本機 agent 不得同時
dispatch 或同時寫同一 working tree。

```powershell
& '.venv\Scripts\python.exe' -m engine_b.todo list --json
& '.venv\Scripts\python.exe' -c "from engine_b.batch import parse_batch_reply; import json,sys; print(json.dumps(parse_batch_reply(sys.argv[1])))" "1 3 7 go 4 drop 5 6 pending"
```

依編號對應的**項目類型** dispatch（type-aware；動詞不新增任何權限語意）。`todo batch` 不會代做
pq1／apply；沒有完成 receipt 的 `go` 會失敗並留在池中。必須先完成或 checkpoint 對應動作，
再由 type-specific completion command（或附該類型要求的 receipt）結案，不能先 resolve 再假裝已執行：

| 動詞 | legacy lead | Source trace review | 已 prepared 的 RA | 到期 thesis（含反證等滿一輪沒發生） | 到期 watch（`watch_decision`，只有假設型等沒有自己複查週期的） |
|------|-------------|---------------------|-------------------|-------------|-------------------------------|
| `go` | raw lead 不再進 pq2 | **提供文件才算 go**：`todo dispatch <n> --doc …` 回 pq1 讀完交報告；不接受 claim、不授權付費 | **apply 入圖**（見下） | 引導複查；authority mutation 仍另核准；go／drop 後它名下到期的反證自動續到下一個核查點、觸及的續盯 | **研究之後**才用：已發生 → `resolve <n> --verb go --receipt "outcome:touched;report:<內文提到該 watch 的報告>" --quote "<原文>"`，watch 回 fired 交給假設對照；沒發生不得 go；批次 bare go 一律拒收 |
| `drop` | raw lead 不再進 pq2 | 略過本次人工追源 | 略過該 RA | 標記已看、不複查（到期的反證同樣續到下一個核查點） | 放棄這個等待 |
| `pending` | 維持不動、留到之後 brief | 同左 | 同左 | 同左 | **必須**帶日期＝續等：`resolve <n> --verb pending --until <日期>`（watch 回 active、編號結案）；批次語法帶不了日期，bare pending 拒收 |

⚠ **2026-09-22（Phase 0）：表上原本有 `Decision review` 一欄，已退役**（ROADMAP Phase 0／G12）。
`ra_admission go` 那一格原本還寫「入圖後自動建 Shadow」——Shadow 是 Engine D 的東西，也一併退役；
入圖之後沒有任何自動建立的第二個物件。

`source_trace_review go` 也使用 `todo dispatch <n> --doc …`（2026-10-07 起必附文件；常規授權已不再替使用者按這個 go）：
原 pq2 在 queued／researching 期間保持 active 但不重複詢問。只有 prepared action receipt，或誠實的 `trace:<trace_status>` parked receipt 才能結案；前者若需入圖，
仍另建立 `ra_admission` pq2。新報告訂閱／購買需 exact 價格的獨立人工核准。

`ra_admission` 顯示時必須讓 hint 明列唯一 `focus company`（舊稱 `Decision handoff`）。`focus_company_id` 是 pq1 在 RA 凍結前，
依主要投資問題篩出的那一家，不等於 action 內唯一公司；使用者的 `go` 同時核准 exact graph delta
與已揭露的 focus。若 hint 顯示未聲明／多個 focus blocker，不得先 apply 再事後補選。

**go 一個 prepared RA ＝入圖**：在本機 session 跑 `python scripts/apply_ra_admission.py --pq2 <編號> --digest <digest>`（固定入口：四道檢查＋核准戳記，2026-10-01 起；一次確認；協定見 `prompts/intake_protocol.md`）
→ `advance <lead> applied --ref research_action_id=<ra_id> --ref action_digest=<digest> --ref focus_company_id=co:x`
→ `scripts/commit_pending_intake.py` 完成 durable publication → 用同一個 deterministic completion point 驗證
apply／publish（舊稿在這一步「自動建立（或沿用）Decision Shadow」，2026-09-23 已退役——入圖之後沒有任何自動建立的第二個物件）：

```powershell
& '.venv\Scripts\python.exe' scripts\commit_pending_intake.py
& '.venv\Scripts\python.exe' -m engine_b.todo complete-ra <todo_n> --digest <完整 action_digest> [--company-id co:x] [--ticker <T>]
```

`complete-ra` 只有在 RA 為 `pushed`（local-only 則 `applied/not_required`）、所有文件／report receipt 完整、
來源 lead 已 `applied` 且有唯一 `focus_company_id`（`--company-id` 有給就必須和它一致；`--ticker` 只為呼叫端相容保留、不再使用）後，才以
`action:<id>;digest:<sha256>;commit:<sha|not_required>` resolve pq2；中途失敗可安全重跑（2026-09-23 起收據不再帶 cohort）。
後續的新證據由 evidence-delta 顯示。**live 決策（`scripts/record_trade.py` 的成交與 looked 紀錄；舊的 record-choice／
record-fill 已退役）不在批次動詞集合**——永遠本機明確 flags，不得由 recommendation 推定 choice、choice 推定
fill。系統不連 broker。

Beta 的「低於目標、新資金可優先補」只是一個人工 capital discussion prompt，不因出現在 brief 就取得 pq2
approval、loan draw、choice 或 fill 語意，也不產生任何金額或部位尺寸。貸款路徑在沒有 exact draw／
instrument／tranche 核准前不得輸出自動金額；**貸款 tranche 不適用配置建議**，仍走 Capital Authority
的逐次 explicit manual review。

### Step 7 — 收尾同步

- **更新 APP 讀的畫面**（Phase 9A Step 9A.3 起改用 `--active-pages --prune-inactive`，並已退役 `--watches` 與 `--scorecard`）：
  `& '.venv\Scripts\python.exe' -m webapp materialize --tracked --active-pages --prune-inactive --structure-table --beta --graph-walk --positions --structure-readings --candidates --layer-notes --buyer-health --discovery-map`
  （與 `crons/daily_task.py` 的 ⑬ 同一串；`tests/test_daily_task.py` 逐項守 daily 那一份。2026-12-12 補上 9C.4 的 `--buyer-health` 與 9D.3 的 `--discovery-map`——成績單最下面「誰在指路」，接替退役的帳號計分表）。
  ⚠ 2026-09-26（Phase 2 Step 2.6）：`--coverage` → `--graph-walk`（舊旗標不留別名）。
  ⚠ 2026-09-22（Step 0a.2）：`--basket` 已移除（籃子 filter 退役）；2026-09-29（Phase 3 Step 3.6）由 `--candidates`
  （候選狀態板）接手——不是把 `--basket` 改名回來：沒有 filter 分數、沒有首選。
  APP 讀的是**已經算好**的判讀（`LLM changes cognition; APP reads cognition`），所以「今天的資料」必須由這一步推進；
  不跑它，使用者打開 APP 看到的是上一次 materialize 的內容（畫面會自己標 stale，但那不是新資訊）。
  只寫 ignored derived cache，不寫任何 authority；**失敗只記健康段、不中止 Daily**。
- **本機 scheduled task**：在 workspace-write 內執行
  `& '.venv\Scripts\python.exe' scripts\finalize_daily_state.py`；它驗證四份本機 state、
  釋放自己的 writer lock 並寫收工標記，**不碰 Git、不連網**。驗證失敗仍釋放自己的鎖，
  並把 `state_invalid` 放進健康段；四份 state 由 private backup 涵蓋。
- **入圖帳本**：有實際 apply 才另外跑 `scripts/commit_pending_intake.py`。

### Step 8 — provider-neutral 單向通知（best effort）

⚠ 2026-09-24（Phase 1 Step 1.3）：**每天的 Discord 訊息由 Windows daily 發一則**（心跳）。互動 session 組的
Daily Brief **預設不發送**——使用者明確要求時才照下列方式發，免得同一天出現兩份互相競爭的 canonical brief。

要發送時，Codex 與本機 Claude Code 都呼叫同一支 repo publisher；不得在兩份 hook／prompt
各自複製 Discord 業務邏輯。publisher 只做 outbound，不接受 Discord 的 `go`、交易、入圖或任何核准指令，
也不改變 todo／Decision／Graph／Sheet authority。

把**同一份最終 Markdown**（包含日期、pq2 穩定編號、完整 Beta 表與回覆語法）由 stdin 或私有檔交給：

```powershell
& '.venv\Scripts\python.exe' scripts\publish_daily_brief.py `
  --brief-file <private-brief.md> --summary "<一則 action-first 摘要>" `
  [--claude-share-url <url>] [--claude-session-id <id>] [--codex-thread-id <id>]
```

設定由本機 `.env` 讀取：`NOTIFY_DISCORD_WEBHOOK_URL`（Discord private Forum channel webhook）、
`NOTIFY_DISCORD_TAG_USER_ID`（摘要 mention）、`NOTIFY_CHANNEL_ALIAS`、`NOTIFY_CONTENT_CLASS`、
`NOTIFY_MAX_ATTEMPTS=3`。Webhook secret 不得輸出或進 Git；不需要 Discord bot token、OAuth、Claude API key
或 Codex API key。每份 Daily Brief 先建立一個新的 Forum 討論串，再把摘要與完整 Markdown 分段送進同一串；
私有 SQLite outbox 以 `brief_digest + channel_alias` 去重，保存 `thread_id`／`thread_name` 與每段 delivery attempt receipt。Claude Code session 以可複製
`claude -r <session-id>` 附上；Claude App share URL 能取得才附；Codex 只附 thread ID，第一版不猜
未文件化的 app URI。Windows PowerShell 5.1 的 `$OutputEncoding` 預設為 ASCII，**不得直接使用
`Get-Content <private-brief.md> | ... --stdin` 傳送含中文的 brief；若無法使用 `--brief-file`，必須先明確把
stdin 設為 UTF-8。

發送失敗只回傳 `delivery_failed`／`not_configured` receipt 並繼續輸出 Daily Brief；CLI 預設永遠不以
通知失敗阻斷 routine，只有診斷時才使用 `--strict`。
task 最終回覆必須原樣輸出送入 publisher 的 canonical Markdown；不得在取得 delivery receipt 後另產生
精簡版、摘要版或重新措寫版。receipt 可附在完整 brief 後方，但不能取代、刪除或濃縮任何 section。

## ③ 每一步的終局

**每一步做完只有兩種樣子：照實印出它做了什麼，或照實寫出沒做成的原因——「沒做成」不得和「沒發生」同形（L12、L13）。**

| 步驟 | 做完長什麼樣 | 停在哪／沒做成時 |
|---|---|---|
| Step 1 本機資料 | `daily_run_<日期>.json` 每一步 ok，或只補跑了失敗的那一步 | 補不成照實寫進健康段；來源失敗保留 `failure_class`，不寫成零筆 |
| Step 2 triage | 每條新 pending 都有 go／no-go＋reason；PASS 帶 `content_type`／`decision_impact` | `classification-health` 非零逐筆列 |
| Step 3 機械段與 pq1 | 機械段數字進首屏計數器；本輪每一件到 prepared、parked（附原因與 trace 欄）或延後（附原因與 score） | 要動 authority 就 checkpoint `awaiting_approval`、放回 pq2；`wake_state` 三種當場處置 |
| Step 4 決策佇列與到期 | 四態計數＋逾期或即將到期的逐檔＋「N/M 檔有結構化催化劑日期」 | 讀不到就照實寫，不印 0 |
| Step 5 brief | 第一行日期、第二行 watch 計數器、四段（建議 go／建議 drop／晚點再決定的／不用動）、每個編號整份只完整出現一次、最後一行批次指令 | 無事就一行 `MONITOR ＋日期` |
| Step 6 dispatch | 每個 go 都有該類型要的 receipt 才結案 | 沒有 receipt 的 go 失敗、留在池中；live 永遠不在批次動詞裡 |
| Step 7 收尾同步 | APP 物化成功；`finalize_daily_state.py` 驗四份 state 並放鎖 | 物化失敗只記健康段、brief 改印「APP 未更新：<原因>」 |
| Step 8 通知 | 預設不發；要發時原樣送 canonical Markdown | 發送失敗只回 receipt、不阻斷 |

## ④ 不做的

**不下單、不自動入圖、不重編號、不重跑 daily 已做的步驟、不另造核准區塊；三道閘門永不自動，live 永遠人工。**

### 不再跑的排程（原「現行本機排程與遠端 fallback」）

**唯一的無人值守排程是 Windows daily**（`StockBotv2-Daily`；時間只住 `config/daily_routine.json`，改法與失敗長相見
`docs/OPERATIONS.md`「Daily」節）。~~`crons/daily_brief_prompt.md`（Codex desktop 每日 scheduled task prompt）~~
已於 2026-09-24 封存為 `docs/archive/2026-09-24-codex-daily-brief-prompt-v1.8.md`，兩個 Codex automation 由使用者停用。
weekly 已於 Phase 1 Step 1.9 退役（題材掃描改互動 skill `skills/theme-scan`；舊 prompt 封存於 `docs/archive/`）。遠端操作只經 Remote Control 連本機 session；
遠端永遠不得取代本機 decision／lifecycle authority。

### 已退役、不得回填的（剎車句住在原步驟裡，這裡只列在哪）

- 訊號整組（三態動作、RSI／MACD／tier、pace、單輪預算）與 🟡 舊燈號語意：Step 1。
- Codex scheduled task 的權限契約（`.codex/rules`）：Step 1；Codex daily prompt：下一節。
- `reassess-stale`（段 2）、`decision_review` 型的 `go`、`intent`／`research_status`、Decision gap work order 優先：Step 3。
- 跨檔排序與「較昨變動」的排序基準、`--by-sector` 的 top-N：Step 4、Step 5 首屏。
- Decision Shadow、收據的 `cohort:`、`record-choice`／`record-fill`：Step 6。
- `--basket`、`--coverage`、`--watches`、`--scorecard`：Step 7。

### 已知會壞的地方（v0，撞到回頭修）

- priority 權重是拍腦袋 v0；用真實流量調（可重算所以能迭代）。
- 初期流量稀，brief 常一行 `MONITOR`——來源清單問題，非管線問題。
- RSS feed 只曝露最新數篇；長期不開 session 舊文掉出視窗。
- evidence-delta 的 causal-path 精度可能太吵或太鈍，用真實入圖撞。
