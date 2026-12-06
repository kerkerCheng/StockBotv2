---
name: research-drain
description: >
  把「目前能做的研究」一次做到底：先清已核准的 pq1 工單，再依 drain 排序清 triaged_go
  線索，最後補走圖報出的洞與已具名候選的初判。中途不報告、不等使用者；撞到 authority
  gate 就把該項掛成 pq2 編號**接著做下一件不需核准的研究**，直到閉包（每項工作都到達
  packet／誠實 park／排入 pq1 三種終局之一）才回來，用一份批次核准摘要收尾。當使用者說
  「清工單」「把 pq1 清掉」「你能做的全部做掉」「一路挖到沒東西做」「最後我一次核准」時使用。
  ⚠ 它不放寬任何 gate：入圖、Engine C 寫入、thesis mutation、live、decompose 選題、
  付費取得，全部仍需使用者逐項核准。
  觸發詞：清工單、清 pq1、全部做掉、一路挖、挖到沒東西做、最後一次核准。
---

# Research Drain Skill（v1）

## 定位一句話

**「做完」必須是機器查得出來的，否則我會在還有東西做的時候停下來。**

---

## 為什麼需要它：`/goal` 與 `/loop` 都擋不住這個失敗

2026-08-31 實測：同一個 session 內同時有 `/loop` 與 `/goal`，五張**使用者已核准**的
pq1 工單（Schaeffler、NVIDIA、奇景、Lynas、上詮）從頭到尾沒被碰過。原因不是指令沒生效，
是當時的 goal 條件寫成「持續累積我需要核准的事項」——而「累積」在任何一刻都成立，
於是一產出一批就滿足了。

**判準：停止條件若能在任意時刻被滿足，它就不是停止條件。**
本 skill 的存在理由就是把「做完」換成 `counts` 查得出來的數字。

---

## Step 0 — 先避讓排程，再讀狀態

**本 skill 是長時間、連續寫入的操作，而本機排程寫的是同一組檔。**
`AGENTS.md`：「同一 working tree 只讓一個 agent 寫入……**排程與互動 session 也算兩個
writer，不能重疊**。」重疊時最危險的不是報錯，是**靜默的 lost update**——daily 剛
harvest 進來的 lead 被本 skill 用舊狀態覆蓋掉，沒有任何東西會叫。

```powershell
& '.venv\Scripts\python.exe' scripts\writer_guard.py check --minutes <預計時長>
```

**exit 2 就不要開始。** 四種不安全：現在落在 daily 避讓窗內、**這段 run 會跨進窗內**
（起跑時安全不代表跑到一半安全，而跑到一半撞上最難收拾）、working tree 不乾淨
（可能有另一個 writer 在跑，或上一輪沒收乾淨）、**writer lock 被排程持有**
（鎖補上時間窗防不了的延遲開跑——2026-08-29 排程 08:21 才收尾的那種）。

check 通過後**取鎖再開跑**（2026-09-02 起雙向互斥：排程 harvest 撞到會自己 fail closed 讓開）；
收尾（含中斷收尾）release：

```powershell
& '.venv\Scripts\python.exe' scripts\writer_guard.py acquire --minutes <預計時長> --purpose "research-drain"
# …工作…
& '.venv\Scripts\python.exe' -m webapp materialize --tracked --registry-listed --candidates   # 收尾重算（約 20 分鐘，背景跑）
& '.venv\Scripts\python.exe' scripts\writer_guard.py release
```

**收尾先重算、再放鎖，重算完重啟 8790 的 serve**（2026-10-29：判完的 watch、撤回的敘事只改了 registry 與 ledger，
個股頁沒重算，首頁 8 張卡片照印早上 6 點的「敘事該重寫」——佇列早就清完，使用者卻問「該重寫為啥沒寫」，L13）。

鎖有 TTL，session 崩潰最多卡排程一個 TTL；loop 模式每輪醒來重新 acquire（同 owner 是續期）。

writer lock 是雙向互斥：排程 harvest 也會 acquire `scheduled`，互動側持有
`interactive` 時它會 fail closed。state 已退出 Git，因此不再用 HEAD／publisher commit
間接猜另一個 writer；里程碑續跑時重新確認自己仍持有 lock，並重讀
`todo_pool.json`／`pending_leads.json`，不得只沿用記憶中的狀態。

接著**先清機械段，再讀狀態**（2026-09-09 起；段序定義見 `engine_b/queue_segments.py`）：

```powershell
git status --short
& '.venv\Scripts\python.exe' -m engine_b.cli consume-fired          # 段 1：fired 的追源 watch 排回 pq1（零 token）
& '.venv\Scripts\python.exe' -m engine_b.todo sync                  # 段 1 的 pq2 型翻醒＋同步待辦池
& '.venv\Scripts\python.exe' -m engine_b.todo standing-go --run     # 段 2b：常規授權類別（config/standing_authorization.json）直接下使用者本來會下的 go
& '.venv\Scripts\python.exe' -m engine_b.cli counts
& '.venv\Scripts\python.exe' -m engine_b.todo list
& '.venv\Scripts\python.exe' -m engine_b.cli drain                  # 首行是段 0–1 計數器；假設對照的 fired watch 逐筆列在這裡
```

機械段不吃研究預算，跑完才知道研究段真正有多少工作——2026-09-08 實測 39 筆 fired 沒人接、
`drain` 卻顯示佇列只剩 2 件，就是因為這三支從沒被排進任何流程。

⚠ **這一步在續跑時同樣要做。** token 用完後的新 session 必須能只靠 repo 狀態接手——
`git status --short`、`todo_pool.json`、`counts`、各 action／decision receipt——
**不得依賴前一個 session 的自然語言摘要**（`AGENTS.md` 雙代理交接契約）。

---

## Step 1 — 工作順序：已核准的先做，其餘用既有排序

**順序不是自由心證，三段固定**（前面另有機械段 1–2，見 Step 0；`drain` 首行列出的**假設對照**
fired watch 屬段 0b：拿 `fact` 去對觸發 lead 的一手數字，落 `engine_b.hypotheses` 的 verification 後
`python -m engine_b.event_watch consume <watch_id>` 收掉——它是研究，不是機械）：

⚠ **段 0b 對照下來是「無關」時用 `reactivate`，不是 `consume`**（2026-09-11 補上 CLI）：
`python -m engine_b.event_watch reactivate <watch_id> --note "為什麼判定無關"`。
`consume` 說的是「這個等待結束了」；`reactivate` 說的是「觸發它的那則 lead 不是它在等的東西，
等待條件依然成立」。用錯會讓一個還沒被回答的問題安靜消失。觸發 lead 在 fire 時就已進
`consumed_leads`，所以同一則不會再叫醒第二次；到期仍由 `expires` 收斂。
實測（2026-09-09）：ew_0005／0007／0057 三個 `fact_verification` 都被**無關的** tier-1 lead
以 entity 交集誤觸（COHR 8-K 是 RSU、AAOI 8-K 是租賃），當時沒有這個命令，只能直接改 JSON。

**段 `poll_hits_pending`（T2 輪詢命中待檢，2026-10-06 起；與段 0b 同級）**：daily ⑩d–⑩g 每天替到期的等待上網查一輪，
查到的東西**只掛在那條等待上**（網址出自同一次搜尋；摘要與日期是模型寫的，欄名標明）。判定在這裡：

```powershell
& '.venv\Scripts\python.exe' -m engine_b.watch_poll queue          # 逐條列命中（標題、網址、模型摘要）與判定命令
& '.venv\Scripts\python.exe' -m engine_b.watch_poll judge <watch_id> --url <網址> --touches yes --note "…" --quote "文件逐字"
& '.venv\Scripts\python.exe' -m engine_b.watch_poll judge <watch_id> --url <網址> --touches no --note "為什麼無關"
```

**先打開網址讀原文再判**——摘要是模型的話，不是原文（L18）；轉載或舊聞重刊判無關（2026-10-06 雷達實例：AK&M 把 2024 年的
意向書重刊成新事件）。判定觸及＝那條等待被叫醒，之後照它的喚醒目標走既有的路：追源線索跑 `consume-fired` 排回 pq1、
pq2 型跑 `todo sync` 翻回球在你、假設型進段 0b。命中掛超過兩週沒判，`audit invariants` 的 QueueLiveness 會亮紅。

**段 `wake_screen_hold`（叫醒擋下待確認，2026-10-27 起，failure log #96；與段 0b 同級）**：追源線索與讀圖客戶重讀的
entity 型等待只比「發文的是不是這家公司」——醒來先擋著；daily ⑩a–⑩c 預篩標「可能觸及」「看不出」就自己放行（追源由
`consume-fired` 排回 pq1、讀圖列進該重讀），標「無關」或還沒預篩的在這裡判：

```powershell
& '.venv\Scripts\python.exe' -m engine_b.event_watch wake-queue      # 照觸發文件分組：文件、全文存檔、每條在等什麼、預篩 verdict 與理由
& '.venv\Scripts\python.exe' -m engine_b.event_watch wake-judge <watch_id…> --touches no --note "文件實際在講什麼"
& '.venv\Scripts\python.exe' -m engine_b.event_watch wake-judge <watch_id> --touches yes --note "…" --quote "文件逐字"
```

**一份文件判一次**：讀全文（至少讀到說得出它在講什麼）再判；同一份文件叫醒的幾條逐條對照各自在等的事，有一條觸及就拆開
單獨判。判無關＝回 active 續等，lead 照舊停放、**停放理由與處置一筆都不動**（不重排、不重停）；判觸及＝放行，接著跑
`consume-fired`。預篩標無關只是提示——判得準不準還沒量過（`event_watch counters` 印一致與擋錯的筆數，INV-5），不得照抄 verdict 了事。

**段 `narrative_rewrite`（敘事該重寫，2026-09-29 Phase 3 Step 3.4 起；與段 0b 同級，排在下面三段固定之前**——
它和 0b 一樣是**已經醒來的等待**，醒來的反證不排在新線索後面）：敘事自己的反證（`brief:` 語意 watch）
與「缺 X」在等的事（`wake_brief` watch；11-03 前等回落舊紀錄建的照算）**醒來、被判觸及或到期未判**都進這一段——不鑄 pq2、
不進假設對照。下一步是**重寫那一檔的敘事**（研究；寫敘事是強模型的工作，便宜模型只列出來交回）：

- ⓪ **價格的叫醒 2026-11-03 退役**（盲點修法第 18＋16 條：已定價等回落併回可開）：已回落（#116）、重開條件達成／沒寫重開條件（#124）、
  只差已定價（#123）都不再出現——價格動了不再叫研究重寫，已定價是可開那一句脈絡、由使用者在短版 ③「可開待你選」自己下。
  舊的等回落紀錄讀成可開、每天走同一道起始門（下面段 5「可開分起始與加碼兩道門」）：過了就在「可開」、短版 ③ 列出來等使用者選；
  沒過就在「前提失效」，照列上寫的那一項重寫（多半是沒寫反證、押的讀圖判 neither、會死嗎紅）。11-03 前等回落建的喚醒 watch
  照舊等到期、醒了照本段重寫——新的一版寫不出等回落（寫入端 ④⁰ 拒收）：過得了起始門就宣告可開，過不了就照證據寫缺 X 或不要。

- ⓐ 讀那一檔的現行敘事（`python -m alpha brief <T>`）與觸發的 watch（`python -m engine_b.event_watch list`），
  並列私有區點名它的報告（`python -m sourcing.private_docs <T>`；券商只指路——讀那幾頁，主張照舊要一手印證，原文與轉述都不進 repo；
  failure log #141：AXTI 的反方線索在一份 10-20 就讀過的私有報告裡，讀圖與敘事一路沒引用）；台股另看它近 90 天的重訊在不在池裡——
  心跳段 1「MOPS 重訊回補」的 90 天回補待做非 0 時（2026-11-11 起約十輪補完），讀台股前用 `python -m fetchers.mops_open_data --history <T>
  --year Y --month M --with-detail` 手查它近幾個月（failure log #148：金居、高力三則重訊是逐檔上 MOPS 手查才找到）；
- ⓑ 重跑 `python -m alpha research <T>` 的 packet（`brief_frame` 是 v2）與三題稽核區（`python -m alpha lights <T>`）；
  **兩個都預設遮價格**（failure log #152）：packet 的市價、市值、目標價、本益比，讀燈的已定價三行與稀釋那盞的市值印成
  「〔已遮：價格〕」——缺席照印。要答已定價那一格才加 `--prices`；Q3W 名單內的檔**先寫完裁決行再加**（ⓔ）。讀上一版全文用
  `python -m alpha brief <T> --show [<id>]`（寫入端記下的已定價①同樣遮掉）。不要自己 dump 三題、不要直接開
  `library/private/app/` 的個股頁或候選板物化檔與敘事 jsonl——那幾份是給 APP 的，同一份就帶價格；
- ⓑ′ **連結斷了**（2026-09-29 Step 3.6；心跳段 3「敘事該重寫 N（其中連結斷 M）」、候選板那一列的「該重寫」）：敘事
  `disproof[].link_source_ref` 連到的 watch 已不在盯，並寫出為什麼斷——來源已收掉（讀圖重讀、memo 換版）就把那條改成新來源鍵
  （新讀圖的 `reading:<新 id>#n`）或改為新登；來源被判觸及／到期未判就先看來源那一邊（thesis 複查、節點重讀）怎麼處置，再改寫這份敘事；
- ⓑ″ **騎舊讀圖／新邊沒讀**（2026-10-29 敘事 stale 計數器；⑤「敘事該重寫」點名是哪幾檔、候選板那一列的 `rewrite[]` 寫到哪條邊、
  哪幾份文件——**心跳段 3 那一行只數 watch 與連結斷，不含這兩種**）：騎舊讀圖＝那一格現行已是另一份讀圖，讀新的那份、換騎
  （判斷沒變也要換騎）；新邊沒讀＝正文最後一次改動之後，圖上這家公司多了邊、而敘事沒引過那條邊的任何一份來源——**讀列出的文件**，
  照讀到的改寫正文，並把文件放進該格的 `evidence_refs`（`graph://source/<doc_id>` 或原始網址）。讀完判斷不變也要引：
  只換騎、不改正文、不引那份文件，這一條不會滅；它指出的是「沒讀過」，引用就是讀過的收據。
- ⓑ‴ **判讀變了／家數變了**（2026-11-03 敘事 stale ②④；⑤ 同一格點名、`rewrite[]` 寫出哪一格、正文寫於哪份讀圖、現行哪份、
  供給側多了少了哪幾家）：正文最後一次改動時騎的那份讀圖，與這一格現行的讀圖判讀不同、或供給側家數不同——**換騎不夠，正文要改**：
  讀現行讀圖的 `reading`（`python -m alpha structure-reading <node> --list`），改寫受影響的句子（需求側、瓶頸、我們的賭注、該為真；家數與
  競爭格局寫到的地方）。**寫入端拒收**正文一字不改、卻跨過判讀或家數改變的換騎（⑫；不看 note 寫什麼）——判斷不變也要在正文裡
  寫出新的判讀或家數為什麼不改變結論。
- ⓑ⁗ **裁決點過了**（2026-11-10，failure log #150；⑤ 同一格點名、`rewrite[]` 寫出是哪一種）：何時格寫的日子過了、點名的 SEC 定期報告
  （10-Q／10-K／20-F／40-F）在寫下之後交了（列上帶 lead id），或把 `{next_checkpoint_date}` 寫成某件事的日子而那件事已過——**先讀那份
  文件或那件事的結果**，照讀到的改正文，再把何時格改成下一個裁決點。只改別格、照抄何時格的換版不會滅（「寫下那天」從這段文字最早
  出現的那一版算），寫入收據也會印。佔位字單獨寫（「…。{next_checkpoint_date}。」）：它每天換成名冊上的下一個日子，寫成「{next_checkpoint_date}
  的第三季財報」那件事一過句子就錯。每個月都有的（月營收）寫「每月 10 日前」——寫成「11 月 10 日前的 10 月營收」，它一過就叫重寫。
  抓不到的：沒寫日期、點名的不是 SEC 定期報告（「等第三季財報」「等法說」「6-K」）——照舊自己看。
  改期照實寫「11-30 的第三季報告（由原定 11-26 延後）」就好：同一句有改期的字和新的那一天，原定那天不算裁決點（failure log #174）；
  只寫「原定 11-26 延後」沒寫新日子的照舊叫重寫——新日子出來再改這一格。
- ⓑ⁵ **組變了**（2026-12-03，failure log #164 第 3 次；⑤ 同一格點名、`rewrite[]` 寫出加入或離開哪一組、哪一版、哪天起）：已定價那段文字
  寫下之後，組帳換版讓這一家加入或離開某一組（只比組帳、比 company_id，不讀正文）——先跑 `python -m alpha theme-cohort <T>` 看現行組，
  把已定價格講組的那句改成對得上組帳：在組裡寫「它在「X」主題等權組裡（某日起），同口徑中位數 {cohort_median}，只當脈絡」、離組寫哪天起不在；
  再把那一句綁三題稽核區的錨點（`alpha://three_questions/v1/<T>#cohort_median`）。原本沒提組的也會被點名——寫出組主張才會滅；
  只改別格、照抄已定價格的換版不會滅（「寫下那天」從這段文字最早出現的那一版算）。抓不到的：寫的當下就寫錯（組帳前後一樣）——
  寫組那句前一律先跑 `theme-cohort`。
- ⓒ 寫新的一版 `python -m alpha brief <T> --add spec.json`，`acknowledged_touched[]` **逐條處置本公司名下
  所有**該重寫的 watch（`still_holds`／`thesis_changed`／`retired`／`confirmed`＋一句 note）——**不列就拒收**；
  換版與撤回都不會吞掉它們（已過到期日但 daily 還沒標記的，寫入端會先照日期轉成到期）。處置寫成 watch 既有的收據
  （fired → consumed、觸及 → `judgment.handled`、到期 → `expiry_resolution: narrative_rewritten`）。
  寫入收據的「一手：上一版之後進池、這一版沒指到的 N 則」（2026-11-10，failure log #32；只印、不擋，最多列 5 則）逐則看：讀過且無關就略過；
  相關的（稀釋、擴產、客戶、裁決點）先讀、改正文、引用，再換一版——「沒指到」是指標比對，不是「沒讀過」的證明。
- ⓓ **加碼條件**（`confirm[]`、watch 帶 `condition_role=confirm`，2026-10-04 Phase 7 Step 7.0d）也走這一段：
  **觸及＝「結構確認了」的提醒，不是買進訊號**——新的一版以 `confirmed` 處置，在敘事裡寫明確認了什麼、候選狀態換不換
  （系統不自動改）；**到期沒觸及**＝「確認事件沒在期限內發生」，本身就是資訊，照實處置（`still_holds`／`thesis_changed`／`retired`）。
  它不是反證：不算進「反證：在盯／觸及」，也不擋可開。契約上是選填欄（寫入端不擋），但**持有或可開、且候選狀態不是「不要」的敘事要寫**——ROADMAP Phase 7 驗收②（2026-10-21 A9）；形狀見 packet 的 `brief_frame.spec_shape`。**持有但判「不要」的非倍率持股**（例：COHR）不在敘事寫 `confirm[]`——它的加碼與反證住 thesis（`thesis/lifecycle.json` 指的 memo；反證由 `todo sync` 登記成 watch），要補就走 thesis mutation（人工 gate），不拿敘事代寫。
- ⓔ **Phase 7 Q3W 名單內的檔**（`docs/reports/phase7/cases.md` Q3W 名單 28 列，2026-10-21 凍結；整體盲點審查 2026-11-01 §2 D）：財報後換版、複查或判不換版的
  **同一個邊界內**，在 cases.md Q3W「### 裁決（」段 append 一行——日期｜代號｜文件｜新版 `ib_*` 或不換版理由｜「錯」的 kind；缺 X 的列另記
  registration 2026-11-01 的三格（X 有沒有被回答／候選狀態有沒有移動／新的 X 是不是同一件）。被評的斷言用**凍結那一版**自己寫的；寫裁決行之前不看價格
  （量測日＝財報後第 30 天，先看價格結構裁決就被污染）——讀燈、讀全文走 ⓑ 那幾個預設遮價格的出口，寫完裁決行才加 `--prices`；
  還是看到了就在揭露欄照實記。短版 ④「Q3W 裁決：到點 N｜已寫 M」點名到點未寫的檔——研究端換了版、量測端沒寫，
  是 10-21～11-01 五列 0 行的那個失敗（L13）。

**段「故事」（個股頁首屏的人話；2026-10-29 使用者看手機：「理由太冗長看不完」，同時「還是很 appreciate 這種說故事的方式……
至少是一個故事我可以理解為什麼我可以投資或不能」）**：故事是敘事那一格的人話，**依據不搬家**——原文、日期、出處照舊住敘事，
首屏的展開裡照印。兩個入口：①**每寫一版敘事（新寫、換版、改狀態），同一個邊界內接著寫它的故事**——換版那一刻舊故事就不算數，
首屏退回印依據；②⑤「故事還沒寫」有數（從沒寫／敘事換版）——三段固定清空後、走圖之前清。

```powershell
& '.venv\Scripts\python.exe' -m alpha stories --gaps                  # 缺哪幾檔（與 ⑤ 同一份判定）
& '.venv\Scripts\python.exe' -m alpha brief <T>                       # 依據：故事只能說這裡有的
& '.venv\Scripts\python.exe' -m alpha stories <T>                     # 舊故事（換版時照舊故事改）
& '.venv\Scripts\python.exe' -m alpha stories --check spec.json       # 乾跑：逐條說哪裡不過
& '.venv\Scripts\python.exe' -m alpha stories --add spec.json         # 一批全過才寫
& '.venv\Scripts\python.exe' -m webapp materialize <T…> --candidates   # 個股頁與首頁卡片才看得到
```

spec：`{ticker, brief_id, slots: {敘事七格 ＋ revenue（營收從哪來）＋ events（最近發生什麼、影響多大）}, evidence: {revenue: [library/raw/…], events: […]}, candidate: {story, missing_label}}`。寫入端擋得到的（字數、完整日期、相對年、內部 id、系統詞、英文長串、長引文、禁字表）`--check` 會逐條說，不必背；**擋不到的是下面四條**：

- **讀者是拿手機的人，要的是「為什麼可以投資或不能」**：每格一到兩句；主詞是公司、產品、客戶，動詞是發生過的事。
- **拿掉查核用的，留下因果**：讀圖版本、「寫這句時」的口徑、逐家點名、英文逐字、日期（裁決點寫「11 月上旬」）照舊在依據裡；
  留下的是誰付錢、卡不卡在它、客戶為什麼選它、什麼會換掉它、翻倍要什麼為真、錯的訊號。
- **故事不比依據多主張**：不加新事實與新數字（數字用敘事的 placeholder 或依據裡寫明的數）；營收、事件兩格沒有依據格，evidence 指 `library/raw/` 的一手檔。
  「讀到邊」照舊——依據答不出客戶為什麼選它，故事就寫缺什麼，不得為了好讀寫成有。
- **股價走勢帶截至**（2026-11-19，寫入端拒收）：寫回落、見高點、反彈，同一句帶月份粒度的截至——「脈絡（10 月底）：…」；
  截至取**依據寫那句的日子**（「寫這句的 2026-10-28」→「（10 月底）」），不是今天：寫成今天就比依據多主張，要更新數字就換一版敘事。
- **候選理由一句（≤80 字）講為什麼是這個狀態；缺 X 的短標 ≤6 字、看了就知道缺什麼**（「客戶具名」「合約金額」）。
  ⚠ 故事每一格都不用 `{next_checkpoint_date}`（寫入檢查擋）：它填的是名冊上最近的未來催化劑日，不是你講的那個裁決點，日子一過就換成下一個或「（尚無）」——`when` 寫月份字（「11 月中的第三季財報」）。

例（COHR「卡在哪」，依據 459 字 → 故事 96 字）：依據寫了讀圖版本與日期、圖上 11 家逐家點名與各自何時補產能、NVIDIA 部落格的英文逐字、
季報「非獨家」、Lumentum 內製兩成；故事是「卡的是這一層的量，不是它：做這種雷射的有十來家，補產能的速度量不到；NVIDIA 把它和
Lumentum、住友並列，協議也是非獨家。它和別家不同在六吋磷化銦產線；會讓它被換掉的是買家自己做。」

**段「故事頁對版」（Phase 8；⑤「故事頁該對版」有數時，和「故事還沒寫」同一個時點清）**：故事頁是做深過的那幾檔的長版
（`skills/stock-story`），它對著一版敘事寫；這一格點名三種對不上——敘事換版、頁上寫的等待沒登記、押的單位對不上。
**敘事換版**：先讀新舊兩版的差（`python -m alpha brief <T> --show <舊 id>` 對 `--show`），頁上講的沒變就 `rebind` 附一句差在哪，
變了才照 stock-story 小修那幾節、`check` 過再 `add`——**不重寫整頁**。條件逐字沒變、還在等的反證與加碼條件換版時沿用原編號
（2026-11-27），頁上不必動。⚠ 改了字的（或舊的已醒來要處置的）新版另開編號，等待還掛在舊編號上時 `rebind` 會拒收（照抄會把還在等的條件
印成「已處理」）：照 watch 來源的 `brief:<id>#<第幾條>` 把 `page.json` 的那幾列換成新版的編號，`brief_id` 一起換，再 `check`、`add`
（`add` 同一條規則擋）。**等待沒登記**：在敘事換版時把它登記成反證或加碼條件，
再 `add` 一版補上 `watch_id`；不該等的就從頁上拿掉。**押的單位對不上**：敘事換版改押；圖上缺的那一層只登記成線索（入圖照人工 `go`）。

```powershell
& '.venv\Scripts\python.exe' -m alpha story-page gaps                        # 哪幾檔、哪一種、怎麼清（與 ⑤ 同一份判定）
& '.venv\Scripts\python.exe' -m alpha story-page rebind <T> --note "差在哪、為什麼還站得住"   # 頁上講的沒變：對版
& '.venv\Scripts\python.exe' -m alpha story-page check <資料夾>               # 變了：小修後乾跑
& '.venv\Scripts\python.exe' -m alpha story-page add <資料夾>                 # 過了才收進帳
& '.venv\Scripts\python.exe' -m webapp materialize <T>                        # APP 個股頁才看得到
```

**段「賭注句」（一檔一句四格：押什麼｜翻倍要哪個營業數字｜下一個對帳日｜認錯看哪一條；2026-11-20 使用者：「難把敘事組成一個
我們在賭的東西」「沒有 timing」）**：可開與已持有每檔一句，住故事紀錄的選填鍵 `bet`——**不換敘事版本**。寫的人只寫三樣；
押哪一層（照抄敘事的 `rides[]`）、下一個對帳日（何時格裡寫得出是哪一天的日子與名冊檢核點，取較早的）、那一條反證的 watch 與
到期日，都由候選列每次物化重算。
整批寫 2026-11-28 使用者放行（「1 go」：照現行敘事寫，不換敘事版本、不改候選狀態、不對外蒐證；當天 24 檔寫完、三格歸零）。
之後新進可開或已持有、或敘事換版而過期的檔，三格照常清：照這一段寫，「沒有對帳日」是何時格沒寫出日子——重述何時格。

```powershell
& '.venv\Scripts\python.exe' -m alpha stories <T>                                # 現行故事與賭注句（沒寫印「還沒寫」）
& '.venv\Scripts\python.exe' -m alpha brief <T>                                  # 依據：反證的序號、必須為真與量級那兩格的數字
& '.venv\Scripts\python.exe' -m alpha stories --bet-only --check spec.json       # spec：[{ticker, bet: {stake, doubling, disproof}}]
& '.venv\Scripts\python.exe' -m alpha stories --bet-only --add spec.json         # 故事其他格沿用現行那一筆，只加或換賭注句
& '.venv\Scripts\python.exe' -m alpha brief-check <T> --flags-only               # 賭注句跟故事一起逐句核：被標的句子回原文核過，要改字就再 --add
& '.venv\Scripts\python.exe' -m alpha brief-check <T> --record --changed K --note "加賭注句：…"   # 故事換了：記核對紀錄（K＝核對後改了幾句）
& '.venv\Scripts\python.exe' -m webapp materialize <T…> --candidates             # 個股頁、依層頁、首頁日曆才看得到
```

- **`stake`（≤60 字）**：押的是哪一個量、為什麼是它。不重寫層名——畫面自己印押的層。
- **`doubling`（≤80 字）**：翻倍要哪個**營業數字**到多少、最晚哪一年哪一季的哪一份文件看得到。數字只能來自依據；依據沒有數字就先補依據，
  補不出來寫「無法量：缺 X」——**不得為了讓計數歸零自己生一個數字**（「無法量」是合法的寫法，不留在待做格裡）。
  不寫價格、目標價、報酬率、本益比，不用佔位字（這一句也印在依層頁與日曆，那裡沒有值可填）：只寫門檻，現在是多少留在依據——寫入端都會擋。
- **`disproof`**：這一版敘事 `disproof[]` 的序號（從 1 起）——挑**最要命**的那一條，不是最近到期的那一條。
- **對帳日不是你寫的，是程式讀何時格讀到的**：何時格寫出帶年份的日期與那一份文件（「2026 年報，法定期限 2027-04-30」）它才讀得到；
  只寫「2027 年初」「約 2–3 月」讀不出日子。畫面把那一句原文跟日子一起印，讀錯看得出來。
- 寫了之後它跟故事其他句一起進逐句核對；敘事換版，賭注句跟著過期（⑤ 那一格會自己出現）。

**段「淺寫頁首」（⑤「頁首還沒寫」；2026-11-27 使用者：沒做深的檔「我看不懂」、不知道要不要做深 →「走2」）**：可開與已持有、
還沒有故事頁的每一檔，故事帶一段頁首——標題一句＋三到四段（它是誰、已經知道的、夢在哪、什麼會讓夢醒），住故事紀錄的選填鍵
`hero`，**不換敘事版本**。寫法照 [`skills/stock-story/SKILL.md`](../stock-story/SKILL.md)「淺寫頁首」段：只用帳上已有的敘事、
故事與它們的引用，**不對外蒐證**（要蒐證就是做深，由使用者點名）；每句句尾帶來源標記。

```powershell
& '.venv\Scripts\python.exe' -m alpha stories --hero-gaps                         # 該寫的那幾檔（與 ⑤ 同一份判定）
& '.venv\Scripts\python.exe' -m alpha stories <T>                                # 現行故事、賭注句、頁首
& '.venv\Scripts\python.exe' -m alpha brief <T> --show                           # 依據原文（價格欄預設遮住）
& '.venv\Scripts\python.exe' -m alpha stories --hero-only --check spec.json      # spec：[{ticker, hero: {title, paragraphs}}]
& '.venv\Scripts\python.exe' -m alpha stories --hero-only --add spec.json        # 故事其他格與賭注句沿用現行那一筆
& '.venv\Scripts\python.exe' -m alpha brief-check <T> --record --changed 0 --note "加淺寫頁首"   # 故事換了要再核（頁首的句子也核）
& '.venv\Scripts\python.exe' -m webapp materialize <T>                           # 個股頁才看得到
```

**段「做深挑選」（⑤「做深本週還沒開」；2026-12-04 使用者：「改，每週 2 檔好了 但有token的情況我也會主動」——AGENTS「個股的
消費單位是一頁故事」）**（排程喚醒的那一輪不跑本段，見「排程喚醒」）：每週（排程時區週一起）開 2 檔做深；使用者點名的一起算、多點不限（額度是 token，不是誰點的）。不到 2 檔
就由研究 session 代點——**醒來待檢的語意等待判完、`python -m webapp materialize --candidates` 之後**挑（還在三段固定之前，
同一輪的 pq1 排得到）：醒來沒判的等待會讓那一檔暫時離開可開，早上的板看不到它（12-04 第一次挑時少看了 10 檔）。
- **挑誰**：可開與已持有、還沒有故事頁的檔（已有頁的看 `python -m alpha story-page list`；不要、買不到、非倍率的不挑）。
  照「做深能回答什麼」挑，理由要說得出是哪一種：①深挖清單「缺」或加碼條件還沒查的多、做深一次答得掉 ②讀到邊沒做（客戶為什麼選它、
  什麼會換掉它答不出）③等的事件快到（對帳日或裁決點在兩週內）——先做深，事件來時讀得懂 ④新的一手剛入庫（新的一半剛出現，偵探最值錢）。
  **不照「看起來會不會漲」、漲多少、多便宜挑**——那是換了名字的「該買誰」（L19）；理由裡出現價格、漲幅、估值就重寫。
- **登記**（使用者點名的也照登、`picked_by=user`；⑤ 數的是本週登了幾則）：

```powershell
& '.venv\Scripts\python.exe' -m engine_b.cli register --source directed:deep_dive --url "deep-dive://<T>/<YYYY-MM-DD>" --title "做深 <T>：<做深能回答什麼的一句>"
& '.venv\Scripts\python.exe' -m engine_b.cli annotate <lead_id> --ref deep_dive_ticker=<T> --ref picked_by=session
& '.venv\Scripts\python.exe' -m engine_b.cli triage <lead_id> --go --tier 4 --reason "<①–④哪一種＋缺的是什麼>" --content-type structural_fact --decision-impact candidate_set --classified-by interactive:directed
```

- **做**：照 [`skills/detective`](../detective/SKILL.md)「做深」做到蒐證包，再照 [`skills/stock-story`](../stock-story/SKILL.md) 出故事頁；
  做完 `advance <lead_id> parked`，`trace_status` 照蒐證等級（拿到一手＝`original_obtained`、只到二手＝`tier_1_2_honest_passthrough`），
  `parked_reason` 寫故事頁、敘事版本與新登的等待。一輪做不完照 Step 5 中斷收：lead 留在 pq1、下一輪接著做。
- **成本先說**：做深的內勤子代理一次約 30 萬 tokens（偵探 skill）；一輪要開兩位以上先報規模。
- **量**（INV-5）：一季看一次被挑的與同期沒被挑的可開——候選狀態有沒有移動、使用者有沒有據以選擇（看了沒買的帳、成交收據）；
  `picked_by` 分開數使用者點的與 session 代點的。

**段「會計師意見」（⑤「會計師意見還沒讀」；2026-11-30 使用者看亞泰個股頁：「會死嗎 going concern 這一格為什麼還沒做」）**：
會死嗎第四盞燈要讀**最新一份年度查核報告**，經 pq2 寫進 Engine C（`going_concern_opinion`，judgment）——可開與已持有每檔都要有；
判讀打架（同一天多筆）也落在這一格，處置是提取代關係，不是再寫一筆。一段做幾檔、同市場的一起做；每檔一個提案，收尾摘要逐號列
（`engine_c_observation` 不收裸 `go`，常規授權也不含它）。哪幾檔：⑤ 那一格點名（物化候選板後才是現值）；單檔看 `alpha lights <T>`。
提案交了，這一格就扣掉那一檔、註記印「等你核准 [n]」（還沒 sync 的印「提案未鑄號」）——session 這一側到此算做完。

- **哪一份**：最新會計年度的年報或合併財報裡的會計師查核報告。台股 MOPS 電子書 `t57sb01`（`mtype=A`、第四季 IFRSs 合併財報
  `<年>04_<代號>_AI1.pdf`，兩步下載；自己組標頭、UA 用 `research-reader/1.0`——`fetchers/mops.py` 的 UA 帶信箱，不用它）；
  美股 10-K 的 Report of Independent Registered Public Accounting Firm（找 "substantial doubt"）；A 股年报审计报告
  （「与持续经营相关的重大不确定性」）；日股有報 監査報告書（「継続企業の前提に関する重要な不確実性」）；其他市場年報的
  "Material Uncertainty Related to Going Concern"。下載檔放新的空資料夾，讀它的 Python 加 `-I`。
- **判什麼**：查核報告**有沒有那一段**——有＝`substantial_doubt`，沒有＝`no_substantial_doubt`。責任段的制式文字也會出現
  「繼續經營」，不算；強調事項或其他事項段提到繼續經營，照實寫進 `source_ref`，判讀照那一段的原文。
- **寫什麼**：`quote` 逐字抄查核意見段（有重大不確定性段就抄那一段），`page` 寫 PDF 第幾頁與查核報告的頁區間，`report_date`＝
  會計師簽署日，`as_of` 同簽署日；`source_ref` 寫檔名與網址、事務所與會計師、意見類型、查核報告有哪幾段、「沒有那一段」憑什麼
  ——照 [950] 亞泰那一筆的寫法。讀不到報告（沒有一手、要付費）就不提案，照「來源拿不到要開口要」鑄文件請求，不拿新聞或二手補。

```powershell
& '.venv\Scripts\python.exe' -m alpha lights <T…>                    # 第四盞燈的現值（還沒讀／打架）
# 提案：寫一支 Python 呼叫（value 是 JSON，不經 PowerShell 傳參）——
#   from engine_c import pending_observations
#   pending_observations.propose(ticker=..., field_name="going_concern_opinion", value=json.dumps({opinion, quote, page, report_date}),
#                                source_ref=..., as_of=<簽署日>, author="session")
& '.venv\Scripts\python.exe' -m engine_b.todo sync                    # 鑄號
& '.venv\Scripts\python.exe' -m engine_b.todo recommend <n> --verb go --reason "…"
& '.venv\Scripts\python.exe' -m engine_b.todo complete-observation <n>        # 使用者 go 之後
& '.venv\Scripts\python.exe' -m webapp materialize <T…> --candidates  # 燈與 ⑤ 才看得到
```

**段「主題組」（⑤「不在任何主題組」；同日同一個起因：已定價②③在 17 檔印「還沒做」）**：可開與已持有每一檔都要對得上一組——
**組員**（已定價②③取那一組的中位數與相對漲幅），或被某一組現行版的 `excluded` 用 `company_ids` 點名（刻意不歸組、附理由，
已定價②③照印「不在組」是終局）。兩者都不是就是這一格。判準照各組 `reason` 寫的選員準則（主業就是這一層、名冊解析得到、
有價格歷史；需求端、替代路、綜合集團不入組）；**沒有一組合適＝它騎的是一條還沒有組的鏈**，照上面段 5「等主題組」先鑄新組。

- 照它的敘事押的那一條鏈，判它屬於哪一組；新一版 spec 從現行那一版抄起、`supersedes_id` 指現行版，`members` 加它（`reason` 寫主業
  憑哪份一手），或 `excluded` 加一項寫理由並帶 `company_ids`。同一組要動的幾檔併成**一版**（一組一個號）；
  鑄號後這一格扣掉它們、註記印「等主題組 [n]」。
- 組只是已定價的脈絡，不當錨、不設門檻——**不為了讓這一格歸零把不合準則的檔塞進組**，排除並寫理由同樣是終局。

```powershell
& '.venv\Scripts\python.exe' -m alpha theme-cohort <T>                # 它在哪幾組（空＝這一格）
& '.venv\Scripts\python.exe' -m alpha theme-cohort --format json      # 各組現行版全文（抄 spec 的起點）
& '.venv\Scripts\python.exe' -m engine_b.todo add-theme-cohort --spec <file>  # 鑄號；身分與排除名單不對會在這裡拒收
& '.venv\Scripts\python.exe' -m engine_b.todo complete-theme-cohort <n>       # 使用者 go 之後
```

以下是**三段固定**：

1. **所有「使用者已授權、還沒做完」的項目** — 放著不動是本 skill 要修的那個 bug。
   **永遠排第一，不論它們看起來多無聊。** 包含兩類，同級處理：
   - **`pq1 進行中` 的工單**（`dispatch_status` 為 queued／researching）
   - **`manual` 型已授權項**（`todo list` 的 manual 段，hint 註明使用者指示者）——
     ⚠ 2026-09-01 實測：[325] 授權後一天沒被排入，因為當時本段只寫了工單。
     **佇列定義漏掉的授權項不會自己出現**（L16 的形狀：分類存在，沒送到消費端手上）。
   - **thesis 複查（`thesis_lifecycle` 編號）等的文件到了、或等待到期翻回待你決定**——使用者先前已核准「等那份文件一起複查」
     （例：[896] 照 [893] 等 AXT Q3 10-Q），複查的研究就是已授權未做完：讀那份文件、對照 memo 的推翻條件、寫 memo 新版草稿與
     revised／retired 的建議（`todo recommend <n>`），再交使用者——**改 lifecycle 是 thesis mutation，仍是人工 gate、不在 drain 做**。
     文件還沒來就不做；等待期間健康審查「Thesis 到期核查」印黃燈、寫出等什麼到哪天，過期或沒掛編號才紅（2026-11-05 使用者問
     「到期 thesis 核查包含在 research drain 裡面嗎」：axt_inp 10-31 起連紅 6 天、沒有任何人做得了事，failure log #128）。
2. **`triaged_go` 線索** — 順序**只認 `engine_b.cli drain` 的輸出**。
   ⚠ 不得另建排序：`engine_b/priority.py` 是 pq1 排序的唯一權威，
   「我覺得這條比較有趣」正是它要防的東西。
3. **每檔閉環（段 5，2026-09-09 起；2026-10-07 Phase 7 Step 7.0g 收窄母體）** — 前兩段清空後、走圖之前。工單不是自己列的：
   `drain` 首行的「段5 每檔閉環」一行與 `python -m webapp status` 的「每檔閉環」段，都由
   `alpha/closure.py` 從 analyst view artifact 的 `readiness.blocker_details` 照抄（每格帶
   `absence_kind`／`settled`）。
   **母體（`closure.population_for`；每檔各自的是非題，不跨檔比較）**——深度住在層、廣度住在檔（plan 2026-10-04-001 A4）：
   - **在母體**：已持有、有 thesis（lifecycle）、現行候選（缺 X／可開；11-03 前的等回落讀成可開）、邊緣或量不到**且**供給側有座位（結構表 `supplies_to` 列）。
     邊緣判定或座位讀不到的，一律留在母體（INV-3）。
     ⚠ **研究時碰到名冊外（或還沒 materialize）的公司，判邊緣一律跑 `python -m alpha edge <代號…>`**——同一個判定與門檻，
     缺的輸入用 yfinance 補、逐欄標來源；**不得目測市值就寫「邊緣大小」**（failure log #43：冷板讀圖把分析師 16 家的雙鴻寫成邊緣）。
     讀圖、敘事、層說明裡寫「邊緣」時附上那一列的判定與來源；「邊緣無法量」照實寫缺哪一項。
   - **非倍率**（非邊緣、以上皆非）：**不寫敘事、不寫讀圖、不為了湊終局鑄 Abstention**——它的文件進層說明當在位者或客戶的證據
     （例：Dover 的 10-Q 是快接頭與板式熱交換器兩份層說明的關鍵證據）。closure-gate 逐檔列名附市值與覆蓋；每次 materialize 重算，翻回邊緣就自己回母體。
     ⚠ **不得替非倍率檔寫「不要（非邊緣）」敘事**：那是把 filter 的結果冒充研究判斷（L12）——10-05 寫的 39 份之後 0 筆改判。
     ⚠ **撤回要連續兩次判非邊緣（2026-11-01 遲滯；failure log #110）：** ⑤「非邊緣仍有敘事」與候選板「非倍率候選」只數今天與前一次
     （輸入日前一天）都判非邊緣的檔；今天才翻的列帶「非邊緣待確認——明天再看」、照敘事分組、閉環母體也留著——**不撤回**。
     心跳段 2 與 closure-gate 的「在門檻上」名單（上限 ±1 家或 ±10%）只告訴你哪幾檔會翻，不排序、不改門檻；
     回放某檔的判定序列：`python -m alpha edge <T…> --replay --from YYYY-MM-DD`。
   - **買不到的**（2026-11-03 盲點修法第 19 條；使用者 11-02「我基本上是台股+IB，IB有就有」、11-03「IB這些都可以下」）：台股走台灣券商、
     其餘 IB 能下單就算；一個市場一條規則、個別代號可例外，住 `config/execution_access.json`（判法 `identity.execution_access`）。
     買不到的只當層證據與主題組成員：**不寫個股敘事**、不進 paper lane（追蹤表照 config 自動排除、過濾行列名）。
     ⚠ IB 的 A 股走滬深港通——**寫 A 股第一份敘事前**對一次 HKEX 合資格名單（買賣皆可：`SSE_Securities.xls`／`SZSE_Securities.xls`，
     代號存成數字，先拿 600519／300750 確認讀法抓得到）；不在名單上的登記成例外（出處、查核日、重查日）、不寫敘事。
     名冊出現表上沒有的市場時 `tests/test_execution_access.py` 會紅：先問使用者買不買得到，再加一格（不得自己填「IB」讓它變綠）。
     11-03：名冊 19 個市場都買得到；26 檔 A 股 24 檔在名單上，688836.SS、688818.SS 不在（兩檔都已非倍率）。
     **閉環母體也讀它（2026-11-19 使用者「可以做」）：** 688818.SS 翻回邊緣後，閉環門與 ⑤「邊緣卻沒敘事」一直叫人寫一份規定不寫的敘事——
     候選板沒有敘事的列附 `access`（`identity.execution_access.payload`），閉環母體判 `not_buyable`（closure-gate 列「母體外·買不到」
     附理由與重查日）、⑤ 扣掉並在註記點名、心跳印「買不到不寫 N」、APP 首頁分到「不寫敘事（買不到）」。只有例外明寫買不到才退出；
     config 讀不到＝不知道、留在母體（INV-3）；已持有、有 thesis、現行候選照舊在母體；例外過了重查日照市場規則算、自己回母體。
   - **邊緣沒座位**：做一次「坐哪一層」**短檢查**——讀它自己的年報／決算的業務段與客戶段（不用供應商自述補，L8），結論三選一：
     ①**補供貨邊**（研究包走 pq2 `ra_admission`；入圖後它就在母體）②**開發中**（只有 develops 邊、還沒供貨）③**不坐任何層／在需求側**
     （只有公司對公司供貨邊、層沒開的也是這一種——閉包的座位與讀圖面板同一個判準 `is_seat_edge`；2026-11-11 failure log #159）。
     ②③寫一份 v2 敘事（候選狀態照研究結論，理由寫明是哪一種；**不押讀圖就不另立 `rides[]`**——理由那一句就是 ROADMAP Phase 7 驗收②要的說明，A9）；closure-gate 以 90 天內有沒有 v2 敘事判「查過」，到期自己回到佇列重問。
     ①的入圖包鑄號之後（focus＝這一檔），closure-gate 列成「等入圖（[n]）」、不排，⑤「邊緣卻沒敘事」也扣掉它、在註記點名
     （同一個判斷 `pending_admission_tickers`；2026-11-04 failure log #127）——go＋apply 之後它有座位、自己進母體；
     drop 了短檢查又到期（2026-10-08，failure log #51：原本只認得②③的出口，①掛 pq2 之後仍被列成可推進）。
     ⚠ ②③若寫成「缺 X」（現行候選），它就進了母體，卡點照母體的路走（例：讀圖「圖上沒有它供貨或開發的層」→ 補座位走 pq2）。
   - ⚠ **「已定價」不是分流條件**（不設門檻）：已定價寫成可開那一句脈絡——已定價時翻倍條件寫得更嚴（「現價已假設了什麼、再翻一倍需要
     那之外的什麼」），**不得寫成「不要」**（「不要」不帶到期，會讓它安靜地離開視野），也寫不出等回落（2026-11-03 起寫入端 ④⁰ 拒收；
     等回落與它的重開條件併回可開，盲點修法第 18＋16 條）。
   - **已漲到 2 倍的檔，自家三年百分位不是「不能開」的理由**（2026-11-03 盲點修法第 7 條；整體盲點審查 2026-11-01：倍率股漲過一倍，
     自家歷史百分位必然偏高——拿它擋，等於系統性地錯過還在走的贏家）：自入圖或第一次接觸起（追蹤表 paper lane 的錨點）已達 2 倍的，
     自家三年百分位只在稽核區照印、不得單獨寫成缺 X 或不要的理由；已定價那一格寫「現價已假設了什麼、再翻一倍需要那之外的什麼」，
     候選狀態照那一句的研究結論宣告。
   - **等主題組**（2026-10-08，failure log #26）：一條**新鏈**的主題等權組要在它第一份 v2 敘事之前定義（plan 7.1 ④）——順序是
     `python -m engine_b.todo add-theme-cohort --spec <file>` 鑄號 → 使用者 go → `complete-theme-cohort <n>` → 才寫第一份敘事。
     組提案還在 pq2 時，那幾檔在 closure-gate 列成「等主題組（[n]）」、不排；`alpha brief --add` 對它們的第一份敘事整筆拒收。
     **新鏈的「第一份敘事」以鏈計，不以檔計**：組提案**排除在外**的檔同樣要等——spec 的 `excluded` 每一項寫 `company_ids`
     （這一項點名的名冊公司；一家都沒有寫 `[]`），閉環與寫入端就連它們一起擋（2026-10-30，failure log #114：10-18 台玻、10-30 四家曾被列成可推進）；
     名字或代號點名的有代號名冊公司漏寫，鑄號前就拒收。
     ⚠ 機器只認得「已經鑄號的組提案」：新鏈的候選名單只寫在文件裡、沒鑄號，就擋不到——**新鏈先鑄組提案**，再進段 5。
     ⚠ 機器還擋不到的形狀：**已經有別鏈敘事**、第一次換騎到新鏈讀圖的檔（例：SOFC 鏈的高力——「寫過的重寫不擋」）。
     第一份騎新鏈讀圖的 v2 敘事（含換騎）一律等該鏈的組 go＋`complete-theme-cohort` 落地後才寫（failure log #26 第 2 次）。
   **下一檔選誰不是自由心證**——`closure.NEXT_PICK_RULE` 五條依序比：
   使用者沒有明示 defer → 產業能加一（所屬產業尚無 ready 檔）→ 有帶 substitutability 的結構邊 → 已有基期觀測 → ticker
   （2026-10-07 刪「有同期 EPS 共識」「forward EPS 為正」：理由引用的 bridge.py 在 Phase 0 已刪，而它們讓有共識的大型股排在前面）。
   ⚠ 第一條是**使用者的明示指示**（pq2 有未結案的 `deferred_at`），所以排在研究判準之前；
   它往後排、**不過濾**——藏起來會讓「沒做」與「不存在」同形。
   ⚠ 倒數第二條的成本維度**只破平手**：前面幾條的相對順序一格都沒動。
   **廣度短敘事的範圍**（邊緣、有座位、還沒有現行敘事——或它的 watch 醒了）：每檔**一份**有範圍的 v2 敘事，上限一份年報＋packet；
   先宣告賭注騎在層還是插槽；三題引用稽核區的數字；候選狀態＋有到期的 watch。**三項必查**（三個錯都是「證據在手上卻沒讀到」）：
   ①致股東報告書／經營者的話（failure log #32）②財報表頭是個體還是合併（#35）③這一層在圖上有沒有同義節點（#36：讀圖與走圖只讀其中一個 id）。
   「缺 X」的 X 若是層的問題（幾家能做、客戶為什麼選、什麼會換掉它）→ 那是**層深讀**的入口（下方），不在段 5 深挖個股。
   **可開分起始與加碼兩道門**（2026-11-03 盲點修法第 18＋16 條；使用者「Ok 做完吧」；決定紀錄 §10.3；AGENTS「候選狀態是封閉字彙」
   ——取代 10-31 的「可開要用深挖換」：十項對邊緣小公司天生答不齊，拿它擋，可開自 10-02 起每天都是 0）：
   - **起始門**（候選板每天重驗四項，破了進「前提失效」；寫入端 ⑥ 只擋寫入當下驗得到的押的層與反證——**會死嗎不在寫入端驗**，
     紅燈的可開寫得進去、隔天就落前提失效，所以寫之前自己先看稽核區那四盞燈——`python -m alpha lights <T>`，價格預設遮掉）：會死嗎不是紅（四盞燈沒有紅；四盞都灰＝驗不了，不放行）、押的那一層
     讀過且判讀不是 neither（判不出可以）、反證已寫下且有到期（`disproof[]` 至少一條；持有／可開的敘事至少一條寫成「X 未在 D 前發生」
     並標 `deadline: true`——2026-11-03 盲點修法第 10 條②：輸家常常什麼都不發，事件型反證等不到新文件就不會醒；短版 ④
     「逾期型反證 0 條的持有／可開敘事」每天點名，寫入時也提醒；只是宣告，到期照舊是重問、不自動判觸及）、
     已定價寫成一句脈絡。四項都過就宣告可開——**不必先答完深挖清單**。「研究越淺越容易可開」（SLNG，failure log #119）改由加碼條件與
     ⑤ 的計數承擔：淺的那一檔照樣可開，但「加碼條件還沒查」每天點名它，直到研究把它查完。
   - **加碼條件**＝讀到邊＋深挖清單十項，對這一檔與它押的那一層：①最新一份定期報告 ②最新一場法說或股東會逐字 ③五項必看（客戶集中度、
     毛利率／產能利用率、backlog／營收結構、稀釋、估值壓力）④讀到邊：客戶為什麼選它的變體、什麼會讓它被換掉 ⑤所押讀圖的核心前提
     （量：一時補不上；護城河：換不掉）有供應商自述以外的證據（L8）。spec 的 `depth_check` 逐項寫四種之一：引用（答案在那份文件；開頭限
     `CITATION_PREFIXES`——`library/raw/…`、`library/private/…`、`sr_…`、`graph:`、`engine_c:`、`alpha://`、`thesis/`、網址）、
     「不適用：理由」、「加碼條件：c<n>」（查過、現有文件答不了——寫成同一份 `confirm[]` 第 n 條，各自鑄 watch，寫入端驗得到），
     還沒查的寫「缺：…」（鍵見 `alpha/narrative/depth_check.py`）；「待查」「看過了」這類字契約拒收（2026-11-04 R2：不付證據就不算查過）。
     **寫成加碼條件的那一項，答案若可能在使用者手上的文件**（券商報告、法說 memo、客戶簡報——AGENTS「答不出就寫成加碼條件並向使用者要文件」）：
     同一輪鑄 `source_trace_review`（向你要文件那一區），寫明文件、為什麼、去哪拿；只等公開 filing 的不必要。
     清單存進敘事；`alpha brief --add` 宣告可開時印還沒查幾項、取代上一版而上一版查過的項目沒抄時點名掉了哪幾項（都只印、不擋）——
     **重寫時把還成立的項目抄過來**，否則 ⑤ 會把那一檔數回去。
   - **⑤「加碼條件還沒查 N 檔」由研究 session 歸零，不是使用者**（2026-11-03 使用者問「那系統會叫我去深挖嗎？還是得靠我自主？」）：
     可開與已持有、清單還有「缺」或沒有清單的檔，逐項查完寫新的一版（判斷不變也要寫——清單就是讀過的收據）。加碼條件的 watch 只會被
     **新**文件叫醒；答案若在已經存在的年報、法說裡，不查就永遠是缺。使用者只在要決定（可開三選一、加碼條件達成要不要加）與要文件時被叫。
   - **完整重讀＝清單之外的五項回掃**（2026-11-09 使用者「照你推薦 直接做吧」；要的結果是「個股頁『問 Claude』那段提示，可開每一檔
     都貼一次跑完」——先答提示的 ①②③，再把建議做完）。十項全查完、⑤ 是 0 的 AXTI 仍漏了五件事（研究日誌第二十四節），所以清單之外
     另走這五項，**先層、後騎它的檔**（層換版時騎它的敘事照反證的 48 小時動作一起換騎）：
     (1) **反證回掃**：讀圖與敘事的每一條反證，拿已經在手上的文件（`library/raw`、圖上引用、這一輪新抓的）跑一次——寫下時就已成立的，
     照它的 48 小時動作做，不等 watch（failure log #139）；改寫反證時再跑一次。
     (2) **非 EDGAR 一手**：這一檔與同層供給側同業的公告、調研紀錄、法說——A 股巨潮公告與「调研」欄、日本 TDnet／EDINET、
     台灣公開資訊觀測站、歐洲 MFN 與公司 IR；它們沒有 producer，watch 不會替它們醒（#138）——存了節錄當場跑
     `python -m engine_b.event_watch raw-waits <檔>`，列那一家叫不醒的等待（source-trace §5）。⚠ 巨潮「调研」欄（`tabName=relation`）
     **只收深交所**：上交所（600／601／603／605／688）的問答在上證 e 互動（sns.sseinfo.com）與上證路演中心（roadshow.sseinfo.com，
     業績說明會文字紀錄），巨潮查到 0 筆不等於沒有調研（2026-11-09 實測，failure log #145）；拿得到的兩條：e 互動「公司动态」
     type=30 的投資者關係活動記錄表 docx、路演中心公開問答端點（活動 id 要線性掃、間隔 3 秒；參數見 #166）。只在公司 IR 網站的也要翻：美國公司沒交
     8-K 的新聞稿、日本的決算說明資料與質疑應答（E-IR，不在 TDnet）——harvest 只登記 Sivers 一家的新聞頁（#147）。
     敘事寫「第一次具名／只有／沒有第三方／沒有買方一手」這類缺席主張之前：查 `config/publishers.json` corroborates=true 的研究機構
     公開新聞稿、EDGAR 全文搜尋的時間窗回到上一版或一年前、買方查不到就查它的前身（#149：TrendForce 06-03 早已具名聯亞、華星光）。
     台股近兩年辦過現增或可轉債的，產能利用率、稀釋與擴產先翻電子書公開說明書（`t57sb01` mtype=B 的「設備產能利用率」
     「資金運用計畫」）——年報與季報不寫；沒翻就寫成「沒有揭露」或把募資寫成全拿去擴產（#167：3234、8074）。
     換版與同日重述也算（12-02 上詮重述兩次沒翻，同日普查再 5 檔）；那份 PDF 的字型常把「率」「利」寫成相容表意字，先 NFKC 再搜。
     (3) **錯的訊號逐條對反證**：敘事「必須為真」格寫的每一條錯的訊號，標出對到 `disproof[]` 哪一條（或讀圖第幾條）；
     對不到的補一條（有日期的寫逾期型），或寫為什麼不補（#140：「通美融資沒能交割」只寫在格子裡，到期那天沒有東西會醒）。
     寫法固定（2026-11-10 起寫入端核）：段落以「錯的訊號…：」起頭、條目用「；」分、每條後面寫「（第 N 條）」——N＝`disproof[]`
     的順序、從 1 起算；讀圖自己的反證寫「讀圖第 N 條」或用 `link_source_ref` 連進 `disproof[]`。編號指不到拒收（⑭），
     沒標的條目照列在寫入收據（只印）。
     反證與加碼條件講量時寫金額（占比×營收），不寫占比——占比會被別的產品線帶著走，字面成立而意圖沒成立（#146：4971.TWO、
     4991.TWO、AMKR）；非用占比不可就寫明分母。
     (4) **數字重算**：敘事裡每一個倍數、比例、日期，對稽核區或原文重算；價格寫明哪一天收盤（#137）。只改字面值走 `restates`。
     (5) **私有券商報告**：`grep -rl` 公司名與代號掃 `library/private/broker_reports/`（Grep 工具預設略過私有區，#141）；
     有相反的線索就去找一手——券商只指路、不當證據（L8），內容不進會 push 的檔。
     (6) **量級（選填格 `magnitude`，2026-11-18 使用者「量獨立一個」）**：四段住同一格、不分寫在必須為真與已定價——①成長拆解（量／價／
     組合各占多少）②量的天花板（基期 × 產能倍數 × 單價變化 × 稼動率，缺就寫「無法量：缺哪個輸入」，寫明是哪一季的跑速）③供給時鐘（別家
     新產能何時開出、買方長約鎖到哪一年）④兩因子並排（天花板倍數｜`{own_history_pctile}`，**不相乘、不換算價格**，`{price}` 寫入端拒收）。
     算得出天花板的登一條加碼條件、下一次財報後到期；偵探核過的線索寫進②③（`skills/detective`）。目前寫的是 11-17 試點三檔
     （AXTI、3081.TWO、AEHR），擴到其他可開另議——沒寫的照讀、首屏那一塊印「還沒寫」。
     每檔收尾照提示的 ①②③ 回答，加上這一輪做了什麼（新節錄、換版、鑄號）；批次指令照 Step 6。
   **深挖佇列不排序，跟著離錢的距離走**：⑤「加碼條件還沒查」的可開與已持有、持股的反證醒來——先後看觸發時間與使用者點名
   （AGENTS：研究優先序不由分數）。缺 X、不要、無敘事維持廣度。深挖時把清單上的「缺：…」拿去查使用者追蹤帳號的 lead
   （SNS 當洞的答案來源，不當選股器——「正面看法」過不了 L14 的三個免 outcome 測試；查到才算這條路的第一個案例，記 failure log）。
   ⚠ 首屏敘事與故事**不寫燈色、不寫收盤價與漲幅**（2026-10-31，failure log #120）：燈每天重算、首屏另有一行——寫「現金跑道紅燈」，
   燈一變就錯（寫入端拒收）；價格只用文字描述方向（9-30 使用者定案首屏不放價格報酬；寫了收盤價寫入端會提示）。
   **只改字面值的換版要寫 `restates`**（failure log #121）：判斷日的鍵含已定價那一格原文（11-03 前的等回落另含理由），只改字（燈色、價格、
   日期標記）也會把判斷日歸零、可開待你選的「判斷日以來」跟著重算——spec 寫 `"restates": "<被重述的那一版 brief_id>"`，判斷日與正文版就
   沿用那一版（寫入端核對同一條鏈、候選狀態與 answers 沒變）。判斷真的變了就不寫。
   **逐句核對**（2026-11-12 使用者「先修吧」；事實抽樣① 11 份 8 份有句子和它引用的一手不符——把引用收窄或放寬一格、
   日期錯、數字過精）：敘事與故事**寫入之前**跑 `python -m alpha brief-check <T> --spec <spec.json> [--story-spec <story.json>]`，
   **每一句**都跟它列出的原文行並排讀，不只看帶旗標的句子——主詞收窄（「多數相關業者」寫成「主要半導體廠多數」）字面上每個詞都對得到，
   機器看不出來；旗標是要先看的句子、不是判定（L18）。對不上就改字，或改寫成推論口氣（敘事寫「讀圖推一步」；故事拒收「推一步」、
寫「看來」）、或刪掉；故事還有兩條常撞的拒收：相對年份（「去年」寫成絕對年份）、候選理由超過 80 字。只對到文件日期的月份
   （「8 月簽了」而原文只說 8 月的法說宣布）改寫成文件的動作。**寫入之後**跑
   `python -m alpha brief-check <T> --record --changed <K> --note "<一句>"`（K＝這次核對改了幾句，含寫入前在草稿裡改的）；
   一字沒改的句子下一版沿用、只核換過的。⑤「敘事還沒逐句核對」由研究 session 歸零：`python -m alpha brief-check --gaps` 列檔，
   順序已持有 → 可開 → 缺 X → 不要；有錯就重述改字（`restates`，判斷不變）＋故事改字，再 `--record`——判斷要變就照常換版。
   **事實句錨點**（2026-11-13 使用者「照你推薦做吧」；plan 2026-11-13-001；failure log #163——猜行的命中率約 13%）：寫入（敘事＋故事）
   之後、`--record` 之前，每一句**事實句**（有數字、引號、英文名稱，或說某份文件寫了什麼；何時格與條件句除外，賭注句「翻倍要」
   最後那句「哪份文件看得到」也除外——同一句有基期或門檻數字的照舊算，failure log #180）綁一段逐字原文：
   `python -m alpha brief-anchor <T> --draft --format json > a.json` 列還沒錨點的句子與候選行（候選行是猜的、只是起點）→ 讀原文，
   每項填 `ref`（一手：`library/raw/…` 或 `graph://source/…`；講我們自己的句子綁自家，見下；節錄檔的 NOTE、改寫、筆記不收）與 `quote`（撐這一句的那一段，逐字照抄、
   原文是簡體就照簡體）→ 同一個事實撐好幾句就把那幾句都放進同一項的 `sentences`（只寫一處）→ 比例、成長率這種自己算的數寫
   `derive`（`{"op": "share", "of": ["79%", "87%"], "shown": "…"}`，`of` 照原文寫法、`shown` 照句子寫法）→
   `python -m alpha brief-anchor <T> --spec a.json --dry-run` 過了再去掉 `--dry-run` → `brief-check <T>` 的「錨點比對」一段每個旗標
   都讀：主詞收窄、保留語氣被拿掉、分數與比例算不回原文，照「逐句核對」的規則改字或換版（改過的句子指紋變了，要重綁）。
   **講我們自己的句子綁自家**（2026-11-13 使用者「自家句 A」）：我們的判斷與讀圖結論、圖上幾家與哪天入圖、估值脈絡、「量不到」、
   邊緣門檻——一手原文撐不了它們，`ref` 寫讀圖 id（`sr_…`，`quote` 逐字抄那份讀圖的文字，判讀文字也收）或 authority
   （`alpha://three_questions/…`、`alpha://edge/<T>`、`engine_c://…`，要是這一檔自己的；`quote` 寫這句哪幾個數靠它、照句子的寫法，
   例「2026-10-20 第 77 百分位（三題稽核區，寫入那天的值）」——沒寫進去的數照樣標）。`brief-check` 分開數「一手 X、自家 Y」。
   **一手事實不綁自家**：經讀圖轉述的一手事實（別家的擴產、出貨、功率）追到讀圖引用的那份一手再綁；本機沒有那份一手原文就讓比對
   標出來、補節錄或改字，不拿讀圖的轉述頂替。數字來自 Engine C／三題的（分部營收占比、年增）優先用 placeholder 由 authority 填，
   或把那份申報的表節錄進 `library/raw` 再綁（比例用 `derive` 算）——不手寫成「約四分之三」；寫入那天的值（「寫這句的 10-20 是第 77
   百分位」）照寫、綁 authority。
   ⑤「事實句還沒錨點」只管已持有與宣告可開（含前提失效），其餘狀態換版時才補；一手與自家都算綁了；只印、不擋寫入。
   **缺 X 三分法**（2026-10-30 使用者「好 可以」；failure log #117；ROADMAP「缺 X 三分法與文件請求上限」）：每一檔缺 X 寫敘事時
   `candidate_state.missing_kind` 必答三選一——`filing`（X 會在下一份公開文件出現：等事件，watch 的 until 寫那一天）、
   `layer`（X 是層的問題：層深讀的入口，上一行）、`user_document`（X 可能寫在使用者拿得到的券商報告／法說 memo 裡）。
   第三種照 source-trace「向使用者要文件」鑄請求（鑄之前先跑 `python -m sourcing.private_docs <T>`——私有區有點名它的頁就先讀；
   park 時 `trace_requires_user=true`），lead refs **必填**
   `trace_review_company`（co:*）、`trace_review_channel`（元大／凱基／嘉信／IB）、`trace_review_search`、`trace_review_window`、
   `trace_review_flips_state`（拿到就能翻成可開／不要＝true）——狀態塊的「已開口」與 ③b 的分組行讀這幾欄，沒填的印「未標」。
   **同時開著的請求上限 K=5**（`todo.DOCUMENT_REQUEST_DISPLAY_LIMIT`；注意力預算，程式只印不擋，由本 skill 執行）：
   額度滿了就只標 `user_document`、不鑄，等額度；先開「拿到就能翻候選狀態」的，再按滯留天數。
   狀態塊印「缺 X N（已開口 M｜可拿未開口 K｜未分 U）」——未分＝舊敘事沒寫三分，重寫時補；0 也印。
   **深度優先**：第 N 檔未到終局不開第 N+1 檔，除非它卡在 pq2 或世界。終局三種：ready／
   剩餘 blocker 全部 settled／全部掛在 pq2 編號上。每一格的路（判準機械，見 `alpha/absence.py`）：
   - `not_yet_recorded`／`upstream_unavailable` 的基期實績、指引 → 抓一手財報寫 mechanical 觀測（不碰 gate）
   - ⚠ **2026-09-22（Phase 0）：營運假設、倍數、horizon 這三格隨估值鏈退役**（ROADMAP Phase 0／G3）。
     判斷檔仍寫 ledger（敘事、短評、反證），evidence_refs 必須解析得到；**不再有校準倍數與折溢價主張**。
   - 客戶端承諾、獨立來源 → source-trace，可能結成 RA packet（入圖仍是 pq2）
   - `provider_missing` → 換來源，否則提案 Abstention（pq2，因為它把這格從工單上拿掉）
   - ⚠ **2026-09-22（Phase 0）：虧損檔選估值方法（`ev_to_sales` vs 本益比）那一條退役**
     ——整個估值層不再存在。`Abstention` 保留它自己那件事：**宣告這一格不用再做**（→`settled`），
     它是 append-only 紀錄，不是呈現層的標籤。
   - 判讀型 Engine C 觀測（backlog、客戶集中）→ 打包觀測提案（pq2）；同類缺口跨多檔就打包成一批
   - ⚠ **2026-09-30（Phase 3 Step 3.7）：讀圖面板升核心。** `readings=not_yet_recorded`（這家公司坐的層與插槽都還
     沒有讀圖）的下一步是**寫那一層或插槽的讀圖**——強模型、研究：`python -m query.structure <node> --quotes` →
     `python -m alpha structure-reading <node> --add spec.json`（兩半各至少一段引用）；那一層若已由走圖第 1 型
     （薄層沒人讀）排入，就在那裡一起做，不重複開題。坐在哪幾個節點見個股頁讀圖面板的 `seats`。
     **判 neither（換得掉）也要付證據**（2026-11-03 盲點修法第 12 條）：至少一段引用標 `basis`——`buyer_fact`（買方的一手寫明
     向不只一家買、或換過家）／`buyer_policy`（買方明文的雙源或多源）／`third_party`／`media`；供應商自述不算（收緊、不是放寬 L8）。
     拿不出就寫 `undecided` 並說缺哪一格——寫入端拒收沒有 basis 的 neither。
     **不得為了讓閉環收斂把讀圖缺席標成 settled**——「刻意不主張」只能來自 Abstention 紀錄（它是研究結論，要寫得出理由）。
     `readings=upstream_unavailable` 有兩種，看理由句（產生端寫明）：「圖上沒有它供貨或開發的層或插槽」＝先補圖的供貨／開發邊（入圖走 pq2 `ra_admission`），或判定它在需求側（寫進敘事）；「這次沒讀到圖或讀圖 ledger」＝先修取數。兩者都不是去寫讀圖。
     `readings=review_required`（讀圖 stale，readiness 只帶 flag）→ 走圖第 4 型重讀，不在段 5 處理。
   每消一格 `python -m webapp materialize <TICKER>` 一次，讓下一格的判斷讀到新狀態。
   **層深讀的入口**（S4 層說明＋層讀圖；研究火力的主產品——一份層說明同時改坐在那一層的每一檔）：節點命中任一條就可以開——
   走圖第 1／2 型、F48「下一層 0 條」、**有任何一份敘事的「缺 X」指向這一層**（只看有沒有、不數幾份——數了就變回分數）、
   讀圖過期（第 4 型）、層主張的 watch 醒、使用者點名。**它們之間不排序**：先後只看觸發或 lead 的時間與使用者點名（G2）。
   讀完回頭改坐在這一層的每一頁被影響的那一格，「不要」的頁也要看（InP 磊晶那一份就是這樣改了 4 份敘事）。
4. **走圖：圖上該去研究的洞**（段 key `graph_holes`；2026-09-26 Phase 2 Step 2.6 起取代原「3.5 結構讀圖過期」與
   「4 圖的覆蓋缺口」兩段）——只有前面各段清空後才做。清單不是自己列的：
   ```powershell
   & '.venv\Scripts\python.exe' -m query.graph_walk            # 九型各自「命中／母體」＋每筆的問句（--json 給機器）
   ```
   ⚠ **走圖不排序、不打分**：九型的順序是閱讀順序，型別內按節點 id（lead 按首見時間）——**不是先後名次**。
   沒有「最該研究的洞」；挑哪一筆由 lead 時間與使用者點名決定（`AGENTS.md`「不得輸出跨檔全序」）。
   每一筆命中都附下一個研究動作；各型的做法：

   - **①薄層沒人讀**（`thin_layer_unread`）：`python -m query.structure <node> --quotes` → 寫讀圖
     （`python -m alpha structure-reading <node> --add spec.json`；兩半各至少一段引用，A2）。這是
     「集中需求灌進薄層」的研究入口；「只有 1–3 家」是問句母體，**不是瓶頸性證據**（量到的是我們讀了誰的文件）。
   - **②獨家且自報**（`sole_supplier_self_reported`；2026-10-01 Phase 4 Step 4.5 起有記憶與終局）：
     命中旁印 `open_lead`（已經有人在追的 lead）與 `reading`（過期的層讀圖）——**有 `open_lead` 就接著那一則做，
     不重鑄**；已有現行層讀圖的節點本來就不會命中。**研究啟動的那一刻**才鑄 lead（不是每一筆命中都鑄；
     沒有任何無人值守步驟會鑄它）：
     ```powershell
     & '.venv\Scripts\python.exe' -m engine_b.cli register --source graph_walk:sole_supplier_self_reported --url "graph-walk://sole_supplier_self_reported/<node>" --title "<人寫的研究問句>"
     & '.venv\Scripts\python.exe' -m engine_b.cli annotate <lead_id> --ref graph_walk_subject=<node> --ref graph_walk_as_of=<graph_walk artifact 的 generated_at>
     & '.venv\Scripts\python.exe' -m engine_b.cli triage <lead_id> --go --tier 4 --reason "<為什麼現在追>" --content-type structural_fact --decision-impact structure_change --classified-by interactive:graph_walk
     ```
     `--url` 有真實文件就用真實 URL；用合成 URL 時 `published_at` 留空（不編日期，INV-6）。`--classified-by` 讓心跳的
     「分類層上次成功」不把它算成分類層跑過（另印「互動 triage N 則」）。**不是走圖命中**、而是使用者點名或 plan 指定
     題目起的互動研究，鑄號時來源寫 `directed:<出處>`、`--classified-by interactive:directed`（量測要分得出「走圖的產出」
     與「點名的產出」，不要借用 `interactive:graph_walk`）。接著以 lead-intake／source-trace 追源
     （source-trace「輸入是層／節點時」那一節）。**終局只有三種**（不加 trace_status 字彙）：
     ① 找到第二家供應商或客戶端／第三方印證 → 研究包走 pq2 `ra_admission`，核准後經 `scripts/apply_ra_admission.py`
     入圖（lead 終局 `applied`）；
     ② 公開的層文件找不到、或只有付費 → `advance <lead_id> parked --ref trace_status=awaiting_named_disclosure
     --ref "trace_trigger_entities=co:x;co:y"`（該層的客戶或供應商，分號分隔；`advance` 會自動建追源 watch，到期由
     `watch_expired` 計數現形），
     或 `--ref trace_status=not_pursued --ref parked_reason=…`（附理由）；
     ③ 圖上已經多了第二家（別的研究入圖了）→ 命中自己消失；lead 若仍 open，在這一段以 `not_pursued`
     收掉，理由寫「已由入圖消解：<那條邊>」。
   - **③供給側未填**：source-trace 找客戶端或第三方一手（source-trace「輸入是層／節點時」那一節）；補 `substitutability`
     或第二家供應商的研究包入圖仍走 pq2 `ra_admission`。
   - **④讀圖該重讀**（`reading_stale`；原段 3.5）：重跑 `python -m query.structure <node>`（插槽加 `--unit socket`）→
     重讀五個角度 → `alpha structure-reading <node> --add`（帶 `supersedes_id`）。
     ⚠ **只做 `stale`／`expired`**：`stale_low`（只有 evidence 等級變）刻意不進——恆亮＝零鑑別力（L14-4）。
     ⚠ 「客戶出新文件叫醒的重讀」不在這一型，在段 `fired_reading_reread`（同一件事不算兩次）。
     **層說明的命中**（`kind=layer_note`；2026-11-03 個股頁 S6a）：理由只有圖與時間兩種——「整份重讀日已過」或
     「圖上有新邊、層說明沒讀過」（命中列的 `new_edges[]` 帶邊與它的文件）。讀那份文件、改受影響的段 → 換版
     `python -m alpha layer-note <node> --add spec.json`（帶 `supersedes_id`）；換版後寫成時間晚於那條邊、或那份文件進了出處，
     命中就自己滅——**不要為了滅燈換一個字不改的版**，讀過沒有要改的就在換版的段裡寫明讀了什麼。主張到期／觸及／沒盯是 watch 那一側，
     不在這一型（短版 ⑤「層說明該重讀」照舊是兩側的聯集）。
     ⚠ **變化若被標成 `disproof_trigger`**（反向路徑新增），那是**既有 disproof 的觸發**：
     依 L7 要在 48 小時內處置。但 **thesis 要不要改是四個人工 gate 之一**——鑄成 `thesis_mutation` 型 pq2 編號，**不要自己改 thesis**。
     「供給側多一家」2026-10-21 起不再是機械觸發（批次二 E11，failure log #68）：家數會隨我們多讀一份文件單調上升——
     它仍讓讀圖該重讀，讀到真的新進者照讀圖反證處置。**讀圖反證寫新增產能或新進者的一手**（擴產公告、首次量產），
     不寫「圖上第 N 家」。寫「新進」的那一條，`entities` 要把圖上 develops 這一層的公司也列進去——語意 watch 靠 entities 比對文件主詞，
     沒列的那家自己公告量產，這一條不會醒；寫入收據會點名漏了誰（2026-11-10，failure log #143；CW DFB 漏了環宇，只印、不擋）。
   - **⑤lead 點名不在圖**：onboard 評估（`skills/company-onboard`）。「另有 N 個名字 registry 解析不到」是
     **ID 沒解析對**，不是圖中無此公司（INV-1）——先修 registry 解析，不是 onboard。
     ticker 用 lead 關聯的同一條規則解析（`$SIVE`→`SIVE.ST`，2026-09-29 起）；「去掉後綴對到多家」另列候選、
     不解析——那要人看原文決定是哪一家，不是 registry 缺。
   - **⑥供貨走不到錨**：補需求鏈（誰買它的產出），或確認它不屬本題材（寫進 lead／報告，不要默默略過）。
   - **⑦沒人供應**／**⑧建模待補**／**⑨重複節點**（原覆蓋缺口與重複節點兩題）：**⑦之前先看⑨**——
     重複節點正是⑦的誤報來源：一個已經有供應商的東西被攤成兩個節點之後，其中孤立的那一個看起來像空白
     （`config/entity_aliases.json` 的 `_readme` 逐字記過這個後果）。逐字對照看走圖第 9 型——
     `python -m query.graph_walk` 對每一對印兩端各自的逐字，registry 的 note 也照抄在旁邊
     （原 `query.duplicate_nodes` 的 CLI 已於 2026-09-29 退役）；**只做 `unmentioned`**（registry 的 note 提過的先讀 note——
     「刻意不併」與「留待研究判斷」長得一模一樣，機械分不出來，要人讀）。判定「是同一個」是研究判斷，
     合併走 pq2 `ra_admission`；**判斷依據是兩端各自的逐字，不是 id 與 name**（L18）。
     ⑦的孤立節點（連一條邊都沒有）下一步是**先確認它該掛在 stack 哪一層**，不是「誰供應它」；
     `prod:` 前綴的 0 家節點是抽取副產品，只計數、不是題目。
     ⑧的下一步是補邊（入圖走 pq2），不是重新研究。

---

## Step 1.5 — ~~寫 assessment 之前先查該軸接受什麼~~（2026-09-22 退役）

原本這一步跑 `decision_lab references <cohort_id>`，查每個信心軸接受哪些 authority
（`financial_resilience` 只吃 `engine_c_financial`／`engine_c_manual`、`valuation_payoff` 只吃
`engine_c_valuation`／`fx`／`market`…），並分辨「引用對不上」與「證據不足」這兩種完全不同的失敗。

**五軸、Coverage 分數與 assessment JSON 整組在 Phase 0 退役**（ROADMAP Phase 0／G12）。
**那條判準本身沒有退役，只是換了主詞**：寫任何判斷時，`evidence_refs` 必須解析得到，
而「我找不到」與「它不存在」是兩個 claim（L11-5）。今天檢查它的地方是敘事 ledger 自己的
ref 解析，不是一支前置查詢命令。

## Step 2 — 每一條的終局只有兩種，沒有第三種

| 終局 | 條件 | 動作 |
|---|---|---|
| **產出入圖包** | 有可核准的 graph delta | `prepare_research_action.py --dry-run`（看入圖副作用；不寫、不鑄號）→ 乾淨再正式 `prepare_research_action.py`（只跑一次）→ `advance action_prepared` → 取得 pq2 編號 → `todo recommend` 帶 `--judgment "<要你判斷的一句>"` 或 `--mechanical` → `python -m engine_b.admission_audit status`：抽中就照下面「入圖包抽查」做 |
| **產出 onboard 包** | 標的不在 registry，但四維初判（瓶頸地位／需求錨／客戶端資本承諾／純度）值得入圖 | 打包 registry 條目＋首批 extraction＋L8 來源清單成 ra_admission packet 取號（`AGENTS.md`「Onboard 也走 pq2」）——**不要 park 成開放式 scope 問題** |
| **誠實 park** | 追源未果／被一手否定／只屬 Engine C 時變觀測／沒有唯一 focus／四維初判不過 | `advance parked` ＋ 完整 trace refs |

**onboard 包與 park 的分界是四維初判，不是「要不要多問使用者」。** 2026-09-01 實測：ESMT、
Samsung 兩例都 park 成 scope 問題丟回給使用者，但契約早就允許發現方直接打包取號——
使用者的核准介面是編號＋`go`，開放式問題反而是介面失敗。初判不過（如 ESMT 無客戶端
資本承諾）就誠實 park 並寫明哪一維不過；初判過就打包，讓使用者對 exact packet 決定。

**不得為了讓每條都有產出而製造空 Research Action。** park 必須附
`parked_reason`、`trace_status`（封閉字彙）、`trace_next_trigger`、`trace_requires_user`。
**`trace_next_trigger` 要寫出等誰的什麼文件**（「AXT 下一份 10-Q」，不是「同標的後續揭露」）：沒有明示 `trace_trigger_entities` 時，
watch 等的就是這句點名的已登記公司（2026-10-08）；沒點名任何一家就只會在日子到時叫醒一次。沒有要等的寫「無；<理由>」。
被排回的 lead（drain 清單印「↩ 上一輪：…」）重新停放時要把 `trace_status` 換成不同的值，得加 `--replace-trace-status`。
**處理或停放一條 lead 之前先跑影響對照**（2026-10-21 雷達精進 C4）：`python -m engine_b.impact --lead <lead_id>`——它列出這則碰到的
敘事（哪一格）、讀圖、在盯條件。`parked_reason` 要**逐條處置對照列出的在盯條件**：寫出 watch id（`ew_0762` 簡寫可）與
「不相關（為什麼）／等一手（等誰）／已處理（改了哪份讀圖或敘事）」。沒寫到的會出現在心跳段 3「停放未處置對照 N 筆」，處置完才歸零。
事發：NVHBM（2026-10-18）停放時寫「圖上沒有讀圖可接」，其實 HBM 讀圖缺的兩格與反證 ew_0762／ew_0763 正是它碰到的。

⚠ **2026-09-22（Phase 0）：工單（decision gap）原本的第三種終局「研究完成後重新評估、
以新 decision receipt 結案」已退役**（ROADMAP Phase 0／G12）。終局回到兩種：packet 或誠實 park。

### 入圖包的第一行與抽查（2026-11-03 起；盲點修法第 20 條，使用者 11-02「我很相信你的建議，你該怎麼替我把關?」）

**第一行只寫要你判斷的一句。** 鑄號後寫建議時一併寫：包裡有「這算不算」（自述的份額算不算依賴、兩個名字是不是同一家、
媒體轉述算不算第三方）就寫成一句 `--judgment`；包裡全是逐字、結構化數字、指得出位置的事實就標 `--mechanical`。
入圖包不寫會被拒收；寫不出那一句，多半是包還沒想清楚。短版 ③、心跳段 3、`todo list` 都把它印在主詞下第一行。

**抽查**（比例與加密規則住 ARCHITECTURE §4「入圖包把關」）：
1. 鑄號後跑 `python -m engine_b.admission_audit status`；新號是 `sampled_unreviewed` 就在同一段核完——⑤「入圖包抽中待核」
   收尾要歸零。使用者已 drop 的不必核。
2. **乾淨 context 的唯讀 reviewer**（Agent 工具開子代理；使用者 11-02 常規 opt-in，**只涵蓋抽中的包**——沒抽中的包要 reviewer
   是另一次委派，要使用者逐次 opt-in）。提示必寫：只讀（不寫任何檔、不跑 prepare／apply／todo／event_watch 的寫入命令、
   不 commit／push、不核准）；**對外請求不帶使用者 email，SEC 用 repo 預設 UA**；從頭核 packet（`library/private/research_actions/<ra_id>.json`
   的 payload 與決策區塊）對照每個來源的原文：①逐字引文真的在來源裡、具體型號與公司名逐字出現（L6）②`published_at`
   不是抓取日（L11-5）③L8：多文件入圖至少 3 個不同 `origin_entity`、`sole_source` 有客戶端或第三方印證、同一供應商自稱的標 weak
   ④主詞方向（誰供給誰）與 quote 一致 ⑤圖影響數字與 payload 一致 ⑥第一行那一句是不是真的是包裡要判斷的事，標「純機械」的包裡
   有沒有藏著「這算不算」。回 review packet：乾淨／有缺陷＋缺陷逐條（每條指得出 packet 哪一段、哪個來源）。
3. 記帳：`python -m engine_b.admission_audit record <n> --found-by 抽查 --verdict 乾淨|有缺陷 [--defect "…"]… --note "<核了什麼／怎麼處理>"`。
4. 有缺陷：還沒 go 的走 `prepare --supersedes` 出新版（新編號）並在收尾說明；已入圖的走更正走廊、failure log 記一筆。都不改 gate。
5. **任何時候**發現入圖包有錯（不限抽中、不限本段）：`record <n> --found-by 事後 …`——這是計數器「事後抓到包內缺陷」的來源；
   當月有缺陷而使用者一次都沒偏離建議，下個月自動加密成每 5 包抽 1。

---

## Step 3 — 撞到這些就停下來，不自行放寬

**硬 gate（永遠不自動）：**

- **入圖**（Research Action apply）——包含隨之而來的 registry 增列
- **Engine C 寫入**（manual observation ledger）
- **thesis revise／retire**
- **live choice／fill**
- **decompose 選題**——`system-decompose` 明訂系統由使用者指定，排程不得自行挑題
- **付費取得**（訂閱、報告購買）——必須另列 exact 金額與方案

**這些不是停止，是繼續：** 產出入圖包、park 線索、跑工單、註冊新研究題目、
確定性維護（fired watch 重排、pq2 型翻醒）。撞到硬 gate 時，把該項掛成 pq2 編號後
**接著做下一條**，不要停下來等。

**真正該停下來問的只有一種：需要使用者做 scope 決定**（例：「要不要把記憶體軸擴到
Samsung／SKH 側」）。這種問題 park 成 pq2 並繼續下一條，收尾時一起問。

---

## Step 4 — 研究紀律（本 skill 最容易鬆手的地方）

1. **搜尋摘要不是一手。** 2026-08-31 實測：搜尋引擎對晶界擴散那題給出「Dy 用量降 40–70%」
   「日系廠採用率 15–25%」「Tb₂Fe₁₄B 22T」三組具體數字，抓原文後**該文一個數字都沒有**——
   全是跨來源合成。**任何要入圖的數字必須來自實際抓到的原文**（L11 第 3 點）。
2. **方向與結論一致的來源最該起疑。** 尤其是市場研究公司的行銷頁與零件經銷商的部落格。
3. **互惠交易不是客戶資本承諾。** 雙方互為對方客戶（A 買 B 的零件、B 買 A 的成品）且
   無股權／預付款時，`payment_direction` 判 `unclear`，不判 `customer_to_supplier`。
   這是 POET「以認股權證換訂單」的推廣。
4. **誠實的否定結果是產出，不是失敗。** 補完 `sub` 發現只有 2 或 3、產業組因此仍是空的——
   那就是答案。**不得為了讓產業組長出來而灌高數值**（L14：未經量測的機制不得享有默認信任，
   而憑空的數值連機制都不是）。
5. **`n.attributes` 是覆寫不是合併。** 宣告既有節點時必須帶回它現有的 attributes，
   否則會靜默抹掉（實測差點抹掉 `co:tsmc` 的 ticker）。
6. **派工給子代理（workflow／Agent）時，共用提示第一段必須寫：「任何對外 HTTP 請求的 User-Agent、header、URL、payload
   不得帶使用者 email 或姓名；SEC 用 repo 預設 UA `StockBotv2 research (contact via repo owner)`，被擋就換來源」**，
   跑完掃子代理的 tool_use 輸入確認使用者 email 出現 0 次。子代理會為了滿足 SEC「UA 要可聯絡」自己去情境裡拿 email——
   failure log #95：2026-10-20 一位、2026-10-22 四位（派工提示漏了這句，十餘次請求，沒有一位自己回報）。
   共用提示同一段也寫：「讀燈用 `python -m alpha lights <T…>`、讀敘事全文用 `python -m alpha brief <T> --show`——
   不要自己 dump 三題、不要開 `library/private/app/` 的物化檔或敘事 jsonl（都帶價格）；要看價格先問主 session」
   （failure log #152：11-10 一輪子代理經由這幾個出口被動看到價格 4 次）。

---

## Step 5 — 停止條件（機器查得出來）

**「做完」＝閉包，不是「佇列空」（2026-09-01 使用者定案）。** 事發：skill 上線首日，
執行者在 `triaged_go=0`＋工單清空時就收工睡覺，而第三段（當時叫覆蓋缺口，今為走圖）還有 15 個 🔴、
外加一批已具名未初判的 onboard 候選——**那些全是不需要使用者核准的研究**。
使用者原話：「不是說需要我核准就停，你可以去做其他不需要我核准的研究。」
「等核准的東西堆著」從來不是停止條件；authority gate 擋的是**入圖**，不是**研究**。

閉包的定義：**工作集合裡每一項都到達三種終局之一**——
①packet 已備（取得 pq2 編號等核准）；②誠實 park（帶 trace_status＋trigger）；
③已排入 pq1 佇列（留給 budget 化的排程輪）。工作集合＝前兩段佇列＋**走圖九型的每一筆命中**
（段 4；含原本的 🔴／🟡 缺口、沒人提過的重複節點候選、該重讀的結構讀圖）＋一手文件已具名、
但尚未做四維初判的 onboard 候選。

**這回答「會不會停不下來」：工作集合是有限清單，每項有終局，閉包必然可達**——
不需要靠 loop 間隔或使用者插話來煞車。會讓它看起來無限的只有兩件事：
新 harvest（一天一批，有界）與 decompose 開新題（選題權在使用者，不會自己長）。

```powershell
& '.venv\Scripts\python.exe' -m engine_b.event_watch counters   # fired_unconsumed 只剩假設對照型（lead 型與 pq2 型為 0）
& '.venv\Scripts\python.exe' -m engine_b.todo standing-go       # 候選 0（常規授權類別都已排入 pq1）
& '.venv\Scripts\python.exe' -m engine_b.cli counts          # triaged_go 為 0
& '.venv\Scripts\python.exe' -m engine_b.todo list           # 無 queued／researching 的 dispatch_status
& '.venv\Scripts\python.exe' -m query.graph_walk           # 段 4：九型每一筆命中都已有終局（packet／park／pq1／讀圖已寫）
& '.venv\Scripts\python.exe' -m audit invariants --only QueueSegments   # 每段的數字；分不到段的狀態＝新工作沒有 consumer
& '.venv\Scripts\python.exe' -m webapp closure-gate         # 段5：exit 0＝閉包／1＝還有工作／2＝讀不到
```

⚠ **段 5 的停止條件由 `webapp closure-gate` 回答，不由執行者自稱**（2026-09-10 改）。
`exit 0` 才是閉包；`exit 1` 代表還有可自主推進的檔，**此時不得宣告 noop、不得拉長 loop 間隔、
不得收工**；`exit 2` 是讀不到 artifact，**fail closed 當成沒做完**，不是當成做完。

> **事發（2026-09-09，`git log` 可查）：** 這條原本寫成「到終局檔數在本輪至少 +1」。
> 那一句同時承載**進度下限**（不准開三檔各補一格）與**停止條件**（滿足就算做完）兩種語意——
> L12（一個表示承載兩種語意，下游被迫二選一而兩邊都錯）。執行者讀成後者：
> `23:18→23:28` 把 LITE 做到 ready，`23:33` 就轉去段 4 收工，而段 5 還剩 67 檔。
> 本 skill 開場白寫著「停止條件若能在任意時刻被滿足，它就不是停止條件」——這次是
> **被滿足得太早**，同一個毛病換一個位置復發。

分開之後兩邊各自定規則：

| | 現在是什麼 | 誰執行 |
|---|---|---|
| **停止條件** | `closure-gate` exit 0 | `python -m webapp closure-gate` |
| **進度下限** | 一輪若 0 檔到終局，**必須報告原因**（硬中斷／卡 pq2／卡世界），不得靜默宣告 noop | Step 6 收尾 |
| **深度優先** | 同時只開一檔 | 執行者 |

⚠ **深度優先是「同時開幾檔」的上限（1），不是「一輪做幾檔」的上限（沒有上限）。**
一輪要做到撞上硬中斷為止，能做幾檔做幾檔。把這兩件事混為一談，會讓使用者以為
他得為每一檔說一次「繼續」——那是 68 次，而正確答案是「每個 session 一次」。

某檔確實推不動時（卡 pq2 編號、卡世界），用 `--skip` **顯式**排除並在收尾寫明理由：

```powershell
& '.venv\Scripts\python.exe' -m webapp closure-gate --skip IQE.L --skip AEVA
```

**gate 不會自己去猜哪一檔卡在 pq2**——pq2 歸屬今天只存在於 `todo_pool.json` 的散文標題裡，
去 parse 它就是 L16（分類要跟著資料走，呈現層不得 parse 理由句去猜）禁的那件事。
`--skip` 讓「我判斷它推不動」變成一個留在該輪 commit 裡、可被回頭檢查的宣告。

⚠ **「等財報」那一類已經不需要 `--skip`**（2026-09-12 起）：目標期間（共識 `0y`）**已經結束
但財報還沒公布**時，`alpha/closure.py` 會自己判成第三種終局 `awaiting_report` 並逐檔印出期末與
已過天數。那是機械可判的事實，交給人記得就會漏——實測當天手動只認出 MU 與 6594.T，
偵測器多找出 JBL（才過 12 天）。`--skip` 從此只留給**真的需要人判斷**的兩種：卡 pq2、卡世界。

成績單（Step 6）固定加三個數：到終局檔數（ready＋settled）、有 ready 檔的產業數、
下一檔與它還缺的格。走圖的洞可能因為新節點入圖而增加，**增加不代表退步**，代表發現了新的層。

⚠ **2026-09-22（Phase 0）：原本 `closure-gate` 還印三個估值品質數**（隱含報酬正負分布｜
倍數＝校準倍數的檔數｜有折溢價主張的檔與貢獻）。**整條估值鏈退役**（ROADMAP Phase 0／G3），
三個數一併退役。

⚠ **它們要防的那件事沒有退役：** 68 檔的 blocker 完全同形，意味著最省事的做法是套同一份模板
——而模板化的判斷在 readiness 上看起來跟真的一模一樣（ready 就是 ready）。
接手這個角色的是 Phase 5 的量測（追蹤表三個 power-law 統計量＋來源標籤跟著 lead 走到 outcome）。
**在它落地之前，「衝檔數沒有犧牲品質」沒有機械證據**——不得假裝有（L14-2：gate 本身也要驗）。

⚠ **token 用完不是停止條件，是中斷。** 中斷時必須：
① 所有 in-flight lead 都 checkpoint 在合法狀態（不留 `researching` 懸空）；
② commit ＋ push；③ 回覆裡寫明「已清 N／剩 M」與下一條要做什麼。
續跑的 session 從 Step 0 重讀狀態接手。

⚠ **撞到避讓窗也是中斷，處置完全相同。** 跑到一半重跑 `writer_guard check` 回 exit 2（沒有 `verify` 子命令；2026-11-01 更正），
或時間逼近 daily 窗，一律照中斷程序收乾淨後停——**不要「再做完這一條就好」**：
留一個 `researching` 懸空的 lead 給排程去撞，正是本 guard 要防的事。

## Step 5.5 — 什麼時候該中斷（這一條**無法**機器判定，要誠實）

⚠ **先講限制：執行者無法可靠測量自己的剩餘 context。** 寫一個假裝測得到的門檻
（「剩 20% 就停」）比沒有更糟——它看起來像規則，實際是憑感覺再貼一個數字。
2026-09-01 實測：本 skill 上線後兩次中斷都寫成「上下文快到界線」，而 Step 5 只規定了
**怎麼**中斷、沒規定**何時**。那正是本 skill 當初要修的同一個毛病換一個位置復發。

所以判準不是「還剩多少」，是下面**四層**（⓪ 是硬前提，①–③ 才是判準）：

### ⓪ 「剩餘 context 不足」永遠不是停止理由（硬性）

**對話變長時會自動壓縮並帶著摘要繼續，所以「快用完了」根本不是一個真實的邊界。**
不得因為「我判斷剩下的量做不完下一個項目」而收工——那是**預測**，而 ② 要的是**已經發生的事實**。

⚠ 這一條是專門補 ② 的漏洞，不是重複它。2026-09-10 實測：執行者做完段 5 的 TSM 後停下，
理由寫成「下一檔 TSEM 與 TSM 同型，判斷剩餘 context 不足以在同一 session 把它推到終局」。
它**沒有**違反上面那句「不要寫死門檻」（沒有貼任何數字），卻仍然提早收工，
使用者原話：「你判斷 context 不足 但不是都會壓縮喔？」——續跑後同一個 session 又完成了七檔、
發現三個結構性缺陷。**提早停的代價不是少做一點，是使用者要為同一批工作再說一次「繼續」**，
而消滅那件事正是本 skill 的存在理由（開場白：停止條件必須是機器查得出來的）。

判準一句話：**「我覺得快不夠了」不是訊號，「我剛才真的重讀了本 run 已經讀過的東西」才是。**

### ① 邊界規則（硬性，這條最重要）

**只在項目邊界中斷，永不中途。** 一個「項目」＝一張工單／一條 lead／一個入圖包；
項目結束＝狀態 checkpoint 合法 ＋ commit ＋ push。

只要每個項目都這樣收，**中斷點落在哪裡幾乎不影響成本**——續跑的 session 從 Step 0
重讀就接得上。**把中斷成本壓到接近零，比抓對中斷時機容易得多，也可靠得多。**

### ② 降級訊號（**已觀察到**就在下一個邊界停）

任一出現即可。⚠ 四條全部是**已經發生的事實**，不是「我覺得快發生了」——把預測寫進這一格就是繞過 ⓪：

- 需要重讀本 run 早先已經讀過的東西，才想得起現在的狀態
- 開始重新推導本 run 已經有結論的事
- 敘述從「查證後」滑成「我記得剛才」
- 連續兩個項目沒有產生新的 receipt 或 commit

⚠ **降級發生在 context 用完之前。** 等到快用完才停，最後幾個項目其實已經做差了——
所以觸發條件是**品質訊號**，不是剩餘量。這也是為什麼不該追求「把這一輪塞滿」。

### ③ 硬中斷（立即在下一個邊界停，不評估）

- `writer_guard check` 回 exit 2（里程碑續跑時重跑；沒有 `verify` 子命令）
- 時間進入 daily 避讓窗
- 使用者插話
- 呼叫端有給項目上限且已達到（例：`/research-drain 最多做 5 個項目`）

### ④ 撞到機制缺陷時：先分類，再決定「當下修」還是「寫一列」

研究途中會撞到系統自己的缺陷（這是好事，它代表管子真的被走過了）。
載體照 `AGENTS.md`：**開發項寫 [`ROADMAP.md`](../../docs/ROADMAP.md)，不鑄 pq2**。
但「寫哪裡」與「現在做不做」是兩件事，而混為一談的方向是固定的。

⚠ **實測 4 比 0（2026-09-12）**：一輪寫了四列並逐列註明「本輪不自行修」，
使用者只問了一句「可以直接做掉嗎」，四列**全部在同一個 session 內做完了**，
其中一列還直接解開一個使用者早已核准、卻卡著關不掉的 pq2（[542]）。
也就是當時的分類**全錯**，而錯的方向固定偏向「這個我不能碰」——
跟 L16 說的偏向「看起來需要更多研究」是同一個病。

**三個問句，順序不可換：**

1. **這個修法會改變「使用者能核准什麼」嗎？**
   不會 → 它**不是** gate 變更，**即使它住在 gate 的程式裡**。
   實測：入圖完成收據的更正走廊住在 `intake/provenance.py` 的入圖路徑上，
   但它不新增任何寫圖權限——核准照擋，改的只是核准**之後**的簿記。
   當時我憑「它在哪個檔」就判成 gate 變更。**判準是 authority，不是檔名。**
2. **它是放寬、收緊、還是「分開」？**
   「分開」（L12 的處方）**不受放寬的限制**——分開之後兩邊都可以更嚴。
   實測：折溢價計數器我引了程式註解「放寬一個稽核用的計數器要人決定」就停手，
   而正確的修法**根本沒動那個容差**，它只是把兩種語意拆成兩欄。
3. **它動到封閉字彙，或有第二個 owner 要同意嗎？**
   只有這一題成立才是「寫列、不動手」（＝L17-2 的 Z2 檔次）。

⚠ **規模不是 gate，authority 才是。** 四列裡最大的那一列（orphan tracker）動了三個檔、
加五條測試，仍然是一個 session 內做得完的。「這看起來很大」不是停手的理由。

⚠ **反向也要防**：這一段**不授權**動四個人工 gate 本身、不授權寫任何 authority、
不授權改 `AGENTS.md` 的判準句。它只收掉「住在附近就不敢碰」這一類誤判。

⚠ **放行與收緊同時發生**（`AGENTS.md`）：當下修的那一列，**同一個 change 就要附可機械驗證的收緊面**。
上面那四列各自都有一條——沒有歸檔證據就不給走廊／未宣告 derivation 當成主張要人舉證／
未上市公司的 cohort 行為不得改變。**只有放行面的修法不算做完。**

### ⚠ 一個容易漏的危險

**context 被壓縮時，執行者可能不會察覺**，於是拿著摘要當完整狀態繼續做，
而摘要裡的數字是「當時為真」不是「現在為真」。

防法：把 Step 0 的重讀當成**每個項目開始前**的動作，不只是續跑時才做。
`git status --short` ＋ `engine_b.cli counts` ＋ 該項目自己的 receipt——三個都便宜，
而且它們回答的正是「我以為的狀態還成立嗎」。

⚠ **注意方向：壓縮的正確反應是「重讀」，不是「提早停」。** 這兩者很容易被混成一件事——
「壓縮可能讓我拿舊摘要當現況」聽起來像是該停下的理由，但停下並不會讓摘要變準，
重讀才會。⓪ 與這一段是同一枚硬幣：**怕壓縮就多讀一次 repo，不要少做一個項目。**

---

## Step 6 — 收尾：一份批次核准摘要

依 `AGENTS.md` 的收尾義務，最後一則回覆必須有：

- **每個新編號一個決策區塊**，格式是共用的那一份：
  [`skills/daily-brief/SKILL.md`](../daily-brief/SKILL.md)「待核准項目的內容密度」。
  **本 skill 不自己定義格式**——欄位、折行方式、「不含」與「圖影響」兩欄的必填規則都在那裡。
  ⚠ 不得用表格，也不得把欄位用 `｜` 串成一行：使用者在手機上讀，那需要左右滑。
- **decompose 提案直接鑄成 pq2 編號（2026-09-09 起）**：走圖的洞（原覆蓋缺口）只會減不會增——
  走圖（含原 `coverage_gaps`）只能從既有節點往回看，新層唯一產生器是 `system-decompose`。本 skill 每輪收尾
  若本輪的 lead／研究裡出現**需求錨不是 AI capex 也不是人形放量**的實體系統（判準機械：
  錨不在 `config/sector_anchors.json` 各組、且不在圖裡），就用
  `python -m engine_b.cli decompose-propose --system "<一台實體>" --anchor <tech:x> --why "<為什麼是新錨>" --lead <id>`
  鑄一個 `manual` 型編號，讓使用者在批次行裡一起決定；**同時 open ≤2、drop 過沒新 lead 不重生**。
  核准仍逐題、系統不自行開題，decompose gate 不因此放寬。沒有合格候選就寫「本輪無新錨」。
- **最後一行單獨給可複製的批次指令**（如 `341 342 343 go 344 drop`）；**鑄的每個編號同時寫建議**
  （`python -m engine_b.todo recommend <n> --verb go|drop|pending --reason "<go 會讓哪個數字變>"`；入圖包另帶
  `--judgment "<要你判斷的一句>"` 或 `--mechanical`，見 Step 2「入圖包的第一行與抽查」）——
  daily 短版的 ③ 照抄它組出同一行（2026-10-08 使用者指示；沒寫的編號會列在「沒寫建議」）
- **本輪的否定結果**：哪些研究做完後結論是「不是瓶頸」——這一段不得省略，
  它是這個 skill 最容易被誤讀成「沒產出」的部分
- **本輪寫下的 ROADMAP 列，逐列標檔次**（段 5.5 ④ 的三問結果）：`當下修`（已做完，附驗收數字）／
  `Z2——等你點頭`（動到封閉字彙或第二個 owner，做得完但需要你決定）／`要排程`（等於重寫一個子系統）。
  ⚠ 這是**資訊，不是 `go` 請求**——`AGENTS.md` 的「開發項不主動要求 go」照舊。
  但只寫「本輪不自行修」是**不夠的資訊**：使用者看不出那是「不能碰」還是「來不及」，
  於是他只能反問一句，而 2026-09-12 那次反問之後四列全部當場做完了。
  還沒做的那幾列分兩組列（建議現在做／建議先記下；每項一句「不做會怎樣」）——規則住 daily-brief「系統主動提出的開發項分兩組」。
- **剩餘工作量**：清了幾條、剩幾條、下一條是什麼
- **本段離決定近了多少**（2026-11-03 盲點修法 §1 第 2 條；整體盲點審查 2026-11-01 §1.3）：單獨一行
  「本段候選狀態移動 N（代號：舊→新）／鑄 ra_admission M」——兩個都是 0 就照印 0。清掉的格數量的是維護，這一行量的才是進展；
  ⑤ 的「下一步貼」也照同一個判準：進展格（反證／加碼條件觸及、加碼條件還沒查、使用者 go 的工單；11-03 前的「重開達成／已回落」隨等回落退役）非 0 或任一格最老 ≥ 7 天才推 drain，
  否則印「只剩維護」（plan Q8 每週 2–3 次清）
- **量測抽樣**（2026-11-03 起；種子、判讀線、怎麼記住 `docs/reports/phase7/registration.md` 檔尾「量測追加三條」①③，這裡不另寫一份）：
  **每段**收尾以當天日期字串為種子抽一份現行敘事、逐句對照它引用的一手，`cases.md`「敘事事實抽樣與影子重寫」① append 一行
  （2026-11-13 起那一行加寫抽到的那一版有沒有逐句核對紀錄：`fc_…` 或「未核」——修法有沒有效靠這一欄分開算）；
  **每月第一段**（2026-12 起）另以當月字串為種子抽 5 份做影子重寫，同段 ③ append 一行——乾淨 context 只能是新 session 或子代理，
  子代理要使用者逐次 opt-in（11-02 的常規 opt-in 只涵蓋入圖包抽樣 reviewer），沒有 opt-in 就交 WORK_REQUEST 給新 session。
  工單拿 `docs/reports/phase7/shadow-rewrite-2026-12.md` 換種子與抽中清單，**連 12-02 更正一起抄**：先寫下候選狀態那一行、
  判可開或不要才跑 `alpha lights <T> --prices` 答已定價（不看價格就答不了那一格）；子代理會自動載入記憶索引，③ 那一行照記偏差。
  分歧要變成工作就鑄 `directed:shadow_rewrite_<月>` lead（12-02 AEHR 的前例），不只寫在 ③ 那一行。
  沒做就寫「量測抽樣：沒做（原因）」，不得省略
- **研究日誌「發現」的落點欄是封閉字彙**（2026-12-02 使用者「照你說的改完」；Phase 7 plan 7.1b：每段收尾在
  `docs/reports/phase7/research-log.md` 檔尾追加一段）：每條寫成「發現｜連到哪個目標｜落在哪」，**落在哪只准兩種**——
  ①帶登記 id：`lead_…`、`ew_…`、待辦池編號 `[n]`、`hy_…`、ROADMAP「<項名>」、failure log #N；
  ②以結案字開頭：`已改`（當下做完）／`只記`（刻意不做，附理由）／`負面結果`（查過、不是），後面不得再帶承諾字
  （下一段、下一版、下次、待查、等使用者、要不要、再查、先記一次……）。「揭露」「執行面」兩種條目不在此限。
  **承諾先登記再寫**：下一段做、待查、下次換版補一句 → 鑄 `directed:research_log_<節>` lead（`register`＋`triage --classified-by interactive:directed`）；
  等外部事件 → watch；要使用者決定的研究範圍或 decompose 選題 → pq2（`todo add`＋`todo recommend`）；要排的開發 → ROADMAP 一列；
  案例第 1 次 → failure log 拿編號。回覆裡要說「下一段我先查」之前也照這張表先登記——⑤ 與四條佇列命令數不到的承諾，清掉 context 就不見了。
  第五十八節起由 `tests/test_research_log_landings.py` 檢查（之前的不追溯；剩下的散文落點由 `lead_79af3aabfa85520123688a9f27c7f2d1` 逐條判）。
  事發：2026-12-02 盤點 116 條發現，落點有 id 的約 18 條；明寫承諾的 12 條確定漏了 4 條（兩件該問使用者的沒進待辦池——當天補鑄 [1000][1001]；
  AXTI、Sivers 兩檔說好換版補的，之後的新版都沒補）。
- **這次為什麼停**：三者擇一寫明——`停止條件成立`（Step 5 三項都過）／
  `硬中斷`（哪一項，見 Step 5.5 ③）／`降級訊號`（哪一個，見 Step 5.5 ②）。
  ⚠ 不得只寫「告一段落」——使用者要能分辨**做完了**、**被打斷**、**做不動了**，
  這三種的下一步完全不同（前者不必再跑，後者該換新 session）。

---

## 單次 vs Loop（2026-09-01 使用者兩次定案後的現行語意）

**預設是單次跑到閉包（Step 5），不需要 loop。** 閉包可達（工作集合有限），
所以「一個段落」就是一次完整的 `/research-drain`；跑完的正確狀態是
「所有能自主做的事都有終局，剩下的全在使用者的核准介面上」。

`/loop` 只是掛機模式——使用者不在場時讓系統跟著兩個外部節奏繼續：
①daily harvest 一天補一批線索；②使用者 `go` 解鎖下一段。兩者都會產生新工作，
但都不是執行速度能改變的。**不要為了「這輪要有產出」而降低終局品質**
（灌 RA、硬塞引用都是 L14/L15 違規）。

- **每輪醒來＝一次完整 Step 0**：writer_guard check、重讀 counts／todo list／drain。
  有未達終局的工作（新 harvest、剛核准的授權項、**或段 5／段 6 還有可推進的缺口**）
  → 做到閉包；⚠ **「佇列空」不等於閉包**——2026-09-01 實測，執行者把前兩段清空
  誤讀成沒事做，睡掉了第三段整批不需核准的研究。
  **真正的 noop 只有一種：`webapp closure-gate` 回 exit 0 且無新 harvest。**
  ⚠ 這一句刻意寫成命令而不是形容詞——2026-09-01 與 2026-09-09 兩次睡太早，
  都是因為「閉包」在當下是執行者的自我判斷（L14：未量測的機制不得享有默認信任）。
- **一輪＝做到撞上硬中斷為止，不是做到一檔。** 實測一檔約 7–10 分鐘、3 個 commit
  （2026-09-09 的 SOI.PA 與 LITE），所以一輪內通常應該有多檔到終局。
  **一輪只推進一檔還宣告收工，是本節要防的失敗**。
- **不自行開題**：decompose 選題權在使用者；閉包成立時提案（Step 6 固定行）而不是自己開。
- **避讓窗與中斷語意照舊**（Step 5／5.5）：撞 daily 窗、guard exit 2、降級訊號，
  一律邊界收乾淨後停；loop 的下一輪從 Step 0 重讀接手，不依賴上一輪記憶。
- **建議醒頻**：**`closure-gate` 回 exit 1 時，下一輪立刻排（60 秒）**——還有工作卻睡 20 分鐘
  就是在浪費 loop。只有 exit 0（閉包成立）才回到 20–30 分鐘的守候節奏，連續 noop 時再拉長。
  每輪收尾摘要照 Step 6 出，含 decompose 題目提案行。
- **產出待核准編號時必須推播（2026-09-01 使用者定案）**：loop 輪的收尾摘要埋在
  背景輪的捲動輸出裡，使用者不在終端機前就等於沒送達——實測使用者說「我沒看到你給我
  批的訊息」，而批次行其實每輪都在，只是在長訊息尾巴。修法：本輪若鑄了新的待核准編號
  （或閉包卡在既有編號上超過一輪），收尾時**另發一則 PushNotification**，內容就是
  可直接複製的批次行（如 `380 382 383 go`）＋一句這批是什麼。noop 輪不推播——
  推播的成本是打斷，只在「有事等使用者」時花。
- **收尾訊息的順序（2026-09-01 手機截圖實證）**：緊貼 `ScheduleWakeup` 之前的長訊息
  在手機 remote 端會被摺疊或不渲染——實測整份含批次行的摘要在手機上消失，而中間的
  短狀態訊息全部正常顯示。因此 Step 6 詳細摘要必須放在**最後一批工具呼叫之前**輸出；
  排 wakeup 前的最後一則文字＝**fenced code block 批次行（一鍵複製）＋每個編號一行
  TLDR**（2026-09-01 使用者兩次指正合併：不用標題放大；每個數字要配一句話讓使用者
  不回讀長摘要就知道在批什麼）。格式：
  ```
  396 402 go
  ```
  - 396：Lynas 美國政府 LOI 一手化（第二主權客戶承諾）
  - 402：Aehr 10-K 升級（CPO 逐字＋集中度趨勢）
  長版詳細摘要仍放在最後一批工具呼叫之前。

### 排程喚醒（B 試跑：2026-12-06 使用者同意；試跑期與回顧見 ROADMAP「排程叫醒 research-drain」）

daily 收工後由它的最後一步啟動 Windows 工作 `StockBotv2-Drain`，在**另一個行程**以 `claude -p` 無人值守叫一次本 skill
（prompt 帶「排程喚醒」字樣；入口 `crons/scheduled_drain.py run`，設定住 `config/daily_routine.json` 的 `drain`）。
取代 12-04 的 A 試跑——那是互動 session 裡的 CronCreate，排程只活在那個行程，12-06 行程結束後無聲消失。
**試跑期到了就不再觸發、不自己續排**（續、改或停是使用者在回顧時決定；心跳每天印「等你回顧」直到他決定）。

它是**另一個 writer**，所以有自己的寫入身分：入口先以 `scheduled_drain` 身分跑 `writer_guard check`（不過就記 skipped、不叫模型）、
再取鎖，並以環境變數把身分交給本 session——本 session 裡的 `writer_guard check／acquire／release` 都自動用這個身分
（自己的鎖不擋自己；使用者在別的視窗跑 check 會被它擋，反之亦然）。權限模式寫死 auto：和互動視窗同一個分類器，
不另加放行、不跳過檢查；init 不是 auto 就被入口殺掉。和單次跑只差四件事：

- **Step 0 不過就跳過，不重試**：`writer_guard check` exit 2（鎖在別人手上、working tree 不乾淨、還在避讓窗）
  → 回覆只印一行「排程喚醒跳過：<原因>」就結束：不寫任何檔、不排下一輪（明天 daily 會再觸發）。入口照這一行記 skipped。
- **不做深**：段「做深挑選」整段跳過——做深要開偵探子代理（`skills/detective`「無人值守永遠不跑」），使用者不在場時不花那份 token；
  ⑤「做深本週還沒開」留給互動 session。其餘各段（含入圖包抽查）照單次跑。
- **gate 一個都不鬆**：排程叫醒的那一輪沒有任何 `go`；撞到 gate 照 Step 2–3 掛號、接著做下一件。
  沒有人在場可以按允許：被分類器擋下的動作就是不做，寫進收尾摘要（例如 push 被擋→commit 留在本機，收尾寫明）。
- **收尾最後一行**：Step 6 摘要照出、照常 commit／push／重算／放鎖；**回覆的最後一行**單獨寫
  `drain 完成：待你決定 N（本輪新 K）｜<批次行或「沒有要你批的」>`——入口把它記進執行紀錄，隔天心跳短版 ④ 印成
  「排程 drain｜昨天 跑完／跳過／失敗／沒觸發」（每天一行；跳過與沒觸發各有自己的一句，不再同形）。PushNotification 能用就照推，
  送不出去不算失敗。研究日誌那一節的標題寫「（排程喚醒）」，回顧時數得出跑了幾輪。

## 與其他 skill 的分工

| 情況 | 用哪個 |
|---|---|
| 每天一份 action-first 摘要，有 budget cap | `daily-brief` |
| **一次把能做的做到底，無 cap、中途不報告** | **本 skill** |
| 單條線索從進場到入庫 | `lead-intake` |
| 追一手 | `source-trace` |
| 產生圖裡沒有的新層（選題由使用者） | `system-decompose` |
| 現在該投哪一檔 | `alpha-status` |

⚠ **本 skill 不取代 daily-brief。** daily 回答「今天要不要動作」，
本 skill 回答「把積欠的研究一次還完」。兩者的 budget 語意相反，不要混用。
