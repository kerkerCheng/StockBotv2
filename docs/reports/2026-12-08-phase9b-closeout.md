# Phase 9B 結案報告：三條線賠率卡引擎與跨模型防呆（2026-12-08）

- **Plan**：[`docs/plans/2026-12-07-001-feat-phase9b-three-lines-card-plan.md`](../plans/2026-12-07-001-feat-phase9b-three-lines-card-plan.md)
- **結案 R2**：（待審——審完把 Verdict 與條件寫在這一行）
- **範圍**：Step 9B.0–9B.5。**它不是什麼：** 不是 APP 畫面（卡接進個股頁、快篩與卡進每日物化都是 9C）；沒有亮燈的門檻、沒有目標價、沒有跨檔排序；
  四張示範卡的假設仍是對照組（2026-12-06 手工卡），不是查過的定版。

## 1. 交付了什麼（照 plan §2 的層別）

| 驗收 | 層別 | 結果 |
|---|---|---|
| 計算核零 I/O（連 import 鏈）、鐵則（倍數只能往保守調、假設檔沒有價格欄位、改版必附理由）、兩道機械核對、無人值守寫不進帳、request path 禁 import 三個模組 | 機制 | 三條線四個測試檔 399 過；每一步都另改壞實作、測試全紅（9B.1–9B.4 合計逾兩百處，逐步數字在 plan 各 Step 的實作紀錄） |
| 全套 pytest、`audit invariants`、`retired_mechanism_grep` | 機制 | 全套第 1 輪（2026-12-08）5,906 過、**3 紅**、4 跳過（22 分鐘）——3 紅全是 9A `36bf20ee` 留下的過期釘值（見 §4 第 8 條），L17 當下修兩個測試檔的斷言、修後那兩檔連同 `test_daily_task.py` 151 過；修後全套重跑：（跑完填）。`audit invariants` 15 項 PASS、FAIL 0、SKIPPED 0；`retired_mechanism_grep` 0／0／0 |
| 快篩：每檔每格有值或宣告缺席 | 機制（缺席語意），不是 filter 通過數 | 2026-12-08 真資料 33 檔 × 9 格＝297 格：有值 273、宣告缺席 24（`upstream_unavailable` 10、`inputs_incompatible` 7、`method_not_applicable` 6、`insufficient_evidence` 1）、兩者皆非 0。有值率只印、不設門檻 |
| 卡帳本 | 帳本（A3，append-only） | 現行 6 張：COHR、AEHR、POWL、AXTI 第 1 版（示範）、大量 3167.TW 第 1 版、富喬 1815.TWO 第 3 版（做深）。查證：`python -m alpha three-lines list` |
| 示範卡供給時鐘的等待 | 等待 registry | 七個日期裡六個沿用敘事已登記的編號，新登記 1 條（`ew_4212_2026-12-07`，POWL 自家新廠房） |
| 六張卡使用者讀過；對照表每條差異有歸因 | 人工 checkpoint | 對照表 [`phase9b/demo-cards.md`](phase9b/demo-cards.md) 16 列每列有歸因（手工卡自己的算術對不上 4 處、和一手財報對不上或口徑不同 7 處，沒有回頭調假設）；六張卡 2026-12-07／08 讀過 |

給人讀的卡（HTML 一面、手機寬截圖）在 [`phase9b/cards/`](phase9b/cards/README.md)。架構一節在 `docs/ARCHITECTURE.md` §6.16，怎麼跑在 `docs/OPERATIONS.md`「三條線賠率卡」。

## 2. 使用者在這個 Phase 定的事

- **十題作答（2026-12-07）**：plan §0.1——一把泛用換算尺（使用者錨、附重看日）、做深卡的帳與版本、兩面旗先只印數字、先用再磨（先出六張卡給他讀）等。
- **卡在個股頁的位置**：A4（整塊接在第 9 題後，12-07）→ **A5（拆進夢多大、對手、買方、夢醒四節，頁首一行連結，12-08「這樣ok 位子也ok 可以先訂一版」）**。
- **週期高峰利潤：不亮燈、三個數並排**（12-08：「可以 C吧 在高峰是事實 不過我們原本就是買那件事吧」）。
- **③④⑤（12-08：「找推薦 繼續吧」）**：兩把尺同一個數卡頭不印；分析師估標「分析師口徑」；「現價的意思」照舊是經驗、第二檔重複才升規則。
- 不是開發、但從這個 Phase 的讀後來的：富喬 1815.TWO 記「看了沒買：不要」（`lk_4054ce5edfa1149f`；研究照舊、隨時可回來）。

## 3. R2 與覆核

1. **Step 9B.2 R2**（審 `f733f681`）：`CONDITIONAL_GO`，F1 短期投資與客戶預收款的倍率錯一千倍兩道都放行、F2 `note` 沒有形狀、F3 申報類別判不出來時掛牌單位被當成 1、
   F4 寫了說明才收的差異卡上看不到 → `e6153011` 修掉 → 窄範圍新審查者 `GO`。
2. **Step 9B.3 契約補「幾格相加」**（審 `522757c2`）：`CONDITIONAL_GO`，F1 有數的格子被一起靜音等四條 → `aed21750`＋`d5d47873` 修掉 → 新的窄範圍審查者 `GO`
   （16,200 筆變體逐筆比對，既有寫法行為沒變）。
3. **Step 9B.5 結案 R2**：（待審）。

## 4. 誠實邊界：它回答不了的、留下的縫

1. **四張示範卡的常態淨利率照對照組填**，4／4 檔等於或高於自家 17–18 個年度的最高水位，「兩把尺」塌成一把。搜查令 4 已改填法（區間＋出處、拿得到的全部年度、
   和倍數同一個口徑），**但四張卡還沒照新填法改版**——研究項，各檔下次做深時改。
2. **兩檔做深卡的逐年淨利率列 8 年、6 年**，不是拿得到的全部年度；常態淨利率的理由欄都指得回自家歷史（2／2）。下一版照搜查令 4 補。
3. **歸屬比例乘在整筆淨現金上**（AXTI 母公司自己的現金也打了折，偏保守）：契約不分母公司與子公司的現金。只記（一檔）。
4. **9B.3 覆核另記的三條低嚴重度殘留**：①出處檔路徑的別名（`./`、大小寫）繞得過「同一列」與「同檔同倍率」的認法；②手改帳本把 `has_number` 寫成 `null` 會被當成沒有數；
   ③兩列同額、一列引文包住另一列時會錯擋（訊息已寫怎麼過）。都要刻意寫別名或手改帳才碰得到，只記。
5. **機械擋不住、靠寫的人的**：小計與它的組成一起列進「幾格相加」、同一個數從文件兩處各抄一次（現金、短期投資、有息負債、基本股數有第二道的總額把關，
   客戶預收款、在手訂單、稀釋股數、前三大占比沒有）；自由文字裡寫價格（卡不印 `note`）；日文財報的 `△`／`▲` 還不認得。
6. **同形沒動的**：`alpha.three_questions.own_history` 對申報類別判不出來的掛牌單位也是當成 1（9B.2 R2 F3 的同一類，不在這個 Phase 的範圍）。
7. **泛用換算尺是使用者錨**（本益比 15–25 倍，2026-12-07 定），2027-03-07 重看；快篩過了重看日會自己多印一行。
8. **9A 留下的三個紅測試，到這次全套才現形**：9A 的 `36bf20ee`（12-07）把 daily 物化的時限 45 → 30 分鐘、把成績單的計分表段退役（少一處
   `closingBarsNote(budget)` 呼叫），`tests/test_freshness_counters.py` 兩條與 `tests/test_closing_bars.py` 一條的釘值沒跟著改；9A 結案時沙箱跑不了全套
   （它的結案報告 §3 寫了要在本機補跑），所以從 12-07 起一直是紅的。三條都是釘值過期、不是行為壞掉，照改後的清單改斷言（L17 當下修）。
   9B 前四個 Step 的實作紀錄都只跑相關的測試檔、沒有跑全套的紀錄，所以這三個紅從 12-07 留到 9B 結案才被看到。

## 5. 交接 9C

1. **兩個 view 的 schema**：`alpha.providers.three_lines.card_view(ticker, today=…)` → `three_lines_card/1`，`status` 三種（`ok`／`no_card`／`unreadable`），
   頂層鍵 `ticker company_id card_id revision revision_reason supersedes_id brief_id track created_at author price lines flags traps basis inputs caveats stale
   check_summary ledger_errors this_is_not generated_on`；`screen_table(tickers, today=…)` → `three_lines_screen/1`（`rows[].cells` 每格有值或 `absence_kind`；
   `cell_order` 固定、沒有判定欄、沒有旗）。兩者都由現價導出。
2. **物化接點**：每日用當天價重算 `card_view`，再由 `alpha.three_lines_page` 組片段存進 artifact——artifact 是可重建的 projection，**帳仍不存價格與算好的線**；
   APP request path 不得 import 三個模組（`FORBIDDEN_RUNTIME_MODULES` 已列）。
3. **卡在故事頁的位置（修訂 A5，先訂一版）**：`card_blocks(view)` 回 `{q6, q7, q8, q12}`，接哪一節寫在 `CARD_BLOCK_PLACES`；APP 那邊接進 `webapp/static/app.js`
   的 `SYSTEM_PLACES`，拿掉第 9 題「已定價嗎」灰框（`priced` → `q9` 那一格的 `pricedInPlain`／`marketMultiples`／`rulerChart`），頁首一行連結跳到第一塊、不放數字；
   `CARD_CSS` 跟片段一起搬進 APP 的樣式。**位置由 9C 用 APP 真實頁面驗過才定版**；故事那一側的配合已寫進 `skills/stock-story` 頁面 v4 第 10、11 條。
4. **接進 daily 時做 sandbox impact review**（可執行面會變：物化多讀帳本與 Engine C）。
5. **卡過期要不要進待做清單 ⑤**（現在只在卡頭印「可能過期」）。
6. **缺口句改成有鍵的字串**：HTML 的缺口短標題現在取引擎字串「：」的前半句；文字卡（給模型）與 HTML（給人）兩面並存照舊，要不要改預設一起定。
7. **大買家健康度條**仍是 9C 的範圍。
8. **9A 帶來的**：`webapp/materialize.py::_close_series()` 改讀 Engine C `daily_bars`、`--tracked` 不為無敘事大買家錨點產頁（NB-2）、NB-1 殘留文案。
