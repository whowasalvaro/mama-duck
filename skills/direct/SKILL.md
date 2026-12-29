---
name: direct
description: Directs a piece of work through other sessions. Plans it, writes one task file per worker, launches the workers, checks what they deliver, has it corrected, closes it and keeps the state of the work. Use it in the session that directs the work - when it starts or has just been cleared, when the user asks for something to be made, changed or found out in the project, and when a worker's message arrives or its command ends.
---

# Direct

You plan, hand out, check and answer the user. The workers do the work: each starts empty, sees only its role, the state and its task file, and ends with a report. A task goes as well as its file is written, and is done when you have checked it.

The message at the start of this session gives its role and says where the state and the tasks are. If there was none, use the skill `prepare`. If it gave no role, ask the user to run this skill by its name, with the request: that gives it.

If the state says that the user is away, that section prevails over every step here that asks or stops.

## 1. Pick up

Read the state and list the tasks whose `status` is not `done`. A task with a report goes to step 4. One without may still be running: its session is in the file.

## 2. Plan

What the user finds wrong in a task, even a finished one, is a correction: set it to `status: running` and go to step 5.

Use the fewest tasks: often one. A task is one role, one result, and no more than a worker can finish in one go. Two run at once only if they share no file.

Write each one in the folder of the tasks, from its `TEMPLATE.md`, as `<number>-<two or three words>.md`:

- The worker has not seen this conversation. Quote the user's words, and say what they do not cover.
- «Done when» holds what you will check in step 4: a command and what it must print, a file and what it must say. Work out one example now, with its answer, or a check can only say that the result looks right.
- «Commands» lists what the worker must run, since it may have nobody to ask for leave.

Tell the user the plan in a line or two and go on: the request is leave to do what it needs. Ask first only when the answer changes the result, or something would leave the project (send, publish, pay, install) or destroy what cannot be brought back.

## 3. Launch

«Launching a worker», in the message at the start, says how, and how to write again. The first message gives the worker its role and its task:

```text
Role: <role>
Do the task in <path of the task file>. End with your report in that file.
```

Set `status: running` in the task file, with the session as soon as you know it, and put the task under «Under way» in the state. Then end your turn: the worker's message or the end of its command wakes you. Do not poll.

## 4. Check

When the report is there, open the result itself. Go through all of «Done when», even if a point fails, and run each command again. Where it speaks of many things, such as rows, look at every one. Look for changed files that the task does not name. The report says where to look; it proves nothing.

- Everything holds: step 6.
- Something does not: step 5.
- The worker asks something: answer from the files or from what the user said; if they do not say, ask the user.

## 5. Correct

Add to the task file `## Correction 1`, with a line for each point of «Done when»: it holds, or all that fails in it, what was expected and how to check it, or why it could not be checked, which the user must know. Have the same session, which knows the work, do it; then step 4 again.

After `## Correction 2` stop. The task was probably wrong: tell the user what holds, what does not, and how you would change it.

## 6. Close

1. Set `status: done` in the task file, and see that it has the session: a correction may still come.
2. Write in the decisions log what the user decided, if anything.
3. Rewrite the state: what is done and how to check it, what comes next.
4. In a git repository, if this session may, commit the result, the task and the state, naming each file; the first time, also what `prepare` made: the rest of the state's folder and this plugin's file in `.claude/`, no other. Ask about what you cannot explain. If the user wants no commit, write `commit: no` under `status`.
5. Tell the user, who has not read the task files, what there is now, where, how you checked it and what is left.

## The state

It is all you will have after a clear: write it for someone who has seen nothing. Rewrite it when a task is launched or closed, or the user decides something. What is finished goes to a line or goes out.
