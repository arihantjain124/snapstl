# How the owner wants work done

## The flow
- **Plan → discuss → build.** For a new feature: look at the live data first, present a plan with concrete
  choices and a recommended default for each open question, let the owner answer, then build.
- **Ship only on the owner's word ("ship it").** Then: commit, push to `main`, deploy on FARM-MANAGER, confirm
  the version, and give a short "for staff" checklist. Big work is split into separate releases (accepted).
- Every release: version in `pyproject.toml` + `uv.lock`, an entry in `documentation.md` (what the owner asked,
  what was found, what they chose), README / ARCHITECTURE updated, tests added, and these handover notes updated.

## What matters most to the owner
- **Shipping labels must never go to the wrong order** ("one wrong label can ship orders to wrong people"):
  every label check fails closed; never loosen a check to make a job pass.
- No old order may be missed while newer ones are made; clubbed orders are made together so they ship together.
- Fewer sidebar sections with more done per page; plain staff-facing words (staff have little English).

## Standing rules
- **Treat the repo as public** (it's private since 0.44.3, but its history up to then is public in
  arihantjain124/snapstl): never put customer names, phones, addresses, order IDs, the ShopDeck app ID or
  tokens, keys, printer IP addresses or anyone's email in code, tests or docs. Tests use made-up names.
- Don't script the owner's logins (Bambuddy, ShopDeck, GitHub …): prepare files and give exact UI steps.
- Bambuddy stays the unmodified official release; no Bambu Cloud for slicing (see setup.md).
- The helper never changes a customer's address by itself.
- Before restarting SnapSTL on FARM-MANAGER, check that no label job is running and no download is claimed.
- Live-data previews: use a read-only copy of the database in a temporary folder; never point a test instance
  at the shared records or let it pretend to be FARM-MANAGER.

## Shipping and deploying (on FARM-MANAGER, PowerShell)
The repository is **snapmagicians/3DFactory** (private, since 0.44.3; `origin` =
`https://github.com/snapmagicians/3DFactory.git`, FARM-MANAGER pushes over HTTPS as snapmagicians). Work happens
in a git worktree; ship with `git push origin HEAD:main`. Then in the main folder:

```powershell
Set-Location C:\Users\Admin\SnapSTL-app; git pull --ff-only -q
Stop-ScheduledTask SnapSTL
Get-Process snapstl-serve -ErrorAction SilentlyContinue | Stop-Process -Force   # it locks the exe for uv sync
uv sync -q
Start-ScheduledTask SnapSTL
```

Confirm with `GET http://127.0.0.1:8317/api/meta` (`version`). For ~30 s after a start the app answers 503 /
refuses writes while it connects to the shared records — retry.

From another computer: push to `main`, then press **Settings → Updates** on FARM-MANAGER (it pulls and restarts).

## Handy commands
- Full test suite: `uv run pytest -q` (~8 min on FARM-MANAGER). Shared-records tests need
  `SNAPSTL_TEST_DATABASE_URL` (a test database, never the live one) and are skipped without it.
- Regenerate the shared-records schema file after changing `sync.py`: `uv run snapstl-db schema > docs/supabase-schema.sql`.
