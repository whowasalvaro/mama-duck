## Launching a worker

Each worker is a session that the user can open.

**When.** A task goes to an open worker of its role, idle and with its own task closed: `SendMessage`, the `Role:` line first. With none, to a new session only if a message of the user began this turn. If not, or if the app refused one, it waits: say in the state which role it needs, and go on with the rest. Never get round a refusal: no message made to look like the user's, no other tool that starts a session.

**How.** Call `start_session` (if it is not loaded, `ToolSearch` with `select:mcp__ccd_session__start_session`) with:

- `title`: the role alone.
- `prompt`: the message, the line `Role: <role>` at its head.
- `background`: two or three lines on what the work is for.
- `initiation: "user_asked"`: the user asked for this way of working.
- `context: "fresh"` and `use_worktree: false`. In a worktree it sees neither the task file nor this session.
- `model` and `effort`: the role's, in the first lines of this message, if it has them.

Write its id, `local_…`, in the task file.

**Several of one role at once,** if their tasks share no file: each is called by the `topic` of its task. Open one more with title `data: charts`, line `Role: data: charts`; in the same turn rename the one called `data`: `set_session_title`, `data: viewer`. If the user wants them in line instead: skill `nest`, `--parallel no`.

**One left.** When you pick up, launch or close, look at `list_sessions`: if the others of a role are archived or gone, rename the one left `data`, the role alone. The plugin joins their states.

**What it may do.** Leave `permission_mode` out: it takes yours. Sessions in different modes hold each other's messages until the user approves them.

What it is not allowed, it asks in its own window, and waits. So tell the user, with the plan, which commands it runs: they can allow them beforehand in `.claude/settings.json`, under `permissions.allow`.

**To write to it again:** `SendMessage` to its `local_…` id: «Do what Correction 1 asks in <task file>, and bring your report up to date.»

Offer to archive old ones; do it only if the user says so.
