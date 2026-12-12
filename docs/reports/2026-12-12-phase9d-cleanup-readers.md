# Phase 9D Step 9D.7 大掃除：讀者表（2026-12-12）

> 做法照 9C.6：每個候選先 grep `alpha/`、`briefing/`、`webapp/`、`crons/`、`engine_b/`、`engine_c/`、`scripts/`、`skills/`、`tests/`、`config/`，
> 列出活讀者；**沒有活讀者才刪，測試跟機制走（同一個 commit）**；有活讀者的留下並寫一句為什麼。
> 「活讀者」＝非測試的程式碼 import 或呼叫；docstring、註解、`docs/` 的歷史紀錄不算。

## 1. 死碼

| 候選 | 活讀者（grep） | 處置 | 測試 |
|---|---|---|---|
| `scripts/repricing_check.py` | 0（只有 retired grep 的 keep-list 一列） | 刪；keep-list 減一列 | 無 |
| `alpha/legacy_axes.py`（舊五軸→新五 score 轉換器） | `alpha/__init__` 匯出、`scripts/dualrun_axis_conversion.py`、`tests/test_alpha_legacy_conversion.py`；`shared/assessment_axes.py`、`shared/evidence_levels.py`、`alpha/levels.py` 只在註解提到 | 刪，連同匯出、dual-run 腳本、keep-list 三列（E 兩列、G 一列） | 測試檔刪；裡面守**活程式**的四條（L8 獨立來源門檻、沒有 origin 的引用照算、降級理由與數值一致、整體證據品質不是閘門）搬到 `tests/test_alpha_evidence_quality.py` |
| `alpha.evidence_quality.from_legacy_level`、`alpha.levels.level_to_score` | 只有 `legacy_axes` 與 `alpha/__init__` 匯出 | 隨轉換器刪 | 無（原本只經轉換器測） |
| `shared/assessment_axes.py` 的 `axis_sort_key`、`weakest_axis_of`、`AXIS_RESEARCH_PROMPT` | 0（最後一個讀者是 `legacy_axes.legacy_weakest`；`decision_lab/sizing.py` Phase 0 已刪） | 刪三個；**`AXES` 留**——閉合字彙登記表把它列為凍結字彙（舊店 payload 的軸名），`tests/test_config_tracking.py` 釘它的位置 | keep-list 的 G 一列減（檔頭不再提舊店模組名） |
| `shared/evidence_levels.py` | `alpha/levels.py`（活） | 留；檔頭改寫成現況（拿掉已刪的消費端），keep-list 的 G 一列減 | — |
| `scripts/verify_test_nonvacuity.py` 的對應條目 | — | 指向轉換器的 4 條刪；「證據品質上限不套用」改指 `tests/test_alpha_vertical_slice.py::test_ceiling_is_applied_per_axis_not_globally`；「三階序數又被抄成第二份」原指的 `tests/test_weakest_axis.py` Phase 0 已刪（Phase 2 plan §R2-a #8 記過），補回同名測試到新檔；dual-run 對照器兩條隨判定函式刪 | 兩條改指向的 `--only` 實跑：突變後變紅 |
| `alpha/gap_closure.py` | `consensus_progress`：`briefing/alpha_view/builder.py`；`bet_convergence`：`scripts/outcome_if_settled_today.py`（positions kind 的 V4） | **兩支都有活讀者，一行不刪** | — |
| `alpha.capture.capture_series`、`PER`；`alpha.providers.capture.page_capture`、`NO_QUARTERLY_REVENUE`（「吃到多少」） | 0（9C.6 拆了 `capture` 鍵後 materialize 不再呼叫） | 刪；**`quarter_fx`／`tw_quarters`／`fiscal_quarters`／`usd_quarter`／`company_quarters`／`fx_tables`／`SEMIANNUAL_ONLY` 留**——路徑上各層（`alpha/path_layers.py`、`alpha/providers/path_layers.py`）在用 | `tests/test_capture.py` 的比值與每頁組裝三條改成直接測共用的 `usd_quarter`／`company_quarters`／`fx_tables`；`tests/test_edinet_history.py` 的半年營收缺席 kind 改測 `company_quarters` |
| `alpha/revenue_mix.py`、`alpha/providers/revenue_mix.py`（「營收從哪來」＋`bet_share`） | 0（只有測試；`alpha/cli.py`、`alpha/three_questions.py`、`briefing/alpha_view/builder.py` 命中的是 payload 鍵名 `revenue_mix`，不是這個模組） | 刪兩檔 | `tests/test_revenue_mix.py` 刪；`tests/test_tw_region_revenue.py` 的讀取端兩條刪（engine_c 解析器的測試全留）；`tests/test_observation_relations.py` 的「同一條規則」一條刪（規則住 `engine_c.manual_observations.live_rows`，同檔其餘測試守） |
| `alpha/event_reaction.py`、`alpha/providers/event_reaction.py`（事件之後跟組比） | 0（只有測試） | 刪兩檔；`webapp/materialize.py::_event_context` **留**（故事頁的等待狀態在用），docstring 改掉指向已刪模組的那句 | `tests/test_event_reaction.py` 刪 |

**keep-list 條目數：267 → 261**（＋I 組 20 不變）；`python scripts/retired_mechanism_grep.py` 三個驗收數 0／0／0。

### 刪完才看得到的（只記）

- **`briefing/analyst_view/page_schema.py` 的元素仍點名 `@capture_ratio`、`@revenue_mix`、`@bet_share`、`@event_reaction`**；`fill_table` 只剩測試呼叫（9C.6 起 materialize 不再算逐檔的填得滿表）。
  元素清單是有版本的頁面合約（`PAGE_SCHEMA_HISTORY`），前端只從它讀塊名與燈名——改它是合約升版，不在死碼這一項；**只記**。
- **台股年報地區別（`engine_c/tw_region_revenue.py`）的讀者只剩心跳那一行**（`crons/heartbeat.py::_tw_region_revenue_line`，印幾檔有值、落後幾檔、提示跑 backfill）。
  頁上不再印地區別之後，那一行催的是一份沒有畫面在讀的投影（INV-4 的形狀：producer 指不出 consumer）。抓取本來就只是互動入口、不排程（`tests/test_codex_daily_permissions.py` 守）；
  心跳那一行要不要拿掉是呈現的事，**只記**，留給 9D.9 收尾一併看。
- **空跑檢查還有 3 條壞掉的舊條目**（131 條裡；本步之前就壞、與這一串無關）：「放寬引用解析（authority laundering）」錨點在 `alpha/models/session_assessor.py` 找不到；
  「撤回 abstention 之後語意沒有回復」指的 `tests/test_absence_semantics.py::test_a_retracted_abstention_falls_back_to_not_yet_recorded` 不存在；「serve 端 import 了會重跑模型的東西」錨點在 `webapp/api.py` 找不到。**只記**。

## 2. `decision_lab/` 隔離凍結

**誰 import 舊店**（AST 掃整個 repo，不含 `.venv`、私有區、點開頭的資料夾；含函式內的延遲 import）——這 13 個檔就是
`tests/test_layer_separation.py::DECISION_LAB_READERS` 的允許清單：

| 讀者 | 讀什麼 | 為什麼留 |
|---|---|---|
| `audit/sources.py` | `bootstrap.open_readonly_store` | 跨層 invariant 要讀舊店 |
| `briefing/alpha_view/sources.py` | `coverage_queries.company_decision_facts` | research 面板的歷史 catalyst／disproof／expiry |
| `engine_b/disproof.py` | `open_readonly_store`＋`coverage_queries.latest_coverage_assessments` | 心跳「凍結歷史 N（不盯）」只印數 |
| `engine_b/routine_config.py` | `open_readonly_store`→`list_operational_cohorts` | tracked ticker 的來源之一 |
| `scripts/capture_alpha_fixtures.py`、`scripts/capture_golden_fixtures.py` | `open_readonly_store`→`list_operational_cohorts`／`get_decision` | 擷取歷史夾具 |
| `scripts/catalyst_watch.py` | `coverage_queries.latest_coverage_assessments` | daily 固定入口 |
| `thesis/generate_lane_memo.py` | `open_readonly_store`→`latest_variant_perception_for_company` | lane memo 讀舊的 variant perception |
| `webapp/materialize.py` | `open_readonly_store`→`capital_expression_counters` | positions kind |
| `tests/test_alpha_view_brief.py`、`tests/test_decision_store.py`、`tests/test_decision_store_readonly.py`、`tests/test_private_export.py` | store／bootstrap／coverage_queries | 守唯讀、WAL、匯出與 as-of 過濾 |

`briefing/sources.py` 用 `getattr(store, "open_live_positions")` 讀注入進來的 store、`shared/private_export.py` 用 Protocol 讀
`table_count`／`lifecycle_invariant_violations`——它們不 import 舊店，所以不在清單上，但那三個方法是真讀者、照留。

**新加的守衛（三條，各有空跑突變、實跑變紅）：** 只有清單上的檔可以 import 舊店；清單不得留著已經不讀的檔；舊店自己不得
import `alpha`、`briefing`、`webapp`（沒有 composition root 例外——原本的方向測試豁免 `cli.py`、也不管 `webapp`）。

**刪掉的（沒有任何呼叫端，含測試）：** 用 AST 列出每個頂層類別、函式、方法，在全 repo 數名字（排除 `.venv`、私有區、`docs/`、
`.pytest_tmp` 的測試暫存副本），0 次的刪、刪完再數一次抓連帶，共五輪；名字只出現在註解或 docstring 的照 0 算（逐一 grep 核過）。

- `decision_lab/adapters/`（整個子套件；`execution_aliases` 沒有任何 import）
- `models.py`：12 個類別與函式、4 個常數（`SignalInput`、`MarketObservation`、`CaptureResult`、`ShadowBaseline`、`ProbeRecord`、`ContextBundle`、
  `CoverageResult`、`research_status_of`、`ProbeSizingResult`、`DecisionExecutionResult`、`PreparedAction`、`OutcomeResult`，以及
  `RESEARCH_STATUSES`／`ATTENTION_STATES`／`TERMINAL_LIFECYCLE_STATUSES`／`_LEGACY_PAPER_STATUS` 四個常數）；剩 `LifecycleResult`（`current_lifecycle` 在用）
- `store.py`：46 個方法（`bind_cohort_identity`、`capture_signal_inception`、`record_holdings_confirmation`、`record_variant_perception`、
  `freeze_context_bundle`、`transition_research_work_order`、`atomic_assess_probe`、`prepare_action`、`apply_live_override`、`apply_paper_amendment`、
  `trigger_review_required`、`backfill_shadow`、`close_lifecycle_with_outcome`、`record_coverage_assessment`、`reopen_lifecycle_epoch` 等寫入方法，
  與 `list_events`、`get_probe`、`get_context_bundle`、`latest_live_choice`、`get_outcome`、`get_coverage_result`、`latest_research_work_order` 等沒人呼叫的讀取方法、
  以及它們專用的私有輔助）；跟著沒用到的 import 一起收。**2,853 → 933 行。**

**沒刪、刻意留的：**
- `record_live_choice`、`record_live_fill`：拒絕樁，呼叫一律 `FrozenStoreError`（前者有測試呼叫；後者 0 呼叫端但與前者成對，刪了呼叫者會拿到
  `AttributeError` 而不是寫清楚的拒絕）。
- `ensure_cohort`、`append_event`：只有測試在用（建 tmp 舊店測唯讀、WAL、匯出）——plan 的判準是「含測試」，有測試呼叫就不算死。
- `rank_work_orders`＋`_work_order_lifecycle`：**0 個真呼叫端**，但 `thesis/lifecycle_schedule.py::checkpoints_by_ticker` 的 docstring 寫它是那張對照表的
  fail-safe 消費者；刪了那句就說錯，而 `thesis/` 在 coherent_cpo 的 `go` 之前不動（本步第 6 項）。**只記**——thesis 那邊能動時一起刪，連同
  `scripts/verify_test_nonvacuity.py` 指在 `_work_order_lifecycle` 裡那條突變。

**舊店讀取路徑一行不改的證據：** 留下的 30 個方法／類別本體，與刪前（HEAD）逐字比對，原文有變 0、新加 0（AST `get_source_segment`）；
只動了 import 行與檔頭 docstring。

**`library/private/decision_lab/decision_lab.db` 的 sha256：** 動手前 `E99D1C79FD22DBE1099F30C4E06F2D1188F26A8CBFA987A27CD8842530951810`，
刪完跑過全部舊店測試之後同一個值（`python -m decision_lab status` 也印同一個）。

**F-06 的矩陣列**（`docs/refactor/historical-failure-matrix.md`）寫的保護位置是舊店的重開路徑；舊店 2026-09-22 起凍結、不再寫 outcome，那條路徑
沒有呼叫端也走不到。矩陣是歷史紀錄，不改；**只記**。

## 3. 9C 交接小項（9C 結案 §5）

### (a) 個股 artifact 的 `view` 面板

量法：26 份個股 artifact 每個 `view` 鍵的位元組；讀者 grep `webapp/`（含 `static/`）、`crons/`、`engine_b/`、`scripts/`、`skills/`、`briefing/`、`alpha/`、`tests/`。
`overview` 是物化時從**完整的** view 在記憶體裡組的（`build_overview`），所以「存不存進檔」和「overview 讀不讀得到」是兩件事。

| 鍵 | 活讀者 | 處置 |
|---|---|---|
| `fundamental`、`accounting_basis_display`、`readiness`、`warnings`、`questions`、`panel_order`（六鍵合計約 491,201 位元組） | 存檔裡 0 個；`fundamental` 只有物化時的 `build_overview` 讀（讀記憶體裡那一份）；`readiness` 另有 artifact 頂層那一份（API 讀那一份） | **不存**（`webapp.materialize.VIEW_KEYS_NOT_STORED`） |
| `three_questions` | 前端 0，但**成交收據從存檔抄它**（`portfolio/research_receipt.py` 讀 `view.three_questions`；收據是 A5 append-only） | **照存**——拆了，下一筆成交的收據就少一格當時的判斷 |
| 其餘（`brief`、`readings`、`candidate`、`research`、`downside`、`wipeout`、`bet`、`argument` 等） | 前端有讀 | 不動 |

**體積（只印）：** 26 份合計 **9,879,735 → 9,160,626 位元組**（−719,109，−7.3%）；其中 `view` **5,545,060 → 5,050,921**。
守衛：`tests/test_webapp_materialize.py::test_the_view_keys_nobody_reads_are_not_stored_but_the_overview_still_reads_them`；
突變「個股 artifact 又把整份 view 寫進檔」「成交收據要抄的三題也被列進不存」實跑變紅。

### (b) `/api/v1/stocks` 的 `stocks`、`groups`、`view_counters`

讀者 grep 到 `crons/`、`skills/`、`scripts/`、`engine_b/`（plan 的 L11-6 第④問）：**0 個非測試讀者**；前端只讀 `list`、`calendar`、`by_layer`、`buyer_health`、`benchmarks`。
連帶沒有讀者的：`group_note`、`held_warning` 那一格（`list` 段自己的 `held_warning` 變數照在）、overview 的 `closure_terminal`、候選 overview 的 `sheet_verified`
（個股頁的「持股未驗」讀 view 的候選列，不讀這一格）、`api.py` 的 `_CLOSURE_LABELS`／`_group_of`／`_view_counters`。

合約測試守的兩件事**搬到還活著的鍵上**：
- **讀不到的說法**（四種缺席、settled、報價單位）：改從個股頁的 `overview` 讀（`tests/test_webapp_api.py::_overviews`）——同一份資料、還有畫面在讀。
- **組的字彙**：改守 `list.groups`——組序照字彙、組內照代號、日曆同一天照組序（`test_groups_follow_the_vocabulary_order_and_the_order_inside_a_group_is_alphabetical`）、
  組名照抄候選板不在 APP 重判（`test_group_is_copied_from_the_candidate_panel_not_re_derived_in_the_app`）、舊 artifact 標出來、沒有字彙就不分組。
  突變「日曆同一天不照組序、只照代號」實跑變紅；原守 `settled` 的突變對搬過去的測試照樣變紅。
- 「終局字彙只有一份」那條（`tests/test_closure.py`）改成守「APP 不再帶第二份終局標籤」。

`/api/v1/stocks` 回應現在九個鍵：`api_version`、`count`、`buyer_health`、`benchmarks`、`list`、`calendar`、`by_layer`、`unavailable`、`correlation_warning`（重啟 8790 後實打確認）。

### (c) 「近一年」兩個 owner → `shared/price_window.window`

兩邊（個股頁頂端價格格 `build_price_top`、三條線卡的快篩 `_bars`）改呼叫同一支：起點＝最後一根往前 365 天、**含起點那一天**，第一根晚起點超過 10 天＝沒蓋滿。
差異實算（239 檔本機日線，新舊規則各跑一次）：**2 檔說法變了**——
- **FRMI**：起點那天有收盤，舊快篩不含起點、新的含 → 52 週高點 11.79 → 15.25。不在候選板上（沒有敘事），只影響它若將來上卡時那一格。
- **KSHINTL.NS**：涵蓋 353 天，舊快篩的「≥ 335 天」說夠、新規則說第一根晚了 12 天 → 資料不足。它在候選板上，但快篩是卡上的脈絡格、**不是起始門的一項**，候選狀態不變。

守衛：`tests/test_price_window.py`（兩邊都含起點那一天、兩邊同時說第一根晚 12 天沒蓋滿）；突變「快篩的 52 週又不含起點那一天」「快篩又自己寫一份涵蓋天數門檻」實跑變紅。

### (d) 卡 ② 含現價的那一句不進候選板的新鮮度身分

`alpha.providers.briefs.priced_in_card_problems` 第二個分支（「已定價答量不到，但卡的 ② 算得出來」）原本把卡 ② 那一句（含現價算出的倍數）抄進失效理由、
經 `preconditions` 進 `freshness_identity`——股價一動，身分就變。改成只寫「數字看卡的 ②」、不抄那一句；第一個分支（卡也量不到）原本就不含價格數字，照舊。
**候選板命中：改前 0／130 列，物化後 0／130 列。** 守衛 `tests/test_priced_since.py::test_todays_price_does_not_ride_into_the_precondition_text`，突變實跑變紅。

### (e) 做完的頁上已退役的說法

寫入端拒收的退役記號表（`alpha.narrative.contracts.RETIRED_RULE_MARKS`）加「瓶頸排序」「structural_score」（Phase 0 退役的跨檔排序與它的分數）。
加之前先掃：**130 份現行敘事、故事帳 0 份帶到**——加進來不讓任何一頁退回名單。「排名」沒加：現行敘事有 3 處合法用法（產能排名、市佔排名）。
**誠實邊界：** AEHR 頁那一句（「structural_score_q1 null、不在瓶頸排序內」）不在敘事裡——它住 `view.argument` 的長文與 `view.research`，來源是舊的 session 判斷檔
（`library/private/alpha/judgments/AEHR.json`，A_SESSION，已沒有寫入端）。這張表擋的是新寫的敘事與故事，擋不到它；那個檔沒有人會換版，所以**不會自己清掉**。
研究文字不回寫（plan 原句）；**只記**——要清就是 AEHR 下次做深時連那份舊判斷一起退。守衛：`tests/test_narrative_v2.py` 的退役記號參數化多兩案，突變「退役的瓶頸排序說法又寫得進敘事」實跑變紅。

### 9C 結案 §5 其餘兩件

- **日曆母體那一句要不要上畫面**（9C 結案 §4 第 8 條）：**不上**。母體縮成有頁的檔是修訂 A11 的設計，等待沒丟（registry＋心跳 ④ 的計數），API 的 `note` 已寫明；
  每天都一樣的說明句不印在人讀的那一面（12-07「前提警示太多…講重要的就好」）。**只記。**
- **成績單抓價**（§4 第 3 條）是本步第 4 項，另一個 commit。

**retired grep（§3）：** 加拒收記號時理由裡的「首選」兩字撞到 A 組 regex——改字（「不輸出跨檔全序」），不加 keep 條目；`webapp/api.py` 的 E 組條目隨 `overview.payoff` 舊註記拆掉而腐壞，
同一個 commit 減掉。**keep-list 261 → 260**（＋I 組 20 不變），三個驗收數 0／0／0。

## 4. 成績單抓價改讀本機日線（9C 結案 §4 第 3 條）

**先量覆蓋（動手前，唯讀）：** 成績單要的每一檔，本機日線（Engine C `price_history`）從需要的起點蓋不蓋得到——

| 組 | 檔數 | 本機蓋得到 | 本機沒有 |
|---|---|---|---|
| 三條 lane＋主題等權組成員＋§5.2 觀察名單 | 209 | 190 | 18（**全是觀察名單成員**，例：CIEN、VRT、NVT、CAMT、BESI.AS、5803.T、3450.TW）＋9856.HK 起點晚（本機第一根 09-22，是掛牌日；連外也一樣） |
| history lane | 21 | 21 | 0 |
| 基準 QQQ／SOXX | 2 | 0 | 2（ETF 不在名冊，②b 的宇宙是名冊 `TICKER_MAP`；Engine C 其他表也沒有） |

**取捨：** plan 點名的是「追蹤表與主題等權組」——這兩塊本機全有，**改成只讀本機、本機沒有就缺席**。照字面把基準與觀察名單也只讀本機，
主基準 QQQ 整欄會消失、第二基準少 18／43 檔——那是改掉它們的定義（主基準 2026-08-08 定案；觀察名單是 registration §5.2 在 T0 列的固定清單），
不是清掉噪音。把 ETF 與名冊外的代號塞進 `price_history` 會碰到身分那一層（INV-1：價格表的代號由名冊解析），不是大掃除的範圍。
所以**連外只剩這 20 檔**（QQQ、SOXX＋觀察名單裡本機沒有的 18 檔），每一輪逐檔列在 `price_budget.online`。plan「物化不再為它連外」這半句**只做到 211 → 20**，照實記。

**改了什麼：** `scripts/outcome_if_settled_today.py` 多 `_local_close_series`（本機還原收盤——與 yfinance `history()` 預設的 `Close` 同一個口徑，換來源不換口徑）
與 `_local_then_listed_online`（先本機；本機沒有、而且是觀察名單成員才連外；本機讀取出錯只讓那一檔缺席、另列 `local_unreadable`）；history lane 改讀本機，
逐檔連外的 `_provider_series` 刪掉（測試跟著改）。缺席那幾句改寫「本機日線沒有」（原句寫 provider）。

**⑬ 秒數（只印）：** `materialize --positions` 單跑 **13.9 秒**（含行程啟動）；9C 結案量的是這一段約 51 秒。`$CCXI: possibly delisted` 那行重跑兩次都沒有出現。

**改前改後逐列比**（同一晚各物化一次，改前 21:09；改前那份是舊程式連外抓的）——paper 168 列、history 22 列、live 0 列：

| 類 | 列數 | 原因（怎麼核的） |
|---|---|---|
| 完全相同 | 21 | history 的 21 列 |
| 只差表示精度 | 2 | 6680.HK（history）、300398.SZ（paper：報酬本身 0.35%，絕對差 3e-8 被相對差放大）。連外回的是 20.59000015 這種浮點，本機存 20.59；逐日比 0 天超過 1e-6 |
| **自己的價變了** | 5 | **CCXI**：改前缺席（連外現在只剩 11-04 一根，錨點 10-05 之前沒有收盤）→ 改後量得到 −6.7%（本機留著整段，終點停在本機最後一根 11-04）。**ARBE、LIDR、POET**：只有 12-11 那一根不同（0.01%–0.13%）——本機是今早 ②b 在美股收盤後十幾分鐘抓的、連外是晚上的正式收盤，就是 9C 結案 §4 第 10 條那道縫，明天 ②b 整段重抓會覆寫。**HPS-A.TO**：12-11 以前每一天都差同一個 0.1685%——12-11 除息，連外已還原、本機要等明天 ②b，錨點價跟著差（報酬 −38.81% → −38.91%） |
| 只是組或觀察名單的平均跟著動 | 162 | 24 列組報酬的位移**全部**落在含 POET（AI 光互連／CPO）或 HPS-A.TO（AI 資料中心電力）的組；觀察名單 43 檔裡有 HPS-A.TO，所以 paper 每一列的觀察名單報酬都動了約 3e-5（≈ 0.17% ÷ 43） |

**三個量：** paper 的 n **167 → 168**、籃子總報酬 **−23.67% → −23.57%**、最大單檔貢獻仍是 MOD（貢獻 0.00419 → 0.00416，分母多一列），**全來自 CCXI 從缺席變成量得到**；
曾達 2 倍兩邊相同。history 的籃子總報酬只差小數點後第 9 位（6680.HK 的精度）。live 0 列。

**留下的（只記）：**
- **已下市的檔終點停在最後一根**：CCXI 的 `current_date` 是 11-04，列上照印；但聚合時它和其他列一樣算。要不要對「最後一根比今天舊很多」的列另外標，是量測的設計，
  這一步不判——**只記**。
- **12-11 那一根抓得早、除息晚一天才進本機**：兩件都是 ②b 抓取時間的事（9C 結案 §4 第 10 條已在 9C 交接），改讀本機之後追蹤表也帶上這道縫（原本連外是晚上抓、碰巧沒有）。
  量級是 0.01%–0.17%、隔天收斂——**只記**。
- 守衛：`tests/test_measurement_lanes.py` 四條新測試、`tests/test_closing_bars.py` 兩條改寫；突變「成績單的 lane 代號本機沒有也連外補」「成績單 history lane 又逐檔連外」
  「成績單本機讀不到與本機沒有混成同一種」實跑變紅。sandbox impact review：OPERATIONS「Phase 9D Step 9D.7 第 4 項」那一節。

## 5. 私有區暫存 `library/private/tmp_*`（只打包、不刪）

**範圍：** 頂層 660 個（648 個檔＋12 個資料夾），展開共 1,470 個檔、127,053,506 位元組。

**①參照檢查（唯讀）：** 抽出所有 `tmp_…` 字樣（遇到空白、引號、路徑分隔、括號就斷；只寫主檔名不帶副檔名的也算），和 660 個名字取交集。語料：
repo 4,002 個檔（追蹤＋未追蹤未忽略，58.5 MB）、私有區文字檔 18,841 個（3.34 GB；不含 tmp_* 自己、`backups/`、`models/`、`lead_media/`、`gdrive_oauth/`——
含敘事 ledger、節錄登記、故事頁、三條線假設檔、lead／等待 registry）、記憶 73 個；另把私有區 15 個 SQLite 檔整份位元組掃一次（0 處）。
**敘事的 `evidence_refs`、節錄登記、故事頁、三條線假設檔、研究日誌一處都沒有指到 tmp_*。** 被指到的 33 個，全部**不打包、照留**：

| 指到它的 | 被指到的 | 為什麼留 |
|---|---|---|
| `library/private/drain_tools/` 底下的節錄產生、錨點、對照腳本（`build_*_excerpt.py`、`anchor_*.py`、`asof_specs.py` 等；指到 tmp_* 的 drain_tools 腳本共 44 支，含下一列） | 24 個財報、法說、公開說明書全文（`tmp_1595_q3.txt`、`tmp_2368_ar2025.txt`、`tmp_301200_*`、`tmp_3167_*`、`tmp_3455_q2.txt`、`tmp_4975_irks.txt`、`tmp_6278_*`、`tmp_6327_*`、`tmp_688603_q3.txt`、`tmp_688630_*`、`tmp_688700_*`、`tmp_8074_*`）與三個資料夾 `tmp_gf`、`tmp_q3`、`tmp_sse` | 重跑那支腳本（重產或核對節錄）要讀它——節錄的出處鏈 |
| `drain_tools` 的故事／處置腳本 | `tmp_story_4991.json`、`tmp_story_688630.json`、`tmp_undisposed.json` | 同上 |
| `docs/reports/phase7/failure-log.md` #166、`drain_tools/specs/failure_rows_1205c.txt` | `tmp_cninfo_rel.py`（巨潮投資者關係紀錄的抓法） | failure log 指名的工具 |
| 記憶 `feedback_fact_sample_seed_only.md` | `tmp_sample_brief.py` | 事實抽樣的種子腳本 |
| `story_pages/src/scratchpad_2026-11-25/e2b_tail_full.txt`（逐字稿傾印） | `tmp_commit_msg_20261124_exam_posthoc.txt` | 弱參照（傾印裡提到檔名），從嚴照留 |

它們該搬到穩定的位置（照公司放進節錄來源區）並改掉指到它們的腳本與文件——研究項，登記 **`lead_4c53e2567c7f68230b142b7403743e86`**
（`directed:phase9d_cleanup_tmp_refs`，`triaged_go`；不是新主張，`no_content`／`confidence_only`）。

**②打包：** 其餘 627 個頂層項目、**907 個檔、81,204,753 位元組** → `library/private/backups/9d7_tmp_pack_20261212/tmp_files.zip`（54,420,677 位元組，
sha256 `ff650554dca615e39b4171eda3436d99f496412661977e5fe7e7cec91cd10e66`）；清單 `tmp_pack_inventory.json`（每個檔的路徑、大小、sha256，與上面 33 個不打包的名字）。
清單**刻意不叫 `manifest.json`**：備份輪替（`shared.private_backup`）只動有 `manifest.json` 的資料夾，叫了會被當成正式備份去驗、驗不過會讓每日備份停擺。
`backups/` 不進每日備份的 files.zip（`EXCLUDE_TOP_DIRS`），所以這一包不會讓每日備份變大；原檔仍在私有區、照舊進每日備份。

**驗：** 整包 CRC（`testzip`）0 個壞成員；成員數 907＝清單 907；照固定種子抽 10 個解開到暫存目錄，雜湊與清單、與原檔**10／10 相同**
（含 `tmp_pdf/` 底下的 PDF 與文字檔），驗完刪掉暫存解開的那份。**原檔一個沒刪**——結案 R2 審過之後，9D.14 才刪那 627 個。

## 6. `thesis/` 的 coherent_cpo（只鑄號，`thesis/` 一個位元組都沒動）

**現況：** `thesis/lifecycle.json` 三筆裡只剩 coherent_cpo 是 active（memo v4，next_check 2027-02-12）；axt_inp 11-13、sivers 12-01 已 retired。
COHR 在候選板上是**已持有**（2026-12-12 21:12 那一份：held），現行敘事 `ib_e260ac97584ba251`（12-09）判「不要」，騎 CW DFB 雷射層讀圖 `sr_abbfbb5cb23631f6`。

**狀態機：** `active` 只能到 `watch`／`review_required`／`realized`，走得到 `retired` 的只有 `review_required`（`thesis/pending_lifecycle.py::ALLOWED_TRANSITIONS`）。
所以「歸檔」這一次的 exact proposal 是 **active → review_required**（next_check 2026-12-19）——不是反證觸發：v4 八條 watch 到 12-12 共 14 筆判定，全是不相關。
`review_required` 不收任何 watch（`engine_b/disproof.py` 只在 `retired` 時收）。

**對照表**（thesis 的三個檢核點與八條反證 → 現行敘事與讀圖的等待；`event_watches.json` 12-12 現值）：

| thesis 那一項 | watch | 敘事／讀圖誰在盯 | 對得上嗎 |
|---|---|---|---|
| K1 2027-02-12：400mW CW 雷射開始認列 CPO 營收 | （檢核點） | 敘事「何時」格只有文字，沒有登記等待 | 對不上 |
| K2 2027-05-14：PhotonLink 2027-03 季超過 1 億美元 | （檢核點） | 只有 thesis 反證 4 | 對不上 |
| K3 2028-02-11：PhotonLink 每季超過 2.5 億、InP 產能再倍增 | （檢核點） | 只有 thesis 反證 1、4 | 對不上 |
| 反證 1 六吋線出問題，或 CY27 底再倍增延後 | `ew_4028` | 敘事寫「由本層讀圖在盯」，但讀圖第 4 條（`ew_4192`）盯的是相反方向的「六吋 InP 產能瓶頸解除」、而且是整層 | 對不上（敘事那一句指的等待不存在） |
| 反證 2 第四家供應商在 NVIDIA／長約客戶處拿到份額，或 Coherent 份額被具名縮減 | `ew_4029` | 讀圖第 1、2、7 條（`ew_4189`／`4190`／`4195`）盯整層新進者與印證 | 部分 |
| 反證 3 Open CPX 整合雷射模組（ILM）量產 | `ew_4030` | 讀圖第 5 條（非 DFB 光源，`ew_4193`）是另一件事 | 對不上 |
| 反證 4 PhotonLink 1 億／2.5 億，或 FY2027 >60% 指引下修 | `ew_4031` | 敘事反證 3（`ew_4045`）只盯最後一道：2028-06-30 前沒開始認列 | 部分 |
| 反證 5 中國 InP 出口管制讓 AXT 北京廠斷貨 | `ew_4032` | 敘事「量級」格只有文字 | 對不上 |
| 反證 6 模組廠存貨退潮，或 Coherent 連兩季存貨增加且營收落在指引下緣以下 | `ew_4033` | 讀圖第 8 條（`ew_4196`）盯供應商的訂單遞延與降價 | 部分 |
| 反證 7 長約以外降價、毛利率目標下修、四家新進者高功率量產 | `ew_4034` | 讀圖第 8 條盯降價、第 1 條盯新進者；毛利率目標沒人盯 | 部分 |
| 反證 8 光智子公司拿不到六吋基板出口許可、最終協議沒簽 | `ew_4035` | 沒有 | 對不上 |

**合計 11 項：完全對上 0、部分 4、對不上 7。** 另外讀圖九條 2027-03-24／03-31 到期，thesis 那幾條到 2027-05-27／2028-02-29。

**對不上的規則與文字（只記，寫進提案）：**
- research-drain SKILL 加碼條件那一條寫「持有但判『不要』的持股其反證與加碼住 thesis」，COHR 正是這一種；敘事自己也寫「它的加碼條件與反證主要住 thesis」。
  直接 retire 會讓上表 7 項沒人盯（INV-3）。提案寫的順序：go → review_required；研究 session 把敘事換一版，接手 11 項（每一項要嘛登記、要嘛寫出不接的理由），改掉「由讀圖在盯」那一句；
  之後才提 review_required → retired，同時把 SKILL 那一句改成「住敘事」（開發項）。
- memo v4 第 5、7 行寫「thesis 狀態仍是 revised」，lifecycle 自 11-06（[906]）就是 active；go 之前不改 memo。

**鑄號：** 提案 `tm_60bd51ac590c67576887fbfd313d88d8`（`thesis.pending_lifecycle.propose`，寫在 `library/private/thesis_mutations/`）→ `todo sync` 收成 **pq2 [1046]**。
sync 當下 #209 回補今天的額度已用完（40／40），本輪喚醒 0、回補 0、反證對帳登記 0、收掉 0。
**驗：** `thesis/lifecycle.json` sha256 前後同為 `0389f4c03f0a7e591ea932d1bd6a6d98c13beecbde2af498796c8408035c663f`；`git status --short thesis/` 空。

**順手發現（只記）：** drop 一筆 `thesis_mutation` 時，提案檔不會跟著結案（`engine_b/todo.py` 只對 `engine_c_observation` 補了 `mark_dropped`，2026-10-14），
下次 `todo sync` 會換號重生。池子裡 8 筆 `thesis_mutation` 全是 go、從沒撞過；修法碰到 thesis mutation 這道人工 gate 的程式，不在本 Step 動。
[1046] 若被 drop，同一個 session 把提案檔標成 dropped（提案文字裡寫了）。
