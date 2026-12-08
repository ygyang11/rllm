#!/bin/bash
# Runs the task's tests on /repo as it is and grades them. config.json and test.patch are found
# beside this script; LOG_DIR (default /logs/verifier) gets the test output, junit.xml,
# results.json and reward.txt.
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
LOG_DIR="${LOG_DIR:-/logs/verifier}"
mkdir -p "$LOG_DIR"
echo 0 > "$LOG_DIR/reward.txt"
rm -f "$LOG_DIR/results.json"
cd /repo || exit 0

# The test files go back to the base before test.patch is applied, whatever was done to them.
git apply --numstat "$HERE/test.patch" | cut -f3- | while IFS= read -r f; do
    if git cat-file -e "HEAD:$f" 2>/dev/null; then
        git checkout --quiet HEAD -- "$f"
    else
        rm -f -- "$f"
    fi
done
if ! git apply "$HERE/test.patch"; then
    echo "test.patch does not apply" > "$LOG_DIR/test_output.txt"
    exit 0
fi

export JUNIT_XML="$LOG_DIR/junit.xml"
rm -f "$JUNIT_XML"
CMD="$(python3 -c 'import json, shlex, sys
c = json.load(open(sys.argv[1]))
print(c["test_cmd"], *map(shlex.quote, c["test_files"]))' "$HERE/config.json")"
timeout -k 10 600 bash -c "$CMD" > "$LOG_DIR/test_output.txt" 2>&1
status=$?
if [ $status -eq 124 ] || [ $status -eq 137 ]; then
    echo "the tests timed out after 600 s" >> "$LOG_DIR/test_output.txt"
    echo '{}' > "$LOG_DIR/results.json"
    exit 0
fi
python3 "$HERE/grade.py" "$HERE/config.json" "$JUNIT_XML" "$LOG_DIR"
