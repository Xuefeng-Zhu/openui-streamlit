#!/usr/bin/env bash
# Keep streaming the complete log, including output after the first error.
"$@" 2>&1 | awk '
    {
        print
        fflush()
        # Match colored diagnostics and lines following progress updates.
        gsub(/\033\[[0-9;]*m/, "")
        if (/(^|\r)[[:space:]]*(SCRIPT )?ERROR:/) failed = 1
    }
    END { exit failed }
'
# Preserve the command status even when the filter also detects an error.
statuses=("${PIPESTATUS[@]}")
if (( statuses[0] != 0 )); then
    exit "${statuses[0]}"
fi
exit "${statuses[1]}"
