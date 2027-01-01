"""At every start, clear and compaction, gives the session its role and the state of the work.

The role is the session's title, or what the title says before a colon: `claude --name <role>`, or the title of the session in
the desktop app. The app gives the title only after the first message, of a new session and of one that its tool `clear_session`
cleared. So a first message that opens with the line `Role: <role>` names it too, and the role is also kept under the app's id of
the session, which outlives a clear. This hook runs on each message as well: a session that learns its role late still gets it. A
session where the user runs the skill `mama` or `nap` by its name, with no role yet, is the one that directs the work. There,
this hook also gives and ends the order to work while the user is away.

Several sessions of one role may work at once: each one more is begun with a topic, `Role: data: charts`. If the role has a state of its
own, so has each of them. Claude and the app also write after the colon of a title, so there it says nothing of the state: the topic is
that of the first message, kept with the role, and no later message changes it. What a title does then is in names.py.

The user takes the role off with the message `Role: none`. The title that gave it counts no more, until another one gives a role.
"""
import json
import os
import re

import names
from away import change_order, without_order
from common import NONE, PLUGIN, lasting, lead_of, news_of, role_titled, run, topic_of

ROOM = 9_500   # Claude Code cuts what a hook adds at 10,000 characters
LEAST = 1_000   # of them, those that a role keeps so that the state arrives whole
SEVERAL = re.compile(r"^\W*Several of one role at once.*$", re.M)   # the line that says how, and what holds where the user wants none
IN_LINE = ("**One session for each role:** so the user wants it (`parallel`, in the settings). A task waits until the one before of its role is "
           "closed, and goes then to that same session; the state lists, in order, those that wait. If a role has more than one open, each ends its "
           "task and gets no other but the first.")
FROM_SESSION = "<cross-session-message"
ROLE_LINE = re.compile(rf"\s*(?:{FROM_SESSION}[^>]*>\s*)?Role:\s*([\w.-]*\w)(?:[ \t]*:(.*))?", re.I)
BEFORE = re.compile(r"(\s*<(system-reminder|artifact-(?:view|start)-context)\b.*?</\2>)*\s*", re.S)   # put by the app: reminders, and what is on screen
# What the desktop app puts before the first message of a session that another one started, up to the line TASK.
BACKGROUND, TASK = "Background (from the session that started this one):\n", "\nTask:\n"
NO_TASK = re.compile(r"^No task yet\b", re.I | re.M)   # as the skill `nap` has it written to a worker that is to wait


def written(prompt):
    """A message without what the app puts before it."""
    message = prompt[BEFORE.match(prompt).end():]
    return message.partition(TASK)[2] if message.startswith(BACKGROUND) else message


def role_named(project, prompt):
    """The role that a message gives to a session that has none, or None, and its topic, or an empty text."""
    if re.match(rf"\s*/({re.escape(project.name)}:)?(mama|nap)(\s|$)", prompt):
        return project.lead, ""
    line = ROLE_LINE.match(written(prompt))
    if not line:
        return None, ""
    return line[1], topic_of(line[2] or "")


def fitted(text, room, file):
    """The text, or its beginning, cut before a heading, with a line that says where the rest is. All in `room`, that line too."""
    if len(text) <= room:
        return text
    line = f"\n\n(Cut here for its length. The rest is in {file}.)"
    room -= len(line)
    cut = text.rfind("\n#", 1, room)
    return f"{text[:cut if cut > 0 else room].rstrip()}{line}"


def content(project, file):
    if project.strays(file):   # a link of its own, in a folder that is inside
        return None
    try:
        with open(os.path.join(project.root, file), encoding="utf-8-sig", errors="replace") as opened:
            return opened.read().strip()
    except OSError:
        return None


def launching(project):
    """How the session that directs starts the others: with the tools of the desktop app, or from the command line. It is given
    here because Claude would have to ask before it reads a file of the plugin."""
    place = "app" if os.environ.get("CLAUDE_CODE_HOST_SESSION_ID") else "terminal"
    text = (PLUGIN / "skills" / "mama" / "references" / f"{place}.md").read_text("utf-8").strip()
    return text if project.settings.get("parallel", True) else SEVERAL.sub(IN_LINE, text)


def workers(project):
    """The roles that the lead directs, with what it has to know to start their sessions and to clear them; those alike together."""
    alike = {}
    for name, rule in project.roles.items():
        if name != project.lead:
            known = [f"{key} {rule[key]}" for key in ("model", "effort") if key in rule] + (["own state"] if "state" in rule else [])
            alike.setdefault(", ".join(known), []).append(f"`{name}`")
    return "; ".join(", ".join(names) + (f" ({'each: ' if names[1:] else ''}{known})" if known else "") for known, names in alike.items())


def address_told(project, notes, role):
    """Where a worker writes to the session that directs: its address, an empty text if none is noted, or None if this is no worker.
    Its name is no address: a session of another project open at the same time may have it too, and would get the message."""
    if role in (None, project.lead):
        return None
    address = (lead_of(notes) or {}).get("address", project.lead)
    return "" if address == project.lead else address


def moved(project, address):
    """What a worker is told when the session that directs is no longer where it was told."""
    if not address:
        return f"The session `{project.lead}` has no address noted now: write to nobody by that name."
    return f"The session `{project.lead}`, which directs the work, is now at `{address}`: write to it there, and nowhere else."


def briefing(project, role, topic="", address=None):
    """What the session is told: its role, the rules that the hooks enforce, and the state. `address`: as address_told gives it."""
    settings, folders = project.settings, project.settings.get("folders", {})
    about, duty, duty_file = [], None, None
    if role:
        about.append(f"The role of this session is `{role}`.")
        if topic and "state" in project.roles[role]:
            about.append(f"It is one more session of that role, for `{topic}`: its state is {project.state_of(role)}, whatever file the "
                         "instructions of the role name, and the others keep theirs.")
        about.append(f"It directs the work of the other sessions, in the roles {workers(project) or '(none yet)'}." if role == project.lead else
                     f"The session `{project.lead}` directs the work, and gets one message when a task of this session ends" + (
                         f", sent to `{address}` and not to its name, which a session of another project may have too." if address else
                         ". Its address is not noted yet, and will be told here: until then write to nobody by that name, which a session of "
                         "another project may have."))
        about.append(f"It may write in: {', '.join(project.roles[role]['writes'])}.")
        if role not in project.commits:
            about.append(f"The git repository is changed only by: {project.committers}.")
        elif "commits" in settings:   # the user's own word: left out, the lead may, but nobody asked for it
            is_pushed = settings.get("push", False)
            about.append(f"The user lets this session commit the project's work{', and push it,' if is_pushed else ''} when a skill of this plugin says so: "
                         f"do it then, without asking again.{'' if is_pushed else ' Never push.'}")
        if "roles" in folders:
            duty_file = f"{folders['roles'].strip('/')}/{role}.md"
            duty = content(project, duty_file)
            about.append(f"Its instructions are in {duty_file}{', below' if duty else ', which does not exist yet'}.")
    elif project.roles:
        about.append(f"This session has none of the project's roles ({', '.join(project.roles)}): the user directs it, and no hook limits "
                     "where it writes.")
    if "tasks" in folders:
        about.append(f"The task files are in {folders['tasks']}.")
    if role in (None, project.lead) and project.roles:
        about.append("A role is added or changed, this session's own too, only with the skill `nest` and once the user has accepted it.")
    if "language" in settings:
        about.append(f"Replies to the user are in {settings['language']}.")

    state_file = project.state_of(role) or settings["state"]
    state = content(project, state_file)
    if state and role != project.lead:
        state = without_order(state)   # the order is for the session that directs
    parts = [" ".join(about)]
    room = ROOM - len(parts[0]) - 300   # what joins the parts
    if role and role == project.lead:
        parts.append(launching(project))
        room -= len(parts[-1])
    if duty:
        heading = "## Role\n\n"
        left = room - len(heading) - len(state or "")
        parts.append(heading + fitted(duty, left if left >= LEAST else room // 2, duty_file))
        room -= len(parts[-1])
    is_cut = role and len(state or "") > room
    parts[0] = f"[{project.name}] {f'Before anything else, read all of {state_file}: it is cut below. ' if is_cut else ''}{parts[0]}"
    parts.append(f"## State of the work ({state_file})\n\n{fitted(state, room, state_file)}" if state else
                 f"The state of the work goes in {state_file}, which is empty or does not exist yet.")
    return "\n\n".join(parts)


def answer_to(name, project, role, topic="", more=None, title=None, address=None):
    """What the hook gives back: what the session is told and, if it is to change, its title."""
    told = {"hookEventName": name, "additionalContext": "\n\n".join(filter(None, (briefing(project, role, topic, address), more)))}
    return {"hookSpecificOutput": {**told, **({"sessionTitle": title} if title else {})}}


def take_off(project, notes, kept, title):
    """The user takes the role off this session. If it directed the work, the workers have nobody to write to."""
    if lead_of(notes) == lead_address(project):
        notes.lead.unlink()
    for held in (notes, kept):
        for name in ("role", "topic", "title", "news", "state", "owes"):
            held.drop(name)
        held.write("no role", title or "")
    return answer_to("UserPromptSubmit", project, None, more=f"The user has just taken its role off this session, with the message `Role: {NONE}`.", title=f"no role: {title or 'session'}")


def lead_address(project):
    """Where the others write to this session, if it directs the work."""
    socket = os.environ.get("CLAUDE_CODE_MESSAGING_SOCKET")
    return {"address": f"uds:{socket}" if socket else project.lead, "host": os.environ.get("CLAUDE_CODE_HOST_SESSION_ID")}


def act(event, project, notes):
    name, prompt, title = event["hook_event_name"], event.get("prompt", ""), event.get("session_title")
    is_start = name == "SessionStart"
    kept, source = lasting(project, notes), event.get("source")
    if NO_TASK.search(written(prompt)):
        kept.drop("owes")
    elif FROM_SESSION in prompt[:200] or is_start and source != "compact" and (source != "clear" or kept is notes):
        kept.write("owes")   # a task comes: the session that directs the work will want to know how it ends

    asked, topic_asked = role_named(project, prompt)
    if asked and asked.lower() == NONE and event.get("from_user", True) and FROM_SESSION not in prompt[:200]:
        return take_off(project, notes, kept, title)
    told, titled = notes.read("role"), None if title and title == kept.read("no role") else role_titled(project, title)
    known = told or (None if title else kept.read("role"))
    role = next((r for r in (titled, known, asked) if r in project.roles), None)
    had, topic = (told, notes.read("topic") or ""), next((held.read("topic") for held in (kept, notes) if held.read("role") == role), None)
    is_new, news = topic is None, None
    if is_new and not is_start:   # its first message with this role
        topic = topic_asked if role and role == asked else ""
    if role:
        project.take_topic(role, topic or "")
        news = news_of(project, notes)
        if is_new and topic and "state" in project.roles[role]:
            names.hold(project, project.state_of(role))
        if role == titled and not (is_new and topic):
            kept.first("title", title)
        for held in (notes, kept):
            held.first("role", role)
            if topic is None:
                held.drop("topic")
            else:
                held.first("topic", topic)
        kept.drop("no role")
        notes.first("state", project.state_of(role) or "")   # for clear.js
    order = change_order(event, project, project.state_of(role) or project.settings["state"]) if (
        role and role == project.lead and not is_start) else None
    address = address_told(project, notes, role)
    is_moved = address is not None and notes.first("lead told", address)
    is_told = not is_start and (not role or (role, topic) == had)   # its role and the rest, by a message before
    more = " ".join(filter(None, (order, news, moved(project, address) if is_told and is_moved else None)))
    if is_told:
        return {"hookSpecificOutput": {"hookEventName": name, "additionalContext": f"[{project.name}] {more}"}} if more else None
    if role and role == project.lead:
        notes.lead.parent.mkdir(parents=True, exist_ok=True)
        notes.lead.write_text(json.dumps(lead_address(project)), "utf-8")
    # The title, so that the role outlives a clear: the last one that named it or, as it begins, what its first message says. One that
    # names the role stays as it is, but for that of the role alone in a session that begins with a topic.
    last = None if is_new and topic else kept.read("title")
    is_titled = role == titled and not (is_new and topic and title.strip() == role)
    return answer_to(name, project, role, topic, more, None if is_titled else last if role and role_titled(project, last) == role else f"{role}: {topic}" if topic else role, address)


if __name__ == "__main__":
    run(act)
