---
name: signal-triage
description: >
  Stage 2 判斷層：決定一則從 web search 或 Engine B（如 aleabitoreddit）harvest 到的
  原始材料，值不值得進 pq1（source-trace＋抽取）。由 daily 在 harvest 之後自動呼叫（互動的題材掃描
  也套它的五要素）；設計上刻意寬鬆，PASS 後可自動研究，但不等於入圖核准。
  觸發詞：本 skill 由 routine 自動呼叫，不是使用者直接觸發的入口。
---

# Signal Triage Skill

## 定位一句話

**便宜的自動判斷：這則原始材料值不值得花 pq1 成本，先整理成可供使用者判斷的核准包。**

這不是 L8 來源獨立性的最終判定——那個判定永遠留給人工核准。PASS 只會把 lead 放進自動 pq1；
routine 追源、抽取並取得 prepared Research Action 後，才以完整核准包進 pq2。使用者 `go` 的語意是核准
prepared RA 入圖，不必在研究前先回答一次。判斷錯了的主要代價是多花一點研究 token，所以由 priority
與每輪 limit 控制，整體原則仍是**寧可放行，不要卡關**。

---

## 輸入

每則原始材料（raw item）包含：
- `text`：搜尋結果摘要 / 推文全文 / 轉發截圖的文字內容
- `source_url`：來源連結
- `matched_theme`：這則材料是因為匹配 `config/themes.txt` 的哪個主題/公司才被撈到的
- `harvest_channel`：`web_search` 或 `engine_b`（哪個管道找到的）
- `campaign_id`（可選）：使用者明確指定、具時間窗與來源邊界的探索 campaign

---

## 無人值守（daily）模式（Phase 1 Step 1.3，2026-09-24）

daily 的分類層是 `crons/daily_task.py` 的 ⑦a，依 `llm.executor` 選 CLI，**零工具**——它讀不到本檔、也跑不了任何命令。
程式把本檔 `triage-criteria:start` 與 `triage-criteria:end` 兩個標記之間的判準**逐字**截取貼進 prompt
（前面接 `crons/triage_prompt.md`、後面接本輪批次），模型只回一份符合 `crons/triage_schema.json` 的 JSON；
寫入由 ⑦b `engine_b.cli triage-apply` **逐則驗證後**做（同一個 `leads.triage()`，收據帶
`decided_by`，Codex 為 `codex-exec:<session_id>`，Claude 為 `claude-p:<session_id>`）。LLM 只提議、程式寫入（L15）。

互動模式照舊：人在場時直接跑 `engine_b.cli triage`（見下方 CLI 範例）。
**改判準只改兩個標記之間的段落**；標記本身不得移除（`tests/test_daily_task.py` 驗截得到、非空）。

<!-- triage-criteria:start -->
## 判斷五要素

### 1. 關聯性（Relevance）
關聯性有兩個入口。既有公司／主題照舊。名單外若具體需求、製程替換或自製改變某層用量，能指出可回查的事件，也算相關。寫下供應層問題與否證方法，即使受益者未知也 PASS。例如封裝改版導致某步驟被取消，先查製程與採用時程。不可由熱詞猜受益公司。

- 命中具體公司名/ticker/技術詞（如 "Sivers"、"CPO"、"external laser source"）→ 過
- 只是泛用市場情緒、跟任何已追蹤標的都扯不上關係 → 不過

### 2. 新穎性（Novelty）
這是不是圖裡已經有的事實的第 N 次重複？

先拆主張。要以重複為由濾掉，逐項寫承接的 lead 或 claim、原文位置及相同里程碑。公司相同、買方不明、另一則已停放或公告日期相近都不足。自動批次只能用已核對的 covered_by。補分時逐張查原圖、短鏈的公開落點、等待條件及先前進度。讀不到仍有可核問題時送追源，禁止用缺公司、缺完整故事或尚未分軌排除。

- 若能連到 Neo4j（U7a 通道正常運作時）：查 `query/graph_context.py --company-id co:<slug>`，比對這則材料的核心主張是否已經被現有 claims 覆蓋
- **若查不到圖（通道異常、逾時、或本次 routine 執行時暫時連不上）：不要因此卡住這則材料——直接跳過新穎性判斷，視為「無法確認，寬鬆放行」，並在稽核紀錄寫明原因**

### 3. 可引用性（Quotability）
材料裡有沒有具體、可逐字查核的內容？呼應 `AGENTS.md`「第一次真實抽取」的反幻覺鐵律。

- 有具體公司名/型號/數字逐字出現在原文，或可定位的製程、訂單、認證或替代動作 → 過
- 只有「業界人士認為」、「有消息指出」這種無法追溯的泛泛之詞 → 不過（這種材料就算抽取出來，也會在 extract 階段因為找不到逐字 quote 而被拒，等於白跑一趟，triage 階段先篩掉比較划算）

### 3.5 純轉述先核對承接（Phase 10B，2026-12-19）
針對 X／Reddit／媒體轉貼等社群來源（`engine_b` 或二手轉述）：

- 純轉述已公告舊聞要找到相同事實的原件或已處理線索才可 FILTER（`relay_no_new_fact`，寫出承接者）。每日自動分類只認批次明附的 covered_by，否則有可查的技術、訂單、認證、反證就 PASS。同一公司、相似標題、同一則未核轉述都不足以結案。手動排除重複要在理由帶入已處理同文的完整 lead_id，無法機械對回就追源，不能改標純意見。只有搜尋標題的先核原文，排除前另留補查收據。
- 有連結等待、圖表、論文或網址先查實際內容。訂單、工法或驗證可能使小供應商規模跳變，即使圖上未有這家公司、舊條件沒命中，也可 PASS 追問。A 軌早期探索不要求已有完整故事、公司入圖、正式分軌、數量承諾或三條線估值。泛喊話、沒有可核事實的純意見照舊 FILTER。

### 4. 潛在獨立性（Potential New `origin_entity`）
這則材料的來源，看起來像不像跟這家公司現有來源不同的 `origin_entity`？**這是五要素裡對 L8 gate 進展最有價值的一項。**

- 若這家公司在圖裡的來源目前都同一個 origin_entity（例如都是自報）→ 這則材料只要來源不同（客戶、第三方分析、轉發的券商研究）→ 高度優先放行，即使其他三項有點模糊
- 若這家公司已經有 ≥3 個 distinct origin_entity（L8 已過）→ 這一項的急迫性降低，但仍照其他三要素判斷

### 5. 矛盾／反證價值（Contradiction Value）
材料是否與現有 Claim、thesis 或主流因果鏈方向相反？反向材料不是雜訊；它可能最接近
`disproof_condition`，其優先度與「新 origin_entity」相同。

- 現有 thesis 認為 optical/CPO 取代 copper，但客戶文件顯示特定距離或世代仍偏好 copper → 高優先 PASS
- 現有 claim 認為 sole source，但客戶公告新增第二供應商 → 高優先 PASS
- 只是在社群上唱反調，沒有可逐字查核的公司名、事件或數字 → 仍因可引用性不足 FILTER

矛盾性只提高優先度，不放寬關聯性與可引用性兩個硬指標。與現有 thesis 相反的材料即使
不是新主題、也不是新 origin，只要具體可查，就不應被「已看過類似內容」的新穎性判斷濾掉。

---

## 決策規則

只有兩種結果，沒有「先問一下」的第三種：

- **PASS** → 寫回 `triaged_go`，由 routine 依 priority 自動 source-trace＋extract；prepared RA 才進 pq2
- **FILTER** → 寫回 `triaged_no_go`／park，並記錄材料摘要 + 篩掉理由

### PASS 的同時必須分類（2026-08-21 新增，pq1 排序的唯一語意輸入）

**PASS 不再只是 PASS——還要回答「它有多急」。** 舊版只有 PASS／FILTER 兩格，於是
「放行但低優先」無處可放。實測後果：agent 判定「MU 官方 SEC Form 4……**低優先**但可作
insider／稀釋時變觀測」，那句「低優先」只能寫進自由文字 `reason`，`priority.py` 讀不到，
於是它用 tier＋持股算出高分——**當時每輪 5 個 pq1 slot 有 3 個被 7 週前的 Micron 內部人申報佔走**
（2026-08-21 實測值；⚠ 這是事發當時的數字，**不是現況**。每輪上限的唯一權威是
`config/daily_routine.json` 的 `pq1.drain_limit_per_run`，查證：
`python -c "import json;print(json.load(open('config/daily_routine.json'))['pq1']['drain_limit_per_run'])"`）。
同一類文件在 167 筆中被判 107 次 `no_go`、36 次 `go`，也證明沒有字彙時判斷會逐次飄移。

這也解掉「寧可放行」的張力：那個偏好對**二元閘門**是對的，但當放行的唯一替代是擋掉時就有害。
**現在可以既放行又降級。**

寫回 `lead["triage"]["classification"]`，三個欄位都取自
[`config/lead_classification.json`](../../config/lead_classification.json)（**唯一權威，
不得自創值**）：

| 欄位 | 問題 | 值 |
|---|---|---|
| `content_type` | 這則材料是什麼 | `capital_commitment`／`structural_fact`／`financial_fact`／`insider_transaction`／`sentiment`／`no_content` |
| `decision_impact` | **答案回來會改變什麼** | `exit_condition`／`candidate_set`／`structure_change`／`confidence_only` |
| `payment_direction` | 僅 `capital_commitment` 必填 | `customer_to_supplier`／`supplier_to_customer`／`unclear` |

再加 `classified_by`（`triage_semantic_v1`）、`classified_at`、`reason`。

本機 PASS 必須用同一條 CLI 原子寫入 triage 與 classification；不得先寫自由文字
`reason`、再期待 drain 猜回結構化值：

```powershell
& '.venv\Scripts\python.exe' -m engine_b.cli triage <lead_id> --go --tier <1-4> `
  --reason "<五要素判斷>" --content-type <content_type> `
  --decision-impact <decision_impact> [--payment-direction <payment_direction>] `
  [--classification-reason "<答案回來會改變什麼>"]
```

FILTER 不寫 classification，仍使用 `--no-go --tier ... --reason ...`。PASS 缺
`content_type`／`decision_impact`、`capital_commitment` 缺 `payment_direction`，或任何值
不在封閉字彙內時，CLI 必須拒絕且不得改 lead status。triage 完成後固定執行
`engine_b.cli classification-health`；active 缺口回 exit 2。`drain` 會把缺口逐筆列為
`withheld_unclassified_lead`，不讓 `unknown` sentinel 偷走 pq1 slot；已核准的 Decision work order
與其他分類完整的 leads 仍可繼續。trace requeue 不寫 triage（2026-09-26 起只追加 `requeued`），原始那一筆分類照留；原始沒有分類的排回 lead
由 `classification-health` 單獨計數（`requeued_unclassified_count`）並指出 consumer，只補分類、不重判 go／no_go。
停放中、叫得回來、卻沒有分類的 lead 不等排回：`classification-health` 當場以 `dormant_unclassified_count` 紅（2026-10-23，failure log #101），
回填腳本 `--from-json` 也收 parked（no_go 照拒）——一次補完，不讓它們被 watch 一則一則叫醒時才紅。

**`decision_impact` 是判斷核心，也最容易填錯。** 問法固定：*「如果查證結果是 A，什麼會變？
是 B 呢？」*

- 候選或圖上的公司會多一個或少一個 → **`candidate_set`**。
- 某一層多一家或少一家、合格狀態變、客戶第一次具名、出現新的替代路線（讀圖的判讀——護城河還是量——可能翻）
  → **`structure_change`**。
- 兩個答案都不改變候選與讀圖的判讀 → **`confidence_only`**。這是退化態：判讀不會動，只是更確定。
  不是零價值，是最低價值。
- ⚠ **沒有「誰是第一會變」這一格**：跨檔排序已退役（2026-09-22 G1），舊字彙的 `ranking` 自 2026-09-26 起
  不再提供，寫了會被拒收。
- ⚠ **不要因為材料是一手、或關於我們持有的公司，就往上填。** 那正是舊加權總分的病
  （tier＋holdings＋thesis 三個弱理由相加壓過真正的資本承諾事件）。一手性與持股在排序裡
  另有位置，不需要你在這裡替它們加分。

**`payment_direction` 自帶方向性，是四維度裡最難偽造的一項，別填反：**
客戶掏錢綁供應商（NVIDIA 對 COHR 20 億＋2030 產能協議、Micron take-or-pay＋押金）＝真瓶頸；
**供應商付錢或給股權換訂單（POET 以 2,292 萬份認股權證換 Lumilens 訂單）＝不是瓶頸**。
看不出誰付誰就填 `unclear`，**不要猜**。

**分類只排注意力順序。** 它不影響 evidence tier、graph admission、pq2 核准或任何資本 gate；
填錯的代價是多花或少花一點研究 token，不是放行一筆不該放行的東西。

**寬鬆原則的具體操作：** 五要素中，關聯性和可引用性是硬指標（沒關聯、沒有可查核內容 → 直接 FILTER，抽取了也沒用）。新穎性、潛在獨立性與矛盾／反證價值是軟指標；後三者任一項不確定、可能有價值或明確命中時，一律 PASS。不要因為材料反駁現有 thesis、或與既有主題重疊就篩掉——這是「寧可多花一點抽取力氣、也不要悄悄漏掉好線索」的核心（R12）。

### 使用者指定的新領域探索 campaign

只有使用者明確指定 **來源＋時間窗＋研究目的** 時，才可對該批材料套 scoped exploration；
不得把例外變成 daily 全域規則。此時只放寬關聯性的「必須已存在於 `themes.txt`／`TICKER_MAP`」部分：

- 有具名公司／產品／技術機制，且至少有一個可追查的動作、數字、連結或圖片 → PASS；即使公司尚未入圖，仍進 pq1。
- 新領域是否有投資價值尚不確定不是 FILTER 理由；標 `novelty`，由 source-trace 決定能否取得原始 tier 1–2 文件。
- 純績效宣稱、價格喊單、泛市場情緒、只有形容詞、或無法拆出 atomic claim → FILTER。
- 可引用性不放寬；source-trace、evidence tier、prepared RA 與 pq2 graph admission 閘門完全不變。

先把同一事件的 thread、短回覆與重複轉述折成代表性 event，再看 PASS 率。對**已去重且具體的
candidate events**，預期新領域 campaign 的 PASS 率約 50–70%，只作事後稽核是否過嚴／過鬆，
**不是配額**；raw posts 的比例沒有判讀價值。不得為達比例硬放行。若 candidate-event PASS 低於
30%，先檢查是否仍錯用「未追蹤＝無關」；若高於 80%，抽查是否把作者推斷、績效宣稱或無法追源
的敘事誤當可研究 claim。

<!-- triage-criteria:end -->

---

## 輸出格式

每次 routine 執行後，Stage 2 的結果彙整進心跳段 3 的分類層那一行（題材掃描則進它自己的報告）；不開 PR／Issue：

```
## Triage 結果

本次 harvest N 則原始材料。

**通過（M 則）：** 進 priority pq1；完成後以 prepared RA 進 pq2
- [材料摘要] — 判斷理由：[哪一項要素觸發放行]

**篩掉（P 則）：**
- [材料摘要] — 篩掉理由：[關聯性不足 / 無可查核內容]
```

篩掉的項目**必須列出來**，不能悄悄消失——這是使用者事後稽核「篩選有沒有太嚴格」的唯一依據。

---

## 與其他 skill 的分工

| 情況 | 用哪個 skill |
|------|-------------|
| 本機 daily（或互動的題材掃描）判斷一則材料值不值得進 pq1 | 本 skill |
| 使用者自己貼一條推文/新聞，要不要入庫 | `skills/lead-intake`（人在場的 Fast Path，判斷邏輯類似但由人主導） |
| 新公司決定要不要入圖 | `skills/company-onboard`（本 skill 只建議候選，不觸發） |
