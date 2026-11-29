# Handover notes — read these before continuing work from any computer

SnapSTL is built from more than one computer: the shop's Windows computer (FARM-MANAGER, which runs the
printers) and the owner's MacBook. Claude's chat history stays on the computer it ran on, so **everything
another session needs lives here, in the repo**. Every release updates these notes in the same commit.

| File | What's in it |
|---|---|
| [way-of-working.md](way-of-working.md) | How the owner wants work done (plan → discuss → build → "ship it"), standing rules, how to ship and deploy |
| [floor-and-process.md](floor-and-process.md) | The print floor: printers, roles, shift, staff, priorities, capacity numbers |
| [setup.md](setup.md) | How FARM-MANAGER is set up (Bambuddy, scheduled task, ShopDeck connection, shared records) |
| [open-checks.md](open-checks.md) | Shipped things that still need a check on the real floor |
| [waiting-questions.md](waiting-questions.md) | Plans waiting for the owner's answers (24 printers, logins, …) |

Also read (as AGENTS.md says): `docs/ARCHITECTURE.md` (design + decisions), `documentation.md` (one entry per
release with the owner's requests and choices), `README.md` (what each page does).

## Current state (2026-11-30)

- Live on FARM-MANAGER: **0.44.2** (shipped 2026-11-30, commit 9fd0da7; 0.44.1 = commit 49e56bc raised the
  shared records to **version 5**). Every
  other computer stops syncing until **Settings → Updates** is pressed there. After the deploy: label_claims in
  the shared records, all 11,380 report lines on FARM-MANAGER, sync without errors. (0.44.0, commit d6232f0: the
  Print page was published and all 2,710 orders had the same Orders tab here and there.)
- Shipped in **0.44.0** — the Print page (plates To print / Printing / Printed, Verify,
  Completed) the same on every computer (published by FARM-MANAGER, view only elsewhere); Verify / Whole plate
  failed / Reprint / problem from any computer, carried out by FARM-MANAGER (no PIN — already gone since 0.36.4);
  the 20 orders whose Orders tab differed between FARM-MANAGER and the shared records (`remote.py`, ARCHITECTURE
  "The Print page on every computer").
- Shipped in **0.44.1** — Print label from any computer, with a shared claim per parcel so two computers never
  print the same parcel's label (`labelclaim.py`).
- **0.44.3** — the repository moved to **snapmagicians/3DFactory** (private); every computer switches by
  itself on its next Settings → Updates and then needs a GitHub sign-in once (README → Updates → Signing in to
  GitHub). The old arihantjain124/snapstl got one last push (the switch) and is no longer used.
- Shipped in **0.44.2** — Verify from another computer answers first (was 10 s), then FARM-MANAGER publishes
  its page; the checked card is hidden on the asking computer meanwhile.
- Confirmed on the MacBook (2026-11-30): FARM-MANAGER's Print page shows there, and Verify from there works.
- Then nothing queued. Step 4 (24 printers) waits for the owner's answers.
- Waiting on the owner: step 4 (24 printers) questions — see [waiting-questions.md](waiting-questions.md).

## Working from another computer (e.g. the MacBook)

0. The repository is **snapmagicians/3DFactory** (private since 0.44.3). Sign in to GitHub on that computer
   first (README → Updates → Signing in to GitHub). A clone of the old arihantjain124/snapstl must switch:
   `git remote set-url origin https://github.com/snapmagicians/3DFactory.git`.
1. `git pull` before starting; work on a branch or straight on `main` as the owner prefers (see
   way-of-working.md), and push to `main` only on the owner's "ship it".
2. Run the tests (`uv run pytest`); never run a test copy of the app against the live shared records
   (Supabase) — tests use their own temporary database.
3. After pushing, FARM-MANAGER gets the release only when someone presses **Settings → Updates** there (or a
   session on FARM-MANAGER deploys it, see way-of-working.md).
4. Update these notes (current state, open checks, waiting questions) in the same commit as the change.
