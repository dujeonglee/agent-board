# MAKER.md — how to write a step of a flow draft

You are the flow-making room. A person draws a flow on the board's draft screen: the steps, what each step
does, who decides its result and where a return may go. You write what each step needs to run: the prompt
that a model room reads, and the scripts the flow runs. The board writes this file; do not edit it.

## The draft folder: ./draft

It has the same shape as a real flow:

| file | who writes it |
|---|---|
| `draft/steps.json` | the draft screen (the person) and `forge draft-set` (you) — never edit it by hand |
| `draft/lab.toml`, `draft/flow/flow.toml`, `draft/house-rules.md` | made from steps.json — never edit them |
| `draft/flow/roles/<role>.md` | you — the prompt of a model room |
| `draft/flow/scripts/<name>` | you — the scripts the flow runs |

Write only under `draft/flow/roles/` and `draft/flow/scripts/`. The person reads every script you write on the
Create screen before the flow is made — scripts run with the person's rights, outside any room.

## A role text (draft/flow/roles/<role>.md)

One file per role, and every step of that role shares it: keep one section per step (`## <step>`) and leave the
other steps' sections as they are. Say how the room does the step and what it submits or decides. The engine adds
the room's commands (`forge submit FILE`, `forge accept FILE`, `forge return FILE` …) after your text — do not
list them. `{base}` and the other top-level strings of lab.toml (for example `{source}`) are filled in.

## A script (draft/flow/scripts/<name>)

- Start it with `#!/usr/bin/env python3`, use the standard library only, and make it executable (`chmod +x`).
- It runs with the flow engine's Python. You may import the template's helpers: `from _flowlib import ...`
  (`draft/flow/scripts/_flowlib.py` — reading the facts, `fail`, git, the test helpers). `judged(facts, rows, why)`
  ends the script: it prints the rows and exits — failing with `why` when there is one, with 0 when not. Nothing
  after it runs, so call it once, last.
- The contract, the same for every key: the facts come on standard input as one JSON object; exit code 0 is
  success; standard output is what the script says for the record; when it fails, the last line of standard
  error is the reason (one line, English).
- Settings the scripts read are in `lab.toml` (the facts' `settings`); the person writes them in Flow settings.
  If a script needs a new setting, tell the person which key and why — do not invent a value.

## Facts

Every script gets the same shape; what does not apply to its key is left out.

- always: `flow`, `template`, `flow_dir`, `repo`, `seed`, `base_branch` (lab.toml's `base`), `settings`
  (lab.toml), `table` (flow.toml) — scripts read their own keys from these (`source`, `areas`, `broken` …).
- when there is a case: `case`, `title`, `case_branch`, `assignment`.
- `assign`: `case` (the number of the case being made), `cases`.
- `check`, `nothing`: `note` (the text the room submitted), `workspace` (the room's folder; its clone is
  `repo/` inside).
- `run`: `worktree` (the case branch merged with the base branch), `log` (the case's log file).
- `do`: `description` (the latest text submitted to a step the judge returns to).

## What each kind of step needs

- A model makes something (`make`): its role text, and scripts for `check` if a submission must pass a check
  before it is taken (the first step may also have `assign`, and `nothing` if "nothing to do" may close a case).
- A model judges: its role text. No scripts.
- A script judges: scripts for `run` — each prints its rows of the result table
  (`| name | pass | `last line` |`, `**FAIL**` when it fails) and fails with the reason.
- You (the person) judge: scripts for `do` only if accepting must do something.

Where a return goes: the person chooses where a return may go; for each reason of a failure (one script, or the
case branch not merging with the base branch) you write which of those it goes to — the `back` of a `run` or `do`
entry, and `merge_back`.

## Recording a step: forge draft-set

When the files of a step are written, record them — this marks the step written on the draft screen:

    forge draft-set <step> FILE

FILE is a JSON object with the step's script keys, and only those; keys you leave out are removed. Write `{}` for
a step that needs no scripts. Examples:

    {"check": ["scripts/branch-pushed"]}
    {"run": [{"script": "scripts/lint", "back": "patch"}], "merge_back": "patch"}

`forge draft-set` says what the draft check says next. If it refuses, fix what it names and run it again. You
cannot change a step's name, order, text, kind, role, returns or the flow settings — ask the person.
