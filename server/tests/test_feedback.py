"""Shared feedback scope and legacy migration, using fictional accounts."""
from uuid import uuid4

from server.accounting.db import connect, migrate_database, preflight
from server.memos.migration_guard import capture, verify
from server.tests.test_multi_family import create, headers, home, join, management


URL = '/api/v2/feedback'


def test_feedback_is_visible_to_its_family_and_completed_by_its_author(home):
    _, _, (alice, bob, carol) = home
    family = create(alice, '虚构家庭')
    join(alice, bob, family)
    other_family = create(alice, '另一个虚构家庭')
    join(alice, carol, other_family)

    shared = {'id': str(uuid4()), 'body': '家庭改进'}
    private = {'id': str(uuid4()), 'body': '私人改进'}
    alice_origin = headers(alice, family)
    bob_origin = headers(bob, family)
    assert alice.post(URL, headers=alice_origin, json=shared).status_code == 204
    assert alice.post(URL, headers=alice_origin, json=shared).status_code == 204
    assert alice.post(URL, headers=headers(alice), json=shared).status_code == 409
    assert alice.post(URL, headers=headers(alice), json=private).status_code == 204

    visible = bob.get(URL, headers=bob_origin)
    assert visible.headers['x-family-id'] == family
    assert [(item['id'], item['can_complete']) for item in visible.json()] == [(shared['id'], False)]
    assert alice.get(URL, headers=headers(alice, other_family)).json() == []
    assert carol.get(URL, headers=headers(carol, other_family)).json() == []
    assert carol.get(URL, headers=alice_origin).status_code == 409
    assert bob.get(URL, headers=headers(bob)).json() == []
    # A still-open older app without scope headers can only see private rows.
    assert [item['id'] for item in alice.get(URL).json()] == [private['id']]

    complete = f"{URL}/{shared['id']}/complete"
    assert bob.post(complete, headers=bob_origin, json={}).status_code == 404
    assert alice.post(complete, headers=headers(alice), json={}).status_code == 404
    assert alice.post(complete, headers=alice_origin, json={}).status_code == 204
    assert bob.get(URL, headers=bob_origin).json()[0]['completed_at']
    assert bob.post(f'/api/v2/families/{family}/leave', headers=bob_origin,
                    json=management(bob, family)).status_code == 200
    assert bob.get(URL, headers=bob_origin).status_code == 409


def test_schema14_feedback_backfill_requires_one_confirmed_family(home):
    path, _, (alice, bob, carol) = home
    family = create(alice, '虚构家庭')
    join(alice, bob, family)
    join(alice, carol, family)
    create(carol, '第二个虚构家庭')
    author = lambda client: client.headers['X-Expected-User']
    rows = [
        (author(alice), 'legacy', '初始家庭旧反馈', '2026-11-22T12:00:00+00:00', '2026-11-23T00:00:00+00:00'),
        (author(bob), 'before', '入组前的旧反馈', '2026-11-22T12:00:00+00:00', None),
        (author(bob), 'same-millisecond', '入组前同一毫秒', '2026-11-23T00:00:00.333100+00:00', None),
        (author(bob), 'after', '入组后的旧反馈', '2026-11-24T12:00:00+00:00', None),
        (author(carol), 'ambiguous', '多家庭旧反馈', '2026-11-24T12:00:00+00:00', None),
    ]
    with connect(path) as db:
        db.execute('DROP TABLE shopping_items')
        db.execute('DROP TABLE shopping_categories')
        db.execute('DROP TABLE calendar_subscriptions')
        db.execute('DROP TABLE memo_rotation_turns')
        db.execute('DROP TABLE memo_rotations')
        db.execute('ALTER TABLE memo_reminder_events DROP COLUMN nudged_at')
        db.execute('ALTER TABLE feedback DROP COLUMN family_id')
        db.execute("DELETE FROM schema_migrations WHERE name IN ('feedback-family-v1','household-workflows-v1','shopping-categories-v1','shopping-order-v1')")
        db.execute('PRAGMA user_version=14')
        db.execute('UPDATE family_members SET joined_at=NULL WHERE user_id=?', (author(alice),))
        db.execute("UPDATE family_members SET joined_at='2026-11-23T00:00:00.333400+00:00' WHERE user_id=?", (author(bob),))
        db.executemany('INSERT INTO feedback VALUES (?,?,?,?,?)', rows)
        before = capture(db)
    assert preflight(path) == 'previous'
    assert migrate_database(path)
    assert not migrate_database(path)
    with connect(path, read_only=True) as db:
        verify(db, before)
        scopes = dict(db.execute('SELECT id,family_id FROM feedback'))
        assert scopes == {'legacy': family, 'before': None, 'same-millisecond': None, 'after': family, 'ambiguous': None}
