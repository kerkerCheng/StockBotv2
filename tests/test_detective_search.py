"""搜尋只衍生定位線索，不擴大包裡能當證據的範圍。"""
from datetime import date

import pytest

from alpha.detective import DocInfo
from alpha.detective_search import index_citations, search_rows
from alpha.providers import briefs, detective, detective_backtest


def test_search_reaches_later_documents_through_a_new_phrase():
    rows = list(search_rows([
        ("early.txt", "2026-01-01", "Supply: ceramic bearings"),
        ("mid.txt", "2026-03-01", "Ceramic bearings\n\nnew rotor housings"),
        ("late.txt", "2026-04-03", "Rotor housings orders deferred"),
        ("zh.txt", "日期不明", "海外產能轉換"),
        ("zh2.txt", "2026-03-05", "產能轉換進度"),
    ]))
    assert "檔 D004 日期不明 zh.txt" in rows
    assert "ceramic bearings→D002" in rows[5]
    assert "D002:1-3" in rows[6] and "rotor housings→D003" in rows[6]
    assert "產能轉換→D005" in rows[8]
    assert "→D001" not in rows[5]  # 同一份的重複不算跨檔


def test_last_pages_long_lines_and_split_tables_can_all_be_searched():
    raw = "Orders grew\n" * 600 + "\nAB27\n\nreplacement on qualification\n" + "x" * 4200 + " FINAL_TOKEN"
    rows = list(search_rows([("book.txt", "日期不明", raw)]))
    assert any("AB27 replacement on qualification" in s and "變" in s for s in rows)
    assert rows[-1].startswith("D001:605-605") and "FINAL_TOKEN" in rows[-1]
    assert all("回查" not in s for s in rows)
    assert max(map(len, rows)) < 430


def test_full_text_is_retained_even_without_hints():
    text = "a" * 345 + "詞組跨越視窗邊界仍可尋找" * 3 + "x" * 500
    rows = list(search_rows([("a.txt", "日期不明", text), ("empty.txt", "日期不明", "")]))
    assert len([s for s in rows if s.startswith("檔 ")]) == 2
    assert all(any(text[n:n + 60] in s for s in rows) for n in range(0, len(text), 45))
    rows = list(search_rows([(str(i), "日期不明", "common wording") for i in range(8)]))
    assert sum("common wording" in s for s in rows) == 8
    assert all("回查" not in s for s in rows)


@pytest.fixture()
def pack(tmp_path, monkeypatch):
    raw = tmp_path / "raw"
    raw.mkdir()
    (raw / "a.txt").write_text("SOURCE: AXT\nnew orders\nNOTE: later account\n2026-11-03 extra\n", encoding="utf-8")
    for n in ("late.txt", "unknown.txt", "unlisted.txt"):
        (raw / n).write_text("outside_material", encoding="utf-8")
    monkeypatch.setattr(detective, "RAW_DIR", raw)

    def scan(companies):
        docs = [DocInfo(name, day, tuple(companies)) for name, day in
                [("a.txt", date(2026, 3, 1)), ("late.txt", date(2026, 11, 1)), ("unknown.txt", None)]]
        return detective.ScanResult(docs=docs, scanned=4)

    monkeypatch.setattr(detective, "scan_raw", scan)
    monkeypatch.setattr(detective, "consensus_lines", lambda *a, **kw: [])
    monkeypatch.setattr(briefs, "raw_record", lambda _: None)
    return tmp_path / "packet"


def test_current_pack_indexes_only_selected_files_and_keeps_original_questions(pack):
    detective.build_pack("AXTI", pack, rows=[])
    text = (pack / "SEARCH.tsv").read_text(encoding="utf-8")
    assert "new orders" in text and "unlisted.txt" not in text
    assert "日期不明 unknown.txt" in text
    prompt = (pack / "PROMPT.md").read_text(encoding="utf-8")
    assert "SEARCH.tsv" in prompt and "禁止引用索引" in prompt
    assert prompt.index("第一輪") < prompt.index("第二輪") < prompt.index("### 循線查證")
    assert "SEARCH.tsv" not in detective.listed_files(pack)


@pytest.mark.parametrize("as_of", [None, date(2026, 5, 1)])
def test_pack_holds_out_comparison_until_after_operating_estimate(pack, monkeypatch, as_of):
    from alpha.providers import sns_questions

    monkeypatch.setattr(sns_questions, "collect", lambda *a: {"questions": []})
    cutoff = as_of
    prompts = []
    for value in ("營收共識 9876.54 億", "營收共識 1234.56 億", ""):
        def consensus(ticker, *, as_of):
            assert as_of == cutoff
            return [value] if value else []

        monkeypatch.setattr(detective, "consensus_lines", consensus)
        detective.build_pack("AXTI", pack, rows=[], as_of=as_of, doc_dates={})
        prompts.append((pack / "PROMPT.md").read_text(encoding="utf-8"))
        comparison = (pack / "COMPARISON.md").read_text(encoding="utf-8")
        assert (value or "沒有資料") in comparison
        assert "COMPARISON.md" not in detective.listed_files(pack)
        assert detective.make_reader(pack)("COMPARISON.md") is None
        assert "Q1 從單位" in prompts[-1] and "主流程最後核對" in prompts[-1]
        assert "9876.54" not in prompts[-1] and "1234.56" not in prompts[-1]
        assert ("target_excluded" in prompts[-1]) == (as_of is None)
        assert (pack / sns_questions.FILE).exists() == (as_of is None)
    assert len(set(prompts)) == 1


def test_backtest_index_is_built_from_packaged_text_only(pack):
    detective.build_pack("AXTI", pack, rows=[], as_of=date(2026, 5, 1), doc_dates={})
    text = (pack / "SEARCH.tsv").read_text(encoding="utf-8")
    assert "new orders" in text
    for term in ("later account", "extra", "outside_material", "unknown.txt", "late.txt"):
        assert term not in text


def test_masked_pack_includes_index_in_residual_check_and_never_reuses_stale_index(pack, monkeypatch):
    detective.build_pack("AXTI", pack, rows=[])
    def reject(texts, entries):
        assert "COMPARISON.md" in texts
        assert "doc-001.txt" in texts["SEARCH.tsv"] and "a.txt" not in texts["SEARCH.tsv"]
        assert "AXT" not in texts["SEARCH.tsv"]
        return {"SEARCH.tsv": {"residual": 1}}
    monkeypatch.setattr(detective_backtest, "leak_check", reject)
    out = detective.build_pack("AXTI", pack, rows=[], as_of=date(2026, 5, 1), doc_dates={}, mask=True)
    assert not (pack / "SNS_QUESTIONS.json").exists()
    assert not (pack / "COMPARISON.md").exists()
    assert out["leaks"] and not (pack / "PROMPT.md").exists() and not (pack / "SEARCH.tsv").exists()


@pytest.mark.parametrize("as_of", [None, date(2026, 5, 1)])
def test_missing_source_prevents_dispatch_of_old_index(pack, as_of):
    detective.build_pack("AXTI", pack, rows=[])
    (detective.RAW_DIR / "a.txt").rename(detective.RAW_DIR / "different.txt")
    with pytest.raises(FileNotFoundError):
        detective.build_pack("AXTI", pack, rows=[], as_of=as_of, doc_dates={})
    assert not (pack / "COMPARISON.md").exists()
    assert not (pack / "PROMPT.md").exists() and not (pack / "SEARCH.tsv").exists()


def test_index_is_not_an_evidence_source(tmp_path, capsys):
    from alpha.cli import main

    report = tmp_path / "REPORT.md"
    report.write_text("見 SEARCH.tsv:12 與 D003:21-23。", encoding="utf-8")
    assert main(["detective", "verify", str(report)]) == 1
    assert "搜尋索引不能作為引文" in capsys.readouterr().out
    assert not index_citations("library/raw/D003.txt:21、report_D003:12")


def test_no_quote_content_or_links_even_after_masking(tmp_path):
    price = tmp_path / "exchange_1234_daily_close_2026_01.txt"
    hidden = tmp_path / "doc-001.txt"
    good = tmp_path / "component_price_list.txt"
    good.write_text("new orders and unit prices", encoding="utf-8")
    # 禁讀檔刻意不建立，證明完全不去讀，連找同詞都不例外。
    index = detective.render_search([(p, "日期不明") for p in [price, hidden, good]],
                                    skip_quotes=frozenset({hidden.name}))
    assert index.count("[行情禁讀]") == 2
    assert "D001:" not in index and "D002:" not in index
    assert "D003:1-1" in index and "unit prices" in index
