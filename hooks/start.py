"""At every start, clear and compaction, gives the session its role and the state of the work.

The role is the session's title, or what the title says before a colon: `claude --name <role>`, or the title of the session in
the desktop app. The app gives the title only after the first message, of a new session and of one that its tool `clear_session`
cleared. So a first message that opens with the line `Role: <role>` names it too, and the role is also kept under the app's id of
the session, which outlives a clear. This hook runs on each message as well: a session that learns its role late still gets it. A
session where the user runs the skill `direct` or `ooo` by its name, with no role yet, is the one that directs the work. There,
this hook also gives and ends the order to work while the user is away.
"""
import json
import os
import re
import sys

from away import REMINDERS, change_order, without_order
from common import PLUGIN, lasting, run

ROOM = 9_500   # Claude Code cuts what a hook adds at 10,000 characters
FROM_SESSION = "<cross-session-message"
ROLE_LINE = re.compile(rf"\s*(?:{FROM_SESSION}[^>]*>\s*)?Role:\s*([\w.-]*\w)", re.I)
# What the desktop app puts before the first message of a session that another one started, up to the line TASK.
BACKGROUND, TASK = "Background (from the session that started this one):\n", "\nTask:\n"
NO_TASK = re.compile(r"^No task yet\b", re.I | re.M)   # as the skill `ooo` has it written to a worker that is to wait


def written(prompt):
    """A message without what the app puts before it."""
    message = prompt[re.match(REMINDERS, prompt, re.S).end():]
    return message.partition(TASK)[2] if message.startswith(BACKGROUND) else message


def role_named(project, prompt):
    """The role that a message gives to a session that has none, or None."""
    if re.match(rf"\s*/({re.escape(project.name)}:)?(direct|ooo)(\s|$)", prompt):
        return project.lead
    line = ROLE_LINE.match(written(prompt))
    return line and line[1]


def role_titled(project, title):
    """The role that a title gives, or None. Claude often adds the task, `research: pumps`, and the app keeps the title so."""
    name = (title or "").partition(":")[0].strip()
    return name if name in project.roles else None


def fitted(text, room, file):
    """The text, or its beginning, cut before a heading, with a line that says where the rest is."""
    if len(text) <= room:
        return text
    cut = text.rfind("\n#", 1, room)
    return f"{text[:cut if cut > 0 else room].rstrip()}\n\n(Cut here for its length. The rest is in {file}.)"


def content(project, file):
    try:
        with open(os.path.join(project.root, file), encoding="utf-8-sig", errors="replace") as opened:
            return opened.read().strip()
    except OSError:
        return None


def launching():
    """How the session that directs starts the others: with the tools of the desktop app, or from the command line. It is given
    here because Claude would have to ask before it reads a file of the plugin."""
    place = "app" if os.environ.get("CLAUDE_CODE_HOST_SESSION_ID") else "terminal"
    return (PLUGIN / "skills" / "direct" / "references" / f"{place}.md").read_text("utf-8").strip()


def briefing(project, role):
    """What the session is told: its role, the rules that the hooks enforce, and the state."""
    settings, folders = project.settings, project.settings.get("folders", {})
    about, duty, duty_file = [], None, None
    if role:
        about.append(f"The role of this session is `{role}`.")
        others = [f"`{name}`" + (f" (model {rule['model']})" if "model" in rule else "")
                  for name, rule in project.roles.items() if name != role]
        about.append(f"It directs the work of the other sessions, in the roles {', '.join(others) or '(none yet)'}." if role == project.lead else
                     f"The session `{project.lead}` directs the work, and gets one message when a task of this session ends.")
        about.append(f"It may write in: {', '.join(project.roles[role]['writes'])}.")
        if role not in project.commits:
            about.append(f"The git repository is changed only by: {project.committers}.")
        elif "commits" in settings:   # the user's own word: left out, the lead may, but nobody asked for it
            about.append("The user lets this session commit the project's work when a skill of this plugin says so: "
                         "do it then, without asking again. Never push.")
        if "roles" in folders:
            duty_file = f"{folders['roles'].strip('/')}/{role}.md"
            duty = content(project, duty_file)
            about.append(f"Its instructions are in {duty_file}{', below' if duty else ', which does not exist yet'}.")
    elif project.roles:
        about.append(f"This session has none of the project's roles ({', '.join(project.roles)}): the user directs it.")
    if "tasks" in folders:
        about.append(f"The task files are in {folders['tasks']}.")
    if role in (None, project.lead) and project.roles:
        about.append("A role is added or changed with the skill `prepare`.")
    if "language" in settings:
        about.append(f"Replies to the user are in {settings['language']}.")

    state_file = project.state_of(role) or settings["state"]
    state = content(project, state_file)
    if state and role != project.lead:
        state = without_order(state)   # the order is for the session that directs
    parts = [" ".join([f"[{project.name}]", *about])]
    room = ROOM - len(parts[0]) - 300   # what joins the parts
    if role and role == project.lead:
        parts.append(launching())
        room -= len(parts[-1])
    if duty:
        parts.append("## Role\n\n" + fitted(duty, room - min(len(state or ""), room // 2), duty_file))
        room -= len(parts[-1])
    parts.append(f"## State of the work ({state_file})\n\n{fitted(state, room, state_file)}" if state else
                 f"The state of the work goes in {state_file}, which is empty or does not exist yet.")
    return "\n\n".join(parts)


def act(event, project, notes):
    name, prompt, title = event["hook_event_name"], event.get("prompt", ""), event.get("session_title")
    is_start = name == "SessionStart"
    if is_start:
        notes.python.parent.mkdir(parents=True, exist_ok=True)
        notes.python.write_text(sys.executable, "utf-8")
    kept, source = lasting(project, notes), event.get("source")
    if NO_TASK.search(written(prompt)):
        kept.drop("owes")
    elif FROM_SESSION in prompt[:200] or is_start and source != "compact" and (source != "clear" or kept is notes):
        kept.write("owes")   # a task comes: the session that directs the work will want to know how it ends

    told, titled = notes.read("role"), role_titled(project, title)
    known = told or (None if title else kept.read("role"))
    role = next((r for r in (titled, known, role_named(project, prompt)) if r in project.roles), None)
    order = change_order(event, project, project.state_of(role) or project.settings["state"]) if (
        role and role == project.lead and not is_start) else None
    if not is_start and role in (told, None):
        return order and {"hookSpecificOutput": {"hookEventName": name, "additionalContext": f"[{project.name}] {order}"}}
    if role:
        notes.write("role", role)
        kept.write("role", role)
    if role and role == project.lead:
        socket = os.environ.get("CLAUDE_CODE_MESSAGING_SOCKET")
        notes.lead.parent.mkdir(parents=True, exist_ok=True)
        host = os.environ.get("CLAUDE_CODE_HOST_SESSION_ID")
        notes.lead.write_text(json.dumps({"address": f"uds:{socket}" if socket else role, "host": host}), "utf-8")
    answer = {"hookEventName": name, "additionalContext": "\n\n".join(filter(None, (briefing(project, role), order)))}
    if role and role != titled:
        answer["sessionTitle"] = role   # so that the role outlives a clear
    return {"hookSpecificOutput": answer}


if __name__ == "__main__":
    run(act)
