"""`python -m webapp <materialize|serve|status|verify>`。

⚠ **改任何 `python -m <module>` 命令字串前先走 sandbox impact review 五步**（OPERATIONS）——
無人值守的 daily 以 `crons/daily_task.py` 的封閉步驟清單寫死命令字串（`tests/test_daily_task.py` 逐項守），
改名會讓那一步每天失敗。本模組是新增的命令，不動任何既有命令字串。

artifact 有兩類：per-ticker 的 Analyst View（`analyst_view/<TICKER>.json`）與跨標的的 state
（`state/<kind>.json`，目前只有 `ranking`）。兩類都是 derived cache，同一套 atomic write／
fail-closed read；差別只在主詞是 ticker 還是 kind。
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

from .store import ArtifactStore, StateArtifactStore, resolve_state_dir


def _tracked_tickers() -> list[str]:
    """daily 追蹤中的 ticker。

    **與 pq1 drain 用的是同一個導出權威**（`engine_b.routine_config`：非 retired lifecycle ＋
    non-terminal Decision cohort ＋主題核心公司），不在這裡另寫一份清單——手寫清單會腐壞，
    而腐壞的方式是「某一檔安靜地不再被 materialize」，沒有任何東西會報錯。
    """
    from engine_b.routine_config import discover_tracked_tickers, load_config

    return sorted(discover_tracked_tickers(load_config()))


def _registry_listed_tickers() -> list[str]:
    """registry 裡**所有有 research_ticker 的公司**（上市者）——materialize 的第二種宇宙（2026-09-09 P4）。

    為什麼不直接給 `discover_tracked_tickers` 加第四個來源：那個導出同時餵 pq1 priority（tracked 加分）
    與 EDGAR harvest 的 watch 推導（`crons/harvest_leads.py` 的 `derive_from_tracked`）。把 registry 全部
    73 家塞進去，等於讓 daily 多抓 43 家的 Form 4、並把 priority 的 tracked 加分稀釋成人人有獎——
    兩個都是行為變更，而 P4 要的只是「APP 看得到更多檔」。所以這裡另開一個宇宙，只給 materialize 用。
    """
    from identity import get_registry

    tickers = {c.research_ticker.strip().upper() for c in get_registry().companies if c.research_ticker}
    return sorted(tickers)


def _active_page_tickers() -> tuple[list[str], list[str]]:
    """有現行敘事 ∪ 已持有（Sheet readonly，讀不到時 fail-soft 並記錄警告）∪ 有故事頁的上市標的（Phase 9A Step 9A.3）。

    回傳 `(tickers, warnings)`：任一來源讀不到都必須寫進 `warnings`（INV-3：不得靜默吞錯）；
    搭配 `--prune-inactive` 時，只要 `warnings` 非空就跳過清理，絕不用殘缺宇宙誤刪既有快取。
    """
    from alpha.providers.story_pages import current_pages
    from engine_b.disproof import current_briefs
    from identity import get_registry

    registry = get_registry()
    warnings: list[str] = []
    tickers: set[str] = {str(b.ticker).strip().upper() for b in current_briefs() if getattr(b, "ticker", None)}
    try:
        pages, errs = current_pages()
        if errs:
            warnings.append(f"故事頁帳有壞行 {len(errs)} 行")
        for cid in pages:
            rt = registry.research_ticker(cid)
            if rt:
                tickers.add(rt.strip().upper())
    except Exception as exc:  # noqa: BLE001 — 故事頁帳讀不到不擋敘事與持有，但顯式回報（INV-3）
        warnings.append(f"故事頁帳讀不到（{type(exc).__name__}: {str(exc)[:100]}）")
    try:
        from fetchers.gsheets import fetch_portfolio

        for row in fetch_portfolio(strict_operational=True):
            sym = str((row or {}).get("ticker") or "").strip()
            if not sym:
                continue
            cid = registry.company_id_for_ticker(sym)
            rt = registry.research_ticker(cid) if cid else None
            if rt:
                tickers.add(rt.strip().upper())
    except Exception as exc:  # noqa: BLE001 — Sheet 讀不到不擋敘事與故事頁，但顯式回報並保護 --prune-inactive
        warnings.append(f"持股 Sheet 讀不到（{type(exc).__name__}: {str(exc)[:100]}）")
    return sorted(tickers), warnings


def _mega_anchor_tickers() -> dict[str, str]:
    """大買家（`config/alpha_screen.json` 的 `excluded_mega_anchors`，讀法只有 `alpha.providers.edge.load_edge_thresholds` 一份）
    → `{research_ticker: company_id}`；名冊沒有上市代號的不列。"""
    from alpha.providers.edge import load_edge_thresholds
    from identity import get_registry

    registry = get_registry()
    out: dict[str, str] = {}
    for company_id in load_edge_thresholds()["excluded_mega_anchors"]:
        ticker = registry.research_ticker(company_id)
        if ticker:
            out[ticker.strip().upper()] = company_id
    return out


def _mega_skips(universe: set[str], *, explicit: set[str], active: set[str]) -> dict[str, str]:
    """這一輪因為「大買家、沒有現行敘事、沒有持有、沒有故事頁」而不產頁的檔（Phase 9C 第 6 題）：`{ticker: company_id}`。
    只從宇宙旗標帶進來的檔裡挑；命令列明寫的代號照產（使用者點名）。`active`＝現行敘事 ∪ 已持有 ∪ 故事頁（`_active_page_tickers`）。"""
    megas = _mega_anchor_tickers()
    return {t: megas[t] for t in sorted(universe) if t in megas and t not in explicit and t not in active}


def _board_universe(tickers: list[str], store: ArtifactStore, state_store: StateArtifactStore, *,
                    reset: bool) -> tuple[list[str], str | None]:
    """候選板（＝首頁名單，修訂 A11）的宇宙：這一輪要跑的 ∪ 已有個股頁的 ∪（只重算幾檔時）上一版板子的宇宙。

    為什麼不再只用個股頁目錄：只有做完的檔才有頁，寫完自動重算（`materialize <T> --candidates`）若拿頁目錄當宇宙，
    名單會縮成那幾檔。宇宙旗標（`--tracked`／`--active-pages`／`--registry-listed`，daily ⑬）那一輪重設——追蹤清單變了，
    名單跟著變；只給代號時沿用上一版的宇宙（只讀那一份的 `universe`，不看版號：它只是一串代號）。
    敘事 ledger 與只在 Sheet 的持有照舊由 `load_board` 併進來。回傳 `(宇宙, 警告)`；上一版讀不到就說出來（INV-3）。"""
    base = {str(t) for t in tickers} | set(store.tickers())
    if reset:
        return sorted(base), None
    try:
        prior = json.loads(state_store.path_for("candidates").read_text(encoding="utf-8")).get("universe") or []
    except FileNotFoundError:
        return sorted(base), "還沒有上一版候選板——這一輪名單只有要跑的與已有頁的（加 `--tracked --active-pages` 補齊）"
    except Exception as exc:  # noqa: BLE001 — 讀不到就說出來，宇宙照用手上的
        return sorted(base), (f"上一版候選板的宇宙讀不到（{type(exc).__name__}）——這一輪名單只有要跑的與已有頁的"
                              "（加 `--tracked --active-pages` 補齊）")
    return sorted(base | {str(t) for t in prior if t}), None


def _not_done_line(not_done: dict[str, list[str]]) -> str:
    """物化結果那一行：這一輪有幾檔沒做完、不產頁，差的各是什麼（逐項計數；字取 `alpha.candidates.PAGE_GAPS`）。"""
    from alpha.candidates import PAGE_GAPS

    if "*" in not_done:
        return "做完與否：" + "；".join(not_done["*"])
    if not not_done:
        return "沒做完、不產頁 0 檔"
    counts: dict[str, int] = {}
    for gaps in not_done.values():
        for gap in gaps:
            counts[gap] = counts.get(gap, 0) + 1
    parts = "、".join(f"差{PAGE_GAPS.get(k, k)} {n}" for k, n in sorted(counts.items(), key=lambda kv: -kv[1]))
    return f"沒做完、不產頁 {len(not_done)} 檔（{parts}；名單上一律「沒做深」）"


def _stores(args: argparse.Namespace) -> tuple[ArtifactStore, StateArtifactStore]:
    analyst_dir = Path(args.dir) if getattr(args, "dir", None) else None
    explicit_state = Path(args.state_dir) if getattr(args, "state_dir", None) else None
    return ArtifactStore(analyst_dir), StateArtifactStore(resolve_state_dir(analyst_dir, explicit_state))


#: 「只 materialize state artifact、不順手重跑每一檔」的旗標清單。
#: 新增一個 state materializer 時**必須加進來**，否則它會被當成「沒指定」而重跑全部單檔。
#: ⚠ 2026-12-06（Phase 9A Step 9A.3）：`watches` 與 `account_scorecard` 退役（10 → 8）。
_STATE_FLAGS: tuple[str, ...] = (
    "structure_table", "beta", "graph_walk", "positions",
    "structure_readings", "candidates", "layer_notes", "daily", "buyer_health", "discovery_map",
)


def cmd_materialize(args: argparse.Namespace) -> int:
    """跑完整條鏈並寫下 artifact。**這是唯一會跑模型、連 DB、讀 private ledger 的入口。**"""
    from .materialize import (
        candidate_context, materialize_beta, materialize_buyer_health, materialize_candidates,
        materialize_daily, materialize_discovery_map, materialize_graph_walk, materialize_layer_notes,
        materialize_many, materialize_positions,
        materialize_structure_readings,
        materialize_structure_table, price_sources_line, prune_not_done, three_lines_line, write_vocabularies,
    )

    store, state_store = _stores(args)
    as_of = date.fromisoformat(args.as_of) if args.as_of else None
    failed = 0
    total = 0

    if getattr(args, "structure_table", False):
        total += 1
        try:
            path, payload = materialize_structure_table(as_of=as_of, store=state_store)
        except Exception as exc:  # noqa: BLE001 — 理由原樣回報，不吞
            failed += 1
            print(f"✗ structure_table：{type(exc).__name__}: {str(exc)[:200]}", file=sys.stderr)
        else:
            print(f"✓ structure_table → {path.name}（{path.stat().st_size:,} bytes；"
                  f"{len(payload['rows'])} 條邊／母體外 {payload['population'].get('excluded', 0)} 條）")

    if args.beta:
        total += 1
        try:
            path, payload = materialize_beta(store=state_store)
        except Exception as exc:  # noqa: BLE001 — 理由原樣回報，不吞
            failed += 1
            print(f"✗ beta：{type(exc).__name__}: {str(exc)[:200]}", file=sys.stderr)
        else:
            print(f"✓ beta → {path.name}（{path.stat().st_size:,} bytes；"
                  f"sleeve {len(payload['allocation']['sleeves'])} 格／商品 {len(payload['instruments'])} 檔）")

    if getattr(args, "graph_walk", False):
        total += 1
        try:
            path, payload = materialize_graph_walk(store=state_store, as_of=as_of)
        except Exception as exc:  # noqa: BLE001 — 理由原樣回報，不吞
            failed += 1
            print(f"✗ graph_walk：{type(exc).__name__}: {str(exc)[:200]}", file=sys.stderr)
        else:
            from query.graph_walk import summary_line

            print(f"✓ graph_walk → {path.name}（{path.stat().st_size:,} bytes；{summary_line(payload)}）")

    if args.positions:
        total += 1
        try:
            path, payload = materialize_positions(store=state_store)
        except Exception as exc:  # noqa: BLE001 — 理由原樣回報，不吞
            failed += 1
            print(f"✗ positions：{type(exc).__name__}: {str(exc)[:200]}", file=sys.stderr)
        else:
            print(f"✓ positions → {path.name}（{path.stat().st_size:,} bytes；"
                  f"逐檔 {len(payload['rows'])}／真實成交 {len(payload['live']['tickers'])} 檔）")

    # 結構讀圖不讀個股頁目錄，所以**排在個股頁之前**（2026-10-28）。候選板與層說明要讀同一輪新寫的個股頁，只能留在後面。
    # 結構讀圖：唯讀 ledger ＋ 查圖比對。與其他 state materializer 互不相干，所以**各自 fail-soft**。
    if getattr(args, "structure_readings", False):
        total += 1
        try:
            path, payload = materialize_structure_readings(store=state_store, as_of=as_of)
        except Exception as exc:  # noqa: BLE001
            failed += 1
            print(f"✗ structure_readings：{type(exc).__name__}: {str(exc)[:200]}", file=sys.stderr)
        else:
            c = payload["counts"]
            print(f"✓ structure_readings → {path.name}（{path.stat().st_size:,} bytes；"
                  f"現行 {c['current']}／stale {c['stale']}／低級 {c['stale_low']}／過期 {c['expired']}"
                  f"；該重讀 {payload['needs_reread']['n']}）")


    # 不給 ticker 且沒要求任何 state ＝ 重跑目錄裡已有的每一檔（原行為）。
    # 只給 --structure-table ＝ 只做結構表，不順手重跑單檔（那是另一件事，也是另一段時間）。
    # ⚠ 2026-09-17：這裡原本是一串手寫的 `or`，新增一個 state flag（`--scorecard`）就漏掉，
    # 結果 `--scorecard` 被當成「沒指定專屬 flag」而重跑了全部 73 檔單檔（L17：機制只認得
    # 當初那幾個 case，而且漏掉不會有東西壞掉——它只是安靜地多做了十分鐘的事）。
    # 改成一份清單：新增 flag 時只要加在這裡，不必記得改判斷式。
    state_only = any(getattr(args, flag, False) for flag in _STATE_FLAGS)
    universe_flag = bool(args.tracked or getattr(args, "active_pages", False) or getattr(args, "registry_listed", False))
    tickers = list(args.tickers) if args.tickers else ([] if (state_only or universe_flag) else store.tickers())
    explicit = {str(t).strip().upper() for t in (args.tickers or ())}
    active_warnings: list[str] = []
    active: list[str] | None = None
    if args.tracked:
        tracked = _tracked_tickers()
        print(f"追蹤中 {len(tracked)} 檔（來源：thesis lifecycle ＋ Decision cohort ＋主題核心公司）")
        tickers = sorted(set(tickers) | set(tracked))
    if getattr(args, "active_pages", False):
        active, active_warnings = _active_page_tickers()
        print(f"活躍研究頁 {len(active)} 檔（來源：現行敘事 ∪ 已持有 ∪ 故事頁；跳過無敘事背景檔）")
        for warn in active_warnings:
            print(f"⚠ --active-pages 來源不完整：{warn}", file=sys.stderr)
        tickers = sorted(set(tickers) | set(active))
    if getattr(args, "registry_listed", False):
        listed = _registry_listed_tickers()
        print(f"registry 已上市 {len(listed)} 檔（來源：config/company_identity.json 的 research_ticker；"
              "不動 pq1 的 tracked 導出）")
        tickers = sorted(set(tickers) | set(listed))
    # 大買家沒有敘事不產頁（Phase 9C 第 6 題）：只動宇宙旗標帶進來的檔。分不出誰有敘事／持有／故事頁（來源讀不到）就整輪不套用——
    # 寧可多產幾頁，也不把有持有的大買家當成沒有（INV-3；與 --prune-inactive 的保護同一個理由）。
    no_page = None
    if universe_flag and tickers:
        mega_warnings = active_warnings
        if active is None:          # 只給 --tracked／--registry-listed：另讀一次活躍頁來源（警告只管這一段，不改 --prune-inactive 的保護）
            active, mega_warnings = _active_page_tickers()
            for warn in mega_warnings:
                print(f"⚠ 活躍頁來源不完整：{warn}", file=sys.stderr)
        if mega_warnings:
            print("⚠ 大買家不產頁這一輪不套用（活躍頁來源不完整，分不出哪幾檔有敘事、持有或故事頁）", file=sys.stderr)
        else:
            try:
                skipped = _mega_skips(set(tickers), explicit=explicit, active={t.upper() for t in active})
            except Exception as exc:  # noqa: BLE001 — 名單讀不到：照舊產頁，理由照印
                print(f"⚠ 大買家名單讀不到，這一輪不套用（{type(exc).__name__}: {str(exc)[:120]}）", file=sys.stderr)
            else:
                from .materialize import no_page_entry

                no_page = no_page_entry(skipped, as_of=as_of)
                tickers = [t for t in tickers if t.upper() not in skipped]
                print(f"大買家沒有敘事、不產頁 {len(skipped)} 檔"
                      + (f"：{'、'.join(skipped)}" if skipped else "") + "（只當需求那一頭觀測）")
    if getattr(args, "prune_inactive", False) and tickers:
        if active_warnings:
            print("⚠ 跳過 --prune-inactive（部分活躍頁來源未讀到，避免以殘缺宇宙誤刪快取）："
                  + "；".join(active_warnings), file=sys.stderr)
        else:
            keep_set = {t.upper() for t in tickers}
            removed: list[str] = []
            for existing in store.tickers():
                if existing.upper() not in keep_set:
                    try:
                        store.path_for(existing).unlink(missing_ok=True)
                        removed.append(existing)
                    except OSError as exc:
                        print(f"⚠ 無法清理非活躍快取 {existing}：{exc}", file=sys.stderr)
            if removed:
                print(f"清理非活躍個股快取 {len(removed)} 檔（derived cache，L10）：{'、'.join(removed)}")
    if not tickers and not state_only:
        print("✗ 沒有指定 ticker，而 artifact 目錄也是空的——第一次請明寫要 materialize 哪幾檔",
              file=sys.stderr)
        return 2
    # 同一輪也要組候選板時，候選推導的輸入（Sheet、watch、讀圖對圖、邊緣判定）只載一次、個股頁與候選板共用
    # （Phase 3 Step 3.7 R1：各載一次＝同一輪兩份快照，實測 SIVE.ST 的市值兩邊差一次 FX）。載候選板的超集
    # （宇宙＝這一輪要 materialize 的 ∪ store 已有的，等於組板時的 `store.tickers()`；另併敘事 ledger 與只在 Sheet 的持有）。
    # 候選板＝首頁名單（修訂 A11）的宇宙**不再跟著個股頁目錄走**：只有做完的檔才有頁，拿頁目錄當宇宙名單就會掉檔。
    board_tickers: list[str] | None = None
    if getattr(args, "candidates", False):
        board_tickers, universe_note = _board_universe(tickers, store, state_store, reset=universe_flag)
        if universe_note:
            print(f"⚠ {universe_note}", file=sys.stderr)
    shared = None
    if tickers and getattr(args, "candidates", False) and as_of is None:
        shared = candidate_context(sorted(set(tickers) | set(board_tickers or ())), board=True, state_store=state_store)
    if tickers:
        price_sources: dict[str, str] = {}
        card_states: dict[str, dict] = {}
        not_done: dict[str, list[str]] = {}
        results = materialize_many(tickers, as_of=as_of, store=store, candidates=shared, state_store=state_store,
                                   price_sources=price_sources, card_states=card_states,
                                   not_done=not_done if as_of is None else None)
        vocab_path = write_vocabularies(store, no_page=no_page)
        total += len(results)
        for ticker, path, reason in results:
            if path is None:
                failed += 1
                print(f"✗ {ticker}：{reason}", file=sys.stderr)
            else:
                size = path.stat().st_size
                print(f"✓ {ticker} → {path.name}（{size:,} bytes）")
        print(_not_done_line(not_done))
        print(price_sources_line(price_sources))
        print(three_lines_line(card_states))
        print(f"字彙表 → {vocab_path.name}")
    # 候選狀態板（Phase 3 Step 3.6）：**放在單檔 materialize 之後**——宇宙取自同一個 store 的目錄，
    # 同一輪新 materialize 的檔要算進去（3.6 審查：原本在前面，取樣到的是上一輪的目錄）。各自 fail-soft。
    if getattr(args, "candidates", False):
        total += 1
        try:
            # 宇宙＝這個 store 已 materialize 的那幾檔（`--dir` 指到哪就是哪，不換成預設目錄）；
            # 敘事 ledger 裡有的另外併進來（load_board 負責）。
            path, payload = materialize_candidates(tickers=board_tickers, store=state_store, context=shared)
        except Exception as exc:  # noqa: BLE001 — 理由原樣回報，不吞
            failed += 1
            print(f"✗ candidates：{type(exc).__name__}: {str(exc)[:200]}", file=sys.stderr)
        else:
            c = payload["counts"]
            print(f"✓ candidates → {path.name}（{path.stat().st_size:,} bytes；"
                  f"可開 {c.get('open')}／不可開 {(c.get('precondition_failed') or 0) + (c.get('gate_blocked') or 0)}"
                  f"／缺 X {c.get('missing')}／不要 {c.get('pass')}"
                  f"／已持有 {'未驗' if c.get('held') is None else c.get('held')}／無敘事 {c.get('no_narrative')}"
                  f"／做完 {c.get('done')}）")
            # 規則改了（退役記號表多一個）或卡、故事撤了：那幾檔的頁自動退回名單（修訂 A11）——宇宙裡每一檔都比一次
            if as_of is None:
                removed = prune_not_done(store, payload)
                if removed:
                    print(f"沒做完、撤下個股頁 {len(removed)} 檔（derived cache，L10；名單照留）：{'、'.join(removed)}")
    # 層說明閱讀頁（個股頁 plan S4b）：同樣放在單檔之後——「哪幾頁連過來」只列這個 store 真的有的個股頁。各自 fail-soft。
    if getattr(args, "layer_notes", False) and as_of is not None:
        # INV-6：答不出「T 時刻我知道什麼」就明確拒絕——ledger 的現行那一份、watch 狀態、圖都只有現在
        total += 1
        failed += 1
        print("✗ layer_notes：as-of 視角明確拒絕——層說明的現行那一份、主張的 watch 狀態與圖都只有現在的（INV-6）；"
              "拿掉 --as-of 再跑", file=sys.stderr)
    elif getattr(args, "layer_notes", False):
        total += 1
        try:
            path, payload = materialize_layer_notes(store=state_store, pages=store.tickers())
        except Exception as exc:  # noqa: BLE001 — 理由原樣回報，不吞
            failed += 1
            print(f"✗ layer_notes：{type(exc).__name__}: {str(exc)[:200]}", file=sys.stderr)
        else:
            print(f"✓ layer_notes → {path.name}（{path.stat().st_size:,} bytes；{_layer_notes_summary(payload)}）")
    # 「每日」頁（2026-10-07）：照抄 daily ⑱ 寫的短版；as-of 視角明確拒絕（只有當天那一個檔）。
    if getattr(args, "daily", False):
        total += 1
        if as_of is not None:
            failed += 1
            print("✗ daily：as-of 視角明確拒絕——只有當天 daily 寫的那一個檔（INV-6）", file=sys.stderr)
        else:
            try:
                path, payload = materialize_daily(store=state_store)
            except Exception as exc:  # noqa: BLE001 — 理由原樣回報，不吞
                failed += 1
                print(f"✗ daily：{type(exc).__name__}: {str(exc)[:200]}", file=sys.stderr)
            else:
                brief = payload.get("brief") or {}
                state = "有短版" if brief.get("markdown") else f"沒有短版：{(brief.get('absence') or {}).get('reason')}"
                touched, missing = payload.get("touched") or {}, payload.get("missing_layers") or {}
                touch = ((touched.get("absence") or {}).get("reason") if touched.get("absence") else
                         f"碰到層 {len(touched.get('groups') or ())} 層／{(touched.get('counts') or {}).get('layer', 0)} 則")
                gap = ((missing.get("absence") or {}).get("reason") if missing.get("absence") else
                       f"圖上還沒有的層 {len(missing.get('groups') or ())}（{missing.get('tagged', 0)} 則）")
                print(f"✓ daily → {path.name}（{path.stat().st_size:,} bytes；{state}；{touch}；{gap}）")
    # 大買家健康度條（Phase 9C Step 9C.4）：需求錨序列一份；as-of 視角照算（序列本來就只用 filed ≤ T 的申報）。各自 fail-soft。
    if getattr(args, "buyer_health", False):
        total += 1
        try:
            path, payload = materialize_buyer_health(store=state_store, as_of=as_of)
        except Exception as exc:  # noqa: BLE001 — 理由原樣回報，不吞
            failed += 1
            print(f"✗ buyer_health：{type(exc).__name__}: {str(exc)[:200]}", file=sys.stderr)
        else:
            print(f"✓ buyer_health → {path.name}（{path.stat().st_size:,} bytes；{_buyer_health_summary(payload)}）")
    # 發現地圖（Phase 9D Step 9D.3）：**排在最後**——管道小表讀同一輪 `--positions` 剛寫的追蹤表。各自 fail-soft。
    if getattr(args, "discovery_map", False):
        total += 1
        if as_of is not None:
            # INV-6：線索、等待、缺層帳與圖都只有現在的——答不出「T 時刻我知道什麼」就明確拒絕
            failed += 1
            print("✗ discovery_map：as-of 視角明確拒絕——線索、等待、缺層帳與圖都只有現在的（INV-6）；拿掉 --as-of 再跑",
                  file=sys.stderr)
        else:
            try:
                path, payload = materialize_discovery_map(store=state_store)
            except Exception as exc:  # noqa: BLE001 — 理由原樣回報，不吞
                failed += 1
                print(f"✗ discovery_map：{type(exc).__name__}: {str(exc)[:200]}", file=sys.stderr)
            else:
                print(f"✓ discovery_map → {path.name}（{path.stat().st_size:,} bytes；{_discovery_map_summary(payload)}）")
    print(f"完成 {total - failed}/{total}；下一步：python -m webapp serve")
    return 1 if failed else 0


def _discovery_map_summary(payload: dict) -> str:
    """materialize 與 status 共用的一行：心跳那一行＋小表與上游讀不到的（照抄 artifact，不另算）。"""
    from engine_b.discovery_map import line

    channels = payload.get("channels") or {}
    table = ((channels.get("absence") or {}).get("reason") if channels.get("absence") else
             "管道小表 " + "／".join(f"{lane.get('lane')} {lane.get('n')} 檔" for lane in channels.get("lanes") or ()))
    missing = "；".join(f"{k} 讀不到" for k in payload.get("absences") or {})
    return f"{line(payload)}；{table}" + (f"；{missing}" if missing else "")


def _buyer_health_summary(payload: dict) -> str:
    """materialize 與 status 共用的一行：幾條序列有最新一季、幾條讀不到（照抄 artifact，不另算）。"""
    if payload.get("absence"):
        return f"需求錨讀不到：{(payload['absence'] or {}).get('reason')}"
    rows = payload.get("rows") or []
    latest = [f"{r.get('label')} {(r.get('latest') or {}).get('period')}" for r in rows if r.get("latest")]
    return f"序列 {len(rows)} 條（有最新一季 {len(latest)}）"


def _layer_notes_summary(payload: dict) -> str:
    """materialize 與 status 共用的一行（照抄 artifact 的計數，不另算）。"""
    c = payload.get("counts") or {}
    states = c.get("claim_states") or {}
    graph = ((payload.get("graph") or {}).get("absence") or {}).get("kind")
    return (f"現行 {c.get('notes', 0)} 份／主張 {c.get('claims', 0)} 條（沒人盯 {states.get('unwatched', 0)}）"
            f"／出處 {c.get('citations_with_ref', 0)} 個裡文件有自宣告 {c.get('citations_declared', 0)}"
            f"／連過來的個股頁 {'未算（圖讀不到）' if graph else c.get('pages_linked', 0)}"
            f"／該重讀 {c.get('needs_reread', 0)} 份")


def cmd_serve(args: argparse.Namespace) -> int:
    """啟動 read-only HTTP server。**不 materialize、不重建、不寫任何東西。**"""
    import uvicorn

    from .api import bind_host, bind_port, create_app

    directory = Path(args.dir) if args.dir else None
    state_directory = Path(args.state_dir) if args.state_dir else None
    app = create_app(directory, state_directory)
    host = args.host or bind_host()
    port = args.port or bind_port()
    store: ArtifactStore = app.state.store
    state_store: StateArtifactStore = app.state.state_store
    count = len(store.tickers())
    if count == 0:
        print("⚠ artifact 目錄是空的——APP 會正常啟動，但每一檔都會回 503（**不會自己重建**）。"
              "請先跑 `python -m webapp materialize <TICKER>`", file=sys.stderr)
    missing = state_store.missing_kinds()
    if missing:
        print(f"⚠ state artifact 缺席：{', '.join(missing)}——對應頁面會回 503（**不會自己重建**）。"
              f"請跑 `python -m webapp materialize --{missing[0]}`", file=sys.stderr)
    present = ", ".join(state_store.kinds()) or "無"
    print(f"StockBot APP → http://{host}:{port}/（{count} 檔已 materialize；state：{present}）")
    print("外部存取請走 Cloudflare Tunnel ＋ Access（deploy/cloudflare/README.md）；本程式沒有帳號密碼系統。")
    uvicorn.run(app, host=host, port=port, log_level=args.log_level, access_log=False)
    return 0


def _auto_refresh_status() -> dict | str:
    try:
        from .refresh import status

        return status()
    except Exception as exc:  # noqa: BLE001
        return f"讀不到（{type(exc).__name__}）"


def cmd_status(args: argparse.Namespace) -> int:
    """列出每一份 artifact 的新鮮度與 readiness。壞掉的一併現形（INV-3）；缺席的 state kind 也現形。"""
    store, state_store = _stores(args)
    rows = list(store.read_all())
    state_rows = list(state_store.read_all())
    missing = state_store.missing_kinds()
    if args.format == "json":
        print(json.dumps({
            "analyst_views": [
                {"ticker": t,
                 "ok": payload is not None,
                 "reason": reason,
                 "generated_at": None if payload is None else payload["generated_at"],
                 "freshness": None if freshness is None else freshness.to_dict(),
                 "readiness": None if payload is None else payload["readiness"]["state"],
                 "content_digest": None if payload is None else payload["content_digest"],
                 "freshness_identity": None if payload is None else payload["freshness_identity"]}
                for t, payload, freshness, reason in rows],
            "state": [
                {"kind": kind,
                 "ok": payload is not None,
                 "reason": reason,
                 "generated_at": None if payload is None else payload["generated_at"],
                 "freshness": None if freshness is None else freshness.to_dict(),
                 "content_digest": None if payload is None else payload["content_digest"],
                 "freshness_identity": None if payload is None else payload["freshness_identity"]}
                for kind, payload, freshness, reason in state_rows],
            "state_missing": missing,
            "auto_refresh": _auto_refresh_status(),
        }, ensure_ascii=False, indent=2))
        return 0
    # ⚠ 2026-09-23（Phase 0 Step 0b.1）：`overview.payoff` 退役（四價尺）。「有賭注」改數
    # **有寫下 `our_bet` 那一句**的檔——賭注從此是文字不是價格。
    with_bet = sum(1 for _t, payload, _f, _r in rows
                   if payload is not None and isinstance(
                       (((payload.get("overview") or {}).get("brief") or {})
                        .get("our_bet") or {}).get("value"), str))
    print(f"# Materialized Analyst Views（{len(rows)} 份；有賭注 {with_bet} 檔；目錄由 STOCKBOT_APP_ARTIFACT_DIR 決定）")
    for ticker, payload, freshness, reason in rows:
        if payload is None or freshness is None:
            print(f"- ✗ {ticker}：{reason}")
            continue
        state = payload["readiness"]["state"]
        blockers = payload["readiness"].get("blocker_details") or []
        kinds = "、".join(f"{b['panel']}={b['absence_kind']}" for b in blockers) or "—"
        print(f"- {ticker}｜{state}｜{freshness.state}（{freshness.age_hours:.1f}h）"
              f"｜refresh={payload['refresh']['overall']}｜blockers: {kinds}")
    print(f"# State artifacts（{len(state_rows)} 份；目錄由 STOCKBOT_APP_STATE_DIR 決定）")
    for kind, payload, freshness, reason in state_rows:
        if payload is None or freshness is None:
            print(f"- ✗ {kind}：{reason}")
            continue
        extra = ""
        if kind == "structure_table":
            extra = f"｜{len(payload['rows'])} 條邊／母體外 {(payload.get('population') or {}).get('excluded', 0)} 條"
        elif kind == "beta":
            extra = f"｜sleeve {len(payload['allocation']['sleeves'])} 格／商品 {len(payload['instruments'])} 檔"
        elif kind == "graph_walk":
            from query.graph_walk import summary_line

            extra = f"｜{summary_line(payload)}"
        elif kind == "positions":
            extra = (f"｜逐檔 {len(payload['rows'])}"
                     f"／真實成交 {len(payload['live']['tickers'])} 檔")
        elif kind == "layer_notes":
            extra = f"｜{_layer_notes_summary(payload)}"
        elif kind == "buyer_health":
            extra = f"｜{_buyer_health_summary(payload)}"
        elif kind == "discovery_map":
            extra = f"｜{_discovery_map_summary(payload)}"
        print(f"- {kind}｜{freshness.state}（{freshness.age_hours:.1f}h）"
              f"｜{payload['point_in_time']['mode']}{extra}")
    for kind in missing:
        # flag 用連字號（`--structure-table`、`--structure-readings`），kind 用底線；提示要印人能貼的那一種。
        print(f"- — {kind}：尚未 materialize（`python -m webapp materialize --{kind.replace('_', '-')}`）")
    # 研究閉環 P3 的常駐計數器（L14）：到終局幾檔、有 ready 檔的產業幾個、下一檔是誰。
    try:
        from alpha import closure
        from alpha.providers.closure import collect_backlog

        analyst_dir = Path(args.dir) if getattr(args, "dir", None) else None
        explicit_state = Path(args.state_dir) if getattr(args, "state_dir", None) else None
        rows_c, notes = collect_backlog(artifact_dir=analyst_dir, state_dir=explicit_state)
        if rows_c:
            print("# 每檔閉環")
            print("- " + closure.render_summary(closure.summarize(rows_c), notes=notes))
    except Exception as exc:  # noqa: BLE001
        print(f"# 每檔閉環\n- 未讀到（{type(exc).__name__}）")
    # 寫完自動重算（Phase 9C 修訂 A11 Step 9C.3e）：最近一輪成功／失敗／讓給 daily、今天幾輪、還有沒有待重算——失敗不沉默（INV-3）
    try:
        from .refresh import status_line

        print(f"# {status_line()}")
    except Exception as exc:  # noqa: BLE001
        print(f"# 寫完自動重算：狀態讀不到（{type(exc).__name__}）")
    ok = (all(p is not None for _, p, _, _ in rows)
          and all(p is not None for _, p, _, _ in state_rows))
    return 0 if ok else 1


def _share_count_pairs(tickers) -> tuple[dict[str, tuple[float | None, float | None]], dict[str, str]]:
    """(`{ticker: (快照流通股數, 財報稀釋加權平均)}`, `{ticker: 比不了的理由}`)——兩邊都由 provider 讀，本檔不算任何東西。

    ⚠ 2026-10-07（Phase 7 Step 7.0g-1）：**每一檔都回一列**，比不了的那一邊是 None、理由另給。
    原本讀不到或沒有基期就 `continue`——比不了與「比過、沒問題」同形（failure log #20，INV-3）。
    """
    from alpha.contracts import Ticker
    from alpha.providers.fundamentals import EngineCFundamentalsProvider

    provider = EngineCFundamentalsProvider()
    out: dict[str, tuple[float | None, float | None]] = {}
    reasons: dict[str, str] = {}
    for raw in tickers:
        ticker = Ticker(str(raw))
        try:
            snap, _fresh = provider.fundamentals(ticker)
            actuals, reason = provider.fiscal_year_results(ticker)
        except Exception as exc:               # noqa: BLE001 — 讀不到一檔不該讓整支命令掛掉
            out[str(ticker)] = (None, None)
            reasons[str(ticker)] = f"讀不到（{type(exc).__name__}）"
            continue
        if actuals is None:
            out[str(ticker)] = (snap.shares_outstanding, None)
            # 「Engine C 無這檔的 fiscal_year_results 觀測」是預設理由（closure 端會補）；其餘（例：同年度兩筆
            # 生效且幣別不一致）照抄 provider 的第一句——那是要人去修的資料，不能被壓成「沒有基期」（L12）。
            text = str(reason or "")
            if text and "fiscal_year_results 觀測" not in text:
                reasons[str(ticker)] = "沒有財報股數：" + text.split("：")[0].split("。")[0][:90]
            continue
        block = actuals.gaap or actuals.non_gaap or {}
        filed = block.get("diluted_shares") if isinstance(block, dict) else None
        out[str(ticker)] = (snap.shares_outstanding, filed)
    return out, reasons


def _revenue_magnitude_pairs(state_store: "StateArtifactStore") -> tuple[dict | None, str | None]:
    """候選板 artifact 的 `data_checks.revenue_magnitude`（materialize 用同一個 FX 快取算好）。

    讀不到或還沒產生 → `(None, 理由)`，closure-gate 照實印「沒有跑」——不在這裡打外部補算
    （closure-gate 每輪都跑，換匯放這裡等於每輪都打 yfinance；`alpha/providers/market_normalization.py` 的理由）。
    """
    try:
        payload, _fresh = state_store.read("candidates")
    except Exception as exc:  # noqa: BLE001
        return None, f"候選板 artifact 讀不到（{type(exc).__name__}）"
    if payload is None:
        return None, "候選板 artifact 還沒 materialize"
    block = (payload.get("data_checks") or {}).get("revenue_magnitude")
    if not isinstance(block, dict):
        return None, "materialize 還沒算這一項（候選板 artifact 沒有 data_checks.revenue_magnitude）"
    if block.get("absence"):
        return None, f"materialize 算這一項時失敗：{block['absence']}"
    pairs = block.get("pairs")
    return (pairs if isinstance(pairs, dict) else None), (None if isinstance(pairs, dict) else "pairs 缺或型別不對")


def _base_payloads(tickers) -> dict[str, dict]:
    """`{ticker: 生效基期觀測的原始 payload}`——只讀，不解析成契約型別。

    ⚠ 刻意讀原始 payload 而不是 `FiscalYearActuals`：這個檢查要看的是**作者寫下的那幾個數字
    彼此對不對得上**，而契約層會把 `diluted_eps` 之類的欄位正規化過。
    """
    import json as _json
    import sqlite3 as _sqlite3

    private = Path(__file__).resolve().parents[1] / "library" / "private"
    pointer = private / "runtime_pointer.json"
    if not pointer.exists():
        return {}
    db = private / _json.loads(pointer.read_text(encoding="utf-8"))["engine_c"]
    from engine_c.manual_observations import live_rows

    conn = _sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True)
    wanted = {str(t) for t in tickers}
    # 「哪幾筆生效」只住 `engine_c.manual_observations.live_rows`（supersedes_id＋取代關係，L16）；同一檔最後記錄的那筆
    got = sorted(live_rows(conn, field_names=["fiscal_year_results"]),
                 key=lambda r: (str(r["ticker"]), str(r["recorded_at"])))
    out: dict[str, dict] = {}
    for row in got:
        if row["ticker"] not in wanted:
            continue
        try:
            out[row["ticker"]] = _json.loads(row["value"])
        except (TypeError, ValueError):
            continue
    return out


def _live_observation_groups() -> tuple[dict[tuple[str, str, str], list[str]], int]:
    """（`{(ticker, field_name, as_of): [生效 observation_id]}` 裡**不是登記過的刻意並存**的多筆組，刻意並存的組數）——**全庫**，
    不只段5 工單那幾檔。規則只住 `engine_c.manual_observations`（`duplicate_live_groups`；supersedes_id＋取代關係，L16）。

    ⚠ `as_of` 一定要在鍵裡：同一欄位的不同期間本來就該同時生效（實測漏掉它會把 14 組誤報成 21 組）。
    """
    import json as _json
    import sqlite3 as _sqlite3

    from engine_c.manual_observations import duplicate_live_groups, live_groups

    private = Path(__file__).resolve().parents[1] / "library" / "private"
    pointer = private / "runtime_pointer.json"
    if not pointer.exists():
        return {}, 0
    db = private / _json.loads(pointer.read_text(encoding="utf-8"))["engine_c"]
    conn = _sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True)
    duplicates = duplicate_live_groups(conn)
    parallel = sum(1 for ids in live_groups(conn).values() if len(ids) > 1) - len(duplicates)
    return duplicates, parallel


def _consensus_series() -> dict[str, list[dict]]:
    """`{ticker: [最新一次抓取的共識列]}`——全庫。只讀，不算任何東西。"""
    import json as _json
    import sqlite3 as _sqlite3
    from collections import defaultdict

    private = Path(__file__).resolve().parents[1] / "library" / "private"
    pointer = private / "runtime_pointer.json"
    if not pointer.exists():
        return {}
    db = private / _json.loads(pointer.read_text(encoding="utf-8"))["engine_c"]
    conn = _sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True)
    conn.row_factory = _sqlite3.Row
    out: dict[str, list[dict]] = defaultdict(list)
    for row in conn.execute(
            "SELECT ticker, metric, relative_label, estimate_avg, year_ago_actual, analyst_count, "
            "currency FROM consensus_estimates ce WHERE snapshot_date = "
            "(SELECT MAX(snapshot_date) FROM consensus_estimates x WHERE x.ticker = ce.ticker)"):
        out[str(row["ticker"])].append(dict(row))
    return dict(out)


def cmd_closure_gate(args: argparse.Namespace) -> int:
    """段 5 閉包成立嗎？**exit code 就是答案**：0＝閉包／1＝還有工作／2＝讀不到（fail closed）。

    research-drain 的 loop 每輪必須跑它。它存在的理由是 skill 的閉包條件曾被寫成
    「本輪至少 +1」，於是做完一檔就算做完（2026-09-09 實測：LITE 到終局後段 5 還剩 67 檔
    就收工了）。判準是散文時沒有東西會叫——所以把它變成回傳值（L14）。

    ⚠ `--skip` 是**呼叫端的顯式宣告**，不是 gate 的推論：某檔卡在 pq2 或卡在世界上時，
    執行者把它列出來並在該輪收尾寫明理由。gate 不去 parse `todo_pool.json` 的標題猜
    pq2 歸屬（L16：呈現層不得 parse 理由句去猜分類）。
    """
    from alpha import closure
    from alpha.providers.closure import collect_backlog

    try:
        rows, notes = collect_backlog(
            artifact_dir=Path(args.dir) if args.dir else None,
            state_dir=Path(args.state_dir) if args.state_dir else None)
    except Exception as exc:  # noqa: BLE001
        print(f"✗ 讀不到 backlog（{type(exc).__name__}）——fail closed，不得當成閉包", file=sys.stderr)
        return 2
    result = closure.closure_gate(rows, skip=args.skip or ())
    # P7-b：品質計數器掛在這裡而不是另開一支命令——skill 已經規定每輪必跑 closure-gate，
    # 掛上去計數器才會**自己出現**。另開一支就得靠人記得跑，而那正是 L14 說沒用的那種防呆。
    # ⚠ 品質計數器只看 ready／settled：`awaiting_report` 那幾檔本來就還沒有估值，
    # 混進來只會在「讀不到」那一欄長出假的計數（它量的是判斷品質，不是資料齊不齊）。
    terminal = {r.ticker for r in rows if r.terminal in ("ready", "settled")}
    artifacts = {t: p for t, p, _f, _r in ArtifactStore(
        Path(args.dir) if args.dir else None).read_all() if p is not None and t in terminal}
    # ⚠ 2026-09-23（Phase 0 Step 0b.1b）：估值品質計數器退役（C／H 組）。
    # 快照股數 vs 財報股數（2026-09-13 ROADMAP 交付）。掛在這裡的理由與品質計數器同一條：
    # skill 已規定每輪必跑 closure-gate，掛上去它才會**自己出現**（L17-3③：偵測要有消費端）。
    # ⚠ 它看**全部**標的不只終局那幾檔——股數錯不錯與 readiness 無關。
    # ⚠ 2026-10-07（Phase 7 Step 7.0g-1）：資料檢查的母體＝**全部個股頁**，明確不跟閉環母體走——
    # 閉環收窄之後（7.0g-2），非倍率檔不再寫敘事，資料錯就只剩這裡會叫（#20、#23、#27 都是寫非邊緣敘事時撞到的）。
    page_tickers = sorted({t for t, p, _f, _r in ArtifactStore(
        Path(args.dir) if args.dir else None).read_all() if p is not None})
    share_pairs, share_reasons = _share_count_pairs(page_tickers)
    share_rows = closure.share_count_mismatches(share_pairs)
    share_uncompared = closure.share_count_uncompared(share_pairs, share_reasons)
    revenue_pairs, revenue_absence = _revenue_magnitude_pairs(
        StateArtifactStore(resolve_state_dir(Path(args.dir) if args.dir else None,
                                             Path(args.state_dir) if args.state_dir else None)))
    eps_rows = closure.base_eps_reconciliation_gaps(_base_payloads(page_tickers))
    dup_groups, parallel_groups = _live_observation_groups()
    dup_rows = closure.duplicate_live_observations(dup_groups)
    series = _consensus_series()
    all_bases = _base_payloads(list(series))
    rule_a = closure.consensus_self_contradictions(series)
    rule_b = closure.consensus_base_contradictions(series, all_bases)
    # 未到終局那批卡在哪——與品質計數器同一個理由掛在這裡：每輪本來就會跑 closure-gate，
    # 掛上去它才會自己出現。它回答的不是「還剩幾檔」而是「剩下的檔寫得出有資訊的判斷嗎」。
    profile = closure.open_profile(rows, skip=args.skip or ())
    # 在門檻上（ROADMAP「邊緣門檻的遲滯與在門檻上計數器」，2026-11-01）：掛在這裡的理由與上面幾個計數器相同——每輪必跑，
    # 掛上去才會自己出現（L14）。讀候選板那一格照抄；板上沒有＝未算。
    from alpha.providers.closure import on_threshold_inputs

    on_threshold = on_threshold_inputs(StateArtifactStore(resolve_state_dir(
        Path(args.dir) if args.dir else None, Path(args.state_dir) if args.state_dir else None)))
    if args.format == "json":
        print(json.dumps({
            "state": result.state, "open_count": result.open_count,
            "actionable": list(result.actionable), "skipped": list(result.skipped),
            "next": result.next_ticker, "reason": result.reason, "notes": notes,
            "awaiting_report": closure.summarize(rows).get("awaiting_report_detail") or {},
            # ⚠ 2026-09-23（Phase 0 Step 0b.1b）：`quality` 的前五個鍵（隱含報酬正負／倍數
            # 校準／折溢價主張／讀不到）隨估值品質計數器退役。其餘檢查（股數、共識矛盾、
            # 重複觀測）與估值無關，照舊。
            "quality": {"share_count_mismatch": [
                            {"ticker": tk, "snapshot_shares": s, "filed_shares": f, "ratio": r}
                            for tk, s, f, r in share_rows],
                        # 2026-10-07（7.0g-1）：比不了的逐檔＋理由；母體＝全部個股頁
                        "share_count_uncompared": [
                            {"ticker": tk, "reason": why} for tk, why in share_uncompared],
                        "page_count": len(page_tickers),
                        "revenue_magnitude_mismatch": [
                            {"ticker": tk, "printed_value": pv, "printed_currency": pc,
                             "base_value": bv, "base_currency": bc, "ratio": r}
                            for tk, pv, pc, bv, bc, r in closure.revenue_magnitude_mismatches(revenue_pairs or {})],
                        "revenue_magnitude_uncompared": (
                            [{"ticker": tk, "reason": why}
                             for tk, why in closure.revenue_magnitude_uncompared(revenue_pairs)]
                            if revenue_pairs is not None else None),
                        "revenue_magnitude_absence": revenue_absence,
                        "consensus_self_contradiction": [
                            {"ticker": tk, "metric": m, "estimate_0y": e,
                             "year_ago_actual_next": p2, "relative_gap": d}
                            for tk, m, e, p2, d in rule_a],
                        "consensus_base_contradiction": [
                            {"ticker": tk, "consensus_year_ago_actual": a,
                             "our_base_revenue": f2, "ratio": r} for tk, a, f2, r in rule_b],
                        "duplicate_live_observations": [
                            {"ticker": tk, "field": fn, "as_of": ao, "observation_ids": list(ids)}
                            for tk, fn, ao, ids in dup_rows],
                        "declared_parallel_groups": parallel_groups,
                        "base_eps_reconciliation": [
                            {"ticker": tk, "basis": b, "reported": rep, "implied": imp,
                             "relative_gap": rel} for tk, b, rep, imp, rel in eps_rows]},
            "open_profile": profile,
            # 7.0g-2：母體外逐檔列名（非倍率／邊緣沒座位已查），附理由
            "outside": closure.summarize(rows).get("outside"),
            # 2026-11-01：在門檻上（候選板那一格照抄；entries=None＝未算）
            "on_threshold": on_threshold,
        }, ensure_ascii=False, indent=2))
    else:
        mark = {"closed": "✅", "open": "▶", "unknown": "✗"}[result.state]
        print(f"{mark} 段5 閉包：{result.state}——{result.reason}")
        if result.actionable:
            print(f"- 可自主推進 {len(result.actionable)} 檔，下一檔：{result.next_ticker}")
            print(f"- 接下來十檔：{'、'.join(result.actionable[:10])}")
        if result.skipped:
            print(f"- 本輪顯式跳過（卡 pq2／卡世界）{len(result.skipped)} 檔：{'、'.join(result.skipped)}")
        awaiting = closure.render_awaiting_report(closure.summarize(rows))
        if awaiting:
            # 它們已經是終局（第三種），所以不在 actionable 裡；印出來是為了讓「等世界」
            # 不會變成「安靜消失」——INV-3：查不到了不是合法 lifecycle。
            print(f"- 等財報公布（目標期間已結束、財報未出；會自己解開）{len(awaiting)} 檔："
                  f"{'、'.join(awaiting)}")
        # 7.0g-2：母體外逐檔列名——退出閉環不是「做完了」，也不得安靜消失（#22 選項②、INV-3）
        for line in closure.render_outside(closure.summarize(rows)):
            print(f"- {line}")
        for line in closure.render_on_threshold(on_threshold):
            print(f"- {line}")
        for note in notes:
            print(f"- 未讀到：{note}")
        for line in closure.render_share_count_mismatches(share_rows):
            print(f"- {line}")
        for line in closure.render_share_count_coverage(len(share_pairs) - len(share_uncompared), share_uncompared):
            print(f"- {line}")
        for line in closure.render_revenue_magnitude(revenue_pairs, absence=revenue_absence):
            print(f"- {line}")
        for line in closure.render_base_eps_reconciliation(eps_rows):
            print(f"- {line}")
        for line in closure.render_duplicate_live_observations(dup_rows, parallel=parallel_groups):
            print(f"- {line}")
        for line in closure.render_consensus_contradictions(rule_a, rule_b):
            print(f"- {line}")
        if result.actionable:
            # 條目數跟著 OPEN_PROFILE_FIELDS 走——寫死「三項」會在加第四項那天變成假的。
            print(f"# 未到終局那幾檔卡在哪（{len(closure.OPEN_PROFILE_FIELDS)} 項可重疊，"
                  "不相加；欄位與 NEXT_PICK_RULE 同一組）")
            for line in closure.render_open_profile(profile):
                print(f"- {line}")
    return {"closed": 0, "open": 1, "unknown": 2}[result.state]


def cmd_verify(args: argparse.Namespace) -> int:
    """把每一份 artifact 重新驗一次（schema／digest／必要欄位）。CI 與備份後的健檢用。"""
    store, state_store = _stores(args)
    bad = [(t, r) for t, p, _, r in store.read_all() if p is None]
    bad += [(k, r) for k, p, _, r in state_store.read_all() if p is None]
    for subject, reason in bad:
        print(f"✗ {subject}：{reason}", file=sys.stderr)
    total = len(store.tickers()) + len(state_store.kinds())
    print(f"{total - len(bad)}/{total} 份 artifact 通過 fail-closed 驗證")
    return 1 if bad else 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m webapp", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    def _dirs(p: argparse.ArgumentParser) -> None:
        p.add_argument("--dir", help="analyst view artifact 目錄（預設 library/private/app/analyst_view）")
        p.add_argument("--state-dir",
                       help="state artifact 目錄（預設：--dir 底下的 state/，或 library/private/app/state）")

    mat = sub.add_parser("materialize", help="跑完整條鏈並寫下 artifact（唯一會跑模型的入口）")
    mat.add_argument("tickers", nargs="*", help="不給就重新 materialize 目錄裡已有的每一檔")
    # dest 與 state kind 同名（`structure_table`），`_STATE_FLAGS` 才比對得起來。
    mat.add_argument("--structure-table", dest="structure_table", action="store_true",
                     help="另外（或只）materialize 跨標的結構表：structure_table() 的輸出照抄（不排序、沒有首選）")
    mat.add_argument("--beta", action="store_true",
                     help="另外（或只）materialize 資產配置：daily_beta_snapshot（--no-refresh --no-record-risk）的輸出照抄")
    mat.add_argument("--registry-listed", action="store_true",
                     help="materialize registry 裡所有有 research_ticker 的公司（APP 的第二種宇宙；不改 pq1 的 tracked 導出）")
    mat.add_argument("--active-pages", dest="active_pages", action="store_true",
                     help="materialize 有現行敘事、已持有或有故事頁的活躍公司（跳過無敘事背景檔，Phase 9A Step 9A.3）")
    mat.add_argument("--prune-inactive", dest="prune_inactive", action="store_true",
                     help="搭配 --active-pages／--tracked 時，清理目錄中不在本輪目標集合的非活躍個股快取（derived cache，並列印清單）")
    mat.add_argument("--tracked", action="store_true",
                     help="materialize 所有追蹤中的標的（與 pq1 drain 同一個導出權威，不手寫清單）")
    # dest 與 state kind 同名（`graph_walk`），`_STATE_FLAGS` 才比對得起來。
    # ⚠ 2026-09-26（Phase 2 Step 2.6）取代 `--coverage`：舊旗標刻意不留別名——留著就是一條沒人用、卻仍放行的入口。
    mat.add_argument("--graph-walk", dest="graph_walk", action="store_true",
                     help="另外（或只）materialize 走圖：query.graph_walk.collect() 九型問句的命中／母體照抄")
    mat.add_argument("--positions", action="store_true",
                     help="另外（或只）materialize 部位與問責：outcome 腳本 collect() ＋ Decision Store 計數器")
    mat.add_argument("--candidates", action="store_true",
                     help="另外（或只）materialize 候選狀態板：敘事宣告 × Sheet 持有 × 前提每天重驗（唯讀；會讀 Sheet readonly）")
    mat.add_argument("--structure-readings", action="store_true",
                     help="另外（或只）materialize 結構讀圖：每一份讀圖跟現在的圖還一不一致（唯讀 ledger ＋ 確定性比對）")
    # dest 與 state kind 同名（`layer_notes`），`_STATE_FLAGS` 才比對得起來。
    mat.add_argument("--daily", action="store_true",
                     help="另外（或只）materialize「每日」頁：daily ⑱ 寫的短版照抄（2026-10-07）")
    mat.add_argument("--layer-notes", dest="layer_notes", action="store_true",
                     help="另外（或只）materialize 層說明閱讀頁：ledger 全文、出處的文件自宣告、主張的 watch 狀態、哪幾頁連過來（唯讀）")
    # dest 與 state kind 同名（`buyer_health`），`_STATE_FLAGS` 才比對得起來。
    mat.add_argument("--buyer-health", dest="buyer_health", action="store_true",
                     help="另外（或只）materialize 首頁的大買家健康度條：需求錨序列各自最新一季的值、年增、可知日與缺哪一家（唯讀 Engine C）")
    # dest 與 state kind 同名（`discovery_map`），`_STATE_FLAGS` 才比對得起來。
    mat.add_argument("--discovery-map", dest="discovery_map", action="store_true",
                     help="另外（或只）materialize 成績單的「誰在指路」：來源人 × 層的發現地圖＋最早提到它的管道小表"
                          "（唯讀 lead／等待 registry、缺層帳、圖與追蹤表 artifact；不取價）")
    mat.add_argument("--as-of", help="YYYY-MM-DD：point-in-time 視角（單檔與結構表都適用）")
    _dirs(mat)
    mat.set_defaults(func=cmd_materialize)

    serve = sub.add_parser("serve", help="啟動 read-only HTTP server（不重建任何東西）")
    serve.add_argument("--host", help="預設 127.0.0.1；綁其他介面需 STOCKBOT_APP_ALLOW_PUBLIC_BIND=1")
    serve.add_argument("--port", type=int, help="預設 8790")
    _dirs(serve)
    serve.add_argument("--log-level", default="warning")
    serve.set_defaults(func=cmd_serve)

    status = sub.add_parser("status", help="列出每份 artifact 的新鮮度與 readiness")
    _dirs(status)
    status.add_argument("--format", choices=("markdown", "json"), default="markdown")
    status.set_defaults(func=cmd_status)

    gate = sub.add_parser(
        "closure-gate",
        help="段5 閉包成立嗎（exit 0＝閉包／1＝還有工作／2＝讀不到）；research-drain loop 每輪必跑")
    _dirs(gate)
    gate.add_argument("--skip", action="append", metavar="TICKER",
                      help="顯式宣告本輪推不動的檔（卡 pq2／卡世界），可重複；理由寫在該輪收尾")
    gate.add_argument("--format", choices=("markdown", "json"), default="markdown")
    gate.set_defaults(func=cmd_closure_gate)

    verify = sub.add_parser("verify", help="重新驗證全部 artifact（schema／digest／必要欄位）")
    _dirs(verify)
    verify.set_defaults(func=cmd_verify)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
