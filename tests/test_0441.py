"""0.44.1 (owner): Print label from any computer. A parcel is claimed in the shared records before its label job
starts (labelclaim.py), so two computers never make the same parcel's label; the claim is freed by the sync when
the job ends. Report lines come down from the shared records so any computer knows each parcel."""
from contextlib import contextmanager

import pytest

from snapstl import computer, db, labelclaim, sync

from .test_033 import made, report, setup  # noqa: F401  (setup is a fixture)
from .test_flow import client  # noqa: F401  (client is a fixture)


class _Res:
    def __init__(self, row):
        self.row = row

    def fetchone(self):
        return self.row


class _Claims:
    """The shared label_claims table, as far as labelclaim.py uses it."""

    def __init__(self):
        self.rows: dict[str, dict] = {}
        self.calls: list[str] = []

    def execute(self, sql, params=None):
        self.calls.append(sql)
        if sql.startswith(f"INSERT INTO {sync.SCHEMA}.label_claims"):
            p = params
            r = self.rows.get(p["key"])
            if r is None or r["computer_id"] == p["me"] or (r["state"] == "free" and not r.get("recent")):
                self.rows[p["key"]] = {"state": "active", "computer_id": p["me"], "computer_name": p["name"]}
                return _Res({"parcel_key": p["key"]})
            return _Res(None)
        if sql.startswith("SELECT state, computer_name"):
            r = self.rows.get(params[0])
            return _Res(r and {"state": r["state"], "computer_name": r["computer_name"], "done": r.get("done")})
        if "SET state = 'free'" in sql and "last_result" in sql:
            result, done, key, me = params
            r = self.rows.get(key)
            if r and r["computer_id"] == me and r["state"] == "active":
                r.update(state="free", last=result, recent=done)
            return _Res(None)
        if "SET state = 'free'" in sql:
            key, me = params
            r = self.rows.get(key)
            if r and r["computer_id"] == me and r["state"] == "active":
                r["state"] = "free"
            return _Res(None)
        return _Res(None)


@pytest.fixture
def claims(monkeypatch):
    c = _Claims()

    @contextmanager
    def remote(url=None):
        yield c

    monkeypatch.setattr(sync, "enabled", lambda: True)
    monkeypatch.setattr(sync, "_remote", remote)
    yield c
    monkeypatch.undo()  # before the label tests' reset (it needs the shared records off here)


def test_no_shared_records_no_claim(monkeypatch):
    monkeypatch.setattr(sync, "enabled", lambda: False)
    assert labelclaim.claim("Z1") is False


def test_another_computer_making_or_just_made_it(claims):
    claims.rows["Z1"] = {"state": "active", "computer_id": "farm", "computer_name": "FARM-MANAGER"}
    with pytest.raises(labelclaim.ClaimError, match="being made on FARM-MANAGER"):
        labelclaim.claim("Z1")
    claims.rows["Z1"] = {"state": "free", "computer_id": "farm", "computer_name": "FARM-MANAGER", "recent": True,
                         "done": 1_800_000_000}
    with pytest.raises(labelclaim.ClaimError, match="FARM-MANAGER printed this parcel's label"):
        labelclaim.claim("Z1")
    assert labelclaim.claim("Z2", "Asha") is True and claims.rows["Z2"]["computer_id"] == computer.ID


def test_unreachable_shared_records_stop_the_label(monkeypatch):
    @contextmanager
    def down(url=None):
        raise sync.SyncError("Can't reach the shared records: timeout")
        yield

    monkeypatch.setattr(sync, "enabled", lambda: True)
    monkeypatch.setattr(sync, "_remote", down)
    with pytest.raises(labelclaim.ClaimError, match="needs the shared records"):
        labelclaim.claim("Z1")


def test_print_label_claims_the_parcel_first(client, setup, claims):  # noqa: F811
    assert client.post("/api/ingest", files={"file": ("r.csv", report([("Z1", "", "PRINT", "Magicians_35", "Tara", 1),
                                                                        ("Z2", "", "PRINT", "Magicians_35", "Rhea", 1)]),
                                                         "text/csv")}).status_code == 200
    made("Z1", "Z2")
    claims.rows["Z1"] = {"state": "active", "computer_id": "farm", "computer_name": "FARM-MANAGER"}
    r = client.post("/api/labels", json={"order_ids": ["Z1"], "staff": "Asha"})
    assert r.status_code == 409 and "being made on FARM-MANAGER" in r.json()["detail"]
    with db.tx() as con:
        assert con.execute("SELECT COUNT(*) FROM label_jobs").fetchone()[0] == 0  # nothing started here
    assert client.post("/api/labels", json={"order_ids": ["Z2"], "staff": "Asha"}).status_code == 200
    assert claims.rows["Z2"]["computer_id"] == computer.ID
    with db.tx() as con:
        jid, claimed = con.execute("SELECT id, claimed FROM label_jobs WHERE key='Z2'").fetchone()
    assert claimed == 1
    # the job is stopped here: the next sync frees the parcel for every computer
    assert client.post(f"/api/labels/{jid}/cancel").status_code == 200
    assert labelclaim.sync_claims(claims, sync.SCHEMA) == 1
    assert claims.rows["Z2"]["state"] == "free" and claims.rows["Z2"]["last"] == "cancelled"
    with db.tx() as con:
        assert con.execute("SELECT claimed FROM label_jobs WHERE id=?", (jid,)).fetchone()[0] == 0
    assert labelclaim.sync_claims(claims, sync.SCHEMA) == 0


def test_a_claim_is_given_back_when_the_job_isnt_made(client, setup, claims, monkeypatch):  # noqa: F811
    from snapstl import labels

    assert client.post("/api/ingest", files={"file": ("r.csv", report([("Z3", "", "PRINT", "Magicians_35", "Tara", 1)]),
                                                         "text/csv")}).status_code == 200
    made("Z3")

    calls = {"n": 0}
    real = labels._busy

    def busy_second_time(con):  # free at the first look, busy right after the claim (another click meanwhile)
        calls["n"] += 1
        return real(con) if calls["n"] == 1 else {"Z3"}

    monkeypatch.setattr(labels, "_busy", busy_second_time)
    r = client.post("/api/labels", json={"order_ids": ["Z3"], "staff": "Asha"})
    assert r.status_code == 409 and claims.rows["Z3"]["state"] == "free"


def test_report_lines_come_down_from_the_shared_records(client):  # noqa: F811
    import json

    class RC:
        def execute(self, sql, params=()):
            class R:
                def fetchall(self_inner):
                    return [{"order_id": "Q1", "data": {"Order Status": "PRINT", "Clubbed Order ID": "QC"},
                             "status_at": "@2026-11-30|x|y", "report_file": "r.csv", "updated_text": "2026-11-30 10:00:00+00"},
                            {"order_id": "Q2", "data": {"Order Status": "PACK"}, "status_at": "@2026-11-01|x|y",
                             "report_file": "old.csv", "updated_text": "2026-11-30 10:00:01+00"}]
            return R()

    with db.tx() as con:
        con.execute("INSERT INTO shop_lines(order_id, data, status_at, file, sent) VALUES ('Q2', '{}', '@2026-11-30|a|b', 'new.csv', 0)")
    assert sync._pull_lines(RC()) == 1  # Q2: this computer's newer line, not sent yet, is kept
    with db.tx() as con:
        q1 = con.execute("SELECT data, sent FROM shop_lines WHERE order_id='Q1'").fetchone()
        q2 = con.execute("SELECT file FROM shop_lines WHERE order_id='Q2'").fetchone()[0]
        until = con.execute("SELECT value FROM sync_state WHERE key='lines_pulled_until'").fetchone()[0]
        con.execute("DELETE FROM shop_lines WHERE order_id IN ('Q1','Q2')")
        con.execute("DELETE FROM sync_state WHERE key='lines_pulled_until'")
    assert json.loads(q1[0])["Clubbed Order ID"] == "QC" and q1[1] == 1 and q2 == "new.csv" and until.endswith("01+00")


def test_version_and_schema():
    assert sync.SCHEMA_VERSION == 5
    sql = sync.schema_sql()
    assert "CREATE TABLE IF NOT EXISTS snapstl.label_claims" in sql and "'label_claims', 'spares'] LOOP" in sql


def test_page_prints_labels_on_another_computers_print_page():
    html = open("src/snapstl/static/index.html", encoding="utf-8").read()
    assert "labels off on this computer" in html and "labels: on ${mkWhere()}" not in html
    assert "${mkRO()?'':`<button class=\"small\" data-lreprint" not in html
