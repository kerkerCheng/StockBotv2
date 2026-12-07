---
date: 2026-12-06
topic: phase9a-foundation-cleanup
status: completed
completed_at: 2026-12-07
closeout: docs/reports/2026-12-07-phase9a-closeout.md
derived_from: docs/ROADMAP.md（Phase 9A）、AGENTS.md（2026-12-06 Amendment A1）、docs/reports/2026-12-06-phase7-period1-closeout.md
---

# Phase 9A：憲法校準、Phase 7 一期結案與止血退役（給執行模型的完整 plan）

> **執行者：Opus / Fable / 便宜模型皆可，全程走 `skills/development-flow/SKILL.md`（Z1 以上預設 R1）。**
> 本 plan 是 Phase 9 四階段重構（**9A 止血清債與地基 → 9B 三條線引擎與跨模型防呆 → 9C APP 去蕪存菁改版 → 9D SNS 主張對帳與大掃除**）的第一期。
>
> **開工前必讀（順序）：** `AGENTS.md` 全文 → `docs/ROADMAP.md` Phase 9A 列 → `docs/refactor/historical-failure-matrix.md` §2 六條 invariant → `docs/OPERATIONS.md`「sandbox impact review 五步」→ 本 plan。
>
> **每個 Step 交回 `HUMAN SUMMARY` ＋ 八欄；Acceptance status 每個數字註明數的是哪一層（機制／圖／讀圖／敘事／registry／追蹤表），不得出現「幾檔通過某個 filter」型驗收（G10）。**

---

## 0.5 核准狀態、續工方式、進度表

**本 plan 是使用者 2026-12-06 核准的 Z3 PLAN_PROPOSAL**：
- 使用者明確拍板：① APP 大減法與三條線轉向（9B/9C）；② **Token 額度目前充裕，Daily／Drain 維持 `opus + xhigh` 不降級**（9A.4 只改支援分步設定彈性，預設仍留 `opus + xhigh`），砍掉行政空轉後把額度投入高價值研究；③ **1,180 條活等待（`library/leads/event_watches.json`）100% 保留不動**，只清零消費孤兒快取與重複行政維護；④ 核准 `AGENTS.md` Amendment A1 與 `docs/ROADMAP.md` Amendment A2（含 Phase 7 第一期結案）；⑤ **執行期間六條 trigger 命中的 R2：常規 opt-in（開）**。
- Z2／Z3 的 Step 不再停等核准；`AGENTS.md`「常規推進授權」照用——Verdict 為 `GO` 且無待使用者決定事項即自動推進下一個 Step，撞到六條停止條件才停。
- 命中 R2 trigger 的已知 Step：**Step 9A.3**（動排程命令列、webapp contract 與 state kind）與 **Step 9A.5**（Phase 9A 結案）。開 R2 前先跑 `python -m crons.llm_quota` 印出週額度（不擋，只印）。

**每個 Step 一個 commit，訊息第一行寫 Step 編號；GO 就 push**（push 前必確認 `git ls-files library/private` 為空）。
**進度表由執行者在每個 Step 的 commit 裡把 `○` 改為 `✅`，commit 短碼由下一個 Step 的 commit 補填。**

**同一 working tree 只讓一個 writer 寫入：**
開工先 `& '.venv\Scripts\python.exe' scripts\writer_guard.py check --minutes <N>`，再 `acquire --minutes <N> --purpose "Phase 9A Step <編號>"`，收工（含中斷交棒）**必跑 `release`**。
⚠ 台北 **05:15–07:05** 為 `StockBotv2-Daily` 避讓窗（05:30 啟動），跨到該窗前一律在 Step 邊界 commit + push + release 停止，絕不留鎖卡排程。

**續工指令（跨模型／換 Opus 或 Fable 接手直接貼）：**
```
/phase-run docs/plans/2026-12-06-001-refactor-phase9a-foundation-cleanup-plan.md
```
（不能用 skill 時貼原文：「讀 `docs/plans/2026-12-06-001-refactor-phase9a-foundation-cleanup-plan.md`，依 §0.5 進度表與 `git log --oneline -20` 從第一個未 ✅ 的 Step 接續，走 `skills/development-flow/SKILL.md`，每步 commit + push 並更新進度表，收工放鎖。」）

| Step | 內容 | 執行者 | Zoom／Review | 狀態 | commit |
|---|---|---|---|---|---|
| **9A.0** | 文件與憲法對齊：本 plan 入庫、`AGENTS.md`（A1）、`CONCEPTS.md`、`docs/ROADMAP.md`（A2）、`docs/plans/README.md`、Phase 7 一期結案報告 `docs/reports/2026-12-06-phase7-period1-closeout.md` | 強模型 | Z3／R1 | ✅ 2026-12-06 | 本 commit |
| **9A.1** | 鬆綁 `pe_forward`（`scripts/retired_mechanism_grep.py` H 組）與解除 v2 敘事強制 `{own_history_pctile}` 寫入拒收（`alpha/narrative/contracts.py`） | Opus / Fable / 便宜模型 | Z2／R1 | ✅ 2026-12-06 | 待批 commit |
| **9A.2** | 拆除 100 億市值／12 家分析師邊緣硬門檻（降為純參考資訊；新增大買家／大型 Beta 核心權值隔離不進 Alpha 做深；清掉心跳「在門檻上」噪音） | Opus / Fable / 便宜模型 | Z2／R1 | ✅ 2026-12-06 | 待批 commit |
| **9A.3** | 效能大止血＋退役三大空轉：修 `engine_b/impact.py` 停放比對快取（#155）、退役 APP 孤兒快取 `watches.json`（不動 `event_watches.json`！）、空物件 `11_standing_go`、舊 `account_scorecard.py`；跳過無敘事 88 檔全量個股物化（233→145 檔）；實測 `13_materialize` 2,250s→962.1s（-57%；剩餘逐檔 yfinance 移交 Phase 9C 壓入 <180s）、`18_heartbeat` 199s→29.9s（-85%）；完成 sandbox impact review 與 `OPERATIONS.md` | Opus / Fable / 便宜模型 | Z2／**R2** | ✅ 2026-12-07（9A.3 R2＋結案 R2 C1–C5 全修） | 待批 commit |
| **9A.4** | 斬斷行政填空黑洞＋分步模型設定彈性＋瘦身 `research-drain`：精簡 `engine_b/todo_ledger.py`（32 格 → 核心等事實／推進格）、`config/daily_routine.json` 支援按步指定模型（預設全留 `opus + xhigh`）、收緊 `signal-triage` 擋純 X 轉述、瘦身 `skills/research-drain/SKILL.md`＋`sync_agent_skills.py` | Opus / Fable / 便宜模型 | Z2／R1 | ✅ 2026-12-07 | 待批 commit |
| **9A.5** | Phase 9A 結案：跑九項 completion gate（全套離線 pytest＋零 socket ASGI、`audit invariants`、`retired_mechanism_grep` 0/0/0、2026-12-07 真資料排程實測）、結案 R2 `WORK_REQUEST`（C1–C5 修畢覆核 **`GO`**）、寫 closeout 報告並更新 `plans/README.md` 與 `ROADMAP.md` | 最後接手者 | **R2** | ✅ 2026-12-07（R2 GO） | 待批 commit |

---

## 0. 不可越線與五點紅隊盲點煞車（違反即 NO_GO）

1. **四個人工 gate 永不放寬**：graph admission／Engine C 判讀寫入／thesis mutation／live choice-fill。
2. **六條 hard invariant 全程適用**（`python -m audit invariants` 全 PASS）。
3. **絕不傷害真實等待帳本**：`library/leads/event_watches.json`（截至 2026-12-06 計 1,180 條 active watch）**一筆都不刪、不改語意**。Step 9A.3 退役的只是 APP 未使用的重複快取 `library/private/app/state/watches.json`（2.33 MB）。
4. **煞車 B1（防三條線退化成目標價模型）**：`retired_mechanism_grep.py` 只解除 `pe_forward` 的誤鎖；`implied_return`、`future_target`、`sell_side_target`、`top_pick`、`rank_bottlenecks`、`ValuationMethod` 全部繼續嚴格鎖死，不輸出單點目標價、跨檔全序或部位尺寸。
5. **煞車 B2（防拆 100 億門檻後火力被吸去大型權值股）**：9A.2 拆除 `config/alpha_screen.json` 市值／分析師硬排除的同時，必須明訂「需求錨大買家與超大型 Beta 核心權值（如雲端四大、NVDA、TSM、AVGO 等）只進大買家健康度觀測，不進 Alpha 做深佇列」。
6. **煞車 B3（防停辦舊錨點導致新研究品質退步）**：9A.4 只停辦**舊未做深敘事**的歷史 338 句回填與重複短故事／賭注句；新做深檔的數字紀律改由 Phase 9B 的「財報三陷阱強制欄位＋Python 全算術＋紅隊核數」接棒。
7. **煞車 B4（維持 `opus + xhigh` 但保留額度安全閥）**：9A.4 `config/daily_routine.json` 預設**維持全部 `opus + xhigh` 不降級**，同時程式碼支援按步覆寫模型，日後若週額度吃緊只需改設定檔一行即可切換，零改程式。
8. **煞車 B5（防跨模組相依斷裂與測試造假）**：修改 `webapp/` 或 `analyst_view` 前，必對照五個相依消費端（`alpha/providers/closure.py`、`audit/checks.py`、`scripts/record_trade.py`、`scripts/outcome_if_settled_today.py`、`crons/heartbeat.py`）。`tests/test_webapp_request_path.py` 與 `tests/test_roadmap_refs.py` 必須全綠；不得用空測試掩蓋破壞。
9. **不把 `library/private/` 任何檔案進 Git**；`git ls-files library/private` 恆為空；所有 `config/*.json` 新增須補 `.gitignore` 白名單（`tests/test_config_tracking.py`）。
10. **不重建 Neo4j、不改舊 Decision Store 唯讀資料、不動 Beta 凍結紅線**。

---

## 1. Step 詳細規格（改哪裡／怎麼改／怎麼驗／L11-6 第④問）

### Step 9A.0｜憲法、活文件對齊與 Phase 7 一期結案
- **改哪裡**：
  - `docs/plans/2026-12-06-001-refactor-phase9a-foundation-cleanup-plan.md`（本檔）
  - `docs/reports/2026-12-06-phase7-period1-closeout.md`（Phase 7 第一期結案報告）
  - `AGENTS.md`（套用核准 Amendment A1）
  - `CONCEPTS.md`（新增 B/A 軌、三條線賠率卡、岔路明朗度、主張對帳本；舊詞標記演進）
  - `docs/ROADMAP.md`（套用核准 Amendment A2，保留所有既有 `ROADMAP「…」` 標題與 I 組 4 處釘住字樣）
  - `docs/plans/README.md`（Phase 7 改 completed、登記 Phase 9A active，保留 I 組 2 處釘住字樣）
  - `docs/plans/2026-10-04-001-research-phase7-research-edge-plan.md`（frontmatter `status: completed`＋`closeout` 指向）
- **怎麼驗**：
  - `& '.venv\Scripts\python.exe' -m pytest tests/test_roadmap_refs.py tests/test_agent_workflow.py tests/test_codex_daily_permissions.py tests/test_retired_mechanisms_stay_retired.py` 全綠。
  - `git ls-files library/private` 為空。
- **L11-6 第④問（錯了最先壞哪筆資料）**：若刪掉任何 `ROADMAP「…」` 標題或 Graph MCP 釘住句，`test_roadmap_refs.py` 或 `test_retired_mechanisms_stay_retired.py` 會立刻紅燈。落地前必跑上述四支測試。

---

### Step 9A.1｜鬆綁 `pe_forward` 與解除舊三年百分位硬擋
- **改哪裡**：
  1. `scripts/retired_mechanism_grep.py`：
     - H 組 regex（第 26 行）移除 `|pe_forward`（保留 `alpha\.valuation|from \.valuation|alpha\.fundamental|from \.fundamental|FundamentalsSnapshot|ValuationMethod` 續鎖估值模型）；
     - 同步清理 `KEEP` 表裡**只因為 `pe_forward` 才列入**、現在變成「已列但不再命中（腐壞條目）」的項目，確保驗收三數維持 `0 / 0 / 0`！
     - 檢查 `tests/test_retired_mechanisms_stay_retired.py` 與既有註解，補上 Phase 9A 解鎖理由。
  2. `alpha/narrative/contracts.py`（第 843–844 行附近及相關驗證）：
     - 解除 v2 敘事 `priced_in` 格強制必含 `{own_history_pctile}` 的 `ContractViolation` 硬擋（允許新寫或換版敘事改以三條線／前瞻倍數脈絡表述，不再強迫引用對海外 19 檔永遠量不到的舊三年 P/S 百分位）；
     - **保留 `{own_history_pctile}` 在 `PLACEHOLDERS_V2` 字彙中**（L10：所有既有 append-only `briefs/*.jsonl` 舊紀錄照常 parse 與 render，不得破壞！）。
  3. 同步檢查並更新對應測試（`tests/test_narrative_v2.py`、`tests/test_retired_mechanisms_stay_retired.py` 等），新增一條測試證實「不含 `{own_history_pctile}` 的合法 v2 `priced_in` 可通過契約驗證，而帶已退役報酬 placeholder 仍被拒收」。
- **怎麼驗**：
  - `& '.venv\Scripts\python.exe' scripts\retired_mechanism_grep.py` → 三個驗收差集皆為 `0`。
  - `& '.venv\Scripts\python.exe' -m pytest tests/test_retired_mechanisms_stay_retired.py tests/test_narrative_v2.py tests/test_investor_brief.py tests/test_stories.py` 全綠。
  - 真資料抽驗：載入 `library/private/alpha/briefs/` 全部現存 jsonl，確認解析錯誤數＝0。
- **L11-6 第④問**：最先壞的是 `KEEP` 表的腐壞條目數（把 `pe_forward` 移出 regex 後，原本只靠 `pe_forward` 命中的條目會變成 stale keep-list 讓 `test_retired_mechanisms_stay_retired.py` 失敗）與舊敘事 parse。必先跑 `retired_mechanism_grep.py` 逐條清理腐壞 keep-list 並全量重讀既有 `briefs/*.jsonl`。

---

### Step 9A.2｜拆除 100 億市值／12 家分析師邊緣硬門檻
- **改哪裡**：
  1. `config/alpha_screen.json`：標明 `hard_gate_enabled: false`（保留歷史門檻數值作為參考標籤，不刪檔免壞歷史測試；另新增 `excluded_mega_anchors` 明確列出需求錨大買家與超大型 Beta 核心權值不進 Alpha 做深佇列，如 `co:nvidia, co:microsoft, co:google, co:amazon, co:meta, co:tsmc, co:broadcom`——先用 `config/company_identity.json` 核對確切 `company_id`，不猜！）。
  2. `alpha/edge.py` & `alpha/providers/edge.py`：保留 `edge_state()` 計算市值與分析師數作為「覆蓋厚薄參考資訊」，新增 `is_mega_anchor` 判斷。
  3. `alpha/providers/candidates.py` & `alpha/candidates.py`：
     - 拆除「非邊緣（`not_edge`）踢去 `not_multiple` 側組」與「邊緣無法量（`edge_unmeasurable`）擋宣告可開」的硬門檻（L12/L15：不再用 100 億市值把 `COHR` 等 B 軌中型鑽石踢出主組；改為若屬於 `excluded_mega_anchors` 才落 `mega_anchor` 參考區，不進 Alpha 做深）。
     - 同步停用候選板遲滯重算 `attach_prior_judgments` 的無謂雙趟查詢（節省物化時間），並清掉心跳與短版裡每天洗版的「邊緣無法量 15｜可開但邊緣無法量 5｜在門檻上 27」噪音（若測試檢查鍵存在則設合理空值／改測新契約，不留死碼）。
  4. `alpha/closure.py`：閉環母體不再依 100 億市值排除，改排除 `not_buyable` 與 `mega_anchor`。
  5. 同步更新 `tests/test_edge_hysteresis.py`、`tests/test_candidates.py`、`tests/test_closure_population.py`、`tests/test_open_two_gates.py`、`tests/test_heartbeat.py` 等相關測試。
- **怎麼驗**：
  - 跑上述全部相關 pytest 全綠。
  - 真資料驗證（唯讀 dry-run）：對 `COHR` 跑 `derive_row`（或候選板組裝），證實 `COHR` 不再因 >100 億市值被踢進非倍率組；`NVDA`/`MSFT` 落大買家錨點參考區，不進 Alpha 做深佇列。
- **L11-6 第④問**：最先壞的是 `candidates.json` 下游消費者（`crons/heartbeat.py`、`webapp/api.py`、`scripts/record_trade.py`）讀 `counts["not_multiple"]` 或 `side_groups["edge_unmeasurable"]` 時若缺鍵會 `KeyError`。解法：保持結構向後相容（鍵留 0／空清單，或逐一 grep 全部消費者同步更新）。

---

### Step 9A.3｜效能大止血＋退役三大孤兒空轉（⚠ 命中 R2 trigger，常規 opt-in）
- **改哪裡**：
  1. **修心跳停放比對超時（failure log #155，`92.5s → <15s`）**：
     - `engine_b/impact.py`（`undisposed` 與名稱比對）：在一次對照批次裡依 `company_id` 快取 `usable_name_forms` 與編譯好的 regex（比對規則仍唯一屬於 `query.bottleneck.quote_names_company`），不再重算 140 萬次；同時檢查測試避免直接讀真資料 `library/leads`。
  2. **退役三大零消費空轉**：
     - **`watches.json`（2.33 MB APP 孤兒快取；不動 `library/leads/event_watches.json`！）**：從 `webapp/contracts.py::STATE_SCHEMA_VERSIONS`、`webapp/__main__.py::_STATE_FLAGS`、`webapp/api.py`（`/api/v1/watches` 路由與 meta endpoints）、`crons/daily_task.py`（`13_materialize` 命令列移除 `--watches`）、`tests/test_webapp_request_path.py` 三方一致清單同步移除。刪除本機無用舊快取檔 `library/private/app/state/watches.json`（可重建 cache，L10）。
     - **舊 `account_scorecard.py`（1.78 MB、每天抓 200 檔價、bonus 零接線、濾掉 95% 技術貼文）**：從 `crons/daily_task.py` `13_materialize` 移除 `--scorecard`、從 `STATE_SCHEMA_VERSIONS` 與 `/api/v1/account-scorecard` 退役（APP 成績單頁 `#accounts` 區塊優雅移除或顯示「已退役，待 Phase 9D 主張對帳本接手」，心跳段 5 同步拿掉讀舊計分表），程式碼可留最小註記或移至退役清單（依 L10：舊 `library/private/app/state/account_scorecard.json` 是可重建 cache，移除後不再每天打 200 次 yfinance！）。
     - **空物件 `11_standing_go`**：從 `crons/daily_task.py::DAILY_STEPS` 移除每日空轉的 `11_standing_go` 步（`config/standing_authorization.json` 檔案可留或簡化，保留 `engine_b/todo.py` CLI 供手動相容以免破壞舊測試，但排程不再每天空跑）。
  3. **止血 `13_materialize`（目標大幅壓降；2026-12-07 實測 2,250s → 962.1s [-57%]，距 1,800s 時限餘裕 47%）**：
     - `webapp/__main__.py` 與 `webapp/materialize.py`：在 daily 排程物化目標集合裡，**跳過「無敘事且非追蹤／非持有／無故事頁（實測 88 檔；233→145 檔）」的全量單檔 `analyst_view` 物化**（只在有現行敘事、已持有、有故事頁或追蹤清單時產出個股 `analyst_view/<T>.json`）；
     - ⚠ **實測修正註記（2026-12-07，L13 誠實揭露）**：原初估跳過 113 檔可壓至 `<300s`；12-07 05:30 真實排程（`daily_run_2026-12-07.json`）實測完成 145/145 檔耗時 **962.1s**（-57%），未單獨達 `<300s` 原標，主因仍對 145 檔逐檔同步打 yfinance `close_series`。剩餘優化（改讀 Engine C 本地 `daily_bars` 壓至 `<180s`）正式移交 Phase 9C 執行。
     - 檢查 `alpha/providers/closure.py`、`audit/checks.py`、`scripts/record_trade.py`、`scripts/outcome_if_settled_today.py` 四個消費端，確保無敘事檔缺 `analyst_view` 時不報錯、不誤計。
  4. **同 change 完成 sandbox impact review 五步**（`AGENTS.md` 硬約束）：更新 `docs/OPERATIONS.md`、`tests/test_daily_task.py`（`EXPECTED_STEPS`）、`tests/test_webapp_request_path.py`、`.codex/rules`（若命令前綴有變動）。
- **怎麼驗**：
  - `& '.venv\Scripts\python.exe' -m pytest tests/test_webapp_request_path.py tests/test_daily_task.py tests/test_heartbeat.py tests/test_webapp_api.py tests/test_webapp_static_js.py` 全綠。
  - 實測秒數：`engine_b.impact.undisposed` 實測 < 15 秒（原 92.5s → 實測 1.49–5.48s）；2026-12-07 真實 `13_materialize` 實測 **962.1s**（原 2,250s，-57%，未單獨達原初估 <300s，剩餘 145 次逐檔 yfinance 正式移交 Phase 9C）；真實 `18_heartbeat` 實測 **29.9s**（原 199s，-85%）。
  - 核對 `library/leads/event_watches.json` 內 `active` 筆數在改動前後完全相同（0 筆流失）。
  - 執行 **R2 唯讀獨立審查**（常規 opt-in，開審前跑 `python -m crons.llm_quota`）。
- **L11-6 第④問**：最先壞的是 `tests/test_webapp_request_path.py` 的路由三方一致斷言、`tests/test_daily_task.py` 的 `EXPECTED_STEPS`、`crons/heartbeat.py` 掃 `STATE_KINDS` 報漏物化，以及 `audit/checks.py` 讀 `analyst_view`。四處必須在同一個 commit 對齊驗證。

---

### Step 9A.4｜斬斷行政填空黑洞＋分步模型設定彈性＋瘦身 `research-drain`
- **改哪裡**：
  1. **精簡 `engine_b/todo_ledger.py`（32 格 → ~14–16 格核心等事實／推進格）**：
     - **100% 保留**所有「等事實／抓大事／真研究推進」格：`todo.pending_triage`、`todo.unclassified`、`todo.leads`、`todo.semantic`、`todo.wake_hold`、`todo.narrative`、`todo.reading`、`todo.layer_note`、`todo.t2`、`todo.hypothesis`、`todo.disproof_touched`、`todo.confirm_touched`、`todo.expired`、`todo.undisposed`、`todo.broken_waits`、`todo.registry_rescan`、`todo.gated`、`todo.admission_audit`、`todo.story_page`、`todo.hero`、`todo.deep_dive`、`todo.going_concern`（收窄母體為：**已持有＋已做深故事頁**必查，不再為沒打算看的 40 檔空轉）。
     - **移出 `LEDGER`（停辦重複行政填空）**：
       - `todo.fact_anchor`（停辦舊未做深檔 338 句回填）
       - `todo.fact_check`（舊猜行命中率 13% 核對；新做深由 9B 紅隊核數接手）
       - `todo.story`（9 格短故事重複維護；沒做深改由淺寫頁首＋0 Token 快篩三條線承接）
       - `todo.bet_line`、`todo.bet_vague`、`todo.no_check_day`（獨立 4 格賭注句重複維護；做深直接住三條線賠率卡＋故事頁）
       - `todo.no_cohort`（隨舊三年百分位＋主題組重寫一起停辦；`todo.narrative` 同步拿掉「組變了」觸發原因）
       - `todo.edge_no_narrative`（隨 100 億市值門檻一起退役）
     - 同步在 `COVERAGE` 登記退役／轉移去向，確保 `tests/test_todo_ledger.py` 涵蓋率守衛 100% 通過！
  2. **`config/daily_routine.json` ＋ `crons/llm_step.py` 支援按步指定模型（預設仍全留 `opus + xhigh`）**：
     - 新增選填 `step_models`（如 `triage` / `prescreen` / `poll` / `digest` / `radar` 可各自覆寫 `model` 與 `effort`，未填或省略一律繼承預設 `claude_model: "opus"`、`claude_effort: "xhigh"`）。
     - **保持目前全開 `opus + xhigh` 不降級**（遵循使用者「額度夠，先不降級」指令），僅把旋鈕建好並寫單元測試驗證覆寫與預設繼承。
  3. **收緊 `skills/signal-triage/SKILL.md`（擋掉純 X 轉述廢文）**：
     - 針對 12-06 實測排程 drain 清 24 則有 20 則是無新事實的 X 轉述（花 $19.72 換 0 進展），在 triage 規則明確加一條：**純轉述已公告舊聞、無具體新數字／新合約／新技術物理關卡的社群轉貼直接 `no_go`（註明理由 `relay_no_new_fact`）**，不塞進 pq1 浪費 drain。
  4. **瘦身 `skills/research-drain/SKILL.md`（1,059 行大幅減肥）**：
     - 移除已退役的「等回落」「9 格短故事」「獨立 4 格賭注句」「338 句舊錨點回填」「組變了重寫」「Q3W 舊條款」冗長段落，保留所有核心等事實處置、雙向鎖、中斷與收尾契約；
     - 跑 `& '.venv\Scripts\python.exe' scripts\sync_agent_skills.py` 同步 `.agents/skills/`。
  5. 同步更新 `docs/OPERATIONS.md` 與相關測試（`tests/test_todo_ledger.py`、`tests/test_daily_task.py`、`tests/test_rewrite_cohort.py` 等）。
- **怎麼驗**：
  - `& '.venv\Scripts\python.exe' -m pytest tests/test_todo_ledger.py tests/test_daily_task.py tests/test_triage_batch.py` 全綠。
  - 真資料跑 `& '.venv\Scripts\python.exe' -m engine_b.todo_ledger`（或心跳 ⑤ 檢查）：驗證所有真實等待格正常出數，舊維護雜格不再出現。
- **L11-6 第④問**：`tests/test_todo_ledger.py` 會窮舉所有狀態字彙檢查 `COVERAGE` 是否都有落點；若從 `LEDGER` 移出格名卻沒更新 `COVERAGE`，測試立刻紅燈。改動前先讀 `tests/test_todo_ledger.py` 並同步更新。

---

### Step 9A.5｜Phase 9A 結案（Completion Gate ＋ R2 獨立審查）
- **做什麼**：
  1. 跑 historical-failure-matrix §9 全部九項 completion gate：
     - 全套 `& '.venv\Scripts\python.exe' -m pytest`
     - `& '.venv\Scripts\python.exe' -m audit invariants`
     - `& '.venv\Scripts\python.exe' scripts\retired_mechanism_grep.py`
     - 真資料執行一次 `13_materialize`（記下實際秒數 vs 基準 2,250s）與 `18_heartbeat`（記下實際秒數 vs 基準 199s），核對 `event_watches.json` active 數未少。
  2. 發出結案 **R2 `WORK_REQUEST`** 給乾淨唯讀 reviewer（開前跑 `python -m crons.llm_quota`）。
  3. R2 Verdict 為 `GO` 後，撰寫 `docs/reports/2026-12-XX-phase9a-closeout.md`（附「下一階段 Phase 9B 三條線引擎要帶入的規格」），把本 plan frontmatter 改 `status: completed`、更新 `docs/plans/README.md` 與 `docs/ROADMAP.md` Phase 9A 標 `✅`，commit + push，放鎖！

---

## 2. 結案 R2 `WORK_REQUEST` 範本

```text
WORK_REQUEST（R2）
Target: docs/plans/2026-12-06-001-refactor-phase9a-foundation-cleanup-plan.md 及 Phase 9A 所有 commits（9A.0–9A.4）
Claimed acceptance:
  1. AGENTS.md / CONCEPTS.md / ROADMAP.md / plans/README.md 與 Phase 7 一期結案完成且對齊
  2. pe_forward 解鎖且 retired_mechanism_grep.py 差集為 0/0/0；v2 敘事不強綁 {own_history_pctile} 且舊紀錄零回歸
  3. 100 億市值／12 家分析師硬門檻拆除（COHR 不再被踢出主組），大型 Beta／需求錨點已隔離不進 Alpha 做深
  4. watches.json／old scorecard／11_standing_go 退役、跳過無敘事 88 檔全量物化（233→145）、impact.undisposed 快取落地，
     2026-12-07 真實排程實測 materialize 2,250s→962.1s（-57%，剩餘逐檔 yfinance 移交 9C）、heartbeat 199s→29.9s（-85%），且 library/leads/event_watches.json 1,180 條活等待零流失
  5. todo_ledger 精簡為核心等事實與推進格、daily_routine 支援分步模型（預設仍 opus+xhigh）、research-drain 瘦身同步完成
  6. 全套 pytest、audit invariants、test_webapp_request_path.py 全綠
Do not trust: 上面宣稱皆為待驗證，不是事實
Task: 直接讀 repo 與 diff，自己跑可證偽的檢查，回 REVIEW（含 GO / CONDITIONAL_GO / NO_GO）
Boundaries: 不改 code、不 commit、不核准 pq2、不入圖、不動 thesis
```
