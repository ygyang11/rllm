#!/bin/sh
# The build passes when check.py confirms what build.json claims.
mkdir -p /logs/verifier
echo 0 > /logs/verifier/reward.txt
python3 /tests/check.py
