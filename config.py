import os
from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(__file__), ".env"))

# Ollama
OLLAMA_BASE = os.getenv("OLLAMA_BASE", "http://localhost:11434").rstrip("/")
OLLAMA_URL = os.getenv("OLLAMA_URL", f"{OLLAMA_BASE}/api/generate")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "llama3")
# False — только фильтр по названию, без ИИ (если Ollama не установлена)
ENABLE_AI_FILTER = os.getenv("ENABLE_AI_FILTER", "true").lower() in ("1", "true", "yes")
# При ошибке Ollama: true = пропускать дальше, false = отклонять
AI_FAIL_OPEN = os.getenv("AI_FAIL_OPEN", "true").lower() in ("1", "true", "yes")

# --- Поиск на HH ---
SEARCH_QUERIES = [
    "Маркетолог",
]

TARGET_RESUME_NAME = "Маркетолог"

# Зарплата от 100 000 ₽, опыт 1–3 и 3–6 лет (у кандидата 3г 4м), удалёнка
HH_SEARCH_EXTRA = (
    "&experience=between1And3&experience=between3And6"
    "&salary=100000&currency_code=RUR"
)

# Только удалёнка, без area — вакансии remote по всему миру на hh.ru
SEARCH_CONFIGS = [
    {"name": "Удалёнка (весь мир)", "params": "&schedule=remote"},
]

# Без окна и монитора; --resolve открывает браузер для ручного входа.
HEADLESS = os.getenv("HEADLESS", "true").lower() in ("1", "true", "yes")
# Прокси для браузера (пусто = без прокси, игнор системного)
# Пример: http://127.0.0.1:7890 или socks5://127.0.0.1:1080
BROWSER_PROXY = os.getenv("BROWSER_PROXY", "").strip() or None

# Пауза между циклами поиска (минуты)
LOOP_INTERVAL_MINUTES = int(os.getenv("LOOP_INTERVAL_MINUTES", "30"))

TITLE_ALLOW = [
    "маркетолог",
    "маркетинг",
    "marketing",
    "digital",
    "performance",
    "crm",
    "контекст",
    "таргет",
    "директ",
    "лидоген",
    "реклам",
    "growth",
    "acquisition",
]

TITLE_REJECT = [
    "стажёр", "стажер", "intern", "trainee", "стажировка",
    "начинающий", "без опыта", "с обучением", "18+",
    "junior", "джуниор", "ассистент маркетолога", "младший маркетолог",
    "бармен", "администратор", "охранник", "курьер", "водитель",
    "менеджер по продажам", "по продажам", "sales manager", "риелтор", "холодных звонков",
    "ассистент", "секретар", "рекрутер", "кадровое", "отдел кадров",
    "преподаватель", "учитель", "педагог",
    "бухгалтер", "юрист",
    "дизайнер", "designer", "рилсмейкер", "reels maker",
    "инфлюенс", "influencer", "блогер", "блог",
    # контент и SMM
    "smm", "смм", "контент", "content",
    "контент-мейкер", "контент мейкер", "content maker", "контент-менеджер", "контент менеджер",
    "копирайтер", "копирайт",
    "рилс", "рилсы", "reels", "сторис", "stories",
    "соцсет", "ugc", "тикток", "tiktok", "ютуб", "youtube",
    "видеограф", "видеомейкер", "видеомонтаж",
    "арбитраж", "сетап", "fb аккаунт", "facebook аккаунт",
    "крипт", "казино", "гембл", "betting",
    # маркетплейсы
    "маркетплейс", "маркетплейсы", "wildberries", "вайлдберриз", "вайлдберрис", "wb",
    "ozon", "озон",
    "продуктовый менеджер", "product manager", "оперативный директор",
    "senior", "сеньор",
    "трейд-маркет", "трейд-маркетолог", "trade marketing",
    "локальный маркетолог",
    "только офис", "офис обязателен",
]

MY_RESUME_SUMMARY = ""  # Заполните resume.txt и задайте RESUME_FILE в .env

# --- Чаты и формы из чатов ---
# Поиск вакансий и отклики (false — только чаты и анкеты)
ENABLE_SEARCH = os.getenv("ENABLE_SEARCH", "true").lower() in ("1", "true", "yes")
# Обход чатов hh.ru/chat
ENABLE_CHATS = os.getenv("ENABLE_CHATS", "true").lower() in ("1", "true", "yes")
# Сколько чатов из списка просматривать за цикл
CHATS_SCAN_LIMIT = int(os.getenv("CHATS_SCAN_LIMIT", "60"))
# Заполнение анкет по ссылкам из чатов (только заполнение, отправляете вы сами)
ENABLE_FORMS = os.getenv("ENABLE_FORMS", "true").lower() in ("1", "true", "yes")
# Модель для ответов в формах (нужен стабильный JSON, llama3 справляется плохо)
FORMS_MODEL = os.getenv("FORMS_MODEL", "qwen2.5:14b")
FORMS_MAX_PER_CYCLE = int(os.getenv("FORMS_MAX_PER_CYCLE", "3"))
PROFILE_FILE = os.getenv("PROFILE_FILE", os.path.join(os.path.dirname(__file__), "profile.yaml"))
FORMS_SHOTS_DIR = os.path.join(os.path.dirname(__file__), "forms_shots")

# Background operation; all paths are independent of launchd's working directory.
ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
RESUME_FILE = os.getenv("RESUME_FILE", "")
if RESUME_FILE and not os.path.isabs(RESUME_FILE):
    RESUME_FILE = os.path.join(ROOT_DIR, RESUME_FILE)
SEARCH_MAX_PER_CYCLE = max(1, int(os.getenv("SEARCH_MAX_PER_CYCLE", "15")))
SEARCH_MAX_PAGES = max(1, int(os.getenv("SEARCH_MAX_PAGES", "3")))
DAILY_APPLY_LIMIT = max(0, int(os.getenv("DAILY_APPLY_LIMIT", "0")))
STAGE_TIMEOUT_SECONDS = max(30, int(os.getenv("STAGE_TIMEOUT_SECONDS", "900")))
FORMS_AUTO_SUBMIT = os.getenv("FORMS_AUTO_SUBMIT", "false").lower() in ("1", "true", "yes")

LETTER_MODEL = os.getenv("LETTER_MODEL", "qwen2.5:14b")
