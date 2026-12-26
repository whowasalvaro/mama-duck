## Launching a worker

Each worker is a session of its own, beside this one, that the user can open. Call `start_session` (if it is not loaded, `ToolSearch` with `select:mcp__ccd_session__start_session`) with:

- `title`: the role and nothing else. The role is read from it after a clear.
- `prompt`: the first message. It opens with the line `Role: <role>` because the title may arrive after it.
- `background`: two or three lines on what the work is for.
- `initiation: "user_asked"`: the user asked for the work to be done this way.
- `context: "fresh"` and `use_worktree: false`. In a worktree of its own it would not see the task file, nor find this session.
- `model`: the one that the first lines of this message give for the role; leave it out for a role that has none.

The result has the id of the session, `local_…`. Write it in the task file.

**What it may do.** Leave `permission_mode` out: it takes yours. Sessions in different modes hold each other's messages until the user approves them.

What it is not allowed to do it asks for in its own window, and it waits there. So tell the user, with the plan, which commands the task runs: they can allow them beforehand in `.claude/settings.json`, under `permissions.allow`, or stay near.

**To write to it again:** `SendMessage` to its `local_…` id, even if it shows as idle: «Do what Correction 1 asks in <path of the task file>, and bring your report up to date.»

**When the task closes,** start a new session for the next task: an empty one costs less than one that carries the last. The old ones stay in the list; offer to archive them, and do it only if the user says so.
