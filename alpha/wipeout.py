"""歸零旗標（D2，2026-09-18）：**這家公司會不會歸零**的四盞燈——現金跑道／負債／稀釋／going concern。

純函式，零相依、不連 DB。它們是**量測不是訊號**（AGENTS「須區分量測、訊號與脈絡」，歸零旗標與
總曝險倍數、追繳門檻同一類）：**不參與排序、不決定尺寸、不產生進出場建議**。

## 兩條不可退讓的設計判準

1. **綠燈只能由「量到了而且沒事」產生，不得由「沒量到」產生。**
   這是 L12（一表兩義：同一個表示同時承載兩件事，下游二選一而兩邊都錯）在這裡的樣子——
   把「沒查」塗成綠會給出一個憑空的安心，而那正是歸零旗標要防的失敗。所以每盞燈的第四態是
   **灰（`colour=None`）＋ 封閉字彙的 `absence_kind`**，由走到那個分支的程式自己宣告（L16），
   呈現層不得 parse 理由句去猜。

2. **零憑空參數。** 可判色的三盞只用「符號比較」加**兩個外部錨定的常數**：
   `GOING_CONCERN_HORIZON_MONTHS = 12` 是 IFRS／UK 規定董事與查核人員評估 going concern 的
   最短期間；`FULL_YEAR_DAYS = 365` 是一個完整會計年度。兩個都指得出出處，不是我們挑的數字
   （INV-5：未量測的機制不得享有默認信任——門檻自己也要指得出出處）。

## 稀釋那盞刻意**不對稱**

看到**新股發行紀錄**是**事實**（可證實，窗多短都算數）；沒看到**不等於沒有增發**（窗可能太短、公司可能沒標 tag）。
所以：有發行紀錄 → 黃；沒有紀錄、股數也沒增加、窗滿一年 → 綠；其餘 → 灰並說是哪一種（INV-2：窗不滿的等待帶到期日）。
⚠ 2026-10-01（Phase 4 Step 4.6）判色輸入由「封面股數有沒有增加」改成「新股發行金額」：股數增加同時承載員工股酬與
真增發（L12），4.0 實測國內申報人 30 檔有 24 檔亮黃——那是恆亮（L14-4）。股數變化仍照印在稽核層。

## 燈只給顏色與一句話，數字住稽核層

`reason` 刻意不含該公司的任何數值（D2「紅黃綠不給數字」）；`inputs` 帶著算出這盞燈的原始值，
供稽核層逐格顯示。消費層渲染 `colour` ＋ `reason`，稽核層渲染 `inputs` ＋ `rule`。
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Mapping, Sequence

#: 四盞燈的封閉清單。新增一盞＝改契約，不是加一個字串。
WIPEOUT_LANES: tuple[str, ...] = ("cash_runway", "debt", "dilution", "going_concern")

#: 顏色的封閉字彙。**灰不在這裡**——灰是「沒有顏色」（`colour=None`）＋ 一個 `absence_kind`，
#: 讓「這盞燈是綠的」與「這盞燈沒點亮」在型別上就不可能同形。
FLAG_COLOURS: tuple[str, ...] = ("red", "amber", "green")

LANE_LABELS: Mapping[str, str] = {
    "cash_runway": "現金跑道",
    "debt": "負債",
    "dilution": "稀釋",
    "going_concern": "going concern",
}

#: 個股頁頂端那一排的燈名（兩三個字，2026-12-09 使用者讀①：「這麼多字在幹嘛 對我來說只需要一兩句話或是圖表紅燈吧」）。
#: 燈只在頂端出現一次：每盞一個色點＋這個名字，不是綠的接一句 `short`。字只住這裡，經 `.meta.json` 給 APP（L16）。
LANE_SHORT_NAMES: Mapping[str, str] = {
    "cash_runway": "現金",
    "debt": "還債",
    "dilution": "增資",
    "going_concern": "會計師",
}

#: IFRS／UK 要求董事與查核人員評估 going concern 的**最短期間**。外部錨，不是我們挑的數字。
GOING_CONCERN_HORIZON_MONTHS: int = 12

#: 一個完整會計年度。稀釋那盞要判「綠」時，觀測窗至少要這麼長。
FULL_YEAR_DAYS: int = 365


def _flag(colour: str | None, reason: str, *, rule: str, inputs: Mapping[str, Any],
          absence_kind: str | None = None, short: str | None = None) -> dict[str, Any]:
    """`short`：首屏那一行用的幾個字（2026-10-29 使用者：「燈號跟訊息也不直覺」——四盞燈收成一行，每盞只說一小句）。
    有顏色就必須有；灰燈沒有（灰的那幾盞在首屏只列名字「沒查到：…」）。"""
    if colour is not None and colour not in FLAG_COLOURS:
        raise ValueError(f"未登記的燈色：{colour!r}；已知 {FLAG_COLOURS}")
    if colour is None and not absence_kind:
        raise ValueError("沒有顏色的燈必須宣告 absence_kind——缺席不得被壓成一句「無資料」")
    if colour is not None and absence_kind:
        raise ValueError("有顏色的燈不得帶缺席語意")
    if colour is not None and not short:
        raise ValueError("有顏色的燈必須帶 short（首屏那一行的一小句）")
    return {"colour": colour, "reason": reason, "short": short if colour is not None else None,
            "absence_kind": absence_kind, "rule": rule, "inputs": dict(inputs)}


def _operating(runway: Mapping[str, Any]) -> float | None:
    """近四季營業現金流（選填輸入，2026-10-29）。沒有＝分不出「本業燒錢」還是「擴產花錢」，燈退回自由現金流的舊判法並照說。"""
    value = runway.get("operating_cash_flow_ttm")
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


# 2026-10-29：自由現金流為負同時承載「本業燒錢」與「擴產花錢」（L12）——190 檔裡最差一盞紅的 47 檔，有 32 檔近四季有獲利，
# 抽查 6 檔（台光電、Oracle、Coherent、AAON、Williams、Amkor）營業現金流全為正，燈卻寫「本業又在燒錢」。
# 拆開的判法：營業現金流 < 0 才是本業燒錢；營業現金流 ≥ 0、自由現金流 < 0 是擴產花的比賺的多（要不要擴產是公司選的）。
_CASH_RULE = (f"自由現金流 ≥ 0 → 綠（自籌）。自由現金流 < 0 時看營業現金流：< 0（本業燒錢）且現金撐不到 "
              f"{GOING_CONCERN_HORIZON_MONTHS} 個月（IFRS／UK going-concern 最短評估期）→ 紅、撐得過 → 黃；"
              f"≥ 0（本業賺錢、擴產花得比賺得多）且現金付得起 {GOING_CONCERN_HORIZON_MONTHS} 個月的差額 → 綠、付不起 → 黃；"
              "營業現金流沒有資料 → 照自由現金流判（撐不到 → 紅、撐得過 → 黃）並說分不出是哪一種；現金、債務、自由現金流缺一 → 灰")


def cash_runway_flag(runway: Mapping[str, Any] | None) -> dict[str, Any]:
    """`runway` 是 `shared.runway.derive_runway` 的輸出形狀（status／runway_months／三個必要輸入＋選填的營業現金流）。"""
    runway = dict(runway or {})
    inputs = {k: runway.get(k) for k in ("cash_and_equivalents", "total_debt", "free_cash_flow_ttm",
                                         "operating_cash_flow_ttm", "as_of", "source", "status", "runway_months")}
    status = runway.get("status")
    if status == "self_funding":
        return _flag("green", "本業賺得出現金（自由現金流為正）——不用靠借錢或增資過日子", rule=_CASH_RULE, inputs=inputs,
                     short="本業賺得到現金")
    if status == "calculated":
        months = runway.get("runway_months")
        if not isinstance(months, (int, float)):
            return _flag(None, "跑道狀態宣稱已算出，卻沒有月數", rule=_CASH_RULE, inputs=inputs,
                         absence_kind="upstream_unavailable")
        short_of_year = months < GOING_CONCERN_HORIZON_MONTHS
        operating = _operating(runway)
        if operating is not None and operating >= 0:
            if short_of_year:
                return _flag("amber", "本業賺得出現金，但擴產花得比賺得多，手上的現金付不到一年的差額——擴產要再借錢或增資",
                             rule=_CASH_RULE, inputs=inputs, short="擴產的錢不夠付一年")
            return _flag("green", "本業賺得出現金；擴產花得比賺得多，但手上的現金付得起一年以上的差額",
                         rule=_CASH_RULE, inputs=inputs, short="本業賺錢，擴產的錢夠")
        if operating is not None:
            if short_of_year:
                return _flag("red", "本業在燒錢，照現在的速度手上的現金撐不到一年", rule=_CASH_RULE, inputs=inputs,
                             short="本業燒錢，現金撐不到一年")
            return _flag("amber", "本業在燒錢，但手上的現金撐得過一年", rule=_CASH_RULE, inputs=inputs,
                         short="本業燒錢，現金撐得過一年")
        if short_of_year:
            return _flag("red", "花的錢比賺的多，照現在的速度手上的現金撐不到一年（沒有營業現金流的資料，分不出是本業燒錢還是擴產）",
                         rule=_CASH_RULE, inputs=inputs, short="現金撐不到一年")
        return _flag("amber", "花的錢比賺的多，但手上的現金撐得過一年（沒有營業現金流的資料，分不出是本業燒錢還是擴產）",
                     rule=_CASH_RULE, inputs=inputs, short="花得比賺得多，撐得過一年")
    return _flag(None, "現金、債務、自由現金流缺一個就不判（只用部分數字會算出看起來精確的錯值）",
                 rule=_CASH_RULE, inputs=inputs, absence_kind="upstream_unavailable")


# 2026-11-10（failure log #118 第 3 次，使用者「#118 只做租賃那一半」）：總債同時承載「到期要還、要再融資的借款」與
# IFRS 16／ASC 842 掛上資產負債表的租約（L12）——IQE.L 的總債 5,394 萬英鎊裡 4,253 萬是租賃，含租賃判紅、不含是淨現金
# （公司自己寫的 adjusted net cash）。燈改比借款；租賃另列一行，看得到、不進比較。
_DEBT_RULE = ("比的是**借款**＝總債扣掉租賃負債（IFRS 16／ASC 842 掛上資產負債表的租約；2026-11-10 起）——租金按月從營運付、"
              "不會像借款一樣到期一次要還或要再融資，所以租賃另列一行、不算進比的那一邊。沒有租賃的資料 → 照總債判並說總債可能含租約；"
              "租賃比總債還大（口徑對不上）→ 照總債判。現金 ≥ 借款 → 綠（淨現金）；借款比現金多時看本業："
              "營業現金流 ≥ 0（或沒有營業現金流資料時自由現金流 ≥ 0）→ 黃；"
              "營業現金流 < 0（本業燒錢）→ 紅；沒有營業現金流資料且自由現金流 < 0 → 紅並說分不出是本業燒錢還是擴產。"
              "**純符號比較，沒有門檻**——歸零的機制是「要還的錢多於手上的錢，而且本業生不出來」。"
              "⚠ IFRS 下租金的本金那一段列在籌資活動、不在營業現金流——營業現金流對 IFRS 公司偏樂觀（#118 現金流那一半，未改）")

#: 借款的口徑（`inputs["lease_basis"]`）：分得出租賃／沒有租賃的資料／租賃比總債大。只印在稽核層，不參與判色以外的任何事。
LEASE_BASES: tuple[str, ...] = ("separated", "not_separated", "inconsistent")
_LEASE_NOTES: Mapping[str, str] = {
    "not_separated": "（總債可能含租約，分不出來）",
    "inconsistent": "（租賃比總債還大、口徑對不上，照總債判）",
}


def _borrowings(runway: Mapping[str, Any], debt: float) -> tuple[float, float | None, str]:
    """（比的那個數, 租賃負債, 口徑）。租賃只跟同一份來源的總債走（`shared.runway.derive_runway` 只在同源時帶上）；
    沒有就照總債判——**不是當成 0**：分不出來的時候，總債可能含租約（Missing ≠ Zero）。"""
    lease = runway.get("lease_liabilities")
    if isinstance(lease, bool) or not isinstance(lease, (int, float)) or lease < 0:
        return float(debt), None, "not_separated"
    if lease > debt:
        return float(debt), float(lease), "inconsistent"
    return float(debt) - float(lease), float(lease), "separated"


def debt_flag(runway: Mapping[str, Any] | None) -> dict[str, Any]:
    """與現金跑道共用同一組輸入：債務的歸零風險問的是「還得出來嗎」，不是「借了多少」。"""
    runway = dict(runway or {})
    cash = runway.get("cash_and_equivalents")
    debt = runway.get("total_debt")
    fcf = runway.get("free_cash_flow_ttm")
    operating = _operating(runway)
    inputs = {"cash_and_equivalents": cash, "total_debt": debt, "free_cash_flow_ttm": fcf,
              "operating_cash_flow_ttm": operating, "as_of": runway.get("as_of"), "source": runway.get("source")}
    if not isinstance(cash, (int, float)) or not isinstance(debt, (int, float)):
        return _flag(None, "缺現金或債務的數字，不判", rule=_DEBT_RULE, inputs=inputs,
                     absence_kind="upstream_unavailable")
    owed, lease, basis = _borrowings(runway, debt)
    inputs.update(lease_liabilities=lease, borrowings=owed if basis == "separated" else None, lease_basis=basis)
    # 分得出租賃才說「借的錢」；分不出來照舊說「欠的債」並補一句為什麼
    noun, word, note = ("借的錢", "借款", "") if basis == "separated" else ("欠的債", "債", _LEASE_NOTES[basis])
    if cash >= owed:
        # 現金 ≥ 總債時一定也 ≥ 借款——分不出租賃也能說「比借的錢多」
        return _flag("green", "手上的現金比借的錢多——不怕還債" + ("（租約另列，不算借款）" if basis == "separated" and lease
                                                               else ""),
                     rule=_DEBT_RULE, inputs=inputs, short="現金比借款多")
    if operating is not None:
        if operating >= 0:
            return _flag("amber", f"{noun}比手上的現金多，但本業每年賺得出現金——靠自己還得出來{note}", rule=_DEBT_RULE,
                         inputs=inputs, short=f"{word}比現金多，本業賺得還")
        # short 不再說「本業燒錢」：那是現金那盞的話，兩盞並排時重講一次（2026-12-09 讀① COHR「本業又在燒錢、本業燒錢」）
        return _flag("red", f"{noun}比手上的現金多、本業又在燒錢——{word}到期得靠再借錢或增資{note}", rule=_DEBT_RULE,
                     inputs=inputs, short=f"{word}比現金多，到期得靠再借或增資")
    if not isinstance(fcf, (int, float)):
        return _flag(None, f"{noun}比手上的現金多，但缺自由現金流——判不出還不還得出來{note}", rule=_DEBT_RULE,
                     inputs=inputs, absence_kind="upstream_unavailable")
    if fcf >= 0:
        return _flag("amber", f"{noun}比手上的現金多，但每年賺得出現金——靠自己還得出來{note}", rule=_DEBT_RULE,
                     inputs=inputs, short=f"{word}比現金多，賺得還")
    return _flag("red", f"{noun}比手上的現金多、花的錢又比賺的多——{word}到期可能要再借錢或增資（沒有營業現金流的資料，"
                 f"分不出是本業燒錢還是擴產）{note}", rule=_DEBT_RULE, inputs=inputs,
                 short=f"{word}比現金多，到期可能要再借或增資")


_DILUTION_RULE = (
    "**10-K／10-Q 國內申報人**：最近四季（期末落在最新已申報季度期末往回 320 天內的季度——相鄰季度期末相距 80–100 天，"
    "日曆季與 52／53 週制都剛好四季；年度期末正好是窗尾就用年度那一列）的新股發行金額"
    "（us-gaap:StockIssuedDuringPeriodValueNewIssues，SEC companyfacts）**任何一筆 > 0、而且窗內有一份募資文件** → 黃"
    "（淨加總只印：負值多半是更正，或年報與季報 tag 前後不一衍生出的負第四季——不拿來抵銷真實發行）。募資文件＝424B1–424B5、"
    "424B7、S-1、F-1（含 /A）、8-K（含 8-K/A）且含第 3.02 項（未註冊股權出售）；S-8（含 S-8 POS；員工計畫）與"
    " S-3／F-3 家族（含 /A、S-3ASR、F-3ASR、S-3MEF；只是授權）不算（封閉清單：engine_c.offerings）。窗＝發行金額那幾季的期初到最新一份定期報告的申報日，以 EDGAR 申報日落窗（INV-6）。"
    "金額 > 0 但窗內沒有募資文件 → 灰（insufficient_evidence，理由另列、窗內的 S-8／S-3 照印）；申報清單讀不到、或只涵蓋到"
    "窗的一部分（submissions 只給最近約 1000 筆、最後一次抓取早於窗尾）→ 灰（upstream_unavailable）。"
    "⚠ 已知限制：424B2／424B5 也用來發公司債，清單分不出股權或債（2026-10-03 手核：NVDA、META 配到的是 Notes；"
    "MRVL 配到的 424B5、424B2 各一份也是 Senior Notes，它的黃燈另有 8-K 第 3.02 項與 424B7 的股權文件撐著）——"
    "配到的文件逐份印在稽核層，點得回原文。窗內沒有正值、但期末落在窗內的年度有歸不到季的發行"
    "（年報有、季報加起來不到），或 tag 前後不一（負的衍生季、年度小於季度加總）→ 灰（insufficient_evidence）；"
    f"窗內沒有發行紀錄、同口徑股數也沒增加、股數觀測窗滿 {FULL_YEAR_DAYS} 天 → 綠；"
    "股數增加了卻沒有發行紀錄 → 灰（insufficient_evidence：分不出員工股酬與沒標 tag 的增發）；"
    "股數窗不滿一年且沒有發行紀錄 → 灰（附到期日）。5 年回填窗內沒有可存的這個 tag → 灰（provider_missing）；"
    "其他申報人 → 灰（method_not_applicable）。金額、占正規化市值 %、tag、歸不到季的年度差額、前後不一、同期股數變化與"
    " ATM／shelf 授權只印在稽核層、不參與判色；金額只計這一個 tag（公司另用自訂 tag 標的發行不在內）＝已知至少。"
    "可轉換特別股的發行有募資文件就照算黃——companyfacts 分不出普通股或特別股，稽核層的 accession 指得回申報原文，讀原文可改判；"
    "員工股票計畫若標在同一個 tag、窗內又沒有募資文件 → 灰（不再算黃）。⚠ 刻意不用量級門檻把黃再切成紅或綠"
    "（INV-5：沒有非憑空的門檻）"
)


def _shares_window(shares_series: Sequence[tuple[date, float]] | None, *, today: date) -> dict[str, Any]:
    """同口徑股數的 trailing 一年窗：最新一點 vs 距它 ≥365 天的最近一點（不是整條序列的頭尾）。

    ⚠ 2026-09-29（Phase 3 Step 3.3）：比頭尾會讓回填到 2021 的序列幾乎每一檔都亮黃（五年的員工股酬累積，L14-4）。
    `span_days` 量的是觀測窗（比較的兩點之間），`days_since_last` 另印那段空白（序列還活著嗎，L12）。
    ⚠ 欄位名不得含 `shares`（`alpha.contracts.FORBIDDEN_POSITION_TOKENS`：黑箱輸出不帶部位語意的欄位名）——
    股數一律寫 `outstanding`。
    """
    rows = sorted((d, v) for d, v in (shares_series or ()) if isinstance(v, (int, float)) and v > 0)
    if len(rows) < 2:
        return {"n_points": len(rows), "eligible": False, "change": None}
    first, last = rows[0], rows[-1]
    eligible = [r for r in rows if (last[0] - r[0]).days >= FULL_YEAR_DAYS]
    base = eligible[-1] if eligible else first
    out = {"n_points": len(rows), "distinct_values": len({v for _, v in rows}),
           "series_start": first[0], "base_date": base[0], "base_outstanding": base[1],
           "last_date": last[0], "last_outstanding": last[1], "span_days": (last[0] - base[0]).days,
           "days_since_last": (today - last[0]).days, "change": (last[1] - base[1]) / base[1],
           "eligible": bool(eligible)}
    if not eligible:
        # 與上面的判準同一把尺（≥ FULL_YEAR_DAYS 天）；`replace(year=+1)` 遇到 2 月 29 日的封面日會丟例外
        out["colour_available_on"] = first[0] + timedelta(days=FULL_YEAR_DAYS)
    return out


def _document_text(documents: Sequence[Mapping[str, Any]], *, limit: int = 3) -> str:
    """幾份申報的一句話：form＋申報日（8-K 帶項目）；超過 `limit` 份印「等 N 份」——accession 在稽核層 inputs 裡。"""
    def one(d: Mapping[str, Any]) -> str:
        # 8-K 只會因為第 3.02 項（未註冊股權出售）進募資文件清單——只印那一項，其他項目在稽核層 inputs 裡
        item = "（第 3.02 項：未註冊股權出售）" if str(d.get("form") or "").upper().startswith("8-K") else ""
        return f"{d.get('form')} {d.get('filed')}{item}"

    shown = "、".join(one(d) for d in documents[:limit])
    return shown + (f" 等 {len(documents)} 份" if len(documents) > limit else "")


def dilution_flag(shares_series: Sequence[tuple[date, float]] | None,
                  runway: Mapping[str, Any] | None, *, today: date, source: str | None = None,
                  issuance: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """稀釋燈。判色只看 `issuance`（新股發行金額，`engine_c.checklist._equity_issuance` 的形狀）；
    `shares_series`（同口徑在外流通股數）只決定「沒有發行紀錄時能不能說沒稀釋」並印在稽核層。

    ⚠⚠ **兩次被真實資料推翻，經過留在這裡**：
    ① 2026-09-18 首版用「窗內股數有沒有增加」×「燒不燒錢」判紅黃——COHR **+0.10%**（員工股酬等級）與 LITE
    **+15.30%** 拿到同一組顏色，IQE.L 靠 **+0.0044%** 亮紅（L12：`change > 0` 同時承載員工股酬與靠發股補缺口）。
    ② 2026-10-01 4.0 基準：trailing 一年股數比較讓國內申報人 30 檔亮黃 24 檔——仍是同一個形狀（恆亮，L14-4）。
    修法不是設量級門檻（INV-5），是換一個**只在真的發行新股時才有值**的輸入：companyfacts 的發行金額。
    ③ 2026-10-02 Phase 4 baseline：11 檔黃裡 5 檔的發行額不到市值 0.15%——金額本身也承載員工計畫配股（L12）。
    Phase 6 Step 6.6 再要一份**只在真的募資時才存在**的文件：`issuance["offerings"]`（`engine_c.checklist._offering_documents`，
    清單與判定在 `engine_c.offerings`）——窗內有募資文件才黃；沒有就灰並說出窗內只有什麼；清單讀不到或涵蓋不到窗也是灰。
    """
    shares = _shares_window(shares_series, today=today)
    issuance = dict(issuance or {})
    status = issuance.get("status")
    inputs: dict[str, Any] = {key: value for key, value in shares.items() if key != "eligible"}
    inputs.update(source=source, free_cash_flow_ttm=(runway or {}).get("free_cash_flow_ttm"),
                  issuance_status=status or "not_provided", filer_class=issuance.get("filer_class"),
                  authorizations=issuance.get("authorizations"))
    change = shares.get("change")
    if isinstance(change, (int, float)):
        inputs["outstanding_note"] = f"同期封面股數 {change:+.1%}"
    if status == "method_not_applicable":
        return _flag(None, "不是按季申報的美國公司——「有沒有發新股」這個查法不適用（股數變化在數字與出處）",
                     rule=_DILUTION_RULE, inputs=inputs, absence_kind="method_not_applicable")
    if status == "provider_missing":
        inputs["issuance_reason"] = issuance.get("reason")
        return _flag(None, "查得到的申報裡沒有發新股金額的紀錄——說不出有沒有增資（股數變化在數字與出處）",
                     rule=_DILUTION_RULE, inputs=inputs, absence_kind="provider_missing")
    if status != "ok":
        inputs["issuance_reason"] = issuance.get("reason")
        return _flag(None, "這次沒讀到發新股的資料", rule=_DILUTION_RULE, inputs=inputs,
                     absence_kind="upstream_unavailable")
    total = float(issuance.get("trailing_total") or 0.0)
    # 判色看窗內正值的加總（R2-c 覆核 #1：淨加總會被負值——更正或 tag 前後不一的負第四季——抵掉真實發行）
    issued = float(issuance["issued_total"]) if issuance.get("issued_total") is not None else max(total, 0.0)
    unattributed, inconsistent = list(issuance.get("unattributed") or ()), list(issuance.get("inconsistent") or ())
    currencies = list(issuance.get("currencies") or ())
    cap = issuance.get("market_cap_usd")
    offerings = dict(issuance.get("offerings") or {})
    inputs.update(window_after=issuance.get("window_after"), window_end=issuance.get("window_end"),
                  issuance_basis=issuance.get("basis"), quarters_found=issuance.get("quarters_found"),
                  trailing_issued=total, issued_total=issued, issued_currencies=currencies, tags=issuance.get("tags"),
                  facts=issuance.get("facts"), unattributed=unattributed, inconsistent=inconsistent,
                  market_cap_usd=cap, market_cap_absence=issuance.get("market_cap_absence"),
                  pct_of_market_cap=(issued / cap if currencies == ["USD"] and isinstance(cap, (int, float)) and cap > 0
                                     else None),
                  offerings=offerings or None)
    if issued > 0:
        # Phase 6 Step 6.6（使用者定案 §0.1 #9）：金額 > 0 同時承載「靠發股補錢」與「員工計畫配股」（L12）——
        # 再要一份**只在真的募資時才存在**的文件：窗內有募資文件才亮黃（清單與判定：`engine_c.offerings`）。
        # ⚠ 理由句不帶數字（D2：紅黃綠不給數字）——表單代號、申報日、accession 住稽核層的 inputs。
        documents = list(offerings.get("documents") or ())
        context = list(offerings.get("context") or ())
        inputs.update(offering_summary=_document_text(documents) if documents else None,
                      context_summary=_document_text(context) if context else None)
        if documents:
            return _flag("amber", "過去一年發過新股（股數變多、每股分到的變少），也有增資說明書或私募公告",
                         rule=_DILUTION_RULE, inputs=inputs, short="一年內增資過")
        if offerings.get("status") != "ok":
            inputs["offering_reason"] = offerings.get("reason")
            return _flag(None, "有發新股的金額，但募資文件清單讀不到——不判黃也不判綠",
                         rule=_DILUTION_RULE, inputs=inputs, absence_kind="upstream_unavailable")
        if not offerings.get("complete"):
            return _flag(None, "有發新股的金額、沒找到募資文件，但申報清單涵蓋不到整年——不判黃也不判綠"
                         "（涵蓋到哪裡在數字與出處）",
                         rule=_DILUTION_RULE, inputs=inputs, absence_kind="upstream_unavailable")
        inputs["issued_without_offering"] = True
        return _flag(None, "只有發行金額、沒有募資文件——員工計畫登記（股票獎酬、員工認股）與增資授權不算募資（有哪些申報在數字與出處）",
                     rule=_DILUTION_RULE, inputs=inputs, absence_kind="insufficient_evidence")
    if unattributed or inconsistent:
        why = "；".join(x for x in ("年報有新股發行、季報加起來不到——歸不到季" if unattributed else "",
                                   "年報與季報的 tag 前後不一（負的衍生季或年度小於季度加總）" if inconsistent else "")
                       if x)
        return _flag(None, f"{why}——說不出最近四季有沒有增發",
                     rule=_DILUTION_RULE, inputs=inputs, absence_kind="insufficient_evidence")
    if not shares.get("eligible"):
        inputs["colour_available_on"] = shares.get("colour_available_on")
        return _flag(None, "沒有發新股的紀錄，但股數的觀測還不滿一整年——說不出沒有增資",
                     rule=_DILUTION_RULE, inputs=inputs, absence_kind="insufficient_evidence")
    if isinstance(change, (int, float)) and change > 0:
        inputs["outstanding_note"] = f"股數 {change:+.1%}（無新股發行紀錄）"
        return _flag(None, "股數增加了，但沒有發新股的紀錄——分不出是發給員工的股票酬勞還是沒標出來的增資",
                     rule=_DILUTION_RULE, inputs=inputs, absence_kind="insufficient_evidence")
    return _flag("green", "過去一年沒有發新股，股數也沒有增加", rule=_DILUTION_RULE,
                 inputs=inputs, short="一年沒增資")


_GOING_CONCERN_RULE = (
    "只認**結構化**的 going-concern 判讀（Engine C 欄位 `going_concern_opinion`，judgment、經 pq2 寫入）："
    "substantial_doubt → 紅；no_substantial_doubt → 綠；not_reviewed 或沒有紀錄 → 灰。逐字的審計意見本身"
    "是 claim（L11-1：going concern、保留意見這類措辭精度），機械比對不得從自由文字推顏色（L15-2）——"
    "`litigation_and_audit_flags` 的散文不讀"
)


def going_concern_flag(observation: Mapping[str, Any] | None) -> dict[str, Any]:
    """`observation`：`going_concern_opinion` 的生效紀錄 `{value: {opinion, quote, page, report_date}, source, as_of}`
    （Phase 3 Step 3.2 新增欄位、Step 3.3 接上）；沒有紀錄給 None。

    ⚠ 2026-09-29 以前這盞燈恆灰（`capability_absent`：沒有能讓它判色的欄位）。欄位存在之後，沒有紀錄就是
    **還沒人寫**（`not_yet_recorded`），不再是能力缺席——兩者的下一步不同（前者去讀年報，後者去建能力）。
    IQE.L 的 KPMG 逐字仍躺在 `debt_maturity_and_covenants`；它要經 pq2 寫進新欄位才會亮。
    """
    value = (observation or {}).get("value")
    opinion = value.get("opinion") if isinstance(value, Mapping) else None
    inputs = {"opinion": opinion, "source_field": "going_concern_opinion",
              "report_date": value.get("report_date") if isinstance(value, Mapping) else None,
              "page": value.get("page") if isinstance(value, Mapping) else None,
              "quote": value.get("quote") if isinstance(value, Mapping) else None,
              "as_of": (observation or {}).get("as_of"), "source": (observation or {}).get("source"),
              "conflict": (observation or {}).get("conflict")}
    if (observation or {}).get("conflict"):
        return _flag(None, "同一天有好幾筆會計師意見的判讀，不挑一個", rule=_GOING_CONCERN_RULE,
                     inputs=inputs, absence_kind="insufficient_evidence")
    if opinion == "substantial_doubt":
        return _flag("red", "會計師在查核報告裡警告：公司能不能繼續經營下去有重大疑慮", rule=_GOING_CONCERN_RULE, inputs=inputs,
                     short="會計師警告經營有疑慮")
    if opinion == "no_substantial_doubt":
        return _flag("green", "會計師的查核報告沒有警告公司經營不下去", rule=_GOING_CONCERN_RULE, inputs=inputs,
                     short="會計師沒警告")
    if opinion == "not_reviewed":
        return _flag(None, "已登記「還沒讀會計師的查核報告」", rule=_GOING_CONCERN_RULE, inputs=inputs,
                     absence_kind="not_yet_recorded")
    return _flag(None, "還沒有人讀過會計師的查核報告（沒量到，不是沒事）", rule=_GOING_CONCERN_RULE, inputs=inputs,
                 absence_kind="not_yet_recorded")


def wipeout_flags(*, runway: Mapping[str, Any] | None,
                  shares_series: Sequence[tuple[date, float]] | None,
                  going_concern: Mapping[str, Any] | None,
                  today: date, shares_source: str | None = None,
                  issuance: Mapping[str, Any] | None = None) -> dict[str, dict[str, Any]]:
    """四盞燈一次算出。**每盞都回值**——少一盞與「那盞是綠的」不得同形（INV-3）。

    `issuance`：稀釋燈的新股發行金額（Phase 4 Step 4.6）；不給＝上游缺席（灰，不是綠）。"""
    out = {
        "cash_runway": cash_runway_flag(runway),
        "debt": debt_flag(runway),
        "dilution": dilution_flag(shares_series, runway, today=today, source=shares_source, issuance=issuance),
        "going_concern": going_concern_flag(going_concern),
    }
    if tuple(out) != WIPEOUT_LANES:
        raise ValueError(f"燈的順序／集合必須等於 WIPEOUT_LANES：{tuple(out)}")
    return out


def tally(flags: Mapping[str, Mapping[str, Any]]) -> dict[str, int]:
    """紅／黃／綠／灰各幾盞。**灰也是一個計數**，不是 0 的另一種寫法。"""
    counts: dict[str, int] = {colour: 0 for colour in FLAG_COLOURS}
    counts["unlit"] = 0
    for lane in flags.values():
        colour = (lane or {}).get("colour")
        counts[colour if colour in counts else "unlit"] += 1
    return counts


__all__ = ["FLAG_COLOURS", "FULL_YEAR_DAYS", "GOING_CONCERN_HORIZON_MONTHS", "LANE_LABELS", "LEASE_BASES",
           "WIPEOUT_LANES", "cash_runway_flag", "debt_flag", "dilution_flag",
           "going_concern_flag", "tally", "wipeout_flags"]
