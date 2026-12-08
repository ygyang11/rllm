#!/bin/sh
# The review passes when check.py finds no problem with its form.
mkdir -p /logs/verifier
if python3 /tests/check.py /output/review.json; then
    echo 1 > /logs/verifier/reward.txt
else
    echo 0 > /logs/verifier/reward.txt
fi
