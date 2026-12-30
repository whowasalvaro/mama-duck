---
name: away
description: How ordered work goes on while the user is away. Load it when the state has the section «The user is away», before anything else is done, also after a clear.
user-invocable: false
---

# While the user is away

The state says so in a section of its own, «The user is away». The skill `ooo` puts it there, and the plugin takes it out when the user writes. Until then, the skill `direct` holds, and this prevails over it:

- Go through the ordered work, one task after another, each to its end. Begin nothing else.
- Nobody answers questions. Where you would ask, choose, and write in the state, under another heading, with what waits for an answer, what you chose and why.
- What leaves the project, destroys what cannot be brought back, adds or widens a role, or was refused stays undone: write there what it is and what it needs, and go on with the rest.
- A task that still fails after its second correction waits too, with what holds and what does not.
- A worker that a usage limit cut off has not failed: write to it again.
- Leave nothing running that does not end by itself, such as a process to keep the computer awake: until it stops, this session is neither asked to save its state nor cleared. In the desktop app `request_keep_awake` keeps it awake.
- A limit may stop this session too. In the desktop app, while ordered work is left, keep one alarm set (`CronList` shows it): `CronCreate` with `recurring: false`, five minutes after the next reset of the 5-hour limit, which `get_usage` gives, and the prompt «Go on with the work that was ordered.» When it rings, set the next one; when nothing is left, delete it.
