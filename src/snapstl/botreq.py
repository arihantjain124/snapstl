"""Requests from the WhatsApp support bot (0.44, owner decision 29 Nov 2026).

The support bot never writes the shared order records. It only adds rows to `snapstl.bot_requests`
(its database role may INSERT and SELECT that one table, nothing else). Every computer's sync takes the
new rows and applies them through the logistics page's own actions, with every check they have:

* `name`    → `logistics_api.change_name_order` (before a batch only), plus the bot's stricter name
  rules: the cleaned name must be exactly what the customer confirmed, with no review reason (one word,
  at most 15 letters, Latin letters, capital first) and a known colour;
* `express` → `logistics_api.express_order(only_earlier=True)` (not shipped; whole clubbed order; an
  order already express by that date or sooner is kept, an earlier date keeps the old note).

The bot's note becomes the proof: the name-change reason / express note, plus a call note on the order.

A request is claimed by one computer before it is applied (`status` new → taking, one statement,
`FOR UPDATE SKIP LOCKED`), so two computers never apply the same request. The result goes back on the
row (applied / refused / error + `result`) after this computer's change was pushed. A request a computer
took but never finished is marked `error` after `STALE_MIN`; it is never applied again by itself.
A failing request never stops the sync (`run` catches everything).
"""
from __future__ import annotations

import os

from fastapi import HTTPException

from . import computer, db
from .ingest import clean_name, normalise_color

SCHEMA = "snapstl"
KINDS = ("name", "express")
PER_SYNC = 20     # requests taken per sync (one a minute is the usual load)
STALE_MIN = 10    # taken but not finished after this long → error (the bot hands the chat to the team)
AUTHOR = "WhatsApp bot"


def enabled() -> bool:
    return os.environ.get("SNAPSTL_BOT_REQUESTS", "1") != "0"


PG_SQL = """
CREATE TABLE IF NOT EXISTS {S}.bot_requests (
    id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    order_id   text NOT NULL,
    kind       text NOT NULL CHECK (kind IN ('name', 'express')),
    name       text,
    color      text,
    needed_by  text,
    note       text NOT NULL,
    chat_id    text,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    status     text NOT NULL DEFAULT 'new' CHECK (status IN ('new', 'taking', 'applied', 'refused', 'error')),
    taken_by   text,
    taken_at   timestamptz,
    done_at    timestamptz,
    result     text
);
CREATE INDEX IF NOT EXISTS bot_requests_open ON {S}.bot_requests (id) WHERE status IN ('new', 'taking');
CREATE INDEX IF NOT EXISTS bot_requests_order ON {S}.bot_requests (order_id, id);
COMMENT ON TABLE {S}.bot_requests IS 'Requests from the WhatsApp support bot (0.44): name / colour change or express. The bot only adds rows; SnapSTL applies them through the logistics page''s checks and writes status (applied | refused | error) + result. Never deleted.';
COMMENT ON COLUMN {S}.bot_requests.note IS 'Why, from the bot (e.g. WhatsApp chat #212, confirmed by the customer): saved as the name-change reason / express note and as a call note.';
CREATE OR REPLACE TRIGGER bot_requests_no_delete BEFORE DELETE ON {S}.bot_requests
    FOR EACH ROW EXECUTE FUNCTION {S}.refuse_delete();
CREATE OR REPLACE TRIGGER bot_requests_no_truncate BEFORE TRUNCATE ON {S}.bot_requests
    FOR EACH STATEMENT EXECUTE FUNCTION {S}.refuse_delete();
"""

_STALE = (f"UPDATE {SCHEMA}.bot_requests SET status = 'error', done_at = clock_timestamp(), "
          "result = 'Taken by ' || COALESCE(taken_by, '?') || ' but not finished' "
          f"WHERE status = 'taking' AND taken_at < clock_timestamp() - interval '{STALE_MIN} minutes'")
_TAKE = (f"UPDATE {SCHEMA}.bot_requests SET status = 'taking', taken_by = %(by)s, taken_at = clock_timestamp() "
         f"WHERE id = (SELECT id FROM {SCHEMA}.bot_requests WHERE status = 'new' ORDER BY id "
         "LIMIT 1 FOR UPDATE SKIP LOCKED) RETURNING *")
_FINISH = (f"UPDATE {SCHEMA}.bot_requests SET status = %(status)s, result = %(result)s, done_at = clock_timestamp() "
           "WHERE id = %(id)s AND status = 'taking' AND taken_by = %(by)s")


def _known_color(c: str) -> bool:
    from . import farm

    return farm._norm(c) in {farm._norm(k) for k in farm.COLOR_HEX} | {"light grey"}


def apply(r: dict) -> tuple[str, str]:
    """Apply one request on this computer: (status, result). Never raises."""
    from . import logistics_api as la

    oid, kind = str(r.get("order_id") or "").strip(), r.get("kind")
    note = " ".join(str(r.get("note") or "").split())[:280]
    try:
        if not oid or kind not in KINDS or not note:
            return "refused", "Missing order ID, kind or note"
        with db.tx() as con:
            if con.execute("SELECT 1 FROM orders WHERE order_id=?", (oid,)).fetchone() is None:
                return "refused", "SnapSTL doesn't have this order"
        if kind == "express":
            done = la.express_order(oid, str(r.get("needed_by") or ""), f"{AUTHOR}: {note}", only_earlier=True)
            with db.tx() as con:
                o = dict(con.execute("SELECT express_by FROM orders WHERE order_id=?", (oid,)).fetchone())
                if done == "kept":
                    return "applied", f"Already express by {o['express_by']} (kept)"
                db.add_note(con, oid, f"Express by {r.get('needed_by')} — {note}", AUTHOR)
            return "applied", f"Express by {o['express_by']}"
        raw = str(r.get("name") or "")
        name, why = clean_name(raw)
        if why or name != " ".join(raw.split()):
            return "refused", f"Name needs a person: {why or 'changed when cleaned'}"
        color = normalise_color(str(r.get("color") or ""))
        if not color or not _known_color(color):
            return "refused", f"Unknown colour: {r.get('color') or '(none)'}"
        with db.tx() as con:
            old = dict(con.execute("SELECT name, color FROM orders WHERE order_id=?", (oid,)).fetchone())
        la.change_name_order(oid, name, color, f"{AUTHOR}: {note}")
        with db.tx() as con:
            db.add_note(con, oid, f"Name changed {old['name'] or '-'} / {old['color'] or '-'} → {name} / {color} — {note}",
                        AUTHOR)
            db.count_usage(con, "bot_name_changed")
        return "applied", f"Name {name}, colour {color}"
    except HTTPException as e:
        return "refused", str(e.detail)[:300]
    except Exception as e:  # noqa: BLE001  (one bad request never stops the sync)
        return "error", f"{type(e).__name__}: {str(e)[:250]}"


def take(rc) -> list[dict]:
    """Mark stale requests, then claim and apply up to PER_SYNC new ones (this computer's own change,
    queued for the push like a person's). Returns the results to write back after the push."""
    if not enabled():
        return []
    rc.execute(_STALE)
    by, out = f"{computer.NAME} ({computer.ID})"[:80], []
    for _ in range(PER_SYNC):
        r = rc.execute(_TAKE, {"by": by}).fetchone()
        if r is None:
            break
        status, result = apply(r)
        out.append({"id": r["id"], "status": status, "result": result, "by": by})
    return out


def finish(rc, done: list[dict]) -> None:
    for d in done:
        rc.execute(_FINISH, d)
