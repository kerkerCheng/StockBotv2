# Phase 9A 結案報告：憲法校準、止血與退役清理（2026-12-07）

- **Plan**：[`docs/plans/2026-12-06-001-refactor-phase9a-foundation-cleanup-plan.md`](../plans/2026-12-06-001-refactor-phase9a-foundation-cleanup-plan.md)
- **結案 R2 獨立審查 Verdict**：**`GO`**（首輪 `CONDITIONAL_GO` 抓出 5 項具體缺陷 C1–C5＋2 項非阻擋強化 NB-3／NB-4，全數修畢並經原唯讀 reviewer 親自讀碼、真資料實跑與 182＋47 測試覆核通過）
- **實作範圍**：Step 9A.0 → 9A.5 全部落地完成；變更位於本機 working tree（因 AppContainer sandbox 寫保護 `.git/`，待使用者於本機終端機執行文末 2 行驗證＋commit／push 指令）。

---

## 1. 交付總覽與關鍵實測數據（改前 vs 改後）

| 面向 | 改前基準（2026-12-06） | 改後實測（2026-12-06/07） | 證據來源與層別 |
|---|---|---|---|
| **憲法與 Phase 7 一期結案** | 單一 A 軌、100 億硬門檻、舊三年百分位主尺、Phase 7 無期限開著 | `AGENTS.md`（A1）、`CONCEPTS.md`、`ROADMAP.md`（A2）、`plans/README.md` 與 `2026-12-06-phase7-period1-closeout.md` 對齊 | 文件層；`test_roadmap_refs.py`、`test_agent_workflow.py` 全綠 |
| **`pe_forward` 與 v2 敘事契約** | H 組誤鎖 `pe_forward`；`priced_in` 硬擋必含 `{own_history_pctile}` | 只解鎖 `pe_forward`（估值模型／目標價／排序續鎖，煞車 B1）；解除 `{own_history_pctile}` 硬擋並保留向後相容 | 機制＋敘事層；`retired_mechanism_grep.py` **`0 / 0 / 0`**；全庫 169 檔 1,139 筆 `briefs/*.jsonl` 解析 0 錯 |
| **拆除 100 億／12 家硬門檻** | COHR 被踢去非倍率；心跳每日洗版「邊緣無法量 15／在門檻上 27」 | `hard_gate_enabled=false`；10 家 `excluded_mega_anchors` 隔離（煞車 B2）；COHR 回主組；真資料 `candidates.json` 驗出 `non_edge=9 / edge_gap=41 / not_buyable=1`、徹底清除「邊緣無法量／在門檻上」噪音 | 候選板＋APP＋心跳層；`test_phase9a_edge_gate_removal.py` 全綠；R2 真資料實跑驗證 |
| **停放比對快取（#155）** | `engine_b.impact.undisposed` 92.5s（140 萬次比對） | 1,841 則真資料停放 lead 實測 **1.49–1.56s**（含 `load_context()` 5.48s；**~60x**），0 實體誤差、0 順序漂移 | 機制＋lead registry；`verify_impact_order.py`（`order_diffs=0`） |
| **三大零消費空轉退役** | `watches.json`（2.33 MB）、`account_scorecard.json`（每天抓 200 檔價）、`11_standing_go` 每日空跑 | `STATE_KINDS` 10 → **8**；退役路由回 404；本機兩份孤兒 cache 已刪；`11_standing_go` 自 `DAILY_STEPS` 移除 | 機制＋APP 層；零 socket ASGI 合約驗證 8 kind／三方路由相等／404／405／0 外洩 |
| **真實等待帳本保護** | `library/leads/event_watches.json` 1,180 active | **`active=1,180`（total=4,211）零筆流失、零改動** | 等待 registry；實檔 JSON 核對 |
| **真實排程 `18_heartbeat`** | 199s（反覆啟動 Windows `Get-Acl` 4s × 5 次＋停放比對 92.5s） | 2026-12-07 05:30 真實排程實測 **29.9s（-85%）** | `daily_run_2026-12-07.json`（連真 Neo4j） |
| **真實排程 `13_materialize`** | 2,250s（37.5 分鐘；233 檔全量物化） | 2026-12-07 05:30 真實排程實測 **962.1s（16 分鐘，-57%）**，完成 145/145 活躍頁（跳過 88 檔無敘事空轉頁）；⚠ 未單獨達原初估 `<300s`，詳見 §3 | `daily_run_2026-12-07.json`（連真 Neo4j 與外部網路） |
| **真實排程 `15_invariants`** | — | 2026-12-07 06:08 真實排程 **40.6s exit 0（15/15 PASS，0 FAIL）**；沙箱離線 11/11 PASS（4 項 Neo4j SKIPPED） | `daily_run_2026-12-07.json` ＋ `invariants_2026-12-07.json` |
| **待做清單與模型彈性（9A.4）** | `todo_ledger` 32 格含 8 格行政填空黑洞；LLM 步驟綁定單一模型；`research-drain` 1,059 行 | 精簡至 **24 格**（8 格指向 `retired_admin`）；`todo.going_concern` 收窄為「已持有 ∪ 已有故事頁」；新增 `llm.step_models`（預設 `{}` 全留 `opus+xhigh`）；`signal-triage` 加 `relay_no_new_fact`；`research-drain` 瘦身至 807 行並同步 `.agents/skills/` | 機制＋skill 層；`test_phase9a_step9a4.py`、`test_todo_ledger.py` 全綠；16 種非法輸入 fuzz 全 fail-closed |

---

## 2. R2 獨立審查與閉環修復紀錄

Phase 9A 共進行兩輪唯讀 R2 獨立審查（Step 9A.3 階段審查 ＋ Step 9A.5 結案全線審查）：

1. **Step 9A.3 R2（首輪 `CONDITIONAL_GO` → 修畢複驗通過）**：修掉 `retired_mechanism_grep.py` 2 筆腐壞條目、`_active_page_tickers` 靜默吞錯與 `--prune-inactive` fail-safe 跳過、`heartbeat.py` 遺留 `_scorecard_cohort_cell`、`engine_b/impact.py` `set` 順序漂移（344 筆 → 0）、`engine_c/db.py` 損毀清快取與真呼叫測試。
2. **Step 9A.5 結案 R2（首輪 `CONDITIONAL_GO` → 全修覆核 `GO`）**：
   - **C1**：補齊 `page_input` → `_candidate_panel` → `_candidate_overview` → `app.js` 的 `hard_gate_enabled`／`is_mega_anchor` 透傳，修正無敘事中型股（如 `LITE`）仍被標成「不寫敘事（非邊緣）」的矛盾。
   - **C2**：`load_board`／`build_candidates_artifact` 透傳 `edge_hard_gate_enabled`，`heartbeat.py::candidate_counts` 與 `daily_brief.py` 分離 9 家大買家錨點與 41 檔中大型無敘事、清掉「邊緣無法量／在門檻上」噪音。
   - **C3**：修正 `skills/daily-brief/SKILL.md:772-774` 殘留已退役 `--watches`/`--scorecard` 旗標並同步 `.agents/skills/`。
   - **C4**：將 plan 檔 9A.3 實測口徑與 `OPERATIONS.md` 統一（誠實揭露 `962.1s` 與原初估 `<300s` 之落差）。
   - **C5**：`webapp/__main__.py::_active_page_tickers()` 補檢 `current_pages()` 壞行寫入 `warnings`（INV-3），防殘缺集合誤觸 `--prune-inactive`。
   - **NB-3／NB-4**：`going_concern_scope_rows` 改雙集合去重且排除已判 `pass`；`resolve_step_model` 補空白字串防禦。

---

## 3. 誠實邊界揭露（L13／INV-5）

1. **`13_materialize` 962.1s vs 原估 `<300s`**：
   - Phase 9A.3 已透過跳過 88 檔無敘事空轉頁、退役 `--watches`/`--scorecard` 與批次共用單一 Engine C 連線，將耗時從 **2,250s 壓降 57% 至 962.1s**（遠低於 1,800s 時限，餘裕 47%）。
   - 剩餘耗時主因為 `webapp/materialize.py::_close_series()` 對 145 檔活躍頁逐檔同步呼叫 yfinance HTTP（含下市股重試）。本項不影響穩定性且涉及收盤價序列契約，正式移交 **Phase 9C（APP 去蕪存菁大改版）** 改讀 Engine C 本地 `daily_bars` 一併壓至 `<180s`。
2. **AppContainer 沙箱受限測試（須於本機終端機一鍵補跑後再 commit／push）**：
   - `.git/` 寫保護：變更尚未 commit／push。
   - Loopback TCP `accept` 受限：Starlette `TestClient`（15 支 API 測試檔）於沙箱內無法開 loopback socket，已於沙箱內以零 socket ASGI 合約驗證腳本 100% 等價驗證；仍須於本機終端機補跑 `python -m pytest` 確認真實 `TestClient`、`test_codex_daily_permissions.py`、`test_heartbeat.py::test_fx_staleness...` 與 `test_triage_batch.py::test_truncation...` 全綠，並重跑一次 `webapp materialize LITE NVDA --candidates` 讓 C1/C2 新欄位落地到快取檔。

---

## 4. 交接給下一階段（Phase 9B 與 Phase 9C）的規格與待決清單

### 交接給 Phase 9B（三條線賠率卡引擎與跨模型防呆）
- **地基已備妥**：
  - `pe_forward` 已自 `retired_mechanism_grep.py` H 組解鎖（估值模型與單點目標價續鎖）。
  - v2 敘事 `priced_in` 不再強綁 `{own_history_pctile}`。
  - `COHR` 等 B 軌中型鑽石已回主組；10 家 `excluded_mega_anchors` 已隔離。
  - 舊行政填空 8 格（含 `todo.fact_anchor`、`todo.fact_check`、`todo.bet_line`）已停辦，新做深檔的數字紀律正式由 Phase 9B 承接。
- **Phase 9B 啟動前需使用者確認的 3 個判斷點**（當時的草案同日已定案、改檔名為 [`docs/plans/2026-12-07-001-feat-phase9b-three-lines-card-plan.md`](../plans/2026-12-07-001-feat-phase9b-three-lines-card-plan.md)；下面三題是結案當下的問法，定案內容見該檔 §0.1）：
  1. 第 1 層「0 Token 機械快篩三條線」的產業常態倍數寬區間表（如 `config/sector_multiples.json`）是否直接沿用四大瓶頸區段預設寬區間（電力設備／光通訊上游／先進封裝與測試／散熱，外加硬體泛用預設），並對無覆蓋檔明確輸出「無法量：缺前瞻共識」？
  2. 第 2 層做深卡 `payoff_card.json` 的存放與版本模型：比照故事頁採 append-only 私有帳本 `library/private/alpha/payoff_cards.jsonl`（一版綁一版敘事 `brief_id`），還是內嵌進 `story_pages/<T>/page.json` 宣告？
  3. 雙自動紅燈門檻預設值：「週期高峰利潤紅燈」（當期／預期淨利率 > 歷史 5 年常態淨利率 × 1.5 或 > 歷史中位數 + 10pp）與「供給時鐘撞車紅燈」（同層競爭者新增產能落地日 ≤ 該檔翻倍驗證日），是否直接採用這組保守寬鬆起點，日後依案例再微調？

### 交接給 Phase 9C（APP 去蕪存菁大改版）
- 將 `webapp/materialize.py::_close_series()` 改為優先讀 Engine C 本地 `daily_bars`（僅缺值才 fallback），並檢討 `--tracked` 是否不為無敘事 `excluded_mega_anchors`（如 `NVDA.json`、`TSM.json`）產出個股頁（NB-2），目標把 `13_materialize` 從 962s 進一步壓至 `<180s`。
- 順帶修正 NB-1 殘留文案：`alpha/providers/closure.py:309-315` 對 `code == "mega_anchor"` 印大買家錨點說明、`engine_b/todo_ledger.py:175, 501` 對 `not_multiple` 改寫「大買家錨點仍有敘事」。
