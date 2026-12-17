"""交卷可不同，兩端收到的題目、資料與事前評法須可核對。"""
import hashlib
import json

import pytest

from scripts import research_eval as ev


@pytest.fixture
def case(tmp_path, monkeypatch):
    monkeypatch.setattr(ev, "NOTES", tmp_path)
    folder = tmp_path / "trial" / "case-a"
    packet = folder / "input"
    (packet / "raw").mkdir(parents=True)
    (folder.parent / "criteria.md").write_text("追源，截止 2026-12-01", encoding="utf-8")
    (packet / "PROMPT.md").write_bytes(b"trace")
    (packet / "raw" / "公告.txt").write_bytes(b"original\r\n")
    return folder


def test_same_pack_and_copy_can_be_checked_without_model_or_rewriting(case, capsys):
    import shutil

    assert ev.main(["freeze", str(case)]) == 0
    original = (case / "freeze.json").read_bytes()
    (case / "A.md").write_text("first")
    (case / "B.md").write_text("second")
    assert ev.main(["check", str(case)]) == 0
    assert ev.main(["freeze", str(case)]) != 0
    assert (case / "freeze.json").read_bytes() == original
    copy = case.parent / "new-copy"
    shutil.copytree(case / "input", copy)
    assert ev.main(["check", str(case), "--copy", str(copy)]) == 0
    (copy / "PROMPT.md").write_bytes(b"changed")
    capsys.readouterr()
    assert ev.main(["check", str(case), "--copy", str(copy)]) != 0
    assert "PROMPT.md" in capsys.readouterr().out


def test_drift_reports_every_difference_even_when_counts_match(case, capsys):
    assert ev.main(["freeze", str(case)]) == 0
    capsys.readouterr()
    (case.parent / "criteria.md").write_bytes(b"revised")
    (case / "input" / "PROMPT.md").write_bytes(b"another prompt")
    (case / "input" / "raw" / "公告.txt").unlink()
    (case / "input" / "SEARCH.tsv").write_bytes(b"new")
    assert ev.main(["check", str(case)]) != 0
    result = json.loads(capsys.readouterr().out)
    assert result["missing"] == ["raw/公告.txt"]
    assert result["added"] == ["SEARCH.tsv"]
    assert result["changed"] == ["PROMPT.md"]
    assert result["criteria"] == "changed"


@pytest.mark.parametrize("path", ["input/PROMPT.md", "criteria.md", "input/raw/公告.txt"])
def test_incomplete_inputs_do_not_leave_a_seal(case, path):
    (case.parent if path == "criteria.md" else case).joinpath(path).unlink()
    assert ev.main(["freeze", str(case)]) != 0
    assert not (case / "freeze.json").exists()


def test_answer_in_inputs_rejected_and_unrelated_tree_untouched(case, tmp_path):
    (case / "input" / "raw" / "report.md").write_text("old answer")
    assert ev.main(["freeze", str(case)]) != 0
    assert not (case / "freeze.json").exists()
    assert ev.main(["freeze", str(tmp_path.parent)]) != 0


def test_preexisting_detective_manifest_cannot_prove_prior_criteria(case, capsys):
    packet = case / "input"
    files = {f.relative_to(packet).as_posix(): hashlib.sha256(f.read_bytes()).hexdigest()
             for f in packet.rglob("*") if f.is_file()}
    (case / "freeze.json").write_text(json.dumps({"sha256": files, "case": "old"}))
    assert ev.main(["check", str(case)]) != 0
    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "inputs_only"
    assert result["criteria"] == "unrecorded"
    (case / "freeze.json").write_text("{}")
    assert ev.main(["check", str(case)]) != 0


def test_citations_read_only_frozen_listed_files(case, capsys, monkeypatch):
    from alpha.providers import detective

    packet = case / "input"
    (packet / "MANIFEST.md").write_text("- original.txt\n- missing.txt\n", encoding="utf-8")
    (packet / "raw" / "original.txt").write_text("first buyer")
    (packet / "raw" / "unlisted.txt").write_text("other buyer")
    # 即使現行庫恰好有同名原文，盲測仍須報 no_file。
    monkeypatch.setattr(detective, "RAW_DIR", case)
    (case / "missing.txt").write_text("second buyer")
    report = case / "report.md"
    one = "「first buyer」(original.txt:1)\n"
    report.write_text(one, encoding="utf-8")
    args = ["check", str(case), "--report", str(report)]
    assert ev.main(["freeze", str(case)]) == 0
    assert ev.main(args) == 0
    capsys.readouterr()
    report.write_text(one + "「second buyer」(missing.txt:1)\n"
                      "「other buyer」(unlisted.txt:1)\nSEARCH.tsv:2", encoding="utf-8")
    assert ev.main(args) != 0
    audit = json.loads(capsys.readouterr().out)["quotes"]
    assert audit["checked"] == 3
    assert audit["index_citations"] == ["SEARCH.tsv:2"]
    assert [(item["file"], item["in_manifest"], item["status"]) for item in audit["issues"]] == [
        ("missing.txt", True, "no_file"), ("unlisted.txt", False, "no_file")]
    report.write_text("no quotations here")
    assert ev.main(args) != 0
    report.write_text(one, encoding="utf-8")
    (packet / "raw" / "original.txt").write_text("drift")
    capsys.readouterr()
    assert ev.main(args) != 0
    assert "quotes" not in json.loads(capsys.readouterr().out)
