"""Install on the target Mac: python scripts/macos_service.py install.
LaunchAgents run after user login, including with no physical display.
"""
import argparse
import fcntl
import time
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
LABEL = 'local.hh-agent'

def build_plist(python, ollama, interval=30):
    return {
        'Label': LABEL,
        'ProgramArguments': ['/usr/bin/caffeinate', '-i', python, str(ROOT / 'scripts' / 'service_run.py'), ollama],
        'WorkingDirectory': str(ROOT),
        'StartInterval': interval * 60,
        'RunAtLoad': True,
        'EnvironmentVariables': {'HEADLESS': 'true', 'PYTHONUNBUFFERED': '1', 'TZ': 'Europe/Moscow'},
        'StandardOutPath': str(ROOT / 'logs' / 'agent.log'),
        'StandardErrorPath': str(ROOT / 'logs' / 'agent-error.log'),
    }

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['install', 'uninstall', 'status', 'stop', 'start', 'render'])
    parser.add_argument('--interval', type=int, default=30)
    args = parser.parse_args()
    if args.interval < 1:
        parser.error('interval must be positive')
    ollama = shutil.which('ollama') or '/opt/homebrew/bin/ollama'
    data = build_plist(sys.executable, ollama, args.interval)
    if args.action == 'render':
        sys.stdout.buffer.write(plistlib.dumps(data))
        return
    if sys.platform != 'darwin':
        parser.error('Эта служба предназначена для macOS')
    path = Path.home() / 'Library' / 'LaunchAgents' / (LABEL + '.plist')
    domain = f'gui/{os.getuid()}'
    if args.action in ('stop', 'uninstall', 'install'):
        subprocess.run(['launchctl', 'bootout', f'{domain}/{LABEL}'], capture_output=True)
        # launchd can return before the worker releases its application lock.
        deadline = time.monotonic() + 30
        with (ROOT / '.agent.lock').open('a') as lock:
            while True:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    fcntl.flock(lock, fcntl.LOCK_UN)
                    break
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        raise SystemExit('Предыдущий агент ещё завершает работу. Новый экземпляр не запущен.')
                    time.sleep(0.25)
    if args.action == 'install':
        if not Path(ollama).is_file():
            raise SystemExit('Сначала установите Ollama на Mini')
        path.parent.mkdir(parents=True, exist_ok=True)
        (ROOT / 'logs').mkdir(mode=0o700, exist_ok=True)
        path.write_bytes(plistlib.dumps(data))
        subprocess.run(['launchctl', 'bootstrap', domain, str(path)], check=True)
        print('Установлено. Агент сохраняет браузер между циклами; планировщик восстанавливает его после завершения.')
    elif args.action == 'start':
        subprocess.run(['launchctl', 'bootstrap', domain, str(path)], check=True)
    elif args.action == 'uninstall':
        path.unlink(missing_ok=True)
    elif args.action == 'status':
        subprocess.run(['launchctl', 'print', f'{domain}/{LABEL}'], check=True)

if __name__ == '__main__':
    main()
