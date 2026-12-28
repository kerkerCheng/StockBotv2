# Codex 遷移與正式驗收

2026-12-16 晚使用者指定同晚直接換執行器，12-17 驗收。正式 Drain 由既有 Windows 工作啟動 Codex，沿用同一份 research-drain skill，不拆成另一套研究流程。此決定取代下方原分段設計，原探針僅供隔離測試。權限、收據與回復見 [OPERATIONS](../OPERATIONS.md)。驗收以當日執行證據為準，研究深度及終局開發另計。

## 偵探盲測

| 固定舊包 | 核對結果 | 使用限制 |
|---|---|---|
| AXT | 人讀 7 條，30 處引文相符。初版計數錯讀為零，另有混級 | 留存原始失敗與重跑差異 |
| Amkor | 6 條、52 處引文相符。上行與反證的查證深度不一 | 不以方向比例評好壞 |
| Tower | 4 條、30 處引文相符。拆開達標所需與額外增量，仍缺個別份額 | 250 份原料中有 3 份只能核檔案時間 |

對照見 [案例庫](../../skills/detective/cases.md)。沿用先查上行且要能推翻的提示，不設最低條數，允許明示零條。三次提示不同，沒有測出預測命中率或模型優劣。比較不寫入敘事、圖、候選與等待。

## 12-17 正式 Daily

在專案根目錄執行 `python -m scripts.codex_daily_acceptance --date 2026-12-17`。只讀當日 `library/private/heartbeat`。先確認原訂的 Windows 工作執行歷程，排程設定吻合本身不能排除有人手動啟動。

- 逐項核對雷達、分類、預篩、輪詢、摘要、分流的批次、提議與同輪套用，核對搜尋事件歸屬、窗口完整性、丟批和未送出。零筆批次不能證實模型實際跑過。來源遭拒時回看該次收據，先判斷是資料品質還是執行器缺陷。
- 對照完整心跳、短版、寄送收據、Drain 觸發和啟動。照寄時 Drain 可能仍在跑，不能拿 Daily 成功代表 Drain 完成。其他機械步驟另列，逐一判讀。
- 退出碼 0 為當日檔案核對通過，1 為錯誤或證據缺漏，2 為未取得當日執行或寄送結果，3 為空批次、未觸發或其他步驟需覆核。缺檔不回退昨天。超過照寄時刻仍未寄，檢查寄送工作與收據，不自行重送。
- 反測用 `python -m scripts.codex_daily_acceptance --date 2026-12-16`。應辨識為舊執行器，另列當天分類健康檢查的失敗。

### 12-17 首輪驗收結果

Daily 和 Drain 的執行器均為 Codex，沒有回退。06:44 短版寄出一次。**驗收未通過**。以當日收據為準，事後修復不回寫當日狀態。

- 雷達提議 01c 首次呼叫被攔，01e 跳過，另五個模型步驟完成。原收據只有通用錯誤。以 12 個公開天文與氣象查詢重現工具呼叫缺搜尋事件，補強提示後合成測試完成 12 次搜尋。無法據此確定正式失敗的細項。下輪須核對實際搜尋、提議與套用。
- 07c 的 AMKR 舊線索缺分類，前一天即報錯。15 與 16 同為 Lumentum 單一檔案欄位混入網址。補分類、拆欄後重驗分類和 15 項稽核通過。原 16b 驗到前一天的備份，另補本機快照及還原成功，未補傳 Drive。
- 05:54–06:43 Drain 使用同一份研究技能，正常退出、釋放鎖，但自報 `stopped_why=error`。當時 207 組未交代等待都可在停放理由找到連寫編號。修正解析後以排回前資料重算為 0，僅證實提到編號。14 則已醒線索另用既有 consumer 排回，重查待排回為 0。仍有一則待備包線索和一條假設待對照。

| 台北日期 | 排程時段內新提案編號 | 排程內線索轉入圖包／已入圖 | 整份短版入圖包／已入圖 |
|---|---:|---:|---:|
| 12-11 Claude | 1 | 1／0 | 1／0 |
| 12-12 Claude | 5 | 4／0 | 4／3 |
| 12-13 Claude | 2 | 0／0 | 1／5 |
| 12-14 Claude | 7 | 7／0 | 7／0 |
| 12-15 Claude | 2 | 3／0 | 3／8 |
| 12-16 Claude | 0 | 0／0 | 2／5 |
| 12-17 Codex | 0 | 0／0 | 0／0 |

重核方式：以 `drain_run_*.json` 的起迄時間切窗，依 `crons/additions.py` 數待辦池 `ra_admission` 的 `added_at` 與不同編號，依 `crons/daily_brief.py::processing_lines` 數線索無 `via` 的 `action_prepared`、`applied` 轉移，與 `brief_*.md` 的「研究到終局」對照。短版涵蓋上次心跳之後的操作，時段只能說明何時發生。提案與線索不必一對一。

12-17 短版停放 98 則，其中 30 則早於 Drain，68 則在排程時段內。後者 38 則不追、30 則等具名披露。當輪收據明記 AWS／意法半導體線索卡在備包。對照當時的 `crons/drain_permissions.py`，舊工具能查抽查狀態，缺追源引用欄位、備包與登記待審提案的入口。無法由此推斷其他停放應改判，或這一件一定能通過驗證。當時的逐格比較見[排程研究能力盤點](../reports/2026-12-17-drain-parity.md)。

## 12-17 直接執行共用 skill

使用者指定沿用 Claude 的研究範圍。移除排程專用的 `stockbot` 工具與逐指令白名單。Codex 直接在專案跑同一份 skill，日後修改研究規則只改共用來源。Python 負責叫醒、鎖、時限、收據、結帳及寄送。操作和權限核對見 [OPERATIONS](../OPERATIONS.md)。

本機 Windows 隔離驗證用合成線索、合成文件和唯讀假圖。原生 CLI 讀取 skill，預覽和兩次正式模式的測試備包得到同一份摘要，父程序讀回一筆對得上線索的待審項目，無入圖，並驗證測試目錄的 Git 提交及放鎖。使用獨立 Windows 帳號時產生的檔案可能無法由父程序讀回，改用同帳號受限沙盒後通過。沒有重跑正式研究或寄送。

12-18 在原工作跑完後用 `python -m scripts.codex_daily_acceptance --date 2026-12-18`，另查當天 Drain 收據的 `init.interface`、收尾、工具結果、鎖和寄送。核對待做帳、線索、研究包、抽查與待審編號，並追蹤 AWS／意法半導體和那條假設。合成案例無法證明正式來源足以入圖，零包時逐項看原因。

### 12-18 首次原生排程驗收與修法層級

對照台北 06:00:47 至 06:57:04 的正式研究帳，9 筆敘事換版都宣告 `restates`（判斷不變），3 筆故事頁完成 `rebind`。這些紀錄無法證明執行器能改寫判斷或交一份修過正文的舊頁。

- **敘事換版，顯形**。仕佳光子換版在 Python 啟動前被原生自動審核拒絕，審核把賭注與驗證條件連到獨立 thesis 人工核准。唯讀核對時草稿仍對著舊版，通過當下的敘事契約。共用步驟與 CLI 說明補齊 A3 追加、等待變動和獨立 thesis 的界線。審核仍按當次操作判斷，不能用放行規則保證結果。
- **故事對版，修正測試**。在隔離目錄重現前一版故事的測試準備只移除身分、仍帶借鎖的問題。測試現在同時模擬排程身分與借鎖，只在建立舊頁時一併還原互動環境。缺身分卻帶借鎖仍拒收。正式故事程式不變。
- **做深分類，擋在停放前**。AMKR 工單跳過 triage 直接帶追源收據停放，次晨分類檢查才發現。舊件只補分類，逐筆比對確認沒改其他內容。新增檢查沿用休眠缺口判準，包含先停放再補收據，保留解除停放再停回的原始分類與 no_go 例外。移除健康檢查會讓未分類的工單在排回時失去處理機會。
- **雷達，修正驗收判準**。當日 15 則提議新增 12 則、去重 3 則。驗收逐筆對照該輪套用明細，仍列原拒收數。只刪除拒收檢查會漏掉無效資料、超額及未搜尋網址。回讀當日紀錄仍為 review，保留當時的分類失敗和研究錯誤。

**Sandbox impact review 五步**

1. 兩個執行器共用既有 skill 與 CLI。沒有新增命令或轉接層，沒有更動原生審核、權限設定或永久放行規則。
2. 敘事入口會追加研究版本並登記、沿用或處置相應等待。獨立 thesis 與生命週期、入圖、Engine C 判讀、實盤決定仍需人工核准。
3. 分類檢查沿用現有寫入者與收據，驗收程式唯讀。測試以暫存資料驗證排程身分，正式身分和鎖檢查照舊。
4. 反測 `python -m pytest -q tests/test_narrative_v2.py tests/test_research_delivery.py tests/test_codex_drain_executor.py tests/test_engine_b_leads.py tests/test_backfill_lead_classification.py tests/test_codex_daily_acceptance.py`，另跑 `python -m engine_b.cli classification-health` 和 `python -m audit invariants`。
5. `python -m scripts.codex_daily_acceptance --date 2026-12-19` 核對下一輪，另查敘事版本、等待、故事對版與原生拒絕紀錄。沒遇到適用個案就標未驗到。原始收據保留，不用事後修補取代正式結果。

### 12-19 例行敘事換版與正式驗收

**使用者指示，Z1／R1。** 12-18、12-19 的原生審核都在啟動 `alpha brief` 前拒絕仕佳光子換版。12-19 收據另有 26 次同名命令成功，研究帳在該時段沒有新版本。舊讀圖第 8 條反證的來源已收掉。只修 skill 和 CLI 說明仍會被拒，共用排程任務也要明列既有研究範圍。

**修法層級與 sandbox impact review**

1. 共用啟動指令交代有證據的 A3 敘事實質修訂及其等待。無新命令、寫入位置、對外連線或執行器分支。
2. 敘事由既有入口核對現行讀圖、前版與反證。四個人工關卡、排程身分與借鎖不變。受拒後保留未完項，不換路執行。
3. 原生審核仍有權拒絕。未改沙盒、白名單、永久規則或核准介面。驗收只讀現有命令摘要，分列全部拒絕次數及其中的 `alpha brief` 次數。即使回報清完也標為 review。摘要沒有參數，須另核寫入結果。
4. `python -m pytest -q tests/test_codex_drain_executor.py tests/test_scheduled_drain.py tests/test_narrative_v2.py tests/test_codex_daily_acceptance.py` 驗證送入 CLI 的文字、舊讀圖及失效連結拒寫、有效換版、人工關卡拒寫和混合收據。隔離測試不能保證正式審核結果。
5. `python -m scripts.codex_daily_acceptance --date 2026-12-20` 回讀正式紀錄。查啟動版本、拒絕紀錄、收尾剩件，再核對執行時段內的敘事作者、前版、現行讀圖及等待有效性。單純重述、互動輪換版、預覽或沒有合適案例均不得算成排程實質換版。

## 供分段量測的既有紀錄

| 來源 | 設定 | 每次呼叫與失敗 |
|---|---|---|
| daily_run | 輪次的 `llm_executor`、`llm_model`、`llm_effort`。步驟的 `executor`、`configured_model`、`configured_effort` | `steps[].calls[]` 同列設定，另有 `model`、`session_id`、`usage`、`error`、`status`、`violations`。保留舊步驟欄位和丟批原因 |
| drain_run | `executor`、`configured_model`、`configured_effort` | 同層 `model`、`session_id`、`usage`、`error`。原有 `init`、`reason`、`cost_usd`、工具數、輪數、結帳及寄送狀態不變 |

設定不代填實際模型。Codex CLI 沒回報的實際模型、用量或費用保留缺值，跳過不視為呼叫。保留各執行器原有 token 欄名，快取與推理 token 不自行加總。不回填歷史收據，不改 9E 樣本、比較方式或門檻。

## 12-20 初篩交接與來源補抓的 sandbox impact review

1. Windows 工作、執行身分、模型和研究範圍都不變。Daily 的 07b 在原收據保留所有拒收編號與理由，驗收程式唯讀核對同輪線索帳。
2. 沿用原 SEC submissions 與公開資訊觀測站端點。SEC 申報人不符就報錯。歷史重訊僅對暫時性閘道錯誤多試一次，不重送整批，不擴大清單、日期或說明額度。
3. 無新命令、網域、憑證或放行。原寫入鎖和人工核准不變，僅公告監看指定 SEC 檔案，行情、公司名冊及舊帳均不動。
4. 反例驗證用 `python -m pytest -q tests/test_codex_daily_acceptance.py tests/test_form4_purchase.py tests/test_mops_history_backfill.py`。涵蓋跨輪、重複、漏件、申報人錯置、限流與連續失敗。
5. `python -m scripts.codex_daily_acceptance --date 2026-12-20` 重驗當日初篩交接 9 筆，續查 6、淘汰 3。12-17 雷達失敗與 12-18、12-19 命令遭拒仍保留。以記憶體副本實查申報與三檔歷史重訊，未補跑正式排程或寫回。

## Scheduled Drain 原分段設計與鎖介面需求（歷史）

1. 外層 Python 排程仍擁有觸發時間、試跑期限、guard、鎖、時限、結帳與寄送。Codex 只在空目錄收一份已選定、限定欄位的資料。第一項僅回來源、線索與引用原句。回覆不能指定指令、檔名、URL、寫入身分或處置。
2. `python -m scripts.codex_drain_probe` 只離線回放合成事件。`--live` 僅限互動，送固定合成題，使用官方套件、ChatGPT 登入、既有唯讀 profile、零搜尋與零本機工具。驗同一題的兩個識別碼與逐字原句。任何額外欄位、工具、身份錯誤都拒收。沒有正式資料入口或寫入端，不啟動 Windows 工作。
3. **提供給鎖維護者的需求**。需要由外層持有且限本輪的 `scheduled_drain` 憑證。正式寫入前可查驗身分、輪次及未過期，續期／放鎖限同一持有者。不同輪即使同名也不能續期或釋放。失效時拒寫、留下原因。模型與模型工具不繼承憑證。由共用鎖實作決定函式與傳遞方式，本分支不新增鎖或寫入授權。
4. 正式接線前逐項以 [研究輪規則](../../skills/research-drain/SKILL.md) 核對待做清單的每一格，確認既有讀取、驗證、寫入者及收據。先在拋棄式副本測越權、過期、重播、超時、半途失敗和復原。沒有對應處理器就明列缺口，不送 shell 給模型補做，不把未處理項目算成完成。不可改用影子分流充當完整研究輪。
5. 必須經正式切換前的獨立安全覆核。既有四個人工 gate 維持不變。首次正式驗收依序對照當日 Daily 觸發、實際 Drain 呼叫、研究帳變更或未完成原因、鎖釋放、一次寄送。若到期前仍未通過，停用排程 Drain，保留 Daily 與人工研究，依既有短版流程驗證寄送。停用是待決備案，本分支未停用。

## Sandbox impact review 五步

1. 無人值守路徑只補兩份原有 JSON 的欄位、失敗收尾與 CLI 中止核對。模型沒有新增命令、目錄、寫入或外部連線。若 Windows 拒絕終止行程樹，另外終止自己的 CLI，明記子行程未確認，該次不得視為成功。
2. 互動分類與短版改用 Daily 選擇器。原有持鎖與逐筆驗證仍適用。額度查詢依執行器區分，Codex 只走 App Server 的帳號與額度查詢。新探針和驗收工具均未接排程。
3. 沒有新增放行、修改規則檔、開啟新權限、重註冊工作或更換正式 Drain。沒有自動回退。舊設定可供到期前手動回復。
4. 離線驗證見 `python -m pytest -q tests/test_codex_daily_acceptance.py tests/test_codex_drain_probe.py tests/test_codex_interactive.py tests/test_codex_daily_probe.py tests/test_codex_app_probe.py tests/test_codex_daily_permissions.py tests/test_scheduled_drain.py tests/test_daily_task.py tests/test_triage_catchup.py tests/test_llm_quota.py`。
5. 12-16 合成回放與隔離副本驗證完成。本次外層沙盒無法查詢官方 Windows 套件，Drain 合成題尚未經真實 CLI，未觸發正式排程。需在原 Windows 使用者環境重驗。12-17 的核對按上節執行。

## 12/26　10A 交付驗收的複查理由

**INTAKE**　Z1／R1。12/18、19 研究有異常，12/26 語意預篩批次為空，三天驗收同樣顯示 review。讓原唯讀指令列出觸發該狀態的所有原因。保持驗收條件、優先順序、結束碼、正式執行和手機內容不變。實際重播 12/18–26，另驗逾時、空批、取件受阻與拒絕並存，保留真故障和未寄送的反例。不從空批推論沒有漏件。

**實際結果**　`python -B -m scripts.codex_daily_acceptance --date 2026-12-26` 回傳 3。當天唯一複查原因是語意預篩沒有配對可驗模型。三種取件阻塞均為零，研究到時交接、沒有命令遭拒。07:28 短版分九段寄出且文字核對通過。12/18、19 另可看到研究錯誤及命令遭拒。驗收列出原因不代表已經補做研究。

- 從當日 Daily 開始至預篩交接，12/26 新收 53 筆，14 筆 X、39 筆網搜，都是二手線索。以 `daily_run` 指向的 05:42 備份驗清單與雜湊，核對 `prescreen_batch`、等待及原件配對，未見漏派給預篩的配對。備份晚於預篩，只能交叉核對。對照 12/25 同窗口有 28 筆新一手線索，預篩 282 對。兩天都不能由此推出市場已搜全。
- 53 筆中 50 筆進初篩批次。另三筆加前日 Dover 共四筆只有標題，列在組批略過清單。以原 ID 對回同輪研究時段的判讀與查核紀錄，三筆有承接、一筆已核原文。Dover 承接至 SWEP 的問題，買方採用仍待查。此處的「有承接」不能當作「已證實」。
- 以 Danfoss 的同一來源與查核文字對回研究明細、`scripts.phase10_daily.reading` 早期更新及 390 像素 APP 每日頁。展開「本期補到的證據與問題」可讀原件連結、反證與下一查，無橫向溢出。短版主文沒有點名。今早凍結的卡寫「等待到期日」3/31，登記是 2027/03/31 回查、04/30 到期。用上午已交付的 `89ddf0e2` 核同一等待，回傳「回查日」。保留原卡，待下一輪驗新卡。

**回歸與影響**　重播 12/18–26，去除新增的 `review_reasons` 後逐日與 `03290c1b` 的完整報告相等。`python -B -m pytest -q --tb=short -p no:cacheprovider '@tests/daily_smoke.txt' tests/test_codex_daily_acceptance.py tests/test_agent_workflow.py tests/test_phase_status_hint.py tests/test_roadmap_refs.py`。僅調整手動唯讀驗收及快測，不改無人值守命令、權限、研究帳或輸出內容。回退可還原驗收器及相應測試。

| 欄位 | 結果 |
|---|---|
| Current Phase | 10 |
| Current Step | 10A 交付複查與實際收件去向 |
| Zoom / Review | Z1／R1 |
| Verdict | GO 限唯讀診斷 |
| Acceptance status | 九日舊欄位與結果保持一致。回歸 365 項通過，停用測試快取有設定警告 |
| Blocking findings | 本次診斷無阻塞。空批仍無法驗到該步模型呼叫 |
| Non-blocking debt | 實寄和 APP 不足以推定固定對話首屏也有提到同一題。當日舊卡的標籤保留原狀 |
| Suggested next Step | 用下一輪自然交付對照更新薄卡、原題補查與固定對話 |

<a id="migration-1228"></a>

## 12/28　追完 12/17 的兩條交接

**AWS／意法半導體。** 12/17 晨間研究停在備包。當天 11:52 的後續研究把原線索接到 [12/16 的 6-K 摘錄](../../extractions/stm_6k_20261216_aws_inp_cw_lasers.json)，取得待審編號 1074。原件網址、日期與包內文件相符。台北時間 12:50:04 留下核准、12:50:13 套用，提交 `be2c7574`，12:52:57 結案。當日排程本身沒有完成這件事。

**排程能否備包。** 用 `python -B -m scripts.codex_daily_acceptance --date 2026-12-20` 對照前述交接，再按 12/17–28 每日 `drain_run` 的起迄時間，對回 `engine_b.todo.load()` 中新增的 `ra_admission`。12/18 的 1075、1076，12/19 的 1078 及 12/28 的 1088 落在研究時段內，同輪皆有備包和同步命令。1074、1084 在時段外。這是時間及命令交叉核對，未逐件證明操作者身分。

- 逐件比對關聯線索、`intake.actions.read_action` 的核准編號與摘要、套用時間、完成收據和主線祖先。六件都是一包一號，核准都在該次排程結束後、套用前。僅在記憶體把同一個待審包連續交給 `todo.upsert` 兩次，沿用同號。已推送包交回原收集器，未再提案。未重跑正式入圖。
- 驗收命令逐日重讀。12/20、25 為 ok，12/18、19、26、27 為 review，12/17、21–24、28 為 failed。個案有接手仍保留原輪失敗。12/28 整輪中斷原因未核。

**假設對照。** 原假設 `hy_0007_2026-09-25` 涉及 Lumentum、Coherent 與住友是否供應 Ayar Labs SuperNova 的雷射晶粒。12/17、24 的日期提醒都曾喚醒。12/25 的登記仍待確認 Coherent 或住友的具名供應，`ew_5157_2026-12-25` 接手，2027/03/24 重問、04/23 到期。原假設期限仍為 12/24。按 [10F 取題驗證](2026-12-19-001-feat-phase10-daily-alpha-plan.md#question-1228) 在副本驗到跨日待辦，是否供應仍待一手佐證。

**重驗。** `python -B -m pytest -q tests/test_ra_prepare_supersede.py tests/test_apply_ra_admission.py tests/test_research_actions.py tests/test_engine_b_todo.py tests/test_hypotheses.py`。含重複備包、錯誤核准、排程身分不能核准、失敗重試和跨日取題。偵探對照的使用限制沿用本頁首段，沒有新增盲測。
