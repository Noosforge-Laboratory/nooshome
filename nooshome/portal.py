"""Member apps. A separate process that calls out to the portal, asks the Owner once per app, then builds and runs
each app in locked Docker containers. Two things are never trusted: what arrives over the line, and the members' code.
The host never follows a link inside an app's files, and an app is only reachable through its own Unix socket (door.py)."""
import base64, calendar, collections, contextlib, datetime, errno, fcntl, glob, gzip, hashlib, http.client, ipaddress, json, os, queue, random, re, secrets, select, socket, socketserver, ssl, stat, struct, subprocess, sys, tarfile, threading, time, tomllib, zlib
from . import host
from .config import write_private
from .helper import DockerHTTP, Refused
from .i18n import L
from .redact import redact

NODE = "node@sha256:94e2ee3f505eff24c7ce2b866a6df9285f9652c42c9beefd1070ec3effc13e1f"
PYTHON = "python@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2"
EGRESS = "sha256:37d43be9e7e4863e6b0966e07df723b69c956fea985d258f0c38b00707e53324"
HOSTS = ("registry.npmjs.org", "pypi.org", "files.pythonhosted.org")
LABEL = "nooshome.portal"
DEPLOY = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "deploy")
APPS, LOG_CAP, MANIFEST_CAP, TAR_CAP, TREE_CAP, ENTRIES = 20, 512 * 1024, 8192, 100 << 20, 500 << 20, 50_000
FRAME, PART, ANSWER, QUEUE = 8 << 20, 256 * 1024, 20 << 20, 4 << 20
MB, GB = 1 << 20, 1 << 30
class Later(Exception): """Not the app's fault (GitHub, Docker, network): worth another try."""
class Cancelled(Exception): """Somebody stopped or removed the app, or this process is ending."""
class LineError(Exception): pass

def is_name(v): return isinstance(v, str) and bool(re.fullmatch(r"[a-z][a-z0-9-]{1,30}", v))
def is_repo(v): return isinstance(v, str) and bool(re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9._-]{0,79}", v))
def is_sha(v): return isinstance(v, str) and bool(re.fullmatch(r"[0-9a-f]{40}", v))
def portal_url(v):
    """https://name[:port] and nothing else. Plain http only reaches this machine (for trying things out)."""
    m = re.fullmatch(r"(https?)://([A-Za-z0-9][A-Za-z0-9.-]{0,252})(?::(\d{1,5}))?/?", str(v), re.A)
    if not m or (m[1] == "http" and m[2] not in ("localhost", "127.0.0.1")) or not 0 < int(m[3] or 443) < 65536: raise Refused(L("Địa chỉ portal phải có dạng https://ten-mien", "The portal address must look like https://host"))
    return m[1] == "https", m[2], int(m[3] or (443 if m[1] == "https" else 80))

# ---------- the app's own settings file
def manifest(raw):
    def bad(vi, en): raise Refused(L("nooshome.toml: " + vi, "nooshome.toml: " + en))
    if len(raw) > MANIFEST_CAP: bad("lớn hơn 8 KB", "larger than 8 KB")
    try: d = tomllib.loads(raw.decode() if isinstance(raw, bytes) else raw)
    except (ValueError, RecursionError): bad("không đọc được", "cannot be read")
    if set(d) != {"app"} or not isinstance(d["app"], dict): bad("phải có đúng một phần [app]", "needs exactly one part, [app]")
    a = d["app"]; kind = a.get("kind")
    if kind not in ("node", "python", "static"): bad('kind phải là "node", "python" hoặc "static"', 'kind must be "node", "python" or "static"')
    extra = set(a) - {"kind", "install", "build", "folder" if kind == "static" else "start"}
    if extra: k = re.sub(r"[^\w-]", "?", sorted(extra)[0])[:40]; bad(f"không dùng được mục {k} ở đây", f"{k} cannot be used here")
    text = lambda v: isinstance(v, str) and 0 < len(v.strip()) and len(v) <= 500 and not re.search(r"[\x00-\x08\x0a-\x1f\x7f]", v)
    for k in ("install", "build"):
        v = a.get(k, [])
        if not isinstance(v, list) or len(v) > 10 or not all(map(text, v)): bad(f"{k} phải là danh sách tối đa 10 lệnh, mỗi lệnh tối đa 500 ký tự", f"{k} must be a list of at most 10 commands of at most 500 characters")
    if kind != "static" and not text(a.get("start")): bad("thiếu start, hoặc start không hợp lệ", "start is missing or not valid")
    f = a.get("folder", ".")
    if not isinstance(f, str) or len(f) > 200 or not re.fullmatch(r"[A-Za-z0-9._-]+(/[A-Za-z0-9._-]+)*/?", f) or ".." in f.split("/"): bad("folder phải là một thư mục trong repo", "folder must be a folder inside the repository")
    return {"kind": kind, "install": a.get("install", []), "build": a.get("build", []), "start": a.get("start", ""), "folder": f.rstrip("/")}

# ---------- files that members control
class Capped:
    """What tarfile reads from: it may not go further than `limit`, nor ask for a huge block at once."""
    def __init__(self, f, limit): self.f, self.limit = f, limit
    def tell(self): return self.f.tell()
    def seek(self, n, *a):
        if a or n > self.limit: raise Refused(L("Repo quá lớn", "The repository is too large"))
        return self.f.seek(n)
    def read(self, n=-1):
        if not 0 <= n <= 4 * MB or self.f.tell() + n > self.limit: raise Refused(L("Repo quá lớn", "The repository is too large"))
        return self.f.read(n)
def unpack(path, to):
    """The archive of one commit into the new folder `to`, without its top folder. Only folders, plain files and links
    that stay inside; nothing may be written through a link or over something else. tarfile's own filter checks again."""
    bad = lambda: Refused(L("File nén có đường dẫn không an toàn", "The archive has an unsafe path")); os.mkdir(to, 0o700); seen, top, size, n = {}, None, 0, 0
    try:
        with gzip.open(path) as z, tarfile.open(fileobj=Capped(z, TREE_CAP + 150 * MB), mode="r:") as t:
            while m := t.next():
                t.members.clear(); n += 1; size += max(0, m.size)
                if n > ENTRIES or size > TREE_CAP: raise Refused(L("Repo quá lớn (tối đa 500 MB, 50.000 file)", "The repository is too large (500 MB, 50,000 files at most)"))
                p = m.name.split("/")
                if m.isdir() and p[-1] == "": p.pop()
                top = top or p[0]
                if p[0] != top or any(x in ("", ".", "..") or "\0" in x for x in p): raise bad()
                kind = "d" if m.isdir() else "f" if m.isreg() else "l" if m.issym() else None
                if len(p) == 1 and kind == "d": continue
                p = p[1:]; name = "/".join(p)
                if not p or not kind or any(seen.setdefault("/".join(p[:i]), "d") != "d" for i in range(1, len(p))) or not (name not in seen or seen[name] == kind == "d"): raise bad()
                seen[name] = kind
                if kind == "l":
                    depth = len(p) - 1
                    if m.linkname.startswith("/") or "\0" in m.linkname: raise bad()
                    for x in m.linkname.split("/"):
                        depth += -1 if x == ".." else x not in ("", ".")
                        if depth < 0: raise bad()
                t.extract(m.replace(name=name, deep=False), to, filter="data")
    except tarfile.FilterError: raise bad()
    except (tarfile.TarError, gzip.BadGzipFile, EOFError, zlib.error, ValueError, RecursionError): raise Refused(L("Không giải nén được repo", "The archive of the repository could not be read"))
    except OSError as e:
        if e.errno in (errno.ENOSPC, errno.EDQUOT): raise Later(L("Ổ đĩa đầy", "The disk is full"))
        raise Refused(L("Không giải nén được repo", "The archive of the repository could not be read"))
def _own(fd, name):
    """True when `name` is a real folder, now readable for us. Anything else is unlinked. Never follows a link."""
    p = os.open(name, os.O_PATH | os.O_NOFOLLOW, dir_fd=fd)
    try:
        if stat.S_ISDIR(os.fstat(p).st_mode): os.chmod(f"/proc/self/fd/{p}", 0o700); return True
    finally: os.close(p)
    os.unlink(name, dir_fd=fd); return False
def wipe(base, name):
    """Delete base/name. A container may have left closed folders, links or very deep trees there, so every folder is
    first moved up to `base`: that needs no recursion, no long paths and only a few open files."""
    if not name or "/" in name or name in (".", ".."): raise ValueError(name)
    try: b = os.open(base, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except FileNotFoundError: return
    try:
        todo = [name]
        while todo:
            n = todo.pop()
            try:
                if not _own(b, n): continue
            except FileNotFoundError: continue
            while True:
                d = os.open(n, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=b); some = False
                try:
                    with os.scandir(d) as it:
                        for e in it:
                            some = True
                            if _own(d, e.name): t = ".rm-" + secrets.token_hex(8); os.rename(e.name, t, src_dir_fd=d, dst_dir_fd=b); todo.append(t)
                finally: os.close(d)
                if not some: break
            os.rmdir(n, dir_fd=b)
    finally: os.close(b)
def inside(tree, path, flags):
    """Open tree/path one step at a time; a link anywhere on the way is an error. The caller closes the result."""
    fd = os.open(tree, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW); parts = [x for x in path.split("/") if x not in ("", ".")]
    for i, x in enumerate(parts):
        try: new = os.open(x, os.O_NOFOLLOW | os.O_NONBLOCK | (flags if i == len(parts) - 1 else os.O_RDONLY | os.O_DIRECTORY), dir_fd=fd)
        finally: os.close(fd)
        fd = new
    return fd
def tree_manifest(tree):
    try: fd = inside(tree, "nooshome.toml", os.O_RDONLY)
    except OSError: raise Refused(L("Repo chưa có file nooshome.toml ở thư mục gốc", "The repository has no nooshome.toml file at its root"))
    with os.fdopen(fd, "rb") as f:
        if not stat.S_ISREG(os.fstat(fd).st_mode): raise Refused(L("nooshome.toml phải là file thường", "nooshome.toml must be a plain file"))
        return manifest(f.read(MANIFEST_CAP + 1))

# ---------- WebSocket client (RFC 6455)
def mask(data, key):
    n = len(data); return (int.from_bytes(data, "little") ^ int.from_bytes((key * (n // 4 + 1))[:n], "little")).to_bytes(n, "little")
class Line:
    """One connection. One thread runs `run` and is the only one to touch the socket; any thread may `send`."""
    def __init__(self, url, key, timeout=20):
        tls, name, port = portal_url(url); s = socket.create_connection((name, port), timeout)
        try:
            if tls: s = ssl.create_default_context().wrap_socket(s, server_hostname=name)
            nonce = base64.b64encode(secrets.token_bytes(16)).decode(); at = name if port in (80, 443) else f"{name}:{port}"
            s.sendall(f"GET /link HTTP/1.1\r\nHost: {at}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: {nonce}\r\nSec-WebSocket-Version: 13\r\nUser-Agent: nooshome\r\nAuthorization: Bearer {key}\r\n\r\n".encode())
            b, end = bytearray(), time.monotonic() + timeout
            while b"\r\n\r\n" not in b:
                x = s.recv(4096)
                if not x or len(b) > 16384 or time.monotonic() > end: raise LineError("no answer")
                b += x
            head, rest = bytes(b).split(b"\r\n\r\n", 1); first, *lines = head.decode("latin-1").split("\r\n"); h = {k.strip().lower(): v.strip() for k, _, v in (l.partition(":") for l in lines)}
            if not re.match(r"HTTP/1\.1 101(\s|$)", first): raise LineError("HTTP " + (re.findall(r"^HTTP/\S+ (\d{3})", first) or ["?"])[0])
            want = base64.b64encode(hashlib.sha1((nonce + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()).decode()
            if h.get("sec-websocket-accept") != want or h.get("upgrade", "").lower() != "websocket" or "sec-websocket-extensions" in h: raise LineError("not a WebSocket")
            s.setblocking(False)
        except BaseException: s.close(); raise
        self.s, self.buf = s, bytearray(rest); self.out, self.waiting, self.room, self.closed = collections.deque(), 0, threading.Condition(), False; self.parts, self.kind = None, 0
        self.wake, self.poke = socket.socketpair(); self.wake.setblocking(False); self.poke.setblocking(False)
    def send(self, text, wait=True): return self._frame(1, text.encode(), wait)
    def _frame(self, op, data, wait=False):
        k, n = secrets.token_bytes(4), len(data); f = bytes([0x80 | op]) + (bytes([0x80 | n]) if n < 126 else b"\xfe" + struct.pack(">H", n) if n < 65536 else b"\xff" + struct.pack(">Q", n)) + k + mask(data, k)
        with self.room:
            while wait and not self.closed and self.waiting > QUEUE: self.room.wait(1)
            if self.closed: return False
            self.out.append(f); self.waiting += len(f)
            with contextlib.suppress(BlockingIOError): self.poke.send(b"x")
        return True
    def _messages(self):
        """Whole messages in the buffer: text to hand on. Answers ping, joins fragments, refuses anything odd."""
        b = self.buf
        while len(b) >= 2:
            fin, op, n, at = b[0] & 0x80, b[0] & 15, b[1] & 127, 2
            if b[0] & 0x70 or b[1] & 0x80: raise LineError("bad frame")
            if op >= 8 and (n > 125 or not fin): raise LineError("bad control frame")
            if n > 125:
                at = 4 if n == 126 else 10
                if len(b) < at: return
                n = int.from_bytes(b[2:at], "big")
            if n + sum(map(len, self.parts or ())) > FRAME: raise LineError("message too large")
            if len(b) < at + n: return
            data = bytes(memoryview(b)[at:at + n]); del b[:at + n]
            if op == 8: raise LineError("closed by the portal" + (f" ({int.from_bytes(data[:2], 'big')})" if len(data) > 1 else ""))
            if op == 9: self._frame(10, data)
            elif op == 10: pass
            elif op in (1, 2) and self.parts is None or op == 0 and self.parts is not None:
                if op: self.parts, self.kind = [], op
                self.parts.append(data)
                if len(self.parts) > 10_000: raise LineError("too many fragments")
                if fin:
                    whole, self.parts = b"".join(self.parts), None
                    if self.kind != 1: raise LineError("binary message")
                    try: yield whole.decode()
                    except UnicodeDecodeError: raise LineError("bad text")
            else: raise LineError("bad frame order")
    def run(self, got, tick, stop, ping=30, quiet=90):
        """Until the line ends (LineError) or `stop` is set. `got` and `tick` must not block."""
        heard = pinged = time.monotonic(); piece = b""; more = False
        while not stop.is_set():
            for m in self._messages(): got(m)
            tick(); now = time.monotonic()
            if now - pinged >= ping: pinged = now; self.send("ping", False)
            if now - heard > quiet: raise LineError("the portal is silent")
            if not piece: piece = self._next()
            r, w, _ = select.select([self.s, self.wake], [self.s] if piece else [], [], 0 if more else .5); more = True
            if self.wake in r:
                with contextlib.suppress(BlockingIOError): self.wake.recv(4096)
            for _ in range(64):                             # TLS may hold bytes that select cannot see: read until it says there are none
                try: d = self.s.recv(65536)
                except (BlockingIOError, ssl.SSLWantReadError, ssl.SSLWantWriteError): more = False; break
                if not d: raise LineError("the line was cut")
                heard = time.monotonic(); self.buf += d
                if len(self.buf) > 2 * MB: break
            for _ in range(64):
                if not piece and not (piece := self._next()): break
                try: piece = piece[self.s.send(piece):]     # after "want", TLS needs the very same bytes again
                except (BlockingIOError, ssl.SSLWantReadError, ssl.SSLWantWriteError): break
    def _next(self):
        with self.room:
            if not self.out: return b""
            f = self.out.popleft()
            if len(f) > 16384: self.out.appendleft(memoryview(f)[16384:]); f = f[:16384]
            self.waiting -= len(f); self.room.notify_all(); return bytes(f)
    def close(self, say=False):
        with self.room: self.closed = True; self.room.notify_all()
        if say:
            with contextlib.suppress(OSError, ValueError): k = secrets.token_bytes(4); self.s.send(b"\x88\x82" + k + mask(struct.pack(">H", 1001), k))
        for s in (self.s, self.wake, self.poke): s.close()

# ---------- the runner
def _ms(): return int(time.time() * 1000)
def _short(s): return str(s or "")[:7]
HOP = re.compile(r"host|connection|content-length|transfer-encoding|accept-encoding|expect|upgrade|te|trailer|keep-alive|proxy-.*|x-forwarded-.*|forwarded", re.I)
def clean_headers(h):
    """Pairs that are safe to put in an HTTP request or answer."""
    for p in h if isinstance(h, list) else ():
        if isinstance(p, (list, tuple)) and len(p) == 2 and all(isinstance(x, str) for x in p) and re.fullmatch(r"[!#$%&'*+.^_`|~0-9A-Za-z-]{1,100}", p[0]) and not re.search(r"[\r\n\x00]|[^\x00-\xff]", p[1]): yield p[0], p[1]

class Runner:
    docker_cmd, gh_cmd = ("docker", "--context", "default"), ("gh",)          # "default": this machine's own engine, whatever context is chosen
    poll, health, grace, step_max, retry, period, watch = 3, 60, 3, 900, 60, 30, 300
    need_memory, need_disk, floor_disk = 1200 * MB, 8 * GB, 3 * GB
    door_args = ()
    def __init__(self, cfg):
        c = cfg["portal"]; self.cfg, self.org, self.url = cfg, str(c["org"]), str(c["url"])
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}", self.org): raise Refused(L("Tên tổ chức GitHub không hợp lệ", "Bad GitHub organisation name"))
        self.max, self.memory, self.lock_file = max(1, min(20, int(c["max_running"]))), max(64, min(8192, int(c["memory_mb"]))), os.path.expanduser(c["lock_file"])
        self.uid = f"{os.getuid()}:{os.getgid()}"
        if os.getuid() == 0: raise Refused(L("Không chạy portal bằng root", "Do not run the portal as root"))
        self.dir = os.path.realpath(os.path.join(cfg.dir, "portal"))
        if re.search(r'[,"\n]', self.dir + DEPLOY): raise Refused(L("Đường dẫn thư mục không được có dấu phẩy hoặc ngoặc kép", "The folder's path must not contain a comma or a quote"))
        for d in ("", "apps", "logs", "door", "tmp"): os.makedirs(os.path.join(self.dir, d), mode=0o700, exist_ok=True)
        os.chmod(self.dir, 0o700); self.home = hashlib.sha256(self.dir.encode()).hexdigest()[:12]              # another NoosHome on this machine has other containers
        self.lock, self.run_lock, self.log_lock = threading.RLock(), threading.Lock(), threading.Lock(); self.stop, self.kick, self.work = threading.Event(), threading.Event(), threading.Event()
        self.line, self.dirty, self.members, self.active, self.asks = None, True, None, set(), queue.Queue(100); self.busy, self.bytes, self.gates = threading.BoundedSemaphore(16), 0, {}
        self.state = {"apps": {}, "asks": {}}; self.file = os.path.join(self.dir, "state.json")
        try:
            with open(self.file) as f: self.state.update(json.load(f))
        except FileNotFoundError: pass
        self.apps = self.state["apps"]; own = {k: v for k, v in os.environ.items() if k in ("HOME", "PATH", "LANG", "XDG_RUNTIME_DIR", "XDG_CONFIG_HOME", "DOCKER_CONFIG")}
        self.env, self.gh_env = own, {**os.environ, "GH_PROMPT_DISABLED": "1", "GH_NO_UPDATE_NOTIFIER": "1", "NO_COLOR": "1"}; self.gh_env.pop("GH_DEBUG", None)
    def path(self, *p): return os.path.join(self.dir, *p)
    def save(self):
        """Call with the lock held, after every change."""
        write_private(self.file, json.dumps(self.state, ensure_ascii=False)); self.dirty = True
    def set(self, name, job, **v):
        """Change an app while its job is still the current one; otherwise the work is over."""
        with self.lock:
            a = self.apps.get(name)
            if self.stop.is_set() or not a or (a["job"] or {}).get("id") != job: raise Cancelled()
            if any(a.get(k) != x for k, x in v.items()): a.update(v, at=_ms() if v.get("status", a["status"]) != a["status"] else a["at"]); self.save()
    # ---- log of one app, shown to its owner
    def clean(self, text):
        for p in (self.dir, self.cfg.dir, DEPLOY, os.path.expanduser("~")): text = text.replace(p, "…")
        return redact(re.sub(r"(?<![\w+.-])[\w+.-]{100,}", "•••", text))              # the rules take far too long on endless words, which a member could print on purpose
    def log(self, name, text):
        p = self.path("logs", name + ".log"); b = "".join(l + "\n" for l in self.clean("\n".join(l[:4000] for l in text.splitlines())).splitlines()).encode()
        with self.log_lock:
            if name not in self.apps: return
            with os.fdopen(os.open(p, os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o600), "rb+") as f:
                n = f.seek(0, 2)
                if n + len(b) > LOG_CAP: f.seek(max(0, n - LOG_CAP // 2)); b = (f.read() + b)[-LOG_CAP * 3 // 4:]; b = b[b.find(b"\n") + 1:]; f.truncate(0)
                f.write(b)
    def logs(self, name):
        with self.lock:
            a = self.apps.get(name) if is_name(name) else None
            if not a: raise Refused(L("Không thấy app này", "App not found"))
            run = a["run"] if a["live"] else None
        try:
            with open(self.path("logs", name + ".log"), "rb") as f: text = f.read(LOG_CAP).decode(errors="replace")
        except FileNotFoundError: text = ""
        if run:
            with contextlib.suppress(Later): text += "\n=== app ===\n" + self.clean(self.output(run["rid"], "app", 300)[-100_000:])
        return text                                         # the file was cleaned as it was written
    # ---- GitHub: only here on the host; the token never enters a container
    def gh(self, *args, timeout=6):
        try: r = subprocess.run([*self.gh_cmd, "api", *args], capture_output=True, text=True, errors="replace", timeout=timeout, stdin=subprocess.DEVNULL, env=self.gh_env)
        except (OSError, subprocess.TimeoutExpired): raise Later(L("Không đọc được GitHub", "GitHub could not be read"))
        if r.returncode: raise (FileNotFoundError() if re.search(r"HTTP (404|409|422)", r.stderr) else Later(L("Không đọc được GitHub", "GitHub could not be read")))
        return r.stdout
    def head(self, repo):
        """Newest commit of the default branch. A repository that moved elsewhere answers under its new address: refused."""
        try: d = json.loads(self.gh(f"repos/{self.org}/{repo}/commits/HEAD", "--jq", "{sha,url:.html_url,message:.commit.message,author:.commit.author.name,at:.commit.committer.date}"))
        except FileNotFoundError: raise Refused(L("Không thấy repo này trong tổ chức, hoặc repo trống", "This repository is not in the organisation, or it is empty"))
        except ValueError: raise Later(L("Không đọc được GitHub", "GitHub could not be read"))
        if not is_sha(d.get("sha")) or not str(d.get("url")).lower().startswith(f"https://github.com/{self.org}/{repo}/commit/".lower()): raise Refused(L("Repo đã chuyển đi chỗ khác", "The repository has moved"))
        try: at = calendar.timegm(time.strptime(str(d.get("at")), "%Y-%m-%dT%H:%M:%SZ"))
        except ValueError: at = None
        plain = lambda v, n: re.sub(r"[\x00-\x09\x0b-\x1f\x7f]", "", str(v or ""))[:n]
        return {"sha": d["sha"], "message": plain(d.get("message"), 1000), "author": plain(d.get("author"), 80), "at": at}
    def look(self, repo):
        """The newest commit and its settings file, as text for the Owner to read."""
        c = self.head(repo); none = Refused(L("Repo chưa có file nooshome.toml ở thư mục gốc", "The repository has no nooshome.toml file at its root"))
        try: d = json.loads(self.gh(f"repos/{self.org}/{repo}/contents/nooshome.toml?ref={c['sha']}", "--jq", "{type,size,content}"))
        except (FileNotFoundError, ValueError): raise none
        if d.get("type") != "file": raise none
        try: raw = base64.b64decode(d.get("content") or ""); manifest(raw); return c, raw.decode()
        except ValueError: raise none
    def download(self, repo, sha, path, ok):
        end = time.monotonic() + 600; n = 0
        try: p = subprocess.Popen([*self.gh_cmd, "api", f"repos/{self.org}/{repo}/tarball/{sha}"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, env=self.gh_env)
        except OSError: raise Later(L("Không đọc được GitHub", "GitHub could not be read"))
        try:
            with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600), "wb") as f:
                while True:
                    ok()
                    if time.monotonic() > end: raise Later(L("GitHub gửi code quá chậm", "GitHub sent the code too slowly"))
                    if not select.select([p.stdout], [], [], 1)[0]: continue
                    if not (b := os.read(p.stdout.fileno(), 1 << 18)): break
                    n += len(b)
                    if n > TAR_CAP: raise Refused(L("Repo quá lớn (tối đa 100 MB khi nén)", "The repository is too large (100 MB compressed at most)"))
                    f.write(b)
            if p.wait(30): raise Later(L("Không tải được code từ GitHub", "The code could not be downloaded from GitHub"))
        except subprocess.TimeoutExpired: raise Later(L("GitHub gửi code quá chậm", "GitHub sent the code too slowly"))
        finally: p.kill(); p.wait(); p.stdout.close()
    # ---- Docker
    def docker(self, *args, timeout=60):
        try: return subprocess.run([*self.docker_cmd, *args], capture_output=True, text=True, errors="replace", timeout=timeout, stdin=subprocess.DEVNULL, env=self.env)
        except (OSError, subprocess.TimeoutExpired): raise Later(L("Docker không trả lời", "Docker does not answer"))
    def tags(self, name, rid, part): return ["--name", f"noosapp-{name}-{rid}-{part}", "--label", f"{LABEL}=1", "--label", f"{LABEL}.home={self.home}", "--label", f"{LABEL}.app={name}", "--label", f"{LABEL}.run={rid}", "--label", f"{LABEL}.part={part}"]
    def locks(self, memory, cpus, pids, tmp):
        """Every container with member code, and the door, gets all of these."""
        return ["--pull", "never", "--init", "--user", self.uid, "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--read-only", "--tmpfs", f"/tmp:rw,nosuid,nodev,mode=1777,size={tmp}", "--memory", memory, "--memory-swap", memory, "--cpus", str(cpus), "--pids-limit", str(pids), "--log-driver", "json-file", "--log-opt", "max-size=1m", "--log-opt", "max-file=1"]
    def app_env(self, kind):
        """pip cannot write to the image, so it installs into the app's own folder, where the running app finds it."""
        return ["-e", "HOME=/tmp", "-e", "PYTHONDONTWRITEBYTECODE=1", *(["-e", "PYTHONUSERBASE=/app/.python", "-e", "PATH=/app/.python/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"] if kind == "python" else [])]
    def step_args(self, name, rid, part, tree, spec, network, cmd):
        return ["run", "--rm", *self.tags(name, rid, part), "--network", network, *self.locks("2g", 2, 512, "1g"), "--mount", f"type=bind,src={tree},dst=/app", "-w", "/app", *self.app_env(spec["kind"]), "-e", "CI=true", "-e", "NPM_CONFIG_UPDATE_NOTIFIER=false", "-e", "PIP_DISABLE_PIP_VERSION_CHECK=1",
                PYTHON if spec["kind"] == "python" else NODE, "timeout", "-k", "10", str(self.step_max), "sh", "-c", cmd]
    def app_args(self, name, rid, tree, spec):
        cmd = ["python3", "-m", "http.server", "8080", "--bind", "127.0.0.1", "-d", "/app/" + spec["folder"]] if spec["kind"] == "static" else ["sh", "-c", spec["start"]]
        return ["run", "-d", *self.tags(name, rid, "app"), "--network", "none", *self.locks(f"{self.memory}m", 1, 128, "64m"), "--mount", f"type=bind,src={tree},dst=/app,readonly", "-w", "/app", *self.app_env(spec["kind"]), "-e", "PYTHONUNBUFFERED=1", "-e", "PORT=8080", "-e", "HOST=127.0.0.1", "-e", f"BASE_PATH=/{name}", NODE if spec["kind"] == "node" else PYTHON, *cmd]
    def door_run(self, name, rid):
        return ["run", "-d", *self.tags(name, rid, "door"), "--network", f"container:noosapp-{name}-{rid}-app", *self.locks("32m", 1, 128, "1m"), "--mount", f"type=bind,src={self.path('door', rid)},dst=/door", "--mount", f"type=bind,src={os.path.join(DEPLOY, 'door.py')},dst=/door.py,readonly", PYTHON, "python3", "-I", "/door.py", "/door/s", *self.door_args]
    def ps(self, rid=None):
        """[(id, state, run, part)] of our own containers, by label. Nothing else is ever touched."""
        r = self.docker("ps", "-a", "--no-trunc", "--filter", f"label={LABEL}=1", "--filter", f"label={LABEL}.home={self.home}", *(["--filter", f"label={LABEL}.run={rid}"] if rid else []), "--format", f'{{{{.ID}}}}|{{{{.State}}}}|{{{{.Label "{LABEL}.run"}}}}|{{{{.Label "{LABEL}.part"}}}}')
        if r.returncode: raise Later(L("Docker không trả lời", "Docker does not answer"))
        return [x for x in (tuple(l.split("|")) for l in r.stdout.splitlines()) if len(x) == 4 and re.fullmatch(r"[0-9a-f]{12,64}", x[0])]
    def drop(self, ids):
        ids = list(ids)
        if ids and self.docker("rm", "-f", "-v", *ids).returncode: raise Later(L("Docker không trả lời", "Docker does not answer"))
    def output(self, rid, part, tail):
        for i, _, _, p in self.ps(rid):
            if p == part: r = self.docker("logs", "--tail", str(tail), i, timeout=10); return r.stdout + r.stderr
        return ""
    def pull(self, image, ok):
        ok()
        if self.docker("image", "inspect", "-f", "{{.Id}}", image).returncode == 0: return
        if image == EGRESS or self.docker("pull", "-q", image, timeout=900).returncode: raise Later(L("Thiếu image Docker để build", "A Docker image needed for the build is missing"))
    @staticmethod
    def resolve(name): return sorted({x[4][0] for x in socket.getaddrinfo(name, 443, socket.AF_INET, socket.SOCK_STREAM)})
    def sidecar(self, name, rid, ok):
        """The network that install commands share: HTTPS to the package registries, nothing else, no DNS."""
        try: ips = {h: [i for i in self.resolve(h) if ipaddress.ip_address(i).is_global][:4] for h in HOSTS}
        except (OSError, ValueError): ips = {}
        if not ips or not all(ips.values()): raise Later(L("Không tra được địa chỉ kho gói", "The package registries could not be looked up"))
        r = self.docker("run", "-d", *self.tags(name, rid, "egress"), "--pull", "never", "--network", "bridge", *[x for h, l in ips.items() for x in ("--add-host", f"{h}:{l[0]}")], "-e", "CI_ALLOW_IPS=" + ",".join(i for l in ips.values() for i in l), "--cap-drop", "ALL", "--cap-add", "NET_ADMIN", "--security-opt", "no-new-privileges",
                        "--read-only", "--tmpfs", "/tmp", "--memory", "64m", "--memory-swap", "64m", "--pids-limit", "64", "--entrypoint", "/bin/sh", "--mount", f"type=bind,src={os.path.join(DEPLOY, 'egress.sh')},dst=/egress.sh,readonly", EGRESS, "/egress.sh"); c = f"noosapp-{name}-{rid}-egress"
        for _ in range(40 if r.returncode == 0 else 0):
            ok()
            if self.docker("exec", c, "test", "-f", "/tmp/egress.ready").returncode == 0: return c
            self.stop.wait(.5)
        raise Later(L("Không mở được mạng giới hạn cho bước cài đặt", "The limited network for the install step did not start"))
    def step(self, name, rid, i, tree, spec, network, cmd, ok):
        self.log(name, f"\n=== {cmd}"); part = f"step{i}"; end = time.monotonic() + self.step_max + 30; why = None; head, tail = [0], bytearray()
        try: p = subprocess.Popen([*self.docker_cmd, *self.step_args(name, rid, part, tree, spec, network, cmd)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env=self.env)
        except OSError: raise Later(L("Docker không trả lời", "Docker does not answer"))
        def pump():
            """The start of the output as it comes, then only its end: endless output must not fill disk or memory."""
            held = b""
            while b := os.read(p.stdout.fileno(), 65536):
                if head[0] < 200_000:
                    head[0] += len(b); held += b; cut = held.rfind(b"\n") + 1
                    if cut or len(held) > 8192: cut = cut or len(held); self.log(name, held[:cut].decode(errors="replace")); held = held[cut:]
                else: tail.extend(b); del tail[:-100_000]
            self.log(name, (held + (b"\n[...]\n" if len(tail) == 100_000 else b"") + tail).decode(errors="replace"))
        t = threading.Thread(target=pump, daemon=True); t.start()
        try:
            while p.poll() is None:
                try: ok()
                except Cancelled as e: why = e; break
                if time.monotonic() > end: break
                if self.free_disk() < self.floor_disk: why = Refused(L("Lệnh build làm đầy ổ đĩa", "The build filled the disk")); break
                with contextlib.suppress(subprocess.TimeoutExpired): p.wait(.5)
        finally:
            if p.poll() is None:
                with contextlib.suppress(Later): self.drop(x[0] for x in self.ps(rid) if x[3] == part)
                with contextlib.suppress(subprocess.TimeoutExpired): p.wait(15)
                p.kill(); p.wait()
            t.join(5)
        if why: raise why
        cut = re.sub(r"\s+", " ", self.clean(cmd))[:80]
        if p.returncode == 125: raise Later(L("Docker không chạy được bước build", "Docker could not start the build step"))
        if p.returncode in (124, 137) and time.monotonic() > end - 45: raise Refused(L(f"Lệnh chạy quá lâu: {cut}", f"This command took too long: {cut}"))
        if p.returncode: raise Refused(L(f"Lệnh bị lỗi (mã {p.returncode}): {cut}", f"This command failed (code {p.returncode}): {cut}"))
    def up(self, name, tree, spec, ok):
        """Start one version and wait until it answers. Returns its run id, still marked active; leaves nothing behind on failure."""
        rid = secrets.token_hex(4); self.active.add(rid)
        try:
            os.mkdir(self.path("door", rid), 0o700)
            for args in (self.app_args(name, rid, self.path("apps", name, tree), spec), self.door_run(name, rid)):
                r = self.docker(*args)
                if r.returncode and any(p == "app" and s == "exited" for _, s, _, p in self.ps(rid)): break       # the app ended at once, so the door had nothing to join: said below
                if r.returncode: self.log(name, r.stderr[-1000:]); raise Later(L("Docker không chạy được app", "Docker could not start the app"))
            end = time.monotonic() + self.health; n = 0
            while time.monotonic() < end:
                ok()
                if self.answers(name, rid): return rid
                n += 1
                if n % 4 == 1 and any(p == "app" and s != "running" for _, s, _, p in self.ps(rid)): self.log(name, "=== app ===\n" + self.output(rid, "app", 100)); raise Refused(L("App tự tắt ngay sau khi chạy", "The app ended right after it started"))
                self.stop.wait(min(1, self.health / 10))
            self.log(name, "=== app ===\n" + self.output(rid, "app", 100)); raise Refused(L(f"App không trả lời trong {self.health} giây ở cổng 8080", f"The app did not answer on port 8080 within {self.health} seconds"))
        except BaseException: self.down(rid); raise
    def down(self, *rids):
        """Remove the containers and doors of these runs. What cannot be removed now, reconcile removes later."""
        for rid in rids:
            with contextlib.suppress(Later, OSError): self.drop(x[0] for x in self.ps(rid)); wipe(self.path("door"), rid)
            self.active.discard(rid)
    def answers(self, name, rid):
        c = DockerHTTP(self.path("door", rid, "s"), 5)
        try: c.request("GET", "/", headers={"Host": "app.internal", "X-Forwarded-Proto": "https", "X-Forwarded-Prefix": "/" + name, "Connection": "close"}); c.getresponse(); return True
        except (OSError, http.client.HTTPException): return False
        finally: c.close()
    # ---- deploying, one at a time
    @staticmethod
    def free_memory(): return host.parse_meminfo(host.read("/proc/meminfo"))["available"]
    def free_disk(self): s = os.statvfs(self.dir); return s.f_bavail * s.f_frsize
    def used(self, but):
        """How many other apps hold a place."""
        return sum(1 for n, a in self.apps.items() if n != but and a["approved"] and a["wanted"] and (a["live"] or a["status"] in ("running", "building") or (a["job"] or {}).get("busy")))
    def full(self): return L(f"Đã có {self.max} app đang chạy. Hãy dừng bớt một app", f"{self.max} apps are already running. Stop one first")
    def enqueue(self, a, sha=None):
        """With the lock held. A build that already runs is left alone: a newer commit is picked up right after it."""
        if a["job"] and a["job"].get("busy"): return
        keep = a["live"] or bool(a["run"] and a["wanted"] and not a["halt"] and (a["job"] or {"keep": True})["keep"])       # is there an old version that must go on running?
        a.update(job={"id": secrets.token_hex(6), "sha": sha, "at": _ms(), "after": 0, "tries": 0, "keep": keep}, wanted=True, halt=False, crashes=0, status="queued", error="", at=_ms()); self.save(); self.work.set()
    def pick(self):
        with self.lock:
            for n, a in sorted(((n, a) for n, a in self.apps.items() if a["job"] and a["approved"]), key=lambda x: x[1]["job"]["at"]):
                if a["job"]["after"] > _ms(): continue
                if a["live"] or self.used(n) < self.max: a["job"]["busy"] = True; return n, dict(a["job"]), a["repo"]
                if a["error"] != self.full(): a["error"] = self.full(); self.save()
    @contextlib.contextmanager
    def heavy(self, name, job, ok, build):
        """Wait for enough free memory and, for a build, the lock shared with the CI on this machine."""
        fd = None
        try:
            while True:
                ok(); note = ""
                if build and fd is None:
                    os.makedirs(os.path.dirname(self.lock_file), exist_ok=True); fd = os.open(self.lock_file, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o664)
                    try: fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    except OSError: os.close(fd); fd = None; note = L("Đang chờ một việc nặng khác trên máy xong", "Waiting for another heavy job on the machine")
                if not note and self.free_memory() < self.need_memory: note = L("Đang chờ máy có đủ bộ nhớ trống", "Waiting for enough free memory")
                if not note and self.free_disk() < self.need_disk: note = L("Đang chờ ổ đĩa có đủ chỗ trống", "Waiting for enough free disk space")
                if not note: break
                if fd is not None: os.close(fd); fd = None                     # do not hold up the CI meanwhile
                self.set(name, job, status="queued", error=note); self.stop.wait(self.poll)
            self.set(name, job, status="building", error=""); yield
        finally:
            if fd is not None: os.close(fd)
    def deploy(self, name, job, repo):
        jid, rid = job["id"], secrets.token_hex(4); ok = lambda: self.set(name, jid); tree = None; done = False; self.active.add(rid); tgz = self.path("tmp", rid + ".tgz")
        try:
            sha = job["sha"] or self.head(repo)["sha"]; job["sha"] = sha; tree = f"{sha}.{rid}"; where = self.path("apps", name, tree)
            with self.heavy(name, jid, ok, False):
                self.log(name, f"\n##### {time.strftime('%Y-%m-%d %H:%M:%S')}  {repo} {_short(sha)}"); os.makedirs(os.path.dirname(where), mode=0o700, exist_ok=True)
                self.download(repo, sha, tgz, ok); unpack(tgz, where); os.unlink(tgz); spec = tree_manifest(where)
            for i in {PYTHON, NODE if spec["kind"] == "node" else PYTHON, *([NODE] if spec["kind"] == "static" and (spec["install"] or spec["build"]) else []), *([EGRESS] if spec["install"] else [])}: self.pull(i, ok)
            if spec["install"] or spec["build"]:
                with self.heavy(name, jid, ok, True):
                    try:
                        n = 0
                        if spec["install"]:
                            net = "container:" + self.sidecar(name, rid, ok)
                            for c in spec["install"]: n += 1; self.step(name, rid, n, where, spec, net, c, ok)
                            self.drop(x[0] for x in self.ps(rid))
                        for c in spec["build"]: n += 1; self.step(name, rid, n, where, spec, "none", c, ok)
                    finally:
                        with contextlib.suppress(Later): self.drop(x[0] for x in self.ps(rid))
            if spec["kind"] == "static":
                try: os.close(inside(where, spec["folder"], os.O_RDONLY | os.O_DIRECTORY))
                except OSError: raise Refused(L(f"Không thấy thư mục {spec['folder']} sau khi build", f"There is no folder {spec['folder']} after the build"))
            spec = {k: spec[k] for k in ("kind", "start", "folder")}
            with self.run_lock:
                ok(); new = self.up(name, tree, spec, ok)
                with self.lock:
                    try: ok(); done = True
                    except Cancelled: old = None
                    if done: a = self.apps[name]; old = a["run"]; a.update(run={"rid": new, "tree": tree, "spec": spec, "at": _ms()}, sha=sha, live=True, status="running", error="", job=None, failed="", halt=False, crashes=0, at=_ms()); self.save(); self.active.discard(new)
                if not done: self.down(new); raise Cancelled()
                self.log(name, "=== OK")
                if old:
                    self.stop.wait(self.grace); self.down(old["rid"])                # requests on their way to the old version may finish
                    with contextlib.suppress(OSError): wipe(self.path("apps", name), old["tree"])
        except Cancelled: pass
        except Refused as e: self.fail(name, job, str(e))
        except Later as e:
            with self.lock:
                a = self.apps.get(name); mine = a and (a["job"] or {}).get("id") == jid; again = mine and job["tries"] < 4 and not self.stop.is_set()
                if again: a["job"].update(tries=job["tries"] + 1, after=_ms() + int(self.retry * 1000 * (job["tries"] + 1)), sha=job["sha"], busy=False); a.update(status="queued", error=str(e)); self.save()
            if mine and not again: self.fail(name, job, str(e))
        except Exception as e: print("portal deploy", type(e).__name__, e, file=sys.stderr); self.fail(name, job, L("NoosHome gặp lỗi khi deploy app này", "NoosHome hit an error while deploying this app"))
        finally:
            with contextlib.suppress(OSError): os.unlink(tgz)
            if not done:
                with self.run_lock:
                    if tree:
                        with contextlib.suppress(OSError, Later): self.drop(x[0] for x in self.ps(rid)); wipe(self.path("apps", name), tree)
            self.active.discard(rid)
            with self.lock:
                a = self.apps.get(name)
                if a and a["job"] and a["job"]["id"] == jid: a["job"]["busy"] = False
    def fail(self, name, job, why):
        from .i18n import pick
        with self.lock:
            a = self.apps.get(name)
            if self.stop.is_set() or not a or (a["job"] or {}).get("id") != job["id"]: return
            sha = job["sha"] or ""
            if a["live"] or job["keep"]: v, e = why.split("\x1f") if "\x1f" in why else (why, why); a.update(status="running", error=L(f"Bản mới {_short(sha)} lỗi, bản cũ vẫn chạy. {v}", f"The new version {_short(sha)} failed, the old one still runs. {e}"))
            else: a.update(status="failed", error=why, sha=sha or a["sha"], halt=True)
            a.update(job=None, failed=sha, at=_ms()); self.save()
        self.log(name, "=== " + pick(why, "vi") + " / " + pick(why, "en"))
    # ---- keeping what should run running, and removing what should not
    def reconcile(self):
        with self.run_lock:
            rows = self.ps(); up = {(r, p) for _, s, r, p in rows if s == "running"}
            with self.lock: apps = {n: dict(a) for n, a in self.apps.items() if a["approved"] and a["wanted"] and a["run"] and not a["halt"] and (not a["job"] or a["job"]["keep"])}
            for n, a in sorted(apps.items(), key=lambda x: x[1]["run"]["at"]):
                rid = a["run"]["rid"]; well = {(rid, "app"), (rid, "door")} <= up
                with self.lock:
                    b = self.apps.get(n)
                    if self.stop.is_set() or not b or not b["wanted"] or b["halt"] or not b["run"] or b["run"]["rid"] != rid: continue
                    v = {"live": well, "crashes": 0 if well and _ms() - b["run"]["at"] > 600_000 else b["crashes"]}
                    if not well and b["crashes"] >= 5: v.update(halt=True, **({} if b["job"] else {"status": "failed", "error": L("App tắt 5 lần liên tiếp", "The app stopped 5 times in a row")}))
                    elif not well and self.used(n) >= self.max: v.update(**({} if b["job"] else {"status": "queued", "error": self.full()}))
                    elif not well: v["crashes"] += 1
                    elif not b["job"] and b["status"] != "running": v.update(status="running", error="")
                    if any(b[k] != x for k, x in v.items()): b.update(v); self.save()
                    if well or v.get("halt") or v["crashes"] == a["crashes"]: continue
                def ok(n=n, rid=rid):
                    b = self.apps.get(n)
                    if self.stop.is_set() or not b or not b["wanted"] or not b["run"] or b["run"]["rid"] != rid: raise Cancelled()
                try:
                    self.down(rid); new = self.up(n, a["run"]["tree"], a["run"]["spec"], ok)
                    with self.lock:
                        try: ok(); on = True
                        except Cancelled: on = False
                        if on: b = self.apps[n]; b["run"].update(rid=new, at=_ms()); b.update(live=True, **({} if b["job"] else {"status": "running", "error": "" if b["status"] != "running" else b["error"]})); self.save(); self.active.discard(new)
                    if not on: self.down(new)
                except Cancelled: pass
                except (Refused, Later, OSError) as e:
                    if isinstance(e, OSError): print("portal start", type(e).__name__, file=sys.stderr)
                    with self.lock:
                        b = self.apps.get(n)
                        if b and not b["job"] and b["wanted"]: b["error"] = str(e) if not isinstance(e, OSError) else L("Không chạy lại được app", "The app could not be started again"); self.save()
            self.sweep()
    def sweep(self):
        rows = self.ps(); trees = [(n, t) for n in os.listdir(self.path("apps")) for t in os.listdir(self.path("apps", n))]; doors = os.listdir(self.path("door")); tmp = os.listdir(self.path("tmp"))
        with self.lock:
            keep = set(self.active) | {a["run"]["rid"] for a in self.apps.values() if a["run"] and a["wanted"] and a["approved"] and not a["halt"]}; kept = {(n, a["run"]["tree"]) for n, a in self.apps.items() if a["run"]}; names = set(self.apps)
        self.drop(i for i, _, r, _ in rows if r not in keep)
        for d in doors:
            if d not in keep: wipe(self.path("door"), d)
        for n, t in trees:
            if (n, t) not in kept and t.rpartition(".")[2] not in keep: wipe(self.path("apps", n), t)
        for n in os.listdir(self.path("apps")):
            if n not in names:
                with contextlib.suppress(OSError): os.rmdir(self.path("apps", n))
        for f in tmp:
            if f.partition(".")[0] not in keep: wipe(self.path("tmp"), f)
        for f in os.listdir(self.path("logs")):
            if f.removesuffix(".log") not in names: wipe(self.path("logs"), f)
    def stop_all(self):
        """`nooshome portal disable`: nobody can reach the apps any more, so they must not keep running."""
        with self.run_lock: self.drop(x[0] for x in self.ps())
    # ---- commits and members
    def look_around(self):
        with self.lock: todo = [(n, a["repo"], a["approved"]) for n, a in self.apps.items() if not a["job"] and (a["status"] == "waiting" or a["approved"] and a["wanted"])]
        for n, repo, approved in todo:
            if self.stop.is_set(): return
            with contextlib.suppress(Refused, Later):
                c, m = (self.head(repo), None) if approved else self.look(repo)
                with self.lock:
                    a = self.apps.get(n)
                    if not a or a["job"] or a["repo"] != repo or a["approved"] != approved: continue
                    if not approved:
                        if a["status"] == "waiting" and (a["commit"] or {}).get("sha") != c["sha"]: a.update(commit=c, manifest=m, sha=c["sha"]); self.save()
                    elif a["wanted"] and c["sha"] not in (a["sha"], a["failed"]): a["commit"] = c; self.enqueue(a, c["sha"])
    def read_members(self):
        self.read = False
        try: ids = [int(x) for x in self.gh("--paginate", f"orgs/{self.org}/members", "--jq", ".[].id", timeout=60).split()]
        except (Later, FileNotFoundError, ValueError): return
        if ids: self.members, self.read, self.dirty = ids, True, True
    # ---- what members ask for, through the portal
    def place(self, name, repo, uid, login):
        """With the lock held: a new app that waits for the Owner."""
        if len(self.apps) >= APPS:
            old = sorted((a["at"], n) for n, a in self.apps.items() if a["status"] == "refused")
            if not old: raise Refused(L(f"Đã có {APPS} app, không nhận thêm", f"There are already {APPS} apps, no more can be added"))
            self.forget(old[0][1])
        self.apps[name] = {"name": name, "repo": repo, "org": self.org, "by": login, "uid": uid, "status": "waiting", "sha": "", "error": "", "public": False, "live": False, "at": _ms(), "approved": False, "wanted": False, "commit": None, "manifest": "", "job": None, "run": None, "failed": "", "halt": False, "crashes": 0}
        return self.apps[name]
    def ask(self, m):
        """Returns (state, note). The same ask gives the same answer without acting twice."""
        verb, name, repo, uid, login = (m.get(k) for k in ("verb", "name", "repo", "uid", "login")); key = hashlib.sha256(json.dumps([verb, name, repo, uid]).encode()).hexdigest()[:16]
        old = self.state["asks"].get(str(m["id"]))
        if old and old[0] == key: return old[1], old[2]
        try: r = "accepted", self._ask(verb, name, repo, uid, login, m.get("admin") is True)
        except (Refused, Later) as e: r = "refused", str(e)
        with self.lock:
            self.state["asks"].pop(str(m["id"]), None); self.state["asks"][str(m["id"])] = [key, *r]
            for k in list(self.state["asks"])[:-300]: del self.state["asks"][k]
            self.save()
        return r
    def _ask(self, verb, name, repo, uid, login, admin):
        if verb not in ("deploy", "start", "stop") or not is_name(name) or type(uid) is not int or uid <= 0 or not isinstance(login, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", login) or (verb == "deploy" and not is_repo(repo)): raise Refused(L("Yêu cầu không hợp lệ", "The request is not valid"))
        def mine():
            a = self.apps.get(name)
            if a and a["uid"] != uid and not admin: raise Refused(L("App này của người khác", "This app belongs to somebody else"))
            if a and verb == "deploy" and a["repo"].lower() != repo.lower(): raise Refused(L("Tên này đã dùng cho repo khác", "This name is already used for another repository"))
            if not a and verb != "deploy": raise Refused(L("Không thấy app này", "App not found"))
            return a
        with self.lock:
            a = mine()
            if verb == "stop": return self._stop(a)
            if verb == "start": return self._start(a)
            if a and a["approved"]: return self._again(a)
        c, text = self.look(repo)
        with self.lock:
            a = mine()
            if a and a["approved"]: return self._again(a)
            a = a or self.place(name, repo, uid, login); a.update(status="waiting", commit=c, manifest=text, sha=c["sha"], error="", at=_ms()); self.save()
        return L("Đang chờ chủ máy duyệt lần đầu", "Waiting for the Owner to approve it once")
    def _again(self, a):
        if not a["live"] and self.used(a["name"]) >= self.max: raise Refused(self.full())
        self.enqueue(a); return L("Đã xếp hàng để deploy", "Queued to deploy")
    def _start(self, a):
        if not a["approved"]: raise Refused(L("App này chưa được duyệt", "This app is not approved yet"))
        if a["live"] or a["job"]: return L("App đang chạy hoặc đang được deploy", "The app is running or being deployed")
        if self.used(a["name"]) >= self.max: raise Refused(self.full())
        if a["run"]: a.update(wanted=True, halt=False, crashes=0, sha=a["run"]["tree"][:40], status="queued", error="", at=_ms()); self.save(); self.kick.set()
        else: self.enqueue(a)
        return L("Đang khởi động", "Starting")
    def _stop(self, a):
        if not a["approved"]: raise Refused(L("App này chưa được duyệt", "This app is not approved yet"))
        a.update(wanted=False, live=False, job=None, status="stopped", error="", at=_ms()); self.save(); self.kick.set(); return L("Đã dừng", "Stopped")
    def forget(self, name):
        del self.apps[name]
        with self.log_lock: wipe(self.path("logs"), name + ".log")
        self.save(); self.kick.set()                         # reconcile removes the containers and files
    # ---- what NoosHome asks for, on the local socket
    def app(self, a):
        x = self.apps.get(a.get("name")) if is_name(a.get("name")) else None
        if not x: raise Refused(L("Không thấy app này", "App not found"))
        return x
    def op_list(self, a):
        with self.lock: return {"connected": self.line is not None, "url": self.url, "limits": self.limits(), "apps": [{**{k: x[k] for k in ("name", "repo", "org", "by", "uid", "status", "sha", "error", "public", "live", "approved", "manifest", "commit")}, "at": x["at"] // 1000} for x in self.apps.values()]}
    def op_approve(self, a):
        with self.lock:
            x = self.app(a); repo = x["repo"]
            if x["approved"]: raise Refused(L("App này đã được duyệt", "This app is already approved"))
        c, text = self.look(repo)
        with self.lock:
            x = self.app(a)
            if x["approved"] or x["repo"] != repo: raise Refused(L("App này đã được duyệt", "This app is already approved"))
            shown = (x["commit"] or {}).get("sha"); x.update(commit=c, manifest=text, sha=c["sha"]); self.save()
            if not is_sha(a.get("sha")) or not a["sha"] == shown == c["sha"]: raise Refused(L("Code đã đổi, hãy xem lại", "The code changed, look again"))
            x["approved"] = True; self.enqueue(x, c["sha"])
        return {"ok": True}
    def op_refuse(self, a):
        with self.lock: x = self.app(a); x.update(approved=False, wanted=False, live=False, job=None, public=False, status="refused", error="", at=_ms()); self.save(); self.kick.set()
        return {"ok": True}
    def op_start(self, a):
        with self.lock: self._start(self.app(a))
        return {"ok": True}
    def op_stop(self, a):
        with self.lock: self._stop(self.app(a))
        return {"ok": True}
    def op_redeploy(self, a):
        with self.lock:
            x = self.app(a)
            if not x["approved"]: raise Refused(L("App này chưa được duyệt", "This app is not approved yet"))
            self._again(x)
        return {"ok": True}
    def op_public(self, a):
        if not isinstance(a.get("on"), bool): raise Refused(L("Yêu cầu không hợp lệ", "The request is not valid"))
        with self.lock: self.app(a)["public"] = a["on"]; self.save()
        return {"ok": True}
    def op_remove(self, a):
        with self.lock: self.forget(self.app(a)["name"])
        return {"ok": True}
    def op_logs(self, a): return self.logs(a.get("name"))
    def handle(self, r):
        f = getattr(self, "op_" + str(r.get("op")), None) if re.fullmatch(r"[a-z]{2,10}", str(r.get("op"))) else None
        if not f: return {"error": L("Lệnh không có trong danh sách", "Operation not on the list")}
        try: return {"result": f(r)}
        except (Refused, Later) as e: return {"error": str(e)}
        except (KeyError, TypeError, ValueError, OSError) as e: print("portal", r.get("op"), type(e).__name__, file=sys.stderr); return {"error": L("Portal gặp lỗi", "The portal hit an error")}
    # ---- what the portal shows
    def limits(self): return {"running": self.max, "memory_mb": self.memory}
    def ci(self):
        out = []
        for p in sorted(glob.glob(os.path.join(glob.escape(os.path.expanduser("~/.local/share/noosforge-ci/repos")), "*", "state.json"))):
            org, _, repo = os.path.basename(os.path.dirname(p)).partition("__")
            if org.lower() != self.org.lower() or not re.fullmatch(r"[A-Za-z0-9._-]{1,100}", repo): continue
            try:
                with open(p) as f: d = json.loads(f.read(4 * MB))
                all_ = d["checked"]; sha = d["last_main"] if d.get("last_main") in all_ else max((s for s, c in all_.items() if c.get("kind") == "main"), key=lambda s: all_[s]["at"], default=None)
                if is_sha(sha) and all_[sha]["results"]: out.append({"repo": repo, "sha": sha, "ok": all(v[0] == "success" for v in all_[sha]["results"].values()), "at": int(datetime.datetime.fromisoformat(all_[sha]["at"]).timestamp() * 1000)})
            except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError): continue
        return out
    def view(self):
        m = host.parse_meminfo(host.read("/proc/meminfo")); s = os.statvfs(self.dir); pct = lambda a, b: round(min(100, max(0, 100 * a / max(1, b))), 1)
        with self.lock: apps = [{k: x[k] for k in ("name", "repo", "by", "uid", "status", "sha", "error", "public", "live", "at")} for x in self.apps.values()]
        return {"machine": {"load": pct(os.getloadavg()[0], os.cpu_count() or 1), "memory": pct(m["total"] - m["available"], m["total"]), "disk": pct(s.f_blocks - s.f_bfree, s.f_blocks - s.f_bfree + s.f_bavail), "at": _ms()}, "limits": self.limits(), "apps": apps, "ci": self.ci()}
    # ---- the line
    def got(self, text):
        try: m = json.loads(text) if text != "pong" else None
        except (ValueError, RecursionError): return
        if not isinstance(m, dict): return
        line = self.line; k = m.get("t")
        if k == "ask" and type(m.get("id")) is int:
            with contextlib.suppress(queue.Full): self.asks.put_nowait((line, m))      # a lost ask comes again after the next connection
        elif k in ("req", "logs") and isinstance(m.get("id"), str) and len(m["id"]) <= 64:
            n = len(text)
            with self.lock:
                full = self.bytes + n > 40 * MB
                if not full: self.bytes += n
            if full: line.send(json.dumps({"t": "res", "id": m["id"], "error": True}), False); return
            def go():
                try: (self.request if k == "req" else self.send_logs)(line, m)
                finally:
                    with self.lock: self.bytes -= n
            try: threading.Thread(target=go, daemon=True).start()
            except RuntimeError:
                with self.lock: self.bytes -= n
    def send_logs(self, line, m):
        try: b = self.logs(m.get("name")).encode()[-ANSWER:]
        except (Refused, OSError): line.send(json.dumps({"t": "res", "id": m["id"], "error": True})); return
        for i in range(0, max(1, len(b)), PART): line.send(json.dumps({"t": "res", "id": m["id"], **({"status": 200, "headers": [["Content-Type", "text/plain; charset=utf-8"]]} if not i else {}), "body": base64.b64encode(b[i:i + PART]).decode(), "more": i + PART < len(b)}))
    def request(self, line, m, limit=25):
        """One request for an app, through its door. The answer goes back in parts."""
        end = time.monotonic() + limit; say = lambda **v: line.send(json.dumps({"t": "res", "id": m["id"], **v})); name, method, path = m.get("app"), m.get("method"), m.get("path"); c = timer = None; late = threading.Event(); gate = None; mine = got = False
        try:
            with self.lock:
                a = self.apps.get(name) if is_name(name) else None; rid = a["run"]["rid"] if a and a["live"] and a["run"] else None; gate = self.gates.setdefault(name, threading.BoundedSemaphore(max(4, 16 // self.max))) if rid else None       # one slow app must not take every place
            body = base64.b64decode(m.get("body") or "", validate=True)
            if not rid or method not in ("GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS") or not isinstance(path, str) or not re.fullmatch(r"/[\x21-\x7e]{0,16383}", path): raise ValueError()
            mine = gate.acquire(timeout=limit)
            if not mine: raise TimeoutError()
            got = self.busy.acquire(timeout=max(0, end - time.monotonic()))
            if not got: raise TimeoutError()
            c = DockerHTTP(self.path("door", rid, "s"), limit); c.connect(); s = c.sock
            def cut():
                late.set()
                with contextlib.suppress(OSError): s.shutdown(socket.SHUT_RDWR)
            timer = threading.Timer(max(.1, end - time.monotonic()), cut); timer.daemon = True; timer.start()          # a deadline for the whole answer, not per read
            c.putrequest(method, path, skip_host=True, skip_accept_encoding=True)
            for k, v in [("Host", "app.internal"), *((k, v) for k, v in clean_headers(m.get("headers")) if not HOP.fullmatch(k)), ("X-Forwarded-Proto", "https"), ("X-Forwarded-Prefix", "/" + name), ("Accept-Encoding", "identity"), ("Connection", "close")]: c.putheader(k, v.encode("latin-1"))
            if body or method in ("POST", "PUT", "PATCH"): c.putheader("Content-Length", str(len(body)))
            c.endheaders(body or None); r = c.getresponse(); head = [[k, v] for k, v in clean_headers(r.getheaders())]
            if sum(len(k) + len(v) for k, v in head) > 65536: raise ValueError()
            first, buf, total = {"status": r.status, "headers": head}, bytearray(), 0
            while b := r.read1(65536):
                total += len(b); buf += b
                if total > ANSWER: raise ValueError()
                while len(buf) > PART:
                    if not say(**first, body=base64.b64encode(buf[:PART]).decode(), more=True): return
                    del buf[:PART]; first = {}
            if late.is_set() or (r.length or 0) > 0: raise TimeoutError()          # cut short: do not pass off half an answer as whole
            say(**first, body=base64.b64encode(buf).decode(), more=False)
        except (OSError, http.client.HTTPException, ValueError, TypeError): say(error=True)
        finally:
            if timer: timer.cancel()
            if c: c.close()
            if got: self.busy.release()
            if mine: gate.release()
    def tick(self):
        now = time.monotonic()
        if (self.dirty and now - self.told >= .5) or now - self.told >= 60:
            self.dirty = False; self.told = now; m, self.members = self.members, None
            if not self.line.send(json.dumps({"t": "state", "state": self.view(), **({"members": m} if m else {})}, ensure_ascii=False), False): self.members = self.members or m
    def keep_line(self):
        wait = 2; said = None
        while not self.stop.is_set():
            t = time.monotonic(); line = None
            try:
                line = Line(self.url, self.cfg.secret("portal_key")); self.told, self.dirty = 0, True; self.line = line; said = None; print("portal: connected", flush=True)
                line.run(self.got, self.tick, self.stop)
            except (LineError, OSError, ValueError) as e:
                why = str(e) if isinstance(e, LineError) else type(e).__name__
                if why != said: print("portal:", why, file=sys.stderr, flush=True); said = why
            finally:
                self.line = None
                if line: line.close(self.stop.is_set())
            wait = 2 if time.monotonic() - t > 60 else min(60, wait * 2); self.stop.wait(wait * random.uniform(.6, 1.2))
    # ---- threads
    def loop(self, f, wait):
        while not self.stop.is_set():
            try: f()
            except Later: pass
            except Exception as e: print("portal", f.__name__, type(e).__name__, e, file=sys.stderr, flush=True)       # one odd case must not end the thread
            wait()
    def do_ask(self):
        try: line, m = self.asks.get(timeout=1)
        except queue.Empty: return
        s, note = self.ask(m); line.send(json.dumps({"t": "ask", "id": m["id"], "state": s, "note": note}, ensure_ascii=False))
    def do_work(self):
        while not self.stop.is_set() and (j := self.pick()): self.deploy(*j)
    def start(self, line=True):
        with self.lock:
            for a in self.apps.values():
                if a["job"]: a["job"]["busy"] = False; a["status"] = "queued"
                elif a["status"] == "building": a["status"] = "running" if a["run"] else "failed"
            self.save()
        def pause(e, s):
            def wait(): e.wait(s); e.clear()
            return wait
        self.threads = [threading.Thread(target=t, args=a, daemon=True) for t, a in ((self.loop, (self.reconcile, pause(self.kick, self.period))), (self.loop, (self.do_work, pause(self.work, 2))), (self.loop, (self.do_ask, lambda: None)), (self.loop, (self.look_around, lambda: self.stop.wait(self.watch))), (self.loop, (self.read_members, lambda: self.stop.wait(3600 if self.read else self.watch))), *([(self.keep_line, ())] if line else []))]
        for t in self.threads: t.start()
    def close(self):
        """The apps stay up; only this process ends. A build that was running starts over next time."""
        self.stop.set(); self.kick.set(); self.work.set(); end = time.monotonic() + 30
        for t in self.threads: t.join(max(0, end - time.monotonic()))

class _Conn(socketserver.StreamRequestHandler):
    timeout = 10
    def handle(self):
        if struct.unpack("3i", self.request.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))[1] != os.getuid(): return
        try: r = json.loads(self.rfile.readline(20_000)); assert isinstance(r, dict)
        except (ValueError, AssertionError, OSError): return
        try: self.wfile.write(json.dumps(self.server.runner.handle(r)).encode() + b"\n")
        except OSError: pass
class _Server(socketserver.ThreadingMixIn, socketserver.UnixStreamServer): daemon_threads = True

def path(cfg): return os.path.join(cfg.dir, "portal", "portal.sock")
def serve(cfg, runner=None):
    r = runner or Runner(cfg); p = path(cfg)
    if os.path.exists(p): os.unlink(p)
    old = os.umask(0o177); s = _Server(p, _Conn); os.umask(old); s.runner = r; return s
