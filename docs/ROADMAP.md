# StockBotv2 — Roadmap（2026-09-22 重建：圖是中心）

> **本檔只放 active future work：Phase 與四欄（做什麼／為什麼／驗收／前置）。**
> 判準與邊界住 [`AGENTS.md`](../AGENTS.md)；程序住 [`OPERATIONS.md`](OPERATIONS.md)；
> 決定紀錄住 [`brainstorms/2026-09-22-graph-first-direction-decision.md`](brainstorms/2026-09-22-graph-first-direction-decision.md)（G1–G12）。
> 前一版（Alpha Edge Phase 0–7、amendment、backlog）逐字封存於
> [`archive/roadmap-alpha-edge-2026-09-22.md`](archive/roadmap-alpha-edge-2026-09-22.md)。
> 圖是中心版自己已交付的部分也封存（2026-11-01）：Phase 0–6 列、2026-09-22 快照、消費層對照表、Phase 0 退役清單在
> [`archive/roadmap-phase-delivery-log.md`](archive/roadmap-phase-delivery-log.md)；已交付的旁支列在
> [`archive/roadmap-backlog-log.md`](archive/roadmap-backlog-log.md)（各檔 2026-11-01 節）；2026-11-27 再封存 Phase 8 列、兩列已交付旁支與已交付索引的交付敘述（各檔 2026-11-27 節）；2026-11-30 封存旁支「賭注句與今天的一頁」列（backlog-log 2026-11-30 節）；2026-12-04 封存旁支「APP：故事頁書架＋寫之後發生了什麼」列（backlog-log 2026-12-04 節）。
>
> ⚠ **驗收只准數圖、讀圖、敘事、等待 registry、追蹤表裡的東西**（G10）。本檔任何「幾檔通過某個 filter」型的驗收行都是違規，
> development-flow 八欄會把它判 NO_GO。
> ⚠ **現況數字會腐壞。** 每個數字附查證命令，引用前先跑。
> ⚠ **開發項只住這裡，不進 pq2。** 判準：`go` 之後改變的是「我知道什麼」（研究，pq2）還是「系統怎麼運作」（開發，本檔）。

---

## North Star

系統要能回答：**哪些邊緣小公司坐在一層被集中需求擠壓的薄供應層上；我們多早、憑哪條邊與哪段逐字知道；
判斷錯了什麼會先告訴我們；事後哪個管道與特徵真的產出了贏家。** 現行題材見〈研究主題範圍〉，本檔不綁題材。

```
來源選擇：公司的文件 → 層的文件                         【Phase 4】
    ↓
圖：節點／邊／逐字／provenance ＋ 入圖 gate                【不變】
    ↓
走圖（機械，零 LLM）：圖報洞 ＋ lead 點名 → 研究佇列       【Phase 2】
    ↓
讀圖（LLM，append-only）：層讀圖 ＋ 插槽讀圖              【Phase 2；研究並行】
    ↓                                  反證寫下 ──→ 鑄 watch    【Phase 1】
個股敘事（LLM，append-only）：哪幾層、占多少營收、誰想殺它  【Phase 3；研究並行】
    ↓                                  缺 X ──→ 鑄 watch         【Phase 3】
三個財務是非題：會死嗎／已定價嗎／出現在數字裡了嗎         【Phase 3】
    ↓
個股故事頁：偵探蒐證、一頁從頭讀得懂                       【Phase 8】
    ↓
人決定買不買、買多少；出場認反證；量測 power-law           【不變；Phase 5】

        等待 registry（已有，加「語意條件」kind）            【Phase 1】
        心跳：零 LLM 印 diff ｜ AI 層只讀 T0 篩過的文件 ｜「未檢 N」必印
```

**圖到人之間沒有任何一段算分數。** 舊管線在圖與人之間有十層，其中排序、籃子 filter、估值、多年橋、賭注四價、decision_lab 鑄號六層在 Phase 0 退役。

---

## Phase 表

> 標記：▶ 進行中｜◐ 部分交付、剩下的寫在該列｜○ 未開工｜✅ 完成。研究項（pq2）不占本表。
> **2026-12-19 使用者決定，開發主線是 [Phase 10](plans/2026-12-19-001-feat-phase10-daily-alpha-plan.md)。** 10A、10B 並行，10C 啟動早期卡與回醒，10D 待七日對照。9A–9C 已結案，9D、9E 保留原驗收與到期，不能以開新 Phase 取代。無參數 `/phase-run` 只接 10。查證 `python -c "from crons.phase_status_hint import active_step_text; print(active_step_text())"`。
> **研究與開發分工。** Claude Code、Codex 都能互動做深。單一正式 writer，其他對話可獨立查公開資料或只讀證據包，不同時寫同一棵樹，不在副本另立研究帳。獨立雷達七個交易日先各自交稿。
> **推進規則：** Verdict 為 `GO` 且沒有待使用者決定的問題時直接接續，Step 與 Phase 邊界一視同仁；六條停止條件住 `AGENTS.md`「協作與邊界」。
> **執行者是便宜模型時 Z1 以上預設 R1**（development-flow）。

| Phase | 做什麼 | 為什麼 | 驗收（數的是哪一層的東西） | 前置 |
|---|---|---|---|---|
| **0–6** ✅（2026-09-23 → 10-04 逐 Phase 結案：0 拆 09-23、1 等待與心跳 09-25、2 讀圖兩種單位＋走圖 09-26、3 候選狀態＋三題 09-30、4 層中心來源 10-02、5 量測 10-02、6 證據判準 10-04；plan、closeout 與 R2 verdict 的對照表住 [`plans/README.md`](plans/README.md)；四欄原列（含各 Phase 的 amendment 與結案數字）逐字封存於 [`archive/roadmap-phase-delivery-log.md`](archive/roadmap-phase-delivery-log.md) 2026-11-01 節） | North Star 圖上標了 Phase 號的那幾段：來源選擇（4）、走圖（2）、讀圖（2）、反證鑄 watch（1）、敘事與候選狀態（3）、三題（3）、量測（5）、證據判準（6）——都已交付，現行形狀住 ARCHITECTURE | 拆掉舊管線在圖與人之間的十層，圖到人之間才沒有分數；之後每一 Phase 各接一段 | 已結案；仍會自己出現的回查住心跳常駐計數器（Phase 5 ②圖預測表第一筆對／錯——段 4「圖預測」行；Phase 1 ④到期的 watch 不消失——短版狀態塊「watch 今日醒／到期／標旗」每天印） | — |
| **7 研究使用與量測（第一期）** ✅ 2026-12-06 提前結案（2026-10-04 開；closeout [`reports/2026-12-06-phase7-period1-closeout.md`](reports/2026-12-06-phase7-period1-closeout.md)；原 plan [`2026-10-04-001`](plans/2026-10-04-001-research-phase7-research-edge-plan.md)；外部雷達 56 天試驗 [`radar-day56.md`](reports/phase7/radar-day56.md) 算數 36/39 則→**正式續留**；日常研究與 `failure-log.md`／`cases.md` 回歸常態運作＋每季健檢，開發線轉入 Phase 9） | **研究、量測、開發不設比例（2026-10-07 使用者定案，plan A5；原「研究約 75%、量測約 15%、開發 ≤10%」）：擋住研究的開發排在研究前，過 gate 的開發項隨時提；系統主動提出的仍要指得出真實案例與重複次數。** **7.0 開場**：預先登記（十個 edge 假說與殺死條件、14 個 case 與類型、裁決規則、failure log、開發 gate、漏網稽核母體）＋T0 凍結（手動 manifest）；開發 gate 落地＋兩個當下修（巢狀 writer lock、thesis 逾期提醒量錯）；敘事範本「要翻倍需要什麼」（營業數字，不寫目標價）＋市值與近四季營收兩個 placeholder＋「已定價」白話＋重押讀圖換格層引用；敘事「加碼條件」`confirm[]`（寫下即登記 watch、觸及只提醒、不是買進訊號）；個股頁首屏照五題排列＋候選板與個股頁標「和持股共用需求錨」；**外部雷達**：daily 加一步只開 WebSearch 的 `claude -p`，網址必須出自同一次搜尋結果、每日約 5 則、寫成 tier-4 secondary lead、不喚醒語意 watch、不另發通知（它不是 last30days：有 provenance 契約），**八週試驗：2026-10-05 上線、第 56 天是 11-29；原停止條件照舊——「triaged_go 且追到一手或入圖、而且沒有別的管道更早登記」全期為 0 就退役；11-30 出「第 56 天報告」（逐筆 lead id、按儀器版本分段計數、沒跑的天照印），非 0 時續不續由使用者在 12-22 檢查點決定（2026-10-21 A10）**。**7.1／7.4 兩波研究**（光通訊跟 Q3 財報；電力與散熱兩條新鏈、該鏈的主題等權組在第一份敘事前前瞻定義；SNS 40 則 claim 裁決；二階瓶頸三個 case；800VDC 擱置五則回看）；**7.2 回放**（已定價、漏網稽核是機械的；parked 回查、輸家驗屍是研究）；**7.3** Q3 財報季裁決與 2×2；**7.5 檢查點**（決定紀錄 §10＋假說證據帳＋failure log 依重複次數排序＋雷達停止條件＋T1 manifest＋R2） | 機制遠超過使用（讀圖 4、敘事 4、可開每天 0、外部來源 1 個、測試 3,448）；edge 有沒有、從哪裡來，報酬量測要到 2027 才成熟，只能靠預先登記的案例、前瞻凍結與快迴路逐步淘汰假說；AXTI 顯示判斷層可能把我們從贏家身上說服走（n＝1）；LLM 研究者的知識截止（2026-06）讓之前的判讀回放不可信 | 第一期已由 4 讀圖／4 敘事擴張至 88 讀圖／115 敘事／7 故事頁／1,180 active watch；雷達 56 天算數 36 則→續留；12-06 頂層架構檢視暴露打法錯位與前瞻定價缺口，轉入 Phase 9 | 6 |
| **8 個股故事頁（消費端：問題清單、偵探分工、進 APP）** ✅ 2026-11-27（plan [`2026-11-26-001`](plans/2026-11-26-001-feat-phase8-story-page-app-plan.md)；結案報告 [`reports/2026-11-27-phase8-closeout.md`](reports/2026-11-27-phase8-closeout.md)——要使用者決定的五題 11-27 已答（§5）：舊頁先留、股價圖維持寫的時候畫、換版時條件沒改字的等待沿用原編號（當天做完）、撤回卡住先不改、下一檔做深 COHR；決定紀錄 [`brainstorms/2026-11-25-story-question-list-goal.md`](brainstorms/2026-11-25-story-question-list-goal.md)；原列逐字封存於 [`archive/roadmap-phase-delivery-log.md`](archive/roadmap-phase-delivery-log.md) 2026-11-27 節） | 每檔一頁從頭讀得懂的故事，一次寫到九成：問題清單住 skill [`stock-story`](../skills/stock-story/SKILL.md)（成績單＝[漏題帳](reports/phase8/story-question-log.md)），蒐證與落帳住 skill [`detective`](../skills/detective/SKILL.md)，一句「做深 <代號>」串起兩段；APP 個股頁先故事、後系統（ARCHITECTURE §6.12） | 使用者 2026-11-25：「希望起點能更接近我們的終點，例如下一隻深度偵探的股票，能一發到9成」 | 進展只數：**敘事**——因為做深而換版的檔數；**等待 registry**——故事頁「再一次要什麼」「夢醒」登記的 watch 條數 | 已結案；照帶小項見〈已交付列留下的遺留小項〉 |
| **9A 憲法校準、止血與退役清理** ✅ 2026-12-07（plan [`2026-12-06-001`](plans/2026-12-06-001-refactor-phase9a-foundation-cleanup-plan.md)；closeout [`reports/2026-12-07-phase9a-closeout.md`](reports/2026-12-07-phase9a-closeout.md)；結案 R2 C1–C5 修畢覆核 **`GO`**） | ① 憲法與活文件對齊＋Phase 7 一期結案；② 鬆綁 `pe_forward`（續禁目標價估值模型）與解除 v2 敘事強制 `{own_history_pctile}` 硬擋；③ 拆 100 億市值／12 家分析師硬門檻（10 家大買家錨點隔離、COHR 回主組、清心跳／短版「邊緣無法量」噪音）；④ 效能止血：停放比對快取（#155，92.5s→1.49s）、退役 `watches.json`（不動 `event_watches.json`）、`11_standing_go`、舊 `account_scorecard.py`、跳過 88 檔無敘事物化（2,250s→962.1s；心跳 199s→29.9s）；⑤ 精簡 `todo_ledger`（32→24 格、`going_concern` 收窄至持有∪故事頁）、`daily_routine.json` 支援分步設模型（預設全留 `opus+xhigh`）、收緊 `signal-triage` 擋 `relay_no_new_fact`、瘦身 `research-drain` | 12-06 實測 `13_materialize` 2,250s、`18_heartbeat` 199s、排程 drain 20/24 則純 X 轉述、三大零消費空轉與 8 格行政黑洞 | 已結案（R2 GO）：retired grep 0/0/0；`impact.undisposed` 1.49s；12-07 真排程 `13_materialize` 962.1s（-57%，剩餘逐檔 yfinance 移交 9C）、`18_heartbeat` 29.9s（-85%）、`15_invariants` 15/15 PASS；`event_watches.json` active=1,180 零流失 | 7 第一期 ✅ |
| **9B 三條線賠率卡引擎與跨模型防呆** ✅ 2026-12-08（plan [`2026-12-07-001`](plans/2026-12-07-001-feat-phase9b-three-lines-card-plan.md)；closeout [`reports/2026-12-08-phase9b-closeout.md`](reports/2026-12-08-phase9b-closeout.md)；結案 R2 CONDITIONAL_GO → 條件修正 → 窄範圍覆核 GO；本列照該 plan §0.4 的 A3 修訂改寫——使用者 12-07 十題作答） | ① 純 Python 引擎 `alpha/three_lines.py`：**快篩**（Engine C 既有快照與共識；只印事實與「現價要求的淨利／淨利率」反推行，單一泛用換算尺，不下判定、不亮旗）＋**做深卡**（研究 session 填假設檔：預收款／受限現金、稀釋／歸屬、訂單可取消與集中度三塊必填，低谷情境與做滿情境；全部算術 Python；一張卡一個成熟常態倍數區間、只能往保守調；兩面警示旗——供給時鐘撞車、週期高峰利潤〔2026-12-08 使用者讀過六張卡後選：不亮燈，最新一年、分析師估明年、歷史中位數三個數並排〕）；輸入兩道機械核對（數字逐字在引文裡、和 Engine C 同期快照對帳）；② **先用再磨**：四檔示範（COHR／AEHR／POWL／AXTI，對照 12-06 手工卡）＋兩檔做深共六張卡給使用者讀，再升級 `detective`（五張搜查令）與 `stock-story`（卡由程式拆成幾塊、接在故事講同一件事的夢多大、對手、買方、夢醒四節後面，不放頁首〔2026-12-08 修訂 A5 先訂一版；A4 原寫整塊接在第 9 題後，更早寫「放首屏」〕、岔路明朗度表、交稿前核數清單） | 四檔手工實測證實三條線切得出 B 軌鑽石／A 軌彩券／週期陷阱／產能鎖死；12-07 盲點檢查實測：Engine C 沒有淨利欄位、55 檔可開與已持有裡 38 檔沒有損益歷史、遠期 EPS 共識為正的 47 檔，同業分組估值 09-11 已量過否決——所以要靠程式算術、必填欄位與輸入核對讓換模型也算得出同一張，而不是把個股倍數拿去對產業區間 | 機制：純函式零 I/O、輸出鐵則四條各有測試、request path 四種證明、retired grep 0/0/0（不新增 keep-list）、全套 pytest、R2 GO；快篩每檔每格有值或宣告缺席（有值率只印、不設門檻）；等待 registry：示範卡登記的供給時鐘 watch 條數；使用者讀過六張卡 | 9A ✅ |
| **9C APP 去蕪存菁大改版** ✅ 2026-12-11（plan [`2026-12-09-001`](plans/2026-12-09-001-feat-phase9c-app-declutter-plan.md)；closeout [`reports/2026-12-10-phase9c-closeout.md`](reports/2026-12-10-phase9c-closeout.md)；結案 R2 CONDITIONAL_GO → 條件修正 → 窄範圍覆核 GO，12-11 真排程一格四項都過；本列照該 plan §0.4 的 A6 修訂改寫——使用者 12-08 定走勢圖進 9C、12-09 八題「都照你推薦」；9B 的交接清單見 [`reports/2026-12-08-phase9b-closeout.md`](reports/2026-12-08-phase9b-closeout.md) §5；每日頁方向來源 [`brainstorms/2026-12-07-sns-radar-decompose-loop.md`](brainstorms/2026-12-07-sns-radar-decompose-loop.md)） | ⓪ 每一檔個股頁頂端整寬收盤價線圖＋現價與當日漲跌（三個月／一年／三年；讀本機日線，每日物化不再逐檔連外；K 線不做——本機日線只有收盤價）；① 首頁置頂「大買家健康度條」（現有四條需求錨序列，全 APP 只有一份；只印數、不亮燈）＋書架加三條線卡短標＋候選一檔一行（三格快篩，點開看其餘六格；照代號排、不提供排序）；② **每一檔同一個骨架**（12-09 使用者讀①後改，plan 修訂 A8）：頂端（走勢圖＋現價、狀態、燈一排——每盞兩個字、不是綠的各一句）→ 短版（短故事三句 → 三條線一列「現價買了什麼、還沒買的要什麼」：低谷幾倍、現價買到哪一年的共識、做滿要的營收與淨利率和共識並排 → 快篩每格一句白話 → 在等什麼）→ 下面才是長版故事（做深的檔：12 題故事頁，卡拆四塊接夢多大／對手／買方／夢醒、同一個賭注還有誰接第 3 題、讀圖一行接第 7 題；「和系統對不上的」不上頁）或淺寫（沒做深）；其餘拿掉（需求錨搬首頁、營收條、示意圖、財報隔天反應、舊的「已定價嗎」尺；讀圖判讀在畫面上不印「A：」「B：」字頭——和 A 軌／B 軌撞字，使用者 12-09「可以」）；③（併入 ②：沒做深頁走同一個骨架，長版那一塊是淺寫）；④ 每日頁：可開只印檔數與今天的變動（APP 首頁先印得出「這一版還沒選」才准拿掉逐檔列；Discord 那一則跟著變短，第二次讀頁時連 Discord 一起看、一次修完），加「今天的事碰到圖上哪一層」與「浮出來、圖上還沒有的層」（停放時寫登記過的欄位；只列、不鑄號，待點名 `decompose`）；⑤ 三條線卡過期進待做清單一格、假設檔營收倍率把關、沒有敘事的大買家不產頁；⑥ 使用者兩次讀過之後拆舊：個股 artifact 沒人讀的鍵（`bet_share`、`event_reaction`、`page_fill` 等）、前端死函式（`rulerChart` 等）、前端沒在呼叫的 5 條 API 路由（原寫 7 條，12-09 實查更正；state kind 不動）與過期文案；⑦（plan 修訂 A9，12-09 使用者「不要只改一個個股喔 要改就改整個架構」，插入 9C.3b、✅ 同日）舊尺全拆：已定價嗎只剩三條線卡 ②、可開起始門那一條改看卡（沒卡不擋）、寫入端拒收退役記號、⑤ 被動格「敘事還在用舊尺」、故事頁 E7／E8、#206 抓取補最後一根已收盤的亞股日線；⑧（plan 修訂 A10，12-09 使用者問「我們判要或不要的理由是哪些？ 我記得我這邊不是應該是機械化的嗎？」後回「好 go A」，插入 9C.3c）起始門機械化：四項每一檔都驗、頂端印過或不過、門沒過的印「不可開：卡在 X」、「不要」只給門過了的且理由要指得回敘事某一句或三條線卡某一格 | 實查 233 檔 `analyst_view` 中 `bet_share` 僅 0.9%、`event_reaction` 8.2%、`demand_anchor` 重複塞 172 遍（3.36 MB）；12-08 手機寬實量：首頁約 7.7 個畫面、做深頁（COHR）約 26.6 個畫面且第一張股價圖在第 13 個畫面、沒做深頁約 8.4 個畫面、每日頁約三分之一是可開逐檔列；使用者 12-08：「點進去最上面，還是有個大橫屏現在的走勢吧…不然現在連價格都沒有也太少了」；12-07 檢視顯示缺層線索常沉底 log、且每日摘要缺少「大事碰到哪一層」的可讀脈絡 | 機制：request path 四種證明全綠、手機 390px 自檢 `overflow/overlaps/side_scroll` 全 0、頁面長度／artifact 體積／每日物化秒數的前後對照（只印；物化目標 180 秒內）、每日頁新區塊唯讀呈現、R2 GO；待做清單：「三條線卡該改版」那一格的張數；lead registry：未開層線索回填的筆數；人工 checkpoint：使用者讀過兩次（個股頁、首頁＋每日頁） | 9B ✅ |
| **9D SNS 發現地圖、找帳號、缺層閉環與大掃除** ▶（plan [`2026-12-12-001`](plans/2026-12-12-001-feat-phase9d-sns-discovery-map-plan.md) 2026-12-12 入庫；本列照該 plan §0.4 的 A16 修訂改寫——使用者 2026-12-12 同意在 9E 影子等待期間提前開、把重心定成「SNS 指路」、核准找帳號的 X API 上限；原列（主張對帳本掛既有 watch、站隊、溫度計）逐字見 A16 五欄的「原 roadmap」；方向來源 [`brainstorms/2026-12-07-sns-radar-decompose-loop.md`](brainstorms/2026-12-07-sns-radar-decompose-loop.md)） | ① **發現地圖**：把帳上已有的線索、等待、缺層帳、入圖紀錄導出成「來源人 × 層」——他指過哪些層、圖上有沒有、一手後來證實了沒、早幾天、我們挖了沒；Path Finder＝最早點出圖上沒有的層的人。純導出、不開新帳、不排名、不量股價；上成績單頁（取代已退役的股價計分表），外加一張「追蹤表每檔最早是哪個管道提到的」小表（只印）；② **找帳號**：X API 在上限內（一次性 10 美元、每月 15 美元；每日抓取的每月 10 美元另計）從一手已證實的事倒著找誰先講、從缺口找、順藤摸瓜；候選先影子試用（只抓、不進每日線索流），命中的貼文由強模型逐則讀原句，收不收由使用者定；③ **缺層閉環**：圖上沒有的層過門檻（2 個以上不同來源，或一則買方一手的資本承諾）才鑄 pq2、同時最多 2 題，提案附「誰最早指的與他的紀錄」；拆完每一層有終局（只養薄層）；雷達法說題補繁中與日文搜尋字；④ **大掃除**：半退役死碼（`legacy_axes`、`repricing_check`、`gap_closure` 沒讀者的部分、舊計分表殘骸）、`decision_lab/` 隔離凍結、9C 交接小項、成績單抓價改讀本機日線、`library/private/tmp_*` 打包後刪（結案 R2 審過清單才刪）、`thesis/` 單筆 `coherent_cpo` 歸檔走 pq2；⑤ 瘦身 `daily-brief`／`alpha-status`／`investment-research` 並對齊 `docs/ARCHITECTURE.md`。**第二段（9E.10 之後，最早 2027-01-09）**：帳號季檢（汰換與轉正，使用者一季定一次）、舊層休眠（程式提名、使用者一句話定；只退出雷達輪替與主動搜尋，等待照在）、Reddit／股癌來源調查（只串 API 或別人整理好的筆記；選了才接）。技術岔路站隊與擁擠度溫度計移到旁支 | 使用者 2026-12-12：「我知道SNS可能不算一手，但他們確實很多內線或科技新finding，那邊應該是真的alpha來源吧…那邊深挖出來的東西，讓我們決定深挖哪裡，勝率是否會更高?」「帳號我們怎麼找? 之前可能是我手動提供」——SNS 現在只是一則一則被查證的線索，沒有任何一處彙整成「誰一直在指哪一層、後來成真了沒」，「照它挖會不會更準」沒有量過（舊計分表量喊完之後的股價，12-06 退役）。同日實量（快照，量法見 plan §0.3）：五個 X 帳號近 90 天 3,048 則線索、入圖 28；等待裡指得回 X 線索的 263 條、判過觸及 2 條；缺層決定過 29 層，拆的 17 層研究題 16 停放、1 入圖——拆了之後沒有終局；找帳號至今全靠使用者手動提供（5 個帳號）。12-07 檢視：台廠法說中文搜尋盲區（每日 36 次搜尋中文 6–7 次）、缺層沉底（`decompose_proposals` 與 `graph_walk` 互踢皮球）、高核准率下沒有新陳代謝；半退役檔案與過時 skill／架構圖持續消耗維護與 context | **lead registry、等待 registry、缺層帳**：地圖每一列帶得回線索與等待的 id、開獎四值各幾筆、早於一手「未知」幾筆、缺層每一層指得出最早點名者；**待辦池**：缺層提案鑄了幾題（同時 ≤ 2）與各自去向、「已排研究」而研究題全到終局的層數歸零；**等待 registry**：休眠前後逐條相同；**追蹤表**：最早管道各組的檔數與既有三個量（只印）；**人工 checkpoint**：使用者讀過地圖與提名單，以及帳號季檢、休眠、Reddit／股癌三個決定；機制：找帳號兩桶花費不超過上限且每次呼叫有記帳、sandbox impact review、全套 pytest、invariants、retired grep、Decision Store sha256 不變、R2 GO。**命中率高低、提名幾個帳號、雷達多收幾則不當驗收** | 9E 影子等待期間並行（使用者 2026-12-12；原定「9E 結案後」）：9E.10 標 ✅ 之前不改預篩、判定佇列與判定命令、research-drain 判等待段、線索分流，也不動兩個影子的母體（plan §0 第 1 條）；第二段等 9E.10 |
| **9E daily 機械步驟＋drain 自動化（守門自動，注意力留給後面）** ▶（plan [`2026-12-10-001`](plans/2026-12-10-001-feat-phase9e-daily-drain-automation-plan.md) 2026-12-10 入庫、2026-12-11 9C 結案時轉 active；本列照該 plan §0.4 的 A12、A14 修訂改寫——使用者 2026-12-10 開 plan 前八題一次答完，同日下午補「一輪要有終點」；方向來源、實測與修訂 A7 五欄住 [`brainstorms/2026-12-09-drain-automation-fanout-trial.md`](brainstorms/2026-12-09-drain-automation-fanout-trial.md)） | ⓪ **研究的一輪有終點（排最前；使用者 2026-12-10 下午）**：一輪 `/research-drain`（排程的與使用者貼的同一套）跑完，帳上剩下的只准是使用者的事（待你決定、可開待你選、等你給文件、選一檔做深）——待做清單每一格標「歸誰」、收尾印結帳（最新到幾點、沒清完的與原因、剩你的幾件）、開場提示與短版不再因為流進新東西叫使用者去清（會叫人的只剩三種警報）、research-drain 的規定照終點重整、人看得到的用詞清一次；① 等待預篩：單位改成「一條等待 × 一份比得到它的文件」（同一刻比中的其餘文件不再被算成看過，failure log #209；當天預篩之後才醒的因此併進同一輪）、照文件平行、每日 10 份上限改成這一步的總時限、長文件分段給全文；② 貴模型預篩說無關的等待由程式歸位（使用者 2026-12-10 定：做，分兩段）——先影子 4 週：程式只記它會怎麼歸、判定時不給看預篩結論；使用者看過量測數字才放手，放手的同一個 change 補上每天隨機盲抽 5%、抽到漏判那一類公告退回人判、`AGENTS.md`「只標旗不判定」改句（L15）；**觸及永遠不由程式判定**；③ 線索分流：daily 用零工具的 Sonnet 小工把過了 triage 的線索分成「直接停放／值得追」，LLM 只提議、程式驗證——先影子 2 週，已入圖／已備包／使用者點名的線索被判停放 0 則、而且這類累積 ≥ 20 則才放行（量不過換 Opus）；放行後長對話只做值得追的與盲抽出來的（INV-5）；④ 每日收尾交給使用者的是「今天圖、敘事、等待多了什麼」，不是計數下降：短版頂端 drain 那一行擴成三格「入圖包 +N｜敘事換版 N｜等待觸及 N」，APP 每日頁照抄；⑤ 開發過夜把沒做完的改動收進旁支 commit、主樹回到乾淨（擋掉排程 drain 的兩種原因裡，新節錄那一種 2026-12-09 已當下修，這是寫到一半的程式那一種）；⑥ 接手旁支「排程叫醒 research-drain」B 試跑的回顧（試跑到 2027-01-10） | 使用者 2026-12-09：「目的是讓daily機械步驟+drain 更自動化更完整更快 這樣我的注意力才能放在後面的事情 而不是一直人工去下drain 然後我也沒有得到什麼東西只有數字變低了而已」。同日實測（快照，細節與量法見方向來源 §1–§2）：排程 drain 12-09 那一輪 144 分鐘、53 美元，等待判定 313 對全無關、線索 107 則停放 105；貴模型預篩說無關的 2,182 筆判定歷史上 0 筆觸及；近 14 天 1,209 筆判定裡 334 筆沒經過預篩（10 份上限擠掉 61、預篩後才醒約 270）；近 30 天 2,987 則線索入圖 30，其中指名線索與 decompose 占 21；5 位便宜小工平行在一分鐘內讀完同一批，但 8 對真觸及漏 3——快是真的，便宜模型不能當自動歸位的依據。2026-12-10 寫 plan 時另量到（快照，量法見 plan §0.3）：語意等待醒來時同一刻比中的其餘文件被一起算成已消化，2,921 個「等待 × 文件」配對沒有任何叫醒、標旗或判定紀錄，其中等待還開著的 1,886 個。同日下午使用者：「不然我根本不知道終點在哪 每次research drain然後下一輪還是叫我繼續drain? …一直清零但結果甚至沒有清零 根本沒有進展」——當天排程那一輪 07:26 已把線索 54、未檢 85、叫醒擋下 65、敘事該重寫 76 全做到終局，14:00 開 session 的提示仍印清之前的數字並叫他去清；每格隔天早上再長出來（12-07→12-08 一天：+41／+68／+24／+46），流量被印成存量。同一個疑問 12-03 問過一次，11-01 盲點審查量過一次（plan §0.1） | **等待 registry**：每日排程收尾時「醒來還沒判」的筆數與最老天數、判定紀錄裡沒經過預篩的比例、比中卻沒有任何標旗或判定紀錄的配對數（2026-12-10 是 2,921）歸零、程式會歸位的配對被獨立判定改判觸及的筆數（影子期與放手後的盲抽，只印）；**lead registry**：每日收尾時未到終局的線索筆數與最老天數、小工提議和最後終局不一致的筆數（只印）、已入圖／已備包／使用者點名的線索被判「直接停放」的則數；**圖與敘事**：每日收尾段寫得出當天新增的入圖包、換版的敘事、觸及的等待各幾筆；**待辦池與各 registry**：一輪收尾時沒到終局的每一件都有寫出來的原因（沒有原因的件數 0）；**人工 checkpoint**：排程那一輪正常跑完的日子，開場提示與短版叫使用者去清的次數（目標 0）、使用者沒有手動下 drain 的連續天數（讀執行紀錄與落檔的短版）；機制：sandbox impact review、全套 pytest、invariants、R2 GO（等待判定的寫入路徑屬 R2 trigger） | 9C（同一個 working tree 只讓一個 agent 寫，9C 也動每日物化與短版）；排在 9D 之前（使用者 2026-12-10 選「先 9E」；開 plan 前的判斷點答案住方向來源 §3「使用者定了的（2026-12-10）」）。**2026-12-12：建置做完進入影子等待，使用者同意 9D 在等待期間提前開——本 Phase 的 plan 移到 `plans/README.md` 第二張表並行，12-26 起由使用者指名續跑** |
| **10 Daily 第一眼與 Alpha 早期發現** ▶（[共同計畫](plans/2026-12-19-001-feat-phase10-daily-alpha-plan.md)，2026-12-19） | **10A** 用同一份晨報呈現變化、來源、決定與失敗。**10B** 名單外供應層探索、初篩缺口全查、一般停放先回看快照前 30 天（含當日），更早案例隨新件比對、不要及起始門未過按公司查公告。**10C** 按問題選短卡、專題或故事，對讀原判斷。**10D** 七日比較後決定是否接獨立雷達 | 使用者指定。LPKF 正式公告未進收件，快訊曾漏看名單外載板條件。金居的投資公告只回答原問題的一部分，完整故事來不及承接早期問題。週期與 B 的理由需能區分 | 10A 從畫面追回原線索和當輪未完，缺件明示。10B 從等待、敘事及正反原文重建首次能問的問題，舊版未分軌不猜。10C 核對改判、續等與失效能回到原帳。10D 逐日驗漏接及延遲，沒有增量也可不接。結案 R2 | 10B.2 與 10C 依計畫 §2.7、§2.8 啟用，既有 9E 驗收、試跑期限與人工 gate 保留。10D 只對照 |

**每個 Phase 開工前要有 plan；沒有就停。** Phase 與 plan 檔的對照、以及「開 plan session」要貼的指令住 [`plans/README.md`](plans/README.md)。

### 研究並行（不是 Phase）

**2026-10-04 起研究本身就是 Phase 7**（持續型；預先登記、凍結、檢查點），研究項仍走 pq1／pq2、不占本表。

### 旁支開發項（不是 Phase；不插進執行中的 Phase，排在 Phase 之間或使用者點名時做）

| 項目 | 做什麼 | 為什麼 | 驗收（機制存在與否） | 前置 |
|---|---|---|---|---|
| 〔10A 關注增量〕 [個股關注與晨間增量偵探](plans/2026-12-18-attention.md) ◐ | 持股及點名每天查增量，觀察報重要異動，A 股分區 | 12-18 使用者指定。首頁 14 筆研究「不要」易被當成個人選擇，AWS／意法與 JX 同日各有未對到關注檔的線索 | 用 `python -m crons.focus status` 對照自然排程短版，抽查一則對到原文、既有敘事和下一個驗證點。未完與漏檢須可見 | 沿用晨間交付、名冊、現行候選板與既有試跑期限。不增人工核准範圍 |
| **Codex 遷移** ◐（使用者指定，2026-12-28 前） | 收尾偵探盲測、驗正式 Daily、隔離驗證 Scheduled Drain、清理補跑工具與依賴。[執行與界線](plans/2026-12-16-codex-migration.md) | Claude 訂閱到期。Daily 已有 Codex 設定，Drain 與補跑需分開驗證 | `python -m scripts.codex_daily_acceptance --date 2026-12-17` 核當日批次、套用、心跳及寄送。排程 Drain 另核真實喚醒、執行收據、未完成原因和原有四道人工作業。合成回放不可代替 | Daily 需正式排程收據。Drain 寫入需共用鎖介面及獨立安全審查，不更動 9E 量測 |
| **Codex 排程研究缺口** ◐（12-17 原生 CLI 隔離驗證，待 12-18 正式驗收） | 同一份 research-drain 技能沿用既有追源、備包和待審登記機制，核對假設對照入口 | [12-17 首輪](plans/2026-12-16-codex-migration.md#12-17-首輪驗收結果) 有 1 則 AWS／意法半導體線索明確回報無法備包，另有 1 條假設待對照 | 隔離重放該案例，合格包可追溯到來源、線索和單一待審編號，重試不重號，資料不足留具體原因。未經人工核准圖零變更。假設有處置或明示受阻。正式輪核對收據，不設每天最低入圖數 | 確認最窄寫入面與獨立安全覆核，保留人工 gate，不動 9E 影子量測 |
| **海外財報來源** ⏸ 凍結（2026-12-06 Phase 9A：舊三年 TTM P/S 百分位退役改三條線，50 檔可開裡 48–50 檔已直接有前瞻共識與現股數，不再為中港歐加補寫三年歷史股數爬蟲；已交付①台股／②20-F／③日本 EDINET／④韓國 OpenDART 照留） | **剩中港、歐洲、加澳**（凍結不補）。已做：①台股歷史股數（MOPS t163sb05；12 檔台股 12/12 有值）、②20-F 年度封面股數（ARBE、HIMX、POET 3/3；掛牌單位比率住名冊 `ordinary_per_listed_unit`，幣別不換照舊）、③日本 EDINET 13/13、④韓國 OpenDART 6/6 寫入 `fundamental_history` | 原為補齊舊三年 P/S 百分位；2026-12-06 改採三條線後前瞻資料已覆蓋 96–100% | 已交付四市場維持綠燈 | 凍結 |
| **IR／E-IR 一手 feed** ⏸（failure log #147；使用者 2026-11-10「J 排到 12-22」；plan `2026-11-10-001` J） | 有現行敘事的公司，IR 新聞頁或 E-IR 登記成 harvest 一手 feed（逐家、只連那一台主機、UA 不帶信箱；新增對外主機要在同一個 change 做 sandbox impact review） | 只在 IR 網站的一手沒有 producer、watch 叫不醒（INV-4）：EROC 10-07 HD 長缸供貨新聞稿（沒交 8-K）、日東紡 3110.T 11-05 質疑應答（E-IR、不在 TDnet；`ew_0420` 沒醒）、雲南鍺業 002428 11-10 投資者關係活動記錄表（巨潮 `relation` 那一區，harvest 沒接；11-11 drain 才讀到）、三井金属 5706.T 10-30 官網新聞稿（MicroThin 產能提前，`ew_2307` 沒醒；failure log #157），4 次 | 12-22 先量：failure log #32 缺 X 回掃那 17 檔裡沒抓進來的 15 檔，漏掉的一手有幾則**只在 IR 頁上**（交易所、EDGAR、MOPS 都沒有）——數字交使用者選做不做；做的話重放 10-07、11-05 各出一筆 lead、叫醒 `ew_0420` | 2026-12-22 檢查點（plan `2026-11-02-001` §5「12-22 前不開新 feed」） |
| **停放未處置對照的計算量** ✅ 2026-12-07（failure log #155；已於 Phase 9A Step 9A.3 交付，見索引） | `engine_b.impact.undisposed` 依公司快取名稱形式、編譯 regex 與 `watch_by_entity`（按原序排序保持確定性） | 11-11 實測 `build_queue` 92.5s（140 萬次比對） | 1,841 則停放 lead 實測 1.49s（~60x）、`order_diffs=0`、`tests/test_impact.py` 全綠 | Phase 9A.3 ✅ |
| **產業序列的叫醒：經濟部玻纖布月資料** ○（未排程；2026-11-14 富喬試點，研究日誌三十七） | 經濟部工業產品群統計調查（`service.moea.gov.tw/EE520`，ASP.NET 表單）每月抓「玻璃纖維梭織布」那一列（產量、銷量、銷售值、存貨），算每公斤單價年增與存貨月數；敘事寫成這條序列的翻倍條件，登記成有 producer 的 watch——新的一期上架就檢、條件成立就醒。只做玻纖布；別的產品等有敘事真的寫了再加（L17：general 到資料支持的那一格） | 富喬 1815.TWO `ib_3ceb0197ab61b53a`（11-14）把假設寫成這條序列的數字（每公斤單價年增維持正、存貨月數留在 1 以下；2010 年那一輪是存貨先回升、兩個月後價格見頂），卻**不能登記成反證**：沒有程式每月去抓，登記了不會自己醒（INV-4）——現在是一段要人記得的文字（L14）。同層台玻 1802.TW 的翻倍條件同一條序列；使用者 11-14 兩次問「這個量我們能從哪裡看著更精準」。次數：1 檔已寫、1 檔同層待寫 | 等待 registry 裡有 producer 的序列 watch 由 0 筆變成 ≥1 筆（1815 的序列反證）；新的一期上架後，那筆 watch 的檢查紀錄前進一次（查證：`python -m engine_b.event_watch counters` 與該 watch 的檢查欄） | 新增對外主機要在同一個 change 做 sandbox impact review；欄位與查詢參數見研究日誌三十七 |
| **敘事事實句綁逐字錨點** ⏸ 凍結（2026-12-06 Phase 9A：A/A2 已交付，**B 舊檔 338 句回填停辦**，新做深檔改由 Phase 9B 財報三陷阱必填＋Python 全算術＋紅隊核數接棒；plan [`2026-11-13-001`](plans/2026-11-13-001-dev-fact-anchor-plan.md)） | 敘事與故事裡講事實的句子，寫的時候各帶一段**逐字原文**（引用檔名＋那一段原文的字，像讀圖 citation 的 quote）；既有錨點帳本保留唯讀，不再回填未做深舊敘事 | 11-13 曾查 27 份舊敘事有誤；但 12-01 回填實測卡在 4 種綁不到原文句型恆亮且消耗大量 drain 額度，改把嚴格核數集中到做深三條線卡與故事頁 | 既有錨點紀錄與程式不壞；待做清單 ⑤ 停列 `todo.fact_anchor` | 凍結 |
| **⑤ 錨點格對四種句型恆亮** ⏸ 凍結（2026-12-06 Phase 9A：隨上列舊檔錨點回填停辦一併凍結） | 原擬把四種綁不到原文的句型改成標記；因 Phase 9A 停辦舊檔錨點回填與移除 ⑤ 該格，不再需要另建標記機制 | 同上列 | ⑤ 不再對舊檔錨點恆亮 | 凍結 |
| 〔10B 偵探反例〕 **偵探：計畫外線索組裝** ◐（使用者 2026-11-18「都做吧 做出一版我們再繼續精進」；M0 ✅、第一版 ✅ 同日；精進照案例庫） | 機械組線索包（`python -m alpha detective pack <代號>`：圖上一跳鄰居、同層供應商與買方、同層對手的客戶〔第二跳，每家只留最新 12 份〕；點名它們的自家庫文件、共識軌跡、由鄰居角色產生的問句；`--as-of` 回溯包排除日期不明與晚於回溯日、清掉我們後來寫的字，每一步數出來）→ 強模型唯讀子代理照 `PROMPT.md` 回報 → `python -m alpha detective verify` 核引文（含清單外）→ 主 session 寫進敘事量級段、每條登 watch → 案例庫 `skills/detective/cases.md` | 1 次：AXTI M0（2026-11-18）——共識 FY2027 約等於照計畫、單價不變的路徑；計畫外的漲價只有把兩份不同當事人的文件放在一起才看得到（AOI 10-Q 的金額＋雲南鍺業公告的片數 → 2027 年 4 吋每片約 1,080 美元），手組線索包花掉一整段 session | 第一版：①AXTI 回溯包（2026-09-07）對 M0 手組 58 份覆蓋 56、現況包對手組 137 份覆蓋 131，漏的類別印得出（圖上沒邊、第二跳每家上限）；②M0 的 31 條引文用 `verify` 重核 31／31 逐字且行號對、清單外 0；③AXTI 敘事 `ib_5018383c73cf77ed` 量級②③多了偵探線索，登 `ew_3562`（反證 #9）、`ew_3566`（加碼條件）。精進：案例庫「結果」欄每季數中／錯／未決（只數 watch 判定，不數跑了幾次、找到幾條） | M0 ✅；AGENTS 子代理常規 opt-in ② ✅ |
| 〔10B 初篩與追源覆核〕 [收件到重問](plans/2026-12-19-001-feat-phase10-daily-alpha-plan.md) ◐ | 核對雷達給定主體、附件、轉述有無原件承接及公開原件暫時取不到的去向 | 12/09、12/16 同一等待兩次誤判主體無關。12/19 重查時，兩份此前受阻的公司原件已可取讀 | 用原收件重放，比對同一等待、敘事及取得的原件。可核、未揭露、等待未來三者各列，保留無須改判的反例 | 12/19 核准初篩補讀、追源一次重試、早期問題、主等待網搜及存量覆核。查 `python -m scripts.phase10_review`。續驗跨日實查與反例，9E 與獨立雷達分開對照 |
| 〔10B 研究廣度〕 **偵探研究的廣度與深度** ◐（使用者 2026-12-17 指定，隨正常做深驗證） | 以 Claude 舊案的廣度與深度為參照，優先找計畫外上行。從買方、對手、替代方案與時間差交叉找可能性，再追到誰付錢、這家公司何時能多賺、能多賺多少、什麼證據會推翻它。 | [三檔同包對照](../skills/detective/cases.md#偵探同包對照) 暴露三種會改變判斷的漏點，分別是牧德交機空檔、永鼎國內現貨價可能早於海外長約鬆動、Stabilis 管線先接通。只核引文看不出這些缺口。 | 在案例庫對照新案初稿與後續查證，列出有證據的新增上行、重大漏點、過度推論，指出改變了哪句敘事、哪條反證或有到期日的等待。到期回看證實、推翻或未決。舊稿同樣回查原文，不以條數或吻合率驗收。 | 凍結提示與原包，從正常研究累積未測過的新案。互動與排程分開記，單次測試不改預設推理強度。 |
| **排程叫醒 research-drain** ◐（**B 試跑 2026-12-07～2027-01-10、回顧 01-11**——原訂 12-13 到期，使用者 2026-12-09「一次做好吧 看你怎麼安排」延長：頭三天跳過兩天，可看的只有一輪；使用者 2026-12-06「好 可以」改成 B，取代 12-04「A try」——A 只跑了 12-05 一輪） | daily 的最後一步 ⑳ 啟動第二個 Windows 工作 `StockBotv2-Drain`（沒有自己的時間觸發；`scripts/register_drain_task.py` 由 config `drain` 導出），它在另一個行程跑 `crons/scheduled_drain.py run`：以 `scheduled_drain` 身分跑 `writer_guard check`（不過就記 skipped、不叫模型）→ 取鎖 → `claude -p` 權限模式 auto（和互動視窗同一個分類器；init 不是 auto 就殺）→ 照 research-drain「排程喚醒」段跑一輪（不做深、gate 一個都不鬆）→ 放鎖、寫執行紀錄。daily 本身照舊不做研究；09:00 以後才走到 ⑳、不在試跑期、或關閉就不觸發，也寫理由。心跳短版 ④ 每天一行「排程 drain｜昨天 跑完／跳過／失敗／沒觸發」；試跑到期後改印「等你回顧」、不自己續排。**2026-12-10 改**（Phase 9C Step 9C.5 讀②修正；使用者「改吧 還是daily也提早一點 這樣我早上才能看到」、選「07:30 前」）：daily 05:10、觸發搬到收工標記後的 ⑰b、prompt 帶收工時刻 07:20；短版等 drain 收尾才寄、最晚 07:30 照寄（`crons/brief_send.py`、工作 `StockBotv2-BriefDeadline`），那一行搬到短版頂端、講**今天**這一輪。**2026-12-09 補兩件**（failure log #205）：①working tree 不乾淨而跳過時，紀錄與心跳那一行帶「幾個檔、最後什麼時候改、為什麼不能繞過」；②沒 commit 的東西全部是上一個 session 留下的新節錄（`drain.park_untracked`，現在只有 `library/raw/*.txt`、閒置滿 60 分）時照跑、不碰它們，跑完由入口核對沒被改、沒被 `git add`——寫到一半的程式或文件照舊整輪不跑。能力面與 sandbox impact review 見 OPERATIONS「排程 drain」 | 使用者 12-04：「話說我發現現在research drain好像夠穩定了 還是daily後自動可以在這裡定時喚醒research drain?」——研究只在互動 session，使用者沒開 drain 的日子，daily 叫醒的等待與新 lead 就等到他下次開（12-04 開跑前心跳印「最老 21 天」）。12-06：A 的排程（互動 session 內的 CronCreate）只活在那個 Claude 行程裡，行程結束、Windows 更新重開機後無聲消失——跳過與沒觸發都不推播、兩者同形（L13），使用者問了才知道；同時發現兩個 session 都叫 interactive，鎖分不出你的視窗和排程開的那一個 | 2027-01-11 回顧印：觸發幾次、跑完幾輪、跳過與沒觸發各幾輪與原因（執行紀錄 `drain_run_*`／`drain_trigger_*`；跳過的那幾天各是哪些檔沒 commit、有幾天是停放照跑）、每輪收尾時短版 ⑤ 非零格數與最老滯留天數（對照 12-04 開跑前最老 21 天）、使用者另外手動開 drain 幾次、被分類器擋下的動作、停放的檔有沒有被動到；由使用者決定續、改或停；回顧之後的做法併進 Phase 9E（2026-12-09 加列）。頭三天（12-07～12-09）的快照住 [`brainstorms/2026-12-09-drain-automation-fanout-trial.md`](brainstorms/2026-12-09-drain-automation-fanout-trial.md) §1 | 無 |
| 〔10B 停放回查〕 **停放理由裡的承諾要有載體** ○（未排程；研究日誌六十七、2026-12-04；動到停放的寫入端＝Z2，動手前先給 plan） | 停放 lead 時，理由裡有承諾字（下一版、換版補、補一句、下次、待查、再查……）的那一句必須帶登記 id（`lead_…`／`ew_…`／`[n]`／ROADMAP／failure log #），比照研究日誌落點的封閉字彙（`tests/test_research_log_landings.py`）；先決定只印還是擋寫入，以及描述已做之事的誤報（「瓶頸格補一句」）怎麼分 | 12-04 drain：SIVE 的 AOI、Semtech 兩則停放理由寫「SIVE 敘事換版時補」、沒有載體，之後的換版都沒補（當晚補上）——研究日誌落點規則（12-02）的對稱面沒做（L17）；同一套字掃 11-01 起停放的 1,405 則，承諾那一句沒有 id 的 50 則，`lead_1fb997a5090aab4d8855cd57836a31e0` 同晚逐條判完：已做 6、誤報或已有自己的等待 9、只是「可引用」的建議與條件式 16、**真承諾還開著 19 則（沒有任何等待，到讀圖重讀那天不會有人看到）→ 補 5 條日期等待 ew_4166–ew_4170**；真漏 3 次（SIVE 兩則；1519.TW 12-03 換版早於它的等待醒、沒補到） | 新停放的理由裡，承諾字那一句沒有登記 id 的＝0（數 lead registry；掃描的字表與載體表寫在該 lead 的 gap 欄）；誤報率照 12-04 那一輪（50 則裡 5 則描述已做的事、15 則只是建議）定只印還是擋 | 無（候選 50 則已判完） |
| 〔10A 來源健康〕 **X API 餘額進每日短版** ○（未排程；2026-12-13 Phase 9D Step 9D.10 發現；動到 daily 會跑的東西＝同一個 change 做 sandbox impact review） | daily 抓完 X 之後順手讀一次餘額（`fetchers.x_api.get_credits`，同一台主機、同一個憑證、不花錢），寫進那一步的執行紀錄；心跳段 1 與短版狀態塊每天印「X 餘額 $N（照近 14 天日均約可再撐 M 天）」，不到 14 天粗體「該儲值了」；讀不到印「讀不到」、不印成 0。互動 session 現在已經有 `python -m engine_b.source_scout meter`（12-13） | X API 是預付餘額，每日抓取和找帳號扣同一筆，而系統只記自己估的花費、不知道帳戶剩多少。2 次：**2026-12-13** 使用者開 9D.10 時說「其實我不知道我的X API還有多少錢」——當場讀到 2.42 美元（每日抓取一天約 0.26，約九天就斷；核准的一次性回推 10 美元跑不了，9D.10 停在等儲值）；**2026-11-25** 第一次試 X 搜尋時也是用暫存腳本手讀餘額（11.56 → 10.63）。餘額歸零之後每日抓取那一步預期會被 API 拒絕、當天沒有 X 線索（還沒實際發生過，回什麼代碼沒驗），而 9E 兩個影子的母體正靠它 | 機制存在與否：短版狀態塊每天有「X 餘額」那一格（會自己出現的計數器，不是要人記得去查）；餘額讀不到時那一格印「讀不到」；`tests/test_daily_task.py`、心跳測試各一條 | 無（`get_credits`、`meter_lines` 已在 12-13 落地） |
| **猜測對帳：猜中／沒中／還在等，一人一列往前記** ○（未排程；使用者 2026-12-13 提、同日「剩下都照建議」；plan [`2026-12-12-001`](plans/2026-12-12-001-feat-phase9d-sns-discovery-map-plan.md) §0.6 第 48、57 條；動到線索的欄位與地圖導出＝Z2，動手前先給 plan） | 帳號講了一個**具體、可否證的猜測**（哪家公司、哪件事）時，把它和「轉述已經發生的事」分開記：猜測掛一條有到期的等待（等的是一手：法說、重訊、公告），醒來判定有一手證實＝中、到期沒有＝沒中、還沒到期＝還在等。發現地圖每個帳號多一列「猜測：中 N／沒中 N／還在等 N」——照代號字母序、不排名、三個數不合成一個數。只呈現：不進任何 gate、不改候選狀態、不給動作。「這算不算一個猜測」是判斷：便宜模型只標旗，判定留給互動 session | 倒著找是從已經發生的事回頭搜，**只找得到猜中的，猜錯的不在樣本裡**。2 次：第一輪回推（2026-12-13）搜到 @hodl5x 在光智／先銳 × Coherent 意向協議公告前 36 天寫「I'm guessing Coherent」、@aleabitoreddit 在 MACOM 法說前 51 天寫「Maybe Macom and Japanese giants still have spare capacity」——各中一次，但兩則都是拿已證實的事件倒著搜出來的，不是命中率。使用者同日問了兩次（「猜的準，對我們是不是也是正向意義」「如果今天我們統計得出猜的準的人…我可能就會決定買入了?」）——沒有往前記，這一格會被人自己用印象補上，而印象只記得猜中的 | 等待 registry 裡指得回一則貼文、標成猜測的等待由 0 筆變成 ≥1 筆，每筆有到期；發現地圖至少一個帳號的那一列三個數加起來 ≥1；第一筆到期的醒來後落在「中」或「沒中」其中一格、不消失（INV-2）。**不驗「準不準」**——樣本夠之前那是倖存者 | 影子試用的貼文先累積（2026-12-14 起每週一）；**不動 Phase 9E 影子量的範圍**（9E.10 ✅ 之前一個字不改）→ 最早排在 9D.11 之後；plan 要先答一題：沒寫時間的猜測給多長的到期 |
| 〔10B SNS 回查〕 **做深的線索包帶「SNS 指過、還沒回一手核的事」** ◐（[2026-12-17 晨間交付](plans/2026-12-17-001-research-delivery.md) 已接現況包，待真實敘事或有期等待驗收。回溯與遮名包整批排除現況線索。2026-12-13 Phase 9D Step 9D.10 發現；plan [`2026-12-12-001`](plans/2026-12-12-001-feat-phase9d-sns-discovery-map-plan.md) §0.6 第 60 條；動到線索包的組法＝Z2，動手前先給 plan） | 組線索包時多一段：點名這家公司或它一跳鄰居的貼文（正式帳號的線索、影子貼文、找帳號判成「是」的候選），每列原句、日期、帳號、「回一手核了沒」。**只當待核的問句**交給偵探與主 session：不當事實、不進敘事；核到一手才以那份文件的身分引用（來源等級照文件，不照帳號）。帳號的看法與目標價不收。只讀影子帳與候選帳，不寫 lead registry | SNS 找到的東西現在到不了做深：線索包只掃自家庫的節錄（12-13 實查 2,025 份，沒有一則貼文）、發現地圖只印在成績單頁。1 輪：2026-12-13 缺口字判完，挑 40 件貼文裡可核的事比對線索庫，18 件沒有、其中 15 件連公司名都沒出現過——只住在一份報告裡，沒有任何路會把它帶到做深或每日短版（L13：產出沒到下游手上）。使用者同日問：「未來這個東西會怎樣出現在眼前? 做深會包含SNS看法? 還是只有成績單能看?」 | 對一檔有貼文點名的公司做深之後：敘事裡至少一句的出處鏈是「貼文 → 一手文件」，或由這一段登記了一條有到期的等待；沒核到的留在段裡印「還沒核」、不消失（INV-3）。不數「包裡多了幾則貼文」——那是研究量 | 貼文對公司的對照走名冊（INV-1；地圖現在只對到層）；回溯包照貼文日期排除；不動 Phase 9E 影子量的範圍 |
| **持有但判「不要」的持股：反證與加碼改住敘事** ○（未排程；2026-12-15 互動 drain；[1046] 計畫第④步；改技能規則句＝動到 thesis mutation 這個人工 gate 的適用範圍，動手前先給使用者看那一句怎麼改） | `skills/research-drain/SKILL.md` 段 5 ⓓ「持有但判『不要』的持股其反證與加碼住 thesis，走 thesis mutation」與 `skills/detective/cases.md` 第 58 行同義句，改成住敘事（`disproof[]`／`confirm[]`＋watch，和其他檔同一條路）；thesis 留給使用者另外點名要寫的長期論點 | 這句讓持股的條件住在一個沒有 producer 的地方：2026-11-27 COHR 做深的線索 6、7、8 沒有 watch 落點、只能鑄 [949] 等使用者；2026-12-12 Phase 9D 大掃除第 6 項查到 thesis coherent_cpo 的 11 項檢核點與反證有 7 項沒人盯。2 次、同一檔。2026-12-15 COHR 敘事 `ib_3935a8ce7da919e6` 已接手那 11 項（ew_4502–ew_4511），retired 提案 [1069] 等使用者；之後 `thesis/lifecycle.json` 不剩 active 或 review_required 的 thesis，這句規則對 0 檔適用、卻還會把下一檔持股導去 thesis | 兩個檔裡那句改掉；`thesis/lifecycle.json` 沒有 active thesis 時，持有且判「不要」的檔其反證全部有 watch（數等待 registry：source_ref 指回該檔現行敘事的反證數＝敘事 `disproof[]` 條數） | [1069] 使用者決定 |
| 〔10C 故事對版〕 **有故事頁的檔，敘事換版後短故事沒重綁＝個股頁靜默消失** ◐（2026-12-20 對版與待辦已接入，使用者選定嚴格重綁。等下一次實際換版核對個股頁。查 `python -m alpha story-page gaps`、`python -m pytest -q tests/test_phase10_maintenance.py`，見 [10C 驗收](plans/2026-12-19-001-feat-phase10-daily-alpha-plan.md)） | 有故事頁（做深過）的檔，短故事沒對著現行敘事時，⑤「故事頁該對版」數到它（同一格、同一份判定，不另開一行）；`story-page rebind` 在短故事各格逐字還站得住時連短故事一起綁到新版（和 `library/private/drain_tools/story_rebind.py` 同一種抄法，賭注句與淺寫頁首照抄、反證編號變了就拒收要人改）；沒有故事頁的檔照 Phase 9A.4 維持停辦 | 「做完」要寫給這一版的短故事（修訂 A11），但 `story:stale` 在 9A.4 整格改成 `retired_admin`——那次是要停未做深檔的短故事維護，連做深過的檔一起停了。結果敘事一換版，頁就退回名單，沒有任何計數器出聲。2026-12-15 一天 5 檔、19 份故事頁裡的四分之一：AXTI、3081.TWO（當天清晨排程換騎、故事頁有對版、短故事沒綁）、SIVE.ST、420770.KQ（本輪敘事換版）、COHR（短故事停在 12-09 那一版）；其中 SIVE.ST 與 COHR 是持股。收尾重啟 APP 時才看到 COHR 與 GIGAVIS 的個股頁 404，手動重綁五檔 | 敘事換版後還沒重綁短故事的那一刻，⑤「故事頁該對版」那一格數得到它（測試一條：有故事頁＋短故事對舊版 → 數 1；沒故事頁 → 數 0）；重綁後 APP `/api/v1/stocks/<T>` 回 200。驗收數字：故事頁 19 份裡個股頁看得到的份數，在下一次敘事換版之後不掉 | 無 |
| **技術岔路站隊與擁擠度溫度計** ○（未排程；2026-12-12 自 Phase 9D 移出，plan [`2026-12-12-001`](plans/2026-12-12-001-feat-phase9d-sns-discovery-map-plan.md) §0.1 第 5 點；原構想住 [`brainstorms/2026-12-07-sns-radar-decompose-loop.md`](brainstorms/2026-12-07-sns-radar-decompose-loop.md)） | 發現地圖往下游的兩個讀法：①技術岔路站隊——同一個岔路上，開獎紀錄好的來源人各站哪一邊（去重搬運、質重於量）；②粗粒度擁擠度溫度計——一層同時被多少不同來源在講。兩者都只呈現、不排序、不進任何 gate | 使用者 2026-12-12 把 9D 的重心定成「SNS 指路」；站隊與溫度計要建在開獎紀錄上，而同日實量指得回 X 線索的 263 條等待裡只有 2 條判過觸及——現在做等於把未量測的東西當訊號（INV-5）。次數：0（還沒有一個領域的開獎樣本夠），所以不排程、只留重問的條件 | 先過門再排程：發現地圖任一領域「已證實」滿 10 筆，或 2027-03-31（先到的那個），心跳印「站隊與溫度計等你看要不要開」（這個到期提醒在 9D.3 落地）；使用者說開，另給 plan（Z2） | Phase 9D 發現地圖（9D.2、9D.3）；上述門檻 |

### 已交付的旁支（索引；原列逐字封存於 [`archive/roadmap-backlog-log.md`](archive/roadmap-backlog-log.md) 2026-11-01 起各節，含每項的驗收數字與查證命令）

> 日期＝交付日。這裡只留落點，讓程式註解裡的 `ROADMAP「標題」` 找得到；要看做了什麼、數字怎麼變，讀封存列。

- 2026-12-16 **Daily 六個提議步驟支援 Codex CLI**（使用者指定，Claude 訂閱到 12-28）——原生唯讀、雷達與輪詢逐次核對搜尋事件，無須指定 Windows 沙盒後端。驗收與回復見 [OPERATIONS](OPERATIONS.md#daily-的-codex-cli-與回復)。查證 `python -m crons.daily_task --dry-run`。Drain 仍走 Claude。

- 2026-12-16 **Codex 訂閱額度與 App Server 驗證**（使用者指定，確認遷移條件）——互動查詢 `python -m scripts.codex_app_probe`。額度查詢和 Daily CLI 分開，見 OPERATIONS「Codex 訂閱額度與 App Server 驗證」。

- 2026-12-15 **財報過了法定期限還沒拿到就自動補**（使用者 12-15「Ok go」，沒有 ROADMAP 列、這一行就是紀錄）——三個入口只准互動跑、靠心跳一行計數器叫人補，11-15～12-15 那一行一個月沒人讀（日本 12 檔、韓國 7 檔、台股 1 季落後）；daily ②c `engine_c.filing_autosync`：零網路判台股季報股數、日本 EDINET、韓國 OpenDART 有沒有過期限還缺的那一期，有才跑該來源既有的 `--sync`／`sync_latest`、對方遲交 7 天重查；排程 drain 身分 fail closed（`engine_b.writer_lock.env_owner`）；sandbox impact review 見 OPERATIONS「daily ②c 財報落後自動補」；驗收：12-16 daily 有 `02c_filing_autosync` 一列；`tests/test_filing_autosync.py`、`tests/test_codex_daily_permissions.py`
- 2026-12-07 **停放未處置對照的計算量**（failure log #155；於 Phase 9A Step 9A.3 交付）——`engine_b/impact.py` 依公司快取 `company_matchers`、`node_patterns`、`slot_mentions` 與 `watch_by_entity`（保留原序）；1,841 則真資料停放 lead 由 92.5s 降至 1.49–1.56s（~60x），0 誤差、0 順序漂移；`tests/test_impact.py`
- 2026-12-04 **APP：故事頁書架＋寫之後發生了什麼**（使用者 12-04「APP 照做」；原列逐字封存於 backlog-log 2026-12-04 節）——首頁大盤那一行下面一格「故事頁」：只列有故事頁的檔、照寫於與現行版新到舊（閱讀順序不是推薦，候選清單照字母、組序不動）、每檔帶候選狀態；「寫之後」只列指得回編號的事（敘事換版、新一手入庫、等待判碰到或醒來還沒判、對帳日過了），另印兩個現在的狀態（押的那一層讀圖要重讀、敘事該重寫）；原列寫的「候選狀態變了」印不出來——故事頁的帳沒記寫的時候是哪個狀態，改印現在的狀態、不冒充變化。物化端 `webapp/story_shelf.py`、API `webapp.api._story_shelf`、候選列 `check_past`；機制見 ARCHITECTURE §6.12「故事頁書架」，sandbox impact review 見 OPERATIONS 同日一節。驗收：物化後首頁印出現行故事頁 6 檔各自的「寫之後」（headless Edge）；COHR 以 11-27 第一版當基準重放印出敘事換版 `ib_1b0021da729e2bb9` 與新一手 2 份；原列的「`python -m webapp status` 列得出那個 kind」不適用——書架不是從 Daily 搬來的段落、也不是新 kind，住在每檔判讀的 overview（status 照列 230 份）；`tests/test_webapp_story_shelf.py`
- 2026-12-04 **總錨與錢沒變的錨鏈變動**（failure log #190；使用者 12-04「開發ok」→ 試做還原 →「190 ①」，沒有 ROADMAP 列、這一行就是紀錄）——`config/sector_anchors.json` 新 `umbrella_anchors`（AI 算力叢集建置）：`query.bottleneck.demand_chain` 具體錨優先、不穿過總錨往上走、走不到具體錨才落總錨；「押同一個需求」照 `config/demand_anchor_series.json` 的序列展開總錨（`alpha.demand_anchor.umbrella_cover`）；讀圖分級新 `anchor_same_money`（low）。驗收：結構表 198 列改掛總錨、原鏈沒經過總錨的 0 列；現行讀圖 88 份 stale 只剩入圖帶出的 3 份；可開 43 不因錨名更正而變；POWL 與持有的 COHR、SIVE.ST 那一句照在；`tests/test_umbrella_anchor.py`、`tests/test_structure_reading_ledger.py`、`tests/test_five_questions_shared_bet.py`
- 2026-12-04 **做深每週 2 檔**（使用者 12-04「改，每週 2 檔好了 但有token的情況我也會主動」，沒有 ROADMAP 列、這一行就是紀錄）——AGENTS「個股的消費單位是一頁故事」改句：沒點名的週由研究 session 代點，照「做深能回答什麼」挑、每檔一句理由、不照會不會漲挑；⑤ 新格「做深本週還沒開」（`engine_b.todo_ledger` 的 `DEEP_DIVES_PER_WEEK`：本週登記的 `directed:deep_dive` lead 不到 2 則就數差幾檔，使用者點的一起算）；挑法、登記、收尾與量法見 research-drain「做深挑選」；驗收：交付當天這一格 2、登兩則後 0；`tests/test_todo_ledger.py`
- 2026-12-03 **組變了就叫重寫**（failure log #164 第 3 次過 gate；使用者 12-03「164直接做」，沒有 ROADMAP 列、這一行就是紀錄）——組帳換版不叫任何敘事重寫，12-01 三組換版後 8 份現行敘事的組主張照舊（寫「不在組」「組還沒定義」，或沒提組）：⑤「敘事該重寫」多一種原因「組變了」（候選板整板清單 `kind=cohort`；`alpha.theme_cohort.membership_change`：已定價那段文字寫下的那一刻與現在比組員資格，只比組帳、比 company_id；照抄的換版不重算；組帳讀不到＝板上 `cohort_check` 宣告沒算）；驗收：重放 12-02 收盤點名 8 檔（下午已修的 1519.TW、002270.SZ、NVTS 在內），今天點名的 5 檔當晚重述後 0；清法見 research-drain「ⓑ⁵ 組變了」；機制見 ARCHITECTURE「待做清單」；`tests/test_rewrite_cohort.py`
- 2026-12-03 **存原文節錄時列出那家公司叫不醒的語意等待**（failure log #138 第 2 次過 gate；使用者 12-03「開發項直接做掉」，沒有 ROADMAP 列、這一行就是紀錄）——互動 session 讀到的一手沒有一步送進語意判定（日東紡 E-IR 寫了 `ew_0420` 的條件，watch 一直 active）：`python -m engine_b.event_watch raw-waits <檔>`（`engine_b/event_watch.py::raw_waits`；檔名對名冊、不猜，只印不寫；`--as-of` 照當天重放、`--all` 連涵蓋面內的也列、`--entity` 手動指定）；驗收：重放 11-09 日東紡節錄列出 `ew_0420`，近 30 天 471 份節錄 125 份（26.5%）列出條件、中位數 5 條；用法見 source-trace §5；`tests/test_raw_waits.py`
- 2026-11-30 **⑤ 多兩格：會計師意見還沒讀、不在任何主題組**（使用者看亞泰個股頁問「going concern 這一格為什麼還沒做」→「好 這邊補掉吧」，沒有 ROADMAP 列、這一行就是紀錄）——會死嗎第四盞與已定價②③都有「還沒做」卻沒有任何一格排它（INV-4）：候選列加法欄 `going_concern`（`alpha.candidates.going_concern_state`）、`alpha.providers.theme_cohorts.cohort_state`、⑤ `todo.going_concern`／`todo.no_cohort`（交付當天 42／16 檔；已提案在 pq2 的扣掉點名）；亞泰當天經 [950] 讀完；清法見 research-drain「段『會計師意見』」「段『主題組』」；機制見 ARCHITECTURE「待做清單」；`tests/test_todo_going_concern_cohort.py`
- 2026-11-30 **賭注句與今天的一頁**（使用者 11-30「收掉吧」；設計稿第三版 §4–§5）——賭注句與對帳日曆（故事紀錄選填鍵、⑤ 三格「賭注句還沒寫／翻倍條件還沒寫成數字／沒有對帳日」，S4 2026-11-28 寫完）、H16 判讀與表 A（[`reports/phase7/replay-h16-results.md`](reports/phase7/replay-h16-results.md)）；表 B 只交過私有第一版（2026-11-23），不做成 APP 頁，要看時點名、照當天資料出一份；機制見 ARCHITECTURE §6.11；`tests/test_bet_line.py`
- 2026-11-28 **個股頁沒有「系統裡的它」那一節：系統現值拆進講同一件事的那一節**（使用者「系統裡的它就融合進整個報告裡面啊…系統裡的它就是報告內容啊…變成一段不知道為什麼突然出現的一坨文字」，沒有 ROADMAP 列、這一行就是紀錄）——一張表 `SYSTEM_PLACES`（故事頁照節、沒做深的檔照短故事的格）、元件 `systemPieces`、一節一個灰框「系統現值・每天更新」（`liveBox`）、三題的數字各一個展開（`questionNumbers`）；`systemBlock`／`storySystemBlock`／`systemNumbers` 拿掉；Sivers 故事頁第 1 題一句「照頁尾『系統裡的它』那張示意圖」指錯位置，換一版改掉；機制見 ARCHITECTURE §6.12；`tests/test_story_hero.py -k spread`
- 2026-11-28 **刪舊版個股頁（`#/old/`，頁首＋十三塊）**（使用者「2 go」，沒有 ROADMAP 列、這一行就是紀錄）——`briefCard` 與只有它用的八個函式拿掉；需求錨與「吃到多少」兩張圖搬進新版（同日起在講市場多大的那一節，見上一行）；存著的舊連結轉到新版；機制見 ARCHITECTURE §6.12；`tests/test_webapp_api.py -k story_page_only`
- 2026-11-28 **故事頁的「系統裡的它」瘦身、排成故事的一節**（使用者指示「瘦身」「原本 old 還存在的那一段，就融合進去現在新的敘事頁面」，沒有 ROADMAP 列、這一行就是紀錄；**同日被第一行取代**——使用者說還是一坨，瘦身那一刀照留）——有故事頁的檔當時走 `storySystemBlock`（只留帳上會自己變的；故事講過的不重印）；機制見 ARCHITECTURE §6.12
- 2026-11-27 **淺寫頁首：還沒做深的檔先有一段頁首**（使用者指示「走2」，沒有 ROADMAP 列、這一行就是紀錄）——故事紀錄選填鍵 `hero`（`alpha/narrative/story.py::hero_problems`）、⑤「頁首還沒寫」（`todo.hero`，交付當天 18 檔）；新個股頁「系統裡的它」加回會不會死一行（`lampLine`）；機制見 ARCHITECTURE §6.11、§6.12；`tests/test_story_hero.py`
- 2026-11-19 **故事已定價段的股價脈絡帶截至日**——寫入端拒收沒有截至日的股價走勢句（`alpha.narrative.contracts.undated_price_move_claims`）；`tests/test_stories.py -k price_move`
- 2026-11-19 **偵探回溯：起漲點前看**——結論：停在校準用途（清淨組配對分辨 2／6，看不出）、遮名組 11-19 關閉；偵探提示出處格式鎖字（`tests/test_detective.py`）；plan `2026-11-18-001`；2027-05-31 重算見〈已交付列留下的遺留小項〉
- 2026-11-19 **閉環母體讀「買得到嗎」**——閉環母體封閉字彙加 `not_buyable`（`alpha/closure.py::POPULATIONS`）、候選板沒有敘事的列附 `access`；`tests/test_closure_population.py`
- 2026-11-19 **短版每週一印一行紙上籃子**——短版 ④ 每週一一行（`crons/heartbeat.py::paper_basket_line`）；`tests/test_paper_basket_line.py`
- 2026-11-18 **量級獨立一格**——敘事 v2 選填第八格 `magnitude`（`alpha/narrative/contracts.py::OPTIONAL_SLOT_KEYS_V2`）
- 2026-11-12 **敘事寫入前逐句核對**——`python -m alpha brief-check`（`alpha/narrative/fact_check.py`）、⑤「敘事還沒逐句核對」；`tests/test_fact_check.py`
- 2026-11-10 **敘事寫入收據列出上一版之後進池、這一版沒指到的一手**——`alpha/providers/unread_primary.py`；`tests/test_unread_primary.py`
- 2026-11-10 **台股重訊回補：每日補抓前幾天、新進範圍回補 90 天**——`crons/harvest_leads.py::harvest_mops_history`；sandbox impact review 在 OPERATIONS「台股重訊回補」；`tests/test_mops_history_backfill.py`
- 2026-11-10 **私有券商報告建索引、讀某檔時列出點名它的報告**——`python -m sourcing.private_docs`；`tests/test_private_docs.py`
- 2026-11-10 **研究讀燈與讀敘事全文的出口遮價格欄**——`python -m alpha lights`、`alpha/price_mask.py`；`tests/test_price_mask.py`
- 2026-11-10 **讀圖反證寫「新進」卻漏列 develops 的公司就在收據點名**——`alpha/structure_reading/entrants.py`；`tests/test_reading_entrants.py`
- 2026-11-10 **何時格的裁決點已過就叫重寫**——`alpha/narrative/checkpoints.py`；`tests/test_narrative_checkpoints.py`
- 2026-11-10 **錯的訊號逐條對反證**——`alpha.narrative.contracts.wrong_signal_items`；`tests/test_wrong_signal_refs.py`
- 2026-11-10 **負債燈只算借款、租賃另列**——Engine C 快照 `lease_liabilities`；`tests/test_wipeout_debt_leases.py`
- 2026-11-08 **首頁最上面一行「大盤同期」**——QQQ、SOXX、IWM、0050 最近 30 個交易日；`tests/test_webapp_home_benchmarks.py`
- 2026-11-04 **人工核准的屬性決議走到讀圖**——`query.bottleneck.collapse_assertions` 套 `library/resolutions/` 的核准決議；`tests/test_resolution_reaches_readings.py`
- 2026-11-04 **看了沒買與兩道門的 R2 條件修正**——`tests/test_looked_log.py`、`tests/test_open_two_gates.py`、`tests/test_stock_page_phase3.py`
- 2026-11-03 **逾期型反證**——敘事 `disproof[].deadline`；`tests/test_deadline_disproof.py`
- 2026-11-03 **可開分起始與加碼兩道門**——起始門四項決定可開、讀到邊與深挖清單改當加碼條件、已定價等回落併回可開；`tests/test_open_two_gates.py`
- 2026-11-03 **候選板標出只差已定價**（⚠ 同日隨等回落退役）——`tests/test_priced_only.py`
- 2026-11-03 **個股頁 schema**——`briefing/analyst_view/page_schema.py`、層說明 ledger（`python -m alpha layer-note`）、回饋紀錄 `docs/feedback/stock-page.jsonl`
- 2026-11-03 **敘事 stale 計數器**——`alpha.candidates.body_behind_readings`；`tests/test_narrative_stale_24.py`
- 2026-11-03 **海外財報來源 ②20-F**——名冊 `ordinary_per_listed_unit`；`tests/test_three_questions.py`
- 2026-11-03 **成交紀錄遺留八項**——`record_trade.py`；`tests/test_record_trade_leftovers.py`
- 2026-11-01 **等回落的重開條件**（⚠ 2026-11-03 隨等回落退役）——`tests/test_reopen.py`
- 2026-11-01 **alpha 格只觀測**——`config/target_allocation.json` 的 alpha 格 `observed_only`；`tests/test_alpha_observed_only.py`
- 2026-11-01 **週額度常駐計數器**——`crons/llm_step.py::_rate_limit`、短版 ④ 一行、`python -m crons.llm_quota`（只印不擋，門檻量到 2026-12-01 再定）；`tests/test_llm_quota.py`
- 2026-11-01 **邊緣門檻的遲滯與在門檻上計數器**——`alpha/providers/edge.py::attach_prior_judgments`；`tests/test_edge_hysteresis.py`
- 2026-10-31 **只改字面值的換版不重設判斷日**——敘事 v2 選填 `restates`，判斷日與正文版沿用被重述那一版；`tests/test_brief_restates.py`
- 2026-10-31 **首屏敘事不寫死燈色與價格報酬**——寫入端拒收「燈名＋顏色」、已定價那一格寫收盤價只印 ⚠；`tests/test_narrative_literals.py`
- 2026-10-31 **宣告可開前的深挖清單**（2026-11-03 起是加碼條件、不擋可開，見「可開分起始與加碼兩道門」）——`alpha/narrative/depth_check.py` 十個鍵，宣告可開時逐項印缺哪幾項（只印不擋）
- 2026-10-30 **等回落的價格叫醒**（⚠ 2026-11-03 隨等回落退役，見「可開分起始與加碼兩道門」）——候選板每天算 `pulled_back`、狀態塊「等回落 N（已回落 M）」；`tests/test_priced_since.py`
- 2026-10-30 **缺 X 三分法與文件請求上限**——`candidate_state.missing_kind`（filing／layer／user_document）、同時開著的文件請求上限 5 只印不擋、心跳段 5「文件請求計分」
- 2026-10-30 **融資型資料中心 capex 進需求錨**——`oracle_cash_capex`／`coreweave_cash_capex` 兩條單一型序列掛四個錨；`tests/test_demand_anchor.py`
- 2026-10-29 **個股頁：故事層與依據層**——每格分故事與依據、故事 ledger（`python -m alpha stories --gaps`）；ARCHITECTURE §6.11
- 2026-10-29 **paper 線取價上限照代號截掉過半**——拿掉上限全部取價，抓不到的逐檔列 `price_budget.unpriced`／`rate_limited`
- 2026-10-28 **APP 照使用者問題重組**——11 頁 → 5 頁（公司／每日／圖／成績單／資產配置）；[`brainstorms/2026-10-28-app-attention-ia.md`](brainstorms/2026-10-28-app-attention-ia.md)，每段去處 ARCHITECTURE §6.9
- 2026-10-27 **叫醒先過預篩（追源線索、讀圖客戶重讀）**——`event_watch.wake_screen` 唯一判斷、`wake-queue`／`wake-judge`；`tests/test_wake_screen.py`
- 2026-10-21 **已定價變動常駐計數器**——心跳段 2 等回落行印「判斷日的百分位 → 今天」；`tests/test_priced_since.py`
- 2026-10-21 **雷達精進**——A 當下修、B 市場層第 6 題、C1–C4（`engine_b/impact.py` 影響對照、停放前處置、摘要「可能怎麼影響」、讀過的層輪替）；`docs/reports/phase7/miss-replay.md`
- 2026-10-15 **人工觀測的取代鏈收多值（Engine C `manual_observations`）**——A：唯一 owner `engine_c.manual_observations`＋append-only `manual_observation_supersessions`；closure-gate「同一期間有多筆生效觀測」14 → 0；[757] 換匯值的更正另鑄 [758]，2026-10-15 go、已寫入 Engine C ledger
- 2026-10-08 **名冊候選分層與批次登記**——A：`onboard-candidates --tier／--mark-supply／--draft`、`todo add-registry-batch`／`complete-registry-batch`、`engine_b.cli registry-rescan`；plan `plans/2026-10-08-001-dev-phase7-batch-plan.md`
- 2026-10-08 **daily 短版三個修正**——健康度只在額度真被擋才寫「沒跑」、市場大事逐則列、待你決定帶建議指令；`tests/test_daily_digest.py`
- 2026-10-08 **名冊外判邊緣**——`python -m alpha edge <代號…>`，同一個邊緣判定、逐欄標來源
- 2026-10-07 **研究預算分層（深度在層、廣度在檔）**——Phase 7 Step 7.0g：閉環母體收窄、母體外逐檔列名、資料檢查母體＝全部個股頁
- 2026-10-06 **多主題等權組**——追蹤表與計分表每一列用自己所屬的組；[713] 電力、[714] 散熱；plan `plans/2026-10-05-002-feat-multi-theme-cohort-proposal.md`
- 2026-10-02 **Phase 4 plan 的使用者定案輸入**——八項各排進 Phase 4／6 plan（稀釋燈改讀新股發行金額 → Phase 6 只認募資文件、240 條舊反證退役、`_TICKER_ENRICHMENT` 退出身分解析…）
- 2026-10-01 **重載會洗掉 SourceDoc 的分段標籤與標題**——Phase 4 Step 4.2e：section／title 寫回抽取 JSON，不一致計數 10＋21 → 0
- 2026-10-01 **本機 Research Action apply 入口**——Phase 4 Step 4.2d：固定入口，未結案 `ra_admission`／`ref_id`／digest／未過期四道 fail closed
- 2026-09-30 **需求側可刻意不主張＋相對漲幅不上首屏**——Abstention `readings/demand_side`（圖上真的沒座位才 settled）；相對漲幅只在稽核區
- 2026-09-30 **成交紀錄：首次建倉走對話＋兩個小修**——`record_trade.py` 新列建倉、同一 trade_id 重跑 fail closed、一筆成交只讀一次 Sheet；R2 四輪後 GO；遺留見下
- 2026-09-30 **APP 看得懂：首屏三個字可點、候選板與結構表活起來**——三個字點開稽核區、候選狀態行寫理由與到期、結構表用節點名
- 2026-09-25 **Graph MCP 退役**——Phase 2 Step 2.1：`mcp_server/` 刪、I 組殭屍 grep 掃所有 tracked 檔（`scripts/retired_mechanism_grep.py`）

### 已交付列留下的遺留小項（未排程；不占四欄——要排程時照 AGENTS 補四欄與案例次數；事發與修法方向住封存列）

- **SourceDoc 重複稽核 ⑤**——同一事件、不同 URL 的重複看不到（MACOM Q3 FY26 兩份逐字稿、IQE 兩份）：沒有共同 canonical 邊、沒灌大證據，記錄不處理。
- **`ignored` 名單接 held_index／心跳**——機制可做；`config/holdings_coverage.json` 的 ignored 目前清空（7803 已出清），沒有觸發案例。
- **偵探回溯清淨組的完整窗口**——2027-05-31 重算對照、補 6／12 個月超額（`python -m alpha detective score --group clean`；plan `2026-11-18-001`）；到期是重看，不是丟。
- **故事頁照帶小項**（Phase 8 結案報告 §5 #5、§7）——敘事撤回又不再寫新版時，故事頁卡在「該對版」（使用者 11-27「先不改」，第一次真的撞到再選）；R2 不阻擋 N1、N2、N4 與窄範圍覆核兩條。今天都是 0 個真實案例。

---

## Phase 0 退役清單（已封存；執行面在測試裡）

八組 regex、keep-list 的五類合法理由、「驗收是差集不是絕對零」、decision_lab 凍結表（留／刪／搬）與「測試跟機制走」的清單（2026-09-22 盤點、09-23 結案）逐字封存於 [`archive/roadmap-phase-delivery-log.md`](archive/roadmap-phase-delivery-log.md) 2026-11-01 節。執行面：`scripts/retired_mechanism_grep.py`（A–H 八組＋I 組 Graph MCP），`tests/test_retired_mechanisms_stay_retired.py` 每次 pytest 重現三個驗收數字（2026-10-06 使用者指示；Phase 7 failure log #30）；誤報的處理是改字、或列 keep-list 並寫出類別與理由，不放寬 regex。查證：`python scripts/retired_mechanism_grep.py`。

---

## 硬約束（沿用 2026-09-16，2026-09-22 修訂三條）

1. **不重建 Neo4j。** 資產是 EdgeAssertion 的 provenance。
2. **舊 Decision Store 凍結唯讀：schema 不動、資料不刪、不再寫入**（L10）。新收據住 `library/trades/trade_log.jsonl` 的成交事件內；硬擋住 `record_trade.py`（G12）。
3. **四個人工 gate 不放寬；L8 不放寬。**
4. ~~`rank_bottlenecks()` 仍是唯一排序權威~~ → **排序不再是任何佇列或頁面的輸入**；結構表只做稽核（G1）。
5. **系統不給 alpha 部位尺寸、不下單、不連 broker。**
6. **beta 訊號不得復刻；beta 開發凍結。**
7. ~~不因籃子空就放寬篩選條件~~ → **候選狀態「可開」為零就零，不得放寬**；讓它非空的路是研究。
8. **last30days 不串進無人值守管線。**
9. ~~既有測試檔全部保留~~ → **測試跟機制走**：退役機制的測試同 commit 退役；活的機制不可刪斷言。
10. **改任何 `python -m <module>` 命令字串前先走 sandbox impact review 五步。**
11. **六條 hard invariant 全程適用。**
12. **Local-first；不開對外的寫入入口。**（2026-09-25 Phase 2 Step 2.1 改寫：原句「Core 不得 import `mcp_server`」守的套件已刪）
13. **Sheet 是部位真相**；alpha 不用貸款資金是使用者紀律，系統不建 gate。
14. **`AGENTS.md` 只寫目標與邊界**；lesson 判準句不刪，事發住 `docs/lessons-incidents.md`。

## 研究主題範圍

- **現行題材（2026-09）：AI capex。** 需求錨 SSOT 是 `config/sector_anchors.json`；**本檔與 AGENTS 都不綁題材**。
  2026-10-06 使用者加選 **AI 生醫**（pq2 [723]）；2026-10-21 收窄成「三問全中才算」：付錢的是 AI 程式、買的是實體輸入且量跟著 AI 走、落得到一層或具名供應商（使用者「生醫 go」；同日移除非 AI 的中國創新藥授權鏈 `cnbio`）——需求錨等 decompose 在圖上長出節點後再進 `sector_anchors.json`，
  它與 AI capex 共用「前沿 AI 實驗室的支出」這個上游（相關性要點明，N 條鏈 ≠ N 個獨立賭注）。查證：`grep -n aibio config/themes.txt`。
- 新題材由使用者選；機制是 `system-decompose`，提案自動鑄 pq2（manual 型），同時 open 最多兩個，drop 過的不重生。
- HBM：SK Hynix／Samsung 不主動 onboarding（擁擠度）。humanoid 的可投資機會在零組件供應商不在整機。

## 明確不做（理由已量測，勿重開）

- **不做加權綜合分數、不做全域排序、不做首選**（G1；2026-09-22）。
- **不得長回單點目標價估值模型**：不算單點目標價、不對 peer 倍數做回歸校準（2026-09-11 量過「需求同源不代表估值可比」）；**2026-12-06 校準允許「三條線賠率卡」**——僅以已知現價反推市場隱含營收與成熟產業常態倍數寬區間（Python 全算術、不輸出目標價、不排序）。
- **不做 ROADMAP 驗收 linter**（L16-4：會誤報的防呆本身是過度工程）；驗收層由 development-flow 八欄的人工欄位守。
- 沿用：peer valuation／`peer_groups.json`、等待機制三套併入 Event Watch（G7 是加 kind 不是併）、待辦池 evidence conflict 類型、ETF 完整 look-through、Confidence 五軸重構、技術指標擴充、貸款 glide path、parked lead embedding 召回、`coverage_gaps` 走 `DEPENDS_ON`。理由逐條在 archive「明確不排程」。

## 每個 Phase 的 completion gate

historical-failure-matrix §9 八項（regression suite、invariant audit、無未解釋語意 diff、無新 dual authority、無 silent drop、point-in-time、lifecycle 可達、該 Phase 的 critical failure 有 executable protection）＋ **第九項（2026-09-22）：驗收數字數的是圖／讀圖／敘事／registry／追蹤表**。

## 看起來像缺口但不是（請勿「修正」）

- 人工 runway 觀測寫入後 `financial_runway_manual_required` 仍亮，多半是 100 天鮮度窗，正解是用最新一季財報刷新觀測；`as_of` 填資產負債表日。
- 5 個 cohort 的 `expiry` 仍是 `+72h` 預設值，不要去清：lifecycle 已 `expired`，修它讓 0 筆下游資料變化。

## 本檔自己的 disproof

決定紀錄 §10 的四條照用，外加一條：**Phase 0 的殭屍 grep 在結案六個月後若重新非零，代表退役沒拿乾淨或有人把它加回來**——那時該做的是查是誰、為什麼，不是再跑一次刪除。
