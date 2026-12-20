#!/usr/bin/env bash
# Ritm on the server — everyday commands.   sudo ritm <command>
set -euo pipefail
APP=/opt/ritm
BK=/var/backups/ritm
URL="$(sed -n 's#^RITM_PUBLIC_URL=##p' /etc/ritm.env 2>/dev/null || true)"

need_root() { [ "$(id -u)" = 0 ] || { echo "Run with sudo:  sudo ritm $*"; exit 1; }; }
good() { printf '  \033[32mOK\033[0m  %s\n' "$*"; }
bad()  { printf '  \033[31mNO\033[0m  %s\n' "$*"; }

case "${1:-help}" in
  status)
    systemctl --no-pager --lines=0 status ritm caddy || true
    echo; echo "Address: $URL" ;;
  logs)
    journalctl -u ritm -n "${2:-80}" --no-pager ;;
  restart)
    need_root restart; systemctl restart ritm; echo "Restarted." ;;
  url)
    echo "$URL" ;;
  password)
    need_root password
    (cd "$APP" && runuser -u ritm -- python3 app.py --set-password)
    systemctl restart ritm ;;
  backup)
    need_root backup
    umask 077                                   # a backup holds every personal link: only root may read it
    out="${2:-$PWD}/ritm-backup-$(date +%Y%m%d-%H%M).zip"
    (cd "$APP" && python3 - "$out" <<'PY'
import os, sys, zipfile, re
out = sys.argv[1]
with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
    for n in ("projects.json", "usage.json", "tg_state.json", "chat.json"):
        if os.path.exists(f"data/{n}"):
            z.write(f"data/{n}")
    for n in os.listdir("data"):
        if re.fullmatch(r"logo_\d+\.(png|jpg|svg|webp)", n):
            z.write(f"data/{n}")
    for root, _d, files in os.walk("files"):
        for n in files:
            z.write(os.path.join(root, n))
print(out)
PY
    ) ;;
  backup-nightly)
    mkdir -p -m 700 "$BK"; chmod 700 "$BK"
    "$0" backup "$BK" >/dev/null
    chmod 600 "$BK"/ritm-backup-*.zip 2>/dev/null || true
    ls -1t "$BK"/ritm-backup-*.zip 2>/dev/null | tail -n +31 | xargs -r rm -f ;;
  restore)
    need_root restore
    [ -f "${2:-}" ] || { echo "Usage:  sudo ritm restore ritm-backup-XXXX.zip   (or .ritm, a locked backup: it asks the backup password)"; exit 1; }
    cp "$2" /tmp/ritm-restore.zip && chmod 644 /tmp/ritm-restore.zip
    systemctl stop ritm
    (cd "$APP" && runuser -u ritm -- python3 app.py --restore /tmp/ritm-restore.zip) || { systemctl start ritm; exit 1; }
    rm -f /tmp/ritm-restore.zip
    systemctl start ritm; echo "Restored. Ritm is running again." ;;
  update)
    need_root update
    if [ -d "$APP/.git" ] && [ ! -f "${2:-}" ]; then
      # a git checkout updates with a pull: unzipping over it would dirty the tree and stall the next pull
      [ -f "$APP/deploy/git_update.sh" ] || { echo "This server updates from git, but deploy/git_update.sh is missing. Fetch it first:"; echo "  cd $APP && git fetch origin && git checkout origin/main -- deploy/git_update.sh"; exit 1; }
      exec bash "$APP/deploy/git_update.sh" ${2:+"$2"}
    fi
    [ -f "${2:-}" ] || { echo "Usage:  sudo ritm update [branch]   (on a git checkout)   or:  sudo ritm update ritm.zip"; exit 1; }
    tmp="$(mktemp -d)"; python3 -m zipfile -e "$2" "$tmp"
    found="$(find "$tmp" -maxdepth 3 -name app.py | head -1)"
    [ -n "$found" ] || { echo "This is not a Ritm package (no app.py inside)."; rm -rf "$tmp"; exit 1; }
    src="$(dirname "$found")"
    [ -f "$src/deploy/install.sh" ] || { echo "This is not a Ritm package."; rm -rf "$tmp"; exit 1; }
    "$0" backup-nightly
    bash "$src/deploy/install.sh"
    rm -rf "$tmp" ;;
  code)
    need_root code
    (cd "$APP" && runuser -u ritm -- python3 app.py --login-code) ;;
  backup-password)
    need_root backup-password
    (cd "$APP" && runuser -u ritm -- python3 app.py --backup-password) ;;
  security-log)
    need_root security-log
    python3 - "$APP/data/security_log.json" "${2:-30}" <<'PY'
import json, sys
try:
    log = json.load(open(sys.argv[1], encoding="utf-8"))
except Exception:
    log = []
for r in log[: int(sys.argv[2])]:
    print(f"  {r['at'].replace('T', ' ')}  {r['ev']:<18} {r.get('ip') or '-':<16} {r['text']}")
print(f"  ({len(log)} events kept)" if log else "  No security events yet.")
PY
    ;;
  secure)
    # Quietly closes the doors nobody uses. Safe to run any time; changes nothing that is already right.
    need_root secure
    export DEBIAN_FRONTEND=noninteractive
    aptq() { apt-get -o DPkg::Lock::Timeout=600 -y -qq "$@" >/dev/null 2>&1; }
    # 1) Ritm's own data: only the ritm user can read it (personal links, the bot token, the backup password)
    if [ -d "$APP/data" ]; then
      chown -R ritm:ritm "$APP/data" "$APP/files" 2>/dev/null || true
      chmod 700 "$APP/data"; find "$APP/data" -maxdepth 1 -type f -exec chmod 600 {} + 2>/dev/null || true
      good "Ritm's data is readable only by the ritm service"
    fi
    [ -d "$BK" ] && { chmod 700 "$BK"; chmod 600 "$BK"/* 2>/dev/null || true; good "Backups on this server are readable only by root"; }
    # 2) Automatic security updates for the operating system
    dpkg -s unattended-upgrades >/dev/null 2>&1 || aptq install unattended-upgrades || true
    if dpkg -s unattended-upgrades >/dev/null 2>&1; then
      printf 'APT::Periodic::Update-Package-Lists "1";\nAPT::Periodic::Unattended-Upgrade "1";\n' > /etc/apt/apt.conf.d/20auto-upgrades
      good "Security updates install by themselves"
    else bad "Could not install automatic updates (no internet for apt?)"; fi
    # 3) fail2ban: blocks addresses that keep guessing the SSH password or the Ritm password
    SSH_PORTS="$( (sshd -T 2>/dev/null || /usr/sbin/sshd -T 2>/dev/null) | awk '$1=="port"{print $2}' | sort -u | tr '\n' ' ')"
    [ -n "${SSH_CONNECTION:-}" ] && SSH_PORTS="$SSH_PORTS $(awk '{print $4}' <<<"$SSH_CONNECTION")"
    SSH_PORTS="$(tr ' ' '\n' <<<"${SSH_PORTS:-22}" | grep -E '^[0-9]+$' | sort -un | tr '\n' ' ')"; SSH_PORTS="${SSH_PORTS:-22 }"
    dpkg -s fail2ban >/dev/null 2>&1 || aptq install fail2ban python3-systemd || true
    if command -v fail2ban-client >/dev/null; then
      dpkg -s python3-systemd >/dev/null 2>&1 || aptq install python3-systemd || true
      mkdir -p /etc/fail2ban/filter.d /etc/fail2ban/jail.d
      printf '[Definition]\nfailregex = RITM-AUTH-FAIL ip=<HOST>\\b\nignoreregex =\n' > /etc/fail2ban/filter.d/ritm.conf
      cat > /etc/fail2ban/jail.d/ritm.conf <<EOF
# ritm — managed by «sudo ritm secure»
[sshd]
enabled  = true
backend  = systemd
port     = $(tr ' ' ',' <<<"${SSH_PORTS% }")
maxretry = 5
findtime = 10m
bantime  = 1h
bantime.increment = true

[ritm]
enabled  = true
backend  = systemd
journalmatch = _SYSTEMD_UNIT=ritm.service
filter   = ritm
port     = http,https
maxretry = 20
findtime = 30m
bantime  = 1h
bantime.increment = true
EOF
      if fail2ban-client -t >/tmp/ritm-f2b.txt 2>&1; then
        systemctl enable fail2ban >/dev/null 2>&1; systemctl restart fail2ban
        good "fail2ban guards SSH (port ${SSH_PORTS% }) and the Ritm sign-in"
      else
        rm -f /etc/fail2ban/jail.d/ritm.conf; systemctl restart fail2ban 2>/dev/null || true
        bad "fail2ban settings were not accepted; left as it was"; tail -3 /tmp/ritm-f2b.txt | sed 's/^/      /'
      fi
    else bad "Could not install fail2ban (no internet for apt?)"; fi
    # 4) Firewall: only SSH and the website. Never turned on if something else on this server listens to the internet.
    command -v ufw >/dev/null || aptq install ufw || true
    if command -v ufw >/dev/null; then
      if ufw status 2>/dev/null | grep -q "Status: active"; then
        for pt in $SSH_PORTS; do ufw allow "$pt/tcp" >/dev/null; done
        ufw allow 80/tcp >/dev/null; ufw allow 443/tcp >/dev/null; ufw allow 443/udp >/dev/null
        good "Firewall is on (SSH, 80 and 443 open)"
      else
        EXTRA=""
        while read -r addr; do
          pt="${addr##*:}"; host="${addr%:*}"
          case "$host" in 127.*|"[::1]"|::1|"[::ffff:127."*|*%lo) continue ;; esac
          case "$pt" in 67|68|323|546|547|5353) continue ;; esac          # the server's own network helpers (DHCP, time, mDNS)
          case " $SSH_PORTS 80 443 " in *" $pt "*) ;; *) case " $EXTRA " in *" $pt "*) ;; *) EXTRA="$EXTRA $pt" ;; esac ;; esac
        done < <(ss -H -tlnu 2>/dev/null | awk '{print $5}')
        if [ -n "$EXTRA" ]; then
          bad "Firewall NOT turned on: other programs on this server listen on port(s):$EXTRA"
          echo "      If they are yours (a VPN, a panel…) open them first, then turn it on:"
          echo "        sudo ufw allow PORT/tcp   (for each)    then    sudo ufw --force enable"
        else
          ufw default deny incoming >/dev/null; ufw default allow outgoing >/dev/null
          for pt in $SSH_PORTS; do ufw allow "$pt/tcp" >/dev/null; done
          ufw allow 80/tcp >/dev/null; ufw allow 443/tcp >/dev/null; ufw allow 443/udp >/dev/null
          ufw --force enable >/dev/null && good "Firewall turned on: only SSH (port ${SSH_PORTS% }), 80 and 443 are open"
        fi
      fi
    fi
    # 5) SSH: reported, never changed here (changing it can lock you out of your own server)
    SSHD="$(sshd -T 2>/dev/null || true)"
    if grep -qi "^passwordauthentication yes" <<<"$SSHD"; then
      echo "  --  SSH accepts passwords: fine, fail2ban blocks guessers. Use a long password for root."
    fi ;;
  doctor)
    echo "Ritm check — $URL"
    systemctl is-active --quiet ritm && good "Ritm service is running" || bad "Ritm service is stopped:  sudo ritm logs"
    systemctl is-active --quiet caddy && good "Caddy (HTTPS) is running" || bad "Caddy is stopped:  journalctl -u caddy -n 50"
    curl -fsS -o /dev/null --max-time 5 http://127.0.0.1:8000/pair && good "Ritm answers on the server" || bad "Ritm does not answer locally"
    curl -fsS -o /dev/null --max-time 8 "$URL/pair" && good "Opens from the internet with HTTPS" || {
      bad "Does not open from the internet"
      J="$(journalctl -u caddy -n 200 --no-pager 2>/dev/null)"
      if grep -qi "rateLimited\|too many certificates" <<<"$J"; then
        echo "      Let's Encrypt's weekly limit for this address was hit (too many fresh installs)."
        echo "      It refills by itself in a few days; nothing to do. Do not delete /var/lib/caddy."
      elif grep -qi "cannot have public IP certificate\|profile" <<<"$J"; then
        echo "      Caddy is too old for an IP certificate:  sudo apt-get update && sudo apt-get install caddy && sudo systemctl restart caddy"
      else
        echo "      Usually: ports 80/443 closed in the server company's firewall panel."
        echo "      Details:  journalctl -u caddy -n 50 --no-pager"
      fi; }
    curl -fsS -o /dev/null --max-time 8 https://api.telegram.org && good "Telegram is reachable from this server" || bad "Telegram is NOT reachable from this server"
    df -h / | awk 'NR==2{print "  --  disk: "$4" free of "$2}'
    [ -d "$APP/data/videos" ] && echo "  --  edit videos waiting for clients: $(du -sh "$APP/data/videos" 2>/dev/null | cut -f1) (deleted after approval)"
    free -m | awk '/Mem:/{print "  --  memory: "$7" MB free of "$2" MB"}'
    ls -1t "$BK"/ritm-backup-*.zip 2>/dev/null | head -1 | sed 's/^/  --  last backup: /' || true
    echo; echo "Security"
    ufw status 2>/dev/null | grep -q "Status: active" && good "Firewall is on" || bad "Firewall is off:  sudo ritm secure"
    systemctl is-active --quiet fail2ban && good "fail2ban is guarding SSH and the sign-in ($(fail2ban-client status sshd 2>/dev/null | awk -F: '/Currently banned/{gsub(/ /,"",$2);print $2}') blocked on SSH now)" || bad "fail2ban is not running:  sudo ritm secure"
    [ -f /etc/apt/apt.conf.d/20auto-upgrades ] && grep -q 'Unattended-Upgrade "1"' /etc/apt/apt.conf.d/20auto-upgrades && good "Security updates install by themselves" || bad "Automatic security updates are off:  sudo ritm secure"
    [ -f "$APP/data/backup_key.json" ] && good "Backups sent to Telegram are locked" || bad "Backups sent to Telegram are NOT locked:  sudo ritm backup-password"
    [ "$(stat -c %a "$APP/data" 2>/dev/null)" = 700 ] && good "Ritm's data is private to the service" || bad "Ritm's data folder is readable by others:  sudo ritm secure"
    [ -f /var/run/reboot-required ] && echo "  --  A system update is waiting for a restart of the server (sudo reboot, at a quiet time)" || true
    n="$(python3 -c "import json,sys,datetime as d;L=json.load(open('$APP/data/security_log.json'));c=d.datetime.now()-d.timedelta(days=7);print(sum(1 for r in L if ('fail' in r['ev'] or 'refused' in r['ev']) and d.datetime.fromisoformat(r['at'])>c))" 2>/dev/null || echo 0)"
    [ "${n:-0}" -gt 0 ] && echo "  --  $n suspicious sign-in events this week:  sudo ritm security-log" || true ;;
  *)
    cat <<EOF
Ritm on the server — $URL
  sudo ritm status            is it running
  sudo ritm doctor            check everything and say what is wrong
  sudo ritm logs              last log lines
  sudo ritm restart           restart
  sudo ritm password          change manager password (all devices sign out)
  sudo ritm code              one-time sign-in code, when the Telegram code does not arrive
  sudo ritm backup-password   lock the backups sent to Telegram (or change that password)
  sudo ritm security-log      sign-ins, removed devices, deletions, suspicious attempts
  sudo ritm secure            firewall, fail2ban, automatic security updates (safe to run again)
  sudo ritm backup [folder]   make a backup file
  sudo ritm restore FILE.zip  bring data from a backup file
  sudo ritm update [branch]   pull the new version from git (on a git checkout; data stays)
  sudo ritm update ritm.zip   install from a file (data stays)
Automatic backup every night: $BK (last 30)
EOF
    ;;
esac
