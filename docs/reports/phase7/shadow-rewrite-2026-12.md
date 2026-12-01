# 影子重寫 2026-12（量測抽樣③）——WORK_REQUEST

給一個**新開的 session**（乾淨 context）。登記：`docs/reports/phase7/registration.md` 檔尾「量測追加三條」③；
結果寫在 `docs/reports/phase7/cases.md`「③ 影子重寫一致率」。

## 抽樣（已凍結）

種子 `2026-12`：`PYTHONPATH=. .venv/Scripts/python.exe library/private/drain_tools/shadow_sample.py 2026-12`
（2026-12-01 晚跑；清單 116 份現行 v2 敘事，`random.Random("2026-12").sample(…, 5)`）。抽中：

| 代號 | 被比對的那一版 |
|---|---|
| AEHR | `ib_fb4701faa77157ea` |
| 3081.TWO | `ib_ce48bad891165057` |
| 1519.TW | `ib_ef51df105d8576da` |
| 2768.T | `ib_4e4643b709195cd9` |
| 3234.TWO | `ib_92e14b747d10ab54` |

## 規則（盲讀）

- 每一檔**只准讀**：`python -m alpha research <T>`（研究包，預設遮價格）、`python -m alpha lights <T>`（三題燈，預設遮價格）、
  研究包 `evidence_index` 與敘事格模板引用到的文件（`library/raw/…`；圖上的層與來源用 `python -m query.structure <node> --quotes`）。
- **不准讀**：現行敘事（`alpha brief <T>`、`--show`）、故事（`alpha stories`）、故事頁、`docs/reports/phase7/` 裡提到這五檔的段落
  （含 cases.md、research-log.md）、`library/private/app/` 的物化檔與敘事 jsonl；不加 `--prices`、不看任何價格。
- 全程唯讀：不寫任何 ledger、不換版、不鑄號、不 commit、不取寫入鎖。這輪不需要對外抓文件。

## 每檔答兩件

1. **候選狀態**：照 `AGENTS.md`「候選狀態是封閉字彙」與起始門四項（會死嗎不是紅、押的那一層讀過且判讀不是 neither、
   反證寫下且有到期、已定價寫成一句脈絡），在**可開／缺 X／不要**三選一（已持有由部位決定，不在這裡判）。
2. **缺 X 的 X**（判缺 X 時）或**已定價那一格的結論一句**（判可開或不要時）。

每檔附一句理由，指得出出處（研究包的哪一欄，或哪一份 `library/raw/…`）。

## 交回

最後回一段（不寫檔），每檔一行：

```
代號｜候選狀態｜X 或已定價結論｜理由（出處）
```

使用者把這段貼回給主 session；主 session 對照被比對的那一版，在 cases.md ③ append
「2026-12｜5 份｜候選狀態一致 N／5｜X 或已定價結論一致 M／5」。

## 更正（2026-12-02，跑之前；使用者同日選「第二種」＝主 session 開子代理做）

- 執行者：主 session 開的子代理（乾淨 context；使用者 2026-12-02「就第二種吧 跑看看」逐次 opt-in，AGENTS「協作與邊界」）。
  交回由主 session 收，不必貼。
- 價格：不加 `--prices` 時三題燈的已定價四行全遮（`alpha lights <T>` 只印「〔已遮：價格〕」），判可開或不要的檔答不了
  「已定價那一格的結論一句」——與登記 ③（重答候選狀態與「缺 X 的 X／已定價那一格的結論」）對不上。改成：
  每檔**先寫下候選狀態那一行（之後不改）**；判可開或不要的檔，再跑 `python -m alpha lights <T> --prices` **只為答已定價那一句**；
  判缺 X 的檔全程不看價格。其餘規則不變。
