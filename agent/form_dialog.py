"""Durable, owner-only Telegram replies to individual missing form fields."""
import json
from storage.db import _connect, get_form, update_form

def init():
    with _connect() as c:
        c.execute('CREATE TABLE IF NOT EXISTS form_questions (message_id INTEGER PRIMARY KEY, form_id INTEGER, field_key TEXT, answered INTEGER DEFAULT 0)')

async def ask_missing(form):
    from agent.control import ACTIVE
    if ACTIVE is None:
        return
    init()
    for a in form['answers']:
        if not a.get('required') or a.get('value') not in (None, '', []) or a.get('type') in ('file','unknown'):
            continue
        with _connect() as c:
            exists=c.execute('SELECT 1 FROM form_questions WHERE form_id=? AND field_key=? AND answered=0',(form['id'],a['key'])).fetchone()
        if exists:continue
        options='\nВарианты: '+ '; '.join(a.get('options',[])) if a.get('options') else ''
        message=await ACTIVE.telegram.call('sendMessage',chat_id=ACTIVE.telegram.chat,
            text=(f"Анкета #{form['id']} — {form['company'] or form['vacancy_title']}\n\n{a['label']}{options}\n\nОтветьте на это сообщение. После получения недостающих ответов бот заполнит и отправит анкету.")[:4000],
            reply_markup={'force_reply':True,'selective':True})
        with _connect() as c:
            c.execute('INSERT INTO form_questions(message_id,form_id,field_key) VALUES (?,?,?)',(message['message_id'],form['id'],a['key']))

async def handle_reply(telegram,update):
    m=update.get('message',{});chat=m.get('chat',{});sender=m.get('from',{})
    if chat.get('type')!='private' or str(chat.get('id'))!=str(telegram.chat) or str(sender.get('id'))!=str(telegram.chat) or sender.get('is_bot') or m.get('forward_origin') or not m.get('text'):return False
    init()
    with _connect() as c:
        row=c.execute('SELECT * FROM form_questions WHERE message_id=?',(m.get('reply_to_message',{}).get('message_id'),)).fetchone()
    if row is None:return False
    if row['answered']:return True
    form=get_form(row['form_id'])
    if not form or form['status'] not in ('needs_input','new','ready'):
        await telegram.call('sendMessage',chat_id=telegram.chat,text='Эта анкета уже не ожидает ответа. Повторная отправка не выполняется.')
        return True
    from forms.review import apply_fix,has_missing_required
    from ai.voice import check_masculine
    number=next((i for i,a in enumerate(form['answers'],1) if a['key']==row['field_key']),None)
    if number is None:return True
    try:
        check_masculine(m['text'])
        answers,error=apply_fix(form,number,m['text'])
        if error:raise ValueError(error)
        if answers[number-1]['value'] in (None,'',[]):raise ValueError('Нужен непустой ответ на обязательный вопрос.')
    except ValueError as e:
        await telegram.call('sendMessage',chat_id=telegram.chat,text='Уточните ответ на исходное сообщение: '+str(e)[:1000]);return True
    ready=not has_missing_required(answers)
    # Answer and consumed question are committed together, before acknowledging.
    with _connect() as c:
        c.execute('UPDATE forms SET answers_json=?,status=?,updated_at=CURRENT_TIMESTAMP WHERE id=?',(json.dumps(answers,ensure_ascii=False),'ready' if ready else 'needs_input',form['id']))
        c.execute('UPDATE form_questions SET answered=1 WHERE message_id=?',(row['message_id'],))
    await telegram.call('sendMessage',chat_id=telegram.chat,text='Ответ сохранён. '+('Анкета готова к продолжению и отправке.' if ready else 'Жду ответы на остальные вопросы этой анкеты.'))
    return True
