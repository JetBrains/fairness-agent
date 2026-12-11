#!/bin/bash
set -euo pipefail

cd /repo

# Reset test files to base state
git checkout HEAD -- "tests/test_edge_cases.py"

# Apply test changes from PR #644
git apply /tests/pr-644.patch

# Remove --isort from setup.cfg (plugin uninstalled, flag breaks pytest)
sed -i 's/--isort//g' /repo/setup.cfg 2>/dev/null || true
# Run tests
set +e
python -m pytest tests/test_edge_cases.py::test_self_recursive tests/test_edge_cases.py::test_nested_init -v
TEST_EXIT=$?
set -e

# Write reward file
mkdir -p /logs/verifier
if [ "$TEST_EXIT" -eq 0 ]; then
    echo "1" > /logs/verifier/reward.txt
else
    echo "0" > /logs/verifier/reward.txt
fi

exit $TEST_EXIT
