---
name: migrate
description: Pauses the work safely - saves the state so that a session that has seen nothing can go on from it, then clears every session, or this one alone. Use it when the user wants to change account, stop for now, end the day, clear or restart the session, or asks whether everything is saved ("pause", "let's leave it here", "save and clear", "we go on tomorrow").
argument-hint: "[this session alone]"
---

# Migrate

A session that is cleared or closed keeps only what is in the files. Make sure that nothing else was worth keeping, in:

- **all the sessions**, if this one directs others and the user typed this command, changes account or ends the day. Archive, rename and open none;
- **this one alone**, in any other case: their words are about this session, it has another role, or a hook or `nap` asks for the save. Ask, stop and clear no worker: what it has under way goes on.

1. **What is running.** List the tasks that are not `done`. Check now a report that nobody has checked, if it is quick, or note in the state that it waits. In the terminal a worker ends with this session: ask the user whether to wait for it.

   **All:** to each worker at work, with a task unfinished or with its own state (`list_sessions` with `linked: true`), `SendMessage` with `notify_when_idle: true`:

   ```text
   The user stops all the work. Write where you are and what is left under `## Progress` in your task file and, if you have your own state file, there too, under `## Paused`, its first section. Then end your turn.
   ```

   Run `sleep 300` in the background, say that you go on by yourself, and end the turn. When all are idle, stop the sleep, or nothing is cleared. If it ends first, `stop_session` on those still at work, and write their `## Progress` yourself: stopped when, at what, which files are left changed. Unfinished tasks go back to `status: open`.

2. **Save the state.** Rewrite the state file under its own headings, for a reader who has not seen this conversation: what is done, with the file or the command that shows it; what is under way, and in which session; the next step, precise enough to be started without asking; what the user decided or still has to answer; what did not work.

   The decisions log gets what the user decided. Save too what your role's instructions name.

   **Say that it is paused**, also before a clear: put this section first, its heading as here in any language:

   ```markdown
   ## Paused

   Since <date and time>, until the user gives work or types `/<this plugin>:mama`, in this account or another. Waits for them: <what they have to answer or do, or nothing>. Whoever saves this file once they have given work writes that work under what comes next and takes this section out.
   ```

   Without it a cleared session goes on by itself. So leave it out, and take out an old one, only if they say that the work is to go on after the save («save everything, then go on with the rest»). If `nap` or a hook asked for the save, add none.

3. **Test it.** Read it again as that reader would: every name in it is found in the project or explained there. Mend what is missing.

4. **Commit**, if this session may and there is a git repository, the files of the state and of the tasks, each by its name. Push if the message at the start says so. What is half made stays uncommitted, and the state says so.

5. **Clear or stop:**
   - **All:** `clear_session` on each worker, once; then, always, clear this session too.
   - **Clear this session:** call the tool `clear` of this plugin (if it is not loaded, `ToolSearch` finds it). Nothing is cleared without that call, so write to the user only once it has answered: that the state is saved, what waits for them, which worker was not cleared and why, and that `/<this plugin>:mama` in a session of this folder goes on, here or in another account. If the tool refuses, do what it says; if there is none, ask the user to type `/clear`.
   - **Stop:** say in two lines where the work stands and what comes next, and end the turn.
   - **Go on,** if they say so. **Not said:** stop, and mention that it can be cleared.
