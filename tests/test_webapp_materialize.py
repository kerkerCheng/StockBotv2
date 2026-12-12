"""Materialization contract：artifact 的形狀、atomic write、fail closed、遮蔽、overview 投影。

刻意**不依賴 Neo4j／Engine C**：這一層的責任是「一份 AnalystView 字典 → 一份 artifact」，
把它綁在真實資料上只會讓測試在 DB 沒開時變成綠色的空跑（L13-2）。
真實四檔的端到端結果記在 `docs/reports/2026-09-07-webapp-mvp.md`。
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from alpha.absence import SETTLED_ABSENCE_KINDS
from webapp.contracts import (
    ARTIFACT_SCHEMA_VERSION, ArtifactUnavailable, REQUIRED_FIELDS, canonical_digest,
    freshness_identity, freshness_of, validate_artifact,
)
from webapp.materialize import build_overview, materialize_view, redact_private_paths
from webapp.store import ArtifactStore


def _datum(key, label, value=None, status="available", basis="deterministic", **kw):
    return {"key": key, "label": label, "value": value, "status": status, "basis": basis,
            "authority": kw.get("authority"), "method": None, "unit": kw.get("unit"),
            "as_of": kw.get("as_of"), "reason": kw.get("reason"),
            "evidence_refs": [], "dependencies": kw.get("dependencies"),
            "absence_kind": kw.get("absence_kind")}


def _line(key, datum, role="headline_number"):
    return {"key": key, "display_label": datum["label"], "datum": datum, "role": role}


def fake_view(ticker="TEST", *, fair_value=100.0, absence_kind=None, reason=None,
              readiness_state="ready", blockers=(), price=50.0, quote_unit="USD",
              currency="USD", stance=None):
    """一份最小但形狀正確的 `AnalystView.to_dict()`。

    `stance` 給定時，fundamental panel 會帶一條 `opinion_stance` line——形狀與 production
    一致（值由模型層宣告，呈現層只讀）。不給就是「這份 view 沒有這一格」，也是合法狀態。
    """
    has_fv = fair_value is not None
    lines = [
        _line("current_price", _datum("current_price", "現價", price, unit="quote_unit（%s）" % quote_unit,
                                      basis="observation", as_of="2026-09-04",
                                      dependencies={"quote_unit": quote_unit})),
        _line("fair_value", _datum(
            "fair_value", "Fair value", fair_value if has_fv else None,
            status="available" if has_fv else "missing", basis="deterministic" if has_fv else "none",
            unit="currency_per_share" if has_fv else None, reason=reason,
            absence_kind=None if has_fv else (absence_kind or "not_yet_recorded"),
            dependencies={"currency": currency} if has_fv else None)),
        _line("value_date", _datum("value_date", "value date", "2027-06-30" if has_fv else None,
                                   status="available" if has_fv else "missing",
                                   basis="session_judgment" if has_fv else "none", unit="date",
                                   absence_kind=None if has_fv else "upstream_unavailable")),
        _line("price_return", _datum("price_return", "隱含報酬", -0.2 if has_fv else None,
                                     status="available" if has_fv else "missing",
                                     basis="deterministic" if has_fv else "none", unit="ratio",
                                     absence_kind=None if has_fv else (absence_kind or "not_yet_recorded"))),
        _line("annualized_price_return", _datum(
            "annualized_price_return", "年化", -0.25 if has_fv else None,
            status="available" if has_fv else "missing",
            basis="deterministic" if has_fv else "none", unit="ratio",
            absence_kind=None if has_fv else (absence_kind or "not_yet_recorded"))),
    ]
    panel = {"key": "headline", "title": "頭條", "questions": ["q4_implied_return"],
             "status": "available" if has_fv else "missing", "optional": False,
             "source_sections": ["implied_return"], "source_statuses": {"implied_return": "available"},
             "source_absence_kinds": {}, "lines": lines, "weak_inputs": [], "catalysts": [],
             "checkpoints": [], "disproofs": [], "evidence": [], "attention": [],
             "attention_scope": None, "attention_total": 0, "risks": [], "notes": [],
             "context": {"accounting_basis": "gaap", "period": "FY2027"}, "reason": reason,
             "absence_kind": None if has_fv else (absence_kind or "not_yet_recorded"),
             # 與 production 同一份判準（`AnalystPanel.absence_is_settled`），不在 fixture 裡
             # 自己寫死一組——那會讓測試守著一份與實作不同的規則。
             "absence_is_settled": absence_kind in SETTLED_ABSENCE_KINDS}
    empty = dict(panel, key="other", lines=[], status="available", absence_kind=None,
                 absence_is_settled=False)
    fundamental = dict(empty, key="fundamental")
    if stance is not None:
        fundamental = dict(fundamental, lines=[_line("opinion_stance", _datum(
            "opinion_stance", "我們有沒有形成自己的觀點", stance,
            status="available", basis="deterministic"))])
    return {
        "schema_version": "analyst-view/1", "source_schema_version": "alpha-investment-view/v1",
        "ticker": ticker, "company_id": "co:test", "company_label": "Test Corp.",
        "as_of": None, "point_in_time_mode": "current", "generated_on": "2026-09-07",
        "research_context_digest": "sha256:abc",
        "headline": panel, "fundamental": fundamental, "why": empty, "research": empty,
        "entry": empty,
        "readiness": {"state": readiness_state, "core_panels": ["headline"], "optional_panels": ["entry"],
                      "flags": [], "blockers": list(blockers), "optional_unavailable": ["entry：missing"],
                      "rule": "rule", "blocker_details": [
                          {"panel": "headline", "status": "missing", "absence_kind": absence_kind,
                           "settled": absence_kind in SETTLED_ABSENCE_KINDS, "reason": reason}
                      ] if blockers else [], "flag_details": []},
        "refresh": {"overall": "current", "counts": {}, "change_detection": "policy",
                    "judged_context_matches": True, "attention": [], "notes": []},
        "limits": [], "warnings": [], "questions": {}, "panel_order": ["headline"],
    }


# ---------------------------------------------------------------------------
# artifact 形狀
# ---------------------------------------------------------------------------

def test_artifact_carries_every_required_field() -> None:
    payload = materialize_view(fake_view())
    for field in REQUIRED_FIELDS:
        assert field in payload, field
    assert payload["schema_version"] == ARTIFACT_SCHEMA_VERSION


def test_the_view_keys_nobody_reads_are_not_stored_but_the_overview_still_reads_them() -> None:
    """9D.7 讀者表：存檔的 view 不帶 `VIEW_KEYS_NOT_STORED`；overview 在記憶體裡照讀 `fundamental`（gap_closure，
    成績單的賭注收斂讀那一格）；讀存檔的那幾個要的鍵照存——成交收據的 `three_questions`、closure 的 `headline`、
    文字 digest 的 brief／research；頂層 `readiness` 照存（audit、closure、`webapp status` 讀它）。"""
    from webapp.materialize import VIEW_KEYS_NOT_STORED

    view = fake_view()
    gap = _line("gap_closure", _datum("gap_closure", "市場承認了嗎", {"bet_since": "2026-01-01"}))
    view["fundamental"] = dict(view["fundamental"], lines=[gap])
    view["three_questions"] = dict(view["why"], key="three_questions")
    view["brief"] = dict(view["why"], key="brief")
    view["accounting_basis_display"] = {"gaap": {"label": "GAAP"}}
    assert set(VIEW_KEYS_NOT_STORED) <= set(view)
    payload = materialize_view(view)
    assert not set(VIEW_KEYS_NOT_STORED) & set(payload["view"])
    assert payload["overview"]["gap_closure"]["value"] == {"bet_since": "2026-01-01"}
    for key in ("three_questions", "headline", "brief", "research"):
        assert key in payload["view"], key
    assert payload["readiness"] == view["readiness"]
    validate_artifact("TEST", payload)


def test_content_digest_detects_any_post_write_mutation() -> None:
    payload = dict(materialize_view(fake_view()))
    validate_artifact("TEST", payload)
    payload["view"]["headline"]["lines"][1]["datum"]["value"] = 999.0
    with pytest.raises(ArtifactUnavailable, match="content_digest"):
        validate_artifact("TEST", payload)


def test_freshness_identity_ignores_price_but_tracks_cognition() -> None:
    """價格動了不算「認知變了」；context digest 或 readiness 動了才算（L12：兩種語意分開）。"""
    base = dict(ticker="T", as_of=None, point_in_time_mode="current",
                research_context_digest="sha256:a", source_schema_version="v1",
                readiness_state="ready", refresh_overall="current")
    assert freshness_identity(**base) == freshness_identity(**base)
    assert freshness_identity(**{**base, "research_context_digest": "sha256:b"}) != freshness_identity(**base)
    assert freshness_identity(**{**base, "readiness_state": "blocked"}) != freshness_identity(**base)


def test_missing_required_field_is_rejected_not_patched() -> None:
    payload = dict(materialize_view(fake_view()))
    del payload["overview"]
    with pytest.raises(ArtifactUnavailable, match="缺必要欄位"):
        validate_artifact("TEST", payload)


def test_schema_version_mismatch_fails_closed() -> None:
    payload = dict(materialize_view(fake_view()))
    payload["schema_version"] = "stockbot-app/analyst-view/999"
    payload["content_digest"] = canonical_digest(payload)
    with pytest.raises(ArtifactUnavailable, match="schema"):
        validate_artifact("TEST", payload)


def test_filename_and_content_ticker_must_agree() -> None:
    payload = materialize_view(fake_view("AAA"))
    with pytest.raises(ArtifactUnavailable, match="檔名與內容不一致"):
        validate_artifact("BBB", payload)


# ---------------------------------------------------------------------------
# overview 是選取不是計算
# ---------------------------------------------------------------------------

def test_overview_copies_values_verbatim_and_never_converts_units() -> None:
    view = fake_view(price=47.518, quote_unit="GBp", fair_value=0.05, currency="GBP")
    overview = build_overview(view)
    # GBp（便士）與 GBP（英鎊）差 100 倍。overview **原樣帶著兩個單位**，不換算、不合併。
    assert overview["price"]["value"] == 47.518
    assert overview["price"]["quote_unit"] == "GBp"
    # ⚠ 2026-09-23（Phase 0 Step 0b.1）：`future_target` 退役（那把尺）。**判準一字未改**
    # ——GBp 與 GBP 差 100 倍，overview 原樣帶單位不換算；現在唯一帶單位的那一格是現價。
    for retired in ("future_target", "implied_return", "payoff", "sell_side_target", "target_reached"):
        assert retired not in overview, retired


def test_overview_absence_keeps_none_not_zero() -> None:
    overview = build_overview(fake_view(fair_value=None, readiness_state="blocked"))
    # ⚠ 2026-09-23（Step 0b.1）：那三個鍵退役。**Missing != Zero 沒有放寬**——改問仍在的兩格：
    # 缺席要說得出是哪一種，且不得被補成 0。
    assert overview["readiness"]["state"] == "blocked"
    assert overview["gap_closure"]["value"] is None
    assert overview["price"]["value"] is not None, "現價是觀測，它不該跟著上游缺席消失"
    for retired in ("future_target", "implied_return", "payoff", "target_reached"):
        assert retired not in overview, retired


def test_overview_carries_the_absence_kind_so_the_ui_never_parses_prose() -> None:
    overview = build_overview(fake_view(
        fair_value=None, absence_kind="deliberate_abstention", readiness_state="blocked",
        blockers=["headline：missing"], reason="刻意不主張目標倍數：無法錨定"))
    # ⚠ 2026-09-23（Step 0b.1）：`future_target` 退役；`primary_attention` 是缺席語意的載體。
    assert overview["primary_attention"]["absence_kind"] == "deliberate_abstention"
    assert overview["primary_attention"]["settled"] is True


def test_overview_contains_no_arithmetic_on_the_numbers() -> None:
    """空跑檢查：overview 若自己算 gap／百分比，這裡的值就不會與來源逐格相等。"""
    view = fake_view(price=50.0, fair_value=100.0)
    overview = build_overview(view)
    lines = {line["key"]: line["datum"] for line in view["headline"]["lines"]}
    # ⚠ 2026-09-23（Step 0b.1）：兩個鍵退役。**「overview 不自己算」沒有放寬**——
    # 現價這一格仍必須是 headline line 的**同一個物件**（`is` 相等，不是數值相等）。
    assert overview["price"]["value"] is lines["current_price"]["value"]


# ---------------------------------------------------------------------------
# 遮蔽
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("text", [
    "找不到 session 判斷檔（library/private/alpha/judgments/IQE.L.json）",
    r"寫入 C:\Users\someone\code\StockBotv2\library\private\alpha\valuation\COHR.jsonl",
    "library/private/engine_c/engine_c.db 讀取失敗",
])
def test_private_paths_never_survive_materialization(text: str) -> None:
    redacted = redact_private_paths({"reason": text})["reason"]
    assert "library/private" not in redacted
    assert "library\\private" not in redacted
    assert "C:\\" not in redacted
    assert "«private-authority»" in redacted


def test_redaction_keeps_the_rest_of_the_sentence() -> None:
    out = redact_private_paths("找不到 session 判斷檔（library/private/alpha/judgments/X.json）——請先寫判斷")
    assert out.startswith("找不到 session 判斷檔")
    assert out.endswith("請先寫判斷")


def test_redaction_walks_nested_structures() -> None:
    payload = redact_private_paths({"a": [{"b": "see library/private/x.json"}]})
    assert "library/private" not in json.dumps(payload, ensure_ascii=False)


# ---------------------------------------------------------------------------
# atomic write ／ fail closed read
# ---------------------------------------------------------------------------

def test_write_is_atomic_and_leaves_no_temp_files(tmp_path) -> None:
    store = ArtifactStore(tmp_path)
    store.write(materialize_view(fake_view("AAA")))
    assert [p.name for p in tmp_path.iterdir()] == ["AAA.json"]


def test_half_written_json_is_rejected_not_partially_served(tmp_path) -> None:
    store = ArtifactStore(tmp_path)
    path = store.write(materialize_view(fake_view("AAA")))
    text = path.read_text(encoding="utf-8")
    path.write_text(text[: len(text) // 2], encoding="utf-8")   # 模擬非 atomic 的半份寫入
    with pytest.raises(ArtifactUnavailable, match="JSON 解析失敗"):
        store.read("AAA")


def test_broken_artifact_surfaces_in_read_all_instead_of_vanishing(tmp_path) -> None:
    """INV-3：查不到了不是合法 lifecycle——壞掉的 artifact 必須帶著理由現形。"""
    store = ArtifactStore(tmp_path)
    store.write(materialize_view(fake_view("GOOD")))
    (tmp_path / "BAD.json").write_text("{", encoding="utf-8")
    rows = {t: (payload, reason) for t, payload, _f, reason in store.read_all()}
    assert set(rows) == {"GOOD", "BAD"}
    assert rows["GOOD"][0] is not None
    assert rows["BAD"][0] is None and rows["BAD"][1]


def test_meta_file_is_not_mistaken_for_a_stock(tmp_path) -> None:
    store = ArtifactStore(tmp_path)
    store.write(materialize_view(fake_view("AAA")))
    (tmp_path / ".meta.json").write_text("{}", encoding="utf-8")
    assert store.tickers() == ["AAA"]


@pytest.mark.parametrize("bad", ["../secrets", "..", "a/b", "C:/x", "AA*", ""])
def test_ticker_slug_is_an_allowlist_not_a_filter(tmp_path, bad: str) -> None:
    store = ArtifactStore(tmp_path)
    with pytest.raises(ArtifactUnavailable):
        store.path_for(bad)


def test_stale_is_a_state_not_an_error() -> None:
    old = datetime(2020, 1, 1, tzinfo=timezone.utc)
    fresh = freshness_of(datetime.now(timezone.utc))
    stale = freshness_of(old)
    assert fresh.state == "fresh" and stale.state == "stale"
    assert stale.age_seconds > 0
    assert "不會觸發重建" in stale.to_dict()["rule"]

# ---------------------------------------------------------------- 故事頁（Phase 8 Step 8.2）
# 全部用合成的範例頁（tests/fixtures/story_page/ZZZZ）與 tmp 目錄；不讀真的故事頁帳、敘事帳、等待 registry。

_STORY_FIXTURE = Path(__file__).resolve().parent / "fixtures" / "story_page" / "ZZZZ"


def _story_brief(created: datetime):
    from alpha.narrative import RECORD_VERSION_V2, brief_record, parse_brief_record

    ev = ["graph://x"]
    slots = {"demand": {"text": "買方擴產。", "evidence_refs": ev},
             "position": {"text": "坐在檢測層，年增 {in_numbers_latest}（{in_numbers_as_of}）。", "evidence_refs": ev},
             "bottleneck": {"text": "卡的是高階機台的量。", "evidence_refs": ev},
             "priced_in": {"text": "自家三年 {own_history_basis} 第 {own_history_pctile} 百分位。", "evidence_refs": ev},
             "our_bet": {"text": "賭高階機台。", "evidence_refs": ev},
             "what_must_be_true": {"text": "買方照計畫擴產。", "evidence_refs": ev},
             "when": {"text": "{next_checkpoint_date} 檢核點。", "evidence_refs": ev}}
    return parse_brief_record(brief_record(
        company_id="co:zzzz_example", ticker="ZZZZ", slots=slots, record_version=RECORD_VERSION_V2,
        rides=[{"node": "tech:zzzz_inspection", "unit": "layer", "reading_id": "sr_" + "a" * 16}],
        answers={"priced_in": "yes", "in_numbers": "yes"},
        candidate_state={"state": "pass", "watch_id": None, "reason": "理由的依據"}, created_at=created))


_BRIEF = _story_brief(datetime(2026, 11, 25, tzinfo=timezone.utc))
_NEWER = _story_brief(datetime(2026, 11, 26, 1, 0, tzinfo=timezone.utc))
_WATCHES = {"watches": [{"watch_id": "ew_9001_2026-11-26", "status": "active", "until": "2027-02-01",
                         "expires": "2027-03-01"}]}


def _story_record(tmp_path, html: bytes | None = None, *, brief_id: str | None = None) -> dict:
    """帳上一列（與 `story_pages.add_page` 寫的同形）＋片段檔，放在 tmp 根目錄下。"""
    import hashlib

    data = (_STORY_FIXTURE / "page.html").read_bytes() if html is None else html
    decl = json.loads((_STORY_FIXTURE / "page.json").read_text(encoding="utf-8"))
    decl["brief_id"] = brief_id or _BRIEF.brief_id
    target = tmp_path / "library" / "private" / "story_pages" / "ZZZZ" / "sp_0123456789abcdef.html"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    return {"page_id": "sp_0123456789abcdef", "company_id": "co:zzzz_example", "ticker": "ZZZZ",
            "brief_id": decl["brief_id"], "created_at": "2026-11-26T14:00:00+00:00", "author": "session", "kind": "page",
            "html_sha256": hashlib.sha256(data).hexdigest(),
            "html_path": "library/private/story_pages/ZZZZ/sp_0123456789abcdef.html", "visible_chars": 1259,
            "warnings": [], "declaration": decl, "rebind_note": None, "supersedes_id": None}


def _story(tmp_path, record, *, briefs=(_BRIEF,), event_ctx=_WATCHES, as_of=None, loaded=None):
    from webapp.materialize import _page_story

    return _page_story("ZZZZ", "co:zzzz_example", loaded or {"pages": {"co:zzzz_example": record}}, event_ctx,
                       as_of, root=tmp_path, brief_loader=lambda t: (list(briefs), []))


def test_story_page_carries_the_fragment_and_the_registry_state(tmp_path) -> None:
    record = _story_record(tmp_path)
    story = _story(tmp_path, record)
    assert story["html"].encode("utf-8") == (_STORY_FIXTURE / "page.html").read_bytes()
    assert story["stale"] is False and story["current_brief_id"] == _BRIEF.brief_id
    waits = {w["key"]: w for w in story["waits"]}
    assert waits["w1"]["status"] == "active" and waits["w1"]["wake_on"] == "2027-02-01"
    assert waits["w1"]["expires"] == "2027-03-01"
    assert waits["w2"]["status"] == "unregistered" and waits["w2"]["watch_id"] is None
    # 範例頁：w2 還沒登記、圖上缺的那一層沒有線索——對不上的兩種；押的節點和敘事一樣，不算
    assert [g["kind"] for g in story["gaps"]] == ["unregistered_wait", "ride_mismatch"]
    assert story["written_on"] == "2026-11-26" and story["checklist_version"] == "v3"
    artifact = materialize_view(fake_view(), story_page=story)
    validate_artifact("TEST", artifact)
    assert artifact["story_page"]["html"] == story["html"]


def test_story_page_is_stale_when_the_brief_moved_on(tmp_path) -> None:
    story = _story(tmp_path, _story_record(tmp_path), briefs=(_BRIEF, _NEWER))
    assert story["stale"] is True and story["current_brief_on"] == "2026-11-26"
    assert story["gaps"][0]["kind"] == "stale" and "2026-11-26 換版" in story["gaps"][0]["text"]


def test_watch_missing_from_the_registry_is_a_reading_problem_not_a_pass(tmp_path) -> None:
    story = _story(tmp_path, _story_record(tmp_path), event_ctx={"watches": []})
    assert {w["key"]: w["status"] for w in story["waits"]} == {"w1": "missing", "w2": "unregistered"}
    unread = _story(tmp_path, _story_record(tmp_path), event_ctx=None)
    assert {w["key"]: w["status"] for w in unread["waits"]} == {"w1": "unread", "w2": "unregistered"}


def test_no_story_page_is_null(tmp_path) -> None:
    from webapp.materialize import _page_story

    assert _page_story("ZZZZ", "co:zzzz_example", {"pages": {}}, _WATCHES, None, root=tmp_path) is None
    assert materialize_view(fake_view())["story_page"] is None


@pytest.mark.parametrize("snippet, needle", [
    ("<script>alert(1)</script>", "E1"),
    ("<p onclick=\"alert(1)\">字</p>", "E1"),
    ("<p style=\"color:red\">字</p>", "E1"),
    ("<p><a href=\"javascript:alert(1)\">連結</a></p>", "E1"),
    ("<p>https://claude.ai/artifact/abc</p>", "E4"),
])
def test_a_broken_fragment_is_an_absence_and_the_artifact_is_still_written(tmp_path, snippet, needle) -> None:
    html = (_STORY_FIXTURE / "page.html").read_text(encoding="utf-8").replace("</header>", snippet + "\n</header>", 1)
    story = _story(tmp_path, _story_record(tmp_path, html.encode("utf-8")))
    assert story["absence"]["kind"] == "invalidated" and needle in story["absence"]["reason"]
    assert "html" not in story
    store = ArtifactStore(tmp_path / "views")
    store.write(materialize_view(fake_view(), story_page=story))        # 整份物化檔照寫
    payload, _fresh = store.read("TEST")
    assert payload["story_page"]["absence"]["kind"] == "invalidated"


def test_a_tampered_fragment_file_is_an_absence(tmp_path) -> None:
    record = _story_record(tmp_path)
    (tmp_path / record["html_path"]).write_bytes(b"<article class=\"story-page\"></article>")
    story = _story(tmp_path, record)
    assert story["absence"]["kind"] == "invalidated" and "被改過" in story["absence"]["reason"]


def test_story_page_refuses_as_of_and_passes_ledger_absence_through(tmp_path) -> None:
    from datetime import date

    record = _story_record(tmp_path)
    assert _story(tmp_path, record, as_of=date(2026, 11, 1))["absence"]["kind"] == "point_in_time_unavailable"
    down = {"absence": {"kind": "upstream_unavailable", "reason": "故事頁的帳沒讀到"}}
    assert _story(tmp_path, record, loaded=down)["absence"] == down["absence"]


def test_vocabularies_carry_the_one_story_page_whitelist(tmp_path) -> None:
    """前端重建片段用的白名單、網址規則、對不上的三種與等待徽章的字只有一份（`.meta.json`；app.js 不另抄）。"""
    import re

    from alpha.narrative import story_page as rules
    from alpha.providers.story_pages import STORY_PAGE_GAP_KINDS, WAIT_STATUS_LABELS
    from engine_b.event_watch import WATCH_STATUSES
    from webapp.materialize import write_vocabularies

    meta = json.loads(write_vocabularies(ArtifactStore(tmp_path)).read_text(encoding="utf-8"))["story_page"]
    assert meta["html_tags"] == sorted(rules.HTML_TAGS) and "viewbox" in meta["svg_attrs"]
    assert meta["svg_text_only"] == ["desc", "title"]           # 前端缺這一條就不印片段（storyRules）
    assert meta["gap_kinds"] == list(STORY_PAGE_GAP_KINDS)
    assert set(WATCH_STATUSES) <= set(meta["wait_status_labels"]) == set(WAIT_STATUS_LABELS)
    for name, pattern in meta["patterns"].items():
        assert pattern and "\\w" not in pattern, name          # Python 與 JavaScript 對 \w 的意思不一樣
        re.compile(pattern)
    assert re.fullmatch(meta["patterns"]["href"], "https://example.com/a")
    assert not re.fullmatch(meta["patterns"]["href"], "javascript:alert(1)")


# ---------------------------------------------------------------------------
# 頂端價格格（Phase 9C Step 9C.1）：本機日線優先、退回連外、三種來源、區間與缺席
# ---------------------------------------------------------------------------

def _bars(start: str, n: int, *, raw0: float = 100.0, unit: str = "USD", currency: str = "USD",
          dividend_gap: float = 0.0) -> list[dict]:
    """n 個工作日的日線（還原＝原始 − dividend_gap，模擬除權息後兩欄不同）。"""
    from datetime import date as _d, timedelta as _td

    day, out = _d.fromisoformat(start), []
    while len(out) < n:
        if day.weekday() < 5:
            raw = raw0 + len(out)
            out.append({"session_date": day.isoformat(), "close": raw - dividend_gap, "close_raw": raw,
                        "quote_unit": unit, "settlement_currency": currency})
        day += _td(days=1)
    return out


def _price_db(tmp_path, rows_by_ticker):
    import sqlite3

    from engine_c.history_backfill import ensure_history_schema

    conn = sqlite3.connect(tmp_path / "ec.sqlite")
    ensure_history_schema(conn)
    for ticker, rows in rows_by_ticker.items():
        conn.executemany(
            "INSERT INTO price_history VALUES (?,?,?,?,?,?,?,?)",
            [(ticker, r["session_date"], r["close_raw"], r["close"], r["quote_unit"], r["settlement_currency"],
              "test", "2026-12-08T22:00:00+00:00") for r in rows])
    conn.commit()
    return conn


def test_price_top_three_windows_current_is_raw_close_and_line_is_adjusted() -> None:
    """畫線與漲跌用還原、現價印原始（L12）；三個區間各有起點與高低；報價單位照存（GBp 不改成 GBP）。"""
    from webapp.materialize import PRICE_TOP_WINDOWS, build_price_top

    rows = _bars("2023-11-01", 800, unit="GBp", currency="GBP", dividend_gap=0.5)
    top = build_price_top({"rows": rows, "source": "local"})
    assert top["absence"] is None and top["source"] == "local"
    assert len(top["dates"]) == len(top["closes"]) and top["dates"] == sorted(top["dates"])
    assert top["closes"][-1] == rows[-1]["close"] and top["current"]["value"] == rows[-1]["close_raw"]
    assert top["current"]["quote_unit"] == "GBp" and top["current"]["settlement_currency"] == "GBP"
    assert top["current"]["date"] == rows[-1]["session_date"] and top["current"]["basis"] == "close_raw"
    assert [w["key"] for w in top["windows"]] == [k for k, _l, _d in PRICE_TOP_WINDOWS]
    for window in top["windows"]:
        assert window["absence"] is None
        span = top["closes"][window["start_index"]:]
        assert window["high"]["value"] == max(span) and window["low"]["value"] == min(span)
        assert top["dates"][window["start_index"]] == window["start_date"]
    assert abs(top["day_change"]["ratio"] - (rows[-1]["close"] / rows[-2]["close"] - 1)) < 1e-6
    assert top["dates"][0] >= "2023-11-01" and len(top["dates"]) < 800, "三年以前的根不存（省體積）"


def test_price_top_short_history_declares_the_missing_windows_instead_of_drawing_half() -> None:
    from webapp.materialize import build_price_top

    top = build_price_top({"rows": _bars("2026-06-01", 130), "source": "local"})
    by = {w["key"]: w for w in top["windows"]}
    assert by["3m"]["absence"] is None
    for key in ("1y", "3y"):
        assert by[key]["absence"]["kind"] == "provider_missing" and by[key]["high"] is None
        assert by[key]["start_index"] is None


def test_price_top_none_and_online_are_named_not_blank() -> None:
    """都沒有＝具名缺席（不是空框）；連外退回沒有原始收盤欄——現價印 provider 的最後一根並標明。"""
    from webapp.materialize import build_price_top

    none = build_price_top({"rows": [], "source": "none", "reason": "本機日線沒有這一檔；連外也沒抓到"})
    assert none["absence"]["kind"] == "upstream_unavailable" and "連外也沒抓到" in none["absence"]["reason"]
    assert none["current"] is None and none["dates"] == []
    online = build_price_top({"rows": [{**r, "close_raw": None} for r in _bars("2026-11-02", 20)],
                              "source": "online", "reason": "本機日線沒有這一檔"})
    assert online["current"]["basis"] == "provider_close" and online["current"]["value"] == online["closes"][-1]
    one = build_price_top({"rows": _bars("2026-12-07", 1), "source": "local"})
    assert one["day_change"]["ratio"] is None and one["day_change"]["absence"]["kind"] == "provider_missing"


def test_close_series_reads_local_first_and_never_fetches_when_local_has_rows(tmp_path) -> None:
    from webapp.materialize import _close_series

    conn = _price_db(tmp_path, {"AAA": _bars("2026-01-05", 200)})

    def boom(*_a, **_k):
        raise AssertionError("本機有列就不連外")

    got = _close_series("AAA", conn=conn, fetch=boom)
    assert got["source"] == "local" and got["rows"][-1]["session_date"] == got["last_bar"]
    assert got["rows"][-1]["close_raw"] is not None


def test_close_series_falls_back_online_only_when_local_has_nothing(tmp_path) -> None:
    from webapp.materialize import _close_series

    conn = _price_db(tmp_path, {"AAA": _bars("2026-01-05", 5)})
    calls = []

    def fake_fetch(tickers, *, sessions, **_k):
        calls.append((list(tickers), sessions))
        return {"BBB": [{"session_date": "2026-12-07", "close": 9.0}, {"session_date": "2026-12-08", "close": 10.0}]}

    got = _close_series("BBB", conn=conn, fetch=fake_fetch)
    assert got["source"] == "online" and calls == [(["BBB"], 760)] and got["reason"] == "本機日線沒有這一檔"
    assert got["rows"][-1]["close_raw"] is None
    nothing = _close_series("CCC", conn=conn, fetch=lambda *a, **k: {})
    assert nothing["source"] == "none" and nothing["rows"] == [] and "連外也沒抓到" in nothing["reason"]


def test_close_series_as_of_reads_local_up_to_that_day_and_never_goes_online(tmp_path) -> None:
    """回看視角：本機照 bar_date ≤ T 取；本機沒有就說沒有——不連外（連外只有現在的價，INV-6）。"""
    from datetime import date as _d

    from webapp.materialize import _close_series

    conn = _price_db(tmp_path, {"AAA": _bars("2026-01-05", 200)})
    got = _close_series("AAA", conn=conn, as_of=_d(2026, 3, 2), fetch=lambda *a, **k: 1 / 0)
    assert got["source"] == "local" and got["rows"][-1]["session_date"] <= "2026-03-02"
    missing = _close_series("ZZZ", conn=conn, as_of=_d(2026, 3, 2), fetch=lambda *a, **k: 1 / 0)
    assert missing["source"] == "none" and "INV-6" in missing["reason"]


def test_price_sources_line_names_every_online_and_missing_ticker() -> None:
    from webapp.materialize import price_sources_line

    line = price_sources_line({"A": "local", "B": "online", "C": "none", "D": "local"})
    assert line == "價格來源：本機 2 檔／連外 1 檔（B）／都沒有 1 檔（C）"


def test_price_top_rides_in_the_artifact_but_not_in_freshness() -> None:
    from webapp.materialize import build_price_top

    top = build_price_top({"rows": _bars("2026-01-05", 200), "source": "local"})
    with_top, without = materialize_view(fake_view(), price_top=top), materialize_view(fake_view())
    assert with_top["price_top"]["current"]["value"] == top["current"]["value"] and without["price_top"] is None
    assert with_top["freshness_identity"] == without["freshness_identity"], "價格動了不算認知變了"
    validate_artifact("TEST", with_top)


def test_vocabularies_carry_price_top_words_and_keep_the_last_no_page_list(tmp_path) -> None:
    """`no_page`：算過宇宙的那一輪寫下名單；只物化幾檔的那一輪沿用上一份（不是清空）；從沒算過＝as_of None（說不出，不是沒有）。"""
    from webapp.materialize import PRICE_SOURCES, no_page_entry, write_vocabularies

    store = ArtifactStore(tmp_path)
    first = json.loads(write_vocabularies(store).read_text(encoding="utf-8"))
    assert first["no_page"]["as_of"] is None and first["no_page"]["tickers"] == {}
    assert [w["key"] for w in first["price_top"]["windows"]] == ["3m", "1y", "3y"]
    assert first["price_top"]["default_window"] == "1y" and first["price_top"]["sources"] == PRICE_SOURCES
    written = json.loads(write_vocabularies(store, no_page=no_page_entry({"NVDA": "co:nvidia"})).read_text(
        encoding="utf-8"))
    assert written["no_page"]["tickers"] == {"NVDA": {"company_id": "co:nvidia"}}
    kept = json.loads(write_vocabularies(store).read_text(encoding="utf-8"))
    assert kept["no_page"] == written["no_page"]


# ---------------------------------------------------------------------------
# 三條線卡與快篩進每日物化（Phase 9C Step 9C.2）
# ---------------------------------------------------------------------------

def _ok_card_view(name: str = "CASE.A", **over) -> dict:
    """`card_view` 回的 ok 那一份：9B 的計算核現算（夾具的匿名假設檔）＋帳上那一版的卡頭與過期判定。"""
    from alpha import three_lines as core
    from tests import fixtures_three_lines as fx

    view = {**core.compute_card(fx.case_spec(name), fx.case_market(name)), "status": "ok", "card_id": "tl_0123456789abcdef",
            "revision": 2, "created_at": "2026-12-07T03:00:00+00:00", "revision_reason": "新一季財報進來、改現金三項",
            "check_summary": {"explained": {}, "reconciliation": []},
            "stale": {"state": "newer_filing", "detail": "Engine C 已經有 2026-12-31 這一期的財報數字",
                      "balance_sheet_period_end": "2026-09-30", "newest_period_end": "2026-12-31",
                      "price": {"as_of": "2026-12-04", "age_days": 3, "stale_after_days": 14, "stale": False}}}
    view.update(over)
    return view


def _screen_row(ticker: str) -> dict:
    from alpha import three_lines as core

    cells = {key: core.cell(key, absence_kind="provider_missing", reason="測試：沒有這一格") for key in core.SCREEN_CELLS}
    cells["drawdown_52w"] = core.cell("drawdown_52w", value=-0.31, unit=core.UNIT_FRACTION, as_of="2026-12-08")
    return {"ticker": ticker, "company_id": f"co:{ticker.lower()}", "cells": cells, "consensus_context": {}}


def _lines_ctx(views: dict, *, screen: dict | None = None) -> dict:
    """`_three_lines_context` 的形狀；`card_view` 由 monkeypatch 換成照 `views` 回（測試不碰正式的帳與 Engine C）。"""
    return {"conn": None, "registry": None, "config": {}, "today": datetime(2026, 12, 9).date(),
            "screen_as_of": "2026-12-09", "screen_rows": screen if screen is not None else {t: _screen_row(t) for t in views}}


@pytest.fixture()
def fake_cards(monkeypatch):
    from alpha.providers import three_lines as tl

    views: dict = {}

    def card_view(ticker, **kwargs):
        found = views.get(ticker)
        if isinstance(found, Exception):
            raise found
        return found or {"status": "no_card", "absence_kind": "not_yet_recorded", "reason": "這一檔還沒有三條線卡"}

    monkeypatch.setattr(tl, "card_view", card_view)
    return views


def test_an_ok_card_is_four_blocks_in_story_order_that_pass_the_story_whitelist(fake_cards) -> None:
    from alpha.narrative import story_page
    from alpha.three_lines_page import CARD_BLOCK_PLACES
    from webapp.materialize import _page_three_lines

    fake_cards["CASE.A"] = _ok_card_view()
    out = _page_three_lines("CASE.A", _lines_ctx(fake_cards))
    card = out["card"]
    assert card["status"] == "ok" and card["revision"] == 2 and card["card_id"] == "tl_0123456789abcdef"
    assert [(b["section"], b["title"]) for b in card["blocks"]] == list(CARD_BLOCK_PLACES)
    for block in card["blocks"]:
        root, findings = story_page.parse_fragment(block["html"])
        assert not findings and not story_page.whitelist_problems(root)
    # 卡頭幾個欄位：現價日期照卡自己的（快照那一根），財報期舊了＝可能過期；現價不舊
    assert card["price_as_of"] == "2026-12-04" and card["price_stale"] is False
    assert card["stale_state"] == "newer_filing" and card["possibly_stale"] is True
    assert card["track"] == {"value": "b_track", "label": "B 軌"}
    assert out["screen"]["as_of"] == "2026-12-09" and list(out["screen"]["cells"]) == list(_screen_row("X")["cells"])


@pytest.mark.parametrize("view, status, kind", [
    (None, "no_card", "not_yet_recorded"),
    ({"status": "unreadable", "absence_kind": "invalidated", "reason": "帳上那一版不符合契約", "card_id": "tl_x", "revision": 1},
     "unreadable", "invalidated"),
    (RuntimeError("disk I/O error"), "not_computed", "upstream_unavailable"),
])
def test_card_states_are_named_never_an_empty_box(fake_cards, view, status, kind) -> None:
    """還沒有卡、帳上那一版讀不懂、這一輪算不出來——三句不同的話（L12），而且整份物化照寫（一檔不擋整批）。"""
    from webapp.materialize import THREE_LINES_CARD_STATUS, _page_three_lines

    if view is not None:
        fake_cards["CASE.A"] = view
    card = _page_three_lines("CASE.A", _lines_ctx({"CASE.A": None}))["card"]
    assert card["status"] == status and card["absence_kind"] == kind and card["reason"] and "blocks" not in card
    assert status in THREE_LINES_CARD_STATUS


def test_a_card_fragment_outside_the_whitelist_is_unreadable_not_shown(fake_cards, monkeypatch) -> None:
    """片段在物化時先過一次故事頁同一份白名單；沒過＝這一版讀不到（invalidated），不把片段放上畫面。"""
    import alpha.three_lines_page as page
    from webapp.materialize import _page_three_lines

    fake_cards["CASE.A"] = _ok_card_view()
    real = page.card_blocks
    monkeypatch.setattr(page, "card_blocks", lambda view: {**real(view), "q8": '<article class="tl-card"><script>x</script></article>'})
    card = _page_three_lines("CASE.A", _lines_ctx(fake_cards))["card"]
    assert card["status"] == "unreadable" and card["absence_kind"] == "invalidated" and "q8" in card["reason"]
    assert "blocks" not in card


def test_as_of_and_an_unopenable_source_say_not_computed_for_both_cells(fake_cards) -> None:
    """回看視角不算（INV-6：假設檔帳與現價只有現在）；設定或連線開不了＝整批同一句理由。卡與快篩都不印空框。"""
    from webapp.materialize import _page_three_lines, _three_lines_context

    ctx = _three_lines_context(["CASE.A"], as_of=datetime(2026, 6, 30).date())
    out = _page_three_lines("CASE.A", ctx)
    assert out["card"]["status"] == "not_computed" and out["card"]["absence_kind"] == "point_in_time_unavailable"
    assert out["screen"]["absence"]["kind"] == "point_in_time_unavailable"
    broken = _page_three_lines("CASE.A", {"absence": {"kind": "upstream_unavailable", "reason": "Engine C 開不了"}})
    assert broken["card"]["reason"] == broken["screen"]["absence"]["reason"] == "Engine C 開不了"
    missing_row = _page_three_lines("NOPE", {**_lines_ctx(fake_cards), "screen_rows": {}})  # 卡由替身回（不讀正式的帳；R2 F4 複查）
    assert missing_row["screen"]["absence"]["kind"] == "upstream_unavailable"


def test_three_lines_ride_in_the_artifact_home_gets_three_cells_and_freshness_ignores_them(fake_cards) -> None:
    from webapp.materialize import SCREEN_HOME_CELLS, _page_three_lines

    fake_cards["TEST"] = _ok_card_view()
    lines = _page_three_lines("TEST", _lines_ctx(fake_cards))
    with_lines, without = materialize_view(fake_view(), three_lines=lines), materialize_view(fake_view())
    assert with_lines["three_lines"]["card"]["status"] == "ok" and without["three_lines"] is None
    assert list(with_lines["overview"]["screen"]["cells"]) == list(SCREEN_HOME_CELLS)
    assert with_lines["overview"]["screen"]["cells"]["drawdown_52w"]["value"] == -0.31
    assert "screen" not in without["overview"]
    assert with_lines["freshness_identity"] == without["freshness_identity"], "卡與快篩由當天價現算——價格動了不算認知變了"
    validate_artifact("TEST", with_lines)


def test_materialize_many_opens_three_lines_once_and_closes_it(monkeypatch, tmp_path) -> None:
    """快篩整批算一次、連線開一份（不逐檔各開）；跑完關掉——一檔失敗也照關。"""
    import webapp.materialize as mat

    opened, closed, seen = [], [], []
    monkeypatch.setattr(mat, "_three_lines_context", lambda tickers, as_of: opened.append(list(tickers)) or {"tag": "ctx"})
    monkeypatch.setattr(mat, "_close_three_lines", lambda ctx: closed.append(ctx))
    for name in ("readings_context", "candidate_context", "_seat_node_names",
                 "_anchor_context", "_path_context", "_event_context", "_taglines_loaded",
                 "node_labels_zh", "_story_pages_loaded"):
        monkeypatch.setattr(mat, name, lambda *a, **k: None)
    monkeypatch.setattr(mat, "_shared_providers", lambda: (None, None))

    def fake_materialize(ticker, **kwargs):
        seen.append(kwargs["three_lines"])
        if ticker == "BAD":
            raise RuntimeError("壞掉")
        return tmp_path / f"{ticker}.json", {}

    monkeypatch.setattr(mat, "materialize", fake_materialize)
    results = mat.materialize_many(["AAA", "BAD", "CCC"], store=ArtifactStore(tmp_path))
    assert opened == [["AAA", "BAD", "CCC"]] and closed == [{"tag": "ctx"}] and seen == [{"tag": "ctx"}] * 3
    assert [r[2] is None for r in results] == [True, False, True]


def test_three_lines_line_names_stale_unreadable_and_not_computed() -> None:
    """物化結果那一行（INV-3）：可能過期、讀不到、沒算都列名；還沒有卡只計數（那是大多數）；整批沒算不印一百多個代號。"""
    from webapp.materialize import three_lines_line

    states = {"AAA": {"status": "ok", "possibly_stale": True, "screen": "ok"},
              "BBB": {"status": "ok", "possibly_stale": False, "screen": "ok"},
              "CCC": {"status": "no_card", "screen": "ok"}, "DDD": {"status": "unreadable", "screen": "absent"}}
    assert three_lines_line(states) == ("三條線卡：有卡 2 張（可能過期 1：AAA）／還沒有卡 1 檔／讀不到 1 檔（DDD）／這一輪沒算 0 檔"
                                        "；快篩缺席 1 檔（DDD）")
    many = {f"T{i:03d}": {"status": "not_computed", "screen": "absent"} for i in range(12)}
    line = three_lines_line(many)
    assert "這一輪沒算 12 檔（T000、" in line and "T009 等 12 檔）" in line and "T011" not in line


def test_vocabularies_carry_the_three_lines_words(tmp_path) -> None:
    from alpha import three_lines as core
    from webapp.materialize import SCREEN_HOME_CELLS, THREE_LINES_CARD_STATUS, write_vocabularies

    vocab = json.loads(write_vocabularies(ArtifactStore(tmp_path)).read_text(encoding="utf-8"))["three_lines"]
    assert vocab["card_status"] == THREE_LINES_CARD_STATUS and vocab["screen_cell_order"] == list(core.SCREEN_CELLS)
    assert vocab["screen_home_cells"] == list(SCREEN_HOME_CELLS) and [p["section"] for p in vocab["card_block_places"]] == [
        "q6", "q7", "q8", "q12"]
    assert set(SCREEN_HOME_CELLS) <= set(core.SCREEN_CELLS)
