import http.cookiejar, http.server, json, os, secrets, sys, tempfile, threading, time, unittest, urllib.request
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from nooshome import web
from nooshome.actions import Actions
from nooshome.auth import Auth
from nooshome.config import Config
from nooshome.db import Store
from nooshome.demo import DemoHelper, DemoSource
from nooshome.hub import Hub
PW = secrets.token_urlsafe(16)
class Client:
    def __init__(self, base): self.base, self.csrf, self.o = base, "", urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    def __call__(self, m, p, b=None, **h):
        r = urllib.request.Request(self.base + p, None if b is None else json.dumps(b).encode(), {"Origin": self.base, "Content-Type": "application/json", "X-CSRF": self.csrf, **{k.replace("_", "-"): v for k, v in h.items()}}, method=m)
        try:
            with self.o.open(r, timeout=20) as x: return x.status, json.loads(x.read())
        except urllib.error.HTTPError as e:
            with e: return e.code, json.loads(e.read() or b"{}")
    def login(self, n, pw=PW): r = self("POST", "/api/login", {"name": n, "password": pw}); self.csrf = self("GET", "/api/me")[1].get("csrf") or ""; return r
class AppCase(unittest.TestCase):
    """A real HTTP server with the demo source, so no test touches this machine's services."""
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.cfg = Config(self.tmp.name); self.db = Store(os.path.join(self.tmp.name, "nooshome.db")); self.auth = Auth(self.db); self.helper = DemoHelper(); self.src = DemoSource(); self.hub = Hub(self.cfg, self.db, self.helper, self.src); self.actions = Actions(self.hub, self.auth)
        self.app = web.App(self.cfg, self.db, self.auth, self.hub, self.actions); self.srv = web.Server(self.app, ("127.0.0.1", 0), ["127.0.0.1"]); threading.Thread(target=self.srv.serve_forever, daemon=True).start(); self.base = f"http://127.0.0.1:{self.srv.server_port}"
        for n, r in (("boss", "owner"), ("oper", "operator"), ("view", "viewer")): self.auth.create(n, PW, r)
        self.hub.put("facts", self.src.facts()); self.hub.do_host(); self.hub.do_docker(); self.hub.do_net(); self.hub.do_devices(); self.hub.do_adguard(); self.hub.do_router()
    def tearDown(self): self.srv.shutdown(); self.srv.server_close(); self.hub.stop.set(); time.sleep(.05); self.db.close(); self.tmp.cleanup()
    def user(self, n): c = Client(self.base); self.assertEqual(c.login(n)[0], 200); return c
    def wait(self, c, pid, n=200):
        for _ in range(n):
            r = c("GET", f"/api/plan/{pid}")[1]
            if r["status"] != "running": return r
            time.sleep(.05)
        self.fail("plan did not finish")
class FakeHTTP:
    def __init__(self, f):
        class H(http.server.BaseHTTPRequestHandler):
            def go(s): n = int(s.headers.get("Content-Length") or 0); code, d = f(s.command, s.path, s.rfile.read(n), s.headers); b = d if isinstance(d, bytes) else json.dumps(d).encode(); s.send_response(code); s.send_header("Content-Length", str(len(b))); s.end_headers(); s.wfile.write(b)
            do_GET = do_POST = go
            def log_message(s, *a): pass
        self.s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H); threading.Thread(target=self.s.serve_forever, daemon=True).start(); self.url = f"http://127.0.0.1:{self.s.server_port}"
    def close(self): self.s.shutdown(); self.s.server_close()
