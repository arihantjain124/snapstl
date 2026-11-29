# CLAUDE.md

Follow the instructions in [AGENTS.md](AGENTS.md) — they apply to every AI agent working on this repository.
Architecture and binding decisions: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## One shared database (owner, 2026-11-29 — binding, decision #84)

Every SnapSTL computer must show the same work, now and in future, because every computer reads the same
records (Supabase, `sync.py`). The computer that uploaded a report, made a batch or pressed a button is never
the only one that knows.

- **Shared**: everything SnapSTL handles itself — every order of every product SnapSTL makes, in every step
  of its workflow (to make, check name, in a batch, printing, printed / checked, label, packed, shipped,
  delivered, returned, skipped, flags, notes, …), batches, report uploads, staff, print checks, spares, notes.
- **Local only**: what lives on that computer or in a separate setup — downloaded / sliced files (.3mf, .stl,
  models), the helper Chrome extension's own queues (MakerWorld downloads, ShopDeck label presses), Bambuddy's
  own state (printers, beds, its print queue) and the sync machinery. Their *outcome* for an order (made,
  printed, label done) is still shared through the order.
- **Enforced**: every local SQLite table is listed once in `sync.SHARED_TABLES`, `sync.LOCAL_TABLES` (with
  the reason) or `sync.NOT_SHARED_YET`, and every `orders` column is in `sync._COLS` or `sync.LOCAL_ORDER_COLS`.
  `tests/test_shared_everywhere.py` fails for anything new that isn't. A new table or column SnapSTL handles
  itself is shared from the start — never added to `NOT_SHARED_YET`, which only shrinks.
- When adding a product, a workflow step or a button: make it reach the shared records and come back on the
  other computers (`_push` / `merge`), and test both sides (`tests/test_sync.py` with
  `SNAPSTL_TEST_DATABASE_URL`; `tests/test_0432.py` shows a merge test without Postgres).
- Supabase stays add-and-update only (no deletes, see AGENTS.md). Settings are still per computer (decision
  #22) until the owner decides otherwise.
