#!/bin/sh
# LOCAL-ONLY entrypoint for the Plan 36 D6 init image. Never used in production/AWS.
set -eu
exec node local/init.cjs "$@"
