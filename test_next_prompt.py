"""Which reply next_prompt.py picks from a transcript. Run: python3 -m unittest test_next_prompt (in this folder)."""
import json, os, sys, tempfile, unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from next_prompt import catch_up, codex_rows, earlier_sessions, fingerprint, last_response

SCRIPT = "python3 -I ~/.claude/skills/next-prompt/next_prompt.py"
COMMAND = "<command-message>next-prompt</command-message>\n<command-name>/next-prompt</command-name>"


def human(text):
    return {"type": "user", "origin": {"kind": "human"}, "message": {"content": text}}


def claude(request, *blocks):
    return {"type": "assistant", "requestId": request, "cwd": "/work", "message": {"content": list(blocks)}}


def text(t):
    return {"type": "text", "text": t}


def tool(id, name, **given):
    return {"type": "tool_use", "id": id, "name": name, "input": given}


def result(id, error=False):
    return {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": id, "is_error": error}]}}


ANSWER = [human("build it"), claude("r1", text("ANSWER"), tool("e1", "Edit", file_path="/a")), result("e1"),
          claude("r2", tool("e2", "Write", file_path="/failed")), result("e2", error=True), claude("r3", text("done"))]


def pick(*turns):
    return last_response(ANSWER + [row for turn in turns for row in turn] + [human(COMMAND)])   # the last message is this run


class ReplySelection(unittest.TestCase):
    def test_answer_and_only_successful_edits(self):
        self.assertEqual(pick(), ("ANSWER\n\ndone", ["/a"], "/work"))

    def test_typed_command_with_a_call_before_the_script_is_skipped(self):
        turn = [human(COMMAND), claude("r4", tool("p", "update_plan")), claude("r5", tool("b", "Bash", command=SCRIPT)),
                claude("r6", text("the review"))]
        self.assertEqual(pick(turn)[0], "ANSWER\n\ndone")

    def test_skill_called_by_claude_is_skipped(self):
        turn = [human("a second look please"), claude("r4", tool("s", "Skill", skill="next-prompt")),
                claude("r5", tool("b", "Bash", command=SCRIPT)), claude("r6", text("the review"))]
        self.assertEqual(pick(turn)[0], "ANSWER\n\ndone")

    def test_picker_answer_or_retry_is_skipped(self):
        turn = [human("continue Random stuff"), claude("r4", tool("b", "Bash", command=SCRIPT + " continue=x")),
                claude("r5", text("the review"))]
        self.assertEqual(pick(turn)[0], "ANSWER\n\ndone")

    def test_work_turn_that_runs_the_script_later_is_picked(self):
        turn = [human("fix it"), claude("r4", tool("e3", "Edit", file_path="/b")), result("e3"),
                claude("r5", tool("b", "Bash", command=SCRIPT)), claude("r6", text("FIXED"))]
        self.assertEqual(pick(turn)[:2], ("FIXED", ["/b"]))

    def test_session_started_by_another_session(self):
        # Its first message is the handed-over task, and app notices mid-answer are not the user's messages.
        def app(t):
            return {"type": "user", "turnOrigin": "host_synthetic", "message": {"content": t}}
        rows = [app("Task (from the session that started this one): ..."), claude("r1", text("PART ONE")),
                app("The context window filled up while you were working, ..."), claude("r2", text("PART TWO")),
                human(COMMAND)]
        self.assertEqual(last_response(rows)[0], "PART ONE\n\nPART TWO")

    def test_codex_session(self):
        # Codex's own record: a work turn that patched a file, then this run (its skill file read first, the script still going).
        def rec(kind, **payload):
            return {"type": kind, "payload": payload}
        records = [rec("session_meta", id="s1", cwd="/work"), rec("event_msg", type="task_started"),
                   rec("response_item", type="message", role="user", content=[{"text": "add hello"}]),
                   rec("response_item", type="custom_tool_call", call_id="c1", input='tools.apply_patch("*** Begin Patch\\n*** Add File: hello.txt\\n+hi")'),
                   rec("response_item", type="custom_tool_call_output", call_id="c1", output="Script completed"),
                   rec("response_item", type="message", role="assistant", content=[{"text": "ADDED"}]),
                   rec("event_msg", type="task_started"), rec("response_item", type="message", role="user", content=[{"text": "$next-prompt"}]),
                   rec("response_item", type="custom_tool_call", call_id="c2", input="cat ~/.codex/skills/next-prompt/SKILL.md"),
                   rec("response_item", type="custom_tool_call", call_id="c3", input="python3 -I next_prompt.py")]
        self.assertEqual(last_response(codex_rows(records)), ("ADDED", ["/work/hello.txt"], "/work"))

    def test_earlier_sessions_after_compact_or_resume(self):
        # The app records where a session came from; a plain fork (C) keeps its own reviewer.
        def came_from(*pairs):
            return {"type": "derived-from", "sessions": [{"type": "claude_code_session", "id": i, "via": v} for i, v in pairs]}
        rows = [came_from(("A", "compact")), came_from(("A", "compact"), ("A", "fork"), ("B", "resume"), ("C", "fork"))]
        self.assertEqual(earlier_sessions(rows), ["B", "A"])
        self.assertEqual(earlier_sessions([human("hi")]), [])

    def test_a_fork_counts_only_when_the_earlier_session_stopped(self):
        # The desktop app can carry a conversation on as a fork: the copy keeps the earlier lines' ids.
        old = [dict(human("start"), uuid="u1", timestamp="2026-12-08T19:00:00Z"), dict(claude("r1", text("A")), uuid="u2", timestamp="2026-12-08T19:13:00Z")]
        def child(*own):
            return old + list(own) + [{"type": "derived-from", "sessions": [{"type": "claude_code_session", "id": "P", "via": "fork"}]}]
        home, keep = tempfile.mkdtemp(), os.environ.get("HOME")
        os.makedirs(home + "/.claude/projects/x"); os.environ["HOME"] = home
        try:
            def earlier(*parent_extra):
                with open(home + "/.claude/projects/x/P.jsonl", "w") as f:
                    f.write("".join(json.dumps(r) + "\n" for r in old + list(parent_extra)))
                return earlier_sessions(child(dict(human("/next-prompt"), uuid="u9", timestamp="2026-12-08T19:14:00Z")))
            self.assertEqual(earlier(), ["P"])   # the earlier session stopped at 19:13: same conversation
            self.assertEqual(earlier(dict(human("more"), uuid="u5", timestamp="2026-12-08T19:30:00Z")), [])   # it kept going
            task = {"type": "user", "turnOrigin": "host_synthetic", "uuid": "u8", "timestamp": "2026-12-08T19:14:00Z",
                    "message": {"content": "Task (from the session that started this one): ..."}}
            with open(home + "/.claude/projects/x/P.jsonl", "w") as f:   # the earlier session stopped, but the new one opens with a task
                f.write("".join(json.dumps(r) + "\n" for r in old))
            self.assertEqual(earlier_sessions(child(task)), [])   # started by another session for a new task: its own reviewer
        finally:
            os.environ["HOME"] = keep

    def test_catch_up_sends_the_answers_it_has_not_seen(self):
        found = [("D", [], "/w", "k4"), ("C", [], "/w", "k3"), ("B", [], "/w", "k2"), ("A", [], "/w", "k1")]   # newest first; A reviewed last
        self.assertEqual(catch_up(found, "k1"), ([found[2], found[1]], 0, False))
        self.assertEqual(catch_up(found, "k4"), ([], 0, False))                  # nothing new: the latest only
        self.assertEqual(catch_up(found, None), ([], 0, False))                  # a first review: the latest only
        self.assertEqual(catch_up(found, "gone"), ([], 0, True))                 # its last answer is not in this record
        self.assertEqual(catch_up(found, "k1", limit=1), ([found[1]], 1, False))  # too long: the oldest left out
        self.assertEqual(catch_up(found, fingerprint("A")), ([found[2], found[1]], 0, False))  # a mark saved before ids
        same = [("same", [], "/w", "k3"), ("same", [], "/w", "k2"), ("same", [], "/w", "k1")]  # identical text stays apart
        self.assertEqual(catch_up(same, "k1"), ([same[1]], 0, False))

    def test_work_turn_that_opens_by_reading_the_script_is_picked(self):
        turn = [human("what does it send?"), claude("r4", tool("b", "Bash", command="grep -n texts next_prompt.py")), claude("r5", text("ONLY TEXT"))]
        self.assertEqual(pick(turn)[0], "ONLY TEXT")

    def test_known_limit_work_turn_opening_with_the_script_is_skipped(self):
        # Only happens while Claude is testing next-prompt itself: its first move looks like a review run.
        turn = [human("test it"), claude("r4", tool("b", "Bash", command=SCRIPT)), claude("r5", text("TESTED"))]
        self.assertEqual(pick(turn)[0], "ANSWER\n\ndone")


if __name__ == "__main__":
    unittest.main()
