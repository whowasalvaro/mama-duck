"""Tests of the search for private text: python tests/test_private.py

Each one puts a fault, invented and written here in pieces, in a small repository of its own.
"""
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

SCRIPT = Path(__file__).with_name("check_private.py")
MAIL, HOME, SESSION = "someone" + "@" + "mail.example", "Users", "-".join(["0123abcd", "0123", "4567", "89ab", "0123456789ab"])
LIST = "# invented\n\nrosalind\n(?-i:\\bQ\\d{2}\\b)\nallow the rosalind crater\nallow maker" + "@" + "public\\.example\n"
CLEAN = "The Rosalind crater. Write to maker" + "@" + "public.example, or see github.com/users/list and q77.\n"
FAULTS = {
    "a name, with other case and an accent": ("private word", {"a.md": "By ROSALÍND."}),
    "a name, as JSON writes it": ("private word", {"a.json": '"Rosal\\u00ednd"'}),
    "a name, in UTF-16": ("private word", {"a.txt": "Rosalind".encode("utf-16")}),
    "a name, in the name of a file": ("private word", {"notes-rosalind.md": "Nothing."}),
    "a code": ("private word", {"a.md": "As Q77 says."}),
    "an e-mail address": ("e-mail", {"a.md": f"Write to {MAIL}."}),
    "a folder of Windows": ("home folder", {"a.md": f"C:\\{HOME}\\Ann\\x"}),
    "a folder of Windows, in JSON": ("home folder", {"a.md": f'"c:\\\\{HOME}\\\\Ann"'}),
    "a folder of Git Bash": ("home folder", {"a.md": f"cd /c/{HOME}/ann"}),
    "a folder of macOS": ("home folder", {"a.md": f"/{HOME}/ann/x"}),
    "a folder of Linux": ("home folder", {"a.md": "in `/ho" + "me/ann`"}),
    "a folder, as Claude Code names its transcripts": ("home folder", {"a.md": f"C--{HOME}-Ann-repo"}),
    "a key": ("key", {"a.md": "sk" + "-ant-0123456789abcdef"}),
    "a transcript that git ignores": ("session id", {".gitignore": "results/", "evals/results/run.jsonl": f'{{"sessionId":"{SESSION}"}}'}),
}


def run_git(folder, *command, **who):
    names = {f"GIT_{part}_{what}": "maker" + ("@" + "public.example" if what == "EMAIL" else "")
             for part in ("AUTHOR", "COMMITTER") for what in ("NAME", "EMAIL")}
    subprocess.run(["git", "-C", str(folder), "-c", "core.autocrlf=false", *command], check=True, capture_output=True,
                   env={**os.environ, **names, **who})


MADE = tempfile.TemporaryDirectory(prefix="private_test_", ignore_cleanup_errors=True)
LOCK = threading.Lock()


def first_repository():
    """A repository with one commit and nothing private, made once and copied for each test."""
    folder = Path(MADE.name, "repo")
    with LOCK:
        if not folder.exists():
            folder.mkdir()
            run_git(folder, "init", "-q")
            (folder / "README.md").write_bytes(CLEAN.encode("utf-8"))
            run_git(folder, "add", "README.md")
            run_git(folder, "commit", "-q", "-m", "First")
    return folder


class Private(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="private_test_", ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.root, self.list = Path(folder.name, "repo"), Path(folder.name, "list.txt")
        shutil.copytree(first_repository(), self.root)
        self.list.write_text(LIST, "utf-8")

    def git(self, *command, **who):
        run_git(self.root, *command, **who)

    def commit(self, message, **who):
        self.git("add", "-A", ".")
        self.git("commit", "-q", "--allow-empty", "-m", message, **who)

    def put(self, files):
        for name, text in files.items():
            (self.root / name).parent.mkdir(parents=True, exist_ok=True)
            (self.root / name).write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))

    def look(self):
        done = subprocess.run([sys.executable, "-B", str(SCRIPT), str(self.list), str(self.root)], capture_output=True)
        return done.returncode, done.stdout.decode("utf-8"), done.stderr.decode("utf-8", "replace")

    def finds(self, kind, place):
        code, said, trouble = self.look()
        self.assertEqual(code, 1, said + trouble)
        self.assertRegex(said, rf"(?m)^{kind}: {place}")

    def test_what_is_public_passes(self):
        code, said, _ = self.look()
        self.assertEqual(code, 0, said)
        self.assertIn("0 found", said)

    def test_a_file_that_was_deleted_is_still_in_the_history(self):
        self.put({"a.md": "By Rosalind."})
        self.commit("Second")
        (self.root / "a.md").unlink()
        self.commit("Third")
        self.finds("private word", r"history, blob \w+ a\.md")

    def test_commits_branches_and_tags(self):
        for change, kind, place in (
                (lambda: self.commit("Thanks to Rosalind"), "private word", "history, commit"),
                (lambda: self.commit("Second", GIT_AUTHOR_NAME="Rosalind"), "private word", "history, commit"),
                (lambda: self.commit("Second", GIT_COMMITTER_EMAIL=MAIL), "e-mail", "history, commit"),
                (lambda: self.git("branch", "for-rosalind"), "private word", "the names of branches"),
                (lambda: self.git("tag", "-a", "v1", "-m", "For Rosalind"), "private word", "history, tag")):
            with self.subTest(kind=kind, place=place):
                self.setUp()
                change()
                self.finds(kind, place)

    def test_says_when_it_cannot_look(self):
        empty, inside = self.root.parent / "empty.txt", self.root / "list.txt"
        empty.write_text("# nothing\n", "utf-8")
        inside.write_text(LIST, "utf-8")
        for self.list in (empty, inside, self.root.parent / "none.txt"):
            code, said, trouble = self.look()
            self.assertEqual((code, said), (2, ""), self.list.name)
            self.assertIn("Could not look", trouble)


def in_a_file(kind, files):
    def test(self):
        self.put(files)
        self.finds(kind, "")
    return test


for number, (name, (kind, files)) in enumerate(FAULTS.items(), 1):
    setattr(Private, f"test_{number:02}_{name.replace(' ', '_').replace(',', '').replace('-', '_')}", in_a_file(kind, files))


if __name__ == "__main__":
    tests = list(unittest.defaultTestLoader.loadTestsFromTestCase(Private))

    def run_one(test):
        result = unittest.TestResult()
        test.run(result)
        return test, result

    failed = 0
    with ThreadPoolExecutor(6) as pool:
        for test, result in pool.map(run_one, tests):
            bad = result.failures + result.errors
            failed += bool(bad)
            print("FAIL" if bad else "ok  ", test.id().split(".")[-1], *(f"\n{where}\n{trace}" for where, trace in bad))
    print(f"{len(tests) - failed} of {len(tests)} pass")
    sys.exit(bool(failed))
