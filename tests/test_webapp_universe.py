"""materialize 的兩種宇宙（2026-09-09 研究閉環 P4）。

`--tracked` 沿用 pq1 的導出權威（不手寫清單）；`--registry-listed` 是 registry 裡所有有
research_ticker 的公司。守兩件事：①第二種宇宙**不改** `discover_tracked_tickers`（那會連帶擴大
EDGAR harvest 與稀釋 priority 加分）；②它只列上市者、去重、排序，未上市的 `research_ticker=None`
不會變成字串 "None" 混進去。
"""
from __future__ import annotations

import json

from webapp.__main__ import _registry_listed_tickers, build_parser


def test_registry_listed_universe_is_every_listed_company_once_and_sorted() -> None:
    from identity import get_registry

    tickers = _registry_listed_tickers()
    listed = {c.research_ticker.strip().upper() for c in get_registry().companies if c.research_ticker}
    assert tickers == sorted(listed)
    assert len(tickers) == len(set(tickers))
    assert "NONE" not in tickers and "" not in tickers
    assert len(tickers) < len(get_registry().companies)          # 未上市的不在裡面


def test_registry_listed_flag_does_not_touch_the_pq1_tracked_derivation() -> None:
    """第二種宇宙是 materialize 自己的參數；pq1 的 tracked 來源仍只有 config 裡那三個。"""
    import json
    from pathlib import Path

    config = json.loads(Path("config/daily_routine.json").read_text(encoding="utf-8"))
    assert set(config["pq1"]["tracked_ticker_sources"]) == {
        "thesis_lifecycle", "decision_cohorts", "theme_core_companies",
    }
    parser = build_parser()
    args = parser.parse_args(["materialize", "--registry-listed"])
    assert args.registry_listed is True and args.tracked is False
    args = parser.parse_args(["materialize", "--tracked"])
    assert args.tracked is True and args.registry_listed is False


# ---------------------------------------------------------------------------
# 大買家沒有敘事不產頁（Phase 9C 第 6 題）
# ---------------------------------------------------------------------------

def test_mega_anchor_tickers_come_from_the_one_screen_config() -> None:
    """名單只有 `config/alpha_screen.json` 那一份（讀法 `load_edge_thresholds`）；名冊沒有上市代號的不列。"""
    from alpha.providers.edge import load_edge_thresholds
    from identity import get_registry
    from webapp.__main__ import _mega_anchor_tickers

    megas = _mega_anchor_tickers()
    configured = set(load_edge_thresholds()["excluded_mega_anchors"])
    assert set(megas.values()) <= configured and megas
    registry = get_registry()
    assert all(registry.research_ticker(cid).strip().upper() == t for t, cid in megas.items())


def _run_materialize(monkeypatch, tmp_path, argv, *, active=("AXTI",), warnings=(), megas=None):
    """跑 `cmd_materialize` 但把宇宙來源與物化本體換掉：回傳 (真的被物化的代號, 寫進 .meta.json 的 no_page)。"""
    import webapp.__main__ as cli
    import webapp.materialize as mat

    seen: list[str] = []
    monkeypatch.setattr(cli, "_tracked_tickers", lambda: ["AXTI", "MSFT", "NVDA", "TSM"])
    monkeypatch.setattr(cli, "_active_page_tickers", lambda: (list(active), list(warnings)))
    monkeypatch.setattr(cli, "_mega_anchor_tickers",
                        lambda: dict(megas or {"NVDA": "co:nvidia", "MSFT": "co:microsoft", "TSM": "co:tsmc"}))
    monkeypatch.setattr(mat, "materialize_many",
                        lambda tickers, **k: (seen.extend(tickers), [(t, None, "測試不物化") for t in tickers])[1])
    args = cli.build_parser().parse_args(["materialize", "--dir", str(tmp_path), *argv])
    cli.cmd_materialize(args)
    meta = json.loads((tmp_path / ".meta.json").read_text(encoding="utf-8"))
    return seen, meta["no_page"]


def test_megas_without_narrative_holding_or_story_get_no_page(monkeypatch, tmp_path) -> None:
    seen, no_page = _run_materialize(monkeypatch, tmp_path, ["--tracked"], active=("AXTI", "TSM"))
    assert seen == ["AXTI", "TSM"], "TSM 有敘事／持有／故事頁（在活躍頁裡）照樣產頁"
    assert no_page["tickers"] == {"MSFT": {"company_id": "co:microsoft"}, "NVDA": {"company_id": "co:nvidia"}}


def test_a_named_mega_is_still_materialized(monkeypatch, tmp_path) -> None:
    """命令列明寫的代號是使用者點名——照產，不套大買家規則。"""
    seen, no_page = _run_materialize(monkeypatch, tmp_path, ["NVDA", "--tracked"])
    assert "NVDA" in seen and "NVDA" not in no_page["tickers"] and "MSFT" in no_page["tickers"]


def test_unreadable_active_sources_skip_the_rule_instead_of_guessing(monkeypatch, tmp_path) -> None:
    """活躍頁來源讀不到（例：持股 Sheet）＝分不出哪個大買家有持有——整輪不套用、照舊產頁（INV-3），no_page 沿用上一份。"""
    seen, no_page = _run_materialize(monkeypatch, tmp_path, ["--tracked", "--active-pages"],
                                     warnings=("持股 Sheet 讀不到（測試）",))
    assert {"NVDA", "MSFT", "TSM"} <= set(seen)
    assert no_page["as_of"] is None and no_page["tickers"] == {}


def test_no_universe_flag_means_no_rule(monkeypatch, tmp_path) -> None:
    seen, _ = _run_materialize(monkeypatch, tmp_path, ["NVDA", "MSFT"])
    assert seen == ["NVDA", "MSFT"]
