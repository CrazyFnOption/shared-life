"""Rotation and partner nudges use fictional clients and the local outbox only."""
from datetime import timedelta
from uuid import uuid4

from server.accounting.db import connect
from server.memos import calendar, notifications, rotation
from server.tests.test_memo_lifecycle import clock, generate
from server.tests.test_memos import op, saved
from server.tests.test_multi_family import home, headers, create, join


def user(client):
    return client.headers['X-Expected-User']


def series(day, first):
    return {'title':'虚构值班','rotation_first_id':first,'recurrence':{'frequency':'daily','start_date':day},
            'reminders':[{'id':str(uuid4()),'at':f'{day}T{time}:00+08:00','all_members':True}
                         for time in ('09:00','21:00')]}


def test_rotation_assigns_original_slots_and_never_rewinds(home,monkeypatch):
    path,_,(a,b,c)=home
    fid=create(a,'虚构轮值');join(a,b,fid)
    day='2090-08-02';am=calendar.anchor(day,'09:00');pm=calendar.anchor(day,'21:00')
    clock(monkeypatch,am-timedelta(hours=1))
    payload=series(day,user(a))
    assert op(a,'memo',str(uuid4()),'create',payload).status_code==422
    assert op(a,'memo',str(uuid4()),'create',{**payload,'recurrence':None},fid=fid).status_code==422
    record=saved(op(a,'memo',str(uuid4()),'create',payload,fid=fid));mid=record['id']
    def month(c):
        return c.get('/api/v2/memos/calendar',headers=headers(c,fid),params={'from_date':day,'to_date':day}).json()['occurrences']
    assert [r['start_time'] for r in month(a)]==['09:00','21:00'] and month(b)==[]
    clock(monkeypatch,am+timedelta(minutes=1));generate(path,am+timedelta(minutes=1))
    msg=lambda c:c.get('/api/v2/memos/messages',headers=headers(c,fid)).json()['messages']
    assert len(msg(a))==1 and not msg(b)
    def finish(c, at,version,done=True):
        return saved(op(c,'memo',mid,'complete',{'completed':done,'occurrence_at':at.isoformat()},version,fid))
    record=finish(b,am,1)
    assert len(record['rotation']['through'])==1 and month(a)==[] and [r['start_time'] for r in month(b)]==['21:00']
    # A client that predates the mode retains it through a title edit.
    old_payload={k:v for k,v in payload.items() if k!='rotation_first_id'}
    record=saved(op(a,'memo',mid,'update',{**old_payload,'title':'虚构旧客户端'},record['version'],fid))
    clock(monkeypatch,pm+timedelta(minutes=1));generate(path,pm+timedelta(minutes=1))
    assert len(msg(b))==1 and not msg(a)
    record=finish(a,am,record['version'],False)
    record=finish(a,am,record['version'])
    assert len(record['rotation']['through'])==1 and len(msg(b))==1
    record=finish(a,pm,record['version'])
    assert len(record['rotation']['through'])==2
    tomorrow=pm+timedelta(days=1)
    # When both slots have already come due they stay with their issued owner.
    clock(monkeypatch,tomorrow+timedelta(minutes=1));generate(path,tomorrow+timedelta(minutes=1))
    assert len(msg(a))==2 and not msg(b)
    record=finish(b,am+timedelta(days=1),record['version'])
    assert len(msg(a))==1 and len(record['rotation']['through'])==3
    assert rotation.recipient_for(None,record,tomorrow)==user(a)
    record=finish(b,tomorrow,record['version'])
    assert len(record['rotation']['through'])==3
    record=saved(op(b,'memo',mid,'update',{**old_payload,'rotation_first_id':None},record['version'],fid))
    assert 'rotation' not in record


def test_nudge_requires_due_partner_keeps_snooze_and_stops_at_membership_change(home,monkeypatch):
    path,_,(a,b,c)=home;fid=create(a,'虚构交接');join(a,b,fid)
    day='2090-09-03';at=calendar.anchor(day,'09:00');clock(monkeypatch,at-timedelta(hours=1))
    record=saved(op(a,'memo',str(uuid4()),'create',series(day,user(b)),fid=fid))
    mid=record['id'];url=f'/api/v2/memos/records/{mid}/nudge'
    def nudge(client,version=1,scope=fid):
        return client.post(url,headers=headers(client,scope),json={'base_version':version,'occurrence_at':at.isoformat()})
    assert nudge(a).status_code==409 and nudge(b).status_code==403 and nudge(c,scope=None).status_code==404
    clock(monkeypatch,at+timedelta(minutes=1));generate(path,at+timedelta(minutes=1))
    messages=lambda client:client.get('/api/v2/memos/messages',headers=headers(client,fid)).json()['messages']
    original=messages(b)[0];until=at+timedelta(days=1,hours=1)
    with connect(path) as db:
        original_link=db.execute('SELECT id FROM notification_outbox').fetchone()[0]
    record=saved(op(b,'memo',mid,'snooze',{'message_id':original['id'],'until':until.isoformat(),'occurrence_at':at.isoformat()},1,fid))
    assert nudge(a,2).status_code==409
    assert len(record['rotation']['through'])==0 and len(record['snoozed_occurrences'])==1
    day_rows=b.get('/api/v2/memos/calendar',headers=headers(b,fid),params={'from_date':until.date().isoformat(),'to_date':until.date().isoformat()}).json()['occurrences']
    assert any(r['occurrence_at']==at.isoformat() and r['start_time']=='10:00' for r in day_rows)
    clock(monkeypatch,until+timedelta(minutes=1))
    assert nudge(a,2).status_code==200 and nudge(a,2).status_code==200
    with connect(path) as db:
        out=db.execute("SELECT * FROM notification_outbox WHERE dedup_key LIKE '%:2'").fetchone()
        assert notifications.valid(db,out) and out['user_id']==user(b)
        assert db.execute("SELECT COUNT(*) FROM notification_outbox WHERE status='pending'").fetchone()[0]==1
        assert db.execute('SELECT COUNT(*) FROM memo_reminder_events WHERE nudged_at IS NOT NULL').fetchone()[0]==1
    assert messages(b)[0]['nudged'] and messages(b)[0]['delivery_at']==until.isoformat()
    assert not messages(a)
    assert b.get('/api/v2/memos/notifications/'+original_link,headers=headers(b,fid)).status_code==200
    join(a,c,fid)
    assert nudge(a,2).status_code==403 and not messages(b) and not messages(c)
    with connect(path) as db:
        assert not notifications.valid(db,out)
    assert b.get('/api/v2/memos/records/'+mid,headers=headers(b,fid)).json()['memo']['rotation']['suspended']


def test_enable_keeps_issued_ordinary_recipient_and_outbox_unchanged(home,monkeypatch):
    path,_,(a,b,_)=home;fid=create(a,'虚构切换');join(a,b,fid)
    day='2090-10-05';am=calendar.anchor(day,'09:00');pm=calendar.anchor(day,'21:00')
    clock(monkeypatch,am-timedelta(hours=1))
    old=series(day,user(b));del old['rotation_first_id']
    for rule in old['reminders']:
        rule.update(all_members=False,recipient_ids=[user(a)])
    mid=str(uuid4());saved(op(a,'memo',mid,'create',old,fid=fid))
    clock(monkeypatch,am+timedelta(minutes=1));generate(path,am+timedelta(minutes=1))
    before=a.get('/api/v2/memos/messages',headers=headers(a,fid)).json()['messages']
    record=saved(op(a,'memo',mid,'update',{**old,'rotation_first_id':user(b)},1,fid))
    generate(path,am+timedelta(minutes=2))
    assert rotation.recipient_for(None,record,am) is None and rotation.recipient_for(None,record,pm)==user(b)
    def calendar_rows(client):
        return client.get('/api/v2/memos/calendar',headers=headers(client,fid),params={'from_date':day,'to_date':day}).json()['occurrences']
    assert [r['start_time'] for r in calendar_rows(a)]==['09:00'] and [r['start_time'] for r in calendar_rows(b)]==['21:00']
    for client,key in ((a,am),(b,pm)):
        assert client.get('/api/v2/memos/records/'+mid,headers=headers(client,fid)).json()['memo']['recipient_occurrence']['occurrence_at']==key.isoformat()
    latest=a.get('/api/v2/memos/messages',headers=headers(a,fid)).json()['messages']
    assert [m['id'] for m in before]==[m['id'] for m in latest]
    assert not b.get('/api/v2/memos/messages',headers=headers(b,fid)).json()['messages']
    with connect(path) as db:
        out=db.execute('SELECT * FROM notification_outbox').fetchall()
        assert len(out)==1 and notifications.valid(db,out[0]) and out[0]['user_id']==user(a)
    record=saved(op(b,'memo',mid,'complete',{'completed':True,'occurrence_at':am.isoformat()},record['version'],fid))
    assert record['rotation']['through']==[]


def test_no_worker_needed_for_nudge_and_no_fake_snooze(home,monkeypatch):
    path,_,(a,b,_)=home;fid=create(a,'虚构补提醒');join(a,b,fid)
    day='2090-10-11';at=calendar.anchor(day,'09:00')
    clock(monkeypatch,at-timedelta(hours=1))
    mid=str(uuid4());saved(op(a,'memo',mid,'create',series(day,user(b)),fid=fid))
    clock(monkeypatch,at+timedelta(minutes=1))
    payload={'occurrence_at':at.isoformat(),'base_version':1}
    for _ in range(2):assert a.post(f'/api/v2/memos/records/{mid}/nudge',headers=headers(a,fid),json=payload).status_code==200
    record=b.get('/api/v2/memos/records/'+mid,headers=headers(b,fid)).json()['memo']
    assert record['snoozed_occurrences']==[] and record['rotation']['through']==[]
    with connect(path) as db:
        out=db.execute('SELECT * FROM notification_outbox').fetchall()
        assert len(out)==1 and notifications.valid(db,out[0]) and out[0]['user_id']==user(b)
    message=b.get('/api/v2/memos/messages',headers=headers(b,fid)).json()['messages'][0]
    assert b.post(f"/api/v2/memos/messages/{message['id']}/ignore",headers=headers(b,fid),json={}).status_code==200
    assert a.post(f'/api/v2/memos/records/{mid}/nudge',headers=headers(a,fid),json=payload).status_code==200
    assert not b.get('/api/v2/memos/messages',headers=headers(b,fid)).json()['messages']


def test_disabling_and_reenabling_keeps_issued_assignment_and_snooze(home,monkeypatch):
    path,_,(a,b,_)=home;fid=create(a,'虚构轮值切换');join(a,b,fid)
    day='2090-10-12';am=calendar.anchor(day,'09:00');pm=calendar.anchor(day,'21:00')
    clock(monkeypatch,am-timedelta(hours=1))
    data=series(day,user(a));mid=str(uuid4());record=saved(op(a,'memo',mid,'create',data,fid=fid))
    clock(monkeypatch,am+timedelta(minutes=2));generate(path,am+timedelta(minutes=2))
    def messages(client):
        return client.get('/api/v2/memos/messages',headers=headers(client,fid)).json()['messages']
    original=messages(a)[0];assert messages(b)==[]
    record=saved(op(b,'memo',mid,'update',{**data,'rotation_first_id':None},record['version'],fid))
    assert 'rotation' not in record
    clock(monkeypatch,am+timedelta(minutes=3));generate(path,am+timedelta(minutes=3))
    assert [m['id'] for m in messages(a)]==[original['id']] and not messages(b)
    with connect(path) as db:
        out=db.execute('SELECT * FROM notification_outbox').fetchall()
        assert len(out)==1 and notifications.valid(db,out[0])
    nudge=b.post(f'/api/v2/memos/records/{mid}/nudge',headers=headers(b,fid),json={'occurrence_at':am.isoformat(),'base_version':record['version']})
    assert nudge.status_code==200,nudge.text
    nudged=messages(a)[0];assert nudged['nudged']
    until=pm+timedelta(hours=2)
    record=saved(op(a,'memo',mid,'snooze',{'message_id':nudged['id'],'occurrence_at':am.isoformat(),'until':until.isoformat()},record['version'],fid))
    clock(monkeypatch,pm+timedelta(minutes=1));generate(path,pm+timedelta(minutes=1))
    assert [m['occurrence_at'] for m in messages(a)]==[pm.isoformat()]
    assert [m['occurrence_at'] for m in messages(b)]==[pm.isoformat()]
    record=saved(op(b,'memo',mid,'update',{**data,'rotation_first_id':user(b)},record['version'],fid))
    clock(monkeypatch,until+timedelta(minutes=1))
    due=next(m for m in messages(a) if m['occurrence_at']==am.isoformat())
    assert due['nudged'] and due['delivery_at']==until.isoformat() and all(m['occurrence_at']!=am.isoformat() for m in messages(b))
    for client,expected in ((a,{'21:00','23:00'}),(b,{'21:00'})):
        rows=client.get('/api/v2/memos/calendar',headers=headers(client,fid),params={'from_date':day,'to_date':day}).json()['occurrences']
        assert {r['start_time'] for r in rows}==expected
    record=saved(op(b,'memo',mid,'complete',{'occurrence_at':am.isoformat(),'completed':True},record['version'],fid))
    assert record['rotation']['through']==[]
    assert rotation.recipient_for(None,record,am+timedelta(days=1))==user(b)
