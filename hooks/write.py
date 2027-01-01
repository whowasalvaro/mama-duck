"""Before a tool writes, removes or moves, checks that the role may do so there, that a role that may not commit leaves git alone,
and that one that may commits only the files that it names.

It guards against mistakes, not against intent: what a script file does, or a path that only exists while the command
runs, is out of its reach. Files outside the project are left to Claude Code's own permissions, but for what `outside` closes.

It also refuses the title that would give a session the state of another: names.py says which.
"""
import itertools
import os
import re
import time

import names
import shell
from common import NONE, far, folded, linked, matched, may_hold, news_of, role_of, run, unprefixed


LOOKED = 200   # files looked at between one look at the clock and the next
GIT = re.compile(r"\.git(/|$)", re.I)


def denied(reason):
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": reason}}


def beyond(project, role, walk):
    """What a command would write, remove or move that the role may not, and what of it cannot be told. What is in the project is
    given from the root; what `outside` closes to the role, by its whole path."""
    found, unsure, shut = [], [*walk.unsure], project.shut_to(role)
    is_committer = role == project.lead or role in project.commits

    def in_time(paths):
        for i, path in enumerate(dict.fromkeys(paths)):
            if i and not i % LOOKED and time.monotonic() >= walk.until:
                unsure.append(f"what comes after the first {i} files")
                return
            yield path

    def look(folder, inside, is_kept):
        """Adds what the role may not write of all that comes to a folder, or goes from it, with what `inside` holds."""
        try:
            held = (os.path.relpath(path, inside).replace(os.sep, "/") for path in shell.entries(inside, walk.until))
            paths = (f"{folder}/{name}" if folder else name for name in held)
            found.extend(itertools.islice(filter(is_kept, paths), 3))
        except shell.TooMuch:
            unsure.append(folder)

    def check(path, inside=None):
        """A path as the disk has it, None on another computer. `inside`: for a folder that goes or comes whole, where to look for
        what it holds."""
        relative = None if path is None else project.within(path)
        if relative is None:
            return
        if not project.may_write(role, relative) or GIT.match(relative):
            found.append(relative)
        elif inside and walk.near(os.path.isdir, inside) and not linked(inside) and not project.may_write_all(role, relative):
            look(relative, inside, lambda path: not project.may_write(role, path))

    def check_outside(path, real, inside=None):
        """The same out of the project, of a path as it is written and as the disk has it."""
        if not shut or real is not None and project.within(real) is not None:
            return
        for text in dict.fromkeys(one.replace(os.sep, "/") for one in (os.path.abspath(unprefixed(path)), real) if one):
            if is_shut(text):
                found.append(text)
                return
            if inside and any(may_hold(glob, text.lstrip("/")) for glob in shut):
                if far(inside, project.root):   # it is not asked for what it holds
                    unsure.append(text)
                elif os.path.isdir(inside) and not linked(inside):
                    look(text, inside, is_shut)

    def is_shut(path):
        return matched(shut, path.lstrip("/"))

    for path in in_time(walk.paths):
        real = project.real(path)
        check(real)
        check_outside(path, real)
    for paths in (walk.taken, walk.put_back):
        for named in in_time(paths):
            path = project.real(named, is_link_kept=True)   # a link goes, and not what it leads to
            check_outside(named, path, path or named)
            if path is None or is_committer and project.within(path) == ".git/index.lock":   # it stays when git is cut off
                continue
            if folded(project.root + os.sep).startswith(folded(path.rstrip(os.sep) + os.sep)):   # the project, or a folder that holds it
                found += [".git"] if paths is walk.taken and os.path.lexists(os.path.join(project.root, ".git")) else []
                path = project.root
            check(path, path)
    for source, target in in_time(walk.placed):
        real = project.real(target)
        check(real, source)
        check_outside(target, real, source)
    for folder, _ in walk.repositories:   # what git or gh changes there
        check_outside(folder, project.real(folder))
    return list(dict.fromkeys(found)), [] if project.may_write_all(role, "") and not shut else list(dict.fromkeys(unsure))


def saves(event, project, notes, role, paths):
    """Notes the call if it writes the state that this session saves: clear.js, which sees how the call ends, counts it as a save."""
    state = project.state_of(role)
    if state and not event.get("agent_id") and project.inside(os.path.join(project.root, state)) in map(project.inside, paths):
        notes.write("saving", f"{event.get('tool_use_id', '')} {state}")


def act(event, project, notes):
    call, role = event["tool_input"], role_of(project, notes)
    if role is None and project.roles:
        return None   # no limits, and no state to save
    if event["tool_name"].endswith(names.TOOL):
        reason = names.refusal(call, project, notes)
        return reason and denied(reason)

    if "command" in call:
        folder = os.path.join(event.get("cwd") or project.root, call.get("cwd") or "")
        is_power = event["tool_name"] == "PowerShell" or os.name == "nt" and event["tool_name"].startswith("mcp__terminal__")
        walk = shell.changes(call["command"], folder, is_power)
    else:
        walk = shell.Walk(project.root, False)
        walk.paths.append(call.get("file_path") or call["notebook_path"])
    if role is None:
        return saves(event, project, notes, role, walk.paths)

    refused, unsure = beyond(project, role, walk)
    shut = list(filter(os.path.isabs, refused))
    outside = [path for path in refused if path not in shut]
    swept = [what for folder, what in walk.swept if project.inside(folder) is not None]
    changed = [what for folder, what in walk.repositories if project.inside(folder) is not None]
    in_git = any(map(GIT.match, outside))
    changed += ["a change in .git"] if in_git else []
    is_lead = role == project.lead
    if changed and role not in project.commits:
        reason = (f"The role `{role}` only reads the repository; it is changed by: {project.committers} "
                  f"({project.file}). This would run: {changed[0]}. Say in your message what should change.")
    elif walk.is_preparing and not is_lead:
        reason = (f"Only `{project.lead}` changes the roles, with the skill `nest` and once the user has accepted it; this would run its "
                  f"script. Tell `{project.lead}` what you need.")
    elif in_git:
        reason = ("Nothing in .git is written or removed by hand: use git. If a command of git was cut off, .git/index.lock may go, alone and by "
                  "its name, once no other is running.")
    elif outside:
        named = ", ".join(path or "the project's root" for path in outside[:6])
        reason = (f"The role `{role}` may write only in {', '.join(project.roles[role]['writes'])} ({project.file}), and this writes, "
                  f"removes or moves: {named}. " + (
                      "Give it to a role that may. A role is added or changed with the skill `nest`, once the user has accepted it."
                      if is_lead else f"Write it where the role may, or tell `{project.lead}` what should change there."))
    elif shut:
        opened = next(names for glob, names in project.shut_to(role).items() if matched([glob], shut[0].lstrip("/")))
        reason = (f"Out of the project, {', '.join(shut[:6])} is closed to the role `{role}`: `outside`, in {project.file}, opens it to "
                  f"{', '.join(opened) or 'nobody'}. " + ("Tell the user what should change there." if is_lead else f"Tell `{project.lead}` what should change there."))
    elif swept:
        reason = (f"`{swept[0]}` puts in the commit whatever has changed. The sessions and the user share this folder, and what others have half "
                  "done would go too. Name each file, git add <file> <file>, and commit without -a.")
    elif unsure:
        named = ", ".join(shell.VARIABLE.sub(r"$\1", word).replace("${}", "{}").replace(shell.UNKNOWN, "$(...)") for word in unsure[:3])
        reason = (f"It cannot be told before it runs what this removes or moves ({named}), and the role `{role}` may not do so everywhere. "
                  "Name each file or folder in the command itself, without a variable, a $( ) or a list that comes from another command.")
    else:
        return saves(event, project, notes, role, walk.paths)
    news = None if event.get("agent_id") else news_of(project, notes)   # it may be why: its state is another since its last message
    return denied(f"{f'{news} ' if news else ''}{reason} If this session should not have a role, the user can take it off with the message `Role: {NONE}`.")


if __name__ == "__main__":
    run(act)
