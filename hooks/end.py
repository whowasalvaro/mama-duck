"""As a turn ends, asks for what is missing, once: the state saved before the session is cleared, the check of a report, the commit
of a closed task, and the message of a worker to the session that directs the work. It also takes note of that message when it is sent.
"""
import json
import os
import re
import subprocess
import time
from datetime import datetime
from pathlib import Path

import names
import shell
from away import PAUSED
from common import Notes, lasting, role_of, run, tokens_held

REPORT = re.compile(r"^##+ Report\b.*\n\s*\S", re.M)   # as templates/rules.md asks for it, and not empty
QUIET = 600   # seconds after its last change in which a report may still be at work, if its worker has sent no message


def save_request(event, project, notes, role):
    """Asked from `warnAt` on. `save_due` comes from clear.js, which saw the saves and says whether the last one counts: null, or a
    text that is another when the save is to be asked for again in the same turn, but never more than twice: where each save costs
    much, it would be asked for without end. Without it that module did not answer, and it alone clears: over `clearAt` the save is
    then asked for once in the session, and the user is told to clear it."""
    state, (warn_at, clear_at) = project.state_of(role), project.limits(role)
    tokens = tokens_held(event["transcript_path"]) if state else 0
    due = event.get("save_due", "")
    if tokens < warn_at or not state or due is None:
        return None
    turn, *asked = (notes.read("asked") or "").split("\n")
    if turn != event.get("prompt_id", ""):
        turn, asked = event.get("prompt_id", ""), []
    if tokens < clear_at:
        if not notes.first("warned"):
            return None
        due, when = "warned", f"at {clear_at} it is cleared"
    elif "save_due" in event:
        when = "it is cleared once its state is saved"
    elif notes.first("no module"):
        when = f"{project.name} cannot clear it: tell the user to type /clear once it is saved"
    else:
        return None
    if due in asked or len(asked) >= 2:
        return None
    notes.write("asked", "\n".join([turn, *asked, due]))
    kept = lasting(project, notes)
    news = f"{kept.read('news')} " if kept.read("news") else ""   # its state is another since its last message
    kept.drop("news")
    return (f"{news}This session holds {tokens} tokens; {when}, and it goes on from {state} alone. Save the state there now, for a "
            "reader who has not seen this conversation: what is done, what is under way, the next step, what was decided and "
            f"what did not work. The section «{PAUSED}» is there only if the user has stopped the work and given none since, as the skill "
            "`migrate` says. Save it even if little changed.")


def headers(folder):
    """What the first lines of each task file say: {name: {"status": "done", ...}}."""
    found = {}
    for file in folder.glob("*.md"):
        head = re.match(r"---\n(.*?)\n---", file.read_text("utf-8-sig", "replace"), re.S)
        found[file.name] = dict(re.findall(r"^(\w+):[ \t]*(\w+)", head[1], re.M)) if head else {}
    return found


def last_named(transcript, names):
    """When this conversation last had the answer to a call that names each of some files: {name: seconds}."""
    calls, found = {}, {}
    with open(transcript, "rb") as opened:
        for line in opened:
            if not (b'"tool_use"' in line and any(name.encode() in line for name in names) or calls and b'"tool_result"' in line):
                continue
            entry = json.loads(line)
            blocks = entry.get("message", {}).get("content")
            for block in blocks if isinstance(blocks, list) else ():
                if block.get("type") == "tool_use":
                    given = json.dumps(block["input"], ensure_ascii=False)
                    calls[block["id"]] = [name for name in names if name in given]
                elif block.get("type") == "tool_result" and "timestamp" in entry:
                    at = datetime.fromisoformat(entry["timestamp"].replace("Z", "+00:00")).timestamp()
                    found.update((name, at) for name in calls.pop(block["tool_use_id"], ()))
    return found


def report_request(event, project, notes, role, is_later):
    """Asked of the session that directs, once for each report of a task under way that it has not looked at since it was written.
    What it has seen, or was asked for, is kept for the project, over a clear. `is_later`: the session is to save its state, or
    to be cleared, so it is asked as another turn ends. What it finds would not be in the state, and costs less after a clear."""
    tasks = project.settings.get("folders", {}).get("tasks")
    if role is None or role != project.lead or not tasks:
        return None
    folder, shared, written = Path(project.root, tasks), Notes(project.root, f"project-{notes.lead.stem}"), {}
    for name in (name for name, head in headers(folder).items() if head.get("status") == "running"):
        text = (folder / name).read_text("utf-8-sig", "replace")
        if REPORT.search(text):
            worker = re.search(r"^session:[ \t]*(\S+)", text, re.M)
            is_owed = worker and Notes(project.root, worker[1]).read("owes") is not None
            at = (folder / name).stat().st_mtime
            if not is_owed or time.time() - at > QUIET:
                written[f"{project.stamp(f'{tasks}/{name}')} {name}"] = (name, at)
    known = set((shared.read("reports known") or "").splitlines()) & set(written)
    unread = {line: written[line] for line in written if line not in known}
    if unread:
        seen = last_named(event["transcript_path"], [name for name, _ in unread.values()])
        unread = {line: name for line, (name, at) in unread.items() if seen.get(name, 0) < at}
    shared.first("reports known", "\n".join(sorted(set(written) - set(unread if is_later else ()))))
    if is_later or not unread:
        return None
    return (f"Under way in {tasks}, with a report that this session has not read since it was written: {', '.join(sorted(unread.values()))}. "
            "Check it now, as step 4 of the skill `mama` says. If it has to wait, write in the state what for.")


def uncommitted(folder):
    """The names of the files of a folder that git shows as new or changed: none where there is no repository."""
    try:
        listed = subprocess.run(["git", "--no-optional-locks", "-C", str(folder), "status", "--porcelain", "-z", "-uall", "--", "."],
                                capture_output=True).stdout
    except OSError:   # no git
        return set()
    return {entry[3:].rsplit("/", 1)[-1] for entry in listed.decode("utf-8", "replace").split("\0") if entry}


def commit_failed(transcript, root):
    """Whether the last `git commit` of the conversation was refused or went wrong: the session knows, and asking is no help."""
    last, failed = None, False
    with open(transcript, "rb") as opened:
        for line in opened:
            if not (b"commit" in line and b'"tool_use"' in line or last and last.encode() in line):
                continue
            blocks = json.loads(line).get("message", {}).get("content")
            for block in blocks if isinstance(blocks, list) else ():
                command = block.get("type") == "tool_use" and block["input"].get("command")
                if command and any(what == "git commit" for _, what in shell.changes(command, root, block["name"] == "PowerShell", seconds=0).repositories):
                    last, failed = block["id"], False
                elif block.get("type") == "tool_result" and block["tool_use_id"] == last:
                    failed = bool(block.get("is_error"))
    return failed


def commit_request(event, project, notes, role):
    """Asked of a session that the user lets commit, once for each closed task that git shows uncommitted. What was asked is
    kept for the project, over a clear, until the task is committed: a correction, closed later, is asked for again."""
    tasks = project.settings.get("folders", {}).get("tasks")
    if not tasks or "commits" not in project.settings or role not in project.commits:
        return None
    folder, shared = Path(project.root, tasks), Notes(project.root, f"project-{notes.lead.stem}")
    heads, waiting = headers(folder), uncommitted(folder)
    asked = set((shared.read("commits asked") or "").splitlines()) & waiting
    closed = {name for name in waiting if heads.get(name, {}).get("status") == "done" and heads[name].get("commit") != "no"} - asked
    if closed and (any(head.get("status") == "running" for head in heads.values()) or commit_failed(event["transcript_path"], project.root)):
        closed = set()   # not now
    shared.first("commits asked", "\n".join(sorted(asked | closed)))
    if not closed:
        return None
    push = "and push it" if project.settings.get("push") else "and never push"
    return (f"Closed in {tasks} and not committed, as git shows: {', '.join(sorted(closed))}. The user lets this session commit: do it now, as "
            f"the skill `mama` says, naming each file, {push}. If they have said that they want no commit, write instead "
            "`commit: no` under `status` in the task file.")


def message_request(project, notes, role):
    """Asked of a worker that got a task and sent no message since. The debt ends with the request: never asked twice."""
    kept = lasting(project, notes)
    if role in (None, project.lead) or kept.read("owes") is None or not notes.lead.exists():
        return None
    kept.drop("owes")
    return (f"The session `{project.lead}`, which directs the work, has not been told how this ended. Before anything else, send it "
            f"one message with SendMessage, to `{lead_of(notes)['address']}`: what is done or what stops it, and the file with the result.")


def lead_of(notes):
    return json.loads(notes.lead.read_text("utf-8"))


def act(event, project, notes):
    role = role_of(project, notes)
    if event["hook_event_name"] == "PostToolUse":
        call, reply = event["tool_input"], event.get("tool_response")
        if event.get("tool_name", "").endswith(names.TOOL):
            told = names.renamed(call, project, notes)
            return told and {"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": f"[{project.name}] {told}"}}
        to = re.sub(r" \[\w+\]$", "", str(call.get("to") or call.get("session_id")))
        is_sent = not (isinstance(reply, dict) and reply.get("success") is False)
        if is_sent and notes.lead.exists() and to in (project.lead, *lead_of(notes).values()):
            lasting(project, notes).drop("owes")
        return None
    if event.get("background_tasks"):
        return None   # it has not ended: what is running will wake it
    # The message first: a state saved before it would say that it is still to be sent, and after a clear it would be sent again.
    message, save = message_request(project, notes, role), save_request(event, project, notes, role)
    is_later = bool(save) or event.get("is_clearing", False)   # clear.js says it: the turn ends, and the session is cleared
    asked = [request for request in (message, save, report_request(event, project, notes, role, is_later),
                                     commit_request(event, project, notes, role)) if request]
    if not asked:
        return None
    # Keeps the turn open, as decision: block does, but is not shown to the user as an error.
    return {"hookSpecificOutput": {"hookEventName": "Stop", "additionalContext": " ".join([*asked, "Then end your turn."])}}


if __name__ == "__main__":
    run(act)
