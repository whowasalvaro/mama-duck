---
name: pause
description: Pauses the work safely - saves the state so that a session that has seen nothing can go on from it, then stops or clears. Use it when the user wants to stop for now, end the day, clear or restart the session, or asks whether everything is saved ("pause", "let's leave it here", "save and clear", "we go on tomorrow").
---

# Pause

A session that is cleared or closed keeps only what is in the files. This skill makes sure that nothing else was worth keeping.

1. **What is running.** List the tasks that are not `done`. One with a report that nobody has checked: check it now if it is quick, or write in the state that it waits for that. One still running may go on; its file and the state must say in which session. In the terminal a worker that you started ends with this session: tell the user, and let them choose to wait or to stop it.

2. **Save the state.** Rewrite the state file under its own headings, for a reader who has not seen this conversation:
   - what is done, with the file or the command that shows it;
   - what is under way, and in which session;
   - the next step, precise enough to be started without asking;
   - what the user decided or still has to answer;
   - what was tried and did not work, so that nobody tries it again.

   What the user decided goes in the decisions log as well.

   **Say that it is paused**, also if the user asks to clear the session: put this section before the first one, with its heading as it is here, whatever the language:

   ```markdown
   ## Paused

   Since <date and time>, until the user gives work. Waits for them: <what they have to answer or do, or nothing>. Whoever saves this file once they have given work writes that work under what comes next and takes this section out.
   ```

   Without it a session that is cleared, now or later, goes on by itself with the next step. So leave it out, and take out one that is there, only if they say that the work is to go on after the save («save everything, then go on with the rest»). If it was not the user who asked for this save, but `ooo` or the message of a hook, add none.

3. **Test it.** Read the file again as that reader would. Every name in it must be found in the project or explained there. Mend what is missing.

4. **Commit**, if this session may and the project is a git repository: the files of the state and of the tasks, named one by one. Leave what is half made uncommitted, and say so in the state.

5. **Stop or clear**, as the user asked:
   - **Stop:** say in two lines where the work stands and what comes next, and end the turn. If this session is long it is then cleared by itself. A new session with the same role goes on from there.
   - **Clear:** call the tool `clear` of this plugin (if it is not loaded, look for it with `ToolSearch`). Nothing is cleared without that call, so write to the user only once it has answered: that the state is saved, and what waits for them. Some seconds after the turn ends the session is cleared, gets its role and the state again, and waits for the user; without the section «Paused» it goes on by itself. If the user writes before that, it is not cleared: save what they said and, only if they still want it, call the tool again. If the tool refuses, do what it says; if there is no such tool, ask the user to type `/clear`.
   - **Go on,** once it is saved: do so.
   - **Not said:** stop, and mention that it can also be cleared.
