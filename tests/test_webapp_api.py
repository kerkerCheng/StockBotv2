"""API 契約：**九種缺席語意不得被壓成一句 unavailable**，以及錯誤回應不吐任何內部資訊。

這裡守的是 Step 5 最容易失守的一條：APP 為了畫面好看，把
`available／partial／missing／not_modeled／not_applicable／review_required／stale／blocked／
刻意不主張` 全部 flatten 成「無資料」。那會讓使用者失去**唯一**能分辨「該去補」與
「這已經是答案」的資訊，而那正是這一層存在的理由。
"""
from __future__ import annotations

import json
import re
from datetime import date, timedelta
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from webapp.api import create_app
from webapp.materialize import materialize_view, write_vocabularies
from webapp.store import ArtifactStore

from test_webapp_materialize import fake_view

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def client(tmp_path):
    store = ArtifactStore(tmp_path)
    store.write(materialize_view(fake_view("READY", price=281.86, quote_unit="USD",
                                           fair_value=223.6034, currency="USD")))
    store.write(materialize_view(fake_view(
        "ABSTAIN", price=5970.0, quote_unit="JPY", fair_value=None,
        absence_kind="deliberate_abstention", readiness_state="blocked",
        blockers=["headline：missing"], reason="刻意不主張目標倍數：126x 錨不住")))
    store.write(materialize_view(fake_view(
        "NOTAPPLIC", price=10.0, quote_unit="GBp", fair_value=None,
        absence_kind="method_not_applicable", readiness_state="blocked",
        blockers=["headline：missing"], reason="本益比法對非正 EPS 無定義")))
    store.write(materialize_view(fake_view(
        "UPSTREAM", price=47.518, quote_unit="GBp", fair_value=None,
        absence_kind="upstream_unavailable", readiness_state="blocked",
        blockers=["headline：missing"], reason="內部 EPS 缺席")))
    write_vocabularies(store)
    return TestClient(create_app(tmp_path))


# ---------------------------------------------------------------------------
# list / overview
# ---------------------------------------------------------------------------

TICKERS = ("READY", "ABSTAIN", "NOTAPPLIC", "UPSTREAM")


def _overviews(client) -> dict[str, dict]:
    """每檔個股端點的 `overview`——首頁的名單、日曆、依層都由這一份組出來（9D.7 起清單不再整份回傳）。"""
    return {t: client.get(f"/api/v1/stocks/{t}").json()["overview"] for t in TICKERS}


def test_the_list_no_longer_returns_the_keys_nobody_reads(client) -> None:
    """Phase 9D Step 9D.7：`stocks`、`groups`、`view_counters`、`group_note` 前端不讀，拆掉；首頁讀的幾段照在。"""
    body = client.get("/api/v1/stocks").json()
    assert body["count"] == 4
    for gone in ("stocks", "groups", "view_counters", "group_note", "opinion_counters"):
        assert gone not in body, gone
    for kept in ("list", "calendar", "by_layer", "unavailable", "buyer_health", "benchmarks", "correlation_warning"):
        assert kept in body, kept


def test_overview_carries_the_fields_the_list_is_built_from(client) -> None:
    row = _overviews(client)["READY"]
    assert row["price"]["value"] == 281.86
    assert row["price"]["quote_unit"] == "USD"
    # ⚠ 2026-09-23（Phase 0 Step 0b.1）：`future_target`／`implied_return` 兩個鍵退役（那把尺）。
    # 卡片現在要的是：現價、短評那一句、readiness。**不得有退役的鍵殘留。**
    for retired in ("future_target", "implied_return", "payoff", "sell_side_target", "target_reached"):
        assert retired not in row, retired
    assert "brief" in row and "our_bet" in row["brief"]
    assert row["readiness"]["state"] == "ready"


def test_list_never_flattens_the_four_absences_into_one_word(client) -> None:
    """四檔各自的缺席理由必須互相可分辨——這是整個 Step 5 語意債的驗收條件。"""
    # ⚠ 2026-09-23（Step 0b.1）：`future_target` 退役。四種缺席語意的載體改成 `primary_attention`
    # ——**同一個主張**（四種缺席不得被壓成一句 unavailable），只是換了它現在住的那一格。
    # 2026-12-12（9D.7）：清單的 `stocks` 拆掉，改讀個股端點的 overview（同一份）。
    kinds = {t: (r["primary_attention"] or {}).get("absence_kind") for t, r in _overviews(client).items()}
    assert kinds["ABSTAIN"] == "deliberate_abstention"
    assert kinds["NOTAPPLIC"] == "method_not_applicable"
    assert kinds["UPSTREAM"] == "upstream_unavailable"
    assert kinds["READY"] is None
    assert len({k for k in kinds.values() if k}) == 3        # 三種語意，三個值


def test_settled_absence_is_marked_so_the_ui_can_stop_asking_for_more_work(client) -> None:
    body = _overviews(client)
    assert body["ABSTAIN"]["primary_attention"]["settled"] is True
    assert body["NOTAPPLIC"]["primary_attention"]["settled"] is True
    assert body["UPSTREAM"]["primary_attention"]["settled"] is False   # 這一個**該**去補上游


def test_settled_absence_does_not_make_readiness_better(client) -> None:
    """「刻意不主張」是答案，但它**不讓 blocked 變成 ready**——那是兩件事。"""
    for ticker in ("ABSTAIN", "NOTAPPLIC", "UPSTREAM"):
        assert client.get(f"/api/v1/stocks/{ticker}").json()["readiness"]["state"] == "blocked"


def test_missing_is_never_rendered_as_zero(client) -> None:
    for ticker in ("ABSTAIN", "NOTAPPLIC", "UPSTREAM"):
        row = client.get(f"/api/v1/stocks/{ticker}").json()["overview"]
        # ⚠ 2026-09-23（Step 0b.1）：三個退役的鍵不得以 0 復活，也不得以空 dict 殘留。
        for retired in ("future_target", "implied_return", "payoff", "target_reached"):
            assert retired not in row, retired
        # 缺席仍然要說得出是哪一種（Missing != Zero 的正面斷言）。
        assert (row["primary_attention"] or {}).get("absence_kind")


def test_quote_units_are_carried_not_normalised(client) -> None:
    """GBp（便士）與 GBP（英鎊）差 100 倍。API 原樣帶單位，**不換算、不省略**。"""
    row = _overviews(client)["UPSTREAM"]
    assert row["price"]["value"] == 47.518
    assert row["price"]["quote_unit"] == "GBp"


def test_correlation_warning_appears_on_both_surfaces(client) -> None:
    """相關性警語每天都要講一次——清單與明細都要，不因每天一樣而省略。"""
    assert "同一個賭注" in client.get("/api/v1/stocks").json()["correlation_warning"]
    assert "同一個賭注" in client.get("/api/v1/stocks/READY").json()["correlation_warning"]


# ---------------------------------------------------------------------------
# detail
# ---------------------------------------------------------------------------

def test_detail_returns_the_stored_analyst_view_without_the_keys_nobody_reads(client) -> None:
    """個股頁回傳存檔的 view；9D.7 起 `VIEW_KEYS_NOT_STORED` 那幾個鍵不寫進檔——頂層 `readiness` 照在。"""
    from webapp.materialize import VIEW_KEYS_NOT_STORED

    body = client.get("/api/v1/stocks/READY").json()
    for key in ("headline", "why", "research", "entry", "refresh"):
        assert key in body["view"], key
    for key in VIEW_KEYS_NOT_STORED:
        assert key not in body["view"], key
    assert body["readiness"]["state"]


def test_blocker_details_say_which_layer_and_why(client) -> None:
    readiness = client.get("/api/v1/stocks/ABSTAIN").json()["readiness"]
    detail = readiness["blocker_details"][0]
    assert detail["panel"] == "headline"
    assert detail["absence_kind"] == "deliberate_abstention"
    assert detail["settled"] is True
    assert "錨不住" in detail["reason"]
    assert len(readiness["blocker_details"]) == len(readiness["blockers"])


def test_entry_is_optional_and_never_counts_as_a_blocker(client) -> None:
    readiness = client.get("/api/v1/stocks/READY").json()["readiness"]
    assert readiness["state"] == "ready"
    assert readiness["blockers"] == []
    assert readiness["optional_unavailable"] == ["entry：missing"]


# ---------------------------------------------------------------------------
# meta：字彙不是 APP 自己維護的第二份
# ---------------------------------------------------------------------------

def test_meta_serves_the_materialized_vocabulary(client) -> None:
    body = client.get("/api/v1/meta").json()
    vocab = body["vocabularies"]
    assert "deliberate_abstention" in vocab["absence_kinds"]
    assert "deliberate_abstention" in vocab["settled_absence_kinds"]
    assert set(vocab["accounting_basis_display"]) >= {"gaap", "non_gaap"}


def test_accounting_basis_label_never_claims_a_standard_the_authority_cannot_support(client) -> None:
    """澳洲／日本／英國公司在 ledger 裡都寫 `gaap`。label **不得**讓人以為系統宣稱它們用 US GAAP。"""
    display = client.get("/api/v1/meta").json()["vocabularies"]["accounting_basis_display"]
    label = display["gaap"]["label"]
    for forbidden in ("US GAAP", "美國會計準則", "IFRS", "AASB", "日本基準"):
        assert forbidden not in label, (forbidden, label)
    assert "as reported" in label.lower() or "法定" in label
    assert "不主張" in display["gaap"]["note"]


def test_meta_is_honest_when_the_vocabulary_was_never_materialized(tmp_path) -> None:
    body = TestClient(create_app(tmp_path)).get("/api/v1/meta").json()
    assert body["vocabularies"] is None
    assert "materialize" in body["vocabularies_reason"]


def test_meta_declares_what_the_app_does_not_do(client) -> None:
    body = client.get("/api/v1/meta").json()
    joined = "".join(body["not_offered"])
    for promise in ("寫入端點", "runtime LLM", "部位尺寸", "排序"):
        assert promise in joined, promise


# ---------------------------------------------------------------------------
# security / error shape
# ---------------------------------------------------------------------------

def test_errors_never_leak_paths_tracebacks_or_credentials(client) -> None:
    for path in ("/api/v1/stocks/NOPE", "/nope", "/static/../api.py", "/static/secrets"):
        response = client.get(path)
        assert response.status_code in (404, 503)
        text = response.text
        for leak in ("Traceback", "library/private", "library\\private", "C:\\", "/Users/",
                     "site-packages", "password", "token"):
            assert leak not in text, (path, leak)


def test_a_mega_without_a_page_is_no_page_not_unreadable(tmp_path) -> None:
    """Phase 9C 第 6 題：大買家沒有敘事時物化刻意不產頁——API 回 `no_page`（404），不是「讀不到」（503）；
    名單外的缺頁、以及名單內但檔案壞掉的，照舊是讀不到（L12：兩種沒有不同形）。"""
    from webapp.materialize import no_page_entry

    store = ArtifactStore(tmp_path)
    store.write(materialize_view(fake_view("READY")))
    write_vocabularies(store, no_page=no_page_entry({"NVDA": "co:nvidia", "MSFT": "co:microsoft"}))
    store.path_for("MSFT").write_text("{half", encoding="utf-8")
    client = TestClient(create_app(tmp_path))
    nvda = client.get("/api/v1/stocks/NVDA")
    assert nvda.status_code == 404 and nvda.json()["error"]["kind"] == "no_page"
    assert nvda.json()["error"]["company_id"] == "co:nvidia" and "大買家" in nvda.json()["error"]["reason"]
    for ticker in ("NOPE", "MSFT"):
        other = client.get(f"/api/v1/stocks/{ticker}")
        assert other.status_code == 503 and other.json()["error"]["kind"] == "artifact_unavailable", ticker


def test_an_unexpected_exception_returns_a_fixed_shape_not_its_message(client, monkeypatch) -> None:
    """未預期例外的訊息可能含檔案路徑或查詢內容——**一律不得回給用戶端**。

    這條同時是上面那條的補集：`/nope` 走的是 `HTTPException` 處理器，這裡走的是
    catch-all 處理器。少了它，catch-all 那一段就沒有任何測試看得到（L14：未量測的機制）。
    """
    from webapp.store import ArtifactStore

    secret = "boom at " + str(ROOT / "library" / "private" / "alpha" / "valuation" / "COHR.jsonl")

    def explode(self):
        raise RuntimeError(secret)

    monkeypatch.setattr(ArtifactStore, "tickers", explode)
    # `raise_server_exceptions=False` ＝ 用真實用戶端會看到的行為。Starlette 的
    # `ServerErrorMiddleware` 會先把 handler 產出的回應送出去、再把例外往上丟給 server 記 log；
    # TestClient 預設把那個 re-raise 也丟給測試，於是看不到使用者實際收到的東西。
    client = TestClient(client.app, raise_server_exceptions=False)
    response = client.get("/api/v1/stocks", headers={"accept": "application/json"})
    assert response.status_code == 500
    body = response.json()["error"]
    assert body == {"kind": "internal_error", "status": 500, "message": "request failed"}
    assert "boom" not in response.text and "library" not in response.text


def test_static_assets_are_an_allowlist(client) -> None:
    for name in ("index.html", "app.js", "styles.css", "story.css"):
        assert client.get(f"/static/{name}").status_code == 200
    for name in ("api.py", "..%2fapi.py", "secrets.json", ".meta.json"):
        assert client.get(f"/static/{name}").status_code == 404


def test_security_headers_are_present_on_every_response(client) -> None:
    for path in ("/", "/static/app.js", "/api/v1/stocks", "/api/v1/stocks/READY"):
        headers = client.get(path).headers
        assert headers["cache-control"] == "no-store"
        assert headers["x-frame-options"] == "DENY"
        assert "frame-ancestors 'none'" in headers["content-security-policy"]


def test_no_response_ever_contains_a_private_path(client) -> None:
    for path in ("/api/v1/stocks", "/api/v1/stocks/READY", "/api/v1/meta"):
        text = client.get(path).text
        assert "library/private" not in text
        assert "library\\\\private" not in text


def test_public_bind_requires_an_explicit_opt_in(monkeypatch) -> None:
    from webapp.api import bind_host

    monkeypatch.setenv("STOCKBOT_APP_HOST", "0.0.0.0")
    monkeypatch.delenv("STOCKBOT_APP_ALLOW_PUBLIC_BIND", raising=False)
    with pytest.raises(RuntimeError, match="裸露 origin"):
        bind_host()
    monkeypatch.setenv("STOCKBOT_APP_ALLOW_PUBLIC_BIND", "1")
    assert bind_host() == "0.0.0.0"
    monkeypatch.delenv("STOCKBOT_APP_HOST")
    assert bind_host() == "127.0.0.1"


# ---------------------------------------------------------------------------
# 前端：只改資訊階層，不產生新的 summary judgment
# ---------------------------------------------------------------------------

def test_frontend_contains_no_arithmetic_on_research_numbers() -> None:
    """UI 不得自己算 gap／報酬／年化。允許的只有排版（toLocaleString）與 ×100 的百分比呈現。"""
    source = (ROOT / "webapp" / "static" / "app.js").read_text(encoding="utf-8")
    for token in ("fair_value /", "/ price", "* target", "Math.pow", "365.25", "** (",
                  "value - ", "value / "):
        assert token not in source, token


def test_frontend_reads_its_vocabulary_from_the_api() -> None:
    source = (ROOT / "webapp" / "static" / "app.js").read_text(encoding="utf-8")
    assert "VOCAB.absence_kinds" in source
    # ⚠ 2026-10-08：`VOCAB.accounting_basis_display`（共識的口徑名）隨「完整細節」與「市場預測什麼」拿掉——個股頁不再印
    # 共識的原始數字（使用者：「給機器看的不用顯示出來」）；字彙留在 API 給 artifact 的消費者，前端不留第二份。
    # 前端只允許一份**縮寫標籤**對照（畫面寬度所需），完整說明一律來自 API。
    assert source.count("ABSENCE_SHORT") <= 3


def test_frontend_never_hardcodes_a_hurdle_or_target_multiple() -> None:
    source = (ROOT / "webapp" / "static" / "app.js").read_text(encoding="utf-8")
    for token in ("0.10", "0.15", "0.20", "target_pe", "hurdle =", "assumeMultiple"):
        assert token not in source, token


def test_index_html_loads_no_external_resource() -> None:
    html = (ROOT / "webapp" / "static" / "index.html").read_text(encoding="utf-8")
    for token in ("http://", "https://", "cdn.", "googleapis"):
        assert token not in html, token


# ---------------------------------------------------------------------------
# 白話別名（2026-09-08 使用者：「全部是內部術語，基本上看不懂」）
# ---------------------------------------------------------------------------

def test_plain_labels_are_served_from_the_api_not_a_second_frontend_table(client) -> None:
    """白話別名的家只有一個：read model 的 contracts → `.meta.json` → API。

    ⚠ 先前 `absence_kind` 的短標籤是 app.js 裡的硬編碼表——那是 L16 說的重造品：
    字彙一改它就開始偏離，而且不會有東西報錯。
    """
    vocab = client.get("/api/v1/meta").json()["vocabularies"]
    for key in ("plain_panel_titles", "plain_line_labels", "plain_absence_short", "plain_readiness"):
        assert key in vocab, key
    assert "price_series_note" not in vocab          # 9C.6：舊走勢圖（`priceFigure`）拆掉，那句說明沒有讀者了
    assert vocab["plain_absence_short"]["deliberate_abstention"] == "刻意不下判斷"
    assert set(vocab["plain_absence_short"]) == set(vocab["absence_kinds"]), (
        "短標籤與完整說明必須涵蓋同一組字彙——少一個就會有一格顯示裸 key"
    )
    source = (ROOT / "webapp" / "static" / "app.js").read_text(encoding="utf-8")
    # ⚠ 禁的是「當成現行對照表使用」，不是提到這個名字——app.js 刻意留著一行移除紀錄，
    #    那正是防止它被重新加回來的剎車（同 AGENTS 對已拔除訊號字彙的處理）。
    for usage in ("const ABSENCE_SHORT", "ABSENCE_SHORT["):
        assert usage not in source, f"前端不得再維護第二份缺席字彙對照表：{usage}"
    assert "VOCAB.plain_absence_short" in source


def test_plain_labels_never_claim_more_than_the_vocabulary_does() -> None:
    """白話化**不得順手加上 authority 沒有的東西**（同 `accounting_basis` 那條）。"""
    from briefing.analyst_view.contracts import PLAIN_ABSENCE_SHORT, PLAIN_READINESS

    joined = " ".join(PLAIN_ABSENCE_SHORT.values()) + " ".join(
        f"{v['label']}{v['note']}" for v in PLAIN_READINESS.values())
    for overclaim in ("建議", "推薦", "安全", "值得買", "該買"):
        assert overclaim not in joined, f"白話別名不得宣稱 authority 沒有的東西：{overclaim}"
    # 「可以買」只准以否定形式出現——那句話正是這一欄最容易被誤讀的地方。
    assert "不是「可以買」的意思" in PLAIN_READINESS["ready"]["note"]
    assert joined.count("可以買") == joined.count("不是「可以買」")


def test_single_stock_page_is_the_header_and_the_story_page_only(client) -> None:
    """2026-10-08 使用者：「舊有的資訊非必要的就拿掉，除非是給我看的；給機器看的不用顯示出來」——頁尾四張卡與「稽核」
    「完整細節」兩個大展開拿掉（不是收起來，是拿掉）。2026-11-26 起單檔頁＝頁首＋故事頁框架（`stockPage`）；2026-11-28 使用者
    「刪」舊版（頁首＋十三塊，`#/old/`）。人讀的內容拆進故事各節（`systemPieces`；同日「系統裡的它」那一節拿掉），給查核用的
    留在 artifact 與 API。"""
    source = (ROOT / "webapp" / "static" / "app.js").read_text(encoding="utf-8")
    block = source.split("async function renderDetail", 1)[1]
    block = re.split(r"\n(?:async )?function ", block, maxsplit=1)[0]
    assert "stockPage(payload, view)" in block and "headerLine(payload)" in block
    assert "priceTopBlock(payload)" in block and "statusLine(view)" in block      # 2026-12-09 Phase 9C Step 9C.3
    assert "drill(" not in block, "頁面層不再有大展開（稽核／完整細節）"
    for gone in ("numbersStrip", "argumentCard", "readingsCard", "downsideCard", "conclusionCard", "blockerCard",
                 "threeQuestionsCard", "versusMarketCard", "pageFillCard", "blockCells", "renderHeadline", "renderBet",
                 "renderFundamental", "renderResearch", "renderReadiness", "renderFreshness", "priceCard",
                 "briefCard", "schemaFirstScreen", "schemaBlock", "blockVisuals", "blockDetail", "numbersDrill",
                 "questionPart", "basisRow", "plainPanel"):
        assert f"function {gone}(" not in source, f"{gone} 應已拿掉"
    assert "'#/old/'" not in source and "old-page" not in source, "舊版個股頁的連結應已拿掉"
    # 2026-12-09（Phase 9C Step 9C.3）：頂端一塊走勢圖與現價（`priceTopBlock`，一頁只有這一個現價）＋一行狀態（`statusLine`）。
    # 同日讀① 修訂：每一檔同一個骨架——短版（`shortPage`：短故事、三條線一列、快篩、在等什麼）在上，長版故事裡只拆進
    # 同一個賭注還有誰、讀圖一行、卡四塊（`systemPieces`）；燈只在頂端那一排、和系統對不上的不上頁
    system = source.split("function systemPieces(", 1)[1].split("\n}\n", 1)[0]
    shallow = source.split("function shortPage(", 1)[1].split("\n}\n", 1)[0]
    for owner in ("sharedBetLines(row)", "rideReadingLine(payload, view)", "cardPieces(payload)"):
        assert owner in system, f"長版故事少了 {owner}"
    for owner in ("betLines(row)", "priceRow(payload", "screenBlock(payload)", "confirmBrief(row)",
                  "disproofBrief(view)", "downsideDetail(view)"):
        assert owner in shallow, f"短版少了 {owner}"
    for gone in ("questionNumbers(", "storyGapLines(", "lampsBlock("):
        assert gone not in system and gone not in shallow, gone
    for gone in ("priceFigure(", "timelineDetail(", "chainDetail(", "'priced_in'", "'in_numbers'"):
        assert gone not in system and gone not in shallow, gone
    # 存著的舊連結轉到新版，不印「讀不到」
    route = source.split("async function route(", 1)[1].split("\n}\n", 1)[0]
    assert "target.startsWith('old/')) window.location.replace(" in route


def test_price_series_is_context_not_a_signal(client) -> None:
    """單檔頁的走勢圖是脈絡：不得出現任何動能指標或買賣語言。9C.3 起一頁只有頂端那一塊（`priceTopBlock`／`priceTopHead`）；
    舊走勢圖 `priceFigure` 與它那句說明 `PRICE_SERIES_NOTE` 9C.6 拆掉。"""
    source = (ROOT / "webapp" / "static" / "app.js").read_text(encoding="utf-8")
    assert "function priceFigure(" not in source
    for name in ("priceTopBlock", "priceTopHead"):
        block = source.split(f"function {name}(", 1)[1]
        block = re.split(r"\n(?:async )?function ", block, maxsplit=1)[0]
        for banned in ("sma", "SMA", "rsi", "RSI", "macd", "MACD", "均線", "突破"):
            assert banned not in block, f"走勢圖不得帶動能指標：{banned}（{name}）"


def test_no_row_ever_defers_to_an_expansion_that_does_not_exist() -> None:
    """「見下方展開」是這一輪回饋的正中紅心：那句話什麼都沒說，**而且假裝有下文**。

    2026-09-08 使用者原話：「感覺很多地方你就只是收乾淨而寫『見展開』」。事發位置是
    `renderRow`——值是結構化物件時它印「見下方展開」，而底下並沒有那個展開。

    ⚠ 2026-10-08：`renderRow`／`structuredText`（完整細節的逐格列）隨那個大展開拿掉；2026-12-10（Phase 9C Step 9C.6）
    三題的「數字與出處」（`tqNumbers`／`detailList`）也拆掉——結構化的值不再上頁。仍然**沒有任何一條路徑會產生「請看別處」**。

    ⚠ 禁的是它**當成畫面文字**（單引號字串），不是提到這四個字——註解裡刻意留著
    這段歷史，那正是防止它被寫回來的剎車。
    """
    source = (ROOT / "webapp" / "static" / "app.js").read_text(encoding="utf-8")
    assert "'見下方展開'" not in source, "又出現「見下方展開」——那是把問題推給一個不存在的展開"


def test_market_numbers_on_the_page_are_only_what_the_market_says() -> None:
    """⚠ 2026-09-23（Phase 0 Step 0b.1b，C／H 組）：「我們估／市場共識／我們比市場」四欄表——內部預測與相減隨 FY+1
    因果橋退役，表跟著退役。⚠ 2026-10-08：「市場預測什麼」卡（`versusMarketCard`）隨稽核區拿掉；2026-12-10（Phase 9C
    Step 9C.6）兩個本益比那一段（`marketMultiples`）也拆掉（「已定價嗎」改由三條線卡回答）。**不得再長出「我們估」「我們比市場」。**
    """
    source = (ROOT / "webapp" / "static" / "app.js").read_text(encoding="utf-8")
    for retired in ("const COMPARE_ROWS", "'我們估'", "'我們比市場'", "function reverseBridgeBlock", "opinion_stance"):
        assert retired not in source, f"退役的比較表不得復活：{retired}"


def test_each_block_has_at_most_one_expansion_and_none_is_nested() -> None:
    """2026-09-08 使用者原話：「太多展開」——展開裡不得再套展開。2026-10-08 起頁面層沒有大展開（稽核、完整細節拿掉），
    展開只住在塊底下：每個塊的展開函式各一個 `drill()`，展開裡用的 helper 一個都不開展開（有標題就用 `group-title`）。"""
    source = (ROOT / "webapp" / "static" / "app.js").read_text(encoding="utf-8")

    def body(name: str) -> str:
        part = source.split(f"function {name}(", 1)[1]
        return re.split(r"\n(?:async )?function ", part, maxsplit=1)[0]

    # 9C.6 拆掉 chainDetail／seatsDetail／questionNumbers／timelineDetail 與只在它們裡面用的 helper；留下的照守
    assert body("downsideDetail").count("drill(") == 1, "downsideDetail 只准有一個展開"
    assert "drill(" not in body("argumentSection"), "argumentSection 在展開裡，不得再開展開"
    assert "drill(" not in body("renderDetail")


# ---------------------------------------------------------------------------
# 分段與常駐計數器（2026-09-10）
# ---------------------------------------------------------------------------

#: 分組夾具：有候選列的檔都在同一天重看（日曆同一天的順序＝組序、組內字母序），每檔都押同一層（「依層」攤開／收合讀組）
WATCH_DAY = (date.today() + timedelta(days=3)).isoformat()
RIDE = {"node": "tech:x", "node_name": "X layer"}


def _with_candidate(view, derived=None, label=None, absence_kind=None):
    """在 fake view 上掛一個候選面板（形狀照 production：`candidate:state` 那一格的值是 `derive_row` 的列）＋押的層。"""
    if derived is not None:
        datum = {"key": "candidate:state", "status": "available",
                 "value": {"derived": derived, "derived_label": label, "watch": {"until": WATCH_DAY, "status": "pending"}}}
        panel = {"key": "candidate", "status": "available", "absence_kind": None,
                 "lines": [{"key": "candidate:state", "datum": datum}]}
    else:
        datum = {"key": "candidate:state", "value": None, "status": "missing", "absence_kind": absence_kind,
                 "reason": "沒有敘事、也沒有持有"}
        panel = {"key": "candidate", "status": "missing", "absence_kind": absence_kind,
                 "lines": [{"key": "candidate:state", "datum": datum}]}
    bet = {"key": "bet", "status": "available", "lines": [{"key": "rides", "datum": {"value": [RIDE]}}]}
    return {**view, "candidate": panel, "bet": bet}


def _same_day(body) -> list[str]:
    day = next(d for d in body["calendar"]["dates"] if d["date"] == WATCH_DAY)
    return [s["ticker"] for s in day["stocks"]]


def _layer(body) -> dict:
    return next(layer for layer in body["by_layer"]["layers"] if layer["node"] == RIDE["node"])


@pytest.fixture()
def grouped(tmp_path):
    """五檔、五種候選狀態，ticker 刻意與組序反著取——組序若被字母序蓋掉就看得出來。"""
    store = ArtifactStore(tmp_path)
    for ticker, derived, label, kind in (("AAA", "pass", "不要", None), ("BBB", "not_multiple", "非倍率候選", None),
                                         ("CCC", None, None, "not_yet_recorded"), ("DDD", "missing", "缺 X", None),
                                         ("EEE", "missing", "缺 X", None), ("ZZZ", "held", "已持有", None),
                                         ("YYY", None, None, "upstream_unavailable")):
        store.write(materialize_view(_with_candidate(fake_view(ticker), derived, label, kind)))
    write_vocabularies(store)
    return TestClient(create_app(tmp_path)), tmp_path


def test_groups_follow_the_vocabulary_order_and_the_order_inside_a_group_is_alphabetical(grouped) -> None:
    """2026-10-07 使用者指示：照候選狀態分組——研究花最多時間的在上、判斷「不要」的在最後。

    分組**不是排序**：`AGENTS.md` 不得輸出跨檔全序或首選，所以組內一律字母序；組序是閱讀順序，順序與中文
    只有 `alpha.candidates.LIST_GROUPS` 那一份（經 `.meta.json`），API 不另抄。9D.7 起清單的 `stocks`／`groups` 拆掉，
    同一份分組由還在讀它的兩段守：日曆同一天照組序、「依層」攤開持有／可開／缺 X、其餘照組序收合計數。"""
    from alpha.candidates import LIST_GROUP_LABELS

    client, _ = grouped
    body = client.get("/api/v1/stocks").json()
    assert _same_day(body) == ["ZZZ", "DDD", "EEE", "BBB", "AAA"]        # 持有 → 缺 X（組內字母序）→ 非倍率 → 不要
    layer = _layer(body)
    assert layer["tickers"] == ["ZZZ", "DDD", "EEE"]
    # 沒寫敘事與這次沒讀到是兩組（L12）；收合組的中文照字彙表
    assert [(o["group"], o["count"]) for o in layer["others"]] == [
        ("no_narrative", 1), ("not_multiple", 1), ("pass", 1), ("unavailable", 1)]
    assert all(o["label"] == LIST_GROUP_LABELS[o["group"]] for o in layer["others"])
    assert "不是名次" in body["by_layer"]["note"] and "不是名次" in body["calendar"]["note"]


def test_group_is_copied_from_the_candidate_panel_not_re_derived_in_the_app(grouped) -> None:
    """分組照抄候選面板（與候選板同一個推導；materialize 端寫進 overview）——APP 自己判就是 L16 的重造品。"""
    client, _ = grouped
    layer = _layer(client.get("/api/v1/stocks").json())
    shown = {o["group"]: o["count"] for o in layer["others"]}
    for ticker in ("AAA", "BBB", "CCC", "DDD", "EEE", "YYY", "ZZZ"):
        group = client.get(f"/api/v1/stocks/{ticker}").json()["overview"]["candidate"]["list_group"]
        assert ticker in layer["tickers"] or shown.get(group), ticker


def test_old_artifacts_are_flagged_and_a_missing_vocabulary_means_no_grouping(grouped) -> None:
    """2026-10-07 之前 materialize 的頁沒有候選狀態——是 artifact 太舊，不得被歸進「沒寫敘事」；
    字彙表讀不到就不分組（整份字母序），不在 API 補一份字彙（L16）。"""
    client, directory = grouped
    path = directory / "AAA.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    del payload["overview"]["candidate"]
    from webapp.contracts import canonical_digest

    payload["content_digest"] = canonical_digest(payload)
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    body = client.get("/api/v1/stocks").json()
    assert _same_day(body)[-1] == "AAA"                                  # 太舊的排在最後一組
    assert _layer(body)["others"][-1]["group"] == "stale_artifact"
    assert "重跑 materialize" in _layer(body)["others"][-1]["label"]
    (directory / ".meta.json").unlink()
    body = client.get("/api/v1/stocks").json()
    assert _same_day(body) == ["AAA", "BBB", "DDD", "EEE", "ZZZ"]        # 不分組：整份照字母序
    assert body["by_layer"]["layers"] == [] and body["by_layer"]["hidden_layers"] == 1   # 沒有組可攤開，層照數不丟


def test_retired_plain_strings_and_number_jumps_stay_gone(client) -> None:
    """Phase 9C Step 9C.6：名詞解釋（層／插槽）、「已定價嗎」與四盞燈的白話、三個字跳到「數字與出處」——印它們的區塊
    9C.3 起不上頁，連同字串的出貨一起拆。使用者看得到的字照舊不寫「騎」「太貴」；候選板連結照舊不回來。"""
    vocab = client.get("/api/v1/meta").json()["vocabularies"]
    for gone in ("plain_bet_units", "plain_priced_in", "plain_wipeout", "price_series_note"):
        assert gone not in vocab, gone
    source = (ROOT / "webapp" / "static" / "app.js").read_text(encoding="utf-8")
    for gone in ("VOCAB.plain_bet_units", "VOCAB.plain_priced_in", "VOCAB.plain_wipeout", "function jumpToNumbers(",
                 "const CANDIDATE_WORDS", "audit-drill", "看候選板 →", "'#/candidates'", "騎", "太貴"):
        assert gone not in source, gone
    assert "candidateWatchLine(row.watch)" in source and "'理由：' + row.reason" in source







