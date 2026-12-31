"""Tests of the script that prepares a project, and of what the skills and the templates are held to:
python tests/test_prepare.py
"""
import json
import re
import shlex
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
SCRIPT = PLUGIN / "skills/nest/scripts/prepare.py"
LOOK = SCRIPT.with_name("look.py")
ROLES = ["--role", "research: work/notes/**", "--does", "research: Finds things out.", "--role", "build: **", "--does", "build: Makes the pumps."]
FILES = {f".claude/{NAME}.json", "work/state.md", "work/decisions.md", "work/rules.md", "work/tasks/TEMPLATE.md",
         "work/roles/mama.md", "work/roles/research.md", "work/roles/build.md"}


class Prepare(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="prepare_test_")
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name, "my project")
        self.root.mkdir()

    def prepare(self, *more, roles=ROLES):
        more = (*roles, *more)
        return subprocess.run([sys.executable, "-B", str(SCRIPT), str(self.root), *more], capture_output=True, text=True, encoding="utf-8")

    def held(self):
        return {path.relative_to(self.root).as_posix(): path.read_bytes() for path in self.root.rglob("*") if path.is_file()}

    def test_writes_settings_that_the_hooks_accept_and_every_file_they_name(self):
        done = self.prepare("--goal", "Pumps for señor Q.", "--language", "Spanish", "--model", "research=haiku", "--commits", "mama", "build",
                            "--check", "npm test", "--check", "npm run lint")
        self.assertEqual((done.returncode, set(self.held())), (0, FILES), done.stderr)
        self.assertIn(f"/{NAME}:mama", done.stdout)
        settings = Project(self.root).settings
        self.assertEqual((settings["language"], settings["commits"]), ("Spanish", ["mama", "build"]))
        self.assertEqual(settings["roles"]["research"]["model"], "haiku")
        self.assertNotIn("model", settings["roles"]["build"])
        self.assertIn("Pumps for señor Q.", (self.root / "work/state.md").read_text("utf-8"))
        self.assertIn("- `npm test`\n- `npm run lint`\n", (self.root / "work/rules.md").read_text("utf-8"))
        mama = (self.root / "work/roles/mama.md").read_text("utf-8")
        for file in ("work/state.md", "work/decisions.md", "work/rules.md"):
            self.assertIn(f"`{file}`", mama)
        for file, text in self.held().items():
            self.assertNotIn(b"{{", text, file)

    def test_each_role_may_write_what_its_work_needs_and_no_more(self):
        self.prepare()
        project = Project(self.root)
        for role, yes, no in (
                ("mama", ("work/state.md", "work/tasks/001-pump.md", "work/decisions.md"), ("src/pump.py", "README.md")),
                ("research", ("work/notes/pumps.md", "work/tasks/001-pump.md"), ("src/pump.py", "work/state.md", "work/rules.md")),
                ("build", ("src/pump.py", "README.md", "work/tasks/001-pump.md"), ("work/state.md", "work/roles/build.md", f".claude/{NAME}.json"))):
            self.assertEqual([file for file in yes if not project.may_write(role, file)], [], role)
            self.assertEqual([file for file in no if project.may_write(role, file)], [], role)
        self.assertEqual([project.state_of(role) for role in project.roles], ["work/state.md", None, None], "only the lead saves it")

    def test_a_role_for_a_kind_of_file_gets_none_of_what_the_lead_keeps(self):
        self.prepare(roles=["--role", "guides: **/*.md, **/*.json", "--does", "guides: Guides."])
        project = Project(self.root)
        self.assertEqual([file for file in FILES if project.may_write("guides", file)], ["work/tasks/TEMPLATE.md"])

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
        said = self.prepare(roles=[]).stdout
        self.assertEqual(set(self.held()), {f".claude/{NAME}.json", "STATE.md", "decisions.md", "rules.md", "who/boss.md"})
        self.assertIn("created: who/boss.md", said, "the one that directs, whatever its name")
        self.assertIn("MISSING, write it: who/build.md", said, "nobody said what it does")
        self.prepare("--does", "build: Mends pumps.", roles=[])
        self.assertIn("Mends pumps.\n\n- The rules in `rules.md` come first", (self.root / "who/build.md").read_text("utf-8"))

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


    def test_creates_the_roles_that_the_user_accepted_and_no_other(self):
        done = self.prepare("--lead", "boss", "--commits", "boss", "guides", "--model", "guides=haiku", roles=[
            "--role", "guides: docs/**, README.md, !docs/api/**", "--does", "guides: Keeps the guides in step with src/. Check: mkdocs build.",
            "--role", "ledger: data/clean/*.csv", "--does", "ledger: Cleans the tables of data/raw, which it never changes."])
        self.assertEqual(done.returncode, 0, done.stderr)
        project = Project(self.root)
        self.assertEqual((list(project.roles), project.lead, project.commits), (["boss", "guides", "ledger"], "boss", ["boss", "guides"]))
        self.assertEqual(project.roles["guides"]["model"], "haiku")
        for role, yes, no in (("guides", ("docs/a.md", "README.md", "work/tasks/1.md"), ("docs/api/x.md", "src/a.py", "work/state.md")),
                              ("ledger", ("data/clean/a.csv", "work/tasks/1.md"), ("data/raw/a.csv", "docs/a.md"))):
            self.assertEqual([[project.may_write(role, file) for file in files] for files in (yes, no)], [[True] * len(yes), [False] * len(no)], role)
        self.assertEqual({file for file in self.held() if "roles/" in file}, {f"work/roles/{role}.md" for role in ("boss", "guides", "ledger")})
        guides = (self.root / "work/roles/guides.md").read_text("utf-8")
        self.assertTrue(guides.startswith("# Guides\n\nKeeps the guides in step with src/. Check: mkdocs build.\n"), guides)

    def test_the_one_that_directs_is_mama_and_a_project_that_calls_it_lead_keeps_the_name(self):
        self.prepare()
        project = Project(self.root)
        self.assertEqual((project.lead, project.commits, list(project.roles)), ("mama", ["mama"], ["mama", "research", "build"]))
        file = self.root / f".claude/{NAME}.json"
        file.write_text(file.read_text("utf-8").replace('"mama"', '"lead"'), "utf-8")   # as 0.9.0 wrote it
        (self.root / "work/roles/mama.md").rename(self.root / "work/roles/lead.md")
        done = self.prepare(roles=["--role", "guides: docs/**", "--does", "guides: Keeps the guides."])
        self.assertEqual(done.returncode, 0, done.stderr)
        project = Project(self.root)
        self.assertEqual((project.lead, project.commits, list(project.roles)), ("lead", ["lead"], ["lead", "research", "build", "guides"]))
        self.assertEqual({path for path in self.held() if "roles/" in path}, {f"work/roles/{role}.md" for role in project.roles})

    def test_the_command_of_the_skill_leaves_the_language_to_the_user(self):
        command = next(line for line in (SCRIPT.parents[1] / "SKILL.md").read_text("utf-8").splitlines() if "--goal" in line)
        given = shlex.split(command.replace("<name>: <pattern>, <pattern>", "build: **").replace("<name>: <its", "build: <its"))[3:]
        done = self.prepare(roles=given)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertNotIn("language", Project(self.root).settings)

    def test_nobody_commits_if_the_user_wants_it_so(self):
        done = self.prepare("--commits")
        self.assertEqual((done.returncode, Project(self.root).commits), (0, []), done.stderr)

    def test_one_session_for_each_role_if_the_user_wants_it_so(self):
        self.prepare()
        self.assertNotIn("parallel", Project(self.root).settings)
        before = Project(self.root).settings
        for asked, held in (("no", False), ("yes", True)):
            done = self.prepare("--parallel", asked, roles=[])
            self.assertEqual((done.returncode, Project(self.root).settings), (0, {**before, "parallel": held}), done.stderr)

    def test_a_new_project_with_one_session_for_each_role(self):
        self.prepare("--parallel", "no")
        self.assertIs(Project(self.root).settings["parallel"], False)

    def test_writes_nothing_without_the_users_roles_or_with_a_faulty_set(self):
        for why, roles in (
                ("name those they accept", []), ("what these do: code", ["--role", "code: **"]), ("editor is not one", [*ROLES, "--model", "editor=haiku"]),
                ("editor is not one", [*ROLES, "--does", "editor: Edits."]), ("editor", [*ROLES, "--commits", "editor"]),
                ("same name", [*ROLES, "--role", "build: src/**"]), ("needs no --role", [*ROLES, "--role", "mama: src/**", "--does", "mama: x"]),
                ("write it as", ["--role", "two words: **"]), ("write it as", ["--role", "code"])):
            with self.subTest(why):
                done = self.prepare(roles=roles)
                self.assertNotEqual(done.returncode, 0)
                self.assertIn(why, done.stderr)
                self.assertEqual(self.held(), {})

    def test_a_role_that_the_user_accepted_is_added_and_the_rest_stays(self):
        self.prepare("--model", "research=haiku")
        file = self.root / f".claude/{NAME}.json"
        file.write_text(json.dumps({**json.loads(file.read_text("utf-8")), "clearAt": 90000, "language": "Spanish", "push": True,
                                    "outside": {f"{self.root.resolve().parent.as_posix()}/elsewhere/**": ["build"]}}), "utf-8")
        before, held = json.loads(file.read_text("utf-8")), self.held()
        new = ["--role", "guides: docs/**, *.{md,txt}", "--does", "guides: Keeps the guides.", "--model", "guides=haiku"]
        said = subprocess.run([sys.executable, "-B", str(SCRIPT), "--try", str(self.root), *new], capture_output=True, text=True, encoding="utf-8").stdout
        self.assertEqual(self.held(), held, "a trial, as the skill writes it")
        self.assertIn("guides may write", said)
        done = self.prepare(roles=new)
        self.assertEqual(done.returncode, 0, done.stderr)
        after = json.loads(file.read_text("utf-8"))
        guides = after["roles"].pop("guides")
        self.assertEqual(after, before)
        self.assertEqual(guides["model"], "haiku")
        project = Project(self.root)
        self.assertEqual([project.may_write("guides", path) for path in ("docs/a.md", "README.md", "a.txt", "work/tasks/1.md", "src/a.py", "work/state.md")], [True] * 4 + [False] * 2)
        self.assertIn("Keeps the guides.", (self.root / "work/roles/guides.md").read_text("utf-8"))
        self.assertEqual({path: text for path, text in self.held().items() if path in held and path != f".claude/{NAME}.json"}, {
            path: text for path, text in held.items() if path != f".claude/{NAME}.json"})

    def test_a_role_that_there_is_is_changed(self):
        self.prepare("--model", "build=haiku")
        file = self.root / f".claude/{NAME}.json"
        settings = json.loads(file.read_text("utf-8"))
        settings["roles"]["build"].update(effort="high", clearAt=300_000)   # written by hand
        file.write_text(json.dumps(settings), "utf-8")
        done = self.prepare("--commits", "mama", "build", roles=["--role", "build: src/**, work/**", "--role", "mama: README.md"])
        self.assertEqual(done.returncode, 0, done.stderr)
        project = Project(self.root)
        self.assertEqual((project.roles["build"]["model"], project.commits, list(project.roles)), ("haiku", ["mama", "build"], ["mama", "research", "build"]))
        self.assertEqual((project.roles["build"]["effort"], project.limits("build")), ("high", (225_000, 300_000)))
        for role, yes, no in (("build", ("src/a.py", "work/tasks/1.md"), ("README.md", "work/state.md", "work/roles/mama.md", f".claude/{NAME}.json")),
                              ("mama", ("README.md", "work/state.md", "work/roles/mama.md"), ("src/a.py", f".claude/{NAME}.json"))):
            self.assertEqual([[project.may_write(role, file) for file in files] for files in (yes, no)], [[True] * len(yes), [False] * len(no)], role)
        self.assertEqual(self.prepare("--model", "build=sonnet", roles=[]).returncode, 0)
        self.assertEqual(Project(self.root).roles["build"]["model"], "sonnet", "its model alone")

    def test_a_faulty_change_writes_nothing(self):
        self.prepare()
        before = self.held()
        for why, roles in (("what these do: guides", ["--role", "guides: docs/**"]), ("guides is not one", ["--model", "guides=haiku"]), ("nobody", ["--commits", "nobody"]),
                           ("same name", ["--role", "build: a/**", "--role", "build: b/**"]), ("names nothing", ["--role", "build: ../other/**"])):
            done = self.prepare(roles=roles)
            self.assertNotEqual(done.returncode, 0, why)
            self.assertIn(why, done.stderr)
            self.assertEqual(self.held(), before)

    def test_nothing_is_written_outside_the_project(self):
        beside = self.root.parent
        for folder in ("../team", (beside / "team").as_posix(), "work/../../team"):
            done = self.prepare("--folder", folder)
            self.assertNotEqual(done.returncode, 0)
            self.assertIn("inside the project", done.stderr)
            self.assertEqual((self.held(), [path.name for path in beside.iterdir()]), ({}, ["my project"]))

    def test_a_trial_says_who_could_write_what_and_writes_nothing(self):
        for file in ("src/a.py", "docs/a.md", "README.md", "data/x.csv"):
            (self.root / file).parent.mkdir(exist_ok=True)
            (self.root / file).write_text("x")
        before = self.held()
        said = self.prepare("--try", roles=["--role", "guides: docs/**, README.md", "--role", "code: src/**, *.md", "--role", "ghost: lib/**"]).stdout
        self.assertEqual(self.held(), before)
        for line in ("guides may write 2 of the 4 files: README.md, docs/a.md", "BOTH guides and code may write 1: README.md",
                     "ghost may write 0 of the 4 files: none", "Nobody, the lead included, may write 1: data/x.csv. Say so without asking."):
            self.assertIn(line, said)


class Look(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="look_test_")
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def make(self, *files):
        for file in files:
            path = self.root / file
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("the inside of a file\n", "utf-8")

    def git(self, *command):
        subprocess.run(["git", "-C", str(self.root), "-c", "user.name=T", "-c", "user.email=t", *command], check=True, capture_output=True)

    def look(self):
        done = subprocess.run([sys.executable, "-B", str(LOOK), str(self.root)], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout

    def test_every_file_is_counted_in_a_line_and_the_report_stays_short(self):
        self.make(*(f"part{a}/deep{b}/x{c}/{d}.dat" for a in range(4) for b in range(9) for c in range(3) for d in range(3)), "README.md", *(f"many/m{n}/a.txt" for n in range(90)))
        said = self.look()
        tree = [line for line in said.splitlines() if line.startswith("- ")]
        self.assertEqual(sum(int(number) for line in tree for number in re.findall(r"(\d+) \.\w+", line)), 324 + 1 + 90)
        self.assertLess(len(tree), 50)
        self.assertIn("many/: 90 .txt (in it, 90 more folders)", said)
        self.assertNotIn("the inside", said)

    def test_names_what_speaks_of_the_project_and_warns_of_secrets(self):
        self.make("README.md", "docs/index.md", "package.json", ".github/workflows/ci.yml", "tests/test_a.py", ".env", "keys/server.pem", "conf/credentials.json",
                  "src/tokenizer.py", ".env.example", "keys/id_rsa.pub", "node_modules/a/package.json")
        said = {line.split(": ")[0]: line for line in self.look().splitlines()}
        self.assertIn("README.md, docs/index.md", said["May say what the project is"])
        for file in ("package.json", ".github/workflows/ci.yml", "tests/test_a.py"):
            self.assertIn(file, said["May say how it is built and checked"])
        secret = said["May hold secrets, do not open"]
        self.assertEqual([file in secret for file in (".env,", "keys/server.pem", "conf/credentials.json", "src/tokenizer.py", ".env.example", "id_rsa.pub")],
                         [True, True, True, False, False, False])
        self.assertIn("node_modules/", said["Left out, not looked at"])

    def test_in_a_repository_it_follows_git_and_hides_a_key_in_the_history(self):
        self.git("init", "-q")
        self.make("a.py", "b.py", "raw/big.bin", "c.py")
        (self.root / ".gitignore").write_text("raw/\n")
        key = "gh" + "p_" + "a1B2" * 9
        self.git("add", "a.py", "b.py")
        self.git("commit", "-qm", f"First pump, with {key}")
        (self.root / "b.py").unlink()
        said = self.look()
        self.assertIn("3 files.", said, "a.py, .gitignore and the new c.py; not the one that is gone")
        self.assertIn("raw/", said.split("Left out")[1])
        self.assertIn("First pump", said)
        self.assertNotIn(key, said)

    def test_says_when_there_is_too_little(self):
        self.make("notes.txt")
        self.assertIn("So few files", self.look())
        self.make("a.py", "b.py", "c.py")
        self.assertNotIn("So few files", self.look())


class Texts(unittest.TestCase):
    texts = [*PLUGIN.glob("skills/**/*.md"), *PLUGIN.glob("templates/**/*.md")]

    def test_the_name_of_the_plugin_is_only_where_it_must_be(self):
        named = {path.relative_to(PLUGIN).as_posix() for path in PLUGIN.rglob("*")
                 if path.is_file() and ".git" not in path.parts and NAME.encode() in path.read_bytes()}
        self.assertEqual(named, {".claude-plugin/plugin.json", ".claude-plugin/marketplace.json", "README.md"})

    def test_a_skill_has_the_name_of_its_folder_and_every_one_that_is_named_exists(self):
        skills = {path.parent.name: re.search(r"^name: (.+)$", path.read_text("utf-8"), re.M)[1] for path in PLUGIN.glob("skills/*/SKILL.md")}
        self.assertEqual([*skills], [*skills.values()])
        called = re.compile(r"\bskills? `([a-z]+)`|(?:/%s|/<this plugin>|/\{project\.name\}):([a-z]+)" % NAME)
        named = {(path.name, a or b) for path in [*self.texts, PLUGIN / "README.md", *PLUGIN.glob("hooks/*.*"), *PLUGIN.glob("skills/*/scripts/*.py"), *PLUGIN.glob("evals/*/case.yaml")]
                 for a, b in called.findall(path.read_text("utf-8"))}
        self.assertGreater(len(named), 15)
        self.assertEqual({(file, name) for file, name in named if name not in skills}, set())

    def test_what_a_text_points_to_exists(self):
        for path in self.texts:
            text = path.read_text("utf-8")
            for link in re.findall(r"\]\(([\w/.-]+)\)", text):
                self.assertTrue((path.parent / link).exists(), f"{path}: {link}")
            for file in re.findall(r"\$\{CLAUDE_SKILL_DIR\}/([\w/.]+)", text):
                self.assertTrue((path.parent / file).exists(), f"{path}: {file}")

    def test_a_role_is_added_by_the_script_and_only_with_the_users_yes(self):
        skill = (PLUGIN / "skills/nest/SKILL.md").read_text("utf-8").split("## Add or change a role")[1]
        for part in ("scripts/prepare.py", "--role", "yes", "your own"):
            self.assertIn(part, skill)
        self.assertNotIn("Add it under `roles`", skill, "the hooks refuse it to the session that directs")

    def test_no_change_of_roles_is_spared_the_prompt(self):
        skill = (PLUGIN / "skills/nest/SKILL.md").read_text("utf-8")
        rules = [line for line in skill.split("hooks:")[0].splitlines() if "prepare.py" in line]
        self.assertTrue(rules)
        for rule in rules:
            self.assertRegex(rule, r'/prepare\.py" --try \*\)$')

    def test_the_readme_says_where_the_command_comes_from(self):
        needs = (PLUGIN / "README.md").read_text("utf-8").split("## Requirements")[1].split("## Install")[0]
        self.assertIn("the command `claude`", needs)
        self.assertIn("https://code.claude.com/docs/en/quickstart", needs)

    def test_it_is_signed(self):
        for file in ("LICENSE", ".claude-plugin/plugin.json", ".claude-plugin/marketplace.json"):
            self.assertIn("whowasalvaro", (PLUGIN / file).read_text("utf-8"), file)
        for path in PLUGIN.rglob("*"):
            if path.is_file() and ".git" not in path.parts and path.suffix != ".png":
                self.assertNotIn("[PLACE" + "HOLDER]", path.read_text("utf-8"), path)

    def test_the_texts_are_short(self):
        for path in self.texts:
            most = 900 if path.name == "SKILL.md" else 400 if "references" in path.parts else 250
            self.assertLessEqual(len(path.read_text("utf-8").split()), most, path)


if __name__ == "__main__":
    unittest.main()
