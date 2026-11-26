import asyncio
import signal
import os
from config import ENABLE_SEARCH, ENABLE_CHATS, ENABLE_FORMS, LOOP_INTERVAL_MINUTES, STAGE_TIMEOUT_SECONDS
from storage.db import init_db
from hh.client import HHAgent
from hh.limits import HHResponseLimit, active as response_limit_active
from hh.captcha import HHNeedsAttention, PAUSE_FILE
from agent.notify import notify

async def run_agent(stop_event, once=False):
    agent = HHAgent()
    try:
        await agent.start()
        while not stop_event.is_set():
            logged_in = False
            recovery_attempted = PAUSE_FILE.exists()
            if recovery_attempted:
                from agent.telegram_captcha import recover
                try:
                    await recover(agent.session, stop_event)
                except HHNeedsAttention:
                    await agent.session.save_session()
                except Exception as error:
                    # Do not print request URLs: Telegram URLs contain the token.
                    await notify(f'Восстановление через Telegram остановлено: {type(error).__name__}. Пауза HH сохранена.')
            if not PAUSE_FILE.exists():
                try:
                    logged_in = await agent.login()
                except HHNeedsAttention:
                    await agent.session.save_session()
                except Exception as error:
                    await notify(f'Не удалось проверить вход HH: {type(error).__name__}; повтор позже')
            # Applications first; messages/forms follow the limit or exhausted search.
            stages = []
            if logged_in:
                from storage.db import get_forms_by_status
                from forms.runner import _handle
                for ready in get_forms_by_status('ready', 50):
                    if ready['kind'] != 'hh_response':
                        await _handle(agent.session, ready, notify)
                from hh.reconcile import reconcile
                try:
                    await reconcile(agent.session)
                except HHNeedsAttention:
                    continue
            if logged_in and ENABLE_SEARCH and not response_limit_active():
                stages.append(('поиск', lambda: agent.run_search_cycle(notify), True))
            if logged_in and ENABLE_CHATS:
                stages.append(('чаты', lambda: agent.check_chats(notify), True))
            if ENABLE_FORMS and logged_in:
                stages.append(('анкеты', lambda: agent.process_forms(notify), False))
            for stage_index, (name, stage, needs_hh) in enumerate(stages):
                if stop_event.is_set():
                    break
                if needs_hh and PAUSE_FILE.exists():
                    continue
                try:
                    async with asyncio.timeout(None if name == 'поиск' else STAGE_TIMEOUT_SECONDS) as stage_budget:
                        await stage()
                except HHResponseLimit:
                    await agent.session.save_session()
                    await notify('HH сообщил о лимите откликов. Перехожу к чатам и анкетам. Новые отклики повторно проверю через 24 часа.')
                except HHNeedsAttention:
                    if name == 'поиск':
                        break
                except Exception as error:
                    remaining = [item[0] for item in stages[stage_index + 1:] if not item[2] or not PAUSE_FILE.exists()]
                    next_step = ('Далее: ' + ', '.join(remaining) + '.') if remaining else f'Следующий цикл через {LOOP_INTERVAL_MINUTES} мин.'
                    reason = (f'истёк общий лимит этапа {STAGE_TIMEOUT_SECONDS // 60} мин.' if stage_budget.expired() else 'истекло время ожидания отдельной операции') if isinstance(error, TimeoutError) else type(error).__name__
                    if name == 'поиск':
                        next_step = f'Повтор поиска через {LOOP_INTERVAL_MINUTES} мин.; лимит HH не подтверждён.'
                    await notify(f'Этап «{name}» прерван: {reason}. {next_step}')
                    if name == 'поиск':
                        break
            if not PAUSE_FILE.exists():
                await agent.session.save_session()
            if once:
                break
            if PAUSE_FILE.exists() and not recovery_attempted:
                # A newly detected challenge is handled immediately, outside the stage timeout.
                continue
            try:
                from storage.db import get_forms_by_status
                for _ in range(max(1, LOOP_INTERVAL_MINUTES) * 6):
                    if get_forms_by_status('ready', 1):
                        break
                    try:
                        await asyncio.wait_for(stop_event.wait(), timeout=10)
                        break
                    except asyncio.TimeoutError:
                        pass
            except asyncio.TimeoutError:
                pass
    finally:
        try:
            if agent.session.context:
                await agent.session.save_session()
        finally:
            await agent.stop()

async def main(once=False):
    init_db()
    stop = asyncio.Event()
    current = asyncio.current_task()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, current.cancel)
    try:
        if not once and os.getenv('TELEGRAM_BOT_TOKEN') and os.getenv('TELEGRAM_CHAT_ID'):
            from agent.control import serve
            await serve(run_agent)
        else:
            from agent.control import DISABLED
            if not DISABLED.exists():
                await run_agent(stop, once)
    except asyncio.CancelledError:
        pass
