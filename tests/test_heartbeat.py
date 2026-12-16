"""Daily 心跳（`crons/heartbeat.py`）：固定五段、零 LLM、失敗不消失。

**這份測試要驗的不是「正常時輸出好看」，是「壞掉時它還在」**——那正是 D12 拆出心跳的理由：
現行 Daily 由 LLM 組出來，任何一段卡住整份就不會發，而「今天沒事」與「今天沒人看」同形（L13-2）。

所以最重要的兩條是：
- `test_every_source_broken_still_renders_five_sections`：每一個資料源都讀不到，五段仍然全部印出。
- `test_未_triage_必印`：0 也要印——零不是可以省略的意思。
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from alpha.absence import ABSENCE_KINDS  # noqa: E402
from crons import heartbeat as hb  # noqa: E402


@pytest.fixture
def broken_env(tmp_path: Path) -> dict[str, Path]:
    """一個什麼都讀不到的環境：空的 state 目錄、不存在的 leads／thesis 檔。"""
    state = tmp_path / "state"
    state.mkdir()
    return {
        "state_dir": state,
        "leads_path": tmp_path / "does_not_exist_leads.json",
        "thesis_path": tmp_path / "does_not_exist_thesis.json",
    }


def _sections(**kwargs) -> list[hb.Section]:
    return hb.build_heartbeat(now=datetime(2026, 9, 17, 0, 0, tzinfo=timezone.utc), **kwargs)


def test_always_five_sections_in_fixed_order() -> None:
    sections = _sections()
    assert [s.order for s in sections] == [1, 2, 3, 4, 5]
    assert [s.title for s in sections] == list(hb.SECTION_TITLES)


def test_every_source_broken_still_renders_five_sections(broken_env: dict[str, Path]) -> None:
    """**心跳的核心契約**：資料源全滅，五段照印、每段都說得出為什麼。"""
    sections = _sections(**broken_env)
    assert len(sections) == 5
    for section in sections:
        assert section.lines, f"段 {section.order} 印了零行——那等於這一段消失了"
    text = hb.render_markdown(sections)
    for title in hb.SECTION_TITLES:
        assert title in text


def test_broken_sources_declare_absence_kind_not_prose(broken_env: dict[str, Path]) -> None:
    """降級必須帶封閉字彙的 `absence_kind`；呈現層不得靠 parse 理由句去猜（L16）。"""
    sections = _sections(**broken_env)
    text = hb.render_markdown(sections)
    # 段 1／2／4 依賴 state artifact，全部讀不到時必須出現 upstream_unavailable。
    assert "upstream_unavailable" in text
    # 印出來的每一個 kind 都必須在封閉字彙裡（字彙本身由 alpha.absence 保證）。
    printed = {k for k in ABSENCE_KINDS if k in text}
    assert printed, "全滅時一個 absence_kind 都沒印——那就是把缺席壓成了無資料"
    for section in sections:
        if section.absence is not None:
            assert section.absence.kind in ABSENCE_KINDS


def test_absence_kind_outside_vocabulary_is_rejected() -> None:
    """自創第三套缺席字彙會在建構時就炸——不是等到有人讀輸出才發現。"""
    with pytest.raises(Exception):
        hb.Absence("made_up_kind", "隨便寫的")


def test_untriaged_count_is_always_printed_even_when_zero(monkeypatch: pytest.MonkeyPatch) -> None:
    """「未 triage N」必印。0 也印——沒發生與沒看到不得同形（L13）。"""
    from engine_b import queue_segments as qs

    def fake_observe(**_kwargs):
        return {
            "segments": [{"key": "pending_triage", "order": 0, "label": "x", "cost": "research",
                          "consumer": "y", "count": 0, "examples": []}],
            "unmapped": [], "mechanical_total": 0, "research_total": 0, "not_work": {},
        }

    monkeypatch.setattr(qs, "observe", fake_observe)
    section = hb.build_queue()
    assert any("未 triage 0" in line for line in section.lines), section.lines


def test_queue_section_consumes_queue_segments_not_its_own_count(monkeypatch: pytest.MonkeyPatch) -> None:
    """段 3 必須**消費** `queue_segments.observe()`，不得自己數一份（L16）。"""
    from engine_b import queue_segments as qs

    calls: list[dict] = []

    def fake_observe(**kwargs):
        calls.append(kwargs)
        return {
            "segments": [{"key": "pending_triage", "order": 0, "label": "x", "cost": "research",
                          "consumer": "y", "count": 7, "examples": []}],
            "unmapped": [], "mechanical_total": 0, "research_total": 0, "not_work": {},
        }

    monkeypatch.setattr(qs, "observe", fake_observe)
    section = hb.build_queue()
    assert len(calls) == 1, "段 3 沒有呼叫 observe()——它自己數了"
    assert any("未 triage 7" in line for line in section.lines)


def test_pq2_ball_in_user_court_uses_todo_ssot() -> None:
    """「待你決定」的數字必須等於 `engine_b.todo.actionable_items()`，不是另一套推導。
    2026-10-07 起它不含向你要文件（另一區，`document_requests`）。"""
    from engine_b import todo as todo_mod

    pool = todo_mod.load()
    expected = len(todo_mod.actionable_items(pool))
    section = hb.build_queue()
    assert any(f"pq2 待你決定 {expected}" in line for line in section.lines), section.lines


def test_documents_awaiting_user_line_counts_source_trace_review_from_todo_ssot() -> None:
    """「等你提供的文件 N」＝`todo.document_requests()`——向你要文件、還沒提供的那幾筆（Phase 7 failure log #29；
    2026-10-07 使用者：「隔離一區讓我知道 也不要讓我直接 go 提供文件才算 go」）。

    拿不到的來源要開口、不 park；開了口的住這個 kind。數字來自同一個 SSOT，不另外從 lead registry 數
    `trace_requires_user`；已提供文件（dispatch 過）的不再算「等你」。
    """
    from engine_b import todo as todo_mod

    pool = todo_mod.load()
    expected = len(todo_mod.document_requests(pool))
    section = hb.build_queue()
    assert any(f"等你提供的文件 {expected}" in line for line in section.lines), section.lines
    assert "pq2.source_trace_review" in hb.SNAPSHOT_KEYS


def test_document_requests_are_their_own_block_and_not_in_the_go_batch() -> None:
    """文件要求逐筆列在自己那一區、寫明「提供文件才算 go」；不出現在「待你決定」的 go 行裡。"""
    from engine_b import todo as todo_mod

    asking = [{"n": 724, "type": "source_trace_review", "title": "向你要文件：全新光電券商報告"}]
    lines = hb._document_request_lines(asking, todo_mod=todo_mod)
    assert lines[0].strip() == "未標管道 1：[724] 全新光電券商報告"       # 2026-10-30：先按管道一行一組（沒標的歸未標管道）
    assert lines[1].strip().startswith("[724] 全新光電券商報告")
    assert "go" in lines[-1] and "drop" in lines[-1] and "入圖" in lines[-1]
    decisions = hb._pq2_item_lines([{"n": 715, "type": "ra_admission", "title": "InP 磊晶片層建層"}], todo_mod=todo_mod)
    assert not any("724" in line for line in decisions)


def test_missing_artifacts_say_which_kind_of_missing(broken_env: dict[str, Path]) -> None:
    """讀不到 artifact 時，每一行都要說**是哪一種讀不到**，並給出讓它回來的指令。

    ⚠ 本測試 2026-09-18 改寫：原本驗的是「還沒建的格子要指到某個 Phase」，而第 4 段
    那兩格（D15 power-law 三量、D2 歸零旗標與 alpha 全歸零）當天都已交付——
    **繼續要求它印 `capability_absent` 等於要求它說謊**。現在驗的是同一條判準的另一半：
    「今天沒事」與「讀不到」不得同形（AGENTS：缺席不得被壓成一句「無資料」）。
    """
    section = hb.build_positions(state_dir=broken_env["state_dir"])
    text = "\n".join(section.lines)
    assert "upstream_unavailable" in text
    assert "python -m webapp materialize" in text                  # 說得出怎麼讓它回來
    assert "capability_absent" not in text, "已交付的能力不得被宣告成『還沒建』"


def test_scorecard_section_prints_the_discovery_map_line_and_keeps_document_request_score(tmp_path) -> None:
    """段 5：文件請求計分照留；2026-12-12（Phase 9D Step 9D.3）舊計分表的退役說明換成發現地圖那一行。
    artifact 讀不到時那一行說讀不到、給出讓它回來的指令（不印成 0 人 0 層）。"""
    card = hb.build_scorecard(state_dir=tmp_path)
    assert card.absence is None
    text = "\n".join(card.lines)
    assert "文件請求計分" in text
    assert "發現地圖：" in text and "upstream_unavailable" in text and "materialize --discovery-map" in text
    assert "0 人" not in text
    assert "materialize --scorecard" not in text and "Phase 9D 主張對帳本接手" not in text


def test_main_always_exits_zero_even_when_everything_is_broken(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """心跳的失敗模式是「印出降級行」，不是「不發」——所以 exit code 永遠 0。"""
    def exploding(**_kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(hb, "build_freshness", exploding)
    monkeypatch.setattr(hb, "build_changes", exploding)
    monkeypatch.setattr(hb, "build_queue", lambda **_kw: exploding())   # 2026-09-17：build_queue 也吃 state_dir 了
    monkeypatch.setattr(hb, "build_positions", exploding)
    assert hb.main([]) == 0
    out = capsys.readouterr().out
    for title in hb.SECTION_TITLES:
        assert title in out
    # ⚠ 非空泛：四段真的都爆了才算驗到——只檢查標題存在的話，monkeypatch 沒生效也會綠。
    assert out.count("RuntimeError: boom") == 4, out


def test_json_format_is_machine_readable(capsys: pytest.CaptureFixture[str]) -> None:
    assert hb.main(["--format", "json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert [s["order"] for s in payload["sections"]] == [1, 2, 3, 4, 5]


def test_out_file_is_utf8(tmp_path: Path) -> None:
    """Windows PowerShell 5.1 的管線預設 ASCII，所以心跳自己寫檔、由 publisher 帶 --brief-file。"""
    target = tmp_path / "heartbeat.md"
    assert hb.main(["--out", str(target)]) == 0
    text = target.read_text(encoding="utf-8")
    assert "心跳" in text


def test_heartbeat_does_not_import_any_llm_or_network_surface() -> None:
    """零 LLM、零網路是契約不是慣例：原始碼裡不得出現這些 import。"""
    source = (ROOT / "crons" / "heartbeat.py").read_text(encoding="utf-8")
    for forbidden in ("import requests", "import httpx", "from openai", "import anthropic",
                      "urllib.request", "notifications.publisher", "neo4j"):
        assert forbidden not in source, forbidden


def test_unread_segment_is_not_counted_as_zero(monkeypatch: pytest.MonkeyPatch) -> None:
    """`None`＝本次沒讀到那個 authority，**不是 0**——加成 0 會讓兩件事同形（INV-3）。"""
    from engine_b import queue_segments as qs

    def fake_observe(**_kwargs):
        return {
            "segments": [
                {"key": "pending_triage", "order": 0, "label": "x", "cost": "research",
                 "consumer": "y", "count": 3, "examples": []},
                {"key": "triaged_go_leads", "order": 4, "label": "x", "cost": "research",
                 "consumer": "y", "count": None, "examples": []},
            ],
            "unmapped": [], "mechanical_total": 0, "research_total": 0, "not_work": {},
        }

    monkeypatch.setattr(qs, "observe", fake_observe)
    section = hb.build_queue()
    text = "\n".join(section.lines)
    assert "未讀到" in text and "triaged_go_leads" in text, text


def test_one_broken_item_does_not_take_out_its_neighbours(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """段 1 裡三件事互不相干：APP 盤點壞掉時，harvest 與行情那兩行仍然要在。"""
    def boom(**_kwargs):
        raise RuntimeError("app scan failed")

    monkeypatch.setattr(hb, "_app_freshness_line", boom)
    section = hb.build_freshness(
        now=datetime(2026, 9, 17, tzinfo=timezone.utc),
        state_dir=None,
        leads_path=ROOT / "library" / "leads" / "pending_leads.json",
    )
    text = "\n".join(section.lines)
    assert "harvest 來源" in text, "APP 那一格壞掉把 harvest 一起帶走了"
    assert "行情" in text
    assert "upstream_unavailable" in text


def test_one_broken_state_artifact_does_not_take_out_the_rest_of_section_four(
        broken_env: dict[str, Path]) -> None:
    """一份 artifact 讀不到時，它自己宣告缺席，**不把整段帶走**。

    ⚠ 2026-09-22（Step 0a.2）：原本的主詞是「賭注帳」（讀籃子 artifact），籃子退役後
    改用仍在消費的 positions／beta 當主詞。守的判準一字未改：缺席要具名、後面的格子還在。
    """
    section = hb.build_positions(state_dir=broken_env["state_dir"])
    text = "\n".join(section.lines)
    assert "追蹤表：" in text and any(k in text for k in ABSENCE_KINDS)
    assert "結構表" in text or "需求錨集中度" in text, "後面的格子還在"


def test_retired_panels_declare_an_absence_instead_of_disappearing(tmp_path: Path) -> None:
    """Step 0a.2：拿掉的內容換成**明示缺席**，不是整段消失（INV-3、L14）。

    這一條是「停跑真的生效了」的可證偽斷言：段 2 與段 4 各有一行指名候選狀態板還沒落地，
    段 4 另有一行指名歸零旗標的彙總停在哪裡、逐檔的燈沒停。少任何一行都會紅。

    ⚠ 2026-09-29（Phase 3 Step 3.6）：候選板落地，三行缺席宣告改讀 `candidates` artifact。這條守的判準不變——
    artifact 讀不到時仍是**具名缺席**（`upstream_unavailable`）而不是整行消失；讀得到時每一組都印，**0 也印**。
    「賭注帳／量的候選／要幾倍」那一行隨三個退役機制一起刪除（不是換措辭）。
    """
    from webapp.store import StateArtifactStore

    from test_webapp_candidates import fake_candidates_payload

    state_dir = tmp_path / "state"
    state_dir.mkdir()
    now = datetime(2026, 9, 29, tzinfo=timezone.utc)
    changes = "\n".join(hb.build_changes(now=now, state_dir=state_dir, thesis_path=tmp_path / "nope.json").lines)
    positions = "\n".join(hb.build_positions(state_dir=state_dir).lines)
    assert "候選板：candidates artifact 讀不到" in changes and "（upstream_unavailable）" in changes, changes
    assert "三題：candidates artifact 讀不到" in changes, changes
    assert "歸零旗標彙總：" in positions and "逐檔那盞燈仍在個股頁" in positions, positions
    assert "賭注帳" not in positions and "要幾倍" not in positions
    # 目標價那一行真的不見了（退役的是機制，不是只換了措辭）。
    assert "現價已高於目標價" not in changes

    StateArtifactStore(state_dir).write(fake_candidates_payload())
    changes = "\n".join(hb.build_changes(now=now, state_dir=state_dir, thesis_path=tmp_path / "nope.json").lines)
    positions = "\n".join(hb.build_positions(state_dir=state_dir).lines)
    # 2026-11-03（第 18＋16 條）：四個候選狀態——fake 的那一列是舊的等回落，讀成可開
    # 修訂 A10：多「不可開」——fake 是現行形狀的板（gate_blocked 0），0 也印；舊板那一半未算的寫法在 test_start_gate_a10
    assert ("候選：可開 1（最老 0 天）｜不可開 0｜缺 X 0｜不要 0｜已持有 0" in changes
            and "等回落" not in changes), changes
    # 2026-10-22：「無敘事」拆開——沒有邊緣判定的兩列算「量不到卻沒敘事」（待做，⑤ 也有），不是非倍率
    assert "量不到卻沒敘事 2" in changes and "持股解析不到 1（使用者決定不研究 0）：7803.T" in changes
    # 修訂 A9（2026-12-09 舊尺全拆）：已定價改數板上各列的三條線卡；fake 那一列沒帶 priced_in_card＝這一輪沒載入（不是「沒有卡」）
    assert ("三題（3 檔）：已定價看三條線卡——板上 1 列有卡 0（② 算得出來 0）／還沒有卡 0／沒載入 1"
            "｜出現在數字裡 有值 2／缺席 1") in changes and "已定價①" not in changes and "不是結論" in changes
    # 盞數與有紅燈的檔分開、灰依 kind 分——灰不是綠（ARCHITECTURE §4.1 段 4）
    assert ("歸零旗標 3 檔 × 4 盞：紅 1｜黃 4｜綠 3｜**灰（沒量到）4**（insufficient_evidence 1、not_yet_recorded 3）"
            "——⚠ 灰不是綠；有紅燈 1 檔：COHR") in positions, positions


def test_candidate_lines_say_held_is_unverified_when_the_sheet_was_unreadable(tmp_path: Path) -> None:
    """持股讀不到＝已持有判定暫停：印「未驗」與理由，不得印 0（3.6 審查 c19）。"""
    from webapp.materialize import build_candidates_artifact
    from webapp.store import StateArtifactStore

    from test_webapp_candidates import fake_candidates_payload

    payload = fake_candidates_payload()
    board = {k: payload[k] for k in ("groups", "side_groups", "oldest_stall_days", "narrative_rewrite", "ledger",
                                     "rollup", "universe", "today")}
    board["counts"] = dict(payload["counts"], held=None)
    board["holdings"] = {"status": "upstream_unavailable", "reason": "持股未讀到，已持有判定暫停（HttpError）",
                         "unresolved": [], "beta_excluded": 0, "zero_shares": 0}
    StateArtifactStore(tmp_path).write(build_candidates_artifact(board))
    lines = hb._candidate_lines(tmp_path)
    assert "已持有 未驗（持股未讀到）" in lines[0] and "｜已持有 0" not in lines[0]
    assert any("持股未讀到，已持有判定暫停（upstream_unavailable）" in line for line in lines)


def test_edge_unmeasurable_counts_tagged_rows_and_prints_the_held_back_open_apart(tmp_path: Path) -> None:
    """2026-10-30：邊緣無法量是列上的標記、不是分組——「邊緣無法量 N」數照敘事分組而帶標記的列，加上附組裡宣告可開、
    不放行的列；附組另印（短版不是 0 才印）。10-30 之前的 artifact（附組裝全部、宣告缺 X）數出來一樣，也不會被讀成可開。"""
    from crons import daily_brief
    from webapp.materialize import build_candidates_artifact
    from webapp.store import StateArtifactStore

    from test_webapp_candidates import _ROW, fake_candidates_payload

    unmeasured = {"state": "unmeasurable", "label": "邊緣無法量", "reasons": ["coverage_unavailable"]}
    tagged = {**_ROW, "ticker": "3163.TWO", "declared": "missing", "derived": "missing", "group": "missing",
              "edge": unmeasured, "edge_note": "邊緣無法量：缺分析師家數"}
    held_back = {**tagged, "ticker": "ZZZ", "declared": "open", "derived": "edge_unmeasurable", "group": None,
                 "side": "edge_unmeasurable"}
    payload = fake_candidates_payload()
    board = {k: payload[k] for k in ("groups", "side_groups", "oldest_stall_days", "narrative_rewrite", "ledger",
                                     "rollup", "universe", "today", "holdings")}
    board["groups"] = {**payload["groups"], "missing": [tagged]}
    board["side_groups"] = {**payload["side_groups"], "edge_unmeasurable": [held_back]}
    board["counts"] = dict(payload["counts"], missing=1, edge_unmeasurable=1)
    c = hb.candidate_counts(board)
    assert (c["missing"], c["edge_unmeasurable"], c["open_unmeasurable"]) == (1, 2, 1)
    StateArtifactStore(tmp_path).write(build_candidates_artifact(board))
    assert "｜邊緣無法量 2（其中宣告可開、不放行 1）" in hb._candidate_lines(tmp_path)[0]
    cover = daily_brief.candidate_short_lines(tmp_path)[1]
    assert cover.startswith("- 覆蓋：邊緣無法量 2｜") and "｜可開但邊緣無法量 1" in cover

    old = dict(board, groups=payload["groups"],
               side_groups={**payload["side_groups"], "edge_unmeasurable": [{**tagged, "derived": "edge_unmeasurable",
                                                                            "group": None, "side": "edge_unmeasurable"}]},
               counts=dict(payload["counts"], edge_unmeasurable=1))
    c_old = hb.candidate_counts(old)
    assert (c_old["edge_unmeasurable"], c_old["open_unmeasurable"]) == (1, 0)
    StateArtifactStore(tmp_path).write(build_candidates_artifact(old))
    assert "可開但邊緣無法量" not in daily_brief.candidate_short_lines(tmp_path)[1]


def test_snapshot_keeps_the_unmeasurable_key_meaning_across_the_regroup(tmp_path: Path) -> None:
    """2026-10-30 改分組那天：舊鍵 `candidate.edge_unmeasurable` 照舊數全部量不到的檔——較昨不得印出假的「1→0」；
    附組（宣告可開、不放行）換新鍵、首日起比對。"""
    from datetime import date

    from webapp.materialize import build_candidates_artifact
    from webapp.store import StateArtifactStore

    from test_webapp_candidates import _ROW, fake_candidates_payload

    unmeasured = {"state": "unmeasurable", "label": "邊緣無法量", "reasons": ["coverage_unavailable"]}
    row = {**_ROW, "ticker": "3163.TWO", "declared": "missing", "edge": unmeasured}
    payload = fake_candidates_payload()
    board = {k: payload[k] for k in ("groups", "side_groups", "oldest_stall_days", "narrative_rewrite", "ledger",
                                     "rollup", "universe", "today", "holdings")}
    old = dict(board, side_groups={**payload["side_groups"], "edge_unmeasurable": [
        {**row, "derived": "edge_unmeasurable", "group": None, "side": "edge_unmeasurable"}]},
        counts=dict(payload["counts"], edge_unmeasurable=1))
    new = dict(board, groups={**payload["groups"], "missing": [
        {**row, "derived": "missing", "group": "missing", "edge_note": "邊緣無法量：缺分析師家數"}]},
        counts=dict(payload["counts"], missing=1))

    def snap(b: dict) -> dict:
        StateArtifactStore(tmp_path).write(build_candidates_artifact(b))
        return hb.collect_snapshot(now=datetime(2026, 10, 30, tzinfo=timezone.utc), state_dir=tmp_path,
                                   leads_path=tmp_path / "nope.json", thesis_path=tmp_path / "nope2.json",
                                   run_record_path=None, capture_dir=None)

    yesterday, today = snap(old), snap(new)
    assert (yesterday["candidate.edge_unmeasurable"], today["candidate.edge_unmeasurable"]) == (1, 1)
    assert (yesterday["candidate.open_unmeasurable"], today["candidate.open_unmeasurable"]) == (0, 0)
    yesterday.pop("candidate.open_unmeasurable")                  # 10-30 之前的快照沒有這個鍵
    line = hb.snapshot_diff_lines(today, yesterday, previous_date="2026-10-29", today=date(2026, 10, 30))[0]
    assert "邊緣無法量 1→" not in line and "候選 缺 X 0→1" in line, line
    assert "首日 1 項（今天起比對：候選 可開但邊緣無法量）" in line, line


@pytest.mark.parametrize("holdings, expected", [
    ({"unresolved": [], "ignored": [], "ignored_problem": None}, "持股解析不到 0（使用者決定不研究 0）"),
    ({"unresolved": [], "ignored": [{"sheet_ticker": "7803.T", "reason": "不研究", "decided_at": "2026-07-29"}],
      "ignored_problem": None}, "持股解析不到 0（使用者決定不研究 1）"),
    ({"unresolved": ["7803.T"]}, "持股解析不到 1（使用者決定不研究 未讀到）：7803.T"),     # 舊 artifact 沒有這一欄
    ({"unresolved": ["7803.T"], "ignored": [], "ignored_problem": "holdings_coverage.json 第 1 筆缺 reason"},
     "｜不研究名單讀不到（holdings_coverage.json 第 1 筆缺 reason）——全部照列解析不到"),
])
def test_holdings_line_is_a_standing_counter_that_separates_user_ignored(tmp_path: Path, holdings, expected) -> None:
    """Phase 4 Step 4.7b：「持股解析不到 N（使用者決定不研究 M）」是常駐計數器——0 也印；沒有那一欄印「未讀到」不壓成 0。"""
    from webapp.store import StateArtifactStore

    from test_webapp_candidates import fake_candidates_payload

    StateArtifactStore(tmp_path).write(fake_candidates_payload(
        {"status": "ok", "reason": None, "beta_excluded": 3, "zero_shares": 0, **holdings}))
    assert any(expected in line for line in hb._candidate_lines(tmp_path)), hb._candidate_lines(tmp_path)


def test_snapshot_candidate_keys_are_read_from_the_artifact(tmp_path: Path) -> None:
    """較昨 diff 的 `candidate.*` 真的由 artifact 填值（3.6 審查 c20）；已持有未驗是 None，不是 0。"""
    from webapp.store import StateArtifactStore

    from test_webapp_candidates import fake_candidates_payload

    StateArtifactStore(tmp_path).write(fake_candidates_payload())
    values = hb.collect_snapshot(now=datetime(2026, 9, 29, tzinfo=timezone.utc), state_dir=tmp_path,
                                 leads_path=tmp_path / "nope.json", thesis_path=tmp_path / "nope2.json",
                                 run_record_path=None, capture_dir=None)
    assert values["candidate.open"] == 1 and values["candidate.missing"] == 0 and "candidate.priced_wait" not in values
    assert values["candidate.no_narrative"] == 2
    empty = hb.collect_snapshot(now=datetime(2026, 9, 29, tzinfo=timezone.utc), state_dir=tmp_path / "none",
                                leads_path=tmp_path / "nope.json", thesis_path=tmp_path / "nope2.json",
                                run_record_path=None, capture_dir=None)
    assert all(empty[k] is None for k in empty if k.startswith("candidate."))   # 讀不到＝沒讀到，不是 0


def test_queue_section_keeps_backfill_out_of_session_started_leads(monkeypatch: pytest.MonkeyPatch) -> None:
    """9E.1 第 9 點：研究輪替 daily 補分的 lead 是 daily 進來的，不算「互動起的研究 lead」，另列一個數（L12）。"""
    from engine_b import queue_segments as qs

    real_observe = qs.observe

    def fake(**kwargs):
        out = real_observe(**{**kwargs, "leads": {}, "watches": [], "todo_items": []})
        return {**out, "triaged_go_by_classifier": {"interactive:graph_walk": 2, "interactive:backfill": 3,
                                                    "triage_semantic_v1": 5}}

    monkeypatch.setattr(qs, "observe", fake)
    line = next(text for text in hb.build_queue().lines if text.startswith("pq1 可做"))
    assert "其中互動起的研究 lead 2｜研究輪補分的 3" in line, line


def test_queue_section_injects_link_breaks_and_prints_the_rewrite_count(monkeypatch: pytest.MonkeyPatch) -> None:
    """段 3：連結斷了由 `link_breaks` 注入 observe，「敘事該重寫 N（其中連結斷 M）」**0 也印**（3.6 審查 c12／s2）。"""
    import engine_b.disproof as disproof
    from engine_b import queue_segments as qs

    from test_candidates import LINK, _brief

    calls: list[dict] = []
    real_observe = qs.observe

    def spy(**kwargs):
        calls.append(kwargs)
        return real_observe(**{**kwargs, "leads": {}, "watches": [], "todo_items": []})

    monkeypatch.setattr(disproof, "current_briefs", lambda: [_brief(disproof=[LINK])])
    monkeypatch.setattr(qs, "observe", spy)
    section = hb.build_queue()
    assert [b["link_source_ref"] for b in calls[0]["narrative_link_breaks"]] == [LINK["link_source_ref"]]
    # 這一行只數 watch 與連結斷——要標出它是子集，全部原因住 ⑤（同名兩個數，L12）
    assert any(line.startswith("敘事該重寫 1（其中連結斷 1；只數 watch 與連結斷，全部原因看 ⑤）")
               for line in section.lines), section.lines
    monkeypatch.setattr(disproof, "current_briefs", lambda: [])
    assert any(line.startswith("敘事該重寫 0（其中連結斷 0；") for line in hb.build_queue().lines)


def test_unreadable_leads_file_is_not_the_same_as_an_empty_log(broken_env: dict[str, Path]) -> None:
    """「leads 檔讀不到」與「harvest 從來沒跑過」是兩件事（L12）——後者代表管線壞了。"""
    section = hb.build_freshness(now=datetime(2026, 9, 17, tzinfo=timezone.utc),
                                 state_dir=broken_env["state_dir"],
                                 leads_path=broken_env["leads_path"])
    text = "\n".join(section.lines)
    assert "讀不到" in text and "upstream_unavailable" in text
    assert "harvest_log 為空" not in text, "讀不到被冒充成「真的沒有紀錄」"
    assert "行情" in text, "harvest 那一格壞掉不該把行情帶走"


# ---------------------------------------------------------------------------
# 時區：心跳整份是本地時區，authority 的時戳是 UTC（2026-09-17）
# ---------------------------------------------------------------------------

def test_harvest_stamp_is_rendered_in_local_time() -> None:
    """log 存 UTC，心跳印本地——同一份文件混兩個時區會被讀成「昨天沒跑」（2026-09-17 實測）。"""
    utc_stamp = "2026-09-16T21:33:42.544544+00:00"
    shown = hb._local_stamp(utc_stamp)
    expected = datetime.fromisoformat(utc_stamp).astimezone().strftime("%Y-%m-%d %H:%M")
    assert shown == expected
    assert shown != utc_stamp[:16], "直接截 ISO 字串＝印 UTC"
    assert hb._local_stamp("不是時戳") == "不是時戳", "壞資料不得讓整段消失（INV-3）"


def test_app_freshness_today_is_the_local_today(tmp_path: Path) -> None:
    """「今天已 materialize」的今天＝**本地**今天。

    心跳 07:00 台北跑時 UTC 還停在昨天 23:00；用 UTC 判會把「昨天下午做的」算成今天的，
    於是 daily 死掉也看不出來——成功與失敗在同一個訊號上同形（L13-2）。
    ⚠ 在 UTC±0 的機器上兩種實作等價，這條會退化成不鑑別（本機是 Asia/Taipei）。
    """
    from webapp.store import StateArtifactStore

    state_dir = tmp_path / "state"
    state_dir.mkdir()
    yesterday_pm = datetime(2026, 9, 17, 14, 44).astimezone()   # naive → 本地時區
    # ⚠ 2026-09-22（Step 0a.2）：原本借籃子 artifact 當道具，籃子 kind 退役後改用 ranking；
    # 2026-09-23（Step 0b.3）ranking → structure_table。**本條測的是「今天」是哪個時區的今天，與是哪一種 artifact 無關。**
    # 手搭一份最小但形狀正確的 artifact（`content_digest` 由 canonical_digest 算，不然 store 讀回來會 fail closed）。
    from webapp.contracts import STATE_SCHEMA_VERSIONS, canonical_digest

    payload = {
        "schema_version": STATE_SCHEMA_VERSIONS["structure_table"], "kind": "structure_table",
        "generated_at": yesterday_pm.isoformat(), "as_of": None,
        "point_in_time": {"as_of": None, "mode": "current"},
        "authority": {"source": "test"}, "freshness_identity": "test",
        "materializer": {"version": "test"}, "rows": [],
    }
    payload["content_digest"] = canonical_digest(payload)
    StateArtifactStore(state_dir).write(payload)

    line = hb._app_freshness_line(now=datetime(2026, 9, 18, 7, 0).astimezone(), state_dir=state_dir)
    assert "今天已 materialize 0 份" in line, line
    assert "不是今天的 1 份" in line, line


# ---------------------------------------------------------------------------
# 無人值守進入點：`crons/heartbeat_task.py` 已於 Phase 1 Step 1.2b 刪除；它的五條測試
# （入口是 .py、dry-run 不發送、發送失敗不阻斷、沒產出要說、只有一個出口）改主詞搬到
# `tests/test_daily_task.py` 的「無人值守入口」節。
# ---------------------------------------------------------------------------

def test_queue_section_surfaces_waits_without_an_expiry() -> None:
    """心跳第 3 段必須把「沒有到期的等待」印出來（ROADMAP Phase 6，使用者核准 A）。

    原提案是「parked 超過 60 天自動 expired」，實測推翻——479 筆 parked 裡 413 筆是
    terminal trace_status（**那是歸檔不是等待**），真正沒有任何機制會回來的只有個位數。
    所以落點不是新增一個 lead 狀態，是讓黑洞變成**會自己出現的計數器**（L14：真正的防呆
    是常駐計數器，不是要人讀的段落）。
    """
    section = hb.build_queue()
    text = "\n".join(section.lines)

    assert "無到期的等待" in text, "這個計數器必須每天出現，0 也要印"


def test_fx_staleness_is_a_standing_counter_and_reuses_the_single_tolerance() -> None:
    """跨幣別標的會在 FX 觀測過窗那天安靜地失去隱含報酬——這件事必須每天自己說話。

    2026-09-19 實測：四筆 `fx_rate` 觀測全是 09-11 手抄的，到 09-19 已過期 8 天，
    而 6680.HK／HEXA-B.ST／XFAB.PA／XPEV 的首屏就這樣退回 `inputs_incompatible`，
    **沒有任何地方印出原因**。心跳這行不修它（補觀測是寫 append-only authority），
    只讓它現形（L18-5：偵測器的用途是自動生出那個問句）。
    """
    from datetime import datetime, timezone

    from alpha.fx import FX_AS_OF_TOLERANCE_DAYS

    import sqlite3

    # 不開正式財務庫，不依賴機器剛好有 FX 帳。空白工作樹同樣要能驗兩種結果。
    conn = sqlite3.connect(":memory:")
    try:
        conn.execute("CREATE TABLE manual_observations (ticker TEXT, as_of TEXT, field_name TEXT)")
        conn.execute("INSERT INTO manual_observations VALUES ('test', '2020-01-01', 'fx_rate')")
        line = hb._fx_freshness_line(now=datetime(2026, 1, 1, tzinfo=timezone.utc), conn=conn)
        assert "已過窗" in line
        conn.execute("UPDATE manual_observations SET as_of = '2026-01-01'")
        line = hb._fx_freshness_line(now=datetime(2026, 1, 1, tzinfo=timezone.utc), conn=conn)
        assert "全部在窗內" in line
    finally:
        conn.close()
    assert line.startswith("FX 觀測")
    # 容忍窗只有一份 SSOT——這行必須印出 alpha/fx.py 的那個值，不得自己寫一個
    assert f"±{FX_AS_OF_TOLERANCE_DAYS} 天" in line
    # 過窗與在窗內是兩句不同的話，不得都印成「有 N 筆」
    assert ("已過窗" in line) or ("全部在窗內" in line)


def test_fx_line_failure_does_not_take_out_the_rest_of_section_one(
    monkeypatch: pytest.MonkeyPatch, broken_env: dict[str, Path],
) -> None:
    """同段裡的幾件事互不相干，FX 那格壞掉不得把 harvest 與行情一起帶走。"""
    def _boom(**_kw):
        raise RuntimeError("engine c down")

    monkeypatch.setattr(hb, "_fx_freshness_line", _boom)
    section = hb.build_freshness(now=datetime.now(timezone.utc),
                                 state_dir=broken_env["state_dir"], leads_path=broken_env["leads_path"])
    text = "\n".join(section.lines)
    assert "FX 觀測" in text and "upstream_unavailable" in text
    assert len(section.lines) > 1, text


# ---------------------------------------------------------------------------
# Phase 1 Step 1.2a：段 1 讀 daily 執行紀錄、harvest 過期、段 3 分類層
# ---------------------------------------------------------------------------

def _record(tmp_path: Path, **overrides) -> Path:
    record = {
        "run_id": "abcdef1234567890", "status": "completed", "pre_loop_error": None,
        "writer_lock": {"acquired": True}, "dirty_paths": [],
        "schedule_check": {"status": "match", "expected": {"time": "05:30", "execution_time_limit_minutes": 180}},
        "steps": [
            {"key": "01_harvest", "status": "failed", "exit": 1},
            {"key": "02_engine_c_etl", "status": "ok", "exit": 0},
            {"key": "07a_triage_propose", "status": "skipped", "reason": "executor=none"},
            {"key": "07b_triage_apply", "status": "skipped", "reason": "executor=none"},
        ],
    }
    record.update(overrides)
    path = tmp_path / "daily_run.json"
    path.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
    return path


def test_section_one_lists_failed_daily_steps_and_the_schedule_check(tmp_path: Path) -> None:
    lines = hb._daily_run_lines(now=datetime.now(timezone.utc), record_path=_record(tmp_path))
    assert "失敗 1" in lines[0] and "01_harvest（failed，exit 1）" in lines[0]
    assert "executor=none 2" in lines[0]
    assert any("排程設定與 config 一致" in line for line in lines)


@pytest.mark.parametrize("check, expected", [
    ({"status": "mismatch", "diffs": ["time"], "actual": {"time": "06:30"},
      "fix": "python scripts/register_daily_task.py --apply"}, "排程設定與 config 不一致"),
    ({"status": "unknown", "reason": "schtasks 查不到這個工作"}, "排程設定讀不到（unknown）"),
])
def test_schedule_mismatch_and_unknown_are_never_silent(tmp_path: Path, check, expected) -> None:
    lines = hb._daily_run_lines(now=datetime.now(timezone.utc), record_path=_record(tmp_path, schedule_check=check))
    assert any(expected in line for line in lines), lines


def test_missing_run_record_is_said_out_loud(tmp_path: Path) -> None:
    lines = hb._daily_run_lines(now=datetime.now(timezone.utc), record_path=tmp_path / "nope.json")
    assert lines and "今天沒有 daily 執行紀錄" in lines[0]


def test_lock_and_pre_loop_problems_are_printed(tmp_path: Path) -> None:
    path = _record(tmp_path, pre_loop_error="ValueError: x",
                   writer_lock={"acquired": False, "reason": "writer lock 由 'interactive' 持有中"},
                   dirty_paths=[" M a.py"])
    text = "\n".join(hb._daily_run_lines(now=datetime.now(timezone.utc), record_path=path))
    assert "進步驟迴圈前就失敗" in text and "沒拿到 writer lock" in text and "工作區不乾淨" in text


def test_harvest_staleness_uses_the_config_threshold(monkeypatch: pytest.MonkeyPatch) -> None:
    now = datetime(2026, 9, 24, 7, 0, tzinfo=timezone.utc)
    monkeypatch.setattr(hb, "_harvest_stale_hours", lambda: 30.0)
    assert hb._harvest_staleness("2026-09-23T21:00:00+00:00", now=now) is None
    stale = hb._harvest_staleness("2026-09-22T00:00:00+00:00", now=now)
    assert stale and "55 小時沒跑" in stale


def test_the_always_true_zero_sentence_is_gone() -> None:
    """「零＝真的沒有，不是沒跑」在 harvest 停跑時每天都是假的（2026-09-22 起，L13 同形）。"""
    source = (ROOT / "crons" / "heartbeat.py").read_text(encoding="utf-8")
    assert '"｜新 harvest lead 需要分流（零＝真的沒有，不是沒跑）"' not in source
    assert "0 不代表沒有新文件" in source


def test_classification_line_reports_this_run_and_the_last_success(tmp_path: Path) -> None:
    now = datetime(2026, 9, 24, 7, 0, tzinfo=timezone.utc)
    leads = {"L1": {"triage": {"decided_at": "2026-09-22T00:00:00+00:00"}}, "L2": {}}
    line = hb._classification_line(leads=leads, now=now, record_path=_record(tmp_path))
    assert line.startswith("分類層：本輪沒跑（executor=none）") and "上次成功" in line and "（2 天前）" in line
    # harvest 的機械 FILTER 每天都寫 triage 時間——不得被當成「分類層上次成功」（L12）
    mechanical = {**leads, "L3": {"triage": {"decided_at": "2026-09-24T06:00:00+00:00",
                                             "decided_by": "harvest:auto_no_go_forms"}}}
    assert "（2 天前）" in hb._classification_line(leads=mechanical, now=now, record_path=_record(tmp_path))
    # 追源重排把 receipt 改寫成今天——也不是分類層跑過
    requeued = {**leads, "L4": {"triage": {"decided_at": "2026-09-24T06:00:00+00:00"},
                                "refs": {"trace_requeued_at": "2026-09-24T06:00:00+00:00"}}}
    assert "（2 天前）" in hb._classification_line(leads=requeued, now=now, record_path=_record(tmp_path))
    missing = hb._classification_line(leads={}, now=now, record_path=tmp_path / "nope.json")
    assert "今天沒有 daily 執行紀錄" in missing and "沒有任何 triage 紀錄" in missing
    # 互動 session 從走圖起研究、自己 triage 的 lead（Phase 4 Step 4.5b）——不是分類層跑過，另計
    walked = {**leads, "L5": {"triage": {"decided_at": "2026-09-24T06:00:00+00:00",
                                         "classification": {"classified_by": "interactive:graph_walk"}}}}
    line = hb._classification_line(leads=walked, now=now, record_path=_record(tmp_path))
    assert "（2 天前）" in line and "互動 triage 1 則（其中研究輪替 daily 補分 0；都不算分類層）" in line
    # 點名起的互動研究（Phase 5 Step 5.1，#34）同樣不是分類層跑過
    directed = {**walked, "L6": {"triage": {"decided_at": "2026-09-30T06:00:00+00:00",
                                            "classification": {"classified_by": "interactive:directed"}}}}
    line = hb._classification_line(leads=directed, now=now, record_path=_record(tmp_path))
    assert "（2 天前）" in line and "互動 triage 2 則（其中研究輪替 daily 補分 0；都不算分類層）" in line
    # 研究輪替 daily 補分（9E.1 第 9 點）：不算分類層跑過，另列一個數（不是點名、不是走圖）
    backfilled = {**directed, "L7": {"triage": {"decided_at": "2026-09-24T06:30:00+00:00",
                                                "classification": {"classified_by": "interactive:backfill"}}}}
    line = hb._classification_line(leads=backfilled, now=now, record_path=_record(tmp_path))
    assert "（2 天前）" in line and "互動 triage 3 則（其中研究輪替 daily 補分 1；都不算分類層）" in line
    assert "互動 triage 0 則" in hb._classification_line(leads=leads, now=now, record_path=_record(tmp_path))


def test_every_non_ok_step_counts_as_failed_and_capability_violations_are_printed(tmp_path: Path) -> None:
    """R2-a NB-1：capability_violation／rate_limited 原本不算失敗，段 1 印「失敗 0」而段 3 印「本輪失敗」。"""
    path = _record(tmp_path, steps=[{"key": "07a_triage_propose", "status": "capability_violation"},
                                    {"key": "10b_prescreen_propose", "status": "rate_limited"}],
                   capability_violation={"step": "07a_triage_propose", "violations": ["apiKeySource: 'X'"]},
                   writer_lock={"acquired": True, "renewal_failed_at": "04_beta_snapshot", "reason": "續期失敗"},
                   dirty_paths=[" M a"] * 20, dirty_count=24)
    lines = hb._daily_run_lines(now=datetime.now(timezone.utc), record_path=path)
    text = "\n".join(lines)
    assert "失敗 2" in lines[0]
    assert "能力檢查不符" in text and "續期失敗（04_beta_snapshot）" in text and "24 個路徑" in text


def test_queue_section_says_unread_instead_of_zero_when_links_cannot_be_read(monkeypatch: pytest.MonkeyPatch) -> None:
    """讀不到敘事（或 link_breaks 例外）＝連結斷**未讀到**，不是 0（INV-3；3.6 覆核 c12／s2）。"""
    import engine_b.disproof as disproof

    def boom():
        raise RuntimeError("ledger 壞了")

    monkeypatch.setattr(disproof, "current_briefs", boom)
    lines = hb.build_queue().lines
    rewrite = [line for line in lines if line.startswith("敘事該重寫")]
    assert rewrite and "連結斷未讀到" in rewrite[0] and "其中連結斷 0" not in rewrite[0], rewrite


def test_snapshot_keeps_held_unverified_as_none_not_zero(tmp_path: Path) -> None:
    """持股讀不到那天 candidate.held 記 None——記 0 會讓較昨印出假的「已持有 N→0」（3.6 覆核 c20）。"""
    from webapp.materialize import build_candidates_artifact
    from webapp.store import StateArtifactStore

    from test_webapp_candidates import fake_candidates_payload

    payload = fake_candidates_payload()
    board = {k: payload[k] for k in ("groups", "side_groups", "oldest_stall_days", "narrative_rewrite", "ledger",
                                     "rollup", "universe", "today", "holdings")}
    board["counts"] = dict(payload["counts"], held=None)
    StateArtifactStore(tmp_path).write(build_candidates_artifact(board))
    values = hb.collect_snapshot(now=datetime(2026, 9, 29, tzinfo=timezone.utc), state_dir=tmp_path,
                                 leads_path=tmp_path / "nope.json", thesis_path=tmp_path / "nope2.json",
                                 run_record_path=None, capture_dir=None)
    assert values["candidate.held"] is None and values["candidate.open"] == 1


def test_candidate_lines_surface_reading_ledger_parse_errors(tmp_path: Path) -> None:
    from webapp.materialize import build_candidates_artifact
    from webapp.store import StateArtifactStore

    from test_webapp_candidates import fake_candidates_payload

    payload = fake_candidates_payload()
    board = {k: payload[k] for k in ("groups", "side_groups", "oldest_stall_days", "narrative_rewrite", "ledger",
                                     "rollup", "universe", "today", "holdings", "counts")}
    board["readings"] = {"parse_errors": 2, "parse_error_examples": ["tech_x.jsonl:3: bad"]}
    StateArtifactStore(tmp_path).write(build_candidates_artifact(board))
    assert any("讀圖 ledger 有 2 行解析不了" in line for line in hb._candidate_lines(tmp_path))


def _run_with_models(path: Path, models: list[str], **extra) -> Path:
    steps = [{"key": "01c_radar_propose", "kind": "llm", "status": "ok",
              "calls": [{"status": "ok", "model": m} for m in models]}] if models else []
    path.write_text(json.dumps({"run_id": "r", "steps": steps, **extra}), encoding="utf-8")
    return path


def test_codex_missing_model_id_is_distinct_from_no_call(tmp_path: Path) -> None:
    path = tmp_path / "run.json"
    record = {"llm_executor": "codex", "llm_model": "configured", "llm_effort": "high",
              "steps": [{"kind": "llm", "status": "ok", "calls": [{"session_id": "x", "model": None}]}]}
    now = datetime.now(timezone.utc)
    path.write_text(json.dumps(record), encoding="utf-8")
    text = "\n".join(hb._daily_run_lines(now=now, record_path=path))
    assert "未回報模型 ID" in text and "這輪沒有呼叫" not in text
    record["steps"][0]["calls"] = []
    path.write_text(json.dumps(record), encoding="utf-8")
    assert "這輪沒有呼叫" in "\n".join(hb._daily_run_lines(now=now, record_path=path))


def test_llm_model_drift_compares_with_the_last_run_that_called_the_llm(tmp_path: Path) -> None:
    """2026-10-28：CLI 升版把 sonnet 別名從 5 換成 5.5，心跳沒有任何一行說話。上一輪沒呼叫 LLM（額度、登入過期）就往前找。"""
    now = datetime(2026, 10, 28, 6, 0, tzinfo=timezone.utc)
    _run_with_models(tmp_path / "daily_run_2026-10-23.json", ["claude-sonnet-5"])
    _run_with_models(tmp_path / "daily_run_2026-10-27.json", [])                 # 那天 LLM 全失敗：跳過
    today = _run_with_models(tmp_path / "daily_run_2026-10-28.json", ["claude-sonnet-5-5"],
                             llm_model="sonnet", llm_effort="high")
    record = json.loads(today.read_text(encoding="utf-8"))
    assert hb.llm_model_drift(record, now=now, record_dir=tmp_path) == "claude-sonnet-5 → claude-sonnet-5-5（上一輪 10-23）"
    text = "\n".join(hb._daily_run_lines(now=now, record_path=today))
    assert "LLM：設定 sonnet｜effort high｜實際 claude-sonnet-5-5" in text
    assert "LLM 實際 model 變了" in text
    _run_with_models(tmp_path / "daily_run_2026-10-23.json", ["claude-sonnet-5-5"])
    assert hb.llm_model_drift(record, now=now, record_dir=tmp_path) is None     # 一樣就不印
    assert "model 變了" not in "\n".join(hb._daily_run_lines(now=now, record_path=today))


def test_candidate_counts_do_not_count_a_company_it_cannot_buy_as_a_narrative_gap() -> None:
    """2026-11-19（688818.SS）：邊緣但名冊例外寫買不到——規定不寫，不算「邊緣卻沒敘事」；另印「買不到不寫」。
    非邊緣照舊算非倍率（理由更根本）；access 讀不到（None）照舊數成待做（INV-3）。"""
    no = {"buyable": False, "why": "滬股通名單外", "recheck_by": "2026-12-21"}
    board = {"counts": {}, "no_narrative": [
        {"ticker": "TINY", "edge": {"state": "edge"}, "access": {"buyable": True}},
        {"ticker": "688818.SS", "edge": {"state": "edge"}, "access": no},
        {"ticker": "U1", "edge": {"state": "unmeasurable"}, "access": no},
        {"ticker": "U2", "edge": {"state": "unmeasurable"}, "access": None},
        {"ticker": "688836.SS", "edge": {"state": "not_edge"}, "access": no}]}
    c = hb.candidate_counts(board)
    assert (c["edge_gap"], c["unmeasured"], c["not_buyable"], c["non_edge"]) == (1, 1, 2, 1)


def test_thesis_line_delegates_due_to_is_due(tmp_path: Path) -> None:
    """「該核查」只認 lifecycle_schedule.is_due。2026-12-15 實檔：自己比 next_check 的版本印出已 retired 的
    AXTI／SIVE.ST，卻漏掉 review_required、next_check 還沒到的 COHR。"""
    path = tmp_path / "lifecycle.json"
    path.write_text(json.dumps({
        "axt_inp": {"ticker": "AXTI", "status": "retired", "next_check": "2026-11-15"},
        "coherent_cpo": {"ticker": "COHR", "status": "review_required", "next_check": "2026-12-19"},
        "x_active": {"ticker": "XA", "status": "active", "next_check": "2026-12-01"},
        "y_active": {"ticker": "YA", "status": "active", "next_check": "2027-03-01"}}), encoding="utf-8")
    line = hb._thesis_line(now=datetime(2026, 12, 15, tzinfo=timezone.utc), thesis_path=path)
    assert "**該核查 2 檔**：COHR（review_required）、XA（到期 2026-12-01）" in line, line
    assert "AXTI" not in line and "YA" not in line
