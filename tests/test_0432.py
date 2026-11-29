"""0.43.2: name stand orders reach the shared records unbatched; another computer takes them in as ready to make
(a stand's colours come with the product, so no "No colour in the order"). Runs without the shared Postgres:
the record is handed to sync.merge as the shared records would send it."""
import time

import pytest

from snapstl import db, products, shop, sync


def record(oid, sku, raw, color=None, **kw):
    return {"order_id": oid, "sku": sku, "state": "released", "state_at": time.time(), "status_at": "2026-11-29",
            "source_status": "PRINT", "raw_name": raw, "name": raw, "color": color, "quantity": 1,
            "order_date": "2026-11-29", "computer_id": "other-computer", "computer_name": "PC A", **kw}


@pytest.fixture
def con():
    ids = ("ZS1", "ZS2", "ZS3", "ZO1", "ZO2")
    with db.tx() as c:
        yield c
        c.execute(f"DELETE FROM orders WHERE order_id IN ({','.join('?' * len(ids))})", ids)


def state(con, oid):
    r = con.execute("SELECT state, review_reason FROM orders WHERE order_id=?", (oid,)).fetchone()
    return r["state"], r["review_reason"]


def test_stand_orders_from_the_shared_records_are_ready_to_make(con):
    sync.merge(con, record("ZS1", "Magicians_174", "Sidharth"))
    sync.merge(con, record("ZS2", "Magicians_156", "Sahil"))
    sync.merge(con, record("ZO1", "Magicians_35", "Ayra", "Pink"))
    sync.merge(con, record("ZO2", "Magicians_35", "Riya"))  # an organizer still needs its colour
    assert state(con, "ZS1") == ("ready", None) and state(con, "ZS2") == ("ready", None)
    assert state(con, "ZO1") == ("ready", None)
    assert state(con, "ZO2") == ("needs_review", "No colour in the order")


def test_stand_approved_or_renamed_elsewhere_stays_ready(con):
    sync.merge(con, record("ZS3", "Magicians_117", "Nora", app_state="ready"))
    assert state(con, "ZS3") == ("ready", None)
    sync.merge(con, record("ZS3", "Magicians_117", "Nora", name="Noraa", state_at=time.time() + 5))
    assert con.execute("SELECT name FROM orders WHERE order_id='ZS3'").fetchone()[0] == "Noraa"
    assert state(con, "ZS3")[0] == "ready"
    assert sync._evaluate({"sku": "Magicians_117"}, "PRINT") == "ready"
    assert sync._evaluate({"sku": "Magicians_35"}, "PRINT") == "needs_review"


def test_waiting_stand_orders_are_shared(con):
    """Not only once batched: a ready stand order goes too (products SnapSTL doesn't make never reach the
    local orders, ingest leaves them out)."""
    t = db.now()
    for oid, sku in (("ZS1", "Magicians_174"), ("ZO1", "Magicians_35"), ("ZS2", "Magicians_156")):
        con.execute("INSERT INTO orders(order_id, sku, state, first_seen, updated_at) VALUES (?,?, 'ready', ?, ?)",
                    (oid, sku, t, t))
    shared = {r[0] for r in con.execute(f"SELECT order_id FROM orders WHERE order_id IN ('ZS1','ZO1','ZS2') "
                                        f"AND {products.shared_sql()}")}
    assert shared == {"ZS1", "ZO1", "ZS2"}


def test_shop_bridge_words_a_stand_name_like_the_report():
    sql = shop._bridge_sql()
    assert "'Write your NAME here.: '" in sql and "'Enter Your First Name: '" in sql
    assert all(f"'{s.lower()}'" in sql for p in products.STANDS for s in p.skus)
