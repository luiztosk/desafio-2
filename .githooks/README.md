# Local git hooks (`core.hooksPath .githooks`)

Two guards run from the single pre-push hook in this directory
(`.githooks/pre-push`, Plan 44):

1. **Main guard (Plan 19):** any push whose remote ref is
   `refs/heads/main` is blocked (PR-only workflow). Runs first, before
   any scanning.
2. **Secret scan (Plan 44):** each pushed range is scanned with
   [gitleaks](https://github.com/gitleaks/gitleaks) using the committed
   repo-root config (`.gitleaks.toml`, passed explicitly by absolute
   toplevel path). Any finding — or any scanner/config error — blocks
   the push. Output is always redacted (`--redact=100`); the hook uses
   no network and never downloads anything.

Scan ranges per ref: deletions (all-zero local SHA) and up-to-date refs
are skipped; updates scan `remote_sha..local_sha`; new branches/tags
scan the full ancestry of the local SHA.

## Install gitleaks 8.30.1 (pinned)

The hook requires gitleaks **8.30.1** on `PATH`. Verify the release
tarball against the pinned sha256 before installing:

```bash
cd "$(mktemp -d)"
curl -fsSLO https://github.com/gitleaks/gitleaks/releases/download/v8.30.1/gitleaks_8.30.1_linux_x64.tar.gz
echo "551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb  gitleaks_8.30.1_linux_x64.tar.gz" | sha256sum -c -
tar xzf gitleaks_8.30.1_linux_x64.tar.gz gitleaks
install -m 0755 gitleaks ~/.local/bin/gitleaks   # ensure ~/.local/bin is on PATH
gitleaks version   # expect: 8.30.1
```

## Wire the hooks

```bash
git config core.hooksPath .githooks
```

(One-time per clone; the setting is shared by all worktrees of the clone.)

## Fail-closed behavior (Plan 44 §3.2)

If `gitleaks` is **not** on `PATH` and at least one ref needs scanning,
the push is blocked (exit 1) with a message naming `gitleaks not found`,
the pinned `8.30.1`, and this README — a clone without the binary is
never silently unprotected. Deletion-only and up-to-date pushes pass
without the binary. A missing/unreadable committed `.gitleaks.toml`
also blocks; the hook never falls back to a default config. There is no
environment-variable override — install the binary (above) to proceed.

## Accepted residual: `--no-verify`

`git push --no-verify` bypasses both guards. That is the one deliberate,
visible escape hatch (same residual accepted for the main guard,
Plan 19 §1): local hooks stop accidents and agent error, not intent.
Server-side push protection/rulesets after the repository goes public
remain the durable layer (out of scope here).
