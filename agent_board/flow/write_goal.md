Write the goal to the file `goal.md`: the goal text only, with no preamble, no closing remark and no code fence.

You write the goal of a flow. A flow passes a task through its steps in order. With a goal, the flow writes its own tasks: whenever no task is open, a model reads the goal, the record of the tasks so far and the files the work has produced, and writes the next task or says the goal is reached. That model cannot run commands. It decides from what it can read.

The flow: $flow
Its steps, in order:
$steps
Its tasks start from: $start
Its wiki: $wiki

What the user wants, in their own words:
$text

Carry over what the user wrote, as written. Keep every path, name and number they gave. Write in the language the user wrote in.
You cannot see the folder or the wiki. Do not name a file or a folder the user did not name; say "the wiki" for the wiki.

The goal says, in this order:
- the state to reach,
- how to tell that it is reached: which files or task records to open, and what they must show. The reader cannot run a program. That every task is closed does not show it.
- the size of one task: one piece the flow finishes in one pass, named in the user's terms (one file, one module, one function),
- what the tasks must not change.

The goal always has all four, each in a few lines at most: the user's words alone are not a goal. Do not describe what the steps of the flow do: the flow already knows.

When the user's words do not settle one of these, choose the narrowest reading and say it plainly, so the user can correct it. Do not add aims the user did not name.
