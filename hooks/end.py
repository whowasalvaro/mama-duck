"""As a turn ends, asks for what is missing, once: the state saved before the session is cleared, the commit of a closed
task, and the message of a worker to the session that directs the work. It also takes note of that message when it is sent.
"""
import json
import os
import re
import subprocess
from pathlib import Path

import shell
from common import Notes, lasting, run

TAIL = 1 << 20   # bytes of the transcript that are read first


def tokens_held(transcript):
    """The tokens in the context, from the last reply of the main conversation in the transcript; 0 if it has none yet."""
    size, has_replies = os.path.getsize(transcript), False
    for start in sorted({0, max(0, size - TAIL)}, reverse=True):   # the whole file only if its end holds no reply
        with open(transcript, "rb") as opened:
            opened.seek(start)
            lines = opened.read().splitlines()
        for line in reversed(lines):
            if b'"assistant"' not in line:
                continue
            try:
                entry = json.loads(line)
            except ValueError:   # the tail starts in the middle of a line
                continue
            if entry.get("type") != "assistant" or entry.get("isSidechain"):
                continue
            has_replies, usage = True, entry["message"].get("usage")
            if usage:
                return sum(usage.get(key) or 0 for key in ("input_tokens", "cache_creation_input_tokens",
                                                           "cache_read_input_tokens", "output_tokens"))
    if has_replies:
        raise LookupError("the transcript no longer says how many tokens a reply used")
    return 0


def save_request(event, project, notes, role):
    state = project.state_of(role)
    tokens = tokens_held(event["transcript_path"]) if state else 0
    if tokens < project.warn_at or not state:
        return None
    prompt, before = event.get("prompt_id", ""), notes.read("before")
    if before and before.startswith(f"{prompt} ") and before != f"{prompt} {project.stamp(state)}":
        return None   # saved in this turn
    if tokens < project.clear_at:
        if not notes.first("warned"):
            return None
        when = f"at {project.clear_at} it is cleared"
    elif notes.first("asked", prompt):
        when = "it is cleared once its state is saved"
    else:
        return None
    return (f"This session holds {tokens} tokens; {when}, and it goes on from {state} alone. Save the state there now, for a "
            "reader who has not seen this conversation: what is done, what is under way, the next step, what was decided and "
            "what did not work. Save it even if little changed.")


def headers(folder):
    """What the first lines of each task file say: {name: {"status": "done", ...}}."""
    found = {}
    for file in folder.glob("*.md"):
        head = re.match(r"---\n(.*?)\n---", file.read_text("utf-8-sig", "replace"), re.S)
        found[file.name] = dict(re.findall(r"^(\w+):[ \t]*(\w+)", head[1], re.M)) if head else {}
    return found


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
    return (f"Closed in {tasks} and not committed, as git shows: {', '.join(sorted(closed))}. The user lets this session commit: do it now, as "
            "the skill `direct` says, naming each file, and never push. If they have said that they want no commit, write instead "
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
    role = notes.read("role")
    role = role if role in project.roles else None
    if event["hook_event_name"] == "PostToolUse":
        call, reply = event["tool_input"], event.get("tool_response")
        to = re.sub(r" \[\w+\]$", "", str(call.get("to") or call.get("session_id")))
        is_sent = not (isinstance(reply, dict) and reply.get("success") is False)
        if is_sent and notes.lead.exists() and to in (project.lead, *lead_of(notes).values()):
            lasting(project, notes).drop("owes")
        return None
    if event.get("background_tasks"):
        return None   # it has not ended: what is running will wake it
    # The message first: a state saved before it would say that it is still to be sent, and after a clear it would be sent again.
    asked = [request for request in (message_request(project, notes, role), save_request(event, project, notes, role),
                                     commit_request(event, project, notes, role)) if request]
    if not asked:
        return None
    # Keeps the turn open, as decision: block does, but is not shown to the user as an error.
    return {"hookSpecificOutput": {"hookEventName": "Stop", "additionalContext": " ".join([*asked, "Then end your turn."])}}


if __name__ == "__main__":
    run(act)
