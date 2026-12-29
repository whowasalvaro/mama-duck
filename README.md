# mama-duck: one session directs, others do the work

A plugin for Claude Code in the desktop app, for now only there, for work that outgrows one conversation. You talk to one session. It writes the tasks, hands each one to another session, a worker, checks the result and sends back what is wrong. What it must remember stays in files of your project. The name comes from a mother duck that walks in front, her ducklings in a row behind.

For a question or a small edit, ask Claude as usual.

## What it does

- **Roles.** A session with a role starts with its instructions and with the state of the work, a file that says what is done, under way and next. The plugin looks over your project and proposes the roles that suit it, such as code or guides; you decide. `lead` always directs.
- **Limits.** A role writes only where you let it, and only the roles that you name change the git repository. A session without a role has no limits.
- **Clearing.** When the directing session grows long, it is asked to save the state. Once saved, it is cleared and goes on by itself from that file. For ten seconds a button, or any message, stops the clearing.

In a project without its settings file, the plugin does nothing.

## Requirements

The Claude desktop app, with Claude Code 2.1.287 or later; Python 3.8 or later; on Windows, Git Bash. The terminal is not supported yet.

## Install

From your project's folder:

```bash
git clone [PLACEHOLDER] ../mama-duck
claude plugin marketplace add ../mama-duck --scope local
claude plugin install mama-duck@mama-duck --scope local
```

This installs it for you, in this project only. Claude Code warns that the plugin's hooks, the scripts that run by themselves, may approve or rewrite your calls, because it cannot check them. They only refuse calls; your permission prompts stay as they are.

To remove it:

```bash
claude plugin uninstall mama-duck@mama-duck --scope local
claude plugin marketplace remove mama-duck
```

For one session, without installing: `claude --plugin-dir ../mama-duck`.

## First use

In the desktop app, open a new session in your project's folder and type:

1. `/mama-duck:prepare`. It proposes the roles, or first asks what the project is for. Accept, drop, add or rename them in one answer. `lead` will commit each finished task without asking you again, unless you say no. Then, once you approve its script, it adds the settings file and a folder, `work/`, for state, decisions, rules, roles and tasks. Your files stay as they are.
2. `/mama-duck:direct <what you want done>`. This session now directs: it tells you its plan and starts without waiting.
3. `/mama-duck:pause` when you want to stop. It saves the state. Another day, `/mama-duck:direct` goes on from there.
4. `/mama-duck:ooo [exceptions]` when you leave. It finishes what is ordered without asking, and notes what it decided and what waits for you. It ends when you write.

In the desktop app a worker asks you for permissions in its own window. In the terminal it runs in the background: it edits the project's files without asking, and runs only the commands that the directing session allows it.

## Settings

`.claude/mama-duck.json`, in your project. `settings.schema.json` describes every key.

| Key | What it sets |
|---|---|
| `state` | The file with the state. The only required key |
| `roles` | For each role: `writes` (patterns such as `notes/**`), `model`, and a `state` file of its own |
| `lead`, `commits` | The role that directs; the roles that may change the git repository, and that commit finished work without asking again. `commit: no` in the header of a task file leaves that task out |
| `language` | The language of every reply. Left out, the one you write in |
| `clearAt` | Tokens at which a session is cleared: 200,000 |

## What it runs, and what it costs

- Python scripts from this repository run when a session starts, at each message, before each write or shell command, and at the end of a turn. They read your settings, the files in `work/` and the session's transcript, to count its tokens, ask git which closed tasks are not committed, keep small notes in the plugin's data folder, write the order of `ooo` in the state, and send nothing over the network.
- `prepare` reads the names of all your files and opens about ten. From then until that conversation is cleared, a hook refuses to open the files that may hold keys, by their names: `.env`, `credentials.json`, `*.pem` and the like.
- Every worker is one more Claude session on your account. The use of a whole task was not measured.
- The skills add about 430 tokens to every session (estimate).
- Each write or shell command waits for its check: about 0.8 seconds on Windows. While `prepare` holds, each file that is opened too: 1.2.

## Does it help?

Seven cases, three runs each with Claude Haiku, with the plugin and without it. Fixed checks and, for texts, a model give the score, from 0 to 1. The two on roles: version 0.7.1; the rest, 0.5.0.

| Case | With | Without |
|---|---|---|
| Save the state before leaving | 0.96 | 0.00 |
| Propose the roles and let the user choose | 0.85 | 0.33 |
| The same, where nothing may be written | 0.85 | 0.96 |
| Add a role to a prepared project | 0.86 | 0.62 |
| Catch a false report | 1.00 | 1.00 |
| Write a task for somebody who was not there | 1.00 | 0.93 |
| Answer a plain question | 1.00 | 0.92 |
| Mend one word | 1.00 | 1.00 |

It helped in three and made little or no difference in four. With the roles, what it adds is the wait for your answer: free to write, Claude alone set them up at once, three times out of three; where it could not, it proposed them well without the plugin. The first column is optimistic: the skills were corrected on these cases. Roles were proposed without the scripts, which the eval refuses on Windows.

## Limits

- **Tried** on Windows 11, with Claude Haiku, in the desktop app's window, versions 0.7.2 to 0.7.5. 0.8.0 changes the name and the texts that carry it, nothing else.
- **Seen in that window.** A session cleared itself and went on, also with its work half done, and a button stopped it. A worker had its role from its first message, and `lead` kept its own after `pause`. A write outside the role and a worker's commit were refused. Messages sent to a session that was busy or being cleared arrived. `ooo` went through three tasks, one after another, and its order ended when the user wrote. In 0.7.3 one of two closed tasks stayed uncommitted; in 0.7.4 the only one closed was committed.
- **Not tried:** macOS; Linux; a usage limit; in the app's window, a file with keys for the hook to refuse.
- **The terminal is not supported yet.** Tried there only through `claude -p`, never by hand: a project prepared, a worker opened and corrected, its task closed and committed, a pause, a session that cleared itself and went on, an order of `ooo`, and a file with keys refused.
- **Remote Control.** With it on, the app opens a session only in a turn that began with your message (seen in 2.1.358). So `ooo` opens one worker for each role in that turn, and gives the later tasks to workers already open; with none of the role, the task waits and the state says so. A second task costs more there than in an empty session. With Remote Control off it does the same, since the app tells its sessions that a turn begun by another session may open none. Seen with it on and one role; not with several roles, with a task that waits, nor with it off.
- The hook for files with keys avoids slips and is no protection. It does not see a search over a whole folder (`grep -r`), `git show`, nor what a program opens. It may refuse a harmless file, such as `tokens.json` or a public certificate; `.env.example` and `.pub` pass. After `prepare`, what holds is Claude Code's own rules, such as `Read(.env)` under `permissions.deny`.
- In the desktop app a worker takes its role from its first message, after the words that the app puts there (seen in 2.1.358). If the app changes them, the role comes with the second message.
- `pause` does not clear a session connected to Remote Control: the app says so, not tried. The clearing by itself was seen to work there.
- The write check stops mistakes, not intent: it does not see what a script does when it runs, nor files outside the project.
- Sessions in different permission modes hold each other's messages until you approve them. Only you change a session's mode, in that session.
- A project prepared under the provisional name has to rename its settings file, from `.claude/plugin-draft.json` to `.claude/mama-duck.json`.
- A worker in a git worktree of its own cannot find the directing session.
- In the terminal, closing the directing session ends its workers.
- `ooo` needs the computer awake and the session open, and a permission prompt still waits for you. After a usage limit the terminal goes on by itself, three times at most; the app, if «Auto-continue when limits reset» is ticked. Not tried.

## Tests and licence

Tests: `claude plugin test` and each `tests/test_*.py`. The cases above are in `evals/`, for `claude plugin eval`.

MIT licence. `NOTICE` names the four projects whose ideas it uses.
