# StockBotv2 — 系統架構

> **這份文件回答一個問題：系統長什麼樣、為什麼這樣切？**
>
> 它描述的是**目前的實現方式**，不是憲法。判別問法（`AGENTS.md` 的分野）：
> **「換掉 Neo4j、把 Engine D 拆成三個 package 之後，這句話還對嗎？」**
> 還對 → 它屬於 `AGENTS.md`（約束行為）；會跟著變 → 它屬於這裡。
>
> 五份文件的分工見 `AGENTS.md`「本檔的角色與另外四份」。
> 完整設計論證與逐檔搬遷判定見 [`refactor/target-architecture.md`](refactor/target-architecture.md)
> 與 [`refactor/current-architecture.md`](refactor/current-architecture.md)；本檔是它們的蒸餾版。

---

## 1. 五條 authority separation 今天由誰實現

**不可變的是權責分離（`AGENTS.md` §憲法），可變的是下面這一欄「今天由誰」。**
「四引擎架構」本身是 CURRENT_ARCHITECTURE，2026-09-03 使用者明示它不是憲法。

| Authority | 擁有什麼真相 | 唯一寫入者 | 可變性 | 今天由誰實現 |
|---|---|---|---|---|
| **A1 結構／證據** | 實體、關係、claim、provenance、逐字引文 | 經人工 admission gate 的 loader | 可重建（extraction 檔是 ground truth） | Engine A（Neo4j）＋`loader/` |
| **A2 財務觀測** | 帶時戳的財務／市場／共識觀測 | ETL（可重建）＋ append-only 人工 ledger | 混合 | Engine C（`engine_c/`） |
| **A3 研究判斷／Alpha** | 「我們相信什麼、憑什麼、什麼會推翻它」 | 研究流程（session 提議 → schema 驗證） | **可重算** | `alpha/`（Phase 1–6 建立） |
| **A4 Portfolio／Risk** | 目前曝險、目標配置、硬上限 | policy config ＋ Google Sheet（外部 authority） | 可重算 | `portfolio/`＋`risk/` |
| **A5 資本決策／問責** | 「當時憑什麼決定、使用者選了什麼、後來對不對」 | 明確的人工動作 | **append-only，Git 救不回** | `library/trades/trade_log.jsonl`（成交事件內嵌收據，`scripts/record_trade.py` 寫；硬擋 `risk/hard_caps.py`）＋同處的 `looked_log.jsonl`（看了沒買，2026-11-03；`record_trade.py looked` 寫）；舊 Decision Store（`decision_lab/`）frozen 2026-09-22，唯讀歷史 |

### 四引擎的「不負責什麼」（這一欄比引擎命名有價值）

| 引擎 | 角色 | 不負責 |
|------|------|--------|
| **Engine A** | 供應鏈、物理／關係瓶頸、claim 與 provenance | Signal queue、部位、價格時序、交易決策 |
| **Engine B** | 外部 Signal discovery／intake 與研究注意力排序 | 提高 evidence tier、自動投資、graph admission bypass |
| **Engine C** | 財務、估值、市場與其他帶時戳 observation | thesis、持股真相、最終部位決策 |
| **Engine D** | Decision & Accountability：Shadow、Coverage、system decision、live choice／fill、lifecycle、outcome | 寫 Engine A、複製 Engine C current truth、取代 Google Sheet、broker routing、**任何部位尺寸** |

---

## 2. 分層與依賴方向

```
External Signal / Source
   │  Engine B — discovery / intake / source tracing
   ▼
Evidence ──────────────────────────────────┐
   │  loader + schema                      │ EvidenceRef 是唯一的跨層
   ▼                                       │ provenance 載體——任何一層都
Knowledge Graph（Engine A / Neo4j）         │ 不得「知道一件事卻說不出
   │  GraphResearchProvider（唯一出口）      │ 誰說的、什麼時候說的」
   ▼                                       │
Alpha Research Core（alpha/）◀─────────────┘◀── Engine C（財務／市場／共識）
   Q1 結構稀缺 → Q2 價值攫取 → Q3 盈餘曝險 → Q4 預期落差 → Q5 催化劑
   ↓ ResearchContext（as_of 凍結、content-addressed）
AlphaSignal — research view only，**不含部位**
   ▼
Portfolio（portfolio/）— view → target exposure ▸ Risk（risk/）— hard limits
   ▼
trade_log（library/trades/）— 成交收據；risk/hard_caps.py — 寫入前的兩道硬擋｜舊 Engine D（decision_lab/）frozen 2026-09-22，唯讀歷史
```

**依賴方向只准 peripheral → core。** `alpha/` 的契約與模型層零外部相依
（`tests/test_layer_separation.py::FORBIDDEN_IN_ALPHA`），唯一允許碰外部世界的是
`alpha/providers/`。`audit/` 是 composition root：它看得到所有層，所有層看不到它。
`briefing/` 是 daily brief 與 **Alpha Investment Read Model**（§6.1）的組裝層，同樣看得到
所有層；Engine D 的 domain 模組不得 import 它（`FORBIDDEN_FOR_ENGINE_D`）。

**沒有對外的寫入入口。** 手機以 Claude Code Remote Control 連本機 session，走的是同一套本機工具與人工 gate；
遠端 graph server 已於 2026-09-25（Phase 2 Step 2.1）退役刪除（核心對它的 import 早在 Phase 3 歸零）。
舊架構逐字封存於 `docs/archive/2026-09-25-remote-access-architecture.md`。

---

## 3. 記憶層（持久知識庫）

- **Neo4j 知識圖譜（Engine A）：** 供應鏈結構、技術關係、來源可追溯的主張。
  Property graph，不是 tree。選型理由見 `AGENTS.md` L1。
- **SQLite / Postgres（Engine C）：** 財務快照、財務核驗五項（舊稱 Watchlist Gate，該層已於 2026-09-02 除役，見 §9；五項本身仍有效）。零安裝預設 SQLite；
  設 `POSTGRES_HOST`／`POSTGRES_DSN` 切 Postgres。SQLite authority 在 ignored
  `library/private/engine_c/`，由 `library/private/runtime_pointer.json` 指向。
  ETL projection 可由 tracked schema 重建；**同庫的 append-only manual observation
  ledger 是 private authority**（該不變式住 `AGENTS.md`）。
  見 [`solutions/tooling-decisions/engine-c-sqlite-dual-backend.md`](solutions/tooling-decisions/engine-c-sqlite-dual-backend.md)。
- **向量 RAG：** 暫用 Neo4j 內建，量大再分。

### Point-in-time：兩種凍結，不可混用

| | `ResearchContext`（A3） | `DecisionContext`（A5；**frozen 2026-09-22**，只剩歷史，新收據住 trade_log） |
|---|---|---|
| 凍結什麼 | 該次研究實際使用的 A1／A2 slice | 該次決策實際使用的全部 context ＋ policy version |
| 可否重算 | **可以**（研究可以重跑） | **不可以**（append-only，舊 decision 永遠引用原 digest） |
| 住哪 | `alpha/contracts.py` | Engine D 的 `context_bundles` |

⚠ 「凍結 Engine A」一律指**凍結該次實際使用的 slice**，不是 snapshot／dump 整張 Neo4j。

### as-of 圖投影（Phase 6）

canonical edge **沒有時間欄位**——唯一時間線索是 `CITES → SourceDoc.published_at`。
投影靠它做：`query/bottleneck.py::project_assertions_as_of` 依「引用的文件在 `as_of`
之前發表過沒有」篩 assertion，**再**交給 `structure_table`（原 `rank_bottlenecks`，跨檔排序已於 2026-09-23 退役）。

⚠ **順序不可顛倒。** 先排序再砍列會留下用未來文件算出的 `substitutability` 與
`evidence`——列是對的、值是偷看來的，那是 lookahead 最難察覺的形式。
未定日一律排除**並計數**。圖上完全沒有日期、或 `as_of` 早於最早證據時，
`Neo4jGraphResearchProvider` 拋 `PointInTimeUnsupported` 而不是回空 list。

### 證據等級（`evidence_class`）：一個 owner、逐來源、讀逐字（2026-10-03 Phase 6 Step 6.4）

邊的等級＝各 origin 能支持的最高（`query/bottleneck.py::classify_evidence`；同級時待判定勝出）；**每個 origin 的判定只在
`query/origin_resolution.py::corroboration`**：先 `resolve_origin` 三態（名冊公司／登記的發布者／解析不到），再問兩件事——
那個來源**自己的**引文有沒有逐字具名主詞（主詞是公司時；名字比對只走 `quote_names_company`，寫法只來自名冊、扣掉兩家共用的）、
發布者的那段是不是轉述句（`config/relay_language.json`，唯一 loader `get_relay_language`；宣告 `origin_linkage=independent`
的文件不套）。`publisher_lifts` 與轉述豁免都是**文件層級**的宣告，所以 `CanonicalEdge.origin_assertions` 逐筆記
`(assertion_id, doc, linkage)`、逐字另查（`query.sub_language.fetch_all_quotes`，與 `fetch_assertions` 同一個唯讀 transaction，
不 join——會灌大 `documents`）。**逐字是必填**：`classify_evidence`／`structure_table`／`_classify_edges` 沒給就丟例外——
靜默當成「沒有引文」會把全部邊降級，而那與「規則真的降了它們」同形（L13）。

消費端全部問 owner（L16）：結構表、走圖／讀圖快照（`query.structure._classify_edges`）、插槽視角（客戶端原文照印、沒具名旁註）、
讀圖 `independent` 引用核對（`verify_citations`：被引用的那段要具名、發布者的不得是轉述）、`scripts/audit_sole_source_independence.py`、
層計數器（`corroboration_withheld` 三種理由、`ec_without_naming_quote` 應恆 0、`evidence_vs_baseline` 對 6.0 凍結鍵）、
RA packet 的「入圖後證據等級會變的邊」（`loader.merge_side_effects.evidence_after_load`：照 loader 的 MERGE 語意在記憶體裡併進當下的圖）、
兩支遷移工具的前後對照。**規則只會讓標籤變保守**；會升級的只有資料更正（名冊寫法、名冊新公司、publishers、SourceDoc origin、
身分合併、補回的引文）。不排序、不打分、不是 gate。

**sub 旗標跟著值走**（2026-10-03 Phase 6 Step 6.5）：`collapse_assertions` 逐屬性取最高 confidence 時記下贏得 sub 值的那一筆
（`CanonicalEdge.sub_assertion_id`），一條邊的 `sub_language_in_quote` 就是那一筆的旗標（`query.sub_language.canonical_sub_language`，
唯一 owner）；沒有 sub 或沒核對是 None。消費端：結構表一格、`query.structure` 五個角度的邊、走圖第 1 型的「需求側 sub≥4 其中引文撐得住 N」、
個股讀取模型「替代難度」的旁註。**只印**：不改任何 sub、不改走圖母體、不進 Q1；**不進 `EdgeView.key()`**，所以不進讀圖的
`result_digest` 與 staleness 快照列——字表升版或補一段引文不會讓讀圖變 stale。

**人工核准的屬性決議走到讀圖**（2026-11-04；brainstorm 2026-10-28 F19）：`collapse_assertions` 逐屬性取最高 confidence 之後，
再套 `library/resolutions/` 的核准決議（`query.bottleneck.approved_resolutions`；壞檔照 schema 驗證 fail closed）。決議怎麼對上衝突、
候選集合換了算不算 stale，唯一 owner 仍是 `loader.edge_resolution` 的 `build_edge_states`＋`build_projection`——這裡只把
EdgeAssertion 列轉成它的輸入形狀再呼叫。`choose_value` 換值（sub 旗標跟著換成給出那個值、confidence 最高的那一筆），其餘三種
action 印「核准決議不給值」；邊帶 `resolved`（屬性 → action），結構表列 `resolved_attributes`、`query.structure` 的格子標「（核准）」。
**不讀邊上的 `r.attributes`**：loader 每次重載都覆寫它，只重投影部分邊的遷移會讓它漂移（10-23 遷移後 9 條；failure log #126）。
as-of 視圖（`project_assertions_as_of`）在列上帶 `projection_as_of`，只套核准日不晚於它的決議（INV-6）。`resolved` 不進
`EdgeView.key()`——值真的變了讀圖才 stale。候選集合已換（stale）或還沒決議（open）的衝突照舊取最高 confidence，投影那邊不給值，
兩邊對這種衝突仍不一致（11-04：0 條）。
**決議失效的範圍**（2026-11-05 R2 F2；使用者選 (b) 逐條隔離）：雜湊相符、`_validate_decision_against_conflict` 卻不過——多半是支持它的
文件走更正走廊重載、`source_ids` 變了而值沒變（[841] 那種拿掉一個引用）。**讀圖側只隔離那一格**（`build_projection(on_invalid="isolate")`）：
值給 None、`resolved` 標 `invalid`，格子印「決議失效、待重核」——不印未驗證的值，也不退回逐文件最高 confidence（那可能是使用者否決過的值）；
別條邊、別一格照套，物化、`alpha structure-reading add`、敘事寫入、`python -m query.structure` 都照跑。**寫圖側照舊整批停**
（`project_graph`／`project_edge_keys` 的預設 `on_invalid="raise"`：入圖當下變 `pending_graph`）。計數與點名在健康審查
「未處置 edge conflict」那一節（紅；判定與讀圖同一個函式 `invalid_resolutions`）。復原只有一條：使用者重核——重出提案、
`python loader/edge_resolution.py approve <提案> --approved-by … --approved-at … --replace-stale`（判讀 gate），重核後那一格自己回來。
入圖預告重建列（`loader.merge_side_effects.rows_after_load`）帶 `source_ids`，否則重宣告持有 supporting assertion 的文件時預告必定失效（R2 F1）。
**as-of 視角有 2／28 份決議永遠套不上**（11-04 實測，R2 F6；即使 as_of＝今天）：它們的候選裡有未定日的 assertion，as-of 投影把它排除、
候選集合就不同——Nabtesco→`tech:rv_reducer` 的 sub（剛好同值 3）、HDS 的 `unknown`（as-of 印 2，現在視角印 None）。沒有洩漏未來
（INV-6 成立），但 as-of 會印出使用者已判「不給值」的值、而且沒有標記。

---

## 4. 管道層（Engine B discovery → 入庫）

```
文件 → library/raw/ → extract.py → loader/validate.py → loader/load_to_neo4j.py → Neo4j
fetchers/{edgar,mops,mfn,rns}.py ↑      engine_c/etl_yfinance.py → SQLite
線索 → source-trace → scripts/prepare_research_action.py（review packet，進 pq2 ra_admission）
     → 使用者明確核准 ID → intake.application 的 apply（filesystem-first + resumable graph write）
     → 本機 session 執行 scripts/commit_pending_intake.py
```

- **抽取與 DB 解耦：** `extract.py` 只輸出 DB 無關 JSON；loader 可替換（L3）。
- **fetchers：** `fetchers/edgar.py`（美股 SEC EDGAR）、`fetchers/mops.py`（台股 MOPS）、`fetchers/mfn.py`（瑞典 MFN，Nasdaq Stockholm／First North）、`fetchers/rns.py`（英國 RNS，經 investegate 鏡像）。四支同構：只從公開來源把指定文件寫到 `library/raw/`，meta 帶 `published_at` 與其依據；**mfn／rns 是互動式入口，不進無人值守**（2026-09-17 Phase 1 Step 1.1；放行是另一次 impact review 的事）。
- **daily harvest：** `crons/harvest_leads.py` 以 X API `since_id`＋EDGAR watch 抓
  metadata → triage PASS → routine 依 priority 自動 pq1 → prepared RA 才進 pq2。
- **入圖包把關（2026-11-03，盲點修法第 20 條；使用者 11-02「我很相信你的建議，你該怎麼替我把關?」）：** 四層。
  ①apply 入口的程式檢查（`scripts/apply_ra_admission.py` 四道、L8、逐字，既有）。
  ②每包第一行只寫要你判斷的一句、沒有判斷成分的標「純機械」：寫在建議上（`engine_b.todo recommend --judgment／--mechanical`，
  入圖包必填其一、其他類型不收；`prepare --supersedes` 的自動 drop 建議標純機械），`todo.judgment_text` 是短版 ③、心跳段 3、
  `todo list` 共用的那一句（L16），沒寫印「沒寫（未宣告一律當要你判斷）」。
  ③抽樣（`engine_b/admission_audit.py`）：每個 `ra_admission` 編號抽不抽中由編號當種子決定（可重現、挑不了）——**每 10 包抽 1；
  上個月「事後抓到包內缺陷 K>0 而偏離 M=0」這個月每 5 包抽 1**（加密時集合只變大、不換人）；2026-11-03 起鑄的包才在母體。
  抽中的包交乾淨 context 的唯讀 reviewer 從頭核（AGENTS 研究側唯一的常規 opt-in；流程住 `skills/research-drain`「入圖包抽查」），
  互動 session `admission_audit record` 進 `docs/feedback/admission-audit.jsonl`（tracked、append-only、形狀封閉；同一包抽查只一列，
  事後發現的缺陷任何入圖包都收；`record` 的抽查只收抽中的包）。抽中待核是 ⑤「入圖包抽中待核」，使用者已 drop 的不必核。
  ④計數器：短版 ④ 每天一行「入圖包 N 月：照建議｜偏離｜沒寫建議｜事後抓到包內缺陷｜每 X 包抽 1、抽中待核」——照建議與偏離讀 pool
  既有的 `recommendation.verb` 與 `resolution`（零 schema 變更、全部入圖包），缺陷數讀抽查帳。
  **抽中與否、核出什麼都不改 gate**：入圖仍是人工 `go`，reviewer 不寫任何東西。
- **2026-09-16 定案、尚未交付（規格，不是現況；ROADMAP Phase 3／6）：** X 帳號登記表（封閉清單，tier
  `probation`／`measured`／`trusted`，只影響 pq1 優先序）＋每則貼文自動蓋章（貼文時間＋當日收盤價＋具名實體）
  ＋每週計分表五欄、materialize 進 APP（D5）；MOPS 重訊 watcher 與台股每月營收 datum；parked lead 超過 60 天
  自動 `expired` 並計數、不刪（D15，INV-2）。推文永遠是 tier-4 lead，lead-intake 不變。
- **題材掃描（原每週審查）：** 2026-09-24 起（Phase 1 Step 1.9）是互動 skill `skills/theme-scan`，只做 topic discovery；
  原 weekly 的健康審查／thesis 唯讀提醒／投組風險快照由 Windows daily 接手（⑭、心跳段 2、④）。舊 prompt 逐字封存於
  `docs/archive/2026-09-24-weekly-scan-prompt-v1.2.md`。
- **本機音訊追源：** `scripts/transcribe_audio.py`（`faster-whisper`），模型與逐字稿
  只存 ignored `library/private/`。ASR 只提供 timestamp locator。
- **遠端存取：** 手機以 Claude Code Remote Control 連本機 session；沒有對外的寫入入口（2026-09-25 移除遠端 graph server）。
  Cloudflare Tunnel 只剩 APP 一條（`deploy/cloudflare/README.md`）。
- **各類來源的抽取 instruction：** [`extraction-instructions.md`](extraction-instructions.md)。

> Research Action 的 domain（prepare／apply／publish）住 `intake/`；本機協定見 `prompts/intake_protocol.md`。

### 4.1 Daily 三層與心跳規格（2026-09-16 使用者定案 D12；ROADMAP Phase 2 交付前這裡是規格，不是現況）

> **落地前的現況：** Daily 仍是上面那條「harvest → triage → pq1 drain → brief」的單一 Codex 排程。
> 查證：`python -c "import json;print(json.load(open('config/daily_routine.json'))['pq1']['drain_limit_per_run'])"`
> 印出 > 0 就是還沒落地；落地後應為 0。
>
> **2026-09-17（Phase 2 Step 2.1／2.2）：三層已落地，上面那條「落地前的現況」自此不再是現況。**
> ①心跳＝`crons/heartbeat.py`（零 LLM、零網路、固定五段、失敗只降級不消失），無人值守進入點是
> `crons/heartbeat_task.py`，由**獨立的 Windows 工作排程 `StockBotv2-Heartbeat`（每日 07:00）**觸發
> ——**刻意不經 Codex**，這樣「LLM 失敗心跳照發」是結構上成立而不是靠運氣。
> ②研究層移出：`drain_limit_per_run` 已為 **0**，`.codex/rules` 由 20 條收緊為 **15** 條
> （移除 `fetchers\edgar.py`／`fetchers\mops.py`／`engine_b.cli drain`／
> `prepare_research_action.py --action-file`／`engine_b.todo work` 五條研究層專用 entry）。
> ③分類層仍在 Codex 排程（05:30）。
> ⚠ **驗收尚未完成**：ROADMAP Phase 2 要「連續 3 天心跳零 LLM 成功發出」，手動觸發成功不算數（L13-1）。
> 查證：`schtasks /Query /TN StockBotv2-Heartbeat /FO LIST /V`、
> `python -c "import json;print(json.load(open('config/daily_routine.json'))['pq1']['drain_limit_per_run'])"`。

> **2026-09-24（Phase 1 Step 1.2a；A1、C1、C4、C6）：無人值守收斂成一個 Windows daily。**
> Windows 工作 `StockBotv2-Daily`（時間只住 `config/daily_routine.json` 的 `schedule`，由 `scripts/register_daily_task.py`
> 導出、`crons/daily_task.py` 每次開跑比對）跑一份**程式寫死的封閉步驟清單** `DAILY_STEPS`：抓資料、機械段、materialize、
> 健康審查、invariants、備份（2026-10-06 起含 Drive 異地與還原驗證 ⑯b）、心跳、發送。它取代 Codex daily automation、`StockBotv2-Heartbeat` 與 `StockBotv2-FxSync`
> （舊兩個工作與舊入口 `crons/heartbeat_task.py` 於 2026-09-25 Step 1.2b 刪除；上面 09-17 那段的查證命令已查不到東西）。
> **daily 的目標：心跳不靠 LLM；其他步驟可以用 LLM，但 LLM 只產出提議，由程式驗證後寫入**（C4）。分類（triage）與語意預篩
> 是 daily 裡的兩步，一律 `claude -p` 零工具、只回 JSON、每次檢查 init 能力欄位（Step 1.3、1.4 接上；在那之前 `llm.executor=none`）。
> **2026-10-04（Phase 7 Step 7.0f，使用者 Q5）多一步外部雷達**——唯一多開一個工具（`WebSearch`）的 LLM 步驟，其餘同一套
> （白名單、能力檢查期望 {StructuredOutput, WebSearch}、權限被拒判失敗）；只產出 secondary lead 的提議，由 `engine_b/radar.py` 驗證後寫。
> 失敗長相與改時間的唯一做法見 OPERATIONS「Daily」節。查證：`schtasks /Query /TN StockBotv2-Daily /FO LIST /V`、
> `python crons/daily_task.py --dry-run`。
> **2026-12-10（Phase 9C Step 9C.5 讀②修正；使用者「改吧 還是daily也提早一點 這樣我早上才能看到」、選「07:30 前」）短版跟著 drain 走**：
> daily 05:30 → 05:10；排程 drain 的觸發由最後一步 ⑳ 搬到收工標記之後的 ⑰b（之後的步驟都不寫共用 state，drain 約早 10 分開工），
> prompt 帶收工時刻 `drain.wrap_up_local`（只告知、不殺行程）。寄送拆成三個叫法進同一支 `crons/brief_send.py::send`——daily ⑲、
> drain 收尾（`after_drain`）、照寄工作（`deadline`）——以 `brief_send_<日期>.json` O_EXCL 建檔保證一天一則；**快照只由寄出去的那一份寫**
> （明天的較昨變動比的是使用者收到的那一則）；照寄先寄了，drain 收尾只重組＋重物化 APP 每日頁。寄的動作仍只走
> `scripts/publish_daily_brief.py`。短版頂端那一行改講**今天**這一輪 drain（原本 ④、講昨天）。照寄工作錯過不補
> （`StartWhenAvailable=false`：補跑會搶到一天一次、寄出半份）；沒寄出去由開 session 的 `crons/routine_hint.py` 說。

Daily 的模型呼叫由 `crons/daily_executor.py` 依 `llm.executor` 選擇。任務格式共用 `crons/llm_step.py` 的
`TASK_SCHEMAS`。Claude 在每次啟動檢查 init。Codex 經 `crons/codex_step.py` 檢查登入、工作目錄及回合事件，
使用原生唯讀 profile、停用本機工具，傳輸 schema 的選填欄位補 nullable，還原後再驗原格式。
僅雷達與輪詢可用網頁搜尋，逐次從 CLI 結構化結果收集查詢、標題及網址。能力不符整步拒收，不自動換供應商。
驗證與限制見 OPERATIONS「Daily 的 Codex CLI 與回復」。

| 層 | 誰跑 | LLM | 做什麼 |
|---|---|---|---|
| **心跳** | Windows daily 的 ⑱（純 Python，從 state 檔與 daily 執行紀錄組出），⑲ 推到既有 Discord publisher；2026-12-10 起排程 drain 觸發的日子 ⑲ 不寄、由 drain 收尾重組再寄，最晚照寄時刻（`StockBotv2-BriefDeadline`）照寄——`crons/brief_send.py`，一天一則 | 零 | 固定五段，每段可以只有一行 |
| **分類／語意預篩** | Windows daily 的兩步：CLI 零工具提議、程式驗證後寫入（Step 1.3／1.4 接上） | 每日硬上限（由 CLI 截斷，不靠 prompt） | 失敗不阻斷；印「未 triage N」與分類層本輪結果 |
| **外部雷達**（2026-10-04 Phase 7 Step 7.0f） | Windows daily 的 ①b–①e（harvest 之後、triage 批次之前）：①c CLI 只開網頁搜尋，①e `engine_b/radar.py` 驗證後寫 | 每日上限 `radar.max_items`（程式截，不靠 prompt）；`radar.enabled`／`llm.executor=none` 都能關 | 網址必須出自**同一次執行**的搜尋結果（程式從 stream 收 `tool_use_result` 的連結，不信 LLM 自報）；正規化後與 lead registry 去重（已登記的不碰）；寫成 `web_radar:<主題>`、`source_class=secondary`；**不喚醒語意 watch**（T0 只認一手）；triage 批次裡排在所有非雷達 lead 之前（2026-12-10 改；原排最後，暴量日短版 ② 全是「還沒分類」——每天最多 `max_items`＋`max_market_items` 則，擠不掉 harvest 的批次）；心跳段 3 每天一行、收據 `radar_<日期>.json`（2026-12-12 Phase 9D Step 9D.6 起每個搜尋字記語言——`engine_b.radar.query_language` 機械判：假名＝日文、諺文＝韓文、漢字＝中文；短版 ② 小字與心跳同一句「搜尋字中文 n、日文 j／共 N 個」；法說四題各另加中文、日文一次、輪替層帶中文層名 `name_zh` 而至少三分之一用中文搜，搜尋上限 44、時限 22 分）。**它不是 last30days**：ROADMAP 硬約束 8 擋的是「輸出沒有 provenance 契約」的東西進無人值守管線——雷達的契約是每一則都指得回這一次搜尋結果裡的網址，指不回就拒收。八週試驗與停止條件見 ROADMAP Phase 7 |
| **找帳號**（2026-12-12 Phase 9D Step 9D.4） | 互動 session 的 `python -m engine_b.source_scout backfill｜gap｜trail｜nominate`；Windows daily ①a `weekly`（harvest 之後、雷達之前；`writes=True`——別的 writer 持鎖整步跳過，花費帳只在單一 writer 下上限才成立） | **零 LLM**；付費 X API，上限住 `crons/harvest_config.json` 的 `x_scout`（一次性 10、每月 15 美元，稽核編號 [1045]） | 送前算最壞花費、該桶已花＋最壞超過上限就不送、記 `budget_exhausted`；出錯照最壞記帳；`enabled=false` 或單價沒用電表核過時每週那一步只印原因。只寫 `library/private/source_scout/`（derived，不是 authority）。**哪條路記哪一桶（2026-12-13 使用者改）**：一次性＝倒著找回推、順藤摸瓜；每月＝每週影子試用、從缺口找（每一列寫入時記下自己的桶，不回頭搬舊帳）。**每週那一步只抓影子帳號**——原本順便用機械搜尋字倒著找新證實的事件，第一輪已知那種字搜不到東西，拿掉了；倒著找只留手動的 `--plan`。**影子試用帳號的貼文不進 lead registry、不叫醒等待、不進 triage**——只給發現地圖的 `shadow` 區讀。查詢字機械產生（層名去括號＋括號裡的短寫法、中文標籤、名冊公司寫法最多 3 個），互動 session 可以給一份清單換成讀過那件事才寫得出的字（`--plan`；機械的那一串照記在帳上），兩種都在送前擋信箱樣式與設定的禁字。X API 是預付餘額、和每日抓取扣同一筆：兩桶上限只管找帳號花了多少，帳戶還剩多少看 `meter`（唯讀、不記帳）；憑證讀不到就不佔位、不送。一手發布日與發現地圖同一支（含入圖包文件清單同一天才用）。提名單沒有分數、照帳號字母序，沒判讀的不計數 |
| **T2 輪詢**（2026-10-06 使用者指示） | Windows daily 的 ⑩d–⑩g（⑩ sync 與預篩之後）：⑩d `engine_b/watch_poll.py` 挑到期該查的等待（與互動 `event_watch sweep` 同一份挑法），⑩e CLI 與雷達共用搜尋限制，**每條等待一次呼叫**、每次一個收集器（逐次紀錄 `search_calls`），⑩g 驗證後寫 | 每日上限 `config/event_watch.json` 的 `sweep_budget_per_run`（20）；`poll_hits_per_watch`（每條每輪 3 則）；調 0 或 `llm.executor=none` 都能關 | 歸屬只認負責那條的那一次呼叫：回答出自那次 session、回報的查詢詞至少一個是那次真的送出的（否則那條不算查過）、網址是那次拿到的；**只記 `poll.last_checked`、只把命中掛在 `poll.hits`——不改 watch 狀態、不叫醒、不寫 lead**；判定只在互動（`watch_poll queue` → `judge`；觸及＝叫醒那條等待，之後照喚醒目標走既有的路）。心跳段 3 每天一行（本輪做了什麼＋命中待檢）、收據 `watch_poll_<日期>.json`；命中兩週沒判，QueueLiveness 亮紅 |
| **每日摘要**（2026-10-07 使用者指示：「心跳太雜」「心跳沒有不能跑 LLM，必要就跑」） | Windows daily 的 ⑪b–⑪e：⑪b `engine_b/digest.py prepare` 只送近 26 小時**外部來源**的 lead（我們自己登記的研究題只計數）與雷達收據，⑪c CLI **零工具**（與分類同一組 argv）寫兩段 TL;DR，⑪e 驗證後只寫 `library/private/heartbeat/digest_<日期>.json` | `max_llm_calls.digest` 1；調 0 或 `llm.executor=none` 都能關 | 每一句的 `lead_ids` 只能是這一批裡的 id（指不回去整句丟、照數，L18）；每句 ≤160 字、每段上限 leads 4／events 3；**只摘要不判定、不寫任何 authority**。外部雷達同日多一個**市場層**（`radar.market_topics` 四題、各一次搜尋；收據每列 `scope`＝market／theme／watch）回答「AI capex 整個市場這週發生什麼」（使用者：「不能見樹不見林」）。⑱ 心跳以同一份快照組 **Discord 短版**（`crons/daily_brief.py`：lead 抓了什麼／市場大事／待你決定／狀態與健康度——每天印候選各格、watch 今日、反證、無到期的等待、新點名／下一次研究），⑱b 照抄進 APP「每日」頁（kind `daily`），⑲ 只送短版；完整五段照樣落檔給互動 session。2026-12-11 Phase 9E Step 9E.6 起 ⑪f–⑪i 接在後面：**線索分流的影子**——每則待查線索提議一次停放／值得追（`engine_b/lead_split.py`；零工具；影響對照照抄 ⑪b 的 `impact_<日期>.json`），程式驗證後**只追加** `library/private/lead_split/` 的影子帳、不寫任何線索；研究那一輪不讀它（終局要獨立），放不放手在 9E.9 看並排報表（OPERATIONS 9E.6 那一節、CONCEPTS「線索分流的影子」；整理進本節是 9E.11 的事） |
| **研究** | 互動 session 手動 research-drain；2026-12-06 起另有**排程 drain**（B 試跑，使用者同意）：daily ⑰b 只做 `schtasks /Run` 叫醒第二個 Windows 工作 `StockBotv2-Drain`（`crons/scheduled_drain.py`，沒有時間觸發），研究在那個工作自己的行程裡跑 | 有（`drain.executor` 選原生 CLI，兩者直接跑 `skills/research-drain/SKILL.md`。Codex 模型與 effort 沿用 `crons/codex_step.py`，時限、試跑期住 `config/daily_routine.json`） | daily 的 `drain_limit_per_run` 照舊是 0——**daily 本身不做研究**。拆成第二個工作是為了讓研究的失敗與逾時碰不到心跳；寫入身分 `scheduled_drain` 和互動視窗分開、權限不寬於互動視窗、先過 writer_guard 才叫模型；守門做完才可有限度做深，不過任何 gate。取代 12-04 的 A 試跑（互動 session 裡的排程，行程一結束就無聲消失）。流程住 OPERATIONS「排程 drain」 |

> **2026-10-22（使用者「要確保以後的東西都不會被計數漏掉」）待做清單**：短版 ⑤ 與段 3 開頭共用 `engine_b/todo_ledger.py`
> 的待做格（心跳算一次、計數進快照 `todo.*`；格數查證 `python -c "from engine_b.todo_ledger import LEDGER; print(len(LEDGER))"`）。計數一律呼叫既有的唯一判定（佇列段、分類缺口、影響對照、到期計數…），新增的
> 只有「接不上的等待」三種與「騎舊讀圖」（2026-10-29 起騎舊讀圖與「新邊沒讀」都由候選板 `derive_row` 算，⑤ 讀整板清單的
> `kind=rides／new_edges`——候選板是唯一 owner；2026-10-30 起的已回落 `kind=pulled_back`、11-01 起的重開達成／沒寫重開 `kind=reopen_met／no_reopen`
> 2026-11-03 隨等回落退役（盲點修法第 18＋16 條）；新邊沒讀＝正文最後一次改動後公司有新邊、敘事沒讀過那條邊的任何一份來源，
> 「讀過」比文件 id、直接引的網址與邊的逐字在不在敘事引的 raw 檔裡，assertion 與逐字由 `query/company_assertions.py` 唯讀取出；
> **判讀變了／家數變了**（2026-11-03，ROADMAP「敘事 stale 計數器」②④）＝正文最後一次改動時（`body_version`）騎的那份讀圖，與這一格
> 現行的讀圖相比 kind 不同／快照供給側公司數不同——`alpha.candidates.body_behind_readings` 一個函式，候選列 `rewrite_reading_changes`、
> 整板 `kind=reading_kind／supply_count`、寫入端 ⑫（`alpha/providers/briefs.py::body_behind_problems`：正文一字不改卻跨過這兩種改變的
> 換騎拒收）共用；比讀圖紀錄的結構、不解析正文「N 家」；讀圖紀錄讀不到＝板上 `reading_change_check` 宣告沒算）。
> **裁決點過了**（2026-11-10，failure log #150）`kind=checkpoint`＝何時格寫的日子過了、點名的 SEC 定期報告交了、佔位字指的那件事過了
> （`alpha/narrative/checkpoints.py`；板上 `checkpoint_check` 宣告申報與佔位字兩半核了沒有）。**組變了**（2026-12-03，failure log #164
> 第 3 次）`kind=cohort`＝已定價那段文字寫下之後，組帳換版讓這一家加入或離開某一組——只比組帳（`alpha.theme_cohort.membership_change`：
> 比 company_id；組帳那一版以寫進 ledger 的時刻與生效日為準），不讀正文；「寫下那一刻」與何時格同一支 `slot_text_since`（照抄的換版不重算）；
> 組帳讀不到＝板上 `cohort_check` 宣告沒算。寫的當下就寫錯（組帳前後一樣）它抓不到。
> **做深本週還沒開**（2026-12-04，使用者「改，每週 2 檔」）＝本週（排程時區週一起）登記的 `directed:deep_dive` lead 不到
> `DEEP_DIVES_PER_WEEK`（使用者點的一起算）——數的是開了沒；開了的那一則在「待查線索」（9E.1 前叫「待深挖 lead」）做到故事頁、照蒐證等級停放。
> **涵蓋登記表 `COVERAGE`**：lead、佇列段、watch、到期類型、pq2 派工、假說、thesis、
> 候選組、讀圖狀態的每一個值都登記去處（⑤ 的格，或 ③／等事件／機械段／終局／研究題庫／Phase plan），測試從各字彙 SSOT 列舉
> 比對——新狀態沒登記就紅。SessionStart 提示的「研究面」那一句與 ⑤ 第一行「下一步貼」是同一個函式（`next_prompt`）。
> **2026-12-10 晚（Phase 9E Step 9E.1；修訂 A14／A15「研究的一輪有終點」）** 每一格多標 `owner`（round 一輪必須做到終局／deep 做深那一邊、
> 使用者點名或守門後有限度啟動／passive 舊尺、換版時跟著降），「進展格」退役；「下一步貼」改由**一輪的收尾紀錄**（排程寫在 `drain_run_<日期>.json`、
> 互動輪由 `python -m engine_b.todo_ledger close-round` 寫 `round_close_<日期>.json`）＋當場的現值導出，流進新東西不再叫人，
> 只有三種警報叫人；⑤ 逐格只列這一輪剩下的與警報那一格（`prompt_focus`）。怎麼讀住 OPERATIONS「一輪的收尾紀錄與『下一步貼』那一句」。
> **2026-11-30（使用者看亞泰個股頁：「going concern 這一格為什麼還沒做」→「好 這邊補掉吧」）** 涵蓋表多兩個字彙：會死嗎第四盞的
> 讀取狀態（`alpha.candidates.GOING_CONCERN_STATES`，照燈的缺席種類抄——燈的唯一判定仍是 `alpha.wipeout.going_concern_flag`；
> 候選列加法欄 `going_concern`）與一檔對主題等權組的關係（`alpha.providers.theme_cohorts.COHORT_STATES`：組員／被某一組現行版的
> `excluded` 以 `company_ids` 點名／都不是）。可開與已持有裡 going concern 還沒讀或判讀打架的進 ⑤「會計師意見還沒讀」
> （`todo.going_concern`；燈整份沒讀到另印、不算），兩者都不是的進 ⑤「不在任何主題組」（`todo.no_cohort`，心跳多讀一個主題組帳）。
> 提案已交、還在 pq2 的檔扣掉、註記點名（「等你核准 [n]」讀 `engine_c.pending_observations.pending_field_tickers`；「等主題組 [n]」
> 讀 `alpha.closure.pending_cohort_members`，與「邊緣卻沒敘事」同一支）——等你決定的不算 session 的待做。
> 兩格都不是進展格；候選板或持股讀不到、舊板、主題組帳有壞行＝未讀到，不是 0。清法住 `skills/research-drain/SKILL.md`
> 「段『會計師意見』」「段『主題組』」（寫入仍各走 pq2：`engine_c_observation`、`add-theme-cohort`）。查證：
> `python -m pytest tests/test_todo_going_concern_cohort.py`；現況讀短版 ⑤ 那兩格。

> **2026-09-24（Phase 1 Step 1.8）心跳改版**：五段不增不減。段 2 第一行是**較昨變動**——⑱ 帶 `--write-snapshot` 寫
> `library/private/heartbeat/snapshots/<日期>.json`（鍵是封閉清單 `crons/heartbeat.SNAPSHOT_KEYS`、留 14 天；derived、只給 diff，
> **不是** current-state authority），只印變了的鍵。段 1 加備份／健康審查（⑭ capture）／invariants（⑮ capture）；段 2 的 watch 行改讀
> registry（今日醒／今日到期／已觸發未消化／語意標旗／未檢），加**新點名雷達**（今天第一次被點名、registry 沒有的名字，依首次點名
> 時間排、不依次數）與讀圖重讀理由；段 3 加預篩本輪結果、LLM 額度（警告行不是 allowed 才印；**用量每天一行、兩個窗**——2026-11-01
> ROADMAP「週額度常駐計數器」：`crons.heartbeat.quota_usage` 讀執行紀錄最後一次呼叫的 `rate_limit.windows`，短版 ④ 同一行、
> 摘要行週用量 ≥ `QUOTA_FLAG_THRESHOLD` 加旗、`python -m crons.llm_quota` 讀同一個數；只印不擋）、「等你提供的文件 N 份」（2026-10-06；pq2 `source_trace_review` 未結案數，拿不到的來源要開口、不 park）、**pq2 逐筆**（go／不含字串取自
> `todo.GO_AUTHORIZATION`，超過 10 筆印前 10）、到期行（今日／累計，累計照 `EXPIRY_RESOLUTION_KINDS` 逐格）、**距上次掃題材 N 天**
> （每天印；≥ `theme_scan.nudge_after_days` 時粗體並移到訊息第一行）；段 4 加 NAV（bucket 分布、最大單筆；producer 是
> `materialize --positions` 的 `nav_exposure`）；段 5 **每天印** tier 分布＋較昨，完整表在 APP（`--weekly` 拿掉）。
> ⑱ 另寫 Discord 摘要行 `heartbeat_<日期>.summary.txt`（`Daily <日期>｜球在你 N`＋紅旗），⑲ 帶進 `publish --summary`。
> **2026-10-06**：段 1 備份行三格各自會亮（超過 7 天／Drive 不是 `uploaded`／**這一份**沒驗還原；判定只有 `_backup_problems`
> 一份，摘要行共用），舊 renderer `briefing/render.py` 刪除；段 3 加「T2 輪詢」行——兩問分開答：今天 daily ⑩d–⑩g 做了什麼
> （執行紀錄的 ⑩g summary）、等待登記的狀態（命中待檢／可輪詢／該查／最後一次；計數與 `sweep` 同一份篩選 `event_watch.t2_status`；
> 超過 `min_recheck_days` 沒人輪詢就亮並進摘要行），快照鍵加 `t2.due`、`t2.hits_pending`。佇列段 7 由「可輪詢的 watch」
> （恆為可輪詢總數、從沒印出來）改成「T2 命中待檢」（`poll_hits_pending`；「待檢」的定義只住 `event_watch.pending_hits`）。

心跳固定五段：
1. **資料新鮮**：每個 harvest 來源 ok／fail、行情最新交易日、APP 今天是否 materialize、**台股月營收最新月份與落後幾個月**（2026-09-17 Phase 6：月營收**刻意不進無人值守**——歷史頁按年月永久可查、漏抓補得回來（L10），與「只有前一營業日、漏一天永久漏」的重訊性質相反。所以它不需要排程，需要的是**該補的時候自己說話**；`lag` 相對**法定公告期限**（次月 10 日）算，不是相對今天，否則每個月前 10 天都會誤報落後）。
   X 花費那一行下面接**找帳號一行**（2026-12-12 Phase 9D Step 9D.4；`engine_b.source_scout.heartbeat_line`，零網路）：兩桶已花／上限、影子試用幾個帳號、
   上次每週那一步；任一桶最近一次被上限擋下就印「⚠ 已達上限、停下等你」（只看現在還記這一桶的路——一條路改記別桶後留在舊桶的那一列不再亮，否則恆亮）。
   **判成「是」的去向**（2026-12-13／14）：從缺口找與順藤摸瓜判成「是」的貼文，每一則都要記去向（登記成線索／庫裡已有／不追，
   各帶依據；`landings.jsonl` 只追加）——判讀是 producer，去向是它的 consumer（INV-4）。還沒有去向的則數**不在這一行**：它是待做清單的一格
   （`todo.scout_landing`，歸一輪；`engine_b.todo_ledger` 讀 `source_scout.unlanded`），研究的一輪清——排程的與互動的都清。
   換來的收緊（L15）：寫入身分不是互動 session 時，找帳號付費的三條路與改判讀由 `source_scout` 自己拒絕（只有 daily ①a 的每週那一步照送）。
   登記成線索走 pq1（來源 `directed:scout_gap`），不鑄 pq2 編號。
2. **變了什麼**：門檻跨越、反證觸發、催化劑到期、現價過目標價（提醒不是動作）、**結構讀圖 staleness**（2026-09-17 Q5：N 份現行／該重讀 M，含哪個節點、哪個角度變了；§6.14）。
3. **佇列**：新 lead N、待 triage N、pq1 可做 N、pq2 卡在你 N、expired N。
4. **部位**：alpha 占淨值、全歸零少幾 %、追蹤表三個 power-law 統計量、**歸零旗標帳**（2026-09-18 D2：每檔四盞，**盞數與有紅燈的檔數分開算**——「一檔亮四盞」與「四檔各亮一盞」是兩件事；⚠ **灰＝沒量到，不是綠**，`alpha/wipeout.py` 是判色的唯一權威，心跳與 APP 都只照抄。「alpha 全歸零少幾 %」直接取 `beta` artifact 的 `risk.snapshot.alpha_total_weight`，**不另算一份**，也不得與同段「占已投入非現金」混用——分母不同）、幾檔共用同一需求錨、**兩個宇宙各自的賭注帳**（2026-09-17 Q2／Q1：有賭注／刻意不主張／**欠一個答案**，護城河籃子與量的候選**分開計數**——兩個宇宙問的是不同問題，合起來的數字沒有意義）。
5. **誰在指路**（2026-12-12 Phase 9D Step 9D.3 起；原「帳號計分表」，9A.3 退役、9D.3 模組拆掉）：文件請求計分＋**發現地圖一行**
（`engine_b.discovery_map.line`：幾人、指過幾層、其中圖上沒有幾層、開獎五值各幾則）照抄 `state/discovery_map.json`——**心跳不自己算**
（地圖要讀線索、追源、入圖、等待與缺層全帳，約 40 秒；心跳只讀 artifact）。同一行接**兩個到期提醒**（INV-2；日期與門檻住
`config/daily_routine.json` 的 `discovery_map`，`engine_b.routine_config.load_discovery_map` 驗、壞了 fail closed）：滿兩個月看要不要另開主張帳；
站隊與溫度計——任一領域（「未分組」不算）被證實的線索滿 `stance_min_confirmed` 則、或到 `stance_review_on`，先到的那個。使用者答了在 `answered`
填日期就不再印（否則恆亮，L14-4）。artifact 讀不到照樣印提醒並說讀不到；設定讀不到就說設定讀不到。更新跑 `python -m webapp materialize --discovery-map`（daily ⑬ 帶這個旗標）。
這一段以前是舊帳號計分表（2026-09-17 Phase 3 起，以點名後 30／90 天股價超額給帳號分 tier；每天印 tier 分布＋較昨）。它 2026-12-06 Phase 9A 退役、
12-12 Phase 9D 連模組拆掉。為什麼：股價超額「測不到誰懂技術岔路與產業轉折」（`docs/reports/2026-12-06-phase7-period1-closeout.md` 第 4 條），
來源可信度改量「依領域之一手證實命中率與早於一手天數」（AGENTS「量測」）。舊規格（基準、偏差、組別比對）逐字在 git 歷史；**留下來的形狀只有兩條**：
心跳零網路、只讀 artifact 不自己算；量測起始日與樣本數必印，讓「還沒量」看得見——發現地圖照這兩條做。
   ⚠ **兩個基準必須都印**：2026-09-17 第一次量測，同一個帳號對 QQQ 是 −2.03%、對 SOXX 是 +3.06%——**相反符號**。只印一個會得到相反的結論，而兩個結論都是錯的。
   ⚠ 第 1 段另加**本月 X 花費／上限**與預算停抓列（`budget_exhausted` 刻意不是 `fetch_failed`：它是保護生效不是故障，塞進失敗會讓健康段恆亮，而恆亮等於零鑑別力）。

硬規則：LLM 失敗心跳照發；「未 triage N」必印（L13：沒發生與沒看到不得同形）；writer lock 照留（harvest 仍寫共用檔）；
不需要 agent 當 orchestrator 時，Codex sandbox 的 fixed entry 與 `tests/test_codex_daily_permissions.py` 要同一
change 對齊（sandbox impact review 五步，見 OPERATIONS）。

---

### 單一正式寫入者與工作樹隔離（2026-12-16）

`engine_b.writer_lock` 在固定 sidecar 上以 OS 互斥包住讀取、核對、替換與釋放。長工用獨立代次、到期時間及隨機持有憑據，鎖內只存摘要。角色只決定工具範圍。同一對話的多次 CLI 可用本機 handle 接續，Daily 與 Drain 各自傳遞一次性的子程序借用憑據。到期或損毀須人工核實後復原，詳見 [操作手冊](OPERATIONS.md#writer-lock同機單一正式寫入者2026-12-16-修訂)。

`engine_b.registry_io` 給四份 registry 的原始載入物件附上代次、實體路徑與內容摘要。提交時在同一互斥區重驗後 replace，不在 JSON 建第二套版本帳。研究帳經 `append_ledger` 逐次驗持有權。入圖與財務入口另有工具層檢查，並未提供跨 DB 交易或 Git 的互斥。所有人工 gate 與 append-only 約束不變。背景 APP 刷新仍只處理派生物。

## 5. Skill 層（Claude Code / Codex 共用操作介面）

權威內容在 `skills/<name>/SKILL.md`；`.agents/skills/`（Codex）與 `.claude/skills/`
（Claude Code）是**生成的薄轉接層**，不直接手改。

研究品質由兩端的 [Drain](../skills/research-drain/SKILL.md) 每輪依[例行回看](../skills/research-eval/routine.md)接手。
`engine_b.research_review` 從研究日誌、原缺陷表、排程收據與研究設定重建待核項，完整心跳和短版只報狀態。
日誌記曾核實的經驗和查核結果，缺陷表維持同一問題的案例次數與開發門檻，獨立盲測由互動輪承接。
這些紀錄不參與研究排序、候選判斷、正式研究結帳或任何授權。查證見 [OPERATIONS](OPERATIONS.md#研究回看)。

**這裡不重抄 skill 清單**——每個 `SKILL.md` 的 `description` frontmatter 就是權威，
兩端 harness 自動載入。曾經在此維護一張表，新增 `luna-reviewer` 後沒同步，表上長期
少一個（2026-08-19 發現）。**清單會腐壞，判準不會**。

---

## 6. Alpha Research Core（`alpha/`）

五個投資問題，取代舊的五軸 Confidence（不並存；舊軸→新 score 的轉換器 2026-12-12 Phase 9D.7 退役，舊軸字彙只剩 `shared/assessment_axes.py` 給讀歷史的人認）：

| Score | 問句 | 主要輸入 |
|---|---|---|
| Q1 結構稀缺 | 這個位置有多難繞過？ | Engine A 的 `substitutability`／`sole_source`／qualification |
| Q2 價值攫取 | 卡住了，錢收得到嗎？ | 客戶端資本承諾、毛利、議價 |
| Q3 盈餘曝險 | 這塊業務對 EPS／FCF 多重要？ | `segment_revenue_share`（Engine C 人工 ledger） |
| Q4 預期落差 | 市場是不是已經 price in 了？ | forward EPS 修正 vs 股價變動（`engine_c/estimates.py`） |
| Q5 催化劑 | 什麼時候會被重新定價？ | catalyst watch、財報／認證里程碑 |

**`source_reliability` 不是第六個維度，是套在所有維度上的上限**
（`alpha/evidence_quality.py`）：「你憑什麼相信前面那些答案」不是投資問題。

**結構表：** 結構事實的唯一權威是 `query/bottleneck.py::structure_table()`（2026-09-23 Phase 0 Step 0b.3 起；
前身 `rank_bottlenecks()` 已退役、名稱不留 alias）。它只做稽核——逐邊 rows（證據等級、sub、sole_source、qualification、
自報／外部印證、走不走得到錨）、`anchor_gaps`、INV-3 的 filtered reasons——**不排序、不設門檻、不給首選**（G1）。
alpha 不得自建第二套結構評分；「下一個研究誰」由圖報洞與 lead 驅動，不由分數。

> ⚠ **2026-09-16 轉向（D0–D15）→ 2026-09-22 圖是中心（G1–G12）：** 目標是邊緣小公司的 power-law 倍率。
> 對本節的後果：①排序不再是任何佇列或頁面的輸入（Phase 0 已落地，硬約束 4）；②候選門檻改為覆蓋厚薄（Phase 3 候選狀態板）；
> ③§6.2／6.4–6.6 的 FY+1 主流程與多年反向橋一併退役，財務只回答三題（Phase 3）。

### 「哪些標的值得看」的四維度（`AlphaSignal` 五 score 的前身）

1. **瓶頸地位** — `substitutability` 4–5、`sole_source`、距需求端跳數。
2. **需求錨點** — 資金在不在那條鏈上；為空者不是候選。
3. **客戶端資本承諾** — 誰付錢給誰。客戶掏錢綁供應商＝真瓶頸；**供應商付錢或給股權
   換訂單＝不是瓶頸**（POET 以 2,292 萬份認股權證換 Lumilens 訂單）。這一項自帶方向
   性且最難偽造，任何以「替代難度」為主的排序都抓不到後者。
4. **標的純度** — 瓶頸業務占該公司多少。同為 `sub=5`，AVGO 的 CPO 只是一塊業務，
   AXTI／POET 才有資訊落差。市值與 `analyst_count` 在 Engine C，**不在排序內**。
   ⚠ 2026-09-16 D11 曾把市值與 `analyst_count` 做成**篩選層的硬門檻**（覆蓋厚薄＝候選門檻）；2026-12-06 Phase 9A 拆掉
   （`config/alpha_screen.json` 的 `hard_gate_enabled=false`）——體量把中型的 2 倍以上 B 軌踢出主組（COHR 那一次），所以兩個數改作卡片參考資訊、
   不擋起始門；需求錨的大買家另列 `excluded_mega_anchors`，只進大買家健康度、不進做深佇列（AGENTS「不設市值與分析師家數硬門檻」）。
   非英語 filing 是加分不是門檻；兩個數仍不進排序。

### 排序驗證（已退役）

`alpha/backtest.py`＋`scripts/rank_forward_returns.py`（把 as-of 排序切前後段算等權報酬）已於 2026-09-23
Phase 0 Step 0b.3（`7db4e1f`）隨排序退役刪除。當時就註明它是研究判斷的檢核、不是回測勝率（期數個位數、
標的集中在 AI 光互連）。報酬回測不重建：圖裡的公司是回頭挑的，回測量到的是選樣——理由與替代的前向量測見
ROADMAP Phase 5（2026-10-02 amendment）。

---

### 6.1 Alpha Investment Read Model（`briefing/alpha_view/`，2026-09-05）

**角色一句話：StockBot 對一家公司目前投資理解的 canonical、machine-readable 表示。**
Alpha Card 只是它的一個 consumer。它是 **composition／read model，不是新的 authority**——
不重算 Q1–Q5、不重排、不算估值、不判定催化劑狀態，只做**選取、正規化、語意標註、組裝、
序列化**。

```
GraphResearchProvider ─┐
Engine C provider ─────┼─► alpha.context.build_research_context ─► ContextBuild ─┐
session 判斷檔 ────────┴─► alpha.models.compose_signal ──────────► AlphaSignal ──┤
Engine D 公開 cohort 事實（coverage／cohort_thesis／lifecycle）──────────────────┼─► build_alpha_investment_view
thesis/lifecycle.json＋catalyst_calendar.json、engine_c.checklist ──────────────┘          │
                                                                                          ▼
                                                                    AlphaInvestmentView（canonical DTO）
                                                                       │            │             │
                                                            Daily Brief 摘要   `python -m briefing   未來 Web／API
                                                            （compact_card）     alpha-card`（完整卡） （消費同一份 DTO）
```

**為什麼住 `briefing/` 而不是 `alpha/`：** 它必須同時看得到 Engine C、Engine D 與 thesis，
而 `alpha/contracts.py` 是零外部相依的 research contract。`AlphaSignal` 仍然只是研究判斷的
載體，**不是** UI DTO、不是跨層 composition blob、不含部位。四支檔案的分工：
`contracts.py`（型別＋字彙，純 stdlib）／`builder.py`（純函式組裝）／`render.py`
（Markdown，只依賴 contracts＋`shared.markdown`）／`sources.py`（唯一碰 I/O 的地方）。
`tests/test_alpha_view_render.py` 用 import 掃描守著這個分工。

**兩個正交的語意軸**（讓不同種類的知識在文字裡不再「看起來同樣可信」）：

| 軸 | 值 | 回答 |
|---|---|---|
| `status` | `available`／`partial`／`stale`／`missing`／`insufficient_evidence`／`not_modeled`／`not_applicable` | 這格有沒有東西、為什麼沒有。**`missing`＝有能力沒資料；`not_modeled`＝系統還沒有這個能力** |
| `basis` | `deterministic`／`observation`／`heuristic_proxy`／`session_judgment`／`narrative`／`structural_inference`／`none` | 這格是哪一種知識 |

`Datum` 在型別層強制 **Missing != Zero**：`status` 屬於「沒有值」那組時 `value` 必須是
`None`；`available` 時不得是 `None`。

**Authority map（每個 section 的真相來源與知識種類）：**

| Section | 來源 authority | basis／capability（今天） |
|---|---|---|
| structural_thesis | `structure_table()`（經 provider；原 `rank_bottlenecks()`，2026-09-23）＋`alpha.context.structural_score` | Q1 `deterministic`；邊屬性 `observation` |
| causal_paths | `GraphResearchProvider` 的路徑／`propagate`／`get_structural_changes_since` | `structural_inference`，capability＝**`structural_causal_model`**（不是 financial） |
| fundamentals | Engine C `financial_snapshots`＋manual ledger（segment）＋`checklist` | `observation` |
| consensus | Engine C `financial_snapshots`＋`engine_c.estimates`＋**`consensus_estimates`**（FY-identified EPS／營收，`fiscal_items`） | `observation`，status **`partial`**（快照欄位＋0y／+1y 兩個會計年度；缺第三年起、目標價高低、逐位分布） |
| ~~price_implied_expectations~~（2026-09-23 退役） | `alpha.context._implied_valuation` | **`heuristic_proxy`**（trailing/forward PE − 1）；隱含利潤率與 reverse DCF `not_modeled` |
| ~~internal_fundamentals~~（2026-09-23 退役） | **`alpha/fundamental`**（§6.2）：假設 ledger → 確定性橋 | `deterministic`（capability `financial_causal_model`）；每格 `dependencies.input_dependency` 帶最弱輸入假設的知識種類。**沒有假設或沒有基期觀測＝`missing`**（有能力、沒資料），不再是 `not_modeled` |
| ~~earnings_bridge~~（2026-09-23 退役） | 同上 | 每格 observation／assumption／derived 各自標 basis；`assumptions`／`sensitivities`／`selection` 隨附 |
| expectation_gap（2026-09-23 起只剩 `gap_closure`／`consensus_series`；`numeric_comparisons`／`opinion_stance` 退役） | Q4（session）＋估計修正 vs 股價（`engine_c.estimates`）＋**`alpha/fundamental/compare`**（`numeric_comparisons`） | Q4 `session_judgment`（ordinal）**與**數值 gap `deterministic`（capability `numeric_internal_vs_consensus`）並存、分開標；數值 gap 只在同期、同口徑、同幣別時有值，否則 `not_applicable`／`missing` |
| catalysts | AlphaSignal.catalysts＋thesis checkpoints＋Engine D 散文＋`shared.catalyst_state` | `partial`，capability＝`structured_dates_without_repricing_link` |
| falsification | AlphaSignal.disproof_conditions（L7 三件套）＋Engine D 散文＋thesis lifecycle | capability＝`structured_conditions_with_expiry_watch`；自動失效引擎 `not_modeled` |
| scenarios（`target_valuation` 一格已於 2026-09-23 退役） | AlphaSignal bull／base／bear | **`narrative`**；機率 `not_modeled`；`target_valuation` 自 2026-09-06 起照抄 valuation 的單點 fair value（逐情境仍無） |
| ~~valuation~~（2026-09-23 退役） | **`alpha/valuation`**（§6.4）：內部 EPS × 明示目標倍數 | `deterministic`（capability `deterministic_fair_value_v1`）；fair value／`value_date`／現價／gap 分開，gap 附 `gap_is_not`；沒有估值假設或內部 EPS＝`missing`；估值假設未宣告時點語意時 `value_date`＝`missing` |
| ~~implied_return~~（2026-09-23 退役） | **`alpha/implied_return`**（§6.5）：現價 ＋ fair value 時點語意 ＋ 明示 horizon | `deterministic`（capability `base_case_implied_return_v1`）；`price_return`／`annualized_price_return` 確定性、`horizon` 與 `value_date` 是判斷、`total_return`／`probability_weighted_return` **`not_modeled`**；四個輸入缺一＝`missing`；每次列 `is_not` |
| ~~entry_logic~~（2026-09-23 退役） | **`alpha/entry`**（§6.6）：implied return ＋ **明示的要求報酬判準**（`investor_policy`） | `deterministic`（capability `analytical_entry_threshold_v1`）；`entry_price`／`price_to_entry_gap`／`hurdle_comparison` 確定性、`required_annualized_return` 是**投資人政策**（新 basis `investor_policy`）；沒有判準＝`missing`＋「缺投資門檻判斷，不是 ETL 缺口」；alignment 不對齊＝`review_required`；每次列 `is_not`（**不是 buy／sell、不是部位、不是資本許可**） |
| ~~downside~~（2026-09-23 退役） | alpha://assumptions（`scenario=downside`） | ~~**`not_modeled`**，並列出「不要跟什麼混淆」~~（2026-09-18 D2 交付）：與賭注**對稱**的 overlay——反證成真時的假設套同一條橋。沒寫是 `missing`＋`not_yet_recorded`（有能力、還沒人寫），**不再是 `not_modeled`**；「不是什麼」由 `DOWNSIDE_IS_NOT` 帶著走（不是 bear case／不是機率加權／不是停損線／不是尺寸） |
| evidence | 全部 `EvidenceRef` 的索引＋as-of 篩選計數＋L8 品質摘要 | `observation` |
| three_questions（2026-09-29 Phase 3 Step 3.3） | 取數 `engine_c/three_question_inputs.py`（機械歷史表 `price_history`／`corporate_actions`／`fundamental_history`、`monthly_revenue_observations`、分部占比人工觀測）；判定 `alpha/three_questions.py`（純函式）；跨檔的主題等權組在 `alpha/providers/three_questions.py`；as-of 規則只住 `shared/as_of.py` | `deterministic`（capability `three_questions_v1`）。每行 `{value, source, as_of, basis（口徑）, rule}` **或** `absence_kind`，二擇一；**沒有門檻、沒有布林結論**（是／否由敘事宣告）。已定價①口徑由今天決定（TTM 營業利益 ≥0 且有同期淨負債 → EV/S，否則 P/S）、今天與歷史同一個函式算；報表幣別≠報價結算幣別 → `inputs_incompatible`；20-F／40-F 年報申報人（2026-11-03 批次三 E）：年度點（TTM＝d 之前已申報的最近一個會計年度、最多 550 天，營業利益同樣取年度點判口徑），股數＝年報封面股數（回填照原單位＝普通股存）÷ 名冊 `ordinary_per_listed_unit`（一個掛牌單位＝幾股普通股、帶生效日與出處，取數層按**每份封面日當時**的比率換——HIMX 2009 年改比率時普通股跟著加倍），名冊沒登記 → `inputs_incompatible`；最新封面**申報**後 396 天沒有新封面的那一天不算樣本、今天超過整列缺席（從申報日起算：20-F 封面日多半是會計年度末，從封面日起算每年春天都會開洞）；日本（2026-10-21 日韓財報來源：`engine_c/edinet_history.py`，申報人類別 `jp_semiannual`——半期報告書＋有報，期間與 context 由 DEI 決定、下半年＝年度−當時已知的上半年、TTM＝最近兩個連續半年、最新一期最多 290 天；股數＝期末發行−自己保有株式，除權日落在期末前 10 天內的那一期整期不用）與韓國（`engine_c/dart_history.py`，`kr_quarterly`——第四季＝年度−9 個月累計、可知日＝最新更正版的接收日、股數只算普通股）接上；其他非美非台 → `upstream_unavailable`（理由寫「這個市場的機械來源還沒接」，不是「歷史不可得」）；台股的股數取 `tw_share_capital_observations`（2026-10-05：MOPS 季報股本÷10 元扣庫藏股、以權益÷每股淨值交叉核對，差 >2% fail closed；可知日＝一般業法定期限，金融業版型拒收），一筆可用的都沒有才 `upstream_unavailable`。會死嗎＝四盞燈（稀釋看新股發行金額 `us-gaap:StockIssuedDuringPeriodValueNewIssues`：10-K／10-Q 國內申報人的最近四季，其他申報人方法不適用，股數變化只印稽核層——2026-10-01 Phase 4 Step 4.6；**2026-10-03 Phase 6 Step 6.6 起金額 > 0 還要窗內一份募資文件才黃**（424B1–5／424B7、S-1／F-1、8-K 第 3.02 項；S-8 與 S-3 不算——封閉清單與兩張新表 `equity_offering_filings`／`equity_offering_checks` 住 `engine_c/offerings.py`，daily 的 EDGAR 增量以同一次 submissions 順帶更新、請求數不變；窗以 EDGAR 申報日落、清單涵蓋不到窗＝灰；已知限制：424B2／424B5 也用來發公司債，清單分不出）；取數→判色的唯一串接點 `alpha.providers.wipeout.wipeout_for`；going concern 讀 `going_concern_opinion`）。as-of 視角尚未接（誠實缺席） |

**as-of 視角的邊界（2026-09-05 Phase 1.1 定案）：** 三種來源三種處置，判準是「authority
答不答得出 T 時刻」。① Engine A（投影）與 Engine C（時序）：原生 as-of。② Decision Store：
append-only 且每張表帶時間戳，所以 `decision_lab.coverage_queries.company_decision_facts(as_of=…)`
做**真正的歷史過濾**（cohort `created_at`、decision `effective_at`、coverage `created_at`、
lifecycle 狀態由事件回放、variant perception 含 supersede 時點），回傳值帶 `point_in_time`；
builder **只接受標記與 `context.as_of` 相符的事實**，沒有標記或不符一律拒收成
`not_applicable`（呼叫端傳錯不會把當前值混進歷史卡）；到期狀態以 as_of 當今天判定。
③ `thesis/*.json` 與檢核點是當前狀態檔、沒有歷史 → 一律 `not_applicable` 並附 INV-6 原因。
Decision Store 只經 `mode=ro` sqlite 連線讀，查詢只回研究欄位、選 cohort 的規則寫在回傳值裡。

**判斷新鮮度：** session 判斷是對某一份 `ResearchContext` 做的。`compose_signal(...,
allow_stale_context=True)` 是唯讀 view 的明確 opt-in——舊判斷仍呈現但整段標 `stale`，
`identity.signal.context_matches=False`；`python -m alpha research --judgment` 維持嚴格。
判斷檔約定位置 `library/private/alpha/judgments/<TICKER>.json`（private，不進 Git）。

view 的 `capability_map()` 就是「知道什麼／還不知道什麼」的常駐計數器。

### 6.2 Causal Fundamental Model（`alpha/fundamental/`）——模型半邊已退役（2026-09-23，Phase 0 Step 0b.1b-C/H 2/2）

FY+1 因果橋（`bridge.py`／`model.py`：分部營收 × 假設 → 內部 EPS → 與共識的數值 gap）整組退役；`read model` 的
`internal_fundamentals`／`earnings_bridge` 兩個 section 與 `expectation_gap.numeric_comparisons` 一起拿掉。
**留下的是資料契約與 ledger 邏輯**（plan §0.6 #18／#28）：`contracts.py`（會計期間、假設紀錄、Engine C 觀測與共識型別）、
`assumptions.py`（`library/private/alpha/assumptions/` ledger 的解析／選取／supersede）、`compare.py`（共識口徑核實
`verify_consensus_basis` 與基期對帳）。read model 的 `consensus` section 直接讀 Engine C（`sources._engine_c_financials`），
模型原本的 PIT 自我核對逐條搬過去；refresh 的假設 artifact 由 `artifacts_from_assumptions` 登記。
原節逐字封存於 [`archive/2026-09-23-phase0-retired-sections.md`](archive/2026-09-23-phase0-retired-sections.md)。

### 6.3 Research Refresh／Dependency Invalidation（`alpha/refresh/`，2026-09-06 Step 0.5 v1）

**角色一句話：什麼變了？影響哪些研究成果？哪些只需重算？哪些需要重新研究？哪些已失效？**

它是 **dependency／orchestration authority**，不是 analyst authority——這條邊界必須寫死：

| 誰 | 產生什麼 | refresh 引擎對它做什麼 |
|---|---|---|
| Data authority（A1 Engine A、A2 Engine C） | 觀測、結構事實 | 只讀時序，導出 `ChangeEvent` |
| Research authority（A3：session 判斷、`OperatingAssumption`） | 判斷、假設 | **不產生、不修改**；只決定每個成果的 refresh state |
| Refresh／Invalidation（`alpha/refresh`） | `RefreshReport` | 不產生新事實、不產生新假設、不改 thesis、**不自動呼叫 LLM** |

```
Engine C 時序／圖投影差集／假設 ledger／Event Watch／lifecycle ─► briefing/alpha_view/changes.py ─► ChangeEvent[]
                                                                                                   │
既有 provenance（ComponentTrace.evidence_refs、OperatingAssumption.evidence_refs＋dependency_roles、  │
ModeledMetric.assumption_ids、ExpectationComparison.consensus_refs）─► artifacts.py ─► ArtifactDependency[]
                                                                                                   ▼
                                   alpha/refresh/resolver.py（policy.py 的表 × 引用命中 × 一層傳播）─► RefreshReport
                                                                                                   ▼
                                   briefing/alpha_view：refresh_status section＋各格 status；只組裝，不判 impact
```

**封閉字彙（contract）：** state ＝ `current`／`recalculate`／`review_required`／`invalidated`／`stale`／
`superseded`／`missing`；change class ＝ `market_price`／`consensus`／`financial_actual`／`company_guidance`／
`graph_edge`／`graph_claim`／`evidence`／`operating_assumption`／`fiscal_period_rollover`／`thesis_review_due`／
`disproof_signal`／`context_digest`（殘餘：digest 變了但沒有 class 能解釋——必須現形）。

**三條規則（改它們要先答出「現有幾個成果的 state 會變」，L14）：**

1. **`digest changed` 不是變化。** 每個 `ChangeEvent` 都指得出 class、authority、物件、`observed_at`（系統何時
   知道，決定 as-of 可見性）、`published_at`（世界何時知道，決定「判斷當時知不知道」）。同一身分、不同值才是
   變化——共識表「第一次出現」是資料覆蓋變了，不是世界變了（同 `documents` 不參與排序的理由）。
2. **recalculate ≠ review_required ≠ invalidated ≠ stale。** 確定性成果（Q1、橋、數值 gap、市場 proxy）的輸入
   變了 → `recalculate`；判斷型成果（Q2–Q5、thesis、假設）的依據 material change → `review_required`；
   supporting evidence 撤回／解析不到／review condition 宣告 → `invalidated`；L7 核查週期到期 → `stale`，
   不隱含任何新證據。舊 D&C 假設被新紀錄取代、或 FY2027 有了實際值 → `superseded`（歷史，不沿用）。
3. **不 cascade。** 影響只由 `policy.py` 的表（class → axis／basis／driver）與**引用命中**（變化的 ref ∈ 成果的
   supporting refs）決定；傳播只沿 `assumption_ids` 走一層（模型輸出 ← 假設）並標 `propagated_from`。
   **v1 materiality 立場：price-only 變化只讓市場導出量 recalculate，任何研究判斷維持 current**——沒有經量測的
   門檻能說「漲 6.6% 該重看、0.6% 不用」，假裝有比誠實說沒有更危險。共識有 1% 雜訊地板，那是抖動不是 materiality。

**假設 provenance（Step 0.5 擴充，舊 ledger 不改寫）：** `dependency_roles`（ref → `supporting`／`calibration`／
`comparison`）、`review_conditions`（machine-readable：metric／scope／period／operator／threshold／`on_trigger`）、
`provenance_semantics`（`legacy`＝2026-09-05 的 v1 紀錄；讀取端 fail safe：未分類 ref 當 supporting，同期共識 ref 依
前綴當 calibration）。**同期分析師共識不得是 supporting**（契約拒收）——那是 provenance 循環：共識支持假設 →
假設推出內部預測 → 再拿去比共識。Event Watch 的 `hypothesis_ref` 可指向 `oa_*` 假設 id；watch fired →
`disproof_signal` → 該假設 `review_required`，值不自動改。

**PIT：** `--as-of T` 只看 `observed_at <= T` 的變化、`established_at <= T` 的成果（其餘計數為 excluded）；
未來的 contradiction 不得回頭把歷史成果標 invalidated——當時它是 current。

**read model 的消費：** `SectionStatus` 多了 `review_required`／`invalidated`（有值但不得當 current）；`stale`
從此**只**表示時間／排程到期。`identity.signal.context_matches` 仍是「判斷對的是不是這份 context」的事實，
但它不再自動讓 Q2–Q5／thesis／情境整份 stale。沒跑變更偵測時（`refresh_changes=None`）退回舊語意並標
`change_detection=not_run`。`falsification.automatic_invalidation` 由 `not_modeled` 改為 `partial`（capability
`dependency_impact_v1`，明列不做：解析自然語言條件、改 thesis、呼叫 LLM）。

**入口：** `python -m briefing refresh <TICKER> [--scenario price_only|consensus_revision|graph_edge|new_guidance|
new_actual|fiscal_rollover|disproof] [--as-of]`；完整卡第 15 節；精簡卡 `refresh` 欄；`python -m alpha assumptions
--add` 的 spec 可帶 `calibration_refs`／`comparison_refs`／`review_conditions`。

**刻意不做（v1 限制）：** 語意 materiality（只有 class 級規則＋1% 雜訊地板）；自然語言 rationale／disproof 不解析；
`evidence`／`graph_claim` class 有契約但沒有 runtime 偵測來源（圖不記錄撤回）；ResearchContext 未持久化，所以
digest 殘餘差異只能整批標 `context_digest`；行情 as-of 仍以 `bar_date` 篩（判斷基線用 `fetched_at`）。

### 6.4–6.6 Valuation Model／Base-case Implied Return／Entry Logic——已退役（2026-09-23，Phase 0 Step 0b.1b C／F／H 組）

`alpha/valuation`（內部 EPS × 目標倍數 → fair value）、`alpha/implied_return`（現價 → fair value 的隱含報酬與兩桿歸因）、
`alpha/entry`（要求報酬判準 → 門檻價）與 read model 的 `valuation`／`implied_return`／`entry_logic` section、
Analyst View 的頭條那把尺、q4／q7 兩個問句、`briefing valuation／implied-return／entry` 三個子命令整組退役（G3：財務只回答三題，
不得長回估值模型）。三本 ledger（估值假設／horizon／entry 判準）的檔案留在 `library/private/alpha/`（L10），不再消費；
`CurrentPrice` 搬進 `market` section（現價是 A2 觀測，與估值無關）。**「已定價嗎」由 Phase 3 財務三題回答**，主參照是
自己的歷史、不設門檻；給人讀的白話只有一份（`briefing/analyst_view/contracts.py::PLAIN_PRICED_IN` → `.meta.json` → 個股頁首屏與稽核區，
Phase 7 Step 7.0c；2026-12-10 Phase 9C.6 隨畫面拆掉，「已定價嗎」改由三條線卡②回答）。三節原文逐字封存於 [`archive/2026-09-23-phase0-retired-sections.md`](archive/2026-09-23-phase0-retired-sections.md)。

### 6.7 Analyst Consumer（`briefing/analyst_view/`，2026-09-07 Phase 2 Step 3.5 v1）

**角色一句話：把 canonical read model 依「使用者打開一檔股票時會依序問的六個問題」重新投影，
讓人在很短時間內看懂 StockBot 相信什麼、跟市場差在哪、怎麼算到這裡、最弱假設是什麼、什麼會讓結論需要重看。**

**產品決策（2026-09-23 Phase 0 改寫）：** 原本的 stock-level 主流程「Evidence → Internal Forecast → Valuation → Horizon →
Implied Return，終點是 implied return；EntryCriterion 是 optional analytical capability」整條已隨估值鏈退役（G3：財務只回答三題，
不得長回估值模型）。現在這一層的單位是**句與段**：短評（session 寫）→ 論證（鏈／時間表／風險）→ 研究（反證與檢核點）→
歸零旗標；`fundamental` 降為選配；readiness 只看核心面板（`headline`／`brief`／`argument`／`research`／`readings`／`wipeout`；
`readings` 2026-09-30 Phase 3 Step 3.7 升核心），optional 缺席不得拉低它，也不得為了讓畫面「完整」補任何預設值。

```
AlphaInvestmentView（§6.1 canonical read model；18 個 section，依資料結構排列）
        │  build_analyst_view（純函式；只組裝／排序／label）
        ▼
AnalystView ── headline   （現在多少錢：只有現價｜refresh／review state；2026-09-23 起無目標價、無隱含報酬）
            ├─ brief      （短評：session 寫的句，數字由 authority 填 placeholder；沒寫就「還沒寫短評」）
            ├─ argument   （論證：鏈／風險與認錯條件／時間表；2026-09-23 起 numbers／market／bet 三段退役）
            ├─ research   （Q6 Q1–Q5／thesis／催化劑／disproof／missing・stale・review_required）
            ├─ wipeout    （歸零旗標四盞：只給燈不給數字；灰＝沒量到）
            ├─ readings   （讀圖：坐的層／插槽的現行讀圖＋狀態；3.7 起核心，stale→review_required）
            ├─ candidate      （**optional，注入**：首屏末行——候選狀態＋三題三個字＋加碼條件＋是不是新賭注〔`shared_bet`〕，與候選板同一個 derive_row）
            ├─ downside       （**optional，注入**：每條反證→盯它的 watch id 與狀態；沒有的印「未盯」）
            ├─ bet            （**optional**：純文字——our_bet＋騎的層／插槽＋什麼必須為真）
            ├─ three_questions（**optional**：稽核區——三題每行的值、來源、as_of、口徑、rule 或缺席分型）
            └─ fundamental（**optional**：Engine C 原始數字與同期共識；`why`／`entry` 兩個面板已於 Phase 0 退役）
                │
        readiness（只看核心面板 headline／brief／argument／research／readings／wipeout）＋refresh 摘要＋limits（「不是什麼」）
                │
     `python -m briefing analyst-view <T> [--as-of] [--format markdown|json] [-o]`
```

**它為什麼不可能變成第二個研究層（型別層強制，不是自律）：** panel 裡每一行的 `datum` 都是
`AlphaInvestmentView` 裡**同一個 `Datum` 物件的參照**（`is` 相等）；`AnalystLine` 刻意**沒有 `value` 欄位**，
所以「值」只有一個住處。`tests/test_analyst_view.py` 用 `id()` 集合逐行比對——compose 只要自己 `Datum(...)`
生一格（哪怕值一模一樣）就會紅。三支檔案另有 import allowlist、float 字面值掃描（**全模組 0 個**）與
「不得 import 任何 `alpha.*` 模型模組」的檢查。

**唯一被允許的數值動作是排序**：既有敏感度依 `abs(fair_value_relative)` 由大到小。它不產生新值，
也**不是新的 attribution model**——`context.sensitivity_order` 把這句話寫在資料裡。

**「最脆弱的輸入」是宣告好的列入規則，不是新判斷。** `WEAK_INPUT_RULES` 是封閉字彙，每一條 `WeakInput`
必須說出自己被哪一條規則列進來：`largest_modeled_sensitivity`（既有敏感度中 |Δ| 最大）／`refresh_flagged`／
`heuristic_proxy_input`／`session_judgment_input`／`weakest_known_axis`（抄 `AlphaSignal.weakest_axis`）／
`unknown_axis`（該軸 missing——**未知不是「沒問題」**）。

**status roll-up 與 readiness 都是查表。** panel `status` ＝來源 section `meta.status` 取最嚴
（`_WORST_FIRST` 是宣告好的嚴重度序，且 `source_statuses` 保留取最嚴之前的原值）；
`readiness` ∈ `ready`／`ready_with_flags`／`blocked`，**只看核心面板**（清單讀 `CORE_PANELS`，不寫段數），判準逐字寫在 `readiness.rule`。
**optional panel 不參與**——`tests/test_analyst_view.py` 逐欄比對「有判準 vs 沒判準」兩份投影的 readiness。

**`readings` panel（2026-09-26 Phase 2 Step 2.7；optional）：** 這家公司坐的層與插槽的現行讀圖，每一份印判讀、單位與**狀態**（現行／跟圖不一致／只有證據等級變／過期）——`AGENTS.md`「結構不變就抱」要持有者看得到那一層變了沒。它是**第一個來源不在 read model 的 panel**（3.7 起另有 `candidate`／`downside`，同一種注入例外）：`webapp/materialize.py::readings_context()` 一次載入圖的邊與讀圖 ledger（`co:*` 以 `supplies_to`／`develops` 連到的非公司節點＝它「坐」的節點，INV-1 由圖推、不靠讀圖紀錄的 ticker），判讀／單位／狀態的中文標籤由那一端從讀圖字彙附上，compose 只照抄（import 白名單不含讀圖模組）。缺席分型由注入端宣告：沒給輸入或讀不到圖＝`upstream_unavailable`，坐的節點都沒讀圖＝`not_yet_recorded`。
**2026-09-30（Phase 3 Step 3.7）升核心**（接回 Phase 0 偏差 #16「review_required 的路」）：讀圖 stale 時面板自己是 `review_required` → readiness `ready_with_flags`；**狀態只由讀圖對圖決定，不吃 `refresh.overall`**（那一格今天全是退役估值鏈殘留）。組法 3.7 起住 `alpha/providers/structure_readings.py::seat_readings_context`／`seat_readings_for`（webapp 的 `readings_context` 只是薄包裝——briefing 的 CLI 也要用，而 briefing 不得 import webapp）；每列另帶 `demand_customers`（`demand_side_customers`，與登記 watch 同一個函式）。**as-of 視角明確拒絕**（`point_in_time_unavailable`；坐在哪一層與 staleness 都只有現在的圖，INV-6）。沒有讀圖時分兩種、由 `seat_readings_for` 宣告（`empty`）：坐了但還沒讀＝`not_yet_recorded`；圖上沒有它供貨或開發的層＝`upstream_unavailable`（要先補圖或判定它在需求側）。

**argument 鏈段的需求端（2026-09-30 Phase 3 Step 3.7）：** 改讀**騎的讀圖**（現行 v2 敘事的 `rides[]` 對到的現行讀圖；沒有 v2 敘事時用它坐的層／插槽的現行讀圖）的需求側客戶，不再經 `structural.scarcity_inputs` 的 `demand_anchor`（`get_bottlenecks` 的 sub≥4 成員需求錨＝filter 殘留，G1）。`get_bottlenecks` 本身不退役（`build_research_context` Q1 與 PointInTime 探針仍用它）。三種缺席分開說：這次沒讀到讀圖、騎的那份已換版、坐的地方還沒有讀圖——鏈段因此永遠有一句話，不會變成 missing。讀圖 context 由 `fetch_alpha_investment_view(seat_readings=...)` 注入（materialize 與 briefing CLI 一次載入；沒給就印「這次沒讀到」，取數層不自己載，避免 Daily 卡片每檔重載一次圖）。標題改成「憑什麼這樣想：它在哪條鏈上、錯了怎麼知道、什麼時候知道」（原標題還掛著 0b.1b 已退役的「賭注」段）。

**`candidate`／`downside` panel（2026-09-30 Phase 3 Step 3.7；optional、注入）：** 與 `readings` 同一種「來源不在 read model」的例外。`webapp/materialize.py::candidate_context()` 一次載入候選推導的輸入（同一輪也組候選板時由 `webapp/__main__.py` 載候選板的超集、個股頁與候選板共用一份——不是兩份快照；呼叫端給 alias 時先正規化成 research ticker）（與候選板同一個 `alpha.providers.candidates.candidate_context`：watch registry、thesis lifecycle、讀圖對圖、Sheet readonly、邊緣判定），`candidate_input_for` 把 read model 已算好的三題交給 `page_input`——**候選狀態就是候選板那一列**（`derive_row`），只是去掉 Sheet 來源欄位（個股頁不帶任何部位欄位名）。三個字（會死嗎＝四盞燈最差色與灰燈數；兩題＝敘事宣告，沒宣告「未答」）即使不上板也照印。downside 每條反證的歸屬用 `engine_b.narrative_watches.attributed_watches`、落格用 `engine_b.disproof.watch_category`（與心跳段 2 的反證計數同一套）；舊 session assessor 判讀的反證（不在反證登記範圍、恆「未盯」）2026-10-01 Phase 4 Step 4.7a 退役，downside 與 research 面板都不印（判斷檔原樣留；alpha-card CLI 第 11 節照舊印 read model）。as-of 視角兩者都是 `point_in_time_unavailable`（watch、Sheet、讀圖對圖只有現在）。不上板與 downside 空列的缺席分型都由產生端宣告（Sheet 讀不到＝持有判定暫停、來源讀不到＝`upstream_unavailable`），compose 照抄。CLI 的 `analyst-view` 不載候選輸入（不在 CLI 讀 Sheet），兩個面板照實印「這次沒有給」；markdown 逐節印出讀圖、候選、downside、三題。

**`three_questions` panel（2026-09-30 Phase 3 Step 3.7；optional）：** 稽核區的財務三題。每一行是 read model `ThreeQuestionsSection.lines` 的同一個 `Datum`（builder 與原始行在同一個函式裡一起組；`dependencies` 帶 source／口徑／rule／detail），缺席行帶產生端宣告的 `absence_kind`。沒有門檻、不比較。個股頁的三題與候選板同源：取數層把現行 v2 敘事宣告的 `history_not_comparable` 交給 `three_questions_for`（3.7 補上的對稱面）。

**頭條那一句話不是 consumer 造的。** （2026-09-23 前）`implied_return.epistemics.one_sentence` 由
`alpha://implied_return/model` 自己組出，consumer 只是把它挪到最前面並註明出處；估值鏈退役後頭條只剩現價，判準不變——造句就是在 read model
之外生出第二種說法。

**PIT／materialize：** `--as-of` 直接透傳到 `fetch_alpha_investment_view`；投影本身是純函式，
`AnalystView.to_dict()` 完全 JSON-able 且保留 `null`，可預先產生給未來 APP 點擊直接讀
（不需要 runtime LLM，也不需要重跑任何 authority）。

**刻意不做：** buy／sell／sizing／portfolio、跨標的比較與排序、任何新的 forecast／valuation／return 公式、
為 consumer 新建 attribution model、runtime LLM、APP／API（Step 5）。

---

### 6.8 缺席語意（`alpha/absence.py`＋`alpha/abstention/`，2026-09-07 Phase 2 Step 5）

**角色一句話：`status` 回答「這一格能不能用」，`absence_kind` 回答「它為什麼沒有」——兩者正交。**

事發（2026-09-07 Coverage Pilot §4.3）：6324.T 的估值 blocker 逐字是「尚未寫入任何估值假設」，
而真實狀態是研究結論「126x 錨不住任何可辯護的倍數，所以不寫」。**兩種語意共用一句話**（L12），
而 APP 會把那句話直接放到使用者眼前——他無從分辨「還沒做」與「這已經是答案」。

```
alpha/absence.py         封閉字彙 ABSENCE_KINDS（11 種）＋ DEFAULT_ABSENCE_KIND（status → kind 的查表）
        │                零相依（只有 __future__／typing），所以呈現層 import 它不違反分層
        ├─ ValuationResult.absence_kind      ← build_valuation 走到哪個分支**自己宣告**
        ├─ ImpliedReturnResult.absence_kind  ← 上游缺席時**繼承**估值層的 kind，不降級成「還沒寫」
        ├─ Datum.absence_kind / SectionMeta.absence_kind（read model）
        └─ AnalystPanel.absence_kind / AnalystBlocker（consumer；blockers 的欄位化版本）
```

**十一種 kind**：`not_yet_recorded`（還沒做）／`deliberate_abstention`（刻意不主張）／
`method_not_applicable`（方法對這筆資料無定義）／`upstream_unavailable`（上游缺，要補的是上游）／
`inputs_incompatible`（每格都有值但身分不相容）／`provider_missing`／`capability_absent`（not_modeled）／
`point_in_time_unavailable`／`insufficient_evidence`／`invalidated`／`not_applicable_unspecified`。

⚠ **`not_applicable` 的預設刻意是 `not_applicable_unspecified`。** 它今天同時被 PIT（沒有時點投影）
與方法層（本益比法遇到虧損）使用；猜任何一邊都是替 authority 造一個它沒說過的區別。知道自己是哪一種的
呼叫端要**明示**——那正是這張表存在的目的。

**`SETTLED_ABSENCE_KINDS`（刻意不主張／方法不適用／本層沒有這個能力）表示「這已經是答案，不要去補」。**
⚠ 它**不**讓 readiness 變好——blocked 還是 blocked，只是使用者知道該不該花力氣。

**`Abstention`（`alpha/abstention/`）是「刻意不主張」的 append-only authority。**
`library/private/alpha/abstentions/<TICKER>.jsonl`；content-addressed `ab_*` id、
`supersedes_id`／`retracted` 語意與假設 ledger 完全一致、as-of 選取共用同一套規則。
三條型別層強制：①**結構上不可能攜帶數字**（`_assert_no_value_fields` 在 import 當下掃描欄位名，
長出 `value`／`target_pe`／`multiple` 之類的欄位是 import 失敗）；②`reason` 與 `revisit_when` 都必填
（沒有「什麼證據出現才會改寫」的 abstention 是永遠不會響的火警警報，L7）；③`layer`／`subject` 是封閉字彙
（~~v1 只有 `valuation.forward_earnings_multiple.target_pe`~~ **2026-09-17：這份清單已經腐壞過一次**——`research/axis.catalyst` 2026-09-11 加入時沒同步到這裡。清單的 SSOT 是 `ABSTENTION_SUBJECTS`，查證：`python -c "from alpha.abstention.contracts import ABSTENTION_SUBJECTS;print(dict(ABSTENTION_SUBJECTS))"`；**加一層的代價是要多一段消費端語意**，所以每層只開資料支持的那幾個 subject），否則它會變成「任何一格都可以宣布自己是刻意留白」
的萬用擋箭牌。入口 `python -m alpha abstention <T> --list／--add spec.json／--retract <id>`。

**它不是第二份 ValuationAssumption authority**（估值假設 ledger 已於 2026-09-23 隨估值鏈退役，資料留）。後者曾擁有「目標倍數是幾」，前者只擁有「我們不主張」；
宣告之後 `fair_value` 仍然是 `None`、readiness 仍然 `blocked`，改變的只有那句「為什麼」。

**accounting basis 的呈現別名（`ACCOUNTING_BASIS_DISPLAY`）** 解的是同一天記下的另一筆語意債：
`ACCOUNTING_BASES = ("gaap", "non_gaap", "not_applicable", "unverified")` 是 **contract identity**——
它是三本 private append-only ledger 每一筆紀錄身分的一部分，改字彙等於改既有紀錄的身分（L10）。
所以**不改字彙，加一層呈現別名**：`gaap` → 「As reported（法定財報口徑）」，
且 label **一律不含準則名稱**（Lynas 是 AASB／IFRS、HDS 是日本基準、IQE 是 IFRS，三者在 ledger 裡都寫 `gaap`；
authority 裡沒有「是哪一套準則」那一格，寫上去就是替它主張它沒說過的事）。`raw` 永遠一併輸出供稽核。

---

### 6.9 Web App／API（`webapp/`，2026-09-07 Phase 2 Step 5 MVP）

**產品 invariant：`LLM changes cognition; APP reads cognition.`**

```
authority（Neo4j／Engine C／private ledger）
     │  python -m webapp materialize   ← **唯一**會跑模型、連 DB、讀 ledger 的地方（約 4.2 秒／檔）
     ▼
AlphaInvestmentView → AnalystView → MaterializedArtifact（JSON，atomic write）
     │                                library/private/app/analyst_view/<TICKER>.json
     │  python -m webapp serve         ← 純讀：open → json.loads → validate → return
     ▼
GET /api/v1/{health,meta,stocks,stocks/{ticker},beta,layer-notes,daily,graph,report-card} ＋ / （responsive Web App；2026-12-10 Phase 9C.6 現值）
     ▼
Cloudflare Tunnel（既有那條）→ Cloudflare Access → iPhone Safari／桌機瀏覽器
```

**為什麼 materialize 與 serve 必須是兩條責任鏈：** 不只是「組裝一次要 4.2 秒」，而是
**點一下就重跑一次研究會讓 request path 有能力改變（或看起來改變）系統對一家公司的認知**。
分開之後，「APP 只是讀」變成一件可以被機械證明的事。

**寫完自動重算（2026-12-09 Phase 9C 修訂 A11 Step 9C.3e；使用者：「我以為就是真的開起來的時候算欸」）：** 研究 session 的
五種寫入命令（`alpha brief`、`alpha stories`、`alpha story-page add／rebind`、`alpha three-lines add`、`alpha structure-reading`）
寫成功後呼叫 `alpha.cli._refresh_after_write` → `webapp.refresh.request_refresh`：把代號登記進 `library/private/app/refresh/dirty.json`，
在背景起一個 `python -m webapp.refresh`，它跑 `python -m webapp materialize <代號…> --candidates`（讀圖多帶 `--structure-readings`）。
寫入命令不等它；request path 不變（點開時照樣不算，上面四種證明照舊）。**同時只跑一個**（`worker.json` 帶心跳，過期 30 分鐘＝死了、
接手，手上那一批先放回清單）；跑的期間新登記的跑完再補一輪；**daily 在寫就讓**（寫入鎖持有者是 `scheduled` → 清單留著、記「讓給 daily」；
排程 drain 的 `scheduled_drain` 不讓）；測試中、`STOCKBOT_NO_AUTO_REFRESH=1`、artifact／state 目錄被覆寫都不觸發、印手動命令。
**失敗不沉默**：每一輪寫 `last.json`，`python -m webapp status` 最後一行印最近一輪、今天幾輪／失敗／讓給 daily、待重算幾檔、
沒跑完就停的那一批；上一輪失敗時下一次寫入的回報開頭先說。測試：`tests/test_refresh_after_write.py`（含五種寫入命令都接上的 AST 檢查）。

**照顧得來的才上頁：做完、名單一檔一燈（2026-12-09 Phase 9C 修訂 A11 Step 9C.3g；使用者：「我打開然後只看到一堆沒做過
然後我根本不知道我看到的是不是garbage」）：**
- **做完的判法只有一個** `alpha.candidates.page_gaps(rule_gaps, has_story, has_card)` → 差哪幾樣（`PAGE_GAPS`：敘事／照新規則重寫／
  短故事／三條線卡，另兩種「讀不到」`UNREAD_GAPS`）；空＝做完。候選板每一列由 `alpha.providers.candidates.row_page_gaps` 帶 `page_gaps`
  與名單的燈 `light`（`list_light`；`LIST_LIGHTS` 五種：已持有 🔵 照亮、可開 🟢・軌別、缺 X 🟡、不可開或不要 🔴——兩個附組對人都印
  「不可開：卡在 X」——、沒做深 ⚪），`no_narrative` 的列一律沒做深；板多 `names`、`list_lights`、`page_gap_labels`，counts 多 `done`
  （`candidates/11`）。
- **只產做完的頁**：`materialize_many(not_done=…)`（CLI 一律帶）先問 `page_gaps_for`（與候選板同一份 context、同一個判法），沒做完的
  不產、舊頁刪掉（derived cache，L10）；差的是讀不到的不刪；判不出來（as-of、候選輸入讀不到）就照舊全產並印理由。候選板那一輪
  再跑一次 `prune_not_done`：已有頁、板上說沒做完的刪掉——規則改了（退役記號多一個）那一頁自動退回名單。結果那一行印
  「沒做完、不產頁 N 檔（差什麼各幾檔）」與「做完 N」。
- **候選板的宇宙不再跟著頁目錄走**（`webapp.__main__._board_universe`）：這一輪要跑的 ∪ 已有頁的 ∪（只給代號時）上一版板子的
  `universe`；宇宙旗標（daily ⑬ 的 `--tracked --active-pages`）那一輪重設。否則寫完自動重算只給一檔時，名單會縮成那幾檔。
- **首頁**（`/api/v1/stocks` 多 `list`，`webapp.api._home_list`；前端 `renderList`／`listRow`）：讀候選板，每一檔一行、照燈的組序、
  組內照代號，沒有排序控制；連結只給做完的、而且頁檔在的（做完了而頁不在印「頁還沒產」）；列上只有程式算的字與那一頁卡片的
  30 個交易日漲跌，出事才一個燈（該重寫、有新事）。候選板讀不到就說讀不到，不拿頁目錄冒充名單。依層頁用同一種列（只有做完的頁
  宣告押哪一層）；對帳日曆只剩做完的頁。書架與卡片格的畫面拿掉；9C.6（2026-12-10）
  刪了沒有讀者的 `story_shelf` 鍵，`by_layer` 有讀者（依層）照留；`stocks`／`groups`／`view_counters`／`group_note` 首頁不讀，
  9D.7（2026-12-12）拆掉——測試守的兩件事搬到還活著的鍵上：讀不到的說法（四種缺席、settled、單位不換算）由個股端點的 `overview` 守，
  分組字彙由日曆的同日順序與 `by_layer` 的收合組守；只為那份清單存在的研究完整度小標、`overview.closure_terminal`、
  `overview.candidate.sheet_verified` 一起拆（讀者表 `docs/reports/2026-12-12-phase9d-cleanup-readers.md` §3）。
- **路由**：沒頁的代號，候選板那一列說得出差什麼 → 404 `kind=not_done`＋「這一檔沒做深，名單上只有程式算的數字」；做完了而頁讀不到
  照舊 503（要重跑），不冒充沒做深（L12）。個股頁頁首不再印「寫於／照問題清單／看過股價、看到哪天」，出事才一句。
- 測試：`tests/test_home_list_a11.py`（做完的判法、燈、只產做完的頁與撤頁、名單一檔不漏、路由、宇宙不縮；四條變異都會紅）。

**首頁最上面的健康度條與「這一版還沒選」（2026-12-09 Phase 9C Step 9C.4）：** 首頁順序是健康度條 → 大盤同期 → 名單。
- **大買家健康度條**：state kind `buyer_health`（`webapp/buyer_health.py` 純函式組 artifact、`webapp.materialize.materialize_buyer_health`、
  旗標 `--buyer-health`、daily ⑬ 帶它）。照抄 `alpha.providers.demand_anchor.anchor_context` 的每一條需求錨序列：最新一季的值
  （「億美元」的字物化端組好——前端不對研究數字做算術）、年增、可知日，與它的下一季還缺哪一家；比它舊的缺口不算。下一季一家都
  還沒報時序列裡沒有缺口可抄（單一公司的序列永遠如此），期末（最新一季＋91 天）過了 40 天（大型申報人 10-Q 期限）還沒有申報值就照實
  寫還缺誰——只陳述、不判定逾期（2026-12-09 NVIDIA 遞 NT 10-Q 的真實案例，failure log #204）。**只印不判**：
  不亮燈、不上色、不合成一個數、不給動作；讀不到就說讀不到。`/api/v1/stocks` 多 `buyer_health`（`webapp.api._buyer_health`）。
  大買家的路由（`no_page`）那一句指到這一條。
- **「這一版還沒選」**：判法只有一份 `portfolio.looked_log.split_open_choice`（可開那幾列 →（這一版還沒選的、等到條件還沒到期的））；
  心跳的「可開待你選」與物化都呼叫它。候選板的可開列多 `choice`（`pending`、`wait_until`、`wait_expired`），板多 `choice_check`
  （加法欄、不升版；舊板＝None）。名單上可開那幾列亮「還沒選」，名單才與短版 ③ 一一對上——**2026-12-10 起只亮做完的**
  （`alpha.candidates.page_done`，心跳同一支；沒做完的列 `choice.not_done=True`、檔數在 `choice_check.not_done`；判不出做完沒的照樣亮）；看了沒買的帳讀不到
  或舊板沒算時，可開組印警告、計數印「未驗」，不是「都選過了」（INV-3）。選擇寫進帳之後，要到下一次物化（每天早上，或任何一次
  研究寫入後的自動重算）名單才跟著變——`record_trade.py looked` 不觸發重算（A5 寫入口不加副作用）。
- 測試：`tests/test_buyer_health_choice_9c4.py`（照抄與缺席、單一公司序列下一季沒報、kind 與旗標與 ⑬、首頁順序與不上色、
  一個判法兩個呼叫端、帳讀不到、沒做深的也亮、首頁沒有依數值排序；八條變異都會紅）。

**每日頁：短版變短、底下兩塊（2026-12-09 Phase 9C Step 9C.5）：** 每日頁順序是短版（Discord 那一則照抄）→ 今天的事碰到圖上哪一層 →
浮出來、圖上還沒有的層。兩塊都**不進 Discord**；kind `daily` 升 `daily/2`（`webapp/daily.py` 純函式、`materialize_daily` 組）。
- **短版 ③ 的可開**（`crons/daily_brief.py::open_choice_block`）：一行檔數＋較昨天新進／離開，只有新進的逐檔一行。昨天的名單存在心跳
  快照頂層的 `open_choice`（`crons.heartbeat.write_snapshot`；值不進 `values`，那裡只收整數計數），讀回走 `load_previous_open_choice`；
  上一份快照讀不到或沒存名單就退回逐檔列、標題寫原因（不靜默少印）。名單與首頁「還沒選」同一支 `split_open_choice`。
- **碰到哪一層**：照抄每日摘要準備那一步（`engine_b.digest.prepare`）對同一批 lead 逐則跑 `engine_b.impact.impact()` 寫下的
  `heartbeat/impact_<日期>.json`——**不重跑 `impact()`**（同一個對照算兩次，中間讀圖換版就會對不上，L16）。照節點分組（讀圖碰到的層＋
  原文點名的節點；層序照結構表、不照則數排），每則一句（雷達事實欄或標題的第一句＋`lead_id[:13]`）。每一則歸到一格：碰到層／
  沒點名（`no_entities`）／只碰到樞紐（`hub_only`）／什麼都沒碰到（`untouched`）／只碰到敘事或在盯條件——格數加起來＝當天那一批；
  `language_gap` 另計。對照檔不在或載入失敗＝缺席（寫理由），與「今天沒有」不同形。
- **圖上還沒有的層**：仍在停放、登記了 `missing_layer_name`（＋選填 `missing_layer_parent`，`config/lead_ref_keys.json` 類別
  `missing_layer`）的線索照層名分組（空白與大小寫不分）：幾則、最新一則首見日、幾個不同來源、最新兩則。離開停放就消失；
  **不排名**。寫的人是停放的那一刻（`skills/research-drain`、`skills/lead-intake`
  停放段；同一個 `advance … parked`，沒有新入口）。標籤可重建，不是 authority。（9C.5 時「不鑄號」；9D.5 起過門檻的層鑄拆層提案，見下面「缺層閉環」。）
- **讀②修正（2026-12-10；使用者讀完 12-10 短版的五問）**：
  - **③ 待你選只算做完的**（A；「可開待我選是啥意思 是叫我去做深嗎？」）：`heartbeat._open_choice` 濾掉 `page_done(row) is False`
    的列；那幾檔由 `heartbeat.open_not_done` 另外數，③ 一句「另有可開但還沒做完 N 檔：在研究佇列…」（不靜默少印）。
  - **頂端講今天的 drain**（B；`crons/daily_brief.py::drain_head_line`→`scheduled_drain.status_line`）：短版改在 drain 收尾或照寄時才組
    （見 §4.1 那一段），所以這一行講今天這一輪，從 ④ 搬到摘要行之下；④ 不再印。
  - **不拆**（C；「拆層提案很多欸，要怎麼清比較好」）：`engine_b/missing_layers.py` 一本 append-only 的帳
    （`library/private/research/missing_layer_decisions.jsonl`；`python -m engine_b.missing_layers decline --name … --why …`／`undo`／`list`）。
    說了不拆的層不列、區塊尾數「已說不拆 N 層」；**之後有新線索點名同一層**（停放線索首見晚於那一筆）就列回來、標「重問」——
    不是永久隱藏。帳讀不到＝全部照列並說一句。它是研究判斷（A3）的標籤，不是 authority、不鑄號、不排名；契約形狀只加不改，`daily` 留在 `daily/2`（2026-12-10 結案 R2 F5 更正：原寫「升 `daily/3`」，契約實際沒升）。
  - **拆＋短版 ③ 一行**（同日；「我要手動去翻 app 的每日頁自己去看嗎？」「第一堆直接先排拆吧 2，3先不用」）：同一本帳加第三種決定
    「拆」——**必指回研究題**（`split --lead <lead_id>`；`record` 與 `load` 都拒收沒指回的「拆」，CLI 另查 lead 登記裡有沒有），研究題是
    system-decompose Step 5 的 pq1 lead（不占 pq2 編號）。分組與處境判定只有一份：`missing_layers.parked_groups`／`standing`
    （ask／reask／declined／queued），每日頁（`webapp/daily.py::missing_layer_block` 的 `groups`／`declined`／新的 `queued`）與短版
    ③（`crons/daily_brief.py::missing_layer_lines` ← `missing_layers.awaiting`）同一支（L16）。③ 那一行只在有層等你說時印、每天印到你回為止
    （「要你決定的住 Daily」），最多 5 個名字、③ 標題「＋拆層 N」，不占編號、不進批次指令；帳讀不到全部照列並說一句、lead 登記讀不到說讀不到。
    契約形狀只加不改（`daily/2` 不動），物化版本升 `webapp-materialize-daily/4`。
- **缺層閉環**（2026-12-12 Phase 9D Step 9D.5；方向來源 brainstorm 2026-12-07 §一第 2 點「缺層線索沉底」與防胖兩條）：
  - **門檻**（`missing_layers.gate`，純函式；設定 `config/missing_layer_threshold.json`，缺鍵 fail closed）：一層的點名線索裡①不同來源家族
    ≥ 2——X 照 handle、一手 feed（`source_class=primary`）照來源字串（前綴＋公司）、其餘照網址網域（網址在 x.com 的照那個帳號）；
    **同一個正規化網址只算最早那一則**；我們自己登記的研究題（`decompose:`、`directed:`）不算來源——或②一則買方資本承諾的一手
    （MOPS 重訊、`announcement_category` 判 `asset_transaction`、主旨含「取得」、不含處分／有價證券／股權、含設備或不動產廠房字樣）。
    回傳過了哪一條、憑哪幾則（L18）。其他市場的一手沒有機械分類，照①算。轉述同一事件的不同帳號程式分不出（L11-6 留給人看 hint 裡的日期與標題）。
  - **第二條鑄號的路**（`decompose_proposals.layer_loop`，`todo sync` 最後一步、只在預設池）：處境 ask／reask、過門檻、不在圖的節點快照
    （走圖 artifact 的節點 id＋結構表層名＋中文標籤的 `layer_key`）→ 鑄 `manual` pq2（ref `decompose:layer_<鍵雜湊>`、來源 `missing_layer_proposal`、
    項目帶 `missing_layer_key`／`missing_layer_name`）。與第一條路共用 `MAX_OPEN`（2）與 `dropped_before`；hint 寫全部點名的 lead id（drop 之後才比得出新舊）、
    過了哪一條、最早點名者在缺層這一類的紀錄（`discovery_map.path_finders`；樣本不足 5 只列件數）、系統負擔三個數、go／drop 的白話。開著就只更新 hint、編號不變。
    快照讀不到、缺層帳有讀不懂的行、lead 登記讀到 0 則、門檻設定讀不懂：這一輪不鑄不記、照實印。
  - **收尾兩件**：已 resolve 的拆層提案——`drop` 而鑄號之後帳上沒有任何一列 → 追加「不拆」（`at`＝drop 的那一刻，不是 sync 的時刻：
    中間首見的線索照樣算新的）；`go` 不代做研究（研究 session 照 system-decompose Step 5
    登記研究題、`missing_layers split`、寫 go 的收據），帳上還沒有人接之前只計數、也不再鑄號。「拆」而研究題全到終局 → 追加「**不養**」：研究題＝「拆」那一列指回的
    ＋登記了同一層名的 `decompose:` 線索；終局＝停放而**不再等**（`leads.trace_wait_plan` 為 None——建追源 watch 的同一支，L16——且不是等你給文件、
    追源狀態是 `config/lead_trace_status.json` 的終局；沒寫或非終局而沒有等待的是 unwatched、要人處置）或判不做，
    而且沒有一題入圖或備包。系統負擔「已排研究還沒到終局」不算已入圖的層。處境多 `closed`（照「不拆」的規則重問）。開著而帳上已經不是等你說的拆層提案只列「開著但帳上已決定」，程式不代 resolve。
  - **讀法**：`missing_layers.awaiting_split`／`proposal_marks` 一支，每日頁（`below_threshold` 只計數、`gate`／`pq2`／`go_unclaimed`、不養併進 `declined` 帶 `decision`）
    與短版 ③（`daily_brief.brief_layer_rows`：只列過門檻而還沒鑄號的；沒過門檻的一個數）同一份判定。`daily/2` 只加欄位，物化版本 `webapp-materialize-daily/5`。
  - 查證：`python -m engine_b.missing_layers gate`（每一層過不過、憑哪幾則）、`python -m engine_b.decompose_proposals layers`（唯讀預覽這一輪會怎樣）。
    測試 `tests/test_missing_layer_loop_9d5.py`。
- 測試：`tests/test_daily_open_choice_9c5.py`（③ 有變動、沒變動、昨天讀不到、快照存名單；只問做完的、沒做完的一句、頂端 drain 那一行）、
  `tests/test_daily_page_layers_9c5.py`（分組與分格加總、缺席與今天沒有、離開停放就消失、契約升版、物化端到端、字彙登記、兩個 skill、
  前端兩種空的形；不拆隱藏與重問、帳讀不到、寫入驗證；拆收進已排研究、研究題不在登記照印、四種處境、拆必指回研究題、
  CLI 拒收不存在的研究題、③ 那一行有／沒有／截斷／讀不到、③ 只有拆層時不印「沒有」）。

**四種互相獨立的證明**（`tests/test_webapp_request_path.py`，25 條）：
①**import 靜態掃描**（serve 端三個模組的 import 是 allowlist）；
②**runtime 模組哨兵**（打完一輪 request，斷言 `sys.modules` 沒多出任何模型／IO 模組——擋函式內延遲 import）；
③**檔案系統快照**（request 前後對 artifact 目錄與 `library/private/` 取雜湊，斷言一格未動——同時擋寫入與
cache-miss 自動重建）；④**socket 封殺**（request 期間 `connect`／`create_connection` 直接 raise，
斷言回應照樣完整正確）。⚠ 第 4 條攔的是 `connect` 而不是 socket 建構子：TestClient 的 event loop 自己要用
一對 loopback socket，攔建構子會攔到測試腳手架而不是被測物（L15-1）。

**artifact 契約**（`webapp/contracts.py`）：`schema_version`／`generated_at`／`as_of`／
`research_context_digest`／**兩個 digest**／`readiness`／`refresh`／`overview`／完整 `view`。
- **`content_digest`** 對整份內容取雜湊——偵測寫到一半或寫入後被改。
- **`freshness_identity`** 只對「認知狀態」取雜湊（as-of、context digest、read model 版本、readiness、
  refresh overall）。**價格動了不算認知變了**；兩件事共用一個訊號就會讓其中一件永遠讀不出來（L12）。
- fail closed：解析失敗／版本不符／digest 不合／缺必要欄位 → `ArtifactUnavailable` → **503**。
  ⚠ **「artifact 讀不到」（503）與「這檔沒有研究結論」（200 ＋ `readiness=blocked`）是兩件事，不得同形。**
- **stale 是狀態不是錯誤**：過期照樣回，明確標年齡，**絕不重建**。
- **APP 自己的程式新不新**（2026-10-03 Phase 6 Step 6.7b；Phase 5 #11：長駐 APP 一路用 09-10 的程式、新頁面全 404 而沒有任何畫面說它舊）：
  `create_app` 啟動時記 `webapp/**/*.py` 的相對路徑與內容版本，略過 static 與快取。健康頁只做本機唯讀比對，不回傳路徑。前端與資料更新不算後端落後。開發部署在正式 master 推送成功後執行 `scripts/deploy_webapp.ps1`，核對本機服務身分、版本、工作樹與新程式健康後才換行程，並檢查替換後的健康回應。日常排程與網頁請求都無重啟權限。

**搜尋與收件核對（2026-12-20）**　雷達套用先保留正式事件，剩餘名額只補明確產品動作的公開標題。標題在原 pq1 待補讀，不餵摘要和影響判讀。同址收到正式提議時保留第一版與實際首見日，重建本輪標題、公司及題材。已取得可公開原件就能承接轉述，不因最初來自搜尋而排除。回查用原線索的版本和核查收據，原題已解仍可核對文件的其他題目。最後一份雷達日收據隨既有收件帳一起提交，日檔中斷時只從該次提交復原，沒有第二個收件清單。

**overview 是選取不是計算。** 清單卡片要的那幾格全部照抄 `AnalystView`——沒有百分比換算、沒有幣別換算、
沒有 gap 重算。單位原樣帶著走（GBp 與 GBP 差 100 倍，`dependencies.quote_unit` 是欄位不是要 parse 的句子）。

**首頁 compact 卡片（2026-10-28 使用者：「首頁根本不用講這麼多…compact 一點…30d 折線圖…10 字左右的介紹吧。不然我也不會點進去」；
設計來源 `docs/brainstorms/2026-10-28-app-attention-ia.md`）：** `overview.card`（`webapp/materialize.py::_card_overview`）同一條選取規則——
短名與一句做什麼照抄研究 session 寫的介紹 ledger（`alpha/providers/taglines.py`；`library/private/alpha/taglines.jsonl` 一個檔、只 append、
整批核對：名冊、≤14 字、禁字表與敘事同一張；寫入只在互動的 `python -m alpha taglines --add`），沒寫就退到押的層的中文名
（`config/node_labels_zh.json`，呈現用字彙、不進圖），再沒有就是「還沒寫介紹」——三種來源分開標（L12）；押的層照抄敘事 `rides`；
狀態天數與重看日照抄候選列（畫面上的狀態不是敘事宣告的那個時不印天數：已持有來自 Sheet）；折線（`price_series` 的最後 31 點）於 2026-12-10 Phase 9C.6 隨首頁改名單拆掉；
漲跌**只抄**三題「已定價③：相對組 30 個交易日」的本檔／組／差，沒有主題組就只有線（不另算一個報酬）。
`/api/v1/stocks` 多三樣、全由後端排好：`groups[].expanded`（攤開持有／可開／缺 X，`webapp.api.MAIN_GROUPS`；其餘收合照數）、
`calendar`（重看日落在今天＋14 天以內，照日期——時間序不是名次；過了還在等的標「已過」，INV-2）、`by_layer`（攤開的組照押的層分，
層照節點 id 字母序，另數同一層收合組的檔數）；每張卡的 `watch.past` 在請求時比今天。前端只畫卡片、折線（座標換算住圖表段）、日曆條與
`#/by-layer` 切換。

**首頁最上面一行「大盤同期」（2026-11-08 使用者：「首屏的比組跟幾趴是什麼時間區間的？可以在這一頁最上面簡單列一下指標性大盤…
同區間的變化嗎？看你推薦列哪幾檔」）：** 哪幾檔住 `webapp.materialize.HOME_BENCHMARKS`（QQQ、SOXX、IWM、0050；換一檔只改那裡）；
`materialize --candidates` 抓已收盤日線、用卡片同一個視窗與算法（`alpha.three_questions.RELATIVE_WINDOWS[0]`、`trailing_return`——
各自市場最近 30 個交易日、調整後收盤）算漲跌，每檔帶自己的起訖日，寫進候選板 artifact 的 `benchmarks`（不進 freshness_identity）；
`/api/v1/stocks` 照抄（讀不到、舊板沒有這一格都回缺席與怎麼補）。**只是脈絡：不上色、不比、不排、不換算金額**（訊號的地位）。

**頁面照使用者的問題切（2026-10-28 使用者照推薦：11 頁收成 5 頁——公司／每日／圖／成績單／資產配置；data 與 `/api` 不動）：**
每個導覽連結帶 `data-question`（它回答你的哪一個問題，字串只住 `index.html`），`markNav` 照抄印在導覽列下面；個股頁借用「公司」
但問的是另一件事，自己帶問句。**候選板與在等什麼兩頁併進首頁**（`#/candidates`、`#/watches` 舊連結落到首頁並說一句）：
各組檔數 0 也印在首頁最下面一行（9C 修訂 A11 起由 `list.groups[].count` 回答；舊的 `groups[]` 與最老滯留 9D.7 拆）；持股 Sheet
讀不到時「已持有」那一組印「未驗」（`list.held_unverified`，讀候選板的持股狀態——0 與沒驗是兩件事，L12）；敘事該重寫的筆數上卡片
（`card.rewrite`）；停滯與追源需處置搬進心跳 watch 那一行（`engine_b.leads.trace_needs_attention` 是 watches artifact 與心跳共用的判準，
L16）。兩份 state artifact 照留——拿掉的是畫面不是資料；`/api/v1/watches` 隨 kind 於 9A 退役，`/api/v1/candidates` 於 2026-12-10
Phase 9C.6 拆路由（kind 與物化照留：首頁名單、`#/stocks` 與心跳讀它）。

**「圖」頁（同一輪第三步：讀圖、走圖、層說明清單、結構表四頁併成 `#/graph`，回答「圖的哪裡有機會」）：** 骨架是層，每份現行讀圖一張卡。
`GET /api/v1/graph` 在**請求時**接已 materialize 的 `structure_readings`＋`structure_table`＋`layer_notes`＋`graph_walk`＋個股頁
（不新增 kind、daily 不動；request path 照樣零寫入零網路，四種證明走 `COMPOSED_ROUTES`）。分區照字彙
（`webapp/materialize.py::reading_zones` 寫進 `.meta.json`：押得下去＝`alpha.providers.briefs.BETTABLE_READING_KINDS`（護城河／量——起始門的
`OPEN_READING_KINDS` 多收未定，2026-11-03 兩者分開，判不出的層不得併回押得下去；L12）、判不出、都不是〔預設收合〕；
字彙外的 kind 進「未分區」不消失），區內照節點 id、卡內公司照首頁的組序——都不是名次。坐在這一層的公司＝結構表裡 `supplies_to` 那幾列
（依 company_id 去重；有個股頁的連過去、印短名與候選狀態）；讀圖另外關聯但不是供應商的另列一行。「錢在變多嗎」只印層代表宣告了 yoy 的層（量得到才印、不補）；
押在判不出的層上的缺 X 印在那張卡上（缺的多半就是這一份讀圖）。名字照 `config/node_labels_zh.json` → 層說明標題 → 結構表 → 個股頁，
都沒有就印 id（不猜，INV-1）。研究缺口三型（薄層沒人讀、獨家且自報、供給側未填）逐處印；其餘六型是圖的整理工作，只印件數，
逐條（含重複節點兩端逐字）看 `python -m query.graph_walk`；圖預測對錯表搬到追蹤表頁；層計數那一行只住心跳段 3（查核用）。
讀不到 `structure_readings`＝503；其餘三份讀不到各自印缺席（不是 0）。四份 artifact 照留；舊的
`/api/v1/structure-table`、`/graph-walk`、`/structure-readings` 三條路由於 2026-12-10 Phase 9C.6 拆掉（沒有頁讀，回 404、不設別名）；舊連結落到「圖」頁並說一句，
`#/graph/<節點>` 打開那一層，`#/layer/<節點>` 單份閱讀頁照舊（返回連到圖上那一層）。

**「成績單」頁（同一輪第四步：追蹤表與帳號計分表併成一頁，路由沿用 `#/positions`；回答「我們說過的話、追過的來源，後來對不對」）：**
`GET /api/v1/report-card` 在請求時接 `positions`＋`structure_readings` 的圖預測對錯表＋`discovery_map`（2026-12-12 Phase 9D Step 9D.3 接替 9A.3 退役的
`account_scorecard`；四種證明照走，`tests/test_webapp_request_path.py` 的夾具帶著這份）。
兩條線的樣本數、量測起始與 power-law 三量照舊在最上面（樣本效度先於數字）；paper 線改照**寫下判斷那天宣告的候選狀態**分組——
組＝`.meta.json` 的 `claim_groups`（`CANDIDATE_STATES_DECLARABLE` 三種，0 也印；11-03 起退役的等回落照寫下那天的原字分在
`retired_states` 那一組，INV-6；已持有來自 Sheet，不是我們說的話），字彙外或沒記下的
狀態另列在後面（不消失）；組內照 artifact 的列序（代號），**不照報酬排、路由不算組平均**（brainstorm F4）。
**各組的等權 2026-12-13 起上頁**（使用者：「有沒有一個指標能一目了然，現在看不太出來」、同一則「照建議」；原本 10-28 定不上頁、
只有 Discord 短版 ④ 每週一那一行「紙上籃子」印——使用者 11-19「a OK」）：每組帶一塊 `summary`，是 outcome 腳本 `_by_state`
算好的 `by_anchor_state` **照抄**（路由與前端都不算；`heartbeat.paper_basket_line` 讀的是同一格）。頁面最上面一塊
（`reportCardGlance`）先回答一件事——**當時說「可開」的那一組，同期比 QQQ 多還是少**：一個大數字＋各組一條橫條
（零線＝QQQ、同一把尺；可開那一條照正負上色、其餘灰色；組序照字彙表、不照數字排；小樣本的組不畫條但數字照印）＋
「到過 2 倍幾檔、最久的一檔才幾天」。條長只是版面、不是分級；它不排個股、不給動作。
每組一張點圖（一點一檔、橫軸是寫下後到現在、同格往上疊，「2 倍」那條線一定畫得到），逐檔表點開才畫；「現在」的狀態印中文——
兩個出口（撤回、舊版）的標籤住 `alpha.candidates.PAPER_STATE_EXITS`，經 `.meta.json` 的 `paper_state_exits` 走到畫面（L16；之前印 `pass → retracted`）。
**頁面排法（2026-12-13 重排；使用者讀完第一版：「太亂看不懂，太多空格，以及展開頁…只是把你的數字用表格印上來」）：** 頁首先給幾句
（`reportCardGist`：真的買的、讀圖對錯、X 來源；「寫下判斷的」那一句在最上面那一塊印過就不再印——全是 artifact 已算好的格子，不相加）；
真的買的那條線是空的、也沒出事時不另放空小節（頁首那一句說過了）；
每次都一樣的記帳說明不上頁（分母怎麼算、主題等權組清單、已知偏差那一句——留在 artifact）；每條線的摘要一行一件事；錯的讀圖直接列、一行一份。
最下面一段「**誰在指路**」（2026-12-12 Phase 9D Step 9D.3；接替退役的帳號計分表）：一張**不拆散的小表**、一人一列四個數
（新的層＝他指過而圖上沒有的、證實與其中「只講這一層」的、被一手反駁的貼文、追得到一手的貼文裡比一手早／晚幾則——樣本不足照印「樣本不足」）；
接著找帳號的現況各一句（`scout`，物化時由 `engine_b.source_scout.page_summary` 照抄：倒著查幾件事、幾件有人比我們的一手早、誰中兩件；
影子試用哪幾個、上次哪天抓——影子帳號有貼文後另一張同樣的小表）；再來是每個人最早點名、當時圖上沒有的層**寫名字與去向**（不印幾分之幾）；
一人一個展開，裡面一行一層（層、第一次指到、當時圖上有沒有或缺層去向、開獎；字由 artifact 的 `labels` 帶來，L16）；人照代號、層照第一次指到新到舊，
**沒有總分、不排名**。再下面是「**最早是哪個管道提到的**」：每一檔照 `outcome_if_settled_today.first_named_by`
（我們第一次登記的那則線索，`first_seen`——不是發布日，段尾寫明「最早提到」不等於「因為它才挖」）的來源分成封閉的管道家族
（`webapp.discovery_map.CHANNEL_FAMILIES`，「沒有線索點名過」排第一），一組一行；量得到報酬的不到 5 檔只印檔數，夠了才印等權與貢獻最多的一檔
（同一支 `power_law_aggregate`，不另算）；**0 檔的管道併成一句**。artifact 照樣帶 paper 與 history 兩條線、每組的 power-law 三量；
畫面只印 paper 那一條（history 線 2026-10-07 起不上頁）；live 線一列、形狀不同，不分組（`skipped` 照說）。追蹤表讀不到時小表整張缺席、地圖照印。
這一段**不讀價格**（地圖本身零價格；小表的報酬是追蹤表已算好的）。`#/account-scorecard` 捲到這一段並說一句。圖預測對錯表照終局分組（`.meta.json` 的
`prediction_outcomes`：順序與不算對錯的那兩種都只有 `alpha.structure_reading.predictions` 一份）——對、錯、現行點開才畫（有錯的預設打開），
改寫與非斷言只印件數，層名照 `config/node_labels_zh.json`（沒有就印代號）。取價不設上限（2026-10-29 使用者；原本 60 檔照代號截後段、
美歐掛牌先被截，brainstorm F8）：每一檔都去取，取不到序列的檔數與其中被限流幾檔照印（`price_budget.unpriced`／`rate_limited`）。
**取價來源（2026-12-12 Phase 9D Step 9D.7）：** 三條 lane 與主題等權組成員讀本機日線（Engine C `price_history`，9C 的本機價格底座），本機沒有的照缺席、逐檔列，
不連外補；連外只剩不在名冊裡的兩組固定清單——QQQ／SOXX 與 §5.2 觀察名單裡本機沒有的成員（`price_budget.online` 逐檔列；本機讀取出錯另列 `local_unreadable`）。
已下市、provider 不再給歷史的檔（CCXI），本機留著到最後一根，終點就停在那一天（列上 `current_date` 照印）。positions 讀不到＝503，另兩份讀不到各自印缺席；
artifact 照留；`/api/v1/account-scorecard` 隨 kind 於 9A 退役，`/api/v1/positions` 於 2026-12-10 Phase 9C.6 拆路由（頁讀 `/report-card`）。
**只送畫面讀的（2026-12-13；使用者：「成績單頁面舊的部分要刪嗎? 現在應該拆光了?」）：** `/report-card` 原本把整份 positions 照送
（1.68 MB），其中舊店那幾段（入圖日那條線、舊店逐列與計數、賭注收斂）10-07 起畫面就不印、paper 逐列與圖預測逐份各送兩次。
現在 positions 只挑 `_REPORT_POSITIONS_KEYS` 與 live／paper 兩條線的摘要，逐列只在 `claims`／`prediction_groups`、每列只帶畫面印的欄
（0.30 MB）；其餘照留在 artifact（心跳與 outcome 腳本讀）。artifact 自己也少一塊：`aggregate_series`（outcome 腳本那份等權時序抄一份，
約 0.9 MB）全庫沒有讀者，拿掉——時序本身照舊住 outcome 腳本落的檔。樣式表同一天拆掉 80 個沒有任何頁面會產生的 class
（舊排名表、舊帳號計分表、舊論證卡、舊圖表；682 → 約 580 行），拆前拆後用十二頁手機寬＋六頁桌機深色的「版面指紋」
（每個元素的位置、大小與計算後樣式的雜湊）逐頁比對——它抓到 `statusBadge` 拼出來的 `badge-ready`（字面 grep 不到），已留著。

**個股頁的對話入口（2026-12-21 調整）**　「我要看這檔」複製代號、所見頁號及各自的研究日與收盤日。
貼到本專案的 Codex 或 Claude Code 後，執行者依 `skills/stock-story` 查核變化、自行判斷須補哪一段或重新做深，做完才交付。12/21 起點名查核與長期關注分離，只有本人明確要求才改設定。當日逐檔覆蓋只依有版本與關注等級的研究回報顯示，缺回報不宣稱更新至今日。
剪貼簿不可用時顯示原文。瀏覽器測試用 `?ask=1` 讀 `#review-preview`。

**研究與閱讀的五個問題**　候選結論用現行敘事與起始門的推導，機會假設用同版分軌、原句與賠率卡。規模躍升、供應恢復後的保障、供需時鐘可以同問，先不改分軌。早期問題沿原線索的追查與等待，深度從同版敘事、短故事、卡及長版交付讀取。個人關注由持有、明示設定與既有預設決定。模型可解讀證據，不從閱讀行為推定意向。事件先進研究，版本核定後才更新顯示，外部未揭露、尚未查核與已核無變化分開。

**早期問題連回公司**　`crons.early_cards.project` 在組短版時對單一明示主體核名冊、本版及候選狀態，附當日核對碼及原研究背景。明示的公司也可能是買方。研究理由沿用候選列的宣告和起始門卡點，與持有分組無關。APP 首頁與個股頁只選同日、同主體與同版的每日薄卡，無頁公司由列表閱讀。公司核對碼只用於辨識當日是否有薄卡。敘事、短故事、理由或卡點換版，僅提示待核，原文留在當日 Daily。多主體與無核對碼的舊封存不猜歸屬。不讀個人理由、不改分軌。每日封存不回填，查核時點與即時市價無關。
APP 仍不跑 LLM、沒有寫入端點、不多開任何路由。

**private path 在 materialize 端遮蔽一次。** read model 的理由句會寫出 authority 檔案路徑
（例：「找不到 session 判斷檔（library/private/alpha/judgments/…）」）；那對開發者有用，但它是 private
filesystem 結構，不該經由 HTTP 出去。遮成 `«private-authority»`，**其餘文字逐字保留**。
在 materialize 端做一次，而不是讓每個消費端各自記得要遮（L16）。

**state artifact（2026-09-08，呈現責任重切 B1）：** per-ticker 的 Analyst View 之外，多了**跨標的的 state**
（`library/private/app/state/<kind>.json`；`webapp/contracts.py::STATE_SCHEMA_VERSIONS` 是封閉的 kind 字彙，
2026-09-26 起是 `structure_table`／`beta`／`graph_walk`／`watches`／`positions`／`structure_readings`／`account_scorecard`（`coverage` → `graph_walk`，Phase 2 Step 2.6；`structure_readings` 的頁 `#/structure-readings` 於 Step 2.7 上線，每一列帶引用原文與反證登記的 watch id；2026-10-28 併進「圖」頁）；
`ranking`／`basket`／`multi_year` 已於 Phase 0 退役；2026-09-29 Phase 3 Step 3.6 加 `candidates`；2026-10-07 個股頁 plan S4b 加 `layer_notes`（層說明閱讀頁，§6.15）；同日加 `daily`（Discord 短版照抄，§4.1）；2026-12-09 Phase 9C Step 9C.4 加 `buyer_health`（首頁健康度條，§6.9）；`watches`／`account_scorecard` 於 2026-12-06 Phase 9A Step 9A.3 退役；
2026-12-12 Phase 9D Step 9D.3 加 `discovery_map`（成績單「誰在指路」與心跳段 5 那一行；as-of 視角明確拒絕，INV-6），
查證 `python -m webapp status`）。
**呈現取捨（2026-10-07 使用者：「App 是要給人看的…不需要給我看的…不是收起來 是拿掉」）：** 畫面只放使用者會看的；
agent 查核用的欄位（authority、freshness identity、content digest、`this_is_not`、逐條排除理由、凍結的舊店與 history 線、
走圖的 prod 副產品與 registry note 對、每一天的收盤表）**留在 artifact 與 `/api/v1/*`、不印**。頁尾統一一行「這份畫面產生於…」
（過期才加規則）；追蹤表只印 live／paper 兩條線，power-law 三量跟著線走；結構表的需求鏈改跟著篩選出現。個股頁的稽核區與「完整細節」留到個股頁改版。
**`candidates` kind（候選狀態板）：** 字彙與純函式（三個字、滯留、已持有索引、整板組裝、rollup）住零 I/O 的 `alpha/candidates.py`——
心跳與 APP 的 fake payload 只 import 它，不經 `alpha.providers`（那會把 Neo4j／Engine C／yfinance 載進來）；推導住 `alpha/providers/candidates.py`（候選板、心跳、個股頁、成交收據共用一個函式），
持股身分解析住 `portfolio/holdings.py`（`engine_b/cli.py::_held` 也呼叫它，但保留自己的語意：全部持股、含 beta、Sheet 讀不到 fail closed）；
alpha／beta 界線用 `risk/hard_caps.py` 匯出的 `beta_instrument_for`／`is_beta_symbol`（與硬擋同一條線）。每列回
`{declared, derived, preconditions[], edge, edge_note, edge_pending, held_source, …}`：已持有（Sheet、alpha、股數 > 0）優先；非邊緣進「非倍率候選」——
**2026-11-01 起要連續兩次**：今天與前一次（`edge["prior"]`＝輸入日 `inputs_as_of` 前一天的 as-of 判定，`alpha/providers/edge.py::attach_prior_judgments`，
同一天第二次 materialize 不算第二次）都判非邊緣才進；今天才翻的列帶 `edge_pending`＋`edge_note`「非邊緣待確認」照敘事分組（宣告可開的進「可開但邊緣無法量」附組），
`counts.not_edge_pending` 常駐、閉環母體同一格留在母體；翻回來不加遲滯。板另帶 `on_threshold[]`（整個宇宙裡落在上限 ±1 家或 ±10% 帶內的檔，`alpha/edge.py::on_threshold`；
心跳段 2、短版 ④、closure-gate 照抄；只計數、不排序、不改門檻；回放工具 `python -m alpha edge <T…> --replay --from D`）；
邊緣無法量只擋宣告可開（附組「可開但邊緣無法量」），其餘照敘事分組、帶 `edge_note`（2026-10-30）。
**宣告可開每天重驗起始門**（2026-11-03 盲點修法第 18＋16 條；決定紀錄 §10.3；candidates/7；`alpha/providers/candidates.py::open_preconditions`）：
押的讀圖仍現行且判讀不是 neither（`alpha/providers/briefs.py::OPEN_READING_KINDS`＝護城河／量／未定）、反證已寫下（`disproof[]` 至少一條；
到期由寫入端擋）、會死嗎四盞燈沒有紅（`alpha.candidates.wipeout_worst`；四盞都灰＝驗不了，fail closed）、出現在數字裡了嗎的稽核行沒變全缺席、
**已定價那一題對得上三條線卡的 ②**（2026-12-09 Phase 9C 修訂 A9「舊尺全拆」：`alpha/providers/briefs.py::priced_in_card_problems`，寫入端 ③⑥
與這裡共用一條——有卡而 ② 算得出來不准答量不到、答是／否要 ② 算得出來；**沒卡、這一輪沒載入都不擋**〔124 檔沒卡不回補〕；卡由
`alpha.providers.three_lines.priced_in_states` 一次載入、經 `candidate_context()["priced_cards"]` 給每一列，照抄到列上的 `priced_in_card`；
舊尺〔自家三年百分位、組中位數〕的稽核行不再參與）、
歸屬本檔的 watch 沒有待判、連結的反證來源仍在盯——破了進「前提失效」（附組 `precondition_failed`，2026-12-09 起標籤「不可開・敘事說可開」）；寫入端 ⑥ 擋寫入當下驗得到的那幾項（讀圖判讀、反證、待處置的反證 watch、已定價對卡）。
**起始門機械化**（2026-12-09 Phase 9C 修訂 A10，使用者「好 go A」；決定紀錄 §10.6；candidates/9）：門拆成四項
`alpha.candidates.START_GATE_ITEMS`（會死嗎／押的層／反證／已定價——反證那一項含待處置的反證 watch 與連結斷、已定價那一項含出現在數字裡的答案），
`alpha/providers/candidates.py::start_gate` 回 `{ok, items:[{key, label, ok, failed[]}]}`，`open_preconditions` 是它的攤平（字一樣）。
**每一列有 v2 敘事的都驗**（可開、缺 X、不要、已持有；`blocking_for_open` 因此每列都算），列帶 `start_gate`、`gate_blocked_at`（沒過的短標，
`alpha.candidates.gate_blocked_at`）。分組（`_settle`）：宣告可開而門沒過照舊進 `precondition_failed`；**宣告不要而門沒過進新附組 `gate_blocked`**
「不可開・敘事說不要」（`todo_ledger` 登記 terminal——不是待做）；缺 X、已持有不搬。「不要」的依據：契約 `CandidateState.basis`
（`PassBasis`：`{slot, quote}`＝這一版敘事某一格的逐字，`InvestorBrief._check_v2_static` 核逐字在那一格；或 `{card}`＝`PASS_BASIS_CARD_CELLS`
八格之一），只有不要能帶、空的不進 payload（舊 brief_id 不變）；寫入端 ④c 要求新寫的不要至少一條、指卡的格要這一檔寫入當下有卡
（`ctx.priced_card`）——門過不過不在寫入端擋。列帶 `pass_basis`（不要才有；空＝舊紀錄沒指），`counts.pass_no_basis` 常駐。
畫面：個股頁頂端狀態列（`app.js::candidateLine`／`gateBlock`）印「起始門 會死嗎 ✓ 押的層 ✗ …」與每一項卡在哪，兩個不可開的狀態字寫
「不可開：卡在 X」、門沒過的不要不印人寫的理由；個股頁照 `_candidate_overview` 的 `blocked_at`、首頁名單照候選列的 `light`（9C.3g 起）。心跳段 2 與短版 ④ 的四狀態那一行
多「不可開 N（敘事說可開 a｜敘事說不要 b）」、「不要 N（舊紀錄沒指依據 k）」，原本覆蓋行的「前提失效 N」併進去。
**讀到邊與十項深挖清單不在門裡，是加碼條件**：敘事帶選填的 `depth_check`（`alpha/narrative/depth_check.py`：每項四種寫法——引用（開頭限
`CITATION_PREFIXES`：一手／私人節錄、讀圖 id、圖、Engine C、alpha 推導、thesis、網址；節錄檔與讀圖 id 寫入端 ⑬ 驗得到）｜`不適用：理由`｜
`加碼條件：c<n>`（指向同一份的 `confirm[]`）｜`缺：…`；四種都不是的字（「待查」）契約拒收、不算查過——2026-11-04 R2，L18；只在非空時進 id
欄位集合，舊紀錄 id 不變；取代上一版時上一版查過、這一版沒寫的項目由 `alpha brief --add` 印一行提醒〔`dropped_checks_line`，只印不擋〕）；列帶 `addon_unchecked`
（還沒查的項目，只算可開與已持有；沒有 v2 敘事＝十項都沒查），`counts.addon_unchecked`（持股讀不到＝None，已持有那一半數不到）→
⑤「加碼條件還沒查」，drain 收尾歸零（加碼條件的 watch 只被**新**文件叫醒，答案若在既有的年報、法說裡不會自己醒）。
**逾期型反證**（2026-11-03 盲點修法第 10 條②；candidates/8）：列帶 `deadline_disproof`（這一版敘事標 `deadline` 的反證條數，沒有 v2 敘事＝None），
`counts.no_deadline`＝可開與已持有裡一條都沒有的檔數（`alpha.candidates.no_deadline_rows`；持股讀不到＝None）→ 心跳段 2 與短版 ④ 一行
（`alpha.candidates.deadline_line`，0 也印、舊板印未算）；`alpha brief --add` 宣告可開或候選板上是已持有而一條都沒有時印一行提醒
（`alpha/providers/candidates.py::deadline_reminder`；已持有讀候選板 artifact，讀不到不猜）。只計數與提醒，不擋任何東西。
**已定價等回落併回可開**：`CANDIDATE_STATES_DECLARABLE` 少一格、寫入端 ④⁰ 拒收新的 `priced_wait`；舊紀錄讀成可開
（`CandidateState.effective`／`CANDIDATE_STATES_RETIRED`）、走同一道起始門、不回寫——成績單 paper 線的錨點狀態與判斷鍵照讀當時的字
（INV-6；中文 `alpha.candidates.RETIRED_STATE_LABELS`，經 `.meta.json` 的 `retired_states` 跟著資料走）。只差已定價（11-01，candidates/4）、
等回落的重開條件與價格叫醒（10-30／11-01，candidates/5）同日退役；舊紀錄寫過的 `reopen` 照存、不再讀。可開那一句已定價只當脈絡：
短版 ③「可開 N 檔待你選」（`crons/daily_brief.py::open_choice_block`）逐檔印可開天數、已定價答案、三條線卡 ② 那一句（列上的 `priced_in_card.line`：
沒卡印「還沒有三條線卡」、沒載入印「三條線卡這一輪沒載入」；2026-12-09 修訂 A9 起不再印自家三年百分位）、判斷日以來漲跌
（`alpha.candidates.priced_since`：基準＝寫入端記下的那一根收盤 `priced_at_write.as_of`，沒記下退回 `knowable_bar_day`；心跳段 2 同一句加一行卡的計數
「有卡 X（② 算得出來 Y）｜還沒有卡 Z｜沒載入 W」〔`crons/heartbeat.py::card_counts`〕），
完整心跳待你決定那一段一行（`crons/heartbeat.py::open_choice_queue_line`）；這一版敘事選過的不再列（`crons/heartbeat.py::open_choice_rows`：
看了沒買 `library/trades/looked_log.jsonl` 按公司取最後一次選擇，原始收據按版本保留。不要不因新版再問；等到條件＝到 `until` 那天列回來、附上次
等的是什麼；敘事換版不重問，實質影響另列；還在等的由 `open_choice_waiting` 每天印「等到條件 M 檔在等」；帳整本讀不到＝讀不到、不炸段 3，2026-11-04 R2）。每一列（不論宣告哪一態）另帶 `rewrite[]`：連結斷了（附為什麼斷——來源收掉／被判觸及／
到期未判，L12）、敘事來源 watch 醒來／觸及／到期未判（plan §5 第 6 點）、缺 X 在等的 watch 已失效（11-03 前等回落舊紀錄的叫醒 watch 照算，
`engine_b/narrative_watches.py::WAITING_STATES`）。「連結斷了」的唯一判定是
`engine_b/narrative_watches.py::link_breaks`，佇列段 `narrative_rewrite`（經 `observe(narrative_link_breaks=…)` 注入）、audit
（QueueSegments、QueueLiveness 的兩週滯留）、心跳段 3 共用；audit 的 rewrite 類「有去處」另查候選板該檔列帶著那筆 watch
（只查 artifact 產生之前就該重寫的，讀不到 artifact 記成「沒檢查」）。artifact 另帶宇宙每一檔的 rollup：逐行有值／依 kind 的缺席
（沿用 `alpha.three_questions.rollup`）、燈的**盞數**（紅／黃／綠／**灰＝沒量到**，灰依 kind 分）與有紅燈的檔、讀不到的檔與理由——
心跳段 2 與段 4 只讀這一份（⚠ 不取「每檔最差色」：一綠三灰會被算成綠）。沒有敘事、不上板的檔另列 `no_narrative[]`（2026-09-30：原本只有計數；每檔帶三個字，與 `counts.no_narrative` 同一個來源——`derive_row` 回 None 的那幾檔；不是第六組）。**組內按 ticker 字母，不排序、不打分、不給尺寸。**`python -m webapp materialize --structure-table`
走與 `python -m query.bottleneck` **同一條路**（同一個 driver、`fetch_assertions`、registry），把 `structure_table()` 的逐邊事實
**照抄**成 artifact——不排序、不加權、不設門檻、不給首選（G1）；每列另帶圖裡節點的 `name`（`bottleneck_name`／`demand_anchor_name`／`chain_names`；同一個 session 查，圖裡沒有名字就是 None、不從 ID 猜）。**需求錨逐列**（2026-10-03 Phase 6 Step 6.7a；之前一律從公司走，同一家公司每列同一個錨）：`structure_table` 先從這一列的瓶頸節點走 `demand_chain`、走不到才退回公司，列上 `anchor_basis` ∈ {row, company}（兩邊都走不到＝null），字彙 `query.bottleneck.ANCHOR_BASIS` 隨 artifact 的 `vocab.anchor_basis`、讀法 `notes.anchor_column`；退回公司的那一格在結構表、心跳「前三錨」那一行（「公司層 N 列」）、alpha provider（`ScarcityInputs.demand_anchor_basis`）與個股頁（「需求錨點／距需求端跳數」旁註、邊表的「（公司層）」）都標出來——個股頁 builder 不得 import `query`，白話對照 `ANCHOR_BASIS_NOTE` 由測試守 key 集合相同。`layers[]` 是畫面「只看某一層」的選項（依名字字母，選單排列不是名次；app.js 不排序）；讀它的是 `GET /api/v1/graph`（2026-12-10 Phase 9C.6 拆掉獨立的
`/structure-table` 路由），與單檔同一套紀律：讀不到印缺席＋remedy。
（2026-09-08 至 09-23 之間這裡是 `ranking` kind：兩份排序＋`top_pick`；隨 G1 退役，見 plan §0.6 #40。）

**分軌與門改名**（2026-12-09 Phase 9C 修訂 A11，使用者「我們要的是A軌跟B軌跟都不是吧」「都ok 做完吧」；決定紀錄 §10.7；candidates/10）：`START_GATE_ITEMS` 第一項從會死嗎換成**分軌**（`track`），四項短標改成分軌／層讀過／反證寫了／已定價寫了；三題稽核區讀不到改落在已定價寫了那一項（fail closed）。分軌的判法只有一個 `alpha.providers.briefs.track_problems`（候選板 `start_gate` 與寫入端 ④d 共用，L16）：不要不帶軌別（算過）；沒分軌→沒過；有卡（`priced_in_line` 多帶 `track`）而卡的軌別不同→沒過（卡的 `pass_wait` 也算不同）；B 軌燈讀不到→fail closed、有紅燈而`track_basis` 沒有 `{card: floor|cash}`→沒過；A 軌與週期時間差紅燈照印、不擋。契約 `CandidateState.track`（`alpha.narrative.contracts.TRACKS`：卡的 `alpha.three_lines.TRACKS` 下注那三種，`tests/test_track_gate_a11.py` 守一致）＋`track_basis`（`PassBasis`，逐字由 `_check_v2_static` 核），沒寫不進 payload。`brief_rule_gaps`（沒有退役記號、可開有分軌）＝「照現行規則寫的嗎」，列帶 `rule_gaps`、`track`／`track_label`／`track_basis`，`counts.rule_current` 常駐；首頁名單的燈與個股頁「做完」讀它。

**`beta` kind（2026-09-08 B2）：** `python -m webapp materialize --beta` 以 `--no-refresh --no-record-risk` 純讀呼叫
`scripts/daily_beta_snapshot.run()`（同一個 `portfolio.allocation.build_beta_monitor`），**不重抓行情、不 append 風險快照**；
sleeve／差距狀態／行情狀態／降級原因的中文標籤全部從 `portfolio.allocation` 的對照函式取（L16）。逐檔折線的序列只搬
Engine C `technical_observations` 的 `session_date`＋`close_adjusted`——那張表還留著 08-29 前的動能欄位，**永遠不進 artifact**
（`tests/test_webapp_beta.py` 掃整份 JSON 鍵名）。畫面依 dataviz skill：水平堆疊條（現在的配置，色跟 sleeve 走）、分歧條
（距目標多遠，灰帶＝容忍區間）、儀表（風控上限、52 週位置）、單系列折線（自身收盤，含十字線 tooltip；表格版 2026-10-07 拿掉）；
調色盤用 dataviz 參考實例的已驗證值（深淺兩套）。`freshness_identity` 只含各 sleeve 狀態／各檔行情狀態／風險警告，
價格心跳變了不算認知變了。

**`graph_walk` kind（2026-09-26 Phase 2 Step 2.6；取代 `coverage`）：** 照抄 `query.graph_walk.collect()`——九型問句（封閉字彙 `QUESTION_TYPES`：薄層沒人讀、獨家且自報、供給側未填、讀圖／層說明該重讀、lead 點名不在圖、供貨走不到錨、沒人供應、建模待補、重複節點）各自的「命中／母體」與每一筆問句。**不排序、不打分、不加總**：型別順序是閱讀順序；母體 ≥10 且命中率 ≥50% 的型別標「恆亮」（L14-4）。讀圖狀態那一型與讀圖 artifact 共用`alpha.providers.structure_readings.reading_status_rows`；同一型的層說明那一半（2026-11-03 個股頁 S6a：母體＝現行讀圖＋現行層說明，命中＝整份重讀日已過或「圖上有新邊、層說明沒讀過」）與短版 ⑤「層說明該重讀」共用 `alpha.providers.layer_notes.layer_note_graph_reasons`，新邊的判法就是候選板的 `alpha.candidates.unread_new_edges`（`query/` 只有 `graph_walk.collect()` 那一段 import `alpha/`）。第 7／8／9 型沿用下面 coverage 的分桶與 `query/duplicate_nodes.py`，不搬不重算；佇列段 `graph_holes` 取代`coverage_gaps`／`duplicate_node_candidates`／`stale_structure_readings` 三段，consumer 是 research-drain 第三段；段計數＝**有命中的型別數**（`engine_b.queue_segments.graph_holes_count`，稽核與心跳共用一份；2026-09-29 Phase 3 Step 3.1a 起，原本是異單位的命中筆數之和、也不再加進 `research_total`）。

**`coverage`／`watches` kind（2026-09-08 B2b；`coverage` 已由 `graph_walk` 取代，下述分桶仍是第 7／8 型的判準）：** 前者照抄 `query.coverage_gaps.scan()` 的分桶，並把 🔴 桶依
**前綴**切成「真正該挖的子瓶頸（`tech:`／`mat:`）」與「抽取產生的產品名詞（`prod:`）」——那是機械比對不是語意判斷，
判準與固定文字都住 `query/coverage_gaps.py`（markdown 與 artifact 同源）。後者照抄 Event Watch registry 的
`counters()`／`sweep_due()`／`is_stalled()` 與 `leads.trace_backlog()`，把**停滯**與**需要當場處置的追源**
獨立成區——那是這個機制唯一會安靜失效的地方（L14：防呆要自己出現）。兩者的 `freshness_identity` 只含
「哪些節點還空白」「有哪些 watch、各自什麼狀態」，節點改名或 `poll.last_checked` 更新不算認知變了。
⚠ **APP 不寫任何東西**：不喚醒 watch、不消化 fired、不改 lead 狀態。

**`positions` kind（2026-09-08 B2-positions）：** 把 `scripts/outcome_if_settled_today.py` 的資料收集段
抽成 `collect()`，另抽 `equal_weight_aggregate()`／`live_lane_rows()`／`anchor_health()` 三個純函式——
**markdown 與 artifact 讀同一份**（L16；第二份實作會立刻開始偏離）。抽取是行為保持的：`main()` 只剩
「collect → render」，輸出以「去數字後的骨架」比對零差異（盤中重跑會因價格變動換名次，所以不能比位元組）。
materialize **只呼叫 `collect()` 不呼叫 render**，因此不 append 排序快照、不寫聚合檔：維持唯讀。
計數器直接取 `DecisionStore.capital_expression_counters()`（本來就回傳 dict，不需重構 Engine D）。
⚠ 這一頁的**排版順序本身是判準**：真實部位 → **樣本效度** → 計數器 → 聚合 → 逐檔。反過來排的話，
一份有效 n 接近 1 的觀測會讀起來像 N 個獨立驗證（`tests/test_webapp_positions.py` 斷言這個順序）。state 目錄的解析只有一條規則
（`webapp/store.py::resolve_state_dir`：明示 > analyst 目錄下的 `state/` > 預設），serve／materialize／status 都走它。

**Web App 的資訊階層**（`webapp/static/`，vanilla JS，零外部資源，CSP 只允許 same-origin）：
⚠ **2026-09-08 依使用者回饋重排**（原話：「太多展開、太多字、全部是內部術語，基本上看不懂」）。
單檔頁順序改為：①**結論**（現價／我們算的目標價／要漲跌多少）→ ②**這檔自己的收盤走勢**
→ ③卡在哪（只在 blocked／有旗標時出現）→ ④最脆弱的地方（前 3 條）→ ⑤什麼會推翻它
→ ⑥我們 vs 市場 → ⑦**一個** `<details>`「完整細節」把原本六個面板的每一格原樣收進去。
**刪的是版面不是內容**：API 回應一個欄位沒少，`tests/test_webapp_api.py` 斷言六個面板的
renderer 都還在那個 details 裡。

**白話別名（2026-09-08）：** `PLAIN_PANEL_TITLES`／`PLAIN_LINE_LABELS`／`PLAIN_ABSENCE_SHORT`／
`PLAIN_READINESS` 住 `briefing/analyst_view/contracts.py`，經 `.meta.json` 送到 API——
**字彙一個字沒改**（那是 read model 與 private ledger 的身分，L10），加的是「同一個東西怎麼講給人聽」，
同 `ACCOUNTING_BASIS_DISPLAY` 的先例。前端**不維護第二份**：原本 app.js 裡硬編碼的 `ABSENCE_SHORT`
已移除（它正是 L16 說的重造品，字彙一改它就安靜偏離）。別名**不得宣稱 authority 沒有的東西**——
`ready` 的說明逐字寫著「不是『可以買』的意思」。

**單檔走勢圖：** `alpha/providers/close_series.py` 取 180 個**已收盤**交易日（不含今天的盤中 bar，L12），
在 materialize 端抓、存進 artifact 的 `price_series`。「最後一根收盤了沒」的**唯一 owner** 也住這支（2026-10-03 Phase 6 Step 6.7c；
Phase 5 #12）：`bar_state`／`closed_points`——日期＝**交易所當地**今天、且現在早於 yfinance `currentTradingPeriod.regular.end`
→ 拿掉並計數；拿不到交易時段 → 保留並計數「收盤狀態未知」。追蹤表的連外取價（`_provider_close_series`／`_benchmark_series`；
9D.7 起只剩基準與觀察名單補抓，history lane 的 `_provider_series` 隨改讀本機刪掉）共用，計數在 `price_budget.closing_bars`
（報告那一句 `closing_bars_line` 共用、APP 成績單頁有才印；計分表 9A 退役）。在此之前本檔只丟「日期＝台北今天」那根——美股盤中（台北凌晨）的當日 K 棒日期是美東昨天，照樣混進來。它是**脈絡不是訊號**：不參與排序、不決定尺寸、
不畫任何均線或動能指標（`tests/test_webapp_api.py` 掃這段程式碼）；`freshness_identity` 不含它——
價格動了不算認知變了。抓失敗只是沒有折線，不讓整份 artifact 失敗。
**UI 只改資訊階層，不產生任何新的 summary judgment**：頭條那句話取自
（2026-09-23 前）`implied_return.epistemics.one_sentence`（authority 自組）並註明出處——估值鏈退役後頭條只剩現價；
缺席語意的中文說明來自 `/api/v1/meta` 的字彙表，前端不維護第二份對照表。

**技術棧沿用既有的**：`starlette` ＋ `uvicorn` 當時已隨既有套件間接安裝（2026-09-25 起在 `requirements.txt` 直接宣告），**本次沒有新增任何套件**，
也沒有前端建置工具鏈。部署重用既有 Cloudflare Tunnel（見 `deploy/cloudflare/README.md`）。

**刻意不做：** runtime chatbot／LLM、broker、買賣、部位尺寸、Portfolio 排序、跨標的排序（2026-09-23 起結構表只照抄 `structure_table()`，不排序；12-10 起經 `/graph` 讀）、
任何寫入端點、原生 App。

---

### 6.10 賭注：variant scenario → payoff——四價已退役（2026-09-23，Phase 0 Step 0b.1b-E）

「如果對了值多少／判斷錯了值多少」的算術（variant／downside overlay 各跑一次估值鏈得四個價格）與首屏那把尺整組退役；
`bet/variant.overlay`、`bet/downside.overlay` 的 Abstention 字彙與 ledger 資料留（L10），`bet` 面板改純文字讀 `our_bet`。
反證那一端沒有退役——它住 `research` 面板的 disproofs，Phase 1 接 watch registry。原節逐字封存於
[`archive/2026-09-23-phase0-retired-sections.md`](archive/2026-09-23-phase0-retired-sections.md)。

### 6.11 投資人短評（`alpha/narrative/`，2026-09-15）

**角色一句話：首屏的單位是「句」不是「格」——七格前因後果，文字由 session 寫、數字由 authority 填。**

```
python -m alpha research <T>  → packet 多 brief_frame（七格提問＋placeholder 字彙＋禁字表）
        │  session 寫七句（只寫文字與 {placeholder}，每格帶 evidence_refs）
        ▼
python -m alpha brief <T> --add spec.json  → library/private/alpha/briefs/<T>.jsonl（append-only，ib_*）
        │  型別層：七格缺一不可／placeholder 封閉／禁字拒收／每格必帶引用
        ▼
read model InvestorBriefSection：fill_brief() 把既有 Datum 的值格式化填入 placeholder（缺值印「（尚無）」）
        │  一把尺（現價／base 目標／賭注目標）＋一顆燈（refresh overall 白話）
        ▼
AnalystView.brief（optional）→ APP 首屏 briefCard；六張卡收進「為什麼這樣算」，再下一層「完整細節」
```

**v2（2026-09-29 Phase 3 Step 3.4，ROADMAP A1）：七格改題＋結構化欄位，v1 照讀不改寫。**
- 七格：`demand`／**`position`**（原 `supply`）／`bottleneck`／**`priced_in`**（原 `market_view`，當時必含 `{own_history_pctile}`——2026-12-09
  修訂 A9 起反過來拒收，照三條線卡 ② 寫）／`our_bet`／
  **`what_must_be_true`**（原 `if_right_if_wrong`，不得有價格或報酬）／`when`——**題目變了的格換 key**（L12）。placeholder 字彙拿掉已退役估值鏈的九個
  與帶參數的兩種，加三題稽核區的七個（`alpha/narrative/contracts.py::PLACEHOLDERS_V2`）。
  **2026-10-04（Phase 7 Step 7.0c）**：`what_must_be_true` 的題目加「要翻倍需要什麼」（營收、出貨、產能或毛利要到多少、什麼時候——
  回答五題的「押對了夠大嗎」而不用目標價），字彙加翻倍的起點兩個：`market_cap`（read model 的 `market_cap_settlement`：快照的 price × shares
  × 名冊報價單位的換算係數——係數由 sources 從 `identity/currency.py` 查好注入，builder 不碰 identity；不做匯率）與 `revenue_ttm`（快照 TTM，日期是取數日）；`{price}` 與已定價的數字仍不得出現在這一格（型別層）。
  不改 `record_version`、不改 id 欄位集合——既有紀錄逐位相同。
  **2026-11-18（使用者「量獨立一個」）**：選填第八格 `magnitude`（量級：成長拆解／量的天花板／供給時鐘／兩因子並排，排在 `what_must_be_true`
  與 `when` 之間；`OPTIONAL_SLOT_KEYS_V2`）——11-17 試點把四段分寫在必須為真與已定價兩格，使用者說難讀。不在「七格缺一不可」裡，
  沒寫的舊版照讀；`{price}` 不得出現（兩因子並排不換算價格，G3），位置詞規則同已定價格（只看講到價格或倍數的句子，寫入端與故事都查）。
  首屏放在 B12「量 → 錢 → 價」（`page_schema` 1.6；`first_screen.optional_slots` 讓 app.js 不把沒寫量級的短評當舊格式整份照印）。
  不改 `record_version`、不改 id 欄位集合。
- 結構化欄位（全部進 v2 的 id 欄位集合；v1 的集合一個字不動）：`rides[]`（騎的讀圖）、`disproof[]`（寫入即登記成 `brief:<id>#n` 語意 watch；
  已在盯的只以來源鍵 `link_source_ref` 連結；`deadline`＝逾期型宣告，條件寫成「X 未在 expires 前發生」，只收 true／false、只在 true 時進 payload，
  舊紀錄 id 不變——2026-11-03 第 10 條②，到期照舊是重問）、`answers`（已定價嗎／出現在數字裡了嗎：yes／no／unmeasurable）、`candidate_state`
  （open／missing／pass；**held 不收**，由 Sheet 推導；2026-11-03 起 priced_wait 退役——舊紀錄照 parse、讀成可開，寫入端 ④⁰ 拒收新的；
  舊紀錄的 `reopen` 重開條件照存、不再讀；畫面上「敘事宣告」印當時的字〔列上 `declared_retired_label`〕、滯留從讀成可開那一刻
  〔`alpha.candidates.RETIRED_READ_SINCE`〕起算，不把之前的等回落天數算成可開——2026-11-04 R2，INV-6）、`depth_check`（深挖清單十項，選填，
  2026-11-03）、`history_not_comparable`、`acknowledged_touched[]`；`candidate_state.track`／`track_basis`（軌別與依據，2026-12-09 修訂 A11；可開必填、不要不帶）；`candidate_state.basis`（不要的依據，2026-12-09 修訂 A10：`{slot, quote}` 逐字在這一版那一格、或 `{card}` 三條線卡八格之一；只有不要能帶、空的不進 payload）。
- **寫入當下才成立的檢查只放寫入端**（`alpha/providers/briefs.py::v2_write_problems`）：讀圖現行（current／stale_low）、本公司在讀圖快照供給側、
  answers 與稽核行一致、缺 X 指向本公司 active 的 `wake_brief` watch、新寫的「不要」至少一條依據、指卡的格要寫入當下有卡（④c，修訂 A10）、可開必須分軌且附依據、和卡一致、B 軌有紅燈要指卡的安全墊或現金格（④d，修訂 A11；寫入當下載三題的燈）、可開的起始門裡寫入當下驗得到的那幾項（⑥：押的讀圖判讀不是 neither、
  反證已寫、沒有待處置的反證 watch、已定價對得上三條線卡；**會死嗎自修訂 A11 起不是門**——A 軌與週期時間差的紅燈照收，只有 B 軌紅燈要依據指到安全墊或現金格，見 ④d）、
  **退役記號一律拒收**（⑮，2026-12-09 修訂 A9：任何一格與候選理由帶 `{own_history_pctile}`／`{own_history_basis}`／`{cohort_median}`／「自家三年」／
  「非邊緣」——`alpha/narrative/contracts.py::RETIRED_RULE_MARKS`，與 ⑤ 被動格「敘事還在用舊尺」共用 `brief_retired_marks`；只擋寫入，舊紀錄照讀、
  不回寫、不專程清，換版時照新題目寫；**短故事寫入端同一張表**——`alpha.narrative.story.story_problems` 每一格、候選理由、賭注句與
  頁首都擋（修訂 A11 Step 9C.3f：舊故事照抄重綁時 10 檔裡 6 份帶舊尺記號，敘事擋了、故事沒擋））、
  `depth_check` 的加碼條件指得到 `confirm[]`、節錄檔與讀圖 id 指得回（⑬）、該重寫的 watch 逐條處置、
  **重押讀圖時格層 `evidence_refs` 不得指向同一節點同一單位已被取代的讀圖**（Phase 7 Step 7.0c；只拒收並列出該換成哪個 id，不自動改寫）。
  放在 parse 路徑，舊紀錄日後會解析失敗、從候選板安靜消失。
- **敘事來源的等待**：`wake_brief=<co:*>`（缺 X 在等的事；11-03 前等回落舊紀錄的照算）與 `brief:` 語意 watch 醒來、觸及、到期都進佇列段 `narrative_rewrite`
  （`expiry_class=rewrite`，不鑄 pq2、不進假設對照）；換版與撤回只收 active 的。**換版時條件逐字沒變、還在等的反證與加碼條件沿用原 watch**
  （改掛到新版的來源鍵、`relinks` 留歷史，同 thesis 那一邊；撤回不沿用；2026-11-27 使用者「沿用編號直接做完吧」）。**watch 歸屬的唯一 SSOT** 是
  `engine_b/narrative_watches.py::attributed_watches`（以來源判，不以 entities；`candidate_state.watch_id` 不構成歸屬）。
- **加碼條件 `confirm[]`（2026-10-04 Phase 7 Step 7.0d，使用者 A2）**：「這件事發生＝結構被確認了」。v2 的**選填**欄——只在非空時
  進 payload 與 id 欄位集合（既有紀錄 id 逐位不變）；L7 三件套＋實體＋到期＋出處，寫入即登記成語意 watch（`brief:<id>#c<n>`）。
  watch 帶 `condition_role=confirm`；`disproof_ref` 照舊是「指回原文的來源鍵」（＝`source_ref`），所以喚醒、預篩、佇列、liveness、
  到期的管線不分角色——**分角色的只有「算不算反證」，判斷只住 `engine_b/event_watch.py::is_confirm`**：`watch_category` 讓它落
  `confirm` 一類，反證計數（心跳「反證：在盯／觸及」、audit）、downside 面板、`blocking_for_open`（可開起始門的「沒有待判的反證」那一項）都不吃它；圖預測表
  只看讀圖來源，本來就不吃。觸及與到期照樣進 `narrative_rewrite`（新一版以 `confirmed` 等處置）；**觸及只提醒，不是買進訊號、
  不改候選狀態**。心跳段 2 另一行「加碼條件：在盯｜觸及待處置｜到期待重寫」（`confirm_counts`），候選板列與個股頁逐條列出
  （`confirm_rows`；每條要印的那一句由 `confirm_line` 在 materialize 端組好、前端照印——`app.js` 的全檔部位用語禁字檢查不放寬，
  這類字只住封閉字彙旁邊）。為什麼不另開 `confirm_ref` 欄位：用 `disproof_ref` 的地方有八處，另開欄位漏改任何一處，加碼條件就會叫不醒、
  沒人消費（INV-4）；標錯字的代價比等待消失小。
- **首屏（2026-10-08 個股頁 S5a，使用者選 B；取代 2026-10-04 Phase 7 Step 7.0e 的首屏五題）**：v2 短評的首屏照個股頁 schema
  的塊排成四段——論點（B13 賭注句〔2026-11-22 A0 加，合約 1.7〕、B1 押什麼）／營收從哪來 → 事件 → 怎麼被定價（B3、B5、B6）／深入（B2 需求傳導、B4 技術鏈、B12 量 → 錢 → 價）／
  清單（B7 夠大嗎、B8 錯了怎麼知道、B9 會不會死、B10 是不是新賭注、B11 接下來看什麼）；B0 頁首是候選狀態那一行。
  **段與「哪一格放哪一塊」只有一份**（`briefing/analyst_view/page_schema.py::FIRST_SCREEN_SECTIONS`／`BLOCK_READINGS`：v2 七格與
  `FIRST_SCREEN_PARTS` 的元件各放一次；沒有句子來源的塊宣告 `pending`——研究的塊印「還沒寫」、要 S3 機械資料的塊印「還沒做」），
  經 `.meta.json` 的 `page_schema.first_screen` 給 APP，app.js 不留第二份。
  只**重排**既有句子與燈，不改任何 Datum、不改 ledger。五題的 `FIRST_SCREEN_QUESTIONS` 已刪（兩份並存＝兩個 owner，L16）。
- **單檔頁＝頁首＋十三塊（2026-10-08 使用者：「舊有的資訊非必要的就拿掉，除非是給我看的；給機器看的不用顯示出來」）**
  （⚠ 2026-11-26 被 §6.12 的故事頁框架取代、過渡期住 `#/old/<代號>`；**2026-11-28 使用者「刪」**——畫面與只有它用的函式拿掉，
  需求錨與「吃到多少」兩張圖搬進新版（同日起在講市場多大的那一節，§6.12）；合約 page_schema 照舊。下面是當時的版面，留作紀錄）：
  頁首：公司名下第一行是**「做什麼」**（B0；2026-10-08 使用者：「像 COHR 就寫個 CW DFB 雷射，一目了然」）——
  `webapp.materialize.what_it_does` 組好、APP 照印：敘事宣告的押的層或插槽（`rides`）優先，寫「押在：…」；沒宣告時列圖上它供貨或
  開發的節點（`seats_from_edges`，最多三個＋「等共 N 個」，字母序不是名次）並說敘事還沒宣告——兩個來源在句子裡分開寫（L12）；再一句
  在示意圖的哪一格（位置表，見 §6「示意圖」）；圖這一輪讀不到＝`upstream_unavailable`，不說成「圖上沒有」。接著一行現價與這份判讀產生
  的日期；候選狀態那一行在十三塊之前。**每一頁都用這個版面**——沒有短評的頁，研究要寫的塊印「還沒寫」，
  機械的塊照樣有燈與圖（不再有第二套舊版面）。每塊底下最多一個展開，放這一塊**給人讀的**論證與要核對的數字（展開裡不再套展開）：
  需求傳導＝這條鏈怎麼走（圖的敘述＋claim 引文）、技術鏈＝坐的層現在讀成什麼（節點印名字——層說明標題或圖上的名字，materialize 帶
  `node_names`）、怎麼被定價／押對了夠大嗎／會不會死＝財務三題那一題的「數字與出處」（`tq-<題>` 錨點；首屏三個字點了打開它）、
  錯了怎麼知道＝每條反證的盯法與 48 小時動作（watch 編號只放 title）、接下來看什麼＝時間表與催化劑。
  **拿掉的**（不是收起來）：頁尾「基本數字／憑什麼這樣想／讀圖／錯了怎麼知道」四張卡（內容搬進上面的塊）、「稽核」與「完整細節」兩個大展開
  （結論卡、卡在哪、市場預測原始數字、填得滿表、現價每一格、賭注、研究現況與五軸、readiness、新鮮度與 digest、不是什麼）、每塊的
  「這一塊的格」（填得滿表）。這些給查核用的欄位全部還在 artifact 與 `/api/v1/stocks/<T>`——agent 讀 artifact，不靠畫面判斷。
  第三層的格（AGENTS「首屏的單位是句不是格」）現在住各自那一塊的「數字與出處」：值、來源、日期、口徑、規則；算出那一格的輸入
  印成人話（認得的鍵給中文名、認不得的照原名印、巢狀明細只印筆數）。
- ⚠ **2026-12-10 Phase 9C.6 拆舊**：下面 S3／S5 各段說的畫面在 9C.3 已不畫，9C.6 連物化鍵一起拆——個股 artifact 不再帶
  `price_series`、`price_context`、`page_fill`、`diagrams`、`demand_anchor`、`capture`、`revenue_mix`、`bet_share`、`event_reaction`，
  `.meta.json` 不再帶 `price_series_note` 與 `plain_bet_units`／`plain_priced_in`／`plain_wipeout`（`contracts.py` 那四個常數一起刪）；
  「數字與出處」與 B9 白話段的函式也拆了。產生那些數的 alpha 純函式與 provider 留著（沒有 APP 讀者，交 9D 決定），段落留作歷史。
- **圖表元件（2026-10-08 個股頁 S5b、S5c）**：塊底下的定量圖只畫系統自己的數字——app.js 照抄同一頁 `three_questions` line 的原值：
  B6 參考尺（**整把在一條對數刻度的線上**：細線是整把尺、粗的一段是自家三年倍數的範圍，兩端與中位各一條刻度線，今天一個點，同組中位
  一個菱形畫在同一條線上——只在同口徑時畫；每個記號旁邊直接寫它是什麼，標籤會撞就換一列；2026-10-08 使用者兩輪回饋：舊版「最高貼在
  右緣」、同組中位不在線上、最高最低沒有線）＋股價走勢、B3 營收柱（`in_numbers_series` 最後 12 期，幣別跟著序列走——
  `alpha/three_questions.py::_series_currency`，混幣別就不寫單一幣別；使用者：「對我來說都是營收，一起看最好」——從 B7 搬到營收從哪來，
  「出現在數字裡了嗎」的數字與出處跟著搬）。**柱狀圖共用一個畫法**（`barChart`：B2 錨、吃到多少、B3 營收）：左上是軸名與單位、左邊刻度，
  圖下不放說明字（使用者：「直接用 Y 軸…然後標量就好了，下面那一坨小字不用」）——可知日、推算的是哪幾家、代理說明在那一塊的展開；
  所有圖照內容欄的寬 1:1 出圖（`chartWidth()`，電腦上不縮在左邊；schema 規則 8、9）。座標、刻度與顯示單位的換算住圖表 helper
  （`barChart`／`barTicks`／`scaleFor`，只換座標與單位、不產生新的數），前端守門測試照舊禁止 brief 區做算術。
  B9 會不會死：燈列上方一段白話（`briefing/analyst_view/contracts.py::PLAIN_WIPEOUT` → `.meta.json`：四盞各問什麼、稀釋與 going concern
  是什麼、四種顏色）；每盞的理由句是 `alpha/wipeout.py` 的白話句（判色規則與輸入不變）。
  B4 示意圖見 §6 層說明之後的「示意圖」。
  **需求錨序列（2026-10-08 個股頁 S3a；B2「錨的變化」）**：A2 投影，`alpha/providers/demand_anchor.py` 取數（設定檔、名冊、
  Engine C）、`alpha/demand_anchor.py` 組（純函式——alpha 核心不碰外部世界），照 `config/demand_anchor_series.json`
  （需求錨節點 → 序列的字彙；日後加一列就能補）。原料是 Engine C `fundamental_history`：`capex_quarter`／`capex_annual`
  （現金資本支出，`CAPEX_TAGS`；季報的現金流量是**年初累計**，單季＝累計差分 Q2＝6M−Q1、Q3＝9M−6M、Q4＝FY−9M，標 `derived`、
  `filed` 取兩份較晚的；年度只認年報裡的會計年度——季報的近 12 個月欄不存）與 NVIDIA 的 `revenue_quarter`。加總型（雲端四大）
  **每一家同一曆季都申報了**才有那一季、缺誰照寫；可知日＝每家最早申報日取最晚、版本日另記（INV-6）；會計季（NVIDIA）走單一型、
  不與曆季相加；幣別不換算。期間長度與曆季差超過 5 天（14 週的季多一週）或沒有起始日、同一家兩個會計期對到同一季——那一家那一季
  不加總、寫原因（`alpha/demand_anchor.py::period_length_problem`，與「吃到多少」同一條；S3 R2 C2／N6）。
  一頁走到哪幾個錨照候選輸入 `bets.anchors`（結構表逐列錨，與「是不是新賭注」同一份）；
  缺席分三種：這一輪沒讀到／走不到錨／題材沒宣告序列。materialize 一輪載入一次，payload 帶 `demand_anchor`，頁外輸入
  `@demand_anchor` 餵填得滿表。
  **吃到多少（2026-10-08 個股頁 S3b；B2）**：公司同一曆季的營收（換美元）÷ 當季錨（加總型那一條），呈現成「每 10 億美元的錨對應
  它多少美元營收」——`alpha/providers/capture.py` 取數、`alpha/capture.py` 算（純函式）。營收路從資料判：有台股月營收就三個月
  都公告才成一季（可知日＝第三個月的法定期限），否則 EDGAR 季營收、期末不在曆季末 ±10 天內、期間長度與曆季差超過 5 天
  （14 週的季）、沒有起始日或兩期對到同一季就缺席（會計季錯位**不估**）。
  換匯用**季均價**（流量用整季平均，不用季末一天）：Engine C `fx_history`（FRED 的聯準會 H.10 日序列，`engine_c.history_backfill`
  的 ②b 增量順帶抓；抓哪些幣別從營收序列導出，`FX_SERIES` 只是可抓清單），讀取只收「觀測日 + 10 天 ≤ T」（H.10 每週一公布前一週，
  週一是聯邦假日延到週二＝+8 天，再留兩天；S3 R2 C1——原本的 7 天不是上界）；
  季均價要整季頭尾都有報價。可知日＝營收、錨、匯率三者最晚，as-of T 時還不可知的那一季不算（INV-6）。**手機量測（S5c）**：`?selfcheck=1&w=390`（加 `&open=1` 先打開每個展開再量）讓 app.js 量整頁溢出與 SVG 字疊字，結果寫進隱藏的
  `#selfcheck` 由 headless Edge 讀（Edge 最小視窗約 496px，390 用根寬度模擬）；只在帶參數時跑、不連網。
  **路徑上各層（2026-10-09 個股頁 S3c；B2；使用者 ①A ②A）**：錢從需求錨往下走到它坐的層，每一節一行年增或具名缺席——
  `alpha/path_layers.py`（純函式）＋`alpha/providers/path_layers.py`（取數，一輪 materialize 每一層、每一家公司各算一次）。
  路徑＝結構表 `chain`：鏈經過本公司就截在它之前、供貨邊收整條、不經過本公司的依賴／受限邊不收（那是它的上游，照計數）。
  每一節：錨＝照抄 B2「錨的變化」的最新年增；層與產品＝**研究宣告的代表公司**同一曆季營收換美元加總的年增，**只算那一季與去年同季都有值、
  已可知的那幾家**（固定成分，印「代表公司 n/N 家」，其餘逐家寫缺什麼）；公司節點（co:）＝它自己的整家營收、自己的季（比去年同一季、
  14 週的季不比），必印「整家公司營收（含不走這條路的業務）」。取數與換匯沿用「吃到多少」（`company_quarters`、`fx_tables`、
  `usd_quarter`——同一個 owner）。只有錨那一節有值不算「有值」（否則恆亮，L14-4）；回看整格 point_in_time_unavailable。
  **層代表公司宣告**（`alpha/layer_rep` 契約＋`alpha/providers/layer_reps.py`，ledger `library/private/alpha/layer_representatives/`，
  CLI `python -m alpha layer-reps`）：A3 研究判斷、append-only、不入圖；一筆＝一層完整的代表公司清單（`company_id`、口徑
  whole_company／segment——分部名稱要逐字出現在帶出處的引文裡、`why`、出處沿用層說明的 Citation 與同一支核對 `verify_refs`）；
  寫入端擋名冊沒有的公司、指不回去的出處、分岔的取代鏈，以及**同一家同口徑代表兩層**（同一份營收算進兩層）。as-of 只看那天以前寫的。
  另一本 ledger 而不放進層說明紀錄：路徑上最常經過的層還沒有層說明、而層說明換版會收掉該層所有主張 watch（個股頁 plan Amendment G）。
  代表公司不是「份額（現在）」的同階段同業（L12）。心跳段 2 多一行「層代表公司宣告 N 份｜過重看日 M」。
  「同層各家變化」（每家最近一季年增）依使用者 ①A 從頁面合約拿掉（`stock-page-schema/1.1`）。
  **營收從哪來（2026-10-14 個股頁 S3d 第一段；B3）**：Engine C `manual_observations` 已有的研究觀測接上頁——分部／產品線營收占比
  （一塊一列：名字、長度＝占比的條、百分比，括號是前一次；只畫頂層 0..1 的數值鍵，`total*` 與 `_` 開頭的鍵照列「沒畫」）、客戶集中度與
  backlog（多數是研究寫的文字：先印第一句，全文與出處在 B3「數字與出處」）。`alpha/revenue_mix.py`（純函式）＋`alpha/providers/revenue_mix.py`
  （只取生效那一筆、同一觀測期兩筆生效不挑一個；as-of 只看那天以前記錄的）。頁面合約 1.2：B3「產品、地區、客戶比例」「backlog 與長約」讀
  `@revenue_mix`／`@backlog`。
  **台股年報地區別（2026-10-14 S3d 第二段）**：`engine_c/tw_region_revenue.py`（可重建 ETL 表 `tw_region_revenue_observations`，一列＝一份年報的
  抽取結果）從 MOPS 年度財報（合併，沒有才個別；修訂本取代原始版）附註「地區別資訊」抽每一年各地區的營收。IFRS 8 的地區別只在年報有
  （季報 0 份）。**營收那一欄不靠欄位順序認**：一塊表格裡合計最接近那一年月營收十二個月加總（≤0.3%）的那一欄才是營收、各地區要加得起來、
  同一欄對得上兩年就不收、「其他」以外的標籤一半以上要是地名、同一塊有一欄加不起來整塊不收；「地區別資訊」出現幾次看幾次（欣興的收入附註先有
  一張轉置表）。**依什麼分地區照年報原文標**（封閉字彙 `revenue_basis`＋原文句）：12 家試抽 6 家寫客戶所在地、高力寫「依營運地點區分」、
  5 家那一節沒寫——頁上寫出來，不一律當客戶所在地（L11-1）。可知日＝MOPS 上傳日（解析不到才用法定期限 3/31）。讀取端
  `alpha/providers/revenue_mix.py::_regions` 只給台股、與人工分部占比分開放（`regions` 不混進 `shares`，L12：一邊有值不讓另一邊的缺席消失）；
  前端用同一個占比框加一行歸屬基準。互動式入口（與月營收、季報股數同性質）＋心跳一行（有值幾檔、最新年度、沒收的、落後法定期限）。
  17 檔名冊台股 17/17 有值（2026-10-14）。
  **押的那一塊（同日；B3「押的那一塊占營收多少」）**：`alpha/revenue_mix.py::bet_share`——敘事押的層（只認 rides，圖上坐的節點不是押注）×
  層代表公司宣告（as-of 那天的現行）× 分部占比：宣告用某個分部代表，就印那個分部在**最新一次**分部占比的占比（名稱逐字對得上才算、不拿
  舊的一次湊、不拿產品線占比湊）；宣告用全公司營收＝整家公司；對不上照寫哪一段沒有。頁面合約 1.3：讀 `@bet_share`。
  **事件之後跟組比（2026-10-14 個股頁 S3e；B5「相對同組的 1／5／20 日反應」；使用者選事件來源 A）**：`alpha/event_reaction.py`（純函式）
  ＋`alpha/providers/event_reaction.py`（取數）。事件＝研究自己說過會改變信心的事：這一檔名下醒過的等待（歸屬與候選板同一支
  `attributed_watches`）裡**研究定的日子到了**、**條件判定觸及**（用叫醒它那則新聞的發布日）、**公司自己的申報到了**，＋thesis 已過的
  **確定**檢核點；AI 標旗還沒判定、判定沒觸及、其他醒法、估計日期的檢核點照數寫出來、不算（實測一則穩懋法說會公告標旗了六家公司的
  同一個條件，判定沒觸及）。反應：基準＝事件日之前最後一個收盤、第 n 日＝事件日當天起本檔第 n 個交易日（調整後收盤）、相對＝本檔
  − 組員平均（組員各取事件日前最後一個收盤與第 n 日那天以前最後一個收盤；過半才算）；還沒滿 n 日寫「還沒滿」。as-of 只看那天以前
  已經醒的。頁面合約 1.4：B5 讀 `@event_reaction`（至少一個窗算得出相對報酬的事件才算有值）。不排序、不上色。
  已知限制（照記、不排程——指不出真實案例）：事件日只到「日」——盤後才公布的事，事件日當天的收盤其實還在事件前，1 日窗會低估
  （5／20 日窗幾乎不受影響）；跨時區的新聞發布日同理。
  **三題③拆成兩行（同日）**：`in_numbers_series` 只放營收序列（月營收／EDGAR 季／20-F 年度），占比序列住 `in_numbers_mix_series`——以前占比
  序列有兩點就佔掉營收那一格，頁首「最近營收年增」與 B3 營收柱讀到的其實是占比（ATS.VI、IQE.L、SOI.PA）。敘事 placeholder 同步拆開：
  `{in_numbers_latest}` 只填營收年增，占比填 `{in_numbers_mix_latest}`／`{in_numbers_mix_as_of}`；寫入端補一條「答 yes／no 時引用的那個要有值」
  （以前靠占比填進年增那一格避免印「（尚無）」，L15 的放行與收緊同時發生）；候選板「出現在數字裡」任一行有值就算量得到。
- **是不是新賭注（同上，使用者 A3）**：候選推導多一格 `shared_bet`——這一檔和每一檔**持有的 alpha 檔**（`held_index`）共用的需求錨與
  層／插槽，依 ticker 字母列，**不打分、不排序、不加權、不進候選狀態前提**。需求錨只取結構表逐列的 `demand_anchor`／`anchor_basis`
  （唯一來源；materialize 讀**同一輪** `--structure-table` 寫下的 artifact——`webapp/materialize.py::bet_structure`，不另開連線重算），
  錨的來處跟著值走（任一邊是退回公司才走到的標「公司層」）；總錨（`config/sector_anchors.json` 的 `umbrella_anchors`，結構表只在走不到
  任何具體錨時才落到它）比對時展開：序列全部落在總錨序列裡的具體錨也算押總錨（`alpha.demand_anchor.umbrella_cover`），有共用的具體錨就只印具體的
  （failure log #190：否則錨名更正會讓 POWL 和持有的 SIVE 那一句消失）；層與插槽取 `alpha/providers/structure_readings.py::seats_from_edges`
  （讀圖面板同一個函式）。比對索引在 `candidate_context` 一次建好（`bet_index`），候選板與個股頁同一個 `derive_row`。缺席由產生端宣告：
  Sheet 讀不到＝持有判定暫停（`upstream_unavailable`，不是「沒有共用」）；結構表讀不到＝需求錨這半邊沒比、層照比；走不到任何需求錨照實寫。
  欄位名不帶部位語彙（個股頁的 key 掃描：`held`、`holdings` 不得當欄位名）——「持有」只以 `state` 的值出現，與候選狀態同一個字。
- **故事層與依據層（2026-10-29 個股頁 B；使用者看手機：「理由太冗長看不完」、同時「還是很 appreciate 這種說故事的方式」）**：
  首屏印**故事**，敘事那一格原文降為**依據**，收進那一塊唯一的展開——兩種讀者（拿手機的人／查核的人）不再搶同一個句子（L12）。
  故事是另一本 append-only ledger（`library/private/alpha/stories.jsonl`，`alpha/providers/stories.py`；規則 `alpha/narrative/story.py`），
  **一筆對一版敘事（`brief_id`）**：七格各一句、只有故事的兩格（`revenue` 營收從哪來、`events` 最近發生什麼——自帶 `library/raw/` 引用，
  page schema 以 `story_slots` 宣告、每格放一次、必須有 `pending` 退路）、候選理由一句（≤80 字）與缺 X 的短標（≤6 字，只有缺 X 寫）——個股頁照抄：落「缺 X」組印短標、落「不要」組印理由那一句（只在落那一組時給，L12）；首頁名單（9C.3g 起）只印缺 X 的短標（候選列的 `light`），理由那一句不上首頁。
  寫入端擋：每格 ≤160 字、完整日期與「M 月 D 日」、相對年、內部 id、系統詞、英文長串、長引文、禁字表、會填出日期的 placeholder
  （含 `when` 的 `{next_checkpoint_date}`——它填名冊上最近的未來催化劑日，日子一過就變「（尚無）」，2026-10-29 收緊）、沒寫截至的股價走勢（每一格；同一句要有月份粒度的截至，起點與回到的月份不算——`contracts.undated_price_move_claims`，2026-11-19）。read model 以 `story_at(brief_id, as_of=)` 取（INV-6：as-of 視角只看那時已寫的），builder 只在故事對的
  是**現行那一版**時出 `story:<格>` Datum（依據格的引用照抄、`dependencies.basis_line` 指回依據）；compose 與敘事格同一個面板
  （role `brief`）。**敘事換版，舊故事就不算數**：首屏退回印依據、⑤「故事還沒寫」多一檔（`engine_b/todo_ledger.py` 的 `todo.story`，
  與 `python -m alpha stories --gaps` 同一個判定 `story_gaps`；涵蓋登記表從 `STORY_GAP_KINDS` 列舉）——過期是會自己出現的計數，
  不是要人記得的事（L14）。它不 gate 任何東西、不寫 watch、不改候選狀態。寫法守則（擋不到的那四條＋前後對照）住
  `skills/research-drain/SKILL.md`「段『故事』」。查證：`python -m alpha stories --gaps`。
- **逐句核對與事實句錨點（2026-11-12、11-13；failure log #163）**：兩本 append-only 收據，都不 gate、不改候選狀態、不寫 watch。
  核對紀錄 `library/private/alpha/fact_checks.jsonl`（`alpha/providers/fact_checks.py`；規則 `alpha/narrative/fact_check.py`）一筆對
  一版敘事＋它的故事——工具在那一格的整份引用裡**猜**對得上的行（命中率約 13%）。錨點紀錄 `library/private/alpha/fact_anchors.jsonl`
  （`alpha/providers/fact_anchors.py`；規則 `alpha/narrative/anchors.py`）**一列一個事實**：句子指紋（公司＋正規化的句子，**不含引用**，
  同一句換版照對得到）、引用與原文、選填衍生數字。引用兩種依據：一手（`library/raw`、圖的來源文件；寫入端驗逐字、拒收我們自己寫的字）
  或自家紀錄（使用者 11-13「自家句 A」——讀圖逐字、判讀文字也收；authority 的 quote 宣告這句哪幾個數靠它，不驗逐字），
  計數分開印「一手 X、自家 Y」，⑤ 兩種都算綁了。`brief-check` 對綁了錨點的句子另比它自己那一段（多比保留語氣、分數與衍生數字、
  同語言的詞；只綁 authority 的只核它宣告以外的數），與猜行分開印。事實句的定義只有一份
  （`fact_check.sentence_claims(...).is_fact`）。⑤「敘事還沒逐句核對」與「事實句還沒錨點」（只管已持有與宣告可開）各是同名 `--gaps`
  的同一個判定。敘事格式不因錨點升版（使用者 11-13 ①）。查證：`python -m alpha brief-anchor --gaps`。
- **賭注句與對帳日曆（A0，2026-11-22；使用者定 1b／2B／3b，提案 `docs/brainstorms/2026-11-22-a0-bet-line-proposal.md`）**：
  一檔一句四格——押什麼｜翻倍要哪個營業數字｜下一個對帳日｜認錯看哪一條。**寫的人只寫三個鍵**：故事紀錄的選填鍵
  `bet = {stake, doubling, disproof}`（`disproof`＝這一版敘事 `disproof[]` 的序號，從 1 起）。規則住 `alpha/narrative/story.py`：
  `bet_problems`（不收任何佔位字——這一句也印在沒有值表的地方；不收價格與報酬的字；序號要落在這一版敘事裡）與 `doubling_kind`
  （數字／無法量／還沒寫成數字，機械分，只是標籤）。沒有 `bet` 的故事 `story_id` 不變；寫入口
  `python -m alpha stories --add spec.json --bet-only`（故事其他格一個字不動）。**其餘的每次物化重算**（`alpha/bet_line.py`，純函式）：
  押哪一層照抄敘事 `rides[]`；下一個對帳日讀「什麼時候知道」那一格自己寫到的日子（`alpha/narrative/checkpoints.py::reckoning_days`
  ——只認帶年份的，或寫得出確切月日且落在寫下那天之後 `YEARLESS_AHEAD_DAYS` 天內的；**那一句原文永遠跟著印**，讀的人看得出它在講
  什麼）與名冊的檢核點；認錯那一條由序號解析到反證的 watch（`engine_b/disproof.py::disproof_pointers`）。候選列多兩個加法欄
  `bet_line`、`check_calendar`（`alpha/providers/candidates.py::derive_row` 的外包層；候選板與個股頁同一個推導）。**欠賭注句的只有
  可開與已持有**（`BET_GROUPS`＝加碼條件那一組）；敘事換版＝過期。畫面三處：個股頁 B13（論點段最前）、依層頁每檔印那幾句、首頁
  「接下來會揭曉」（預設攤開 `CALENDAR_DAYS` 天、可展開到 `CALENDAR_MAX_DAYS` 天，每列標種類；重看日照舊列、對帳日過了就不列）。
  ⑤ 多三格 `todo.bet_line`／`todo.bet_vague`／`todo.no_check_day`——**不在進展格**（清掉它不讓任何一檔離決定更近，不推 drain；
  整批寫 2026-11-28 使用者放行，當天照現行敘事寫完 24 檔、三格歸零；「無法量」印成現況、不算待做）。它不 gate、不改候選狀態、不排序、不寫 watch、不寫目標價。已知漏：只寫「年初」「2–3 月」的日子讀不出來。
  寫法守則住 `skills/research-drain/SKILL.md`「段『賭注句』」。查證：`python -m pytest tests/test_bet_line.py`；現況讀短版 ⑤ 那三格。
- **淺寫頁首（2026-11-27；使用者看沒做深的個股頁「我看不懂、不知道要不要做深」→ 選「走2」）**：還沒做深的檔先有一段頁首——
  故事紀錄的另一個選填鍵 `hero = {title, paragraphs}`（標題 ≤40 字、3–4 段、每段 ≤160 字），**只用帳上已有的敘事與證據寫、
  不對外蒐證、不看價格**；每句句尾帶來源等級標記〔自述／買方／第三方／推一步／網路〕（故事頁同一份封閉字彙），標題不帶。
  規則住 `alpha/narrative/story.py::hero_problems`（每段照跑故事格那一套擋字，再加每句有標記、標記在字彙裡、不收佔位字）。
  跟賭注句同一條路：沒有 `hero` 的故事 `story_id` 不變；寫入口 `python -m alpha stories --add spec.json --hero-only`（其他格與
  賭注句一字不動）；改故事任何字卻沒帶上現行那一筆已有的 `bet`／`hero` 就拒收（不帶＝拿掉）。逐句核對把頁首的句子一起核
  （`story:hero`）。**欠頁首的只有可開與已持有、而且還沒有故事頁的**（`hero_gaps`；有故事頁的＝終局、沒有現行故事的落
  「故事還沒寫」）；⑤ 多一格 `todo.hero`「頁首還沒寫」，與 `python -m alpha stories --hero-gaps` 同一個判定，讀不到候選板或持股
  印「未讀到」不印 0。敘事換版＝頁首跟故事一起過期。畫面只在「這一檔還沒做深」那一支、短故事之前，標「淺寫」；
  它不 gate、不改候選狀態、不排序、不寫 watch。寫法住 `skills/stock-story/SKILL.md`「淺寫頁首」。
  查證：`python -m pytest tests/test_story_hero.py`；現況讀短版 ⑤「頁首還沒寫」。

**為什麼數字用 placeholder：** session 打的數字會過期、會錯、會與 authority 不一致；placeholder 讓句子永遠
讀到 materialize 當下的值，而且填不到時那一格自己現形（`partial`＋理由），不是留白。
**為什麼禁字表在型別層：** 首屏是投資人的；「白話別名」那次是把欄位翻成中文，欄位還在——這次是欄位不上首屏。
**套件叫 `narrative` 不叫 `brief`：** `alpha/brief.py` 已是 daily brief 的渲染模組。

### 6.12 個股頁：故事，系統現值拆進各節（2026-11-26 Phase 8；取代 2026-09-15 的三層）

**判準一句話：個股的消費單位是一頁故事（AGENTS「消費契約」）；系統自己知道的由程式填，不手抄——而且填在故事裡講同一件事的那一節，
不另成一節**（2026-11-28 使用者：「系統裡的它就是報告內容啊 你為何一直要把他們綁在一起 變成一段不知道為什麼突然出現的一坨文字？」）。
plan：[`docs/plans/2026-11-26-001-feat-phase8-story-page-app-plan.md`](plans/2026-11-26-001-feat-phase8-story-page-app-plan.md)；
寫法住 `skills/stock-story`（呈現）與 `skills/detective`（蒐證、落帳），命令順序住 OPERATIONS「做深一檔與故事頁」。

**每一檔同一個骨架**（2026-12-09 使用者讀①：「點進去每一檔都長得太不一樣了…要不要全部都先換成短版？」；Phase 9C plan 修訂 A8；
AGENTS「個股頁每一檔同一個骨架」）——做深與沒做深只差最下面那一塊：

| 段 | 個股頁（`renderDetail` → 頂端 → `stockPage` → `shortPage` → 長版） |
|---|---|
| 頂端（每一檔） | 頁首 → **價格**（`priceTopBlock`：整寬走勢圖＋現價、收盤日、當日漲跌；三個區間按鈕切換、預設一年；區間高低取自畫線的還原收盤、標籤寫明「還原」；**一頁只有這一個現價**）→ **一行狀態**（`statusLine`：敘事狀態燈、候選狀態與理由）→ **燈一排**（`lampLine`：每盞一個點＋兩個字，字取 `alpha.wipeout.LANE_SHORT_NAMES`；不是綠的那幾盞各一句、沒查到的寫「不是沒事」；**全頁只有這一份燈**） |
| 短版（每一檔，`shortPage`） | 短故事三句（押什麼／翻倍要什麼／認錯看什麼，`betLines`；沒有敘事時印規則那一句＋坐的層）→ **三條線一列**（`priceRow`：「現價買了什麼、還沒買的要什麼」——卡的 `summary` 照印：① 低谷約現價幾倍、② 現價要的營收＝明年〔哪個會計年度、到哪天〕共識營收的幾倍、③ 每個做滿情境的倍數＋它要的營收與淨利率和明年共識、卡上財報最高那一年並排；字由 `alpha.three_lines_page.card_summary` 物化時排好，前端不組字不算數；沒有卡／讀不到／這一輪沒算＝一句；做深頁一顆按鈕捲到長版裡卡的第一塊，沒做深頁把卡的幾塊收在一個展開）→ 快篩（`screenBlock`：每格值＋一句白話〔`alpha.three_lines.SCREEN_PLAIN`〕，公式口徑在滑過的提示；缺席印缺席的中文；現價那一格不印）→ 在等什麼（確認條件、反證、每條反證的展開；**全頁只有這一份**） |
| 長版（有現行故事頁） | 「長版故事」→ 版本一行（寫於哪天、清單版本、看過誰的股價、股價圖畫到哪天；過期一條橫幅）→ 故事片段：系統的幾樣接在講同一件事的那一節後面（見下表）、片段的 `#system` 空位用不到就拿掉、`#system-gap` 不上頁（研究要補的洞，留在故事頁的帳與待做清單；使用者讀①：「這一段想表達什麼」）；每個 `data-wait` 後面加等待徽章（照等待 registry：已登記・哪天醒來重看／還沒登記） |
| 長版（沒有） | 「長版故事：還沒做深」→ 淺寫頁首（有寫才印；§6.11「淺寫頁首」）；連淺寫都沒有＝一句「上面的短版就是這一檔目前寫到的全部」 |
| 長版（有、但這一輪讀不到） | 「故事頁讀不到：原因」（不說還沒做深）——整份物化檔照寫 |

- **頁首**顯示公司、業務、故事日與收盤日。唯一的「我要看這檔」用現有資料組提示。長版可在獨立成篇的章節加 `read-first`，前端把原節移到摘要後，按原順序展開閱讀，未標記的頁面保留原序。
- **系統現值放在哪（只有做深的頁）：只有一張表**（`app.js` 的 `SYSTEM_PLACES`；元件 `systemPieces`＋`cardPieces`，都只沿用現有元件、
  不新算任何數）。灰框標「系統資料 · 依各欄日期」（`liveBox`）。長版按原標題摺疊，從估值摘要跳往計算依據時會打開對應章節。
  表上那一節不存在（選填的節、舊片段）就放進「回頭看」那一節，表外的項目接在最後——不丟（INV-3）。卡的四塊接哪一節只有一份
  （`alpha.three_lines_page.CARD_BLOCK_PLACES`，L16；表上的 card 列照它、測試釘住），每塊一個灰底框、上面印塊名。

  | 項目 | 長版故事（片段的節） |
  |---|---|
  | 和持有的檔押同一個需求 | 第 3 題（它在賭哪一種） |
  | 三條線賠率卡・照當天的價格現算（卡頭、這張卡的缺口、①③ 尺、② 營收階梯） | 第 6 題（市場多大） |
  | 押的那一層讀成什麼（`rideReadingLine`；一行、層名連到圖頁） | 第 7 題（缺不缺），在卡的那一塊前面 |
  | 三條線賠率卡・供給時鐘 | 第 7 題 |
  | 三條線賠率卡・財報三陷阱：訂單 | 第 8 題 |
  | 三條線賠率卡・財報三陷阱：現金與股權、週期高峰利潤 | 第 12 題（什麼會讓夢醒） |

  候選狀態、燈、確認條件與反證只在每一檔共用的頂端與短版，不在故事裡重印（同一件事全頁一次）。
  **9C.3 起不再畫、9C.6（2026-12-10）函式與物化鍵一起拆掉**（名單在 `tests/test_webapp_static_js.py::RETIRED_IN_9C6`，
  同一檔守它們不再回來；物化端拆的鍵見 `webapp/materialize.py::materialize_view` 的 9C.6 註記）：
  示意圖、錢怎麼走到它、需求錨與吃到多少、出現在數字裡了嗎＋營收從哪來、已定價嗎＋參考尺與倍數、舊的股價圖、事件與影響多大、時間表、
  坐的層的展開與名詞、四盞燈的全句與數字、和系統對不上的、三條線卡一行（`cardHeadLine`，已刪——頂端的三條線一列取代）。
  「已定價嗎」「出現在數字裡了嗎」改由三條線一列與快篩回答；敘事那一格 12-09 實查每一份都還是 9A 退役的自家三年百分位尺，所以不上頂端——
  同日修訂 A9 從寫入端拆掉（⑮ 拒收舊尺記號、起始門只看卡、`own_history_at` 回算刪除），舊敘事照讀、由 ⑤ 被動格計數，換版時照卡寫。
  演變：11-26 一整塊接在故事最後（`systemBlock`）→ 11-28 上午瘦身成故事的一節（`storySystemBlock`）→ 同日下午使用者說還是「一坨」，
  拆進各節 → 12-09 Phase 9C Step 9C.3 收成七樣＋頂端 → 同日讀①後改成每一檔同一個骨架、長版只留上表六列（這一版）。
- **舊版個股頁**（§6.11 的「頁首＋十三塊」，`briefCard`；過渡期住 `#/old/<代號>`）**2026-11-28 使用者「刪」**：頁尾連結與只有它用的
  函式拿掉；存著的舊連結轉到新版個股頁（`route`）。只在舊版的五樣：需求錨四張圖、吃到多少（搬進新版，現在在講市場多大的那一節）、各格依據的原文、
  塊標題當目錄（使用者 11-27「原文其實我不太看」「目錄重構後應該也沒用了」，拿掉）、會不會死的一行總結（11-27 已加回）。

**故事頁的帳**（帳 `alpha/providers/story_pages.py`；純規則 `alpha/narrative/story_page.py`；命令 `python -m alpha story-page`）：

| 件 | 住哪／長什麼樣 |
|---|---|
| 片段 | 一個 `page.html`，根元素 `<article class="story-page">`，節序與 `id` 是契約：`hero` → 十二題（`q1`…`q12`）→ `bet-kind` → `system`（**必須是空的**；APP 把系統現值拆進各節，空位用不到就拿掉）→ `system-gap`（選填，對不上的地方由人寫；2026-12-09 起 APP 不印這一節，留在帳上給研究）→ `self-eval` → `details#sources`。十二題的順序有兩種、由宣告的 `checklist_version` 決定（`section_order`）：`v4` 照一條主線（`MAIN_LINE_IDS`：q1 q2 q3 q4 **q6 q7 q8 q5 q12** q11 q9 q10；2026-12-08 使用者讀富喬試排頁「整個跳來跳去的我有點跟不上」），v2／v3 照題號；物化那一道沒有宣告，兩種都收（帳上的舊頁不因改版從 APP 消失）。id 不因順序改變——APP 的灰框照 id 接（`SYSTEM_PLACES`）、自評照題號。等待 `data-wait="<key>"`、來源等級 `<span class="src" data-src>`（封閉字彙：自述／買方／第三方／推一步／網路）、圖一律行內 SVG |
| 宣告 | 同資料夾的 `page.json`：`ticker`、`brief_id`（寫的當下這一檔的現行敘事）、`checklist_version`、`written_on`、`evidence_pack`、`quote_sources`、`prices_seen`、`price_as_of`、`self_eval`（十二題 `full`／`half`／`none`）、`key_question`、`rides`、`graph_gaps[{text, lead_ids}]`、`waits[{key, kind ∈ disproof／confirm／date, watch_id 或 null}]`、`cold_read`（`{report, restated_ok, asked, asked_outside}` 或 `{skipped}`） |
| 帳 | `library/private/alpha/story_pages.jsonl`，一列一版、只追加；**現行頁＝這家公司的最後一列**。`page_id`＝`sp_`＋（`company_id`、`brief_id`、片段 sha256）的 sha256 前 16 碼；`kind` 是 `page` 或 `rebind`（同一份片段綁到新一版敘事，必附一句差在哪、為什麼還站得住）；另有 `html_sha256`、`html_path`、`visible_chars`、`warnings`、`declaration`、`supersedes_id`。壞行報出來、不靜默跳過（INV-3） |
| 片段原文 | `library/private/story_pages/<代號>/<page_id>.html`，寫入後不改 |
| 白名單 | 只有 `alpha/narrative/story_page.py` 那一份（標籤、屬性、網址規則、svg 的 `title`／`desc` 只放字）；物化經 `write_vocabularies` 寫進 `.meta.json` 的 `story_page`，前端照它重建（L16） |
| 圖 | `alpha/story_kit.py`：`ladder_map`（誰賣給誰）、`maker_grid`（產品 × 誰在做；記號是封閉字彙 `GRID_MARKS`，沒填的格是「不知道」、不當「沒有」）、`supply_clock`（供給時間線；`from`＝從那天起有、`until`＝撐到那天）、`time_bars`（時間長條）、`price_log`（對數股價，`as_of` 之後不畫）——純函式、只用白名單、顏色只用 class、viewBox 寬 360、同樣輸入一字不差；樣式住 `webapp/static/story.css`（頁上 svg 的字一律 12px，字級屬性會被蓋掉——新圖只換行、截斷，不靠縮字） |
| 冷讀包 | `cold-pack` 寫 `coldread/PAGE.txt`（看得到的字；量字數、W 類檢查同一個函式）與 `coldread/PROMPT.md`（提示唯一一份 `COLD_READ_PROMPT`） |

**三道清洗，同一份白名單**：寫入時 `check`（E1–E6 拒收：白名單外的標籤屬性網址、節序、`#system` 有內容、私有網址與本機路徑、宣告與跨帳核對、
冷讀紀錄；W 類照印、記在那一列——v4 的頁另量長度：全頁 4,000–8,000 字、W11 節太長、W12 段太長、W13 一段數字太多，門檻住 `story_page.py`
的常數、規則住 `skills/stock-story`「頁面 v4」；2026-12-09 修訂 A9 加兩條**每一頁都適用**的寫法規則：E7「已反映／已定價」沒寫到哪一年、
E8 每頁都一樣的話〔單頁：解釋四格是什麼的句子；跨頁：正文句和另外兩份以上別家現行頁逐字一樣——`alpha/providers/story_pages.py::other_page_sentences`
讀同一個根底下的帳；帳有壞行或讀不到＝W14「沒核」，不當通過〕；出處、系統、和系統對不上的三節與圖上的字不比）→ 物化再檢查一次（E1–E4；不過＝`story_page.absence`）→ 前端 `DOMParser` 照 `.meta.json` 重建節點
（HTML 用 `createElement`、SVG 用 `createElementNS`，白名單外的丟掉並在主控台記一筆；不用 `innerHTML`）。安全標頭（CSP）不放寬。
物化讀現行頁 → 個股物化檔多一格 `story_page`（`page_id`、`brief_id`、`current_brief_id`、`stale`、`html`、`waits[]` 帶 registry 狀態、`gaps[]`、
`rides`、`since`…）；沒有故事頁＝`null`。

⚠ 2026-12-09（Phase 9C 修訂 A11 Step 9C.3g）：**書架的畫面拿掉**、併進首頁名單——「寫於／現行版／寫之後沒有新東西」不再印給人看，
「寫之後」那幾行只剩名單列上一個「有新事」的燈（§6.9「照顧得來的才上頁」）。2026-12-10 Phase 9C.6：API 的 `story_shelf` 鍵、
`webapp.api._story_shelf` 與前端 `renderStoryShelf` 拆掉；物化端 `webapp/story_shelf.py` 照留（名單的「有新事」燈讀它的 `lines`）。
下面這段是書架當時的設計，留作歷史。

**故事頁書架**（2026-12-04 使用者「有做深的需要再app上列到前面？ 然後是不是也要標有沒有過時？」→「APP 照做」；物化端 `webapp/story_shelf.py`、
API 照抄與排序 `webapp.api._story_shelf`、前端 `renderStoryShelf`）：首頁大盤那一行下面一格，只列有故事頁的檔，照寫於、現行版新到舊——
**閱讀順序不是推薦**，下面的候選清單照字母、組序不動。每檔一列：名字｜代號｜候選狀態｜寫於（現行版是另一天才印）＋「寫之後」幾行：

- **寫之後**＝在現行版收進帳之後、指得回帳上編號的事（`story_page.since.items`；對版也算基準——對版就是讀過新敘事、頁還站得住）：
  敘事換版（現行敘事 id）、新一手入庫（`library/raw` 檔名對名冊，#138 那一套；入庫時刻＝檔案修改時間與 git 第一次加入**取早的**——
  研究 session 先存檔、寫頁、最後才 commit）、這家公司的等待判碰到（`judgment`）或醒來還沒判（`fired`；**超過三條收成一行計數**——
  2026-12-08 使用者：「現在的APP首頁，被故事頁塞滿了」，COHR 一份 8-K 一次叫醒 62 條、一條一行；判碰到的照舊逐條）、對帳日過了（候選列的 `check_past`：
  何時格的日子、名冊檢核點、反證與加碼條件的到期——與 `check_calendar` 同一份輸入、今天以前的那幾天，只呈現）。
- **現在的狀態**兩行、照抄：押的那一層讀圖要重讀（讀圖面板 `needs_reread`，只看故事宣告的 `rides`）、敘事該重寫 N（卡片 `rewrite`）。
- 不用天數判過時（天數會恆亮，L14-4）；讀不到的來源印「沒比到：…」、不壓成沒有（L16）；全空印「寫之後沒有新東西」。
  候選狀態「寫之後變了」印不出來：帳沒記寫的時候是哪個狀態——印現在的狀態，不冒充變化。
- overview 的 `story` 是呈現用：不進新鮮度身分；讀不到的故事頁（`{absence}`）不上書架，個股頁那一塊照樣說讀不到。

**對帳三種**（封閉字彙 `STORY_PAGE_GAP_KINDS`；判定只有 `gaps_now` 一份，`story-page gaps`、待做清單 ⑤「故事頁該對版」（`todo.story_page`）、
物化的 `story_page.gaps` 照用）：`stale`（現行頁的 `brief_id` ≠ 現行敘事 → 頁上講的沒變就 `rebind`，變了小修再 `add`）／
`unregistered_wait`（`waits` 有 `watch_id` 是 null → 登記等待再 `add`）／`ride_mismatch`（`rides` 不在現行敘事押的單位，或 `graph_gaps`
沒有 `lead_ids` → 敘事換版改押，或登記成線索）。三種都是互動 session 自己清得掉的——圖上缺的那一層只要求登記成線索、不要求入圖，
否則這一格會恆亮（L14④，未量測的機制不得享有默認信任——恆亮的計數器沒有鑑別力）。帳讀不到＝「未讀到」，不是 0。

**它不是 authority**：故事頁的帳不決定候選狀態、不擋任何別的寫入、不入圖、不鑄 pq2、不寫 watch、不動 thesis；四個人工 gate 不動。
寫故事頁可由使用者點名，也可由排程研究在守門完成後有限啟動（2026-12-17）。原有故事仍可照舊對版。
`engine_b.auto_deep` 用既有 directed:deep_dive 登記，週一到週日最多兩次排程新開，每日最多一次，和原含手動的提醒分開。
卡須對著當時的敘事，卡寫完後更新已定價、寫短故事，長故事對最終敘事。寫卡與交頁各驗排程身分、當輪持鎖、試跑與本輪同檔登記。
`crons.research_delivery` 在短版頂端投影上次寄送後的狀態、追查、可讀故事與待核問題。改寫摘要不推導狀態，不動人工 gate。
同一個投影把本期新查核與原先卡點放在一起。研究回看包含未完成個股頁、起始條件未過與無現行敘事的公司。初篩疑似相關但正式未觸及的等待，從現行敘事查歸屬，附原判讀與該條條件。拆層已套用的後續題從收據主體查名冊與候選板，不要求子題和母題同名。每週各抽核可開與待重評的一份敘事。沒有新增狀態來源，研究輪沿既有線索、版本與有期等待接手。可做深範圍仍由 `engine_b.auto_deep.eligible` 定義，安靜時輪替短版問題。
2026-12-18 起，`engine_b.attention` 將本機個人關注設定按名冊公司投影到候選板。持股固定核心，明示設定優先於其他預設。其餘已完成的可開列為觀察，中國 A 股預設分區，其餘背景。只改閱讀與提問範圍，研究判斷、個人選擇、關注各自獨立。APP 只讀物化的分區與標籤，追問文字留在研究側。
`crons.focus` 合併同批外部線索對照與雷達，保留未命中的項目。排程研究用原偵探的唯讀關係查詢與原文逐檔核對，在既有 drain_run 留下批次、逐檔影響、原文定位與觀察覆蓋。早報驗批次與引文後節錄，未收齊、未核、來源不全各有提示。這份日報不能成為最新敘事或另一份待辦。估算工作量的重播使用今日名單，不還原歷史持股。
偵探現況包的 SNS 問題獨立存檔，`listed_files` 和核引 reader 均排除它。回溯與遮名包不讀現況 SNS。

#### 舊版的三層與論證段（2026-09-15；畫面已兩度被取代）

① 短評／② 論證／③ 稽核三層的畫面先被 2026-10-08 的「頁首＋十三塊」取代（§6.11，展開裡讀論證段的 `argument:chain`／`risks`／`timeline`），
再被上面的新框架取代；十三塊在過渡期住 `#/old/<代號>`，2026-11-28 刪除。留到今天的是論證段的資料流與三條規則：

| 層 | 讀法 | 內容 | 誰產生文字 |
|---|---|---|---|
| ① 短評 | 20 秒 | 七句＋一把尺＋一顆燈（§6.11） | session 寫、authority 填數字 |
| ② 論證 | 5 分鐘，可長文 | 六段：這條鏈怎麼走／數字怎麼算出來／和市場差在哪／賭注／風險與認錯條件／時間表；段後附研究時寫的長文（假設理由、賭注理由、風險、認錯條件，逐字）與圖裡的 claim 引文（statement、誰說的、哪天） | 算術與圖的敘述＝封閉句型（`alpha/narrative/argument.py`）；判斷＝session 長文照抄 |
| ③ 稽核 | 不是給人讀的 | 原本的六張卡＋完整細節（每格的來源、狀態、算式、敏感度、refresh、限制、警告） | read model 的格 |

```
graph provider.get_narrative_context(company_id, node_ids)   ← 節點 name ＋ Claim.statement／SourceDoc（origin、published_at）
        ▼
builder._argument_section：只選取既有 Datum（chain／risks／disproofs／checkpoints；bridge／comparisons／reverse／payoff 四類已於 2026-09-23 退役）
        │  → alpha.narrative.argument.*_paragraph（格式化與選詞，零算術）
        ▼
ArgumentSection（6 個 Datum：value＝段落；dependencies.long_form／citations）→ AnalystView.argument（optional）
        ▼
APP：沒做深的頁只讀 argument:risks（downsideDetail 在「在等什麼」那一塊；2026-12-09 Phase 9C Step 9C.3 起 chainDetail／timelineDetail
     不再畫、12-10 9C.6 拆掉）；有故事頁的不印——故事的節講過，2026-11-28 瘦身
（2026-09-15 的 briefCard → argumentCard → priceCard → drill「稽核」→ drill「完整細節」已於 2026-10-08 拿掉）
```

**三條規則：** ①句型輸出掃同一張禁字表（`FORBIDDEN_TERMS`），「跳／邊／sub=5／tier」不出現，只講「誰說的、有沒有別人印證」；
②只有公司自己說的連結合成一句並點名為「整條鏈最薄的地方」，有印證的逐條講；③缺料就一句話說缺什麼，不硬寫、不補。
**還沒做：** 清單頁同構（R4）；`EvidenceRef.quote` 仍空——論證層直接查 Claim，不經 evidence index（R3 留待）。

### 6.13 賭注 V1–V2：熟成度、市場承認（2026-09-15；籃子與目標價比較已於 Phase 0 退役）


| 件 | 住哪 | 一句話 |
|---|---|---|
| 熟成度（V1） | `Catalyst.resolves` → builder 的 `catalyst_quantitative_link` | 催化劑指名它裁決哪幾條假設；state＝只看事件日期與 ledger created_at（resolved／due／pending／unlinked），不解析散文 |
| 市場承認了嗎（V2） | `alpha/gap_closure.py` → `expectation_gap.gap_closure`／`consensus_series` | 共識自判斷日以來朝我們移了幾成；起點等於我們的值時 None 不是 0；量測不是訊號。⚠ 2026-09-23：「朝我們移了幾成」的分母（內部 EPS）已退役，`closed_fraction` 恆 `None`（不是 0）；只量共識自判斷日以來的移動 |
| ~~目標價比較（V2）~~ | ~~`implied_return.target_reached`~~ | 2026-09-23 隨估值鏈退役（C 組） |
| 兌現出口（V2b） | `thesis/pending_lifecycle.py::ALLOWED_TRANSITIONS`＋`lifecycle_schedule.is_due` | `realized`：active／watch → realized → retired／revised；恆視為到期。進入由人提案（thesis mutation gate），`target_reached` 只提醒 |
| ~~籃子（V3）~~ | ~~`webapp/basket.py`~~ | 2026-09-22／23 Phase 0 退役（G1）；2026-09-29 Phase 3 Step 3.6 由候選狀態板（`candidates` kind）接手——不是籃子改名：沒有 filter 分數、沒有首選 |

⚠ 2026-09-16 D3：`realized` **降為提醒，不觸發出場**——出場只認反證；lifecycle 字彙不動，改的是它的後果（ROADMAP Phase 5）。

### 6.14 結構讀圖（`query/structure.py`＋`alpha/structure_reading/`，2026-09-17 Q4／Q5）

**瓶頸性不是一條邊。** 圖給的是一堆單邊事實，賭注要的是一個結構判斷，中間原本是空的——
「需求側繞不過、供給側誰都不獨佔」這種話要四條邊一起讀才讀得出來，而每次都要手打十幾條查詢。

| 層 | 誰做 | 可不可以決定去留 |
|---|---|---|
| 圖（事實與 provenance） | 確定性 loader ＋ 人工 gate | — |
| 結構表（`structure_table`；跨檔排序已於 2026-09-23 退役） | 確定性，零 LLM | 不排序、不設門檻、不給首選 |
| **結構讀圖** | `query.structure` 查（零 LLM）＋ 互動 session 讀 | **不可以**——只寫下讀到什麼，不濾、不排、不給尺寸 |
| 賭注／Abstention | 人（或 LLM 起草、人確認） | 不可以 |

**角度是封閉清單**（`ANGLES`）：需求側／供給側／下一層／反向路徑／**開發者與變體**／需求錨可達性。
前五個來自 2026-09-17 那次真的問出答案的四次查詢，不是憑空設計——要加角度前先問
「它在哪一個實際案例裡改變過結論」，答不出來就不要加（L17-4）。第六個（`developers`：指向本節點的 develops／
is_variant_of）2026-10-21 加，答得出來：穩懋、Nokia develops 6 吋 InP、cowos is_variant_of 先進封裝三次入圖都沒讓讀圖 stale
（failure log #87；供給側收 supplies_to 卻不收 develops，L17-3）。它空的時候不進 digest（沒有這類邊的節點 digest 一位元不變）；
升版前寫的讀圖快照沒有這一類，staleness 只把取得日（`CanonicalEdge.first_retrieved`）晚於讀圖日的邊算新增。

**維護靠「存輸入，不存結論」**（`alpha/structure_reading/`，append-only ledger，主鍵是 node 不是 ticker）：
紀錄的主體是**當時那五條查詢回什麼**，判讀只是附帶。存結論沒有用——它不會告訴你什麼時候不再成立。
⚠ 比對的是**查詢結果集**而不是「我讀過哪幾條邊」：最危險的變化是「多了一條我當初沒讀到的邊」，
存邊清單偵測不到，存結果集偵測得到。

```
query.structure <node>  ──result_digest──▶  ledger（sr_*：angles 快照 ＋ kind ＋ 憑什麼 ＋ expires）
        ▲                                              │
        └── webapp materialize --structure-readings ◀──┘   （確定性比對，零 LLM）
                     │
                     ├─▶ state artifact `structure_readings` ─▶ 心跳第 2 段「該重讀 N」
                     └─▶ 走圖第 4 型 `reading_stale`（佇列段 `graph_holes`；2026-09-26 前是 `stale_structure_readings`）
                                   ─▶ research-drain 第三段（互動 session 重讀）
```

**分級（`staleness.py`）**：供給側增減／sub 變動＝`high`；下一層／反向路徑／需求錨＝`normal`；
只有 evidence＝`low`（記錄，不進佇列）。需求錨鏈變了、但兩條鏈都走得到錨且新舊兩個錨掛同一組需求序列（換名或換路）＝`low`
（`anchor_same_money`；序列由呼叫端以 `anchor_series=` 注入，取 `config/demand_anchor_series.json`；failure log #190，使用者 2026-12-04「190 ①」）。**插槽讀圖**的供貨邊 evidence **跨級**變動＝`high`（`supply_evidence`：客戶或第三方第一次具名）；
**同級互換**（rank 相同，例：待判定 ↔ 媒體轉述）＝`low`、detail 註「同級互換」（2026-10-03 Phase 6 Step 6.1）。rank 的唯一 owner 是
`query.bottleneck.EVIDENCE_RANK`，由呼叫端以 `evidence_rank=` 注入（`alpha/` 不 import `query`；`alpha.providers.structure_readings.evidence_rank()`
遞同一個物件），沒有預設；rank 表查不到的標籤照跨級算。⚠ **binary 的 stale 會恆亮，而恆亮＝零鑑別力（L14-4）。**
`documents` 計數在更上游就被擋掉（`EdgeView.key()` 不含它）——它是研究量的函數，
讓它觸發重讀等於讓「我們讀得多」自己製造工作。

**staleness 直接接既有 disproof，不另立通知路徑**：對一個量的賭注來說，「供給側多了一家」
本來就是它的 disproof 條件之一（賭的是產能一時補不上）。系統**只標記**；
thesis 要不要改由人決定（thesis mutation 是四個人工 gate 之一）。

⚠ **這套機制維護的是「讀圖跟圖還一不一致」，不是「讀圖對不對」。** 一份跟圖完全一致但判斷錯誤的
讀圖，digest 永遠不會變——**那是設計如此，不是漏洞**；「對不對」要靠 outcome 量測。兩件事不得混為一談。

⚠ **A/B 判準表刻意還沒機械化**：先讓它以文字形式產出幾十份、看它講得準不準，再談要不要寫成程式
（INV-5：未量測的機制不得享有默認信任）。所以 `kind` 是**寫的人宣告的**，型別層只驗字彙。

**「換得掉」也要付證據（2026-11-03，盲點修法第 12 條；審查 research_quality-5：「換不掉」要付證據、「換得掉」免費——讀圖若偏向
neither，系統既擋了人、又永遠量不出來）**：v3 引用多一個選填 `basis`（封閉字彙 `REPLACEABLE_BASES`：`buyer_fact`／`buyer_policy`／
`third_party`／`media`；供應商自述不在裡面），`as_dict` 只在有值時寫——舊紀錄的 id 不變。**寫入端**（`append_reading_record`）擋
「新的 neither 沒有任何一段引用標 basis」；契約解析讀舊紀錄時也會跑，所以規則不放那裡——當天既有的 36 份 neither 不回溯。
量測半邊：追蹤表 paper lane 多一行「騎在 neither 層上（換得掉）：N 列｜等權絕對｜曾達 2 倍」（`rides_neither_group`；敘事騎的
那一份讀圖的判讀，含已被取代的；只印、帶小樣本旗；讀圖 ledger 讀壞＝沒算，騎的那份查不到逐檔列名）。

### 6.15 層說明（`alpha/layer_note/`，2026-10-07 個股頁 plan S4a）

**角色一句話：深度住在層，不住在檔。** 一個薄層（或一個技術轉換）一份研究說明，主鍵是節點或轉換 id，
同層每一頁共用、個股頁只引用它（個股頁 brainstorm §5.5 B4、規則 1）。它是研究判斷（A3）：append-only、可換版、
**不 gate 任何東西**——不濾候選、不排序、不給尺寸（Phase 7 plan A4「深度在層、廣度在檔」）。

```
研究 session 寫 spec（三段＋主張）
        ▼
python -m alpha layer-note <node> --add spec.json  → library/private/alpha/layer_notes/<node>.jsonl（append-only，ln_*）
        │  型別層：段鍵封閉（physics／variants／selection）、證據等級封閉（一手／學理／產業報告／推一步／共識／媒體／沒有）、
        │          主張帶 L7 三件套與 co:* 實體、整份有重讀日（INV-2）
        │  寫入端：出處只認 raw:<library/raw 的檔名>（圖上 SourceDoc id 不一定等於檔名，failure log #37）或 lead:<id>
        │          （registry 找得到）——指不回去就整筆拒收（L18）；append 前先在 registry 副本上預演登記，失敗整筆拒收、ledger 不動
        ▼
每條主張 → 語意 watch `layer_note:<note_id>#<n>`（帶 node；到期走「重讀」：不鑄號、列進逐節點的「層說明該重讀」——
        │  `layer_note_reread_rows`，不依賴讀圖；心跳段 2 與 audit Expiry 讀同一份）
        │  換版或撤回：同節點舊那一份還在盯的條件收掉、觸及未處置的標 handled（verb reread）、到期待決的以 source_superseded 收（與讀圖同一條規則）
        ▼
心跳段 2 的反證計數把現行層說明的主張算進「預期」（`disproof_counts(layer_notes=…)`）；敘事的反證可以 link 到它（不重登）
```

**四段與 B4 元素的對照**（兩份規格只能有一份對照，L16）：①物理與變體（`physics`）＝做什麼、為什麼難、示意圖；
②各家變體與階段（`variants`）＝轉換時需求怎麼變、瓶頸在哪一步形成；③客戶為什麼選、什麼會換掉（`selection`）＝在系統裡多重要；
④主張（`claims[]`）＝B4 沒有、L7 三件套。之後加段是**加字**（`SECTION_KEYS`），不是搬資料（L2）。
全文（長的 markdown）住 `library/private/research_notes/layer_notes/`，ledger 以 `body_ref` 指過去；閱讀頁照印 ledger（個股頁 plan S4b）。

**閱讀頁（2026-10-07 個股頁 plan S4b）：** state kind `layer_notes`（`webapp/layer_notes.py` 純函式組 artifact、`webapp/materialize.py::materialize_layer_notes`
一次載入；APP `#/layer/<節點>`——清單頁 `#/layer-notes` 於 2026-10-28 併進「圖」頁，有層說明的層卡片帶連結（§6.9）；
GET `/api/v1/layer-notes` 整份給、沒有路徑參數）。三件事各只有一個 owner：
①主張落哪一格＝`alpha.providers.layer_notes.claim_state`（「該重讀」的三種主張理由也問它）；②**文件自宣告**＝`source_declarations`——
文件自己帶的 `.meta.json` 等級、`doc_id` 完全等於檔名的抽取檔等級、raw 檔頭鍵名含 NOTE／TIER 的宣告段（逐字），三種都沒有才是
「文件沒宣告」；與層說明自己的證據等級（看誰說的）**並列不合併**——第三方轉錄、AI 摘要、改寫過的節錄的保真度住文件自己那一格（L16）；
③「哪幾頁連過來」＝圖的 `seats_from_edges`，與個股頁讀圖面板「坐的層」同一支（面板列出坐的層裡有層說明的、連到閱讀頁，**不改面板狀態與
readiness**）。缺席由產生端宣告：轉換不是層／圖上沒有任何邊碰到這個節點／沒有公司坐／這次沒讀到圖（`webapp.layer_notes.CITED_BY_ABSENCES`）。

**圖那一側的重讀（2026-11-03 個股頁 plan S6a）：** 「該重讀」的理由分兩側——圖與時間（整份重讀日已過、**圖上有新邊、層說明沒讀過**）
只由 `alpha.providers.layer_notes.layer_note_graph_reasons` 出，走圖第 4 型與短版 ⑤ 都呼叫它；watch 那一側（主張到期／觸及／沒盯）只在 ⑤。
新邊＝公司坐在這個節點上的邊（`structure_readings.is_seat_edge`，與 `seats_from_edges` 同一句判準）在層說明寫成之後才寫入、而且出處沒讀過——
判法就是候選板的 `alpha.candidates.unread_new_edges`（引用的 raw 檔名＝邊的文件 id，或邊的逐字在引用的 raw／lead 原文裡；不比網址）。
閱讀頁每份帶 `new_edges`（圖讀不到＝None 並寫進缺席理由，不是空）；心跳不連圖，只讀 artifact 裡同一版（note_id 相符）的 `new_edges`，
沒覆蓋到的印「新邊沒讀未算 N 份」。

**示意圖（2026-10-08 個股頁 S5b 第二段；schema 規則 5、6、9）：** 研究 session 畫的技術示意圖住 `library/private/research_notes/diagrams/`
（私有）：`<id>.json` 說明檔（標題、說明、`nodes_shown`、出處必填；可帶 `layout`）、`<id>.svg`、`<id>.check.json` 量測紀錄。
`webapp/diagrams.py` 是唯一的載入閘：SVG 不准有會執行或載入外部的東西、`raw:` 出處要指得回檔、**量測紀錄要綁同一張 SVG 的 sha256，
且字疊字／出框／壓框線都是 0**（`scripts/check_diagrams.py` 用 headless Edge 量真的字框；量測規則變了就升 `CHECK_VERSION`，舊紀錄一律當沒量過）。
不過就不嵌，理由照實進 `layer_notes` artifact 的 `diagram_rejections`（INV-3）。嵌法：data URI 進 payload、APP 用 `<img>` 顯示
（img 裡的 SVG 不執行任何東西；CSP 原本就是 `img-src 'self' data:`，不用放寬）。哪一頁拿到哪張圖＝圖的 `nodes_shown` 與該頁坐的層（`seats_from_edges`）
或閱讀頁的節點有交集；圖裡「圖上：…」是畫圖那天的供貨邊（標「列舉不完整」，圖下印畫的日期）。`scripts/draw_diagram.py` 照 `layout`
畫直式鏈圖（寬 360、斷行不拆英文字、避頭避尾），畫完即量。**這裡不判圖畫得對不對**——那是研究，出處讓人回頭核。
**位置表（2026-10-08 使用者：「我想知道它出現在示意圖的哪一個地方」）：** `layout` 每一格宣告 `nodes`（畫的是圖上哪幾個節點；一個節點
只畫在一格；全部格的聯集＝`nodes_shown`——選圖與標記同一份，L16）；畫圖器把每一格（含框中框）的名字、節點、上緣、高、左緣、寬寫回說明檔的
`geometry`，**綁這張 SVG 的 sha256**。載入閘多查一項：位置表綁得上現在的 SVG、每一格落在 viewBox 內、一個節點一格、聯集＝`nodes_shown`，
不過就不嵌（標記標錯地方＝把錯的事實畫上去）；手畫的圖沒有位置表照嵌、`boxes` 是 None，頁面照實說標不出。個股頁 B4 把它坐的格疊框
（頁首「做什麼」講的那幾格粗框加「押在這裡」、其餘坐的格細虛線），閱讀頁標這一層——只是座標換算，不改圖。

### 6.16 三條線賠率卡（`alpha/three_lines.py`＋`alpha/providers/three_lines.py`＋`alpha/three_lines_page.py`，2026-12-07 Phase 9B）

**角色一句話：財務以「約現價的幾倍」回答實戰三問，算術全在 Python，人只填假設與出處。** ① 安全墊（撿錯掉到哪）、② 現價已經結帳多少
（現價要求的淨利、淨利率、營收）、③ 做滿天花板（每個情境約現價幾倍）。它是研究判斷（A3）：只印、不判、不排名、不給尺寸；
**不是可開的前提、不進候選狀態、不入圖**；沒有單點目標價、沒有跨檔總分（AGENTS 消費契約「三條線賠率卡」）。三條線是量測加脈絡，
拿它排序就變成訊號（INV-5）。詞彙見 `CONCEPTS.md`，怎麼跑與假設檔怎麼填住 `OPERATIONS.md`「三條線賠率卡」。

```
偵探做深（五張搜查令；蒐證中不看價格）→ 假設檔：事實｜查過、沒有｜查不到｜假設 四種寫法，沒有任何價格欄位（有就拒收）
        ▼
three-lines check（唯讀）：契約與封閉字彙 → 第一道：數字逐字在 library/raw 節錄的引文裡 → 第二道：現金、有息負債、股數對 Engine C 同期財報
        ▼  沒有 ERROR、每條差異都寫了一句說明
three-lines add（只收 interactive 寫入身分）→ library/private/alpha/three_line_cards.jsonl
        │  append-only；一列一版，只存假設檔與核對摘要——沒有價格、沒有算好的三條線；改版必附理由
        ▼
card_view(ticker)：現行那一版＋當下的現價與共識 → compute_card（純函式）現算；stale_state 看財報期，只印不擋
        ├─ render_card：文字卡（給模型與查核；卡頭固定印「不是什麼」）
        ├─ card_page／card_fragment：給人讀的單檔網頁與整張片段（故事頁白名單標籤、只用 class 上色、不做算術）
        └─ card_blocks：拆成四塊 q6 夢多大／q7 對手／q8 買方／q12 夢醒（CARD_BLOCK_PLACES；9C 照鍵接進個股頁）
快篩 three-lines screen：候選板每檔用 Engine C 快照與共識做機械換算——只印事實與「現價要求的淨利／淨利率」，一把泛用換算尺，沒有判定、沒有旗
```

**為什麼這樣切：**
- **三層各管一件事。** 計算核零 I/O（連 import 鏈都不帶 I/O，測試釘住）；取數、核對、帳在 provider；HTML 那一面只排版，自己算的只有一個顯示用的比。
  換呈現不動數；三個模組都在 APP request path 的禁用清單（`tests/test_webapp_request_path.py`）。
- **表內分清輸入與結果**。營收、淨利率、本益比與較現價漲跌幅分欄。既有 `reason` 可用 `【短註】` 或 `【低值依據／高值依據】` 起頭，單項最多九字。沒有合法短註就只顯示原理由。所需營收圖共用零點與比例，單值一點，區間只連兩端，反算端點列出相反方向的本益比及適用的利潤率。點位和漲跌幅均讀既有結果，顯示精度不參與計算。
- **每組試算就地解釋**。第 6 題的乘式下方按同一情境的欄位路徑接上各項理由與成立條件。摘要只列上下端不同的變數。倍數按計算結果的 `multiple_basis` 分清沿用常態、取常態下緣或情境自己指定，不能從數字相同猜來源。來源和試算強弱由研究者寫入既有 `reason`，呈現端不替理由背書。
- **帳不存價格也不存算好的線。** 三條線跟著當天的價格與共識現算；存下來就成了第二份市場現值（A3 不得成為第二個 A2 current-state）。
- **鐵則在寫入端擋：** 倍數只能往保守調（安全墊的倍數上限 ≤ 常態區間下緣、情境倍數不得高於常態區間）；假設檔沒有價格欄位，保住偵探「寫之前不看價格」；
  改版必附理由；無人值守的寫入身分在核對之前就拒收（補償控制放在寫入路徑，不放權限清單）。
- **缺席由產生端宣告**（L16）：每格四種寫法，「查不到」不是 0；會進算式的格子缺席時，卡頭寫三條線因此偏樂觀還是偏保守。
- **兩面旗：** 供給時鐘＝最早的對手新產能落地日 ≤ 本檔的驗證日才亮（任一邊查不到＝這面旗缺席，不是沒亮）；對手的新產能要對到押的那一種產品（搜查令 3）。
  週期高峰利潤**不亮燈**（2026-12-08 使用者選定）：最新一年、分析師估（共識 EPS × 稀釋後掛牌單位 ÷ 共識營收，和 ② 同一個函式 `_consensus_rate`）、
  歷史中位數三個數並排——是不是高峰，由故事「夢醒」那一節判斷，不設門檻。
- **設定** `config/three_lines.json`：泛用換算尺（使用者定的錨、附重看日）、對帳容忍、逐年淨利率至少幾年、舊價幾天、高峰那一塊的模式。

**Phase 9C 接上的（2026-12-09～10）：** ①卡與快篩進每日 ⑬ 物化、每天用當天價重算（`webapp.materialize._page_card`／`_screen_home`；帳上照舊不存價、不存算好的線），
⑬ 的結果印「三條線卡：有卡／還沒有卡／讀不到／這一輪沒算」；②卡的四塊照 `CARD_BLOCK_PLACES` 接進個股頁長版的四節、頂端一列照印 `card_summary`（§6.12）；
③假設檔多兩條寫了說明才收的核對——做滿情境的營收對最新完整年度的倍率落在設定的區間外（`W-REVMULT`）、低谷比做滿還多（`W-REVORDER`）——兩條合起來仍擋不住所有錯一級，
宣稱照實寫在 `alpha/providers/three_lines.py` 開頭；④待做清單 ⑤ 一格「三條線卡該改版」（`todo.three_lines_card`：Engine C 已經有更新一期的財報）；
⑤「已定價嗎」系統只剩卡的 ② 一個來源（修訂 A9，§6.9「已定價那一題對得上三條線卡的 ②」）。大買家健康度條是另一個 kind `buyer_health`（§6.9），不讀卡。
**還沒做的：** 有卡的只有做完的 6 檔——沒卡的 124 檔是研究項（做深時寫），不是開發項；卡在 `view` 之外另佔 artifact 的 `three_lines`（6 檔約 0.13 MB）。
示範卡與截圖在 `docs/reports/phase9b/cards/`；結案報告 `docs/reports/2026-12-08-phase9b-closeout.md`、`docs/reports/2026-12-10-phase9c-closeout.md`。

## 7. Engine D（Decision Lab）——frozen 2026-09-22（G12）

- 研究側（signal intake → context 凍結 → coverage → decision → action card → live choice／fill）於 2026-09-23（Phase 0 Step 0b.4） 整組退役。
  留下：`decision_lab/store.py`（寫入方法無呼叫端；`record_live_choice`／`record_live_fill` 直接拒絕）、`coverage_queries.py`
  （`mode=ro` 純讀，個股頁 research 面板與 `scripts/catalyst_watch.py` 讀凍結歷史）、`cli.py`（`status`／`history` 唯讀）、
  `bootstrap.py`／`models.py`／`schema.sql`／`adapters/holdings.py`（備份還原與 store 的相依）。
- Decision facts 存於 ignored `library/private/decision_lab/`；只允許 backup／restore，**不再寫入、不做破壞性 reset**。
  歷史唯一一筆 live choice（2026-08-18 COHR 10 股）留作稽核。查證：`python -m decision_lab status`（sha256 對 Phase 0 基準）。
- A5 的現行落點：成交事件內嵌收據住 `library/trades/trade_log.jsonl`（`scripts/record_trade.py`）；資本硬擋住 `risk/hard_caps.py`（§8.2）。
- **看了沒買（2026-11-03，盲點修法第 17 條；AGENTS「沒買也是決定」）**：決策時段看過、使用者選了「不要」或「等到條件」的那一檔，
  記進同處的 `library/trades/looked_log.jsonl`（tracked、append-only；形狀與讀者住 `portfolio/looked_log.py`）——選「進」的就是成交事件，
  三種選擇因此都留得下。唯一入口 `python scripts/record_trade.py looked --symbol <T> --choice 不要|等到條件 --why "<一句>" [--until D] [--apply]`：
  與成交同一支、同一個收據組法（`research_receipt.build_receipt`，`side`＝看了沒買）；只讀 Sheet、不寫 Sheet、不寫 trade_log、
  不過硬擋（沒有成交）；寫入端拒收缺理由、解析不到公司（INV-1 → exit 2）、缺敘事版本（現行不是 v2 → exit 4）、**候選板上那一列不是現行那一版**
  （板讀不到、不是今天的、沒有這一檔、或版本 ≠ 現行 → exit 2、先重跑 materialize；2026-11-04 R2：記下的必須是使用者在板上讀的那一版，
  否則「可開待你選」會把沒看過的新版當成選過——成交的收據遇到同一件事只記不擋，看了沒買不是成交所以擋，INV-6）、beta；
  同一版敘事的同一個選擇還在生效時不重記（`looked_log.repeat_of`：隔天重跑、改一個標點不再多一列）；預設 dry-run。
  **等到條件有到期**（`until`，不給＝30 天後；INV-2）：到期那天列回可開待你選重問。這筆等待住這本帳、**不進等待 registry**——registry 的喚醒
  目標是封閉字彙，為它加一種要動 contract（2026-11-04 使用者核准的例外）；補償是短版 ③／心跳段 3 每天一句「等到條件 M 檔在等（最近 D 重問）」。
  **系統不由它產生動作、不由它算尺寸**；讀者是短版 ④ 每天一行「你的決定 N 月：進｜不要｜等到條件」——決定紀錄 §10.1 停止條件第一子句
  （可開非空、而使用者的決定為 0）量的就是它，所以**只數當時是可開的**（收據裡候選板那一列的組；進＝trade_log 帶研究收據的買進），
  加碼買進與對缺 X 的「不要」另列、收據沒有那一列的另說分不出（INV-3）——以及上面的可開待你選。
  U7（2026-08-28）拆掉的是憑空的建議尺寸，不是煞車；Phase 0 把煞車搬到真的有人走的路上。

---

## 8. Portfolio / Risk（`portfolio/`＋`risk/`）

**單向：view → target exposure → hard limits。** A4 不形成 view，A3 不算尺寸。
判準與禁令（band 不是 gate、水位只呈現、不得復刻擇時語言）住 `AGENTS.md`；
這裡是它今天長什麼樣。

⚠ **呈現的家自 2026-09-08 起是 APP（`#/beta`），不是 Daily。** 下面這些欄位規格、燈號文字、
台股 freshness 與槓桿商品序列規則**一條都沒改**，改的是它們每天出現在哪裡：APP 由
`-m webapp materialize --beta` 每日更新、隨時可看，Daily 只印門檻跨越與狀態翻轉。
**Daily 仍須在 APP 當天沒被 materialize 時把這件事印出來**——否則「看不到」與「沒發生」同形（L12）。

⚠ **2026-09-16 D6：beta 凍結開發。** 本節只維護「大盤比例」觀測；欄位規格不再擴充，beta 個股呈現若擋路可拆，
不為維持 beta 架構繞路。以下規則在凍結期間照舊有效。

**輸入／輸出（`target-architecture.md` §9）：**

| | `portfolio/` | `risk/` |
|---|---|---|
| 輸入 | `AlphaSignal[]` ＋ 現有持股 ＋ `config/target_allocation.json` | portfolio 的 target exposure |
| 輸出 | target exposure、配置差距、相對水位 | binding limits、violation 清單 |
| **不做** | 不形成 view、**不排序標的** | 不判斷好壞 |

`portfolio/alpha_exposure.py` 是 alpha 那一側的接點（Phase 7）：把 `AlphaSignal[]` join
到持股，回答「**這些候選我現在持有多少**」。它輸出的每個數字都是已經發生的事實，
**不是建議**；候選順序原樣沿用傳入順序（本層不排序；跨檔排序已於 2026-09-23 退役）。
⚠ 它刻意以 duck typing 接受 signal，**不 import `alpha/`**——保持
`portfolio/ → alpha/` 沒有相依。
⚠ 持股讀不到時**整份降級並帶出 `blockers`，不逐檔輸出 0.0%**：那會讓使用者看到
「你一檔都沒買」，而事實是「我沒讀到你買了什麼」（L12）。
`single_position_nav_cap_reference` 的欄位名自己說出它不是 gate——真正的硬擋在
`store.record_live_choice`。
⚠ 2026-09-16 D14：**部位真相是 Google Sheet**（貸款額度、投入標的、現金）；Decision Store 只留可選 receipt；
alpha 原則上不用貸款資金是使用者自己的紀律，**系統不建 gate**（A5 不擴張）。

- **目標配置比例** SSOT 只有 `config/target_allocation.json`：sleeve 層級六格，分母是
  **已投入的非現金部位**（不含現金；cash floor 是另一個 authority）。
  查證：`python -c "import json;d=json.load(open('config/target_allocation.json'));print(d['basis'], sorted(d['sleeves']))"`
  ⚠ 2026-09-16 D1：**alpha 格改 `observed_only`**（只印不比），beta 五格目標保留——沒有目標時「誰跌深投誰」就回來。
  **2026-11-01 落地**（使用者「兩點都照你建議吧」；plan `2026-11-01-002` P3）：alpha 格 `observed_only: true`、不帶 target／band（只觀測又帶目標、或 beta 格標只觀測，`validate_target_allocation` 一律 fail closed）；有只觀測的格時，設了目標的格合計不得超過 1.0（現行 beta 五格 0.90，其餘**不是** alpha 的目標），全部有目標時仍須剛好 1.0。`build_allocation_gap` 對它只印實際佔比、state＝`observed_only`、差距 None，不進「低於／高於目標」摘要；報表兩格寫「不設」、差距寫「不比」（刻意不比≠未知）；APP 只印實際佔比、不畫灰帶。查證：`python -c "import json;print(json.load(open('config/target_allocation.json'))['sleeves']['alpha'])"` 看得到 `observed_only`。
- **相對水位** 只用位置指標：52 週區間位置（主要）、距 52 週高點、距 SMA200，
  全部取自商品**自身**價格序列。⚠ **不得用動能指標表達水位**：RSI 量的是最近漲跌的
  單邊程度，與「站在自己區間哪裡」可以完全脫鉤，而且它正是 2026-08-01 測失敗的輸入，
  以「水位」之名放回來是換名字重來。
- **燈號固定配文字**：🟢行情正常／🔴資料不足（含 TWSE 官方較新而暫時隔離）／⚪歷史不足。
  舊語意（🟢可評估／🟡冷卻／排序中／⚪觀察／🔴暫停新增）已於 2026-08-29 廢止，不得回填。
- **標的表只負責三欄比較**：行情心跳（自身價格）、相對水位（自身價格）、所屬 sleeve
  配置狀態。可部署現金、投組 hard caps 與兩條相關性警告是**全局條件**，不在每檔重複。
- **逐檔心跳的最小要求**：每列明示商品自身的「最新完整交易日 `YYYY-MM-DD`＋1 日漲跌」；
  不能只寫沒有日期的「1 日」，也不能把最近收盤誤稱即時今日行情。
  `stale`／`quarantined` 時改列官方 reference 的日期與當日漲跌並附降級原因。
  逐檔表欄位保留完整（心跳 1／5／20 日＋52 週區間位置、距高點、距 SMA200）——
  2026-09-02 的「輕量版面」砍的是段落與重複敘述，**不是表格欄位**。
- 槓桿／重疊商品必須用自身價格序列：TQQQ 不得冒用 QQQ（實測 69% vs 85%），
  00631L／006208 同理不得冒用 0050。
- **台股 freshness：** `.TW` 先用 TWSE `STOCK_DAY_ALL` OpenAPI 校驗最新交易日；
  Yahoo session 落後、官方代碼缺列或 freshness 取不到時，該標的行情必須 `quarantined`，
  改列官方 reference 並附降級原因。⚠ 2026-08-29 起**單檔行情降級不再歸零任何 supported
  range**；降級的後果是那一列的水位不可信、必須現形，不是靜默消失。
  TWSE 的未還權 OHLC 只作最新日期與當日漲跌 reference，
  **不得混入 Yahoo adjusted-close 長期序列**。
- **自有現金可部署**固定顯示 `Portfolio CASH − cash floor`，並明說 cash floor 以上為
  Alpha／Beta 共用；另獨立顯示「未動用貸款額度／已借款／估計利息」，明標貸款不算自有現金。
  **不得用未解釋的斜線或 raw field name。**

## 8.1 兩條 gate 的補償控制細節

判準（「可否確定性重導」）與「放行與收緊必須同時發生」住 `AGENTS.md`；實作長這樣。

**Engine C 人工 ledger（`config/engine_c_observation_fields.json` 的 `verifiability`）：**
`mechanical` 換來的補償控制是 `append_manual_observation` 強制 value 必須是可機械比對的
JSON 數值（散文一律拒絕）——`mechanical` 的定義就是「可被重導核對」，而散文無法被 diff。
專用寫入口是 `scripts/record_mechanical_observation.py`，它**拒絕 judgment 欄位**，
那是它最重要的行為。⚠ 刻意**不驗 `source_ref` 格式**：現有觀測橫跨 SEC／AMF／HKEX／ASX／
TDnet 五種寫法，用 regex 驗會攔掉合法的法國 URD 引用（L15 記過的坑）。provenance 仍必填。
查證：`python -c "from engine_c.observation_fields import get_observation_field_registry as g;print(g().mechanical_field_names)"`

**取代與並存關係（2026-10-14 取代鏈 A；ROADMAP「人工觀測的取代鏈收多值」，使用者選 A）：** `supersedes_id` 是單值、帶 FK，
一筆新紀錄只能關掉一條鏈——同一期間長出兩條互不相干的鏈之後就合併不了（2026-09-13 實測 14 組）。另一本 append-only 的
`manual_observation_relations`（`supersedes`／`parallel`，每個目標一列）：一筆可以關掉多筆、也記刻意並存（`allow_parallel`
的寫入從此留紀錄）。**「哪幾筆生效」只有一條規則**：`engine_c.manual_observations.live_rows`（沒被 `supersedes_id`、也沒被
`supersedes` 關係指到；as-of 只看那天以前記錄的列與關係）——三題、會不會死、營收結構、基期（含「已被 X 取代」的祖先引用，
一筆可以有多個祖先）、APP 計數器、`manual_fields` 投影的勝出者都從這裡取。寫入端 `append_relation`／`check_relation`：
兩端同一家公司同一欄位、現在都生效（取代失效的列會分岔、讓失效的列去取代別人是復活）、判斷欄位要核准收據；
判斷欄位的關係只建提案（`pr_*`，與觀測提案同一個目錄、同一個 pq2 type、同一個 `todo complete-observation`——Engine C 判讀寫入
gate 只有一道門），drop 會把提案收掉、不換號重生。入口：`python -m engine_c.observation_relations list｜add`。
2026-10-14 遷移（備份 20261014T072251Z、ledger 401 列一列未改）：mechanical 10 組直接合併，判斷欄位 4 組鑄 [754]–[757]；
閉環計數器「同一期間有多筆生效觀測」14 → 4；2026-10-15 使用者 go 四號、寫入 4 筆取代關係 → 0。
已知限制（照記、不排程——指不出真實案例，撞到再修）：①關係沒有撤回入口——選錯了，要再寫一筆內容同被關掉那筆的新觀測去取代勝出者
（判斷欄位照樣走 pq2），或從遷移前備份還原；②`allow_parallel` 目前只有測試在用——正式的刻意並存走 `observation_relations add --relation parallel`
（mechanical）或關係提案（判斷欄位）。

**圖 metadata 回填（`loader/source_dating.py`）四道補償控制：**
① 屬性白名單（只有 `published_at`／`retrieved_at`）；② `--basis` 必填並落地成節點屬性；
③ 寫入值另存 `published_at_backfilled`，**basis 與現值脫鉤是可偵測的**；
④ `published_at_method` 是封閉字彙，宣稱 `url_path` 的由 audit 拿當下的 `url` 重導。
另有一條真不變式：`published_at` 不得晚於 `retrieved_at`。
⚠ `loader/load_to_neo4j.py` 的 `MERGE_SOURCE_DOC` 用 `coalesce`，否則抽取 JSON 沒帶日期時
會把回填洗成 null，而**不會有任何東西報錯**。

## 8.2 由 `AGENTS.md` 搬來的現況陳述與查證（2026-09-22）

`AGENTS.md` 自 2026-09-22 起只寫目標與邊界，**指名函數、表、門檻值或 Phase 的句子一律住這裡**
（決定紀錄 G10：`docs/brainstorms/2026-09-22-graph-first-direction-decision.md`）。下列每一項在 AGENTS 都還有對應的判準句；這裡是它的落點與查證。
其中純讀 config 就答得出的四列（常規授權封閉、alpha 格只觀測、資本表達層已移除、beta 擇時已關）自 2026-11-03 起由
`python -m audit invariants --only ConfigBoundaries` 每次 audit 都查（盲點修法 §1 第 5 條）；表內的查證命令照留。

| 判準（住 AGENTS） | 落點／現況／查證 |
|---|---|
| 常規授權類別是封閉字彙 | SSOT `config/standing_authorization.json`；唯一 loader `engine_b/standing_authorization.py`（載入時驗封閉性）；consumer `engine_b.todo standing-go`（Daily 每天跑）。現行類別：**空的**——`source_trace_review` 自 2026-10-07 列 `never`（它＝向你要文件；使用者：「隔離一區讓我知道 也不要讓我直接 go 提供文件才算 go」——`todo dispatch <n> --doc …` 必附文件，呈現另列「等你提供的文件」一區，`todo.document_requests()` 是唯一名單）；`decision_review` 自 2026-09-22 列 `never`（機制退役） |
| pq2 編號空間唯一 | 狀態存 `library/leads/todo_pool.json`（Git ignored、納入 private backup）；鑄 `manual` 型編號用 `todo add` |
| 「等你決定」與「等事件」分離 | `config/decision_blockers.json` 的 `resolution_mode`（`user_decision`／`awaiting_external`／`system_internal`）；使用者可用 `pending --until/--trigger` 指定等待條件，優先於自動推導（2026-09-26 起 `--trigger` 必須同時帶 `--until` 或綁一筆會叫醒它的 watch `--watch`——INV-2）。G7 之後所有等待住 Event Watch registry（`library/leads/event_watches.json`；到期判斷的「今天」＝排程時區 `schedule.timezone` 的日期、時間戳仍存 UTC——2026-09-26 Phase 2 Step 2.9c，`event_watch._today()` 是唯一定義，disproof／pq2 `until` 叫回／audit Expiry 共用）；「語意條件」kind（`semantic_condition`）2026-09-24 Phase 1 Step 1.4 交付：thesis／讀圖的反證條件原文逐字、喚醒目標 `disproof_ref`；T0 只比對 lead 的來源宣告（`source_class=primary`、非持股申報、實體交集、時間在建立之後），**不看 triage**；醒來＝待檢，daily 預篩只標旗，判定在互動 session（`event_watch semantic-queue` → `judge`）。**誰登記（Step 1.5）**：讀圖 v2 的 `disproof[]` 在 `structure-reading --add` 後由 provider 登記（被取代／撤回的收掉；需求側客戶另登 `wake_reading`，客戶出新一手文件→該節點列進 needs_reread）；thesis 的結構化反證由 `todo sync` 對帳（sidecar hash 與 memo 相符才登記、換 memo／retire 收舊）。**判定觸及之後**：thesis 來源由同一筆 `thesis_lifecycle` 接住（`disproof_watch_ids`，go／drop 標 handled），讀圖來源列進 needs_reread——等待不消失。**叫醒先過預篩（2026-10-27，failure log #96）**：追源（`wake_lead`）與讀圖客戶重讀（`wake_reading`）的 entity 型等待只比發文公司（五次把 59 則停放 lead 叫回 pq1、逐則重查全照原終局）——醒來記 `woken_by.screen`，`event_watch.wake_screen` 是唯一判斷（consume-fired、triage 的同步重排、讀圖重讀理由、佇列段都問它）：觸發 lead 抓不到全文照舊放行；抓得到的等 daily 預篩（條件由 `semantic_prescreen.wake_condition` 組：追源讀停放時的觸發條件、讀圖讀節點），標可能觸及／看不出放行給原 consumer，標無關或還沒標的擋在佇列段 `wake_screen_hold`（⑤「叫醒擋下待確認」），互動 `wake-queue` → `wake-judge` 判定（無關回 active、lead 照舊停放、停放理由不動；觸及放行）——擋下≠判定（G7）；判定附當時的預篩 verdict，量「預篩判無關」準不準（`event_watch counters`，INV-5：量夠再談讓標無關的直接續等）。預篩名額同日起按文件份數算、一份文件的全文只放一次（`daily_task.chunk_items` 照文件分批）——2026-12-11 Phase 9E Step 9E.4 起單位改成 (等待, 文件) 配對、份數上限改成總時限、長文件分段不截斷、最多 4 個行程同時跑（OPERATIONS 9E.4 那一節；決定紀錄 §10.8；整理進本節是 9E.11 的事）。9E.5 起預篩每一筆標旗多記「程式會不會歸位」（`settle`，影子：只記不做，`on` 在 9E.10 之前拒載）、判定佇列預設不印預篩結論（`--show-prescreen` 印過的判定記成看過、量測不計）、`todo sync` 把 #209 被吞的文件每天最多 40 份排回判定（OPERATIONS 9E.5 那一節）。**單位是配對**（一條等待 × 一份比得到它的文件；標旗、判定、影子都照配對記，叫醒過與對過條件分開——9E.4）；程式能替人做的兩件事（等待歸位、線索分流）各有一個封閉三值的 `mode`：`off`（不記）／`shadow`（只記會怎麼做、不做，事後與研究那一輪並排量）／`on`（真的做——那條路要到檢查點才寫：分流 9E.9、歸位 9E.10；之前寫 `on` 載入就拒、fail closed）。兩個影子怎麼讀見 OPERATIONS「Daily」節。日期型、假說查核、敘事的 `wake_brief` 不篩（後者 entity 型歷來只 2 筆、沒有誤醒資料，L17 只做到資料支持的那一格）。**到期處置（Step 1.7，amendment A3）**：每筆 expired 都落在一個處置（`expiry_resolution`）裡，心跳照數未處置的——**有自己複查週期的等待，重問併進那個複查（A7，使用者 2026-09-24 選 B）**：thesis 來源的反證到期 → 列進該 thesis 的 `thesis_lifecycle`（理由「反證等滿一輪都沒發生 N 條」），go／drop 後 `disproof.after_thesis_review` 續到下一個核查點、觸及的標 handled 並續盯；讀圖來源的 → 列進節點重讀理由。thesis 反證對帳：lifecycle 讀不到 fail closed、條件以文字認位置（relink，不以 `#n` 去重）。沒有自己複查週期的（假設型等）到期 → pq2 `watch_decision`（每個到期事件一個編號，ref_id＝`<watch_id>@<expires>`；續等＝`resolve <n> --verb pending --until <日期>`：watch 回 active、編號結案 `renewed`，**等待只住 registry、不掛 `waiting_on`**，來源已非現行拒收；`go`＝研究結論「條件已被觸及」：receipt 帶 `outcome:touched`＋研究結果（lead／report／watch，須晚於這次到期）、`--quote` 原文，假設型回 fired 交假設對照（`hypotheses verify` → consume）；report 收據內文須提到該 watch；沒觸及不得 go；過時的到期事件只准 drop（`stale_event`）；處置 kind 是封閉字彙 `EXPIRY_RESOLUTION_KINDS`；thesis 對帳的去重認任何非 consumed——到期待決的條件不重登；永不列入常規授權；R2-b 修訂 2026-09-24）；pq2 型到期 → 它指向的編號翻回球在你；讀圖型到期 → 只記處置（讀圖自己的到期重問）；**追源型（`wake_lead`）到期 → lead 的 `trace_status` 轉終局 `watch_expired`、心跳印「追源到期結案 N（今日 M）」。追源型的重問＝轉終局並計數現形，不佔 pq2（lead 留在 pq1、不占 pq2 編號）；需要人決定的等待才鑄 `watch_decision`。**這與 AGENTS「到期是重問不是丟」、G7「到期＝進 pq2 重問」字面有張力——使用者 2026-09-24 已核准（定案 #3），不要照字面修回每筆都鑄 pq2 |
| 建議區間已移除、煞車仍在 | `live_supported_range` 已隨 U7 移除；煞車自 2026-09-23 住成交路徑：`scripts/record_trade.py` 每一筆買進在寫 Sheet／trade_log 前過 `risk/hard_caps.py`（5% 單筆 NAV 上限只管 alpha；ETF 槓桿 nominal／effective cap；NAV／匯率量不到就 fail closed；dry-run 也擋；`--override --reason` 放行並把理由與 verdict 寫進事件紀錄）。舊店 `record_live_choice` 已凍結拒絕。查證：`python -m pytest -q tests/test_hard_caps.py tests/test_record_trade.py` |
| alpha 格只觀測不設目標 | 查證：`python -c "import json;print(json.load(open('config/target_allocation.json'))['sleeves']['alpha'])"` 應看到 `observed_only` |
| 資本表達層已移除 | 查證：`python -c "import json;p=json.load(open('config/investment_policy.json'));print(sorted(p['probe_lane']), p['single_position_nav_cap'])"`——`probe_lane` 不該有 `axis_ceilings` 等尺寸 cap；`single_position_nav_cap` 應仍是 0.05 |
| mechanical／judgment 兩處現行畫法 | Engine C 人工 ledger 按 `verifiability` 分（§8.1）；圖的 metadata 回填只放行既有 SourceDoc 的 `published_at`／`retrieved_at`——新的 claim／邊、`substitutability`／`sole_source`／`evidence_tier` 仍是 pq2 |
| `accounting_basis` 標籤不宣稱 authority 沒有的東西 | 只分「as reported vs 公司調整後」，字彙不改（L10），label 一律不含準則名稱 |
| 首屏的單位是句不是格 | 查證：`python -m alpha brief COHR --list` |
| 兩個 outcome 數字不得混用 | 等權報酬追蹤 `library/private/decision_lab/outcome_aggregate.json`（時序在同目錄 `.jsonl`）回答「追蹤了幾檔、跑了多久」；`measured_outcomes`（`library/private/app/state/positions.json` 的 `counters`）回答「正式結算過幾筆」 |
| beta 定投擇時已關 | 拔除 commit `6aa31de`；查證：`python -c "import json;print(sorted(json.load(open('config/beta_policy.json'))))"` 不應出現 `signal` |
| 部位真相是 Sheet | 下單由使用者透過 session 記進 Sheet：`scripts/record_trade.py` |
| APP 預設只綁 127.0.0.1 | 綁其他介面必須明示 `STOCKBOT_APP_ALLOW_PUBLIC_BIND=1` |
| 報價單位 ≠ 結算幣別 | 唯一正規化入口 `identity/currency.py` |

---

## 9. 報告產出：敘事、故事頁與三條線卡是研究終點

### 早期研究問題（10B.2）

收件 → 原有文字取得及上限 → `intake_review.prepare` 對照雷達指明的等待、原件承接及本機圖片文字 → 分類。初篩不確定時保留 pending，由補分讀原件。重複的自動承接只認相同內文與所附主體、無附件且承接項目已套用或已核到原件。雷達另需相同網址。未附公司不能推成圖上沒有。

追源停放由 `leads.advance` 驗當輪問題、反證、來源、變化與有期觸發，收據只掛同一 lead。`discovery.retry_public` 在 consume-fired 查一次公開取件或解析失敗。取件失敗和未揭露分開，研究者重核才可另寫結論。主等待網搜在缺 X 既有等待上啟用，按原額度輪詢。

10B.2／10C 續作沿用兩條收件路。獨立對話只有公開市場資料和自己的追問，盲測期保持獨立。Windows 既有市場搜尋先查名單外，出現變化與可否證的供應層就可以提出問題。公司公告輪查從候選板的「不要」與「起始門未過」只取識別，對回名冊後，只把公開公司名與研究代號送入獨立的單筆搜尋。主等待先取名額，剩餘按上次派查時間輪；失敗保留未查且輪到隊尾。成功以上次實查時間為準，連同過去七日回查，初次查九十日。每次查詢與網址對回單次搜尋，收據只記公司，絕不更新個別等待。下一次收件先核對搜尋呼叫、來源及名冊，再去重成二手線索，沒有一手核對不能喚醒。輪查對查詢對象有關不等於該公司已被證實參與。

舊案名冊用不可變的私人快照與指紋重建。兩組各按首次收件交錯，本批 12/19 初篩缺口全留，尚未讀的一般停放只排台北首次收件 11/20–12/19，固定區間不往後移。收據與原件異動優先核對。更早的停放仍可由原等待喚醒。研究新線索與追問時依既有登記公司、雷達供應層列出暫緩舊案的唯讀索引，僅供對照，不把關聯當成已回閱。新件先用初篩容量，既有排程傳入剩餘可送的舊件。歷史收據只掛原 lead 的 recall，保留原處置。重複、改版、權限改變或未回都不算讀完。原件不全、非公開與有追問的交 drain，核對後在原 lead 的 recall_outcome 留位置與承接。待核數從原帳計算，不另建佇列。Daily 的早期卡顯示新問題、回醒或輪讀現行待驗，不能把已換版的舊問題留作當前假設。

`research_delivery` 印本期早期問題，`scripts.phase10_review` 展開現況，兩者都不要求可開、登錄公司、完成故事或預先分軌。早期問題無權改候選。正式起始門照驗分軌、讀層、反證及定價。宣告不要時分軌不適用，不代表已否決 A。

### Daily 薄卡與研究輪（10C）

手動與排程同讀 `engine_b.cli drain`。先排新件，未初篩、缺分類或線索等待已醒時先不排舊案。研究用有上限的一批，依 10F.4 分配早期問題、補查與歷史回閱。當輪停放資料、目前存取限制、單一有效等待及最近一次追查要能對上。已知買方或模組即可提問，不用猜公司。新題按登記時間，續查及受阻按上次嘗試時間，台北次日才再派。等事件留給原等待。追查時再驗版本，答案只追加在原 lead，沒有平行待辦。查到新原件循既有收件和初篩接手，原等待、身份、正式研究和人工 gate 各自照舊。

短版列本期改變，APP「每日」從同次封存展開。拆題的內部位置不作原訊。僅因這一點拒絕原說法時，`verify_early` 可另交同題同版且當時和現在都可公開的追查收據，按追查時刻標記更新。不授予原結論公開資格。缺 X 若僅有原敘事就獨立展示，沒有足夠識別時不替多公司消息指派主詞。舊版的原文可單讀，展開資料對不上就報未核。實寄回看另驗當時的投遞紀錄和卡片摘要。點開不外搜、計算或回寫，連結由使用者自行開啟。獨立雷達不讀這些材料。

一檔研究做到終點＝三份東西照現行規則都寫好：敘事（§6.11）、個股故事頁（§6.12，敘事的長版）、三條線賠率卡（§6.16）。
三份都有，個股頁才上 APP；規則改了，那一頁退回名單直到重寫（AGENTS「照顧得來的才上頁」）。三份都是研究判斷（A3）：只能追加、可重算、
不 gate 任何東西、不給尺寸。

**為什麼不是 Decision cohort：** 2026-09-02 起 cohort 當過終點（Watchlist／Underwrite 三級模板同日除役——升格標記在生產碼裡沒有任何下游消費端），
2026-09-22 隨 Engine D 凍結（G12，§7）。研究判斷可重算、決定紀錄不可重算，兩者必須是兩個物件（AGENTS A3／A5）；
「當時憑什麼決定」的收據改跟成交事件與看了沒買的選擇走（§1 A5 那一列、§7「看了沒買」）。

- **variant perception 的家**（「股價說什麼」，不是「多數人信什麼」）：系統只剩三條線卡 ②（現價已結帳多少未來）一個來源；
  舊 cohort 的 thesis 欄位凍結唯讀、不再寫。
- **Lane Memo 照舊是隨叫隨到的視圖**（`thesis/generate_lane_memo.py`）：輸出格式，不是流程的一站，不 gate 任何事。
  它的 variant perception 段仍從凍結的 Decision Store 唯讀取出，所以那一段是 2026-09-22 之前寫下的舊字。

---

### 10A／10C／10F.4 研究交接與個股顯示

**線索查核與消息對讀**　短版組稿只載入一份線索帳。從上次投遞到本次組稿，`crons.brief_research` 取可公開、未換版、明文寫入終局轉移的結論。摘要須對上當輪材料，雷達須對上同輪線索、事實及網址。只同網址不合併。多主體摘要分題列出，原訊和研究結論分開標明。原件受限、時點或版本未核各有缺口，不能由此推論沒有影響。研究轉移時間不代表首次讀到文件。

短版之外的查核跟著同一批薄卡凍結。APP「每日」讀組稿時的內容，頁尾只補短版沒列的結論。固定對話走 [閱讀指示](daily-reading.md) 與 `scripts.phase10_daily.reading`，手動重放仍可用 `render`。兩者共用 `delivery` 核對投遞完整、原文與配套檔指紋。固定對話取得全批查核與本輪更新的早期問題，原件失配時只留允許公開的問題、限制與後續。能改變看法的瓶頸有新進展就主動說明，不限短版前兩例。是否選讀不回寫，下一輪由原研究佇列和等待派題。若照寄以後再組 APP，實寄回看不能拿新版冒充舊版。明細不寫回追蹤偏好、個人決定、候選、分軌或研究帳。逐檔比較仍由下方共用查核負責。

摘要的線索清單有長度上限，單獨進雷達段的題目用該段請求及同批收件核對。兩段都有時兩段都要核。來源標題和公開連結隨短版凍結，回看不接同日現存的摘要。新結論在原線索轉移帶上研究時所用的證據指紋，舊轉移不回填。原訊和原件各自對查核時刻，精確到時分的不能降成日比對。只有晚收尾需要更新 APP 時才保留寄件備份，始終以原投遞收據的兩個指紋為準。

研究結論依賴的主體、原件日期、申報編號和原訊事實都由 `engine_b.lead_state.research_version` 綁定，與初篩重複承接各有用途。短版、早期薄卡與手動收尾以 `crons.brief_research.reference` 核同一筆。原件換版且問題與等待仍相符時，只交付可公開的待驗問題和期限。若限制已變，更不會沿用公開資格。點名題只引用查核當時保留的公開文件。舊件未留版號，無法驗證事後異動。

新研究交付以同一份等待和公開資格核對查核時與交付時，已解答不再派查，仍可交付合格結果。APP 的當批影響、雷達及摘要統計由組稿時封存，不能用同日新版或當前帳補上。對照用未清理的標題和當批來源，版面才合併換行、移除網址。只有對版的同一件可附查核，保留完整限制。未對版的仍交代哪部分未核。

#### 從收件到 Daily 與 APP

下圖描述正式路徑。下方 10E 圖另列來源分類、排除、補讀、影子分流和四道起始門。預篩只標旗，派題與交付各有自己的核對。10D 的外部對照仍獨立。每次改動可先做[白天快測](OPERATIONS.md#daily-smoke)。

```mermaid
flowchart TD
    A[Windows Daily 收件與核對來源] --> B[LLM 初篩與程式驗收]
    A -->|合資格文件獨立比對| C[既有等待與文件預篩]
    A -->|每週另行試收| X[各戶首輪後輪借剩頁]
    X -->|只供研究找題| Y[發現地圖與未完提示]
    W[原等待與到期日] --> C
    W -->|到日或文件放行，同題一次| D[新件與已醒問題優先]
    A -->|法說有正式會期，初篩停放仍保留| N[會期結束後待查]
    N -->|新件和醒題優先，有餘裕才派| S
    N -->|晨查名單上的公司，原題隨逐檔查核交接| R
    S -->|會後查找，逐場核對原件與前版| R
    S -.->|取件受阻，次日起可重試| N
    J[已完成故事，原宣告可開，反證待核] -->|依個人設定，預設繼續觀察| R
    B -->|通過或待補分| D
    D -->|指定申報有可核交割文件| U[核原申報人、期間及營運舊題]
    S -->|已讀申報的跨題補查| U
    U -->|只提示合讀，逐題核原件| R
    C -->|逐份文件附原題和已知公司| D
    A -->|交棒給獨立研究程序| L{本輪開工檢查}
    L -->|身分與寫入權相符| R[研究者讀同版原件並分題判讀]
    D --> R
    R -->|證據仍缺| W
    R -->|有餘裕| S[故事維護與有限補查]
    S --> E
    R --> E[對照當日與相對本人原理由的累積變化]
    P[本人最近決定與重看日] --> E
    E --> F[共用查核。單檔未核單列]
    F --> H[APP 列表與公司頁]
    F --> G[短版與同批查核明細]
    A -->|當批市場摘要與進度| G
    L -->|中斷仍交代未核| G
    G -->|研究收尾或最晚照寄| K[實寄短版與當批封存]
    K --> V[固定 Daily 對話核對後呈現]
    G --> M[APP 每日頁]
    K -.->|回看核對原投遞| M
```

**三個交接點**　台灣重訊以制式會期最後一天為準，翌日起列入跨題補查，晚收則收件後列出。沿用 2026-11-21 起的會期，受限、日期未核、主體未核與已交接分開。用同公司已取原文的公開線索承接。通知、取得簡報、判斷改變各有不同憑據。文件與重查日同時觸發只交一次，文件無關仍保留回查。候選板保留反證待核的晨查原因，不改四道門、核心名單及本人決定。

**約定日**　具名文件型追源也可帶 `until`，由 `trace_next_trigger` 題首獨立的 ISO 日期登記。正文中的年報期限不取代約定日。純日期型沒有題首約定時沿用原日期規則。舊案只對仍有效、來源問題與提示相符、公司及觸發種類一致者補記，保留原先日期與到期日。舊題尾明確寫出的重查或重問亦可辨認。當天文件仍未判就原樣交給研究，不能當成已命中。當次回答後有下一里程碑要重新登記。

**交割後合讀**　`edgar_watch.operating_reviews` 只列已核交割原件、日期、營運公司與已核過的歷史文件。收件端保留原公司與發布日，按同一份 SEC 索引讀取報告日。若重收有更正，同一份文件的舊收據失效。新件與跨題補查共用 `issuer_review.review`，交割證明本身也核版本及期間。僅在副本加營運公司，按原等待的文件比對規則找出新增舊題。排除已答、已過期、未到或另有正式匹配者，受限題只報數。查核時與回看時都要有效。交割本身可說明前後差異，其他交割前報告期不得用來回答交割後營運問題。申報人、公司名冊、正式喚醒及投資決定均不改。

**試收延遲**　候選帳號與正式收件分開。預扣帳決定用頁及借頁順序，現有試收狀態檔記各戶起點、續讀位置與是否查新。先續讀到尾頁，有餘額再查新。未完成的進心跳，不能計為研究交付。

**仍可能漏追的邊界**　補查要有餘裕，遇到久未清完的新件須核對等待時間。同文多題只交接已知問題，沒有自動找出報告裡第二個商機。未核實的主體變更仍需人工讀原件，單靠代號或新名稱不得跨公司套用。試收遇頁數或金額上限仍可能晚到。換版不改個人重看日，未核不表示原判斷不變。

兩個時間尺度都由 `crons.focus.review` 驗收。當日影響需要查核版本與原文。累積影響另外依選擇、當時版本、理由、時間、期限及本輪版次驗比較碼。只在本機讀取個人理由與兩端敘事。版本較新本身不觸發重選，原本理由動搖或個人條件觸及才提示重看。只有昨日同一檔的提醒通過查核且出現在完整實寄短版才可合併。核同一個人基準、原文位置與引句、影響、理由及下一查，句尾句號忽略。新事件一定印出當日事實與影響。同一個人理由已經交付過，只標研究更新。理由動搖、觸及條件有變化或到期才提醒重看。兩個入口直接採用共用查核產生的事件摘要、累積結論和下一查，個人比較失效只撤該段。逐檔、原研究回報與完整輸出行的指紋隨同批薄卡封存，沿用原投遞收據。連續多日須每天核對，任一日缺件即恢復提醒。沒有證據的比較列未核，不能當選擇或已讀。原選擇及後續決定的帳保留各自版本。

同一次查核可能同時回答「這則消息查到什麼」與「對這家公司有何影響」。組短版時只在已印的逐檔內容中比對查核原句。須明示同一家公司、完整同一句事實或結論、唯一命中，有線索編號時亦要相符。研究回看保留問題，補查保留身分，APP 和固定對話仍能打開原件。同文另一題、限制不同、主體不明或薄卡各自保留。研究者可在回報指明需重核的長故事或三條線章節，APP 只在當日有效查核與對應版本標示，保留該版原文和頁首的今日影響。沒有這筆指示不表示舊文已重核。

來源有問題仍全域警示。個別查核以三個時點的名單聯集逐筆核對，轉背景的公司亦列未核，單一未完成會帶到總提示。APP 頁面只核對投影身分和時效，個人另作決定時撤掉失配的累積說明，保留同版有效當日研究。

- 心跳仍交給排程研究。父程序持鎖，Codex 回報的獨立開工檢查需對上同一租約及身分。開工前只接受單獨檢查命令，變數、管線及複合命令都不視為已驗。其他命令或研究工作在檢查前出現即停止，不能事後補驗。這是執行監測，權限仍由原生審核及寫入入口控制。失敗輪的逐筆補分可另核，未核的關注文字不發布，整輪失敗仍保留。
- 查線索及收尾的 `crons.research_delivery` 把已有長頁的既有重寫與對版待辦帶回同一研究輪。重寫依據是原文或反證是否仍成立。沒有另設分數、計數門檻、佇列或核准入口。新件與醒來的等待清完後，做深前以 `drain --supplements --limit 12` 盤一次，列出多少與實際完成分開報。歷史已核只計 reviewed。
- 晨報及 APP 共用 `crons.focus.review`。第 0 頁現在附當日、批號及逐檔身分的短指紋，回報須逐行交回。有效來源、當日批號、讀取時、收尾時與當前的公司、敘事及關注身分均須對得上。失配只撤該檔，個人決定換版只影響相對上次決定的差異。APP 晨間影響在物化每日頁時計算。個人最後一次收據與現行敘事的差異在候選板重算時更新，另支援只有當日每日頁投影的舊名單。請求只讀有效投影，原文不隨查核文字帶上頁。選擇到期和研究換版均無代選效果。看研究不用手動點名，額外查核才使用「我要看這檔」。

### 10F.4 同文多題、研究時窗與派工

- 同版合讀以原有 `research_handoff.reconcile` 的逐題結果為準。單份與多份走同一路徑，合併取帳和同題文字，逐份列原鍵、可讀題目、正文指紋、跨輪項目及未見收據。只有本文件通過核對的題目才能引用共用文字。缺逐件收據與來源換版分開列。研究佇列在派題後按同一線索識別提示晨查、歷史的交集，不能改名額或代替完成。
- 工具計時從同一個原生事件流拆解舊的未歸因時段，回合前後、外層工具和其間空檔互斥。命令失敗後才啟動的同文命令另計。只用在[研究效率檢查](OPERATIONS.md#daily-smoke)，不判定研究是否完成。

- 手動及排程的例行研究都由一個主對話核對及寫入。主對話依工作量、證據差異與核回成本自行決定分工，唯讀助手只回查證材料。既有收件流程的並行數限制與此分開。多則線索合查 `engine_b.impact` 時，共用同一版名冊、敘事與讀圖。每則保留各自完整的等待識別，同一等待在批內只展開一次。按既有 `undisposed` 查還欠的逐條處置，無新增狀態或自動結案。心跳維持短摘要。

- 判讀以「問題、原件」為單位。`semantic-queue` 和 `wake-queue` 產生的判讀指令指明原件。同公司同類別的兩份公告分開，兩個寫入入口共用文件參數檢查，才進入既有逐題驗證。禁止按佇列位置推定讀過的文件。某題有一筆判讀不能代表其餘原件已核。文件識別對應收件網址，正文版本仍由既有取文與比對收據核對。

- 語意預篩在原配對標旗保留送讀正文的 SHA-256。正式判讀對當下來源及全文，存回判讀當時的版本。量測只讀兩邊的收據，不用日後同址檔案改寫歷史。不同版本或無法核版另列，新資料仍可觸發研究。分部署的歸位量測另對原批次每一段。原本沒有版號的歷史判定保留舊口徑，老旗標今天才判則缺版待核。

- 原預篩批次附取文前的配對名單、題文及來源指紋與取文後的批次指紋。未取文也保留原鍵。以 Daily 完成原帳收尾與釋放寫鎖為交接點。文件自帶正文的版本從當輪收件核到實際送出的段落。研究第一次讀文件就能查同一原件的其他等待，另核新線索與轉述。用 `engine_b.research_handoff` 對當日批次與現行等待分別計數「同鍵同窗處置」與「仍可同版合讀」。只有原帳是權威。原題受限、原文或日期無法對回、合讀未逐件判等需回原承接方。對帳不讀 9E 影子答案，不推論何者應放行。派工只交等待識別與類型。跨輪仍在等待的同文其他題另列識別，回原佇列逐題看，不回填當輪分母。
- 手動和排程沿用同一批 `drain`。新件先占位，等待名冊只讀一次，由同一份分類供列表與派工。未補分、已醒待辦、輪詢命中未判或等待名冊讀不到就不加補查。補查從剩餘名額至多取十二格。六格內維持一題早期、兩件轉述及兩件跨題的上限；七格起早期上限兩題，九至十二格的轉述上限依序三至六件。轉述取新舊兩端，其他空位留歷史回閱。只送出不算完成，受阻沿用原到期與限制。
- [補查](../engine_b/coverage_review.py)判文件時，特定網路雷達報導的標題尾端媒體署名不算財報。原文、摘要、網址、會期和申報依據保留。核對舊收據時才用[回閱紀錄](../engine_b/history_review.py)重建獨立註記前的輸入，逐次核回當時內容。交割證明同樣核對，原件、限制與等待改變均須重查。新派題和回覆始終使用現版。
- 兩路只用在分批初篩和到期輪詢。每次輪詢只問一題，逐次驗證搜尋和網址。控制程序按送出序彙整，仍然只由原套用入口寫入。單批或整步失敗仍依原規則處置。每次送出前重驗執行目錄，失敗批次也檢查回合重用。研究仍是一個主程序。Codex 工具計時只計父程序收到起迄事件的區間，交疊及其餘時間另列。CLI 回報原始用量，無法切成逐題 token。

- 研究接手、短版和 APP 薄卡共用 `engine_b.research_evidence.verify_early`。原線索的 `early_checks.version` 保留問題的處理順序與跨日輪轉。`basis` 在派題與回覆時都綁定當下的完整原件、主體、停放及等待，舊版無此依據時只保留曾查過的狀態，不傳遞該次答案、出處或下一問。新版「等事件」另核 `event_basis`，只移動研究報告路徑不重啟等待。改主體或查核文件時，舊等待不能代替新查核。異版或時序未核的問題仍可回原件，不得藉未核答案停查。
- 本機 `drain --background-preview --limit 12` 使用正式補查的讓位條件和分配函式，只傳回分項數量、未核範圍和阻塞原因。預覽不發題、不更動原帳、不形成第二份待辦。研究時限與寫入許可仍由實際執行入口決定。背景時段、類別借用空位和備份並行只做[離線對照](plans/2026-12-20-phase10f3-capacity.md#1225-背景補查離線驗證)。

### 10E 從發現到研究，哪裡在分類

橘色是可能讓訊息進不了研究的地方。藍色是研究工作如何安排，綠色是共用的查核。虛線表示讀取、觀察或回查，無權直接改研究結論。

```mermaid
flowchart TD
    S[市場搜尋] --> R{① 雷達選出事件}
    R -->|正式提議| P[核對網址、同件與額度]
    R -->|僅有搜尋結果| F{② 公開標題有產品與動作}
    F -->|符合| C[本輪候補收據]
    F -->|未符合| X[保留未配對或排除原因統計]
    P -->|採用| L[Lead 原帳]
    P -->|重複或超額等| Z[列拒收理由]
    C -->|市場尚有餘額| L
    C -->|未輪到| Y[隔日續查，逾期仍列]
    Y --> C
    N[正式 X、訂閱來源、EDGAR、MOPS 與手動發現] --> L
    N1[公司公告輪查命中] -->|下一輪驗證後登記| L
    N2[點名、走圖或主動研究] -->|按原授權接手| D
    L -->|指定申報如 Form 4，無買進例外| E[依來源規則直接記排除]
    L -->|合資格一手文件，不依初篩結果| M[同一份文件逐題比對語意等待]
    M -.-> J2[9E.10 影子歸位，只記建議]
    M -->|獨立判讀| W
    WP[到期主動網搜] -->|命中掛回原問題，另判| W
    L --> U[共用判讀 · 來源、版本、取得限制、承接是否有效]
    U -->|僅有標題或未讀全| B[查公開原件、補讀或註明受阻]
    U -->|一般可判讀待分件| T{③ Triage 初篩}
    B -->|核完補分| T
    T -->|排除| Q[留原因與承接依據]
    Q -.->|承接失效| B
    T -->|通過，記內容與影響| D[④ 研究分工 · 追源、查缺口、回看舊研究]
    T -.->|已放行待查| J[9E.9 影子分流，只記建議]
    T -->|已放行且符合實體條件| W
    W[有期等待與新證據] --> D
    D -->|仍缺證據| W
    D --> A[A 軌早期問題與薄卡]
    A -.->|追問或反證| D
    D --> H[正式研究與故事]
    H --> G{⑤ 正式分軌、四道起始門}
    G --> O[候選狀態與缺口]
    U -.-> V[Daily · 已知事實、影響、漏件與待辦]
    C -.->|只列計數| V
    A --> V
    O --> V
    classDef select fill:#523926,stroke:#e6a75c,color:#fff
    classDef common fill:#204333,stroke:#68bd93,color:#fff
    classDef work fill:#203e58,stroke:#67abdd,color:#fff
    class R,F,T,E select
    class U common
    class D,H,G work
```

| 位置 | 判斷單位 | 有權影響什麼 |
|---|---|---|
| ① 正式雷達 | 搜尋結果 | 哪些成為事件提議、屬市場、題材或追蹤條件。搜尋不到的東西仍無法回撈 |
| ② 標題補查 | 沒被提議的網址與標題 | 符合公開來源和動作、產品條件才候補。只補漏，未通過的正式提議仍按原理由列拒收 |
| ③ Triage | 一則 lead | 一般待分件分成 PASS 或 FILTER。先按來源排除的申報仍留原帳。內容類型和可能影響在同一次登記。未讀全的交補分，來源等級不等於投資評價 |
| ④ 研究工作 | 可回答的問題 | 依證據決定先找原件、補讀同份文件、追問或做深。9E 的追／停建議只作對照。等待的語意預篩也只標旗 |
| ⑤ 正式候選 | 公司及該版敘事 | 分軌與起始門只管正式候選。沒過仍可持續追 A 軌假設。Daily 及 APP 讀結果 |

**權責**　`engine_b.lead_state` 從原帳和核查收據重算證據可用性。原始公開線索可供歷史回閱，不足以證明已取得可公開的追源原件。自動同文排除要比對完整內容、公司及承接版號。人工追原件時核對公開來源、同一網址及獨立核查收據。兩者都在原件更改、撤回或受限時重查。網頁、摘要及歷史回閱不另寫分類。停放舊問題不會取消同文件其他問題。

**兩路驗收**　一般消息是否另起研究，和某份一手文件有沒有回答已存在的問題，分別判讀。符合實體條件的喚醒須先過初篩，語意等待依原件來源、公司與日期配對，不看初篩結果。主動搜尋命中回原等待，另由研究判讀。正式來源、未納入的試用帳號、10D 獨立雷達各計，不能以影子資料抵正式漏接。兩項 9E 影子試驗由 10F 聯合驗收，不自動排除或結束研究。

**逐輪交接**　`radar_gaps` 從同批搜尋的原始網址與標題建立觀察紀錄。當輪發現與前輪候補聯集，逐個對回已在原帳、本輪補收或仍待補收，三者互斥。依既有網址正規化識別去重，初次移轉與後輪重見都保留最早可核日期。補查前的既有集合、上一輪來處、實收及候補綁定到 Daily 當輪套用摘要。額度只採當日上一輪已提交的逐筆收據。準備、套用和驗收均不從原帳日期猜測先前批次。原帳的首次收件日、補收日、識別和來源必須與當日收據一致。換版接手只對舊日期的排程收據作單向查核，逐筆核對已發明細；舊日另行手動補收而未列入者留在原帳，當日提示差異，不加入今日實收。驗收按當日額度及來源重播選取，不向現在的原帳借資料。補收未核標題只進待補讀，絕不倒填發布日。收件與候補沿用同一次原帳提交和日收據復原機制。只在已有候補範圍內承諾逐筆交接，無法從過去已覆寫的搜尋內容還原未知標題。10D 的獨立雷達仍單獨對照。

## 10. v0 Schema 的具體形狀

完整欄位表、vocab、claims 格式、`sole_source` 驗證規則見
[`../schema/graph_schema.md`](../schema/graph_schema.md)。

- **node** 帶內在慢變屬性（`ramp_difficulty_intrinsic`；`concentration_score` 為衍生值非手填）
- **edge** 帶關係型屬性（`substitutability`、`sole_source`、`structural_lead_time_weeks`、
  `ramp_execution`）
- `confidence` 只在不同 `origin_event` 之間累加（同一法說會多份摘要 ＝ 一個 origin_event）
- `consensus_coverage` / 股價 / 財務數字 → **不進圖**，進 Engine C

**三層 symbol 不可混用**（以 Sivers 為例）：研究行情是瑞典主掛牌 `SIVE.ST`（SEK）；
Google Sheet／execution authority 是 `FRA:2DG`（EUR）；Yahoo provider syntax 由
`identity/execution.py` 正規化成 `2DG.F`。快照對外仍回 canonical `FRA:2DG`。

---

## 11. 這份文件不涵蓋什麼

| 要找什麼 | 去哪 |
|---|---|
| 「我可以／不可以做什麼」 | [`../AGENTS.md`](../AGENTS.md) |
| 「這個詞是什麼意思」 | [`../CONCEPTS.md`](../CONCEPTS.md) |
| 「這件事怎麼跑」 | [`OPERATIONS.md`](OPERATIONS.md) |
| 「接下來要做什麼」 | [`ROADMAP.md`](ROADMAP.md) |
| 某個封閉字彙住哪、能不能擴充 | [`solutions/architecture-patterns/closed-vocabulary-registry.md`](solutions/architecture-patterns/closed-vocabulary-registry.md) |
| 36 筆歷史事故 → 六條 invariant → executable protection | [`refactor/historical-failure-matrix.md`](refactor/historical-failure-matrix.md) |
