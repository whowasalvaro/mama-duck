"""While a project is prepared, keeps closed the files that may hold keys, those that look.py names so: proposing roles needs only
their names. The skill `prepare` declares this hook, and it holds from there until the conversation is cleared.

It avoids slips and is no protection: it does not see a search over a whole folder, `git show`, nor what a program opens.
"""
import glob
import json
import os
import re
import sys

import shell
from common import PLUGIN, far
from write import denied

sys.path.insert(0, str(PLUGIN / "skills" / "prepare" / "scripts"))
from look import SECRET  # noqa: E402

SHOW = set("cat tac nl head tail less more bat sed awk grep egrep rg jq yq cut sort uniq diff strings xxd od base64 "
           "type gc get-content sls select-string import-csv".split())
CODE = re.compile(r"python[\d.]*w?|py|node|deno|ruby|perl|php")
OPENS = re.compile(r"open|read|load|get_contents", re.I)


def is_secret(path):   # one of another computer is not asked for: its name is enough
    return bool(SECRET.fullmatch(os.path.basename(path))) and (far(path) or os.path.isfile(path))


class Shown(shell.Walk):
    """Finds the files with keys that a command would show."""

    def __init__(self, folder, is_power):
        super().__init__(folder, is_power)
        self.root, self.secrets = self.folder, []

    def look(self, word, is_code=False):
        for path in map(self.path, self.expand(word)):
            if is_code and self.near(os.path.isdir, path) and path != self.root:   # the code may open whatever is there
                path = os.path.join(glob.escape(path), "*")
            self.secrets += filter(is_secret, [path, *(self.near(glob.glob, path) or [])])

    def is_known(self, word):   # so that `timeout 5 cat x` is read as cat
        return word in SHOW or super().is_known(word)

    def ran(self, program, args, text):
        code = "\n".join([*args, text])
        if program in SHOW:
            for word in args:
                self.look(word)
        elif CODE.fullmatch(program) and OPENS.search(code):
            for _, quoted in re.findall(r"(['\"])([^'\"\n]+)\1", code):
                self.look(quoted, is_code=True)


def secrets_shown(tool, call, folder):
    if "command" not in call:
        return list(filter(is_secret, [os.path.join(folder, call.get("file_path") or call.get("path") or "")]))
    walk = Shown(os.path.normpath(os.path.join(folder, call.get("cwd") or "")), tool == "PowerShell" or os.name == "nt" and tool.startswith("mcp__terminal__"))
    walk.script(call["command"])
    return walk.secrets


def main():
    answer = None
    try:
        event = json.loads(sys.stdin.buffer.read().decode("utf-8"))
        root = os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()
        found = secrets_shown(event["tool_name"], event["tool_input"], event.get("cwd") or root)
        if found:
            files = ", ".join(dict.fromkeys(path.replace(os.path.normpath(root) + os.sep, "").replace(os.sep, "/") for path in found))
            answer = denied(f"Not opened, by its name it may hold keys or passwords: {files}. While a project is prepared the name is enough: go on "
                            "without it, and repeat what else this call did. If the user wants to see it, they can open it in their editor; if they "
                            "want you to see it, they can write @ and its path in a message.")
    except Exception as error:   # it stops nothing by accident, and says so
        answer = {"systemMessage": f"The check for files with keys did not run ({type(error).__name__}: {error})."}
    if answer:
        sys.stdout.buffer.write(json.dumps(answer).encode("ascii"))


if __name__ == "__main__":
    main()
