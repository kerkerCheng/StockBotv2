from hashlib import sha256
import json
import pytest

from scripts.phase10_daily import grouped_reviews, render, source

DAY = "2026-12-19"


def put(folder, name, **fields):
    (folder / f"{name}_{DAY}.json").write_text(json.dumps(fields), encoding="utf-8")


def setup_day(folder):
    body = "## 12-19 Daily\n排程 drain｜研究出錯，未完成\n<script>bad()</script>\n已印的句子\n"
    (folder / f"brief_{DAY}.md").write_text(body, encoding="utf-8")
    put(folder, "brief_send", date=DAY, status="sent", receipt={
        "status": "sent", "total_parts": 1, "sent_parts": 1,
        "brief_digest": sha256(body.encode()).hexdigest(),
    })
    put(folder, "daily_run", date=DAY, run_id="same")
    put(folder, "digest", date=DAY, run_id="same", leads=[dict(text="已印的句子", lead_ids=["q"])],
        events=[dict(text="額外事件", lead_ids=["r"])])
    put(folder, "digest_batch", run_date=DAY, run_id="same", requests=[
        dict(leads=[dict(lead_id="q", title="原文")], radar=[dict(lead_id="r", title="來源")])])


def test_delivery_is_not_research_success(tmp_path):
    setup_day(tmp_path)
    out = render(tmp_path, DAY)
    assert "已核對" in out and "研究出錯" in out and "未辨識五段" in out
    assert "<script>" not in out and "&lt;script&gt;" in out
    assert out.index("已印的句子") < out.index("同批補讀") < out.index("額外事件")
    put(tmp_path, "digest_batch", run_date=DAY, run_id="other")
    out = render(tmp_path, DAY)
    assert "查不到同批摘要" in out and "額外事件" not in out


def test_reject_recomposed_and_partial(tmp_path):
    setup_day(tmp_path)
    path = tmp_path / f"brief_{DAY}.md"
    path.write_text("補寄版", encoding="utf-8")
    with pytest.raises(ValueError):
        render(tmp_path, DAY)
    setup_day(tmp_path)
    receipt = tmp_path / f"brief_send_{DAY}.json"
    info = json.loads(receipt.read_text(encoding="utf-8"))
    info["receipt"]["sent_parts"] = 0
    receipt.write_text(json.dumps(info), encoding="utf-8")
    with pytest.raises(ValueError):
        render(tmp_path, DAY)


def test_shared_fact_retains_both_tests():
    html = grouped_reviews(["**研究回看** 甲｜同一件事。對照原條件｜撤約",
                            "**研究回看** 乙｜同一件事。對照原條件｜禁令"])
    assert html.count("同一件事") == 1
    assert "撤約" in html and "禁令" in html
    assert "href" not in source("r", {"r": {"title": "x"}}, {"r": "javascript:alert(1)"})
    assert "未對上" in source("bad", {}, {})
