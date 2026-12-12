# investment-research 沿革（不自動載入）

> 本檔收 `SKILL.md` 搬出來的已退役機制原文（2026-12-12 Phase 9D Step 9D.8）；**規則只住 `SKILL.md`**。
> 含退役機制名稱的退役註記刻意留在 `SKILL.md` 原處當剎車——搬進本檔會讓 `scripts/retired_mechanism_grep.py` 的白名單變長，而 Phase 9D 規定白名單只減不增。

## H1　類型 2 第 0 步原本呼叫 Engine D（2026-09-22 退役）

   ⚠ 2026-09-22（Phase 0）：原本這一步呼叫 Engine D 的 `evaluate-signal`／`today`／`card`，
   並以 `action / urgency / weakest_link / paper / live / blockers / next_action` 當決策主幹。
   **那整組欄位隨 Engine D 研究側退役**——系統不再輸出 `action` 或 `urgency`，
   也不再給部位尺寸。**進場靠判斷，出場靠 disproof。**

## H2　類型 2 第 6 步原本產生五軸 assessment（2026-09-22 退役）

6. ⚠ **2026-09-22（Phase 0）：原本第 6 步是產生五軸 assessment JSON 交給 Decision Lab
   重算 Coverage／Confidence／sizing。整條退役**（ROADMAP Phase 0／G12）。研究結論的去處是：

## H3　類型 4 原本給倉位建議（2026-12-12 照現況退役）

退役理由：AGENTS「系統不給部位尺寸」；`thesis.investment_policy` 已不存在，同名函式住 `risk/policy.py`、只給 paper 組合與測試用。下面是舊第 5 步、舊 conviction 句與舊輸出格式的原文。

5. 全部 gate 通過後，呼叫 `thesis.investment_policy.calculate_position_limit(...)`；不可在 skill 內抄寫百分比或自行算另一套

conviction 由 thesis 評分（`thesis/scoring_rubric.md`）和 L8 來源品質共同決定。規則語意見 `docs/investment-sop.md`；當前數字唯一權威是 `config/investment_policy.json`。`crowding` 不寫入 Engine C。

**輸出格式：**
```
## 倉位建議（個人化）

持倉狀態：[已持有 / 尚未持倉]
AI 主題 bucket 使用率：XX%（建議上限 50%）

Conviction 評估：[分數 / 理由]
建議倉位：ai_theme bucket 的 X-Y%（相當於若 bucket 為 $N，建議 $N×X%）
政策版本：<policy_version>

⚠ 注意：
- [若已持倉：說明是否建議加倉/持倉/減倉]
- [若 L8 不足：提醒 Lane Memo 不能生成，建議先補文件]
- [若估值過高：提醒估值風險]

這是研究框架下的方向建議，不是買賣指令。最終決策由你做。
```
