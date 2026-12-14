## How a cycle goes

- `flow next` says whether it is your turn and how to finish. If it says NOTHING, stop.
- `flow show` prints the task and everything the earlier steps wrote — read it before you start. It takes no arguments.
- Write what you did (or why you send the task where you send it) in a text file under `tmp/`, then send it once:
  the command from the table above, with that file as FILE. Sending moves the task on; do it once per cycle.

## Where files live

- This room's folder is yours alone, and it is removed when the task closes.
- $shared is the flow's shared folder (also in `$$FLOW_SHARED`). Every step and every task of this flow uses it,
  and it stays when a task closes. Put there what another step, or a later task, should find; read what they left.
- Other than that, only what you send with `flow send` passes between steps.
