# next-prompt

A skill for Claude Code and Codex. Type `/next-prompt` (Claude Code) or `$next-prompt` (Codex), and a second model reads the agent's full last answer (a write-up, plan, document or architecture explanation). It replies with a summary, its concerns, and a next prompt you can approve, edit or drop. It reviews text, not code.

**Who reviews:** the other model. Claude Code's work goes to Codex, and Codex's work goes to Claude. If that model is not installed and signed in, a fresh copy of the same model reviews instead, and the footer says so. A fresh copy is a separate run that never saw the work.

Each session keeps its own reviewer conversation, so later reviews remember earlier ones and carry open concerns forward. Each review also catches up: answers written since the last review, which the reviewer was never shown, go with the latest one, oldest first. The footer says how many. Answers over the limit (60,000 characters, `CATCH_UP_CHARS` at the top of `next_prompt.py`) are left out for good, the oldest first, and the footer says so; it also says when the last reviewed answer is not in this session's record (for example a different session), in which case only the latest is sent. Add `latest` to send only the latest answer; the footer then says how many unreviewed answers that skipped for good. When the app compacts, resumes or carries on a conversation under a new session id, the reviewer carries over by itself (the new transcript records which session it came from; a fork counts only when the earlier session stopped before the new one began, so a fork for separate work gets its own reviewer); a separate new session can pick up an earlier one with `continue=<label>`.

## Needs

- Claude Code, Codex, or both, each signed in with your own plan (Claude: `claude auth status`; Codex: `codex login status`).
- The script reads each tool's own session record (Claude Code's transcript, Codex's `sessions` folder), so a change to those formats can break it.
- Paths in `settings.json`: `codex` defaults to the copy inside the ChatGPT Mac app, and `claude` to the `claude` command. Set yours if they live elsewhere. Older standalone Codex versions may not offer the newest models.
- macOS or Linux, Python 3, standard library only.

## Install

```bash
git clone https://github.com/Behzadfarooq/next-prompt ~/.claude/skills/next-prompt
ln -s ~/.claude/skills/next-prompt ~/.codex/skills/next-prompt   # also use it from Codex
```

With Codex only, clone it to `~/.codex/skills/next-prompt` instead.

## Use

`/next-prompt` or `$next-prompt`, then any of `[focus words] [new] [latest] [continue=<label>] [label=<name>] [reviewer=auto|codex|claude] [model=...] [effort=...]`. Details are in [SKILL.md](SKILL.md); the reviewer's instructions are [reviewer.md](reviewer.md) and [followup.md](followup.md).

**In Codex,** the command needs internet access and permission to write in this folder and in `~/.claude/projects`. Either allow those in Codex's sandbox (tested):

```toml
# ~/.codex/config.toml
[sandbox_workspace_write]
network_access = true
writable_roots = ["/Users/<you>/.claude/skills/next-prompt", "/Users/<you>/.claude/projects"]
```

or approve running it outside the sandbox when Codex asks. If a Claude reviewer reports an expired sign-in from inside the sandbox, running it outside avoids that; the likely cause is that the sandbox blocks Claude from renewing its sign-in (not proven).

**Settings** (`settings.json`):

| Setting | Meaning |
|---|---|
| `reviewer` | `auto` (the other model, else a fresh copy of the same one), `codex` or `claude` |
| `codex`, `codex_model`, `effort` | the Codex command, its model, and its reasoning effort |
| `claude`, `claude_model` | the Claude Code command and its model |
| `style` | a file of writing rules the reviewer writes its whole reply by, for example a Claude skill (`~/.claude/skills/<name>/SKILL.md`). Mine points to my plain-English skill. Leave it empty for none; if the file is missing or cannot be read, the review runs without it and its footer says so. |

A Claude reviewer runs in Claude Code's restricted print mode: it cannot run commands, loads no MCP servers and none of your own settings or CLAUDE.md, and can only read files in the reviewed project's folder and the folders of the files that changed.

Tests: `python3 -m unittest test_next_prompt` in this folder.

**Known limits:**
- A turn whose first move runs `next_prompt.py` or reads this skill's `SKILL.md` is taken for a review and skipped. That only happens while the agent is testing this tool itself.
- Codex gives a command no id for its session, so the script finds Codex's session as the one whose newest command is this run, still going.

## What leaves your machine

- **What is sent:** the agent's latest answer, plus any earlier answers the reviewer has not seen (the catch-up), and your focus words (well-known secret formats removed in all of them), and the full paths of the files the agent changed with its edit tools for those answers (they show your user name and folders, and are not filtered). The `style` file's rules are sent too, so point it only at a file you are happy to share. The reviewer may also open files to check a claim; its instructions say never to open secrets, which is a request, not a lock.
- **Where it goes:** to OpenAI when Codex reviews (through your ChatGPT sign-in), or to Anthropic when Claude reviews (through your Claude sign-in), under each company's terms for your plan.
- **What OpenAI keeps:** on personal plans the ChatGPT setting "Improve the model for everyone" also covers Codex ([OpenAI help](https://help.openai.com/en/articles/11369540-using-codex-with-your-chatgpt-plan)). How long the server keeps these conversations is not clearly documented ([openai/codex#63210](https://github.com/openai/codex/issues/63210)).
- **What stays on your machine:** Codex saves its reviewer conversations in `~/.codex/sessions`, and Claude in `~/.claude/projects/` under this folder's name. `threads.json` (not committed) maps sessions to them, with token totals.
