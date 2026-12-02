"""Exercise the shared list through two members and an unrelated family."""

from uuid import uuid4

from server.accounting.db import connect, migrate_database, preflight
from server.memos.migration_guard import capture, verify
from server.tests.test_multi_family import create, headers, home, join, management


def test_purchase_deletes_item_for_both_members_and_respects_family(home):
    path, _, (alice, bob, carol) = home
    family = create(alice, '虚构家庭')
    join(alice, bob, family)
    another = create(carol, '另一家庭')
    alice_scope, bob_scope, other_scope = headers(alice, family), headers(bob, family), headers(carol, another)
    url = '/api/v2/shopping'
    item = {'id': str(uuid4()), 'name': '  牛奶  '}
    item_url = url + '/' + item['id']

    assert alice.post(url, headers=alice_scope, json=item).status_code == 204
    assert alice.post(url, headers=alice_scope, json=item).status_code == 204
    assert bob.post(url, headers=bob_scope, json=item).status_code == 409
    assert bob.get(url, headers=bob_scope).json() == [{'id': item['id'], 'name': '牛奶', 'purchased_at': None}]
    assert carol.get(url, headers=other_scope).json() == []
    assert carol.put(item_url, headers=other_scope, json={'purchased': True}).status_code == 404
    assert alice.get(url, headers=headers(alice)).status_code == 404
    assert bob.put(item_url, headers=bob_scope, json={'purchased': True}).status_code == 204
    assert alice.get(url, headers=alice_scope).json() == []
    assert bob.get(url + '/catalog', headers=bob_scope).json()['items'] == []
    assert alice.put(item_url, headers=alice_scope, json={'purchased': True}).status_code == 404
    assert alice.put(item_url, headers=alice_scope, json={'purchased': False}).status_code == 404
    replay = alice.post(url, headers=alice_scope, json=item)
    assert replay.status_code == 409 and replay.json()['detail']['code'] == 'shopping_item_removed'
    with connect(path) as db:
        assert db.execute('SELECT 1 FROM shopping_items WHERE id=?', (item['id'],)).fetchone() is None
    assert bob.post(f'/api/v2/families/{family}/leave', headers=bob_scope, json=management(bob, family)).status_code == 200
    assert bob.get(url, headers=bob_scope).status_code == 409


def test_categories_are_shared_but_scoped_to_one_family(home):
    _, _, (alice, bob, carol) = home
    family = create(alice, '虚构家庭')
    join(alice, bob, family)
    another = create(carol, '另一家庭')
    alice_scope, bob_scope, other_scope = headers(alice, family), headers(bob, family), headers(carol, another)
    url = '/api/v2/shopping'
    catalog = url + '/catalog'
    categories = url + '/categories'
    initial = alice.get(catalog, headers=alice_scope).json()
    daily, travel = initial['categories']
    assert daily == {'id': initial['default_category_id'], 'name': '日常用品'}
    assert travel['name'] == '旅行用品'
    assert alice.get(catalog, headers=headers(alice)).status_code == 404

    extra = {'id': str(uuid4()), 'name': '宠物用品'}
    assert alice.post(categories, headers=alice_scope, json=extra).status_code == 204
    assert alice.post(categories, headers=alice_scope, json=extra).status_code == 204
    assert bob.post(categories, headers=bob_scope, json={**extra, 'id': str(uuid4())}).status_code == 409
    renamed = categories + '/' + daily['id']
    assert bob.put(renamed, headers=bob_scope, json={'name': '家里补货'}).status_code == 204
    assert carol.put(renamed, headers=other_scope, json={'name': '外部更改'}).status_code == 404

    item = {'id': str(uuid4()), 'name': '旅行转换插头', 'category_id': travel['id']}
    item_url = url + '/' + item['id']
    assert carol.post(url, headers=other_scope, json=item).status_code == 404
    assert alice.post(url, headers=alice_scope, json=item).status_code == 204
    pending = alice.get(catalog, headers=alice_scope).json()['items'][0]
    assert pending['category_id'] == travel['id']

    other_daily = carol.get(catalog, headers=other_scope).json()['default_category_id']
    assert bob.put(item_url + '/category', headers=bob_scope, json={'category_id': other_daily}).status_code == 404
    assert carol.put(item_url + '/category', headers=other_scope, json={'category_id': other_daily}).status_code == 404
    assert bob.put(item_url + '/category', headers=bob_scope, json={'category_id': daily['id']}).status_code == 204
    # A retried create must not move the item back.
    assert alice.post(url, headers=alice_scope, json=item).status_code == 204
    result = bob.get(catalog, headers=bob_scope).json()
    assert result['items'] == [{**pending, 'category_id': daily['id']}]
    assert [category['name'] for category in result['categories']] == ['家里补货', '旅行用品', '宠物用品']
    assert carol.get(catalog, headers=other_scope).json()['items'] == []
    assert bob.post(f'/api/v2/families/{family}/leave', headers=bob_scope, json=management(bob, family)).status_code == 200
    assert bob.get(catalog, headers=bob_scope).status_code == 409


def test_schema16_preserves_legacy_purchases_without_returning_them(home):
    path, _, (alice, _, _) = home
    scope = headers(alice, create(alice, '旧采购家庭'))
    url = '/api/v2/shopping'
    pending = {'id': str(uuid4()), 'name': '大米'}
    bought = {'id': str(uuid4()), 'name': '洗衣液'}
    for item in (pending, bought):
        assert alice.post(url, headers=scope, json=item).status_code == 204
    # The v16 definition has no category foreign key or persisted categories.
    with connect(path) as db:
        db.execute('UPDATE shopping_items SET purchased_at=? WHERE id=?', ('2026-01-01T00:00:00+00:00', bought['id']))
        db.execute('ALTER TABLE shopping_items DROP COLUMN sort_position')
        db.execute('ALTER TABLE shopping_items DROP COLUMN category_id')
        db.execute('DROP TABLE shopping_categories')
        db.execute("DELETE FROM schema_migrations WHERE name IN ('shopping-categories-v1','shopping-order-v1')")
        db.execute('PRAGMA user_version=16')
        db.commit()
        original = capture(db)
    assert preflight(path) == 'previous'
    assert migrate_database(path)
    assert not migrate_database(path)
    with connect(path) as db:
        verify(db, original)
    assert alice.get(url, headers=scope).json() == [{**pending, 'purchased_at': None}]
    result = alice.get(url + '/catalog', headers=scope).json()
    assert result['items'] == [{**pending, 'purchased_at': None, 'category_id': result['default_category_id']}]
    assert result['categories'][0]['name'] == '日常用品'
    assert alice.put(f"{url}/{bought['id']}", headers=scope, json={'purchased': False}).status_code == 404


def test_rename_preserves_category_and_rejects_other_family(home):
    _, _, (alice, bob, carol) = home
    family = create(alice, '虚构家庭')
    join(alice, bob, family)
    alice_scope = headers(alice, family)
    bob_scope = headers(bob, family)
    other_scope = headers(carol, create(carol, '另一家庭'))
    url = '/api/v2/shopping'
    catalog = url + '/catalog'
    travel = bob.get(catalog, headers=bob_scope).json()['categories'][1]['id']
    item = {'id': str(uuid4()), 'name': '旧名称', 'category_id': travel}
    path = url + '/' + item['id']

    assert alice.post(url, headers=alice_scope, json=item).status_code == 204
    previous = alice.get(catalog, headers=alice_scope).json()['items'][0]
    assert carol.put(path + '/name', headers=other_scope, json={'name': '外部'}).status_code == 404
    assert bob.put(path + '/name', headers=bob_scope, json={'name': '  '}).status_code == 422
    assert bob.put(path + '/name', headers=bob_scope, json={'name': '  新名称  '}).status_code == 204
    assert alice.get(catalog, headers=alice_scope).json()['items'] == [{**previous, 'name': '新名称'}]


def test_delete_category_moves_items_and_hides_deleted_travel_across_restarts(home):
    path, _, (alice, bob, carol) = home
    family = create(alice, '虚构家庭')
    join(alice, bob, family)
    alice_scope = headers(alice, family)
    bob_scope = headers(bob, family)
    other_scope = headers(carol, create(carol, '另一家庭'))
    url = '/api/v2/shopping'
    catalog = url + '/catalog'
    categories = url + '/categories'
    initial = alice.get(catalog, headers=alice_scope).json()
    daily, travel = [category['id'] for category in initial['categories']]
    created_category = {'id': str(uuid4()), 'name': '补货'}
    assert alice.post(categories, headers=alice_scope, json=created_category).status_code == 204
    custom = alice.get(catalog, headers=alice_scope).json()['categories'][-1]['id']

    for category, name in ((travel, '待购物品'), (custom, '已购物品')):
        item_id = str(uuid4())
        item = {'id': item_id, 'name': name, 'category_id': category}
        assert alice.post(url, headers=alice_scope, json=item).status_code == 204
        if category == custom:
            with connect(path) as db:
                db.execute('UPDATE shopping_items SET purchased_at=? WHERE id=?', ('2026-01-01T00:00:00+00:00', item_id))
                db.commit()

    items_before = alice.get(catalog, headers=alice_scope).json()['items']
    assert carol.delete(f'{categories}/{travel}', headers=other_scope).status_code == 404
    assert bob.delete(f'{categories}/{daily}', headers=bob_scope).status_code == 409
    assert bob.delete(f'{categories}/{travel}', headers=bob_scope).status_code == 204
    assert bob.delete(f'{categories}/{custom}', headers=bob_scope).status_code == 204
    assert alice.delete(f'{categories}/{custom}', headers=alice_scope).status_code == 204
    assert carol.delete(f'{categories}/{custom}', headers=other_scope).status_code == 404
    assert alice.post(categories, headers=alice_scope, json=created_category).json()['detail']['code'] == 'shopping_category_deleted'
    assert alice.get(catalog, headers=alice_scope).json() == {
        'default_category_id': daily,
        'categories': [initial['categories'][0]],
        'items': [{**item, 'category_id': daily} for item in items_before],
    }
    assert alice.post(url, headers=alice_scope, json={'id': str(uuid4()), 'name': '过期分类', 'category_id': travel}).status_code == 404
    with connect(path) as reopened:
        from server.household.shopping import categories_for
        assert categories_for(reopened, family) == {daily: '日常用品'}
        assert reopened.execute('PRAGMA foreign_key_check').fetchall() == []
    assert len(carol.get(catalog, headers=other_scope).json()['categories']) == 2

    # An older server can recreate the original virtual travel category
    # during a rollback. A later upgrade must still show any new items.
    legacy_item = str(uuid4())
    with connect(path) as legacy:
        legacy.execute('INSERT INTO shopping_categories(id, family_id, name) VALUES (?, ?, ?)',
                       (travel, family, '旅行用品'))
        owner = legacy.execute("SELECT id FROM users WHERE username='alpha'").fetchone()[0]
        legacy.execute("""INSERT INTO shopping_items(id, family_id, name, created_by, created_at, category_id)
                          VALUES (?, ?, ?, ?, ?, ?)""",
                       (legacy_item, family, '回退期间新增', owner, '2026-01-01T00:00:00+00:00', travel))
        legacy.commit()
    reopened_catalog = alice.get(catalog, headers=alice_scope).json()
    assert [category['id'] for category in reopened_catalog['categories']] == [daily, travel]
    assert {'id': legacy_item, 'name': '回退期间新增', 'purchased_at': None, 'category_id': travel} in reopened_catalog['items']


def test_pending_order_is_shared_per_category_and_protects_concurrent_changes(home):
    _, _, (alice, bob, carol) = home
    family = create(alice, '排序测试家庭')
    join(alice, bob, family)
    scopes = headers(alice, family), headers(bob, family), headers(carol, create(carol, '另一家庭'))
    url = '/api/v2/shopping'
    catalog = url + '/catalog'
    categories = alice.get(catalog, headers=scopes[0]).json()['categories']
    daily, travel = [category['id'] for category in categories]
    order_url = f'{url}/categories/{daily}/order'

    def add(name, category=None):
        identity = str(uuid4())
        assert alice.post(url, headers=scopes[0], json={'id': identity, 'name': name, 'category_id': category}).status_code == 204
        return identity

    def pending(client, scope, category):
        return [r['id'] for r in client.get(catalog, headers=scope).json()['items']
                if r['category_id'] == category and r['purchased_at'] is None]

    a, b, c = add('甲'), add('乙', daily), add('丙', daily)
    d = add('旅行', travel)
    request = {'previous': [a, b, c], 'items': [c, a, b]}
    assert pending(alice, scopes[0], daily) == [a, b, c]
    assert carol.put(order_url, headers=scopes[2], json=request).status_code == 404
    assert alice.put(order_url, headers=scopes[0], json={'previous': [a, b, c], 'items': [c, a, d]}).status_code == 409
    assert alice.put(order_url, headers=scopes[0], json=request).status_code == 204
    assert alice.put(order_url, headers=scopes[0], json=request).status_code == 204
    assert bob.put(order_url, headers=scopes[1], json={'previous': [a, b, c], 'items': [b, c, a]}).status_code == 409
    assert pending(bob, scopes[1], daily) == [c, a, b]
    assert pending(bob, scopes[1], travel) == [d]

    newcomer = add('追加物品')
    assert pending(bob, scopes[1], daily) == [c, a, b, newcomer]
    assert bob.put(order_url, headers=scopes[1], json={'previous': [c, a, b], 'items': [b, a, c]}).status_code == 409
    assert alice.put(f'{url}/{c}', headers=scopes[0], json={'purchased': True}).status_code == 204
    assert pending(bob, scopes[1], daily) == [a, b, newcomer]
    assert bob.put(order_url, headers=scopes[1], json={'previous': [c, a, b, newcomer], 'items': [b, a, c, newcomer]}).status_code == 409
    assert alice.put(f'{url}/{a}/category', headers=scopes[0], json={'category_id': travel}).status_code == 204
    assert pending(bob, scopes[1], travel) == [a, d]


def test_schema17_adds_only_nullable_shopping_position(home):
    path, _, (alice, _, _) = home
    family = create(alice, '迁移排序家庭')
    scope = headers(alice, family)
    url = '/api/v2/shopping'
    for name in ('原第一项', '原第二项'):
        assert alice.post(url, headers=scope, json={'id': str(uuid4()), 'name': name}).status_code == 204
    original_catalog = alice.get(url + '/catalog', headers=scope).json()
    with connect(path) as db:
        db.execute('ALTER TABLE shopping_items DROP COLUMN sort_position')
        db.execute("DELETE FROM schema_migrations WHERE name='shopping-order-v1'")
        db.execute('PRAGMA user_version=17')
        db.commit()
        original = capture(db)
    assert preflight(path) == 'previous'
    assert migrate_database(path)
    assert not migrate_database(path)
    with connect(path) as db:
        verify(db, original)
        assert db.execute('SELECT count(*) FROM shopping_items WHERE sort_position IS NOT NULL').fetchone()[0] == 0
    assert alice.get(url + '/catalog', headers=scope).json() == original_catalog
