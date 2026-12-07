---
date: 2026-12-07
topic: phase9b-three-lines-card
status: active
derived_from: docs/ROADMAP.md（Phase 9B，A3 修訂）、AGENTS.md（2026-12-06 消費契約）、docs/reports/2026-12-07-phase9a-closeout.md、使用者 2026-12-07 十題作答
---

# Phase 9B：三條線賠率卡引擎與跨模型防呆（給執行模型的完整 plan）

> **執行者：強／中模型皆可，全程走 `skills/development-flow/SKILL.md`（Z1 以上預設 R1）。**
> **開工前必讀（順序）：** `AGENTS.md` 全文 → `docs/ROADMAP.md` Phase 9B 列 → `CONCEPTS.md`「Phase 9 消費與研究詞彙」→ 本 plan
> → 對照組 `library/private/alpha/three_lines/handmade_2026-12-06.md`（私有、不進 Git；12-06 使用者讀過的四張手工卡）。
> **每個 Step 交回 `HUMAN SUMMARY` ＋ 八欄；Acceptance status 每個數字註明數的是哪一層，不得出現「幾檔通過某個 filter」型驗收（G10）。**
>
> **一句話目標：** 把 12-06 四檔手工卡（COHR／AEHR／POWL／AXTI）做成換哪個模型都算得出同一張的東西——假設由研究 session 填、
> 每個數字指得回原文、全部算術由 Python 算；卡片只給人讀，不擋、不排、不給尺寸。

---

## 0.1 定案紀錄（使用者 2026-12-07 作答）

草案（同日稍早、另一個 session 寫的）經盲點檢查後，使用者答「**1B 2A+ 3A+ 4A 5A 6A 7開 8A 繼續吧**」，讀到手工卡原文後再補答兩題。

| # | 判斷點 | 定案 |
|---|---|---|
| 1 | 換算倍數 | **1B**：快篩用**單一泛用換算尺**（本益比 15–25 倍，標成「使用者定的錨」＋日期＋重看日），不分產業區段、不建「哪檔屬哪一區段」對照。分區段的區間只出現在做深卡，由研究 session 宣告並附理由 |
| 2 | 做深卡的載體 | **2A＋**：獨立 append-only 私有帳本；**只存假設、不存算好的結果**；`brief_id` 只當「寫的時候對著哪一版敘事」的紀錄，不當綁定鍵；過期看財報期，不看敘事換版 |
| 3 | 兩面警示旗 | **3A＋**：只做在做深卡；改叫**警示旗**（不是會死嗎那四盞燈，不進候選狀態）。供給時鐘撞車＝純日期比較，兩個日期各掛 watch。週期高峰利潤＝逐年淨利率序列印在卡上，**門檻等六張卡後由使用者定**，之前只印數字 |
| 4 | 英文識別字 | **4A**：模組與指令用 `three_lines`／`three-lines`；中文名「三條線賠率卡」不變 |
| 5 | 輸出鐵則 | **5A（第二條已撤回、改由第 9 題取代）**：沒有每股價位或「值多少」欄；三條線並排、不相除成單一賠率數字；快篩表列序固定、沒有總分欄 |
| 6 | 軌別標籤 | **6A**：照 CONCEPTS 四類（B 軌／A 軌／週期時間差／Pass・等條件），研究 session 宣告並附一句理由，使用者可改判；不進任何狀態、排序、尺寸 |
| 7 | 執行期間命中的 R2 | **開**（常規 opt-in，同 9A） |
| 8 | 四檔對照組 | **8A**：12-06 手工卡已從逐字稿整理進私有區；四檔輸出**由使用者讀過才算驗收** |
| 9 | 安全墊算法 | **照手工卡**：允許「低谷情境」（低谷營收 × 淨利率 × 倍數 ＋ 自有淨現金），假設逐項附出處或理由，只印「約現價幾倍」的區間 |
| 10 | 倍數幾把尺 | **只能往保守調**：一張卡宣告一個成熟常態區間，已結帳與天花板共用（天花板不准假設倍數擴張）；安全墊預設用區間下緣，可另宣告更低的低谷倍數並附理由 |

**併入的三點方向調整（同日使用者同意）：**
① 快篩只印事實和反推那一行，不下「高於／低於區間」的判定、不亮旗；② 第 1 題由 1A 改 1B（理由見 §0.2）；
③ **先用再磨**——純函式與輸入核對做完就先出六張卡（四檔示範＋兩檔做深），旗的門檻與 skill 的措辭等使用者讀過六張卡再定。

## 0.2 這張卡是什麼、不是什麼

**是什麼（12-06 手工卡的三條線，白話）：**
1. **安全墊**——夢落空或晚兩年，靠老本行＋自有淨現金，撐得住現在股價的幾折。
2. **現價已結帳多少未來**——用今天的市值和一個成熟常態倍數反推，市場已經要求它做到多少營收／淨利；再拿去對共識、指引、產能。
3. **做滿天花板**——產能做滿 × 合理淨利率，同一個常態倍數下大約是現價的幾倍。

**和 Phase 0 退役機制的差別（防線在行為，不在名字）：** 三條線回答的題目，Phase 0 退役的估值鏈也答過（現價反推、同業倍數、要幾倍、賭注四價）。
這次准做的是：**區間不是單點、對現價的比例不是價位、只給人讀不進任何排序／filter／gate、假設與算術分家**。四條都有測試（§0）。

**09-11 否決過的東西不重做：** 同業分組估值（`peer_groups.json`）當時量過——同一組 7 檔遠期本益比 9.9–33.2 倍，「需求同源不代表估值可比」
（`docs/archive/roadmap-pre-alpha-edge.md:472`）。所以快篩**不把個股本益比拿去對產業區間下判定**，也不建區段對照表；換算尺只是把市值翻成
「現價要求的淨利」的單位換算。

**手工卡原文裡三件要由引擎收斂的事（對照組檔尾）：** ①安全墊是低谷情境算的（第 9 題）；②三條線各用一把倍數、天花板含倍數擴張（第 10 題）；
③反推用的出價口徑不一致（COHR 用市值、另外三檔用市值扣自有淨現金）——引擎統一成「**稀釋後市值 − max(自有淨現金, 0)**」，口徑印在卡上。

**12-06 brainstorm 裡沒進憲法、本 plan 不做的：** 「賠率 ≥ 3:1」的進場條件、試錯倉占 NAV 幾 % 的尺寸建議、「等跌到某個價位區間」的價位。

## 0.4 ROADMAP 修訂 A3（五欄；使用者 2026-12-07 核准內容，本 plan 入庫的同一個 commit 改 ROADMAP）

| 欄 | 內容 |
|---|---|
| **原 roadmap** | 9B 列：引擎 `alpha/payoff_card.py`、做深卡 `payoff_card.json`、「封閉產業常態倍數寬區間」、「自動亮週期高峰利潤與供給時鐘撞車雙紅燈」；先升級兩份 skill 再做四檔示範；驗收含「全候選機械快篩產出率（對照 48–50/50 基準）」「4 檔通過雙紅燈測試」 |
| **新觀察** | （實測命令與數字住 §3 已知陷阱）①指令名會命中退役守門 E 組；②Engine C 沒有淨利欄位、55 檔裡 38 檔沒有任何損益歷史，草案的高峰紅燈第 1 層 0/55 算得出；用營業利益率代理試算，示範檔 POWL 不亮；③55 檔裡遠期 EPS 共識為正的只有 47 檔；④同業分組估值 09-11 量過否決；⑤APP request path 不能讀帳本、不能跑模型；⑥手工卡原文：安全墊是低谷情境、三條線各用一把倍數、出價口徑不一致 |
| **proposed change** | 9B 列改寫成 §0.1 的十題定案：識別字 `three_lines`；快篩用單一泛用換算尺、只印事實與反推行；做深卡一個常態區間只能往保守調、安全墊照手工卡；警示旗只在做深卡、高峰旗門檻後定；順序改成先出六張卡再定 skill；驗收改成「每檔每格有值或宣告缺席（有值率只印）＋等待 registry 的供給時鐘 watch 條數＋使用者讀過六張卡」 |
| **why** | 不改的話：守門會紅或被迫靠 keep-list 放行新機制；高峰紅燈做不出來或只在做深卡亮卻宣稱全候選；快篩長回否決過的同業比較；9C 接不上；四檔示範對不上使用者讀過的那一版 |
| **impact** | 檔名與指令名改變（CONCEPTS 同步）；9B 會跨到使用者讀完六張卡才結案；交給 9C 的是 view 函式與有版本號的輸出 schema，不是帳本；不動 `AGENTS.md` 任何判準句 |

## 0.5 核准狀態、續工方式、進度表

- **本 plan 已核准**（§0.1）。Z2 的 Step 不再停等核准；`AGENTS.md`「常規推進授權」照用——Verdict `GO` 且無待使用者決定事項就接下一個 Step。
- **會停下來的地方只有三個：** ①Step 9B.3 結尾（六張卡等使用者讀）；②Step 9B.4 開頭（高峰旗門檻由使用者定）；③六條停止條件。
- **執行期間六條 trigger 命中的 R2：常規 opt-in（開）。** 已知命中：**9B.2**（新的 append-only 帳本與寫入契約；單位／幣別／期別——一併審 9B.1 的同一類處理）
  與 **9B.5**（結案）。開 R2 前先跑 `python -m crons.llm_quota` 印週額度（不擋，只印）；R2 進行中不寫主樹。
- **每個 Step 一個 commit，訊息第一行寫 Step 編號；GO 就 push**（push 前 `git ls-files library/private` 必為空）。進度表由執行者在該 Step 的 commit 把 `○` 改 `✅`。
- **同一 working tree 只讓一個 writer：** 開工 `& '.venv\Scripts\python.exe' scripts\writer_guard.py check --minutes <N>` → `acquire --minutes <N> --purpose "Phase 9B Step <編號>"`，
  收工（含中斷交棒）必跑 `release`。台北 **05:15–07:05** 是 daily 避讓窗，跨窗前在 Step 邊界 commit＋push＋release。
- **本 Phase 不動排程：** 不改 `crons/`、不加 daily 步驟、不新增待做清單 ⑤ 的格子（快篩與卡片進每日物化是 9C 的事）；無人值守的 drain 不得寫卡（做深不在它的範圍）。

**續工指令：** `/phase-run docs/plans/2026-12-07-001-feat-phase9b-three-lines-card-plan.md`
（不能用 skill 時：「讀這份 plan，依 §0.5 進度表與 `git log --oneline -20` 從第一個未 ✅ 的 Step 接續，走 `skills/development-flow/SKILL.md`，每步 commit＋push 並更新進度表，收工放鎖。」）

| Step | 內容 | 狀態 | 執行者 | Zoom／Review | commit |
|---|---|---|---|---|---|
| **9B.0** | 文件對齊：本 plan 轉 active（改檔名）、ROADMAP A3、CONCEPTS 條目、`plans/README.md`、9A 結案報告的連結 | ✅ 2026-12-07 | 強模型 | Z2／R1 | `4db21e72` |
| **9B.1** | 純函式計算核 `alpha/three_lines.py`（零 I/O）＋`config/three_lines.json`＋快篩 provider 與 `three-lines screen`＋request path 禁 import | ✅ 2026-12-07 | 強／中模型 | Z2／R1 | `222cd27a` |
| **9B.2** | 做深卡：假設檔契約、`check` 兩道機械核對、append-only 帳本、`add`／`show`／`list`、給 9C 的 view 函式、過期判定 | ✅ 2026-12-07 | 強／中模型 | Z2／**R2** | `f733f681`＋`e6153011`（R2 條件修正；窄範圍覆核 `GO`） |
| **9B.3** | 先用：四檔示範卡對照手工卡＋偵探 skill 加一小段「做深落帳時寫卡」→ 等兩檔做深 → **使用者讀六張卡** | ○（已做 2026-12-07：四檔示範卡、對照表、偵探 skill 第 7 步、等待 registry ＋1。**續工指標**：①使用者先讀四張卡（`AWAITING_HUMAN`）②之後兩次做深各出一張卡 ③六張讀過才進 9B.4〔強模型（互動）〕） | 強模型（互動） | Z2／R1＋人讀；契約補的「幾格相加」另走 **R2** | `522757c2`＋`aed21750`＋`d5d47873`（契約補一種寫法與 R2 條件修正；窄範圍覆核 `GO`）＋四檔示範卡（更新本列的那個 commit） |
| **9B.4** | 讀過六張卡之後：高峰旗門檻（使用者定）、`detective` 五張搜查令、`stock-story` 定版、同步 `.agents/skills/` | ○ | 強模型＋使用者 | Z2／R1 | — |
| **9B.5** | 結案：全套 pytest、`audit invariants`、retired grep 0/0/0、結案 R2、closeout（交接 9C）、ARCHITECTURE／OPERATIONS 補一節 | ○ | 最後接手者 | **R2** | — |

---

## 0. 不可越線（違反即 NO_GO）

1. **四個人工 gate 零放寬。** 三條線卡是 A3 研究判斷（可重算、append-only）：不入圖、不改 thesis、不下單、**不是「可開」的前提、不進候選狀態**。
2. **輸出鐵則（每條一個測試）：**
   - a. 輸出除了觀測到的現價，**沒有每股價位、沒有「值多少」的金額欄**——只有對現市值的比例區間與營業量（營收、淨利、淨利率）。
   - b. **三條線並排、不相除**：不得有單一「賠率」數字、上檔除以下檔、綜合分數。
   - c. 快篩表**列序固定用代號**，沒有可排序的總分或名次欄；artifact 帶 `this_is_not`。
   - d. **全部是區間**：任何一條線的輸出若上下限相等，必須來自輸入本身是單點事實，不得由程式取中點。
3. **倍數只能往保守調：** 一張卡一個 `normal.multiple` 區間；已結帳與天花板用它；安全墊的倍數上限 ≤ 區間下緣；任何情境自帶的倍數都不得高於常態區間。
   違反＝`check` 的 ERROR。
4. **假設與算術分家：** 研究 session 只填假設檔（事實附逐字出處、假設附理由）；假設檔**不得有任何價格、市值欄位**；所有加減乘除在 `alpha/three_lines.py`。
   改假設＝新版，必附一句改版理由，卡上印第幾版。
5. **缺席不補 0（INV-3，每個 filter 都能報 input／accepted／filtered／reasons）：** 每一格有值，或宣告 `alpha/absence.py` 既有封閉字彙的 `absence_kind`＋一句理由；
   假設檔的缺席另須寫 `searched`（查過哪份文件的哪一節）。「待查」「無」這類字串拒收。
6. **不靠名字過守門：** `scripts/retired_mechanism_grep.py` 全程 `0／0／0`，**不新增 keep-list 條目、不改 regex**。新程式、測試、skill、config 不得出現 §3 列的禁詞。
7. **`alpha/three_lines.py` 零 I/O**（`tests/test_layer_separation.py`）；I/O 只在 `alpha/providers/three_lines.py`；兩個模組都加進
   `tests/test_webapp_request_path.py` 的 `FORBIDDEN_RUNTIME_MODULES`（放行一個新的財務算式的同一個 change 補上「request path 碰不到它」）。
8. **新 config 進 `.gitignore` 白名單**（`tests/test_config_tracking.py`）；`git ls-files library/private` 恆為空；測試一律用 `tmp_path`，不讀寫真的私有帳本。
9. **對外請求不帶使用者信箱、姓名、專案名**（9B.3 補抓財報時；UA 用 `research-reader/1.0`）；券商原文不進 repo。

---

## 1. Step 規格

### Step 9B.1｜純函式計算核、設定檔、快篩

**改哪裡**
1. `config/three_lines.json`（新）：`schema_version`；`yardstick`＝`{low: 15, high: 25, basis: "user_anchor", as_of, review_by, note}`（note 寫明：單位換算用，不是估值判斷）；
   `cross_check_tolerance`（0.10）；`margin_history_min_years`（5）；`stale_after_days`（14；快篩表尾印「舊於 N 天的格」用，只印不擋）；
   `peak_margin_flag`＝`{status: "pending"}`。`.gitignore` 補白名單。
2. `alpha/three_lines.py`（新，零 I/O）。快篩部分 `screen_row(inputs, yardstick)`，輸入是 provider 組好的一個 dict，輸出每一格是 `{value, source, as_of, basis}` 或
   `{absence_kind, reason}`（比照 `alpha/three_questions.py::line`，兩者不同時出現）。欄位照 CONCEPTS 釘死：
   - 事實：現價與日期、距 52 週高點回撤、市值、淨現金占市值（機械口徑，標明未扣預收款與受限現金）、EV／明年共識營收、明年共識本益比（附會計年度標籤與分析師家數）。
   - 反推行（單一換算尺）：現價要求的淨利區間＝市值 ÷ 尺；**現價要求的淨利率**＝要求淨利 ÷ 明年共識營收；共識 EPS 為正時另印「現價要求的淨利是明年共識淨利的幾倍」。
   - **不輸出任何判定欄**（沒有「高於／低於」、沒有旗）。換算尺過了 `review_by` → artifact 多一行「換算尺過了重看日」。
3. `alpha/providers/three_lines.py`（新，I/O）：`screen_table(tickers=None)`。候選名單取候選板（可開＋已持有）；價格的報價單位與結算幣別一律問 registry
   （比照 `alpha/providers/market_normalization.py::normalized_market_cap`，但**停在結算幣別、不換 USD、不打外部**）；共識取 `consensus_estimates` 的 `+1y`
   （帶 `fiscal_period_end`、`analyst_count`、`currency`）；52 週高點取 `price_history`。**唯讀、零網路。**
4. `alpha/cli.py`：`python -m alpha three-lines screen [--format json]`。
5. `tests/test_three_lines.py`（新）：鐵則 2a–2d、缺值／零值／負值、幣別不一致、空殼共識列、換算尺過期提示、零 I/O 邊界。
   `tests/test_webapp_request_path.py`：`FORBIDDEN_RUNTIME_MODULES` 加 `alpha.three_lines`、`alpha.providers.three_lines`。

**怎麼驗**
- `pytest tests/test_three_lines.py tests/test_layer_separation.py tests/test_retired_mechanisms_stay_retired.py tests/test_config_tracking.py tests/test_webapp_request_path.py` 全綠。
- 真資料唯讀試跑 `three-lines screen`：STEP_RESULT 記**每一格的有值／各種缺席檔數**（只印、不設門檻），並逐檔列出幣別對不上的。

**L11-6 第④問（修法若錯，最先壞哪一筆）：** IQE.L（報價便士、財報英鎊）與財報幣別不同於交易幣別的檔——單位錯了市值會差 100 倍或差一個匯率。
落地前拿 IQE.L 與 SIVE.ST 兩列和手算對一次，並把這兩個形狀寫成測試。

**實測紀錄（2026-12-07，候選板 55 檔＝可開 53＋已持有 2；歷史數字、不更新——現值跑 `python -m alpha three-lines screen` 看表尾）**
- 每格「有值｜缺席」：現價 55；距 52 週高點 53｜資料不足 2（EROC 日線 177 天、SILEX.ST 211 天）；市值 55；淨現金占市值 54｜幣別對不上 1；
  EV／明年共識營收 47｜幣別對不上 2、上游缺 6；明年共識本益比 46｜幣別對不上 1、方法不適用 3（NVTS、SIVE.ST、USAR 的共識 EPS ≤ 0）、上游缺 5；
  現價要求的淨利 55；要求淨利率 47（缺席同 EV 那一格）；要求÷共識淨利 46（缺席同本益比那一格）。
- 幣別對不上的 2 檔：EFXT（美元報價與財報、共識營收是加幣）、VNP.TO（加幣報價、美元財報與共識）。
- 上游缺：5 檔沒有 `+1y` 的 EPS 列（300489.SZ、3163.TWO、3234.TWO、6234.TWO、8074.TWO）；6 檔的 `+1y` 營收是空殼列（前 5 檔＋8021.TW）。
- 共識很薄：EPS 家數 ≤ 2 的 23 檔、營收家數 ≤ 2 的 18 檔——所以表上每一列都印會計年度與家數。
- 借款口徑（同負債燈）：分得出租賃 45 檔、分不出而照總債 9 檔、幣別對不上沒算 1 檔。
- 手算對過三列：IQE.L（27.1 便士 → 0.271 英鎊、市值 3.61 億英鎊、本益比 9,033 倍與快照 `pe_forward` 相符）、SIVE.ST（共識 EPS −0.1 → 方法不適用；
  淨現金占市值 −2.3%）、COHR（市值 481.2 億美元，與手工卡同）。變異檢查改壞 11 處，測試 11 處全紅。

### Step 9B.2｜做深卡：假設檔、兩道機械核對、帳本、view（⚠ R2）

**改哪裡**
1. `alpha/three_lines.py` 加做深部分（仍零 I/O）：
   - **兩種輸入**：事實＝`{text, scale, currency, period_end, source:{doc, quote}}`（`text` 是文件上的原字，換算由程式做）；
     假設＝`{low, high, reason}`（可帶 `based_on` 指向用到的事實）；缺席＝`{absent:{kind, searched:[{doc, where}], reason}}`。
   - **假設檔的必填區塊**（缺任一塊＝ERROR；塊內允許誠實缺席）：
     ①`cash`（不受限現金、短期投資、受限現金、**客戶預收款／合約負債**、有息負債）；
     ②`ownership`（基本股數、可轉債／權證／選擇權／RSU 的稀釋股數、營運資產在非全資子公司時的歸屬比例、贖回條款）；
     ③`orders`（最大客戶與前三大占比、在手訂單可否取消——封閉字彙 `cancellable／non_cancellable／take_or_pay／prepaid／mixed／not_disclosed`）；
     ④`margin_history`（逐年營收與淨利，至少 `margin_history_min_years` 年，盡量含一個低谷）；
     ⑤`normal`（成熟常態倍數區間與常態淨利率區間，各附理由）；⑥`floor`（低谷情境）；⑦`ceiling`（一個以上的做滿情境，各寫「要什麼成立」與「哪一年」）；
     ⑧`supply_clock`（同層對手新產能落地日、本檔的驗證日，各帶出處與 `watch_id`）；⑨`track`（四類之一＋理由）。
   - **算式**（全部區間對區間；口徑印在卡上）：
     自有淨現金＝不受限現金＋短期投資−客戶預收款−有息負債（受限現金不算；有歸屬比例就乘上）；稀釋後市值＝現價 × 稀釋後股數；
     出價＝稀釋後市值 − max(自有淨現金, 0)；
     **已結帳**＝出價 ÷ 常態倍數 → 現價要求的淨利；分別用「共識淨利率」與「常態淨利率」換成要求的營收，再對共識營收、公司指引、做滿營收各算一個比例（雙口徑）；
     **安全墊**＝（低谷營收 × 低谷淨利率 × 低谷倍數 ＋ max(自有淨現金, 0)）÷ 稀釋後市值；
     **天花板**＝每個情境（做滿營收 × 淨利率 × 常態倍數 ＋ max(自有淨現金, 0)）÷ 稀釋後市值。
   - **警示旗**：供給時鐘撞車＝最早的對手落地日 ≤ 驗證日（任一邊缺席＝這面旗缺席，不是沒亮）；週期高峰利潤＝印逐年淨利率、排除最新一年的中位數、現值、
     倍數與差幾個百分點（中位數 ≤ 0 時倍數缺席並印「基期虧損」），`flag` 一律 `pending`（門檻 9B.4 才定）。
2. `alpha/providers/three_lines.py` 加：
   - `check_spec`：ERROR／WARN 兩級。**第一道**——每個事實的 `quote` 逐字在 `doc` 裡（沿用 `alpha/narrative/story_page.py::quote_found`），`text` 逐字在 `quote` 裡；
     **第二道**——現金、有息負債、股數和 Engine C 同期（`fundamental_history` 同 `period_end`，沒有就取最新快照並標明）對帳，相對差超過容忍＝WARN，
     必須在假設檔寫一句 `explain` 才能 `add`；另查幣別一致、資產負債表各項同一個期末、假設檔沒有價格欄位、倍數只能往保守調、缺席有 `searched`。
   - 帳本 `library/private/alpha/three_line_cards.jsonl`（append-only；壞行回報不吞）：`card_id`、`ticker`、`company_id`、`brief_id`（紀錄用）、`created_at`、
     `supersedes_id`、`revision`、`revision_reason`、`spec`、`check_summary`。**不存算好的結果。**
   - `card_view(ticker, today=None)`：讀現行卡＋Engine C 當天現價，回 `schema_version: "three_lines_card/1"` 的 dict（三條線、旗、每格的事實／假設標記、
     用的是哪一天的價、`revision`、過期狀態）；`render_text(view)` 給 CLI。**這個函式與 schema 就是交給 9C 的介面。**
   - 過期：Engine C 有比卡上 `balance_sheet_period_end` 更新的已申報期 → `stale: newer_filing`；Engine C 沒有該檔損益歷史時改用期別年齡
     （沿用 `alpha/three_questions.py::PERIOD_KINDS` 的 `max_age`）。
3. `alpha/cli.py`：`three-lines check <spec.json>`、`add <spec.json> [--reason]`、`show <T>`、`list`（每檔現行卡、第幾版、過期與否）。
4. `tests/test_three_lines_ledger.py`（新）＋擴 `tests/test_three_lines.py`：三塊陷阱缺欄拒收、兩道核對各自的紅與綠、倍數往上調拒收、價格欄位拒收、
   改版必附理由、壞行不吞、**用對照組四檔的假設當匿名夾具，安全墊與已結帳兩行重現手工卡的數字**（取到小數兩位）。

**怎麼驗**：上列測試＋`tests/test_retired_mechanisms_stay_retired.py`＋`tests/test_webapp_request_path.py` 全綠；R2 唯讀審查（範圍含 9B.1 的單位／幣別／期別）。

**L11-6 第④問：** 最先壞的是「千／百萬」與「期末日」——`scale` 填錯差一千倍但算式照跑。所以第二道對帳不可省；R2 要拿一筆故意填錯 `scale` 的假設檔確認被攔。

**實作紀錄（2026-12-07；和上面規格不同的地方與實測數字——歷史數字、不更新）**
- **必填區塊是十塊**：規格的九塊＋`guidance`（公司指引；已結帳那一行要對它算比例，沒有就宣告「查過、沒有」或「查不到」）。
- **一格四種寫法**：規格的三種＋「查過、沒有」（`none`）——算術上是 0（例：沒有受限現金），和「查不到」（`absent`，不是 0）分開。
  `none` 查的那份文件不在 `library/raw/`＝ERROR（這個 0 沒有人能複核）；`absent` 只印警告。
- **第一道比規格嚴三處**：①出處檔只收 `library/raw/` 的文字節錄，而且只對節錄裡的**原文行**——分類（`classify_ref` 的 `raw`）與
  「哪幾行是我們自己寫的」（`alpha.providers.fact_checks.file_lines`：檔頭標示行、`NOTE:` 段、改寫段）都沿用敘事逐句核對的那一份，不另造（L16）；
  ②數字要以完整的一個數、連同列名在原文裡找得到（`number_in_document`）——拿掉空白的全文比對擋不住「1,750,000 抄成 1,750」；③引文至少 8 個字。
  已知極限：節錄檔裡我們自己整理的表若不在 `NOTE:` 段，照樣被當原文（逐句核對同一個極限）。
- **第二道**：`explain` 只收真的對不上的項、至少 8 個字（對得上還寫＝預先豁免，ERROR）；沒有可比的數＝「沒核」，照實記進帳上的核對摘要，不是通過。
  股數：快照有股數時只認快照（財報封面的股數和假設檔同一份文件來的，對得上不算數）。
- **掛牌單位**（規格沒寫、自審時發現的縫）：財報與假設檔的股數是普通股，現價與共識 EPS 是掛牌單位的。比率取名冊 `ordinary_per_listed_unit`
  （現價那一天生效的那一段）；20-F／40-F 發行人沒登記＝`inputs_incompatible`，不當成 1。12-07 現況：名冊登記了比率的有 HIMX（1 ADS＝2 股；
  不換的話市值差一倍）、POET、ARBE（都是 1）；候選板上是 20-F／40-F 而沒登記的只有 EFXT——它的卡會宣告算不出來，要先在名冊補比率。
- **寫入身分是白名單**：`add` 只收沒有寫入身分或身分是 `interactive` 的行程。規格只寫「drain 不得寫卡」；daily 的身分是另一個字，黑名單會漏。
- **淨負債**：定案的口徑是 `max(自有淨現金, 0)`——淨負債不加進出價、也不從安全墊與天花板扣。口徑沒改（要改是使用者的決定，讀六張卡時一併看）；
  卡頭多一行提醒「對有負債的公司偏樂觀」。
- **過期**兩條規則都做（規格是擇一）：Engine C 有更新一期的財報數字＝`newer_filing`；否則看期別年齡＝`period_age`。另加**現價舊了**
  （`stale.price`：快照的價格日比今天舊超過 `stale_after_days`）——抓價的排程停了，卡不會自己知道。都只印、不擋。
- **`card_view` 三種 `status`**：`ok`／`no_card`／`unreadable`（帳上那一版不符合現行契約）。文字版是計算核的 `render_card(view)`（規格寫 `render_text`）。
- **測試檔**：`tests/test_three_lines_card.py`（計算核）、`tests/test_three_lines_ledger.py`（取數、兩道核對、帳、CLI）、
  `tests/fixtures_three_lines.py`（四份匿名假設檔）。
- **手工卡重現**（四檔 × 安全墊與已結帳，取到小數兩位）：兩處對不上、都照實留著沒有調——CASE.B 已結帳 3.02–3.69（手工 3.01–3.68：手工把出價
  15.95 捨成 15.9 再除）；CASE.C 安全墊上緣 0.47（手工 0.51：要 15.25 倍才到，高於常態區間下緣 14，違反「只能往保守調」）。
- **驗證**：三個測試檔 305 過；改壞 76 處、測試 76 處全紅；真資料乾跑（唯讀的 Engine C、名冊、等待 registry；出處檔與帳本放暫存資料夾）
  COHR／AEHR／POWL／AXTI 的現金、有息負債、股數和快照差 0.0–0.3%；IQE.L 27.1 便士 → 0.271 英鎊。真的帳本這一步沒有建（第一筆在 9B.3）。
- **`docs/OPERATIONS.md`「三條線賠率卡」一節與 sandbox impact review 提前到這一步寫**（規格排在 9B.5）：新的寫入入口在同一個 change 交代它碰得到什麼。

**R2 紀錄（2026-12-07；審的是 `f733f681`；Verdict `CONDITIONAL_GO`——四條條件在下一個 commit 修掉，再由窄範圍的新審查者只審那個 commit）**
- **F1（高）｜第二道有洞：短期投資與客戶預收款的 `scale` 錯一千倍，兩道核對都放行。** 現金那一項取「最接近的一對」，不受限現金自己對得上就過；
  客戶預收款 Engine C 根本沒有。審查者重現：短期投資多寫三個 0，零 finding、`add` 收下、安全墊約 416 倍。
  **修法**：①短期投資自己成一項，對快照的「現金含短期投資」；同期的現金及約當現金不配「現金＋短期投資」（現金少寫三個 0、短期投資剛好補上會湊成一對）。
  ②客戶預收款列進對帳表：金額沒得比，倍率要有旁證（引文自帶單位字，或和**對過帳的**金額同一份出處檔、同一個倍率），沒有就印「沒核」。
  ③三條不靠 Engine C 的倍率檢查：引文的單位字和 `scale` 對不上＝`E-SCALE`（契約）；同一份出處檔的金額倍率不一致、稀釋股數比基本股數多
  ＝`W-SCALE`（和對帳差異一樣，寫一句 `explain` 才收）。④看卡時計入的現金比稀釋後市值還大＝卡頭一行提醒（只印）。
  **留下的縫（照實記）**：從另一份出處檔引用、引文又沒有單位字的金額，沒有任何東西替它的倍率作保——印「沒核」、不擋寫入（卡頭也印）。
- **F2（中）｜`note` 沒有形狀：`{"target_price": 400}` 這種 object 寫得進帳。** **修法**：`note` 只收一句話（字串、600 字內）；整份假設檔每一層的欄名
  另外掃一次像不像價格（`price_keys`）。順著同一個洞自查出另外四個「欄名認得、內容沒人讀」的欄位，一併補上：不是指引的事實上的 `fiscal_label`、
  `cancellability` 在不該有的時候帶的 `searched`／`source`、年數夠的時候的 `short_reason`、`searched` 每一列多出來的欄位。
  **機械擋不住的**：自由文字裡寫價格（那是寫的人的紀律；卡不印 `note`）。
- **F3（低中）｜申報類別判不出來（`unknown`）時掛牌單位比率被當成 1**，沒登記的存託憑證只要寫一句 `explain` 就能照 1 算出差一倍的市值。
  **修法**：`unknown` 的 1 標成推定（`basis: "assumed"`）；只有假設檔的基本股數對得上快照的掛牌單位數才成立——對不上＝`E-UNIT` 拒收
  （寫 `explain` 沒有用，要名冊登記比率），沒有東西可以佐證＝警告；`show` 每次重核，站不住就宣告算不出來。
  12-07 候選板 55 檔：推定 38 檔（38 檔都有快照的股數可以佐證）、認得出申報類別 16 檔、20-F／40-F 沒登記 1 檔。
  沒照審查者建議的「`unknown` 一律不算」做：那會讓 38／55 檔的卡在名冊逐檔登記之前全部算不出來。
  **同形而沒動的**：認得出是 10-Q 申報人、掛的卻是存託憑證的少數公司，仍走「股數對不上 → 寫說明才收」；`alpha.three_questions.own_history`
  對 `unknown` 也是當成 1（不在這次審查範圍，沒改）。
- **F4（低）｜寫了說明才收的差異，卡上看不到。** **修法**：卡頭印寫卡時靠說明進帳的每一條差異（連同那句說明）與沒有第二個來源可核的項
  （`check_notes`，讀帳上的核對摘要；給 9C 用同一個函式）。
- **審查者另記、沒列條件的**：淨負債不從安全墊與天花板扣（定案口徑，見上「淨負債」）。
- **修正後的驗證**：三個測試檔 348 過（原 305）；另改壞 49 處、測試 49 處全紅；真資料乾跑（唯讀）COHR／POWL／AEHR／AXTI 換上 companyfacts 的
  現金各格：現金、有息負債、股數差 0.0%，短期投資對快照差 0.0–0.1%（快照的現金確實含短期投資），客戶預收款四檔都有同檔旁證；
  故意把 COHR 的短期投資多寫三個 0、AEHR 的客戶預收款少寫三個 0、AXTI 的 `note` 夾帶價格，三筆都被攔下。
- **窄範圍覆核（2026-12-07；乾淨 context、唯讀，只審 `e6153011` 對 `f733f681` 的 diff）：Verdict `GO`**——F1–F4 都修掉，審查者自己造的 648＋50 筆
  夾帶、23 種單位寫法、推定比率各分支都沒有繞過去的寫法。它沒有親自驗的：`retired_mechanism_grep`（在取出的資料夾裡跑不起來；執行者跑的是 0／0／0）
  與真資料乾跑。另記三條不擋的低嚴重度措辭，已在 Step 9B.3 的契約補充一併修：①「稀釋股數比基本股數多」的警告沒講明那一格是**增量**；
  ②申報類別判不出來又對不上時不能靠 `explain`（刻意收緊，照舊）；③假設檔宣告缺席的格子被列進「倍率只有引文一個依據」（它沒有倍率可言，已不列）。

### Step 9B.3｜先用：四檔示範卡＋兩檔做深，交給使用者讀

**做什麼**
1. 為 COHR／AEHR／POWL／AXTI 各寫一份假設檔（事實從 `library/` 既有節錄取；缺的照 `skills/source-trace` 補抓並存節錄），`check` → `add`。
   **假設先照對照組的填**（低谷情境、做滿情境、常態淨利率）；常態倍數區間用對照組「已結帳」那一把。
2. 寫一份對照表 `docs/reports/phase9b/demo-cards.md`：每檔三條線「手工卡｜引擎」並排，差異逐條歸因（倍數規則、出價口徑、稀釋、或一手財報對不上）。
   **對不上一手財報的地方照實寫，不改數字去遷就手工卡。**
3. 供給時鐘的兩個日期各登記一條 watch（已有同一事件的沿用原編號）。
4. `skills/detective/SKILL.md` 加**一小段**：做深落帳時多一步「填三條線假設檔 → `check` → `add`」；同步 `.agents/skills/`。（五張搜查令與故事頁的定版留到 9B.4。）
5. 之後兩次做深（研究 session 照 skill 做）各出一張卡。

**怎麼驗**：四檔 `three-lines show` 有輸出、`check` 無 ERROR；對照表每一條差異有歸因；等待 registry 多出的 watch 條數寫進 STEP_RESULT。
**停：** 帳本有六張卡後，把六張 `show` 的輸出交給使用者讀（`AWAITING_HUMAN`）。四檔先做完可以先給讀，不必等另外兩檔。

**L11-6 第④問：** 最先壞的是「卡片照著手工卡的結論長」——執行者為了對上手工卡去調假設。所以順序固定：先照一手財報填事實、照對照組填假設、算出來再比；
差異只准歸因、不准回頭調。

**實作紀錄（2026-12-07；和上面規格不同的地方與實測數字——歷史數字、不更新）**
- **契約補一種寫法：幾格相加（`{"sum": [事實, …]}`）——真的財報一填就撞到的縫。** AXTI 的有息負債在 10-Q 是三列（短期借款 6,680 萬＋一年內到期 570 萬＋
  長期借款 1,550 萬美元；XBRL 沒有合計列，內文的小結也是分兩句寫），稀釋增量在 EPS 附註是兩列（已讀的第二季 10-Q：選擇權 497 千股＋限制股
  1,750 千股；XBRL 沒有單列的增量）；9B.2 的契約一格只收一個「文件上的原字」，
  照原文引用就填不進去——剩下的路是把自己加出來的合計填進 `text`（引文裡找不到那個數）或只填其中一列（少算 18%）。
  **做法**：九格收 sum（`SUMMABLE`：現金那一塊五格、基本股數、稀釋股數、前三大占比、在手訂單）；每一格照單格事實的全部規則核（引文、倍率、單位字、
  幣別、期末日），不收巢狀、不收 none／absent、各格期末日要一樣、同一列不得抄兩次；有一格不成立＝合計沒有值。第二道拿合計當一個數去對 Engine C；
  倍率旁證逐格看；對上的合計只有在每一格同檔同倍率時才替同檔的其他金額作保。卡上印「（N 格相加）」。
  **留下的縫**：小計與它的組成一起列進來（重複計算）機械上擋不住——有息負債與現金靠第二道的總額，其餘各格靠寫的人。
  **命中 R2 trigger（單位）**：這一個 commit 單獨交窄範圍覆核，過了才用它寫真的卡。三個測試檔 357 過（原 348）；另改壞 31 處、測試 31 處全紅。
- **窄範圍覆核（2026-12-07；乾淨 context、唯讀，審 `522757c2` 對 `e6153011`）：Verdict `CONDITIONAL_GO`**——sum 這條寫法沒壞，一條條件：
  - **F1（中，成立）順手改的措辭把有數的格子一起靜音。** 我把「缺席的格子沒有倍率可言」寫成「沒有可比的組合就不說 scale 沒人把關」；
    短期投資是連同現金一起比的，現金宣告缺席時它沒有可比的組合，但它自己有數、倍率照樣沒人把關——警告的後半句與卡頭「倍率只有引文一個依據」
    那一行都把它漏掉。**修法**：對帳的每一項明講「這一格自己的數」（沒有＝宣告缺席或沒讀成），帳上那一列記 `has_number`；
    卡頭照它列，舊列沒記的當有數（寧可多印）。
  - **F2（低）同一列的認法只比「原字、出處檔、引文三樣完全一樣」**，引文多抄一個字就過。**修法**：同一份出處檔、同一個數、引文一樣或
    一段包住另一段（去空白、不分大小寫）＝同一列，訊息指出是哪兩格；同一句話裡的兩個數、另一份檔的同一句照收。
    仍擋不住的（小計與組成並列、同一個數從兩處各抄一次）寫進文件：四格有第二道的總額把關，另四格只靠人。
  - **F3（低）沒讀成的格子被說成「宣告缺席」**（原字不是數、sum 只有一格——那一格自己已有 ERROR）。**修法**：對帳那一行改說「沒有讀成」。
  - **F4（資訊）合計在容忍內時，其中一小格的倍率錯不另外印警告。** 設計如此；文件補一句「誤差上限就是容忍度」。
  - 審查者沒驗的：`retired_mechanism_grep` 沒親跑（只確認 `scripts/`、`config/` 沒動）、全套沒跑、三份文件沒逐字審、路徑別名造成的重複沒重現。
  修正後三個測試檔 360 過；另改壞 23 處、測試 23 處全紅。這個修正 commit 再交一位新的窄範圍審查者（不喚回原審查者）。
- **修正的窄範圍覆核（2026-12-07；新的乾淨 context 審查者、唯讀，審 `aed21750`＋`d5d47873` 對 `522757c2`）：Verdict `GO`**——F1–F4 都修掉；
  審查者自己造 16,200 筆變體，拿 `e6153011` 與修正後兩版逐筆比，結果全部相同（既有寫法的行為沒有被動到）；三個測試檔 360 過。
  覆核前的額度探針：7 天 88%（≥ 80% 只印不擋）、5 小時 19%。它另記三條不擋的低嚴重度殘留，**帶到 9B.5**：
  ①出處檔路徑的別名（`library/raw/./x.txt`、大小寫不同）繞得過「同一列」的認法——同一類問題也在「同檔同倍率」的分組上，是既有的；
  ②手改帳本把 `has_number` 寫成 `null` 會被當成沒有數；③「同一列」的錯擋只發生在兩列同額、而且一列的引文包住另一列時（訊息已寫怎麼過）。
- **四檔示範卡（2026-12-07）**：COHR `tl_06a030174ef2726d`、AEHR `tl_9a64ad1b8692efd8`、POWL `tl_993f86307245ef14`、AXTI `tl_9b820365e405b808`，都是第 1 版。
  `check` 四檔 ERROR 0、WARN 0；第一道核了 90 格引文（23＋24＋17＋26）；第二道現金、短期投資、借款、股數差 0.0–0.1%。
  新存五份節錄（四份 companyfacts 的資料列＋AXTI 的 EPS 附註頁）。**等待 registry ＋1**：供給時鐘七個日期裡六個沿用敘事已登記的編號，
  新登記 `ew_4212_2026-12-07`（POWL 自家 Houston 新廠房，2027-06-30 重問、2027-08-31 到期）。
  對照表 [`docs/reports/phase9b/demo-cards.md`](../reports/phase9b/demo-cards.md)：16 列（其中 1 列四捨五入後相同）每一列都有歸因；
  手工卡自己的算術對不上 4 處、和一手財報對不上或口徑不同 7 處，沒有回頭改假設檔。偵探 skill 的 C 段加第 7 步（做深落帳時寫卡；`.agents/skills/` 已同步）。
- **和規格不同的地方**：①事實不全是「從 `library/` 既有節錄取」——sec.gov 的申報文件頁本機 403，資產負債表各列改取 data.sec.gov 的 companyfacts
  （UA `research-reader/1.0`）存成節錄；②XBRL 節錄的引文是「標籤行 … 資料列」，第一道驗不到那一列屬於那個標籤（區塊對應靠產生節錄的腳本）；
  ③AXTI 的稀釋增量兩列是網頁讀取代理轉錄的單一附註頁，用加總對過；④對照組沒有寫的輸入（AXTI「超預期」的淨利率）由它的金額與倍數反推，
  理由欄標明是反推的。
- **讀卡之後要回頭看的（帶到 9B.4；細節在對照表 §4）**：常態淨利率照對照組填，COHR 與 AXTI 過去五個年度沒有一年做到過；格子的備註文字卡刻意不印
  （9B.2 R2 的 F2）——代價是 AEHR 單季集中度、AXTI 交割後持股、AXTI 長期投資三句只在 JSON，要不要印或改成有形狀的欄位讀完卡再定；集中度那一格該取全年還是最近一季沒有規定；歸屬比例乘在整筆淨現金上；
  高峰旗只看完整年度（AXTI 2026 看不到）；供給時鐘旗只比日期（AEHR 的對手是另一種機台）。AXTI 的私募交割後這張卡要改版。

### Step 9B.4｜讀過六張卡之後定版

**開頭先問使用者（不自行決定）：** 高峰旗要不要亮、門檻多少——附六張卡各自的「現值／中位數／倍數／差幾個百分點」一張表；選「維持只印數字」也是合法答案。
**改哪裡**：`config/three_lines.json` 的 `peak_margin_flag`；`skills/detective/SKILL.md`（五張搜查令：財報三陷阱一手核實、技術岔路與物理瓶頸、供給時鐘、
週期位置與逐年淨利率、反向證據與被取代路徑）；`skills/stock-story/SKILL.md`（**卡由程式放在首屏、故事不抄卡上的數**；岔路明朗度表照 CONCEPTS 三級燈，
每條附物理硬卡點數字與翻牌時間窗，「何時見分曉」與「會翻盤的反證」對到敘事已登記的 watch，不另開第三處；交稿前核數清單以 `check` 的兩道核對為主體，
不新增子代理）；`python scripts/sync_agent_skills.py`。
**怎麼驗**：`sync_agent_skills.py --check`、`tests/test_detective.py`、`tests/test_story_page.py`、`tests/test_webapp_ask_claude.py`、`tests/test_skill_decision_contract.py`、
`tests/test_retired_mechanisms_stay_retired.py` 全綠；既有契約句（`觸發詞：偵探`、`不改候選狀態`、不看價格）不得被刪。
**L11-6 第④問：** 偵探的子代理不看價格——假設檔沒有價格欄位（§0 第 4 條）就是為了保住這一條；改 skill 時若要子代理讀 `three-lines show` 的輸出，這條就破了。

### Step 9B.5｜結案

全套 `pytest`（背景跑、輸出寫檔、不包短 timeout）、`python -m audit invariants`、`python scripts/retired_mechanism_grep.py`（0／0／0）、結案 R2（§4）；
`docs/ARCHITECTURE.md` 與 `docs/OPERATIONS.md` 各補一節；寫 `docs/reports/2026-12-XX-phase9b-closeout.md`，其中「交接 9C」必含：
`card_view`／`screen_table` 的 schema、物化接點（每日用當天價重算）、首屏擺位（`SYSTEM_PLACES`）、接進 daily 時要做的 sandbox impact review、卡過期要不要進待做清單、
大買家健康度條仍是 9C 的範圍。更新 `plans/README.md` 與 ROADMAP。**結案後停，不開 9C。**

---

## 2. 驗收數的是哪一層

| 驗收 | 哪一層 |
|---|---|
| 純函式零 I/O、鐵則四條、兩道核對、request path 四種證明、retired grep 0／0／0、全套 pytest、invariants | 機制 |
| 快篩：每檔每格「有值或宣告缺席」＝全部（**有值率只印、不設門檻**） | 機制（缺席語意），不是 filter 通過數 |
| 示範卡登記的供給時鐘 watch 條數 | 等待 registry |
| 六張卡使用者讀過；對照表每條差異有歸因 | 人工 checkpoint（8A） |

**不當驗收的：** 「幾檔算得出 P/E」「幾檔沒亮旗」「POWL 有沒有亮」——前兩個是 filter 通過數，第三個是拿定門檻的案例回頭驗門檻。

## 3. 已知陷阱（2026-12-07 實測）

1. **禁詞**（`scripts/retired_mechanism_grep.py`；程式、測試、skill、config、`.agents/` 都算）：獨立的 `payoff`（後面接連字號、空白、引號都中；所以指令不叫那個名字）、
   `required_eps`、`market_implied_eps`、`implied_return`、`calibrat`（任何 calibrate／calibration）、`multi_year`、`multiple_horizon`、`目標倍數`、`要幾倍`、`倍率射程`、
   `隱含報酬`、`賭對了值`、`判斷錯了值`、`首選`、`籃子`、`basket`、`reassess`、`from .fundamentals`（H 組的 `from \.fundamental` 會中——provider 之間用絕對 import）。
   建議用字：三條線＝`floor`／`paid_for`／`ceiling`；反推＝`asked_net_income`／`asked_net_margin`；換算尺＝`yardstick`。
2. **Engine C 有什麼**（唯讀探針，55 檔＝53 可開＋2 已持有）：現價、股數、現金、負債、TTM 營收、明年營收共識 55/55；`pe_forward` 有值 50、為正 46；
   明年 EPS 共識有值 50、為正 47。**沒有淨利欄位**；`fundamental_history` 有營收列的 17 檔、有營業利益的 16 檔、年度營業利益率 ≥5 點的 7 檔。
   查證：對 `financial_snapshots`、`consensus_estimates`、`fundamental_history` 各數一次（`three-lines screen` 落地後它的缺席分布就是常駐的查證）。
   ⚠ 9B.1 實測更正：「明年營收共識 55/55」數的是**列數**，其中 6 檔是空殼列——可用的是 49（見 Step 9B.1 實測紀錄）。
3. **`pe_forward` 的「明年」是相對標籤**，公司一報完年報就換年度（`engine_c/estimates.py` 檔頭，COHR 一天跳 +62%）。快篩不用它，改用 `consensus_estimates`
   帶 `fiscal_period_end` 的列自己除。
4. **報價單位 ≠ 結算幣別 ≠ 財報幣別**：IQE.L 報便士；有的檔交易幣別和財報幣別不同。對不上又沒有本地匯率＝`inputs_incompatible`，不猜。
5. **共識空殼列**：`analyst_count = 0` 且估值 0.0 的列當缺值（`market_normalization.coverage_counts` 的同一條判準）；`+1y` 在換年度當天家數會驟降，家數照印。
6. **Engine C 的財報列可能停在舊期**（COHR 的營業利益 tag 停在 2024-06）：第二道對帳先比 `period_end`，期別不同就標明、不硬比。
7. **滾動窗的中位數會被高峰自己墊高**：高峰旗的基期用「卡上列出的全部年度、排除最新一年」，並把序列印出來給人看；不要改回固定 5 年滾動。
8. **Windows**：暫存 `.py` 不帶 BOM；改既有檔沿用原換行；子行程用 `sys.executable`；長測試背景跑、輸出寫檔；全套跑時不並行物化。
9. **快篩表與做深卡的輸出整張都由現價導出**（9B.1 實作時發現的縫）：做深蒐證中不跑 `three-lines screen`／`show`——`skills/detective` 的「蒐證中不開價格」照舊。
   順序是「假設檔寫完 → `check` → `add`，然後才看卡」；假設檔本身沒有價格欄位（§0 第 4 條），所以填的時候不需要、也不應該先看表。9B.3 寫進偵探那一小段。
10. **快照的 `pe_forward` 不等於「現價 ÷ `+1y` 共識 EPS」**（9B.1 實測，43 檔可比、6 檔差超過 2%：6278.T 28.0 對 11.5、6327.T 29.6 對 9.4、3110.T 8.4 對 14.6、
    5801.T 7.1 對 9.9、1802.TW 19.7 對 13.7、POWL 17.4 對 17.9）：快照隱含的 EPS 對不到任何一年的共識列，是 provider 另一個欄位。快篩用帶年度與家數的那一列；
    有人拿 Yahoo 頁面上的遠期本益比來對而對不上時，先看是不是這個，不要改回去讀 `pe_forward`。

## 4. 結案 R2 `WORK_REQUEST`

```text
WORK_REQUEST（R2 — Phase 9B 結案審查）
Target: docs/plans/2026-12-07-001-feat-phase9b-three-lines-card-plan.md 與 Phase 9B 全部 commits
Claimed acceptance:
  1. alpha/three_lines.py 零 I/O；鐵則 2a–2d 各有測試且非空跑（改壞實作測試會紅）
  2. 倍數只能往保守調、假設檔沒有價格欄位、改版必附理由——寫入端都擋得住
  3. 兩道機械核對：數字不在引文裡、scale 填錯一千倍、幣別或期末日不一致，各攔得到
  4. 快篩每格有值或宣告既有封閉字彙的缺席；沒有判定欄、沒有旗、列序固定
  5. 帳本 append-only、不存算好的結果；card_view 用當天價重算；過期判定看財報期
  6. 兩個模組在 request path 禁 import 清單；retired grep 0/0/0 且 keep-list 沒有為本 Phase 新增條目
  7. 示範卡對照表每條差異有歸因；供給時鐘 watch 已登記
  8. 全套 pytest、audit invariants 全綠
Do not trust: 上面宣稱皆為待驗證，不是事實
Task: 直接讀 repo 與 diff，自己跑可證偽的檢查，回 REVIEW（GO / CONDITIONAL_GO / NO_GO）
Boundaries: 嚴格唯讀——不改 code、不 commit、不寫任何帳本、不核准 pq2、不入圖、不動 thesis
```
