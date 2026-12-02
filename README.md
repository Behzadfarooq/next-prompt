# next-prompt

A Claude Code skill. Type `/next-prompt` and a second model (OpenAI Codex, through your ChatGPT plan) reads Claude's full last answer (a write-up, plan, document or architecture explanation) and replies with a short summary, its concerns, and a next prompt you can approve, edit or drop. It reviews text, not code.

Each Claude session keeps its own reviewer conversation, so later reviews remember earlier ones and carry open concerns forward. `/compact` keeps the same reviewer; a new session can pick up an earlier one with `continue=<label>`.

## Needs

- Claude Code (the script finds the session transcript through `CLAUDE_CODE_SESSION_ID`)
- Codex CLI signed in with ChatGPT; its path is in `settings.json` (the default is the copy inside the ChatGPT Mac app)
- Python 3, standard library only

## Install

```bash
git clone https://github.com/Behzadfarooq/next-prompt ~/.claude/skills/next-prompt
```

## Use

`/next-prompt [focus words] [model=...] [effort=...] [new] [continue=<label>] [label=<name>]`. Details are in [SKILL.md](SKILL.md); the reviewer's instructions are [reviewer.md](reviewer.md) and [followup.md](followup.md).

## What leaves your machine

Claude's answer (well-known secret formats removed), the list of files Claude changed with its file tools, your focus words, and any file Codex opens to check a claim (it runs read-only). It goes to OpenAI under your ChatGPT data settings. Codex saves each reviewer conversation in `~/.codex/sessions`; `threads.json` (not committed) maps Claude sessions to them.
