<picture>
  <source media="(prefers-color-scheme: dark)" srcset="logo/mama-duck-dark.svg">
  <img src="logo/mama-duck.svg" width="160" alt="A mother duck looking back at her duckling">
</picture>

# mama-duck: one session directs, others do the work

> *I'm writing this letter and wishing you well*

A plugin for Claude Code in the desktop app, for work that outgrows one conversation. You talk to one session. It writes the tasks, hands each one to another session, a worker, checks the result and sends back what is wrong. What it must remember stays in files of your project. The name: a mother duck, walking ahead of her ducklings.

For a question or a small edit, ask Claude as usual.

## What it does

- **Roles.** A session with a role starts with its instructions and with the state of the work, a file that says what is done, under way and next. The plugin looks over your project and proposes the roles that suit it, such as code or guides; you decide. `mama` always directs; the others write home when they are done. To take the role off a session, write `Role: none` in it.
- **Limits.** A role writes, removes and moves files only where you let it, and only the roles that you name change the git repository. In a commit each file is named: no `git add .`, since the sessions share one folder. Folders outside the project can be closed too. A session without a role has no limits.
- **Clearing.** When a session whose role may write the state, as `mama` does, or has one of its own grows long, it is asked to save it. Once saved, it is cleared and goes on by itself from that file. If it did much after the save, it is asked for another first. For ten seconds a button, or any message, stops the clearing. A session without a role is cleared only if your project has no roles. A worker without a state of its own is cleared when its task is closed.

In a project without its settings file, the plugin does nothing.

## Requirements

- The Claude desktop app. The terminal is not supported yet.
- To install it, the command `claude`, 2.1.346 or later (nothing older was tried). The app does not bring it: [get it here](https://code.claude.com/docs/en/quickstart).
- Python 3.8 or later, and git; on Windows, with its Git Bash.

Tried only on Windows 11, with Python 3.14; never on macOS or Linux.

## Install

From your project's folder:

```bash
claude plugin install mama-duck --marketplace whowasalvaro/mama-duck --scope local
```

This installs it for you, in this project only. Its hooks only refuse calls; your permission prompts stay as they are.

To update it:

```bash
claude plugin marketplace update mama-duck
claude plugin update mama-duck@mama-duck --scope local
```

A session that was open goes on with the version it had, also after a clear, until you type `/reload-plugins` in it or open it again. From the phone that command does nothing in a session of the app, says Anthropic.

To remove it (your settings file and `work/` stay):

```bash
claude plugin uninstall mama-duck@mama-duck --scope local
claude plugin marketplace remove mama-duck
```

If something fails, report it in the [issues](https://github.com/whowasalvaro/mama-duck/issues).

## First use

Open a new session in your project's folder and type:

1. `/mama-duck:prepare`. It proposes the roles, or first asks what the project is for. Accept, drop, add or rename them in one answer. `mama` will commit each finished task without asking you again, unless you say no. Then, once you approve its script, it adds the settings file and a folder, `work/`, for state, decisions, rules, roles and tasks. Your files stay as they are.
2. `/mama-duck:direct <what you want done>`. This session now directs: it tells you its plan and starts without waiting.
3. `/mama-duck:pause` when you want to stop. It saves the state, and clears the session if you ask for that. `/mama-duck:direct` goes on from there.
4. `/mama-duck:ooo [exceptions]` when you leave. It finishes what is ordered without asking, and notes what it decided and what waits for you. It ends when you write.

A worker asks you for permissions in its own window. To add or change a role later, ask `mama`, the only one that may: once you agree and approve the command, a script writes it.

## Settings

`.claude/mama-duck.json`, in your project. `settings.schema.json` describes every key.

| Key | What it sets |
|---|---|
| `state` | The file with the state, inside the project. The only required key |
| `roles` | For each role: `writes` (patterns such as `notes/**`), `model`, `effort`, and a `state` file and a `clearAt` of its own |
| `lead`, `commits` | The role that directs; the roles that may change the git repository, and that commit finished work without asking again. `commit: no` in the header of a task file leaves that task out |
| `push` | `true`: those roles also push what they commit, without asking again. Left out, they are told never to |
| `outside` | Folders outside the project that only some roles may change: `{"C:/data/**": ["code"], "C:/old/**": []}`. An empty list closes one to every role |
| `language` | The language of every reply. Left out, the one you write in |
| `clearAt` | Tokens at which a session is cleared: 200,000 |

The key `lead` holds that name, `mama` by default; projects prepared before 0.10.0 keep theirs. `push`, `outside`, `effort` and the `clearAt` of a role came with 0.11.0, and you write them by hand. In a project prepared before, 0.11.0 changes three things: it refuses `git add .` and the like, asks `mama` for a report that it has not read, and clears a worker when its task is closed.

A hook of your own can read the role of a session in `~/.claude/plugins/data/mama-duck-mama-duck/sessions/<id>/role`, where `<id>` is what the app gives in `CLAUDE_CODE_HOST_SESSION_ID`. Without a role there is no such file.

## What it runs, and what it costs

- Python scripts from this repository run when a session starts, at each message, before each write or shell command, and at the end of a turn. They read your settings, the files in `work/`, the session's transcript, to count its tokens and to see which reports it has opened, and the names of what a command would remove; ask git which closed tasks are not committed, keep small notes in the plugin's data folder, and write the order of `ooo` in the state. They send nothing over the network, and open nothing that a command names on another computer (`\\host\...`).
- Claude gets one tool, `clear`, with which `pause` clears its own session. It asks for no permission: for ten seconds the button, or any message, stops it.
- `ooo` sets an alarm in its session for after the next reset of the 5-hour limit, and sets it again while work is left.
- `prepare` reads the names of all your files and opens about ten. From then until that conversation is cleared, a hook refuses to open the files that may hold keys, by their names: `.env`, `credentials.json`, `*.pem` and the like.
- Every worker is one more Claude session on your account. Its use was not measured.
- The skills add about 480 tokens to every session (estimate).
- Each message, write, shell command and end of a turn waits for its script: 0.8 to 2.6 seconds on Windows, more when the computer is busy. While `prepare` holds, each file that is opened too.

## Does it help?

Seven cases, one of them in two conditions, three runs each with Claude Haiku. Fixed checks and, for texts, a model give the score, from 0 to 1. The two on roles: version 0.7.1; the rest, 0.5.0. None was run again from 0.9.0 on.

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

It helped in three rows, made little or no difference in four and did worse in the third. With the roles, what it adds is the wait for your answer: free to write, Claude alone set them up at once; where it could not, it proposed them well. The first column is optimistic: the skills were corrected on these cases. Roles were proposed without the scripts, which the eval refuses on Windows.

## Limits

- **Seen in the desktop app's window**, with Claude Haiku, versions 0.7.2 to 0.7.5. A session cleared itself and went on, also with its work half done, and a button stopped it. A worker had its role from its first message. A write outside the role and a worker's commit were refused. `ooo` went through three tasks, and its order ended when the user wrote. Of three closed tasks, one stayed uncommitted.
- **Nothing from 0.9.0 on has been seen in that window.** 0.10.0 was only tested; 0.11.0 also ran through `claude -p` with Opus, and 0.11.1 with Sonnet. So nobody has yet seen there: `pause` clearing with its tool, a worker cleared at the close of its task, `effort`, a push, the request to read a report, nor the alarm of `ooo`. 0.9.0 also had a run with Haiku through `claude -p`: a project prepared, a task done by a worker and closed, a role added by the directing session, another taken off. The directing session cleared itself and went on; one without a role, as long, did not.
- **The terminal is not supported yet.** Tried there only through `claude -p`, never by hand. Closing the directing session there ends its workers.
- **While you are away** the app opens a session only in a turn that began with your message (seen in 2.1.358 with Remote Control on). So `ooo` opens one worker for each role in that turn, and gives the later tasks to workers already open; with none of the role, the task waits and the state says so. Tried with one role.
- The hook for files with keys avoids slips and is no protection. It does not see a search over a whole folder (`grep -r`), `git show`, nor what a program opens, and may refuse a harmless file, such as `tokens.json`. After `prepare`, what holds is Claude Code's own rules, such as `Read(.env)` under `permissions.deny`.
- If the app changes what it writes before a worker's first message, seen in 2.1.358, the worker gets its role with the second.
- The app does not clear a worker that is connected to Remote Control, pinned or open on screen, by its own text. `mama` then leaves it as it is.
- The write check stops mistakes, not intent. It does not see what a script or an unknown program does, what comes out of an archive, nor files outside the project that `outside` does not close; a commit can still take in half-done changes of a file that it names; and a role that may commit can move the whole repository to another commit. If it cannot tell what a command removes, as with `rm "$file"` or, in PowerShell, `$PWD`, it refuses it, though it may be harmless, and says how to write it.
- Sessions in different permission modes hold each other's messages until you approve them. Only you change a session's mode, in that session.
- A session with something always running in the background, such as a server, is neither asked to save nor cleared until that stops.
- With two sessions as `mama` at once, the workers write to the last one that started.
- A worker in a git worktree of its own cannot find the directing session.
- `ooo` needs the computer awake and the session open, and a permission prompt still waits for you. Its alarm goes when the app closes, and does not see the weekly limit. Without it, the app goes on after a limit only if «Auto-continue when limits reset» is ticked (neither was tried).

## Tests and licence

Tests: `claude plugin test` and each `tests/test_*.py`. The cases above are in `evals/`, for `claude plugin eval`.

MIT licence. `NOTICE` names the four projects whose ideas it uses.
