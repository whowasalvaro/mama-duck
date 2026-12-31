"""The order to work while the user is away: a section of the state. The start hook writes it when the user runs the skill
`nap`, and takes it out when they write again. It is in the state, not in the notes of a session, to outlive a clear.

The section that says that the work is paused is Claude's, by the skill `migrate`: here it only goes out, when the order comes in.
"""
import re
from datetime import datetime
from pathlib import Path

from common import PLUGIN

PAUSED = "Paused"


def section(title):
    return re.compile(rf"^## {title}[ \t]*$.*?(?=^##? |\Z)", re.M | re.S)


AWAY = section("The user is away")


def without_order(state):
    return AWAY.sub("", state)


def with_order(state, extra):
    """The state with the order before its first section, where a cut for length does not reach it."""
    extra = " ".join(extra.split())   # one line: a heading of the user's would end the section
    order = (PLUGIN / "templates" / "away.md").read_text("utf-8").strip()
    order = order.replace("{{time}}", f"{datetime.now():%Y-%m-%d %H:%M}")
    order = order.replace("{{extra}}", f"They added, and it goes before the rest of this section: «{extra}». " if extra else "")
    state = section(PAUSED).sub("", without_order(state))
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
    asked = re.match(rf"\s*/(?:{re.escape(project.name)}:)?nap(?:\s+(.*))?$", prompt, re.S)
    if asked and event.get("from_user", True):
        rewrite(path, lambda state: with_order(state, asked[1] or ""))
        return f"The order to work while the user is away is now in {state_file}, and holds until they write."
    if event.get("from_user") and path.exists() and AWAY.search(path.read_text("utf-8", "replace")):
        if event["from_user"] == "perhaps":
            return (f"It cannot be told whether the user wrote this message or the app did. If the user wrote it, the order to work while they are "
                    f"away is over: take its section out of {state_file}, delete its alarm and answer them. If it only tells you to go on, or what "
                    "has happened, the app sent it, and the order holds.")
        rewrite(path, without_order)
        return (f"The user has written: the order to work while they were away is over, and out of {state_file}. Answer them, "
                "and ask them again what is theirs to decide. If its alarm is still set (`CronList`), delete it.")
    return None
