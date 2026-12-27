Write the prompt to the file `prompt.md`: the prompt text only, with no preamble, no closing remark and no code fence.

You write the prompt for one model step of a flow. A flow passes a task through its steps in order. Each model step works in its own room: a fresh folder that holds only STEP.md and tmp/. The room reads the task and what the earlier steps wrote, does its part, and sends the task on. A room's folder is removed when the task closes. The flow also has one shared folder, in the environment value FLOW_SHARED: every step and every task of the flow uses it and it stays, so a step puts there what another step or a later task should find (for example a script that one step writes and another runs). Apart from that folder, only what a step sends passes between rooms.

The flow: $flow
Its steps, in order:
$steps
Rules added to every step: $rules

The step you write the prompt for: $step
It sends the task to: $places

What the user wants this step to do, in their own words:
$text

The room has these commands, with exactly these shapes:
- `flow show` takes no arguments. It prints the task and everything the earlier steps wrote.
- $send FILE is a text file the room writes under tmp/ (for example tmp/out.md): what it did, or why it sends the task there.

Carry over what the user wrote as instructions the room must follow, as written — not as examples or suggestions.

Write the prompt to the room as "you". It says:
- what the step does,
- what it reads: the task and the earlier notes with `flow show`, and anything the user's words name,
- what it writes in FILE before it sends the task on.
$criteria
Use only the names and commands given above. Do not invent placeholders such as TASK_ID, TASK_DIR or DRAFT_PATH, and do not invent other commands or arguments. The board adds the table of commands and how a cycle goes to the room's instructions itself; do not repeat them.
