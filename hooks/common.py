"""What the three hooks share: the project's settings, the session's role and the notes they leave for each other.

A hook never stops a session by accident. Without a settings file it does nothing; with a broken one, or after an error
of its own, it says so once per session and lets the session go on.
"""
import hashlib
import json
import os
import re
import sys
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
CLEAR_AT = 200_000   # as in clear.js
KINDS = {"object": (dict, "an object"), "array": (list, "a list"), "string": (str, "a text"), "integer": (int, "a whole number")}


class BrokenSettings(Exception):
    pass


def fault(value, rule, where="the file"):
    """How a value breaks its rule in settings.schema.json, or None. It knows the keywords that file uses, no others."""
    kind, name = KINDS[rule["type"]]
    if not isinstance(value, kind) or isinstance(value, bool):
        return f"{where} must be {name}"
    if kind is int:
        return f"{where} must be {rule['minimum']} or more" if value < rule["minimum"] else None
    if kind is str:
        return f"{where} is empty" if len(value.strip()) < rule.get("minLength", 0) else None
    if kind is list:
        return next(filter(None, (fault(item, rule["items"], f"{where}, item {i}") for i, item in enumerate(value, 1))), None)
    needed = rule.get("required", []) + [n for key, more in rule.get("dependentRequired", {}).items() if key in value for n in more]
    for key in needed:
        if key not in value:
            return f"{where} lacks {key}"
    for key, item in value.items():
        inner = rule.get("properties", {}).get(key, rule["additionalProperties"])
        if inner is False:
            return f"{where} has a key that means nothing, {key}"
        found = fault(item, inner, key if where == "the file" else f"{where}.{key}")
        if found:
            return found
    return None


def pattern(glob):
    """A pattern of `writes` as a regular expression. notes/** and notes/ mean the folder and all in it."""
    glob = glob.strip("/") + ("/**" if glob.endswith("/") else "")
    if glob.endswith("/**"):
        return pattern(glob[:-3]) + "(/.*)?"
    return "".join({"**/": "(.*/)?", "**": ".*", "*": "[^/]*", "?": "[^/]"}.get(part, re.escape(part))
                   for part in re.split(r"(\*\*/|\*\*|\*|\?)", glob))


def folded(path):
    """A path as Windows and macOS compare it: without case."""
    return path.lower() if sys.platform in ("win32", "darwin") else path


class Project:
    def __init__(self, root, settings=None):
        """The project of a folder, with the settings in its file or, before there is one, with those that are given."""
        self.root = os.path.realpath(root)
        self.name = json.loads((PLUGIN / ".claude-plugin" / "plugin.json").read_text("utf-8"))["name"]
        self.file = f".claude/{self.name}.json"
        self.settings = settings or self.read()
        if self.settings is None:
            return
        found = fault(self.settings, json.loads((PLUGIN / "settings.schema.json").read_text("utf-8")))
        if found:
            raise BrokenSettings(found)
        self.roles = self.settings.get("roles", {})
        self.lead = self.settings.get("lead")
        self.commits = self.settings.get("commits", [self.lead])
        self.committers = ", ".join(filter(None, self.commits)) or "the user"
        self.clear_at = self.settings.get("clearAt", CLEAR_AT)
        self.warn_at = self.settings.get("warnAt", self.clear_at * 3 // 4)
        for key, names in (("lead", [self.lead] if self.roles else []), ("commits", self.commits if self.roles else [])):
            for name in names:
                if name not in self.roles:
                    raise BrokenSettings(f"{key} names {name}, which is not one of the roles")
        if self.warn_at > self.clear_at:
            raise BrokenSettings("warnAt is over clearAt")

    def read(self):
        try:
            return json.loads(Path(self.root, self.file).read_text("utf-8-sig"))
        except FileNotFoundError:
            return None
        except ValueError as error:
            raise BrokenSettings(f"it is not JSON ({error})")

    def inside(self, path):
        """The path from the root, with /, or None if it is outside the project."""
        real = os.path.realpath(path)
        if folded(real) == folded(self.root):
            return ""
        return real[len(self.root) + 1:].replace(os.sep, "/") if folded(real).startswith(folded(self.root) + os.sep) else None

    def may_write(self, role, relative):
        rule = self.roles[role]
        given = [glob for glob in rule["writes"] if not glob.startswith("!")] + [rule.get("state", "")]
        taken = [glob[1:] for glob in rule["writes"] if glob.startswith("!")]
        matches = [any(re.fullmatch(folded(pattern(glob)), folded(relative)) for glob in globs if glob) for globs in (given, taken)]
        return matches[0] and not matches[1]

    def state_of(self, role):
        """The state file that a session of this role saves, from the root, or None. Without roles, every session saves."""
        shared = self.settings["state"]
        if not self.roles:
            return shared
        if role is None:
            return None
        return self.roles[role].get("state") or (shared if self.may_write(role, shared) else None)

    def stamp(self, relative):
        try:
            found = os.stat(os.path.join(self.root, relative))
            return f"{found.st_mtime_ns}:{found.st_size}"
        except OSError:
            return "missing"


class Notes:
    """What the hooks remember, one small file per fact, so that calls that run at the same time do not collide."""

    def __init__(self, project, session):
        data = Path(os.environ["CLAUDE_PLUGIN_DATA"])
        self.python = data / "python"   # read by run.sh
        self.folder = data / "sessions" / re.sub(r"[^\w-]", "", session)
        self.lead = data / "leads" / f"{hashlib.sha256(folded(project).encode()).hexdigest()[:16]}.json"

    def read(self, name):
        try:
            return (self.folder / name).read_text("utf-8")
        except FileNotFoundError:
            return None

    def write(self, name, text=""):
        self.folder.mkdir(parents=True, exist_ok=True)
        (self.folder / name).write_text(text, "utf-8")

    def drop(self, name):
        if (self.folder / name).exists():
            (self.folder / name).unlink()

    def first(self, name, text=""):
        """True the first time that this text is noted under this name."""
        if self.read(name) == text:
            return False
        self.write(name, text)
        return True


def lasting(project, notes):
    """The notes that outlive a clear, kept under the desktop app's id of the session; elsewhere, those of the session."""
    host = os.environ.get("CLAUDE_CODE_HOST_SESSION_ID")
    return Notes(project.root, host) if host else notes


def run(act):
    """Runs a hook: act(event, project, notes) gives the JSON it answers with, or None."""
    root = os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()
    answer, trouble, event = None, None, {}
    try:
        event = json.loads(sys.stdin.buffer.read().decode("utf-8"))
        project = Project(root)
        if project.settings is not None:
            answer = act(event, project, Notes(project.root, event["session_id"]))
    except BrokenSettings as error:
        trouble = f"its settings file is not valid, so it does nothing here: {error}."
    except Exception as error:
        trouble = f"a hook did not run ({type(error).__name__}: {error})."
    if trouble:
        try:
            is_new = Notes(os.path.realpath(root), event.get("session_id", "none")).first("trouble", trouble)
        except Exception:   # nowhere to note it: better said twice than never
            is_new = True
        name = json.loads((PLUGIN / ".claude-plugin" / "plugin.json").read_text("utf-8"))["name"]
        answer = {"systemMessage": f"{name}: {trouble}"} if is_new else None
        if answer and event.get("hook_event_name") == "SessionStart":   # so that Claude knows it too, and clear.js is silent
            answer["hookSpecificOutput"] = {"hookEventName": "SessionStart", "additionalContext": answer["systemMessage"]}
    if answer:
        sys.stdout.buffer.write(json.dumps(answer).encode("ascii"))
