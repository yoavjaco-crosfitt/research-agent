# Research Agent

A small autonomous research agent built on the Claude API. Give it a topic;
it uses Claude's server-side web search tool to gather information from
multiple sources, synthesizes the findings, and writes a cited Markdown
report.

It's a demo of what Claude can do as an agent: planning its own searches,
deciding when it has enough information, and producing a structured,
sourced write-up with no human in the loop.

## Setup

```bash
pip install -r requirements.txt
export ANTHROPIC_API_KEY=your-api-key-here
```

## Usage

```bash
python research_agent.py "impact of heat pumps on grid electricity demand"
```

Options:

- `--model` - Claude model to use (default: `claude-opus-5-5`)
- `--effort` - `low|medium|high|xhigh|max` (default: `high`)
- `--max-searches` - cap on how many web searches Claude may run (default: 8)
- `--output` - path for the report (default: `reports/<timestamp>-<slug>.md`)

The report streams to your terminal as it's written (reasoning summary on
stderr, report text on stdout) and is also saved to disk.

## How it works

- `web_search_20260209` is a server-side tool: Anthropic's infrastructure
  runs the searches, Claude reads the results and decides whether to search
  again or write the final report.
- The script just drives the loop: stream a turn, handle a `pause_turn` by
  resuming, collect the text Claude writes and the pages it visited, and
  stop at `end_turn`.
- Every page Claude's searches surfaced is appended to the report under
  "Pages Consulted During Research", separate from the sources Claude
  chose to cite inline.
