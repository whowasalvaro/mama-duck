"""As a turn ends, asks for what is missing, once: the state saved before the session is cleared, and the message of a
worker to the session that directs the work. It also takes note of that message when it is sent.
"""
import json
import os
import re

from common import run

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


def message_request(project, notes, role):
    """Asked of a worker that got a task and sent no message since. The debt ends with the request: never asked twice."""
    if role in (None, project.lead) or notes.read("owes") is None or not notes.lead.exists():
        return None
    notes.drop("owes")
    return (f"The session `{project.lead}`, which directs the work, has not been told how this ended. Send it one message with "
            f"SendMessage, to `{lead_of(notes)['address']}`: what is done or what stops it, and the file with the result.")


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
            notes.drop("owes")
        return None
    if event.get("background_tasks"):
        return None   # it has not ended: what is running will wake it
    asked = [request for request in (save_request(event, project, notes, role), message_request(project, notes, role)) if request]
    if not asked:
        return None
    # Keeps the turn open, as decision: block does, but is not shown to the user as an error.
    return {"hookSpecificOutput": {"hookEventName": "Stop", "additionalContext": " ".join([*asked, "Then end your turn."])}}


if __name__ == "__main__":
    run(act)
