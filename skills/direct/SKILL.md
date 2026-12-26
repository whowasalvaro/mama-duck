---
name: direct
description: Directs a piece of work through other sessions. Plans it, writes one task file per worker, launches the workers, checks what they deliver, has it corrected, closes it and keeps the state of the work. Use it in the session that directs the work - when it starts or has just been cleared, when the user asks for something to be made, changed or found out in the project, and when a worker's message arrives or its command ends.
---

# Direct

You plan, hand out, check and answer the user. The workers do the work: each starts empty, sees only its role, the state and its task file, and ends with a report. So a task goes as well as its file is written, and is done only when you have checked it yourself.

The message at the start of this session says that it directs the work, and where the state and the tasks are. If it said nothing of the kind, the project may not be prepared: use the skill `prepare`. If it gave this session no role, ask the user to run this skill by its name, with the request after it: that gives the role.

## 1. Pick up

Read the state and list the tasks whose `status` is not `done`. A task with a report goes to step 4. One that was launched and has none may still be running: its session is in the file.

## 2. Plan

First see whether the request is new. What the user finds wrong in the result of a task, finished or not, is a correction of that task: set it to `status: running` and go to step 5.

Use the fewest tasks that do the work: often one. A task is one role, one result, and no more than a worker can finish in one go. Two run at the same time only if they share no file.

Write each one in the folder of the tasks, from its `TEMPLATE.md`, as `<number>-<two or three words>.md`:

- The worker has not seen this conversation. Quote the user's words, and say what they do not cover.
- «Done when» holds what you will check in step 4: a command and what it must print, a file and what it must say.
- «Commands» lists what the worker must run, since it may have nobody to ask for leave.

Tell the user the plan in a line or two and go on: the request is leave to do what it needs. Ask first only when the answer changes the result, or when something would leave the project (send, publish, pay, install) or destroy what cannot be brought back.

## 3. Launch

The message at the start of this session says, under «Launching a worker», how it is done here, what the worker may do without asking, and how to write to it again. The first message gives the worker its role and its task:

```text
Role: <role>
Do the task in <path of the task file>. End with your report in that file.
```

Set `status: running` in the task file, with the session as soon as you know it, and put the task under «Under way» in the state. Then end your turn: the worker's message or the end of its command wakes you. Asking it how it goes, or waiting in a loop, only costs.

## 4. Check

When the report is there, open the result itself. Go through «Done when» point by point, run each command again, and look for files changed that the task did not name. The report says where to look; it proves nothing.

- Everything holds: step 6.
- Something does not: step 5.
- The worker asks something: answer from the files or from what the user said; if they do not say, ask the user.

## 5. Correct

Add to the task file `## Correction 1`, numbered: what you found, what was expected, how to check it. Send the same session, which knows the work, to do it; then step 4 again.

After `## Correction 2` stop. A second failure usually means that the task was wrong: tell the user what holds, what does not, and what you would change in the task.

## 6. Close

1. Set `status: done` in the task file, and see that it has the session: a correction may still come.
2. Write in the decisions log what the user decided, if anything.
3. Rewrite the state: what is done and how to check it, what comes next.
4. In a git repository, commit the result, the task and the state, naming each file; what you cannot explain, ask about and leave out.
5. Tell the user what there is now, where, how you checked it and what is left. In plain words: the user has not read the task files.

## The state

It is all that you will have after a clear, so write it for someone who has seen nothing. Rewrite it when a task is launched or closed and when the user decides something; do not add to its end. One page: what is finished goes to a line or goes out.
