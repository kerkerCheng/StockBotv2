# Plans 索引

> **當前工作起點不在這裡。** 進行中的優先序看 [`docs/ROADMAP.md`](../ROADMAP.md) 的 Phase 表。
> 本檔只是歷史 plan 的狀態總表，方便判斷哪份還活著、哪份已被取代或完成。

每份 plan 的 frontmatter 帶 `status`；狀態語意：

- `active` — 尚未完成、仍是有效工作依據。
- `completed` — 產出已落地，僅留作歷史紀錄。
- `superseded` — 被後續 plan 取代（見該檔 `superseded_by`），不要再依它開工。

## 每個 Phase 開工前要有一份 plan（2026-09-22 起）

**分工：便宜模型執行 plan；plan 由強模型（fable）與使用者一起寫。** 執行者跑到 Phase 結案、R2 GO 之後，
若下一個 Phase 在下表沒有 plan 檔，就停在 `AWAITING_HUMAN`，HUMAN SUMMARY 的「下一步」印出下面這段指令，
並在 closeout 報告附「本 Phase 執行中發現、下一 Phase 要決定的問題清單」。使用者切到 fable 開新 session 貼 **`/phase-plan`**（skill 會照下面這段做；不能用 skill 時貼這段原文）：

```
讀 docs/ROADMAP.md 的 Phase <N> 那一列、docs/brainstorms/2026-09-22-graph-first-direction-decision.md、
上一個 Phase 的 closeout 報告（docs/reports/）與它列的待決問題。先 brainstorm：把要我決定的判斷點列出來問我，
不要先寫。定案後照 docs/plans/2026-09-22-001-refactor-phase0-retire-plan.md 的骨架
（核准狀態與進度表、不可越線、Steps 各附改哪裡／怎麼驗、驗收數的是哪一層、已知陷阱、結案 R2 的 WORK_REQUEST）
寫 docs/plans/<日期>-<序號>-<type>-phase<N>-<slug>-plan.md，登記到本檔對照表，commit、push。
```

| Phase | plan 檔 | 狀態 |
|---|---|---|
| 0 拆 | [2026-09-22-001](2026-09-22-001-refactor-phase0-retire-plan.md) | completed（2026-09-23；closeout `docs/reports/2026-09-23-phase0-closeout.md`） |
| 1 等待與心跳 | [2026-09-24-001](2026-09-24-001-feat-phase1-waiting-heartbeat-plan.md) | completed（2026-09-25；closeout `docs/reports/2026-09-25-phase1-closeout.md`；R2 GO） |
| 2 讀圖兩種單位加走圖 | [2026-09-25-001](2026-09-25-001-feat-phase2-reading-units-graph-walk-plan.md) | completed（2026-09-26；closeout `docs/reports/2026-09-26-phase2-closeout.md`；R2 GO） |
| 3 候選狀態加三題 | [2026-09-26-001](2026-09-26-001-feat-phase3-candidate-states-three-questions-plan.md) | completed（2026-09-30；closeout `docs/reports/2026-09-30-phase3-closeout.md`；R2 GO） |
| 4 層中心來源 | [2026-10-01-001](2026-10-01-001-feat-phase4-layer-centric-sources-plan.md) | completed（2026-10-02；closeout `docs/reports/2026-10-02-phase4-closeout.md`；R2 兩輪條件修正後 GO；pq2 [666] 10-02 go） |
| 5 量測 | [2026-10-02-001](2026-10-02-001-feat-phase5-measurement-plan.md) | completed（2026-10-02；closeout `docs/reports/2026-10-02-phase5-closeout.md`；R2 CONDITIONAL_GO 後使用者選 A＝驗收②回查由心跳計數器承載，amendment A4） |
| 6 證據判準 | [2026-10-02-002](2026-10-02-002-feat-phase6-evidence-criteria-plan.md) | completed（2026-10-04；closeout `docs/reports/2026-10-03-phase6-closeout.md`；R2 CONDITIONAL_GO（B1：驗收②等 [670]）→ 使用者 10-03 批次 go → C1＋C2 窄範圍覆核 GO） |
| 7 研究使用與量測（第一期） | [2026-10-04-001](2026-10-04-001-research-phase7-research-edge-plan.md) | completed（2026-12-06 提前一期結案；closeout `docs/reports/2026-12-06-phase7-period1-closeout.md`；日常研究回歸常態運作＋每季健檢） |
| 9A 憲法校準與止血退役 | [2026-12-06-001](2026-12-06-001-refactor-phase9a-foundation-cleanup-plan.md) | completed（2026-12-07；closeout `docs/reports/2026-12-07-phase9a-closeout.md`；結案 R2 C1–C5 修畢覆核 GO） |
| 9B 三條線賠率卡引擎與跨模型防呆 | [2026-12-07-001](2026-12-07-001-feat-phase9b-three-lines-card-plan.md) | completed（2026-12-08；closeout `docs/reports/2026-12-08-phase9b-closeout.md`；結案 R2 CONDITIONAL_GO → 條件修正 → 窄範圍覆核 GO） |
| 9C APP 去蕪存菁大改版 | [2026-12-09-001](2026-12-09-001-feat-phase9c-app-declutter-plan.md) | completed（2026-12-11；closeout `docs/reports/2026-12-10-phase9c-closeout.md`；結案 R2 CONDITIONAL_GO → 條件修正 → 窄範圍覆核 GO；12-11 真排程一格四項都過） |
| 9D SNS 發現地圖、找帳號、缺層閉環與大掃除 | [2026-12-12-001](2026-12-12-001-feat-phase9d-sns-discovery-map-plan.md)（2026-12-12 入庫；使用者同日同意在 9E 影子等待期間提前開，9E 那一列移到下面第二張表並行——本表同時只能有一份 active；重心由「主張對帳本」改成「SNS 指路的發現地圖」＋找帳號（X API 一次性 10 美元、每月 15 美元），修訂 A16；建置段做到 9D.9，9D.10 強模型做第一輪回推後必停一次等使用者讀地圖與提名單；第二段等 9E.10 標 ✅） | active——等待中（2026-12-12 開；9D.0–9D.10 ✅，9D.10 2026-12-14 真排程核對過；第二段 9D.11–9D.13 等 9E.10 標 ✅，依候選部署實際樣本覆核） |

---

| Plan | 主題 | 狀態 |
|------|------|------|
| [001 (2026-06-07)](2026-06-07-001-feat-cpo-vertical-slice-plan.md) | CPO 垂直切片 — 基礎建設 + extract 管線 | completed |
| [002 (2026-06-26)](2026-06-26-002-feat-cpo-vertical-slice-thesis-plan.md) | CPO 垂直切片 v1 — 多文件擴張 + thesis 生成 | completed |
| [003 (2026-06-27)](2026-06-27-003-feat-env-bootstrap-plan.md) | 環境重建 bootstrap | completed |
| [004 (2026-07-08)](2026-07-08-004-feat-investment-query-gap-audit-plan.md) | 投資查詢能力缺口審查 | superseded → 006 |
| [005 (2026-07-08)](2026-07-08-005-feat-second-vertical-slice-plan.md) | 第二條垂直切片 — 工業半導體設備（AMAT/LRCX） | completed |
| [006 (2026-07-10)](2026-07-10-006-feat-personal-investment-advisor-roadmap-plan.md) | Personal Investment Advisor 全 roadmap | superseded → 008 |
| [007a (2026-07-14)](2026-07-14-007-feat-source-trace-upgrade-plan.md) | Source Trace Manual 三入口追源 | superseded → 008 |
| [007b (2026-07-14)](2026-07-14-007-feat-remote-intake-provenance-plan.md) | 遠端入圖 provenance 帳本 | superseded → 008 |
| [008 (2026-07-15)](2026-07-15-008-feat-unified-workplan-plan.md) | 統一工作計畫 — Engine A 品質優先（Phase I–III） | completed（U13 遠端 finalize 由 mobile plan 取代） |
| [mobile (2026-07-16)](2026-07-16-001-feat-mobile-research-action-launch-plan.md) | Mobile Research Action 兩段式協定 | completed |
| [Decision Lab (2026-07-21)](2026-07-21-001-feat-action-oriented-alpha-decision-lab-plan.md) | Engine D／Action-Oriented Alpha Decision Lab v1 | completed |
| [Engine D workflow (2026-07-22)](2026-07-22-001-feat-engine-d-operational-workflow-plan.md) | Raw Signal → Action Card／today brief operational workflow | completed |
| [Daily Approval Loop (2026-07-22)](2026-07-22-002-feat-daily-approval-loop-plan.md) | 每日 harvest／triage／brief／封閉動詞核准迴路（U1–U5） | completed（2026-07-26 由本機 v1.2 rollout 接手） |
| [Daily Approval Loop v1.1 (2026-07-24)](2026-07-24-001-feat-daily-approval-loop-v1-1-plan.md) | 優先研究佇列、可續跑 drain、閉環 evidence-delta、對話式批次核准、MCP leads 同步 | completed（2026-07-26 已建 Codex local daily scheduled task） |
| [Daily Beta Technical Monitor (2026-07-28)](2026-07-28-001-feat-daily-beta-technical-monitor-plan.md) | 固定持倉 universe 的日線 technical observation、beta safe contribution monitor 與 Daily 整合 | completed |
| [Household Capital Authority Phase II-A (2026-07-28)](2026-07-28-002-feat-household-capital-authority-plan.md) | 私人 Capital Authority 唯讀 adapter、point-in-time capital view 與 Daily 四欄輸出 | completed |
| [Portfolio Risk Policy Redesign (2026-07-29)](2026-07-29-001-refactor-portfolio-risk-policy-plan.md) | 只保留 ETF 槓桿／單筆 hard block、known issuer 穿透、drawn debt 與低雜訊事件監控 | completed |
| [Serenity 30-Day Research Campaign (2026-07-29)](2026-07-29-002-feat-serenity-30d-research-campaign-plan.md) | 30 天 X 分頁回補、圖片快取、scoped exploration triage 與 robotics 一手追源 | completed |
| [Phase 0 拆：退役估值鏈、排序驅動、decision_lab 研究側 (2026-09-22)](2026-09-22-001-refactor-phase0-retire-plan.md) | 給便宜模型的完整執行 plan：0a 停跑、0b 四批刪除（先斷 import 再刪）、0c 池子；驗收＝殭屍 grep 差集歸零、Decision Store sha256 不變 | completed（2026-09-23） |
| [Phase 1 等待與心跳 (2026-09-24)](2026-09-24-001-feat-phase1-waiting-heartbeat-plan.md) | 一個 Windows daily（LLM 以 Claude CLI 零工具做 triage 與語意預篩、weekly 退役）、`semantic_condition` watch、反證登記 hook 與補登記、到期轉 pq2 `watch_decision`、心跳改版；驗收＝watch registry 的筆數與狀態 | completed（2026-09-25；closeout `docs/reports/2026-09-25-phase1-closeout.md`；R2 GO） |
| [Phase 2 讀圖兩種單位加走圖 (2026-09-25)](2026-09-25-001-feat-phase2-reading-units-graph-walk-plan.md) | Graph MCP 退役；反向路徑只收競爭關係；讀圖 v3（`unit` 層／插槽、兩半逐字引用由程式核對、反證出處）；插槽視角；強模型寫第一份插槽讀圖；走圖九型問句與 `graph_holes`、`graph_walk` kind；讀圖頁與個股頁讀圖面板；pq1 拿掉結構排序殘留；Phase 1 三個小修；驗收＝讀圖 ledger、走圖命中／母體、state kind | completed（2026-09-26；closeout `docs/reports/2026-09-26-phase2-closeout.md`；R2 GO） |
| [Phase 3 候選狀態加三題 (2026-09-26)](2026-09-26-001-feat-phase3-candidate-states-three-questions-plan.md) | 短評 v2（七格改題、`rides[]`／`disproof[]` 自動登記／`answers`／`candidate_state` 與「可開」前提驗證）；三題稽核區（Engine C 機械歷史回填、EV/S 或 P/S 自家三年百分位、主題等權組、going concern 結構化欄位）；候選狀態板 `candidates` kind 與心跳計數；個股頁首屏／稽核區／readiness 核心換；`record_trade.py` 收據；強模型寫四份 v2 敘事；驗收＝敘事 ledger、watch 連結、三題每檔有值或缺席 kind、收據 | completed（2026-09-30；closeout `docs/reports/2026-09-30-phase3-closeout.md`；R2 GO） |
| [Phase 4 層中心來源 (2026-10-01)](2026-10-01-001-feat-phase4-layer-centric-sources-plan.md) | 名冊補齊與 origin 解析唯一 owner（`display_name` 100/100、`name_aliases`／`execution_symbol`、`publishers.json`、客戶高管具名併 `self_reported`）；packet `layer_enumerations[]`＋`source_type` 字彙＋apply 入口＋SourceDoc section／title 寫回抽取 JSON；sub 字表與 `sub_language_in_quote`、驗收①②③的常駐計數器；走圖第 2 型以讀圖為記憶、lead 只在互動研究啟動時鑄；三個 skill 改寫與 `layer_document` route；稀釋燈改讀新股發行金額＋Engine C CHECK 遷移；四個小修；強模型研究（inp_substrate 資料工、cw_dfb 層文件、AMAT／COHR 兩筆到終局）；驗收＝圖（供給側分布與 evidence class、sub 旗標、origin 解析、section 一致）、走圖、lead registry、RA 紀錄、稽核區稀釋燈 | completed（2026-10-02；closeout `docs/reports/2026-10-02-phase4-closeout.md`；結案 R2 兩輪條件修正後 GO；[666] 10-02 go） |
| [Phase 5 量測 (2026-10-02)](2026-10-02-001-feat-phase5-measurement-plan.md) | 追蹤表三條 lane（live＝trade_log 成交、paper＝第一份 v2 敘事日、history＝舊店入圖日凍結）各印三量與對主題等權組的超額；`record_trade.py --backfill-before-receipts`；圖預測對錯表（終局封閉字彙、錯分「當時已有／之後才出現／未定日」）；計分表接主題等權組基準；候選狀態每日序列；Phase 4 尾巴小修；驗收＝追蹤表、讀圖、計分表、等待 registry、機制存在與否 | completed（2026-10-02） |
| [Phase 6 證據判準 (2026-10-02)](2026-10-02-002-feat-phase6-evidence-criteria-plan.md) | 「算不算外部印證」收成一個 owner（印證來源自己的引文逐字具名主詞、發布者引文不是轉述句；讀圖 independent 核對、插槽視角、層計數器、RA packet 共用）；OpenLight 合併與 nava 定案（scoped 遷移、pq2）；GSR 與 CPO 綜述論文改 `media`、名冊三個寫法與新公司、SourceDoc origin 更正（pq2）；插槽讀圖同級互換算低等級；sub 旗標跟著值走（不進 digest）；稀釋燈只認募資文件（EDGAR 申報清單、Engine C 新表）；結構表逐列錨、APP 自偵舊程式、未收盤 K 棒、預測表改寫規則①、本機 ask 規則、四則 lead 標籤；研究（補具名引文 RA、重讀 stale 讀圖、四檔敘事）；驗收＝圖（逐來源違反 0、降級逐條去向、身分 2 → 0）、讀圖、敘事、稽核區稀釋燈、registry | completed（2026-10-04；closeout `docs/reports/2026-10-03-phase6-closeout.md`） |
| [Phase 7 研究使用與量測 (2026-10-04)](2026-10-04-001-research-phase7-research-edge-plan.md) | 持續型研究期（第一期 2026-10-04～12-06 結案）：預先登記十個 edge 假說與 14 個 case、T0 凍結；外部雷達 56 天試驗（裁定續留）；兩波研究與 Q3 財報季裁決 | completed（2026-12-06 一期結案） |
| [Phase 9A 憲法校準與止血退役 (2026-12-06)](2026-12-06-001-refactor-phase9a-foundation-cleanup-plan.md) | 憲法校準（B 軌為主＋A 軌小注、三條線賠率卡、拆 100 億市值門檻）、Phase 7 一期結案、鬆綁 `pe_forward` 與舊三年百分位硬擋、心跳與物化效能止血、退役孤兒空轉與精簡行政待辦；驗收＝機制、物化／心跳秒數、`event_watches` 零流失、R2 GO | completed（2026-12-07；closeout `docs/reports/2026-12-07-phase9a-closeout.md`） |
| [Phase 9B 三條線賠率卡引擎與跨模型防呆 (2026-12-07)](2026-12-07-001-feat-phase9b-three-lines-card-plan.md) | 純 Python 三條線引擎 `alpha/three_lines.py`：快篩（只印事實與現價反推行、單一泛用換算尺、不下判定）＋做深卡（財報三陷阱必填、低谷與做滿情境、一個常態倍數區間只能往保守調、兩面警示旗）、輸入兩道機械核對、append-only 假設帳本與給 9C 的 view；先出六張卡（四檔示範對照 12-06 手工卡＋兩檔做深）給使用者讀，再定旗的門檻並升級偵探與故事頁兩份 skill | completed（2026-12-08；closeout `docs/reports/2026-12-08-phase9b-closeout.md`） |
| [Phase 9C APP 去蕪存菁大改版 (2026-12-09)](2026-12-09-001-feat-phase9c-app-declutter-plan.md) | 每一檔個股頁頂端整寬走勢圖＋現價（讀本機日線，物化不再逐檔連外）；做深頁系統框只留七樣、三條線卡拆四塊接進故事；沒做深頁極簡；首頁健康度條＋候選一檔一行（不提供排序）；每日頁可開只印檔數與變動、加「碰到哪一層」與「圖上還沒有的層」；卡過期進待做清單、假設檔營收倍率把關、沒有敘事的大買家不產頁；使用者兩次讀過之後拆舊（artifact 的鍵、前端死函式、5 條路由） | completed（2026-12-11） |
| [Phase 9E daily 機械步驟＋drain 自動化 (2026-12-10)](2026-12-10-001-feat-phase9e-daily-drain-automation-plan.md) | 研究的一輪有終點（排最前）：待做清單每格標歸誰、一輪收尾印結帳、不再因為流進新東西叫使用者去清、research-drain 的規定與用詞照終點重整；等待預篩的單位改成「一條等待 × 一份文件」並照文件平行、份數上限改時限、長文件給全文（順帶關掉 failure log #209：同一刻比中的其餘文件被算成看過）；預篩說無關的由程式歸位——先影子 4 週、判定時不給看預篩結論，使用者看過數字才放手，放手時盲抽 5%＋漏判那一類退回人判＋`AGENTS.md` 改一句；線索先由 Sonnet 小工分「直接停放／值得追」——影子 2 週、已入圖／已備包／使用者點名的被判停放 0 則才放行；短版頂端「入圖包／敘事換版／等待觸及」三格；開發過夜收進旁支 commit | active——影子等待，和 9D 並行（2026-12-10 入庫、2026-12-11 轉 active；9E.1–9E.7 ✅ 2026-12-11——9E.5 的 R2 NO_GO 修正後兩位窄範圍覆核 GO；9E.8 ✅ 2026-12-12 真排程核對寫齊；檢查點 A、B 的原日期只看進度，依[12-16 量測修訂](2026-12-16-001-fix-writer-safety-9e-measurement.md)分別重計。**2026-12-12 使用者同意 9D 提前開，本列自上表移到這裡**——續跑由使用者指名：`/phase-run docs/plans/2026-12-10-001-feat-phase9e-daily-drain-automation-plan.md`） |
| [台股歷史股數 (2026-10-05)](2026-10-05-001-feat-tw-historical-shares-proposal.md) | Phase 7 旁支 PLAN_PROPOSAL（Z2）：海外財報來源①格——台股季報股數進 Engine C，三題對台股由缺席變有值 | completed（2026-10-05 使用者 go；R2 CONDITIONAL_GO 兩條條件已修） |
| [多主題等權組 (2026-10-05)](2026-10-05-002-feat-multi-theme-cohort-proposal.md) | Phase 7 旁支 PLAN_PROPOSAL（Z2）：追蹤表與計分表的組基準改成每一列用自己所屬的組；題材 ledger 以題材分組 | completed（S1 ✅ 2026-10-06 複審 GO；S2 兩鏈的組 [713]、[714] 10-06 go） |
| [雷達精進 C (2026-10-21)](2026-10-21-001-feat-radar-impact-mapping-plan.md) | Phase 7 旁支 PLAN_PROPOSAL（Z2）：一則 lead 碰到哪些敘事／讀圖／在盯條件（確定性對照）、每日摘要「可能怎麼影響」、雷達主題層加讀過的層每日輪替、停放前處置對照 | completed（2026-10-21 使用者「全部 go」；C1–C4） |
| [日韓財報來源 (2026-10-21)](2026-10-21-002-feat-jp-kr-filings-plan.md) | Phase 7 旁支 PLAN_PROPOSAL（Z2）：海外財報來源③日本 EDINET、④韓國 OpenDART 進 Engine C，三題對日韓由缺席變有值 | completed（2026-10-21 使用者「日韓 AAA」；S1–S4 落地，R2 複審條件已修於 `9b944682`——最終 verdict 沒有另記） |
| [Phase 7 開發批次二 (2026-10-21)](2026-10-21-003-dev-phase7-batch2-plan.md) | Phase 7 A12：failure log 過 gate 的 15 條＋#90 合成一份 PLAN_PROPOSAL（E1–E15，依擋不擋研究排序） | ✅ 10-21（E14 照 Q5 B 不做；E15 真資料驗收待 10-23 daily） |
| [待做清單涵蓋 (2026-10-22)](2026-10-22-001-dev-todo-coverage-plan.md) | 使用者指示：短版 ⑤ 成為「歸零＝不漏球」的唯一清單＋涵蓋登記表與測試；②④ 呈現改版、新進窗 | ✅ 10-22 |
| [Phase 7 開發批次三 (2026-11-01)](2026-11-01-001-dev-phase7-batch3-plan.md) | 使用者「除了 S6 都可以直接做」：A 邊緣門檻的遲滯與在門檻上計數器、B 週額度常駐計數器、C 敘事 stale ②④＋寫入端拒收、D 成交紀錄 8 個遺留（R2）、E 20-F 封面股數 | ✅ 11-03（A、B 11-01；C 11-03；D 11-03（R2 NO_GO → 照修法修正 → 窄範圍覆核 GO）；E 11-03（1A 2A）；S6 不在本批——設計已出，住個股頁 schema plan，待選兩題） |
| [敘事事實句綁逐字錨點 (2026-11-13)](2026-11-13-001-dev-fact-anchor-plan.md) | Phase 7 旁支 PLAN_PROPOSAL（Z2）：錨點另存一份 append-only 紀錄、用句子指紋對回去（不改敘事格式）；A 紀錄＋寫入命令＋比對只印＋⑤ 一格、B 回填可開與已持有、C 重放 11-13 那 27 份量命中率（failure log #163） | active（使用者 2026-11-13「照你推薦做吧」核准三題、同日「自家句 A」；A ✅、A2 ✅ 11-13、B ◐（排進每次 drain；剩多少讀短版 ⑤「事實句還沒錨點」）、C ○） |
| [偵探回溯：起漲點前看 (2026-11-18)](2026-11-18-001-dev-detective-backtest-plan.md) | Phase 7 旁支 PLAN_PROPOSAL（Z2）：起漲點＝半年內達 2 倍的起點、提前 8 週回溯；每組 3 贏家＋2 同題材對照（Q3W 名單外、封存不告訴誰是誰）；清淨組（回溯日 ≥ 2026-07-01）照名、遮名組遮名，分開記；A 機制、B1 一案、B2 其餘（開跑前問）、C 一句結論 | completed 2026-11-18（清淨組 5 案：配對分辨 2／6、看不出 → 停在校準用途；遮名組沒跑，2026-11-19 使用者「關吧」關閉） |
| [盲點審查修法 (2026-11-02)](2026-11-02-001-dev-blind-spot-remediation-proposal.md) | Phase 7 旁支 PLAN_PROPOSAL（Z2）：整體盲點審查（`docs/reports/2026-11-01-system-blind-spot-audit.md`）的 24 條修法——Q3W 裁決回填、drain 觸發改看進展格、只差已定價進待你決定、可開分起始與加碼兩道門、看了沒買的 A5 載體、入圖包把關四層、開發提案分兩組 | active——開發部分做完（11-03 使用者「Ok 做完吧」核准 §6 AGENTS diff 與 §7 兩個契約，各項 commit 見 §8；11-04 第 17、18＋16 條 R2 條件修正 `cd14c7b8`）；剩研究項：第 14 條結果順延到 12-17（使用者 11-10「月營收量測順延到 12 月」）、③影子重寫 2026-12 起；第 11 條 AXT 第三季 10-Q 11-13 已複查，thesis 經 [936] 轉 retired（[896] 同日 drop） |
| [只差已定價與等回落的出口 (2026-11-01)](2026-11-01-002-dev-priced-wait-proposal.md) | Phase 7 旁支 PLAN_PROPOSAL（Z2）：P0 候選板標出只差已定價、P1 等回落重開條件、P2 已定價併回可開、P3 alpha 格只觀測（failure log #123、#124；雲端 session） | 完成（2026-11-01 使用者「兩點都照你建議吧」：P3 ✅；P2 ✅ 2026-11-03 由盲點修法第 18＋16 條落地（`3c4a223b`：等回落併回可開）——P0「只差已定價」、P1「重開條件」同日隨等回落退役，P1 的「drain 補寫重開」不再做）——不是 active，/phase-run 不接 |
| [Phase 8 個股故事頁進 APP (2026-11-26)](2026-11-26-001-feat-phase8-story-page-app-plan.md) | 使用者 2026-11-26 簽 S4 修正案、答完收斂五題：故事頁的帳（HTML 片段＋宣告，一版對一版敘事）與機械檢查、APP 個股頁換新框架（故事 → 系統裡的它；沒做深的印短故事）、故事和系統對不上的三種進待做清單、「做深這一檔」按鈕與冷讀包、畫圖工具、三頁搬進 APP；偵探＝蒐證＋拼線索＋落帳、故事頁＝呈現的分工已寫進兩份 skill | completed（2026-11-27；closeout `docs/reports/2026-11-27-phase8-closeout.md`；結案 R2 CONDITIONAL_GO，兩條當下修、一條列待決，窄範圍覆核 GO；五題使用者 11-27 已答（closeout §5）。Phase 7 是持續型，佔著上表唯一的 active，所以本列不在上表） |
| [個股頁 schema (2026-10-05)](2026-10-05-003-feat-stock-page-schema-proposal.md) | Phase 7 旁支 PLAN_PROPOSAL（Z3）：十三塊 schema、層說明 ledger、需求錨序列、填得滿表 | completed（2026-11-03；**S0–S5 ✅ 2026-10-05 → 10-15、S6 維護 ✅ 2026-11-03（使用者「S6 1A 2A」）**；S1 v1.0 凍結 2026-10-07（brainstorm §15）；各 Step 歷程見該檔 Steps 表與 amendment；之後的回饋進 `docs/feedback/stock-page.jsonl`） |

**Phase 8 個股故事頁進 APP 已結案（2026-11-27）**——plan `2026-11-26-001-feat-phase8-story-page-app-plan.md`、closeout `docs/reports/2026-11-27-phase8-closeout.md`
（五題使用者 11-27 已答，見 §5）；登記在上面第二張表，不在「Phase ↔ plan」那張表，因為那張表的 active 只能有一份。

**目前 active：Phase 9D（SNS 發現地圖、找帳號、缺層閉環與大掃除）**——plan `2026-12-12-001-feat-phase9d-sns-discovery-map-plan.md`（2026-12-12 入庫；使用者同日同意在 9E 影子等待期間提前開），
**第一段做完、等待中**（9D.0–9D.10 ✅；9D.10 的第一輪回推與使用者讀地圖 2026-12-13、真排程核對 12-14）；第二段 9D.11–9D.13 等 9E.10 標 ✅（不能以原日期自動解鎖），
到時貼 `/phase-run` 從 9D.11 接續。等待期間每天自己會出現的：心跳「找帳號」那一行（花費、影子試用、上次每週那一步）與待做清單的格。
**並行：Phase 9E（daily 機械步驟＋drain 自動化）影子等待中**——plan `2026-12-10-001-feat-phase9e-daily-drain-automation-plan.md`，登記在上面第二張表（「Phase ↔ plan」那張表的 active 只能有一份）。
9E.1–9E.8 ✅；9E.9 需同一部署分流影子滿 14 天且受保護樣本 ≥ 20，9E.10 歸位影子另計 28 天。原 12-26、2027-01-09 看進度，心跳全期值不能單獨放行，見[量測修訂](2026-12-16-001-fix-writer-safety-9e-measurement.md)；到時由使用者指名續跑：
`/phase-run docs/plans/2026-12-10-001-feat-phase9e-daily-drain-automation-plan.md`。9D 在 9E.10 標 ✅ 之前不改的東西住 9D plan §0 第 1 條；兩份 plan 不同時寫主樹，9E 有日期的 Step 優先。
Phase 9 分 9A ✅ 止血退役 → 9B ✅ 三條線引擎與跨模型防呆 → 9C ✅ APP 去蕪存菁（closeout `docs/reports/2026-12-10-phase9c-closeout.md`）→
9E ▶ daily 機械步驟＋drain 自動化（2026-12-10 使用者定排在 9D 之前；建置做完、影子等待中）∥ **9D ▶ SNS 發現地圖、找帳號、缺層閉環與大掃除**（2026-12-12 使用者同意提前開）。排程現況住 [`OPERATIONS.md`](../OPERATIONS.md)「Daily」：Windows 工作排程跑 `crons/daily_task.py`（並觸發 `StockBotv2-Drain` B 試跑），weekly 2026-09-24 退役。
