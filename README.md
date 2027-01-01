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
- **Several of one role at once,** if their tasks share no file. Each is called by what it does, `data: viewer` and `data: charts`; when you archive or delete the others, the one left is `data` again. If the role has a state file of its own, `work/state_data.md`, the first keeps it and each one more has another, `work/state_data-charts.md`; the one left goes on from that of the role, with what the others left at its end. If you want one session for each role, tell `mama`: the other tasks then wait in line.
- **Limits.** A role writes, removes and moves files only where you let it, and only the roles that you name change the git repository. In a commit each file is named: no `git add .`, since the sessions share one folder. Folders outside the project can be closed too. A session without a role has no limits.
- **Clearing.** When a session whose role may write the state, as `mama` does, or has one of its own grows long, it is asked to save it. Once saved, it is cleared and goes on by itself from that file or, if the file says that you have paused the work, waits until you write. It is asked for another save first if it did much after the last one, if something else has changed the file since, if you wrote, answered a question of its or stopped it, or if Claude Code summarized the conversation. If the plugin cannot clear it, it is asked once, and tells you to type `/clear`. For ten seconds a message of yours stops the clearing, and so does a button, until you write again; the message of a worker only puts it off. A session without a role is cleared only if your project has no roles. A worker without a state of its own is cleared when its task is closed.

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

A session that was open goes on with the version it had, or without the plugin if it had none, also after `/clear`, until you type `/reload-plugins` in it. A worker that `mama` clears at the close of its task starts anew, with the new version. From the phone that command does nothing in a session of the app, says Anthropic; and once, at the computer, it left the old version in place: then quit the app and open it again (not tried).

To remove it (your settings file and `work/` stay):

```bash
claude plugin uninstall mama-duck@mama-duck --scope local
claude plugin marketplace remove mama-duck
```

If something fails, report it in the [issues](https://github.com/whowasalvaro/mama-duck/issues).

## First use

Open a new session in your project's folder and type:

1. `/mama-duck:nest`. It proposes the roles, or first asks what the project is for. Accept, drop, add or rename them in one answer. `mama` will commit each finished task without asking you again, unless you say no. Then, once you approve its script, it adds the settings file and a folder, `work/`, for state, decisions, rules, roles and tasks. Your files stay as they are.
2. `/mama-duck:mama <what you want done>`. This session now directs: it tells you its plan and starts without waiting.
3. `/mama-duck:migrate` when you stop for the day or change account. Each worker still at work is asked to write down where it is and, if it has not ended after five minutes, is stopped. Then the state is saved, with a section «Paused», committed, and pushed if you let it; the workers are cleared and, last, this session. None is archived, and you are told which one the app did not let it clear. `/mama-duck:mama` goes on from there, also from a new session in another account.

   For one session alone, say it: «save and clear this session». It touches no other.
4. `/mama-duck:nap [exceptions]` when you leave. It finishes what is ordered without asking, and notes what it decided and what waits for you. It ends when you write.

A worker asks you for permissions in its own window. To add or change a role later, ask `mama`, the only one that may: once you agree and approve the command, a script writes it.

**From 0.12.0 or before:** four commands have a new name, and the old ones do nothing. `direct` is now `mama`; `prepare`, `nest`; `ooo`, `nap`; and `pause`, `migrate`, which stops and clears every session. In a project already prepared, change `direct` to `mama` in `work/roles/mama.md`, the instructions of the role that directs. Below, earlier versions are told with the new names.

## Settings

`.claude/mama-duck.json`, in your project. `settings.schema.json` describes every key.

| Key | What it sets |
|---|---|
| `state` | The file with the state, inside the project. The only required key |
| `roles` | For each role: `writes` (patterns such as `notes/**`), `model`, `effort`, and a `state` file and a `clearAt` of its own |
| `lead`, `commits` | The role that directs; the roles that may change the git repository, and that commit finished work without asking again. `commit: no` in the header of a task file leaves that task out |
| `push` | `true`: those roles also push what they commit, without asking again. Left out, they are told never to |
| `outside` | Folders outside the project that only some roles may change: `{"C:/data/**": ["code"], "C:/old/**": []}`. An empty list closes one to every role |
| `parallel` | `false`: one session for each role, and its other tasks wait in line. Left out, several may work at once |
| `language` | The language of every reply. Left out, the one you write in |
| `clearAt` | Tokens at which a session is cleared: 200,000 |

The key `lead` holds that name, `mama` by default; projects prepared before 0.10.0 keep theirs. `push`, `outside`, `effort` and the `clearAt` of a role came with 0.11.0, and you write them by hand; `parallel`, with 0.15.0, and `mama` writes it if you ask. In a project prepared before, 0.11.0 changes three things: it refuses `git add .` and the like, asks `mama` for a report that it has not read, and clears a worker when its task is closed.

A hook of your own can read the role of a session in `~/.claude/plugins/data/mama-duck-mama-duck/sessions/<id>/role`, where `<id>` is what the app gives in `CLAUDE_CODE_HOST_SESSION_ID`. Without a role there is no such file.

## What it runs, and what it costs

- Python scripts from this repository run when a session starts, at each message, before each write or shell command, and at the end of a turn. They read your settings, the files in `work/`, the session's transcript, to count its tokens and to see which reports it has opened, and the names of what a command would remove; ask git which closed tasks are not committed, keep small notes in the plugin's data folder, and write the order of `nap` in the state. They send nothing over the network, and open nothing that a command names on another computer (`\\host\...`).
- Claude gets one tool, `clear`, with which `migrate` clears its own session. It asks for no permission: for ten seconds the button, or a message of yours, stops it.
- `migrate`, in the session that directs, writes to the workers that are at work or have a task unfinished, stops one that has not ended after five minutes, and clears them all. By the app's own text, it asks you to approve each clear, but in the mode that skips permissions or, sometimes, in auto.
- `nap` sets an alarm in its session for after the next reset of the 5-hour limit, and sets it again while work is left.
- `nest` reads the names of all your files and opens about ten. From then until that conversation is cleared, a hook refuses to open the files that may hold keys, by their names: `.env`, `credentials.json`, `*.pem` and the like.
- Every worker is one more Claude session on your account. Its use was not measured.
- The skills add about 490 tokens to every session (estimate).
- Each message, write, shell command and end of a turn waits for its script: 0.8 to 2.6 seconds on Windows, more when the computer is busy. While `nest` holds, each file that is opened too.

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

- **Seen in the desktop app's window.** With Claude Haiku, 0.7.2 to 0.7.5: a session cleared itself and went on, also with its work half done, and a button stopped it; a worker had its role from its first message; a write outside the role and a worker's commit were refused; `nap` went through three tasks, and its order ended when the user wrote; of three closed tasks, one stayed uncommitted. With Claude Sonnet, 0.11.0, in a large project: two workers were started in one turn, checked, committed by `mama` and cleared by the app at the close, and one took a correction after that; `nap` set its alarm, and its order held over two clears; `migrate` cleared the session with its tool. Two faults seen there are mended: the state came cut with the order of `nap` (0.11.1 and, with long instructions of `mama`, 0.15.0), and the late note of a worker had a state just saved asked for again (0.11.2).
- **Not seen there yet:** `migrate` over all the sessions (0.13.0), which ran ten times through `claude -p` with Sonnet, with stand-ins for the workers and for the tools of the app that list, stop and clear them. Before its last wording, one run in ten cleared the workers and not itself. Nor 0.11.1 and 0.11.2, which ran through `claude -p` with Sonnet, in a copy of that project (which saves count before a clear, in a small one, and part of it only in tests, with an engine that is not the real one); a worker with a model and `effort` of its own; a push; the request to read a report; the alarm of `nap` going off. Through `claude -p`, 0.9.0 also had a run with Haiku: a project prepared, a role added by the directing session, another taken off; a long session without a role was not cleared. Once, in 0.11.2, `migrate` saved the state, said that it was clearing the session and did not; its text was mended, and it cleared the four times after. If it does not, type `/clear`.
- **The app gives a worker no model or effort above those of the session that starts it** (its own words, 2.1.358). Run `mama` with the highest that your roles name.
- **The terminal is not supported yet.** Tried there only through `claude -p`, never by hand. Closing the directing session there ends its workers.
- **While you are away** the app opens a session only in a turn that began with your message (seen in 2.1.358 with Remote Control on). So `nap` opens one worker for each role in that turn, and gives the later tasks to workers already open; with none of the role, the task waits and the state says so. Tried with one role.
- The hook for files with keys avoids slips and is no protection. It does not see a search over a whole folder (`grep -r`), `git show`, nor what a program opens, and may refuse a harmless file, such as `tokens.json`. After `nest`, what holds is Claude Code's own rules, such as `Read(.env)` under `permissions.deny`.
- If the app changes what it writes before a worker's first message, seen in 2.1.358, the worker gets its role with the second.
- The app does not clear a worker that is connected to Remote Control, pinned or open on screen, by its own text. `mama` then leaves it as it is.
- The write check stops mistakes, not intent. It does not see what a script or an unknown program does, what comes out of an archive, nor files outside the project that `outside` does not close; a commit can still take in half-done changes of a file that it names; and a role that may commit can move the whole repository to another commit. If it cannot tell what a command removes, as with `rm "$file"` or, in PowerShell, `$PWD`, it refuses it, though it may be harmless, and says how to write it.
- Sessions in different permission modes hold each other's messages until you approve them. Only you change a session's mode, in that session.
- Whether the work is paused is what the state says, and Claude writes it there. If the section «Paused» is missing after you stopped, a long session goes on with the next step once cleared; if it is still there after you gave work, it waits. In nineteen runs of 0.11.2 through `claude -p`, with Sonnet, it was right each time, and in all those of 0.13.0; it was not seen in the app's window.
- Once, in the app's window (0.13.0), a session over its limit was never cleared, and was asked to save after every turn; the cause was not found. Since 0.13.1 it is asked once, and you type `/clear`: so far seen only in tests.
- A session with something always running in the background, such as a server, is neither asked to save nor cleared until that stops.
- Before a clear, it sees what you say in a message, in Claude's questions, in a plan, in the form of an MCP server (not tried) and when you refuse a permission with words. It does not see what you answer in a card of the app, such as «New session» or «Do it here», nor words added to a permission that you give: tell Claude, if they matter after the clear.
- The desktop app sends some messages in your name. They are known by their tags or, when it goes on by itself, by their words, in its version 20.3155.2, and so is what it puts before your own. A tag that is not known counts as perhaps yours: the state is saved once more, and Claude judges whether the order of `nap` ends.
- If the hook of a message does not run, as when the computer is too busy, the order of `nap` stays in the state until your next message.
- One more session of a role gets a state of its own by its first message, `Role: data: charts`, and not by its title, where Claude or the app may have written something; only a name that `mama` gives it later moves that state. If you open one by hand, begin so, or it saves in the state of `data`. In the terminal a clear loses it, and no session is renamed.
- Nobody tells `mama` that you archived or deleted a session: it sees that when it next picks up, launches or closes, and then gives the one left its name and joins the states. A name that you change by hand changes no state. If a title is one that you wrote, the app asks you before `mama` changes it (its own words, 2.1.358).
- With two sessions as `mama` at once, the workers write to the last one that started.
- With two projects open, each with its `mama`, a worker is told the address of its own, and to write to nobody by the name. If it does it all the same, its message may reach that of the other (seen once, before 0.15.0).
- A worker in a git worktree of its own cannot find the directing session.
- `nap` needs the computer awake and the session open, and a permission prompt still waits for you. Its alarm goes when the app closes, and does not see the weekly limit. Without it, the app goes on after a limit only if «Auto-continue when limits reset» is ticked (neither was seen going on after a limit).

## Tests and licence

Tests: `claude plugin test`, each `tests/test_*.py` and, with Node 22.7 or later, `node tests/together.test.mjs`. The cases above are in `evals/`, for `claude plugin eval`.

MIT licence. `NOTICE` names the four projects whose ideas it uses.
