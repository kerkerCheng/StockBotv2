"""Alpha Research Core 的型別契約。

本模組**只有型別與驗證，沒有任何外部相依**（不 import neo4j／yfinance／anthropic／
engine_c／decision_lab）。它是 `alpha/` 與其他所有層之間唯一的共同語言。

## 三條在型別層強制、不靠人記得的規則

1. **`AlphaSignal` 不得有部位欄位，也不得有 scalar 總分**（`assert_alpha_signal_shape`
   在 import 時就跑；加一個 `weight` 或 `value` 欄位會讓整個 package import 失敗）。
2. **`Score` 分 `declared` 與 `effective`**——F-25：宣告 corroborated 但引用不成立時，
   排序若用宣告值就會漏掉它。
3. **`RankedList` 同時帶截斷後的 rows 與截斷前的完整 id 集合**——F-20：只帶前 N 名
   會讓成員判斷把第 N+1 名誤判成「不在排序裡」。

## 刻意不做的事

- 不算加權總分（見 `AlphaSignal.ordering_key`）。
- 不把五套證據強度壓成一個分數（見 `EvidenceRef`）。
- 不把 `None` 當 0（見 `_rank_component`）。
"""
from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass, field, fields, is_dataclass
from datetime import date, datetime
from typing import Any, Generic, Literal, Mapping, Protocol, Sequence, TypeVar, runtime_checkable

from .errors import ContractViolation
from .identity import SCALAR_IDENTIFIERS, CompanyId, EntityId, Ticker

T = TypeVar("T")


# ---------------------------------------------------------------------------
# 0. canonical 序列化（content-addressed digest 用）
# ---------------------------------------------------------------------------

def _canonical(obj: Any) -> Any:
    """把 dataclass／日期／集合遞迴轉成可穩定 JSON 序列化的結構。

    ⚠ identifier 型別渲染成**字串**而非物件：`CompanyId("co:axt")` → `"co:axt"`。
    它們在語意上是純量，只是被包成型別以免互相賦值（INV-1）；
    渲染成 `{"value": ...}` 會讓 digest payload 與 fixture 被無意義的巢狀淹沒。
    """
    if isinstance(obj, SCALAR_IDENTIFIERS):
        return str(obj)
    if is_dataclass(obj) and not isinstance(obj, type):
        return {f.name: _canonical(getattr(obj, f.name)) for f in fields(obj)}
    if isinstance(obj, (datetime, date)):
        return obj.isoformat()
    if isinstance(obj, Mapping):
        return {str(k): _canonical(v) for k, v in sorted(obj.items(), key=lambda kv: str(kv[0]))}
    if isinstance(obj, (list, tuple)):
        return [_canonical(v) for v in obj]
    if isinstance(obj, (set, frozenset)):
        return sorted(_canonical(v) for v in obj)
    if isinstance(obj, (str, int, float, bool)) or obj is None:
        return obj
    return str(obj)


def content_digest(payload: Any) -> str:
    """content-addressed digest。同一份內容永遠得到同一個 digest。"""
    blob = json.dumps(_canonical(payload), ensure_ascii=False, sort_keys=True,
                      separators=(",", ":")).encode("utf-8")
    return "sha256:" + hashlib.sha256(blob).hexdigest()


def _nonempty(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ContractViolation(f"{label} 必須是非空字串")
    return value


# ---------------------------------------------------------------------------
# 1. EvidenceRef — 跨層 provenance 的唯一載體
# ---------------------------------------------------------------------------

EvidenceKind = Literal[
    "graph_claim", "graph_assertion", "graph_edge", "source_doc",
    "engine_c_observation", "engine_c_snapshot", "market_series", "external_document",
]

#: `EvidenceRef.kind` 是 **contract**（刻意有限）不是 taxonomy——多一種 kind 代表
#: 多一條 provenance 路徑，必須有人設計。打開它是 bug，不是設定。
EVIDENCE_KINDS: frozenset[str] = frozenset(EvidenceKind.__args__)  # type: ignore[attr-defined]


@dataclass(frozen=True, slots=True)
class EvidenceRef:
    """一條可追溯的證據引用。

    ⚠ **五套證據強度欄位刻意並列，不得壓成單一 evidence score。**
    現況圖裡有五種語意不同的強度字彙（`evidence_tier` 文件類型可靠度／
    `demand_proof_level` 需求證實程度／`confidence` 關係存在信心／
    `evidence_class` 排序用等級／L8 的獨立 origin 計數），各有正當理由。
    壓成一個分數是 L12「一表兩義」的相反錯誤：把五種問題壓成一個答案，
    下游只能二選一，而每一邊都是錯的。

    ⚠ **三個時間欄位缺一不可（可以是 None，但不得省略欄位）。**
    `published_at`＝世界知道這件事的時間；`retrieved_at`＝我們抓到的時間；
    `recorded_at`＝寫進系統的時間。F-27 就是前兩者被壓成一個欄位造成的。
    """

    ref: str
    kind: str

    # provenance
    source_doc_id: str | None = None
    origin_entity: str | None = None
    origin_event: str | None = None
    url: str | None = None
    quote: str | None = None

    # 時間（point-in-time 的骨架）
    published_at: date | None = None
    retrieved_at: date | None = None
    recorded_at: datetime | None = None

    # 強度：五套並列
    evidence_tier: int | None = None
    demand_proof_level: str | None = None
    confidence: float | None = None
    evidence_class: str | None = None
    corroborating_origins: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        _nonempty(self.ref, "EvidenceRef.ref")
        if self.kind not in EVIDENCE_KINDS:
            raise ContractViolation(
                f"EvidenceRef.kind 未登記：{self.kind!r}；已知 {sorted(EVIDENCE_KINDS)}"
            )
        if self.evidence_tier is not None and self.evidence_tier not in (1, 2, 3, 4):
            raise ContractViolation(
                f"evidence_tier 必須是 1–4（1=strongest）：{self.evidence_tier!r}"
            )
        if self.confidence is not None and not 0.0 <= self.confidence <= 1.0:
            raise ContractViolation(f"confidence 必須落在 0..1：{self.confidence!r}")

    @property
    def is_dated(self) -> bool:
        """有沒有 `published_at`。⚠ 沒有**不等於**在 T 之前（L11-5）。"""
        return self.published_at is not None


@dataclass(frozen=True, slots=True)
class EvidenceSelection:
    """as-of 篩選的結果與**被排除的計數**。

    ⚠ 計數不是裝飾。INV-3（no silent drop）要求每個 filtering stage 都能回答
    input／accepted／filtered／reasons；沒有這三個數字，「as-of 之後證據變少了」
    與「本來就沒有證據」在下游同形（L13）。
    """

    kept: tuple[EvidenceRef, ...]
    excluded_future: tuple[EvidenceRef, ...] = ()
    excluded_undated: tuple[EvidenceRef, ...] = ()

    @property
    def input_count(self) -> int:
        return len(self.kept) + len(self.excluded_future) + len(self.excluded_undated)

    @property
    def accepted_count(self) -> int:
        return len(self.kept)

    @property
    def filtered_count(self) -> int:
        return len(self.excluded_future) + len(self.excluded_undated)

    def reasons(self) -> dict[str, int]:
        return {
            "published_after_as_of": len(self.excluded_future),
            "undated": len(self.excluded_undated),
        }


def select_point_in_time_evidence(
    refs: Sequence[EvidenceRef], *, as_of: date | None
) -> EvidenceSelection:
    """依 `as_of` 篩選證據。`as_of is None` 代表「當前視角」，不做篩選。

    **`published_at is None` 一律排除並計數**——「我找不到日期」不等於
    「它發生在 T 之前」（L11-5）。把未標日期的證據當成可用，等於讓回測看到未來。
    """
    if as_of is None:
        return EvidenceSelection(kept=tuple(refs))
    kept: list[EvidenceRef] = []
    future: list[EvidenceRef] = []
    undated: list[EvidenceRef] = []
    for ref in refs:
        if ref.published_at is None:
            undated.append(ref)
        elif ref.published_at > as_of:
            future.append(ref)
        else:
            kept.append(ref)
    return EvidenceSelection(tuple(kept), tuple(future), tuple(undated))


@dataclass(frozen=True, slots=True)
class EvidenceQuality:
    """一組證據**能撐多高**，以及為什麼。

    ⚠ 這是舊 `source_reliability` 軸的新家。它**不是** `AlphaSignal` 的第六個維度——
    「你憑什麼相信前面那些答案」不是一個投資問題，它是套在**所有**維度上的上限。

    - 舊語意：`weakest = min(五軸)`；`source_reliability` 最弱時它就是 weakest，
      而輸出只會說「證據不夠」，不會說「所以哪個投資維度看不清」。
    - 新語意：`effective = min(declared, ceiling)`，被壓下去的維度帶
      `downgrade_reason="evidence_quality_ceiling"`——**多回答了「什麼看不清」**。

    推導邏輯在 `alpha/evidence_quality.py`（型別住這裡，判斷住那裡）。
    """

    level: str
    independent_origins: int
    best_tier: int | None
    total_refs: int
    reason: str
    scale_version: str = "ordinal-v1"

    def __post_init__(self) -> None:
        from .levels import level_rank

        if level_rank(self.level) < 0:
            raise ContractViolation(f"EvidenceQuality.level 未登記：{self.level!r}")

    @property
    def ceiling(self) -> float:
        from .levels import level_to_ceiling

        return level_to_ceiling(self.level)

    def apply(self, declared: float) -> tuple[float, str | None]:
        """把上限套到宣告值上。回傳 `(effective, downgrade_reason)`。"""
        if declared <= self.ceiling:
            return declared, None
        return self.ceiling, "evidence_quality_ceiling"


# ---------------------------------------------------------------------------
# 2. Score / ComponentTrace / DisproofCondition / Catalyst
# ---------------------------------------------------------------------------

@dataclass(frozen=True, slots=True)
class ComponentTrace:
    """一個 score 的推導過程。**沒有 trace 的 score 不得存在。**"""

    trace_id: str
    rule_version: str
    inputs: Mapping[str, Any] = field(default_factory=dict)
    evidence_refs: tuple[EvidenceRef, ...] = ()
    note: str | None = None

    def __post_init__(self) -> None:
        _nonempty(self.trace_id, "ComponentTrace.trace_id")
        _nonempty(self.rule_version, "ComponentTrace.rule_version")


@dataclass(frozen=True, slots=True)
class Score:
    """一個維度的分數，**宣告值與生效值分開**。

    F-25：`_validate_assessment` 在引用不成立時把 ceiling 打成 0 卻**不動 level**，
    於是「宣告 corroborated 但引用不成立」的軸用 raw level 排序會被漏掉。
    這裡把那個隱含資訊顯性化——**排序一律用 `effective`**。
    """

    declared: float
    effective: float
    trace_id: str
    downgrade_reason: str | None = None

    def __post_init__(self) -> None:
        for name in ("declared", "effective"):
            value = getattr(self, name)
            if not isinstance(value, (int, float)) or isinstance(value, bool):
                raise ContractViolation(f"Score.{name} 必須是數值：{value!r}")
            if not 0.0 <= float(value) <= 1.0:
                raise ContractViolation(f"Score.{name} 必須落在 0..1：{value!r}")
        if self.effective > self.declared:
            raise ContractViolation(
                "Score.effective 不得高於 declared——生效值只會因證據不成立而下降"
            )
        if self.effective < self.declared and not self.downgrade_reason:
            raise ContractViolation(
                "effective < declared 時必須寫 downgrade_reason（因果不得被截斷，L12）"
            )
        _nonempty(self.trace_id, "Score.trace_id")


@dataclass(frozen=True, slots=True)
class DisproofCondition:
    """可證偽條件。**L7 三件套缺一即拒收。**

    L7 原話：「光是填 `disproof_condition` 不夠。欄位有填但沒有後續流程，
    等於貼了一個永遠不會響的火警警報。」所以核查頻率與 48 小時動作是**必填**。
    """

    condition: str
    check_frequency: str
    action_within_48h: str
    evidence_refs: tuple[EvidenceRef, ...] = ()
    #: **這條反證一旦成立，會推翻哪幾個 driver 的假設**（2026-09-20）。
    #:
    #: 值是 driver 名稱，可選帶 scope：`"revenue_growth"` 或
    #: `"revenue_growth[Datacenter & Communications]"`。
    #:
    #: ⚠ **為什麼是 driver 名稱而不是 `assumption_id`**（與 `Catalyst.resolves` 刻意不同）：
    #: ①2026-09-20 實測，63 個判斷檔裡 **60 檔（95%）的 disproof 散文已經逐字指名了 driver**
    #: （例 AXTI：「supersede `revenue_growth` 與 `operating_margin_delta` 兩筆假設」），
    #: 而 `Catalyst.resolves`（要 `oa_*` 雜湊）只有 4/106——**內容早就在，缺的是欄位**；
    #: ②`assumption_id` 會被 supersede 換掉，driver 名稱不會，所以連結不會因為改一次假設就斷。
    #: 解析到「當下生效的那一筆假設」是 deterministic 的查表，交給讀模型（L15：解析與權限分開）。
    #:
    #: ⚠ 空的＝**還沒有人寫**，不是「這條反證不推翻任何假設」。不設必填（沿用 `resolves`
    #: 的先例）：必填會讓 63 個既有判斷檔一次全部變成非法，而它們的內容其實是好的。
    invalidates: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        _nonempty(self.condition, "DisproofCondition.condition")
        _nonempty(self.check_frequency, "DisproofCondition.check_frequency（L7 核查頻率）")
        _nonempty(
            self.action_within_48h,
            "DisproofCondition.action_within_48h（L7 觸發後 48 小時內做什麼）",
        )
        # lazy import：`alpha.fundamental.contracts` 反過來 import 本模組，top-level 會循環。
        # ⚠ 封閉字彙必須被強制（L16-3）：自由字串卻決定去留，打錯不報錯、只是靜默沉底。
        from .fundamental.contracts import ASSUMPTION_DRIVERS

        for item in self.invalidates:
            name = str(item).split("[", 1)[0].strip()
            if name not in ASSUMPTION_DRIVERS:
                raise ContractViolation(
                    f"DisproofCondition.invalidates 只能是已登記的 driver，收到 {item!r}；"
                    f"已知 {sorted(ASSUMPTION_DRIVERS)}。"
                    "⚠ 這裡刻意不接受 assumption_id——id 會被 supersede 換掉，連結會斷")


@dataclass(frozen=True, slots=True)
class Catalyst:
    """會讓市場重新定價的具名事件。`kind` 是**封閉字彙**，權威在
    `config/catalyst_kinds.json`（taxonomy——世界會長出新品類，加一列即可）。"""

    kind: str
    description: str
    expected_at: date | None = None
    date_confidence: Literal["confirmed", "estimated", "unknown"] = "unknown"
    evidence_refs: tuple[EvidenceRef, ...] = ()
    #: V1（2026-09-15）：這個事件會**裁決哪幾條假設**（`oa_*`／`va_*` 的 assumption_id）。
    #: 沒指名＝這個催化劑只是日期與散文，算不進熟成度。存在與否由 read model 對 ledger 核對，不在這裡猜。
    resolves: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        from .vocabulary import catalyst_kinds, validate_kind

        _nonempty(self.kind, "Catalyst.kind")
        validate_kind(self.kind, catalyst_kinds(), "Catalyst.kind")
        _nonempty(self.description, "Catalyst.description")
        for item in self.resolves:
            if not isinstance(item, str) or not (item.startswith("oa_") or item.startswith("va_")):
                raise ValueError(f"Catalyst.resolves 只能是假設 id（oa_*／va_*），收到 {item!r}")


# ---------------------------------------------------------------------------
# 3. Snapshot 型別（每個欄位都是 X | None；None ＝ 不知道，不是 0）
# ---------------------------------------------------------------------------

FreshnessStatus = Literal["available", "stale", "missing", "quarantined"]


@dataclass(frozen=True, slots=True)
class FreshnessState:
    """一個 section 的新鮮度。沿用 Engine D 既有字彙，避免第二套狀態語言。"""

    as_of: date | None
    age_days: float | None
    status: str
    reason: str | None = None

    def __post_init__(self) -> None:
        if self.status not in ("available", "stale", "missing", "quarantined"):
            raise ContractViolation(f"FreshnessState.status 未登記：{self.status!r}")


@dataclass(frozen=True, slots=True)
class ScarcityInputs:
    """Q1 的結構輸入。全部來自 Engine A，全部帶 evidence。"""

    substitutability: int | None = None
    #: 撐住這個 substitutability 值的那段引文有沒有在談可替代性（Phase 6 Step 6.5；`query.sub_language` 的旗標，
    #: 贏得值的那一筆）。None＝沒有 sub 或沒核對——**不是 False**。**只印**：不進 Q1、不改值（只印不放閘，L14）。
    substitutability_quote_supported: bool | None = None
    sole_source: bool | None = None
    qualification_status: str | None = None
    qualification_lead_time_weeks: int | None = None
    dependency_depth: int | None = None
    demand_anchor: EntityId | None = None
    #: 這個錨（與 `dependency_depth`）是從哪裡走出來的（Phase 6 Step 6.7a；`query.bottleneck.ANCHOR_BASIS`）：
    #: `row`＝這條邊的瓶頸節點自己接得到、`company`＝節點走不到、退回從公司走。None＝沒有錨或 provider 沒給。**只印。**
    demand_anchor_basis: str | None = None
    evidence: tuple[EvidenceRef, ...] = ()


@dataclass(frozen=True, slots=True)
class FundamentalsSnapshot:
    gross_margin: float | None = None
    operating_margin: float | None = None
    #: **這兩個利潤率各自是哪一段期間**（2026-09-13）。provider 不宣告的話，
    #: 相鄰兩欄看起來同期而實際不是：`operating_margin` 是**最近一季或近四季、逐檔不同**
    #: （2026-12-03 POWL 是全年，failure log #184）、`gross_margin` 是**年度／TTM**
    #: （SSOT：`engine_c/etl_yfinance.py` 的兩個常數）。
    #: ⚠ 事發（2026-09-12）：research packet 的 `deterministic.fundamentals` 是 session 寫四軸
    #: 判斷前會讀到的那一份，而該輪九份判斷檔因此把單季寫成了 TTM（已逐檔更正）。
    #: **有值就一定有期間**；值缺席時期間也缺席（不得留一個孤零零的期間標籤）。
    operating_margin_period: str | None = None
    gross_margin_period: str | None = None
    revenue_ttm: float | None = None
    free_cash_flow_ttm: float | None = None
    cash_and_equivalents: float | None = None
    total_debt: float | None = None
    shares_outstanding: float | None = None
    segment_revenue_share: Mapping[str, float] | None = None
    #: **本快照金額欄位的幣別**（2026-09-13）＝報表幣別，與 `MarketSnapshot.quote_unit`
    #: （報價單位）不是同一件事。ADR 與跨市場掛牌的標的兩者不同，而 `total_debt`／
    #: `cash_and_equivalents`／`revenue_ttm` 跟著報表幣別走。
    #: ⚠ `None` ＝ 該列快照早於這個欄位；消費端必須把「未宣告」說出來，**不得當成相同**。
    financial_currency: str | None = None
    evidence: tuple[EvidenceRef, ...] = ()


def reporting_currency_for(fundamentals: Any, base_actuals: Any) -> str | None:
    """個股頁上**快照**金額（營收、FCF、現金、負債、營收共識）的幣別標籤——唯一 owner。

    先取快照自己宣告的 `financial_currency`；快照沒宣告時才由基期觀測宣告的 `currency` 補位。
    ⚠ 不得回退到報價幣別（`market_currency`）——那正是 2026-09-13 的 bug。⚠ 2026-10-05（failure log #23）：原本先取基期幣別，
    UMC／TSM 的基期是 20-F 的美元便利換算，套到新台幣的快照數上差 30 倍。
    2026-10-07（Phase 7 Step 7.0g-1）由 `briefing/alpha_view/builder.py` 抽出：資料檢查（`alpha/providers/data_checks.py`）
    驗的就是這張標籤，兩邊必須是同一個函式（L16）。答不出來回 None——呼叫端寫「未知」，不猜。
    """
    return (getattr(fundamentals, "financial_currency", None)
            or (getattr(base_actuals, "currency", None) if base_actuals is not None else None))


@dataclass(frozen=True, slots=True)
class MarketSnapshot:
    price: float | None = None
    bar_date: date | None = None
    price_kind: str | None = None
    #: **`price` 與 `market_cap` 的計價單位**（2026-09-19）——交易所**報價單位**，
    #: 可能是 minor unit（LSE 的 `GBp`、TASE 的 `ILA`、JSE 的 `ZAc`），與結算幣別差 100 倍。
    #: ⚠ 舊欄位叫 `currency`，它同時被讀成報價單位與結算幣別（L12 一表兩義的教科書實例，
    #: 2026-08-05 就因此讓 LSE 標的行情永遠 quarantine），而且**實測 16/16 從未被賦值**。
    #: 先分開再各自定規則：本欄是單位，`settlement_currency` 才是 ISO-4217 幣別。
    quote_unit: str | None = None
    #: **ISO-4217 結算幣別**（`GBp` → `GBP`）。跨標的比較必須先用它換算，
    #: 而換算需要 FX——**本 provider 刻意不做**（會變成 materialize 打外部）。
    #: 正規化的責任在需要比較的那一層（例：`scripts/alpha_screen_check.py`）。
    settlement_currency: str | None = None
    #: ⚠ **以 `quote_unit` 計，不是 USD、也不一定是 ISO 幣別。**
    #: 沒有 `quote_unit` 就**不得拿來跨標的比較**——IQE.L 裸值 56.8B（GBp）
    #: 換算後只有 0.57B（GBP），任何「市值上限 10B」的門檻都會把它當成超大型股擋掉，
    #: 而那正是 D11 最想找的那一類（2026-09-19 實測）。
    market_cap: float | None = None
    #: **市值缺席時的理由**（2026-09-13）。`market_cap = price × shares_outstanding`，
    #: 而快照股數錯了不會有任何東西報錯（倍數不受影響，只有「拿市值比較」時才現形）。
    #: 實測 3105.TWO：快照 80,825,000 vs 財報約 424,267 仟股，**差 5.25 倍**，
    #: packet 的 market_cap 也就差 5.25 倍。
    #: ⚠ 現在超出容忍帶時 `market_cap` 直接缺席並在這裡寫出理由——
    #: **靜默給一個錯 5 倍的數比缺席危險得多**（不補 0、不補錯的值）。
    market_cap_absence_reason: str | None = None
    evidence: tuple[EvidenceRef, ...] = ()


@dataclass(frozen=True, slots=True)
class ConsensusSnapshot:
    analyst_count: int | None = None
    target_mean: float | None = None
    forward_pe: float | None = None
    trailing_pe: float | None = None
    ev_revenue: float | None = None
    forward_eps: float | None = None
    #: 下一會計年度的營收共識（絕對值）。⚠ **以該標的的報表幣別計**——
    #: SK Hynix 是 534 兆（KRW）。只能比同一標的的時間序列，**不得跨標的比大小**。
    revenue_estimate_next_fy: float | None = None
    #: 同一份共識的成長率。**這一欄無單位，是唯一可跨標的比較的那個。**
    #: ⚠ 它是**營收**成長，而 `ValuationSnapshot.market_implied_growth` 是由
    #: `trailing_pe/forward_pe` 導出的 **EPS** 成長——**兩者不是同一個量，不得相減
    #: 當成 expectation gap**（差額裡混著利潤率變化）。要比必須同口徑。
    revenue_estimate_next_fy_growth: float | None = None
    estimate_revision_30d: float | None = None
    evidence: tuple[EvidenceRef, ...] = ()


@dataclass(frozen=True, slots=True)
class ValuationSnapshot:
    """由上面幾張表**導出**的隱含假設。它是計算結果，不是觀測。"""

    market_implied_growth: float | None = None
    market_implied_margin: float | None = None
    internal_implied_growth: float | None = None
    internal_implied_margin: float | None = None
    method: str | None = None
    evidence: tuple[EvidenceRef, ...] = ()


@dataclass(frozen=True, slots=True)
class StructuralContext:
    """`GraphResearchProvider` 回傳的公司結構切片。"""

    company_id: CompanyId | None
    edges: tuple[Mapping[str, Any], ...] = ()
    claims: tuple[Mapping[str, Any], ...] = ()
    counter_paths: tuple[Mapping[str, Any], ...] = ()
    evidence: tuple[EvidenceRef, ...] = ()


# ---------------------------------------------------------------------------
# 4. RankedList — 截斷集合不得被當成全集（F-20）
# ---------------------------------------------------------------------------

@dataclass(frozen=True, slots=True)
class OrderingRule:
    """具名、版本化的排序鍵順序。

    ⚠ 換排序規則前必須能回答「現有 N 筆 signal 有幾筆排序會變」（L14）。
    把規則變成一個有名字的物件，就是為了讓那個問題問得出來。
    """

    name: str
    version: str
    keys: tuple[str, ...]

    def __post_init__(self) -> None:
        _nonempty(self.name, "OrderingRule.name")
        _nonempty(self.version, "OrderingRule.version")
        if not self.keys:
            raise ContractViolation("OrderingRule.keys 不得為空")


@dataclass(frozen=True, slots=True)
class RankedList(Generic[T]):
    """排序結果。**同時帶截斷後的 rows 與截斷前的完整 id 集合。**

    F-20 實測：ranking DTO 只帶前 `limit` 名，於是直接比對把**排 11 名之後的公司
    誤判成「不在排序裡」**。修法不是叫人記得，是讓型別本身帶著正確的東西——
    成員判斷只能經 `contains()`／`in`，而它讀的是 `full_ids`。
    """

    rows: tuple[T, ...]
    row_ids: tuple[str, ...]
    full_ids: tuple[str, ...]
    ordering_rule: OrderingRule
    truncated_at: int | None = None

    def __post_init__(self) -> None:
        if len(self.rows) != len(self.row_ids):
            raise ContractViolation("rows 與 row_ids 長度必須相同")
        missing = set(self.row_ids) - set(self.full_ids)
        if missing:
            raise ContractViolation(f"row_ids 必須是 full_ids 的子集；多出：{sorted(missing)}")

    @property
    def is_truncated(self) -> bool:
        return len(self.row_ids) < len(self.full_ids)

    def contains(self, identifier: Any) -> bool:
        """成員判斷——**讀 `full_ids`，不讀 `rows`**。"""
        return str(identifier) in set(self.full_ids)

    def __contains__(self, identifier: Any) -> bool:
        return self.contains(identifier)

    def __len__(self) -> int:
        return len(self.rows)

    def __iter__(self):
        return iter(self.rows)


# ---------------------------------------------------------------------------
# 5. ResearchContext — 形成觀點時看到什麼（⚠ 不是 DecisionContext）
# ---------------------------------------------------------------------------

@dataclass(frozen=True, slots=True)
class ResearchContext:
    """研究工作區的 point-in-time 凍結。

    ⚠ **`ResearchContext` ≠ `DecisionContext`，兩者不得合併。**
    前者可重算（研究可以重跑）、無 authority；後者 append-only、是稽核責任的載體。
    合併的具體災難：research 一天跑十次都會建 context，若共用同一張表，
    Decision Store 會從「268 筆有責任的決策紀錄」變成「幾千筆研究草稿裡混著 268 筆決策」，
    而**兩者都是 append-only 拿不回來**（L10）。

    銜接方式是 `AlphaSignal.research_context_digest` ——引用，不複製。
    """

    ticker: Ticker
    company_id: CompanyId | None
    as_of: date | None

    graph: StructuralContext
    structural: ScarcityInputs
    fundamentals: FundamentalsSnapshot
    market: MarketSnapshot
    consensus: ConsensusSnapshot
    valuation: ValuationSnapshot
    catalysts: tuple[Catalyst, ...] = ()

    evidence_selection: EvidenceSelection = field(
        default_factory=lambda: EvidenceSelection(kept=())
    )
    freshness: Mapping[str, FreshnessState] = field(default_factory=dict)
    source_versions: Mapping[str, str] = field(default_factory=dict)
    digest: str = ""

    def __post_init__(self) -> None:
        if self.as_of is not None:
            late = [r for r in self.evidence_selection.kept
                    if r.published_at is None or r.published_at > self.as_of]
            if late:
                raise ContractViolation(
                    "as-of 模式下 kept evidence 不得含未標日期或晚於 as_of 的引用："
                    f"{[r.ref for r in late][:3]}"
                )
        if not self.digest:
            object.__setattr__(self, "digest", content_digest(self._digest_payload()))

    def _digest_payload(self) -> Mapping[str, Any]:
        return {
            "ticker": str(self.ticker),
            "company_id": str(self.company_id) if self.company_id else None,
            "as_of": self.as_of.isoformat() if self.as_of else None,
            "graph": _canonical(self.graph),
            "structural": _canonical(self.structural),
            "fundamentals": _canonical(self.fundamentals),
            "market": _canonical(self.market),
            "consensus": _canonical(self.consensus),
            "valuation": _canonical(self.valuation),
            "catalysts": _canonical(self.catalysts),
            "evidence": sorted(r.ref for r in self.evidence_selection.kept),
            "source_versions": _canonical(self.source_versions),
        }

    @property
    def evidence_refs(self) -> tuple[EvidenceRef, ...]:
        return self.evidence_selection.kept


# ---------------------------------------------------------------------------
# 6. AlphaSignal — research view，不是 position
# ---------------------------------------------------------------------------

#: 五個維度的宣告次序。**同時是 `ordering_key` 的 tie-break 次序來源**，
#: 所以改動它等於改排序規則，必須連 `DEFAULT_ORDERING_RULE.version` 一起改。
AXES: tuple[str, ...] = (
    "structural",          # Q1 Structural Scarcity
    "value_capture",       # Q2 Economic Value Capture
    "earnings_exposure",   # Q3 Earnings / FCF Exposure
    "expectation_gap",     # Q4 Expectation Gap
    "catalyst",            # Q5 Catalyst
)

#: tie-break 次序：先問「市場是不是錯了」（Q4），再問「這個結構有多硬」（Q1），
#: 再問「什麼時候會被重新定價」（Q5），最後才是 Q2／Q3。
#: ⚠ 這個順序是一個**可否證的研究判斷**，不是自然法則——換它要能答出幾筆排序會變。
_TIEBREAK: tuple[str, ...] = (
    "expectation_gap", "structural", "catalyst", "value_capture", "earnings_exposure",
)

DEFAULT_ORDERING_RULE = OrderingRule(
    name="weakest_then_gap_first",
    version="v1",
    keys=("incomplete", "weakest_effective") + _TIEBREAK + ("ticker",),
)

#: 出現在 `AlphaSignal` 欄位名裡即視為部位語意——**research view 不得攜帶部位**。
#:
#: ⚠ **`exposure` 刻意不在列上。** 第一版放了它，結果 import 時直接攔下
#: `earnings_exposure_score`——那是 Q3 的研究維度，不是部位。這是 L15 的現場實例：
#: **gate 攔下的若是格式而不是風險，該修的是它問問題的方式。**
#: `nav` 已經涵蓋真正的部位用法（`nav_exposure`），而 `earnings_exposure`／
#: `revenue_exposure` 是完全正當的研究詞彙。名單只留**無歧義**的 token。
FORBIDDEN_POSITION_TOKENS: frozenset[str] = frozenset(
    {"weight", "shares", "nav", "size", "position", "notional", "quantity",
     "allocation", "sizing", "lot", "portfolio", "capital"}
)

#: 單一綜合分數的欄位名。**加權總分有補償性**——2026-08-21 實測 pq1 排序
#: `tier 4.0 + holdings 4.0 + thesis 4.0 = 12.0`，三個各自成立的弱理由相加就壓過
#: 真正的資本承諾事件；改成字典序後「只是信心／無內容」由 3 → 0。
#: 五個 score 有完全相同的形狀，所以套用同一個結論。
FORBIDDEN_COMPOSITE_FIELDS: frozenset[str] = frozenset(
    {"value", "alpha", "score", "composite", "composite_score", "total", "total_score",
     "rank_score", "overall"}
)


def assert_alpha_signal_shape(cls: type) -> None:
    """在 import 時強制「無部位欄位、無 scalar 總分」。

    ⚠ 這不是可選的 lint——它在模組載入時就跑。加一個 `weight: float` 或
    `value: float` 欄位會讓 `import alpha` 直接失敗，而不是等某個測試哪天想起來。
    """
    for f in fields(cls):
        parts = set(f.name.lower().split("_"))
        banned = parts & FORBIDDEN_POSITION_TOKENS
        if banned:
            raise ContractViolation(
                f"{cls.__name__}.{f.name} 帶部位語意 {sorted(banned)}；"
                "AlphaSignal 是 research view，部位由 portfolio/ 決定"
            )
        if f.name.lower() in FORBIDDEN_COMPOSITE_FIELDS:
            raise ContractViolation(
                f"{cls.__name__}.{f.name} 是單一綜合分數；加權總分有補償性"
                "（2026-08-21 pq1 實測），排序請用 ordering_key()"
            )


def _rank_component(score: Score | None) -> float:
    """排序用的分量。**`None` 與 `0.0` 產生不同的鍵。**

    `None`＝不知道 → `math.inf`（比任何實際分數都差，但不是 0）；
    `0.0`＝我判斷它很弱 → `-0.0`。把 `None` 當 0 會讓「沒研究」看起來像「研究過但很弱」。
    """
    if score is None:
        return math.inf
    return -float(score.effective)


@dataclass(frozen=True, slots=True)
class AlphaSignal:
    """一個標的在某個 `as_of` 的研究觀點。

    ⚠ **`AlphaSignal` != Position。** 它沒有、也永遠不會有部位欄位；
    ⚠ **v1 沒有 scalar `value`／`alpha`。** 排序由 `ordering_key()` 的字典序產生。
    兩條都由 `assert_alpha_signal_shape` 在 import 時強制。
    """

    ticker: Ticker
    company_id: CompanyId | None
    as_of: date

    structural_score: Score | None
    value_capture_score: Score | None
    earnings_exposure_score: Score | None
    expectation_gap_score: Score | None
    catalyst_score: Score | None

    direction: Literal["long", "short", "neutral"]
    confidence: float
    #: **多久會被驗證**（「2-4 quarters」）。⚠ 它**不是**「倍率在哪一年實現」——
    #: 2026-09-19 實測 63 檔全部落在「1 quarter」到「4-8 quarters」，最長兩年，
    #: 而 COHR 的 thesis 講的是 FY28。**兩件事被讀成同一件**（L12）：
    #: 前者測的是催化劑的節奏，後者測的是倍率的射程——後者的欄位 `multiple_horizon` 已於
    #: 2026-09-23（Phase 0 Step 0b.2）隨多年反向橋退役；「允不允許翻倍」改由讀圖回答（Phase 2）。
    expected_horizon: str

    thesis: str
    variant_view: str
    bull_case: str
    base_case: str
    bear_case: str

    disproof_conditions: tuple[DisproofCondition, ...]
    catalysts: tuple[Catalyst, ...] = ()
    risks: tuple[str, ...] = ()
    # ⚠ 2026-09-23（Phase 0 Step 0b.2）：`multiple_horizon`（倍率在哪一年實現，2026-09-19 Phase 7 Step 7.2）
    # 隨多年反向橋退役。判斷檔裡已寫的值留著（L10），只是 `compose_signal` 不再讀它。
    evidence_quality: EvidenceQuality | None = None
    evidence_refs: tuple[EvidenceRef, ...] = ()
    model_components: Mapping[str, ComponentTrace] = field(default_factory=dict)
    research_context_digest: str = ""
    ordering_rule: OrderingRule = DEFAULT_ORDERING_RULE
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not 0.0 <= self.confidence <= 1.0:
            raise ContractViolation(f"confidence 必須落在 0..1：{self.confidence!r}")
        if not self.disproof_conditions:
            raise ContractViolation(
                "disproof_conditions 不得為空——可證偽是一等公民（L7／schema §3）"
            )
        for axis in AXES:
            score = self.score_for(axis)
            if score is None:
                continue
            if score.trace_id not in self.model_components:
                raise ContractViolation(
                    f"{axis}_score 的 trace_id={score.trace_id!r} 不在 model_components——"
                    "算不出來就不出分數，不是出一個沒有推導過程的分數"
                )
            trace = self.model_components[score.trace_id]
            if not trace.evidence_refs:
                raise ContractViolation(
                    f"{axis}_score 的 trace 沒有任何 EvidenceRef——"
                    "所有重要 conclusion 必須可回溯至 evidence（INV-6）"
                )
            # ⚠ **這裡刻意不做全域 ceiling 檢查。**
            #
            # 上限是**逐軸**的：「這組證據能撐多高」的「這組」是**該軸自己引用的
            # 那組**（`session_assessor.compose_signal` 與 `context.structural_score`
            # 各自呼叫 `quality.apply()`）。曾經有一版在這裡用 context-wide 的品質
            # 檢查所有軸，結果是**一個弱軸把好軸一起拖下水**——引用了外部印證邊的
            # value_capture 被行情快照的 origin 拉到 0。
            #
            # 上限確實生效的證據留在 `Score.downgrade_reason`（`evidence_quality_ceiling`），
            # 那是逐軸的、可稽核的。`self.evidence_quality` 只是**整體摘要**，
            # 不是任何軸的閘門——把它當閘門就是同一個表示承載兩種語意（L12）。
            if (score.downgrade_reason
                    and "evidence_quality_ceiling" in score.downgrade_reason
                    and score.effective >= score.declared):
                raise ContractViolation(
                    f"{axis}_score 宣稱被證據上限壓過，但 effective 未低於 declared——"
                    "降級理由與數值不一致（L12：因果不得被截斷）"
                )

    # ---- 讀取 -------------------------------------------------------------
    def score_for(self, axis: str) -> Score | None:
        if axis not in AXES:
            raise ContractViolation(f"未知維度：{axis!r}；已知 {AXES}")
        return getattr(self, f"{axis}_score")

    @property
    def is_incomplete(self) -> bool:
        """任一維度為 `None` 即 incomplete——**不得靜默當成 0 參與比較**。"""
        return any(self.score_for(axis) is None for axis in AXES)

    @property
    def known_axes(self) -> tuple[str, ...]:
        return tuple(a for a in AXES if self.score_for(a) is not None)

    @property
    def weakest(self) -> str | None:
        """證據最弱的維度——**也是「該補什麼」**。全 None 時回 None。"""
        known = self.known_axes
        if not known:
            return None
        return min(known, key=lambda a: (self.score_for(a).effective, AXES.index(a)))  # type: ignore[union-attr]

    def ordering_key(self) -> tuple:
        """排序鍵（**升冪排序即為最佳在前**）。

        ⚠ **不做加權總分。** 鍵的順序是：
        `incomplete` → `weakest`（max-min）→ Q4 → Q1 → Q5 → Q2 → Q3 → ticker。
        字典序結構上沒有補償性；加權總分結構上有——一個弱維度無法被另外四個補回來。
        """
        weakest = self.weakest
        weakest_component = (
            math.inf if weakest is None else -float(self.score_for(weakest).effective)  # type: ignore[union-attr]
        )
        return (
            1 if self.is_incomplete else 0,
            weakest_component,
            *(_rank_component(self.score_for(axis)) for axis in _TIEBREAK),
            str(self.ticker),
        )


assert_alpha_signal_shape(AlphaSignal)


# ---------------------------------------------------------------------------
# 7. AlphaModel — 研究模型的唯一介面
# ---------------------------------------------------------------------------

@runtime_checkable
class AlphaModel(Protocol):
    """研究模型。**不負責 position sizing、leverage、portfolio constraints、execution。**"""

    name: str
    version: str

    def predict(
        self, ticker: Ticker, as_of: date, context: ResearchContext
    ) -> AlphaSignal: ...
