---
name: ooo
description: The user leaves, and the work already ordered is finished without them, over clears and usage limits, until they write again.
argument-hint: "[exceptions, or more work]"
disable-model-invocation: true
---

# Finish the work while the user is away

1. **Is the order in force?** A message of this plugin, beside the user's, says that it is now in the state. If there is none, do nothing that follows: either the project has no settings file and must be prepared first (skill `prepare`), or this session has another role and the order belongs in the one that directs. Say which, and end the turn.

2. **Put in the state all that was ordered.** After a clear only files are left. What the user asked for, here or with this command, and has no task file yet goes under «Next», in their words. Add nothing of your own.

3. **Tell them**, in three lines at most, what you will go through and what will be waiting for them. Ask nothing and wait for nothing.

4. **Work.** Load the skill `direct` and go on from its step 1. The section «The user is away» of the state says what changes in it.

   **Before this turn ends, in the desktop app, open every worker that the order needs, to its last task.** This turn began with the user's message; the next ones will not, and in them no session is to be opened. Start one for each role that has none open, however many tasks it has. Give it its first task or, if that must wait for another, this message:

   ```text
   Role: <role>
   No task yet. End your turn: a message will bring it.
   ```

   Write the id of each in the state, with its role: after a clear you will need them. Then set the alarm that the section «The user is away» asks for.

5. **When nothing ordered can go on**, save the state (skill `pause`, steps 2 to 4) and end with a few lines: what is done and how you checked it, what you decided for them, what waits.
