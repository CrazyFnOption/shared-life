"""Bind single-day revisions to a visible saved stage or an unadopted wish draft."""
import hashlib
import json
import re

from server.plans import service as plans

DAY = re.compile(r'^第\s*[0-9一二三四五六七八九十百]+\s*天')


def brief_hash(wish):
    if not wish:
        return None
    values = [wish[key] for key in ('id', 'wish_kind', 'title', 'body_markdown')]
    return hashlib.sha256(plans.canonical(values).encode()).hexdigest()


def revision_scope(db, body, ctx, parent, origin):
    if not body.travel_day_id and not body.travel_draft_id:
        return None
    if not ctx['wish'] or ctx['wish']['wish_kind'] != '未来旅行' or not body.travel_day_id:
        plans.fail('ai_invalid_selection', 422)
    day_id = str(body.travel_day_id)
    items = None
    if body.travel_draft_id:
        draft = db.execute(
            'SELECT d.*, t.source_json, t.status FROM ai_drafts d JOIN ai_turns t ON d.turn_id=t.id '
            'WHERE d.id=? AND d.record_id=?', (str(body.travel_draft_id), parent['id'])
        ).fetchone()
        if (not draft or ctx['plan'] or draft['status'] != 'ready' or draft['base_version'] != parent['version']
                or json.loads(draft['source_json'])['restore_id'] != origin['restore_id']):
            plans.fail('ai_draft_stale')
        items = json.loads(draft['items_json'])
        if any(item['adopted'] for item in items):
            plans.fail('ai_draft_stale')
        days = [item for item in items if item['kind'] == 'stage' and item.get('operation') == 'create']
    else:
        days = ctx['stages']
    day = next((day for day in days if day['id'] == day_id and DAY.match(day['title'])), None)
    if not day:
        plans.fail('ai_invalid_selection', 422)
    return {'day': {key: day[key] for key in ('id', 'title', 'body_markdown')}, 'draft_items': items}


def capture_revision(output, scope):
    if not output:
        return []
    day = scope['day']
    item = output[0]
    if (len(output) != 1 or item['operation'] != 'update' or item['kind'] != 'stage'
            or item['target_id'] != day['id'] or item['changed_fields'] != ['body_markdown']
            or not item['body_markdown'].strip()):
        raise ValueError('outside_travel_day')
    if scope['draft_items'] is None:
        return output
    items = scope['draft_items']
    target = next(value for value in items if value['id'] == day['id'])
    for entry in items:
        entry.pop('travel_before', None)
    target['travel_before'] = target['body_markdown']
    target['body_markdown'] = target['after']['body_markdown'] = item['body_markdown']
    return items
