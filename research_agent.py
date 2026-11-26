#!/usr/bin/env python3
"""Autonomous research agent powered by the Claude API.

Give it a topic; it searches the web (via Claude's server-side web search
tool), synthesizes what it finds, and writes a cited Markdown report.
"""

import argparse
import datetime
import os
import re
import sys
from pathlib import Path

import anthropic

MODEL = "claude-opus-5-5"
REPORTS_DIR = Path(__file__).parent / "reports"

SYSTEM_PROMPT = """\
You are a careful research analyst. Given a topic, use the web_search tool \
to gather current, credible information from multiple independent sources \
before writing anything. Search as many times as you need to cover the \
topic well and to check claims against more than one source.

Write your final answer as a single well-structured Markdown report with \
these sections, in this order:

## Executive Summary
Two to four sentences giving the direct answer or state of the topic.

## Key Findings
The main points, as a bulleted or numbered list. Cite sources inline with \
bracketed numbers like [1], [2] that match the Sources list.

## Differing Views or Open Questions
Note any genuine disagreement between sources, caveats, or things that are \
still unsettled. If there is none, say so briefly instead of omitting the \
section.

## Sources
A numbered list matching your inline citations, each with the source title \
and URL.

Be concise and concrete. Do not pad the report with generic filler."""


def slugify(topic: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", topic.lower()).strip("-")
    return slug[:60] or "report"


def run_research(
    client: anthropic.Anthropic,
    topic: str,
    model: str,
    effort: str,
    max_tokens: int,
    max_searches: int,
) -> tuple[str, list[str]]:
    """Drive the agentic loop and return (report_markdown, queries_run)."""
    tools = [
        {
            "type": "web_search_20260209",
            "name": "web_search",
            "max_uses": max_searches,
        }
    ]
    messages = [{"role": "user", "content": f"Research this topic: {topic}"}]

    report_parts: list[str] = []
    queries_run: list[str] = []
    seen_sources: dict[str, str] = {}

    while True:
        with client.messages.stream(
            model=model,
            max_tokens=max_tokens,
            system=SYSTEM_PROMPT,
            thinking={"type": "adaptive", "display": "summarized"},
            output_config={"effort": effort},
            tools=tools,
            messages=messages,
        ) as stream:
            printed_thinking_header = False
            printed_text_header = False
            for event in stream:
                if event.type == "content_block_delta":
                    if event.delta.type == "thinking_delta":
                        if not printed_thinking_header:
                            print("\n--- thinking ---", file=sys.stderr)
                            printed_thinking_header = True
                        print(event.delta.thinking, end="", flush=True, file=sys.stderr)
                    elif event.delta.type == "text_delta":
                        if not printed_text_header:
                            print("\n--- report ---")
                            printed_text_header = True
                        print(event.delta.text, end="", flush=True)
            response = stream.get_final_message()

        for block in response.content:
            if block.type == "text":
                report_parts.append(block.text)
            elif block.type == "server_tool_use" and block.name == "web_search":
                query = block.input.get("query", "") if isinstance(block.input, dict) else ""
                if query:
                    queries_run.append(query)
                    print(f"\n[searching: {query}]", file=sys.stderr)
            elif block.type == "web_search_tool_result":
                content = block.content
                if isinstance(content, list):
                    for result in content:
                        url = getattr(result, "url", None)
                        title = getattr(result, "title", None)
                        if url and url not in seen_sources:
                            seen_sources[url] = title or url

        if response.stop_reason == "pause_turn":
            messages.append({"role": "assistant", "content": response.content})
            continue

        if response.stop_reason == "refusal":
            raise RuntimeError(
                f"Claude declined this request (category: "
                f"{getattr(response.stop_details, 'category', 'unknown')})."
            )

        break

    report = "".join(report_parts).strip()
    if not report:
        raise RuntimeError("Claude produced no report text.")

    if seen_sources:
        appendix = "\n\n## Pages Consulted During Research\n\n" + "\n".join(
            f"- [{title}]({url})" for url, title in seen_sources.items()
        )
        report += appendix

    return report, queries_run


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("topic", help="The topic to research")
    parser.add_argument("--model", default=MODEL, help=f"Model ID (default: {MODEL})")
    parser.add_argument(
        "--effort",
        default="high",
        choices=["low", "medium", "high", "xhigh", "max"],
        help="Thinking/response effort (default: high)",
    )
    parser.add_argument("--max-tokens", type=int, default=16000)
    parser.add_argument(
        "--max-searches", type=int, default=8, help="Max web searches Claude may run"
    )
    parser.add_argument(
        "--output", type=Path, default=None, help="Output .md path (default: reports/<slug>.md)"
    )
    args = parser.parse_args()

    if not os.environ.get("ANTHROPIC_API_KEY"):
        print(
            "\nNo ANTHROPIC_API_KEY set. Export a valid API key and try again.",
            file=sys.stderr,
        )
        return 1

    try:
        client = anthropic.Anthropic()
    except Exception as e:
        print(f"Could not create Anthropic client: {e}", file=sys.stderr)
        return 1

    try:
        report, queries = run_research(
            client,
            args.topic,
            args.model,
            args.effort,
            args.max_tokens,
            args.max_searches,
        )
    except anthropic.AuthenticationError:
        print(
            "\nAuthentication failed. Set a valid ANTHROPIC_API_KEY environment variable.",
            file=sys.stderr,
        )
        return 1
    except anthropic.RateLimitError as e:
        retry_after = e.response.headers.get("retry-after", "a bit")
        print(f"\nRate limited. Retry after {retry_after}s.", file=sys.stderr)
        return 1
    except anthropic.APIConnectionError:
        print("\nNetwork error reaching the Anthropic API.", file=sys.stderr)
        return 1
    except anthropic.APIStatusError as e:
        print(f"\nAPI error ({e.status_code}): {e.message}", file=sys.stderr)
        return 1

    output_path = args.output
    if output_path is None:
        REPORTS_DIR.mkdir(exist_ok=True)
        timestamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        output_path = REPORTS_DIR / f"{timestamp}-{slugify(args.topic)}.md"

    output_path.write_text(f"# Research: {args.topic}\n\n{report}\n", encoding="utf-8")
    print(f"\n\nSaved report to {output_path}", file=sys.stderr)
    print(f"Ran {len(queries)} search(es).", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
