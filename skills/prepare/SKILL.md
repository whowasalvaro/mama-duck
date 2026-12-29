---
name: prepare
description: Prepares a project so that one Claude Code session directs the work and others do it, each in its role. Looks over the whole project, proposes its roles and creates those that the user accepts, with the settings and the files that the sessions share; later changes them. Use it when the user wants to set up, check or change this way of working ("prepare this project", "which roles do I need", "add a role", "let build commit too"), or when the project has no settings file for this plugin.
allowed-tools:
  - Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/look.py" *)
  - Bash(python "${CLAUDE_SKILL_DIR}/scripts/look.py" *)
  - Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/prepare.py" *)
  - Bash(python "${CLAUDE_SKILL_DIR}/scripts/prepare.py" *)
hooks:
  PreToolUse:
    - matcher: Read|Grep|Bash|PowerShell|Monitor|mcp__terminal__run_in_terminal
      hooks:
        - type: command
          shell: bash
          command: hook=closed; . "${CLAUDE_PLUGIN_ROOT}/hooks/run.sh"
          timeout: 30
          onFailure: continue
---

# Prepare a project

You propose the roles, the user decides. Until then, write nothing. Speak the language they write in, buttons too; if they typed only the command, that of the project's own files. Run each script alone in its command, so that it needs no approval, with `python` where there is no `python3`.

1. **Look over all of it.**

   ```bash
   python3 "${CLAUDE_SKILL_DIR}/scripts/look.py" "${CLAUDE_PROJECT_DIR}"
   ```

   It names the files that say what the project is and how it is checked. Open those, and the first lines of a file or two in each part whose name does not tell: about ten in all. What may hold secrets stays closed: its name is enough. Never repeat a key or password that you see.

2. **Is it enough?** You must know what the project is for and what work is coming. If neither the files nor the user say it, say what you found and ask for the rest: three questions at most, in one message. Name no roles, not even as examples, and end the turn. With the answer, step 3.

3. **Propose**, in one message:
   - `lead`, always: it directs, writing only in `work/`. Then the fewest roles for the work, often two or three. Each has work of its own, shown by the project's files or the user's words; none repeats another, and checking is for `lead`.
   - One line each: name, what it does here, what it may write, and the paths you saw that show the need.
   - What you could not see.
   - What holds unless they say otherwise: `lead`, and no other, commits each finished task without asking again, and never pushes; every role runs on the user's own model.
   - One question: which do they accept, drop, add or rename? Creating them will need their approval once.

   Try the set first: step 5 with `--try` says what each role could write. Where it says `BOTH`, take the file from one or give the reason.

   End the turn.

4. **Take their answer.** What they drop stays out, what they rename keeps its work. Ask only if you cannot tell what an added role writes. Then step 5 once, without `--try`: from here each run of the script needs their approval.

5. **Create them:**

   ```bash
   python3 "${CLAUDE_SKILL_DIR}/scripts/prepare.py" "${CLAUDE_PROJECT_DIR}" --goal "<one sentence>" --check "<command>" --role "<name>: <pattern>, <pattern>" --does "<name>: <its instructions>"
   ```

   - `--role` and `--does`, once for each role but `lead`. `docs/**` is a folder and all in it, and `!` takes away: `"code: **, !docs/**"`. A role that only researches writes in `work/notes/**`. The script adds the folder of the tasks.
   - `--does` is what the worker will read: in two to four sentences, what it does here, the files it starts from, the check or guide that the project has for that work, and what it leaves alone. No `$`, quotes or backticks.
   - `--check`: a command that checks the work, such as the tests; none or several.
   - If the user asks for it: `--commits lead <name>`, or `--commits` alone if nobody may; `--language <name>`, for replies always in it; `--model <name>=haiku`, `--lead <name>`; `--folder <name>` if `work` is taken.

   A rule that the user gave for everybody goes in `rules.md`, in their words only.

6. **Tell the user** what was created and kept; the script's last line, to begin; that the settings are theirs to change; and, with git, that nothing is committed yet. Do not offer it: `lead` does it with its first task, unless they said no.

## A project that is already prepared

Run `prepare.py` with the project's folder alone. It checks the settings and adds the missing files. If they are not valid, show the user the fault, and mend it once they agree. Propose other roles only if they ask: then steps 1 to 3, and «A new role» for each accepted.

## A new role

1. Agree with the user on its name and what it may write. Its report goes in its task file, so it needs the folder of the tasks too: say so when you give them the settings.
2. Add it under `roles` in the settings file, with `writes`, and with `model` if it is not to run on the user's own:

   ```json
   "design": { "model": "sonnet", "writes": ["styles/**", "work/tasks/*.md"] }
   ```

3. Write its instructions in the folder of the roles, shaped like the others. Name there what the project has for that work, such as a check or a guide, and the files it may write but must leave as they are.
4. Run the script again.
