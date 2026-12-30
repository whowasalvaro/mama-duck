"""Reads a shell command before it runs: which files it would write, remove or move, and which repositories it would change.

`changes()` cuts the command into simple commands, as a shell does, follows the folder and the variables from one to the
next, looks inside what wraps another command (`bash -c`, `timeout`, `xargs`, `$(...)`, inline Python) and asks of each
program what it writes and what it takes away. What it cannot know, such as what a script file does, it leaves out; but a
command that removes or moves something that cannot be told is given as `unsure`.
"""
import ast
import fnmatch
import itertools
import os
import re
import time

from common import PLUGIN, braces, far, folded, unprefixed

UNKNOWN = "\0"                                        # stands for text that only exists while the command runs
VARIABLE = re.compile("\x02(.+?)\x03")                # a variable inside a word
FOUND = "\x02{}\x03"                                  # what `find` or `xargs` puts in place of {}
NOWHERE = re.compile(r"/dev/(null|std\w+|tty|fd/\d+)|nul|\$null|-|&\d", re.I)
ASSIGNED = re.compile(r"([A-Za-z_]\w*)(\+?)=(.*)", re.S)
GIVES = re.compile(r"(\+|-|\*|/|%|\?\?)?=(?!=)")      # what gives a value to a variable of PowerShell
METHOD = re.compile(r"(\]::|\.)(\w+)$")
TEXTS = r"\s*(?:(?:'[^']*'|\"[^\"$`]*\")\s*(?:,\s*)?)*"
# In a word of bash, braces in quotes are text, and the others are kept under these marks until the word ends.
MARKED = str.maketrans("{,}", "\x04\x05\x06")
UNMARKED = str.maketrans("\x04\x05\x06", "{,}")
SWAPPED = {**MARKED, **UNMARKED}
PATH_LIKE = re.compile(r"[\w .()@~:-]*[/\\][\w .()@~:/\\-]*")
INLINE = {"node", "deno", "ruby", "php", "perl"}      # with -e: code that is only searched for the paths it quotes
INLINE_WRITES = re.compile(r"write|append|copy|mkdir|open\W.*[>'\"][wa>]", re.I | re.S)
MOST = 100_000                                          # texts that a word can stand for
SECONDS = 10                                          # to look into folders; the hook has 30
WILD = re.compile(r"[*?\[]")
INLINE_TAKES = re.compile(r"unlink|\brename|\b(rm|remove|delete)\w*\s*\(", re.I)
INLINE_FILES = re.compile(r"unlink|\brm(dir|tree)?(Sync|_rf?)?\s*\(")   # these remove files, and nothing else is called so
BLOCKS = {"if", "elseif", "foreach", "for", "while", "until", "switch", "=", "return"}   # in PowerShell, a ( after them is no argument
PREPARE = "/skills/prepare/scripts/prepare.py"         # in this plugin: it changes the roles
READERS = set("""cat head tail less more wc ls stat file grep egrep fgrep rg diff cmp echo printf test [ sed awk git find sha1sum sha256sum md5sum
    dir type gc get-content gci get-childitem get-item test-path select-string sls write-output write-host cd""".split())
PASSES = {"grep": "viEFPxwz", "egrep": "viwx", "fgrep": "viwx", "sort": "runzfV", "uniq": "diuz", "head": "nz0-9", "tail": "nz0-9"}   # what gives some of the names that it gets
LEADING = {"if", "then", "else", "elif", "do", "while", "until", "!", "time"}    # another command follows them


class Command:
    def __init__(self):
        self.words, self.files, self.text = [], [], ""   # its words; the files it is sent to; what it is fed
        self.is_fed = self.is_inner = False              # after a |; inside the { } of PowerShell
        self.bare, self.given = [], None                 # of PowerShell: which words are not text in quotes; (variables, what they get)
        self.values_at, self.is_whole = 0, True          # where that begins in the words; whether it takes the place of what they had


def after_document(source, start, mark):
    """(where a here-document that begins at `start` ends, where the script goes on after its mark)."""
    end = re.compile(rf"^[ \t]*{re.escape(mark)}[ \t]*$", re.M).search(source, start)
    return (end.start(), end.end()) if end else (len(source), len(source))


def closing(source, start):
    """Where the parenthesis opened just before `start` closes. A here-document inside is text, whatever it holds."""
    depth, quote, marks, i = 1, None, [], start
    while i < len(source):
        c = source[i]
        document = not quote and re.compile(r"<<-?\s*(['\"]?)(\w+)\1").match(source, i)
        if document:
            marks.append(document[2])
            i = document.end() - 1
        elif c == "\n" and marks:
            for mark in marks:
                i = after_document(source, i + 1, mark)[1]
            marks, i = [], i - 1
        elif c == "\\" and quote != "'":
            i += 1
        elif quote:
            quote = None if c == quote else quote
        elif c in "'\"":
            quote = c
        elif c in "()":
            depth += 1 if c == "(" else -1
            if not depth:
                return i
        i += 1
    return len(source)


class TooMuch(Exception):
    """A folder could not be looked over in time."""


def entries(folder, until):
    """All that a folder holds, itself left out. Links are not followed."""
    for at, folders, files in os.walk(folder):
        if time.monotonic() >= until:
            raise TooMuch
        for name in (*folders, *files):
            yield os.path.join(at, name)


def matches(path, until, is_power):
    """What a path with wildcards names now, as the shell finds it before the program runs. ** goes down any number of folders."""
    folder, name = os.path.split(path)
    if not WILD.search(path) or folder == path:
        return [path] if os.path.lexists(path) else []
    if time.monotonic() >= until:
        raise TooMuch
    found = []
    for at in matches(folder, until, is_power):
        if name == "**":
            found += [at, *entries(at, until)]
            continue
        try:
            names = os.listdir(at) if WILD.search(name) else [name] if os.path.lexists(os.path.join(at, name)) else []
        except OSError:   # not a folder
            continue
        found += [os.path.join(at, one) for one in names if one == name or fnmatch.fnmatch(one, name) and (is_power or one[0] != "." or name[0] == ".")]
    return found


def arguments(source):
    """What is between the parentheses of a call, cut at its commas."""
    found, start, i = [], 0, 0
    while i < len(source):
        if source[i] in "'\"":
            i = source.find(source[i], i + 1) if source.find(source[i], i + 1) > 0 else len(source)
        elif source[i] == "(":
            i = closing(source, i + 1)
        elif source[i] == ",":
            found.append(source[start:i])
            start = i + 1
        i += 1
    return [*found, source[start:]] if source.strip() else []


class Reader:
    """Cuts a script into commands. `inner` holds the scripts found inside $( ) and ` `."""

    def __init__(self, source, is_power):
        self.source, self.is_power, self.at = source, is_power, 0
        self.commands, self.inner = [], []
        self.command, self.word, self.role, self.waiting, self.depth = Command(), None, "word", [], 0
        self.is_bare = False
        while self.at < len(source):
            self.step()
        self.end_command()

    def add(self, text):
        self.word = (self.word or "") + text

    def upto(self, text, start):
        """Where a text comes next, or the end of the script."""
        found = self.source.find(text, start)
        return len(self.source) if found < 0 else found

    def end_word(self):
        word, role, is_bare = self.word, self.role, self.is_bare
        if word is None:
            return
        self.word, self.role, self.is_bare = None, "word", False
        if self.is_power:
            words = [UNKNOWN if is_bare and re.fullmatch(r"@\w+", word) else word]   # Remove-Item @given
        else:
            words = [one.translate(UNMARKED) for one in itertools.islice(braces(word.translate(SWAPPED)), MOST)]
        if role == "word":
            self.command.words += words
            self.command.bare += [is_bare] * len(words)
        elif role == "file":
            self.command.files += words
        elif role == "text":
            self.command.text = words[0]
        elif role == "mark":
            self.waiting.append((words[0], self.command))

    def settle(self):
        """What a command of PowerShell gives to its variables: it is told if it is a text in quotes, a variable or a list of them."""
        command = self.command
        if not command.values_at and [word.lower() for word in command.words[1:2]] == ["in"] and VARIABLE.fullmatch(command.words[0]):
            command.values_at = 2   # foreach ($x in ...)
        at = command.values_at
        if not at:
            return
        values = command.words[at:]
        is_told = command.is_whole and bool(values) and not any(command.bare[at:])
        command.given = VARIABLE.findall(" ".join(command.words[:at])), "".join(values).split(",") if is_told else [UNKNOWN]
        command.words = [] if is_told else values

    def gives(self):
        """The = or += that comes next, if it gives a value to the variables of PowerShell that go before it."""
        before = [*self.command.words, *([] if self.word is None else [self.word])]
        return before and all(word == "=" or VARIABLE.search(word) for word in before) and GIVES.match(self.source, self.at)

    def call(self, method):
        """A call in PowerShell, [IO.File]::Delete('a') or $file.Delete(), as a command: its name, what it is called on, its arguments."""
        end = closing(self.source, self.at + 1)
        command, owner = Command(), self.word[:method.start()] + ("]" if method[1] == "]::" else "")
        command.words = [f"{'::' if owner.endswith(']') and method[1] == ']::' else '.'}{method[2].lower()}", owner or UNKNOWN]
        for argument in arguments(self.source[self.at + 1:end]):
            read = Reader(argument.strip(), True)
            is_text = len(read.commands) == 1 and isinstance(read.commands[0], Command) and read.commands[0].bare == [False]
            command.words.append(read.commands[0].words[0] if is_text else UNKNOWN)
            self.inner += [] if is_text else [argument]
        self.commands.append(command)
        self.word, self.is_bare, self.at = UNKNOWN, True, end + 1

    def end_command(self, mark=None):
        self.end_word()
        if self.is_power:
            self.settle()
        if self.command.words or self.command.files or self.command.given:
            self.commands.append(self.command)
        self.command, self.role = Command(), "word"
        self.command.is_inner = self.depth > 0
        if mark:
            self.commands.append(mark)

    def step(self):
        source, i = self.source, self.at
        c, ahead = source[i], source[i + 1:i + 2]
        escape = "`" if self.is_power else "\\"
        if self.is_power and re.match(r"@['\"]\r?\n", source[i:]):
            end = self.upto(f"\n{ahead}@", i)
            self.add(source[source.index("\n", i) + 1:end])
            self.at = end + 3
        elif self.is_power and c in "=+-*/%?" and self.gives():
            sign = self.gives()
            self.end_word()
            self.command.words.append("=")
            self.command.bare.append(True)
            self.command.values_at = len(self.command.words)
            self.command.is_whole = self.command.is_whole and sign.group() == "="
            self.at = sign.end()
        elif self.is_power and self.word is None and source.startswith("@(", i):   # a list
            end = closing(source, i + 2)
            is_text = re.fullmatch(TEXTS, source[i + 2:end])
            self.inner += [] if is_text else [source[i + 2:end]]
            self.add(",".join(text[1:-1] for text in re.findall(r"'[^']*'|\"[^\"]*\"", source[i + 2:end])) if is_text else UNKNOWN)
            self.at = end + 1
        elif self.is_power and c == "(" and self.word is not None and METHOD.search(self.word):
            self.call(METHOD.search(self.word))
        elif c == escape:
            self.add("" if ahead == "\n" else ahead)
            self.at += 2
        elif c == "'":
            end = self.upto("'", i + 1)
            self.add(source[i + 1:end])
            self.at = end + 1
        elif c == '"':
            self.quoted()
        elif c == "$" or c == "`":
            self.substitute()
        elif c == "\n":
            self.at += 1
            self.end_command()
            for mark, command in self.waiting:
                end, following = after_document(source, self.at, mark)
                command.text, self.at = source[self.at:end], following
            self.waiting = []
        elif c.isspace():
            self.end_word()
            self.at += 1
        elif c == "#" and self.word is None:
            self.at = self.upto("\n", i)
        elif c == ">" and "[[" in self.command.words and "]]" not in self.command.words:   # it compares
            self.add(c)
            self.at += 1
        elif c == ">" or c == "&" and ahead == ">":
            self.redirect()
        elif c == "<":
            self.end_word()
            sign = re.match(r"<<<|<<-?|<&\d|<", source[i:]).group()
            self.role = {"<<<": "text", "<<": "mark", "<<-": "mark", "<": "input"}.get(sign, "word")
            self.at += len(sign)
        elif c in ";|&":
            self.end_command()
            self.command.is_fed = c == "|" and "|" not in (ahead, source[i - 1:i])
            self.at += 1
        elif c == "(" and self.arithmetic():
            self.at = self.arithmetic()
        elif c == "(" and self.is_power and self.word is None and self.command.words and self.command.words[-1].lower() not in BLOCKS:
            end = closing(source, i + 1)   # Remove-Item (Join-Path a b)
            self.inner.append(source[i + 1:end])
            self.add(UNKNOWN)
            self.at = end + 1
        elif c in "()":
            self.end_command(c)
            self.at += 1
        elif c == "{" and self.word is None and (self.is_power or ahead.isspace()):
            self.depth += self.is_power
            self.end_command()
            self.at += 1
        elif c == "}" and (self.word is None or self.is_power and "{" not in self.word):
            self.end_command()
            self.depth = max(0, self.depth - self.is_power)
            self.at += 1
        else:
            self.add(c if self.is_power else c.translate(MARKED))
            self.is_bare = self.is_bare or c != ","
            self.at += 1

    def arithmetic(self):
        """Where (( )) ends, if one begins here: a > in it compares."""
        source, i = self.source, self.at
        if self.is_power or self.word is not None or not source.startswith("((", i):
            return None
        end = closing(source, i + 2)
        return end + 2 if source.startswith("))", end) else None

    def redirect(self):
        if self.word is not None and re.fullmatch(r"\d|\*", self.word):   # 2>file
            self.word = None
        self.end_word()
        sign = re.match(r"&?>{1,2}\|?(&(\d|-))?&?", self.source[self.at:])
        self.role = "word" if sign.group(1) else "file"
        self.at += sign.end()

    def quoted(self):
        source, escape = self.source, "`" if self.is_power else "\\"
        self.add("")
        self.at += 1
        while self.at < len(source) and source[self.at] != '"':
            c = source[self.at]
            if c == escape:
                following = source[self.at + 1:self.at + 2]
                self.add(following if self.is_power or following in '"\\$`' else c + following)
                self.at += 2
            elif c == "$" or c == "`":
                self.substitute(is_quoted=True)
            else:
                self.add(c)
                self.at += 1
        self.at += 1

    def substitute(self, is_quoted=False):
        """A variable, a $( ) or a ` `, at the current place."""
        source, i = self.source, self.at
        name = re.compile(r"\$\{?(env:\w+|\w+)(\})?", re.I).match(source, i)
        if source[i] == "`":
            end = self.upto("`", i + 1)
            self.inner.append(source[i + 1:end])
            self.add(UNKNOWN)
            self.at = end + 1
        elif source.startswith("$((", i):
            self.add(UNKNOWN)
            self.at = closing(source, i + 2) + 1
        elif source.startswith("$(", i):
            end = closing(source, i + 2)
            self.inner.append(source[i + 2:end])
            made = re.fullmatch(r"\s*mktemp((?: +-[dqut]+)*)(?: +([\w./~-]+X{3,}[\w.-]*))?\s*", self.inner[-1])
            self.add(UNKNOWN if not made else ("/tmp/" if "t" in made[1] or not made[2] else "") + (made[2] or "new"))
            self.at = end + 1
        elif source.startswith("${", i) and not (name and name[2]):   # ${name%.md}
            self.add(UNKNOWN)
            self.at = self.upto("}", i) + 1
        elif name:
            self.at = name.end()
            is_env = name[1].lower().startswith("env:")
            self.add(f"\x02{name[1].lower() if self.is_power and not is_env else name[1]}\x03")
            part = self.is_power and not is_quoted and re.compile(r"(?:\.(\w+)|\[[^\]]*\])(?!\w*\()").match(source, self.at)
            if part:   # $_.FullName is what $_ is; any other part of a variable, only PowerShell knows
                self.at = part.end()
                self.add("" if name[1] == "_" and (part[1] or "").lower() in ("fullname", "pspath") else UNKNOWN)
        else:
            self.add("" if source[i + 1:i + 2] in "'\"" and not self.is_power else "$")
            self.at += 1


# ---------- what each program writes ----------

def loose(args, takes=""):
    """The arguments that are no options. `takes`: the options whose value is the next word."""
    found, is_value = [], False
    for i, arg in enumerate(args):
        if is_value:
            is_value = False
        elif arg == "--":
            return found + args[i + 1:]
        elif arg in takes.split():
            is_value = True
        elif not arg.startswith("-") or arg == "-":
            found.append(arg)
    return found


def valued(args, *names):
    """The values of an option: -o x, -ox, --output x, --output=x."""
    found = []
    for i, arg in enumerate(args):
        for name in names:
            if arg == name:
                found += args[i + 1:i + 2]
            elif name.startswith("--") and arg.startswith(name + "="):
                found.append(arg[len(name) + 1:])
            elif not name.startswith("--") and arg.startswith(name) and not arg.startswith("--"):
                found.append(arg[len(name):])
    return found


def in_place(args):
    """The files of sed -i or perl -i: all but the script."""
    if not any(re.match(r"-[a-ln-zE0]{0,3}i|--in-place", arg) for arg in args):
        return []
    before_script = [arg for arg in args if re.match(r"-[a-zA-Z0]*[ef]$|--(expression|file)$", arg)]
    files = [arg for arg in loose(args, " ".join(before_script)) if arg]
    return files if before_script or any(arg.startswith("--expression=") for arg in args) else files[1:]


def packed(args):
    """tar: the folder where it unpacks, or the archive that it makes."""
    letters = "".join(arg for i, arg in enumerate(args) if re.match(r"-[a-zA-Z]+$" if i else r"-?[a-zA-Z]+$", arg))
    if "x" in letters or "--extract" in args:
        return valued(args, "-C", "--directory") or ["."]
    after = [value for arg, value in zip(args, args[1:]) if re.match(r"-?[a-zA-Z]*f$|--file$", arg)]
    return after[:1] if "c" in letters or "--create" in args else []


def downloaded(letter, *names):
    """curl and wget: the value of the option, also at the end of a group: -sSLo x, -qO-."""
    def written(args):
        found = [value for name in names for value in valued(args, name)]
        for i, arg in enumerate(args):
            group = re.match(rf"-[a-zA-Z]*?{letter}(.*)$", arg)
            found += [group[1]] if group and group[1] else args[i + 1:i + 2] if group else []
        return found
    return written


def curl(args):
    return ["."] if any(re.match(r"-[a-zA-Z]*O$|--remote-name$", arg) for arg in args) else downloaded("o", "--output")(args)


UNIX = {
    "tee": loose,
    "touch": lambda args: loose(args, "-d -t -r"),
    "mkdir": lambda args: loose(args, "-m"),
    "truncate": lambda args: loose(args, "-s -r"),
    "install": lambda args: loose(args, "-m -o -g") if "-d" in args else [],
    "dd": lambda args: [arg[3:] for arg in args if arg.startswith("of=")],
    "sed": in_place, "perl": in_place,
    "patch": lambda args: [] if "--dry-run" in args else valued(args, "-d") or loose(args, "-i -p")[:1] or ["."],
    "zip": lambda args: loose(args)[:1],
}


def packed_away(args):
    """tar and zip: the files that they remove once they are in the archive."""
    if "--remove-files" in args:
        files = loose(args[1:] if re.match(r"[a-zA-Z]+$", args[0]) else args, "-f --file -C --directory -T -X --exclude")
        return [f"{folder}/{file}" for folder in valued(args, "-C", "--directory") or ["."] for file in files]
    return loose(args)[1:] if any(re.match(r"-[a-zA-Z]*m[a-zA-Z]*$|--move$", arg) for arg in args) else []


def is_dry(args):
    return any(re.match(r"-[a-zA-Z]*n|--dry-run$", arg) for arg in args)


def placed(options=""):
    """What a copy or a move of Unix takes and where it puts it: (sources, target), the folder of -t or the last argument."""
    def split(args):
        target, rest = valued(args, "-t", "--target-directory"), loose(args, f"-t --target-directory {options}")
        return (rest, target[0]) if target else (rest[:-1], rest[-1]) if rest[1:] else ([], None)
    return split


def synced(args):
    return ([], None) if is_dry(args) else placed("-e --exclude --include")(args)


UNIX_PLACES = {   # what copies and moves
    "cp": placed("-S"), "ln": placed("-S"), "mv": placed("-S"), "rsync": synced, "scp": placed("-i -P -o -F"),
    "install": lambda args: ([], None) if "-d" in args else placed("-m -o -g")(args),
}
UNIX_TAKES = {   # what is gone, or no longer what it was, once the program ends
    **dict.fromkeys(("rm", "rmdir", "unlink", "rimraf", "trash", "trash-put"), loose),
    "shred": lambda args: loose(args, "-n -s"),
    "mv": lambda args: placed("-S")(args)[0],
    "rename": lambda args: loose(args)[1:],
    "rsync": lambda args: [] if is_dry(args) else (synced(args)[0] if "--remove-source-files" in args else []) + (
        [synced(args)[1]] if any(arg.startswith("--del") for arg in args) and synced(args)[1] else []),
    **dict.fromkeys(("gzip", "gunzip", "bzip2", "xz"), lambda args: [] if any(
        re.match(r"-[a-zA-Z0-9]*[cltk]|--(stdout|to-stdout|list|test|keep)$", arg) for arg in args) else loose(args, "-S")),
}
SWITCHES = re.compile(r"-(f|fo.*|rec.*|app.*|nocl.*|non.*|pas.*|wh.*|conf.*|verb.*|noty.*|dir.*|wait|r|p)$", re.I)


def parameters(args):
    """PowerShell's arguments: {name: value} and the rest. A list, a, b, is one."""
    joined = []
    for arg in args:
        if joined and (joined[-1].endswith(",") or arg.startswith(",")):
            joined[-1] += arg
        else:
            joined.append(arg)
    args, named, rest, i = joined, {}, [], 0
    while i < len(args):
        arg = args[i]
        if not re.match(r"-[A-Za-z]", arg):
            rest.append(arg)
        elif ":" in arg:
            name, value = arg[1:].split(":", 1)
            named[name.lower()] = value
        elif not SWITCHES.match(arg) and i + 1 < len(args):
            named[arg[1:].lower()] = args[i + 1]
            i += 1
        i += 1
    return named, rest


def cmdlet(*names, places=1, start=0):
    """What a cmdlet writes: its parameters of these names, or else its arguments in these places."""
    def written(args):
        named, rest = parameters([arg for arg in args if not re.fullmatch(r"/\w{1,5}(:\S*)?", arg)])   # del /q
        found = [value for name, value in named.items() if any(full.startswith(name) for full in names)]
        child = named.get("name")
        found = found or rest[start:start + places] or (["."] if child else [])
        return [part + (f"/{child}" if child else "") for value in found for part in value.split(",") if part]
    return written


PATHS = ("path", "literalpath", "filepath")
CMDLETS = {
    ("set-content", "sc", "add-content", "ac", "out-file", "tee-object", "tee", "export-csv", "epcsv", "export-clixml",
     "start-transcript", "new-item", "ni", "mkdir", "md"): cmdlet(*PATHS),
    ("expand-archive", "compress-archive"): cmdlet("destinationpath", start=1),
    ("invoke-webrequest", "iwr", "curl", "wget", "invoke-restmethod", "irm"): cmdlet("outfile", places=0),
}
POWER = {name: writer for names, writer in CMDLETS.items() for name in names}
REMOVERS = {"remove-item", "ri", "rm", "del", "erase", "rd", "rmdir", "clear-content", "clc"}
MOVERS = {"move-item", "mv", "move", "mi"}
LISTERS = {"get-childitem", "gci", "ls", "dir", "get-item", "gi"}


def power_placed(args):
    target = cmdlet("destinationpath", start=1)(args)
    return cmdlet(*PATHS)(args), target[0] if target else None


def is_piped(args):
    """Whether what a cmdlet works on comes from the one before: it names no path of its own."""
    named, rest = parameters(args)
    return not rest and not any(full.startswith(name) for name in named for full in PATHS)


POWER_PLACES = dict.fromkeys({"copy-item", "cp", "copy", "cpi"} | MOVERS, power_placed)
POWER_TAKES = {**dict.fromkeys(REMOVERS, cmdlet(*PATHS, places=99)), **dict.fromkeys(MOVERS | {"rename-item", "ren", "rni"}, cmdlet(*PATHS))}
SHARED = {   # the same in every shell
    "tar": packed, "curl": curl,
    "unzip": lambda args: [] if {"-l", "-p", "-t"} & set(args) else valued(args, "-d") or ["."],
    "wget": lambda args: downloaded("O", "--output-document")(args) or valued(args, "-P", "--directory-prefix") or ["."],
    **dict.fromkeys(("sort", "pandoc"), lambda args: valued(args, "-o", "--output")),
}


def mirrored(args):
    """robocopy and xcopy, whose switches begin with /."""
    rest = [arg for arg in args if not re.fullmatch(r"/\w+(:\S*)?", arg)]
    return (rest[:1], rest[1]) if rest[1:] else ([], None)


def purged(args):
    switches, (source, target) = {arg.upper() for arg in args}, mirrored(args)
    return (source if {"/MOV", "/MOVE"} & switches else []) + ([target] if {"/MIR", "/PURGE"} & switches and target else [])


SHARED_PLACES = {"robocopy": mirrored, "xcopy": mirrored}
SHARED_TAKES = {"robocopy": purged, "tar": packed_away, "zip": lambda args: [] if "--remove-files" in args else packed_away(args)}


# ---------- git and gh ----------

READS = set("""status diff log show ls-files ls-tree ls-remote cat-file rev-parse rev-list blame annotate grep describe shortlog
    merge-base for-each-ref show-ref name-rev check-ignore check-attr diff-tree diff-index diff-files count-objects var help
    version whatchanged range-diff cherry fsck archive clone init --version --help""".split())
SHOWS = {   # commands that only read with these first arguments; None: also with no argument
    "stash": ("list", "show"), "submodule": (None, "status", "summary"),
    "remote": (None, "-v", "--verbose", "show", "get-url"), "worktree": ("list",), "notes": (None, "list", "show"),
    "lfs": (None, "ls-files", "status", "env"),
    "apply": ("--check", "--stat", "--numstat", "--summary"), "bisect": ("log", "view"), "bundle": ("verify", "list-heads"),
}
LISTS_TAGS = {"-l", "--list", "-v", "--verify", "--contains", "--no-contains", "--merged", "--no-merged", "--points-at"}
GH_READS = {"view", "list", "status", "checks", "diff", "watch", "download", "clone"}


def git_change(args):
    """(folder of -C or None, the subcommand, what follows it, whether it changes something)."""
    folder, i = None, 0
    while i < len(args) and args[i].startswith("-") and args[i] not in READS:
        if args[i] == "-C":
            folder = args[i + 1] if i + 1 < len(args) else None
        i += 2 if args[i] in ("-C", "-c", "--git-dir", "--work-tree") else 1
    sub, rest = (args[i] if i < len(args) else "help"), args[i + 1:]
    first = rest[0] if rest else None
    if sub == "branch":
        reads = all(arg.startswith("-") for arg in rest) and not any(
            re.match(r"-[dDmMcCfu]$|--(delete|move|copy|force|set-upstream|unset-upstream|edit)", arg) for arg in rest) or \
            bool({"--list", "-l", "--contains", "--merged", "--no-merged"} & set(rest))
    elif sub == "config":
        reads = first in ("list", "get", "-l", "--list") or (first or "").startswith("--get") or len(loose(rest)) == 1 and not any(
            re.match(r"--(unset|remove|rename|add|replace|edit)|-e$|unset$|edit$", arg) for arg in rest)
    elif sub == "fetch":
        reads = not any(":" in arg and "://" not in arg and ":refs/remotes/" not in arg for arg in rest)
    elif sub == "tag":
        reads = not loose(rest) or bool(LISTS_TAGS & {arg.split("=")[0] for arg in rest}) or first.startswith("-n")
    elif sub == "reflog":
        reads = first not in ("expire", "delete", "drop", "write")
    elif sub == "symbolic-ref":
        reads = len(loose(rest)) == 1 and not {"-d", "--delete", "-m"} & set(rest)
    elif sub in SHOWS:
        reads = first in SHOWS[sub]
    else:
        reads = sub in READS
    return folder, sub, rest, not reads


def git_takes(sub, args):
    """(files that a git command takes or puts back as they were, whether it does so in the whole repository)."""
    named = args[args.index("--") + 1:] if "--" in args else None
    if sub in ("rm", "mv"):
        return ([] if "--cached" in args or is_dry(args) else loose(args) if sub == "rm" else loose(args)[:-1]), False
    if sub == "clean":
        return ([] if is_dry(args) else loose(args, "-e") or ["."]), False
    if sub == "restore":
        return ([] if {"--staged", "-S"} & set(args) and not {"--worktree", "-W"} & set(args) else loose(args, "-s --source")), False
    if sub == "checkout":
        return (loose(args, "-b -B --orphan") if named is None else named), False
    if sub == "stash" and (not args or args[0] in ("push", "save") or args[0].startswith("-")):
        return named or [], not named
    return [], sub == "reset" and "--hard" in args


def gh_change(args):
    words = loose(args, "-R --repo")
    if words[:1] == ["api"]:
        method = valued(args, "-X", "--method")
        sends = any(re.match(r"-[fF]|--(raw-)?field|--input", arg) for arg in args)
        changes = method[0].upper() != "GET" if method else "mutation" in " ".join(args) if words[1:2] == ["graphql"] else sends
    else:
        changes = len(words) > 1 and words[0] not in ("search", "browse") and words[1] not in GH_READS
    return " ".join(words[:2]) if changes else None


# ---------- inline Python ----------

ON_PATH = {"write_text", "write_bytes", "mkdir", "touch", "symlink_to", "hardlink_to"}
FIRST = {"os.mkdir", "os.makedirs", "os.truncate"}
GONE = {"os.remove", "os.unlink", "os.rmdir", "os.removedirs", "shutil.rmtree"}
SECOND = {"shutil.copy", "shutil.copy2", "shutil.copyfile", "shutil.copytree", "os.symlink", "os.link"}
MOVES = {"os.rename", "os.renames", "os.replace", "shutil.move"}
SAVES = {"to_csv", "to_parquet", "to_excel", "to_feather", "to_pickle", "savefig", "save", "savez", "savetxt", "extractall"}
RUNS = {"run", "call", "check_call", "check_output", "Popen", "system", "popen", "getoutput"}


class Python:
    """What an inline program writes, takes away and runs. If it cannot work out a path that is written, every path the program
    names counts; one that is taken away leaves it unsure."""

    def __init__(self, code):
        self.paths, self.scripts, self.folder, is_sure = [], [], None, True
        self.taken, self.placed, self.is_unsure = [], [], False   # what goes; the (source, target) of each copy or move
        try:
            tree = ast.parse(code)
        except SyntaxError:
            self.paths = [text for _, text in re.findall(r"(['\"])(.*?)\1", code) if PATH_LIKE.fullmatch(text)]
            return
        self.names, self.imported = {}, {}
        for node in ast.walk(tree):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                module = f"{node.module}." if isinstance(node, ast.ImportFrom) else ""
                self.imported.update((alias.asname, module + alias.name) if alias.asname else
                                     (alias.name, module + alias.name) for alias in node.names)
            elif isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
                self.names.setdefault(node.targets[0].id, []).append(node.value)
            elif isinstance(node, (ast.For, ast.comprehension)) and isinstance(node.target, ast.Name):
                self.names.setdefault(node.target.id, []).append(node.iter)
            elif isinstance(node, (ast.arg, ast.AugAssign)):
                name = node.arg if isinstance(node, ast.arg) else getattr(node.target, "id", "")
                self.names.setdefault(name, []).append(None)
        self.has_paths = any(name.startswith("pathlib") for name in self.imported.values())
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                for target in self.written(node):
                    values = self.values(target)
                    self.paths += values
                    is_sure = is_sure and bool(values)
                for target in self.gone(node):
                    values = self.values(target)
                    self.taken += values
                    self.is_unsure = self.is_unsure or not values
                self.runs(node)
        if not is_sure:
            self.paths += [node.value for node in ast.walk(tree) if isinstance(node, ast.Constant)
                           and isinstance(node.value, str) and PATH_LIKE.fullmatch(node.value)]

    def values(self, node, depth=10):
        """The texts that an expression can be, or [] if that is not known."""
        if not depth or node is None:
            return []
        if isinstance(node, ast.Constant):
            return [str(node.value)]
        if isinstance(node, ast.Name):
            options = [self.values(value, depth - 1) for value in self.names.get(node.id, [None])]
            return [text for texts in options for text in texts] if all(options) else []
        if isinstance(node, (ast.List, ast.Tuple)):
            options = [self.values(value, depth - 1) for value in node.elts]
            return [text for texts in options for text in texts] if all(options) else []
        if isinstance(node, ast.JoinedStr):
            return self.joined([getattr(part, "value", None) for part in node.values], "", depth)
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Div)):
            return self.joined([node.left, node.right], "/" if isinstance(node.op, ast.Div) else "", depth)
        if isinstance(node, ast.Call):
            *module, name = self.name(node.func).split(".")
            if module == ["tempfile"]:
                return ["/tmp/new"]
            if self.name(node.func) in ("os.getcwd", "Path.cwd", "pathlib.Path.cwd"):
                return ["."]
            if name in ("Path", "PurePath", "join", "str", "sorted", "list") or self.name(node.func) in ("glob.glob", "glob.iglob"):
                return self.joined(node.args, "/", depth) if node.args else []
            if name in ("glob", "rglob", "iterdir") and isinstance(node.func, ast.Attribute):
                deep = ["**"] if name == "rglob" else []
                return self.joined([node.func.value, *deep, *(node.args[:1] or ["*"])], "/", depth)
        return []

    def joined(self, nodes, link, depth):
        nodes = [ast.Constant(node) if isinstance(node, str) else node for node in nodes]
        return [link.join(parts) for parts in itertools.islice(itertools.product(*(self.values(node, depth - 1) for node in nodes)), MOST)]

    def name(self, node):
        if isinstance(node, ast.Attribute):
            return f"{self.name(node.value)}.{node.attr}"
        return self.imported.get(node.id, node.id) if isinstance(node, ast.Name) else "?"

    def written(self, call):
        """The expressions that name what a call writes."""
        name, args = self.name(call.func), call.args
        attribute = name.split(".")[-1]
        keywords = {keyword.arg: keyword.value for keyword in call.keywords}
        if name == "os.chdir":
            self.folder = (self.values(args[0]) or [None])[0] if args else None
        if name == "os.open":
            return args[:1] if re.search("WRONLY|RDWR|CREAT", "".join(map(ast.dump, args[1:]))) else []
        if attribute == "open":   # open(path, mode), gzip.open(path, mode) or path.open(mode)
            first = "".join(self.values(args[0])) if args else ""
            is_method = "." in name and (not args or bool(re.fullmatch("[rwxabt+]{1,4}", first)))
            mode = keywords.get("mode") or next(iter(args[0 if is_method else 1:]), None)
            if mode is None or not re.search("[wax+]", "".join(self.values(mode)) or "w"):
                return []
            return [call.func.value] if is_method else args[:1] or [keywords.get("file")]
        if name in FIRST:
            return args[:1]
        if name in SECOND or name in MOVES:
            target = args[1:2] or [keywords.get("dst")]
            self.placed += itertools.product(self.values(args[0]) if args else [], self.values(target[0]))
            return target
        if attribute in ON_PATH and "." in name:
            return [call.func.value]
        if attribute in ("rename", "replace") and len(args) == 1 and not keywords:   # of a path, or of a table of pandas
            return [args[0]] if self.has_paths else [call.func.value, args[0]]
        if attribute in SAVES and "." in name:
            return args[:1] or [None]
        return []

    def gone(self, call):
        """The expressions that name what a call removes or moves."""
        name, args = self.name(call.func), call.args
        attribute = name.split(".")[-1]
        if name in GONE or name in MOVES:
            return args[:1] or [None]
        if attribute in ("unlink", "rmdir") and "." in name or (
                attribute in ("rename", "replace") and self.has_paths and len(args) == 1 and not call.keywords and "." in name):
            return [call.func.value]
        return []

    def runs(self, call):
        if self.name(call.func).split(".")[-1] not in RUNS or not call.args:
            return
        if isinstance(call.args[0], (ast.List, ast.Tuple)):
            self.scripts.append([(self.values(item) or [UNKNOWN])[0] for item in call.args[0].elts])
        else:
            self.scripts += self.values(call.args[0])


# ---------- the walk ----------

class Walk:
    def __init__(self, folder, is_power, seconds=None):
        self.folder, self.is_lost, self.is_power, self.folders, self.pushed = folder, False, is_power, [], []
        self.names, self.paths, self.repositories = {}, [], []
        self.taken, self.placed, self.unsure = [], [], []   # what goes; (source, where it is put); what goes and cannot be told
        self.put_back = []   # what git removes or puts back as it was, .git itself left out
        self.swept = []   # (folder, what) of each git command that puts in a commit whatever has changed, and not files that it names
        self.listed = {}   # what `find` or Get-ChildItem would list, looked for only if something is done to it
        self.is_fed, self.until = False, time.monotonic() + (SECONDS if seconds is None else seconds)
        self.home, self.is_vague, self.is_found = folder, False, False
        self.is_preparing = False   # it runs the script that changes the roles

    def script(self, source, is_power=None, depth=6):
        if not depth:
            return
        outer = self.is_power
        self.is_power = is_power = outer if is_power is None else is_power
        self.is_vague = self.is_vague or is_power and bool(re.search(r"\b(function|filter|param)\b", source, re.I))   # its variables come from who calls it
        reader = Reader(source, is_power)
        for inner in reader.inner:
            before = self.folder, self.is_lost
            self.script(inner, depth=depth - 1)
            self.folder, self.is_lost = before
        self.is_found = any(re.search(r"\bprepare\.py\b", inner, re.I) for inner in reader.inner)   # python "$(find . -name prepare.py)"
        for command in reader.commands:
            if command == "(":
                self.folders.append((self.folder, self.is_lost))
            elif command == ")":
                self.folder, self.is_lost = self.folders.pop() if self.folders else (self.folder, self.is_lost)
            else:
                self.is_fed = command.is_fed
                if not command.is_fed and not command.is_inner:   # a new pipeline: nothing has been listed for it
                    for name in ("_", "{}"):
                        self.names.pop(name, None)
                        self.listed.pop(name, None)
                elif command.is_fed and not is_power and not self.passes(command.words):   # what comes out of it are other names
                    self.names.pop("{}", None)
                    self.listed.pop("{}", None)
                if command.given:
                    held = [text for value in command.given[1] for text in self.held(value)]
                    for name in command.given[0]:   # inside { }, of an `if`, it may be what it was
                        self.names[name] = [*(self.names.get(name, []) if command.is_inner else []), *held]
                for file in command.files:
                    self.write(file)
                self.run(command.words, command.text, depth)
        self.is_power = outer

    def passes(self, words):
        """Whether a command gives, of the names that it is fed, some or all, as they came."""
        program, args = re.split(r"[/\\]", words[0])[-1] if words else "", words[1:]
        options = PASSES.get(program)
        return program == "xargs" or options is not None and len(loose(args, "-n")) <= ("grep" in program) and all(
            re.fullmatch(rf"-[{options}]+", arg) for arg in args if arg.startswith("-"))

    def held(self, word):
        """What a word stands for now, to be kept for a variable."""
        return [*self.expand(word), *([] if self.is_told(word) else [UNKNOWN])]

    def expand(self, word):
        """What a word can be once its variables are filled in, or [] if that is not known."""
        if UNKNOWN in word:
            return []
        parts = VARIABLE.split(word)
        options = [[part] if i % 2 == 0 else self.variable(part) for i, part in enumerate(parts)]
        return ["".join(parts) for parts in itertools.islice(itertools.product(*options), MOST)]

    def variable(self, name):
        if name in self.listed:
            self.names[name] = self.found(*self.listed.pop(name))
        if name in self.names:
            return [text for text in self.names[name] if UNKNOWN not in text]
        if name.lower() == "pwd":
            return [] if self.is_lost else [self.folder]
        name = name[4:] if name.lower().startswith("env:") else "" if self.is_power or name in ("_", "{}") else name
        return [os.environ[name]] if name in os.environ else []

    def path(self, text):
        text = os.path.expanduser(text)
        if os.name == "nt":
            text = re.sub(r"^/([a-zA-Z])(?=/|$)", r"\1:", unprefixed(text))   # /c/... of Git Bash
            text += "/" if text.endswith(":") else ""
        return os.path.normpath(os.path.join(self.folder, text))

    def near(self, test, path):
        """What a test of the disk, such as os.path.isdir, says of a path. One of another computer is not asked for."""
        return not far(path, self.home) and test(path)

    def seen(self, path, word):
        """What a path with wildcards names now. If there is no time to see it, what `word` names cannot be told."""
        try:
            return [] if far(path, self.home) else matches(path, self.until, self.is_power)
        except TooMuch:
            self.unsure.append(word)
            return []

    def places(self, word):
        """The paths that a word names, those of its wildcards too."""
        found = [self.path(text) for text in self.expand(word)
                 if text and not NOWHERE.fullmatch(text) and not re.match(r"[^/\\]{2,}:", text)]   # host:path is elsewhere
        return list(dict.fromkeys(found + [path for wild in found if WILD.search(wild) for path in self.seen(wild, word)]))

    def write(self, word):
        self.paths += self.places(word)

    def is_told(self, word):
        """Whether all that a word can stand for is known. In PowerShell, only a text that the script itself gives to a variable."""
        def is_known(name):
            values = self.variable(name)
            return bool(values) and not any(UNKNOWN in text for text in self.names.get(name, [])) and not (
                self.is_power and name != "_" and (self.is_vague or name == "pwd"))
        return UNKNOWN not in word and all(map(is_known, VARIABLE.findall(word)))

    def take(self, word):
        """A word that names what a command removes, moves or empties."""
        texts = self.expand(word)
        if not texts or len(texts) == MOST or not self.is_told(word) or self.is_lost and not all(map(os.path.isabs, texts)):
            self.unsure.append(word)
        self.taken += self.places(word)
        if VARIABLE.search(word):   # F="a b"; rm $F
            self.taken += [path for text in texts if " " in text for part in text.split() for path in self.seen(self.path(part), word)]

    def place(self, sources, target, is_content=False):
        """A copy or a move: it writes its target or, if that is a folder, what goes into it."""
        self.write(target)
        for at in self.places(target):
            for source in sources:
                is_all = source.endswith("/.") or is_content
                for path in self.places(source):
                    self.placed.append((path, at if is_all or not self.near(os.path.isdir, at) else os.path.join(at, os.path.basename(path))))

    def run(self, words, text, depth):
        is_power, words = self.is_power, list(words)
        while words:
            assigned = not is_power and ASSIGNED.fullmatch(words[0])
            if assigned:
                self.keep(assigned)
                words = words[1:]
            elif words[0] in LEADING:
                words = words[1:]
            else:
                break
        if not words:
            return
        if words[0] == "for" and words[2:3] == ["in"]:
            self.names[words[1]] = [text for word in words[3:] for text in self.held(word)]
            return
        if is_power and words[1:] and re.fullmatch(r"(::|\.)\w+", words[0]):
            self.method(*words[:2], [*words[2:], UNKNOWN, UNKNOWN])
            return
        program = re.sub(r"\.exe$", "", re.split(r"[/\\]", (self.expand(words[0]) or [""])[0])[-1].lower())
        args = words[1:]
        self.ran(program, args, text)
        self.is_preparing = self.is_preparing or program not in READERS and (
            any(map(self.is_prepare, words)) or self.is_found and any(UNKNOWN in word for word in words))
        if program in ("cd", "pushd", "chdir", "set-location", "sl", "push-location"):
            targets = loose(args)
            known = self.expand(targets[0]) if targets and targets[0] != "-" else []
            if program in ("pushd", "push-location"):
                self.pushed.append((self.folder, self.is_lost))
            if known:
                self.is_lost = self.is_lost and not os.path.isabs(known[0])
                self.folder = self.path(known[0])
            elif targets:
                self.is_lost = True
        elif program in ("popd", "pop-location"):
            self.folder, self.is_lost = self.pushed.pop() if self.pushed else (self.folder, self.is_lost)
        elif program in ("export", "declare", "local", "readonly"):
            for found in filter(None, map(ASSIGNED.fullmatch, args)):
                self.keep(found)
        elif program in ("read", "mapfile", "readarray") and not is_power:
            self.names.update((name, [UNKNOWN]) for name in loose(args, "-d -n -N -p -t -u"))
        elif program in ("set-variable", "sv", "new-variable", "nv"):
            self.names = {name: [UNKNOWN] for name in self.names}
        elif program == "git":
            folder, sub, rest, is_change = git_change([(self.expand(arg) or [arg])[0] for arg in args])
            if is_change:
                self.git(self.path(folder) if folder else self.folder, sub, rest, args[len(args) - len(rest):])
        elif program == "gh":
            change = gh_change([(self.expand(arg) or [arg])[0] for arg in args])
            if change:
                self.repositories.append((self.folder, f"gh {change}"))
        elif re.fullmatch(r"python[\d.]*w?|py|pypy3?", program):
            self.python(args, text, depth)
        elif program in ("bash", "sh", "zsh", "dash", "ksh", "powershell", "pwsh", "cmd"):
            at = next((i for i, arg in enumerate(args) if re.fullmatch(r"-[a-z]*c|-command|//?[ck]", arg, re.I)), None)
            is_inner_power = program in ("powershell", "pwsh", "cmd")
            script = text if at is None else " ".join(args[at + 1:] if is_inner_power else args[at + 1:at + 2])
            self.script(VARIABLE.sub(r"$\1", script), is_inner_power, depth - 1)
        elif program in ("eval", "invoke-expression", "iex", "trap"):
            self.script(VARIABLE.sub(r"$\1", " ".join(loose(args)[:1 if program == "trap" else None])), depth=depth - 1)
        elif program == "find":
            self.find(args, text, depth)
        elif program == "start-process" or program in ("saps", "start") and is_power:
            named, rest = parameters(args)
            given = [part for name, value in named.items() if name.startswith("arg") for part in value.replace(",", " ").split()]
            file = [value for name, value in named.items() if "filepath".startswith(name)]
            self.run([*file, *rest[:1], *given, *rest[1:]], text, depth)
        elif program in WRAPPERS:
            at = next((i for i, arg in enumerate(args) if self.is_known(arg)), None)
            if at is None:
                return
            inner = args[at:]
            if program == "xargs":   # what it adds comes from another command: what `find` found, or something in this folder
                if "{}" not in self.listed:
                    self.names["{}"] = ["."]
                mark = (valued(args[:at], "-I") or ["{}"])[0]
                inner = [arg.replace(mark, FOUND) for arg in inner] if any(mark in arg for arg in inner) else [*inner, FOUND]
            self.run(inner, text, depth)
        else:
            code = " ".join(args)
            if program in INLINE and any(re.fullmatch(r"-[a-z]*[eErp]|--eval|eval", arg) for arg in args):
                is_written, is_taken, is_told = INLINE_WRITES.search(code), INLINE_TAKES.search(code), False
                for _, quoted in re.findall(r"(['\"])(.*?)\1", code) if is_written or is_taken else ():
                    quoted = quoted.lstrip("<>+ ")   # open(F, ">file") of Perl
                    if PATH_LIKE.fullmatch(quoted):
                        is_told = True
                        self.write(quoted)
                    if is_taken and quoted and any(self.near(os.path.lexists, path) for path in self.places(quoted)):
                        is_told = True
                        self.take(quoted)
                if not is_told and INLINE_FILES.search(code):
                    self.unsure.append(f"an inline program of {program}")
            self.files(program, args, is_power)

    def keep(self, assigned):
        """name=text and name+=text of bash."""
        before = self.names.get(assigned[1], [UNKNOWN]) if assigned[2] else [""]
        self.names[assigned[1]] = [old + new for old in before for new in self.held(assigned[3])]

    def method(self, name, owner, args):
        """A call of PowerShell to a method: of a class, ::delete, or of what a variable or another command gave, .delete."""
        is_disk = re.fullmatch(r"\[(?:System\.)?IO\.(?:File|Directory)\]", owner, re.I)
        if re.match(r"::(delete|move)", name):
            self.take(args[0])
        elif name in (".delete", ".moveto") or name == ".foreach" and args[0].lower() in ("delete", "moveto"):
            self.take(owner)
        elif is_disk and re.match("::(write|append|create|replace|open(?!read|text))", name):
            self.write(args[0])
        if is_disk and re.match("::(copy|move|replace)", name):
            self.write(args[1])

    def is_prepare(self, word):
        """Whether a word names the script of this plugin that changes the roles, in whatever copy of the plugin."""
        if not self.is_told(word) and re.search(r"(^|[/\\\x03\0])prepare\.py$", word, re.I):
            return True
        for path in map(self.path, self.expand(word)):
            text = path.replace(os.sep, "/")
            if text.lower().endswith(PREPARE) or WILD.search(text) and fnmatch.fnmatchcase(folded(f"{PLUGIN.as_posix()}{PREPARE}"), folded(text)):
                return True
            if "~" in text and text.lower().endswith(".py") and self.near(os.path.realpath, path).replace(os.sep, "/").lower().endswith(PREPARE):
                return True
        return False

    def files(self, program, args, is_power):
        """What a program that is no shell nor wrapper writes, copies, moves and removes."""
        def of(own, shared=None):
            return own.get(program) or (shared or {}).get(program)
        writes, takes, places = (of(POWER, SHARED), of(POWER_TAKES, SHARED_TAKES), of(POWER_PLACES, SHARED_PLACES)) if is_power else (
            of(UNIX, SHARED), of(UNIX_TAKES, SHARED_TAKES), of(UNIX_PLACES, SHARED_PLACES))
        for word in writes(args) if writes else ():
            self.write(word)
        taken = takes(args) if takes and args else []
        sources, target = places(args) if places else ([], None)
        if is_power and self.is_fed and program in {*POWER_TAKES, *POWER_PLACES} and is_piped(args):   # Get-ChildItem x | Remove-Item
            sources = ["\x02_\x03"]
            taken = sources if takes else []
        if is_power and program in ("%", "foreach-object") and args[:1] and args[0].lower() in ("delete", "moveto"):
            taken = ["\x02_\x03"]
        for word in taken:
            self.take(word)
        if target:
            self.place(sources, target, program in SHARED_PLACES or program == "rsync" and all(source.endswith("/") for source in sources))
        if is_power and program in LISTERS:
            named, _ = parameters(args)
            paths = cmdlet(*PATHS)(args) or ["."]
            only = [value for name, value in named.items() if name in ("filter", "include", "fi", "in")]
            if not only and program not in ("get-item", "gi"):   # what is in a folder, and not the folder
                paths = [f"{path}/*" if any(self.near(os.path.isdir, at) for at in self.places(path)) else path for path in paths]
            self.listed["_"] = [text for path in paths for text in self.held(path)], only[0].split(",") if only else []
        names = [] if is_power or program != "ls" or not all(re.fullmatch(r"-[1dtrSUX]+", arg) for arg in args if arg.startswith("-")) else loose(args)
        if names and ("-d" in args or not any(self.near(os.path.isdir, path) for name in names for path in self.places(name))):
            self.listed["{}"] = [text for name in names for text in self.held(name)], []   # ls *.log | xargs rm

    def git(self, folder, sub, args, words):
        """`words`: the arguments before their variables are filled in, since each may stand for several."""
        self.repositories.append((folder, f"git {sub}"))
        paths, is_whole = git_takes(sub, args)
        before, self.folder = self.folder, folder
        swept = self.sweeps(sub, [text for word in words for text in self.expand(word) or [word]])
        self.swept += [(folder, f"git {sub} {swept}")] if swept else []
        if is_whole:
            up = folder
            while not self.near(os.path.lexists, os.path.join(up, ".git")) and os.path.dirname(up) != up:
                up = os.path.dirname(up)
            self.put_back.append(up if os.path.dirname(up) != up else folder)
        for word in paths:   # of `checkout`, a branch is no file; what is gone already is not removed
            self.put_back += [path for path in self.places(word) if self.near(os.path.lexists, path)]
        if sub == "mv" and paths:
            self.place(paths, loose(args)[-1])
        self.folder = before

    def sweeps(self, sub, args):
        """The argument with which `git add` or `git commit` takes whatever has changed, or a whole folder, or None."""
        if sub in ("add", "stage") and not is_dry(args):
            named = loose(args)
            every = [] if named else [arg for arg in args if re.fullmatch(r"-[a-zA-Z]*[Au][a-zA-Z]*|--all|--update", arg)]
        elif sub == "commit":   # its message may be the name of a folder: only what follows -- is a path for sure
            named = args[args.index("--") + 1:] if "--" in args else [arg for arg in args if arg in (".", "./")]
            every = [arg for arg in args if re.fullmatch(r"-[^\W\dmFcCtuS]*a\w*|--all", arg)]
        else:
            return None
        return next(iter([*every, *filter(self.is_whole_folder, named)]), None)

    def is_whole_folder(self, word):
        """Whether what is given to git names a folder, and no submodule, which is added as one thing."""
        if re.search(r"(^|/)\*+$|/$|^:(/?$|[!^(])", word):
            return True
        return any(self.near(os.path.isdir, path) and not (
            self.near(os.path.lexists, os.path.join(path, ".git")) and not folded(self.folder + os.sep).startswith(folded(path + os.sep)))
            for path in self.places(word))

    def found(self, starts, names):
        """What `find` finds under some folders by these names, or the folders themselves if it is not known by which."""
        if not names or any(UNKNOWN in start for start in starts):
            return starts
        names = [text for name in names for text in self.expand(name) or ["*"]]
        found = [f"{start}/{name}" for start in starts for name in names]   # there may be none yet
        try:
            return found + [path for start in starts for at in self.places(start) if not far(at, self.home) for path in entries(at, self.until)
                            if any(fnmatch.fnmatch(os.path.basename(path).lower(), name.lower()) for name in names)]
        except TooMuch:
            return starts

    def ran(self, program, args, text):
        """Called with each program found, what it is given and what it is fed: closed.py looks there at what is read."""

    def is_known(self, word):
        name = re.sub(r"\.exe$", "", re.split(r"[/\\]", word)[-1].lower())
        known = (POWER, POWER_TAKES, POWER_PLACES) if self.is_power else (UNIX, UNIX_TAKES, UNIX_PLACES)
        return any(name in table for table in (*known, SHARED, SHARED_PLACES, OTHERS)) or bool(re.fullmatch(r"python[\d.]*|py", name))

    def python(self, args, text, depth):
        code = args[args.index("-c") + 1] if "-c" in args[:-1] else text if "-" in args or not loose(args) else ""
        texts = [text for _, text in re.findall(r"(['\"])(.*?)\1", code)]
        if re.search(r"\bprepare\b", code) or "-m" in args and "prepare" in args:
            texts += [f"{text}/prepare.py" for text in [*texts, "."]]
        self.is_preparing = self.is_preparing or any(map(self.is_prepare, texts))
        program = Python(VARIABLE.sub(r"$\1", code))
        before = self.folder
        self.folder = self.path(program.folder) if program.folder else before
        for path in program.paths:
            self.write(path)
        for path in program.taken:
            self.take(path)
        for source, target in program.placed:
            self.place([source], target)
        self.unsure += ["an inline Python program"] if program.is_unsure else []
        for script in program.scripts:
            if isinstance(script, str):
                self.script(script, depth=depth - 1)
            else:
                self.run(script, "", depth - 1)
        self.folder = before

    def find(self, args, text, depth):
        starts = list(itertools.takewhile(lambda arg: not re.match(r"[-(!]", arg), args)) or ["."]
        self.listed["{}"] = [text for start in starts for text in self.held(start)], sought(args)
        if "-delete" in args:
            self.take(FOUND)
        for i, arg in enumerate(args):
            if arg in ("-exec", "-execdir", "-ok", "-okdir"):
                inner = list(itertools.takewhile(lambda word: word not in (";", "+"), args[i + 1:]))
                self.run([word.replace("{}", FOUND) for word in inner], text, depth - 1)


def sought(args):
    """The names that `find` looks for, or [] if it may find others: each side of an -o has to give one."""
    sides, is_not = [[]], False
    for arg, value in zip(args, [*args[1:], ""]):
        if is_not and arg == "(":
            return []
        if arg in ("-o", "-or", ","):
            sides.append([])
        elif arg in ("-name", "-iname") and not is_not:
            sides[-1].append(value)
        is_not = arg in ("!", "-not")
    return [names[0] for names in sides] if all(sides) else []


WRAPPERS = {"npx", "busybox", "doas", "command", "builtin", "exec", "env", "nohup", "timeout", "nice", "stdbuf", "setsid", "sudo", "xargs", "uv", "time"}
OTHERS = WRAPPERS | {"git", "gh", "bash", "sh", "zsh", "cmd", "powershell", "pwsh", "eval", "node", "find"}


def changes(command, folder, is_power=False, seconds=None):
    """What a command would do, as a Walk: its `paths`, `taken`, `placed` and `unsure`, and its `repositories`, each one a folder
    and what would change it. `seconds`: how long it may look into folders."""
    walk = Walk(os.path.normpath(folder), is_power, seconds)
    walk.script(command)
    return walk
