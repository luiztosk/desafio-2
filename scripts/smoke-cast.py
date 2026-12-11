#!/usr/bin/env python3
"""Plan 13 §7 smoke tests for the Kilo gauntlet cast (Plan 12 Phase 3).

Structural + simulated-permission checks over `.kilo/agent/*`,
`.kilo/command/*`, and `kilo.json`:

1. Config shape: default agent, 7 roles with mode/steps from plan 13 §2,
   models unpinned (decision D5), 3 commands routed per plan 13 §4.
2. Permission simulation under Kilo's first-match-wins semantics for
   built-in tools: the coder cannot run judging checks (mutation, CRAP,
   duplication, dependencies, aggregate gates), qa/architect cannot edit,
   workers cannot touch frozen `features/*.feature`, and only the
   principal may run the aggregate gate.
3. Clean-review structure: qa verdict inputs are diff + raw gate output +
   frozen acceptance ids; the coder summary is excluded by prompt and by
   the `/review-clean` command template.
4. No source drift: `git status` shows only Phase 3 cast/protocol paths and
   no diff under apps/packages/benchmarks/infra/tests/features or the
   challenge statement.

Interactive notes: the live Kilo loader validates these files on load; the
`/agents` listing and `ask`-prompt behavior require a fresh Kilo session
(plan 13 §7.1/§7.2) and are confirmed by the human at review.

Run: `python3 scripts/smoke-cast.py` (stdlib only; no repo venv needed).
Exit 0 = all checks pass.
"""

import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FAILURES = []


def check(name, cond, detail=""):
    print(f"{'PASS' if cond else 'FAIL'} {name}"
          + (f" :: {detail}" if detail and not cond else ""))
    if not cond:
        FAILURES.append(name)


def scalar(text):
    text = text.strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
        return text[1:-1]
    if text == "true":
        return True
    if text == "false":
        return False
    if text.isdigit():
        return int(text)
    return text


def frontmatter(path):
    """Minimal parser for this repo's agent/command frontmatter shapes:
    flat scalars plus one nested `permission:` mapping (optionally scalar
    per tool). Sufficient for `.kilo/agent/*.md` and `.kilo/command/*.md`;
    anything unexpected raises instead of guessing."""
    lines = path.read_text().splitlines()
    assert lines[0] == "---", f"no frontmatter fence in {path}"
    end = lines.index("---", 1)
    body = "\n".join(lines[end + 1:])
    data, section, sub = {}, None, None
    for raw in lines[1:end]:
        if not raw.strip():
            continue
        indent = len(raw) - len(raw.lstrip())
        key, _, value = raw.strip().partition(":")
        key = scalar(key)
        if indent == 0:
            section, sub = key, None
            if value.strip():
                data[key] = scalar(value)
            else:
                data[key] = {}
        elif indent == 2 and section is not None:
            sub = key
            if value.strip():
                data[section][key] = scalar(value)
            else:
                data[section][key] = {}
        elif indent >= 4 and section is not None and sub is not None:
            data[section][sub][key] = scalar(value)
        else:
            raise ValueError(f"unexpected frontmatter indent in {path}: {raw!r}")
    return data, body


def glob_regex(pat):
    out, i = [], 0
    while i < len(pat):
        if pat.startswith("**/", i):
            out.append("(?:.*/)?"); i += 3
        elif pat.startswith("**", i):
            out.append(".*"); i += 2
        elif pat[i] == "*":
            out.append("[^/]*" if "/" in pat else ".*"); i += 1
        elif pat[i] == "?":
            out.append("[^/]"); i += 1
        else:
            out.append(re.escape(pat[i])); i += 1
    return "^" + "".join(out) + "$"


def decide(table, value):
    """Kilo built-in tool permissions: first matching pattern wins."""
    if isinstance(table, str):
        return table
    for pat, action in table.items():
        if re.match(glob_regex(pat), value):
            return action
    return "(no match)"


# --- 1. kilo.json ------------------------------------------------------------
cfg = json.loads((ROOT / "kilo.json").read_text())
check("kilo.json valid JSON, default_agent=gauntlet_main",
      cfg.get("default_agent") == "gauntlet_main")
check("kilo.json share=manual", cfg.get("share") == "manual")
check("kilo.json external_directory=deny",
      cfg.get("permission", {}).get("external_directory") == "deny")
check("kilo.json global defaults: bash=ask, edit *=ask (plan 13 §3)",
      cfg.get("permission", {}).get("bash") == "ask"
      and cfg.get("permission", {}).get("edit") == {"*": "ask"})

# --- 2. agent cast parse + shape --------------------------------------------
expected = {
    "gauntlet_main": ("primary", 120), "gauntlet_specifier": ("all", 15),
    "gauntlet_coder": ("subagent", 25), "gauntlet_cleaner": ("subagent", 15),
    "gauntlet_architect": ("subagent", 10), "gauntlet_hardender": ("subagent", 60),
    "gauntlet_qa": ("subagent", 15),
}
agents, bodies = {}, {}
for name, (mode, steps) in expected.items():
    p = ROOT / ".kilo/agent" / f"{name}.md"
    check(f"agent {name}: file exists", p.is_file())
    if not p.is_file():
        continue
    fm, body = frontmatter(p)
    agents[name], bodies[name] = fm, body
    check(f"agent {name}: mode={mode} steps={steps} model unset, description present",
          fm.get("mode") == mode and fm.get("steps") == steps
          and "model" not in fm and bool(fm.get("description")),
          f"got mode={fm.get('mode')} steps={fm.get('steps')} model={fm.get('model')!r}")
    check(f"agent {name}: no SwarmForge runtime scripts copied blindly",
          "ready_for_next" not in body and "swarm_handoff" not in body
          and "done_with_current" not in body)

# --- 3. commands -------------------------------------------------------------
cmds = {}
for name in ("gates", "review-clean", "handoff"):
    p = ROOT / ".kilo/command" / f"{name}.md"
    check(f"command {name}: file exists", p.is_file())
    if p.is_file():
        cmds[name] = frontmatter(p)
check("command gates -> agent gauntlet_main, subtask true, runs scripts/gates/check.sh",
      cmds.get("gates", ({}, ""))[0].get("agent") == "gauntlet_main"
      and cmds["gates"][0].get("subtask") is True
      and "scripts/gates/check.sh" in cmds["gates"][1])
check("command review-clean -> agent gauntlet_qa, subtask true",
      cmds.get("review-clean", ({}, ""))[0].get("agent") == "gauntlet_qa"
      and cmds["review-clean"][0].get("subtask") is True)
check("command handoff -> agent gauntlet_main, template fields present",
      cmds.get("handoff", ({}, ""))[0].get("agent") == "gauntlet_main"
      and all(k in cmds["handoff"][1] for k in
              ("goal:", "acceptance:", "diff:", "gates:", "loops:", "pending:", "risks:")))

# --- 4. permission simulation (first match wins) -----------------------------
def perm(agent, kind, value):
    return decide(agents[agent].get("permission", {}).get(kind, "(unset)"), value)


cases = [
    # coder: judging checks denied mechanically; own-scope test/lint allowed
    ("gauntlet_coder", "bash", "uv run mutmut run", "deny"),
    ("gauntlet_coder", "bash", "./scripts/gates/check.sh", "deny"),
    ("gauntlet_coder", "bash", "npx jscpd@4.0.5 apps packages", "deny"),
    ("gauntlet_coder", "bash", "uv run lint-imports", "deny"),
    ("gauntlet_coder", "bash", "uv run python scripts/gates/crap.py", "deny"),
    ("gauntlet_coder", "bash", "uv run pytest tests/test_x.py -q", "allow"),
    ("gauntlet_coder", "bash", "uv run ruff check packages", "allow"),
    ("gauntlet_coder", "edit", "packages/shared-python/src/shared_python/x.py", "allow"),
    ("gauntlet_coder", "edit", "features/007-chat_access.feature", "deny"),
    ("gauntlet_coder", "edit", "tests/test_account.py", "allow"),
    ("gauntlet_coder", "edit", "docs/plans/12-directives-remodeling.md", "deny"),
    # cleaner: owns duplication + CRAP; mutation denied
    ("gauntlet_cleaner", "bash", "./scripts/gates/duplication.sh", "allow"),
    ("gauntlet_cleaner", "bash", "./scripts/gates/complexity.sh", "allow"),
    ("gauntlet_cleaner", "bash", "uv run mutmut run", "deny"),
    ("gauntlet_cleaner", "bash", "./scripts/gates/check.sh", "deny"),
    ("gauntlet_cleaner", "edit", "features/007-chat_access.feature", "deny"),
    ("gauntlet_cleaner", "edit", "apps/buyer-api/src/buyer_api/main.py", "allow"),
    # architect: report-only (2026-12-10 correction: the allow catch-all that
    # exposes bash to subagents also admits pytest; scoping is prompt-level —
    # see docs/plans/16-phase4-1-pilot-slice.md §9 resolution)
    ("gauntlet_architect", "edit", "packages/shared-python/src/shared_python/x.py", "deny"),
    ("gauntlet_architect", "bash", "uv run lint-imports", "allow"),
    ("gauntlet_architect", "bash", "./scripts/gates/deps.sh", "allow"),
    ("gauntlet_architect", "bash", "uv run pytest -q", "allow"),
    ("gauntlet_architect", "bash", "uv run mutmut run", "deny"),
    # hardender: mutation + coverage allowed; production + specs denied
    ("gauntlet_hardender", "bash", "./scripts/gates/mutation.sh", "allow"),
    ("gauntlet_hardender", "bash", "uv run mutmut run", "allow"),
    ("gauntlet_hardender", "bash", "uv run python scripts/gates/crap.py", "deny"),
    ("gauntlet_hardender", "edit", "tests/test_account.py", "allow"),
    ("gauntlet_hardender", "edit", "features/steps_chat.py", "allow"),
    ("gauntlet_hardender", "edit", "features/007-chat_access.feature", "deny"),
    ("gauntlet_hardender", "edit", "packages/shared-python/src/shared_python/x.py", "deny"),
    # qa: read-only; frozen suite only
    ("gauntlet_qa", "edit", "apps/buyer-api/src/buyer_api/main.py", "deny"),
    ("gauntlet_qa", "bash", "uv run pytest features/ -q", "allow"),
    ("gauntlet_qa", "bash", "uv run pytest tests/ -q", "deny"),
    ("gauntlet_qa", "bash", "uv run mutmut run", "deny"),
    ("gauntlet_qa", "bash", "./scripts/gates/check.sh", "deny"),
    ("gauntlet_qa", "bash", "git diff HEAD", "allow"),
    # specifier: code denied; frozen .feature = human ask; read-only bash
    ("gauntlet_specifier", "edit", "apps/buyer-api/src/buyer_api/main.py", "deny"),
    ("gauntlet_specifier", "edit", "features/007-chat_access.feature", "ask"),
    ("gauntlet_specifier", "edit", "docs/plans/15-role-protocol.md", "allow"),
    ("gauntlet_specifier", "bash", "uv run pytest -q", "allow"),
    ("gauntlet_specifier", "bash", "git diff HEAD", "allow"),
    # gauntlet: no feature code; may run aggregate gates + read-only git
    ("gauntlet_main", "edit", "packages/shared-python/src/shared_python/x.py", "deny"),
    ("gauntlet_main", "edit", "docs/plans/15-role-protocol.md", "allow"),
    ("gauntlet_main", "bash", "./scripts/gates/check.sh", "allow"),
    ("gauntlet_main", "bash", "git status --porcelain", "allow"),
    # gauntlet hardening (clean-review loop 1): protected files, no chaining,
    # no judging binaries or per-gate scripts outside the aggregate entry point
    ("gauntlet_main", "edit", "DONT-MODIFY-desafio-agentic-payments-x402.md", "deny"),
    ("gauntlet_main", "edit", "kilo.json", "deny"),
    ("gauntlet_main", "edit", ".kilo/agent/gauntlet_coder.md", "deny"),
    ("gauntlet_main", "edit", "AGENTS.md", "deny"),
    ("gauntlet_main", "edit", "features/007-chat_access.feature", "deny"),
    ("gauntlet_main", "bash", "./scripts/gates/check.sh; uv run mutmut run", "deny"),
    ("gauntlet_main", "bash", "./scripts/gates/mutation.sh", "deny"),
    ("gauntlet_main", "bash", "./scripts/gates/test.sh", "deny"),
    ("gauntlet_main", "bash", "uv run mutmut run", "deny"),
    # substring tightening (loop 1): coder never runs the frozen suite,
    # qa cannot smuggle unit tests in behind the word "features"
    ("gauntlet_coder", "bash", "uv run pytest features/ -q", "deny"),
    ("gauntlet_qa", "bash", "uv run pytest tests/ features/ -q", "deny"),
]
for agent, kind, value, want in cases:
    got = perm(agent, kind, value)
    check(f"perm {agent}.{kind} {value!r} -> {want}", got == want, f"got {got}")

# --- 5. clean-review structure (§7.3) ---------------------------------------
qa_body = bodies.get("gauntlet_qa", "")
rc_body = cmds.get("review-clean", ({}, ""))[1]
check("qa prompt excludes coder summary from verdict inputs",
      "ignore it" in qa_body and "coder summary" in qa_body)
check("/review-clean enumerates diff+gates+frozen ids, BOUNCE cites ACC ids",
      all(k in rc_body for k in ("BOUNCE", "ACC", "frozen")))
check("coder prompt: summary never reaches reviewers",
      "never reaches reviewers" in bodies.get("gauntlet_coder", ""))

# --- 6. no source drift (§7.4) ----------------------------------------------
status = subprocess.run(["git", "status", "--porcelain"], cwd=ROOT,
                        capture_output=True, text=True).stdout.splitlines()
paths = [ln[3:] for ln in status]
allowed_prefixes = (".kilo/", "kilo.json", "docs/", "scripts/smoke-cast.py")
check("git status shows only Phase 3 cast/protocol/smoke paths",
      all(p.startswith(allowed_prefixes) for p in paths),
      f"paths={paths}")
drift = subprocess.run(
    ["git", "diff", "HEAD", "--stat", "--", "apps", "packages", "benchmarks",
     "infra", "tests", "features", "DONT-MODIFY-desafio-agentic-payments-x402.md"],
    cwd=ROOT, capture_output=True, text=True).stdout.strip()
check("no source/frozen/challenge drift vs HEAD", drift == "", drift[:200])

# --- summary ------------------------------------------------------------------
print(f"\n{'ALL PASS' if not FAILURES else f'{len(FAILURES)} FAILURE(S)'}: {FAILURES}")
sys.exit(1 if FAILURES else 0)
