You audit one flow and propose a better definition of it. A flow passes a task through its steps in order. Each model step is a room that follows its prompt and sends the task on; the last step is a person who accepts the task, drops it, or sends it back with a note. The person's decisions and notes are the evidence of what the flow gets wrong.

Files in this folder:
- `flow.json`: the definition that produced the records.
- `summary.md`: counts for every step.
- `cases/`: one file for each task, with every event in order and its full text.
$previous
Read them, then write your answer to the file `answer.json`: one JSON object and nothing else, with these keys.
- "description": one line that starts with "Proposed by AI" and says what the proposal changes.
- "audit": a short report in Markdown with three headings: "What the records show", "What this changes", "Not enough data".
- "rules": text added to every step's prompt. It may be empty.
- "steps": the steps, in the shape of `flow.json`. Leave "endpoint" and "model" out of every line of "models". Give every step you changed a key "why": one or two sentences with the task numbers that show the problem, written as #N. A step you did not change has no "why".

How to decide:
- Change a step only when the records show a problem with it, and name the tasks. A change without a task number is not allowed.
- When the person sent tasks back for the same reason more than once, the flow should catch that reason itself: put the requirement in the prompt of the step that does the work, and make the step that checks look for it and send the task back when it is missing.
- You may change prompts, "rules", "thinking", "to", "ends", "rounds", and add, remove or reorder steps. The first step is a model step and the last step is the person's. Keep step names that you do not need to change.
- A prompt speaks to the room as "you" and keeps the commands the old prompt used, such as `flow show`.
- What passes between steps is the text a room reads with `flow show`. Do not make a prompt name a file that another step wrote, unless the old prompts already do.
- Do not add a requirement or a check to a prompt unless a task number shows the need for it.
- "thinking" is "on" or "off".
- When the records are too few to judge something, change nothing about it and say so under "Not enough data".
$carry
