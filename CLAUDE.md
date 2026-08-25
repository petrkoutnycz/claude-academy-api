# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

A minimal starter project for making requests to the Claude API in Python, following the Claude Academy "Building with the Claude API" course.

## Setup

```bash
pip install -r requirements.txt
```

Fill in `ANTHROPIC_API_KEY` in `.env` with a real API key (never commit this file — it's already in `.gitignore`).

## Running

```bash
python main.py
```

`main.py` loads `ANTHROPIC_API_KEY` from `.env` via `python-dotenv`, sends a single request through `client.messages.create()`, and prints the response text.
