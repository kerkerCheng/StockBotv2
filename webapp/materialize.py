"""Materialize：`AlphaInvestmentView → AnalystView → MaterializedArtifact`。

**這是整個 APP 裡唯一會跑模型、連 DB、讀 private ledger 的地方。** serve 端不 import 本檔
（`tests/test_webapp_request_path.py` 逐條守著）。

## overview 是選取不是計算

`overview` 是清單卡片要用的那幾格。它**全部**取自已經算好的 `AnalystView`，
沒有任何算術：沒有百分比換算、沒有幣別換算、沒有 gap 重算。想在這裡「順手算一下」
就是在 canonical read model 之外生出第二份數字，而那是 Step 3.5 用型別層擋掉的事。

## private path 不出門

read model 裡有些理由句會寫出 authority 的檔案路徑（例如「找不到 session 判斷檔
（library/private/alpha/judgments/<TICKER>.json）」）。那對開發者有用，但它是 **private
filesystem 結構**，不該經由 HTTP 出去。`_redact_private_paths` 在寫檔前把它換成邏輯記號——
**在 materialize 端做一次**，而不是讓每個消費端各自記得要遮蔽（L16）。
"""
from __future__ import annotations

import json
import os
import re
import sys
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

# 圖節點的中文名：讀取點只有 `alpha.node_labels`（2026-10-29 候選列也要用，兩邊各讀一份會偏離，L16）；這裡照舊匯出同名。
from alpha.node_labels import NODE_LABELS_ZH_PATH, node_labels_zh  # noqa: F401

from .diagrams import diagrams_for_nodes, load_diagrams
from .structure_readings import build_structure_readings_artifact
from .contracts import (
    ARTIFACT_SCHEMA_VERSION, STATE_SCHEMA_VERSIONS, ArtifactUnavailable, board_rows, canonical_digest,
    freshness_identity, state_freshness_identity,
)
from .store import ArtifactStore, StateArtifactStore

MATERIALIZER_VERSION = "webapp-materialize/1"

#: 會被遮蔽的 private 路徑樣式。逐字保留其餘文字——遮蔽的目的是不洩漏 filesystem 結構，
#: 不是把理由變得看不懂。
_PRIVATE_PATH = re.compile(
    r"(?:[A-Za-z]:[\\/])?(?:[\w.\-]+[\\/])*library[\\/]private[\\/][^\s（）()，,;；、\"']*")
_WINDOWS_ABS = re.compile(r"[A-Za-z]:\\[^\s（）()，,;；、\"']+")
_REDACTED = "«private-authority»"


def _redact_text(text: str) -> str:
    text = _PRIVATE_PATH.sub(_REDACTED, text)
    return _WINDOWS_ABS.sub(_REDACTED, text)


def redact_private_paths(value: Any) -> Any:
    """遞迴遮蔽 private filesystem 路徑。**只動字串內容，不動結構、不刪欄位。**"""
    if isinstance(value, str):
        return _redact_text(value)
    if isinstance(value, Mapping):
        return {k: redact_private_paths(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact_private_paths(v) for v in value]
    return value


from alpha.closure import row_from_artifact


def _line_map(panel: Mapping[str, Any]) -> dict[str, Mapping[str, Any]]:
    return {line["key"]: line["datum"] for line in panel.get("lines", [])}


def _cell(datum: Mapping[str, Any] | None) -> dict[str, Any]:
    """一格的最小投影：值 ＋ 它的四種語意（狀態／為什麼沒有／單位／理由）。**照抄，不加工。**"""
    if datum is None:
        return {"value": None, "status": "missing", "absence_kind": "not_yet_recorded",
                "unit": None, "as_of": None, "reason": "read model 沒有這一格"}
    return {"value": datum.get("value"), "status": datum.get("status"),
            "absence_kind": datum.get("absence_kind"), "unit": datum.get("unit"),
            "as_of": datum.get("as_of"), "reason": datum.get("reason")}


def _brief_overview(brief_panel: Mapping[str, Any]) -> dict[str, Any]:
    lines = _line_map(brief_panel)
    bet_line = lines.get("brief:our_bet") or {}
    light = (lines.get("brief_status_light") or {}).get("value") or {}
    return {
        "status": brief_panel.get("status"),
        "absence_kind": brief_panel.get("absence_kind"),
        "our_bet": _cell(bet_line),
        "status_light": light,
    }


def _wipeout_overview(panel: Mapping[str, Any]) -> dict[str, Any]:
    """歸零旗標的清單投影：四盞燈的顏色與一句話，外加紅黃綠灰計數。**純選取。**

    ⚠ 顏色照抄 `alpha.wipeout` 經 read model 帶來的值；APP 端**不得**自己從 inputs 重判一次色
    ——重造品會立刻開始偏離（L16）。算出顏色的數字刻意**不進**這個投影：清單卡片是消費層，
    數字住稽核層（D2「紅黃綠不給數字」）。
    """
    lines = _line_map(panel)
    lanes = []
    for key, datum in lines.items():
        if not str(key).startswith("wipeout_"):
            continue
        value = datum.get("value") if isinstance(datum.get("value"), Mapping) else {}
        lanes.append({
            "lane": str(key).removeprefix("wipeout_"),
            "label": datum.get("display_label") or datum.get("label"),
            "colour": (value or {}).get("colour"),
            "reason": (value or {}).get("reason") or datum.get("reason"),
            "absence_kind": datum.get("absence_kind"),
        })
    return {"status": panel.get("status"), "absence_kind": panel.get("absence_kind"),
            "tally": (panel.get("context") or {}).get("tally"), "lanes": lanes}


def _candidate_overview(panel: Mapping[str, Any]) -> dict[str, Any]:
    """首頁分組（2026-10-07 使用者指示）：這檔落在候選板的哪一格——**照抄**候選面板那一格（與候選板同一個
    `derive_row`），鍵與中文都由產生端給，這裡不判、不造字。沒有那一格時，「沒寫敘事」與「這次沒讀到」分兩組
    （L12）：看面板自己宣告的缺席種類。"""
    from alpha.candidates import LIST_GROUPS

    datum = _line_map(panel).get("candidate:state") or {}
    row = datum.get("value")
    if isinstance(row, Mapping):
        if row.get("derived") in LIST_GROUPS:
            # sheet_verified 照抄（2026-10-28）：候選板頁併進首頁後，「已持有 0」與「Sheet 讀不到、已持有判定暫停」
            # 要在首頁分得開（L12）——候選板原本印「未驗」，這一格是首頁唯一分得出兩者的地方
            # 缺 X 的短標（故事層，2026-10-29）：首頁卡片印「缺：二代占比」——使用者：「缺x是缺啥 可以五字一目瞭然嗎」。
            # 只在落「缺 X」組時給：已持有的檔敘事也可能宣告缺 X，但卡片的狀態是「已持有」，不得被短標蓋掉
            label = row.get("missing_label") if row.get("derived") == "missing" else None
            # 不要的理由那一句（故事層，2026-10-29 使用者：「不要也要理由，我現在看不到」）：只在落「不要」組時給——
            # 已持有的檔敘事也可能宣告不要，卡片的狀態卻是已持有。（10-29 那時邊緣無法量也會蓋掉宣告；10-30 起只蓋可開）
            reason = row.get("reason_story") if row.get("derived") == "pass" else None
            # 邊緣判定少一個輸入的標記（2026-10-30）：產生端給的整句照抄（「邊緣無法量：缺分析師家數」），不在這裡造字
            # 起始門沒過（修訂 A10）：卡片印「不可開：卡在 X」——只在落那兩個附組時給（缺 X 與已持有的卡片照印原狀態），
            # 沒過的那幾項短標由產生端給（`alpha.candidates.gate_blocked_at`）
            blocked = (row.get("gate_blocked_at") if row.get("derived") in ("precondition_failed", "gate_blocked")
                       else None)
            return {"list_group": str(row["derived"]), "label": row.get("derived_label"), "absence_kind": None,
                    "sheet_verified": row.get("sheet_verified"), "missing_label": label, "reason_story": reason,
                    "edge_note": row.get("edge_note"), "blocked_at": blocked}
        # 有候選列、值卻不在首頁分組字彙裡＝字彙漏了一格（不是「沒讀到」）：照實寫出那個值
        return {"list_group": "unavailable", "label": None, "absence_kind": "upstream_unavailable",
                "reason": f"候選狀態的值 {row.get('derived')!r} 不在首頁分組字彙裡（alpha.candidates.LIST_GROUPS）"}
    kind = datum.get("absence_kind") or panel.get("absence_kind")
    group = "unavailable"
    if kind == "not_yet_recorded":
        # 非邊緣＝規定不寫，不是待做（產生端在面板 context 宣告 edge_state；不 parse 理由句，L16）。
        # 邊緣但買不到（2026-11-19）同樣是規定不寫；buyable 是 None（不知道）照「該寫」那一組
        ctx = panel.get("context") or {}
        # Phase 9A Step 9A.2：硬門檻關閉（hard_gate_enabled=False）時，僅大買家錨點（is_mega_anchor）落不寫敘事，
        # 中大型股（如 LITE）不再誤歸 not_edge_no_narrative；舊 artifact 缺 hard_gate_enabled 預設 True 維持相容。
        not_edge = bool(ctx.get("is_mega_anchor")) or (
            ctx.get("hard_gate_enabled", True) is not False and ctx.get("edge_state") == "not_edge"
        )
        group = ("not_edge_no_narrative" if not_edge
                 else "not_buyable_no_narrative" if ctx.get("buyable") is False else "no_narrative")
    return {"list_group": group, "label": None,
            "absence_kind": kind or "upstream_unavailable", "reason": datum.get("reason") or panel.get("reason")}


#: 首頁卡片的折線取最近幾個已收盤交易日：31 點＝30 個交易日的漲跌，與三題「相對組 30 個交易日」同一個窗。
CARD_SPARK_SESSIONS = 31


def _card_overview(view: Mapping[str, Any], inputs: Mapping[str, Any] | None) -> dict[str, Any]:
    """首頁卡片（2026-10-28 使用者：「首頁根本不用講這麼多…compact 一點…有 30d 折線圖…10 字左右的介紹」）。**純選取。**

    - 短名與一句做什麼：研究 session 寫的 ledger（`alpha.providers.taglines`）照抄；沒寫時那一句退到押的層的中文名
      （`config/node_labels_zh.json`），再沒有就是 None（畫面印「還沒寫介紹」）——來源分開標（L12）。
    - 押的層：敘事宣告的 `rides`（與頁首「做什麼」同一格）；層名先中文、再圖上的英文名。
    - 狀態多久、哪天重看：候選列的 `since`／`stall_days`／`watch`（候選板同一個推導）照抄。
    - 折線：這檔自己的已收盤收盤價，取最後 `CARD_SPARK_SESSIONS` 點（挑點，不是模型）。
    - 漲跌：**只抄**三題「已定價③：相對組 30 個交易日」已算好的三個數（本檔、組、差）；沒有主題組的檔就沒有數，只畫線
      ——這裡不另算一個報酬（同一個窗兩份數字，L12）。
    """
    extra = inputs or {}
    rec = extra.get("tagline") if isinstance(extra.get("tagline"), Mapping) else None
    labels = extra.get("labels_zh") if isinstance(extra.get("labels_zh"), Mapping) else {}
    rides_line = next((line for line in ((view.get("bet") or {}).get("lines") or ())
                       if str(line.get("key") or "") == "rides"), None)
    rides = [{"node": str(r.get("node")),
              "label": labels.get(str(r.get("node"))) or r.get("node_name") or str(r.get("node")),
              "unit_label": r.get("unit_label"), "kind_label": r.get("kind_label")}
             for r in (((rides_line or {}).get("datum") or {}).get("value") or ()) if isinstance(r, Mapping)]
    row = (_line_map(view.get("candidate") or {}).get("candidate:state") or {}).get("value")
    row = row if isinstance(row, Mapping) else {}
    watch = row.get("watch") if isinstance(row.get("watch"), Mapping) else None
    bet = row.get("bet_line") if isinstance(row.get("bet_line"), Mapping) else None
    if rec is not None:
        tagline = {"text": rec.get("text"), "source": "ledger", "written_at": str(rec.get("created_at") or "")[:10] or None}
    elif rides:
        tagline = {"text": rides[0]["label"], "source": "layer", "written_at": None}
    else:
        tagline = {"text": None, "source": None, "written_at": None}
    series = [r for r in (extra.get("price_series") or ())
              if isinstance(r.get("close"), (int, float)) and r.get("session_date")]
    move = None
    for line in (view.get("three_questions") or {}).get("lines") or ():
        if str(line.get("key") or "").endswith(":rel_return_30d"):
            datum = line.get("datum") or {}
            detail = (datum.get("dependencies") or {}).get("detail") or {}
            if datum.get("value") is not None:
                move = {"relative": datum.get("value"), "own": detail.get("own_return"),
                        "cohort": detail.get("cohort_mean_return"), "as_of": datum.get("as_of"),
                        "label": datum.get("label")}
            break
    return {
        "short_name": rec.get("short_name") if rec is not None else None,
        "tagline": tagline,
        "rides": rides,
        "watch": {"until": watch.get("until"), "status": watch.get("status")} if watch and watch.get("until") else None,
        # 「這個狀態幾天」只在畫面上的狀態就是敘事宣告的那個時才有意義（已持有來自 Sheet，天數卻是敘事宣告「不要」的天數）
        "since": (str(row.get("since") or "")[:10] or None) if row.get("declared") == row.get("derived") else None,
        "stall_days": row.get("stall_days") if row.get("declared") == row.get("derived") else None,
        # 敘事該重寫（連結斷了、敘事來源醒來／觸及／到期未判；候選列的 rewrite[] 照數）——沒有候選列＝沒有敘事，不是 0
        "rewrite": len(row.get("rewrite") or ()) if row else None,
        # 為什麼該重寫的幾個字（2026-10-29：卡片只印「敘事該重寫 2」使用者問「為啥」）——分類在 `alpha.candidates.rewrite_words`
        "rewrite_words": list(row.get("rewrite_words") or ()) if row else None,
        # ⚠ 2026-11-03（盲點修法第 18＋16 條）：「只差已定價」那一格隨等回落併回可開退役
        "spark": [{"session_date": r["session_date"], "close": r["close"]} for r in series[-CARD_SPARK_SESSIONS:]],
        "move": move,
        # 賭注句與對帳日曆（A0，2026-11-22）：候選列那兩格照抄——「依層」頁每檔印那幾句、首頁日曆讀對帳日。日曆只帶欠賭注句
        # 的檔（可開、已持有；`bet_line.owed` 由產生端給）：缺 X 的檔在日曆上是它的重看日（上面的 watch），不要的檔不上日曆。
        # 沒有候選列＝None（不是空：那一檔沒有敘事）
        "bet_line": ({"state": bet.get("state"), "state_label": bet.get("state_label"), "owed": bool(bet.get("owed")),
                      "lines": list(bet.get("lines") or ())} if bet is not None else None),
        "check_calendar": ([dict(item) for item in row.get("check_calendar") or () if isinstance(item, Mapping)]
                           if bet is not None and bet.get("owed") else []),
    }


def build_overview(view: Mapping[str, Any], *, price_context: Mapping[str, Any] | None = None,
                   card: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """清單卡片的投影。**純選取**——這裡沒有任何算術。`card`：首頁卡片的頁外輸入（介紹、層中文名、收盤序列）。"""
    headline = view["headline"]
    lines = _line_map(headline)
    fundamental_lines = _line_map(view.get("fundamental") or {})
    price = lines.get("current_price") or {}
    readiness = view["readiness"]
    blockers = list(readiness.get("blocker_details") or [])
    flags = list(readiness.get("flag_details") or [])
    # 「最重要的那一條」＝ blocker 優先於 flag，且維持 readiness 自己的順序（核心 panel 宣告序）。
    # 這是**挑選規則**不是嚴重度判斷——嚴重度序住在 `_WORST_FIRST`，這裡不重排。
    primary = (blockers or flags or [None])[0]
    return {
        "ticker": view["ticker"],
        "company_id": view.get("company_id"),
        "company_label": view.get("company_label"),
        "as_of": view.get("as_of"),
        "point_in_time_mode": view.get("point_in_time_mode"),
        "generated_on": view.get("generated_on"),
        "price": {**_cell(price),
                  "quote_unit": (price.get("dependencies") or {}).get("quote_unit")},
        # ⚠ **2026-09-23（Phase 0 Step 0b.1）：五個鍵退役**——`future_target`、`implied_return`、
        # `payoff`、`sell_side_target`、`target_reached`。它們就是 ROADMAP 首屏那一列要拿掉的
        # 「那把尺」（現價／沒賭對／賭對／判斷錯了）與它的兩端。**不是搬家，是退役**：
        # 「已定價嗎」改由財務三題回答（Phase 3），主參照是自己的歷史、不設門檻。
        # 現價（`price`）留著——它是 A2 觀測，不是模型輸出。
        # 2026-09-15 投資人短評：清單卡片要的第一句（賭什麼）與狀態燈。純選取。
        "brief": _brief_overview(view.get("brief") or {}),
        # V2：市場承認了嗎（照抄）。⚠ `target_reached` 已於 2026-09-23 隨目標價退役。
        "gap_closure": _cell(fundamental_lines.get("gap_closure")),
        # D2（2026-09-18）歸零旗標：四盞燈（顏色＋一句話）與紅黃綠灰計數。照抄 panel。
        "wipeout": _wipeout_overview(view.get("wipeout") or {}),
        # 2026-10-07（使用者指示）：首頁照候選狀態分組。照抄候選面板（與候選板同一個推導）。
        "candidate": _candidate_overview(view.get("candidate") or {}),
        # 2026-10-28（使用者指示）：首頁 compact 卡片——短名、一句做什麼、押的層、狀態多久與重看日、30 個交易日折線。
        "card": _card_overview(view, card),
        # V1：熟成度計數（照抄 research panel 的 catalyst_quantitative_link）
        "ripeness": _cell(_line_map(view.get("research") or {}).get("catalyst_quantitative_link")),
        # 催化劑那一格的形狀（七缺陷之 1）：`ripeness` 在沒有 linked 催化劑時整格無值，
        # 於是四種不同的「沒有」變成同一句話。這一格永遠有值，由 producer 宣告。
        "catalyst_shape": _cell(_line_map(view.get("research") or {}).get("catalyst_shape")),
        "price_context": dict(price_context) if price_context else None,
        "readiness": {"state": readiness["state"],
                      "blocker_count": len(readiness.get("blockers") or []),
                      "flag_count": len(readiness.get("flags") or []),
                      "optional_unavailable": list(readiness.get("optional_unavailable") or [])},
        "primary_attention": primary,
        "accounting_basis": (headline.get("context") or {}).get("accounting_basis"),
        "period": (headline.get("context") or {}).get("period"),
        # 目標期末（2026-09-19）。`period` 那個標籤（"FY2026"）**承載不了它**：
        # 6594.T 與 6268.T 同樣是 FY2026，會計年度結束日卻差三個月——而「財報空窗」
        # 判的正是那一天。先前 `closure_terminal` 因此結構上回不出第三種終局。
        "period_end": (headline.get("context") or {}).get("period_end"),
        "refresh_overall": view["refresh"]["overall"],
        # ⚠ 2026-09-23（Phase 0 Step 0b.1b，C／H 組）：`opinion_stance`（我們有沒有形成自己的觀點）退役——
        # 它是 FY+1 模型對估值假設 `derivation` 的聚合。「有沒有自己的觀點」改由讀圖與敘事回答（Phase 2）。
        # 這一檔到終局了沒（ready／settled／**awaiting_report**／None）。
        # **照抄 `alpha.closure` 的判定**——它已經是這個分類的 SSOT（drain 選題與
        # `webapp status` 都消費它），在 APP 端再寫一份「什麼叫做完」的規則就是 L16 記過的重造品。
        # ⚠ **`today` 必須傳**：不傳就回不出第三種終局，而「等財報（會自己解開）」會被
        # 下游歸進「還沒做」——兩者的下一步完全相反。PIT 模式下用 artifact 自己的 as_of，
        # 不用牆上的今天（INV-6）。
        "closure_terminal": row_from_artifact(
            str(view["ticker"]), view,
            today=(_as_date(view.get("as_of")) or date.today())).terminal,
    }


def _as_date(value: Any) -> date | None:
    """artifact 的 `as_of` 是 ISO 字串或 None（PIT 模式才有值）。解析不了就回 None。"""
    if not value:
        return None
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


#: 個股頁頂端走勢圖（Phase 9C Step 9C.1）：三個區間（鍵、中文、往回幾個日曆天）。順序＝按鈕順序；預設一年。
#: 中文跟著字彙表走到前端（`write_vocabularies` 的 `price_top`），前端不另抄一份（L16）。
PRICE_TOP_WINDOWS: tuple[tuple[str, str, int], ...] = (("3m", "三個月", 91), ("1y", "一年", 365), ("3y", "三年", 1095))
PRICE_TOP_DEFAULT_WINDOW = "1y"
#: 區間起點往後容許幾個日曆天才有第一根（連假、農曆年最長約九天）；超過就宣告那個區間缺席——不畫半條當整條。
PRICE_TOP_START_SLACK_DAYS = 10
#: 本機日線往回讀幾天（三年區間＋區間起點的容許＋週末）。
PRICE_TOP_LOOKBACK_DAYS = 1095 + 30
#: 連外退回時抓幾個交易日（三年約 756 根）。
PRICE_TOP_ONLINE_SESSIONS = 760
#: 舊的 `price_series`（首頁卡片折線、`price_context`）照舊只留最後幾根——口徑與數量不變，只是改讀本機。
PRICE_SERIES_SESSIONS = 180
#: 價格來源（封閉字彙）：`_close_series` 每檔記一個，物化結果逐檔計數（INV-3）。
PRICE_SOURCES: dict[str, str] = {
    "local": "本機日線（Engine C price_history，daily 每天整段重抓）",
    "online": "連外（本機沒有這一檔的日線，退回 yfinance 唯讀）",
    "none": "都沒有（本機沒有、連外也沒抓到）",
}
#: 頂端價格格怎麼讀（跟著字彙表走到前端）。
PRICE_TOP_NOTES: dict[str, str] = {
    "line_basis": "線是還原收盤（分割＋股利調整，口徑照資料源；台股減資與面額變更資料源不還原，三年線可能有斷崖）",
    "current_basis": "現價是最後一根的原始收盤（當天實際成交價）；當日漲跌是最後兩根還原收盤的比",
    "context": "價格是脈絡不是訊號：不畫均線與技術指標、不標便宜或貴、不參與任何排序與判讀",
}


def _sig(value: float) -> float:
    """存進 artifact 的收盤只留 7 位有效數字（省體積；畫線與照印都夠）。"""
    return float(f"{float(value):.7g}")


def build_price_top(bundle: Mapping[str, Any] | None) -> dict[str, Any]:
    """`_close_series` 的結果 → 個股頁頂端價格格（Phase 9C Step 9C.1）。**純函式**；前端只切陣列畫線、照印算好的數，不另算。

    - `dates`／`closes`：兩條等長陣列（最多三年的還原收盤，升序）。
    - `windows`：三個區間各自的起日、在陣列裡從第幾根開始、區間高點與低點（值與日期，取自畫的那條線）；
      資料蓋不到區間起點（第一根晚於起點超過容許天數）→ 那個區間宣告缺席。
    - `current`：最後一根的**原始收盤**、日期、報價單位（照名冊，不改寫成 ISO）；連外退回的沒有原始收盤欄，印 provider 的最後一根並標明。
    - `day_change`：最後兩根還原收盤的比。
    價格是脈絡：不進新鮮度身分、不參與任何比較。
    """
    from datetime import timedelta

    bundle = bundle or {}
    source = str(bundle.get("source") or "none")
    base = {"source": source, "source_reason": bundle.get("reason"), "default_window": PRICE_TOP_DEFAULT_WINDOW}
    rows = [r for r in (bundle.get("rows") or ()) if isinstance(r.get("close"), (int, float)) and r.get("session_date")]
    if not rows:
        return {**base, "dates": [], "closes": [], "windows": [], "current": None, "day_change": None,
                "absence": {"kind": "upstream_unavailable",
                            "reason": bundle.get("reason") or "本機日線沒有這一檔、連外也沒抓到"}}
    last_day = date.fromisoformat(str(rows[-1]["session_date"])[:10])
    first_needed = last_day - timedelta(days=max(days for _k, _l, days in PRICE_TOP_WINDOWS))
    kept = [r for r in rows if str(r["session_date"])[:10] >= first_needed.isoformat()] or rows
    dates = [str(r["session_date"])[:10] for r in kept]
    closes = [_sig(r["close"]) for r in kept]
    windows = []
    for key, label, days in PRICE_TOP_WINDOWS:
        start = last_day - timedelta(days=days)
        first = date.fromisoformat(dates[0])
        if (first - start).days > PRICE_TOP_START_SLACK_DAYS:
            windows.append({"key": key, "label": label, "start_date": start.isoformat(), "start_index": None,
                            "high": None, "low": None,
                            "absence": {"kind": "provider_missing",
                                        "reason": f"日線只從 {dates[0]} 起，蓋不到{label}的起點 {start.isoformat()}"}})
            continue
        index = next(i for i, d in enumerate(dates) if d >= start.isoformat())
        span = list(range(index, len(dates)))
        hi = max(span, key=lambda i: closes[i])
        lo = min(span, key=lambda i: closes[i])
        windows.append({"key": key, "label": label, "start_date": dates[index], "start_index": index,
                        "high": {"value": closes[hi], "date": dates[hi]}, "low": {"value": closes[lo], "date": dates[lo]},
                        "absence": None})
    last = rows[-1]
    if source == "local":
        raw = last.get("close_raw")
        current = ({"value": _sig(raw), "date": dates[-1], "basis": "close_raw"} if isinstance(raw, (int, float))
                   else {"value": None, "date": dates[-1], "basis": "close_raw",
                         "absence": {"kind": "provider_missing", "reason": "最後一根沒有原始收盤（只有還原收盤）"}})
    else:
        current = {"value": closes[-1], "date": dates[-1], "basis": "provider_close"}
    current.update({"quote_unit": last.get("quote_unit"), "settlement_currency": last.get("settlement_currency")})
    if len(kept) >= 2 and kept[-2]["close"]:
        day_change = {"ratio": round(float(kept[-1]["close"]) / float(kept[-2]["close"]) - 1, 6),
                      "from_date": dates[-2], "to_date": dates[-1]}
    else:
        day_change = {"ratio": None, "absence": {"kind": "provider_missing",
                                                 "reason": "算不出當日漲跌（日線少於兩根，或前一根收盤是 0）"}}
    return {**base, "dates": dates, "closes": closes, "windows": windows, "current": current,
            "day_change": day_change, "absence": None}


def _price_context(series: Sequence[Mapping[str, Any]]) -> dict[str, Any] | None:
    rows = [r for r in series if isinstance(r.get("close"), (int, float)) and r.get("session_date")]
    if not rows:
        return None
    low = min(rows, key=lambda r: r["close"])
    high = max(rows, key=lambda r: r["close"])
    return {"sessions": len(rows), "first_date": rows[0]["session_date"], "last_date": rows[-1]["session_date"],
            "low": low["close"], "low_date": low["session_date"], "high": high["close"], "high_date": high["session_date"],
            "note": "最近的已收盤交易日區間；脈絡不是訊號——不用它排序、不用它決定買多少"}


def materialize_view(analyst_view_dict: Mapping[str, Any], *,
                     generated_at: datetime | None = None,
                     price_series: Sequence[Mapping[str, Any]] | None = None,
                     page_extra: Mapping[str, Any] | None = None,
                     diagrams: Sequence[Mapping[str, Any]] | None = None,
                     node_names: Mapping[str, str] | None = None,
                     demand_anchor: Mapping[str, Any] | None = None,
                     capture: Mapping[str, Any] | None = None,
                     what_it_does: Mapping[str, Any] | None = None,
                     path_layers: Mapping[str, Any] | None = None,
                     revenue_mix: Mapping[str, Any] | None = None,
                     bet_share: Mapping[str, Any] | None = None,
                     event_reaction: Mapping[str, Any] | None = None,
                     tagline: Mapping[str, Any] | None = None,
                     labels_zh: Mapping[str, str] | None = None,
                     story_page: Mapping[str, Any] | None = None,
                     price_top: Mapping[str, Any] | None = None,
                     three_lines: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """`AnalystView.to_dict()` → artifact payload（含遮蔽、overview、兩個 digest）。純函式。

    `price_top`：個股頁頂端走勢圖與現價（`build_price_top`；Phase 9C Step 9C.1）——脈絡不是判讀，不進新鮮度身分。
    None＝這一輪沒給（舊呼叫端；前端當「還沒物化這一格」）。

    `three_lines`：三條線卡（拆好的四塊片段＋卡頭幾個欄位）與快篩九格（`_page_three_lines`；Phase 9C Step 9C.2）——
    都由當天的價現算，是脈絡不是判讀：不進新鮮度身分、不進候選狀態。首頁那一行的三格另抄進 `overview.screen`。
    None＝這一輪沒給（舊呼叫端）。

    `story_page`：這一檔的故事頁格（`_page_story`；Phase 8 Step 8.2）——None＝沒有故事頁，`{absence}`＝有但讀不到。
    呈現用，不進新鮮度身分（`content_digest` 照常涵蓋）。

    `tagline`／`labels_zh`：首頁卡片的短名與一句做什麼（研究 ledger 現行那一筆）、押的層的中文名——呈現用，不進新鮮度身分。

    `price_series` 是**脈絡不是判讀**：一條這檔自己的已收盤收盤價序列，讓使用者看得懂
    「現在這個價位在哪」。它不參與任何計算——`freshness_identity` 不含它（價格動了不算認知變了）。
    `page_extra`：個股頁 schema 填得滿表的頁外輸入（`layer_notes`＝引用這一頁的層說明節點）；沒給＝這一輪沒讀到，
    那一格印 `upstream_unavailable`（不是「沒有」）。
    `diagrams`：涵蓋這一頁坐的層的技術示意圖（`webapp.diagrams`；已檢查過、編成 data URI）——呈現用，不進新鮮度身分。
    `node_names`：坐的層的節點名——同上，呈現用（`content_digest` 照常涵蓋整份 artifact）。
    """
    from briefing.analyst_view.page_schema import PAGE_SCHEMA_VERSION, fill_summary, fill_table

    view = redact_private_paths(dict(analyst_view_dict))
    stamp = (generated_at or datetime.now(timezone.utc)).astimezone(timezone.utc)
    payload: dict[str, Any] = {
        "schema_version": ARTIFACT_SCHEMA_VERSION,
        "analyst_view_schema_version": view["schema_version"],
        "source_schema_version": view["source_schema_version"],
        "ticker": view["ticker"],
        "company_id": view.get("company_id"),
        "company_label": view.get("company_label"),
        "generated_at": stamp.isoformat(),
        "as_of": view.get("as_of"),
        "point_in_time_mode": view.get("point_in_time_mode"),
        "research_context_digest": view.get("research_context_digest"),
        "readiness": view["readiness"],
        "refresh": view["refresh"],
        "overview": build_overview(view, price_context=_price_context(price_series or ()),
                                   card={"tagline": redact_private_paths(dict(tagline)) if tagline else None,
                                         "labels_zh": dict(labels_zh or {}), "price_series": list(price_series or ())}),
        "view": view,
        "price_series": [dict(row) for row in (price_series or ())],
        # 尺的脈絡（2026-09-15）：最近 N 個已收盤交易日的高低點與日期。**脈絡不是訊號**：不排序、不決定尺寸；
        # 只是讓「現價在哪」有個參照。純選取（min／max 是挑點，不是模型）。
        "price_context": _price_context(price_series or ()),
        # 頂端價格格（Phase 9C Step 9C.1）：最多三年日收盤（日期、收盤兩條等長陣列）、三個區間的起點與高低、現價（原始收盤）與當日漲跌，
        # 都在這裡算好；前端只切陣列與照印。價格是脈絡：不進新鮮度身分、不參與任何比較。
        "price_top": dict(price_top) if price_top is not None else None,
        # 三條線（Phase 9C Step 9C.2）：卡＝帳上的假設檔＋當天現價現算、拆成四塊（接在故事頁 q6／q7／q8／q12 後面）；快篩＝九格。
        # 帳不存價格與算好的線（9B 的規矩）——這裡是可重建的 projection，刪掉重跑就會回來。
        "three_lines": dict(three_lines) if three_lines is not None else None,
        # 個股頁 schema 的填得滿表（2026-10-08，個股頁 S2）：每個元素有值或具名缺席，每次 materialize 重算、印在稽核區。
        # 合約（塊、元素、缺席宣告、證據等級對照）在 `.meta.json` 的 `page_schema`，這裡只放這一檔的逐格結果。
        "page_fill": _page_fill(view, page_extra, fill_table, fill_summary, PAGE_SCHEMA_VERSION),
        # 技術示意圖（2026-10-08，個股頁 S5b）：標「示意」、附出處；研究 session 畫，APP 用 <img> 顯示。
        "diagrams": [dict(d) for d in (diagrams or ())],
        # 坐的層的節點名（2026-10-08）：「技術鏈」的展開印名字、不印 `tech:…` ID——呈現用，不進新鮮度身分。
        "node_names": dict(node_names or {}),
        # 需求錨序列（個股頁 S3a，2026-10-08）：這家公司走到的錨對到的 A2 序列（季值、年增、可知日、缺哪一家），
        # 或缺席與原因。照抄 `alpha.demand_anchor`；APP 畫 B2「錨的變化」。
        "demand_anchor": dict(demand_anchor) if demand_anchor is not None else None,
        # 吃到多少（個股頁 S3b）：公司同一曆季營收（換美元）÷ 錨；照抄 `alpha.capture`（季、匯率、可知日、缺哪個）。
        "capture": dict(capture) if capture is not None else None,
        # 頁首「做什麼」（2026-10-08）：押的層或插槽（敘事）或圖上它供貨開發的節點（圖），與在示意圖的哪一格——`what_it_does` 組好照印。
        "what_it_does": dict(what_it_does) if what_it_does is not None else None,
        # 路徑上各層（個股頁 S3c，2026-10-09）：從需求錨走到它坐的層，每一節一條年增（層＝研究宣告的代表公司、公司節點＝它自己）
        # 或具名缺席。照抄 `alpha.path_layers`；APP 畫 B2「路徑上各層」。
        "path_layers": dict(path_layers) if path_layers is not None else None,
        # 營收從哪來（個股頁 S3d，2026-10-14）：Engine C 人工觀測的分部／產品線占比、客戶集中度、backlog——照抄 `alpha.revenue_mix`。
        "revenue_mix": dict(revenue_mix) if revenue_mix is not None else None,
        # 押的那一塊（2026-10-14）：敘事押的層 × 層代表公司宣告 × 分部占比——照抄 `alpha.revenue_mix.bet_share`。
        "bet_share": dict(bet_share) if bet_share is not None else None,
        # 事件之後跟組比（個股頁 S3e，2026-10-14）：這一檔名下醒過的等待與已過的確定檢核點，每件 1／5／20 日相對主題等權組——
        # 照抄 `alpha.event_reaction`。
        "event_reaction": dict(event_reaction) if event_reaction is not None else None,
        # 故事頁（Phase 8 Step 8.2）：研究 session 寫的片段（寫入與物化各檢查一次，前端再照白名單重建）＋版本、對版、等待狀態。
        "story_page": dict(story_page) if story_page is not None else None,
        "materializer": {
            "version": MATERIALIZER_VERSION,
            "python": f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
            "note": "artifact 是 derived cache，不是 authority——刪掉重跑就會回來（L10）",
        },
    }
    # 故事頁書架那一列（2026-12-04 使用者「APP 照做」；`webapp.story_shelf`）：後端組好字、API 只照抄與排序。
    # 有故事頁才有這個鍵；讀不到的故事頁（`{absence}`）不上書架——個股頁那一塊照樣說讀不到。呈現用，不進新鮮度身分。
    if story_page is not None and not story_page.get("absence"):
        from webapp.story_shelf import shelf_entry

        payload["overview"]["story"] = shelf_entry(story_page, view, payload["overview"].get("card"))
    # 首頁候選那一行的三格快篩（Phase 9C 第 3 題）：純選取；沒給三條線就沒有這個鍵（舊 artifact 前端當還沒物化）
    if three_lines is not None:
        payload["overview"]["screen"] = _screen_home(three_lines)
    payload["freshness_identity"] = freshness_identity(
        ticker=payload["ticker"], as_of=payload["as_of"],
        point_in_time_mode=str(payload["point_in_time_mode"]),
        research_context_digest=payload["research_context_digest"],
        source_schema_version=str(payload["source_schema_version"]),
        readiness_state=str(payload["readiness"]["state"]),
        refresh_overall=str(payload["refresh"]["overall"]),
    )
    payload["content_digest"] = canonical_digest(payload)
    return payload


def _page_fill(view: Mapping[str, Any], extra: Mapping[str, Any] | None, fill_table: Any, fill_summary: Any,
               version: str) -> dict[str, Any]:
    rows = fill_table(view, extra=extra)
    return {"schema": version, "rows": rows, "summary": fill_summary(rows)}


#: 「做什麼」沒有押的格、改列圖上的節點時最多列幾個（其餘寫「等共 N 個」）。列序是節點 id 的字母序（`seats_from_edges`），不是名次。
WHAT_IT_DOES_SHOWN = 3


def what_it_does(view: Mapping[str, Any], seats: Sequence[str] | None, names: Mapping[str, str],
                 diagrams: Sequence[Mapping[str, Any]] | None,
                 labels_zh: Mapping[str, str] | None = None) -> dict[str, Any]:
    """頁首「做什麼」（個股頁 B0；2026-10-08 使用者：「這個公司在做甚麼東西是我們關注的…像 COHR 就寫個 CW DFB 雷射，
    一目了然」）。純函式。

    兩個來源分開寫（L12）：敘事宣告的 `rides`（押的層或插槽——研究判斷）優先，寫「押在：…」；沒宣告時才列圖上它供貨或
    開發的節點（`seats_from_edges`——圖的事實），寫「圖上它供貨或開發：…」並說敘事還沒宣告押哪一格；兩個都沒有＝具名缺席。
    `seats` 是 None＝圖這一輪讀不到（不是「圖上沒有」，INV-3）。
    `where_line`：這幾個節點在示意圖的哪一格（畫圖器的位置表）；沒有一格畫到就不印（技術鏈那一塊照樣有圖與說明）。
    `labels_zh`：節點的中文名（`alpha.node_labels`）——有就先用（2026-10-29：頁首印英文的層名，使用者看不懂），沒有照圖上的名字。
    只照抄、不排序、不打分。"""
    zh = labels_zh or {}
    rides_line = next((line for line in ((view.get("bet") or {}).get("lines") or ())
                       if str(line.get("key") or "") == "rides"), None)
    rides = [r for r in ((rides_line or {}).get("datum") or {}).get("value") or () if isinstance(r, Mapping)]
    seat_list = [str(n) for n in seats or ()]
    if not rides and seats is None:
        return {"source": None, "line": None, "focus": [], "where": [], "where_line": None,
                "absence": {"kind": "upstream_unavailable",
                            "reason": "圖這一輪讀不到，說不出它供貨或開發哪些節點（敘事也還沒宣告押哪一格）"}}
    if rides:
        source, focus = "rides", [str(r.get("node")) for r in rides]
        line = "押在：" + "、".join(
            f"{zh.get(str(r.get('node'))) or r.get('node_name') or r.get('node')}（{r.get('unit_label') or r.get('unit')}）"
            for r in rides)
    elif seat_list:
        source, focus = "seats", seat_list
        shown = "、".join(zh.get(n) or names.get(n) or n for n in seat_list[:WHAT_IT_DOES_SHOWN])
        more = f" 等共 {len(seat_list)} 個" if len(seat_list) > WHAT_IT_DOES_SHOWN else ""
        line = f"圖上它供貨或開發：{shown}{more}（敘事還沒宣告押哪一格）"
    else:
        return {"source": None, "line": None, "focus": [], "where": [], "where_line": None,
                "absence": {"kind": "not_yet_recorded",
                            "reason": "敘事還沒宣告押哪一格，圖上也還沒有它供貨或開發的節點"}}
    want = set(focus)
    where = []
    for d in diagrams or ():
        hit = [str(b.get("title")) for b in d.get("boxes") or () if want & {str(n) for n in b.get("nodes") or ()}]
        if hit:
            where.append({"diagram": str(d.get("id")), "title": str(d.get("title") or ""), "boxes": hit})
    boxes = [title for w in where for title in w["boxes"]]
    where_line = ("示意圖上在" + "、".join(f"「{t}」" for t in boxes) + "（往下「技術鏈」有圖）") if boxes else None
    return {"source": source, "line": line, "focus": focus, "where": where, "where_line": where_line, "absence": None}


def page_extra_for(ticker: str, layer_notes: Mapping[str, Any] | None,
                  diagrams: Sequence[Mapping[str, Any]] | None = None,
                  demand_anchor: Mapping[str, Any] | None = None,
                  capture: Mapping[str, Any] | None = None,
                  what: Mapping[str, Any] | None = None,
                  path_layers: Mapping[str, Any] | None = None,
                  revenue_mix: Mapping[str, Any] | None = None,
                  bet: Mapping[str, Any] | None = None,
                  reaction: Mapping[str, Any] | None = None) -> dict[str, Any] | None:
    """個股頁填得滿表的頁外輸入：引用這一頁的層說明節點（`layer_notes` state artifact 的 `cited_by.pages`）、
    涵蓋這一頁坐的層的示意圖 id（`diagrams`；None＝這一輪沒讀到示意圖目錄）、需求錨序列（`demand_anchor`：有值的序列 key；
    讀不到或回看的那天不推＝不給這個鍵）、「做什麼」講的節點（`what`）。artifact 讀不到 → 那一個鍵不給
    （那一格印這一輪沒讀到，不是「沒有」）。"""
    extra: dict[str, Any] = {}
    if what is not None and ((what.get("absence") or {}).get("kind")) != "upstream_unavailable":
        extra["what_it_does"] = list(what.get("focus") or ())
    # 路徑上各層：只算錨以外、有年增的節點——只有錨那一節有值不算（否則這一格會恆亮，L14-4）
    path_kind = ((path_layers or {}).get("absence") or {}).get("kind")
    if path_layers is not None and path_kind not in ("upstream_unavailable", "point_in_time_unavailable"):
        extra["path_layers"] = list(path_layers.get("valued_nodes") or ())
    # 營收從哪來：有哪幾種觀測（分部／產品線占比、台股年報地區別、客戶集中度）、有沒有 backlog；讀不到 Engine C＝不給鍵（這一輪沒讀到）
    if revenue_mix is not None and not revenue_mix.get("unread"):
        extra["revenue_mix"] = [s["field"] for s in revenue_mix.get("shares") or ()] + \
            ([revenue_mix["regions"]["field"]] if revenue_mix.get("regions") else []) + \
            (["customer_concentration"] if revenue_mix.get("customers") else [])
        extra["backlog"] = ["backlog"] if revenue_mix.get("backlog") else []
    # 押的那一塊：有值的節點（占比或整家公司）；宣告或營收結構這一輪沒讀到＝不給鍵
    if bet is not None and ((bet.get("absence") or {}).get("kind")) != "upstream_unavailable":
        extra["bet_share"] = [str(item.get("node")) for item in bet.get("items") or () if item.get("value")]
    # 事件之後跟組比：至少有一個窗算得出相對報酬的事件（只有「還沒滿」或沒有組的不算有值）；讀不到＝不給鍵
    if reaction is not None and ((reaction.get("absence") or {}).get("kind")) != "upstream_unavailable":
        extra["event_reaction"] = [str(e.get("key")) for e in reaction.get("events") or ()
                                   if any("relative" in w for r in e.get("reactions") or () for w in r.get("windows") or ())]
    if diagrams is not None:
        extra["diagrams"] = [str(d.get("id")) for d in diagrams]
    absence_kind = ((demand_anchor or {}).get("absence") or {}).get("kind")
    if demand_anchor is not None and absence_kind not in ("upstream_unavailable", "point_in_time_unavailable"):
        extra["demand_anchor"] = [str(s.get("key")) for s in demand_anchor.get("series") or () if s.get("points")]
    capture_kind = ((capture or {}).get("absence") or {}).get("kind")
    if capture is not None and capture_kind not in ("upstream_unavailable", "point_in_time_unavailable"):
        extra["capture_ratio"] = [str(capture.get("anchor_key"))] if capture.get("points") else []
    if layer_notes is None:
        return extra or None
    want = str(ticker).upper()
    nodes = [str(row.get("node")) for row in layer_notes.get("rows") or ()
             if any(str(page.get("ticker") or "").upper() == want
                    for page in ((row.get("cited_by") or {}).get("pages") or ()))]
    return {**extra, "layer_notes": nodes}


def _diagrams_loaded() -> dict[str, Any] | None:
    """技術示意圖目錄（載入＋檢查一次）；讀不到目錄以外的錯 → None（B4 那一格印這一輪沒讀到）。"""
    try:
        return load_diagrams()
    except Exception:  # noqa: BLE001 — 示意圖是呈現，讀不到不該讓判讀讀不到
        return None


def _layer_notes_state(state_store: Any = None) -> dict[str, Any] | None:
    try:
        payload, _fresh = (state_store or StateArtifactStore()).read("layer_notes")
        return payload
    except Exception:  # noqa: BLE001 — 讀不到只讓 B4 那一格說沒讀到
        return None


def readings_context(*, today: date | None = None, as_of: date | None = None) -> dict[str, Any]:
    """讀圖面板與 argument 鏈段的輸入（Phase 2 Step 2.7；3.7 起兩者共用）：**一次**載入圖的邊與讀圖 ledger。

    組法住 `alpha.providers.structure_readings.seat_readings_context`（3.7 搬過去：briefing 的 CLI 也要用，
    而 briefing 不得 import webapp）。讀不到就整份回 `upstream_unavailable`，不回空集合（INV-3）。"""
    from alpha.providers.structure_readings import seat_readings_context

    return seat_readings_context(today=today, as_of=as_of)


def readings_input_for(context: Mapping[str, Any], company_id: str | None,
                       ticker: str | None = None) -> dict[str, Any]:
    """一檔的讀圖面板輸入（切片規則住 `alpha.providers.structure_readings.seat_readings_for`；L16）。

    `ticker`：給了就讀它現行的 `readings/demand_side` abstention（2026-09-30），交給切片規則決定採不採用。"""
    from alpha.providers.structure_readings import demand_side_abstention, seat_readings_for

    declared = demand_side_abstention(ticker) if ticker else None
    return seat_readings_for(context, company_id, demand_side=declared)


def bet_structure(state_store: Any = None) -> dict[str, Any]:
    """首屏「是不是新賭注」的需求錨來源（Phase 7 Step 7.0e）：`structure_table` state artifact 的逐列錨——
    `query.bottleneck.structure_table` 的輸出照抄，**唯一來源**；daily 的 materialize 同一輪先寫它（`--structure-table`
    排在個股頁與候選板之前），所以這裡讀到的是同一輪的那一份，不再連一次圖重算。只帶這一步讀的欄位。
    讀不到＝需求錨這半邊 `upstream_unavailable`（層照比），不是「沒有共用」。"""
    store = state_store or StateArtifactStore()
    try:
        payload, _freshness = store.read("structure_table")
    except ArtifactUnavailable as exc:
        return {"absence": {"kind": "upstream_unavailable",
                            "reason": f"結構表讀不到（{getattr(exc, 'reason', None) or exc}）"}}
    keep = ("company_id", "bottleneck", "bottleneck_name", "demand_anchor", "demand_anchor_name", "anchor_basis")
    return {"rows": [{k: r.get(k) for k in keep} for r in payload.get("rows") or ()],
            "generated_at": payload.get("generated_at")}


def _attach_bet_names(context: Mapping[str, Any]) -> None:
    """「是不是新賭注」會印到的層／插槽補上節點名（只補持有那幾家坐的、結構表沒帶到名字的，例如 `develops` 的插槽）。
    **fail-soft**：圖讀不到就不補——畫面照印 ID；名字只是顯示，不是認知狀態（與 `_attach_ride_node_names` 同一個理由）。"""
    bets = context.get("bets") if isinstance(context, Mapping) else None
    held = (context.get("held") or {}) if isinstance(context, Mapping) else {}
    if not bets or held.get("status") != "ok":
        return
    names = bets.setdefault("names", {})
    layers = bets.get("layers") or {}
    wanted = sorted({n for cid in (held.get("by_company") or {}) for n in layers.get(str(cid), ())} - set(names))
    try:
        found = _graph_node_names(wanted)
    except Exception:  # noqa: BLE001 — 名字補不上不擋 materialize
        return
    for node, name in found.items():
        names.setdefault(node, name)


def candidate_context(tickers: Sequence[str], *, as_of: date | None = None, board: bool = False,
                      state_store: Any = None) -> dict[str, Any]:
    """個股頁候選狀態＋downside 的共用輸入（Phase 3 Step 3.7；接回偏差 21）：**一次**載入 watch registry、thesis
    lifecycle、讀圖對圖、Sheet（readonly）、邊緣判定——與候選板同一個載入函式（`alpha.providers.candidates`）。

    as-of 視角不推：watch registry、Sheet、讀圖對圖都只有「現在」（INV-6：答不出 T 時刻的就明確拒絕）。
    讀不到＝`upstream_unavailable`，不是「不上板」（INV-3）。
    `board=True`：同一輪也要組候選板時載**候選板的超集**，一份同時交給個股頁與 `materialize_candidates`——
    否則同一輪兩次讀 Sheet／FX，兩份快照（3.7 R1 實測：SIVE.ST 的市值兩邊差一次 FX）。
    `state_store`：「是不是新賭注」讀哪一份結構表（Phase 7 Step 7.0e；`bet_structure`）——與這一輪寫 state 的是同一個目錄。"""
    if as_of is not None:
        return {"absence": {"kind": "point_in_time_unavailable",
                            "reason": "as-of 視角不推候選狀態與反證 watch——watch registry、Sheet、讀圖對圖都只有現在（INV-6）"}}
    try:
        from alpha.providers.candidates import candidate_context as load

        context = load(list(tickers), board=board, structure=bet_structure(state_store))
        _attach_bet_names(context)
        return context
    except Exception as exc:  # noqa: BLE001 — 讀不到只讓兩個選配面板說讀不到，其餘照走
        return {"absence": {"kind": "upstream_unavailable",
                            "reason": f"候選狀態的輸入沒讀到（{type(exc).__name__}: {str(exc)[:120]}）——不是「不上板」"}}


def candidate_input_for(context: Mapping[str, Any], view: Any) -> dict[str, Any]:
    """一檔的首屏候選狀態＋downside 輸入：把 read model 已算好的三題與舊判讀反證交給 `page_input`（候選板同一個推導）。"""
    if context.get("absence"):
        return {"absence": dict(context["absence"])}
    tq = getattr(view, "three_questions", None)
    if tq is None or (tq.meta.status == "missing" and tq.meta.absence_kind == "upstream_unavailable"):
        three, note = None, (tq.meta.reason if tq is not None else "read model 沒有接三題")
    else:
        three, note = {"will_it_die": list(tq.will_it_die), "priced_in": list(tq.priced_in),
                       "in_numbers": list(tq.in_numbers)}, None
    try:
        from alpha.providers.candidates import page_input

        return page_input(context, str(view.identity.ticker), view.identity.company_id, three_questions=three,
                          three_questions_note=note)
    except Exception as exc:  # noqa: BLE001 — 一檔推不出只讓這一檔的兩個選配面板說讀不到
        return {"absence": {"kind": "upstream_unavailable",
                            "reason": f"這一檔的候選狀態推不出來（{type(exc).__name__}: {str(exc)[:120]}）"}}


def materialize(ticker: str, *, as_of: date | None = None, scenario: str | None = None,
                store: ArtifactStore | None = None,
                generated_at: datetime | None = None,
                readings: Mapping[str, Any] | None = None,
                candidates: Mapping[str, Any] | None = None,
                layer_notes: Mapping[str, Any] | None = None,
                diagrams: Mapping[str, Any] | None = None,
                node_names: Mapping[str, str] | None = None,
                anchors: Mapping[str, Any] | None = None,
                paths: Mapping[str, Any] | None = None,
                layer_reps: Mapping[str, Any] | None = None,
                events: Mapping[str, Any] | None = None,
                taglines: Mapping[str, Any] | None = None,
                labels_zh: Mapping[str, str] | None = None,
                story_pages: Mapping[str, Any] | None = None,
                graph_provider: Any = None,
                fundamentals_provider: Any = None,
                engine_c_conn: Any = None,
                price_sources: dict[str, str] | None = None,
                three_lines: Mapping[str, Any] | None = None,
                card_states: dict[str, dict[str, Any]] | None = None) -> tuple[Path, dict[str, Any]]:
    """跑一次完整鏈並寫下 artifact。**只有這裡會連 Neo4j／Engine C／private ledger。**

    `price_sources`：給了就記下這一檔的價格從哪來（`PRICE_SOURCES` 三選一；物化結果那一行「價格來源」的計數）。
    `three_lines`：三條線的一輪輸入（`_three_lines_context`；多檔時載一次、快篩整批算一次）；沒給就為這一檔開一份、用完關。
    `card_states`：給了就記下這一檔的卡是哪一種狀態（物化結果那一行「三條線卡」的計數，`three_lines_line`）。

    `readings`：`readings_context()` 的結果（多檔時由 `materialize_many` 載入一次傳進來）；沒給就自己載一次。
    3.7 起它同時餵讀圖面板與 argument 鏈段的需求端（同一份，不各載一次）。
    `candidates`：`candidate_context()` 的結果（同上，多檔載一次）；沒給就為這一檔載一次。
    `node_names`：坐的層的節點名（`_seat_node_names`；多檔時載一次）；沒給就只查這一檔坐的那幾個。
    `anchors`：需求錨序列（`_anchor_context`；多檔時載一次）；沒給就為這一檔載一次。
    `paths`：路徑上各層（`_path_context`；多檔時載一次——每一層一輪只算一次）；沒給就為這一檔載一次。
    `layer_reps`：層代表公司宣告（`_layer_reps_loaded`；多檔時載一次）——押的那一塊用；沒給就為這一檔載一次。
    `events`：事件之後跟組比的一輪輸入（`_event_context`；多檔時載一次）；沒給就為這一檔載一次。
    `taglines`／`labels_zh`：首頁卡片的介紹 ledger（`company_id` → 現行那一筆）與層中文名（多檔時載一次）；沒給就載一次。
    `story_pages`：故事頁的帳（`_story_pages_loaded`；多檔時載一次）；沒給就載一次。
    `graph_provider`／`fundamentals_provider`：圖與 Engine C 的 provider（多檔時開一份共用，由 `materialize_many` 負責關）；
    沒給就由 `fetch_alpha_investment_view` 為這一檔開一份、用完自己關。
    """
    from briefing.alpha_view.sources import fetch_alpha_investment_view
    from briefing.analyst_view import build_analyst_view

    context = readings if readings is not None else readings_context(as_of=as_of)
    view = fetch_alpha_investment_view(ticker, as_of=as_of, include_causal=False, scenario=scenario,
                                       seat_readings=context, graph_provider=graph_provider,
                                       fundamentals_provider=fundamentals_provider)
    candidate_ctx = candidates if candidates is not None else candidate_context([ticker], as_of=as_of)
    analyst = build_analyst_view(view, readings=readings_input_for(context, view.identity.company_id,
                                                                        str(view.identity.ticker)),
                                 candidate=candidate_input_for(candidate_ctx, view))
    notes_state = layer_notes if layer_notes is not None else _layer_notes_state()
    loaded = diagrams if diagrams is not None else _diagrams_loaded()
    seats = ((context or {}).get("seats") or {}).get(view.identity.company_id) or ()
    page_diagrams = None if loaded is None else diagrams_for_nodes(loaded, seats)
    names = node_names if node_names is not None else _seat_node_names({"seats": {"_": list(seats)}})
    anchor_ctx = anchors if anchors is not None else _anchor_context(as_of)
    shared_conn = engine_c_conn if engine_c_conn is not None else getattr(fundamentals_provider, "conn", None)
    demand = _page_demand_anchor(anchor_ctx, candidate_ctx, view.identity.company_id)
    capture = _page_capture(str(view.identity.ticker or ticker), demand, as_of, conn=shared_conn)
    analyst_dict = analyst.to_dict()
    graph_read = isinstance((context or {}).get("seats"), Mapping)        # 讀圖 context 讀不到＝說不出坐哪幾格（不是「沒有」）
    zh = labels_zh if labels_zh is not None else node_labels_zh()
    what = what_it_does(analyst_dict, seats if graph_read else None, names, page_diagrams, zh)
    path_ctx = paths if paths is not None else _path_context(as_of, context, anchor_ctx, None)
    path_layers = _page_path_layers(path_ctx, view.identity.company_id, what)
    mix = _page_revenue_mix(str(view.identity.ticker or ticker), as_of, conn=shared_conn)
    reps = layer_reps if layer_reps is not None else _layer_reps_loaded(as_of)
    bet = _page_bet_share(what, reps, view.identity.company_id, mix, names)
    event_ctx = events if events is not None else _event_context()
    reaction = _page_event_reaction(str(view.identity.ticker or ticker), view.identity.company_id, analyst_dict,
                                    event_ctx, as_of)
    tags = taglines if taglines is not None else _taglines_loaded()
    story = _page_story(str(view.identity.ticker or ticker), view.identity.company_id,
                        story_pages if story_pages is not None else _story_pages_loaded(), event_ctx, as_of)
    prices = _close_series(ticker, conn=shared_conn, as_of=as_of)
    if price_sources is not None:
        price_sources[str(ticker)] = str(prices.get("source") or "none")
    own_lines = three_lines is None
    lines_ctx = _three_lines_context([ticker], as_of=as_of) if own_lines else three_lines
    try:
        lines = _page_three_lines(str(ticker), lines_ctx)
    finally:
        if own_lines:
            _close_three_lines(lines_ctx)
    if card_states is not None:
        card_states[str(ticker)] = {"status": lines["card"]["status"], "possibly_stale": bool(lines["card"].get("possibly_stale")),
                                    "screen": "absent" if (lines.get("screen") or {}).get("absence") else "ok"}
    payload = materialize_view(analyst_dict, generated_at=generated_at,
                               price_series=[{"session_date": r["session_date"], "close": r["close"]}
                                             for r in (prices.get("rows") or ())[-PRICE_SERIES_SESSIONS:]],
                               price_top=build_price_top(prices),
                               page_extra=page_extra_for(ticker, notes_state, page_diagrams, demand, capture, what,
                                                         path_layers, mix, bet, reaction),
                               diagrams=page_diagrams,
                               node_names={str(n): names[str(n)] for n in seats if str(n) in names},
                               demand_anchor=demand, capture=capture, what_it_does=what, path_layers=path_layers,
                               revenue_mix=mix, bet_share=bet, event_reaction=reaction,
                               tagline=tags.get(str(view.identity.company_id)) if view.identity.company_id else None,
                               labels_zh=zh, story_page=story, three_lines=lines)
    target = store or ArtifactStore()
    return target.write(payload), payload


def reading_zones() -> list[dict[str, Any]]:
    """「圖」頁的三區（2026-10-28 使用者照推薦；brainstorm `2026-10-28-app-attention-ia.md` 定案 6：骨架＝層）。
    「押得下去」＝讀圖判這一層換不掉或量的那兩種判讀（`alpha.providers.briefs.BETTABLE_READING_KINDS`——同一句話只有一份，L16；
    2026-11-03 前與可開的起始門同一份，起始門多收了判不出，兩句話分開——判不出的層照樣在「還判不出」）；
    每一種判讀恰好落在一區，新增判讀種類沒進任何一區就紅（`tests/test_webapp_graph_page.py`），不會從圖頁安靜消失（INV-3）。
    區序是閱讀順序，不是名次；區內照節點 id 的字母序。"""
    from alpha.providers.briefs import BETTABLE_READING_KINDS
    from alpha.structure_reading.contracts import READING_KINDS

    return [
        {"key": "bettable", "label": "押得下去的層（判量或換不掉）", "expanded": True,
         "kinds": [kind for kind in READING_KINDS if kind in BETTABLE_READING_KINDS]},
        {"key": "undecided", "label": "還判不出的層——研究下一步多半在這裡", "expanded": True, "kinds": ["undecided"]},
        {"key": "not_opportunity", "label": "不是機會的層（判都不是：這個位置本來就不卡）", "expanded": False,
         "kinds": ["neither"]},
    ]


def _taglines_loaded() -> dict[str, Any]:
    """首頁介紹 ledger 的現行那一筆（`company_id` → 紀錄）。讀不到＝空——卡片退到層名或「還沒寫介紹」，不擋 materialize。
    壞行由 `python -m alpha taglines --list` 印出（ledger 自己的帳），這裡不吞也不重報。"""
    try:
        from alpha.providers.taglines import current_taglines

        current, _errors = current_taglines()
        return current
    except Exception:  # noqa: BLE001 — 介紹是呈現，讀不到不該讓判讀讀不到
        return {}


def _event_context() -> dict[str, Any] | None:
    """事件之後跟組比的一輪輸入（多檔載一次）：Event Watch registry、leads、thesis lifecycle。任一讀不到 → None（＝這一輪沒讀到）。
    回看（as-of）時用同一份現在的 registry——`woken_by.at` 與事件日由 `alpha.providers.event_reaction` 按 as-of 濾。"""
    try:
        from engine_b import event_watch as ew
        from engine_b import leads as leads_mod
        from engine_b.disproof import load_lifecycle

        return {"watches": list(ew.load_watches().get("watches") or ()), "leads": dict(leads_mod.load().get("leads") or {}),
                "lifecycle": load_lifecycle()}
    except Exception:  # noqa: BLE001 — 讀不到只讓 B5 那一格說讀不到
        return None


def _story_pages_loaded() -> dict[str, Any]:
    """故事頁的帳（Phase 8 Step 8.2；多檔載一次）：`company_id` → 現行那一列。讀不到＝`absence`（每一檔的故事那一塊說讀不到，
    其餘照寫）；壞行由 `python -m alpha story-page list` 印（帳自己的事），這裡只數。"""
    try:
        from alpha.providers.story_pages import current_pages

        pages, errors = current_pages()
    except Exception as exc:  # noqa: BLE001 — 讀不到只讓故事那一塊說讀不到
        return {"absence": {"kind": "upstream_unavailable",
                            "reason": f"故事頁的帳沒讀到（{type(exc).__name__}: {str(exc)[:120]}）"}}
    # 書架「寫之後新一手入庫」（webapp.story_shelf）：沒有故事頁就不必讀
    return {"pages": pages, "bad_lines": len(errors), "raw": _raw_excerpts_by_company() if pages else None}


def _raw_excerpts_by_company(root: Path | None = None) -> dict[str, Any]:
    """`library/raw` 的原文節錄 → 公司與入庫時刻（故事頁書架「寫之後新一手入庫」用；多檔載一次）。

    公司：檔名對名冊（failure log #138 那一套：`engine_b.event_watch.raw_name_keys`／`raw_entities`，只收名冊寫明的寫法、不猜）。
    入庫時刻：檔案修改時間與 git 第一次加入（`git log --diff-filter=A`）**取早的那一個**——研究 session 先存檔、寫頁、最後才
    commit（2026-12-04 實測 1802.TW：存檔 08:42、頁 09:58、commit 12:40；只看 commit 會把寫頁時手上就有的節錄報成寫之後）；
    新 clone 或後來改過的檔，修改時間晚於 commit，取早的就落回 commit。還沒 commit 的只有修改時間。
    `.meta.json` 是節錄的附檔，不算一份。讀不到＝`{"absence": …}`（書架那一格寫「沒比到」，不是 0）。"""
    import subprocess

    base = root or Path(__file__).resolve().parents[1]
    try:
        from engine_b.event_watch import raw_entities, raw_name_keys
        from identity.registry import get_registry

        # 唯讀、不連網；照 daily 保險檢查的寫法帶 core.fsmonitor=false（`crons.daily_task.GIT_SAFE`：那個設定會讓 git 執行外部程式）
        log = subprocess.run(["git", "-c", "core.fsmonitor=false", "--no-pager", "log", "--diff-filter=A", "--name-only",
                              "--format=@@%cI", "--", "library/raw"],
                             cwd=base, capture_output=True, text=True, encoding="utf-8", timeout=120, check=True).stdout
        added: dict[str, str] = {}
        stamp = None
        for line in log.splitlines():
            if line.startswith("@@"):
                stamp = line[2:].strip()
            elif line.strip().startswith("library/raw/") and stamp:
                added[Path(line.strip()).name] = stamp
        keys = raw_name_keys(get_registry())
        by_company: dict[str, list[dict[str, str]]] = {}
        for path in sorted((base / "library" / "raw").iterdir()):
            if not path.is_file() or path.name.endswith(".meta.json"):
                continue
            moments = [datetime.fromtimestamp(path.stat().st_mtime, timezone.utc)]
            if added.get(path.name):
                moments.append(datetime.fromisoformat(added[path.name]))
            at = min(moments).isoformat()
            for company_id in raw_entities(path.name, keys):
                by_company.setdefault(company_id, []).append({"name": path.name, "added_at": at})
        return {"by_company": by_company}
    except Exception as exc:  # noqa: BLE001 — 讀不到只讓書架那一格說沒比到
        return {"absence": {"kind": "upstream_unavailable",
                            "reason": f"原文節錄的入庫時刻沒讀到（{type(exc).__name__}: {str(exc)[:120]}）"}}


def _page_story(ticker: str, company_id: str | None, loaded: Mapping[str, Any],
                event_ctx: Mapping[str, Any] | None, as_of: date | None, *,
                root: Path | None = None, brief_loader: Any = None) -> dict[str, Any] | None:
    """一檔的故事頁格（plan §2.7）：沒有故事頁＝None；有但讀不到或沒過第二次檢查（E1–E4）＝`{absence}`——只有故事那一塊
    說讀不到，整份物化檔照寫。等待的狀態用這一輪已載入的等待 registry（`_event_context` 那一份）。
    `root`／`brief_loader`：片段路徑的根與現行敘事的讀法（測試注入；預設是 repo 與敘事帳）。"""
    if loaded.get("absence"):
        return {"absence": dict(loaded["absence"])}
    record = (loaded.get("pages") or {}).get(str(company_id)) if company_id else None
    if record is None:
        return None
    if as_of is not None:
        return {"absence": {"kind": "point_in_time_unavailable",
                            "reason": "as-of 視角不推故事頁——它的等待狀態與現行敘事只有現在（INV-6）"}}
    from alpha.errors import ContractViolation
    from alpha.narrative.story_page import fragment_problems
    from alpha.providers import story_pages as sp

    try:
        html = sp.read_html(record, root=root)
    except ContractViolation as exc:
        return {"absence": {"kind": "invalidated", "reason": str(exc)[:200]}}
    problems = fragment_problems(html)
    if problems:
        return {"absence": {"kind": "invalidated",
                            "reason": "片段沒過物化時的第二次檢查：" + "；".join(f.line() for f in problems[:3])}}
    try:
        brief = sp.current_brief(ticker, brief_loader=brief_loader)
    except Exception as exc:  # noqa: BLE001 — 敘事讀不到：故事照印，對版那一格說沒核
        brief, brief_note = None, f"現行敘事沒讀到（{type(exc).__name__}）"
    else:
        brief_note = None
    watches = None
    if event_ctx is not None:
        watches = {str(w.get("watch_id")): w for w in event_ctx.get("watches") or () if isinstance(w, Mapping)}
    decl = record.get("declaration") or {}
    current_id = str(brief.brief_id) if brief is not None else None
    current_on = brief.created_on.isoformat() if brief is not None else None
    stale = brief_note is None and sp.page_status(record, current_id) != "current"
    from webapp.story_shelf import story_since

    since = story_since(record, company_id=company_id, stale=stale, current_brief_id=current_id,
                        current_brief_on=current_on,
                        watches=list(event_ctx.get("watches") or ()) if event_ctx is not None else None,
                        raw=loaded.get("raw"))
    return {
        "page_id": record["page_id"], "kind": record["kind"], "created_at": record["created_at"],
        "brief_id": record["brief_id"], "current_brief_id": current_id,
        "current_brief_on": current_on,
        "brief_note": brief_note,
        "stale": stale,
        "rides": [str(node) for node in decl.get("rides") or ()], "since": since,
        "written_on": decl.get("written_on"), "checklist_version": decl.get("checklist_version"),
        "prices_seen": list(decl.get("prices_seen") or ()), "price_as_of": decl.get("price_as_of"),
        "visible_chars": record.get("visible_chars"), "html": html,
        "waits": sp.wait_states(record, watches),
        "gaps": [] if brief_note else sp.page_gaps(record, brief),
        "self_eval": dict(decl.get("self_eval") or {}), "key_question": decl.get("key_question"),
    }


def _page_event_reaction(ticker: str, company_id: str | None, analyst_dict: Mapping[str, Any],
                         context: Mapping[str, Any] | None, as_of: date | None) -> dict[str, Any]:
    """一頁的「事件之後跟組比」（`alpha.providers.event_reaction`）；檢核點取頁上 research 面板照抄的那幾個。"""
    if context is None:
        return {"events": [], "total": 0, "absence": {"kind": "upstream_unavailable",
                                                      "reason": "等待 registry 或 leads 這一輪沒讀到"}}
    try:
        from alpha.providers.briefs import read_brief_records
        from alpha.providers.event_reaction import page_event_reaction

        records, _problems = read_brief_records(ticker)
        checkpoints = ((analyst_dict.get("research") or {}).get("checkpoints")) or ()
        return page_event_reaction(ticker, company_id, as_of=as_of or date.today(), context=context,
                                   brief_records=records, checkpoints=checkpoints)
    except Exception as exc:  # noqa: BLE001 — 事件反應是 B5 的一格，算不出來不擋整份判讀
        return {"events": [], "total": 0, "absence": {
            "kind": "upstream_unavailable", "reason": f"事件反應算不出來（{type(exc).__name__}: {str(exc)[:120]}）"}}


def _layer_reps_loaded(as_of: date | None) -> dict[str, Any]:
    """層代表公司宣告：as-of 那天的現行（`select_current`，INV-6）。讀不到 → `{"declarations": None}`（＝這一輪沒讀到）。"""
    from alpha.providers.layer_reps import current_declarations

    try:
        declarations, _book = current_declarations(as_of=as_of)
    except Exception:  # noqa: BLE001 — 宣告讀不到只讓押的那一塊說讀不到
        return {"declarations": None}
    return {"declarations": declarations}


def _page_bet_share(what: Mapping[str, Any] | None, reps: Mapping[str, Any] | None, company_id: str | None,
                    mix: Mapping[str, Any] | None, names: Mapping[str, str] | None) -> dict[str, Any]:
    """一頁的「押的那一塊占營收多少」（`alpha.revenue_mix.bet_share`）：只看敘事押的層（rides）——圖上坐的節點不是押注。"""
    from alpha.revenue_mix import bet_share

    if (mix or {}).get("unread"):
        return {"items": [], "absence": {"kind": "upstream_unavailable", "reason": "營收結構這一輪沒讀到"}}
    rides = list((what or {}).get("focus") or ()) if (what or {}).get("source") == "rides" else []
    return bet_share(rides, (reps or {}).get("declarations"), str(company_id or ""), (mix or {}).get("shares") or (),
                     node_names=names, conflicts=(mix or {}).get("conflicts") or ())


def _page_revenue_mix(ticker: str, as_of: date | None, *, conn: Any = None) -> dict[str, Any]:
    """一頁的「營收從哪來」（個股頁 S3d；`alpha.providers.revenue_mix`）。讀不到 Engine C → `unread`（那幾格印這一輪沒讀到，
    不是「沒有紀錄」）。`conn`：批次物化傳入的共用唯讀連線；未傳時自行開關。"""
    from alpha.providers.revenue_mix import revenue_mix
    from engine_c.db import get_conn

    owned = conn is None
    if owned:
        try:
            conn = get_conn()
        except Exception as exc:  # noqa: BLE001 — 營收結構是 B3 的一格，讀不到不擋整份判讀
            return {"shares": [], "regions": None, "customers": None, "backlog": None, "conflicts": [], "absences": {},
                    "unread": {"kind": "upstream_unavailable", "reason": f"Engine C 讀不到（{type(exc).__name__}）"}}
    try:
        return revenue_mix(conn, ticker, as_of=as_of)
    except Exception as exc:  # noqa: BLE001
        return {"shares": [], "regions": None, "customers": None, "backlog": None, "conflicts": [], "absences": {},
                "unread": {"kind": "upstream_unavailable", "reason": f"營收結構讀不到（{type(exc).__name__}: {str(exc)[:120]}）"}}
    finally:
        if owned and conn is not None:
            conn.close()


def _path_context(as_of: date | None, readings: Mapping[str, Any] | None, anchor_ctx: Mapping[str, Any] | None,
                  state_store: Any = None) -> dict[str, Any]:
    """路徑上各層（個股頁 S3c）的一輪輸入：結構表的鏈（同一輪 `--structure-table` 寫下的 artifact）、層代表公司宣告、名冊、
    Engine C 的營收與匯率——每一層一輪只算一次。回看（as_of）整格 point_in_time_unavailable：結構表、坐的層、代表公司宣告都只有
    現在的版本（INV-6，與錨、吃到多少一致）。任何一個上游讀不到＝整格這一輪沒讀到，不是「沒有」。"""
    from alpha.path_layers import PAGE_ABSENCES, absent

    if as_of is not None:
        return {"absence": absent("point_in_time", PAGE_ABSENCES)}
    try:
        structure, _fresh = (state_store or StateArtifactStore()).read("structure_table")
    except Exception as exc:  # noqa: BLE001 — 讀不到只讓這一格說讀不到
        return {"absence": absent("structure_unread", PAGE_ABSENCES, f"這一輪沒讀到結構表（{type(exc).__name__}）")}
    if structure.get("absence") or not isinstance(structure.get("rows"), list):
        return {"absence": absent("structure_unread", PAGE_ABSENCES)}
    from alpha.providers.layer_reps import current_declarations
    from alpha.providers.path_layers import path_context
    from engine_c.db import get_conn
    from identity.registry import get_registry

    try:
        declarations, _book = current_declarations()
    except Exception:  # noqa: BLE001 — 宣告 ledger 讀不到：每一層照寫讀不到（不是「沒宣告」）
        declarations = None
    seats = (readings or {}).get("seats") if isinstance((readings or {}).get("seats"), Mapping) else {}
    try:
        conn = get_conn()
    except Exception as exc:  # noqa: BLE001
        return {"absence": absent("structure_unread", PAGE_ABSENCES, f"Engine C 讀不到（{type(exc).__name__}）")}
    try:
        ctx = path_context(conn, structure_rows=structure["rows"], seats=seats, declarations=declarations,
                           registry=get_registry(), anchor_ctx=anchor_ctx, as_of=date.today())
    except Exception as exc:  # noqa: BLE001 — 路徑是 B2 的一格，算不出來不擋整份判讀
        return {"absence": absent("structure_unread", PAGE_ABSENCES,
                                  f"路徑上各層算不出來（{type(exc).__name__}: {str(exc)[:120]}）")}
    finally:
        conn.close()
    return {**ctx, "structure_as_of": structure.get("generated_at"), "absence": None}


def _page_path_layers(ctx: Mapping[str, Any] | None, company_id: str | None,
                      what: Mapping[str, Any] | None) -> dict[str, Any]:
    """一頁的「路徑上各層」（`alpha.path_layers.page_path`）；一輪的輸入讀不到就照抄那個缺席。"""
    from alpha.path_layers import page_path

    ctx = ctx or {}
    if ctx.get("absence"):
        return {"paths": [], "hops": {}, "counts": {}, "absence": dict(ctx["absence"])}
    paths, dropped = (ctx.get("paths_by_company") or {}).get(str(company_id), ([], {"no_chain": 0, "input_side": 0}))
    page = page_path(paths, dropped, ctx.get("hops") or {}, page_company=str(company_id),
                     focus=(what or {}).get("focus") or (), in_structure=str(company_id) in (ctx.get("companies") or ()))
    return {**page, "as_of": ctx.get("as_of"), "structure_as_of": ctx.get("structure_as_of")}


def _anchor_context(as_of: date | None) -> dict[str, Any]:
    """需求錨序列（個股頁 S3a；取數 `alpha.providers.demand_anchor`、組法 `alpha.demand_anchor`）：一輪載入一次
    （as-of T 只用 `filed ≤ T` 的申報）。讀不到 Engine C 或設定 → `{"absence": …}`——B2「錨的變化」印這一輪沒讀到，不是「沒有成長」。"""
    from alpha.providers.demand_anchor import anchor_context
    from engine_c.db import get_conn

    try:
        conn = get_conn()
    except Exception as exc:  # noqa: BLE001 — 錨是 B2 的一格，讀不到不擋整份判讀
        return {"absence": {"kind": "upstream_unavailable", "reason": f"Engine C 讀不到（{type(exc).__name__}: {str(exc)[:120]}）"}}
    try:
        return anchor_context(conn, as_of=as_of or date.today())
    finally:
        conn.close()


def _page_demand_anchor(anchor_ctx: Mapping[str, Any] | None, candidate_ctx: Mapping[str, Any] | None,
                        company_id: str | None) -> dict[str, Any]:
    """一頁的「錨的變化」：這家公司在結構表走到的需求錨（候選輸入 `bets.anchors`，與「是不是新賭注」同一份）→ 對到的序列。
    結構表的錨讀不到（或回看的那天不推）＝讀不到，不是「走不到錨」（L12）。"""
    from alpha.demand_anchor import page_anchor

    ctx = candidate_ctx if isinstance(candidate_ctx, Mapping) else {}
    bets = ctx.get("bets") if isinstance(ctx.get("bets"), Mapping) else None
    if ctx.get("absence") or bets is None or bets.get("anchors_absence"):
        source = ctx.get("absence") or (bets or {}).get("anchors_absence") or {}
        kind = source.get("kind") if source.get("kind") == "point_in_time_unavailable" else "upstream_unavailable"
        return {"anchors": [], "series": [], "absence": {
            "kind": kind, "reason": f"結構表的需求錨這一輪讀不到（{source.get('reason') or '候選輸入沒有需求錨'}）"}}
    return page_anchor(anchor_ctx, (bets.get("anchors") or {}).get(str(company_id)), bets.get("names"))


def _page_capture(ticker: str, demand: Mapping[str, Any] | None, as_of: date | None, *,
                  conn: Any = None) -> dict[str, Any]:
    """一頁的「吃到多少」（個股頁 S3b；`alpha.providers.capture`）：公司同一曆季的營收（換美元）÷ 錨。
    讀不到 Engine C → 這一格印這一輪沒讀到（不是「吃到 0」）。`conn`：批次物化共用唯讀連線；未傳時自行開關。"""
    from alpha.providers.capture import page_capture
    from engine_c.db import get_conn

    owned = conn is None
    if owned:
        try:
            conn = get_conn()
        except Exception as exc:  # noqa: BLE001 — 吃到多少是 B2 的一格，讀不到不擋整份判讀
            return {"points": [], "gaps": [], "absence": {"kind": "upstream_unavailable",
                                                          "reason": f"Engine C 讀不到（{type(exc).__name__}）"}}
    try:
        return page_capture(conn, ticker, demand, as_of=as_of or date.today())
    except Exception as exc:  # noqa: BLE001
        return {"points": [], "gaps": [], "absence": {"kind": "upstream_unavailable",
                                                      "reason": f"吃到多少算不出來（{type(exc).__name__}: {str(exc)[:120]}）"}}
    finally:
        if owned and conn is not None:
            conn.close()


def _seat_node_names(context: Mapping[str, Any] | None) -> dict[str, str]:
    """讀圖 context 裡每一個坐的節點在圖上的名字（個股頁「技術鏈」的展開印名字、不印 `tech:…` ID；2026-10-08）。
    **fail-soft**：圖讀不到就回空——畫面照印 ID；名字只是顯示，不是認知狀態（與 `_attach_ride_node_names` 同一個理由）。"""
    nodes = sorted({str(n) for seats in ((context or {}).get("seats") or {}).values() for n in seats or ()})
    try:
        return _graph_node_names(nodes)
    except Exception:  # noqa: BLE001 — 名字補不上不擋 materialize
        return {}


def _close_series(ticker: str, *, conn: Any = None, as_of: date | None = None,
                  fetch: Any = None) -> dict[str, Any]:
    """這檔自己的日線（最多三年，升序）與它從哪來：`{"rows", "source", "last_bar", "reason"}`。

    ⚠ 2026-12-09（Phase 9C Step 9C.1）：**先讀本機**（Engine C `price_history`，`alpha.providers.close_series.local_close_series`；
    唯讀、零網路）；本機一列都沒有的檔才退回原本的連外抓取（`fetch_close_series`，只取已收盤的交易日）。`source` 是 `PRICE_SOURCES`
    三選一，物化結果逐檔計數。回看視角（`as_of`）本機照 `bar_date ≤ T` 取；**不連外**——連外只有現在的價（INV-6；
    舊版回看時照樣抓今天的價）。抓失敗只是沒有線，**不讓整份 artifact 失敗**（價格是脈絡）。
    `conn`：批次物化共用的唯讀連線（每檔重開會觸發 Windows 權限檢查子行程，failure log #108）；未傳時自行開關。
    """
    from datetime import timedelta

    from alpha.providers.close_series import fetch_close_series, local_close_series

    day = as_of or date.today()
    last: dict[str, str | None] = {}
    rows: list[dict[str, Any]] = []
    local_reason = None
    owned = conn is None
    try:
        if owned:
            from engine_c.db import get_conn

            conn = get_conn()
        rows = list(local_close_series(conn, [ticker], as_of=day, start=day - timedelta(days=PRICE_TOP_LOOKBACK_DAYS),
                                       last_bars=last).get(ticker) or ())
    except Exception as exc:  # noqa: BLE001 — 本機讀不到退回連外，理由照記
        local_reason = f"本機日線讀不到（{type(exc).__name__}: {str(exc)[:80]}）"
    finally:
        if owned and conn is not None:
            close = getattr(conn, "close", None)
            if callable(close):
                close()
    if rows:
        return {"rows": rows, "source": "local", "last_bar": last.get(ticker), "reason": None}
    reason = local_reason or "本機日線沒有這一檔"
    if as_of is not None:
        return {"rows": [], "source": "none", "last_bar": None,
                "reason": f"{reason}；回看視角不連外（連外只有現在的價，INV-6）"}
    try:
        online = list((fetch or fetch_close_series)([ticker], sessions=PRICE_TOP_ONLINE_SESSIONS).get(ticker) or ())
    except Exception:  # noqa: BLE001 — 價格是脈絡，缺了不該讓判讀讀不到
        online = []
    if not online:
        return {"rows": [], "source": "none", "last_bar": None, "reason": f"{reason}；連外也沒抓到"}
    unit, currency = _registry_price_units(ticker)
    return {"rows": [{**r, "close_raw": None, "quote_unit": unit, "settlement_currency": currency} for r in online],
            "source": "online", "last_bar": None, "reason": reason}


def price_sources_line(sources: Mapping[str, str]) -> str:
    """物化結果那一行（INV-3：連外與都沒有的逐檔列名）。"""
    by: dict[str, list[str]] = {key: [] for key in PRICE_SOURCES}
    for ticker, source in sorted(sources.items()):
        by.setdefault(source, []).append(ticker)
    parts = [f"本機 {len(by['local'])} 檔"]
    for key, word in (("online", "連外"), ("none", "都沒有")):
        names = by.get(key) or []
        parts.append(f"{word} {len(names)} 檔" + (f"（{'、'.join(names)}）" if names else ""))
    return "價格來源：" + "／".join(parts)


def _registry_price_units(ticker: str) -> tuple[str | None, str | None]:
    """連外退回時的報價單位與結算幣別：照名冊（與本機日線寫入時同一個來源，`engine_c.history_backfill._registry_units`）。
    名冊沒有這一檔＝兩個 None（前端印「單位不明」，不猜）。"""
    try:
        from identity.registry import get_registry

        registry = get_registry()
        company_id = registry.company_id_for_ticker(ticker)
        company = registry.company(company_id) if company_id else None
    except Exception:  # noqa: BLE001
        return None, None
    return (getattr(company, "market_quote_unit", None), getattr(company, "market_currency", None))


# ---------------------------------------------------------------------------
# 三條線卡與快篩（Phase 9C Step 9C.2）：每天用當天的價現算、放進 artifact——帳上只有假設檔，沒有算好的線（9B 的規矩）
# ---------------------------------------------------------------------------

#: 個股頁那一格卡的四種狀態（`alpha.providers.three_lines.CARD_VIEW_STATUS` 三種＋這一輪沒算）。「沒算」和「讀不到」不同形（L12）：
#: 前者是這一輪的事（回看視角、取數那一側開不了），後者是帳上那一版或它的片段不符合契約。
THREE_LINES_CARD_STATUS: dict[str, str] = {
    "ok": "有卡（照當天的價格現算）",
    "no_card": "還沒有三條線卡",
    "unreadable": "三條線卡讀不到",
    "not_computed": "這一輪沒算三條線卡",
}
#: 首頁那一行印的三格（使用者 2026-12-09 第 3 題）；其餘六格點開才印。順序照 `SCREEN_CELLS`，不另排。
SCREEN_HOME_CELLS: tuple[str, ...] = ("drawdown_52w", "pe_next", "asked_net_margin")


def _three_lines_context(tickers: Sequence[str], *, as_of: date | None) -> dict[str, Any]:
    """一輪物化共用一份：設定、名冊、Engine C 唯讀連線（`open_readonly`，不跑建表）與整批快篩表（只算一次）。

    回看視角不算（`point_in_time_unavailable`）——假設檔帳與現價只有現在（INV-6）；設定、名冊或連線開不了＝整批說沒算，
    每一頁那一格都印同一句理由（不是「沒有卡」）。連線由呼叫端用 `_close_three_lines` 關。"""
    if as_of is not None:
        return {"absence": {"kind": "point_in_time_unavailable",
                            "reason": "回看視角不算三條線卡與快篩——假設檔的帳與現價只有現在（INV-6）"}}
    try:
        from alpha.providers import three_lines as tl
        from identity.registry import get_registry

        config = tl.load_config()
        registry = get_registry()
        conn = tl.open_readonly()
    except Exception as exc:  # noqa: BLE001 — 開不了就整批具名缺席，不擋整份物化
        return {"absence": {"kind": "upstream_unavailable",
                            "reason": f"三條線的設定、名冊或 Engine C 開不了（{type(exc).__name__}: {str(exc)[:160]}）"}}
    today = date.today()
    ctx: dict[str, Any] = {"conn": conn, "registry": registry, "config": config, "today": today}
    try:
        table = tl.screen_table(list(tickers), today=today, conn=conn, registry=registry, config=config)
    except Exception as exc:  # noqa: BLE001 — 快篩整張算不出來：卡照算，快篩那一格具名缺席
        ctx["screen_absence"] = {"kind": "upstream_unavailable",
                                 "reason": f"快篩這一輪算不出來（{type(exc).__name__}: {str(exc)[:160]}）"}
    else:
        ctx["screen_as_of"] = table["as_of"]
        ctx["screen_rows"] = {str(row.get("ticker")): row for row in table["rows"]}
    return ctx


def _close_three_lines(ctx: Mapping[str, Any] | None) -> None:
    close = getattr((ctx or {}).get("conn"), "close", None)
    if callable(close):
        close()


def _card_fragment_problems(html: str) -> list[str]:
    """卡的片段在物化時先過一次故事頁同一份白名單（`alpha.narrative.story_page`；故事片段三道檢查的第二道）。"""
    from alpha.narrative.story_page import MAX_HTML_BYTES, parse_fragment, whitelist_problems

    if len(html.encode("utf-8")) > MAX_HTML_BYTES:
        return [f"片段超過 {MAX_HTML_BYTES:,} bytes"]
    root, problems = parse_fragment(html)
    return [finding.line() for finding in (*problems, *whitelist_problems(root))]


def _page_card(ticker: str, ctx: Mapping[str, Any]) -> dict[str, Any]:
    """一檔的三條線卡格：`card_view`（帳上的假設檔＋當下現價現算）→ `card_blocks` 拆四塊 → 白名單檢查。四種狀態見 `THREE_LINES_CARD_STATUS`。"""
    from alpha.providers import three_lines as tl
    from alpha.three_lines_page import CARD_BLOCK_PLACES, card_blocks, card_summary

    try:
        view = tl.card_view(ticker, today=ctx["today"], conn=ctx["conn"], registry=ctx["registry"], config=ctx["config"])
    except Exception as exc:  # noqa: BLE001 — 一檔算不出來不擋整份物化
        return {"status": "not_computed", "absence_kind": "upstream_unavailable",
                "reason": f"三條線卡這一輪算不出來（{type(exc).__name__}: {str(exc)[:160]}）"}
    if view.get("status") != "ok":
        return {"status": str(view.get("status")), "absence_kind": view.get("absence_kind"), "reason": view.get("reason"),
                "card_id": view.get("card_id"), "revision": view.get("revision")}
    head = {"card_id": view["card_id"], "revision": view["revision"], "created_at": view.get("created_at"),
            "revision_reason": view.get("revision_reason")}
    try:
        blocks = card_blocks(view)
        summary = card_summary(view)
    except Exception as exc:  # noqa: BLE001 — 卡算得出、排不出來：那一版的片段讀不到
        return {"status": "unreadable", "absence_kind": "invalidated", **head,
                "reason": f"卡的片段排不出來（{type(exc).__name__}: {str(exc)[:160]}）"}
    for key, _title in CARD_BLOCK_PLACES:
        problems = _card_fragment_problems(blocks[key])
        if problems:
            return {"status": "unreadable", "absence_kind": "invalidated", **head,
                    "reason": f"卡的片段（{key}）沒過物化時的白名單檢查：" + "；".join(problems[:3])}
    stale = view.get("stale") or {}
    price, price_age = view.get("price") or {}, stale.get("price") or {}
    return {
        "status": "ok", **head,
        "track": {"value": (view.get("track") or {}).get("value"), "label": (view.get("track") or {}).get("label")},
        # 卡的現價（快照那一根，`financial_snapshots`）——和頂端價格格（本機日線的原始收盤）可能不是同一天：各印各的日期，不對齊（9B 的口徑）
        "price_as_of": price.get("as_of"), "price_absence_kind": price.get("absence_kind"),
        "price_age_days": price_age.get("age_days"), "price_stale": bool(price_age.get("stale")),
        # 財報期舊了沒（`stale_state`，9B 的判法）——待做清單「三條線卡該改版」數的是這一個，不含現價舊
        "stale_state": stale.get("state"), "stale_detail": stale.get("detail"),
        "balance_sheet_period_end": stale.get("balance_sheet_period_end"), "newest_period_end": stale.get("newest_period_end"),
        "possibly_stale": stale.get("state") not in (None, "fresh") or bool(price_age.get("stale")),
        # 個股頁頂端那一列（2026-12-09 讀①：已定價與三條線合成一列）：① 低谷、② 現價買到哪一年的共識、③ 每個做滿情境要的
        # 和共識並排——字由 `alpha.three_lines_page.card_summary` 排好，前端照印（L16）
        "summary": summary,
        "blocks": [{"section": key, "title": title, "html": blocks[key]} for key, title in CARD_BLOCK_PLACES],
    }


def _page_three_lines(ticker: str, ctx: Mapping[str, Any] | None) -> dict[str, Any]:
    """一檔的三條線格：`{card, screen}`。快篩那一列照 `SCREEN_CELLS` 九格（每格有值或 `absence_kind`）；整批沒算＝兩格同一句理由。"""
    if ctx is None or ctx.get("absence"):
        absence = (ctx or {}).get("absence") or {"kind": "upstream_unavailable", "reason": "三條線這一輪沒有載入"}
        return {"card": {"status": "not_computed", "absence_kind": absence["kind"], "reason": absence["reason"]},
                "screen": {"absence": dict(absence)}}
    row = (ctx.get("screen_rows") or {}).get(str(ticker))
    if ctx.get("screen_absence"):
        screen: dict[str, Any] = {"absence": dict(ctx["screen_absence"])}
    elif row is None:
        screen = {"absence": {"kind": "upstream_unavailable", "reason": "快篩表這一輪沒有這一檔的列"}}
    else:
        screen = {"as_of": ctx.get("screen_as_of"), "cells": dict(row["cells"]),
                  "consensus_context": dict(row.get("consensus_context") or {})}
    return {"card": _page_card(ticker, ctx), "screen": screen}


def three_lines_line(states: Mapping[str, Mapping[str, Any]]) -> str:
    """物化結果那一行（INV-3）：有卡幾張（可能過期的列名）、讀不到與沒算的列名、快篩缺席幾檔。還沒有卡的只計數——那是大多數。"""
    by: dict[str, list[str]] = {key: [] for key in THREE_LINES_CARD_STATUS}
    for ticker, state in sorted(states.items()):
        by.setdefault(str(state.get("status")), []).append(ticker)
    def named(names: Sequence[str]) -> str:  # 回看視角整批沒算時不印一百多個代號
        return "、".join(names[:10]) + (f" 等 {len(names)} 檔" if len(names) > 10 else "")

    stale = [t for t in by["ok"] if states[t].get("possibly_stale")]
    parts = [f"有卡 {len(by['ok'])} 張" + (f"（可能過期 {len(stale)}：{named(stale)}）" if stale else "")]
    parts.append(f"還沒有卡 {len(by['no_card'])} 檔")
    for key, word in (("unreadable", "讀不到"), ("not_computed", "這一輪沒算")):
        names = by.get(key) or []
        parts.append(f"{word} {len(names)} 檔" + (f"（{named(names)}）" if names else ""))
    absent = sorted(t for t, state in states.items() if state.get("screen") != "ok")
    tail = f"；快篩缺席 {len(absent)} 檔（{named(absent)}）" if absent else ""
    return "三條線卡：" + "／".join(parts) + tail


def _three_lines_vocabulary() -> dict[str, Any]:
    """`.meta.json` 的 `three_lines`：卡的狀態、四塊的位置、快篩的封閉欄位與欄名、這張表不是什麼（每檔都一樣的字只放這一份）。"""
    from alpha import three_lines as core
    from alpha.three_lines_page import CARD_BLOCK_PLACES

    return {"card_status": dict(THREE_LINES_CARD_STATUS),
            "card_block_places": [{"section": key, "title": title} for key, title in CARD_BLOCK_PLACES],
            "tracks": dict(core.TRACKS),
            "screen_cell_order": list(core.SCREEN_CELLS), "screen_labels": dict(core.SCREEN_LABELS),
            "screen_short": dict(core.SCREEN_SHORT), "screen_plain": dict(core.SCREEN_PLAIN),
            "screen_home_cells": list(SCREEN_HOME_CELLS),
            "screen_this_is_not": list(core.THIS_IS_NOT)}


def _screen_home(three_lines: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """首頁那一行的三格（`SCREEN_HOME_CELLS`）——純選取。快篩那一格缺席就照抄缺席。"""
    screen = (three_lines or {}).get("screen")
    if not isinstance(screen, Mapping):
        return None
    if screen.get("absence"):
        return {"absence": dict(screen["absence"])}
    cells = screen.get("cells") or {}
    return {"as_of": screen.get("as_of"), "cells": {key: cells[key] for key in SCREEN_HOME_CELLS if key in cells}}


def materialize_many(tickers: Sequence[str], *, as_of: date | None = None,
                     store: ArtifactStore | None = None,
                     candidates: Mapping[str, Any] | None = None,
                     state_store: StateArtifactStore | None = None,
                     price_sources: dict[str, str] | None = None,
                     card_states: dict[str, dict[str, Any]] | None = None,
                     not_done: dict[str, list[str]] | None = None) -> list[tuple[str, Path | None, str | None]]:
    """一次 materialize 多檔。**一檔失敗不影響其他檔**——失敗以理由現形，不靜默跳過（INV-3）。
    `state_store`：沒給 `candidates` 時，候選輸入讀哪一份結構表（「是不是新賭注」；Phase 7 Step 7.0e）。
    `price_sources`：給了就逐檔記下價格從哪來（`price_sources_line` 印成一行）。
    `card_states`：給了就逐檔記下三條線卡的狀態（`three_lines_line` 印成一行）。
    `not_done`：給了＝**只產做完的頁**（Phase 9C 修訂 A11「照顧得來的才上頁」）——判法 `alpha.providers.candidates.page_gaps_for`
    （與候選板同一個）；沒做完的逐檔記下差什麼、不產頁、舊頁刪掉（derived cache，L10）；差的是「讀不到」的不刪舊頁。
    分不出來（as-of 視角、候選輸入讀不到）就照舊全產，`not_done` 裡記一筆 `"*"` 說為什麼。"""
    target = store or ArtifactStore()
    results: list[tuple[str, Path | None, str | None]] = []
    if candidates is None and tickers:
        candidates = candidate_context(tickers, as_of=as_of, state_store=state_store)
    if not_done is not None and tickers:
        tickers = _only_done(tickers, candidates, target, not_done)
    # 讀圖面板的輸入只載一次（節點數會長，查詢次數不該跟著檔數長）；候選狀態的輸入同理（Sheet、watch、讀圖對圖）。
    readings = readings_context(as_of=as_of) if tickers else None
    notes_state = _layer_notes_state(state_store) if tickers else None
    loaded = _diagrams_loaded() if tickers else None
    names = _seat_node_names(readings) if tickers else None
    anchors = _anchor_context(as_of) if tickers else None
    paths = _path_context(as_of, readings, anchors, state_store) if tickers else None
    reps = _layer_reps_loaded(as_of) if tickers else None
    events = _event_context() if tickers else None
    tags = _taglines_loaded() if tickers else None
    labels = node_labels_zh() if tickers else None
    stories = _story_pages_loaded() if tickers else None
    # 圖與 Engine C 的 provider 也整批共用一份（failure log #108 第 2 次；Phase 9A Step 9A.3）：
    # 連同單一唯讀 SQLite 連線一起傳進 _page_capture 與 _page_revenue_mix，避免 120+ 檔每檔重開 get_conn()
    # 反覆觸發 Windows Get-Acl 子行程（每檔省 ~8 秒）。
    graph_provider, fundamentals_provider = _shared_providers() if tickers else (None, None)
    engine_c_conn = None
    if fundamentals_provider is not None:
        try:
            engine_c_conn = fundamentals_provider._conn()
        except Exception:  # noqa: BLE001 — 開不了則各檔自行降級回報
            engine_c_conn = None
    # 三條線（Phase 9C Step 9C.2）：設定、名冊、唯讀連線開一份，快篩整批算一次（不逐檔各開連線）
    lines_ctx = _three_lines_context(tickers, as_of=as_of) if tickers else None
    try:
        for ticker in tickers:
            try:
                path, _ = materialize(ticker, as_of=as_of, store=target, readings=readings, candidates=candidates,
                                      layer_notes=notes_state, diagrams=loaded, node_names=names, anchors=anchors,
                                      paths=paths, layer_reps=reps, events=events, taglines=tags, labels_zh=labels,
                                      story_pages=stories,
                                      graph_provider=graph_provider, fundamentals_provider=fundamentals_provider,
                                      engine_c_conn=engine_c_conn, price_sources=price_sources, three_lines=lines_ctx,
                                      card_states=card_states)
            except Exception as exc:  # noqa: BLE001 — 逐檔隔離；理由原樣回報
                results.append((ticker, None, f"{type(exc).__name__}: {str(exc)[:200]}"))
            else:
                results.append((ticker, path, None))
    finally:
        close = getattr(getattr(graph_provider, "driver", None), "close", None)
        if callable(close):
            close()
        close_ec = getattr(engine_c_conn, "close", None)
        if callable(close_ec):
            close_ec()
        _close_three_lines(lines_ctx)
    return results


def _only_done(tickers: Sequence[str], candidates: Mapping[str, Any] | None, store: ArtifactStore,
               not_done: dict[str, list[str]]) -> list[str]:
    """`materialize_many(not_done=...)` 的那一步：留下做完的、記下沒做完的差什麼、刪掉沒做完的舊頁。"""
    from alpha.candidates import UNREAD_GAPS
    from alpha.providers.candidates import page_gaps_for

    try:
        gaps = page_gaps_for(candidates or {}, list(tickers))
    except Exception as exc:  # noqa: BLE001 — 分不出來就照舊全產（不拿殘缺的判斷刪頁，INV-3）
        not_done["*"] = [f"做完與否這一輪判不出來（{type(exc).__name__}: {str(exc)[:120]}），照舊全產"]
        return list(tickers)
    if gaps is None:
        reason = ((candidates or {}).get("absence") or {}).get("reason") or "候選輸入讀不到"
        not_done["*"] = [f"做完與否這一輪判不出來（{reason}），照舊全產"]
        return list(tickers)
    keep: list[str] = []
    for ticker in tickers:
        missing = gaps.get(str(ticker)) or []
        if not missing:
            keep.append(ticker)
            continue
        not_done[str(ticker)] = list(missing)
        if not (set(missing) & UNREAD_GAPS):
            try:
                store.path_for(ticker).unlink(missing_ok=True)
            except (OSError, ValueError):
                pass                      # 刪不掉的舊頁由候選板那一輪的清理（`prune_not_done`）再試一次；名單照板子不給連結
    return keep


def prune_not_done(store: ArtifactStore, payload: Mapping[str, Any]) -> list[str]:
    """候選板那一輪的撤頁（修訂 A11）：已有個股頁、而板上那一列沒做完的，刪掉頁檔（derived cache，L10）。
    只刪板上說得出「差什麼」的；差的是讀不到（`UNREAD_GAPS`）、或板上沒有這一檔、或舊板沒有這一格的，一律不動。"""
    from alpha.candidates import UNREAD_GAPS

    gaps = {str(r.get("ticker")).upper(): r.get("page_gaps") for r in board_rows(payload)}
    removed: list[str] = []
    for ticker in store.tickers():
        missing = gaps.get(str(ticker).upper())
        if not isinstance(missing, list) or not missing or set(missing) & UNREAD_GAPS:
            continue
        try:
            store.path_for(ticker).unlink(missing_ok=True)
        except (OSError, ValueError):
            continue
        removed.append(ticker)
    return removed


def _shared_providers() -> tuple[Any, Any]:
    """`materialize_many` 整批共用的 (圖 provider, Engine C provider)；哪一個開不了就回 None（那一個退回逐檔各開）。"""
    try:
        from alpha.providers.graph_neo4j import open_default_provider

        graph_provider = open_default_provider()
    except Exception:  # noqa: BLE001 — 退回逐檔開：每檔自己的失敗理由照樣寫進結果
        graph_provider = None
    try:
        from alpha.providers.fundamentals import EngineCFundamentalsProvider

        fundamentals_provider = EngineCFundamentalsProvider()
    except Exception:  # noqa: BLE001 — 同上
        fundamentals_provider = None
    return graph_provider, fundamentals_provider


# ---------------------------------------------------------------------------
# state artifact：`structure_table`（跨標的；照抄 `structure_table()` 的輸出）
# ⚠ 2026-09-23（Phase 0 Step 0b.3）：這裡原本是 `ranking` kind——首選、可行動／純結構兩份序、
# 產業別分組、落差註記、門檻濾掉的列。跨檔排序退役（G1／L19），artifact 只剩逐邊的結構事實、
# 母體定義的 INV-3 報告與 anchor gap 診斷。
# ---------------------------------------------------------------------------

STRUCTURE_TABLE_MATERIALIZER_VERSION = "webapp-materialize-structure-table/1"

#: 這份表**不是什麼**。隨 artifact 出門，讓畫面永遠印得出來（AGENTS「圖是中心」：不得輸出跨檔全序或首選；
#: 系統不給部位尺寸）。
STRUCTURE_TABLE_THIS_IS_NOT = (
    "不是排序、不是首選、不是回測——它是圖中「公司→向下邊」的逐邊結構事實；跨檔排序已於 2026-09-23 退役（G1）。",
    "不給部位尺寸：買多少、什麼時候買由使用者自行判斷並手動下單。",
    "不是「發現新標的」——只列已研究過的公司；圖裡沒有的公司不會出現。",
    "不含 lead time、不含瓶頸業務占該公司營收多少、不含市值／分析師覆蓋——那些在 Engine C，不在本表內。",
    "每檔的 disproof 與催化劑不在本表：點進單檔判讀（Analyst View）的「研究現況」才有。",
    "本 APP 不重算、不重排、不加權：順序與每一格都是 materialize 當下 structure_table() 的輸出照抄；列序是索引不是名次。",
)

_STRUCTURE_TABLE_AUTHORITY = {
    "function": "query.bottleneck.structure_table",
    "command": "python -m query.bottleneck",
    "note": "結構事實只有這一份（不排序、不設門檻）。本 artifact 照抄它的輸出：不重算、不重排、不加權，"
            "也不自建第二套結構評分。",
}


def _company_label(registry: Any, company_id: str) -> str | None:
    """面向人的公司名：registry 的 `display_name`，退而求其次用 `name`；**都沒有就 None，
    不從 ID 猜名字**（`co:iqe` → 「Iqe」是編出來的，不是公司的名字）。"""
    lookup = getattr(registry, "company", None)
    company = lookup(company_id) if callable(lookup) else None
    if company is None:
        return None
    return getattr(company, "display_name", None) or getattr(company, "name", None) or None


def _project_table_row(row: Mapping[str, Any], *, registry: Any,
                       evidence_label: Mapping[str, str],
                       node_names: Mapping[str, str] | None = None,
                       anchor_basis_label: Mapping[str, str] | None = None) -> dict[str, Any]:
    """一列的投影：**每一格照抄**，只加上公司名、節點名與證據標籤——沒有任何算術，也沒有名次。

    節點名（2026-09-30 使用者回饋：結構表滿是 `tech:cpo_full_stack_test` 這種內部代號）取自圖裡節點的 `name`；
    圖裡沒有名字就是 None，**不從 ID 猜**（畫面照印 ID）。公司名先用 registry，registry 沒有才用圖裡的名字。"""
    names = node_names or {}
    out = dict(row)
    out["company_label"] = _company_label(registry, str(row["company_id"])) or names.get(str(row["company_id"]))
    out["bottleneck_name"] = names.get(str(row.get("bottleneck")))
    out["demand_anchor_name"] = names.get(str(row["demand_anchor"])) if row.get("demand_anchor") else None
    out["chain_names"] = [names.get(str(n)) for n in (row.get("chain") or ())]
    out["evidence_label"] = evidence_label.get(str(row.get("evidence")), str(row.get("evidence")))
    # 錨的來處（Phase 6 Step 6.7a）：字彙照抄 `query.bottleneck.ANCHOR_BASIS`；整列沒有錨＝None。
    basis = row.get("anchor_basis")
    out["anchor_basis_label"] = (anchor_basis_label or {}).get(str(basis)) if basis else None
    return out


def _layer_options(rows: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """結構表的瓶頸節點（＝畫面上的「層」篩選選項）：`{id, name, edges}`，依名字字母（沒名字用 ID）。"""
    seen: dict[str, dict[str, Any]] = {}
    for r in rows:
        node = str(r.get("bottleneck"))
        item = seen.setdefault(node, {"id": node, "name": r.get("bottleneck_name"), "edges": 0})
        item["edges"] += 1
    return sorted(seen.values(), key=lambda item: (str(item["name"] or item["id"]).casefold(), item["id"]))


def _table_node_ids(rows: Sequence[Mapping[str, Any]]) -> list[str]:
    """結構表各列提到的節點 ID（公司、瓶頸、需求錨、鏈上每一節）——取名字用。"""
    ids: set[str] = set()
    for r in rows:
        ids.update(str(x) for x in (r.get("company_id"), r.get("bottleneck"), r.get("demand_anchor")) if x)
        ids.update(str(x) for x in (r.get("chain") or ()) if x)
    return sorted(ids)


def build_structure_table_artifact(result: Mapping[str, Any], *, registry: Any,
                                   as_of: date | None = None, projection: Any = None,
                                   generated_at: datetime | None = None,
                                   node_names: Mapping[str, str] | None = None) -> dict[str, Any]:
    """`structure_table()` 的結果 → `structure_table` state artifact。**純函式**：不連 DB、不重排。

    所有固定文字（已知限制、表的註記、順序說明、無需求錨的讀法）都從 `query.bottleneck` 取——
    那裡是唯一一份（L16）。
    """
    from query.bottleneck import (
        ANCHOR_BASIS, ANCHOR_COLUMN_NOTE, EVIDENCE_LABEL, NO_ANCHOR_CHAIN_NOTE, NO_ANCHOR_READING, ORDER_NOTE,
        STRUCTURE_TABLE_NOTE, STRUCTURE_TABLE_TITLE, known_limitations,
    )

    stamp = (generated_at or datetime.now(timezone.utc)).astimezone(timezone.utc)
    rows = [_project_table_row(r, registry=registry, evidence_label=EVIDENCE_LABEL, node_names=node_names,
                               anchor_basis_label=ANCHOR_BASIS)
            for r in (result.get("rows") or ())]
    coverage = dict(result["coverage"])
    payload: dict[str, Any] = {
        "schema_version": STATE_SCHEMA_VERSIONS["structure_table"],
        "kind": "structure_table",
        "title": STRUCTURE_TABLE_TITLE,
        "generated_at": stamp.isoformat(),
        "as_of": as_of.isoformat() if as_of else None,
        "point_in_time": {
            "mode": "as_of" if as_of else "current",
            "as_of": as_of.isoformat() if as_of else None,
            # as-of 視角下被排除的 assertion 計數：沒有它，「as-of 之後證據變少」與
            # 「本來就沒有證據」在畫面上同形（INV-3）。
            "excluded": projection.reasons() if projection is not None else None,
            "input_count": (projection.input_count if projection is not None
                            else coverage.get("assertions")),
        },
        "authority": dict(_STRUCTURE_TABLE_AUTHORITY),
        "coverage": coverage,
        "limitations": known_limitations(coverage),
        "rows": rows,
        # 畫面「只看某一層」的選項（2026-09-30）：每個瓶頸節點一項＋幾條邊，**依名字字母**（沒名字用 ID）——
        # 這是選單的排列，不是名次；表的列序不動。前端不排序（`.sort(` 是 app.js 的禁字），所以在這裡排好。
        "layers": _layer_options(rows),
        # INV-3：母體定義是一個 filter，所以 input／accepted／excluded／reasons 跟著 artifact 走。
        # ⚠ 沒有門檻：2026-09-23 之前這裡是 `filter`／`filtered_rows`（substitutability ≥ 4 濾掉了誰）。
        "population": dict(result.get("population") or {}),
        # sub 引文核對的總數（Phase 4 Step 4.4b；每列另有 `assertions_without_sub_language`）。None＝沒核對。
        "sub_language": dict(result["sub_language"]) if result.get("sub_language") else None,
        # ⚠ 診斷，不是列上的欄位：`rows` 一字未動。
        "anchor_gaps": dict(result.get("anchor_gaps") or {}),
        "notes": {
            "order": ORDER_NOTE,
            "table": STRUCTURE_TABLE_NOTE,
            "no_anchor_chain": NO_ANCHOR_CHAIN_NOTE,
            "no_anchor_reading": NO_ANCHOR_READING if any(not r.get("demand_anchor") for r in rows) else None,
            # 「需求錨」那一欄的讀法（Phase 6 Step 6.7a：逐列、退回公司的標「公司層」）。
            "anchor_column": ANCHOR_COLUMN_NOTE,
        },
        "vocab": {
            "evidence_labels": dict(EVIDENCE_LABEL),
            # 列上 `anchor_basis` 的封閉字彙（row／company；整列沒有錨時是 null）。
            "anchor_basis": dict(ANCHOR_BASIS),
            "sole_source_states": {
                "true": "有文件說這條邊是唯一來源（強弱看 evidence：供應商自稱只算弱印證）",
                "false": "有文件說有第二來源",
                "null": "圖上沒有任何文件對這條邊的 sole_source 發言過——**未填不是否**；"
                        "這一列的 `resolved_attributes` 有 sole_source 時則是人工核准的決議判不給值",
            },
            # 列上 `resolved_attributes`（F19，2026-11-04）：哪幾格的值來自人工核准的屬性決議（欄位名 → action）。
            # 字義照 `skills/evidence-conflict-resolution/SKILL.md` 第 4 步的判準。
            "resolved_attributes": {
                # 理由不寫死（F19 R2 F5：25 份 choose_value 至少 5 份不是「較新取代舊的」）——每份的理由在決議的 rationale（L18）
                "choose_value": "文件之間說法不一，使用者核准了這個值（理由見那份決議的 rationale）",
                "unknown": "文件之間真正互斥、判不出（或原文對不上），使用者核准的決議是不給值",
                "split_scope": "文件講的客戶、產品、地區或定義不同；決議是拆範圍（要人工改 schema），這一格先不給值",
                "move_to_observation": "短缺、利用率、物流或特定日期的交期這類時變數字；決議改記觀測（要人工改 schema），這一格不給值",
                "invalid": "核准過的決議驗證不過（多半是支持它的文件被更正、來源 id 變了而值沒變）：這一格先不給值，"
                           "待使用者重核（`loader/edge_resolution.py approve … --replace-stale`）",
            },
        },
        "this_is_not": list(STRUCTURE_TABLE_THIS_IS_NOT),
        "materializer": {
            "version": STRUCTURE_TABLE_MATERIALIZER_VERSION,
            "python": f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
            "note": "artifact 是 derived cache，不是 authority——刪掉重跑就會回來（L10）",
        },
    }
    payload = redact_private_paths(payload)
    payload["freshness_identity"] = state_freshness_identity(
        kind="structure_table", as_of=payload["as_of"],
        # 認知狀態＝每列的結構／證據欄位；`documents`（多讀一份文件）與 `confidence`
        # 不算——那是注意力指標，變了不代表我們對結構的判斷變了（L12 兩個 digest 分開的理由）。
        # 錨的來處（`anchor_basis`）跟錨一起算：同一個錨從「公司層」變成「這個節點自己接得到」也是認知變了。
        identity={"rows": [[r["company_id"], r["relation"], r["bottleneck"], r["substitutability"],
                            r["sole_source"], r["evidence"], r["qualification_status"],
                            r["demand_anchor"], r.get("anchor_basis")] for r in rows],
                  "canonical_edges": coverage.get("canonical_edges")})
    payload["content_digest"] = canonical_digest(payload)
    return payload


def materialize_structure_table(*, as_of: date | None = None, store: StateArtifactStore | None = None,
                                generated_at: datetime | None = None) -> tuple[Path, dict[str, Any]]:
    """跑一次 `structure_table()` 並寫下 `structure_table` artifact。**只有這裡會連 Neo4j。**

    與 `python -m query.bottleneck` 走同一條路：同一個 driver 設定、同一個 `fetch_assertions`、
    同一個 registry。差別只在最後一步是寫 artifact 而不是印 markdown。
    """
    from dotenv import load_dotenv
    from neo4j import GraphDatabase

    from identity.registry import get_registry
    from query.bottleneck import fetch_assertions, project_assertions_as_of, structure_table
    from query.sub_language import fetch_all_quotes, get_language, sub_language_flags

    load_dotenv()
    password = os.environ.get("NEO4J_PASSWORD")
    if not password:
        raise RuntimeError("請設 NEO4J_PASSWORD（與 python -m query.bottleneck 相同的前置）")
    driver = GraphDatabase.driver(
        os.environ.get("NEO4J_URI", "bolt://localhost:7687"),
        auth=(os.environ.get("NEO4J_USER", "neo4j"), password),
    )
    try:
        with driver.session() as session:
            # 邊與逐字同一個唯讀 transaction，按 assertion id 對（不塞進 fetch_assertions）：sub 引文核對（Phase 4
            # Step 4.4b）與證據等級的逐來源具名核對（Phase 6 Step 6.4）讀同一份逐字。
            raw_rows, quotes = session.execute_read(lambda tx: (fetch_assertions(tx), fetch_all_quotes(tx)))
            projection = None
            rows: Sequence[Mapping[str, Any]] = raw_rows
            if as_of is not None:
                projection = project_assertions_as_of(raw_rows, as_of)
                rows = list(projection.rows)
            registry = get_registry()
            language = get_language()
            flags = sub_language_flags(rows, quotes, language=language)
            result = structure_table(rows, registry, quotes_by_assertion=quotes, sub_language_flags=flags,
                                     sub_language_label=language.label)
            # 節點的人話名字（同一個 session；與 `get_narrative_context` 同一條查詢）——畫面不再只印內部代號。
            node_names = {str(r["id"]): str(r["name"]) for r in session.run(
                "MATCH (n) WHERE n.id IN $ids AND n.name IS NOT NULL RETURN n.id AS id, n.name AS name",
                ids=_table_node_ids(result.get("rows") or ()))}
    finally:
        driver.close()
    payload = build_structure_table_artifact(result, registry=registry, as_of=as_of,
                                             projection=projection, generated_at=generated_at,
                                             node_names=node_names)
    target = store or StateArtifactStore()
    return target.write(payload), payload


# ---------------------------------------------------------------------------
# state artifact：`beta`（配置差距＋逐檔水位；照抄 daily_beta_snapshot／Engine D 的輸出）
# ---------------------------------------------------------------------------

BETA_MATERIALIZER_VERSION = "webapp-materialize-beta/1"

#: 這份畫面**不是什麼**。隨 artifact 出門（AGENTS Beta 呈現契約：只回答「距目標多遠」與「在什麼水位」）。
BETA_THIS_IS_NOT = (
    "不判斷今天要不要投入、不給金額、不給時間表——只回答各 sleeve 距目標多遠、每檔現在在什麼水位。",
    "相對水位是脈絡不是訊號：不參與排序、不換算金額。長期上漲的標的多數時間落在高位是正確資訊，不是該等回檔的訊號。",
    "容忍區間是「到位」的判準，不是 gate：落在區間內即視為到位、沒有偏好；再平衡只用新投入的錢往低於目標的格子補，不賣出。",
    "沒有任何動能或擇時指標：那一整組 2026-08-01 三次實測全部輸給無腦定投，已於 08-29 移除，不以任何名義回來。",
    "貸款 tranche 不適用配置建議：未動用額度不算自有現金，每次提款仍是逐次人工核准。",
    "發行人穿透（例：TSMC）只涵蓋 policy 已登記的部分：畫面上是「已知至少」，不是完整曝險。",
    "本 APP 不重算：每一格都是 materialize 當下 Engine D beta monitor 的輸出照抄；價格序列來自 Engine C 每日 ETL 已存的觀測，materialize 不重抓行情。",
)

_BETA_AUTHORITY = {
    "function": "portfolio.allocation.build_beta_monitor",
    "command": "python scripts/daily_beta_snapshot.py --format json --no-refresh --no-record-risk",
    "note": "Engine D 的 beta monitor 是唯一權威。本 artifact 照抄它的輸出：不重算差距、不重算水位、不補任何比例。"
            "`--no-refresh`＝不重抓行情（讀 daily ETL 已存的觀測）；`--no-record-risk`＝不 append 風險快照（那是 authority）。",
}

#: 逐檔價格序列只搬這兩格。`technical_observations` 表裡還留著 08-29 前的動能欄位——**永遠不搬進 artifact**，
#: 這條由 `tests/test_webapp_beta.py` 掃整份 JSON 守著。
_SERIES_FIELDS = ("session_date", "close_adjusted")


def _series_rows(rows: Sequence[Mapping[str, Any]] | None) -> list[dict[str, Any]]:
    """Engine C 觀測 → `[{session_date, close}]`，由舊到新；只挑 `_SERIES_FIELDS`，其餘一格不碰。"""
    out: list[dict[str, Any]] = []
    for row in rows or ():
        close = row.get("close_adjusted")
        if close is None:
            continue
        out.append({"session_date": row.get("session_date"), "close": close})
    out.sort(key=lambda r: str(r["session_date"]))
    return out


def build_beta_artifact(report: Mapping[str, Any], *, series_by_key: Mapping[str, Sequence[Mapping[str, Any]]],
                        policy_risk: Mapping[str, Any], generated_at: datetime | None = None) -> dict[str, Any]:
    """`daily_beta_snapshot` 的 JSON report → `beta` state artifact。**純函式**：每格照抄，只加標籤與序列。

    標籤全部從 `portfolio.allocation` 的對照函式取（sleeve／差距狀態／行情狀態／降級原因／警告），
    那裡是 markdown 用的同一份（L16）——APP 不自己維護第二份對照表。
    """
    from portfolio.allocation import (
        _constraint_label, _gap_reason_label, _gap_state_label, _price_status_label, _sleeve_label,
        _warning_label,
    )

    stamp = (generated_at or datetime.now(timezone.utc)).astimezone(timezone.utc)
    gap = dict(report.get("allocation_gap") or {})
    sleeves: list[dict[str, Any]] = []
    for i, row in enumerate(gap.get("sleeves") or (), 1):
        item = dict(row)
        item["label"] = _sleeve_label(row.get("sleeve"))
        item["state_label"] = _gap_state_label(row.get("state"))
        item["unavailable_label"] = (_gap_reason_label(row["unavailable_reason"])
                                     if row.get("unavailable_reason") else None)
        # 固定色序：依 target_allocation 的 sleeve 順序給 slot，永遠不因排序或過濾重排（dataviz：色跟實體走）。
        item["slot"] = i
        sleeves.append(item)

    instruments: list[dict[str, Any]] = []
    for row in report.get("items") or ():
        item = dict(row)
        item["sleeve_label"] = _sleeve_label(row.get("sleeve"))
        item["status_label"] = _price_status_label(row)
        item["blocker_labels"] = [_constraint_label(b) for b in row.get("blockers") or ()]
        item["warning_labels"] = [_warning_label(w) for w in row.get("warnings") or ()]
        key = str(row.get("price_series_key") or "")
        series = _series_rows(series_by_key.get(key))
        item["series"] = series
        # 看股網站式的「價格」：最新完整交易日的收盤，不是即時價。報價單位目前沒有 SSOT 可帶
        # （Engine C／policy 都沒有每檔的 quote unit 欄位）——寫 None，畫面標「未登記」，不猜。
        item["latest_close"] = None if not series else {
            "session_date": series[-1]["session_date"], "close": series[-1]["close"],
            "quote_unit": None,
            "note": "最新完整交易日收盤（provider 報價單位原值；單位未登記、未換算），不是即時價"}
        item["series_note"] = (
            f"Engine C 觀測序列自 {series[0]['session_date']} 起（{len(series)} 個已收盤交易日；"
            "只含 data_status=observed 的日子，會隨每日 ETL 變長）；數值是 provider 報價單位的原值，"
            "未換算幣別——不同檔的折線不可互比高低"
            if series else "Engine C 沒有這檔的已收盤觀測序列（尚未 ETL 或全部被隔離）——沒有折線不是價格為 0")
        instruments.append(item)

    capital_view = dict(report.get("capital_view") or {})
    portfolio = dict(report.get("portfolio") or {})
    credit = dict(report.get("contingent_credit_available") or {})
    risk_snapshot = dict(report.get("risk_snapshot") or {})
    issuer_exposures = dict(risk_snapshot.get("issuer_exposures") or {})
    payload: dict[str, Any] = {
        "schema_version": STATE_SCHEMA_VERSIONS["beta"],
        "kind": "beta",
        "title": "資產配置：距目標多遠、現在在什麼水位",
        "generated_at": stamp.isoformat(),
        "as_of": None,
        "point_in_time": {"mode": "current", "as_of": None, "excluded": None,
                          "report_as_of": report.get("as_of")},
        "authority": dict(_BETA_AUTHORITY),
        "report_status": report.get("status"),
        "refresh": {
            **dict(report.get("refresh") or {}),
            "note": "materialize 不重抓行情：逐檔的最新完整交易日是 daily ETL 最後一次寫入的 session_date。",
        },
        "twse_freshness": dict(report.get("twse_freshness") or {}),
        "blockers": list(report.get("blockers") or ()),
        "warnings": list(report.get("warnings") or ()),
        "warning_labels": [_warning_label(w) for w in report.get("warnings") or ()],
        "capital": {
            "base_currency": portfolio.get("base_currency") or capital_view.get("base_currency"),
            "status": capital_view.get("status"),
            "authority_as_of": capital_view.get("authority_as_of"),
            "blockers": list(capital_view.get("blockers") or ()),
            "nav_base": portfolio.get("nav_base"),
            "invested_non_cash_base": portfolio.get("invested_non_cash_base"),
            "portfolio_cash_base": portfolio.get("cash_base"),
            "cash_floor_base": portfolio.get("cash_floor_base"),
            "deployable_cash_base": portfolio.get("deployable_cash_base"),
            "self_funded_supported_range": list(report.get("self_funded_supported_range") or ()),
            "loan_funded_supported_range": report.get("loan_funded_supported_range"),
            "credit": {
                "status": credit.get("status"),
                "terms_status": credit.get("terms_status"),
                "currency": credit.get("currency"),
                "undrawn_amount_base": credit.get("undrawn_amount_base"),
                "drawn_amount_base": credit.get("drawn_amount_base"),
                "estimated_monthly_interest_base": credit.get("estimated_monthly_interest_base"),
                "estimated_annual_interest_base": credit.get("estimated_annual_interest_base"),
                "facilities": list(credit.get("facilities") or ()),
                "blockers": list(credit.get("blockers") or ()),
            },
            "fx": dict(capital_view.get("fx") or {}),
        },
        "allocation": {
            "status": gap.get("status"),
            "unavailable_reason": gap.get("unavailable_reason"),
            "basis": gap.get("basis"),
            "invested_non_cash_base": gap.get("invested_non_cash_base"),
            "rebalancing": dict(gap.get("rebalancing") or {}),
            "policy_version": gap.get("policy_version"),
            "sleeves": sleeves,
            "correlation_warnings": list(gap.get("correlation_warnings") or ()),
        },
        "instruments": instruments,
        "risk": {
            "snapshot": risk_snapshot,
            "thresholds": dict(policy_risk),
            "warning_labels": [_warning_label(w) for w in risk_snapshot.get("warnings") or ()],
            "hard_blocks": list(risk_snapshot.get("hard_blocks") or ()),
            "issuer_focus": {name: dict(value) for name, value in issuer_exposures.items()
                             if _finite_ratio(value.get("total_weight")) is not None
                             and value.get("total_weight") >= float(policy_risk.get("issuer_concentration_warning") or 0)},
        },
        "notes": {
            "goal": "約 30 年後 `retirement_net_terminal_wealth` 最大化。本頁不判斷「今天該不該投」、不給金額或時間表——beta 只回答兩件事：各 sleeve 距目標多遠、每檔現在在什麼水位。",
            "heartbeat": "逐檔心跳的最小要求：每列明示商品自身的**最新完整交易日**與 1 日漲跌，相對水位列 52 週區間位置（主要）、距 52 週高點、距 SMA200，全部取自商品**自身**價格序列（TQQQ 不冒用 QQQ、00631L 不冒用 0050）。這條在 Daily 收斂後由本頁承擔：**逐檔表永遠看得到**，不因今天沒有配置缺口而消失。",
            "water_level": "相對水位**只呈現、不參與排序、不換算金額**，且**不得用 RSI／MACD 等動能指標表達水位**；長期上漲的標的多數時間落在高位是正確資訊，不是該等回檔的訊號。**beta 不回答「今天該不該投」**——只回答各 sleeve 距目標多遠、每檔在什麼水位。",
            "band": "**band 是容忍區間不是 gate**：落在區間內即視為到位、沒有偏好。再平衡只用新投入的錢往低於目標的格子補，不賣出；本表只給差距，不給金額、不排名、不產生部位尺寸。目標比例的 SSOT 是 `config/target_allocation.json`，分母是已投入的非現金部位。**貸款 tranche 不適用配置建議**，仍走 Capital Authority 的逐次人工核准。",
            "lookthrough": "發行人穿透覆蓋恆為 partial：顯示的是「已知至少」。",
            "loan": "未動用貸款額度不算自有現金；貸款 tranche 不適用配置建議，逐次人工核准。",
            "leverage_labels": "「槓桿 ETF 資金占比」＝投入槓桿 ETF 的資金占 NAV；「換算槓桿曝險」＝乘上 2x／3x 後的曝險。兩者不得混用。",
        },
        "vocab": {
            "sleeve_labels": {s["sleeve"]: s["label"] for s in sleeves},
            "gap_state_labels": {k: _gap_state_label(k) for k in ("below_band", "on_target", "above_band", "unknown",
                                                                  "observed_only")},
            "price_status_labels": {"observed": "行情正常", "insufficient_history": "歷史不足",
                                    "unavailable": "資料不足", "quarantined": "資料不足（TWSE 官方較新，暫時隔離）",
                                    "stale": "資料不足（行情過期）"},
        },
        "this_is_not": list(BETA_THIS_IS_NOT),
        "materializer": {
            "version": BETA_MATERIALIZER_VERSION,
            "python": f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
            "note": "artifact 是 derived cache，不是 authority——刪掉重跑就會回來（L10）",
        },
    }
    payload = redact_private_paths(payload)
    payload["freshness_identity"] = state_freshness_identity(
        kind="beta", as_of=None,
        # 認知狀態＝各 sleeve 到位／偏離的狀態、各檔行情資料狀態、風險警告與硬擋。
        # 價格動了（心跳、水位百分比）是內容變了，不是判斷該重看了（L12）。
        identity={"sleeves": [[s.get("sleeve"), s.get("state")] for s in sleeves],
                  "instruments": [[i.get("ticker"), i.get("price_status")] for i in instruments],
                  "warnings": sorted(risk_snapshot.get("warnings") or ()),
                  "hard_blocks": sorted(risk_snapshot.get("hard_blocks") or ()),
                  "allocation_status": gap.get("status"), "capital_status": capital_view.get("status")})
    payload["content_digest"] = canonical_digest(payload)
    return payload


def _finite_ratio(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number else None


def materialize_beta(*, store: StateArtifactStore | None = None,
                     generated_at: datetime | None = None) -> tuple[Path, dict[str, Any]]:
    """跑一次 Engine D beta monitor（純讀）並寫下 `beta` artifact。

    與 daily 的 `scripts/daily_beta_snapshot.py` 同一支程式、同一個 `build_beta_monitor`；差別是
    `--no-refresh`（不重抓行情、不寫 Engine C）與 `--no-record-risk`（不 append 風險快照）。
    它仍會讀 Google Sheet 持股（readonly）與 FX——那是 authority 讀取，只准發生在 materialize。
    """
    import importlib.util
    import io

    from engine_c.db import get_conn
    from engine_c.technical import recent_technical_observations

    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location("daily_beta_snapshot", root / "scripts" / "daily_beta_snapshot.py")
    if spec is None or spec.loader is None:
        raise RuntimeError("找不到 scripts/daily_beta_snapshot.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    buffer = io.StringIO()
    code = module.run(["--format", "json", "--no-refresh", "--no-record-risk"], stdout=buffer)
    report = json.loads(buffer.getvalue() or "{}")
    if code != 0 or report.get("status") == "error":
        raise RuntimeError(f"daily_beta_snapshot 失敗（exit {code}，status={report.get('status')}）")
    policy = module.load_beta_policy()
    keys = {str(item.get("price_series_key")) for item in report.get("items") or () if item.get("price_series_key")}
    conn = get_conn()
    try:
        series_by_key = {key: recent_technical_observations(conn, key, limit=260) for key in sorted(keys)}
    finally:
        conn.close()
    payload = build_beta_artifact(report, series_by_key=series_by_key,
                                  policy_risk=dict(policy.get("risk") or {}), generated_at=generated_at)
    target = store or StateArtifactStore()
    return target.write(payload), payload


# ---------------------------------------------------------------------------
# state artifact：`graph_walk`（走圖九型問句；照抄 `query.graph_walk.collect()`）
# ---------------------------------------------------------------------------
# ⚠ 2026-09-26（Phase 2 Step 2.6）：取代 `coverage` kind。coverage 的「沒人供應」「建模待補」與重複節點
# 候選成為走圖第 7、8、9 型（沿用 `query/coverage_gaps.py`、`query/duplicate_nodes.py`，不搬不重算）；
# 磁碟上既有的 `coverage.json` 留著當孤兒（同 Phase 0 的 basket.json），從今天起沒有人讀它。

GRAPH_WALK_MATERIALIZER_VERSION = "webapp-materialize-graph-walk/1"

_GRAPH_WALK_AUTHORITY = {
    "function": "query.graph_walk.collect",
    "command": "python -m query.graph_walk",
    "note": "唯一走圖權威。本 artifact 照抄九型的命中／母體與每一筆問句：不重新分類、不排序、不合成跨型別數字。",
    "inputs": {
        "graph": "Neo4j（collapse_assertions ＋ classify_evidence；coverage_gaps.scan；duplicate_nodes.scan）",
        "readings": "alpha.providers.structure_readings.reading_status_rows（與 structure_readings kind 同一份算法）",
        "layer_notes": "alpha.providers.layer_notes.layer_note_walk_rows（第 4 型的層說明；與 layer_notes kind 的該重讀同一支 "
                       "layer_note_graph_reasons；新邊沒讀＝query.company_assertions＋alpha.candidates.unread_new_edges）",
        "leads": "engine_b.leads.load（triaged_go／researching）",
    },
}


def _duplicate_side(view: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """重複節點候選的一端。**逐字照抄**，因為那是這一型存在的全部理由（L18）。"""
    if not view:
        return None
    return {"node": view.get("node"), "name": view.get("name"),
            "abstraction_level": view.get("abstraction_level"),
            "degree": view.get("degree"), "quote_count": view.get("quote_count"),
            "quotes": [dict(q) for q in view.get("quotes") or ()]}


def build_graph_walk_artifact(result: Mapping[str, Any], *,
                              generated_at: datetime | None = None) -> dict[str, Any]:
    """`query.graph_walk.collect()` 的結果 → `graph_walk` state artifact。**純函式**：不連 DB、不重新分類。"""
    stamp = (generated_at or datetime.now(timezone.utc)).astimezone(timezone.utc)
    questions = []
    for q in result["questions"]:
        row = dict(q)
        if q["key"] == "duplicate_node":
            row["hits"] = [dict(h, left=_duplicate_side(h.get("left")), right=_duplicate_side(h.get("right")))
                           for h in q["hits"]]
        else:
            row["hits"] = [dict(h) for h in q["hits"]]
        questions.append(row)
    payload: dict[str, Any] = {
        "schema_version": STATE_SCHEMA_VERSIONS["graph_walk"],
        "kind": "graph_walk",
        "title": result["title"],
        "generated_at": stamp.isoformat(),
        "as_of": None,
        "point_in_time": {"mode": "current", "as_of": None, "excluded": None},
        "authority": dict(_GRAPH_WALK_AUTHORITY),
        # 每型各自一格——**沒有加總**（加起來就是跨型別合成的數字，plan §0 第 7 條）。
        "counts": {q["key"]: {"hit_n": q["hit_n"], "scope_n": q["scope_n"]} for q in questions},
        "questions": questions,
        # 圖上全部節點 id：decompose 選題的「這個錨是不是已經在圖裡」讀它（原本讀 coverage 快照）。
        "graph_nodes": list(result["graph_nodes"]),
        # 層計數器（Phase 4 Step 4.4c；`query.layer_stats`）：ROADMAP Phase 4 ①②③ 與附屬，只印不判。
        # 心跳段 3 讀這一段（`summary` 是同一行字，不在消費端重組）。沒有＝這份 artifact 沒算。
        # 2026-10-28 結構表頁併進「圖」頁後 APP 不再印這一行——它是查核用的計數，住心跳與 CLI。
        "layer_stats": (dict(result["layer_stats"]) if result.get("layer_stats") is not None else None),
        "rules": dict(result["rules"]),
        "this_is_not": list(result["this_is_not"]),
        "materializer": {
            "version": GRAPH_WALK_MATERIALIZER_VERSION,
            "python": f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
            "note": "artifact 是 derived cache，不是 authority——刪掉重跑就會回來（L10）",
        },
    }
    payload = redact_private_paths(payload)
    layer = payload.get("layer_stats") or {}
    payload["freshness_identity"] = state_freshness_identity(
        kind="graph_walk", as_of=None,
        # 認知狀態＝每一型命中了誰（與母體多大）＋層計數器的主要數字。問句文字改字不算認知變了。
        identity={**{q["key"]: {"hits": sorted(str(h.get("subject")) for h in q["hits"]),
                                "scope_n": q["scope_n"]} for q in questions},
                  "layer_stats": (None if not layer.get("supply") else {
                      "sole_self_reported": layer["supply"]["sole_self_reported_nodes"],
                      "named_by_non_supplier": layer["enumeration"]["named_by_non_supplier_layers"],
                      "stock_unsupported": layer["sub_language"]["stock_unsupported"],
                      "new_unsupported": layer["sub_language"]["new_unsupported"],
                      # ③b 的「重寫」（Phase 5 Step 5.1，#29）：更正走廊沿用原 id 重寫，也算認知變了。
                      "superseded_unsupported": layer["sub_language"].get("superseded_unsupported"),
                      "language": layer.get("language"),
                      # 證據判準（Phase 6 Step 6.4）：哪幾條邊因為哪個理由沒升、違反、對 6.0 基準的升降——標籤變了就是認知變了。
                      "corroboration_withheld": {reason: sorted(f"{i['edge']}｜{i['origin']}" for i in items)
                                                 for reason, items in (layer.get("corroboration_withheld")
                                                                       or {}).items()},
                      "ec_without_naming_quote": layer.get("ec_without_naming_quote"),
                      "evidence_changes": (None if layer.get("evidence_vs_baseline") is None else sorted(
                          f"{c['edge']}｜{c.get('from')}→{c.get('to')}"
                          for part in ("up", "down", "same_rank", "new", "gone")
                          for c in layer["evidence_vs_baseline"][part])),
                      "relay_language": layer.get("relay_language")})})
    payload["content_digest"] = canonical_digest(payload)
    return payload


def materialize_graph_walk(*, store: StateArtifactStore | None = None, as_of: date | None = None,
                           generated_at: datetime | None = None) -> tuple[Path, dict[str, Any]]:
    """跑一次 `query.graph_walk.collect()` 並寫下 artifact。**只有這裡（與 CLI）會為走圖連 Neo4j。**"""
    from query.graph_walk import collect

    result = collect(today=as_of or date.today(), as_of=as_of)
    payload = build_graph_walk_artifact(result, generated_at=generated_at)
    target = store or StateArtifactStore()
    return target.write(payload), payload


# ⚠ 2026-12-06（Phase 9A Step 9A.3）：`watches` state artifact（2.33 MB APP 孤兒快取；前端已於 10-28 併進首頁）
# 已退役並自 STATE_SCHEMA_VERSIONS 移除。真實等待帳本 `library/leads/event_watches.json` 100% 保留不動。


# ---------------------------------------------------------------------------
# state artifact：`positions`（部位與問責；照抄 outcome 腳本與 Decision Store 計數器）
# ---------------------------------------------------------------------------

POSITIONS_MATERIALIZER_VERSION = "webapp-materialize-positions/3"

POSITIONS_THIS_IS_NOT = (
    "**不是績效報告。** 「shadow 報酬」的錨點是**入圖日**——那天的語意是「這家公司的 claim 進圖了」，"
    "不是「那天該買」。它不含任何進場時點判斷，**不構成選股能力的證據**。",
    # Phase 5 Step 5.2（plan §3）：三條 lane 的錨點語意各不相同，壓成一個數字就是 L12。
    "paper lane 的錨點是**我們寫下判斷那天**，量的是判斷不是進場；live lane 才是買得準不準。三條 lane 分母分開，不得合併讀。",
    "「live 報酬」才以實際成交價為錨點；兩者語意不同，不得混為同一個數字。",
    "不是回測：各檔錨點日不同，等權重聚合是跨持有期的粗聚合。",
    "樣本效度先於數字：錨點跨度短就不得視為 N 個獨立樣本——同一段行情被相關標的複製多次時，有效 n 接近 1。",
    "本 APP 不寫任何東西：不 close、不記錄選擇、不改 thesis；live choice／fill 永遠是本機人工動作。",
    "本 APP 不重算：每一格都是 materialize 當下 `scripts/outcome_if_settled_today.py` 與 Decision Store 的輸出照抄。",
)

_POSITIONS_AUTHORITY = {
    "function": "scripts.outcome_if_settled_today.collect ＋ DecisionStore.capital_expression_counters",
    "command": "python scripts/outcome_if_settled_today.py",
    "note": "與 daily 印的那份**同一個函式**——APP 不另算一份（第二份會立刻開始偏離）。"
            "materialize 只呼叫 collect()，不呼叫 render，所以不 append 排序快照、不寫聚合檔：唯讀。",
}


def _iso(value: Any) -> Any:
    return value.isoformat() if hasattr(value, "isoformat") else value


def _position_row(row: Mapping[str, Any], *, benchmark: str, reference: str) -> dict[str, Any]:
    """一列的投影：每一格照抄，只把日期序列化。"""
    return {
        "ticker": row.get("ticker"), "company_id": row.get("company_id"),
        "anchor_date": _iso(row.get("anchor_date")), "current_date": _iso(row.get("current_date")),
        "anchor_price": row.get("anchor_raw"), "anchor_currency": row.get("anchor_ccy"),
        "anchor_source": row.get("anchor_source"), "current_price": row.get("current_raw"),
        "pre_anchor_return": row.get("pre_anchor_return"),
        "absolute_return": row.get("absolute_return"),
        "benchmark_return": row.get(f"bench_{benchmark}"),
        "excess_return": row.get(f"excess_{benchmark}"),
        "reference_return": row.get(f"bench_{reference}"),
        "notes": list(row.get("note") or ()),
    }


def build_positions_artifact(results: Sequence[Mapping[str, Any]],
                             unavailable: Sequence[Mapping[str, Any]], *,
                             has_benchmark: bool, aggregate: Mapping[str, Any],
                             power_law: Mapping[str, Any] | None,
                             bet_convergence: Mapping[str, Any] | None,
                             health: Mapping[str, Any] | None, live_rows: Sequence[Mapping[str, Any]],
                             paper_only: Sequence[str], counters: Mapping[str, Any],
                             benchmarks: tuple[str, str],
                             generated_at: datetime | None = None,
                             nav_exposure: Mapping[str, Any] | None = None,
                             lanes: Mapping[str, Any] | None = None,
                             theme_cohort: Mapping[str, Any] | None = None,
                             price_budget: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """outcome 腳本的結果 ＋ Decision Store 計數器 → `positions` state artifact。**純函式**。

    v2（Phase 5 Step 5.2）：多 `lanes`（live／paper／history 各自的摘要；live 與 paper 帶逐列）、`theme_cohort`、
    `price_budget`。`rows` 仍是 history lane 的列——舊讀者不壞；history 的列不在 `lanes` 裡複製第二份。
    `lanes=None`＝這次沒算（舊呼叫端），不是「三條 lane 都是空的」。"""
    primary, reference = benchmarks
    stamp = (generated_at or datetime.now(timezone.utc)).astimezone(timezone.utc)
    rows = [_position_row(r, benchmark=primary, reference=reference) for r in results]
    rows.sort(key=lambda r: -(r["absolute_return"] if r["absolute_return"] is not None else -9))
    live = [{**dict(row), "executed_at": _iso(row.get("executed_at"))} for row in live_rows]
    measured_live = sum(1 for row in live if row.get("live_return") is not None)
    payload: dict[str, Any] = {
        "schema_version": STATE_SCHEMA_VERSIONS["positions"],
        "kind": "positions",
        "title": "追蹤表：判斷寫下之後、真的買了之後怎麼樣",
        "generated_at": stamp.isoformat(),
        "as_of": None,
        "point_in_time": {"mode": "current", "as_of": None, "excluded": None},
        "authority": dict(_POSITIONS_AUTHORITY),
        "counters": {
            "eligible_cohorts": counters.get("eligible_cohorts"),
            "legacy_eligible_cohorts": counters.get("legacy_eligible_cohorts"),
            "total_cohorts": counters.get("total_cohorts"),
            "shadow_measurable_cohorts": counters.get("shadow_measurable_cohorts"),
            "shadow_anchored_cohorts": counters.get("shadow_anchored_cohorts"),
            "outcomes": counters.get("outcomes"),
            "measured_outcomes": counters.get("measured_outcomes"),
            "live_choices": counters.get("live_choices"),
            "live_fills": counters.get("live_fills"),
            "duplicate_cohort_companies": counters.get("duplicate_cohort_companies"),
            "orphan_cohorts": counters.get("orphan_cohorts"),
        },
        "benchmarks": {"primary": primary, "reference": reference, "available": bool(has_benchmark)},
        "aggregate": dict(aggregate),
        # D15 三量（2026-09-18）。**與 `aggregate` 並列不是取代**：等權絕對報酬回答
        # 「排序整體準不準」，這三個回答「有沒有抓到那一檔」——power-law 的賭注是
        # 小賠多檔一檔補回，平均值天生看不到它。`None` ＝ 這次沒算（舊呼叫端），
        # 不是「算了但都是 0」（L12）。
        "power_law": None if power_law is None else dict(power_law),
        # V4 賭注收斂（2026-09-19）。**第三個維度，不取代前兩個**：等權絕對問「排序整體準不準」、
        # power-law 問「有沒有抓到那一檔」，這一個問「**共識朝我們移動了嗎**」——而它不需要
        # 賣出就能驗證，也不受同漲同跌的 beta 污染（AGENTS「N 檔不等於 N 個獨立機會」）。
        # `None` ＝ 這次沒算，不是「算了但都是 0」（同 `power_law` 的取捨）。
        "bet_convergence": None if bet_convergence is None else dict(bet_convergence),
        # NAV 摘要（Phase 1 Step 1.8）：bucket 分布、最大單筆占 NAV——**只呈現**，心跳段 4 讀它。
        # `None` ＝ 這次沒算（舊呼叫端），不是「沒有持股」；讀不到持股時 `status` 照實帶出來。
        "nav_exposure": None if nav_exposure is None else dict(nav_exposure),
        # 時序（2026-09-11）。**照抄 `outcome_if_settled_today` 落的檔案，不重算**——
        # 沒有歷史就做不了樣本外驗證（ROADMAP §F：保存當時的 PIT view，事後對 actual 算誤差）。
        "aggregate_series": _outcome_series(),
        "anchor_health": None if health is None else {
            **{k: v for k, v in health.items() if k not in {"first", "last"}},
            "first": _iso(health["first"]), "last": _iso(health["last"]),
        },
        "rows": rows,
        "unavailable": [{"ticker": u.get("ticker") or u.get("research_ticker"),
                         "cohort_id": u.get("cohort_id"), "status": u.get("status")}
                        for u in unavailable],
        "live": {"rows": live, "measured": measured_live,
                 "tickers": sorted({row["ticker"] for row in live}),
                 "paper_only": sorted(paper_only)},
        # 三條 lane（Phase 5 Step 5.2）：outcome 腳本 `lanes_payload` 的摘要照抄＋live／paper 的逐列。
        "lanes": None if lanes is None else _jsonable_lanes(lanes),
        "theme_cohort": None if theme_cohort is None else _jsonable_lanes(theme_cohort),
        "price_budget": None if price_budget is None else dict(price_budget),
        "notes": {
            "two_anchors": "「live 報酬」以**實際成交價**為錨點，「shadow 報酬」以**入圖日**為錨點。"
                           "兩者語意不同：後者不含任何進場時點判斷，不構成選股能力的證據。",
            "aggregate": "等權重聚合是研究 cohort 等權的量測基準：每檔等權，回答整體有沒有跑贏。"
                         "各檔錨點日不同，這是跨持有期的粗聚合，**不是回測**（跨檔排序已退役，它不再是「排序品質」）。",
            "power_law": "D15 三量問的是**另一個問題**：有沒有抓到那一檔。"
                         "`top_contributor` 與 `rest_contribution` 是恆等式的兩端"
                         "（籃子總報酬 ＝ 最大單檔 ＋ 其餘），刻意不做除法——"
                         "籃子總報酬接近 0 時比例會爆成幾萬 %。"
                         "`maturity` 的分母是**已滿 12／24 個月的檔數**，分母 0 時 `share` 是 "
                         "`null` 不是 0.0：「還沒有一檔滿一年」與「滿了但沒翻倍」是相反的結論。"
                         "`reached_2x_ever` 用期間高點、`reached_2x_now` 用現價——"
                         "D3 定案出場只認反證，所以抱著回吐是預期內的，兩個都要看得到。",
            "bet_convergence": "V4 問的是**不依賴賣出的驗證**：自我們寫下賭注那天起，共識朝我們移動了嗎。"
                               "起算日是**賭注寫下日**不是判斷日（賭注多半晚於判斷好幾天，用判斷日會把"
                               "賭注還不存在那段期間的共識變動算成朝我們移動）。"
                               "`unchanged`（市場看過沒改）與 `not_yet_observable`（還沒輪到市場說話）"
                               "是相反的結論，不得合併；`window_days` 短時「沒動」幾乎是必然。"
                               "⚠ 同向不等於同因——共識可能因為我們沒想到的理由朝同一個方向動。",
            "sample_validity": "**樣本效度先於數字**：錨點跨度短就不得視為 N 個獨立樣本——"
                               "反過來讀的話，一份有效 n 接近 1 的觀測會看起來像 N 個獨立驗證。",
            "judgment_anchor": "要讓這張表變成選股能力的證據，需要的不是等更久，"
                               "是讓錨點帶有進場判斷（`record-choice --user-sized` 的 `decided_at`）。",
            "monitoring": "alpha live 部位目前**不在** `event_search_requests` 的自動監控範圍"
                          "（那條只走 beta instruments）——有 live 部位時沒有人在自動看跌幅。",
            # APP 只印 live／paper（2026-10-07 使用者：舊店拿掉）；history 仍在 `lanes` 裡給心跳與 outcome 腳本讀。
            "lanes": "兩條線各算各的分母（Phase 5）：**live**＝trade_log 的 alpha 成交（錨＝成交價，量買得準不準）；"
                     "**paper**＝每檔第一份 v2 敘事寫下那天（錨＝那天收盤，量判斷準不準；列上帶當時與現行的候選狀態、"
                     "首次點名它的 lead）。對主題等權組的超額每列排除本檔，"
                     "缺價的成員列出、不進平均——只印不比、不排序、不設門檻。",
            "legacy_live": "上面 `live` 那一段是**舊店**的 live fill（凍結唯讀）；`lanes.live` 讀的是 trade_log——"
                           "部位真相是 Google Sheet、收據跟著成交事件走（2026-09-16／09-22 定案）。",
        },
        "this_is_not": list(POSITIONS_THIS_IS_NOT),
        "materializer": {
            "version": POSITIONS_MATERIALIZER_VERSION,
            "python": f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
            "note": "artifact 是 derived cache，不是 authority——刪掉重跑就會回來（L10）",
        },
    }
    payload = redact_private_paths(payload)
    payload["freshness_identity"] = state_freshness_identity(
        kind="positions", as_of=None,
        # 認知狀態＝有哪些 cohort 被量測、有哪些真實成交、計數器的分子分母。
        # 價格與報酬每天都在動，那是內容變了不是判斷變了（L12）。
        identity={"tickers": sorted(str(r["ticker"]) for r in rows),
                  "measured": sorted(str(r["ticker"]) for r in rows if r["absolute_return"] is not None),
                  "live": sorted({str(row["ticker"]) for row in live}),
                  "counters": {k: payload["counters"][k] for k in
                               ("eligible_cohorts", "total_cohorts", "live_choices", "live_fills")},
                  # 三條 lane 的成員與量測起始日（價格變動不算認知變化，plan §3）。
                  "lanes": None if lanes is None else {
                      lane: {"tickers": sorted(str(r.get("ticker")) for r in (entry.get("rows") or ())),
                             "n": entry.get("n"), "measurement_start": entry.get("measurement_start")}
                      for lane, entry in payload["lanes"].items()},
                  # 有哪些組（多主題等權組 S1）：多一組或換一組＝認知變化；組員的價格變動不是。
                  "theme_cohort": [entry.get("cohort_id") for entry in (theme_cohort or {}).get("cohorts") or []]})
    payload["content_digest"] = canonical_digest(payload)
    return payload


def _jsonable_lanes(value: Any) -> Any:
    """lane 摘要與逐列裡的 `date` → ISO 字串；只轉型別、不改結構（同 outcome 腳本的 `_jsonable`）。"""
    if isinstance(value, Mapping):
        return {str(k): _jsonable_lanes(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable_lanes(v) for v in value]
    return _iso(value)


def nav_exposure_summary(exposure: Mapping[str, Any]) -> dict[str, Any]:
    """`portfolio.exposure.build_nav_exposure` 的回傳 → 心跳用的摘要（Phase 1 Step 1.8）。**純函式、只呈現**。

    bucket 分布照抄；最大單筆取非現金部位的 `nav_pct` 最大者。讀不到持股時 `status` 與 `blockers` 原樣帶出——
    「持股讀不到」與「什麼都沒持有」是相反的結論（build_nav_exposure 的同一條紀律）。"""
    positions = [p for p in exposure.get("positions") or [] if isinstance(p, Mapping)]
    top = max(positions, key=lambda p: float(p.get("nav_pct") or 0), default=None)
    return {
        "status": str(exposure.get("status") or "unknown"),
        "buckets": {str(k): float(v) for k, v in (exposure.get("buckets") or {}).items()},
        "cash_pct": exposure.get("cash_pct"),
        "positions": len(positions),
        "largest": None if top is None else {"ticker": top.get("ticker"), "nav_pct": top.get("nav_pct"),
                                             "bucket": top.get("bucket")},
        "blockers": list(exposure.get("blockers") or []),
        "failure": exposure.get("failure"),
    }


def _nav_exposure() -> dict[str, Any]:
    """讀持股（Google Sheet，readonly）→ NAV 摘要。讀不到就照實回 status（不丟例外、不猜 0）。"""
    from portfolio.exposure import build_nav_exposure

    try:
        from fetchers.gsheets import fetch_portfolio

        exposure = build_nav_exposure(list(fetch_portfolio(strict_operational=True)))
    except Exception as exc:  # noqa: BLE001 — 持股讀不到不得拖垮整份 positions artifact
        exposure = build_nav_exposure(None, upstream={"status": "unavailable", "failure": type(exc).__name__})
    return nav_exposure_summary(exposure)


def materialize_positions(*, store: StateArtifactStore | None = None,
                          generated_at: datetime | None = None) -> tuple[Path, dict[str, Any]]:
    """跑一次 outcome 的 `collect()` 並寫下 artifact。

    ⚠ **只呼叫 `collect()`，不呼叫 render**——所以不 append 排序快照、不寫聚合檔：
    materialize 端維持唯讀（那兩個寫入是 daily 那支腳本的責任，不該被 APP 重複觸發）。
    """
    import importlib.util

    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location(
        "outcome_if_settled_today", root / "scripts" / "outcome_if_settled_today.py")
    if spec is None or spec.loader is None:
        raise RuntimeError("找不到 scripts/outcome_if_settled_today.py")
    outcome = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(outcome)

    collected = outcome.collect()
    results = collected["lanes"]["history"]["rows"]
    unavailable = collected["lanes"]["history"]["unavailable"]
    benchmarks = collected["benchmarks"]
    from decision_lab.bootstrap import open_readonly_store

    store_handle = open_readonly_store()
    try:
        counters = dict(store_handle.capital_expression_counters())
    finally:
        store_handle.close()
    live_rows, paper_only = outcome.live_lane_rows(results, outcome._live_fills())
    payload = build_positions_artifact(
        results, unavailable, has_benchmark=bool(benchmarks),
        aggregate=outcome.equal_weight_aggregate(results),
        power_law=outcome.power_law_aggregate(results),
        bet_convergence=outcome._jsonable(outcome.collect_bet_convergence()),
        health=outcome.anchor_health(results),
        live_rows=live_rows, paper_only=paper_only, counters=counters,
        benchmarks=(outcome.PRIMARY_BENCHMARK, outcome.REFERENCE_BENCHMARK),
        generated_at=generated_at, nav_exposure=_nav_exposure(),
        lanes=positions_lanes(outcome, collected), theme_cohort=collected["theme_cohort"],
        price_budget=collected["price_budget"])
    target = store or StateArtifactStore()
    return target.write(payload), payload


def positions_lanes(outcome: Any, collected: Mapping[str, Any]) -> dict[str, Any]:
    """三條 lane → artifact 的 `lanes`：摘要照抄 outcome 腳本的 `lanes_payload`（不另算一份）；live／paper 附逐列，
    history 的列就是 artifact 的 `rows`（不複製第二份）。"""
    summaries = outcome.lanes_payload(collected)
    out: dict[str, Any] = {}
    for lane in outcome.LANE_KEYS:
        entry = dict(summaries[lane])
        entry["empty_text"] = outcome.LANE_EMPTY[lane]
        if lane == "history":
            entry["rows_in"] = "rows"
        else:
            entry["rows"] = [dict(row) for row in collected["lanes"][lane]["rows"]]
        if lane == "live":
            live = collected["lanes"]["live"]
            entry.update(beta_events=live.get("beta_events", 0), unmatched_sells=list(live.get("unmatched_sells") or ()),
                         problems=list(live.get("problems") or ()), skipped=list(live.get("skipped") or ()))
        if lane == "paper":
            entry["filter"] = dict(collected["lanes"]["paper"].get("filter") or {})
        out[lane] = entry
    return out


# ⚠ 2026-09-23（Phase 0 Step 0b.3）：`materialize_basket`（V3 籃子頁：ranking × overview × positions 的 join，
# 首選＝filter）隨籃子 filter 退役；kind 已於 0a.2 從封閉字彙移除，這裡是最後一段程式。


# ---------------------------------------------------------------------------
# 首頁最上面那一行：大盤同期（2026-11-08 使用者：「首屏的比組跟幾趴是什麼時間區間的？可以在這一頁最上面簡單列一下
# 指標性大盤 qqq Soxx 之類的同區間的變化嗎？看你推薦列哪幾檔」）。跟候選板一起抓、一起寫（`benchmarks` 那一格）。
# ---------------------------------------------------------------------------

#: 列哪幾檔（閱讀順序，不是名次）：美股大型科技、半導體（題材本身）、美股小型股（我們押的是邊緣小公司——看得出是小型股
#: 一起跌還是只有題材在跌）、台股大型股（候選裡台股最多）。換一檔只改這裡。**只是脈絡**：不比、不排、不換算金額
#: （AGENTS「訊號的地位」：位置指標拿去排序或調尺寸就變回訊號）。SOXX 自 2021 年起追蹤 NYSE 半導體指數，不是費半。
HOME_BENCHMARKS: tuple[Mapping[str, str], ...] = (
    {"symbol": "QQQ", "short": "QQQ", "label": "那斯達克 100", "market": "美股"},
    {"symbol": "SOXX", "short": "SOXX", "label": "美國半導體", "market": "美股"},
    {"symbol": "IWM", "short": "IWM", "label": "羅素 2000 小型股", "market": "美股"},
    {"symbol": "0050.TW", "short": "0050", "label": "台灣 50", "market": "台股"},
)


def benchmark_moves(series: Mapping[str, Sequence[Mapping[str, Any]]], *,
                    specs: Sequence[Mapping[str, str]] = HOME_BENCHMARKS) -> list[dict[str, Any]]:
    """已收盤序列 `{symbol: [{session_date, close}]}` → 每檔最近 N 個交易日的漲跌。**純函式**。

    N 與算法都是卡片那一個（`alpha.three_questions.RELATIVE_WINDOWS[0]`、`trailing_return`）：各自市場的交易日，
    假日不同起點就不同，所以每檔帶自己的起訖日。抓不到或不足 N+1 根的照列、說為什麼——不是 0（INV-3）。"""
    from alpha.three_questions import RELATIVE_WINDOWS, trailing_return

    n = RELATIVE_WINDOWS[0]
    rows: list[dict[str, Any]] = []
    for spec in specs:
        row: dict[str, Any] = {**dict(spec), "sessions": n, "return": None, "start": None, "end": None, "absence": None}
        bars = [(date.fromisoformat(str(p["session_date"])[:10]), float(p["close"]))
                for p in series.get(spec["symbol"]) or () if p.get("close") is not None]
        value, last = trailing_return(bars, n)
        if not bars:
            row["absence"] = "抓不到收盤序列（provider 沒回；可能被限流）"
        elif value is None or last is None:
            row["absence"] = f"已收盤只有 {len(bars)} 根，不足 {n + 1} 根"
        else:
            # 起點＝`trailing_return` 拿來除的那一根（它取 usable[-1-n]；bars 這裡沒有 None，兩邊是同一串）
            row.update({"return": round(value, 4), "start": bars[-1 - n][0].isoformat(), "end": last.isoformat()})
        rows.append(row)
    return rows


def home_benchmarks(*, fetch: Any = None, now: datetime | None = None) -> dict[str, Any]:
    """抓 `HOME_BENCHMARKS` 的已收盤日線並算漲跌。取價與卡片折線、計分表同一支（`fetch_close_series`，yfinance 唯讀；
    盤中未收盤的最後一根照 `closed_points` 拿掉並計數）。只在 materialize 跑——請求路徑不抓外部資料。"""
    from alpha.providers.close_series import fetch_close_series, summarize_bar_states
    from alpha.three_questions import RELATIVE_WINDOWS

    n = RELATIVE_WINDOWS[0]
    states: dict[str, str | None] = {}
    series = (fetch or fetch_close_series)([spec["symbol"] for spec in HOME_BENCHMARKS], sessions=n + 1, now=now,
                                           states=states)
    return {"window_sessions": n, "rows": benchmark_moves(series), "bar_states": summarize_bar_states(states),
            "fetched_at": (now or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat(),
            "note": f"各自市場最近 {n} 個交易日的調整後收盤漲跌，與卡片上的漲跌同一個算法；只是脈絡——不比、不排、不換算金額。"}


# ---------------------------------------------------------------------------
# state artifact：`candidates`（候選狀態板；Phase 3 Step 3.6）
# ---------------------------------------------------------------------------

CANDIDATES_MATERIALIZER_VERSION = "webapp-materialize-candidates/1"

_CANDIDATES_AUTHORITY = {
    "function": "alpha.providers.candidates.load_board",
    "command": "python -m webapp materialize --candidates",
    "note": "宣告來自敘事 ledger（append-only）；已持有來自 Google Sheet（readonly）；前提每天對讀圖、watch registry、"
            "三題稽核區重驗。本 artifact 照抄推導結果：不排序、不加權、不給尺寸。",
}


def build_candidates_artifact(board: Mapping[str, Any], *, generated_at: datetime | None = None) -> dict[str, Any]:
    """`load_board()` 的結果 → `candidates` state artifact。**純函式**。

    字彙取自零 I/O 的 `alpha.candidates`（不經 `alpha.providers`：那會把 Neo4j／Engine C／yfinance 載進來，
    請求路徑測試的「不得載入模型／IO」哨兵在 fixture 階段就被預載瞎掉——2026-09-29 3.6 審查）。"""
    from alpha.candidates import CANDIDATES_THIS_IS_NOT, GROUP_LABELS, LIST_LIGHTS, PAGE_GAPS, SIDE_LABELS

    stamp = (generated_at or datetime.now(timezone.utc)).astimezone(timezone.utc)
    payload: dict[str, Any] = {
        "schema_version": STATE_SCHEMA_VERSIONS["candidates"],
        "kind": "candidates",
        "title": "候選狀態板（可開／缺 X／不要／已持有）",
        "generated_at": stamp.isoformat(),
        "as_of": None,
        "point_in_time": {"mode": "current", "as_of": None, "excluded": None},
        "authority": dict(_CANDIDATES_AUTHORITY),
        "today": board.get("today"),
        "group_labels": dict(GROUP_LABELS),
        "side_labels": dict(SIDE_LABELS),
        "groups": {k: list(v) for k, v in (board.get("groups") or {}).items()},
        "side_groups": {k: list(v) for k, v in (board.get("side_groups") or {}).items()},
        "counts": dict(board.get("counts") or {}),
        "oldest_stall_days": dict(board.get("oldest_stall_days") or {}),
        "holdings": dict(board.get("holdings") or {}),
        "narrative_rewrite": list(board.get("narrative_rewrite") or ()),
        # 敘事 stale ③ 算了沒有（2026-10-29）：圖讀不到時「新邊沒讀」是沒算——心跳 ⑤ 照這一格印，不印成 0（INV-3）
        "new_edges_check": dict(board.get("new_edges_check") or {"status": "unavailable", "reason": "板上沒有這一格"}),
        # 敘事 stale ②④ 算了沒有（2026-11-03）：讀圖紀錄讀不到＝「判讀／家數變了」沒算；`unchecked`＝舊讀圖找不到的格數
        "reading_change_check": dict(board.get("reading_change_check")
                                     or {"status": "unavailable", "reason": "板上沒有這一格", "unchecked": None}),
        # 何時格的裁決點已過（2026-11-10，failure log #150）：申報與佔位字兩半核了沒有（日期那一半永遠核）——⑤ 照這一格印
        "checkpoint_check": dict(board.get("checkpoint_check")
                                 or {"status": "unavailable", "filings": "unavailable", "calendar": "unavailable",
                                     "reason": "板上沒有這一格"}),
        # 組變了（2026-12-03，failure log #164 第 3 次）：組帳讀到沒有——讀不到時 ⑤ 印「組變了沒算」，不印成 0（INV-3）。
        # 加法欄、不升版：讀的一方把沒有這一格讀成「沒算（舊板）」
        "cohort_check": dict(board.get("cohort_check")
                             or {"status": "unavailable", "reason": "板上沒有這一格", "parse_errors": None}),
        # 缺 X 三分法 ①（2026-10-30）：待辦池讀了沒有——讀不到時列上的 `document_requests` 是 None、狀態塊印「未算」
        "document_requests_check": dict(board.get("document_requests_check")
                                        or {"status": "unavailable", "reason": "板上沒有這一格"}),
        # 不上板的那幾檔（沒有敘事、也沒有持有）：計數在 counts.no_narrative，這裡列出是誰（2026-09-30）。
        "no_narrative": list(board.get("no_narrative") or ()),
        # 首頁名單（修訂 A11）：每一列的名字（研究寫的短名 → 名冊的 display_name → None＝畫面印代號）、燈的組序與字、
        # 「差什麼」的短字——字彙住 `alpha.candidates`，跟著資料走到畫面（L16），前端不另抄一份。
        "names": dict(board.get("names") or {}),
        "list_lights": [{"key": k, "light": light, "label": label} for k, light, label in LIST_LIGHTS],
        "page_gap_labels": dict(PAGE_GAPS),
        # 「這一版還沒選」（Phase 9C Step 9C.4）：可開列的 `choice` 一併算好的總數與讀不到的理由。板上沒有這一格（舊板）＝None，
        # 讀的一方說「沒算（舊板）」——加法欄、不升版。**不進 freshness_identity**——選擇是使用者的（A5），不是認知變了。
        "choice_check": dict(board["choice_check"]) if board.get("choice_check") is not None else None,
        # 在門檻上（ROADMAP「邊緣門檻的遲滯與在門檻上計數器」，2026-11-01）：整個宇宙逐檔；板上沒有這一格（舊板）＝None，
        # 不是 []（INV-3）。**不進 freshness_identity**——市值每天在動，落不落在帶內不是認知變了。
        "on_threshold": (list(board["on_threshold"]) if board.get("on_threshold") is not None else None),
        "on_threshold_band": board.get("on_threshold_band"),
        "edge_hard_gate_enabled": board.get("edge_hard_gate_enabled"),
        "ledger": dict(board.get("ledger") or {}),
        "readings": dict(board.get("readings") or {}),
        "rollup": dict(board.get("rollup") or {}),
        "universe": list(board.get("universe") or ()),
        # Phase 7 Step 7.0g-1：資料檢查的取數（closure-gate 讀它印）。**不進 freshness_identity**——資料品質不是認知，
        # 而且匯率每天在動；放進去會讓 Daily 天天以為「認知變了」。
        "data_checks": dict(board.get("data_checks") or {}),
        # 首頁最上面那一行：大盤同期（2026-11-08 使用者指示；`home_benchmarks`）。**不進 freshness_identity**——行情每天在動，
        # 不是認知變了（同 data_checks）。板上沒有這一格＝缺席並說為什麼，不是空列冒充「大盤沒資料」（INV-3）。
        "benchmarks": dict(board.get("benchmarks") or {"rows": [], "absence": "板上沒有這一格（這一輪沒抓大盤）"}),
        "this_is_not": list(CANDIDATES_THIS_IS_NOT),
        "materializer": {
            "version": CANDIDATES_MATERIALIZER_VERSION,
            "python": f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
            "note": "artifact 是 derived cache，不是 authority——刪掉重跑就會回來（L10）",
        },
    }
    payload = redact_private_paths(payload)

    def ids(rows: Sequence[Mapping[str, Any]]) -> list[str]:
        # 每一列的認知狀態：敘事版本、推導結果、前提失效與該重寫的理由、首屏三個字（燈變色就是認知變了）。
        return sorted(json.dumps([r.get("ticker"), r.get("brief_id"), r.get("derived"), list(r.get("preconditions") or ()),
                                  list(r.get("rewrite") or ()), r.get("three_words")], ensure_ascii=False, sort_keys=True)
                      for r in rows)

    roll = payload["rollup"]
    payload["freshness_identity"] = state_freshness_identity(
        kind="candidates", as_of=None,
        # 認知狀態＝每一組有誰（連同上面那幾格）、持股讀得到嗎與誰解析不到、哪些敘事該重寫、ledger 讀得到嗎、
        # 三題與燈的計數。滯留天數每天自己加一，那不算認知變了（對稱面：會變的都要在，不會變的都不在）。
        identity={"groups": {k: ids(v) for k, v in payload["groups"].items()},
                  "side_groups": {k: ids(v) for k, v in payload["side_groups"].items()},
                  "holdings": [payload["holdings"].get("status"), sorted(payload["holdings"].get("unresolved") or ())],
                  "rewrite": sorted(json.dumps(b, ensure_ascii=False, sort_keys=True) for b in payload["narrative_rewrite"]),
                  "new_edges_check": payload["new_edges_check"].get("status"),
                  "reading_change_check": payload["reading_change_check"].get("status"),
                  "checkpoint_check": payload["checkpoint_check"].get("status"),
                  "cohort_check": payload["cohort_check"].get("status"),
                  "no_narrative": ids(payload["no_narrative"]),
                  "ledger": [payload["ledger"].get("present"), payload["ledger"].get("parse_errors")],
                  "rollup": {k: roll.get(k) for k in ("lines", "wipeout", "not_read", "edge")}})
    payload["content_digest"] = canonical_digest(payload)
    return payload


def materialize_candidates(*, tickers: Sequence[str] | None = None, store: StateArtifactStore | None = None,
                           generated_at: datetime | None = None,
                           context: Mapping[str, Any] | None = None) -> tuple[Path, dict[str, Any]]:
    """推導整板並寫下 artifact。**不寫任何 authority**：讀敘事 ledger、讀圖對圖、watch registry、Engine C（三題 ?mode=ro；
    四盞燈與邊緣判定走一般連線）、Sheet（readonly）、邊緣判定的 FX（yfinance，與 `--beta` 同一個 get_fx_snapshot）、
    首頁最上面那一行的大盤日線（yfinance，`home_benchmarks`；2026-11-08）。
    `tickers`：宇宙；沒給就用 APP 已 materialize 的那幾檔（`ArtifactStore().tickers()`）。"""
    from alpha.providers.candidates import load_board

    # `tickers=None`＝沒指定 → 預設 store 的目錄；**空 list 是「指定了、而且是空的」**，不得悄悄換成預設目錄
    # （`--dir` 指到別的目錄時會讀到真實機器上的清單；3.6 審查）。
    universe = list(tickers) if tickers is not None else ArtifactStore().tickers()
    # `context`：同一輪個股頁用的那一份（`candidate_context(..., board=True)`）；載入失敗的缺席 context 不能拿來組板，
    # 就照舊自己載一次（失敗會原樣拋出，由呼叫端印理由）。
    shared = context if context is not None and not context.get("absence") else None
    # 自己載的那一次也讀同一個 state 目錄的結構表（「是不是新賭注」；Phase 7 Step 7.0e）
    board = load_board(universe, context=shared, structure=None if shared is not None else bet_structure(store))
    _attach_ride_node_names(board)
    _attach_list_names(board)
    _attach_open_choice(board)
    # Phase 7 Step 7.0g-1：資料檢查（營收量級）——母體＝本輪全部個股頁，不跟閉環母體走；要換匯，所以只在這裡算
    # （closure-gate 每輪都跑，只讀結果）。失敗只記理由、候選板照寫——它不是候選狀態的前提。
    try:
        from alpha.closure import REVENUE_MAGNITUDE_BAND
        from alpha.providers.data_checks import revenue_magnitude_pairs

        board["data_checks"] = {"revenue_magnitude": {
            "band": list(REVENUE_MAGNITUDE_BAND), "pairs": revenue_magnitude_pairs(sorted({str(t) for t in universe}))}}
    except Exception as exc:  # noqa: BLE001
        board["data_checks"] = {"revenue_magnitude": {"absence": f"{type(exc).__name__}: {str(exc)[:160]}"}}
    # 首頁最上面那一行（2026-11-08 使用者指示）：大盤同期。同上——抓不到只記理由、候選板照寫。
    try:
        board["benchmarks"] = home_benchmarks()
    except Exception as exc:  # noqa: BLE001
        board["benchmarks"] = {"rows": [], "absence": f"大盤沒抓到（{type(exc).__name__}: {str(exc)[:160]}）"}
    payload = build_candidates_artifact(board, generated_at=generated_at)
    target = store or StateArtifactStore()
    written = target.write(payload)
    # Phase 5 Step 5.6：artifact 寫完才記序列（artifact 寫失敗＝這一輪沒有板，不記）。序列寫失敗只印警告——
    # 候選板照樣有（plan §7）；序列漏一天會在「行數＝天數」的驗收上現形，不會安靜地消失。
    try:
        append_candidate_series(payload, path=candidate_series_path(target))
    except Exception as exc:  # noqa: BLE001
        print(f"⚠ 候選狀態序列沒寫進去（{type(exc).__name__}: {str(exc)[:160]}）——候選板 artifact 照寫",
              file=sys.stderr)
    return written, payload


#: 候選狀態每日序列（Phase 5 Step 5.6；plan §7）。預設 state 目錄時寫 `library/private/measurement/`；給了別的
#: state 目錄（測試、`--dir`、`STOCKBOT_APP_STATE_DIR`）就寫在**那個目錄裡**的 `measurement/`——試跑碰不到真實序列。
CANDIDATE_SERIES_NAME = "candidate_state_series.jsonl"
DEFAULT_MEASUREMENT_DIR = Path(__file__).resolve().parents[1] / "library" / "private" / "measurement"


def candidate_series_path(store: StateArtifactStore) -> Path:
    from .store import DEFAULT_STATE_DIR

    directory = Path(store.directory)
    if directory.resolve() == DEFAULT_STATE_DIR.resolve():
        return DEFAULT_MEASUREMENT_DIR / CANDIDATE_SERIES_NAME
    return directory / "measurement" / CANDIDATE_SERIES_NAME


def candidate_series_row(payload: Mapping[str, Any]) -> dict[str, Any]:
    """候選板 artifact → 序列的一行：四組與五個附組（修訂 A10 起多 gate_blocked）的檔數、無敘事數、最老滯留天數。**照抄 artifact 的 `counts`**，
    不另算一份（`held` 在持股讀不到時是 `None`——照抄成 `null`，不是 0）。
    ⚠ 2026-11-03（盲點修法第 18＋16 條）起 `counts` 沒有 `priced_wait`（舊的等回落讀成可開）：之前的行照留（append-only），
    讀序列的人要以 11-03 為界分開讀 `counts.open`（決定紀錄 §10.3）。"""
    from alpha.candidates import GROUPS, SIDE_GROUPS

    counts = payload.get("counts") or {}
    return {
        "date": str(payload.get("today") or date.today().isoformat()),
        "counts": {group: counts.get(group) for group in GROUPS},
        "side": {side: counts.get(side) for side in SIDE_GROUPS},
        "no_narrative": counts.get("no_narrative"),
        "oldest_stall_days": dict(payload.get("oldest_stall_days") or {}),
        # 邊緣門檻的遲滯與在門檻上（2026-11-01）：量「7 天內翻轉幾檔」要的兩個數——舊 artifact 沒有＝null，不是 0
        "edge": {"on_threshold": counts.get("on_threshold"), "not_edge_pending": counts.get("not_edge_pending")},
        # 加碼條件還沒查（2026-11-03 第 18＋16 條起記；取代同日起記的「只差已定價」——那一格隨等回落退役）：
        # 持股讀不到時是 null（已持有那一半數不到），不是 0
        "addon_unchecked": counts.get("addon_unchecked"),
        "generated_at": payload.get("generated_at"),
    }


def append_candidate_series(payload: Mapping[str, Any], *, path: Path) -> dict[str, Any]:
    """append 一行；同一天重跑只留最後一筆（以 `date` 去重，照 `_persist_aggregate`）。**只寫不讀**——心跳與 APP 不吃它。

    ⚠ 與 `_persist_aggregate` 不同的一點：**壞行原樣保留**、不丟。這份序列今天重抓拿不回昨天的值（L10：拿不回來的只能
    append），壞掉的那一行也是一筆紀錄的殘骸，留著才看得到它壞了。整檔以暫存檔＋`os.replace` 原子改寫。"""
    row = candidate_series_row(payload)
    kept: list[str] = []
    replaced = 0
    bad = 0
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                old = json.loads(line)
            except ValueError:
                bad += 1
                kept.append(line)
                continue
            if isinstance(old, Mapping) and str(old.get("date")) == row["date"]:
                replaced += 1
                continue
            kept.append(line)
    kept.append(json.dumps(row, ensure_ascii=False, sort_keys=True))
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    temp.write_text("".join(line + "\n" for line in kept), encoding="utf-8")
    os.replace(temp, path)
    return {"path": str(path), "lines": len(kept), "replaced_same_day": replaced, "bad_lines_kept": bad}


def _graph_node_names(ids: Sequence[str]) -> dict[str, str]:
    """圖裡節點的 `name`（與結構表、`get_narrative_context` 同一條查詢）。只在 materialize 用；請求路徑不碰。"""
    if not ids:
        return {}
    from query.structure import _graph_driver

    driver = _graph_driver()
    try:
        with driver.session() as session:
            return {str(r["id"]): str(r["name"]) for r in session.run(
                "MATCH (n) WHERE n.id IN $ids AND n.name IS NOT NULL RETURN n.id AS id, n.name AS name", ids=list(ids))}
    finally:
        driver.close()


def _attach_ride_node_names(board: Mapping[str, Any]) -> None:
    """候選板每一列「押在哪一格」補上節點名（2026-09-30：原本只印 `mat:inp_substrate`）。**fail-soft**：
    圖讀不到就不補——畫面照印 ID；名字只是顯示，不是認知狀態（不進 freshness identity）。"""
    rides = [ride for rows in (*(board.get("groups") or {}).values(), *(board.get("side_groups") or {}).values())
             for row in rows for ride in (row.get("rides") or ())]
    try:
        names = _graph_node_names(sorted({str(ride.get("node")) for ride in rides if ride.get("node")}))
    except Exception:  # noqa: BLE001 — 名字補不上不擋組板
        return
    for ride in rides:
        if names.get(str(ride.get("node"))):
            ride["node_name"] = names[str(ride.get("node"))]


def _attach_list_names(board: dict[str, Any]) -> None:
    """首頁名單每一列的名字（修訂 A11）：研究寫的短名（介紹 ledger）→ 名冊的 `display_name` → None（畫面印代號）。
    **純選取、fail-soft**：讀不到就是 None——名字只是顯示，不是認知狀態。不從 company_id 猜名字（`CompanyIdentity.display_name`）。"""
    tags = _taglines_loaded()
    try:
        from identity import get_registry

        registry = get_registry()
    except Exception:  # noqa: BLE001 — 名冊讀不到只讓名字退回代號
        registry = None
    names: dict[str, str | None] = {}
    for row in board_rows(board):
        cid = str(row.get("company_id") or "")
        name = ((tags.get(cid) or {}).get("short_name")) if cid else None
        if not name and registry is not None and cid:
            company = registry.company(cid)
            name = getattr(company, "display_name", None) if company is not None else None
        names[str(row.get("ticker"))] = name or None
    board["names"] = names


def _attach_open_choice(board: dict[str, Any], *, today: date | None = None, looked_path: Path | None = None) -> None:
    """首頁「這一版還沒選」（Phase 9C Step 9C.4 第 4 點；9C.5 拿掉短版 ③ 逐檔列的前置）：可開組每一列多一格 `choice`——
    `{"pending": 這一版敘事還沒選（或等到條件已到期）, "wait_until": 等到條件還沒到期的那天, "wait_expired": 上次等的是什麼}`。
    判法與心跳「可開待你選」同一支（`portfolio.looked_log.split_open_choice`），不另寫一份。**唯讀**看了沒買的帳；
    帳讀不到＝每一列 `choice` 為 None、`choice_check.status="unavailable"`——不知道哪幾檔選過，不是「都還沒選」（INV-3）。
    2026-12-10 讀②修正 A：只問**做完的**（`alpha.candidates.page_done`，與心跳同一支）——沒做完的那幾列 `choice.not_done`
    為 True、不亮「還沒選」（研究佇列的事，不是你的球）；檔數記在 `choice_check.not_done`。判不出做完沒的照樣問。"""
    from alpha.candidates import page_done
    from portfolio import looked_log as ll

    every = [r for r in (board.get("groups") or {}).get("open") or () if isinstance(r, dict)]
    not_done = [r for r in every if page_done(r) is False]
    for row in not_done:
        row["choice"] = {"pending": False, "wait_until": None, "wait_expired": None, "not_done": True}
    opened = [r for r in every if page_done(r) is not False]
    try:
        entries, _problems = ll.load(looked_path)
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        for row in opened:
            row["choice"] = None
        board["choice_check"] = {"status": "unavailable", "pending": None, "waiting": None, "not_done": len(not_done),
                                 "reason": f"看了沒買的帳讀不到（{type(exc).__name__}）——不知道哪幾檔你已經選過"}
        return
    pending, waiting = ll.split_open_choice(opened, ll.standing(entries), today=today or ll.today_local())
    expired = {str(r.get("ticker")): r.get("wait_expired") for r in pending}
    until = {str(r.get("ticker")): last.until.isoformat() if last.until else None for r, last in waiting}
    for row in opened:
        ticker = str(row.get("ticker"))
        row["choice"] = {"pending": ticker in expired, "wait_until": until.get(ticker),
                         "wait_expired": expired.get(ticker)}
    board["choice_check"] = {"status": "ok", "pending": len(pending), "waiting": len(waiting),
                             "not_done": len(not_done), "reason": None}


# ⚠ 2026-12-06（Phase 9A Step 9A.3）：`materialize_account_scorecard` 隨舊股價帳號計分表退役（不再每日抓 200 檔價），
# 待 Phase 9D 主張對帳本（Claim Track Record）接手。


# ⚠ **2026-09-23（Phase 0 Step 0b.1b）：`materialize_multi_year` 已移除。**
# 它是「要幾倍，哪一格得為真」的 state artifact producer，讀 `briefing.multi_year`（多年反向橋）。
# 多年橋整條在 Phase 0 退役（ROADMAP Phase 0／D 組）；state kind 已於 Step 0a.2 從封閉字彙移除，
# 這裡是它最後一個活的 import。


def materialize_structure_readings(*, store: StateArtifactStore | None = None,
                                   as_of: date | None = None,
                                   generated_at: datetime | None = None) -> tuple[Path, dict[str, Any]]:
    """每一份讀圖紀錄跟現在的圖還一不一致。**唯讀**：讀 ledger ＋ 查圖 ＋ 確定性比對。

    ⚠ 一次把圖的邊載進來（`_load_edges`），對每個節點各建一次 `StructureView`——
    不是每個節點各查一次圖。節點數會長，查詢次數不該跟著長。
    """
    from alpha.providers.structure_readings import known_nodes, reading_status_rows
    from engine_b.event_watch import load_watches
    from query.structure import _load_edges

    target = store or StateArtifactStore()
    # watch 那一側的重讀理由（Phase 1 Step 1.5）：需求側客戶出了新一手文件、讀圖的反證被判觸及——唯讀
    try:
        watches = list(load_watches().get("watches") or ())
    except Exception:  # noqa: BLE001 — registry 讀不到只少了這一側的理由，圖那一側照算
        watches = []
    today = as_of or date.today()
    edges = _load_edges() if known_nodes() else []
    # 算法住 provider（Step 2.6 搬出）：走圖第 4 型用同一份，不各算一次（L16）。
    rows, parse_errors = reading_status_rows(edges, today=today, as_of=as_of, watches=watches)
    payload = build_structure_readings_artifact(rows=rows, parse_errors=parse_errors,
                                                generated_at=generated_at, as_of=as_of,
                                                predictions=_prediction_table(today=today, as_of=as_of,
                                                                              watches=watches))
    return target.write(payload), payload


def materialize_layer_notes(*, pages: Sequence[str], store: StateArtifactStore | None = None,
                            generated_at: datetime | None = None) -> tuple[Path, dict[str, Any]]:
    """層說明的純文字閱讀頁（個股頁 plan S4b）。**唯讀**：讀 ledger、watch registry、raw 檔頭與抽取檔、圖的邊。

    `pages`：已 materialize 的個股頁（「哪幾頁連過來」只列真的有頁的）。**必填、沒有預設**——給空集合會把每一家都印成
    「還沒有個股頁」，那是一句假話（R1）。圖讀不到只讓「哪幾頁連過來」說讀不到；全文、出處、主張照印——那一半不靠圖。"""
    from alpha.layer_note import EVIDENCE_LABELS, SECTION_LABELS
    from alpha.providers.layer_notes import (
        CLAIM_STATES, DECLARATION_ABSENCES, layer_note_reread_rows, ledger_snapshot, note_citation_refs, note_page_row,
        source_declarations,
    )
    from engine_b import event_watch as ew
    from identity import get_registry

    from .layer_notes import build_layer_notes_artifact, cited_by

    snapshot = ledger_snapshot()
    notes = snapshot["notes"]
    watches = list(ew.load_watches().get("watches") or ())
    declarations = source_declarations(ref for note in notes.values() for ref in note_citation_refs(note))
    try:
        from alpha.providers.layer_notes import layer_note_new_edges
        from alpha.providers.structure_readings import seats_from_edges
        from query.company_assertions import load_company_assertions
        from query.structure import _load_edges

        edges = _load_edges() if notes else []
        seats: dict[str, list[str]] | None = seats_from_edges(edges)
        graph_nodes: frozenset[str] | None = frozenset({e.src for e in edges} | {e.dst for e in edges})
        # 新邊沒讀（個股頁 S6a）：與走圖第 4 型、心跳 ⑤ 同一支判法；心跳讀這裡的 `new_edges`（它不連圖）
        new_edges: dict[str, list[dict[str, Any]]] | None = (layer_note_new_edges(notes, load_company_assertions())
                                                            if notes else {})
        graph_absence = None
    except (Exception, SystemExit) as exc:  # noqa: BLE001 — 圖讀不到只讓「哪幾頁連過來」「新邊沒讀」說讀不到；缺密碼丟 SystemExit
        seats, graph_nodes, new_edges = None, None, None
        graph_absence = {"kind": "upstream_unavailable",
                         "reason": f"這次沒讀到圖（{type(exc).__name__}）——「哪幾頁連過來」與「新邊沒讀」整欄未算，不是 0"}
    reread = {row["node"]: row["reasons"]
              for row in layer_note_reread_rows(notes, watches, today=ew._today(), new_edges=new_edges)}
    registry = get_registry()
    wanted = {co for co, nodes in (seats or {}).items() if set(nodes) & set(notes)}
    wanted |= {e for note in notes.values() for claim in note.claims for e in claim.entities}
    companies = {co: {"known": registry.company(co) is not None, "ticker": registry.research_ticker(co),
                      "label": _company_label(registry, co)} for co in sorted(wanted)}
    page_set = frozenset(str(t).upper() for t in pages)
    rows = []
    loaded_diagrams = _diagrams_loaded()   # 技術示意圖（個股頁 S5b）：同層的閱讀頁也看得到
    for node in sorted(notes):
        row = note_page_row(notes[node], watches=watches, declarations=declarations["by_ref"],
                            reread=reread.get(node, ()), versions=snapshot["versions"].get(node, 1))
        row["cited_by"] = cited_by(node, row["unit"], seats=seats, graph_nodes=graph_nodes, companies=companies,
                                   pages=page_set)
        row["diagrams"] = diagrams_for_nodes(loaded_diagrams, [node])
        # 結構化的「新邊沒讀」（None＝這次沒讀到圖、沒算）：查核用、不上畫面——理由句已在 `reread` 裡
        row["new_edges"] = None if new_edges is None else [dict(e) for e in new_edges.get(node, ())]
        rows.append(row)
    payload = build_layer_notes_artifact(
        rows=redact_private_paths(rows), parse_errors=redact_private_paths(snapshot["errors"]),
        withdrawn=snapshot["withdrawn"], declaration_problems=redact_private_paths(declarations["unreadable"]),
        graph_absence=graph_absence,
        company_labels={co: info["label"] for co, info in companies.items() if info["label"]},
        diagram_rejections=(loaded_diagrams or {}).get("rejected") or (),
        labels={"sections": SECTION_LABELS, "evidence": EVIDENCE_LABELS, "claim_states": CLAIM_STATES,
                "declaration_absences": DECLARATION_ABSENCES},
        generated_at=generated_at)
    target = store or StateArtifactStore()
    return target.write(payload), payload


def materialize_buyer_health(*, store: StateArtifactStore | None = None, as_of: date | None = None,
                             generated_at: datetime | None = None,
                             anchors: Mapping[str, Any] | None = None) -> tuple[Path, dict[str, Any]]:
    """大買家健康度條（Phase 9C Step 9C.4）：需求錨序列一份。**唯讀** Engine C（與個股頁的「錨的變化」同一支 `_anchor_context`，
    as-of T 只用 `filed ≤ T` 的申報）；讀不到就寫進 artifact 的 `absence`，不擋寫檔。`anchors`：同一輪已載的那一份（測試注入）。"""
    from .buyer_health import build_buyer_health_artifact

    ctx = anchors if anchors is not None else _anchor_context(as_of)
    payload = build_buyer_health_artifact(ctx, as_of=as_of, generated_at=generated_at)
    target = store or StateArtifactStore()
    return target.write(payload), payload


def materialize_daily(*, store: StateArtifactStore | None = None, day: date | None = None,
                      heartbeat_dir: Path | None = None, leads: Mapping[str, Mapping[str, Any]] | None = None,
                      generated_at: datetime | None = None,
                      decisions_path: Path | None = None) -> tuple[Path, dict[str, Any]]:
    """「每日」頁（2026-10-07 使用者指示）：照抄 daily ⑱ 寫下的短版、當天的每日摘要與雷達收據的計數。**唯讀**。
    完整心跳五段不進這一頁（同日使用者：「不需要給我看的…拿掉」；細節照樣在 heartbeat 目錄給互動 session 查）。
    Phase 9C Step 9C.5：另組「今天的事碰到圖上哪一層」（照抄當天的 `impact_<日期>.json`，不重跑 `impact()`）與
    「浮出來、圖上還沒有的層」（lead 登記；`leads` 給測試注入）。層名讀同一個 state 目錄的結構表；讀不到只印節點 id（名字只是顯示）。"""
    from engine_b.digest import load_digest, load_impact

    from .daily import build_daily_artifact, layer_names_from, missing_layer_block, touched_block

    folder = heartbeat_dir or (Path(__file__).resolve().parents[1] / "library" / "private" / "heartbeat")
    day = day or datetime.now().astimezone().date()
    target = store or StateArtifactStore()
    try:
        structure, _fresh = target.read("structure_table")
        layer_names, layer_order = layer_names_from(structure.get("layers") or ())
    except Exception:  # noqa: BLE001 — 名字讀不到就印節點 id，兩塊照算
        layer_names, layer_order = {}, []
    if leads is None:
        try:
            from engine_b import leads as leads_mod

            leads = leads_mod.load().get("leads") or {}
        except Exception:  # noqa: BLE001 — 讀不到：「碰到哪一層」只少了一句的事實欄，「圖上還沒有的層」整塊缺席
            leads = None
    touched = touched_block(load_impact(day, out_dir=folder), day=day, leads=leads or {},
                            layer_names=layer_names, layer_order=layer_order)
    # 不拆的紀錄（讀②修正 C；唯讀 `engine_b.missing_layers` 的帳）：讀不到就全部照列並說一句，不當成「沒有人說過不拆」
    from engine_b import missing_layers as ml

    try:
        rows, _bad = ml.load(decisions_path or ml.DECISIONS_PATH)
        decisions, decisions_problem = ml.latest_by_key(rows), None
    except (OSError, UnicodeDecodeError) as exc:
        decisions, decisions_problem = None, type(exc).__name__
    missing = missing_layer_block(leads, layer_names=layer_names, decisions=decisions,
                                  decisions_problem=decisions_problem)

    def text(name: str) -> str | None:
        path = folder / name
        try:
            return path.read_text(encoding="utf-8") if path.is_file() else None
        except OSError:
            return None

    receipt_text = text(f"radar_{day.isoformat()}.json")
    try:
        radar_summary = (json.loads(receipt_text) or {}).get("summary") if receipt_text else None
    except ValueError:
        radar_summary = None
    # private 路徑在組 artifact **之前**遮（digest 算的是遮過的內容；遮在後面會讓讀取端的 digest 對不上）
    brief_md = text(f"brief_{day.isoformat()}.md")
    payload = build_daily_artifact(day=day, brief_md=redact_private_paths(brief_md) if brief_md else None,
                                   digest=load_digest(day, out_dir=folder), radar_summary=radar_summary,
                                   touched=touched, missing_layers=missing, generated_at=generated_at)
    return target.write(payload), payload


def _prediction_table(*, today: date, as_of: date | None, watches: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """圖預測對錯表（Phase 5 Step 5.4）：讀圖 ledger 全部紀錄＋語意 watch＋兩張日期對照表 → `prediction_rows`。

    - as-of 視角：明確拒絕（`point_in_time_unavailable`）——ledger 與 watch 都是「現在」的，拿現在冒充 T 會是前視（INV-6）。
    - 某個節點的 ledger 有壞行：那個節點**整個不進表**、列進 `unreadable_nodes`——壞的那行可能正是後繼，照算會把錯印成現行。
    - SourceDoc 日期：同一次 materialize 以唯讀 Cypher 取全部 `published_at`；讀不到＝`None`，錯的種類整段
      `upstream_unavailable`、終局照算。lead registry 讀不到同理（判觸及那一種）。"""
    from alpha.providers.structure_readings import known_nodes, read_reading_records
    from alpha.structure_reading.predictions import prediction_rows

    if as_of is not None:
        return {"absence": {"kind": "point_in_time_unavailable",
                            "reason": "預測表只有現在的視角：ledger 與 watch 判定都是現在的狀態，as-of 會是前視"}}
    records: dict[str, list[Any]] = {}
    unreadable: list[dict[str, Any]] = []
    for node in known_nodes():
        recs, errors = read_reading_records(node)
        if errors:
            unreadable.append({"node": node, "bad_lines": len(errors)})
        else:
            records[node] = list(recs)
    try:
        source_published: dict[str, Any] | None = _source_doc_published()
    except Exception:  # noqa: BLE001 — 讀不到圖：錯的種類缺席，終局照算
        source_published = None
    try:
        from engine_b import leads as leads_mod

        lead_published: dict[str, Any] | None = {
            str(lid): (lead or {}).get("published_at") for lid, lead in (leads_mod.load().get("leads") or {}).items()}
    except Exception:  # noqa: BLE001
        lead_published = None
    table = prediction_rows(records, today=today, watches=watches, source_published=source_published,
                            lead_published=lead_published)
    table["unreadable_nodes"] = unreadable
    table["source_dates"] = "available" if source_published is not None else "upstream_unavailable"
    table["lead_dates"] = "available" if lead_published is not None else "upstream_unavailable"
    return table


def _source_doc_published() -> dict[str, Any]:
    """SourceDoc id → `published_at`（唯讀；空就是空，不拿 retrieved_at 冒充——INV-6）。"""
    from neo4j import READ_ACCESS

    from query.structure import _graph_driver

    driver = _graph_driver()
    try:
        with driver.session(default_access_mode=READ_ACCESS) as session:
            return {str(r["id"]): r["published_at"] for r in session.run(
                "MATCH (d:SourceDoc) WHERE d.id IS NOT NULL RETURN d.id AS id, d.published_at AS published_at")}
    finally:
        driver.close()


def _outcome_series(limit: int = 180) -> dict[str, Any]:
    """等權聚合的時序。唯讀既有檔案；壞掉的行跳過但**不靜默丟掉整串**（INV-3）。"""
    path = (Path(__file__).resolve().parents[1] / "library" / "private" / "decision_lab"
            / "outcome_aggregate.jsonl")
    if not path.is_file():
        return {"rows": [], "skipped": 0,
                "reason": "尚無時序——2026-09-11 起才累積；在那之前是覆寫制，"
                          "只有當天一個快照（所以歷史拿不回來，不是讀不到）"}
    rows: list[dict[str, Any]] = []
    skipped = 0
    for line in path.read_text(encoding="utf-8").splitlines():
        text = line.strip()
        if not text:
            continue
        try:
            rows.append(json.loads(text))
        except ValueError:
            skipped += 1
    rows.sort(key=lambda r: str(r.get("date") or ""))
    return {"rows": rows[-limit:], "skipped": skipped,
            "reason": None if rows else "檔案存在但沒有可解析的列"}


#: 「沒有產頁」的規則句（Phase 9C 第 6 題）——跟著 `.meta.json` 的 `no_page` 走到 API 與前端。
NO_PAGE_RULE = ("大買家（需求錨那一頭的超大型公司，config/alpha_screen.json 的 excluded_mega_anchors）沒有現行敘事、"
                "沒有持有、沒有故事頁時不產個股頁——只當需求那一頭觀測；有敘事、持有或故事頁的照樣有頁。")


def no_page_entry(skipped: Mapping[str, str | None], *, as_of: date | None = None) -> dict[str, Any]:
    """`.meta.json` 的 `no_page`：這一輪因為「大買家、沒有敘事」而沒產頁的檔（ticker → company_id）。"""
    return {"rule": NO_PAGE_RULE, "as_of": (as_of or date.today()).isoformat(),
            "tickers": {str(t): {"company_id": cid} for t, cid in sorted(skipped.items())}}


def _previous_no_page(target: ArtifactStore) -> dict[str, Any] | None:
    """上一份 `.meta.json` 的 `no_page`（只物化幾檔時沿用——那一輪沒算宇宙，不知道誰被跳過；不是清空）。"""
    try:
        previous = json.loads((target.directory / ".meta.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    block = previous.get("no_page") if isinstance(previous, Mapping) else None
    return dict(block) if isinstance(block, Mapping) else None


def write_vocabularies(store: ArtifactStore | None = None, *, no_page: Mapping[str, Any] | None = None) -> Path:
    """把封閉字彙寫成 `.meta.json`，讓 serve 端讀得到而**不必 import `alpha`／`briefing`**。

    這是 L16 的直接應用：分類已經有 SSOT，要做的是**讓它跟著資料走到需要它的地方**，
    而不是在 APP 端再寫一份「absence_kind 是什麼意思」的對照表。

    `no_page`：這一輪算過宇宙時，因大買家規則沒產頁的檔（`no_page_entry`）；沒給＝沿用上一份（只物化幾檔的那一輪不知道）。
    """
    from alpha.absence import ABSENCE_KINDS, SETTLED_ABSENCE_KINDS
    from alpha.candidates import (
        GROUP_LABELS, LIST_GROUP_LABELS, LIST_GROUPS, PAPER_STATE_EXITS, RETIRED_STATE_LABELS,
    )
    from alpha.narrative.contracts import CANDIDATE_STATES_DECLARABLE, CANDIDATE_STATES_RETIRED
    from alpha.narrative.story_page import whitelist_payload as story_whitelist
    from alpha.providers.story_pages import STORY_PAGE_GAP_KINDS, STORY_PAGE_GAP_REMEDY, WAIT_STATUS_LABELS
    from alpha.structure_reading.contracts import READING_KIND_SHORT, READING_KINDS, READING_UNITS
    from alpha.structure_reading.predictions import OUTCOMES, UNJUDGED_OUTCOMES
    from briefing.analyst_view.contracts import (
        ACCOUNTING_BASIS_DISPLAY, CORE_PANELS, OPTIONAL_PANELS, PLAIN_ABSENCE_SHORT,
        PLAIN_BET_UNITS, PLAIN_LINE_LABELS, PLAIN_PANEL_TITLES, PLAIN_PRICED_IN, PLAIN_READINESS, PLAIN_WIPEOUT,
        PRICE_SERIES_NOTE, QUESTIONS,
        WEAK_INPUT_RULES,
    )
    from alpha.wipeout import LANE_SHORT_NAMES as WIPEOUT_SHORT_NAMES
    from briefing.analyst_view.page_schema import schema_payload as page_schema_payload

    target = store or ArtifactStore()
    target.directory.mkdir(parents=True, exist_ok=True)
    payload = {
        "absence_kinds": dict(ABSENCE_KINDS),
        "settled_absence_kinds": sorted(SETTLED_ABSENCE_KINDS),
        "accounting_basis_display": {k: dict(v) for k, v in ACCOUNTING_BASIS_DISPLAY.items()},
        # 面向使用者的白話別名（2026-09-08）。**字彙一個字沒改**——這是同一個東西的第二種說法，
        # 而且只有一份：前端不得再自己維護一張對照表（先前 app.js 的 ABSENCE_SHORT 就是重造品，L16）。
        "plain_panel_titles": {k: dict(v) for k, v in PLAIN_PANEL_TITLES.items()},
        "plain_line_labels": dict(PLAIN_LINE_LABELS),
        "plain_absence_short": dict(PLAIN_ABSENCE_SHORT),
        "plain_bet_units": dict(PLAIN_BET_UNITS),
        # 「已定價嗎」的白話（Phase 7 Step 7.0c）：首屏三個字底下與稽核區那一題的標題旁各印一次，APP 不留第二份
        "plain_priced_in": PLAIN_PRICED_IN,
        # 「會不會死」四盞燈的白話（2026-10-08）：APP 印在四盞燈上面，不留第二份
        "plain_wipeout": PLAIN_WIPEOUT,
        # 頂端那一排的燈名（兩三個字；2026-12-09 讀①：燈只在頂端出現一次）——鍵是 wipeout 面板的 line key
        "wipeout_short_names": {f"wipeout_{lane}": name for lane, name in WIPEOUT_SHORT_NAMES.items()},
        # ⚠ 2026-10-08（個股頁 S5）：首屏五題退役——首屏的段與每塊讀法來源住 `page_schema.first_screen`（下面），只有一份
        "plain_readiness": {k: dict(v) for k, v in PLAIN_READINESS.items()},
        # ⚠ 2026-09-23（Phase 0 Step 0b.1b）：plain_stance／plain_driver_labels／plain_multiple_derivation
        # 三份白話層隨估值鏈退役。
        "price_series_note": PRICE_SERIES_NOTE,
        "questions": dict(QUESTIONS),
        "weak_input_rules": dict(WEAK_INPUT_RULES),
        "core_panels": list(CORE_PANELS),
        "optional_panels": list(OPTIONAL_PANELS),
        # 首頁分組（2026-10-07 使用者指示）：順序與中文只有 `alpha.candidates` 那一份，API 照這個順序分段（L16）
        "list_groups": [{"key": key, "label": LIST_GROUP_LABELS[key]} for key in LIST_GROUPS],
        # 成績單（2026-10-28）：paper 線照「寫下判斷那天宣告的候選狀態」分組——組＝敘事能宣告的那幾種（0 也印；
        # 已持有來自 Sheet，不是我們說的話）；「現在」的兩個出口（撤回、舊版）的中文也跟著字彙走（L16）
        "claim_groups": [{"key": key, "label": GROUP_LABELS[key]} for key in CANDIDATE_STATES_DECLARABLE],
        # 退役的宣告值（2026-11-03 等回落併回可開）：寫下那天宣告等回落的 paper 列照當時的字分組（INV-6），中文跟著字彙走
        "retired_states": [{"key": key, "label": RETIRED_STATE_LABELS[key]} for key in CANDIDATE_STATES_RETIRED],
        "paper_state_exits": [{"key": key, "label": label} for key, label in PAPER_STATE_EXITS.items()],
        # 圖預測對錯表的終局：閱讀順序（JSON 寫檔會把 dict 的鍵排序，順序要用 list 帶）與不算對錯的那兩種（改寫、非斷言：
        # 成績單只印件數）——都只有 `alpha.structure_reading.predictions` 那一份
        "prediction_outcomes": {"order": list(OUTCOMES), "unjudged": list(UNJUDGED_OUTCOMES)},
        "readiness_states": {
            "ready": "核心各段都有內容，且沒有被標記需要動作",
            "ready_with_flags": "有內容，但至少一段 stale／review_required／not_applicable",
            "blocked": "至少一段核心缺內容——看 blocker_details 的 absence_kind 才知道該不該去補",
        },
        # 個股頁 schema v1.0 的合約（2026-10-08，個股頁 S2）：十三塊、元素、缺席宣告、證據等級對照——只有
        # `briefing.analyst_view.page_schema` 那一份，稽核區的填得滿表照這裡的塊與元素排（L16）
        "page_schema": page_schema_payload(),
        # 「圖」頁（2026-10-28 使用者照推薦：讀圖、走圖、層說明、結構表併成一頁）：三區、判讀短名與節點中文名
        # 跟著字彙表走到 serve 端（API 不 import alpha）
        "reading_zones": reading_zones(),
        "reading_kinds": {kind: {"short": READING_KIND_SHORT[kind], "plain": READING_KINDS[kind]} for kind in READING_KINDS},
        "reading_units": {unit: text.split("讀圖")[0] for unit, text in READING_UNITS.items()},   # 層／插槽（同候選列的推法）
        "node_labels_zh": node_labels_zh(),
        # 故事頁（Phase 8 Step 8.2）：前端重建片段用的白名單只有 `alpha.narrative.story_page` 那一份（app.js 不另抄，L16）；
        # 對不上的三種、怎麼清、等待徽章的字也跟著走
        "story_page": {**story_whitelist(), "gap_kinds": list(STORY_PAGE_GAP_KINDS),
                       "gap_remedy": dict(STORY_PAGE_GAP_REMEDY), "wait_status_labels": dict(WAIT_STATUS_LABELS)},
        # 個股頁頂端走勢圖（Phase 9C Step 9C.1）：三個區間的鍵與中文、預設區間、價格來源與怎麼讀——前端不另抄（L16）
        "price_top": {"windows": [{"key": k, "label": label} for k, label, _days in PRICE_TOP_WINDOWS],
                      "default_window": PRICE_TOP_DEFAULT_WINDOW, "sources": dict(PRICE_SOURCES),
                      "notes": dict(PRICE_TOP_NOTES)},
        # 三條線（Phase 9C Step 9C.2）：卡的四種狀態、四塊各接哪一節、快篩的欄序與欄名——前端照抄，不另寫一份（L16）
        "three_lines": _three_lines_vocabulary(),
        # 沒有產頁的大買家（Phase 9C 第 6 題）：API 與前端分得出「沒有產頁」與「讀不到」（L12）
        # 沒算過宇宙、也沒有上一份＝說不出誰被跳過（as_of=None），不是「沒有人被跳過」
        "no_page": dict(no_page) if no_page is not None else (_previous_no_page(target)
                                                              or {"rule": NO_PAGE_RULE, "as_of": None, "tickers": {}}),
    }
    path = target.directory / ".meta.json"
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=2), encoding="utf-8")
    os.replace(tmp, path)
    return path


__all__ = ["BETA_MATERIALIZER_VERSION", "BETA_THIS_IS_NOT", "GRAPH_WALK_MATERIALIZER_VERSION",
           "MATERIALIZER_VERSION", "STRUCTURE_TABLE_MATERIALIZER_VERSION",
           "STRUCTURE_TABLE_THIS_IS_NOT",
           "build_beta_artifact", "build_graph_walk_artifact", "build_overview",
           "build_structure_table_artifact", "materialize", "materialize_beta",
           "PRICE_SOURCES", "PRICE_TOP_WINDOWS", "build_price_top", "price_sources_line",
           "NO_PAGE_RULE", "no_page_entry", "SCREEN_HOME_CELLS", "THREE_LINES_CARD_STATUS",
           "materialize_graph_walk", "materialize_many", "materialize_structure_table", "materialize_view",
           "POSITIONS_MATERIALIZER_VERSION", "POSITIONS_THIS_IS_NOT",
           "build_positions_artifact", "materialize_positions",
           "build_candidates_artifact", "materialize_candidates",
           "CANDIDATE_SERIES_NAME", "DEFAULT_MEASUREMENT_DIR", "append_candidate_series", "candidate_series_path",
           "candidate_series_row",
           "redact_private_paths", "write_vocabularies",
           "materialize_daily", "materialize_layer_notes"]
