"""The names of the sessions of a role, which the session that directs gives them with a tool of the app. While there are several, each is
called by what it does, `data: viewer` and `data: charts`; when one alone is left, by the role, `data`.

The state goes with the session, whatever it is called. The first one of a role keeps the state of the role, work/state_data.md, and each
one more has its own, work/state_data-charts.md. If it goes on to another topic, that file takes the name of the topic, so that the next
`data: charts` does not find it; a topic whose file is there already is refused, for nothing tells whether a session still saves in it.
So the file is there, empty, from the first message on. The name of the role alone, given to one that is open, says that the others are gone:
its state is from then on that of the role, and what theirs held goes to its end.
"""
import re
from pathlib import Path

from away import rewrite
from common import Notes, folded, role_titled, state_of_topic, topic_of

TOOL = "set_session_title"


def left_by(whom, text):
    """What another session left, as a section. Its headings go two levels down: a «Paused» of its own pauses nobody now."""
    lines, is_code = [], False
    for line in text.splitlines():
        is_code ^= line.lstrip().startswith(("```", "~~~"))
        lines.append(f"##{line}" if re.match(r"#{1,4} ", line) and not is_code else line)
    return "\n".join([f"## Left by {whom}", "", *lines])


def join(project, notes, role, topic):
    """Makes one state of those of a role, in the file of the role: first that of the session of `topic`, or of the first one if it is
    empty, then what the others left. Only the topics that the plugin has noted count: another file with a name like theirs is not ours.
    Gives whether the others had left something, and the files that are gone."""
    own = project.roles[role]["state"]
    topics = {held.read_text("utf-8") for held in notes.folder.parent.glob("*/topic") if (held.parent / "role").exists() and (held.parent / "role").read_text("utf-8") == role}
    files = {state_of_topic(own, each): f"the session `{role}: {each}`" for each in sorted(topics - {""})}
    files = {file: whom for file, whom in files.items() if Path(project.root, file).is_file() and not project.strays(file)}
    mine = state_of_topic(own, topic)
    if not files and not topic:
        return False, []

    def text_of(file):
        path = Path(project.root, file)
        return path.read_bytes().decode("utf-8", "surrogateescape").replace("\r\n", "\n").strip() if path.is_file() else ""
    others = [left_by(whom, text_of(file)) for file, whom in {own: "the first session of the role", **files}.items() if file != mine and text_of(file)]
    text = "\n\n".join(filter(None, [text_of(mine), *others]))
    rewrite(Path(project.root, own), lambda _: text and f"{text}\n")
    for file in files:
        Path(project.root, file).unlink()
    return bool(others), list(files)


def hold(project, file):
    """Makes the state of a topic, empty, if it is not there: with it the name is taken."""
    path = Path(project.root, file)
    if not project.strays(file) and not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()


def move(call, project, notes):
    """The state of the session that is renamed and that of its new topic, if the one that directs gives it another topic. None for the first
    session of a role, whose state no topic changes."""
    title, role, kept = str(call.get("title", "")).strip(), role_titled(project, call.get("title")), Notes(project.root, str(call.get("session_id")))
    topic = kept.read("topic")
    if notes.read("role") != project.lead or role in (None, project.lead) or title == role or kept.read("role") != role or not topic or "state" not in project.roles[role]:
        return None
    old, new = (state_of_topic(project.roles[role]["state"], each) for each in (topic, topic_of(title.partition(":")[2])))
    return (old, new) if new != old else None


def refusal(call, project, notes):
    """Why a session may not have the title that the one that directs gives it, or None."""
    _, new = move(call, project, notes) or (None, None)
    named = [project.settings["state"], *(rule["state"] for rule in project.roles.values() if "state" in rule)]
    if new is None or not (folded(new) in map(folded, named) or project.strays(new) or Path(project.root, new).exists()):
        return None
    return (f"`{call['title']}` would have its state in {new}, which is that of another session or role, or was: two would save in one file. Its state stays "
            "where it is. Give it a title with another topic.")


def renamed(call, project, notes):
    """After the session that directs gave another the title of a role. Gives what it is told, or None."""
    title, role = str(call.get("title", "")).strip(), role_titled(project, call.get("title"))
    if notes.read("role") != project.lead or role in (None, project.lead):
        return None
    refused, moved = refusal(call, project, notes), move(call, project, notes)
    if refused:   # it was free when the app was asked to rename
        return refused
    kept = Notes(project.root, str(call.get("session_id")))
    kept.write("title", title)   # the hook of its first message may not have run yet, and after a clear the app does not say it
    if moved:
        old, new = moved
        if Path(project.root, old).is_file() and not project.strays(old):
            Path(project.root, old).rename(Path(project.root, new))
        hold(project, new)
        kept.write("topic", topic_of(title.partition(":")[2]))
        kept.write("news", f"This session is now `{title}`, and its state is {new}, moved there from {old}.")
        return f"The state of `{title}` is now {new}, moved there from {old}. It is told with its next message."
    if title != role or kept.read("role") != role or "state" not in project.roles[role]:
        return None
    topic, own = kept.read("topic") or "", project.roles[role]["state"]
    has_more, gone = join(project, notes, role, topic)
    kept.write("topic", "")
    if not topic and not gone:
        return None
    kept.write("news", f"This session is now the only one of its role, `{role}`, and its state is {own}." + (
        " What the others left is at its end, under «Left by»: what is still to be done there is now for this session. Take the rest out when you save." if has_more else ""))
    files = " and ".join(gone)
    return (f"`{role}` is alone now, and its state is {own}{', with what the others left at its end' if has_more else ''}"
            f"{f'; {files} went into it' if files else ''}. It is told with its next message.")
