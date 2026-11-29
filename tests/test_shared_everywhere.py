"""One shared database (owner, 2026-11-29; CLAUDE.md): every SnapSTL computer shows the same work because it
reads the same records. These tests fail when a local table or an order column is added without saying
whether it is shared — so nothing SnapSTL handles itself quietly stays on one computer."""
from snapstl import db, sync


def _tables(con):
    return {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}


def test_every_local_table_is_shared_or_says_why_not():
    groups = (sync.SHARED_TABLES, sync.LOCAL_TABLES, sync.NOT_SHARED_YET)
    named = [t for g in groups for t in g]
    assert len(named) == len(set(named)), "a table is listed twice"
    with db.tx() as con:
        tables = _tables(con)
    missing = sorted(tables - set(named))
    assert not missing, (f"New local table(s) {missing}: share them through the shared records (sync.SHARED_TABLES) "
                         "— or, only for files on this computer's disk, its helper extension or Bambuddy's own "
                         "state, add them to sync.LOCAL_TABLES with the reason (CLAUDE.md: One shared database)")
    assert not sorted(set(named) - tables), "a listed table no longer exists: take it off the list"
    assert all(why.strip() for g in (sync.LOCAL_TABLES, sync.NOT_SHARED_YET) for why in g.values())


def test_shared_tables_exist_in_the_shared_records():
    sql = sync.schema_sql()
    for local, remote in sync.SHARED_TABLES.items():
        name = remote if "." in remote else f"{sync.SCHEMA}.{remote}"
        assert f"TABLE IF NOT EXISTS {name} " in sql, f"{local} → {name} isn't in the shared records"


def test_every_order_column_is_shared_or_says_why_not():
    with db.tx() as con:
        cols = {r[1] for r in con.execute("PRAGMA table_info(orders)")}
    unshared = sorted(cols - set(sync._COLS) - set(sync.LOCAL_ORDER_COLS))
    assert not unshared, (f"New order column(s) {unshared} don't reach the shared records: add them to sync._COLS "
                          "(and the merge rules) — or to sync.LOCAL_ORDER_COLS with the reason")
    assert not sorted(set(sync.LOCAL_ORDER_COLS) - cols), "a listed order column no longer exists"


def test_not_shared_yet_only_shrinks():
    """The gaps known on 2026-11-29. Share one → take it off NOT_SHARED_YET and this list. Never add to it:
    a new table SnapSTL handles itself is shared from the start."""
    known = {"floor_events", "care_log", "print_failures", "activity"}
    assert set(sync.NOT_SHARED_YET) <= known, "NOT_SHARED_YET may only shrink — share the new table instead"
