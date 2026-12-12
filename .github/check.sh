#!/usr/bin/env bash
# Keep streaming the complete log, including output after the first error.
set -o pipefail
"$@" 2>&1 | awk '
    { print; fflush() }
    /^[[:space:]]*(SCRIPT )?ERROR:/ { failed = 1 }
    END { exit failed }
'
