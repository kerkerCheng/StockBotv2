---
title: "封閉字彙登記表：哪些集合是鎖死的、住在哪、能不能擴充"
date: 2026-07-31
category: docs/solutions/architecture-patterns/
module: cross-engine
problem_type: architecture_pattern
component: configuration
severity: high
applies_when:
  - 遇到一個真實世界的事實塞不進既有欄位／狀態／關係
  - 想新增一個 blocker、觀測欄位、graph relation 或 lifecycle 狀態
  - 發現自己把細節寫進自由文字的「Caveat:」「附註：」
  - 某個值寫得進資料庫卻不影響任何決策
  - 交接時要知道哪些地方改 config 就好、哪些要改 code
tags:
  - vocabulary
  - registry
  - config-driven
  - extension-points
  - taxonomy-vs-contract
  - blocker
  - engine-a
  - engine-c
  - engine-d
  - schema-evolution
  - drift-guard
---

# 封閉字彙登記表

## 為什麼需要這張表

2026-07-30 一整個 session 的大部分時間，花在同一件事上：**讀 Python 才知道某個集合是封閉的、邊界在哪**。

具體是這樣發生的：AXT 的 2026-07-08 8-K 揭露 11 家 PE 基金合計 RMB 324,404,508（約 US$49M）的贖回權，加上 Coherent US$22,288,500 可退預付款，或有流出上限約 US$71.3M——足以把淨現金從 +$29.6M 翻成 -$19.4M。這是會改變 `financial_resilience` 判斷的事實。它成功寫進 Engine C 的 append-only ledger，卻**完全不影響任何決策**，因為 `engine_c/checklist.py` 把五個項目寫死在 Python 裡，讀不到第六個。

寫入 schema 開放、讀取 schema 封閉。資訊不是無法分類，是讀取端看不到。

同一個 session 還撞到另外三個同型問題：Digit 與 Digit v5 沒有可表達世代關係的 relation；未上市公司因為 `research_ticker` 被當成核心 identity 欄位而永遠 unresolved；`_explicit_authorities` 內建一份只含 graph token 的白名單，讓 Engine C 的 authority 被靜默過濾掉。

## 判準：taxonomy 還是 contract

這是能事先判斷的那條線。問一句：**這個集合是在描述「世界上有哪些東西」，還是在描述「系統允許哪些動作／狀態」？**

**Taxonomy** — 世界會長出新品類，字彙必須留鬆，且應該住在 `config/` 或 `schema/`。財務事實類型、graph relation、技術指標、高風險屬性都屬此類。

**Contract** — 刻意有限才有意義，打開它是 bug 不是修復。執行 intent、使用者動詞、狀態機轉移、資本 record 類型、Confidence 的五軸三級都屬此類。Confidence 五軸尤其如此：它是評分骨架且已凍進所有既有 decision 的 payload，config 化會直接削弱「舊 decision 永遠引用原 digest」的稽核契約。

## 登記表

### 可自由擴充（改 config 就好，不動 code）

| 字彙 | 位置 | 擴充方式 |
|---|---|---|
| node_type／abstraction_level／role／relation／qualification_status／demand_proof_level／source_type／evidence_tier | `schema/vocab.json` | 加一項；`loader/validate.py` 讀同一份。2026-07-29 的 robotics ontology 就是這樣加的。⚠ 新增 `relation` 必須同步在 `schema/neo4j_setup.cypher` 預熱（`tests/test_robotics_ontology.py` 是這道剎車），並回答它算不算 counter path |
| 哪些 relation 算 counter path（讀圖的反向路徑） | `schema/vocab.json` 的 `counter_path_relation` | 明列，不是對 relation 名稱做子字串比對；**唯一 loader 是 `query/structure.py::counter_path_relations()`**（2026-09-25 Phase 2 Step 2.2；原 loader ~~`engine_d_runtime/adapters.py`~~ 於 Phase 0 退役，之間 `query/structure.py` 自己硬編一份）。同日移出 `constrained_by`（「又一個人繞不過它」是需求側證據、不是替代路線，plan A3），現在只收 `competes_with`。2026-08-06 從 `substitut／alternative／compete／counter` 四個 token 改來——那既猜不到該收的，也會誤命中名字裡剛好含 counter 的 relation |
| 公司 ID ↔ research／execution 識別 | `config/company_identity.json` | 加一列；`identity/registry.py` 是唯一 loader |
| 買得到嗎：市場規則與個別代號例外（2026-11-03 盲點修法第 19 條） | `config/execution_access.json` | 市場加一格要**先問使用者**買不買得到（`tests/test_execution_access.py` 要求名冊每個市場都在表上——新市場進名冊就紅；不得自己填「IB」讓它變綠）；例外加一格要出處、查核日、重查日（過了重查日自動失效，追蹤表 paper 過濾行列「例外過期」）。唯一 loader `identity/execution_access.py`；今天只決定追蹤表 paper lane 收哪些列 |
| 交易所報價單位 → ISO 結算幣別 | `config/currency_units.json` | 只登記 minor unit（GBp／ILA／ZAc…）；ISO code 形式的新幣別（TWD／JPY…）不必登記就自動通過。`identity/currency.py` 是唯一 loader |
| Engine C 人工觀測欄位 | `config/engine_c_observation_fields.json` | 加一項且 `gate_member` 必須為 false；`engine_c/observation_fields.py` 是唯一 loader |
| Blocker 說明與分類 | `config/decision_blockers.json` | 加 exact code 或 prefix；`shared/blockers.py` 是唯一 loader |
| Authority token（證據來自哪個引擎、哪個軸能引用） | `config/authority_tokens.json` | 加一項並指定 `owner`；`identity/authority_tokens.py` 是唯一 loader，Engine C 與 Decision Lab 共用 |
| Engine B lead `refs` 鍵名 | `config/lead_ref_keys.json` | 加一項並說明用途與 value type；`engine_b/lead_refs.py` 是唯一 loader，`annotate`／`advance` 拒絕未登記鍵 |
| 投資／beta 政策數值、持股覆蓋分類、daily routine 參數、信號來源 | `config/investment_policy.json`、`config/beta_policy.json`、`config/holdings_coverage.json`、`config/daily_routine.json`、`config/signal_sources.json` | 各自為該領域的 numeric／設定 SSOT。⚠ `config/signal_sources.json` 指的是 **Engine B 的 lead 來源登記**，與已移除的 beta 技術訊號無關，不要因為名字有 signal 就以為它也該拔 |
| sub 引文的可替代性語言字表（`sub_language_in_quote`） | `config/substitutability_language.json` | 改字表＝升 `version`、在 `_history` 記一行（寬窄兩版都存、只用 `active`）；唯一 loader `query/sub_language.py::load_language`。⚠ L19：字表不得出現在 `prompts/`、`skills/`（`tests/test_sub_language.py` 守著）——抽取端讀得到就會挑含這些字的引文，旗標恆亮。只印、不放閘 |
| 發布者引文的轉述字表（`relay`；2026-10-03 Phase 6 Step 6.4） | `config/relay_language.json` | 同上一列的形狀與規則（同一個 `load_language`；loader `query/origin_resolution.py::get_relay_language`）。用在「發布者 origin、主詞是名冊公司」那一格：過了 `publisher_lifts` 的文件裡要有一段具名主詞、不含任何一個詞的引文才算外部印證；宣告 `origin_linkage=independent` 的文件不套。⚠ 加詞只會讓標籤更保守，但它**有行為後果**（證據等級）——加之前用樣本量過（plan §14 #6）。L19 守門 `tests/test_relay_language.py` |
| Beta sleeve 目標配置比例 | `config/target_allocation.json` | 加／改一個 sleeve 的 `target`／`band`；`portfolio/policy.py` 是唯一 loader。⚠ 它是**錨點不是 gate**：`band` 只是容忍區間，不歸零任何東西、不產生部位尺寸；真實風控仍只在 `config/beta_policy.json`（槓桿 cap）與 `config/investment_policy.json`（5% 單筆上限）。查證：`python -c "import json;d=json.load(open('config/target_allocation.json'));print(d['basis'], sorted(d['sleeves']))"` |

> ⚠ `config/*.json` 在 `.gitignore` 中**預設被忽略**（該目錄放 Google service account 憑證），靠白名單開例外。新增 config 檔一定要補 `!config/<name>.json`，否則 fresh clone 與另一個 agent 會缺檔而整個功能靜默失效——本機因為檔案在，測試還會全綠。2026-07-30 一天內踩到兩次。`tests/test_config_tracking.py` 是這道剎車。

### 刻意凍結（不要打開）

| 字彙 | 位置 | 為什麼凍結 |
|---|---|---|
| Confidence 五軸 | `shared/assessment_axes.py` 的 `AXES` | 評分骨架，已凍進所有既有 decision payload。⚠ 與 `alpha/contracts.py` 的 `AXES`（新五 score）**同名不同物**——舊軸問「證據多強」，新 score 問投資問題。2026-12-12（9D.7）起沒有程式讀者：舊軸→新 score 的轉換器 ~~`alpha/legacy_axes.py`~~ 與最弱軸判定、每軸研究提示一起刪，只剩字彙給讀歷史的人認 |
| 證據充分度三階序數 | `shared/evidence_levels.py` 的 `LEVELS` | 次序本身是排序鍵。⚠ 2026-09-04 前 ~~`decision_lab/sizing.py`~~ 與 `alpha/levels.py` **各存一份**，靠一句註解同步而無測試——漂掉不報錯，只讓排序悄悄變了。當時兩層都消費它且它不擁有 authority → shared；同一物件由 `tests/test_alpha_evidence_quality.py` 用 `is` 守 |
| 觀測欄位的核准分級 | `config/engine_c_observation_fields.json` 的 `verifiability`（`mechanical`／`judgment`） | 決定寫入要不要 pq2。判準是**可否確定性重導**（L10「今天重新取一次拿得回來嗎」），不是「存哪張表」。⚠ 未宣告 fail safe 當 `judgment`；`mechanical` 換來寫入端強制 JSON 數值（拿掉人工閘門的補償控制）。與 `gate_member` 是不同的軸，但**交集必須為空** |
| 圖 metadata 可回填的屬性 | `loader/source_dating.py` 的 `BACKFILLABLE_PROPERTIES`（`published_at`／`retrieved_at`） | 同一條「可否確定性重導」判準延伸到圖（2026-09-04）。**這是白名單不是黑名單**：擴充前先問「這個值是印在文件上、任何人重讀都得到同一個數嗎」。不是的話它是判讀，走 graph admission（pq2 `ra_admission`）。⚠ `substitutability`／`sole_source`／`evidence_tier` 永遠不得加進來 |
| SourceDoc 定日方法 | `loader/source_dating.py` 的 `DATING_METHODS`（`url_path`／`filing_metadata`／`document_masthead`／`event_date`） | 每個 method 代表「一種可被接受的日期來源」，新增一個要同時想清楚 **audit 怎麼抽查它**（`audit/checks.py::check_point_in_time`）。⚠ **刻意沒有「抓到的那天」**：ingest 日期冒充 `published_at` 會讓所有東西看起來都是最近才發表的，回測會因此在每個歷史時點看到全部證據 |
| 財務核驗清單五項 | `engine_c/checklist.py` 的 `items` | L9 前置條件 #3。`gate_pass` 對全體取 `all()`，加第六項會讓**所有既有標的**的 gate 退化。⚠ 舊稱「Watchlist 升格 gate」已停用（該層 2026-09-02 除役），五項本身未廢止 |
| 營運假設的 driver | `alpha/fundamental/contracts.py` 的 `ASSUMPTION_DRIVERS`（`revenue_growth`／`operating_margin_delta`／`interest_and_other_net`／`tax_rate`／`nci_attribution`／`diluted_shares`） | **contract 不是 taxonomy**：每個 driver 對應 FY+1 因果橋的一段算術（⚠ 橋已於 2026-09-23 Phase 0 退役；driver 今天是 append-only 假設紀錄的身分與 `DisproofCondition.invalidates` 的封閉字彙），多一個 driver 就要多一段算術＋測試；自由字串會讓「寫得進 ledger 卻不影響任何數字」的假設出現（訊號二）。單位跟著 driver 走，寫入端驗 |
| 假設的知識種類 | 同檔 `ASSUMPTION_BASES`（`observation`／`heuristic_proxy`／`session_judgment`） | 是 read model `Basis` 的**子集**（`tests/test_alpha_view_fundamental.py` 斷言），刻意沒有 `deterministic`——輸入假設永遠不是確定性事實，確定性的是橋的算術 |
| 會計口徑 | 同檔 `ACCOUNTING_BASES`／`CONSENSUS_BASES`（⚠ `COMPARISON_STATUSES` 已於 2026-09-23 隨內部 vs 共識的數值比較退役） | `unverified` 口徑不得與任何口徑相減。多一種「不可比」要先想清楚 renderer 怎麼呈現它 |
| FY 別共識的指標與期間種類 | `engine_c/db.py` `consensus_estimates` 的 CHECK（`metric IN ('eps','revenue')`、`period_kind IN ('fiscal_year')`） | 同時是 DB 約束，需配 migration；季度期間要進來得先決定季度結束日的解析規則（`shared/fiscal.py` v1 只做年度） |
| lead 狀態機 | `engine_b/leads.py` 的 `ALLOWED_TRANSITIONS` | 狀態是行為不是分類；加狀態本來就要加邏輯 |
| 常規授權類別（哪些 pq2 類型的 go 只是注意力 gate） | `config/standing_authorization.json`（`engine_b/standing_authorization.py` 是唯一 loader） | **不是擴充清單，是分類表**：`engine_b/todo.py` 的 `ITEM_TYPES` 每一種都必須落在 `authorized` 或 `never` 其中之一，漏一種 loader 就拒絕載入——新增 pq2 類型時逼你先回答「它攔的是注意力還是 authority」。四個 authority gate 的類型永遠在 `never`；付費取得永遠要 exact 金額核准（`skip_when_hint_mentions`）。consumer 是 `todo standing-go`，使用者明示 pending 與在等世界的項目不碰 |
| decompose 提案（pq2 `manual` 的 `decompose:<slug>` ref） | `engine_b/decompose_proposals.py` 的 `REF_PREFIX`／`MAX_OPEN`／`breadth_check` | 鑄號前三道判準都是機械的：新錨（`config/sector_anchors.json`＋coverage 快照）、drop 過沒新 lead 不重生（pool ground truth）、open ≤2。放寬任何一道都會把「建議只由 pool ground truth 導出」那條再踩一次 |
| 拆層提案（pq2 `manual` 的 `decompose:layer_<鍵雜湊>` ref，2026-12-12 Phase 9D Step 9D.5）與缺層帳的決定／處境 | `engine_b/decompose_proposals.py` 的 `LAYER_REF_PREFIX`／`layer_loop`（與上一列共用 `MAX_OPEN`／`dropped_before`）；`engine_b/missing_layers.py` 的 `DECISIONS`（不拆／撤回／拆／不養）、`DECISIONS_WITH_LEADS`、`DECISIONS_RESTING`、`STANDINGS`（ask／reask／declined／queued／closed）、`RESEARCH_SETTLED_NO_ADMIT`；門檻數值住 `config/missing_layer_threshold.json` | 每一個值都有行為後果：多一種決定＝`load` 的驗證、`standing`、`discovery_map.missing_layer_fates`、每日頁與短版 ③ 的讀法、CLI 都要一起改（不養就是這樣加的，一個 commit）；`DECISIONS_RESTING` 多一個＝多一種「收起來、新線索才重問」；`RESEARCH_SETTLED_NO_ADMIT` 多一個狀態＝多一種「研究題算到終局」的路——放寬它會把還在跑的研究題所在的層收成「不養」（停放而還在等的照 `leads.trace_wait_plan` 另擋）。門檻家數與買方資本承諾的字是使用者的決定（plan 9D.5 L11-6：看得出搬運而程式分不出的記 failure log，不自己放寬或收緊） |
| 找帳號「是」的去向（2026-12-13 Phase 9D Step 9D.10） | `engine_b/source_scout.py` 的 `LANDINGS`（lead／have／skip）與 `LANDING_ROUTES`（gap／trail） | 三種去向各自要帶依據，寫入端拒收字彙外與沒有依據的——加第四種（例如「之後再看」）等於開一個不會到期的等待，計數器就再也歸不了零。倒著找不在 `LANDING_ROUTES`：它的「是」對的是已經在帳上的事件。`LANDING_STATES`（unlanded＋三種去向）給待做清單的涵蓋登記表列舉——加一種去向沒登記落在哪一格，`tests/test_todo_ledger.py` 就紅 |
| 找帳號：無人值守的身分送得了哪幾條路（2026-12-14 Phase 9D） | `engine_b/source_scout.py` 的 `UNATTENDED_ROUTES`（只有 weekly） | 白名單：寫入身分不是互動 session 時，表外的路在送出前被拒絕（不佔位、不記帳）。往裡加一條路＝讓沒有人在場的行程多一種花錢的方式——那是付費決定（使用者的），而且要在同一個 change 做 sandbox impact review |
| 佇列段序（有工作的狀態 → 誰來取） | `engine_b/queue_segments.py` 的 `SEGMENTS`（＋`LEAD_STATUSES`／`WATCH_STATUSES`／`DISPATCH_STATUSES`／`NOT_WORK`） | 每一段必須指得出 consumer（沒有 consumer 的段就是黑洞，registry 在 import 時拒絕）。**新的工作狀態要先在這裡登記段與 consumer，再寫產生它的程式**——反過來做，`audit invariants --only QueueSegments` 會在第一筆資料出現當天 FAIL（2026-09-08 實測 39 個 fired watch 與 27 檔 forward view 就是這樣躺了一週沒人取）。`cost`（mechanical／research）決定吃不吃 `drain_limit_per_run` |
| thesis 生命週期狀態機 | `thesis/pending_lifecycle.py` 的 `ALLOWED_TRANSITIONS` | L7 的語意骨架；`retired` 刻意是終局。開啟它等於改變 thesis 的意義，不是補字彙 |
| 使用者動詞 | `engine_b/todo.py` 的 `VERBS`（`engine_b/batch.py` 另有一份含 `skip`） | 對話介面契約 |
| 資本 authority record 類型 | `shared/capital_authority.py` 的 `_ALLOWED_TYPES` | 2026-07-30 定案只保留 cash_floor 與 credit_facility |
| 三條線：快篩欄位與做深卡的假設檔契約（2026-12-07 Phase 9B） | `alpha/three_lines.py`：`SCREEN_CELLS`（快篩九欄）、`SPEC_BLOCKS`（假設檔十塊必填，前三塊＝財報三陷阱）、輸入的四種形狀（事實／`none` 查過沒有／`absent` 查不到／假設區間）、`TRACKS`（軌別四類）、`CANCELLABILITY`（訂單可否取消六種）、`SCALES`（倍率七種）、`SUMMABLE`（收「幾格相加」的九格）；`alpha/providers/three_lines.py`：`RECON_ITEMS`（對帳五項）、`RECON_STATUS`（一項的四種結果）、`SCALE_EVIDENCE`（倍率的旁證兩種）、`EXPLAINABLE`（寫了說明才收的兩種警告）、`CARD_VIEW_STATUS`、`STALE_STATES` | 每一項都有行為後果，不是分類：快篩多一欄＝多一個由現價導出的數（輸出鐵則 a 要重審，`tests/test_three_lines.py` 的 `FROZEN_CELLS` 要跟著改）；假設檔多一塊或多一種輸入形狀＝計算核要多一段算術與「缺席怎麼算」（`none` 在算術上是 0、`absent` 不是 0——多一種形狀沒想清楚這件事，缺席就會幫卡片加分）；`SCALES` 是 `scale` 填錯的第一道擋（少寫一個 0 就不在裡面）；`SUMMABLE` 多一格＝多一個「合計是程式加的、引文裡找不到那個數」的地方（要說得出財報上真的會把它拆成幾列，而且想過重複計算由誰把關）；`RECON_STATUS` 多一種結果＝卡頭的提醒（`check_notes`）與 CLI 都要多認一種；`SCALE_EVIDENCE` 多一種旁證＝多一條「不必印沒核」的路（是放寬，要說得出它憑什麼替倍率作保）；`EXPLAINABLE` 多一種＝多一類「寫一句話就能進帳」的差異；`TRACKS` 是 CONCEPTS 的四類、只當標籤——要讓它進狀態、排序或尺寸得先改 `AGENTS.md`。缺席的種類不另立，沿用 `alpha/absence.py::ABSENCE_KINDS`。⚠ 換算尺、對帳容忍、最少年數是數值，住 `config/three_lines.json`，不在此列 |

### 會再咬人（是 taxonomy，但目前寫死在 Python）

| 字彙 | 位置 | 會觸發它的具體事實 |
|---|---|---|
| 技術指標欄位 | `engine_c/technical.py` 的 `_METRIC_COLUMNS` | 想看相對強弱（vs QQQ）、ATR、Bollinger。同時是 DB 欄位，需配 migration。⚠ 2026-08-29 起這裡只放**位置指標**（`range_percentile_252`、`drawdown_252`、`distance_sma_*`）；動能指標已移除，新增前先讀下方註記 |
| 高風險屬性 | `thesis/evidence_manifest.py` 的 `HIGH_RISK_ATTRIBUTES` | 學到新的危險屬性型態時（L11 那類體悟） |
| edge 衝突處理動作 | `loader/edge_resolution.py` 的 `ALLOWED_ACTIONS` | 需要「scope 切分」「移到 dated observation」時 |

> authority token 曾在此區。2026-07-31 已收斂為單一權威 `config/authority_tokens.json`——先前判斷「`decision_lab` 不得反向依賴 Engine C 所以無法合併」是過度套用分層規則：該規則擋的是依賴 Engine C 的 runtime authority，而 `decision_lab` 本來就直接讀 `config/`（beta_policy、decision_blockers、holdings_coverage、signal_sources）。改讀中立 loader 後三份副本剩一份，漂移不再可能發生。

### 已移除（不是「可以擴充」，是不得回填）

| 字彙 | 原位置 | 移除日期／commit | 為什麼 |
|---|---|---|---|
| 軸 → authority 對照 `AXIS_REFERENCE_AUTHORITIES`（＋`_ENGINE_C_AUTHORITIES`／`_GRAPH_AUTHORITIES`） | ~~`decision_lab/sizing.py`~~／~~`decision_lab/context.py`~~ | 2026-09-23 Phase 0 Step 0b.4（2/3） | Engine D 研究側（五軸 sizing／context 凍結）整組退役；token 字彙本身留在 `config/authority_tokens.json`，Engine C 端由 `engine_c/observation_fields.py` 的 `KNOWN_AUTHORITIES` 讀 |
| 執行 intent `_INTENTS`（research／paper／live） | ~~`decision_lab/workflow.py`~~ | 2026-09-23 Phase 0 Step 0b.4（2/3） | 舊 Decision Store 凍結唯讀、不再建 decision；live 收據改住 `library/trades/trade_log.jsonl`（`scripts/record_trade.py`） |
| Beta 三態系統動作 `CONTRIBUTE REVIEW`／`HOLD`／`PAUSE CONTRIBUTION` | `portfolio/allocation.py` | 2026-08-29 `6aa31de` | beta 不再回答「今天該不該投」，只回答距目標多遠與在什麼水位 |
| `signal` 整區：`tiers`（含 `rsi_at_most` 45／40／35）、`baseline_pace`、`allowed_paces`、`repeat_after_sessions`、`stretched_above_sma200` | `config/beta_policy.json` | 2026-08-29 `6aa31de` | 2026-08-01 三次回測 0 勝 3 敗（見 `AGENTS.md`「技術訊號的地位」）。拔的是**已被量測為有害**的東西，不是精簡 |
| `campaign_budget_fraction_by_sleeve` 與「本輪可評估上限」概念 | `config/beta_policy.json`、`portfolio/allocation.py` | 2026-08-29 `6aa31de` | `self_funded_supported_range` 已重新定義為可部署現金本身，不再乘 pace |
| RSI／MACD／`sma_50_slope` | `engine_c/technical.py` 的 `_METRIC_COLUMNS` | 2026-08-29 `6aa31de` | 從計算與寫入徹底移出，不是只停止顯示 |
| 估值方法 `VALUATION_METHODS`（＋`METHOD_PARAMETERS`／`METHOD_FUNDAMENTAL_INPUT`／`FAIR_VALUE_FORMULA`／`METHOD_ACCOUNTING_BASES`）與 horizon／entry 判準 | ~~`alpha/valuation/contracts.py`~~／~~`alpha/valuation/model.py`~~（整個 `alpha/valuation`、`alpha/implied_return` 套件與 `alpha/providers/{valuation_assumptions,horizon_assumptions,valuation_drift}.py`） | 2026-09-23 Phase 0 Step 0b.1b（C／H 組） | 估值鏈整條退役（ROADMAP Phase 0／G3：財務只回答三個是非題，**不得長回估值模型**）。方法字彙沒有新家——「已定價嗎」的主參照是自己的歷史，不設倍數、不設門檻。三本 private ledger 檔案留在 `library/private/alpha/{valuation,horizon,entry_criteria}/`（L10），但沒有讀寫入口 |
| FY+1 因果橋：`MODEL_VERSION`／`BRIDGE_VERSION`／`COMPARISON_STATUSES`／`OPINION_STANCES`／`opinion_stance` | ~~`alpha/fundamental/bridge.py`~~／~~`alpha/fundamental/model.py`~~（`contracts.py`／`assumptions.py`／`compare.py` **留**：資料契約、ledger 邏輯、口徑核實）；測試 ~~`tests/test_fundamental_model.py`~~ 退役，資料夾具搬到 `tests/fixtures_fundamental.py` | 2026-09-23 Phase 0 Step 0b.1b（C／H 組） | 內部 FY+1 預測是估值鏈的第一節。`ASSUMPTION_DRIVERS`／`ASSUMPTION_BASES`／`derivation`／`OPINION_BEARING_DRIVERS` **留**——它們是 append-only 假設紀錄的身分與寫入驗證字彙，不因模型退役而改（L10） |
| **`luna-reviewer` skill ＋ `luna_operator` custom agent**（觸發詞 `$luna-reviewer`／`Luna reviewer：`、`agent_type="luna_operator"`、~~`skills/luna-reviewer/SKILL.md`~~、~~`.codex/agents/luna-operator.toml`~~、~~`tests/test_luna_reviewer_skill.py`~~） | `skills/`＋`.codex/agents/` | 2026-09-04 | **量測後退役，不是嫌它醜。** 2026-08-01 上線，實際使用 **2 次**（`luna_reviewer_2026-08-01_pq1_5` 4 筆 lead、`luna_reviewer_2026-08-02_pq1_10` 6 筆），之後 **34 天／744 個 commit 零使用**；`.toml` 自上線日起未再修改。<br>兩個原因：①**成本模型變了**——subagent 每次 spawn 都是冷啟動、要重新推導主代理已有的 context，便宜模型省下的往往被 context 重灌吃掉，這很可能就是它兩天後就沒人再用的原因；②**原生功能已覆蓋**——各 harness 的 subagent 本來就能指定便宜模型與唯讀型別（Claude Code 的 `Agent(model=…)`＋唯讀 `Explore`；Codex 的 custom-agent 機制）。<br>⚠ **真正重造的輪子是疊在上面那 95 行 skill 協定層**，不是 Codex 原生的 `.toml` 設定；退役時兩者一起拔，是因為 `.toml` 沒有 skill 也沒人會去叫它。<br>⚠ **授權邊界沒有跟著消失**：「回傳只是 review packet 不是 authority」「主代理是唯一 writer」「不得委派寫入／graph admission／pq2 resolve／thesis mutation／資本／commit-push」已改寫成 provider-neutral 版本留在 `AGENTS.md`「協作與邊界」。<br>⚠ `library/leads/pending_leads.json` 裡兩批 `research_run: luna_reviewer_*` 標記**刻意保留**——那是 append-only 的稽核痕跡，不因工具退役而改寫。 |

> **標記慣例：** 本區用 ~~刪除線~~ 標的路徑代表**該檔案本身已被刪除**，
> `tests/test_config_tracking.py::test_paths_cited_as_removed_are_actually_gone`
> 會斷言它們真的不在了（宣告移除卻還在＝移除沒做完）。沒有刪除線的路徑是
> 「東西**從這裡**被移除」，檔案本身仍存在。

⚠ **這一區與「可自由擴充」的差別是方向性的：** 上面那些不是「暫時沒用到」，是**測過而且輸了**。
把它們改名成「熱度」「節奏」「水位」再放回排序或尺寸，等於換名字重來一次同一個實驗——
`AGENTS.md` L14 第 2 點（gate 本身也要被驗證）與「相對水位只呈現、不參與排序」是同一條線。
位置指標（52 週區間位置、距高點、距 SMA200）之所以留著，正是因為它**不決定任何金額也不排序**；
一旦有人拿它排序，它就變回訊號。
查證：`python -c "import json;print(sorted(json.load(open('config/beta_policy.json'))))"` 不應出現 `signal`。

## 兩個實用訊號

**訊號一：你開始把細節塞進自由文字。** 當你（或 agent）寫下「Caveat:」「附註：」「這個數字其實是…」，那就是撞到封閉讀取字彙了。系統裡有現成證據——AAOI 的 manual field 值是這樣的：

> `...Customer Concentration. Caveat: Q1 的 74.5% 是應收帳款集中度，不是營收占比；不得混用。`

那不是註解風格，是症狀：裝不進欄位的資訊被逼進機器讀不到的地方。這個訊號比讀 code 早得多。

**訊號二：某個值寫得進去卻不影響任何決策。** 如果你新增了一筆資料，然後任何 gate、軸、brief 都沒有變化，那它就掉進了讀取端的盲區。

## 加欄位的判準

不是「這個現象很複雜所以需要新欄位」，而是：**任何會改變決策的事實，都不能只住在自由文字裡。**

三層切分：**結構化欄位**（有限、已登記、階層式）承載機器要讀的部分；**自由文字**承載細節與 nuance；規則是會改變決策的維度才需要進字彙，其餘全部留給自由文字。這也回答了「字彙會不會無限長」——不會，因為門檻是「會不會改變決策」，不是「複不複雜」。

## 相關

- 判準源頭：AGENTS.md 的 L2（不要在動工前追求完美 schema：表的形狀鎖死、字彙留鬆）與 L4（屬性歸位三分）
- [`knowledge-graph-data-quality-and-engine-c-join-key.md`](knowledge-graph-data-quality-and-engine-c-join-key.md)：Engine A→C join key 為何必須是靜態 registry
- [`engine-d-content-addressed-decision-context.md`](engine-d-content-addressed-decision-context.md)：為何評分骨架不能熱改

---

## ⚠ 2026-09-03 路徑更新（Phase 3 搬遷）

本表的 loader 路徑已隨 Alpha Research Refactor 的 Phase 3 更新。**字彙內容與擴充判準一字未改**，只有檔案位置變了：

- `decision_lab/capital_authority.py → shared/capital_authority.py`
- `decision_lab/blockers.py → shared/blockers.py`
- `decision_lab/beta_policy.py → portfolio/policy.py`
- `decision_lab/beta_monitor.py → portfolio/allocation.py`

搬遷理由是斷相依環（實測 `decision_lab` 涉及的環 3 → 1）。舊路徑留有 module aliasing shim，所以既有 import 仍可用；shim 清單與「它真的只是 shim」的驗證見 `tests/test_layer_separation.py::TRANSITIONAL_SHIMS`。

⚠ **這張表會過期，而 `tests/test_config_tracking.py` 是它的剎車**——本次搬遷正是被那兩條斷言抓到的（登記表指向已不存在的符號）。