"""Strands agent emitting OpenTelemetry traces to LangSmith.

Wires Strands' built-in OTEL exporter to the LangSmith OTLP/HTTP endpoint, then
runs an Anthropic-backed agent with two tools so the trace shows real
multi-step reasoning (model -> tool -> model -> tool -> final answer).
"""

from __future__ import annotations

import os
import sys
from datetime import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from dotenv import load_dotenv

load_dotenv(override=True)


def _require(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        sys.exit(f"error: {name} must be set in .env or the environment")
    return value


LANGSMITH_API_KEY = _require("LANGSMITH_API_KEY")
LANGSMITH_PROJECT = os.environ.get("LANGSMITH_PROJECT", "strands-otel-langsmith")
LANGSMITH_WORKSPACE_ID = os.environ.get("LANGSMITH_WORKSPACE_ID", "").strip()
ANTHROPIC_API_KEY = _require("ANTHROPIC_API_KEY")
TAVILY_API_KEY = _require("TAVILY_API_KEY")

_otel_headers = [
    f"x-api-key={LANGSMITH_API_KEY}",
    f"Langsmith-Project={LANGSMITH_PROJECT}",
]
if LANGSMITH_WORKSPACE_ID:
    _otel_headers.append(f"X-Tenant-Id={LANGSMITH_WORKSPACE_ID}")

os.environ["OTEL_EXPORTER_OTLP_ENDPOINT"] = "https://api.smith.langchain.com/otel"
os.environ["OTEL_EXPORTER_OTLP_HEADERS"] = ",".join(_otel_headers)
os.environ.setdefault("OTEL_SERVICE_NAME", "strands-otel-langsmith")

# OTEL-only policy. No-op for Strands (its tracer always emits OTEL), but if
# any langsmith-SDK / LangChain / LangGraph code is added later, these flags
# keep it on the OTEL path instead of dual-writing to LangSmith's native ingest.
os.environ.setdefault("LANGSMITH_OTEL_ENABLED", "true")
os.environ.setdefault("LANGSMITH_OTEL_ONLY", "true")

from opentelemetry import trace as trace_api  # noqa: E402
from strands import Agent, tool  # noqa: E402
from strands.models.anthropic import AnthropicModel  # noqa: E402
from strands.telemetry import StrandsTelemetry  # noqa: E402
from tavily import TavilyClient  # noqa: E402

StrandsTelemetry().setup_otlp_exporter()

_tavily = TavilyClient(api_key=TAVILY_API_KEY)


@tool
def web_search(query: str) -> str:
    """Search the live web and return the top results.

    Use this for any factual claim that may be time-sensitive or that you do
    not already know with confidence.
    """
    try:
        response = _tavily.search(query=query, max_results=3, search_depth="basic")
    except Exception as exc:
        return f"web_search failed: {type(exc).__name__}: {exc}"
    lines = []
    for hit in response.get("results", []):
        lines.append(f"- {hit.get('title', '(untitled)')} <{hit.get('url', '')}>")
        snippet = (hit.get("content") or "").strip().replace("\n", " ")
        if snippet:
            lines.append(f"  {snippet[:300]}")
    return "\n".join(lines) if lines else "(no results)"


@tool
def current_time(timezone: str = "UTC") -> str:
    """Return the current ISO-8601 timestamp in the given IANA timezone."""
    try:
        tz = ZoneInfo(timezone)
    except ZoneInfoNotFoundError:
        return f"error: unknown timezone {timezone!r}"
    return datetime.now(tz).isoformat()


def main() -> None:
    model = AnthropicModel(
        client_args={"api_key": ANTHROPIC_API_KEY},
        model_id="claude-sonnet-4-5",
        max_tokens=1024,
    )
    agent = Agent(
        model=model,
        tools=[web_search, current_time],
        system_prompt=(
            "You are a concise research assistant. For any time-sensitive "
            "question, call web_search before answering. When the user asks "
            "about the current time, call current_time. Cite sources inline."
        ),
    )

    prompt = (
        "What major AI/ML news broke this week, "
        "and what is the current time in UTC?"
    )
    print(f"\n>>> {prompt}\n")
    result = agent(prompt)
    print(f"\n<<< {result}\n")

    provider = trace_api.get_tracer_provider()
    shutdown = getattr(provider, "shutdown", None)
    if callable(shutdown):
        shutdown()

    print(
        "Trace sent to LangSmith project "
        f"{LANGSMITH_PROJECT!r} -- view at https://smith.langchain.com/"
    )


if __name__ == "__main__":
    main()
