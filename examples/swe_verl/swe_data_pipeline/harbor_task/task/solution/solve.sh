#!/bin/bash
# Applies the reference fix.
set -euo pipefail
cd /repo
git apply /solution/gold.patch
