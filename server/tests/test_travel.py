"""Single-day generation, isolation, adoption and reopening against a fictional provider."""
from server.tests.test_plan_proposals import adopt, item, op, send, uid, url, world


def revise(client, record, day, draft=None):
    return client.post(url(record)+'/messages', json={
        'op_id':uid(), 'content':'当天改去书店', 'base_version':record['version'],
        'allow_web':False, 'travel_day_id':day, 'travel_draft_id':draft,
    })


def test_scoped_travel_revision_before_and_after_adoption(world):
    _, provider, _, (client, partner), _ = world
    wish = op(client, 'wish', {'title':'江城两日', 'wish_kind':'未来旅行', 'body_markdown':'第二天下午两点预约已订'})
    day1 = dict(item('stage', position=0), title='第 1 天 · 江边', body_markdown='- 上午｜江岸｜散步｜步行')
    day2 = dict(item('stage', position=1), title='第 2 天 · 预约', body_markdown='- 14:00｜展馆｜已订预约｜交通待核实')
    prep = dict(item('stage', position=2), title='出发前准备')
    provider.items = [item('plan'), day1, day2, prep, item('task', stage_key=prep['id'])]
    original = send(client, wish)
    assert provider.calls[-1]['wish']['wish_kind'] == '未来旅行'
    assert provider.calls[-1]['wish']['body_markdown'] == wish['body_markdown']

    change = dict(item('stage','update',target_id=day1['id'],changed_fields=['body_markdown']),body_markdown='- 上午｜书店｜读书｜步行')
    provider.items = [change, dict(change,id=uid(),target_id=day2['id'])]
    bad = revise(client,wish,day1['id'],original['id']).json()
    assert bad['status'] == 'failed' and bad['drafts'] == [original]
    provider.items = [change]
    unrelated = op(client, 'wish', {'title':'别的旅行','wish_kind':'未来旅行'})
    calls = len(provider.calls)
    assert revise(client,unrelated,day1['id'],original['id']).status_code == 409
    assert len(provider.calls) == calls

    new = revise(partner,wish,day1['id'],original['id']).json()['drafts'][-1]
    assert provider.calls[-1]['travel_day_revision']['id'] == day1['id']
    for old, current in zip(original['items'],new['items'],strict=True):
        if old['id'] != day1['id']:
            assert old == current
        else:
            assert current['body_markdown'] == current['after']['body_markdown'] == change['body_markdown']
    result, _ = adopt(partner,wish,new)
    assert result.status_code == 200, result.text
    plan = result.json()['receipt']['record']
    current = client.get(url(plan)).json()['current_plan']
    first, second, checklist = current['stages']
    assert second['body_markdown'] == day2['body_markdown']
    assert current['tasks'][0]['stage_id'] == checklist['id']
    provider.items = [dict(change,target_id=first['id'],body_markdown='- 上午｜广场｜散步｜交通待核实')]
    draft = revise(client,plan,first['id']).json()['drafts'][-1]
    assert len(draft['items']) == 1 and draft['items'][0]['before']['body_markdown'] == first['body_markdown']
    assert partner.get(url(plan)).json()['current_plan'] == current
    result, _ = adopt(client,plan,draft,plan)
    assert result.status_code == 200, result.text
    reopened = partner.get(url(plan)).json()['current_plan']
    assert reopened['stages'][1:] == current['stages'][1:]
    assert reopened['stages'][0]['body_markdown'] == provider.items[0]['body_markdown']
    assert reopened['tasks'] == current['tasks']

    # A shared booking edited after generation must invalidate an older timetable.
    latest_plan = reopened['record']
    stale = revise(client,latest_plan,first['id']).json()['drafts'][-1]
    op(partner,'wish',{'title':wish['title'],'wish_kind':'未来旅行','body_markdown':'预约已改为 15:00'},
       identity=wish['id'],version=wish['version'],action='update')
    result, _ = adopt(client,latest_plan,stale,latest_plan)
    assert result.status_code == 409 and 'ai_draft_stale' in result.text
