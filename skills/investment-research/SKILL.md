---
name: investment-research
description: >
  對知識圖譜（Neo4j）+ 財務資料（SQLite）提問，產出有根據的投資研究回答。
  當使用者問關於標的的瓶頸性、競爭地位、供應鏈位置、thesis 狀態、或說「評估XXX」、
  「分析XXX的競爭位置」、「XXX 在 CPO 供應鏈的地位」、「thesis 還成立嗎」、
  「建議買嗎」、「怎麼看XXX」、「幫我分析$TICKER」時，使用本 skill。
  研究 agent（Claude Code / Codex）是分析引擎；圖譜是跨 session 的持久記憶；本 skill 定義如何接取這份記憶並組成回答。
  觸發詞：評估、分析、怎麼看、建議、thesis、CPO、瓶頸、供應鏈、$TICKER。
---

# 投資研究 Skill（v2）

> **讀法（2026-12-12 Phase 9D Step 9D.8 重排）：** 四段——① 這份 skill 回答什麼 → ② 現在照做的步驟 → ③ 每一步的終局 → ④ 不做的；每段第一句是結論。事發經過與已退役機制的沿革在同資料夾的 [`HISTORY.md`](HISTORY.md)（不自動載入）。
> 本檔任何句子與 `AGENTS.md` 衝突時以 `AGENTS.md` 為準：**系統不給部位尺寸**——買多少、什麼時候買由使用者自行判斷並手動下單。

## ① 這份 skill 回答什麼（原「⚠️ 定位先讀」）

**這個系統的核心不是自動化，是記憶。**

研究 agent（Claude Code / Codex）是分析引擎，知識圖譜（Neo4j）是持久的、跨 session 的研究筆記本。
使用者問問題 → agent 從圖取 context → 結合財務數據 → 合成有根據的回答。

**圖譜能做的事：**
- 記住哪些公司在哪個供應鏈位置
- 記住哪些主張有哪些來源支撐（可追溯）
- 記住 `sole_source`、`substitutability`、`ramp_difficulty` 等瓶頸屬性
- 記住 thesis 與可證偽條件（`disproof_condition`）

**圖譜不能做的事：**
- 不能替你判斷分析好不好（這是研究 agent 的工作）
- 不能自動更新（需要你餵新文件進去）
- 不能驗證自己的來源是否偏誤（你要問研究 agent）

## ② 現在照做的步驟

**先把問題分進四類之一，照該類的命令取圖與財務、再合成回答；每次回答都附來源品質標注與知識缺口。** 公司不在圖中時先走 onboarding 那一段。

### 手上有什麼（原「系統架構」）

```
使用者問題
    ↓
[本 skill — 研究 agent 分析]
    ↓                        ↓
Neo4j 圖                  SQLite 財務數據
query/graph_context.py    engine_c/checklist.py
    ↓                        ↓
供應鏈結構 + 主張 + 來源   財務快照 + 財務核驗五項
    ↓                        ↓
         合成回答（agent）
```

**指令參考：**
```powershell
# ⚠ 2026-09-22（Phase 0）：Engine D 研究側的三支命令（evaluate-signal／重新評估／今日動作）
# 已退役（ROADMAP Phase 0／G12）。沒有替代命令——「今天有什麼」改由零 LLM 的心跳回答：
python -m crons.heartbeat

# 取公司子圖 context（2 跳供應鏈）
python query/graph_context.py --company-id co:<ticker_lower>

# 取全圖 context（Lane Memo 用）
python query/graph_context.py

# 財務核驗清單
python engine_c/checklist.py <TICKER>

# 生成 Lane Memo（需要 context 輸入）
python thesis/generate_lane_memo.py --company-id co:<ticker_lower>
```

### 問題分流（四類）

#### 類型 1 — 快速事實查詢

**觸發：** 單一具體問題，不需要完整 thesis。
- 「SIVE 在 CPO 是 sole_source 嗎？」
- 「Coherent 的 CPO 相關節點有哪些？」
- 「圖裡有哪些公司的 `substitutability < 2`？」

**流程：**
1. 執行 `python query/graph_context.py --company-id co:<ticker>` 取子圖
2. 直接從 context JSON 找相關屬性/邊
3. 回答時標明 evidence_tier 和 source_ids（讓使用者知道根據來自哪）
4. 明確說出圖裡沒有的資訊（不要自己推斷填補空缺）

**格式：** 2-5 段直接回答 + 來源品質標注（tier 幾、哪份文件）+ 什麼是圖裡沒有的

---

#### 類型 2 — Thesis 評估

**觸發：** 使用者想知道某個方向是否成立、是否要進場/出場。
- 「SIVE 值得繼續持有嗎？」
- 「CPO 供應鏈的瓶頸 thesis 還成立嗎？」
- 「我應該評估哪些公司？」

**流程：**
0. 若使用者提供新 Signal，走 [`skills/lead-intake`](../lead-intake/SKILL.md) 登記成 lead；
   若問題是「我現在是否該動作」，跑 `python -m crons.heartbeat` 讀段 2（變了什麼）與段 4（部位）。
1. 執行 `python query/graph_context.py --company-id co:<ticker>` 取子圖
2. 執行 `python engine_c/checklist.py <TICKER>` 取財務快照
3. 評估以下四個維度（這是研究 agent 的判斷，不是自動化）：

| 維度 | 要問的問題 |
|------|-----------|
| **供應鏈位置** | 這家公司在哪個 abstraction_level？role 是什麼？有幾條邊？ |
| **瓶頸性** | `sole_source` 有多少？`substitutability` 分布？替代路徑存在嗎？ |
| **來源品質** | 最強主張是 tier 幾？origin_entity 有幾個？有無 L8 偏誤？ |
| **財務錨點** | 毛利率趨勢？三題：會死嗎（歸零旗標）／已定價嗎（三條線：現價買到哪一年的共識、做滿要的哪些不在共識裡——寫「已反映」一定寫到哪一年；自己的歷史百分位 2026-12-06 Phase 9A 已退役，12-09 修訂 A9 起敘事任何一格帶舊尺記號寫入端拒收）／出現在數字裡了嗎？ |

4. 套 L8 偏誤檢查：若所有關鍵主張的 source_ids 都是同一家公司的文件 → 主動警告
5. 回答要包含：現在知道什麼 / 還不確定什麼 / 什麼資訊能改變看法
6. **研究結論的去處是：**
   要入圖走 `ra_admission`（pq2 核准）、構成方向寫 Lane Memo（含 `disproof_condition` 三件套）、
   兩者都不到就 park 並留 `trace_*` 欄位。**系統不給尺寸，也不再算任何 ceiling。**

**格式：** 結構化評估（位置 → 瓶頸 → 來源品質 → 財務） + 信心度 + 知識缺口

---

#### 類型 3 — 完整 Lane Memo

**觸發：** 使用者明確說要 Lane Memo，或首次深度評估某個 thesis。
- 「幫我出一份 SIVE 的 Lane Memo」
- 「生成 CPO 的 thesis 文件」

**流程（對話式，主路線）：**
1. 執行 L8 gate 檢查：
   ```bash
   python -c "from thesis.generate_lane_memo import _check_source_diversity; ctx,p=_check_source_diversity('co:<slug>'); print(ctx)"
   ```
   若 gate 未過 → 說明缺哪類文件，**不繼續**。若用戶確認 override → 繼續並在 memo 標注。
2. 取圖 context：`python query/graph_context.py --company-id co:<slug>`
3. 取 Engine C 數據：`python engine_c/checklist.py <TICKER>` + `python engine_c/market_data.py <TICKER>`（若 ticker 已知）
4. **研究 agent 在對話裡直接生成 Lane Memo**，依 `prompts/lane_memo_system.md` 格式
5. 生成後逐項核查（agent 自己做）：
   - `variant_perception` 有沒有？格式是否「股價隱含 X → 本 thesis 認為 Y → 催化劑 Z」？
   - `disproof_condition` 有沒有？附沒附核查頻率和觸發後 48h 動作？
6. 缺 `variant_perception` 的「股價隱含」數字 → 讀三條線卡 ②；沒卡就標 `[TODO: 還沒有三條線卡]`，不自己算估值
7. 請用戶確認後，寫入 `thesis/<company>_v<N>_lane_memo.md`

**備用路線（自動化 / cron）：**
```bash
python thesis/generate_lane_memo.py --company-id co:<slug> --ticker <TICKER> --override-gate --override-reason "<理由>"
```
需要 `.env` 的 `ANTHROPIC_API_KEY`。日常對話不需要跑這條路線。

**格式：** 完整 Lane Memo 文件（存 `thesis/`）+ 四道 gate 的缺口清單

---

#### 類型 4 — 「我該投多少」：系統不給尺寸，只給持倉現況與硬上限（需 Google Sheets 資料）

**觸發：** 使用者問「我該投多少」、「這檔值不值得加倉」、「我的 AI bucket 還有空間嗎」。

**流程：**
0. ⚠ **2026-09-22（Phase 0）：Engine D 的 `today`／`card`／`evaluate-signal`／重新評估
   與 `record-choice`／`record-fill` 已退役**（ROADMAP Phase 0／G12：舊店凍結唯讀）。
   既有持股的現況讀 `python -m crons.heartbeat` 段 4；**成交紀錄改由 `scripts/record_trade.py`
   寫 Sheet 與 trade_log**，5% 單筆與 ETF 槓桿 cap 的硬擋在那條路上（批 4 落地），
   `--override --reason` 才放行並留收據。**系統不給尺寸、不下單、不連 broker，永遠人工。**
1. 執行 `python fetchers/gsheets.py --ticker <TICKER>` 取持倉資料
2. 執行 `python fetchers/gsheets.py --summary` 取 ai_theme bucket 使用率
3. 查 Engine C 估值數據：`python engine_c/checklist.py <TICKER>`
4. 執行 `thesis.preconditions.check_all(<TICKER>)`；五項清單含 `manual_required` 或 `missing` 時，只列待補項
5. **不算倉位上限**：不呼叫任何 position limit 函式、不在 skill 內抄寫百分比或自行算另一套（舊第 5 步 2026-12-12 退役，理由見 ④、原文見 HISTORY H3）
6. 讀最新 Portfolio Risk Snapshot（本機可跑 `& '.venv\Scripts\python.exe' scripts\daily_beta_snapshot.py --format json --no-refresh --risk-view full --no-record-risk`）：ETF 槓桿與 `single_position_nav_cap` 是 hard block；issuer concentration／alpha 總量只列 warning。回答必附 investment／beta `policy_version`、原始 analyst coverage、query-time coverage view，並明說 issuer look-through 若為 `partial` 不能冒充完整 ETF 成分覆蓋。

硬上限的規則語意見 `docs/investment-sop.md`；當前數字唯一權威是 `config/investment_policy.json`。`crowding` 不寫入 Engine C。

**輸出格式：**
```
## 持倉與硬上限（不是倉位建議）

持倉狀態：[已持有 / 尚未持倉]
曝險：已知至少 X% NAV（issuer look-through 為 `partial` 時一律這樣寫）
離硬上限多遠：5% 單筆上限、ETF 槓桿 cap 各剩多少（照 Portfolio Risk Snapshot 抄）
政策版本：<policy_version>

⚠ 注意：
- [若 L8 不足：提醒 Lane Memo 不能生成，建議先補文件]
- [研究面：這一檔敘事的候選狀態（可開／缺 X／不要／已持有）與反證在不在盯]

系統不給尺寸：買多少、什麼時候買由你決定；成交後照 `scripts/record_trade.py` 記。
```


**GSHEETS 未設定時：**
若 `GSHEETS_SPREADSHEET_ID` 未設定，告知使用者：
「需要設定 Google Sheets 連接才能讀持倉與曝險。
 請在 `.env` 設定 `GSHEETS_SPREADSHEET_ID` 和 `GSHEETS_SERVICE_ACCOUNT_JSON`。
 可先參考 `fetchers/gsheets.py` 的欄位格式建立工作表。」

---

### 公司不在圖中時（Onboarding 觸發）

若 `query/graph_context.py --company-id co:<ticker>` 回傳空圖或「公司不在圖中」：

**不要自己從 training data 回答。** 訓練資料是舊的、無法追溯。

正確做法：
1. 告知使用者：「圖裡還沒有這家公司的資料，需要先 onboarding」
2. 引導走 `docs/onboarding-sop.md` 流程（5 步：EDGAR/手動取文件 → extract → validate → load → 驗證）
3. 如果使用者只想快速評估（不想 onboarding），可以：
   - 用 training data 給初步看法，**但必須明確標示「非圖內資料，無法追溯」**
   - 列出「若要入圖，最值得找的 3 種一手來源」

---

### 來源品質標注（每次回答都要做）

回答投資相關問題時，必須附上來源品質說明：

```
根據圖內資料：
- [主張A]：來源 coherent_q3fy26_s2（tier 1 — 法說會逐字稿，Coherent 2026Q3）
- [主張B]：來源 sivers_ar2024_s7（tier 1 — 年報，Sivers 2024），⚠️ 自我報告（L8）
- [主張C]：無圖內來源 — 以下為推斷，請自行驗證
```

**L8 偏誤自動觸發條件：** 若節點的主要 claims 的 source_ids 裡 `origin_entity` 全是同一家公司 → 加 ⚠️ 警告：「供應商自稱，缺獨立佐證」

**來源缺口識別：** 若 sole_source=True 但所有來源都是供應商自己的文件 → 標注 `sole_source_evidence_quality: weak`，並建議找客戶端或第三方文件

---

### 知識缺口的正確處理

當圖內資料不足以回答問題時，**明確說出缺什麼**，比猜測填補更有價值：

```
目前圖內缺口：
- 未見客戶端確認 SIVE 的 sole_source 地位（只有 Sivers 自稱）
- 無 POET Technologies 的詳細技術比較（尚未入圖）
- 財務數據缺 backlog 資訊（需手動輸入）

建議的下一步（按優先序）：
1. 找 Coherent 2025 法說會——他們是 SIVE 的客戶，可確認或否認獨佔
2. 取 O-Net 6963.HK 最近財報——競爭者，可評估替代威脅
3. 更新 Engine C backlog 手動欄位
```

## ③ 每一步的終局

**每一類問題都停在「回答＋來源品質＋缺口」；要動任何 authority（入圖、thesis、資本）的結論一律停在 pq2 或使用者手上，本 skill 不自己做。**

| 類型 | 做完長什麼樣 | 停在哪 |
|---|---|---|
| 1 快速事實 | 2–5 段直接回答，每個主張帶 tier 與 source_ids，另寫「圖裡沒有的」 | 圖裡沒有就說沒有，不推斷填補 |
| 2 Thesis 評估 | 位置 → 瓶頸 → 來源品質 → 財務＋信心度＋知識缺口；結論去處三擇一（`ra_admission`／Lane Memo／park 留 `trace_*`） | 要入圖就停在 pq2，不自己入圖 |
| 3 Lane Memo | 使用者確認後寫入 `thesis/<company>_v<N>_lane_memo.md` | L8 gate 未過：說明缺哪類文件、不繼續（使用者 override 才繼續並在 memo 標注） |
| 4 我該投多少 | 持倉、曝險（已知至少 X%）、離硬上限多遠、政策版本 | 不給尺寸；`GSHEETS_*` 未設定就照實說要設定 |
| 公司不在圖中 | 引導 onboarding；或明標「非圖內資料，無法追溯」的初步看法＋最值得找的 3 種一手來源 | 不用 training data 冒充圖內資料 |

## ④ 不做的

**不給尺寸、不下單、不入圖、不改 thesis；研究結論要動 authority 一律走 pq2。**

### 投資建議的邊界

本系統是**研究工具，不是投資顧問**：

- **Lane Memo**：方向性備忘，說「thesis 是否成立」，不說「買多少」。**它是隨叫隨到的一頁式視圖，不是流程的一站，不 gate 任何事**（`docs/ARCHITECTURE.md` §9）
- **敘事與個股故事**：研究的終點。敘事宣告候選狀態（可開／缺 X／不要／已持有，封閉字彙）與反證；故事頁是給人讀的長版（`skills/stock-story`）。兩者都不給尺寸（舊「Decision cohort」層 2026-09-22 隨 Engine D 研究側退役）
- **買多少、何時買**：永遠是使用者自己判斷並手動下單，系統不給部位尺寸

> ⚠ **2026-09-02 起沒有「Watchlist／Underwrite」這兩層了**（實測：升格標記在生產碼中沒有任何下游消費端）。若你在別處讀到「升格 Watchlist」，那是還沒清乾淨的遺物——**判準以 `ARCHITECTURE.md` §9 為準**。

Lane Memo 的四項前置條件（`thesis/preconditions.py`；舊稿稱「L9 三個前置條件」，與 AGENTS 現行 L9 不是同一條；仍然有效，只是它們不再通往任何「層」）：
1. Lane Memo 評分通過（`thesis/scoring_rubric.md`）
2. `variant_perception` 已明確寫出（股價隱含假設 X → 本 thesis 認為 Y → 催化劑 Z）
3. 財務核驗清單 5 項完成（`engine_c/checklist.py`）
4. 最小投資規則已定義：見 [`docs/investment-sop.md`](../../docs/investment-sop.md)（`thesis/preconditions.py` 的 L9 gate 依賴此檔）

### 已退役、不得回填的

- **倉位建議（舊類型 4 的第 5 步與輸出格式，2026-12-12 照現況退役）**：`thesis.investment_policy` 已不存在，同名的 `calculate_position_limit` 住 `risk/policy.py`、只給 paper 組合與測試用；AGENTS「系統不給部位尺寸」。舊流程與舊輸出格式逐字見 HISTORY H3。
- **Engine D 的決策主幹**（`action`／`urgency`／paper／live 欄位）與**五軸 assessment 交給 Decision Lab 重算**：2026-09-22 Phase 0 退役，系統不再輸出 `action` 或 `urgency`（沿革見 HISTORY H1、H2）。

- ~~Engine D operational workflow／explicit live facts~~：整組已於 2026-09-22（Phase 0）退役；
  舊店只剩唯讀歷史（`python -m decision_lab history`／`status`）

### 已知限制（等真實流量撞）

- **variant_perception 的「股價隱含」那一半讀三條線卡 ②**：沒有卡的檔只能標 TODO，不自己算估值
- **圖的範圍跟著題材走**：2026-12 已有 CPO、算力、記憶體、成熟／特殊製程、機器人、太空太陽能等領域；問到圖外的題材照「公司不在圖中時」走
- **sole_source 常缺獨立確認**：供應商自報的關鍵主張（L8）需要客戶端文件補強（v0 當時的例子是 SIVE）
- **backlog 和客戶集中度需手動輸入**：不是 yfinance 能自動抓的欄位

---

## 與其他 skill 的分工

| 情況 | 用哪個 skill |
|------|-------------|
| 丟進來一條推文/新聞/小道消息，要入庫 | `skills/lead-intake` |
| 已有 thesis，要找反駁角度 | `skills/blind-spot-audit` |
| 問關於某公司/市場的投資研究問題 | 本 skill |

---

## 與既有系統的接點

- 每日現況（零 LLM 五段）：`python -m crons.heartbeat`
- 成交紀錄與硬擋：`scripts/record_trade.py`（寫 Sheet 與 `library/trades/trade_log.jsonl`）
- 取圖 context：`query/graph_context.py`
- 財務快照：`engine_c/etl_yfinance.py`、`engine_c/checklist.py`
- Lane Memo 生成：`thesis/generate_lane_memo.py`
- Lane Memo 評分：`thesis/scoring_rubric.md`
- 新公司 onboarding：`skills/company-onboard/SKILL.md`
- 個人持倉資料：`fetchers/gsheets.py`（需 `.env` 設 GSHEETS_*）
- 來源分類標準：`config/signal_sources.json`（訊號來源登記表，CONCEPTS「Signal Source Registry」）＋證據四階
