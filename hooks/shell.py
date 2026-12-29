"""Reads a shell command before it runs: which files it would write, and which repositories it would change.

`changes()` cuts the command into simple commands, as a shell does, follows the folder and the variables from one to the
next, looks inside what wraps another command (`bash -c`, `timeout`, `xargs`, `$(...)`, inline Python) and asks of each
program what it writes. What it cannot know, such as what a script file does, it leaves out.
"""
import ast
import itertools
import os
import re

UNKNOWN = "\0"                                        # stands for text that only exists while the command runs
VARIABLE = re.compile("\x02(.+?)\x03")                # a variable inside a word
NOWHERE = re.compile(r"/dev/(null|std\w+|tty|fd/\d+)|nul|\$null|-|&\d", re.I)
ASSIGNED = re.compile(r"([A-Za-z_]\w*)\+?=(.*)", re.S)
DOTNET = re.compile(r"""\[(?:System\.)?IO\.(?:File|Directory)\]::(\w+)\(\s*(["'])(.*?)\2(?:\s*,\s*(["'])(.*?)\4)?""", re.I)
PATH_LIKE = re.compile(r"[\w .()@~:-]*[/\\][\w .()@~:/\\-]*")
INLINE = {"node", "deno", "ruby", "php", "perl"}      # with -e: code that is only searched for the paths it quotes
INLINE_WRITES = re.compile(r"write|append|unlink|rename|copy|mkdir|\brm|remove|open\W.*[>'\"][wa>]", re.I | re.S)
LEADING = {"if", "then", "else", "elif", "do", "while", "until", "!", "time"}    # another command follows them


class Command:
    def __init__(self):
        self.words, self.files, self.text = [], [], ""   # its words; the files it is sent to; what it is fed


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


class Reader:
    """Cuts a script into commands. `inner` holds the scripts found inside $( ) and ` `."""

    def __init__(self, source, is_power):
        self.source, self.is_power, self.at = source, is_power, 0
        self.commands, self.inner = [], []
        self.command, self.word, self.role, self.waiting = Command(), None, "word", []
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
        word, role = self.word, self.role
        if word is None:
            return
        self.word, self.role = None, "word"
        if role == "word":
            self.command.words.append(word)
        elif role == "file":
            self.command.files.append(word)
        elif role == "text":
            self.command.text = word
        elif role == "mark":
            self.waiting.append((word, self.command))

    def end_command(self, mark=None):
        self.end_word()
        if self.command.words or self.command.files:
            self.commands.append(self.command)
        self.command, self.role = Command(), "word"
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
        elif c == ">" or c == "&" and ahead == ">":
            self.redirect()
        elif c == "<":
            self.end_word()
            sign = re.match(r"<<<|<<-?|<&\d|<", source[i:]).group()
            self.role = {"<<<": "text", "<<": "mark", "<<-": "mark", "<": "input"}.get(sign, "word")
            self.at += len(sign)
        elif c in ";|&":
            self.end_command()
            self.at += 1
        elif c in "()":
            self.end_command(c)
            self.at += 1
        elif c == "{" and self.word is None and (self.is_power or ahead.isspace()):
            self.end_command()
            self.at += 1
        elif c == "}" and (self.word is None or self.is_power and "{" not in self.word):
            self.end_command()
            self.at += 1
        else:
            self.add(c)
            self.at += 1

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
                self.substitute()
            else:
                self.add(c)
                self.at += 1
        self.at += 1

    def substitute(self):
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
            self.add(UNKNOWN)
            self.at = end + 1
        elif source.startswith("${", i) and not (name and name[2]):   # ${name%.md}
            self.add(UNKNOWN)
            self.at = self.upto("}", i) + 1
        elif name:
            self.add(f"\x02{name[1]}\x03")
            self.at = name.end()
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


def last(args, options=""):
    """What a copy writes: the folder of -t, or its last argument."""
    return valued(args, "-t", "--target-directory") or loose(args, options)[1:][-1:]


def in_place(args):
    """The files of sed -i or perl -i: all but the script."""
    if not any(re.match(r"-[a-zA-Z0]{0,3}i|--in-place", arg) for arg in args):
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
    **dict.fromkeys(("rm", "rmdir", "unlink", "shred", "tee"), loose),
    "touch": lambda args: loose(args, "-d -t -r"),
    "mkdir": lambda args: loose(args, "-m"),
    "truncate": lambda args: loose(args, "-s -r"),
    "mv": lambda args: loose(args, "-t -S") + valued(args, "-t", "--target-directory"),
    **dict.fromkeys(("cp", "ln"), last),
    **dict.fromkeys(("rsync", "scp"), lambda args: loose(args)[1:][-1:]),
    "install": lambda args: loose(args, "-m -o -g") if "-d" in args else last(args, "-m -o -g"),
    "dd": lambda args: [arg[3:] for arg in args if arg.startswith("of=")],
    "sed": in_place, "perl": in_place,
    "patch": lambda args: [] if "--dry-run" in args else valued(args, "-d") or loose(args, "-i -p")[:1] or ["."],
    "zip": lambda args: loose(args)[:1],
    **dict.fromkeys(("gzip", "gunzip", "bzip2", "xz"), lambda args: [] if {"-c", "-l", "-t"} & set(args) else loose(args)),
}
SWITCHES = re.compile(r"-(f|fo.*|rec.*|app.*|nocl.*|non.*|pas.*|wh.*|conf.*|verb.*|noty.*|dir.*|wait|r|p)$", re.I)


def parameters(args):
    """PowerShell's arguments: {name: value} and the rest."""
    named, rest, i = {}, [], 0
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


def both(*writers):
    return lambda args: [path for writer in writers for path in writer(args)]


PATHS = ("path", "literalpath", "filepath")
CMDLETS = {
    ("set-content", "sc", "add-content", "ac", "out-file", "tee-object", "tee", "export-csv", "epcsv", "export-clixml",
     "start-transcript", "new-item", "ni", "mkdir", "md"): cmdlet(*PATHS),
    ("clear-content", "clc", "remove-item", "ri", "rm", "del", "erase", "rd", "rmdir"): cmdlet(*PATHS, places=99),
    ("copy-item", "cp", "copy", "cpi", "expand-archive", "compress-archive"):
        cmdlet("destinationpath", start=1),
    ("move-item", "mv", "move", "mi"): both(cmdlet(*PATHS), cmdlet("destinationpath", start=1)),
    ("rename-item", "ren", "rni"): cmdlet(*PATHS),
    ("invoke-webrequest", "iwr", "curl", "wget", "invoke-restmethod", "irm"): cmdlet("outfile", places=0),
}
POWER = {name: writer for names, writer in CMDLETS.items() for name in names}
SHARED = {   # the same in every shell
    "tar": packed, "curl": curl,
    "unzip": lambda args: [] if {"-l", "-p", "-t"} & set(args) else valued(args, "-d") or ["."],
    "wget": lambda args: downloaded("O", "--output-document")(args) or valued(args, "-P", "--directory-prefix") or ["."],
    **dict.fromkeys(("sort", "pandoc"), lambda args: valued(args, "-o", "--output")),
    "robocopy": cmdlet(start=1), "xcopy": cmdlet(start=1),
}


# ---------- git and gh ----------

READS = set("""status diff log show ls-files ls-tree ls-remote cat-file rev-parse rev-list blame annotate grep describe shortlog
    merge-base for-each-ref show-ref name-rev check-ignore check-attr diff-tree diff-index diff-files count-objects var help
    version whatchanged range-diff cherry fsck archive clone init --version --help""".split())
SHOWS = {   # commands that only read with these first arguments; None: also with no argument
    "stash": ("list", "show"), "submodule": (None, "status", "summary"), "tag": (None, "-l", "--list", "-n", "-v"),
    "remote": (None, "-v", "show", "get-url"), "worktree": ("list",), "notes": (None, "list", "show"),
    "reflog": (None, "show", "list", "exists"), "lfs": (None, "ls-files", "status", "env"),
    "apply": ("--check", "--stat", "--numstat", "--summary"), "bisect": ("log", "view"), "bundle": ("verify", "list-heads"),
}
GH_READS = {"view", "list", "status", "checks", "diff", "watch", "download", "clone"}


def git_change(args):
    """(folder of -C or None, the git subcommand if it changes something)."""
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
    elif sub in SHOWS:
        reads = first in SHOWS[sub] or sub == "tag" and first.startswith("-n")
    else:
        reads = sub in READS
    return folder, None if reads else sub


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

ON_PATH = {"write_text", "write_bytes", "unlink", "rmdir", "mkdir", "touch", "symlink_to", "hardlink_to"}
FIRST = {"os.remove", "os.unlink", "os.rmdir", "os.removedirs", "os.mkdir", "os.makedirs", "os.truncate", "shutil.rmtree"}
SECOND = {"shutil.copy", "shutil.copy2", "shutil.copyfile", "shutil.copytree", "os.symlink", "os.link"}
MOVES = {"os.rename", "os.renames", "os.replace", "shutil.move"}
SAVES = {"to_csv", "to_parquet", "to_excel", "to_feather", "to_pickle", "savefig", "save", "savez", "savetxt", "extractall"}
RUNS = {"run", "call", "check_call", "check_output", "Popen", "system", "popen", "getoutput"}


class Python:
    """What an inline program writes and runs. A path that it cannot work out makes every path the program names count."""

    def __init__(self, code):
        self.paths, self.scripts, self.folder, is_sure = [], [], None, True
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
            elif isinstance(node, ast.For) and isinstance(node.target, ast.Name):
                self.names.setdefault(node.target.id, []).append(node.iter)
            elif isinstance(node, (ast.arg, ast.AugAssign)):
                name = node.arg if isinstance(node, ast.arg) else getattr(node.target, "id", "")
                self.names.setdefault(name, []).append(None)
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                for target in self.written(node):
                    values = self.values(target)
                    self.paths += values
                    is_sure = is_sure and bool(values)
                self.runs(node)
        if not is_sure:
            self.paths += [node.value for node in ast.walk(tree) if isinstance(node, ast.Constant)
                           and isinstance(node.value, str) and PATH_LIKE.fullmatch(node.value)]

    def values(self, node, depth=4):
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
        if isinstance(node, ast.Call) and self.name(node.func).split(".")[-1] in ("Path", "PurePath", "join", "str"):
            return self.joined(node.args, "/", depth) if node.args else []
        return []

    def joined(self, nodes, link, depth):
        nodes = [ast.Constant(node) if isinstance(node, str) else node for node in nodes]
        return [link.join(parts) for parts in itertools.product(*(self.values(node, depth - 1) for node in nodes))]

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
        if name in SECOND:
            return args[1:2] or [keywords.get("dst")]
        if name in MOVES:
            return args[:2]
        if attribute in ON_PATH and "." in name:
            return [call.func.value]
        if attribute in ("rename", "replace") and len(args) == 1 and not keywords:
            return [call.func.value, args[0]]
        if attribute in SAVES and "." in name:
            return args[:1] or [None]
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
    def __init__(self, folder, is_power):
        self.folder, self.is_power, self.folders = folder, is_power, []
        self.names, self.paths, self.repositories = {}, [], []

    def script(self, source, is_power=None, depth=6):
        if not depth:
            return
        outer = self.is_power
        self.is_power = is_power = outer if is_power is None else is_power
        for match in DOTNET.finditer(source) if is_power else ():
            method, path, other = match[1].lower(), match[3], match[5]
            if re.match("write|append|create|delete|move|open(?!read|text)", method):
                self.write(path)
            if re.match("copy|move|replace", method) and other:
                self.write(other)
        reader = Reader(source, is_power)
        for inner in reader.inner:
            before = self.folder
            self.script(inner, depth=depth - 1)
            self.folder = before
        for command in reader.commands:
            if command == "(":
                self.folders.append(self.folder)
            elif command == ")":
                self.folder = self.folders.pop() if self.folders else self.folder
            else:
                for file in command.files:
                    self.write(file)
                self.run(command.words, command.text, depth)
        self.is_power = outer

    def expand(self, word):
        """What a word can be once its variables are filled in, or [] if that is not known."""
        if UNKNOWN in word:
            return []
        parts = VARIABLE.split(word)
        options = [[part] if i % 2 == 0 else self.variable(part) for i, part in enumerate(parts)]
        return ["".join(choice) for choice in itertools.islice(itertools.product(*options), 50)]

    def variable(self, name):
        if name in self.names:
            return [value for word in self.names[name] for value in ([] if f"\x02{name}\x03" in word else self.expand(word))]
        if name.lower() == "pwd":
            return [self.folder]
        name = name[4:] if name.lower().startswith("env:") else "" if self.is_power or name == "_" else name
        return [os.environ[name]] if name in os.environ else []

    def path(self, text):
        text = os.path.expanduser(text)
        if os.name == "nt":
            text = re.sub(r"^/([a-zA-Z])(?=/|$)", r"\1:", text)   # /c/... of Git Bash
            text += "/" if text.endswith(":") else ""
        return os.path.normpath(os.path.join(self.folder, text))

    def write(self, word):
        for text in self.expand(word):
            if text and not NOWHERE.fullmatch(text) and not re.match(r"[^/\\]{2,}:", text):   # host:path is elsewhere
                self.paths.append(self.path(text))

    def run(self, words, text, depth):
        is_power, words = self.is_power, list(words)
        while words:
            assigned = ASSIGNED.fullmatch(words[0]) or is_power and re.fullmatch("\x02(\\w+)\x03=(.*)", words[0], re.S)
            if assigned:
                self.names[assigned[1]] = [assigned[2]]
                words = words[1:]
            elif is_power and words[1:2] == ["="] and VARIABLE.fullmatch(words[0]):
                self.names[words[0][1:-1]] = words[2:3]
                words = words[2:]
            elif words[0] in LEADING:
                words = words[1:]
            else:
                break
        if not words:
            return
        if words[0] == "for" and words[2:3] == ["in"]:
            self.names[words[1]] = words[3:]
            return
        if words[1:2] == ["in"] and VARIABLE.fullmatch(words[0]):   # foreach ($name in ...)
            self.names[words[0][1:-1]] = [part for word in words[2:] for part in word.split(",") if part]
            return
        program = re.sub(r"\.exe$", "", re.split(r"[/\\]", (self.expand(words[0]) or [""])[0])[-1].lower())
        args = words[1:]
        plain = [(self.expand(arg) or [arg])[0] for arg in args]
        self.ran(program, args, text)
        if program in ("cd", "pushd", "chdir", "set-location", "sl"):
            targets = loose(plain)
            if targets and UNKNOWN not in targets[0] and targets[0] != "-":
                self.folder = self.path(targets[0])
        elif program in ("export", "declare", "local", "readonly"):
            self.names.update((found[1], [found[2]]) for found in map(ASSIGNED.fullmatch, args) if found)
        elif program == "git":
            folder, change = git_change(plain)
            if change:
                self.repositories.append((self.path(folder) if folder else self.folder, f"git {change}"))
        elif program == "gh":
            change = gh_change(plain)
            if change:
                self.repositories.append((self.folder, f"gh {change}"))
        elif re.fullmatch(r"python[\d.]*w?|py|pypy3?", program):
            self.python(args, text, depth)
        elif program in ("bash", "sh", "zsh", "dash", "ksh", "powershell", "pwsh", "cmd"):
            at = next((i for i, arg in enumerate(args) if re.fullmatch(r"-[a-z]*c|-command|/[ck]", arg, re.I)), None)
            is_inner_power = program in ("powershell", "pwsh", "cmd")
            script = text if at is None else " ".join(args[at + 1:] if is_inner_power else args[at + 1:at + 2])
            self.script(VARIABLE.sub(r"$\1", script), is_inner_power, depth - 1)
        elif program in ("eval", "invoke-expression", "iex"):
            self.script(VARIABLE.sub(r"$\1", " ".join(loose(args))), depth=depth - 1)
        elif program == "find":
            self.find(args, text, depth)
        elif program == "start-process" or program in ("saps", "start") and is_power:
            named, rest = parameters(args)
            given = [part for name, value in named.items() if name.startswith("arg") for part in value.split(",")]
            file = [value for name, value in named.items() if "filepath".startswith(name)]
            self.run([*file, *rest[:1], *given, *rest[1:]], text, depth)
        elif program in WRAPPERS:
            at = next((i for i, arg in enumerate(args) if self.is_known(arg)), None)
            if at is None:
                return
            inner = args[at:]
            if program == "xargs":   # what it adds comes from another command: something in this folder
                inner = [arg.replace("{}", ".") for arg in inner] if "{}" in inner else [*inner, "."]
            self.run(inner, text, depth)
        else:
            if program in INLINE and any(re.fullmatch(r"-[a-z]*[eErp]|--eval|eval", arg) for arg in args) and INLINE_WRITES.search(" ".join(args)):
                for _, quoted in re.findall(r"(['\"])(.*?)\1", " ".join(args)):
                    if PATH_LIKE.fullmatch(quoted.lstrip("<>+ ")):   # open(F, ">file") of Perl
                        self.write(quoted.lstrip("<>+ "))
            writer = POWER.get(program) if is_power else UNIX.get(program)
            for word in (writer or SHARED.get(program) or (lambda _: []))(args):
                self.write(word)

    def ran(self, program, args, text):
        """Called with each program found, what it is given and what it is fed: closed.py looks there at what is read."""

    def is_known(self, word):
        name = re.sub(r"\.exe$", "", re.split(r"[/\\]", word)[-1].lower())
        return name in (POWER if self.is_power else UNIX) or name in SHARED or name in OTHERS or bool(re.fullmatch(r"python[\d.]*|py", name))

    def python(self, args, text, depth):
        code = args[args.index("-c") + 1] if "-c" in args[:-1] else text if "-" in args or not loose(args) else ""
        program = Python(VARIABLE.sub(r"$\1", code))
        before = self.folder
        self.folder = self.path(program.folder) if program.folder else before
        for path in program.paths:
            self.write(path)
        for script in program.scripts:
            if isinstance(script, str):
                self.script(script, depth=depth - 1)
            else:
                self.run(script, "", depth - 1)
        self.folder = before

    def find(self, args, text, depth):
        starts = list(itertools.takewhile(lambda arg: not re.match(r"[-(!]", arg), args)) or ["."]
        if "-delete" in args:
            for start in starts:
                self.write(start)
        for i, arg in enumerate(args):
            if arg in ("-exec", "-execdir", "-ok", "-okdir"):
                inner = list(itertools.takewhile(lambda word: word not in (";", "+"), args[i + 1:]))
                for start in starts:
                    self.run([word.replace("{}", start) for word in inner], text, depth - 1)


WRAPPERS = {"command", "builtin", "exec", "env", "nohup", "timeout", "nice", "stdbuf", "setsid", "sudo", "xargs", "uv", "time"}
OTHERS = WRAPPERS | {"git", "gh", "bash", "sh", "zsh", "cmd", "powershell", "pwsh", "eval", "node", "find"}


def changes(command, folder, is_power=False):
    """(paths that the command would write, [(folder of a repository, what would change it)])."""
    walk = Walk(os.path.normpath(folder), is_power)
    walk.script(command)
    return walk.paths, walk.repositories
