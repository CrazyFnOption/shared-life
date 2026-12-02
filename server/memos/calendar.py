"""Fixed solar/lunar recurrence dates; views always reference the original record."""
from calendar import monthrange
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo
from lunar_python import Lunar, LunarMonth, Solar

ZONE=ZoneInfo('Asia/Shanghai')


def local_time(value):
    parsed=datetime.fromisoformat(value) if isinstance(value,str) else value
    return parsed.replace(tzinfo=ZONE) if parsed.tzinfo is None else parsed.astimezone(ZONE)


def anchor(day,clock=None):
    return datetime.combine(date.fromisoformat(day) if isinstance(day,str) else day,time.fromisoformat(clock or '00:00'),ZONE)


def reminder_time(rule,schedule=None):
    if rule['mode']=='absolute':return local_time(rule['at'])
    return anchor(schedule['start_date'],schedule['start_time'])-timedelta(minutes=rule['offset_minutes'])


def dates(rule,start,end):
    origin=date.fromisoformat(rule['start_date']);until=date.fromisoformat(rule['until']) if rule.get('until') else end
    end=min(end,until);start=max(start,origin)
    if start>end:return []
    interval=rule['interval'];frequency=rule['frequency'];result=[]
    if frequency=='weekly' and rule.get('weekdays'):
        week_origin=origin-timedelta(days=origin.isoweekday()-1)
        return [start+timedelta(days=n) for n in range((end-start).days+1) if (start+timedelta(days=n)).isoweekday() in rule['weekdays'] and ((start+timedelta(days=n)-week_origin).days//7)%interval==0]
    if frequency in ('daily','weekly'):
        step=interval*(7 if frequency=='weekly' else 1)
        first=max(0,((start-origin).days+step-1)//step)
        return [origin+timedelta(days=n*step) for n in range(first,(end-origin).days//step+1)]
    if frequency=='monthly':
        offset=(start.year-origin.year)*12+start.month-origin.month
        first=max(0,offset//interval)
        count=(end.year-origin.year)*12+end.month-origin.month
        for n in range(first,count//interval+1):
            year,month=divmod(origin.year*12+origin.month-1+n*interval,12);month+=1
            for day in rule.get('month_days') or [origin.day]:
                candidate=date(year,month,min(day,monthrange(year,month)[1]))
                if start<=candidate<=end:result.append(candidate)
    elif rule['calendar']=='solar':
        for year in range(origin.year,end.year+1,interval):
            candidate=date(year,origin.month,min(origin.day,monthrange(year,origin.month)[1]))
            if start<=candidate<=end:result.append(candidate)
    else:
        lunar_origin=Solar.fromYmd(origin.year,origin.month,origin.day).getLunar().getYear()
        for year in range(lunar_origin,min(end.year+1,2100)+1,interval):
            month=rule['lunar_month'];wanted=-month if rule['lunar_leap'] else month
            lunar_month=LunarMonth.fromYm(year,wanted) or LunarMonth.fromYm(year,month)
            solar=Lunar.fromYmd(year,lunar_month.getMonth(),min(rule['lunar_day'],lunar_month.getDayCount())).getSolar()
            candidate=date(solar.getYear(),solar.getMonth(),solar.getDay())
            if start<=candidate<=end:result.append(candidate)
    return sorted(set(result))


def record_dates(record,start,end):
    if record.get('recurrence'):return dates(record['recurrence'],start,end)
    schedule=record.get('schedule')
    day=date.fromisoformat(schedule['start_date']) if schedule else None
    return [day] if day and start<=day<=end else []


def schedule_occurrences(record,start,end):
    schedule=record['schedule'];original=date.fromisoformat(schedule['start_date'])
    stop=date.fromisoformat(schedule['end_date']) if schedule.get('end_date') else original
    span=(stop-original).days
    result=[]
    archived={item['start_date'] for item in record.get('archived_occurrences',[]) if item.get('archived_at')}
    for occurrence in record_dates(record,start-timedelta(days=span),end):
        if occurrence.isoformat() in archived:continue
        until=occurrence+timedelta(days=span)
        last=until-timedelta(days=1) if schedule.get('end_time')=='00:00' and until>occurrence else until
        day=max(start,occurrence)
        while day<=min(end,last):
            result.append({'memo_id':record['id'],'record_version':record['version'],'date':day.isoformat(),'start_date':occurrence.isoformat(),'end_date':until.isoformat() if schedule.get('end_date') else None,'start_time':schedule['start_time'],'end_time':schedule['end_time']})
            day+=timedelta(days=1)
    return result


def reminder_instances(record,start,end,effective_from=None,include_completed=False):
    """One expansion shared by calendar, current targets and durable events."""
    if record.get('deleted'):return []
    completed_cycle=bool(record.get('completed') and record.get('recurrence') and record.get('completed_at'))
    if (record.get('archived') or record.get('completed')) and not completed_cycle:return []
    recurrence=record.get('recurrence');schedule=record.get('schedule');result=[]
    archived={item['start_date'] for item in record.get('archived_occurrences',[]) if item.get('archived_at')}
    finished={item['occurrence_at'] for item in record.get('reminder_occurrences',[]) if item.get('archived_at')}
    for rule in record.get('reminders',[]):
        if rule['mode']=='relative' and not schedule:continue
        initial=reminder_time(rule,schedule)
        origin=date.fromisoformat(recurrence['start_date']) if recurrence else date.fromisoformat(schedule['start_date']) if rule['mode']=='relative' else initial.date()
        shift=initial.date()-origin
        planned=dates(recurrence,start-shift,end-shift) if recurrence else [origin]
        for day in planned:
            if record['kind']=='schedule' and len(record.get('reminders',[]))<=1 and day.isoformat() in archived:continue
            when=initial+timedelta(days=(day-origin).days)
            if effective_from and when<effective_from[rule['id']]:continue
            if completed_cycle and when.date()<=local_time(record['completed_at']).date():continue
            if not start<=when.date()<=end or not include_completed and when.isoformat() in finished:continue
            result.append({'memo_id':record['id'],'record_version':record['version'],'date':when.date().isoformat(),
                           'start_date':when.date().isoformat(),'start_time':when.strftime('%H:%M'),
                           'end_date':None,'end_time':None,'reminder_id':rule['id'],'occurrence_date':day.isoformat(),'occurrence_at':when.isoformat()})
    return sorted(result,key=lambda item:(item['occurrence_at'],item['reminder_id']))


def reminder_occurrences(record,start,end,effective_from=None):
    by_time={}
    for item in reminder_instances(record,start,end,effective_from):
        instant=item['occurrence_at']
        if instant not in by_time:
            by_time[instant]=item
            continue
        original=by_time[instant]
        if item['reminder_id']!=original['reminder_id']:
            # Keep one calendar row without losing another rule's recipients.
            rule_ids=original.setdefault('reminder_ids',[original['reminder_id']])
            if item['reminder_id'] not in rule_ids:
                rule_ids.append(item['reminder_id'])
    return list(by_time.values())


def current_occurrence(record,now,effective_from=None,rule_ids=None,assignee=None,deliveries=None):
    """Missed cycles merge into the latest pending occurrence of each clock."""
    recurrence=record.get('recurrence')
    span={'daily':1,'weekly':7,'monthly':32,'yearly':366}[recurrence['frequency']]*(recurrence['interval']+1) if recurrence else 0
    pivot=max(now.date(),date.fromisoformat(recurrence['start_date'])) if recurrence else now.date()
    if recurrence and recurrence.get('until'):pivot=min(pivot,date.fromisoformat(recurrence['until']))
    start=max(date(1901,1,1),pivot-timedelta(days=span)) if recurrence else date(1901,1,1)
    end=min(date(2099,12,31),pivot+timedelta(days=span)) if recurrence else date(2099,12,31)
    items=reminder_instances(record,start,end,effective_from,include_completed=True)
    finished={item['occurrence_at'] for item in record.get('reminder_occurrences',[]) if item.get('archived_at')}
    latest={};future={}
    for item in items:
        if rule_ids is not None and item['reminder_id'] not in rule_ids:continue
        if item['date']<=now.date().isoformat():latest[item['reminder_id']]=item
        elif item['reminder_id'] not in future and item['occurrence_at'] not in finished and (not assignee or assignee(item)):future[item['reminder_id']]=item
    candidates=[item if item['occurrence_at'] not in finished and (not assignee or assignee(item)) else future.get(identity) for identity,item in latest.items()]
    candidates=[item for item in candidates if item is not None and item['occurrence_at'] not in finished]
    candidates.extend(item for identity,item in future.items() if identity not in latest and item['occurrence_at'] not in finished)
    if deliveries:
        for at,delivery in deliveries.items():
            if delivery and delivery['delivery_at']!=at and at not in finished:
                candidates.append({'occurrence_at':at,'reminder_id':delivery['rule_id']})
    def target(item):
        override=(deliveries or {}).get(item['occurrence_at'])
        return local_time(override['delivery_at'] if override else item['occurrence_at']),item['reminder_id']
    return min(candidates,key=target) if candidates else None


def delivery_overrides(db,record,src):
    """A revised slot stays with its original recipients and membership epochs."""
    from .events import signature
    from .rotation import recipient_for
    rules={r['id']:r for r in record['reminders']}
    rows=db.execute("""SELECT * FROM memo_reminder_events WHERE memo_id=? AND source_restore_id=?
        AND (delivery_revision>0 OR (user_id=? AND COALESCE(relation_epoch,0)!=?))""",
        (record['id'],src['restore_id'],src['user_id'],src['relation_epoch']))
    overrides={}
    for row in rows:
        at=row['occurrence']
        overrides.setdefault(at,None)
        if (row['user_id']!=src['user_id'] or (row['relation_epoch'] or 0)!=src['relation_epoch']
                or row['status']!='ready' or not row['delivery_at']):continue
        rule=rules.get(row['rule_id'])
        if not rule or row['rule_signature']!=signature(rule,record['recurrence'],record['schedule']):continue
        owner=recipient_for(db,record,at)
        if owner is None:
            if row['nudged_at'] or not rule['all_members'] and src['user_id'] not in rule['recipient_ids']:continue
        elif owner!=src['user_id']:continue
        overrides[at]=row
    return overrides


def personal_occurrences(db,record,src,start,end,effective_from,*,effective_clock=True):
    """Personal calendar slots retain their original action key across a snooze."""
    from .rotation import recipient_for
    rules={r['id']:r for r in record['reminders']}
    revised=delivery_overrides(db,record,src)
    extra_days=set()
    for key,row in revised.items():
        if row and (effective_clock or recipient_for(db,record,key) is not None) and start<=local_time(row['delivery_at']).date()<=end:
            day=local_time(key).date()
            if not start<=day<=end:extra_days.add(day)
    instances=reminder_instances(record,start,end,effective_from)
    for day in extra_days:
        instances.extend(reminder_instances(record,day,day,effective_from))
    visible={}
    for item in instances:
        key=item['occurrence_at'];rule=rules[item['reminder_id']]
        owner=recipient_for(db,record,key)
        if owner is not None and owner!=src['user_id']:continue
        if owner is None and not rule['all_members'] and src['user_id'] not in rule['recipient_ids']:continue
        delivery=key
        if key in revised:
            row=revised[key]
            if not row or row['rule_id']!=rule['id']:continue
            if effective_clock or owner is not None:delivery=row['delivery_at']
        when=local_time(delivery)
        if not start<=when.date()<=end:continue
        if key in visible:
            old=visible[key]
            ids=old.setdefault('reminder_ids',[old['reminder_id']])
            if rule['id'] not in ids:ids.append(rule['id'])
        else:
            day=when.date().isoformat()
            visible[key]={**item,'date':day,'start_date':day,'start_time':when.strftime('%H:%M'),'delivery_at':delivery}
    return list(visible.values())
