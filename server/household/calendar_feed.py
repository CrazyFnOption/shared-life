"""Read-only calendar links bound to one account, scope and restore generation."""

from datetime import UTC, date, datetime, timedelta
import hashlib
import re
import secrets
from uuid import NAMESPACE_URL, uuid5

from fastapi import Request, Response
from pydantic import BaseModel, StrictBool

from server.accounting import families
from server.memos import calendar, events, service


MANAGEMENT_PATH = '/api/v2/calendar-subscription'
FEED_PATH = '/api/calendar-feed'
FEED_TITLE = '同在提醒'
MAX_LOOKAHEAD_DAYS = 365
TOKEN = re.compile('[A-Za-z0-9_-]{43}')
PRIVATE_HEADERS = {'Referrer-Policy': 'no-referrer', 'X-Content-Type-Options': 'nosniff'}


def migrate(db):
    db.execute('''CREATE TABLE calendar_subscriptions (
        user_id TEXT NOT NULL REFERENCES users(id),
        scope TEXT NOT NULL CHECK(scope IN ('private', 'shared')),
        namespace TEXT NOT NULL,
        relation_epoch INTEGER NOT NULL,
        restore_id TEXT NOT NULL,
        token_hash TEXT NOT NULL UNIQUE,
        include_title INTEGER NOT NULL CHECK(include_title IN (0, 1)),
        PRIMARY KEY (user_id, scope, namespace),
        CHECK((scope='private' AND namespace=user_id AND relation_epoch=0)
            OR (scope='shared' AND relation_epoch>0))
    )''')


class CalendarSettings(BaseModel):
    include_title: StrictBool = False


def digest(token):
    return hashlib.sha256(token.encode('ascii')).hexdigest()


def subscription_key(src):
    return src['user_id'], src['scope'], service.namespace(src)


def subscription_source(db, row):
    if row is None:
        return None
    if row['restore_id'] != db.execute('SELECT restore_id FROM app_state WHERE singleton=1').fetchone()[0]:
        return None
    if row['scope'] == 'shared':
        member = families.relation(db, row['user_id'], row['namespace'])
        if not member or member['relation_epoch'] != row['relation_epoch'] or not db.execute(
            'SELECT 1 FROM families WHERE id=? AND archived=0', (row['namespace'],)
        ).fetchone():
            return None
    elif row['namespace'] != row['user_id'] or row['relation_epoch'] != 0:
        return None
    return {
        'user_id': row['user_id'], 'scope': row['scope'], 'restore_id': row['restore_id'],
        'family_id': row['namespace'] if row['scope'] == 'shared' else None,
        'relation_epoch': row['relation_epoch'],
    }


def reminder_rows(db, src, include_title, now):
    """Project bounded, pending reminders at their actual per-recipient clock."""
    today = calendar.local_time(now).date()
    start = max(today, date(1901, 1, 1))
    end = min(today + timedelta(days=MAX_LOOKAHEAD_DAYS), date(2099, 12, 31))
    if end < start:
        return []
    user_id, scope, namespace = subscription_key(src)
    result = []
    for row in db.execute('''SELECT * FROM memos WHERE scope=? AND namespace=? AND deleted=0
        AND (archived=0 OR (completed=1 AND recurrence_json IS NOT NULL)) AND reminders_json!='[]' ''',
        (scope, namespace)):
        record = service.memo_dto(db, row)
        effective = {rule['id']: events.rule_effective_at(db, record, rule) for rule in record['reminders']}
        for instance in calendar.personal_occurrences(db, record, src, start, end, effective):
            uid = uuid5(NAMESPACE_URL, f'shared-life/calendar/{src["restore_id"]}/{user_id}/{scope}'
                        f'/{namespace}/{src["relation_epoch"]}/{row["id"]}/{instance["occurrence_at"]}')
            result.append({'uid': str(uid), 'title': row['title'] if include_title else FEED_TITLE,
                           'starts_at': instance['delivery_at'], 'updated_at': row['updated_at'], 'version': row['version']})
    return sorted(result, key=lambda item: (item['starts_at'], item['uid']))


def ical_text(value):
    value = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]', '', value)
    return (value.replace('\\', '\\\\').replace('\r\n', '\n').replace('\r', '\n')
            .replace('\n', '\\n').replace(',', '\\,').replace(';', '\\;'))


def fold(line):
    output = []
    width = 0
    for char in line:
        length = len(char.encode('utf-8'))
        if width + length > 75:
            output.append('\r\n ')
            width = 1
        output.append(char)
        width += length
    return ''.join(output)


def ical_time(value):
    return calendar.local_time(value).astimezone(UTC).strftime('%Y%m%dT%H%M%SZ')


def icalendar(rows):
    lines = ['BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//Shared Life//Calendar Feed//ZH-CN',
             'CALSCALE:GREGORIAN', f'NAME:{FEED_TITLE}', f'X-WR-CALNAME:{FEED_TITLE}']
    if not rows:
        # An iCalendar body requires a component. Use UTC without inventing a reminder.
        lines.extend(['BEGIN:VTIMEZONE', 'TZID:Etc/UTC', 'BEGIN:STANDARD', 'DTSTART:19010101T000000',
                      'TZOFFSETFROM:+0000', 'TZOFFSETTO:+0000', 'END:STANDARD', 'END:VTIMEZONE'])
    for row in rows:
        lines.extend(['BEGIN:VEVENT', f'UID:{row["uid"]}@shared-life',
                      f'DTSTAMP:{ical_time(row["updated_at"])}', f'DTSTART:{ical_time(row["starts_at"])}',
                      f'SEQUENCE:{row["version"]}', 'TRANSP:TRANSPARENT', 'CLASS:PRIVATE',
                      fold(f'SUMMARY:{ical_text(row["title"])}'), 'END:VEVENT'])
    return '\r\n'.join((*lines, 'END:VCALENDAR', ''))


def current_time(db):
    return datetime.fromtimestamp(db.execute('SELECT app_now()').fetchone()[0], UTC)


def register_routes(app, Database, ExpectedUser):
    @app.get(MANAGEMENT_PATH)
    def status(db: Database, user: ExpectedUser):
        db.execute('BEGIN')
        src = service.source(db, user['id'])
        row = db.execute('SELECT * FROM calendar_subscriptions WHERE user_id=? AND scope=? AND namespace=?',
                         subscription_key(src)).fetchone()
        active = subscription_source(db, row) is not None
        db.commit()
        return {'active': active, 'include_title': active and bool(row['include_title'])}

    @app.post(MANAGEMENT_PATH + '/preview')
    def preview(body: CalendarSettings, db: Database, user: ExpectedUser):
        db.execute('BEGIN')
        src = service.source(db, user['id'])
        rows = reminder_rows(db, src, body.include_title, current_time(db))
        db.commit()
        return {'count': len(rows), 'items': [{key: row[key] for key in ('title', 'starts_at')} for row in rows[:3]]}

    @app.put(MANAGEMENT_PATH)
    def issue(body: CalendarSettings, request: Request, db: Database, user: ExpectedUser):
        # The shared API middleware only accepts origins from the configured allowlist.
        origin = request.headers.get('origin', '')
        if not origin.startswith('https://'):
            service.fail('calendar_https_required', 422)
        db.execute('BEGIN IMMEDIATE')
        src = service.source(db, user['id'])
        token = secrets.token_urlsafe(32)
        db.execute('''INSERT INTO calendar_subscriptions(user_id, scope, namespace, relation_epoch,
            restore_id, token_hash, include_title) VALUES(?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(user_id, scope, namespace) DO UPDATE SET relation_epoch=excluded.relation_epoch,
              restore_id=excluded.restore_id, token_hash=excluded.token_hash, include_title=excluded.include_title''',
            (*subscription_key(src), src['relation_epoch'], src['restore_id'], digest(token), body.include_title))
        db.commit()
        return {'active': True, 'include_title': body.include_title, 'url': f'{origin}{FEED_PATH}/{token}.ics'}

    @app.delete(MANAGEMENT_PATH, status_code=204)
    def revoke(db: Database, user: ExpectedUser):
        db.execute('BEGIN IMMEDIATE')
        src = service.source(db, user['id'])
        db.execute('DELETE FROM calendar_subscriptions WHERE user_id=? AND scope=? AND namespace=?', subscription_key(src))
        db.commit()

    @app.api_route(FEED_PATH + '/{token}.ics', methods=['GET', 'HEAD'])
    def feed(token: str, db: Database):
        if TOKEN.fullmatch(token):
            db.execute('BEGIN')
            row = db.execute('SELECT * FROM calendar_subscriptions WHERE token_hash=?', (digest(token),)).fetchone()
            src = subscription_source(db, row)
            if src is not None:
                rows = reminder_rows(db, src, bool(row['include_title']), current_time(db))
                db.commit()
                return Response(icalendar(rows), media_type='text/calendar', headers=PRIVATE_HEADERS)
            db.commit()
        return Response(status_code=404, headers=PRIVATE_HEADERS)
