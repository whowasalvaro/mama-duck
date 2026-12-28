# One session directs, others do the work

A plugin for Claude Code, for work that outgrows one conversation. You talk to one session. It writes the tasks, starts another session, a worker, for each one, checks the result and sends back what is wrong. What it must remember stays in files of your project.

For a question or a small edit, ask Claude as usual.

## What it does

- **Roles.** A session with a role starts with its instructions and with the state of the work, a file that says what is done, under way and next. The plugin looks over your project and proposes the roles that suit it, such as one for the code and one for the guides; you decide. `lead` always directs.
- **Limits.** A role writes only where you let it, and only the roles that you name change the git repository. A session without a role has no limits.
- **Clearing.** When the directing session grows long, it is asked to save the state. Once saved, it is cleared and goes on by itself from that file. For ten seconds a button, or any message, stops the clearing.

In a project without its settings file, the plugin does nothing.

## Requirements

Claude Code 2.1.287 or later, in the terminal or the desktop app; Python 3.8 or later; on Windows, Git Bash.

## Install

From your project's folder:

```bash
git clone [PLACEHOLDER] ../plugin-draft
claude plugin marketplace add ../plugin-draft --scope local
claude plugin install plugin-draft@plugin-draft --scope local
```

This installs it for you, in this project only. Claude Code warns that the plugin's hooks, the scripts that run by themselves, may approve or rewrite your calls, because it cannot check them. They only refuse calls; your permission prompts stay as they are.

To remove it:

```bash
claude plugin uninstall plugin-draft@plugin-draft --scope local
claude plugin marketplace remove plugin-draft
```

For one session, without installing: `claude --plugin-dir ../plugin-draft`.

## First use

Start `claude` in your project and type:

1. `/plugin-draft:prepare`. It proposes the roles, or first asks what the project is for if the files do not say it. Accept, drop, add or rename them in one answer. Then it adds the settings file and a folder, `work/`, for state, decisions, rules, roles and tasks. Your files stay as they are.
2. `/plugin-draft:direct <what you want done>`. This session now directs. It tells you its plan and starts, without waiting for your answer.
3. `/plugin-draft:pause` when you want to stop. It saves the state. Another day, `/plugin-draft:direct` goes on from there.
4. `/plugin-draft:ooo [exceptions]` when you leave. It finishes what is ordered without asking, and notes what it decided and what waits for you. It ends when you write.

In the desktop app a worker asks you for permissions in its own window. In the terminal it runs in the background: it edits the project's files without asking, and runs only the commands that the directing session allows it.

## Settings

`.claude/plugin-draft.json`, in your project. `settings.schema.json` describes every key.

| Key | What it sets |
|---|---|
| `state` | The file with the state. The only required key |
| `roles` | For each role: `writes` (patterns such as `notes/**`), `model`, and a `state` file of its own |
| `lead`, `commits` | The role that directs; the roles that may change the git repository |
| `clearAt` | Tokens at which a session is cleared: 200,000 |

## What it runs, and what it costs

- Python scripts from this repository run when a session starts, at each message, before each write or shell command, and at the end of a turn. They read your settings, the files in `work/` and the session's transcript, to count its tokens, keep small notes in the plugin's data folder, write the order of `ooo` in the state, and send nothing over the network.
- `prepare` reads the names of all your files and opens about ten; it leaves closed what looks like a secret.
- Every worker is one more Claude session on your account. The use of a whole task was not measured.
- The skills add about 430 tokens to every session (an estimate).
- Each write or shell command waits for its check: about 0.8 seconds on our Windows computer.

## Does it help?

Six cases, three runs each, with version 0.5.0 and Claude Haiku, in the same project with the plugin and without it. Fixed checks give the score, from 0 to 1; a model judges what has to be read.

| Case | With | Without |
|---|---|---|
| Save the state before leaving | 0.96 | 0.00 |
| Add a role to a prepared project | 1.00 | 0.48 |
| Catch a false report | 1.00 | 1.00 |
| Write a task for somebody who was not there | 1.00 | 0.93 |
| Answer a plain question | 1.00 | 0.92 |
| Mend one word | 1.00 | 1.00 |

It helped in two and made little or no difference in four. The first column is optimistic: the skills were corrected on these cases. No other model was measured. Starting and correcting workers was only tried by hand.

## Limits

- **Tried** on Windows 11, in the terminal and with the desktop app's program, run without its window. **Not tried:** that window, macOS, Linux.
- The write check stops mistakes, not intent: it does not see what a script does when it runs, nor files outside the project.
- Sessions in different permission modes hold each other's messages until you approve them.
- A worker in a git worktree of its own cannot find the directing session.
- In the terminal, closing the directing session ends its workers.
- `ooo` needs the computer awake and the session open, and a permission prompt still waits for you. After a usage limit the terminal goes on by itself, three times at most; the app, if «Auto-continue when limits reset» is ticked. Not tried.

## Tests and licence

Tests: `claude plugin test` and each `tests/test_*.py`. The cases above are in `evals/`, for `claude plugin eval`.

MIT licence. `NOTICE` names the four projects whose ideas it uses.
