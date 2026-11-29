# 段 4 走圖：11-29 新命中逐筆終局（2026-11-29）

> 主 session 讀節點自己的結構讀圖與兩份入圖包後處置（沒有開判定 workflow）。**point-in-time 紀錄，不是 current-state truth**（AGENTS）；現值以 `python -m query.graph_walk` 為準。終局字彙同 [10-17 那份](graph-walk-terminals-2026-10-17.md)。

**今天九型的命中：** ①0／12｜②0／12｜③3／8｜④0／96｜⑤0／0｜⑥10／214｜⑦14／205｜⑧6／256｜⑨23／264，共 56 筆。逐筆對過 [10-17](graph-walk-terminals-2026-10-17.md)、[10-22](graph-walk-terminals-2026-10-22.md)、[10-27](graph-walk-terminals-2026-10-27.md)、[10-28](graph-walk-terminals-2026-10-28.md)、[11-07](graph-walk-terminals-2026-11-07.md) 五份終局表，**這次改成同型同主詞比對**：同一行要同時有型別標記（`| 6 `、`第 6 型`、型別 key 或短名）與主詞，重複節點要兩端在同一行。55 筆照舊，新的只有下面 1 筆。

| 型 | 命中 | 終局 | 理由（摘要） | 處置／指標 |
|---|---|---|---|---|
| 6 供貨走不到錨 | `co:sandisk` | intentional | Sandisk 是 [879]（10-27 入圖）帶進來的：那一包只建 Micron、Sandisk 兩家 NAND 製造商對 `tech:nand` 的供貨邊。入圖包「反向證據與缺口」①寫明兩家都是大型股，NAND 製造這一層沒有邊緣標的；邊緣的機會若有，會在上游設備、材料，或 SLC／HBF 的新變體。`tech:nand` 的需求側在圖上是 0 條，原因有兩層，兩層都是入圖包寫明的刻意。①同日 [878] 開了推論儲存層 `tech:ai_context_memory_storage`（NVIDIA BlueField-4 新聞稿、Micron 9650 SSD 新聞稿），但原文沒寫 NAND，所以不建 NAND 接到它的邊（L6）。②那一層自己也走不到錨：記憶體組的錨只登記 HBM 與 DRAM，[878] 寫明「要不要把它登記成錨是另一個決定」。庫內唯一把 NAND 接到 AI 的一手，是 Micron 10-K 的自述「G9 NAND-based PCIe Gen6 high-performance data center SSDs, which accelerate AI training and inference workloads」。這句掛在 Micron 自己的供貨邊上，接的是資料中心 SSD，不是任何已登記的錨。所以今天沒有一手能補需求邊。就算把推論儲存層登成錨，NAND 也接不上去，這筆照樣亮；go 不會讓任何讀圖或敘事的數字變，所以**不為它鑄登錨的號**。命中恆亮，同 Hammond、Ouster、Navitas 那一型。 | 等待由 decompose NAND／HBF（[877]）的 8 題停放承接（awaiting_named_disclosure，觸發公司含 co:sandisk、co:sk_hynix、co:samsung、co:nvidia）。其中 SLC 類低延遲 NAND 那一題 `lead_5d94167c132d40df8dd8288df58d0811` 問的正是誰在買。SNDK 目前沒有現行敘事。 |

## 比對方法更正（failure log #179）

10-28 與 11-07 兩次比對都用 `library/private/wf_tmp/diff_gw_terminals*.py`：只要 id 字串出現在任何一份表、任何一行，就算見過。`co:sandisk` 因此被算成見過，因為 10-22 表裡有一句「第 5 型 3 筆（…co:sandisk×2＝非倍率大型股）」。結果第 6 型這一筆從 10-28（[879] apply）到今天，4 週沒有判過。

今天改用同型同主詞比對（`library/private/wf_tmp/diff_gw_terminals_strict.py`）。另有 3 對重複節點只在 10-22 表出現：`tech:deposition_etch_clean ↔ tech:semiconductor_manufacturing_equipment`、`tech:icaps ↔ tech:non_leading_edge_fab`、`tech:pump_laser ↔ tech:raman_pump_laser`。那份表的列沒有型別欄，所以比對不到型別標記；這是表格格式的差異，不是漏判，三對都判 keep_separate。

照舊、但要知道的一筆：`tech:silicon_photonics ↔ tech:silicon_photonics_pic` 10-17 判同一件事（same_merge），但沒鑄號，卡在 failure log #73。舊 id 上有 2 筆 assertion 的來源文件 `coherent-corp-cohr-discusses-photonics-innovation-and-data-center-communications-at-ofc_march_17` 至今沒有抽取檔（`extractions/` 只有 3 月 25 日那份 `coherent_ofc_march25.json`），所以重載遷移仍然走不通。
