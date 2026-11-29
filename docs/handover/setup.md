# How the computers are set up

## FARM-MANAGER (Windows, runs the printers)
- SnapSTL runs straight from `C:\Users\Admin\SnapSTL-app` (the main checkout) as the scheduled task
  **SnapSTL** (`conhost.exe --headless`, elevated — re-registering it needs an admin prompt). Port 8317.
- Local database: `%LOCALAPPDATA%\SnapSTL\snapstl.db`. Settings and keys stay on this computer (config.py).
- **Bambuddy** (official release, never patched) sends plates to the printers. No Bambu Cloud: SnapSTL lists
  only Bambuddy's local + standard profiles. Printers use the local profiles "SnapSTL P1S 0.4 nozzle /
  0.20mm Standard P1S / PLA Basic P1S" and the A1 equivalents (files in `C:\Users\Admin\SnapSTL\Bambuddy profiles`).
  A stored Bambu Cloud sign-in once crashed Bambuddy's slicer preset list — keep it signed out.
- Bambuddy admin actions SnapSTL's API key can't do: give the owner exact UI steps (don't use their session).
- The **SnapSTL Helper** (Chrome extension, `helper/`) downloads MakerWorld models and runs ShopDeck label jobs
  in the owner's own Chrome; a person signs in to ShopDeck, the helper never does.

## GitHub
- The code lives in **snapmagicians/3DFactory** (private) since 2026-11-30 (0.44.3). It began as
  arihantjain124/snapstl (the owner's brother's account, public), which is left as it is and no longer used.
- FARM-MANAGER pushes over HTTPS with the snapmagicians sign-in kept by Git Credential Manager (no SSH key).
- Every other computer needs its own GitHub sign-in that can read the repository (README → Updates → Signing in
  to GitHub); until then Settings → Updates says so.

## Shared records (Supabase)
- Schema `snapstl`; every computer syncs every 60 s (`sync.py`). The connection string is entered in
  Settings → Connections on each computer and never stored in the repo.
- A newer `meta.schema_version` stops older apps from syncing ("update this computer") — press
  **Settings → Updates** on each computer after such a release. Version 5 since 0.44.1.
- Computers seen in the shared records: FARM-MANAGER and two MacBooks.

## ShopDeck
- Partner app "SnapSTL" (scopes read_orders, write_orders, read_customers), redirect
  `http://127.0.0.1:8317/api/shopdeck/callback`. The app ID and tokens live only in `shopdeck.json` on the
  connected computer (FARM-MANAGER) — never in the repo.
- The API has **no customisation (name/colour) field**, so the report upload stays for names; there's no API
  for courier change or Regenerate AWB, so the helper stays for those. Phases: 1 connect + live status (done,
  0.37) → 2 labels via API → 3 accept / pack / manifest. Read-only calls until the owner agrees to a write.
- Orders bridge: a Claude scheduled task on FARM-MANAGER ("SnapSTL – ShopDeck orders bridge", every 30 min
  08:00–21:59) writes new orders' customisations to `%LOCALAPPDATA%\SnapSTL\bridge-inbox`; SnapSTL imports
  them (`reportwatch.import_bridge`). Bridge files hold customer names and stay on the computer.
