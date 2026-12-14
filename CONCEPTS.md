# Concepts

Shared domain vocabulary for this project — entities, named processes, and status concepts with project-specific meaning. Seeded with core domain vocabulary from the knowledge graph area, then accretes as ce-compound and ce-compound-refresh process learnings; direct edits are fine. Glossary only, not a spec or catch-all.

---

## Knowledge Graph (Engine A)

### Claim
A structured, evidence-backed statement extracted from a source document and stored as a node in the property graph. Each Claim has a `demand_proof_level` (confirmed/guided/inferred/speculative), a `confidence` score, a `disproof_condition`, and links to one or more subject Entity nodes via ABOUT edges. Distinguished from a raw quote: a Claim is an LLM-synthesized assertion about a node's properties or relationships, anchored to the source quote(s) that support it.

### Entity Node
A node in the Neo4j property graph representing a real-world concept (Company, TechNode, Material, Product, Standard, or Person). Each Entity has a mandatory `abstraction_level`, `role`, `confidence`, and `source_ids[]`. Entity and Claim are the two primary node types; Claim is a subtype of Entity in the graph label model.

### Supply Edge
A directed edge between two Entity nodes representing a supply chain relationship (`supplies_to`, `is_component_of`, `depends_on`, etc.). Supply Edges carry bottleneck attributes (`substitutability`, `sole_source`, `lead_time`, `qualification_status`) and must have `source_ids[]` and `confidence`. Bottleneck analysis operates on Supply Edges, not on node attributes.

### Abstraction Level
The supply chain stack layer a node belongs to. Ordered from demand to foundational material:
`end_demand` → `network_systems` → `module_subsystem` → `device_chip` → `test_yield` → `foundry_packaging` → `equipment_epitaxy` → `materials_substrate`
Used to identify which layer of the supply chain a constraint or bottleneck sits in.

### Evidence Tier
A 4-level classification of source document reliability applied to every Claim and Edge:
1. **strongest** — filings, earnings call transcripts, IR materials, direct customer/supplier disclosures
2. **strong** — official vendor list changes, design-win announcements, capacity expansion notices
3. **medium** — credible industry reports, broker research summaries
4. **weak** — social posts, unverified forum claims

Evidence tier determines how much a source contributes to `confidence` scoring.

### 五套並列的證據強度欄位（不得壓成一個分數）

專案裡有**五個**互不等價的「證據有多強」欄位。它們刻意並列，因為每一個回答不同的問題；
把它們壓成一個綜合分數會讓「誰說的」「多少人說」「說得多確定」互相補償。
判準與禁令在 `AGENTS.md`；這裡只定義各是什麼。

| 欄位 | 回答什麼 | 值域 |
|---|---|---|
| `evidence_tier` | **這份文件多可靠？**（來源型態） | 1–4，1 最強（見上） |
| `evidence_class` | **誰在替這條邊背書？**（來源獨立性） | `externally_corroborated` ＞ `counterparty_joint` ＞ `self_reported_costly` ＝ `buyer_self_reported_costly` ＝ `related_party_costly` ＞ `needs_review` ＝ `media_relay` ＞ `self_reported` ＝ `buyer_self_reported` ＝ `related_party`。買方自述（主詞是買方的 `depends_on`／`constrained_by`、本人說）只拆標籤、與供應商自報同級；關係人自述（控制關係的另一方說：`acquired`，或 `invests_in` 宣告 `attributes.control`）不是第三方印證（2026-10-21 批次二 E9） |
| `origin_linkage` | **這份媒體文是轉述還是自己採訪？**（SourceDoc 選填） | `same_origin`／`independent`／缺＝沒宣告 |
| `sub_language_in_quote` | **撐住這個 sub 的引文有沒有在談可替代性？**（替代品認證、排他性也算） | true／false／缺；只印、不放閘（唯一 owner `query/sub_language.py`，字表版本跟著每個數印）。一條邊的旗標＝**贏得 sub 值的那一筆**的旗標（2026-10-03 Phase 6 Step 6.5：旗標跟著值走，不挑同一條邊上另一筆好看的）；沒有 sub 或沒核對是「缺」，不是 false。不進讀圖 digest |
| `anchor_basis` | **結構表這一列的需求錨是從哪裡走出來的？** | `row`（這一列的瓶頸節點自己走得到需求錨）／`company`（節點走不到、退回從公司走，畫面印「公司層」）／缺＝兩邊都走不到。2026-10-03 Phase 6 Step 6.7a 起錨逐列（之前一律從公司走）；跳數跟著它讀（節點離錨／公司離錨）。唯一走法 `query.bottleneck.demand_chain` |
| `demand_proof_level` | **需求端的證據到哪一層？** | `confirmed` ＞ `guided` ＞ `inferred` ＞ `speculative` |
| `confidence` | **這個關係存在的信心** | 0–1；只在不同 `origin_event` 之間累加 |
| `corroborating_origins` | **還有誰獨立說過同一件事**（L8 的獨立性計數） | `origin_entity` 集合，門檻 3 |

`evidence_class` 各級的權威是 `query/bottleneck.py::EVIDENCE_RANK`（邊的等級是同檔 `classify_evidence` 取各 origin 的最高；
origin 是誰由 `query/origin_resolution.py::resolve_origin` 唯一判定：名冊公司 → 登記的發布者 → 解析不到；
**每個 origin 算不算外部印證**只由同檔 `corroboration` 判）。

**外部印證（`externally_corroborated`）＝另一個實體自己的引文、逐字具名這家、而且不是在轉述這家的話**（2026-10-03 Phase 6 Step 6.4）：
印證來源必須不是主詞自己（名冊公司）或是過了 `publisher_lifts` 的發布者；主詞是公司時，**那個來源自己的引文**要有一段逐字具名主詞
（寫法只來自名冊，產品名不算）；發布者的那段還不得是轉述句（`config/relay_language.json`；那份文件宣告 `origin_linkage=independent`
時不套）。沒升的邊帶三種理由之一——`unnamed`（引文沒具名）、`no_name_forms`（名冊無名可比，含兩個代號共用寫法）、`relay`（轉述句），
三種補救不同、不得壓成一格。主詞不是公司（技術節點之間的邊）不套具名。它**不排序、不打分、不是 gate**：標籤變保守是讓「有客戶或第三方印證」可以信。
`counterparty_joint` 只來自「origin 整串解析不到、且去註解後的字串裡具名 ≥2 家名冊公司（含主詞以外）」的聯合公告；
**origin 解析得到主詞自己就是自報**（filing 出身為 `self_reported_costly`），字串裡另具名他家（例：供應商新聞稿引述客戶高管）
不改變這一點（2026-10-01 Phase 4，使用者定案 Q8b 替代案 B）。
發布者登記在 `config/publishers.json`：自產資料的類別（產業研究、拆解、標準組織、政府、學術）算外部印證；
**媒體一律是 `media_relay`（媒體轉述）**，除非那份文件宣告 `origin_linkage=independent`；任何發布者宣告 `same_origin` 的文件也是轉述。
`media_relay` 與 `needs_review` 同級——不是升降級，只是把「不知道是誰」與「知道是誰、但它是轉述」分開（2026-10-01 Phase 4 Step 4.3）。三級證據充分度
（`corroborated` ／ `bounded_hypothesis` ／ `unknown`）的權威是 `shared/evidence_levels.py`。

⚠ **`confidence` 不是「這條因果鏈有多強」**，它只是「這個關係存在的信心」——兩者共用一個
數字會讓下游無法分辨（`alpha/providers/graph_neo4j.py::_link_confidence` 因此只做序數
轉換、不做內插）。

⚠ **`sole_source` 的確認來源必須是客戶端或第三方。** 供應商自稱 sole_source →
`verified_by_absence`（弱，≤0.5）；客戶在法說會說「目前只有一個供應商」或第三方產業報告
列出供應商名單只有該公司 → 才可能是 `verified_by_search`（強）。

### Claim Fan-out
A data quality failure pattern in the extract-load pipeline where a single Claim statement produces multiple ABOUT edges — one per `subjects[]` entry. The result is that a `LIMIT N` query on Claims returns fewer distinct statements than expected, with each repeated several times. Caused by the LLM listing multiple subjects per claim and the loader iterating them naively. Fixed in `graph_context.py` by using `DISTINCT` before `LIMIT`; addressed long-term by capping `subjects[]` to ≤ 2 in the extract prompt.

### Isolated Node
An Entity node with zero edges of any type. Isolated nodes are invisible to all supply chain Cypher queries and do not appear in thesis context. Company and Material isolated nodes are highest-priority for remediation (they represent missing supply relationships). Person nodes are lower priority unless needed for source attribution. Standard post-load quality check: `MATCH (n:Entity) WHERE NOT (n)-[]-() AND NOT n:Claim RETURN n.id`.

### A→C Join Key
The `ticker` field in a Company node's `attributes` JSON that enables Engine A (Neo4j graph) to be joined with Engine C (financial data). Must be maintained as a static lookup in `loader/load_to_neo4j.py` — not generated by the LLM, to avoid hallucination on non-US or private companies. Private companies are mapped to explicit `null` to distinguish "known private" from "not yet mapped." Non-US tickers require an exchange suffix (e.g., `.ST` for Nasdaq Stockholm).
*Avoid:* symbol, exchange_id, financial_key

---

## Financial Data (Engine C)

### Engine C
The financial and market-observation subsystem in StockBotv2's four-engine architecture. It owns timestamped quantitative state for companies resolved through the A→C Join Key. Engine D may freeze values from Engine C into a decision context, but does not become a second current-state authority.

---

## Signal Intake (Engine B)

### Engine B
The signal-discovery and intake subsystem in StockBotv2's four-engine architecture. It turns external material from curated accounts, reports, filings, or other leads into traceable Signal candidates and research attention, without treating registry status as evidence or funded-capital permission. A relay is attributed to its true originator when traceable and remains an untraced lead otherwise.
*Avoid:* SNS crawler, social ingestion pipeline

### Signal Triage
The automatic, low-cost judgment step between harvesting raw signals (tracked-theme web search, Engine B feeds) and running full LLM extraction. Decides whether a raw item is relevant to an already-tracked theme/company, novel, quotable (contains concrete, verbatim-checkable claims per the L6 anti-hallucination rule), and a plausible new `origin_entity` for the L8 gate. Deliberately lenient — a silently dropped good lead is treated as worse than a wasted extraction — and every run reports what it filtered and why.

### Theme Scan（題材掃描；舊稱 Weekly Signal Scan）
**2026-09-24 起（Phase 1 Step 1.9）：** 使用者在互動 session 發起的探索（`skills/theme-scan`）——掃 watch 清單外的新公司、新題材與新需求錨，只到 Topic Digest、lead 註冊（`theme_scan:<主題>`）與 decompose 提案；**只發現、不處置**，不追源、不抽取、不入圖。沒有排程；心跳段 3 與 session 開頭每天印「距上次掃題材 N 天」。報告 `docs/reports/theme_scan_<日期>.md` 留檔但不是 current-state truth。以下是它最早（cloud 時代）的定義，保留作歷史：
The recurring cloud-run process that keeps the knowledge graph fed without the user initiating research: harvest (tracked themes + Engine B feeds) → Signal Triage → full extraction drafts → a review artifact (PR for reports with drafts, Issue for pure alerts) awaiting human approval. Two hard rules define it: it never loads its own fresh drafts into the graph (approval always precedes loading), and a week with no primary-source material is reported honestly as sparse rather than padded.
*Avoid:* weekly scan cron, 週報 routine, weekly（已退役的排程名；舊 lead 的 `weekly:` 來源標籤是同一管道的歷史名稱）

### Source Trace Manual（追源手冊）
The shared repo skill that turns the source registry's routing knowledge (US → EDGAR, TW → MOPS, technical → arXiv, generic search only as third-layer fallback) into an executable tracing chain. Every graph entry point — the Theme Scan (formerly Weekly Signal Scan), local lead-intake, and phone sessions reaching the local session via Remote Control — follows this one manual, so tracing behavior is identical regardless of where a signal enters. Every trace must record the routes attempted; "couldn't trace" without an attempt list is invalid.
*Avoid:* source routing prompt, per-entry tracing rules

### Trace Quarantine（追源未果清單）
The disposition for signals that pass triage but fail primary-source tracing, applied by tier: tier 1–2 sources (filings, earnings calls known to exist) still produce extraction drafts with honest relay marking; tier 3+ (social relays) produce no draft and instead land in the weekly report's untraced list plus a `weekly-scan` labeled Issue, surfacing via the existing session-start digest (historical: the weekly report was retired 2026-09-24; untraced leads now surface through the trace backlog and the heartbeat). Closing the Issue means the source was recovered (re-enters intake) or abandoned. Trades draft volume for graph trustworthiness.
*Avoid:* failed-trace park, blocked signals

### ⚠ 「Backlog」一詞在本專案有四個互不相關的意思

同一個字橫跨三個引擎加專案管理，講的時候**必須加限定詞**，不要單獨說「backlog」：

| 說法 | 意思 | 在哪 |
|---|---|---|
| **訂單 backlog**／訂單能見度 | 公司未交付訂單金額，財務核驗清單第 3 項 | Engine C（`engine_c/checklist.py`） |
| **Corroboration Backlog**（待印證清單） | 所有來源同一 `origin_entity`、待獨立印證的 claim | Engine A（圖查詢導出） |
| **Trace backlog**（追源 backlog） | 追源未果、等事件才能推進的 parked lead | Engine B（`engine_b.cli trace-backlog`） |
| **開放 backlog** | 未完成的開發項目 | 專案管理（`docs/ROADMAP.md`） |

前三者是系統概念、各有 authority；第四個純粹是待辦清單。
「AXT 的 backlog 逾 $100M」與「trace-backlog 有 21 筆」毫無關係。

### Corroboration Backlog（待印證清單）
The set of claims whose sources all share a single `origin_entity`, derived on demand by graph query — never maintained as a file or ledger. A claim leaves the backlog automatically when a second independent `origin_entity` source is loaded. Finding corroboration is not required in the week a claim enters the graph; the backlog exists so single-origin claims stay visible until upgraded (L8).
*Avoid:* pending-verification file, corroboration ledger

### Trace Backlog（追源 backlog）
The set of `parked` leads whose source tracing did not reach a verbatim primary document, each carrying `trace_status`, `trace_next_trigger`, `trace_attempts_ref` and `trace_requires_user` in its `refs`. Listed by `engine_b.cli trace-backlog`. Leads whose trace succeeded (`original_obtained`) are filtered out — "traced but not graph-worthy" and "could not trace" are different dispositions and only the latter belongs here. `trace_requires_user=false` means a scheduled or event-triggered recheck suffices and it consumes no pq2 number. Distinct from Corroboration Backlog (single-origin claims already in the graph) and from a company's order backlog.
*Avoid:* park list, unresolved leads

### 停放（parked）
一則 lead 不再往入圖走、離開工作中，但不刪。lead 的路是 待判 → 判 go → 研究中 → 已備包（`action_prepared`）→ 已入圖（`applied`，終點）；
停放是除了已入圖以外每一站都能走的側門，出口只有回待判、或被等待叫醒排回 pq1。停的當下寫三件事：追源結論（`trace_status`，是否終局分開「在等事件」與「判不入圖」）、
停放理由、什麼會叫醒它（寫「無」＝明確不等，只有追源已到終局才准）；寫了觸發條件就建一條等待，parked 60 天沒動標 `expired`、不刪。
**有包的線索不停放**（2026-12-14）：綁著還有效的入圖包，站只能是已備包（等核准）或已入圖——寫入端拒收；存量用 `engine_b.cli reconcile-action-leads` 改回包決定的那一站，
`audit invariants` 的 Lifecycle 數它、應恆為 0。
*Avoid:* 把「做完了、等核准」記成停放；用停放留「下一份文件來了再看」——那要登記成等待（敘事的反證或加碼條件）

### 停放的等待（觸發標的）
一則停放的 lead 在等什麼（2026-10-08 起）：`trace_next_trigger` 給人讀；機器等的是觸發條件**點名**的已登記公司（追源還沒結束的另加發文公司），
預設**只等一手**（持股申報、回補的舊文件不算事件）；沒點名任何已登記公司就等日子（叫醒＝重跑一次路線）；寫「無」＝明確不等。
終局（拿到原文等）寫了觸發條件也算在等；這一輪到期結案後落成不等。對齊存量與名冊變動後：`engine_b.cli trace-watch-sync`。
*Avoid:* 「提到就醒」、把 lead 的全部 cashtag 當等待標的

### 名冊批次（registry batch）
被點名但未登記的公司，由系統分層（系統口徑邊緣）、研究 session 標「它在供給側」、系統起草條目，凍結成一個 pq2 編號；
使用者 go 之後 `todo complete-registry-batch` 才寫進 `config/company_identity.json`，同一個動作重算 lead 身分與停放等待。
*Avoid:* 自動登記、隨手改名冊

### 填得滿表（個股頁 page fill）
個股頁 schema v1.0 的十三塊 × 元素，每一格「有值」或「具名缺席」（缺席的 kind 照抄產生那一格的程式宣告的；沒有任何來源承載才用合約的預設，
附「在哪裡找過」）。materialize 每次算、印在稽核區；**不放閘、不排序**。合約住 `briefing/analyst_view/page_schema.py`。
*Avoid:* 完成度分數、覆蓋率排名

### 層代表公司（layer representatives）
研究替一層宣告「用誰的營收代表這一層的成長」（全公司或某個分部的營收），個股頁 B2「路徑上各層」據此算年增。研究判斷、append-only、
不入圖；同一家同口徑只能代表一層。**它不是「同階段同業」**——同階段同業是「份額（現在）」的分母（賣同一種東西的全部公司），代表公司是
刻意挑過、營收以這一層為主的子集，兩者不得共用。ledger `library/private/alpha/layer_representatives/`、CLI `python -m alpha layer-reps`。
*Avoid:* 同業、龍頭、指標股

### PQ1（研究佇列 / pq1）
Daily Approval Loop 的**昂貴研究階段**：priority 排序的 `triaged_go` lead，跑 source-trace + extraction（bounded job）。（2026-09-23 前另有使用者對 `decision_review` 明確 `go` 後 dispatch 的 Engine D gap research；已隨研究側退役。）
*Avoid:* research stage（過泛）、auto-ingest

### PQ2（入圖核准佇列 / pq2）
Daily Approval Loop 的**統一人工決策池**：prepared Research Action 入圖、到期 thesis、Engine C 人工觀測、thesis mutation、追源派回與 manual authority 都使用同一組穩定編號與對話式批次語法（`1 3 go 4 drop 5 6 pending`）。`go` 是 type-aware：對 prepared RA 才代表 apply 入圖；對追源只代表派回 pq1。（`decision_review`／`sheet_only_holding` 兩種 legacy 型已於 2026-09-23 退役，歷史項目只能 drop。）
*Avoid:* PR checkbox approval、auto-admission

### Research Action（研究行動）
The durable, provider-neutral unit of graph-admission approval and provenance. A session submits one bounded multi-document `research-action/v1` containing a structured research report plus validated extraction/raw inputs; the local `intake/` service assigns an ID, canonical digest, expiry, immutable review packet, per-document checkpoints, and publication state. The user approves that exact ID, then one apply call resumes idempotently to graph + permission-safe report. Repo-eligible actions later produce exactly one local Git commit per action; mixed actions commit only eligible documents plus a redacted stub, while local-only actions require no Git. Action artifacts cross sessions/providers; chat transcripts do not.
*Avoid:* per-document intake, ingestion batch

### Financial Snapshot
A point-in-time record of market and financial metrics for a single ticker, stored in the `financial_snapshots` table. One row per `(ticker, snapshot_date)` pair. Fields include price, forward P/E, trailing P/E, EV/Revenue, gross margin, shares outstanding, and analyst target price. The primary input to the five-item financial checklist. Private companies and non-US stocks without available data are represented by absent rows, not null rows.

### 財務核驗五項（five-item financial checklist）
The five-item financial checklist evaluated by `engine_c/checklist.py`. Items: gross margin trend, customer concentration, backlog/revenue visibility, dilution (share count trend), and valuation pressure. Items sourced automatically from Financial Snapshots where available; **customer concentration and backlog require manual entry — measured 2026-09-21, those two are the only items that have ever blocked anything** (6 cohorts; the other three blocked none). A failing checklist does not block research; it surfaces as `financial_<item>_manual_required` coverage blockers on the Decision cohort via Engine D coverage（2026-09-23 已退役）.
*Avoid:* **Watchlist Gate**（除役用語——三級階梯 Lane Memo → Watchlist → Underwrite Sheet 已於 2026-09-02 廢止，見 `docs/ARCHITECTURE.md` §9；這五項本身沒有廢止，廢止的是它通往的那個「層」）, financial gate, checklist gate

---

## Decision & Accountability (Engine D)

> ⚠ **2026-09-23（Phase 0 Step 0b.4）：Engine D 研究側整組退役、舊 Decision Store 凍結唯讀。** 本區與下方「Investment Process」的詞條留作讀凍結歷史
> （`python -m decision_lab history`）用；活的量測只剩 Portfolio Risk Snapshot 與 Issuer Look-through（住 `risk/`）。A5 現行落點：
> `library/trades/trade_log.jsonl`（`scripts/record_trade.py`）與 `risk/hard_caps.py`。

### Engine D — Decision & Accountability Engine（Decision Lab）
The decision layer that consumes Engine B Signals, Engine A evidence/causal context, Engine C observations, versioned policy, and confirmed live holdings to produce bounded capital permission, Action Cards, prospective paper decisions, explicit user-choice facts, and outcome attribution.
*Avoid:* fourth data source, auto-trading engine, second portfolio authority

Engine D owns immutable decision history and paper-event truth, not the upstream current state it observed. It cannot write Engine A, cannot replace Engine C observations or Google Sheet live inventory, and cannot infer broker execution from a recommendation.

### Point-in-Time Decision Context（決策時點內容）
The content-addressed, immutable bundle of normalized values, source references, versions, and freshness states that a single Engine D assessment actually used. Its Engine A portion is a bounded evidence/causal slice, not a Neo4j snapshot or disaster-recovery artifact.
*Avoid:* frozen graph, full graph snapshot, copied current state

Later changes in Engine A/B/C do not rewrite an existing decision context; a new assessment freezes a new bundle. This preserves what the system knew at decision time without creating parallel current-state authorities.

### Portfolio Risk Snapshot（投組風險快照）
`risk/snapshot.py`（原文寫 Engine D；研究側已退役）由當下 Google Sheet holdings、Capital Authority、versioned beta／investment policy 衍生的 point-in-time telemetry。它分開保存 daily-reset ETF 的 nominal／effective 槓桿、已提款貸款槓桿、兩者合計、alpha 總量與已知 issuer 曝險；`library/private/decision_lab/portfolio_risk_snapshots.jsonl` 只作 append-only 變化偵測與趨勢，不取代 Sheet、Capital Authority 或 frozen decision context。Daily 只顯示門檻跨越／狀態翻轉；完整快照住 APP「資產配置」頁（Weekly 2026-09-24 退役）。
*Avoid:* portfolio authority, holdings ledger, daily report archive

### Issuer Look-through（發行人穿透）
把直接持有的單一公司與 policy 已登記的 ETF `issuer_loads` 合併，分列 direct／indirect weight 的 ownership exposure。v0 coverage 刻意是 partial：只對 policy 有明確 load 的 issuer 做穿透，未取得完整成分的 ETF 必須列在 `unmodeled_lookthrough_instruments`；供應鏈依賴（例如 AAOI 使用台積電產能）屬 Engine A causal dependency，不得冒充 ownership look-through。
*Avoid:* complete ETF holdings, supply-chain dependency exposure, factor tag

---

## Investment Process

> ⚠ 2026-09-23（Phase 0 Step 0b.4）：Probe／Shadow Observation／Execution Mode／Confidence Envelope／Action Card／Decision Cohort／Coverage Gate／
> MVRP／Prospective Paper Portfolio／Crowding Discount 所描述的機制已隨 Engine D 研究側退役，詞條留作讀凍結歷史。
> Signal Source Registry 仍活（`engine_b/signal_source_registry.py`）。

### Probe（研究探針）
A time-bounded research state for testing an investable claim before it qualifies as a Formal Position. Every signal that passes the lightweight Probe Gate receives a Shadow Observation; a funded Paper execution requires the Coverage Gate, paper-lane market/FX freshness, and a positive paper supported position. A Live execution is optional and always manually approved and placed by the user. Probe is not a synonym for simulated trading: research status, research readiness, Observation Mode, and Execution Mode are orthogonal. A `coverage_pending` Probe remains valid for shadow observation but has a system-supported funded range of zero until its Minimum Viable Research Packet passes the Coverage Gate. A Probe ends as `promoted`, `rejected`, or `expired`; `revised` opens a new lifecycle epoch. Unresolved but still testable claims may remain active until their claim-specific expiry, but may not be repeatedly added to on the same unchanged narrative.
*Avoid:* paper position, tiny formal position, watchlist candidate

### Shadow Observation（影子觀測）
The mandatory, zero-capital counterfactual attached to every qualified signal. It freezes the signal timestamp, catalyst, disproof condition, horizon, and either the then-current observable price or an explicit `missing/unavailable` status, without creating a funded Paper position. A missing inception price is never backfilled from hindsight; its market return stays unknown. Shadow Observation preserves rejected, zero-size, and coverage-pending decisions so source quality and decision quality can be evaluated without selection bias.
*Avoid:* paper trade, virtual position, watchlist note

### Execution Mode（執行模式）
Whether a decision receives funded `paper` capital or actual `live` capital. `paper` is a conditional simulated allocation maintained by the Prospective Paper Portfolio; `live` means the user manually placed a real trade whose current inventory remains in Google Sheets. A qualified Probe may remain shadow-only, so Execution Mode does not express research maturity and is distinct from Shadow Observation.
*Avoid:* probe type, order automation mode

### Confidence Envelope（信心包絡）
A multidimensional constraint on capital permission, not a single additive confidence score. It keeps source credibility, technical/causal linkage, commercial maturity, financial resilience, and valuation/payoff separate, then reports a paper target, live supported range, lane-specific maximum supported position, weakest link, and action. A strong item on one axis cannot cancel a missing necessary link on another; the user may underweight or override the supported cap, but an override remains distinct from the system recommendation.
*Avoid:* conviction score, weighted evidence sum, binary gate

### Action Card（行動卡）
The on-demand, pure-read decision view that leads with `NO ACTION / REVIEW / TRADE / HEDGE`, urgency, single-name versus portfolio scope, alpha/beta context, weakest link, paper/live state, freshness, blockers, approval boundary, and the next user action. It never creates a trade merely by being rendered. A scheduled Daily Decision Brief may later reuse this contract, but scheduling and alerts are not part of v1.
*Avoid:* auto-trading instruction, daily turnover prompt, thesis memo

### Legacy / Unclassified Live Holding（既有未分類實盤持股）
A real position that predates a frozen Decision Lab system decision. It remains visible through the Google Sheet and may trigger monitoring or a new research Probe, but its existence is not evidence for the thesis and does not authorize an automatic add. Once the user explicitly accepts a new live choice and reports a manual fill, those facts are linked prospectively without rewriting the legacy history.
*Avoid:* implied system recommendation, backfilled paper trade

### Decision Cohort（決策樣本集）
The prospective population of every signal that passed the Probe Gate, including signals the user skipped, rejected, paper-traded, live-traded, or overrode. **One cohort is one stable, falsifiable decision case** keyed by normalized company/claim/direction/expiry—not one brokerage lot, not one company master, and not automatically one current holding. A company may have multiple cohorts across distinct claims or lifecycle epochs; a legacy holding needs a meaningful claim/MVRP before it becomes an alpha cohort. Each record preserves the raw qualified lead, system decision, user decision, execution references, claim outcome, and market outcome so source alpha, system alpha, and user discretion can be evaluated separately. It is upstream of the paper transaction ledger and does not duplicate paper or live position truth.
*Avoid:* trade log, winners list, three decision ledgers

### Signal Source Registry（訊號來源登記表／Whitelist）
The user-governed registry that decides which accounts may trigger automatic Signal and Shadow capture and receive scarce research attention. A source moves among `candidate`, `probation`, `active`, and `suspended` based on prospective claim accuracy, trace success, lead time, independence, correction behavior, and beta-adjusted outcomes. Registry status is an attention and automation permission, never evidence or funded-Paper eligibility: it cannot raise `evidence_tier`, replace source tracing, or directly loosen a position cap.
*Avoid:* trusted-evidence list, influencer score, automatic credibility override
⚠ 2026-09-16 D5：帳號登記表將以封閉三值 `probation`／`measured`／`trusted` **取代**本條的四態（ROADMAP Phase 3）；
**落地前本條照舊**——`engine_b/signal_source_registry.py::STATUSES`（2026-09-23 起是 SSOT，原借自 decision_lab.intake） 今天仍是 `candidate`／`probation`／`active`／`suspended`，
字彙的廢止與程式同一個 change 發生，不在文件先宣告。新制下 tier 只影響 pq1 優先序、不影響入池；升降是一季一次的 pq2 manual。

### Coverage Gate（研究覆蓋閘門）
The readiness check run after a qualified signal has already been captured as a Probe with Shadow Observation. It asks whether enough company identity, source trace, causal context, counter-path, financial baseline, and falsifiable milestones exist to produce a defensible Confidence Envelope. Failure yields `coverage_pending / SHADOW ONLY / RESEARCH REQUIRED` and a system-supported funded range of zero; a user may still make a separately recorded manual override.
*Avoid:* graph completeness gate, evidence admission gate, formal promotion gate

### Minimum Viable Research Packet（最低可用研究包）
The smallest bounded research package that can move a Probe from `coverage_pending` to analyzable without requiring full company onboarding. It contains the correct company/ticker, best available source, one claim-to-economics causal path, one substitution or counter-thesis path, a basic price/dilution/financial-runway baseline, and explicit catalyst, disproof, and expiry. It permits the system to assess paper and live lanes; it does not qualify a thesis as a Formal Position.
*Avoid:* complete company graph, Lane Memo, underwrite sheet

### Prospective Paper Portfolio（前瞻模擬投資帳本）
The append-only funded simulation context for Paper executions. `paper_portfolio/` retains the domain/replay interface, while its transaction events share the ignored private Decision Store transaction boundary with their decision records; paper events remain the logical counterfactual transaction SSOT. It freezes each paper open/add/trim/close decision together with the point-in-time decision record, policy/calculator versions, price/FX snapshot, horizon, disproof condition, rationale, and decision author. Current positions, NAV, and P&L are derived from transaction events plus Engine C observations; they are not maintained as a second mutable positions file. Its purpose is prospective decision audit, not historical backtesting or an alpha claim. SOXX may be recorded as an optional opportunity-cost comparator, but there is no custom AI supply-chain benchmark until enough comparable closed decisions exist.
*Avoid:* decision ledger, trade log, backtest portfolio, agent trading competition

### Crowding Discount（擁擠折扣）
A position-sizing rule that lowers the conviction tier by one level (15%→10%→8%→no position) when a thesis is already priced in — triggered by sell-side coverage count above a threshold or a forward multiple that already implies the thesis scenario. Exists because Lane Memo conviction measures evidence completeness, which correlates with consensus; without the discount, sizing systematically rewards the most-priced-in ideas. Uses third-party observable data (analyst coverage count, valuation multiples), deliberately not a self-assessed "variant perception strength" score — self-grading one's own non-consensus-ness has the same confirmation-bias shape as L8 self-reporting. Feeds and consumes the `consensus_coverage` observation slot in Engine C.
*Avoid:* consensus penalty, anti-crowding factor
⚠ 2026-09-16 D11：~~position-sizing rule（15%→10%→8%）~~——系統自 2026-08-28 起不給任何尺寸。擁擠度改以**覆蓋厚薄**
（`analyst_count`、市值）當**篩選層的 filter 條件**（ROADMAP Phase 4）：它否決「值得看」，不折扣、不打分、不排序。

---

## Read Model（呈現無關的組裝層）

### Alpha Investment View（Alpha Card 的 backend contract）
StockBot 對**一家公司**目前投資理解的 canonical、machine-readable 表示（`briefing/alpha_view/`，2026-09-05）。它把 Engine A 結構事實與 Q1、`AlphaSignal` 的 session 判斷、Engine C 觀測與共識、Engine D 凍結歷史的 catalyst／disproof／lifecycle、thesis 檢核點與全部 `EvidenceRef` **選取、正規化、語意標註、組裝、序列化**成一份 DTO；Daily Brief 的「Alpha Card 摘要」、`python -m briefing alpha-card` 與未來 Web／API 消費同一份。它是 read model 不是 authority：不重算、不重排、不含部位、不留檔。`capability_map()` 一眼列出每個 section 是 available／partial／stale／missing／not_modeled。
*Avoid:* Alpha dashboard、scorecard、AlphaSignal DTO、position view

### Operating Assumption（明示營運假設）
StockBot 對某個未來 driver 的**明示**假設（`alpha/fundamental/contracts.py::OperatingAssumption`，2026-09-05）：公司、會計期間（身分是結束日）、driver（封閉字彙：`revenue_growth`／`operating_margin_delta`／`interest_and_other_net`／`tax_rate`／`nci_attribution`／`diluted_shares`）、scope（分部名或 total）、值、單位、`basis`（`observation`／`heuristic_proxy`／`session_judgment`，沿用 read model 字彙）、rationale、`evidence_refs`（必須解析到 ResearchContext／Engine C 的證據）、`created_at`。住 private append-only ledger（`library/private/alpha/assumptions/<TICKER>.jsonl`），改＝append 新紀錄，撤回＝append `retracted`。**它不是事實**：LLM 只能寫假設，不能直接寫 EPS。
*Avoid:* forecast（那是橋算出來的輸出）、guidance（那是公司說了什麼，住 Engine C `company_guidance`）、把假設存成 Python 常數或測試 fixture

### Financial Bridge（確定性財務橋）
⚠ **已退役（2026-09-23，Phase 0）**：以下為歷史定義，模型與 section 已刪；相關 ledger 資料留（L10）。
把基期觀測（Engine C `fiscal_year_results`）與明示假設算成目標期間的內部數字（`alpha/fundamental/bridge.py`，`fundamental-bridge/v1`）：分部營收 × (1 + 成長) → 營收；基期營益率 + Σ 變化 → 營益率；→ 營業利益 − 利息其他 → 稅前 × (1 − 稅率) → 淨利 + NCI 調整 → ÷ 稀釋股數 → EPS。每格是 observation／assumption／derived 三種之一，帶公式、假設 id 與觀測 ref；每個輸出 `calculation=deterministic` 且 `input_dependency`＝最弱輸入假設的知識種類。**缺任何一條假設就是 missing，不補 0。**
*Avoid:* model（太泛）、DCF／估值（下一階段）、把 derived 的數讀成事實

### Expectation Comparison（內部 vs 共識的數值 gap）
⚠ **已退役（2026-09-23，Phase 0）**：以下為歷史定義，模型與 section 已刪；相關 ledger 資料留（L10）。 `compare.py` 的口徑核實（`verify_consensus_basis`）與基期對帳仍活，數值 gap 已退。
`alpha/fundamental/compare.py`：內部估計與 Engine C `consensus_estimates` 的同一指標、**同一會計期間、同一口徑（GAAP／non-GAAP）、同幣別**才給 `absolute_gap`／`relative_gap`；否則 `incompatible_period`／`incompatible_basis`／`incompatible_unit`／`internal_missing`／`consensus_missing`，**沒有數字**。EPS 共識的口徑靠 `year_ago_actual` 與一手財報稀釋 EPS 機械核對，核不出來是 `unverified`。它與 Q4（session 的 ordinal 判斷）並存、分開標示，**不是** Q4。
*Avoid:* 把 `price/pe_forward` 導出的 EPS-like 值當共識、把相對標籤 `+1y` 當會計年度身分、拿它排序

### Refresh State（研究成果相對於依賴的狀態）
`alpha/refresh` 的封閉字彙：`current`（依賴沒 materially changed）／`recalculate`（輸入變了、下游確定性，重算即可）／`review_required`（依據 material change，舊判斷只剩歷史價值，要人重看）／`invalidated`（前提不成立：證據撤回、解析不到、review condition 宣告）／`stale`（**只是**核查週期到期，不隱含新證據）／`superseded`（被較新紀錄或同期實際值取代——歷史）／`missing`（此視角不存在）。每個 state 有固定的 `required_action`。
*Avoid:* 把 digest 變了叫 stale、把 stale 與 review_required 混用、讓引擎改任何判斷或假設

### ChangeEvent（已分類的變化）
「什麼變了」的 canonical 表示：class（`market_price`／`consensus`／`financial_actual`／`company_guidance`／`graph_edge`／`graph_claim`／`evidence`／`operating_assumption`／`valuation_assumption`／`fiscal_period_rollover`／`thesis_review_due`／`disproof_signal`／`context_digest`）＋authority＋物件 ref＋`observed_at`（系統何時知道；as-of 可見性）＋`published_at`（世界何時知道；「判斷當時知不知道」）＋material fields＋old／new。由 `briefing/alpha_view/changes.py` 從 authority 時序導出，**不是 digest diff**；同一身分、不同值才是變化。
*Avoid:* 「context digest 變了」、第一次出現當變化、用 ingest 時間冒充事件時間

### Dependency Role（假設 ref 的角色）
`OperatingAssumption.dependency_roles`：`supporting`（支持假設為真）／`calibration`（校準數字的脈絡，例：市場隱含 +65% 所以選 +60%）／`comparison`（拿來比較的對象）。**同期分析師共識不得是 supporting**（provenance 循環）。舊紀錄標 `provenance_semantics=legacy`，讀取端 fail safe。
*Avoid:* 只靠「ref 還解析得到」判假設仍成立、改寫舊 ledger 行補角色

### ValuationAssumption（估值假設）
⚠ **已退役（2026-09-23，Phase 0）**：以下為歷史定義，模型與 section 已刪；相關 ledger 資料留（L10）。
StockBot 對某個估值參數的**明示**判斷（`alpha/valuation/contracts.py`，2026-09-06 Step 1）：公司、目標會計期間、`method`（封閉字彙，v1 只有 `forward_earnings_multiple`）、`parameter`（`target_pe`）、值（倍）、`basis`、`accounting_basis`（**必填** gaap／non_gaap——倍數套在哪種 EPS 上是身分）、rationale、`evidence_refs`＋`dependency_roles`（同期共識與市場倍數只能是 calibration）、`created_at`、supersede／retract、`review_conditions`。與 `OperatingAssumption` 同一套 epistemic system（同 basis 字彙、同角色、同 append-only／as-of、同一支選取器），id 前綴 `va_`，住 `library/private/alpha/valuation/<TICKER>.jsonl`。**它不是橋的 driver**：倍數不是財務橋的算術。
*Avoid:* 把倍數塞進 `ASSUMPTION_DRIVERS`、程式或 LLM 補 default multiple、拿 unverified 口徑的 EPS 乘

### Fair Value／Fair-value Gap（Step 1）
⚠ **已退役（2026-09-23，Phase 0）**：以下為歷史定義，模型與 section 已刪；相關 ledger 資料留（L10）。
`alpha/valuation/model.py::build_valuation`：`fair_value = internal_eps[target_period] × target_pe`（同期、同口徑才乘；`calculation=deterministic`、`input_dependency`＝所有輸入判斷中最弱者）；`gap = fair_value − current_price`／`fair_value / current_price − 1`（同單位才算；報價單位 ≠ 結算幣別，本層不換算）；`implied_multiple_at_price = current_price / internal_eps`——給定內部 EPS，**整個 gap ＝ target_pe / implied_multiple − 1**。fair value **不含現價**（price-only 變化只動 gap）。**gap 不是** expected return／upside forecast／entry signal／buy-sell（horizon 與報酬語意是 Step 2）；read model 每次列 `gap_is_not`。
*Avoid:* 把 gap 叫 upside 或預期報酬、拿 gap 排序或給尺寸、把 fair value 讀成觀測

### Value-date convention（fair value 是哪一天的值）
⚠ **已退役（2026-09-23，Phase 0）**：以下為歷史定義，模型與 section 已刪；相關 ledger 資料留（L10）。
`ValuationAssumption.value_date_convention`（2026-09-06 Step 2；封閉字彙）：`spot`＝fair value 是估值視角日的值（「今天就該以 target_pe × 目標期間 EPS 交易」）；`target_period_end`＝fair value 是目標會計期間結束日的值（「到 FY 期末，市場會以 target_pe 定價那一年的 EPS」）。**沒有預設**：舊紀錄讀成 `unspecified`，fair value 照算但報酬層拒算。`ValuationResult.value_date`／`value_date_semantics` 依 `VALUE_DATE_FORMULA` 導出。它是估值判斷的一部分，不是觀測——兩種讀法算術相同、報酬語意不同，所以必須明示。
*Avoid:* 由 renderer 或文字註解猜時點、程式補預設、把 spot 的 gap 讀成「今天就該漲跌到那裡」的即時錯價主張而不說

### HorizonAssumption（horizon 判斷）
⚠ **已退役（2026-09-23，Phase 0）**：以下為歷史定義，模型與 section 已刪；相關 ledger 資料留（L10）。
StockBot 對「fair value 何時會被市場定價到」的**明示**判斷（`alpha/implied_return/contracts.py`，2026-09-06 Step 2）：公司、服務的目標會計期間、`horizon_end`（明示日期，不是「12 個月」）、`basis`、rationale、`evidence_refs`＋`dependency_roles`、`created_at`、supersede／retract、`review_conditions`。與營運／估值假設同一套 epistemic system、同一支選取器；id 前綴 `ha_`，住 `library/private/alpha/horizon/<TICKER>.jsonl`。寫下時已過去的 horizon 契約拒收；到期（`horizon_end`）由 refresh 標 `stale`（INV-2）。
*Avoid:* hardcode 12 個月／下一會計年度、renderer 預設、horizon 過期後仍當 current

### Base-case Implied Return（Step 2）
⚠ **已退役（2026-09-23，Phase 0）**：以下為歷史定義，模型與 section 已刪；相關 ledger 資料留（L10）。
`alpha/implied_return/model.py::build_implied_return`：`price_return = fair_value / current_price − 1`；`holding_period_days = horizon_end − current_price.bar_date`；`annualized_price_return = (1 + price_return) ** (365.25 / days) − 1`。四個輸入缺一就 `missing`（現價含 bar_date、fair value 同單位、value-date 語意、生效 horizon）；`calculation=deterministic`、`input_dependency`＝所有輸入判斷中最弱者。**它不是** probability-weighted expected return（沒有機率；名稱刻意用 implied）、不是 total return（`total_return_status` 恆 `not_modeled`）、不是 entry signal／required return／buy-sell；read model 第 13a 節 `implied_return` 每次列 `is_not`。COHR 2026-09-06：從 2026-09-04（281.86）到 2027-06-30，simple −20.7%、年化 −24.6%。
*Avoid:* 叫它 expected return、把 price return 冒充 total return、拿它排序或給尺寸、horizon 缺就偷用一年
⚠ 2026-09-16：FY+1 單格的 implied return 排定由**多年反向橋**（「五倍要什麼為真」）取代主流程地位（ROADMAP Phase 7）；
落地前本條照舊，但不得拿 FY+1 的負數當「不值得看」的結論（`AGENTS.md` Alpha 呈現契約）。

### EntryCriterion（要求報酬判準）
⚠ **已退役（2026-09-23，Phase 0）**：以下為歷史定義，模型與 section 已刪；相關 ledger 資料留（L10）。
使用者對「這檔要求多少年化價格報酬」的**明示**宣告（`alpha/entry/contracts.py`，2026-09-06 Step 3）：`convention`（封閉字彙，v1 只有 `annualized_required_price_return`）、值（小數）、`basis`（**只有** `investor_policy`）、rationale、`reference_refs`、`created_at`、supersede／retract。id 前綴 `ec_`，住 `library/private/alpha/entry_criteria/<TICKER>.jsonl`。**它不是公司事實、不是研究對公司的判斷、也不是資本許可**——它回答「我的資本要求多少報酬」，主詞是投資人；在模型裡與現價同一種地位（注入的輸入）。**刻意沒有 `period`**（要求報酬不隨估值換年度失效），也**刻意不共用 `select_assumptions`**（判準的 provenance 不在公司的證據池裡）。
*Avoid:* 讓程式或 LLM 補 10%／15%／20%、把 basis 開放成 `session_judgment`（那會讓 hurdle 變成對公司的判斷）、把 sandbox 驗算值寫進 ledger

### Analytical Entry Threshold（Step 3）
⚠ **已退役（2026-09-23，Phase 0）**：以下為歷史定義，模型與 section 已刪；相關 ledger 資料留（L10）。
`alpha/entry/model.py::build_entry_assessment`：`entry_price = fair_value / (1 + annualized_hurdle) ** (holding_period_days / 365.25)`；`price_to_entry_gap = current_price / entry_price − 1`；`hurdle_comparison = current_price <= entry_price ? meets_analytical_hurdle : above_analytical_entry`（等號歸 meets——門檻價的定義就是「恰好滿足」）。兩個輸入缺一就 `missing`，且理由分開：判準缺席寫「**缺投資門檻判斷**，不是資料 ETL 缺口」。`assessment` 是 `clean`／`review_required`——`value_date` 與 `horizon_end` 不一致時算術照列但**不得冒充 clean**。**它不是** buy／sell／hold、不是 position size／capital allocation／order、不是 portfolio permission（型別在 import 當下就掃描這些欄位名）；read model 第 13c 節 `entry_logic` 每次列 `is_not`。COHR 2026-09-06：ledger 0 筆判準 → missing；以 sandbox 15% 驗算 → 門檻價 199.43 vs 現價 281.86，`above_analytical_entry`。
*Avoid:* 把 `meets_analytical_hurdle` 讀成「該買」、拿門檻價當下檔估計、拿它跨標的排序、缺判準就補一個常見值

### Analyst View（Step 3.5 的消費端投影）
把 `AlphaInvestmentView` **依消費者問句重新投影**的呈現 DTO（`briefing/analyst_view/`，2026-09-07 Step 3.5）。read model 依資料結構排列（共識、假設、結構、反證各一節；估值第 13 節與報酬 13a 已於 2026-09-23 退役）；Analyst View 依六個問句排列——**我們預測什麼／市場預測什麼／差異在哪／現價隱含什麼報酬／哪些假設最脆弱／什麼 evidence 會改變答案**——成四個核心 panel（headline／fundamental／why／research）＋一個 optional panel（entry）。**它只組裝、排序、label**：每一行持有 read model 裡**同一個 `Datum` 物件的參照**（`is` 相等），所以「consumer 重算了 EPS／估值／報酬」在型別層就不可能發生；全模組沒有公式、沒有 float 字面值，唯一的數值動作是排序鍵 `abs(既有敏感度)`。純函式、確定性、可預先 materialize 成 JSON 讓 APP 直接讀（`python -m briefing analyst-view <TICKER> [--as-of] [--format json]`）。
*Avoid:* 第二份研究 authority、runtime 用 LLM 重寫 thesis、在 consumer 補一格 read model 沒有的數字、把它叫 dashboard 或 recommendation

### Core Readiness（核心 panel 讀不讀得成一份判讀）
`AnalystView.readiness`（2026-09-07）：`ready`（核心各段都有內容；清單讀 `CORE_PANELS`，2026-09-30 起含讀圖）／`ready_with_flags`（有內容，但至少一段 `stale`／`review_required`／`not_applicable`）／`blocked`（至少一段缺內容：`missing`／`invalidated`／`not_modeled`／`insufficient_evidence`）。它是既有 section `meta.status` 的**查表計數**，不是新的研究完整度分數；判準逐字寫在 `readiness.rule` 裡。**optional panel 一律不參與**。
*Avoid:* research_status（那是 Engine D 的覆蓋度）、把 readiness 當作可不可以買的信號、讓 optional 缺席拉低它

### Optional Analytical Capability（可選的分析能力）
⚠ **已退役（2026-09-23，Phase 0）**：以下為歷史定義，模型與 section 已刪；相關 ledger 資料留（L10）。 主流程「Evidence → … → Implied Return」整條已退；財務只回答三題（Phase 3）。
一種**不是主流程、也不是研究完整度 gate** 的能力。stock-level 主流程是 **Evidence → Internal Forecast → Valuation／Future Target Value → Horizon → Implied Return**，終點是 implied return；`EntryCriterion`／hurdle 屬 optional analytical capability——**沒有它不代表這檔研究不完整**，只表示「optional entry threshold unavailable」。系統**不得**為了讓自己有答案而要求使用者宣告一個固定的 10%／15%／20%。機會成本、風險調整後 hurdle 與跨標的比較留給未來的 Portfolio／Investor Policy 階段。
*Avoid:* 把 optional 缺席算成 blocker、用預設 hurdle 讓畫面「完整」、把 entry threshold 當成主流程終點
⚠ 2026-09-16：轉向後 entry criterion 降為「optional 中的 optional」，主流程終點排定改為多年反向橋（ROADMAP Phase 7）；落地前本條照舊。

### absence_kind（「沒有值」是哪一種沒有）
與 `status` **正交**的第二個語意軸（`alpha/absence.py`，2026-09-07 Step 5）：`status` 回答「這一格能不能用」，`absence_kind` 回答「它**為什麼**沒有」。封閉字彙 11 種：`not_yet_recorded`（還沒做）／`deliberate_abstention`（**刻意不主張——這已經是答案**）／`method_not_applicable`（方法對這筆資料無定義，補資料解不掉）／`upstream_unavailable`（這一格沒問題，是上游缺）／`inputs_incompatible`（每格都有值但期間／口徑／單位身分不相容）／`provider_missing`／`capability_absent`（＝`not_modeled`）／`point_in_time_unavailable`／`insufficient_evidence`／`invalidated`／`not_applicable_unspecified`。**由知道自己走了哪個分支的那段程式明示**；沒明示就由 `DEFAULT_ABSENCE_KIND` 這張**查表**給預設。消費端一律不得 parse `reason` 去猜（L16）。⚠ `not_applicable` 的預設刻意是 `not_applicable_unspecified`——它今天同時被 PIT 與方法層使用，猜任一邊都是替 authority 造一個它沒說過的區別。`SETTLED_ABSENCE_KINDS`（前三種裡的刻意不主張／方法不適用／能力不存在）表示「不必去補」，但**不讓 readiness 變好**。
*Avoid:* 把它當成新的 status、用它讓 blocked 變 ready、在呈現層 parse 理由句推導它

### Abstention（刻意不主張）
「對某一層的某個主題，現在沒有可辯護的假設，所以刻意不 assert」的 **append-only 紀錄**（`alpha/abstention/`，`library/private/alpha/abstentions/<TICKER>.jsonl`，2026-09-07 Step 5）。它**不是**第二份 `ValuationAssumption`（估值假設 ledger，2026-09-23 隨估值鏈退役、資料留）authority——後者擁有「目標倍數是幾」，它**結構上不可能擁有任何數字**（`_assert_no_value_fields` 在 import 當下掃描欄位名，長出 `value`／`target_pe`／`multiple` 是 import 失敗）。`reason` 與 `revisit_when` 都必填：沒有「什麼證據出現才會改寫」的 abstention 是一個永遠不會響的火警警報（L7）。`layer`／`subject` 是封閉字彙（v1 只有 `valuation.forward_earnings_multiple.target_pe`），否則它會變成「任何一格都可以宣布自己是刻意留白」的萬用擋箭牌。宣告之後 fair value **仍然缺席**、readiness **仍然 blocked**——改變的只有那句「為什麼」。
*Avoid:* 用它填一個 fair value、沒有 revisit 條件就宣告、把它當成 thesis 的替代品

### Materialized Analyst View（APP 讀的那份 artifact）
`AnalystView` 預先算好並 atomic 寫下的 JSON（`webapp/`，`library/private/app/analyst_view/<TICKER>.json`，2026-09-07 Step 5）。產品 invariant：**`LLM changes cognition; APP reads cognition`**——materialize 是唯一會跑模型、連 DB、讀 private ledger 的一步；serve 只做 open → parse → validate。它是 **derived cache 不是 authority**：刪掉重跑就會回來（L10）。帶**兩個 digest**：`content_digest`（整份內容，偵測半份寫入或事後竄改）與 `freshness_identity`（只含**認知狀態**——as-of、context digest、read model 版本、readiness、refresh overall；**價格動了不算認知變了**）。malformed／版本不符／digest 不合一律 fail closed 回 **503**；⚠ **「artifact 讀不到」（503）與「這檔沒有研究結論」（200 ＋ `readiness=blocked`）是兩件事，不得同形**。超過 `STOCKBOT_APP_MAX_AGE_HOURS`（預設 24h）標 `stale`——**stale 照樣回，但絕不觸發重建**。
*Avoid:* 把 artifact 當資料來源回寫、cache miss 時自動重建、用 stale 當錯誤

### Review Condition（假設自帶的 machine-readable 觸發條件）
`metric`／`scope`／`period_end`／`period_kind`／`operator`／`threshold`／`on_trigger`／`note`。由寫假設的人明示，引擎拿 Engine C 觀測（年度＋exit quarter）對照；滿足 → `disproof_signal` → 該假設 `on_trigger` state。`note` 是人寫的下一步（例：下修至 +45%），引擎只讀不做。也可經 Event Watch `hypothesis_ref=oa_*` 喚醒。
*Avoid:* parser 讀 rationale 自由文字、觸發後自動寫新假設

### status／basis（read model 的兩個語意軸）
每一格（`Datum`）都帶兩個封閉字彙。**`status`** 回答「這格有沒有東西、為什麼沒有」：`available`／`partial`／`stale`（2026-09-06 起**只**表示時間／排程到期）／`review_required`／`invalidated`（有值但不得當 current，由 `alpha/refresh` 決定）／`missing`（有能力、這檔沒資料）／`insufficient_evidence`／`not_modeled`（**系統還沒有這個能力**）／`not_applicable`。⚠ 2026-09-05 起 `internal_fundamentals`／`earnings_bridge`／數值 gap **有能力了**：沒有假設或基期觀測是 `missing`，不再是 `not_modeled`；模型輸出另帶 `dependencies`（假設 id、觀測 ref、`input_dependency`、期間、口徑）。**`basis`** 回答「這是哪一種知識」：`deterministic`（既有規則算出，如 Q1）／`observation`（直接讀自 authority）／`heuristic_proxy`（如 trailing／forward PE − 1）／`session_judgment`（Q2–Q5、thesis、variant view）／`narrative`（bull／base／bear、Decision Store 散文）／`structural_inference`（圖上多跳推論）／`none`。型別層強制 **Missing != Zero**：沒有值的狀態不得帶值。
*Avoid:* confidence（那是 session 自評）、data quality score、把 status 與 basis 壓成一個欄位

---

## Alpha Edge（2026-09-16 轉向後的詞彙）

定義來自決定紀錄 `docs/brainstorms/2026-09-16-alpha-edge-discovery-requirements.md`（D0–D15）。**機制交付前這些詞只存在於文件**；對應的 ROADMAP Phase 交付時回填查證命令。

### 四層漏斗（Discovery funnel）
alpha 流程的骨架，四層各答一題：**發現**（誰值得進佇列）／**篩選**（它是不是倍率候選）／**表達**（怎麼買、怎麼抱、怎麼砍）／
**量測**（哪個管道與特徵產出贏家）。跨檔排序與籃子 filter 已於 2026-09-22／23 Phase 0 退役（G1）；漏斗不重算分數，篩選只過濾。
*Avoid:* pipeline stage 編號、把漏斗當成分數、把「篩選」讀成排序

### 覆蓋厚薄（Coverage thickness）
候選門檻（D11）：`analyst_count` 與市值，不限上市地；非英語 filing 是加分不是門檻。AXTI、AEHR、POET 與台股同一把尺。
它是篩選層的 filter 輸入，不是折扣、不是分數。
*Avoid:* 上市地門檻、流動性門檻、Crowding Discount（舊的尺寸折扣）

### 帳號登記表（Account registry）
X 來源的**封閉清單**（D5），tier 三值：`probation`（新帳號一律）／`measured`（樣本夠：≥20 則具名點名、跨 ≥5 檔）／`trusted`。
tier 只影響 pq1 優先序，不影響入池；升降是一季一次的 pq2 manual。**推文永遠是 tier-4 lead**，登記表不是證據、不能升 `evidence_tier`。
*Avoid:* whitelist 當證據、舊字彙 candidate／active／suspended、influencer score

### 蓋章（Post stamp）
每則被 harvest 的貼文自動附上**貼文時間＋當日收盤價＋具名實體**（D5）。沒有蓋章就算不出「點名後」的報酬；價格不得事後回填。
*Avoid:* 用 ingest 時間冒充貼文時間（同 INV-6）

### 帳號計分表（Account scorecard，2026-12-06 退役）
**已退役**（Phase 9A Step 9A.3：每天抓約 200 檔價、濾掉九成五的技術貼文、加分從沒接上）；2026-12-12（Phase 9D Step 9D.3）模組拆掉，
由下面的「發現地圖」接手，成績單最下面那一段改叫「誰在指路」。以下是它當時的定義，留著讓舊紀錄讀得懂。
每週對每個登記帳號算五欄（D5）：點名後 30／90 天對 QQQ **與 SOXX** 的超額報酬中位數、點名前 30 天漲幅、追源成功率、
假設命中率、no-go 率。**必印量測起始日與樣本數**，並印三個已知偏差（倖存者、後見之明、2026 光互連單邊上漲）。
它是量測，不是訊號：不參與排序、不給尺寸（`AGENTS.md`「技術訊號的地位」四條件）。
*Avoid:* 拿它排序、拿它給尺寸、樣本不足時省略起始日

### 回溯評分（Backfilled scoring）
（隨帳號計分表退役；留著讓舊紀錄讀得懂。）用既有 lead（`published_at`＋`entities`）配歷史價，今天就算出計分表的前兩欄，不等半年。付費補抓分三段停損（免費來源先判、
付費探針 100～200 則、stop rule：20 則具名點名跨 ≥5 檔就停），`harvest_config` 另設每月 X 總花費上限。
*Avoid:* 海測（抓滿 3,200 則）、把回溯結果當前瞻證據

### 心跳（Heartbeat）
Daily 三層中的第一層（D12）：**零 LLM**、純 Python 排程、固定五段（資料新鮮／變了什麼／佇列／部位／誰在指路——2026-12-12 起是發現地圖那一行＋兩個到期提醒，原「帳號計分表變動」），
推到既有 Discord publisher。LLM 失敗心跳照發；「未 triage N」必印。規格見 `docs/ARCHITECTURE.md` §4.1。
*Avoid:* brief（心跳不做判斷）、把 pq2 核准搬進心跳（核准的載體仍是對話）

### 分類層（Triage layer）
Daily 三層中的第二層（D12）：便宜模型跑 signal-triage，每日硬上限，失敗不阻斷心跳。研究（第三層）只在互動 session 的
research-drain 跑，daily 的 `drain_limit_per_run` 歸零。
*Avoid:* 無人值守 drain、讓分類層寫任何 authority

### 判斷錯了值多少（Downside overlay）
⚠ **已退役（2026-09-23，Phase 0 E 組）**：四價（賭對了值多少／判斷錯了值多少）的算術與首屏那把尺已刪；`bet/downside.overlay` 的 Abstention 字彙與 `scenario="downside"` 的 ledger 資料留。反證那一端沒有退役——2026-09-30（Phase 3 Step 3.7）起個股頁 `downside` 面板「錯了怎麼知道」把這家公司名下每一條反證連到盯它的 watch（沒有的印「未盯」），歸屬與落格與心跳段 2 同一套。
與賭注（variant overlay）**對稱**的 scenario（D2）：反證觸發後的假設套**同一條橋**、同一套估值與報酬算術，得到「認錯時值多少」。
它是條件句，不是 bear case、沒有機率加權；與「賭對了值多少」並排就是短評那把尺的兩端。
**2026-09-18 已交付**：`scenario="downside"`（`ASSUMPTION_SCENARIOS` 第三個值），寫入端沿用
`python -m alpha assumptions <T> --add spec.json`；型別層規則與 variant **完全同一組**——只能是核心 driver、
必須 `independent`、必須至少一條 supporting 證據。**第三條就是「這不是 bear case」的閘門**：
bear case 的毛病不是它悲觀，是它指不出根據。缺席同樣分兩種（`bet/downside.overlay` 的 Abstention
＝刻意不主張；沒有＝還沒寫），且 `variant.overlay` 的 Abstention **不得頂替**它。
*Avoid:* bear case、probability-weighted expected return、散文式下檔、拿賭注的 abstention 當下檔的答案

### 歸零旗標（Wipe-out flags）
四盞紅黃綠燈（D2）：現金跑道／負債／稀釋／going concern。**只給燈不給數字**（算出顏色的數字住稽核層），
屬量測（同總曝險倍數、追繳門檻那一類），不參與排序、不給尺寸、不進籃子 filter。IQE.L 是第一個要測的案例（D7）。
判色規則住 `alpha/wipeout.py`（純函式）：**零憑空門檻**，只有符號比較加兩個指得出出處的常數——12 個月
（IFRS／UK going-concern 最短評估期）與 365 天（一個完整會計年度）。
負債那盞比的是**借款**＝總債扣掉同一季的租賃負債（2026-11-10，failure log #118）：租約按月從營運付、不是到期要還的借款，另列一行；
分不出租賃（Yahoo 季報表還沒上那一季、人工觀測沒寫）就照總債判，理由句自己說「總債可能含租約」。
⚠ **第四態是灰，而灰不是綠**：綠燈只能由「量到了而且沒事」產生，由「沒量到」產生的綠是一個憑空的安心。
每盞灰燈自己宣告是哪一種沒有（`absence_kind`），呈現層不得 parse 理由句去猜。
查證：`python -m briefing alpha-card <TICKER>`（13f 段）、`python -m briefing analyst-view <TICKER>`、心跳第 4 段。
*Avoid:* 合成一個分數、把黃燈讀成「減碼」、**把灰讀成綠**、拿燈擋掉候選

### 財務三題（Three questions）
財務只回答三個是非題：**會死嗎／已定價嗎／出現在數字裡了嗎**（決定紀錄 §4；Phase 3 Step 3.3）。程式只印數字、資料源、口徑與規則，「是／否」由寫敘事的人宣告並引用那幾格（使用者定案 #5）；會死嗎＝四盞歸零旗標。已定價嗎**唯一依據是三條線賠率卡的 ②**（現價要的營收是哪一年共識的幾倍；2026-12-09 Phase 9C 修訂 A9）：
敘事照卡寫、寫「已反映」一定寫到哪一年；有卡而 ② 算得出來不准答量不到、答是／否要 ② 算得出來（寫入端與可開起始門同一條）；沒卡不擋、照說「還沒有三條線卡」。
舊的三行（①自家三年歷史百分位、②主題等權組中位數、③相對組 30／90 日漲幅）2026-12-06 Phase 9A 退役，12-09 起寫入端拒收它們的記號；舊敘事照讀、
由 ⑤ 被動格「敘事還在用舊尺」計數。**不設「已定價」門檻、不長回估值模型。**
查證：`python -m pytest tests/test_three_questions.py tests/test_priced_since.py -q`。
*Avoid:* 目標倍數、同業折價率、「低於 X 百分位＝便宜」、把組中位數讀成合理價

### 主題等權組（Theme cohort）
「已定價嗎」②③的對照組，也是 Phase 5 量測的基準（決定紀錄 §4.2、G9 共用同一個定義）。成分是判斷：研究步驟把 spec 凍結進一個 pq2 編號，使用者 go 之後由 `python -m engine_b.todo complete-theme-cohort <n>` 比對 digest 才寫；append-only、等權、不排序。`python -m alpha theme-cohort` 只讀。
排除名單每一項寫出它點名的名冊公司（`company_ids`，2026-10-30 起鑄號必填）：組落地前，成員與排除在外的新鏈公司，第一份敘事都要等（failure log #26／#114）。
可以有很多組（一個題材一組，以紀錄的題材認組、不以檔名）；量測時**每一列只跟自己所屬的組比**（以 company_id 比對組員），不是組員就印缺席 `not_in_any_cohort`，不借別的題材的組（2026-10-06 起，`alpha.theme_cohort.cohort_for_row`）。
*Avoid:* 籃子（Phase 0 退役的 filter 的字）、權重、「組內最強」

### 邊緣判定（Edge）
這一檔算不算倍率候選：`config/alpha_screen.json` 的市值 ≤10B **且**覆蓋 ≤12 位（市值先正規化成 USD）。三態：邊緣／非邊緣／邊緣無法量（缺輸入不放行也不濾掉）。只決定候選板把它放哪一組（非邊緣進「非倍率候選」），**不排序、不給尺寸、不擋成交**。純函式 `alpha/edge.py`。
邊緣無法量缺的是**篩選的輸入**（多半是分析師家數），不是敘事的 X：它只擋宣告可開的檔（附組「可開但邊緣無法量」），缺 X／不要照敘事分組、卡片帶「邊緣無法量：缺…」標記（2026-10-30）。
**遲滯（2026-11-01）：** 有敘事的檔要**連續兩次**判非邊緣（今天＋輸入日前一天的 as-of 判定）才進「非倍率候選」、才出現撤回建議；今天才翻的印「非邊緣待確認——明天再看」照敘事分組；翻回邊緣不加遲滯。**在門檻上**＝分析師在上限 ±1 家或市值在上限 ±10% 的帶內，候選板、心跳段 2、closure-gate 每天印檔數與名單——只計數、不排序、不改門檻（failure log #110：四檔都在帶內翻轉）。
*Avoid:* 把邊緣讀成「可以買」、為了讓可開非空調門檻、把邊緣無法量讀成缺 X、把「在門檻上」讀成排序或調門檻的依據

### 候選狀態板（Candidate board）
每一檔「現在是哪一種候選」的每日重算板（Phase 3 Step 3.6）。四組封閉字彙：**可開／缺 X／不要／已持有**（2026-11-03 起；之前多一組「已定價等回落」，已併回可開）；另有五個附組：非倍率候選（非邊緣）、可開但邊緣無法量（宣告可開、邊緣判定少一個輸入，不放行）、舊版（v1 敘事沒有候選狀態）、**不可開・敘事說可開**（宣告可開但每天重驗的起始門破了，原名「前提失效」，敘事該重寫）、**不可開・敘事說不要**（宣告不要但起始門沒過——2026-12-09 修訂 A10 起「不要」只留給門過了的檔），以及「無敘事 N」只計數不上板。畫面上兩個不可開都印「不可開：卡在 X」（X＝沒過的那幾項）。宣告來自敘事，已持有來自 Sheet（alpha、股數 > 0），兩者不同時兩個都印。可開為零就零。APP 首頁「公司」`#/`（2026-10-28 候選板頁併進首頁；2026-12-09 修訂 A11 起是一檔一燈的名單，有顏色的燈只給做完的檔——見下一條「做完、沒做深」；各組檔數 0 也印在最下面）；推導 `alpha/providers/candidates.py`。個股頁首屏末行（Step 3.7）照抄同一個推導，外加財務三題三個字——不上板的檔三個字照印。
*Avoid:* 排名、首選、「最值得買」、把組內順序讀成優先序（組內是 ticker 字母序）

### 做完、沒做深、名單一檔一燈（Done / not done deep / one-light list）
**做完**＝照現行規則寫的敘事（沒有退役記號、該分軌的分了）＋寫給這一版敘事的短故事＋三條線卡，三樣都有（Phase 9C 修訂 A11，2026-12-09 使用者「我打開然後只看到一堆沒做過 然後我根本不知道我看到的是不是garbage」「都ok 做完吧」）。**只有做完的檔才有個股頁**；其餘一律**沒做深**——敘事、讀圖、等待照樣留在帳上當研究材料，只是不上頁。規則再改（退役記號多一個）或卡、故事撤了，那一頁在下一次物化自動退回名單、直到重寫。判法只有一個（`alpha.candidates.page_gaps`），候選板每一列與個股頁的產生端共用；「這一輪讀不到」與「沒有」分開（讀不到的不產新頁、也不拿來刪舊頁）。**APP 首頁是一張名單**：候選板的每一檔一行一個燈——🔵 已持有（Sheet 的事實，照亮）／🟢 可開・軌別／🟡 缺 X／🔴 不可開：卡在 X 或不要／⚪ 沒做深（收著，每行只印差什麼）；有顏色的燈只給做完的，只有它們點得進去。列上只有程式每天算的數字（那一頁卡片的 30 個交易日漲跌），不印寫於哪天——出事才一個兩三個字的燈（該重寫、有新事）。沒頁的代號點進去印一句「這一檔沒做深，名單上只有程式算的數字」。
*Avoid:* 把「沒做深」讀成「不值得」（它只說還沒照現行規則做完）；把組序讀成名次（組內照代號）；讓沒做完的檔借舊頁上頁

### 大買家健康度條（Buyer health bar）
首頁最上面一條，印現行題材的需求錨序列（`config/demand_anchor_series.json`：雲端四大現金資本支出合計、NVIDIA 營收、Oracle 資本支出、
CoreWeave 資本支出）各自最新一季的值、年增、可知日與缺哪一家。它回答「需求那一頭還在不在長」，全 APP 只有這一份（個股頁不再各帶一份；
大買家沒有個股頁，點到它會指到這一條）。只印不判（Phase 9C Step 9C.4，2026-12-09；plan §0.2）。
*Avoid:* 把它讀成健康分數（不亮燈、不上色、不合成一個數、不給動作）；把序列當需求的全部（每一條都是代理：資本支出含非 AI、不含融資租賃；
OpenAI、xAI 私有沒有申報值，融資型買家只到「已知至少」）；改錨的設定來「修」它（讀圖比整條需求錨鏈，改錨會讓讀圖大面積變舊）

### 這一版還沒選（Not chosen for this version）
可開的檔，這一版敘事你還沒在「看了沒買」的帳上選過（或上次選「等到條件」已到期）——首頁名單那一列亮「還沒選」，與心跳短版 ③
「可開待你選」是同一個判法、同一份名單（Phase 9C Step 9C.4，2026-12-09）。敘事換版一律再問；選了不要，這一版不再問。
**只問做完的**（2026-12-10 讀②修正 A；使用者：「可開待我選是啥意思 是叫我去做深嗎？」）：可開但沒做完的檔（沒有個股頁）不亮、
不進 ③，③ 一句「另有可開但還沒做完 N 檔」——那是研究佇列的事，做完才進來問你。
*Avoid:* 把它讀成推薦（它只說球在你手上）；帳讀不到時把沒亮讀成「都選過了」（那時可開組印警告、計數印未驗）；把「沒做完不問」讀成「沒做完就不是可開」（候選狀態照舊，只是還不是你的球）

### 圖上還沒有的層（Missing layer）
線索停放時，停放的人判斷「圖上沒有這一層」而登記的白話層名（選填它掛在哪個既有節點或需求錨底下）。APP 每日頁「浮出來、圖上還沒有的層」
照層名分組印幾則、最新日期、幾個來源；線索離開停放就消失。要不要把那一層拆進圖由你點名（decompose 選題）（Phase 9C Step 9C.5，2026-12-09）。
**門檻與拆層提案**（2026-12-12 Phase 9D Step 9D.5）：一層的點名線索來自**不同來源至少 2 家**（X 照帳號、雷達照網域、一手照公司；同一個網址只算一次；
我們自己登記的研究題不算），或有**一則買方資本承諾的一手**（MOPS 重訊取得設備、不動產廠房）——過了門檻，系統每天自動鑄一題**拆層提案**
（pq2，同時最多 2 題，與 decompose 提案共用）：go＝登記研究題並記「拆」，不含入圖；drop＝記「不拆」。**沒過門檻的只計數、不列名**。
**不養**（同日）：拆過的層，研究題全部到終局（停放而不再等、或判不做）而沒有一題入圖或備包，程式自己追加「不養」，那一層收進「已說不拆／不養」；
之後有新線索點名同一層才重問。
**不拆**（2026-12-10 讀②修正 C）：你說不拆的層記進一本只能追加的帳、不再列；之後有新線索點名同一層就列回來重問（不是永久隱藏）。
**拆**（同日）：同一本帳記「拆」＝**已排研究**——一定指回一題登記好的研究題（「誰供應這一層」，pq1、不占 pq2 編號）；那一層不再問你，
每日頁改印研究題走到哪。還在等你說的層，Discord 短版 ③ 每天印一行（回「拆 X」或「X 不拆」），不必翻 APP。
*Avoid:* 把「圖上沒有這家公司」或「這一層沒有讀圖」也當成缺層（層在圖上、缺的是座位或讀圖）；把則數讀成「該先拆哪一層」的排名；把「不拆」讀成「這一層不重要」（它只說現在不拆、新證據來了再問）；把「拆」讀成「已入圖」（入圖照舊走人工 `go`）；把「過門檻」讀成「這一層是瓶頸」（它只說不是單一來源的傳聞、值得問你一次）；把「不養」讀成「研究證明這一層沒機會」（它只說這一輪研究題都停了、沒有入圖，新證據來了再問）

### 起始門與加碼條件（Start gate / add-on conditions）
「可開」是每檔各自過的**起始門**（2026-11-03 盲點修法第 18＋16 條；決定紀錄 §10.3）：會死嗎不是紅、押的那一層讀過且判讀不是 neither（判不出可以）、反證已寫下且有到期、「已定價嗎」寫成一句脈絡（已定價時翻倍條件寫得更嚴）。讀到邊（客戶為什麼選它的變體、什麼會讓它被換掉）與十項深挖清單是**加碼條件**：住同一份敘事、各自鑄 watch，新的一手文件對上就醒、到期重問；還沒查的項目數進 ⑤「加碼條件還沒查」，由研究 session 在 drain 補齊——不是使用者。「查過」只有三種寫法算：指得回來源的引用、「不適用：理由」、「加碼條件：c<n>」；其他字（「待查」）寫不進去（2026-11-04 R2）。起始與加碼是兩個時點，不是尺寸；兩道門的設計只由使用者在決定紀錄裡改。**2026-12-09 修訂 A10（使用者「好 go A」；決定紀錄 §10.6）：起始門每一檔有敘事的都驗**——四項（會死嗎／押的層／反證／已定價）過或不過印在個股頁頂端，門沒過的顯示「不可開：卡在 X」、不用人寫理由；「不要」只留給四項都過了、研究判斷不押的檔，而且理由要指得回這一版敘事某一格的逐字或三條線卡的某一格（`candidate_state.basis`，新寫的寫入端要求；舊紀錄照讀、標「舊紀錄沒指依據」）。缺 X 與已持有照留原組、四項照印。舊的「已定價等回落」紀錄讀成可開、走同一道起始門，不回寫——畫面上的「敘事宣告」照印當時寫的等回落，可開天數從 11-03 讀成可開那天起算。**2026-12-09 修訂 A11（使用者「我們要的是A軌跟B軌跟都不是吧」「都ok 做完吧」；決定紀錄 §10.7）：先分軌、會死嗎只當燈**——四項改成**分軌／層讀過／反證寫了／已定價寫了**（短標照實說檢查的是什麼）。分軌＝可開必寫軌別（B 軌／A 軌／週期時間差，字彙與三條線卡同一份）＋依據（`candidate_state.track_basis`，寫法同不要的 basis）；有卡時要和卡一致；B 軌有紅燈時依據要指到卡的安全墊或現金那一格。會死嗎的四盞燈照印在頂端、不擋——A 軌本來就安全墊薄。「照現行規則寫的嗎」（`brief_rule_gaps`：沒有退役記號、該分軌的分了）決定首頁名單的燈與個股頁做完與否。
*Avoid:* 把起始門讀成「該買」（買不買、買多少是使用者在短版 ③「可開待你選」下的）、為了讓可開非空放寬起始門、把加碼條件達成讀成加碼訊號（它只提醒）

### 逾期型反證（Deadline disproof）
敘事的一條反證寫成「X 未在 D 前發生」並標 `deadline: true`：到期本身就是觸發（2026-11-03 盲點修法第 10 條②）。事件型反證要等一份新文件才醒，輸家常常什麼都不發——所以持有／可開的敘事至少要有一條這種。**只是宣告**：到期照舊是重問，不自動判觸及、不改出場規則；短版 ④ 每天印「逾期型反證 0 條的持有／可開敘事 N」。
*Avoid:* 把到期當成自動出場、用字串比對去猜哪條是逾期型（L16：宣告欄才是那個分類）

### 重開條件（Reopen condition；2026-11-03 退役）
2026-11-01～11-03 等回落的敘事寫下的「股價或自家三年百分位到哪裡就重開」。等回落併回可開後不再寫、不再讀；舊紀錄裡的照存（append-only）。已定價改寫成可開那一句脈絡。同期的「只差已定價」（等回落列只剩已定價擋著）一起退役。
*Avoid:* 在新敘事裡寫重開條件、把舊紀錄的重開條件讀成買點或目標價

### 圖頁三區（Graph page zones）
APP「圖」`#/graph`（2026-10-28 讀圖、走圖、層說明清單、結構表四頁合一）把每份現行讀圖照**判讀的字**分三區：**押得下去的層**（判量或換不掉＝`BETTABLE_READING_KINDS`；2026-11-03 起與可開的起始門分開——起始門多收判不出，判不出的層照樣在下一區）／**還判不出的層**（判不出；押在這裡的缺 X 印在卡上——缺的多半就是這一份讀圖）／**不是機會的層**（判都不是：這個位置本來就不卡；預設收合）。分區住 `.meta.json` 的 `reading_zones`（`webapp/materialize.py::reading_zones`），字彙外的判讀進「未分區」不消失。區內照節點 id、卡內公司照首頁組序——都不是名次。
*Avoid:* 把「押得下去」讀成「該買」（它說的是這一層，不是這一檔）、把區內順序讀成優先序

### 成績單（Report card）
APP「成績單」`#/positions`（2026-10-28 追蹤表與帳號計分表合一）回答「我們說過的話、追過的來源，後來對不對」。paper 線照**寫下判斷那天宣告的候選狀態**分組（`claim_groups`＝敘事能宣告的三種，0 也印——「當時說可開 0 檔」與「沒資料」是兩件事；11-03 前說的「已定價等回落」照當時的字另列一組），每組一張點圖：一點一檔、橫軸是寫下後到現在的報酬；**不照報酬排、不算組平均**（唯一例外是 Discord 短版每週一那一行「紙上籃子」：寫下時說可開那組的等權報酬，使用者 2026-11-19 決定印）。最下面一段「誰在指路」（2026-12-12 接替退役的帳號計分表）：一人一行發現地圖，點開才畫他指過的層；再下面是「最早提到它的管道」小表——追蹤表每一檔照「我們第一次登記的那則線索」的來源分組，一組不到 5 檔只印檔數。來源 tier 的「佇列加分」只動研究佇列（pq1）的先後，不動任何判斷；升降一季一次（pq2）。
*Avoid:* 把點圖的左右讀成名次、拿組間的分布差當成「哪種判斷比較準」的結論（樣本才幾週）、把佇列加分讀成可信度分數

### alpha 全歸零淨值少幾 %（Alpha wipe-out share）
系統給的第三件事（D2）：alpha sleeve 全部歸零時淨值少幾 %。純呈現、零門檻；尺寸仍由使用者決定。alpha 格自 D1 起只觀測不設目標。
它**就是 alpha 佔 NAV 的比例本身**（`beta` artifact 的 `risk.snapshot.alpha_total_weight`），不另算一份——
⚠ 別和心跳同段的「alpha 占**已投入非現金**」混用：兩者分母不同（NAV 含現金）。印在心跳第 4 段。
查證：`python -c "import json;d=json.load(open('library/private/app/state/beta.json',encoding='utf-8'));print(d['risk']['snapshot']['alpha_total_weight'])"`
*Avoid:* 目標比例、建議尺寸、把它讀成上限

### power-law 統計量（Power-law statistics）
追蹤表的三個主統計量（D15）：**12／24 個月內達 2 倍的比例、最大單檔貢獻、籃子總報酬**；等權中位數保留但降為次要。
住 `library/private/decision_lab/outcome_aggregate.json`，心跳第 4 段印出。
*Avoid:* 只看等權中位數（量不到 power-law）、把它讀成勝率

### 多年反向橋（Multi-year reverse bridge）
⚠ **已退役（2026-09-23，Phase 0 D 組）**：`alpha/reverse` 與 `briefing/multi_year` 已刪、`multi_year` kind 退役；判斷檔的 `multiple_horizon` 資料留但不再消費。
表達層的目標儀器（Phase 7，最後做）：問「**五倍要什麼為真**」——從目標倍率反推每一年的營收／利潤率／稀釋要走到哪，
沿用 `alpha/reverse` 一次只解一個 driver 的紀律。取代 FY+1 EPS × 目標倍數找 20% 錯價的主流程地位；隱含報酬兩桿原則不變。
*Avoid:* bull case、DCF 之名行猜測之實、跳過兩桿拆解

### Lead 到期（Lead expiry）
parked 超過 **60 天**未動的 lead 自動標 `expired` 並計數、**不刪**（D15，INV-2：每個等待都必須有到期）。計數印在心跳第 3 段。
*Avoid:* 靜默沉底、刪除、把 expired 讀成 no-go

### 賭注句（Bet line）
一檔一句四格：押什麼｜翻倍要哪個營業數字｜下一個對帳日｜認錯看哪一條（A0，2026-11-22）。寫的人只寫故事紀錄的選填鍵 `bet`（押什麼的字、翻倍條件、第幾條反證）；押哪一層、對帳日、那一條反證的 watch 由程式照抄與重算。欠賭注句的只有可開與已持有。
*Avoid:* 目標價、報酬率、把「翻倍要」讀成預測、拿它排序

### 淺寫頁首（Light hero）
還沒做深的檔的個股頁頂端那一段：一個標題＋三、四段，讓人讀完知道這檔在賭什麼、值不值得點名做深（2026-11-27 使用者「走2」）。寫的人只寫故事紀錄的選填鍵 `hero`；**只用帳上已有的敘事與證據**、不對外蒐證、不看價格，每句句尾帶來源等級。欠頁首的只有可開與已持有、而且還沒有故事頁的；敘事換版就跟著故事一起過期。做深之後由故事頁取代。
*Avoid:* 把它當成做深過的故事、為了寫它去抓新文件、寫進價格或目標價、拿它排序

### 對帳日（Reckoning day）
「什麼時候知道」那一格自己寫到的日子，或名冊的檢核點——下一份會讓賭注變清楚的文件哪天出來。只認帶年份的日子，或寫得出確切月日且在寫下那天之後 90 天內的；那一句原文永遠跟著印。反證與加碼條件的到期也排進日曆，但不當「下一個對帳日」（到期是到時候重問，不是哪一份文件出來）。
*Avoid:* 把到期日當對帳日、把重看日（候選狀態在等的那筆 watch）當對帳日

### 劇本、劇本卡（Playbook / playbook card）
**劇本**＝過去某一段：某個集中的需求把量灌進一層薄的供應商，那一層怎麼起來、高點前後出現什麼、怎麼結束。**劇本卡**＝一段一張、欄位定死、每格帶日期的一手原句（`docs/reports/phase8/playbook-cards/`；Phase 8 第一輪）。描述型、不是 authority：卡上的公司名不建節點、不進名冊；劇本庫開放追加，但補樣本之前先寫下挑的規則。
*Avoid:* 「這個訊號有效」「N 段裡 M 段」當規則引用（要當依據先寫成前向假說或 watch）；把「回放」混成一個意思——repo 裡另有機械回放（H11–H16，零 LLM 的統計檢驗）、判讀回放（偵探回溯）與第二輪的回放語料（照圖的 schema 逐字抽取）

### 對照讀法（Analog read）
（2026-11-25 隨歷史劇本回放停做；定義留著，讀舊文件時用。）研究 session 站在今天讀對照表（與劇本卡）後，為一檔可開寫的：像哪一段、像在哪、不像在哪、現在走到第幾個月、照那一段接下來該看到什麼、沒看到就認錯（登 watch）。寫進敘事與賭注句，每句指得回表上或卡上的原句與日期；每份記帳、往後量。它是研究判斷（A3），不 gate、不排序、不選首選、不給尺寸。
*Avoid:* 模型直接給「買不買」；回到過去判讀（結局模型都知道，驗不了）

### 對照表（帶分母；Reference table with denominators）
歷史劇本回放原定的成品（2026-11-24 目標重定，`docs/brainstorms/2026-11-24-playbook-replay-regoal.md`；**2026-11-25 回放停做、這張表沒建**，Phase 8 改成個股故事的問題清單）：單位是**層**，名單＝從錨照當時文件裡的點名關係往上走**兩手**、碰到的層全收——漲的、沒漲的、下市的都在，所以有分母。每一列記四種**記號**（買家說缺、供應商自己說缺、買家拿錢綁產能、只有幾家做）各自第一次出現的日子、帶日期的事件與結果；**第 0 月**＝買家端第一次出手。記號是欄位、不是入選條件。描述型、不是 authority；回放裡模型只准逐字抽取。劇本卡（全是贏家）只當讀物，不進對照表。
*Avoid:* 拿對照表的比例當門檻、排序或首選（要當依據先寫成前向假說或 watch）；用今天的圖認當年的層與成員（今天的圖是知道結果之後挑的）；把「記號都有」讀成「會漲」

### 故事頁、問題清單（Stock story page / question list）
**故事頁**＝互動 session 照**問題清單**（先分類八問＋十二題）把一家公司寫成的一頁故事：誰賣給誰、它在賭什麼、夢多大、缺不缺、走過的路、再一次要什麼、什麼會讓夢醒（Phase 8，2026-11-25；清單住 `skills/stock-story/SKILL.md`）。它是研究判斷（A3）的呈現、不是 authority：不入圖、不改候選狀態；它是敘事的長版、一版對一版敘事，不取代敘事。寫好的頁收進**故事頁的帳**（`python -m alpha story-page add`，只追加），APP 個股頁印它——使用者 2026-11-26 定案它取代原本的個股頁（故事，系統現值拆進講同一件事的那一節；沒做深的檔印淺寫頁首（有寫的話）與短故事，現值接在對應的格後面；舊版過渡期住 `#/old/<代號>`，2026-11-28 刪除）；私有網頁只在要分享給別人時才另發。節序＝頁首只有故事 → 十二題 → **回頭看這是哪一種賭** → 空位與**對不上的**（頁上留空位；沒有「系統裡的它」那一節——2026-11-28 使用者「系統裡的它就是報告內容啊」：APP 照個股物化檔把帳上會自己變的每一項（候選狀態、押的那一層讀成什麼、會不會死、已定價嗎、反證與加碼條件有沒有醒、事件）接在講同一件事的那一節後面；故事講過的不重印（同日瘦身）；頁上只手寫和系統對不上的地方）→ 自評。格式與帳見 `docs/ARCHITECTURE.md` §6.12。
*Avoid:* 目標價、估值模型、跨檔排序；把故事頁的網址或券商原文寫進 repo；為了和系統一致去改故事（對不上的地方是圖或敘事要補的洞）

### 做深、蒐證包、落帳（Deep dive / evidence pack / booking）
**做深**＝使用者點名一檔、一句話串起兩段（2026-11-26 定案的分工）：偵探（`skills/detective`）先**蒐證**（公司、買方、對手、賣方以外的技術文件、媒體；全程不看股價）、拼線索、**落帳**，再由故事頁（`skills/stock-story`）呈現。**落帳**＝故事頁寫到的東西系統要先知道：新讀的文件存節錄、圖的洞登記成線索（入圖照舊等人工 `go`）、敘事換版、把「夢醒」與「再一次要看的」登記成等待——在動筆之前做完。**蒐證包**＝落帳之後的一份私有清單：十二題逐題有哪些證據、哪些查不到、圖的洞、哪幾條等待已登記；它是故事頁唯一的輸入，定稿之後才抓股價。只說「偵探 <代號>」＝只拼已經讀過的文件。
*Avoid:* 邊寫故事邊查（查到的沒落帳，系統不知道）；把做深排進無人值守或 research-drain（只由使用者點名）；因為故事需要就催入圖

### 冷讀（Cold read）
故事頁交稿前，由乾淨 context 的唯讀便宜模型從頭讀一次——只給那一頁看得到的字，不給問題清單、不給對話（2026-11-26；常規 opt-in 住 `AGENTS.md`「協作與邊界」）。它回五句重述、沒解釋的詞、要重讀的句子、還想問的、重複的、最容易被讀錯的地方；主 session 拿重述對頁首、拿「還想問的」對問題清單。它抓的是清單抓不到的那一類（讀不懂、太長、讀錯意思）。準不準只看一個數：使用者讀後說的話，它先抓到幾成（記在漏題帳）。
*Avoid:* 把冷讀的回報當事實來源或判斷的依據；讓讀者查資料或給投資建議；沒量過就拿它擋交稿

### 對版（Rebind）
敘事換版之後故事頁要做的小事：讀新舊兩版敘事的差，頁上講的沒變就記一句理由、把頁綁到新版，變了才小修那一節（2026-11-26）。故事頁不因為敘事換版就整頁重寫；整頁重寫只由使用者點名。它是待做清單的一格「故事頁該對版」，和「頁上寫了但沒登記的等待」「故事押的節點和敘事押的不同」一起數（`python -m alpha story-page gaps` 列同一份；頁上講的沒變用 `story-page rebind`）。
*Avoid:* 沒讀新舊差異就重綁；為了讓那一格歸零把頁上的等待刪掉

### 先分類（Dream type）
動筆前執行者自己答的工作表，答案寫在故事頁尾的「回頭看，這是哪一種賭」（2026-11-25 使用者讀到放在頁首的那一版：從頭讀讀不懂，所以不放頁首）：這是哪一種夢——**夢坐在誰身上**（自己，還是買家買更多）、岔路成立時往上還是往下、夢的大小數不數得出來、市場知道了嗎（問的是知不知道；貴不貴是三題裡的「已定價嗎」）、上次漲買的是什麼、贏對手的原因有沒有買方的話或數字。收成一張**四格**：答案在數字裡或岔路裡 × 別人做過這個功課了嗎。只有亞泰、Sivers、Aehr 三個例子、沒量測過。
*Avoid:* 拿四格篩選、排序或當門檻；把「市場知道了嗎」讀成估值判斷；把這張表放在頁首

### 漏題帳（Missed-question log）
問題清單夠不夠用的成績單（`docs/reports/phase8/story-question-log.md`）：每檔記使用者讀完故事頁後問的每一句，分**清單外**（不屬於任何一題）、**題內**（有那一題但沒答好）與**寫法**（講的是讀起來怎樣：讀不懂、太長、讀錯意思；2026-11-25 加）。**九成**＝清單外不超過一條；連續兩檔做到，清單才算夠用。寫法不計入九成，但每一條都要變成 skill 的一條寫法規則或交稿前核對的一行。
*Avoid:* 把它當研究進展（它量的是機制）；把題內的問題算成清單外來改清單；反過來把清單外判成題內或寫法來過線（分類是執行者判的，使用者可以改判）

---

## Phase 9 消費與研究詞彙（2026-12-06 定案）

### B 軌 ／ A 軌（Track B / Track A）
使用者 2026-12-06 校準後的雙軌打法分類（描述標的性質，**不是部位尺寸公式、不是排序**）：
- **B 軌（重裝鑽石，主力）**：有清楚安全墊（老本行現金流／自有淨現金）或高能見度長約，且現價還沒把未來結帳完、做滿天花板達 2–5 倍的標的（不設 100 億市值硬門檻，中型鑽石如 `COHR` 亦屬此軌）。
- **A 軌（技術彩券，極小比例）**：安全墊薄、但具技術岔路突破或高份額放量潛力的標的（如 `SIVE.ST`），只適合小注、不攤平。
- 另有 **週期時間差博弈**（如 `AXTI` 供給時鐘撞車）與 **Pass／等條件**（如 `POWL` 體質極好但物理產能鎖死天花板）。
*Avoid:* 拿 B/A 軌分類換算買進金額、把 A 軌當成 B 軌重倉或攤平

### 三條線賠率卡（Three-line card）
嵌進個股故事頁的決策卡片（拆成四塊接在夢多大、對手、買方、夢醒四節後面、不放第一屏；位置由 9C 用 APP 真實頁面定版——9B plan 修訂 A5；2026-12-06 定案，取代舊「自家三年 TTM P/S 百分位」主尺；2026-12-07 Phase 9B 定案算法，`python -m alpha three-lines`），分兩層：**① 機械快篩層（0 Token）**對全候選由 Engine C 印出現價、距 52 週高點回撤、淨現金占市值、EV／明年營收、明年共識本益比，以及**反推行**——用單一泛用換算尺（本益比區間，使用者定的錨、不分產業）把市值翻成「現價要求的淨利／淨利率」；只印、不下「高於或低於」的判定、不亮旗。**② 做深卡**由研究 session 填一份假設檔（必填三塊：預收款／受限現金、稀釋／歸屬、訂單可取消與集中度；事實附逐字出處、假設附理由；不含任何價格欄位），**全部算術由 Python 固定函式執行**，輸出三條線，全部是區間、只講比例與營業量：① **安全墊（Floor）**——低谷情境（低谷營收 × 淨利率 × 倍數）＋自有淨現金，約現價幾倍；② **現價已結帳多少未來（Implied）**——出價 ÷ 常態倍數得出現價要求的淨利，用共識淨利率與常態淨利率兩個口徑換成營收，對共識、指引、做滿營收；③ **做滿天花板（Ceiling）**——做滿營收 × 淨利率 × 同一個常態倍數。**倍數只能往保守調**：一張卡宣告一個成熟常態區間，已結帳與天花板共用（不准假設倍數擴張），安全墊可另用更低的低谷倍數。
*Avoid:* 單點目標價、每股價位或「值多少」的欄位、把三條線相除成單一賠率數字、讓 LLM 心算倍數、拿卡片做跨檔全序或首選、把個股倍數對產業區間下判定（同業分組估值 2026-09-11 量過否決）

### 警示旗（Warning flag）
三條線做深卡上的兩面旗（2026-12-07）：**供給時鐘撞車**（同層對手新產能落地日 ≤ 本檔的驗證日，兩個日期各掛 watch；會亮）與**週期高峰利潤**（**不亮燈**：最新完整年度的淨利率、分析師估明年的淨利率、排除最新一年的歷史中位數三個數並排，逐年淨利率印在卡上——2026-12-08 使用者讀過六張卡後選定：在高峰是事實，押的就是獲利不回到從前，是不是高峰由故事「夢醒」那一節判斷）。只提醒、不擋、不計分。
*Avoid:* 把它和「會死嗎」四盞燈混稱紅燈（那四盞的紅會擋「可開」，這兩面旗不進候選狀態）；用滾動五年的中位數當基期（高峰撐越久中位數越高）；替週期高峰利潤訂門檻亮燈（燈分不出高峰和新常態，押對的那幾檔反而最會亮）

### 岔路明朗度（Fork clarity）
個股頁與三條線卡用來總結「每條關鍵技術岔路現在走到哪」的三級燈號表：🟢 **買方已用錢投票**（買方一手投資／長約／量產規格已站邊）、🟡 **技術爭奪中**（兩邊皆有試產或小單，勝負看物理關卡與認證）、🔴 **物理不利或純賣方自述**（物理瓶頸卡關、對手替代方案已出貨或大廠未表態）。每條必附物理硬卡點數字與翻牌時間窗。
*Avoid:* 只憑賣方自述判綠燈、把散文論述當成明朗度結論

### 主張對帳本（Claim track record）→ 現在是「地圖上的開獎欄」
2026-12-06 校準時寫的設計（取代舊帳號計分表的 30／90 天股價超額評分）：把業內來源人的**具體可驗證主張**掛進既有 watch、
等一手開獎後累計命中率與早於一手天數。**Phase 9D（2026-12-12）照使用者「先量兩個月」改成不另開帳：**開獎直接住發現地圖的
「開獎」欄，從既有的線索追源、入圖與等待導出，不在 watch 上加 `source_person`／`domain`。滿兩個月（2027-02-28）心跳提醒你看要不要另開主張帳。
*Avoid:* 用 30／90 天股價漲跌評業內技術來源、把轉述舊聞的熱度帳號算進命中率、另寫一份會和線索與等待對不上的「命中」帳

### 發現地圖（Discovery map）
APP 成績單最下面「誰在指路」、心跳段 5 那一行。**一列＝一個來源人（X 帳號）× 一層**（層是圖上的節點，或圖上還沒有的缺層）：
第一次指到的日子、指過幾則貼文、那一層當時圖上有沒有（缺層印它的去向：已拆／不拆／不養／已入圖／等你說）、開獎、早於一手幾天、我們挖了沒。
由 `engine_b.discovery_map` 從既有的帳導出（線索、追源、入圖、等待、缺層），**不另存一份、不讀價格**；每天 daily ⑬ 物化成 `discovery_map` artifact。
**不是排序**：沒有跨人或跨層的總分與名次，不 gate、不濾任何線索（triage 不讀它）；樣本不到 5 則不印比例與中位數。
*Avoid:* 拿它排帳號名次、拿它決定該買誰、把「最早提到」讀成「因為它才挖」

### 開獎（Outcome）
發現地圖上一列的結果：他指的那件事有沒有被一手文件證實。封閉五值——**證實**（那則線索追到一手原文、那則線索入了圖、或它掛的等待被一手文件觸及）／**還在等**（掛著的等待還沒到期）／
**到期未證實**（等待到了日子沒被證實）／**收掉未證實**（等待因別的理由收掉，例如線索結案——與「到期」分開印，2026-12-12 使用者選）／**沒掛等待**。
證實分「只點這一層」與「一則貼文點了好幾層」：後者那一則的證實會落到每一層，所以人那一行另印只點這一層的證實數。
*Avoid:* 把收掉的算成到期、把沒掛等待算成沒證實（它是沒在量，不是錯）

### Path Finder／發現率（Path Finder）
最早點出「圖上還沒有的層」的來源。一個人的 Path Finder＝他最早點名的缺層 N 層、其中後來拆了或入圖 K 層，印成 K／N。
「最早」照貼文發布日比（不是我們登記的日子），母體是所有登記過缺層名的線索；最早那一則不是 X 帳號時，那一層不算進任何人。
*Avoid:* 用 `first_seen` 冒充發布日、樣本不足時印比例

### 找帳號（Source scout）
找**新的**來源人（現有五個帳號是當初手挑的），Phase 9D Step 9D.4 起。只用 X API 的全歷史搜尋與計數，**不看追蹤數、讚數、情緒、喊完漲多少**；
付費上限一次性 10、每月 15 美元（使用者 2026-12-12，稽核編號 [1045]），到上限就停下等你（倒著找與順藤摸瓜記一次性，每週影子試用與從缺口找記每月）。五條路：**倒著找**、**從缺口找**（`gap_queries` 的字搜近 90 天，
命中另標「含可核的數字或連結」——只標不濾）、**順藤摸瓜**（一個帳號最近的貼文引用了誰、回覆了誰）、**影子試用**、**提名單**。
全部只寫私有區的 derived 檔（`library/private/source_scout/`），不是 authority、不進圖、不提高任何證據等級。
*Avoid:* 照讚數或追蹤數挑人、把搜到的貼文當證據、為了湊滿上限多搜

### 去向（Landing，找帳號）
判成「是」的貼文接下來去了哪裡（2026-12-13；使用者：「我在意的是flow 不漏」）。封閉字彙三選一、各帶依據：**登記成線索**（lead id）、**庫裡已有**（哪一筆）、
**不追**（一句理由）。只管從缺口找與順藤摸瓜——倒著找的「是」對的是已經在帳上的事件。還沒有去向的則數是待做清單的一格
（「找帳號的貼文還沒有去向」），研究的一輪清（2026-12-14）；排程那一輪在找帳號只做得了記去向——花錢的三條路與改判讀只在互動 session。
登記成線索只是排研究（pq1、來源 `directed:scout_gap`），不鑄 pq2 編號；要使用者 `go` 的是之後的入圖包與拆層提案。
*Avoid:* 把「判成是」當成終點、沒有理由的不追、為了讓計數歸零把還沒對過庫的記成庫裡已有

### 倒著找（Backfill from answers）
從**已經被一手證實的事**出發（已入圖的線索、判過觸及的等待；一件事＝一個來源 × 它對到的一層），搜一手發布日前 90 天到前 1 天誰先講了。
先計數（便宜）：0 就記一列「沒有人先講」——這本身是資料；大於 0 才讀最多 20 則。一手發布日讀不到、或入圖包裡的文件日期不一（哪一份是一手要人判）的事件跳過並分開計數。
*Avoid:* 把計數 0 讀成「那一層沒人討論」（查詢字可能太窄）、拿登記日冒充一手發布日

### 影子試用（Shadow trial）
候選帳號每週抓一次新貼文，**只進發現地圖的影子區，不進每日線索流**：不進 lead registry、不叫醒等待、不進 triage。看一段時間他在地圖上長什麼樣，
再由你在一季一次的帳號名單季檢決定收不收（轉正後也不回灌舊貼文）。與 9E「預篩／線索分流的影子」是不同的東西——那兩個是量機制，這個是試用人。
*Avoid:* 把影子帳號的貼文混進正式帳號那一區、影子試用期間就拿它的貼文開研究

### 提名單（Nominations）
倒著找與其他路的命中，**每一筆由人判讀**（是／部分／不是，追加不覆寫）之後才算數；沒判過的只印筆數。
「在 2 件以上不同事件早於一手」的帳號列前段、其餘只計數；段內照帳號字母序，**沒有分數、不排名**。
*Avoid:* 照命中件數排序、沒判讀就計數

### 一輪的終點、待做清單的格名（Round end / to-do cell names）
**一輪**＝一次 `/research-drain`（排程那一輪與你貼的是同一套）。一輪跑完，帳上剩下的只准是你的（待你決定、可開待你選、等你給文件）與有到期的等待；待做清單（短版 ⑤）每一格標歸誰（`engine_b.todo_ledger.OWNERS`）：**一輪**（必須做到終局）／**做深**（你開口才做：選檔做深、三條線卡改版）／**順手**（換版時跟著降，例「敘事還在用舊尺」）。沒清完的原因只有三種：收工時刻到／額度用完／出錯或整輪沒跑。收尾之後才流進來的叫「之後新進」，明早那一輪清，**不叫你**（AGENTS「研究的一輪有終點」，Phase 9E Step 9E.1）。
**結帳**＝一輪收尾那一刻當場算的待做清單：歸「一輪」還沒到終局的格（`round_left`）與原因；空的就是做完。互動那一輪由 `python -m engine_b.todo_ledger close-round` 記，排程那一輪由入口記——它在回覆裡自報一行「停下原因：…」，入口照它記原因（9E.3；沒寫才照執行狀態推）。**守門／進攻**（`skills/research-drain` ②）：守門＝帳上欠著的做到終局（判等待、線索、該重寫的敘事與讀圖——進結帳）；進攻＝開新的題（走圖的洞、你點名的、decompose 題、買方一手——題庫，不進結帳；開了題就登成線索，從此算守門那一格）。排程那一輪先守門後進攻，收工時刻到了就停在進攻那一側。
格名照白話寫，key 不改（2026-12-11 9E.1 第 5 點）：「待查線索」（原「待深挖 lead」——「深」只留給做深某一檔；短版 ② 的處置與 ① 的計數同改「待查」）、「新文件叫醒待判」（原「叫醒擋下待確認」，佇列段 `wake_screen_hold`）、「主動搜尋命中待判」（原「T2 命中待檢」）、「停放沒交代碰到的等待」（原「停放未處置對照」：停放理由沒寫到對照列出的在盯條件）、「thesis 該複查、還沒排給你」（原「thesis 該核查未進 pq2」）、「卡在等核准的工單」（原「工單收尾」）。「未 triage」「未檢」照留（AGENTS 必印字）。
2026-12-14 多一格「找帳號的貼文還沒有去向」（歸一輪；見「去向」）——守門那一側多一段，每一則對庫後三選一。
*Avoid:* 「只剩維護」「每週 2–3 次清」「進展格」——12-10 隨 9E.1 退役（下一步貼改由一輪的收尾紀錄導出）；`scripts/retired_mechanism_grep.py` J 組守著人讀的輸出

### 配對、程式歸位、影子（Pair / program settle / shadow）
**配對**＝一條等待 × 一份比得到它的文件；預篩、標旗、判定的單位（9E.4 起——之前每條等待只看叫醒它的那一則，同一刻比中的其他文件被吞掉，failure log #209）。
**程式歸位**＝預篩說無關的配對，由程式做和「判無關」同一件事（等待回去續等、留一筆紀錄寫明是照哪個標旗做的）。**觸及永遠不由程式判定。**
**影子**＝程式只記「它會怎麼做」、不真的做；同一件事照舊由研究 session 做，事後兩邊並排量。歸位的影子 2026-12-12 起 28 天（`config/event_watch.json` 的 `settle`；12-11 落地當天 daily 已跑完、沒有資料，起日照 R2 改到隔天）：
每一筆標旗多一格「會不會歸位」與原因，心跳段 3 一行「歸位影子第 N 天／28｜程式會歸位 X 對、其中已有獨立判定 x 對｜改判觸及 Y 對…」；期滿印「等你看」，放不放手是你在 9E.10 看數字決定。
判定佇列從 12-11 起**預設不印預篩結論**——判定要獨立才算數（`--show-prescreen` 才印，印過的那幾對記成「看過預篩」、量測不計）。
叫醒類（追源／讀圖）的判定一律記成看過：那個佇列只裝「還沒預篩」與「預篩說無關」，母體本身就透露結論——獨立量測只剩語意等待。
*Avoid:* 把「預篩說無關」讀成「已判無關」；影子期間為了判得快把提示印回來（那一筆就不是獨立量測）

### 線索分流的影子（Lead split shadow）
daily 每天替每則**待查線索**提議一次：`park`（直接停放——必附追源結論、停放理由、觸發條件、對每條碰到的在盯條件的處置、一段逐字引文）或 `chase`（值得追）；拿不準就 `chase`。
模型零工具、看不到圖——它碰到哪些條件、具名公司在不在名冊與圖、同網址已停放過的，都由程式先附在批次裡（9E.6，Sonnet）。
**影子期間程式只把提議記進影子帳**（`library/private/lead_split/`），不寫任何線索；線索照舊由研究那一輪做到終局，事後兩邊並排量。研究那一輪不讀影子帳（終局要獨立）。
2026-12-12 起 14 天（`config/daily_routine.json` 的 `lead_split`）；心跳段 3 一行「分流影子第 N 天／14｜有提議 P 則、已到終局 T 則｜該追卻判停放 Y 則〔…〕｜算數的樣本 Z／20」。
**過關線**＝提議停放、而終局是已入圖、已備包或你點名的線索＝0 則；**算數的樣本**＝這三類線索裡有提議的則數 ≥ 20。期滿而且樣本夠才到 9E.9 決定放不放手；你點名的線索放手之後也永遠不由程式停放。
*Avoid:* 把「提議 chase 而終局停放」算成錯（那是省不到的量）；把「有提議」讀成「已分流」
