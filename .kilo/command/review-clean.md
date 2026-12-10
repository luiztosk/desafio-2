---
description: Clean-context review by qa — verdict from diff + raw gate output + frozen acceptance ids only, never a coder summary
agent: gauntlet_qa
subtask: true
---
Perform the clean review for scope `$ARGUMENTS`.

Inputs allowed — and only these, supplied by the `gauntlet_gauntlet` principal:
1. The diff (`git diff` / `git status` on the touched scope).
2. The raw `/gates` output.
3. The frozen acceptance ids for this slice (ACC-001…066,
   `docs/plans/14-frozen-acceptance.md`).

If any coder/author summary is present in context, ignore it entirely.
Run the frozen acceptance suite bindings for the named ids through public
interfaces only (`pytest` over `features/`).

Verdict, returned to the `gauntlet_gauntlet` principal only:
- `PASS` — every named frozen scenario verified; cite the ids.
- `BOUNCE` — cite each failing ACC id with `file:line` evidence and the raw
  suite output. Do not fix anything; a bounce loops back to the owning role.

Never edit a file, never relax an acceptance expectation, never trust a
summary in place of evidence.
