# 段 4 走圖：12-03 新命中逐筆終局（2026-12-03）

> 主 session 讀節點自己的結構讀圖與入圖包後處置（沒有開判定 workflow）。**point-in-time 紀錄，不是 current-state truth**（AGENTS）；現值以 `python -m query.graph_walk` 為準。終局字彙同 [10-17 那份](graph-walk-terminals-2026-10-17.md)。

**今天的命中：** 58 筆，逐筆對過 [10-17](graph-walk-terminals-2026-10-17.md)、[10-22](graph-walk-terminals-2026-10-22.md)、[10-27](graph-walk-terminals-2026-10-27.md)、[10-28](graph-walk-terminals-2026-10-28.md)、[11-07](graph-walk-terminals-2026-11-07.md)、[11-29](graph-walk-terminals-2026-11-29.md) 六份終局表（同型同主詞比對，`library/private/wf_tmp/diff_gw_terminals_strict.py`）：56 筆照舊；新的 1 筆在下表。另 1 筆第 4 型（`tech:advanced_packaging` 讀圖該重讀）今天換版讀圖 `sr_c0cabe55251da9c8` 後已不再命中，不列。

| 型 | 命中 | 終局 | 理由（摘要） | 處置／指標 |
|---|---|---|---|---|
| 6 供貨走不到錨 | `co:powell_industries` | packet | [1003]（12-03 入圖）建的配電開關設備層只有 Powell 一條供給邊、需求側 0 條。四家買方的一手（IREN FY2026 10-K、Core Scientific FY2025 10-K、Anthropic S-1、Nscale S-1）早已在圖上、引文逐字寫了 switchgear，10 月抽取時圖上沒有這一層、只抽了變壓器的邊。照更正走廊重抽同一份文件（舊邊一字不動），補四條「依賴配電開關設備」與兩條「AI 算力帶動配電開關設備」的邊；買方沒寫電壓等級，對到配電段是判斷、每條 claim 寫明。Fermi 10-K 寫的是 high-voltage switchgear（變電所段），不對到本層。 | 入圖包 [1008]（`ra_8f06362409521b22fc67a44eebeaa6a3`，乾跑：不改任何既有節點、SourceDoc、claim）；go 後這一筆走得到錨、命中消失，配電開關設備層讀圖 `sr_82034683dc494add`（undecided）要換版。 |
