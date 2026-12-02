"""Two-person memo assignments, keyed by the original reminder instant."""
from .calendar import local_time
from datetime import timedelta


def migrate(db):
    db.execute("""CREATE TABLE memo_rotations (
        id INTEGER PRIMARY KEY, memo_id TEXT NOT NULL REFERENCES memos(id),
        first_id TEXT NOT NULL REFERENCES users(id), first_epoch INTEGER NOT NULL CHECK(first_epoch>0),
        second_id TEXT NOT NULL REFERENCES users(id), second_epoch INTEGER NOT NULL CHECK(second_epoch>0),
        starts_at TEXT NOT NULL, ends_at TEXT, CHECK(first_id!=second_id)
    )""")
    db.execute("CREATE UNIQUE INDEX memo_rotation_open ON memo_rotations(memo_id) WHERE ends_at IS NULL")
    db.execute("""CREATE TABLE memo_rotation_turns (
        rotation_id INTEGER NOT NULL REFERENCES memo_rotations(id),
        through_at TEXT NOT NULL, PRIMARY KEY(rotation_id,through_at)
    )""")
    db.execute("ALTER TABLE memo_reminder_events ADD COLUMN nudged_at TEXT")


def active_pair(db, family_id):
    return dict(db.execute("""SELECT m.user_id,m.relation_epoch FROM family_members m
        JOIN families f ON f.id=m.family_id WHERE f.id=? AND f.archived=0 AND m.active=1""", (family_id,)))


def configure(db, memo_id, source, data, supplied, now, *, creating):
    from .service import fail
    old = db.execute('SELECT * FROM memo_rotations WHERE memo_id=? AND ends_at IS NULL', (memo_id,)).fetchone()
    first = data['rotation_first_id'] if supplied else old['first_id'] if old else None
    if first and (source['scope'] != 'shared' or not data['reminders'] or not data['recurrence']):
        fail('rotation_requires_shared_recurrence', 422)
    if old and first == old['first_id']:
        return
    if old:
        if first:
            fail('rotation_already_configured', 409)
        db.execute('UPDATE memo_rotations SET ends_at=? WHERE id=?', (local_time(now).isoformat(timespec='microseconds'), old['id']))
    if first:
        pair = active_pair(db, source['family_id'])
        if len(pair) != 2 or first not in pair:
            fail('rotation_requires_two_members', 422)
        second = next(uid for uid in pair if uid != first)
        start=local_time(now) if creating else local_time(now)+timedelta(microseconds=1)
        db.execute('INSERT INTO memo_rotations(memo_id,first_id,first_epoch,second_id,second_epoch,starts_at) VALUES(?,?,?,?,?,?)', (memo_id, first, pair[first], second, pair[second], start.isoformat(timespec='microseconds')))


def metadata(db, memo_id, family_id):
    if not family_id:
        return {}
    periods = db.execute('SELECT * FROM memo_rotations WHERE memo_id=? ORDER BY id', (memo_id,)).fetchall()
    if not periods:
        return {}
    active = active_pair(db, family_id)
    nudged = [r[0] for r in db.execute('SELECT DISTINCT occurrence FROM memo_reminder_events WHERE memo_id=? AND nudged_at IS NOT NULL', (memo_id,))]
    result = {}
    for pair in periods:
        turns = [r[0] for r in db.execute('SELECT through_at FROM memo_rotation_turns WHERE rotation_id=? ORDER BY through_at', (pair['id'],))]
        members = [pair['first_id'], pair['second_id']]
        epochs = dict(zip(members, (pair['first_epoch'], pair['second_epoch'])))
        period = {'members':members, 'starts_at':pair['starts_at'], 'through':turns, 'suspended':active != epochs,
                  'nudged':[]}
        if pair['ends_at'] is None:
            result['rotation'] = period
        else:
            result.setdefault('past_rotations', []).append({**period, 'ends_at':pair['ends_at']})
    for at in nudged:
        period = period_for(result,at)
        if period:period['nudged'].append(at)
    return result


def period_for(record, occurrence_at):
    """An original slot keeps the configuration in effect when it fell due."""
    if not record.get('rotation') and not record.get('past_rotations'):
        return None
    at = local_time(occurrence_at).isoformat(timespec='microseconds')
    for period in record.get('past_rotations', []):
        # A future slot explicitly completed early has already been assigned.
        if period['starts_at'] <= at <= period['ends_at'] or (at > period['ends_at'] and at in period['through']):
            return period
    active = record.get('rotation')
    return active if active and active['starts_at']<=at else None


def recipient_for(db, record, occurrence_at):
    """None uses ordinary reminder rules. Empty string suppresses delivery."""
    rotation = period_for(record,occurrence_at)
    if not rotation:
        return None
    from bisect import bisect_left
    at = local_time(occurrence_at).isoformat(timespec='microseconds')
    if rotation['suspended']:
        return ''
    return rotation['members'][bisect_left(rotation['through'], at) % 2]


def advance(db, record, occurrence_at, now):
    rotation = record.get('rotation')
    if not rotation or rotation['suspended'] or period_for(record,occurrence_at) is not rotation:
        return
    at = local_time(occurrence_at).isoformat(timespec='microseconds')
    if rotation['through'] and at <= rotation['through'][-1]:
        return
    # Issued and overdue reminders retain their original owner, even if the
    # other person later completes an old slot or retries a reopened one.
    through = max(at, local_time(now).isoformat(timespec='microseconds'))
    db.execute('''INSERT INTO memo_rotation_turns(rotation_id,through_at) SELECT id,? FROM memo_rotations
        WHERE memo_id=? AND ends_at IS NULL''', (through, record['id']))


def nudge(db, user_id, memo_id, body, now):
    from . import service, events, notifications
    from .service import fail
    from .calendar import delivery_overrides, reminder_instances
    row = service.require_record(db, user_id, memo_id)
    record = service.memo_dto(db, row)
    source = service.source(db, user_id)
    instant = local_time(body.occurrence_at)
    key = instant.isoformat()
    owner = recipient_for(db, record, key)
    period=period_for(record,key)
    if not owner or user_id not in period['members'] or owner == user_id:
        fail('nudge_not_assigned_to_partner', 403)
    if row['archived'] or row['completed'] or instant > now:
        fail('nudge_not_due')
    effective = {r['id']: events.rule_effective_at(db, record, r) for r in record['reminders']}
    slot = next((s for s in reminder_instances(record, instant.date(), instant.date(), effective) if s['occurrence_at'] == key), None)
    if not slot:
        fail('nudge_not_due')
    if key in period['nudged']:
        return {'source':source, 'occurrence_at':key}
    if row['version'] != body.base_version:
        fail('memo_conflict')
    if db.execute('SELECT automation_paused FROM app_state WHERE singleton=1').fetchone()[0]:
        fail('automation_paused')
    epoch = active_pair(db, source['family_id'])[owner]
    overrides = delivery_overrides(db,record,{**source,'user_id':owner,'relation_epoch':epoch})
    if key in overrides and (not overrides[key] or local_time(overrides[key]['delivery_at'])>now):
        fail('nudge_not_due')
    rule = next(r for r in record['reminders'] if r['id'] == slot['reminder_id'])
    event = db.execute("""SELECT * FROM memo_reminder_events WHERE memo_id=? AND occurrence=? AND
        user_id=? AND source_restore_id=? AND rule_id=?""", (memo_id,key,owner,source['restore_id'],rule['id'])).fetchone()
    if not event:
        event_id = events.insert_event(db, record, rule, key, owner, epoch, source['restore_id'], now)
        event = db.execute('SELECT * FROM memo_reminder_events WHERE id=?', (event_id,)).fetchone()
    if event['relation_epoch'] != epoch or event['rule_signature'] != events.signature(rule,record['recurrence'],record['schedule']):
        fail('message_unavailable')
    delivery = event['delivery_at'] or key
    if local_time(delivery) > now:
        fail('nudge_not_due')
    db.execute("""UPDATE notification_outbox SET status='cancelled' WHERE dedup_key=?
        AND status IN ('pending','failed','uncertain')""", ('memo:'+events.message_identity(event),))
    db.execute("""UPDATE memo_reminder_events SET status='ready',nudged_at=?, delivery_at=?,delivery_revision=delivery_revision+1
        WHERE id=?""", (now.isoformat(),delivery,event['id']))
    notifications.enqueue(db,event['id'],now.timestamp())
    return {'source':source, 'occurrence_at':key}
