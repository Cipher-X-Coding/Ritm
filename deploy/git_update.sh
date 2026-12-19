#!/usr/bin/env bash
# Ritm — update the server from git in one go.
#   sudo bash /opt/ritm/deploy/git_update.sh [branch]     (branch: the current one, or main)
#
# First time only: turn /opt/ritm into a git checkout (data/ and files/ are git-ignored,
# so the server's data is never touched by any git command below):
#   sudo ritm backup-nightly
#   sudo apt-get update -qq && sudo apt-get install -y -qq git
#   cd /opt/ritm
#   sudo git init -b main
#   sudo git remote add origin https://github.com/Cipher-X-Coding/Ritm.git
#   sudo git fetch origin
#   sudo git reset --hard origin/main
#   sudo git branch --set-upstream-to=origin/main main
#
# Then this script, any time: backup -> pull (fast-forward only) -> permissions -> restart -> check.
# Messages are in English on purpose: Windows terminals cannot show Persian text over SSH.
set -euo pipefail

say()  { printf '\n\033[1;34m> %s\033[0m\n' "$*"; }
ok()   { printf '  \033[32mOK\033[0m %s\n' "$*"; }
die()  { printf '\n\033[31mERROR: %s\033[0m\n' "$*"; exit 1; }

[ "$(id -u)" = 0 ] || die "Run with sudo:  sudo bash $0 [branch]"
APP="$(cd "$(dirname "$0")/.." && pwd)"
[ -f "$APP/app.py" ] || die "app.py not found next to deploy/. Is Ritm installed in $APP?"
[ -d "$APP/.git" ] || die "Not a git checkout yet. Migrate once (see the top of this file), then run again."
command -v git >/dev/null || die "git is not installed:  sudo apt-get update && sudo apt-get install -y git"
command -v ritm >/dev/null || die "The 'ritm' command is missing (was the server installed with deploy/install.sh?)"
cd "$APP"
BRANCH="${1:-$(git branch --show-current 2>/dev/null || true)}"
BRANCH="${BRANCH:-main}"

say "Backup first (as 'sudo ritm update' would)"
ritm backup-nightly
ok "Backup taken"

say "Pulling $BRANCH from git (fast-forward only — it refuses to auto-merge surprises)"
git fetch origin
if [ "$(git branch --show-current 2>/dev/null || true)" != "$BRANCH" ]; then
  git checkout -B "$BRANCH" --track "origin/$BRANCH"
else
  git merge --ff-only "origin/$BRANCH"
fi
ok "$(git log --oneline -1)"

say "Permissions (exactly as a fresh install would)"
chown -R root:root "$APP"
chown -R ritm:ritm "$APP/data" "$APP/files"
chmod 750 "$APP/data"
install -m 755 "$APP/deploy/ritm.sh" /usr/local/bin/ritm
ok "Permissions fixed"

say "Restart and check"
systemctl daemon-reload
systemctl restart ritm
sleep 2
if curl -fsS -o /dev/null --max-time 10 http://127.0.0.1:8000/pair; then
  ok "Ritm answers locally"
else
  die "Ritm did not answer after restart:  sudo ritm logs"
fi

cat <<EOF

  Updated to $BRANCH ($(git log --oneline -1 | cut -d' ' -f1)).
  Full check any time:  sudo ritm doctor
EOF
