"""The agent's options: https://code.claude.com/docs/en/agent-sdk/python#claudeagentoptions"""

from claude_agent_sdk import AgentDefinition, ClaudeAgentOptions

from agent.context import Context
from agent.guard import RunQueryHooks
from agent.utils.tools import RUN_QUERY, SERVER, warehouse_server
from agent.utils.turns import reply_schema

REPORT_WRITER = "report-writer"
WAIT_FOR_SUBAGENTS = {"CLAUDE_CODE_DISABLE_BACKGROUND_TASKS": "1"}
ECHO_USER_MESSAGES: dict[str, str | None] = {"replay-user-messages": None}


def agent_options(context: Context, resume: str | None) -> ClaudeAgentOptions:
    briefs = context.briefs
    return ClaudeAgentOptions(
        system_prompt=briefs.analyst,
        tools=["Agent"],
        mcp_servers={SERVER: warehouse_server(context.warehouse)},
        hooks=RunQueryHooks(context.decisions).matchers(),
        allowed_tools=["Agent", RUN_QUERY],
        agents={REPORT_WRITER: report_writer(briefs.report_writer)},
        output_format={
            "type": "json_schema",
            "schema": reply_schema(list(briefs.metrics)),
        },
        permission_mode="dontAsk",
        setting_sources=[],
        resume=resume,
        thinking={"type": "adaptive", "display": "summarized"},
        include_partial_messages=True,
        extra_args=ECHO_USER_MESSAGES,
        max_turns=context.settings.max_turns,
        max_budget_usd=context.settings.max_budget_usd,
        env=WAIT_FOR_SUBAGENTS,
        # Otherwise "@/path" in a question makes the CLI read that file into the context.
        verbatim_prompts=True,
    )


def report_writer(brief: str) -> AgentDefinition:
    return AgentDefinition(
        description="Writes a short sales report for a manager. Give it the question, the period and the exact rows.",
        prompt=brief,
        tools=[],
    )
