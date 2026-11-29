"""0.44: requests from the WhatsApp support bot (botreq) go through the logistics page's own checks."""
from snapstl import botreq, db

from .test_logistics_page import client, detail, made, upload  # noqa: F401  (fixture)


def notes(oid):
    with db.tx() as con:
        return [r[0] for r in con.execute("SELECT text FROM order_notes WHERE order_id=? ORDER BY at", (oid,))]


def name_req(oid, name, color="baby pink", note="WhatsApp chat #212, confirmed by the customer"):
    return botreq.apply({"order_id": oid, "kind": "name", "name": name, "color": color, "note": note})


def test_name_change_from_the_bot(client):  # noqa: F811
    upload(client, [("B1", "PRINT")])
    assert name_req("B1", "Aanya") == ("applied", "Name Aanya, colour baby pink")
    o = detail(client, "B1")
    assert (o["name"], o["color"]) == ("Aanya", "baby pink")
    assert o["name_change_reason"].startswith("WhatsApp bot: WhatsApp chat #212") and o["name_confirmed_at"]
    assert any("Asha / pink → Aanya / baby pink" in n for n in notes("B1"))  # the proof on the order


def test_bot_name_rules_are_stricter_than_a_person(client):  # noqa: F811
    upload(client, [("B2", "PRINT")])
    for bad in ("Aanya Sharma", "aanya", "Aanya❤", "Abcdefghijklmnop", "A1"):
        status, why = name_req("B2", bad)
        assert status == "refused" and why.startswith("Name needs a person"), (bad, why)
    assert name_req("B2", "Aanya", color="gold")[0] == "refused"
    assert name_req("B2", "Aanya", color="")[0] == "refused"
    assert detail(client, "B2")["name"] == "Asha"  # nothing changed


def test_no_bot_name_change_once_in_a_batch(client):  # noqa: F811
    upload(client, [("B3", "PRINT")])
    made("B3")
    status, why = name_req("B3", "Aanya")
    assert status == "refused" and "before the order is in a batch" in why
    assert detail(client, "B3")["name"] == "Asha"


def test_express_from_the_bot_never_moves_a_date_later(client):  # noqa: F811
    upload(client, [("X1", "PRINT"), ("X2", "DELIVERED")])
    req = {"order_id": "X1", "kind": "express", "needed_by": "2026-12-05", "note": "chat #9: birthday"}
    assert botreq.apply(req) == ("applied", "Express by 2026-12-05")
    assert detail(client, "X1")["express_note"] == "WhatsApp bot: chat #9: birthday"
    assert botreq.apply({**req, "needed_by": "2026-12-08"}) == ("applied", "Already express by 2026-12-05 (kept)")
    assert botreq.apply({**req, "needed_by": "2026-12-03", "note": "chat #9: earlier"})[0] == "applied"
    o = detail(client, "X1")
    assert o["express_by"] == "2026-12-03" and o["express_note"].startswith("WhatsApp bot: chat #9: birthday | ")
    assert botreq.apply({**req, "order_id": "X2"}) == ("refused", "Express only for orders not shipped yet")
    assert botreq.apply({**req, "needed_by": "5/12"})[0] == "refused"


def test_bad_requests_are_refused_not_raised(client):  # noqa: F811
    assert botreq.apply({"order_id": "NOPE", "kind": "express", "needed_by": "2026-12-05", "note": "n"}) == \
        ("refused", "SnapSTL doesn't have this order")
    assert botreq.apply({"order_id": "X", "kind": "delete", "note": "n"})[0] == "refused"
    assert botreq.apply({"order_id": "X", "kind": "name", "note": ""})[0] == "refused"


def test_the_shared_table_is_in_the_setup_sql():
    from snapstl import sync

    assert "bot_requests" in sync._SETUP_SQL and "bot_requests_no_delete" in sync._SETUP_SQL


# ---- with a throwaway Postgres (SNAPSTL_TEST_DATABASE_URL): claims, results, stale requests ----
import os  # noqa: E402

import pytest  # noqa: E402

from snapstl import ingest, sync  # noqa: E402

from .test_sync import ok, order, remote, report, two  # noqa: E402,F401

needs_pg = pytest.mark.skipif(not os.environ.get("SNAPSTL_TEST_DATABASE_URL"), reason="needs a throwaway Postgres")


def bot_add(**r):
    with sync._remote() as rc:
        return rc.execute("INSERT INTO snapstl.bot_requests(order_id, kind, name, color, needed_by, note) "
                          "VALUES (%(order_id)s, %(kind)s, %(name)s, %(color)s, %(needed_by)s, %(note)s) RETURNING id",
                          {"name": None, "color": None, "needed_by": None, "note": "chat #5", **r}).fetchone()["id"]


def bot_rows():
    with sync._remote() as rc:
        return {r["id"]: r for r in rc.execute("SELECT * FROM snapstl.bot_requests ORDER BY id")}


@needs_pg
def test_one_computer_applies_each_request_and_every_computer_gets_it(two):  # noqa: F811
    pc = two
    data = report([("O1", "PRINT", "Asha", ""), ("O2", "PRINT", "Ravi", "")])
    for name in ("A", "B"):
        with pc(name):
            ingest.ingest(data, "r.csv")
            ok(sync.sync_now())
    n = bot_add(order_id="O1", kind="name", name="Aanya", color="baby pink")
    e = bot_add(order_id="O2", kind="express", needed_by="2026-12-05")
    bad = bot_add(order_id="O9", kind="express", needed_by="2026-12-05")
    with pc("A"):
        ok(sync.sync_now())
    rows = bot_rows()
    assert rows[n]["status"] == "applied" and rows[n]["taken_by"] == "PC A (id-A)" and rows[n]["done_at"]
    assert rows[e]["status"] == "applied" and rows[bad]["status"] == "refused"
    # the change was pushed before the result was written: the shared record already shows it
    r = remote("O1")
    assert (r["name"], r["color"], r["state"]) == ("Aanya", "baby pink", "released")
    assert remote("O2")["express_by"] == "2026-12-05"
    with pc("B"):
        ok(sync.sync_now())
        assert order("O1")["name"] == "Aanya" and order("O2")["express_by"] == "2026-12-05"
    assert {k: v["taken_by"] for k, v in bot_rows().items()} == {k: v["taken_by"] for k, v in rows.items()}


@needs_pg
def test_a_request_taken_but_never_finished_goes_to_error(two):  # noqa: F811
    pc = two
    with pc("A"):
        ingest.ingest(report([("O1", "PRINT", "Asha", "")]), "r.csv")
        ok(sync.sync_now())
    i = bot_add(order_id="O1", kind="express", needed_by="2026-12-05")
    with sync._remote() as rc:
        rc.execute("UPDATE snapstl.bot_requests SET status='taking', taken_by='PC X', "
                   "taken_at = now() - interval '11 minutes' WHERE id=%s", (i,))
    with pc("A"):
        ok(sync.sync_now())
        assert order("O1")["express_by"] is None  # never applied again by itself
    assert bot_rows()[i]["status"] == "error"


@needs_pg
def test_bot_requests_are_never_deleted(two):  # noqa: F811
    import psycopg

    pc = two
    with pc("A"):
        ok(sync.sync_now())
    bot_add(order_id="O1", kind="express", needed_by="2026-12-05")
    with pytest.raises(psycopg.Error), psycopg.connect(os.environ["SNAPSTL_TEST_DATABASE_URL"]) as c:
        c.execute("DELETE FROM snapstl.bot_requests")
