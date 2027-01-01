"""What the three hooks share: the project's settings, the session's role and the notes they leave for each other.

A hook never stops a session by accident. Without a settings file it does nothing; with a broken one, or after an error
of its own, it says so once per session and lets the session go on.
"""
import hashlib
import json
import os
import re
import sys
from functools import lru_cache
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
CLEAR_AT = 200_000   # as in clear.js
TAIL = 1 << 20   # bytes of the transcript that are read first
TOPIC = 40   # characters of a topic that count: it names a session and a file
NONE = "none"   # `Role: none`: the user takes the role off a session
KINDS = {"object": (dict, "an object"), "array": (list, "a list"), "string": (str, "a text"), "integer": (int, "a whole number"), "boolean": (bool, "true or false")}


class BrokenSettings(Exception):
    pass


def fault(value, rule, where="the file"):
    """How a value breaks its rule in settings.schema.json, or None. It knows the keywords that file uses, no others."""
    kind, name = KINDS[rule["type"]]
    if not isinstance(value, kind) or isinstance(value, bool) != (kind is bool):
        return f"{where} must be {name}"
    if kind is bool:
        return None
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


def braces(text):
    """The texts that a shell makes of one with braces, such as a.{js,py}. A range, {1..9}, becomes a wildcard."""
    found = re.search(r"\{([^{}]*(?:,|\.\.)[^{}]*)\}", text)
    if not found:
        yield text
        return
    for part in found[1].split(",") if "," in found[1] else "*":
        yield from braces(text[:found.start()] + part + text[found.end():])


@lru_cache(maxsize=None)
def plain(glob):
    """A pattern of `writes` without its other spellings: ./notes/ is notes/**, **/**/ is **/, and each brace a pattern."""
    glob = re.sub(r"^(\./)+", "", glob).lstrip("/")
    glob = re.sub(r"(\*\*/)+", "**/", glob + ("**" if glob.endswith("/") else ""))
    return list(braces(glob))


@lru_cache(maxsize=None)
def pattern(glob):
    """A pattern of `writes` as a regular expression. notes/** and notes/ mean the folder and all in it."""
    def expression(glob):
        if glob.endswith("/**"):
            return expression(glob[:-3]) + "(/.*)?"
        return "".join({"**/": "(.*/)?", "**": ".*", "*": "[^/]*", "?": "[^/]"}.get(part, re.escape(part))
                       for part in re.split(r"(\*\*/|\*\*|\*|\?)", glob))
    return "|".join(map(expression, plain(glob)))


def matched(globs, path):
    """Whether one of some patterns names a path, written with / and from where the patterns begin."""
    return any(re.fullmatch(folded(pattern(glob)), folded(path)) for glob in globs)


def may_hold(glob, folder):
    """Whether a pattern can name something below a folder, by their texts alone."""
    names = folder.split("/")
    for parts in (one.split("/") for one in plain(glob)):
        for part, name in zip(parts, names):
            if part == "**":
                return True
            if not matched([part], name):
                break
        else:
            if len(parts) > len(names):
                return True
    return False


def folded(path):
    """A path as Windows and macOS compare it: without case."""
    return path.lower() if sys.platform in ("win32", "darwin") else path


def unprefixed(path):
    """A path of Windows without the \\\\?\\ that may go before it."""
    return re.sub(r"^[\\/]{2}[?.][\\/](UNC[\\/])?", lambda found: "\\\\" if found[1] else "", path, flags=re.I) if os.name == "nt" else path


def far(path, home=""):
    """Whether a path is on another computer, as its text says, \\\\host\\... or //host/..., and `home` is not there too. Only to ask
    whether such a path exists is already a call over the network."""
    return os.name == "nt" and bool(re.match(r"[\\/]{2}[^\\/]", path)) and os.path.splitdrive(path)[0].lower() != os.path.splitdrive(home)[0].lower()


def linked(path):
    """Where a link leads, or None if the path is no link. It is read and not followed."""
    try:
        return unprefixed(os.readlink(path))
    except (OSError, ValueError):
        return None


@lru_cache(maxsize=None)
def followed(path, home, left=40):
    """A whole path once its links are read, one after another. It stops at what is on another computer, and opens nothing there."""
    parent, name = os.path.split(path)
    if far(path, home) or not name:
        return path
    parent = followed(parent, home, left)
    if far(parent, home):
        return parent
    target = linked(os.path.join(parent, name)) if left else None
    return os.path.join(parent, name) if target is None else followed(os.path.normpath(os.path.join(parent, target)), home, left - 1)


real_folder = lru_cache(maxsize=None)(os.path.realpath)


def slug_of(topic):
    """A topic as the name of a file has it, `Asia & Pacific` as asia-pacific, or an empty text if it has no letter nor number."""
    return re.sub(r"[\W_]+", "-", topic.lower()).strip("-")


def topic_of(text):
    """The topic in what follows `Role: data:` or, in a title, `data:`; an empty text if there is none. The task may come after it, on
    the same line."""
    topic = re.split(r"\.(?:\s|$)", text)[0].strip()[:TOPIC].strip()
    return topic if slug_of(topic) else ""


def state_of_topic(state, topic):
    """The state beside that of a role for one more session of it: work/state_data.md is work/state_data-charts.md for `data: charts`."""
    slug, (start, ending) = slug_of(topic), os.path.splitext(state)
    return f"{start}-{slug}{ending}" if slug else state


def role_titled(project, title):
    """The role that a title gives, or None. What comes after the colon is a topic, or the task: Claude often adds it, and the app
    keeps the title so."""
    name = (title or "").partition(":")[0].strip()
    return name if name in project.roles else None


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
        # What a pattern of `outside` names is closed with all that it holds: C:/data is C:/data/**.
        self.outside = {re.sub(r"/*(/\*\*)?$", "", glob.replace(os.sep, "/")) + "/**": names for glob, names in self.settings.get("outside", {}).items()}
        for key, names in (("lead", [self.lead] if self.roles else []), ("commits", self.commits if self.roles else []),
                           *((f"outside, {glob},", names) for glob, names in self.outside.items())):
            for name in names:
                if name not in self.roles:
                    raise BrokenSettings(f"{key} names {name}, which is not one of the roles")
        shared = {"state": self.settings["state"], **{f"folders.{key}": path for key, path in self.settings.get("folders", {}).items()}}
        for role, rule in self.roles.items():
            if re.search(r"[/\\:]", role) or role.lower() == NONE:
                raise BrokenSettings(f"a role cannot be called {role}")
            shared.update({f"roles.{role}.state": rule["state"]} if "state" in rule else {})
        for key, path in shared.items():
            if self.strays(path):
                raise BrokenSettings(f"{key} must be inside the project, and {path} is not")
        for role, rule in self.roles.items():
            for glob in rule["writes"]:
                if re.search(r"(^|/)\.\.(/|$)|^[./]*$", glob.lstrip("!")):
                    raise BrokenSettings(f"roles.{role}.writes: {glob} names nothing in the project")
        for glob in self.outside:
            if not re.match(r"[A-Za-z]:/|//[^/]" if os.name == "nt" else "/", glob) or re.search(r"(^|/)\.\.(/|$)", glob):
                raise BrokenSettings(f"outside: {glob} is not a whole path")
            if self.within(os.path.normpath(self.start_of(glob))) is not None:
                raise BrokenSettings(f"outside: {glob} is inside the project, where the `writes` of each role say who may write")
        if self.warn_at > self.clear_at:
            raise BrokenSettings("warnAt is over clearAt")

    def read(self):
        try:
            return json.loads(Path(self.root, self.file).read_text("utf-8-sig"))
        except FileNotFoundError:
            return None
        except ValueError as error:
            raise BrokenSettings(f"it is not JSON ({error})")

    def within(self, path):
        """A whole path, from the root and with /, or None if it is outside the project. Links are not looked at."""
        if folded(path) == folded(self.root):
            return ""
        return path[len(self.root) + 1:].replace(os.sep, "/") if folded(path).startswith(folded(self.root) + os.sep) else None

    def real(self, path, is_link_kept=False):
        """A path as the disk has it, its links followed (`is_link_kept`: but for its own), or None if it is on another computer."""
        parent, name = os.path.split(os.path.abspath(unprefixed(path)))
        if name and is_link_kept:
            parent = followed(parent, self.root)
        else:
            parent, name = os.path.split(followed(os.path.join(parent, name), self.root))
        if far(parent, self.root):
            return None
        path = os.path.join(real_folder(parent), name)
        return os.path.realpath(path) if "~" in name and linked(path) is None else path   # a short name of Windows

    def inside(self, path):
        """The path from the root, once its links are followed, or None if it is outside the project."""
        path = self.real(path)
        return None if path is None else self.within(path)

    def strays(self, path):
        """Whether a path of the settings leads out of the project, by itself or through a link."""
        return bool(re.match(r"[/\\]|[A-Za-z]:", path)) or self.within(followed(os.path.normpath(os.path.join(self.root, path)), self.root)) is None

    def globs(self, role):
        """The patterns that give a role what it may write, and those that take it away."""
        rule = self.roles[role]
        return ([*(glob for glob in rule["writes"] if not glob.startswith("!")), *([rule["state"]] if "state" in rule else [])],
                [glob[1:] for glob in rule["writes"] if glob.startswith("!")])

    def may_write(self, role, relative):
        given, taken = (matched(globs, relative) for globs in self.globs(role))
        return given and not taken

    @staticmethod
    def start_of(glob):
        """The folder where a pattern of `outside` begins: what goes before its first wildcard."""
        return re.match(r"[^*?{]*/", glob)[0]

    def shut_to(self, role):
        """The patterns of `outside` that close something to a role, {pattern: the roles that may}. One that begins in a link is
        given as the disk has it too."""
        found = {}
        for glob, names in self.outside.items():
            if role not in names:
                start = self.start_of(glob)
                real = self.real(start)
                found[glob] = names
                if real:   # not on another computer
                    found[f"{real.replace(os.sep, '/').rstrip('/')}/{glob[len(start):]}"] = names
        return found

    def may_write_all(self, role, folder):
        """Whether the patterns alone tell that a role may write all that a folder holds, whatever it is."""
        given, taken = ([one for glob in globs for one in plain(glob)] for globs in self.globs(role))
        start = folded(f"{folder}/" if folder else "")
        reached = [folded(re.split(r"[*?]", glob)[0]) for glob in taken]
        return any(glob.endswith("**") and re.fullmatch(folded(pattern(glob)), folded(folder)) for glob in given) and not any(
            reach.startswith(start) or start.startswith(reach) for reach in reached)

    def state_of(self, role):
        """The state file that a session of this role saves, from the root, or None. Without roles, every session saves."""
        shared = self.settings["state"]
        if not self.roles:
            return shared
        if role is None:
            return None
        return self.roles[role].get("state") or (shared if self.may_write(role, shared) else None)

    def take_topic(self, role, topic):
        """Gives this session, `role: topic`, a state beside that of its role, if the role has one of its own. From there on it is what
        `state_of` and `may_write` know of the role."""
        rule = self.roles[role]
        if "state" in rule:
            self.roles[role] = {**rule, "state": state_of_topic(rule["state"], topic)}

    def limits(self, role):
        """The tokens from which a session of this role is asked to save its state, and those from which it is cleared."""
        own = self.roles.get(role, {}).get("clearAt")
        return (own * 3 // 4, own) if own else (self.warn_at, self.clear_at)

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

    def keep_python(self):
        """Notes the Python that runs this, which works, if run.sh has none noted."""
        if not self.python.exists() or not self.python.stat().st_size:
            self.python.parent.mkdir(parents=True, exist_ok=True)
            self.python.write_text(sys.executable, "utf-8")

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


def lasting(project, notes):
    """The notes that outlive a clear, kept under the desktop app's id of the session; elsewhere, those of the session."""
    host = os.environ.get("CLAUDE_CODE_HOST_SESSION_ID")
    return Notes(project.root, host) if host else notes


def lead_of(notes):
    """Where the session that directs this project is, {"address", "host"}, or None if none is noted, or another hook is writing it now."""
    try:
        return json.loads(notes.lead.read_text("utf-8"))
    except (FileNotFoundError, ValueError):
        return None


def news_of(project, notes):
    """What the session that directs has changed of this one since its last message, told once, or None."""
    kept = lasting(project, notes)
    news = kept.read("news")
    kept.drop("news")
    return news


def role_of(project, notes):
    """The role that start.py noted for this session, or None if the settings do not have it. `project` takes its topic."""
    role = notes.read("role")
    if role not in project.roles:
        return None
    project.take_topic(role, lasting(project, notes).read("topic") or "")   # the session that directs may have changed it since
    notes.first("state", project.state_of(role) or "")   # for clear.js
    return role


def run(act):
    """Runs a hook: act(event, project, notes) gives the JSON it answers with, or None."""
    root = os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()
    answer, trouble, event = None, None, {}
    try:
        event = json.loads(sys.stdin.buffer.read().decode("utf-8"))
        project = Project(root)
        if project.settings is not None:
            notes = Notes(project.root, event["session_id"])
            notes.keep_python()
            answer = act(event, project, notes)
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
