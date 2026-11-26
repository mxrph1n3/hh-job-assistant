"""Apply a code-only update without replacing the target Mac's personal files."""
import argparse
import ast
from datetime import datetime
import fcntl
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile

SOURCE = Path(__file__).resolve().parents[1]
CODE_DIRS = ('agent', 'ai', 'filters', 'forms', 'hh', 'storage', 'scripts', 'tests')
ROOT_FILES = ('main.py', 'config.py', 'requirements.txt', 'README.md', 'profile.example.yaml', '.gitignore', 'LICENSE')


def code_files(root):
    result = [Path(name) for name in ROOT_FILES if (root / name).is_file()]
    for name in CODE_DIRS:
        result.extend(p.relative_to(root) for p in (root / name).rglob('*.py') if '__pycache__' not in p.parts)
    return sorted(result)


def merge_config(new, old):
    """Keep existing top-level settings, add new settings from the update."""
    previous = {}
    for node in ast.parse(old).body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    previous[target.id] = ast.get_source_segment(old, node)
        elif isinstance(node, (ast.FunctionDef, ast.ClassDef)):
            raise ValueError('Нестандартный config.py с функциями: требуется ручное объединение')
    lines = new.splitlines(keepends=True)
    edits = []
    for node in ast.parse(new).body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            name = node.targets[0].id
            if name in previous:
                edits.append((node.lineno - 1, node.end_lineno, previous.pop(name) + '\n'))
    for start, end, replacement in reversed(edits):
        lines[start:end] = [replacement]
    # Preserve additional local constants that may be referenced by settings.
    merged = ''.join(lines)
    if previous:
        raise ValueError('Дополнительные настройки config.py требуют ручного объединения: ' + ', '.join(previous))
    compile(merged, 'config.py', 'exec')
    return merged


def install(target):
    target = target.expanduser().resolve()
    if target == SOURCE or not (target / 'main.py').is_file() or not (target / 'config.py').is_file():
        raise ValueError('Укажите папку существующего проекта на Mini, не папку распакованного обновления')
    if shutil.which('launchctl'):
        result = subprocess.run(['launchctl', 'print', f'gui/{os.getuid()}/local.hh-agent'], capture_output=True)
        if result.returncode == 0:
            raise ValueError('Сначала остановите службу: launchctl bootout gui/$(id -u)/local.hh-agent')
    with (target / '.agent.lock').open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError('Агент работает: сначала остановите его')
        files = code_files(SOURCE)
        config = merge_config((SOURCE / 'config.py').read_text(), (target / 'config.py').read_text())
        for rel in files:
            path = target / rel
            if path.is_symlink() or any(p.is_symlink() for p in path.parents if p != target.parent):
                raise ValueError(f'Символьная ссылка в пути: {path}')
        backup_dir = Path(tempfile.mkdtemp(prefix='hh-backup-' + datetime.now().strftime('%Y%m%d-%H%M%S') + '-', dir=target.parent))
        backup = backup_dir / 'project.tar.gz'
        # Local backup includes settings, cookies, DB and screenshots; skips reproducible environments.
        with tarfile.open(backup, 'w:gz') as archive:
            for path in target.rglob('*'):
                rel = path.relative_to(target)
                if any(part in ('.git', '.venv', 'venv', 'env', '__pycache__', 'logs') for part in rel.parts):
                    continue
                if path.is_file() and not path.is_symlink() and path.name != '.agent.lock':
                    archive.add(path, arcname=str(rel), recursive=False)
        original = {rel: (target / rel).read_bytes() if (target / rel).exists() else None for rel in files}
        touched = []
        try:
            for rel in files:
                destination = target / rel
                destination.parent.mkdir(parents=True, exist_ok=True)
                touched.append(rel)
                payload = config.encode() if str(rel) == 'config.py' else (SOURCE / rel).read_bytes()
                with tempfile.NamedTemporaryFile(dir=destination.parent, delete=False) as tmp:
                    tmp.write(payload)
                    tmp_name = tmp.name
                os.replace(tmp_name, destination)
        except BaseException:
            for rel in reversed(touched):
                if original[rel] is None:
                    (target / rel).unlink(missing_ok=True)
                else:
                    (target / rel).write_bytes(original[rel])
            raise
        print('Обновлено:', target)
        print('Резервная копия:', backup)
        print('.env, profile.yaml, state.json, agent.db и прочие личные файлы не заменены.')
        print('Настройки старого config.py сохранены; новые параметры добавлены.')
        print('Агент НЕ запущен. Далее обновите зависимости и запустите службу по README.')

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('target', type=Path)
    args = parser.parse_args()
    try:
        install(args.target)
    except (ValueError, OSError) as error:
        raise SystemExit(str(error))
