# 10B　回查承諾有沒有真的接手

2026/12/25 下午，台北時間。以當時本機的線索、歷史回閱、等待、讀圖及敘事對照。只重播，不改正式資料。以下描述當日核到的紀錄，無法從現況還原每一刻的派題結果。

**最有用的驗收是原問題到期時還找不找得到。** 補登當下有編號，下一輪清理可能已經收掉它。原號即使仍有效，也可能已經拿去追不同的事。這兩種情況都會高估自動研究能消化的量。

## 五次補登為何當晚消失

[12/4 舊案](../archive/roadmap-backlog-log.md)的處理紀錄 `lead_1fb997a5` 含 50 則。當時已完成 6 則、誤報或原有等待 9 則、建議及其他 16 則、其餘 19 則合為五個等待。今天以 `PROMISE_RE` 對照，50 則全命中。包括已寫進 SIVE 敘事 `ib_2993436060ee8c25` 替代方案的 AOI 和 Semtech。逐字掃描不足以決定重開。

五筆均在 20:20 登記，21:53 因 `lead_closed` 關閉，相隔約 92.4 分。它們只指回已停放、無再觸發條件的線索。在記憶體副本把五筆恢復有效，另放四個有效對照，排空決策輸入以隔離原線索終局清理。執行 `engine_b.todo._close_orphaned_waits`，五筆全被收掉，四個對照都保留。以當下仍有效的等待再試，同一清理沒有多關一筆。可重現的是這條清理路徑，無從還原當晚完整執行環境。

| 12/4 等待與原定回查日 | 12/25 能核到哪裡 |
|---|---|
| AAOI 外置雷射 E5 時序，4166，3/24 | 原讀圖 `sr_0103be4fc3ede304` 仍為 11/4。2080 等新進度，不能證明原文訂正已做 |
| 東山精密 DSP 買方揭露，4167，3/24 | 原讀圖 `sr_ad028e11a75d4cb9` 仍未找到買方名稱或代號。2338 追 DSP 供應改善，問題不同 |
| 3M／玉晶光連接器，4168，4/23 | 4430 已接同一題，4/13 回查、5/13 到期。避免重複登記 |
| 中國衛星原訊號索引，4169，2/16 | `ib_62af58200b999a23` 未核到補入索引。屬於舊文維護，不必等市場事件 |
| Coherent 訂單原話與預付，4170，2/12 | `ib_8b27c35f49281c0a` 提到同業預付。未核到原公司兩問均有接手 |

日期均指 2027 年。現有日期型等待中，另核到含上述五筆共 16 筆未到原定日期即以同原因關閉。其他紀錄包括無須再查和已讀原件。不能直接還原全部舊等待，也不宜停用正常清理。

## 回閱紀錄能告訴我們多少

歷史名冊 3,546 則，當日已回閱 1,716 則。其中 812 則最後一欄有晚於當天、形如 `YYYY-MM-DD` 的日期。以下只看欄內明列的等待短號與日期，未涵蓋自然語言日期、已到期及其他欄位。每則只計一次。

| 初核 | 則數 | 限制或實例 |
|---|---:|---|
| 編號都有效、日期都能對回 | 782 | 比對的是所列等待的回查日或到期日聯集。即使同日也可能問錯問題 |
| 有有效編號也有舊編號，日期能對回 | 5 | 須看各自接哪一問 |
| 有有效編號，日期未全對回 | 6 | 可能寫的是觀測區間終點，也可能改題 |
| 所列編號都已結束或查無 | 3 | 大量兩則已換追後續，另一則可沿線索找到源杰 4988 |
| 未寫等待編號 | 16 | 美光廣島採購同線索有 5161。另有 11 則可沿線索找到 5020，華碩一則可找到 4842。兩則只有外部時程或收件方式，餘下一則是三星與 SKC |

**30 則差異不能當成漏追數，782 則相符也無法證明已逐題接妥。** 回閱後仍有效而曾變更的有三個等待，涉及八次引用。三家板廠年報 4087 五次，從文件訊號改為定日。牧德 4599 一次，改查月營收與出貨，仍須分辨年度毛利問題。京元電 4659 兩次，待核情況見下。

| 對照 | 怎樣才算接手 |
|---|---|
| 京元電 4659 | 12/24 問設備商、測試站與投產日。12/25 改成 1/15 查增資申報生效與定價。5093 與 5169 涉及設備支出及驗收，不能直接證明原問題仍會被問 |
| 三星電機與 SKC，`lead_3e383a34` | 同一則寫 3/31 查預付鎖量附註及玻璃芯客戶認證。3837 查資金及交期，0320 等具名量產合約，尚未核到可按時接這兩問的等待 |
| 大量 3167 | 原 4221 等下筆設備採購。公告後有新版敘事 `ib_481972e5d643201f`，5158 改追第四批取消、縮減或延後驗收。舊問題已有回答 |
| 美光廣島 | 未在文字列等待編號，但同一線索已有 5161 於 3/31 查設備採購。保留這個正例 |

## 建議與邊界

建議在本輪研究收尾列出接手未核的原問，讓同一輪研究者核對主體、產品、條件、日期和現有接手者。已回答的指出證據，換題的核舊問去向，仍要補查的沿用既有研究流程或有效等待。驗收再跑下一輪清理，看能否在該日真的派回原問。保留正常清理，不依字眼攔寫，不增第二份待辦，不把所有例外推給使用者。是否採用提示或更嚴格的寫入要求待討論。

<details>
<summary>唯讀重驗計數與清理分支</summary>

在專案根目錄用專案環境的 `python -B -X utf8` 執行下段。讀取當下資料，日期與名冊會變動。短號重複時停止。個案語意須另讀原線索、等待的歷次修改及所列讀圖或敘事。

```python
from collections import Counter, defaultdict
from copy import deepcopy
from datetime import datetime
import re
from engine_b import early_research, event_watch, history_review, leads, lead_split, todo

store = leads.load()
rows = store["leads"]
watches = event_watch.load_watches()["watches"]
index = defaultdict(list)
for watch in watches:
    index[watch["watch_id"].split("_")[1]].append(watch)
assert all(len(v) == 1 for v in index.values()), "短編號重複，停止，改核完整編號"
live = {"active", "fired"}
old, = [r["refs"] for k,r in rows.items() if k.startswith("lead_1fb997a5")]
keys = set(re.findall(r"lead_[a-f0-9]{8}", old["gap"]))
sample = [r for k,r in rows.items() if k[:13] in keys]
print("舊清單、原件與命中字眼", len(keys), len(sample),
      sum(bool(lead_split.PROMISE_RE.search(r["refs"]["parked_reason"])) for r in sample))
print("原登記、關閉原因及存續分鐘")
for n in range(4166, 4171):
    z, = index[str(n)]
    closed = z["closed"]
    elapsed = datetime.fromisoformat(closed["at"]) - datetime.fromisoformat(z["created_at"])
    print(n, closed.get("kind"), round(elapsed.total_seconds()/60, 1))

def replay(source, reopen=False):
    data = {"watches": deepcopy(source)}
    if reopen:
        for z in data["watches"]:
            z.pop("closed", None)
            z["status"] = "active"
    return todo._close_orphaned_waits(data, {"items": []}, rows)

print("五筆舊案及四個對照，只重播原線索終局清理",
      replay([index[str(i)][0] for i in (4166,4167,4168,4169,4170,5161,5020,4842,4988)], True))
print("當下有效等待若再整理", len(replay([z for z in watches if z["status"] in live])))
anchor = datetime.now(early_research.TPE).date().isoformat()
print("有未來日期卻已因原案結束而關閉",
      sum(z["kind"]=="date" and (z.get("until") or "")>anchor
          and (z.get("closed") or {}).get("kind")=="lead_closed" for z in watches))
counts, changed = Counter(), Counter()
roster = history_review.manifest()
print("歷史名冊及已回閱", len(roster),
      sum(k in roster and history_review.state(r, roster[k]) == "reviewed" for k,r in rows.items()))
for k, r in rows.items():
    value = (r.get("refs") or {}).get("recall_outcome") or ""
    if not value or k not in roster or history_review.state(r, roster[k]) != "reviewed":
        continue
    tail = value.split("｜")[-1]
    dates = {d for d in re.findall(r"20\d\d-\d\d-\d\d", tail) if d > anchor}
    if not dates:
        continue
    ids = set(re.findall(r"ew_(\d+)", tail))
    valid = [z for i in ids for z in index.get(i, []) if z["status"] in live]
    edges = {d for z in valid for d in (z.get("until"), z.get("expires")) if d}
    if not ids:
        label = "未寫等待編號"
    elif not valid:
        label = "所列編號均不在等待"
    elif not dates <= edges:
        label = "日期未全對回"
    elif len(valid) != len(ids):
        label = "同列有效及非有效編號"
    else:
        label = "編號日期相符"
    counts[label] += 1
    checked = datetime.fromisoformat(r["recall_checks"][-1]["at"])
    for z in valid:
        if any(datetime.fromisoformat(t["at"]) > checked for t in z.get("retargets") or [] if t.get("at")):
            changed[z["watch_id"]] += 1
print("回閱日期初核", anchor, counts, "寫完後改題", changed)
```

</details>
