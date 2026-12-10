---
description: Emit the fixed gauntlet handoff template (goal, acceptance, diff, raw gates, loops, pending, risks)
agent: gauntlet_gauntlet
---
Produce the handoff for scope `$ARGUMENTS` using exactly this template.
Fill `gates:` with verbatim `/gates` output or its artifact path — never a
paraphrase. A coder's summary must never cross to downstream reviewers:
this handoff is collected by the `gauntlet_gauntlet` principal, who forwards only the
diff, raw gate output, and frozen acceptance ids.

```
goal: <sliced task id>
acceptance: <frozen feature ids, e.g. ACC-001…066 subset>
diff: <stat + paths>
gates: <raw /gates output or artifact path>
loops: <n>/<cause>
pending: <text>
risks: <text>
```

Escalation: if `loops` reaches 2 for the same cause, or a role budget
(steps/time/tokens, `docs/plans/15-role-protocol.md`) is exceeded, stop,
complete this handoff, and escalate to the human instead of retrying.
