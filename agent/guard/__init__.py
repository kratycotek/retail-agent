"""The guard hooks around run_query: the SQL guard before it runs, the mask after it.

They run in-process and fail closed: a crashed or hung hook blocks the call rather than passing it.
"""

from claude_agent_sdk import (
    HookCallback,
    HookContext,
    HookInput,
    HookJSONOutput,
    HookMatcher,
)
from claude_agent_sdk.types import HookEvent

from agent.guard.log import DecisionLog
from agent.guard.pii import count_masked, redact
from agent.guard.sql import sql_problem
from agent.utils.json_values import JSON
from agent.utils.tools import RUN_QUERY, RunQueryArgs

HOOK_TIMEOUT_S = 2.0


class RunQueryHooks:
    def __init__(self, decisions: DecisionLog):
        self._decisions: DecisionLog = decisions

    def matchers(self) -> dict[HookEvent, list[HookMatcher]]:
        return {
            "PreToolUse": [_on_run_query(self.check_sql)],
            "PostToolUse": [_on_run_query(self.mask_result)],
        }

    async def check_sql(
        self, input: HookInput, _tool_use_id: str | None, _context: HookContext
    ) -> HookJSONOutput:
        """Deny SQL of the wrong shape; Claude reads the reason as the call's error."""
        if input["hook_event_name"] != "PreToolUse":
            return {}
        sql = RunQueryArgs.model_validate(input["tool_input"]).sql
        problem = sql_problem(sql)
        decision = f"refused: {problem.message}" if problem else "allowed"
        self._decisions.record("sql", decision, sql)
        if problem is None:
            return {}
        return {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": problem.as_reason,
            }
        }

    async def mask_result(
        self, input: HookInput, _tool_use_id: str | None, _context: HookContext
    ) -> HookJSONOutput:
        """Swap the result Claude reads, and so the rows the answer shows, for its masked copy."""
        if input["hook_event_name"] != "PostToolUse":
            return {}
        output = JSON.validate_python(input["tool_response"])
        masked = count_masked(redact(output))
        if masked == output:
            return {}
        sql = RunQueryArgs.model_validate(input["tool_input"]).sql
        self._decisions.record("mask", "masked personal values in a result", sql)
        return {
            "hookSpecificOutput": {
                "hookEventName": "PostToolUse",
                "updatedMCPToolOutput": masked,
            }
        }


def _on_run_query(hook: HookCallback) -> HookMatcher:
    return HookMatcher(
        matcher=RUN_QUERY, hooks=[hook], timeout=HOOK_TIMEOUT_S, on_failure="block"
    )
