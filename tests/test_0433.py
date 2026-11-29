"""0.43.3 download queue (owner, after download #507 — an old 21-letter name put back by Retry failed held up every
other name): a name that failed or got no answer goes to the back of the queue; Remove takes a name out; Retry
failed only retries names a batch still needs; a name over 18 letters goes to Check name before it is batched."""
import pytest

from snapstl import batches as B
from snapstl import computer, db, ingest

from .test_034 import listed, upload
from .test_flow import client  # noqa: F401  (client is a fixture)


@pytest.fixture(autouse=True)
def _clean_after(client):  # noqa: F811
    B.DOWNLOADER.next_after = 0.0
    yield
    B.DOWNLOADER.next_after = 0.0
    assert client.post("/api/maintenance/reset", json={"confirm": "RESET"}).status_code == 200


def _add(name, state="queued", attempts=0, batch_id=None, key=None, t=None, claimed_at=None):
    with db.tx() as con:
        return con.execute(
            "INSERT INTO downloads(cache_key,name,compartments,model_json,state,attempts,created_at,updated_at,"
            "batch_id,computer_id,claimed_at) VALUES (?,?,5,'{}',?,?,?,?,?,?,?)",
            (key or f"k-{name}", name, state, attempts, t or db.now(), db.now(), batch_id, computer.ID, claimed_at),
        ).lastrowid


def _row(jid):
    with db.tx() as con:
        return dict(con.execute("SELECT * FROM downloads WHERE id=?", (jid,)).fetchone())


def _order():
    out = []
    while (d := B._claim_next()) is not None:
        out.append(d["name"])
        with db.tx() as con:
            con.execute("UPDATE downloads SET state='done' WHERE id=?", (d["id"],))
    return out


def test_a_failed_name_goes_to_the_back(client):  # noqa: F811
    _add("Aria", t=1.0)
    _add("Bela", t=2.0)
    _add("Cara", t=3.0)
    first = B._claim_next()
    assert first["name"] == "Aria"
    B.store_failure(first["id"], "MakerWorld said no")
    assert _row(first["id"])["state"] == "queued" and _row(first["id"])["requeued_at"]
    assert _order() == ["Bela", "Cara", "Aria"]  # Aria tries again after the others


def test_no_answer_goes_to_the_back_then_fails(client):  # noqa: F811
    old = db.now() - B.CLAIM_TIMEOUT_S - 5
    a = _add("Wonderfulbirthdaygirl", state="claimed", attempts=1, t=1.0, claimed_at=old)
    _add("Bela", t=2.0)
    assert B._claim_next()["name"] == "Bela"  # the stuck name went to the back
    r = _row(a)
    assert r["state"] == "queued" and "No answer from MakerWorld" in r["error"]
    # its last try: failed, never tried forever
    with db.tx() as con:
        con.execute("UPDATE downloads SET state='claimed', attempts=3, claimed_at=? WHERE id=?", (old, a))
    B._claim_next()
    r = _row(a)
    assert r["state"] == "failed" and "too long" in r["error"]


def test_remove_a_name(client):  # noqa: F811
    q = _add("Aria")
    gen = _add("Bela", state="claimed", attempts=1, claimed_at=db.now())
    done = _add("Cara", state="done")
    r = client.post(f"/api/downloads/{q}/remove", json={"staff": "Ravi"})
    assert r.status_code == 200 and _row(q)["state"] == "removed" and "Ravi" in _row(q)["error"]
    assert client.post(f"/api/downloads/{gen}/remove", json={}).status_code == 200
    # the helper was on it: its failure / release afterwards doesn't put it back
    assert client.post(f"/api/helper/jobs/{gen}/fail", json={"error": "MakerWorld said no"}).status_code == 200
    client.post(f"/api/helper/jobs/{gen}/release")
    B.store_busy(gen, "MakerWorld busy: try later")
    assert _row(gen)["state"] == "removed"
    assert client.post(f"/api/downloads/{done}/remove", json={}).status_code == 400
    assert client.post("/api/downloads/999999/remove", json={}).status_code == 404
    items = {x["id"] for x in client.get("/api/downloads").json()["items"]}
    assert q not in items and gen not in items
    with db.tx() as con:
        acts = [r[0] for r in con.execute("SELECT text FROM activity WHERE kind='download'")]
    assert any("Aria" in a and "removed" in a and "Ravi" in a for a in acts)


def _batch_with(client, names):  # noqa: F811
    upload(client, [(f"Q{i}", "", "PRINT", n, "20-11-2026") for i, n in enumerate(names)])
    r = client.post("/api/batches", json={"order_ids": [f"Q{i}" for i in range(len(names))]})
    assert r.status_code == 200, r.text
    return r.json()


def test_a_removed_name_no_longer_holds_up_its_batch(client):  # noqa: F811
    out = _batch_with(client, ["Tara", "Mina"])
    bid = out["batch_id"]
    rows = {x["name"]: x for x in client.get("/api/downloads").json()["items"] if x["batch_id"] == bid}
    assert set(rows) == {"Tara", "Mina"}
    r = client.post(f"/api/downloads/{rows['Mina']['id']}/remove", json={}).json()
    assert r["needed"] is True and r["batch_id"] == bid
    with db.tx() as con:
        b = dict(con.execute("SELECT * FROM batches WHERE id=?", (bid,)).fetchone())
    p = B.batch_progress(b)
    assert p["models"] == 2 and p["failed"] == 1  # counted like a failed name: the batch doesn't wait for it


def test_retry_failed_only_for_names_still_needed(client):  # noqa: F811
    out = _batch_with(client, ["Tara"])
    bid = out["batch_id"]
    tara = next(x for x in client.get("/api/downloads").json()["items"] if x["batch_id"] == bid)
    key = _row(tara["id"])["cache_key"]
    with db.tx() as con:
        con.execute("UPDATE downloads SET state='failed', attempts=3, error='x' WHERE id=?", (tara["id"],))
    dup = _add("Tara", state="failed", attempts=3, batch_id=bid, key=key, t=1.0)  # another failed row of the same model
    old = _add("Wonderfulbirthdaygirl", state="failed", attempts=3, batch_id=None)  # an old leftover
    r = client.post("/api/downloads/retry").json()
    assert r == {"requeued": 1, "dropped": 2}
    # the newest row of that model goes back (once), the other is removed
    assert _row(dup)["state"] == "queued" and _row(dup)["attempts"] == 0 and _row(dup)["requeued_at"]
    assert _row(tara["id"])["state"] == "removed" and "already in the queue" in _row(tara["id"])["error"]
    assert _row(old)["state"] == "removed" and "no batch needs it" in _row(old)["error"]
    assert client.post("/api/downloads/retry").json() == {"requeued": 0, "dropped": 0}


def test_long_names_are_caught():
    assert ingest.too_long("Wonderful") is None and ingest.too_long("Abcdefghijklmnopqr") is None  # 18: fine
    assert "19 letters" in ingest.too_long("Abcdefghijklmnopqrs")
    name, why = ingest.clean_name("Wonderfulbirthdaygirl")
    assert name == "Wonderfulbirthdaygirl" and "too long for MakerWorld" in why and "Very long" not in why
    assert "Very long name (16" in ingest.clean_name("Abcdefghijklmnop")[1]  # 16–18: a check, not a block


def test_a_long_name_is_never_batched(client):  # noqa: F811
    upload(client, [("L1", "", "PRINT", "Wonderfulbirthdaygirl", "20-11-2026"), ("L2", "", "PRINT", "Tara", "20-11-2026")])
    got = listed(client)
    assert got["L1"]["tab"] == "check_name" and "too long for MakerWorld" in got["L1"]["review_reason"]
    # confirmed as it is: refused; shortened: fine
    r = client.post("/api/orders/L1/name", json={"name": "Wonderfulbirthdaygirl"})
    assert r.status_code == 400 and "too long" in r.text
    # a Ready order from before 0.43.3 with a long name goes to Check name when it would be batched
    with db.tx() as con:
        con.execute("UPDATE orders SET state='ready', review_reason=NULL WHERE order_id='L1'")
    r = client.post("/api/batches", json={"order_ids": ["L1", "L2"]})
    assert r.status_code == 200, r.text
    assert r.json()["orders"] == 1 and r.json()["too_long"] == 1 and "Wonderfulbirthdaygirl" in r.json()["too_long_note"]
    assert listed(client)["L1"]["tab"] == "check_name"
    with db.tx() as con:
        con.execute("UPDATE orders SET state='ready', review_reason=NULL WHERE order_id='L1'")
    r = client.post("/api/batches", json={"order_ids": ["L1"]})
    assert r.status_code == 400 and "too long for MakerWorld" in r.text
    assert client.post("/api/orders/L1/name", json={"name": "Wonderful"}).status_code == 200
    assert listed(client)["L1"]["tab"] != "check_name"


def test_a_clubbed_order_waits_for_its_long_name(client):  # noqa: F811
    upload(client, [("K1", "CL1", "PRINT", "Tara", "20-11-2026"), ("K2", "CL1", "PRINT", "Mina", "20-11-2026")])
    with db.tx() as con:
        con.execute("UPDATE orders SET name='Wonderfulbirthdaygirl' WHERE order_id='K2'")
    r = client.post("/api/batches", json={"order_ids": ["K1"]})
    assert r.status_code == 400  # the whole clubbed order waits while K2 is shortened
    assert listed(client)["K2"]["tab"] == "check_name" and listed(client)["K1"]["tab"] == "to_make"


def test_adhoc_long_name_refused(client):  # noqa: F811
    with pytest.raises(ValueError, match="too long"):
        ingest.add_adhoc("Wonderfulbirthdaygirl", "9876543210", "pink")


def test_page_has_remove_and_retry_words():
    html = open("src/snapstl/static/index.html", encoding="utf-8").read()
    assert "data-dlrm" in html and "/remove`" in html and "too_long_note" in html and "r.dropped" in html
