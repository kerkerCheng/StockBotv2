---
date: 2026-12-07
topic: phase9b-payoff-card-engine
status: draft
derived_from: docs/ROADMAP.md（Phase 9B）、AGENTS.md（2026-12-06 Amendment A1）、docs/reports/2026-12-07-phase9a-closeout.md
---

# Phase 9B：三條線賠率卡引擎與跨模型防呆（草案，待拍板 3 題轉 active）

> **本檔目前為 `draft`**：Phase 9A 已於 2026-12-07 結案（R2 `GO`）。請使用者確認 §0.1 的 **3 個小判斷點**後，
> 將 frontmatter 改為 `status: active` 並更新 `docs/plans/README.md`，即可直接交由 Opus／Fable／Gemini 任一模型貼 `/phase-run` 接手實作。
>
> **目標**：把 2026-12-06 四檔（COHR／AEHR／POWL／AXTI）手工做深證實有效的**「三條線賠率卡（安全墊 Floor／現價已結帳 Implied／做滿天花板 Ceiling）＋財報三陷阱強制查核＋雙自動紅燈＋技術岔路明朗度＋交稿前紅隊核數」**制度化進純 Python 引擎與 skill，確保不管換哪一個模型做深，算術零誤差、陷阱不漏查、岔路一眼看懂。

---

## 0.1 開工前 3 個待使用者拍板的小判斷點（直接回如「1A 2A 3A go」）

1. **第 1 層「0 Token 機械快篩三條線」的產業常態倍數寬區間表（`config/sector_multiples.json`）**
   - **A（推薦）**：直接建立 `config/sector_multiples.json`（含四大瓶頸區段預設寬區間：電力設備 15–22x、光通訊上游 18–28x、先進封裝與測試 18–26x、散熱 16–24x，外加泛用硬體預設 15–22x），全部算術由 Python 固定函式執行，缺前瞻共識時明確輸出「無法量：缺前瞻共識」不硬掰。
   - **B**：只給泛用區間（15–25x），不依產業區段拆表。
2. **第 2 層做深卡（`payoff_card`）的持久化載體**
   - **A（推薦）**：獨立 append-only 私有帳本 `library/private/alpha/payoff_cards.jsonl`（一版綁一版敘事 `brief_id`，CLI `python -m alpha payoff-card <T> --check/--add`），與故事頁帳本對稱、可獨立驗證與版本追溯，Phase 9C APP 直接讀同一份。
   - **B**：內嵌進 `story_pages/<T>/page.json` 的宣告欄位（與故事頁綁死，無法單獨更新數字）。
3. **雙自動紅燈的初始機械門檻（只亮警告燈、不當分數、不自動拒投）**
   - **A（推薦）**：
     - **週期高峰利潤紅燈**：當期或預估淨利率 > 該檔歷史 5 年常態淨利率中位數 × 1.5（或高出 ≥ 10 個百分點）時自動亮紅燈提醒（防 POWL 型景氣頂點誤判）。
     - **供給時鐘撞車紅燈**：做深卡填寫的「同層競爭者新增產能落地日」≤「該檔翻倍驗證日」時自動亮紅燈提醒（防產能開出比驗證更早撞車）。
   - **B**：暫只實作欄位呈現，紅燈門檻先人工判斷、不做自動亮燈。

---

## 0.5 核准狀態、續工方式、進度表

- **待核准**：使用者回覆 §0.1 三題後，將本檔改 `status: active` 即可開工。
- **執行方式**：每步一個原子 commit，走 `skills/development-flow/SKILL.md`；命中 R2 trigger 的已知 Step：**9B.2**（新私有帳本與寫入契約）與 **9B.5**（Phase 9B 結案）。

| Step | 內容 | 執行者 | Zoom／Review | 狀態 | commit |
|---|---|---|---|---|---|
| **9B.1** | 純 Python 三條線計算核 `alpha/payoff_card.py`（零 I/O）＋ `config/sector_multiples.json`＋第 1 層 0 Token 機械快篩 provider `alpha/providers/payoff_screen.py`（接 Engine C 既有快照與共識，覆蓋 96–100% 候選，附 `absence_kind` 出口） | 任一強／中模型 | Z2／R1 | ○ | — |
| **9B.2** | 第 2 層做深卡 `payoff_card` append-only 帳本＋CLI（`python -m alpha payoff-card <T> --check/--add/--show`）：強制查核**財報三陷阱**（預收款與受限現金扣減、少數股權與完全稀釋股數、訂單可取消條款與前三大客戶集中度）＋**雙自動紅燈**（週期高峰利潤／供給時鐘撞車）＋全部算術由 Python 重算驗證（LLM 只填假設與出處，不准手算結果） | 任一強／中模型 | Z2／**R2** | ○ | — |
| **9B.3** | 升級研究雙 skill：`skills/detective/SKILL.md` 加入**五張強制搜查令**（含技術岔路一線物理瓶頸／對手實測／預收款與可取消條款／產能時鐘／稀釋結構）；`skills/stock-story/SKILL.md` 加入首屏**三條線賠率卡**、**技術岔路明朗度表**（領先指標／勝負分水嶺／目前偏向／失效條件）與**交稿前紅隊核數清單**；同步 `.agents/skills/` | 強模型 | Z2／R1 | ○ | — |
| **9B.4** | 四檔示範組實戰落帳驗證：為已做深四檔（`COHR`、`AEHR`、`POWL`、`AXTI`）填寫並驗證首批 `payoff_card` 紀錄，確認三條線輸出、B/A 軌分類、與雙自動紅燈（如 POWL 週期高峰利潤警訊、AEHR 3,500W 技術岔路）實測準確 | 強模型 | Z2／R1 | ○ | — |
| **9B.5** | Phase 9B 結案：全套 `pytest`、`audit invariants`、`retired_mechanism_grep.py`（0/0/0）、結案 R2 `WORK_REQUEST`、寫 `docs/reports/2026-12-XX-phase9b-closeout.md`（交接 Phase 9C APP 卡片 schema）並更新 `plans/README.md` 與 `ROADMAP.md` | 最後接手者 | **R2** | ○ | — |

---

## 0. 不可越線與煞車（違反即 NO_GO）

1. **嚴守煞車 B1（絕不長回目標價估值模型）**：
   - `alpha/payoff_card.py` 只輸出**三條線區間與脈絡**（①安全墊 Floor 區間／淨現金扣除預收款與受限現金；②現價反推 Implied 需達到的營收／淨利門檻；③依物理產能／長約推導的做滿天花板倍率區間），**不得輸出單點目標價、隱含報酬率（`implied_return`）、跨檔全序或部位尺寸**。
   - `scripts/retired_mechanism_grep.py` 三差集必須全程維持 **`0 / 0 / 0`**（不得新增未登記命中，也不得放寬任何既有 regex）。
2. **算術 100% 由 Python 執行（跨模型防呆核心）**：
   - LLM 只填結構化假設（附一手出處與日期），所有加減乘除（扣預收款後的真淨現金、完全稀釋後每股價值、反推必要淨利、做滿營收與倍率上限、雙紅燈觸發判別）一律由純函式 `alpha/payoff_card.py` 計算，不採信 LLM 自己寫的算術結果。
3. **缺席不得靜默補 0（INV-3）**：任何輸入（如常態淨利率、預收款、稀釋股數、產能倍數）查無一手揭露時，必須明確宣告 `absence_kind` 與「無法量：缺 X」出口，不得用 0 或猜測數字冒充有值。
4. **四個人工 gate 零放寬**：`payoff_card` 屬 A3 研究判斷（可重算、append-only），不自動入圖、不改 thesis、不下單、不放寬任何 gate。
5. **`config/sector_multiples.json` 須列入 `.gitignore` 白名單**（若需要，確保 `tests/test_config_tracking.py` 全綠），且 `git ls-files library/private` 恆為空。

---

## 1. Step 詳細規格（改哪裡／怎麼改／怎麼驗／L11-6 第④問）

### Step 9B.1｜純 Python 三條線計算核與第 1 層 0 Token 機械快篩
- **改哪裡**：
  1. `config/sector_multiples.json`（新增，具 `schema_version` 與四大瓶頸區段＋泛用預設倍數寬區間）。
  2. `alpha/payoff_card.py`（新增，嚴格零 I/O，遵守 `FORBIDDEN_IN_ALPHA`）：
     - `screen_three_lines(inputs, sector_multiples)`：吃 Engine C 快照與前瞻共識（現價、稀釋股數／總股數、現金、短期負債、長期負債、歷史淨利率序列、前瞻 `pe_forward`／營收共識），產出第 1 層 0 Token 快篩結果（安全墊初估提示、現價已結帳倍數對照產業寬區間、常態利潤偏離提示、資料源與缺席出口）。
     - `compute_deep_payoff_card(spec, market_snapshot, sector_multiples)`：吃做深結構化假設（含財報三陷阱必填欄與出處），純 Python 算出三條線結構結果與雙自動紅燈（`peak_margin_warning`、`supply_clock_collision`）。
  3. `alpha/providers/payoff_screen.py`（新增，唯一 I/O 層）：唯讀接 Engine C SQLite 批次為候選清單產生 0 Token 機械快篩表，供 CLI 與未來 Phase 9C APP 消費。
  4. `tests/test_payoff_card.py`（新增）：測零 I/O 邊界、算術精確性、負值／缺值／零值防爆、預收款扣除、完全稀釋股數、雙紅燈觸發與未觸發邊界、以及不含任何禁字／目標價鍵。
- **怎麼驗**：
  - `pytest tests/test_payoff_card.py tests/test_layer_separation.py tests/test_retired_mechanisms_stay_retired.py tests/test_config_tracking.py` 全綠。
  - 真資料唯讀 dry-run：對現有 53 檔可開＋2 檔已持有跑機械快篩，記下實際「可產出／缺前瞻共識」檔數分布（對照 96–100% 基準）。
- **L11-6 第④問**：最先壞的是 `alpha/` 零外部相依守衛（`test_layer_separation.py`）與 `retired_mechanism_grep.py`（若命名用到 `valuation`、`implied_return`、`future_target` 等禁詞會立刻紅燈）。落地前全程避開禁詞並跑這兩支守衛。

### Step 9B.2｜第 2 層做深卡 append-only 帳本、三陷阱強制契約與 CLI（⚠ 命中 R2 trigger）
- **改哪裡**：
  1. `alpha/providers/payoff_cards.py`（新增）：append-only 私有帳本 `library/private/alpha/payoff_cards.jsonl` 讀寫與驗證（一版綁一版現行敘事 `brief_id`，具 `card_id`、`supersedes_id`、`created_at`、`track` ∈ `{"B", "A"}`、三條線假設＋**財報三陷阱強制檢查區塊**＋每項逐字出處）。
  2. 寫入端契約檢查（缺任一陷阱欄或只寫「待查」一律拒收；允許誠實宣告「無法量：缺 X（出處／查過哪份年報）」）：
     - 陷阱 ① **安全墊真現金**：必須填寫「帳上現金、客戶預收款／合約負債、受限現金、有息負債」四數與出處，由 Python 算出真淨現金（`cash - restricted_cash - customer_deposits - total_debt`）。
     - 陷阱 ② **完全稀釋與歸屬**：必須填寫「基本股數、可轉債／權證／RSU 稀釋股數、少數股權扣減比例（如通美子公司）」與出處。
     - 陷阱 ③ **訂單品質與集中度**：必須填寫「單一／前三大客戶營收占比、長約／backlog 是否可取消或帶 take-or-pay／預付款」與出處。
  3. `alpha/cli.py`：新增 `python -m alpha payoff-card <T> --check <spec.json>`、`--add <spec.json>`、`--show`、`--screen` 子命令。
  4. `tests/test_payoff_card_ledger.py`（新增）：驗證 append-only、三陷阱缺欄拒收、Python 重算覆蓋任何錯算、壞行 INV-3 fail-closed。
- **怎麼驗**：
  - `pytest tests/test_payoff_card.py tests/test_payoff_card_ledger.py tests/test_retired_mechanisms_stay_retired.py` 全綠，並執行 Step 9B.2 R2 唯讀審查。
- **L11-6 第④問**：若把 `payoff_cards.jsonl` 存錯路徑或忘記在壞行時回報 errors，會違反 `library/private/` 隔離與 INV-3；寫入測試必測壞行回報與私有路徑紅線。

### Step 9B.3｜升級 `detective` 五張強制搜查令與 `stock-story` 岔路明朗度／紅隊核數
- **改哪裡**：
  1. `skills/detective/SKILL.md`：新增**五張強制搜查令**（① 財報三陷阱一手核實 ② 技術岔路與物理瓶頸實測〔對手產品、散熱／良率／封裝規格、業內一手或高可信來源線索〕 ③ 供給時鐘〔同層擴產時間表與買方長約期限〕 ④ 週期位置與常態淨利率 ⑤ 反向證據與被取代路徑）。
  2. `skills/stock-story/SKILL.md`：更新故事頁結構，首屏強制嵌入由 `python -m alpha payoff-card <T> --show` 產出的三條線賠率卡區塊、新增**技術岔路明朗度表**（岔路議題｜目前偏向｜關鍵領先指標｜何時見分曉｜會翻盤的反證），並新增**交稿前紅隊核數 5 問**。
  3. 跑 `python scripts/sync_agent_skills.py` 同步 `.agents/skills/`。
- **怎麼驗**：
  - `scripts/sync_agent_skills.py --check` 通過；`tests/test_detective.py`、`tests/test_story_pages.py`、`tests/test_retired_mechanisms_stay_retired.py` 全綠。
- **L11-6 第④問**：`tests/test_webapp_ask_claude.py` 與 `tests/test_detective.py` 斷言 `skills/detective/SKILL.md` 的觸發詞與邊界句（如 `觸發詞：偵探`、`不改候選狀態`），升級時不得誤刪既有契約句。

### Step 9B.4｜四檔示範組實戰落帳驗證（COHR／AEHR／POWL／AXTI）
- **改哪裡**：為四檔已做深標的依一手財報與既有蒐證寫入首批 `payoff_card` 紀錄至 `library/private/alpha/payoff_cards.jsonl`（不改 repo tracked code，只寫私有帳本＋跑驗證腳本記錄結果）。
- **怎麼驗**：
  - 四檔全部通過 `python -m alpha payoff-card <T> --check` 與 `--add`；
  - 檢查實測結果：`POWL` 正確點亮週期高峰利潤警訊、`AEHR` 正確呈現 A 軌低安全墊＋3,500W 技術岔路與稀釋風險、`COHR` 呈現 B 軌安全墊與 2028+ 長約天花板、`AXTI` 正確扣除通美少數股權與中國出口許可風險。

### Step 9B.5｜Phase 9B 結案（Completion Gate ＋ R2 獨立審查）
- **做什麼**：跑全套 `pytest`、`audit invariants`、`retired_mechanism_grep.py`（0/0/0）、發結案 R2 `WORK_REQUEST` 給乾淨唯讀 reviewer；達 `GO` 後撰寫 closeout 報告（含交接給 Phase 9C APP 的 `payoff_card` JSON schema），更新 `plans/README.md` 與 `ROADMAP.md`。

---

## 2. 結案 R2 `WORK_REQUEST` 範本

```text
WORK_REQUEST（R2 — Phase 9B 結案審查）
Target: docs/plans/2026-12-07-001-feat-phase9b-payoff-card-engine-plan.md 及 Phase 9B 所有 commits（9B.1–9B.4）
Claimed acceptance:
  1. alpha/payoff_card.py 嚴格零 I/O，全部算術由 Python 固定函式執行，不輸出單點目標價、implied_return、排序或部位尺寸（煞車 B1）
  2. 第 1 層 0 Token 機械快篩對現有候選組覆蓋率達 96–100%，缺值誠實輸出 absence_kind
  3. 第 2 層 payoff_card append-only 帳本強制檢查財報三陷阱與雙自動紅燈，壞行 fail-closed（INV-3）
  4. skills/detective 與 skills/stock-story 完成升級並同步 .agents/skills/
  5. COHR／AEHR／POWL／AXTI 四檔示範卡通過寫入驗證且紅燈／分類符合一手財報事實
  6. 全套 pytest、audit invariants、retired_mechanism_grep.py（0/0/0）全綠
Do not trust: 上面宣稱皆為待驗證，不是事實
Task: 直接讀 repo 與 diff，自己跑可證偽的檢查，回 REVIEW（GO / CONDITIONAL_GO / NO_GO）
Boundaries: 嚴格唯讀——不改 code、不 commit、不核准 pq2、不入圖、不動 thesis
```
