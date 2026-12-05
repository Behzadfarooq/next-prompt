"""next-prompt: send Claude's full last response to a Codex reviewer conversation kept per Claude session.

python3 -I next_prompt.py [new] [continue=<label or thread id>] [label=<name>] [model=<model>] [effort=<effort>] [focus words...]

The response is read from this session's transcript: the newest stretch of Claude's replies between two of
the user's messages that is not itself a /next-prompt run, so a picker answer or a retry still reviews the same
reply. Each Claude session maps to one Codex thread in threads.json; /compact keeps the session id, so the
reviewer carries on; a new session lists this project's reviewers to continue one.
"""
import fcntl, glob, json, os, re, subprocess, sys, tempfile, time

HERE = os.path.dirname(os.path.abspath(__file__))
THREADS = os.path.join(HERE, "threads.json")
OPTIONS = ("continue", "label", "model", "effort")
EDIT_TOOLS = ("Write", "Edit", "MultiEdit", "NotebookEdit")
# Well-known secret formats only; anything else in the reply is sent as written.
SECRET = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----"
                    r"|\b(?:sk-[A-Za-z0-9_-]{20,}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}"
                    r"|AKIA[0-9A-Z]{16}|xox[abpr]-[A-Za-z0-9-]{10,}|AIza[0-9A-Za-z_-]{35})", re.S)


def read(name):
    with open(os.path.join(HERE, name)) as f:
        return f.read()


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


def last_response(rows):
    marks = sorted({0} | {i for i, e in enumerate(rows) if human(e)})   # the session start counts too: one started by another session opens with a task, not a message from the user
    succeeded = {b.get("tool_use_id") for e in rows for b in blocks(e) if b.get("type") == "tool_result" and not b.get("is_error")}
    for start, end in reversed(list(zip(marks, marks[1:]))):   # the stretch after the newest message is this run
        span = [e for e in rows[start:end] if e.get("type") == "assistant" and not e.get("isSidechain")]
        parts = [b for e in span for b in blocks(e)]
        # Claude's first batch of tool calls in the stretch (parallel calls share a requestId)
        first = next((e for e in span if any(b.get("type") == "tool_use" for b in blocks(e))), None)
        batch = [b for e in span if first and e.get("requestId") == first.get("requestId") for b in blocks(e)] if first and first.get("requestId") else (blocks(first) if first else [])
        opener = str(rows[start].get("message", {}).get("content"))   # a typed /next-prompt is recorded with this tag
        if "<command-name>/next-prompt</command-name>" in opener or any(
                b.get("type") == "tool_use" and ("next_prompt.py" in str((b.get("input") or {}).get("command", ""))
                                              or str((b.get("input") or {}).get("skill", "")).endswith("next-prompt")) for b in batch):
            continue   # a review turn (a /next-prompt, the skill, a picker answer, a retry): the reply is further back
        texts = [b["text"] for b in parts if b.get("type") == "text" and b.get("text", "").strip()]
        if not texts:
            continue
        files = []
        for b in parts:
            path = (b.get("input") or {}).get("file_path")
            if b.get("type") == "tool_use" and b.get("name") in EDIT_TOOLS and b.get("id") in succeeded and path and path not in files:
                files.append(path)
        cwd = next((e["cwd"] for e in reversed(span) if e.get("cwd")), None) or os.path.expanduser("~")
        return "\n\n".join(texts), files, cwd
    sys.exit("next-prompt: there is no earlier Claude response in this session to review.")


def ends(text, n=8):
    words = text.split()
    return '"%s …" … "… %s"' % (" ".join(words[:n]), " ".join(words[-n:]))


def main():
    args = sys.argv[1:]
    opts = dict(a.split("=", 1) for a in args if a.split("=", 1)[0] in OPTIONS and "=" in a)
    focus = " ".join(a for a in args if a != "new" and not ("=" in a and a.split("=", 1)[0] in OPTIONS))
    settings = json.loads(read("settings.json"))
    model, effort = opts.get("model", settings["model"]), opts.get("effort", settings["effort"])

    sid = os.environ.get("CLAUDE_CODE_SESSION_ID") or sys.exit("next-prompt: no Claude session id in the environment.")
    found = glob.glob(os.path.expanduser("~/.claude/projects/*/%s.jsonl" % sid))
    if not found:
        sys.exit("next-prompt: this session's transcript was not found.")
    project = os.path.basename(os.path.dirname(found[0]))
    threads = load_threads()

    mine = None if "new" in args else threads.get(sid)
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
            print("This Claude session has no reviewer yet. Reviewers for this project, newest first:")
            seen = set()
            for t in others:
                if t["thread"] not in seen:
                    seen.add(t["thread"])
                    print('- "%s" (last used %s, thread %s)' % (t["label"], t["updated"], t["thread"]))
            print("ASK: continue one of these (continue=<label>) or start a new one (new)?")
            return

    rows = []
    with open(found[0]) as f:
        for line in f:
            try:
                rows.append(json.loads(line))
            except ValueError:
                pass
    text, files, cwd = last_response(rows)
    title = next((e["customTitle"] for e in reversed(rows) if e.get("type") == "custom-title"), "")
    text, redacted = SECRET.subn("[secret removed]", text)   # the footer preview shows the filtered text too
    focus, more = SECRET.subn("[secret removed]", focus)
    redacted += more
    body = text + ("\n\nFiles Claude changed for this answer with its file tools (successful calls only; changes made"
                   " through shell commands are not listed):\n" + ("\n".join(files) or "(none)"))
    if focus:
        body += "\n\nThe developer's focus: " + focus

    # The reviewer's instructions, plus an optional file of writing rules (settings "style", e.g. a Claude skill)
    instructions, note = read("reviewer.md"), ""
    style = os.path.expanduser(settings.get("style") or "")
    if style and os.path.isfile(style):
        rules = re.sub(r"\A---\n.*?\n---\n", "", open(style).read(), flags=re.S).replace("$ARGUMENTS", "").strip()
        instructions += "\n\nWrite your whole reply by these writing rules, keeping the reply shape above:\n<writing-rules>\n" + rules + "\n</writing-rules>\n"
    elif style:
        note = " · style file not found, so it was not used: " + settings["style"]

    out = tempfile.NamedTemporaryFile(prefix="next-prompt-", suffix=".txt", delete=False).name
    common = ["--json", "--skip-git-repo-check", "--ignore-user-config",
              "-m", model, "-c", "model_reasoning_effort=" + effort, "-o", out]
    if mine:   # resume reads its whole prompt from stdin ("-"); unlike a first run, it does not append piped text
        cmd = [settings["codex"], "exec", "resume", mine["thread"]] + common + ["-c", "sandbox_mode=read-only", "-"]
        body = instructions + "\n\n" + read("followup.md") + "\n<stdin>\n" + body + "\n</stdin>\n"   # sent every time, so a changed shape or style reaches old reviewers too
    else:
        cmd = [settings["codex"], "exec"] + common + ["-s", "read-only", "-C", cwd, instructions]
    started = time.time()
    run = subprocess.run(cmd, input=body, capture_output=True, text=True, cwd=cwd)
    events = [json.loads(l) for l in run.stdout.splitlines() if l.startswith("{")]
    thread = next((e["thread_id"] for e in events if e.get("type") == "thread.started"), mine and mine["thread"])
    usage = next((e["usage"] for e in reversed(events) if e.get("type") == "turn.completed"), {})
    if run.returncode != 0 or not os.path.getsize(out):
        os.remove(out)
        sys.exit("next-prompt: Codex failed:\n" + "\n".join(run.stderr.strip().splitlines()[-5:]))

    label = opts.get("label") or (mine or {}).get("label") or title or os.path.basename(cwd)
    # Codex reports the reviewer conversation's running total; this review used the rise since the last saved total
    before = max((t.get("usage", {}) for t in threads.values() if t["thread"] == thread), key=lambda u: u.get("input_tokens", 0), default={})
    used = lambda k: usage.get(k, 0) - before.get(k, 0)
    save_thread(sid, {"thread": thread, "label": label, "project": project, "updated": time.strftime("%Y-%m-%d %H:%M"), "usage": usage})
    with open(out) as f:
        print(f.read().strip())
    os.remove(out)
    print('\n(Reviewer "%s" · %s %s · %ds · %s tokens, %s cached · thread %s)\n(Reviewed: %s%s)' % (
        label, model, effort, time.time() - started, used("input_tokens"), used("cached_input_tokens"),
        thread, ends(text), (" · %d secret(s) removed before sending" % redacted if redacted else "") + note))


if __name__ == "__main__":
    main()
