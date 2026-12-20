#!/usr/bin/env bash
# Ritm (ریتم) — install / update on a server (Ubuntu 22.04 / 24.04 / 26.04 or Debian 12 / 13)
#
#   sudo bash ritm/deploy/install.sh                          address = the server's IP  https://1.2.3.4
#   sudo bash ritm/deploy/install.sh ritm-backup-XXXX.zip     + bring the office data
#   sudo bash ritm/deploy/install.sh --domain=ritm.example.com   when you buy a domain later
#
# Safe to run again: data stays, only the program is updated.
# Messages are in English on purpose: Windows terminals cannot show Persian text over SSH.
set -euo pipefail

say()  { printf '\n\033[1;34m> %s\033[0m\n' "$*"; }
ok()   { printf '  \033[32mOK\033[0m %s\n' "$*"; }
warn() { printf '  \033[33m!!\033[0m %s\n' "$*"; }
die()  { printf '\n\033[31mERROR: %s\033[0m\n' "$*"; exit 1; }

[ "$(id -u)" = 0 ] || die "Run with sudo:  sudo bash $0 $*"
SRC="$(cd "$(dirname "$0")/.." && pwd)"
[ -f "$SRC/app.py" ] || die "app.py not found next to deploy/. Unzip ritm.zip and run ritm/deploy/install.sh"
APP=/opt/ritm
DOMAIN=""
BACKUP=""
REPLACE=0
for a in "$@"; do
  case "$a" in
    --domain=*) DOMAIN="${a#*=}"; DOMAIN="${DOMAIN#https://}"; DOMAIN="${DOMAIN#http://}"; DOMAIN="${DOMAIN%%/*}" ;;
    --replace-data) REPLACE=1 ;;
    *.zip|*.ritm) [ -f "$a" ] || die "Backup file not found: $a"; BACKUP="$(readlink -f "$a")" ;;
    *)          die "Unknown option: $a" ;;
  esac
done
if [ -z "$BACKUP" ] && [ ! -f "$APP/data/projects.json" ]; then   # first install: a backup next to the package is used
  BACKUP="$(ls -t "$SRC"/../ritm-backup*.zip "$SRC"/ritm-backup*.zip 2>/dev/null | head -1 || true)"
fi

# A fresh server runs its own automatic updates for the first minutes after boot and holds the
# package lock. Wait for the lock itself (not process names: Ubuntu always runs an idle
# «unattended-upgrade-shutdown» helper). apt uses fcntl locks, so test them the same way.
APT_LOCKS="${RITM_APT_LOCKS:-/var/lib/dpkg/lock-frontend /var/lib/dpkg/lock /var/lib/apt/lists/lock /var/cache/apt/archives/lock}"
apt_busy() {
  # shellcheck disable=SC2086
  python3 - $APT_LOCKS <<'PY' 2>/dev/null
import fcntl, os, sys
for p in sys.argv[1:]:
    if not os.path.exists(p):
        continue
    try:
        fd = os.open(p, os.O_RDWR)
    except OSError:
        continue
    try:
        fcntl.lockf(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        fcntl.lockf(fd, fcntl.LOCK_UN)
    except OSError:
        sys.exit(0)            # held by someone: busy
    finally:
        os.close(fd)
sys.exit(1)                    # all free
PY
}
apt_holder() {
  lslocks -n -o PID,PATH 2>/dev/null | awk '/dpkg\/lock|apt\/lists\/lock|archives\/lock/{print $1}' | sort -u |
    while read -r pid; do ps -o etime=,args= -p "$pid" 2>/dev/null | cut -c1-90; done
}
wait_for_apt() {
  command -v python3 >/dev/null || return 0
  local i=0
  while apt_busy; do
    if [ $((i % 12)) = 0 ]; then
      printf '  .. the server is installing its own updates; waiting (%s min so far)\n' "$((i / 12))"
      apt_holder | sed 's/^/       busy: /'
    fi
    i=$((i + 1))
    [ "$i" -gt 240 ] && die "The server's own updates are still running after 20 minutes. Reboot the server (sudo reboot), wait 2 minutes and run this again."
    sleep 5
  done
}
apt_get() { wait_for_apt; apt-get -o DPkg::Lock::Timeout=900 "$@"; }

# ------------------------------------------------------------------ system
say "Preparing the system (1-3 minutes)"
export DEBIAN_FRONTEND=noninteractive
apt_get update -qq
apt_get install -y -qq python3 python3-pil curl ca-certificates gnupg >/dev/null
# Caddy's own install notes list these too; they are not needed on Ubuntu and some images lack them, so never fatal
apt_get install -y -qq debian-keyring debian-archive-keyring apt-transport-https >/dev/null 2>&1 || true
. /etc/os-release 2>/dev/null || true
ok "${PRETTY_NAME:-Linux}"
PYV="$(python3 -c 'import sys;print("%d%02d"%sys.version_info[:2])')"
[ "$PYV" -ge 310 ] || die "Python 3.10+ is needed (found $(python3 -V)). Reinstall the server with Ubuntu 24.04."
ok "$(python3 -V)"
timedatectl set-timezone Asia/Tehran 2>/dev/null || ln -sf /usr/share/zoneinfo/Asia/Tehran /etc/localtime
ok "Time zone: Asia/Tehran (morning/evening messages on Iran time)"
MEM_MB="$(awk '/MemTotal/{print int($2/1024)}' /proc/meminfo)"
if [ "$MEM_MB" -lt 1800 ] && [ "$(swapon --show --noheadings | wc -l)" = 0 ] && [ ! -f /swapfile ]; then
  (fallocate -l 1G /swapfile 2>/dev/null || dd if=/dev/zero of=/swapfile bs=1M count=1024 status=none) &&
    chmod 600 /swapfile && mkswap /swapfile >/dev/null && swapon /swapfile &&
    echo '/swapfile none swap sw 0 0' >> /etc/fstab && ok "Added 1 GB swap (server has ${MEM_MB} MB RAM)" ||
    warn "Could not add swap; fine for normal use"
fi

# ------------------------------------------------------------------ app
say "Installing Ritm in $APP"
id ritm >/dev/null 2>&1 || useradd --system --home-dir /var/lib/ritm --create-home --shell /usr/sbin/nologin ritm
mkdir -p "$APP"
tar -C "$SRC" \
  --exclude=./data --exclude=./files --exclude=./runtime --exclude=./launcher --exclude='./*.exe' --exclude='./*.bat' \
  --exclude='./*.command' --exclude=__pycache__ --exclude='*.pyc' -cf - . | tar -C "$APP" -xf -
mkdir -p "$APP/data" "$APP/files"
chown -R root:root "$APP"
chown -R ritm:ritm "$APP/data" "$APP/files"
chmod 750 "$APP/data"
install -m 755 "$APP/deploy/ritm.sh" /usr/local/bin/ritm
ok "Program copied"

if [ -n "$BACKUP" ] && [ -f "$APP/data/projects.json" ] && [ "$REPLACE" = 0 ]; then
  say "Data"
  warn "This server already has Ritm data: it is KEPT. The office backup was not applied."
  warn "(To really replace the server's data with it:  sudo ritm restore $(basename "$BACKUP"))"
  BACKUP=""
fi
if [ -n "$BACKUP" ]; then
  say "Bringing the office data from $(basename "$BACKUP")"
  systemctl stop ritm 2>/dev/null || true
  cp "$BACKUP" /tmp/ritm-restore.zip && chmod 644 /tmp/ritm-restore.zip
  (cd "$APP" && runuser -u ritm -- python3 app.py --restore /tmp/ritm-restore.zip)
  rm -f /tmp/ritm-restore.zip
  ok "Projects, team and ticks are here"
elif [ ! -f "$APP/data/projects.json" ]; then
  warn "No backup file given: Ritm starts empty."
  warn "To bring the office data later:  sudo ritm restore ritm-backup-XXXX.zip"
fi

# ------------------------------------------------------------------ address
say "Permanent address"
OLD_URL=""
OLD_HOSTS=""
if [ -f /etc/ritm.env ]; then
  OLD_URL="$(sed -n 's#^RITM_PUBLIC_URL=##p' /etc/ritm.env)"
  OLD_HOSTS="$(sed -n 's#^RITM_OLD_HOSTS=##p' /etc/ritm.env)"
fi
OLD_HOST="${OLD_URL#https://}"
if [ -z "$DOMAIN" ] && [ -n "$OLD_HOST" ] && ! [[ "$OLD_HOST" =~ \.(sslip|nip)\.io$ ]] && ! [[ "$OLD_HOST" =~ ^[0-9.]+$ ]]; then
  DOMAIN="$OLD_HOST"                                   # a real domain set earlier stays
fi
if [ -z "$DOMAIN" ]; then                              # no domain: the server's own IP, with a real certificate
  IP="$(curl -4 -fsS --max-time 8 https://api.ipify.org || curl -4 -fsS --max-time 8 https://ifconfig.me || true)"
  [ -n "$IP" ] || IP="$(hostname -I | tr ' ' '\n' | grep -E '^[0-9]+\.' | head -1)"
  [[ "$IP" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ ]] || die "Public IPv4 not found. The server needs a public IPv4 address (or use --domain=...)."
  SITE="$IP"
else
  SITE="$DOMAIN"
fi
URL="https://$SITE"
# old addresses (e.g. the free x-x-x-x.sslip.io of earlier versions) keep working: they forward to the new one
if [ -n "$OLD_HOST" ] && ! [[ "$OLD_HOST" =~ ^[0-9.]+$ ]]; then
  OLD_HOSTS="$OLD_HOSTS $OLD_HOST"
fi
KEEP=""
for h in $OLD_HOSTS; do
  [ "$h" = "$SITE" ] && continue
  case " $KEEP " in *" $h "*) ;; *) KEEP="${KEEP:+$KEEP }$h" ;; esac
done
OLD_HOSTS="$KEEP"
ok "$URL"
if [ -n "$OLD_HOSTS" ]; then ok "Old address forwards here: $OLD_HOSTS"; fi
cat > /etc/ritm.env <<EOF
HOST=127.0.0.1
PORT=8000
RITM_PUBLIC_URL=$URL
RITM_OLD_HOSTS=$OLD_HOSTS
TZ=Asia/Tehran
PYTHONUNBUFFERED=1
HOME=/var/lib/ritm
EOF

# ------------------------------------------------------------------ caddy (https, automatic certificates)
say "HTTPS (Caddy)"
if ! command -v caddy >/dev/null; then
  curl -1sLf https://dl.cloudsmith.io/public/caddy/stable/gpg.key | gpg --dearmor --yes -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
  chmod o+r /usr/share/keyrings/caddy-stable-archive-keyring.gpg
  curl -1sLf https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt > /etc/apt/sources.list.d/caddy-stable.list
  chmod o+r /etc/apt/sources.list.d/caddy-stable.list
  apt_get update -qq
fi
apt_get install -y -qq caddy >/dev/null || true          # install, or bring an older Caddy up to date
command -v caddy >/dev/null || die "Caddy could not be installed. Check the server's internet and run this again."
CADDY_V="$(caddy version | awk '{print $1}' | tr -d v)"
if [ "$SITE" != "$DOMAIN" ] && [ "$(printf '%s\n' 2.11.0 "$CADDY_V" | sort -V | head -1)" != 2.11.0 ]; then
  die "Caddy $CADDY_V is too old for an IP certificate (needs 2.11+). Run:  apt-get update && apt-get install caddy   then run this again."
fi
TLS=""
GLOBAL=""
if [ "$SITE" != "$DOMAIN" ]; then   # browsers send no name (SNI) to a bare IP: tell Caddy which certificate that is
  GLOBAL="$(printf '{\n\tdefault_sni %s\n}' "$SITE")"
fi
if [ "$SITE" != "$DOMAIN" ]; then   # Let's Encrypt for a bare IP: the short-lived profile (~6 days); Caddy renews it by itself
  TLS="$(printf '\ttls {\n\t\tissuer acme {\n\t\t\tprofile shortlived\n\t\t}\n\t}')"
fi
REDIRS=""
for h in $OLD_HOSTS; do
  REDIRS="$REDIRS$(printf '\n%s {\n\tredir %s{uri} permanent\n}' "$h" "$URL")"
done
if [ -f /etc/caddy/Caddyfile ] && ! grep -q "# ritm" /etc/caddy/Caddyfile; then
  cp /etc/caddy/Caddyfile "/etc/caddy/Caddyfile.before-ritm.$(date +%s)"
fi
cat > /etc/caddy/Caddyfile <<EOF
$GLOBAL
# ritm — managed by deploy/install.sh
$SITE {
$TLS
	encode zstd gzip
	reverse_proxy 127.0.0.1:8000
	request_body {
		max_size 30MB
	}
	header {
		-Server
		Strict-Transport-Security "max-age=31536000"
		X-Content-Type-Options nosniff
		Referrer-Policy no-referrer
	}
}
$REDIRS
EOF
if ! caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile >/tmp/ritm-caddy.txt 2>&1; then
  tail -5 /tmp/ritm-caddy.txt
  die "The HTTPS settings are not valid (see above)."
fi
ok "$(caddy version | awk '{print $1}')"
if command -v ufw >/dev/null && grep -q "Status: active" <<<"$(ufw status 2>/dev/null)"; then
  ufw allow 22/tcp >/dev/null; ufw allow 80/tcp >/dev/null; ufw allow 443/tcp >/dev/null; ok "Firewall: ports 80 and 443 opened"
fi

# ------------------------------------------------------------------ services
say "Always-on service"
cat > /etc/systemd/system/ritm.service <<EOF
[Unit]
Description=Ritm
After=network-online.target
Wants=network-online.target

[Service]
User=ritm
Group=ritm
WorkingDirectory=$APP
EnvironmentFile=/etc/ritm.env
ExecStart=/usr/bin/python3 $APP/app.py
Restart=always
RestartSec=3
NoNewPrivileges=true
ProtectSystem=full
PrivateTmp=true
# a broken-into Ritm still cannot touch the rest of the server
UMask=0077
ProtectHome=true
PrivateDevices=true
ProtectKernelTunables=true
ProtectKernelModules=true
ProtectKernelLogs=true
ProtectControlGroups=true
ProtectClock=true
ProtectHostname=true
RestrictSUIDSGID=true
RestrictRealtime=true
RestrictNamespaces=true
LockPersonality=true
CapabilityBoundingSet=
AmbientCapabilities=
SystemCallArchitectures=native

[Install]
WantedBy=multi-user.target
EOF
cat > /etc/systemd/system/ritm-backup.service <<EOF
[Unit]
Description=Ritm nightly backup
[Service]
Type=oneshot
ExecStart=/usr/local/bin/ritm backup-nightly
EOF
cat > /etc/systemd/system/ritm-backup.timer <<EOF
[Unit]
Description=Ritm nightly backup
[Timer]
OnCalendar=*-*-* 03:30:00
Persistent=true
[Install]
WantedBy=timers.target
EOF
systemctl daemon-reload
systemctl enable --now ritm-backup.timer >/dev/null 2>&1
ok "Starts by itself after a reboot; nightly backup at 03:30"

# ------------------------------------------------------------------ manager password
if [ ! -f "$APP/data/admin.json" ]; then
  say "Manager password (to open Ritm on any device). Typing is invisible - that is normal."
  for i in 1 2 3; do
    if (cd "$APP" && runuser -u ritm -- python3 app.py --set-password); then break; fi
    [ "$i" = 3 ] && die "Password not set. Later:  sudo ritm password"
  done
fi

# ------------------------------------------------------------------ backup password (locks what goes to Telegram)
if [ ! -f "$APP/data/backup_key.json" ] && [ -t 0 ]; then
  say "Backup password: locks the nightly backup sent to Telegram. Write it down somewhere safe. Typing is invisible."
  for i in 1 2 3; do
    if (cd "$APP" && runuser -u ritm -- python3 app.py --backup-password); then break; fi
    [ "$i" = 3 ] && warn "Not set now. Later:  sudo ritm backup-password   (or in Ritm: Settings > Security)"
  done
fi

systemctl enable ritm >/dev/null 2>&1
systemctl restart ritm
systemctl restart caddy

# ------------------------------------------------------------------ security: firewall, fail2ban, automatic updates
say "Security"
/usr/local/bin/ritm secure || warn "Some security steps did not finish:  sudo ritm secure"

# ------------------------------------------------------------------ is it really up?
say "Checking from the internet (up to 2 minutes for the HTTPS certificate)"
UP=0
for _ in $(seq 1 60); do
  if curl -fsS -o /dev/null --max-time 5 "$URL/pair"; then UP=1; break; fi
  sleep 2
done
if [ "$UP" = 1 ]; then
  ok "Ritm opens from the internet"
else
  if curl -fsS -o /dev/null --max-time 5 http://127.0.0.1:8000/pair; then ok "Ritm is running on the server"; else warn "Ritm did not start:  sudo ritm logs"; fi
  warn "HTTPS is not ready yet. Usually it takes a minute. If it stays like this:"
  warn "  1) open ports 80 and 443 in the server company's panel (Firewall)"
  warn "  2) sudo ritm doctor"
fi

cat <<EOF

=========================================================
  Ritm is on the server:   $URL

  Open this address, enter the manager password.
  Office computer: Settings > Advanced > Move to server > this address
  (the Windows installer already did this if you used it).

  Commands:  sudo ritm status | logs | restart | password | backup | doctor
=========================================================
EOF
echo "RITM_URL=$URL"
