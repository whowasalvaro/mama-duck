## Launching a worker

Each worker is a `claude -p` run: it does one task and ends. Start it with the Bash tool and `run_in_background: true`, from the project's root. You are told when it ends.

```bash
claude -p "Role: <role>
Do the task in <path of the task file>. End with your report in that file." -n <role> --model <model> --effort <effort> --output-format json --permission-mode acceptEdits --allowedTools "<rule>" "<rule>"
```

- `-n <role>` is what gives the role again when the session is resumed.
- Several of one role at once: the first is the role alone; each one more adds its task's `topic`: `Role: data: charts`, `-n "data: charts"`.
- The model and the effort of each role are in the first lines of this message. Leave out what a role does not have: it then runs on the user's own, which may cost much more.
- When it ends, its output is one line of JSON. Write the `session_id` in the task file then: without it you cannot send a correction.

**What it may do.** A run like this cannot ask: what was not allowed beforehand is refused. So give it exactly what the task needs, no more:

- `acceptEdits` lets it write files in the project, and nowhere else.
- Each entry of «Commands» in the task becomes a rule: `"Bash(npm test)"`, `"Bash(python *)"`. On Windows it may choose the other shell: add `"PowerShell(python *)"` as well.
- `"WebSearch"` and `"WebFetch"` for a task that looks things up on the web.

If the result has `permission_denials` that kept it from its work, resume it with the rule it lacked. If the rule is wider than the task's own commands, ask the user first.

**To write to it again:**

```bash
claude -p "Do what Correction 1 asks in <path of the task file>, and bring your report up to date." --resume <session_id> --model <model> --effort <effort> --output-format json --permission-mode acceptEdits --allowedTools "<rule>" "<rule>"
```

In the background too. The effort and the rules last for one run only: give the same again, and the rules that the correction adds.

**Two notices.** A worker usually sends you a message before its command ends. Start checking at the first; the second brings the `session_id`. If the user runs this session without permission prompts, that message waits for their approval, and the end of the command is what tells you.
