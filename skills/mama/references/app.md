## Launching a worker

Each worker is a session of its own, beside this one, that the user can open.

**When.** A task goes to a new session only if a message of the user began this turn: an empty one costs less. If not, or if the app refused one, send the same message, its `Role:` line first, to an open worker of that role, idle and with its own task closed. With none, it waits: say in the state which role it needs, and go on with what does not depend on it. Never get round a refusal: no message made to look like the user's, no other tool that starts a session.

**How.** Call `start_session` (if it is not loaded, `ToolSearch` with `select:mcp__ccd_session__start_session`) with:

- `title`: the role and nothing else. It is read from there after a clear.
- `prompt`: the first message, with the line `Role: <role>` at its head.
- `background`: two or three lines on what the work is for.
- `initiation: "user_asked"`: the user asked for the work to be done this way.
- `context: "fresh"` and `use_worktree: false`. In a worktree of its own it would not see the task file, nor find this session.
- `model` and `effort`: the role's, in the first lines of this message; leave out what it does not have.

Write the id that it returns, `local_…`, in the task file.

**Several of one role at once:** the first is always the role alone, `data`. Only each one more adds a topic, one or two words and never a number: title `data: charts`, line `Role: data: charts`. With «own state», each has its own file. The name lasts as long as that work.

**What it may do.** Leave `permission_mode` out: it takes yours. Sessions in different modes hold each other's messages until the user approves them.

It asks in its own window for what it is not allowed, and waits there. So tell the user, with the plan, which commands the task runs: they can allow them beforehand in `.claude/settings.json`, under `permissions.allow`.

**To write to it again:** `SendMessage` to its `local_…` id: «Do what Correction 1 asks in <path of the task file>, and bring your report up to date.»

Offer to archive the old ones, and do it only if the user says so.
