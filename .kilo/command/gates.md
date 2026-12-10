---
description: Run the pinned aggregate gates (scripts/gates/check.sh) and return verbatim output; exit ≠ 0 = loop back
agent: gauntlet_gauntlet
subtask: true
---
Run the pinned gates for scope `$ARGUMENTS` (scope words are currently ignored by the aggregate script; the gates are repo-wide):

!`./scripts/gates/check.sh $ARGUMENTS`

Present the output verbatim. Never summarize a failure away, never substitute
a model judgment for gate output, and never advance the slice on a nonzero
exit — report FAIL with the raw output and loop back to the owning role.
This command is the only sanctioned aggregate-gate entry point; individual
workers run only their own gate (see `.kilo/agent/*` permissions).
