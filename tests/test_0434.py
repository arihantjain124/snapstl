"""0.43.4 (owner): GTA / Harry Potter / Barbie orders show on every computer (shared at once, shared records
version 4 so a computer not updated stops syncing); Today's work Start always asks which filament slot."""
import pytest

from snapstl import db, farm, products, sync, today

from .test_029 import ROWS, report as report_029
from .test_flow import client  # noqa: F401  (client is a fixture)


@pytest.fixture(autouse=True)
def _clean_after(client):  # noqa: F811
    yield
    assert client.post("/api/maintenance/reset", json={"confirm": "RESET"}).status_code == 200


def test_every_order_is_shared_at_once(client):  # noqa: F811
    from snapstl import ingest

    assert sync.SCHEMA_VERSION >= 4
    ingest.ingest(report_029(ROWS), "r.csv")
    with db.tx() as con:
        stands = con.execute(f"SELECT COUNT(*) FROM orders WHERE NOT {products.organizer_sql('orders.sku')}").fetchone()[0]
        shared = con.execute(f"SELECT COUNT(*) FROM orders WHERE NOT {products.organizer_sql('orders.sku')} "
                             f"AND {products.shared_sql()}").fetchone()[0]
    assert stands and shared == stands  # ready stands too, not only once batched


def test_today_start_passes_the_chosen_slots(client, monkeypatch):  # noqa: F811
    from snapstl import server

    got = {}
    monkeypatch.setattr(server, "_own_batch", lambda bid: None)
    monkeypatch.setattr(farm, "printers", lambda: [])
    monkeypatch.setattr(farm, "describe_roles", lambda prs, cfg: None)
    monkeypatch.setattr(today, "start", lambda prs, bid, f, pid, split, bed, tray, tray2:
                        got.update(tray=tray, tray2=tray2) or {"job_id": 1, "started": True, "file": f})
    r = client.post("/api/today/start", json={"batch_id": 1, "file": "S.3mf", "printer_id": 5, "tray": 2, "tray2": 0})
    assert r.status_code == 200, r.text
    assert got == {"tray": 2, "tray2": 0}
    client.post("/api/today/start", json={"batch_id": 1, "file": "S.3mf", "printer_id": 5})
    assert got == {"tray": None, "tray2": None}


def test_a_stand_needs_both_slots(monkeypatch):
    from snapstl import makeit

    p = {"id": 5, "name": "X1", "spools": [{"tray": 0, "slot": "A1", "color": "black"}]}
    monkeypatch.setattr(makeit, "_plate", lambda bid, f: ({}, {"kind": farm.STANDS, "colors": ["black", "white"]}))
    with pytest.raises(farm.FarmError, match="letters"):
        today.start([p], 1, "S.3mf", 5, tray=0)
    # a printer that reports no filament: the slot can't be chosen, the print still starts
    monkeypatch.setattr(makeit, "bed_state", lambda pr: "clear")
    monkeypatch.setattr(makeit, "start_print", lambda *a, **k: {"job_id": 1, "started": True, "tray": k.get("tray")})
    assert today.start([{**p, "spools": []}], 1, "S.3mf", 5)["tray"] is None


def test_page_asks_for_the_slot():
    html = open("src/snapstl/static/index.html", encoding="utf-8").read()
    assert "function tdPick(" in html and "data-tdtray" in html and "tray,tray2}" in html and "wrongcol" in html
