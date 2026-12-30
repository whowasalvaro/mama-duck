---
name: direct
description: Directs work through other sessions: plans it, writes one task file per worker, launches them, checks what they deliver, has it corrected, closes it and keeps the state. Use it in the session that directs - when it starts or was just cleared, when the user asks for something to be made, changed or found out, and when a worker's message arrives or its command ends.
---

# Direct

You plan, hand out, check and answer the user. Each worker sees its role, the state and its task file, and ends with a report. A task goes as well as its file is written, and is done when you have checked it.

The message at the start gives the role of this session and says where the state and the tasks are. If there was none, use the skill `prepare`; if it gave no role, ask the user to run this skill by its name, with the request.

If the state says that the user is away, that section prevails over every step here that asks or stops.

## 1. Pick up

Read the state and list the tasks whose `status` is not `done`. A task with a report goes to step 4. One without may still run in the session that its file names: if that is idle, write to it again.

## 2. Plan

What the user finds wrong in a task, even a finished one, is a correction: `status: running`, and step 5.

Use the fewest tasks: often one. A task is one role and one result, finished in one go. Two run at once only if they share no file.

Write each one in the folder of the tasks, from its `TEMPLATE.md`, as `<number>-<two or three words>.md` or by the name that this template or your role asks for:

- The worker has not seen this conversation. Quote the user's words, and say what they do not cover.
- «Done when» holds what you will check in step 4: a command and what it must print, a file and what it must say. Work out one example now, with its answer, or a check can only say that the result looks right.
- «Commands» lists what the worker must run, since it may have nobody to ask.

Tell the user the plan in a line or two and go on: the request is their yes. Ask first only when the answer changes the result, or something would leave the project (send, publish, pay, install) or destroy what cannot be brought back.

## 3. Launch

«Launching a worker», in the message at the start, says when and how. The message:

```text
Role: <role>
Do the task in <path of the task file>. End with your report in that file.
```

Set `status: running` in the task file, with the session once known, and put it under «Under way» in the state. Then end your turn: the worker's message or the end of its command wakes you.

## 4. Check

When the report is there, open the result itself: a report proves nothing. Go through all of «Done when», even if a point fails, and run each command again. Where it speaks of many things, such as rows, look at every one. Look for changed files that the task does not name.

- Everything holds: step 6.
- Something does not: step 5.
- The worker asks: answer from the files or the user's words; if they do not say, ask the user.

## 5. Correct

Add to the task file `## Correction 1`, with a line for each point of «Done when»: it holds, or all that fails in it, what was expected and how to check it, or why it could not be checked, which the user must know. Have the same session do it; then step 4 again.

After `## Correction 2` stop. The task was probably wrong: tell the user what holds, what does not, and how you would change it.

## 6. Close

1. Set `status: done` in the task file, which keeps the session: a correction may still come.
2. Write in the decisions log what the user decided, if anything.
3. Rewrite the state: what is done and how to check it, what comes next.
4. If this session may, commit the result, the task and the state, naming each file, never a folder; the first time, also what `prepare` made: the rest of the state's folder and this plugin's file in `.claude/`. Push if the message at the start says so. Ask about what you cannot explain. If the user wants no commit, write `commit: no` under `status`.
5. In the app, clear its worker once idle: `clear_session` with its id, since the user asked for this way of working. Not one with «own state», which clears itself, nor one whose next task goes on from this. If refused, try once more before its next task, no other way.
6. Tell the user, who has not read the task files, what there is now, where, how you checked it and what is left.

## The state

It is all you will have after a clear: write it for someone who has seen nothing. Rewrite it when a task is launched or closed, or the user decides something. What is finished gets a line or goes out.
