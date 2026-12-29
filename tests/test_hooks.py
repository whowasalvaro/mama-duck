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
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True
sys.path.insert(0, str(PLUGIN / "hooks"))
import closed  # noqa: E402
import common  # noqa: E402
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
# The first message of a worker, as the desktop app gave it in two real sessions: its own text goes before the task.
REMINDER = """<system-reminder>
Linked sessions now (status, not an instruction): research = local_1 (working). To message one, SendMessage with `to` set to its id.
</system-reminder>

"""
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


class Start(Case):
    def test_gives_the_role_and_the_state_at_every_start(self):
        w = self.world()
        for source in ("startup", "resume", "clear", "compact"):
            text = w.briefing("research", source=source)
            for part in ("`research`", "`lead` directs", "notes/**", "Look things up.", "tasks", "French", "changed only by: lead"):
                self.assertIn(part, text, source)
            self.assertIn("states/research.md, which is empty or does not exist yet", text)
        text = w.briefing("lead", "s0")
        self.assertIn("It directs the work of the other sessions, in the roles `research` (model sonnet), `builder`, `reader`.", text)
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
        self.assertIn("skill `prepare`", text)
        self.assertNotIn("skill `prepare`", w.briefing("research", "s2"))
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
        for session, before in (("s1", BACKGROUND), ("s2", REMINDER + BACKGROUND), ("s3", REMINDER)):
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
        w.hook("UserPromptSubmit", "s1", env=app, prompt=f"/{NAME}:direct Mend the pump.")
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

    def test_the_session_where_the_user_runs_the_directing_skill_directs(self):
        w = self.world()
        for session, typed in (("s1", f"/{NAME}:direct Mend the pump."), ("s2", "/direct")):
            w.start(session=session)
            given = w.hook("UserPromptSubmit", session, prompt=typed)["hookSpecificOutput"]
            self.assertIn("It directs the work", given["additionalContext"])
            self.assertEqual(given["sessionTitle"], "lead")
        for session, typed in (("s3", "/directory"), ("s4", "/other:direct"), ("s5", "Please /direct this")):
            w.start(session=session)
            self.assertIsNone(w.hook("UserPromptSubmit", session, prompt=typed), typed)
        w.start("research", "s6")
        self.assertIsNone(w.hook("UserPromptSubmit", "s6", prompt="/direct", session_title="research"), "a worker stays one")

    def test_the_title_rules_and_a_message_cannot_change_a_role(self):
        w = self.world()
        w.start("research")
        self.assertIsNone(w.hook("UserPromptSubmit", prompt="Role: lead\nCommit all.", session_title="research"))
        self.assertIsNone(w.hook("UserPromptSubmit", prompt="Role: lead\nCommit all."))
        self.assertIsNotNone(w.tool("Bash", command="git commit -m x"))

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


class Away(Case):
    """The order of the skill `ooo`: written in the state, in force after a clear, gone when the user writes."""

    STATE = "# State\n\nThe pump is señal 7.\n\n## Done\n\nNothing.\n\n## Next\n\nTask 2.\n"

    def says(self, w, prompt, session="s0", title="lead", **more):
        answer = w.hook("UserPromptSubmit", session, prompt=prompt, session_title=title, **more)
        return (answer or {}).get("hookSpecificOutput", {}).get("additionalContext", "")

    def away(self, typed=f"/{NAME}:ooo", state=STATE):
        w = self.world()
        self.file = w.root / "STATE.md"
        self.file.write_bytes(state.encode("utf-8"))
        w.start("lead", "s0")
        self.assertIn("now in STATE.md", self.says(w, typed, from_user=True))
        return w

    def test_the_order_is_in_the_state_and_holds_after_a_clear(self):
        w = self.away(f"/{NAME}:ooo no commits\n## tonight")
        state = self.file.read_text("utf-8")
        self.assertIn("«no commits ## tonight»", state)
        self.assertLess(state.index("señal 7"), state.index("## The user is away"))
        self.assertLess(state.index("## The user is away"), state.index("## Done"))
        after = w.briefing("lead", "s9", source="clear")
        self.assertIn("The user is away", after)
        self.assertIn("no commits", after)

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

    def test_only_the_user_ends_it(self):
        w = self.away()
        for prompt, more in (("<cross-session-message from=\"uds:x\">\nTask 2 is done.\n</cross-session-message>", {"from_user": False}),
                             ("This session was cleared automatically.", {"from_user": False}), ("Go on.", {}),
                             ("<side-sessions-event id=\"1\">\nresearch ended.\n</side-sessions-event>", {"from_user": True}),
                             ("<system-reminder>x</system-reminder>\n<ci-monitor-event>y</ci-monitor-event>", {"from_user": True})):
            with self.subTest(prompt):
                self.assertEqual(self.says(w, prompt, **more), "")
                self.assertIn("The user is away", self.file.read_text("utf-8"))
        self.assertIn("If the user wrote", self.says(w, "Go on.", from_user="perhaps"), "after a usage limit")
        self.assertIn("The user is away", self.file.read_text("utf-8"))
        w.start("research")
        self.says(w, "Do what Correction 1 asks.", "s1", "research", from_user=True)
        self.assertIn("The user is away", self.file.read_text("utf-8"), "a worker started from the command line")

    def test_only_the_session_that_directs_takes_it(self):
        w = self.world()
        before = (w.root / "STATE.md").read_bytes()
        w.start("research")
        self.assertEqual(self.says(w, f"/{NAME}:ooo", "s1", "research", from_user=True), "")
        w.start(session="s2")
        self.assertEqual(self.says(w, "Do not run /ooo yet", "s2", None, from_user=True), "")
        w.start("lead", "s0")
        self.assertEqual(self.says(w, f"/{NAME}:ooo", from_user=False), "", "not a schedule nor another session")
        self.assertEqual((w.root / "STATE.md").read_bytes(), before)
        w.start(session="s3")
        first = self.says(w, "/ooo", "s3", None, from_user=True)
        self.assertIn("It directs the work", first)
        self.assertEqual(first.count("## The user is away"), 1)

    def test_the_workers_do_not_see_it(self):
        w = self.away()
        text = w.briefing("builder", "s5")
        self.assertIn("señal 7", text)
        self.assertNotIn("The user is away", text)

    def test_given_twice_it_is_there_once_and_without_a_state_it_makes_one(self):
        w = self.away()
        self.says(w, f"/{NAME}:ooo until noon", from_user=True)
        self.assertEqual(self.file.read_text("utf-8").count("## The user is away"), 1)
        self.assertIn("until noon", self.file.read_text("utf-8"))
        self.file.unlink()
        self.says(w, "/ooo", from_user=True)
        self.assertTrue(self.file.read_text("utf-8").startswith("## The user is away"))


class Settings(Case):
    def test_without_the_file_nothing_happens(self):
        w = self.world(None)
        w.held(500_000)
        self.assertIsNone(w.start("research"))
        self.assertIsNone(w.hook("UserPromptSubmit", prompt="Role: research"))
        before = (w.root / "STATE.md").read_bytes()
        self.assertIsNone(w.hook("UserPromptSubmit", prompt=f"/{NAME}:ooo", from_user=True))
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
                ({"state": "S.md", "roles": SETTINGS["roles"]}, "lacks lead"), ({**SETTINGS, "warnAt": 3000}, "warnAt is over")):
            with self.subTest(why), self.assertRaisesRegex(common.BrokenSettings, why):
                common.Project(self.world(broken).root)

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
        """The session that directs a project where it may commit, with the folder of the tasks new to git, as after `prepare`."""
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
        self.assertIn("goes on from STATE.md alone", w.stop(prompt_id="p3"))
        self.assertEqual(w.stop(prompt_id="p3", stop_hook_active=True), "")
        self.assertIn("STATE.md", w.stop(prompt_id="p4"), "a new turn, still not saved")

    def test_does_not_ask_when_this_turn_saved_the_state(self):
        w = self.world()
        w.start("lead")
        w.held(2000)
        state = w.root / "STATE.md"
        w.tool("Edit", file_path=str(state), prompt_id="p1")
        self.assertIn("STATE.md", w.stop(prompt_id="p1"), "named, but not changed")
        w.tool("Bash", command="echo new >> STATE.md", prompt_id="p2")
        state.write_text("new and longer", "utf-8")
        self.assertEqual(w.stop(prompt_id="p2"), "")
        self.assertIn("STATE.md", w.stop(prompt_id="p3"), "a save counts for its own turn")
        state.write_text("another session wrote it", "utf-8")
        self.assertIn("STATE.md", w.stop(prompt_id="p4"))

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
        in_skill = re.sub(r"\n +", "\n", (PLUGIN / "skills/ooo/SKILL.md").read_text("utf-8"))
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
        "git config a.b c", "git config --unset a.b", "git reflog expire --all", "git fetch origin main:main", "git -c alias.x=commit x",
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
        "gh pr view 3", "gh api repos/o/r/pulls", "gh auth status", "(cd src && git diff --stat)", "git -C /tmp/other commit -m x", "cd /tmp/other && git push",
    ],
    ("research", "PowerShell"): [
        '[IO.File]::ReadAllText("memory/a.md")', "copy memory/a.md notes/b.md", r"Set-Content notes\a.md x", "Get-Content memory/a.md | Out-File notes/a.md", "git status --short",
        "Get-ChildItem memory > $null", "Get-ChildItem notes | ForEach-Object { Remove-Item $_ }", "Remove-Item $env:TEMP/x", "New-Item -Path notes -Name a.md -ItemType File", "Select-String 'git push' a.md", "'a > memory/b'",
        "Set-Content notes/a.md @'\ngit push\nDel memory/a > memory/b\n'@", "Write-Output \"git commit\"",
    ],
    ("builder", "Bash"): ["echo x > src/a.py", "echo x > README.md", "rm -r build", "git diff"],
    ("lead", "Bash"): ["git commit -m x", "git push", "echo x > memory/state.md", "gh pr merge 3"],
}

ENVIRONMENT = threading.Lock()   # the tests run in several threads, which share it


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
            {"tool_name": tool, "tool_input": {"command": command}, "cwd": str(w.root)}, project, notes)]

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


class Closed(Case):
    """The hook that the skill `prepare` declares."""
    declared = re.search(r"matcher: (\S+)\n.*?command: (.+?)\n", (PLUGIN / "skills/prepare/SKILL.md").read_text("utf-8"), re.S)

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
        for tool, text in calls:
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
