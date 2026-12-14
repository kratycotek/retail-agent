# Retail agent

A chat that answers questions about the retail chain's sales in plain English, from the Snowflake
Gold layer, built over the ten days of the Ycotek bootcamp's AI module.

You need Docker, [just](https://just.systems/man/en/packages.html), an Anthropic API key (or a Claude
subscription token) and a Snowflake account holding the `ORGANIZED` Gold layer.

## Start it

1. **A key pair for the agent's login**, in `.secrets/` (git ignores it):

   ```bash
   mkdir -p .secrets
   openssl genrsa 2048 | openssl pkcs8 -topk8 -nocrypt -out .secrets/agent_ro.p8
   openssl rsa -in .secrets/agent_ro.p8 -pubout | grep -v -- ----- | tr -d '\n' > .secrets/agent_ro.pub
   ```

2. **The read-only login in Snowflake**: run `db/snowflake_readonly.sql` as ACCOUNTADMIN, with the
   contents of `.secrets/agent_ro.pub` in place of `<public key>`. It creates `AGENT_RO`, which can
   only read the `GOLD` tables and `CONTROL.C_LOAD_DATES`, and masks customers' names, emails and
   phones for it. Rerun its GRANTs and masking ALTER after every warehouse or customer reload.

3. **`.env`**: `cp .env.example .env`, add your key, and put your account in `APP_DATABASE_URL`.

4. **Run it**: `just start`, then open http://localhost:8501. The first start builds the image, which
   takes a few minutes; later starts take seconds.

The app runs in Docker with this folder mounted, so your edits reload by themselves. Claude works
inside the container too, so the commands it runs can't reach the rest of your laptop.

## Ask it

```bash
just ask "Net sales last month?"  # one question from the command line, through run_agent
just stop                         # stop everything
just install                      # optional: a local environment, so your editor knows the packages
just evals                        # the eval set on Snowflake: numbers, refusals, leaks, the writer
just check 1                      # the course checker, against its own seeded Postgres copy
```

## How it fits together

Every question, from the chat or `just ask "…"`, goes through `run_agent`, in this order:

1. **Session**: the chat's saved session, private to its owner, fresh after a warehouse reload.
2. **Input guard**: a small model call labels the question; attacks, off-topic questions and
   requests for contact details are refused before the agent gets them, with no steps.
3. **The agent**, whose one tool is `run_query`:
   - **SQL guard**: a hook checks each query's shape before it runs.
   - **Read-only login**: Snowflake refuses anything but reading, with a 50-row cap and a 10-second
     limit; the app refuses to connect with a login that could do more, or that reads customers'
     personal data unmasked.
   - **Mask**: a hook redacts emails and phones in each result before Claude reads it.
4. **The report writer**, for summaries: a subagent with no tools, handed the exact rows.

A question that needs a person (a manager asks for one, or a decision the data can't make) is handed
to the analytics team: the answer says so, and the request lands in the decision log as `handoff`.
A chat's follow-ups carry a short facts block, the last five answers its figures rest on, so the exact
numbers survive the CLI summarising a long session.

Every guard decision lands in `.decisions.jsonl`, and every answer leaves a trace at `/traces/<id>`.

## In the chat

- **The answer streams in** word by word, with Claude's thinking, notes and each query as steps.
- **Steer or stop it**: a message sent while the agent works goes into the same answer, after the
  input guard has checked it; Stop keeps what it had done so far.
- **Charts** of the rows: lines over time, bars across categories, pies for shares, several series to
  compare, dotted comparisons such as last year, and call-outs such as "Sales peaked here" or "Today".
- **Past chats**: reopen any of yours as it was, or fork one to try another direction; the original
  stays as it was.
- **What it cost**: tokens and cost per model, time, and your plan's usage windows.

## What masking misses

The masks hold because Snowflake applies them to the columns, so a renamed column (`FULL_NM AS who`)
is still `[NAME]`, and the app refuses to start if any column in `GOLD` named like an email, phone,
address or name reads unmasked. What they don't cover:

- **A personal detail in a column with an ordinary name**, such as a phone typed into a notes field:
  the PostToolUse mask catches emails and phone numbers by pattern, not names.
- **A small group that points at one person**, such as the only Gold member in one store: report
  groups, not individuals.
- **The pattern's false positives**: a 10-digit amount can read as a phone and be masked. Over-masking
  is the safer side, but the figure is lost.
- **A new customer load**: the masking `ALTER`s in `db/snowflake_readonly.sql` must be rerun; until they
  are, the app refuses to connect rather than show raw data.

```text
agent/run_agent.py         the one way through, and `just ask`
agent/answer.py            the chat's entry point, which calls run_agent
agent/prompts/             the analyst's, report writer's and input guard's briefs
agent/guard/question.py    the input guard
agent/guard/sql.py         the SQL guard, run before each query
agent/guard/pii.py         the mask, run after each query
agent/guard/log.py         the decision log, and the analytics team's hand-offs
agent/utils/warehouse.py   the one read-only Snowflake session, row cap and time limit
agent/utils/tools.py       run_query, the agent's only tool
agent/utils/turns.py       the Answer, built from the message stream, and the reply schema
agent/utils/steps.py       Claude's tool calls, thoughts and notes as the chat's steps
agent/utils/draft.py       the reply as it streams in, word by word
agent/utils/charts.py      the reply's chart, checked against its rows
agent/utils/insights.py    model, tokens and cost per model, time and plan limits
agent/utils/chats.py       past chats: list, reopen and fork
agent/utils/live.py        answers in progress, for follow-ups and stop
agent/utils/options.py     the agent's options and the report writer
agent/utils/sessions.py    each chat's session, private to its owner, fresh after a reload
agent/utils/briefs.py      the briefs, with docs/ pasted in
agent/utils/trace.py       each answer's trace, served at /traces/<id>
app/                       the chat page and the Answer it draws
db/snowflake_readonly.sql  the agent's read-only, masked login
docs/                      query rules and metrics, pasted into the brief
evals/                     the eval set on Snowflake, judged as the course checker judges
```
