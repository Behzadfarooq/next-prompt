---
name: next-prompt
description: A second model reviews the coding agent's full last response to the user (an implementation write-up, plan, document or architecture explanation) in a reviewer conversation kept per session, and returns a plain summary, the concerns, and the next prompt for them to approve. In Claude Code, Codex reviews; in Codex, Claude reviews; if that model is not installed and signed in, a fresh copy of the same model does. Use when they type /next-prompt or $next-prompt, or ask for a second look or a text review of the agent's answer.
---

# next-prompt

Replaces a copy-paste relay to another chatbot. `next_prompt.py` (in this skill's folder) reads the agent's full last response straight from this session's own record (Claude Code's transcript or Codex's session file), plus the files the agent changed for it, and sends it to a reviewer that can only read. Claude Code's work goes to Codex and Codex's work to Claude; if that model is not installed and signed in, a fresh copy of the same model reviews. Each session has its own reviewer conversation (listed in `threads.json`), so every review remembers the earlier ones and carries open concerns forward. `/compact` keeps the session, so the reviewer carries on; a new session can continue an earlier reviewer.

1. Run it from this skill's folder, with the words the user typed after the command as arguments (allow up to 10 minutes):

   ```bash
   python3 -I <this skill's folder>/next_prompt.py <their words>
   ```

   In Codex it needs internet access and permission to write in this folder and in `~/.claude/projects` (it calls the other model and saves its reviewer list). If Codex's sandbox allows those (`network_access` and `writable_roots` under `sandbox_workspace_write` in `~/.codex/config.toml`; tested), run it normally; otherwise ask the user to approve running it outside the sandbox. If a Claude reviewer reports an expired sign-in from inside the sandbox, running it outside avoids that (likely a sign-in renewal the sandbox blocks; not proven).

   Options they may give: `new` (start a fresh reviewer), `latest` (send only the latest answer, without the catch-up of earlier unreviewed ones), `continue=<label>` (continue an earlier reviewer, for example after moving to a new session), `label=<name>` (name this reviewer), `reviewer=auto|codex|claude`, `model=<model>`, `effort=<low|medium|high|xhigh>` (Codex only). Any other words are a focus for the review. Do not paste the response yourself; the script reads it.
2. If the output ends with `ASK:`, this session has no reviewer yet and the project has earlier ones. Ask them which to continue, or whether to start a new one, then run again with `continue=<label>` or `new`.
3. Otherwise show them the output exactly as printed, word for word, including both footer lines in brackets. Do not summarize, shorten, rephrase or answer it: it is the reviewer's text, not yours.
4. Wait for them. They may edit the next prompt, say "go", or drop it. On "go", carry out that prompt (with their edits) as their own instruction, under all the usual rules. Never run it without their word.

What leaves the machine: the reply, plus any earlier replies the reviewer has not seen (well-known secret formats removed), the full paths of files changed with the agent's edit tools, their focus words (also filtered), and any file the reviewer chooses to open (a Codex reviewer can read what their account can; a Claude reviewer only the reviewed project's folder and the changed files' folders; "never open secrets" is an instruction, not a lock). It goes to OpenAI (Codex, through their ChatGPT sign-in) or Anthropic (Claude, through their Claude sign-in). Locally, Codex saves each reviewer conversation in `~/.codex/sessions` and Claude in `~/.claude/projects/`; `threads.json` holds only session id, thread id, which model reviews, label, project, time, token totals and the id of the last reviewed answer.

Settings are in `settings.json`: `reviewer`, the Codex command, model and effort, the Claude command and model, and `style`, an optional file of writing rules (such as a Claude skill) that the reviewer follows for its whole reply. The reviewer's instructions are in `reviewer.md` (sent with every review) and `followup.md` (added for later reviews). When writing a handoff, name the reviewer (its label) so the next session can `continue=` it.
