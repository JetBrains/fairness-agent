#!/bin/bash
# A stand-in for a task's test.sh that fails with a very large log — big
# enough that inlining it into the hint prompt would overrun the container's
# exec argument-length limit.
mkdir -p /logs/verifier
echo "0" > /logs/verifier/reward.txt
python3 -c "
import sys
sys.stdout.write('STDOUT_HEAD\n' + 'S' * 200000 + '\nSTDOUT_TAIL\n')
sys.stderr.write('STDERR_HEAD\n' + 'E' * 200000 + '\nSTDERR_TAIL\n')
"
exit 1
