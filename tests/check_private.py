"""Looks for what must not be published: python tests/check_private.py <list of private words> [folder of the repository]

It reads every file in the folder, also those that git ignores, and all that a push would publish: each version of each
file, the names of files, branches and tags, and the author, the committer and the message of each commit. It knows the
shape of an e-mail address, of somebody's home folder, of a session id (a transcript is full of them) and of a key. The
names, the codes and the rest come from the list, which stays outside the repository: a regular expression per line, where
case and accents do not count; `allow <expression>` for what may be public; # for a comment.

Exit code: 0 if it found nothing, 1 if it found something, 2 if it could not look.
"""
import re
import subprocess
import sys
import unicodedata
from pathlib import Path

SHAPES = {
    "e-mail": r"[\w.+-]+@[\w-]+(\.[\w-]+)+",
    "home folder": r"([a-z]:|/[a-z]|[\s\"'`(=]|^)[\\/]+(users|home)[\\/]+[\w.-]+|\b[a-z]--users-[\w-]+",
    "session id": r"(?<![0-9a-f])[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}",
    "key": r"\b(sk-[\w-]{16,}|gh[a-z]_\w{16,}|github_pat_\w{16,}|xox[a-z]-[\w-]{10,}|AKIA\w{16})|BEGIN [A-Z ]*PRIVATE KEY",
}


def plain(text):
    """The text without accents, also where JSON wrote them as \\u00e1."""
    text = re.sub(r"\\u([0-9a-fA-F]{4})", lambda found: chr(int(found[1], 16)), text)
    return "".join(char for char in unicodedata.normalize("NFKD", text) if not unicodedata.combining(char))


def read_list(path):
    lines = [plain(line.strip()) for line in path.read_text("utf-8-sig").splitlines()]
    lines = [line for line in lines if line and not line.startswith("#")]
    allowed = [line[len("allow "):] for line in lines if line.startswith("allow ")]
    return [line for line in lines if not line.startswith("allow ")], allowed


def git(folder, *command, given=None):
    return subprocess.run(["git", "-C", str(folder), *command], input=given, capture_output=True, check=True).stdout


def texts(folder):
    """Each place to look in, with its bytes."""
    files = {file.relative_to(folder).as_posix(): file for file in folder.rglob("*") if file.relative_to(folder).parts[0] != ".git"}
    yield "the names of files", "\n".join(files).encode()
    yield from ((name, file.read_bytes()) for name, file in files.items() if file.is_file())
    yield "the names of branches and tags", git(folder, "for-each-ref", "--format=%(refname:short)")
    listed = [line.partition(" ") for line in git(folder, "rev-list", "--all", "--objects").decode("utf-8", "replace").splitlines()]
    data, at = git(folder, "cat-file", "--batch", given="".join(f"{key}\n" for key, _, _ in listed).encode()), 0
    for key, _, path in listed:
        head = data.index(b"\n", at)
        _, kind, size = data[at:head].decode().split()
        body, at = data[head + 1:head + 1 + int(size)], head + 2 + int(size)
        if kind == "tree":   # the names in a folder; what follows each one is a number, not text
            body = re.sub(rb"\0.{20}", b"\n", body, flags=re.S)
        yield f"history, {kind} {key[:8]} {path}".rstrip(), body


def main():
    if len(sys.argv) not in (2, 3):
        sys.exit(__doc__)
    words, folder = Path(sys.argv[1]).resolve(), Path(sys.argv[2] if len(sys.argv) == 3 else Path(__file__).parents[1]).resolve()
    try:
        private, allowed = read_list(words)
        if not private:
            raise ValueError(f"{words} names nothing private")
        if folder in words.parents:
            raise ValueError(f"{words} is inside the folder that would be published")
        shapes = [(kind, re.compile(shape, re.I | re.M)) for kind, shape in [*SHAPES.items(), *(("private word", word) for word in private)]]
        public = [re.compile(text, re.I) for text in allowed]
        places = list(texts(folder))
    except (OSError, ValueError, re.error, subprocess.CalledProcessError) as error:
        print(f"Could not look: {error} {(getattr(error, 'stderr', None) or b'').decode('utf-8', 'replace')}", file=sys.stderr)
        return 2
    found = 0
    for place, data in places:
        text = plain(data.decode("utf-16" if data[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8", "replace"))
        for text_allowed in public:
            text = text_allowed.sub("", text)
        for kind, shape in shapes:
            for hit in shape.finditer(text):
                found += 1
                print(f"{kind}: {place}: {' '.join(text[max(0, hit.start() - 30):hit.end() + 30].split())}")
    print(f"{found} found in {len(places)} places: the files, and {git(folder, 'rev-list', '--all', '--count').decode().strip()} commits.")
    return int(found > 0)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
