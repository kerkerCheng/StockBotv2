"""engine_b.cli — pending leads 的 list／triage／advance／annotate 命令列入口。

給 `/daily-brief` skill 一條 deterministic 持久化路徑：research agent 做語意
triage 判斷，這支 CLI 負責寫入狀態機（不讓 agent 手寫 JSON 冒險汙染 store）。
狀態語意與不變式（lead 狀態不影響 evidence tier）全在 engine_b/leads.py。

用法:
    python -m engine_b.cli register --source theme_scan:<主題> --url <url> --title "..."
    python -m engine_b.cli list [--status pending]
    python -m engine_b.cli triage <lead_id> --go --tier 3 --reason "有新角度" \
        --content-type structural_fact --decision-impact structure_change
    python -m engine_b.cli advance <lead_id> researching
    python -m engine_b.cli annotate <lead_id> --ref outcome=audio_obtained
    python -m engine_b.cli counts
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from engine_b import leads  # noqa: E402
from engine_b import priority  # noqa: E402
from engine_b import routine_config  # noqa: E402


class PriorityContextError(RuntimeError):
    """pq1 排序需要的 current-authority context 無法取得。"""


def _tracked(arg: str | None) -> frozenset[str]:
    return frozenset(t.strip().upper() for t in (arg or "").split(",") if t.strip())


# ⚠ 2026-09-26（Phase 2 Step 2.8，plan A4）：取「瓶頸成員資格」的函式與它的 sub≥4 門檻常數刪除——
# pq1 字典序的第五鍵「公司坐在 sub≥4 的難替代邊上就往前排」是跨檔排序退役（G1／G2）後殘留在研究注意力入口的
# 最後一處（Phase 0 偏差 #33 延到本 Phase）。drain 從此不為排序讀 Neo4j；優先序＝使用者點名＋分類＋lead 時間。


def _held(*, strict: bool = False) -> tuple[frozenset[str], frozenset[str]]:
    """Google Sheet 的實際持股（ticker 與 company_id）。

    `tracked_tickers` 由 lifecycle ＋ 未結案 cohort 導出，**不含持股**——因此在此
    之前，一檔真的有部位、卻還沒建 cohort 的標的在 pq1 排序上等於不存在。
    持股是唯讀輸入，取不到就回空集合（排序退回原行為），不阻斷 drain。
    """

    try:
        from fetchers.gsheets import fetch_portfolio

        rows = fetch_portfolio(strict_operational=True)
    except Exception as exc:
        if strict:
            raise PriorityContextError("無法載入 Google Sheet 持股 context") from exc
        return frozenset(), frozenset()
    tickers: set[str] = set()
    company_ids: set[str] = set()
    for row in rows:
        ticker = str(row.get("ticker") or "").strip().upper()
        if ticker and ticker != "—":
            tickers.add(ticker)
            # Sheet 用 execution symbol（FRA:2DG）；lead 的 cashtag 是 research
            # ticker（$SIVE）。兩者都收，交集比對才不會漏。
            if ":" in ticker:
                tickers.add(ticker.split(":", 1)[1])
        # Sheet 自己帶的 id 不論 registry 有沒有都照收（舊語意；只加不減）。
        company_id = row.get("company_id") or row.get("neo4j_id")
        if company_id:
            company_ids.add(str(company_id))
    # 身分解析改走共用的那一段（Phase 3 Step 3.6：`portfolio/holdings.py`，候選板的「已持有」同一份）。
    # ⚠ **語意不變**：這裡是**全部持股**（含 beta——它餵 pq1 的「持股關聯」鍵），不排除 beta、不看股數；
    # Sheet 讀不到時上面已 fail closed。解析多出來的 company_id（Sheet 沒帶 id、但 registry 嚴格比對得到的列）
    # 2026-09-29 實測對全部 1,163 條 lead 的 pq1 排序逐位不變。
    # 同一家公司三個字串：Sheet 是 execution symbol（FRA:2DG）、registry 是 research
    # ticker（SIVE.ST）、推文 cashtag 是 base（$SIVE）。lead 的 entities 是 harvest
    # 當時算的、不會重算，所以要從持股這一側補上 research ticker 與其 base 形式，
    # 否則「我持有的公司被點名」永遠比對不到。
    try:
        from portfolio.holdings import resolve_holdings

        for holding in resolve_holdings(rows)["rows"]:
            if holding["company_id"]:
                company_ids.add(str(holding["company_id"]))
            research = str(holding.get("research_ticker") or "").upper()
            if research:
                tickers.add(research)
                if "." in research:
                    tickers.add(research.split(".", 1)[0])
    except Exception:
        pass
    return frozenset(tickers), frozenset(company_ids)


def _cmd_list(args: argparse.Namespace) -> int:
    store = leads.load(args.leads)
    rows = list(store["leads"].values())
    is_default_store = (
        Path(args.leads).resolve() == leads.DEFAULT_LEADS_PATH.resolve()
    )
    if args.status:
        rows = [l for l in rows if l["status"] == args.status]
    if args.by_priority:
        try:
            held_tickers, held_company_ids = _held(strict=is_default_store)
        except PriorityContextError as exc:
            print(f"錯誤：pq1 priority context 無法讀取：{exc}", file=sys.stderr)
            return 2
        ranked = priority.rank_leads(
            rows,
            tracked_tickers=_tracked(args.tracked),
            held_tickers=held_tickers,
            held_company_ids=held_company_ids,
        )
        rows = [lead for _rank, lead in ranked]
        scores = {lead["lead_id"]: rank.label for rank, lead in ranked}
    else:
        rows.sort(key=lambda l: (l.get("published_at") or "", l["lead_id"]), reverse=True)
        scores = {}
    # 分類層的每日硬上限（Phase 2 Step 2.3，2026-09-19）。
    # ⚠ **cap 在這裡執行，不在 prompt 裡**：把數字寫進 prompt 讓 LLM 自己數，
    # 等於讓被管的人管自己（L15：語意交給語言處理，**權限永遠 deterministic**）。
    # ⚠ **截斷必須說話**（INV-3）：「本批 30 則」與「總共只有 30 則」是兩件事，
    # 不印跳過數的話，暴量那天看起來會跟平常一模一樣。
    skipped = 0
    if getattr(args, "triage_batch", False):
        from .lead_text import attach, summary_line
        from .radar import is_radar_lead
        from .routine_config import triage_daily_limit

        limit = triage_daily_limit()
        # 外部雷達的 lead（Phase 7 Step 7.0f，二手、tier 4）排在所有非雷達 lead **之前**才截上限（Phase 9C Step 9C.5，
        # 2026-12-10 改；原 7.0f 排在最後）：短版 ② 市場大事列的就是今天雷達收下的每一則，排最後時暴量那天（12-10 新進
        # 131 則、上限 90）② 七則全是「還沒分類」。雷達每天最多寫 radar.max_items＋radar.max_market_items 則（12-10 是
        # 5＋10），排前面最多佔這麼多名額，擠不掉 harvest 的批次；沒進本批的 harvest lead 照樣印出來、明天接著分。
        # 兩邊各自的順序照原排序不動。
        radar_rows = [lead for lead in rows if is_radar_lead(lead)]
        rows = radar_rows + [lead for lead in rows if not is_radar_lead(lead)]
        # 分類器看得到什麼（failure log #105）：截上限**之前**先抓內文；看不到任何內文的不送分類、不佔上限。
        rows, held, text_counts = attach(rows, fetch=not getattr(args, "no_fetch", False))
        total = len(rows)
        radar_rows = [lead for lead in rows if is_radar_lead(lead)]
        rows = rows[:limit]
        skipped = total - len(rows)
        from . import event_watch
        from .intake_review import prepare
        watch_data = event_watch.load_watches() if is_default_store else {}
        rows, review = prepare(rows, store, watch_data, images=is_default_store)
        if is_default_store and args.status == "pending" and args.json and not getattr(args, "no_fetch", False):
            from . import history_review as hr
            try:
                from datetime import timedelta
                from .watch_poll import OUT_DIR
                today = event_watch._today()
                last = OUT_DIR / f"triage_batch_{today - timedelta(days=1)}.json"
                prior = json.loads(last.read_text(encoding="utf8")).get("payload", []) if last.exists() else []
                extra = hr.extra(store, hr.manifest(), fresh=len(rows), limit=limit, last_batch=prior,
                                 chunk=routine_config.load_llm()["triage_chunk_size"], today=today)
            except (OSError, ValueError, KeyError) as exc:
                print(f"回撈失敗（保留新件）{exc}", file=sys.stderr)
            else:
                rows.extend(extra)
                review["recall"] = len(extra)
        radar_in_batch = sum(1 for lead in rows if is_radar_lead(lead))
        note = (f"（分類層每日上限 {limit}：本批 {len(rows)} 則"
                + (f"，**還有 {skipped} 則沒進本批**，明天或互動 session 再處理）" if skipped
                   else "，未達上限）")
                + (f"；外部雷達 {len(radar_rows)} 則排在最前（進本批 {radar_in_batch} 則）" if radar_rows else ""))
        # json 模式印到 stderr，不污染 stdout 的 JSON（呼叫端可能直接 pipe 給 jq）
        print(note, file=sys.stderr if args.json else sys.stdout)
        print(summary_line(text_counts, held), file=sys.stderr if args.json else sys.stdout)
        print(f"初篩補讀 {review}", file=sys.stderr if args.json else sys.stdout)
    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
        return 0
    if not rows:
        print("（無符合 leads）")
        return 0
    for l in rows:
        tri = l.get("triage") or {}
        tag = f" [{tri.get('decision')}·tier{tri.get('tier')}]" if tri else ""
        prefix = f"[{scores[l['lead_id']]}] " if l["lead_id"] in scores else ""
        print(f"{prefix}{l['lead_id']}  {l['status']:15}{tag}  {l['source']}")
        print(f"    {l.get('title') or '(無標題)'}  {l.get('url')}")
    return 0


def _cmd_register(args: argparse.Namespace) -> int:
    """把題材掃描／手動發現註冊成 pending lead，仍走 URL-hash 冪等入口（舊 `weekly:` 標籤是同一管道的歷史名稱）。"""
    store = leads.load(args.leads)
    try:
        lead_id, is_new = leads.register(
            store,
            source=args.source,
            url=args.url,
            title=args.title,
            published_at=args.published_at,
        )
    except ValueError as exc:
        print(f"register 失敗：{exc}", file=sys.stderr)
        return 1
    leads.save(store, args.leads)
    print(f"{lead_id}  {'new' if is_new else 'existing'}")
    return 0



def _print_classification_gaps(gaps: list[dict]) -> None:
    if not gaps:
        return
    print()
    print(
        f"⚠ 另有 {len(gaps)} 筆 active lead 因 classification 缺漏而 withheld；"
        "先 backfill／重做 triage，不能以 unknown 參與排序："
    )
    for gap in gaps:
        print(
            f"  [classification-health] {gap['lead_id']}  {gap['status']}  "
            f"理由={gap['issue']}"
        )


def _fired_watch_summary() -> tuple[dict[str, list[dict]], list[dict]]:
    """同一份等待名冊供列件、補查分配與早期追查使用，包含已命中待判的輪詢。

    讀不到 registry 時照列新件，暫不派多餘補查，交代未核。
    """
    from engine_b import event_watch as ew
    # 分堆**呼叫佇列段的唯一分類** `classify_watch`，不在這裡另寫一份（L16）。2026-09-29 3.6 覆核：原本這裡自己分，
    # `wake_brief` 的 date watch 醒來會落到「假設對照」、敘事自己的 `brief:` 反證醒來落到「反證待檢」——正是 3.4 在
    # classify_watch 修過的錯 consumer，第二份分類沒跟著改。敘事該重寫（醒來／觸及／到期未判）另成一堆。
    from engine_b.queue_segments import classify_watch

    by_segment = {"fired_lead_requeue": "lead", "fired_pq2_wake": "pq2", "semantic_pending_check": "disproof",
                  "fired_reading_reread": "reading", "fired_hypothesis_check": "hypothesis",
                  "narrative_rewrite": "narrative", "wake_screen_hold": "wake_hold",
                  "poll_hits_pending": "poll"}
    out: dict[str, list[dict]] = {name: [] for name in by_segment.values()}
    watches = []
    try:
        watches = ew.load_watches(require_existing=True)["watches"]
        for watch in watches:
            segment = classify_watch(watch)
            if segment is not None:
                out[by_segment[segment]].append(watch)
    except Exception as exc:  # 名冊不明仍讓新件進來，但不把缺資料當作有空位。
        out["unknown"] = [{"reason": f"等待名冊未核（{type(exc).__name__}）"}]
        print("等待名冊未核，補查暫不派發。", file=sys.stderr)
    return out, watches


def _print_segment_counters(pending_count: int, fired: dict[str, list[dict]]) -> None:
    """段 0–1 常駐計數器（L14：防呆要自己出現）。段序定義見 engine_b/queue_segments.py。"""
    if fired.get("unknown"):
        print(f"段0 pending 分流 {pending_count}｜段1 等待名冊未核，補查暫不派發")
        print(_closure_line())
        return
    print(
        f"段0 pending 分流 {pending_count}｜段1 fired 未消化："
        f"lead 型 {len(fired['lead'])}（→ `engine_b.cli consume-fired`）／"
        f"pq2 型 {len(fired['pq2'])}（→ `engine_b.todo sync`）／"
        f"輪詢命中待判 {len(fired.get('poll') or [])}（→ `engine_b.watch_poll queue`）／"
        f"假設對照 {len(fired['hypothesis'])}（→ 對照後 `engine_b.event_watch consume <id>`）／"
        f"反證待檢 {len(fired.get('disproof') or [])}（→ `engine_b.event_watch semantic-queue` → `judge`）／"
        f"讀圖該重讀 {len(fired.get('reading') or [])}（→ `alpha structure-reading <node> --add`）／"
        f"叫醒擋下待確認 {len(fired.get('wake_hold') or [])}（→ `engine_b.event_watch wake-queue` → `wake-judge`）／"
        # failure log #215（L17 對稱面）：心跳段 3 早已標成子集，這裡沒跟上——兩輪排程 drain 收尾都把這裡的 0 和 ⑤ 的 7 並排
        f"敘事該重寫 {len(fired.get('narrative') or [])}（只數叫醒的等待；裁決點過了、連結斷、騎舊讀圖、起始門失效住 ⑤"
        f"「敘事該重寫」，收尾以 ⑤ 為準 → research-drain 敘事段）"
    )
    for watch in fired["hypothesis"]:
        fact = str(watch.get("fact") or "")[:70]
        print(f"      ⚠ {watch['watch_id']}：{fact or '按等待編號用 engine_b.hypotheses question 查原題'}")
    print(_closure_line())


def _print_held_pending(store_leads: dict[str, dict]) -> None:
    """段 0 裡 daily 不送分類的那幾則（failure log #105：分類器看不到任何內文）——互動 session 讀全文後 `triage`。"""
    from .lead_text import held_pending

    held = held_pending(store_leads)
    if not held:
        return
    print(f"  段0 其中無內文、daily 不送分類 {len(held)} 則（讀全文後 `engine_b.cli triage <lead> …`）：")
    for lid in held[:10]:
        lead = store_leads[lid]
        print(f"      {lid}  {lead.get('source')}  {str(lead.get('title') or '')[:60]}  {lead.get('url')}")
    if len(held) > 10:
        print(f"      …另 {len(held) - 10} 則（`engine_b.cli list --status pending`）")


def _closure_line() -> str:
    """段 5（每檔閉環）一行：到終局幾檔、下一檔是誰。讀不到就說讀不到，不印 0。"""
    try:
        from alpha import closure
        from alpha.providers.closure import collect_backlog

        rows, notes = collect_backlog()
        if not rows:
            return "段5 每檔閉環：未讀到（" + "；".join(notes) + "）"
        return closure.render_summary(closure.summarize(rows), notes=notes)
    except Exception as exc:  # noqa: BLE001 — drain 的主責是研究佇列；閉環讀不到由 audit 現形
        return f"段5 每檔閉環：未讀到（{type(exc).__name__}）"


def _cmd_consume_fired(args: argparse.Namespace) -> int:
    """佇列段 1（fired_lead_requeue）的 consumer：把 fired 的追源 watch 排回 pq1。

    機械、零 token、不改任何 authority；語意見 `leads.consume_fired_lead_watches`。
    """
    from engine_b import event_watch as ew

    store = leads.load(args.leads)
    watch_data = ew.load_watches()
    result = leads.consume_fired_lead_watches(store, watch_data)
    # 追源型到期（Phase 1 Step 1.7，A3）：lead 轉終局 `watch_expired` 並計數，不佔 pq2
    newly_expired = ew.mark_expired(watch_data)
    result["trace_expired_closed"] = leads.close_expired_trace_watches(store, watch_data)
    from .discovery import retry_public
    result["public_retry"] = retry_public(store, watch_data, today=ew._today())
    if args.dry_run:
        print(json.dumps({**result, "dry_run": True}, ensure_ascii=False, indent=2))
        return 0
    if (result["requeued"] or result["reactivated"] or result["consumed"] or newly_expired
            or result["trace_expired_closed"] or result["public_retry"]["requeued"]):
        leads.save(store, args.leads)
        ew.save_watches(watch_data)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def _cmd_trace_watch_sync(args: argparse.Namespace) -> int:
    """每則停放的等待對齊現行規則（`leads.sync_trace_watches`；failure log #1、#15）。名冊變動後也跑這一個。

    機械、零 token、只動 pq1 狀態（lead refs、watch registry）。`--dry-run` 只印收據不寫檔。
    """
    from engine_b import event_watch as ew

    store = leads.load(args.leads)
    watch_data = ew.load_watches()
    result = leads.sync_trace_watches(store, watch_data)
    if not args.dry_run:
        leads.save(store, args.leads)
        ew.save_watches(watch_data)
    if args.json:
        print(json.dumps({**result, "dry_run": bool(args.dry_run)}, ensure_ascii=False, indent=2))
        return 0
    labels = {
        "created_entity": "新建：等具名公司的一手文件", "created_date": "新建：等日子（觸發條件沒點名已登記公司）",
        "retargeted": "改標的（舊的等待跟著觸發條件改）", "unchanged": "不變",
        "no_wait_none": "明確不等（觸發條件寫「無」）", "no_wait_ownership": "不等：本身是持股申報",
        "no_wait_other": "不等：其他", "requires_user": "向你要文件（不建 watch）",
        "round_over": "這一輪已到期結案（不復活；再停放才是新的一輪）",
    }
    print(f"停放等待對齊{'（試跑，未寫檔）' if args.dry_run else ''}：")
    for key, label in labels.items():
        print(f"  {label}：{result['counts'][key]}")
    return 0


def _cmd_reconcile_action_leads(args: argparse.Namespace) -> int:
    """線索的站跟著它綁的入圖包走（`leads.reconcile_action_leads`）：停放卻有包的改回已備包或已入圖。

    `audit invariants` 的 Lifecycle 報「停放卻綁著有效入圖包」時跑這一個。純簿記、零 token、只動 pq1 狀態；
    `--dry-run` 只印收據不寫檔。改到已備包的，接著照常 complete-ra。
    """
    store = leads.load(args.leads)
    result = leads.reconcile_action_leads(store)
    if not args.dry_run and result["moved"]:
        leads.save(store, args.leads)
    if args.json:
        print(json.dumps({**result, "dry_run": bool(args.dry_run)}, ensure_ascii=False, indent=2))
        return 0
    station = {"action_prepared": "已備包", "applied": "已入圖", "parked": "停放"}
    print(f"線索對站{'（試跑，未寫檔）' if args.dry_run else ''}：看了 {result['examined']} 則綁著入圖包的線索，"
          f"改站 {len(result['moved'])} 則")
    for row in result["moved"]:
        number = f"[{row['pq2']}]" if row.get("pq2") else row["research_action_id"]
        print(f"  {row['lead_id']}：{station.get(row['from'], row['from'])} → {station.get(row['to'], row['to'])}（包 {number}）")
    return 0


def _cmd_drain(args: argparse.Namespace) -> int:
    """列出 pq1 接下來的 bounded jobs，供 agent 逐個研究與 checkpoint。

    依 priority 取 triaged_go／researching leads。命令本身不執行語意研究。
    ⚠ 2026-09-23（Phase 0 Step 0b.4）：原本會先合併使用者已核准的 Decision work order 與
    assessment-gap 工單（`--decision-work-orders`）；兩者隨 decision_lab 研究側退役。
    """
    from . import coverage_review, issuer_review, lead_state

    preview = getattr(args, "background_preview", False)
    is_default_store = Path(args.leads).resolve() == leads.DEFAULT_LEADS_PATH.resolve()
    if preview and not is_default_store:
        print("背景試算只支援正式名冊，避免以不同來源拼出工量。", file=sys.stderr)
        return 2
    try:
        store = leads.load(args.leads)
        # load 允許初次建帳時傳回空骨架，預覽必須確實讀到主名冊。
        if preview and (not Path(args.leads).is_file() or getattr(store, "revision", True) is None
                        or not isinstance(store.get("leads"), dict)):
            raise ValueError("線索名冊缺失或格式錯誤")
    except (OSError, ValueError, TypeError) as exc:
        if not preview:
            raise
        print(f"線索名冊未核，無法試算 {type(exc).__name__}", file=sys.stderr)
        return 2
    config = routine_config.load_config(Path(args.routine_config))
    limit = (
        args.limit
        if args.limit is not None
        else int(config["pq1"]["drain_limit_per_run"])
    )
    tracked = frozenset() if preview else (
        _tracked(args.tracked)
        if args.tracked is not None
        else routine_config.discover_tracked_tickers(config)
    )
    fired, watches = _fired_watch_summary()
    pending_count = sum(
        1 for l in store["leads"].values() if l.get("status") == "pending"
    )
    all_candidates = [
        l for l in store["leads"].values()
        if l["status"] in ("triaged_go", "researching")
    ]
    gap_by_id = {
        row["lead_id"]: row
        for row in leads.classification_gaps(store)
    }
    classification_gaps = [
        gap_by_id[lead["lead_id"]]
        for lead in all_candidates
        if lead["lead_id"] in gap_by_id
    ]
    candidates = [
        lead for lead in all_candidates
        if lead["lead_id"] not in gap_by_id
    ]
    # 回看只讀本機。持股 context 失敗時仍能接手，但後面的線索排名依舊拒絕。
    if not args.json and not preview:
        _print_segment_counters(pending_count, fired)
        if is_default_store:
            from datetime import date
            from engine_b import research_review

            print(research_review.status(date.today()).detail())
    supplements = preview or getattr(args, "supplements", False)
    if supplements:
        limit = min(coverage_review.SUPPLEMENT_LIMIT, limit)
    try:
        # 清完新件再盤點補查時，沒有新件要排序，不需要為空清單連線取持股。
        held_tickers, held_company_ids = ((frozenset(), frozenset()) if preview or (supplements and not candidates)
                                          else _held(strict=is_default_store))
    except PriorityContextError as exc:
        print(f"錯誤：pq1 priority context 無法讀取：{exc}", file=sys.stderr)
        return 2
    ranked = [] if preview else priority.rank_leads(
        candidates,
        tracked_tickers=tracked,
        held_tickers=held_tickers,
        held_company_ids=held_company_ids,
    )
    # ⚠ `limit=0` 就是零件（D12：daily 不做研究），不是無上限。
    lead_batch = ranked[:max(0, limit)]
    from .history_review import manifest, outstanding
    unknown = []
    try:
        entries = manifest() if is_default_store else {}
        # 歷史批次有固定、非空的範圍。名冊存在且無未查件才可報零。
        if preview and not entries:
            raise ValueError("缺歷史回閱名冊")
        overdue = list(outstanding(store, entries))
        if preview and entries.keys() - store["leads"].keys():
            unknown.append("歷史")
            print("歷史回閱名冊未核，部分舊件無法對回主名冊。", file=sys.stderr)
    except (OSError, KeyError, ValueError) as exc:
        print(f"歷史回閱名冊未核 {type(exc).__name__ if preview else exc}", file=sys.stderr)
        unknown.append("歷史")
        entries, overdue = {}, []
    # 新件佔滿就不送舊案；補分類還沒完成時也要先處理新件。
    from datetime import datetime, timezone
    current = datetime.now(timezone.utc)
    same_registry = watches if is_default_store and not fired.get("unknown") else ()
    groups, checks = coverage_review.tasks(store, current, watches=same_registry)
    deferred_titles = checks.get("title_retry", 0) + checks.get("title_withheld", 0)
    actionable = pending_count - deferred_titles
    waiting = any(fired.values())
    blockers = [why for why, present in (("待初篩", actionable), ("補分類", classification_gaps),
                                        ("已醒或待核", waiting), ("可辦新件", supplements and candidates)) if present]
    blocked = bool(blockers)
    room = 0 if blocked else max(0, limit - len(lead_batch))
    probes, skipped = [], {}
    early_versions = {} if supplements and not preview else None
    if fired.get("unknown"):
        unknown.extend(("早期", "跨題"))
    elif is_default_store and (room or preview):
        from . import early_research
        try:
            probes, skipped = early_research.tasks(store, watches, current, audit_versions=early_versions)
            if skipped:
                print(f"早期追查另核 {dict(skipped)}", file=sys.stderr)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            print(f"早期問題待核，暫不派查 {type(exc).__name__}", file=sys.stderr)
            unknown.append("早期")
    if waiting:
        print("等待待核或敘事仍待處理，補查本批未派，原件仍留原佇列。", file=sys.stderr)
    batch = coverage_review.allocate(groups, probes, overdue, room=room,
                                     day=current.astimezone(coverage_review.TPE).date())
    if preview:
        report = coverage_review.preview(groups, probes, overdue, batch, blockers=blockers,
                                         unknown=unknown, skipped=skipped, checks=checks, limit=limit)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0
    probe_batch, check_batch, review_batch = batch
    if supplements:
        print("補查盤點", "待新件" if blocked else "可接手", *coverage_review.batch_counts(*batch).values(),
              file=sys.stderr if args.json else sys.stdout)
    issuer_gaps = checks.get("issuer_unverified", 0)
    if checks.get("input") or issuer_gaps or checks.get("issuer_withheld"):
        print(f"漏件核對 {checks}，本批另派 {len(check_batch)}，搜尋標題在段 0 補分", file=sys.stderr)
    subjects = [lead["lead_id"] for _, lead in lead_batch]
    subjects.extend(row["lead_id"] for row in review_batch
                    if (store["leads"][row["lead_id"]].get("recall") or {}).get("layer_question"))
    context = _parked_context(store, entries, subjects)

    from .research_handoff import requeued_files
    filings = {row["lead_id"]: issuer_review.review(row, store, current, same_registry)
               for _, row in lead_batch}

    def show_filing(review):
        if review:
            print(f"           {review['question']}")
            if review.get("proof"):
                print(f"           交割原件 {review['proof']}")
            if review.get("watch_ids"):
                print("           舊題 " + "、".join(review["watch_ids"]))

    files = {row["lead_id"]: requeued_files(row, same_registry, store["leads"]) for _, row in lead_batch}
    # 排定名額後才比對同一收件。只提示已有的工作，不從另一條路徑借題文或完成狀態。
    selected = set(files).union(r["lead_id"] for part in batch for r in part)
    overlap = {}
    if is_default_store and selected:
        history_ids = {r["lead_id"] for r in overdue} - {r["lead_id"] for r in review_batch}
        overlap = _same_intake(selected, history_ids, current.astimezone(coverage_review.TPE).date())

    def show_overlap(k):
        if k in overlap:
            print("           同件另核 " + "、".join(overlap[k]) + "（依各自原題與名額）")

    def show_context(k):
        if matches := context.get(k):
            print(f"           暫緩舊案有 {len(matches)} 則同公司或同供應層，僅供比對。"
                  f"最近 {matches[0]['lead_id']}，全表見 related {k}")

    def show_dispatch(body):
        # 正式補查只在完整題文送出後開始計時。JSON 的核對行留在 stderr。
        print(body, flush=True)
        if supplements and is_default_store and any(batch):
            from . import supplement_audit
            print(supplement_audit.marker(batch, store, entries, body, early_versions),
                  file=sys.stderr if args.json else sys.stdout)

    if args.json:
        rows = [
            {"kind": "lead", "priority": rank.label, "lead": _queue_lead(lead)}
            for rank, lead in lead_batch
        ] + [
            {"kind": "early_probe", "lead": row} for row in probe_batch
        ] + [
            {"kind": "coverage_review", "lead": row} for row in check_batch
        ] + [
            {"kind": "recall_review", "lead": row} for row in review_batch
        ] + [
            {"kind": "withheld_unclassified_lead", "health": gap}
            for gap in classification_gaps
        ] + [
            # 段 1 的 fired 未消化：只在非零時出現，讓「沒有」與「沒讀到」分得開。
            ({"kind": "watch_registry_unverified", **watch} if target == "unknown"
             # 列件只交接工作。題文及證據由原佇列供應，預篩與影子判斷永不隨名冊輸出。
             else {"kind": "fired_watch_pending", "target": target, "watch": {"watch_id": watch["watch_id"]}})
            for target, items in fired.items() for watch in items
        ]
        for item in rows:
            k = (item.get("lead") or {}).get("lead_id")
            if k in overlap:
                item["same_intake"] = overlap[k]
            if item["kind"] == "lead" and filings.get(k):
                item["filing_review"] = filings[k]
            if item["kind"] == "lead" and files.get(k) is not None:
                item["requeued_files"] = files[k]
            if matches := context.get(k):
                item["deferred_context"] = dict(count=len(matches), latest=matches[0])
        show_dispatch(json.dumps(rows, ensure_ascii=False, indent=2))
        return 0
    if issuer_gaps:
        print(f"申報舊題有 {issuer_gaps} 份待核主體、期間或題目，未計為已讀")
    _print_held_pending({k: r for k, r in store["leads"].items() if not lead_state.title_only(r)})
    if checks.get("title_withheld"):
        print(f"搜尋標題 {checks['title_withheld']} 則因限制或日期待核，先處理其餘可辦件")
    if checks.get("title_to_classify"):
        for row in store["leads"].values():
            if (row.get("status") == "pending" and lead_state.title_result(row, store)):
                print(f"已核標題待補分 {row['lead_id']}｜核對結果 {row['coverage_checks'][-1]['result']}")
    if checks.get("title_retry"):
        print(f"搜尋標題 {checks['title_retry']} 則已記受阻，隔日再問，不占本輪")
    for task in groups["標題"]:
        print(f"  待補分 {task['lead_id']} {task['url']} {task['question']}｜回覆版本 {task['token']}")
    if not lead_batch and not classification_gaps and not overdue and not probe_batch and not check_batch:
        if waiting and limit and not pending_count:
            return 0
        if limit and pending_count:
            print(f"尚未分類 {pending_count} 則，可先補 {actionable}，另待重試或核對 {deferred_titles}")
            return 0
        # ⚠⚠ **「上限為 0」與「真的沒有」不得同形**（L12／L13-2，2026-09-20 實測）。
        # Phase 2（D12）把 `drain_limit_per_run` 歸零讓 daily 不做研究，而本行原本一律印
        # 「佇列已空」——實測當天 `drain` 說空、`drain --limit 20` 卻列出 **14 件**。
        # 那句假話正好擋住 research-drain skill，因為該 skill 逐字規定「順序只認 drain 的輸出」。
        # ⚠ 這不是放寬限制：limit 照舊生效、一件都不會多做；只是把「為什麼沒有」說出來。
        if not limit:
            waiting = sum(1 for l in store["leads"].values()
                          if l.get("status") in ("triaged_go", "researching"))
            print(f"（研究層已關閉：`drain_limit_per_run=0`（D12：daily 不做研究）。"
                  f"**這不是「沒有東西」**——待研究 lead 實際有 {waiting} 條。"
                  f"互動 session 要做研究請用 `--limit <N>` 覆寫。）")
        elif not issuer_gaps:
            print("（pq1 佇列已空——無可研究 lead）")
        return 0
    if lead_batch:
        print(f"pq1 drain：接下來 {len(lead_batch)} 件：")
    for rank, l in lead_batch:
        print(f"  [{rank.label}] {l['lead_id']}  {l['status']:12}  {l['source']}")
        show_overlap(l["lead_id"])
        print(f"           {l.get('title') or '(無標題)'}  {l.get('url')}")
        if (l.get("refs") or {}).get("trace_requeue_trigger") == "public_document_retry":
            print("           公開取件補查：換原站、公告索引或解析方式，記本次入口和未答條件")
        if question := (l.get("triage") or {}).get("layer_question"):
            print(f"           供應層待驗 {question}")
        show_filing(filings.get(l["lead_id"]))
        show_context(l["lead_id"])
        previous = _previous_conclusion(l, files[l["lead_id"]])
        if previous:
            print(f"           ↩ {previous}")
    _print_classification_gaps(classification_gaps)

    def write_tasks():
        for index, p in enumerate(probe_batch, 1):
            print(f"早期主動追查 {index}/{len(probes)}（當日收件先做，優先查買方與供應層） {p['lead_id']}")
            show_overlap(p["lead_id"])
            if prev := p.get("previous"):
                print(f"  上次{prev['action']} {prev['at']} {prev.get('source', '')}｜"
                      f"{prev.get('result') or '原件或等待版本未核，須重新核對'}")
            print(f"  {p['question']}｜查核方向 {p['next']}｜原等待 {p['due']}")
            print(f"  轉回公司研究前核對 {p['confirm']}")
            print(f"  原件 {p['source']}｜反證 {p['disproof']}｜回覆版本 {p['token']}")
        for task in check_batch:
            print(f"漏件補查 {task['topic']} {task['lead_id']} {task['date']} {task['url']}")
            show_overlap(task["lead_id"])
            print(f"  {task['question']}｜回覆版本 {task['token']}")
            show_filing(task.get("filing_review"))
        if overdue:
            print(f"歷史回閱另有 {len(overdue)} 則待對原件，先處理當日收件")
            for row in review_batch:
                print(f"  {row['lead_id']}  {row['source']}  {row['follow']}")
                show_overlap(row["lead_id"])
                show_context(row["lead_id"])

    if supplements and is_default_store and any(batch):
        from contextlib import redirect_stdout
        from io import StringIO
        with redirect_stdout(StringIO()) as output:
            write_tasks()
        show_dispatch(output.getvalue().removesuffix("\n"))
    else:
        write_tasks()
    return 0


def _same_intake(selected, historical, day):
    """晨查和歷史原問仍各自留在原入口。重疊只表示識別相同，不能證明原件版本。"""
    from crons import focus

    try:
        _, morning, issues = focus.sources(day)
        if issues:
            raise ValueError
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        print("晨查同件對照未核，仍須讀完整晨查名單", file=sys.stderr)
        morning = {}
    return {k: (["晨查"] if k in morning else []) + (["歷史"] if k in historical else [])
            for k in selected if k in morning or k in historical}


def _queue_lead(lead: dict) -> dict:
    """重排理由可能含預篩原句。稽核帳不動，盲讀清單只保留重排識別。"""
    row = dict(lead)
    refs = lead.get("refs") or {}
    trigger = str(refs.get("trace_requeue_trigger") or "")
    if "requeued" in lead:
        # 預設只交識別。通知原因限本次確定是使用者要求，缺欄、矛盾或舊重排均不帶出。
        history = lead["requeued"]
        clean = []
        for item in history if isinstance(history, list) else ():
            if not isinstance(item, dict):
                continue
            record = {k: item[k] for k in ("at", "from_status", "trigger", "watch_id", "user_requested") if k in item}
            if (item is history[-1] and trigger in leads.USER_REQUEUE_TRIGGERS
                    and item.get("trigger") == trigger and not item.get("watch_id")
                    and item.get("user_requested", True) is True and item.get("at")
                    and item["at"] == refs.get("trace_requeued_at") and "reason" in item):
                record["reason"] = item["reason"]
            clean.append(record)
        row["requeued"] = clean
    # 舊的單一指標可留在帳上，清單只從同次交接取文件。
    if (trigger.startswith("related_triaged_lead:") and
            refs.get("trace_trigger_event_ref") == "lead:" + trigger.removeprefix("related_triaged_lead:")):
        return row  # 同步重排的觸發原件已在 trigger 指明，不是舊等待殘留的指標。
    if refs.get("trace_trigger_watch_ref") or refs.get("trace_trigger_event_ref"):
        row["refs"] = {k: v for k, v in refs.items() if k not in ("trace_trigger_event_ref", "trace_trigger_watch_ref")}
    return row


def _previous_conclusion(lead: dict, files: dict | None = None) -> str | None:
    """被排回的 lead 上一輪的結論（failure log #2）：前次 trace_status、停放理由、這次為什麼被叫醒。

    2026-10-04 drain 三條的前次結論被同名 ref 覆寫，原因之一是清單只印標題——看不到上一輪判了什麼，
    重研究的人只能從頭再判一次。沒被排回過的回 None。
    """
    refs = lead.get("refs") or {}
    if not refs.get("trace_requeued_at") and files is None:
        return None
    status = refs.get("trace_status") or "（沒有 trace_status）"
    reason = " ".join(str(refs.get("parked_reason") or "").split())
    trigger = str(refs.get("trace_requeue_trigger") or "—")
    woken = trigger
    if files is not None:
        if files.get("kind") == "poll_hit":
            woken = ("輪詢命中 " + files["url"] + "｜" + files["watch_id"] if files["matched"]
                     else "輪詢網址未核，回原等待 " + files["watch_id"])
        elif files.get("kind") == "date":
            woken = f"到日回查 {files['until']}｜{files['watch_id']}"
        elif not files["matched"]:
            woken = (f"{trigger}｜最先叫醒 {files['first']}，完整清單未核" if files.get("first")
                     else "同次原件未核，按原題識別回等待名冊核對")
        else:
            def mark(key):
                return key + ("（最先叫醒）" if key == files["first"] else "")
            groups = [f"{label} {len(keys)} 份 " + "、".join(map(mark, keys))
                      for label, keys in (("尚無逐件判讀", files["pending"]), ("已有判讀紀錄", files["recorded"]))
                      if keys]
            woken = trigger + "｜" + "｜".join(groups) + "｜紀錄只對當時版本，逐份核原題、原文版本與權限"
            if files.get("recheck_on"):
                woken += f"｜同題到日回查 {files['recheck_on']}，文件本身仍須逐份查核"
    elif trigger.startswith("event_watch:") and refs.get("trace_trigger_event_ref") == trigger.removeprefix("event_"):
        woken = refs["trace_trigger_event_ref"]
    # 只指向當下有值的欄位。原件可能受限或已換版，不複製內容，也不把舊網址當這次的喚醒。
    paths = [key for key in ("trace_attempts_ref", "trace_original_url", "primary_url")
             if isinstance(refs.get(key), str) and refs[key].strip()]
    lookup = (f"｜重搜前先在本機按同一 lead_id 核 --json 的 lead.refs（{'、'.join(paths)}），重驗版本與權限"
              if paths else "")
    return (f"上一輪：{status}｜{reason[:90]}{'…' if len(reason) > 90 else ''}{lookup}｜這次叫醒：{woken}"
            "（要改 trace_status 得加 --replace-trace-status）")


def _classification_from_args(args: argparse.Namespace, *, required: bool) -> dict | None:
    fields = {
        "content_type": getattr(args, "content_type", None),
        "decision_impact": getattr(args, "decision_impact", None),
        "payment_direction": getattr(args, "payment_direction", None),
        "reason": getattr(args, "classification_reason", None),
    }
    supplied = any(value is not None for value in fields.values())
    if not required:
        if supplied:
            raise ValueError("FILTER／no-go 不接受 classification 參數")
        return None
    if not fields["content_type"] or not fields["decision_impact"]:
        raise ValueError(
            "PASS 必須同時指定 --content-type 與 --decision-impact"
        )
    return {key: value for key, value in fields.items() if value is not None}


def _cmd_triage(args: argparse.Namespace) -> int:
    store = leads.load(args.leads)
    flags = {
        "contradiction": args.contradiction,
        "novelty": args.novelty,
        "independent_source": args.independent,
    }
    try:
        classification = _classification_from_args(args, required=args.go)
        leads.triage(
            store, args.lead_id,
            go=args.go, tier=args.tier, reason=args.reason,
            priority_flags=flags,
            classification=classification,
            classified_by=args.classified_by,
        )
    except (leads.LeadStateError, ValueError) as exc:
        print(f"triage 失敗：{exc}", file=sys.stderr)
        return 1
    leads.save(store, args.leads)
    print(f"✓ {args.lead_id} → {'triaged_go' if args.go else 'triaged_no_go'}")
    return 0


#: triage-apply 套進 `leads.triage` 的 priority flag 鍵（`user_requested` 只有使用者點名的 campaign 才有）。
_APPLY_FLAG_KEYS = ("contradiction", "novelty", "independent_source")


def _cmd_triage_apply(args: argparse.Namespace) -> int:
    """daily ⑦b：把 LLM 的 triage 提議**逐則驗證後**寫入（Phase 1 Step 1.3；C4、C6）。

    LLM 只提議、程式寫入（L15）。寫入路徑與 `triage` 子命令是**同一個** `leads.triage()`，分類驗證沿用
    `_classification_from_args` 的同一條規則，不另寫一份。**一則都不寫**的情形：沒有結果檔、壞 JSON、
    `run_id` 對不上（結果、批次、參數三者必須相同——只比日期的話同日重跑會配到舊檔；第 4 輪 N4-7）。
    逐則拒收（INV-3：不寫、附原因）：批次外、重複 lead_id（那個 id 全部拒收）、寫入當下 live store 已非
    pending、decision／tier／reason 不合法、PASS 缺分類或字彙不在 CLI 接受的範圍。
    """
    def fail(message: str) -> int:
        print(json.dumps({"status": "error", "error": message}, ensure_ascii=False))
        print(f"triage-apply 一則都不寫：{message}", file=sys.stderr)
        return 1

    try:
        result = json.loads(Path(args.file).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return fail(f"沒有結果檔：{args.file}")
    except (OSError, ValueError) as exc:
        return fail(f"結果檔讀不到或不是 JSON：{exc}")
    try:
        batch = json.loads(Path(args.batch).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return fail(f"批次檔讀不到或不是 JSON：{exc}")
    if not isinstance(result, dict) or not isinstance(batch, dict):
        return fail("結果檔或批次檔不是 JSON object")
    if not (result.get("run_id") == batch.get("run_id") == args.run_id):
        return fail(f"run_id 不符：結果 {result.get('run_id')!r}／批次 {batch.get('run_id')!r}"
                    f"／參數 {args.run_id!r}")
    batch_rows = batch.get("payload")
    items = result.get("items")
    if not isinstance(batch_rows, list) or not isinstance(items, list):
        return fail("批次的 payload 或結果的 items 不是 list")
    in_batch = {str(row.get("lead_id")) for row in batch_rows if isinstance(row, dict)}
    sent = {str(row.get("lead_id")): row for row in batch_rows if isinstance(row, dict)}
    from .intake_review import need_review, relay
    from collections import Counter, defaultdict
    unsent = result.get("unsent", [])
    calls = result.get("triage_calls", [])
    if (not isinstance(unsent, list) or any(not isinstance(r, dict) or not r.get("lead_id") for r in unsent)
            or not isinstance(calls, list) or any(not isinstance(c, dict) or not isinstance(c.get("items"), list)
                                                  for c in calls)):
        return fail("初篩分批或未送清單格式錯誤")
    withheld = {str(r["lead_id"]) for r in unsent}
    times_sent = Counter(str(r.get("lead_id")) for r in batch_rows if isinstance(r, dict))
    owners = defaultdict(list)
    for call in calls:
        for k in call["items"]:
            owners[str(k)].append((call.get("batch"), call.get("decided_by")))
    occurrences: dict[str, int] = {}
    for item in items:
        if isinstance(item, dict):
            key = str(item.get("lead_id") or "")
            occurrences[key] = occurrences.get(key, 0) + 1

    store = leads.load(args.leads)
    rejected: list[dict[str, str]] = []
    answered: set[str] = set()
    passed = filtered = recalled = 0
    roster = None
    for item in items:
        if not isinstance(item, dict):
            rejected.append({"lead_id": "?", "reason": "不是 object"})
            continue
        lead_id = str(item.get("lead_id") or "")
        answered.add(lead_id)
        if occurrences.get(lead_id, 0) > 1:
            rejected.append({"lead_id": lead_id, "reason": "duplicate"})
            continue
        if lead_id not in in_batch:
            rejected.append({"lead_id": lead_id, "reason": "not_in_batch"})
            continue
        live = store["leads"].get(lead_id)
        recall = "recall_input" in sent[lead_id]
        if (lead_id in withheld or times_sent[lead_id] != 1 or
                ((recall or sent[lead_id].get("review_version") == 2) and
                 (not item.get("decided_by") or type(item.get("triage_batch")) is not int
                  or owners[lead_id] != [(item["triage_batch"], item["decided_by"])]))):
            rejected.append({"lead_id": lead_id, "reason": "未送或回覆批次不符"})
            continue
        if live is None or (not recall and live.get("status") != "pending"):
            status = None if live is None else live.get("status")
            rejected.append({"lead_id": lead_id, "reason": f"not_pending（寫入當下是 {status}）"})
            continue
        decision = item.get("decision")
        if decision not in ("go", "no_go"):
            rejected.append({"lead_id": lead_id, "reason": f"decision 不合法：{decision!r}"})
            continue
        go = decision == "go"
        # 舊批次沒有 filter_kind。新批次不允許 null 迴避重複與未讀附件的檢查。
        kind = item.get("filter_kind")
        if ("filter_kind" in item or sent[lead_id].get("review_version")) and (
                (go and kind is not None) or (not go and kind not in ("irrelevant", "opinion", "duplicate", "unreadable"))):
            rejected.append({"lead_id": lead_id, "reason": "filter_kind 與初篩結果不符，待補分"})
            continue
        tier = item.get("tier")
        if isinstance(tier, bool) or not isinstance(tier, int):
            rejected.append({"lead_id": lead_id, "reason": f"tier 必須是整數：{tier!r}"})
            continue
        vocab_args = argparse.Namespace(
            content_type=item.get("content_type"), decision_impact=item.get("decision_impact"),
            payment_direction=item.get("payment_direction"), classification_reason=None)
        flags = item.get("priority_flags") if isinstance(item.get("priority_flags"), dict) else {}
        try:
            if go:
                _check_cli_vocabulary(vocab_args)
            # no_go 帶分類同樣拒收——與 CLI `triage --no-go` 同一條規則（「FILTER 不接受 classification」）
            classification = _classification_from_args(vocab_args, required=go)
            if sent[lead_id].get("review_version") == 2 and "layer_question" not in item:
                raise ValueError("新批次未回供應層判斷")
            question = item.get("layer_question")
            if question is not None and (not isinstance(question, str) or not question.strip() or not go):
                raise ValueError("有供應層待驗問題須 PASS，不能濾除")
            if recall:
                from . import history_review as hr
                if roster is None:
                    roster = hr.manifest()
                hr.record(store, roster, sent[lead_id], item, args.run_id)
                recalled += 1
                continue
            if not go:
                review = need_review(live, sent[lead_id], item, store)
                if review:
                    rejected.append({"lead_id": lead_id, "reason": f"留待同輪研究補分：{review}"})
                    continue
            leads.triage(
                store, lead_id, go=go, tier=tier, reason=str(item.get("reason") or ""),
                priority_flags={key: bool(flags.get(key)) for key in _APPLY_FLAG_KEYS},
                classification=classification,
                decided_by=str(item.get("decided_by") or "") or None,
                covered_by=sent[lead_id].get("covered_by") if not go and relay(item) else None,
            )
            if question:
                live["triage"]["layer_question"] = question
            if not go and kind:
                live["triage"]["filter_kind"] = "duplicate" if relay(item) else kind
        except (leads.LeadStateError, OSError, ValueError) as exc:
            rejected.append({"lead_id": lead_id, "reason": str(exc)})
            continue
        if go:
            passed += 1
        else:
            filtered += 1
    not_answered = sorted(in_batch - answered)
    leads.save(store, args.leads)
    summary = {"processed": passed + filtered, "pass": passed, "filter": filtered,
               "rejected": len(rejected), "not_answered": len(not_answered)}
    if recalled:
        summary["recalled"] = recalled
    print(json.dumps({"status": "ok", "summary": summary, "rejected": rejected,
                      "not_answered": not_answered}, ensure_ascii=False))
    print(f"處理 {summary['processed']}｜PASS {passed}｜FILTER {filtered}｜拒收 {len(rejected)}"
          f"｜未進本批 {len(not_answered)}", file=sys.stderr)
    return 0


def _cli_vocabulary() -> dict[str, list[str]]:
    """CLI `triage` 接受的分類字彙——`triage-apply` 與 `crons/triage_schema.json` 都對齊這一份（L16）。

    ⚠ 2026-09-26（plan A4／R-2）：字彙裡標 `legacy` 的值（`ranking`）不提供——新分類不得再回答
    「誰是第一會變」這個已退役的問題；`triage-apply` 對它拒收並計入拒收數（`_check_cli_vocabulary`）。
    """
    vocab = priority.vocabulary()

    def offered(axis: str) -> list[str]:
        return [v for v in vocab[axis]["_order"]
                if v != "unknown" and not (vocab[axis].get(v) or {}).get("legacy")]

    return {
        "content_type": offered("content_type"),
        "decision_impact": offered("decision_impact"),
        "payment_direction": list(vocab["payment_direction"]["_order"]),
    }


def _check_cli_vocabulary(args: argparse.Namespace) -> None:
    """argparse 的 choices 在 `triage-apply` 走不到，所以同一組字彙在這裡再擋一次（含 `unknown` 不得寫入）。"""
    allowed = _cli_vocabulary()
    for key, values in allowed.items():
        value = getattr(args, key, None)
        if value is not None and value not in values:
            raise ValueError(f"{key}={value!r} 不在 CLI 接受的字彙內")


def _campaign_ids(lead: dict) -> frozenset[str]:
    raw = (lead.get("refs") or {}).get("campaign_ids") or []
    return frozenset(str(item) for item in raw if str(item).strip())


def _cmd_triage_campaign(args: argparse.Namespace) -> int:
    """單次 atomic save 套用具名 campaign 決策；不改 evidence tier。"""
    store = leads.load(args.leads)
    campaign_rows = {
        lead_id: lead
        for lead_id, lead in store["leads"].items()
        if args.campaign_id in _campaign_ids(lead)
    }
    requested = list(dict.fromkeys(args.go_id or []))
    invalid = [
        lead_id
        for lead_id in requested
        if lead_id not in campaign_rows
        or campaign_rows[lead_id]["status"] != "pending"
    ]
    if invalid:
        print(
            "campaign triage 失敗：go IDs 不屬於 pending campaign："
            + ",".join(invalid),
            file=sys.stderr,
        )
        return 1
    flags = {
        "contradiction": args.contradiction,
        "novelty": args.novelty,
        "independent_source": args.independent,
        "user_requested": True,
    }
    try:
        classification = _classification_from_args(
            args,
            required=bool(requested),
        )
    except ValueError as exc:
        print(f"campaign triage 失敗：{exc}", file=sys.stderr)
        return 1
    for lead_id in requested:
        leads.triage(
            store,
            lead_id,
            go=True,
            tier=args.tier,
            reason=args.reason,
            priority_flags=flags,
            classification=classification,
        )
    filtered = 0
    if args.filter_rest:
        for lead_id, lead in campaign_rows.items():
            if lead["status"] != "pending":
                continue
            leads.triage(
                store,
                lead_id,
                go=False,
                tier=4,
                reason=args.filter_reason,
            )
            filtered += 1
    leads.save(store, args.leads)
    print(
        json.dumps(
            {
                "campaign_id": args.campaign_id,
                "passed": len(requested),
                "filtered": filtered,
            },
            ensure_ascii=False,
            sort_keys=True,
        )
    )
    return 0


def _parse_ref_pairs(pairs: list[str], *, command: str) -> dict[str, object] | None:
    """把 CLI 的 ``--ref key=value`` 依 registry 登記的型別轉成值；失敗回 None。

    ``advance`` 與 ``annotate`` 共用同一個 ``--ref`` 介面與同一份 registry，先前卻只有
    ``annotate`` 認得 ``string_list``——於是 ``advance --ref onboard_candidate_names=...``
    一律失敗，呼叫端只能改跑第二支命令或乾脆不寫那個欄位（L17：機制的對稱面沒做）。
    """

    from engine_b.lead_refs import get_lead_ref_registry

    specs = get_lead_ref_registry().keys
    refs: dict[str, object] = {}
    for pair in pairs:
        key, separator, value = pair.partition("=")
        if not separator or not key.strip():
            print(f"{command} 失敗：ref 必須是非空 key=value：{pair}", file=sys.stderr)
            return None
        key = key.strip()
        spec = specs.get(key)
        # string_list：JSON 陣列優先（值本身含分號時仍可精確表達），否則以分號切。
        if spec is not None and spec.value_type == "string_list":
            parsed = None
            if value.lstrip().startswith("["):
                try:
                    candidate = json.loads(value)
                except json.JSONDecodeError:
                    candidate = None
                if isinstance(candidate, list):
                    parsed = [str(item) for item in candidate]
            if parsed is None:
                parsed = [part.strip() for part in value.split(";") if part.strip()]
            refs[key] = parsed
            continue
        refs[key] = value
    return refs


def _cmd_advance(args: argparse.Namespace) -> int:
    store = leads.load(args.leads)
    ref = _parse_ref_pairs(args.ref or [], command="advance")
    if ref is None:
        return 1
    try:
        leads.advance(store, args.lead_id, args.to_status, ref=ref or None,
                      replace_trace_status=bool(getattr(args, "replace_trace_status", False)))
    except (leads.LeadStateError, ValueError) as exc:
        print(f"advance 失敗：{exc}", file=sys.stderr)
        return 1
    leads.save(store, args.leads)
    print(f"✓ {args.lead_id} → {args.to_status}")
    return 0


def _cmd_annotate(args: argparse.Namespace) -> int:
    """只補 refs，不藉 metadata 更新繞過封閉狀態機。"""
    store = leads.load(args.leads)
    refs = _parse_ref_pairs(args.ref, command="annotate")
    if refs is None:
        return 1
    try:
        lead = leads.annotate_refs(store, args.lead_id, refs=refs)
    except (leads.LeadStateError, ValueError) as exc:
        print(f"annotate 失敗：{exc}", file=sys.stderr)
        return 1
    leads.save(store, args.leads)
    print(f"✓ {args.lead_id} metadata updated（status={lead['status']}）")
    return 0


def _cmd_counts(args: argparse.Namespace) -> int:
    store = leads.load(args.leads)
    counts = leads.status_counts(store)
    print(json.dumps(counts, ensure_ascii=False))
    return 0


def _cmd_classification_health(args: argparse.Namespace) -> int:
    """active pq1 classification 必須完整；缺漏要顯形且不得進 drain。"""

    store = leads.load(args.leads)
    gaps = leads.classification_gaps(store)
    requeued = [g for g in gaps if g.get("requeued")]
    # 休眠缺口（2026-10-23）：停放、叫得回來、沒分類——排回那一刻才紅，等於一則一則慢慢漏。現在當場紅，
    # consumer 同一支（backfill 已收 parked）；drain 與待做帳本照舊只讀 active 的 `classification_gaps`。
    dormant = leads.dormant_classification_gaps(store)
    print(json.dumps({
        "status": "ok" if not gaps and not dormant else "error",
        "active_unclassified_count": len(gaps),
        # 排回的舊 lead 缺分類單獨計數（Phase 1 待決 #14；INV-4：每一筆都帶 consumer）——不排除在審查外。
        "requeued_unclassified_count": len(requeued),
        "requeued_restorable_from_history": sum(1 for g in requeued if g.get("restorable_from_history")),
        "dormant_unclassified_count": len(dormant),
        "dormant_consumer": ("互動 session：依 skills/signal-triage 判準產 JSON → python scripts/backfill_lead_classification.py "
                             "--from-json <file> --apply（parked 也收；只補分類、不重判 go／no_go）") if dormant else None,
        "items": gaps,
        "dormant_items": dormant,
    }, ensure_ascii=False, indent=2))
    return 0 if not gaps and not dormant else 2


def _cmd_harvest_health(args: argparse.Namespace) -> int:
    """列出最新一次仍未恢復的來源失敗，避免 blocked 被當成零新資料。"""

    store = leads.load(args.leads)
    unresolved = leads.unresolved_harvest_failures(store)
    print(json.dumps(unresolved, ensure_ascii=False, indent=2))
    return 0


def _cmd_onboard_candidates(args: argparse.Namespace) -> int:
    """列出反覆出現在已 triage lead 裡、但 registry 沒有的標的。

    2026-10-08（ROADMAP「名冊候選分層與批次登記」A）多四個動作，全是互動用：
    `--show-resolved` 連「人打字串其實已登記」一起列；`--tier [代號…]` 系統口徑判邊緣（連 yfinance；不給代號＝全部候選）；
    `--mark-supply 代號… --note` 研究 session 讀過 lead 後標「它在供給側」；`--draft 代號… --out` 起草名冊條目
    （之後人補名字別名，再 `python -m engine_b.todo add-registry-batch --spec <檔>` 鑄號）。
    """
    from engine_b import registry_batch as rb

    store = leads.load(args.leads)
    rows = leads.onboard_candidates(store, include_resolved=bool(args.show_resolved))
    if args.mark_supply:
        data = rb.load_tiers()
        try:
            marked = rb.mark_supply(data, args.mark_supply, note=args.note or "", supply_side=not args.not_supply)
        except rb.RegistryBatchError as exc:
            print(f"✗ {exc}", file=sys.stderr)
            return 2
        rb.save_tiers(data)
        print(f"✓ 標記 {'非' if args.not_supply else ''}供給側：{'、'.join(marked)}")
        return 0
    if args.tier is not None:
        import time

        wanted = args.tier or [r["suggested_tickers"][0] for r in rows if r.get("suggested_tickers")]

        def _fetch(ticker: str):
            import yfinance as yf

            time.sleep(0.35)   # 批次抓 yfinance 會被靜默限流（memory：限流是缺值不是例外）
            return yf.Ticker(ticker).info or {}

        data = rb.tier(wanted, fetch_info=_fetch)
        rb.save_tiers(data)
        for ticker in wanted:
            row = data["rows"].get(ticker.upper()) or {}
            print(f"  {ticker:<11} {row.get('edge_state')!s:<13} {str(row.get('name'))[:40]:<40} "
                  f"cap={row.get('market_cap_usd')} an={row.get('analyst_count')} missing={row.get('missing') or ''}")
        print(f"✓ 分層 {len(wanted)} 檔 → {rb.TIERS_PATH}")
        return 0
    if args.draft:
        data = rb.load_tiers()
        by_suggestion = {t: r for r in rows for t in r.get("suggested_tickers") or ()}
        entries, problems = [], []
        for raw in args.draft:
            ticker = raw.strip().upper()
            tier_row = (data.get("rows") or {}).get(ticker)
            if tier_row is None:
                problems.append(f"{ticker} 還沒分層（先 --tier {ticker}）")
                continue
            cand = by_suggestion.get(ticker) or {}
            try:
                entries.append(rb.draft_entry(
                    ticker, tier_row, cashtag=cand.get("ticker") if cand.get("detected_by") == "cashtag" else None,
                    why=args.why or "", lead_ids=cand.get("lead_ids") or ()))
            except rb.RegistryBatchError as exc:
                problems.append(str(exc))
        spec = {"reason": args.why or "", "entries": entries}
        Path(args.out).write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")
        checked = rb.validate_batch(entries) if entries else []
        print(f"✓ 起草 {len(entries)} 筆 → {args.out}（名字別名留空等人補；reason 要寫）")
        for line in problems + checked:
            print(f"  ⚠ {line}")
        return 0
    if args.min_leads > 1:
        rows = [row for row in rows if row["lead_count"] >= args.min_leads]
    print(json.dumps(rows, ensure_ascii=False, indent=2))
    return 0


def _cmd_registry_rescan(args: argparse.Namespace) -> int:
    """名冊變動之後同一個動作重算：lead 身分（`backfill_entities --rescan`）＋停放等待（`trace-watch-sync`）。

    `complete-registry-batch` 寫完名冊會自己跑；名冊從別的路徑改（入圖包隨包 staged、手改）之後跑這一個——
    心跳的「名冊變動後未重算的 lead」不是 0 就該跑。零 token、只動 pq1 狀態。
    """
    from engine_b import event_watch as ew
    from engine_b import registry_batch as rb

    store = leads.load(args.leads)
    watch_data = ew.load_watches()
    before = rb.stale_lead_entities(store)
    result = rb.after_registry_change(store, watch_data)
    leads.save(store, args.leads)
    ew.save_watches(watch_data)
    print(json.dumps({"stale_before": before, **result}, ensure_ascii=False, indent=2))
    return 0


def _cmd_decompose_propose(args: argparse.Namespace) -> int:
    """研究閉環 P∥：把一個 decompose 選題鑄成 `manual` 型 pq2 編號（核准仍逐題）。

    廣度判準機械（需求錨不在 sector_anchors 各組、且不在圖的走圖快照裡）；drop 過沒新 lead 不重生；
    同時 open ≤ 2。提名（系統名／為什麼是新錨）是語意工作，由呼叫端（research-drain／題材掃描／使用者）給。
    """
    from engine_b import decompose_proposals as dp
    from engine_b import todo

    graph_nodes = None
    try:
        from webapp.store import StateArtifactStore

        payload, _fresh = StateArtifactStore().read("graph_walk")
        graph_nodes = dp.graph_nodes_from_walk(payload)
    except Exception:  # noqa: BLE001 — 讀不到就只驗產業組，判準會在 hint 註明
        graph_nodes = None
    pool = todo.load(args.pool) if args.pool else todo.load(todo.DEFAULT_POOL_PATH)
    try:
        item = dp.propose(
            pool, system=args.system, anchor=args.anchor, why_new_anchor=args.why,
            lead_ids=[x for x in (args.lead or []) if x], layers_estimate=args.layers, graph_nodes=graph_nodes,
        )
    except dp.DecomposeProposalError as exc:
        print(f"✗ 不鑄號：{exc}", file=sys.stderr)
        return 2
    if args.dry_run:
        print(json.dumps({"dry_run": True, "would_mint": item["ref_id"], "title": item["title"], "hint": item["hint"]},
                         ensure_ascii=False, indent=2))
        return 0
    todo.save(pool, args.pool or todo.DEFAULT_POOL_PATH)
    print(f"✓ 已鑄 [{item['n']}] {item['title']}")
    print(f"   {item['hint']}")
    return 0


def _cmd_trace_backlog(args: argparse.Namespace) -> int:
    """列出不會被一般 drain 撿回的 parked source-trace backlog。"""

    from engine_b.entities import lead_entities

    store = leads.load(args.leads)
    rows = leads.trace_backlog(store)
    if args.manual_only:
        rows = [row for row in rows if row["requires_user"]]
    if getattr(args, "needs_attention", False):
        # 這三種被動層都救不了：等下去不會有事發生，需要人決定或主動去查。
        rows = [
            row for row in rows
            if row["wake_state"] in {"stalled", "expired", "unwatched"}
        ]
    # 帶上具名標的，讓「新 lead 是否與某個 parked 有關」可以確定性比對，
    # 而不是每次都靠讀 next_trigger 自由文字用語意判斷。
    for row in rows:
        lead = (store.get("leads") or {}).get(row["lead_id"]) or {}
        row["entities"] = sorted(lead_entities(lead))
    print(json.dumps(rows, ensure_ascii=False, indent=2))
    return 0


def _parked_context(store, entries, subjects):
    from .history_review import deferred_matches
    try:
        return deferred_matches(store, entries, subjects)
    except (OSError, KeyError, ValueError, TypeError) as exc:
        print(f"暫緩舊案關聯未核 {exc}", file=sys.stderr)
        return {}


def _cmd_related(args: argparse.Namespace) -> int:
    """列出與指定 lead 相關的 lead：第一層具名標的、第二層註冊主題。"""

    from engine_b.entities import lead_entities, related_leads
    from engine_b.themes import lead_themes, related_by_theme

    store = leads.load(args.leads)
    statuses = tuple(args.status)
    try:
        by_entity = related_leads(store, args.lead_id, statuses=statuses)
        by_theme = related_by_theme(store, args.lead_id, statuses=statuses)
    except KeyError as exc:
        print(f"✗ {exc}", file=sys.stderr)
        return 1
    target = store["leads"][args.lead_id]
    entity_ids = {m["lead_id"] for m in by_entity}
    historical = {}
    if "parked" in statuses and Path(args.leads).resolve() == leads.DEFAULT_LEADS_PATH.resolve():
        from .history_review import manifest
        try:
            context = _parked_context(store, manifest(), [args.lead_id])
            if args.lead_id in context:
                historical["deferred_parked"] = context[args.lead_id]
        except (OSError, KeyError, ValueError) as exc:
            print(f"歷史回閱名冊未核 {exc}", file=sys.stderr)
    print(json.dumps(
        {
            **historical,
            "lead_id": args.lead_id,
            "entities": sorted(lead_entities(target)),
            "themes": sorted(lead_themes(target)),
            "statuses_searched": list(statuses),
            # 第一層：共用具名標的（精準，召回有限）
            "by_entity": by_entity,
            # 第二層：只共用主題、沒有共用標的——這些是第一層抓不到的
            "by_theme_only": [
                m for m in by_theme if m["lead_id"] not in entity_ids
            ],
        },
        ensure_ascii=False,
        indent=2,
    ))
    return 0


def _cmd_find(args: argparse.Namespace) -> int:
    """線索帳關鍵字查詢（唯讀）：每個字都要在那一則裡出現才算——不分大小寫，比的是整則（標題、網址、分類與停放理由、refs、具名標的）。
    回答「這件事我們有沒有」：找帳號的貼文對庫（research-drain「找帳號的貼文」段）、追源前先查自家庫（L11④）。
    **0 則只說明這幾個字沒出現，不等於庫裡沒有這件事**（L11⑤）——換公司的別種寫法、產品名、型號再查。新的在前，不是相關度。"""

    store = leads.load(args.leads)
    terms = [t.casefold() for t in args.terms if t.strip()]
    if not terms:
        print("✗ 至少給一個字", file=sys.stderr)
        return 2
    everything = store.get("leads") or {}
    hits = []
    for lead_id, lead in everything.items():
        blob = json.dumps(lead, ensure_ascii=False).casefold()
        if all(term in blob for term in terms):
            hits.append((str(lead.get("published_at") or lead.get("first_seen") or ""), str(lead_id), lead))
    hits.sort(key=lambda hit: (hit[0], hit[1]), reverse=True)
    for stamp, lead_id, lead in hits[: args.limit]:
        print(f"· {lead_id}｜{lead.get('status')}｜{lead.get('source')}｜{stamp[:10]}｜{str(lead.get('title') or '')[:90]}")
    more = f"（只列最新 {args.limit} 則）" if len(hits) > args.limit else ""
    tail = "" if hits else "｜0 則＝這幾個字沒出現，不等於庫裡沒有這件事：換別種寫法再查"
    print(f"命中 {len(hits)} 則{more}｜查的字：{'＋'.join(args.terms)}｜線索帳共 {len(everything)} 則{tail}")
    return 0


def _cmd_backfill_entities(args: argparse.Namespace) -> int:
    """替既有 lead 補上具名標的與主題標記（一次性；register 之後會自動帶）。"""

    from engine_b.entities import backfill_entities
    from engine_b.themes import backfill_themes

    store = leads.load(args.leads)
    entities = backfill_entities(store, rescan=args.rescan)
    themes = backfill_themes(store)
    provenance: dict[str, int] = {}
    if args.provenance:
        feeds = json.loads(HARVEST_CONFIG.read_text(encoding="utf-8")).get("feeds") or []
        provenance = leads.backfill_provenance(store, feeds=feeds)
    if not args.dry_run and (entities or themes or provenance):
        leads.save(store, args.leads)
    verb = "將更新" if args.dry_run else "已更新"
    print(f"{verb} entities {entities} 筆、themes {themes} 筆")
    if args.provenance:
        detail = "、".join(f"{k} {v}" for k, v in sorted(provenance.items())) or "無"
        print(f"{verb}來源宣告（source_class／company_id／form_type）：{detail}")
    return 0


#: harvest 的來源設定（feed 宣告的唯一來源；回填與 harvest 讀同一份）。
HARVEST_CONFIG = Path(__file__).resolve().parent.parent / "crons" / "harvest_config.json"


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="pending leads 狀態機命令列入口")
    ap.add_argument("--leads", default=str(leads.DEFAULT_LEADS_PATH),
                    help="pending_leads.json 路徑（預設本機 authority）")
    sub = ap.add_subparsers(dest="command", required=True)

    p_reg = sub.add_parser("register", help="把題材掃描／手動發現註冊成 pending lead")
    p_reg.add_argument("--source", required=True)
    p_reg.add_argument("--url", required=True)
    p_reg.add_argument("--title", default="")
    p_reg.add_argument("--published-at")
    p_reg.set_defaults(func=_cmd_register)

    p_list = sub.add_parser("list", help="列出 leads")
    p_list.add_argument("--status", help="只列某狀態（pending／triaged_go…）")
    p_list.add_argument("--triage-batch", dest="triage_batch", action="store_true",
                        help="套用分類層每日硬上限（config/daily_routine.json 的 triage.daily_limit）"
                             "並印出還有幾則沒進本批；cap 由本命令執行，不靠 prompt 自律。"
                             "截上限前先替沒有原文的 lead 抓全文；看不到任何內文的不送分類（failure log #105）")
    p_list.add_argument("--no-fetch", dest="no_fetch", action="store_true",
                        help="搭配 --triage-batch：不連網抓全文（要抓的記「超過本輪抓取上限」、不送分類）")
    p_list.add_argument("--by-priority", dest="by_priority", action="store_true",
                        help="依 priority 排序並顯示分數")
    p_list.add_argument("--tracked", help="逗號分隔的已追蹤 ticker（thesis 影響度）")
    p_list.add_argument("--json", action="store_true")
    p_list.set_defaults(func=_cmd_list)

    p_consume = sub.add_parser(
        "consume-fired",
        help="佇列段 1：把已 fired 的追源 watch 排回 pq1（機械、零 token；drain 之前先跑）",
    )
    p_consume.add_argument("--dry-run", action="store_true", help="只印處置，不寫檔")
    p_consume.set_defaults(func=_cmd_consume_fired)

    p_sync = sub.add_parser(
        "trace-watch-sync",
        help="每則停放的等待對齊現行規則：標的＝觸發條件點名的公司＋發文公司、只等一手；名冊變動後也跑（零 token）",
    )
    p_sync.add_argument("--dry-run", action="store_true", help="只印收據，不寫檔")
    p_sync.add_argument("--json", action="store_true")
    p_sync.set_defaults(func=_cmd_trace_watch_sync)

    p_reconcile = sub.add_parser(
        "reconcile-action-leads",
        help="線索的站跟著它綁的入圖包走：停放卻有包的改回已備包／已入圖（Lifecycle 稽核報紅時跑；零 token）",
    )
    p_reconcile.add_argument("--dry-run", action="store_true", help="只印收據，不寫檔")
    p_reconcile.add_argument("--json", action="store_true")
    p_reconcile.set_defaults(func=_cmd_reconcile_action_leads)

    # 補查只接受明確參數，避免縮寫發出一批題目卻無法從執行收據辨認。
    p_drain = sub.add_parser("drain", allow_abbrev=False, help="列出 pq1 接下來該處理的 leads（依 priority）")
    p_drain.add_argument("--limit", type=int, default=None,
                         help="本輪上限；省略時讀 config/daily_routine.json")
    p_drain.add_argument("--tracked", default=None,
                         help="逗號分隔的已追蹤 ticker；省略時由 lifecycle/cohort 自動導出")
    p_drain.add_argument("--routine-config", default=str(routine_config.DEFAULT_CONFIG))
    p_drain.add_argument("--json", action="store_true")
    mode = p_drain.add_mutually_exclusive_group()
    mode.add_argument("--supplements", action="store_true", help="新件清完、做深前重新盤點一次早期、轉述、跨題及歷史回閱")
    mode.add_argument("--background-preview", action="store_true",
                      help="只試算佇列可分配量，不取題、不檢查寫鎖、不連線；搭配 --limit 12")
    p_drain.set_defaults(func=_cmd_drain)

    cli_vocab = _cli_vocabulary()
    content_choices = cli_vocab["content_type"]
    impact_choices = cli_vocab["decision_impact"]
    payment_choices = cli_vocab["payment_direction"]

    p_tri = sub.add_parser("triage", help="對 pending lead 下 go／no-go")
    p_tri.add_argument("lead_id")
    grp = p_tri.add_mutually_exclusive_group(required=True)
    grp.add_argument("--go", dest="go", action="store_true")
    grp.add_argument("--no-go", dest="go", action="store_false")
    p_tri.add_argument("--tier", type=int, required=True, help="1–4（來源分級，非 evidence tier）")
    p_tri.add_argument("--reason", required=True)
    p_tri.add_argument("--content-type", choices=content_choices)
    p_tri.add_argument("--decision-impact", choices=impact_choices)
    p_tri.add_argument("--payment-direction", choices=payment_choices)
    p_tri.add_argument(
        "--classification-reason",
        help="結構化分類理由；省略時沿用 --reason",
    )
    p_tri.add_argument("--contradiction", action="store_true", help="矛盾/反證價值（priority）")
    p_tri.add_argument("--novelty", action="store_true", help="新穎性（priority）")
    p_tri.add_argument("--independent", action="store_true", help="新 origin_entity/獨立來源（priority）")
    p_tri.add_argument(
        "--classified-by", choices=sorted(leads.CLASSIFIED_BY), default=None,
        help="PASS 分類是誰下的（預設 triage_semantic_v1）；研究 session 從走圖起研究時用 interactive:graph_walk，"
             "照使用者點名或 plan 指定的題目起研究時用 interactive:directed，研究的一輪替 daily 補分「未 triage」時用 "
             "interactive:backfill（不得借 directed）——心跳的分類層計數與佇列段會把它們分開計",
    )
    p_tri.set_defaults(func=_cmd_triage)

    p_apply = sub.add_parser(
        "triage-apply",
        help="daily ⑦b：逐則驗證 LLM 的 triage 提議後寫入（同一個 leads.triage；LLM 只提議）",
    )
    p_apply.add_argument("--file", required=True, help="⑦a 的結果檔（triage_<日期>.json）")
    p_apply.add_argument("--batch", required=True, help="⑥ 的批次檔（triage_batch_<日期>.json）")
    p_apply.add_argument("--run-id", dest="run_id", required=True,
                         help="這一輪 daily 的 run_id；結果、批次、參數三者必須相同")
    p_apply.set_defaults(func=_cmd_triage_apply)

    p_campaign = sub.add_parser(
        "triage-campaign",
        help="原子套用具名探索 campaign 的 PASS／FILTER 決策",
    )
    p_campaign.add_argument("--campaign-id", required=True)
    p_campaign.add_argument("--go-id", action="append", default=[])
    p_campaign.add_argument("--tier", type=int, default=4)
    p_campaign.add_argument("--reason", default="具體可追查 claim，進 scoped pq1")
    p_campaign.add_argument("--content-type", choices=content_choices)
    p_campaign.add_argument("--decision-impact", choices=impact_choices)
    p_campaign.add_argument("--payment-direction", choices=payment_choices)
    p_campaign.add_argument("--classification-reason")
    p_campaign.add_argument("--contradiction", action="store_true")
    p_campaign.add_argument("--novelty", action="store_true")
    p_campaign.add_argument("--independent", action="store_true")
    p_campaign.add_argument("--filter-rest", action="store_true")
    p_campaign.add_argument(
        "--filter-reason",
        default=(
            "campaign 全量盤點後屬重複敘事、短回覆、績效／市場情緒，"
            "或缺乏可追查的增量 claim"
        ),
    )
    p_campaign.set_defaults(func=_cmd_triage_campaign)

    p_adv = sub.add_parser("advance", help="一般狀態轉移")
    p_adv.add_argument("lead_id")
    p_adv.add_argument("to_status")
    p_adv.add_argument("--ref", action="append", help="key=value，記錄關聯（如 research_action_id=ra_x）")
    p_adv.add_argument("--replace-trace-status", action="store_true",
                       help="被排回過的 lead 停放時要把前次 trace_status 換成不同的值（舊值留在 trace_history）")
    p_adv.set_defaults(func=_cmd_advance)

    p_ann = sub.add_parser("annotate", help="補充 metadata，不變更 lead status")
    p_ann.add_argument("lead_id")
    p_ann.add_argument("--ref", action="append", required=True,
                       help="key=value，可重複指定")
    p_ann.set_defaults(func=_cmd_annotate)

    p_cnt = sub.add_parser("counts", help="各狀態計數（JSON）")
    p_cnt.set_defaults(func=_cmd_counts)

    p_class_health = sub.add_parser(
        "classification-health",
        help="pq1 classification 完整性：active 缺漏＋停放中叫得回來的缺漏（任一有就回 exit 2）",
    )
    p_class_health.set_defaults(func=_cmd_classification_health)

    p_health = sub.add_parser(
        "harvest-health",
        help="列出最新仍未恢復的 harvest 失敗（JSON）",
    )
    p_health.set_defaults(func=_cmd_harvest_health)

    p_trace = sub.add_parser(
        "trace-backlog",
        help="列出 parked 的追源未果 backlog 與下一個 trigger（JSON）",
    )
    p_trace.add_argument(
        "--manual-only", action="store_true",
        help="只列需要使用者 access／付費／優先權決策的項目",
    )
    p_trace.add_argument(
        "--needs-attention", action="store_true",
        help="只列被動層救不了的：stalled（標的已消化完）／expired（等待到期）／unwatched（無人在等）",
    )
    p_trace.set_defaults(func=_cmd_trace_backlog)

    p_decomp = sub.add_parser(
        "decompose-propose",
        help="研究閉環 P∥：把一個 decompose 選題鑄成 manual 型 pq2（新需求錨才鑄；drop 過不重生；open ≤2）",
    )
    p_decomp.add_argument("--system", required=True, help="一台實體（例：Starlink V2 Mini 衛星），不是類別")
    p_decomp.add_argument("--anchor", required=True, help="需求錨節點 id（例：tech:leo_satellite_bus）")
    p_decomp.add_argument("--why", required=True, help="為什麼是新錨（選題理由，留在輸出裡）")
    p_decomp.add_argument("--lead", action="append", default=[], help="點名這個系統的 lead_id（可重複）")
    p_decomp.add_argument("--layers", type=int, default=None, help="預估會拆出幾層")
    p_decomp.add_argument("--pool", default=None, help="待辦池路徑（預設 library/leads/todo_pool.json）")
    p_decomp.add_argument("--dry-run", action="store_true")
    p_decomp.set_defaults(func=_cmd_decompose_propose)

    p_onboard = sub.add_parser(
        "onboard-candidates",
        help="列出已 triage lead 中逐字點名、但 registry 沒有的標的（JSON）",
    )
    p_onboard.add_argument(
        "--min-leads", type=int, default=1,
        help="至少被幾筆不同 lead 點名才列出（預設 1）",
    )
    p_onboard.add_argument("--show-resolved", action="store_true",
                           help="連「人打字串其實已登記（寫法對不上）」一起列，附 resolved_to")
    p_onboard.add_argument("--tier", nargs="*", default=None, metavar="TICKER",
                           help="系統口徑判邊緣、存進分層表（連 yfinance；不給代號＝全部候選的建議代號）")
    p_onboard.add_argument("--mark-supply", nargs="+", default=None, metavar="TICKER",
                           help="研究 session 讀過 lead 後標「它在供給側」（要 --note；配 --not-supply 標不是）")
    p_onboard.add_argument("--not-supply", action="store_true", help="與 --mark-supply 一起用：標成不在供給側")
    p_onboard.add_argument("--note", default="", help="--mark-supply 的理由（哪則 lead、它供什麼給誰）")
    p_onboard.add_argument("--draft", nargs="+", default=None, metavar="TICKER",
                           help="起草名冊條目（要先 --tier）；寫到 --out，之後人補名字別名、再 todo add-registry-batch")
    p_onboard.add_argument("--why", default="", help="--draft 的批次理由（寫進每筆 _note 與 spec 的 reason）")
    p_onboard.add_argument("--out", default="registry_batch_draft.json", help="--draft 的輸出檔")
    p_onboard.set_defaults(func=_cmd_onboard_candidates)

    p_rescan = sub.add_parser(
        "registry-rescan",
        help="名冊變動之後一個動作重算 lead 身分與停放等待（心跳「名冊變動後未重算的 lead」非 0 就跑；零 token）",
    )
    p_rescan.set_defaults(func=_cmd_registry_rescan)

    p_related = sub.add_parser(
        "related",
        help="找出與指定 lead 共用具名標的的其他 lead（確定性比對，非語意推論）",
    )
    p_related.add_argument("lead_id")
    p_related.add_argument(
        "--status", nargs="+", default=["parked"],
        help="要搜尋的狀態，預設只找 parked",
    )
    p_related.set_defaults(func=_cmd_related)

    p_find = sub.add_parser(
        "find",
        help="線索帳關鍵字查詢（唯讀）：每個字都出現才算、不分大小寫；0 則不等於庫裡沒有這件事",
    )
    p_find.add_argument("terms", nargs="+", help="公司名、產品名、型號…（多個字＝都要出現）")
    p_find.add_argument("--limit", type=int, default=20, help="最多列幾則（新的在前；預設 20）")
    p_find.set_defaults(func=_cmd_find)

    p_backfill = sub.add_parser(
        "backfill-entities",
        help="替既有 lead 補上具名標的標記（一次性）",
    )
    p_backfill.add_argument("--dry-run", action="store_true")
    p_backfill.add_argument(
        "--provenance", action="store_true",
        help="另補來源宣告（source_class／company_id／EDGAR form_type；Phase 1 Step 1.4），冪等、只補缺的",
    )
    p_backfill.add_argument(
        "--rescan",
        action="store_true",
        help=(
            "重算所有 lead 的 entities，而不只補從未算過的。"
            "registry 新增公司或 alias 後必須跑一次，否則舊 lead 永遠對不上新登記的公司。"
        ),
    )
    p_backfill.set_defaults(func=_cmd_backfill_entities)
    return ap


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
