"""故事頁的帳（Phase 8 plan `docs/plans/2026-11-26-001-feat-phase8-story-page-app-plan.md` §2.3）。

- 帳：`library/private/alpha/story_pages.jsonl`，一列一版、只追加。**現行頁＝這家公司在帳上的最後一列。**
- 片段原文：`library/private/story_pages/<代號>/<page_id>.html`，寫入後不改。
- 一列：`page_id`、`company_id`、`ticker`、`brief_id`、`created_at`、`author`、`kind`（`page`｜`rebind`）、`html_sha256`、
  `html_path`、`visible_chars`、`warnings`（檢查的 WARN 摘要）、`declaration`（宣告全文）、`rebind_note`、`supersedes_id`。
- `rebind`＝同一份片段、綁到新的一版敘事，必附一句「新舊敘事差在哪、這一頁為什麼還站得住」（skill 的「對版」）。

它**不是 authority**：不決定候選狀態、不擋任何別的寫入、不入圖、不寫 watch。檢查只決定這一頁收不收進這本帳。
規則在 `alpha.narrative.story_page`（純）；這裡只讀寫檔、做需要讀別的帳的核對——現行敘事、等待 registry、圖上節點，
**都用各自現成的讀取函式**，不自己打開別人的 jsonl。壞行不靜默丟（INV-3）。
"""
from __future__ import annotations

import hashlib
import json
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence

from alpha.errors import ContractViolation
from alpha.narrative.story_page import (COLD_READ_DIR, Finding, PageCheck, check_page, cold_read_prompt, normalize_for_match,
                                        parse_fragment, visible_text)

_ROOT = Path(__file__).resolve().parents[2]
STORY_PAGES_PATH = _ROOT / "library" / "private" / "alpha" / "story_pages.jsonl"
STORY_PAGE_DIR = _ROOT / "library" / "private" / "story_pages"
PAGE_FILE = "page.html"
DECLARATION_FILE = "page.json"
RECORD_KINDS: tuple[str, ...] = ("page", "rebind")
_REQUIRED = ("page_id", "company_id", "ticker", "brief_id", "created_at", "kind", "html_sha256", "html_path")
#: 對版一句的最短字數（「差在哪、為什麼還站得住」寫不到這麼短）。
REBIND_NOTE_MIN = 12

BriefLoader = Callable[[str], tuple[Sequence[Any], Sequence[str]]]
WatchLoader = Callable[[], Mapping[str, Any]]
GraphChecker = Callable[[Sequence[str]], "set[str] | None"]


def page_id(company_id: str, brief_id: str, html_sha256: str) -> str:
    canonical = json.dumps({"company_id": company_id, "brief_id": brief_id, "html_sha256": html_sha256},
                           sort_keys=True)
    return "sp_" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


def _safe_slug(ticker: str) -> str:
    """代號當資料夾名：只留英數與 `._-`，開頭的點拿掉（`..` 不能變成上一層）。"""
    slug = "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in str(ticker).strip())
    return slug.lstrip(".") or "_"

# ---------------------------------------------------------------- 讀帳

def read_records(*, path: Path | None = None) -> tuple[list[dict[str, Any]], list[str]]:
    """全部紀錄（檔案順序）；壞行回在第二個 list（不靜默丟）。"""
    target = path or STORY_PAGES_PATH
    if not target.is_file():
        return [], []
    records: list[dict[str, Any]] = []
    errors: list[str] = []
    for number, line in enumerate(target.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            raw = json.loads(line)
            if not isinstance(raw, dict):
                raise ValueError("這一行不是 object")
            for key in _REQUIRED:
                if not isinstance(raw.get(key), str) or not raw[key].strip():
                    raise ValueError(f"缺 {key}")
            if raw["kind"] not in RECORD_KINDS:
                raise ValueError(f"kind 不認得：{raw['kind']}")
            if not isinstance(raw.get("declaration"), dict):
                raise ValueError("缺 declaration")
            records.append(raw)
        except ValueError as exc:
            errors.append(f"{target.name}:{number}: {str(exc)[:120]}")
    return records, errors


def current_pages(*, path: Path | None = None) -> tuple[dict[str, dict[str, Any]], list[str]]:
    """每家公司的現行頁（帳上最後一列）與壞行。"""
    records, errors = read_records(path=path)
    out: dict[str, dict[str, Any]] = {}
    for rec in records:
        out[rec["company_id"]] = rec
    return out, errors


def history(company_id: str, *, path: Path | None = None) -> list[dict[str, Any]]:
    """一家公司的版本史（舊到新）。"""
    records, _errors = read_records(path=path)
    return [r for r in records if r["company_id"] == company_id]


def html_file(record: Mapping[str, Any], *, root: Path | None = None) -> Path:
    raw = Path(str(record["html_path"]))
    return raw if raw.is_absolute() else (root or _ROOT) / raw


def read_html(record: Mapping[str, Any], *, root: Path | None = None) -> str:
    """一列的片段原文。檔不見或內容被改過（sha256 對不上）就 raise——不回半份、不回別的版本。"""
    target = html_file(record, root=root)
    if not target.is_file():
        raise ContractViolation(f"故事頁片段不見了：{record['html_path']}")
    data = target.read_bytes()
    if hashlib.sha256(data).hexdigest() != record["html_sha256"]:
        raise ContractViolation(f"故事頁片段被改過（sha256 對不上帳）：{record['html_path']}")
    return data.decode("utf-8")

# ---------------------------------------------------------------- 跨帳的讀取（預設用現成的函式；測試注入）

def graph_nodes_exist(ids: Sequence[str]) -> set[str] | None:
    """圖上有哪幾個節點（與物化查節點名同一條查詢）。圖連不上回 None——呼叫端印「沒核」，不當成通過。"""
    if not ids:
        return set()
    try:
        from query.structure import _graph_driver

        driver = _graph_driver()
        try:
            with driver.session() as session:
                return {str(r["id"]) for r in session.run("MATCH (n) WHERE n.id IN $ids RETURN n.id AS id",
                                                           ids=list(ids))}
        finally:
            driver.close()
    except Exception:  # noqa: BLE001 — 圖連不上是「沒核」，不是「不存在」
        return None


def _default_watches() -> Mapping[str, Any]:
    from engine_b.event_watch import load_watches

    return load_watches()


def _version_ids(ticker: str, *, brief_loader: BriefLoader | None) -> set[str]:
    """這一檔敘事帳上出現過的每一版 id（判「另一版敘事自己登記的條件」用；別檔的敘事不在裡面）。"""
    from .briefs import read_brief_records

    records, _errors = (brief_loader or read_brief_records)(str(ticker))
    return {str(r.brief_id) for r in records if getattr(r, "brief_id", None)}


def _unresolved_wait_ids(wanted, data):
    counts = Counter(w.get("watch_id") for w in (data or {}).get("watches") or [] if isinstance(w, Mapping))
    ids = sorted(set(wanted))
    return [wid for wid in ids if not counts[wid]], [wid for wid in ids if counts[wid] > 1]


def waits_on_other_versions(decl: Any, bound_brief_id: Any, version_ids: Iterable[str],
                            watches: Mapping[str, Any] | None) -> list[str]:
    """宣告裡掛在「同一檔另一版敘事自己登記」的條件上的等待（watch 來源 `brief:<那一版>#…`）的 key。
    敘事換版時，條件逐字沒變、還在等的沿用原編號（改掛到新版，`engine_b.narrative_watches`，2026-11-27），不會被點名；
    改了字的（或舊的已醒來要處置的）舊版收掉、新版另開編號——照抄舊編號，APP 會把還在等的條件印成「已處理」、對帳也不叫
    （2026-11-27 結案 R2 C2）——rebind 與 add 同一條規則擋。連讀圖、連 thesis 的與日期等待不受影響。"""
    versions = {str(v) for v in version_ids} - {str(bound_brief_id)}
    if not versions or not isinstance(decl, Mapping):
        return []
    by_id = {str(w.get("watch_id")): w for w in (watches or {}).get("watches") or [] if isinstance(w, Mapping)}
    out: list[str] = []
    for wait in decl.get("waits") or []:
        if not isinstance(wait, Mapping) or not isinstance(wait.get("watch_id"), str):
            continue
        source = str((by_id.get(wait["watch_id"]) or {}).get("source_ref") or "")
        if source.startswith("brief:") and source[len("brief:"):].split("#", 1)[0] in versions:
            out.append(str(wait.get("key")))
    return out


def _current_brief(ticker: str, *, brief_loader: BriefLoader | None, today: date | None) -> tuple[Any, list[str]]:
    from alpha.narrative.contracts import RECORD_VERSION_V2, select_brief

    from .briefs import read_brief_records

    records, errors = (brief_loader or read_brief_records)(str(ticker))
    brief = select_brief(list(records), as_of=None, today=today or date.today())
    if brief is None or brief.record_version != RECORD_VERSION_V2:
        return None, list(errors)
    return brief, list(errors)


def company_names(registry: Any) -> dict[str, list[str]]:
    """名冊上每家公司的名字（顯示名＋別名）——W4 比對用。`companies` 是 `IdentityRegistry` 的唯讀屬性。

    不用 `fact_checks.company_names`：那份把代號也當名字（給檔名比對），拿來掃散文會被短代號誤報。"""
    out: dict[str, list[str]] = {}
    for company in registry.companies:
        names = [n for n in (getattr(company, "display_name", None), *getattr(company, "name_aliases", ())) if n]
        if names:
            out[str(company.company_id)] = [str(n) for n in names]
    return out


def _quote_corpus(patterns: Sequence[str], root: Path) -> tuple[str | None, str | None, list[str]]:
    """`quote_sources` 的檔全文（正規化過）。回 (corpus, 沒核的理由, 對到的檔)。"""
    if not patterns:
        return None, "宣告的 quote_sources 是空的", []
    from .sns_questions import FILE as sns_file
    resolved_root = root.resolve()
    files: list[Path] = []
    for pattern in patterns:
        for found in sorted(root.glob(str(pattern).replace("\\", "/"))):
            real = found.resolve()
            if sns_file.casefold() in (real.name.casefold(), found.name.casefold()):
                continue
            if found.is_file() and resolved_root in real.parents and real not in files:
                files.append(real)
    if not files:
        return None, "quote_sources 一個檔都沒對到", []
    corpus = "".join(normalize_for_match(f.read_text(encoding="utf-8", errors="replace")) for f in files)
    return corpus, None, [f.relative_to(resolved_root).as_posix() for f in files]

# ---------------------------------------------------------------- 資料夾的檢查

@dataclass
class FolderReport:
    folder: Path
    ticker: str
    company_id: str | None
    current_brief_id: str | None
    html: str
    html_bytes: bytes
    declaration: Any
    check: PageCheck
    extra: list[Finding] = field(default_factory=list)
    quote_files: list[str] = field(default_factory=list)

    @property
    def findings(self) -> list[Finding]:
        return [*self.check.findings, *self.extra]

    @property
    def errors(self) -> list[Finding]:
        return [f for f in self.findings if f.is_error]

    @property
    def warnings(self) -> list[Finding]:
        return [f for f in self.findings if not f.is_error]

    @property
    def html_sha256(self) -> str:
        return hashlib.sha256(self.html_bytes).hexdigest()

    def as_dict(self) -> dict[str, Any]:
        return {"folder": str(self.folder), "ticker": self.ticker, "company_id": self.company_id,
                "current_brief_id": self.current_brief_id, "visible_chars": self.check.visible_chars,
                "html_sha256": self.html_sha256, "quote_files": self.quote_files,
                "errors": [f.as_dict() for f in self.errors], "warnings": [f.as_dict() for f in self.warnings]}


def load_folder(folder: Path) -> tuple[bytes, Any, list[Finding]]:
    """讀 `page.html` 與 `page.json`。讀不到或不是 JSON 就變成問題，不丟例外。"""
    problems: list[Finding] = []
    html_bytes = b""
    decl: Any = None
    page = Path(folder) / PAGE_FILE
    if page.is_file():
        html_bytes = page.read_bytes()
        try:
            html_bytes.decode("utf-8")
        except UnicodeDecodeError:
            problems.append(Finding("E2", f"{PAGE_FILE} 不是 UTF-8"))
            html_bytes = b""
    else:
        problems.append(Finding("E2", f"資料夾裡沒有 {PAGE_FILE}"))
    target = Path(folder) / DECLARATION_FILE
    if target.is_file():
        try:
            decl = json.loads(target.read_text(encoding="utf-8"))
        except ValueError as exc:
            problems.append(Finding("E5", f"{DECLARATION_FILE} 不是 JSON：{str(exc)[:80]}"))
    else:
        problems.append(Finding("E5", f"資料夾裡沒有 {DECLARATION_FILE}"))
    return html_bytes, decl, problems


def other_page_sentences(company_id: str | None, *, path: Path | None = None,
                         root: Path | None = None) -> dict[str, list[str]]:
    """別家的現行頁 → 正文句（E8 跨頁那一半）。這一家自己的現行頁不算（換版時新舊兩版本來就大半一樣）。
    帳有壞行就 raise（呼叫端印 W14「沒核」）——壞行那一家的頁比不到，不得當成核過（INV-3）。"""
    from ..narrative.story_page import parse_fragment, prose_sentences

    pages, errors = current_pages(path=path)
    if errors:
        raise ContractViolation(f"故事頁帳有 {len(errors)} 行壞行：{errors[0]}")
    out: dict[str, list[str]] = {}
    for cid, rec in pages.items():
        if cid == company_id:
            continue
        fragment, _problems = parse_fragment(read_html(rec, root=root))
        out[str(rec.get("ticker") or cid)] = prose_sentences(fragment)
    return out


def check_folder(folder: Path, *, registry: Any = None, brief_loader: BriefLoader | None = None,
                 watch_loader: WatchLoader | None = None, graph_checker: GraphChecker | None = None,
                 root: Path | None = None, today: date | None = None,
                 other_pages: Callable[[str | None], Mapping[str, Sequence[str]]] | None = None) -> FolderReport:
    """一個故事頁資料夾的全部檢查（純規則＋跨帳核對）。不寫任何東西。
    `other_pages`：別家現行頁的正文句（E8 跨頁那一半，修訂 A9）；讀不到 → W14「沒核」（不是通過）。"""
    folder = Path(folder)
    root = root or _ROOT
    html_bytes, decl, load_problems = load_folder(folder)
    html = html_bytes.decode("utf-8") if html_bytes else ""
    if registry is None:
        from identity.registry import get_registry

        registry = get_registry()
    ticker = str(decl.get("ticker") or "").strip() if isinstance(decl, Mapping) else ""
    patterns = list(decl.get("quote_sources") or []) if isinstance(decl, Mapping) and isinstance(
        decl.get("quote_sources"), list) else []
    corpus, quote_note, quote_files = _quote_corpus([p for p in patterns if isinstance(p, str)], root)
    check = check_page(html, decl, company_names=company_names(registry),
                       quote_corpus=corpus, quote_note=quote_note) if html else PageCheck([], 0, "")
    extra: list[Finding] = list(load_problems)
    company_id = registry.company_id_for_ticker(ticker) if ticker else None
    current_brief_id: str | None = None
    if ticker and company_id is None:
        extra.append(Finding("E5", f"{ticker} 不在名冊（config/company_identity.json）——先補名冊，不從公司名猜（INV-1）"))
    if ticker:
        brief, errors = _current_brief(ticker, brief_loader=brief_loader, today=today)
        if brief is None:
            extra.append(Finding("E5", f"{ticker} 沒有現行的 v2 敘事——故事頁綁一版敘事，先寫敘事"
                                 + (f"（敘事帳有 {len(errors)} 行解析失敗）" if errors else "")))
        else:
            current_brief_id = str(brief.brief_id)
            if isinstance(decl, Mapping) and decl.get("brief_id") != current_brief_id:
                extra.append(Finding("E5", f"brief_id 要是現行那一版敘事 {current_brief_id}（宣告寫的是 {decl.get('brief_id')}）"))
    if isinstance(decl, Mapping):
        waits = [w for w in (decl.get("waits") or []) if isinstance(w, Mapping)]
        wanted = sorted({str(w["watch_id"]) for w in waits if isinstance(w.get("watch_id"), str)})
        if wanted:
            data = (watch_loader or _default_watches)()
            missing, duplicates = _unresolved_wait_ids(wanted, data)
            if missing:
                extra.append(Finding("E5", "waits 的 watch_id 在等待 registry 找不到：" + "、".join(missing)))
            if duplicates:
                extra.append(Finding("E5", "waits 的 watch_id 在等待 registry 重複：" + "、".join(duplicates)))
            if ticker:
                old = waits_on_other_versions(decl, decl.get("brief_id"), _version_ids(ticker, brief_loader=brief_loader), data)
                if old:
                    extra.append(Finding("E5", "waits 掛在這一檔另一版敘事自己登記的條件上（換版時改了字或已醒來，舊的收掉、新版另開了編號）："
                                         + "、".join(old) + "——照 watch 來源的 brief:<id>#<第幾條> 換成這一版的編號"))
        rides = [r for r in (decl.get("rides") or []) if isinstance(r, str) and r.strip()]
        if rides:
            found = (graph_checker or graph_nodes_exist)(rides)
            if found is None:
                extra.append(Finding("W10", "rides 的節點沒核（圖連不上）——不是通過，圖回來再跑一次 check", tuple(rides[:10])))
            else:
                missing = [r for r in rides if r not in found]
                if missing:
                    extra.append(Finding("E5", "rides 的節點在圖上找不到：" + "、".join(missing)))
        cold = decl.get("cold_read")
        if isinstance(cold, Mapping) and isinstance(cold.get("report"), str) and "skipped" not in cold:
            report = (folder / cold["report"]).resolve()
            if folder.resolve() not in report.parents or not report.is_file():
                extra.append(Finding("E6", f"冷讀回報 {cold['report']} 不在這個資料夾裡"))
    if html:
        # E8 跨頁那一半（修訂 A9）：和別家現行頁逐字一樣的正文句
        from ..narrative.story_page import parse_fragment, shared_sentence_problems

        try:
            ledger = Path(root) / STORY_PAGES_PATH.relative_to(_ROOT)     # 帳跟著 root 走（同一個根讀帳與讀頁）
            others = (other_pages or (lambda cid: other_page_sentences(cid, path=ledger, root=root)))(company_id)
        except Exception as exc:  # noqa: BLE001 — 讀不到別家的頁：照說沒核，不是通過
            extra.append(Finding("W14", f"跨頁逐字一樣的說明沒核（別家的現行頁讀不到：{type(exc).__name__}："
                                        f"{str(exc)[:80]}）——不是通過"))
        else:
            extra.extend(shared_sentence_problems(parse_fragment(html)[0], others))
    return FolderReport(folder=folder, ticker=ticker, company_id=company_id, current_brief_id=current_brief_id,
                        html=html, html_bytes=html_bytes, declaration=decl, check=check, extra=extra,
                        quote_files=quote_files)

# ---------------------------------------------------------------- 寫入

def _append(record: Mapping[str, Any], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    from engine_b.writer_lock import append_ledger
    with append_ledger(path) as handle:
        handle.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")


def _stored_path(target: Path, root: Path) -> str:
    try:
        return target.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return target.resolve().as_posix()


def add_page(folder: Path, *, path: Path | None = None, page_dir: Path | None = None, root: Path | None = None,
             registry: Any = None, brief_loader: BriefLoader | None = None, watch_loader: WatchLoader | None = None,
             graph_checker: GraphChecker | None = None, now: datetime | None = None, today: date | None = None,
             author: str = "session") -> tuple[dict[str, Any], FolderReport]:
    """唯一的寫入入口：先 `check_folder`；有 ERROR 就整筆拒收（什麼都不寫）。沒有才把片段複製進私有區、帳追加一列。"""
    from shared.redaction import sensitive_payload_path

    root = root or _ROOT
    ledger = path or STORY_PAGES_PATH
    report = check_folder(folder, registry=registry, brief_loader=brief_loader, watch_loader=watch_loader,
                          graph_checker=graph_checker, root=root, today=today,
                          other_pages=lambda cid: other_page_sentences(cid, path=ledger, root=root))
    if report.errors:
        raise ContractViolation("故事頁拒收（沒寫）：\n  - " + "\n  - ".join(f.line() for f in report.errors))
    decl = dict(report.declaration)
    current, _errors = current_pages(path=ledger)
    head = current.get(str(report.company_id))
    sha = report.html_sha256
    if head is not None and head["html_sha256"] == sha and head["brief_id"] == decl["brief_id"]:
        raise ContractViolation(f"跟現行那一頁（{head['page_id']}）一樣——不必再寫")
    pid = page_id(str(report.company_id), str(decl["brief_id"]), sha)
    target = (page_dir or STORY_PAGE_DIR) / _safe_slug(report.ticker) / f"{pid}.html"
    if target.exists() and target.read_bytes() != report.html_bytes:
        raise ContractViolation(f"{target} 已經存在、內容不同——片段寫入後不改，先查是怎麼回事")
    stamp = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat()
    record: dict[str, Any] = {
        "page_id": pid, "company_id": report.company_id, "ticker": report.ticker, "brief_id": decl["brief_id"],
        "created_at": stamp, "author": author, "kind": "page", "html_sha256": sha,
        "html_path": _stored_path(target, root), "visible_chars": report.check.visible_chars,
        "warnings": [f.line() for f in report.warnings], "declaration": decl, "rebind_note": None,
        "supersedes_id": head["page_id"] if head else None,
    }
    from engine_b import writer_lock
    import os
    if os.environ.get(writer_lock.BORROW_ENV) or os.environ.get(writer_lock.OWNER_ENV, "").strip() not in ("", writer_lock.INTERACTIVE_OWNER):
        from engine_b.auto_deep import require_assignment, require_maintenance
        try:
            if _errors:
                raise ValueError("故事帳不完整")
            cold = decl["cold_read"]
            if "skipped" in cold or not (folder / cold["report"]).read_bytes().strip():
                raise ValueError("缺獨立冷讀回報，不能交稿")
            if any(f.code in {"W6", "W10"} for f in report.warnings):
                raise ValueError("長引文或圖節點尚未核實")
            if head is None:
                require_assignment(report.ticker, report.company_id, decl["brief_id"], story=True)
            else:
                # 例行對版遇到等待換號等變化，不能只 rebind，須交修正版。
                require_maintenance()
                brief = current_brief(report.ticker, brief_loader=brief_loader, today=today)
                if not brief or not page_gaps(head, brief):
                    raise ValueError("既有故事沒有待修的對版缺口")
        except (ValueError, RuntimeError) as exc:
            raise ContractViolation(f"排程交故事拒收：{exc}") from exc
    if sensitive_payload_path(record, "story_pages") is not None:
        raise ContractViolation("內容像密鑰，拒收")
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.exists():
        target.write_bytes(report.html_bytes)
    _append(record, ledger)
    return record, report


def _short_book(path: Path | None):
    """兩本帳同目錄。測試與離線重放不回讀正式短故事。"""
    from . import stories

    target = path.with_name(stories.STORIES_PATH.name) if path else stories.STORIES_PATH
    heads, errors = stories.current_stories(path=target)
    if errors:
        raise ContractViolation(f"短故事帳有 {len(errors)} 行讀不懂：{errors[0]}")
    return target, heads


def _same_subject(row, brief):
    return row["company_id"] == brief.company_id and row["ticker"] == brief.ticker


def _copy_spec(head, brief, records, shorts, *, today):
    """只有緊鄰舊版且內容相同才可機械沿用。日期、理由、依據、反證和順序都不能悄悄變。"""
    from dataclasses import fields
    from alpha.narrative.contracts import select_brief
    from . import stories

    previous = select_brief([r for r in records if r.brief_id != brief.brief_id],
                            as_of=None, today=today or date.today())
    if (not previous or previous.company_id != brief.company_id or previous.ticker != brief.ticker
            or (brief.supersedes_id and brief.supersedes_id != previous.brief_id)
            or head["brief_id"] not in {brief.brief_id, previous.brief_id}):
        raise ContractViolation("短故事無法核對相鄰版本，請逐格重寫")
    source = shorts.get(previous.brief_id)
    if not source or not _same_subject(source, previous):
        raise ContractViolation("上一版缺同一公司的短故事，請逐格重寫")
    # note 記錄換版經過。正文、候選理由、來源、時點觀測和反證逐項看原欄位。
    meta = {"brief_id", "supersedes_id", "created_at", "author", "note"}
    changed = [f.name for f in fields(brief) if f.name not in meta
               and getattr(previous, f.name) != getattr(brief, f.name)]
    if changed:
        raise ContractViolation("不能照抄短故事，請重核變動欄位 " + "、".join(changed))
    body = {k: source[k] for k in ("slots", "candidate", "evidence", *stories.OPTIONAL_STORY_KEYS) if k in source}
    if stories.story_id(previous.brief_id, source["created_at"], body) != source["story_id"]:
        raise ContractViolation("舊短故事內容與編號不符，不能對版")
    return {"brief_id": brief.brief_id, **body}, source["story_id"]


def rebind_page(ticker: str, note: str, *, path: Path | None = None, root: Path | None = None, registry: Any = None,
                brief_loader: BriefLoader | None = None, watch_loader: WatchLoader | None = None,
                now: datetime | None = None, today: date | None = None, author: str = "session") -> dict[str, Any]:
    """對版：現行頁（同一份片段）綁到現行那一版敘事。必附一句「新舊敘事差在哪、這一頁為什麼還站得住」。
    頁上的等待掛在舊版自己登記的條件上就拒收（`waits_on_other_versions`）——條件逐字沒變的換版時已沿用到新版、不會擋；
    擋下的是改了字或已醒來的那幾條，舊編號已收掉，要重對號後 `add`。"""
    root = root or _ROOT
    if registry is None:
        from identity.registry import get_registry

        registry = get_registry()
    company = registry.company_id_for_ticker(str(ticker).strip())
    if company is None:
        raise ContractViolation(f"{ticker} 不在名冊——先補名冊，不從公司名猜（INV-1）")
    from .briefs import read_brief_records
    from . import stories
    ticker = str(ticker).strip()
    brief_loader = brief_loader or read_brief_records
    records, errors = brief_loader(ticker)
    if errors:
        raise ContractViolation(f"敘事帳讀不全：{errors[0]}")
    brief, _ = _current_brief(ticker, brief_loader=lambda _: (records, []), today=today)
    if brief is None:
        raise ContractViolation(f"{ticker} 沒有現行的 v2 敘事——沒有東西可以對版")
    ledger = path or STORY_PAGES_PATH
    pages, errors = current_pages(path=ledger)
    if errors:
        raise ContractViolation(f"故事頁帳讀不全：{errors[0]}")
    head = pages.get(company)
    if head is None:
        raise ContractViolation(f"{ticker} 還沒有故事頁——先寫（python -m alpha story-page add <資料夾>）")
    if not _same_subject(head, brief) or brief.ticker != ticker:
        raise ContractViolation("名冊、故事頁與敘事主體不一致，不能對版")
    book, shorts = _short_book(path)
    current = shorts.get(brief.brief_id)
    if current and not _same_subject(current, brief):
        raise ContractViolation("現行短故事主體不一致，不能對版")
    long_ready = head["brief_id"] == brief.brief_id
    if long_ready and current:
        raise ContractViolation(f"{ticker} 的故事頁已經對著現行那一版敘事（{brief.brief_id}）——不必對版")
    text = " ".join(str(note or "").split())
    if len(text) < REBIND_NOTE_MIN:
        raise ContractViolation(f"對版要寫一句（{REBIND_NOTE_MIN} 字以上）：新舊兩版敘事差在哪、這一頁為什麼還站得住")
    from shared.redaction import sensitive_payload_path
    if sensitive_payload_path({"rebind_note": text}, "story_pages") is not None:
        raise ContractViolation("對版說明像密鑰，拒收")
    watches = (watch_loader or _default_watches)()
    decl = head.get("declaration")
    if not isinstance(decl, Mapping):
        raise ContractViolation("舊頁宣告讀不到，不能對版")
    if not isinstance(decl.get("waits"), list):
        raise ContractViolation("舊頁等待清單不全，不能對版")
    # watch_id 為 null 是已列在⑤的未登記事項，與登記過卻找不到要分開。
    wanted = []
    for wait in decl["waits"]:
        if not isinstance(wait, Mapping) or "watch_id" not in wait:
            raise ContractViolation("舊頁等待欄位不全，不能對版")
        wid = wait["watch_id"]
        if wid is not None:
            if not isinstance(wid, str) or not wid.strip():
                raise ContractViolation("舊頁等待編號無法辨認，不能對版")
            wanted.append(wid)
    missing, duplicates = _unresolved_wait_ids(wanted, watches)
    if missing or duplicates:
        why = (["找不到 " + "、".join(missing)] if missing else []) + (["重複 " + "、".join(duplicates)] if duplicates else [])
        raise ContractViolation("舊頁等待編號待核，長短故事均未寫入：" + "，".join(why))
    old = waits_on_other_versions(decl, brief.brief_id, {r.brief_id for r in records}, watches)
    if old:
        raise ContractViolation(
            f"{ticker} 頁上有 {len(old)} 條等待掛在舊版敘事自己登記的條件上（{'、'.join(old[:5])}{'…' if len(old) > 5 else ''}）"
            "——它們換版時改了字或已醒來，舊的收掉、新版另開了編號，照抄會把還在等的條件印成「已處理」。照 watch 來源的 brief:<id>#<第幾條> "
            "把宣告換成新版的編號，再 python -m alpha story-page add <資料夾>")
    read_html(head, root=root)            # 片段還在、沒被改過才對版
    import os
    from engine_b import writer_lock
    if (os.environ.get(writer_lock.BORROW_ENV)
            or os.environ.get(writer_lock.OWNER_ENV, "").strip() not in ("", writer_lock.INTERACTIVE_OWNER)):
        from engine_b.auto_deep import require_maintenance
        try:
            require_maintenance()
        except (ValueError, RuntimeError) as exc:
            raise ContractViolation(f"排程對版拒收：{exc}") from exc
    copied = None
    if not current:
        spec, source_id = _copy_spec(head, brief, records, shorts, today=today)
        # 短版先經原寫入入口重驗。若後續長版寫入中斷，⑤ 仍保留長版缺口，重試不重寫短版。
        copied = stories.write_story(ticker, spec, path=book, registry=registry, brief_loader=brief_loader,
                                     today=today, now=now, author=author, rebind_from=source_id, rebind_note=text)
        if long_ready:
            return {**head, "short_only": True, "copied_story_id": copied["story_id"]}
    stamp = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat()
    record = {**{k: head.get(k) for k in ("company_id", "ticker", "html_sha256", "html_path", "visible_chars",
                                         "warnings", "declaration")},
              "page_id": page_id(company, str(brief.brief_id), str(head["html_sha256"])),
              "brief_id": str(brief.brief_id), "created_at": stamp, "author": author, "kind": "rebind",
              "rebind_note": text, "supersedes_id": head["page_id"]}
    if copied:
        record["copied_story_id"] = copied["story_id"]
    _append(record, ledger)
    return record


def page_status(record: Mapping[str, Any], current_brief_id: str | None) -> str:
    """一頁對現行敘事的狀態：`current`／`stale`（敘事換版了，還沒對版）／`no_brief`（現在沒有現行的 v2 敘事）。"""
    if current_brief_id is None:
        return "no_brief"
    return "current" if record.get("brief_id") == current_brief_id else "stale"


def current_brief(ticker: str, *, brief_loader: BriefLoader | None = None, today: date | None = None) -> Any:
    """這一檔現行的 v2 敘事（沒有＝None）。寫入核對、物化、對帳三處共用這一個定義。"""
    return _current_brief(ticker, brief_loader=brief_loader, today=today)[0]

# ---------------------------------------------------------------- 冷讀包（plan §2.8；派工、對照、記帳住 skills/stock-story「冷讀」）

COLD_READ_PAGE = "PAGE.txt"
COLD_READ_PROMPT_FILE = "PROMPT.md"


def cold_pack(folder: Path) -> tuple[Path, Path]:
    """在寫作資料夾裡寫 `coldread/PAGE.txt`（看得到的字——量字數與 W 類檢查用的同一個函式；摺疊裡的出處與原話不在）
    與 `coldread/PROMPT.md`（`cold_read_prompt`，提示唯一一份）。讀者的回報由主 session 存成 `coldread/REPORT.md`
    （宣告的 `cold_read.report`）。不讀別的帳、不改片段；片段不見了就 raise。"""
    source = Path(folder) / PAGE_FILE
    if not source.is_file():
        raise ContractViolation(f"資料夾裡沒有 {PAGE_FILE}：{folder}")
    root, _problems = parse_fragment(source.read_text(encoding="utf-8"))
    out = Path(folder) / COLD_READ_DIR
    out.mkdir(parents=True, exist_ok=True)
    page = out / COLD_READ_PAGE
    page.write_text(visible_text(root), encoding="utf-8", newline="\n")
    prompt = out / COLD_READ_PROMPT_FILE
    prompt.write_text(cold_read_prompt(str(page.resolve())), encoding="utf-8", newline="\n")
    return page, prompt

# ---------------------------------------------------------------- 故事和系統對不上的三種（plan §2.6）

#: 封閉字彙（順序＝印的順序）。三種都是互動 session 自己清得掉的：圖上缺的那一層只要求登記成線索，不要求入圖（L14④）。
STORY_PAGE_GAP_KINDS: tuple[str, ...] = ("stale", "unregistered_wait", "ride_mismatch")
#: 每一種的短標（⑤「故事頁該對版」的工作量與 `story-page gaps` 照印；字只有這一份）。
STORY_PAGE_GAP_LABELS: dict[str, str] = {
    "stale": "敘事換版",
    "unregistered_wait": "等待沒登記",
    "ride_mismatch": "押的單位對不上",
}
#: 每一種怎麼清（`story-page gaps` 與待做清單照印；字只有這一份）。
STORY_PAGE_GAP_REMEDY: dict[str, str] = {
    "stale": "先核對短故事和長頁。舊短故事依據或反證變了就先重寫，沒有變才 rebind（等待掛在舊版自己登記的條件上時 rebind 會拒收——"
             "照 watch 來源的 brief:<id>#<第幾條> 換成新版的編號再 add），變了就小修後 add",
    "unregistered_wait": "敘事換版把它登記成反證或加碼條件，再 add 一版補上 watch_id；不該等的就從頁上拿掉",
    "ride_mismatch": "敘事換版改押；圖上沒有的那一層登記成線索（入圖照人工 go）",
}


def page_gaps(record: Mapping[str, Any], brief: Any) -> list[dict[str, Any]]:
    """一頁對現行敘事的對不上（§2.6）。`brief`＝這一檔現行的 v2 敘事（None＝現在沒有）。每項 `{kind, text, items}`，
    `text` 是給人讀的一句。純函式：不讀任何帳。"""
    decl = record.get("declaration") if isinstance(record.get("declaration"), Mapping) else {}
    out: list[dict[str, Any]] = []
    if brief is None:
        out.append({"kind": "stale", "text": "現在沒有現行的 v2 敘事——這一頁綁的那一版已經不是現行", "items": []})
    elif record.get("brief_id") != brief.brief_id:
        out.append({"kind": "stale", "text": f"敘事在 {brief.created_on.isoformat()} 換版了，這一頁還沒對版",
                    "items": [str(record.get("brief_id")), str(brief.brief_id)]})
    waits = [w for w in (decl.get("waits") or []) if isinstance(w, Mapping)]
    loose = [str(w.get("key")) for w in waits if w.get("watch_id") is None]
    if loose:
        out.append({"kind": "unregistered_wait", "text": f"頁上寫了 {len(loose)} 件要等的事，系統還沒登記", "items": loose})
    rides = [str(r) for r in (decl.get("rides") or []) if isinstance(r, str)]
    off = []
    if brief is not None:
        brief_nodes = {str(getattr(r, "node", "")) for r in (getattr(brief, "rides", None) or ())}
        off = [r for r in rides if r not in brief_nodes]
    unled = [str(g.get("text")) for g in (decl.get("graph_gaps") or [])
             if isinstance(g, Mapping) and not g.get("lead_ids")]
    if off or unled:
        bits = []
        if off:
            bits.append(f"故事押的 {len(off)} 個節點不在現行敘事押的單位裡")
        if unled:
            bits.append(f"圖上缺的 {len(unled)} 處還沒登記成線索")
        out.append({"kind": "ride_mismatch", "text": "；".join(bits), "items": [*off, *unled]})
    return out


#: 頁上等待的徽章字（APP 經 `.meta.json` 照印；前四個是等待 registry 的狀態 `engine_b.event_watch.WATCH_STATUSES`，
#: 後三個是這裡對不到 registry 的三種——測試核對 registry 每一種狀態都有字，新增狀態不會以原文上畫面）。
WAIT_STATUS_LABELS: dict[str, str] = {
    "active": "已登記・在等",
    "fired": "已登記・醒了，該重看",
    "consumed": "已登記・已處理",
    "expired": "已登記・到期了，該重問",
    "unregistered": "還沒登記",
    "missing": "登記的 id 在等待 registry 找不到",
    "unread": "等待 registry 這一輪沒讀到",
}


def wait_states(record: Mapping[str, Any], watches: Mapping[str, Mapping[str, Any]] | None) -> list[dict[str, Any]]:
    """頁上每一條等待對到等待 registry 的狀態。`watches`＝watch_id → watch（None＝這一輪沒讀到 registry）。
    `status`：registry 的狀態；`unregistered`＝頁上寫了、還沒登記；`missing`＝寫了 id、registry 找不到（讀取問題，
    不算進對不上的三種）；`unread`＝registry 沒讀到。"""
    decl = record.get("declaration") if isinstance(record.get("declaration"), Mapping) else {}
    out = []
    for wait in decl.get("waits") or []:
        if not isinstance(wait, Mapping):
            continue
        watch_id = wait.get("watch_id")
        row = {"key": wait.get("key"), "kind": wait.get("kind"), "watch_id": watch_id,
               "status": None, "wake_on": None, "expires": None}
        if watch_id is None:
            row["status"] = "unregistered"
        elif watches is None:
            row["status"] = "unread"
        elif str(watch_id) not in watches:
            row["status"] = "missing"
        else:
            watch = watches[str(watch_id)]
            row.update({"status": watch.get("status"), "wake_on": watch.get("until"), "expires": watch.get("expires")})
        out.append(row)
    return out


def gaps_now(*, today: date | None = None, path: Path | None = None,
             brief_loader: BriefLoader | None = None) -> list[dict[str, Any]]:
    """現在故事頁和系統對不上的（⑤「故事頁該對版」與 `python -m alpha story-page gaps` 共用，L16；APP 個股頁的那幾條
    是物化時同一個 `page_gaps`）。每一檔現行頁對現行敘事（`current_brief`，寫入核對與物化同一個定義）跑一次；
    每項 `{ticker, company_id, page_id, kind, text, items, since}`——`since`＝這一種從哪天起對不上：敘事換版＝新一版的日子，
    等待沒登記＝這一頁寫進帳的日子，押的單位對不上＝兩者取晚的。
    帳有壞行就 raise——讀不懂哪一版是現行頁，計數就是未讀到，不是 0（INV-3）。帳還不存在＝還沒有任何一頁，是真的 0。"""
    pages, errors = current_pages(path=path)
    if errors:
        raise ContractViolation(f"故事頁的帳有 {len(errors)} 行讀不懂：{errors[0]}")
    shorts = _short_book(path)[1] if pages else {}
    out: list[dict[str, Any]] = []
    for company in sorted(pages, key=lambda c: str(pages[c].get("ticker"))):
        record = pages[company]
        brief, errors = _current_brief(str(record["ticker"]), brief_loader=brief_loader, today=today)
        if errors or (brief and not _same_subject(record, brief)):
            raise ContractViolation(f"{record['ticker']} 敘事有壞行或主體不符")
        page_on = str(record.get("created_at") or "")[:10]
        brief_on = brief.created_on.isoformat() if brief is not None else ""
        since = {"stale": brief_on or page_on, "unregistered_wait": page_on, "ride_mismatch": max(page_on, brief_on)}
        gaps = page_gaps(record, brief)
        if brief:
            short = shorts.get(brief.brief_id)
            if short and not _same_subject(short, brief):
                raise ContractViolation(f"{record['ticker']} 短故事主體不符")
            if not short:
                stale = next((g for g in gaps if g["kind"] == "stale"), None)
                if not stale:
                    stale = {"kind": "stale", "text": "長頁已對版", "items": []}
                    gaps.insert(0, stale)
                stale["text"] += "，短故事未對現行敘事"
                stale["items"].append("短故事")
        for gap in gaps:
            out.append({"ticker": str(record["ticker"]), "company_id": company, "page_id": record["page_id"], **gap,
                        "since": since[gap["kind"]]})
    return out


def current_brief_ids(tickers: Iterable[str], *, brief_loader: BriefLoader | None = None,
                      today: date | None = None) -> dict[str, str | None]:
    """代號 → 現行 v2 敘事的 id（沒有＝None）。"""
    out: dict[str, str | None] = {}
    for ticker in tickers:
        brief, _errors = _current_brief(ticker, brief_loader=brief_loader, today=today)
        out[ticker] = str(brief.brief_id) if brief is not None else None
    return out


__all__ = [
    "COLD_READ_PAGE", "COLD_READ_PROMPT_FILE", "DECLARATION_FILE", "FolderReport", "PAGE_FILE", "RECORD_KINDS",
    "STORY_PAGES_PATH", "STORY_PAGE_DIR", "cold_pack",
    "STORY_PAGE_GAP_KINDS", "STORY_PAGE_GAP_LABELS", "STORY_PAGE_GAP_REMEDY", "WAIT_STATUS_LABELS", "add_page", "check_folder",
    "company_names", "current_brief", "current_brief_ids", "current_pages", "gaps_now", "graph_nodes_exist", "history",
    "html_file", "load_folder", "page_gaps",
    "page_id", "page_status", "read_html", "read_records", "rebind_page", "wait_states", "waits_on_other_versions",
]
