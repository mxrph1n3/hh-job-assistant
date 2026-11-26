"""Inspect responses, or explicitly retry an unconfirmed attempt after checking HH."""
import argparse
from storage.db import init_db, _connect
from hh.captcha import PAUSE_FILE

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['status', 'retry'])
    parser.add_argument('vacancy_id', nargs='?')
    args = parser.parse_args()
    init_db()
    with _connect() as conn:
        if args.command == 'status':
            print('HH: ' + ('приостановлен, требуется --resolve' if PAUSE_FILE.exists() else 'не приостановлен'))
            for row in conn.execute('SELECT id, title, status, letter_status FROM applied_jobs ORDER BY applied_at DESC LIMIT 50'):
                print(f"{row['id']} {row['status']} / письмо: {row['letter_status']}: {row['title']}")
            return
        if not args.vacancy_id:
            parser.error('Укажите ID вакансии, предварительно проверив отсутствие отклика на HH')
        row = conn.execute('SELECT status FROM applied_jobs WHERE id=?', (args.vacancy_id,)).fetchone()
        if not row or row['status'] not in ('submitting', 'uncertain'):
            raise SystemExit('Повтор разрешён только для неподтверждённой отправки')
        conn.execute('DELETE FROM applied_jobs WHERE id=?', (args.vacancy_id,))
        conn.execute("UPDATE forms SET status='new' WHERE kind='hh_response' AND vacancy_url LIKE ? AND status IN ('submitting', 'uncertain')", ('%/vacancy/' + args.vacancy_id,))
        print('Попытка разблокирована; вакансия будет обработана при следующем обнаружении.')

if __name__ == '__main__':
    main()
