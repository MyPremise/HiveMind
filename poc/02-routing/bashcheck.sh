#!/bin/bash
# ./bashcheck.sh COUNT SEED [-v]
cd "$(dirname "$0")" && MSYS_NO_PATHCONV=1 docker run --rm --network none --tmpfs /tmp:exec -v "$(cygpath -m "$PWD" 2>/dev/null || pwd):/w:ro" -v "$(cygpath -m "$PWD/bin" 2>/dev/null || echo "$PWD/bin"):/b:ro" -u root --entrypoint python3 hm-poc1-hive /w/bashcheck.py "$@"
