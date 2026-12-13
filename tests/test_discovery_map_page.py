"""發現地圖接上成績單、心跳與每日物化（Phase 9D Step 9D.3）：假帳驅動、不碰真帳。

守五件事：
1. **物化**：真的 `materialize_discovery_map`（注入假帳）→ state artifact；追蹤表讀不到只讓小表說讀不到，地圖照算；as-of 明確拒絕（INV-6）。
2. **管道小表**：每一檔對到最早具名它的線索（追蹤表同一支 `first_named_by`、照 `first_seen`，不照發布日）→ 來源家族；
   「對不到」排第一列；量得到報酬不到 5 檔只印檔數；夠的那一組照抄追蹤表同一支 `power_law_aggregate` 的輸出（不另寫報酬算法）。
3. **心跳段 5**：那一行照抄 artifact；兩個到期提醒日期前不印、日期後印；證實滿門檻先到就先印；回答過就不印；設定缺段 fail closed、不無聲消失。
4. **APP**：`/report-card` 帶地圖摘要（只挑欄、查核欄不上畫面），讀不到宣告缺席；前端「誰在指路」只排版。
5. **CLI 與 daily**：旗標、`_STATE_FLAGS`、⑬ 的 argv。
"""
from __future__ import annotations

import json
from datetime import date, datetime, timezone
from pathlib import Path

import pytest
from starlette.testclient import TestClient

import crons.heartbeat as hb
from engine_b import discovery_map as dm
from engine_b.routine_config import load_discovery_map
from webapp.api import create_app
from webapp.discovery_map import (CHANNEL_FAMILIES, MIN_SAMPLE, build_discovery_map_artifact, channel_family,
                                  channel_table)
from webapp.materialize import _outcome_module, materialize_discovery_map
from webapp.store import StateArtifactStore

from test_discovery_map import inputs, lead, watch
from test_webapp_positions import fake_positions_payload

ROOT = Path(__file__).resolve().parents[1]
STAMP = datetime(2026, 12, 12, tzinfo=timezone.utc)


def _map_inputs():
    """alice 一則追到一手（證實、早 10 天）、bob 一則還在等；那一層屬於「AI 光互連／CPO」。"""
    confirmed = lead("l1", refs={"trace_status": "original_obtained", "trace_original_date": "2026-10-11"})
    waiting = lead("l2", handle="bob")
    return inputs([confirmed, waiting], [watch("ew_1", "l2")], node_sectors={"tech:x": ["AI 光互連／CPO"]})


def write_map_artifact(state_dir: Path, *, positions: dict | None = None) -> dict:
    """真的 `materialize_discovery_map` 寫進 `state_dir`（給別的測試檔接心跳／API 用）。"""
    store = StateArtifactStore(state_dir)
    if positions is not None:
        store.write(positions)
    _path, payload = materialize_discovery_map(store=store, inputs=_map_inputs(), generated_at=STAMP)
    return payload


# ---------------------------------------------------------------------------
# 1. 物化
# ---------------------------------------------------------------------------

def test_materialize_writes_a_valid_artifact_and_copies_the_map(tmp_path) -> None:
    payload = write_map_artifact(tmp_path / "state")
    stored, _fresh = StateArtifactStore(tmp_path / "state").read("discovery_map")
    assert stored == payload
    expected = dm.build(_map_inputs(), generated_at=STAMP.isoformat())
    for key in ("people", "rows", "missing_layers", "counts", "labels", "absences"):
        assert payload[key] == expected[key], key                  # 照抄，不重算
    assert payload["counts"]["confirmed_leads_by_sector"] == {"AI 光互連／CPO": 1}
    assert payload["point_in_time"]["mode"] == "current"


def test_without_the_positions_artifact_only_the_table_is_absent(tmp_path) -> None:
    payload = write_map_artifact(tmp_path / "state")
    assert payload["channels"]["absence"]["kind"] == "upstream_unavailable"
    assert "不是 0" in payload["channels"]["absence"]["reason"]
    assert payload["people"], "追蹤表讀不到不該帶走地圖本身"


def test_as_of_is_refused_explicitly(tmp_path, monkeypatch, capsys) -> None:
    import webapp.materialize as mat
    from webapp.__main__ import build_parser

    def must_not_run(**_kw):
        raise AssertionError("as-of 視角不該跑物化")

    monkeypatch.setattr(mat, "materialize_discovery_map", must_not_run)
    args = build_parser().parse_args(["materialize", "--discovery-map", "--as-of", "2026-12-01",
                                      "--dir", str(tmp_path / "views"), "--state-dir", str(tmp_path / "state")])
    assert args.func(args) == 1
    assert "INV-6" in capsys.readouterr().err


def test_flag_and_daily_step_carry_the_new_kind() -> None:
    from crons.daily_task import DAILY_STEPS
    from webapp.__main__ import _STATE_FLAGS, build_parser

    assert build_parser().parse_args(["materialize", "--discovery-map"]).discovery_map is True
    assert "discovery_map" in _STATE_FLAGS                       # 只給它不會重跑每一檔單檔
    step = next(s for s in DAILY_STEPS if s.key == "13_materialize")
    assert step.argv[-1] == "--discovery-map", "排在最後：小表讀同一輪 --positions 剛寫的追蹤表"
    assert step.argv.index("--positions") < step.argv.index("--discovery-map")


# ---------------------------------------------------------------------------
# 2. 管道小表
# ---------------------------------------------------------------------------

def _named(lid: str, source: str, company: str, *, first_seen: str, published: str = "2026-08-01T00:00:00Z") -> dict:
    return {"lead_id": lid, "source": source, "first_seen": first_seen, "published_at": published,
            "entities": {"company_ids": [company]}}


def _paper(ticker: str, company: str | None, ret: float | None) -> dict:
    return {"ticker": ticker, "company_id": company, "anchor_date": "2026-10-01", "current_date": "2026-12-11",
            "absolute_return": ret, "peak_return": ret}


RETURNS = {"A1": 0.1, "A2": 0.2, "A3": 0.3, "A4": 0.4, "A5": 0.5, "A6": 1.5}


def _table_fixture():
    leads = {f"x{i}": _named(f"x{i}", "x:alice", f"co:a{i}", first_seen="2026-09-01T00:00:00Z") for i in range(1, 7)}
    # 晚登記、但發布日很早的一手公告：照 first_seen 取最早，X 那一則照樣是「最早提到」（不被舊申報搶走——9D.1 §5 第 2 點）
    leads["m2"] = _named("m2", "mops:2330.TW", "co:a2", first_seen="2026-09-10T00:00:00Z", published="2020-01-01T00:00:00Z")
    leads["e1"] = _named("e1", "edgar:BBB", "co:b1", first_seen="2026-09-02T00:00:00Z")
    paper = [_paper(t, f"co:{t.lower()}", r) for t, r in RETURNS.items()]
    paper += [_paper("B1", "co:b1", 0.0), _paper("ZZZ", "co:nobody", -0.1), _paper("NOID", None, 0.2)]
    positions = {"lanes": {"paper": {"rows": paper}}, "rows": [_paper("A1", "co:a1", 0.1)]}
    return positions, leads


def test_channel_table_groups_by_earliest_first_seen_and_unmatched_comes_first() -> None:
    outcome = _outcome_module()
    positions, leads = _table_fixture()
    table = channel_table(positions, leads, first_named_by=outcome.first_named_by,
                          power_law_aggregate=outcome.power_law_aggregate)
    paper = next(l for l in table["lanes"] if l["lane"] == "paper")
    assert [g["key"] for g in paper["groups"]] == [key for key, _label in CHANNEL_FAMILIES]
    assert paper["groups"][0]["key"] == "unmatched"                 # 對不到印在第一列，不藏在最後
    by = {g["key"]: g for g in paper["groups"]}
    assert sorted(m["ticker"] for m in by["unmatched"]["members"]) == ["NOID", "ZZZ"]
    assert [m["ticker"] for m in by["x"]["members"]] == list(RETURNS)
    assert by["x"]["members"][1]["lead_id"] == "x2"                 # A2 的最早一則是 X，不是發布日更早的 MOPS
    assert by["primary_feed"]["n"] == 1 and by["radar"]["n"] == 0  # 0 也印
    assert sum(g["n"] for g in paper["groups"]) == len(positions["lanes"]["paper"]["rows"])   # 一檔不少（INV-3）
    assert table["date_used"] == "first_seen"


def test_small_groups_print_only_the_count_and_big_ones_copy_the_tracker_function() -> None:
    outcome = _outcome_module()
    positions, leads = _table_fixture()
    table = channel_table(positions, leads, first_named_by=outcome.first_named_by,
                          power_law_aggregate=outcome.power_law_aggregate)
    by = {g["key"]: g for g in next(l for l in table["lanes"] if l["lane"] == "paper")["groups"]}
    assert by["primary_feed"]["insufficient"] is True and by["primary_feed"]["power_law"] is None
    assert by["unmatched"]["n"] == 2 and by["unmatched"]["power_law"] is None
    x = by["x"]
    assert x["measured"] == 6 >= MIN_SAMPLE and x["insufficient"] is False
    rows = [dict(_paper(t, None, r), anchor_date=date(2026, 10, 1), current_date=date(2026, 12, 11))
            for t, r in RETURNS.items()]
    expected = outcome.power_law_aggregate(rows, lane="paper")
    assert x["power_law"] == {k: v for k, v in expected.items() if k != "known_biases"}   # 同一支函式、照抄
    assert x["power_law"]["top_contributor"]["ticker"] == "A6"
    history = next(l for l in table["lanes"] if l["lane"] == "history")
    assert history["n"] == 1 and all(g["power_law"] is None for g in history["groups"])


def test_a_group_with_enough_rows_but_too_few_returns_is_still_insufficient() -> None:
    outcome = _outcome_module()
    leads = {f"x{i}": _named(f"x{i}", "x:alice", f"co:a{i}", first_seen="2026-09-01T00:00:00Z") for i in range(1, 7)}
    paper = [_paper(f"A{i}", f"co:a{i}", None if i > 2 else 0.1) for i in range(1, 7)]
    table = channel_table({"lanes": {"paper": {"rows": paper}}, "rows": []}, leads,
                          first_named_by=outcome.first_named_by, power_law_aggregate=outcome.power_law_aggregate)
    x = next(g for g in table["lanes"][0]["groups"] if g["key"] == "x")
    assert x["n"] == 6 and x["measured"] == 2 and x["insufficient"] is True and x["power_law"] is None


@pytest.mark.parametrize("source,family", [
    ("x:alice", "x"), ("web_radar:new", "radar"), ("edgar:LITE", "primary_feed"), ("mops:3037.TW", "primary_feed"),
    ("mfn:sivers", "primary_feed"), ("directed:deep_dive", "directed"), ("user_shared:qinbafrank", "directed"),
    ("decompose:missing_layer_2026-12-10", "decompose"), ("decompose-800vdc-2026-09-03", "decompose"),
    ("system_decompose", "decompose"), ("graph_walk:no_supplier", "graph_walk"), ("coverage-gap-2026-09-02", "graph_walk"),
    ("yahoo:iqe-l", "other"), ("theme_scan:power", "other"), ("", "other"),
])
def test_channel_family_vocabulary(source, family) -> None:
    assert channel_family(source) == family


def test_materialize_reads_the_positions_artifact_from_the_same_store(tmp_path) -> None:
    rows = [{"lane": "paper", "ticker": "AAA", "company_id": "co:aaa", "anchor_date": "2026-10-05",
             "current_date": "2026-12-11", "absolute_return": 0.1}]
    lanes = {"live": {"n": 0, "rows": [], "empty_text": "還沒有列"}, "paper": {"n": 1, "measured": 1, "rows": rows}}
    payload = write_map_artifact(tmp_path / "state", positions=fake_positions_payload(lanes=lanes))
    assert payload["channels"]["absence"] is None
    paper = next(l for l in payload["channels"]["lanes"] if l["lane"] == "paper")
    assert paper["n"] == 1 and paper["groups"][0]["key"] == "unmatched" and paper["groups"][0]["n"] == 1


# ---------------------------------------------------------------------------
# 3. 心跳段 5 與兩個到期提醒
# ---------------------------------------------------------------------------

def _config(tmp_path, **override) -> Path:
    block = {"claim_ledger_review_on": "2027-02-28", "stance_review_on": "2027-03-31", "stance_min_confirmed": 10,
             "answered": {"claim_ledger_review": None, "stance_review": None}}
    block.update(override)
    path = tmp_path / "daily_routine.json"
    path.write_text(json.dumps({"schema_version": "1", "discovery_map": block}, ensure_ascii=False), encoding="utf-8")
    return path


def test_heartbeat_line_copies_the_artifact_and_reminders_wait_for_their_dates(tmp_path) -> None:
    payload = write_map_artifact(tmp_path / "state")
    config = _config(tmp_path)
    before = hb.discovery_map_line(state_dir=tmp_path / "state", today=date(2027, 2, 27), config_path=config)
    assert before == dm.line(payload)                               # 日期前：只有那一行
    assert "發現地圖：2 人｜指過 1 層" in before and "收掉未證實 0" in before
    after = hb.discovery_map_line(state_dir=tmp_path / "state", today=date(2027, 2, 28), config_path=config)
    assert "**發現地圖滿兩個月，等你看要不要另開主張帳**" in after and "站隊與溫度計" not in after
    late = hb.discovery_map_line(state_dir=tmp_path / "state", today=date(2027, 3, 31), config_path=config)
    assert "站隊與溫度計等你看要不要開（2027-03-31 到了）" in late


def test_stance_reminder_fires_early_when_a_sector_reaches_the_floor_and_stops_once_answered(tmp_path) -> None:
    write_map_artifact(tmp_path / "state")
    early = hb.discovery_map_line(state_dir=tmp_path / "state", today=date(2026, 12, 13),
                                  config_path=_config(tmp_path, stance_min_confirmed=1))
    assert "站隊與溫度計等你看要不要開（被證實的線索滿 1 則的領域：AI 光互連／CPO 1 則）" in early
    answered = _config(tmp_path, stance_min_confirmed=1,
                       answered={"claim_ledger_review": "2027-03-01", "stance_review": "2026-12-20"})
    quiet = hb.discovery_map_line(state_dir=tmp_path / "state", today=date(2027, 4, 1), config_path=answered)
    assert "**" not in quiet                                         # 兩個都回答過：提醒熄（否則它恆亮，L14-4）


def test_ungrouped_is_not_a_sector() -> None:
    payload = {"counts": {"confirmed_leads_by_sector": {dm.UNGROUPED: 50}}}
    settings = {"claim_ledger_review_on": date(2027, 2, 28), "stance_review_on": date(2027, 3, 31),
                "stance_min_confirmed": 10, "answered": {"claim_ledger_review": None, "stance_review": None}}
    assert dm.reminders(payload, settings, today=date(2026, 12, 13)) == []


def test_unreadable_artifact_still_prints_the_reminders_and_a_missing_config_is_loud(tmp_path) -> None:
    line = hb.discovery_map_line(state_dir=tmp_path / "nothing", today=date(2027, 3, 1), config_path=_config(tmp_path))
    assert "upstream_unavailable" in line and "materialize --discovery-map" in line
    assert "發現地圖滿兩個月" in line                                 # 日期那一半不靠 artifact
    bare = tmp_path / "bare.json"
    bare.write_text(json.dumps({"schema_version": "1"}), encoding="utf-8")
    loud = hb.discovery_map_line(state_dir=tmp_path / "nothing", today=date(2027, 3, 1), config_path=bare)
    assert "到期提醒讀不到設定" in loud                                # 提醒不得無聲消失（INV-2）


@pytest.mark.parametrize("override,match", [
    ({"claim_ledger_review_on": "二月底"}, "claim_ledger_review_on"),
    ({"stance_min_confirmed": True}, "stance_min_confirmed"),
    ({"stance_min_confirmed": 0}, "stance_min_confirmed"),
    ({"answered": {"claim_ledger_review": None}}, "answered"),
    ({"answered": {"claim_ledger_review": "昨天", "stance_review": None}}, "answered.claim_ledger_review"),
])
def test_config_errors_fail_closed(tmp_path, override, match) -> None:
    with pytest.raises(ValueError, match=match):
        load_discovery_map(_config(tmp_path, **override))


def test_shipped_config_has_both_reminder_dates() -> None:
    settings = load_discovery_map()
    assert settings["claim_ledger_review_on"] == date(2027, 2, 28)
    assert settings["stance_review_on"] == date(2027, 3, 31) and settings["stance_min_confirmed"] == 10


# ---------------------------------------------------------------------------
# 4. APP
# ---------------------------------------------------------------------------

def test_report_card_carries_the_map_summary_and_only_picks_columns(tmp_path) -> None:
    state = tmp_path / "state"
    payload = write_map_artifact(state, positions=fake_positions_payload())
    body = TestClient(create_app(tmp_path)).get("/api/v1/report-card").json()
    view = body["discovery_map"]
    assert body["absences"]["discovery_map"] is None
    assert view["people"] == payload["people"] and view["labels"] == payload["labels"]
    assert view["channels"] == payload["channels"]
    assert len(view["rows"]) == len(payload["rows"])
    assert "lead_ids" not in view["rows"][0] and "watch_ids" not in view["rows"][0]    # 查核欄留在 artifact
    confirmed = next(r for r in view["rows"] if r["outcome"] == "confirmed")
    assert confirmed["days_early"] == 10 and confirmed["post_layers"] == 1
    # 找帳號現況照抄（測試注入 inputs 時沒有那一塊＝None，畫面那一行不印）；影子區只給每人摘要，逐層留在 artifact
    assert view["scout"] == payload["scout"] and set(view["shadow"]) == {"people", "posts"}


def test_artifact_copies_the_scout_summary_verbatim() -> None:
    scout = {"enabled": True, "shadow_accounts": ["a"], "last_weekly": None, "absence": None,
             "backfill": {"events": 2, "posts": 9, "unjudged": 0, "events_with_early": 1, "accounts_with_early": 1,
                          "early_twice": []}}
    with_scout = build_discovery_map_artifact({"people": [], "rows": [], "counts": {}}, channels={"lanes": [], "absence": None},
                                              scout=scout)
    without = build_discovery_map_artifact({"people": [], "rows": [], "counts": {}}, channels={"lanes": [], "absence": None})
    assert with_scout["scout"] == scout and without["scout"] is None


def test_frontend_people_table_stays_a_table_and_empty_channels_collapse() -> None:
    """2026-12-13 使用者讀完第一版（「太亂看不懂，太多空格，以及展開頁」）：一人一列的小表在手機上不拆成一格一行；
    0 檔的管道併成一句；找帳號現況各一句、舊 artifact 沒有就不印；記帳用語（Path Finder、開獎）不上頁。"""
    source = (ROOT / "webapp" / "static" / "app.js").read_text(encoding="utf-8")

    def fn(name: str) -> str:
        return source.split(f"function {name}(", 1)[1].split("\n}\n", 1)[0]

    assert "stackTable(" not in fn("miniTable") and "'rank compare mini'" in fn("miniTable")
    body = fn("renderDiscoveryMap")
    assert "miniTable(DISCOVERY_HEADS" in body and "rankTable(" not in body
    assert "discoveryScoutLines(map)" in body and "discoveryFirstNamed(people, labels)" in body
    channel = fn("channelTable")
    assert "filter((g) => g.n)" in channel and "還沒有任何一檔的管道" in channel and "rankTable(" not in channel
    scout = fn("discoveryScoutLines")
    assert "if (!scout) return [];" in scout and "不是 0" in scout
    for jargon in ("Path Finder", "開獎："):
        assert jargon not in body and jargon not in fn("discoveryPersonLine"), jargon
    gist = fn("reportCardGist")
    assert ".reduce(" not in gist and ".sort(" not in gist           # 頁首幾句只照抄已經算好的格子
    assert "app.appendChild(reportCardGist(payload, Boolean(glance)));" in fn("renderReportCard")


def test_frontend_block_only_lays_out_and_reads_labels_from_the_artifact() -> None:
    source = (ROOT / "webapp" / "static" / "app.js").read_text(encoding="utf-8")
    body = source.split("function renderDiscoveryMap(map, absence)", 1)[1].split("\n}\n", 1)[0]
    assert "discoveryPersonLine(p, labels)" in body and "channelTable(map.channels" in body
    assert "不是 0" in body                                          # 讀不到不印成空
    assert "discoveryLabel(labels, 'outcomes'" in source             # 開獎字跟著 artifact，前端不另存
    assert "樣本不足" in source and "「最早提到」不等於「因為它才挖」" in source
    assert "sec.id = 'accounts'" in body                             # #/account-scorecard 照樣捲到這一段
