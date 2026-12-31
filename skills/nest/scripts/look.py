"""Looks over a whole project, so that its roles are proposed from all of it: python look.py <project>

It reads the names of the files and the history of the repository, never what a file holds, and writes nothing. Every
folder is counted in some line, and the report stays short however large the project is.
"""
import os
import re
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path

LINES = 45   # of the tree
MOST = 200_000   # files looked at where there is no git to list them
HEAVY = {".git", "node_modules", "__pycache__", ".venv", "venv", ".tox", ".cache"}
SPEAKS = re.compile(r"(readme|contributing|architecture|claude|agents|changelog|news|notes|todo|roadmap|abstract|index)\b.*\.?(md|rst|txt|org|adoc)?", re.I)
CHECKS = re.compile(
    r"(package|composer)\.json|pyproject\.toml|setup\.(py|cfg)|(tox|pytest)\.ini|noxfile\.py|requirements.*\.txt|environment\.ya?ml|(gnu)?makefile|justfile"
    r"|cmakelists\.txt|cargo\.toml|go\.mod|pom\.xml|build\.gradle(\.kts)?|gemfile|.*\.(sln|csproj)|\.pre-commit-config\.yaml|\.gitlab-ci\.yml|snakefile|dvc\.yaml"
    r"|description|_quarto\.yml|mkdocs\.yml|\.?latexmkrc|(check|test|validate|lint|verify)[\w-]*\.\w+", re.I)
SECRET = re.compile(   # hooks/closed.py keeps these closed
    r"(?!.*\.(pub|example|sample|template)$)(\.env(\..*)?|.*\.(pem|key|p12|pfx|jks|kdbx)|id_(rsa|dsa|ecdsa|ed25519).*|\.?(npmrc|netrc|pypirc|htpasswd|git-credentials)"
    r"|.*(credential|secret|passw|api_?key|token)[^.]*(\.(json|ya?ml|toml|ini|cfg|conf|txt|csv|env))?)", re.I)
KEY = re.compile(r"\b(sk-|gh[a-z]_|github_pat_|xox[a-z]-|AKIA)[\w-]{12,}|(?=[\w+=]*\d)(?=[\w+=]*[a-z])(?=[\w+=]*[A-Z])[\w+=]{32,}")


def git(root, *command):
    """What a git command prints, or None if it fails or there is no git."""
    try:
        done = subprocess.run(["git", "-C", str(root), "-c", "core.quotepath=off", *command], capture_output=True)
    except OSError:
        return None
    return done.stdout.decode("utf-8", "replace") if done.returncode == 0 else None


def listed(root):
    """Every file of the project from its root, with /, and what was left out."""
    names = git(root, "ls-files", "-z", "-co", "--exclude-standard")
    if names is not None:
        gone = set((git(root, "ls-files", "-z", "-d") or "").split("\0"))
        left = []
        for name in sorted((git(root, "ls-files", "-z", "-oi", "--exclude-standard", "--directory") or "").split("\0")):
            if name and not (left and left[-1].endswith("/") and name.startswith(left[-1])):
                left.append(name)
        return sorted({name for name in names.split("\0") if name} - gone), left
    files, left = [], []
    for folder, folders, inside in os.walk(root):
        at = Path(folder).relative_to(root).as_posix()
        at = "" if at == "." else f"{at}/"
        left += [f"{at}{name}/" for name in folders if name in HEAVY]
        folders[:] = sorted(name for name in folders if name not in HEAVY)
        files += [at + name for name in inside]
        if len(files) > MOST:
            left.append(f"what comes after the first {MOST} files")
            break
    return sorted(files), left


def tree(files):
    """A line for each folder, the largest opened first; what is not opened is summed in one line, so nothing is missing."""
    kinds, folders = defaultdict(Counter), defaultdict(set)
    for file in files:
        *parents, name = file.split("/")
        kind = os.path.splitext(name)[1].lower() or name
        for depth in range(len(parents) + 1):
            kinds["/".join(parents[:depth])][kind] += 1
            if depth:
                folders["/".join(parents[:depth - 1])].add("/".join(parents[:depth]))
    opened, shown = {""}, 1 + len(folders[""])
    if shown > LINES:
        opened, shown = set(), 1
    while opened:
        closed = [folder for up in opened for folder in folders[up] if folder not in opened and folders[folder]]
        closed = [folder for folder in closed if shown + len(folders[folder]) <= LINES]
        if not closed:
            break
        folder = max(closed, key=lambda name: (sum(kinds[name].values()), name))
        opened.add(folder)
        shown += len(folders[folder])
    lines = []
    for folder in sorted({"", *(inside for up in opened for inside in folders[up])}):
        count = kinds[folder]
        if folder in opened:
            count = count - sum((kinds[inside] for inside in folders[folder]), Counter())
        within = 0 if folder in opened else sum(name.startswith(f"{folder}/" if folder else "") and name != folder for name in kinds)
        common = ", ".join(f"{number} {kind}" for kind, number in count.most_common(5)) + (", …" if len(count) > 5 else "")
        lines.append(f"- {folder or '.'}/: {common or 'only folders'}" + (f" (in it, {within} more folders)" if within else ""))
    return lines


def few(names, most):
    """Some names, those nearest the root first, and how many more there are."""
    names = sorted(names, key=lambda name: (name.count("/"), name))
    return ", ".join(names[:most]) + (f", and {len(names) - most} more" if len(names) > most else "") or "none"


def history(root):
    log = git(root, "log", "-n", "200", "--no-merges", "--date=short", "--format=%x00%ad %s", "--name-only", "--relative")
    if not log:
        return ["No history of git."]
    commits = [entry.strip().split("\n") for entry in log.split("\0")[1:]]
    places = Counter(place for _, *files in commits for place in {"/".join(file.split("/")[:2]) for file in files if file})
    return [f"The last {len(commits)} commits touched most: " + ", ".join(f"{place} ({number})" for place, number in places.most_common(8)),
            *(f"- {title[:100]}" for title, *_ in commits[:12])]


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    root = Path(sys.argv[1])
    if not root.is_dir():
        sys.exit(f"There is no folder {root}.")
    files, left = listed(root)
    name = {file: file.rsplit("/", 1)[-1] for file in files}
    secret = [file for file in files if SECRET.fullmatch(name[file])]
    open_ones = [file for file in files if file not in set(secret)]
    checks = [file for file in open_ones if CHECKS.fullmatch(name[file]) or file.startswith(".github/workflows/")]
    report = [
        f"{len(files)} files. Folder by folder, with the files of each kind:", *tree(files), "",
        f"At the root: {few([file for file in files if '/' not in file], 20)}",
        f"May say what the project is: {few([file for file in open_ones if SPEAKS.fullmatch(name[file])], 12)}",
        f"May say how it is built and checked: {few(checks, 20)}",
        f"May hold secrets, do not open: {few(secret, 12)}",
        f"Left out, not looked at: {few(left, 12)}", "", *history(root)]
    if len(open_ones) <= 3:
        report += ["", "So few files hardly say what the project needs: ask, as the skill says, before you propose anything."]
    print(KEY.sub("[hidden]", "\n".join(report)))


if __name__ == "__main__":
    main()
