---
name: next-prompt
description: A second model (Codex, GPT) reviews Claude's full last response to the user (an implementation write-up, plan, document or architecture explanation) in a reviewer conversation kept per Claude session, and returns a plain summary, the concerns, and the next prompt for them to approve. Use when they type /next-prompt or ask for a second look or a text review of Claude's answer.
---

# next-prompt

Replaces a copy-paste relay to ChatGPT on the web. `next_prompt.py` (beside this file) reads Claude's full last response straight from this session's transcript, plus the files Claude wrote or edited for it, and sends it to Codex, read-only. Each Claude session has its own reviewer conversation (a Codex thread, listed in `threads.json`), so every review remembers the earlier ones and carries open concerns forward. `/compact` keeps the session, so the reviewer carries on; a new session can continue an earlier reviewer.

1. Run, with the words the user typed after `/next-prompt` as arguments (allow up to 10 minutes):

   ```bash
   python3 -I ~/.claude/skills/next-prompt/next_prompt.py <their words>
   ```

   Options they may give: `model=<model>`, `effort=<low|medium|high|xhigh>`, `new` (start a fresh reviewer), `continue=<label>` (continue an earlier reviewer, for example after moving to a new session), `label=<name>` (name this reviewer). Any other words are a focus for the review. Do not paste the response yourself; the script reads it.
2. If the output ends with `ASK:`, this session has no reviewer yet and the project has earlier ones. Ask them which to continue, or whether to start a new one, then run again with `continue=<label>` or `new`.
3. Otherwise show them the output unchanged.
4. Wait for them. They may edit the next prompt, say "go", or drop it. On "go", carry out that prompt (with their edits) as their own instruction, under all the usual rules. Never run it without their word.

What leaves the Mac: the reply (well-known secret formats removed), the full paths of files changed with Claude's file tools, their focus words (also filtered), and any file Codex chooses to open (it can read what their account can; "never open secrets" is an instruction, not a lock). It goes to OpenAI through their ChatGPT sign-in: on personal plans the ChatGPT setting "Improve the model for everyone" covers it, and how long OpenAI keeps it is not clearly documented. Locally Codex saves each reviewer conversation in `~/.codex/sessions`; `threads.json` holds only session id, thread id, label, project, time and the conversation's token totals.

Defaults (Codex path, model, effort, and `style`, an optional file of writing rules such as a Claude skill that the reviewer follows for its whole reply) are in `settings.json`; the reviewer's instructions are in `reviewer.md` (sent with every review) and `followup.md` (added for later reviews). When writing a handoff, name the reviewer (its label) so the next session can `continue=` it.
