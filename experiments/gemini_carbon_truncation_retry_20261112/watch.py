"""Read-only watcher for an already accepted batch; never submits generation."""
import json
import subprocess
import sys
import time
from pathlib import Path

here = Path(__file__).resolve().parent
deadline = time.monotonic() + 24 * 3600
failures = 0
while time.monotonic() < deadline:
    result = subprocess.run([sys.executable, str(here / 'run.py'), 'poll'], timeout=60)
    failures = failures + 1 if result.returncode else 0
    if (here / 'complete.json').exists() or (here / 'completion_error.json').exists():
        break
    if failures >= 3:
        (here / 'watch_stopped.json').write_text(json.dumps({'reason': 'three read errors', 'no_resubmission': True}))
        break
    time.sleep(30)
else:
    (here / 'watch_stopped.json').write_text(json.dumps({'reason': '24h polling window ended', 'no_resubmission': True}))
