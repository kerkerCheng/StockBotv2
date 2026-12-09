---
date: 2026-12-09
topic: phase9c-app-declutter
status: active
derived_from: docs/ROADMAP.md（Phase 9C，A6 修訂）、docs/reports/2026-12-08-phase9b-closeout.md §5、docs/reports/2026-12-07-phase9a-closeout.md §4、docs/brainstorms/2026-12-07-sns-radar-decompose-loop.md、使用者 2026-12-08／09 作答
---

# Phase 9C：APP 去蕪存菁大改版（給執行模型的完整 plan）

> **執行者：便宜模型即可，全程走 `skills/development-flow/SKILL.md`（Z1 以上預設 R1）。**
> **開工前必讀（順序）：** `AGENTS.md` 全文（特別是「APP：LLM changes cognition; APP reads cognition」一節）→ `docs/ROADMAP.md` Phase 9C 列
> → `docs/reports/2026-12-08-phase9b-closeout.md` §5（9B 交接清單）→ 本 plan → `docs/ARCHITECTURE.md` §6.12（個股頁）與 §6.16（三條線賠率卡）。
> **每個 Step 交回 `HUMAN SUMMARY` ＋ 八欄；Acceptance status 每個數字註明數的是哪一層，不得出現「幾檔通過某個 filter」型驗收（G10）。**
>
> **一句話目標：** 使用者打開 APP 的四種頁（首頁、做深的個股頁、沒做深的個股頁、每日頁），第一個畫面就看到他要的東西——
> 走勢與現價、這檔在賭什麼、今天變了什麼——其餘重複的系統框拿掉，不是收起來。

---

## 0.1 定案紀錄（使用者 2026-12-08、12-09 作答）

2026-12-08 晚使用者看著首頁截圖說：「順便提一下現在的APP首頁，被故事頁塞滿了／然後點進去最上面，還是有個大橫屏現在的走勢吧，
看要candle或是啥的都可以，基本的圖要有，不然現在連價格都沒有也太少了」。書架洗版當晚當下修（`9291e9d6`）；走勢圖他定「照推薦放進 9C」
（先做收盤價線圖，K 線另議）。2026-12-09 八題他答「**都照你推薦**」。

| # | 判斷點 | 定案 |
|---|---|---|
| 0 | 個股頁頂端走勢圖 | **進 9C**：每一檔個股頁最上面一張整寬收盤價線圖＋現價與當日漲跌，可切三個月／一年／三年。K 線不做（本機日線只有收盤價，見 §3 第 2 條） |
| 1 | 做深頁（有故事頁）留哪些系統框 | **A**：留七樣——頂端走勢圖＋現價、狀態與燈一行、同一個賭注還有誰一行、三條線卡四塊、四盞燈、在等什麼（確認與反證的到期）、和系統對不上的。**拿掉**：需求錨（搬首頁）、營收條、示意圖、財報隔天反應、舊的「已定價嗎」尺 |
| 2 | 沒做深的頁 | **A**：極簡一頁——走勢圖＋現價、短故事（押什麼／翻倍要什麼／認錯看什麼）、快篩九格、狀態與四盞燈各一行、在等什麼。十個收合區塊全拿掉 |
| 3 | 首頁的候選清單 | **A**：一檔一行（名字｜距 52 週高點｜明年共識本益比｜現價要求的淨利率），點開看其餘快篩格與一句賭注；照代號排，**不提供排序** |
| 4 | 三條線卡過期要不要進待做清單 | **A**：進，只加一格，只算已持有與可開的 |
| 5 | 9B 結案審查者留下的兩個假設檔提案 | **A**：只做第一個——低谷／做滿的營收假設若在最新一年營收的 0.1–20 倍以外，要寫一句說明才收。第二個（掃卡面文字裡的價格字眼）不做 |
| 6 | 沒有敘事的大買家（NVDA、微軟等）個股頁 | **A**：不再產頁，由首頁健康度條代表；已持有、有敘事或有故事頁的照樣有頁 |
| 7 | 使用者讀真實頁面的時間點 | **A**：兩次——個股頁（做深＋沒做深）做完讀一次，首頁＋每日頁做完讀一次；**兩次都讀過才拆舊程式** |
| 8 | 執行期間命中的 R2 | **開**（常規 opt-in，同 9A、9B） |

**同日補記三條（使用者讀完 plan 摘要後）：**
- **讀圖判讀在畫面上不印字母。** 使用者看到那一行的「B：量的賭注」問：「這個B是我們說的B軌嗎？ 但好像定義不太一樣」——不是同一件事：
  讀圖的 A／B 講的是**那一層**（A 護城河賭注、B 量的賭注，2026-09 定），A 軌／B 軌講的是**這檔股票**（12-06 定）；兩條軸會交叉
  （SIVE 是 A 軌、押的層讀成 B）。9C 之後三條線卡的軌別和讀圖那一行在同一頁相鄰兩節，撞字會更明顯。建議「讀圖那邊拿掉字母，只印量的賭注／護城河賭注；
  A 軌／B 軌保留」，使用者：「可以」。做法在 Step 9C.3 第 6 點。
- **第 7 題的「讀圖」那一行先留著。** 它現在長這樣：「讀圖：押的 High-power CW DFB laser（層）讀成「B：量的賭注」」——一行，層名連到圖頁那一層
  （`rideReadingLine`）。第 1 題列「留七樣／拿掉五樣」時漏列了它，使用者沒有被問到；他 12-09 問「原本長怎樣 為何會不見」。
  **沒問過的不拿掉**：照舊留在第 7 題，使用者讀①時看著真實頁面再定。
- **Discord 那一則最後再整體修一次**（使用者 12-09：「DC訊息可能最後再來refine一次」）：不另開停點——併進使用者讀②，那一次連當天 Discord 那一則一起看，
  要修的在 Step 9C.5 一次收齊修完。

**沒有拿去問、照既有規則直接定的（同一則訊息列給使用者看過）：**
① 走勢圖讀本機日線，每日物化不再逐檔連外抓價；② 健康度條用現有四條需求錨序列，只印數、不亮燈；③ 每日頁的可開只印檔數與今天的變動，
新增「今天的事碰到圖上哪一層」；④「未開層線索」靠停放時多寫一個登記過的欄位，不靠比對文字；⑤ 前端沒在用的 API 路由退役（實查是 5 條，見 §0.4）。

## 0.2 這次改版是什麼、不是什麼

**現況（2026-12-08 手機寬 390px 實量；歷史數字，執行者在 Step 9C.1 開頭重量一次當基準）**

| 頁 | 長度 | 問題 |
|---|---|---|
| 首頁 | 6,484px（約 7.7 個畫面） | 可開 31 檔的卡片占約 3,065px、缺 X 9 檔約 955px、故事頁書架 1,025px |
| 做深的個股頁（COHR） | 22,485px（約 26.6 個畫面，16,858 字） | 第一張股價圖在約 10,897px 才出現；多數節後面各跟一個系統灰框（ROADMAP 原列記 10 個） |
| 沒做深的個股頁（AXTI） | 7,053px（約 8.4 個畫面） | 十個收合區塊 |
| 每日頁 | 4,971px（約 5.9 個畫面） | 短版 107 行裡第 30–62 行是 31 檔可開逐檔列 |

**是什麼：** 版面與資料擺放的整理——同一件事只在一個地方出現；每天都一樣的住首頁與個股頁，今天變了的住每日頁。

**不是什麼：**
- **不是新的判讀。** 不新增任何分數、排序、燈號、首選；快篩與三條線卡的算法是 9B 定的，這裡只接進畫面。
- **走勢圖是脈絡，不是訊號**（AGENTS「量測、訊號、脈絡三分」）：只畫收盤價線與區間高低，不畫均線、RSI、買賣區，不標「便宜／貴」。
- **健康度條不是健康分數：** 只印四條序列各自的最新一季、年增、可知日與缺哪一家；不亮燈、不合成一個數、不給動作。
- **不做 9D 的事：** 缺層線索自動鑄號、主張對帳本、死碼大掃除（`legacy_axes` 等）、三個 skill 瘦身都留給 9D。

**新詞（Step 9C.4 落地時照這一段寫進 `CONCEPTS.md`）——大買家健康度條：** 首頁最上面一條，印現行題材的需求錨序列
（`config/demand_anchor_series.json`：雲端四大現金資本支出合計、NVIDIA 營收、Oracle 資本支出、CoreWeave 資本支出）各自最新一季的值、年增、
可知日與缺哪一家。它回答「需求那一頭還在不在長」，全 APP 只有這一份（個股頁不再各帶一份）。只印不判。

## 0.4 ROADMAP 修訂 A6（五欄；使用者 2026-12-08／09 作答，本 plan 入庫的同一個 commit 改 ROADMAP 9C 列）

| 欄 | 內容 |
|---|---|
| **原 roadmap** | 9C 列四項：①首頁健康度條＋升級書架＋全候選快篩表；②個股頁＝故事頁、卡拆四塊、移除 10 個重複系統灰框、`bet_share`、`event_reaction`、`rulerChart`、`page_fill`、「7 條無用獨立 API 路由」與過期文案；③沒做深頁改極簡快篩＋淺寫頁首；④每日頁移除「45 檔可開平列」、承接「今日大事碰到哪一層」與「未開層線索」。驗收：request path 四種證明、手機 390px 自檢全 0、體積下降、每日頁新區塊唯讀、R2 GO |
| **新觀察** | ①使用者 12-08 看首頁與個股頁：「點進去最上面，還是有個大橫屏現在的走勢吧…不然現在連價格都沒有也太少了」——COHR 頁第一張股價圖在第 13 個畫面。②12-08 實量四種頁的長度（§0.2）。③前端實際呼叫的 API 只有 9 條（`grep -o '\${API}/[a-z-]*' webapp/static/app.js`），沒被前端呼叫的是 **5 條**（`structure-table`、`graph-walk`、`positions`、`structure-readings`、`candidates`），不是 7 條。④每日頁那一長串可開逐檔列，來自 Discord 短版 ③ 的「可開待你選」（`crons/daily_brief.py::open_choice_block`）——APP 與 Discord 是同一份字，12-08 是 31 檔。⑤`sqlite3` 在 request path 禁用清單（`tests/test_webapp_request_path.py::FORBIDDEN_RUNTIME_MODULES`），走勢圖的資料只能在物化時放進 artifact；本機日線表 `price_history` 只有收盤價，沒有開高低。⑥停放的線索沒有「缺哪一層」的結構化欄位（12-08：停放 2,553 筆，文字提到缺層或待 decompose 的 91 筆）。⑦9B 結案時三條線卡「可能過期」只印在卡頭；結案審查者留下兩個假設檔提案（9B closeout §4 第 5、9 條） |
| **proposed change** | 9C 列改寫成 §0.1 的定案：加一項「每一檔個股頁頂端整寬走勢圖＋現價」；做深頁留七樣、其餘拿掉；沒做深頁極簡；首頁候選一檔一行、不提供排序；健康度條只印數；每日頁可開只印檔數與今天的變動（APP 首頁先印得出「還沒選」才准拿掉）；卡過期進待做清單一格；假設檔加營收倍率把關；沒有敘事的大買家不產頁；物化改讀本機日線；「7 條」更正為 5 條。驗收加兩條：每日物化秒數（目標 180 秒內，只印）、使用者讀過兩次 |
| **why** | 不改的話：使用者 12-08 點名要的走勢圖與現價沒有落點；執行者會照「7 條」去找不存在的兩條路由；每日頁拿掉可開清單時，Discord 那一則跟著變、而 APP 還沒有地方讀得到「哪幾檔還沒選」（AGENTS：APP 先讀得到，Daily 才能不印） |
| **impact** | 9C 多一個價格資料底座（順便完成 9A 交接的「物化不逐檔連外」）；會動到排程會跑的東西（每日物化的輸入、Discord 短版 ③、待做清單多一格、停放多一個登記欄位），各 Step 在同一個 change 做 sandbox impact review；不動 `AGENTS.md` 任何判準句；9D 的範圍不變 |

## 0.5 核准狀態、續工方式、進度表

- **本 plan 已核准**（§0.1）。Z2 的 Step 不再停等核准；`AGENTS.md`「常規推進授權」照用——Verdict `GO` 且無待使用者決定事項就接下一個 Step。
- **會停下來的地方只有三個：** ①Step 9C.3 結尾（使用者讀個股頁：做深一頁、沒做深一頁）；②Step 9C.5 結尾（使用者讀首頁與每日頁）；③六條停止條件。
  交給使用者讀之前，執行者先自己用手機寬看過整頁（§3 第 6 條的做法）、修到自己從頭讀得順；判斷不了版面好壞就停下交回，不硬交。
- **執行期間六條 trigger 命中的 R2：常規 opt-in（開）。** 已知命中：**9C.2**（財務數字的單位與日期——每日用當天價重算卡與快篩、價格來源換成本機日線；
  假設檔寫入契約多一條規則；一併審 9C.1 的同一類處理）與 **9C.7**（結案）。開 R2 前先跑 `python -m crons.llm_quota` 印週額度（不擋，只印）；
  R2 進行中不寫主樹；條件修正後的覆核開新的窄範圍審查者，只審修正的那個 commit。
- **每個 Step 一個 commit，訊息第一行寫 Step 編號；GO 就 push**（push 前 `git ls-files library/private` 必為空）。進度表由執行者在該 Step 的 commit 把 `○` 改 `✅`。
- **同一 working tree 只讓一個 writer：** 開工 `& '.venv\Scripts\python.exe' scripts\writer_guard.py check --minutes <N>` → `acquire --minutes <N> --purpose "Phase 9C Step <編號>"`，
  收工（含中斷交棒）必跑 `release`。台北 **05:15–07:05** 是 daily 避讓窗；daily 收工後排程 drain 會自己起來、持鎖可到數小時
  （2026-12-09 實例：06:15 取鎖、到期 11:30）——`check` 不過就等，不搶鎖、不在主樹寫。
- **改了 `webapp/` 或重新物化之後：** 重啟 8790 的 serve（`Start-Process` 隱藏視窗、`-X utf8`），驗 `/api/v1/health` 的 `code.stale=false`。不碰 8791。
- **本 Phase 會動排程會跑的東西**（每日物化的輸入、短版 ③、待做清單、停放欄位）：每一處都在同一個 change 寫 sandbox impact review
  （`docs/OPERATIONS.md` 既有的五步寫法），不新增任何 broad permission。

**續工指令：** `/phase-run docs/plans/2026-12-09-001-feat-phase9c-app-declutter-plan.md`
（不能用 skill 時：「讀這份 plan，依 §0.5 進度表與 `git log --oneline -20` 從第一個未 ✅ 的 Step 接續，走 `skills/development-flow/SKILL.md`，每步 commit＋push 並更新進度表，收工放鎖。」）

| Step | 內容 | 狀態 | 執行者 | Zoom／Review | commit |
|---|---|---|---|---|---|
| **9C.0** | 文件對齊：本 plan 入庫、ROADMAP A6、`plans/README.md` | ✅ 2026-12-09 | 寫 plan 的 session | Z2／R1 | 本 plan 入庫的那個 commit |
| **9C.1** | 價格底座：物化改讀本機日線、頂端走勢圖的資料、沒有敘事的大買家不產頁、量基準 | ✅ 2026-12-09 | 便宜模型 | Z2／R1（單位與日期併入 9C.2 的 R2） | 本列更新的那個 commit |
| **9C.2** | 三條線卡與快篩進每日物化；假設檔營收倍率把關；卡過期進待做清單一格 | ✅ 2026-12-09（R2 `CONDITIONAL_GO` → 條件修正 → 窄範圍覆核 `GO`） | 便宜模型 | Z2／**R2** | `1da02f39`＋`bdb0ae44`（R2 條件修正）＋本列更新的那個 commit |
| **9C.3** | 個股頁改版（做深留七樣、沒做深極簡、頂端走勢圖）→ **使用者讀①** | ◐ 2026-12-09 實作完成 `033a1543`；讀① 五條推薦照改（修訂 A8，同一骨架）、等使用者再讀一次 | 便宜模型＋使用者讀 | Z2／R1＋人讀 | 本列更新的那個 commit |
| **9C.3b** | 舊尺全拆（修訂 A9）：已定價嗎只剩三條線卡、可開那一條前提改看卡、敘事還在用舊尺的計數、故事頁兩條新檢查、頂端舊狀態燈、#206 亞股收盤 | ✅ 2026-12-09（可開 56→55：AEHR 敘事答量不到而卡算得出來、落前提失效；故事頁 9 份照 E7／E8 各換一版；10 條變異全紅；短版 ③ 沒卡的 51 行收成標題一個計數；#206 真驗收等 12-10 清晨排程） | 互動 session | Z2／R1 | 本列更新的那個 commit |
| **9C.4** | 首頁改版：健康度條、候選一檔一行、書架短標、「還沒選」 | ○ | 便宜模型 | Z2／R1 | |
| **9C.5** | 每日頁改版：短版 ③ 改寫、碰到哪一層、未開層線索 → **使用者讀②** | ○ | 便宜模型＋使用者讀 | Z2／R1＋人讀 | |
| **9C.6** | 拆舊（兩次都讀過之後）：artifact 的鍵、前端死函式、5 條路由、過期文案；量體積與秒數 | ○ | 便宜模型 | Z2／R1 | |
| **9C.7** | 結案：全套 pytest、`audit invariants`、retired grep 0／0／0、手機自檢、結案 R2、closeout、ARCHITECTURE／OPERATIONS | ○ | 便宜模型 | **R2** | |

---

## 0. 不可越線（違反即 NO_GO）

1. **四個人工 gate 零放寬；APP 沒有任何寫入端點。** request path 不跑 LLM、不連外、不讀任何帳本與資料庫、不因 cache miss 重建；
   `tests/test_webapp_request_path.py` 的四種證明全程綠；`FORBIDDEN_RUNTIME_MODULES`（含三條線三個模組與 `sqlite3`）不得縮。
2. **不長回排序、分數、首選。** 首頁每一組的列序固定用代號，沒有可點的排序欄、沒有總分或名次欄；健康度條不亮燈、不合成分數；
   走勢圖不畫任何技術指標。快篩表照 9B 的 `cell_order`，不加判定欄、不加旗。
3. **價格是脈絡：** 不進 artifact 的新鮮度身分（`freshness_identity`）、不進候選狀態、不觸發任何等待、不參與任何比較。
4. **帳不存價格與算好的線**（9B 的規矩）：卡與快篩每天用當天價重算後放進 artifact；artifact 是可重建的 projection，刪掉重跑就會回來。
5. **先讀得到，才能不印**（AGENTS「APP 先讀得到，Daily 才能不印」）：短版 ③ 的可開逐檔列，要等 APP 首頁印得出每一檔「這一版還沒選」之後才准改成只印檔數——
   同一個 commit 或更後，不得更早。
6. **拆舊在兩次使用者讀過之後**（§0.1 第 7 題）：9C.3–9C.5 只換畫面、只加新資料；artifact 的舊鍵、API 路由、產生端程式到 9C.6 才刪。
   每刪一個鍵或一條路由之前，先 grep 讀它的人（`webapp/`、`crons/`、`engine_b/`、`alpha/`、`briefing/`、`scripts/`、`skills/`、`tests/`）；還有 APP 以外的讀者就不刪、寫進 closeout。
7. **缺席不補 0、三件事不同形（L12 一個表示不承載兩種語意、INV-3 不靜默丟）：**「沒有產頁」（大買家）、「讀不到」（artifact 壞了）、「沒有」（真的沒有這個數）各有各的字；
   沒有卡印「還沒有三條線卡」，不印空框。
8. **未開層線索只列、不鑄號、不替使用者挑題。** `decompose` 選哪個系統由使用者決定（AGENTS：永不列入常規授權）；9D 才做自動提案的閉環。
9. **不改故事頁的字與帳。** 故事片段照舊由研究 session 寫；這次只改片段周圍的系統框與它們放在哪一節。
10. **不靠名字過守門：** `scripts/retired_mechanism_grep.py` 全程 `0／0／0`，不新增 keep-list、不改 regex。禁詞見 9B plan §3 第 1 條（新程式、測試、skill、config 都算）。
11. **排程可執行面的改動同一個 change 做 sandbox impact review**；不得用更寬的權限蓋過整合缺口。無人值守的 drain 仍不得寫卡。
12. **新 config 進 `.gitignore` 白名單**（`tests/test_config_tracking.py`）；`git ls-files library/private` 恆為空；測試一律用 `tmp_path`；
    對外請求不帶使用者信箱、姓名、專案名；公開 repo 不寫自然人姓名。

---

## 1. Step 規格

### Step 9C.1｜價格底座：本機日線、頂端走勢圖的資料、大買家不產頁

**改哪裡**
1. **先量基準（只讀）：** 四種頁在 390px 的長度（首頁、COHR、AXTI、每日頁；量法見 §3 第 6 條）、`library/private/app/analyst_view/*.json` 的檔數與總位元組、
   artifact 各頂層鍵的體積、最近一次真排程 `13_materialize` 的秒數（daily 執行紀錄）。寫進本 Step 的實作紀錄，9C.6 用同一個量法再量一次。
2. `alpha/providers/close_series.py`：加一個讀本機日線的函式（讀 Engine C 的 `price_history`：`ticker, bar_date, close_raw, close_adjusted, quote_unit, settlement_currency`；
   欄位定義在 `engine_c/schema.sql`），回傳形狀與 `fetch_close_series` 相容，並另帶每一檔「最後一根的日期」。唯讀、零網路。
3. `webapp/materialize.py::_close_series`：**先讀本機**；本機一列都沒有的檔才退回原本的連外抓取（`fetch_close_series`），並逐檔記下來源。
   物化結果印一行「價格來源：本機 N 檔／連外 M 檔／都沒有 K 檔（列名）」（INV-3）。
4. artifact 多一格頂端走勢圖的資料（鍵名執行者定，下稱「頂端價格格」）：最多三年的日收盤、用兩條等長陣列存（日期、收盤）以省體積；
   物化時算好三個區間（三個月／一年／三年）各自的起日、區間高點與低點（值與日期）、以及**現價**（最後一根的 `close_raw`、日期、報價單位）
   與**當日漲跌**（最後兩根 `close_adjusted` 的比）。前端只切陣列畫線、照印算好的數，不另算。資料不足一個區間就宣告那個區間缺席（不畫半條當整條）。
5. **沒有敘事的大買家不產頁（第 6 題）：** `python -m webapp materialize` 的 `--tracked`／`--active-pages` 目標集合，排除 `config/alpha_screen.json` 的
   `excluded_mega_anchors` 裡「沒有現行敘事、沒有持有、沒有故事頁」的檔；`--prune-inactive` 照舊列出被清掉的快取。被排除的名單寫進 `.meta.json`
   （`write_vocabularies`），讓 API 與前端分得出「沒有產頁」與「讀不到」。
6. 測試：`tests/test_webapp_materialize.py`（本機優先、退回連外、來源計數、頂端價格格的形狀與缺席）、`tests/test_webapp_universe.py`（大買家排除與三種例外）、
   request path 測試照綠。價格相關一律注入假序列，不連網。

**怎麼驗**
- 上面三個測試檔＋`tests/test_webapp_request_path.py`＋`tests/test_layer_separation.py` 全綠。
- 真資料：`python -m webapp materialize COHR AXTI 3167.TW IQE.L`（四種形狀：美股、沒做深、台股、報價單位是便士）→ 逐檔核對頂端價格格的現價、日期、單位。
- 背景跑一次每日那條物化命令（`crons/daily_task.py` 的 `13_materialize` 參數），記秒數與價格來源計數；**跑的時候不跑全套 pytest**。

**L11-6 第④問（修法若錯，最先壞哪一筆）：** ①`price_history` 每檔最後一根的日期不一（12-08 實查：118 檔到 12-07、114 檔到 12-04、1 檔到 11-04）——
先查清楚那 114 檔為什麼停在 12-04（市場別、還是增量沒跑到），圖上一律印最後一根的日期，落後的檔看得出來；②IQE.L（報價便士）——現價的單位照 registry，
不得印成英鎊；③台股減資與面額變更，資料源的還原收盤不還原（已知，`docs/reports/phase7/replay-h17-results.md` 的覆核）——三年線可能有斷崖，圖下註記「還原口徑照資料源」，不自己修。

**實作紀錄（2026-12-09；和上面規格不同的地方與實測數字——歷史數字、不更新）**
- **基準（9C.6 用同一個量法再量）：** 量法＝無頭 Edge 偵錯埠 9333＋私有區 `library/private/alpha/three_lines/tools/measure.mjs`（手機寬 390、每頁之間先回 `about:blank` 逼整頁重載——只差 hash 的網址不會觸發 load）與 `artifact_sizes.py`。
  頁長（390px，未展開／`&open=1`）：首頁 8,882／23,688px（12-08 量 6,484px——可開那一組從 31 檔變 56 檔）；COHR 19,989／30,824px（12,187／24,434 字）；AXTI 6,668／23,074px（第一次量 5,773px、字數相同，差在圖片載入時機——以穩定的 6,668 為準）；每日頁 4,280px。四頁自檢三個數全 0。
  artifact：138 檔、39,074,161 位元組（`view` 21.1 MB、`demand_anchor` 2.29 MB、`price_series` 1.40 MB、`overview` 1.19 MB、`page_fill` 0.99 MB、`story_page` 0.63 MB、`diagrams` 0.61 MB、`path_layers` 0.48 MB、`capture` 0.32 MB、`revenue_mix` 0.16 MB、`event_reaction` 0.07 MB、`bet_share` 0.05 MB、`price_context` 0.04 MB）。
  `13_materialize` 真排程：12-07 962.1 秒、12-08 389.9 秒、12-09 395.5 秒。
- **L11-6①查清楚了：** 落後的是**市場**，不是增量沒跑到——12-09 實查 114 檔停在 12-07、118 檔在 12-08，落後的全是亞股（台、上櫃、深、日、滬、韓、印、港），歐美全部到 12-08；`02b_history_incremental` 每天 05:35 左右 233 檔全寫入，同一支抓取中午重抓就有 12-08。原因（清晨 Yahoo 還沒給、或給了空值列被跳過）這次查不到，記 failure log #206（只記；使用者讀①看到台股收盤日時再定）。順帶發現：互動 session 在亞股盤中跑 `history_backfill` 會把盤中那一根寫進表，隔天 daily 才覆寫（同一條）。
- **和規格不同的地方：** ①頂端價格格的鍵名定為 `price_top`；三個區間＝往回 91／365／1095 個日曆天，第一根晚於區間起點超過 10 天就宣告那個區間缺席（`provider_missing`）；收盤存 7 位有效數字。②舊的 `price_series`（首頁卡片折線與 `price_context`）照舊留最後 180 根、口徑不變，**也改讀本機**（不然每日物化照樣逐檔連外）。③回看視角（`--as-of`）本機照 `bar_date ≤ T` 取、**不連外**——舊版回看時照樣抓今天的價（INV-6 的漏洞，順手關掉）。④大買家規則套在所有宇宙旗標帶進來的檔（含 `--registry-listed`），命令列明寫的代號照產；活躍頁來源讀不到時整輪不套用。`.meta.json` 的 `no_page` 只在算過宇宙的那一輪改寫，只物化幾檔時沿用上一份；API 缺頁時查這份名單、檔案也不在才回 `no_page`（404），前端印「X 沒有個股頁」而不是「讀不到判讀」（不然明早排程清掉那幾頁後，故事頁或網址連過去會印錯的字）。
- **實測（2026-12-09 12:19，每日那條命令原字串）：** 381 秒、143/143；價格來源本機 136／連外 0／都沒有 0；大買家不產頁 2 檔（AVGO、TSM；NVDA、GOOGL 在活躍頁裡照產）。artifact 136 檔、42,066,034 位元組（`price_top` 共 2.30 MB，9C.6 拆掉舊 `price_series` 等之後再量）。**逐檔連外抓價不是物化的大頭**（只省約 14 秒）；剩下花在哪由 9C.6 逐段量。
- 候選板同一輪是「可開 56／缺 X 12／不要 60／已持有 2／無敘事 41」——和今早排程 drain 收尾記的數一模一樣（`0aa7f5a2`），可開的前提只看讀圖、三題、等待，不讀價格；和今早 daily 的「可開 17」差在 drain 判完 36 筆前提失效。AVGO、TSM 仍在候選板的「無敘事」裡（敘事帳有舊紀錄、沒有現行敘事），只是不再有個股頁。

### Step 9C.2｜三條線卡與快篩進每日物化；假設檔營收倍率把關；卡過期一格（⚠ R2）

**改哪裡**
1. **卡進 artifact：** 物化每一檔時呼叫 `alpha.providers.three_lines.card_view(ticker, today=…)`；`status=ok` 的再交 `alpha.three_lines_page.card_blocks(view)`
   拆成四塊（`q6`／`q7`／`q8`／`q12`，接哪一節照 `CARD_BLOCK_PLACES`），連同卡頭的幾個欄位（第幾版、寫於哪天、現價日期、是否可能過期）放進 artifact；
   `no_card`＝印「還沒有三條線卡」，`unreadable`＝具名缺席。四塊是 Python 產的 HTML 片段。
2. **快篩進 artifact：** 每一檔一列 `alpha.providers.three_lines.screen_table([...], today=…)` 的結果（九格，每格有值或 `absence_kind`；`cell_order` 照抄）。
   首頁用其中三格（距 52 週高點、明年共識本益比、現價要求的淨利率）放進 `overview`，其餘六格點開才印。整批算一次，不逐檔各開連線。
3. **片段怎麼上畫面（9C.3 會用到，這裡先把資料備好）：** 前端不用 `innerHTML`——卡的片段和故事片段走同一條「照白名單重建節點」的路
   （`webapp/static/app.js::storyFragment`；白名單唯一的家是 `alpha.narrative.story_page`，L16）。卡用到而白名單沒有的標籤、屬性、class，
   在那一個家補，並補測試；`CARD_CSS` 搬進 APP 的樣式檔。物化時先用同一份白名單檢查一次卡的片段（與故事片段同樣的三道檢查中的第二道）。
4. **假設檔營收倍率把關（第 5 題）：** `python -m alpha three-lines check`／`add` 多一條規則——低谷情境與每個做滿情境的營收假設，除以同一份假設檔裡
   已過兩道核對的最新一個完整年度營收，落在 0.1–20 倍以外，就要寫一句說明才收（和既有「寫了說明才收」的那一類同一種處理：說明會印在卡上）。
   門檻放 `config/three_lines.json`。假設檔沒有可比的年度營收 → `check` 印「這條核對做不了」，不當通過也不擋。
5. **卡過期進待做清單（第 4 題）：** `engine_b/todo_ledger.py` 的 `LEDGER` 加一格「三條線卡該改版」（單位：張）：母體＝已持有與可開、有卡、
   而且 `card_view` 的過期判定為真（看財報期，9B 的判法，不另寫一份）。`COVERAGE` 登記、涵蓋測試、`skills/research-drain` 的 ⑤ 對照一併補。
   歸零的做法寫明「互動 session 改版（`three-lines add`）」——無人值守的 drain 清不掉這一格，照「做深本週還沒開」那一格的前例。
6. **sandbox impact review**（`docs/OPERATIONS.md`）：`13_materialize` 的命令不變，但多讀卡帳本、多讀 Engine C（快篩）；心跳多數一格。照五步寫。
7. 測試：`tests/test_webapp_materialize.py`（三種卡狀態、快篩九格、片段過白名單）、`tests/test_three_lines_card.py`（倍率規則：界內、界外沒說明、界外有說明、沒有可比年度）、
   `tests/test_todo_ledger.py`（新的一格與涵蓋登記）、`tests/test_webapp_request_path.py`。

**怎麼驗**
- 上列測試全綠；倍率規則與「卡過期」各做一次變異（把規則改壞、測試要紅；只認輸出裡的「 failed」）。
- **帳上現有的假設檔全部重跑 `check`，exit 0**（L11-6：規則若訂錯，最先壞的就是現有的六張卡；9B 結案時六張的營收假設是最新一年的 0.51–14 倍）。
- 真資料：有卡的檔（`python -m alpha three-lines list`）逐檔物化，核對 artifact 裡卡的現價日期與頂端價格格的日期——**不同天時各印各的日期，不對齊、不改 9B 的口徑**。
- 「三條線卡該改版」落地當天的數字寫進 STEP_RESULT（數的是待做清單這個常駐計數器），並答三個免結果測試：會不會恆亮（新一季財報進 Engine C 才亮）、
  會不會滅（改版後滅）、講得出因果（財報期比卡新）。

**R2 的範圍（審查者唯讀）：** 9C.1＋9C.2 的 diff；重點是單位與日期（現價來源、報價單位、兩個收盤欄各用在哪、卡與頂端價格的日期）、
倍率規則擋不擋得到錯一級的 `scale`（9B closeout §4 第 9 條的探針：COHR 做滿情境 `scale` 1e8→1e9）、request path 碰不碰得到新資料的產生端、
物化失敗時是不是具名缺席而不是空框。

**實作紀錄（2026-12-09；和上面規格不同的地方與實測數字——歷史數字、不更新）**
- **和規格不同的地方：** ①倍率規則的測試放在 `tests/test_three_lines_ledger.py`（`check` 既有規則的測試都在這一份），不在規格寫的 `test_three_lines_card.py`。
  ②卡多一種狀態 `not_computed`（「這一輪沒算三條線卡」）：回看視角（INV-6）或卡帳本／Engine C 開不了時，和 `unreadable`（這一張讀了、讀不懂或片段沒過白名單）分開（L12）；
  快篩同理整格缺席（`point_in_time_unavailable`／`upstream_unavailable`）。③物化結果多印一行「三條線卡：有卡 N 張（可能過期 k：…）／還沒有卡 n 檔／讀不到…／這一輪沒算…；快篩缺席…」，
  列名最多 10 檔、其餘印「等 N 檔」（INV-3、L13：明早 `13_materialize` 的 stdout 看得到它）。④白名單不必補：六張真卡四塊全過 `whitelist_problems`；
  但前端 `storyFragment` 只認根元素 `article.story-page`，卡的根是 `article.tl-card`——**9C.3 上畫面時在同一個家放寬根元素檢查**。
  ⑤`CARD_CSS` 一字不差貼進 `webapp/static/story.css` 的兩個標記之間，`tests/test_three_lines_page.py` 釘住一致（APP 是靜態檔，不做 import）。
  ⑥倍率的分母＝同一份假設檔 `margin_history.years` 的最後一年（已過兩道核對），規則碼 `W-REVMULT`、說明鍵 `revenue_multiple:<路徑>`；
  `scale` 整份錯一級時分子分母一起錯、倍率看不出來——那一種由既有第二道對帳（`W-SCALE`／`W-RECON` 對 Engine C）擋，這條擋的是**只有情境那一列錯**。
  設定檔缺界或界不合法時 `load_config` 直接拒收（fail closed）；`check` 另有一條「這條核對做不了」給沒有可比年度的假設檔。
- **實測：** 帳上六張卡的營收假設是最新一年的 0.51–14 倍、全在界內；六份假設檔重跑 `check` 全部 exit 0（L11-6）。9B closeout 的探針（COHR 做滿情境 `scale` 1e8→1e9）
  → `W-REVMULT` 28.1–30.9 倍、沒說明拒收。變異 4 組全紅（規則關掉、分母改第一年、過期判定永不成立、母體改全部分組）。
- **真資料六檔物化（COHR、AXTI、AEHR、POWL、3167.TW、1815.TWO）：** exit 0；「三條線卡：有卡 6 張／還沒有卡 0 檔／讀不到 0 檔／這一輪沒算 0 檔」；
  六張各四塊（`q6` 約 5.8–8.2k 字）。卡的現價日期六檔都是 12-08；頂端價格格美股也是 12-08，台股 12-07（#206）——3167.TW 頂端 640（12-07）、卡與快篩 632（12-08），
  1815.TWO 113 對 113.5。照規格各印各的日期，不對齊、不改 9B 的口徑。
  每日那條命令原字串再跑一次：exit 0、143/143、**374 秒**（9C.1 381 秒，量不出卡與快篩的成本）；「三條線卡：有卡 6 張／還沒有卡 130 檔」。
  stderr 一行 `$CCXI: possibly delisted`——今早排程同一步就有（9C.2 之前），價格來源仍是連外 0，所以是別的段落還在連 yfinance；**落點 9C.6**（逐段量時一併找出）。
- **「三條線卡該改版」落地當天 0 張**（數的是待做清單 ⑤ 這個常駐計數器；六張都在母體裡：可開 5＋已持有 COHR）。快轉核對：2027-01-15 → 0、2027-04-01 → 0、
  2027-04-20 → 5 張（都是 `period_age`：1815.TWO、3167.TW、AEHR、AXTI、COHR；POWL 的卡是年報期、550 天）。三個免結果測試：不恆亮（新一期財報進 Engine C 或資產負債表日超過該期別的天數才亮）、
  會滅（`three-lines add` 改版後那張回 `fresh`）、講得出因果（工作欄寫「已有新一期財報」或「資產負債表日太舊」）。
- **只記（9B 的判法，本 Step 不改）：** Engine C `fundamental_history` 只有美、日、韓的檔（12-09 實查：無後綴 98、`.T` 19、`.KS` 7、`.KQ` 1），台股兩張卡
  `newest_period_end` 永遠是空，只能靠 `period_age`（季報 200 天）——以 9 月底的資產負債表算，台股年報 3 月底出、卡到 4 月 18 日才標過期，落後約三週。

**R2 紀錄（2026-12-09；乾淨 context 的唯讀審查者，審 `9ab6d883..1da02f39`；Verdict `CONDITIONAL_GO`——必修一條在下一個 commit 修掉，再由窄範圍的新審查者只審那個 commit）**
- 審查者自己跑的：十個測試檔 403 過；六份假設檔重核 exit 0；真資料唯讀核對現價＝最後一根原始收盤、IQE.L 26.3 `GBp` 沒印成英鎊、
  當日漲跌＝最後兩根還原收盤的比、回看視角只取本機不連外、卡與頂端價格各一欄不互蓋、價格與卡不進新鮮度身分、request path 的禁用清單含新的產生端、
  缺席都具名（`price_top`、卡四種狀態、快篩、⑤ 新格讀不到＝None）。
- **F1（必修）營收倍率擋不到低谷錯一級**：0.1–20 倍寬 200 倍，低谷的真實倍數多在 0.5–2 倍——COHR 低谷 `scale` 1e8→1e9 變成 13.3–15.7 倍（比做滿還大五倍），
  `check` exit 0；六張卡 17 個情境列單一多一個 0 溜過 7 列、少一個 0 溜過 14 列；`_doc` 與註解說「擋的是 scale 錯一級」宣稱過頭。
  **修法（照審查者的 (a)，不動使用者定的界）：** 加一條同類的「寫了說明才收」——低谷營收的上緣高過任何一個做滿情境的下緣（`W-REVORDER`，鍵 `revenue_order:<做滿那一格>`，
  卡上印說明）；說明鍵前綴收成一份 `EXPLAIN_PREFIXES`（命令列讀它）。重量：同樣 17 列，多一個 0 溜過 **2 列**（POWL 兩個做滿，真實倍數 2 倍以下）、少一個 0 溜過 **3 列**（三檔的低谷）；
  六份重核仍全部 exit 0。`_doc`、模組說明、常數註解改成實際涵蓋的範圍。測試三個形狀（低谷 ×10、做滿的數字少一位、只重疊 5%）＋預先豁免拒收；
  變異三組全紅（規則關掉、比錯方向、改拿低谷下緣比上緣——第三組第一次沒紅，補了「只重疊 5%」那個形狀才紅）。
- **F2（建議）本機日線沒有「只取已收盤」的保護** → 不在這一步修：根在 `history_backfill` 盤中寫進那一根（failure log #206 已記），修在寫入端要讓 `engine_c` 反過來 import
  `alpha.providers.close_series`（新的分層方向）。補進 #206，和亞股落後一天一起在讀①定。daily 不受影響。
- **F3（建議）區間高低點是還原價** → 落點 9C.3（標籤寫明「還原」，已補在 9C.3 第 1 點）。
- **F4（建議）既有測試碰到真的 Engine C 與卡帳本** → 已修：`tests/test_stock_page_phase3.py` 換掉 `_three_lines_context`；用只觀察的 pytest 外掛複查時又抓到 9C.2 自己的
  一支（`test_as_of_and_an_unopenable_source_say_not_computed_for_both_cells` 第三段讀了正式的卡帳本），一併改用替身；複查八個檔 644 過、碰到真資料的測試 0。
- **F5（只記）「近一年」兩個 owner**：頂端價格格 `≥ last−365`、第一根晚 10 天以上＝缺席；快篩 `> last−365`、涵蓋不滿 335 天＝資料不足。涵蓋 336–354 天的檔同一頁可能「一年區間缺席」
  與「距 52 週高點 −X%」並存。9C.3 沒做深的頁兩個都印時再看要不要收成一份。
- **F6（只記）單檔物化沒傳連線時 `_close_series` 用 `get_conn()`**（可能跑建表）；每日批次走 `materialize_many` 傳共用連線，不受影響。
- **條件修正 `bdb0ae44` → 窄範圍覆核（新的審查者，只審那一個 commit）：Verdict `GO`。** 它自己構造 COHR 低谷 1e8→1e9 跑 `check`：exit 1、`W-REVORDER`；
  原檔 exit 0；三個測試檔 210 過；六張卡逐張看做滿下緣都明顯高過低谷上緣（COHR 112 億對 200 億…AEHR 1.0 對 5.0），不會誤擋。三條只記：
  做滿有幾個保守情境和低谷重疊時要各寫一句說明（多打字、不是漏洞）；兩條合起來的缺口已如實寫在說明裡；比的是乘過 `scale` 的值（缺 `scale` 的格在契約那一道就拒收，`E-RANGE`）。

### Step 9C.3｜個股頁改版 → 使用者讀①

**改哪裡**（`webapp/static/app.js` 與樣式；資料都是 9C.1、9C.2 備好的，這一步不改物化）
1. **頂端（每一檔都有）：** 頁首名字與「做什麼」那一行之後，先放整寬走勢圖（沿用既有 `lineChart`，有十字線讀每一天的值）＋現價、收盤日、當日漲跌；
   三個區間用按鈕切換，預設一年。原本頁首小字的「現在股價」（`headerLine`）併進這一塊——**一頁只有一個現價**。
   （9C.2 R2 F3：`price_top` 各區間的高低點取自畫線用的**還原收盤**，和原始收盤的現價口徑不同——除權息、減資過的檔差得出來
   〔1815.TWO 一年低點 57.21 對當天實際收盤 60.30〕；印高低點時標籤寫明「還原」，不和現價並排成同一種數。）
   緊接一行狀態：候選狀態（`candidateLine`）＋會死嗎一行（`lampLine`）。不放表格、不放問題清單。
2. **做深頁（有故事片段）：`SYSTEM_PLACES`／`systemPieces` 只留這幾項**——
   同一個賭注還有誰（`shared`→第 3 題）；三條線卡四塊（接夢多大、對手、買方、夢醒四節，即 `q6`／`q7`／`q8`／`q12`）；在等什麼的確認條件（`confirm`→第 11 題）
   與反證（`disproof`→第 12 題）；四盞燈（`dies`→第 12 題）；和系統對不上的（`gaps`→`#system-gap`）。頁首加一行連結跳到卡的第一塊，不放數字。
   **另外先留著的一行：** 押的那一層讀成什麼（`reading`→第 7 題；一行、層名連到圖頁）——題目漏列、沒問過（§0.1 補記），放在第 7 題那個灰框裡、卡的那一塊前面。
   **不再畫的：** `demand`（需求錨與吃到多少）、`revenue`（營收條、分部與押的那一塊）、`diagram`（示意圖）、`events`（財報隔天反應）、
   `priced`（「已定價嗎」的參考尺與倍數）、原本放在「回頭看」那一節的 `verdict`（搬到頂端那一行）。
   這一步只是不畫，函式與資料先留著（§0 第 6 條）。
3. **沒做深的頁：** 頂端那一塊 → 淺寫頁首（有寫才印，`heroBlock` 照舊）→ 短故事三句（押什麼／翻倍要什麼／認錯看什麼，`betLines`）→ 快篩九格
   （每格值＋口徑一句，缺席印缺席的中文）→ 四盞燈一行 → 在等什麼（確認與反證各自的到期）。原本逐格的灰框與十個收合區塊不再畫。
   還沒寫敘事的檔照舊印那一句規則（`shortStory` 現有的分支）。
4. 「做深這一檔」「問 Claude」兩顆按鈕照舊（提示只用頁上印出來的字）。
5. 測試：`tests/test_webapp_static_js.py` 與個股頁相關測試（`tests/test_stock_page_*.py`、`tests/test_webapp_ask_claude.py`）照新版面改；
   加一條靜態檢查——個股頁不再呼叫第 2 點列的那幾個元件。
6. **讀圖判讀的顯示字拿掉字母（§0.1 補記）：** 字只有一份——`alpha/structure_reading/contracts.py::READING_KINDS` 的兩個標籤開頭的「A：」「B：」拿掉
   （變成「護城河賭注——…」「量的賭注——…」）；鍵（`moat`／`volume`／`neither`／`undecided`）、判讀的定義、帳上存的東西都不動。下游照抄這一份的地方
   （`alpha/providers/structure_readings.py` 與 `alpha/providers/candidates.py` 的 `kind_label`、個股頁讀圖那一行、`.meta.json` 的 `reading_kinds`、
   `python -m alpha structure-reading` 的輸出）會自己跟著變；程式註解與說明句裡的「B 型賭注」「B（量的賭注）」（`alpha/structure_reading/staleness.py` 等）改成不帶字母的說法。
   12-09 實查 18 個檔引用 `READING_KINDS` 或帶字母的標籤（其中測試 10 個檔），釘字串的斷言照改。**不改的：** 已寫進帳的敘事與故事頁文字、`docs/brainstorms/` 的決定紀錄（歷史）、
   A 軌／B 軌的任何字。改完 `grep -rn "A：護城河\|B：量" alpha briefing webapp crons engine_b skills` 應為 0。

**怎麼驗**
- 測試全綠；改 `app.js` 之後用 headless Edge 對一頁 dump-dom，確認不是整頁空白（2026-10-08 函式撞名、測試全綠、整頁壞）。
- 手機 390px 自檢：全部有故事頁的檔（`python -m alpha story-page list` 或書架上的每一檔）＋三檔沒做深的，網址加 `?selfcheck=1&w=390`，
  再加 `&open=1` 量一次；`#selfcheck` 的 `page_overflow_px`、`text_overlaps`、`side_scroll` 三個都是 0。
- 重量 COHR 與 AXTI 兩頁的長度，與基準並列（只印，不設門檻）。
- **使用者讀①**：重啟 APP 後請他讀一頁做深的（COHR）與一頁沒做深的（AXTI）。HUMAN SUMMARY 明列三件請他特別看的事：
  ①頂端走勢圖與現價夠不夠；②三條線卡拆在四節的位置（9B 修訂 A5 說好「用 APP 真實頁面驗過才定版」）；③第 7 題的「讀圖」那一行要留還是拿掉
  （§0.1 補記：題目漏列、先留著；他說拿掉才拿，拿掉的話 `rideReadingLine` 併進 9C.6 的死函式清單）。
  他的回饋照 `skills/stock-story` 的規矩分清「每一檔都適用的規則」與「這一檔的經驗」；位置定版後回寫 `skills/stock-story` 頁面 v4 第 10 條（並同步 `.agents/skills/`）。

**L11-6 第④問：** 舊片段（還沒照頁面 v4 重寫的故事頁）可能沒有某一節的錨點——卡的某一塊找不到它要接的那一節時，照既有規則放進「回頭看」那一節或片段最後，
**不丟**（`placeInStory` 的 fallback）。落地前拿一頁最舊的故事頁（書架最後一列）實際看一次。
第 6 點改字若錯，最先壞的是敘事的逐句核對——現行敘事裡若有句子把系統的字連字母一起引（「B：量的賭注」），改字後可能多出對不上的旗標。
落地前後各跑一次現行敘事的逐句核對，旗標數只准不變；多出來的逐句列出、照「故事和系統對不上」的既有路徑進待做，不回頭改敘事去遷就。

**實作紀錄（2026-12-09；和上面規格不同的地方與實測數字——歷史數字、不更新）**
- **和規格不同的地方：**
  ①快篩不印「現價」那一格（一頁只有一個現價，頂端已有），沒做深的頁印其餘八格；「明年」是哪個會計年度、幾家分析師寫在快篩最後一行。
  ②沒做深的頁：會死嗎一行在頂端的狀態列（兩種頁都印），快篩之後放四盞燈的全句與數字（一個展開）；在等什麼＝確認條件、反證、每條反證的展開
  （`confirmBrief`／`disproofBrief`／`downsideDetail`）。沒有敘事時除了規則那一句，照印坐的層（`seatsSentence`；10-28 使用者「非邊緣是規定不寫」
  那一版就有——第一版漏了，舊測試紅了才補回）。
  ③狀態列不放「和其他檔一起看」的連結；敘事狀態燈（例「有假設改過，判斷還沒重看」）跟著候選狀態搬到狀態列。
  ④做深頁卡的每一塊一個灰底框、上面印塊名（`CARD_BLOCK_PLACES` 的字）；`SYSTEM_PLACES` 的卡那幾列照 `CARD_BLOCK_PLACES`、測試釘住（L16）。
  卡的片段與故事片段共用一條照白名單重建的路（`fragmentRoot`，根元素 `article.story-page` 或 `article.tl-card`）。
  ⑤頁首那一行：有卡＝「三條線賠率卡：拆在第 6、7、8、12 題 ↓」（點了捲到第一塊）；沒有卡／讀不到／這一輪沒算印一句（理由自己講到「三條線卡」就只印理由）。
  ⑥**死函式守衛改成「從入口走得到」**（只被死函式呼叫的也算死；本體從參數的右括號之後找，`barChart({ items, … })` 參數裡的大括號不是本體）：
  改版前 0 個、改版後 29 個，全列在 `tests/test_webapp_static_js.py::KEEP_UNTIL_9C6`（清單自己會被驗：還定義著、還走不到），9C.6 拆完清空；
  舊判法（名字出現兩次）只抓得到其中 14 個。另加一條走查：個股頁（`renderDetail` 往下）走不到第 2 點那幾個元件。換回改版前的 `app.js`：兩條都紅。
  ⑦**手機寬自檢抓到兩處卡進 APP 才現形的疊字，當下修（L17）：** a) 故事頁的 `.story-page svg text { font-size: 12px }` 蓋過卡的字級屬性（11px）→
  COHR「最新一年」撞「11.3」；這條改成不套在卡裡（`:not(:where(.tl-card text))`，權重不變、故事頁自己的圖照舊 12px）。b) 卡的名字折兩行時，行距 16
  比 13px 中文的字框（約 17.1）小 → 3167.TW 三處；行距改 18，並且沒有好斷點時不從數字中間切開（原本「常態淨利率 9.9–14.」｜「1%」）——
  `alpha/three_lines_page.py`，補一條測試（變異：拿掉數字保護 → 紅）。卡單獨放、不包在故事頁裡量也是同樣三處，所以 b) 是 9B 卡本身的版面。
  ⑧第 6 點改字：現行敘事的逐句核對落地前後旗標一字不差（130 版、11,626 句、有旗標 252 句）；`grep -rn "A：護城河\|B：量" alpha briefing webapp crons engine_b skills tests` 為 0。
  ⑨`docs/ARCHITECTURE.md` §6.12 個股頁那兩張表照新版改；`skills/stock-story` 頁面 v4 第 10 條等讀①定版後回寫（本 Step 不動）。
- **實測：** 每日那條物化命令原字串 exit 0、143/143（`.meta.json` 帶新的判讀標籤）；改了卡的行距後，有卡的 6 檔再物化一次。
  **390px 自檢（未展開／`&open=1`）**：故事頁 9 檔＋沒做深 4 檔（AXTI 可開有卡、002080.SZ 可開沒卡、002837.SZ 不要、000660.KS 非邊緣沒敘事），
  10 檔三個數都是 0；6727.TWO 疊字 9、AEHR 疊字 14＋左右捲 1、SIVE.ST 疊字 25＋左右捲 1——**換回改版前的 `app.js` 與 `story.css` 量是同樣的數**，
  是 failure log #178 已記的舊故事頁手繪圖（11-25 寫的三頁）上下兩行字框擦到，不是這一步造成；落點 #178（已補今天的數）。
  **頁長（390px，未展開／`&open=1`；基準 9C.1）：** COHR 22,202／28,614px（13,436／20,956 字）對 19,989／30,824px（12,187／24,434 字）——
  未展開反而長約 2,200px：卡的四塊攤在各節（第 6 題那一塊最長），拿掉的元件原本多半收在展開裡；AXTI 3,250／11,384px（1,842／12,822 字）對 6,668／23,074px。
  **L11-6 第④問：** 書架上 9 份故事頁（最舊是 11-25 的 AEHR、亞泰、Sivers）都有 q1–q12 的節 id；有卡的 5 份（1815.TWO、3167.TW、AEHR、COHR、POWL）
  四塊各自接到 q6／q7／q8／q12，沒有一塊走 fallback；沒卡的 4 份（1802.TW、420770.KQ、6727.TWO、SIVE.ST）頁首印一句「這一檔還沒有三條線卡」。

**修訂 A8（使用者讀①之後；五欄；使用者 2026-12-09「照推薦 頁面改完再一起做」核准五條推薦，本 Step 的 commit 同時改 ROADMAP 9C 列與 `AGENTS.md`「個股頁先故事、後系統」那一句）**

| 欄 | 內容 |
|---|---|
| **原 roadmap** | 本 Step 第 2、3 點：做深頁＝故事頁、系統框留七樣（含四盞燈接第 12 題、和系統對不上的接 `#system-gap`、確認與反證接第 11、12 題）；沒做深頁走另一條極簡骨架（頂端 → 淺寫 → 短故事 → 快篩 → 燈的全句 → 在等什麼）。`AGENTS.md`：「個股頁先故事、後系統（2026-11-26）」 |
| **新觀察** | 使用者 12-09 讀 COHR 七張截圖：「前五張 一堆財務紅燈 這邊這麼多字在幹嘛？ 對我來說只需要一兩句話或是圖表紅燈吧」；「第六張是不是一樣東西 為何我又看到一次？」（燈在頂端與第 12 題各一次）；「第七張…這一段想表達什麼」（和系統對不上的）；「第八九張 為何這邊說長約內容已定價 但三條線那邊說長約做滿能到2x?」（故事頁四格的格子寫了「到 2028 年 6 月的量都在預估裡」，但標題只寫「已反映」、深挖那格沒用卡 ③「長約做滿」的字；敘事的「已定價嗎」還是舊的自家三年 P/S 百分位尺，12-09 實查每一份敘事的 `brief:priced_in` 都是；三條線 ③ 的情境要的營收與淨利率超過共識，兩邊講的不是同一件事、頁上沒接起來）；「點進去每一檔都長得太不一樣了之前做到一半的殘留一堆留著 要不要全部都先換成短版？」；「EV/共識營收能代表啥」（快篩格只有公式口徑）；「3的問題 已定價跟三條線需不需要合成一張…都是在論目前價格跟未來價格？」 |
| **proposed change** | ①燈只在頂端一排：每盞一個點＋兩個字（`alpha.wipeout.LANE_SHORT_NAMES`），不是綠的那幾盞各一句；全句、數字與第 12 題那一份拿掉；燈的句子互相重字的（還債那盞的「本業又在燒錢」和現金那盞撞）改字。②「和系統對不上的」不上頁（留在故事頁的帳與待做清單）。③三條線合成頂端一列「現價買了什麼、還沒買的要什麼」：① 低谷約現價幾倍、② 現價要的營收＝明年（哪個會計年度、到哪一天）共識營收的幾倍、③ 每個做滿情境的倍數＋它要的營收與淨利率和明年共識、卡上財報最高那一年並排——字由 `alpha.three_lines_page.card_summary` 機械排好、物化進卡，前端照印；敘事寫「已反映」時必須寫到哪一年（寫作規則，`skills/stock-story`、`skills/investment-research`）。④快篩每格一句白話（`alpha.three_lines.SCREEN_PLAIN`，不帶數字），公式口徑收進滑過的提示。⑤**每一檔同一個骨架**：頂端（走勢圖＋現價、狀態、燈一排）→ 短版（短故事三句 → 三條線一列 → 快篩 → 在等什麼）→ 下面才是長版故事（做深的檔：故事頁，卡四塊照舊接第 6、7、8、12 題，同一個賭注接第 3 題、讀圖接第 7 題）或淺寫（沒做深）。舊故事頁不重寫；每頁都一樣的兩句說明（「把前面的答案排成七格…」「四格只有…」）用換版拿掉 |
| **why** | 不改的話：同一件事一頁印兩三次（燈、等待）、兩個講「價格買到哪」的地方說法相反而頁上不說為什麼（第八九張）、使用者每點一檔要重新學一次版面；敘事那一格的尺是 9A 已退役的，留在頂端等於把舊尺搬到最顯眼的地方 |
| **impact** | `AGENTS.md`「個股頁先故事、後系統」那一句改成同一骨架（使用者核准、本 commit）；`docs/ARCHITECTURE.md` §6.12 兩張表、`skills/stock-story` 頁面 v4（第 10 條、頁尾四節）、`skills/investment-research`「已定價嗎」那一行；個股 artifact 的卡多一個 `summary` 鍵、`.meta.json` 多 `wipeout_short_names` 與 `three_lines.screen_plain`（只加不刪，§0 第 6 條）；不動任何 gate、敘事、等待；四份舊故事頁各換一版（只拿掉那兩句、綁同一份現行敘事）。COHR 的敘事（候選理由還引著 9A 已拆的門檻、已定價嗎用退役的尺）由研究 session 在頁面改完後重寫，不在本 Step |

**實作紀錄（讀① 修訂，2026-12-09；歷史數字、不更新）**
- 前端：`stockPage` 一條路兩種頁——先 `shortPage`（取代 `shallowPage`；短故事 `betLines`／沒敘事的規則句＋`seatsSentence` → `priceRow` → `screenBlock` → 在等什麼）再 `section.long-story`；
  做深頁把 `#sp-system-gap` 從片段移除；`priceRow` 做深頁一顆按鈕捲到卡的第一塊、沒做深頁把卡的幾塊收在一個展開；`lampLine` 改成一排點＋一句（標題字取 `blockTitle('B9')`，L16）。
  `SYSTEM_PLACES` 剩六列（`shared`→q3、`reading`→q7、卡四塊→q6／q7／q8／q12）；`cardHeadLine` 刪除；燈的全句與 q12 那一份、`storyGapLines` 等走不到的進 `KEEP_UNTIL_9C6`。
- 物化：卡多 `summary`（`card_summary`，只比大小與四捨五入，不新增算術；算不出來的那一行講為什麼）；`_paid_for` 的共識營收帶會計年度、期末日、分析師家數。
  COHR 實值：①「低谷情境約現價的 0.40–0.54 倍」；②「現價要的營收＝明年（FY2028，到 2028-06）共識營收的 0.83–1.00 倍——不超過 1」；
  ③ 長約做滿 1.41–2.12 倍，要「營收 200–220億，高於明年共識的 155.5億」「淨利率 22–25%…卡上財報 FY2022–FY2026 最高 11.3%（FY2026），沒有一年到過」——第八九張的答案就在這一列。
- 四份舊故事頁（COHR、AEHR、SIVE.ST、6727.TWO）各換一版，只拿掉那兩句（Sivers 是「四格只有亞泰與 Sivers 兩個例子…」那一句）、綁同一份現行敘事；`story-page check` 四份 ERROR 0、WARN 照舊。
- **390px 自檢：** 13 頁（故事頁 9＋沒做深 4）10 頁三個數都是 0；AEHR 疊字 14＋左右捲 1、SIVE.ST 25＋1、6727.TWO 9，和改版前同數（#178 舊手繪圖）。
  **頁長（未展開／`&open=1`）：** COHR 22,881／32,277px（改版第一輪 19,989／30,824）——頂端多了三條線一列與快篩，長版故事拿掉燈與和系統對不上的；AXTI 3,608／13,044px（第一輪 6,668／23,074）。
- 讀①的問題照 `skills/stock-story` 記進漏題帳（見該檔）；COHR 的「不要」理由還是 9A 拆掉的門檻——拆門檻時沒回頭找以它為理由的舊宣告，記 failure log，敘事重寫在頁面改完後做。

### Step 9C.3b｜舊尺全拆（修訂 A9；插在 9C.4 之前）

**修訂 A9（五欄；使用者 2026-12-09「其他問題照你建議」核准——含「可開」那一條前提改看三條線卡、沒卡不擋，以及 124 檔沒卡的先不補）**

| 欄 | 內容 |
|---|---|
| **原 roadmap** | 9C 只換畫面；9A（2026-12-06）已把「已定價嗎」的主尺從自家三年 P/S 百分位換成三條線卡、拆掉非邊緣門檻，但沒有回頭拆接在舊尺上的東西 |
| **新觀察** | 使用者 12-09：「收盤日是啥鬼我還沒看到啊 然後我再次強調 不要只改一個個股喔 要改就改整個架構」。實查：130 份現行敘事全部還帶舊尺的 placeholder（`{own_history_pctile}` 129、`{cohort_median}` 115——寫入端還**強制**引用 `{cohort_median}`，12-09 重寫 COHR 被擋過）；系統自己印舊尺的有四處（短版 ③ 每檔一行「自家三年百分位 X→Y」、完整心跳段 2 與三題那一行、候選板的判斷以來）；「可開」起始門有一條看舊尺的稽核行（舊尺一拆、56 檔可開會因「稽核行缺席」全部掉出去）；故事頁 9 份裡 5 份寫「已反映」沒寫到哪一年、5 份帶每頁都有的四格說明；頂端舊狀態燈（舊 refresh 判法）30 頁亮；亞股 74 頁的收盤停在 12-07（#206：清晨 05:40 抓的時候 yfinance 的日線常常還沒有亞股前一個交易日，11-20 起台股 ETF 幾乎天天落後一天、2330 不會） |
| **proposed change** | ①「已定價嗎」系統只剩一個來源：三條線卡的 ②（現價要的營收＝明年共識的幾倍，`alpha.three_lines_page.card_summary` 那一句）；短版 ③、完整心跳、候選板都照抄它，沒卡的印「還沒有三條線卡」；判斷日以來的報酬照留（價格脈絡）。②「可開」起始門：拿掉舊尺稽核行那兩條，改成**有卡**時卡的 ② 要算得出來（答量不到而卡算得出來也算前提失效）；沒卡不擋。寫入端同一套（L17 對稱面），並拿掉「必須引用 `{cohort_median}`」。③ 退役記號一份清單（`alpha.narrative.contracts.RETIRED_RULE_MARKS`：舊尺三個 placeholder、「自家三年」、「非邊緣」）：新寫的敘事任何一格與候選理由帶到就拒收；⑤ 多一格**被動格**「敘事還在用舊尺」——數現行敘事帶記號的份數，不推 `/research-drain`、不專程清（敘事因別的原因換版時照新題目寫，數字跟著降）。④ 故事頁檢查加兩條 ERROR：寫「已反映」「已定價」的句子沒寫年份；每頁都一樣的說明（解釋四格是什麼的句子、跨三份以上逐字一樣的句子——表頭與圖不算）。不過的頁照規則各換一版。⑤ 頂端舊狀態燈（舊 refresh 判法「有假設改過，判斷還沒重看」）不上頁（artifact 的鍵 9C.6 才拆）。⑥ #206：抓價那一步（`engine_c.history_backfill.fetch_price_bars`）日線少了最後一個已收盤的交易日時，用同一個回應的 `history_metadata` 報價補那一根（來源標成報價、隔天整段重抓會覆寫）；交易所當地今天還沒收盤的那一根不寫（`close_series.bar_state` 同一個判法） |
| **why** | 9A 換了尺，但寫入端還逼著引用舊尺、短版每天印舊尺、起始門還看舊尺——使用者每看一次就撞一次（COHR 那張「不要」、讀①第八九張）；逐檔改擋不住下一檔再長出來，所以改寫入端與計數器 |
| **impact** | 不動任何人工 gate；「可開」起始門是門的設計（使用者核准）。L11-6：最先壞的是可開的檔數——落地前後各數一次、差異逐檔列。敘事帳 append-only，舊紀錄不改（舊的 placeholder 照填、照印在故事頁的依據裡，直到換版）。排程會跑的兩處改了（daily ②b 抓價、心跳與短版 ③ 的字）：同一個 change 寫 sandbox impact review。124 檔沒有卡、先不補（使用者核准） |

**怎麼驗**
- 測試全綠（新規則各一條變異：拿掉就紅）；`python -m alpha candidates` 物化前後可開檔數並列、離開的逐檔寫原因；短版與完整心跳寫到暫存檔（不發 Discord）看 ③ 那幾行；`story-page check` 九份全過；
  隔天（12-10）清晨真排程跑完，數亞股最後一根是不是 12-09（落地前那一天 74 頁停在 12-07）。

### Step 9C.4｜首頁改版：健康度條、候選一檔一行、書架短標、「還沒選」

**改哪裡**
1. **健康度條的資料：** 新的 state kind（需求錨序列一份；`webapp/contracts.py` 的 `STATE_SCHEMA_VERSIONS` 登記、`python -m webapp materialize` 加同名旗標、
   `13_materialize` 的參數加上它並補 sandbox impact review）。內容照抄 `alpha.providers.demand_anchor.anchor_context` 的四條序列：最新一季的值、年增、可知日、缺哪一家；
   帶 `this_is_not`。`/api/v1/stocks` 的回應多一格照抄這份 state（讀法比照現有的 `_benchmarks`）；讀不到就說讀不到。
2. **首頁順序：** 健康度條 → 大盤同期（現有）→ 故事頁書架 → 對帳日曆 → 各組候選 → 各組檔數與常駐計數器（照舊）。
3. **候選一檔一行（第 3 題）：** 攤開的組每檔一行——名字、代號、狀態短標（缺 X 印缺什麼）、三格快篩；缺席的格印短的缺席字，不留白。
   點一下展開：其餘六格、一句做什麼、一句賭注、30 日折線、這個狀態幾天與哪天重看。**組內照代號排；表頭不可點、沒有排序控制。**
   「依層」的檢視改用同一種列。收合的組照舊收合。
4. **「這一版還沒選」短標：** 可開組的每一列，若這一版敘事還沒在「看了沒買」的帳上選過，印一個短標。資料在物化時從候選板取
   （和心跳「可開待你選」同一個判法，`crons/heartbeat.py` 那一段的 owner 不另寫一份——抽成共用函式或由候選板 artifact 帶出來）。這是 9C.5 第 1 點的前置。
5. **書架短標：** 每一列多一個「三條線卡：第 N 版／可能過期／還沒有」。
6. `CONCEPTS.md` 加「大買家健康度條」（§0.2 那一段）。
7. 測試：`tests/test_webapp_api.py`、`tests/test_webapp_home_cards.py`、`tests/test_webapp_story_shelf.py`、`tests/test_webapp_static_js.py`
   （含一條：首頁程式裡沒有任何依數值排序候選的程式碼）、`tests/test_webapp_request_path.py`（新 state kind 也要被四種證明走到）。

**怎麼驗**
- 測試全綠；`python -m webapp status` 列得出新的 kind，而且首頁真的印出它（AGENTS 的機械判準）。
- 手機自檢：首頁（依狀態、依層各一次，含 `&open=1`）三個數都是 0；重量首頁長度與基準並列。
- 真資料核對一檔：首頁那一行的三格，等於 `python -m alpha three-lines screen` 同一檔同一天的三格。

**L11-6 第④問：** 契約升版後舊的 serve 對新 artifact 回 503——全量重物化＋重啟 serve，確認 `code.stale=false` 才量。

### Step 9C.5｜每日頁改版 → 使用者讀②

**改哪裡**
1. **短版 ③ 的可開（`crons/daily_brief.py::open_choice_block`；Discord 與 APP 每日頁是同一份字）：** 改成一行檔數＋較昨天的變動
   （今天新進「待你選」的逐檔一行照舊格式；離開的列名字）＋一句「完整名單在 APP 首頁可開組」。拿不到昨天的名單時照舊逐檔列，並說明原因（退回舊行為，不靜默少印）。
   **前置：9C.4 第 4 點已上線**（§0 第 5 條）。完整心跳（落檔那一份）不動。
2. **「今天的事碰到圖上哪一層」（APP 每日頁新區塊，不進 Discord）：** `webapp.materialize.materialize_daily` 對當天那一批（和每日摘要同一批，不另定義「今天」）
   逐則跑 `engine_b.impact.impact()`（確定性、零 LLM），照圖上的節點分組：層的名字（連到圖頁那一層）、碰到它的每一則一句（事實首句＋lead 編號）。
   另印四個計數：沒有具名任何實體、只碰到樞紐、一層都沒碰到、原文是中日韓字而節點名對不到（`absence_kind` 與 `language_gap`，照 `impact()` 的字彙）。
3. **「浮出來、圖上還沒有的層」（同上，APP 每日頁）：** `config/lead_ref_keys.json` 登記兩個新欄位——缺的那一層的白話名字、它掛在哪個既有節點或需求錨底下（不知道就不填）。
   `skills/research-drain` 與 `skills/lead-intake` 的停放段各加一句：因為「圖上沒有這一層」而停放時填這兩個欄位（走既有的 `annotate`／停放命令，不新增入口）；改 skill 後跑同步。
   每日頁把帶這個欄位、仍在停放的線索照層名分組：幾則、最新日期、幾個不同來源、一兩則標題；區塊尾寫「要不要拆由你點名；系統不鑄號」。
4. **回填（一次性）：** 2026-11-01 之後停放、停放理由提到缺層的那一批（12-08 文字命中 91 筆；brainstorm 記 55 筆）——逐筆讀停放理由原文，
   真的是在說「圖上沒有這一層」的才標，其餘不標並記原因。STEP_RESULT 報：讀了幾筆、標了幾筆、沒標的理由分布、標出來的層名清單。標籤可重建，不是 authority。
5. **每日頁的排法：** 短版照抄在上（它現在短了），兩個新區塊接在下面；讀不到各自說讀不到。`webapp/daily.py` 的契約升版。
6. **sandbox impact review**：短版 ③ 的輸出改了（Discord 那一則會變短）、`18b_materialize_daily` 多跑 `impact()`（時限 2 分鐘，實測秒數寫進 STEP_RESULT）、
   無人值守的 drain 停放時會多寫一個登記過的欄位（同一個命令、沒有新的可執行面）。
7. 測試：`tests/test_open_two_gates.py`（「可開待你選」那一塊現有的測試在這裡——補 ③ 的三種情況：有變動、沒變動、昨天讀不到）、
   `tests/test_webapp_api.py`／`tests/test_daily_task.py`（每日頁兩個新區塊、缺席）、`tests/test_lead_ref_registry.py`（兩個新欄位）、
   `tests/test_skill_decision_contract.py`、`tests/test_routine_prompts.py`、`tests/test_codex_daily_permissions.py`。

**怎麼驗**
- 測試全綠；手機自檢每日頁三個數都是 0。
- **自己先試跑**：用當天真資料把心跳的短版寫到暫存檔（不發 Discord），與前一天那一則並排看 ③ 的差別；物化每日頁後看兩個新區塊。
- 兩個新區塊各答三個免結果測試：沒有事碰到任何層的那天，區塊印「今天沒有」而不是消失；回填後「圖上還沒有的層」不是 0，而且之後某一層入圖、
  線索離開停放時會從清單消失。
- **使用者讀②**：請他讀首頁與每日頁（隔天真排程跑過的那一版更好；等得到就等），**連同當天 Discord 那一則一起看**——HUMAN SUMMARY 附那一則改版前後的並排。
  他對 Discord 的修改意見在這一次收齊、在本 Step 修完再結（§0.1 補記：「DC訊息可能最後再來refine一次」）；改的若超出 ③（動到其他段的呈現契約），
  照 `skills/daily-brief/SKILL.md` 的呈現契約改、並重做本 Step 的 sandbox impact review。

**L11-6 第④問：** 最先壞的是「可開待你選」的漏球——③ 變短之後，若首頁的「還沒選」短標判錯（例如敘事換版後沒重新亮），使用者就不知道有檔在等他。
落地前拿當天的名單逐檔對：短版舊格式列的 N 檔＝首頁有短標的 N 檔，名字一一對上。

### Step 9C.6｜拆舊（兩次使用者讀過之後才開工）

**改哪裡**
1. **artifact 的鍵（逐一 grep 讀者後才刪產生端）：** 候選名單——`demand_anchor`（個股那一份；首頁那一份留）、`capture`、`path_layers`、`revenue_mix`、`bet_share`、
   `event_reaction`、`page_fill`、`diagrams`、舊的 `price_series` 與 `price_context`（若首頁折線與其他讀者都已改讀頂端價格格）。
   連同只為它們存在的產生端函式（`webapp/materialize.py` 的 `_page_*`、`_anchor_context` 的逐頁用法等）與一輪載入一次的前置。`view` 裡沒人讀的面板只量、不動
   （`view` 是 Analyst View 的照抄，瘦它是另一件事——寫進 closeout 交給 9D 決定）。
2. **前端死函式：** 9C.3–9C.5 之後不再被呼叫的（`rulerChart`、`marketMultiples`、`pricedInPlain`、`betShareLines`、`eventReactionLines`、`eventBlock`、
   `anchorFigures`、`captureFigure`、`revenueBars`、`mixFigures`、`mixDetail`、`pathSentences`、`chainDetail`、`seatsSentence`、`seatsDetail`、`timelineDetail`、
   `downsideDetail`、`pageDiagrams`、`priceFigure`、`renderCard`／`cardGrid` 等——以實際 grep 為準，圖頁、成績單、資產配置頁還在用的留；
   `rideReadingLine` 只有使用者讀①時說拿掉才列進來）。
3. **5 條路由：** `structure-table`、`graph-walk`、`positions`、`structure-readings`、`candidates`——只拿掉 HTTP 路由與它們的測試引用、meta 的路由清單、
   文件裡的網址；**state kind 與它們的物化一個都不動**（圖頁、成績單、首頁大盤同期與心跳在伺服端或物化端讀這些 kind）。
4. **過期文案：** 9A 交接的 NB-1（`alpha/providers/closure.py` 對 `mega_anchor` 的說明、`engine_b/todo_ledger.py` 對 `not_multiple` 的兩句；行號已位移，用 grep）；
   前端與短版裡還在講已退役做法的句子（例：把「自家三年百分位」說成主尺的說明字）。
5. `page_schema`（`briefing/analyst_view/page_schema.py` 與 `.meta.json` 的那一份）：`page_fill` 沒人讀之後，合約裡只留還有讀者的部分（例：前端 `blockTitle` 讀的塊名）；判斷不了就留著並記錄。

**怎麼驗**
- 每刪一項，STEP_RESULT 記「grep 到的讀者：無／有（留著）」。全套 pytest（背景、輸出寫檔、不並行物化）。
- 全量重物化＋重啟 serve；四種頁各 dump-dom 一次確認沒有哪一塊變成空白或「undefined」。
- **再量一次（與 9C.1 的基準同一個量法）：** 四種頁長度、artifact 檔數與總位元組、各鍵體積、`13_materialize` 秒數（本機一次；真排程那一次等隔天、寫進 9C.7）。
- `python -m webapp verify` 全過；`python -m webapp status` 的 kind 清單與拆之前相比只多不少（多的是健康度條那一個）。

**L11-6 第④問：** 最先壞的是 APP 以外的讀者——心跳與待做清單若有哪一格讀 `analyst_view/*.json` 的某個鍵，刪了之後它會靜默變成 0 或缺席。
刪之前對 `crons/`、`engine_b/` grep 每一個鍵名；刪之後跑一次心跳（不發送）與前一天逐行比，差異只准是 9C.5 預期的那幾行。

### Step 9C.7｜結案

全套 `pytest`（背景跑、輸出寫檔、另印 `pytest_exit`）、`python -m audit invariants`、`python scripts/retired_mechanism_grep.py`（0／0／0）、
`tests/test_webapp_request_path.py` 單獨再跑一次、四種頁的手機自檢彙總表、隔天真排程的 `13_materialize` 與 `18b_materialize_daily` 秒數；結案 R2（§4）；
`docs/ARCHITECTURE.md` 更新 §6.12（個股頁的新排法、頂端價格格）、§6.16「還沒做的」、APP 一節的路由與 kind 清單；`docs/OPERATIONS.md` 補齊各 Step 的
sandbox impact review 與「價格來源」那一行怎麼讀；寫 `docs/reports/2026-12-XX-phase9c-closeout.md`，其中必含：
前後對照表（長度、體積、秒數）、使用者兩次讀後定的事、沒刪成的鍵與原因、`view` 面板的量測（交 9D）、「圖上還沒有的層」回填清單（交 9D 的閉環）、
K 線沒做的原因與做的前提（本機要先有開高低）。更新 `plans/README.md` 與 ROADMAP。**結案後停，不開 9D。**

---

## 2. 驗收數的是哪一層

| 驗收 | 哪一層 |
|---|---|
| request path 四種證明、`FORBIDDEN_RUNTIME_MODULES` 不縮、retired grep 0／0／0、全套 pytest、invariants、手機 390px 自檢三個數全 0 | 機制 |
| 頁面長度、artifact 體積、每日物化秒數的前後對照（**只印、不設門檻**；物化秒數的目標 180 秒內沒到就逐段列出剩下花在哪，不為了過線砍功能） | 機制（量測） |
| 快篩每檔每格有值或宣告缺席；卡三種狀態各有各的字 | 機制（缺席語意），不是 filter 通過數 |
| 「三條線卡該改版」落地當天的張數與之後的變化 | 待做清單的常駐計數器（等待與待做 registry） |
| 「圖上還沒有的層」回填標了幾筆、哪幾層 | lead registry（pq1） |
| 每日頁兩個新區塊唯讀呈現；短版 ③ 與首頁「還沒選」名單一一對上 | 機制＋等待與待做 registry |
| 使用者讀過兩次；卡在故事頁的位置定版 | 人工 checkpoint |

**不當驗收的：**「首頁少了幾檔」「幾檔有卡」「健康度條幾條是正的」——第一個是版面不是認知，後兩個是 filter 通過數或把觀測當判定。

## 3. 已知陷阱（2026-12-08／09 實查）

1. **request path 碰不到資料庫：** `sqlite3` 在禁用清單。切區間（三個月／一年／三年）只能切 artifact 裡已有的陣列，不能到請求時才去查。
2. **本機日線 `price_history`：** 只有收盤（`close_raw`、`close_adjusted`），沒有開高低，所以這次沒有 K 線；12-08 有 233 檔、最早 2023-08-31，
   當時 138 檔個股 artifact 全部涵蓋，但每檔最後一根的日期不一（118 檔 12-07、114 檔 12-04、1 檔 11-04）。本機沒有 `daily_bars` 這張表（9A 交接寫錯，9B 已更正）。
3. **兩個收盤欄各有用途（L12）：** 畫線與漲跌用還原收盤，現價印原始收盤；除權息日兩者不同。頁上只留一個現價（原本頁首小字那一個要併掉）。
4. **卡與快篩自己帶現價日期：** 來源是 Engine C 的快照，和頂端價格格可能差一天——各印各的日期，不要為了對齊去改 9B 的口徑。
5. **前端不用 `innerHTML`：** 卡的片段要走故事片段同一條白名單重建；白名單只有 `alpha.narrative.story_page` 那一份，前端讀 `.meta.json`。
   SVG 命名空間用既有的 `SVG_NS`，不另宣告（2026-10-08 撞名整頁空白、測試全綠）。
6. **看整頁與量長度：** 本機有 node、沒有 playwright。headless Edge 開偵錯埠（`--headless=new --remote-debugging-port=9333 --user-data-dir=<暫存>`），用 node 經偵錯埠
   設手機寬再量與截圖（私有區 `library/private/alpha/three_lines/tools/` 有現成腳本可參考）；`--window-size=390` 會切掉右邊，不要用。
   APP 擋 iframe。收尾只關命令列含 9333 或那個暫存資料夾的 msedge 行程。自檢用網址參數 `?selfcheck=1&w=390`（`&open=1` 把展開全打開再量）。
7. **契約升版：** 改 artifact 或 state 的 schema 版本後，要全量重物化並重啟長駐的 serve，否則舊 server 對新 artifact 回 503。全量物化要十幾到三十幾分鐘，
   背景跑、不包短 timeout；跑的時候不跑全套 pytest（request path 測試對私有區算摘要會假紅）。
8. **路由與 kind 是兩件事：** `tests/test_webapp_request_path.py::test_every_api_route_is_in_meta_and_walked_by_the_four_proofs` 會對路由清單；
   12-09 實查有 16 個檔提到那 5 條路由（測試 6 個檔、`docs/ARCHITECTURE.md`、`docs/OPERATIONS.md` 等）。`/api/v1/graph`、`/api/v1/report-card` 與首頁大盤同期
   在伺服端讀同名的 state kind——kind 不能動。
9. **Discord 與每日頁同一份字：** 改 `crons/daily_brief.py` 就是改推播。`notifications/publisher.py` 依 `### ` 切訊息，段落標題不要改。
10. **需求錨的設定不要動：** 讀圖會比整條需求錨鏈，改 `config/demand_anchor_series.json` 或錨的設定會讓讀圖大面積變 stale（12-04 試做過：34 份 stale、可開 47→24）。
    這次只改「同一份序列放在哪裡」。
11. **圖頁的公司晶片會連到個股頁：** 大買家不產頁之後，點到它要印「這是大買家，只在首頁健康度條觀測」，不是「讀不到判讀」。
12. **禁詞**（`scripts/retired_mechanism_grep.py`）：清單見 9B plan §3 第 1 條；新程式裡表示一組候選不要用「籃子」那個詞，反推相關的鍵名沿用 9B 的
    `asked_net_income`／`asked_net_margin`。
13. **Windows：** 暫存 `.py` 用寫檔工具寫、不帶 BOM；改既有檔沿用原換行（`read_text`＋`write_text` 會把 LF 寫成 CRLF）；子行程用 `sys.executable`；
    命令裡不寫 `python -`、heredoc 裡不放程式碼；commit 訊息寫成檔再 `git commit -F`；停全套 pytest 要殺 pytest 的 python 行程（不要碰 serve 與別的專案的行程）。
14. **排程 drain 與互動 session 搶同一棵樹：** daily 收工後它自己起來，會改 `config/company_identity.json`、`library/raw/` 等；`writer_guard check` 不過就等。
15. **物化不是從此零連外：** 首頁「大盤同期」（`webapp.materialize.home_benchmarks`）每輪仍連外抓一次指數，不在這次範圍；本機沒有列的個股也會退回連外。
    量秒數時把「價格來源」那一行一起記下來，才分得出慢在哪。

## 4. 結案 R2 `WORK_REQUEST`

```text
WORK_REQUEST（R2 — Phase 9C 結案審查）
Target: docs/plans/2026-12-09-001-feat-phase9c-app-declutter-plan.md 與 Phase 9C 全部 commits
Claimed acceptance:
  1. request path 四種證明全綠；FORBIDDEN_RUNTIME_MODULES 沒有縮；新 state kind 與新 artifact 欄位都被四種證明走到
  2. 個股頁頂端的現價、日期、單位、當日漲跌都在物化時算好；前端不另算；價格不進新鮮度身分
  3. 首頁與快篩沒有任何排序、總分、判定欄、燈；健康度條只印數
  4. 卡與快篩每天用當天價重算後放進 artifact；帳沒有多存任何價格或算好的線；三種卡狀態各有各的字
  5. 假設檔營收倍率規則擋得到錯一級的 scale；帳上現有假設檔全部照過
  6. 短版 ③ 變短之前，APP 首頁已印得出「這一版還沒選」，兩邊名單一一對上
  7. 每日頁兩個新區塊唯讀、零 LLM；未開層線索沒有鑄任何 pq2 編號
  8. 拆掉的鍵與路由都沒有 APP 以外的讀者；state kind 一個都沒少；心跳除了預期的幾行以外逐行相同
  9. 手機 390px 自檢四種頁三個數全 0；全套 pytest、audit invariants 全綠；retired grep 0/0/0 且 keep-list 沒有為本 Phase 新增條目
 10. 排程會跑的每一處改動都有 sandbox impact review，沒有新增 broad permission
Do not trust: 上面宣稱皆為待驗證，不是事實
Task: 直接讀 repo 與 diff，自己跑可證偽的檢查，回 REVIEW（GO / CONDITIONAL_GO / NO_GO）
Boundaries: 嚴格唯讀——不改 code、不 commit、不寫任何帳本、不核准 pq2、不入圖、不動 thesis
```
