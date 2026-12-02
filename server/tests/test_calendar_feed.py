"""Calendar bearer URL contract, using only isolated fictional accounts and files."""

from datetime import timedelta
import hashlib
from urllib.parse import urlsplit
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest

from server.accounting.db import connect
from server.api.app import create_app
from server.automation.backups import backup, restore
from server.household.calendar_feed import MANAGEMENT_PATH
from server.memos import calendar
from server.tests.test_memo_lifecycle import clock, generate
from server.tests.test_memos import op, saved
from server.tests.test_multi_family import create, headers, join, management


ORIGIN = 'https://calendar-fixture.test:8443'


@pytest.fixture
def calendar_app(tmp_path):
    path = tmp_path / 'calendar.sqlite3'
    app = create_app(path, allowed_origins=[ORIGIN, 'http://localhost:8765'])
    clients = []
    for name in ('calendar-first', 'calendar-second', 'calendar-third'):
        client = TestClient(app, base_url=ORIGIN, headers={'X-App-Request': 'shared-expense'})
        response = client.post('/api/auth/register', json={
            'username': name, 'display_name': name, 'password': 'fictional-test-password',
        })
        assert response.status_code == 200, response.text
        client.headers.update({'X-App-Protocol': '2', 'X-Expected-User': response.json()['user']['id']})
        client.headers['X-Restore-Id'] = client.get('/api/context').json()['restore_id']
        clients.append(client)
    with TestClient(app, base_url=ORIGIN) as reader:
        yield path, app, clients, reader
    for client in clients:
        client.close()


def set_clock(monkeypatch, app, at):
    clock(monkeypatch, at)
    monkeypatch.setattr(app.state.worker, 'clock', lambda: at)


def issue(client, family=None, *, titles=False):
    response = client.put(MANAGEMENT_PATH, headers={**headers(client, family), 'Origin': ORIGIN},
                          json={'include_title': titles})
    assert response.status_code == 200, response.text
    url = response.json()['url']
    assert url.startswith(ORIGIN + '/api/calendar-feed/')
    assert response.headers['Cache-Control'] == 'no-store'
    assert response.headers['X-Relation-Epoch'] == headers(client, family)['X-Relation-Epoch']
    return url


def add_memo(client, title, reminders, *, family=None, **changes):
    data = {'title': title, 'body_markdown': 'fixture body https://fixture.test/', 'reminders': reminders, **changes}
    return saved(op(client, 'memo', str(uuid4()), 'create', data, fid=family))


def rule(at, recipients=()):
    return {'id': str(uuid4()), 'at': at.isoformat(), 'recipient_ids': list(recipients), 'all_members': not recipients}


def ical_events(response):
    assert response.status_code == 200, response.text
    assert response.headers['content-type'] == 'text/calendar; charset=utf-8'
    assert response.headers['cache-control'] == 'no-store'
    assert response.headers['referrer-policy'] == 'no-referrer'
    assert all(len(line) <= 75 for line in response.content.split(b'\r\n'))
    text = response.text.replace('\r\n ', '')
    assert text.startswith('BEGIN:VCALENDAR\r\n') and text.endswith('END:VCALENDAR\r\n')
    assert not any(line.startswith(('BEGIN:VALARM', 'DESCRIPTION:', 'ATTACH:', 'URL:')) for line in text.splitlines())
    assert 'fixture body' not in text
    return [dict(line.split(':', 1) for line in body.split('\r\n') if ':' in line)
            for body in text.split('BEGIN:VEVENT\r\n')[1:]]


def test_link_privacy_scope_hash_only_and_replacement(calendar_app, monkeypatch):
    path, app, (first, second, third), reader = calendar_app
    family = create(first, 'fixture household one')
    other = create(third, 'fixture household two')
    join(first, second, family)
    join(third, first, other)
    at = calendar.anchor('2090-06-05', '09:00')
    set_clock(monkeypatch, app, at - timedelta(hours=1))
    first_id, second_id = (c.headers['X-Expected-User'] for c in (first, second))
    # Two rules at the same clock with disjoint recipients each yield one event.
    title = '轮到我,备忘;测试\\标题\r\nATTACH:假附件' + '长' * 40
    contents = b'private fixture attachment'
    add_memo(first, title, [rule(at, [first_id]), rule(at, [second_id])], family=family, attachments=[{
        'id': str(uuid4()), 'kind': 'file', 'name': 'fixture-hidden.bin', 'mime_type': 'application/octet-stream',
        'size_bytes': len(contents), 'sha256': hashlib.sha256(contents).hexdigest(),
    }])
    add_memo(first, '同家另一位的独享提醒', [rule(at + timedelta(hours=1), [second_id])], family=family)
    add_memo(first, '第一人的私人提醒', [rule(at + timedelta(hours=2))])
    add_memo(second, '第二人的私人提醒', [rule(at + timedelta(hours=3))])
    add_memo(first, '另一户的提醒', [rule(at + timedelta(hours=4))], family=other)
    add_memo(first, '一年期外不出现', [rule(at + timedelta(days=366))], family=family)

    assert reader.get(MANAGEMENT_PATH).status_code == 401
    assert reader.get('/api/calendar-feed/invalid.ics').status_code == 404
    assert first.put(MANAGEMENT_PATH, headers={**headers(first, family), 'Origin': 'http://localhost:8765'},
                     json={}).json()['detail']['code'] == 'calendar_https_required'
    assert first.put(MANAGEMENT_PATH, headers={**headers(first, family), 'Origin': 'https://untrusted.invalid'},
                     json={}).status_code == 403
    status = first.get(MANAGEMENT_PATH, headers=headers(first, family))
    assert status.json() == {'active': False, 'include_title': False}
    preview = first.post(MANAGEMENT_PATH + '/preview', headers=headers(first, family), json={})
    assert preview.json() == {'count': 1, 'items': [{'title': '同在提醒', 'starts_at': at.isoformat()}]}
    assert first.get(MANAGEMENT_PATH, headers=headers(first, family)).json() == status.json()

    old = issue(first, family)
    fetched = reader.get(old)
    assert not fetched.request.headers.get('Cookie')
    assert reader.head(old).content == b''
    default = ical_events(fetched)
    assert len(default) == 1 and default[0]['SUMMARY'] == '同在提醒'
    assert default[0]['DTSTART'] == '20900605T010000Z'
    assert ical_events(reader.get(old)) == default
    private = issue(first, titles=True)
    partner = issue(second, family, titles=True)
    outside = issue(first, other, titles=True)
    replacement = issue(first, family, titles=True)
    assert old != replacement and reader.get(old).status_code == 404
    current = ical_events(reader.get(replacement))
    assert len(current) == 1 and current[0]['UID'] == default[0]['UID']
    assert current[0]['SUMMARY'] == r'轮到我\,备忘\;测试\\标题\nATTACH:假附件' + '长' * 40
    assert all(key not in current[0] for key in ('DESCRIPTION', 'ATTACH', 'URL', 'VALARM'))
    assert 'fixture-hidden.bin' not in reader.get(replacement).text
    assert [x['SUMMARY'] for x in ical_events(reader.get(partner))] == [current[0]['SUMMARY'], '同家另一位的独享提醒']
    assert [x['SUMMARY'] for x in ical_events(reader.get(private))] == ['第一人的私人提醒']
    assert [x['SUMMARY'] for x in ical_events(reader.get(outside))] == ['另一户的提醒']
    assert first.get(MANAGEMENT_PATH, headers=headers(first, family)).json() == {'active': True, 'include_title': True}
    assert first.get(MANAGEMENT_PATH, headers=headers(first, other)).json() == {'active': True, 'include_title': True}
    with connect(path) as db:
        stored = [row[0] for row in db.execute('SELECT token_hash FROM calendar_subscriptions')]
        raw = urlsplit(replacement).path.rsplit('/', 1)[1].removesuffix('.ics')
        assert len(raw) == 43 and len(stored) == 4
        assert raw not in stored and hashlib.sha256(raw.encode()).hexdigest() in stored
        assert db.execute('SELECT count(*) FROM memo_reminder_events').fetchone()[0] == 0
    assert first.delete(MANAGEMENT_PATH, headers=headers(first, family)).status_code == 204
    assert reader.get(replacement).status_code == 404 and reader.get(partner).status_code == 200
    assert reader.get(private).status_code == 200 and reader.get(outside).status_code == 200


def test_relationship_epoch_and_real_restore_invalidate_old_links(calendar_app, monkeypatch, tmp_path):
    path, app, (first, second, _), reader = calendar_app
    family = create(first, 'fixture household one')
    join(first, second, family)
    at = calendar.anchor('2090-06-05', '09:00')
    set_clock(monkeypatch, app, at - timedelta(hours=1))
    add_memo(first, '同一天重新加入', [rule(at), rule(at + timedelta(days=1))], family=family)
    original = issue(second, family)
    private = issue(second)
    set_clock(monkeypatch, app, at + timedelta(minutes=1))
    generate(path, at + timedelta(minutes=1))
    assert [x['DTSTART'] for x in ical_events(reader.get(original))] == ['20900605T010000Z', '20900606T010000Z']
    stale = headers(second, family)
    left = second.post(f'/api/v2/families/{family}/leave', headers=stale, json=management(second, family))
    assert left.status_code == 200, left.text
    assert reader.get(original).status_code == 404
    assert reader.get(private).status_code == 200
    join(first, second, family)
    assert headers(second, family)['X-Relation-Epoch'] != stale['X-Relation-Epoch']
    assert second.get(MANAGEMENT_PATH, headers=stale).json()['detail']['code'] == 'relation_changed'
    assert second.get(MANAGEMENT_PATH, headers=headers(second, family)).json()['active'] is False
    assert reader.get(original).status_code == 404
    current = issue(second, family)
    assert [x['DTSTART'] for x in ical_events(reader.get(current))] == ['20900606T010000Z']

    bundle = backup(path, tmp_path / 'calendar-backup')
    target = tmp_path / 'restored.sqlite3'
    restore(bundle, target, bundle / 'credentials.json')
    with TestClient(create_app(target, allowed_origins=[ORIGIN]), base_url=ORIGIN) as restored:
        assert restored.get(private).status_code == 404
        assert restored.get(current).status_code == 404
    assert reader.get(private).status_code == reader.get(current).status_code == 200


def test_snoozed_clock_carries_across_midnight_without_expanding_recipients(calendar_app, monkeypatch):
    path, app, (first, second, third), reader = calendar_app
    family = create(first, 'fixture snooze')
    join(first, second, family)
    at = calendar.anchor('2090-06-05', '23:45')
    set_clock(monkeypatch, app, at - timedelta(hours=1))
    item = add_memo(first, '稍后跨天', [rule(at)], family=family, recurrence={
        'frequency': 'daily', 'start_date': at.date().isoformat(), 'until': '2090-06-06',
    })
    first_url, second_url = issue(first, family), issue(second, family)
    original = ical_events(reader.get(first_url))[0]
    assert original['DTSTART'] == '20900605T154500Z'
    set_clock(monkeypatch, app, at + timedelta(minutes=1))
    generate(path, at + timedelta(minutes=1))
    message = first.get('/api/v2/memos/messages', headers=headers(first, family)).json()['messages'][0]
    join(first, third, family)
    third_url = issue(third, family)
    until = at + timedelta(hours=1)
    payload = {'message_id': message['id'], 'occurrence_at': at.isoformat(), 'until': until.isoformat()}
    snoozed = saved(op(first, 'memo', item['id'], 'snooze', payload, item['version'], family))
    assert snoozed['version'] == item['version'] + 1
    set_clock(monkeypatch, app, at + timedelta(minutes=30))
    first_events = ical_events(reader.get(first_url))
    assert [x['DTSTART'] for x in first_events] == ['20900605T164500Z', '20900606T154500Z']
    assert first_events[0]['UID'] == original['UID']
    assert [x['DTSTART'] for x in ical_events(reader.get(second_url))] == ['20900605T164500Z', '20900606T154500Z']
    assert [x['DTSTART'] for x in ical_events(reader.get(third_url))] == ['20900606T154500Z']
    done = saved(op(first, 'memo', item['id'], 'complete', {
        'completed': True, 'occurrence_at': at.isoformat(),
    }, snoozed['version'], family))
    assert done['reminder_occurrences'][0]['occurrence_at'] == at.isoformat()
    assert [x['DTSTART'] for x in ical_events(reader.get(first_url))] == ['20900606T154500Z']


def test_rotation_only_exports_active_turns_and_suspends_on_partner_leave(calendar_app, monkeypatch):
    _, app, (first, second, _), reader = calendar_app
    family = create(first, 'fixture rotation')
    join(first, second, family)
    at = calendar.anchor('2090-06-05', '21:00')
    set_clock(monkeypatch, app, at - timedelta(minutes=5))
    item = add_memo(first, '轮换照顾宠物', [rule(at)], family=family,
                    rotation_first_id=first.headers['X-Expected-User'], recurrence={
                        'frequency': 'daily', 'start_date': '2090-06-05', 'until': '2090-06-07',
                    })
    first_url = issue(first, family)
    second_url = issue(second, family)
    assert len(ical_events(reader.get(first_url))) == 3
    assert ical_events(reader.get(second_url)) == []
    set_clock(monkeypatch, app, at + timedelta(minutes=1))
    saved(op(first, 'memo', item['id'], 'complete', {
        'completed': True, 'occurrence_at': at.isoformat(),
    }, item['version'], family))
    assert ical_events(reader.get(first_url)) == []
    assert [x['DTSTART'] for x in ical_events(reader.get(second_url))] == ['20900606T130000Z', '20900607T130000Z']
    response = second.post(f'/api/v2/families/{family}/leave', headers=headers(second, family), json=management(second, family))
    assert response.status_code == 200, response.text
    assert reader.get(second_url).status_code == 404
    assert ical_events(reader.get(first_url)) == []


def test_calendar_exports_lunar_and_relative_monthly_dates_with_current_window(calendar_app, monkeypatch):
    _, app, (first, _, _), reader = calendar_app
    at = calendar.anchor('2027-01-01', '08:00')
    set_clock(monkeypatch, app, at)
    add_memo(first, '农历新年', [rule(calendar.anchor('2027-02-06', '09:00'))], recurrence={
        'frequency': 'yearly', 'calendar': 'lunar', 'start_date': '2027-02-06', 'lunar_month': 1, 'lunar_day': 1,
    })
    add_memo(first, '月末安排', [{
        'id': str(uuid4()), 'mode': 'relative', 'offset_minutes': 60, 'all_members': True,
    }], kind='schedule', schedule={'start_date': '2027-01-31', 'start_time': '00:30'}, recurrence={
        'frequency': 'monthly', 'start_date': '2027-01-31', 'until': '2027-03-31',
    })
    add_memo(first, '窗口最后一天', [rule(at + timedelta(days=365, hours=1))])
    add_memo(first, '超出一年窗口', [rule(at + timedelta(days=366, hours=1))])
    feed = ical_events(reader.get(issue(first, titles=True)))
    assert [(x['SUMMARY'], x['DTSTART']) for x in feed] == [
        ('月末安排', '20270130T153000Z'), ('农历新年', '20270206T010000Z'),
        ('月末安排', '20270227T153000Z'), ('月末安排', '20270330T153000Z'),
        ('窗口最后一天', '20280101T010000Z'),
    ]
