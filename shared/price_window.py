"""「最近一段日子」的唯一規則：區間起點，與日線蓋不蓋得到它（Phase 9D Step 9D.7）。

個股頁頂端價格格的三個區間（`webapp.materialize.build_price_top`）與三條線快篩的「距 52 週高」
（`alpha.providers.three_lines._bars`）原本各寫一份：頂端取 `≥ last−365`、第一根晚於起點 10 天以上＝缺席；
快篩取 `> last−365`、涵蓋不滿 335 天＝資料不足——涵蓋 336–354 天的檔兩邊說法不同，起點那一天的收盤也只有一邊算
（9C.2 R2 F5；9C 結案 §4 第 4 條）。兩邊都呼叫這一支；兩份實作的那天起，後改的那份就不會回頭改前一份（L16）。
"""
from __future__ import annotations

from datetime import date, timedelta

#: 區間起點往後容許幾個日曆天才有第一根（連假、農曆年最長約九天）；超過就宣告蓋不到——不拿半段當整段。
START_SLACK_DAYS = 10


def window(first_day: date, last_day: date, days: int) -> tuple[date, bool]:
    """`(起點, 蓋得到嗎)`：起點＝最後一根往回 `days` 個日曆天，**含起點那一天**；日線第一根晚於起點超過
    `START_SLACK_DAYS` 天＝蓋不到（呼叫端宣告缺席，不拿較短的一段冒充整段）。"""
    start = last_day - timedelta(days=days)
    return start, (first_day - start).days <= START_SLACK_DAYS


__all__ = ["START_SLACK_DAYS", "window"]
