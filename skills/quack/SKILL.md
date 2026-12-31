---
name: quack
description: Shows which sessions of the project are open and what each one is doing.
disable-model-invocation: true
allowed-tools:
  - Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/quack.py" *)
  - Bash(python "${CLAUDE_SKILL_DIR}/scripts/quack.py" *)
  - mcp__ccd_session_mgmt__list_sessions
---

# Who is there

Only look: write no file, and start, message, stop or clear no session. Say nothing before the drawing.

1. **Is the project prepared?** Read this plugin's settings, `.claude/<name of the plugin>.json`. If there is no such file, reply with one line, that the project must be prepared first, with the skill `nest`, and end the turn.

2. **Who is open.** The tool `list_sessions` of the desktop app (if it is not loaded, `ToolSearch` with `select:mcp__ccd_session_mgmt__list_sessions`) gives the other sessions. Those of this project have its folder as `cwd`, and those with a role have as title, or before a colon in it, one of the `roles` of the settings. Leave out the rest, and the roles that have no session. This session counts too, if it has a role. Without that tool, only those with a session or a task under way in the state.

3. **What each is doing,** from the file that the settings name in `state`: two to seven words, in their `language` or, without one, in the user's. At work are those with a task under way there and those that the list gives as `working`, or as `needs_input`: these wait for the user, so say that. The others rest.

4. **Draw them,** alone in its command, with `python` where there is no `python3`:

   ```bash
   python3 "${CLAUDE_SKILL_DIR}/scripts/quack.py" "<lead> = <what it is doing>" "<name> = <what it is doing>" "<name that rests>"
   ```

   First the role that the settings name in `lead`, always, with what it is doing: if its session is not open, that. Then one for each other session: at work, its name, ` = ` and what it is doing; at rest, its name alone. The name is its role or, if several of a role are open, its title, `data: charts`. No `$`, quotes or backticks in them. Settings without roles: this session alone, as `mama`.

5. **Reply** with all that it prints, as it is, in a code block, and nothing else. Only if no session but the lead's is open, add a line below that says so.
