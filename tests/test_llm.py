"""The `claude -p` model wrapper, with the CLI replaced by a fake runner. What matters: the agent's schema
reaches `--json-schema`, the contract goes on stdin, Claude Code's own context is switched off, and every
way the CLI can fail raises instead of returning an empty answer."""

from __future__ import annotations

import json
import subprocess
from typing import Any

import pytest
from pydantic import BaseModel
from pydantic_ai import Agent

from diligence_desk.llm import ISOLATION, ClaudeCliError, ClaudeCliModel


class Out(BaseModel):
    answer: int


def fake(stdout: str = "", returncode: int = 0, stderr: str = "", seen: dict[str, Any] | None = None) -> Any:
    def run(cmd: list[str], **kw: Any) -> subprocess.CompletedProcess[str]:
        if seen is not None:
            seen.update(cmd=cmd, **kw)
        return subprocess.CompletedProcess(cmd, returncode, stdout, stderr)

    return run


def ok(payload: dict[str, Any]) -> str:
    usage = {"claude-sonnet-5-5": {"inputTokens": 120, "outputTokens": 30, "cacheReadInputTokens": 7}}
    return json.dumps({"structured_output": payload, "modelUsage": usage})


def agent(runner: Any) -> Agent[None, Out]:
    return Agent(ClaudeCliModel(runner=runner, check_cli=False), output_type=Out, instructions="Be exact.")


def test_schema_instructions_and_prompt_reach_the_cli() -> None:
    seen: dict[str, Any] = {}
    result = agent(fake(ok({"answer": 42}), seen=seen)).run_sync("What is six times seven?")

    assert result.output == Out(answer=42)
    assert result.usage.input_tokens == 120 and result.usage.output_tokens == 30
    cmd = seen["cmd"]
    assert cmd[cmd.index("--system-prompt") + 1] == "Be exact."
    assert json.loads(cmd[cmd.index("--json-schema") + 1])["required"] == ["answer"]
    assert seen["input"] == "What is six times seven?"  # stdin, not argv
    assert all(flag in cmd for flag in ISOLATION if flag)


def test_a_schema_failure_is_retried_with_the_error_shown() -> None:
    prompts: list[str] = []
    answers = iter([{"answer": "not a number"}, {"answer": 3}])

    def run(cmd: list[str], **kw: Any) -> subprocess.CompletedProcess[str]:
        prompts.append(kw["input"])
        return subprocess.CompletedProcess(cmd, 0, ok(next(answers)), "")

    assert agent(run).run_sync("count").output.answer == 3
    assert "<your_previous_answer>" in prompts[1] and "<validation_error>" in prompts[1]


@pytest.mark.parametrize(
    ("runner", "message"),
    [
        (fake(returncode=1, stderr="rate limited"), "rate limited"),
        (fake("not json"), "non-JSON"),
        (fake(json.dumps({"is_error": True, "result": "overloaded"})), "overloaded"),
        (fake(json.dumps({"result": "plain text"})), "no structured output"),
    ],
)
def test_cli_failures_raise(runner: Any, message: str) -> None:
    with pytest.raises(ClaudeCliError, match=message):
        agent(runner).run_sync("x")


def test_function_tools_are_refused_not_ignored() -> None:
    a = agent(fake(ok({"answer": 1})))

    @a.tool_plain
    def lookup() -> str:  # pragma: no cover  (never called)
        return "x"

    with pytest.raises(ClaudeCliError, match="function tools"):
        a.run_sync("x")


def test_missing_cli_fails_at_construction(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("diligence_desk.llm.shutil.which", lambda _: None)
    with pytest.raises(ClaudeCliError, match="not on PATH"):
        ClaudeCliModel()
