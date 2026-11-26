"""Persist only an explicit HH response-limit message, never infer it from errors."""
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from config import ROOT_DIR

LIMIT_FILE = Path(ROOT_DIR) / 'hh_response_limit.json'
PATTERN = re.compile(
    r'(?:достигнут|достигли|исчерпан|превышен)[^.!?\n]{0,80}лимит[^.!?\n]{0,80}отклик'
    r'|лимит[^.!?\n]{0,60}отклик[^.!?\n]{0,60}(?:исчерпан|достигнут|превышен)'
    r'|(?:вы\s+)?(?:уже\s+)?откликнулись[^.!?\n]{0,60}(?:максимальн|слишком много)'
    r'|(?:вы\s+)?(?:уже\s+)?отправили[^.!?\n]{0,30}(?:200|максимальн)[^.!?\n]{0,60}отклик', re.I)

class HHResponseLimit(Exception):
    pass


def active():
    if not LIMIT_FILE.exists():
        return False
    data = json.loads(LIMIT_FILE.read_text())
    return datetime.now(timezone.utc) < datetime.fromisoformat(data['retry_after'])


async def check(page):
    # Check visible service messages; vacancy descriptions are not trusted signals.
    containers = page.locator('[role="alert"], [role="dialog"], [data-qa*="error"], [data-qa="modal-overlay"]')
    texts = []
    for i in range(await containers.count()):
        item = containers.nth(i)
        if await item.is_visible():
            texts.append(await item.inner_text())
    for text in texts:
        if PATTERN.search(text):
            now = datetime.now(timezone.utc)
            data = {'detected_at': now.isoformat(), 'retry_after': (now + timedelta(hours=24)).isoformat(),
                    'message': text[:1500], 'url': page.url}
            tmp = LIMIT_FILE.with_suffix('.tmp')
            tmp.write_text(json.dumps(data, ensure_ascii=False)); tmp.chmod(0o600); tmp.replace(LIMIT_FILE)
            raise HHResponseLimit('HH сообщил о лимите откликов')
