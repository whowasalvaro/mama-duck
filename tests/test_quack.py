"""Tests of the script that draws the sessions: python tests/test_quack.py"""
import os
import subprocess
import sys
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "skills/quack/scripts/quack.py"


class Quack(unittest.TestCase):
    def drawn(self, *sessions, **more):
        done = subprocess.run([sys.executable, "-B", str(SCRIPT), *sessions], capture_output=True, env={**os.environ, **more})
        self.assertEqual(done.returncode, 0, done.stderr)
        lines = done.stdout.decode("utf-8").splitlines()
        for line in lines:
            self.assertLessEqual(len(line), 76)
            self.assertEqual(line, line.rstrip())
        return lines

    def assertDrawn(self, lines, expected):
        self.assertEqual("\n".join(lines), expected.strip("\n"))

    def test_the_lead_alone(self):
        self.assertDrawn(self.drawn("mama = waits for work"), r"""
  __
<(o )___    mama  waits for work
 ( ._> /
  `---'
""")

    def test_those_at_work_have_a_duckling_and_those_at_rest_share_the_last_line(self):
        self.assertDrawn(self.drawn("mama = directs, checks what comes back", "research", "data = checking the page", "writing", "workflow = adding a command", "audit"), r"""
  __
<(o )___    mama      directs, checks what comes back
 ( ._> /
  `---'
 <(.)       data      checking the page
 <(.)       workflow  adding a command
  z z z     research, writing, audit
""")

    def test_three_with_none_at_rest_have_no_last_line(self):
        self.assertDrawn(self.drawn("mama = directs", "code = mends the pump", "guides = waits for you"), r"""
  __
<(o )___    mama    directs
 ( ._> /
  `---'
 <(.)       code    mends the pump
 <(.)       guides  waits for you
""")

    def test_all_at_rest(self):
        self.assertDrawn(self.drawn("boss", "a-very-long-role", "code"), r"""
  __
<(o )___    boss
 ( ._> /
  `---'
  z z z     a-very-long-role, code
""")

    def test_twelve_sessions(self):
        lines = self.drawn("mama = directs", *(f"role{n} = does the part {n}" for n in range(1, 12)))
        self.assertEqual(lines[4:], [f" <(.)       {f'role{n}':<6}  does the part {n}" for n in range(1, 12)])

    def test_many_at_rest_go_on_under_themselves(self):
        names = [f"the-role-{n}" for n in range(1, 12)]
        lines = self.drawn("mama = directs", *names)[4:]
        self.assertEqual(len(lines), 3)
        self.assertEqual([line[:12] for line in lines], ["  z z z     ", " " * 12, " " * 12])
        self.assertEqual(" ".join(line[12:] for line in lines), ", ".join(names), "none is lost or broken")

    def test_a_long_text_is_cut_at_a_word(self):
        text = "looks again at each of the figures of the third chapter, one by one-by-one, with its sources"
        line = self.drawn("mama = directs", f"data = {text}")[4]
        self.assertTrue(line.startswith(" <(.)       data  looks again") and line.endswith("…"), line)
        self.assertGreater(len(line), 60)
        kept = line[18:-1]
        self.assertTrue(text.startswith(kept) and text[len(kept)] == " ", line)

    def test_a_long_name_leaves_room_for_the_text(self):
        lines = self.drawn("mama = directs", f"{'illustration-of-the-guides-' * 4} = draws", "x = mends")
        spoken = lines[1], *lines[4:]
        self.assertEqual([line.split()[-1] for line in spoken], ["directs", "draws", "mends"])
        self.assertEqual(len({line.rindex(line.split()[-1]) for line in spoken}), 1, "one column")

    def test_another_lead_and_a_colon_in_the_text(self):
        self.assertEqual(self.drawn("orchestration = next: the pumps", "code = tests")[1], "<(o )___    orchestration  next: the pumps")

    def test_two_sessions_of_one_role_have_each_its_name(self):
        lines = self.drawn("mama = directs", "data: viewer = mends the page: the menu", "data: charts")
        self.assertEqual((lines[4], lines[5]), (" <(.)       data: viewer  mends the page: the menu", "  z z z     data: charts"))

    def test_letters_that_the_console_of_windows_lacks(self):
        lines = self.drawn("mamá = revisa la página", "żuraw = 日本", PYTHONIOENCODING="cp1252", PYTHONUTF8="0")
        self.assertEqual((lines[1], lines[4]), ("<(o )___    mamá   revisa la página", " <(.)       żuraw  日本"))

    def test_without_names_it_says_how_it_is_used(self):
        done = subprocess.run([sys.executable, "-B", str(SCRIPT)], capture_output=True, text=True)
        self.assertEqual((done.returncode, done.stdout), (1, ""))
        self.assertIn("python quack.py", done.stderr)


if __name__ == "__main__":
    unittest.main()
