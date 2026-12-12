# Phase 9D Step 9D.7 大掃除：讀者表（2026-12-12）

> 做法照 9C.6：每個候選先 grep `alpha/`、`briefing/`、`webapp/`、`crons/`、`engine_b/`、`engine_c/`、`scripts/`、`skills/`、`tests/`、`config/`，
> 列出活讀者；**沒有活讀者才刪，測試跟機制走（同一個 commit）**；有活讀者的留下並寫一句為什麼。
> 「活讀者」＝非測試的程式碼 import 或呼叫；docstring、註解、`docs/` 的歷史紀錄不算。

## 1. 死碼

| 候選 | 活讀者（grep） | 處置 | 測試 |
|---|---|---|---|
| `scripts/repricing_check.py` | 0（只有 retired grep 的 keep-list 一列） | 刪；keep-list 減一列 | 無 |
| `alpha/legacy_axes.py`（舊五軸→新五 score 轉換器） | `alpha/__init__` 匯出、`scripts/dualrun_axis_conversion.py`、`tests/test_alpha_legacy_conversion.py`；`shared/assessment_axes.py`、`shared/evidence_levels.py`、`alpha/levels.py` 只在註解提到 | 刪，連同匯出、dual-run 腳本、keep-list 三列（E 兩列、G 一列） | 測試檔刪；裡面守**活程式**的四條（L8 獨立來源門檻、沒有 origin 的引用照算、降級理由與數值一致、整體證據品質不是閘門）搬到 `tests/test_alpha_evidence_quality.py` |
| `alpha.evidence_quality.from_legacy_level`、`alpha.levels.level_to_score` | 只有 `legacy_axes` 與 `alpha/__init__` 匯出 | 隨轉換器刪 | 無（原本只經轉換器測） |
| `shared/assessment_axes.py` 的 `axis_sort_key`、`weakest_axis_of`、`AXIS_RESEARCH_PROMPT` | 0（最後一個讀者是 `legacy_axes.legacy_weakest`；`decision_lab/sizing.py` Phase 0 已刪） | 刪三個；**`AXES` 留**——閉合字彙登記表把它列為凍結字彙（舊店 payload 的軸名），`tests/test_config_tracking.py` 釘它的位置 | keep-list 的 G 一列減（檔頭不再提舊店模組名） |
| `shared/evidence_levels.py` | `alpha/levels.py`（活） | 留；檔頭改寫成現況（拿掉已刪的消費端），keep-list 的 G 一列減 | — |
| `scripts/verify_test_nonvacuity.py` 的對應條目 | — | 指向轉換器的 4 條刪；「證據品質上限不套用」改指 `tests/test_alpha_vertical_slice.py::test_ceiling_is_applied_per_axis_not_globally`；「三階序數又被抄成第二份」原指的 `tests/test_weakest_axis.py` Phase 0 已刪（Phase 2 plan §R2-a #8 記過），補回同名測試到新檔；dual-run 對照器兩條隨判定函式刪 | 兩條改指向的 `--only` 實跑：突變後變紅 |
| `alpha/gap_closure.py` | `consensus_progress`：`briefing/alpha_view/builder.py`；`bet_convergence`：`scripts/outcome_if_settled_today.py`（positions kind 的 V4） | **兩支都有活讀者，一行不刪** | — |
| `alpha.capture.capture_series`、`PER`；`alpha.providers.capture.page_capture`、`NO_QUARTERLY_REVENUE`（「吃到多少」） | 0（9C.6 拆了 `capture` 鍵後 materialize 不再呼叫） | 刪；**`quarter_fx`／`tw_quarters`／`fiscal_quarters`／`usd_quarter`／`company_quarters`／`fx_tables`／`SEMIANNUAL_ONLY` 留**——路徑上各層（`alpha/path_layers.py`、`alpha/providers/path_layers.py`）在用 | `tests/test_capture.py` 的比值與每頁組裝三條改成直接測共用的 `usd_quarter`／`company_quarters`／`fx_tables`；`tests/test_edinet_history.py` 的半年營收缺席 kind 改測 `company_quarters` |
| `alpha/revenue_mix.py`、`alpha/providers/revenue_mix.py`（「營收從哪來」＋`bet_share`） | 0（只有測試；`alpha/cli.py`、`alpha/three_questions.py`、`briefing/alpha_view/builder.py` 命中的是 payload 鍵名 `revenue_mix`，不是這個模組） | 刪兩檔 | `tests/test_revenue_mix.py` 刪；`tests/test_tw_region_revenue.py` 的讀取端兩條刪（engine_c 解析器的測試全留）；`tests/test_observation_relations.py` 的「同一條規則」一條刪（規則住 `engine_c.manual_observations.live_rows`，同檔其餘測試守） |
| `alpha/event_reaction.py`、`alpha/providers/event_reaction.py`（事件之後跟組比） | 0（只有測試） | 刪兩檔；`webapp/materialize.py::_event_context` **留**（故事頁的等待狀態在用），docstring 改掉指向已刪模組的那句 | `tests/test_event_reaction.py` 刪 |

**keep-list 條目數：267 → 261**（＋I 組 20 不變）；`python scripts/retired_mechanism_grep.py` 三個驗收數 0／0／0。

### 刪完才看得到的（只記）

- **`briefing/analyst_view/page_schema.py` 的元素仍點名 `@capture_ratio`、`@revenue_mix`、`@bet_share`、`@event_reaction`**；`fill_table` 只剩測試呼叫（9C.6 起 materialize 不再算逐檔的填得滿表）。
  元素清單是有版本的頁面合約（`PAGE_SCHEMA_HISTORY`），前端只從它讀塊名與燈名——改它是合約升版，不在死碼這一項；**只記**。
- **台股年報地區別（`engine_c/tw_region_revenue.py`）的讀者只剩心跳那一行**（`crons/heartbeat.py::_tw_region_revenue_line`，印幾檔有值、落後幾檔、提示跑 backfill）。
  頁上不再印地區別之後，那一行催的是一份沒有畫面在讀的投影（INV-4 的形狀：producer 指不出 consumer）。抓取本來就只是互動入口、不排程（`tests/test_codex_daily_permissions.py` 守）；
  心跳那一行要不要拿掉是呈現的事，**只記**，留給 9D.9 收尾一併看。
- **空跑檢查還有 3 條壞掉的舊條目**（131 條裡；本步之前就壞、與這一串無關）：「放寬引用解析（authority laundering）」錨點在 `alpha/models/session_assessor.py` 找不到；
  「撤回 abstention 之後語意沒有回復」指的 `tests/test_absence_semantics.py::test_a_retracted_abstention_falls_back_to_not_yet_recorded` 不存在；「serve 端 import 了會重跑模型的東西」錨點在 `webapp/api.py` 找不到。**只記**。
