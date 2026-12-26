---
name: prepare
description: Prepares a project so that one Claude Code session directs the work and others do it, each in its role. Writes the settings file, the state of the work, the decisions log, the common rules, the roles and the task template. Use it when the user wants to set up or check this way of working ("prepare this project", "set up the roles", "I want one session that directs the others"), or when the project has no settings file for this plugin. Safe to run again - it adds what is missing and changes nothing that exists.
allowed-tools:
  - Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/prepare.py" *)
  - Bash(python "${CLAUDE_SKILL_DIR}/scripts/prepare.py" *)
---

# Prepare a project

The result is a settings file and one folder with what the sessions share. A script writes them, so that the settings are valid and no file of the user's is touched.

1. **Look.** Find out what the project is for, how it is checked (tests, a build, a linter) and whether it is a git repository. The README and the project's own configuration usually say it.

2. **Ask what you could not find out**, in one message, with the default beside each question so that one word settles it. Leave out what the user already said.
   - What the project is for, if no file says it.
   - Who may commit: only the directing session (default), or `build` too.
   - The model of each role: the user's own (default), or a cheaper one for some, often `research`.

   If nobody can answer, take the defaults and say so at the end.

3. **Run the script**, alone in its command so that it needs no approval, and with `python` where there is no `python3`:

   ```bash
   python3 "${CLAUDE_SKILL_DIR}/scripts/prepare.py" "${CLAUDE_PROJECT_DIR}" --goal "<one sentence>" --check "<command>" --language "<the user's language>"
   ```

   `--check` takes a command that says whether the work is right, such as the tests, a build or a linter. Repeat it for each one, or leave it out if there is none. Add `--commits lead build` or `--model research=haiku --model build=sonnet` for answers other than the default, and `--folder <name>` if it says that `work` is taken. It prints what it created and what it kept.

   The files are ready as they come. If the user has given a rule for everybody, add it to `rules.md` in their words, and nothing that you deduce: every worker obeys that file, so a rule that is wrong stops somebody's work.

4. **Tell the user**, briefly:
   - what was created and what was kept;
   - the roles: `lead` directs, `research` finds things out, `build` makes and changes things;
   - how to begin: the line that the script printed last, in this session or in a new one;
   - that the settings file is theirs to change: the roles, what each may write, the limits;
   - in a git repository, that nothing is committed yet: offer to do it.

## A project that is already prepared

Run the script with the project's folder alone. It checks the settings, adds the files that are missing and keeps the others. If it says that the settings are not valid, show the user the fault and the line that would mend it, and change it once they agree.

To add a role, agree with the user on its name and what it may write, add it under `roles` in the settings file, write its instructions in the folder of the roles, and run the script again as a check.
