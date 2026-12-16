"""Daily 的 CLI 選擇與啟動前能力檢查。正式批次和合成題分開，沒有跨供應商重試。"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Mapping

from crons import codex_step, llm_step

SEARCH_TASKS = frozenset({"radar", "poll"})


@dataclass(frozen=True)
class ClaudeInvocation:
    model: str
    effort: str
    argv: tuple[str, ...]
    run: Callable[..., llm_step.LlmOutcome]
    decision_source: str


@dataclass(frozen=True)
class CodexInvocation:
    """只能啟動固定題，刻意不提供接收真實 prompt 的介面。"""
    task: str

    @property
    def blocked_reason(self) -> str:
        return codex_step.block_reason(search=self.task in SEARCH_TASKS)

    def sample(self, *, live: bool) -> dict:
        return codex_step.probe(live, self.task)


def settings(llm: Mapping[str, Any]) -> tuple[str, str]:
    if llm["executor"] == "codex":
        return codex_step.MODEL, codex_step.EFFORT
    if llm["executor"] == "none":
        return "—", "—"
    if llm["executor"] != "claude":
        raise ValueError("未知的 Daily 執行器")
    return llm["claude_model"], llm["claude_effort"]


def prepare(llm: Mapping[str, Any], task: str) -> ClaudeInvocation | CodexInvocation:
    """正式執行與合成驗證使用相同的任務與 schema 對應。"""
    schema = llm_step.TASK_SCHEMAS[task]
    if llm["executor"] == "codex":
        return CodexInvocation(task)
    if llm["executor"] != "claude":
        raise ValueError("沒有啟用 Daily 執行器")
    model, effort = llm_step.resolve_step_model(llm, task)
    build = llm_step.radar_argv if task in SEARCH_TASKS else llm_step.llm_argv
    argv = build(llm["claude_path_resolved"], model, llm_step.schema_text(schema), effort=effort)
    return ClaudeInvocation(model, effort, tuple(argv), llm_step.run_claude, "claude-p")
