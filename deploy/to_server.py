"""Ritm — move the office copy to a server in one go (run by install_on_server_windows.bat).

  1. asks for the server IP (and user, normally root)
  2. makes a fresh backup of this computer's data
  3. packs the program (ritm.zip)
  4. uploads both with scp          -> asks for the server password
  5. runs the installer over ssh    -> asks for the server password again, then a new manager password
  6. turns this office copy into a signpost to the server (no double Telegram bot)

Run again after the move = UPDATE: only the program goes up; the server keeps its own (newer) data.

Only the standard library is used, so the portable runtime\\python.exe can run it.
Console text is English: Windows terminals cannot show Persian letters correctly.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)                       # the Ritm folder on the office computer
DATA_DIR = os.environ.get("MIZITO_DATA_DIR", ROOT)
DB = os.path.join(DATA_DIR, "data", "projects.json")
SKIP_DIRS = {"data", "files", "runtime", "launcher", "__pycache__", ".git"}
SKIP_EXT = (".pyc", ".exe", ".tmp", ".log")
SSH_OPTS = ["-o", "StrictHostKeyChecking=accept-new", "-o", "ServerAliveInterval=30", "-o", "ConnectTimeout=20"]


def line(t=""):
    print(t, flush=True)


def ask(prompt, default=""):
    try:
        v = input(prompt).strip()
    except EOFError:
        v = ""
    return v or default


def stop(msg):
    line()
    line("  !! " + msg)
    line()
    sys.exit(1)


def find_tool(name):
    p = shutil.which(name)
    if p:
        return p
    if os.name == "nt":
        for d in (os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "OpenSSH"),
                  os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "Sysnative", "OpenSSH")):
            c = os.path.join(d, name + ".exe")
            if os.path.exists(c):
                return c
    return None


def make_backup(out_dir):
    """Same content as Settings > Backup: projects, usage, Telegram state, logos, attached files."""
    if not os.path.exists(DB):
        stop("No data found (data/projects.json). Run this from the Ritm folder of the office computer.")
    with open(DB, encoding="utf-8") as f:
        db = json.load(f)
    db.setdefault("settings", {})["devices"] = []        # devices belong to the office computer
    db["settings"]["moved_to"] = ""
    name = f"ritm-backup-{datetime.now().strftime('%Y%m%d-%H%M')}.zip"
    path = os.path.join(out_dir, name)
    n = 0
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        z.writestr("data/projects.json", json.dumps(db, ensure_ascii=False, indent=1))
        for fn in ("usage.json", "tg_state.json"):
            p = os.path.join(DATA_DIR, "data", fn)
            if os.path.exists(p):
                z.write(p, "data/" + fn)
        for fn in os.listdir(os.path.join(ROOT, "data")) if os.path.isdir(os.path.join(ROOT, "data")) else []:
            if re.fullmatch(r"logo_\d+\.(png|jpg|svg|webp)", fn):
                z.write(os.path.join(ROOT, "data", fn), "data/" + fn)
        files = os.path.join(DATA_DIR, "files")
        for r, _d, fs in os.walk(files):
            for fn in fs:
                full = os.path.join(r, fn)
                z.write(full, "files/" + os.path.relpath(full, files).replace(os.sep, "/"))
                n += 1
        z.writestr("RITM_BACKUP.txt", f"Ritm backup {datetime.now().isoformat(timespec='seconds')}\n")
    projects = len(db.get("projects") or [])
    team = len(db["settings"].get("team") or [])
    return path, projects, team, n


def make_package(out_dir):
    """The program itself, as ritm/... (forward slashes, so Linux unpacks it correctly)."""
    path = os.path.join(out_dir, "ritm.zip")
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for r, ds, fs in os.walk(ROOT):
            rel = os.path.relpath(r, ROOT)
            ds[:] = [d for d in ds if not (rel == "." and d in SKIP_DIRS) and d != "__pycache__"]
            for fn in fs:
                if fn.endswith(SKIP_EXT):
                    continue
                full = os.path.join(r, fn)
                arc = "ritm/" + os.path.relpath(full, ROOT).replace(os.sep, "/")
                zi = zipfile.ZipInfo.from_file(full, arc)
                zi.external_attr = ((0o755 if fn.endswith(".sh") else 0o644) | 0o100000) << 16
                zi.compress_type = zipfile.ZIP_DEFLATED
                with open(full, "rb") as fh:
                    z.writestr(zi, fh.read())
    return path


def mark_moved(url):
    """Turn the office copy into a signpost: written into this folder's own data, then the running app (if on) is told."""
    with open(DB, encoding="utf-8") as f:
        db = json.load(f)
    db.setdefault("settings", {})["moved_to"] = url
    tmp = DB + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(db, f, ensure_ascii=False, indent=1)
    os.replace(tmp, DB)
    port = os.environ.get("RITM_LOCAL_PORT", "8000")
    try:                                               # the running app also stops its tunnel and bot right away
        req = urllib.request.Request(f"http://127.0.0.1:{port}/api/moved", data=json.dumps({"url": url}).encode(),
                                     headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=5) as r:
            return "app" if r.status == 200 else "file"
    except Exception:  # noqa: BLE001  (app not running: it reads the file when it starts)
        return "file"


def already_moved():
    try:
        with open(DB, encoding="utf-8") as f:
            return str((json.load(f).get("settings") or {}).get("moved_to") or "").strip()
    except (OSError, ValueError):
        return ""


def main():
    line()
    line("  ==============================================")
    line("   Ritm  ->  server       (about 5 minutes)")
    line("  ==============================================")
    line()
    ssh, scp = find_tool("ssh"), find_tool("scp")
    if not ssh or not scp:
        stop("The SSH tool of Windows is not installed.\n"
             "     Windows Settings > Apps > Optional features > Add a feature > 'OpenSSH Client' > Install.\n"
             "     Then run this file again.")

    ip = ask("  Server IP address (example 5.6.7.8): ")
    if not re.fullmatch(r"\d{1,3}(\.\d{1,3}){3}", ip):
        stop("That is not an IP address like 5.6.7.8. Copy it from the server company's email or panel.")
    user = ask("  Server user name [root]: ", "root")
    if not re.fullmatch(r"[a-z_][a-z0-9_.-]{0,31}", user):
        stop("User name looks wrong.")
    domain = ask("  Your own domain, if you have one (Enter = no): ").lower().strip().strip("/")
    domain = re.sub(r"^https?://", "", domain)
    if domain and not re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,}", domain):
        stop("Domain looks wrong (example: ritm.example.com).")
    url = "https://" + (domain or ip)          # no domain: the server's own IP, with a real HTTPS certificate
    target = f"{user}@{ip}"
    moved = already_moved()

    work = tempfile.mkdtemp(prefix="ritm-move-")
    try:
        if moved:
            return update_only(work, ssh, scp, target, user, domain, url, moved)
        line()
        line("  [1/4] Backup of this computer ...")
        bk, np, nt, nf = make_backup(work)
        line(f"        {os.path.basename(bk)}   ({np} projects, {nt} team members, {nf} files)")
        keep = os.path.join(ROOT, "data", os.path.basename(bk))     # a copy stays here, just in case
        try:
            shutil.copy2(bk, keep)
        except OSError:
            pass
        line("        From now until the end, do not change anything in Ritm on this computer.")
        line("  [2/4] Packing the program ...")
        pkg = make_package(work)
        line(f"        ritm.zip  ({os.path.getsize(pkg) // 1024 // 1024 or 1} MB)")

        line()
        line("  [3/4] Uploading. Type the SERVER password when asked (typing is invisible).")
        line("        First time it may ask 'Are you sure (yes/no)?' -> type yes")
        r = subprocess.call([scp] + SSH_OPTS + [pkg, bk, f"{target}:"])
        if r != 0:
            stop("Upload failed. Check the IP, the user name and the server password, then run this again.\n"
                 "     If it says 'Connection timed out': port 22 is closed in the server company's firewall.")

        line()
        line("  [4/4] Installing on the server. Server password once more,")
        line("        then choose a NEW manager password for Ritm (min 8 characters, twice).")
        sudo = "" if user == "root" else "sudo "
        dom = f" --domain={domain}" if domain else ""
        remote = (f"set -e; cd ~; command -v python3 >/dev/null || ({sudo}apt-get -o DPkg::Lock::Timeout=900 update -qq && {sudo}apt-get -o DPkg::Lock::Timeout=900 install -y -qq python3); "
                  f"rm -rf ritm; python3 -m zipfile -e ritm.zip .; "
                  f"{sudo}bash ritm/deploy/install.sh {os.path.basename(bk)}{dom}")
        r = subprocess.call([ssh, "-t"] + SSH_OPTS + [target, remote])
        if r != 0:
            stop("The installer stopped with an error (see the lines above).\n"
                 "     Nothing changed on this computer. Fix it and run this file again; it is safe to repeat.")

        line()
        how = mark_moved(url)
        line("  Office copy now points to the server" + (" (applied now)." if how == "app" else "."))
        line()
        line("  ==============================================")
        line("   Done.  Ritm is here:")
        line("   " + url)
        line("  ==============================================")
        line("   Open it, enter the manager password, then follow")
        line("   'day one' in the guide (team links, client links, bot).")
        line()
        if os.name == "nt":
            try:
                os.startfile(url)                          # noqa: S606
            except OSError:
                pass
    finally:
        shutil.rmtree(work, ignore_errors=True)


def update_only(work, ssh, scp, target, user, domain, url, moved):
    """The office copy already moved: put the new program on the server, never the office's old data."""
    line()
    line(f"  This office copy already moved to {moved}")
    line("  UPDATE mode: only the program is updated. The server keeps all its data")
    line("  (projects, ticks, team, clients). Nothing is copied from this computer.")
    line()
    line("  [1/3] Packing the program ...")
    pkg = make_package(work)
    line(f"        ritm.zip  ({os.path.getsize(pkg) // 1024 // 1024 or 1} MB)")
    line()
    line("  [2/3] Uploading. Type the SERVER password when asked (typing is invisible).")
    r = subprocess.call([scp] + SSH_OPTS + [pkg, f"{target}:"])
    if r != 0:
        stop("Upload failed. Check the IP, the user name and the server password, then run this again.")
    line()
    line("  [3/3] Updating on the server. Server password once more ...")
    sudo = "" if user == "root" else "sudo "
    dom = f" --domain={domain}" if domain else ""
    remote = (f"set -e; cd ~; rm -rf ritm; python3 -m zipfile -e ritm.zip .; "
              f"({sudo}ritm backup-nightly >/dev/null 2>&1 || true); "
              f"{sudo}bash ritm/deploy/install.sh{dom}")
    r = subprocess.call([ssh, "-t"] + SSH_OPTS + [target, remote])
    if r != 0:
        stop("The update stopped with an error (see the lines above). The server's data was not touched.\n"
             "     Fix it and run this file again; it is safe to repeat.")
    if url.rstrip("/") != moved.rstrip("/"):
        mark_moved(url)
        line("  Office copy now points to the new address.")
    line()
    line("  ==============================================")
    line("   Updated.  Ritm is here:")
    line("   " + url)
    line("  ==============================================")
    line()
    if os.name == "nt":
        try:
            os.startfile(url)                          # noqa: S606
        except OSError:
            pass


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        stop("Cancelled.")
