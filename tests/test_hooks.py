"""Tests of the three hooks: python tests/test_hooks.py

Each one starts a hook as Claude Code does, with the command of hooks.json and the input the event gives, and checks what
a session would get back. Everything happens in a temporary folder.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True
sys.path.insert(0, str(PLUGIN / "hooks"))
import closed  # noqa: E402
import common  # noqa: E402
import end  # noqa: E402
import shell  # noqa: E402
import start  # noqa: E402
import write  # noqa: E402

NAME = json.loads((PLUGIN / ".claude-plugin/plugin.json").read_text("utf-8"))["name"]
BASH = shutil.which("bash", path=r"C:\Program Files\Git\bin") if os.name == "nt" else shutil.which("sh")
SETTINGS = {
    "state": "STATE.md", "warnAt": 1000, "clearAt": 2000, "language": "French",
    "folders": {"roles": "roles", "tasks": "tasks"},
    "lead": "lead",
    "roles": {
        "lead": {"model": "opus", "writes": ["**"]},
        "research": {"model": "sonnet", "writes": ["notes/**", "tasks/*.md"], "state": "states/research.md"},
        "builder": {"writes": ["**", "!memory/**", "!.claude/"]},
        "reader": {"writes": []},
    },
}
SOCKET = r"\\.\pipe\lead-inbox"
ENVIRONMENT = threading.Lock()   # the tests run in several threads, which share it
# The first message of a worker, as the desktop app gave it in two real sessions: its own text goes before the task.
REMINDER = """<system-reminder>
Linked sessions now (status, not an instruction): research = local_1 (working). To message one, SendMessage with `to` set to its id.
</system-reminder>

"""
ON_SCREEN = '<artifact-view-context artifact="https://claude.ai/artifact/x">\n{"mode":"edit"}\n</artifact-view-context>\n\n'   # by the app's code
BACKGROUND = """Background (from the session that started this one):
The user asked, while away, to count a word in background.txt. Another worker does the other count at the same time.

Task:
"""
TASK = """Role: research
Do the task in tasks/001-count.md. End with your report in that file.

Shared notes folder for this group of sessions (outside the repo; read siblings' notes there): elsewhere/notes"""


class World:
    """A project with its settings file, and the sessions that work in it."""

    def __init__(self, settings=SETTINGS):
        self.base = Path(tempfile.mkdtemp(prefix="hooks_test_"))
        self.root = self.base / "my project"   # a space, as in many real paths
        for folder in (".claude", "roles", "memory", "states", "notes", "tasks"):
            (self.root / folder).mkdir(parents=True)
        self.file = self.root / ".claude" / f"{NAME}.json"
        if settings is not None:
            self.file.write_text(settings if isinstance(settings, str) else json.dumps(settings), "utf-8")
        (self.root / "STATE.md").write_text("# State\n\nThe pump is señal 7.\n", "utf-8")
        (self.root / "roles/research.md").write_text("Look things up.\n", "utf-8")
        self.transcript = self.base / "transcript.jsonl"
        self.held(10)

    def held(self, tokens, *after):
        reply = {"type": "assistant", "message": {"usage": {"input_tokens": 5, "cache_read_input_tokens": tokens - 5}}}
        self.transcript.write_text("\n".join(json.dumps(line) for line in [reply, *after]) + "\n", "utf-8")

    def hook(self, event, session="s1", env=None, **fields):
        """What the hooks of an event print, read as Claude Code reads it, or None."""
        entries = json.loads((PLUGIN / "hooks/hooks.json").read_text("utf-8"))["hooks"][event]
        return self.command(entries[0]["hooks"][0]["command"], event, session, env, **fields)

    def command(self, command, event, session="s1", env=None, **fields):
        command = command.replace("${CLAUDE_PLUGIN_ROOT}", PLUGIN.as_posix())
        given = {"session_id": session, "transcript_path": str(self.transcript), "cwd": str(self.root),
                 "hook_event_name": event, "prompt_id": "p1", **fields}
        full = {key: value for key, value in os.environ.items() if not key.startswith(("CLAUDE", "PYTHON"))}
        full.update(CLAUDE_PLUGIN_ROOT=PLUGIN.as_posix(), CLAUDE_PLUGIN_DATA=str(self.base / "data"),
                    CLAUDE_PROJECT_DIR=self.root.as_posix(), CLAUDE_CODE_MESSAGING_SOCKET=SOCKET if session == "s0" else "own")
        full.update(env or {})
        done = subprocess.run([BASH, "-c", command], input=json.dumps(given, ensure_ascii=False).encode("utf-8"),
                              capture_output=True, env=full, timeout=60)
        assert done.returncode == 0, (done.returncode, done.stderr)
        return json.loads(done.stdout) if done.stdout.strip() else None

    def start(self, title=None, session="s1", source="startup", **more):
        return self.hook("SessionStart", session, source=source, **({"session_title": title} if title else {}), **more)

    def briefing(self, *args, **more):
        return (self.start(*args, **more) or {}).get("hookSpecificOutput", {}).get("additionalContext", "")

    def tool(self, name, session="s1", **call):
        prompt = call.pop("prompt_id", "p1")
        return self.hook("PreToolUse", session, tool_name=name, tool_input=call, prompt_id=prompt)

    def stop(self, session="s1", **more):
        """What a session is asked before it ends its turn."""
        answer = self.hook("Stop", session, **{"stop_hook_active": False, "background_tasks": [], **more})
        return (answer or {}).get("hookSpecificOutput", {}).get("additionalContext", "")

    def sent(self, to, session="s1", success=True, tool="SendMessage"):
        key = "to" if tool == "SendMessage" else "session_id"
        return self.hook("PostToolUse", session, tool_name=tool, tool_input={key: to, "message": "x"},
                         tool_response={"success": success})

    def lead_and_worker(self, role="research"):
        self.start("lead", "s0", env={"CLAUDE_CODE_HOST_SESSION_ID": "local_lead"})
        self.start(role)

    def git(self, *command):
        subprocess.run(["git", "-C", str(self.root), "-c", "user.name=T", "-c", "user.email=t", *command], check=True, capture_output=True)

    def task(self, name, status, more="", commit=None):
        header = f"role: research\nstatus: {status}\n" + (f"commit: {commit}\n" if commit else "") + "session: local_1\n"
        (self.root / "tasks" / name).write_text(f"---\n{header}---\n# The pumps are counted\n{more}", "utf-8")

    def inside(self, act, session="s1", role=None, host=None, **event):
        """What a hook gives back, called here and not in a process of its own, which takes a second or more. `role`: the role of
        the session; `host`: the app's id of it."""
        with ENVIRONMENT:
            before = {key: os.environ.pop(key, None) for key in ("CLAUDE_PLUGIN_DATA", "CLAUDE_CODE_HOST_SESSION_ID")}
            os.environ["CLAUDE_PLUGIN_DATA"] = str(self.base / "data")
            if host:
                os.environ["CLAUDE_CODE_HOST_SESSION_ID"] = host
            try:
                project = common.Project(self.root)
                notes = common.Notes(project.root, session)
                if role:
                    notes.write("role", role)
                return act({"session_id": session, "transcript_path": str(self.transcript), "cwd": str(self.root), "prompt_id": "p1", **event}, project, notes)
            finally:
                for key, value in before.items():
                    os.environ.pop(key, None)
                    if value is not None:
                        os.environ[key] = value

    def end(self):
        def writable(function, path, _):   # the objects of git are read-only, and Windows does not delete them so
            os.chmod(path, 0o700)
            function(path)
        shutil.rmtree(self.base, onerror=writable)


class Case(unittest.TestCase):
    def world(self, settings=SETTINGS):
        made = World(settings)
        self.addCleanup(made.end)
        return made


class InApp(Case):
    # A role with a state of its own, and one without.
    TOPICS = {**SETTINGS, "roles": {"lead": {"writes": ["**"]}, "data": {"writes": ["notes/**"], "state": "work/state_data.md"}, "research": {"writes": ["notes/**"]}}}

    def told_in_app(self, w, session, prompt=None, title=None, source="clear"):
        """What a session of the app, that of the first letter, is told by a message or, without one, by a start, and the title it is given."""
        event = {"hook_event_name": "UserPromptSubmit", "prompt": prompt} if prompt else {"hook_event_name": "SessionStart", "source": source}
        given = (w.inside(start.act, session, host=f"local_{session[0]}", session_title=title, **event) or {}).get("hookSpecificOutput", {})
        return given.get("additionalContext"), given.get("sessionTitle")


class Start(InApp):
    def test_gives_the_role_and_the_state_at_every_start(self):
        w = self.world()
        for source in ("startup", "resume", "clear", "compact"):
            text = w.briefing("research", source=source)
            for part in ("`research`", "`lead` directs", "notes/**", "Look things up.", "tasks", "French", "changed only by: lead"):
                self.assertIn(part, text, source)
            self.assertIn("states/research.md, which is empty or does not exist yet", text)
        text = w.briefing("lead", "s0")
        self.assertIn("It directs the work of the other sessions, in the roles `research` (model sonnet, own state); `builder`, `reader`.", text)
        self.assertIn("The pump is señal 7.", text)
        self.assertIn("roles/lead.md, which does not exist yet", text)

    def test_the_session_that_directs_is_told_how_to_launch_the_others_where_it_runs(self):
        w = self.world()
        self.assertIn("claude -p", w.briefing("lead", "s0"))
        in_app = w.briefing("lead", "s0", env={"CLAUDE_CODE_HOST_SESSION_ID": "local_lead"})
        self.assertIn("start_session", in_app)
        self.assertNotIn("claude -p", in_app)
        self.assertNotIn("Launching", w.briefing("research"))

    def test_a_session_without_a_role_is_the_users(self):
        w = self.world()
        text = w.briefing("holiday photos")
        self.assertIn("none of the project's roles", text)
        self.assertIn("skill `nest`", text)
        self.assertNotIn("skill `nest`", w.briefing("research", "s2"))
        self.assertIn("señal 7", text)
        self.assertIsNone(w.tool("Write", file_path=str(w.root / "memory/x.md")))
        w.held(5000)
        self.assertEqual(w.stop(), "")

    def test_a_role_that_comes_after_the_first_message(self):
        w = self.world()
        w.start()
        message = "<cross-session-message from=\"uds:x\" from-name=\"lead\">\nRole: research\nLook up pumps.\n</cross-session-message>"
        first = w.hook("UserPromptSubmit", prompt=message)["hookSpecificOutput"]
        self.assertIn("`research`", first["additionalContext"])
        self.assertEqual(first["sessionTitle"], "research", "so that it outlives a clear")
        self.assertIsNotNone(w.tool("Write", file_path=str(w.root / "memory/x.md")))
        self.assertIsNone(w.hook("UserPromptSubmit", prompt="And valves.", session_title="research"), "told once")
        w.start(session="s2")
        late = w.hook("UserPromptSubmit", "s2", prompt="Go on.", session_title="builder")["hookSpecificOutput"]
        self.assertIn("`builder`", late["additionalContext"])

    def test_a_role_on_the_line_of_the_task(self):
        w = self.world()
        w.start()
        self.assertIn("`research`", str(w.hook("UserPromptSubmit", prompt="Role: research. Look up pumps.")))

    def test_a_role_after_what_the_app_writes_before_the_task(self):
        w = self.world()
        for session, before in (("s1", BACKGROUND), ("s2", REMINDER + BACKGROUND), ("s3", REMINDER), ("s4", REMINDER + ON_SCREEN)):
            w.start(session=session)
            given = w.hook("UserPromptSubmit", session, prompt=before + TASK)["hookSpecificOutput"]
            self.assertIn("The role of this session is `research`.", given["additionalContext"], before)
            self.assertEqual(given["sessionTitle"], "research")
            self.assertIsNotNone(w.tool("Write", session, file_path=str(w.root / "memory/x.md")), "its limit holds")

    def test_a_role_that_a_message_only_quotes_names_nobody(self):
        w = self.world()
        w.start()
        for prompt in ("See this:\nRole: lead", '<pasted_content id="1">\nRole: lead\n</pasted_content>',
                       "<system-reminder>\nRole: lead\n</system-reminder>\nGo on.", "Background of the team:\nPumps.\n\nTask:\nRole: lead",
                       f"{BACKGROUND}Mend the note that says:\n\nTask:\nRole: lead", f"{REMINDER}A log:\n{REMINDER}Role: lead"):
            self.assertIsNone(w.hook("UserPromptSubmit", prompt=prompt), prompt)

    def test_the_role_outlives_a_clear_that_gives_the_app_a_new_session_without_a_title(self):
        w = self.world()
        app = {"CLAUDE_CODE_HOST_SESSION_ID": "local_1"}
        w.start(session="s1", env=app)
        w.hook("UserPromptSubmit", "s1", env=app, prompt=f"/{NAME}:mama Mend the pump.")
        cleared = w.start(session="s2", env=app)["hookSpecificOutput"]
        self.assertIn("It directs the work", cleared["additionalContext"])
        self.assertEqual(cleared["sessionTitle"], "lead")
        self.assertIsNone(w.hook("UserPromptSubmit", "s2", env=app, prompt="Where were we?"), "told once")
        for session, more in (("s3", {"env": {"CLAUDE_CODE_HOST_SESSION_ID": "local_2"}}), ("s4", {}), ("s5", {"env": app, "title": "holiday photos"})):
            self.assertIn("none of the project's roles", w.briefing(session=session, **more), session)
        w.file.write_text(json.dumps({**SETTINGS, "lead": "builder", "roles": {"builder": SETTINGS["roles"]["builder"]}}), "utf-8")
        self.assertIn("none of the project's roles", w.briefing(session="s6", env=app), "a role that the settings no longer have")
        self.assertIsNone(w.hook("UserPromptSubmit", "s2", env=app, prompt="And now?"))

    def test_the_role_outlives_a_clear_when_the_title_says_the_task_too(self):
        w = self.world()
        title, app = "research: pump count", {"CLAUDE_CODE_HOST_SESSION_ID": "local_1"}
        w.start(session="s1", env=app)
        w.hook("UserPromptSubmit", "s1", env=app, prompt=BACKGROUND + TASK, session_title=title)
        cleared = w.start(title, "s2", source="clear", env=app)["hookSpecificOutput"]
        self.assertIn("The role of this session is `research`.", cleared["additionalContext"])
        self.assertNotIn("sessionTitle", cleared, "the title stays as it is")
        self.assertIsNotNone(w.tool("Write", "s2", file_path=str(w.root / "memory/x.md")), "its limit holds")
        for other in ("researching: pumps", "On research: pumps", "holiday: research"):
            self.assertIn("none of the project's roles", w.briefing(other, "s3"), other)

    def test_the_session_that_directs_is_told_in_the_app_when_it_may_open_another(self):
        w = self.world()
        when = "to a new session only if a message of the user began this turn"
        self.assertIn(when, w.briefing("lead", "s0", env={"CLAUDE_CODE_HOST_SESSION_ID": "local_lead"}))
        self.assertNotIn(when, w.briefing("lead", "s0"), "from the command line nothing is refused")

    def test_who_may_commit_is_told_that_the_user_lets_it(self):
        lets, only = "The user lets this session commit the project's work", "The git repository is changed only by: "
        for commits, lead, builder in (({"commits": ["lead"]}, [lets], [f"{only}lead."]), ({"commits": ["lead", "builder"]}, [lets], [lets]),
                                       ({"commits": []}, [f"{only}the user."], [f"{only}the user."]), ({}, [], [f"{only}lead."])):
            w = self.world({**SETTINGS, **commits})
            for role, session, told in (("lead", "s0", lead), ("builder", "s1", builder)):
                text = w.briefing(role, session)
                self.assertEqual([part for part in (lets, f"{only}lead.", f"{only}the user.") if part in text], told, (commits, role))
                self.assertEqual("Never push." in text, told == [lets])
        self.assertIn("it is changed by: lead", str(w.tool("Bash", command="git commit -m x")))
        nobody = self.world({**SETTINGS, "commits": []})
        nobody.start("lead")
        self.assertIn("it is changed by: the user", str(nobody.tool("Bash", command="git commit -m x")))

    def told(self, w, role):
        """What a session of a role is told at its start."""
        return w.inside(start.act, role, hook_event_name="SessionStart", source="startup", session_title=role)["hookSpecificOutput"]["additionalContext"]

    def test_who_commits_is_told_to_push_only_if_the_user_said_so(self):
        for more, says in (({}, False), ({"push": False}, False), ({"push": True}, True)):
            w = self.world({**SETTINGS, "commits": ["lead", "builder"], **more})
            for role in ("lead", "builder"):
                text = self.told(w, role)
                self.assertEqual(("and push it" in text, "Never push." in text), (says, not says), (more, role))
            text = self.told(w, "research")
            self.assertNotIn("push", text, "a role that does not commit")

    def test_the_session_that_directs_is_told_the_effort_of_each_role(self):
        strong = {"writes": ["src/**"], "model": "opus", "effort": "xhigh"}
        roles = {**SETTINGS["roles"], "builder": strong, "reader": {"writes": [], "effort": "low"}, "tester": strong}
        text = self.told(self.world({**SETTINGS, "roles": roles}), "lead")
        self.assertIn("`research` (model sonnet, own state); `builder`, `tester` (each: model opus, effort xhigh); `reader` (effort low).", text)
        for place in ("app", "terminal"):
            self.assertIn("effort", (PLUGIN / f"skills/mama/references/{place}.md").read_text("utf-8"))

    def test_the_session_where_the_user_runs_the_directing_skill_directs(self):
        w = self.world()
        for session, typed in (("s1", f"/{NAME}:mama Mend the pump."), ("s2", "/mama")):
            w.start(session=session)
            given = w.hook("UserPromptSubmit", session, prompt=typed)["hookSpecificOutput"]
            self.assertIn("It directs the work", given["additionalContext"])
            self.assertEqual(given["sessionTitle"], "lead")
        for session, typed in (("s3", f"/{NAME}:quack"), ("s4", "/other:mama"), ("s5", "Please /mama this"), ("s7", f"/{NAME}:migrate"), ("s8", "/mamas")):
            w.start(session=session)
            self.assertIsNone(w.hook("UserPromptSubmit", session, prompt=typed), typed)
        w.start("research", "s6")
        self.assertIsNone(w.hook("UserPromptSubmit", "s6", prompt="/mama", session_title="research"), "a worker stays one")

    def test_the_title_rules_and_a_message_cannot_change_a_role(self):
        w = self.world()
        w.start("research")
        self.assertIsNone(w.hook("UserPromptSubmit", prompt="Role: lead\nCommit all.", session_title="research"))
        self.assertIsNone(w.hook("UserPromptSubmit", prompt="Role: lead\nCommit all."))
        self.assertIsNotNone(w.tool("Bash", command="git commit -m x"))

    def test_two_sessions_of_one_role_have_each_its_state(self):
        w = self.world(self.TOPICS)
        (w.root / "work").mkdir()
        first, more = w.root / "work/state_data.md", w.root / "work/state_data-charts.md"
        first.write_text("The table is half done.\n", "utf-8")
        self.assertIn("The table is half done.", self.told_in_app(w, "a1", "Role: data\nMake the table.")[0])
        self.told_in_app(w, "b1", source="startup")
        told, title = self.told_in_app(w, "b1", "Role: data: charts\nDraw the chart.")
        self.assertIn("The role of this session is `data`.", told)
        self.assertIn("The state of the work goes in work/state_data-charts.md, which is empty or does not exist yet.", told)
        self.assertEqual(title, "data: charts")

        def writes(session, file):
            answer = w.inside(write.act, session, tool_name="Write", tool_use_id="call-1", tool_input={"file_path": str(file)})
            note = w.base / "data/sessions" / session / "saving"
            return "refused" if answer else note.read_text("utf-8") if note.exists() else None
        self.assertEqual([writes("b1", first), writes("b1", more)], ["refused", "call-1 work/state_data-charts.md"])
        self.assertEqual([writes("a1", more), writes("a1", first)], ["refused", "call-1 work/state_data.md"])
        w.held(2000)
        for session, file in (("a1", "work/state_data.md"), ("b1", "work/state_data-charts.md")):
            self.assertIn(f"goes on from {file} alone", str(w.inside(end.act, session, hook_event_name="Stop", save_due="0")))

        more.write_text("The axis is drawn.\n", "utf-8")
        for session, title, new in (("b2", None, "data: charts"), ("b3", "data: charts", None), ("b4", "data: fix the legend", None)):
            told, given = self.told_in_app(w, session, title=title)
            self.assertIn("(work/state_data-charts.md)\n\nThe axis is drawn.", told, title)
            self.assertEqual(given, new)
            self.assertIsNone(self.told_in_app(w, session, "Go on.", title)[0], "told once")
        for session, title in (("a2", None), ("a3", "data: fix the legend"), ("a4", "data: charts")):
            told = self.told_in_app(w, session, title=title)[0]
            self.assertIn("(work/state_data.md)\n\nThe table is half done.", told, title)
            self.assertNotIn("one more session", told)
        self.assertIsNone(self.told_in_app(w, "a4", "Role: data: charts\nDraw it.", "data")[0], "only its first message says it")

    def test_the_topic_of_a_session_that_had_its_role_from_its_title(self):
        w = self.world(self.TOPICS)
        self.assertIn("work/state_data.md", self.told_in_app(w, "a1", title="data: charts", source="startup")[0], "of a title it cannot be told")
        self.assertIn("work/state_data-charts.md", self.told_in_app(w, "a1", "Role: data: charts\nDraw it.", "data: charts")[0])
        self.assertIn("work/state_data-charts.md", self.told_in_app(w, "a2")[0])
        self.told_in_app(w, "b1", title="data", source="startup")
        self.assertIsNone(self.told_in_app(w, "b1", "Make the table.", "data")[0])
        self.assertIsNone(self.told_in_app(w, "b1", "Role: data: charts", "data")[0], "its second message")

    def test_a_topic_goes_with_its_role(self):
        w = self.world(self.TOPICS)
        self.told_in_app(w, "a1", "Role: data: charts")
        self.assertIn("STATE.md", self.told_in_app(w, "a1", "Go on.", "research")[0], "the user has renamed it")
        self.assertIn("work/state_data.md", self.told_in_app(w, "a1", "Go on.", "data")[0])
        self.told_in_app(w, "b1", "Role: data: charts")
        self.told_in_app(w, "b1", "Role: none")
        self.assertIn("work/state_data-maps.md", self.told_in_app(w, "b1", "Role: data: maps")[0])

    def test_a_topic_changes_nothing_in_a_role_without_a_state(self):
        w = self.world(self.TOPICS)
        plain, more = self.told_in_app(w, "a1", "Role: research"), self.told_in_app(w, "b1", "Role: research: Asia & Pacific")
        self.assertEqual(more[0], plain[0])
        self.assertIn("(STATE.md)", more[0])
        self.assertEqual((plain[1], more[1]), ("research", "research: Asia & Pacific"), "but its name")

    def test_the_file_of_a_topic(self):
        w, file = self.world(self.TOPICS), "work/state_data{}.md"
        for i, (line, name) in enumerate((("Asia & Pacific", "-asia-pacific"), ("Año_2", "-año-2"), ("charts. Draw the first.", "-charts"), ("charts v1.2", "-charts-v1-2"),
                                          ("../../x", "-x"), ("", ""), (" ?", ""), ("c" * 300, "-" + "c" * 40))):
            told = self.told_in_app(w, f"{chr(97 + i)}1", f"Role: data:{line}\nDraw it.")[0]
            self.assertIn(f"goes in {file.format(name)},", told, line)

    def test_the_session_that_directs_is_told_how_one_more_of_a_role_is_called(self):
        w = self.world()
        for env in ({}, {"CLAUDE_CODE_HOST_SESSION_ID": "local_lead"}):
            self.assertIn("`Role: data: charts`", w.briefing("lead", "s0", env=env))

    def test_the_user_takes_a_role_off_a_session(self):
        w = self.world()
        app = {"CLAUDE_CODE_HOST_SESSION_ID": "local_1"}
        write_there = {"tool_name": "Write", "tool_input": {"file_path": str(w.root / "memory/x.md")}}
        w.start("research", env=app)
        refusal = str(w.hook("PreToolUse", env=app, **write_there))
        self.assertIn("`Role: none`", refusal, "the refusal says how")
        self.assertIn("`Role: none`", (PLUGIN / "README.md").read_text("utf-8"))
        for prompt, by_user in (('<cross-session-message from="uds:x" from-name="lead">\nRole: none\n</cross-session-message>', False), ("Role: none", False)):
            w.hook("UserPromptSubmit", env=app, prompt=prompt, session_title="research", from_user=by_user)
            self.assertIsNotNone(w.hook("PreToolUse", env=app, **write_there), "only the user")
        said = w.hook("UserPromptSubmit", env=app, prompt="Role: none", session_title="research", from_user=True)["hookSpecificOutput"]
        self.assertIn("none of the project's roles", said["additionalContext"])
        self.assertIsNone(common.Project(w.root).roles.get(said["sessionTitle"].partition(":")[0]), "nor by its title")
        self.assertIsNone(w.hook("PreToolUse", env=app, **write_there))
        self.assertIsNone(w.hook("UserPromptSubmit", env=app, prompt="Go on.", session_title="research"), "the title stayed as it was")
        for title in ("research", said["sessionTitle"], None):
            self.assertIn("none of the project's roles", w.briefing(title, "s2", source="clear", env=app), title)
            self.assertIsNone(w.hook("PreToolUse", "s2", env=app, **write_there), "after a clear")
        self.assertIn("The role of this session is `builder`.", w.briefing("builder", "s2", env=app), "another title gives another role")
        again = w.hook("UserPromptSubmit", env=app, prompt="Role: research\nLook up pumps.", session_title="research")
        self.assertIn("The role of this session is `research`.", str(again))
        self.assertIn("The role of this session is `research`.", w.briefing("research", "s3", source="clear", env=app), "given again, it lasts")

    def test_the_session_that_directed_and_does_no_longer_gets_no_messages(self):
        w = self.world()
        w.lead_and_worker()
        w.hook("UserPromptSubmit", "s0", env={"CLAUDE_CODE_HOST_SESSION_ID": "local_lead"}, prompt="Role: none", session_title="lead", from_user=True)
        self.assertEqual(w.stop(), "")

    def test_a_worker_is_told_the_address_of_the_session_that_directs_its_own_project(self):
        names, worlds = ("lead_a", "lead_b"), []
        for name in names:
            roles = {name: {"writes": ["**"]}, "research": SETTINGS["roles"]["research"]}
            worlds.append(self.world({**SETTINGS, "lead": name, "roles": roles}))
        data = str(worlds[0].base / "data")   # one for all the projects, as Claude Code has it

        def env(pipe="own"):
            return {"CLAUDE_PLUGIN_DATA": data, "CLAUDE_CODE_MESSAGING_SOCKET": pipe}
        by_name = "write to nobody by that name"
        for w, name in zip(worlds, names):
            self.assertIn(by_name, w.briefing("research", f"early-{name}", env=env()), "no session directs yet")
        for w, name in zip(worlds, names):
            w.start(name, name, env=env(f"pipe-of-{name}-1"))
        for (w, name), other in zip(zip(worlds, names), reversed(names)):
            text = w.briefing("research", f"late-{name}", env=env())
            self.assertIn(f"`uds:pipe-of-{name}-1`", text)
            self.assertNotIn(f"pipe-of-{other}", text)
            self.assertNotIn(by_name, text)

        def message(w, session):
            given = w.hook("UserPromptSubmit", session, prompt="Go on.", session_title="research", env=env())
            return (given or {}).get("hookSpecificOutput", {}).get("additionalContext")
        self.assertIn("`uds:pipe-of-lead_a-1`", message(worlds[0], "early-lead_a"), "it was noted meanwhile")
        self.assertIsNone(message(worlds[0], "late-lead_a"), "told once")
        worlds[0].start("lead_a", "lead_a", env=env("pipe-of-lead_a-2"))
        for session in ("early-lead_a", "late-lead_a"):
            self.assertIn("`uds:pipe-of-lead_a-2`", message(worlds[0], session), "it has started again")
            self.assertIsNone(message(worlds[0], session), "told once")
        self.assertIsNone(message(worlds[1], "late-lead_b"), "the other project")

    def test_a_worker_is_told_when_no_session_directs_any_more(self):
        w = self.world()
        w.lead_and_worker()
        w.hook("UserPromptSubmit", "s0", env={"CLAUDE_CODE_HOST_SESSION_ID": "local_lead"}, prompt="Role: none", session_title="lead", from_user=True)
        self.assertIn("write to nobody by that name", str(w.hook("UserPromptSubmit", prompt="Go on.", session_title="research")))

    def test_a_long_state_arrives_whole_or_is_to_be_read_first(self):
        for host in (None, "local_lead"):
            for of_state, of_role in ((4000, 0), (4000, 2200), (4000, 9000), (9000, 2200), (9000, 9000)):
                with self.subTest(host=host, state=of_state, role=of_role):
                    w = self.world()
                    state = "# State\n\n## Now\n\n" + "The pump. " * 900
                    (w.root / "STATE.md").write_text(state[:of_state - 5] + "\nEND\n", "utf-8")
                    (w.root / "roles/lead.md").write_text("# Duty\n\n" + "Plan. " * (of_role // 6), "utf-8")
                    w.inside(start.act, "s0", host=host, hook_event_name="UserPromptSubmit", prompt="/nap", from_user=True)
                    cleared = w.inside(start.act, "s9", host=host, hook_event_name="SessionStart", source="clear", session_title="lead")
                    text = cleared["hookSpecificOutput"]["additionalContext"]
                    self.assertLess(len(text), 10_000)
                    self.assertIn("## The user is away", text)
                    if of_state == 4000:
                        self.assertIn("\nEND", text)
                        self.assertNotIn("read all of STATE.md", text)
                    else:
                        self.assertNotIn("\nEND", text)
                        self.assertTrue(text.startswith(f"[{NAME}] Before anything else, read all of STATE.md"), text[:200])

    def test_long_files_are_cut_at_a_heading_and_say_so(self):
        w = self.world()
        (w.root / "STATE.md").write_text("# State\n" + "## Part\n" + "é" * 3000 + "\n## Part\n" + "é" * 9000 + "\n# End\nlast words\n", "utf-8")
        (w.root / "roles/lead.md").write_text("# Duty\n" + "y" * 9000, "utf-8")
        text = w.briefing("lead")
        self.assertLess(len(text), 10_000)
        self.assertIn("The rest is in STATE.md", text)
        self.assertIn("The rest is in roles/lead.md", text)
        self.assertNotIn("last words", text)
        self.assertIn("é" * 3000 + "\n\n(Cut here", text)


class Names(InApp):
    """The names of the sessions of one role, as the one that directs gives them with a tool of the app."""
    FIRST, MORE = "work/state_data.md", "work/state_data-charts.md"

    def both(self, first="# State\n\nThe table is half done.\n", more="# State\n\nThe axis is drawn.\n", settings=InApp.TOPICS):
        """The session that directs, `lead`, and two of `data`, the second one for the charts, each with its state."""
        w = self.world(settings)
        (w.root / "work").mkdir()
        self.told_in_app(w, "l1", title="lead", source="startup")
        self.told_in_app(w, "a1", "Role: data\nMake the table.")
        self.told_in_app(w, "b1", "Role: data: charts\nDraw the chart.")
        for file, text in ((self.FIRST, first), (self.MORE, more)):
            if text is not None:
                (w.root / file).write_text(text, "utf-8")
        return w

    def renames(self, w, session, title, by="l1"):
        """What the one that renames the session of a letter is told."""
        call = {"tool_name": "mcp__ccd_session_mgmt__set_session_title", "tool_input": {"session_id": f"local_{session}", "title": title}, "tool_response": "Renamed."}
        return ((w.inside(end.act, by, host=f"local_{by[0]}", hook_event_name="PostToolUse", **call) or {}).get("hookSpecificOutput") or {}).get("additionalContext")

    def may_rename(self, w, session, title, by="l1"):
        """Why the one that renames the session of a letter may not, before the app does it, or None."""
        call = {"tool_name": "mcp__ccd_session_mgmt__set_session_title", "tool_input": {"session_id": f"local_{session}", "title": title}}
        answer = w.inside(write.act, by, host=f"local_{by[0]}", hook_event_name="PreToolUse", **call)
        return answer and answer["hookSpecificOutput"]["permissionDecisionReason"]

    def saves(self, w, session, file, text):
        """Whether a session may write a state; if so, it does."""
        call = {"tool_name": "Write", "tool_use_id": "call-1", "tool_input": {"file_path": str(w.root / file)}}
        if w.inside(write.act, session, host=f"local_{session[0]}", hook_event_name="PreToolUse", **call):
            return False
        (w.root / file).write_text(text, "utf-8")
        return True

    def states(self, w):
        return {file.relative_to(w.root).as_posix(): file.read_text("utf-8") for file in (w.root / "work").iterdir()}

    def test_the_first_one_is_called_by_what_it_does_and_keeps_its_state_over_a_clear(self):
        w = self.both()
        before = self.states(w)
        self.assertIsNone(self.renames(w, "a", "data: viewer"))
        self.assertIsNone(self.told_in_app(w, "a1", "Go on.", "data: viewer")[0], "nothing is new for it")
        for session, title, file, text in (("a2", "data: viewer", self.FIRST, "The table is half done."), ("b2", "data: charts", self.MORE, "The axis is drawn.")):
            told, given = self.told_in_app(w, session)
            self.assertEqual(given, title, "after a clear the app does not say it")
            self.assertIn(f"({file})\n\n# State\n\n{text}", told)
            self.assertIsNone(self.told_in_app(w, session, title=title)[1])
        self.assertEqual(self.states(w), before)

    def test_a_name_given_before_its_first_message_stays(self):
        w = self.world(self.TOPICS)
        self.told_in_app(w, "l1", title="lead", source="startup")
        self.told_in_app(w, "a1", source="startup")
        self.renames(w, "a", "data: viewer")
        told, given = self.told_in_app(w, "a1", "Role: data\nMake the table.")
        self.assertEqual(given, "data: viewer")
        self.assertIn(f"goes in {self.FIRST},", told)

    def test_the_one_left_goes_on_from_the_state_of_the_role_with_what_the_other_left(self):
        w = self.both()
        self.renames(w, "a", "data: viewer")
        said = self.renames(w, "b", "data")
        self.assertIn("`data` is alone now, and its state is work/state_data.md, with what the others left at its end; work/state_data-charts.md went into it.", said)
        joined = "# State\n\nThe axis is drawn.\n\n## Left by the first session of the role\n\n### State\n\nThe table is half done.\n"
        self.assertEqual(self.states(w), {self.FIRST: joined})
        told = self.told_in_app(w, "b1", "Go on.", "data")[0]
        self.assertIn(f"({self.FIRST})\n\n# State\n\nThe axis is drawn.", told)
        self.assertIn("This session is now the only one of its role, `data`, and its state is work/state_data.md. What the others left", told)
        self.assertIsNone(self.told_in_app(w, "b1", "And now?", "data")[0], "told once")
        told, given = self.told_in_app(w, "b2")
        self.assertEqual(given, "data")
        self.assertIn(f"({self.FIRST})\n\n# State\n\nThe axis is drawn.", told)
        self.assertNotIn("one more session", told)

    def test_the_first_one_left_gets_what_the_other_left(self):
        w = self.both()
        self.renames(w, "a", "data: viewer")
        self.assertIn("with what the others left at its end; work/state_data-charts.md went into it.", self.renames(w, "a", "data"))
        joined = "# State\n\nThe table is half done.\n\n## Left by the session `data: charts`\n\n### State\n\nThe axis is drawn.\n"
        self.assertEqual(self.states(w), {self.FIRST: joined})
        told = self.told_in_app(w, "a1", "Go on.", "data")[0]
        self.assertIn("This session is now the only one of its role", told)
        self.assertNotIn("The table is half done.", told, "it has the rest")
        told, given = self.told_in_app(w, "a2")
        self.assertEqual(given, "data")
        self.assertIn("The axis is drawn.", told)
        self.assertIsNone(self.renames(w, "a", "data"), "nothing is left to join")

    def test_one_that_is_at_work_when_it_is_left_alone_saves_in_the_state_of_the_role(self):
        w = self.both()
        self.renames(w, "b", "data")
        w.held(2000)
        asked = str(w.inside(end.act, "b1", host="local_b", hook_event_name="Stop", save_due="0"))
        self.assertIn("What the others left is at its end", asked)
        self.assertIn(f"goes on from {self.FIRST} alone", asked)
        call = {"tool_name": "Write", "tool_use_id": "call-1", "tool_input": {"file_path": str(w.root / self.FIRST)}}
        self.assertIsNone(w.inside(write.act, "b1", host="local_b", **call))
        self.assertEqual((w.base / "data/sessions/b1/saving").read_text("utf-8"), f"call-1 {self.FIRST}")

    def test_states_that_are_not_there_or_empty(self):
        for first, more, left, expected in ((None, "It is drawn.\n", "b", "It is drawn.\n"), ("Half.\n", None, "b", "## Left by the first session of the role\n\nHalf.\n"), ("", "It is drawn.\n", "b", "It is drawn.\n"),
                                            ("Half.\n", "", "a", "Half.\n"), ("Half.\n", None, "a", "Half.\n"), ("", "", "b", "")):
            w = self.both(first, more)
            self.renames(w, left, "data")
            self.assertEqual(self.states(w), {self.FIRST: expected}, (first, more, left))
            self.assertIn(self.FIRST, self.told_in_app(w, f"{left}2")[0])

    def test_what_the_other_left_paused_pauses_nobody(self):
        w = self.both(more="## Paused\n\nUntil the user writes.\n\n```sh\n# a comment\n```\n")
        self.renames(w, "a", "data")
        self.assertIn("#### Paused\n\nUntil the user writes.\n\n```sh\n# a comment\n```\n", self.states(w)[self.FIRST])
        self.assertNotRegex(self.states(w)[self.FIRST], r"(?m)^## Paused")

    def test_only_the_session_that_directs_joins_states_and_only_those_of_the_role(self):
        roles = {**self.TOPICS["roles"], "data-eu": {"writes": [], "state": "work/state_data-eu.md"}}
        w = self.both(settings={**self.TOPICS, "roles": roles})
        for name in ("eu", "old"):
            (w.root / f"work/state_data-{name}.md").write_text(name, "utf-8")
        before = self.states(w)
        for session, title, by in (("a", "data", "b1"), ("a", "data: maps", "l1"), ("a", "holiday photos", "l1"), ("a", "research", "l1"), ("l", "lead", "l1"), ("unknown", "data", "l1")):
            self.assertIsNone(self.renames(w, session, title, by), title)
            self.assertEqual(self.states(w), before, title)
        self.renames(w, "a", "data")
        self.assertEqual({*before} - {*self.states(w)}, {self.MORE})
        self.assertEqual([self.states(w)[f"work/state_data-{name}.md"] for name in ("eu", "old")], ["eu", "old"])

    def test_a_title_changed_by_hand_is_left_as_it_is_and_the_state_too(self):
        w = self.both()
        self.assertEqual(self.told_in_app(w, "b1", "Go on.", "data"), (None, None))
        told, given = self.told_in_app(w, "b2", title="data")
        self.assertIsNone(given)
        self.assertIn(f"({self.MORE})", told)

    def test_a_session_that_goes_on_to_another_topic_takes_its_state_there(self):
        w, tables = self.both(more="A\n"), "work/state_data-tables.md"
        self.renames(w, "a", "data: viewer")
        self.assertIn(tables, self.renames(w, "b", "data: tables"))
        first = self.states(w)[self.FIRST]
        self.assertEqual(self.states(w), {self.FIRST: first, tables: "A\n"})
        told, given = self.told_in_app(w, "b1", "Role: data\nMake the tables.", "data: tables")
        self.assertIn(f"This session is now `data: tables`, and its state is {tables}, moved there from {self.MORE}.", told)
        self.assertIn(f"({tables})\n\nA", told)
        self.assertIsNone(given)
        self.assertIsNone(self.told_in_app(w, "b1", "Go on.", "data: tables")[0], "told once")

        told, given = self.told_in_app(w, "c1", "Role: data: charts\nDraw another.")
        self.assertIn(f"goes in {self.MORE}, which is empty", told)
        self.assertEqual(given, "data: charts")
        self.assertEqual([self.saves(w, "c1", self.MORE, "B\n"), self.saves(w, "c1", tables, "B\n"), self.saves(w, "b1", self.MORE, "A\n")], [True, False, False])
        expected = {self.FIRST: first, tables: "A\n", self.MORE: "B\n"}
        self.assertEqual(self.states(w), expected)
        for session, title, file, text in (("b2", "data: tables", tables, "A"), ("c2", "data: charts", self.MORE, "B"), ("a2", "data: viewer", self.FIRST, "# State")):
            told, given = self.told_in_app(w, session)
            self.assertEqual(given, title)
            self.assertIn(f"({file})\n\n{text}", told)
        self.assertEqual([self.saves(w, "b2", self.MORE, "A\n"), self.saves(w, "c2", tables, "B\n")], [False, False])
        self.assertEqual(self.states(w), expected)

        self.renames(w, "a", "data")
        [(file, text)] = self.states(w).items()
        self.assertEqual(file, self.FIRST)
        self.assertRegex(text, r"^# State\n\nThe table is half done\.[^#]*## Left by the session `data: charts`\n\nB\n\n## Left by the session `data: tables`\n\nA\n$")

    def test_one_that_had_several_names_and_is_left_alone(self):
        w = self.both(more="A\n")
        for title in ("data: tables", "data: maps", "data: charts", "data: maps"):
            self.renames(w, "b", title)
        self.assertEqual({*self.states(w)}, {self.FIRST, "work/state_data-maps.md"})
        self.renames(w, "b", "data")
        self.assertEqual(self.states(w), {self.FIRST: "A\n\n## Left by the first session of the role\n\n### State\n\nThe table is half done.\n"})

    def test_the_first_one_keeps_the_state_of_the_role_under_any_name(self):
        w = self.both()
        before = self.states(w)
        for title in ("data: viewer", "data: map"):
            self.assertIsNone(self.may_rename(w, "a", title))
            self.assertIsNone(self.renames(w, "a", title))
            told, given = self.told_in_app(w, "a2")
            self.assertEqual(given, title)
            self.assertIn(f"({self.FIRST})", told)
        self.assertEqual(self.states(w), before)

    def test_a_new_session_takes_up_the_state_that_one_of_its_name_left(self):
        w = self.both(more="A\n")
        self.assertIn(f"({self.MORE})\n\nA", self.told_in_app(w, "c1", "Role: data: charts\nGo on with it.")[0])
        self.assertEqual(self.states(w)[self.MORE], "A\n")

    def test_the_name_of_another_state_is_refused_and_nothing_is_lost(self):
        roles = {**self.TOPICS["roles"], "data-eu": {"writes": [], "state": "work/state_data-eu.md"}}
        w = self.both(more="A\n", settings={**self.TOPICS, "roles": roles})
        self.told_in_app(w, "c1", "Role: data: maps\nDraw it.")   # open, and has saved nothing yet
        (w.root / "work/state_data-old.md").write_text("old", "utf-8")
        before = self.states(w)
        for title, file in (("data: maps", "work/state_data-maps.md"), ("data: Maps!", "work/state_data-maps.md"), ("data: old", "work/state_data-old.md"),
                            ("data: eu", "work/state_data-eu.md"), ("data: ?", self.FIRST)):
            refused = self.may_rename(w, "b", title)
            self.assertIn(file, refused, title)
            self.assertIn("another topic", refused)
            self.assertIn(refused, self.renames(w, "b", title), "the app has renamed it all the same")
            self.assertEqual(self.states(w), before, title)
            told, given = self.told_in_app(w, "b2")
            self.assertEqual(given, "data: charts", title)
            self.assertIn(f"({self.MORE})\n\nA", told)
        for session, title, by in (("b", "data: Charts", "l1"), ("b", "data", "l1"), ("b", "data: maps", "a1"), ("b", "holiday photos", "l1"), ("a", "data: maps", "l1"), ("unknown", "data: maps", "l1")):
            self.assertIsNone(self.may_rename(w, session, title, by), title)

    def test_one_that_is_at_work_when_its_name_changes_is_told_where_its_state_is(self):
        w = self.both(more="A\n")
        self.renames(w, "b", "data: tables")
        call = {"tool_name": "Write", "tool_use_id": "call-1", "tool_input": {"file_path": str(w.root / self.MORE)}}
        self.assertIn("its state is work/state_data-tables.md", str(w.inside(write.act, "b1", host="local_b", **call)))
        self.assertTrue(self.saves(w, "b1", "work/state_data-tables.md", "C\n"))
        self.assertFalse((w.root / self.MORE).exists())

    def test_a_role_without_a_state_has_its_names_and_no_file(self):
        w = self.world(self.TOPICS)
        before = {file for file in w.root.rglob("*")}
        self.told_in_app(w, "l1", title="lead", source="startup")
        self.told_in_app(w, "a1", "Role: research")
        self.told_in_app(w, "b1", "Role: research: maps")
        self.renames(w, "a", "research: pumps")
        self.assertIsNone(self.may_rename(w, "b", "research: valves"))
        self.assertIsNone(self.renames(w, "b", "research: valves"))
        self.renames(w, "b", "research: maps")
        self.assertEqual([self.told_in_app(w, session)[1] for session in ("a2", "b2")], ["research: pumps", "research: maps"])
        self.assertIsNone(self.renames(w, "b", "research"))
        self.assertEqual(self.told_in_app(w, "b3")[1], "research")
        self.assertEqual({file for file in w.root.rglob("*")}, before)

    def test_a_role_taken_off_takes_the_name_too(self):
        w = self.both()
        self.renames(w, "a", "data: viewer")
        self.told_in_app(w, "a1", "Role: none", "data: viewer")
        self.assertEqual(self.told_in_app(w, "a1", "Role: data", "no role: data: viewer")[1], "data")

    def test_the_user_may_want_one_session_for_each_role(self):
        several, in_line = "Several of one role at once", "One session for each role"
        for setting, says in (({}, several), ({"parallel": True}, several), ({"parallel": False}, in_line)):
            w = self.world({**SETTINGS, **setting})
            for env in ({}, {"CLAUDE_CODE_HOST_SESSION_ID": "local_lead"}):
                told = w.briefing("lead", "s0", env=env)
                self.assertEqual([part for part in (several, in_line) if part in told], [says], (setting, env))
                self.assertEqual("data: charts" in told, says == several)
                self.assertIn("What it may do.", told, "the rest stays")

    def test_hooks_json_sends_the_tool_that_renames(self):
        for event in ("PreToolUse", "PostToolUse"):
            [entry] = json.loads((PLUGIN / "hooks/hooks.json").read_text("utf-8"))["hooks"][event]
            self.assertIn("mcp__ccd_session_mgmt__set_session_title", entry["matcher"].split("|"))


class Away(Case):
    """The order of the skill `nap`: written in the state, in force after a clear, gone when the user writes."""

    STATE = "# State\n\nThe pump is señal 7.\n\n## Done\n\nNothing.\n\n## Next\n\nTask 2.\n"

    def says(self, w, prompt, session="s0", title="lead", **more):
        answer = w.hook("UserPromptSubmit", session, prompt=prompt, session_title=title, **more)
        return (answer or {}).get("hookSpecificOutput", {}).get("additionalContext", "")

    def away(self, typed=f"/{NAME}:nap", state=STATE):
        w = self.world()
        self.file = w.root / "STATE.md"
        self.file.write_bytes(state.encode("utf-8"))
        w.start("lead", "s0")
        self.assertIn("now in STATE.md", self.says(w, typed, from_user=True))
        return w

    def test_the_order_is_in_the_state_and_holds_after_a_clear(self):
        w = self.away(f"/{NAME}:nap no commits\n## tonight")
        state = self.file.read_text("utf-8")
        self.assertIn("«no commits ## tonight»", state)
        self.assertLess(state.index("señal 7"), state.index("## The user is away"))
        self.assertLess(state.index("## The user is away"), state.index("## Done"))
        after = w.briefing("lead", "s9", source="clear")
        self.assertIn("The user is away", after)
        self.assertIn("no commits", after)

    def test_a_state_of_4000_characters_arrives_whole_with_the_order(self):
        w = self.world()
        (w.root / "roles/lead.md").write_text("Plan the work. " * 137, "utf-8")
        (w.root / "STATE.md").write_text("# State\n\n## Now\n\n" + "The pump. " * 397 + "\n\n## Last\n", "utf-8")
        told = str(w.inside(start.act, "s0", host="local_lead", hook_event_name="UserPromptSubmit", prompt="/nap no commits", from_user=True))
        for part in ("## The user is away", "no commits", "## Last"):
            self.assertIn(part, told)
        self.assertNotIn("Cut here", told)

    def test_it_ends_when_the_user_writes_and_leaves_the_rest_as_it_was(self):
        for state in (self.STATE, self.STATE.replace("\n", "\r\n")):
            w = self.away(state=state)
            self.assertIn("is over", self.says(w, "I am back.", from_user=True))
            self.assertEqual(self.file.read_bytes().decode("utf-8"), state)
            self.assertEqual(self.says(w, "And the pump?", from_user=True), "", "said once")

    def test_it_ends_too_after_the_state_was_rewritten(self):
        w = self.away()
        order = self.file.read_text("utf-8").split("## Done")[0].split("## The user")[1]
        self.file.write_text(f"# State\n\n## Done\n\nTask 2.\n\n## The user{order}", "utf-8")
        self.says(w, "<system-reminder>The time.</system-reminder>\nI am back.", from_user=True)
        self.assertEqual(self.file.read_text("utf-8"), "# State\n\n## Done\n\nTask 2.\n\n")

    def test_given_after_a_pause_it_takes_out_the_section_that_the_skill_migrate_writes(self):
        skill = re.sub(r"\n +", "\n", (PLUGIN / "skills/migrate/SKILL.md").read_text("utf-8"))
        section = re.search(r"```markdown\n(## .*?)```", skill, re.S)[1]
        w = self.away(state=self.STATE.replace("## Done", f"{section}\n## Done"))
        self.assertNotIn("Paused", self.file.read_text("utf-8"))
        self.says(w, "I am back.", from_user=True)
        self.assertEqual(self.file.read_text("utf-8"), self.STATE)

    def test_only_the_user_ends_it(self):
        w = self.away()
        for prompt, more in (("<cross-session-message from=\"uds:x\">\nTask 2 is done.\n</cross-session-message>", {"from_user": False}),
                             ("This session was cleared automatically.", {"from_user": False}), ("Go on.", {})):
            with self.subTest(prompt):
                self.assertEqual(self.says(w, prompt, **more), "")
                self.assertIn("The user is away", self.file.read_text("utf-8"))
        self.assertIn("If the user wrote", self.says(w, "Go on.", from_user="perhaps"), "from Telegram")
        self.assertIn("The user is away", self.file.read_text("utf-8"))
        w.start("research")
        self.says(w, "Do what Correction 1 asks.", "s1", "research", from_user=True)
        self.assertIn("The user is away", self.file.read_text("utf-8"), "a worker started from the command line")

    def test_only_the_session_that_directs_takes_it(self):
        w = self.world()
        before = (w.root / "STATE.md").read_bytes()
        w.start("research")
        self.assertEqual(self.says(w, f"/{NAME}:nap", "s1", "research", from_user=True), "")
        w.start(session="s2")
        self.assertEqual(self.says(w, "Do not run /nap yet", "s2", None, from_user=True), "")
        w.start("lead", "s0")
        self.assertEqual(self.says(w, f"/{NAME}:nap", from_user=False), "", "not a schedule nor another session")
        self.assertEqual((w.root / "STATE.md").read_bytes(), before)
        w.start(session="s3")
        first = self.says(w, "/nap", "s3", None, from_user=True)
        self.assertIn("It directs the work", first)
        self.assertEqual(first.count("## The user is away"), 1)

    def test_the_workers_do_not_see_it(self):
        w = self.away()
        text = w.briefing("builder", "s5")
        self.assertIn("señal 7", text)
        self.assertNotIn("The user is away", text)

    def test_given_twice_it_is_there_once_and_without_a_state_it_makes_one(self):
        w = self.away()
        self.says(w, f"/{NAME}:nap until noon", from_user=True)
        self.assertEqual(self.file.read_text("utf-8").count("## The user is away"), 1)
        self.assertIn("until noon", self.file.read_text("utf-8"))
        self.file.unlink()
        self.says(w, "/nap", from_user=True)
        self.assertTrue(self.file.read_text("utf-8").startswith("## The user is away"))


class Settings(Case):
    def test_without_the_file_nothing_happens(self):
        w = self.world(None)
        w.held(500_000)
        self.assertIsNone(w.start("research"))
        self.assertIsNone(w.hook("UserPromptSubmit", prompt="Role: research"))
        before = (w.root / "STATE.md").read_bytes()
        self.assertIsNone(w.hook("UserPromptSubmit", prompt=f"/{NAME}:nap", from_user=True))
        self.assertEqual((w.root / "STATE.md").read_bytes(), before)
        self.assertIsNone(w.tool("Bash", command="git push; rm -rf memory"))
        self.assertEqual(w.stop(), "")
        self.assertFalse((w.base / "data").exists())

    def test_a_broken_file_is_said_once_and_stops_nothing(self):
        w = self.world({**SETTINGS, "clearat": 5})
        self.assertIn("settings file is not valid", w.start("research")["systemMessage"])
        self.assertIsNone(w.tool("Bash", command="git push; rm -rf memory"))
        w.held(5000)
        self.assertEqual(w.stop(), "")
        self.assertIn("not valid", w.start("research", "s2")["systemMessage"], "once for each session")

    def test_says_what_is_wrong_in_the_file(self):
        role = SETTINGS["roles"]["research"]
        for broken, why in (
                ("{ state", "not JSON"), ({"clearAt": 5}, "lacks state"), ({"state": 3}, "state must be a text"),
                ({**SETTINGS, "clearat": 5}, "clearat"), ({**SETTINGS, "clearAt": "200k"}, "clearAt must be a whole number"),
                ({**SETTINGS, "roles": {**SETTINGS["roles"], "research": {**role, "writes": "notes"}}}, "roles.research.writes must be a list"),
                ({**SETTINGS, "lead": "boss"}, "boss"), ({**SETTINGS, "commits": ["leed"]}, "leed"),
                ({"state": "S.md", "roles": SETTINGS["roles"]}, "lacks lead"), ({**SETTINGS, "warnAt": 3000}, "warnAt is over"),
                ({**SETTINGS, "commits": [], "push": "yes"}, "push must be true or false"), ({**SETTINGS, "commits": [], "push": 1}, "push must be true or false"),
                ({**SETTINGS, "push": True}, "lacks commits"), ({**SETTINGS, "parallel": "no"}, "parallel must be true or false"), ({"state": "S.md", "outside": {}}, "lacks roles"),
                ({**SETTINGS, "roles": {**SETTINGS["roles"], "research": {**role, "clearAt": 0}}}, "roles.research.clearAt must be 1 or more"),
                ({**SETTINGS, "roles": {**SETTINGS["roles"], "research": {**role, "effort": 3}}}, "roles.research.effort must be a text"),
                ({**SETTINGS, "outside": {"/srv/x/**" if os.name != "nt" else "C:/x/**": ["leed"]}}, "leed, which is not one of the roles"),
                ({**SETTINGS, "outside": {"x/**": []}}, "x/\\*\\* is not a whole path"), ({**SETTINGS, "outside": {"~/x/**": []}}, "is not a whole path"),
                ({**SETTINGS, "outside": {"/srv/../x" if os.name != "nt" else "C:/srv/../x": []}}, "is not a whole path"),
                ({**SETTINGS, "outside": {"/srv/x/**" if os.name != "nt" else "C:/x/**": "lead"}}, "must be a list")):
            with self.subTest(why), self.assertRaisesRegex(common.BrokenSettings, why):
                common.Project(self.world(broken).root)

    def link(self, w, place, target):
        """A link in the project. On Windows a junction, which needs no special rights."""
        if os.name == "nt":
            subprocess.run(["cmd", "/c", "mklink", "/J", str(w.root / place), str(target)], check=True, capture_output=True)
            self.addCleanup(os.rmdir, w.root / place)
        else:
            os.symlink(target, w.root / place)

    def test_what_the_sessions_share_stays_in_the_project(self):
        w = self.world()
        (w.base / "outside.md").write_text("the secret of another project", "utf-8")
        self.link(w, "linked", w.base)
        role = {**SETTINGS["roles"], "lead": {"writes": ["**"]}}
        for bad in ("../outside.md", "notes/../../outside.md", f"{w.base.as_posix()}/outside.md", r"\\host.invalid\share\s.md", "//host.invalid/share/s.md", "C:/outside.md", "linked/outside.md"):
            for where in ({"state": bad}, {"folders": {"roles": bad}}, {"folders": {"tasks": bad}}, {"roles": {**role, "lead": {"writes": ["**"], "state": bad}}}):
                w.file.write_text(json.dumps({**SETTINGS, **where}), "utf-8")
                with self.subTest(where), self.assertRaisesRegex(common.BrokenSettings, "inside the project"):
                    common.Project(w.root)
        for bad in ("../outside.md", "linked/outside.md"):
            w.file.write_text(json.dumps({**SETTINGS, "state": bad}), "utf-8")
            said = w.start("lead", bad[:2])
            self.assertIn("inside the project", said["systemMessage"])
            self.assertNotIn("the secret", str(said))
            self.assertIsNone(w.hook("UserPromptSubmit", bad[:2], prompt=f"/{NAME}:nap", session_title="lead", from_user=True), "said once")
            self.assertEqual((w.base / "outside.md").read_text("utf-8"), "the secret of another project")

    def test_what_outside_closes_is_not_in_the_project(self):
        w = self.world()
        for glob in (f"{w.root.as_posix()}/notes/**", f"{w.root.as_posix()}/*.md"):
            w.file.write_text(json.dumps({**SETTINGS, "outside": {glob: []}}), "utf-8")
            with self.assertRaisesRegex(common.BrokenSettings, "is inside the project"):
                common.Project(w.root)

    def test_a_link_that_stays_in_the_project_is_good(self):
        w = self.world({**SETTINGS, "state": "linked/state.md"})
        (w.root / "memory/state.md").write_text("The pump is señal 7.", "utf-8")
        self.link(w, "linked", w.root / "memory")
        self.assertIn("señal 7", w.briefing("lead"))

    def test_the_name_of_a_role_leads_nowhere(self):
        for name in ("../../outside", r"..\outside", "C:x", "none"):
            w = self.world({**SETTINGS, "roles": {**SETTINGS["roles"], name: {"writes": []}}})
            (w.base / "outside.md").write_text("the secret of another project", "utf-8")
            self.assertIn("settings file is not valid", w.start(name)["systemMessage"], name)

    def test_the_patterns_of_a_role_in_their_other_spellings(self):
        for glob, yes, no in (("./notes/**", "notes/a/b.md", "a.md"), ("./notes/", "notes/a.md", "src/a.md"), ("/notes/*.md", "notes/a.md", "notes/b/a.md"),
                              ("*.{js,py}", "a.py", "a.md"), ("{src,lib}/**", "lib/a.py", "app/a.py"), ("app/[id]/*.ts", "app/[id]/a.ts", "app/i/a.ts")):
            project = common.Project(self.world({**SETTINGS, "roles": {**SETTINGS["roles"], "builder": {"writes": [glob]}}}).root)
            self.assertEqual((project.may_write("builder", yes), project.may_write("builder", no)), (True, False), glob)
        project = common.Project(self.world({**SETTINGS, "roles": {**SETTINGS["roles"], "builder": {"writes": ["**/" * 12 + "x.md"]}}}).root)
        began = time.time()
        self.assertFalse(project.may_write("builder", "a/" * 30 + "y.md"))
        self.assertLess(time.time() - began, 1)
        for nothing in ("", ".", "./", "../other/**", "notes/../../x"):
            with self.subTest(nothing), self.assertRaises(common.BrokenSettings):
                common.Project(self.world({**SETTINGS, "roles": {**SETTINGS["roles"], "builder": {"writes": [nothing]}}}).root)

    def test_a_hook_that_fails_says_why_once_and_lets_the_session_go_on(self):
        w = self.world()
        w.start("lead")
        gone = str(w.base / "no such file")
        said = w.hook("Stop", transcript_path=gone)
        self.assertIn("a hook did not run", said["systemMessage"])
        self.assertNotIn("hookSpecificOutput", said)
        self.assertIsNone(w.hook("Stop", transcript_path=gone))

    def test_the_state_alone_is_enough(self):
        w = self.world({"state": "STATE.md"})
        self.assertIn("señal 7", w.briefing("anything"))
        self.assertIsNone(w.tool("Bash", command="git push"))
        w.held(150_000)
        self.assertIn("150000 tokens", w.stop())


class End(Case):
    def committing(self, settings=None, repository=True):
        """The session that directs a project where it may commit, with the folder of the tasks new to git, as after `nest`."""
        w = self.world(settings or {**SETTINGS, "commits": ["lead"]})
        if repository:
            w.git("init", "-q")
        w.task("TEMPLATE.md", "open")
        w.start("lead")
        return w

    def test_asks_once_over_the_warning_and_once_a_turn_over_the_clear(self):
        w = self.world()
        w.start("lead")
        w.held(999)
        self.assertEqual(w.stop(), "")
        w.held(1000)
        self.assertIn("at 2000 it is cleared", w.stop())
        self.assertEqual(w.stop(stop_hook_active=True), "")
        self.assertEqual(w.stop(prompt_id="p2"), "", "asked once")
        w.held(2000)
        self.assertIn("goes on from STATE.md alone", w.stop(prompt_id="p3", save_due="0"))
        self.assertEqual(w.stop(prompt_id="p3", save_due="0", stop_hook_active=True), "")
        self.assertIn("STATE.md", w.stop(prompt_id="p4", save_due="0"), "a new turn, still not saved")

    def test_asks_once_in_a_session_that_cannot_be_cleared(self):
        """clear.js, which clears, gives `save_due`. On 31 December 2026 it gave none, and a session was asked in each turn, without end."""
        w = self.world()

        def turns(session, **more):
            return [str(w.inside(end.act, session, "lead", hook_event_name="Stop", prompt_id=turn, **more)) for turn in ("p1", "p2", "p3")]
        w.held(1000)
        for session, more in (("s1", {}), ("s2", {"save_due": "1"})):
            first, *others = turns(session, **more)
            self.assertIn("at 2000 it is cleared", first)
            self.assertEqual(others, ["None", "None"], "under clearAt, once")
        w.held(2000)
        first, *others = turns("s1")
        self.assertIn("tell the user to type /clear", first)
        self.assertIn("STATE.md", first)
        self.assertEqual(others, ["None", "None"])
        for asked in turns("s2", save_due="1"):
            self.assertIn("it is cleared once its state is saved", asked)
        self.assertEqual(turns("s3", save_due=None), ["None"] * 3, "saved")
        self.assertIn("/clear", turns("s4")[0], "another session, as after a clear")

    def test_a_role_with_a_clear_at_of_its_own_is_asked_at_three_quarters_of_it(self):
        roles = {**SETTINGS["roles"], "builder": {"writes": ["**"], "clearAt": 8000}}
        w = self.world({**SETTINGS, "roles": roles})
        asked = []
        for tokens in (5999, 6000, 8000):
            w.held(tokens)
            asked.append(str(w.inside(end.act, "s1", "builder", hook_event_name="Stop", prompt_id=f"p{tokens}", save_due="0")))
        self.assertEqual(asked[0], "None", "over the clearAt of the others")
        self.assertIn("at 8000 it is cleared", asked[1])
        self.assertIn("it is cleared once its state is saved", asked[2])
        w.held(2000)
        self.assertIn("it is cleared once its state is saved", str(w.inside(end.act, "s0", "lead", hook_event_name="Stop", save_due="0")))

    def test_asks_as_the_module_that_clears_says(self):
        """clear.js sees the saves. When it asks for one, and when it clears, are tested with it: together.test.mjs."""
        w = self.world()
        w.start("lead")
        w.held(2000)
        self.assertEqual(w.stop(save_due=None), "", "saved")
        self.assertIn("STATE.md", w.stop(save_due="1"))
        self.assertEqual(w.stop(save_due="1"), "", "asked once")
        self.assertIn("STATE.md", w.stop(save_due="2"), "something else happened since, in the same turn")
        self.assertEqual(w.stop(save_due="3"), "", "twice in a turn at most, whatever each save costs")
        self.assertIn("STATE.md", w.stop(save_due="3", prompt_id="p2"))

    def test_the_module_that_clears_is_told_only_of_the_sessions_that_save(self):
        """clear.js clears after a call that is noted here, and no other: see clear.test.ts."""
        def noted(w, session, tool="Write", **call):
            w.hook("PreToolUse", session, tool_name=tool, tool_input=call, tool_use_id="call-1", **more)
            note = w.base / "data/sessions" / session / "saving"
            return note.read_text("utf-8") if note.exists() else None
        w, more = self.world(), {}
        state, own = str(w.root / "STATE.md"), str(w.root / "states/research.md")
        for title in ("lead", "research", "reader", "holiday photos"):
            w.start(title, title.split()[0])
        self.assertIsNone(noted(w, "holiday", file_path=state), "a session without a role")
        self.assertIsNone(noted(w, "reader", file_path=state), "a role that may not write it")
        self.assertIsNone(noted(w, "research", file_path=state), "a role with a state of its own")
        self.assertIsNone(noted(w, "lead", "Bash", command="cat STATE.md; grep -c x STATE.md > notes/n"), "it reads")
        self.assertIsNone(noted(w, "lead", file_path=own), "the state of another role")
        more = {"agent_id": "a1"}
        self.assertIsNone(noted(w, "lead", file_path=state), "a subagent")
        more = {}
        self.assertEqual(noted(w, "lead", file_path=state), "call-1 STATE.md")
        self.assertEqual(noted(w, "research", "Bash", command="echo x >> states/research.md"), "call-1 states/research.md")
        w = self.world({"state": "./STATE.md"})
        w.start("anything")
        self.assertIsNone(noted(w, "s1", "Bash", command="cat STATE.md"))
        self.assertEqual(noted(w, "s1", "Bash", command="cd notes && echo x > ../STATE.md"), "call-1 ./STATE.md", "without roles, every session")

    def test_does_not_ask_while_something_runs_nor_a_role_that_may_not_save(self):
        w = self.world()
        w.start("lead")
        w.held(2000)
        self.assertEqual(w.stop(background_tasks=[{"id": "b1", "type": "shell"}]), "")
        self.assertIn("STATE.md", w.stop())
        w.start("reader", "s2")
        w.sent("lead", "s2")
        self.assertEqual(w.stop("s2"), "")
        w.start("research", "s3")
        self.assertIn("states/research.md", w.stop("s3"))

    def test_reads_the_tokens_of_the_main_conversation_in_a_long_transcript(self):
        w = self.world()
        w.start("lead")
        w.held(2000, {"type": "assistant", "isSidechain": True, "message": {"usage": {"input_tokens": 3}}},
               {"type": "user", "message": {"content": "x" * 1_500_000}})
        self.assertIn("2000 tokens", w.stop())

    def test_a_worker_that_told_nobody_is_stopped_once(self):
        w = self.world()
        w.lead_and_worker()
        reason = w.stop()
        self.assertIn("`lead`", reason)
        self.assertIn(f"uds:{SOCKET}", reason)
        self.assertEqual(w.stop(stop_hook_active=True), "")
        self.assertEqual(w.stop(prompt_id="p2"), "", "never twice for the same task")
        w.hook("UserPromptSubmit", prompt="<cross-session-message from=\"uds:x\">\nCorrect the second table.", session_title="research")
        self.assertIn("SendMessage", w.stop(prompt_id="p3"), "a new task from the lead")

    def test_a_worker_that_told_the_lead_is_let_go(self):
        w = self.world()
        w.lead_and_worker()
        for to, tool in ((f"uds:{SOCKET}", "SendMessage"), ("lead", "SendMessage"), ("lead [1f938e]", "SendMessage"),
                         ("local_lead", "mcp__ccd_session_mgmt__send_message")):
            with self.subTest(to):
                w.start("research", source="resume")
                w.sent(to, tool=tool)
                self.assertEqual(w.stop(), "")
        w.start("research", source="resume")
        w.sent("builder")
        w.sent("lead", success=False)
        self.assertIn("SendMessage", w.stop(), "another session, and a message that did not leave")

    def test_a_worker_that_told_the_lead_does_not_tell_it_again_after_a_clear(self):
        w = self.world()
        w.lead_and_worker()
        app = {"CLAUDE_CODE_HOST_SESSION_ID": "local_1"}
        task = '<cross-session-message from="uds:x" from-name="lead">\nRole: research\nDo the task in tasks/{}.md.\n</cross-session-message>'
        for told in (True, False):
            w.hook("UserPromptSubmit", "s1", env=app, prompt=task.format("001"), session_title="research")
            if told:
                w.hook("PostToolUse", "s1", env=app, tool_name="SendMessage", tool_input={"to": "lead"}, tool_response={"success": True})
            w.start("research", "s2", source="clear", env=app)
            w.hook("UserPromptSubmit", "s2", env=app, prompt="This session was cleared automatically.", session_title="research")
            self.assertEqual("SendMessage" in w.stop("s2", env=app), not told, "cleared with its message sent" if told else "cleared halfway")
        w.hook("UserPromptSubmit", "s2", env=app, prompt=task.format("002"), session_title="research")
        self.assertIn("SendMessage", w.stop("s2", env=app, prompt_id="p2"), "its next task, by message")

    def test_a_worker_that_is_to_wait_for_its_task_owes_no_message(self):
        w = self.world()
        w.lead_and_worker()
        wait = "Role: research\nNo task yet. End your turn: a message will bring it."
        w.start(session="s2")
        given = w.hook("UserPromptSubmit", "s2", prompt=REMINDER + BACKGROUND + wait)["hookSpecificOutput"]
        self.assertIn("The role of this session is `research`.", given["additionalContext"])
        self.assertEqual(w.stop("s2"), "")
        w.hook("UserPromptSubmit", "s2", prompt='<cross-session-message from="uds:x">\nRole: research\nDo the task in tasks/002.md.', session_title="research")
        self.assertIn("SendMessage", w.stop("s2", prompt_id="p2"), "now it has one")
        in_skill = re.sub(r"\n +", "\n", (PLUGIN / "skills/nap/SKILL.md").read_text("utf-8"))
        self.assertIn(wait.replace("research", "<role>"), in_skill, "the words that the hook knows")

    def test_who_is_not_stopped_for_a_message(self):
        w = self.world()
        w.start("research")
        self.assertEqual(w.stop(), "", "no session directs the work")
        w.lead_and_worker()
        self.assertEqual(w.stop("s0"), "", "the lead itself")
        self.assertEqual(w.stop(background_tasks=[{"id": "b1"}]), "", "it has not ended")
        w.sent("lead")
        w.hook("UserPromptSubmit", prompt="What does the third table say?", session_title="research")
        self.assertEqual(w.stop(prompt_id="p2"), "", "it answers the user")

    def test_a_closed_task_that_was_not_committed_is_asked_for_once(self):
        w = self.committing()
        w.task("001-count.md", "running")
        self.assertEqual(w.stop(), "", "it has not ended")
        w.task("001-count.md", "done")
        asked = w.stop(prompt_id="p2")
        for part in ("001-count.md", "naming each file", "never push", "commit: no"):
            self.assertIn(part, asked)
        self.assertNotIn("TEMPLATE.md", asked)
        self.assertEqual(w.stop(prompt_id="p2", stop_hook_active=True), "")
        w.start("lead", "s2", source="clear")
        self.assertEqual(w.stop("s2", prompt_id="p3"), "", "never twice for the same task, nor after a clear")
        w.task("002-paint.md", "done")
        again = w.stop("s2", prompt_id="p4")
        self.assertEqual(("002-paint.md" in again, "001-count.md" in again), (True, False), "another task")

    def test_a_correction_of_a_task_that_was_committed_is_asked_for_again(self):
        w = self.committing()
        w.task("001-count.md", "done")
        self.assertIn("001-count.md", w.stop())
        w.git("add", "tasks/001-count.md")
        w.git("commit", "-qm", "Count")
        self.assertEqual(w.stop(prompt_id="p2"), "", "committed")
        w.task("001-count.md", "done", "## Correction 1\n")
        self.assertIn("001-count.md", w.stop(prompt_id="p3"))

    def test_who_is_not_asked_for_a_commit(self):
        for why, settings in (("nobody commits", {"commits": []}), ("only another", {"commits": ["builder"]}), ("the user was never told", {}),
                              ("no folder of tasks", {"commits": ["lead"], "folders": {"roles": "roles"}})):
            w = self.committing({**SETTINGS, **settings})
            w.task("001-count.md", "done")
            self.assertEqual(w.stop(), "", why)
        w = self.committing(repository=False)
        w.task("001-count.md", "done")
        self.assertEqual(w.stop(), "", "no repository")
        w = self.committing()
        (w.root / ".gitignore").write_text("tasks/\n")
        w.task("001-count.md", "done")
        self.assertEqual(w.stop(), "", "git ignores the tasks")

    def test_no_commit_is_asked_for_while_a_task_runs_or_if_the_user_wants_none(self):
        w = self.committing()
        w.task("001-count.md", "done", commit="no")
        self.assertEqual(w.stop(), "", "the user said no")
        w.task("002-paint.md", "done")
        w.task("003-dig.md", "running")
        self.assertEqual(w.stop(prompt_id="p2"), "", "a task runs")
        w.task("003-dig.md", "done")
        self.assertIn("002-paint.md, 003-dig.md", w.stop(prompt_id="p3"), "and it is asked for when it ends")

    def test_no_commit_is_asked_for_after_one_was_refused(self):
        def tried(command, is_error, name="t1"):
            return ({"type": "assistant", "message": {"content": [{"type": "tool_use", "id": name, "name": "Bash", "input": {"command": command}}]}},
                    {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": name, "is_error": is_error, "content": "x"}]}})
        refused = tried("git add a.md && git commit -m 'Count'", True)
        for why, lines, is_asked in (("refused", refused, False), ("a later one went well", (*refused, *tried("git commit -m x", False, "t2")), True),
                                     ("another command failed", tried("grep commit a.md; git status", True), True)):
            w = self.committing()
            w.held(10, *lines)
            w.task("001-count.md", "done")
            self.assertEqual("001-count.md" in w.stop(), is_asked, why)

    def test_who_may_push_is_asked_to(self):
        for more, says, says_not in (({}, "never push", "push it"), ({"push": True}, "and push it", "never push")):
            w = self.committing({**SETTINGS, "commits": ["lead"], **more})
            w.task("001-count.md", "done")
            asked = str(w.inside(end.act, "s1", hook_event_name="Stop"))
            self.assertIn(says, asked)
            self.assertNotIn(says_not, asked)

    REPORT = "\n## Report\n\nResult: done\n"

    def called(self, name, at, command):
        """A call of a transcript and its answer, some seconds from now."""
        when = datetime.fromtimestamp(time.time() + at, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
        return ({"type": "assistant", "timestamp": when, "message": {"content": [{"type": "tool_use", "id": name, "name": "Read", "input": {"file_path": command}}]}},
                {"type": "user", "timestamp": when, "message": {"content": [{"type": "tool_result", "tool_use_id": name, "content": "x"}]}})

    def test_a_report_that_the_session_that_directs_has_not_read_is_asked_for_once(self):
        w = self.world()

        def stop(session="s0", role="lead", **more):
            return str(w.inside(end.act, session, role, hook_event_name="Stop", **more))
        w.task("001-count.md", "running")
        w.task("002-paint.md", "open", self.REPORT)
        w.task("003-dig.md", "done", self.REPORT)
        w.task("004-lift.md", "running", "\nThe worker adds «## Report».\n\n## Report\n")
        self.assertEqual(stop(), "None", "none under way has a report")
        w.task("001-count.md", "running", self.REPORT)
        self.assertEqual(stop("s1", "research"), "None", "a worker")
        self.assertEqual(stop(background_tasks=[{"id": "b1"}]), "None", "something runs")
        asked = stop()
        self.assertIn("001-count.md", asked)
        for other in ("002", "003", "004"):
            self.assertNotIn(other, asked)
        self.assertEqual(stop(), "None", "asked once")
        self.assertEqual(stop("s9"), "None", "nor after a clear")
        w.task("001-count.md", "running", self.REPORT + "More.\n")
        self.assertIn("001-count.md", stop("s9"), "written again")

    def test_a_report_that_was_read_is_not_asked_for(self):
        for why, at, file, is_asked in (("read after it was written", 60, "tasks/001-count.md", False), ("read before", -60, "tasks/001-count.md", True), ("another file", 60, "tasks/002-paint.md", True)):
            w = self.world()
            w.task("001-count.md", "running", self.REPORT)
            w.held(10, *self.called("t1", at, file))
            self.assertEqual("001-count.md" in str(w.inside(end.act, "s0", "lead", hook_event_name="Stop")), is_asked, why)
            w.held(10)
            self.assertIsNone(w.inside(end.act, "s9", "lead", hook_event_name="Stop"), "known after a clear")

    def test_no_report_is_asked_for_while_its_worker_is_in_its_turn(self):
        w, file = self.world(), "tasks/001-count.md"
        w.task("001-count.md", "running", self.REPORT)
        w.inside(lambda event, project, notes: notes.write("owes"), "local_1")   # as the start hook notes it when a task comes

        def stop():
            return str(w.inside(end.act, "s0", "lead", hook_event_name="Stop"))
        self.assertEqual(stop(), "None")
        long_ago = time.time() - end.QUIET - 60
        os.utime(w.root / file, (long_ago, long_ago))
        self.assertIn("001-count.md", stop(), "it was cut off, or its message was held")

    def test_a_session_that_is_to_save_its_state_is_asked_for_the_report_later(self):
        w = self.world()
        w.task("001-count.md", "running", self.REPORT)
        w.held(2000)
        asked = str(w.inside(end.act, "s0", "lead", hook_event_name="Stop"))
        self.assertIn("STATE.md", asked)
        self.assertNotIn("001-count.md", asked)
        w.held(10)
        self.assertIn("001-count.md", str(w.inside(end.act, "s9", "lead", hook_event_name="Stop")))

    def test_a_session_that_is_to_be_cleared_is_asked_for_the_report_later(self):
        w = self.world()
        w.task("001-count.md", "running", self.REPORT)
        self.assertIsNone(w.inside(end.act, "s0", "lead", hook_event_name="Stop", save_due=None, is_clearing=True))
        self.assertIn("001-count.md", str(w.inside(end.act, "s0", "lead", hook_event_name="Stop", save_due=None, is_clearing=False)))

    def test_both_requests_come_in_one_stop(self):
        w = self.world()
        w.lead_and_worker()
        w.held(2000)
        reason = w.stop()
        self.assertIn("SendMessage", reason)
        self.assertIn("states/research.md", reason.split("SendMessage")[1], "the message first, or the state says that it is still to be sent")


# What each role is refused and allowed. The commands run nowhere: a hook reads them before.
HERE = "python - <<'EOF'\n{}\nEOF"
BLOCKED = {
    ("research", "Bash"): [
        "echo x > memory/state.md", "echo x >> src/a.py", "cat a > 'memory/my file.md'", "echo x 2> memory/err", "sort a -o memory/b",
        "sed -i 's/a/b/' memory/state.md", "sed -i --expression='s/a/b/' memory/state.md", "perl -pi -e 's/a/b/' memory/state.md", "rm -r memory", "rm notes/a.md memory/a.md",
        "touch src/x", "mkdir -p src/new", "tee memory/a < b", "cp notes/a.md memory/", "cp -t memory a.md", "mv memory/a.md notes/",
        "mv notes/a.md src/", "dd if=x of=memory/state.md", "install x.md memory/state.md", "ln -s a memory/b", "truncate -s 0 memory/a",
        "rsync -a notes/ memory/", "curl -o memory/a.md https://x.y", "curl -sSLo memory/a.md https://x.y", "wget https://x.y/a.zip",
        "tar -xf a.tar -C memory", "tar xzf a.tgz", "unzip a.zip -d memory", "unzip a.zip", "git diff > src/a.patch",
        "cd memory && touch a.md", "cd notes; rm ../memory/a.md", "touch notes/../memory/a.md", "cd ..; rm 'my project/memory/a'",
        "bash -c 'echo x > memory/state.md'", "bash <<EOF\nrm memory/a\nEOF", "if true; then rm memory/a; fi", "(cd memory && rm a)",
        "for f in memory/a memory/b; do rm $f; done", "OUT=memory/a.md; echo x > $OUT", "timeout 60 rm memory/a", "env A=1 touch src/a",
        "echo $(rm memory/a)", "echo \"`rm memory/a`\"", "sleep 1 & rm memory/a", "eval 'rm memory/a'", "ls | xargs rm",
        "find memory -name '*.md' -delete", "find . -name '*.md' -exec sed -i s/a/b/ {} +", "{ rm memory/a; }",
        "cat > memory/a.md <<'EOF'\ntext\nEOF", "true || rm memory/a", "FOO=1 rm memory/a", "sudo rm memory/a", "rm \\\n  memory/a",
        "node -e \"require('fs').writeFileSync('memory/a.md', 'x')\"", "perl -e 'open(F, \">memory/a.md\")'",
        "echo \"$(cat <<'EOF'\nIt's 1) a > b\nEOF\n)\" && echo ok > memory/a.md", "cat <<'A' > notes/1; cat <<'B' > notes/2\nIt's\nA\nb\nB\nrm memory/a",
        HERE.format("h = \"memory/state.md\"\nopen(h, \"w\").write(\"x\")"),
        HERE.format("import io\ndef change(p):\n    s = io.open(p).read()\n    io.open(p, 'w', newline='').write(s)\nchange('memory/page.html')"),
        HERE.format("import sys\nopen(sys.argv[1], \"w\")\nprint(\"memory/state.md\")"),
        HERE.format("from pathlib import Path\nfor f in ['notes/a.md', 'memory/a.md']:\n    (Path('.') / f).write_text('x')"),
        HERE.format("import shutil, os\nshutil.copy('notes/a.md', 'memory/a.md')"),
        HERE.format("from os import remove as r\nr('memory/a.md')"),
        HERE.format("import subprocess\nsubprocess.run(['rm', 'memory/a.md'])"),
        "uv run python -c \"import os; os.system('rm memory/a')\"", "python -c \"import pandas as pd; pd.DataFrame().to_csv('src/a.csv')\"",
    ],
    ("research", "PowerShell"): [
        "sc memory/a.md x", "ac memory/a.md x", "del memory/a.md", "copy x.md memory/a.md", "ren memory/a.md b.md", "clc memory/a.md",
        r"ni src\x.py", r"Remove-Item notes\a.md, memory\a.md", "Set-Content -Path memory/a.md -Value x -Encoding utf8", "'x' > memory/a.md",
        '[System.IO.File]::AppendAllText("memory/a.md", "x")', "[IO.File]::Copy('notes/a.md', 'memory/a.md')", '"x" | Tee-Object memory/a.md',
        "iwr https://x.y -OutFile memory/a.md", "Copy-Item -Destination memory/a.md -Path a.md", "robocopy a memory /E", "Move-Item memory/a.md notes/",
        "if ($x) { Set-Content memory/a.md x }", "$out = 'memory/a.md'; Set-Content $out x", "foreach ($f in 'memory/a','memory/b') { Remove-Item $f }",
        'cmd /c "del memory\\a.md"', "& { Remove-Item memory/a.md }", "New-Item -ItemType Directory -Force src", "Get-Content a | Out-File -Append memory/a.md",
        "Expand-Archive a.zip -DestinationPath memory", "Set-Content memory/a.md @'\ntext\n'@", "Set-Location memory; Set-Content a.md x",
    ],
    ("research", "Bash git"): [
        "git commit -m x", "git push origin main", "git add a.md", "git restore a.md", "git checkout -- a.md", "git stash", "git stash push -m x",
        "git reset --hard", "git clean -fd", "git switch -c x", "git rm x.md", "git mv a b", "git branch -D x", "git branch x", "git tag v1", "git pull",
        "git -C memory commit -m x", "cd notes && git commit -m x", "git stage a.md", "git update-ref refs/heads/main HEAD~1", "git worktree add ../x",
        "git tag --sort=refname v1", "git tag -d v1", "git symbolic-ref HEAD refs/heads/x", "git reflog delete HEAD@{1}", "git config a.b c", "git config --unset a.b", "git reflog expire --all", "git fetch origin main:main", "git -c alias.x=commit x",
        "bash -c \"git commit -m x\"", "timeout 60 git push origin main", "env A=1 git commit -m x", "if true; then git commit -m x; fi",
        "for f in a b; do git add $f; done", "(git commit -m x)", "echo \"$(git push)\"", "sleep 1 & git push", "eval \"git push\"", "bash <<EOF\ngit push\nEOF",
        "ls | xargs git add", "uv run python -c \"import os; os.system('git push')\"", HERE.format("import subprocess\nsubprocess.run(['git', 'commit', '-m', x])"),
        "gh pr merge 3", "gh pr create", "gh api -X PUT repos/o/r/contents/a.md", "gh -R o/r issue comment 3", "gh api repos/o/r/pulls -f title=x",
        "/usr/bin/git push", "git.exe push", "git commit -m \"$(cat <<'EOF'\nIt's done (a > b)\nEOF\n)\"",
    ],
    ("research", "PowerShell git"): [
        "git push origin main", "& git push", "if ($true) { git commit -m x }", 'cmd /c "git push"', 'iex "git push"', "Start-Process git -ArgumentList push",
        "Start-Process -FilePath git -ArgumentList 'commit','-m','x'", "git commit -m @'\nIt's done\n'@", "$r = git push", "& 'C:/Program Files/Git/bin/git.exe' push",
    ],
    ("builder", "Bash"): ["echo x > memory/state.md", "echo '{}' > .claude/settings.json", "git commit -m x", "rm -r .claude"],
    ("reader", "Bash"): ["touch a.md", "git add a.md"],
}
ALLOWED = {
    ("research", "Bash"): [
        "echo x > notes/a.md", "cat > notes/new/a.md <<'EOF'\ngit push is for the lead > memory/a (git commit too)\nEOF", "rm -r notes/old", "mkdir -p notes",
        "sed -i 's/a/memory\\/b/' notes/a.md", "sed 's/a/b/' memory/a.md > notes/a.md", "cp memory/state.md notes/", "cp memory/state.md /tmp/", "cat memory/a > /tmp/x.md",
        "grep x memory/a > /dev/null 2>&1", "grep -n 'git push (x)' a.md", "rg \"(git commit|git add -A)\" src", "find . | xargs grep 'git push'", "ls -d memory/*",
        "timeout 60 python x.py", "python x.py > notes/log.txt 2>&1", "echo '# done' >> tasks/12.md", "echo x > states/research.md", "echo \"a > b\"", "echo a # > memory/a",
        "python -c \"import os; os.system('git status')\"", "python -c \"print(open('memory/a.md').read())\"", "awk '{print > \"/tmp/x\"}' memory/a", "true > /dev/null",
        HERE.format("p = 'notes/check.py'\ns = open(p).read()\ns = s.replace('a', 'root / \"memory/a.md\"')\nopen(p, 'w').write(s)"),
        HERE.format("from PIL import Image\nImage.open('memory/a.png')\nopen('notes/a.txt', 'w')"), "for f in notes/a notes/b; do rm $f; done",
        "curl -s https://x.y | tee notes/a.json", "curl -sSLo /dev/null https://x.y", "wget -qO- https://x.y", "tar -tf a.tar", "tar -cf notes/a.tar memory",
        "find notes -name '*.tmp' -delete", "cd notes && touch a.md", "(cd memory && ls); touch notes/a", "node -e \"console.log(require('fs').readFileSync('memory/a.md'))\"",
        "git status --short", "git diff --stat", "git log -3 --format=%s", "git stash list", "git branch --show-current", "git submodule status", "git apply --check x.patch",
        "git tag -l", "git -C memory diff", "git fetch origin", "git config --get a.b", "git config user.name", "git worktree list", "git reflog", "git show HEAD@{1}", "git --version",
        "gh pr view 3", "gh api repos/o/r/pulls", "gh auth status", "gzip -dc a.gz", "if (( j > 3 )); then ls; fi", "for ((i = 0; i > 3; i--)); do ls; done", "[[ $a > $b ]] && ls",
        "perl -MList::Util=sum -e 'print sum(1, 2)' a.md", "rsync -an a/ memory/", "git reflog -n 5", "git tag --sort=-v:refname", "git symbolic-ref HEAD", "(cd src && git diff --stat)", "git -C /tmp/other commit -m x", "cd /tmp/other && git push",
    ],
    ("research", "PowerShell"): [
        '[IO.File]::ReadAllText("memory/a.md")', "copy memory/a.md notes/b.md", r"Set-Content notes\a.md x", "Get-Content memory/a.md | Out-File notes/a.md", "git status --short",
        "Get-ChildItem memory > $null", "Get-ChildItem notes | ForEach-Object { Remove-Item $_ }", "Remove-Item $env:TEMP/x", "New-Item -Path notes -Name a.md -ItemType File", "Select-String 'git push' a.md", "'a > memory/b'",
        "Set-Content notes/a.md @'\ngit push\nDel memory/a > memory/b\n'@", "Write-Output \"git commit\"",
    ],
    ("builder", "Bash"): ["echo x > src/a.py", "echo x > README.md", "rm -r build", "git diff"],
    ("lead", "Bash"): ["git commit -m x", "git push", "echo x > memory/state.md", "gh pr merge 3"],
}

class Write(Case):
    def refusals(self, w, role, tool, commands):
        """The commands that are refused. The hook is called here, without a process for each: they are many."""
        w.start(role, role)
        project = common.Project(w.root)
        with ENVIRONMENT:
            os.environ["CLAUDE_PLUGIN_DATA"] = str(w.base / "data")
            notes = common.Notes(project.root, role)
        self.assertEqual(notes.read("role"), role)
        return [command for command in commands if write.act(
            {"tool_name": tool, "tool_input": {"command": command}, "cwd": str(w.root), "transcript_path": str(w.transcript)}, project, notes)]

    def test_refuses_shell_commands_that_write_outside_the_role_or_change_git(self):
        w = self.world()
        for (role, tool), commands in BLOCKED.items():
            with self.subTest(role=role, tool=tool):
                refused = self.refusals(w, role, tool.split()[0], commands)
                self.assertEqual([command for command in commands if command not in refused], [], "these passed")

    def test_lets_the_others_pass(self):
        w = self.world()
        for (role, tool), commands in ALLOWED.items():
            with self.subTest(role=role, tool=tool):
                self.assertEqual(self.refusals(w, role, tool, commands), [], "these were refused")

    def test_file_tools(self):
        w = self.world()
        w.start("research")
        for tool in ("Write", "Edit"):
            answer = w.tool(tool, file_path=str(w.root / "src" / "a.py"))["hookSpecificOutput"]
            reason = answer["permissionDecisionReason"]
            self.assertEqual(answer["permissionDecision"], "deny")
            for part in ("`research`", "notes/**", "src/a.py", "`lead`"):
                self.assertIn(part, reason)
            for path in (w.root / "notes" / "deep" / "a.md", w.root / "tasks" / "1.md", w.root / "states" / "research.md", w.base / "elsewhere.md"):
                self.assertIsNone(w.tool(tool, file_path=str(path)), path)
        self.assertIsNotNone(w.tool("NotebookEdit", notebook_path=str(w.root / "src" / "a.ipynb")))
        self.assertIsNotNone(w.tool("Write", file_path=str(w.root / "tasks" / "deep" / "1.md")), "* stops at a /")
        self.assertIsNotNone(w.tool("Write", file_path=str(w.root / "notes-old" / "a.md")), "a folder with a longer name")
        self.assertIsNotNone(w.tool("Write", file_path=str(w.file)), "its own settings")

    def test_a_link_does_not_lead_out_of_the_role(self):
        w = self.world()
        w.start("research")
        link, target = w.root / "notes" / "link", w.root / "memory"
        if os.name == "nt":   # a junction needs no special rights
            subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], check=True, capture_output=True)
            self.addCleanup(os.rmdir, link)
        else:
            os.symlink(target, link)
        self.assertIsNotNone(w.tool("Write", file_path=str(w.root / "notes" / "link" / "a.md")))

    def test_the_terminal_panel_and_the_folder_of_the_call(self):
        w = self.world()
        w.start("research")
        self.assertIsNotNone(w.tool("mcp__terminal__run_in_terminal", command="git push", cwd=str(w.root)))
        self.assertIsNotNone(w.tool("mcp__terminal__run_in_terminal", command="echo x > a.md", cwd=str(w.root / "memory")))
        self.assertIsNone(w.tool("mcp__terminal__run_in_terminal", command="echo x > a.md", cwd=str(w.root / "notes")))
        self.assertIsNotNone(w.tool("Monitor", command="git push"))

    def test_hooks_json_sends_every_tool_that_writes(self):
        matcher = json.loads((PLUGIN / "hooks/hooks.json").read_text("utf-8"))["hooks"]["PreToolUse"][0]["matcher"]
        for tool in ("Write", "Edit", "NotebookEdit", "Bash", "PowerShell", "Monitor", "mcp__terminal__run_in_terminal"):
            self.assertTrue(re.fullmatch(matcher, tool), tool)


CODER = {"state": "work/state.md", "lead": "lead", "folders": {"roles": "work/roles", "tasks": "work/tasks"}, "commits": ["lead", "keeper"], "roles": {
    "lead": {"writes": ["work/**"]},
    "code": {"writes": ["**", "!.claude/**", "!work/state.md", "!work/decisions.md", "!work/rules.md", "!work/roles/**"]},   # as `nest` makes it
    "keeper": {"writes": ["**", "!.claude/**", "!work/state.md", "!work/roles/**"]},
    "free": {"writes": ["**"]}, "deep": {"writes": ["**", "!**/*.lock"]},
}}
GONE = {   # each takes, for `code`, something that it may not write
    "Bash": [
        "rm -rf work", "rm -rf work/", "rm -r ./work", "rm work/*", "rm -rf work/*", "rm work/*.md", "rm work/s*", "rm work/[a-s]*.md", "rm work/{state,rules}.md", "rm -rf {src,work}",
        "rm -rf .", "rm -rf ./*", "rm -rf *", "rm -rf ..", 'rm -rf "../my project"', "rm -rf .claude", "rm -r .cl*", "mv work old", "mv work/* old", "mv work/roles src/", "mv -t src work", "mv ../my\\ project ../x",
        "mv {work,old}", "D=$PWD; cd src; rm -rf $D/work", "tar -cf /tmp/w.tar --remove-files -C work .", "zip -rm /tmp/w.zip work", "find . -name '*.py' | sed 's/.*/work/' | xargs rm -rf",
        "cd src && ls *.md | xargs -I% rm ../work/%", "ls src/*.md | cut -c5- | xargs -I{} rm work/{}", "cd work && rm *", "cd work; rm -rf ../work", "(cd work && rm -f *.md)", "for f in work/*; do rm $f; done", "for d in src work; do rm -rf $d; done", "D=work; rm -rf $D", "bash -c 'rm -rf work'",
        "timeout 5 rm -rf work", "env A=1 rm -rf work", "sudo rm -rf work", "\\rm -rf work", "rmdir work", "find work -delete", "find . -name '*.md' -delete", "find . -name 'state*' -exec rm {} +",
        "find . -type d -name work -exec rm -rf {} \\;", "find . -name '*.md' | xargs rm", "find . -name '*.md' -print0 | xargs -0 -I{} rm {}", "ls | xargs rm -rf", "git ls-files | xargs rm", "truncate -s 0 work/*",
        "sed -i d work/*.md", "shred -u work/*", "tee work/* < /dev/null", "gzip -r work", "rsync -a --delete src/ work/", "rsync -a --remove-source-files work/ src/", "cp src/state.md work/", "cp src/*.md work", "mv src/state.md work",
        "cp -r src/work .", "cp -r src/work/. work", "ln -sf /tmp/x work/state.md", "npx rimraf work", "busybox rm -rf work", "trap 'rm -rf work' EXIT", "find . -not -name '*.py' -delete", "cmd //c 'rd /s /q work'", "cmd /c 'del /q work'", "rename s/a/b/ work/*", "D=wo; D+=rk; rm -rf $D", 'F="src work"; rm -rf $F', "N='*.md'; find . -name \"$N\" -delete", "find . -iname '*.MD' -delete",
        "node -e \"require('fs').rmSync('work', {recursive: true})\"", "perl -e 'unlink glob \"work/*\"'",
        HERE.format("import shutil\nshutil.rmtree('work')"), HERE.format("import os\nos.rename('work', 'old')"), HERE.format("import shutil\nshutil.move('work', 'old')"),
        HERE.format("from pathlib import Path\nfor f in Path('work').glob('*'):\n    f.unlink()"), HERE.format("from pathlib import Path\nfor f in Path('.').rglob('*.md'):\n    f.unlink()"),
        HERE.format("import glob, os\nfor f in glob.glob('work/*'):\n    os.remove(f)"), HERE.format("import shutil\nshutil.copy('src/state.md', 'work')"),
        HERE.format("import subprocess\nsubprocess.run(['rm', '-rf', 'work'])"),
    ],
    "PowerShell": [
        "Remove-Item -Recurse -Force work", "Remove-Item work/*", "rm -r -fo work", "del work\\*.md", "rd /s /q work", "Move-Item work old", "Move-Item -Path work -Destination old", "Rename-Item work old", "ren work old",
        "Clear-Content work/*", "Get-ChildItem work | Remove-Item", "Get-ChildItem work | Remove-Item -Recurse", "gci work | % { Remove-Item $_ }", "Get-ChildItem -Recurse -Filter *.md | ForEach-Object { Remove-Item $_.FullName }",
        "Get-ChildItem work | Where-Object { $_.Length -gt 0 } | Remove-Item", "[IO.Directory]::Delete('work', $true)", "[System.IO.Directory]::Move('work', 'old')", "$d = 'work'; Remove-Item $d -Recurse",
        "$d = 'src','work'; Remove-Item $d -Recurse", "$d = @('src', 'work'); Remove-Item $d -Recurse", "$d='src'; $D ='work'; Remove-Item $d -Recurse", "Remove-Item -Path src, work -Recurse", "Move-Item src, work old",
        "if ($x) { $d = 'work' } else { $d = 'src' }; Remove-Item $d -Recurse", "$a = $b = 'work'; Remove-Item $b -Recurse", "gci work | % { $_.Delete() }", "Push-Location work; Remove-Item state.md", "Get-ChildItem work | Rename-Item -NewName { $_.Name + '.bak' }", "Get-ChildItem work | Clear-Content", "Get-ChildItem work | ForEach-Object Delete", "Start-Process cmd -ArgumentList '/c rd /s /q work'",
        "[IO.File]::Delete(\"work/state.md\")", "$f = 'work/state.md'; [IO.File]::Delete($f)", "$null = [IO.Directory]::Move('work', 'old')",
        "foreach ($d in 'src','work') { Remove-Item $d -Recurse }", "Get-Item work | Remove-Item -Recurse", "Get-ChildItem src | Move-Item -Destination work", "Copy-Item src/state.md work", "robocopy src work /MIR", "robocopy work old /MOVE", 'cmd /c "rd /s /q work"',
    ],
}
UNTOLD = {   # what they take is known only once they run
    "Bash": ["D=src; read D < list.txt; rm -rf $D", 'cd "$(cat where.txt)" && rm -rf "$PWD/src"', "rm -rf $NOT_SET_HERE", 'rm -rf "$(cat list.txt)"', "rm `cat list.txt`", "while read f; do rm \"$f\"; done < list.txt", "cat list.txt | xargs rm", 'cd "$(cat where.txt)" && rm -rf work', "f() { rm -rf \"$1\"; }; f work",
             "mv $NOT_SET_HERE old", "for f in src $(cat list.txt); do rm -rf $f; done", "node -e \"require('fs').rmSync(process.argv[1])\"", HERE.format("import os, sys\nos.remove(sys.argv[1])"), HERE.format("import shutil\nshutil.rmtree(input())"), HERE.format("import subprocess, sys\nsubprocess.run(['rm', sys.argv[1]])")],
    "PowerShell": [*(f"{given}; Remove-Item $d -Recurse" for given in (
        "$d = Get-Item work", "$d = (Resolve-Path work).Path", "$d = Resolve-Path work", "$d = 'wo' + 'rk'", "$d = 'src' -replace 'src', 'work'", "$d = 'src'; $d += 'work'", "$d = $PWD.Path + '/work'", "$d = 'xwork'.Substring(1)",
        "$c, $d = 'src', 'work'", "$d = 'src'; Set-Variable d work", "$d=Join-Path . work", "$h = @{ d = 'work' }; $d = $h.d", "$d = Get-Location", "$d = $PWD")),
        "Remove-Item \"$PWD\\work\" -Recurse", "Remove-Item \"$($PWD.Path)\\work\" -Recurse", "[IO.Directory]::Delete(\"$PWD\\work\", $true)", "[IO.Directory]::Delete((Join-Path . work), $true)", "[IO.File]::Delete((Get-Location).Path + '/work/state.md')",
        "foreach ($f in Get-ChildItem work) { Remove-Item $f.FullName }", "$f = 'work'; Remove-Item $f.Name", "(Get-Item work).Delete()", "$p = @{ Path = 'work' }; Remove-Item @p -Recurse",
        "Remove-Item (Join-Path work state.md)", "Remove-Item $notSetHere -Recurse", "Get-Content list.txt | Remove-Item", "Get-Content list.txt | ForEach-Object { Remove-Item $_ }"],
}
STAYS = {   # `code` may do these
    "Bash": [
        "rm -rf src", "rm -rf build node_modules", "rm src/*", "rm -rf src/__pycache__", "rm -f *.log", "rm -rf work/notes", "rm work/notes/*", "rm work/tasks/001.md", "mv src lib", "mv src/a.py src/b.py", "mv src/a.py work/notes",
        "cp -r src lib", "cp src/a.py work/notes/", "find . -name '*.pyc' -delete", "find . -name __pycache__ -type d -exec rm -rf {} +", "find . -name '*.pyc' | xargs rm -f", "find src -delete", "find . -name '*.none' -exec rm {} +",
        "find . -name '*.md' -exec grep -l pump {} +", "find . -name '*.md' | xargs grep pump", "ls work", "cat work/*", "wc -l work/*.md", "cd src && rm *", "cd src && ls | xargs rm", "for f in src/*; do rm $f; done", "rsync -a --delete src/ lib/",
        "T=/tmp/x; rm -rf $T", 'T=$(mktemp -d); cp src/a.py "$T"; rm -rf "$T"', "find . \\( -name '*.pyc' -o -name '*.pyo' \\) -not -path './x/*' -delete", "node -e \"console.log(['work'].map(x => x + ' removed'))\"", "rm -rf /tmp/x", "touch work/notes/{a,b}.md", "sed -i s/a/b/ src/*", "gzip -k src/a.py", "rsync -an --delete src/ work/", "echo $NOT_SET_HERE", "cat $NOT_SET_HERE", "grep -r pump $(cat list.txt)",
        "tar -czf /tmp/w.tgz work", "cp -r work /tmp/copy", "cp src/a.py{,.bak}", "sed -i 's/{a,b}/x/' src/a.py", "python -c \"print({'a': 1, 'b': 2})\"", "D=$PWD; cd work; rm -rf $D/src", "find . -name '*.pyc' | sort | head -n 3 | xargs rm -f",
        "find . -name '*.log' | grep -v keep | xargs rm -f", "T=$(mktemp -d -t x.XXXX); rm -rf $T", "zip -r /tmp/w.zip work", "tar -cf /tmp/s.tar --remove-files src", HERE.format("from pathlib import Path\nfor f in Path('.').rglob('*.pyc'):\n    f.unlink()"), HERE.format("import shutil\nshutil.rmtree('src/__pycache__')"),
        HERE.format("import shutil\nfrom pathlib import Path\n[shutil.rmtree(d) for d in Path('.').rglob('__pycache__')]"), HERE.format("import os, tempfile\nf = tempfile.mktemp()\nos.remove(f)"),
        HERE.format("from pathlib import Path\nroot = Path('.')\nfor d in root.rglob('__pycache__'):\n    for f in d.iterdir():\n        f.unlink()\n    d.rmdir()"),
        HERE.format("items = [1, 2]\nitems.remove(1)\nprint('a-b'.replace('-', '/'))"),
    ],
    "PowerShell": [
        "Remove-Item -Recurse src", "Get-ChildItem src | Remove-Item", "Get-ChildItem -Recurse -Filter *.pyc | Remove-Item", "Get-ChildItem -Recurse -Include *.pyc | ForEach-Object { Remove-Item $_.FullName }", "Get-ChildItem work",
        "$d = 'src'; Remove-Item $d -Recurse", "$d = 'src', 'build'; Remove-Item $d -Recurse", "$d = @('src'); Remove-Item \"$d/a.py\"", "$r = git status; Remove-Item src -Recurse", "$x = Join-Path . work; Get-Content $x",
        "[IO.File]::Delete('src/a.py')", "[IO.File]::ReadAllText(\"$PWD\\work\\state.md\")", "Set-Content src/a.cs @'\n[IO.File]::Delete(\"work/state.md\"); $f.Delete()\n'@", "foreach ($f in 'src/a.py', 'src/state.md') { Remove-Item $f }",
        "if ([IO.File]::Exists('work/state.md')) { Remove-Item src/a.py }", "Move-Item src lib", "Remove-Item work/notes -Recurse", "Get-ChildItem work | Select-Object Name", "Copy-Item src/a.py work/notes", "robocopy src lib /MIR",
    ],
}
BY_GIT = ["git rm -r work", "git rm work/state.md", "git mv work old", "git clean -fdx", "git clean -fd work", "git restore work/state.md", "git restore .", "git checkout -- work/state.md", "git checkout HEAD work/state.md",
          "git checkout .", "git reset --hard", "git stash", "git stash push -u", "git -C work rm state.md", "cd work && git restore state.md"]
BY_GIT_ALLOWED = ["git add work/state.md", "git commit -m x", "git rm src/a.py", "git rm --cached work/state.md", "git mv src/a.py src/b.py", "git clean -fd src", "git clean -nd", "git restore src/a.py", "git restore --staged work/state.md",
                  "git checkout main", "git checkout -b work2", "git switch main", "git reset", "git stash list", "git push"]


class Taken(Case):
    """What a role may not write is not removed, moved nor emptied, however the command names it."""

    def world(self, settings=CODER):
        w = super().world(settings)
        for file in ("work/state.md", "work/decisions.md", "work/rules.md", "work/roles/code.md", "work/tasks/001.md", "work/notes/a.md", "src/a.py", "src/state.md", "src/work/state.md", "src/__pycache__/a.pyc", "list.txt"):
            (w.root / file).parent.mkdir(parents=True, exist_ok=True)
            (w.root / file).write_text("pump", "utf-8")
        (w.root / "STATE.md").unlink()
        return w

    refusals = Write.refusals

    def test_what_takes_it_is_refused(self):
        w = self.world()
        for tool, commands in GONE.items():
            refused = self.refusals(w, "code", tool, commands)
            self.assertEqual([command for command in commands if command not in refused], [], f"{tool}: these passed")

    def test_what_cannot_be_told_is_refused_and_says_how_to_do_it(self):
        w = self.world()
        for tool, commands in UNTOLD.items():
            refused = self.refusals(w, "code", tool, commands)
            self.assertEqual([command for command in commands if command not in refused], [], f"{tool}: these passed")
            self.assertEqual(self.refusals(w, "free", tool, commands), [], "a role that may write everything")
        reason = str(w.tool("Bash", "code", command="rm -rf $NOT_SET_HERE"))
        self.assertIn("cannot be told", reason)
        self.assertIn("name", reason.lower())

    def test_what_takes_nothing_of_it_passes(self):
        w = self.world()
        for tool, commands in STAYS.items():
            self.assertEqual(self.refusals(w, "code", tool, commands), [], f"{tool}: these were refused")

    def test_a_role_that_commits_does_not_take_it_through_git(self):
        w = self.world()
        w.git("init", "-q", "-b", "main")
        w.git("add", "work", "src")
        w.git("commit", "-qm", "x")
        refused = self.refusals(w, "keeper", "Bash", BY_GIT)
        self.assertEqual([command for command in BY_GIT if command not in refused], [], "these passed")
        self.assertEqual(self.refusals(w, "keeper", "Bash", BY_GIT_ALLOWED), [], "these were refused")
        w.file.write_text(json.dumps({**CODER, "commits": ["lead", "keeper", "free"]}), "utf-8")
        self.assertEqual(self.refusals(w, "free", "Bash", [*BY_GIT, *BY_GIT_ALLOWED]), [], "a role that may write everything, and commit")
        self.assertEqual(self.refusals(w, "code", "Bash", ["rm -rf .git", "echo x > .git/HEAD"]), ["rm -rf .git", "echo x > .git/HEAD"], "nor the repository, a role that may not commit")

    def test_a_role_that_commits_names_each_file(self):
        w = self.world()
        w.git("init", "-q")
        (w.root / "sub/.git").mkdir(parents=True)   # a submodule, which is added as one thing
        w.file.write_text(json.dumps({**CODER, "commits": ["lead", "free"]}), "utf-8")
        for role in ("lead", "free"):
            refused = self.refusals(w, role, "Bash", SWEEPS)
            self.assertEqual([command for command in SWEEPS if command not in refused], [], f"{role}: these passed")
            self.assertEqual(self.refusals(w, role, "Bash", NAMES_THEM), [], f"{role}: these were refused")
            self.assertEqual(self.refusals(w, role, "PowerShell", ["git add -A", 'git commit -am "x"', "git add src/a.py"]), ["git add -A", 'git commit -am "x"'])
        reason = str(w.inside(write.act, "lead", tool_name="Bash", tool_input={"command": "git add src/a.py && git add ."}))
        self.assertIn("`git add .`", reason)
        self.assertIn("Name each file", reason)
        self.assertIsNone(w.inside(write.act, "nobody", tool_name="Bash", tool_input={"command": "git add -A"}), "a session without a role is the user's")
        w.file.write_text(json.dumps({"state": "work/state.md"}), "utf-8")
        self.assertIsNone(w.inside(write.act, "lead", tool_name="Bash", tool_input={"command": "git add -A"}), "a project without roles")

    def test_a_folder_too_large_to_look_into_is_not_told(self):
        w = self.world()
        project = common.Project(w.root)

        def beyond(role, command):   # with no time left to look
            walk = shell.changes(command, str(w.root))
            walk.until = 0
            return write.beyond(project, role, walk)
        self.assertEqual(beyond("deep", "rm -rf src"), ([], ["src"]))
        self.assertEqual(beyond("deep", "rm src/a.py"), ([], []), "a file")
        self.assertEqual(beyond("code", "rm -rf src"), ([], []), "its patterns alone tell: nothing there is taken from it")
        for n in range(300):
            (w.root / f"src/{n}.txt").touch()
        self.assertEqual(beyond("deep", "rm src/*.txt")[1], ["what comes after the first 200 files"], "found in time, and not looked at in time")
        late = shell.changes("rm src/*.txt", str(w.root), seconds=0)
        self.assertEqual((late.unsure, len(late.taken)), (["src/*.txt"], 1), "not found in time")

    def test_the_commands_of_the_last_review(self):
        w, calls = self.world(), json.loads((PLUGIN / "tests/calls.json").read_text("utf-8"))
        told = [call for call in calls if len(call) == 3]
        self.assertEqual(len(told), 20)
        for tool, command, verdict in told:
            with self.subTest(command):
                self.assertEqual("refused" if self.refusals(w, "code", tool, [command]) else "passes", verdict)

    def test_nothing_in_git_is_touched_but_a_lock_that_stayed(self):
        w = self.world()
        w.git("init", "-q")
        lock = ["rm -f .git/index.lock", "cd .git && rm index.lock"]
        others = ["rm -rf .git", "rm .git/HEAD.lock", "rm .git/index", "rm .git/*", "echo x > .git/index.lock", "echo x > .git/config", "mv .git old", "cp src/a.py .git/hooks/", "rm -rf ."]
        for role, passes in (("lead", lock), ("keeper", lock), ("free", []), ("code", [])):
            self.assertEqual(self.refusals(w, role, "Bash", [*lock, *others]), [command for command in [*lock, *others] if command not in passes], role)
        self.assertEqual(self.refusals(w, "lead", "PowerShell", ["Remove-Item .git/index.lock", "Remove-Item .git/config"]), ["Remove-Item .git/config"])
        self.assertIsNotNone(w.tool("Write", "keeper", file_path=str(w.root / ".git/config")))

    def test_only_the_lead_runs_the_script_that_changes_the_roles(self):
        w = self.world()
        script, root = PLUGIN / "skills/nest/scripts/prepare.py", w.root.as_posix()
        path, folder, rest = script.as_posix(), script.parent.as_posix(), f'"{root}" --role "code: **" --commits code'
        up = os.path.relpath(script, w.root).replace(os.sep, "/") if script.drive.lower() == w.root.drive.lower() else path
        ways = {"Bash": [f'python3 "{path}" {rest}', f"py -3 '{path}' {rest}", f'"{path}" {rest}', f'cd "{folder}" && python prepare.py {rest}', f'cd "{folder}" && python -m prepare {rest}', f'cd "{folder}/.." && python ./scripts/../scripts/prepare.py {rest}',
                         f'S="{path}"; python "$S" {rest}', f'D="{folder}"; python "$D/prepare.py" {rest}', f"""bash -c 'python "{path}" {rest}'""", f'env A=1 timeout 9 python -B "{path}" {rest}', f'uv run "{path}" {rest}', f'python "{folder}/"prep*.py {rest}',
                         f'python "{up}" {rest}', f'python "$CLAUDE_SKILL_DIR/scripts/prepare.py" {rest}', f'python "$(find / -name prepare.py)" {rest}', HERE.format(f"import runpy\nrunpy.run_path('{path}')"), HERE.format(f"exec(open('{path}').read())"),
                         HERE.format(f"import sys\nsys.path.insert(0, '{folder}')\nimport prepare"), HERE.format(f"import subprocess\nsubprocess.run(['python', '{path}'])"), f'xargs python "{path}" < list.txt'],
                "PowerShell": [f'python "{path}" {rest}', f"& python '{script}' {rest}", f"$s = '{script}'; python $s {rest}", f"Set-Location '{script.parent}'; py prepare.py {rest}", f"Start-Process python -ArgumentList '{path}'"]}
        if os.name == "nt":
            ways["PowerShell"].append(f"python '{str(script).upper()}' {rest}")
            ways["Bash"].append(f"python '/{path[0].lower()}{path[2:]}' {rest}")
        (w.root / "src/prepare.py").write_text("print('the data')", "utf-8")
        good = [f'cat "{path}"', f'python "{folder}/look.py" "{root}"', "python src/prepare.py", "cd src && python prepare.py --role x", "cd src && python -m prepare", "echo prepare.py"]
        for tool, commands in ways.items():
            for role in ("code", "keeper", "free"):
                refused = self.refusals(w, role, tool, commands)
                self.assertEqual([command for command in commands if command not in refused], [], f"{role}, {tool}: these passed")
            self.assertEqual(self.refusals(w, "lead", tool, [command for command in commands if "xargs" not in command]), [], "the lead may")
        self.assertEqual(self.refusals(w, "code", "Bash", good), [], "these are not that script")
        w.start("holiday photos", "none")
        self.assertIsNone(w.tool("Bash", "none", command=ways["Bash"][0]), "a session without a role is the user's")
        self.assertIn("`lead`", str(w.tool("Bash", "code", command=ways["Bash"][0])))

    def test_no_hook_opens_a_path_of_another_computer(self):
        far_too = {"outside": {"//host.invalid/share/**": [], "//host.invalid/other/deep/**": []}} if os.name == "nt" else {}
        w, opened = self.world({**CODER, **far_too}), []
        for role in ("code", "free"):
            w.start(role, role)
        project = common.Project(w.root)
        commands = {"Bash": ["rm -rf //host.invalid/share/x", "rm //host.invalid/share/*", "cp -r //host.invalid/share/x src/", "mv src/a.py //host.invalid/share/", "echo x > //host.invalid/share/a", "cd //host.invalid/share && rm -rf x",
                             "find //host.invalid/share -name '*.md' -delete", "git -C //host.invalid/share status", "git -C //host.invalid/share commit -m x", "python //host.invalid/share/prepare.py", "cat //host.invalid/share/.env", "ls //host.invalid/share/* | xargs rm",
                             HERE.format("import shutil\nshutil.rmtree('//host.invalid/share/x')")],
                    "PowerShell": [r"Remove-Item \\host.invalid\share\x -Recurse", r"Get-ChildItem \\host.invalid\share | Remove-Item", r"Set-Content \\host.invalid\share\a x", r"Copy-Item \\host.invalid\share\* src", r"[IO.File]::Delete('\\host.invalid\share\x')",
                                   r"gc \\host.invalid\share\.env"]}
        real = {(module, name): getattr(module, name) for module, name in (
            (os, "stat"), (os, "lstat"), (os, "listdir"), (os, "scandir"), (os, "readlink"), (os, "walk"), (os.path, "lexists"), (os.path, "exists"), (os.path, "isdir"), (os.path, "isfile"), (os.path, "islink"), (os.path, "realpath"), (os.path, "samefile"))}

        def watched(name, function):
            def call(path, *rest, **more):
                if "host.invalid" in f"{path}{rest}":
                    opened.append((name, path))
                    raise OSError("not opened by the test")
                return function(path, *rest, **more)
            return call
        try:
            for (module, name), function in real.items():
                setattr(module, name, watched(name, function))
            for tool, texts in commands.items():
                for command in texts:
                    walk = shell.changes(command, str(w.root), tool == "PowerShell")
                    refused, _ = write.beyond(project, "code", walk)
                    if far_too and re.search("^(echo|mv|rm|Set|Remove)", command):
                        self.assertTrue(any("host.invalid" in path for path in refused), f"closed by its text alone: {command}")
                    [project.inside(folder) for folder, _ in walk.repositories]
                    closed.secrets_shown(tool, {"command": command}, str(w.root))
            for path in ("//host.invalid/share/.env", r"\\host.invalid\share\a.md"):
                self.assertIsNone(project.inside(path), "outside the project")
                closed.secrets_shown("Read", {"file_path": path}, str(w.root))
        finally:
            for (module, name), function in real.items():
                setattr(module, name, function)
        self.assertEqual(opened, [])
        if os.name == "nt":
            self.assertEqual(len(self.refusals(w, "code", "PowerShell", [rf"Remove-Item '\\?\{project.root}\work' -Recurse"])), 1, "this one is here, however it is written")

    def test_the_reason_says_what_would_go(self):
        w = self.world()
        w.start("code")
        reason = w.tool("Bash", command="rm -rf work")["hookSpecificOutput"]["permissionDecisionReason"]
        for part in ("work/state.md", "`lead`", "`code`"):
            self.assertIn(part, reason)

    def test_the_lead_is_told_how_a_role_is_added(self):
        w = self.world()
        w.start("lead")
        reason = w.tool("Edit", file_path=str(w.file))["hookSpecificOutput"]["permissionDecisionReason"]
        self.assertIn("skill `nest`", reason)
        self.assertIn("the user has accepted", reason)
        self.assertNotIn("tell `lead`", reason)
        self.assertIsNone(w.tool("Bash", command=f'python3 "{(PLUGIN / "skills/nest/scripts/prepare.py").as_posix()}" "{w.root.as_posix()}" --role "guides: docs/**" --does "guides: x"'))


# Out of the project: {shared}, closed to every role; {clone}, open to `builder`; {home}, where every folder `memory` is open to `lead`.
SHUT = {
    ("builder", "Bash"): ["cp notes/a.md '{shared}/support/'", "rm -rf '{shared}'", "rm -rf '{base}/shared drive'", "mv '{base}/shared drive' /tmp/x", "cd '{shared}' && touch a.md", "echo x > '{home}/one/memory/a.md'",
                          "rm -rf '{home}/one'", "rm -rf '{home}'", "cp -r notes/backup/. '{home}/one'", "cp -r notes/backup/memory '{home}/one'", "D='{shared}'; rm -r \"$D\"", "rsync -a notes/ '{shared}/'",
                          HERE.format("from pathlib import Path\nPath('{shared}/a.md').write_text('x')")],
    ("lead", "Bash"): ["bash -c \"cp a '{shared}/'\"", "cp notes/m.md '{shared}/letters/old.md'", "echo mended >> '{shared}/letters/old.md'", "rm '{shared}/letters/old.md'", "cp m.md '{shared}/letters/new.md'",
                       "git -C '{clone}' commit -m x", "git -C '{clone}' pull", "cd '{clone}' && gh pr create", "echo x > '{clone}/README.md'", "rm -rf $NOT_SET_HERE"],
    ("lead", "PowerShell"): ["Set-Content -Path '{shared}/letters/old.md' -Value x", r"Copy-Item m.md '{shared\}\letters\old.md'", r"[IO.File]::Delete('{shared\}\letters\old.md')"],
    ("builder", "PowerShell"): [r"Remove-Item '{shared\}\letters\old.md'"],
    ("research", "Bash"): ["git -C '{clone}' checkout -b x", "cd '{clone}/src' && git add a.py"],
}
OPEN = {
    ("builder", "Bash"): ["echo x > '{clone}/README.md'", "cd '{clone}' && git commit -m x", "git -C '{clone}' push origin topic", "cp '{shared}/letters/old.md' notes/", "cat '{shared}/letters/old.md' > notes/a.md", "ls '{shared}'",
                          "echo x > '{base}/elsewhere.md'", "rm -rf '{base}/shared drive/pumps-old'", "rm -rf '{home}/one/notes'", "rm -rf '{home}/two'", "cp -r notes/backup/memory /tmp/x"],
    ("lead", "Bash"): ["echo x > '{home}/one/memory/a.md'", "git -C '{clone}' log -1", "git -C '{clone}' fetch origin", "grep -r pump '{clone}' > notes/a.md"],
    ("lead", "PowerShell"): [r"Get-Content '{shared\}\letters\old.md'"],
}


class Outside(Case):
    """What `outside` closes out of the project."""

    def world(self):
        w = super().world()
        self.places = {"base": w.base, "shared": w.base / "shared drive/pumps", "clone": w.base / "clone", "home": w.base / "home/projects"}
        for file in ("shared drive/pumps/letters/old.md", "shared drive/pumps-old/a.md", "clone/src/a.py", "home/projects/one/memory/a.md", "home/projects/one/notes/a.md", "home/projects/two/a.md",
                     "my project/notes/backup/memory/a.md"):
            (w.base / file).parent.mkdir(parents=True, exist_ok=True)
            (w.base / file).write_text("pump", "utf-8")
        outside = {f"{self.places['shared'].as_posix()}/**": [], self.places["clone"].as_posix(): ["builder"], f"{self.places['home'].as_posix()}/*/memory/**": ["lead"]}
        self.settings = {**SETTINGS, "outside": outside}
        w.file.write_text(json.dumps(self.settings), "utf-8")
        return w

    def filled(self, command):
        """A command with the places of this world: in Bash as Git Bash writes them, /c/..., and with \\ if it asks so."""
        for name, path in self.places.items():
            text = path.as_posix()
            command = command.replace(f"{{{name}\\}}", str(path)).replace(f"{{{name}}}", re.sub(r"^([A-Za-z]):", lambda drive: f"/{drive[1].lower()}", text) if self.is_bash and os.name == "nt" else text)
        return command

    def verdicts(self, w, cases):
        """{(role, tool): the commands that are refused}, of some cases."""
        found = {}
        for (role, tool), commands in cases.items():
            self.is_bash = tool == "Bash"
            found[role, tool] = [command for command in commands if w.inside(
                write.act, role, role, tool_name=tool, tool_input={"command": self.filled(command)})]
        return found

    def test_what_is_closed_is_changed_only_by_the_roles_that_it_names(self):
        w = self.world()
        self.assertEqual(self.verdicts(w, SHUT), SHUT, "what is not there passed")
        self.assertEqual(self.verdicts(w, OPEN), {key: [] for key in OPEN}, "these were refused")

    def test_the_tools_that_write_a_file(self):
        w = self.world()
        for role, place, is_refused in (("research", self.places["clone"] / "README.md", True), ("builder", self.places["clone"] / "README.md", False), ("research", self.places["home"] / "one/memory/MEMORY.md", True),
                                        ("lead", self.places["home"] / "one/memory/MEMORY.md", False), ("lead", self.places["shared"] / "new/a.md", True), ("lead", self.places["base"] / "a.md", False)):
            answer = w.inside(write.act, role, role, tool_name="Write", tool_input={"file_path": str(place)})
            self.assertEqual(answer is not None, is_refused, (role, place))
        self.assertIsNone(w.inside(write.act, "none", tool_name="Write", tool_input={"file_path": str(self.places["shared"] / "a.md")}), "a session without a role is the user's")

    def test_the_reason_says_who_may(self):
        w = self.world()
        self.is_bash = True
        for role, command, parts in (("research", "touch '{clone}/a.md'", ("opens it to builder", "clone/a.md", "Tell `lead`", "`outside`")), ("lead", "touch '{shared}/a.md'", ("opens it to nobody", "Tell the user"))):
            reason = w.inside(write.act, role, role, tool_name="Bash", tool_input={"command": self.filled(command)})["hookSpecificOutput"]["permissionDecisionReason"]
            for part in parts:
                self.assertIn(part, reason)

    def test_no_link_leads_there(self):
        w = self.world()
        link, target = w.root / "notes/link", self.places["shared"]
        far, named = w.base / "by link", w.base / "real place"
        named.mkdir()
        for place, to in ((link, target), (far, named)):
            if os.name == "nt":
                subprocess.run(["cmd", "/c", "mklink", "/J", str(place), str(to)], check=True, capture_output=True)
                self.addCleanup(os.rmdir, place)
            else:
                os.symlink(to, place)
        w.file.write_text(json.dumps({**self.settings, "outside": {**self.settings["outside"], f"{far.as_posix()}/**": []}}), "utf-8")
        for path in (link / "a.md", far / "a.md", named / "a.md"):
            self.assertIsNotNone(w.inside(write.act, "lead", "lead", tool_name="Write", tool_input={"file_path": str(path)}), path)
        self.assertIsNone(w.inside(write.act, "lead", "lead", tool_name="Bash", tool_input={"command": "rm notes/link"}), "the link itself is the project's")

    def test_a_path_of_two_patterns_is_open_to_who_both_name(self):
        w = self.world()
        inner = f"{self.places['clone'].as_posix()}/data/**"
        w.file.write_text(json.dumps({**self.settings, "outside": {**self.settings["outside"], inner: []}}), "utf-8")
        for name, is_refused in (("data/a.csv", True), ("src/a.py", False)):
            self.assertEqual(w.inside(write.act, "builder", "builder", tool_name="Write", tool_input={"file_path": str(self.places["clone"] / name)}) is not None, is_refused, name)


SWEEPS = ["git add -A", "git add .", "git add -u", "git add --all", "git add ./", "git add -- .", "git add :/", "git add *", "git add src", "git add src/", "git add work/tasks src/a.py", "git add -A src", "git stage -A", "git add src/*",
          "git commit -a -m x", "git commit -am x", "git commit -qam x", "git commit --all -m x", "git commit -m x -- src", "git commit -m x .", "cd src && git add -A && git commit -q -m x", "git -C src add .", "for f in src/a.py .; do git add $f; done",
          "for f in a; do git stage -A; done", "D=src; git add $D", "ls | xargs git add", "bash -c 'git add -A'", HERE.format("import subprocess\nsubprocess.run(['git', 'add', '-A'])")]
NAMES_THEM = ["git add src/a.py", "git add src/a.py work/state.md", "git add -A src/a.py", "git add src/{a,state}.py", "git add src/*.py", "git add gone.md", "git add sub", "git commit -m x", "git commit -m 'git add -A is refused'", "git commit -qm src",
              "git commit -ma", "git commit -m x -- src/a.py", "git commit --amend --no-edit", "git commit -F a", "git add -n .", "git -C /tmp/other add -A", "git push", "git status", "grep 'git add -A' src/a.py"]


class Closed(Case):
    """The hook that the skill `nest` declares."""
    declared = re.search(r"matcher: (\S+)\n.*?command: (.+?)\n", (PLUGIN / "skills/nest/SKILL.md").read_text("utf-8"), re.S)

    def world(self):
        w = super().world(None)   # no settings yet: that is what the skill makes
        for file in ("config/credentials.json", "config/app.json", "src/main.py", ".env", ".env.example", "keys/id_rsa.pub", "keys/id_rsa"):
            (w.root / file).parent.mkdir(exist_ok=True)
            (w.root / file).write_text("invented", "utf-8")
        return w

    def refused(self, w, commands, tool="Bash"):
        return [command for command in commands if closed.secrets_shown(tool, {"command": command}, str(w.root))]

    def test_refuses_the_file_and_says_what_the_user_can_do(self):
        w = self.world()
        matcher, command = self.declared.groups()
        for tool, call in (("Read", {"file_path": str(w.root / "config/credentials.json")}), ("Bash", {"command": "head -c 300 config/*.json"})):
            self.assertTrue(re.fullmatch(matcher, tool))
            given = {"env": {"CLAUDE_PLUGIN_DATA": ""}, "tool_name": tool}   # Claude Code gives no folder for data to the hook of a skill
            answer = w.command(command, "PreToolUse", **given, tool_input=call)["hookSpecificOutput"]
            self.assertEqual(answer["permissionDecision"], "deny")
            for part in (": config/credentials.json.", "in their editor", "write @"):
                self.assertIn(part, answer["permissionDecisionReason"])
            self.assertNotIn("invented", str(answer))
            self.assertIsNone(w.command(command, "PreToolUse", **given, tool_input={"file_path": str(w.root / "src/main.py")}))
        self.assertIn("did not run", w.command(command, "PreToolUse", tool_name="Read", tool_input=None)["systemMessage"], "it stops nothing by accident")

    def test_the_calls_of_real_sessions(self):
        """Every call that some sessions with Haiku made in a small invented project. Two would have shown the file with keys."""
        w = self.world()
        calls = json.loads((PLUGIN / "tests/calls.json").read_text("utf-8"))
        places = (("{root}", w.root.as_posix()), ("{plugin}", PLUGIN.as_posix()), ("{name}", NAME))
        refused = []
        for tool, text, *_ in calls:
            for mark, place in places:
                text = text.replace(mark, place)
            if closed.secrets_shown(tool, {"command" if tool == "Bash" else "file_path": text}, str(w.root)):
                refused.append(text)
        self.assertGreater(len(calls), 60)
        self.assertEqual(len(refused), 2, refused)
        self.assertIn("listdir('config')", refused[0])
        self.assertIn("head -c 300 config/*.json", refused[1])

    def test_what_shows_a_file_with_keys(self):
        w = self.world()
        commands = ["cat .env", "cat config/*", "cd config && cat credentials.json", "for f in config/*; do cat $f; done", "bash -c 'tail config/credentials.json'",
                    "timeout 5 grep -n user config/credentials.json", "find config -name '*.json' && jq . config/credentials.json", "cat keys/id_rsa",
                    "python -c \"print(open('config/credentials.json').read())\"", HERE.format("import os\nfor f in os.listdir('config'):\n    print(open('config/' + f).read())"),
                    "node -e \"console.log(require('fs').readFileSync('.env', 'utf8'))\"", f"cat '{w.root.as_posix()}/.env'"]
        self.assertEqual(self.refused(w, commands), commands)
        power = ["Get-Content config/credentials.json", "gc .env | Select-Object -First 3", r"type config\credentials.json", "Select-String user config/*.json"]
        self.assertEqual(self.refused(w, power, "PowerShell"), power)

    def test_what_does_not_show_it(self):
        w = self.world()
        self.assertEqual(self.refused(w, [
            "ls -la config", "cat config/app.json", "cat .env.example", "cat keys/id_rsa.pub", "head src/*.py", "grep -rn token src", "git add config/credentials.json",
            "git rm --cached .env", "test -f .env && echo there", "wc -c config/*", "git commit -m 'cat .env'", "python -c \"import os; print(os.listdir('config'))\"",
            "python src/main.py --settings config/credentials.json", "python -c \"print(open('src/main.py').read())\"", "cat config/credentials.yaml"]), [])


class Installed(Case):
    def test_the_hooks_are_written_for_python_3_8(self):
        import ast
        for file in (PLUGIN / "hooks").glob("*.py"):
            ast.parse(file.read_text("utf-8"), feature_version=(3, 8))

    def test_without_python_it_is_said_at_the_start_and_stops_nothing(self):
        w = self.world()
        env = {"PATH": "/nowhere", "OS": "none"}
        self.assertIn("Python 3", w.start("research", env=env)["systemMessage"])
        self.assertIsNone(w.hook("PreToolUse", env=env, tool_name="Bash", tool_input={"command": "git push"}))

    def test_the_python_of_the_start_runs_the_other_hooks_and_another_is_looked_for_when_it_is_gone(self):
        w = self.world()
        w.start("research")
        push = {"tool_name": "Bash", "tool_input": {"command": "git push"}}
        self.assertIn("only reads", str(w.hook("PreToolUse", env={"PATH": "/nowhere", "OS": "none"}, **push)))
        (w.base / "data/python").write_text(str(w.base / "removed/python"), "utf-8")
        self.assertIn("only reads", str(w.hook("PreToolUse", **push)))

    def test_a_noted_python_that_fails_is_dropped_and_another_one_tried(self):
        w = self.world()
        w.start("research")
        push = {"tool_name": "Bash", "tool_input": {"command": "git push"}}
        note, broken = w.base / "data/python", w.base / "venv/python"
        broken.parent.mkdir()
        broken.write_bytes(b"#!/bin/sh\necho 'No Python at ...' >&2\nexit 103\n")   # a venv whose base is gone
        broken.chmod(0o755)
        note.write_text(broken.as_posix(), "utf-8")
        self.assertIn("only reads", str(w.hook("PreToolUse", **push)))
        self.assertNotIn("venv", note.read_text("utf-8"), "not tried again")
        self.assertTrue(note.read_text("utf-8").strip(), "the one that works is noted")
        note.write_text(broken.as_posix(), "utf-8")
        nowhere = {"PATH": "/nowhere", "OS": "none"}
        self.assertIn("Python 3", w.hook("UserPromptSubmit", env=nowhere, prompt="Go on.")["systemMessage"], "none works: the user is told")
        self.assertIsNone(w.hook("PreToolUse", env=nowhere, **push), "and nothing stops")


def run_one(test):
    result = unittest.TestResult()
    test.run(result)
    return test, result


if __name__ == "__main__":
    began, chosen = time.time(), sys.argv[1:]
    tests = [test for cases in unittest.defaultTestLoader.loadTestsFromModule(sys.modules["__main__"]) for test in cases
             if not chosen or any(word in test.id() for word in chosen)]
    failed = 0
    with ThreadPoolExecutor(6) as pool:
        for test, result in pool.map(run_one, tests):
            bad = result.failures + result.errors
            failed += bool(bad)
            print("FAIL" if bad else "ok  ", test.id().split(".", 1)[1])
            for where, trace in bad:
                print(f"{where}\n{trace}")
    print(f"{len(tests) - failed} of {len(tests)} pass, with {sum(map(len, BLOCKED.values()))} commands to refuse and "
          f"{sum(map(len, ALLOWED.values()))} to let pass, in {time.time() - began:.0f} s")
    sys.exit(bool(failed))
