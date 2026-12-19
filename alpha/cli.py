"""`python -m alpha research <TICKER>` — 第一條 vertical slice。

## 兩步式，因為 LLM 就是 session

```
python -m alpha research COHR --emit-packet -o packet.json
    ↓ deterministic 取料（Engine A 排序 ＋ Engine C 快照）→ 研究包
（session 讀 packet，依 axis_prompts 寫判斷 JSON）
python -m alpha research COHR --judgment judgment.json
    ↓ 驗證引用 → 逐軸套證據上限 → AlphaSignal
```

**沒有 API 呼叫**（`target-architecture.md` §6.1）。這與既有的
`decision_lab assessment-scaffold → reassess --assessment` 同形，不是第二套流程。

## 為什麼不做「一鍵出 signal」

因為那需要程式替 session 決定四個判斷，而那正是四個 authority gate 存在的理由。
`--emit-packet` 之後停下來，是**刻意的**。
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path
from typing import Any, Mapping

from .contracts import AXES, content_digest
from .errors import AlphaError, PointInTimeUnsupported
from .identity import CompanyId, Ticker


def _resolve_company(ticker: str) -> tuple[Ticker, CompanyId]:
    """ticker → `CompanyId`，**經 registry，不猜**（INV-1／F-01）。"""
    from identity.registry import get_registry

    registry = get_registry()
    wanted = ticker.strip().upper()
    for company_id, research in registry.ticker_map.items():
        if research and str(research).upper() == wanted:
            return Ticker(str(research)), CompanyId(str(company_id))
    raise AlphaError(
        f"registry 找不到 research_ticker={ticker!r}。"
        "⚠ 「找不到」與「不存在」是兩個 claim——請先確認它是否需要 onboard，"
        "不要在這裡猜一個 co:* id（F-01）"
    )


def _refresh_after_write(tickers, *, source: str, readings: bool = False) -> None:
    """寫完自動重算（Phase 9C 修訂 A11 Step 9C.3e；使用者 2026-12-09「我以為就是真的開起來的時候算欸」）：寫成功後把這幾檔
    登記進背景重算（`webapp.refresh`）——寫入命令不等它；排不起來不擋（寫已經成功），照實說並給手動命令。
    印到 stderr：有些寫入命令的 stdout 給程式讀。"""
    try:
        from webapp.refresh import request_refresh

        lines = request_refresh(tickers, readings=readings, source=source)
    except Exception as exc:  # noqa: BLE001
        lines = [f"  ⚠ 背景重算沒排起來（{type(exc).__name__}: {str(exc)[:120]}）；"
                 "手動：python -m webapp materialize <代號> --candidates"]
    for line in lines:
        print(line, file=sys.stderr)


def _build(ticker: str, as_of: date | None):
    from .context import build_research_context
    from .providers.fundamentals import EngineCFundamentalsProvider
    from .providers.graph_neo4j import open_default_provider

    resolved_ticker, company_id = _resolve_company(ticker)
    graph = open_default_provider()
    try:
        return build_research_context(
            ticker=resolved_ticker, company_id=company_id,
            graph_provider=graph,
            fundamentals_provider=EngineCFundamentalsProvider(),
            as_of=as_of,
        ), graph
    except Exception:
        graph.driver.close()
        raise


def _render(signal: Any) -> str:
    """人可讀的 signal 摘要。**每個值都指得回它的 trace。**"""
    lines = [
        f"# {signal.ticker}（{signal.company_id}）as-of {signal.as_of}",
        "",
        f"研究完整度：{'incomplete' if signal.is_incomplete else 'complete'}"
        f"｜已知維度 {len(signal.known_axes)}/5｜最弱：{signal.weakest or '—'}",
        "",
        "| 維度 | 宣告 | 生效 | 降級原因 | 證據 |",
        "|---|---|---|---|---|",
    ]
    for axis in AXES:
        score = signal.score_for(axis)
        if score is None:
            lines.append(f"| {axis} | — | — | **unknown（不知道，不是 0）** | — |")
            continue
        trace = signal.model_components.get(score.trace_id)
        lines.append(
            f"| {axis} | {score.declared} | {score.effective} | "
            f"{score.downgrade_reason or '—'} | {len(trace.evidence_refs) if trace else 0} 條 |"
        )
    lines += [
        "",
        f"**variant perception**：{signal.variant_view or '（未填）'}",
        "",
        f"disproof（{len(signal.disproof_conditions)} 條）：",
    ]
    for cond in signal.disproof_conditions:
        lines.append(f"  - {cond.condition}｜核查 {cond.check_frequency}"
                     f"｜48h：{cond.action_within_48h}")
    lines += [
        "",
        f"排序鍵：{signal.ordering_key()}",
        f"ResearchContext digest：{signal.research_context_digest}",
        "",
        "⚠ 這是**研究判斷**，不是回測或統計勝率；系統不給部位尺寸。",
    ]
    return "\n".join(lines)


def cmd_research(args: argparse.Namespace) -> int:
    from .models import build_packet, compose_signal

    as_of = date.fromisoformat(args.as_of) if args.as_of else None
    try:
        build, graph = _build(args.ticker, as_of)
    except PointInTimeUnsupported as exc:
        print(f"✗ {exc}", file=sys.stderr)
        print("\n提示：Engine A 的 as-of 投影是 Phase 6；先不帶 --as-of 跑當前視角。",
              file=sys.stderr)
        return 3
    except AlphaError as exc:
        print(f"✗ {exc}", file=sys.stderr)
        return 2

    try:
        if args.judgment:
            judgment = json.loads(Path(args.judgment).read_text(encoding="utf-8"))
            from .providers.structure_readings import entity_alias_map

            # 對稱面（read model 同一個做法）：節點合併後的別名 id 照 registry 換成 canonical，其餘一樣嚴格
            signal = compose_signal(build, judgment, entity_aliases=entity_alias_map())
            from .contracts import _canonical
            payload = _canonical(signal)

            if args.format == "json":
                print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))
            else:
                print(_render(signal))
            return 0

        packet = build_packet(build)
        payload = packet.to_json()
        if not getattr(args, "prices", False):
            # 研究畫面預設遮價格（failure log #152：Q3W 寫裁決行之前不看價格）；要答已定價那一格再加 --prices
            from .price_mask import mask_packet

            payload = json.dumps(mask_packet(json.loads(payload)), ensure_ascii=False, indent=2, default=str)
        if args.out:
            Path(args.out).write_text(payload, encoding="utf-8")
            print(f"packet → {args.out}（{len(payload)} bytes，"
                  f"digest {packet.context_digest[:20]}…"
                  f"{'' if getattr(args, 'prices', False) else '；價格欄已遮，要看加 --prices'}）")
            print("\n下一步：讀 packet 的 axis_prompts，寫判斷 JSON，然後")
            print(f"  python -m alpha research {args.ticker} --judgment <judgment.json>")
        else:
            print(payload)
        return 0
    finally:
        graph.driver.close()


def _light_value(question: str, row: Mapping[str, Any]) -> str:
    """一行稽核的值（人讀）：燈色換字、序列印最近四點、其餘照印；有口徑就附在後面。"""
    from .candidates import LIGHT_WORDS

    value = row.get("value")
    basis = f"（{row['basis']}）" if row.get("basis") else ""
    if question == "will_it_die":
        return LIGHT_WORDS.get(str(value), str(value))
    if isinstance(value, list):
        bits = []
        for point in value[-4:]:
            when = point.get("data_month") or point.get("period_end") or point.get("as_of") or "?"
            if point.get("yoy") is not None:
                bits.append(f"{when} 年增 {point['yoy']:+.1%}")
            elif "revenue_mix" in point:
                bits.append(f"{when} {json.dumps(point['revenue_mix'], ensure_ascii=False)}")
            else:
                bits.append(f"{when} 年增（算不出）")
        return "；".join(bits) + basis
    return f"{value}{basis}"


def _render_lights(ticker: str, result: Mapping[str, Any] | None, unread: str | None) -> str:
    """一檔的研究讀燈（人讀）：會死嗎、出現在數字裡了嗎、已定價嗎——順序照起始門要先看的。"""
    from .three_questions import QUESTION_LABELS

    if result is None:
        return f"\n## {ticker}\n  未讀到：{unread}"
    lines = [f"\n## {ticker}（{result.get('today')}）"]
    for question in ("will_it_die", "in_numbers", "priced_in"):
        lines.append(QUESTION_LABELS[question])
        for row in result.get(question) or ():
            label = str(row.get("label") or row.get("key"))
            label = label.split("：", 1)[1] if label.startswith(QUESTION_LABELS[question] + "：") else label
            if row.get("absence_kind"):
                lines.append(f"  - {label}：缺席 {row['absence_kind']}——{row.get('reason')}")
            else:
                lines.append(f"  - {label}：{_light_value(question, row)}")
    return "\n".join(lines)


def cmd_lights(args: argparse.Namespace) -> int:
    """研究讀燈（failure log #152，2026-11-10）：會死嗎四盞燈、出現在數字裡了嗎、已定價嗎——與候選板同一個串接點。

    **已定價的值與市值預設遮掉**（Q3W：寫裁決行之前不看價格；遮掉印成一個字串，不是 null——遮掉與缺席不同形）。
    要答已定價那一格再加 `--prices`。唯讀：Engine C 正式庫、敘事 ledger；不寫任何東西。"""
    from .price_mask import PRICES_HINT, PRICES_SHOWN, mask_three_questions
    from .providers import candidates as candidates_provider

    failed = 0
    out: dict[str, dict[str, Any]] = {}
    for raw in args.tickers:
        try:
            resolved, _company_id = _resolve_company(raw)
        except AlphaError as exc:
            print(f"✗ {raw}：{exc}", file=sys.stderr)
            failed += 1
            continue
        ticker = str(resolved)
        result, unread = candidates_provider.lights_for(ticker)
        if result is not None and not args.prices:
            result = mask_three_questions(result)
        out[ticker] = {"result": result, "unread": unread}
    if args.format == "json":
        print(json.dumps(out, ensure_ascii=False, indent=2, default=str))
    else:
        print(PRICES_SHOWN if args.prices else PRICES_HINT)
        for ticker, item in out.items():
            print(_render_lights(ticker, item["result"], item["unread"]))
    return 2 if failed else 0


def cmd_assumptions(args: argparse.Namespace) -> int:
    """OperatingAssumption ledger 的讀寫入口（Causal Fundamental Model）。

    - `--list`：列出 ledger 全部紀錄（含已撤回／被取代者，稽核用）。
    - `--add spec.json`：append 一筆。spec 只給 driver／scope／period_end／value／basis／
      rationale／evidence_refs（＋可選 accounting_basis／supersedes_id）；id 與 created_at 由程式產生。
    - `--retract <id>`：append 一筆撤回紀錄。

    ⚠ 這裡**不算任何財務數字**，也不驗證 evidence_refs 解析得到哪裡——解析在模型執行時做，
    解析不到的假設會被拒用並計數（INV-3），不會靜默生效。
    """
    from datetime import datetime, timezone

    from .fundamental.assumptions import assumption_record
    from .providers.assumptions import append_assumption_record, read_assumption_records

    try:
        resolved_ticker, company_id = _resolve_company(args.ticker)
    except AlphaError as exc:
        print(f"✗ {exc}", file=sys.stderr)
        return 2
    ticker = str(resolved_ticker)

    if args.add or args.retract:
        if args.add:
            spec = json.loads(Path(args.add).read_text(encoding="utf-8"))
            try:
                record = assumption_record(
                    company_id=str(company_id), ticker=ticker,
                    period_end=date.fromisoformat(str(spec["period_end"])),
                    driver=str(spec["driver"]), scope=str(spec.get("scope") or ""),
                    value=float(spec["value"]), basis=str(spec["basis"]),
                    rationale=str(spec.get("rationale") or ""),
                    evidence_refs=list(spec.get("evidence_refs") or []),
                    accounting_basis=str(spec.get("accounting_basis") or "not_applicable"),
                    supersedes_id=spec.get("supersedes_id"),
                    author=str(spec.get("author") or "session"),
                    created_at=datetime.now(timezone.utc),
                    # Step 0.5：supporting／calibration／comparison 分開列；同期共識只能在後兩者。
                    calibration_refs=list(spec.get("calibration_refs") or []),
                    comparison_refs=list(spec.get("comparison_refs") or []),
                    review_conditions=list(spec.get("review_conditions") or []),
                    # v3：這個值是怎麼決定的。spec 沒給就在 assumption_record 被拒——
                    # 未宣告不會被當成 independent（那會把佔位冒充成主張）。
                    derivation=spec.get("derivation"),
                    # V0：base（預設）或 variant（賭注的 overlay；三條規則由型別層擋）。
                    scenario=str(spec.get("scenario") or "base"),
                )
            except (KeyError, ValueError, TypeError, AlphaError) as exc:
                print(f"✗ 假設不合法：{exc}", file=sys.stderr)
                return 2
        else:
            existing, _ = read_assumption_records(ticker)
            target = next((r for r in existing if r.assumption_id == args.retract), None)
            if target is None:
                print(f"✗ ledger 裡沒有 {args.retract}", file=sys.stderr)
                return 2
            record = assumption_record(
                company_id=target.company_id, ticker=ticker, period_end=target.period.end,
                driver=target.driver, scope=target.scope, value=target.value, basis=target.basis,
                rationale=str(args.rationale or "retracted"), evidence_refs=target.evidence_refs,
                accounting_basis=target.accounting_basis, supersedes_id=target.assumption_id,
                retracted=True, created_at=datetime.now(timezone.utc),
                # 撤回紀錄沿用舊 refs、不補角色——它只是一個「撤回」標記，不是新的 provenance 主張。
                legacy_roles=True,
                # ⚠ 必須沿用被撤回那筆的 scenario。漏了它會預設成 base，而型別層正確地擋下
                # 跨 scenario supersede，結果是 **variant／downside 一旦寫錯就撤不回**
                # （2026-09-19 實測撞到）。這個分支寫於只有 base 的時期，scenario 加入後沒跟上。
                scenario=target.scenario,
            )
        try:
            path = append_assumption_record(
                record, allow_new_scope=bool(getattr(args, "allow_new_scope", False)))
        except AlphaError as exc:
            print(f"✗ {exc}", file=sys.stderr)
            return 2
        print(f"✓ {record['assumption_id']} → {path}")
        print("  下一步：python -m briefing alpha-card "
              f"{ticker} 會在模型執行時解析 evidence_refs；解析不到會被拒用並計數")
        return 0

    records, errors = read_assumption_records(ticker)
    if args.format == "json":
        payload = [{
            "assumption_id": r.assumption_id, "period": r.period.label,
            "period_end": r.period.end.isoformat(), "driver": r.driver, "scope": r.scope,
            "value": r.value, "unit": r.unit, "basis": r.basis,
            "accounting_basis": r.accounting_basis, "created_at": r.created_at.isoformat(),
            "author": r.author, "supersedes_id": r.supersedes_id, "retracted": r.retracted,
            "evidence_refs": list(r.evidence_refs), "rationale": r.rationale,
        } for r in records]
        print(json.dumps({"ticker": ticker, "records": payload, "parse_errors": errors},
                         ensure_ascii=False, indent=2))
        return 0
    print(f"# {ticker} OperatingAssumption ledger（{len(records)} 筆，解析失敗 {len(errors)}）")
    for r in records:
        mark = "（已撤回）" if r.retracted else ""
        mark += "" if r.scenario == "base" else f"〔{r.scenario}〕"
        print(f"- {r.assumption_id} {r.period.label} {r.driver}[{r.scope}] = {r.value} {r.unit}"
              f" 〔{r.basis}｜{r.accounting_basis}〕 created {r.created_at.date()}{mark}")
        print(f"    {r.rationale[:160]}")
        print(f"    證據：{', '.join(r.evidence_refs[:3])}")
    for error in errors:
        print(f"- ⚠ 解析失敗：{error}")
    return 0


# ⚠ **2026-09-23（Phase 0 Step 0b.1b，C／H 組）：`cmd_valuation`（ValuationAssumption ledger）與
# `cmd_horizon`（HorizonAssumption ledger）兩個子命令退役。** 兩本 ledger 的檔案留在
# `library/private/alpha/{valuation,horizon}/`（private append-only，L10），但沒有任何讀寫入口與消費端——
# 估值鏈整條退役，「已定價嗎」由財務三題回答（Phase 3）。


def cmd_brief(args: argparse.Namespace) -> int:
    """投資人短評 ledger 的讀寫入口（2026-09-15；**Phase 3 Step 3.4 起新寫一律 v2**）。

    - `--list`：列出 ledger 全部紀錄。
    - `--add spec.json`：append 一筆 v2。spec：`{"slots": {"demand": {"text": …, "evidence_refs": […]}, …},
      "rides": […], "disproof": […], "answers": {…}, "candidate_state": {…}, "history_not_comparable": null,
      "acknowledged_touched": […], "confirm": […], "supersedes_id": …, "note": …}`（形狀見 `python -m alpha research <T>` packet 的
      `brief_frame.spec_shape`）。選填 `"depth_check": {…}`（深挖清單，鍵與四種寫法見 `alpha.narrative.depth_check`；
      2026-11-03 第 18＋16 條起是**加碼條件**、**存進敘事**（有寫才進 id，之前的紀錄 id 不變）——可開或已持有的檔還沒查的
      項目 ⑤「加碼條件還沒查」會數；宣告可開或有寫清單時印一行還缺哪幾項）。選填 `"restates": "<brief_id>"`：
      只改字面值的換版宣告重述哪一版——判斷日與正文版沿用那一版，不因改字歸零（failure log #121；寫入端核對是同一條鏈上的
      祖先、候選狀態與 answers 都沒變）。
      寫入當下檢查讀圖現行、供給側、watch、answers、可開的起始門，不過就整筆拒收並逐條說明；
      通過後 `disproof[]` 自動登記成語意 watch（已在盯的只連結）、`confirm[]`（加碼條件，Phase 7 Step 7.0d）各登記一筆
      `condition_role=confirm` 的語意 watch；舊版還 active 的 `brief:` watch，條件逐字沒變的沿用（改掛到新版、id 不變，
      輸出的 `relinked`），其餘收掉。
    - `--retract <id>`：append 一筆撤回紀錄（沿用被撤那筆的版本；撤回 v2 只收它登記、還 active 的 watch）。
    """
    from datetime import datetime, timezone

    from .narrative import RECORD_VERSION_V2, brief_record
    from .providers.briefs import WriteContext, read_brief_records, write_brief

    try:
        resolved_ticker, company_id = _resolve_company(args.ticker)
    except AlphaError as exc:
        print(f"✗ {exc}", file=sys.stderr)
        return 2
    ticker = str(resolved_ticker)
    if args.add or args.retract:
        if args.add:
            # 組要在這條鏈第一份敘事之前定義（plan 7.1 ④；failure log #26：10-05 散熱四檔照佇列寫了敘事、組晚落地，
            # 已定價的相對比較沒有事先登記的參照）。只擋「第一份、而且它的組提案還在 pq2」——寫過的重寫不擋。
            from .providers.closure import first_narrative_awaiting_cohort

            waiting = first_narrative_awaiting_cohort(ticker)
            if waiting is not None:
                print(f"✗ {ticker} 還沒有任何敘事，而它所屬的主題等權組提案 [{waiting}] 還沒落地——"
                      f"先請使用者 go [{waiting}]、跑 `python -m engine_b.todo complete-theme-cohort {waiting}`，"
                      "再寫第一份敘事（組要在第一份敘事之前定義）", file=sys.stderr)
                return 2
            spec = json.loads(Path(args.add).read_text(encoding="utf-8"))
            try:
                record = brief_record(
                    company_id=str(company_id), ticker=ticker, slots=spec["slots"],
                    supersedes_id=spec.get("supersedes_id"), author=str(spec.get("author") or "session"),
                    context_digest=spec.get("context_digest"), note=str(spec.get("note") or ""),
                    created_at=datetime.now(timezone.utc), record_version=RECORD_VERSION_V2,
                    rides=spec.get("rides") or (), disproof=spec.get("disproof") or (),
                    answers=spec.get("answers"), candidate_state=spec.get("candidate_state"),
                    history_not_comparable=spec.get("history_not_comparable"),
                    acknowledged_touched=spec.get("acknowledged_touched") or (),
                    confirm=spec.get("confirm") or (), restates=spec.get("restates"),
                    depth_check=spec.get("depth_check"))
            except (KeyError, ValueError, TypeError, AlphaError) as exc:
                print(f"✗ 短評不合法：{exc}", file=sys.stderr)
                return 2
        else:
            existing, _ = read_brief_records(ticker)
            target = next((r for r in existing if r.brief_id == args.retract), None)
            if target is None:
                print(f"✗ ledger 裡沒有 {args.retract}", file=sys.stderr)
                return 2
            v2 = {}
            if target.record_version == RECORD_VERSION_V2:
                v2 = {"rides": [r.as_dict() for r in target.rides], "disproof": [d.as_dict() for d in target.disproof],
                      "answers": target.answers.as_dict() if target.answers else None,
                      "candidate_state": target.candidate_state.as_dict() if target.candidate_state else None,
                      "history_not_comparable": (target.history_not_comparable.as_dict()
                                                 if target.history_not_comparable else None),
                      "acknowledged_touched": [a.as_dict() for a in target.acknowledged_touched],
                      "confirm": [c.as_dict() for c in target.confirm],
                      "depth_check": dict(target.depth_check) or None}
            record = brief_record(
                company_id=target.company_id, ticker=ticker,
                slots=[{"key": s.key, "text": s.text, "evidence_refs": list(s.evidence_refs)} for s in target.slots],
                supersedes_id=target.brief_id, retracted=True, author=target.author,
                note=str(args.rationale or "retracted"), created_at=datetime.now(timezone.utc),
                record_version=target.record_version, **v2)
        try:
            # 「今天」由 provider 取排程時區的今天（與 daily、`settle_due` 同一個定義；R2-a 覆核 non-blocking #1）——
            # alpha 核心不得直接 import engine_b（tests/test_layer_separation.py）。
            ctx = WriteContext.load(ticker)
            result = write_brief(record, ctx=ctx)
        except (AlphaError, ValueError) as exc:
            print(f"✗ {exc}", file=sys.stderr)
            return 2
        print(f"✓ {record['brief_id']} → {result['path']}")
        print(f"  watch：新登 {len(result['registered'])}｜連結既有 {len(result['linked'])}"
              f"｜沿用舊版 {len(result.get('relinked') or ())}｜收掉舊版 {len(result['consumed'])}"
              f"｜處置 {len(result['acknowledged'])}｜加碼條件新登 {len(result.get('confirm_registered') or ())}")
        for notice in result.get("notices") or ():
            print(f"  ⚠ {notice}")
        # 深挖清單（2026-10-31 failure log #119；2026-11-03 起是加碼條件、存進敘事）：宣告可開或有寫清單就印還缺哪幾項——
        # 只印；形狀不合由契約擋、引用指不回由寫入端擋
        if args.add and (((spec.get("candidate_state") or {}).get("state")) == "open" or spec.get("depth_check")):
            from .narrative.depth_check import depth_check_lines

            for line in depth_check_lines(spec.get("depth_check")):
                print(line)
        # 清單沒抄（2026-11-04 R2）：取代上一版時，上一版查過、這一版沒寫成查過的項目——⑤ 會把那一檔數回去；只印、不擋
        if args.add and record.get("supersedes_id"):
            from .narrative.depth_check import dropped_checks_line

            previous = next((r for r in read_brief_records(ticker)[0] if r.brief_id == record["supersedes_id"]), None)
            dropped = dropped_checks_line(previous.depth_check_map if previous is not None else None,
                                          spec.get("depth_check"))
            if dropped:
                print(dropped)
        # 逾期型反證（2026-11-03 盲點修法第 10 條②）：宣告可開、或候選板上是已持有，一條都沒有就提醒——只印、不擋
        if args.add:
            from .providers.candidates import deadline_reminder, held_on_board

            reminder = deadline_reminder(record, held=held_on_board(ticker))
            if reminder:
                print(reminder)
        # 換版收據（failure log #32；plan 2026-11-10-001 G，使用者 11-10 選 A）：上一版之後進池、這一版沒指到的一手——只印、不擋
        if args.add:
            try:
                from .providers.unread_primary import previous_written_at, receipt_lines, unread_primary

                previous = previous_written_at(read_brief_records(ticker)[0], str(record["brief_id"]))
                for line in receipt_lines(unread_primary(record, previous)):
                    print(line)
            except Exception as exc:  # noqa: BLE001 — 收據沒比成不擋已寫好的敘事，但要說出來（不是比了沒有）
                print(f"  一手（上一版之後進池）：這次沒比成（{type(exc).__name__}: {str(exc)[:80]}）")
        _refresh_after_write([ticker], source="brief")
        # 首頁卡片的一句做什麼（2026-10-28）：寫敘事的這一刻最知道它做什麼——沒寫過就在這裡提醒，不靠人記得（L14）
        if not args.retract:
            try:
                from .providers.taglines import current_taglines

                if str(record.get("company_id")) not in current_taglines()[0]:
                    print(f"  ⚠ 首頁還沒有它的介紹：python -m alpha taglines --add spec.json"
                          f"（[{{\"ticker\": \"{ticker}\", \"short_name\": …, \"text\": ≤14 字做什麼}}]）")
            except Exception:  # noqa: BLE001 — 提醒讀不到不擋敘事寫入
                pass
        return 0
    if getattr(args, "show", None):
        # 讀一版全文（failure log #152）：不必再直接開 jsonl——寫入端記下的已定價① 預設遮掉，--prices 拿原樣
        from .price_mask import PRICES_HINT, PRICES_SHOWN, mask_brief_record
        from .providers.briefs import raw_record

        raw = raw_record(ticker, None if args.show == "current" else args.show)
        if raw is None:
            print(f"✗ {ticker} " + ("沒有現行的敘事（沒寫過，或最新一筆是撤回）" if args.show == "current"
                                    else f"的 ledger 裡沒有 {args.show}"), file=sys.stderr)
            return 2
        print(PRICES_SHOWN if args.prices else PRICES_HINT)
        print(json.dumps(raw if args.prices else mask_brief_record(raw), ensure_ascii=False, indent=2))
        return 0
    records, errors = read_brief_records(ticker)
    if args.format == "json":
        print(json.dumps({"ticker": ticker, "records": [
            {"brief_id": r.brief_id, "created_at": r.created_at.isoformat(), "retracted": r.retracted,
             "supersedes_id": r.supersedes_id, "slots": [{"key": s.key, "text": s.text, "evidence_refs": list(s.evidence_refs)} for s in r.slots]}
            for r in records], "parse_errors": errors}, ensure_ascii=False, indent=2))
        return 0
    print(f"# {ticker} 投資人短評 ledger（{len(records)} 筆，解析失敗 {len(errors)}）")
    for r in records:
        mark = "（已撤回）" if r.retracted else ""
        print(f"- {r.brief_id} created {r.created_at.date()}{mark}")
        for s in r.slots:
            print(f"    {s.key}：{s.text[:120]}")
    return 0


def cmd_abstention(args: argparse.Namespace) -> int:
    """Abstention ledger 的讀寫入口（Step 5：**「刻意不主張」是研究結論，不是待辦**）。

    - `--list`：列出 ledger 全部紀錄（含已撤回者，稽核用）。
    - `--add spec.json`：append 一筆。spec 必須明寫 `layer`／`subject`／`reason`／`revisit_when`；
      可選 `period_end`／`evidence_refs`／`supersedes_id`／`author`。
    - `--retract <id>`：append 一筆撤回紀錄（撤回後該格回到 `not_yet_recorded`）。

    ⚠ **它不會產生任何數字。** `Abstention` 在 import 當下就被掃描，長出 value／target／multiple
    之類的欄位是 import 失敗——所以不可能用它偷渡一個估值。宣告後 fair value 仍然缺席、
    readiness 仍然 blocked；改變的只有「為什麼缺席」這句話。
    """
    from datetime import date, datetime, timezone

    from .abstention.contracts import ABSTENTION_LAYERS, ABSTENTION_SUBJECTS, abstention_record
    from .providers.abstentions import append_abstention_record, read_abstention_records

    try:
        resolved_ticker, company_id = _resolve_company(args.ticker)
    except AlphaError as exc:
        print(f"✗ {exc}", file=sys.stderr)
        return 2
    ticker = str(resolved_ticker)

    if args.add or args.retract:
        if args.add:
            spec = json.loads(Path(args.add).read_text(encoding="utf-8"))
            try:
                record = abstention_record(
                    company_id=str(company_id), ticker=ticker,
                    layer=str(spec["layer"]), subject=str(spec["subject"]),
                    reason=str(spec.get("reason") or ""), revisit_when=str(spec.get("revisit_when") or ""),
                    period_end=(date.fromisoformat(str(spec["period_end"])[:10]) if spec.get("period_end") else None),
                    evidence_refs=list(spec.get("evidence_refs") or []),
                    supersedes_id=spec.get("supersedes_id"),
                    author=str(spec.get("author") or "user"), created_at=datetime.now(timezone.utc),
                )
            except (KeyError, ValueError, TypeError, AlphaError) as exc:
                print(f"✗ abstention 不合法：{exc}", file=sys.stderr)
                return 2
        else:
            existing, _ = read_abstention_records(ticker)
            target = next((r for r in existing if r.abstention_id == args.retract), None)
            if target is None:
                print(f"✗ ledger 裡沒有 {args.retract}", file=sys.stderr)
                return 2
            record = abstention_record(
                company_id=target.company_id, ticker=ticker, layer=target.layer, subject=target.subject,
                reason=target.reason, revisit_when=target.revisit_when, period_end=target.period_end,
                evidence_refs=list(target.evidence_refs), supersedes_id=target.abstention_id, retracted=True,
                author=target.author, created_at=datetime.now(timezone.utc),
            )
        try:
            path = append_abstention_record(record)
        except AlphaError as exc:
            print(f"✗ {exc}", file=sys.stderr)
            return 2
        print(f"✓ {record['abstention_id']} → {path}")
        print(f"  下一步：python -m briefing analyst-view {ticker}"
              "（fair value 仍然缺席——改變的是「為什麼」，不是有沒有）")
        return 0

    records, errors = read_abstention_records(ticker)
    if args.format == "json":
        print(json.dumps({"ticker": ticker, "records": [r.to_display() for r in records],
                          "parse_errors": errors,
                          "layers": list(ABSTENTION_LAYERS),
                          "subjects": {k: list(v) for k, v in ABSTENTION_SUBJECTS.items()}},
                         ensure_ascii=False, indent=2))
        return 0
    print(f"# Abstention ledger — {ticker}（{len(records)} 筆；解析失敗 {len(errors)} 行）")
    if not records:
        print("（空）——這一檔沒有任何「刻意不主張」宣告；缺席一律讀成 not_yet_recorded（還沒做）")
    for r in records:
        mark = "（已撤回）" if r.retracted else ""
        period = r.period_end.isoformat() if r.period_end else "不綁期間"
        print(f"- `{r.abstention_id}`{mark} {r.layer}／{r.subject}｜{period}｜宣告於 {r.created_on.isoformat()}")
        print(f"  - 為什麼不主張：{r.reason}")
        print(f"  - 什麼會改寫它：{r.revisit_when}")
    for line in errors:
        print(f"- ⚠ 解析失敗：{line}")
    return 0


def _register_watches(record: dict, register) -> int:
    """讀圖寫入之後的等待登記（Phase 1 Step 1.5）。失敗就大聲說、非零離開——ledger 已寫、watch 沒登記，
    `--register-watches` 可冪等重跑。"""
    try:
        summary = register(record)
    except Exception as exc:  # noqa: BLE001
        print(f"✗ 讀圖已寫入，但等待登記失敗：{type(exc).__name__}: {exc}"
              f"——修好後跑 `python -m alpha structure-reading {record.get('node')} --register-watches`",
              file=sys.stderr)
        return 1
    print(f"  反證 watch 登記 {len(summary['registered'])}、被取代收掉 {len(summary['consumed'])}；"
          f"客戶重讀 watch 登記 {len(summary['reread_registered'])}、已重讀收掉 {len(summary['reread_consumed'])}"
          f"；觸及已處置 {len(summary['touched_handled'])}")
    print("  下一步：python -m webapp materialize --structure-readings"
          "（心跳第 2 段才看得到它的 staleness）")
    return 0


def ledger_lines(node: str) -> list[str]:
    from .providers.structure_readings import ledger_path

    path = ledger_path(node)
    return [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()] if path.is_file() else []


def cmd_structure_reading(args: argparse.Namespace) -> int:
    """結構讀圖 ledger 的讀寫入口（Q5，2026-09-17）——**存輸入，不存結論**。

    - `--list`（預設）：列出這個節點的全部紀錄（含已撤回者，稽核用）。
    - `--check`：跟**現在的圖**比一次，印 status 與分級後的變化（唯讀，不寫任何東西）。
    - `--add spec.json`：append 一筆。spec 必須明寫 `unit`／`kind`／`reading`／`expires`；
      可選 `tickers`／`author`／`supersedes_id`／`disproof`／`citations`。
      ⚠ **快照由本命令自己跑 `query.structure` 產生**，spec 不得夾帶——手組的快照偵測不了
      「多了一條我當初沒讀到的邊」，而那正是這本 ledger 存在的理由。
      ⚠ v3（2026-09-25）：`citations` 由本命令對**同一次查詢**的圖上逐字核對，對不上就整筆拒收並逐條說明。
    - `--retract <id>`：append 一筆撤回紀錄。
    - `--unit layer|socket`：只看這個單位（`--list`／`--check`／`--register-watches`；預設兩種都列）。

    ⚠ 它**不 gate 任何東西**：不濾候選、不改排序、不給尺寸。讀圖是寫賭注的輸入（L15-2）。
    """
    from datetime import date, datetime, timezone

    from .providers.structure_readings import (
        anchor_series, append_reading_record, entity_alias_map, entrant_notices, evidence_rank, evidence_splits,
        fetch_structure_snapshot, fetch_structure_snapshot_with_quotes, read_reading_records, register_reading_watches,
    )
    from .structure_reading import (
        READING_KINDS, READING_UNITS, needs_reread, reading_status, select_readings, structure_reading_record,
    )

    node = str(args.node)
    records, errors = read_reading_records(node)
    units = [args.unit] if getattr(args, "unit", None) else list(READING_UNITS)

    if args.add or args.retract:
        quotes = None
        related = None
        if args.add:
            spec = json.loads(Path(args.add).read_text(encoding="utf-8"))
            if "structure" in spec or "angles" in spec or "result_digest" in spec:
                print("✗ spec 不得夾帶快照——快照必須由本命令現跑 query.structure 產生", file=sys.stderr)
                return 2
            if not spec.get("unit"):
                print(f"✗ spec 必須寫 unit（{'／'.join(READING_UNITS)}）——讀的是一層還是一格插槽由寫的人宣告，"
                      "程式不替你補", file=sys.stderr)
                return 2
            # ⚠ 走 providers，不直接 import query：alpha/ 的契約與模型層不得依賴外部世界
            # （`tests/test_layer_separation.py`；2026-09-17 它真的擋下過一次）。
            structure, quotes, related = fetch_structure_snapshot_with_quotes(node)
            try:
                record = structure_reading_record(
                    node=node, structure=structure, unit=str(spec["unit"]),
                    kind=str(spec["kind"]), reading=str(spec.get("reading") or ""),
                    expires=date.fromisoformat(str(spec["expires"])[:10]),
                    tickers=list(spec.get("tickers") or []),
                    supersedes_id=spec.get("supersedes_id"),
                    author=str(spec.get("author") or "user"), created_at=datetime.now(timezone.utc),
                    disproof=spec.get("disproof"), citations=spec.get("citations"),
                )
            except (KeyError, ValueError, TypeError, AlphaError) as exc:
                print(f"✗ 讀圖紀錄不合法：{exc}", file=sys.stderr)
                return 2
        else:
            target = next((r for r in records if r.reading_id == args.retract), None)
            if target is None:
                print(f"✗ ledger 裡沒有 {args.retract}", file=sys.stderr)
                return 2
            record = structure_reading_record(
                node=node, structure=fetch_structure_snapshot(node), unit=target.unit,
                kind=target.kind, reading=target.reading,
                expires=target.expires, tickers=list(target.tickers),
                supersedes_id=target.reading_id, retracted=True,
                author=target.author, created_at=datetime.now(timezone.utc),
            )
        # 反證寫「新進」、圖上 develops 這一層的公司不在 entities（2026-11-10，failure log #143）——只印、不擋；
        # append 之前算好：算不成只印一行，不能讓 append 之後的等待登記跟著沒跑
        try:
            notices = entrant_notices(record) if args.add else []
        except Exception as exc:  # noqa: BLE001
            notices = [f"新進者那一項這次沒核成（{type(exc).__name__}: {str(exc)[:80]}）——只是提示，寫入照常"]
        try:
            path = append_reading_record(record, quotes=quotes, related=related)
        except AlphaError as exc:
            print(f"✗ {exc}", file=sys.stderr)
            return 2
        print(f"✓ {record['reading_id']}（{record['unit']}）→ {path}")
        for line in notices:
            print(f"  ⚠ {line}")
        code = _register_watches(record, register_reading_watches)
        _refresh_after_write([str(t) for t in record.get("tickers") or ()], source="reading", readings=True)
        return code

    today = date.today()
    current_by_unit = {u: r for u, r in select_readings(records, today=today).items() if u in units}

    if getattr(args, "register_watches", False):
        # 冪等補登記：append 之後登記失敗（或更早的紀錄）時，以每個單位現行那一份重跑等待登記。
        if not current_by_unit:
            print("✗ 沒有現行的讀圖紀錄可以登記", file=sys.stderr)
            return 2
        code = 0
        for current in current_by_unit.values():
            raw = next(json.loads(line) for line in ledger_lines(node)
                       if json.loads(line).get("reading_id") == current.reading_id)
            code = max(code, _register_watches(raw, register_reading_watches))
        return code

    statuses: dict[str, dict] = {}
    if args.check:
        if not current_by_unit:
            print("✗ 沒有現行的讀圖紀錄可以比對", file=sys.stderr)
            return 2
        aliases = entity_alias_map()          # 批次二 E4：與讀圖 artifact 同一個比對（合併換名不算變動）
        snapshot = fetch_structure_snapshot(aliases.get(node, node))
        rank = evidence_rank()
        series = anchor_series()
        statuses = {u: reading_status(r, snapshot, today=today, evidence_rank=rank, aliases=aliases,
                                      evidence_splits=evidence_splits(), anchor_series=series)
                    for u, r in current_by_unit.items()}

    shown = [r for r in records if r.unit in units]
    if args.format == "json":
        print(json.dumps({
            "node": node,
            "records": [{"reading_id": r.reading_id, "unit": r.unit, "kind": r.kind, "reading": r.reading,
                         "read_on": r.created_on.isoformat(), "expires": r.expires.isoformat(),
                         "tickers": list(r.tickers), "retracted": r.retracted,
                         "citations": [c.as_dict() for c in r.citations]} for r in shown],
            "current": {u: r.reading_id for u, r in current_by_unit.items()},
            "status": statuses, "parse_errors": errors,
            "kinds": dict(READING_KINDS), "units": dict(READING_UNITS),
        }, ensure_ascii=False, indent=2))
        return 0

    current_ids = {r.reading_id for r in current_by_unit.values()}
    print(f"# 結構讀圖 — {node}（{len(shown)} 筆；單位 {'／'.join(units)}；解析失敗 {len(errors)} 行）")
    if not shown:
        print("（空）——這個節點還沒有人寫過這個單位的讀圖紀錄。"
              f"先跑 `python -m query.structure {node} --quotes` 看五個角度與原文，再 --add 一筆。")
    for r in shown:
        mark = "（已撤回）" if r.retracted else ("（現行）" if r.reading_id in current_ids else "")
        print(f"- `{r.reading_id}`{mark} [{r.unit}] {r.kind}｜讀於 {r.created_on.isoformat()}"
              f"｜到期 {r.expires.isoformat()}｜關聯 {'、'.join(r.tickers) or '（未關聯標的）'}")
        print(f"  - 讀成什麼：{READING_KINDS.get(r.kind, r.kind)}")
        print(f"  - 憑什麼：{r.reading}")
        for c in r.citations:
            flag = "｜independent" if c.independent else ""
            print(f"  - 引用［{c.angle}］{c.edge[0]} {c.edge[1]} {c.edge[2]}：«{c.quote}»（{c.source_id}{flag}）")
    for line in errors:
        print(f"- ⚠ 解析失敗：{line}")
    for unit, status in statuses.items():
        print(f"\n## 跟現在的圖比 [{unit}]（{status['status']}）")
        print(f"- digest 變了：{status['digest_changed']}｜到期還有 {status['days_to_expiry']} 天"
              f"｜該重讀：{needs_reread(status)}")
        if status.get("reason"):
            print(f"- ⚠ {status['reason']}")
        for change in status["changes"]:
            flag = "｜**同時是 disproof 觸發**" if change["disproof_trigger"] else ""
            print(f"- [{change['grade']}] {change['angle']}／{change['kind']}：{change['detail']}{flag}")
        if not status["changes"]:
            print("- （沒有任何角度變動）")
    return 0


def cmd_theme_cohort(args: argparse.Namespace) -> int:
    """主題等權組（Phase 3 Step 3.3）：**唯讀**——列出各題材現行的組、查一檔屬於哪幾組。

    ⚠ 本命令不寫任何東西。成分是判斷：研究步驟以 `python -m engine_b.todo add-theme-cohort --spec <file>`
    把 spec 凍結進一個 pq2 編號；使用者 go 之後由 `python -m engine_b.todo complete-theme-cohort <n>`
    讀凍結的那一份、比對 digest 才寫 ledger（bare go 拒收）。
    """
    from .providers.theme_cohorts import THEME_COHORT_DIR, current_cohorts, memberships

    cohorts, errors = current_cohorts()
    if args.ticker:
        cohorts = memberships(args.ticker, cohorts)
    if args.format == "json":
        print(json.dumps({"cohorts": [{
            "cohort_id": c.cohort_id, "theme": c.theme, "decided_on": c.decided_on.isoformat(),
            "pq2_ref": c.pq2_ref, "reason": c.reason,
            "members": [{"ticker": m.ticker, "company_id": m.company_id, "reason": m.reason} for m in c.members],
            "excluded": [dict(e) for e in c.excluded]} for c in cohorts], "parse_errors": errors},
            ensure_ascii=False, indent=2))
        return 0
    if not cohorts:
        where = f"（{args.ticker} 不在任何一組）" if args.ticker else f"（{THEME_COHORT_DIR} 沒有任何紀錄）"
        print(f"主題等權組：0 組{where}——已定價②③會印 not_yet_recorded")
    for c in cohorts:
        print(f"## {c.theme}｜{c.cohort_id}｜決定於 {c.decided_on.isoformat()}（pq2 [{c.pq2_ref}]）｜{len(c.members)} 檔等權")
        print(f"理由：{c.reason}")
        for m in c.members:
            print(f"- {m.ticker}（{m.company_id}）：{m.reason}")
        for e in c.excluded:
            print(f"- ✗ 排除 {e.get('name')}：{e.get('reason')}")
    if errors:
        print(f"⚠ 解析失敗 {len(errors)} 行：" + "；".join(errors[:3]))
    return 0


def cmd_layer_note(args: argparse.Namespace) -> int:
    """層說明 ledger 的讀寫入口（個股頁 plan S4a；2026-10-07）——一個薄層或技術轉換一份，同層每一頁共用。

    - `--list`（預設）：列出這個節點的全部紀錄（含已撤回、已被取代者；標出現行那一份）。
    - `--add spec.json`：append 一筆。spec：`unit`（layer／transition）、`title`、`expires`（重讀日）、`reread_reason`、
      `sections`（physics／variants／selection，各 `text`＋`citations`）、`claims[]`（L7 三件套＋`entities`＋`evidence`＋`citations`）、
      選填 `supersedes_id`（換版）、`body_ref`（全文 markdown）。出處只認 `raw:<library/raw 的檔名>`／`lead:<id>`，寫入端核對指得回去
      （圖上 SourceDoc id 不一定等於檔名——failure log #37）；
      成功後每條主張登記一筆語意 watch（`layer_note:<note_id>#<n>`），換版時舊版的條件收掉。
    - `--retract <note_id>`：append 一筆撤回紀錄（它的 watch 一併收掉）。
    - `--register-watches`：以現行那一份冪等重跑 watch 登記（append 之後登記失敗時用）。

    ⚠ 它**不 gate 任何東西**：不濾候選、不排序、不給尺寸（AGENTS 消費契約：讀圖與敘事是研究判斷）。
    """
    from datetime import datetime, timezone

    from .layer_note import EVIDENCE_LABELS, SECTION_LABELS, layer_note_record, select_current
    from .providers.layer_notes import ledger_path, read_note_records, register_note_watches, write_note

    node = str(args.node)
    records, errors = read_note_records(node)

    def _register(record: dict) -> int:
        try:
            summary = register_note_watches(record)
        except Exception as exc:  # noqa: BLE001 — 紀錄已寫進去；登記失敗要說清楚怎麼補，不得安靜（INV-3）
            print(f"⚠ 紀錄已寫入，但 watch 登記失敗（{type(exc).__name__}: {exc}）——修好後跑 "
                  f"`python -m alpha layer-note {node} --register-watches`", file=sys.stderr)
            return 1
        print(f"  主張 watch 新登 {len(summary['registered'])}、舊版條件收掉 {len(summary['consumed'])}")
        return 0

    if args.add or args.retract:
        stamp = datetime.now(timezone.utc)
        if args.add:
            spec = json.loads(Path(args.add).read_text(encoding="utf-8"))
            if spec.get("node") and str(spec["node"]) != node:
                print(f"✗ spec 的 node（{spec['node']}）與命令列（{node}）不一致——節點只寫在命令列", file=sys.stderr)
                return 2
            try:
                record = layer_note_record({**spec, "node": node}, created_at=stamp,
                                           author=str(spec.get("author") or "session"))
            except (KeyError, ValueError, TypeError, AlphaError) as exc:
                print(f"✗ 層說明不合法：{exc}", file=sys.stderr)
                return 2
        else:
            target = next((r for r in records if r.note_id == args.retract), None)
            if target is None:
                print(f"✗ ledger 裡沒有 {args.retract}", file=sys.stderr)
                return 2
            record = layer_note_record({"node": node, "unit": target.unit, "title": target.title, "retracted": True,
                                        "supersedes_id": target.note_id, "sections": {}, "claims": []},
                                       created_at=stamp, author=target.author)
        # 唯一的寫入入口（R2 C1）：先在 registry 副本上預演 watch 登記，失敗就整筆拒收、ledger 不動
        try:
            result = write_note(record)
        except AlphaError as exc:
            print(f"✗ {exc}", file=sys.stderr)
            return 2
        print(f"✓ {record['note_id']}（{record['unit']}）→ {result['path']}")
        print(f"  主張 watch 新登 {len(result['registered'])}、舊版條件收掉 {len(result['consumed'])}")
        return 0

    if getattr(args, "register_watches", False):
        current = select_current(records)
        if current is None:
            print("✗ 沒有現行的層說明可以登記", file=sys.stderr)
            return 2
        path = ledger_path(node)
        raw = next(json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()
                   if line.strip() and json.loads(line).get("note_id") == current.note_id)
        return _register(raw)

    current = select_current(records)
    if args.format == "json":
        path = ledger_path(node)
        lines = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()
                 if line.strip()] if path.is_file() else []
        print(json.dumps({"node": node, "current": current.note_id if current else None, "records": lines,
                          "parse_errors": errors}, ensure_ascii=False, indent=2))
        return 0
    print(f"# 層說明：{node}（{len(records)} 筆；現行 {current.note_id if current else '—'}）")
    for r in records:
        mark = "▶ 現行" if current is not None and r.note_id == current.note_id else (
            "撤回" if r.retracted else "已被取代")
        day = r.created_at.date().isoformat()
        if r.retracted:
            print(f"- {r.note_id}｜{day}｜{mark}（撤回 {r.supersedes_id}）")
            continue
        levels = sorted({c.evidence for s in r.sections.values() for c in s.citations})
        print(f"- {r.note_id}｜{day}｜{mark}｜{r.title}｜重讀日 {r.expires}｜主張 {len(r.claims)} 條｜"
              f"段：{'、'.join(SECTION_LABELS[k] for k in r.sections)}｜證據等級：{'、'.join(EVIDENCE_LABELS[x] for x in levels)}")
    if errors:
        print(f"⚠ 解析失敗 {len(errors)} 行：" + "；".join(errors[:3]))
    return 0


def cmd_layer_reps(args: argparse.Namespace) -> int:
    """層代表公司宣告 ledger 的讀寫入口（個股頁 S3c；使用者 2026-10-09 ②A）——研究替一層宣告用誰的營收代表這一層的成長。

    - `--list`（預設）：列出這個節點的全部紀錄（標出現行那一份）。
    - `--add spec.json`：append 一筆。spec：`expires`（重看日）、`reread_reason`、`representatives[]`
      （每家 `company_id`〔co:*〕、`scope`〔whole_company／segment〕、scope=segment 時 `segment`〔分部名稱，要逐字出現在引文裡〕、
      `why`〔≥20 字：為什麼代表、不能代表什麼〕、`citations`〔同層說明：evidence＋ref＋quote〕）、換版時 `supersedes_id`。
    - `--retract <rep_id>`：append 一筆撤回紀錄（這一層回到「還沒宣告代表公司」）。

    ⚠ 不入圖、不 gate 任何東西；同一家同口徑只能代表一層（寫入端擋）。公司節點（co:*）不用宣告——直接用它自己的營收。
    """
    from datetime import datetime, timezone

    from .layer_rep import SCOPE_LABELS, layer_reps_record, select_current
    from .providers.layer_reps import ledger_path, read_records, write_declaration

    node = str(args.node)
    records, errors = read_records(node)
    if args.add or args.retract:
        stamp = datetime.now(timezone.utc)
        try:
            if args.add:
                spec = json.loads(Path(args.add).read_text(encoding="utf-8"))
                if spec.get("node") and str(spec["node"]) != node:
                    print(f"✗ spec 的 node（{spec['node']}）與命令列（{node}）不一致——節點只寫在命令列", file=sys.stderr)
                    return 2
                record = layer_reps_record({**spec, "node": node}, created_at=stamp, author=str(spec.get("author") or "session"))
            else:
                target = next((r for r in records if r.rep_id == args.retract), None)
                if target is None:
                    print(f"✗ ledger 裡沒有 {args.retract}", file=sys.stderr)
                    return 2
                record = layer_reps_record({"node": node, "retracted": True, "supersedes_id": target.rep_id,
                                            "representatives": []}, created_at=stamp, author=target.author)
            path = write_declaration(record)
        except (KeyError, ValueError, TypeError, AlphaError) as exc:
            print(f"✗ {exc}", file=sys.stderr)
            return 2
        print(f"✓ {record['rep_id']} → {path}")
        for rep in record["representatives"]:
            scope = SCOPE_LABELS.get(rep["scope"], rep["scope"]) + (f"（{rep['segment']}）" if rep.get("segment") else "")
            print(f"  - {rep['company_id']}｜{scope}" + ("｜分部還沒有季序列：頁上會照寫缺席" if rep["scope"] == "segment" else ""))
        return 0

    current = select_current(records)
    if args.format == "json":
        path = ledger_path(node)
        lines = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()] \
            if path.is_file() else []
        print(json.dumps({"node": node, "current": current.rep_id if current else None, "records": lines,
                          "parse_errors": errors}, ensure_ascii=False, indent=2))
        return 0
    print(f"# 層代表公司：{node}（{len(records)} 筆；現行 {current.rep_id if current else '—'}）")
    for r in records:
        mark = "▶ 現行" if current is not None and r.rep_id == current.rep_id else ("撤回" if r.retracted else "已被取代")
        reps = "、".join(f"{x.company_id}（{SCOPE_LABELS.get(x.scope, x.scope)}{'：' + x.segment if x.segment else ''}）"
                        for x in r.representatives) or "—"
        print(f"- {r.rep_id}｜{r.created_at.date().isoformat()}｜{mark}｜{reps}｜重看日 {r.expires}")
    if errors:
        print(f"⚠ 解析失敗 {len(errors)} 行：" + "；".join(errors[:3]))
    return 0


def cmd_taglines(args: argparse.Namespace) -> int:
    """首頁卡片的短名與一句做什麼（2026-10-28 使用者：「10 字左右的介紹吧。不然我也不會點進去」）。

    - `--list`（預設）：每家現行那一筆。
    - `--add spec.json`：整批 append。spec：`[{"ticker", "short_name", "text"}, …]`（或 `{"items": […]}`）。
      名冊、字數（做什麼 ≤ 14、短名 ≤ 10）、禁字由本命令核對，任一筆不過整批拒收。

    ⚠ 只寫做什麼、不寫判斷；不 gate 任何東西。寫完要重跑 `python -m webapp materialize` 首頁才看得到。
    """
    from .providers.taglines import current_taglines, write_taglines

    if args.add:
        try:
            spec = json.loads(Path(args.add).read_text(encoding="utf-8"))
            items = spec.get("items") if isinstance(spec, dict) else spec
            if not isinstance(items, list):
                raise ValueError("spec 要是一個 list，或 {\"items\": [...]}")
            written = write_taglines(items, author=str((spec.get("author") if isinstance(spec, dict) else None)
                                                       or "session"))
        except (KeyError, ValueError, TypeError, AlphaError) as exc:
            print(f"✗ {exc}", file=sys.stderr)
            return 2
        print(f"✓ 寫入 {len(written)} 筆（重跑 `python -m webapp materialize` 首頁才看得到）")
        for rec in written:
            print(f"  - {rec['ticker']}｜{rec['short_name']}｜{rec['text']}" + ("（換版）" if rec.get("supersedes_id") else ""))
        return 0
    current, errors = current_taglines()
    rows = sorted(current.values(), key=lambda r: r["ticker"])
    if args.format == "json":
        print(json.dumps({"current": rows, "parse_errors": errors}, ensure_ascii=False, indent=2))
        return 0
    print(f"# 首頁介紹（現行 {len(rows)} 家）")
    for r in rows:
        print(f"- {r['ticker']}｜{r['short_name']}｜{r['text']}｜{r['created_at'][:10]}")
    if errors:
        print(f"⚠ 解析失敗 {len(errors)} 行：" + "；".join(errors[:3]))
    return 0


def cmd_stories(args: argparse.Namespace) -> int:
    """個股頁的故事層（2026-10-29 使用者：「理由太冗長看不完」，同時「還是很 appreciate 這種說故事的方式」）。

    - `--list`（預設）：現行的故事（給 TICKER 就只列那一檔，印每一格）。
    - `--check spec.json`：乾跑——跟 `--add` 同一份核對，不寫檔。
    - `--add spec.json`：一筆或一批（`[…]` 或 `{"items": […]}`）；每筆 `{ticker, brief_id, slots, evidence, candidate}`。
      **先全部核對、全過才寫**（任一筆不過整批不寫，逐筆說原因）。選填 `bet`＝賭注句
      `{stake: 押哪個量, doubling: 翻倍要哪個營業數字到多少、最晚哪一份文件看得到, disproof: 第幾條反證}`（2026-11-22）。
    - `--bet-only`（搭配 `--check`／`--add`）：每筆只給 `{ticker, bet}`——故事其他格沿用現行那一筆，只加或換賭注句。
    - `--hero-only`（搭配 `--check`／`--add`）：每筆只給 `{ticker, hero}`——`hero`＝淺寫頁首 `{title, paragraphs: [三到四段]}`，
      每句句尾帶來源標記〔自述〕〔買方〕〔第三方〕〔推一步〕〔網路〕（2026-11-27「走2」）。
    - `--gaps`：現行敘事裡還沒有故事的（從沒寫／敘事換版、故事過期）——與待做清單 ⑤ 同一份判定。
    - `--hero-gaps`：可開與已持有裡還沒寫淺寫頁首的——與 ⑤「頁首還沒寫」同一份判定（讀候選板）。

    ⚠ 故事只是那一格的人話：依據照舊在敘事那一格；不 gate 任何東西、不改候選狀態。寫完重跑
    `python -m webapp materialize <TICKER>`（候選短標要再跑 `--candidates`）首屏才看得到。
    """
    from .narrative.story import DOUBLING_KIND_LABELS, doubling_kind
    from .providers.stories import (bet_only_spec, current_stories, gaps_now, hero_gaps, hero_only_spec, prepare_story,
                                    write_story)

    def _items(raw: Any) -> list[Any]:
        items = raw.get("items") if isinstance(raw, dict) and "items" in raw else raw
        return items if isinstance(items, list) else [items]

    if args.add or args.check:
        try:
            items = _items(json.loads(Path(args.add or args.check).read_text(encoding="utf-8")))
        except (OSError, ValueError) as exc:
            print(f"✗ spec 讀不到：{exc}", file=sys.stderr)
            return 2
        failed = 0
        specs: list[Any] = []
        for spec in items:
            ticker = str((spec or {}).get("ticker") or "") if isinstance(spec, dict) else ""
            try:
                if not ticker:
                    raise ValueError("每一筆都要寫 ticker")
                if args.bet_only and args.hero_only:
                    raise ValueError("--bet-only 與 --hero-only 一次只用一個")
                if args.bet_only:
                    # 只加（或換）賭注句：故事其他格沿用現行那一筆，一個字不動
                    if set(spec) - {"ticker", "bet"}:
                        raise ValueError("--bet-only 的每一筆只給 {ticker, bet}——故事其他格沿用現行那一筆")
                    spec = bet_only_spec(ticker, spec.get("bet"))
                if args.hero_only:
                    if set(spec) - {"ticker", "hero"}:
                        raise ValueError("--hero-only 的每一筆只給 {ticker, hero}——故事其他格與賭注句沿用現行那一筆")
                    spec = hero_only_spec(ticker, spec.get("hero"))
                _record, problems = prepare_story(ticker, spec)
            except (AlphaError, ValueError) as exc:
                problems = [str(exc)]
            specs.append(spec)
            if problems:
                failed += 1
                print(f"✗ {ticker or '（沒寫 ticker）'}：\n  - " + "\n  - ".join(problems), file=sys.stderr)
            else:
                print(f"✓ {ticker} 過")
        if failed:
            print(f"✗ {failed}／{len(items)} 筆沒過——{'整批沒寫' if args.add else '乾跑，沒寫'}", file=sys.stderr)
            return 2
        if args.check:
            print(f"✓ {len(items)} 筆全過（乾跑，沒寫）")
            return 0
        for spec in specs:
            record = write_story(str(spec["ticker"]), spec)
            print(f"  寫入 {record['ticker']} {record['story_id']}（對 {record['brief_id']}）"
                  + ("（換版）" if record.get("supersedes_id") else "")
                  + (f"｜賭注句：翻倍要＝{DOUBLING_KIND_LABELS[doubling_kind(record['bet'].get('doubling'))]}"
                     if record.get("bet") else "")
                  + ("｜淺寫頁首" if record.get("hero") else ""))
        print(f"✓ 寫入 {len(items)} 筆；故事換了要再核一次：python -m alpha brief-check <TICKER> --record --changed K --note …")
        _refresh_after_write([str(spec["ticker"]) for spec in specs], source="stories")
        return 0
    if args.hero_gaps:
        from alpha.providers.story_pages import current_pages
        from webapp.store import ArtifactUnavailable, StateArtifactStore

        try:
            board, _freshness = StateArtifactStore().read("candidates")
        except ArtifactUnavailable as exc:
            print(f"✗ 候選板讀不到（{exc.reason}）——未讀到，不是 0；先跑 python -m webapp materialize --candidates",
                  file=sys.stderr)
            return 2
        stories, errors = current_stories()
        pages, _page_errors = current_pages()
        found = hero_gaps(board.get("groups") or {}, stories=stories, page_companies=pages)
        if args.format == "json":
            print(json.dumps({"gaps": found, "parse_errors": errors}, ensure_ascii=False, indent=2))
            return 0
        print(f"# 頁首還沒寫 {len(found)} 檔（可開與已持有、有故事、沒有故事頁；候選板 {board.get('generated_at', '?')[:16]}）")
        for g in found:
            print(f"- {g['ticker']}｜{g['group']}｜{g['brief_id']}")
        if errors:
            print(f"⚠ 故事 ledger 解析失敗 {len(errors)} 行：" + "；".join(errors[:3]))
        return 0
    if args.gaps:
        gaps, errors = gaps_now()
        if args.format == "json":
            print(json.dumps({"gaps": gaps, "parse_errors": errors}, ensure_ascii=False, indent=2))
            return 0
        never = [g for g in gaps if g["kind"] == "never"]
        stale = [g for g in gaps if g["kind"] == "stale"]
        print(f"# 故事還沒寫 {len(gaps)} 檔（從沒寫 {len(never)}｜敘事換版、故事過期 {len(stale)}）")
        for g in gaps:
            print(f"- {g['ticker']}｜{'從沒寫' if g['kind'] == 'never' else '過期'}｜{g['brief_id']}")
        if errors:
            print(f"⚠ 故事 ledger 解析失敗 {len(errors)} 行：" + "；".join(errors[:3]))
        return 0
    current, errors = current_stories()
    rows = sorted(current.values(), key=lambda r: (r["ticker"], r["brief_id"]))
    if args.ticker:
        rows = [r for r in rows if r["ticker"].upper() == args.ticker.upper()]
    if args.format == "json":
        print(json.dumps({"current": rows, "parse_errors": errors}, ensure_ascii=False, indent=2))
        return 0
    print(f"# 故事（現行 {len(rows)} 筆；只算寫給某一版敘事的最新一筆——那一版是不是現行看 --gaps）")
    for r in rows:
        print(f"- {r['ticker']}｜{r['brief_id']}｜{r['created_at'][:10]}｜{(r.get('candidate') or {}).get('story') or ''}")
        if args.ticker:
            for key, text in (r.get("slots") or {}).items():
                print(f"    {key}：{text}")
            bet = r.get("bet")
            if bet:
                print(f"    賭注句｜押：{bet.get('stake')}｜翻倍要：{bet.get('doubling')}"
                      f"（{DOUBLING_KIND_LABELS[doubling_kind(bet.get('doubling'))]}）｜認錯看：第 {bet.get('disproof')} 條反證")
            else:
                print("    賭注句：還沒寫（python -m alpha stories --add spec.json --bet-only；spec 每筆 {ticker, bet}）")
            hero = r.get("hero")
            if hero:
                print(f"    淺寫頁首｜{hero.get('title')}")
                for n, text in enumerate(hero.get("paragraphs") or (), 1):
                    print(f"      {n}. {text}")
            else:
                print("    淺寫頁首：還沒寫（python -m alpha stories --add spec.json --hero-only；spec 每筆 {ticker, hero}）")
    if errors:
        print(f"⚠ 解析失敗 {len(errors)} 行：" + "；".join(errors[:3]))
    return 0


_STORY_PAGE_STATUS = {"current": "對著現行敘事", "stale": "敘事換版了、還沒對版", "no_brief": "現在沒有現行的 v2 敘事"}


def _print_story_page_report(report: Any) -> None:
    head = f"{report.ticker or '（宣告沒寫 ticker）'}｜{report.folder}"
    print(f"{'✗' if report.errors else '✓'} {head}：ERROR {len(report.errors)}、WARN {len(report.warnings)}；"
          f"看得到的字 {report.check.visible_chars:,}")
    for finding in [*report.errors, *report.warnings]:
        print(f"  {finding.code} {finding.message}")
        for sample in finding.samples:
            print(f"      · {sample}")
    if report.quote_files:
        print(f"  （引號對了 {len(report.quote_files)} 個檔）")


def cmd_story_page(args: argparse.Namespace) -> int:
    """個股故事頁的帳（Phase 8 plan 2026-11-26-001 §2.5）：一版對一版敘事；APP 個股頁印它（`webapp materialize`）。

    - `check <資料夾>`：乾跑——`page.html`（片段）＋`page.json`（宣告）的全部檢查，ERROR 有就 exit 1。不寫檔。
    - `add <資料夾>`：先 check；沒有 ERROR 才把片段複製進私有區、帳追加一列。WARN 記在那一列上。
    - `rebind <代號> --note "…"`：對版——敘事換版了、頁上講的沒變，就把現行頁綁到新的一版敘事。
    - `text <資料夾｜代號>`：印看得到的字（冷讀與量字數用的同一份）。
    - `list`：每家的現行頁與它對不對著現行敘事；`show <代號>`：一家的版本史。
    - `gaps`：故事和系統對不上的三種（敘事換版、等待沒登記、押的單位對不上）與怎麼清——⑤「故事頁該對版」同一份判定。
    - `cold-pack <資料夾>`：冷讀包——`coldread/PAGE.txt`（看得到的字）＋`coldread/PROMPT.md`（派工提示，唯一一份在程式裡）。

    ⚠ 故事頁不是 authority：不改候選狀態、不擋任何別的寫入、不入圖。寫完重跑 `python -m webapp materialize <代號>`。
    """
    from .narrative.story_page import parse_fragment, visible_text
    from .providers import story_pages as sp

    if args.action == "check":
        report = sp.check_folder(Path(args.folder))
        if args.format == "json":
            print(json.dumps(report.as_dict(), ensure_ascii=False, indent=2))
        else:
            _print_story_page_report(report)
        return 1 if report.errors else 0
    if args.action == "add":
        try:
            record, report = sp.add_page(Path(args.folder))
        except AlphaError as exc:
            print(f"✗ {exc}", file=sys.stderr)
            return 1
        _print_story_page_report(report)
        print(f"✓ 寫入 {record['ticker']} {record['page_id']}（對 {record['brief_id']}）"
              + (f"，取代 {record['supersedes_id']}" if record.get("supersedes_id") else "")
              + f"；WARN {len(record['warnings'])} 條記在帳上")
        _refresh_after_write([record["ticker"]], source="story_page")
        return 0
    if args.action == "rebind":
        try:
            record = sp.rebind_page(args.ticker, args.note)
        except AlphaError as exc:
            print(f"✗ {exc}", file=sys.stderr)
            return 1
        if record.get("short_only"):
            print(f"✓ 補齊短故事 {record['ticker']}（長頁沿用 {record['page_id']}）")
        else:
            print(f"✓ 對版 {record['ticker']}：{record['supersedes_id']} → {record['page_id']}（敘事 {record['brief_id']}）")
        if record.get("copied_story_id"):
            print(f"短故事逐格核對後沿用 {record['copied_story_id']}")
        _refresh_after_write([record["ticker"]], source="story_page")
        return 0
    if args.action == "text":
        target = Path(args.target)
        if target.is_dir():
            html = (target / sp.PAGE_FILE).read_text(encoding="utf-8")
        else:
            from identity.registry import get_registry

            company = get_registry().company_id_for_ticker(args.target)
            head = sp.current_pages()[0].get(str(company)) if company else None
            if head is None:
                print(f"✗ {args.target} 不是資料夾、也沒有現行的故事頁", file=sys.stderr)
                return 1
            html = sp.read_html(head)
        root, _problems = parse_fragment(html)
        print(visible_text(root), end="")
        return 0
    if args.action == "cold-pack":
        try:
            page, prompt = sp.cold_pack(Path(args.folder))
        except AlphaError as exc:
            print(f"✗ {exc}", file=sys.stderr)
            return 1
        print(f"✓ 冷讀包：{page}（{len(page.read_text(encoding='utf-8')):,} 字）＋ {prompt}")
        print("  下一步：Agent 工具派一位乾淨 context 的唯讀便宜模型，提示用 PROMPT.md 全文、只給 PAGE.txt；"
              f"回報全文存成 {page.parent / 'REPORT.md'}（skills/stock-story「冷讀」）")
        return 0
    if args.action == "gaps":
        try:
            gaps = sp.gaps_now()
        except AlphaError as exc:
            print(f"✗ 未讀到（不是 0）：{exc}", file=sys.stderr)
            return 1
        if args.format == "json":
            print(json.dumps({"gaps": gaps}, ensure_ascii=False, indent=2))
            return 0
        tickers = sorted({g["ticker"] for g in gaps})
        print(f"# 故事頁該對版（{len(tickers)} 檔、{len(gaps)} 件）")
        for g in gaps:
            shown = g["items"] if g["kind"] != "stale" else []        # 換版那一種的 items 是兩個敘事 id，句子裡已經講了
            print(f"- {g['ticker']}｜{sp.STORY_PAGE_GAP_LABELS[g['kind']]}（{g['since']} 起）｜{g['text']}"
                  + (f"：{'、'.join(shown)}" if shown else ""))
        for kind in sp.STORY_PAGE_GAP_KINDS:
            if any(g["kind"] == kind for g in gaps):
                print(f"  怎麼清「{sp.STORY_PAGE_GAP_LABELS[kind]}」：{sp.STORY_PAGE_GAP_REMEDY[kind]}")
        return 0
    current, errors = sp.current_pages()
    if args.action == "list":
        rows = sorted(current.values(), key=lambda r: r["ticker"])
        briefs = sp.current_brief_ids([r["ticker"] for r in rows])
        if args.format == "json":
            print(json.dumps({"current": [{**r, "status": sp.page_status(r, briefs.get(r["ticker"]))} for r in rows],
                              "parse_errors": errors}, ensure_ascii=False, indent=2))
            return 0
        print(f"# 故事頁（現行 {len(rows)} 家）")
        for r in rows:
            status = sp.page_status(r, briefs.get(r["ticker"]))
            decl = r.get("declaration") or {}
            print(f"- {r['ticker']}｜{r['page_id']}｜寫於 {decl.get('written_on') or r['created_at'][:10]}｜"
                  f"字 {r.get('visible_chars') or 0:,}｜{_STORY_PAGE_STATUS[status]}")
    else:
        from identity.registry import get_registry

        company = get_registry().company_id_for_ticker(args.ticker)
        rows = sp.history(str(company)) if company else []
        if not rows:
            print(f"✗ {args.ticker} 沒有故事頁", file=sys.stderr)
            return 1
        print(f"# {args.ticker} 故事頁的版本史（舊到新，{len(rows)} 列）")
        for r in rows:
            print(f"- {r['created_at'][:16]}｜{r['kind']}｜{r['page_id']}｜敘事 {r['brief_id']}"
                  + (f"｜對版：{r['rebind_note']}" if r.get("rebind_note") else "")
                  + (f"｜WARN {len(r.get('warnings') or [])}" if r["kind"] == "page" else ""))
    if errors:
        print(f"⚠ 故事頁的帳解析失敗 {len(errors)} 行：" + "；".join(errors[:3]))
    return 0


def cmd_brief_check(args: argparse.Namespace) -> int:
    """敘事逐句核對（2026-11-12 使用者「先修吧」；事實抽樣① 11 份 8 份有錯）：每一句列出它引用的原文裡對得上的行與
    機械疑點（`alpha.narrative.fact_check`）。唯讀；`--record` 記一筆核對紀錄（`alpha.providers.fact_checks`）。
    旗標是要先看的句子，不是判定——判定一句對不對的是讀的人（L18）。"""
    from identity.registry import get_registry

    from .narrative.contracts import RECORD_VERSION_V2, select_brief
    from .narrative.fact_check import (CheckContext, as_dict, brief_text_from_record, brief_text_from_spec, check_brief,
                                       render_markdown, summary_line, where_label)
    from .providers import fact_checks as fc
    from .providers.briefs import read_brief_records
    from .providers.stories import current_stories

    if args.gaps:
        gaps = fc.gaps_now()
        if args.format == "json":
            print(json.dumps(gaps, ensure_ascii=False, indent=2))
            return 0
        labels = {"open": "可開", "missing": "缺 X", "pass": "不要", "priced_wait": "可開（舊的等回落）"}
        print(f"現行敘事還沒逐句核對 {len(gaps)} 版（這一版沒核 {sum(g['kind'] == 'brief' for g in gaps)}；"
              f"故事在核過之後換了 {sum(g['kind'] == 'story' for g in gaps)}）。已持有看 ⑤ 那一格（要讀持股）。")
        for state in ("open", "priced_wait", "missing", "pass", None):
            rows = [g for g in gaps if g.get("state") == state]
            if rows:
                print(f"- {labels.get(state, '其他')} {len(rows)}：" + "、".join(
                    g["ticker"] + ("（故事換了）" if g["kind"] == "story" else "") for g in rows))
        return 0
    if not args.ticker:
        print("✗ 要給代號（或用 --gaps 列還沒核的）", file=sys.stderr)
        return 2
    ticker = args.ticker.strip()
    registry = get_registry()
    company = registry.company_id_for_ticker(ticker)
    if company is None:
        print(f"✗ {ticker} 不在名冊——先補名冊，不從公司名猜（INV-1）", file=sys.stderr)
        return 2
    records, _errors = read_brief_records(ticker)
    brief = select_brief(list(records), as_of=None, today=date.today())
    if args.version:
        if args.record:
            print("✗ --record 只記現行那一版（舊版不記）", file=sys.stderr)
            return 2
        brief = next((r for r in records if r.brief_id == args.version), None)
        if brief is None or brief.record_version != RECORD_VERSION_V2:
            print(f"✗ {ticker} 沒有 v2 版本 {args.version}", file=sys.stderr)
            return 2
    if args.spec:
        spec = json.loads(Path(args.spec).read_text(encoding="utf-8"))
        text = brief_text_from_spec(spec, ticker=ticker, company_id=company, as_of=date.today())
    else:
        if brief is None or brief.record_version != RECORD_VERSION_V2:
            print(f"✗ {ticker} 沒有現行的 v2 敘事（要核草稿就給 --spec）", file=sys.stderr)
            return 2
        text = brief_text_from_record(brief)
    story: Mapping[str, Any] | None = None
    if args.story_spec:
        loaded = json.loads(Path(args.story_spec).read_text(encoding="utf-8"))
        entries = loaded if isinstance(loaded, list) else [loaded]
        story = next((e for e in entries if str(e.get("ticker") or ticker).upper() == ticker.upper()), None)
        if story is None:
            print(f"✗ {args.story_spec} 裡沒有 {ticker} 的故事", file=sys.stderr)
            return 2
    elif not args.spec and not args.no_story and brief is not None:
        story = current_stories()[0].get(brief.brief_id)
    names = fc.company_names(registry)
    fc_records, fc_errors = fc.read_records()
    if fc_errors:
        print(f"⚠ 核對紀錄有 {len(fc_errors)} 行讀不懂（上一版核過的句子這次不沿用）：{fc_errors[0]}", file=sys.stderr)
    ctx = CheckContext(resolve=fc.RefResolver(), names=names, carried=fc.carried_digests(company, fc_records))
    result = check_brief(text, ctx, story=story, self_names=fc.self_names(company, ticker, names))
    # 錨點比對（2026-11-13 plan 2026-11-13-001 Step A）：綁了錨點的句子另比它自己那段原文，與上面的猜行分開印；只印、不擋
    from .narrative import anchors as anc
    from .providers import fact_anchors as fa

    fa_records, fa_errors = fa.read_records()
    if fa_errors:
        print(f"⚠ 錨點紀錄有 {len(fa_errors)} 行讀不懂（錨點比對不完整）：{fa_errors[0]}", file=sys.stderr)
    anchor_checks = anc.check_anchors(result, fa.anchor_index(company, fa_records), ctx=ctx,
                                      self_names=fc.self_names(company, ticker, names))
    anchor_counts = (sum(1 for c in anchor_checks if c.fact), sum(1 for c in anchor_checks if c.fact and c.anchors),
                     sum(1 for c in anchor_checks if c.fact and c.basis == "own"))
    if args.record:
        if args.spec or args.story_spec:
            print("✗ --record 只記寫進去的那一版（現行敘事＋它現行的故事），不記草稿", file=sys.stderr)
            return 2
        if args.changed is None or not str(args.note or "").strip():
            print("✗ --record 要給 --changed（這次核對改了幾句，含寫入前在草稿裡改的）與 --note（一句話）", file=sys.stderr)
            return 2
        record = fc.build_record(result, company_id=company, changed=args.changed, note=str(args.note),
                                 anchor_counts=anchor_counts)
        fc.append_record(record)
        print(summary_line(result))
        print(anc.anchor_summary(anchor_checks))
        for c in result.flagged:
            print(f"- 留著的旗標 {c.sentence.n}（{where_label(c.sentence.where)}）：" + "｜".join(f.kind for f in c.flags))
        print(f"✓ 記下 {record['check_id']}（{text.brief_id}" + (f"＋故事 {result.story_id}" if result.story_id else "＋沒有故事")
              + f"；改了 {args.changed} 句）")
        return 0
    if args.format == "json":
        print(json.dumps({**as_dict(result), "anchors": anc.as_dict(anchor_checks)}, ensure_ascii=False, indent=2))
        return 0
    print("\n".join([*render_markdown(result, flags_only=args.flags_only),
                     *anc.render_markdown(anchor_checks, ticker=ticker)]))
    return 0


def cmd_brief_anchor(args: argparse.Namespace) -> int:
    """敘事事實句綁逐字錨點（2026-11-13 使用者「照你推薦做吧」；plan 2026-11-13-001 Step A；failure log #163）。
    `--draft` 列現行版還沒錨點的事實句、附逐句核對對到的候選原文行（`quote` 留空——預填會變成蓋章）；`--spec` 驗證後 append
    （任一項不過整批不收）；`--gaps` 列 ⑤「事實句還沒錨點」那一格的名單。不擋寫入、不改候選狀態。"""
    from identity.registry import get_registry

    from .narrative.anchors import fingerprint
    from .narrative.contracts import RECORD_VERSION_V2, select_brief
    from .narrative.fact_check import (CheckContext, brief_text_from_record, build_sentences, check_brief, sentence_claims,
                                       where_label)
    from .providers import fact_anchors as fa
    from .providers import fact_checks as fc
    from .providers.briefs import read_brief_records
    from .providers.stories import current_stories

    if args.gaps:
        held = fa.held_now()
        if held is None:
            print("⚠ 候選板或持股沒讀到——已持有那一半數不到，下面只列宣告可開的", file=sys.stderr)
        gaps = fa.gaps_now(held=held or ())
        if args.format == "json":
            print(json.dumps(gaps, ensure_ascii=False, indent=2))
            return 0
        labels = {"held": "已持有", "open": "宣告可開（含不可開・敘事說可開）"}
        print(f"事實句還沒錨點 {len(gaps)} 版（事實句 {sum(g['facts'] for g in gaps)} 句、沒錨點 {sum(g['missing'] for g in gaps)} 句）。"
              "其餘狀態換版時才補。")
        for scope in fa.ANCHOR_SCOPE:
            rows = [g for g in gaps if g["scope"] == scope]
            if rows:
                print(f"- {labels[scope]} {len(rows)}：" + "、".join(f"{g['ticker']}（{g['missing']}/{g['facts']}）" for g in rows))
        return 0
    if not args.ticker or not (args.draft or args.spec):
        print("✗ 要給代號＋--draft 或 --spec（或只給 --gaps）", file=sys.stderr)
        return 2
    ticker = args.ticker.strip()
    registry = get_registry()
    company = registry.company_id_for_ticker(ticker)
    if company is None:
        print(f"✗ {ticker} 不在名冊——先補名冊，不從公司名猜（INV-1）", file=sys.stderr)
        return 2
    records, _errors = read_brief_records(ticker)
    brief = select_brief(list(records), as_of=None, today=date.today())
    if brief is None or brief.record_version != RECORD_VERSION_V2:
        print(f"✗ {ticker} 沒有現行的 v2 敘事（錨點綁在寫進去的那一版）", file=sys.stderr)
        return 2
    text = brief_text_from_record(brief)
    story = current_stories()[0].get(brief.brief_id)
    sentences = build_sentences(text, story=story)
    anchors_all, anchor_errors = fa.read_records()
    if anchor_errors:
        print(f"✗ 錨點紀錄有 {len(anchor_errors)} 行讀不懂（先修好再寫）：{anchor_errors[0]}", file=sys.stderr)
        return 2
    names = fc.company_names(registry)
    mine = fc.self_names(company, ticker, names)
    index = fa.anchor_index(company, anchors_all)
    resolver = fc.RefResolver()
    if args.draft:
        result = check_brief(text, CheckContext(resolve=resolver, names=names), story=story, self_names=mine)
        items = [{"n": c.sentence.n, "where": where_label(c.sentence.where), "sentences": [c.sentence.text], "ref": "",
                  "quote": "", "refs": list(c.sentence.refs),
                  "candidates": [{"label": m.label, "line": m.text, "own": m.own} for m in c.matches]}
                 for c in result.checks
                 if sentence_claims(c.sentence, self_names=mine, as_of=text.as_of).is_fact
                 and fingerprint(company, c.sentence.text) not in index]
        if args.format == "json":
            print(json.dumps(items, ensure_ascii=False, indent=2))
            return 0
        facts = sum(1 for s in sentences if sentence_claims(s, self_names=mine, as_of=text.as_of).is_fact)
        print(f"# {ticker} 還沒錨點的事實句（{brief.brief_id}；事實句 {facts}、還沒錨點 {len(items)}）")
        print("每一句讀原文、選撐它的那一段逐字抄進 quote（一手：library/raw 或 graph://source）；我們自己的判斷、圖上幾家、"
              "估值脈絡、「量不到」綁自家（讀圖 sr_… 逐字抄讀圖文字；alpha://、engine_c:// 的 quote 寫這句哪幾個數靠它）。"
              "候選行是逐句核對猜的，只是起點。`--format json` 印成可以直接填的 spec，填好用 `--spec` 寫入。")
        for item in items:
            print(f"\n{item['n']}.（{item['where']}）{item['sentences'][0]}")
            for cand in item["candidates"]:
                print(f"   ↳ {cand['label']}{'（自家文字，不能當錨點）' if cand['own'] else ''}｜{cand['line']}")
            print("   引用：" + ("、".join(item["refs"]) or "（這一格沒有引用）"))
        return 0
    spec = json.loads(Path(args.spec).read_text(encoding="utf-8"))
    items = spec.get("anchors") if isinstance(spec, dict) else spec
    known = [str(r["anchor_id"]) for r in anchors_all if r.get("company_id") == company]
    cleaned, problems = fa.validate_items(items, company_id=company, sentences=sentences, resolve=resolver,
                                          known_ids=known, ticker=ticker)
    if problems:
        print("✗ 錨點整批不收：\n- " + "\n- ".join(problems), file=sys.stderr)
        return 2
    built = [fa.build_record(item, company_id=company, ticker=ticker) for item in cleaned]
    covered = len({fp for b in built for fp in b["fingerprints"]})
    if args.dry_run:
        print(f"✓ 乾跑：{len(built)} 個錨點都過了驗證（撐 {covered} 句）；沒有寫入")
        return 0
    fa.append_records(built)
    print(f"✓ 記下 {len(built)} 個錨點（撐 {covered} 句）：" + "、".join(b["anchor_id"] for b in built)
          + f"——接著 `python -m alpha brief-check {ticker}` 看錨點比對")
    return 0


# ⚠ **2026-09-23（Phase 0 Step 0b.1b）：`cmd_entry_criterion` 與 `entry-criterion` 子命令退役（F 組）。**
# EntryCriterion ledger 的讀寫入口。ledger 檔案本身留在 `library/private/alpha/entry_criteria/`
# （private append-only，L10：拿不回來的只能 append），但**沒有任何消費端**——進場靠判斷。


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m alpha", description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    # ⚠ 2026-09-23（Phase 0 Step 0b.1b）：`entry-criterion` 子命令隨 F 組退役。
    reading = sub.add_parser(
        "structure-reading",
        help="結構讀圖 ledger：--list／--check／--add spec.json／--retract <id>（Q5；存輸入不存結論）")
    reading.add_argument("node", help="圖節點 id，例如 tech:cw_dfb_laser（不是 ticker）")
    reading.add_argument("--list", action="store_true", help="（預設）列出 ledger")
    reading.add_argument("--check", action="store_true", help="跟現在的圖比一次並分級（唯讀）")
    reading.add_argument("--add", help="append 一筆（JSON spec：unit／kind／reading／expires 必填；快照與引用核對由本命令現跑）")
    reading.add_argument("--retract", help="append 一筆撤回紀錄（指定 reading_id）")
    reading.add_argument("--register-watches", action="store_true",
                         help="以現行讀圖冪等重跑等待登記（反證語意 watch、需求側客戶的重讀 watch；Phase 1 Step 1.5）")
    reading.add_argument("--unit", choices=("layer", "socket"),
                         help="只看這個單位（層／插槽，v3）；預設兩種都列。--add 的單位寫在 spec 裡")
    reading.add_argument("--format", choices=("markdown", "json"), default="markdown")
    reading.set_defaults(func=cmd_structure_reading)

    note = sub.add_parser(
        "layer-note",
        help="層說明 ledger：--list／--add spec.json／--retract <id>／--register-watches（個股頁 plan S4a；同層每頁共用）")
    note.add_argument("node", help="節點或轉換 id，例如 mat:inp_epiwafer（不是 ticker）")
    note.add_argument("--list", action="store_true", help="（預設）列出 ledger")
    note.add_argument("--add", help="append 一筆（JSON spec；出處核對與主張 watch 登記由本命令做）")
    note.add_argument("--retract", help="append 一筆撤回紀錄（指定 note_id）")
    note.add_argument("--register-watches", action="store_true", help="以現行那一份冪等重跑主張 watch 登記")
    note.add_argument("--format", choices=("markdown", "json"), default="markdown")
    note.set_defaults(func=cmd_layer_note)

    reps = sub.add_parser(
        "layer-reps",
        help="層代表公司宣告 ledger：--list／--add spec.json／--retract <id>（個股頁 S3c；用誰的營收代表這一層的成長）")
    reps.add_argument("node", help="層節點 id，例如 mat:inp_epiwafer（不收 co:*：公司節點直接用自己的營收）")
    reps.add_argument("--list", action="store_true", help="（預設）列出 ledger")
    reps.add_argument("--add", help="append 一筆（JSON spec；名冊、出處、同一家同口徑只代表一層由本命令核對）")
    reps.add_argument("--retract", help="append 一筆撤回紀錄（指定 rep_id）")
    reps.add_argument("--format", choices=("markdown", "json"), default="markdown")
    reps.set_defaults(func=cmd_layer_reps)

    tags = sub.add_parser(
        "taglines", help="首頁卡片的短名與一句做什麼：--list／--add spec.json（研究 session 寫、只 append、不 gate 任何東西）")
    tags.add_argument("--list", action="store_true", help="（預設）每家現行那一筆")
    tags.add_argument("--add", help="整批 append（JSON：[{ticker, short_name, text}]；名冊、字數、禁字由本命令核對）")
    tags.add_argument("--format", choices=("markdown", "json"), default="markdown")
    tags.set_defaults(func=cmd_taglines)

    told = sub.add_parser(
        "stories", help="個股頁的故事層：--list／--check spec.json／--add spec.json／--gaps（每版敘事一份人話；依據照舊在敘事）")
    told.add_argument("ticker", nargs="?", help="只列這一檔（--list 時印每一格）")
    told.add_argument("--list", action="store_true", help="（預設）現行的故事")
    told.add_argument("--check", help="乾跑：核對一筆或一批 spec，不寫檔")
    told.add_argument("--add", help="寫入一筆或一批（先全部核對、全過才寫）")
    told.add_argument("--gaps", action="store_true", help="現行敘事裡還沒有故事的（從沒寫／過期）")
    told.add_argument("--bet-only", action="store_true",
                      help="搭配 --check／--add：spec 每筆只給 {ticker, bet}，故事其他格沿用現行那一筆（只加或換賭注句）")
    told.add_argument("--hero-only", action="store_true",
                      help="搭配 --check／--add：spec 每筆只給 {ticker, hero}，故事其他格與賭注句沿用現行那一筆（只加或換淺寫頁首）")
    told.add_argument("--hero-gaps", action="store_true",
                      help="可開與已持有裡還沒寫淺寫頁首的（與待做清單 ⑤「頁首還沒寫」同一份判定；讀候選板）")
    told.add_argument("--format", choices=("markdown", "json"), default="markdown")
    told.set_defaults(func=cmd_stories)

    page = sub.add_parser(
        "story-page",
        help="個股故事頁的帳（一版對一版敘事；APP 個股頁印它）：check／add 資料夾、rebind 對版、text、list、show、gaps、"
             "cold-pack")
    page_sub = page.add_subparsers(dest="action", required=True)
    page_check = page_sub.add_parser("check", help="乾跑：page.html＋page.json 的全部檢查（ERROR 有就 exit 1），不寫檔")
    page_check.add_argument("folder")
    page_check.add_argument("--format", choices=("markdown", "json"), default="markdown")
    page_add = page_sub.add_parser("add", help="先 check；沒有 ERROR 才收進帳（片段複製進私有區）")
    page_add.add_argument("folder")
    page_rebind = page_sub.add_parser("rebind", help="對版：核對現行頁，僅在相鄰兩版內容與反證未變時沿用舊短故事")
    page_rebind.add_argument("ticker")
    page_rebind.add_argument("--note", required=True, help="一句：新舊兩版敘事差在哪、這一頁為什麼還站得住")
    page_text = page_sub.add_parser("text", help="印看得到的字（資料夾或代號）")
    page_text.add_argument("target")
    page_list = page_sub.add_parser("list", help="每家的現行頁與它對不對著現行敘事")
    page_list.add_argument("--format", choices=("markdown", "json"), default="markdown")
    page_show = page_sub.add_parser("show", help="一家的版本史")
    page_show.add_argument("ticker")
    page_gaps = page_sub.add_parser("gaps", help="故事和系統對不上的三種與怎麼清（⑤「故事頁該對版」同一份判定）")
    page_gaps.add_argument("--format", choices=("markdown", "json"), default="markdown")
    page_cold = page_sub.add_parser("cold-pack", help="冷讀包：coldread/PAGE.txt（看得到的字）＋coldread/PROMPT.md（派工提示）")
    page_cold.add_argument("folder")
    page.set_defaults(func=cmd_story_page)

    edge = sub.add_parser(
        "edge", help="研究時判邊緣（唯讀）：名冊外的代號也能判——同一個判定函式與門檻，缺的輸入用 yfinance 補、逐欄標來源")
    edge.add_argument("tickers", nargs="+", help="代號，例如 3324.TWO 3110.T（照交易所後綴寫）")
    edge.add_argument("--format", choices=("markdown", "json"), default="markdown")
    edge.add_argument("--replay", action="store_true",
                      help="逐日回放判定（只讀取得日 ≤ 那一天的 Engine C 列；名冊內的檔），並對「連續 K 次非邊緣才列撤回建議」"
                           "K＝1／2／3 各印撤回建議與重寫出現幾次——遲滯的驗收命令（ROADMAP 2026-11-01）")
    edge.add_argument("--from", dest="replay_from", help="回放起日（YYYY-MM-DD；--replay 必填）")
    edge.add_argument("--to", dest="replay_to", help="回放迄日（YYYY-MM-DD；預設今天）")
    edge.set_defaults(func=cmd_edge)

    cohort = sub.add_parser(
        "theme-cohort", help="主題等權組（唯讀）：列出現行的組／查一檔屬於哪幾組；寫入只經 pq2 complete-theme-cohort")
    cohort.add_argument("ticker", nargs="?", help="只看這一檔屬於哪幾組")
    cohort.add_argument("--format", choices=("markdown", "json"), default="markdown")
    cohort.set_defaults(func=cmd_theme_cohort)

    abstention = sub.add_parser(
        "abstention", help="Abstention ledger：--list／--add spec.json／--retract <id>（Step 5；「刻意不主張」）")
    abstention.add_argument("ticker")
    abstention.add_argument("--list", action="store_true", help="（預設）列出 ledger")
    abstention.add_argument("--add", help="append 一筆 abstention（JSON spec 檔路徑；reason 與 revisit_when 必填）")
    abstention.add_argument("--retract", help="append 一筆撤回紀錄（指定 abstention_id）")
    abstention.add_argument("--format", choices=("markdown", "json"), default="markdown")
    abstention.set_defaults(func=cmd_abstention)

    brief = sub.add_parser("brief", help="投資人短評 ledger（七格前因後果；文字 session 寫、數字 authority 填）")
    brief.add_argument("ticker")
    brief.add_argument("--list", action="store_true", help="（預設）列出 ledger")
    brief.add_argument("--add", help="用七格 JSON 追加一版 A3 研究敘事，更新候選判斷與相關等待。獨立 thesis 及其生命週期另走人工核准。")
    brief.add_argument("--retract", help="append 一筆撤回紀錄（指定 brief_id）")
    brief.add_argument("--rationale", help="撤回理由")
    brief.add_argument("--show", nargs="?", const="current",
                       help="印一版全文（不給 id＝現行那一份；寫入端記下的已定價①預設遮掉，failure log #152）")
    brief.add_argument("--prices", action="store_true", help="--show 不遮價格（Q3W 名單內的檔先寫完裁決行）")
    brief.add_argument("--format", choices=("markdown", "json"), default="markdown")
    brief.set_defaults(func=cmd_brief)

    check = sub.add_parser(
        "brief-check", help="敘事逐句核對（唯讀）：每一句列出引用原文裡對得上的行與機械疑點；--record 記核對紀錄；--gaps 還沒核的")
    check.add_argument("ticker", nargs="?", help="代號（--gaps 不用給）")
    check.add_argument("--version", help="核某一版（brief_id；事實抽樣抽到舊版時用）——不收 --record")
    check.add_argument("--spec", help="核還沒寫的敘事（同 `brief --add` 的 spec 檔）")
    check.add_argument("--story-spec", help="核還沒寫的故事（同 `stories --add` 的 spec 檔；一批時取這一檔）")
    check.add_argument("--no-story", action="store_true", help="只核敘事，不核它現行的故事")
    check.add_argument("--flags-only", action="store_true", help="沒有旗標的句子只印一行（不列原文行）")
    check.add_argument("--record", action="store_true", help="記一筆核對紀錄：現行那一版＋它現行的故事")
    check.add_argument("--changed", type=int, help="--record：這次核對改了幾句（含寫入前在草稿裡改的）")
    check.add_argument("--note", help="--record：一句話說核了什麼、改了什麼")
    check.add_argument("--gaps", action="store_true", help="現行敘事裡還沒逐句核對的（與 ⑤ 同一份判定）")
    check.add_argument("--format", choices=("markdown", "json"), default="markdown")
    check.set_defaults(func=cmd_brief_check)

    anchor = sub.add_parser(
        "brief-anchor", help="敘事事實句綁逐字錨點：--draft 列還沒錨點的事實句；--spec 寫入（驗證不過整批不收）；--gaps ⑤ 那一格")
    anchor.add_argument("ticker", nargs="?", help="代號（--gaps 不用給）")
    anchor.add_argument("--draft", action="store_true", help="現行版還沒錨點的事實句＋候選原文行（quote 留空）")
    anchor.add_argument("--spec", help="錨點 spec：[{sentences: [句子原文…], ref, quote, derive?, supersedes?}]")
    anchor.add_argument("--dry-run", action="store_true", help="--spec：只驗證、不寫")
    anchor.add_argument("--gaps", action="store_true", help="已持有與宣告可開的現行敘事裡，事實句沒全部綁錨點的（與 ⑤ 同一份判定）")
    anchor.add_argument("--format", choices=("markdown", "json"), default="markdown")
    anchor.set_defaults(func=cmd_brief_anchor)

    # ⚠ 2026-09-23（Phase 0 Step 0b.1b）：`valuation` 與 `horizon` 子命令隨 C／H 組退役。
    assumptions = sub.add_parser(
        "assumptions", help="OperatingAssumption ledger：--list／--add spec.json／--retract <id>")
    assumptions.add_argument("ticker")
    assumptions.add_argument("--list", action="store_true", help="（預設）列出 ledger")
    assumptions.add_argument("--add", help="append 一筆假設（JSON spec 檔路徑）")
    assumptions.add_argument(
        "--allow-new-scope", action="store_true",
        help="放行『overlay 引入 base 沒有的 scope』。⚠ 預設拒收：未命中 base 的 overlay "
             "不會覆蓋而是與 base 同時生效（數值相加），而打錯 scope 與真的要新切分在資料上同形")
    assumptions.add_argument("--retract", help="append 一筆撤回紀錄（指定 assumption_id）")
    assumptions.add_argument("--rationale", help="撤回理由")
    assumptions.add_argument("--format", choices=("markdown", "json"), default="markdown")
    assumptions.set_defaults(func=cmd_assumptions)

    research = sub.add_parser(
        "research", help="組 ResearchContext；預設輸出 packet，帶 --judgment 則組 AlphaSignal")
    research.add_argument("ticker")
    research.add_argument("--as-of", help="YYYY-MM-DD。⚠ Engine A 目前會拒絕（Phase 6）")
    research.add_argument("--emit-packet", action="store_true",
                          help="（預設行為，保留為顯式旗標）")
    research.add_argument("-o", "--out", help="packet 輸出路徑")
    research.add_argument("--judgment", help="session 寫好的判斷 JSON")
    research.add_argument("--prices", action="store_true",
                          help="packet 不遮價格（預設遮掉市價、市值、目標價、本益比；failure log #152）")
    research.add_argument("--format", choices=("markdown", "json"), default="markdown")
    research.set_defaults(func=cmd_research)

    lights = sub.add_parser(
        "lights", help="研究讀燈（唯讀）：會死嗎四盞燈、出現在數字裡了嗎、已定價嗎——已定價的值與市值預設遮掉")
    lights.add_argument("tickers", nargs="+", help="代號（名冊的研究代號）")
    lights.add_argument("--prices", action="store_true", help="不遮價格（要答已定價那一格時；Q3W 名單內的檔先寫完裁決行）")
    lights.add_argument("--format", choices=("markdown", "json"), default="markdown")
    lights.set_defaults(func=cmd_lights)

    detective = sub.add_parser(
        "detective", help="偵探（計畫外線索組裝；唯讀）：pack 照圖上鄰居組線索包與派工提示、verify 核回報的引文")
    det_sub = detective.add_subparsers(dest="action", required=True)
    det_pack = det_sub.add_parser("pack", help="組線索包：MANIFEST.md、PROMPT.md、SEARCH.tsv（現況另有 narrative.json；回溯另有 docs/）")
    det_pack.add_argument("ticker")
    det_pack.add_argument("--out", help="輸出資料夾（預設 library/private/research_notes/detective/<代號>_<日期>[_asof_<日>]）")
    det_pack.add_argument("--as-of", help="回溯日（YYYY-MM-DD）：只收那天以前發布的文件、清掉我們後來寫的字、不給敘事")
    det_pack.add_argument("--case", help="回溯案例編號（`detective next` 給的）：包寫到 backtest/<編號>/name|mask/、帶上補抓的文件")
    det_pack.add_argument("--mask", action="store_true", help="遮名：目標與鄰居換成代碼、文件改名；殘留不是 0 就不寫 PROMPT（要 --case）")
    det_verify = det_sub.add_parser("verify", help="核回報的引文：每個「檔名:行號」前面那段引號文字是不是逐字在原文")
    det_verify.add_argument("report", help="回報文字檔（主 session 存的 REPORT.md）")
    det_verify.add_argument("--pack", help="線索包資料夾（回溯包要給，引文的檔在它的 docs/）")
    det_rallies = det_sub.add_parser(
        "rallies", help="回溯：找起漲點與同題材對照、封存（只印計數，不印價格、不說誰是贏家；plan 2026-11-18-001）")
    det_rallies.add_argument("--rebuild", action="store_true", help="重找並覆蓋封存檔（會丟掉已組包的狀態）")
    det_next = det_sub.add_parser("next", help="回溯：照封存順序給下一個要組包的案例（不說是贏家還是對照）")
    det_next.add_argument("--group", choices=("clean", "masked"), required=True)
    det_mark = det_sub.add_parser("mark", help="回溯：記下一個案例過不過門檻（鄰居 ≥ 1、回溯日以前的文件 ≥ 10）")
    det_mark.add_argument("case_id")
    det_mark_how = det_mark.add_mutually_exclusive_group(required=True)
    det_mark_how.add_argument("--pass", dest="passed", action="store_true")
    det_mark_how.add_argument("--fail", dest="failed", action="store_true")
    det_mark.add_argument("--reason", default="")
    det_backfill = det_sub.add_parser("backfill", help="回溯：補抓目標與當時直接鄰居在回溯日前 12 個月的申報（EDGAR、MOPS）")
    det_backfill.add_argument("case_id")
    det_tally = det_sub.add_parser("tally", help="回報的抽屜×信心計數與偏多強度（機械；不看價格）")
    det_tally.add_argument("report")
    det_score = det_sub.add_parser("score", help="回溯：開封一組——標籤、偏多強度、超額、配對分辨（印了就是看過價格，要揭露）")
    det_score.add_argument("--group", choices=("clean", "masked"), required=True)
    det_score.add_argument("--format", choices=("text", "json"), default="text")
    detective.set_defaults(func=cmd_detective)

    three = sub.add_parser(
        "three-lines", help="三條線：screen＝候選板的機械快篩；check／add／show／list＝做深卡（假設檔 → 核對 → 帳 → 現算）。"
                            "只印、不判、不排名、不給尺寸")
    three_sub = three.add_subparsers(dest="action", required=True)
    three_screen = three_sub.add_parser(
        "screen", help="快篩表（整張都由現價導出——做深蒐證中不要跑）；不給代號＝候選板的可開＋已持有")
    three_screen.add_argument("tickers", nargs="*", help="代號（名冊的研究代號）；不給就取候選板")
    three_screen.add_argument("--format", choices=("markdown", "json"), default="markdown")
    three_check = three_sub.add_parser(
        "check", help="乾跑一份假設檔：契約＋引文逐字核對＋和 Engine C 對帳。不寫檔、不讀現價——蒐證中可以跑")
    three_check.add_argument("spec", help="假設檔（JSON）的路徑")
    three_check.add_argument("--format", choices=("text", "json"), default="text")
    three_add = three_sub.add_parser(
        "add", help="先 check；沒有 ERROR、對帳差異都寫了說明，才在帳上追加一版。只印寫入結果，不印三條線")
    three_add.add_argument("spec", help="假設檔（JSON）的路徑")
    three_add.add_argument("--reason", default=None, help="改版的理由（已有卡時必填）：改了哪個假設、為什麼")
    three_show = three_sub.add_parser(
        "show", help="一檔現行的卡：帳上的假設檔＋當下的現價現算（由現價導出——做深蒐證中不要跑）")
    three_show.add_argument("ticker")
    three_show.add_argument("--format", choices=("text", "json", "html"), default="text",
                            help="text＝給模型與查核讀的文字卡；html＝給人讀的單檔網頁（圖＋摺疊，手機寬）；json＝逐格明細")
    three_show.add_argument("--out", default=None, help="html 寫到這個檔（UTF-8）；不給就印到 stdout")
    three_show.add_argument("--theme", choices=("auto", "dark", "light"), default="auto",
                            help="html 的深淺色：auto 跟著裝置（預設），dark／light 釘死（截圖用）")
    three_list = three_sub.add_parser("list", help="每家的現行卡：第幾版、資產負債表日、過期了沒（沒有價格）")
    three_list.add_argument("--format", choices=("text", "json"), default="text")
    three.set_defaults(func=cmd_three_lines)

    audit = sub.add_parser(
        "audit",
        help="（已搬走）runtime invariant audit → 改用 `python -m audit invariants`",
    )
    audit.add_argument("what", choices=("invariants",))
    audit.set_defaults(func=cmd_audit_moved)
    return parser


def cmd_detective(args: argparse.Namespace) -> int:
    """偵探第一版（`skills/detective/SKILL.md`）。唯讀：不寫任何 authority、不跑 LLM、不碰價格。"""
    from .detective import verify_report

    if args.action in ("rallies", "next", "mark", "backfill", "tally", "score"):
        return _cmd_detective_backtest(args)
    if args.action == "pack":
        from .providers.detective import ROOT, build_pack
        from .providers.detective_backtest import BACKFILL_DIR, case_dir

        as_of = date.fromisoformat(args.as_of) if args.as_of else None
        if args.mask and not args.case:
            print("✗ --mask 要配 --case（遮名包的路徑不能含代號）", file=sys.stderr)
            return 2
        if args.case and as_of is None:
            print("✗ --case 是回溯案例，要給 --as-of", file=sys.stderr)
            return 2
        stem = f"{args.ticker}_{date.today().isoformat()}" + (f"_asof_{as_of.isoformat()}" if as_of else "")
        extra: list[Path] = []
        if args.case:
            out = case_dir(args.case) / ("mask" if args.mask else "name")
            if (BACKFILL_DIR / args.case).is_dir():
                extra.append(BACKFILL_DIR / args.case)
        else:
            out = Path(args.out) if args.out else ROOT / "library" / "private" / "research_notes" / "detective" / stem
        s = build_pack(args.ticker, out, as_of=as_of, mask=args.mask, extra_roots=extra)
        c = s["counts"]
        print(f"✓ 線索包 → {s['out_dir']}" + ("（遮名）" if s["masked"] else ""))
        print(f"  鄰居 {s['neighbors']} 家（名冊比不到名字 {len(s['missing_registry'])}"
              + (f"；回溯日之後才有來源、拿掉 {s['pit_dropped']} 家" if as_of else "") + f"）｜文件 {s['docs']} 份"
              f"（自家庫掃 {s['scanned']}" + (f"＋補抓 {len(extra)} 個資料夾" if extra else "")
              + f"、非文字沒核 {s['unchecked']}、點名的 {c['named']}；回溯排除日期不明 {c['undated']}、"
              f"晚於回溯日 {c['after_as_of']}；對手的客戶超過每家上限 {c['second_hop_capped']}；截斷 {c['truncated']}）"
              f"｜問句 {s['questions']} 題")
        if s["masked"]:
            print(f"  遮名殘留：{sum(sum(v.values()) for v in s['leaks'].values())} 處（應為 0）")
            for fname, hits in sorted(s["leaks"].items())[:20]:
                print(f"  ✗ {fname}：" + "、".join(f"{k}×{v}" for k, v in sorted(hits.items())))
            if s["leaks"]:
                print("  ✗ 殘留不是 0：沒有寫 PROMPT.md（plan §3.5）——修名冊別名或遮名規則再組一次")
                return 1
        if args.case:
            ok = s["neighbors"] >= 1 and s["docs"] >= 10
            print(f"  門檻（鄰居 ≥ 1、文件 ≥ 10）：{'過' if ok else '不過'}——"
                  f"`python -m alpha detective mark {args.case} {'--pass' if ok else '--fail'} --reason \"…\"`")
        print("  下一步：派一位強模型唯讀子代理，提示＝PROMPT.md 全文；回報存成同資料夾的 REPORT.md 再跑 verify")
        return 0
    from .detective_search import index_citations
    from .providers.detective import listed_files, make_reader

    report = Path(args.report).read_text(encoding="utf-8")
    pack = Path(args.pack) if args.pack else None
    checks = verify_report(report, make_reader(pack), listed_files(pack) if pack else None)
    locators = index_citations(report)
    if locators:
        print(f"✗ 搜尋索引不能作為引文，請回清單原檔核對：{'、'.join(locators)}")
    label = {"line_off": "～行號偏", "missing": "✗原文沒有", "no_file": "✗檔不存在"}
    for c in checks:
        if c.status != "ok":
            print(f"{label[c.status]}｜{c.file}:{c.line}｜{c.quote[:80]}")
        if c.in_manifest is False:
            print(f"⚠清單外｜{c.file}:{c.line}｜子代理讀了包外的檔（引文對才可用；記進案例庫的越界欄）")
    n = {k: sum(1 for c in checks if c.status == k) for k in ("ok", "line_off", "missing", "no_file")}
    off = sum(1 for c in checks if c.in_manifest is False)
    print(f"引文 {len(checks)}：逐字且行號對 {n['ok']}｜逐字但行號偏 {n['line_off']}｜原文沒有 {n['missing']}｜檔不存在 {n['no_file']}"
          f"｜清單外 {off if pack else '沒給 --pack、不判'}（沒有引號包著的引文不核，只能人讀）")
    return 1 if locators or n["missing"] or n["no_file"] else 0


def _fmt_pct(value: float | None) -> str:
    return "—" if value is None else f"{value * 100:+.0f}%"


def _cmd_detective_backtest(args: argparse.Namespace) -> int:
    """偵探回溯（plan 2026-11-18-001）。`rallies`／`next`／`mark`／`backfill`／`tally` 不印任何價格、不說誰是贏家；
    `score` 開封一組、印超額——印了就是看過價格，研究日誌要揭露（§3.9）。"""
    from .detective_backtest import GROUP_LABELS, QUOTA, lean_tally
    from .providers import detective_backtest as bt

    if args.action == "rallies":
        s = bt.build_sealed(rebuild=args.rebuild)
        c = s["counts"]
        print(("（沿用既有封存檔，" + str(s["generated_at"]) + "；要重找加 --rebuild）") if s["reused"] else f"✓ 封存 → {bt.SEALED.as_posix()}")
        print(f"  宇宙（主題等權組成員、有還原收盤、Q3W 名單外）{c.get('universe', 0)} 檔｜Q3W 名單 {c.get('q3w_list', '?')} 檔、"
              f"排除 {c.get('excluded', 0)}｜沒有還原收盤 {c.get('no_bars', 0)}｜起漲點早於價格資料 {c.get('winner_before_data', 0)}")
        for g in ("clean", "masked"):
            print(f"  {GROUP_LABELS[g]}：贏家候選 {c.get(g + '_winners', 0)}、對照候選 {c.get(g + '_controls', 0)}"
                  f"（每組要 {QUOTA['winner']} 贏 {QUOTA['control']} 對照）")
        print("  下一步：`python -m alpha detective next --group clean`")
        return 0
    if args.action == "next":
        case, need = bt.next_for(args.group)
        if case is None:
            print(f"{GROUP_LABELS[args.group]}：" + ("湊齊了" if need == 0 else f"名單用完、還缺 {need} 個（plan §3.2：照實寫）"))
            return 0
        cid, t, a = case["case_id"], case["ticker"], case["as_of"]
        print(f"{GROUP_LABELS[args.group]} 下一個：{cid}｜{t}｜回溯日 {a}（這一組還要 {need} 個）")
        print(f"  1. python -m alpha detective backfill {cid}")
        mask = " --mask" if args.group == "masked" else ""
        print(f"  2. python -m alpha detective pack {t} --as-of {a} --case {cid}{mask}")
        print(f"  3. 照組包印的門檻：python -m alpha detective mark {cid} --pass|--fail --reason \"…\"")
        return 0
    if args.action == "mark":
        case = bt.mark(args.case_id, passed=bool(args.passed), reason=args.reason)
        _c, need = bt.next_for(str(case["group"]))
        print(f"✓ {case['case_id']}｜{case['ticker']} → {'收' if args.passed else '跳過'}"
              f"｜{GROUP_LABELS[str(case['group'])]}還要 {need} 個")
        return 0
    if args.action == "backfill":
        data = bt.read_sealed()
        case = next((c for c in (data or {}).get("cases", []) if c["case_id"] == args.case_id), None)
        if case is None:
            print(f"✗ 封存檔沒有 {args.case_id}", file=sys.stderr)
            return 1
        r = bt.backfill(case["ticker"], date.fromisoformat(case["as_of"]), bt.BACKFILL_DIR / args.case_id)
        print(f"✓ 補抓 → {r['out_dir']}｜窗口 {r['window'][0]}～{r['window'][1]}｜公司 {r['companies']} 家｜寫入 {r['written']} 份、失敗 {r['failed']}")
        for market, rows in r["by_market"].items():
            print(f"  {market}：" + "；".join(f"{x['ticker']} 列 {x.get('listed', 0)}／寫 {x.get('written', 0)}"
                                             + ("／沒有 CIK" if x.get("no_cik") else "") for x in rows))
        if r["no_route"]:
            print(f"  沒有日期區間路線、不補（INV-3）：{'、'.join(r['no_route'])}")
        if r["no_ticker"]:
            print(f"  沒有上市代號（私有或未登記）：{len(r['no_ticker'])} 家")
        return 0
    if args.action == "tally":
        t = lean_tally(Path(args.report).read_text(encoding="utf-8"))
        if not t["section_found"]:
            print("✗ 找不到「### 線索」段", file=sys.stderr)
            return 1
        for warning in t["warnings"]:
            print(f"⚠ {warning}", file=sys.stderr)
        if t["explicit_empty"]:
            print("線索 0 條，回報明示沒有成立的線索，不計偏多強度")
            return 0
        if t["lean_high"] is None:
            print(f"線索 {t['clues']} 條，無可分類的線索，不計偏多強度", file=sys.stderr)
            return 1
        print(f"線索 {t['clues']} 條（抽不到抽屜或信心 {t['unparsed']}）｜偏多強度：高 {t['lean_high']:+d}、中 {t['lean_mid']:+d}")
        for drawer, levels in t["by"].items():
            print(f"  {drawer}：" + "、".join(f"{k} {levels.get(k, 0)}" for k in ("高", "中", "低")))
        return 0
    r = bt.score_group(args.group)
    if args.format == "json":
        print(json.dumps(r, ensure_ascii=False, indent=1, default=str))
        return 0
    print(f"⚠ 開封 {GROUP_LABELS[args.group]}（價格到 {r['price_through']}）：印出來就是看過價格——研究日誌列出這些代號（plan §3.9）")
    for row in r["rows"]:
        lean = row["lean"]
        lean_s = (f"高 {lean['lean_high']:+d}／中 {lean['lean_mid']:+d}（{lean['clues']} 條）"
                  if lean and lean["lean_high"] is not None else "沒有可辨識的線索")
        if lean and lean.get("explicit_empty"):
            lean_s = "回報明示沒有成立的線索，不計"
        for warning in (lean or {}).get("warnings", []):
            print(f"⚠ {row['case_id']} {warning}", file=sys.stderr)
        print(f"- {row['case_id']}｜{row['ticker']}｜{row['as_of']}｜{'贏家' if row['label'] == 'winner' else '對照'}｜偏多強度 {lean_s}")
        for w in row["windows"]:
            if w.get("status"):
                print(f"    {w['window']}：{w['status']}")
                continue
            market = "、".join(f"{k} {_fmt_pct(v)}" for k, v in w["vs_market"].items())
            print(f"    {w['window']}：自己 {_fmt_pct(w['own'])}｜對主題等權組 {_fmt_pct(w['vs_cohort'])}｜對大盤 {market}")
    print(f"配對分辨：{r['pair_wins']:g}／{r['pairs']} 對 → {r['verdict']}")
    if r["bench_missing"]:
        print(f"大盤抓不到：{'、'.join(r['bench_missing'])}")
    return 0


def cmd_audit_moved(_args: argparse.Namespace) -> int:
    """**這條子命令刻意不執行 audit，只指路。**

    `audit/` 於 2026-09-04 從 `alpha/audit/` 搬到 top-level，因為那些 check 必須同時
    讀 registry、Neo4j、Engine C、leads state 與 Decision Store——**一個讀遍所有層的
    東西不可能住在 core 裡**（`tests/test_layer_separation.py::test_nothing_imports_audit`
    是這道剎車）。搬家時漏改的就是這裡，於是 `python -m alpha audit invariants`
    從 commit `5b11c85` 起**每一次呼叫都是 ModuleNotFoundError**，直到 2026-09-04
    才被實跑撞出來——L13：沒有下游消費者跑過的路徑不算接通。

    ⚠ 修法不是把 import 改指 `audit`：那會讓 `alpha/` 在 runtime 依賴 audit，
    正好反轉上面那條測試在守的依賴方向。所以這裡只印出正確入口並 fail。
    """
    print("`python -m alpha audit` 已停用——audit 站在所有層之上，不由 alpha 呼叫。",
          file=sys.stderr)
    print("請改用：python -m audit invariants", file=sys.stderr)
    return 2


def cmd_edge_replay(args: argparse.Namespace, tickers: list[str]) -> int:
    """`alpha edge --replay`：逐日重算判定序列，對 K＝1（遲滯前的現行規則）／2（本次）／3 各數撤回建議與重寫出現幾次。
    驗收寫成「現有資料回放後建議出現幾次」，不是「幾檔通過 filter」（AGENTS L14）。唯讀。"""
    from datetime import date as _date

    from .edge import EDGE_LABELS, replay_retraction_suggestions
    from .providers.edge import replay_edge_states

    if not args.replay_from:
        print("✗ --replay 要給 --from YYYY-MM-DD", file=sys.stderr)
        return 2
    start = _date.fromisoformat(args.replay_from)
    end = _date.fromisoformat(args.replay_to) if args.replay_to else _date.today()
    series = replay_edge_states(tickers, start=start, end=end)
    report: dict[str, Any] = {}
    for ticker in tickers:
        days = [(d, e["state"]) for d, e in series[ticker]]
        by_k = {k: replay_retraction_suggestions(days, confirm_runs=k) for k in (1, 2, 3)}
        report[ticker] = {"days": [{"date": d.isoformat(), "state": e["state"], "analyst_count": e.get("analyst_count"),
                                    "market_cap_usd": e.get("market_cap_usd"), "inputs_as_of": e.get("inputs_as_of"),
                                    "on_threshold": e.get("on_threshold")} for d, e in series[ticker]],
                         "by_confirm_runs": {str(k): {"suggestions": [d.isoformat() for d in r["suggestions"]],
                                                      "rewrites": [d.isoformat() for d in r["rewrites"]],
                                                      "pending_at_end": r["pending_at_end"]} for k, r in by_k.items()},
                         "runs": [{"state": s, "from": a.isoformat(), "to": b.isoformat()} for s, a, b in by_k[1]["runs"]]}
    if args.format == "json":
        print(json.dumps(report, ensure_ascii=False, indent=2, default=str))
        return 0
    print(f"回放 {start}～{end}（取得日 ≤ 當天的 Engine C 列；匯率用當下那一份）。有敘事時連續 K 次非邊緣 → 撤回建議；"
          "沒敘事時判邊緣 → 重寫（不加遲滯）。")
    for ticker in tickers:
        rep = report[ticker]
        print(f"\n## {ticker}")
        for run in rep["runs"]:
            first = next(e for e in rep["days"] if e["date"] == run["from"])
            cnt = first["analyst_count"]
            cap = first["market_cap_usd"]
            cap_s = f"{cap / 1e9:.2f}B" if cap is not None else "—"
            span = run["from"] if run["from"] == run["to"] else f"{run['from']}～{run['to']}"
            print(f"- {span}：{EDGE_LABELS.get(run['state'], run['state'])}（起日 {cnt if cnt is not None else '—'} 家、{cap_s}）")
        for k, r in rep["by_confirm_runs"].items():
            tail = "；期末有一檔待確認" if r["pending_at_end"] else ""
            print(f"  K={k}：撤回建議 {len(r['suggestions'])}（{'、'.join(r['suggestions']) or '—'}）"
                  f"／重寫 {len(r['rewrites'])}（{'、'.join(r['rewrites']) or '—'}）{tail}")
    return 0


def cmd_edge(args: argparse.Namespace) -> int:
    """研究時判邊緣（failure log #43）：名冊外的代號也能判，判定與門檻同候選板；唯讀。"""
    from .providers.edge import adhoc_edge_states

    tickers = [t.strip() for t in args.tickers if t.strip()]
    if getattr(args, "replay", False):
        return cmd_edge_replay(args, tickers)
    rows = adhoc_edge_states(tickers)
    if args.format == "json":
        print(json.dumps(rows, ensure_ascii=False, indent=2, default=str))
        return 0
    print("| 代號 | 判定 | 市值（USD） | 分析師 | 理由 | 市值來源 | 家數來源 |")
    print("|---|---|---|---|---|---|---|")
    for t in tickers:
        r = rows[t]
        cap = r.get("market_cap_usd")
        cap_s = f"{cap / 1e9:.2f}B" if cap is not None else f"—（{r.get('market_cap_absence') or '缺'}）"
        cnt = r.get("analyst_count")
        src = r.get("sources") or {}
        print(f"| {t} | {r['label']} | {cap_s} | {cnt if cnt is not None else '—'} | {'、'.join(r['reasons'])} | "
              f"{src.get('market_cap') or '—'} | {src.get('analyst_count') or '—'} |")
    lim = next(iter(rows.values()))["thresholds"] if rows else {}
    print(f"\n門檻（config/alpha_screen.json，兩條 AND）：市值 ≤ {lim.get('market_cap_max_usd', 0) / 1e9:.0f}B 美元、分析師 ≤ {lim.get('analyst_count_max')} 家。"
          "這只回答「算不算倍率候選」，不排序、不給尺寸。")
    return 0


def _print_three_lines_report(report: Any) -> None:
    """假設檔的檢查結果（`check` 與 `add` 共用）。沒有價格、沒有三條線。"""
    from .providers.three_lines import EXPLAIN_PREFIXES

    for mark, findings in (("✗", report.errors), ("⚠", report.warnings)):
        for finding in findings:
            print(f"{mark} {finding.code} {finding.message}")
            for sample in finding.samples:
                if not sample.startswith(EXPLAIN_PREFIXES):
                    print(f"    › {sample}")
    print(f"第一道（引文逐字核對）：核了 {report.quotes_checked} 格")
    for row in report.reconciliation:
        if row["status"] == "not_checked":
            print(f"第二道（對 Engine C）{row['label']}：沒核——{row['reason']}")
            continue
        if row["status"] == "scale_only":
            from .providers.three_lines import SCALE_EVIDENCE

            print(f"第二道（對 Engine C）{row['label']}：金額沒得比、倍率有旁證（{SCALE_EVIDENCE[row['scale_evidence']]}）——{row['reason']}")
            continue
        best = row["best"]
        state = "對上" if row["status"] == "matched" else ("對不上（已寫說明）" if row.get("explained") else "對不上")
        print(f"第二道（對 Engine C）{row['label']}：{state}｜假設檔 {best['spec']} {best['spec_value']:,.0f}"
              f" ↔ {best['engine']} {best['engine_value']:,.0f}｜差 {best['rel_diff']:.1%}（容忍 {row['tolerance']:.0%}）")
    print(f"ERROR {len(report.errors)}｜WARN {len(report.warnings)}｜對帳對不上或倍率有疑問、還沒寫說明 {len(report.unexplained)}")


def _three_lines_card(args: argparse.Namespace) -> int:
    """做深卡的四個動作：`check`／`add`（假設檔 → 帳）與 `show`／`list`（讀帳）。"""
    from . import three_lines as core
    from .providers import three_lines as provider

    if args.action in ("check", "add"):
        try:
            spec = json.loads(Path(args.spec).read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            print(f"✗ {args.spec} 讀不到或不是 JSON：{exc}", file=sys.stderr)
            return 2
        if args.action == "check":
            report = provider.check_spec(spec)
            if args.format == "json":
                print(json.dumps(report.as_dict(), ensure_ascii=False, indent=2, default=str))
            else:
                _print_three_lines_report(report)
            return 2 if report.errors else (1 if report.unexplained else 0)
        try:
            record, report = provider.add_card(spec, reason=args.reason)
        except AlphaError as exc:
            print(f"✗ {exc}", file=sys.stderr)
            return 1
        _print_three_lines_report(report)
        print(f"✓ 寫入 {record['ticker']} {record['card_id']}（第 {record['revision']} 版）"
              + (f"，取代 {record['supersedes_id']}" if record.get("supersedes_id") else ""))
        print(f"  帳上只存假設檔與這次的核對摘要——三條線每次看的時候用當天的現價現算。"
              f"蒐證與寫作都結束後再看：python -m alpha three-lines show {record['ticker']}")
        _refresh_after_write([record["ticker"]], source="three_lines")
        return 0
    if args.action == "show":
        try:
            ticker, _company_id = _resolve_company(args.ticker)
        except AlphaError as exc:
            print(f"✗ {exc}", file=sys.stderr)
            return 2
        try:
            view = provider.card_view(str(ticker))
        except provider.ThreeLinesSourceError as exc:
            print(f"✗ {exc}", file=sys.stderr)
            return 2
        if args.format == "json":
            print(json.dumps(view, ensure_ascii=False, indent=2, default=str))
        elif view["status"] == "ok" and args.format == "html":
            from . import three_lines_page  # 只有印網頁時才載入（文字卡與 json 用不到）

            page = three_lines_page.card_page(view, theme=args.theme)
            if args.out:
                Path(args.out).write_bytes(page.encode("utf-8"))
                print(f"✓ 寫到 {args.out}（{view['ticker']} 第 {view.get('revision')} 版；用瀏覽器開）")
            else:
                print(page)
        elif view["status"] == "ok":
            print(core.render_card(view))
        else:
            print(f"{view['ticker']}：{view['reason']}（{view['absence_kind']}）")
        for line in view.get("ledger_errors") or ():
            print(f"⚠ 帳上有讀不懂的行：{line}", file=sys.stderr)
        return 0 if view["status"] == "ok" else 1
    listing = provider.list_cards()
    if args.format == "json":
        print(json.dumps(listing, ensure_ascii=False, indent=2, default=str))
    else:
        print(f"三條線卡｜現行 {len(listing['cards'])} 張（照代號排、不是排名；沒有價格——三條線用 show 現算）")
        for row in listing["cards"]:
            stale = row["stale"]
            tail = "" if stale["state"] == "fresh" else f"｜⚠ 可能過期（{stale['state']}）：{stale['detail']}"
            print(f"- {row['ticker']}｜第 {row['revision']} 版（{str(row['created_at'])[:10]}）｜資產負債表日 "
                  f"{row['balance_sheet_period_end']}｜軌別 {core.TRACKS.get(row['track'], row['track'])}{tail}")
    for line in listing["ledger_errors"]:
        print(f"⚠ 帳上有讀不懂的行：{line}", file=sys.stderr)
    return 0


def cmd_three_lines(args: argparse.Namespace) -> int:
    """三條線（Phase 9B）。只印、不判、不排名、不給尺寸；不是可開的前提。

    - `screen`：候選板的機械快篩——事實＋單一換算尺的反推行。唯讀、零網路。
    - `check <假設檔>`：乾跑——契約、引文逐字核對、和 Engine C 對帳。不寫檔、**不讀現價**。
    - `add <假設檔> [--reason]`：先 check；沒有 ERROR、對帳差異都寫了說明，才在帳上追加一版。**不印三條線**。
    - `show <代號>`：現行那一版＋當下的現價現算。`list`：每家的現行卡與過期了沒（沒有價格）。

    ⚠ `screen` 與 `show` 的內容由現價導出：做深蒐證中不要跑（偵探：寫之前不看價格）。順序是 假設檔 → check → add → 才看。
    """
    from . import three_lines as core
    from .providers import three_lines as provider

    if args.action != "screen":
        return _three_lines_card(args)
    tickers: list[str] | None = None
    if args.tickers:
        tickers = []
        for raw in args.tickers:
            try:
                resolved, _company_id = _resolve_company(raw)
            except AlphaError as exc:
                print(f"✗ {raw}：{exc}", file=sys.stderr)
                return 2
            tickers.append(str(resolved))
    try:
        table = provider.screen_table(tickers)
    except provider.ThreeLinesSourceError as exc:
        print(f"✗ {exc}", file=sys.stderr)
        return 2
    if args.format == "json":
        print(json.dumps(table, ensure_ascii=False, indent=2, default=str))
    else:
        print(core.render_screen(table))
    return 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
