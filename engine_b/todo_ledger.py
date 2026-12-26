"""待做清單（短版 ⑤「下一次研究要做的」）與**涵蓋登記表**——「把這些計數歸零就不漏球」的唯一 owner。

2026-10-22 使用者：「要確保以後的東西都不會被計數漏掉」「我只要把那些待做計數歸零，就不會漏球？這是我的宗旨」。
當天盤點（六個 registry 逐一窮舉）：舊 ⑤ 九格歸零時仍會漏的有——敘事該重寫（只在完整心跳）、缺分類（只以「daily
失敗 1 步」現形）、停放未處置對照、到期沒人處置、沒有等待指回的 active 假說（9 筆，到期會被安靜歸檔）、等使用者卻
沒鑄號也沒 watch 的停放 lead、敘事撤回後還在等的喚醒 watch、敘事騎已換版的讀圖。舊 ⑤ 還把「等你提供的文件」
（使用者的動作）算成研究待做、把敘事來源的 11 條同時算進「未檢」與「敘事該重寫」。

兩件事住這裡：

1. `LEDGER`＋`collect()`：⑤ 的每一格（順序固定）。**計數一律呼叫既有的唯一判定**（`queue_segments.observe` 的段、
   `leads.classification_gaps`、`impact.undisposed`、`event_watch.expiry_counters`…），不在這裡重數（L16）。
   每格附「工作量」（判定幾次、幾檔）與「最老幾天」——醒了幾條不等於要做幾次（10-22：未檢 45＝14 次判定）。
   讀不到的格是 None（「未讀到」不是 0，INV-3）。
2. `COVERAGE`：系統裡**每一種狀態**落在哪裡——⑤ 的哪一格、③ 待你決定、有到期的等事件、daily 機械段、終局、
   或研究題庫（走圖問句：機會不是承諾）。`tests/test_todo_ledger.py` 從各狀態字彙的 SSOT 列舉、逐一要求有登記；
   **以後新增一種狀態沒登記，測試就紅**——這是「以後也不會被計數漏掉」的機械保證（L14：會自己出現的計數器）。
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence

from engine_b.leads import DEEP_DIVE_SOURCE


@dataclass(frozen=True)
class LedgerRow:
    key: str              # 快照鍵（todo.*）
    label: str            # 短版印的字
    unit: str             # count 的單位
    command: str          # 歸零怎麼做
    owner: str = "round"  # 歸誰（封閉字彙 `OWNERS`；Phase 9E Step 9E.1）


#: ⑤ 的每一格，順序＝短版印的順序。**全部是研究 session 做得掉的**（使用者的動作住 ③／③b，不放這裡）。
LEDGER: tuple[LedgerRow, ...] = (
    LedgerRow("todo.pending_triage", "未 triage", "則",
              "daily ⑦ 自動清；超過上限、LLM 失敗、或無內文（daily 不送分類，failure log #105）由互動 session "
              "讀全文後 `python -m engine_b.cli triage`（無內文的列在 `engine_b.cli drain` 段 0）"),
    LedgerRow("todo.unclassified", "缺分類", "則",
              "依 skills/signal-triage 產分類 → `python scripts/backfill_lead_classification.py --from-json … --apply`"),
    # 人看得到的格名（Phase 9E Step 9E.1 第 5 點）：要懂內部機制才看得懂的換白話，key 不改；新舊對照住 CONCEPTS「待做清單的格名」。
    # 「深」只留給做深某一檔——這一格原名「待深挖 lead」（退役詞，`scripts/retired_mechanism_grep.py` J 組守著）
    LedgerRow("todo.leads", "待查線索", "則","`/research-drain`（`python -m engine_b.cli drain`）做到入圖包、停放或已入圖"),
    LedgerRow("todo.semantic", "未檢", "條", "`python -m engine_b.event_watch semantic-queue` → `judge`（一組判一次）"),
    LedgerRow("todo.wake_hold", "新文件叫醒待判", "條",
              "`python -m engine_b.event_watch wake-queue` → `wake-judge`（一份文件判一次；daily 預篩標觸及的自己放行）"),
    LedgerRow("todo.narrative", "敘事該重寫", "檔", "research-drain「敘事該重寫」段 → `python -m alpha brief <T> --add spec.json`"),
    LedgerRow("todo.reading", "讀圖該重讀", "份", "`python -m alpha structure-reading <node> --check` → 重讀，或判無關 `event_watch reactivate`"),
    LedgerRow("todo.layer_note", "層說明該重讀", "份", "`python -m alpha layer-note <node> --add`（換版）"),
    LedgerRow("todo.t2", "主動搜尋命中待判", "則", "`python -m engine_b.watch_poll queue` → judge"),
    LedgerRow("todo.hypothesis", "假設對照", "筆", "research-drain 段 0b：對照一手 → `engine_b.hypotheses verify` → `event_watch consume`"),
    LedgerRow("todo.disproof_touched", "反證觸及待處置", "條", "48 小時內：照該條的 action_48h 處置（重讀／重寫／thesis 複查）"),
    LedgerRow("todo.confirm_touched", "加碼條件觸及待處置", "條", "重寫該檔敘事（acknowledged_touched 逐條處置）"),
    LedgerRow("todo.expired", "到期沒人處置", "條", "依到期類型：重讀、重寫、thesis 複查，或 `todo sync` 鑄 watch_decision"),
    LedgerRow("todo.undisposed", "停放沒交代碰到的等待", "組", "`python -m engine_b.impact --lead <id>` → 補停放理由逐條處置"),
    LedgerRow("todo.broken_waits", "接不上的等待", "筆", "補 watch（有到期）或鑄 pq2；敘事已撤回的喚醒 watch 收掉"),
    LedgerRow("todo.registry_rescan", "名冊變動未重算", "則", "`python -m engine_b.cli registry-rescan`"),
    LedgerRow("todo.thesis_due", "thesis 該複查、還沒排給你", "條", "`python -m engine_b.todo sync`（鑄 thesis_lifecycle）"),
    LedgerRow("todo.gated", "卡在等核准的工單", "筆", "`python -m engine_b.todo gated`"),
    # 盲點修法第 20 條③（2026-11-03；使用者 11-02「隨機抽查 開subagent這件事 其實你就當成我是開綠燈吧」）
    LedgerRow("todo.admission_audit", "入圖包抽中待核", "包",
              "`python -m engine_b.admission_audit status` → 抽中的包交乾淨 context 唯讀 reviewer 從頭核"
              "（research-drain「入圖包抽查」）→ `python -m engine_b.admission_audit record <n> --found-by 抽查 …`"),
    # 盲點修法第 18＋16 條（2026-11-03；使用者同日問「那系統會叫我去深挖嗎？還是得靠我自主？」——研究 session 去深挖）：
    # 加碼條件的 watch 只會被**新**文件叫醒，答案若在已經存在的年報、法說裡不會自己醒——要有一格叫人去查
    LedgerRow("todo.addon_unchecked", "加碼條件還沒查", "檔",
              "research-drain 段 5「加碼條件還沒查」：深挖清單十項逐項查（引用｜不適用：理由｜加碼條件：c<n>）→ "
              "`python -m alpha brief <T> --add spec.json`（depth_check）"),
    # Phase 8 Step 8.3（plan 2026-11-26-001 §2.6；使用者 2026-11-26「先開發完一版」）：故事頁（敘事的長版）和系統對不上的三種——
    # 敘事換版了、頁上寫的等待沒登記、押的單位對不上。三種都是互動 session 自己清得掉的：圖上缺的那一層只要求登記成線索、
    # 不要求入圖（否則這一格恆亮，L14④）
    LedgerRow("todo.story_page", "故事頁該對版", "檔",
              "`python -m alpha story-page gaps` → 對版 `rebind`、小修 `add`、登記等待或線索"),
    # 2026-11-27 使用者「走2」（沒做深的檔「我看不懂」，不知道要不要做深）：可開與已持有、沒有故事頁的，故事先帶一段淺寫頁首
    # （只用帳上已有的敘事與證據；讀完再點名做深）。頁首是故事的一部分，敘事換版就跟著故事過期——這一格會自己再亮（L14）
    LedgerRow("todo.hero", "頁首還沒寫", "檔",
              "`python -m alpha stories --hero-gaps` → 逐檔 `python -m alpha stories <T>` 讀現行故事、敘事與引用 → 照 stock-story"
              "「淺寫頁首」段寫 `[{ticker, hero: {title, paragraphs}}]` → `python -m alpha stories --hero-only --check spec.json` → `--add`"),
    # 做深每週幾檔（2026-12-04 使用者「改，每週 2 檔好了 但有token的情況我也會主動」）——2 檔是提醒用的計數。
    # 2026-12-10 起做深不在一輪裡（AGENTS「使用者說『做深』而沒給代號時，由研究 session 代點」；Phase 9E Step 9E.3 搬到
    # research-drain ⑤ 末段）：使用者開口才開，一輪收尾只印「做深本週 x／2」。
    # 開了就算——做完沒有看那一則 lead 自己的終局（它在「待查線索」那一格）。歸 deep：開一檔不讓任何一檔離決定更近
    LedgerRow("todo.deep_dive", "做深本週還沒開", "檔",
              "使用者說「做深」才開（research-drain ⑤ 末段「做深那一邊」）：可開與已持有、還沒有故事頁的檔裡照「做深能回答什麼」挑（不照會不會漲）→ "
              "`python -m engine_b.cli register --source directed:deep_dive …` 登一則、triage 理由寫那一句 → 照 skills/detective 做深",
              owner="deep"),
    # Phase 9C Step 9C.2（使用者 2026-12-09 第 4 題）：三條線卡的財報期舊了（`alpha.providers.three_lines.stale_state`，9B 的判法）——
    # 只算可開與已持有。改版只在互動 session（`add_card` 拒收無人值守的寫入身分），排程 drain 清不掉這一格，照「做深本週還沒開」的前例
    LedgerRow("todo.three_lines_card", "三條線卡該改版", "張",
              "互動 session 改版：`python -m alpha three-lines list` 看哪幾張舊了 → 照新一期財報改假設檔 → "
              "`python -m alpha three-lines check spec.json` → `python -m alpha three-lines add spec.json --reason \"…\"`（排程 drain 不得寫卡）",
              owner="deep"),
    # Phase 9C 修訂 A9（2026-12-09 舊尺全拆；使用者「不要只改一個個股喔 要改就改整個架構」）：現行敘事還帶退役記號（舊尺的
    # placeholder、「自家三年」、「非邊緣」）的份數。**被動格**（`PASSIVE_KEYS`）：不推 /research-drain、不給最老天數——
    # 不專程清，敘事因別的原因換版時寫入端拒收記號、照新題目寫，這一格跟著降
    LedgerRow("todo.retired_ruler", "敘事還在用舊尺", "份",
              "不專程清：敘事因別的原因換版時，已定價照三條線卡的 ② 寫（寫入端拒收舊尺記號）——"
              "`python -m alpha brief <T> --add spec.json`", owner="passive"),
    # 2026-11-30 起會死嗎第四盞；Phase 9A Step 9A.4（2026-12-06）收窄母體為**已持有＋已做深故事頁**必查，不再對未做深的可開檔空轉催讀
    LedgerRow("todo.going_concern", "會計師意見還沒讀", "檔",
              "research-drain「會計師意見」段（母體：已持有＋已做深故事頁）：讀最新一份年度查核報告、看有沒有繼續經營重大不確定性段 → "
              "`engine_c.pending_observations.propose`（Python 呼叫，JSON 不經 PowerShell 傳參）→ `python -m engine_b.todo sync` "
              "鑄號 → 使用者 go → `python -m engine_b.todo complete-observation <n>`"),
    # Phase 9D（2026-12-14 使用者「go A」；前一晚：「我在意的是flow 不漏」「還是包在 research drain? 統一入口?」）：找帳號從缺口找與
    # 順藤摸瓜判成「是」的貼文，每一則要有去向（`engine_b.source_scout.unlanded`）。歸 round——排程的與互動的都清；
    # 排程那一輪在找帳號只做得了讀候選、記去向（付費的三條路與改判讀在無人值守的身分下機械拒絕，L15 放行與收緊同時發生）
    LedgerRow("todo.scout_landing", "找帳號的貼文還沒有去向", "則",
              "research-drain「找帳號的貼文」段：`python -m engine_b.source_scout nominate --unlanded` → 每一則拿它指的事對線索庫 → "
              "`nominate --land <id> lead <lead id>`（庫裡沒有：先照 `directed:scout_gap` 登記成線索）｜`have <哪一筆>`｜`skip <一句理由>`"
              "——不跑任何會花錢的子命令"),
)
#: 每週要開的做深檔數（使用者 2026-12-04）；本週＝排程時區的週一起。使用者點名的也登同一種來源、一起算——額度是 token，不是誰點的
DEEP_DIVES_PER_WEEK = 2
LEDGER_KEYS: tuple[str, ...] = tuple(r.key for r in LEDGER)
LEDGER_BY_KEY: Mapping[str, LedgerRow] = {r.key: r for r in LEDGER}

#: 每一格歸誰（封閉字彙，L16：分類跟著格走、不另維護名單；Phase 9E Step 9E.1，修訂 A14／A15「研究的一輪有終點」）。
#: 「你的」不是待做清單的格——它住短版 ③（待你決定、可開待你選、等你給文件）。
OWNERS: Mapping[str, str] = {
    "round": "一輪必須做到終局（排程的與你貼的 /research-drain 是同一套）",
    "deep": "做深那一邊（你開口才做：選檔做深、卡改版）",
    "passive": "順手的（不專程清，換版時跟著降）",
}
#: 一輪沒清完的原因（封閉字彙）。**沒有「這一輪的身分不能做」**：歸 round 的格兩種輪都做得了——
#: 真的做不了的是分類分錯（該歸 deep）或權限缺口，停下回報，不加第四個值。
#: early（2026-12-15）：自報 time 卻早於收工時刻——自己預測「下一項做不完」就停（skill 不准；H13 12-11、12-15 各一次）。
#: 照實印，不再和「收工時刻到」同形（L13）。
# research-drain ④ 也會因本輪重複推導而記 quota。單憑這格不能判定訂閱餘額。
STOP_REASONS: Mapping[str, str] = {"time": "收工時刻到", "early": "收工時刻前就自己停了",
                                   "quota": "用量限制或研究品質下降，收尾紀錄未區分",
                                   "error": "出錯或整輪沒跑"}
ROUND_KEYS: tuple[str, ...] = tuple(r.key for r in LEDGER if r.owner == "round")
DEEP_KEYS: tuple[str, ...] = tuple(r.key for r in LEDGER if r.owner == "deep")

# ---------------------------------------------------------------------------
# 涵蓋登記表：每一種狀態落在哪裡
# ---------------------------------------------------------------------------

#: 目的地（封閉）：⑤ 的格（`todo.*`）或下面幾種「不是研究待做」。
DESTINATIONS: Mapping[str, str] = {
    "decision": "③ 待你決定（pq2 編號、可開待你選）／③b 等你提供的文件（球在使用者）",
    "wait": "有到期的等事件（醒來或到期才回到某一格；『無到期的等待』與『接不上的等待』兩格守著）",
    "mechanical": "daily 機械段自己清（清不掉時由對應的格或 daily 健康度現形）",
    "terminal": "終局（不是待做）",
    "question_bank": "研究題庫（走圖問句：機會不是承諾；research-drain 段 4 每次掃，不歸零）",
    "phase_plan": "Phase plan／ROADMAP（開發與 Phase 步驟；/phase-run 與 7.5 檢查點消費，『下一步貼』在研究計數全 0 時推它）",
    "retired_admin": "已停辦重複行政填空／舊門檻（Phase 9A Step 9A.4；新做深數字紀律由 Phase 9B 承接）",
}

COVERAGE: Mapping[str, str] = {
    # --- lead 狀態（engine_b.leads.ALL_STATUSES）
    "lead:pending": "todo.pending_triage",
    "lead:triaged_go": "todo.leads",
    "lead:researching": "todo.leads",
    "lead:action_prepared": "decision",          # 等 ra_admission 的 go
    "lead:parked": "wait",                       # 追源 watch 有到期；接不上的進 todo.broken_waits
    "lead:triaged_no_go": "terminal",
    "lead:applied": "terminal",
    # --- 佇列段（engine_b.queue_segments.SEGMENTS）
    "segment:pending_triage": "todo.pending_triage",
    "segment:fired_lead_requeue": "mechanical",  # daily ⑨ consume-fired
    "segment:fired_pq2_wake": "mechanical",      # daily ⑩ todo sync 翻回 ③
    "segment:semantic_pending_check": "todo.semantic",
    "segment:wake_screen_hold": "todo.wake_hold",      # #96：追源／讀圖叫醒擋下待確認
    "segment:fired_reading_reread": "todo.reading",
    "segment:narrative_rewrite": "todo.narrative",
    "segment:fired_hypothesis_check": "todo.hypothesis",
    "segment:approved_work_orders": "todo.leads",
    "segment:triaged_go_leads": "todo.leads",
    "segment:forward_view_backlog": "retired_admin",   # Phase 9A.4：隨 100 億市值邊緣硬門檻停辦 todo.edge_no_narrative
    "segment:graph_holes": "question_bank",
    "segment:poll_hits_pending": "todo.t2",
    "segment:gated_gate_resolved": "todo.gated",
    "segment:gated_no_pointer": "todo.gated",
    # --- watch 狀態（engine_b.queue_segments.WATCH_STATUSES）
    "watch:active": "wait",
    "watch:fired": "todo.semantic",              # 依段分到 semantic／narrative／reading／hypothesis（上面那幾段）
    "watch:consumed": "terminal",
    "watch:expired": "todo.expired",             # 有 expiry_resolution 的是終局；沒有的進這一格
    # --- 到期類型（engine_b.event_watch.expiry_class）
    "expiry:decision": "decision",               # todo sync 鑄 watch_decision
    "expiry:thesis_review": "decision",          # thesis_lifecycle pq2
    "expiry:reread": "todo.reading",
    "expiry:rewrite": "todo.narrative",
    "expiry:trace": "terminal",                  # 追源到期轉 watch_expired 終局（計數現形）
    "expiry:pq2": "decision",                    # 指向的編號翻回 ③
    "expiry:reading": "todo.reading",            # 讀圖重讀等待到期：那份讀圖該重讀
    # --- pq2 派工狀態（engine_b.queue_segments.DISPATCH_STATUSES；None／"" ＝沒派工的一般項目）
    "dispatch:none": "decision",
    "dispatch:queued": "todo.leads",
    "dispatch:researching": "todo.leads",
    "dispatch:awaiting_approval": "decision",
    "dispatch:completed": "terminal",
    "dispatch:parked": "terminal",
    # --- 假說（engine_b.hypotheses.HYPOTHESIS_STATUSES）
    "hypothesis:active": "wait",                 # 必須有 watch 指回；沒有的進 todo.broken_waits
    "hypothesis:verified": "terminal",
    "hypothesis:refuted": "terminal",
    "hypothesis:expired": "terminal",            # 到期前一週 watch 先醒（2026-10-22 起逐筆登記）
    "hypothesis:archived": "terminal",
    # --- thesis（crons.heartbeat.THESIS_STATUSES）
    "thesis:active": "wait",                     # next_check／催化劑到 → todo sync 鑄 thesis_lifecycle（③）
    "thesis:watch": "wait",
    "thesis:review_required": "decision",
    "thesis:realized": "decision",
    "thesis:revised": "decision",                # 改寫 memo 掛 pq2（例：COHR [836]）；is_due 沒鑄的進 todo.thesis_due
    "thesis:retired": "terminal",
    # --- 候選板（alpha.candidates 的組）
    # 可開：每天重驗起始門（失效進 todo.narrative）；要不要進是使用者的 → 短版 ③「可開待你選」（這一版敘事還沒選過的）；
    # 加碼條件還沒查進 todo.addon_unchecked（2026-11-03 第 18＋16 條：等回落與只差已定價併回可開，那兩個登記一起拿掉）
    "candidate:open": "decision",
    "candidate:missing": "wait",                 # wake_brief watch 有到期
    "candidate:pass": "terminal",
    "candidate:held": "terminal",
    # 需求錨大買家／超大型權值卻有敘事：撤回（2026-12-06 Phase 9A 起只進大買家健康度觀測、不進 Alpha 做深；100 億市值門檻停用）
    "candidate:not_multiple": "todo.narrative",
    "candidate:edge_unmeasurable": "wait",       # 宣告可開、邊緣判定少一個輸入：不放行、等量得到（2026-10-30 起缺 X／不要照敘事分組）
    "candidate:legacy": "todo.narrative",
    "candidate:precondition_failed": "todo.narrative",
    # 起始門沒過、敘事說不要（Phase 9C 修訂 A10）：不是待做——門沒過本來就不押，畫面印「不可開：卡在 X」；門每天重驗，
    # 過了就回到「不要」（舊紀錄沒指依據的另算 counts.pass_no_basis，換版時補）
    "candidate:gate_blocked": "terminal",
    "candidate:no_narrative": "retired_admin",           # Phase 9A.4：隨 100 億市值邊緣硬門檻停辦 todo.edge_no_narrative
    # --- 讀圖狀態（alpha.structure_reading.staleness.READING_STATUSES）
    "reading:current": "terminal",
    "reading:stale_low": "terminal",             # 只有證據等級變：記錄、不優先
    "reading:stale": "todo.reading",
    "reading:expired": "todo.reading",
    # --- 個股頁故事（alpha.providers.stories.STORY_GAP_KINDS）：Phase 9A.4 停辦 9 格短故事重複維護
    "story:never": "retired_admin",
    "story:stale": "retired_admin",
    # --- 故事頁和系統對不上（alpha.providers.story_pages.STORY_PAGE_GAP_KINDS；Phase 8 Step 8.3）
    "story_page:stale": "todo.story_page",              # 敘事換版：對過新舊兩版，沒變就 rebind、變了才小修 add
    "story_page:unregistered_wait": "todo.story_page",  # 頁上寫了要等的事、等待 registry 還沒登記
    "story_page:ride_mismatch": "todo.story_page",      # 押的節點不在現行敘事裡，或圖上缺的那一層還沒登記成線索
    # --- 淺寫頁首（alpha.providers.stories.HERO_STATES；可開與已持有才算欠，2026-11-27）
    "hero:written": "terminal",
    "hero:not_written": "todo.hero",
    "hero:has_page": "terminal",                 # 有故事頁：頁首在故事頁裡
    "hero:no_story": "retired_admin",            # Phase 9A.4：停辦 9 格短故事維護；未做深檔改由淺寫頁首＋9B 快篩承接
    # --- 敘事逐句核對（alpha.providers.fact_checks.FACT_CHECK_GAP_KINDS）：Phase 9A.4 停辦舊猜行核對（新做深交 9B 紅隊核數）
    "fact_check:brief": "retired_admin",
    "fact_check:story": "retired_admin",
    # --- 事實句錨點（alpha.providers.fact_anchors.ANCHOR_SCOPE）：Phase 9A.4 停辦舊 338 句回填
    "fact_anchor:held": "retired_admin",
    "fact_anchor:open": "retired_admin",
    # --- 賭注句（alpha.bet_line.BET_LINE_STATES）：Phase 9A.4 停辦獨立 4 格賭注句重複維護（做深住 9B 三條線卡＋故事頁）
    "bet_line:written": "terminal",
    "bet_line:not_written": "retired_admin",
    "bet_line:stale": "retired_admin",
    "bet_line:no_narrative": "retired_admin",
    # --- 賭注句的翻倍條件（alpha.narrative.story.DOUBLING_KINDS）
    "doubling:number": "terminal",
    "doubling:unmeasurable": "terminal",
    "doubling:vague": "retired_admin",
    # --- 其他來源
    "impact:undisposed": "todo.undisposed",
    "lead:classification_gap": "todo.unclassified",
    "lead:parked_without_expiry": "todo.broken_waits",
    "lead:requires_user_without_pq2": "todo.broken_waits",
    "watch:orphan_wake_brief": "todo.broken_waits",
    "hypothesis:active_without_watch": "todo.broken_waits",
    "brief:rides_superseded_reading": "todo.narrative",   # 候選板清單 kind=rides（候選板是唯一 owner，2026-10-29）
    "brief:new_edges_unread": "todo.narrative",           # 候選板清單 kind=new_edges：正文寫完後圖上有新邊、敘事沒讀過
    "brief:reading_kind_changed": "todo.narrative",       # 候選板清單 kind=reading_kind：正文寫時騎的讀圖判讀與現行不同（2026-11-03）
    "brief:supply_count_changed": "todo.narrative",       # 候選板清單 kind=supply_count：供給側家數與正文寫時不同（2026-11-03）
    "brief:checkpoint_passed": "todo.narrative",          # 候選板清單 kind=checkpoint：何時格寫的裁決點已過（2026-11-10）
    "brief:cohort_changed": "retired_admin",              # Phase 9A.4：隨舊三年百分位＋主題組重寫停辦
    "brief:link_break": "todo.narrative",
    # 可開／已持有的深挖清單還有沒查的項目（`alpha.candidates.addon_unchecked_rows`；2026-11-03 第 18＋16 條）
    "depth_check:unchecked": "todo.addon_unchecked",
    # 對帳日曆（Phase 9A.4：隨獨立賭注句停辦）
    "check_day:none": "retired_admin",
    # --- 會死嗎第四盞（alpha.candidates.GOING_CONCERN_STATES；Phase 9A.4 收窄為已持有＋已做深故事頁）
    "going_concern:read": "terminal",             # 紅綠都算讀過：紅由起始門處理（可開失效進 todo.narrative）
    "going_concern:unread": "todo.going_concern",
    "going_concern:conflict": "todo.going_concern",   # 同一天多筆判讀：提取代關係（engine_c.observation_relations）
    "going_concern:unknown": "mechanical",        # 三題整份取不到＝取數問題（物化重試、首屏印未讀到），不是還沒讀查核報告——⑤ 那一格另印
    # --- 主題等權組（alpha.providers.theme_cohorts.COHORT_STATES）：Phase 9A.4 停辦 todo.no_cohort
    "cohort:member": "terminal",
    "cohort:excluded": "terminal",
    "cohort:none": "retired_admin",
    # --- 做深每週幾檔（2026-12-04 使用者「改，每週 2 檔好了 但有token的情況我也會主動」）
    "deep_dive:week_short": "todo.deep_dive",     # 本週（週一起）開的做深不到 DEEP_DIVES_PER_WEEK
    "deep_dive:opened": "todo.leads",             # 開了的做深是一則 triaged_go lead：做到故事頁，照蒐證等級停放（trace_status）
    # --- 三條線卡的過期判定（alpha.providers.three_lines.STALE_STATES；Phase 9C Step 9C.2）：只算可開與已持有
    "three_lines_card:fresh": "terminal",
    "three_lines_card:newer_filing": "todo.three_lines_card",   # Engine C 已經有更新一期的財報數字
    "three_lines_card:period_age": "todo.three_lines_card",     # 資產負債表日離今天超過那種期間該有新一期的天數
    # --- 敘事帶退役記號（alpha.narrative.contracts.RETIRED_RULE_MARKS；Phase 9C 修訂 A9）：被動格，換版時跟著降
    "brief:retired_marks": "todo.retired_ruler",
    "registry:stale_lead_entities": "todo.registry_rescan",
    "thesis:due_not_minted": "todo.thesis_due",
    "disproof:touched": "todo.disproof_touched",
    "confirm:touched": "todo.confirm_touched",
    "layer_note:reread": "todo.layer_note",
    "pq2:source_trace_review": "decision",
    "pq2:awaiting_external": "wait",
    "daily:step_failed": "mechanical",           # 短版 ④ 健康度；持續性的（例：缺分類）另有自己的格
    "plan:open_step": "phase_plan",
    "roadmap:pending_user": "phase_plan",
    "failure_log:open": "phase_plan",
    # --- 入圖包抽查（engine_b.admission_audit.AUDIT_STATES；盲點修法第 20 條）
    "admission_audit:not_sampled": "terminal",
    "admission_audit:sampled_unreviewed": "todo.admission_audit",
    "admission_audit:reviewed": "terminal",
    "admission_audit:dropped": "terminal",       # 抽中但使用者已 drop：gate 已經說不，不必再核
    # --- 找帳號判成「是」的去向（engine_b.source_scout.LANDING_STATES；Phase 9D，2026-12-14）
    "scout_landing:unlanded": "todo.scout_landing",
    "scout_landing:lead": "terminal",            # 去向記完；登記的那一則線索自己走 lead:* 那幾列（待查線索 → 終局）
    "scout_landing:have": "terminal",
    "scout_landing:skip": "terminal",            # 帶一句理由（沒有理由的寫入端拒收）
}


def destination_label(dest: str) -> str:
    if dest in LEDGER_BY_KEY:
        return f"⑤ {LEDGER_BY_KEY[dest].label}"
    return DESTINATIONS[dest]


# ---------------------------------------------------------------------------
# 收集
# ---------------------------------------------------------------------------

@dataclass
class LedgerCount:
    key: str
    label: str
    count: int | None                 # None＝未讀到
    work: str | None = None           # 例：「14 次判定」「6 檔」
    oldest_days: int | None = None
    note: str | None = None
    reason: str | None = None         # 未讀到的理由
    # ⚠ 2026-12-10（Phase 9E Step 9E.1）：`progress`（進展格）退役——下一步貼改由「一輪的收尾紀錄」導出，不再問哪幾格算進展

    def as_dict(self) -> dict[str, Any]:
        return {"key": self.key, "label": self.label, "count": self.count, "work": self.work,
                "oldest_days": self.oldest_days, "note": self.note, "reason": self.reason}


def _days_since(stamp: Any, today: date) -> int | None:
    try:
        moment = datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return max(0, (today - moment.astimezone().date()).days)


def _oldest(stamps: Iterable[Any], today: date) -> int | None:
    days = [d for d in (_days_since(s, today) for s in stamps) if d is not None]
    return max(days) if days else None


def _woken_at(watch: Mapping[str, Any]) -> Any:
    return (watch.get("woken_by") or {}).get("at") or watch.get("fired_at")


def active_hypotheses_without_watch(hypotheses: Iterable[Mapping[str, Any]],
                                    watches: Iterable[Mapping[str, Any]]) -> list[str]:
    """active 假說裡，沒有任何 active／fired watch 用 hypothesis_ref 指回的（到期會被安靜歸檔——INV-2 黑洞）。"""
    watched = {str(w.get("hypothesis_ref")) for w in watches
               if w.get("hypothesis_ref") and w.get("status") in ("active", "fired")}
    return sorted(str(h.get("hypothesis_id")) for h in hypotheses
                  if h.get("status") == "active" and str(h.get("hypothesis_id")) not in watched)


def requires_user_without_pq2(leads: Mapping[str, Mapping[str, Any]],
                              watches: Iterable[Mapping[str, Any]],
                              todo_items: Iterable[Mapping[str, Any]] = ()) -> list[str]:
    """停放、寫著等使用者（trace_requires_user），卻沒有 pq2_ref、也沒有 active 追源 watch 的 lead——完全隱形
    （`parked_without_expiry` 豁免了它：以為 pq2 那端有生命週期，其實那端沒有項目；2026-10-22 盤點 2 則）。
    對稱面同 `leads.parked_without_expiry`：待辦池有**未結案**項目以 `ref_id` 指回這筆 lead 也算有 pq2——「向你要文件」型的
    `source_trace_review` 是收集器從 lead 推出來的，lead 這端永遠不會回寫 `pq2_ref`；只看 lead 這端，每一筆開了口的都被算成
    接不上（2026-10-31 實測 3 則全是這一型：[897]–[899] 都開著）。"""
    watched = {str(w.get("wake_lead")) for w in watches if w.get("wake_lead") and w.get("status") in ("active", "fired")}
    asked = {str(i.get("ref_id")) for i in todo_items if i.get("ref_id") and not i.get("resolved_at")}
    out = []
    for lead_id, lead in leads.items():
        refs = lead.get("refs") or {}
        if (lead.get("status") != "parked" or lead_id in watched or lead_id in asked
                or str(refs.get("pq2_ref") or "").strip()):
            continue
        if str(refs.get("trace_requires_user") or "").lower() in {"1", "true", "yes"}:
            out.append(str(lead_id))
    return sorted(out)


def orphan_wake_briefs(watches: Iterable[Mapping[str, Any]], briefs: Iterable[Any]) -> list[str]:
    """還在等的 wake_brief watch，但那家公司的現行敘事**不在等**（撤回、改判不要／可開／已持有）——醒了會替一份
    不在等的敘事產生重寫工作（failure log #34；10-22 KLIC／MXL／HPS-A.TO／FORM 四筆）。
    ⚠ 只看狀態、不看 watch_id：一份缺 X／等回落的敘事可以有好幾筆喚醒（AXTI 的 ew_0148 與財報後的 ew_1433）。
    「在等」照 `engine_b.narrative_watches.WAITING_STATES`（寫入時收喚醒 watch 的同一份，L16）——舊的等回落讀成可開，
    但當時建的喚醒照舊等到期、醒了叫重寫，不算接不上。"""
    from engine_b.narrative_watches import WAITING_STATES

    waiting = {str(getattr(b, "company_id", "")) for b in briefs
               if getattr(getattr(b, "candidate_state", None), "state", None) in WAITING_STATES}
    return sorted(str(w.get("watch_id")) for w in watches
                  if w.get("wake_brief") and w.get("status") == "active" and str(w.get("wake_brief")) not in waiting)


#: 候選板清單裡「敘事落後」的幾種（`alpha.providers.candidates.board_rewrite`）→ ⑤ 工作描述的字。
#: 候選板是唯一 owner（ROADMAP「敘事 stale 計數器」同源，2026-10-29）：⑤ 只讀它的清單，不自己再算一份。
#: `reading_kind`／`supply_count`（2026-11-03，ROADMAP「敘事 stale 計數器」②④）：正文寫的時候騎的讀圖與這一格現行的
#: 讀圖相比，判讀變了／供給側家數變了——換騎不夠，正文要改。
#: 已回落（#116）、重開達成／沒寫重開（#124）2026-11-03 隨等回落併回可開退役：價格動了不再叫研究重寫。
#: `checkpoint`（2026-11-10，failure log #150）：何時格寫的裁決點已過——寫的日子過了、點名的定期報告交了、佔位字指的那件事過了。
#: `cohort`（組變了）已於 Phase 9A Step 9A.4（2026-12-06）停辦，不再觸發敘事重寫。
BEHIND_KINDS: Mapping[str, str] = {"rides": "騎舊讀圖", "reading_kind": "判讀變了", "supply_count": "家數變了",
                                   "new_edges": "新邊沒讀", "checkpoint": "裁決點過了"}


def _narrative_companies(watches: Sequence[Mapping[str, Any]], briefs: Sequence[Any]) -> dict[str, list[str]]:
    """narrative_rewrite 段的 watch → 公司（brief: 來源查現行敘事的 brief_id；wake_brief 直接是 co:*）。"""
    from engine_b.queue_segments import classify_watch

    by_brief = {str(getattr(b, "brief_id", "")): str(getattr(b, "company_id", "") or getattr(b, "ticker", ""))
                for b in briefs}
    out: dict[str, list[str]] = {}
    for w in watches:
        if classify_watch(w) != "narrative_rewrite":
            continue
        if w.get("wake_brief"):
            who = str(w["wake_brief"])
        else:
            ref = str(w.get("source_ref") or "")
            who = by_brief.get(ref.removeprefix("brief:").split("#")[0], ref.split("#")[0])
        out.setdefault(who, []).append(str(w.get("watch_id")))
    return out


def collect(*, today: date, leads_store: Mapping[str, Any], watches: Sequence[Mapping[str, Any]],
            todo_items: Sequence[Mapping[str, Any]], hypotheses: Sequence[Mapping[str, Any]],
            briefs: Sequence[Any] | None,
            reading_needs_reread: int | None, layer_note_reread: int | None,
            candidates: Mapping[str, Any] | None, thesis_due: Sequence[str] | None,
            loaders: Mapping[str, Callable[[], Any]] | None = None) -> list[LedgerCount]:
    """⑤ 每一格的計數。注入的值是呼叫端讀過的 authority（心跳讀 artifact 與 ledger）；None＝那個 authority 沒讀到。
    `loaders`：要另外讀檔才算得出的格（停放沒交代碰到的等待、名冊重算、缺分類、故事頁該對版、頁首還沒寫與會計師意見母體
    〔`current_stories`、`story_page_companies`〕、入圖包抽查帳、待核會計師意見、三條線卡的清單〔`three_line_cards`〕、
    找帳號還沒有去向的候選〔`scout_unlanded`〕）——測試可換掉。"""
    from engine_b import event_watch as ew
    from engine_b import queue_segments as qs

    leads = leads_store.get("leads") or {}
    loaders = dict(loaders or {})
    rows: dict[str, LedgerCount] = {r.key: LedgerCount(r.key, r.label, None) for r in LEDGER}

    def put(key: str, count: int | None, **extra: Any) -> None:
        row = rows[key]
        row.count = count
        for name, value in extra.items():
            setattr(row, name, value)

    def guarded(key: str, fn: Callable[[], None]) -> None:
        try:
            fn()
        except Exception as exc:  # noqa: BLE001 — 一格讀不到不帶走其他格（INV-3：未讀到 ≠ 0）
            rows[key].count, rows[key].reason = None, f"{type(exc).__name__}: {str(exc)[:60]}"

    breaks = []
    if briefs is not None:
        try:
            from engine_b.narrative_watches import link_breaks

            breaks = link_breaks(briefs, watches=watches)
        except Exception:  # noqa: BLE001
            breaks = []
    observation = qs.observe(leads=leads, watches=watches, todo_items=todo_items,
                             forward_view_backlog=None, graph_holes=None, narrative_link_breaks=breaks)
    seg = {s["key"]: s["count"] for s in observation["segments"]}

    gaps_holder: dict[str, set[str]] = {"ids": set()}

    def unclassified() -> None:
        from engine_b.leads import classification_gaps

        gaps = (loaders.get("classification_gaps") or (lambda: classification_gaps(dict(leads_store))))()
        gaps_holder["ids"] = {str(g.get("lead_id")) for g in gaps}
        put("todo.unclassified", len(gaps_holder["ids"]))

    guarded("todo.unclassified", unclassified)

    def pending() -> None:
        from engine_b.lead_text import held_pending

        stamps = [lead.get("first_seen") for lead in leads.values() if lead.get("status") == "pending"]
        # 分類器看不到任何內文的 daily 不送分類（failure log #105）——這幾則不會被 ⑦ 清掉，要點名
        held = held_pending(leads)
        put("todo.pending_triage", seg.get("pending_triage"), oldest_days=_oldest(stamps, today),
            note=f"其中無內文 {len(held)} 則要互動 session 讀全文後 triage" if held else None)

    guarded("todo.pending_triage", pending)

    def lead_work() -> None:
        from engine_b.leads import last_entered_pq1_at

        active = {lid: lead for lid, lead in leads.items() if lead.get("status") in ("triaged_go", "researching")}
        withheld = gaps_holder["ids"] & set(active)
        orders = seg.get("approved_work_orders") or 0
        count = len(active) - len(withheld) + orders
        stamps = [last_entered_pq1_at({**lead, "lead_id": lid}) for lid, lead in active.items() if lid not in withheld]
        bits = []
        if orders:
            bits.append(f"含已 go 的工單 {orders}")
        if withheld:
            bits.append(f"另 {len(withheld)} 則缺分類先補（drain 會扣著）")
        put("todo.leads", count, oldest_days=_oldest(stamps, today), note="；".join(bits) or None)

    guarded("todo.leads", lead_work)

    def semantic() -> None:
        pending_watches = [w for w in watches if qs.classify_watch(w) == "semantic_pending_check"]
        groups = ew.semantic_queue_groups(pending_watches, leads_store)
        put("todo.semantic", len(pending_watches), work=f"{len(groups)} 次判定" if pending_watches else None,
            oldest_days=_oldest((_woken_at(w) for w in pending_watches), today))

    guarded("todo.semantic", semantic)

    def wake_hold() -> None:
        held = [w for w in watches if qs.classify_watch(w) == "wake_screen_hold"]
        documents = {str((w.get("woken_by") or {}).get("lead_id")) for w in held}
        # 不拆「預篩標無關／還沒預篩」（2026-12-11 R2 B1）：⑤ 進短版與 drain 的讀法，判叫醒之前就印出預篩結論的分布
        bits = [f"{len(documents)} 份文件"] if held else []
        put("todo.wake_hold", len(held), work="；".join(bits) or None,
            oldest_days=_oldest((_woken_at(w) for w in held), today))

    guarded("todo.wake_hold", wake_hold)

    def narrative() -> None:
        companies = _narrative_companies(watches, briefs or ())
        for row in breaks:
            who = str(row.get("company_id") or row.get("ticker") or row.get("brief_id") or "?")
            companies.setdefault(who, []).append("連結斷")
        # 騎舊讀圖、新邊沒讀：讀候選板的清單（唯一 owner），點名是哪幾檔——drain 照名字去改（INV-4：指得出 consumer）
        behind: dict[str, set[str]] = {kind: set() for kind in BEHIND_KINDS}
        for item in (candidates or {}).get("narrative_rewrite") or ():
            kind = str(item.get("kind"))
            if kind in BEHIND_KINDS:
                companies.setdefault(str(item.get("company_id") or item.get("ticker")), []).append(BEHIND_KINDS[kind])
                behind[kind].add(str(item.get("ticker")))
        counts = (candidates or {}).get("counts") or {}
        board = [f"{k} {counts.get(k)}" for k in ("precondition_failed", "legacy", "not_multiple") if counts.get(k)]
        extra = sum(int(counts.get(k) or 0) for k in ("precondition_failed", "legacy", "not_multiple"))
        watch_n = sum(1 for ids in companies.values() for i in ids if i.startswith("ew_"))
        stamps = [_woken_at(w) for w in watches if qs.classify_watch(w) == "narrative_rewrite"]
        bits = [f"watch 醒 {watch_n} 條"] if watch_n else []
        bits += [f"{BEHIND_KINDS[k]} {len(names)}（{'、'.join(sorted(names))}）" for k, names in behind.items() if names]
        if breaks:
            bits.append(f"連結斷 {len(breaks)}")
        bits += [{"precondition_failed": "不可開・敘事說可開", "legacy": "舊版", "not_multiple": "大買家仍有敘事"}[b.split()[0]]
                 + " " + b.split()[1] for b in board]
        # 沒讀到不是 0（INV-3）：候選板讀不到，後幾種都沒算進來；圖讀不到，新邊沒讀沒算；讀圖紀錄讀不到（或舊板沒有這一格），
        # 判讀／家數變了沒算
        if candidates is None:
            note = "候選板未讀到——騎舊讀圖、判讀／家數變了、新邊沒讀、裁決點過了、前提失效沒算進來"
        else:
            notes = []
            if (candidates.get("new_edges_check") or {}).get("status") != "ok":
                notes.append("新邊沒讀這次沒算（候選板沒讀到圖）")
            check = candidates.get("reading_change_check") or {}
            if check.get("status") != "ok":
                notes.append("判讀／家數變了這次沒算（候選板沒讀到讀圖紀錄，或是舊板）")
            elif check.get("unchecked"):
                notes.append(f"判讀／家數變了有 {check['unchecked']} 格沒比成（正文寫時騎的讀圖紀錄找不到）")
            # 何時格的裁決點（2026-11-10）：日期那一半永遠核；申報（lead 池）或佔位字（名冊）讀不到、或是舊板，那一半沒核
            cp = candidates.get("checkpoint_check") or {}
            unread = [w for k, w in (("filings", "申報"), ("calendar", "佔位字")) if cp.get(k) != "ok"]
            if unread:
                notes.append(f"裁決點過了只核了日期——{'、'.join(unread)}那一半這次沒核（{cp.get('reason') or '舊板沒有這一格'}）")
            note = "；".join(notes) or None
        put("todo.narrative", len(companies) + extra, work="；".join(bits) or None,
            oldest_days=_oldest(stamps, today), note=note)

    guarded("todo.narrative", narrative)
    put("todo.reading", reading_needs_reread)
    put("todo.layer_note", layer_note_reread)

    def t2() -> None:
        status = ew.t2_status({"watches": list(watches)}, today=today)
        put("todo.t2", status["hits_pending"], work=f"{seg.get('poll_hits_pending')} 條等待" if status["hits_pending"] else None)

    guarded("todo.t2", t2)

    def hypothesis() -> None:
        fired = [w for w in watches if qs.classify_watch(w) == "fired_hypothesis_check"]
        put("todo.hypothesis", len(fired), oldest_days=_oldest((_woken_at(w) for w in fired), today))

    guarded("todo.hypothesis", hypothesis)

    def touched() -> None:
        from engine_b import disproof

        c = disproof.disproof_counts(list(watches), readings=disproof.current_readings(),
                                     coverage=None, layer_notes=disproof.current_layer_notes())
        value = None if c.get("lifecycle_unreadable") else c["touched_pending"]
        put("todo.disproof_touched", value)
        k = disproof.confirm_counts(list(watches))
        put("todo.confirm_touched", k["touched_pending"])

    guarded("todo.disproof_touched", touched)
    if rows["todo.confirm_touched"].count is None and rows["todo.disproof_touched"].reason:
        rows["todo.confirm_touched"].reason = rows["todo.disproof_touched"].reason

    def expired() -> None:
        c = ew.expiry_counters({"watches": list(watches)}, today=today)
        put("todo.expired", c["expiry_unresolved"])

    guarded("todo.expired", expired)

    def undisposed() -> None:
        from engine_b import impact

        rows_ = (loaders.get("undisposed") or (lambda: impact.undisposed(leads)))()
        put("todo.undisposed", len(rows_), work=f"{len({r['lead_id'] for r in rows_})} 則 lead" if rows_ else None)

    guarded("todo.undisposed", undisposed)

    def broken() -> None:
        from engine_b.leads import parked_without_expiry

        holes = (loaders.get("parked_without_expiry") or (lambda: parked_without_expiry(dict(leads_store))))()
        users = requires_user_without_pq2(leads, watches, todo_items)
        orphans = orphan_wake_briefs(watches, briefs or ()) if briefs is not None else []
        hyps = active_hypotheses_without_watch(hypotheses, watches)
        parts = [(len(holes), "停放沒到期"), (len(users), "等使用者卻沒 pq2"), (len(orphans), "敘事不等的喚醒 watch"),
                 (len(hyps), "假說沒 watch")]
        put("todo.broken_waits", sum(n for n, _ in parts),
            work="；".join(f"{label} {n}" for n, label in parts if n) or None)

    guarded("todo.broken_waits", broken)

    def rescan() -> None:
        from engine_b.registry_batch import stale_lead_entities

        put("todo.registry_rescan", (loaders.get("stale_lead_entities") or (lambda: stale_lead_entities(leads_store)))())

    guarded("todo.registry_rescan", rescan)

    def thesis() -> None:
        if thesis_due is None:
            return
        open_refs = " ".join(str(i.get("title") or "") + str(i.get("ref_id") or "") for i in todo_items
                             if not i.get("resolved_at") and str(i.get("type") or "") == "thesis_lifecycle")
        missing = [t for t in thesis_due if t not in open_refs]
        put("todo.thesis_due", len(missing), work="、".join(missing) or None)

    guarded("todo.thesis_due", thesis)
    put("todo.gated", (seg.get("gated_gate_resolved") or 0) + (seg.get("gated_no_pointer") or 0))

    def admission_audit() -> None:
        from engine_b import admission_audit as aa

        audit_rows, problems = (loaders.get("admission_audit_ledger") or aa.load_ledger)()
        if problems:                        # 帳讀不懂就不知道哪幾包核過：未讀到，不是 0（INV-3）
            rows["todo.admission_audit"].reason = f"抽查帳：{problems[0][:60]}"
            return
        pending = aa.status(todo_items, audit_rows, today=today)["unreviewed"]
        added = {int(i["n"]): i.get("added_at") for i in todo_items if i.get("n") is not None}
        put("todo.admission_audit", len(pending), work="、".join(f"[{n}]" for n in pending) or None,
            oldest_days=_oldest((added.get(n) for n in pending), today))

    guarded("todo.admission_audit", admission_audit)

    def story_page_companies() -> set[str]:
        if "story_page_companies" in loaders:
            return set(loaders["story_page_companies"]())
        from alpha.providers.story_pages import current_pages

        pages_map, errors = current_pages()
        if errors:
            raise ValueError(f"故事頁帳有壞行 {len(errors)} 行")
        return set(pages_map)

    def addon_unchecked() -> None:
        # 可開／已持有、深挖清單還有沒查的檔（`alpha.candidates.addon_unchecked_rows`——候選板計數同一份，L16）。
        # 候選板沒讀到、持股沒讀到（已持有那一半數不到）、舊板（列上沒有這一格）都是未讀到，不是 0（INV-3）
        from alpha.candidates import ADDON_GROUPS, addon_unchecked_rows
        from alpha.narrative.contracts import RECORD_VERSION_V2

        cell = rows["todo.addon_unchecked"]
        groups = (candidates or {}).get("groups") or {}
        if candidates is None:
            cell.reason = "候選板未讀到"
            return
        if ((candidates.get("holdings") or {}).get("status") or "ok") != "ok":
            cell.reason = "持股沒讀到——已持有那一半數不到"
            return
        if any("addon_unchecked" not in r for g in ADDON_GROUPS for r in groups.get(g) or ()):
            cell.reason = "候選板是舊版（列上沒有加碼條件那一格）"
            return
        found = addon_unchecked_rows(groups)
        work = "、".join(f"{r.get('ticker')}（{len(r['addon_unchecked'])} 項）" if r.get("record_version") == RECORD_VERSION_V2
                         else f"{r.get('ticker')}（沒有 v2 敘事）" for r in found)
        put("todo.addon_unchecked", len(found), work=work or None)

    guarded("todo.addon_unchecked", addon_unchecked)

    def story_page() -> None:
        # `alpha.providers.story_pages.gaps_now`——`python -m alpha story-page gaps` 同一份判定（L16）。一檔可以同時有幾種，
        # 計數算檔；帳有壞行時 gaps_now raise、guarded 接住＝未讀到，不是 0（INV-3）
        from alpha.providers.story_pages import STORY_PAGE_GAP_LABELS, gaps_now as page_gaps_now

        gaps = (loaders.get("story_page_gaps") or (lambda: page_gaps_now(today=today)))()
        by_ticker: dict[str, list[str]] = {}
        for g in gaps:
            label = STORY_PAGE_GAP_LABELS.get(str(g["kind"]), str(g["kind"]))
            if g["kind"] == "stale" and "短故事" in (g.get("items") or []):
                label += "・短故事待對版"
            by_ticker.setdefault(str(g["ticker"]), []).append(label)
        work = "、".join(f"{t}（{'／'.join(labels)}）" for t, labels in list(by_ticker.items())[:5])
        if len(by_ticker) > 5:
            work += f" 等 {len(by_ticker)} 檔"
        put("todo.story_page", len(by_ticker), work=work or None, oldest_days=_oldest((g.get("since") for g in gaps), today))

    guarded("todo.story_page", story_page)

    def hero() -> None:
        # `alpha.providers.stories.hero_gaps`——`python -m alpha stories --hero-gaps` 同一份判定（L16）。板沒讀到、持股沒讀到、
        # 舊板（列上沒有 brief_id）都是未讀到，不是 0（INV-3）；故事帳或故事頁帳讀不到由 guarded 接住
        from alpha.bet_line import BET_GROUPS
        from alpha.providers.stories import current_stories, hero_gaps

        cell = rows["todo.hero"]
        groups = (candidates or {}).get("groups") or {}
        if candidates is None:
            cell.reason = "候選板未讀到"
            return
        if ((candidates.get("holdings") or {}).get("status") or "ok") != "ok":
            cell.reason = "持股沒讀到——已持有那一半數不到"
            return
        if any("brief_id" not in r for g in BET_GROUPS for r in groups.get(g) or ()):
            cell.reason = "候選板是舊版（列上沒有 brief_id）"
            return
        stories = (loaders.get("current_stories") or (lambda: current_stories()[0]))()
        pages = story_page_companies()
        found = hero_gaps(groups, stories=stories, page_companies=pages)
        put("todo.hero", len(found), work="、".join(r["ticker"] for r in found) or None)

    guarded("todo.hero", hero)

    def board_scope(key: str, field: str | None, label: str | None = None) -> list[Mapping[str, Any]] | None:
        # 可開與已持有的列：板沒讀到、持股沒讀到（已持有那一半數不到）、舊板（列上沒有 `field`）都是未讀到，不是 0（INV-3）
        from alpha.candidates import ADDON_GROUPS

        groups = (candidates or {}).get("groups") or {}
        scope = [r for g in ADDON_GROUPS for r in groups.get(g) or ()]
        if candidates is None:
            rows[key].reason = "候選板未讀到"
        elif ((candidates.get("holdings") or {}).get("status") or "ok") != "ok":
            rows[key].reason = "持股沒讀到——已持有那一半數不到"
        elif field is not None and any(field not in r for r in scope):
            rows[key].reason = f"候選板是舊版（列上沒有{label or f' {field} '}那一格）"
        else:
            return scope
        return None

    def tickers(found: Sequence[Mapping[str, Any]]) -> str | None:
        return "、".join(str(r.get("ticker")) for r in found) or None

    def going_concern() -> None:
        # 會死嗎第四盞還沒讀或判讀打架（`alpha.candidates.going_concern_gap_rows`——候選列照那一盞燈抄，L16）；
        # Phase 9A Step 9A.4 收窄母體為**已持有＋已做深故事頁**（不再對未做深的可開檔空轉催讀）；
        # 燈整份沒讀到（unknown）是取數問題，另印、不算進來（L12）
        from alpha.candidates import going_concern_gap_rows, going_concern_scope_rows

        if board_scope("todo.going_concern", "going_concern") is None:
            return
        pages = story_page_companies()
        groups = (candidates or {}).get("groups") or {}
        scope = going_concern_scope_rows(groups, story_page_companies=pages)
        if any("going_concern" not in r for r in scope):
            rows["todo.going_concern"].reason = "候選板是舊版（列上沒有 going_concern 那一格）"
            return
        found = going_concern_gap_rows(groups, story_page_companies=pages)
        # 等你核准：判讀已提案、還在 pq2 的檔，session 那一側做完了——扣掉、點名在註記
        # （`engine_c.pending_observations.pending_field_tickers`；觀測與取代關係提案都算）。讀不到就照舊全數計
        try:
            from engine_c.pending_observations import pending_field_tickers

            proposed = (loaders.get("pending_going_concern")                 # 沒有要扣的就不讀提案目錄
                        or (lambda: pending_field_tickers("going_concern_opinion")))() if found else {}
            number = {str(i.get("ref_id")): i.get("n") for i in todo_items
                      if not i.get("resolved_at") and i.get("type") == "engine_c_observation"}
            waiting = [r for r in found if str(r.get("ticker") or "").upper() in proposed]

            def label(r: Mapping[str, Any]) -> str:
                pid = proposed[str(r.get("ticker") or "").upper()]
                return f"{r.get('ticker')} [{number[pid]}]" if pid in number else f"{r.get('ticker')}（提案未鑄號——跑 todo sync）"

            wait_note = f"等你核准 {len(waiting)} 檔：{'、'.join(map(label, waiting))}" if waiting else None
            found = [r for r in found if r not in waiting]
        except Exception as exc:  # noqa: BLE001 — 讀不到待核提案就照舊全數計，不讓整格未讀到
            wait_note = f"待核提案讀不到（{type(exc).__name__}），照舊全數計"
        conflict = [r for r in found if r.get("going_concern") == "conflict"]
        unknown = [r for r in scope if r.get("going_concern") == "unknown"]
        work = tickers(found)
        if work and conflict:
            work += f"；其中判讀打架 {len(conflict)}（{tickers(conflict)}）"
        unknown_note = f"另有燈沒讀到 {len(unknown)} 檔（{tickers(unknown)}）——取數問題，不算在這一格" if unknown else None
        put("todo.going_concern", len(found), work=work,
            note="；".join(x for x in (wait_note, unknown_note) if x) or None)

    guarded("todo.going_concern", going_concern)

    def deep_dive() -> None:
        # 本週開了的做深：來源 `DEEP_DIVE_SOURCE` 的 lead，照登記那一刻在排程時區的日期——週一起到今天；別的來源、上週的不算
        from datetime import timedelta

        tz = ew._local_timezone()
        week_start = today - timedelta(days=today.weekday())
        opened = []
        for lead in leads.values():
            if str(lead.get("source") or "") != DEEP_DIVE_SOURCE:
                continue
            seen = datetime.fromisoformat(str(lead.get("first_seen")).replace("Z", "+00:00"))
            seen = seen if seen.tzinfo else seen.replace(tzinfo=timezone.utc)
            if week_start <= seen.astimezone(tz).date() <= today:
                opened.append(lead)
        names = [str((lead.get("refs") or {}).get("deep_dive_ticker") or lead.get("title") or "?") for lead in opened]
        put("todo.deep_dive", max(0, DEEP_DIVES_PER_WEEK - len(opened)),
            note=(f"本週已開 {len(opened)}：" + "、".join(names)) if opened else None)

    guarded("todo.deep_dive", deep_dive)

    def three_lines_card() -> None:
        # 三條線卡的財報期舊了（`alpha.providers.three_lines.list_cards` 的 `stale`——`python -m alpha three-lines list` 同一份判定，
        # 9B 的 `stale_state`，L16）；母體＝可開與已持有、有卡的（使用者 2026-12-09 第 4 題）。板或持股沒讀到、卡帳有壞行都是未讀到，
        # 不是 0（INV-3）。現價舊不算——那是抓價排程的事，卡頭自己會說
        from alpha.providers.three_lines import list_cards

        scope = board_scope("todo.three_lines_card", None)
        if scope is None:
            return
        listing = (loaders.get("three_line_cards") or (lambda: list_cards(today=today)))()
        broken = list(listing.get("ledger_errors") or ())
        if broken:
            rows["todo.three_lines_card"].reason = f"三條線卡的帳有 {len(broken)} 行讀不懂（{str(broken[0])[:40]}）"
            return
        ids = {str(r.get("company_id")) for r in scope if r.get("company_id")}
        names = {str(r.get("ticker")) for r in scope if r.get("ticker")}
        found = [card for card in listing.get("cards") or ()
                 if (str(card.get("company_id")) in ids or str(card.get("ticker")) in names)
                 and (card.get("stale") or {}).get("state") != "fresh"]
        words = {"newer_filing": "已有新一期財報", "period_age": "資產負債表日太舊"}
        work = "、".join(f"{card.get('ticker')}（{words.get(str((card.get('stale') or {}).get('state')), '過期判定讀不懂')}）"
                        for card in found)
        put("todo.three_lines_card", len(found), work=work or None)

    guarded("todo.three_lines_card", three_lines_card)

    def retired_ruler() -> None:
        # 敘事還在用舊尺（修訂 A9）：現行敘事任何一格或候選理由帶退役記號——寫入端 ⑮ 同一個判法
        # （`alpha.narrative.contracts.brief_retired_marks`，L16）。被動格：不給最老天數、不算進展
        if briefs is None:
            rows["todo.retired_ruler"].reason = "敘事 ledger 未讀到"
            return
        from alpha.narrative.contracts import brief_retired_marks

        hit = [b for b in briefs if brief_retired_marks(b)]
        put("todo.retired_ruler", len(hit), note="被動格：換版時照新題目寫，不專程清" if hit else None)

    guarded("todo.retired_ruler", retired_ruler)

    def scout_landing() -> None:
        # 找帳號判成「是」、該記去向而還沒記的（`engine_b.source_scout.unlanded`——`nominate --unlanded` 同一份判定，L16）。
        # 三份帳任何一份有讀不懂的行＝不知道哪幾則記過：未讀到，不是 0（INV-3）。最老天數從找到那一刻算（不是貼文的發布日——
        # 缺口字搜的是近 90 天的舊貼文，拿發布日算第一天就會亮「最老 ≥ 7 天」的警報）
        from engine_b import source_scout as scout

        waiting, bad = (loaders.get("scout_unlanded") or scout.unlanded)()
        if bad:
            rows["todo.scout_landing"].reason = f"找帳號的帳有 {bad} 行讀不懂（還沒有去向的至少 {len(waiting)} 則）"
            return
        put("todo.scout_landing", len(waiting), oldest_days=_oldest((c.get("found_at") for c in waiting), today))

    guarded("todo.scout_landing", scout_landing)
    return [rows[r.key] for r in LEDGER]


MAINTENANCE_NUDGE_DAYS = 7
#: 反證觸及沒處置幾天算警報（AGENTS：觸發後 48 小時內處置）。
DISPROOF_ALERT_DAYS = 2
#: 被動格（修訂 A9）：照印、照數，但不算進一輪的終點、不叫人——它不專程清，換版時跟著降。由 `owner` 導出（L16）。
PASSIVE_KEYS: frozenset[str] = frozenset(r.key for r in LEDGER if r.owner == "passive")

# ---------------------------------------------------------------------------
# 一輪的收尾紀錄（Phase 9E Step 9E.1；修訂 A14「研究的一輪有終點」）
# ---------------------------------------------------------------------------

ROUND_RECORD_SCHEMA = "round-close-v1"
#: 誰跑的那一輪（封閉字彙）：排程喚醒的 drain／互動 session 貼的 `/research-drain`。
ROUND_BY: Mapping[str, str] = {"scheduled": "排程", "interactive": "你開的"}
ROUND_DIR = Path(__file__).resolve().parents[1] / "library" / "private" / "heartbeat"


def round_left(counts: Sequence[LedgerCount]) -> list[dict[str, Any]]:
    """歸 round 的格裡還沒到終局的（count > 0），與讀不到的（count None——未讀到不是 0，INV-3）。"""
    return [{"key": r.key, "label": r.label, "count": r.count, "oldest_days": r.oldest_days}
            for r in counts if r.key in LEDGER_BY_KEY and LEDGER_BY_KEY[r.key].owner == "round"
            and (r.count is None or r.count > 0)]


def round_record(counts: Sequence[LedgerCount], *, finished_at: datetime, by: str,
                 stopped_why: str | None) -> dict[str, Any]:
    """一輪收尾那一刻的結帳（純函式）。數字由 `collect` 當場算，這裡只記收尾那一刻——之後「新進幾件」要拿它比。
    沒清完時 `stopped_why` 必須是 `STOP_REASONS` 之一；呼叫端給不出就是 None，印「原因沒記到」（不猜）。"""
    if by not in ROUND_BY:
        raise ValueError(f"by 只收 {sorted(ROUND_BY)}：{by!r}")
    if stopped_why is not None and stopped_why not in STOP_REASONS:
        raise ValueError(f"stopped_why 只收 {sorted(STOP_REASONS)}：{stopped_why!r}")
    left = round_left(counts)
    other = {owner: [{"key": r.key, "label": r.label, "count": r.count} for r in counts
                     if r.key in LEDGER_BY_KEY and LEDGER_BY_KEY[r.key].owner == owner and r.count]
             for owner in ("deep", "passive")}
    return {"schema": ROUND_RECORD_SCHEMA, "finished_at": finished_at.isoformat(), "by": by,
            "stopped_why": stopped_why if left or stopped_why in {"error", "quota", "early"} else None, "round_left": left, **other}


def round_record_path(day: date, out_dir: Path = ROUND_DIR) -> Path:
    """互動輪的收尾紀錄（`close-round` 寫；同一天多輪＝最後一輪蓋過前面的——它是 derived、不是 authority）。"""
    return out_dir / f"round_close_{day.isoformat()}.json"


def write_round_record(record: Mapping[str, Any], *, day: date, out_dir: Path = ROUND_DIR) -> Path:
    import json
    import os
    import tempfile

    out_dir.mkdir(parents=True, exist_ok=True)
    path = round_record_path(day, out_dir)
    fd, tmp = tempfile.mkstemp(dir=out_dir, prefix=path.stem, suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(record, fh, ensure_ascii=False, indent=2)
    os.replace(tmp, path)
    return path


#: 舊紀錄（9E.1 之前的 `drain_run_*.json`）沒有 `stopped_why`：由執行狀態推（逾時＝收工時刻到、其餘失敗＝出錯）。
_STATUS_STOP: Mapping[str, str | None] = {"ok": None, "timeout": "time", "failed": "error", "capability_violation": "error"}


def timed_close_note(rec: Mapping[str, Any]) -> str | None:
    """正常到時的例行清單只說核到的範圍。補查、逐題交接與整輪完成另外核。"""
    if (rec.get("status") == "ok" and rec.get("stop_reported") == rec.get("stopped_why") == "time"
            and rec.get("round_left") == [] and rec.get("finished_at")
            and not any(rec.get(k) for k in ("timed_out", "round_problem", "guard_issue", "stream_issue", "error"))):
        return "到時收尾，例行清單未列剩件，補查另計"
    return None


def latest_round(*, today: date, out_dir: Path = ROUND_DIR, lookback: int = 7) -> tuple[dict[str, Any] | None, str | None]:
    """最近一輪（排程的 `drain_run_<日>.json`、互動的 `round_close_<日>.json`，取 `finished_at` 最晚的）。
    回（紀錄, 讀不到的理由）。跳過與還在跑的不算一輪（整輪沒跑由呼叫端另說）。舊格式的排程紀錄 `round_left` 是 None＝沒記。"""
    found, problem = recent_rounds(today=today, out_dir=out_dir, lookback=lookback)
    return (found[0], None) if found else (None, problem)


def recent_rounds(*, today: date, out_dir: Path = ROUND_DIR, lookback: int = 7) -> tuple[list[dict[str, Any]], str | None]:
    """近 `lookback` 天每一輪的收尾紀錄，由新到舊（`latest_round` 與一輪流量共用）。回（紀錄們, 一筆都沒有時的理由）。"""
    import json

    found: list[dict[str, Any]] = []
    problems: list[str] = []
    for back in range(lookback + 1):
        day = today - timedelta(days=back)
        for path, by in ((out_dir / f"drain_run_{day.isoformat()}.json", "scheduled"), (round_record_path(day, out_dir), "interactive")):
            if not path.is_file():
                continue
            try:
                rec = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                problems.append(f"{path.name}：{type(exc).__name__}")
                continue
            if not isinstance(rec, Mapping) or not rec.get("finished_at"):
                continue
            if by == "scheduled" and rec.get("status") not in _STATUS_STOP:
                continue
            left = rec.get("round_left") if isinstance(rec.get("round_left"), list) else None
            # 有結帳的照抄；沒有結帳的（舊格式、例外中止、清單組不出來）由執行狀態推
            why = rec.get("stopped_why") if left is not None else (
                rec.get("stopped_why") or _STATUS_STOP.get(str(rec.get("status"))))
            if not why and by == "scheduled":
                why = _STATUS_STOP.get(str(rec.get("status"))) or (
                    rec.get("stop_reported") if rec.get("stop_reported") in STOP_REASONS else None)
            note = timed_close_note(rec) if by == "scheduled" else None
            found.append({"finished_at": str(rec["finished_at"]), "by": rec.get("by") or by,
                          "stopped_why": why, "round_left": left, "source": path.name,
                          **({"timed_close": note} if note else {})})
    if not found:
        return [], ("、".join(problems) if problems else f"近 {lookback} 天沒有任何一輪的收尾紀錄")
    return sorted(found, key=lambda r: _moment(r["finished_at"]), reverse=True), None


# ---------------------------------------------------------------------------
# 一輪流量（Phase 9E Step 9E.1 第 6 點）：上一輪收尾到這一輪收尾之間，各格流進幾件、到終局幾件、沒清完幾件——
# 9E.4–9E.6 自動化的基準（先有常駐的數，才答得出自動化讓哪個數變了）。心跳完整版一行、不進短版。
# ---------------------------------------------------------------------------

#: 「到終局幾件」逐件數得出來的格（帳上每一件帶時刻）與怎麼數的。其餘格只印兩次收尾的數（淨變化）——
#: general 到資料支持的那一格為止（L17）。新進不逐件歸屬：＝這一輪收尾 − 上一輪收尾 ＋ 到終局（算術）。
FLOW_TERMINAL_HOW: Mapping[str, str] = {
    "todo.pending_triage": "分類時刻（`triage.decided_at`，同一則重分只算最後一次）",
    "todo.leads": "轉移紀錄離開 triaged_go／researching（已 go 的工單不在內）",
    "todo.semantic": "語意判定（觸及與無關都算）",
    "todo.wake_hold": "叫醒判定（觸及與無關都算；預篩自己放行的不在內）",
}
_LEAD_WORK_STATES = ("triaged_go", "researching")


def terminal_counts(*, since: datetime, until: datetime, leads_store: Mapping[str, Any],
                    watches: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    """(since, until] 之間 `FLOW_TERMINAL_HOW` 各格到終局的件數（純函式；只讀帳上逐件的時刻）。"""
    from engine_b.event_watch import SEMANTIC_KIND

    def inside(raw: Any) -> bool:
        return bool(raw) and since < _moment(raw) <= until

    leads = leads_store.get("leads") or {}
    return {
        "todo.pending_triage": sum(1 for lead in leads.values() if inside((lead.get("triage") or {}).get("decided_at"))),
        "todo.leads": sum(1 for lead in leads.values() for t in lead.get("transitions") or ()
                          if isinstance(t, Mapping) and not t.get("via") and t.get("from") in _LEAD_WORK_STATES
                          and t.get("to") not in _LEAD_WORK_STATES and inside(t.get("at"))),
        "todo.semantic": sum(1 for w in watches if w.get("kind") == SEMANTIC_KIND
                             for j in (w.get("judgment"), *(w.get("judgments") or ()))
                             if isinstance(j, Mapping) and inside(j.get("at"))),
        "todo.wake_hold": sum(1 for w in watches for j in w.get("wake_judgments") or ()
                              if isinstance(j, Mapping) and inside(j.get("at"))),
    }


def _left_map(record: Mapping[str, Any] | None) -> dict[str, int | None] | None:
    """一筆收尾紀錄的逐格剩幾件（沒列的格＝0；`round_left` 不是清單＝那一輪沒有逐格數 → None）。"""
    left = (record or {}).get("round_left")
    if not isinstance(left, list):
        return None
    return {str(c.get("key")): c.get("count") for c in left if isinstance(c, Mapping)}


def flow_line(records: Sequence[Mapping[str, Any]], *, leads_store: Mapping[str, Any] | None,
              watches: Sequence[Mapping[str, Any]] | None) -> str:
    """心跳完整版那一行（`records`：`recent_rounds` 的輸出，由新到舊）。窗＝最近兩次收尾之間，不是「到現在」——
    不管心跳在 drain 前或後跑，印的都是最後一段完整的窗。讀不到的照實說（INV-3），不印成 0。"""
    if not records:
        return "一輪流量：近 7 天沒有收尾紀錄"
    end = records[0]
    start = records[1] if len(records) > 1 else None
    end_left, start_left = _left_map(end), _left_map(start)
    head = (f"一輪流量（{_mdhm(start['finished_at']) if start else '更早沒紀錄'} → {_mdhm(end['finished_at'])}"
            f" {ROUND_BY.get(str(end.get('by')), end.get('by'))}那一輪收尾）")
    terminal: dict[str, int] | None = None
    if start is not None and leads_store is not None and watches is not None:
        try:
            terminal = terminal_counts(since=_moment(start["finished_at"]), until=_moment(end["finished_at"]),
                                       leads_store=leads_store, watches=watches)
        except Exception:  # noqa: BLE001 — 數不出來＝不印到終局，不是 0
            terminal = None
    # 收尾紀錄只列 >0 與讀不到（None）的格——列了就印（讀不到也要現形，INV-3），沒列的格＝0、只有四格量得到終局的照印
    keys = [k for k in ROUND_KEYS if k in FLOW_TERMINAL_HOW or k in (end_left or {}) or k in (start_left or {})]
    cells = []
    for key in keys:
        a = None if start_left is None else start_left.get(key, 0)      # None：沒有逐格數，或那一格當時讀不到
        b = None if end_left is None else end_left.get(key, 0)
        a_text = "?" if start_left is None else ("未讀到" if a is None else a)
        b_text = "?" if end_left is None else ("未讀到" if b is None else b)
        text = f"{LEDGER_BY_KEY[key].label} {a_text}→{b_text}"
        done = None if terminal is None else terminal.get(key)
        if done is not None:
            text += f"（到終局 {done}" + (f"、新進 {b - a + done}" if isinstance(a, int) and isinstance(b, int) else "") + "）"
        cells.append(text)
    notes = []
    if start is not None and start_left is None:
        notes.append(f"上一輪（{start.get('source')}）沒有逐格數——9E.1 之前的紀錄，新進算不出")
    if end_left is None:
        notes.append(f"這一輪（{end.get('source')}）沒有逐格數")
    if terminal is None and start is not None:
        notes.append("到終局數不出來（線索帳或等待帳沒讀到）")
    return head + "：" + "｜".join(cells) + ("；" + "；".join(notes) if notes else "") + \
        "｜到終局只數逐件帶時刻的四格（未 triage、待查線索、未檢、新文件叫醒待判）"


def _moment(raw: Any) -> datetime:
    try:
        moment = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    except ValueError:
        return datetime.min.replace(tzinfo=timezone.utc)
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def _mdhm(raw: Any) -> str:
    moment = _moment(raw)
    return moment.astimezone().strftime("%m-%d %H:%M") if moment.year > 1 else str(raw)


# ---------------------------------------------------------------------------
# 呈現與「下一步貼」
# ---------------------------------------------------------------------------

def render_cells(counts: Sequence[LedgerCount]) -> list[str]:
    """完整心跳的待做清單（給查核）：非 0 的逐格（附工作量與最老天數）；0 的列名字（每格都要出現——L14 常駐）、有註記的照帶
    （「新邊沒讀這次沒算」在 0 的時候吞掉，就和真的 0 同形——INV-3）；未讀到的另列。短版不再列 0 的格（Phase 9E Step 9E.1）。"""
    live, zero, unread = [], [], []
    for row in counts:
        if row.count is None:
            unread.append(row.label)
        elif row.count == 0:
            zero.append(row.label + (f"（{row.note}）" if row.note else ""))
        else:
            unit = LEDGER_BY_KEY[row.key].unit
            bits = [b for b in (row.work, f"最老 {row.oldest_days} 天" if row.oldest_days else None, row.note) if b]
            live.append(f"{row.label} {row.count} {unit}" + (f"（{'；'.join(bits)}）" if bits else ""))
    lines = ["- 要做：" + ("｜".join(live) if live else "沒有——每一格都是 0")]
    lines.append("- 0 的格：" + ("、".join(zero) if zero else "沒有"))
    if unread:
        lines.append("- ⚠ 未讀到（不是 0）：" + "、".join(unread))
    return lines


def _cell_label(cell: Mapping[str, Any]) -> str:
    """格名照 key 取現行的（紀錄裡存的是收尾當時的字——改名後舊紀錄會印舊名；9E.1 第 5 點改名當天撞到）。"""
    row = LEDGER_BY_KEY.get(str(cell.get("key")))
    return row.label if row is not None else str(cell.get("label") or cell.get("key"))


def _cells_text(cells: Sequence[Mapping[str, Any]]) -> str:
    return "、".join(f"{_cell_label(c)} {'未讀到' if c.get('count') is None else c.get('count')}" for c in cells)


def next_prompt(counts: Sequence[LedgerCount] | Mapping[str, int | None] | None, *,
                record: Mapping[str, Any] | None, record_problem: str | None = None,
                yours: Mapping[str, int | None] | None = None, decision_batch: str | None = None,
                missed_today: str | None = None, missed_two_days: bool = False,
                next_run: str | None = None) -> str:
    """共用的交班提示。只在有排程設定與未到期試跑時說明下次，保留故障與逾期警報。"""
    follow = f"系統預計 {next_run}續查" if next_run else "下次自動續查未確認，請檢查排程狀態"
    rows: list[LedgerCount] | None
    if counts is None:
        rows = None
    elif isinstance(counts, Mapping):
        rows = [LedgerCount(r.key, r.label, counts.get(r.key)) for r in LEDGER if r.key in counts]
    else:
        rows = list(counts)
    by_key = {r.key: r for r in rows or ()}
    alerts: list[str] = []
    touched = by_key.get("todo.disproof_touched")
    if touched and touched.count and touched.oldest_days is not None and touched.oldest_days >= DISPROOF_ALERT_DAYS:
        alerts.append(f"⚠ 反證觸及 {touched.count} 條超過 48 小時沒處置")
    old = [r for r in rows or () if r.key in ROUND_KEYS and r.count and r.oldest_days is not None
           and r.oldest_days >= MAINTENANCE_NUDGE_DAYS]
    if old:
        worst = max(old, key=lambda r: r.oldest_days or 0)
        alerts.append(f"⚠ {worst.label}最老一件 {worst.oldest_days} 天還沒到終局（是漏、不是待辦）")
    if missed_two_days:
        alerts.append("⚠ 連兩天未確認整輪完成" if record and record.get("timed_close") else "⚠ 排程那一輪連兩天沒跑完")
    unread = [r.label for r in rows or () if r.key in ROUND_KEYS and r.count is None]
    if unread:
        alerts.append("⚠ 未讀到（不是 0）：" + "、".join(unread))

    parts: list[str] = list(alerts)
    clean = False
    if missed_today:
        prev = (f"最新只到 {_mdhm(record['finished_at'])}（{ROUND_BY.get(str(record.get('by')), record.get('by'))}那一輪）"
                if record else "上一輪的收尾紀錄也讀不到")
        parts.append(f"排程 drain 今天沒跑（{missed_today}）——{prev}；{follow}")
    elif record is None:
        parts.append(f"上一輪的收尾紀錄讀不到（{record_problem or '沒有紀錄'}）——不知道研究面最新到哪；{follow}")
    else:
        who = ROUND_BY.get(str(record.get("by")), str(record.get("by")))
        left = record.get("round_left")
        if left is None:
            pending = [{"label": r.label, "count": r.count} for r in rows or () if r.key in ROUND_KEYS and r.count]
            parts.append(f"研究面最新到 {_mdhm(record['finished_at'])}（{who}那一輪收尾；這份紀錄沒記沒清完的）"
                         + (f"——現在還沒到終局：{_cells_text(pending)}（分不出是收尾前就在、還是之後新進）" if pending else ""))
        elif not left:
            clean = not unread and not record.get("stopped_why")
            if not unread and record.get("timed_close"):
                parts.append(record["timed_close"] + "，" + follow)
            elif not clean:
                parts.append("收尾有異常或未讀項，無法確認研究完成")
            else:
                parts.append(f"研究面最新到 {_mdhm(record['finished_at'])}（{who}那一輪跑完，流進來的都到終局）")
        else:
            why = STOP_REASONS.get(str(record.get("stopped_why")), "原因沒記到")
            parts.append(f"這一輪沒清完：{_cells_text(left)}（{why}）。{follow}")
        if left is not None and rows is not None:
            now_sum = sum(int(r.count) for r in rows if r.key in ROUND_KEYS and isinstance(r.count, int))
            left_sum = sum(int(c["count"]) for c in left if isinstance(c.get("count"), int))
            if left and not unread and all(isinstance(c.get("count"), int) for c in left):
                here = {r.key: r.count for r in rows if r.key in ROUND_KEYS and r.count}
                if here != {c.get("key"): c["count"] for c in left} and all(c.get("key") in by_key for c in left):
                    latest = "、".join(f"{by_key[k].label} {v}" for k, v in here.items()) or "已無例行剩件"
                    parts.append(f"重讀現況｜{latest}（上面是收尾當時）")
            if now_sum > left_sum and not unread and all(isinstance(c.get("count"), int) for c in left):
                parts.append(f"收尾後淨增 {now_sum - left_sum} 件" + (f"，{follow}" if not left else ""))
    mine: list[str] = []
    if yours is None:
        mine.append("讀不到（今天的快照不在）")
    else:
        for key, label in (("decide", "待你決定"), ("choose", "可開待你選"), ("docs", "等你給文件")):
            value = yours.get(key)
            if value is None:
                mine.append(f"{label} 未讀到")
            elif value:
                mine.append(f"{label} {value}" + (f"（先貼 `{decision_batch}`）" if key == "decide" and decision_batch else ""))
    if mine:
        parts.append("剩你的：" + "｜".join(mine))
    deep = []
    dive = by_key.get("todo.deep_dive")
    if dive and dive.count:
        deep.append(f"本週已開 {max(DEEP_DIVES_PER_WEEK - int(dive.count), 0)}／{DEEP_DIVES_PER_WEEK}")
    card = by_key.get("todo.three_lines_card")
    if card and card.count:
        deep.append(f"卡該改版 {card.count}")
    if deep:
        parts.append("研究進度（含點名）：" + "、".join(deep))
    if clean and not alerts and len(parts) == 1:
        return "今天沒有要貼的（" + parts[0] + "）"
    return "；".join(parts)


def prompt_focus(counts: Sequence[LedgerCount], *, record: Mapping[str, Any] | None,
                 missed_today: str | None = None) -> tuple[frozenset[str] | None, frozenset[str]]:
    """短版 ⑤ 逐格那幾行配 `next_prompt` 第一行（plan 9E.1 第 4 點「逐格只列 round_left 與警報」；同一件事只印一次）。
    和 `next_prompt` 走同一組分支，回 (listed, named)：
    - listed：要逐格列的格。None＝分不出哪些是這一輪剩下的（今天沒跑、紀錄讀不到、舊格式紀錄），歸一輪、大於 0 的都列；
      否則＝`round_left` 的格＋最老 ≥ `MAINTENANCE_NUDGE_DAYS` 天的格（警報那一種）——「之後新進」的流量不逐格列（不叫人）。
    - named：第一行已寫出件數的格；它們沒有細節（工作、最老天數、附註）就不再列一行。"""
    if missed_today or record is None:
        return None, frozenset()
    rows = [r for r in counts if r.key in ROUND_KEYS]
    left = record.get("round_left")
    if left is None:
        return None, frozenset(r.key for r in rows if r.count)
    keys = frozenset(str(c.get("key")) for c in left if isinstance(c, Mapping))
    old = frozenset(r.key for r in rows if r.count and r.oldest_days is not None
                    and r.oldest_days >= MAINTENANCE_NUDGE_DAYS)
    return keys | old, keys


def close_round_main(argv: Sequence[str] | None = None) -> int:
    """`python -m engine_b.todo_ledger close-round [--why time|quota|error]`：互動輪收尾，記下這一刻的結帳。
    只讀帳、只寫 `library/private/heartbeat/round_close_<日期>.json`（derived，不是 authority）；不加任何權限。"""
    import argparse
    import json
    import sys

    parser = argparse.ArgumentParser(prog="python -m engine_b.todo_ledger")
    sub = parser.add_subparsers(dest="command", required=True)
    close = sub.add_parser("close-round", help="互動輪收尾：記下沒清完的格與原因")
    close.add_argument("--why", choices=sorted(STOP_REASONS), default=None,
                       help="沒清完的原因（time 收工時刻到／early 收工時刻前就自己停了／quota 用量限制或研究品質下降／error 出錯）；全清完不用給")
    args = parser.parse_args(list(argv) if argv is not None else None)
    root = Path(__file__).resolve().parents[1]
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    from crons.heartbeat import collect_ledger

    now = datetime.now(timezone.utc)
    ledger = collect_ledger(now=now, state_dir=None)
    if ledger is None:
        print("待做清單組不出來——沒有寫紀錄（不寫一份假的「清完了」）", file=sys.stderr)
        return 1
    record = round_record(ledger, finished_at=now.astimezone(), by="interactive", stopped_why=args.why)
    if record["round_left"] and args.why is None:
        print("還有沒清完的格，請用 --why 給原因（time／quota／error）：" + _cells_text(record["round_left"]), file=sys.stderr)
        return 2
    path = write_round_record(record, day=now.astimezone().date(), out_dir=ROUND_DIR)
    print(json.dumps({"written": str(path), "round_left": record["round_left"], "stopped_why": record["stopped_why"]},
                     ensure_ascii=False))
    return 0


__all__ = ["BEHIND_KINDS", "COVERAGE", "DEEP_KEYS", "DESTINATIONS", "LEDGER", "LEDGER_BY_KEY", "LEDGER_KEYS",
           "LedgerCount", "LedgerRow", "MAINTENANCE_NUDGE_DAYS", "OWNERS", "PASSIVE_KEYS", "ROUND_BY", "ROUND_KEYS",
           "STOP_REASONS", "active_hypotheses_without_watch", "close_round_main", "collect", "destination_label",
           "latest_round", "next_prompt", "orphan_wake_briefs", "prompt_focus", "render_cells", "requires_user_without_pq2",
           "round_left", "round_record", "write_round_record"]


if __name__ == "__main__":
    raise SystemExit(close_round_main())
