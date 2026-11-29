"""One label per parcel across every computer (0.44.1, owner 2026-11-30: Print label from any computer).

Each computer runs its own label jobs (its own SnapSTL Helper in its own Chrome, its own label printer), so the
local checks (labels.request: "a label is on its way already") only see that computer. Before a job starts, the
computer **claims the parcel** in the shared records (`snapstl.label_claims`, one row per parcel key = clubbed
order ID or order ID):

  * refused while another computer's job for it is active (its heartbeat is refreshed by every sync; a claim not
    refreshed for 30 minutes — that computer is off — can be taken over);
  * refused for 15 minutes after another computer printed it (until Label done reaches this computer);
  * the same computer may always claim again (Get label from Pack, Use this, a new label after AWB expired);
  * without the shared records no label starts (fails closed), unless this computer has none set up at all.

The claim is freed by the sync once the job is done, stopped or cancelled (`sync_claims`); a job waiting for an
address keeps it.
"""
from __future__ import annotations

import time

from . import computer, db

ACTIVE_LOCAL = ("queued", "working", "login", "printing", "address")  # the claim is kept while the job is here
AFTER_DONE_MIN = 15
STALE_MIN = 30


class ClaimError(ValueError):
    pass


def _sql(schema: str) -> str:
    return (
        f"INSERT INTO {schema}.label_claims AS c (parcel_key, state, computer_id, computer_name, staff, claimed_at) "
        "VALUES (%(key)s, 'active', %(me)s, %(name)s, %(staff)s, clock_timestamp()) "
        "ON CONFLICT (parcel_key) DO UPDATE SET state = 'active', computer_id = EXCLUDED.computer_id, "
        "computer_name = EXCLUDED.computer_name, staff = EXCLUDED.staff, claimed_at = clock_timestamp(), "
        "updated_at = clock_timestamp() "
        "WHERE c.computer_id = EXCLUDED.computer_id "
        f"OR (c.state = 'free' AND (c.done_at IS NULL OR c.done_at < clock_timestamp() - interval '{AFTER_DONE_MIN} minutes')) "
        f"OR (c.state = 'active' AND c.updated_at < clock_timestamp() - interval '{STALE_MIN} minutes') "
        "RETURNING parcel_key")


def claim(key: str, staff: str = "") -> bool:
    """Claim this parcel for a label job of this computer. False = no shared records set up (one computer);
    ClaimError = another computer has it, or the shared records can't be reached."""
    from . import sync

    if not sync.enabled():
        return False
    try:
        with sync._remote() as rc:
            if rc.execute(_sql(sync.SCHEMA), {"key": key, "me": computer.ID, "name": computer.NAME,
                                              "staff": staff or None}).fetchone():
                return True
            r = rc.execute(f"SELECT state, computer_name, EXTRACT(EPOCH FROM done_at) AS done FROM {sync.SCHEMA}.label_claims "
                           "WHERE parcel_key = %s", (key,)).fetchone()
    except sync.SyncError as e:
        raise ClaimError(f"{key}: Print label needs the shared records, so two computers never print the same "
                         f"parcel — {e}") from e
    who = (r or {}).get("computer_name") or "another computer"
    if r and r["state"] == "active":
        raise ClaimError(f"{key}: a label for this parcel is being made on {who} right now — wait for it there")
    at = time.strftime("%H:%M", time.localtime(float(r["done"]))) if r and r.get("done") else ""
    raise ClaimError(f"{key}: {who} printed this parcel's label{' at ' + at if at else ''} — wait a minute for "
                     "Label printed to show here before printing it again")


def unclaim(key: str) -> None:
    """Give a claim back at once (the job wasn't made after all)."""
    from . import sync

    if not sync.enabled():
        return
    with db.tx() as con:  # another job of this computer (e.g. waiting for an address) still holds it
        if con.execute(f"SELECT 1 FROM label_jobs WHERE key=? AND state IN ({','.join('?' * len(ACTIVE_LOCAL))})",
                       (key, *ACTIVE_LOCAL)).fetchone():
            return
    try:
        with sync._remote() as rc:
            rc.execute(f"UPDATE {sync.SCHEMA}.label_claims SET state = 'free', updated_at = clock_timestamp() "
                       "WHERE parcel_key = %s AND computer_id = %s AND state = 'active'", (key, computer.ID))
    except sync.SyncError:
        pass  # freed by the next sync (the job doesn't exist, so nothing holds it), or taken over after 30 min


def sync_claims(rc, schema: str) -> int:
    """With every sync: keep the claims of this computer's running jobs fresh and free the others (done → done_at,
    so other computers wait for Label done to reach them). Returns how many were freed."""
    with db.tx() as con:
        held = db.rows(con, "SELECT id, key, state FROM label_jobs WHERE COALESCE(claimed,0)=1")
    live = {j["key"] for j in held if j["state"] in ACTIVE_LOCAL}
    ended: dict[str, list[dict]] = {}
    for j in held:
        if j["state"] not in ACTIVE_LOCAL:
            ended.setdefault(j["key"], []).append(j)
    if live:
        rc.execute(f"UPDATE {schema}.label_claims SET updated_at = clock_timestamp() WHERE parcel_key = ANY(%s) "
                   "AND computer_id = %s AND state = 'active'", (sorted(live), computer.ID))
    for key, jobs in ended.items():
        if key not in live:
            done = any(j["state"] == "done" for j in jobs)
            rc.execute(f"UPDATE {schema}.label_claims SET state = 'free', updated_at = clock_timestamp(), "
                       "last_result = %s, done_at = CASE WHEN %s THEN clock_timestamp() ELSE done_at END "
                       "WHERE parcel_key = %s AND computer_id = %s AND state = 'active'",
                       ("done" if done else jobs[-1]["state"], done, key, computer.ID))
    with db.tx() as con:
        for jobs in ended.values():
            con.executemany("UPDATE label_jobs SET claimed=0 WHERE id=? AND state=?", [(j["id"], j["state"]) for j in jobs])
    return len([k for k in ended if k not in live])


def setup_sql(schema: str) -> str:
    return f"""-- 0.44.1: one label per parcel across every computer (labelclaim.py)
CREATE TABLE IF NOT EXISTS {schema}.label_claims (
    parcel_key    text PRIMARY KEY,
    state         text NOT NULL CHECK (state IN ('active', 'free')),
    computer_id   text,
    computer_name text,
    staff         text,
    claimed_at    timestamptz,
    updated_at    timestamptz NOT NULL DEFAULT clock_timestamp(),
    done_at       timestamptz,
    last_result   text
);
COMMENT ON TABLE {schema}.label_claims IS 'Print label: the computer making a parcel''s label (parcel_key = clubbed order ID or order ID). active = a job is running there (refreshed by every sync); free = none (done_at: when its label was printed).';
"""
