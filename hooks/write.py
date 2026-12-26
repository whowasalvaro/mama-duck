"""Before a tool writes, checks that the role may write there, and that a role that may not commit leaves git alone.

It guards against mistakes, not against intent: what a script file does, or a path that only exists while the command
runs, is out of its reach. Files outside the project are left to Claude Code's own permissions.
"""
import json
import os

import shell
from common import run


def denied(reason):
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": reason}}


def act(event, project, notes):
    call, role = event["tool_input"], notes.read("role")
    role = role if role in project.roles else None
    state = project.state_of(role)
    prompt = event.get("prompt_id", "")
    if (state and not event.get("agent_id") and os.path.basename(state) in json.dumps(call, ensure_ascii=False)
            and not (notes.read("before") or "").startswith(f"{prompt} ")):
        notes.write("before", f"{prompt} {project.stamp(state)}")   # so that the end of the turn can tell whether it was saved
    if role is None:
        return None

    if "command" in call:
        folder = os.path.join(event.get("cwd") or project.root, call.get("cwd") or "")
        is_power = event["tool_name"] == "PowerShell" or os.name == "nt" and event["tool_name"].startswith("mcp__terminal__")
        paths, repositories = shell.changes(call["command"], folder, is_power)
    else:
        paths, repositories = [call.get("file_path") or call["notebook_path"]], []

    outside = [path for path in map(project.inside, paths) if path is not None and not project.may_write(role, path)]
    if outside:
        named = ", ".join(dict.fromkeys(path or "the project's root" for path in outside))
        return denied(f"The role `{role}` may write only in {', '.join(project.roles[role]['writes'])} ({project.file}), and this "
                      f"writes in: {named}. Write it where the role may, or tell `{project.lead}` what should change there.")
    changed = [what for folder, what in repositories if project.inside(folder) is not None]
    if changed and role not in project.commits:
        return denied(f"The role `{role}` only reads the repository; it is changed by: {', '.join(project.commits)} "
                      f"({project.file}). This would run: {changed[0]}. Say in your message what should change.")
    return None


if __name__ == "__main__":
    run(act)
