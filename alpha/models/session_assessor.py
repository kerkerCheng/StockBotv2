"""Session-in-the-loop 的研究模型：**packet builder ＋ judgment 驗證**。

## 這裡沒有 LLM API 呼叫，而且刻意如此

**LLM 就是 session 本身**（Claude Code／Codex），不是一個被呼叫的服務。
這不是省錢的權宜，是這個 repo 已經跑了幾個月、有 268 筆紀錄的既有形狀：

```
decision_lab assessment-scaffold   ← deterministic 取料，判斷欄位刻意留白
        ↓
   session 讀 packet，寫判斷 JSON   ← 零 API 呼叫
        ↓
decision_lab reassess --assessment ← deterministic 驗證引用、凍結
```

四個理由（`target-architecture.md` §6.1）：零成本不依賴 credit；provider-neutral
（Codex 與 Claude Code 可互換，寫死 `anthropic` 會破壞它）；`alpha/` 得以離線測試；
`AGENTS.md`「不值得自己開發」已明文要求長文解讀直接給 Claude 原始 context。

## 分工：session 給判斷，程式給權限

- **session 負責（語意）**：pricing power、switching cost、segment 曝險判讀、
  市場隱含假設 vs 本 thesis 的差異、催化劑辨識、disproof 條件。
- **程式負責（確定性）**：Q1 計分、引用解析、evidence ceiling、schema 驗證、
  排序。**session 提出的引用若解析不到 `ResearchContext` 內的物件，一律 reject。**

L15 的順序不可反：先解析身分，再查權限。**LLM 可以解析與提議，不可以授權。**
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Mapping, Sequence

from ..contracts import (
    AXES, AlphaSignal, Catalyst, ComponentTrace, DisproofCondition, EvidenceQuality,
    EvidenceRef, ResearchContext, Score,
)
from ..errors import ContractViolation
from ..evidence_quality import assess_evidence_quality
from ..identity import CompanyId, Ticker, canonical_evidence_ref

MODEL_NAME = "session-assessor"
MODEL_VERSION = "v1"

#: 需要 session 判斷的四個維度。**Q1 不在列上**——它由已入圖的事實確定性算出，
#: 再讓 session 判一次等於在 admission gate 之後開第二個沒有 gate 的入口。
SESSION_AXES: tuple[str, ...] = (
    "value_capture", "earnings_exposure", "expectation_gap", "catalyst",
)

#: 每一軸要 session 回答的具體問題，以及**不得用什麼代替**。
AXIS_PROMPTS: Mapping[str, Mapping[str, str]] = {
    "value_capture": {
        "question": "即使結構上重要，這家公司能不能把重要性轉成 economic rent？",
        "look_at": "定價權、毛利率趨勢、合約結構（take-or-pay／預付款）、"
                   "客戶議價力、ASP、產能紀律、競爭者反應",
        "do_not": "⚠ 不得用「結構重要」代替——structural importance != value capture。"
                  "⚠ 客戶掏錢綁供應商＝真瓶頸；供應商付錢或給股權換訂單＝不是。",
    },
    "earnings_exposure": {
        "question": "這個結構優勢對上市公司的 EPS／FCF 到底有多重要？",
        "look_at": "分部營收占比、毛利貢獻、ASP／量的敏感度、增量利潤率、營運槓桿",
        "do_not": "⚠ **Engine C 沒有 segment revenue 欄位**——若 packet 裡沒有分部資料，"
                  "誠實回 unknown，不要用整體毛利率代替。"
                  "⚠ 同為 sub=5，市值 1.7 兆的公司那塊業務可能只佔 3%。",
    },
    "expectation_gap": {
        "question": "我們預期的未來，跟市場現在 pricing 的未來差多少？",
        "look_at": "packet 的 market_implied_growth；用 variant perception 的操作定義寫："
                   "市場隱含 X／本 thesis 認為 Y／催化劑 Z 會讓市場重新定價",
        "do_not": "⚠ **低本益比不等於 expectation gap。** 便宜可能是市場正確地"
                  "反映了風險。必須說得出「市場現在信什麼」與「為什麼那是錯的」。",
    },
    "catalyst": {
        "question": "是 mispriced，還是 likely to reprice soon？",
        "look_at": "qualification／design win／競爭者退出／產能拐點／重新定價／"
                   "毛利拐點／量產爬坡／庫存反轉／預估調整／法規或技術轉折",
        "do_not": "⚠ 「終究會被發現」不是催化劑。催化劑要有**可觀測的事件與時點**。"
                  "⚠ 舊系統沒有這一軸，所以 packet 裡沒有現成資料——"
                  "找不到具體事件時回 unknown，不要編一個。",
    },
}

_LEVELS: Mapping[str, float | None] = {
    "unknown": None, "weak": 0.25, "moderate": 0.5, "strong": 0.75, "very_strong": 0.9,
}


@dataclass(frozen=True, slots=True)
class JudgmentPacket:
    """給 session 讀的研究包。**純資料，不含任何指示要 session 得出什麼結論。**"""

    ticker: str
    company_id: str
    as_of: str | None
    context_digest: str
    deterministic: Mapping[str, Any]
    evidence_index: Mapping[str, Mapping[str, Any]]
    axis_prompts: Mapping[str, Mapping[str, str]]
    schema: Mapping[str, Any]
    notes: tuple[str, ...]
    #: 這份索引**涵蓋到哪裡、不涵蓋什麼、不涵蓋的住哪裡**。見 `EVIDENCE_SCOPE`。
    evidence_scope: Mapping[str, Any] = field(default_factory=lambda: EVIDENCE_SCOPE)

    def to_json(self) -> str:
        return json.dumps({
            "_how_to_use": (
                "1) 讀 deterministic 與 evidence_index；"
                "2) 對 axis_prompts 的四個問題各給一個判斷；"
                "3) 每個判斷的 evidence 必須是 evidence_index 的 key——"
                "**不在索引裡的引用會被 reject**（L15：先解析身分，再查權限）；"
                "索引涵蓋到哪裡看 evidence_scope，**不涵蓋的東西那裡會告訴你它住哪**；"
                "4) 答不出來就填 unknown，**不要猜**——unknown 與 weak 是不同的資訊。"
            ),
            "ticker": self.ticker, "company_id": self.company_id,
            "as_of": self.as_of, "context_digest": self.context_digest,
            "deterministic": self.deterministic,
            "evidence_index": self.evidence_index,
            "evidence_scope": self.evidence_scope,
            "axis_prompts": self.axis_prompts,
            "judgment_schema": self.schema,
            # 2026-09-15：投資人短評的框架——七格前因後果、placeholder 字彙、禁字表。
            # session 寫完用 `python -m alpha brief <T> --add spec.json`；引用是 evidence_index 的 key 或
            # library/raw/<檔名>（批次二 E12：與寫入端一致——五軸判斷仍只收 evidence_index 的 key）。
            "brief_frame": _brief_frame(),
            "notes": list(self.notes),
        }, ensure_ascii=False, indent=2, default=str)


JUDGMENT_SCHEMA: Mapping[str, Any] = {
    "axes": {
        axis: {
            "level": f"必填，其一：{sorted(_LEVELS)}",
            "reason": "必填，一句話；unknown 時說明缺什麼",
            "evidence": "必填 list（unknown 時可空）；每一項必須是 evidence_index 的 key",
        } for axis in SESSION_AXES
    },
    "direction": "long | short | neutral",
    "confidence": "0..1",
    "expected_horizon": "例 '2-4 quarters'（**多久會被驗證**，不是倍率射程）",
    # ⚠ 2026-09-23（Phase 0 Step 0b.2）：`multiple_horizon`（倍率在哪一年實現）隨多年反向橋退役——
    # 既有判斷檔裡的值留著（L10），只是不再被讀；「這個結構允不允許翻倍」由讀圖（Phase 2）回答。
    "thesis": "一段話",
    "variant_view": "市場隱含 X／本 thesis 認為 Y／催化劑 Z（三段都要）",
    "bull_case": "…", "base_case": "…", "bear_case": "…",
    "risks": ["…"],
    "catalysts": [{"kind": "見 config/catalyst_kinds.json", "description": "…",
                   "expected_at": "YYYY-MM-DD 或 null",
                   "date_confidence": "confirmed|estimated|unknown",
                   "resolves": "可選：這個事件會裁決哪幾條假設（ledger 的 oa_*／va_* id 清單）——"
                               "有指名才算進熟成度；不指名不是錯，只是這條催化劑只有日期"}],
    "disproof_conditions": [{
        "condition": "什麼出現就推翻本 thesis",
        "check_frequency": "L7 必填：多久核查一次",
        "action_within_48h": "L7 必填：觸發後 48 小時內做什麼",
        "invalidates": "可選但強烈建議：這條反證成立會推翻哪幾個 driver 的假設，"
                       "**用 driver 名稱**（如 revenue_growth 或 "
                       "revenue_growth[Datacenter & Communications]），不是 assumption_id。"
                       "⚠ 你多半已經在 action_within_48h 裡寫了（實測 95% 的既有判斷檔都有）"
                       "——這一格只是把它放到程式讀得到的地方",
    }],
}


#: **ResearchContext 的證據涵蓋邊界，明示成契約**（2026-09-07，Step 4 稽核後補）。
#:
#: 事發：Q4 重判時想引用「內部 EPS vs 同期共識」的數值落差，卻發現
#: `ResearchContext.evidence_refs` 解析不到 `engine_c://consensus_estimate/*` 與
#: `engine_c://manual_observation/*`——於是「這個引用不合法」與「這個引用不屬於這一層」
#: 長成同一個錯誤訊息（L12）。
#:
#: 它**不是 coverage hole，是建構順序決定的邊界**：`ResearchContext` 必須先建好，
#: 財務模型才拿它當 `evidence_index` 的底去擴充（`alpha/fundamental/model.py` §2）。
#: 反過來把模型層的 ref 灌回 context 會是一個循環。
#:
#: 所以邊界維持原樣，但**必須說出來**：軸判斷只能引用結構與快照層；
#: 期間別共識與人工觀測住模型層，它們的 provenance 由 `alpha://fundamental/compare`
#: 這個成果自己帶（AlphaInvestmentView §4.6 的證據索引已經列得出來，**不是第二份
#: evidence authority**——同一批 `EvidenceRef` 物件，只是索引在模型層做了 superset 擴充）。
EVIDENCE_SCOPE: Mapping[str, Any] = {
    "in_scope_prefixes": ("graph://edge/", "graph://source/", "graph://claim/",
                          "engine_c://financial_snapshot/"),
    "out_of_scope": {
        "engine_c://consensus_estimate/": (
            "期間別共識住財務模型層。Q4 是 ordinal 判斷；要引用數值落差請引用成果"
            "`alpha://fundamental/compare`（它自己帶共識 ref），**不要把共識當成 Q4 的證據**"
            "——那會把一個 numeric gap 直接映射成 ordinal 分數，兩者是不同的 authority。"),
        "engine_c://manual_observation/": (
            "人工觀測（實際值／指引／分部）住財務模型層與假設 ledger；"
            "軸判斷要用它請改由 `alpha://fundamental/*` 的成果引用。"),
        "alpha://": (
            "模型成果不是原始證據。軸判斷引用成果會讓 provenance 變成循環"
            "（成果的輸入是判斷，判斷的證據又是成果）。"),
    },
    "why": ("ResearchContext 先建、模型層後擴充（單向）；把模型層的 ref 灌回 context 是循環。"
            "邊界寫在這裡是為了讓「引用不合法」與「引用不屬於這一層」不再同形。"),
}


def out_of_scope_hint(ref: str) -> str | None:
    """這個 ref 是**已知但不屬於本層**的嗎？是就回那句該去哪裡的話。"""
    for prefix, hint in EVIDENCE_SCOPE["out_of_scope"].items():
        if ref.startswith(prefix):
            return f"{ref} → {hint}"
    return None


def _brief_frame() -> dict[str, Any]:
    """packet 的 `brief_frame`（Phase 3 Step 3.4 起是 **v2**）：七題、placeholder 字彙、結構化欄位的形狀。

    ⚠ v1 的題目含已退役的估值題（市場怎麼看、對了值多少）——每次載入的題目會被當成目標（L19），所以這裡只給 v2。
    """
    from alpha.narrative import BRIEF_FRAME_V2, BRIEF_SLOTS_V2, FORBIDDEN_TERMS, PLACEHOLDERS_V2
    from alpha.narrative.contracts import (
        ACK_DISPOSITIONS, ANSWER_VALUES, CANDIDATE_STATES_DECLARABLE, RIDE_UNITS, WHAT_MUST_BE_TRUE_FORBIDDEN,
    )

    return {
        "record_version": "investor-brief/v2",
        "_how_to_use": (
            "七格照順序各寫一到兩句白話；數字一律用 placeholder（{price}／{in_numbers_latest}／{in_numbers_as_of}…），"
            "已定價照三條線卡的 ② 寫（現價要的營收＝哪一年共識的幾倍；`python -m alpha three-lines card <T>`，沒卡就寫現價對應哪一年的共識）"
            "——舊尺（自家三年百分位、主題等權組中位數的 placeholder）與「非邊緣」一出現就拒收；"
            "不得打字面值；每格 evidence_refs 是 evidence_index 的 key，或一手節錄 library/raw/<檔名>（索引之外的一手——"
            "例如短檢查讀的公司自己的 10-K——先存成檔再引用；寫入時檢查檔案在，個股頁證據清單照列）；"
            "禁字表裡的內部名詞一出現就拒收。"
            "結構化欄位：rides[]（只能押本公司在供給側的現行讀圖）、disproof[]（寫入即登記成 watch；已在盯的只填 "
            "link_source_ref；持有／可開的敘事至少一條寫成「X 未在 D 前發生」並標 deadline: true——輸家常常什麼都不發，"
            "事件型反證等不到新文件就不會醒）、answers（已定價嗎／出現在數字裡了嗎）、candidate_state（可開照起始門四項：分軌——track 寫 b_track｜a_track｜cycle_timing、"
            "track_basis 指得回某一格的逐字片段或三條線卡某一格，有卡時和卡一致，B 軌有紅燈要指 {card: floor|cash}；押的那一層"
            "判讀不是 neither、反證已寫下且有到期、已定價寫成一句脈絡——已定價不擋可開，已定價時翻倍條件寫得更嚴；"
            "會死嗎是燈、不是門（修訂 A11）；不要不帶軌別、要 basis 指得回依據；缺 X 要先用 "
            "`python -m engine_b.event_watch add --wake-brief <co:*> …` 建好 watch）、confirm[]（**加碼條件**：「這件事發生＝"
            "結構被確認了」——客戶自己的文件點名它、合格走到量產、數字出現在營收裡；寫入即登記成 watch、有到期；觸及只提醒，"
            "**不是買進訊號、不改候選狀態**；契約上是選填欄，但持有或可開的敘事要寫——ROADMAP Phase 7 驗收②）、"
            "depth_check（深挖清單十項：引用｜不適用：理由｜加碼條件：c<n>｜缺：…；讀到邊是加碼的門、不是起始的門——"
            "還沒查的項目 ⑤「加碼條件還沒查」會數）。存檔：python -m alpha brief <T> --add spec.json"),
        "slots": [{"key": k, "label": v, **BRIEF_FRAME_V2[k]} for k, v in BRIEF_SLOTS_V2],
        "placeholders": dict(PLACEHOLDERS_V2),
        "forbidden_terms": list(FORBIDDEN_TERMS),
        "what_must_be_true_forbidden_placeholders": sorted(WHAT_MUST_BE_TRUE_FORBIDDEN),
        "candidate_states": list(CANDIDATE_STATES_DECLARABLE),
        "answer_values": list(ANSWER_VALUES),
        "ride_units": list(RIDE_UNITS),
        "ack_dispositions": list(ACK_DISPOSITIONS),
        "spec_shape": {
            "slots": {"priced_in": {"text": "…寫這句的 YYYY-MM-DD 當天，現價要的營收是 FY2027 共識的 a–b 倍（三條線卡 ②）…",
                                    "evidence_refs": ["graph://…"]}},
            "rides": [{"node": "tech:…", "unit": "layer", "reading_id": "sr_…"}],
            "disproof": [{"condition": "原文逐字…", "check_frequency": "每季", "action_48h": "…",
                          "entities": ["co:…"], "expires": "YYYY-MM-DD", "source": "self",
                          "link_source_ref": None,
                          "deadline": "true｜false（逾期型：條件寫成「X 未在 expires 前發生」——持有／可開至少一條；不寫＝false）"}],
            "answers": {"priced_in": "yes|no|unmeasurable", "in_numbers": "yes|no|unmeasurable"},
            "candidate_state": {"state": "open|missing|pass", "watch_id": "ew_…（缺 X 必填）",
                                "reason": "（不要必填）",
                                "basis": [{"slot": "（不要必填：某一格的 key）", "quote": "那一格逐字片段"}],
                                "track": "b_track|a_track|cycle_timing（可開必填；缺 X 選填；不要不帶）",
                                "track_basis": [{"slot": "…", "quote": "逐字片段"}, {"card": "floor"}]},
            "history_not_comparable": None,
            "acknowledged_touched": [],
            "confirm": [{"condition": "客戶自己的一手文件具名它供貨並走到量產（至少 20 字、可否證）",
                         "check_frequency": "每季", "action_48h": "重寫敘事：寫明確認了什麼、候選狀態換不換",
                         "entities": ["co:…"], "expires": "YYYY-MM-DD", "source": "self"}],
            "depth_check": {"latest_report": "library/raw/…（引用）", "latest_call": "不適用：沒有法說，只有股東會",
                            "why_chosen": "加碼條件：c1", "replaced_by": "缺：還沒查"},
            "supersedes_id": "ib_…（重寫時）", "note": "可選",
            "restates": "ib_…（只改字面值的換版才寫：重述哪一版，判斷日不歸零；failure log #121）"},
    }


def build_packet(build: Any) -> JudgmentPacket:
    """把 `ContextBuild` 轉成 session 可讀的 packet。"""
    context: ResearchContext = build.context
    evidence_index = {
        ref.ref: {
            "kind": ref.kind, "origin_entity": ref.origin_entity,
            "published_at": ref.published_at.isoformat() if ref.published_at else None,
            "evidence_tier": ref.evidence_tier, "evidence_class": ref.evidence_class,
            "quote": (ref.quote[:160] if ref.quote else None),
        } for ref in context.evidence_refs
    }
    deterministic = {
        "structural_score_q1": (
            None if build.structural is None else {
                "declared": build.structural.declared,
                "effective": build.structural.effective,
                "downgrade_reason": build.structural.downgrade_reason,
                "_note": "Q1 由已入圖的事實確定性算出——**不要重新判斷它**，"
                         "那些判斷已經過 admission gate",
            }
        ),
        "scarcity_inputs": {
            "substitutability": context.structural.substitutability,
            "sole_source": context.structural.sole_source,
            "qualification_status": context.structural.qualification_status,
            "dependency_depth": context.structural.dependency_depth,
            "demand_anchor": str(context.structural.demand_anchor or "") or None,
            # 錨與跳數的來處（Phase 6 Step 6.7a）：row＝這條邊的瓶頸節點自己接到的、company＝節點走不到、退回公司。
            "demand_anchor_basis": context.structural.demand_anchor_basis,
        },
        "fundamentals": _public(context.fundamentals),
        "market": _public(context.market),
        "consensus": _public(context.consensus),
        "valuation_market_implied": _public(context.valuation),
        # ⚠ context-wide 的證據品質**只是摘要**，不是任何軸的上限——
        # 上限逐軸算（見 compose_signal）。放在這裡是讓 session 知道整體證據厚度。
        "evidence_quality_overview": {
            "level": build.evidence_quality.level,
            "independent_origins": build.evidence_quality.independent_origins,
            "reason": build.evidence_quality.reason,
            "_note": "這是整體摘要；每一軸的上限由該軸自己引用的證據決定",
        },
        "graph_coverage": build.coverage,
        "freshness": {k: {"status": v.status, "as_of": v.as_of, "age_days": v.age_days}
                      for k, v in context.freshness.items()},
    }
    return JudgmentPacket(
        ticker=str(context.ticker),
        company_id=str(context.company_id or ""),
        as_of=context.as_of.isoformat() if context.as_of else None,
        context_digest=context.digest,
        deterministic=deterministic,
        evidence_index=evidence_index,
        axis_prompts=AXIS_PROMPTS,
        schema=JUDGMENT_SCHEMA,
        notes=tuple(build.notes),
        evidence_scope=EVIDENCE_SCOPE,
    )


def compose_signal(
    build: Any, judgment: Mapping[str, Any], *, allow_stale_context: bool = False,
    entity_aliases: Mapping[str, str] | None = None,
) -> AlphaSignal:
    """驗證 session 的判斷並組成 `AlphaSignal`。

    **每一個引用都必須解析得到 `ResearchContext` 內的物件，否則 reject。**
    L15：解析時若偏好「能通過的答案」，等於讓引用去尋找能通過的權威——
    那正是 authority laundering。

    `allow_stale_context`（預設 False）：**唯讀 read model 專用**。`True` 時判斷對舊
    context 做的不再 raise，改把 `{"judged_context_digest", "current_context_digest"}`
    寫進 `metadata["context_mismatch"]`——view 要能呈現「有一份舊判斷」而不是把它藏起來，
    但呈現時必須標 stale。引用解析那一關**不因此放寬**：refs 仍必須落在目前 context 內。
    `python -m alpha research --judgment` 維持嚴格（預設值）。

    `entity_aliases`（{別名 id: canonical id}，呼叫端從 `config/entity_aliases.json` 讀來遞進來；模型層不讀檔）：
    判斷寫下之後節點被合併（2026-10-17 [777]：`tech:inp_6inch_fab` → `tech:six_inch_inp_production`），
    舊判斷引用的邊就換了 id。**這不是放寬解析**：別名表是 registry（語意合併必帶 pq2 核准收據，INV-1 解析走 registry），
    只換整段等於別名的 id，換完仍必須落在目前 context 內；每一條換過的記進 `metadata["renamed_refs"]`
    （有才寫），view 照印——會改變輸出的輸入必須出現在輸出裡（L12）。
    """
    context: ResearchContext = build.context
    index = {ref.ref: ref for ref in context.evidence_refs}
    renamed_refs: list[dict[str, str]] = []

    # ⚠ 判斷是對**某一份** ResearchContext 做的。context 變了（新的行情、新入圖的邊）
    # 而判斷沒重做時，必須**明說是哪一種失敗**——否則它會退化成「引用不存在」，
    # 看起來像 authority laundering，實際上只是資料更新了（2026-09-04 實測踩到）。
    declared_digest = str(judgment.get("_packet_digest") or "").rstrip("…").strip()
    context_mismatch: dict[str, str] | None = None
    if declared_digest and not context.digest.startswith(declared_digest):
        if not allow_stale_context:
            raise ContractViolation(
                f"judgment 是對 context {declared_digest} 做的，但目前 context 是 "
                f"{context.digest[:24]}——**資料已更新，判斷需要重做**。"
                "這不是引用錯誤，也不得用放寬解析來繞過"
            )
        context_mismatch = {
            "judged_context_digest": declared_digest,
            "current_context_digest": context.digest,
        }

    scores: dict[str, Score | None] = {axis: None for axis in AXES}
    traces: dict[str, ComponentTrace] = {}
    if build.structural is not None:
        scores["structural"] = build.structural
        traces[build.structural.trace_id] = build.structural_trace

    axes_payload = judgment.get("axes")
    if not isinstance(axes_payload, Mapping):
        raise ContractViolation("judgment 缺 axes")
    unknown_axes = set(axes_payload) - set(SESSION_AXES)
    if unknown_axes:
        raise ContractViolation(
            f"judgment 出現非 session 維度：{sorted(unknown_axes)}。"
            "⚠ structural（Q1）由程式算，不接受 session 覆寫——"
            "那會在 admission gate 之後開第二個沒有 gate 的判斷入口"
        )

    # ⚠ **上限逐軸算，不共用一個全域值。**
    # 「這組證據能撐多高」的「這組」必須是**該軸自己引用的那組**。
    # 第一版用 context-wide 的品質當所有軸的上限，於是行情快照的 origin
    # 會參與結構主張的獨立性計數——類別錯誤，且會把好軸拖下水。
    context_quality: EvidenceQuality = build.evidence_quality
    for axis in SESSION_AXES:
        payload = axes_payload.get(axis)
        if not isinstance(payload, Mapping):
            raise ContractViolation(f"judgment.axes 缺 {axis}")
        level = str(payload.get("level") or "")
        if level not in _LEVELS:
            raise ContractViolation(
                f"{axis}.level 未登記：{level!r}；已知 {sorted(_LEVELS)}")
        declared = _LEVELS[level]
        reason = str(payload.get("reason") or "").strip()
        if not reason:
            raise ContractViolation(f"{axis}.reason 不得為空——說不出理由的分數無法被檢查")
        if declared is None:
            continue                       # unknown → None，不是 0

        raw_refs = payload.get("evidence") or []
        if not isinstance(raw_refs, Sequence) or isinstance(raw_refs, str):
            raise ContractViolation(f"{axis}.evidence 必須是 list")
        resolved: list[EvidenceRef] = []
        missing: list[str] = []
        for raw in raw_refs:
            cited = str(raw)
            ref = index.get(cited)
            if ref is None and entity_aliases:
                canonical = canonical_evidence_ref(cited, entity_aliases)
                if canonical != cited and canonical in index:
                    ref = index[canonical]
                    renamed_refs.append({"axis": axis, "cited": cited, "resolved": canonical})
            (resolved.append(ref) if ref is not None else missing.append(cited))
        if missing:
            # ⚠ 兩種失敗必須分開講（L12）：「這個 ref 不存在」與「這個 ref 存在但不屬於
            # 這一層」是不同的事，混成一句會讓真正的 laundering 藏在合法的層級錯誤裡。
            hints = [h for h in (out_of_scope_hint(ref) for ref in missing) if h]
            if hints:
                raise ContractViolation(
                    f"{axis} 引用了**不屬於軸判斷這一層**的證據：{hints[0]}"
                    f"（共 {len(hints)} 條）。這不是引用錯誤也不是 laundering，是層級錯誤——"
                    "邊界見 packet 的 evidence_scope；**不得為此放寬解析**"
                )
            raise ContractViolation(
                f"{axis} 引用了不在 ResearchContext 裡的證據：{missing[:3]}。"
                "⚠ 不得放寬解析——那會讓引用去尋找能通過的權威（L15／L8）"
            )
        if not resolved:
            raise ContractViolation(
                f"{axis}.level={level} 但沒有任何 evidence——"
                "算不出來就填 unknown，不要出一個沒有引用的分數（INV-6）"
            )

        axis_quality = assess_evidence_quality(resolved)
        effective, downgrade = axis_quality.apply(declared)
        trace_id = f"ct_{axis}"
        traces[trace_id] = ComponentTrace(
            trace_id=trace_id,
            rule_version=f"{MODEL_NAME}/{MODEL_VERSION}",
            inputs={"session_level": level,
                    "evidence_ceiling": axis_quality.ceiling,
                    "axis_evidence_level": axis_quality.level},
            evidence_refs=tuple(resolved),
            note=reason[:400],
        )
        scores[axis] = Score(declared=declared, effective=round(effective, 4),
                             trace_id=trace_id, downgrade_reason=downgrade)

    disproofs = tuple(
        DisproofCondition(
            condition=str(d.get("condition") or ""),
            check_frequency=str(d.get("check_frequency") or ""),
            action_within_48h=str(d.get("action_within_48h") or ""),
            # ⚠ 空的＝還沒有人寫，不是「不推翻任何假設」。型別層驗封閉字彙，這裡不猜、
            # 也**不從散文自動抽取**——那是判斷（「這條真的在講這個 driver 嗎」），走 pq2。
            invalidates=tuple(str(x).strip() for x in (d.get("invalidates") or ()) if str(x).strip()),
        ) for d in (judgment.get("disproof_conditions") or [])
    )
    catalysts = tuple(
        Catalyst(
            kind=str(c.get("kind") or ""),
            description=str(c.get("description") or ""),
            expected_at=_date_or_none(c.get("expected_at")),
            date_confidence=str(c.get("date_confidence") or "unknown"),  # type: ignore[arg-type]
            resolves=tuple(str(r) for r in (c.get("resolves") or [])),
        ) for c in (judgment.get("catalysts") or [])
    )

    return AlphaSignal(
        ticker=Ticker(str(context.ticker)),
        company_id=CompanyId(str(context.company_id)) if context.company_id else None,
        as_of=context.as_of or date.today(),
        direction=str(judgment.get("direction") or "neutral"),  # type: ignore[arg-type]
        confidence=float(judgment.get("confidence") or 0.0),
        expected_horizon=str(judgment.get("expected_horizon") or "unspecified"),
        thesis=str(judgment.get("thesis") or ""),
        variant_view=str(judgment.get("variant_view") or ""),
        bull_case=str(judgment.get("bull_case") or ""),
        base_case=str(judgment.get("base_case") or ""),
        bear_case=str(judgment.get("bear_case") or ""),
        disproof_conditions=disproofs,
        catalysts=catalysts,
        risks=tuple(str(r) for r in (judgment.get("risks") or [])),
        # 整體摘要，**不是任何軸的閘門**（閘門是逐軸的，見 contracts.py）
        evidence_quality=context_quality,
        evidence_refs=context.evidence_refs,
        model_components=traces,
        research_context_digest=context.digest,
        metadata={
            "model": MODEL_NAME, "model_version": MODEL_VERSION,
            "packet_digest": context.digest,
            # 判斷檔自報的產出日（session 寫的），read model 用它標「判斷是哪天做的」。
            "judged_at": str(judgment.get("_produced_at") or "") or None,
            # None＝判斷就是對目前 context 做的；非 None＝舊判斷（只在 allow_stale_context 下出現）
            "context_mismatch": context_mismatch,
            # 經合併別名換名才對上的引用（有才寫：沒有合併的判斷 metadata 一字不變）
            **({"renamed_refs": renamed_refs} if renamed_refs else {}),
        },
        **{f"{axis}_score": scores[axis] for axis in AXES},
    )


def _public(snapshot: Any) -> dict[str, Any]:
    """把 snapshot 轉成 packet 可讀的 dict，**丟掉 evidence（另有索引）**。"""
    from dataclasses import fields as dc_fields

    return {f.name: getattr(snapshot, f.name) for f in dc_fields(snapshot)
            if f.name != "evidence"}


def _date_or_none(value: Any) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None
