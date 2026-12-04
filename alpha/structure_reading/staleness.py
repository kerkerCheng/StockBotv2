"""讀圖 staleness 的**分級**（2026-09-17 Q5，設計見 `docs/brainstorms/2026-09-17-structural-reading-layer.md` §6b）。

## 為什麼要分級而不是 binary

⚠ **binary 的 stale 會恆亮**，而恆亮＝零鑑別力（L14-4），還會訓練人忽略它。
分級的判準只有一個：**這個變化會不會改變 A／B 的讀法？**

| 變了什麼 | 會不會翻轉 A/B | 等級 |
|---|---|---|
| 供給側多／少一家，或某家 sub 變了 | 很可能（分布是 B 的核心判準） | `high` |
| 需求側 sub 變了 | 很可能（這是「繞不繞得過」） | `high` |
| 下一層變了 | 可能（會改變「更卡的在哪一層」） | `normal` |
| 反向路徑新增或消失 | 可能，**而且它本來就是 disproof 的來源** | `normal`（另標 `disproof`） |
| 只有 evidence 等級變 | 不改變結構，改變的是可下注性 | `low` |
| 需求錨鏈變了（走得到↔走不到，或換到另一筆錢） | 可能（「有沒有人花錢」是讀法的前提） | `normal`（`anchor`） |
| 需求錨鏈變了、錢沒變（換名或換路；兩條鏈都走得到錨、新舊兩個錨掛同一組需求序列；failure log #190） | 不會——走不走得到錢、是哪一筆錢都沒變 | `low`（`anchor_same_money`） |
| **插槽讀圖**的供貨邊 evidence **跨級**變（v3） | 會——客戶或第三方第一次具名就是插槽賭注的確認或推翻 | `high`（`supply_evidence`） |
| **插槽讀圖**的供貨邊 evidence **同級互換**（rank 相同，例：待判定 ↔ 媒體轉述） | 不會——證據強度沒變，只是換了標籤 | `low`（`evidence`，detail 註「同級互換」） |

⚠ 「同級」由 rank 判，rank 只有一個 owner（`query.bottleneck.EVIDENCE_RANK`）：本模組不得 import `query`
（`tests/test_layer_separation.py`），所以由呼叫端以 `evidence_rank=` 注入，**沒有預設**——不在這裡抄一份 rank
（抄的那份會在下一次加等級時靜默過時，L16）。rank 表查不到的標籤照**跨級**算（寧可多叫一次重讀）並在 detail 說出來。
事發（2026-10-01 Phase 4 Step 4.3）：把待判定拆出媒體轉述（同級）讓 `prod:supernova` 的插槽讀圖被標成 stale high、
進了重讀佇列，而那條供貨邊的證據強度一個位元都沒變（Phase 6 Step 6.1）。

## `documents` 為什麼不在上表裡

因為它**在更上游就被擋掉了**：`query/structure.py::EdgeView.key()` 不含 `documents`，
所以多讀一份文件不會改變 `result_digest`，這一層根本收不到那種變化。
這是刻意的——`documents` 是研究量的函數（`AGENTS.md` 明列「會隨我們多讀一份文件而單調上升」
的指標），讓它觸發重讀等於讓「我們讀得多」自己製造工作。

## ⚠ 為什麼「供給側多一家」可以觸發，`documents` 不行

`AGENTS.md` 把**同一 chokepoint 的供應商計數**與 `documents` 計數並列為「會隨我們多讀一份文件
而單調上升」的指標，兩者都**不得單獨用作瓶頸性證據**。這一層沒有違反它，但差別要講清楚：

- 這裡用供應商增減做的是 **staleness 偵測**（「我那份判讀還能不能用」），
  **不是瓶頸性證據**（「這個位置卡不卡」）。後者仍然只由 `structure_table()` 的逐邊事實回答。
- 而且**多一家供應商本來就會改變 B 型賭注的結論**——供給側分布正是「量的賭注」的判準，
  那一家是世界上新出現的、還是我們今天才讀到的，對「我該不該重看這份判讀」都一樣。
- `documents` 不同：多一份文件支持**同一條邊**，結構一個位元都沒動。所以它被擋在 digest 之外。

判準一句話：**改變「邊的集合或邊的值」的才觸發；只改變「我們有多少份佐證」的不觸發。**

## 這一層不做的事

- **不重跑圖查詢**：`build_structure()` 的結果由呼叫端給，本模組是純函式。
- **不自動重新推理**：重讀是研究，只在互動 session 做（D12）。這裡只產生「誰該被重讀」。
- **不寫任何 authority**。
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any, Iterable, Mapping, Sequence

#: 一份讀圖紀錄相對於**現在的圖**是什麼狀態。封閉字彙。
#: ⚠ `expired` 與 `stale` 不得壓成一格：前者是「時間到了該重看」，後者是「圖真的變了」。
#: 一份可以同時兩者皆是——那時回 `expired`，因為它更該優先處理。
READING_STATUSES: Mapping[str, str] = {
    "current": "與圖一致，且未到期",
    "stale": "圖變了，且變化分級後仍可能改變 A/B 讀法",
    "stale_low": "圖變了，但只有 evidence 等級——記錄，不優先",
    "expired": "到期未重讀（INV-2：每個等待都必須有到期）",
}

#: 變化的種類。封閉字彙——**每一種都要說得出它為什麼會（或不會）翻轉 A/B**。
CHANGE_KINDS: Mapping[str, tuple[str, str]] = {
    "supply_added": ("high", "供給側多了一家——分布是 B（量的賭注）的核心判準"),
    "supply_removed": ("high", "供給側少了一家——分布變了"),
    "supply_substitutability": ("high", "供給側某家的 substitutability 變了"),
    "demand_substitutability": ("high", "需求側 substitutability 變了——這是「繞不繞得過」"),
    "demand_edges": ("high", "需求側的邊增減——誰需要它變了"),
    "next_layer": ("normal", "下一層變了——更卡的可能換了一層"),
    "counter_path": ("normal", "反向路徑新增——它本來就是 disproof 的來源"),
    # 對稱面（Phase 2 Step 2.5 實測，L17-3）：替代路線少一條是反證的反方向，不得與「新增」共用一個 kind——
    # 共用時 `mat:inp_substrate` 在 Step 2.2 移出 constrained_by 後被標成「同時是 disproof 觸發」，心跳照數。
    "counter_path_removed": ("normal", "反向路徑消失——替代路線少了一條，不是反證觸發"),
    "anchor": ("normal", "需求錨可達性變了——走不走得到有人花錢的地方"),
    # failure log #190（使用者 2026-12-04「190 ①」：只換錨名、錢沒變算低級）：`anchor` 的說明是可達性，比的卻是整條鏈——
    # 錨名更正會讓 34 份讀圖 stale、可開 47→24。同一刀還有 6 份是錨不變、只換了路（舊路經方向寫反的邊），錢一樣沒變，
    # 所以判準寫成「兩條鏈都走得到錨、新舊兩個錨掛同一組需求序列」，換名與換路都算。
    "anchor_same_money": ("low", "需求錨鏈變了、錢沒變——換名或換路，新舊兩個錨掛同一組需求序列；記錄，不進該重讀"),
    "evidence": ("low", "只有 evidence 等級變（或插槽供貨邊的同級互換）——不改變結構，改變的是可下注性"),
    # v3（Phase 2 Step 2.4）：插槽讀圖的供貨邊證據變動是高等級。插槽賭的是「客戶的這一格指定了誰」，
    # 客戶或第三方第一次具名（evidence 由自報升成外部印證）本身就是確認或推翻事件；層讀圖的分級一字不動。
    # Phase 6 Step 6.1：只有**跨級**（rank 不同）才是；同級互換走 `evidence`（low）。
    "supply_evidence": ("high", "插槽的供貨邊證據等級跨級變了——客戶或第三方第一次具名，是插槽賭注的確認或推翻事件"),
    # 批次二 E3（failure log #87）：供給側收 supplies_to 卻不收 develops（L17 第三問：對稱面）——新增一家開發者＝供給側變化。
    "developer_added": ("high", "多了一家開發者或一個變體（develops／is_variant_of）——供給側變化"),
    "developer_removed": ("high", "少了一家開發者或一個變體——供給側變化"),
    "developer_attr": ("normal", "開發者那條邊的屬性變了"),
}

#: 哪些變化**同時**是既有 disproof 機制的觸發來源（§6b ④）。
#: ⚠ 這裡只標記；**不自動寫進任何 thesis**——thesis mutation 是四個人工 gate 之一。
#: ⚠ 2026-10-21 批次二 E11（failure log #68）：`supply_added` 拿掉——[751] Freiberger、[760] 雲南鍺業都是列舉補齊，
#: 卻觸發 InP 基板讀圖反證①；家數會隨我們多讀一份文件單調上升（AGENTS「已知會失焦的指標」）。補償控制（L15）：
#: 它仍是 high、仍讓讀圖該重讀；讀到真的新進者由人照讀圖反證處置。
DISPROOF_KINDS: frozenset[str] = frozenset({"counter_path"})

_ANGLE_TO_KINDS: Mapping[str, tuple[str, str]] = {
    # 角度 → (成員增減用哪個 kind, 屬性變動用哪個 kind)
    "supply_side": ("supply_added", "supply_substitutability"),
    "demand_side": ("demand_edges", "demand_substitutability"),
    "next_layer": ("next_layer", "next_layer"),
    "counter_path": ("counter_path", "counter_path"),
    "developers": ("developer_added", "developer_attr"),
}
#: E3 升版前寫的讀圖快照沒有這一類（`ANGLE_KEYS` 加了之後才有）。
DEVELOPERS_ANGLE = "developers"

#: 邊的 key 在快照裡的欄位順序（與 `structure_reading_record` 寫入時一致）。
_SRC, _REL, _DST, _SUB, _SOLE, _QUAL, _EVID = range(7)


@dataclass(frozen=True)
class StructureChange:
    angle: str
    kind: str
    detail: str

    @property
    def grade(self) -> str:
        return CHANGE_KINDS[self.kind][0]

    @property
    def is_disproof_trigger(self) -> bool:
        return self.kind in DISPROOF_KINDS

    def as_dict(self) -> dict[str, Any]:
        return {"angle": self.angle, "kind": self.kind, "grade": self.grade,
                "detail": self.detail, "disproof_trigger": self.is_disproof_trigger}


def _identity(row: Sequence[Any]) -> tuple[str, str, str]:
    return (str(row[_SRC]), str(row[_REL]), str(row[_DST]))


def _rows_by_identity(rows: Iterable[Sequence[Any]]) -> dict[tuple[str, str, str], list[Any]]:
    return {_identity(r): list(r) for r in rows}


def _evidence_change(angle: str, label: str, before: Any, after: Any, *, unit: str,
                     evidence_rank: Mapping[str, int]) -> StructureChange:
    """一條邊只有 evidence 變了：層讀圖一律 low；插槽的供給側跨級才 high、同級互換 low（Phase 6 Step 6.1）。"""
    detail = f"{label} 的 evidence：{before} → {after}"
    if not (unit == "socket" and angle == "supply_side"):
        return StructureChange(angle, "evidence", detail)
    rank_before, rank_after = evidence_rank.get(str(before)), evidence_rank.get(str(after))
    if rank_before is None or rank_after is None:
        # 查不到 rank＝分不出是不是同級：照跨級算（多叫一次重讀），並說出來——不靜默當成同級（INV-3）
        return StructureChange(angle, "supply_evidence", detail + "（等級不在 rank 表，照跨級算）")
    if rank_before == rank_after:
        return StructureChange(angle, "evidence", detail + "（同級互換：證據強度沒變，只是換了標籤）")
    return StructureChange(angle, "supply_evidence", detail)


def _angle_changes(angle: str, before: Iterable[Sequence[Any]], after: Iterable[Sequence[Any]],
                   *, unit: str = "layer", evidence_rank: Mapping[str, int],
                   evidence_splits: Mapping[str, str] | None = None) -> list[StructureChange]:
    member_kind, attr_kind = _ANGLE_TO_KINDS[angle]
    old = _rows_by_identity(before)
    new = _rows_by_identity(after)
    changes: list[StructureChange] = []

    added = [k for k in new if k not in old]
    removed = [k for k in old if k not in new]
    if added:
        changes.append(StructureChange(angle, member_kind,
                                       f"新增 {len(added)} 條：" + "、".join(f"{s}→{d}" for s, _r, d in added[:3])))
    if removed:
        kind = {"supply_side": "supply_removed", "counter_path": "counter_path_removed",
                "developers": "developer_removed"}.get(angle, member_kind)
        changes.append(StructureChange(angle, kind,
                                       f"消失 {len(removed)} 條：" + "、".join(f"{s}→{d}" for s, _r, d in removed[:3])))

    for key in (k for k in new if k in old):
        before_row, after_row = old[key], new[key]
        label = f"{key[0]}→{key[2]}"
        # substitutability／sole_source／qualification 都是結構屬性，走同一個 kind；
        # evidence 單獨一級——它改變的是「可不可以下注」，不是「結構長什麼樣」。
        for index, name in ((_SUB, "substitutability"), (_SOLE, "sole_source"), (_QUAL, "qualification_status")):
            if before_row[index] != after_row[index]:
                changes.append(StructureChange(
                    angle, attr_kind, f"{label} 的 {name}：{before_row[index]} → {after_row[index]}"))
        if _split(before_row[_EVID], evidence_splits) != _split(after_row[_EVID], evidence_splits):
            changes.append(_evidence_change(angle, label, before_row[_EVID], after_row[_EVID], unit=unit,
                                            evidence_rank=evidence_rank))
    return changes


def _split(evidence: Any, splits: Mapping[str, str] | None) -> Any:
    """只拆標籤的格換回它拆出來的那一格（批次二 E9；`query.bottleneck.EVIDENCE_LABEL_SPLITS`，呼叫端注入）。"""
    return (splits or {}).get(str(evidence), evidence)


def _split_relabels(before_angles: Mapping[str, Sequence[Sequence[Any]]], after_structure: Mapping[str, Any],
                    splits: Mapping[str, str] | None) -> int:
    """同一條邊、證據字串不同、換回舊格後相同的條數——「只拆標籤」造成的 digest 差異（E9）。"""
    if not splits:
        return 0
    count = 0
    after_angles = after_structure.get("angles") or {}
    for angle in _ANGLE_TO_KINDS:
        old = _rows_by_identity(before_angles.get(angle) or ())
        for e in after_angles.get(angle, ()):
            key = (str(e.get("src")), str(e.get("relation")), str(e.get("dst")))
            if key in old and old[key][_EVID] != e.get("evidence") \
                    and _split(old[key][_EVID], splits) == _split(e.get("evidence"), splits):
                count += 1
    return count


def grade_changes(before_angles: Mapping[str, Sequence[Sequence[Any]]],
                  after_structure: Mapping[str, Any],
                  *, before_anchor: Sequence[str] | None = None, unit: str,
                  evidence_rank: Mapping[str, int],
                  evidence_splits: Mapping[str, str] | None = None,
                  anchor_series: Mapping[str, Sequence[str]] | None = None) -> list[StructureChange]:
    """快照 vs 現在的圖 → 逐項分級的變化清單。**純函式，不查圖。**

    `after_structure` 吃 `query.structure.StructureView.as_dict()`。
    `unit` 沒有預設（v3）：同一個變化對層與插槽的意義不同——插槽的供貨邊證據**跨級**變動是高等級。
    `evidence_rank` 沒有預設（Phase 6 Step 6.1）：`query.bottleneck.EVIDENCE_RANK`，由呼叫端注入（本模組不 import `query`）。
    """
    after_angles = after_structure.get("angles") or {}
    changes: list[StructureChange] = []
    for angle in _ANGLE_TO_KINDS:
        after_rows = [
            [str(e.get("src")), str(e.get("relation")), str(e.get("dst")),
             e.get("substitutability"), e.get("sole_source"),
             e.get("qualification_status"), e.get("evidence")]
            for e in after_angles.get(angle, ())
        ]
        changes += _angle_changes(angle, before_angles.get(angle) or (), after_rows, unit=unit,
                                  evidence_rank=evidence_rank, evidence_splits=evidence_splits)

    after_anchor = list(after_structure.get("anchor_chain") or [])
    if list(before_anchor or []) != after_anchor:
        kind = "anchor_same_money" if anchor_same_money(before_anchor or [], after_anchor, anchor_series) else "anchor"
        changes.append(StructureChange(
            "anchor", kind,
            f"需求錨鏈：{'→'.join(before_anchor or []) or '（走不到）'} ⇒ {'→'.join(after_anchor) or '（走不到）'}"))
    return changes


def anchor_same_money(before: Sequence[str], after: Sequence[str],
                      anchor_series: Mapping[str, Sequence[str]] | None) -> bool:
    """需求錨鏈變了、錢沒變（failure log #190）：兩條鏈都走得到錨，而且新舊兩個錨掛**同一組**需求序列
    （`config/demand_anchor_series.json` 的 `anchors`，呼叫端注入——本模組不讀 config）。換名（交換器 → AI 算力叢集建置）
    與換路（錨不變、中間經過的節點變了）都算：`anchor` 量的是可達性與哪一筆錢，兩者都沒變。
    沒注入、任一邊走不到、序列不同或沒有序列 → False（照舊 normal：多叫重讀，不少叫）。"""
    old, new = list(before), list(after)
    if not old or not new or not anchor_series:
        return False
    old_series, new_series = set(anchor_series.get(old[0]) or ()), set(anchor_series.get(new[0]) or ())
    return bool(old_series) and old_series == new_series


def canonical_snapshot(angles: Mapping[str, Sequence[Sequence[Any]]], anchor_chain: Sequence[str] | None,
                       aliases: Mapping[str, str]) -> tuple[dict[str, list[list[Any]]], list[str], list[str]]:
    """把讀圖快照裡的別名 id 換成 canonical（Phase 7 批次二 E4，failure log #75）。回 `(角度, 錨鏈, 換了名的 id)`。

    `aliases`＝{別名 id: canonical id}，由呼叫端從 `identity.entities`（已驗證：語意合併必帶核准收據）組好注入——
    本模組不讀設定檔（純函式）。"""
    renamed: set[str] = set()

    def canon(node: Any) -> str:
        text = str(node)
        target = aliases.get(text)
        if target and target != text:
            renamed.add(f"{text}→{target}")
            return target
        return text

    out = {angle: [[canon(r[_SRC]), r[_REL], canon(r[_DST]), *r[_SUB:]] for r in rows]
           for angle, rows in (angles or {}).items()}
    chain = [canon(n) for n in anchor_chain or ()]
    return out, chain, sorted(renamed)


def _developers_baseline(reading: Any, after_structure: Mapping[str, Any],
                         before_angles: dict[str, list[list[Any]]]) -> tuple[bool, int]:
    """E3 升版前寫的快照沒有開發者這一類：把「讀圖日當天或以前就取得」的開發者邊當成那份讀圖已經看得到的，
    只有**之後**才取得的算新增。回 `(是不是舊快照且這一類非空, 取得日不明的條數)`。

    取得日用 `first_retrieved`（我們最早何時取得引用它的文件），不用 `published_at`：舊文件、新入圖的那一種
    （[815] Nokia：published_at 空、retrieved_at 10-19）只有它分得出來。取得日不明的照「已在」算並計數（不靜默）。
    同一天取得又讀圖算「已在」（入圖後才讀圖是常態）。"""
    if DEVELOPERS_ANGLE in (reading.angles or {}):
        return False, 0
    rows = list((after_structure.get("angles") or {}).get(DEVELOPERS_ANGLE) or ())
    if not rows:
        return False, 0
    read_on = reading.created_on.isoformat()
    baseline, undated = [], 0
    for e in rows:
        seen = str(e.get("first_retrieved") or "")
        if not seen:
            undated += 1
        if not seen or seen <= read_on:
            baseline.append([str(e.get("src")), str(e.get("relation")), str(e.get("dst")), e.get("substitutability"),
                             e.get("sole_source"), e.get("qualification_status"), e.get("evidence")])
    before_angles[DEVELOPERS_ANGLE] = baseline
    return True, undated


def reading_status(reading: Any, after_structure: Mapping[str, Any] | None, *, today: date,
                   evidence_rank: Mapping[str, int], aliases: Mapping[str, str] | None = None,
                   evidence_splits: Mapping[str, str] | None = None,
                   anchor_series: Mapping[str, Sequence[str]] | None = None) -> dict[str, Any]:
    """一份讀圖紀錄現在是什麼狀態，以及**憑什麼**。

    `after_structure=None` ＝ 這次沒讀到圖（例如 Neo4j 沒開）：回 `None` 狀態並說明，
    **不得回 `current`**——「沒查」與「查過沒變」不得同形（L13-2）。
    `evidence_rank`：證據等級的 rank（唯一 owner `query.bottleneck.EVIDENCE_RANK`；呼叫端注入、沒有預設——見檔頭）。
    `aliases`（批次二 E4）：同義節點合併後舊快照裡的 id 換成 canonical 再比；換完沒有差異、只是有 id 換了名 →
    `current`＋`alias_only`（判讀不受影響：10-17 三筆合併讓 4 份讀圖換版、10 份敘事換騎，零判讀改變）。合併同時帶進
    真的新邊的照舊標——換名只拿掉「名字不同」這一種差異。
    `evidence_splits`（批次二 E9）：`query.bottleneck.EVIDENCE_LABEL_SPLITS`（呼叫端注入）——只拆標籤的證據格兩邊換回舊格再比；
    換完沒有差異、只是有證據標籤拆了格 → `current`＋`evidence_relabeled`。真的跨格變化（例：外部印證 → 關係人）照舊標。
    `anchor_series`（failure log #190）：需求錨 → 它掛的需求序列（`config/demand_anchor_series.json` 的 `anchors`，呼叫端注入）——
    需求錨鏈變了、錢沒變（換名或換路）記成 `anchor_same_money`（low → `stale_low`：記錄、不進該重讀、不擋可開）。不注入＝照舊 normal。
    """
    if after_structure is None:
        return {"status": None, "reason": "這次沒有讀到圖，無法比對（不是 current）",
                "changes": [], "expired": reading.is_expired(today)}
    before_angles, before_anchor, renamed = canonical_snapshot(reading.angles, reading.anchor_chain, aliases or {})
    upgraded, undated = _developers_baseline(reading, after_structure, before_angles)
    changes = grade_changes(before_angles, after_structure, before_anchor=before_anchor,
                            unit=reading.unit, evidence_rank=evidence_rank, evidence_splits=evidence_splits,
                            anchor_series=anchor_series)
    relabeled = _split_relabels(before_angles, after_structure, evidence_splits)
    digest_changed = str(after_structure.get("result_digest") or "") != reading.result_digest
    # digest 是用舊 id 算的：換名之後逐項比對找不出差異、而且確實有 id 換了名，那一半的差異就是換名本身
    alias_only = digest_changed and not changes and bool(renamed)
    # E3 升版：舊快照沒有開發者這一類、這一類又不是空的 → digest 必然不同；逐項比對（只算讀圖日之後才取得的邊）沒有差異＝升版本身
    upgrade_only = digest_changed and not changes and upgraded and not alias_only
    # E9 拆格：逐項比對（拆格換回舊格）沒有差異、確實有證據標籤拆了格 → 那一半的差異就是拆格本身
    relabel_only = digest_changed and not changes and bool(relabeled) and not alias_only and not upgrade_only
    grades = {c.grade for c in changes}
    if reading.is_expired(today):
        status = "expired"
    elif not digest_changed or alias_only or upgrade_only or relabel_only:
        status = "current"
    elif grades <= {"low"}:
        status = "stale_low"
    else:
        status = "stale"
    # ⚠ digest 變了卻找不出任何變化＝比對邏輯與 digest 的欄位不同步。安靜回 current 會讓
    # 整個機制失效，所以明說（INV-3：不得靜默丟棄）。
    reason = None
    if alias_only:
        reason = (f"只有同義節點合併換名（{len(renamed)} 個 id：{'、'.join(renamed[:3])}）——"
                  "換成 canonical 後逐項比對沒有差異，判讀不受影響，不進該重讀")
    elif upgrade_only:
        reason = ("digest 升版（2026-10-21 收進開發者／變體這一類）、內容未變——這份讀圖寫的時候還沒有這一類，"
                  "讀圖日之後才取得的開發者邊 0 條" + (f"；取得日不明 {undated} 條照升版前已在算" if undated else ""))
    elif relabel_only:
        reason = (f"只有證據標籤拆格（2026-10-21：主詞是買方時「供應商自報」改印「買方自述」，同級）{relabeled} 條——"
                  "強度與意義沒變，判讀不受影響，不進該重讀")
    elif digest_changed and not changes:
        reason = "result_digest 變了但逐項比對找不出差異——比對欄位與 digest 欄位可能不同步"
    elif status == "stale_low" and any(c.kind == "anchor_same_money" for c in changes):
        reason = "需求錨鏈變了、錢沒變（換名或換路，同一組需求序列；failure log #190）——記錄，不進該重讀、不擋可開"
    return {
        "alias_only": alias_only,
        "renamed": renamed,
        "digest_upgraded": upgrade_only,
        "evidence_relabeled": relabel_only,
        "status": status,
        "digest_changed": digest_changed,
        "expired": reading.is_expired(today),
        "days_to_expiry": (reading.expires - today).days,
        "changes": [c.as_dict() for c in changes],
        "highest_grade": ("high" if "high" in grades else "normal" if "normal" in grades
                          else "low" if "low" in grades else None),
        "disproof_triggers": [c.as_dict() for c in changes if c.is_disproof_trigger],
        "reason": reason,
    }


def needs_reread(status: Mapping[str, Any]) -> bool:
    """該進 pq1 嗎？**`stale_low` 不進**——它記錄但不優先（否則佇列會被 evidence 微調灌滿）。"""
    return str(status.get("status")) in ("stale", "expired")


__all__ = [
    "CHANGE_KINDS", "DISPROOF_KINDS", "READING_STATUSES", "StructureChange",
    "anchor_same_money", "canonical_snapshot", "grade_changes", "needs_reread", "reading_status",
]
