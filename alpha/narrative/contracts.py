"""投資人短評（Investor Brief，2026-09-15）：**七格前因後果、文字由 session 寫、數字由 authority 填**。

## 它解什麼

APP 的首屏原本是一堆格（現價、目標價、兩桿拆解、敏感度…）與內部名詞（session_judgment、
input_dependency）。投資人要的單位不是「格」，是「句」：什麼在放量、這家公司供什麼、為什麼卡在它、
市場現在怎麼看、我們賭什麼、對了／錯了會怎樣、什麼時候知道——**順序就是前因後果**。

## 三條規則（型別層強制，不是自律）

1. **文字由 session 寫，數字由 authority 填。** 每格文字裡的數字只能是 `{placeholder}`（封閉字彙，
   見 `PLACEHOLDERS`）；materialize 時由 read model 的 Datum 填入，所以數字永遠不會過期、也不會是 LLM 打的。
   ⚠ 允許的例外只有**年份**（`2030 年`）與**證據裡的事實數字**（`20 億美元`）——它們指得回引用；
   但 `{price}`／`{bet_target}` 這七種 authority 數字若被打成字面值，寫入端擋下。
2. **每格必帶引用**：packet 的 evidence index 的 key，或 `library/raw/<檔名>` 的一手節錄（`RAW_EXCERPT_PREFIX`；
   2026-10-21 批次二 E12）。⚠ 這一條先前寫「必須解析到 evidence index」，寫入端其實只查非空——短檢查敘事唯一的一手
   （公司自己的 10-K 節錄）本來就不在索引裡（failure log #50）。現在寫入端查 `library/raw/` 的檔真的在
   （`alpha.providers.briefs.v2_write_problems` ⑨），個股頁證據清單照列（`briefing.analyst_view.compose`）。
3. **禁字表**：`FORBIDDEN_TERMS` 裡的內部名詞出現在任何一格就拒收。首屏是投資人的，不是分析師的。

## 它不是什麼

- 不是 thesis 的替代：thesis／variant view／五軸照舊；短評是**給人讀的投影**，每一句都指得回它們的證據。
- 不是新的數字：它一個數都不產生；沒有 `{payoff}` 可填時那一格就印「（尚無）」並標 missing。
- 不跑 runtime LLM：寫的時機是研究 session（`python -m alpha research <T>` 的 packet 多了 `brief_frame`；套件叫 narrative 是因為 `alpha/brief.py` 已是 daily brief 的渲染模組），
  APP 只讀 materialize 的結果（`LLM changes cognition; APP reads cognition`）。
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from typing import Any, Mapping, Sequence

from ..errors import ContractViolation
from .depth_check import DEPTH_CHECK_KEYS, depth_check_problems

RECORD_VERSION = "investor-brief/v1"
#: v1＝原七格（含已退役的估值 placeholder）；**照讀、不改寫**，新寫一律 v2（Phase 3 Step 3.4，ROADMAP A1）。
RECORD_VERSION_V1 = RECORD_VERSION
RECORD_VERSION_V2 = "investor-brief/v2"
RECORD_VERSIONS: tuple[str, ...] = (RECORD_VERSION_V1, RECORD_VERSION_V2)

#: 七格，**順序即前因後果**。key 是封閉字彙；label 是首屏印出來的小標題。
BRIEF_SLOTS: tuple[tuple[str, str], ...] = (
    ("demand", "什麼在放量、誰在花錢"),
    ("supply", "這家公司供什麼"),
    ("bottleneck", "為什麼卡在它"),
    ("market_view", "市場現在怎麼看"),
    ("our_bet", "我們賭什麼"),
    ("if_right_if_wrong", "如果對了／錯了"),
    ("when", "什麼時候知道"),
)
SLOT_KEYS: tuple[str, ...] = tuple(k for k, _ in BRIEF_SLOTS)
SLOT_LABELS: Mapping[str, str] = dict(BRIEF_SLOTS)

#: v2 七格（Phase 3 Step 3.4，使用者定案 #1）。**題目變了的格換 key**（L12）：`supply`→`position`、
#: `market_view`→`priced_in`、`if_right_if_wrong`→`what_must_be_true`——同一個 key 承載新舊兩個題目，
#: 讀的人分不出哪一份在答哪一題。
BRIEF_SLOTS_V2: tuple[tuple[str, str], ...] = (
    ("demand", "什麼在放量、誰在花錢"),
    ("position", "坐在哪幾層／格、各占多少營收"),
    ("bottleneck", "為什麼卡在它"),
    ("priced_in", "已定價嗎"),
    ("our_bet", "我們賭什麼"),
    ("what_must_be_true", "什麼必須為真、錯的訊號是什麼"),
    ("magnitude", "量級：會長到幾倍、靠量還是靠價、窗口多長"),
    ("when", "什麼時候知道"),
)
SLOT_KEYS_V2: tuple[str, ...] = tuple(k for k, _ in BRIEF_SLOTS_V2)
SLOT_LABELS_V2: Mapping[str, str] = dict(BRIEF_SLOTS_V2)
#: v2 的選填格（不在「七格缺一不可」裡）。`magnitude`（量級，2026-11-18 使用者「量獨立一個」）：11-17 試點把量級四段寫在
#: 必須為真（①②③）與已定價（④）兩格，使用者說「分兩的地方比較難看」——四段收進同一格，首屏放「量 → 錢 → 價」那一塊。
#: 選填：沒寫的舊版照讀（append-only、不回寫），首屏那一塊照印「還沒寫」；寫了才檢查。
OPTIONAL_SLOT_KEYS_V2: frozenset[str] = frozenset({"magnitude"})


def slot_keys(version: str) -> tuple[str, ...]:
    return SLOT_KEYS_V2 if version == RECORD_VERSION_V2 else SLOT_KEYS


def slot_labels(version: str) -> Mapping[str, str]:
    return SLOT_LABELS_V2 if version == RECORD_VERSION_V2 else SLOT_LABELS

#: 每格的提問與「不得」——放進 packet 的 `brief_frame`，session 照這個寫。
BRIEF_FRAME: Mapping[str, Mapping[str, str]] = {
    "demand": {
        "question": "什麼在放量、誰在花錢？（需求端：哪個系統／哪家客戶正在花真錢，錢往哪裡流）",
        "look_at": "demand anchor、客戶端的資本承諾（投資／預付／長約）、你當初抓到的推文與文件",
        "do_not": "⚠ 不得寫『AI 需求強勁』這種沒有主詞的句子——要有誰、花多少、買什麼。⚠ 金額要指得回引用。",
    },
    "supply": {
        "question": "這家公司供什麼？（一句話說它賣的東西在那個系統裡的位置）",
        "look_at": "supplies_to 邊、產品線、分部",
        "do_not": "⚠ 不得用內部節點名（tech:external_laser_source）——用人話（CPO 用的外部雷射光源）。",
    },
    "bottleneck": {
        "question": "為什麼卡在它？（換掉它有多難、要多久、誰驗證過）",
        "look_at": "substitutability、sole_source 的客戶端印證、qualification、產能瓶頸、法規",
        "do_not": "⚠ 不得寫 sole_source／designed_in／substitutability=5——寫『目前只有它一家被設計進去』。"
                  "⚠ 供應商自己說的獨家不算，要說出是誰印證的。",
    },
    "market_view": {
        "question": "市場現在怎麼看？（市場已經把什麼算進價格了）",
        "look_at": "共識 EPS／營收成長、賣方目標價、現價對共識付的倍數",
        "do_not": "⚠ 數字一律用 placeholder：{sell_side_target}、{market_multiple}、{analyst_count}。"
                  "⚠ 不得寫 forward P/E、consensus——寫『市場付的倍數』『分析師平均』。",
    },
    "our_bet": {
        "question": "我們賭什麼？（我們跟市場的差異看法是哪一件事，一句話）",
        "look_at": "variant 假設（scenario=variant）、thesis 的爭點",
        "do_not": "⚠ 賭的必須是 variant 假設寫下的那件事，不得多寫一個 ledger 裡沒有的賭注。"
                  "⚠ 假設值用 {bet_assumption:driver[scope]}／{assumption:driver[scope]}，不得打字面值。",
    },
    "if_right_if_wrong": {
        "question": "如果對了值多少？如果判斷錯了值多少？錯的訊號是什麼？",
        "look_at": "{bet_target}、{payoff}、{downside_target}、{downside_return}、{price}、disproof 條件",
        "do_not": "⚠ 目標價與報酬一律 placeholder。⚠ 錯的訊號要是可觀測的條件，不是『情況變差』。"
                  "⚠ **對了與錯了要對稱**（D2，2026-09-16）：只寫上檔的那一半不算寫完——"
                  "首屏是使用者唯一會讀的那一屏，對稱在這裡斷掉等於沒有對稱。"
                  "⚠ 沒有 downside scenario 時**不要硬寫**：那兩個 placeholder 會印「（尚無）」並標 partial，"
                  "而「還沒做」與「做了，結論是跌幅有限」是兩件不同的事（缺席不得被壓成一句無資料）。"
                  "⚠ **不得在 placeholder 旁邊寫一句依賴那個數字大小的結論**"
                  "（「兩邊差不多大」「極不對稱」「跌不下去」）：數字由 authority 每天重填，那句話不會——"
                  "2026-09-19 實測，寫的當下用的是 +10.1%／−10.0%，填出來是 +5.7%／−13.6%，**當場就是錯的**。"
                  "要講不對稱就講「兩邊一起看」，把大小留給數字自己說。",
    },
    "when": {
        "question": "什麼時候知道？（最近的裁決點）",
        "look_at": "催化劑、檢核點、下一次財報",
        "do_not": "⚠ 日期用 {next_checkpoint_date}；『終究會被發現』不是時點。",
    },
}

#: v2 的題目（放進 packet 的 `brief_frame`）。**題目本身就是目標**（L19）——所以估值的題目整格拿掉，不是只加欄位。
BRIEF_FRAME_V2: Mapping[str, Mapping[str, str]] = {
    "demand": {
        "question": "什麼在放量、誰在花錢？（需求端：哪個系統／哪家客戶正在花真錢，錢往哪裡流）",
        "look_at": "你押的那份讀圖的需求側、客戶端的資本承諾（投資／預付／長約）",
        "do_not": "⚠ 不得寫『AI 需求強勁』這種沒有主詞的句子——要有誰、花多少、買什麼。⚠ 金額要指得回引用。",
    },
    "position": {
        "question": "它坐在哪幾層／哪幾格？各占多少營收？（出現在數字裡了嗎——引用「年增 {in_numbers_latest}（{in_numbers_as_of}）」，"
                    "它填的是年增率不是營收；只有占比序列時引用「{in_numbers_mix_latest}（{in_numbers_mix_as_of}）」）",
        "look_at": "rides[] 的讀圖供給側、分部／產品線占比、三題稽核區「出現在數字裡了嗎」的營收序列與占比序列",
        "do_not": "⚠ 不得用內部節點名——用人話。⚠ 答了 `answers.in_numbers`＝yes／no 這一格就必須含 {in_numbers_latest} 或 "
                  "{in_numbers_mix_latest}，而且引用的那個要有值。",
    },
    "bottleneck": {
        "question": "為什麼卡在它？（引用你押的那份讀圖結論；誰想殺它＝反向路徑上的替代者）",
        "look_at": "rides[] 的讀圖判讀（護城河／量）、substitutability、客戶端印證、反向路徑",
        "do_not": "⚠ 不得寫 sole_source／designed_in／substitutability=5——寫『目前只有它一家被設計進去』。"
                  "⚠ 供應商自己說的獨家不算，要說出是誰印證的。",
    },
    "priced_in": {
        # 2026-12-09 Phase 9C 讀①（修訂 A8）：題目從「自己跟自己的三年歷史比」（9A 已退役的尺）改成三條線——
        # 使用者讀 COHR：「為何這邊說長約內容已定價 但三條線那邊說長約做滿能到2x?」（兩邊講的年份不同、頁上沒說）。
        "question": "已定價嗎？現價買到哪一年（三條線 ②：現價要的營收是哪一年共識的幾倍），還沒買的是哪一段（③ 做滿要的哪些不在共識裡）",
        "look_at": "三條線賠率卡（安全墊／現價反推已結帳未來／做滿天花板；`python -m alpha three-lines card <T>`）與遠期共識倍數、共識是哪個會計年度；"
                   "沒有卡就寫現價對哪一年的共識營收或盈餘是幾倍、出處",
        "do_not": "⚠ 寫「已反映」「已定價」一定寫到哪一年（例：『明年 FY2028 的共識現價大致付了；長約做滿要的營收與淨利率不在共識裡』），"
                  "不寫沒有年份的「已反映」。"
                  "⚠ 舊尺（自家三年 P/S 百分位、主題等權組中位數）2026-12-06 退役、12-09 拆乾淨：{own_history_pctile}、{own_history_basis}、"
                  "{cohort_median} 與「自家三年」一出現就拒收（`RETIRED_RULE_MARKS`）。⚠ 仍不寫單點目標價、不設分數門檻，"
                  "寫出理由，不寫目標價、不寫同業折價、不寫報酬（相對組漲幅也是報酬，只在稽核區）。"
                  "⚠ **不得寫依賴數字大小、卻沒寫日期的位置結論**（高檔、偏貴、便宜、中間、頂部……）：數字每天在動、這句不會——"
                  "2026-10-20 實測 6 份已定價格的形容詞和當天的數字打架。要描述位置就寫明日期（「寫這句的 YYYY-MM-DD 當天…」）。",
    },
    "our_bet": {
        "question": "我們賭的是哪一件事？押的是層還是插槽？",
        "look_at": "rides[] 的單位與讀圖結論、thesis 的爭點",
        "do_not": "⚠ 賭的是一件可被反證的事，不是一個價格。",
    },
    "what_must_be_true": {
        # Phase 7 Step 7.0c（使用者 2026-10-04 Q6／A1 定案）：五題的第②題「押對了夠大嗎」住這一格——要翻倍，
        # 營業數字要到多少、在什麼時候。它回答「押對了夠大嗎」，**不用目標價**。
        "question": "什麼必須為真？**要翻倍需要什麼**（營收、出貨、產能或毛利要到多少、在什麼時候）？錯的訊號是什麼？",
        "look_at": "disproof[]（每條都會自動登記成 watch）、讀圖與 thesis 的反證；翻倍的起點：{market_cap}（市值）、"
                   "{revenue_ttm}（近四季營收）",
        "do_not": "翻倍的起點可以用 {market_cap}；條件用營業數字（營收、出貨、產能、毛利）。"
                  "⚠ **不寫目標價、股價、報酬率**；{price}、{own_history_pctile}、{cohort_median} 仍不得出現在這一格。"
                  "⚠ 不算「倍數回到三年中位數時營收要多少才翻倍」——那一步會把贏家說服走（AXTI 照這樣算會得出要 40 倍營收）。"
                  "⚠ 錯的訊號要是可觀測的條件，不是『情況變差』。"
                  "⚠ 錯的訊號寫成「錯的訊號：A（第 1 條）；B（第 2、3 條）」——N＝disproof[] 的順序，讀圖自己的反證寫"
                  "「讀圖第 N 條」；編號指不到拒收、沒標的印出來（2026-11-10，failure log #140）。"
                  "判「不要」的寫出**為什麼翻不了倍**就算數（2026-10-21 使用者照推薦；ROADMAP Phase 7 驗收②）。",
    },
    "magnitude": {
        # 2026-11-18 使用者「量獨立一個」：11-17 試點的量級四段（研究日誌三十九）收成一格。選填。
        "question": "（選填）量級四段：①成長拆解——營收成長裡量、價、組合各占多少；②量的天花板——基期 × 產能倍數 × 單價變化 × 稼動率，"
                    "算出天花板是近四季營收的幾倍、是哪一季的跑速；③供給時鐘——別家的新產能何時開出、買方的長約鎖到哪一年，"
                    "天花板跑到的時候窗口還開著嗎；④兩因子並排——營收天花板倍數｜現價買到哪一年（三條線卡 ②：現價要的營收是哪一年共識的幾倍），"
                    "**並排不相乘**（2026-12-09 舊尺全拆：原本的第二因子是自家三年百分位）",
        "look_at": "法說與季報的產能、產量、單價說法；同層別家的擴產與長約（偵探的線索包）；共識營收軌跡；"
                   "{revenue_ttm}（近四季營收）、{market_cap}、三條線卡 ②",
        "do_not": "⚠ **兩因子不相乘、不換算價格**：不寫目標價、價格區間、報酬率、「倍數回到中位數時值多少」（G3 不復活）。"
                  "{price} 不得出現在這一格。⚠ 缺輸入就寫「無法量：缺哪個輸入」，不補假設；推一步要標。"
                  "⚠ 位置詞（高檔、偏貴…）要寫明日期，規則同已定價那一格。⚠ 算得出天花板的，登一條加碼條件（confirm[]）、下一次財報後到期。",
    },
    "when": {
        "question": "什麼時候知道？（最近的裁決點）",
        "look_at": "催化劑、檢核點、下一次財報",
        # 2026-11-22（A0 提案 §1）：原本寫「日期用 {next_checkpoint_date}」——那個佔位字讀 thesis 的檢核點名冊，可開 17 檔
        # 在名冊裡沒有任何今天以後的檢核點、卻有 10 檔用了它，依據層印「（尚無）」。對帳日（賭注句第 3 格）讀的是這一格
        # 自己寫出的日子，所以日子要寫出來、而且帶年份（沒寫年份的「9 月底」會被當成下一個 9 月）。舊版不回寫。
        "do_not": "⚠ **寫出日期（帶年份）與那一份文件**，例：「2026-12-10 前的 11 月營收」「2026 年度財報（法定期限 2027-03-31）」；"
                  "{next_checkpoint_date} 只在檢核點名冊有這一檔時用（名冊沒有時它印「（尚無）」）。『終究會被發現』不是時點。",
    },
}

#: placeholder 封閉字彙 → 填值時取哪一格。**只有這些**；別的 `{…}` 一律拒收。
PLACEHOLDERS: Mapping[str, str] = {
    "price": "現價（Engine C；含報價單位）",
    "base_target": "base 目標價（valuation.fair_value）",
    "bet_target": "賭注目標價（variant fair value）",
    "base_return": "base 隱含價格報酬（simple）",
    "payoff": "賭注對了的隱含價格報酬（simple）",
    "downside_target": "判斷錯了的目標價（downside scenario fair value）",
    "downside_return": "判斷錯了的隱含價格報酬（simple）",
    "sell_side_target": "賣方目標價均值（Engine C 快照）",
    "market_multiple": "市場對共識付的倍數",
    "analyst_count": "分析師人數",
    "value_date": "目標價是哪一天的值",
    "next_checkpoint_date": "最近的檢核點／催化劑日期",
    "ripeness": "熟成度：已裁決／有指名假設的催化劑數（V1；沒有連結時印「（尚無）」）",
    "gap_closure": "市場承認了嗎：自判斷日以來共識每股盈餘的移動（V2）",
}
#: v2 的 placeholder 字彙（Phase 3 Step 3.4）：拿掉已退役估值鏈的九個與帶參數的兩種（它們的值來源已不存在，
#: 填出來恆是「（尚無）」），留下仍有 authority 的五個，加三題稽核區的七個。
PLACEHOLDERS_V2: Mapping[str, str] = {
    "price": "現價（Engine C；含報價單位）",
    "analyst_count": "分析師人數",
    "next_checkpoint_date": "最近的檢核點／催化劑日期",
    "ripeness": "熟成度：已裁決／有指名假設的催化劑數",
    "gap_closure": "市場承認了嗎：自判斷日以來共識每股盈餘的移動",
    "own_history_pctile": "已定價①：自家三年歷史百分位（三題稽核區）",
    "own_history_basis": "已定價①的口徑（EV/S 或 P/S）",
    "cohort_median": "已定價②：主題等權組同口徑中位數",
    # 已定價③（相對組 30／90 個交易日漲幅）**不在首屏字彙**（2026-09-30 使用者定案：首屏不放價格報酬）——
    # 只在個股頁稽核區印（`three_questions` 各行）；首屏要談就用文字描述，不引用數字。
    "in_numbers_latest": "出現在數字裡了嗎：營收序列最新一點的**年增率**（YoY；不是營收本身——寫「年增 {in_numbers_latest}」；沒有營收序列時印（尚無））",
    "in_numbers_as_of": "出現在數字裡了嗎：營收序列最新一點的日期",
    # 2026-10-14：占比序列另給一組（以前占比會填進 {in_numbers_latest}——同一個 placeholder 有時是年增率、有時是占比，
    # 這家公司日後有了營收序列，「占營收升到 {in_numbers_latest}」就會安靜地印成「+25%」，L12）。
    "in_numbers_mix_latest": "出現在數字裡了嗎：分部／產品線占比序列最新一次的各塊占比（例「Microelectronics 52%、…」；沒有占比序列時印（尚無））",
    "in_numbers_mix_as_of": "出現在數字裡了嗎：占比序列最新一次的日期",
    # Phase 7 Step 7.0c：「要翻倍需要什麼」的起點。只給起點、不給目標——條件由寫敘事的人用營業數字寫在文字裡。
    "market_cap": "翻倍的起點：市值（Engine C 快照的現價 × 流通股數，報價單位換成結算幣別、不做匯率換算；含幣別與日期）",
    "revenue_ttm": "近四季營收（Engine C 快照的 TTM，財報幣別；日期是快照的取數日，不是財報期末）",
}
#: 已退役的規則留在敘事裡的記號（Phase 9C 修訂 A9，2026-12-09 舊尺全拆；使用者：「不要只改一個個股喔 要改就改整個架構」）。
#: 記號 → 它指的是哪一條已退役的規則。**新寫的敘事任何一格與候選理由帶到就拒收**（`alpha.providers.briefs.v2_write_problems`）；
#: 現行敘事帶到的份數是待做清單的被動格「敘事還在用舊尺」（`engine_b.todo_ledger`）——舊紀錄 append-only 不改，換版時照新題目寫。
#: 三個 placeholder 仍在 `PLACEHOLDERS_V2`：舊紀錄照填照印（拿掉的話舊敘事一讀就是解析錯誤），只是不准再寫。
#: 只收逐字記號（L16：不用會誤報的 linter）——「自家三年」只出現在舊尺的寫法裡（12-09 實查 130 份現行敘事：127 份的已定價格、
#: 23 份候選理由），「非邊緣」只出現在已拆的市值與分析師門檻（25 份候選理由、19 份 our_bet 的「不是因為非邊緣」）。
RETIRED_RULE_MARKS: Mapping[str, str] = {
    "{own_history_pctile}": "已定價的舊尺：自家三年 P/S 百分位（2026-12-06 Phase 9A 退役；已定價看三條線卡 ②）",
    "{own_history_basis}": "已定價的舊尺：自家三年百分位的口徑（同上）",
    "{cohort_median}": "已定價的舊尺：主題等權組中位數（同上）",
    "自家三年": "已定價的舊尺：自家三年 P/S 百分位（同上）",
    "非邊緣": "已拆的邊緣門檻（市值 100 億美元、分析師 12 家；2026-12-06 Phase 9A 拆，不必再寫「不是因為非邊緣」）",
    # Phase 9D Step 9D.7（9C 結案 §4 第 5 條：AEHR 頁的研究文字寫「structural_score_q1 null、不在瓶頸排序內」）：
    # 跨檔瓶頸排序與它的分數 Phase 0（2026-09-23）退役。12-12 實查 130 份現行敘事與故事帳 0 份帶到——加進來不讓任何一頁退回名單；
    # AEHR 那句住在舊的 session 判斷檔（`library/private/alpha/judgments/`，已沒有寫入端），不在敘事裡，這張表擋不到它（只記）。
    "瓶頸排序": "已退役的跨檔瓶頸排序（2026-09-23 Phase 0 退役：不輸出跨檔全序）",
    "structural_score": "已退役的瓶頸排序分數（同上）",
}


def retired_marks_in(text: str) -> list[str]:
    """一段字裡帶到的退役記號（照 `RETIRED_RULE_MARKS` 的順序）。寫入端與待做清單的被動格共用這一個（L16）。"""
    return [mark for mark in RETIRED_RULE_MARKS if mark in (text or "")]


def brief_retired_marks(brief: Any) -> list[tuple[str, str]]:
    """一份敘事每一格與候選理由裡的退役記號 → [(格, 記號)]。寫入端 ⑮ 與 ⑤「敘事還在用舊尺」共用這一個（L16）。"""
    cs = getattr(brief, "candidate_state", None)
    places = [*((s.key, s.text) for s in getattr(brief, "slots", ()) or ()),
              ("candidate_state.reason", (getattr(cs, "reason", None) or "") if cs is not None else "")]
    return [(label, mark) for label, text in places for mark in retired_marks_in(text)]


def brief_rule_gaps(brief: Any) -> list[str]:
    """這一份敘事是不是照**現行規則**寫的（Phase 9C 修訂 A11「照顧得來的才上頁」）→ 不是的話列出哪裡不是；空＝現行。
    個股頁「做完」的判定、首頁名單的「沒做深」與 ⑤ 都讀這一個（L16）。規則再改時在這裡多一條（或在退役記號表多一個），
    舊的頁就自動退回名單——不必逐頁記得。"""
    if brief is None:
        return ["沒有敘事"]
    if getattr(brief, "record_version", None) != RECORD_VERSION_V2:
        return ["舊版敘事（v1）"]
    gaps = []
    marks = brief_retired_marks(brief)
    if marks:
        gaps.append("還在用已退役的舊尺（" + "、".join(sorted({mark for _, mark in marks}))[:80] + "）")
    cs = getattr(brief, "candidate_state", None)
    if cs is not None and cs.state in TRACK_REQUIRED_STATES and not cs.track:
        gaps.append("還沒分軌")
    return gaps


#: `what_must_be_true` 不得出現的 placeholder：價格與已定價的數字（「對了值多少」已退役，那一格只談條件）。
WHAT_MUST_BE_TRUE_FORBIDDEN: frozenset[str] = frozenset({
    "price", "own_history_pctile", "cohort_median"})
#: `magnitude`（量級）不得出現的 placeholder：現價——兩因子並排只引用自家歷史的位置，不換算價格（G3）。
MAGNITUDE_FORBIDDEN: frozenset[str] = frozenset({"price"})


def placeholder_vocab(version: str) -> Mapping[str, str]:
    return PLACEHOLDERS_V2 if version == RECORD_VERSION_V2 else PLACEHOLDERS


#: 帶參數的 placeholder：`{assumption:driver[scope]}`（base 值）／`{bet_assumption:driver[scope]}`（variant 值）。
PARAM_PLACEHOLDER = re.compile(r"\{(assumption|bet_assumption):([a-z_]+)\[([^\]{}]+)\]\}")
SIMPLE_PLACEHOLDER = re.compile(r"\{([a-z_]+)\}")

#: 首屏禁字表。出現任何一個就拒收——這是首屏的定義，不是風格建議。
FORBIDDEN_TERMS: tuple[str, ...] = (
    "session_judgment", "input_dependency", "heuristic_proxy", "base-case", "base case", "implied return",
    "隱含報酬", "EPS 差異貢獻", "倍數差異貢獻", "兩桿", "non-GAAP", "non_gaap", "GAAP", "sole_source",
    "designed_in", "substitutability", "evidence tier", "evidence_tier", "variant view", "variant_view",
    "consensus_inverted", "expectation gap", "expectation_gap", "readiness", "absence_kind",
    "forward P/E", "forward PE", "fair value", "fair_value", "tech:", "co:", "mat:", "engine_c://", "graph://",
)


def _nonempty(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ContractViolation(f"{label} 必須是非空字串")
    return value


def placeholders_in(text: str) -> list[str]:
    """一段文字裡用到的 placeholder（含帶參數的，原樣回傳），順序保留。"""
    found: list[str] = []
    for match in PARAM_PLACEHOLDER.finditer(text):
        found.append(match.group(0))
    stripped = PARAM_PLACEHOLDER.sub("", text)
    for match in SIMPLE_PLACEHOLDER.finditer(stripped):
        found.append(match.group(0))
    return found


def validate_slot_text(slot: str, text: str, *, version: str = RECORD_VERSION_V1) -> None:
    """一格文字的三條規則：禁字、placeholder 字彙（依版本）、不得有未知的 `{…}`。"""
    for term in FORBIDDEN_TERMS:
        if term.lower() in text.lower():
            raise ContractViolation(f"brief[{slot}] 含首屏禁字 {term!r}——短評是給投資人讀的，不是分析師欄位")
    vocab = placeholder_vocab(version)
    for token in placeholders_in(text):
        if PARAM_PLACEHOLDER.fullmatch(token):
            if version == RECORD_VERSION_V2:
                raise ContractViolation(
                    f"brief[{slot}] 用了 {token}——v2 沒有帶參數的 placeholder（假設 ledger 的值來源已隨估值鏈退役）")
            continue
        name = token[1:-1]
        if name not in vocab:
            raise ContractViolation(
                f"brief[{slot}] 用了未登記的 placeholder {token}；已知 {sorted(vocab)}"
                + ("" if version == RECORD_VERSION_V2 else " 與 {assumption:driver[scope]}／{bet_assumption:driver[scope]}"))
    leftover = SIMPLE_PLACEHOLDER.sub("", PARAM_PLACEHOLDER.sub("", text))
    if "{" in leftover or "}" in leftover:
        raise ContractViolation(f"brief[{slot}] 有不成對或格式錯誤的大括號")


@dataclass(frozen=True, slots=True)
class BriefSlot:
    key: str
    text: str
    evidence_refs: tuple[str, ...]
    record_version: str = RECORD_VERSION_V1

    def __post_init__(self) -> None:
        keys = slot_keys(self.record_version)
        if self.key not in keys:
            raise ContractViolation(f"brief slot 未登記：{self.key!r}；{self.record_version} 已知 {keys}")
        _nonempty(self.text, f"brief[{self.key}].text")
        validate_slot_text(self.key, self.text, version=self.record_version)
        if not self.evidence_refs:
            raise ContractViolation(f"brief[{self.key}] 必須至少引用一條證據——每一句都要指得回它從哪來")
        if any(not isinstance(r, str) or not r.strip() for r in self.evidence_refs):
            raise ContractViolation("evidence_refs 每一項必須是非空字串")

    @property
    def placeholders(self) -> tuple[str, ...]:
        return tuple(placeholders_in(self.text))


#: 候選狀態（Phase 3 Step 3.4，使用者定案 #2）。寫的人能宣告的只有這三個；**`held`（已持有）一律由 Sheet 推導**，不收。
#: 2026-11-03（盲點修法第 18＋16 條；AGENTS「候選狀態是封閉字彙：可開／缺 X／不要／已持有」）：「已定價等回落」併回可開——
#: 已定價寫成可開裡的一句脈絡，不是一個分組。
CANDIDATE_STATES_DECLARABLE: tuple[str, ...] = ("open", "missing", "pass")
#: 退役的宣告值 → 現在怎麼讀。舊紀錄照讀（append-only、不回寫、brief_id 不變），一律讀成右邊那一態（`CandidateState.effective`）；
#: 新寫的由寫入端拒收（`alpha.providers.briefs.v2_write_problems`）——放在 parse 路徑擋，舊紀錄會解析失敗、從候選板安靜消失。
CANDIDATE_STATES_RETIRED: Mapping[str, str] = {"priced_wait": "open"}
CANDIDATE_STATES: tuple[str, ...] = (*CANDIDATE_STATES_DECLARABLE, "held")
#: 缺 X 的三分法（2026-10-30 使用者「好 可以」；failure log #117；ROADMAP「缺 X 三分法與文件請求上限」②）：
#: `filing`＝X 會在下一份公開文件出現（等事件）、`layer`＝X 是層的問題（層深讀的入口）、`user_document`＝X 可能寫在使用者
#: 拿得到的券商報告／法說 memo 裡（向使用者要文件；同時開著的請求上限由 drain 執行、程式只印）。只有 `missing` 能帶；
#: 舊紀錄沒寫＝「未分」，不壓成任何一種（L12）。
MISSING_KINDS: tuple[str, ...] = ("filing", "layer", "user_document")
MISSING_KIND_LABELS: dict[str, str] = {"filing": "等 filing", "layer": "層的問題", "user_document": "你去券商拿得到"}
#: 三題中由寫的人宣告的兩題（會死嗎由四盞燈機械回答，不由人答）。
ANSWER_KEYS: tuple[str, ...] = ("priced_in", "in_numbers")
ANSWER_VALUES: tuple[str, ...] = ("yes", "no", "unmeasurable")
#: 醒來／觸及／到期的敘事來源 watch 在下一版的處置（對到 watch 既有的封閉收據字彙，§5 第 6 點）。
#: `confirmed`（Phase 7 Step 7.0d）：加碼條件被觸及＝「結構確認了」——**提醒，不是買進訊號**；處置它的那一版照樣自己判候選狀態。
ACK_DISPOSITIONS: tuple[str, ...] = ("still_holds", "thesis_changed", "retired", "confirmed")
RIDE_UNITS: tuple[str, ...] = ("layer", "socket")
#: 反證的 `source`：自己寫的（self）、thesis 的 claim／memo 條目、或讀圖 id——**指得回原文**（L18）。
DISPROOF_SOURCE_PREFIXES: tuple[str, ...] = ("self", "thesis:", "claim:", "sr_")
#: 反證可以連結（`link_source_ref`）的既有 watch 來源鍵：thesis 條目、讀圖反證、層說明主張（2026-10-07 S4a 加）。
LINKABLE_SOURCE_PREFIXES: tuple[str, ...] = ("thesis:", "reading:", "layer_note:")
#: 敘事格引用一手節錄的寫法（批次二 E12；failure log #50）：`library/raw/<檔名>`——寫入時檔案要在、證據清單照列。
#: 同層說明的 `raw:<檔名>`（`webapp.diagrams`）同一條規則：寫入時檢查指得回、呈現時列出。
RAW_EXCERPT_PREFIX = "library/raw/"


def _iso_day(value: Any, label: str) -> date:
    try:
        return date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        raise ContractViolation(f"{label} 必須是 YYYY-MM-DD（收到 {value!r}）") from None


@dataclass(frozen=True, slots=True)
class Ride:
    """敘事騎的一格：節點＋單位（層／插槽）＋那時現行的讀圖 id。"""

    node: str
    unit: str
    reading_id: str

    def __post_init__(self) -> None:
        _nonempty(self.node, "rides[].node")
        if self.unit not in RIDE_UNITS:
            raise ContractViolation(f"rides[].unit 必須是 {RIDE_UNITS} 之一（收到 {self.unit!r}）")
        if not str(self.reading_id).startswith("sr_"):
            raise ContractViolation("rides[].reading_id 必須是讀圖 id（sr_…）")

    def as_dict(self) -> dict[str, str]:
        return {"node": self.node, "unit": self.unit, "reading_id": self.reading_id}


@dataclass(frozen=True, slots=True)
class NarrativeDisproof:
    """敘事依賴的一條反證（L7 三件套＋實體＋到期＋出處）。寫入即登記成語意 watch，或以來源鍵連到已在盯的那一筆。"""

    condition: str
    check_frequency: str
    action_48h: str
    entities: tuple[str, ...]
    expires: date
    source: str
    link_source_ref: str | None = None
    #: 逾期型（2026-11-03，盲點修法第 10 條②；審查 strategy-4：事件型反證要等一份新文件才醒，輸家常常什麼都不發）：
    #: 條件寫成「X 未在 expires 前發生」，到期本身就是觸發。只是宣告——到期照舊是重問，不自動判觸及、不改出場規則。
    #: as_dict 只在 True 時寫——舊紀錄的 brief_id 不變。
    deadline: bool = False

    def __post_init__(self) -> None:
        _nonempty(self.condition, "disproof[].condition")
        _nonempty(self.check_frequency, "disproof[].check_frequency（L7：核查頻率）")
        _nonempty(self.action_48h, "disproof[].action_48h（L7：觸發後 48 小時動作）")
        if not isinstance(self.deadline, bool):
            raise ContractViolation(f"disproof[].deadline 只收 true／false（收到 {self.deadline!r}）——逾期型反證的宣告，不寫＝false")
        if not any(str(e).startswith("co:") for e in self.entities):
            raise ContractViolation("disproof[].entities 至少一個 co:*（語意 watch 只認 co:*；INV-1）")
        if not isinstance(self.expires, date):
            raise ContractViolation("disproof[].expires 必須是日期")
        if not str(self.source).startswith(DISPROOF_SOURCE_PREFIXES):
            raise ContractViolation(f"disproof[].source 必須是 {DISPROOF_SOURCE_PREFIXES} 之一開頭（指得回原文，L18）")
        # 2026-10-07（S4a）：層說明的主張也能被連結——敘事的反證與層的主張同一條件時，連結既有 watch、不重登
        if self.link_source_ref is not None and not str(self.link_source_ref).startswith(LINKABLE_SOURCE_PREFIXES) \
                or (self.link_source_ref is not None and "#" not in str(self.link_source_ref)):
            raise ContractViolation(
                "disproof[].link_source_ref 必須是既有 watch 的來源鍵（thesis:…#n、reading:…#n 或 layer_note:…#n）")

    def as_dict(self) -> dict[str, Any]:
        out = {"condition": self.condition, "check_frequency": self.check_frequency, "action_48h": self.action_48h,
               "entities": sorted(self.entities), "expires": self.expires.isoformat(), "source": self.source,
               "link_source_ref": self.link_source_ref}
        if self.deadline:
            out["deadline"] = True
        return out


@dataclass(frozen=True, slots=True)
class NarrativeConfirm:
    """敘事的一條**加碼條件**（Phase 7 Step 7.0d；使用者 2026-10-04 A2）：「這件事發生，代表結構被確認了」
    （客戶自己的文件點名它、合格狀態走到量產、數字出現在營收裡……）。

    與反證對稱：L7 三件套＋實體＋到期＋出處，寫入即登記成語意 watch（`brief:<id>#c<n>`、`condition_role=confirm`）、
    到期是重問。**觸及只提醒「結構確認了」，不是買進訊號、不改候選狀態**；觸及與到期都進 `narrative_rewrite`。
    不連結既有 watch（沒有 `link_source_ref`）：加碼條件是這一版敘事自己的主張。"""

    condition: str
    check_frequency: str
    action_48h: str
    entities: tuple[str, ...]
    expires: date
    source: str

    def __post_init__(self) -> None:
        _nonempty(self.condition, "confirm[].condition")
        _nonempty(self.check_frequency, "confirm[].check_frequency（L7：核查頻率）")
        _nonempty(self.action_48h, "confirm[].action_48h（L7：觸及後 48 小時動作）")
        if not any(str(e).startswith("co:") for e in self.entities):
            raise ContractViolation("confirm[].entities 至少一個 co:*（語意 watch 只認 co:*；INV-1）")
        if not isinstance(self.expires, date):
            raise ContractViolation("confirm[].expires 必須是日期")
        if not str(self.source).startswith(DISPROOF_SOURCE_PREFIXES):
            raise ContractViolation(f"confirm[].source 必須是 {DISPROOF_SOURCE_PREFIXES} 之一開頭（指得回原文，L18）")

    def as_dict(self) -> dict[str, Any]:
        return {"condition": self.condition, "check_frequency": self.check_frequency, "action_48h": self.action_48h,
                "entities": sorted(self.entities), "expires": self.expires.isoformat(), "source": self.source}


#: 「不要」的依據能指的三條線卡格（Phase 9C 修訂 A10）：鍵 → 卡上那一格的名字。封閉字彙——卡上沒有的格寫不進去。
PASS_BASIS_CARD_CELLS: Mapping[str, str] = {
    "floor": "三條線卡 ① 安全墊", "paid_for": "三條線卡 ② 現價已結帳多少未來", "ceiling": "三條線卡 ③ 做滿天花板",
    "supply_clock": "三條線卡・供給時鐘", "orders": "三條線卡・財報三陷阱：訂單", "cash": "三條線卡・財報三陷阱：現金",
    "ownership": "三條線卡・財報三陷阱：股權", "peak": "三條線卡・週期高峰利潤",
}
#: 指到敘事那一句的逐字最短幾個字（空白壓掉後算）——一兩個字指不出是哪一句。
PASS_BASIS_MIN_QUOTE = 8
#: 軌別（Phase 9C 修訂 A11，2026-12-09 使用者：「我們要的是A軌跟B軌跟都不是吧」「都ok 做完吧」）：敘事宣告的是**下注的那三種**；
#: 字彙與三條線卡的 `alpha.three_lines.TRACKS` 同一份（卡多一個 pass_wait「Pass・等條件」——那是不押，敘事寫成缺 X 或不要；
#: `tests/test_track_gate_a11.py` 守兩邊的鍵與字一致，L16）。「都不是」＝不要，不帶軌別。
TRACKS: Mapping[str, str] = {"b_track": "B 軌", "a_track": "A 軌", "cycle_timing": "週期時間差"}
#: 宣告這幾態時必須分軌（可開）；缺 X 可以先分、不強制（還在等一件事）；不要不帶。
TRACK_REQUIRED_STATES = frozenset({"open"})
#: B 軌有紅燈時，依據要指到的卡格——安全墊指得出來（AGENTS 候選狀態那一條）。
B_TRACK_CUSHION_CELLS = frozenset({"floor", "cash"})


def _squash_ws(text: Any) -> str:
    return " ".join(str(text or "").split())


@dataclass(frozen=True, slots=True)
class PassBasis:
    """「不要」的理由指到哪裡（Phase 9C 修訂 A10，2026-12-09 使用者「好 go A」：「『不要』只留給四項都過了、但研究判斷不押的
    情況，而且理由必須指得到敘事裡的某一句，或三條線卡的某一格」）。每一條二選一：`slot`＋`quote`（這一版敘事某一格裡的逐字，
    `InvestorBrief` 核逐字真的在那一格）或 `card`（`PASS_BASIS_CARD_CELLS` 的一格；寫入當下這一檔要有卡，寫入端核）。"""
    slot: str | None = None
    quote: str | None = None
    card: str | None = None

    def __post_init__(self) -> None:
        if (self.card is None) == (self.slot is None):
            raise ContractViolation("candidate_state.basis 每一條二選一：{slot, quote}（這一版敘事某一格的逐字）"
                                    "或 {card}（三條線卡的某一格）")
        if self.card is not None:
            if self.quote is not None:
                raise ContractViolation("candidate_state.basis 指卡的那一條不帶 quote（卡的格由鍵指）")
            if self.card not in PASS_BASIS_CARD_CELLS:
                raise ContractViolation(f"candidate_state.basis.card 必須是 {sorted(PASS_BASIS_CARD_CELLS)} 之一（收到 {self.card!r}）")
            return
        if self.slot not in SLOT_KEYS_V2:
            raise ContractViolation(f"candidate_state.basis.slot 必須是 v2 的格 {SLOT_KEYS_V2} 之一（收到 {self.slot!r}）")
        if len(_squash_ws(self.quote).replace(" ", "")) < PASS_BASIS_MIN_QUOTE:
            raise ContractViolation(f"candidate_state.basis.quote 至少 {PASS_BASIS_MIN_QUOTE} 個字——要指得出是那一格的哪一句")

    @property
    def label(self) -> str:
        return PASS_BASIS_CARD_CELLS[self.card] if self.card else f"敘事・{SLOT_LABELS_V2[self.slot]}"

    def as_dict(self) -> dict[str, Any]:
        return {"card": self.card} if self.card else {"slot": self.slot, "quote": self.quote}

    def view(self) -> dict[str, Any]:
        """候選列與畫面照抄的形狀：哪一種、鍵、那一格的名字、逐字（指卡的沒有逐字）。"""
        return {"kind": "card" if self.card else "slot", "key": self.card or self.slot, "label": self.label,
                "quote": self.quote}


@dataclass(frozen=True, slots=True)
class CandidateState:
    state: str
    watch_id: str | None = None
    reason: str | None = None
    #: 缺 X 的三分（`MISSING_KINDS`，2026-10-30）：只有 state=missing 能帶；None＝未分（舊敘事沒寫，重寫時補）
    missing_kind: str | None = None
    #: 等回落的重開條件（`Reopen`，2026-11-01）：只有 state=priced_wait 能帶。2026-11-03 等回落退役後只剩舊紀錄帶著它
    #: （照讀、不再叫醒任何東西）
    reopen: "Reopen | None" = None
    #: 「不要」的依據（`PassBasis`，修訂 A10）：只有 state=pass 能帶。新寫的「不要」寫入端要求至少一條；舊紀錄沒寫照讀
    #: （候選列標「舊紀錄：理由沒指到依據」、⑤ 不專程清）
    basis: "tuple[PassBasis, ...]" = ()
    #: 軌別（`TRACKS`，修訂 A11）與它的依據（同 `PassBasis` 的寫法：敘事某一格的逐字或三條線卡某一格）。可開寫入端必填；
    #: 缺 X 可選；不要不帶（「都不是」）。舊紀錄沒寫照讀——候選板的「分軌」那一項沒過、首頁退回沒做深
    track: str | None = None
    track_basis: "tuple[PassBasis, ...]" = ()

    def __post_init__(self) -> None:
        if self.state == "held":
            raise ContractViolation("candidate_state 不收 held——「已持有」一律由 Sheet 推導，寫的人不能宣告（定案 #2）")
        if self.state not in CANDIDATE_STATES_DECLARABLE and self.state not in CANDIDATE_STATES_RETIRED:
            raise ContractViolation(f"candidate_state.state 必須是 {CANDIDATE_STATES_DECLARABLE} 之一（收到 {self.state!r}）")
        if self.state in ("missing", "priced_wait") and not str(self.watch_id or "").strip():
            raise ContractViolation(f"candidate_state={self.state} 必須帶 watch_id（缺 X 要指向一筆在等的 watch；"
                                    "舊紀錄的等回落也都帶著）")
        if self.state == "pass" and not str(self.reason or "").strip():
            raise ContractViolation("candidate_state=pass 必須帶 reason（「不要」附理由、append-only）")
        if self.missing_kind is not None:
            if self.state != "missing":
                raise ContractViolation(f"missing_kind 只有 candidate_state=missing 能帶（收到 state={self.state!r}）")
            if self.missing_kind not in MISSING_KINDS:
                raise ContractViolation(f"missing_kind 必須是 {MISSING_KINDS} 之一（收到 {self.missing_kind!r}）")
        if self.reopen is not None and self.state != "priced_wait":
            raise ContractViolation(f"reopen 只有 candidate_state=priced_wait 能帶（收到 state={self.state!r}）")
        if self.basis and self.state != "pass":
            raise ContractViolation(f"basis 只有 candidate_state=pass（不要）能帶（收到 state={self.state!r}）")
        if self.track is not None:
            if self.track not in TRACKS:
                raise ContractViolation(f"candidate_state.track 必須是 {sorted(TRACKS)} 之一（收到 {self.track!r}；"
                                        "「都不是」就寫不要、不帶軌別）")
            if self.state == "pass":
                raise ContractViolation("candidate_state=pass（不要）不帶 track——「不要」就是都不是")
            if not self.track_basis:
                raise ContractViolation("candidate_state.track 要附 track_basis（至少一條：敘事某一格的逐字或三條線卡某一格）")
        elif self.track_basis:
            raise ContractViolation("track_basis 要和 track 一起寫")

    @property
    def effective(self) -> str:
        """現在怎麼讀這一態：退役的宣告值換成接手它的那一態（舊的等回落讀成可開，2026-11-03），其餘原樣。
        候選板、滯留、喚醒 watch 的歸屬都讀這一個；成績單的「錨點那天宣告的狀態」照原字（當時說的話不改寫，INV-6）。"""
        return CANDIDATE_STATES_RETIRED.get(self.state, self.state)

    def as_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"state": self.state, "watch_id": self.watch_id, "reason": self.reason}
        if self.missing_kind is not None:        # 沒寫就不進 payload——舊紀錄的 brief_id 是從這個 dict 算出來的，不能變
            out["missing_kind"] = self.missing_kind
        if self.reopen is not None:              # 同上：沒寫就不進 payload
            out["reopen"] = self.reopen.as_dict()
        if self.basis:                           # 同上（修訂 A10）
            out["basis"] = [b.as_dict() for b in self.basis]
        if self.track is not None:               # 同上（修訂 A11）
            out["track"] = self.track
            out["track_basis"] = [b.as_dict() for b in self.track_basis]
        return out

    @property
    def track_label(self) -> str | None:
        return TRACKS.get(self.track) if self.track else None


#: 重開條件「兩個值都寫不出來」時 text 的開頭（寫理由）。
REOPEN_NOT_APPLICABLE_PREFIX = "不適用："


@dataclass(frozen=True, slots=True)
class Reopen:
    """等回落的重開條件（2026-11-01 使用者「兩點都照你建議吧」；failure log #124；plan 2026-11-01-002 P1）。

    ⚠ 2026-11-03 等回落併回可開（盲點修法第 18＋16 條）：新紀錄寫不出等回落，這個形狀只剩舊紀錄照讀——不叫醒、不印、不比對。

    寫敘事的人宣告「股價或自家三年百分位到哪裡就重開」——**每份敘事自己寫的判斷**（同反證條件），不是系統門檻
    （AGENTS「已定價不設門檻」照舊：系統沒有一個全體適用的數字）。達成只叫醒重問，不改候選狀態、不給動作。
    `price_at_or_below`：研究代號報價單位的收盤價（和候選板的收盤序列同一條，調整後收盤；分割後要換版）；
    `own_pctile_at_or_below`：三題稽核區那一條自家三年百分位（0–100）。兩個都寫不出來時 text 以「不適用：」開頭寫理由。"""
    text: str
    price_at_or_below: float | None = None
    own_pctile_at_or_below: float | None = None

    def __post_init__(self) -> None:
        if not str(self.text or "").strip():
            raise ContractViolation("reopen.text 必須寫一句話：到哪裡就重開、為什麼是這個數")
        for key in ("price_at_or_below", "own_pctile_at_or_below"):
            value = getattr(self, key)
            if value is not None and (isinstance(value, bool) or not isinstance(value, (int, float))
                                      or not math.isfinite(value) or value <= 0):
                raise ContractViolation(f"reopen.{key} 必須是正數或 null（收到 {value!r}）")
        if self.own_pctile_at_or_below is not None and self.own_pctile_at_or_below > 100:
            raise ContractViolation("reopen.own_pctile_at_or_below 是自家三年百分位（0–100）")
        if not self.machine_checkable and not str(self.text).strip().startswith(REOPEN_NOT_APPLICABLE_PREFIX):
            raise ContractViolation("reopen 至少要一個可機械比對的值（price_at_or_below／own_pctile_at_or_below）；"
                                    f"兩個都寫不出來時 text 以「{REOPEN_NOT_APPLICABLE_PREFIX}」開頭寫理由")

    @property
    def machine_checkable(self) -> bool:
        return self.price_at_or_below is not None or self.own_pctile_at_or_below is not None

    def as_dict(self) -> dict[str, Any]:
        # 數字一律寫成 float：70 與 70.0 是同一個條件，不能因為寫法不同算出兩個 brief_id
        return {"text": self.text,
                "price_at_or_below": None if self.price_at_or_below is None else float(self.price_at_or_below),
                "own_pctile_at_or_below": (None if self.own_pctile_at_or_below is None
                                           else float(self.own_pctile_at_or_below))}


@dataclass(frozen=True, slots=True)
class Answers:
    priced_in: str
    in_numbers: str

    def __post_init__(self) -> None:
        for key in ANSWER_KEYS:
            if getattr(self, key) not in ANSWER_VALUES:
                raise ContractViolation(f"answers.{key} 必須是 {ANSWER_VALUES} 之一")

    def as_dict(self) -> dict[str, str]:
        return {"priced_in": self.priced_in, "in_numbers": self.in_numbers}


@dataclass(frozen=True, slots=True)
class HistoryNotComparable:
    since: date
    reason: str
    source: str

    def __post_init__(self) -> None:
        _nonempty(self.reason, "history_not_comparable.reason")
        _nonempty(self.source, "history_not_comparable.source")

    def as_dict(self) -> dict[str, str]:
        return {"since": self.since.isoformat(), "reason": self.reason, "source": self.source}


@dataclass(frozen=True, slots=True)
class Acknowledgement:
    watch_id: str
    disposition: str
    note: str

    def __post_init__(self) -> None:
        _nonempty(self.watch_id, "acknowledged_touched[].watch_id")
        if self.disposition not in ACK_DISPOSITIONS:
            raise ContractViolation(f"acknowledged_touched[].disposition 必須是 {ACK_DISPOSITIONS} 之一")
        _nonempty(self.note, "acknowledged_touched[].note")

    def as_dict(self) -> dict[str, str]:
        return {"watch_id": self.watch_id, "disposition": self.disposition, "note": self.note}


@dataclass(frozen=True, slots=True)
class PricedSnapshot:
    """寫入當下的已定價①（自家三年百分位）——**寫入端從當下的三題記下，不收手寫**（ROADMAP 已定價變動計數器，
    failure log #94：沒有它，換騎會把舊的已定價判斷包裝成新日期，「判斷日的百分位」也只能事後回算）。
    有值與缺席二擇一（L12）；缺席要說理由。不進 brief id（它是寫入入口的觀測，不是寫的人的主張）。"""

    recorded_on: date
    value: float | None = None
    absence_kind: str | None = None
    reason: str | None = None
    basis: str | None = None
    as_of: str | None = None
    multiple: float | None = None

    def __post_init__(self) -> None:
        if (self.value is None) == (self.absence_kind is None):
            raise ContractViolation("priced_at_write：value 與 absence_kind 必須恰好一個（有值與缺席二擇一）")
        if self.absence_kind is not None and not str(self.reason or "").strip():
            raise ContractViolation("priced_at_write：缺席必須說明理由")

    def as_dict(self) -> dict[str, Any]:
        return {"recorded_on": self.recorded_on.isoformat(), "value": self.value, "absence_kind": self.absence_kind,
                "reason": self.reason, "basis": self.basis, "as_of": self.as_of, "multiple": self.multiple}


#: 已定價的位置詞（ROADMAP 已定價變動計數器；failure log #94）：priced_in 那一格與候選理由裡，**沒寫日期**的句子出現
#: 就拒收——數字每天重填、這句不會。只在寫入端（`alpha/providers/briefs.py`），不在 parse（舊紀錄照讀）。
#: 刻意不收：偏低（NVTS「這個百分位只會偏低」講量測偏差）、高點／低點／最高／最低（多半是有日期的價格事實）、
#: 高處／低處（「這三年的低處是一家…公司」講歷史）、高端（產品等級）。2026-10-21 回放（R2 補「最貴」後）：priced_in
#: 命中 12 份、理由命中 8 份、聯集 15 份，逐句人工看過沒有誤報；有日期的寫法（1815「寫這句的 2026-10-18 當天…頂部」）放行。
#: 「最便宜」由「便宜」涵蓋。
#: 2026-12-02 補同義詞（L16；failure log #94／#137 同族）：4991.TWO 的已定價寫「第 {own_history_pctile} 百分位——落在自己三年
#: 區間的上段」過了寫入端（詞表有「中段」沒有「上段」）。回放現行 115 份 v2 敘事＋故事：上段 1（2768.T 故事「中上段」）、
#: 低段 3（3563.TW）、偏高 7（3167.TW、5801.T、6278.T、6327.T、6727.TWO、8021.TW×2「倍數在自己的歷史裡偏高」），逐句看過
#: 都是沒寫日期的位置結論、沒有誤報；下段、高段 0（對稱面一起收）。不收：上半／下半（「2025 下半年」講時間，6 處全是）、
#: 單獨的「貴」（1519.TW「不貴只是相對它自己」講量測口徑）。
PRICED_POSITION_WORDS: tuple[str, ...] = ("高檔", "低檔", "頂部", "底部", "上緣", "下緣", "偏貴", "最貴", "便宜", "中段",
                                          "中間", "偏上", "偏下", "上段", "下段", "高段", "低段", "偏高")
#: 日期標記：寫出的日子，或「寫這／寫入時／寫時」（候選板印判斷日，寫入時＝那一天）。單獨的「當天」不算——
#: 「法說會當天之後股價在高檔」不是寫入日（R2 2026-10-21）。
PRICED_DATE_MARK = re.compile(r"\d{4}-\d{1,2}-\d{1,2}|\d{1,2}-\d{1,2}\s*收盤|\d{1,2}\s*月\s*\d{1,2}\s*日|寫這|寫入時|寫時")
#: 候選理由不是專講價格的欄位：「指引下緣」「循環底部」「中段製程」是別的事——理由那一欄只在句子同時講到價格時才檢查
#: （R2 2026-10-21；priced_in 那一格本來就是講價格，照舊每句都檢查）。
PRICED_PRICE_WORDS: tuple[str, ...] = ("自家", "百分位", "P/S", "EV/S", "價格", "股價", "倍數", "估值")
_SENTENCE_SPLIT = re.compile(r"[。；\n]")


def undated_position_claims(text: str, *, require_price_word: bool = False) -> list[tuple[list[str], str]]:
    """沒寫日期、卻用了位置詞的句子：[(命中的詞, 那一句)]。`require_price_word`：只看同時講到價格的句子（候選理由用）。"""
    out: list[tuple[list[str], str]] = []
    for sentence in _SENTENCE_SPLIT.split(text or ""):
        words = [w for w in PRICED_POSITION_WORDS if w in sentence]
        if require_price_word and not any(p in sentence for p in PRICED_PRICE_WORDS):
            continue
        if words and not PRICED_DATE_MARK.search(sentence):
            out.append((words, sentence.strip()))
    return out


#: 期別寫死在最新一期的佔位字旁（failure log #137 同族：佔位字每天重填最新一期、旁邊的期別凍在寫入那天）——CECO「第二季營收年增
#: {in_numbers_latest}」、4971.TWO「8 月營收年增 {in_numbers_latest}」（11-10）、3081.TWO「9 月營收年增 {in_numbers_latest}
#: （{in_numbers_as_of}）」（12-02 錨點回填才看到：11-10 起佔位字已填 10 月）。只認絕對期別（月份、第幾季、Q、上下半年、前幾季）
#: 在同一個子句裡接到佔位字；相對說法（本季、這一季）跟著最新一期走，不收。2026-12-02 回放現行 115 份 v2 敘事＋故事：命中 5 處
#: （4979.TWO×2、420770.KQ×2、4182.T「2026 年 3 月止的半年」），逐句看過都是寫死的期別；ENS「本季」2 處不收。只在寫入端擋。
LATEST_PERIOD_CLAIM = re.compile(r"(?:\d{1,2}\s*月|第\s*[一二三四1-4]\s*季|Q\s*[1-4]|[上下]半年|前[一二三]季)[^。；，{}]{0,8}?"
                                 r"\{in_numbers_(?:mix_)?latest\}")


def latest_period_claims(text: str) -> list[str]:
    """期別寫死在 {in_numbers_latest}／{in_numbers_mix_latest} 前面的那幾段字（寫入端拒收；舊紀錄照讀）。"""
    return [m.group(0) for m in LATEST_PERIOD_CLAIM.finditer(text or "")]


#: 寫死的燈色（2026-10-31 使用者「都做」；failure log #120；ROADMAP「首屏敘事不寫死燈色與價格報酬」）：會死嗎的四盞燈由
#: authority 每天重算、首屏另有一行；敘事寫「現金跑道紅燈」，燈一變就錯——4971.TWO、AAON 寫的紅燈在 10-29 燈的規則改版後
#: 變成黃燈，首屏照印。只在寫入端擋（`alpha/providers/briefs.py` ⑩、故事 `story_problems`），不在 parse（舊紀錄照讀）。
#: 只認「燈的名字＋顏色」的寫法：單獨的「綠燈」不擋——「主管機關開綠燈」是核准的意思，不是這四盞燈（L16：不用會誤報的比對）。
#: 10-31 回放（`current_v2_briefs`，與個股頁同一個選法）：現行 88 份 v2 敘事命中 8 處（5 份）、故事 1 處，逐句看過都是講這四盞燈。
#: 倒裝語序（「負債燈是紅的」「四盞燈都是灰」）同一件事（2026-11-07，failure log #137：HIMX、XFAB.PA 寫「負債燈是紅的」
#: 過了寫入端，燈已轉黃、首屏照印紅；L16 同義詞也拒收）。
#: 燈名緊接顏色（「負債燈紅」「負債紅、現金跑道黃」「繼續經營燈灰」）同一件事（2026-11-10，failure log #120 第 5 次：
#: 3234.TWO、MXL 當天寫的版本與 5801.T、XFAB.PA 過了寫入端）；顏色後接色／線／利／金／字／海是別的詞（灰色地帶、紅線）。
#: 量詞「盞」後接顏色（「兩盞是紅的」「另兩盞是灰」，KSHINTL.NS 10-17、3234.TWO 11-10）同一件事。
LAMP_COLOUR_CLAIM = re.compile(r"(?:現金跑道|跑道|負債|稀釋|繼續經營|going concern|會死嗎|歸零|盞)[^。；，]{0,8}?"
                               r"(?:[紅黃灰]燈|(?<!開)綠燈|燈[^。；，]{0,3}?(?:是|為|亮|轉|變)[^。；，]{0,2}?[紅黃綠灰])"
                               r"|(?:現金跑道|跑道|負債|稀釋|繼續經營|going concern)燈?[紅黃綠灰](?![色線利金字海])"
                               r"|盞[^。；，]{0,3}?(?:是|為|亮|轉|變)[^。；，]{0,2}?[紅黃綠灰]")
#: 寫了收盤價（同一個 ROADMAP 項）：9-30 使用者定案首屏不放價格報酬（相對組漲幅只在稽核區，首屏要談就用文字描述）；
#: 10-28 新鏈 9 份敘事的已定價那一格照樣寫「調整後收盤由 … 元漲到 … 元」。**只印不擋**（使用者 10-31 照推薦：先看它印出什麼）。
PRICE_QUOTE_CLAIM = re.compile(r"收盤[^。；]{0,30}?\d+(?:\.\d+)?\s*(?:美元|元|加元|盧比|港元|日圓|歐元|英鎊|克朗)")


#: 股價走勢沒寫截至（2026-11-19 使用者「改錯 然後我點頭」；ROADMAP 旁支「故事已定價段的股價脈絡帶截至日」）：故事不准寫日期，
#: 已定價段寫「之後回落約一成五」就沒有截至——EFXT 10-29 寫的那句 11-09 換版照抄，當時已回落約三成；同日掃現行 117 份故事，
#: 21 份已定價段、1 份事件格（ATS.VI「股價跌掉約一半」）的走勢句沒有截至（其中 5 份同句已寫「10 月底比高點低約 55%」這種
#: 月份，算有）。股價會繼續動、這句不會，所以同一句要帶月份粒度的截至：「N 月初／中／底／上旬／中旬／下旬」（「脈絡（11 月中）：」
#: 「10 月底比高點低約 55%」）或「截至 N 月」。起點與回到的月份不算（「從 2026 年 1 月底」「跌回 1 月初的水準」——講的是走勢從哪
#: 開始、回到哪，不是這句看到哪一天）。觸發只看「股價」那一個子句（不跨逗號）：「股價跟著營收走，布價停漲」講的是布價。
#: 只在故事寫入端擋（`story_problems`）；敘事那一格本來就准寫日期（2026-11-19 現行 115 份敘事的已定價格走勢句 20 句，
#: 5 句同句沒日期、多半鄰句有，不在本項）。
PRICE_MOVE_CLAIM = re.compile(r"股價[^。；，,]{0,40}?(?:漲|跌|回落|回升|反彈|回檔|高點|低點|新高|新低|見高|見低|翻倍|腰斬|往下|往上)")
PRICE_AS_OF_MONTH = re.compile(r"(?<!\d)\d{1,2}\s*月\s*(?:初|中|底|上旬|中旬|下旬)|截至\s*(?:\d{4}\s*年\s*)?\d{1,2}\s*月")
_PRICE_FROM_MONTH = re.compile(r"(?:從|自|由|回)\s*(?:\d{4}\s*年\s*)?$")


def _has_price_as_of(sentence: str) -> bool:
    return any(not _PRICE_FROM_MONTH.search(sentence[:m.start()]) for m in PRICE_AS_OF_MONTH.finditer(sentence))


def undated_price_move_claims(text: str) -> list[str]:
    """講股價走勢、同一句卻沒寫截至的句子（故事寫入端拒收用）。"""
    return [s.strip() for s in _SENTENCE_SPLIT.split(text or "")
            if PRICE_MOVE_CLAIM.search(s) and not _has_price_as_of(s)]


def lamp_colour_claims(text: str) -> list[str]:
    """寫死燈色的句子（寫入端拒收用）。"""
    return [s.strip() for s in _SENTENCE_SPLIT.split(text or "") if LAMP_COLOUR_CLAIM.search(s)]


def price_quote_claims(text: str) -> list[str]:
    """寫了收盤價的句子（寫入端只印）。"""
    return [s.strip() for s in _SENTENCE_SPLIT.split(text or "") if PRICE_QUOTE_CLAIM.search(s)]


#: 「錯的訊號」逐條對反證（2026-11-10，failure log #140；使用者「#140 … 照推薦做」）：AXTI 11-07 版「必須為真」格寫了
#: 「通美融資沒能交割」，disproof[] 卻沒有這一條——12-20 的交割期限沒有任何 watch。寫法沿用研究 session 已在用的「（第 N 條）」
#: （現行 93 份裡 41 份至少這樣標過一條；N＝disproof[] 的順序、從 1 起算，讀圖的反證先以 link_source_ref 連進 disproof[]）；
#: 「讀圖第 N 條」指的是讀圖自己的反證（那一條本來就有 watch），算有標、不核編號。
#: 段落從「錯的訊號…：」起到括號外的第一個「。」，括號外的「；」切條。
WRONG_SIGNAL_MARK = re.compile(r"錯的訊號[^。：:]{0,12}[：:]")
_DISPROOF_REF = re.compile(r"(?<!讀圖)(?<!讀圖\s)第\s*(\d+(?:\s*[、,，及和與]\s*第?\s*\d+)*)\s*條")
_READING_REF = re.compile(r"讀圖\s*第\s*\d+\s*條")
#: 寫了為什麼不補（2026-11-11）：寫入端提示叫人「對不到的…或寫為什麼不補」，偵測器卻只認編號——5801.T「——不另登反證，會死嗎的
#: 負債燈每天重算」、MTARTECH.NS「（不設反證：其他流動負債沒拆出預收款…）」照樣亮。「不（另）設／登反證」後面接「：」或「，」
#: 再接理由才算寫了；只寫「不設反證」沒有理由照樣印。
_NO_DISPROOF_REASON = re.compile(r"不(?:另|再)?(?:設|登)反證\s*[：:，,]\s*\S{2,}")


def explains_no_disproof(item: str) -> bool:
    """一條錯的訊號自己寫了為什麼不設反證（「不設反證：<理由>」「不另登反證，<理由>」）。"""
    return bool(_NO_DISPROOF_REASON.search(item or ""))


def _split_outside_brackets(text: str, *, stop: str, sep: str) -> list[str]:
    """括號（全形與半形）外遇到 `stop` 就停、遇到 `sep` 就切。"""
    items, buf, depth = [], [], 0
    for ch in text:
        if ch in "（(":
            depth += 1
        elif ch in "）)" and depth:
            depth -= 1
        if depth == 0 and ch == stop:
            break
        if depth == 0 and ch == sep:
            items.append("".join(buf))
            buf = []
            continue
        buf.append(ch)
    items.append("".join(buf))
    return [item.strip() for item in items if item.strip()]


def wrong_signal_items(text: str) -> list[tuple[str, tuple[int, ...], bool]]:
    """「錯的訊號…：」之後逐條：(條目, 標的 disproof[] 編號, 有沒有標讀圖第 N 條)。沒有這個段落＝空清單（不核）。"""
    out: list[tuple[str, tuple[int, ...], bool]] = []
    for mark in WRONG_SIGNAL_MARK.finditer(text or ""):
        for item in _split_outside_brackets(text[mark.end():], stop="。", sep="；"):
            refs = tuple(int(n) for m in _DISPROOF_REF.finditer(item) for n in re.findall(r"\d+", m.group(1)))
            out.append((item, refs, bool(_READING_REF.search(item))))
    return out


@dataclass(frozen=True, slots=True)
class InvestorBrief:
    """一份短評（append-only；改一句＝append 一筆新的 supersede 舊的）。"""

    brief_id: str
    company_id: str
    ticker: str
    slots: tuple[BriefSlot, ...]
    created_at: datetime
    author: str = "session"
    supersedes_id: str | None = None
    retracted: bool = False
    context_digest: str | None = None
    record_version: str = RECORD_VERSION
    note: str = ""
    #: v2 結構化欄位（Phase 3 Step 3.4）。v1 紀錄一律是空的——**不為 v1 補寫任何一欄**（它們 id 裡沒有這些）。
    rides: tuple[Ride, ...] = ()
    disproof: tuple[NarrativeDisproof, ...] = ()
    answers: Answers | None = None
    candidate_state: CandidateState | None = None
    history_not_comparable: HistoryNotComparable | None = None
    acknowledged_touched: tuple[Acknowledgement, ...] = ()
    #: 加碼條件（Phase 7 Step 7.0d）：v2 的**選填**欄，沒寫就是空——它只在非空時進 id 欄位集合，既有紀錄的 id 一位都不變。
    confirm: tuple[NarrativeConfirm, ...] = ()
    #: 寫入當下的已定價①（只有 `write_brief` 寫；不進 id）。7.0 之前的紀錄都沒有——缺席照讀，不得要求存在（INV-3）。
    priced_at_write: PricedSnapshot | None = None
    #: 只改字面值的換版（2026-10-31 使用者「修吧」；failure log #121）：這一版重述哪一版的判斷——判斷日與正文版沿用那一版
    #: （`alpha.candidates`），不因改字歸零。v2 的**選填**欄，只在有值時進 id；能不能宣告由寫入端核對（同一條鏈上的祖先、
    #: 候選狀態與 answers 與它相同）。
    restates: str | None = None
    #: 深挖清單＝加碼條件查到哪裡（2026-11-03 盲點修法第 18＋16 條；`alpha.narrative.depth_check`）：((鍵, 寫法), …) 照清單順序。
    #: v2 的**選填**欄，只在有寫時進 id——之前的紀錄（10-31 起 CLI 只印不存）一位都不變。
    depth_check: tuple[tuple[str, str], ...] = ()

    def __post_init__(self) -> None:
        if self.record_version not in RECORD_VERSIONS:
            raise ContractViolation(f"record_version 未登記：{self.record_version!r}；已知 {RECORD_VERSIONS}")
        _nonempty(self.brief_id, "InvestorBrief.brief_id")
        if not self.brief_id.startswith("ib_"):
            raise ContractViolation("brief_id 必須以 ib_ 開頭（由 new_brief_id 產生）")
        _nonempty(self.company_id, "InvestorBrief.company_id")
        _nonempty(self.ticker, "InvestorBrief.ticker")
        if not isinstance(self.created_at, datetime) or self.created_at.tzinfo is None:
            raise ContractViolation("created_at 必須是帶時區的 datetime")
        keys = [s.key for s in self.slots]
        if len(set(keys)) != len(keys):
            raise ContractViolation(f"brief 有重複的 slot：{keys}")
        if not self.retracted:
            missing = [k for k in slot_keys(self.record_version) if k not in keys and k not in OPTIONAL_SLOT_KEYS_V2]
            if missing:
                raise ContractViolation(f"brief 七格缺一不可；缺 {missing}——少一格就不是前因後果，是片段")
        if self.record_version == RECORD_VERSION_V2:
            self._check_v2_static()
        elif (self.rides or self.disproof or self.answers or self.candidate_state or self.history_not_comparable
              or self.acknowledged_touched or self.confirm or self.priced_at_write or self.restates or self.depth_check):
            raise ContractViolation("v1 紀錄不得帶 v2 的結構化欄位——v1 照讀、不補寫")
        if self.restates is not None and (not self.restates.startswith("ib_") or self.restates == self.brief_id):
            raise ContractViolation(f"restates 必須是另一版敘事的 brief_id（收到 {self.restates!r}）")

    def _check_v2_static(self) -> None:
        """v2 的**內容**規則（寫在紀錄上的東西本身就違規）。寫入當下才成立的檢查（讀圖現行、watch active、
        稽核行有值）只放寫入端（`alpha/providers/briefs.py`）——放在這裡，舊紀錄日後會變成解析失敗、從候選板安靜消失。"""
        if self.answers is None:
            raise ContractViolation("v2 必須帶 answers（已定價嗎／出現在數字裡了嗎；可以是 unmeasurable，不能不答）")
        if self.candidate_state is None:
            raise ContractViolation("v2 必須帶 candidate_state（可開／缺 X／不要）")
        problems = depth_check_problems(dict(self.depth_check) if self.depth_check else None,
                                        confirm_count=len(self.confirm))
        if problems:
            raise ContractViolation("；".join(problems))
        slots = {s.key: s for s in self.slots}
        # 2026-12-06 Phase 9A Step 9A.1：不再強制 priced_in 必含 {own_history_pctile}（舊三年 P/S 百分位對海外檔常缺且失真）；
        # PLACEHOLDERS_V2 保留該鍵以維持既有 append-only 紀錄 100% 可解析（L10）。2026-12-09 起新寫的拒收（`RETIRED_RULE_MARKS`，
        # 在寫入端擋、不在這裡——這裡是 parse 路徑，舊紀錄要讀得回來）。
        position = slots.get("position")
        if self.answers.in_numbers in ("yes", "no") and position is not None \
                and "{in_numbers_latest}" not in position.text and "{in_numbers_mix_latest}" not in position.text:
            raise ContractViolation("answers.in_numbers 答了 yes／no，position 那一格就必須含 {in_numbers_latest} 或 "
                                    "{in_numbers_mix_latest}（型別層強制引用）")
        wmbt = slots.get("what_must_be_true")
        if wmbt is not None:
            bad = sorted(t for t in wmbt.placeholders if t[1:-1] in WHAT_MUST_BE_TRUE_FORBIDDEN)
            if bad:
                raise ContractViolation(f"what_must_be_true 不得有價格或報酬：{bad}")
        magnitude = slots.get("magnitude")
        if magnitude is not None:
            bad = sorted(t for t in magnitude.placeholders if t[1:-1] in MAGNITUDE_FORBIDDEN)
            if bad:
                raise ContractViolation(f"magnitude（量級）不得有現價——兩因子並排、不換算價格：{bad}")
        if self.candidate_state.state == "open" and not self.rides:
            raise ContractViolation("candidate_state=open 至少要押一格讀圖（rides[] 不得為空）")
        # 「不要」的依據指到敘事的那一句要真的在這一版的那一格裡（修訂 A10；L18：標籤要指得回原文）——紀錄本身的內容，
        # 舊紀錄沒有 basis，不會因為這一條讀不回來
        for field, entries in (("basis", self.candidate_state.basis), ("track_basis", self.candidate_state.track_basis)):
            for b in entries:                    # 軌別的依據同一條（修訂 A11）
                if b.slot is None:
                    continue
                slot = slots.get(b.slot)
                if slot is None or _squash_ws(b.quote) not in _squash_ws(slot.text):
                    raise ContractViolation(f"candidate_state.{field}：「{_squash_ws(b.quote)[:40]}」不在這一版的 {b.slot} 那一格裡"
                                            "（要逐字——依據指得回敘事的那一句）")
        seen: set[str] = set()
        for a in self.acknowledged_touched:
            if a.watch_id in seen:
                raise ContractViolation(f"acknowledged_touched 重複處置 {a.watch_id}")
            seen.add(a.watch_id)

    @property
    def created_on(self) -> date:
        return self.created_at.date()

    @property
    def depth_check_map(self) -> dict[str, str]:
        """深挖清單 `{鍵: 寫法}`；沒寫是空 dict（⑤「加碼條件還沒查」把它算成十項都還沒查）。"""
        return dict(self.depth_check)

    def slot(self, key: str) -> BriefSlot | None:
        return next((s for s in self.slots if s.key == key), None)

    @property
    def evidence_refs(self) -> tuple[str, ...]:
        seen: dict[str, None] = {}
        for s in self.slots:
            for r in s.evidence_refs:
                seen.setdefault(r, None)
        return tuple(seen)


_ID_FIELDS = ("company_id", "ticker", "slots", "created_at", "author", "supersedes_id", "retracted",
              "context_digest", "note")
#: v2 的 id 欄位集合：v1 的全部＋版本＋六個結構化欄位（比照讀圖 `_ID_FIELDS_V2`）。**v1 的集合一個字都不動**——
#: 動了，7 行既有紀錄的 id 全變（plan §13）。
_ID_FIELDS_V2 = (*_ID_FIELDS, "record_version", "rides", "disproof", "answers", "candidate_state",
                 "history_not_comparable", "acknowledged_touched")


#: 只在**非空**時才進 v2 id 欄位集合的選填欄（Phase 7 Step 7.0d）。⚠ 直接加進 `_ID_FIELDS_V2` 會讓既有每一行的 id
#: 都變——`payload.get(k)` 對缺席的鍵取 None，None 也會被寫進 canonical JSON（plan §13 已知陷阱）。
_ID_FIELDS_V2_OPTIONAL = ("confirm", "restates", "depth_check")


def new_brief_id(payload: Mapping[str, Any]) -> str:
    fields = _ID_FIELDS_V2 if payload.get("record_version") == RECORD_VERSION_V2 else _ID_FIELDS
    if payload.get("record_version") == RECORD_VERSION_V2:
        fields = (*fields, *(k for k in _ID_FIELDS_V2_OPTIONAL if payload.get(k)))
    body = {k: payload.get(k) for k in fields}
    canonical = json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
    return "ib_" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


def brief_record(
    *,
    company_id: str,
    ticker: str,
    slots: Mapping[str, Mapping[str, Any]] | Sequence[Mapping[str, Any]],
    created_at: datetime | None = None,
    author: str = "session",
    supersedes_id: str | None = None,
    retracted: bool = False,
    context_digest: str | None = None,
    note: str = "",
    record_version: str = RECORD_VERSION_V1,
    rides: Sequence[Mapping[str, Any]] = (),
    disproof: Sequence[Mapping[str, Any]] = (),
    answers: Mapping[str, Any] | None = None,
    candidate_state: Mapping[str, Any] | None = None,
    history_not_comparable: Mapping[str, Any] | None = None,
    acknowledged_touched: Sequence[Mapping[str, Any]] = (),
    confirm: Sequence[Mapping[str, Any]] = (),
    restates: str | None = None,
    depth_check: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """建一筆可寫進 ledger 的紀錄（先經 `InvestorBrief` 驗證，驗不過就不產生）。

    `record_version` 預設 v1 只是為了既有呼叫端與夾具；**新寫的正式入口（`alpha brief --add`）一律 v2**。

    `slots` 可以是 `{key: {"text": …, "evidence_refs": […]}}` 或同形的 list（帶 `key`）。
    `restates`：只改字面值的換版宣告重述哪一版（v2 選填；沒寫不進 payload，failure log #121）。
    `depth_check`：深挖清單（v2 選填；沒寫或空的不進 payload，2026-11-03 盲點修法第 18＋16 條）。
    """
    stamp = created_at or datetime.now(timezone.utc)
    if stamp.tzinfo is None:
        raise ContractViolation("created_at 必須帶時區")
    stamp = stamp.astimezone(timezone.utc)
    if isinstance(slots, Mapping):
        items = [{"key": k, **dict(v)} for k, v in slots.items()]
    else:
        items = [dict(v) for v in slots]
    keys = slot_keys(record_version)
    ordered = sorted(items, key=lambda s: keys.index(s["key"]) if s.get("key") in keys else 99)
    payload: dict[str, Any] = {
        "record_version": record_version,
        "company_id": str(company_id),
        "ticker": str(ticker).upper(),
        "slots": [{"key": str(s.get("key")), "text": str(s.get("text") or ""),
                   "evidence_refs": [str(r) for r in (s.get("evidence_refs") or [])]} for s in ordered],
        "created_at": stamp.isoformat(),
        "author": author,
        "supersedes_id": supersedes_id,
        "retracted": bool(retracted),
        "context_digest": context_digest,
        "note": note,
    }
    if record_version == RECORD_VERSION_V2:
        payload.update(_v2_payload(rides=rides, disproof=disproof, answers=answers, candidate_state=candidate_state,
                                   history_not_comparable=history_not_comparable,
                                   acknowledged_touched=acknowledged_touched, confirm=confirm,
                                   depth_check=depth_check))
        if restates:
            payload["restates"] = str(restates)
    elif restates or depth_check:
        raise ContractViolation("v1 紀錄不得帶 restates／depth_check——v1 照讀、不補寫")
    payload["brief_id"] = new_brief_id(payload)
    parse_brief_record(payload)          # 驗證；不合法就在這裡炸，不會寫進 ledger
    return payload


def parse_brief_record(raw: Mapping[str, Any]) -> InvestorBrief:
    try:
        created = datetime.fromisoformat(str(raw["created_at"]).replace("Z", "+00:00"))
    except (KeyError, TypeError, ValueError) as exc:
        raise ContractViolation(f"brief 紀錄欄位不合法：{exc}") from None
    slots_raw = raw.get("slots") or []
    if not isinstance(slots_raw, (list, tuple)):
        raise ContractViolation("slots 必須是 list")
    version = str(raw.get("record_version") or RECORD_VERSION)
    slots = tuple(BriefSlot(key=str(s.get("key") or ""), text=str(s.get("text") or ""),
                            evidence_refs=tuple(str(r) for r in (s.get("evidence_refs") or [])),
                            record_version=version)
                  for s in slots_raw)
    structured = _parse_v2_fields(raw) if version == RECORD_VERSION_V2 else {}
    return InvestorBrief(
        brief_id=str(raw.get("brief_id") or ""), company_id=str(raw.get("company_id") or ""),
        ticker=str(raw.get("ticker") or ""), slots=slots, created_at=created,
        author=str(raw.get("author") or "session"),
        supersedes_id=(str(raw["supersedes_id"]) if raw.get("supersedes_id") else None),
        retracted=bool(raw.get("retracted")), context_digest=(str(raw["context_digest"]) if raw.get("context_digest") else None),
        record_version=version, note=str(raw.get("note") or ""), **structured,
        restates=(str(raw["restates"]) if raw.get("restates") else None),
    )


def _v2_payload(*, rides, disproof, answers, candidate_state, history_not_comparable,
                acknowledged_touched, confirm=(), depth_check=None) -> dict[str, Any]:
    """v2 結構化欄位 → 正規化的 payload（先建型別物件驗證、再轉回 dict——id 由正規化後的 dict 算，決定論）。
    `confirm`／`depth_check` 只在非空時才出現在 payload（也才進 id）——沒寫的紀錄與加這兩欄之前逐位相同。"""
    parsed = _parse_v2_fields({"rides": list(rides), "disproof": list(disproof), "answers": answers,
                               "candidate_state": candidate_state, "history_not_comparable": history_not_comparable,
                               "acknowledged_touched": list(acknowledged_touched), "confirm": list(confirm),
                               "depth_check": depth_check or None})
    out = {
        "rides": [r.as_dict() for r in parsed["rides"]],
        "disproof": [d.as_dict() for d in parsed["disproof"]],
        "answers": parsed["answers"].as_dict() if parsed["answers"] else None,
        "candidate_state": parsed["candidate_state"].as_dict() if parsed["candidate_state"] else None,
        "history_not_comparable": (parsed["history_not_comparable"].as_dict()
                                   if parsed["history_not_comparable"] else None),
        "acknowledged_touched": [a.as_dict() for a in parsed["acknowledged_touched"]],
    }
    if parsed["confirm"]:
        out["confirm"] = [c.as_dict() for c in parsed["confirm"]]
    if parsed["depth_check"]:
        out["depth_check"] = dict(parsed["depth_check"])
    return out


def _parse_v2_fields(raw: Mapping[str, Any]) -> dict[str, Any]:
    def seq(key: str) -> list[Mapping[str, Any]]:
        value = raw.get(key) or []
        if not isinstance(value, (list, tuple)) or any(not isinstance(v, Mapping) for v in value):
            raise ContractViolation(f"{key} 必須是物件的 list")
        return list(value)

    rides = tuple(Ride(node=str(r.get("node") or ""), unit=str(r.get("unit") or ""),
                       reading_id=str(r.get("reading_id") or "")) for r in seq("rides"))
    disproof = tuple(NarrativeDisproof(
        condition=str(d.get("condition") or ""), check_frequency=str(d.get("check_frequency") or ""),
        action_48h=str(d.get("action_48h") or ""),
        entities=tuple(sorted({str(e).strip() for e in (d.get("entities") or ()) if str(e).strip()})),
        expires=_iso_day(d.get("expires"), "disproof[].expires"), source=str(d.get("source") or ""),
        link_source_ref=(str(d["link_source_ref"]) if d.get("link_source_ref") else None),
        # 逾期型（第 10 條②）：沒寫＝false；寫了就照原值交給契約驗（字串 "true"、1、null 都拒收，不猜）
        deadline=d["deadline"] if "deadline" in d else False) for d in seq("disproof"))
    ans = raw.get("answers")
    answers = (Answers(priced_in=str(ans.get("priced_in") or ""), in_numbers=str(ans.get("in_numbers") or ""))
               if isinstance(ans, Mapping) else None)
    cs = raw.get("candidate_state")
    candidate = (CandidateState(state=str(cs.get("state") or ""), watch_id=(str(cs["watch_id"]) if cs.get("watch_id") else None),
                                reason=(str(cs["reason"]) if cs.get("reason") else None),
                                missing_kind=(str(cs["missing_kind"]) if cs.get("missing_kind") else None),
                                reopen=_reopen(cs.get("reopen")), basis=_pass_basis(cs.get("basis")),
                                track=(str(cs["track"]) if cs.get("track") else None),
                                track_basis=_pass_basis(cs.get("track_basis"), field="track_basis"))
                 if isinstance(cs, Mapping) else None)
    hnc = raw.get("history_not_comparable")
    history = (HistoryNotComparable(since=_iso_day(hnc.get("since"), "history_not_comparable.since"),
                                    reason=str(hnc.get("reason") or ""), source=str(hnc.get("source") or ""))
               if isinstance(hnc, Mapping) else None)
    acks = tuple(Acknowledgement(watch_id=str(a.get("watch_id") or ""), disposition=str(a.get("disposition") or ""),
                                 note=str(a.get("note") or "")) for a in seq("acknowledged_touched"))
    confirm = tuple(NarrativeConfirm(
        condition=str(c.get("condition") or ""), check_frequency=str(c.get("check_frequency") or ""),
        action_48h=str(c.get("action_48h") or ""),
        entities=tuple(sorted({str(e).strip() for e in (c.get("entities") or ()) if str(e).strip()})),
        expires=_iso_day(c.get("expires"), "confirm[].expires"), source=str(c.get("source") or ""))
        for c in seq("confirm"))
    dc = raw.get("depth_check")
    if dc is not None and not isinstance(dc, Mapping):
        raise ContractViolation("depth_check 必須是 {鍵: 寫法} 的物件（鍵見 alpha.narrative.depth_check）")
    # 照清單順序（不認得的鍵排最後——它會被 `_check_v2_static` 擋下，這裡不吞）；值原樣交給形狀檢查（非字串也照留，才擋得到）
    depth = tuple(sorted(((str(k), v) for k, v in (dc or {}).items()),
                         key=lambda kv: DEPTH_CHECK_KEYS.index(kv[0]) if kv[0] in DEPTH_CHECK_KEYS else 99))
    paw = raw.get("priced_at_write")
    if paw is not None and not isinstance(paw, Mapping):
        raise ContractViolation("priced_at_write 必須是物件")
    priced = (PricedSnapshot(recorded_on=_iso_day(paw.get("recorded_on"), "priced_at_write.recorded_on"),
                             value=(float(paw["value"]) if paw.get("value") is not None else None),
                             absence_kind=(str(paw["absence_kind"]) if paw.get("absence_kind") else None),
                             reason=(str(paw["reason"]) if paw.get("reason") else None),
                             basis=(str(paw["basis"]) if paw.get("basis") else None),
                             as_of=(str(paw["as_of"]) if paw.get("as_of") else None),
                             multiple=(float(paw["multiple"]) if paw.get("multiple") is not None else None))
              if paw else None)
    return {"rides": rides, "disproof": disproof, "answers": answers, "candidate_state": candidate,
            "history_not_comparable": history, "acknowledged_touched": acks, "confirm": confirm,
            "priced_at_write": priced, "depth_check": depth}


def _reopen(raw: Any) -> Reopen | None:
    """`candidate_state.reopen` 的解析：沒寫＝None；寫了就必須是物件（數字照收 int／float，其餘交給 `Reopen` 擋）。"""
    if raw is None:
        return None
    if not isinstance(raw, Mapping):
        raise ContractViolation("candidate_state.reopen 必須是物件 {text, price_at_or_below, own_pctile_at_or_below}")
    extra = set(raw) - {"text", "price_at_or_below", "own_pctile_at_or_below"}
    if extra:
        raise ContractViolation(f"candidate_state.reopen 不認得的鍵：{sorted(extra)}")
    return Reopen(text=str(raw.get("text") or ""), price_at_or_below=raw.get("price_at_or_below"),
                  own_pctile_at_or_below=raw.get("own_pctile_at_or_below"))


def _pass_basis(raw: Any, *, field: str = "basis") -> tuple[PassBasis, ...]:
    """`candidate_state.basis`／`track_basis` 的解析（修訂 A10／A11）：沒寫＝空；寫了就必須是物件的 list，每個物件只認
    slot／quote／card 三個鍵。"""
    if raw is None:
        return ()
    if not isinstance(raw, (list, tuple)) or any(not isinstance(b, Mapping) for b in raw):
        raise ContractViolation(f"candidate_state.{field} 必須是物件的 list：[{{slot, quote}}｜{{card}}]")
    out = []
    for b in raw:
        extra = set(b) - {"slot", "quote", "card"}
        if extra:
            raise ContractViolation(f"candidate_state.{field} 不認得的鍵：{sorted(extra)}")
        out.append(PassBasis(slot=(str(b["slot"]) if b.get("slot") else None),
                             quote=(str(b["quote"]) if b.get("quote") is not None else None),
                             card=(str(b["card"]) if b.get("card") else None)))
    return tuple(out)


def select_brief(records: Sequence[InvestorBrief], *, as_of: date | None, today: date) -> InvestorBrief | None:
    """as-of 視角下生效的那一份：`created_at <= T`、最新者勝出、最新若是撤回就沒有。"""
    cutoff = as_of or today
    visible = sorted((r for r in records if r.created_on <= cutoff), key=lambda r: (r.created_at, r.brief_id))
    if not visible:
        return None
    latest = visible[-1]
    return None if latest.retracted else latest


__all__ = [
    "RAW_EXCERPT_PREFIX",
    "ACK_DISPOSITIONS", "ANSWER_KEYS", "ANSWER_VALUES", "Acknowledgement", "Answers", "BRIEF_FRAME_V2",
    "BRIEF_SLOTS_V2", "PASS_BASIS_CARD_CELLS", "PASS_BASIS_MIN_QUOTE", "PassBasis", "TRACKS", "TRACK_REQUIRED_STATES",
    "B_TRACK_CUSHION_CELLS", "brief_rule_gaps", "CANDIDATE_STATES", "CANDIDATE_STATES_DECLARABLE", "CANDIDATE_STATES_RETIRED", "CandidateState",
    "HistoryNotComparable",
    "REOPEN_NOT_APPLICABLE_PREFIX", "Reopen",
    "NarrativeConfirm", "NarrativeDisproof", "PLACEHOLDERS_V2", "PRICED_DATE_MARK", "PRICED_POSITION_WORDS",
    "PricedSnapshot", "RECORD_VERSION_V1", "RECORD_VERSION_V2", "RECORD_VERSIONS", "undated_position_claims",
    "RETIRED_RULE_MARKS", "brief_retired_marks", "retired_marks_in",
    "LATEST_PERIOD_CLAIM", "latest_period_claims",
    "LAMP_COLOUR_CLAIM", "PRICE_QUOTE_CLAIM", "lamp_colour_claims", "price_quote_claims",
    "PRICE_AS_OF_MONTH", "PRICE_MOVE_CLAIM", "undated_price_move_claims",
    "WRONG_SIGNAL_MARK", "explains_no_disproof", "wrong_signal_items",
    "RIDE_UNITS",
    "Ride", "SLOT_KEYS_V2", "SLOT_LABELS_V2", "WHAT_MUST_BE_TRUE_FORBIDDEN", "MAGNITUDE_FORBIDDEN", "OPTIONAL_SLOT_KEYS_V2",
    "placeholder_vocab", "slot_keys",
    "slot_labels",
    "BRIEF_FRAME", "BRIEF_SLOTS", "FORBIDDEN_TERMS", "PARAM_PLACEHOLDER", "PLACEHOLDERS", "RECORD_VERSION",
    "SLOT_KEYS", "SLOT_LABELS", "BriefSlot", "InvestorBrief", "brief_record", "new_brief_id",
    "parse_brief_record", "placeholders_in", "select_brief", "validate_slot_text",
]
