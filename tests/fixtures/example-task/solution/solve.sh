#!/bin/bash
set -euo pipefail

cd /repo
git apply /solution/pr-644.patch
