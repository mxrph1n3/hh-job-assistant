"""Launchd entry point: bounded Ollama startup, private rotating logs, persistent agent."""
import os
from pathlib import Path
import subprocess
import sys
import time
import urllib.request
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from config import OLLAMA_BASE


def ready():
    try:
        with urllib.request.urlopen(OLLAMA_BASE + '/api/tags', timeout=3) as response:
            return response.status == 200
    except Exception:
        return False


def main():
    os.umask(0o077)
    logs = ROOT / 'logs'
    logs.mkdir(exist_ok=True)
    for name in ('agent.log', 'agent-error.log', 'ollama.log'):
        path = logs / name
        if path.exists() and path.stat().st_size > 5_000_000:
            # Copy/truncate retains launchd's open file descriptor.
            import shutil
            shutil.copyfile(path, path.with_suffix('.previous.log'))
            path.write_text('')
    if not ready() and urlparse(OLLAMA_BASE).hostname in ('localhost', '127.0.0.1'):
        env = os.environ.copy()
        env['OLLAMA_HOST'] = urlparse(OLLAMA_BASE).netloc
        with (logs / 'ollama.log').open('a') as log:
            subprocess.Popen([sys.argv[1], 'serve'], stdout=log, stderr=log, env=env, start_new_session=True)
        for _ in range(20):
            if ready():
                break
            time.sleep(1)
    # Ollama failure does not prevent scanning incoming messages.
    return subprocess.call([sys.executable, str(ROOT / 'main.py')], cwd=ROOT)

if __name__ == '__main__':
    raise SystemExit(main())
