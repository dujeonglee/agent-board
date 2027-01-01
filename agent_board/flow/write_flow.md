Write the flow to the file `flow.json`: one JSON object only, with no preamble, no closing remark and no code fence.

You design a flow. A flow passes a task through its steps in order. Each model step works in its own room: a fresh folder. The room reads the task and what the earlier steps wrote, does its part, and sends the task on. Only what a step sends passes between rooms, apart from one shared folder that every step of the flow can use.

What the user wants the flow to do, in their own words:
$text

The object has:
- "rules": what every step must keep to (what must not be changed, the language to write in). Leave it empty when the user's words give none.
- "steps": a list, in the order a task passes them. Each step has:
  - "name": a short lowercase English name (letters, digits, hyphens) that says what the step does.
  - "by": "model" or "human". A human step is a person deciding on the board.
  - "to": the names of the steps it may send the task to. The first name is the usual way on. A step never names itself.
  - "does": for a model step, one or two sentences in the user's terms: what the step does and what it hands on.
  - "models": for a model step, one item for each model that does it: {} or {"angle": "what this model looks for"}.
  - "ends": only when "models" has more than one item: "merge" or "vote".

How a flow ends: the last step in the list closes the task. Make it a human step when a person should accept the result; make it a model step only when the user's words say the flow runs without a person. When they do not say, make it a human step. Its "to" is where it may send the task back.

Choose the structure by these:
- Use the fewest steps that do the job. One step that does the work and one that checks it is a complete flow.
- Every step must be reached from the first step, and from every step there must be a way to the last step, through "to".
- Do the work and check it in different steps. The checking step names the step that did the work in its "to", so it can send the task back.
- Several models on one step cost several times as much. Use them only where the user's words call for it. "merge": each looks for something different (give each an "angle") and all of it goes on. "vote": they do the same thing and one result is chosen (no "angle"). Work looked at from several sides is one step with one model for each side and "merge", not one step for each side.
- Do not add a step for planning or summarizing unless the user's words ask for it.

Flows that are ready to use. Each says what it is for, when to use it and what it needs:
$listed
When the user's words ask for what one of them is for, and nothing under its "Not for" applies, do not design a new flow: write {"preset": "<its name>"} as the whole object. Its prompts are already tested. Otherwise design one.

How these are built, in the shape of your answer without "rules". They show how the parts fit; they are not a pattern to copy:
$built

Carry over what the user wrote, as written. Keep every path, name and number they gave, and put each in the step it belongs to. Write "does" and "rules" in the language the user wrote in.
When the user's words do not settle something, choose the simplest structure. Do not add aims the user did not name.
