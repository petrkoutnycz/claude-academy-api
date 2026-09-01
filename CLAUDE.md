# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

A minimal starter project for making requests to the Claude API in Python, following the Claude Academy "Building with the Claude API" course.

## Setup

Dependencies are managed with [uv](https://docs.astral.sh/uv/) (`brew install uv`
if you don't have it). Install everything into a local `.venv/`:

```bash
uv sync
```

This reads `pyproject.toml`, installs the exact versions pinned in `uv.lock`, and
creates `.venv/` (git-ignored). `uv` manages the environment itself, so there is
no `source .venv/bin/activate` step and no dependence on the system `pip` — which
matters here because the Homebrew Python is PEP 668 externally-managed. Editors
still pick up `.venv/bin/python` as the interpreter.

`requires-python` is `>=3.12`; `.python-version` pins `3.14` (the version `uv`
will use by default — `uv` downloads it automatically if it's not installed).

Fill in `ANTHROPIC_API_KEY` in `.env` with a real API key (never commit this file — it's already in `.gitignore`).

## Running

```bash
uv run python main.py
```

`uv run` ensures the environment is in sync before executing, so no activation is
needed. `main.py` loads `ANTHROPIC_API_KEY` from `.env` via `python-dotenv`, sends
a single request through `client.messages.create()`, and prints the response text.

Run the MCP server with `uv run mcp_server.py`.

## Dependencies

Add or remove packages with `uv add <pkg>` / `uv remove <pkg>` (never edit a
`requirements.txt` — there isn't one). Commit the updated `pyproject.toml` and
`uv.lock` together.
