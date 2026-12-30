"""The order to work while the user is away: a section of the state. The start hook writes it when the user runs the skill
`ooo`, and takes it out when they write again. It is in the state, not in the notes of a session, to outlive a clear.
"""
import re
from datetime import datetime
from pathlib import Path

from common import PLUGIN

SECTION = re.compile(r"^## The user is away[ \t]*$.*?(?=^##? |\Z)", re.M | re.S)
# What the desktop app writes by itself comes as if the user had, but opens with a tag of its own, <side-sessions-event ...>.
REMINDERS = r"(\s*<system-reminder>.*?</system-reminder>)*\s*"
FROM_APP = re.compile(rf"{REMINDERS}<(?!system-reminder)[a-z]+(-[a-z]+)+[\s>]", re.S)


def without_order(state):
    return SECTION.sub("", state)


def with_order(state, extra):
    """The state with the order before its first section, where a cut for length does not reach it."""
    extra = " ".join(extra.split())   # one line: a heading of the user's would end the section
    order = (PLUGIN / "templates" / "away.md").read_text("utf-8").strip()
    order = order.replace("{{time}}", f"{datetime.now():%Y-%m-%d %H:%M}")
    order = order.replace("{{extra}}", f"They added, and it goes before the rest of this section: «{extra}». " if extra else "")
    state = without_order(state)
    heading = re.search(r"^## ", state, re.M)
    if not heading:
        return f"{state.rstrip()}\n\n{order}\n".lstrip()
    return f"{state[:heading.start()]}{order}\n\n{state[heading.start():]}"


def rewrite(path, change):
    """Changes the text of a file, and neither its line endings nor the bytes that are not UTF-8."""
    text = path.read_bytes().decode("utf-8", "surrogateescape") if path.exists() else ""
    ending = "\r\n" if "\r\n" in text else "\n"
    text = change(text.replace("\r\n", "\n"))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.replace("\n", ending).encode("utf-8", "surrogateescape"))


def change_order(event, project, state_file):
    """Writes the order in the state or takes it out, as the message asks. Gives what the session is to be told, or None.

    `from_user` comes from clear.js: true, false or "perhaps". Without it the order can be given, and Claude has to end it."""
    prompt, path = event["prompt"], Path(project.root, state_file)
    asked = re.match(rf"\s*/(?:{re.escape(project.name)}:)?ooo(?:\s+(.*))?$", prompt, re.S)
    if asked and event.get("from_user", True):
        rewrite(path, lambda state: with_order(state, asked[1] or ""))
        return f"The order to work while the user is away is now in {state_file}, and holds until they write."
    is_theirs = event.get("from_user") and not FROM_APP.match(prompt)
    if is_theirs and path.exists() and SECTION.search(path.read_text("utf-8", "replace")):
        if event["from_user"] == "perhaps":
            return (f"A usage limit had stopped this session. If the user wrote this message, the order to work while they are away is "
                    f"over: take its section out of {state_file}, delete its alarm and answer them. If it only tells you to go on, sent by the app, it holds.")
        rewrite(path, without_order)
        return (f"The user has written: the order to work while they were away is over, and out of {state_file}. Answer them, "
                "and ask them again what is theirs to decide. If its alarm is still set (`CronList`), delete it.")
    return None
