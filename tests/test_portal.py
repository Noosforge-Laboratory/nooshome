"""The portal runner with stand-ins for docker and gh, a small WebSocket server and the real door.py. No network, no containers."""
import base64, contextlib, errno, fcntl, hashlib, http.server, io, json, os, re, socket, stat, struct, subprocess, sys, tarfile, tempfile, threading, time, tomllib, unittest
from util import *
from nooshome import portal
from nooshome.helper import Client as Sock, DockerHTTP, Refused
TOML = '[app]\nkind = "node"\nstart = "node server.js"\n'
SHA = lambda c: c * 40
DOCKER = r'''#!@PY@ -ISXpycache_prefix=@PYC@
import json, os, signal, subprocess, sys
D = "@D@"; a = sys.argv[1:]; open(D + "/calls", "a").write(json.dumps(a) + "\n")
if a[:2] != ["--context", "default"] or os.path.exists(D + "/down"): sys.exit(1)
a = a[2:]; box = D + "/box/"; os.makedirs(box, exist_ok=True); every = lambda: [json.load(open(box + f)) for f in sorted(os.listdir(box))]
opt = lambda k: [a[i + 1] for i, x in enumerate(a[:-1]) if x == k]
mode = open(D + "/mode").read()
if a[0] == "ps":
    want = [f.removeprefix("label=") for f in opt("--filter")]
    for c in every():
        l = dict(x.split("=", 1) for x in c["labels"])
        if all(f in c["labels"] for f in want): print("|".join((c["id"], c["state"], l.get("nooshome.portal.run", ""), l.get("nooshome.portal.part", ""))))
elif a[0] == "rm":
    for i in a[1:]:
        if i.startswith("-"): continue
        c = json.load(open(box + i)); os.unlink(box + i)
        if c.get("pid"):
            try: os.killpg(c["pid"], signal.SIGKILL)
            except ProcessLookupError: pass
elif a[0] == "logs": print("app says password=hunter2222 hello")
elif a[0] == "run":
    c = {"id": os.urandom(32).hex(), "labels": opt("--label"), "state": "running"}; part = c["labels"][-1].split("=")[1]; src = [m.split(",")[1].removeprefix("src=") for m in opt("--mount")]
    if part == "app" and mode == "dead": c["state"] = "exited"
    if part == "door":
        if mode == "dead": sys.exit(1)
        if mode != "mute": c["pid"] = subprocess.Popen([sys.executable, "-IXpycache_prefix=@PYC@", src[1], src[0] + "/s", open(D + "/port").read()], start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).pid
    save = lambda: (open(D + "/tmp" + c["id"], "w").write(json.dumps(c)), os.rename(D + "/tmp" + c["id"], box + c["id"]))
    if part.startswith("step"):
        p = subprocess.Popen(["sh", "-c", a[-1]], cwd=src[0], start_new_session=True); c["pid"] = p.pid; save(); r = p.wait()
        if os.path.exists(box + c["id"]): os.unlink(box + c["id"])
        sys.exit(r if r >= 0 else 137)
    save(); print(c["id"])
'''
GH = r'''#!@PY@ -ISXpycache_prefix=@PYC@
import base64, json, re, sys
D = "@D@"; a = sys.argv[1:]; open(D + "/gh-calls", "a").write(json.dumps(a) + "\n"); w = json.load(open(D + "/gh.json"))
if w.get("down"): sys.exit(1)
if "orgs/example-org/members" in a: print("11\n12"); sys.exit()
m = re.fullmatch(r"repos/example-org/([\w.-]+)/(commits/HEAD|contents/nooshome\.toml\?ref=\w+|tarball/(\w+))", a[1]); r = m and w["repos"].get(m[1])
if not r: sys.stderr.write("gh: Not Found (HTTP 404)"); sys.exit(1)
if m[2] == "commits/HEAD": print(json.dumps({"sha": r["sha"], "url": r.get("url", "https://github.com/example-org/%s/commit/%s" % (m[1], r["sha"])), "message": "Hello\x1b[31m", "author": "Linh", "at": "2026-12-01T00:00:00Z"}))
elif m[3]: sys.stdout.buffer.write(open(D + "/tar-" + m[3], "rb").read())
elif r["toml"] is None: sys.stderr.write("gh: Not Found (HTTP 404)"); sys.exit(1)
else: print(json.dumps({"type": "file", "size": 1, "content": base64.encodebytes(r["toml"].encode()).decode()}))
'''
def archive(path, files, top="example-org-x-abc"):
    """files: name -> text, or a TarInfo change. A name that starts with "=" is used as it is, without the top folder."""
    with tarfile.open(path, "w:gz") as t:
        d = tarfile.TarInfo(top); d.type = tarfile.DIRTYPE; d.mode = 0o755; t.addfile(d)
        for n, v in files:
            i = tarfile.TarInfo(n[1:] if n[0] == "=" else f"{top}/{n}"); i.mode = 0o644
            if isinstance(v, str): b = v.encode(); i.size = len(b); t.addfile(i, io.BytesIO(b))
            else:
                for k, x in v.items(): setattr(i, k, x)
                t.addfile(i)
class WS:
    """The other end of the line."""
    def __init__(self, accept=None):
        self.l = socket.create_server(("127.0.0.1", 0)); self.url = f"http://127.0.0.1:{self.l.getsockname()[1]}"; self.heads, self.got, self.c, self.accept, self.pings, self.new = [], [], None, accept, 0, threading.Condition(); threading.Thread(target=self.serve, daemon=True).start()
    def serve(self):
        while True:
            try: c, _ = self.l.accept()
            except OSError: return
            f = c.makefile("rb"); h = b""
            while not h.endswith(b"\r\n\r\n") and (x := f.readline()): h += x
            if b"Sec-WebSocket-Key" not in h: c.close(); continue             # another test that runs now may be looking for its own server on this port
            h = h.decode(); k = re.search(r"Sec-WebSocket-Key: (\S+)", h)[1]; ok = self.accept or base64.b64encode(hashlib.sha1((k + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()).decode()
            c.sendall(f"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: {ok}\r\n\r\n".encode())
            with self.new: self.heads.append(h); self.c = c; self.new.notify_all()
            try:
                while True:
                    a, b = f.read(2); n = b & 127; assert b & 128, "client frames must be masked"
                    if n > 125: n = int.from_bytes(f.read(2 if n == 126 else 8), "big")
                    key = f.read(4); d = portal.mask(f.read(n), key); op = a & 15
                    with self.new:
                        if op == 1 and d == b"ping": self.pings += 1; self.frame(b"pong")
                        else: self.got.append((op, json.loads(d) if op == 1 else d))
                        self.new.notify_all()
            except (ValueError, OSError): pass
    def frame(self, d, op=1, fin=True): n = len(d); self.c.sendall(bytes([(128 if fin else 0) | op]) + (bytes([n]) if n < 126 else b"\x7e" + struct.pack(">H", n) if n < 65536 else b"\x7f" + struct.pack(">Q", n)) + d)
    def say(self, **m): self.frame(json.dumps(m).encode())
    def wait(self, f, n=15):
        end = time.time() + n
        with self.new:
            while not (r := f()):
                if time.time() > end: raise AssertionError(f"nothing came; got {str(self.got)[-600:]}")
                self.new.wait(.2)
            return r
    def msg(self, **want): return self.wait(lambda: next((m for o, m in self.got if o == 1 and all(m.get(k) == v for k, v in want.items())), None))
    def answer(self, i):
        l = self.wait(lambda: (x := [m for o, m in self.got if o == 1 and m["t"] == "res" and m["id"] == i]) and (x[-1].get("error") or not x[-1].get("more")) and x); return l[0], b"".join(base64.b64decode(m.get("body", "")) for m in l), l
    def close(self):
        with contextlib.suppress(OSError): self.l.shutdown(socket.SHUT_RDWR)       # closing alone does not wake a thread that waits in accept
        self.l.close()
        if self.c: self.c.close()

class Case(unittest.TestCase):
    """An exception that ends a thread fails the test, instead of only being printed."""
    def run(self, result=None):
        self.lost, old = [], threading.excepthook; threading.excepthook = lambda a: (self.lost.append(repr(a.exc_value)), old(a))
        try: return super().run(result)
        finally: threading.excepthook = old
    def tearDown(self): self.assertEqual(self.lost, [])
class Files(Case):
    def setUp(self): t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup); self.d = t.name
    def tar(self, *files, **k): p = self.d + "/a.tgz"; archive(p, files, **k); to = f"{self.d}/out{secrets.token_hex(3)}"; portal.unpack(p, to); return to
    def test_unpack(self):
        d = self.tar(("nooshome.toml", TOML), ("src/a.js", "1"), ("bin/run", {"type": tarfile.DIRTYPE}), ("src/link", {"type": tarfile.SYMTYPE, "linkname": "../nooshome.toml"}))
        self.assertEqual((open(d + "/src/a.js").read(), os.readlink(d + "/src/link"), sorted(os.listdir(d))), ("1", "../nooshome.toml", ["bin", "nooshome.toml", "src"])); self.assertEqual(portal.tree_manifest(d)["start"], "node server.js")
    def test_unsafe_archives(self):
        link = lambda to, t=tarfile.SYMTYPE: {"type": t, "linkname": to}
        for files in ([("../x", "1")], [("a/../../x", "1")], [("=/etc/x", "1")], [("=other/x", "1")], [("l", link("/etc/passwd"))], [("l", link("../x"))], [("a/l", link("../../x"))], [("l", link("a/../../x"))],
                      [("l", link("sub")), ("l/x", "1")], [("l", link(".")), ("l", "1")], [("a", "1"), ("a", "2")], [("a", "1"), ("a/b", "2")], [("a/b", "1"), ("a", link("."))], [("a", "1"), ("h", link("example-org-x-abc/a", tarfile.LNKTYPE))], [("f", {"type": tarfile.FIFOTYPE})], [("d", {"type": tarfile.CHRTYPE})]):
            with self.assertRaises(Refused, msg=files): self.tar(*files)
        self.assertEqual([f for f in os.listdir(self.d) if not f.startswith(("out", "a.tgz"))], [])
    def test_limits(self):
        old = portal.TREE_CAP, portal.ENTRIES; self.addCleanup(lambda: (setattr(portal, "TREE_CAP", old[0]), setattr(portal, "ENTRIES", old[1]))); portal.TREE_CAP, portal.ENTRIES = 1000, 5
        with self.assertRaises(Refused): self.tar(("a", "x" * 1001))
        with self.assertRaises(Refused): self.tar(*[(f"f{i}", "") for i in range(5)])
        open(self.d + "/bad", "wb").write(b"\x1f\x8b\x08\0nonsense")
        with self.assertRaises(Refused): portal.unpack(self.d + "/bad", self.d + "/o")
        with self.assertRaises(Refused): portal.Capped(io.BytesIO(b"x" * 9), 5).read(6)
    def test_wipe(self):
        """Closed folders, links to the outside, a socket and a tree deeper than any path may be."""
        os.mkdir(self.d + "/keep"); open(self.d + "/keep/f", "w").close(); os.chmod(self.d + "/keep", 0o755); os.makedirs(self.d + "/b/t/shut/in"); os.symlink(self.d + "/keep", self.d + "/b/t/shut/link"); os.symlink(self.d + "/keep", self.d + "/b/link"); os.chmod(self.d + "/b/t/shut/in", 0); os.chmod(self.d + "/b/t/shut", 0)
        s = socket.socket(socket.AF_UNIX); s.bind(self.d + "/b/t/s"); s.close(); fd = os.open(self.d + "/b/t", os.O_RDONLY)
        for i in range(1500):
            try: os.mkdir("deep-folder", dir_fd=fd)
            except OSError as e:                                # AppArmor in a container refuses paths over 4096 bytes: go as deep as it allows
                if e.errno != errno.ENAMETOOLONG or i < 300: raise
                break
            n = os.open("deep-folder", os.O_RDONLY, dir_fd=fd); os.close(fd); fd = n
        os.close(fd); os.chmod(self.d + "/b/t", 0); portal.wipe(self.d + "/b", "t"); portal.wipe(self.d + "/b", "link"); portal.wipe(self.d + "/b", "gone"); self.assertEqual((os.listdir(self.d + "/b"), os.listdir(self.d + "/keep"), stat.S_IMODE(os.stat(self.d + "/keep").st_mode)), ([], ["f"], 0o755))
        for bad in ("", ".", "..", "a/b", "../keep"): self.assertRaises(ValueError, portal.wipe, self.d + "/b", bad)
    def test_manifest_file_is_never_a_link(self):
        os.mkdir(self.d + "/t"); open(self.d + "/secret", "w").write(TOML); os.symlink("../secret", self.d + "/t/nooshome.toml"); self.assertRaises(Refused, portal.tree_manifest, self.d + "/t")
        os.unlink(self.d + "/t/nooshome.toml"); os.mkfifo(self.d + "/t/nooshome.toml"); self.assertRaises(Refused, portal.tree_manifest, self.d + "/t")
        os.mkdir(self.d + "/t/real"); os.symlink("/", self.d + "/t/dist"); self.assertRaises(OSError, portal.inside, self.d + "/t", "dist", os.O_RDONLY | os.O_DIRECTORY); self.assertRaises(OSError, portal.inside, self.d + "/t", "dist/etc", os.O_RDONLY | os.O_DIRECTORY); os.close(portal.inside(self.d + "/t", "real", os.O_RDONLY | os.O_DIRECTORY))
    def test_manifest(self):
        self.assertEqual(portal.manifest('[app]\nkind="static"\nfolder="dist/x/"\nbuild=["npm run build"]')["folder"], "dist/x"); self.assertEqual(portal.manifest('[app]\nkind="static"')["folder"], ".")
        for bad in ("", "x", "[app]", "[app]\nkind='php'", "[app]\nkind='node'", "[app]\nkind='node'\nstart=''", "[app]\nkind='node'\nstart=5", TOML + "color='x'", TOML + "[more]\na=1", TOML + "folder='x'", "[app]\nkind='static'\nstart='x'", TOML + "install='npm ci'", TOML + "install=['']", TOML + f"install={['a'] * 11}", TOML + f"build=['{'a' * 501}']",
                    TOML + 'build=["a\\u0000b"]', TOML + 'build=["a\\nb"]', "[app]\nkind='static'\nfolder='../x'", "[app]\nkind='static'\nfolder='a/../b'", "[app]\nkind='static'\nfolder='/etc'", "[app]\nkind='static'\nfolder=''", "app=1", TOML + "#" * 9000, b"\xff\xfe"):
            with self.assertRaises(Refused, msg=bad): portal.manifest(bad)
    def test_words(self):
        for f, good, bad in ((portal.is_name, ["ab", "a-1"], ["a", "A1", "-a", "ab\n", "a" * 32, "a_b", None, "../x"]), (portal.is_repo, ["a", "My.Repo-1"], ["", ".", "..", ".github", "a/b", "-a", "a b", "a\n", "a?x", 5]), (portal.is_sha, [SHA("a")], ["a" * 39, SHA("a") + "\n", SHA("g"), None])):
            for x in good: self.assertTrue(f(x), x)
            for x in bad: self.assertFalse(f(x), x)
        self.assertEqual(portal.portal_url("https://p.example.dev/"), (True, "p.example.dev", 443)); self.assertEqual(portal.portal_url("http://localhost:8080"), (False, "localhost", 8080))
        for u in ("", "http://p.example", "https://a@b", "https://a/x", "https://a\r\nX: y", "ws://a", "https://a:99999"): self.assertRaises(Refused, portal.portal_url, u)
        self.assertEqual(list(portal.clean_headers([["A", "b"], ["A", "b\r\nX: y"], ["A\n", "b"], ["a b", "c"], ["A"], "xy", ["K", 5], ["K", "ư"]])), [("A", "b")])

class Lines(Case):
    """The WebSocket client by itself."""
    def line(self, **k): w = WS(**k); self.addCleanup(w.close); l = portal.Line(w.url, "k" * 40, 5); self.addCleanup(l.close); return w, l
    def run_line(self, l, **k):
        got, end, stop = [], [], threading.Event(); self.addCleanup(stop.set)
        def go():
            try: l.run(got.append, lambda: None, stop, **k)
            except (portal.LineError, OSError) as e: end.append(e)
        t = threading.Thread(target=go, daemon=True); t.start(); return got, end, t
    def test_handshake(self):
        w, l = self.line(); w.wait(lambda: w.heads); self.assertIn("GET /link HTTP/1.1\r\n", w.heads[0]); self.assertIn("Authorization: Bearer " + "k" * 40 + "\r\n", w.heads[0])
        bad = WS(accept="bm90IHRoaXM="); self.addCleanup(bad.close); self.assertRaises(portal.LineError, portal.Line, bad.url, "k", 5)
        h = FakeHTTP(lambda *a: (403, {})); self.addCleanup(h.close)
        with self.assertRaisesRegex(portal.LineError, "403"): portal.Line(h.url, "k", 5)
    def test_fragments_and_large_frames(self):
        w, l = self.line(); w.wait(lambda: w.c); got, end, t = self.run_line(l); big = "ầ" * 1_500_000
        w.frame("chà".encode()[:3], 1, False); w.frame(b"hi", 9); w.frame("chà".encode()[3:], 0, False); w.frame(b"o", 0); w.frame(big.encode()); w.frame(b"last")
        for _ in range(100):
            if len(got) == 3: break
            time.sleep(.1)
        self.assertEqual(got, ["chào", big, "last"]); w.wait(lambda: (10, b"hi") in w.got)
        out = [json.dumps({"n": i, "x": "y" * n}) for i, n in enumerate((0, 100, 300, 70_000, 3_000_000))]
        for x in out: self.assertTrue(l.send(x))
        w.wait(lambda: sum(o == 1 for o, _ in w.got) == 5); self.assertEqual([m for o, m in w.got if o == 1], [json.loads(x) for x in out]); self.assertEqual(end, [])
        w.frame(struct.pack(">H", 4000), 8); t.join(5); self.assertIn("4000", str(end[0])); l.close(); self.assertFalse(l.send("x"))
    def test_bad_frames_end_the_line(self):
        for raw in (b"\x81\x80\0\0\0\0", b"\xc1\x01a", b"\x80\x01a", b"\x82\x01a", b"\x81\x01\xff", b"\x81\x7f" + struct.pack(">Q", portal.FRAME + 1), b"\x09\x01a", b"\x01\x01a\x81\x01a"):
            w, l = self.line(); w.wait(lambda: w.c); got, end, t = self.run_line(l); w.c.sendall(raw); t.join(5); self.assertTrue(end and isinstance(end[0], portal.LineError), raw); self.assertEqual(got, [])
    def test_ping_and_silence(self):
        w, l = self.line(); w.wait(lambda: w.c); got, end, t = self.run_line(l, ping=.2, quiet=1); w.wait(lambda: w.pings >= 3); self.assertEqual(end, []); w.frame = lambda *a, **k: None; t.join(6); self.assertIn("silent", str(end[0]))

class Run(Case):
    """The whole runner."""
    def setUp(self):
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup); self.d = t.name; self.gh = {"repos": {}}; self.write("mode", "ok"); self.save_gh(); self.cfg = Config(self.d + "/data")
        for n, s in (("docker", DOCKER), ("gh", GH)): p = self.write(n, s.replace("@PY@", sys.executable).replace("@PYC@", sys.pycache_prefix or self.d + "/pyc").replace("@D@", self.d)); os.chmod(p, 0o700)
        self.cfg.data["portal"].update(org="example-org", lock_file=self.d + "/lock/heavy"); self.cfg.set_secret("portal_key", "k" * 48); self.seen = []
        class H(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"
            def go(s):
                b = s.rfile.read(int(s.headers.get("Content-Length") or 0)); self.seen.append((s.command, s.path, s.headers.items(), b)); q = s.path.split("?")[0]
                if q == "/hang": time.sleep(3); return
                if q == "/cut": s.send_response(200); s.send_header("Content-Length", "100"); s.end_headers(); s.wfile.write(b"half"); s.close_connection = True; return
                r = {"/big": b"z" * 700_000, "/huge": b"z" * (21 << 20)}.get(q, b"hello " + b); s.send_response(200); s.send_header("Set-Cookie", "a=1"); s.send_header("Set-Cookie", "b=2"); s.send_header("Content-Length", str(len(r))); s.end_headers()
                with contextlib.suppress(OSError): s.wfile.write(r)
            do_GET = do_POST = go
            def log_message(s, *a): pass
        self.web = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H); self.web.daemon_threads = True; threading.Thread(target=self.web.serve_forever, daemon=True).start(); self.addCleanup(self.web.server_close); self.addCleanup(self.web.shutdown); self.write("port", str(self.web.server_port))
        self.r = self.runner(); self.addCleanup(self.clean)
    def clean(self): self.r.stop.set(); self.r.stop_all()
    def write(self, n, s):
        with open(f"{self.d}/{n}", "w") as f: f.write(s)
        return f"{self.d}/{n}"
    def save_gh(self): self.write("gh.json", json.dumps(self.gh))
    def commit(self, repo, c, toml=TOML, files=(), **k): self.gh["repos"][repo] = {"sha": SHA(c), "toml": toml, **k}; self.save_gh(); archive(f"{self.d}/tar-{SHA(c)}", [*([("nooshome.toml", toml)] if toml else []), ("server.js", "//"), *files])
    def runner(self):
        r = portal.Runner(self.cfg); r.docker_cmd, r.gh_cmd = (self.d + "/docker", "--context", "default"), (self.d + "/gh",); r.poll, r.health, r.grace, r.retry, r.step_max = .05, 3, 0, .05, 20; r.free_memory, r.free_disk = lambda: 8 << 30, lambda: 50 << 30; r.resolve = lambda h: ["93.184.216.34"]; return r
    def calls(self, word="run"): return [c[2:] for c in map(json.loads, open(self.d + "/calls")) if c[2] == word]
    def ask(self, i, verb="deploy", name="demo", repo="site", uid=11, login="linh", admin=False): s, n = self.r.ask({"t": "ask", "id": i, "verb": verb, "name": name, "repo": repo, "uid": uid, "login": login, "admin": admin}); return s, n.split("\x1f")[-1]
    def op(self, op, name="demo", **a):
        d = self.r.handle({"op": op, "name": name, **a}); return d["error"].split("\x1f")[-1] if "error" in d else d["result"]
    def live(self, name="demo", repo="site", c="a", i=1):
        self.commit(repo, c); self.assertEqual(self.ask(i, name=name, repo=repo)[0], "accepted"); self.assertEqual(self.op("approve", name, sha=SHA(c)), {"ok": True}); self.r.do_work(); a = self.r.apps[name]; self.assertEqual((a["status"], a["live"], a["error"]), ("running", True, "")); return a
    def boxes(self): return self.r.ps()

    def test_ask_is_checked(self):
        self.commit("site", "a")
        for k in ({"name": "../x"}, {"name": "Demo"}, {"name": None}, {"name": "demo\n"}, {"repo": ".."}, {"repo": "other/site"}, {"repo": "-X"}, {"verb": "remove"}, {"verb": ["deploy"]}, {"uid": True}, {"uid": "11"}, {"uid": -1}, {"login": "a b"}, {"login": None}): self.assertEqual(self.ask(1, **k)[0], "refused", k)
        self.assertEqual(self.r.apps, {}); self.assertFalse(os.path.exists(self.d + "/gh-calls")); self.assertIn("not in the org", self.ask(2, repo="none")[1])
        self.commit("bare", "b", None); self.assertIn("no nooshome.toml", self.ask(3, repo="bare")[1]); self.commit("odd", "c", TOML + "x=1"); self.assertIn("x cannot be used", self.ask(4, repo="odd")[1])
        self.commit("moved", "d", url="https://github.com/somebody/moved/commit/" + SHA("d")); self.assertIn("moved", self.ask(5, repo="moved")[1]); self.gh["down"] = True; self.save_gh(); self.assertEqual(self.ask(6)[0], "refused"); self.assertEqual(self.r.apps, {})
    def test_ask_twice_and_owner(self):
        self.commit("site", "a"); self.commit("two", "b"); first = self.ask(1); self.assertEqual(first, ("accepted", "Waiting for the Owner to approve it once")); n = len(open(self.d + "/gh-calls").readlines()); self.assertEqual(self.ask(1), first); self.assertEqual(len(open(self.d + "/gh-calls").readlines()), n, "an ask that comes again must not act again")
        self.assertIn("somebody else", self.ask(2, uid=12)[1]); self.assertIn("somebody else", self.ask(3, "stop", uid=12)[1]); self.assertIn("another repo", self.ask(4, repo="two")[1]); self.assertEqual(self.ask(5, uid=12, admin=True)[0], "accepted"); self.assertEqual(self.ask(6, uid=12, admin="yes")[0], "refused"); self.assertEqual(self.r.apps["demo"]["uid"], 11)
        self.assertIn("not approved", self.ask(7, "start")[1]); self.assertEqual(self.ask(1, "start", name="nope")[0], "refused", "the same number with other content is another ask"); self.r.do_work(); self.assertFalse(os.path.exists(self.d + "/calls"), "nothing may run before the Owner agrees")
        self.assertEqual(self.op("refuse"), {"ok": True}); self.assertEqual(self.r.apps["demo"]["status"], "refused"); self.assertEqual(self.ask(8)[0], "accepted"); self.assertEqual(self.r.apps["demo"]["status"], "waiting")
        self.assertEqual(self.runner().ask({"id": 8, "verb": "deploy", "name": "demo", "repo": "site", "uid": 11, "login": "linh"})[0], "accepted")
    def test_at_most_twenty(self):
        self.commit("site", "a")
        for i in range(20): self.assertEqual(self.ask(i, name=f"app-{i}")[0], "accepted")
        self.assertIn("20 apps", self.ask(50)[1]); self.op("refuse", "app-3"); self.assertEqual(self.ask(51)[0], "accepted"); self.assertNotIn("app-3", self.r.apps); self.assertEqual(len(self.r.apps), 20)
    def test_approval_is_for_one_commit(self):
        self.commit("site", "a"); self.ask(1); l = self.op("list")["apps"][0]; self.assertEqual((l["commit"]["sha"], l["manifest"], l["commit"]["message"], l["approved"]), (SHA("a"), TOML, "Hello[31m", False))
        self.assertIn("changed", self.op("approve", sha=SHA("b"))); self.assertIn("changed", self.op("approve")); self.commit("site", "b"); self.assertIn("changed", self.op("approve", sha=SHA("a"))); self.assertFalse(self.r.apps["demo"]["approved"]); self.assertEqual(self.op("list")["apps"][0]["commit"]["sha"], SHA("b"))
        self.commit("site", "c", TOML + "bad=1"); self.assertIn("cannot be used", self.op("approve", sha=SHA("b"))); self.commit("site", "b"); self.assertEqual(self.op("approve", sha=SHA("b")), {"ok": True}); self.commit("site", "c"); self.r.do_work(); self.assertEqual(self.r.apps["demo"]["sha"], SHA("b"), "exactly the approved commit runs, even when a newer one exists"); self.assertIn("already approved", self.op("approve", sha=SHA("c")))
        self.r.look_around(); self.r.do_work(); self.assertEqual(self.r.apps["demo"]["sha"], SHA("c"))
    def test_docker_locks(self):
        self.commit("site", "a", '[app]\nkind = "python"\ninstall = ["echo --privileged > got; echo token=abcdef123456"]\nbuild = ["echo built"]\nstart = "python app.py"\n')
        os.environ["GH_TOKEN"] = "ghp_" + "x" * 30; self.addCleanup(os.environ.pop, "GH_TOKEN"); self.r = self.runner(); self.ask(1); self.op("approve", sha=SHA("a")); self.write("mode", "ok"); d = self.r.docker_cmd
        self.r.docker, real = lambda *a, **k: subprocess.CompletedProcess(a, 0, "", "") if a[0] == "exec" else real(*a, **k), self.r.docker; self.r.do_work(); self.assertEqual(self.r.apps["demo"]["status"], "running", self.r.apps["demo"]["error"]); runs = self.calls(); part = lambda c: next(x for x in c if x.startswith("nooshome.portal.part=")).split("=")[1]; self.assertEqual([part(c) for c in runs], ["egress", "step1", "step2", "app", "door"])
        by = dict(zip((part(c) for c in runs), runs)); val = lambda c, k: [c[i + 1] for i, x in enumerate(c) if x == k]; me = f"{os.getuid()}:{os.getgid()}"
        for n, mem, cpu, pids in (("step1", "2g", "2", "512"), ("step2", "2g", "2", "512"), ("app", "512m", "1", "128"), ("door", "32m", "1", "128")):
            c = by[n]; cut = c.index(portal.PYTHON); c = c[:cut]; self.assertEqual([val(c, k) for k in ("--user", "--cap-drop", "--security-opt", "--memory", "--memory-swap", "--cpus", "--pids-limit", "--pull")], [[me], ["ALL"], ["no-new-privileges"], [mem], [mem], [cpu], [pids], ["never"]], n)
            for k in ("--read-only", "--init"): self.assertIn(k, c)
            for k in ("--privileged", "--cap-add", "-v", "-p", "--device", "--pid", "--ipc", "--restart"): self.assertNotIn(k, c)
            self.assertIn("nooshome.portal=1", val(c, "--label")); self.assertTrue(val(c, "--name")[0].startswith("noosapp-demo-")); self.assertNotIn("docker.sock", " ".join(c))
        egress = val(by["egress"], "--name")[0]; app = val(by["app"], "--name")[0]; self.assertEqual([val(by[n], "--network") for n in ("step1", "step2", "app", "door")], [["container:" + egress], ["none"], ["none"], ["container:" + app]])
        self.assertTrue(val(by["app"], "--mount")[0].endswith(",dst=/app,readonly")); self.assertTrue(val(by["door"], "--mount")[1].endswith("door.py,dst=/door.py,readonly")); self.assertIn("size=64m", val(by["app"], "--tmpfs")[0]); self.assertEqual(val(by["app"], "--log-opt"), ["max-size=1m", "max-file=1"]); self.assertEqual(by["app"][-3:], ["sh", "-c", "python app.py"]); self.assertLessEqual({"PORT=8080", "HOST=127.0.0.1", "BASE_PATH=/demo"}, set(val(by["app"], "-e")))
        self.assertEqual((val(by["egress"], "--cap-add"), val(by["egress"], "--cap-drop")), (["NET_ADMIN"], ["ALL"])); self.assertNotIn("ghp_", open(self.d + "/calls").read()); self.assertNotIn("GH_TOKEN", self.r.env); self.assertEqual(self.r.docker_cmd, d); self.assertEqual({p for *_, p in self.boxes()}, {"app", "door"})
        text = self.op("logs"); self.assertNotIn("abcdef123456", text); self.assertNotIn("hunter2222", text); self.assertIn("app says", text); self.assertIn("built", text); self.assertEqual(portal.Runner.docker_cmd, ("docker", "--context", "default"))
        s = self.r.app_args("demo", "ab", "/t", {"kind": "static", "folder": "dist", "start": ""}); self.assertEqual(s[-9:], [portal.PYTHON, "python3", "-m", "http.server", "8080", "--bind", "127.0.0.1", "-d", "/app/dist"])
    def test_failed_deploy_keeps_the_old_version(self):
        a = self.live(); old = dict(a["run"])
        self.commit("site", "b", TOML + 'build = ["mkdir -p shut/x; ln -s / shut/root; chmod 0 shut; echo broken; exit 3"]\n'); self.r.look_around(); self.r.do_work(); self.assertEqual((a["status"], a["live"], a["sha"], a["run"]["rid"]), ("running", True, SHA("a"), old["rid"])); self.assertIn("code 3", a["error"]); self.assertIn("broken", self.op("logs"))
        self.assertEqual(os.listdir(self.r.path("apps", "demo")), [old["tree"]]); n = len(self.calls()); self.r.look_around(); self.assertIsNone(a["job"], "a commit that failed is not tried again by itself")
        self.write("mode", "dead"); self.commit("site", "c"); self.r.look_around(); self.r.do_work(); self.assertEqual((a["live"], a["run"]["rid"]), (True, old["rid"])); self.assertIn("ended right after", a["error"]); self.write("mode", "mute"); self.r.health = .5; self.commit("site", "d"); self.r.look_around(); self.r.do_work(); self.assertIn("did not answer", a["error"]); self.assertEqual({r for _, _, r, _ in self.boxes()}, {old["rid"]})
        self.write("mode", "ok"); self.commit("site", "e"); self.r.look_around(); self.r.do_work(); self.assertEqual((a["sha"], a["error"], a["live"]), (SHA("e"), "", True)); self.assertEqual({r for _, _, r, _ in self.boxes()}, {a["run"]["rid"]}); self.assertEqual(os.listdir(self.r.path("apps", "demo")), [a["run"]["tree"]]); self.assertEqual(os.listdir(self.r.path("door")), [a["run"]["rid"]]); self.assertGreater(len(self.calls()), n)
    def test_first_failure_and_bad_repo(self):
        self.commit("site", "a", '[app]\nkind="static"\nfolder="dist"\nbuild=["ln -s /etc dist"]\n'); self.ask(1); self.op("approve", sha=SHA("a")); self.r.do_work(); a = self.r.apps["demo"]; self.assertEqual((a["status"], a["live"]), ("failed", False)); self.assertIn("no folder dist", a["error"]); self.assertIn(portal.NODE, self.calls()[0]); self.assertEqual(self.boxes(), []); self.r.reconcile(); self.assertEqual(a["status"], "failed")
        self.commit("site", "b", files=[("x", {"type": tarfile.SYMTYPE, "linkname": "/etc/passwd"})]); self.r.look_around(); self.r.do_work(); self.assertIn("unsafe", a["error"]); self.commit("site", "c"); os.unlink(f"{self.d}/tar-{SHA('c')}"); self.r.look_around()
        for _ in range(30):
            self.r.do_work()
            if not a["job"]: break
            time.sleep(.05)
        self.assertEqual((a["status"], a["failed"]), ("failed", SHA("c"))); self.assertIn("could not be downloaded", a["error"])
    def test_running_limit(self):
        self.live("one", "r1", "a", 1); self.live("two", "r2", "b", 2); self.commit("r3", "c"); self.ask(3, name="three", repo="r3"); self.op("approve", "three", sha=SHA("c")); self.r.do_work(); t = self.r.apps["three"]; self.assertEqual((t["status"], t["live"]), ("queued", False)); self.assertIn("already running", t["error"])
        self.op("stop", "three"); self.assertIn("already running", self.op("redeploy", "three")); self.assertIn("already running", self.ask(4, "start", name="three", repo="r3")[1]); self.op("stop", "one"); self.r.reconcile(); self.assertEqual({r for _, _, r, _ in self.boxes()}, {self.r.apps["two"]["run"]["rid"]}); self.assertEqual(self.ask(5, "start", name="three", repo="r3")[0], "accepted"); self.r.do_work(); self.assertTrue(t["live"]); self.assertIn("already running", self.op("start", "one"))
        self.r.max = 1; self.r.reconcile(); self.assertEqual(sum(a["live"] for a in self.r.apps.values()), 2, "what runs is left alone")
    def test_restart_after_a_crash(self):
        a = self.live(); rid = a["run"]["rid"]; self.r.docker("rm", "-f", *[i for i, _, _, p in self.boxes() if p == "app"]); self.r.reconcile(); self.assertTrue(a["live"]); self.assertNotEqual(a["run"]["rid"], rid); self.assertEqual(len(self.boxes()), 2)
        self.write("mode", "dead"); self.r.drop([i for i, *_ in self.boxes()])
        for _ in range(6): self.r.reconcile()
        self.assertEqual((a["status"], a["live"]), ("failed", False)); self.assertIn("5 times", a["error"]); n = len(self.calls()); self.r.reconcile(); self.assertEqual(len(self.calls()), n); self.write("mode", "ok"); self.assertEqual(self.op("start"), {"ok": True}); self.r.reconcile(); self.assertEqual((a["status"], a["live"]), ("running", True))
        self.write("down", ""); self.r.loop(self.r.reconcile, self.r.stop.set); os.unlink(self.d + "/down"); self.assertTrue(a["live"], "an engine that does not answer says nothing about the app")
    def test_stop_remove_and_strangers(self):
        self.live(); other = self.d + "/box/" + "f" * 64; self.write("box/" + "f" * 64, json.dumps({"id": "f" * 64, "labels": ["nooshome.portal=1", "nooshome.portal.home=another", "nooshome.portal.run=zz"], "state": "running"})); os.makedirs(self.r.path("apps", "ghost", "x")); os.symlink(self.d, self.r.path("apps", "ghost", "y")); self.write("precious", "1")
        self.ask(2, "stop"); self.r.reconcile(); self.assertEqual((self.boxes(), self.r.apps["demo"]["status"]), ([], "stopped")); self.assertTrue(os.path.exists(other)); self.assertEqual(os.listdir(self.r.path("apps")), ["demo"]); self.op("start"); self.r.reconcile(); self.assertTrue(self.r.apps["demo"]["live"])
        self.assertEqual(self.op("remove", "../../x"), "App not found"); self.assertEqual(self.op("remove"), {"ok": True}); self.r.reconcile(); self.assertEqual((self.boxes(), [os.listdir(self.r.path(x)) for x in ("apps", "door", "logs", "tmp")]), ([], [[], [], [], []])); self.assertTrue(os.path.exists(self.d + "/precious")); self.assertTrue(os.path.exists(other))
    def test_stop_while_building(self):
        self.commit("site", "a", TOML + 'build = ["sleep 60"]\n'); self.ask(1); self.op("approve", sha=SHA("a")); t = threading.Thread(target=self.r.do_work); t.start()
        for _ in range(100):
            if any(p == "step1" for *_, p in self.boxes()): break
            time.sleep(.05)
        self.assertEqual(self.r.apps["demo"]["status"], "building"); self.op("stop"); t.join(8); self.assertFalse(t.is_alive()); self.assertEqual((self.boxes(), self.r.apps["demo"]["status"], os.listdir(self.r.path("apps", "demo"))), ([], "stopped", []))
    def test_waits_for_the_shared_lock_and_memory(self):
        self.commit("site", "a", TOML + 'build = ["true"]\n'); self.ask(1); self.op("approve", sha=SHA("a")); os.makedirs(self.d + "/lock"); fd = os.open(self.d + "/lock/heavy", os.O_RDWR | os.O_CREAT); fcntl.flock(fd, fcntl.LOCK_EX); a = self.r.apps["demo"]; t = threading.Thread(target=self.r.do_work); t.start()
        def note(w):
            for _ in range(100):
                if w in a["error"]: return self.assertEqual(a["status"], "queued")
                time.sleep(.05)
            self.fail((w, a["error"]))
        note("another heavy job"); self.r.free_memory = lambda: 1 << 30; os.close(fd); note("free memory"); fd = os.open(self.d + "/lock/heavy", os.O_RDWR); fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB); os.close(fd); self.r.free_disk = lambda: 5 << 30; self.r.free_memory = lambda: 8 << 30; note("disk"); self.r.free_disk = lambda: 50 << 30; t.join(10); self.assertEqual(a["status"], "running")
    def request(self, ws, i, path="/", method="GET", app="demo", headers=(), body=b""): ws.say(t="req", id=i, app=app, method=method, path=path, headers=list(headers), body=base64.b64encode(body).decode()); return ws.answer(i)
    def test_line_and_requests(self):
        """Everything together: the line, an approved app, the real door.py and an HTTP server behind it."""
        ws = WS(); self.addCleanup(ws.close); self.r.url = ws.url; self.commit("site", "a"); self.r.start(); s = ws.msg(t="state"); self.assertEqual(s["state"]["limits"], {"running": 2, "memory_mb": 512}); ws.wait(lambda: any(m.get("members") == [11, 12] for _, m in ws.got)); ws.say(t="ask", id=7, verb="deploy", name="demo", repo="site", uid=11, login="linh", admin=False); self.assertEqual(ws.msg(t="ask", id=7)["state"], "accepted")
        srv = portal.serve(self.cfg, self.r); threading.Thread(target=srv.serve_forever, daemon=True).start(); self.addCleanup(srv.server_close); self.addCleanup(srv.shutdown); c = Sock(portal.path(self.cfg)); self.assertEqual(stat.S_IMODE(os.stat(portal.path(self.cfg)).st_mode), 0o600); self.assertTrue(c.call("list")["connected"]); c.call("approve", name="demo", sha=SHA("a")); ws.wait(lambda: any(m["t"] == "state" and [a["live"] for a in m["state"]["apps"]] == [True] for _, m in ws.got if isinstance(m, dict)))
        r, b, _ = self.request(ws, "r1", "/hi?x=1&y=%20", "POST", headers=[["X-Noos-User", "linh"], ["X-Bad", "a\r\nX-Evil: 1"], ["Host", "evil"], ["X-Forwarded-Proto", "http"], ["Accept-Encoding", "br"], ["Content-Length", "9999"], ["Transfer-Encoding", "chunked"]], body=b"\0body"); self.assertEqual((r["status"], b), (200, b"hello \0body")); self.assertEqual([v for k, v in r["headers"] if k == "Set-Cookie"], ["a=1", "b=2"])
        m, p, h, b = next(x for x in self.seen if x[0] == "POST"); h = [(k.lower(), v) for k, v in h]; self.assertEqual((p, b, sorted(h)), ("/hi?x=1&y=%20", b"\0body", sorted([("host", "app.internal"), ("x-noos-user", "linh"), ("x-forwarded-proto", "https"), ("x-forwarded-prefix", "/demo"), ("accept-encoding", "identity"), ("connection", "close"), ("content-length", "5")])))
        _, b, l = self.request(ws, "r2", "/big"); self.assertEqual((len(b), len(l), max(len(base64.b64decode(m["body"])) for m in l), [m["more"] for m in l]), (700_000, 3, portal.PART, [True, True, False])); self.assertTrue(all("status" not in m for m in l[1:]))
        for i, k in enumerate(({"path": "/cut"}, {"path": "/huge"}, {"app": "nope"}, {"app": "../demo"}, {"path": "x"}, {"path": "/a b"}, {"path": "/a\r\nX: y"}, {"method": "CONNECT"}, {"method": "GET\r\n"})): self.assertTrue(self.request(ws, f"e{i}", **k)[2][-1].get("error"), k)
        t = time.time(); out = []; self.r.request(type("L", (), {"send": lambda s, x: out.append(json.loads(x)) or True})(), {"id": "s", "app": "demo", "method": "GET", "path": "/hang", "body": ""}, 1); self.assertTrue(out[-1]["error"]); self.assertLess(time.time() - t, 2.5)
        ws.say(t="logs", id="g1", name="demo"); r, b, _ = ws.answer("g1"); self.assertIn(b"app says", b); self.assertNotIn(b"hunter2222", b); ws.say(t="logs", id="g2", name="zz"); self.assertTrue(ws.answer("g2")[0]["error"])
        ws.frame(b"{not json"); ws.frame(b"[1]"); ws.frame(b'{"t":"ask","id":"x"}'); n = len(ws.heads); ws.c.shutdown(socket.SHUT_RDWR); ws.wait(lambda: len(ws.heads) > n); ws.say(t="ask", id=7, verb="deploy", name="demo", repo="site", uid=11, login="linh", admin=False); ws.wait(lambda: sum(m["t"] == "ask" for o, m in ws.got if o == 1) == 2)
        text = json.dumps([m for o, m in ws.got if o == 1 and m["t"] == "state"]); import getpass
        for w in (socket.gethostname(), self.d, os.path.expanduser("~"), "k" * 48): self.assertNotIn(w, text)
        self.assertNotIn(f'"{getpass.getuser()}"', text); a = m = next(m for o, m in reversed(ws.got) if o == 1 and m["t"] == "state")["state"]; self.assertEqual((set(a), set(a["machine"]), set(a["apps"][0])), ({"machine", "limits", "apps", "ci"}, {"load", "memory", "disk", "at"}, {"name", "repo", "by", "uid", "status", "sha", "error", "public", "live", "at"}))
        self.r.close(); self.assertEqual(len(self.boxes()), 2, "the apps stay up when this process ends"); self.assertEqual(stat.S_IMODE(os.stat(self.r.file).st_mode), 0o600)
    def test_bad_request_takes_no_place(self):
        """A request that is refused early must not give back a place that belongs to another one."""
        self.live(); out = []; line = type("L", (), {"send": lambda s, x: out.append(json.loads(x)) or True})(); m = {"id": "x", "app": "demo", "method": "GET", "path": "/", "body": ""}; self.r.request(line, m); self.assertEqual(out[-1]["status"], 200); g, places = self.r.gates["demo"], 8
        for _ in range(3): g.acquire()
        for bad in ({"path": "no"}, {"method": "CONNECT"}, {"body": "*"}, {"path": "/cut"}): self.r.request(line, {**m, **bad}); self.assertTrue(out[-1]["error"]); self.assertEqual((g._value, self.r.busy._value), (places - 3, 16), bad)
        for _ in range(places - 3): g.acquire()
        self.r.request(line, m, .3); self.assertTrue(out[-1]["error"]); self.assertEqual((g._value, self.r.busy._value), (0, 16))
    def test_door(self):
        """Half-closed connections and a door with nothing behind it."""
        l = socket.create_server(("127.0.0.1", 0)); p = subprocess.Popen([sys.executable, "-I", portal.DEPLOY + "/door.py", self.d + "/s", str(l.getsockname()[1])]); self.addCleanup(lambda: (p.kill(), p.wait()))
        for _ in range(100):
            if os.path.exists(self.d + "/s"): break
            time.sleep(.05)
        time.sleep(.1); self.assertEqual(stat.S_IMODE(os.stat(self.d + "/s").st_mode), 0o600); c = socket.socket(socket.AF_UNIX); c.settimeout(5); c.connect(self.d + "/s"); s, _ = l.accept(); s.settimeout(5); c.sendall(b"ask"); c.shutdown(socket.SHUT_WR); self.assertEqual((s.recv(9), s.recv(9)), (b"ask", b"")); s.sendall(b"x" * 300_000); s.close(); n = 0
        while b := c.recv(65536): n += len(b)
        self.assertEqual(n, 300_000); c.close(); l.close(); c = socket.socket(socket.AF_UNIX); c.settimeout(5); c.connect(self.d + "/s"); self.assertEqual(c.recv(1), b""); c.close()
    def test_ci(self):
        home = self.d + "/home/.local/share/noosforge-ci/repos/"; old = os.environ["HOME"]; os.environ["HOME"] = self.d + "/home"; self.addCleanup(os.environ.update, HOME=old); ok = {"at": "2026-12-25T16:39:48+0700", "kind": "main", "results": {"x": ["success", "fine"]}}
        for n, d in (("example-org__good", {"last_main": SHA("a"), "checked": {SHA("a"): ok}}), ("example-org__red", {"last_main": SHA("c"), "checked": {SHA("b"): {**ok, "results": {"x": ["success", ""], "y": ["failure", ""]}}}}), ("example-org__none", {"last_main": "", "checked": {}}), ("example-org__broken", "["), ("other__x", {"last_main": SHA("a"), "checked": {SHA("a"): ok}})): os.makedirs(home + n); self.write(f"home/.local/share/noosforge-ci/repos/{n}/state.json", d if isinstance(d, str) else json.dumps(d))
        self.assertEqual(self.r.ci(), [{"repo": "good", "sha": SHA("a"), "ok": True, "at": 1798191588000}, {"repo": "red", "sha": SHA("b"), "ok": False, "at": 1798191588000}])
    def test_log_is_capped(self):
        self.live(); [self.r.log("demo", f"{i} " + "x y" * 1000) for i in range(400)]; t = time.time(); self.r.log("demo", "a" * 2_000_000 + "\n" + ("b" * 3999 + "\n") * 500 + ("a.b-" * 999 + "\n") * 100); self.assertLess(time.time() - t, 5, "a member must not be able to keep this process busy"); self.r.log("demo", f"at {self.r.dir}/apps secret=abcdefghij"); n = os.path.getsize(self.r.path("logs", "demo.log")); self.assertLessEqual(n, portal.LOG_CAP); t = self.op("logs"); self.assertIn("•••", t); self.assertNotIn(self.d, t); self.assertNotIn("abcdefghij", t)
    def test_commands(self):
        self.write("systemctl", f"#!/bin/sh\necho \"$@\" >> {self.d}/units\n"); os.chmod(self.d + "/systemctl", 0o700); root = os.path.dirname(portal.DEPLOY); env = {**os.environ, "PATH": self.d + ":" + os.environ["PATH"], "PYTHONDONTWRITEBYTECODE": "1"}; data = self.d + "/cli"
        def cli(*a): r = subprocess.run([sys.executable, "-m", "nooshome", "--data", data, *a], cwd=root, env=env, capture_output=True, text=True, timeout=20); return r.returncode, r.stdout, r.stderr
        self.assertNotEqual(cli("portal", "key")[0], 0); self.assertNotEqual(cli("portal", "enable")[0], 0); self.assertNotEqual(cli("portal-run")[0], 0); self.assertFalse(os.path.exists(self.d + "/units")); r = cli("portal", "enable", "--url", "https://portal.example/"); k = json.load(open(data + "/secrets.json"))["portal_key"]; self.assertGreaterEqual(len(k), 60); self.assertEqual(r[0], 0); self.assertNotIn(k, r[1] + r[2]); self.assertEqual(cli("portal", "key"), (0, k, "")); self.assertEqual(json.load(open(data + "/config.json"))["portal"]["url"], "https://portal.example")
        self.assertEqual(cli("portal", "enable", "--url", "https://portal.example")[0], 0); self.assertEqual(cli("portal", "key")[1], k); self.assertEqual(cli("portal", "disable")[0], 0); self.assertIn("disable --now nooshome-portal", open(self.d + "/units").read()); self.assertEqual({c[0] for c in map(lambda l: json.loads(l)[2:], open(self.d + "/calls"))}, {"ps"})
if __name__ == "__main__": unittest.main()
