"""Before a tool writes, removes or moves, checks that the role may do so there, and that a role that may not commit leaves git alone.

It guards against mistakes, not against intent: what a script file does, or a path that only exists while the command
runs, is out of its reach. Files outside the project are left to Claude Code's own permissions.
"""
import itertools
import os
import re
import time

import shell
from common import NONE, folded, linked, run


LOOKED = 200   # files looked at between one look at the clock and the next
GIT = re.compile(r"\.git(/|$)", re.I)


def denied(reason):
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": reason}}


def beyond(project, role, walk):
    """What a command would write, remove or move that the role may not, from the root, and what of it cannot be told."""
    found, unsure = [], [*walk.unsure]
    is_committer = role == project.lead or role in project.commits

    def in_time(paths):
        for i, path in enumerate(dict.fromkeys(paths)):
            if i and not i % LOOKED and time.monotonic() >= walk.until:
                unsure.append(f"what comes after the first {i} files")
                return
            yield path

    def check(relative, inside=None):
        """`inside`: for a folder that goes or comes whole, where to look for what it holds."""
        if relative is None:
            return
        if not project.may_write(role, relative) or GIT.match(relative):
            found.append(relative)
        elif inside and walk.near(os.path.isdir, inside) and not linked(inside) and not project.may_write_all(role, relative):
            try:
                names = (os.path.relpath(path, inside).replace(os.sep, "/") for path in shell.entries(inside, walk.until))
                kept = (name for name in names if not project.may_write(role, f"{relative}/{name}".lstrip("/")))
                found.extend(f"{relative}/{name}".lstrip("/") for name in itertools.islice(kept, 3))
            except shell.TooMuch:
                unsure.append(relative)

    for path in in_time(walk.paths):
        check(project.inside(path))
    for paths in (walk.taken, walk.put_back):
        for path in in_time(paths):
            path = project.real(path, is_link_kept=True)   # a link goes, and not what it leads to
            if path is None or is_committer and project.within(path) == ".git/index.lock":   # it stays when git is cut off
                continue
            if folded(project.root + os.sep).startswith(folded(path.rstrip(os.sep) + os.sep)):   # the project, or a folder that holds it
                found += [".git"] if paths is walk.taken and os.path.lexists(os.path.join(project.root, ".git")) else []
                path = project.root
            check(project.within(path), path)
    for source, target in in_time(walk.placed):
        check(project.inside(target), source)
    return list(dict.fromkeys(found)), [] if project.may_write_all(role, "") else list(dict.fromkeys(unsure))


def saves(event, project, notes, role, paths):
    """Notes the call if it writes the state that this session saves: clear.js clears after such a call, and end.py asks no more."""
    state, prompt = project.state_of(role), event.get("prompt_id", "")
    if state and not event.get("agent_id") and project.inside(os.path.join(project.root, state)) in map(project.inside, paths):
        notes.write("saving", f"{event.get('tool_use_id', '')} {state}")
        if not (notes.read("before") or "").startswith(f"{prompt} "):
            notes.write("before", f"{prompt} {project.stamp(state)}")   # so that the end of the turn can tell whether it was saved


def act(event, project, notes):
    call, role = event["tool_input"], notes.read("role")
    role = role if role in project.roles else None
    if role is None and project.roles:
        return None   # no limits, and no state to save

    if "command" in call:
        folder = os.path.join(event.get("cwd") or project.root, call.get("cwd") or "")
        is_power = event["tool_name"] == "PowerShell" or os.name == "nt" and event["tool_name"].startswith("mcp__terminal__")
        walk = shell.changes(call["command"], folder, is_power)
    else:
        walk = shell.Walk(project.root, False)
        walk.paths.append(call.get("file_path") or call["notebook_path"])
    if role is None:
        return saves(event, project, notes, role, walk.paths)

    outside, unsure = beyond(project, role, walk)
    changed = [what for folder, what in walk.repositories if project.inside(folder) is not None]
    in_git = any(map(GIT.match, outside))
    changed += ["a change in .git"] if in_git else []
    is_lead = role == project.lead
    if changed and role not in project.commits:
        reason = (f"The role `{role}` only reads the repository; it is changed by: {project.committers} "
                  f"({project.file}). This would run: {changed[0]}. Say in your message what should change.")
    elif walk.is_preparing and not is_lead:
        reason = (f"Only `{project.lead}` changes the roles, with the skill `prepare` and once the user has accepted it; this would run its "
                  f"script. Tell `{project.lead}` what you need.")
    elif in_git:
        reason = ("Nothing in .git is written or removed by hand: use git. If a command of git was cut off, .git/index.lock may go, alone and by "
                  "its name, once no other is running.")
    elif outside:
        named = ", ".join(path or "the project's root" for path in outside[:6])
        reason = (f"The role `{role}` may write only in {', '.join(project.roles[role]['writes'])} ({project.file}), and this writes, "
                  f"removes or moves: {named}. " + (
                      "Give it to a role that may. A role is added or changed with the skill `prepare`, once the user has accepted it."
                      if is_lead else f"Write it where the role may, or tell `{project.lead}` what should change there."))
    elif unsure:
        named = ", ".join(shell.VARIABLE.sub(r"$\1", word).replace("${}", "{}").replace(shell.UNKNOWN, "$(...)") for word in unsure[:3])
        reason = (f"It cannot be told before it runs what this removes or moves ({named}), and the role `{role}` may not do so everywhere. "
                  "Name each file or folder in the command itself, without a variable, a $( ) or a list that comes from another command.")
    else:
        return saves(event, project, notes, role, walk.paths)
    return denied(f"{reason} If this session should not have a role, the user can take it off with the message `Role: {NONE}`.")


if __name__ == "__main__":
    run(act)
