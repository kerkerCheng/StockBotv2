# docs/brainstorms — 讀哪些、不讀哪些（2026-09-22 起）

> **規則：新 session 只讀「現行」與「設計來源」兩類；「已封存」的不要讀。** 每個已封存檔的開頭都有同樣的 banner，
> 直接打開也擋得住。本表是分類的 SSOT；新增 brainstorm 檔時在這裡登記一列（L16：分類要跟著資料走）。
> 分類判準：這份檔的決定是否已被更新的決定紀錄整併或取代？是 → 已封存；它是否仍是某個現行機制的設計來源？是 → 設計來源。

## 現行

| 檔 | 用途 |
|---|---|
| [`2026-09-22-graph-first-direction-decision.md`](2026-09-22-graph-first-direction-decision.md) | 方向決定紀錄 G1–G12；AGENTS.md、development-flow、ROADMAP、實作 plan 全部從它導出 |

## 設計來源仍有效（實作前要讀；衝突時以決定紀錄為準）

| 檔 | 為什麼還要讀 |
|---|---|
| [`2026-09-17-structural-reading-layer.md`](2026-09-17-structural-reading-layer.md) | G5 擴充它（加插槽讀圖 kind）；實作前要讀 |
| [`2026-09-18-verbatim-never-reaches-the-decision.md`](2026-09-18-verbatim-never-reaches-the-decision.md) | L18 的量測與架構；走圖與讀圖必須消費逐字 |
| [`2026-08-31-event-watch-module-requirements.md`](2026-08-31-event-watch-module-requirements.md) | G7 擴充它（加語意條件 kind）；實作前要讀 |
| [`2026-10-04-phase7-research-edge-proposal.md`](2026-10-04-phase7-research-edge-proposal.md) | Phase 7（研究使用與量測）的能力盤點、failure analysis、十個 edge 假說、回放與前瞻評估設計、campaign 驗證集、§13 決策流程（APP 的組織原則）；使用者 2026-10-04 定案，Phase 7 plan 從它導出 |
| [`2026-10-28-app-attention-ia.md`](2026-10-28-app-attention-ia.md) | APP 照使用者問題重組：11 頁收成 5 頁、首頁 compact、圖頁骨架＝層、成績單不排序、「問 Claude」橋；「圖的哪裡有機會」的 zoom-out；發現紀錄 F1–F4（**活的**）。使用者 2026-10-28 照推薦定案 |
| [`2026-10-05-stock-page-schema.md`](2026-10-05-stock-page-schema.md) | 個股頁 schema：十三塊、單位（題材錨／路徑／層／插槽／公司／事件）、十一條規則、七檔測試集與填得滿表、三檔錨點與時光機、「量 → 錢 → 價」、發現紀錄與回饋紀錄（**活的**，每輪往下加）；S1 凍結判準達成（2026-10-06）、v1.0 等 §14.1 ②③④ 與負錨點驗收；2026-10-06 amendment：S4 層說明升主產品並提前、四段規格、S5 等三份層說明；PLAN_PROPOSAL `plans/2026-10-05-003` |
| [`2026-11-25-story-question-list-goal.md`](2026-11-25-story-question-list-goal.md) | **使用者 2026-11-25 指示**——Phase 8 現行的設計來源：個股故事的問題清單（消費端）。目標「每一檔照清單一次寫到九成」與量法（讀後清單外的問題不超過一條）；使用者 2026-11-24 晚到 11-25 的原話依序；定了的、執行者補的、還沒定的三分；五欄修正案；步驟 S1–S4 與停點；發現紀錄 F1–F16（**活的**）；§8 S4 修正案（2026-11-26 簽）；§9 同日收斂——五題與答案、定案的分工（偵探＝蒐證＋拼線索＋落帳，故事頁＝呈現）、進 APP 的形狀、`AGENTS.md` 被換掉的兩句原文。清單本身住 `skills/stock-story/SKILL.md`，成績單住 `docs/reports/phase8/story-question-log.md`，開發 plan 住 `docs/plans/2026-11-26-001-feat-phase8-story-page-app-plan.md` |
| [`2026-11-24-playbook-replay-regoal.md`](2026-11-24-playbook-replay-regoal.md) | **回放已於 2026-11-25 停做（上一列取代它成為 Phase 8 現行的設計來源），不要照它開工；仍有效的只有切題三條、已交付的卡與帳怎麼讀、盤點與發現紀錄。** SIGNED（使用者 2026-11-24「可以簽」）——歷史劇本回放的目標重定：成品＝帶分母的對照表再接到對照讀法；層的名單由「從錨照點名關係往上走兩手、全收」給，四種記號當欄位不當入選條件；先考試（今天的讀圖當考卷）再回放；切題三條；事後知識的漏點與擋法；兩手怎麼走的實作草案與真的走一次的結果；盤點與發現紀錄 |
| [`2026-11-21-playbook-replay-design-v3.md`](2026-11-21-playbook-replay-design-v3.md) | **回放部分（§3 的順序、§7–§9 與檔尾兩個修正案的相關段）已於 2026-11-24 由上一列取代，不要照它開工；只有 §4–§5（賭注句與今天的一頁）與檔尾的歷程紀錄仍有效。** SIGNED（使用者 2026-11-22「簽 補」；R2 兩輪五位與一位窄範圍複核的條件都已落字）——歷史劇本回放：先交今天能用的（A0 賭注句與對帳日曆、A1 機械回放 H16 與「今天的一頁」），回放語料（Phase 8）排在後面而且變窄（試點 0 買家口徑時間線 → 機制 → ABF → 擴段；每層對照表延後）；確認型只有 H16（先零結果乾跑、季內排列檢定），其餘全部描述型；ROADMAP 兩列與 phase-run 步驟 1 的逐字草稿（簽核後才改）。第一、二版與兩輪審查紀錄見已封存 |
| [`2026-11-22-a0-bet-line-proposal.md`](2026-11-22-a0-bet-line-proposal.md) | **SIGNED（使用者 2026-11-22「A0 1b 2B 3b，S1–S3 做」）**——A0 賭注句與對帳日曆：賭注句住故事那一本、對帳日讀何時格的日子與名冊、認錯看哪一條由寫的人指；試跑基準、形狀、Step 與驗收 |
| [`2026-12-07-sns-radar-decompose-loop.md`](2026-12-07-sns-radar-decompose-loop.md) | **Phase 9C／9D 設計來源（定方向與精神）**——SNS 角色（技術岔路站隊／擁擠度溫度計／帳號汰換）、雷達台廠中文法說覆蓋、打通「雷達／SNS → 舊錨未知子層 `decompose` 鑄號」閉環與 L15 防胖新陳代謝（高門檻進場、只養薄層、舊層休眠）、APP 每日頁承接大事對層與缺層線索 |
| [`2026-12-09-drain-automation-fanout-trial.md`](2026-12-09-drain-automation-fanout-trial.md) | **Phase 9E 設計來源（起頭；細節待開 plan）**——使用者 2026-12-09 的原話與目的（daily 機械步驟＋drain 更自動、更完整、更快）；drain 把力氣花在哪的實測（排程 drain 三天、線索 30 天終局、等待判定歷史、「預篩沒看過」的成因、10 份上限的來歷）；5 位平行小工試跑的設計、結果與它回答不了的；定了的、執行者的推薦、開 plan 要問的八題；ROADMAP 修訂 A7 五欄 |
| [每日心跳與週期性資料維護](2026-12-29-daily-data-maintenance.md) | 2026-12-29 使用者偏好，供後續設計投資觀察與資料維護時參考。 |

## 歷史證據（只在引用實測數字時讀）

| 檔 | 內容 |
|---|---|
| [`2026-07-31-leverage-glide-path-requirements.md`](2026-07-31-leverage-glide-path-requirements.md) | beta 訊號三次實測的完整證據；只在引用那些數字時讀 |

## 已封存（不要再讀；只為歷史稽核保留）

| 檔 | 為什麼不用再讀 |
|---|---|
| [`2026-11-21-playbook-replay-design-v2.md`](2026-11-21-playbook-replay-design-v2.md) | 歷史劇本回放第二版；R2 第二輪三位都回 CONDITIONAL_GO，條件落在第三版。只有檔尾的第二輪審查紀錄（逐條處置）仍被第三版引用 |
| [`2026-11-20-historical-playbook-replay-design.md`](2026-11-20-historical-playbook-replay-design.md) | 歷史劇本回放第一版；選案規則被乾跑否定（`docs/reports/2026-11-20-replay-episode-detection-dryrun.md`），已由 2026-11-21 第二版取代。只有檔尾的 R2 第一輪審查紀錄仍被第二版引用 |
| [`2026-09-21-graph-consumption-vs-ranking.md`](2026-09-21-graph-consumption-vs-ranking.md) | 待否證素材；採納的部分已整併進決定紀錄，未採納的不再追 |
| [`2026-09-16-alpha-edge-new-session-prompt.md`](2026-09-16-alpha-edge-new-session-prompt.md) | 舊路線的啟動 prompt；新啟動 prompt 由重建後的 ROADMAP 導出 |
| [`2026-09-16-alpha-edge-phase1-plan.md`](2026-09-16-alpha-edge-phase1-plan.md) | Phase 1 已結案，且其驗收行（排序出現台股）正是 G1 退役的對象 |
| [`2026-09-17-alpha-edge-phase2-plan.md`](2026-09-17-alpha-edge-phase2-plan.md) | Phase 2 已結案；心跳三層規格已抄進 AGENTS／ARCHITECTURE |
| [`2026-09-17-alpha-edge-phase3-plan.md`](2026-09-17-alpha-edge-phase3-plan.md) | Phase 3 已結案 |
| [`2026-09-17-no-evidence-case-zoom-out.md`](2026-09-17-no-evidence-case-zoom-out.md) | 方案建立在估值層之上；G3 停跑估值後失效。Abstention 紀錄本身仍在 ledger |
| [`2026-09-16-alpha-edge-discovery-requirements.md`](2026-09-16-alpha-edge-discovery-requirements.md) | D0–D15 中仍有效的（不給尺寸、realized 只提醒、覆蓋厚薄、beta 凍結、Daily 三層、Sheet 部位真相、power-law 統計量、X 帳號計分表）已抄進 AGENTS.md；被取代的（D8 補三格讓籃子非空、排序相關）由 G1／G6 取代。讀 AGENTS.md 即可 |
| [`2026-08-31-industry-sector-ranking-requirements.md`](2026-08-31-industry-sector-ranking-requirements.md) | 排序分產業組；G1 退役排序 |
| [`2026-08-21-research-attention-allocation-requirements.md`](2026-08-21-research-attention-allocation-requirements.md) | 注意力分配改由圖報洞＋lead 並行（G2）；decompose 入口的 SSOT 是 skills/system-decompose |
| [`2026-08-18-alpha-live-user-sized-requirements.md`](2026-08-18-alpha-live-user-sized-requirements.md) | §8 是 rank_bottlenecks 的設計依據（G1 退役）；「不給尺寸」已在 AGENTS.md |
| [`2026-08-13-capital-expression-direction-requirements.md`](2026-08-13-capital-expression-direction-requirements.md) | 資本表達層已於 2026-08-28 整組移除 |
| [`2026-08-02-confidence-axes-restructure-requirements.md`](2026-08-02-confidence-axes-restructure-requirements.md) | 五軸重構在「明確不排程」清單 |
| [`2026-07-26-next-phase-operating-model-requirements.md`](2026-07-26-next-phase-operating-model-requirements.md) | 舊 operating model；現行分工住 ARCHITECTURE／OPERATIONS |
| [`2026-07-26-alpha-beta-sleeve-workflow-requirements.md`](2026-07-26-alpha-beta-sleeve-workflow-requirements.md) | beta 開發凍結；sleeve 規則已在 AGENTS.md 資本與風控 |
| [`2026-07-13-source-trace-upgrade-requirements.md`](2026-07-13-source-trace-upgrade-requirements.md) | SSOT 是 skills/source-trace/SKILL.md |
| [`2026-08-31-unverified-screenshot-leads-requirements.md`](2026-08-31-unverified-screenshot-leads-requirements.md) | 已實作；SSOT 是 OPERATIONS「截圖假設層」 |
