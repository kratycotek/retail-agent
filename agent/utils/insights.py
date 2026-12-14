"""What the SDK reports about an answer beyond its steps: model, tokens per model, cost, time, plan limits.

The SDK counts tokens and cost over the whole session, so each answer's usage is the session's usage
now minus what it was at the previous answer. https://code.claude.com/docs/en/agent-sdk/python
"""

from typing import ClassVar

from app.contract import Answer, ModelUsage, RateLimit, Usage
from claude_agent_sdk import (
    AssistantMessage,
    Message,
    RateLimitEvent,
    ResultMessage,
    SystemMessage,
)
from claude_agent_sdk.types import ModelUsage as SdkModelUsage
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter


class InitData(BaseModel):
    model: str | None = None


class Window(BaseModel):
    utilization: float | None = None
    resets_at: int | None = Field(default=None, alias="resetsAt")
    status: str | None = None


class RawLimits(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(populate_by_name=True)

    windows: dict[str, Window] = Field(default_factory=dict, alias="unifiedWindows")


class Denial(BaseModel):
    tool_name: str = "unknown"


DENIALS: TypeAdapter[list[Denial]] = TypeAdapter(list[Denial])


def record_insights(turn: Answer, message: Message) -> None:
    """Copy what this message says about the answer onto it."""
    if isinstance(message, SystemMessage) and message.subtype == "init":
        turn.model = InitData.model_validate(message.data).model
    elif isinstance(message, RateLimitEvent):
        turn.limits = _limits(message)
    elif isinstance(message, AssistantMessage) and message.error:
        turn.warnings.append(f"The model returned an error: {message.error}")
    elif isinstance(message, ResultMessage):
        turn.warnings += _result_warnings(message, turn.stopped)


def usage(result: ResultMessage, before: Usage | None) -> Usage:
    """This answer's tokens per model (the analyst and the report writer), with totals, cost and time."""
    earlier = {model.model: model for model in before.models} if before else {}
    models = [
        _since(model, earlier.get(model.model)) for model in _session_models(result)
    ]
    shown = [model for model in models if model.cost_usd or model.output_tokens]
    return Usage(
        input_tokens=sum(model.input_tokens for model in models),
        output_tokens=sum(model.output_tokens for model in models),
        cost_usd=sum(model.cost_usd for model in models),
        cache_read_tokens=sum(model.cache_read_tokens for model in models),
        cache_write_tokens=sum(model.cache_write_tokens for model in models),
        duration_ms=result.duration_ms,
        api_duration_ms=result.duration_api_ms,
        turns=result.num_turns,
        models=shown,
    )


def session_usage(result: ResultMessage) -> Usage:
    """The session's usage so far per model, for the next answer to subtract."""
    return Usage(models=_session_models(result))


def _session_models(result: ResultMessage) -> list[ModelUsage]:
    return [
        _model_usage(name, used) for name, used in (result.model_usage or {}).items()
    ]


def _model_usage(name: str, used: SdkModelUsage) -> ModelUsage:
    return ModelUsage(
        model=name,
        input_tokens=used["inputTokens"],
        cache_read_tokens=used["cacheReadInputTokens"],
        cache_write_tokens=used["cacheCreationInputTokens"],
        output_tokens=used["outputTokens"],
        cost_usd=used["costUSD"],
    )


def _since(now: ModelUsage, before: ModelUsage | None) -> ModelUsage:
    if before is None:
        return now
    return ModelUsage(
        model=now.model,
        input_tokens=max(now.input_tokens - before.input_tokens, 0),
        cache_read_tokens=max(now.cache_read_tokens - before.cache_read_tokens, 0),
        cache_write_tokens=max(now.cache_write_tokens - before.cache_write_tokens, 0),
        output_tokens=max(now.output_tokens - before.output_tokens, 0),
        cost_usd=max(now.cost_usd - before.cost_usd, 0.0),
    )


def _limits(event: RateLimitEvent) -> list[RateLimit]:
    """Each plan usage window, such as five hours and seven days, with how much of it is used."""
    info = event.rate_limit_info
    windows = RawLimits.model_validate(info.raw).windows
    if not windows and info.rate_limit_type:
        windows = {
            info.rate_limit_type: Window(
                utilization=info.utilization,
                resetsAt=info.resets_at,
                status=info.status,
            )
        }
    return [
        RateLimit(
            window=name,
            used_pct=None
            if window.utilization is None
            else round(window.utilization * 100, 1),
            resets_at=window.resets_at,
            status=window.status or info.status,
        )
        for name, window in windows.items()
    ]


def _result_warnings(result: ResultMessage, stopped: bool) -> list[str]:
    """Anything that kept the answer from finishing cleanly; a run the user stopped ends in an error on purpose."""
    denials = DENIALS.validate_python(result.permission_denials or [])
    warnings = [f"A tool was denied: {denial.tool_name}" for denial in denials]
    if stopped:
        return warnings
    if result.is_error:
        warnings.append(f"The run ended with an error ({result.subtype}).")
    return warnings + list(result.errors or [])
