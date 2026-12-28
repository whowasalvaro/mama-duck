---
name: prepare
description: Prepares a project so that one Claude Code session directs the work and others do it, each in its role. Looks over the whole project, proposes its roles and creates those that the user accepts, with the settings and the files that the sessions share; later changes them. Use it when the user wants to set up, check or change this way of working ("prepare this project", "which roles do I need", "add a role", "let build commit too"), or when the project has no settings file for this plugin.
allowed-tools:
  - Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/look.py" *)
  - Bash(python "${CLAUDE_SKILL_DIR}/scripts/look.py" *)
  - Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/prepare.py" *)
  - Bash(python "${CLAUDE_SKILL_DIR}/scripts/prepare.py" *)
---

# Prepare a project

You propose the roles and the user decides. Until they answer, write nothing. Run each script alone in its command, so that it needs no approval, and with `python` where there is no `python3`.

1. **Look over all of it.**

   ```bash
   python3 "${CLAUDE_SKILL_DIR}/scripts/look.py" "${CLAUDE_PROJECT_DIR}"
   ```

   It counts every folder and names the files that say what the project is and how it is checked. Open those, and the first lines of a file or two in each part whose name does not tell: about ten in all. Leave closed what may hold secrets, and never repeat a key or password that you see.

2. **Is it enough?** You must know what the project is for and what work is coming. If neither the files nor the user say it, as in an almost empty project, say what you found and ask for what is missing: three questions at most, in one message. Name no roles, not even as examples, and end the turn. With the answer, step 3.

3. **Propose**, in one message:
   - `lead`, always: it directs, writing only in `work/`. Then the fewest roles that cover the work, often two or three. Each has work of its own, shown by files of this project or by the user's words; none repeats another, and checking is for `lead`.
   - One line each: name, what it does here, what it may write, and the paths, of those you saw, that show the need.
   - What you looked at and could not see.
   - What holds unless they say otherwise: only `lead` commits, and every role runs on the user's own model.
   - One question: which do they accept, drop, add or rename? Creating them will need their approval once.

   Try the set first: step 5 with `--try` writes nothing and says what each role could write. Where it says `BOTH`, take the file from one or give the reason.

   End the turn.

4. **Take their answer.** What they drop stays out, what they rename keeps its work. Ask again only if you cannot tell what an added role would write. Then step 5 once, without `--try`: from here each run of the script needs their approval.

5. **Create them:**

   ```bash
   python3 "${CLAUDE_SKILL_DIR}/scripts/prepare.py" "${CLAUDE_PROJECT_DIR}" --goal "<one sentence>" --check "<command>" --language "<the user's language>" --role "<name>: <pattern>, <pattern>" --does "<name>: <its instructions>"
   ```

   - `--role` and `--does`, once for each role but `lead`. `docs/**` is a folder and all in it, and `!` takes away: `"code: **, !docs/**"`. A role that only finds things out writes in `work/notes/**`. The script adds the folder of the tasks.
   - `--does` is what the worker will read: in two to four sentences, what it does here, the files it starts from, the check or guide that the project has for that work, and what it leaves alone. No `$`, quotes or backticks.
   - `--check`: a command that says whether the work is right, such as the tests. Repeat it or leave it out.
   - If the user asks for it: `--commits lead <name>`, `--model <name>=haiku`, `--lead <name>`; `--folder <name>` if `work` is taken.

   If the user has given a rule for everybody, add it to `rules.md` in their words, and nothing that you deduce.

6. **Tell the user** what was created and kept; the script's last line, to begin; that the settings are theirs to change; and, with git, that nothing is committed: offer to do it.

## A project that is already prepared

Run `prepare.py` with the project's folder alone. It checks the settings and adds the files that are missing. If it says that the settings are not valid, show the user the fault and the line that mends it, and change it once they agree. Propose other roles only if they ask: then steps 1 to 3, and «A new role» for each accepted.

## A new role

1. Agree with the user on its name and what it may write. Every worker leaves its report in its task file, so it needs the folder of the tasks besides what the user names: say so when you give them the settings.
2. Add it under `roles` in the settings file, with `writes`, and with `model` if it is not to run on the user's own:

   ```json
   "design": { "model": "sonnet", "writes": ["styles/**", "work/tasks/*.md"] }
   ```

3. Write its instructions in the folder of the roles, shaped like the others. Look first for what the project already has for that work, such as a check, a guide or a convention, and name it there. Say too which files, of those it may write, it must leave as they are.
4. Run the script again as a check.
