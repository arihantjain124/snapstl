"""0.44.0 (owner): the Print page the same on every computer (published by the computer that prints, view only
elsewhere), Verify from any computer (carried out by the computer that prints), and the Orders tab that differed
between a computer and the shared records (offers kept an older view; old skips never sent)."""
import json
import time

import pytest

from snapstl import computer, db, remote, sync

from .test_029 import ROWS, report as report_029
from .test_flow import client  # noqa: F401  (client is a fixture)


@pytest.fixture(autouse=True)
def _clean_after(client):  # noqa: F811
    yield
    assert client.post("/api/maintenance/reset", json={"confirm": "RESET"}).status_code == 200


BOARD = {
    "bases": [{"batch": "Batch #1", "batch_id": 1, "file": "Bases/a.3mf", "kind": "bases", "names": ["Wonderful"],
               "colors": [], "suggested": 7, "footprints": [[1, 2]], "slice": {"state": "done"},
               "choices": [{"id": 7, "name": "X2", "trays": [1, 2]}, {"id": 8, "name": "X3"}]}],
    "names": [], "stands": [], "verify": [{"name": "Wonderful", "items": []}], "completed": [],
    "printers": [{"id": 7, "name": "X2", "ip": "10.0.0.9", "serial": "SECRET", "defaults": {"x": 1},
                  "status": {"connected": True, "state": "RUNNING", "progress": 40, "secret": 1},
                  "spools": [{"tray": 0, "slot": "A1", "color": "white", "hex": "FFFFFF", "k": 1}]}],
    "status": {"connected": True, "url": "http://127.0.0.1:8000"}, "worker": {"log": ["x"]}, "merge": [{"a": 1}],
}


def test_strip_keeps_what_is_shown_and_nothing_to_act_with():
    s = remote.strip(BOARD)
    row = s["bases"][0]
    assert row["choices"] == [] and row["suggested_name"] == "X2" and "footprints" not in row and "slice" not in row
    p = s["printers"][0]
    assert "ip" not in p and "serial" not in p and "defaults" not in p and "secret" not in p["status"]
    assert p["spools"][0]["color"] == "white" and "k" not in p["spools"][0]
    assert "worker" not in s and "merge" not in s and s["status"]["url"] == ""
    assert s["verify"] == BOARD["verify"]
    json.dumps(s)


def test_print_page_shows_the_computer_that_prints(client, monkeypatch):  # noqa: F811
    other = {"computer_id": "farm", "computer_name": "FARM", "version": "0.44.0", "at": time.time(),
             "board": remote.strip(BOARD)}
    monkeypatch.setattr(sync, "enabled", lambda: True)
    monkeypatch.setattr(remote, "boards", lambda fresh=False, wait=True: [other])
    r = client.get("/api/makeit").json()  # no batches of its own: the other computer's page, view only
    assert r["view_of"]["computer_name"] == "FARM" and r["bases"][0]["suggested_name"] == "X2"
    assert r["others"][0]["computer_id"] == "farm" and "board" not in r["others"][0]
    r = client.get("/api/makeit?of=local").json()
    assert "view_of" not in r and r["others"][0]["computer_id"] == "farm"
    monkeypatch.setattr(remote, "owns_batches", lambda: True)  # it prints itself: its own page by default
    assert "view_of" not in client.get("/api/makeit").json()
    assert client.get("/api/makeit?of=farm").json()["view_of"]["computer_id"] == "farm"


def test_remote_run_route(client, monkeypatch):  # noqa: F811
    got = {}
    monkeypatch.setattr(remote, "ask", lambda to, path, body: got.update(to=to, path=path, body=body) or {"ok": True})
    r = client.post("/api/remote/run", json={"to": "farm", "path": "/api/verify", "body": {"staff": "Asha"}})
    assert r.status_code == 200 and got == {"to": "farm", "path": "/api/verify", "body": {"staff": "Asha"}}

    def refuse(to, path, body):
        raise remote.RemoteError("Wonderful is already checked by Asha")

    monkeypatch.setattr(remote, "ask", refuse)
    r = client.post("/api/remote/run", json={"to": "farm", "path": "/api/verify", "body": {}})
    assert r.status_code == 409 and "already checked" in r.json()["detail"]


def test_run_uses_the_same_code_as_the_buttons(client, monkeypatch):  # noqa: F811
    from snapstl import verify

    got = {}
    monkeypatch.setattr(verify, "submit", lambda c, staff, res, note="": got.update(staff=staff, res=res) or {"fixes": []})
    monkeypatch.setattr(verify, "letter_pieces", lambda b, p, i: [{"n": 0, "label": "W", "rings": []}])
    assert remote.run("/api/verify", {"staff": "Asha", "results": [{"result": "good"}]}) == {"fixes": []}
    assert got == {"staff": "Asha", "res": [{"result": "good"}]}
    assert remote.run("/api/verify/letters", {"batch_id": 1, "plate": "p", "idx": 0})["pieces"][0]["label"] == "W"
    with pytest.raises(ValueError):
        remote.run("/api/makeit/start", {})


class _Res:
    def __init__(self, rows):
        self.rows = rows

    def fetchone(self):
        return self.rows[0] if self.rows else None

    def fetchall(self):
        return self.rows


class _FakeLink:
    """Plays the shared records for remote.py: the asking side and the side that carries it out."""

    def __init__(self):
        self.reqs: dict[str, dict] = {}
        self.sql: list[str] = []

    def run(self, fn):
        return fn(self)

    def execute(self, sql, params=()):
        self.sql.append(sql)
        if sql.startswith(f"INSERT INTO {sync.SCHEMA}.print_requests"):
            uid, to, frm, name, path, body = params
            self.reqs[uid] = {"uid": uid, "to_computer": to, "path": path, "body": body, "state": "new",
                              "result": None, "error": None, "created_at": time.time()}
            return _Res([])
        if "SET state = 'working'" in sql:
            got = [r for r in self.reqs.values() if r["to_computer"] == params[0] and r["state"] == "new"]
            for r in got:
                r["state"] = "working"
            return _Res([dict(r) for r in got])
        if sql.startswith(f"SELECT state, result, error FROM {sync.SCHEMA}.print_requests"):
            return _Res([self.reqs[params[0]]])
        if "SET state = 'cancelled'" in sql and "uid = %s" in sql:
            r = self.reqs[params[0]]
            if r["state"] == "new":
                r["state"] = "cancelled"
                return _Res([{"uid": r["uid"]}])
            return _Res([])
        if "SET state = %s, result = %s" in sql:
            st, res, err, uid = params
            self.reqs[uid].update(state=st, result=res, error=err)
            return _Res([])
        return _Res([])


def test_ask_is_carried_out_by_the_computer_that_prints(monkeypatch):
    link = _FakeLink()
    monkeypatch.setattr(remote, "_ASK", link)
    monkeypatch.setattr(remote, "_SERVE", link)
    monkeypatch.setattr(computer, "ID", "farm")
    monkeypatch.setattr(remote, "run", lambda path, body: {"fixes": [], "staff": body["staff"]})
    published = []
    monkeypatch.setattr(remote, "BOARD_FN", lambda: BOARD)
    monkeypatch.setattr(remote, "publish", lambda b: published.append([r["state"] for r in link.reqs.values()]))
    monkeypatch.setattr(sync.LOOP, "kick", lambda: None)
    # the asking side waits; meanwhile the computer that prints (same fake records) takes it on its next tick
    monkeypatch.setattr(time, "sleep", lambda s: remote.SERVER.serve())
    assert remote.ask("farm", "/api/verify", {"staff": "Asha"}) == {"fixes": [], "staff": "Asha"}
    assert published == [["done"]], "0.44.2: the answer first (the person hears back at once), then the page"
    with pytest.raises(remote.RemoteError, match="Only checks"):
        remote.ask("farm", "/api/makeit/start", {})


def test_ask_refused_and_not_taken(monkeypatch):
    from snapstl import extras

    link = _FakeLink()
    monkeypatch.setattr(remote, "_ASK", link)
    monkeypatch.setattr(remote, "_SERVE", link)
    monkeypatch.setattr(computer, "ID", "farm")
    monkeypatch.setattr(remote, "BOARD_FN", None)
    monkeypatch.setattr(sync.LOOP, "kick", lambda: None)

    def no(path, body):
        raise extras.ExtraError("That item isn't on this batch's plates")

    monkeypatch.setattr(remote, "run", no)
    monkeypatch.setattr(time, "sleep", lambda s: remote.SERVER.serve())
    with pytest.raises(remote.RemoteError, match="isn't on this batch"):
        remote.ask("farm", "/api/verify", {})
    # nobody takes it (the computer that prints is off): cancelled, never run late
    monkeypatch.setattr(time, "sleep", lambda s: None)
    with pytest.raises(remote.RemoteError, match="nothing was saved"):
        remote.ask("elsewhere", "/api/verify", {}, wait_s=-1)
    assert [r["state"] for r in link.reqs.values() if r["to_computer"] == "elsewhere"] == ["cancelled"]


def _orders():
    from snapstl import ingest

    ingest.ingest(report_029(ROWS), "r.csv")
    with db.tx() as con:
        ids = [r[0] for r in con.execute("SELECT order_id FROM orders WHERE state IN ('ready','needs_review') "
                                         "ORDER BY order_id LIMIT 3")]
        con.execute("UPDATE orders SET in_remote=1")
        con.execute("DELETE FROM sync_outbox")
        con.execute("DELETE FROM sync_state WHERE key=?", (sync.VIEW_CHECK,))
    return ids


def test_views_that_differ_are_sent_again_once_a_day(client):  # noqa: F811
    a, b, c = _orders()
    with db.tx() as con:
        con.execute("UPDATE orders SET state='skipped', state_at=100 WHERE order_id=?", (b,))
        con.execute("DELETE FROM sync_outbox")  # sent long ago
        L ={r[0]: (r[1], r[2]) for r in con.execute("SELECT order_id, state, state_at FROM orders WHERE order_id IN (?,?,?)", (a, b, c))}

    class RC:
        def execute(self, sql, params=()):
            return [{"order_id": a, "app_state": "needs_review" if L[a][0] == "ready" else "ready", "state_at": L[a][1]},
                    {"order_id": b, "app_state": "not_needed", "state_at": 500.0},  # newer, but a person skipped it here
                    {"order_id": c, "app_state": "ready" if L[c][0] == "needs_review" else "needs_review",
                     "state_at": L[c][1] + 999}]  # theirs is newer: left to the pull

    assert sync._check_views(RC()) == 2
    with db.tx() as con:
        q = {r[0] for r in con.execute("SELECT order_id FROM sync_outbox")}
        at_b = con.execute("SELECT state_at FROM orders WHERE order_id=?", (b,)).fetchone()[0]
    assert q == {a, b} and at_b > 500  # newer than the record, so the rules take the skip
    assert sync._check_views(RC()) == 0  # once a day


def test_an_offer_that_kept_an_older_view_is_sent_again(client, monkeypatch):  # noqa: F811
    a, b, _ = _orders()
    with db.tx() as con:
        con.execute("UPDATE orders SET in_remote=0, state='needs_review', state_at=200 WHERE order_id IN (?,?)", (a, b))
        con.execute("DELETE FROM sync_outbox WHERE order_id NOT IN (?,?)", (a, b))
        for k in (sync.TABS_SENT, sync.VIEW_SENT):  # one-time resends done long ago
            con.execute("INSERT OR REPLACE INTO sync_state(key, value) VALUES (?, '1')", (k,))
    merged = []
    monkeypatch.setattr(sync, "merge", lambda con, r, force=False: merged.append(r["order_id"]))

    def backs(rc, sql, ps):  # the records already had both, as Ready; b's was changed later elsewhere
        return [{**p, "state": "released", "app_state": "ready", "state_at": 200.0 if p["order_id"] == a else 900.0}
                for p in ps]

    monkeypatch.setattr(sync, "_many", backs)
    sync._push(object())
    with db.tx() as con:
        q = {r[0] for r in con.execute("SELECT order_id FROM sync_outbox")}
        sent = {r[0] for r in con.execute("SELECT order_id FROM orders WHERE in_remote=1 AND order_id IN (?,?)", (a, b))}
    assert q == {a} and merged == [b] and sent == {a, b}


def test_schema_has_the_print_page_tables():
    sql = sync.schema_sql()
    assert "print_boards" in sql and "print_requests" in sql


def test_page_is_view_only_for_another_computers_print_page():
    html = open("src/snapstl/static/index.html", encoding="utf-8").read()
    assert "function mkView(" in html and "mkRoRow" in html and "if(mkRO())return mkRoRow" in html
    assert "mkCall('/api/verify'" in html and "mkCall('/api/verify/plate-failed'" in html and "/api/remote/run" in html
    assert "post('/api/verify'," not in html  # every check goes through mkCall
    # 0.44.2: the answer comes before the page — the checked card stays hidden until the page catches up
    assert "VSENT.set(c.order_id" in html and "!(mkRO()&&vSent(c))" in html and "function mkSoon(" in html
