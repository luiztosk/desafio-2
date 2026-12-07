#!/usr/bin/env bash
# Regenerate both lock files. Run manually before tagging a release.
set -euo pipefail

echo "==> Python lock (uv)"
uv lock --refresh 2>/dev/null || uv pip compile pyproject.toml -o requirements.lock || true

echo "==> Node lock"
npm install --package-lock-only 2>/dev/null || true

echo "Done. Commit the updated lock files before tagging a release."
