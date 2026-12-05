# next-prompt

A Claude Code skill. Type `/next-prompt` and a second model (OpenAI Codex, through your ChatGPT plan) reads Claude's full last answer (a write-up, plan, document or architecture explanation) and replies with a short summary, its concerns, and a next prompt you can approve, edit or drop. It reviews text, not code.

Each Claude session keeps its own reviewer conversation, so later reviews remember earlier ones and carry open concerns forward. `/compact` keeps the same reviewer; a new session can pick up an earlier one with `continue=<label>`.

## Needs

- Claude Code. The script finds the session transcript through `CLAUDE_CODE_SESSION_ID` and reads Claude Code's transcript format, so a change to that format can break it.
- Codex CLI signed in with ChatGPT. Its path is in `settings.json`; the default is the copy inside the ChatGPT Mac app, so set yours if it lives elsewhere. Older standalone Codex versions may not offer the newest models.
- macOS or Linux, Python 3, standard library only.
- This folder at `~/.claude/skills/next-prompt`, the path `SKILL.md` runs it from.

## Install

```bash
git clone https://github.com/Behzadfarooq/next-prompt ~/.claude/skills/next-prompt
```

## Use

`/next-prompt [focus words] [model=...] [effort=...] [new] [continue=<label>] [label=<name>]`. Details are in [SKILL.md](SKILL.md); the reviewer's instructions are [reviewer.md](reviewer.md) and [followup.md](followup.md).

Writing style: set `style` in `settings.json` to a file of writing rules, for example a Claude skill (`~/.claude/skills/<name>/SKILL.md`); the reviewer writes its whole reply by them. Mine points to my plain-English skill. Leave it empty for none; if the file is missing, the review runs without it and its footer says so.

Tests: `python3 -m unittest test_next_prompt` in this folder.

Known limit: a turn whose first move runs `next_prompt.py` is taken for a review and skipped. That only happens while Claude is testing this tool itself.

## What leaves your machine

- Sent to OpenAI: Claude's answer and your focus words (well-known secret formats removed), the full paths of the files Claude changed with its file tools (they show your user name and folders), and any file Codex opens to check a claim. Codex runs read-only but can read whatever your account can; its instructions say never to open secrets, which is a request, not a lock.
- Kept by OpenAI: on personal plans the ChatGPT setting "Improve the model for everyone" also covers Codex ([OpenAI help](https://help.openai.com/en/articles/11369540-using-codex-with-your-chatgpt-plan)). How long the server keeps these conversations is not clearly documented ([openai/codex#63210](https://github.com/openai/codex/issues/63210)).
- Kept on your machine: Codex saves each reviewer conversation in `~/.codex/sessions`; `threads.json` (not committed) maps Claude sessions to them, with token totals. The conversations are not in Codex's session index (`~/.codex/session_index.jsonl`), so they probably do not show in the Codex app; this was not checked in the app.
