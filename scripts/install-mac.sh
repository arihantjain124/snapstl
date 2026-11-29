#!/bin/zsh
# Installs (or updates) SnapSTL on this Mac in one go. The repository is private (0.44.3): sign in to GitHub
# first (README → Install), then in Terminal:
#   git clone https://github.com/snapmagicians/3DFactory.git ~/SnapSTL-app && zsh ~/SnapSTL-app/scripts/install-mac.sh
# Puts SnapSTL in ~/SnapSTL-app (a copy of the repository, so the app can update itself),
# installs the background service and ~/Applications/SnapSTL.app, then opens the app.
# Your orders, settings and downloads live elsewhere and are never touched.
set -euo pipefail
REPO="https://github.com/snapmagicians/3DFactory.git"
DIR="$HOME/SnapSTL-app"

if ! xcode-select -p >/dev/null 2>&1; then
  echo "SnapSTL needs Apple's command-line tools (they include git)."
  echo "A window opens now: click Install, wait until it finishes, then run the same command again."
  xcode-select --install 2>/dev/null || true
  exit 1
fi

if [ -d "$DIR/.git" ] && git -C "$DIR" remote get-url origin 2>/dev/null | grep -qi "arihantjain124/snapstl"; then
  git -C "$DIR" remote set-url origin "$REPO"  # 0.44.3: the repository moved
fi
if [ -d "$DIR/.git" ]; then
  echo "Updating SnapSTL in $DIR…"
  git -C "$DIR" pull --ff-only --quiet
elif [ -d "$DIR" ]; then
  echo "Turning the existing $DIR into an updatable copy…"
  git -C "$DIR" init -q -b main
  git -C "$DIR" remote add origin "$REPO" 2>/dev/null || git -C "$DIR" remote set-url origin "$REPO"
  git -C "$DIR" fetch -q origin
  git -C "$DIR" reset -q --hard origin/main
  git -C "$DIR" branch -q --set-upstream-to=origin/main main
else
  echo "Downloading SnapSTL into $DIR…"
  git clone -q "$REPO" "$DIR"
fi

zsh "$DIR/scripts/make_app.sh"
open "$HOME/Applications/SnapSTL.app" || true
echo
echo "SnapSTL is installed. Next, in the app: Settings → Setup (add the helper to Chrome, enter the license password), then Settings → Connections (your Bambuddy computer's address, if not set yet), then Printers (add your printers to Bambuddy)."
