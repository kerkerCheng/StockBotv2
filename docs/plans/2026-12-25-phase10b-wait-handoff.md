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

## 12/26　APP 說「接著看」的問題，下一輪看得到嗎

**INTAKE**　10B 收件到重問，Z1／R1，唯讀驗收。以 `f6ea792c` 與 12/26 上午的本機紀錄為準。用現有研究與等待重播，未增加等待、研究輪次或名額。

**最容易漏的是同一件事的第二問。** 天承擬收購慧科，APP 和寄出短版都提到要看「交割與重疊客戶」。12/31 的等待 5257 有決議、過戶、付款與併表，未核到客戶重疊。即使準時重問交割，也不能把兩問都算完成。

### 從讀者看到的文字回到原案

台北 05:56:22–07:27:16 的研究有 69 則轉為停放，其中 53 則有直接有效等待，16 則無直接等待且標為無再觸發條件。另從讀者端核，60 則研究明細逐則以網址與研究變化原句對回這批線索，另 9 則不在這組明細。以本機 Edge、390 × 844 視窗讀 `/#/daily`，移除空白與句號後，60 則原文都能在網頁可見文字找到。12 則另見於寄出短版。此處沒有把固定 Codex 對話當成寄出短版，也沒有驗手機原生捲動。

| 研究明細 | 有直接等待 | 需核同案或其他接手者 |
|---|---:|---:|
| 同時見於寄出短版 | 10 | 2 |
| 其餘 APP 明細 | 36 | 12 |

人工核右欄的 14 則，以原問、同案和等待條件比對。下列為當時能核到的範圍，不能直接當成漏追率。

- **7 則有同案接手線索。** 美國 S.6088 三則共同指向 5282，台積電設備指向 5260，Precision Wires 指向 5286，天承全年營收與毛利有 3367、3368。Circe 的延期等待 1715 不能回答實際上電，但同站的 5296 有問上電及機型。
- **5 則只能核到部分或相近的問題。** 除天承併購外，Liberty 各站機型及交期、Oracle 園區驗收、飛凱回購與產品分項、三安產品拆分，都不能只靠供應變化、延期或產品占比門檻認定會完整重問。
- **2 則未找到同題等待。** 尼得科 `2d91f5d8` 的航空機型採購與 `8efbaf8f` 的年末淨資產，不能用同公司的減速機問題 4249、4250 代替。

左欄也要核問題範圍。以 ASTA 為例，5256 有拉美交付和客戶承諾，未核到「合約負債」已由這個等待接手。建議先讓研究者在收尾核對原問與接手範圍，沿用既有名冊。只對「可追且還要追」的問題補查。是否要求擋寫仍待討論。

### 到期會回來，交接內容還須讀完整

53 則裡，44 個等待早已建立，9 個本輪建立。30 個含文件訊號與期限，23 個定日。沒有新文件時，分別在各自期限前一天、當天、晚一天的 06:00 從相同起點重播。提前一天沒有一則醒來，當天或晚一天均有 53 則回到各自原件的 `triaged_go`。三次各用新副本，沒有重複派工的含意。

- 逐題核 `poll.query_hint` 和 `lead.refs.trace_next_trigger`，53 則都相同。到日後 `research_handoff.requeued_files` 和 `cli._previous_conclusion` 能指出回查日期，後者只節錄前 90 字停放理由，53 則均未逐字包含完整等待問句。台積電委外 `febbe58b` 和立敏達 `275ca0e4` 的前段已有多個等待編號。完整問句仍可從 `cli._queue_lead` 的 JSON 取回。文字未完整出現，不足以證明研究者已漏問。
- 12/26 自然輪有 5 則到日重排，其中 2 則各自接到下一份等待。S.6088 的 5130 接到 5282，12/29 回查。5221 接到 5284，12/30 再找工商時報原件。另 3 則是同一法案的 5217、5222、5223，均交還原案，未再分別設日期。當天另有 5 則公開原件重試，海光與 SK hynix 兩則從取不到改為未揭露，三則仍受阻。
- 只用這 69 則模擬 12/27 06:00，1 則原等待到日，剩餘 9 則取件失敗中有 7 則可重試、2 則已試過。兩路不重疊。它們回到例行研究，不占[轉述補查的六格](2026-12-25-phase10f-offline-check.md)。這只驗能否回到佇列。隔天的全部工作量、是否讀完及判斷有沒有改變，都要看自然輪。

### 七日實際重排，從哪裡回來與誰接手

按每次重排去找下一次離開待查的紀錄。12/20–26 共 56 則線索、64 次重排，48 次來自等待、16 次來自公開原件重試。64 次都有不同的後續停放紀錄。47 次落在當天或後續晨間研究的執行時段內，另 17 次在 12/23 晨間執行結束後才停放，其中 7 次從 12/22 留下來。時間對上只能確認處理時段，不單憑此認定是誰完成、更不能把停放算成回答了原問。

**12/26 重排的 10 則有 7 則在 12/25 就重排過。** 三則屬同一法案，有正式進度可核或可交還同案等待。另四則仍取不到原件。工商時報是連兩次定日，另外三則先到日、再由公開原件重試喚回。兩個入口同一天不重複，跨日仍會碰到同一題。

以 `51cb252b` 的短鏈為例，12/24、25 分別由 4981、5156 叫醒，查過文章識別、作者及公開轉引。12/26 改查本機附件與來源索引，仍無標題與主體。原先設在 12/27 的 5240 還在，問首發摘要與後續引文。**「公開原件只重試一次」只限制一個入口。** 下一次先看與上次相比多了哪份材料或新途徑，再決定怎麼查。不能認定連續三次都白做，也不能只靠日期變更斷定有新材料。原期限與自動觸發照舊。

上例對照台北 12/24–26 研究前的本機備份 `20261223T215903Z`、`20261224T215248Z`、`20261225T214227Z`。逐份核 `engine_b_state.zip` 與 `manifest.json` 的 SHA-256，從 `library/leads/pending_leads.json` 取原件失敗原因、上次嘗試與下次條件，再對照 12/26 晨後同列。備份已包含當日研究前的重排，不能用今天的理由倒推過去。

<details>
<summary>唯讀重驗晨後名冊、兩種回查與 APP 文字來源</summary>

以專案 Python 執行 `python -B -m scripts.phase10_daily --date 2026-12-26 --reading` 核短版，另從本機 APP 讀當日明細。下段只驗資料對應和重排，不代替瀏覽器驗收或語意核對。會讀執行當下的線索和等待，後續換版或到期會改變結果。

```python
from collections import Counter
from copy import deepcopy
from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
from unittest.mock import patch
from engine_b import leads, event_watch
from engine_b.discovery import retry_public
from scripts.phase10_daily import reading

root = Path("library/private/heartbeat")
run = json.loads((root / "drain_run_2026-12-26.json").read_text(encoding="utf-8-sig"))
dt = datetime.fromisoformat
p = {k: r for k, r in leads.load()["leads"].items()
     if any(t["to"] == "parked" and dt(run["started_at"]) <= dt(t["at"]) <= dt(run["finished_at"])
            for t in r.get("transitions", []))}
w = [x for x in event_watch.load_watches()["watches"]
     if x["status"] == "active" and x.get("wake_lead") in p]
keys = {x["wake_lead"] for x in w}
assert len(keys) == len(w), "同一線索多份等待，須逐問核對"
print(len(p), len(w), Counter(x["kind"] for x in w))
notes = [a for g in reading(root, "2026-12-26")["research"] for a in g]
print(Counter((k in keys, a["shown"]) for a in notes for k, r in p.items()
              if a["source"] == r.get("url") and a["note"] == r["refs"].get("research_change")))

def replay(rows, watches, day, retry=False):
    a, b = {"leads": deepcopy(rows)}, {"watches": deepcopy(watches)}
    at = datetime(day.year, day.month, day.day, 6, tzinfo=timezone(timedelta(hours=8))).isoformat()
    with patch.object(event_watch, "_today", return_value=day), \
         patch.object(event_watch, "_now", return_value=at), patch.object(leads, "_now", return_value=at):
        event_watch.check_watches(b, leads=a["leads"], today=day)
        due = set(leads.consume_fired_lead_watches(a, b, at=at)["requeued"])
        public = set(retry_public(a, b, today=day)["requeued"]) if retry else set()
        return len(due), len(public), len(due & public)

for delta in (-1, 0, 1):
    print(delta, Counter(replay({x["wake_lead"]: p[x["wake_lead"]]}, [x],
                                date.fromisoformat(x["until"]) + timedelta(days=delta)) for x in w))
print(replay(p, w, date(2026, 12, 27), True))

local = timezone(timedelta(hours=8))
history = []
for key, row in leads.load()["leads"].items():
    for item in row.get("requeued", []):
        t = dt(item["at"]).astimezone(local)
        if not date(2026, 12, 20) <= t.date() <= date(2026, 12, 26):
            continue
        end, outcome = min((dt(r["at"]).astimezone(local), r["to"]) for r in row["transitions"]
                           if dt(r["at"]) > t and r["to"] != "triaged_go")
        receipt = json.loads((root / f"drain_run_{end.date()}.json").read_text(encoding="utf-8-sig"))
        inside = dt(receipt["started_at"]) <= end <= dt(receipt["finished_at"])
        history.append((key, t.day, item["trigger"].split(":")[0], end, outcome, inside))
print(len(history), len({x[0] for x in history}), len({(x[0], x[3]) for x in history}))
print(Counter((x[2], x[4], x[5]) for x in history))
print(Counter(x[2] for x in history if x[1] == 26))
print(len({k for k, d, *_ in history if d == 25} & {k for k, d, *_ in history if d == 26}))
```

</details>

| 欄位 | 結果 |
|---|---|
| Current Phase | 10 |
| Current Step | 10B 停放回查與實際交付 |
| Zoom / Review | Z1／R1 自驗，未獨立覆核 |
| Verdict | GO 限唯讀重播，未結案 |
| Acceptance status | APP 明細與短版已對原問，原件到日行為已重播。相關回歸 `python -B -m pytest -q tests/test_roadmap_refs.py tests/test_agent_workflow.py tests/test_phase_status_hint.py tests/test_phase10_discovery.py tests/test_phase10_feed_handoff.py tests/test_phase10_capacity.py tests/test_phase10_requeued_files.py`，598 項通過 |
| Blocking findings | 仍不能逐問證明同案接手，未驗隔日研究實際回答 |
| Non-blocking debt | 預設節錄未含完整原問，須回 JSON 對照 |
| Suggested next Step | 核隔日原件與原問、未答部分的去向，再決定收尾提示的範圍 |

## 12/26　早期題首查、再次輪到與回查日期

**INTAKE**　10C 自然輪交付與 10F 量能，Z1／R1。12/26 健策的等待 4982 在 3/31 沒有新文件也會叫醒研究，但卡片稱那天為等待到期，實際到期日是 4/30。Dover 的 5273 也有同一差異。只在共用卡片產生處用原本的 [到日喚醒條件](../../engine_b/event_watch.py) 區分回查與到期，不改日期、判讀、派題、任何存量紀錄或已寄出內容。

### 沒有點開薄卡，研究仍會往下走嗎

12/23 11:08 登記的兩個拆解題，12/24 晨報只有問題，12/25 沒有再列為新發現。12/26 研究前的同版題目排在早期清單前兩筆，06:28 各有一次排程時段內的公開查核，早於 07:45 固定對話。輪轉由原問題、上次查核與等待決定，不讀打卡或點開狀態。

- **健策**　核到 AMD 文件的散熱器設計與特定器件料號。仍缺新平台採用，下一查是維修手冊、接觸面分解圖和買方認證。4982 等文件或 2027/03/31 重問。
- **錼創與友達**　核到手錶展示與工程進度，仍不能認定有持續供貨。下一查是友達年報與採購，區分建線和後續晶粒收入。4983 定於 2027/04/01 重問。

兩題都只列公開追查，沒有把原內部提問當證據。查核原句、來源與下一步能逐字對回封存批次。固定對話讀取結果也有兩題，最終短文與圖未展開。本機 APP 以 390 × 844 的 Edge 實讀，兩題都找得到問句、限制、查核、下次查什麼、日期及對應連結。驗的是畫面與連結指向，沒有造訪站外或代替實機手勢。

### 先看首查有沒有前進，再看還欠多少

用 12/24–26 三份研究前備份和 12/26 晨後名冊，先核同份壓縮檔與清單雜湊，再用各自的線索、等待及台北時刻重跑 `early_research.tasks` 和 `research_evidence.verify_early`。以題目與版本分開核對，留在相鄰兩份快照的問題所依據版本都相同。執行中間的狀態仍以實際收據為準。

| 取樣 | 本版待首查 | 續查可派 | 最早待首查問題登記於 |
|---|---:|---:|---|
| 12/24 研究前 | 20 | 2 | 12/19 14:19 |
| 12/25 研究前 | 19 | 4 | 12/20 06:10 |
| 12/26 研究前 | 17 | 6 | 12/23 11:08 |
| 12/26 晨後 | 20 | 6 | 12/23 13:11 |

三輪各兩題，依序為 LPKF 與 JX、Black Box 與精測、上述兩個拆解題。六題的查核、來源及下一問均能對回各日 `scripts.phase10_daily.reading` 的更新，六題都選續查。三段期間共新增六題要首查，另外兩題等未來事件。首查最早日期前進，但待首查件數回到 20。這個窗口尚不能證明積壓會縮小。

把晨後同一份輸入推至 12/27 06:00，無新增事件時待主動查從 26 回到 28。健策與錼創分別排第 27、28，均保留本次結果與具體下一問。若每輪兩格全用足且前面各題只輪一次，這兩題排在第 14 個滿輪。事件或到日會另走原等待。這是派工試算，無法當作完成日期。另有五則未通過早期查核的取用或原件條件，各有有效等待，未計為已查完。

### 交付修正與驗收

用 12/26 封存時窗重建早期卡，逐題核對問句、日期、追查結果、出處、下一查及本輪更新標記。39 張中 15 張有文件觸發也有約定回查日，均以無新件副本測前一天不醒、當日與晚一天各能醒。22 張原定日和 2 張純事件的日期標籤不變。額外以一手文件與相關消息測提前叫醒，舊證據失效時仍只保留可核問題。

在暫存目錄以 `early_cards.freeze` 建測試批次，分別經 `materialize_daily` 與固定對話的 `reading` 核對。七張當期更新日期同義，在 390 像素本機瀏覽器用副本卡片替代單次回應，逐卡核到日期與下一問，兩份公開追查連結仍在。未重寫已寄版。下次自然輪再驗新標籤。

**排程影響**　原組稿入口讀原等待，不增加命令、資料、網路、寫入或固定權限。正式叫醒與消費者都未改。既有每日快測內的拆解題加驗雙觸發、隔日續查與等事件。可獨立還原卡片標籤，不動歷史收據。

```powershell
python -B -X utf8 -m pytest -q --tb=short tests/test_phase10_thin.py tests/test_phase10_brief_research.py tests/test_phase10_requeued_files.py tests/test_phase10_capacity.py tests/test_phase10_discovery.py tests/test_research_delivery.py tests/test_phase10_maintenance.py tests/test_roadmap_refs.py tests/test_agent_workflow.py tests/test_phase_status_hint.py -rs '@tests/daily_smoke.txt'
```

| 欄位 | 結果 |
|---|---|
| Current Phase | 10 |
| Current Step | 10C 拆解題自然輪與日期顯示，10F 首查及續查對照 |
| Zoom / Review | Z1／R1。既有時點判定與准入不變，未獨立覆核 |
| Verdict | GO 限交付提示及本次實例。Phase 未結案 |
| Acceptance status | 兩個拆解題見自然查核與 APP。副本修正 15 張卡的日期語意。含每日快測 1,659 項通過 |
| Blocking findings | 日期標籤無阻塞。續查累積，尚不具備量能結案證據 |
| Non-blocking debt | 待新一輪實寄與隔日真正再查。既有明細不倒填 |
| Suggested next Step | 繼續核新增及重啟、首查最老時間、首次答完與續查。維持一輪，不因估計調高名額 |

<a id="dec31-waits"></a>

## 12/31　從提醒到換版，什麼會自己接續

以下為 12/31 早班結束後的歷史截面。讀取 `beeef197` 當時的程式、同日預篩批次、05:49 留存的研究前副本及 07:11 寄出後的研究帳。重播只改記憶體副本，沒有變更正式研究、排程或人工選擇。

### 三個不同的結果

| 原問 | 真正做了什麼 | 下一步 |
|---|---|---|
| 天承股東會是否通過收購 | `ew_5257` 到日，原題 `8b8c1948` 回到研究。已核表決通過，未把表決當作併入營收 | 同一題接 `ew_5524`，1/15 查首筆付款、過戶與合併日 |
| 春暉智控是否已過戶 | `ew_4210` 主動查到舊註冊稿。研究比對後續進展公告，未採用讀不到的頁次，判未觸及 | 原等待仍有效，保留 2/28 回查日 |
| 奇鋐是否有歐美客戶點名採用 | 法人設立後新增土地使用權及兩份代表異動。查到法人和土地進展，未證實裝機或買方採用。原設立案與土地案各由 `ew_5483`、`ew_5542` 於 3/31 回查 | 另有 `ew_5570` 在 1/7 查機型與買方選型。三條追源均不能接手已醒的敘事等待 `ew_4897`。同題仍缺，敘事 `ib_1fde6dfb6f547b9a` 未換版 |

**奇鋐連兩輪未完的原因。** 12/30 寫入驗證拒收已醒的舊號。12/31 按新指引先驗原題，登記只做預覽，研究者在送審前停下。排程允許同一命令處理有期等待，現行 `alpha.providers.briefs.write_brief` 卻須先核到有效的缺項主等待，後面的登記只能沿用它。當日沒有拒絕命令的證據。此處加時間不能解除限制。核 `crons/scheduled_drain.py` 的研究範圍、`drain_run.commands`、[研究紀錄](../reports/phase7/research-log.md)第 102、103 節及 `tests/test_narrative_v2.py -k missing_after_filing`。換版合約待決，未另登或重送。

### 151 組交接如何核對

以 `prescreen_batch.handoff` 的等待與文件配對核對 `engine_b.research_handoff.reconcile`，比較同日研究前後的 `event_watches`、`pending_leads`。取文版本、限制與判讀收據是三個不同的檢查。

- 8 份文件共 151 組。研究前 133 組仍在原等待，18 組原題限制待核。研究後 133 組報題文或來源改變，18 組仍受限。逐件比對 `evidence_version` 未變。僅在副本把八份文件的七個追源欄位換回研究前值，取文指紋全部吻合。這只能解釋差異，不能以此放行舊版。
- 133 組裡，119 組原題及條件字句相同，14 組問題版本及條件改變。核對各自的 `wake_lead`、本次 `requeued` 時間、原等待同次喚醒的 `matched` 及續查文字。14 組來自 11 條原等待，均已重新排回並接到 3/31。例如矽品同一則公告，後續分開核對工程廠別、水務設計量、設備機種等九題。
- 以同一等待、文件和時間窗查 `_receipt`，138 組有一筆，13 組沒有。後者為費米一組、奇鋐三組、矽品九組，均包含在改題的 14 組內。費米另一份申報另有收據。能追到重新排回不保證每一組都判過，不補造收據。這些數字不能再加到敘事未完數。

### 回查日期及到期

限定 `event_watch.load_watches()` 中仍 active、`wake_lead` 指向 parked 線索的等待。1,304 條對 1,302 則，光頡和國巨各有兩個不同日期。每條都有期限。以下只驗喚醒和接手，沒有估計研究完成時間。

| 核對 | 結果 |
|---|---|
| 指定回查日 | 877 條分布於 72 天。627 條等日期，250 條也等公司文件。按日期分組，前一天喚醒 0，到日及晚一天兩次獨立重播各排回 877，原題和等待編號全部對上 |
| 近期及集中日 | 1/4 至 1/10 合計 38 條。3/31 當天 211 條，其中 104 條可受新文件提早喚醒。14 條原缺口標為已解，仍另有後續題。不能只按原缺口標記刪掉 |
| 沒有指定回查日 | 427 條中 3 條可輪詢。其餘 424 條靠新事件，期限本身不會排回研究 |
| 沒有新材料時 | 截至 1/9 到期的 11 條，在 1/10 的副本中 10 條會按追源規則結案，1 條原已終局。前四條期限是 12/31，涉及 Google 光模組供應、磁材授權、博通及輝達的原文核對。須看下一輪真實收據，不能先算漏追或已解 |

**重驗方法。** 先以 `same_date` 及 `same_target` 核有日期各列，再按 `until` 分組，每組以等待和原線索的全新深副本分別模擬前日、當日、翌日，只有原題且不加入新文件。以台北當日及相同時刻依序呼叫 `check_watches`、`consume_fired_lead_watches`。比對每題新排回收據的原等待編號和時刻，三輪均無跳過或擋下。另取整批副本單獨跑 `mark_expired(today=date(2027,1,10))` 與 `close_expired_trace_watches`。測試日彼此獨立，未模擬連續排班。重新讀現行帳時，須另列取樣時間。

<a id="jan01-waits"></a>

## 2027/01/01 元旦早班，送達、查核和待辦分開驗

**HUMAN SUMMARY**　台北 07:55 起核對 `28a4c537` 及當時本機帳。固定 Daily 已送達，研究到收工時間仍未完成。分流試驗有一份沒交卷，正式研究對這份文件另有等待。奇鋐舊敘事仍卡在同題續查。當時正式版未包含開發中的換版修正，全程沒有手動補跑。

### 查核與接手

- 跑 `python -B -X utf8 -m scripts.codex_daily_acceptance --date 2027-01-01`，逐步對回 `daily_run`、`drain_run`、`brief_send`。46 步回報成功。備份 877.4 秒，時限 900 秒，有 Drive 上傳回執及本機還原驗證，未另驗雲端內容。分流試驗第五次呼叫在 10.6 秒後報 `codex_turn_failed`，沒有可核的用量或明確限額原因。61 則中 60 份有效，1 份未送，因此完整驗收報失敗。
- 將 `lead_split_proposals.unsent` 對回原線索。未送的是奇鋐在 NVIDIA Marketplace 的 CDU 資格，正式初篩已通過，`ew_5570` 接 1/7 的機櫃規格及型號驗收，2/6 到期。這與原敘事缺歐美買方採用的 `ew_4897` 是兩題。後者仍醒著，奇鋐仍是 `ib_1fde6dfb6f547b9a`。對照[研究紀錄](../reports/phase7/research-log.md)與排程收據，另登等待超出同命令範圍，未提交換版。沒有實際命令遭原生審核拒絕的紀錄。
- 研究 06:06:23–07:21:42 主動報時間到，未被強制逾時。收尾有一則 Trainium3SR 標題待篩、奇鋐待重寫、IQE 到期與假說沒有有效等待。後兩欄同指 `ew_0006` 及其原假說，待人決定只有 [1090] 一件。歷史回閱 47 則未派。沒有證據支持把未完都算成歷史負載。
- 以 `leads.lead_id_for` 正規化 12/31 公司輪查七個網址後全數找到原線索，六則新收，東威一則沿用 12/24 舊件。七則均有有期等待。1/1 公司輪查 20/20，有六筆命中待核收。昨日漏查的三菱瓦斯化學沒有進入今天的 20 家，尚未補核。
- 核對 `event_watches.expiry_resolution` 與各原線索。12/31 到期的 `ew_0061`、`ew_0064`、`ew_0070`、`ew_0071` 均在 1/1 05:28 留下 `trace_closed`，四則原線索停放為 `watch_expired`。這四題有終止紀錄，沒有因到期取得新的原文答案。

### 19 份文件怎麼對回 448 組問題

讀取研究前本機備份 `20261231T215130Z/engine_b_state.zip` 的兩份名冊，與收尾後同一批 `prescreen_batch.handoff` 分別呼叫 `engine_b.research_handoff.reconcile`。只在記憶體對照，沒有用舊版補簽。

| 查核 | 本輪結果 |
|---|---|
| 逐筆處置 | 433 組有單筆收據，15 組沒有。後者分屬 9 條等待 |
| 缺收據的去向 | 14 組對回 8 條有效追源等待，`same_target` 與 `same_date` 均相符，3/31 或 4/30 重問。另一組 `ew_1716` 對到燃氣機組讀圖 `sr_dae1c5b8afd5794b` 和 PSI、ERock 新敘事。這些去向只證明另有接手 |
| 同版性 | 研究前 415 組仍在原等待、33 組原題限制待核。研究後 415 組報題文或來源改變，33 組仍待核。19 份觸發線索的 `evidence_version` 均未變，19 份交接來源指紋均已變 |
| 只換回觸發文件副本 | 392 組同鍵有紀錄、1 組另核下游、33 組原題限制待核、22 組仍有變動。這 22 組中 16 組對到追源等待，6 組的敘事來源已換版。不能據此認定原判讀可跨版沿用 |

### 實際交付

07:22:43 八段送完。固定對話與 `jan01-impact.html` 的方向對回核心 12 檔和已檢觀察 10 檔。Coherent 偏正面、AXT 偏負面，另有 11 檔方向未明、5 檔維持或無新增、4 檔已檢未判方向。對照 `scripts.phase10_daily.reading`、`crons.early_cards.read`、本機 APP `/api/v1/daily` 的實寄文字、101 張卡、33 組查核及 13 筆來源，一致。無頭 Edge 限本機，以 320、390 像素逐組比可見文字、原訊和追查連結，兩次均為 33/33，無橫向溢出。未驗外站。

核對 `library/private/alpha` 當日敘事、短故事、長頁及 APP 名單。13 檔候選狀態和分軌未變，13 份短故事、6 份長頁及 2 份長頁沿用紀錄均指向各自新版。另五檔沒有長頁。個股頁的奇鋐仍顯示條件待核。敘事作者為 `scheduled_drain`，短故事與長頁紀錄作者均為 `session`。由 `alpha/cli.py` 的故事寫入呼叫與兩個 provider 的預設值可重查此差異，不能憑作者欄斷定有人補跑。

| 欄位 | 結果 |
|---|---|
| Current Phase | 10 |
| Current Step | 10A／10B／10C／10F 元旦實際交付驗收 |
| Zoom / Review | Z0／R1，獨立於換版開發的現況核對，僅補文件 |
| Verdict | GO 限本次交付查證。分流試驗與奇鋐交接未通過，Phase 未結案 |
| Acceptance status | 實際短版與固定 Daily 已核。既有等待、研究及個股頁的觀測範圍如上 |
| Blocking findings | 奇鋐原題未續接、試驗漏一份。10D 是否接入仍待決 |
| Non-blocking debt | 故事作者欄不一致，三菱瓦斯化學仍未補核，交接指紋與逐筆收據分開查 |
| Suggested next Step | 對回六筆命中、待篩標題與原題去向，1/9 核兩項試驗，1/11 核排程試跑。開發副本仍照獨立覆核程序處理 |

<a id="jan02-waits"></a>

## 2027/01/02　昨天六則命中都有接手，一條等待仍會擋住整批補查

**HUMAN SUMMARY**　台北 07:55 起核對主線 `1ad74c21` 和當時的本機帳。Nidec 的公告已在晨報說明對牧德的影響，原問題有檢查日期。自動研究仍未完成。收工後只在記憶體試算，奇鋐一條等待就足以使整批補查從 12 格變成 0 格。未補跑、未調配額，未動開發分支或任何研究紀錄。

### 從輪查到頁面

- 用 `leads.lead_id_for` 對回 1/1 公司輪查六個網址。五筆 1/2 05:16 新收，雙日沿用原案。六筆均已取得原件並停放。Nabtesco、Nidec 與雙日 3/31 再查，三安、天承 4/30，住友化學 4/1。Nidec 的 X 光量測是否取代光學站，實寄研究明細、APP 與固定對話都保留「未見板廠撤換」的限制，`ew_5659` 於 3/31 查驗收和原工站去留，4/30 到期。
- 1/2 主等待網搜核完 16 題，有三份命中。公司另核 4 家，TOPPAN 一則命中尚未在當時線索帳找到。三菱瓦斯化學未在今天四家之中。
- 按 `scripts.phase10_daily.reading`、`crons.early_cards.read` 比較實寄文字、105 張薄卡、22 組研究、10 筆來源，與 APP 每日頁資料相同。無頭 Edge 限本機，以 320、390 像素逐組對實頁的文字、原訊及追查連結，各 22/22。每日、奇鋐、高力均無橫向溢出，未驗外站。固定對話的 `jan02-impact.html` 三組代號對回 `drain_run.focus`，核心 12 檔及已檢觀察 9 檔中，4 檔方向未明、11 檔維持、6 檔已檢未判方向。
- 高力新敘事 `ib_83d4602bc36f1792` 保留可開與週期時間差，個股頁可讀到中壢租約和 SMC 客戶說明。三筆短故事及一筆長頁均綁本版，作者仍寫成 `session`，敘事為 `scheduled_drain`。奇鋐頁仍是原版且顯示條件待核。

### 讀圖未寫入、標題未承接、補查沒派是三件事

執行 `python -B -X utf8 -m scripts.codex_daily_acceptance --date 2027-01-02` 並核 `daily_run`、`drain_run`、`brief_send` 和[研究日誌第一百零五節](../reports/phase7/research-log.md)。主流程 46 步成功，07:03:20 實寄八段。備份耗時 896.5 秒，上限 900 秒，有 Drive 上傳回執及本機還原驗證。分流試驗 25/25，語意預篩無輸入，這輪未驗到其模型呼叫。整體驗收為 `review`。

| 觀察 | 能證明的範圍 |
|---|---|
| 研究 06:00:25–07:02:14 | 排程正常收尾，研究自報出錯，未強制逾時。自動審核實際拒絕一次 `alpha structure-reading`，拒因為認定追加讀圖及換接到期反證超出排程授權。磷化銦八條反證 `ew_5053` 至 `ew_5060` 仍到期，連續波雷射也待重讀。未以其他途徑重送。另有 IQE 到期與假說未接等待指向同一個 [1090] |
| Amazon 與古河電工 | 兩個搜尋標題 `6bd6645b`、`9dd1066f` 保留至 1/3 重試。兩份官網原件 `43cd1090`、`da448fe8` 已取得，分別有 `ew_5653`、`ew_5654`。核對 `lead_state.owner_version`，原件為 `theme_scan:early`，不在標準來源內，不能作為標題的承接收據。仍未合併，未重複收件 |
| 收尾後補查 | 12/29 至 1/2 五輪均未取得可接手批次。1/2 兩次盤點都報待新件。收尾後預覽唯一阻擋為已醒或待核，兩個標題已列次日重試，不在本日阻擋內。奇鋐 `ew_4897` 於 12/30 05:28 喚醒，為當時唯一落在這個阻擋內的等待。不能推定五輪全由同一題造成 |

**重驗方法。** 在同一份收尾資料用 `python -B -m engine_b.cli drain --background-preview --limit 12` 看阻擋與各類派額。再以 `unittest.mock.patch.object` 暫代 `engine_b.cli._fired_watch_summary` 的回傳，僅從分組結果排除 `ew_4897_2026-12-21`，傳回完整原等待名冊，其餘不變。兩次重跑同一預覽。當時早期 77、轉述 237、跨題 141（含會後 58）、歷史 48，類別可能重疊。四類派額從全零變為 2、6、2、2。這只驗分配條件，沒有證明該題可以關閉、當天能做完 12 件或應該繞過等待。

| 欄位 | 結果 |
|---|---|
| Current Phase | 10 |
| Current Step | 10A／10B／10C／10F 交付與跨日等待 |
| Zoom / Review | Z0／R1，獨立唯讀查證，只補驗收紀錄 |
| Verdict | GO 限本次查證。研究未完，Phase 未結案 |
| Acceptance status | 六份公司原件核到等待，固定對話方向和 APP 實頁核對如上 |
| Blocking findings | 奇鋐接續與讀圖寫入仍待解。舊標題能否按當版承接須另核 |
| Non-blocking debt | 故事作者欄仍不一致，TOPPAN 待核收、三菱仍待補核。未變更備份流程 |
| Suggested next Step | 核對 1/3 兩個標題與 TOPPAN，另核讀圖權限邊界。開發版仍依獨立覆核處置，1/9 依計畫核兩項試驗 |
