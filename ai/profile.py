"""One source of facts for letters, screening and questionnaires."""
from pathlib import Path
import yaml
from config import PROFILE_FILE, MY_RESUME_SUMMARY, RESUME_FILE


def candidate_context():
    path = Path(PROFILE_FILE)
    profile = yaml.safe_load(path.read_text()) if path.exists() else {}
    if not isinstance(profile, dict):
        raise ValueError('profile.yaml должен содержать словарь')
    # Explicit resume path must exist; never silently use stale facts.
    resume = Path(RESUME_FILE).read_text() if RESUME_FILE else MY_RESUME_SUMMARY
    if not resume.strip():
        raise ValueError('Резюме пустое')
    return f'РЕЗЮМЕ:\n{resume}\nПРОФИЛЬ (уточнения имеют приоритет):\n' + yaml.safe_dump(profile or {}, allow_unicode=True, sort_keys=False)
