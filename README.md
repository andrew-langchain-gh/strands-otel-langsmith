# strands-otel-langsmith

A minimal demo of an [AWS Strands](https://strandsagents.com) agent emitting
[OpenTelemetry](https://opentelemetry.io) traces to
[LangSmith](https://smith.langchain.com).

The wiring is configuration-only: Strands ships a built-in OTLP/HTTP exporter,
LangSmith accepts standard OTLP/HTTP, and the demo points one at the other via
the standard `OTEL_EXPORTER_OTLP_*` environment variables.

<p align="center">
  <img src="otel-trace.png" alt="LangSmith trace tree showing the Strands agent: invoke_agent &rarr; execute_event_loop_cycle with chat (LLM) plus web_search and current_time tool spans, then a second event-loop cycle with the final chat call." width="520">
</p>
<p align="center"><sub>The trace this demo produces, viewed in LangSmith.</sub></p>

## What it does

`main.py` runs an Anthropic Claude agent with two tools:

- `web_search` — live web search via Tavily
- `current_time` — current time in any IANA timezone

The agent is asked a question that forces it to call both tools, so the
resulting LangSmith trace shows nested spans for the agent loop, each LLM call,
and each tool invocation, annotated with GenAI semantic-convention attributes
(`gen_ai.system`, `gen_ai.request.model`, token counts, etc.).

## Setup

Requires Python 3.13+ and [`uv`](https://docs.astral.sh/uv/).

```bash
cp .env.example .env
# fill in LANGSMITH_API_KEY, ANTHROPIC_API_KEY, TAVILY_API_KEY
uv sync
```

## Run

```bash
uv run main.py
```

The agent prints its final answer to stdout, then a confirmation that the
trace has been flushed to LangSmith.

## View the trace

Open [smith.langchain.com](https://smith.langchain.com), select the
`strands-otel-langsmith` project, and the run will appear within a few seconds.

## Environment variables

The demo reads everything from `.env` (loaded via `python-dotenv` with
`override=True`, so the file beats any stale shell values). Only secrets and
LangSmith routing live in `.env`; OTEL plumbing is set in `main.py` so the
trace policy is in code, not config.

### Required (put these in `.env`)

| Variable | Purpose |
| --- | --- |
| `LANGSMITH_API_KEY` | Auth for the LangSmith OTLP endpoint. Sent as the `x-api-key` OTLP header. |
| `ANTHROPIC_API_KEY` | Auth for the Claude model. |
| `TAVILY_API_KEY`    | Auth for the `web_search` tool. |

### Optional LangSmith routing (put these in `.env` if you need them)

| Variable | Default | Purpose |
| --- | --- | --- |
| `LANGSMITH_PROJECT`      | `strands-otel-langsmith` | Project the trace lands in. Sent as the `Langsmith-Project` OTLP header. |
| `LANGSMITH_WORKSPACE_ID` | unset | Workspace UUID. **Required when your LangSmith API key is org-scoped** — without it LangSmith returns `403 org_scoped_key_requires_workspace`. Sent as the `X-Tenant-Id` OTLP header. |

### Set in `main.py` (you usually don't touch these)

OTLP transport — these point Strands' built-in OTEL exporter at LangSmith.
Set unconditionally because they are not user-tunable for this demo.

| Variable | Value |
| --- | --- |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | `https://api.smith.langchain.com/otel` — the OTLP/HTTP exporter automatically appends `/v1/traces`. |
| `OTEL_EXPORTER_OTLP_HEADERS`  | `x-api-key=…,Langsmith-Project=…,X-Tenant-Id=…` — composed from the variables above. |
| `OTEL_SERVICE_NAME`           | `strands-otel-langsmith` (set via `setdefault`, so a shell value wins). |

OTEL-only policy — declares "this project emits traces only via OpenTelemetry."
**No-op for Strands** (its tracer always emits OTEL); they only matter if you
later add code that uses the langsmith Python SDK directly (`@traceable`,
`RunTree`, LangChain, LangGraph). Set via `setdefault`, so an explicit value in
`.env` or shell wins.

| Variable | Default | Purpose |
| --- | --- | --- |
| `LANGSMITH_OTEL_ENABLED` | `true` | Tells the langsmith SDK to emit traces via OpenTelemetry instead of its native ingest API. |
| `LANGSMITH_OTEL_ONLY`    | `true` | Tells the langsmith SDK to emit *only* via OpenTelemetry — disables its native ingest path so traces aren't dual-written. |

To opt out for one run: `LANGSMITH_OTEL_ONLY=false uv run main.py`.

## How the wiring works

```python
os.environ["OTEL_EXPORTER_OTLP_ENDPOINT"] = "https://api.smith.langchain.com/otel"
os.environ["OTEL_EXPORTER_OTLP_HEADERS"] = (
    f"x-api-key={LANGSMITH_API_KEY},"
    f"Langsmith-Project={LANGSMITH_PROJECT},"
    f"X-Tenant-Id={LANGSMITH_WORKSPACE_ID}"  # only needed for org-scoped keys
)

from strands.telemetry import StrandsTelemetry
StrandsTelemetry().setup_otlp_exporter()
```

That's the entire integration. `StrandsTelemetry().setup_otlp_exporter()`
configures a `BatchSpanProcessor` with the OTLP/HTTP exporter installed by the
`strands-agents[otel]` extra; the standard env vars do the rest.

## Gotcha: Tavily quota

If your Tavily key is over its free-tier quota, the `web_search` tool returns
the error string instead of raising. The trace is still emitted in full; the
agent will simply explain to the user that search was unavailable.
