"""The Print page on every computer (0.44.0, owner 2026-11-30).

Plates, printers and plate files live on the computer that prints (FARM-MANAGER): its batches, Bambuddy and
the batch folders. So that every computer shows the same Print page:

  * that computer **publishes** its Print page (`/api/makeit`, slimmed: no printer choices, IP addresses or
    slicing details) to the shared records (`snapstl.print_boards`) — every 30 s while another computer has
    the page open (`wanted_at`), else every 10 minutes, and right after it carried out a request;
  * every other computer shows that copy, **view only** (`boards()`): Start print, split, merge, remove and
    reprint stay on the computer that prints;
  * **Verify** (and Whole plate failed, Completed → Reprint / problem, the letters list) pressed on another
    computer is a **request** (`snapstl.print_requests`, `ask()`), carried out by the computer that prints
    with its own code (`verify.submit` …) within a few seconds (`SERVER`), so fix plates and reprints are made
    where the plate files are. It answers first, then publishes its page (0.44.2); the asking page hides the
    checked card until that page arrives. A request not taken within a minute is never run (cancelled): the person is
    told nothing was saved.

Each computer keeps one connection of its own for this (a request is checked every 3 s); the sync (sync.py)
creates the tables.
"""
from __future__ import annotations

import json
import threading
import time
import uuid

from . import computer, config, db, sync

POLL_S = 3.0            # the computer that prints checks for requests this often
WAIT_S = 40.0           # the asking computer waits this long for a request to be taken, then cancels it
STALE_S = 60            # a request older than this is never run
PUBLISH_WANTED_S = 30   # publish this often while another computer has the Print page open …
PUBLISH_IDLE_S = 600    # … else this often
WANTED_FOR_S = 120      # "has it open" = asked for it within this long
BOARDS_CACHE_S = 5.0
PATHS = ("/api/verify", "/api/verify/plate-failed", "/api/verify/letters")

BOARD_FN = None  # set by server.py: the local Print page (`/api/makeit`), worked out fresh


class RemoteError(RuntimeError):
    """The computer that prints refused it, or didn't answer."""


# ---------------- one connection per purpose ----------------
class _Link:
    """A connection of its own (autocommit), opened again after a failure."""

    def __init__(self, name: str) -> None:
        self.name = name
        self.con = None
        self.lock = threading.Lock()

    def run(self, fn):
        import psycopg
        from psycopg.rows import dict_row

        with self.lock:
            for attempt in (0, 1):
                try:
                    if self.con is None or self.con.closed:
                        self.con = psycopg.connect(config.database_url(), row_factory=dict_row, prepare_threshold=None,
                                                   connect_timeout=12, autocommit=True, application_name=self.name)
                    return fn(self.con)
                except psycopg.OperationalError as e:
                    try:
                        self.con and self.con.close()
                    except Exception:  # noqa: BLE001
                        pass
                    self.con = None
                    if attempt:
                        raise RemoteError(f"Can't reach the shared records: {sync._short(e)}") from e
                except psycopg.Error as e:
                    raise RemoteError(f"The shared records refused it: {sync._short(e)}") from e


_SERVE = _Link("snapstl-print-serve")
_ASK = _Link("snapstl-print-ask")
S = sync.SCHEMA


# ---------------- publishing ----------------
_ROW_DROP = ("choices", "footprints", "bed", "margin", "slice", "slice_for", "spare_bases", "in_stock")
_PRINTER_KEEP = ("id", "name", "model", "role", "active", "slot_plan", "slot_issues")


def strip(board: dict) -> dict:
    """The Print page as other computers see it: what is shown, nothing to act with (printer choices, slicing,
    print options) and no addresses or serial numbers."""
    out = {k: board.get(k) for k in ("bases", "names", "stands", "printed_bases", "printed_letters", "printed_stands",
                                       "verify", "verify_waiting_other", "completed", "removed", "now", "per_piece",
                                       "shift", "staff") if k in board}
    for k in ("bases", "names", "stands"):
        rows = []
        for r in out.get(k) or []:
            ch = next((c for c in r.get("choices") or [] if c.get("id") == r.get("suggested")), None)
            rows.append({**{x: v for x, v in r.items() if x not in _ROW_DROP},
                         "choices": [], "suggested_name": (ch or {}).get("name") or ""})
        out[k] = rows
    out["printers"] = [{**{x: p.get(x) for x in _PRINTER_KEEP},
                        "status": {x: (p.get("status") or {}).get(x) for x in
                                   ("connected", "state", "progress", "remaining_time", "awaiting_plate_clear")},
                        "spools": [{x: s.get(x) for x in ("tray", "slot", "color", "name", "hex", "material", "remain")}
                                   for s in p.get("spools") or []]}
                       for p in board.get("printers") or []]
    out["status"] = {"connected": True, "reachable": False, "url": ""}
    return out


def owns_batches() -> bool:
    """This computer prints: it has built batches of its own (their plates are on it)."""
    from . import makeit

    with db.tx() as con:
        return bool(makeit._batches(con))


def publish(board: dict) -> None:
    from importlib.metadata import version

    try:
        v = version("snapstl")
    except Exception:  # noqa: BLE001
        v = ""
    data = json.dumps(strip(board), default=str, separators=(",", ":"))
    _SERVE.run(lambda c: c.execute(
        f"INSERT INTO {S}.print_boards(computer_id, computer_name, version, board) VALUES (%s, %s, %s, %s) "
        "ON CONFLICT (computer_id) DO UPDATE SET computer_name = EXCLUDED.computer_name, version = EXCLUDED.version, "
        "board = EXCLUDED.board, published_at = clock_timestamp()", (computer.ID, computer.NAME, v, data)))


# ---------------- reading (the other computers) ----------------
_boards_cache: tuple[float, list[dict]] = (0.0, [])
_refreshing = threading.Lock()


def boards(fresh: bool = False, wait: bool = True) -> list[dict]:
    """Other computers' Print pages, newest first: [{computer_id, computer_name, version, at, board}]. Asking
    marks them wanted, so the computer that prints publishes every 30 s while the page is open here.
    `wait=False` (the computer that prints, showing its own page): the last answer, refreshed in the background."""
    if not sync.enabled():
        return []
    if not fresh and time.time() - _boards_cache[0] < BOARDS_CACHE_S:
        return _boards_cache[1]
    if not wait:
        if _refreshing.acquire(blocking=False):
            def bg():
                try:
                    _load_boards()
                finally:
                    _refreshing.release()
            threading.Thread(target=bg, daemon=True, name="snapstl-print-boards").start()
        return _boards_cache[1]
    return _load_boards()


def _load_boards() -> list[dict]:
    global _boards_cache

    def go(c):
        c.execute(f"UPDATE {S}.print_boards SET wanted_at = clock_timestamp() WHERE computer_id <> %s", (computer.ID,))
        return c.execute(f"SELECT computer_id, computer_name, version, board, EXTRACT(EPOCH FROM published_at) AS at "
                         f"FROM {S}.print_boards WHERE computer_id <> %s AND published_at > now() - interval '7 days' "
                         "ORDER BY published_at DESC", (computer.ID,)).fetchall()

    try:
        rows = _ASK.run(go)
    except RemoteError:
        rows = []
    out = []
    for r in rows:
        try:
            out.append({**{k: r[k] for k in ("computer_id", "computer_name", "version")}, "at": float(r["at"]),
                        "board": json.loads(r["board"])})
        except (ValueError, TypeError):
            continue
    _boards_cache = (time.time(), out)
    return out


def ask(to: str, path: str, body: dict | None, wait_s: float = WAIT_S) -> dict:
    """Have the computer that prints carry this out (Verify …); its answer, or RemoteError with its reason."""
    global _boards_cache
    if path not in PATHS:
        raise RemoteError("Only checks can be sent to the computer that prints")
    uid = uuid.uuid4().hex
    _ASK.run(lambda c: c.execute(
        f"INSERT INTO {S}.print_requests(uid, to_computer, from_computer, from_name, path, body) "
        "VALUES (%s, %s, %s, %s, %s, %s)", (uid, to, computer.ID, computer.NAME, path, json.dumps(body or {}))))
    end, taken = time.time() + wait_s, False
    while True:
        time.sleep(0.6)
        r = _ASK.run(lambda c: c.execute(f"SELECT state, result, error FROM {S}.print_requests WHERE uid = %s",
                                         (uid,)).fetchone())
        st = (r or {}).get("state")
        if st == "done":
            _boards_cache = (0.0, _boards_cache[1])  # its page follows in a few seconds: read it again next time
            return json.loads(r["result"] or "{}")
        if st == "refused":
            raise RemoteError(r["error"] or "Refused")
        if st == "working":
            taken = True
        if time.time() > end:
            if not taken:  # never run late: cancel it unless it was taken meanwhile
                gone = _ASK.run(lambda c: c.execute(
                    f"UPDATE {S}.print_requests SET state = 'cancelled', error = 'Not taken in time', "
                    "done_at = clock_timestamp() WHERE uid = %s AND state = 'new' RETURNING uid", (uid,)).fetchone())
                if gone:
                    raise RemoteError("The computer that prints didn't answer — nothing was saved. Check that it is on "
                                      "and SnapSTL is running there, then try again.")
                taken = True
            if time.time() > end + 90:
                raise RemoteError("The computer that prints took it but hasn't finished — look at Verify again in a "
                                  "minute before pressing again.")


# ---------------- carrying out (the computer that prints) ----------------
def run(path: str, body: dict) -> dict:
    """One request, with the same code as this computer's own buttons."""
    from . import verify

    if path == "/api/verify":
        out = verify.submit(body.get("carrier") or {}, str(body.get("staff") or ""), list(body.get("results") or []),
                            str(body.get("note") or ""))
        with db.tx() as con:
            db.count_usage(con, "verify_problem" if any(r.get("result") != "good" for r in body.get("results") or [])
                           else "verify_good")
            db.count_usage(con, "verify_from_other_computer")
        return out
    if path == "/api/verify/plate-failed":
        return verify.plate_failed(body.get("carrier") or {}, str(body.get("staff") or ""))
    if path == "/api/verify/letters":
        return {"pieces": verify.letter_pieces(int(body["batch_id"]), str(body["plate"]), int(body["idx"]))}
    raise ValueError("Only checks can be sent to the computer that prints")


class _Server:
    """On every computer: carries out requests sent to it and publishes its Print page when it prints."""

    def __init__(self) -> None:
        self._thread: threading.Thread | None = None
        self.last_pub = 0.0
        self.last_wanted_check = 0.0
        self.wanted = False
        self.error = ""
        self.done = 0

    def start(self) -> None:
        if not sync.enabled() or (self._thread and self._thread.is_alive()):
            return
        self._thread = threading.Thread(target=self._run, daemon=True, name="snapstl-print-remote")
        self._thread.start()

    def _run(self) -> None:
        while True:
            try:
                self.tick()
                self.error = ""
            except Exception as e:  # noqa: BLE001  (never let it die)
                self.error = sync._short(e)
            time.sleep(POLL_S)

    def tick(self) -> None:
        if not sync.online():  # tables made, version checked: by the sync
            return
        did = self.serve()
        now = time.time()
        if now - self.last_wanted_check >= 15:
            self.last_wanted_check = now
            r = _SERVE.run(lambda c: c.execute(
                f"SELECT EXTRACT(EPOCH FROM clock_timestamp() - wanted_at) AS ago FROM {S}.print_boards "
                "WHERE computer_id = %s", (computer.ID,)).fetchone())
            self.wanted = bool(r and r["ago"] is not None and float(r["ago"]) < WANTED_FOR_S)
        every = PUBLISH_WANTED_S if self.wanted else PUBLISH_IDLE_S
        if (did or now - self.last_pub >= every) and BOARD_FN is not None and owns_batches():
            publish(BOARD_FN())
            self.last_pub = time.time()

    def serve(self) -> int:
        """Take the requests sent to this computer, oldest first; carry each out and store the answer."""
        def take(c):
            c.execute(f"UPDATE {S}.print_requests SET state = 'cancelled', error = 'Not taken within a minute', "
                      "done_at = clock_timestamp() WHERE to_computer = %s AND state = 'new' "
                      f"AND created_at < clock_timestamp() - interval '{STALE_S} seconds'", (computer.ID,))
            return c.execute(f"UPDATE {S}.print_requests SET state = 'working' WHERE uid IN (SELECT uid FROM "
                             f"{S}.print_requests WHERE to_computer = %s AND state = 'new' ORDER BY created_at "
                             "LIMIT 5 FOR UPDATE SKIP LOCKED) RETURNING *", (computer.ID,)).fetchall()

        reqs = sorted(_SERVE.run(take), key=lambda r: r["created_at"])
        ok = False
        for q in reqs:
            from . import extras

            try:
                out, err = run(q["path"], json.loads(q["body"] or "{}")), None
            except (ValueError, KeyError, extras.ExtraError) as e:
                out, err = None, str(e)
            except Exception as e:  # noqa: BLE001
                out, err = None, f"{computer.NAME} couldn't do it: {sync._short(e)}"
            # 0.44.2 (owner): the answer first — the person waiting hears back at once; the page follows
            _SERVE.run(lambda c: c.execute(
                f"UPDATE {S}.print_requests SET state = %s, result = %s, error = %s, done_at = clock_timestamp() "
                "WHERE uid = %s", ("refused" if err else "done", json.dumps(out, default=str) if err is None else None,
                                   err, q["uid"])))
            self.done += 1
            ok = ok or err is None
        if ok and BOARD_FN is not None:
            try:  # then the Print page, so the asking computer shows the change a few seconds later
                publish(BOARD_FN())
                self.last_pub = time.time()
            except Exception:  # noqa: BLE001
                pass
        if reqs:
            sync.LOOP.kick()  # the checks and orders reach the shared records soon
        return len(reqs)


SERVER = _Server()
