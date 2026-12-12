"""層邊界的 import 掃描。

這一組守的是**依賴方向**，而依賴方向是這次重構最容易在不知不覺中壞掉的東西——
壞掉時沒有任何測試會紅，只會多一條 import，然後三個月後發現 `alpha/` 需要 Neo4j
才能跑單元測試。

每條斷言都附「空跑檢查」的做法：故意加一行違規的 import，確認它會紅。
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

#: 新架構的三個 package。
NEW_LAYERS = ("alpha", "portfolio", "risk")

#: **Engine D 不得 import 的層。**
#:
#: ⚠ `risk` **不在列上**，而且那是刻意的：pipeline 是
#: `alpha → portfolio → risk → Engine D`，Engine D 的職責**就是執行硬上限**，
#: 所以它消費 `risk/policy.py` 的政策數值是正確方向（下游消費上游）。
#: 真正不准的是反過來——`risk/` 不得 import `decision_lab`（見下一條測試）。
#:
#: `briefing` 在列上是 B6 的核心約束：組裝層看得到所有層，所以 Engine D 一旦
#: import 它，就等於把組裝點搬回 `decision_lab/`——而那正是 `brief.py` 長成
#: 1,462 行全系統儀表板的機制（`engine-d-decomposition.md` §0 第 3 點）。
#: `decision_lab/cli.py` 是 entry point，列在 `COMPOSITION_ROOTS` 例外裡。
FORBIDDEN_FOR_ENGINE_D = ("alpha", "portfolio", "briefing")

#: 掃描範圍：所有 first-party package（不含 tests 與 .venv）。
CORE_PACKAGES = (
    "alpha", "portfolio", "risk", "shared", "intake", "briefing",
    "decision_lab", "engine_b", "engine_c",
    "query", "loader", "thesis", "identity", "storage",
    "fetchers", "notifications", "crons", "scripts",
)

#: Cypher 偵測。⚠ **刻意大小寫敏感，且前面不得是 `.`**——第一版用 IGNORECASE，
#: 結果把 `alpha/identity.py` 的 `_ENTITY_RE.match(` 判成 Cypher `MATCH (`。
#: 那是本 session 第二次「gate 攔下的是格式而不是風險」（L15），修法一樣是
#: **改它問問題的方式**：本 repo 的 Cypher 常數一律大寫，Python 的方法呼叫一律小寫且帶 `.`。
_CYPHER = re.compile(r"(?<![.\w])(MATCH|MERGE|OPTIONAL MATCH)\s*\(")


def _python_files(package: str) -> list[Path]:
    root = ROOT / package
    if not root.exists():
        return []
    return [p for p in root.rglob("*.py") if "__pycache__" not in p.parts]


def _imported_roots(path: Path) -> set[str]:
    """該檔 import 了哪些 top-level 模組（含函式內的延遲 import）。"""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except SyntaxError:  # pragma: no cover - 不應發生
        pytest.fail(f"{path} 無法解析")
    roots: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            roots.add(node.module)
    return roots


def _rel(path: Path) -> str:
    return path.relative_to(ROOT).as_posix()


# ---------------------------------------------------------------------------
# 1. alpha/ 是純的
# ---------------------------------------------------------------------------

FORBIDDEN_IN_ALPHA = (
    "neo4j", "yfinance", "anthropic", "decision_lab", "engine_c", "engine_b",
    "loader", "query", "thesis", "fetchers",
    "portfolio", "risk", "requests", "pandas",
)


#: **唯一允許碰外部世界的 `alpha/` 子套件。**
#: Phase 1 的測試 docstring 已預告：「Phase 2 的 concrete provider 住
#: `alpha/providers/`，屆時本條要**明確加例外，不是整條刪掉**」——現在兌現。
#: `alpha/contracts.py`／`causal.py`／`identity.py` 永遠不該需要資料庫。
ALPHA_IO_SUBPACKAGE = "alpha/providers/"

#: `alpha/cli.py` 允許 import `identity`——ticker → CompanyId 必須經 registry
#: 解析而不是用猜的（INV-1／F-01）。這是**窄**例外，不是把 cli 排除在檢查外。
ALPHA_IDENTITY_CONSUMERS = frozenset({"alpha/cli.py"})


def test_alpha_core_has_no_external_or_engine_dependencies() -> None:
    """`alpha/` 的**契約與模型層**維持零外部相依（要能離線測試）。

    空跑檢查：在 `alpha/contracts.py` 加一行 `import neo4j` → 這條會紅。
    """
    offenders: list[str] = []
    for path in _python_files("alpha"):
        rel = _rel(path)
        if rel.startswith(ALPHA_IO_SUBPACKAGE):
            continue
        for module in _imported_roots(path):
            root = module.split(".")[0]
            if rel in COMPOSITION_ROOTS and root in ("identity", "decision_lab"):
                continue
            if root in FORBIDDEN_IN_ALPHA:
                offenders.append(f"{rel} → {module}")
    assert not offenders, (
        "alpha/ 的契約與模型層不得依賴外部世界：\n" + "\n".join(offenders)
        + f"\n（唯一例外是 {ALPHA_IO_SUBPACKAGE}）"
    )


def test_the_io_exception_stays_narrow() -> None:
    """例外必須**窄**——若 `alpha/providers/` 之外也開始 import 資料庫，這條會紅。

    ⚠ 這條與上一條是一對：上一條放行 providers，這一條確保放行的範圍沒有擴散。
    「清單會腐壞，判準不會」——例外清單尤其會。
    """
    io_files = {
        _rel(p) for p in _python_files("alpha")
        if any(m.split(".")[0] in ("neo4j", "engine_c", "yfinance", "loader")
               for m in _imported_roots(p))
    }
    outside = {f for f in io_files if not f.startswith(ALPHA_IO_SUBPACKAGE)}
    assert not outside, f"I/O 溢出到 providers 之外：{sorted(outside)}"


def test_alpha_imports_cleanly_without_optional_dependencies() -> None:
    """`import alpha` 不得把 neo4j／yfinance／anthropic 拉進 `sys.modules`。"""
    import subprocess
    import sys

    code = (
        "import alpha, sys;"
        "bad=[m for m in ('neo4j','yfinance','anthropic','decision_lab','engine_c')"
        " if m in sys.modules];"
        "print(','.join(bad))"
    )
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT,
                         capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "", f"import alpha 拉進了：{out.stdout.strip()}"


def test_cypher_stays_out_of_the_alpha_core() -> None:
    """Neo4j 是 implementation detail；Cypher 只准出現在 `alpha/providers/`。

    ⚠ 連 providers 裡也應該優先呼叫既有的 `query/`——那裡才是 Cypher 的家。
    `providers/` 允許少量 Cypher，是為了取 `query/` 沒有提供的 provenance
    （例如 claim → SourceDoc 的引用），不是為了重寫排序邏輯。
    """
    offenders = [
        _rel(p) for p in _python_files("alpha")
        if not _rel(p).startswith(ALPHA_IO_SUBPACKAGE)
        and _CYPHER.search(p.read_text(encoding="utf-8"))
    ]
    assert not offenders, f"alpha/ 的契約與模型層出現 Cypher：{offenders}"


# ---------------------------------------------------------------------------
# 2. Engine D 不得反向依賴新層
# ---------------------------------------------------------------------------

#: ✅ **2026-09-04 Phase 3：15 → 0，搬遷期欠債清空。**
#:
#: 原本這裡有 15 個 module aliasing shim（舊路徑轉發到新家），讓 B1／B3 的搬遷
#: 不必一次改完所有 import。現在 71 處消費端全部指向真正的家，shim 已刪除。
#:
#: ⚠ 集合是空的，而檢查**仍然在跑**——它擋的是第 1 個新增者。
#: 再加 shim 前先問：是搬遷中途的暫時狀態，還是「不想改 import」？
#: 後者會讓一個模組永遠有兩個名字。
TRANSITIONAL_SHIMS: frozenset[str] = frozenset()

#: ✅ **2026-09-04 B6：1 → 0，搬遷期方向違規清空。**
#:
#: 這份清單曾裝著 `decision_lab/brief.py → portfolio.policy`——`_beta_covered_aliases`
#: 服務 `_sheet_only_items`，而它在 `engine_b todo sync → public_view →
#: build_today_brief` 這條 pq2 收集鏈上。
#:
#: 解法不是把 policy 注入穿過四層，是**改歸屬**：「我的持股裡哪一檔沒有任何機制在
#: 看」是投組覆蓋問題，整段搬去 `portfolio/brief.py::build_sheet_only_items`；
#: Engine D 只提供 `cohort_company_ids`（哪些公司已經有人負責）。分開之後兩邊都更嚴格
#: ——Portfolio 不認識 Decision Store，Engine D 不認識 beta policy（L12 的形狀：
#: **不是放寬也不是收緊，是先分開再各自定規則**）。
#:
#: ⚠ 這份清單存在的理由，是它比先前那個 shim **更誠實**。清 shim 時
#: `decision_lab/sizing.py → portfolio.policy` 與這一條同時現形——它們一直都在，
#: 只是 `decision_lab/portfolio_risk.py`／`beta_policy.py` 這兩個 aliasing shim
#: 讓 import 掃描看到的是 `decision_lab.*`，於是層級測試綠著跑了整段搬遷期。
#: **一個「暫時轉發」的 shim，實際效果是把方向違規變成隱形的。**
#:
#: 集合是空的，而檢查**仍然在跑**——它擋的是第 1 個新增者。
PENDING_B6_COUPLINGS: frozenset[tuple[str, str]] = frozenset()

#: ⚠ 2026-09-23（Phase 0 Step 0b.4）：`engine_d_runtime/`（Engine D 的 composition root）隨研究側整包退役，
#: 這裡不再有它的兩個檔。`decision_lab/cli.py` 現在只是唯讀 status／history，仍列為 entry point。
COMPOSITION_ROOTS = frozenset({
    "decision_lab/cli.py",
    # ⚠ `alpha/cli.py` 是 entry point：它 import `identity`（ticker → CompanyId 走 registry）。
    # domain 模組（contracts／context／models）仍然完全不知道 Engine D 存在——
    # `test_alpha_core_has_no_external_or_engine_dependencies` 守著那一半。
    "alpha/cli.py",
})


def test_decision_lab_domain_does_not_import_new_layers() -> None:
    """Engine D 的 **domain 模組**是下游：它消費 `AlphaSignal`，不呼叫 Alpha Research。

    Phase 3 的 adapter（`decision_lab/adapters/alpha.py`）只吃已經算好的
    `AlphaSignal` payload，不 import `alpha/`。
    """
    offenders: list[str] = []
    for package in ("decision_lab",):
        for path in _python_files(package):
            rel = _rel(path)
            if rel in COMPOSITION_ROOTS:
                continue
            for module in _imported_roots(path):
                if module.split(".")[0] not in FORBIDDEN_FOR_ENGINE_D:
                    continue
                if (rel, module) in PENDING_B6_COUPLINGS:
                    continue
                offenders.append(f"{rel} → {module}")
    assert not offenders, (
        "Engine D 的 domain 模組不得 import alpha／portfolio：\n" + "\n".join(offenders)
    )


def test_decision_lab_does_not_import_concrete_current_state_authorities() -> None:
    """凍結後的 `decision_lab/`（store／coverage_queries／cli／bootstrap／models）仍不得碰 Engine C、
    fetchers、neo4j——它是歷史檔案館，不是 current-state 的讀取層。

    2026-09-23（Phase 0 Step 0b.4）由 `tests/test_engine_d_runtime.py` 搬來（該檔隨 engine_d_runtime 退役）。
    """
    forbidden = ("engine_c", "fetchers", "neo4j")
    findings: list[str] = []
    for path in _python_files("decision_lab"):
        for module in _imported_roots(path):
            if any(module == prefix or module.startswith(prefix + ".") for prefix in forbidden):
                findings.append(f"{_rel(path)} → {module}")
    assert findings == []


def test_no_pending_couplings_remain() -> None:
    """**B6 的驗收：搬遷期方向違規 1 → 0，寫成斷言。**

    與 `test_no_transitional_shims_remain` 同一個理由：靠上面那條「清單上的每一條
    都還存在」在空集合時會**貌似通過**，而「通過」與「沒東西可檢查」在報表上長得
    一樣（L13：成功與未執行不得同形）。這條讓 0 自己現形。

    日後若真的又需要一條，加進 `PENDING_B6_COUPLINGS` 會讓這條紅——那是刻意的
    摩擦：每一條方向違規都該是被討論過的決定，不是順手加的 import。
    """
    assert PENDING_B6_COUPLINGS == frozenset(), (
        f"Engine D 又出現對 alpha／portfolio／briefing 的相依："
        f"{sorted(PENDING_B6_COUPLINGS)}"
    )


def test_the_pending_couplings_are_all_still_real() -> None:
    """**欠債清單不得比欠債活得久。**

    清單上的每一條若已經修掉，它就必須從清單移除——否則下一個人會以為
    這裡還有債，或更糟：把新違規加進來時看到「反正清單上本來就有東西」。
    """
    stale = [
        f"{rel} → {module}"
        for rel, module in PENDING_B6_COUPLINGS
        if module not in _imported_roots(ROOT / rel)
    ]
    assert not stale, (
        "這些耦合已經不存在，請從 PENDING_B6_COUPLINGS 移除：\n" + "\n".join(stale))


def test_upstream_layers_do_not_import_engine_d() -> None:
    """**方向只准一邊。** `alpha`／`portfolio`／`risk`／`shared` 都在 Engine D 上游。

    它們若 import `decision_lab`，就形成環——而環的實際後果是
    「Engine C 為了讀一個字彙表而載入整個決策層」
    （2026-09-03 實測的三條環全是這個形狀）。
    """
    offenders: list[str] = []
    for package in ("alpha", "portfolio", "risk", "shared"):
        for path in _python_files(package):
            if _rel(path) in COMPOSITION_ROOTS:
                continue
            for module in _imported_roots(path):
                if module.split(".")[0] in ("decision_lab", "engine_d_runtime"):
                    offenders.append(f"{_rel(path)} → {module}")
    assert not offenders, "上游層不得 import Engine D：\n" + "\n".join(offenders)


def test_no_transitional_shims_remain() -> None:
    """搬遷期欠債為 0——**寫成斷言，不靠上面那條的空參數集。**

    `@parametrize` 收到空集合會變成 SKIPPED，而 SKIPPED 與「檢查通過」在報表上
    長得一樣（L13：成功與未執行不得同形）。這條讓「shim 已清空」自己現形。
    """
    assert TRANSITIONAL_SHIMS == frozenset(), (
        f"又出現搬遷期 shim：{sorted(TRANSITIONAL_SHIMS)}。"
        "shim 會讓方向違規變成隱形的——2026-09-04 清掉 15 個時現形了兩條"
        "（`sizing.py`／`brief.py` → `portfolio`），它們整段搬遷期都在，測試卻是綠的。"
        "改用 PENDING_B6_COUPLINGS 那種具名清單，它每次執行都會出現。"
    )


@pytest.mark.parametrize("rel", sorted(TRANSITIONAL_SHIMS))
def test_listed_shims_really_are_shims(rel: str) -> None:
    """**欠債清單不得被拿來藏真正的違規。**

    每個列在 `TRANSITIONAL_SHIMS` 的檔案必須真的只是轉發：
    極短、含 aliasing 標記、且沒有任何 `def`／`class`。
    """
    text = (ROOT / rel).read_text(encoding="utf-8")
    assert "_sys.modules[__name__] = _impl" in text, f"{rel} 不是 aliasing shim"
    assert "def " not in text and "class " not in text, f"{rel} 含業務邏輯，不是純轉發"
    assert len(text.splitlines()) < 25, f"{rel} 太長，可能不只是 shim"


def test_shim_list_has_no_stale_entries() -> None:
    """搬完卻沒從清單移除，下一個人會以為還欠著（「清單會腐壞，判準不會」）。"""
    stale = {rel for rel in TRANSITIONAL_SHIMS if not (ROOT / rel).exists()}
    assert not stale, f"shim 已刪除但清單未更新：{sorted(stale)}"


# ---------------------------------------------------------------------------
# 2b. decision_lab/ 隔離凍結（Phase 9D Step 9D.7，2026-12-12）
# ---------------------------------------------------------------------------

#: **誰可以 import `decision_lab`——允許清單寫在這裡**（讀者表：
#: `docs/reports/2026-12-12-phase9d-cleanup-readers.md` 第 2 節）。凍結的舊店只准被唯讀地讀；
#: 多一個讀者＝先改這張表（刻意的摩擦），少一個讀者＝下面第二條叫你把它從表上拿掉。
DECISION_LAB_READERS: frozenset[str] = frozenset({
    "audit/sources.py",                    # 跨層 invariant 唯讀開舊店
    "briefing/alpha_view/sources.py",      # research 面板的 catalyst／disproof／expiry
    "engine_b/disproof.py",                # 心跳「凍結歷史 N（不盯）」只印數
    "engine_b/routine_config.py",          # tracked ticker 來源之一讀 cohort
    "scripts/capture_alpha_fixtures.py",   # 擷取歷史夾具
    "scripts/capture_golden_fixtures.py",  # golden fixture
    "scripts/catalyst_watch.py",           # daily 固定入口讀歷史 catalyst
    "thesis/generate_lane_memo.py",        # lane memo 讀舊 variant perception
    "webapp/materialize.py",               # positions kind 的 capital_expression_counters
    "tests/test_alpha_view_brief.py",
    "tests/test_decision_store.py",
    "tests/test_decision_store_readonly.py",
    "tests/test_private_export.py",
})

#: 舊店自己不得往回 import 的層——**沒有 composition root 例外**，`cli.py` 也一樣。
DECISION_LAB_MUST_NOT_IMPORT = ("alpha", "briefing", "webapp")

_DECISION_LAB_SCAN_SKIP = frozenset({".venv", "library", "node_modules", "decision_lab"})


def _decision_lab_importers() -> dict[str, set[str]]:
    """repo 裡（不含 `decision_lab/` 自己、`.venv`、私有區、點開頭的資料夾）每個 import 舊店的檔 → 它 import 的模組。
    含函式內的延遲 import，以及 `importlib.import_module`／`__import__` 帶舊店套件名字串的動態寫法。"""
    found: dict[str, set[str]] = {}
    for top in ROOT.iterdir():
        if top.name in _DECISION_LAB_SCAN_SKIP or top.name.startswith("."):
            continue
        files = [top] if top.is_file() and top.suffix == ".py" else (
            [p for p in top.rglob("*.py") if "__pycache__" not in p.parts] if top.is_dir() else [])
        for path in files:
            modules = {m for m in _imported_roots(path) if m.split(".")[0] == "decision_lab"}
            if re.search(r"(import_module|__import__)\(\s*['\"]decision_lab", path.read_text(encoding="utf-8")):
                modules.add("<dynamic>")
            if modules:
                found[_rel(path)] = modules
    return found


def test_only_the_listed_readers_import_decision_lab() -> None:
    """**舊店的讀者是一張封閉的表。** 不在 `DECISION_LAB_READERS` 的檔 import `decision_lab` 就紅。

    空跑檢查：在 `crons/heartbeat.py` 加 `import decision_lab.store` → 這條會紅。
    """
    offenders = {rel: sorted(mods) for rel, mods in _decision_lab_importers().items() if rel not in DECISION_LAB_READERS}
    assert not offenders, (
        "這些檔 import 了凍結的舊店、卻不在允許清單上（要讀先改清單並寫一句為什麼）：\n"
        + "\n".join(f"{rel} → {', '.join(mods)}" for rel, mods in sorted(offenders.items()))
    )


def test_the_decision_lab_reader_list_has_no_stale_entries() -> None:
    """**允許清單不得比讀者活得久**——讀者不再 import 了還留在表上，下一個人會以為那裡還在讀。"""
    stale = sorted(DECISION_LAB_READERS - set(_decision_lab_importers()))
    assert not stale, f"這些檔已經不 import decision_lab，請從 DECISION_LAB_READERS 移除：{stale}"


def test_decision_lab_does_not_import_the_layers_that_read_it() -> None:
    """舊店是最下游的檔案館：它自己不得 import `alpha`、`briefing`、`webapp`（含 `cli.py`，沒有例外）。

    空跑檢查：在 `decision_lab/cli.py` 加 `import webapp` → 這條會紅（上面那條方向測試豁免 cli.py、也不管 webapp）。
    """
    offenders = [
        f"{_rel(path)} → {module}"
        for path in _python_files("decision_lab")
        for module in _imported_roots(path)
        if module.split(".")[0] in DECISION_LAB_MUST_NOT_IMPORT
    ]
    assert not offenders, "凍結的舊店不得往回 import 讀它的層：\n" + "\n".join(offenders)


# ---------------------------------------------------------------------------
# 3. audit/ 是 composition root：它看得到所有層，所有層看不到它
# ---------------------------------------------------------------------------

def test_nothing_imports_audit() -> None:
    """**`audit/` 站在所有層之上，不被任何層 import。**

    ⚠ 它原本是 `alpha/audit/`（Phase 1 建骨架時的便宜行事）。真的要實作就會發現：
    這些 check 必須同時讀 registry、Neo4j、Engine C、leads state 與 Decision Store——
    而 `FORBIDDEN_IN_ALPHA` 明文禁止 `alpha/` 依賴那些。
    **一個讀遍所有層的東西不可能住在 core 裡**，那正是本次重構要建立的依賴方向。

    空跑檢查：在 `alpha/contracts.py` 加 `import audit` → 這條會紅。
    """
    offenders = [
        f"{_rel(p)} → audit"
        for package in CORE_PACKAGES
        for p in _python_files(package)
        if "audit" in _imported_roots(p)
    ]
    assert not offenders, (
        "有層 import 了 audit，依賴方向反了：\n" + "\n".join(offenders))


def test_audit_may_read_every_layer() -> None:
    """反向確認：audit **應該**看得到各層——否則它檢查不了跨層 invariant。

    這條與上一條是一對。少了它，把 audit 寫成什麼都不讀也會「通過」。
    """
    roots = _imported_roots(ROOT / "audit" / "sources.py")
    assert {"identity.registry", "neo4j", "decision_lab.bootstrap"} <= roots, (
        f"audit/sources.py 沒有讀到各層：{sorted(roots)}")
