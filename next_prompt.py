"""next-prompt: a second model reviews the coding agent's full last response, in a reviewer conversation kept per session.

python3 -I next_prompt.py [new] [latest] [continue=<label or thread id>] [label=<name>] [reviewer=auto|codex|claude]
                          [model=<model>] [effort=<effort>] [focus words...]

It runs inside Claude Code or Codex and reads that session's own record: the newest stretch of the agent's replies
between two of the user's messages that is not itself a review run, so a picker answer or a retry still reviews the
same reply. The other model reviews (Claude Code work goes to Codex, Codex work to Claude); when that one is not
installed and signed in, a fresh copy of the same model does. Each session maps to one reviewer conversation in
threads.json, so later reviews remember earlier ones; a new session lists this project's reviewers to continue one.
"""
import fcntl, glob, hashlib, json, os, re, subprocess, sys, tempfile, time

HERE = os.path.dirname(os.path.abspath(__file__))
THREADS = os.path.join(HERE, "threads.json")
OPTIONS = ("continue", "label", "model", "effort", "reviewer")
CATCH_UP_CHARS = 60000   # the most text of earlier, unreviewed answers sent with one review
EDIT_TOOLS = ("Write", "Edit", "MultiEdit", "NotebookEdit")
TOOL_CALLS = ("function_call", "custom_tool_call", "local_shell_call")   # how Codex records a tool call
# Well-known secret formats only; anything else in the reply is sent as written.
SECRET = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----"
                    r"|\b(?:sk-[A-Za-z0-9_-]{20,}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}"
                    r"|AKIA[0-9A-Z]{16}|xox[abpr]-[A-Za-z0-9-]{10,}|AIza[0-9A-Za-z_-]{35})", re.S)


def read(name):
    with open(os.path.join(HERE, name)) as f:
        return f.read()


def jsonl(path):
    rows = []
    with open(path) as f:
        for line in f:
            try:
                rows.append(json.loads(line))
            except ValueError:
                pass
    return rows


def load_threads():
    try:
        with open(THREADS) as f:
            return json.load(f)
    except FileNotFoundError:
        return {}
    except ValueError:
        sys.exit("next-prompt: %s is not valid JSON; fix or delete it (nothing was overwritten)." % THREADS)


def save_thread(sid, entry):
    with open(THREADS + ".lock", "w") as lock:   # concurrent runs take turns; each re-reads the map first
        fcntl.flock(lock, fcntl.LOCK_EX)
        threads = load_threads()
        threads[sid] = entry
        with open(THREADS + ".tmp", "w") as f:
            json.dump(threads, f, indent=1)
        os.replace(THREADS + ".tmp", THREADS)


def blocks(e):
    c = e.get("message", {}).get("content")
    return [b for b in c if isinstance(b, dict)] if isinstance(c, list) else []


def human(e):
    return e.get("type") == "user" and not e.get("isSidechain") and (e.get("origin") or {}).get("kind") == "human"


def tool_input(p):
    return str(p.get("input") or p.get("arguments") or p.get("action") or "")


def codex_rows(records):
    """A Codex session record, turned into the rows last_response() reads (the shape of a Claude Code transcript)."""
    rows, cwd, turn = [], None, None
    for r in records:
        p = r.get("payload") or {}
        t = p.get("type")
        cwd = p.get("cwd") or cwd   # session_meta and turn_context carry it
        if r.get("type") == "event_msg" and t == "task_started":   # each request the user sends starts a turn
            turn = {"type": "user", "origin": {"kind": "human"}, "message": {"content": ""}}
            rows.append(turn)
        elif t == "message" and p.get("role") == "user" and turn:
            turn["message"]["content"] += " " + " ".join(c.get("text", "") for c in p.get("content", []))
        elif t == "message" and p.get("role") == "assistant":
            rows.append({"type": "assistant", "cwd": cwd, "uuid": p.get("id") or r.get("timestamp"), "message": {"content": [
                {"type": "text", "text": c.get("text", "")} for c in p.get("content", [])]}})
        elif t in TOOL_CALLS:
            code = tool_input(p)
            uses = [{"type": "tool_use", "id": p.get("call_id"), "name": "Bash", "input": {"command": code}}]
            uses += [{"type": "tool_use", "id": p.get("call_id"), "name": "Edit", "input": {"file_path": os.path.join(cwd or "", f.strip())}}
                     for f in re.findall(r"\*\*\* (?:Add|Update|Delete) File: ([^\n\\]+)", code)]   # files in a patch
            rows.append({"type": "assistant", "cwd": cwd, "message": {"content": uses}})
        elif str(t).endswith("_output"):
            error = re.search(r"(?i)error|failed", str(p.get("output", "")))
            rows.append({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": p.get("call_id"), "is_error": bool(error)}]}})
    return rows


def this_codex_session():
    """Codex gives a command no id for its session, so find the record whose newest tool call is this run, still going."""
    for path in sorted(glob.glob(os.path.join(os.path.expanduser(os.environ.get("CODEX_HOME", "~/.codex")), "sessions/*/*/*/rollout-*.jsonl")), key=os.path.getmtime, reverse=True)[:20]:
        records = jsonl(path)
        calls = [r["payload"] for r in records if (r.get("payload") or {}).get("type") in TOOL_CALLS]
        answered = {r["payload"].get("call_id") for r in records if str((r.get("payload") or {}).get("type", "")).endswith("_output")}
        if calls and "next_prompt.py" in tool_input(calls[-1]) and calls[-1].get("call_id") not in answered:
            meta = next((r["payload"] for r in records if r.get("type") == "session_meta"), {})
            return meta.get("id") or path, meta.get("cwd") or "", codex_rows(records), ""
    sys.exit("next-prompt: this Codex session's record was not found in its sessions folder.")


def this_claude_session():
    sid = os.environ.get("CLAUDE_CODE_SESSION_ID") or sys.exit("next-prompt: run it from Claude Code or Codex.")
    found = glob.glob(os.path.expanduser("~/.claude/projects/*/%s.jsonl" % sid)) or sys.exit("next-prompt: this session's transcript was not found.")
    rows = jsonl(found[0])
    title = next((e["customTitle"] for e in reversed(rows) if e.get("type") == "custom-title"), "")
    return sid, os.path.basename(os.path.dirname(found[0])), rows, title


def earlier_sessions(rows):
    """The sessions this one continues, newest first. The desktop app can give a conversation a new session id when it
    is compacted, resumed or carried on, and records the old ones in a "derived-from" line."""
    record = next((r for r in reversed(rows) if r.get("type") == "derived-from"), {})
    ids = [x.get("id") for x in record.get("sessions", [])
           if x.get("via") in ("compact", "resume") or x.get("via") == "fork" and carried_on(x.get("id"), rows)]
    return list(dict.fromkeys(reversed(ids)))


def carried_on(sid, rows):
    """A fork is the same conversation carrying on when the earlier session stopped before this one's first line of its
    own (the copy keeps the earlier lines' ids); a fork made while the earlier session kept going is separate work."""
    found = glob.glob(os.path.expanduser("~/.claude/projects/*/%s.jsonl" % sid))
    if not found:
        return False
    earlier = jsonl(found[0])
    seen = {r.get("uuid") for r in earlier if r.get("uuid")}
    own = next((r for r in rows if r.get("uuid") and r["uuid"] not in seen and r.get("timestamp")), None)
    last = max((r["timestamp"] for r in earlier if r.get("timestamp")), default=None)
    # a session another session started for a new task opens with that task (written by the app), not by the user
    return bool(own and last) and last <= own["timestamp"] and own.get("turnOrigin") != "host_synthetic"


def answers(rows):
    """The agent's answers, newest first: each stretch of its replies between two of the user's messages that is not a review turn."""
    marks = sorted({0} | {i for i, e in enumerate(rows) if human(e)})   # the session start counts too: one started by another session opens with a task, not a message from the user
    succeeded = {b.get("tool_use_id") for e in rows for b in blocks(e) if b.get("type") == "tool_result" and not b.get("is_error")}
    for start, end in reversed(list(zip(marks, marks[1:]))):   # the stretch after the newest message is this run
        span = [e for e in rows[start:end] if e.get("type") == "assistant" and not e.get("isSidechain")]
        parts = [b for e in span for b in blocks(e)]
        # the agent's first batch of tool calls in the stretch (parallel calls share a requestId)
        first = next((e for e in span if any(b.get("type") == "tool_use" for b in blocks(e))), None)
        batch = [b for e in span if first and e.get("requestId") == first.get("requestId") for b in blocks(e)] if first and first.get("requestId") else (blocks(first) if first else [])
        opener = str(rows[start].get("message", {}).get("content"))   # a typed /next-prompt (Claude Code) or $next-prompt (Codex)
        if re.search(r"<command-name>/next-prompt</command-name>|\$next-prompt\b", opener) or any(
                b.get("type") == "tool_use" and re.search(r"python3?\b[^\n|;&]*next_prompt\.py|next-prompt/SKILL\.md", str((b.get("input") or {}).get("command", "")))   # running it, not reading it
                or str((b.get("input") or {}).get("skill", "")).endswith("next-prompt") for b in batch):
            continue   # a review turn (the command, the skill, a picker answer, a retry): the reply is further back
        texts = [b["text"] for b in parts if b.get("type") == "text" and b.get("text", "").strip()]
        if not texts:
            continue
        files = []
        for b in parts:
            path = (b.get("input") or {}).get("file_path")
            if b.get("type") == "tool_use" and b.get("name") in EDIT_TOOLS and b.get("id") in succeeded and path and path not in files:
                files.append(path)
        cwd = next((e["cwd"] for e in reversed(span) if e.get("cwd")), None) or os.path.expanduser("~")
        text = "\n\n".join(texts)   # and the id of its last line in the record, so even identical answers stay apart
        yield text, files, cwd, next((e["uuid"] for e in reversed(span) if e.get("uuid")), None) or fingerprint(text)


def last_response(rows):
    return (next(answers(rows), None) or sys.exit("next-prompt: there is no earlier response in this session to review."))[:3]


def fingerprint(text):
    return hashlib.sha1(text.encode()).hexdigest()[:16]


def catch_up(found, seen, limit=CATCH_UP_CHARS):
    """The answers between the one the reviewer saw last and the latest, oldest first, within a size limit; how many
    older ones the limit left out; and whether the one it saw last is missing from this record."""
    same = lambda answer: seen in (answer[3], fingerprint(answer[0]))   # the fingerprint matches marks saved before ids were used
    earlier = []
    for answer in found[1:]:
        if same(answer):
            break
        earlier.append(answer)
    else:   # a first review, nothing new, or its last answer is not in this record (a new session): the latest only
        return [], 0, bool(seen) and not same(found[0])
    kept, size = [], 0
    for answer in earlier:   # newest first, so the oldest are the ones left out
        size += len(answer[0])
        if size > limit:
            break
        kept.append(answer)
    return kept[::-1], len(earlier) - len(kept), False


def signed_in(kind, settings):
    try:
        if kind == "codex":
            r = subprocess.run([settings["codex"], "login", "status"], capture_output=True, text=True, timeout=30)
            return r.returncode == 0 and "Logged in" in r.stdout + r.stderr
        r = subprocess.run([settings.get("claude", "claude"), "auth", "status"], capture_output=True, text=True, timeout=30)
        return r.returncode == 0 and '"loggedIn": true' in r.stdout
    except (OSError, subprocess.TimeoutExpired):
        return False


def ends(text, n=8):
    words = text.split()
    return '"%s …" … "… %s"' % (" ".join(words[:n]), " ".join(words[-n:]))


def main():
    args = sys.argv[1:]
    opts = dict(a.split("=", 1) for a in args if a.split("=", 1)[0] in OPTIONS and "=" in a)
    focus = " ".join(a for a in args if a not in ("new", "latest") and not ("=" in a and a.split("=", 1)[0] in OPTIONS))
    settings = json.loads(read("settings.json"))

    host = "codex" if os.environ.get("CODEX_TOOL_CALL_ID") else "claude"   # who is running this: Codex sets that for its commands
    sid, project, rows, title = this_codex_session() if host == "codex" else this_claude_session()
    threads = load_threads()

    mine, carried = None, None
    if "new" not in args:
        mine = threads.get(sid)
        carried = None if mine else next((a for a in earlier_sessions(rows) if a in threads), None)
        mine = mine or threads.get(carried)
    if "continue" in opts:
        key = opts["continue"].lower()
        match = {t["thread"]: t for t in threads.values()
                 if t["thread"].lower() == key or (t["project"] == project and t["label"].lower() == key)}
        if len(match) > 1:
            print("More than one reviewer in this project is called %r:" % opts["continue"])
            for t in match.values():
                print('- "%s" (last used %s, thread %s)' % (t["label"], t["updated"], t["thread"]))
            print("ASK: which one? Continue it with continue=<thread id>.")
            return
        if not match:
            sys.exit("next-prompt: no reviewer called %r in this project." % opts["continue"])
        mine = next(iter(match.values()))
    elif mine is None and "new" not in args:
        others = sorted((t for t in threads.values() if t["project"] == project), key=lambda t: t["updated"], reverse=True)
        if others:
            print("This session has no reviewer yet. Reviewers for this project, newest first:")
            seen = set()
            for t in others:
                if t["thread"] not in seen:
                    seen.add(t["thread"])
                    print('- "%s" (last used %s, thread %s)' % (t["label"], t["updated"], t["thread"]))
            print("ASK: continue one of these (continue=<label>) or start a new one (new)?")
            return

    # Who reviews: an existing reviewer keeps its model; otherwise the other model, or a fresh copy of this one
    other, note = {"claude": "codex", "codex": "claude"}[host], (" · continued the reviewer of the earlier session %s (compacted, resumed or carried on; add `new` for a separate one)" % carried[:8] if carried and "continue" not in opts else "")
    wanted = opts.get("reviewer") or settings.get("reviewer", "auto")
    if mine:
        kind = mine.get("reviewer", "codex")
    elif wanted != "auto":
        kind = wanted
    elif signed_in(other, settings):
        kind = other
    else:
        kind, note = host, " · %s is not installed or signed in, so a fresh %s reviewed" % (other.title(), host.title())
    model = opts.get("model") or settings["%s_model" % kind]
    effort = opts.get("effort", settings["effort"])

    found = list(answers(rows))   # newest first
    text, files, cwd = found[0][:3] if found else last_response(rows)
    seen = found[0][3]
    earlier, dropped, missing = catch_up(found, (mine or {}).get("reviewed"))   # answers it has not seen since its last review
    skipped = 0
    if "latest" in args:   # only the latest: the unreviewed ones in between are skipped for good, and the footer says so
        skipped, earlier, dropped = len(earlier) + dropped, [], 0
    text, redacted = SECRET.subn("[secret removed]", text)   # the footer preview shows the filtered text too
    focus, more = SECRET.subn("[secret removed]", focus)
    redacted += more
    body = ""
    for n, (old, old_files, _, _) in enumerate(earlier, 1):
        old, more = SECRET.subn("[secret removed]", old)
        redacted += more
        body += "Earlier answer %d of %d, not reviewed yet:\n\n%s\n\n---\n\n" % (n, len(earlier), old)
        files = files + [f for f in old_files if f not in files]
    body += ("Latest answer:\n\n" if earlier else "") + text + ("\n\nFiles changed for this answer with the agent's edit tools (successful calls only; changes made"
                   " through shell commands are not listed):\n" + ("\n".join(files) or "(none)"))
    if focus:
        body += "\n\nThe developer's focus: " + focus

    # The reviewer's instructions, plus an optional file of writing rules (settings "style", e.g. a Claude skill)
    instructions = read("reviewer.md")
    style = os.path.expanduser(settings.get("style") or "")
    try:
        rules = re.sub(r"\A---\n.*?\n---\n", "", open(style).read(), flags=re.S).replace("$ARGUMENTS", "").strip()
        instructions += "\n\nWrite your whole reply by these writing rules, keeping the reply shape above:\n<writing-rules>\n" + rules + "\n</writing-rules>\n"
    except OSError:   # none set, missing or unreadable: review without it
        note += " · style file could not be read, so it was not used: " + settings["style"] if style else ""
    later = instructions + "\n\n" + read("followup.md") + "\n<stdin>\n" + body + "\n</stdin>\n"   # sent every time, so a changed shape or style reaches old reviewers too

    started = time.time()
    if kind == "codex":
        out = tempfile.NamedTemporaryFile(prefix="next-prompt-", suffix=".txt", delete=False).name
        common = ["--json", "--skip-git-repo-check", "--ignore-user-config",
                  "-m", model, "-c", "model_reasoning_effort=" + effort, "-o", out]
        if mine:   # resume reads its whole prompt from stdin ("-"); unlike a first run, it does not append piped text
            run = subprocess.run([settings["codex"], "exec", "resume", mine["thread"]] + common + ["-c", "sandbox_mode=read-only", "-"],
                                 input=later, capture_output=True, text=True, cwd=cwd)
        else:
            run = subprocess.run([settings["codex"], "exec"] + common + ["-s", "read-only", "-C", cwd, instructions],
                                 input=body, capture_output=True, text=True, cwd=cwd)
        events = [json.loads(l) for l in run.stdout.splitlines() if l.startswith("{")]
        thread = next((e["thread_id"] for e in events if e.get("type") == "thread.started"), mine and mine["thread"])
        usage = next((e["usage"] for e in reversed(events) if e.get("type") == "turn.completed"), {})
        with open(out) as f:
            reply = f.read().strip()
        os.remove(out)
        # Codex reports the reviewer conversation's running total; this review used the rise since the last saved total
        before = max((t.get("usage", {}) for t in threads.values() if t["thread"] == thread), key=lambda u: u.get("input_tokens", 0), default={})
        tokens, cached = (usage.get(k, 0) - before.get(k, 0) for k in ("input_tokens", "cached_input_tokens"))
        shown = "Codex %s %s" % (model, effort)
    else:   # Claude Code in print mode: no commands, no MCP, file tools only, the user's own settings and CLAUDE.md left out
        dirs = sorted({cwd} | {os.path.dirname(f) for f in files})
        env = dict(os.environ)
        env.pop("CLAUDE_CODE_SESSION_ID", None)   # this is a separate session, not the one being reviewed
        run = subprocess.run([settings.get("claude", "claude"), "-p", "--output-format", "json", "--model", model, "--restricted", "--strict-mcp-config"]
                             + [x for d in dirs for x in ("--add-dir", d)] + (["--resume", mine["thread"]] if mine else []) + ["--tools", "Read", "Grep", "Glob"],
                             input=later if mine else instructions + "\n<stdin>\n" + body + "\n</stdin>\n",
                             capture_output=True, text=True, cwd=HERE, env=env)   # always this folder, so the session can be resumed
        try:
            data = json.loads(run.stdout)
        except ValueError:
            data = {}
        reply, thread, usage = ("" if data.get("is_error") else data.get("result", "")).strip(), data.get("session_id"), data.get("usage", {})
        cached = usage.get("cache_read_input_tokens", 0)
        tokens = usage.get("input_tokens", 0) + cached + usage.get("cache_creation_input_tokens", 0)
        shown = "Claude %s" % model
    if run.returncode != 0 or not reply:
        sys.exit("next-prompt: the %s reviewer failed%s:\n" % (kind.title(), " (from Codex, run it outside the sandbox)" if host == "codex" else "")
                 + "\n".join((run.stderr or run.stdout).strip().splitlines()[-5:]))

    label = opts.get("label") or (mine or {}).get("label") or title or os.path.basename(cwd)
    save_thread(sid, {"thread": thread, "reviewer": kind, "label": label, "project": project,
                      "updated": time.strftime("%Y-%m-%d %H:%M"), "usage": usage, "reviewed": seen})
    print(reply)
    print('\n(Reviewer "%s" · %s · %ds · %s tokens, %s cached · thread %s)\n(Reviewed: %s%s)' % (
        label, shown, time.time() - started, tokens, cached, thread, ends(text),
        (" · plus %d earlier answer(s) not reviewed before" % len(earlier) if earlier else "")
        + (" · %d older answer(s) over the %d-character limit left out; they will not be sent later" % (dropped, CATCH_UP_CHARS) if dropped else "")
        + (" · the answer it reviewed last is not in this session's record, so only the latest was sent" if missing else "")
        + (" · latest only: %d earlier unreviewed answer(s) skipped; they will not be sent later" % skipped if skipped else "")
        + (" · %d secret(s) removed before sending" % redacted if redacted else "") + note))


if __name__ == "__main__":
    main()
