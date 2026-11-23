#!/usr/bin/env bash
# Waits for step 3 to finish (its log ends with a 'saved ...exp3_rebuilder.json' line), then runs steps 4, 5, 6 in order.
cd "$(dirname "$0")"
export EXP_SCRATCH='C:\Users\Asus\AppData\Local\Temp\claude\284c483e1c99c67e\8939ad32-f726-4475-b74a-f761a1643d37\scratchpad\exp'
LOG=../results
until grep -q "^saved .*exp3_rebuilder.json" $LOG/experiments_exp3_log.txt 2>/dev/null || grep -q "Traceback" $LOG/experiments_exp3_log.txt 2>/dev/null; do sleep 30; done
date > $LOG/experiments_rest_started.txt
python exp4_startup.py   > $LOG/experiments_exp4_log.txt 2>&1
python exp5_scheduler.py > $LOG/experiments_exp5_log.txt 2>&1
python exp6_parser.py    > $LOG/experiments_exp6_log.txt 2>&1
date > $LOG/experiments_rest_finished.txt
