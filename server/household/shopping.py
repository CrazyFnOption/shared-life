"""A categorized shopping list per active family."""

from datetime import UTC, datetime
from uuid import NAMESPACE_URL, UUID, uuid5

from pydantic import BaseModel, Field, StrictBool

from server.accounting.families import require_shared
from server.memos.service import fail


def migrate(db):
    db.execute("""CREATE TABLE shopping_items (
        id TEXT PRIMARY KEY, family_id TEXT NOT NULL REFERENCES families(id),
        name TEXT NOT NULL, created_by TEXT NOT NULL REFERENCES users(id),
        created_at TEXT NOT NULL, purchased_at TEXT
    )""")
    db.execute("CREATE INDEX shopping_family_items ON shopping_items(family_id, purchased_at, created_at)")


def migrate_categories(db):
    db.execute("""CREATE TABLE shopping_categories (
        id TEXT PRIMARY KEY, family_id TEXT NOT NULL REFERENCES families(id),
        name TEXT NOT NULL, UNIQUE(family_id, name)
    )""")
    db.execute("ALTER TABLE shopping_items ADD COLUMN category_id TEXT REFERENCES shopping_categories(id)")


def migrate_order(db):
    db.execute("ALTER TABLE shopping_items ADD COLUMN sort_position INTEGER")


def category_id(family, key):
    return str(uuid5(NAMESPACE_URL, f'tongzai/shopping-category/{family}/{key}'))


def category_deleted(db, family, identity):
    return db.execute("""SELECT 1 FROM category_tombstones
        WHERE scope='shopping' AND namespace=? AND name=?""", (family, identity)).fetchone() is not None


def categories_for(db, family):
    # An older server may materialize a virtual category after its deletion.
    # Honor the persisted row so purchases made during rollback stay visible.
    categories = {category_id(family, 'daily'): '日常用品'}
    travel = category_id(family, 'travel')
    if not category_deleted(db, family, travel):
        categories[travel] = '旅行用品'
    categories.update(db.execute('SELECT id, name FROM shopping_categories WHERE family_id=? ORDER BY rowid',
                                 (family,)).fetchall())
    return categories


def ensure_category(db, family, identity):
    categories = categories_for(db, family)
    if identity not in categories:
        fail('shopping_category_not_found', 404)
    db.execute('INSERT INTO shopping_categories(id, family_id, name) VALUES (?, ?, ?) ON CONFLICT(id) DO NOTHING',
               (identity, family, categories[identity]))
    return identity


def pending_items(db, family):
    default = category_id(family, 'daily')
    return db.execute("""SELECT id, name, purchased_at, coalesce(category_id, ?) AS category_id
        FROM shopping_items WHERE family_id=? AND purchased_at IS NULL
        ORDER BY sort_position IS NULL, sort_position, created_at, id""", (default, family)).fetchall()


class CategoryName(BaseModel):
    name: str = Field(min_length=1, max_length=24)


class NewCategory(CategoryName):
    id: UUID


class CategoryChoice(BaseModel):
    category_id: UUID


class ItemName(BaseModel):
    name: str = Field(min_length=1, max_length=120)


class NewItem(ItemName):
    id: UUID
    category_id: UUID | None = None


class ItemState(BaseModel):
    purchased: StrictBool


class ItemOrder(BaseModel):
    previous: list[UUID]
    items: list[UUID]


def register_routes(app, Database, ExpectedUser):
    @app.get('/api/v2/shopping')
    def items(db: Database, user: ExpectedUser):
        db.execute('BEGIN')
        family = require_shared(db, user['id'])
        rows = db.execute("""SELECT id, name, purchased_at FROM shopping_items
            WHERE family_id=? AND purchased_at IS NULL ORDER BY created_at, id""", (family,)).fetchall()
        db.commit()
        return [dict(row) for row in rows]

    @app.get('/api/v2/shopping/catalog')
    def catalog(db: Database, user: ExpectedUser):
        db.execute('BEGIN')
        family = require_shared(db, user['id'])
        categories = categories_for(db, family)
        default = category_id(family, 'daily')
        rows = pending_items(db, family)
        db.commit()
        return {'default_category_id': default,
                'categories': [{'id': identity, 'name': name} for identity, name in categories.items()],
                'items': [dict(row) for row in rows]}

    @app.post('/api/v2/shopping/categories', status_code=204)
    def create_category(body: NewCategory, db: Database, user: ExpectedUser):
        name = body.name.strip()
        if not name:
            fail('shopping_name_required', 422)
        db.execute('BEGIN IMMEDIATE')
        family = require_shared(db, user['id'])
        identity = category_id(family, f'custom/{body.id}')
        categories = categories_for(db, family)
        if identity in categories:
            if categories[identity] != name:
                fail('shopping_id_reused')
        else:
            if category_deleted(db, family, identity):
                fail('shopping_category_deleted')
            if name in categories.values():
                fail('shopping_category_name_taken')
            db.execute('INSERT INTO shopping_categories(id, family_id, name) VALUES (?, ?, ?)', (identity, family, name))
        db.commit()

    @app.put('/api/v2/shopping/categories/{identity}', status_code=204)
    def rename_category(identity: UUID, body: CategoryName, db: Database, user: ExpectedUser):
        name = body.name.strip()
        if not name:
            fail('shopping_name_required', 422)
        db.execute('BEGIN IMMEDIATE')
        family = require_shared(db, user['id'])
        identity = str(identity)
        categories = categories_for(db, family)
        if identity not in categories:
            fail('shopping_category_not_found', 404)
        if any(other != identity and existing == name for other, existing in categories.items()):
            fail('shopping_category_name_taken')
        db.execute("""INSERT INTO shopping_categories(id, family_id, name) VALUES (?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET name=excluded.name""", (identity, family, name))
        db.commit()

    @app.delete('/api/v2/shopping/categories/{identity}', status_code=204)
    def delete_category(identity: UUID, db: Database, user: ExpectedUser):
        db.execute('BEGIN IMMEDIATE')
        family = require_shared(db, user['id'])
        identity = str(identity)
        if identity == category_id(family, 'daily'):
            fail('shopping_default_category_required')
        if identity not in categories_for(db, family):
            if category_deleted(db, family, identity):
                db.commit()
                return
            fail('shopping_category_not_found', 404)

        # Clear references from pending items and legacy purchases before removing the category.
        db.execute('UPDATE shopping_items SET category_id=NULL, sort_position=NULL WHERE category_id=? AND family_id=?',
                   (identity, family))
        db.execute('DELETE FROM shopping_categories WHERE id=? AND family_id=?', (identity, family))
        db.execute("INSERT OR IGNORE INTO category_tombstones(scope, namespace, name) VALUES ('shopping', ?, ?)",
                   (family, identity))
        db.commit()

    @app.put('/api/v2/shopping/categories/{identity}/order', status_code=204)
    def reorder_category(identity: UUID, body: ItemOrder, db: Database, user: ExpectedUser):
        db.execute('BEGIN IMMEDIATE')
        family = require_shared(db, user['id'])
        identity = str(identity)
        if identity not in categories_for(db, family):
            fail('shopping_category_not_found', 404)
        current = [row['id'] for row in pending_items(db, family) if row['category_id'] == identity]
        ordered = [str(item) for item in body.items]
        if ordered == current:
            db.commit()
            return
        if current != [str(item) for item in body.previous] or len(ordered) != len(current) or set(ordered) != set(current):
            fail('shopping_order_changed')
        db.executemany('UPDATE shopping_items SET sort_position=? WHERE id=? AND family_id=?',
                       ((position, item, family) for position, item in enumerate(ordered)))
        db.commit()

    @app.post('/api/v2/shopping', status_code=204)
    def add(body: NewItem, db: Database, user: ExpectedUser):
        name = body.name.strip()
        if not name:
            fail('shopping_name_required', 422)
        db.execute('BEGIN IMMEDIATE')
        family = require_shared(db, user['id'])
        identity = str(body.id)
        row = db.execute('SELECT family_id, created_by, name FROM shopping_items WHERE id=?', (identity,)).fetchone()
        if row:
            if tuple(row) != (family, user['id'], name):
                fail('shopping_id_reused')
        else:
            removed = db.execute("""SELECT 1 FROM category_tombstones
                WHERE scope='shopping-item' AND namespace='id' AND name=?""", (identity,)).fetchone()
            if removed:
                fail('shopping_item_removed')
            category = ensure_category(db, family, str(body.category_id)) if body.category_id else None
            db.execute('''INSERT INTO shopping_items(id, family_id, name, created_by, created_at, category_id)
                VALUES (?, ?, ?, ?, ?, ?)''', (identity, family, name, user['id'], datetime.now(UTC).isoformat(), category))
        db.commit()

    @app.put('/api/v2/shopping/{item_id}', status_code=204)
    def update(item_id: UUID, body: ItemState, db: Database, user: ExpectedUser):
        db.execute('BEGIN IMMEDIATE')
        family = require_shared(db, user['id'])
        params = (str(item_id), family)
        if body.purchased:
            found = db.execute('''DELETE FROM shopping_items
                WHERE id=? AND family_id=? AND purchased_at IS NULL''', params).rowcount
        else:
            # Older clients may still send the undo request. It cannot restore a purchase.
            found = db.execute('''SELECT 1 FROM shopping_items
                WHERE id=? AND family_id=? AND purchased_at IS NULL''', params).fetchone()
        if not found:
            fail('shopping_item_not_found', 404)
        if body.purchased:
            # Keep only the ID so a lost create response cannot resurrect the item.
            db.execute("INSERT OR IGNORE INTO category_tombstones(scope, namespace, name) VALUES ('shopping-item', 'id', ?)",
                       (str(item_id),))
        db.commit()

    @app.put('/api/v2/shopping/{item_id}/name', status_code=204)
    def rename_item(item_id: UUID, body: ItemName, db: Database, user: ExpectedUser):
        name = body.name.strip()
        if not name:
            fail('shopping_name_required', 422)
        db.execute('BEGIN IMMEDIATE')
        family = require_shared(db, user['id'])
        changed = db.execute('UPDATE shopping_items SET name=? WHERE id=? AND family_id=?',
                             (name, str(item_id), family))
        if not changed.rowcount:
            fail('shopping_item_not_found', 404)
        db.commit()

    @app.put('/api/v2/shopping/{item_id}/category', status_code=204)
    def move(item_id: UUID, body: CategoryChoice, db: Database, user: ExpectedUser):
        db.execute('BEGIN IMMEDIATE')
        family = require_shared(db, user['id'])
        category = ensure_category(db, family, str(body.category_id))
        changed = db.execute("""UPDATE shopping_items
            SET sort_position=CASE WHEN coalesce(category_id, ?)=? THEN sort_position ELSE NULL END,
                category_id=?
            WHERE id=? AND family_id=?""", (category_id(family, 'daily'), category, category, str(item_id), family))
        if not changed.rowcount:
            fail('shopping_item_not_found', 404)
        db.commit()
