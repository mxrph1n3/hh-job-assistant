import aiohttp
import re
from config import OLLAMA_BASE, OLLAMA_MODEL, MY_RESUME_SUMMARY, AI_FAIL_OPEN, LETTER_MODEL

from ai.profile import candidate_context

async def generate_cover_letter(vacancy_title: str, vacancy_description: str) -> str:
    from ai.letters import generate_grounded_letter
    async def ask(prompt, system, schema):
        return await _ask_ollama(prompt, system, model=LETTER_MODEL, schema=schema)
    return await generate_grounded_letter(vacancy_title, vacancy_description, ask)


def _parse_answer(data: dict) -> str:
    if msg := data.get("message"):
        return str(msg.get("content", "")).strip()
    return str(data.get("response", "")).strip()


def _parse_bool(answer: str) -> bool | None:
    upper = answer.upper()
    first = upper.split()[0] if upper else ""
    if first.startswith("YES"):
        return True
    if first.startswith("NO"):
        return False
    return None


async def check_ollama() -> bool:
    """Проверяет, что Ollama запущена и модель скачана."""
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(f"{OLLAMA_BASE}/api/tags", timeout=5) as response:
                if response.status != 200:
                    print(f"⚠️ Ollama: /api/tags вернул {response.status}")
                    return False
                data = await response.json()
                models = [m.get("name", "").split(":")[0] for m in data.get("models", [])]
                if OLLAMA_MODEL.split(":")[0] not in models:
                    print(f"⚠️ Модель «{OLLAMA_MODEL}» не найдена. Установите: ollama pull {OLLAMA_MODEL}")
                    print(f"   Доступные модели: {', '.join(models) or 'нет'}")
                    return False
                print(f"Ollama ok, модель: {OLLAMA_MODEL}")
                return True
    except Exception as e:
        print(f"⚠️ Ollama не запущена ({OLLAMA_BASE}): {e}")
        print("   Установите с https://ollama.com и выполните: ollama pull llama3")
        print("   Или в .env: ENABLE_AI_FILTER=false")
        return False


async def _ask_ollama(prompt: str, system: str, model=None, schema=None) -> str:
    chat_payload = {
        "model": model or OLLAMA_MODEL,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": prompt},
        ],
        "stream": False,
        "options": {"temperature": 0.1, "num_ctx": 16384, "num_predict": 1800},
    }
    generate_payload = {
        "model": model or OLLAMA_MODEL,
        "prompt": prompt,
        "system": system,
        "stream": False,
        "options": {"temperature": 0.1, "num_ctx": 16384, "num_predict": 1800},
    }

    if schema:
        chat_payload["format"] = schema
        generate_payload["format"] = schema
    async with aiohttp.ClientSession() as session:
        for url, payload in (
            (f"{OLLAMA_BASE}/api/chat", chat_payload),
            (f"{OLLAMA_BASE}/api/generate", generate_payload),
        ):
            try:
                async with session.post(url, json=payload, timeout=aiohttp.ClientTimeout(total=600)) as response:
                    if response.status == 404:
                        continue
                    response.raise_for_status()
                    data = await response.json()
                    if data.get("done_reason") == "length":
                        raise ValueError("Ответ Ollama обрезан")
                    return _parse_answer(data)
            except aiohttp.ClientResponseError:
                continue
    raise ConnectionError(f"Ollama не отвечает на {OLLAMA_BASE}/api/chat или /api/generate")


async def is_vacancy_suitable(vacancy_title: str, vacancy_description: str) -> bool:
    prompt = f"""оцени подходит ли вакансия кандидату. ответь одним словом: YES или NO.

профиль:
{candidate_context()}

подходит YES если это:
- интернет digital performance crm маркетолог head of growth
- маркетолог с упором на трафик директ таргет лиды crm retention аналитику воронки
- руководитель маркетинга cmo head of marketing
- зарплата соответствует ожиданиям кандидата

не подходит NO если:
- зарплата явно ниже 60000 руб без бонусов
- стажировка junior с обучением без опыта ассистент
- любая вакансия smm смм контент контент-маркетинг рилсы reels сторис соцсети копирайтинг блог ugc tiktok
- даже если рядом написано маркетолог performance или digital
- упоминание контента как второстепенной задачи в performance или crm вакансии само по себе не NO
- маркетплейсы wildberries ozon как основная задача
- продажи холодные звонки без маркетинга
- арбитраж гемблинг крипта
- дизайн hr админ не маркетинг
- product manager без маркетинга
- оперативный директор

если вакансия про контент или smm и есть сомнение — NO
если сомневаешься между YES и NO по другой причине — YES

вакансия: {vacancy_title}
описание: {vacancy_description[:3500]}

ответ одним словом: YES или NO
"""

    try:
        answer = await _ask_ollama(prompt, "отвечай только YES или NO.")
        verdict = _parse_bool(answer)
        if verdict is True:
            return True
        if verdict is False:
            print(f"   ИИ: NO — {answer[:120]}")
            return False
        print(f"   ИИ: неясный ответ «{answer[:120]}» — {'пропускаем' if AI_FAIL_OPEN else 'отклоняем'}")
        return AI_FAIL_OPEN
    except Exception as e:
        print(f"⚠️ Ollama недоступна: {e}")
        if AI_FAIL_OPEN:
            print("   Пропускаем ИИ-фильтр, ориентируемся только на название.")
            return True
        return False
