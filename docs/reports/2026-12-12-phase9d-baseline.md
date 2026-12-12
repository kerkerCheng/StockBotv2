# Phase 9D 基準（Step 9D.1，2026-12-12）

> **這份不是什麼：** 不是地圖、不是任何人的成績；它只重量寫 plan 時的數、把「一手證實」從哪些欄位讀得到寫成對照表，給 9D.2 照著寫。
> **它回答不了的：** 已刪的貼文、我們沒抓的帳號、沒登記成線索的貼文都看不到；入圖數會隨我們多讀一份文件而上升（量的也是研究量）。
>
> 量測腳本（唯讀，9D.9 與結案用同一支再量）：私有區 `library/private/drain_review/2026-12-12/baseline_9d.py`
> 重跑：`python library/private/drain_review/2026-12-12/baseline_9d.py --today 2026-12-12 --out <json>`（本次輸出 `baseline_9d_run1.json`，同資料夾）；
> ⑬ 逐段計時：`python library/private/drain_review/2026-12-12/materialize_timing_9d.py <json>`（寫的是 APP 可重建的 artifact，和 daily ⑬ 同一套）。

## 1. plan §0.3 重量一次

| 觀察 | plan §0.3（12-12 寫 plan 時） | 9D.1 重量 | 數的是哪一層 | 差在哪 |
|---|---|---|---|---|
| X 五個帳號近 90 天線索 → 入圖（`status=applied`） | carrio 1,493 → 21；alea 269 → 5；jukan 589 → 1；dnystedt 508 → 1；vikram 189 → 0（174 則 triage 沒過） | **相同**（90 天照 `first_seen` 或 `published_at` 切，兩種切法數字一樣） | lead registry | — |
| 等待裡 `wake_lead` 指得回 X 線索的 | 263（alea 123、carrio 94、jukan 27、dnystedt 18、vikram 1） | **相同** 263／4,370 | 等待 registry | — |
| 其中判過觸及的 | 2 | **5**（2 條在 `wake_judgments`＋**3 條在第四個家 `poll.hits[].judged`**），全是 aleabitoreddit | 等待 registry | plan 寫「判定紀錄有三個家」；實查有第四個——T2 主動搜尋命中的判定（`engine_b/event_watch.py::judge_poll_hit`）。用三個家量就是 2，四個家是 5（§3.2） |
| X 線索帶 `refs.primary_url` | alea 72、carrio 26、dnystedt 7、jukan 5 | **相同**（vikram 0） | lead registry | — |
| 3,530 則貼文純文字裡提到的別的帳號 | 148 個；被我們兩個以上帳號提過的 9 個 | 149 個；8 個（排除我們自己五個帳號）——不排除自己的是 151／10 | lead registry（`raw_text`） | 寫 plan 時的探針沒留檔，四種量法（regex 邊界 × 排不排除自己）得 149–152／8–10，都對不上 148／9，差在哪說不死；結論「純文字太薄、前幾名混著名人帳號（elonmusk、jensenhuang）」不變 |
| 缺層帳 | 決定過 29 層：拆 17、不拆 12；等你說 1 層；拆的 17 層研究題 16 停放、1 入圖 | **相同**（入圖的那一題是「CPO 耦合／對準設備」） | 缺層帳、lead registry | — |
| 雷達每天搜尋、其中中文 | 36 次裡中文 6–7（12-02～12-05）；法說那幾題全英文 | 12-06～12-12：每天 33–37 次，中文 4–9、**日文 0**、韓文 0–2；法說四題 7 天 28 次裡英文 27（§2.1） | 雷達收據 | 窗不同（plan 量的是 12-02～05） |
| X 每日抓取花費 | 10 月 4.19、11 月 7.79、12 月（到 12 日）3.05 美元 | 4.195、7.79、3.05 | lead registry 的 `harvest_log.cost_usd` | — |
| 私有區 `tmp_*` | 660 個、125 MB | 660 個（648 檔、12 個資料夾）、127,053,506 位元組（≈127.1 MB／121.2 MiB） | 機制（檔案） | 單位或量的時點不同；個數相同 |
| `scripts/repricing_check.py` 的讀者 | 除 retired grep 的 keep-list 外 0 | **相同**：0 個 `.py` import；提到它的只有三份文件與 `scripts/retired_mechanism_grep.py` | 機制 | — |
| `alpha/legacy_axes.py` 的讀者 | 只剩 `alpha/__init__` 匯出、一支腳本、測試 | **相同**：import 的是 `alpha/__init__.py`、`scripts/dualrun_axis_conversion.py`、`tests/test_alpha_legacy_conversion.py`；另有 `scripts/verify_test_nonvacuity.py`、`shared/assessment_axes.py`、`shared/evidence_levels.py` 只提到字樣（9D.7 讀者表要逐個看是註解還是字串） | 機制 | — |
| `engine_b/account_scorecard.py` | 757 行只剩測試 import | **相同**：import 的只有 `tests/test_account_scorecard.py`、`tests/test_closing_bars.py`；另有 9 個非測試檔只提到字樣（`crons/heartbeat.py`、`webapp/` 四檔、`engine_b/signal_source_registry.py`、`alpha/providers/close_series.py` 等） | 機制 | — |
| `alpha/gap_closure.py` | 有活讀者（builder、compose、outcome 腳本） | **相同**：import 的是 `briefing/alpha_view/builder.py`、`scripts/outcome_if_settled_today.py`（＋兩支測試）；`briefing/analyst_view/compose.py` 讀的是 `eg.gap_closure` 屬性（間接讀者） | 機制 | — |
| `decision_lab/` | 3,548 行（`store.py` 2,853），40 個非測試檔提到它 | 3,548、2,853 相同；**非測試 `.py` 提到它的 49 個、真的 import 的 10 個**（不算 `docs/` 的非測試檔 60 個） | 機制 | 40 這個數重現不了（不知道當時的範圍）；9D.7 的讀者表以 import 的 10 個為允許清單的起點 |
| skill 行數 | daily-brief 856、alpha-status 313、investment-research 299 | **相同** | 機制（文件） | — |

## 2. plan 要的額外量

### 2.1 雷達近 7 天（收據 `library/private/heartbeat/radar_<日期>.json` 的 `queries`；語言機械判：有假名＝日文、有諺文＝韓文、有漢字＝中文、其餘英文）

| 日期 | 搜尋次數（`summary.searches`／`queries` 筆數） | 英 | 中 | 日 | 韓 |
|---|---|---|---|---|---|
| 12-06 | 34／33 | 26 | 7 | 0 | 0 |
| 12-07 | 36／36 | 28 | 6 | 0 | 2 |
| 12-08 | 37／36 | 32 | 4 | 0 | 0 |
| 12-09 | 36／36 | 28 | 8 | 0 | 0 |
| 12-10 | 36／36 | 30 | 6 | 0 | 0 |
| 12-11 | 35／35 | 26 | 9 | 0 | 0 |
| 12-12 | 37／36 | 30 | 6 | 0 | 0 |

**法說那四題**（`config/daily_routine.json` 的 `radar.market_topics` 第 7–10 題；每天的第 7–10 次搜尋，區段字眼逐次對得上）：

| 題 | 7 天的搜尋語言 |
|---|---|
| 電力設備 | 英 7／7 |
| 光通訊上游 | 英 7／7 |
| 先進封裝與測試 | 英 7／7 |
| 散熱 | 英 6、中 1（12-08「液冷 CDU 冷板 11月營收 2026」） |

台廠的財報字眼其實出現在別的搜尋裡（例：12-08 第 36 次「旺矽 穎崴 京元電 欣興 11月營收 創新高 CoWoS 測試」、12-09「英特磊 環宇-KY 11月營收」），那是主題或輪替層的搜尋，不是法說那四題。

### 2.2 每日物化 ⑬ 各旗標的秒數（量法照 9C closeout §2：九段各自啟動、各付一次載入；只印、不設門檻）

| 段 | 9C closeout（12-10 傍晚） | 9D.1（12-12 16:4x） |
|---|---|---|
| `--candidates` | 115.7 | 118.7 |
| `--positions` | 50.9 | 49.5 |
| `--tracked --active-pages --prune-inactive` | 39.4 | 71.7 |
| `--layer-notes` | 11.2 | 8.5 |
| `--graph-walk` | 8.7 | 8.1 |
| `--structure-readings` | 7.5 | 7.4 |
| `--beta` | 4.4 | 4.7 |
| `--structure-table` | 4.3 | 4.3 |
| `--buyer-health` | 1.8 | 1.8 |
| **加總** | 243.9 | **274.7** |
| 真排程 ⑬（一次跑完） | 12-10 219.6 | 12-11 231.1、**12-12 236.6** |

個股頁那段由 39 秒變 72 秒，期間做完的頁由 6 頁變多（這兩天幾檔做深）；只記，不追。

### 2.3 缺層各處境（`engine_b.missing_layers`：`parked_groups` × `standing`）

點名過缺層的線索 61 則、30 層（不分狀態）；還有停放線索的 30 層裡：已排研究（拆）17、說過不拆 12、等你說 1、重問 0。
拆的 17 層各一則研究題：停放 16、入圖 1——**拆了之後沒有終局**（9D.5 要接的就是這 16 層）。

## 3. 欄位對照表：「一手證實」從哪裡讀

### 3.1 路 ①：線索自己追到一手

| 要讀的 | 欄位 | X 線索（3,530 則） | 全部來源（6,842 則） |
|---|---|---|---|
| 帶得出一手文件或已入圖的線索 | `refs.primary_url`／`refs.trace_original_url`／`refs.source_doc`，或 `status=applied` | 221 | 714 |
| 是哪一份一手 | `refs.primary_url`（110）、`refs.trace_original_url`（77）、`refs.source_doc`（12） | | |
| 一手的發布日 | `refs.trace_original_date` | **讀得到 121、讀不到 100** | 讀得到 341、讀不到 373 |
| 入圖紀錄 | `status=applied`＋`refs.research_action_id`（51 則裡 48 則有；轉移紀錄 `transitions` 只有 2,516 則有、舊的沒有） | 51 | 231 |
| 入圖那 51 則的一手日期 | 同上 `refs.trace_original_date` | **讀得到 4、讀不到 47** | 讀得到 13、讀不到 218 |

**讀這張表要知道的兩件事：**
1. **路 ① 量到的多半是「晚於一手」。** 兩邊日期都讀得到的 121 則 X 線索裡，一手文件早於貼文的 115 則——他在轉述一份已經公開的文件（例：POET 的 6-K 05-14 公布，aleabitoreddit 08-07 才寫）。路 ① 能回答「他指的事是不是真的」，**很少能回答「他早不早」**。
2. **入圖的那 51 則，一手日期 47 則讀不到。** 研究的入圖包（`research_action_id`）裡有來源文件的發布日，但那要讀入圖包，不在線索上；9D.2 要嘛去讀入圖包、要嘛把這 47 則照實記 `unknown`——不得拿入圖日或登記日頂替（INV-6、L11-5）。

### 3.2 路 ②：它掛的等待之後被判觸及

判定紀錄實查有**四個家**（plan 寫三個）：

| 家 | 寫它的命令 | 判觸及時記什麼 | 那份文件的發布日從哪讀 | 指回 X 的 263 條等待裡 |
|---|---|---|---|---|
| `judgments`（清單） | `judge`（語意等待） | 只收判無關（`touches=no`） | — | 0 筆 |
| `judgment`（單一格） | `judge`（語意等待） | 判觸及、附逐字 `quote`、`lead_id` | 那則 lead 的 `published_at` | 0 筆 |
| `wake_judgments`（清單） | `wake-judge`（追源／讀圖叫醒） | yes／no、`lead_id`、yes 附 `quote` | 那則 lead 的 `published_at` | no 267、**yes 2**（兩邊日期都讀得到：早 78、89 天） |
| **`poll.hits[].judged`** | **T2 命中判定（`judge_poll_hit`）** | yes 附 `quote`，等待叫醒成 `woken_by.kind=poll_hit` | **只有模型說的 `claimed_published_at`**（`record_poll_hit` 註明是模型的話） | no 9、**yes 3** |

觸及的 5 條（全部 aleabitoreddit）：

| 等待 | 家 | 貼文發布 | 一手發布 | 早幾天 |
|---|---|---|---|---|
| ew_0012 | wake_judgments | 08-18 | 11-05（AAOI 第三季財報新聞稿，edgar lead） | 78 |
| ew_0017 | wake_judgments | 08-07 | 11-05（同一份） | 89 |
| ew_0020 | poll.hits | 07-27 | 模型說 08-17 | 未知（模型的話） |
| ew_0046 | poll.hits | 07-13 | 模型說 10-12 | 未知（模型的話） |
| ew_0095 | poll.hits | 09-16 | 模型說 09-17 | 未知（模型的話） |

**263 條等待現在的終局：** 還在等 165；到期 9（都沒有觸及）；收掉 89——其中觸及 4、**因為線索到終局而收掉（`closed.kind=lead_closed`，沒有觸及）63、日期到了被叫醒收掉（`woken_by.kind=date`、沒有收掉紀錄、沒有觸及）22**。
後兩種（85 條、三成二）plan 的開獎四值裝不下：它不是「已證實」、不是「還在等」，也不是「到期」——見 §6。

## 4. 圖上節點有沒有可機械讀的建立日

**有，但只有 2026-09-19 之後建的。** 欄位是節點的 `admitted_at`（`loader/load_to_neo4j.py` 的 `ON CREATE SET`，09-19 起；之前建的節點刻意留 null，不回填）。
全 repo 建 `Entity` 節點的只有這兩條 `MERGE`（另一支是 `scripts/phase1_sive_conflict_smoke.py` 煙霧測試），所以「null＝09-19 之前就在圖上」成立。

| 節點 type | 節點數 | 有 `admitted_at` | 最早 | 最晚 |
|---|---|---|---|---|
| Company | 296 | 206 | 2026-10-04 | 2026-12-12 |
| TechNode | 184 | 72 | 2026-09-21 | 2026-12-12 |
| Product | 51 | 2 | 2026-09-21 | 2026-10-22 |
| Material | 34 | 22 | 2026-10-04 | 2026-11-12 |
| Standard | 4 | 1 | 2026-10-07 | 2026-10-07 |
| Person | 4 | 0 | — | — |
| （沒有 type：Claim 節點，標籤 `Entity`＋`Claim`；9D.2 更正，原寫「來源文件等」——SourceDoc 不帶 `Entity` 標籤） | 909 | 0 | — | — |

**給 9D.2 的結論：「他指的時候圖上有沒有這一層」那一欄印得出來，三值：**
有（節點 `admitted_at` 為 null，或早於貼文發布日）／沒有（`admitted_at` 晚於貼文）／未知（貼文發布日讀不到）。
null 的節點一律算「有」只在貼文晚於 2026-09-19 時正確；貼文早於 09-19 而節點是 null 的，那一欄是「有或沒有都可能」——要照實印成未知。

## 5. 追蹤表每一檔能不能對到「最早一則具名它的線索」

追蹤表（`library/private/app/state/positions.json`）三道：paper 168 檔（`lanes.paper.rows`）、history 22 檔（頂層 `rows`；`lanes.history.rows_in == "rows"`）、live 1 檔（`live.rows`）。

**追蹤表已經有這一欄：** paper 每一列帶 `first_named_by`／`first_named_absence`（`scripts/outcome_if_settled_today.py::first_named_by`——照 `first_seen` 取最早、只看 `entities.company_ids`）。9D.3 的小表照 plan「用追蹤表既有的函式分組重算」接這個，不另寫。

| 讀法 | paper 對得到 | 對不到 | 最早那則的來源家族（paper） |
|---|---|---|---|
| **既有欄位**（`first_seen` 最早、只看 `entities.company_ids`） | 108 | **60**（`no_lead_named`） | x 54、mops 31、edgar 23 |
| 對照用（`published_at` 最早、多看 `company_id` 與 `refs.focus_company_id`） | 120 | 48 | x 41、edgar 34、mops 25、directed 13、decompose 2、official 2、其他 3 |

history 22 檔與 live 1 檔沒有這一欄（對照讀法：history 17 對得到、4 對不到；live 1 對得到）。

**兩件事要帶到 9D.3：**
1. **「對不到」很大**（paper 60／168），照 plan 的 L11-6 第④問，它要印在小表第一列。
2. **照 `published_at` 取最早會偏向舊申報**：MOPS 歷史回補與 EDGAR 把很久以前的文件登記成新線索，發布日早、但我們是後來才看到。既有欄位照 `first_seen`（「我們最早從哪個管道看到」）比較接近使用者要問的「哪個管道先把它帶來」——小表的表頭一句要寫明用的是哪一個日子。

## 6. 給 9D.2 的待決（一題）

**開獎遇到「收掉但沒有觸及」的等待要歸哪一值？** 指回 X 的 263 條裡有 85 條（線索到終局收掉 63、日期到了收掉 22）。plan 的四值（已證實／到期未證實／還在等／沒掛等待）裝不下：
硬塞進「到期未證實」等於同一個值承載兩件事（L12），塞進「還在等」是假的。
另外兩件 9D.1 照既有規則直接定、寫進 plan §0.6：第四個家照算「被判觸及」（同樣是互動判定、附逐字 quote）；poll 命中的日期只有模型說的，「早幾天」照實記 `unknown` 並另列「模型說的日期 N 筆」（plan §0 第 12 條、L18）。

## 7. 第二次量（Step 9D.9，2026-12-12 22:21；建置段 9D.2–9D.8 做完之後）

> 同一支腳本、同一天：`baseline_9d.py --out baseline_9d_run2.json`（同資料夾；stderr 空）。兩份逐葉比對：**942 格裡 851 格相同**，
> 有差的 91 格全部歸在下表各列（多半是「提到它的檔」清單隨新報告與拆檔位移）。雷達、等待、X 線索、花費、圖、追蹤表各段**一格都沒變**——
> 今天的 daily 在 9D.6 改雷達之前就跑完了，語言分布要看 12-13 起的收據（9D.6 的真排程核對）。
> **它不是什麼：** 不是 9D 的成效；建置段改的是機制，這一欄只證明「拆掉的真的沒人讀了、缺層帳照 9D.5 動了」。

| 觀察 | 9D.1（16:4x） | 9D.9（22:21） | 數的是哪一層 | 為什麼變 |
|---|---|---|---|---|
| lead registry 總數 | 6,842 | 6,843 | lead registry | +1＝9D.7 登記的「被指到的 33 個暫存檔搬到穩定位置」研究題（plan §0.6 第 21 條） |
| 缺層帳：拆／不養／不拆 | 17／0／12 | **15／2／12** | 缺層帳 | 9D.5 的「只養薄層」：「PCB 真空塞孔樹脂」「microLED 光互連」兩層由拆改不養（終局 closed 2）；拆的研究題停放 16 → 14、入圖 1 不變；等你說 1 不變 |
| `scripts/repricing_check.py` | 0 個 import、提到它的 4 檔 | **檔已刪**；提到它的 5 檔（多的是 9D.7 讀者表） | 機制 | 9D.7 拆 |
| `alpha/legacy_axes.py` | import 3（`alpha/__init__`、一支腳本、一個測試） | **檔已刪**、import 0（那支腳本與測試同刪）；提到字樣 15 → 11 | 機制 | 9D.7 拆；舊軸字彙只剩 `shared/assessment_axes.py` |
| `engine_b/account_scorecard.py` | import 2（兩個測試） | **檔已刪**、import 0；提到字樣 44 → 42 | 機制 | 9D.3 拆模組、9D.7 清殘骸 |
| `alpha/gap_closure.py` | import 4（活讀者 2＋測試 2） | **相同**；提到字樣 24 → 26（多的是本 Phase 兩份報告） | 機制 | 有活讀者，照 plan 只刪沒有呼叫端的 |
| `decision_lab/` | 3,548 行（`store.py` 2,853）；非測試 `.py` import 10、提到 49 | **1,427 行（`store.py` 933）**；import 9、提到 45 | 機制 | 9D.7 隔離：寫入路徑拆、讀取路徑不動；Decision Store 的 sha256 前後相同（9D.7 驗過） |
| 私有區 `tmp_*` | 648 檔 | **648 檔（相同）** | 機制（檔案） | 9D.7 只打包不刪；刪在 9D.14 結案 R2 之後 |
| skill 行數（daily-brief／alpha-status／investment-research） | 856／313／299 | **881／335／315** | 機制（文件） | 9D.8 重排：多了終局表、索引，帶退役字的拒收句留原段（plan §0.6 第 23、27 條） |

⑬ 逐段計時這一次沒有重跑（它會重寫全部 APP artifact，約 5 分鐘，而且和全套測試不能並行）：成績單抓價改讀本機之後的秒數，
看 12-13 05:1x 那一次真排程 ⑬（對 12-10 219.6、12-11 231.1、12-12 236.6 秒），比本機分段量更接近使用者實際等的時間。
