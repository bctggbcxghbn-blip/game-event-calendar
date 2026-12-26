#!/usr/bin/env python3
"""V46: tolerate only verified rate-limited, no-write V44 aborts."""
import json
import os
from pathlib import Path
import subprocess
import sys

REPORT = Path('.reports/wuwa-v44/report.json')
# The source-health wrapper recognizes this exit code only for this exact runner.
WIKI_DEFERRED = 75

def safe_rate_limit_abort(returncode, report, log):
    if returncode not in (3, 4) or not isinstance(report, dict):
        return False
    errors = report.get('errors', [])
    confirmed = any(
        report.get(count, 0) > 0
        and any(f'HTTP_{code}' in str(e) for e in errors)
        and f'HTTP_{code}' in log
        for code, count in ((429, 'rate_limits'), (403, 'forbidden_count'))
    )
    return (report.get('status') == 'failed'
            and report.get('exit_code') == returncode
            and confirmed
            and 'NO_WRITES' in log
            and any(marker in log for marker in ('STOP_VERSION_ERROR', 'STOP_INDEX_ERROR',
                                                 'STOP VERSION_ERROR', 'STOP INDEX_ERROR',
                                                 'STOP NEXT_PROBE_ERROR'))
            )

def main():
    # Never reuse a report left by another invocation.
    REPORT.unlink(missing_ok=True)
    command = [sys.executable, 'games/wuwa/wuwa_wiki_auto_runner_v44.py', '--apply']
    # Preserve full V44 output for debugging; no new HTTP requests.
    proc = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          text=True, errors='replace', check=False)
    log = proc.stdout
    print(log, end='' if log.endswith('\n') else '\n', flush=True)
    try:
        report = json.loads(REPORT.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        report = None
    if safe_rate_limit_abort(proc.returncode, report, log):
        print('::warning title=Wuwa Wiki HTTP 403/429::V44 stopped without writes; keeping Wiki information and continuing official updates. See wuwa-v44 report.', flush=True)
        return WIKI_DEFERRED if os.environ.get('CALENDAR_ISOLATED_SOURCE') == '1' else 0
    # Reserve the special status for verified rate-limit deferrals only.
    return 1 if proc.returncode == WIKI_DEFERRED else proc.returncode

if __name__ == '__main__':
    sys.exit(main())
