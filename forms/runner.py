"""Заполнение очереди анкет с сохранением намерения отправки и проверкой результата."""
import asyncio
import os
import aiohttp
from playwright.async_api import Page
from config import FORMS_MAX_PER_CYCLE, FORMS_SHOTS_DIR, FORMS_AUTO_SUBMIT
from ai.form_answers import answer_fields, load_profile
from forms.extract import (
    collect_errors, extract_form, fill_field, find_nav_button, prepare_page, toggle_consent,
)
from storage.db import get_forms_by_status, update_form

MAX_PAGES = 10
_profile_warned = False


def _key(page_no: int, field: dict) -> str:
    return f"{page_no}|{field['type']}|{field['label']}"


def is_empty(value) -> bool:
    return value in (None, "", [])


async def run_form(page: Page, form: dict, auto_submit: bool = False) -> dict:
    """Проходит форму постранично; auto_submit включает подтверждаемую отправку.

    Сохранённые ответы (form['answers']) вписываются как есть, на новые поля
    отвечает модель. Возвращает {status, note, answers, shots}.
    """
    os.makedirs(FORMS_SHOTS_DIR, mode=0o700, exist_ok=True)
    stored = {a["key"]: a for a in form["answers"]}
    answers: list[dict] = []
    shots: list[str] = []

    def result(status: str, note: str = "") -> dict:
        return {"status": status, "note": note, "answers": answers, "shots": shots}

    async def shot(name: str):
        path = os.path.join(FORMS_SHOTS_DIR, f"form{form['id']}_{name}.png")
        try:
            await page.screenshot(path=path, full_page=True)
            os.chmod(path, 0o600)
            shots.append(path)
            # Fixed-height questionnaires scroll inside a panel, not the document.
            inner_scroll = await page.evaluate("""() => [...document.querySelectorAll('*')].some(e =>
                e.clientHeight > 100 && e.scrollHeight > e.clientHeight + 100 &&
                ['auto','scroll'].includes(getComputedStyle(e).overflowY))""")
            if inner_scroll and await page.locator('[data-hhf]').count():
                await page.locator('[data-hhf]').last.scroll_into_view_if_needed()
                bottom = os.path.join(FORMS_SHOTS_DIR, f"form{form['id']}_{name}_bottom.png")
                await page.screenshot(path=bottom, full_page=True)
                os.chmod(bottom, 0o600)
                shots.append(bottom)
        except Exception:
            pass

    await page.goto(form["url"], wait_until="domcontentloaded", timeout=60000)
    try:
        await page.wait_for_load_state("networkidle", timeout=15000)
    except Exception:
        pass
    if await submission_confirmed(page):
        return result("manual", "Страница уже содержит подтверждение: проверьте предыдущую отправку")
    if "accounts.google.com" in page.url or "ServiceLogin" in page.url:
        return result("manual", "форма требует входа в Google-аккаунт")

    prev_signature = None
    for page_no in range(MAX_PAGES):
        await prepare_page(page)
        info = await extract_form(page)
        fields = info["fields"]
        signature = [f["label"] for f in fields]
        if prev_signature is not None and signature == prev_signature and fields:
            await shot(f"p{page_no}_stuck")
            errors = "; ".join(await collect_errors(page))
            return result("needs_input", "форма не пускает дальше"
                          + (f": {errors}" if errors else " — проверьте ответы на скриншоте"))
        prev_signature = signature

        if info["captcha"]:
            await shot(f"p{page_no + 1}")
            return result("manual", "на форме капча")
        if page_no == 0 and not fields:
            return result("not_form" if form["kind"] == "other" else "manual",
                          "на странице не нашлось полей формы")
        if any(f["type"] == "file" and f["required"] for f in fields) and not os.getenv("RESUME_UPLOAD_FILE"):
            await shot(f"p{page_no + 1}")
            return result("manual", "нужно приложить файл")
        unknown = [f["label"][:60] for f in fields if f["type"] == "unknown" and f["required"]]
        if unknown:
            await shot(f"p{page_no + 1}")
            return result("manual", "обязательное поле нестандартного вида: " + "; ".join(unknown))

        todo = [f for f in fields if _key(page_no, f) not in stored]
        generated = await answer_fields(todo, info, form) if todo else {}
        for field in fields:
            if field['type'] == 'file' and 'резюме' in field['label'].lower():
                from pathlib import Path
                from config import ROOT_DIR
                path = Path(os.getenv('RESUME_UPLOAD_FILE', ''))
                if not path.is_absolute():
                    path = Path(ROOT_DIR) / path
                if path.is_file():
                    generated[field['id']] = str(path)
                    stored.pop(_key(page_no, field), None)

        missing = []
        for field in fields:
            key = _key(page_no, field)
            entry = dict(stored.get(key) or {"source": "llm", "value": generated.get(field["id"])})
            entry.update(
                key=key, page=page_no, label=field["label"], type=field["type"],
                options=field["options"], required=field["required"],
            )
            entry["error"] = await fill_field(page, field, entry["value"])
            if field["required"] and (is_empty(entry["value"]) or entry["error"]):
                missing.append(entry)
            answers.append(entry)
            await asyncio.sleep(0.2)

        await shot(f"p{page_no + 1}")
        progress = dict(stored)
        progress.update({a['key']: a for a in answers})
        update_form(form['id'], answers=list(progress.values()))
        if missing:
            names = "; ".join(m["label"][:60] for m in missing)
            return result("needs_input", f"не заполнены обязательные поля: {names}")

        kind, button = await find_nav_button(page)
        if kind == "submit":
            # Опрос может подгрузиться позже и заменить «Отправить» на «Пройти опрос» (FriendWork)
            await page.wait_for_timeout(3000)
            kind, button = await find_nav_button(page)
        if kind == "next":
            await button.click()
            await page.wait_for_timeout(2500)
            continue
        if kind == "submit":
            # Последняя страница: дальше только «Отправить» — это делает человек
            errors = await collect_errors(page)
            if errors:
                return result("needs_input", "; ".join(errors))
            if not auto_submit:
                return result("filled")
            # Save intent BEFORE the irreversible click. An interruption must not duplicate it.
            update_form(form["id"], status="submitting", answers=answers)
            try:
                await button.click(timeout=10000)
                for _ in range(20):
                    await page.wait_for_timeout(500)
                    if await submission_confirmed(page):
                        await shot("submitted")
                        return result("submitted")
            except Exception:
                pass
            await shot("uncertain")
            return result("uncertain", "Нет подтверждения отправки; проверьте вручную, автоматического повтора не будет")
        return result("manual", "не нашли кнопку «Далее» или «Отправить»")
    return result("manual", f"больше {MAX_PAGES} страниц")


async def _same_page(page: Page, signature: list[str]) -> bool:
    try:
        info = await extract_form(page)
    except Exception:
        return False
    return [f["label"] for f in info["fields"]] == signature


async def process_forms(session, notify):
    """Обрабатывает новые анкеты; неопределённые отправки не повторяет."""
    global _profile_warned
    if load_profile() is None:
        if not _profile_warned:
            print("⚠️ Нет profile.yaml — анкеты не заполняются. Скопируйте profile.example.yaml.")
            _profile_warned = True
        return

    from agent.form_dialog import ask_missing
    for pending in get_forms_by_status('needs_input', 500):
        await ask_missing(pending)
    processed = 0
    for form in get_forms_by_status("ready", 500) + get_forms_by_status("new", 500):
        if form["kind"] == "hh_response":
            from hh.captcha import PAUSE_FILE
            if PAUSE_FILE.exists():
                continue
            from hh.vacancy import process_vacancy
            await process_vacancy(session, form["vacancy_title"], form["url"], notify)
            processed += 1
            if processed >= FORMS_MAX_PER_CYCLE:
                break
            continue
        await _handle(session, form, notify)
        processed += 1
        if processed >= FORMS_MAX_PER_CYCLE:
            break


async def _handle(session, form: dict, notify):
    from storage.db import vacancy_description
    form["vacancy_description"] = vacancy_description(form.get("vacancy_url") or "")
    title = f"#{form['id']} {form['vacancy_title'] or ''} ({form['company'] or ''})"
    print(f"📋 Анкета {title}: {form['url']}")
    page = await session.new_page()
    try:
        res = await run_form(page, form, auto_submit=FORMS_AUTO_SUBMIT)
    except (aiohttp.ClientError, TimeoutError) as e:
        print(f"   ⚠️ Ollama недоступна ({e}) — попробуем в следующем цикле.")
        return
    except Exception as e:
        print(f"   ❌ Ошибка анкеты: {e}")
        update_form(form["id"], status="failed", note=str(e)[:500])
        return
    finally:
        await page.close()

    status, note = res["status"], res["note"]
    # Пустой список ответов не затирает сохранённые (форма могла не открыться)
    update_form(form["id"], status=status, answers=res["answers"] or None, note=note)
    if status == 'needs_input':
        from agent.form_dialog import ask_missing
        from storage.db import get_form
        await ask_missing(get_form(form['id']))
    else:
        print(f"Анкета {title}: {status}. {note}", flush=True)


async def submission_confirmed(page):
    import re
    marker = page.get_by_text(re.compile(
        r"ответы? (?:успешно )?(?:записан|отправлен|сохранён)|анкета (?:успешно )?отправлена|"
        r"your response has been recorded|thank you for (?:submitting|completing)|"
        r"форма успешно отправлена|информацию приняли", re.I))
    for i in range(await marker.count()):
        if await marker.nth(i).is_visible():
            return True
    return False
