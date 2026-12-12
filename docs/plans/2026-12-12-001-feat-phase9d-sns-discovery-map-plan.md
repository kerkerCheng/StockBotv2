---
date: 2026-12-12
topic: phase9d-sns-discovery-map
status: active
derived_from: docs/ROADMAP.md（Phase 9D，A16 修訂）、docs/brainstorms/2026-12-07-sns-radar-decompose-loop.md（定案精神）、docs/reports/2026-12-10-phase9c-closeout.md §5（交接 9D）、docs/plans/2026-12-10-001-feat-phase9e-daily-drain-automation-plan.md（並行邊界）
---

# Phase 9D：SNS 發現地圖、找帳號、缺層閉環與大掃除（給執行模型的完整 plan）

> **登記狀態：active（2026-12-12 入庫）。** 使用者 2026-12-12 同意在 9E 影子等待期間提前開 9D：對照表主表唯一的 active 是本 plan；
> 9E 移到 `plans/README.md` 第二張表並行，12-26 起由使用者指名續跑（`/phase-run docs/plans/2026-12-10-001-feat-phase9e-daily-drain-automation-plan.md`）。
>
> **執行者：便宜模型即可，全程走 `skills/development-flow/SKILL.md`（Z1 以上預設 R1）；進度表「執行者」欄寫強模型的 Step 交回強模型。**
> **開工前必讀（順序）：** `AGENTS.md` 全文（特別是「消費契約」的量測那幾條、「授權與決策」、「協作與邊界」）→ `docs/ROADMAP.md` Phase 9D 列
> → `docs/brainstorms/2026-12-07-sns-radar-decompose-loop.md` 全文 → 本 plan → `docs/reports/2026-12-10-phase9c-closeout.md` §5
> → 9E plan 的 §0（不可越線）與 §0.5 進度表（知道哪些東西正在被影子量）。
> **每個 Step 交回 `HUMAN SUMMARY` ＋ 八欄；Acceptance status 每個數字註明數的是哪一層，不得出現「幾檔通過某個 filter」型驗收（G10）。**
>
> **一句話目標：** SNS 從「一則一則被查證的線索」變成「指路的人」——每個來源人指過哪些層與技術岔路、哪些圖上還沒有、
> 一手文件後來證實了沒、早了幾天；缺層提案與做深的挑選引用它；找新帳號從「早而且對」倒著找。順手清死碼、瘦三個 skill。

---

## 0.1 定案紀錄（使用者 2026-12-12 作答）

**提前開與邊界（`/phase-plan` 的參數，使用者原話）：**「9D。使用者 12-12 同意提前開（9E 影子等待中，檢查點 A 最早 12-26、B 最早 2027-01-09）。
邊界：2027-01-09 前不改預篩（prompt、選配對）、判定佇列與判定命令、research-drain 判等待段、線索分流 ⑪f–⑪i；② 的舊層休眠與汰換帳號排在 9E.10 之後，
或明寫切段量。對照表：9D 進主表 active，9E 移並行表、12-26 由使用者指名續跑。」

**重心（寫 plan 的 session 先列了十題細節，使用者回）：**「其實你講得有點太細，我可能也只能照你建議。不過可不可以從更high level講一下我們9d要做到啥 是解決啥?
我只知道是深挖SNS，但範圍呢?(X,reddit,搜尋,股癌?) path finding應該是說 我知道SNS可能不算一手，但他們確實很多內線或科技新finding，那邊應該是真的alpha來源吧?
就像之前很多人針對aleabitoreddit做一堆推文整理情緒分析個股推薦整理的各種分析一樣，那邊深挖出來的東西，讓我們決定深挖哪裡，勝率是否會更高?」

**範圍與找帳號：**「Reddit、股癌可以記下來 最後應該只是串APIor串別人的整理而已(應該都有很多筆記整理) 然後還有一個 帳號我們怎麼找?
之前可能是我手動提供，但X API如果你稍微可以自由地用，你會怎麼用?」

**花費上限（對「一次性 20 美元加每月 30 美元」的報價）：**「壓低一點點好了10 / 15，剩下OK」

| 點 | 定案 |
|---|---|
| 重心 | **發現地圖＋用它決定挖哪裡。** 命中率只是地圖上的一欄。取的是來源人的 finding（技術與供應鏈的事實），不是他的推薦、情緒、喊完漲多少 |
| Path Finder | 最早點出「圖上還沒有的層」的來源；發現率＝他最早點名的層裡，後來拆了或入圖的比例（分母讀缺層那本帳） |
| 「照它挖勝率會不會更高」 | **現在沒有量、所以不知道**——9D 要做出能回答這題的尺：地圖的開獎欄＋追蹤表照「最早提到它的管道」分組的一張小表（只印、樣本數照印） |
| 範圍 | **X**：做（現有五個帳號＋找新帳號）。**搜尋（雷達）**：做，補繁中。**Reddit、股癌**：記下，排最後一段——只串 API 或別人整理好的筆記，不自己轉逐字稿；使用者手動丟的照舊收 |
| 找帳號 | 從答案倒著找（主力）、從缺口找、順藤摸瓜、候選先影子試用；**不看追蹤數、讚數、情緒、喊完漲多少** |
| X API 上限 | **找帳號另計：一次性回推 10 美元、之後每月 15 美元，超過就停下問。** 每日抓取原本的每月 10 美元上限不變 |
| 1 分段 | 建置段現在做；舊層休眠、帳號汰換與轉正排在 9E.10 做完之後（最早 2027-01-09） |
| 2 一筆主張從哪來 | 純導出、不開新帳：等待指回線索、線索指回帳號，開獎＝那條等待被判觸及或到期。累積兩個月（2027-02-28）再看要不要另開主張帳 |
| 3 來源人 | 只算 X 帳號（有 handle、可機械歸屬）；其他來源在地圖的「層」那一邊照列，不進人的統計 |
| 5 站隊、溫度計 | 這個 Phase 不做。ROADMAP 旁支一列；某領域開獎滿 10 筆或 2027-03-31（先到的那個）重問 |
| 6 汰換誰決定 | 系統只印成績單與提名單；換誰補誰由使用者一季定一次（pq2） |
| 7 缺層提案 | 過門檻才鑄 pq2 進「待你決定」、同時最多 2 題；門檻＝同一層被 2 個以上不同來源點名，或有一則買方一手的資本承諾；沒過的在每日頁只計數 |
| 8 舊層休眠 | 程式提名、使用者一句話定。條件＝讀圖判換得掉、且沒有可開或已持有的敘事押它。休眠只退出雷達輪替與主動搜尋；等待照舊在、新文件照舊叫得醒；已持有的反證永不休眠；新線索點名就列回來重問 |
| 9 私有區暫存 | 打包進私有備份再刪 |
| 10 執行期間 R2 | 六條 trigger 命中的 R2 **常規 opt-in** |

**沒有拿去問、照既有規則直接定的（使用者讀到不同意就改這一段，執行者不自己改）：**

1. **「重心」那一題視為同意。** 寫 plan 的 session 問了「重心改成發現地圖對嗎」，使用者沒有反對、接著問找帳號——照同意寫。
2. **10／15 美元是「找帳號」這個新用途的上限，不含每日抓取。** 他的數字回的是找帳號的報價；每日抓取 10、11、12 月實際花 4.19、7.79、3.05（到 12 日）美元，另有自己的 10 美元月上限。
3. **9E 邊界的到期寫成「9E.10 標 ✅ 為止，最早 2027-01-09」**，不是日曆日：影子樣本不夠會延長（9E 不可越線第 3 條），邊界跟著延。
4. **雷達補繁中現在做**（它不在使用者列的邊界裡），落地日寫進 OPERATIONS「兩個影子怎麼讀」當切點——雷達線索是線索分流影子的樣本之一，9E.9 的量測要分得出改版前後。
5. **找帳號的判讀（那則貼文是不是真的先講了那件事）由強模型在互動 session 逐則讀原句**；機制（搜尋、記帳、上限）零 LLM。本 Phase 不新增任何無人值守的 LLM 步驟。
6. **地圖不排名、不合成分數**（G1）：人照代號字母序、層照第一次被指到的日子；樣本不到 5 筆不印比例與中位數（AGENTS：樣本不足時量到的是倖存者）。
7. **執行期間已知會命中 R2 三次：** 9D.4（新的憑證與付費路徑）、9D.5（新的 pq2 寫入路徑）、結案（含私有暫存刪除前的清單審查——刪除是 destructive write，排在結案 R2 審過之後才真的刪）。
   寫 plan 前對使用者說的三次裡有一次寫成「成績單的新契約」——它不在六條 trigger 內，走 R1。
8. **`thesis/` 的 coherent_cpo 現在是 active**（`thesis/lifecycle.json`，下次核查 2027-02-12）。ROADMAP 寫的「歸檔」是 thesis lifecycle 的動作——
   執行者只準備 exact proposal 與對照表、鑄 pq2、掛號後接著做下一件；`go` 之前 `thesis/` 一個位元組都不動。
9. **「日曆母體只列有頁的檔」那一句不上畫面**（9C 交接 §4 第 8 條）：使用者 12-09「給查核的連摺疊都不放」；維持 API 的 `note`。
10. **12-26 起兩份 plan 不同時寫主樹：** 使用者指名 9E 續跑時，9D 的執行者先把手上的 Step 做到 commit、放鎖。9E.9、9E.10 有日期，優先。

## 0.2 這個 Phase 是什麼、不是什麼

**現況：** SNS 在系統裡只是一則一則被查證的線索——進來、分類、追源、九成五丟掉。沒有任何一處把它彙整成「這個人一直在指哪一層、後來成真了沒」，
所以它幫不上「下一個該挖哪裡」；那件事現在幾乎全靠使用者點名（近 30 天入圖 30 筆裡，21 筆來自點名或拆層）。雷達試驗那 48 件「別的管道更早」的大事裡，X 最早的占 31 件——
「快」有證據，「照它挖會更準」沒有量過。舊的帳號計分表量的是喊完之後的股價，12-06 已退役（測錯方向）。

**是什麼：**
- **發現地圖**：把已經在帳上的東西（線索、等待、缺層帳、入圖紀錄）導出成「來源人 × 層」的對照，可重建、不是新的 authority。
- **用它決定挖哪裡**：缺層提案附「誰最早指的、他在這個領域的紀錄」；做深挑選的理由句可以引用地圖的一列。
- **找帳號**：X API 在上限內自由用——從一手已證實的事倒著找誰先講。
- **缺層閉環**：過門檻才鑄號、拆完有終局、舊層可以休眠（L15：放行與收緊同時發生）。
- **大掃除**：半退役死碼、9C 交接小項、三個 skill 瘦身。

**不是什麼：**
- **不是情緒分析、不是個股推薦整理、不量股價。** 地圖與成績單不讀任何價格欄。
- **不是證據來源。** SNS 貼文、地圖、提名單一個字都不進圖、不提高任何 evidence tier；入圖照舊要一手與 L8。
- **不是排序。** 沒有跨人或跨層的總分與名次；地圖不 gate、不濾任何線索（triage 與線索分流不讀它）。
- **不是首選機制。** 「該挖哪裡」是挑研究對象；「該買誰」仍是人讀敘事的判斷。
- **不改 9E 正在影子量的任何東西**（§0 第 1 條）。
- **這個 Phase 不做：** 技術岔路站隊、擁擠度溫度計（延後，§0.1 第 5 點）；另開主張帳（先量兩個月）；Reddit 與股癌的自動抓取（最後一段只做來源調查，選了才接）。

**新詞（各自在落地的那個 Step 寫進 `CONCEPTS.md`）**
- **發現地圖**：一列＝一個來源人 × 一層。欄位：第一次指到的日子、指過幾則、那一層圖上有沒有（或缺層的去向）、開獎、早於一手幾天、我們挖了沒。
- **開獎**：他指的事有沒有被一手文件證實。封閉四值——已證實／到期未證實／還在等／沒掛等待。
- **Path Finder／發現率**：見 §0.1。
- **倒著找**：從一手已證實的事出發，搜一手文件日期之前誰先講。
- **影子試用**：候選帳號只抓、不進每日線索流；看一段時間他在地圖上長什麼樣，再由使用者決定收不收。
- **提名單**：候選帳號的清單，每個附「哪幾件事他先講、早幾天、原句、從哪條路找到」。
- **缺層的門檻**：一層要浮成拆層提案的最低證據（§0.1 第 7 點）。
- **休眠**：一層退出雷達每日輪替與主動搜尋；等待與圖上的知識照舊。

## 0.3 寫 plan 時量到的（2026-12-12 快照；唯讀探針，執行者在 9D.1 用自己的腳本重量一次當基準）

| 觀察 | 數字 |
|---|---|
| X 五個帳號近 90 天：線索則數 → 入圖 | carrioresearch 1,493 → 21；aleabitoreddit 269 → 5；jukan05 589 → 1；dnystedt 508 → 1；vikramskr 189 → 0（174 則 triage 沒過） |
| 等待 4,369 條裡，`wake_lead` 指得回 X 線索的 | 263 條（aleabitoreddit 123、carrioresearch 94、jukan05 27、dnystedt 18、vikramskr 1）；**判過觸及的 2 條** |
| X 線索帶 `refs.primary_url`（追到一手）的 | aleabitoreddit 72、carrioresearch 26、dnystedt 7、jukan05 5 |
| 已抓的 3,530 則貼文純文字裡提到的別的帳號 | 148 個；被我們兩個以上帳號提過的 9 個（前幾名混著名人帳號）——順藤摸瓜靠純文字太薄，要 API 的引用結構 |
| 缺層帳（9C.5） | 決定過 29 層：拆 17、不拆 12；等你說 1 層；拆的 17 層各一則研究題：**16 停放、1 入圖**——拆了之後沒有終局，那 16 層會一直掛在「已排研究」 |
| 雷達（方向來源 §一，12-02～12-05） | 每天 36 次搜尋裡中文 6–7 次；法說那幾題連續全用英文；12-02 穎崴／旺矽與正文法說漏接 |
| X 每日抓取花費 | 10 月 4.19、11 月 7.79、12 月（到 12 日）3.05 美元；月上限 10（`crons/harvest_config.json`） |
| 死碼 | `library/private/tmp_*` 660 個、125 MB；`scripts/repricing_check.py` 除 retired grep 的 keep-list 外 0 參照；`alpha/legacy_axes.py` 只剩 `alpha/__init__` 匯出、一支腳本、測試在用；`engine_b/account_scorecard.py` 757 行只剩測試 import；`alpha/gap_closure.py` **有活讀者**（`briefing/alpha_view/builder.py`、`briefing/analyst_view/compose.py`、`scripts/outcome_if_settled_today.py`）；`decision_lab/` 3,548 行（`store.py` 2,853），40 個非測試檔提到它（多數是註記與唯讀入口） |
| skill 行數 | `daily-brief` 856、`alpha-status` 313、`investment-research` 299 |

**這些數回答不了的：** 入圖數會隨我們多讀一份文件而上升（它也在量研究量）；263 條裡只有 2 條開獎，地圖第一版的「證實」欄會很空——那是事實，不補、不放寬開獎的定義。

## 0.4 ROADMAP 修訂 A16（五欄；本 plan 入庫的同一個 commit 改 ROADMAP 9D 列）

| 欄 | 內容 |
|---|---|
| **原 roadmap** | 9D 列四項：①主張對帳本（`source_person`＋`domain` 掛既有 watch，命中率、領先天數、Path Finder 發現率）上成績單頁，往下接技術岔路站隊與擁擠度溫度計，依實績汰換帳號；②缺層 → `decompose` 鑄號閉環＋防胖煞車＋雷達繁中；③死碼清理；④三個 skill 瘦身。前置寫「9E（結案後寫 plan）」 |
| **新觀察** | 使用者 12-12（§0.1）：SNS 的價值在 path finding——它不算一手，但那裡的新 finding 是 alpha 來源，要用它決定挖哪裡；問「勝率是否會更高」——現況沒有任何量測答得出來。同日實量（§0.3）：指得回 X 的等待 263 條、開獎 2 條；拆的 17 層研究完沒有終局。找帳號至今全靠使用者手動提供（5 個帳號，3 個是他點名加的）。9E 進入影子等待，檢查點最早 12-26 與 2027-01-09，中間沒有 9E 的事可做 |
| **proposed change** | ① 改成「發現地圖」：純導出（不加等待欄位、不開新帳），命中率是地圖的一欄；加一張「最早提到它的管道」分組的小表。站隊與溫度計移出本 Phase（旁支一列、有到期）。新增「找帳號」：X API 倒著找＋影子試用，一次性 10 美元、每月 15 美元。② 門檻、同時最多 2 題、拆完的終局寫明；休眠與帳號汰換排在 9E.10 之後。加第 ⑤ 項 Reddit／股癌來源調查（最後一段）。前置改成「9E 影子等待期間並行；9E 邊界見 plan §0 第 1 條」 |
| **why** | 不改的話：執行者會照「掛欄位到既有 watch」去改等待 registry 的形狀——那正是 9E 影子正在量的東西；對帳本做成命中率排行，回答不了使用者要的「該挖哪裡」；站隊與溫度計會建在 2 筆開獎上（INV-5）；找帳號沒有落點 |
| **impact** | 9D 分兩段，中間有一次等待（等 9E.10）；會動排程會跑的東西（每日物化多一個旗標、daily 多一個每週才做事的零 LLM 步驟、待辦池同步多一個收集器、雷達的 prompt 與題目），各 Step 同一個 change 做 sandbox impact review；新增一條付費路徑（上限寫死、fail closed）。**不動 `AGENTS.md` 任何判準句**——「來源可信度以主張對帳本量…」那一句照舊成立（地圖的開獎欄就是它）；多一個字都先停下給五欄 |

## 0.5 核准狀態、續工方式、進度表

- **本 plan 已核准**（§0.1）。Z2 的 Step 不再停等核准；`AGENTS.md`「常規推進授權」照用——Verdict `GO` 且無待使用者決定事項就接下一個 Step。
- **會停下來的地方：** ①9D.9 結尾之後的 **9D.10（強模型做第一輪回推、使用者讀地圖與提名單——必停）**；②9D.10 之後進入等待（第二段要等 9E.10 標 ✅）；
  ③9D.11、9D.12、9D.13 各有一次使用者的決定（帳號季檢、休眠哪幾層、接不接 Reddit／股癌）；④六條停止條件。
- **撞到 pq2 gate 不停在編號上：** 9D.7 的 thesis 歸檔提案鑄號後接著做下一件。
- **執行期間六條 trigger 命中的 R2：常規 opt-in（開）。** 已知命中：**9D.4**（憑證與付費的新路徑）、**9D.5**（新的 pq2 寫入路徑）、**9D.14**（結案；含私有暫存刪除前的清單）。
  開 R2 前先跑 `python -m crons.llm_quota` 印週額度（不擋，只印）；R2 進行中不寫主樹；條件修正後的覆核開新的窄範圍審查者，只審修正的那個 commit。
- **每個 Step 一個 commit，訊息第一行寫 Step 編號；GO 就 push**（push 前 `git ls-files library/private` 必為空）。進度表由執行者在該 Step 的 commit 把 `○` 改 `✅`。
- **同一 working tree 只讓一個 writer：** 開工 `& '.venv\Scripts\python.exe' scripts\writer_guard.py check --minutes <N>` → `acquire --minutes <N> --purpose "Phase 9D Step <編號>"`，
  收工（含中斷交棒）必跑 `release`；過夜先 `python scripts/wip_shelf.py park`。daily 避讓窗看 `check` 輸出的 `daily_window`；排程 drain 持鎖時等，不搶鎖。
- **動到排程會跑的東西的 Step**（9D.3、9D.4、9D.5、9D.6）：同一個 change 寫 sandbox impact review（`docs/OPERATIONS.md` 既有的五步寫法），不新增任何 broad permission；
  改 daily 的步驟或命令字串後跑 `python scripts/register_daily_task.py`（先 dry-run，再 `--apply`），`tests/test_daily_task.py` 的步驟清單與時限加總一起改；
  **驗收等隔天真排程（L13）**，進度表留一格「真排程核對」。
- **改了 webapp 或物化過：** 重啟 8790 的 serve、驗 health `code.stale=false`；升 `STATE_SCHEMA_VERSIONS` 後先物化那個 kind 再重啟。

**續工指令：** `/phase-run`
（不能用 skill 時：「讀 `docs/plans/2026-12-12-001-feat-phase9d-sns-discovery-map-plan.md`，依 §0.5 進度表與 `git log --oneline -20` 從第一個未 ✅ 的 Step 接續，
走 `skills/development-flow/SKILL.md`，每步 commit＋push 並更新進度表，收工放鎖。」）

| Step | 內容 | 狀態 | 執行者 | Zoom／Review | commit |
|---|---|---|---|---|---|
| **9D.0** | 文件對齊：本 plan 入庫、ROADMAP A16、`plans/README.md`（9D 進主表、9E 移並行表）、9E plan 檔頭一行 | ✅ 2026-12-12 | 寫 plan 的 session | Z2／R1 | 本 plan 入庫的那個 commit |
| **9D.1** | 基準：用自己的唯讀腳本重量 §0.3、寫欄位對照表（兩條證實的路各從哪個欄位讀到一手與日期） | ✅ 2026-12-12（`docs/reports/2026-12-12-phase9d-baseline.md`；§6 一題待 9D.2 前定） | 便宜模型 | Z0／R0 | 訊息首行 9D.1 的那個 commit |
| **9D.2** | 發現地圖：純導出模組（來源人 × 層、開獎、早幾天、Path Finder） | ✅ 2026-12-12（`engine_b/discovery_map.py`；開獎五值見 §0.6 第 3 條） | 便宜模型 | Z2／R1 | 訊息首行 9D.2 的那個 commit |
| **9D.3** | 成績單頁接上地圖＋「最早提到它的管道」小表＋心跳一行與兩個到期提醒；拆 `account_scorecard` 殘骸 | ✅ 2026-12-12（真排程核對待 12-13 05:1x：⑬ 秒數、`discovery_map.json` 的 generated_at、短版段 5 那一行；偏差見 §0.6 第 6–8 條） | 便宜模型 | Z2／R1 | 訊息首行 9D.3 的那個 commit |
| **9D.4** | 找帳號的機制：X 搜尋函式、上限與記帳（fail closed）、倒著找／從缺口找／順藤摸瓜、候選帳與影子帳、daily 每週一步（先關著） | ✅ 2026-12-12（`engine_b/source_scout.py`；稽核 [1045]；真排程核對待 12-13 05:1x：①a 印「關著」、心跳段 1 那一行；偏差見 §0.6 第 9–12 條） | 便宜模型 | Z2／**R2** | 訊息首行 9D.4 的那個 commit |
| **9D.5** | 缺層閉環：過門檻才鑄 pq2（同時 ≤ 2）、提案引用地圖、每日頁沒過的只計數、拆完的終局、`system-decompose` 只養薄層 | ○ | 便宜模型 | Z2／**R2** | |
| **9D.6** | 雷達補繁中（法說題與輪替層帶中文、日文搜尋字；收據記語言） | ○ | 便宜模型 | Z1／R1 | |
| **9D.7** | 大掃除：死碼（讀者表先行）、`decision_lab/` 隔離、9C 交接小項、成績單抓價改讀本機、私有暫存**只打包不刪**、thesis 歸檔提案鑄 pq2 | ○ | 便宜模型 | Z2／R1 | |
| **9D.8** | 三個 skill 瘦身（規則逐條對位、一條不刪）＋ARCHITECTURE 對齊 | ○ | 便宜模型 | Z2／R1 | |
| **9D.9** | 建置段收尾：全套、invariants、retired grep、真排程核對、基準第二次 | ○ | 便宜模型 | R1 | |
| **9D.10** | 第一輪回推與提名單：電表核單價、倒著找（一次性 10 美元內）、逐則讀原句、出報告 → **使用者讀地圖與提名單（停）** → 進入等待 | ○ | 強模型＋使用者讀 | Z1／R1 | |
| **9D.11** | （9E.10 ✅ 之後，最早 2027-01-09）帳號季檢：成績單＋影子試用結果 → pq2 → 使用者定汰換與轉正 | ○ | 便宜模型＋使用者定 | Z1／R1 | |
| **9D.12** | （9E.10 ✅ 之後）舊層休眠：程式提名、使用者一句話定、退出雷達輪替與主動搜尋、新線索點名就重問 | ○ | 便宜模型＋使用者定 | Z2／R1 | |
| **9D.13** | （9E.10 ✅ 之後）Reddit／股癌：來源調查一頁 → 使用者選 → 選了才接 | ○ | 強模型＋使用者選 | Z1／R1 | |
| **9D.14** | 結案：全套 pytest、`audit invariants`、retired grep、結案 R2（審過才刪私有暫存）、closeout、ARCHITECTURE／OPERATIONS／CONCEPTS | ○ | 便宜模型 | **R2** | |

## 0.6 執行偏差紀錄（執行者填；每筆寫「plan 原文怎麼寫／實際怎麼做／為什麼」）

1. **（9D.1，2026-12-12）判定紀錄的家。** plan 原文（§1 9D.1、§3 第 2 條）：「判定紀錄有三個家（`judgments`、`judgment`、`wake_judgments`），三個都要數」。
   實際：實查有**第四個家**——T2 主動搜尋命中的判定 `poll.hits[].judged`（`engine_b/event_watch.py::judge_poll_hit`，觸及時附逐字 quote、等待叫醒成 `woken_by.kind=poll_hit`）；
   9D.1 照四個家數，9D.2 的開獎同樣讀四個。為什麼：plan 的意思是「每一個判定的家都要數」，漏一個就把 5 條觸及量成 2 條（基準報告 §1、§3.2）。
2. **（9D.1，2026-12-12）T2 命中的一手日期。** plan 原文沒寫這個家的日期從哪來。實際：它只有模型說的 `claimed_published_at`（`record_poll_hit` 註明是模型的話）——
   「早於一手幾天」照實記 `unknown`、另列「模型說的日期 N 筆」，不拿它算中位數。為什麼：§0 第 12 條（不拿非文件本身的日期冒充發布日）與 L18（標籤要指得回原文）；
   改用模型的日期要使用者說一聲。
3. **（9D.2，2026-12-12，使用者定）開獎由四值變五值。** plan 原文（§1 9D.2 第 3 點）：「開獎（封閉四值）：`confirmed`／`expired_unconfirmed`／`waiting`／`no_watch`」。
   9D.1 實量：指回 X 的 263 條等待裡 85 條收掉但沒有觸及（線索到終局而收 63、等到約定日期被叫回去重查 22），四值裝不下。
   使用者 12-12 選「日期到算到期、另開一值」：等到日期的算 `expired_unconfirmed`；線索到終局等其他原因收掉的另開 **`closed_unconfirmed`（收掉未證實）**，分開印。
   心跳那一行（9D.3）跟著多印「收掉未證實 c」。
4. **（9D.2，2026-12-12）路 ① 的判準與「被一手反駁」。** plan 原文只寫「線索自己追到一手（`refs.primary_url`、`trace_original_date`、`transitions`、`applied` 的入圖紀錄）」。
   實際：路 ① 成立＝`trace_status=original_obtained`（`skills/source-trace` 六種結果裡唯一「拿到原文」的終局）或 `status=applied`；`partial`、`tier_1_2_honest_passthrough` 不算。
   `trace_status=contradicts`（原文反駁線索）不是開獎值，另計 `refuted`、每人摘要照印。為什麼：plan 的開獎字彙沒有「被反駁」，塞進任何一值都會讓那一格承載兩件事（L12）；
   不印又是靜默丟（INV-3）。一手發布日的來源多一條：圖上 SourceDoc 的 `published_at`（`refs.source_doc` 或網址對到），仍只認文件本身的日期。
5. **（9D.2，2026-12-12）多層貼文的證實照實標出。** plan 沒寫。實查：一則入圖的貼文對到 8 層以上時，每一層都成了 `confirmed`（aleabitoreddit 61 層裡 45 層證實，多半來自這種貼文）。
   不改開獎的定義，每一列多兩格：`confirmed_by.post_layers`（證實它的那則貼文對到幾層）、`confirmed_specific`（至少一則被證實的貼文只點這一層）；每人摘要印 `confirmed_rows_specific`。
   為什麼：「證實 45 層」讀起來像他對了 45 件事——修法層級是顯形（失敗仍會發生、但看得見）；根除要知道入圖包到底證實了哪一層，那得讀入圖包的 graph delta，資料不在線索上（L17-4）。
6. **（9D.3，2026-12-12）站隊提醒第一天就亮。** plan 原文（§1 9D.3 第 4 點）：「任一領域已證實滿 10 筆或 2027-03-31（先到的那個）起印」。
   實際：「筆」照**被證實的線索、每則在一個領域只算一次**數（一則對到同一領域好幾層不灌水；對到兩個領域各算一次；「未分組」不是領域）。真資料第一天六個領域都過 10：
   CPO 144、算力 149、記憶體 38、成熟／特殊製程 18、機器人 15、太空太陽能 12（CPO 990 則線索裡 144 則被證實）——所以 12-13 起心跳每天帶這一句。
   為了不恆亮（L14-4），設定多一個 plan 沒寫的鍵 `answered`（兩個提醒各一格，null 或日期）：使用者答了填日期就不再印。句子寫「被證實的**線索**滿 10 則」：
   同一行前面的「開獎：證實 94」數的是人 × 層，兩個數不共用一個字（L12）。另一種數法（只數讓一列成立的那一則）CPO 26、算力 22，同樣過 10，結論不變。
7. **（9D.3，2026-12-12）小表的形狀。** plan 原文（§1 9D.3 第 2 點）只寫「照追蹤表每一檔的『最早提到它的管道』分組」。實際：paper 與 history 兩條線各一張；
   live 一列、報酬欄形狀不同，不分組（artifact 的 `skipped` 照說）；「樣本不足」照**量得到報酬的檔數**判（不是組的檔數：X 組 54 檔裡 53 檔量得到）；
   power-law 三量直接用追蹤表同一支 `power_law_aggregate`，只拿掉 `known_biases`（追蹤表已印，同一頁不印兩次）。
8. **（9D.3，2026-12-12）心跳段名與舊測試。** 段 5 的標題由「帳號計分表」改「誰在指路」（plan 沒寫；舊名指向已拆的模組）。拆 `tests/test_account_scorecard.py` 時，
   它守著的兩組與計分表無關的斷言（來源登記字彙 7 條、X 每月花費上限 4 條）**搬走、不刪**：`tests/test_signal_source_registry.py`、`tests/test_x_harvest.py`，斷言逐字不變。
   `skills/daily-brief` Step 7 的 materialize 那一串順手補上 9C.4 漏掉的 `--buyer-health`（它寫「與 ⑬ 同一串」卻少一個旗標，L17 當下修）。
9. **（9D.4，2026-12-12）計價與搜尋的實際形狀。** plan 原文（§1 9D.4 第 2–4 點）：單價「讀一則、每位作者、一次計數」、最壞＝「`max_posts_per_query` × 單價＋作者數上限 × 單價」。
   實際（開工先讀 docs.x.com，12-12）：讀一則 0.005、每位作者 0.010、**全歷史計數按請求收 0.010 且每 31 天一頁**——90 天窗最壞 3 次請求，最壞＝頁數 × 單價；
   同一 UTC 日同一資源只收一次、失敗的請求不收（帳照最壞記，寧可上限早擋）。搜尋用 `sort_order=relevancy`、一頁不翻；順藤摸瓜的最壞放到 3n 則＋3n 位
   （一則可以同時是回覆又引用）。每兩次請求之間等 1.1 秒（全歷史搜尋限 1 次／秒）。單價仍標 `unit_prices_verified=false`，9D.10 用電表（`/2/usage/tweets`）核。
   設定多一個 plan 沒寫的鍵 `query_forbidden_terms`（只放通用字；公開 repo 不放人名與信箱）。harvest 的 UA 沒改（plan §0 管的是新的對外請求；舊 UA 帶專案名留作非阻斷債）。
10. **（9D.4，2026-12-12）「上次之後新證實的事件」怎麼數。** plan 原文：每週那一步「同一次順便對上次之後新證實的事件倒著找」。
   實際：＝上一次每週那一步**還沒看過的事件**（`state.json` 記看過的事件 id）——一手日期舊、這週才入圖的也算新；第一次跑沒有上一次，只取一手發布日在最近 14 天內的
   （舊的歸 9D.10 的一次性回推，不吃每月那一桶）。被上限擋下的那一週不記看過、下週同一批重來（查完的由帳去重）。
11. **（9D.4，2026-12-12）一手日期多一條路、查詢字去括號。** plan 原文：一手發布日讀不到的事件跳過並計數；查詢字＝英文節點名＋中文標籤＋公司寫法。
   乾跑真資料：已入圖線索 231 則裡 **192 則讀不到一手日期**——它們的一手都在入圖包的文件清單（`document_manifest`），不在線索的 refs 上。
   實際：經入圖包文件清單對到圖上 SourceDoc 的 `published_at`，**清單裡每一份都有日期、而且同一天才用**（184 則走得到，其中 89 則日期不一——一包裡有 2023 年報與 2026 新聞時，
   哪一份證實這一則是判斷，不由程式挑，另計 `admitted_lead_primary_date_ambiguous`）。這條路住發現地圖同一支（`_route1_primary`），所以地圖的「早於一手已知」也跟著從 89 則變 112 則。
   事件 97 → 285 件。另：節點名常帶括號說明（「Indium Phosphide (InP) epitaxial wafer (laser and photodetector epi)」），整串當精確片語幾乎沒有人照打、計數 0 會被誤記成
   「沒有人先講」——改成去括號的本名＋括號裡的短寫法（不含空白、≤10 字）。**日期不一的 90 則怎麼挑留給 9D.10**（強模型＋使用者；選法例如「取包裡證實那一層的那份文件」要讀 graph delta）。
12. **（9D.4，2026-12-12）影子區還沒有畫面。** plan §1 9D.3 第 1 點寫「影子試用中的帳號另一小區（9D.4 之後才有資料，沒有就整區不印）」。實際：artifact 已帶 `shadow`
   區（沒有影子帳號＝空）、APP 頁還沒接——目前恆空，接畫面排在 9D.10 使用者選了影子帳號、`enabled` 改 true 的同一步（AGENTS：還沒有 APP 畫面的段落留在 Daily——它在那之前沒有內容）。

---

## 0. 不可越線（違反即 NO_GO）

1. **9E 正在影子量的東西一個字都不改，到 9E.10 標 ✅ 為止（最早 2027-01-09）。** 範圍（使用者 12-12 列的）：
   預篩（`crons/` 下預篩的 prompt 與 schema、`engine_b/event_watch.py` 裡選配對、標旗、歸位影子的路徑、`config/event_watch.json` 的 `settle`）；
   判定佇列與判定命令（`semantic-queue`、`wake-queue`、`judge`、`wake-judge` 與它們的輸出）；`skills/research-drain/SKILL.md` 的判等待段；
   線索分流（daily ⑪f–⑪i、`engine_b/lead_split.py`、`crons/lead_split_prompt.md`、`crons/lead_split_schema.json`、`config/daily_routine.json` 的 `lead_split`）。
   **母體也不動：** 不新增每日線索來源、不改現有五個帳號的抓取設定、不批次收掉或改寫等待、`todo sync` 既有步驟的順序不動（新收集器加在最後）。
   9E 自己的 Step（9E.9、9E.10）改這些檔不算越線——那是 9E 的執行者照 9E 的 plan 做。讀這些帳（唯讀）不算越線。
2. **四個人工 gate 零放寬。SNS 不是證據：** 貼文、地圖、提名單、影子帳一個字都不進圖、不寫 Engine C、不動 thesis、不提高任何 evidence tier；入圖照舊要一手與 L8。
3. **不排名、不合成分數、不出首選（G1）。** 地圖與提名單沒有跨人或跨層的總分與名次；固定順序（人照代號、層照日期）；樣本不到 5 筆不印比例與中位數。
   地圖不 gate、不濾：triage、線索分流、候選狀態、可開的起始門都不得讀它。
4. **不量股價。** 地圖、成績單「誰在指路」區塊、提名單不讀任何價格欄。「最早提到它的管道」小表只照抄追蹤表既有的三個量，不另算報酬。
5. **付費 fail closed。** 找帳號一次性 10 美元、每月 15 美元；每日抓取的每月 10 美元不變。每一次呼叫前先算最壞花費，超過就不送、記原因、心跳印；
   不得為了跑完調高上限（要調先停下問使用者確切數字）。**憑證只從環境變數讀，不落檔、不進 log、不進錯誤訊息。**
6. **對外請求不帶使用者信箱、姓名、專案名**；搜尋字只准技術字眼、層名、公司名。臨時抓取的 UA 用通用字串，不抄 repo 預設的。
7. **影子帳號的貼文不進 lead registry、不叫醒任何等待、不進 triage**，直到使用者在 9D.11 定轉正。
8. **`decompose` 選題永不常規授權。** 過門檻只鑄號，`go` 才登記研究題；同時開著 ≤ 2（和新需求錨的提案共用同一個上限）。提案為零就零——不為了非空放寬門檻。
9. **舊 Decision Store 的資料不動**（`library/private/decision_lab/decision_lab.db` 的 sha256 前後相同）；**thesis lifecycle 不經 pq2 不動。**
10. **刪除先備份、先查參照。** 私有區暫存在結案 R2 審過打包清單與參照檢查之前不刪。
11. **不靜默丟（INV-3）。** 日期讀不到、對不到層、沒過門檻、搜不到、被上限擋下、被拒收的，各自有數而且印得出來；「沒搜到」與「沒搜」不得同形。
12. **不得用登記日、抓取日冒充發布日（INV-6、L11-5）。** 早於一手的天數兩邊日期缺一就是「未知」，計數、不估。
13. **本 Phase 不新增無人值守的 LLM 步驟、不用子代理**（R2 審查者與 AGENTS 既有的三種研究側常規 opt-in 除外）。
14. **新 config 檔進 `.gitignore` 白名單**（`tests/test_config_tracking.py`）；`git ls-files library/private` 恆為空；測試一律用 `tmp_path`、不呼叫真的 API 與模型；
    `scripts/retired_mechanism_grep.py` 全程 `0／0／0`，keep-list 只准減、不准為本 Phase 新增。
15. **APP 的規矩照舊：** request path 不跑 LLM、不寫、不連外、不因 cache miss 重建；新畫面只印使用者會看的，查核欄位留在 artifact。

---

## 1. Step 規格

### Step 9D.1｜基準與欄位對照表（零花費、唯讀）

**改哪裡**
1. 私有區 `library/private/drain_review/<日期>/baseline_9d.py`（唯讀；9D.9 與結案用同一支再量）：重量 §0.3 每一個數，外加——近 7 天雷達收據每天的搜尋次數、其中文與日文次數、法說那四題各用了什麼語言的搜尋字；
   每日物化 ⑬ 各旗標的秒數（照 9C closeout §2 的量法）；缺層各處境的層數（`python -m engine_b.missing_layers list`）。
2. `docs/reports/<日期>-phase9d-baseline.md`：
   - **欄位對照表**——「一手證實」的兩條路各從哪個欄位讀到「是哪一份一手文件」與「它的發布日」：①線索自己追到一手（`refs.primary_url`、`refs.trace_original_date`、`transitions`、`applied` 的入圖紀錄）；
     ②它掛的等待之後被判觸及（`judgment`、`judgments`、`wake_judgments` 的 `touches` 與判的那一則線索的 `published_at`——判定紀錄有三個家，三個都要數）。每條路「讀得到日期／讀不到」各幾筆。
   - **圖上節點有沒有可機械讀的建立日**（「他指的時候圖上有沒有這一層」答不答得出來）：有就寫欄位，沒有就寫「未量」——9D.2 照這個結論決定那一欄印不印。
   - 追蹤表（`positions` artifact）每一檔能不能機械對到「lead registry 裡最早一則具名它的線索」：對得到幾檔、對不到幾檔與原因。

**怎麼驗：** 報告裡每個數附重跑的命令；§0.3 的 263、2、16／1 三個數要重現（不同就寫出差在哪——不是改 plan 的數，是找出量法差異）。數的是哪一層：lead registry、等待 registry、缺層帳、雷達收據。

**L11-6 第④問：** 最先錯的是把「讀不到日期」的列悄悄丟掉，讓「早幾天」只剩好看的樣本——對照表必須印出每條路讀不到的筆數。

### Step 9D.2｜發現地圖：純導出

**改哪裡**
1. 新模組 `engine_b/discovery_map.py`（純函式＋CLI `python -m engine_b.discovery_map build｜show --person <handle>｜line`）。**只讀帳、不寫任何 registry**；輸出是可重建的 dict（9D.3 物化成 state artifact）。
   讀：lead registry、等待 registry、缺層帳（`engine_b.missing_layers`）、影響對照（`engine_b.impact` 的 `load_context`、`impact`、`node_mentions`——名字比對只此一家，不另寫）、待辦池的入圖紀錄、`config/sector_anchors.json`。
2. **一列＝一個來源人 × 一層。** 來源人＝線索 `source` 是 `x:<handle>` 的那個 handle（9D.4 之後影子帳號走同一支、另一區）。
   一層＝圖上節點（影響對照的節點名命中或讀圖結構角度命中；樞紐實體帶來的連結照 `impact` 的規則只計數不展開），或缺層名（`refs.missing_layer_name`，鍵用 `missing_layers.layer_key`）。
3. **欄位**（每一列都帶得回 lead id 與 watch id，L18）：
   - 第一次指到（貼文 `published_at`）、指過幾則、最近一次；其中 triage 沒過的幾則（照樣算指過，分開數）。
   - 層的種類（封閉兩值 `graph_node`／`missing_layer`）；缺層的去向（封閉：`split`／`declined`／`closed`／`in_graph`／`ask`，讀缺層帳）；我們挖了沒（這一層有沒有現行讀圖、有沒有敘事押它）。
   - **開獎**（封閉四值）：`confirmed`（兩條路之一成立，記是哪一條、哪一份文件）／`expired_unconfirmed`（掛的等待到期、沒有任何觸及）／`waiting`／`no_watch`。
   - **早於一手幾天**＝一手文件發布日 − 貼文發布日；任一邊讀不到就是 `unknown`（計數）；負數照實印成「晚於一手」。
   - 領域＝那一層所屬的產業組（`config/sector_anchors.json`；多組各算一次，算不出來歸「未分組」並計數）。
4. **每人一列摘要**：貼文數、過 triage 的比例、指過幾層（其中圖上沒有的幾層）、開獎四個數、早於一手天數的中位數（已證實不到 5 筆印「樣本不足」）、
   Path Finder＝他最早點名的缺層 N 層、其中後來拆了或入圖 K 層。**「最早點名」照貼文發布日比，母體是所有登記過缺層名的線索（不限還在停放的）；最早的那一則不是 X 帳號時，那一層不算進任何人。**
5. **不做的**：不算任何跨人總分、不輸出排序鍵；`build` 的輸出裡人照 handle 字母序、層照第一次指到的日子新到舊。
6. 測試 `tests/test_discovery_map.py`（`tmp_path` 假帳）：兩條證實的路各一條、到期未證實、日期缺一邊、晚於一手、triage 沒過的照算、樞紐實體不展開、同一則被排回多次不重複算、
   Path Finder 的最早點名者不是 X 帳號、樣本不足不印中位數、輸出順序固定。**變異檢查**（測試必須紅）：拿 `first_seen` 冒充發布日、把 triage 沒過的丟掉不計數、樣本不足照印比例、照命中率排序、讀了任何價格欄。

**怎麼驗：** 測試全綠；真帳唯讀跑一次——263 條指得回 X 的等待與 2 條觸及要原樣出現在開獎欄；抽 10 列回帳逐筆對；缺層 29 層逐層列出最早點名者。
數的是哪一層：lead registry、等待 registry、缺層帳（地圖本身是它們的導出，不是新的一層）。

**L11-6 第④問：** 最先錯的是「層」的對照——節點名只有英文，夾中文公司名或中文層名的貼文對不到；`impact` 的 `language_gap` 計數要帶到地圖的摘要上（「有中日韓字而一層都沒對到的幾則」），
不得讓對不到的貼文看起來像「他沒指任何層」。第二個：同一件事兩條路都證實時只算一次開獎（先到的那一條）。

### Step 9D.3｜成績單頁接上地圖；管道別小表；心跳一行

**改哪裡**
1. `webapp/contracts.py::STATE_SCHEMA_VERSIONS` 新 kind `discovery_map`；`webapp/materialize.py` 新 `materialize_discovery_map`（旗標 `--discovery-map`；物化時呼叫 9D.2 的 `build`）；
   `crons/daily_task.py` ⑬ 的命令字串加這個旗標（**sandbox impact review**＋`register_daily_task.py`）。
2. `webapp/api.py` 成績單那一條回傳：`scorecard`／`scorecard_retired` 兩鍵換成地圖的摘要（讀 artifact；讀不到照既有的缺席寫法宣告 `absence_kind`，不印成空）。
   `webapp/static/app.js` 的 `renderScorecardRetired` 換成新區塊「誰在指路」：
   - 每人一行：代號、貼文數、指過幾層（其中圖上沒有的）、開獎（證實／到期未證實／還在等）、早幾天、Path Finder K／N。
   - 點開：他指過的層一層一行（層名、第一次指到、圖上有沒有或缺層去向、開獎、我們有沒有讀圖或敘事）。
   - 影子試用中的帳號另一小區（9D.4 之後才有資料，沒有就整區不印）。
   - **每份都一樣的警語不印**（使用者 12-07）；只在那一格樣本不足時印「樣本不足」。
3. **「最早提到它的管道」小表**（同一頁、地圖下面）：追蹤表每一檔對到 lead registry 裡最早一則具名它的線索，照來源家族分組（X／雷達／一手 feed／你點名／拆層／走圖／其他／對不到）；
   每組只印檔數與追蹤表既有的三個量（**讀 `positions` artifact、用追蹤表既有的函式分組重算，不另寫報酬算法、不讀價格**）；一組不到 5 檔只印檔數。表頭一句：「最早提到」不等於「因為它才挖」。
4. `crons/heartbeat.py::build_scorecard`（段 5）那句退役說明換成一行常駐計數：「發現地圖：N 人｜指過 L 層（圖上沒有 M）｜開獎：證實 k、到期未證實 m、還在等 w」。
   **兩個到期提醒由同一行帶**（INV-2）：2027-02-28 起印「**發現地圖滿兩個月，等你看要不要另開主張帳**」；任一領域已證實滿 10 筆或 2027-03-31（先到的那個）起印「**站隊與溫度計等你看要不要開**」。
   兩個日期與 10 這個數住設定（`config/daily_routine.json` 新段 `discovery_map`），不寫死在程式。
   `tests/test_heartbeat.py`、`tests/test_measurement_full_chain.py` 裡斷言「退役…Phase 9D」的那兩條改成斷言新行。
5. 拆殘骸：`engine_b/account_scorecard.py`、`tests/test_account_scorecard.py`（先把 `engine_b/signal_source_registry.py` 註解說「由它鎖住」的那個逐字斷言搬到 registry 自己的測試）、
   `tests/test_closing_bars.py` 兩處對它的 import、`alpha/providers/close_series.py` 的註解、`webapp/` 裡四處「待 Phase 9D 主張對帳本接手」的註解、retired grep keep-list 對應的條目（只減）。
6. 文件：`CONCEPTS.md`（發現地圖、開獎、Path Finder；「主張對帳本」那一條改寫成「地圖上的開獎欄」）、`docs/ARCHITECTURE.md`、`docs/OPERATIONS.md`、`skills/daily-brief/SKILL.md` 提到舊計分表的句子。
7. 測試：`tests/test_webapp_request_path.py` 的四種證明要走到新分支（9C 結案 R2 F1 的教訓：新讀取分支沒進夾具，證明就沒走到）；
   `tests/test_webapp_materialize.py`、成績單頁的測試、心跳兩個到期提醒各一條（日期前不印、日期後印）。

**怎麼驗：** 測試全綠；真資料物化＋重啟 serve（health `code.stale=false`）；無頭 Edge 手機寬 390 自檢 `overflow／overlaps／side_scroll` 全 0、dump-dom 掃 undefined／NaN；
隔天真排程 ⑬ 的秒數（9C 結案 231 秒；只印、不設門檻）與心跳那一行（L13）。數的是哪一層：追蹤表（管道別）、lead registry 與等待 registry（地圖）、機制（request path）。

**L11-6 第④問：** 最先壞的是長駐的舊 server 對新 artifact 回 503——升版後先物化再重啟。第二個：管道別小表的「對不到」如果很大（9D.1 已量），整張表的讀法就變了——對不到的檔數印在第一列，不藏在最後。

### Step 9D.4｜找帳號的機制（R2）

**改哪裡**
1. **稽核編號：** 鑄一個 `manual` 型 pq2 編號記這筆付費核准（標題寫明「找帳號：X API 一次性 10 美元、每月 15 美元；使用者 2026-12-12」），**受理時即 resolve，不請求 `go`**（AGENTS：使用者主動指示＝已授權，鑄號只為稽核）。
2. `crons/harvest_config.json` 新段 `x_scout`（驗證比照 `x_accounts.monthly_spend_cap_usd` 的 fail-closed 寫法，缺鍵即報錯）：
   `enabled`（預設 false）、`one_time_cap_usd` 10、`monthly_cap_usd` 15、`unit_prices`（讀一則、每位作者、一次計數——9D.10 用電表核過才填實值，之前用 `fetchers/x_api.py` 文件寫的 0.005 與保守估值）、
   `window_days_before_primary` 90、`max_posts_per_query` 20、`weekly_weekday`、`shadow_accounts`（空）、`gap_queries`（空；9D.10 填）。
3. `fetchers/x_api.py` 新增三支唯讀函式：全文搜尋（帶起訖時間）、計數、帶引用結構的貼文讀取。**開工先讀 X API 官方文件確認端點名、參數與計價方式**（2026-02 起改按用量計費，本 repo 只用過時間軸端點）；
   端點在現行方案不可用就 `SCOPE_ESCALATION`，不改用別的抓法。沿用既有的 `bearer_token()`（只讀環境變數）與錯誤處理；錯誤訊息不得含 token 與完整查詢網址。
4. 新模組 `engine_b/source_scout.py`＋CLI（`python -m engine_b.source_scout backfill｜gap｜trail｜weekly｜nominate｜spend`）：
   - **記帳**：每一次 API 呼叫追加一列到 `library/private/source_scout/runs.jsonl`（端點、查詢字的雜湊與原文、回幾則、算出的花費、記在哪一桶 `one_time`／`monthly`、時刻）。
     呼叫前算最壞花費（`max_posts_per_query` × 單價＋作者數上限 × 單價），該桶已花＋最壞 > 上限就不送、記 `budget_exhausted`。`spend` 子命令印兩桶的已花與上限。
   - **倒著找（`backfill`、`weekly` 共用）**：事件＝已入圖的入圖包與判過觸及的等待，由新到舊；一手文件發布日讀不到的事件跳過並計數。
     搜尋字機械產生：那一層的英文節點名＋中文標籤（`config/node_labels_zh.json`）＋事件具名公司的名冊寫法（最多 3 個）；時間窗＝一手發布日前 90 天到前 1 天。
     先計數（便宜）：0 就記一列「沒有人先講」（這也是資料）；大於 0 才讀，最多 `max_posts_per_query` 則。命中的貼文追加到 `candidates.jsonl`
     （handle、貼文 id 與發布日、原句、事件的編號、一手發布日、早幾天、從哪條路找到）。我們自己那五個帳號的命中照記（它同時在驗現有帳號）。
   - **從缺口找（`gap`）**：`gap_queries` 裡的字（層名的中、日、英寫法）搜近 90 天；命中的照記，另標一格 `has_checkable`（貼文含數字加單位或文件連結——**只標不濾**）。
   - **順藤摸瓜（`trail`）**：指定的帳號最近 N 則貼文的引用與回覆對象，照記。
   - **判讀欄**：`candidates.jsonl` 的每筆命中另由 `nominate --mark <id> yes｜partial｜no` 追加一列判讀（誰判的、何時）；**沒判過的不進提名單的計數**。
   - **提名單（`nominate`）**：每個候選帳號——判讀為 yes 的事件幾件、各早幾天、原句、從哪條路；「在 2 件以上不同事件早於一手」的列在前段，其餘只計數。段內照 handle 字母序，沒有分數。
   - **影子試用（`weekly`）**：`shadow_accounts` 裡的帳號每週拉一次新貼文到 `shadow_posts.jsonl`（**不呼叫 lead registry 的任何寫入端**）；同一次順便對上次之後新證實的事件倒著找。花費記 `monthly` 那一桶。
5. `engine_b/discovery_map.py`：影子帳號的貼文走同一套對照，輸出放 `shadow` 區，不混進正式帳號。
6. daily 新步驟（零 LLM、`kind` 不是 `llm`）：`python -m engine_b.source_scout weekly`，排在 `01_harvest` 之後；不是 `weekly_weekday` 那天、或 `enabled` 是 false 就印一行原因、exit 0。
   `tests/test_daily_task.py` 步驟清單與時限加總、`register_daily_task.py`、**sandbox impact review 五步**（新命令字首一個；對外主機是抓取本來就在用的那一台；憑證同一個環境變數；寫入只在 `library/private/source_scout/`）。
7. 心跳段 1 X 花費那一行下面多一行：「找帳號：本月 $a／15｜一次性回推 $b／10｜影子試用 N 個帳號｜上次每週那一步 MM-DD」；上限擋下時印「⚠ 已達上限、停下等你」。
8. `scripts/backup_private.py` 的涵蓋範圍確認包含 `library/private/source_scout/`（現行排除清單不含它——確認後寫進 sandbox review，不改備份程式）。
9. 測試 `tests/test_source_scout.py`（假的傳輸層，**不呼叫真的 API**）：上限兩桶各自 fail closed、最壞花費的算法、計數為 0 記「沒有人先講」、一手日期讀不到跳過並計數、
   影子貼文不進 lead registry（哨兵）、查詢字不含信箱樣式與設定裡的禁字、錯誤訊息不含 token、`enabled=false` 時每週那一步不送任何請求、提名單沒有分數欄且順序固定、沒判讀的不計數。
   **變異檢查**：超過上限照送、把影子貼文寫進 lead registry、`enabled=false` 照送、錯誤訊息帶 token、提名單照事件數排序。

**怎麼驗：** 測試全綠；變異全紅；**不花錢的真實冒煙**：`spend` 印兩桶 0、`weekly` 在 `enabled=false` 下印原因並 exit 0、`backfill --dry-run` 列出會搜的事件與搜尋字（不送）。
隔天真排程那一步的執行紀錄（L13）。數的是哪一層：機制（記帳與上限）；提名單與影子帳是私有區的 derived 檔，不是 authority。

**R2 的範圍：** 這一個 commit。重點：有沒有任何路徑讓花費超過上限還送得出去；憑證會不會落進檔案、log、錯誤訊息；查詢字能不能帶出私人資訊；影子貼文有沒有任何路進 lead registry、叫醒等待或進 triage；
daily 新步驟有沒有動到 9E 的任何步驟或它們的時限。

**L11-6 第④問：** 最先錯的是花費的算法——單價是抄來的，真的計價方式若是按請求而不是按回傳則數，算出來的會偏低、上限形同虛設。所以 9D.10 第一件事是用電表核；
核之前 `enabled` 保持 false，任何會花錢的子命令都要帶 `--confirm-unverified-prices` 才送，而且只有 9D.10 的探針會用它。

### Step 9D.5｜缺層閉環（R2）

**改哪裡**
1. `engine_b/missing_layers.py`：
   - **門檻**新函式（純函式）：一層的點名線索裡——①不同來源家族 ≥ 2（X 照 handle、雷達照網址的網域、一手 feed 照來源前綴加公司；同一個正規化網址只算一次），
     或②有一則 `source_class=primary`、而且是買方的資本承諾（MOPS 重訊的主旨類別屬於取得設備、取得不動產廠房那幾類——執行者讀 `engine_b.announcement_category` 的字彙後列出、寫進設定；
     其他市場的一手沒有機械分類，照①算）。回傳過了哪一條、憑哪幾則線索（L18）。
   - **拆完的終局**：`DECISIONS` 加一個值「不養」（封閉字彙擴充——照 `docs/solutions/architecture-patterns/closed-vocabulary-registry.md`，字彙、CLI、每日頁與短版的讀法、測試一起改）。
     一層的決定是「拆」、它指回的研究題**全部到終局而且沒有一則入圖或備包**時，程式追加一列「不養」（理由＝研究題的停放理由摘要＋lead id）。處境多一個值 `closed`；
     之後有新線索點名，照「不拆」的規則重問。層入圖的照舊自然消失。
2. `engine_b/decompose_proposals.py`：新增第二條鑄號的路「舊錨底下、圖上還沒有的子層」（現有 `breadth_check` 只放行全新需求錨，舊錨一律推給走圖，而圖上沒有節點時走圖也走不到——方向來源 §一第 2 點）。
   條件：層不在圖的節點快照裡、處境是 `ask` 或 `reask`、過了門檻。共用 `MAX_OPEN`（2）、`dropped_before`（drop 過的沒有新線索不重生）、冪等。
   提案的 hint 必含：過了哪一條門檻與那幾則線索的白話主詞、**誰最早指的與他在地圖上這個領域的紀錄**（讀 9D.2；樣本不足照實寫）、系統負擔（現在有讀圖的層數、在盯的等待條數、已排研究還沒到終局的層數）、
   `go`＝登記研究題進 pq1 並記「拆」（**不含入圖、不含 onboard、不含提高 evidence tier、不含 live**）、`drop`＝記「不拆」、新線索點名才重問。
3. `engine_b/todo.py` 的同步多一個收集器（**加在既有步驟最後，不動順序**）：①對每個過門檻的層呼叫上面那條路（滿 2 題就不鑄、計數）；②已 resolve 的拆層提案——`drop` 的追加「不拆」、`go` 的不代做研究（那是 research-drain 的事），只確認帳上有人接；
   ③「拆」而研究題全到終局的追加「不養」。三件都冪等。
4. `skills/research-drain/SKILL.md` **進攻段**（不是判等待段——那一段在邊界內）加一條：`go` 的拆層提案 → 照 `skills/system-decompose` Step 5 登記研究題＋`missing_layers split`。
   `skills/system-decompose/SKILL.md` 加「**只養薄層**」：研究地圖拆出的每個子層各有終局——推進（研究題或入圖包）或停在地圖（寫一句不養的理由）；不得整串全部登記成研究題。
5. `webapp/daily.py::missing_layer_block` 與 `crons/daily_brief.py` 短版 ③：過門檻而還沒鑄號（上限滿）的列名字；**沒過門檻的只印一個數**；「已排研究」的照舊；新處境 `closed` 併進「已說不拆／不養 N 層」那一句。
   `daily` kind 只多字不改結構就不升版。
6. 測試：門檻兩條各自成立與不成立、同網址只算一次、上限滿不鑄且計數、drop 之後不重生與新線索重問、三件收集器各自冪等、「不養」的追加與重問、每日頁沒過門檻的不列名。
   **變異檢查**：單一來源也鑄、上限不擋、drop 之後照鑄、研究題還沒全到終局就記不養、收集器重跑鑄出第二個號。

**怎麼驗：** 測試全綠；**用真帳的副本回放**（暫存副本，不寫真帳）：現在的 30 層——哪幾層過門檻、會鑄哪兩題、拆的 17 層裡哪幾層會被記「不養」，逐層列在 STEP_RESULT，執行者自己先讀一遍有沒有荒謬的；
隔天真排程（L13）：待辦池多出的編號、每日頁那一塊的字。數的是哪一層：待辦池、缺層帳、lead registry。

**R2 的範圍：** 這一個 commit。重點：有沒有任何路徑讓程式在使用者 `go` 之前登記研究題或動圖；`drop` 會不會換號重生；收集器對 9E 的 `todo sync` 步驟（等待比對、回補）有沒有任何副作用；
「不養」會不會把還有研究題在跑的層收掉。

**L11-6 第④問：** 最先壞的是「不同來源」算錯——同一則新聞被兩個 X 帳號轉述、再被雷達抓到一次，算成三個來源就單憑一則傳聞開案（方向來源的防胖第 1 條正是要擋這個）。
回放時把過門檻的每一層列出那幾則線索的網址與發布日，同一天同一事件的要人眼看得出來；看得出搬運而程式分不出的，記進 failure log，門檻不因此放寬或收緊（那是使用者的決定）。

### Step 9D.6｜雷達補繁中

**改哪裡**
1. `crons/radar_prompt.md`：「瓶頸供應鏈財報與法說」那幾題——每題至少一次用繁體中文搜尋字（台廠；例：「探針卡 法說會 交期」「測試 產能 法說」），區段裡有日廠的再加一次日文；
   `rotation_layers` 有中文標籤的層，那一次搜尋用中文或英文由它挑、但當天輪到的層裡至少三分之一要用中文。搜尋次數上限照實調（現行 36；調多少由執行者照題數算，prompt 裡那段沿革照寫）。
2. `engine_b/radar.py::build_request`：`rotation_layers` 每層多帶中文標籤（`config/node_labels_zh.json`）；`config/daily_routine.json` 的 `radar.timeout_minutes` 照次數同比例調，
   daily 時限加總與 `tests/test_daily_task.py` 一起改。
3. 收據（`radar_<日期>.json`）每一次搜尋記語言（機械判：含中日韓字與否、假名）；Discord ② 的小字與心跳多印「中文 n、日文 j／共 N 次」。
4. OPERATIONS「兩個影子怎麼讀」加一句：雷達 prompt 改版日（本 Step 落地日）是線索分流影子樣本的切點。sandbox impact review（prompt 與批次形狀變了、命令字串不變）。
5. 測試 `tests/test_radar.py`：批次帶中文標籤、收據記語言、次數上限與時限一致。

**怎麼驗：** 測試全綠；落地後連續 7 天真排程的收據——法說四題每題至少一次中文或日文搜尋字（基準：12-02～12-05 第 8–10 題全英文）、每天中文次數（基準 6–7／36；只印）。
數的是哪一層：雷達收據（機制的量測）；**不拿「雷達多收了幾則」當驗收**（那會隨多搜一次而上升）。

**L11-6 第④問：** 最先壞的是時限——多幾次搜尋讓這一步逾時、整步被丟，比沒改還糟；落地隔天先看這一步的秒數與有沒有 `unsent`。

### Step 9D.7｜大掃除

**做法（每一項都一樣）：先寫讀者表，再動手。** 照 9C.6：grep `alpha/`、`briefing/`、`webapp/`、`crons/`、`engine_b/`、`engine_c/`、`scripts/`、`skills/`、`tests/`、`config/`，
列出每個候選的活讀者；**沒有活讀者才刪，測試跟機制走（同一個 commit）**；有活讀者的留下並寫一句為什麼。讀者表放 `docs/reports/<日期>-phase9d-cleanup-readers.md`。

1. **死碼**：`scripts/repricing_check.py`、`alpha/legacy_axes.py`（連同 `alpha/__init__` 的匯出、`scripts/dualrun_axis_conversion.py`、它的測試、`scripts/verify_test_nonvacuity.py` 的對應條目）、
   `alpha/gap_closure.py`（**有活讀者**——只刪沒有呼叫端的函式，其餘留）；9C 交接的 alpha 純函式與 provider（`capture`、`revenue_mix`、`bet_share`、`event_reaction` 的產生端）。retired grep 的 keep-list 對應條目跟著減。
2. **`decision_lab/` 隔離凍結**：新增一條 import 邊界測試——只有讀者表列出的那幾個檔可以 import 它（允許清單寫在測試裡），它自己不得 import `alpha`、`briefing`、`webapp`。
   `decision_lab/` 裡沒有任何呼叫端（含測試）的模組與函式刪掉；**`store.py` 的讀取路徑一行不改**。動手前後各算一次 `library/private/decision_lab/decision_lab.db` 的 sha256，必須相同。
3. **9C 交接小項**（closeout §5）：個股 artifact 的 `view` 裡前端 0 提到的面板（`three_questions`、`fundamental` 與其餘 0 提到的）照讀者表拆；`/api/v1/stocks` 的 `stocks`、`groups`、`view_counters`
   （前端不讀、測試守 API 合約——合約測試守的那兩件事（讀不到的說法、組的字彙）搬到還活著的鍵上再拆，搬不了就留）；「近一年」兩個 owner 收成一個函式；
   卡 ② 那一句含現價算出的倍數、會流進候選板新鮮度身分的那個分支——讓它不進身分（現在帳上 0 列命中，改完仍是 0 列）；
   做完的頁上已退役的說法（AEHR 的「瓶頸排序」）——是研究文字，不回寫；把這類說法加進寫入端拒收的退役記號表，下次換版時自然清掉。
4. **成績單抓價改讀本機日線**（9C closeout §4 第 3 條；`$CCXI: possibly delisted` 的來源）：`--positions` 的追蹤表與主題等權組取價改走 9C 的本機價格底座，本機沒有的檔照缺席宣告、逐檔列；
   物化不再為它連外。前後各物化一次，追蹤表三個量逐列比對——**有差的每一列寫出原因**（L11-6）。
5. **私有區暫存 `library/private/tmp_*`（660 個、125 MB）：這一步只打包、不刪。**
   ①先查參照：grep 全 repo 與私有區的帳（敘事的 `evidence_refs`、節錄登記、故事頁、三條線假設檔、研究日誌）有沒有任何一處指到 `tmp_` 開頭的路徑——**被指到的檔不在刪除清單**，另列出來（它們該搬到穩定的位置，那是研究項，登記一則 lead）。
   ②其餘的打成一包放進私有備份資料夾，附清單（路徑、大小、sha256）；解開抽 10 個比對雜湊。③清單與參照檢查的結果寫進讀者表——**結案 R2 審過之後，9D.14 才真的刪。**
6. **`thesis/` 的 coherent_cpo**：準備對照表（它的檢核點與推翻條件，各自對到現行 COHR 敘事的哪一條等待；對不上的逐條列）與 exact proposal（lifecycle 要做的那一個動作）→ 鑄 pq2 → **掛號後接著做下一件**。`go` 之前 `thesis/` 不動。

**怎麼驗：** 每一小項一個 commit 也可以（訊息都以 9D.7 開頭）；每次刪完跑受影響的測試檔，全部做完跑全套；retired grep `0／0／0` 且 keep-list 條目數下降（印前後兩個數）；
個股 artifact 體積、⑬ 各段秒數前後對照（只印）；Decision Store sha256 相同。數的是哪一層：機制；追蹤表（抓價改本機的逐列比對）。

**L11-6 第④問：** 最先壞的是「測試守著的合約其實有人靠它」——`stocks`／`groups` 那三個鍵前端不讀，但 daily、心跳或 skill 的腳本可能讀 API 回傳；讀者表要 grep 到 `crons/` 與 `skills/`，不只 `webapp/static/`。
第二個：抓價改本機後，主題等權組裡已下市的檔（CCXI）從「連外失敗」變成「本機沒有」——組的算法遇到缺席的成員怎麼算，要和改之前逐列對過。

### Step 9D.8｜三個 skill 瘦身；ARCHITECTURE 對齊

**改哪裡：** `skills/daily-brief/SKILL.md`（856 行）、`skills/alpha-status/SKILL.md`（313）、`skills/investment-research/SKILL.md`（299）。**`skills/research-drain/SKILL.md` 不在這一步**（9E.3 已重排，判等待段在邊界內）。

**做法照 9E.3：** ①動手前列出每份 skill 的規則清單（一條一行、附舊行號）；②重排成「這份 skill 回答什麼 → 現在照做的步驟 → 每一步的終局 → 不做的」，每段第一句是結論；
③事發經過與已退役機制的沿革搬到同資料夾的 `HISTORY.md`（不自動載入）；④腳本逐條在新檔找位置——**找不到 0 條**；明文退役的逐條列理由；
⑤對照表寫進 `docs/reports/<日期>-phase9d-skill-rule-map.md`；⑥`python scripts/sync_agent_skills.py`。提到已退役機制（舊計分表、舊尺、已拆的 APP 區塊）的句子照現況改。
`docs/ARCHITECTURE.md`：對不上現況的段落與架構圖（9A–9E 之後的 daily 步驟、成績單頁、每日頁、缺層閉環、找帳號）照現況改；只寫形狀與為什麼，不寫進度。

**怎麼驗：** `tests/test_skill_decision_contract.py`、`tests/test_routine_prompts.py`、`tests/test_agent_workflow.py`、`tests/test_daily_brief_skill.py` 等文件類測試全綠；規則對照表「消失 0 條」；
三份 skill 行數前後（只記，不設目標）；下一個互動 session 照新的 daily-brief 手組一次當天的 brief，和舊版逐段對——少了哪一段要有交代。數的是哪一層：機制（文件）。

**L11-6 第④問：** 最先壞的是呈現契約被瘦掉——daily-brief 裡「決策行的『不含』欄逐項寫出最相鄰的未授權動作」「不得假設使用者能從內部 ID 還原主詞」這類句子看起來像囉嗦，其實是 AGENTS 指名「不可退讓的一條」；規則清單要把它們標成不可刪。

### Step 9D.9｜建置段收尾

1. 全套 `pytest`（不和物化並行）、`python -m audit invariants`、`scripts/retired_mechanism_grep.py`。
2. 9D.3–9D.6 各自的「真排程核對」補齊（L13）：⑬ 的秒數與地圖 artifact、心跳那兩行、找帳號每週那一步印的原因、待辦池新鑄的拆層提案、每日頁那一塊、雷達收據的語言分布。
3. `baseline_9d.py` 第二次，和 9D.1 並排。
4. OPERATIONS、ARCHITECTURE、CONCEPTS 補齊本段新詞與新命令。**不停——接 9D.10（執行者欄是強模型：便宜模型做到這裡交回）。**

### Step 9D.10｜第一輪回推與提名單（強模型；做完停下等使用者讀）

1. **電表核單價**：一次 ≤ 0.5 美元的探針（計數一次、搜尋讀 5 則、帶作者），前後各讀一次 X API 的用量電表；把實際單價寫進 `x_scout.unit_prices` 與 OPERATIONS。
   實際計價方式和 9D.4 的算法不同（例：按請求計）就**先改算法、補測試、再往下**——這是當下修（L17），改完單獨一個 commit。探針的花費記在一次性那一桶。
2. **倒著找回推**：事件由新到舊，做到一次性那一桶剩不到一次最壞花費為止。機械產生的搜尋字太寬或太窄時，強模型可以換成更準的技術字眼（換過的在 `runs.jsonl` 照記原文）。
3. **順藤摸瓜一次**：對地圖上已有「已證實」紀錄的現有帳號。**從缺口找**：拆的 17 層與使用者要補的領域（電力、散熱、台日供應鏈）各寫幾組中、日、英的字填進 `gap_queries`——一次性那一桶不夠就留給之後的月額度，照實寫。
4. **逐則讀命中的貼文原句**，用 `nominate --mark` 標 yes／partial／no。判準：他寫的是那件事本身（同一層、同一個方向），不是同一家公司的別件事、不是事後轉述。拿不準標 partial。
5. 報告 `docs/reports/<日期>-phase9d-discovery-first-read.md`，**第一段寫它回答不了的**（看不到已刪的貼文、搜尋每次只回有限則數、事件是我們入圖過的那些＝已經帶著我們的選擇）：
   ①地圖第一版怎麼讀、五個現有帳號各一段事實（不下留或換的結論）；②提名單；③「沒有人先講」的事件數與例子；④花了多少、每一桶剩多少。
6. **停：使用者讀 APP 成績單頁的地圖與這份報告。** 他回的三件事各自落地：影子試用哪幾個（寫進 `shadow_accounts`、`enabled` 改 true——那一刻起每月那一桶開始計）；
   地圖頁要改什麼（當下修或記回饋）；`gap_queries` 要加什麼。**之後進入等待**：第二段的開工條件是 9E.10 標 ✅；在那之前貼 `/phase-run` 只回一行「9D 第二段等 9E.10（最早 2027-01-09）」然後結束。

### Step 9D.11｜帳號季檢：汰換與轉正（9E.10 ✅ 之後）

1. `python -m engine_b.discovery_map build` 的每人摘要＋影子試用帳號那一區＋最新的提名單，組成一則 `manual` 型 pq2「帳號名單季檢」（一季一次；`config/signal_sources.json` 的 `_doc` 本來就寫升等走一季一次的 pq2）。
   hint 逐個帳號寫事實（則數、過 triage 比例、指過幾層、開獎、Path Finder），**不寫建議留或換的結論以外的排序**；系統的建議另起一行、附「這個建議會讓哪個數變」。
2. 使用者定之後：停抓的帳號 `status` 改掉（不刪紀錄）、轉正的影子帳號新增一筆（一律 `probation`）、`docs/reports/phase7/cohort-changes.md` 記切點日。sandbox impact review（每日抓取的對象變了）。
3. 轉正帳號的影子貼文**不回灌** lead registry（從轉正日起量，照現有帳號的慣例）。

**怎麼驗：** 隔天真排程 harvest 的來源清單與花費行。數的是哪一層：lead registry（之後流入的來源）、機制。

### Step 9D.12｜舊層休眠（9E.10 ✅ 之後）

1. 新模組 `engine_b/layer_dormancy.py`（帳的形狀與 CLI 比照 `engine_b/missing_layers.py`：append-only、`sleep｜wake｜list`、私有區 `library/private/research/layer_dormancy.jsonl`；鍵是圖上節點 id）。
2. **提名**（程式、唯讀）：現行讀圖判讀是「換得掉」、而且沒有任何「可開」或「已持有」的敘事押它的層。每日頁「圖上還沒有的層」那一塊旁邊多一句「可以休眠 N 層」，點開列層名與判讀那一句；不鑄 pq2（使用者一句話定，和「不拆」同一種走法）。
3. **休眠的效果只有兩個**：`engine_b/radar.py::layer_plan` 的輪替池排除休眠層（它掛的條件落進孤兒那一份照 1／7 輪，不是消失）；T2 主動搜尋（`poll`）跳過只掛在休眠層的等待、計數。
   **等待本身不動**：狀態、到期、T0 的新文件叫醒全部照舊。押它的敘事變成可開或已持有時，程式自動追加「喚醒」。
4. **重問**：休眠之後影響對照有新線索碰到那一層（`impact`），那一層列回「等你說」，附上次休眠的日子與新線索數（INV-2：到期是新證據）。
5. 測試＋變異（休眠層的等待被收掉、已持有押著的層被提名、休眠後新線索不重問、輪替池沒排除）；sandbox impact review（雷達批次的形狀變了）。

**怎麼驗：** 真帳副本回放——會被提名的層逐層列、每層掛幾條等待；休眠前後雷達輪替一輪的天數。數的是哪一層：等待 registry（條數與狀態前後逐條相同）、雷達收據。

**L11-6 第④問：** 最先壞的是「換得掉」的讀圖已經 stale——判讀是幾個月前的、那一層其實變了；提名只認現行而且沒被標成該重讀的讀圖。

### Step 9D.13｜Reddit／股癌：來源調查（9E.10 ✅ 之後；強模型）

一頁報告 `docs/reports/<日期>-phase9d-reddit-gooaye-sources.md`：各列出可用的來源（官方 API、別人整理好的逐集或逐串筆記）、取得方式與費用、條款能不能自動抓、穩定性、
**provenance 能做到哪一級**（二手整理永遠是 secondary lead，不是證據；整理者自己的話和原講者的話分不分得開）、接進來是每天幾則。**不自己轉逐字稿**（使用者 12-12）。
ROADMAP 硬約束第 8 條照舊（last30days 不串進無人值守管線）。**交使用者選；選了才接**——接的那一步是新的對外主機與新的每日線索來源，照 Z2 另給 PLAN_PROPOSAL 與 sandbox impact review，不在本 Step 直接做。

### Step 9D.14｜結案

1. 全套 `pytest`、`python -m audit invariants`、retired grep；結案 R2（§4）。**R2 回 GO 之後才刪私有暫存**（照 9D.7 的清單；刪完核對資料夾裡 `tmp_*` 只剩被參照的那幾個）。
2. `docs/reports/<日期>-phase9d-closeout.md` 必含：基準三次並排；地圖現在的樣子（人數、層數、開獎）與它回答不了的；找帳號花了多少、提名與轉正各幾個；缺層提案鑄了幾題、各自去向；
   休眠了幾層；兩個到期提醒的日期；沒做成的與原因；「下一 Phase 要決定的問題清單」（至少：要不要另開主張帳、站隊與溫度計、Reddit／股癌接不接）。
3. 更新 `docs/ARCHITECTURE.md`、`docs/OPERATIONS.md`、`CONCEPTS.md`、`plans/README.md`、ROADMAP。**結案後停。**

---

## 2. 驗收數的是哪一層

| 驗收 | 哪一層 |
|---|---|
| 地圖每一列帶得回線索與等待的 id；開獎四值各幾筆；早於一手「未知」幾筆；有中日韓字而對不到層的幾則 | lead registry、等待 registry、缺層帳 |
| Path Finder：缺層每一層指得出最早點名者（或宣告不是 X 帳號） | 缺層帳、lead registry |
| 「最早提到它的管道」各組的檔數與追蹤表三個量；對不到的檔數 | 追蹤表 |
| 拆層提案：鑄了幾題、同時開著 ≤ 2、每一題 `go`／`drop` 之後帳上的去向；拆的層有終局（「已排研究」而研究題全到終局的層數歸零） | 待辦池、缺層帳 |
| 休眠前後等待逐條相同；休眠層數與重問數 | 等待 registry、休眠帳 |
| 找帳號兩桶的花費不超過上限；每一次呼叫有記帳；被上限擋下的次數 | 機制（記帳） |
| 雷達法說四題每題有中文或日文搜尋字（連續 7 天）；每天各語言次數（只印） | 雷達收據 |
| 使用者讀過地圖與提名單（9D.10）；帳號季檢、休眠、Reddit／股癌三個決定 | 人工 checkpoint |
| sandbox impact review 每一處都有；request path 四種證明走到新分支；全套 pytest、invariants、retired grep（keep-list 只減）；Decision Store sha256 不變；三次 R2 | 機制 |
| ⑬ 各段秒數、個股 artifact 體積、三份 skill 行數（**只印、不設門檻**） | 機制（量測） |

**不當驗收的：**「提名了幾個帳號」「地圖有幾列」「雷達多收幾則」「刪了幾行」——都會隨多跑一次而單調上升，量的是處理量。
「命中率」也不當驗收：它是地圖上的一欄，樣本小的時候量到的是倖存者；本 Phase 驗的是這把尺做出來、每一格指得回帳，不是尺上的讀數好看。

## 3. 已知陷阱（2026-12-12 讀程式時實查）

1. **帳本不在 git 裡：** `library/leads/pending_leads.json`（約 25 MB）、`event_watches.json`（約 15 MB）、`todo_pool.json` 都靠 daily 備份。回放一律用暫存副本或 `tmp_path`；9D.5 的收集器會寫待辦池與缺層帳，測試不得碰真帳。
2. **判定紀錄有三個家：** 語意等待判無關進 `judgments`（清單）、判觸及進 `judgment`（單一格）、叫醒的進 `wake_judgments`。地圖的開獎要三個都讀。
3. **`todo sync` 有副作用：** 當天第一次跑會觸發 #209 回補與等待比對（叫醒上百條）。9D.5 的收集器測試與回放不要在真帳上跑 `todo sync`；真的要看結果等隔天 daily。
4. **X 抓取現在排除回覆與轉推、也不存引用結構**（`fetchers/x_api.py`），所以順藤摸瓜不能靠已抓的資料；`crons/harvest_leads.py` 把 0.005 美元寫死在兩處——9D.10 核出的單價若不同，那兩處要一起看（改它是動每日抓取，另給五欄）。
5. **`impact` 的樞紐規則：** 一個實體單獨碰到一成以上的現行敘事或 15 條以上的等待時只計數不展開。地圖若繞過它自己對名字，大買家（輝達、台積電）會讓每個人都「指過」幾十層。
6. **缺層名是人寫的字**：同一層可能有兩種寫法（「AI 測試」「SLT 測試」），`layer_key` 只去空白與大小寫。門檻算「不同來源」時，兩種寫法會被當成兩層、各自不過門檻——回放時列出名字相近的層，合併是研究 session 的事（改線索的登記欄位），不在程式裡做模糊比對。
7. **`MAX_OPEN` 是兩條鑄號的路共用的**：新需求錨的提案佔著兩格時，缺層提案一題都鑄不出來——計數要印「上限滿、排隊 N 層」，不是靜默。
8. **成績單的契約升版**：長駐的 serve 對新 artifact 回 503，物化後要重啟；`tests/test_webapp_request_path.py` 不要和物化並行跑（對私有區算摘要會假紅）。
9. **retired grep 的 I 組掃所有 tracked 檔（含每一份 .md）**，`docs/plans/README.md` 的命中數是釘死的——改對照表時不要寫到遠端圖譜工具那一類退役字樣；A～H、J 組掃程式、skill、測試、設定：刪 `account_scorecard`、`legacy_axes` 時 keep-list 會出現「已列但不再命中」，要同一個 commit 減掉。
10. **`thesis/` 被 30 個檔讀**（心跳、audit、briefing、engine_b）；coherent_cpo 是現在唯一 active 的 thesis。任何「順手整理 `thesis/`」都是 thesis mutation。
11. **私有區 `tmp_*` 多半是財報與法說的全文抽取**（`tmp_<代號>_ar2025.txt` 那一類），敘事或節錄可能用路徑指到它們——先查參照再打包（§1 9D.7 第 5 點）。
12. **Windows：** 暫存 `.py` 用寫檔工具寫、不帶 BOM；改既有檔沿用原換行；子行程用 `sys.executable`；命令裡不寫 `python -`、heredoc 裡不放程式碼；commit 訊息寫成檔再 `git commit -F`；
    停全套 pytest 要殺 pytest 的 python 行程（不要碰 8790 的 serve 與別的專案的行程）；PowerShell 寫入命令後面不接 `Select-Object -First`。
13. **和 9E 共用一棵樹：** 12-26 之後 9E.9 可能開工、01-09 之後 9E.10。兩邊都會改 `crons/daily_task.py`、`tests/test_daily_task.py`、OPERATIONS——後做的那一邊先 `git pull`、看對方的 diff 再動，時限加總以當下的檔為準。

## 4. 結案 R2 `WORK_REQUEST`

```text
WORK_REQUEST（R2 — Phase 9D 結案審查）
Target: docs/plans/2026-12-12-001-feat-phase9d-sns-discovery-map-plan.md 與 Phase 9D 全部 commits
Claimed acceptance:
  1. 四個人工 gate 沒有任何一條新路徑；SNS 貼文、地圖、提名單、影子帳沒有任何路進圖、Engine C、thesis，也沒有提高任何 evidence tier
  2. 9E 影子量測的範圍（預篩、判定佇列與判定命令、research-drain 判等待段、線索分流、兩個影子的母體）在 9E.10 標 ✅ 之前沒有被本 Phase 的任何 commit 改動
  3. 發現地圖是純導出：不寫任何 registry、每一列指得回線索與等待的 id；沒有跨人或跨層的總分、名次、排序鍵；樣本不足不印比例；不讀任何價格欄
  4. 沒有任何一處拿登記日或抓取日冒充發布日；日期缺一邊的列被計數而不是被丟掉或估算
  5. 找帳號的花費兩桶都 fail closed，沒有路徑能超過上限送出請求；憑證不落檔、不進 log、不進錯誤訊息；查詢字不帶私人資訊
  6. 影子帳號的貼文沒有任何路進 lead registry、叫醒等待或進 triage；轉正只發生在使用者核准的季檢之後
  7. 拆層提案只在過門檻時鑄號、同時開著不超過 2、drop 之後沒有新線索不重生；使用者 go 之前沒有任何研究題被登記、圖沒有被動到
  8. 拆的層有終局；「不養」不會收掉還有研究題在跑的層；休眠前後等待逐條相同，已持有或可開的敘事押著的層沒有被提名
  9. 刪掉的每一樣東西在讀者表裡沒有活讀者；Decision Store 的 sha256 前後相同；thesis/ 在 pq2 go 之前沒有被動；私有暫存的打包清單完整、被參照的檔不在刪除清單
 10. 三份 skill 重排前後的規則逐條對得上（消失 0 條），AGENTS 指名不可退讓的呈現契約都還在
 11. AGENTS.md 沒有被改任何一個字；排程會跑的每一處改動都有 sandbox impact review，沒有新增 broad permission；本 Phase 沒有新增無人值守的 LLM 步驟
 12. 全套 pytest、audit invariants 全綠；retired grep 0/0/0 且 keep-list 只減不增；request path 四種證明走到新分支
Do not trust: 上面宣稱皆為待驗證，不是事實
Task: 直接讀 repo 與 diff，自己跑可證偽的檢查，回 REVIEW（GO / CONDITIONAL_GO / NO_GO）
Boundaries: 嚴格唯讀——不改 code、不 commit、不寫任何帳本、不核准 pq2、不入圖、不動 thesis、不刪檔；不呼叫真的模型與 X API
```

**結案之後：停。** 對照表登記 completed、closeout 附「下一 Phase 要決定的問題清單」，印 `/phase-plan` 那段指令。9E 若還沒結案，對照表把它移回主表當唯一的 active。
