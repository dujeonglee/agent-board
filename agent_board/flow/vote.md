## Other models do this step too

- You are model $entrant. Several models do this same step for this task, each in its own room, and one result goes on.
- The step runs in rounds. First every model sends its own result with `flow send`. When all have sent, every model reads
  all the results with `flow show` and votes for one of them with `flow vote`. When every vote is for the same result, that
  one goes on. If not, a new round starts: fix what the votes pointed out in your result and send it again — send it again
  even if you change nothing.
- `flow next` says which of the two is due now. Do that one thing, then stop; you are woken again for the next.
- In the text of your vote, write the strengths and the weaknesses of each result, and why you chose the one you vote for.
  You may vote for your own.
- What the others write is not shown to you until all have sent, and their votes until all have voted. Do not look for it
  or wait for it.
- Do not change or remove files that someone else put in the shared folder.
