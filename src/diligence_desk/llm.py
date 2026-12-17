"""Claude through the local `claude -p` CLI, as a PydanticAI model.

The agent's output type becomes PydanticAI's output tool; its JSON schema goes to `claude -p --json-schema`,
so the CLI enforces the shape and PydanticAI validates it again. Tools, MCP servers, settings and session
storage are switched off: without that, one call carried ~121k tokens of Claude Code's own context
(measured in contract-review-pipeline, 2026-12-16). The run is billed to the subscription.

Only structured output is supported. An agent that registers function tools fails loudly here rather
than having its tools silently ignored.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import time
from collections.abc import Callable, Sequence
from typing import Any

from pydantic_ai.messages import (
    InstructionPart,
    ModelMessage,
    ModelRequest,
    ModelResponse,
    RetryFeedbackPart,
    RetryPromptPart,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_ai.models import Model, ModelRequestParameters
from pydantic_ai.settings import ModelSettings
from pydantic_ai.usage import RequestUsage

Runner = Callable[..., subprocess.CompletedProcess[str]]

ISOLATION = ("--tools", "", "--strict-mcp-config", "--setting-sources", "local", "--no-session-persistence")


class ClaudeCliError(RuntimeError):
    pass


def render_messages(messages: Sequence[ModelMessage]) -> str:
    """Flatten the run so far into one prompt: the user's request, then any earlier answer and the
    validation error PydanticAI sent back, so a retry sees what it got wrong."""
    out: list[str] = []
    for msg in messages:
        if isinstance(msg, ModelRequest):
            for part in msg.parts:
                if isinstance(part, UserPromptPart):
                    out.append(part.content if isinstance(part.content, str) else json.dumps(part.content))
                elif isinstance(part, RetryPromptPart | RetryFeedbackPart):
                    out.append(f"<validation_error>\n{part.model_response()}\n</validation_error>")
                elif isinstance(part, ToolReturnPart) and part.retry is not None:
                    # 2.x reports a rejected structured output here, not as a RetryPromptPart.
                    out.append(f"<validation_error>\n{part.model_response_str()}\n</validation_error>")
        else:
            for rp in msg.parts:
                if isinstance(rp, ToolCallPart):
                    out.append(f"<your_previous_answer>\n{rp.args_as_json_str()}\n</your_previous_answer>")
                elif isinstance(rp, TextPart):
                    out.append(f"<your_previous_answer>\n{rp.content}\n</your_previous_answer>")
    return "\n\n".join(out)


class ClaudeCliModel(Model):
    def __init__(
        self,
        model: str = "claude-sonnet-5-5",
        timeout_s: int = 600,
        runner: Runner = subprocess.run,
        check_cli: bool = True,
    ) -> None:
        super().__init__()
        if check_cli and not shutil.which("claude"):
            raise ClaudeCliError("claude CLI not on PATH")
        self._model = model
        self._timeout_s = timeout_s
        self._run = runner

    @property
    def model_name(self) -> str:
        return self._model

    @property
    def system(self) -> str:
        return "anthropic"

    async def request(
        self,
        messages: list[ModelMessage],
        model_settings: ModelSettings | None,
        model_request_parameters: ModelRequestParameters,
    ) -> ModelResponse:
        _, params = self.prepare_request(model_settings, model_request_parameters)
        if params.function_tools:
            raise ClaudeCliError("ClaudeCliModel runs with tools off; this agent registers function tools")
        if len(params.output_tools) != 1:
            raise ClaudeCliError(f"expected one structured output type, got {len(params.output_tools)}")
        tool = params.output_tools[0]
        system = InstructionPart.join(params.instruction_parts or []) or ""
        out = self._call(system, render_messages(messages), tool.parameters_json_schema)
        return ModelResponse(
            parts=[ToolCallPart(tool_name=tool.name, args=out["structured_output"])],
            usage=_usage(out),
            model_name=self._model,
            provider_name="claude-cli",
        )

    def _call(self, system: str, prompt: str, schema: dict[str, Any]) -> dict[str, Any]:
        cmd = [
            "claude",
            "-p",
            "--model",
            self._model,
            "--output-format",
            "json",
            *ISOLATION,
            "--system-prompt",
            system,
            "--json-schema",
            json.dumps(schema),
        ]
        t0 = time.perf_counter()
        # Prompt on stdin: a contract exceeds Windows' command-line limit. Empty temp cwd: no CLAUDE.md loads.
        with tempfile.TemporaryDirectory() as cwd:
            r = self._run(
                cmd,
                input=prompt,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=self._timeout_s,
                cwd=cwd,
                check=False,
            )
        if r.returncode != 0:
            raise ClaudeCliError(f"claude CLI failed ({r.returncode}): {(r.stderr or r.stdout)[:400]}")
        try:
            out: dict[str, Any] = json.loads(r.stdout)
        except json.JSONDecodeError as e:
            raise ClaudeCliError(f"claude CLI printed non-JSON: {r.stdout[:200]!r}") from e
        if out.get("is_error") or out.get("structured_output") is None:
            raise ClaudeCliError(f"claude CLI returned no structured output: {str(out.get('result'))[:400]}")
        out["_latency_s"] = round(time.perf_counter() - t0, 2)
        return out


def _usage(out: dict[str, Any]) -> RequestUsage:
    """Token counts as the CLI measured them, summed over every model the CLI used for the call."""
    per_model = (out.get("modelUsage") or {}).values()
    return RequestUsage(
        input_tokens=sum(m.get("inputTokens", 0) for m in per_model),
        output_tokens=sum(m.get("outputTokens", 0) for m in per_model),
        cache_read_tokens=sum(m.get("cacheReadInputTokens", 0) for m in per_model),
        cache_write_tokens=sum(m.get("cacheCreationInputTokens", 0) for m in per_model),
    )
