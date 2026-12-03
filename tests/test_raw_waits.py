"""存原文節錄時列叫不醒的語意等待（failure log #138 第 2 次；2026-12-03 使用者「開發項直接做掉」）。

11-09 互動 session 存了日東紡的質疑應答（E-IR，不在 TDnet），碰到層說明條件 ew_0420，watch 卻掛到 12-03——日東紡沒有一手
producer，心跳看不到那份文件，也沒有一步把互動讀到的一手送進語意判定。這裡驗：檔名只照名冊寫明的寫法對（不猜）、
「叫不醒」判的是這一家而不是這條 watch、重放看當天登記在案的、只印不寫。
"""
from __future__ import annotations

from datetime import date

from engine_b import event_watch as ew
from identity.registry import CompanyIdentity, IdentityRegistry


def _registry() -> IdentityRegistry:
    return IdentityRegistry(version=1, companies=(
        CompanyIdentity("co:nitto_boseki", "3110.T", name_aliases=("Nittobo", "日東紡", "Nitto Boseki")),
        CompanyIdentity("co:grand_process", "3131.TWO", name_aliases=("弘塑", "GPTC")),
        CompanyIdentity("co:nan_ya_plastics", "1303.TW", name_aliases=("Nan Ya Plastics",)),
        CompanyIdentity("co:mitsui_kinzoku", "5706.T", name_aliases=("Mitsui Kinzoku", "Mitsui Mining & Smelting")),
    ))


def _watch(wid: str, entities: list[str], *, created: str = "2026-10-07T15:53:36+00:00", status: str = "active",
           closed: str | None = None) -> dict:
    w = {"watch_id": wid, "kind": ew.SEMANTIC_KIND, "entities": entities, "status": status, "created_at": created,
         "condition": f"條件 {wid}", "source_ref": f"layer_note:{wid}#1", "expires": "2027-03-31",
         "action_48h": "重讀那一層"}
    if closed:
        w["closed"] = {"at": closed, "note": "superseded"}
    return w


def test_file_names_match_only_what_the_registry_writes() -> None:
    keys = ew.raw_name_keys(_registry())
    assert ew.raw_entities("nittobo_fy2026_q2_results_presentation_and_qa_2026_11_05_excerpt.txt", keys) == {
        "co:nitto_boseki": "nittobo"}                                        # 名字別名
    assert ew.raw_entities("edinet_3110_hy_fy2026.txt", keys) == {"co:nitto_boseki": "3110"}   # 來源前綴＋代號本體
    assert ew.raw_entities("nitto_boseki_yuho.txt", keys) == {"co:nitto_boseki": "nitto_boseki"}   # slug 跨兩段
    assert ew.raw_entities("mops_3131_fs_3q2026.txt", keys) == {"co:grand_process": "3131"}
    assert ew.raw_entities("digitimes_t_glass_2026_12_01.txt", keys) == {}  # 媒體前綴：對不到就說對不到
    # 名字別名的第一個字不收：「mitsui」名冊只有一家，檔名卻可能是另一家三井（INV-1）
    assert ew.raw_entities("mitsui_chemicals_ir.txt", keys) == {}
    assert "fy2026" not in keys and "2026" not in keys                      # 年份與期別不會撞成代號


def test_replay_counts_what_was_registered_and_not_yet_closed_that_day() -> None:
    open_then = _watch("ew_a", ["co:nitto_boseki"], closed="2026-12-03T01:33:51+00:00", status="consumed")
    closed_before = _watch("ew_b", ["co:nitto_boseki"], closed="2026-11-01T00:00:00+00:00", status="consumed")
    created_after = _watch("ew_c", ["co:nitto_boseki"], created="2026-11-20T00:00:00+00:00")
    assert ew.watching_on(open_then, date(2026, 11, 9))
    assert not ew.watching_on(closed_before, date(2026, 11, 9))
    assert not ew.watching_on(created_after, date(2026, 11, 9))
    assert not ew.watching_on(open_then)                                     # 現在：已收掉
    assert ew.watching_on(created_after)
    # 沒有收掉時戳的終局不算在盯（不猜它哪天收的）
    assert not ew.watching_on(_watch("ew_d", ["co:nitto_boseki"], status="consumed"), date(2026, 11, 9))


def test_unreachable_is_judged_for_this_company_not_for_the_watch() -> None:
    data = {"watches": [
        _watch("ew_0420", ["co:nitto_boseki"]),
        _watch("ew_glass", ["co:nitto_boseki", "co:nan_ya_plastics"]),       # 南亞有 MOPS：is_reachable 判叫得醒
        _watch("ew_3131", ["3131.TWO"]),
        {**_watch("ew_mech", ["co:nitto_boseki"]), "kind": "related_entity_signal"},   # 只列語意型
    ]}
    coverage = frozenset({"1303.TW", "co:nan_ya_plastics", "3131.TWO", "co:grand_process"})
    assert ew.is_reachable(data["watches"][1], coverage)
    rows = ew.raw_waits(["library/raw/nittobo_qa.txt", "library/raw/mops_3131_ar.txt", "library/raw/digitimes_x.txt"],
                        data, registry=_registry(), coverage=coverage, entities=["co:unknown_co"])
    nitto, gptc, media = rows
    assert [w["watch_id"] for w in nitto["entities"][0]["unreachable"]] == ["ew_0420", "ew_glass"]
    assert gptc["entities"][0]["covered"] and gptc["entities"][0]["unreachable"] == [] and gptc["entities"][0]["watching"] == 1
    assert media["entities"] == [] and media["unknown"] == ["co:unknown_co"]
    text = "\n".join(ew.render_raw_waits(rows))
    assert "ew_0420" in text and "沒有一手 producer" in text and "對不到名冊" in text and "不在名冊" in text
    # --all：有 producer 的那一家也列（心跳只抓重訊與申報）
    covered = ew.raw_waits(["library/raw/mops_3131_ar.txt"], data, registry=_registry(), coverage=coverage,
                           include_covered=True)[0]["entities"][0]
    assert [w["watch_id"] for w in covered["unreachable"]] == ["ew_3131"]


def test_manual_entity_and_cli_print_without_writing(monkeypatch, capsys) -> None:
    data = {"watches": [_watch("ew_0420", ["co:nitto_boseki"])]}
    saved = []
    monkeypatch.setattr(ew, "load_watches", lambda *a, **k: data)
    monkeypatch.setattr(ew, "save_watches", lambda *a, **k: saved.append(1))
    monkeypatch.setattr(ew, "primary_coverage", lambda: frozenset())
    monkeypatch.setattr("identity.registry.get_registry", _registry)
    assert ew.main(["raw-waits", "library/raw/some_report.txt", "--entity", "3110.T"]) == 0
    out = capsys.readouterr().out
    assert "co:nitto_boseki（3110.T；檔名「--entity」）" in out and "ew_0420" in out and not saved


def test_cli_refuses_to_print_when_coverage_cannot_be_computed(monkeypatch, capsys) -> None:
    monkeypatch.setattr(ew, "load_watches", lambda *a, **k: {"watches": []})

    def boom() -> frozenset:
        raise OSError("harvest_config 讀不到")

    monkeypatch.setattr(ew, "primary_coverage", boom)
    assert ew.main(["raw-waits", "library/raw/nittobo_qa.txt"]) == 2
    assert "涵蓋面算不出來" in capsys.readouterr().err
