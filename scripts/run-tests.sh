#!/bin/bash
# Runs every test in scripts/tests that works from this repository alone.
set -uo pipefail
cd "$(dirname "$0")/tests" || exit 1
failed=0
for file in test_*.py; do
    # Needs the certificate reloader from the fleet repository.
    [ "$file" = test_redis_optional_tls.py ] && continue
    run=(python3 "$file")
    grep -q '^import unittest\|, unittest' "$file" && run=(python3 -m unittest "${file%.py}")
    echo "== $file"
    "${run[@]}" || { echo "FAILED: $file"; failed=1; }
done
exit $failed
