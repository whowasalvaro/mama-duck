"""Tests of the script that prepares a project, and of what the skills and the templates are held to:
python tests/test_prepare.py
"""
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True
sys.path.insert(0, str(PLUGIN / "hooks"))
from common import Project  # noqa: E402

NAME = json.loads((PLUGIN / ".claude-plugin/plugin.json").read_text("utf-8"))["name"]
SCRIPT = PLUGIN / "skills/prepare/scripts/prepare.py"
FILES = {f".claude/{NAME}.json", "work/state.md", "work/decisions.md", "work/rules.md", "work/tasks/TEMPLATE.md",
         "work/roles/lead.md", "work/roles/research.md", "work/roles/build.md"}


class Prepare(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="prepare_test_")
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name, "my project")
        self.root.mkdir()

    def prepare(self, *more):
        return subprocess.run([sys.executable, "-B", str(SCRIPT), str(self.root), *more], capture_output=True, text=True, encoding="utf-8")

    def held(self):
        return {path.relative_to(self.root).as_posix(): path.read_bytes() for path in self.root.rglob("*") if path.is_file()}

    def test_writes_settings_that_the_hooks_accept_and_every_file_they_name(self):
        done = self.prepare("--goal", "Pumps for señor Q.", "--language", "Spanish", "--model", "research=haiku", "--commits", "lead", "build",
                            "--check", "npm test", "--check", "npm run lint")
        self.assertEqual((done.returncode, set(self.held())), (0, FILES), done.stderr)
        self.assertIn(f"/{NAME}:direct", done.stdout)
        settings = Project(self.root).settings
        self.assertEqual((settings["language"], settings["commits"]), ("Spanish", ["lead", "build"]))
        self.assertEqual(settings["roles"]["research"]["model"], "haiku")
        self.assertNotIn("model", settings["roles"]["build"])
        self.assertIn("Pumps for señor Q.", (self.root / "work/state.md").read_text("utf-8"))
        self.assertIn("- `npm test`\n- `npm run lint`\n", (self.root / "work/rules.md").read_text("utf-8"))
        lead = (self.root / "work/roles/lead.md").read_text("utf-8")
        for file in ("work/state.md", "work/decisions.md", "work/rules.md"):
            self.assertIn(f"`{file}`", lead)
        for file, text in self.held().items():
            self.assertNotIn(b"{{", text, file)

    def test_each_role_may_write_what_its_work_needs_and_no_more(self):
        self.prepare()
        project = Project(self.root)
        for role, yes, no in (
                ("lead", ("work/state.md", "work/tasks/001-pump.md", "work/decisions.md"), ("src/pump.py", "README.md")),
                ("research", ("work/notes/pumps.md", "work/tasks/001-pump.md"), ("src/pump.py", "work/state.md", "work/rules.md")),
                ("build", ("src/pump.py", "README.md", "work/tasks/001-pump.md"), ("work/state.md", "work/roles/build.md", f".claude/{NAME}.json"))):
            self.assertEqual([file for file in yes if not project.may_write(role, file)], [], role)
            self.assertEqual([file for file in no if project.may_write(role, file)], [], role)
        self.assertEqual([project.state_of(role) for role in project.roles], ["work/state.md", None, None], "only the lead saves it")

    def test_run_again_it_changes_nothing_and_adds_what_is_missing(self):
        self.prepare("--goal", "Pumps.")
        for file in FILES - {f".claude/{NAME}.json"}:
            (self.root / file).write_text("mine\n", "utf-8")
        before = self.held()
        done = self.prepare("--goal", "Valves.", "--language", "French", "--folder", "other")
        self.assertEqual((done.returncode, self.held()), (0, before))
        self.assertNotIn("created", done.stdout)
        (self.root / "work/rules.md").unlink()
        self.assertIn("created: work/rules.md", self.prepare().stdout)
        self.assertEqual({**self.held(), "work/rules.md": b""}, {**before, "work/rules.md": b""})

    def test_follows_the_settings_that_a_project_has(self):
        (self.root / ".claude").mkdir()
        (self.root / f".claude/{NAME}.json").write_text(json.dumps({
            "state": "STATE.md", "folders": {"roles": "who"}, "lead": "boss", "roles": {"boss": {"writes": ["**"]}, "build": {"writes": ["src/**"]}}}))
        said = self.prepare().stdout
        self.assertEqual(set(self.held()), {f".claude/{NAME}.json", "STATE.md", "decisions.md", "rules.md", "who/build.md"})
        self.assertIn("MISSING, write it: who/boss.md", said)
        self.assertIn("The rules in `rules.md` come first", (self.root / "who/build.md").read_text("utf-8"))

    def test_stops_before_it_writes(self):
        (self.root / "work").mkdir()
        (self.root / "work/diary.txt").write_text("private", "utf-8")
        taken = self.prepare()
        self.assertIn("work already exists", taken.stderr)
        (self.root / ".claude").mkdir()
        (self.root / f".claude/{NAME}.json").write_text('{"state": "S.md", "clearat": 5}')
        broken = self.prepare("--folder", "team")
        self.assertIn("clearat", broken.stderr)
        self.assertEqual((taken.returncode, broken.returncode), (1, 1))
        self.assertEqual(set(self.held()), {"work/diary.txt", f".claude/{NAME}.json"})


class Texts(unittest.TestCase):
    texts = [*PLUGIN.glob("skills/**/*.md"), *PLUGIN.glob("templates/**/*.md")]

    def test_the_name_of_the_plugin_is_only_where_it_must_be(self):
        named = {path.relative_to(PLUGIN).as_posix() for path in PLUGIN.rglob("*")
                 if path.is_file() and ".git" not in path.parts and NAME.encode() in path.read_bytes()}
        self.assertEqual(named, {".claude-plugin/plugin.json", ".claude-plugin/marketplace.json", "README.md"})

    def test_what_a_text_points_to_exists(self):
        for path in self.texts:
            text = path.read_text("utf-8")
            for link in re.findall(r"\]\(([\w/.-]+)\)", text):
                self.assertTrue((path.parent / link).exists(), f"{path}: {link}")
            for file in re.findall(r"\$\{CLAUDE_SKILL_DIR\}/([\w/.]+)", text):
                self.assertTrue((path.parent / file).exists(), f"{path}: {file}")

    def test_the_texts_are_short(self):
        for path in self.texts:
            most = 900 if path.name == "SKILL.md" else 400 if "references" in path.parts else 250
            self.assertLessEqual(len(path.read_text("utf-8").split()), most, path)


if __name__ == "__main__":
    unittest.main()
