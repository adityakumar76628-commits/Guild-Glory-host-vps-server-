#!/usr/bin/env python3
"""
YASH - web terminal + file host + live Python runner + Telegram bot host.

Run:   python yash.py
Open:  http://localhost:1111   (phone browser)
"""
import atexit
import http.server
import json
import mimetypes
import os
import re
import shlex
import shutil
import socketserver
import subprocess
import sys
import threading
import time
import urllib.parse
import uuid
import zipfile
from pathlib import Path

PORT = int(os.environ.get("YASH_PORT", "1111"))
DIR = Path(__file__).parent.resolve()


def pick_data_dir():
    """Android shared storage (/storage/emulated/0 = Download/Telegram etc.) par
    native .so files load nahi hoti. Isliye data Termux ke andar (~/yash_data) rakhte hain."""
    if str(DIR).startswith(("/storage", "/sdcard")):
        d = Path.home() / "yash_data"
        d.mkdir(parents=True, exist_ok=True)
        return d
    return DIR


DATA = pick_data_dir()
FILES_DIR = DATA / "yash_files"
PROJECTS_DIR = DATA / "yash_projects"
ENTRY_NAMES = ["server.py", "app.py", "main.py", "run.py", "bot.py"]
TOKEN_FILE = DATA / "bot_token.txt"
CONFIG_FILE = DATA / "yash_config.json"
BOT_SCRIPT = DIR / "yash_bot.py"
MAX_UPLOAD = 50 * 1024 * 1024
LOCAL_ADDRS = ("127.0.0.1", "::1", "::ffff:127.0.0.1")
TOKEN_RE = re.compile(r"^\d{6,}:[A-Za-z0-9_-]{20,}$")

FILES_DIR.mkdir(exist_ok=True)
PROJECTS_DIR.mkdir(exist_ok=True)
PROCS = {}              # pid -> process entry
PLOCK = threading.Lock()


# ---------- helpers ----------

def safe_name(raw):
    name = os.path.basename(urllib.parse.unquote(raw or "")).strip()
    if name in ("", ".", "..") or len(name) > 200:
        return None
    return name


def file_path(raw):
    name = safe_name(raw)
    return FILES_DIR / name if name else None


def unique_path(name):
    target = FILES_DIR / name
    stem, ext = os.path.splitext(name)
    i = 1
    while target.exists():
        target = FILES_DIR / f"{stem}_{i}{ext}"
        i += 1
    return target


def read_bot_token():
    tok = os.environ.get("BOT_TOKEN", "").strip()
    if not tok and TOKEN_FILE.exists():
        tok = TOKEN_FILE.read_text(encoding="utf-8").strip()
    return tok


def _reader(entry):
    """Reads process output byte by byte chunks so prompts without newline show live."""
    fd = entry["proc"].stdout.fileno()
    buf = b""
    while True:
        try:
            chunk = os.read(fd, 4096)
        except OSError:
            break
        if not chunk:
            break
        buf += chunk
        *complete, buf = buf.split(b"\n")
        for raw in complete:
            entry["lines"].append(raw.decode("utf-8", "replace").rstrip("\r"))
        entry["partial"] = buf.decode("utf-8", "replace")
    if buf:
        entry["lines"].append(buf.decode("utf-8", "replace"))
    entry["partial"] = ""
    entry["proc"].wait()
    entry["code"] = entry["proc"].returncode
    entry["done"] = True  # set last, so client sees every line first


def spawn(name, kind, args, cwd, env=None):
    proc = subprocess.Popen(
        args, cwd=str(cwd),
        env=env or dict(os.environ, PYTHONUNBUFFERED="1"),
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        bufsize=0)
    pid = uuid.uuid4().hex[:8]
    entry = {"pid": pid, "name": name, "kind": kind, "proc": proc,
             "lines": [], "partial": "", "done": False, "code": None}
    with PLOCK:
        PROCS[pid] = entry
    threading.Thread(target=_reader, args=(entry,), daemon=True).start()
    return pid


def kill_pid(pid):
    e = PROCS.get(pid)
    if not e or e["done"]:
        return False
    try:
        e["proc"].kill()
        return True
    except Exception:
        return False


def kill_all_scripts():
    return sum(1 for pid, e in list(PROCS.items())
               if e["kind"] == "script" and kill_pid(pid))


def send_input(pid, text):
    e = PROCS.get(pid)
    if not e or e["done"]:
        return False
    try:
        e["proc"].stdin.write((text + "\n").encode("utf-8"))
        e["proc"].stdin.flush()
        return True
    except (BrokenPipeError, OSError, ValueError):
        return False


def start_bot():
    for e in PROCS.values():
        if e["kind"] == "bot" and not e["done"]:
            return None, "Bot already running"
    if not read_bot_token():
        return None, "Bot token nahi hai. Console me: bot token <TOKEN>"
    env = dict(os.environ, PYTHONUNBUFFERED="1", BOT_TOKEN=read_bot_token(), YASH_DATA_DIR=str(DATA))
    pid = spawn("Telegram bot", "bot", [sys.executable, "-u", str(BOT_SCRIPT)], DIR, env)
    return pid, None



# ---------- default (fixed) file / project ----------

def read_config():
    try:
        return json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def write_config(cfg):
    CONFIG_FILE.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")


def get_default():
    d = read_config().get("default")
    if not isinstance(d, dict) or not d.get("name"):
        return None
    return d


def clear_default():
    cfg = read_config()
    cfg.pop("default", None)
    write_config(cfg)


def set_default(raw):
    name = safe_name(raw)
    if not name:
        return None, "Naam galat hai"
    if name.endswith(".py") and (FILES_DIR / name).is_file():
        d = {"kind": "file", "name": name}
    elif (PROJECTS_DIR / name).is_dir():
        d = {"kind": "project", "name": name}
    elif name.lower().endswith(".zip") and (PROJECTS_DIR / Path(name).stem).is_dir():
        d = {"kind": "project", "name": Path(name).stem}
    else:
        return None, "Sirf saved .py file ya zip project default ho sakti hai (pehle upload karein)"
    cfg = read_config()
    cfg["default"] = d
    write_config(cfg)
    return d, None


def start_default():
    """Default file/project chalata hai. Agar wo pehle se chal rahi ho to dobara nahi chalti."""
    d = get_default()
    if not d:
        return None, "Koi default set nahi hai"
    prefix = d["name"] + "/"
    for e in PROCS.values():
        if (not e["done"] and e["kind"] == "script"
                and (e["name"] == d["name"] or e["name"].startswith(prefix))):
            return {"pid": e["pid"], "name": e["name"], "already": True}, None
    if d["kind"] == "project":
        info, err = host_project(d["name"])
        if info:
            info["already"] = False
        return info, err
    p = FILES_DIR / d["name"]
    if not p.is_file():
        return None, "Default file ab maujood nahi hai"
    pid = spawn(d["name"], "script", [sys.executable, "-u", str(p)], FILES_DIR)
    return {"pid": pid, "name": d["name"], "already": False}, None


# ---------- zip projects ----------

def unique_dir(base_name):
    target = PROJECTS_DIR / base_name
    i = 1
    while target.exists():
        target = PROJECTS_DIR / f"{base_name}_{i}"
        i += 1
    return target


def extract_zip(zip_path, dest):
    """Zip extract karta hai. ../ ya absolute paths skip kar deta hai (safe)."""
    dest.mkdir(parents=True, exist_ok=True)
    root = dest.resolve()
    with zipfile.ZipFile(zip_path) as zf:
        for info in zf.infolist():
            target = (root / info.filename).resolve()
            if target != root and root not in target.parents:
                continue
            if info.is_dir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info) as src_f, open(target, "wb") as out_f:
                    shutil.copyfileobj(src_f, out_f)


def find_entry(root):
    """Project ki entry file dhoondhta hai (root ya 2 level tak)."""
    candidates = []
    for dirpath, dirnames, filenames in os.walk(root):
        parts = Path(dirpath).relative_to(root).parts
        if len(parts) > 2:
            dirnames[:] = []
            continue
        for name in filenames:
            if name in ENTRY_NAMES:
                candidates.append((len(parts), ENTRY_NAMES.index(name), Path(dirpath) / name))
    return min(candidates)[2] if candidates else None


def host_project(name):
    root = PROJECTS_DIR / (safe_name(name) or "")
    if not root.is_dir():
        return None, "Project nahi mila"
    entry = find_entry(root)
    if not entry:
        return None, "Is project me server.py / app.py / main.py nahi mili"
    prefix = root.name + "/"
    for e in PROCS.values():
        if not e["done"] and e["kind"] == "script" and e["name"].startswith(prefix):
            return {"pid": e["pid"], "name": e["name"], "already": True}, None
    py = shlex.quote(sys.executable)
    steps = []
    req = root / "requirements.txt"
    if req.is_file():
        steps.append(f"echo 'Installing requirements...'; {py} -m pip install -q -r {shlex.quote(str(req))}")
    steps.append(f"exec {py} -u {shlex.quote(entry.name)}")
    shell = " ; ".join(steps)
    label = f"{root.name}/{entry.relative_to(root)}"
    pid = spawn(label, "script", ["sh", "-c", shell], entry.parent)
    return {"pid": pid, "name": label, "already": False}, None


# ---------- HTTP ----------

class Handler(http.server.BaseHTTPRequestHandler):
    server_version = "YASH"

    def log_message(self, fmt, *args):
        line = args[0] if args else ""
        if "/api/output/" in line or "/api/procs" in line or "/api/default" in line or "/api/bot/status" in line:
            return
        sys.stderr.write("  • %s\n" % (fmt % args))

    def _send(self, code, body=b"", ctype="application/json"):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
        self.send_header("Pragma", "no-cache")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code, obj):
        self._send(code, json.dumps(obj), "application/json; charset=utf-8")

    def _body(self):
        n = int(self.headers.get("Content-Length", 0) or 0)
        return self.rfile.read(n) if n > 0 else b""

    def _json_body(self):
        try:
            return json.loads(self._body() or b"{}")
        except ValueError:
            return {}

    def _local(self):
        return self.client_address[0] in LOCAL_ADDRS

    def _split(self):
        path, _, query = self.path.partition("?")
        return path, urllib.parse.parse_qs(query)

    def _safe(self, fn):
        try:
            fn()
        except Exception as e:
            import traceback
            traceback.print_exc()
            try:
                self._json(500, {"error": "Server error: " + str(e)})
            except Exception:
                pass

    def do_GET(self):
        self._safe(self._get)

    def do_POST(self):
        self._safe(self._post)

    def do_DELETE(self):
        self._safe(self._delete)

    def _get(self):
        path, qs = self._split()

        if path in ("/", "/index.html"):
            page = DIR / "index.html"
            if not page.exists():
                return self._json(404, {"error": "index.html nahi mila"})
            return self._send(200, page.read_bytes(), "text/html; charset=utf-8")

        if path == "/api/files":
            items = [{"name": p.name, "size": p.stat().st_size}
                     for p in sorted(FILES_DIR.iterdir()) if p.is_file()]
            return self._json(200, {"files": items})

        if path.startswith("/api/file/"):
            p = file_path(path[len("/api/file/"):])
            if not p or not p.is_file():
                return self._json(404, {"error": "File not found"})
            ctype = mimetypes.guess_type(p.name)[0] or "application/octet-stream"
            return self._send(200, p.read_bytes(), ctype)

        if path == "/api/projects":
            out = []
            for d in sorted(PROJECTS_DIR.iterdir()):
                if d.is_dir():
                    e = find_entry(d)
                    out.append({"name": d.name,
                                "entry": str(e.relative_to(d)) if e else None})
            return self._json(200, {"projects": out})

        if path == "/api/procs":
            running = [{"pid": pid, "name": e["name"], "kind": e["kind"]}
                       for pid, e in list(PROCS.items()) if not e["done"]]
            return self._json(200, {"procs": running})

        if path.startswith("/api/output/"):
            e = PROCS.get(path[len("/api/output/"):])
            if not e:
                return self._json(404, {"error": "Process not found"})
            try:
                since = max(0, int(qs.get("since", ["0"])[0]))
            except ValueError:
                since = 0
            lines = e["lines"][since:]
            return self._json(200, {"lines": lines, "next": since + len(lines),
                                    "partial": e["partial"], "done": e["done"],
                                    "code": e["code"], "name": e["name"]})

        if path == "/api/default":
            return self._json(200, {"default": get_default()})

        if path == "/api/bot/status":
            running = any(e["kind"] == "bot" and not e["done"] for e in PROCS.values())
            return self._json(200, {"token": bool(read_bot_token()), "running": running})

        self._json(404, {"error": "Not found"})

    def _post(self):
        path, _ = self._split()

        if path == "/api/upload":
            name = safe_name(self.headers.get("X-Filename", ""))
            if not name:
                return self._json(400, {"error": "Bad filename"})
            length = int(self.headers.get("Content-Length", 0) or 0)
            if length > MAX_UPLOAD:
                return self._json(413, {"error": "File 50 MB se badi hai"})
            target = unique_path(name)
            remaining = length
            with open(target, "wb") as f:
                while remaining > 0:
                    chunk = self.rfile.read(min(65536, remaining))
                    if not chunk:
                        break
                    f.write(chunk)
                    remaining -= len(chunk)
            resp = {"saved": target.name, "size": target.stat().st_size,
                    "project": None, "entry": None}
            if target.suffix.lower() == ".zip":
                try:
                    proj = unique_dir(target.stem)
                    extract_zip(target, proj)
                    entry = find_entry(proj)
                    resp["project"] = proj.name
                    resp["entry"] = str(entry.relative_to(proj)) if entry else None
                except zipfile.BadZipFile:
                    resp["error"] = "Zip file kharab hai"
            return self._json(200, resp)

        # Run / kill / bot control sirf phone ke apne browser se
        if path.startswith("/api/run/"):
            if not self._local():
                return self._json(403, {"error": "Run sirf phone ke browser se allowed hai"})
            name = safe_name(path[len("/api/run/"):])
            if not name or not name.endswith(".py"):
                return self._json(400, {"error": "Sirf .py files run ho sakti hain"})
            p = FILES_DIR / name
            if not p.is_file():
                return self._json(404, {"error": "File not found"})
            pid = spawn(name, "script", [sys.executable, "-u", str(p)], FILES_DIR)
            return self._json(200, {"pid": pid, "name": name})

        if path.startswith("/api/host/"):
            if not self._local():
                return self._json(403, {"error": "Not allowed"})
            info, err = host_project(urllib.parse.unquote(path[len("/api/host/"):]))
            if err:
                return self._json(400, {"error": err})
            return self._json(200, info)

        if path.startswith("/api/send/"):
            if not self._local():
                return self._json(403, {"error": "Not allowed"})
            pid = path[len("/api/send/"):]
            ok = send_input(pid, str(self._json_body().get("text", "")))
            if not ok:
                return self._json(404, {"error": "Process chal nahi rahi"})
            return self._json(200, {"sent": True})

        if path.startswith("/api/kill/"):
            if not self._local():
                return self._json(403, {"error": "Not allowed"})
            return self._json(200, {"killed": kill_pid(path[len("/api/kill/"):])})

        if path == "/api/killall":
            if not self._local():
                return self._json(403, {"error": "Not allowed"})
            return self._json(200, {"killed": kill_all_scripts()})

        if path == "/api/default":
            if not self._local():
                return self._json(403, {"error": "Not allowed"})
            body = self._json_body()
            if body.get("clear") or not str(body.get("name", "")).strip():
                clear_default()
                return self._json(200, {"default": None})
            d, err = set_default(str(body.get("name", "")))
            if err:
                return self._json(400, {"error": err})
            return self._json(200, {"default": d})

        if path == "/api/default/start":
            if not self._local():
                return self._json(403, {"error": "Not allowed"})
            info, err = start_default()
            if err:
                return self._json(400, {"error": err})
            return self._json(200, info)

        if path == "/api/bot/start":
            if not self._local():
                return self._json(403, {"error": "Not allowed"})
            pid, err = start_bot()
            if err:
                return self._json(400, {"error": err})
            return self._json(200, {"pid": pid})

        if path == "/api/bot/stop":
            if not self._local():
                return self._json(403, {"error": "Not allowed"})
            stopped = any(kill_pid(pid) for pid, e in list(PROCS.items()) if e["kind"] == "bot")
            return self._json(200, {"stopped": stopped})

        if path == "/api/bot/token":
            if not self._local():
                return self._json(403, {"error": "Not allowed"})
            tok = str(self._json_body().get("token", "")).strip()
            if not TOKEN_RE.match(tok):
                return self._json(400, {"error": "Token ka format galat hai"})
            TOKEN_FILE.write_text(tok + "\n", encoding="utf-8")
            try:
                os.chmod(TOKEN_FILE, 0o600)
            except OSError:
                pass
            return self._json(200, {"saved": True})

        self._json(404, {"error": "Not found"})

    def _delete(self):
        path, _ = self._split()
        if not path.startswith("/api/file/"):
            return self._json(404, {"error": "Not found"})
        p = file_path(path[len("/api/file/"):])
        if not p or not p.is_file():
            return self._json(404, {"error": "File not found"})
        p.unlink()
        d = get_default()
        if d and d["kind"] == "file" and d["name"] == p.name:
            clear_default()
        self._json(200, {"deleted": p.name})


class Server(http.server.ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True


def cleanup():
    for pid in list(PROCS):
        kill_pid(pid)


def open_browser(url):
    time.sleep(1.0)
    try:
        if os.system("command -v termux-open-url >/dev/null 2>&1") == 0:
            os.system(f'termux-open-url "{url}"')
        else:
            import webbrowser
            webbrowser.open(url)
    except Exception:
        pass


def main():
    if not (DIR / "index.html").exists():
        print("\n  [!] index.html nahi mila. yash.py aur index.html ek hi folder me rakhein.\n")
        sys.exit(1)

    print()
    print("  ⬡  YASH - Terminal + File host + Bot host")
    print("  ─────────────────────────────────────────")
    print(f"  Data  : {DATA}")
    print(f"  Files : {FILES_DIR}")
    print(f"  Port  : {PORT}")
    print()
    print(f"  →  http://localhost:{PORT}")
    print()
    print("  Ctrl+C se band karein")
    print()

    atexit.register(cleanup)
    if read_bot_token() and not get_default():
        pid, err = start_bot()
        if not err:
            print("  🤖 Telegram bot start ho gaya")
    if get_default():
        info, err = start_default()
        if err:
            print(f"  [!] Default start nahi hua: {err}")
        else:
            print(f"  ⭐ Default chal raha hai: {info['name']}")
        print()
    threading.Thread(target=open_browser, args=(f"http://127.0.0.1:{PORT}",), daemon=True).start()
    try:
        Server(("", PORT), Handler).serve_forever()
    except KeyboardInterrupt:
        print("\n  Stopped. Bye!\n")
    except OSError as e:
        if "Address already in use" in str(e):
            print(f"\n  [!] Port {PORT} pehle se use ho raha hai. Purana yash.py band karein.\n")
        else:
            print(f"\n  Error: {e}\n")
        sys.exit(1)


if __name__ == "__main__":
    main()
