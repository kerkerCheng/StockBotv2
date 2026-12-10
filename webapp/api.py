"""Read-only HTTP API ＋ static Web App。**這一支是 request path 的全部。**

## 為什麼是 Starlette

`starlette` 與 `uvicorn` 當時已隨既有套件間接安裝，所以這一層**沒有新增任何套件**
（2026-09-25 間接來源退役後，兩者改在 `requirements.txt` 直接宣告）。
不引 FastAPI／Flask／React 的理由是同一條：APP 要做的事是「讀一份已經算好的 JSON 並排版」，
不需要 ORM、不需要 pydantic 驗證層（artifact 的驗證住 `contracts.validate_artifact`）、
也不需要前端建置工具鏈——那些只會多一套要維護的平行架構。

## request path 的四條禁令（`tests/test_webapp_request_path.py` 逐條斷言）

1. **不 import 任何模型模組。** 本檔的 import 清單只有 stdlib ＋ starlette ＋ `.contracts`／`.store`。
   `alpha.*`、`briefing.*`、`neo4j`、`yfinance`、`anthropic`、`engine_c`、`decision_lab`
   一個都不在——所以「HTTP 時重跑研究」在 import 層就不可能。
2. **不寫任何東西。** 沒有 POST／PUT／PATCH／DELETE 路由；`ArtifactStore.write` 不被本檔呼叫。
3. **cache miss／stale 不重建。** 讀不到就回 503 ＋ 「請跑 materialize」；過期就標 stale 照回。
4. **不吐 stack trace／credential／private path。** 錯誤回應是固定形狀的 JSON；
   private 路徑早在 materialize 端就被遮蔽過一次。
"""
from __future__ import annotations

import json
import os
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Mapping, Sequence

from starlette.applications import Starlette
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.routing import Route

from .contracts import ARTIFACT_SCHEMA_VERSION, ArtifactUnavailable, board_rows, code_snapshot, code_status, max_age_hours
from .store import ArtifactStore, StateArtifactStore, resolve_state_dir

API_VERSION = "v1"
STATIC_DIR = Path(__file__).resolve().parent / "static"
#: 程式指紋的根（Phase 6 Step 6.7b）：本套件目錄。測試可另給一個目錄。
CODE_ROOT = Path(__file__).resolve().parent

#: 這些 header 讓私人研究內容不被中介／瀏覽器快取或被別的站嵌入。
_SECURITY_HEADERS = {
    "Cache-Control": "no-store",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Content-Security-Policy":
        "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
        "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
}


def _json(payload: Any, status: int = 200) -> JSONResponse:
    response = JSONResponse(payload, status_code=status)
    for key, value in _SECURITY_HEADERS.items():
        response.headers[key] = value
    return response


def _store(request: Request) -> ArtifactStore:
    return request.app.state.store


def _state(request: Request) -> StateArtifactStore:
    return request.app.state.state_store


# ---------------------------------------------------------------------------
# endpoints
# ---------------------------------------------------------------------------

async def health(request: Request) -> Response:
    """存活探針。**不透露任何研究內容、不透露 artifact 目錄路徑。**"""
    store = _store(request)
    return _json({
        "status": "ok",
        "api_version": API_VERSION,
        "artifact_schema_version": ARTIFACT_SCHEMA_VERSION,
        "materialized_count": len(store.tickers()),
        "state_kinds": _state(request).kinds(),
        "request_path": "read-only：no LLM、no authority write、no external fetch、no model execution",
        # Phase 6 Step 6.7b：這個 process 跑的程式是不是啟動之後又改過（只做本機 stat）。首頁頂端據此印橫幅。
        "code": code_status(request.app.state.code_loaded, request.app.state.code_root),
    })


async def meta(request: Request) -> Response:
    """字彙表與契約說明——**由 materialize 端寫下的那一份**，APP 不自己維護第二份（L16）。"""
    store = _store(request)
    vocab = _read_vocabularies(store)
    payload: dict[str, Any] = {
        "api_version": API_VERSION,
        "artifact_schema_version": ARTIFACT_SCHEMA_VERSION,
        "freshness_rule": f"artifact 年齡 > {max_age_hours()} 小時 ＝ stale；"
                          "**stale 不會觸發重建**——重建是 materialize 的責任，不是 HTTP request 的。",
        "endpoints": [
            f"GET /api/{API_VERSION}/health",
            f"GET /api/{API_VERSION}/meta",
            f"GET /api/{API_VERSION}/stocks",
            f"GET /api/{API_VERSION}/stocks/{{ticker}}",
            f"GET /api/{API_VERSION}/structure-table",
            f"GET /api/{API_VERSION}/beta",
            f"GET /api/{API_VERSION}/graph-walk",
            f"GET /api/{API_VERSION}/structure-readings",
            f"GET /api/{API_VERSION}/positions",
            # 2026-10-02（Step 5.5）：/candidates（Phase 3 Step 3.6 加的路由）一直漏在這張清單外；
            # 清單與路由表的一致性改由 tests/test_webapp_request_path.py 守（不再靠人記得）。
            f"GET /api/{API_VERSION}/candidates",
            f"GET /api/{API_VERSION}/layer-notes",
            f"GET /api/{API_VERSION}/daily",
            # 2026-10-28：「圖」頁——讀圖、結構表、層說明、走圖、個股頁在請求時接起來（只接、不重算）
            f"GET /api/{API_VERSION}/graph",
            # 同日：「成績單」頁——追蹤表、帳號計分表、圖預測對錯表在請求時接起來（只接、只分組、不重算）
            f"GET /api/{API_VERSION}/report-card",
        ],
        "not_offered": [
            "沒有任何寫入端點：不下單、不記錄選擇、不改 thesis、不入圖、不核准 pq2。",
            "沒有 runtime LLM：APP 讀已經形成的判讀，不在點擊時產生新判斷。",
            "不重算、不排序：/api/v1/structure-table 照抄 materialize 當下 structure_table() 的輸出（逐邊結構事實）；"
            "APP 不重排、不加權、不自建第二套結構評分；跨檔排序與首選已於 2026-09-23 退役。",
            "沒有部位尺寸：買多少、什麼時候買由使用者自行判斷並手動下單。",
        ],
    }
    payload.update(vocab)
    return _json(payload)


#: 研究完整度（卡片上的小標）。**照抄 `alpha.closure` 的 terminal**（materialize 端已寫進 overview）——
#: APP 不自己定義「什麼叫做完」（L16）。⚠ 2026-10-07 起它**不再是首頁的分組**（分組改成候選狀態，見 `stocks`），
#: 只留在每張卡上，資訊不丟。
_CLOSURE_LABELS: dict[str, str] = {
    "ready": "已有判讀",
    "settled": "刻意不主張",
    # 第三種終局（2026-09-19）。⚠ 它**不是待辦**：目標期間已結束、財報還沒公布，
    # 這段期間沒有人推進得了它，而財報一出它自己就解開（出口寫在判定本身裡）。
    # 先前它被歸進「還沒做」——兩者的下一步完全相反，而使用者會照著標籤去排工作（L12）。
    "awaiting_report": "等財報公布（會自己解開）",
    "not_started": "還沒做",
}
#: overview 沒有候選狀態（2026-10-07 之前 materialize 的舊 artifact）——是 artifact 的版本問題，不是「沒有敘事」。
_STALE_GROUP = {"key": "stale_artifact", "label": "判讀早於這次分組（重跑 materialize 就會歸位）"}
#: 首頁預設展開的組（2026-10-28 使用者：「單檔判讀頁面太多檔了」）：持有、可開、缺 X——要你看的（2026-11-03 等回落
#: 併回可開）；其餘（不要、無法量、還沒寫、非邊緣…）收合但照數。組序與中文仍只有 `.meta.json` 那一份，這裡只說哪幾組攤開。
MAIN_GROUPS: tuple[str, ...] = ("held", "open", "missing")
#: 「接下來會揭曉」預設攤開多遠（天）；`CALENDAR_MAX_DAYS`＝可以展開到多遠（2026-11-22 A0：可開那一批的對帳日多半在一季以後）。
CALENDAR_DAYS = 14
CALENDAR_MAX_DAYS = 90
#: 重看日那一列的種類字（對帳日的四種由候選列自己帶 `kind_label`；這一種是候選狀態在等的那筆 watch 的 `until`）。
REVIEW_KIND = {"kind": "review", "kind_label": "重看日"}


def _card_name(row: Mapping[str, Any]) -> str:
    return str(((row.get("card") or {}).get("short_name")) or row.get("company_label") or row.get("ticker") or "")


def _calendar(items: Sequence[Mapping[str, Any]], *, today: Any, order: Mapping[str, int]) -> dict[str, Any]:
    """「接下來會揭曉」：今天＋`CALENDAR_MAX_DAYS` 天以內的日子，每一天列哪幾檔、各是哪一種。**時間序不是名次**——照日期，
    同一天照組序、ticker；`near`＝落在預設攤開的 `CALENDAR_DAYS` 天內。**純選取**：日子與種類都是 materialize 端照抄進 card 的。

    兩個來源：①重看日（候選狀態在等的那筆 watch 的 `until`）——已過還在等的也列、標「已過」（等待不得消失，INV-2）；
    ②對帳日曆（2026-11-22 A0；`card.check_calendar`，只有可開與已持有帶）：何時格寫的日子、名冊檢核點、反證與加碼條件的到期，
    每列帶那一句原文或條件。對帳日過了就不列——那一檔下次物化會自己跳到下一個，過了的由「敘事該重寫」講。"""
    now = today.isoformat()
    near = (today + timedelta(days=CALENDAR_DAYS)).isoformat()
    far = (today + timedelta(days=CALENDAR_MAX_DAYS)).isoformat()
    days: dict[str, dict[str, dict[str, Any]]] = {}

    def put(day: str, row: Mapping[str, Any], item: Mapping[str, Any]) -> None:
        try:
            date.fromisoformat(day)
        except ValueError:
            return
        if day <= far:
            entry = days.setdefault(day, {}).setdefault(str(row.get("ticker")), {"row": row, "items": []})
            entry["items"].append({"kind": item.get("kind"), "kind_label": item.get("kind_label"), "text": item.get("text")})

    for row in items:
        card = row.get("card") or {}
        put(str(((card.get("watch")) or {}).get("until") or "")[:10], row, REVIEW_KIND)
        for item in card.get("check_calendar") or ():
            day = str(item.get("date") or "")[:10]
            if day >= now:
                put(day, row, item)
    dates = []
    for day in sorted(days):
        entries = sorted(days[day].values(), key=lambda e: (order.get(str(e["row"].get("group")), len(order)),
                                                             str(e["row"].get("ticker") or "")))
        dates.append({"date": day, "past": day < now, "near": day <= near,
                      "stocks": [{"ticker": e["row"].get("ticker"), "name": _card_name(e["row"]),
                                  "state": (e["row"].get("candidate") or {}).get("label"), "items": e["items"]}
                                 for e in entries]})
    return {"days": CALENDAR_DAYS, "max_days": CALENDAR_MAX_DAYS, "today": now, "dates": dates,
            "note": "照日期列，不是名次。重看日是研究寫下的「哪天再看」；對帳日是可開與已持有的檔在「什麼時候知道」那一格寫出的"
                    "日子、名冊的檢核點、反證與加碼條件的到期——到期是到時候重問，不是哪一份文件出來。"}


SHELF_NOTE = ("有故事頁的檔，照寫的日期新到舊——閱讀順序，**不是推薦**；下面的候選清單照字母、組序不動。"
              "「寫之後」只列指得回帳上編號的事，不用天數判過時。")
NOTHING_SINCE = "寫之後沒有新東西"


def _story_shelf(items: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """故事頁書架（2026-12-04 使用者「APP 照做」）：只收 overview 帶 `story` 的檔（materialize 端 `webapp.story_shelf.shelf_entry`
    組好每一列的字），照寫於、現行版新到舊；同一天照 ticker（索引，不是名次）。**純選取與排序**——「寫之後」一個字都不在這裡算。
    讀不到的來源照實印「沒比到」，不壓成「沒有新東西」（L16）。"""
    entries: list[dict[str, Any]] = []
    for row in items:
        story = row.get("story")
        if not isinstance(story, Mapping):
            continue
        lines = [str(line) for line in story.get("lines") or ()]
        absent = [f"沒比到：{a}" for a in story.get("absent") or ()]
        entries.append({"ticker": row.get("ticker"), "name": _card_name(row),
                        "state": (row.get("candidate") or {}).get("label"),
                        "written_on": story.get("written_on"), "version_on": story.get("version_on"),
                        "lines": (lines + absent) or [NOTHING_SINCE], "quiet": not lines and not absent})
    entries.sort(key=lambda e: str(e.get("ticker") or ""))
    entries.sort(key=lambda e: (str(e.get("written_on") or ""), str(e.get("version_on") or "")), reverse=True)
    return {"entries": entries, "count": len(entries), "note": SHELF_NOTE}


LIST_NOTE = ("一檔一行一個燈；組序是閱讀順序、組內照代號——**不是名次**。有顏色的燈只給做完的檔（照現行規則的敘事＋短故事＋"
             "三條線卡），只有它們點得進去；其餘一律「沒做深」，名單上只有程式算的字。")


def _row_lamps(page: Mapping[str, Any] | None, *, done: bool) -> list[str]:
    """做完的那幾檔出事才亮的燈（兩三個字；修訂 A11）。只讀那一頁物化時寫好的格：敘事該重寫（候選列 `rewrite[]` 的筆數）、
    寫之後有新東西（故事頁「寫之後」那幾行，`webapp.story_shelf`）；做完了而頁檔不在（物化失敗）照實說。純選取，不重算。"""
    if not done:
        return []
    if page is None:
        return ["頁還沒產"]
    card = page.get("card") or {}
    lamps = []
    if isinstance(card.get("rewrite"), int) and card["rewrite"] > 0:
        lamps.append("該重寫")
    if (page.get("story") or {}).get("lines"):
        lamps.append("有新事")
    return lamps


def _home_list(request: Request, items: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """首頁名單（Phase 9C 修訂 A11「照顧得來的才上頁」）：候選板的每一檔一行一個燈。燈與字、名字、差什麼都由物化寫好
    （`light`、`names`、`page_gap_labels`），這裡只照組序分組、組內照代號；**沒有排序控制、不比數值**。
    連結只給做完的、而且頁檔真的在的；順手帶那一頁卡片已算好的漲跌（`card.move`，與個股頁同一個數）。
    候選板讀不到就說讀不到——不退回拿個股頁目錄冒充名單（那只剩做完的幾檔，INV-3）。"""
    try:
        payload, _freshness = _state(request).read("candidates")
    except ArtifactUnavailable as exc:
        return {"groups": [], "count": 0, "absence": f"候選板讀不到：{exc.reason}",
                "remedy": "python -m webapp materialize --candidates", "note": LIST_NOTE}
    pages = {str(row.get("ticker") or "").upper(): row for row in items}
    names = payload.get("names") or {}
    gap_labels = payload.get("page_gap_labels") or {}
    buckets: dict[str, list[dict[str, Any]]] = {str(g.get("key")): [] for g in payload.get("list_lights") or ()}
    seen: set[str] = set()
    for row in board_rows(payload):
        ticker = str(row.get("ticker") or "")
        if not ticker or ticker.upper() in seen:
            continue
        seen.add(ticker.upper())
        light = row.get("light") if isinstance(row.get("light"), Mapping) else {"key": "not_done", "label": "沒做深"}
        gaps = [str(g) for g in row.get("page_gaps") or ()]
        done = isinstance(row.get("page_gaps"), list) and not gaps
        page = pages.get(ticker.upper()) if done else None
        card = (page or {}).get("card") or {}
        buckets.setdefault(str(light.get("key")), []).append({
            "ticker": ticker,
            "name": names.get(ticker) or card.get("short_name") or (page or {}).get("company_label"),
            "light": light.get("key"), "label": light.get("label"),
            "has_page": page is not None,
            "gaps": [gap_labels.get(g, g) for g in gaps],
            # 「還沒選」（9C.4）：候選板可開那一列的 `choice`（物化時與心跳「可開待你選」同一支判的），名單才與短版 ③
            # 一一對上（§0 第 5 條）；2026-12-10 讀②修正 A 起只問做完的——沒做完的 `choice.pending` 為 False、不亮
            "lamps": _row_lamps(page, done=done) + (["還沒選"] if (row.get("choice") or {}).get("pending") else []),
            "move": card.get("move") if page is not None else None,
        })
    groups = []
    for g in payload.get("list_lights") or ():
        rows = sorted(buckets.get(str(g.get("key"))) or [], key=lambda e: e["ticker"])
        groups.append({"key": g.get("key"), "light": g.get("light"), "label": g.get("label"), "count": len(rows),
                       "expanded": g.get("key") != "not_done", "rows": rows})
    counts = payload.get("counts") or {}
    held_warning = (payload.get("holdings") or {}).get("status") not in (None, "ok")
    # 「還沒選」的總數與讀不到（9C.4）：帳讀不到或舊板沒算時，可開組印一句警告——不是「都選過了」（INV-3）
    check = payload.get("choice_check")
    choice = ({"pending": check.get("pending"), "waiting": check.get("waiting"), "absence": check.get("reason")}
              if isinstance(check, Mapping) and check.get("status") == "ok" else
              {"pending": None, "waiting": None,
               "absence": (check.get("reason") if isinstance(check, Mapping) else None)
               or "這一版候選板沒算「還沒選」（舊板）——重跑 `python -m webapp materialize --candidates`"})
    return {"groups": groups, "count": len(seen), "done": counts.get("done"), "choice": choice,
            "pages": sum(1 for g in groups for r in g["rows"] if r["has_page"]),
            "held_unverified": (f"持股 Sheet 這一輪讀不到（{(payload.get('holdings') or {}).get('reason') or '沒有理由'}）——"
                                "已持有那一組的檔數不是「沒持有」" if held_warning else None),
            "generated_at": payload.get("generated_at"), "note": LIST_NOTE}


def _by_layer(items: Sequence[Mapping[str, Any]], *, order: Mapping[str, int],
              labels: Mapping[str, str]) -> dict[str, Any]:
    """「依層」：攤開的那幾組照押的層分（一檔押兩層就兩層都出現）；層照節點 id 的字母序（索引不是名次）。
    每層另數收合組裡押同一層的檔（不要、無法量…）——那一層不是只有你看到的這幾家。沒宣告押哪一層的另成一組。"""
    layers: dict[str, dict[str, Any]] = {}
    unridden: list[str] = []
    for row in items:
        main = row.get("group") in MAIN_GROUPS
        rides = ((row.get("card") or {}).get("rides")) or []
        if not rides and main:
            unridden.append(str(row.get("ticker")))
        for ride in rides:
            node = str(ride.get("node"))
            entry = layers.setdefault(node, {"node": node, "label": ride.get("label") or node,
                                             "unit_label": ride.get("unit_label"), "tickers": [], "others": {}})
            if main:
                entry["tickers"].append(str(row.get("ticker")))
            else:
                group = str(row.get("group"))
                entry["others"][group] = entry["others"].get(group, 0) + 1
    shown = []
    for node in sorted(layers):
        entry = layers[node]
        if not entry["tickers"]:
            continue
        others = [{"group": g, "label": labels.get(g, g), "count": n}
                  for g, n in sorted(entry["others"].items(), key=lambda kv: order.get(kv[0], len(order)))]
        shown.append({**entry, "others": others})
    return {"layers": shown, "unridden": unridden,
            "hidden_layers": sum(1 for e in layers.values() if not e["tickers"]),
            "note": "層照節點 id 的字母序，不是名次；一檔押兩層就兩層都列。"}


def _group_of(row: Mapping[str, Any]) -> str:
    """⚠ 認得的終局種類必須與 `alpha.closure.BacklogRow.terminal` 一致。

    2026-09-19 實測代價：這裡先前只認 `ready`／`settled`，於是 `awaiting_report` 的
    4 檔（6594.T／ENA.V／JBL／MU）在 APP 被標成「還沒做」，而同一批資料在
    `python -m webapp status` 印著「等財報公布（會自己解開）4 檔」——
    **同一個分類、兩條路徑、兩個答案**。
    """
    terminal = row.get("closure_terminal")
    return str(terminal) if terminal in ("ready", "settled", "awaiting_report") else "not_started"


def _view_counters(items: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """已有判讀／有賭注的檔數。**純計數**——不重算、不推論，只數 materialize 端已經寫下的宣告。

    ⚠ 2026-09-23（Phase 0 Step 0b.1b，C／H 組）：原本叫 `_opinion_counters`，多印一格「有我們自己的看法 N 檔」
    （stance 分布）。stance 是 FY+1 模型對估值假設 `derivation` 的聚合，隨估值鏈退役；「有沒有自己的觀點」
    改由讀圖與敘事回答（Phase 2）。**計數器本身不消失**（L14：真正的防呆是會自己出現的計數器）。
    """
    with_view = sum(1 for r in items if _group_of(r) == "ready")
    # V0（2026-09-15）：有寫賭注的檔數。**純計數**——這裡只數有值的，不重算。
    # ⚠ 2026-09-23（Phase 0 Step 0b.1）：`overview.payoff` 退役（四價尺），改數有寫下 `our_bet` 的檔。
    with_bet = sum(1 for r in items
                   if isinstance(((r.get("brief") or {}).get("our_bet") or {}).get("value"), str))
    return {
        "with_view": with_view,
        "with_bet": with_bet,
        "headline": f"已有判讀 {with_view} 檔／有賭注 {with_bet} 檔",
        "note": "「有我們自己的看法」那一格已於 2026-09-23 隨估值假設退役；"
                "有沒有自己的觀點改由讀圖與敘事回答（Phase 2）。已有判讀 ≠ 值得投。",
    }


def _benchmarks(request: Request) -> dict[str, Any]:
    """首頁最上面那一行：大盤同期（2026-11-08 使用者指示）。**照抄**候選板 artifact 的 `benchmarks`——取價與算術都在
    materialize 端，請求路徑不抓、不算。讀不到就說讀不到與怎麼補，不回空列冒充「大盤沒資料」（INV-3）。"""
    try:
        payload, _freshness = _state(request).read("candidates")
    except ArtifactUnavailable as exc:
        return {"rows": [], "absence": f"候選板讀不到：{exc.reason}"}
    block = payload.get("benchmarks")
    if not isinstance(block, Mapping):
        return {"rows": [], "absence": "候選板上還沒有這一格——重跑 `python -m webapp materialize --candidates`"}
    return dict(block)


def _buyer_health(request: Request) -> dict[str, Any]:
    """首頁最上面那一條：大買家健康度條（Phase 9C Step 9C.4）。**照抄** `buyer_health` state——取數在 materialize 端，
    請求路徑不抓、不算、不判。讀不到就說讀不到與怎麼補，不回空列冒充「需求沒有成長」（INV-3）。"""
    try:
        payload, _freshness = _state(request).read("buyer_health")
    except ArtifactUnavailable as exc:
        return {"rows": [], "absence": f"健康度條讀不到：{exc.reason}",
                "remedy": "python -m webapp materialize --buyer-health"}
    absence = payload.get("absence")
    return {"rows": list(payload.get("rows") or ()),
            "absence": (absence or {}).get("reason") if isinstance(absence, Mapping) else None,
            "as_of": payload.get("as_of"), "this_is_not": list(payload.get("this_is_not") or ())}


async def stocks(request: Request) -> Response:
    """清單／總覽。壞掉的 artifact **不靜默丟棄**——以 `unavailable` 一併回報（INV-3）。"""
    store = _store(request)
    items: list[dict[str, Any]] = []
    unavailable: list[dict[str, str]] = []
    for ticker, payload, freshness, reason in store.read_all():
        if payload is None or freshness is None:
            unavailable.append({"ticker": ticker, "reason": reason or "unknown",
                                "remedy": "重跑 `python -m webapp materialize`（artifact 是可重建的 cache）"})
            continue
        overview = dict(payload["overview"])
        overview["freshness"] = freshness.to_dict()
        overview["generated_at"] = payload["generated_at"]
        overview["research_context_digest"] = payload.get("research_context_digest")
        overview["closure_label"] = _CLOSURE_LABELS[_group_of(overview)]
        # 重看日過了沒是「今天」的事，不是 materialize 那天的事：在請求時比一次（比日期，不重算任何研究數字）；
        # 印法也在這裡定：今年的只印月-日，別年的印全日期（2027-05-01 印成「05-01」會被讀成今年）
        watch = (overview.get("card") or {}).get("watch")
        if isinstance(watch, Mapping) and watch.get("until"):
            until, today = str(watch["until"])[:10], date.today().isoformat()
            overview["card"] = {**overview["card"],
                                "watch": {**watch, "past": until < today,
                                          "label": until[5:] if until[:4] == today[:4] else until}}
        items.append(overview)
    # 分組＝候選狀態（2026-10-07 使用者指示；候選板同一個推導，materialize 端已照抄進 overview）。
    # 組序是**閱讀順序，不是名次**：研究時間花最多的在上、判斷「不要」的在最後——順序與中文只有 `.meta.json`
    # 那一份（`alpha.candidates.LIST_GROUPS`），這裡不另抄（L16）。`AGENTS.md`：不得輸出跨檔全序或首選，
    # 所以**組內一律 ticker 字母序**。字彙表讀不到就不分組（整份照字母），不在這裡補一份。
    vocab = (_read_vocabularies(_store(request)).get("vocabularies") or {}).get("list_groups")
    groups: list[dict[str, Any]] = [dict(g) for g in vocab] if isinstance(vocab, list) else []
    known = {g["key"] for g in groups}
    for row in items:
        group = (row.get("candidate") or {}).get("list_group")
        row["group"] = group if group in known else (_STALE_GROUP["key"] if groups else None)
    if groups:
        groups.append(dict(_STALE_GROUP))
    order = {g["key"]: i for i, g in enumerate(groups)}
    items.sort(key=lambda row: (order.get(row["group"], len(order)), str(row.get("ticker") or "")))
    labels = {str(g["key"]): str(g.get("label") or g["key"]) for g in groups}
    # 判讀是在持股 Sheet 讀不到時做的那幾檔：「已持有」判定暫停（候選板原本印「未驗」）——那一組的數不是「沒持有」（L12）
    unverified = sum(1 for r in items if (r.get("candidate") or {}).get("sheet_verified") is False)
    held_warning = (f"持股 Sheet 讀不到：{unverified} 檔的判讀是在讀不到時做的，已持有判定暫停——"
                    "這一組的檔數不是「沒持有」（重跑 materialize，Sheet 讀得到後才算數）" if unverified else None)
    return _json({
        "api_version": API_VERSION,
        "count": len(items),
        "stocks": items,
        # 每一組都回（0 也回——候選板「各組檔數 0 也印」併進首頁那一行）；最老滯留＝組內敘事天數最大的那一個（挑值不是算）
        "groups": [{**g, "count": sum(1 for r in items if r.get("group") == g["key"]),
                    "expanded": g["key"] in MAIN_GROUPS,
                    "oldest_stall_days": max((d for r in items if r.get("group") == g["key"]
                                              for d in [((r.get("card") or {}).get("stall_days"))] if isinstance(d, int)),
                                             default=None),
                    "warning": held_warning if g["key"] == "held" else None} for g in groups],
        "buyer_health": _buyer_health(request),
        "benchmarks": _benchmarks(request),
        # 首頁名單（Phase 9C 修訂 A11）：候選板每一檔一行一個燈；只有做完的有連結。上面的 stocks 與下面的 story_shelf／
        # calendar／by_layer 都只剩做完的那幾頁——書架與分組卡片的畫面已併進名單（舊鍵 9C.6 才刪）。
        "list": _home_list(request, items),
        # 故事頁書架（2026-12-04 使用者「APP 照做」）：只列有故事頁的檔、照寫的日期新到舊——閱讀順序不是推薦；
        # 每一列的字 materialize 端組好（`webapp.story_shelf`），這裡只照抄與排序。
        "story_shelf": _story_shelf(items),
        "calendar": _calendar(items, today=date.today(), order=order),
        "by_layer": _by_layer(items, order=order, labels=labels),
        # 常駐計數器（L14：真正的防呆是會自己出現的計數器，不是要人讀的段落）。
        "view_counters": _view_counters(items),
        "unavailable": unavailable,
        "correlation_warning": _CORRELATION_WARNING,
        "group_note": ("分組是候選狀態（與候選板同一個推導），組序是閱讀順序：研究花最多時間的在上、判斷「不要」的在最後——"
                       "**不是投資排序**，組內一律字母序；跨檔排序已退役。" if groups else
                       "字彙表讀不到（重跑 materialize）——這次不分組，整份照字母序；**不是投資排序**。"),
    })


NOT_DONE_SENTENCE = "這一檔沒做深，名單上只有程式算的數字"


def _not_done_entry(request: Request, ticker: str) -> dict[str, Any] | None:
    """候選板上這一檔沒做完 → 404 的那一份（照抄板上的燈、字與差什麼）；板讀不到、板上沒有、或做完了＝None。"""
    try:
        payload, _freshness = _state(request).read("candidates")
    except ArtifactUnavailable:
        return None
    want = ticker.upper()
    row = next((r for r in board_rows(payload) if str(r.get("ticker") or "").upper() == want), None)
    gaps = (row or {}).get("page_gaps")
    if not isinstance(gaps, list) or not gaps:
        return None
    labels = payload.get("page_gap_labels") or {}
    light = row.get("light") if isinstance(row.get("light"), Mapping) else {}
    return {"kind": "not_done", "ticker": want, "name": (payload.get("names") or {}).get(str(row.get("ticker"))),
            "light": light.get("key"), "label": light.get("label"),
            "gaps": [labels.get(str(g), str(g)) for g in gaps], "note": NOT_DONE_SENTENCE}


async def stock_detail(request: Request) -> Response:
    """單檔完整 materialized Analyst View。**照抄 artifact，不重組、不重算。**"""
    store = _store(request)
    ticker = request.path_params["ticker"]
    try:
        payload, freshness = store.read(ticker)
    except ArtifactUnavailable as exc:
        # 「沒有產頁」與「讀不到」是兩件事（L12；Phase 9C 第 6 題）：大買家沒有敘事時物化刻意不產頁——名單由物化寫進
        # `.meta.json`（`no_page`），這裡只照抄；檔案還在（壞掉）就照舊是讀不到。
        no_page = (_read_vocabularies(store).get("vocabularies") or {}).get("no_page") or {}
        entry = (no_page.get("tickers") or {}).get(str(ticker).upper()) if isinstance(no_page, Mapping) else None
        try:
            exists = store.path_for(ticker).exists()
        except Exception:  # noqa: BLE001 — 代號不合 slug 規則：照舊回讀不到
            exists = True
        if isinstance(entry, Mapping) and not exists:
            return _json({"error": {"kind": "no_page", "ticker": str(ticker).upper(),
                                    "company_id": entry.get("company_id"), "reason": no_page.get("rule"),
                                    "as_of": no_page.get("as_of"),
                                    "note": "這不是讀不到——是刻意不產頁：大買家只在首頁最上面的健康度條觀測"
                                            "（需求那一頭），不做個股研究。"}},
                         status=404)
        # 沒做完的檔不產頁（Phase 9C 修訂 A11）：候選板那一列說得出差什麼，就照抄——與「讀不到」不同形（L12）
        not_done = _not_done_entry(request, str(ticker)) if not exists else None
        if not_done is not None:
            return _json({"error": not_done}, status=404)
        return _json({"error": {"kind": "artifact_unavailable", "ticker": exc.ticker,
                                "reason": exc.reason,
                                "remedy": "跑 `python -m webapp materialize " + str(exc.ticker) + "`",
                                "note": "「artifact 讀不到」與「這檔沒有研究結論」是兩件事——"
                                        "後者會以 readiness=blocked ＋ blocker_details 回 200。"}},
                     status=503)
    body = dict(payload)
    body["freshness"] = freshness.to_dict()
    body["correlation_warning"] = _CORRELATION_WARNING
    return _json(body)


#: 每種 state kind 的「讀不到 vs 沒結論」說明——兩者不得同形，所以要各自講清楚。
_STATE_NOTES = {
    "structure_table": ("跑 `python -m webapp materialize --structure-table`",
                        "「artifact 讀不到」與「母體為空」是兩件事——後者會以 200 ＋ rows=[] ＋ population 計數回。"),
    "beta": ("跑 `python -m webapp materialize --beta`",
             "「artifact 讀不到」與「配置算不出來」是兩件事——後者會以 200 ＋ allocation.status=unavailable ＋ 理由回。"),
    "graph_walk": ("跑 `python -m webapp materialize --graph-walk`",
                   "「artifact 讀不到」與「走圖沒有命中」是兩件事——後者會以 200 ＋ 每型 hit_n=0（母體照印）回。"),
    "positions": ("跑 `python -m webapp materialize --positions`",
                  "「artifact 讀不到」與「還沒有任何真實部位」是兩件事——後者會以 200 ＋ live.rows=[] 回。"),
}


# ⚠ 2026-09-22（Phase 0 Step 0a.2）：`/basket` 與 `/multi-year` 兩個路由退役——兩個 state kind
# 已從封閉字彙移除（ROADMAP Phase 0／G1、G3），serve 它們只會回「未登記的 state kind」。
# 2026-09-29（Phase 3 Step 3.6）候選狀態板接手：`/candidates` 是新路由，不是把這兩個改名回來。


_STATE_NOTES["candidates"] = (
    "python -m webapp materialize --candidates",
    "「artifact 讀不到」與「可開為 0」是兩件事——後者會以 200 ＋ counts.open=0 回（可開為零就零，不為了非空放寬）。")


async def candidates(request: Request) -> Response:
    """候選狀態板：五組＋附組、三題與四盞燈 rollup（推導結果照抄；組內按 ticker 字母，不排序、不給尺寸）。"""
    return await _serve_state(request, "candidates")


_STATE_NOTES["structure_readings"] = (
    "python -m webapp materialize --structure-readings",
    "「artifact 讀不到」與「一份讀圖都還沒寫」是兩件事——後者會以 200 ＋ rows=[] 回。")


async def structure_readings(request: Request) -> Response:
    return await _serve_state(request, "structure_readings")


async def _serve_state(request: Request, kind: str) -> Response:
    """跨標的 state artifact 的共用讀法：**照抄 materialize 當下的輸出**——不重排、不重算。"""
    remedy, note = _STATE_NOTES[kind]
    try:
        payload, freshness = _state(request).read(kind)
    except ArtifactUnavailable as exc:
        return _json({"error": {"kind": "artifact_unavailable", "state_kind": kind,
                                "reason": exc.reason, "remedy": remedy, "note": note}}, status=503)
    body = dict(payload)
    body["freshness"] = freshness.to_dict()
    body["correlation_warning"] = _CORRELATION_WARNING
    # 哪幾檔有單檔判讀可以點進去：只是**列目錄**（與 /stocks 同一個動作），不讀檔、不重建。
    body["analyst_view_tickers"] = _store(request).tickers()
    return _json(body)


async def structure_table(request: Request) -> Response:
    """跨標的結構表（`structure_table()` 的輸出照抄；不排序、沒有首選）。"""
    return await _serve_state(request, "structure_table")


async def beta(request: Request) -> Response:
    """資產配置：距目標多遠、現在在什麼水位（Engine D beta monitor 的輸出照抄）。"""
    return await _serve_state(request, "beta")


async def graph_walk(request: Request) -> Response:
    """走圖：九型問句的命中／母體（`query.graph_walk.collect()` 的輸出照抄；不排序、不合成跨型別數字）。"""
    return await _serve_state(request, "graph_walk")


async def positions(request: Request) -> Response:
    """部位與問責：outcome 腳本與 Decision Store 計數器的輸出照抄。"""
    return await _serve_state(request, "positions")


# ⚠ 2026-12-06（Phase 9A Step 9A.3）：`/api/v1/watches` 與 `/api/v1/account-scorecard` 隨對應 state kind 退役
# （不留別名：未登記的路由直接 404；真實等待帳本 `library/leads/event_watches.json` 不動，計分表由 Phase 9D 主張對帳本接手）。


# 2026-10-07（個股頁 plan S4b）：層說明的純文字閱讀頁。整份 artifact 一次給（沒有路徑參數——不多開一個讀檔面）；
# 哪一個節點由前端的 `#/layer/<node>` 挑，照抄、不重算。
_STATE_NOTES["layer_notes"] = (
    "python -m webapp materialize --layer-notes",
    "「artifact 讀不到」與「一份層說明都還沒寫」是兩件事——後者會以 200 ＋ rows=[] 回。")


_STATE_NOTES["daily"] = (
    "python -m webapp materialize --daily",
    "「artifact 讀不到」與「今天心跳沒寫出來」是兩件事——後者會以 200 ＋ heartbeat.absence 回。")


async def daily(request: Request) -> Response:
    """「每日」頁：Discord 那一則（短版），照抄 daily ⑱ 寫的檔（2026-10-07 使用者指示：心跳太雜）。"""
    return await _serve_state(request, "daily")


async def layer_notes(request: Request) -> Response:
    """層說明：ledger 全文、出處與文件自宣告、每條主張的 watch 狀態、哪幾頁連過來（照抄，不排序、不 gate）。"""
    return await _serve_state(request, "layer_notes")


# ---------------------------------------------------------------------------
# 圖（2026-10-28 使用者照推薦：讀圖、走圖、層說明、結構表併成一頁；brainstorm 2026-10-28 定案 6：骨架＝層）
# ---------------------------------------------------------------------------

#: 走圖九型裡「還沒讀的機會」（研究缺口）——圖頁逐條印；其餘六型是圖的整理工作（重讀、lead 不在圖、走不到錨、
#: 沒人供應、建模待補、重複節點），圖頁只印計數，逐條（含重複節點兩端的逐字，L18）在 `python -m query.graph_walk`。
GRAPH_RESEARCH_HOLES: tuple[str, ...] = ("thin_layer_unread", "sole_supplier_self_reported", "supply_unfilled")


def _optional_state(request: Request, kind: str) -> tuple[Mapping[str, Any] | None, dict[str, str] | None]:
    """讀一份 state artifact；讀不到回 `(None, 缺席)`——圖頁那一格說讀不到，別格照出（不為一份讀不到整頁 503）。"""
    try:
        payload, freshness = _state(request).read(kind)
    except ArtifactUnavailable as exc:
        return None, {"kind": "upstream_unavailable", "reason": f"{kind} 讀不到：{exc.reason}"}
    return {**payload, "freshness": freshness.to_dict()}, None


def _graph_pages(store: ArtifactStore) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]], dict[str, str],
                                               dict[str, str], list[str]]:
    """個股頁 artifact → (每檔的短名與候選狀態, 每層的「錢在變多嗎」, company_id → 名字, 節點 → 圖上的名字, 讀不到的檔)。
    「錢在變多嗎」照抄個股頁「路徑上各層」那一格（同一輪 materialize 算的層代表公司營收年增；第一個出現的為準——
    同一輪各頁共用同一份層序列，`alpha.providers.path_layers`）；只挑值、不重算。"""
    pages: dict[str, dict[str, Any]] = {}
    growth: dict[str, dict[str, Any]] = {}
    companies: dict[str, str] = {}
    node_names: dict[str, str] = {}
    unreadable: list[str] = []
    for ticker, payload, _freshness, _reason in store.read_all():
        if payload is None:
            unreadable.append(ticker)
            continue
        overview = payload.get("overview") or {}
        card = overview.get("card") or {}
        candidate = overview.get("candidate") or {}
        name = str(card.get("short_name") or payload.get("company_label") or ticker)
        pages[ticker] = {"ticker": ticker, "name": name, "group": candidate.get("list_group"),
                         "state": candidate.get("label"), "rides": [str(r.get("node")) for r in card.get("rides") or ()]}
        if payload.get("company_id"):
            companies[str(payload["company_id"])] = name
        for node, text in (payload.get("node_names") or {}).items():
            if isinstance(text, str) and text:
                node_names.setdefault(str(node), text)
        for node, hop in (((payload.get("path_layers") or {}).get("hops")) or {}).items():
            latest = hop.get("latest") or {}
            if hop.get("kind") == "layer" and latest.get("yoy") is not None and node not in growth:
                growth[str(node)] = {"yoy": latest.get("yoy"), "period": latest.get("period"),
                                     "basis_label": hop.get("basis_label"), "members": list(latest.get("members") or ())}
    return pages, growth, companies, node_names, unreadable


def _graph_suppliers(table: Mapping[str, Any] | None) -> tuple[dict[str, list[dict[str, Any]]],
                                                               dict[str, list[tuple[str, str]]], dict[str, str]]:
    """結構表 → (每個節點的供應商：`supplies_to` 那幾列、結構表的列序, 第一條從需求錨走到它的鏈, 節點 → 圖上的名字)。
    `depends_on`／`constrained_by` 是買方那一側，不算「坐在這一層」（同一張表兩種語意，分開，L12）。"""
    suppliers: dict[str, list[dict[str, Any]]] = {}
    chains: dict[str, list[tuple[str, str]]] = {}
    names: dict[str, str] = {}
    for row in (table or {}).get("rows") or ():
        node = str(row.get("bottleneck"))
        if row.get("bottleneck_name"):
            names.setdefault(node, str(row["bottleneck_name"]))
        chain = list(row.get("chain") or ())
        if node not in chains and row.get("anchor_basis") == "row" and chain:
            chain_names = list(row.get("chain_names") or ())
            chains[node] = [(str(cid), str(chain_names[i]) if i < len(chain_names) and chain_names[i] else str(cid))
                            for i, cid in enumerate(chain)]
        if row.get("relation") != "supplies_to":
            continue
        seen = suppliers.setdefault(node, [])
        if all(entry["company_id"] != row.get("company_id") for entry in seen):
            seen.append({"ticker": row.get("ticker"), "company_id": row.get("company_id"),
                         "label": row.get("company_label") or row.get("company_id")})
    return suppliers, chains, names


async def graph(request: Request) -> Response:
    """「圖」頁：圖的哪裡有機會——哪一層押得下去、哪一層還要讀、那裡坐著哪幾家小公司、錢在不在變多。

    只**接**已 materialize 的 artifact（讀圖、結構表、層說明、走圖、個股頁），不重算、不重建、不排名：區照 `.meta.json`
    的 `reading_zones`（押得下去＝候選「可開」騎得上的那兩種判讀），區內照讀圖 artifact 的列序（節點 id 字母序），
    層內公司照首頁的組序再 ticker（閱讀順序，不是名次），沒有個股頁的照結構表的列序排在後面。
    讀圖讀不到＝整頁 503（骨架就是它）；其餘任一份讀不到，那一格寫讀不到、別格照出（INV-3）。"""
    readings, missing = _optional_state(request, "structure_readings")
    if readings is None:
        remedy, note = _STATE_NOTES["structure_readings"]
        return _json({"error": {"kind": "artifact_unavailable", "state_kind": "structure_readings",
                                "reason": (missing or {}).get("reason"), "remedy": remedy, "note": note}}, status=503)
    table, table_absence = _optional_state(request, "structure_table")
    notes, notes_absence = _optional_state(request, "layer_notes")
    walk, walk_absence = _optional_state(request, "graph_walk")
    vocab = _read_vocabularies(_store(request)).get("vocabularies") or {}
    order = {str(g["key"]): i for i, g in enumerate(vocab.get("list_groups") or ())}
    kinds = vocab.get("reading_kinds") or {}
    units = vocab.get("reading_units") or {}
    labels_zh = vocab.get("node_labels_zh") or {}

    pages, growth, companies, page_node_names, unreadable = _graph_pages(_store(request))
    suppliers, chains, table_names = _graph_suppliers(table)
    note_rows = {str(r.get("node")): r for r in (notes or {}).get("rows") or ()}
    for row in (table or {}).get("rows") or ():
        if row.get("company_id") and row.get("company_label"):
            companies.setdefault(str(row["company_id"]), str(row["company_label"]))

    def label(node: str) -> str:
        return str(labels_zh.get(node) or (note_rows.get(node) or {}).get("title") or table_names.get(node)
                   or page_node_names.get(node) or node)

    def company_chips(node: str) -> list[dict[str, Any]]:
        with_page, without_page = [], []
        for entry in suppliers.get(node, ()):
            page = pages.get(str(entry.get("ticker") or ""))
            if page:
                with_page.append({"ticker": page["ticker"], "name": page["name"], "state": page["state"],
                                  "group": page["group"], "main": page["group"] in MAIN_GROUPS, "page": True})
            else:
                without_page.append({"ticker": entry.get("ticker"), "name": str(entry.get("label")), "state": None,
                                     "group": None, "main": False, "page": False})
        with_page.sort(key=lambda c: (order.get(str(c["group"]), len(order)), str(c["ticker"])))
        return with_page + without_page

    layers: list[dict[str, Any]] = []
    for row in readings.get("rows") or ():
        if not row.get("reading_id"):
            continue
        node, kind = str(row.get("node")), str(row.get("kind"))
        chips = company_chips(node)
        shown = {c["ticker"] for c in chips if c["ticker"]}
        layers.append({
            "node": node, "label": label(node), "unit": row.get("unit"),
            "unit_label": units.get(str(row.get("unit"))) or row.get("unit"),
            "kind": kind, "kind_label": (kinds.get(kind) or {}).get("short") or kind,
            "kind_plain": (kinds.get(kind) or {}).get("plain"),
            "status": row.get("status"), "reason": row.get("reason"),
            "needs_reread": bool(row.get("needs_reread")) or row.get("status") in ("stale", "expired"),
            "reread_reasons": list(row.get("reread_reasons") or ()),
            "read_on": row.get("read_on"), "expires": row.get("expires"),
            "companies": chips,
            # 這份讀圖另外關聯的標的（研究寫的「關聯標的」，不是圖上的供應商——兩種語意分開印，L12）
            "also_linked": [t for t in (row.get("tickers") or ()) if t not in shown],
            "waiting": [pages[t]["name"] for t in sorted(pages)
                        if pages[t]["group"] == "missing" and node in pages[t]["rides"]],
            "growth": ({**growth[node], "members": [companies.get(m, m) for m in growth[node]["members"]]}
                       if node in growth else None),
            "layer_note": {"title": note_rows[node].get("title")} if node in note_rows else None,
            "chain": [label(cid) if label(cid) != cid else name for cid, name in chains.get(node, ())] or None,
            "reading": {"text": row.get("reading"), "citations": list(row.get("citations") or ()),
                        "disproof": list(row.get("disproof") or ())},
        })

    zones_vocab = vocab.get("reading_zones")
    if isinstance(zones_vocab, list) and zones_vocab:
        zones = [{"key": z.get("key"), "label": z.get("label"), "expanded": bool(z.get("expanded")),
                  "kinds": list(z.get("kinds") or ()),
                  "layers": [layer for layer in layers if layer["kind"] in (z.get("kinds") or ())]} for z in zones_vocab]
        placed = {layer["node"] + "|" + str(layer["unit"]) for z in zones for layer in z["layers"]}
        stray = [layer for layer in layers if layer["node"] + "|" + str(layer["unit"]) not in placed]
        if stray:      # 字彙沒涵蓋的判讀種類：照列、說原因，不從頁面消失（INV-3）
            zones.append({"key": "unzoned", "label": "判讀種類不在分區字彙裡（重跑 materialize）", "expanded": True,
                          "kinds": sorted({layer["kind"] for layer in stray}), "layers": stray})
    else:
        zones = [{"key": "all", "label": "全部的層（字彙表讀不到，這次不分區——重跑 materialize）", "expanded": True,
                  "kinds": sorted({layer["kind"] for layer in layers}), "layers": layers}]

    by_kind: dict[str, int] = {}
    for layer in layers:
        by_kind[layer["kind"]] = by_kind.get(layer["kind"], 0) + 1
    holes: dict[str, Any] = {"absence": walk_absence, "research": [], "upkeep": []}
    for q in (walk or {}).get("questions") or ():
        entry = {"key": q.get("key"), "short": q.get("short"), "hit_n": q.get("hit_n"), "scope_n": q.get("scope_n"),
                 "scope_rule": q.get("scope_rule"), "hit_rule": q.get("hit_rule"), "absence": q.get("absence")}
        if q.get("key") in GRAPH_RESEARCH_HOLES:
            entry["hits"] = [{"node": str(h.get("subject") or ""), "label": label(str(h.get("subject") or "")),
                              "suppliers": [companies.get(s, s) for s in (h.get("suppliers") or ([h["supplier"]]
                                            if h.get("supplier") else []))],
                              "text": h.get("text")} for h in q.get("hits") or ()]
            holes["research"].append(entry)
        else:
            holes["upkeep"].append(entry)

    notes_counts = (notes or {}).get("counts") or {}
    return _json({
        "api_version": API_VERSION,
        "title": "圖",
        "zones": zones,
        "counts": {"layers": len(layers), "by_kind": by_kind, "kind_order": list(kinds),
                   "needs_reread": ((readings.get("needs_reread") or {}).get("n")),
                   "growth_measured": sum(1 for layer in layers if layer["growth"]),
                   "layer_notes": notes_counts.get("notes"), "layer_notes_reread": notes_counts.get("needs_reread")},
        "kind_labels": {k: (v or {}).get("short") for k, v in kinds.items()},
        "holes": holes,
        # 已全部撤回的列（整個節點，或節點的某一種單位——後者那一層可能另有現行卡片，所以帶單位）
        "withdrawn": [label(str(r.get("node"))) + (f"（{units.get(str(r['unit'])) or r['unit']}）" if r.get("unit") else "")
                      for r in readings.get("rows") or () if not r.get("reading_id")],
        "limitations": list((table or {}).get("limitations") or ()),
        "absences": {"structure_table": table_absence, "layer_notes": notes_absence, "graph_walk": walk_absence,
                     "unreadable_pages": unreadable},
        "notes": {
            "order": "區內照節點 id 的字母序（索引不是名次）；層內公司照首頁的組序、再照代號；沒有個股頁的排在後面。",
            "companies": "坐在這一層＝圖上對這一層有供貨邊的公司（結構表的 supplies_to）；灰的＝不是主清單（不要、無法量、"
                         "非邊緣、還沒寫敘事）或沒有個股頁。",
            "growth": "錢在變多嗎：今天只有落後指標（層代表公司同一曆季營收加總的年增，照抄個股頁「路徑上各層」）；"
                      "還沒宣告代表公司的層量不到、不印。領先的（買方文件、規格、長約）在讀圖正文裡。",
        },
        "freshness": readings.get("freshness"),
        "sources": {"structure_table": (table or {}).get("freshness"), "layer_notes": (notes or {}).get("freshness"),
                    "graph_walk": (walk or {}).get("freshness")},
        "correlation_warning": _CORRELATION_WARNING,
    })


# ---------------------------------------------------------------------------
# 成績單（2026-10-28 使用者照推薦：追蹤表與帳號計分表併成一頁；brainstorm 2026-10-28 定案 7）
# ---------------------------------------------------------------------------

#: 寫下判斷那天的狀態沒記下（第一份 v2 敘事讀不到）——這一組由本路由宣告（L16：缺席的種類由產生它的程式宣告）。
CLAIM_UNRECORDED = "unrecorded"


async def report_card(request: Request) -> Response:
    """「成績單」頁：我們說過的話、追過的來源，後來對不對。

    只**接**已 materialize 的 positions＋structure_readings（的圖預測對錯表），不重算、不加新數字（舊 account_scorecard 已於 2026-12-06 Phase 9A 退役）：
    paper 線照「寫下判斷那天宣告的候選狀態」分組——組照 `.meta.json` 的 `claim_groups`（敘事現在能宣告的幾種，0 也印），
    退役的宣告值（11-03 前的等回落，中文在 `retired_states`）、字彙外或沒記下的狀態照列在後面（不消失，INV-3；
    當時說的話照當時的字分組，不改寫成今天的讀法——INV-6）；組內照 artifact 的列序（代號字母序），**不照報酬排**（排了就是
    跨檔全序，G1），也不算組平均（量測才幾週，平均是雜訊；brainstorm F4）。
    positions 讀不到＝整頁 503（骨架就是它）；另兩份讀不到，那一段寫讀不到、別段照出。"""
    positions, missing = _optional_state(request, "positions")
    if positions is None:
        remedy, note = _STATE_NOTES["positions"]
        return _json({"error": {"kind": "artifact_unavailable", "state_kind": "positions",
                                "reason": (missing or {}).get("reason"), "remedy": remedy, "note": note}}, status=503)
    readings, readings_absence = _optional_state(request, "structure_readings")
    vocab = _read_vocabularies(_store(request)).get("vocabularies") or {}
    declared = [str(g["key"]) for g in vocab.get("claim_groups") or () if g.get("key")]
    labels = {str(g["key"]): str(g.get("label") or g["key"])
              for key in ("list_groups", "claim_groups", "retired_states", "paper_state_exits")
              for g in vocab.get(key) or ()}
    labels.setdefault(CLAIM_UNRECORDED, "寫下那天的狀態沒記下")

    # 每列多兩個中文標籤（複本，不動讀進來的 payload）；其餘照抄
    rows = [{**row, "anchor_label": labels.get(str(row.get("anchor_state")), row.get("anchor_state")),
             "current_label": labels.get(str(row.get("current_state")), row.get("current_state"))}
            for row in ((positions.get("lanes") or {}).get("paper") or {}).get("rows") or ()]
    keys = list(declared)
    keys += sorted({str(r.get("anchor_state") or CLAIM_UNRECORDED) for r in rows} - set(keys))
    claims = []
    for key in keys:
        members = [r for r in rows if str(r.get("anchor_state") or CLAIM_UNRECORDED) == key]
        claims.append({"key": key, "label": labels.get(key, key), "declared": key in declared, "n": len(members),
                       "measured": sum(1 for r in members if r.get("absolute_return") is not None), "rows": members})

    # 圖預測對錯表：照終局分組（組序照 `.meta.json` 的 `prediction_outcomes.order`，字彙外的照列在後面）；每列多層名與讀法的
    # 中文（複本）。不算對錯的終局（改寫、非斷言）畫面只印件數——由 `prediction_outcomes.unjudged` 宣告，讀不到就全部當判過的列出。
    predictions = (readings or {}).get("predictions")
    prediction_groups = None
    if isinstance(predictions, Mapping) and not predictions.get("absence"):
        declared_outcomes = vocab.get("prediction_outcomes") or {}
        unjudged = {str(k) for k in declared_outcomes.get("unjudged") or ()}
        names = vocab.get("node_labels_zh") or {}
        kinds = vocab.get("reading_kinds") or {}
        outcome_labels = (predictions.get("labels") or {}).get("outcomes") or {}
        p_rows = list(predictions.get("rows") or ())
        order = [str(k) for k in declared_outcomes.get("order") or ()]
        order += sorted((set(outcome_labels) | {str(r.get("outcome")) for r in p_rows}) - set(order))
        prediction_groups = []
        for key in order:
            members = [{**r, "node_label": names.get(str(r.get("node"))) or r.get("node"),
                        "kind_label": (kinds.get(str(r.get("kind"))) or {}).get("short") or r.get("kind")}
                       for r in p_rows if str(r.get("outcome")) == key]
            if members:
                prediction_groups.append({"key": key, "label": outcome_labels.get(key, key), "n": len(members),
                                          "judged": key not in unjudged,
                                          "wrong": any(r.get("wrong_kind") for r in members), "rows": members})
    return _json({
        "api_version": API_VERSION,
        "title": "成績單",
        "positions": positions,
        "claims": claims,
        "claims_absence": (None if declared else {
            "kind": "vocabulary_unavailable",
            "reason": "`.meta.json` 沒有 claim_groups（字彙表早於成績單）——這次照 artifact 裡出現的狀態分組、"
                      "0 檔的組不印；重跑 materialize 就會補上"}),
        "predictions": predictions,
        "prediction_groups": prediction_groups,
        "scorecard": None,
        "scorecard_retired": "舊股價帳號計分表已於 2026-12-06（Phase 9A）退役（不再每日抓 200 檔價），由 Phase 9D 主張對帳本接手。",
        "absences": {"structure_readings": readings_absence},
        "freshness": positions.get("freshness"),
        "sources": {"structure_readings": (readings or {}).get("freshness")},
        "analyst_view_tickers": _store(request).tickers(),
        "correlation_warning": _CORRELATION_WARNING,
    })


async def index(request: Request) -> Response:
    return _static_file("index.html")


async def static_asset(request: Request) -> Response:
    return _static_file(request.path_params["asset"])


#: `story.css`：故事頁片段的樣式（Phase 8 Step 8.2；片段不准帶行內樣式，長相全住這裡）。
_ALLOWED_ASSETS = {"index.html", "app.js", "styles.css", "story.css"}


def _static_file(name: str) -> Response:
    """**allowlist**，不是路徑過濾——只有這幾個檔名可以被讀到，沒有 arbitrary file access。"""
    if name not in _ALLOWED_ASSETS:
        raise HTTPException(status_code=404, detail="not found")
    path = STATIC_DIR / name
    if not path.is_file():
        raise HTTPException(status_code=500, detail="static asset missing")
    media = {"html": "text/html; charset=utf-8", "js": "text/javascript; charset=utf-8",
             "css": "text/css; charset=utf-8"}[name.rsplit(".", 1)[1]]
    response = FileResponse(path, media_type=media)
    for key, value in _SECURITY_HEADERS.items():
        response.headers[key] = value
    return response


_CORRELATION_WARNING = (
    "這份圖的組成高度集中：列出 N 檔不等於 N 個獨立機會。全買很可能是同一個賭注下 N 次，"
    "不是分散。alpha 與 beta 也不是兩個獨立風險來源。"
)


def _read_vocabularies(store: ArtifactStore) -> dict[str, Any]:
    """字彙由 materialize 端寫成 `.meta.json`；讀不到就誠實說沒有，**不在這裡補一份**。"""
    path = store.directory / ".meta.json"
    if not path.is_file():
        return {"vocabularies": None,
                "vocabularies_reason": "尚未 materialize——字彙表由 `python -m webapp materialize` 寫下，"
                                       "APP 不自己維護第二份（第二份會立刻開始偏離）"}
    try:
        return {"vocabularies": json.loads(path.read_text(encoding="utf-8"))}
    except (OSError, json.JSONDecodeError):
        return {"vocabularies": None, "vocabularies_reason": "字彙檔解析失敗——請重跑 materialize"}


# ---------------------------------------------------------------------------
# error handling：固定形狀，不吐 stack trace／路徑／credential
# ---------------------------------------------------------------------------

async def http_error(request: Request, exc: Exception) -> Response:
    status = exc.status_code if isinstance(exc, HTTPException) else 500
    known = {404: "not_found", 405: "method_not_allowed", 503: "unavailable"}
    return _json({"error": {"kind": known.get(status, "error"), "status": status,
                            "message": _SAFE_MESSAGES.get(status, "request failed")}}, status=status)


async def unhandled_error(request: Request, exc: Exception) -> Response:
    """任何未預期例外都回同一個固定形狀。**不回 `str(exc)`**——它可能含路徑或查詢內容。"""
    return _json({"error": {"kind": "internal_error", "status": 500,
                            "message": "request failed"}}, status=500)


_SAFE_MESSAGES = {
    404: "not found",
    405: "method not allowed（本 API 只接受 GET／HEAD——沒有任何寫入端點）",
    503: "artifact unavailable",
}


def create_app(directory: Path | None = None, state_directory: Path | None = None,
               code_root: Path | None = None) -> Starlette:
    """建立 read-only app。`methods=["GET"]` 讓任何寫入動詞在路由層就是 405。

    state 目錄不另猜：`resolve_state_dir` 是唯一規則（明示 > analyst 目錄下的 `state/` > 預設）。
    `code_root`：程式指紋的根（預設本套件目錄；測試用）。啟動時記一次，`/health` 每次比對（Phase 6 Step 6.7b）。
    """
    routes = [
        Route("/", index, methods=["GET"]),
        Route("/static/{asset}", static_asset, methods=["GET"]),
        Route(f"/api/{API_VERSION}/health", health, methods=["GET"]),
        Route(f"/api/{API_VERSION}/meta", meta, methods=["GET"]),
        Route(f"/api/{API_VERSION}/structure-table", structure_table, methods=["GET"]),
        Route(f"/api/{API_VERSION}/beta", beta, methods=["GET"]),
        Route(f"/api/{API_VERSION}/graph-walk", graph_walk, methods=["GET"]),
        Route(f"/api/{API_VERSION}/positions", positions, methods=["GET"]),
        Route(f"/api/{API_VERSION}/structure-readings", structure_readings, methods=["GET"]),
        Route(f"/api/{API_VERSION}/candidates", candidates, methods=["GET"]),
        Route(f"/api/{API_VERSION}/layer-notes", layer_notes, methods=["GET"]),
        Route(f"/api/{API_VERSION}/daily", daily, methods=["GET"]),
        Route(f"/api/{API_VERSION}/graph", graph, methods=["GET"]),
        Route(f"/api/{API_VERSION}/report-card", report_card, methods=["GET"]),
        Route(f"/api/{API_VERSION}/stocks", stocks, methods=["GET"]),
        Route(f"/api/{API_VERSION}/stocks/{{ticker}}", stock_detail, methods=["GET"]),
    ]
    app = Starlette(routes=routes, exception_handlers={
        HTTPException: http_error, Exception: unhandled_error})
    app.state.store = ArtifactStore(directory)
    app.state.state_store = StateArtifactStore(resolve_state_dir(directory, state_directory))
    app.state.code_root = str(code_root or CODE_ROOT)
    app.state.code_loaded = code_snapshot(app.state.code_root)
    return app


def bind_host() -> str:
    """預設只綁 127.0.0.1。要綁其他介面必須明示——**外部認證邊界是 Cloudflare Access，不是本程式**。"""
    host = os.environ.get("STOCKBOT_APP_HOST", "127.0.0.1")
    if host != "127.0.0.1" and os.environ.get("STOCKBOT_APP_ALLOW_PUBLIC_BIND") != "1":
        raise RuntimeError(
            f"拒絕綁定 {host}：APP 沒有自己的帳號密碼系統，裸露 origin 等於把 private 研究內容公開。"
            "正確做法是留在 127.0.0.1 並由 Cloudflare Tunnel 轉進來（見 deploy/cloudflare/README.md）；"
            "真的要綁其他介面請明示 STOCKBOT_APP_ALLOW_PUBLIC_BIND=1。")
    return host


def bind_port() -> int:
    raw = os.environ.get("STOCKBOT_APP_PORT", "8790")
    try:
        return int(raw)
    except ValueError:
        return 8790


__all__ = ["API_VERSION", "bind_host", "bind_port", "create_app"]
