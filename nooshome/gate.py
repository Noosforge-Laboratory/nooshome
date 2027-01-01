"""The Telegram bot's way into the web server: a private Unix socket for this user only.
It calls the same functions as the browser does, as the Owner, but only those on the list below.
Terminals, accounts, passwords, network ports and settings are not on it, so the bot cannot reach them."""
import json, os, re, socket, socketserver, struct, sys
from . import web
from .actions import Denied
from .adguard import AdGuardError
from .agents import AgentError
from .helper import Refused
from .i18n import L

ALLOW = [(m, re.compile(p)) for m, p in (
    ("GET", r"/api/(state|history|traffic|speed|connections|procs|events|incidents|story|logs|working|bots|desk|portal)"),
    ("GET", r"/api/portal/[a-z][a-z0-9-]{1,30}/logs"), ("GET", r"/api/plan/[0-9a-f]{32}"),
    ("POST", r"/api/plan(/[0-9a-f]{32}/run)?"), ("POST", r"/api/power/cancel"), ("POST", r"/api/incidents/\d{1,12}/ack"), ("POST", r"/api/silences"), ("POST", r"/api/backup"),
    ("POST", r"/api/portal/[a-z][a-z0-9-]{1,30}/(approve|refuse|start|stop|redeploy)"))]

class Asker:
    """Stands in for the HTTP request. There is no browser, so there is no address, cookie or header."""
    headers, cookie = {}, None
    def peer(self): return "telegram"
    def later(self, f): import threading; threading.Thread(target=f, daemon=True).start()

def ask(app, r):
    method, path = str(r.get("method")), str(r.get("path")); q, b = r.get("query") or {}, r.get("body") or {}
    if not any(m == method and rx.fullmatch(path) for m, rx in ALLOW): return {"error": L("Bot không được dùng mục này", "The bot may not use this")}
    u = app.db.one("SELECT id,name,role FROM users WHERE role='owner' AND disabled=0 ORDER BY id LIMIT 1")
    if not u: return {"error": L("Chưa có tài khoản Owner", "There is no Owner account yet")}
    u = {**u, "name": u["name"] + " · Telegram", "sid": "", "csrf": ""}
    for m, rx, role, f in web.ROUTES:
        g = rx.match(path) if m == method else None
        if not g: continue
        try: return {"result": f(Asker(), app, u, {str(k): str(v) for k, v in q.items()}, b, **g.groupdict())}
        except (web.Bad, Denied, Refused, AdGuardError, AgentError) as e: return {"error": str(e)}
        except (KeyError, TypeError, ValueError, AttributeError) as e: print("gate", path, type(e).__name__, file=sys.stderr); return {"error": L("Dữ liệu gửi lên không hợp lệ", "The data sent is not valid")}
        except Exception as e: print("gate", path, type(e).__name__, file=sys.stderr); return {"error": L("NoosHome gặp lỗi nội bộ", "NoosHome hit an internal error")}
    return {"error": L("Không có đường dẫn này", "No such path")}

class _Conn(socketserver.StreamRequestHandler):
    timeout = 10
    def handle(self):
        if struct.unpack("3i", self.request.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))[1] != os.getuid(): return
        try: r = json.loads(self.rfile.readline(100_000)); assert isinstance(r, dict)
        except (ValueError, AssertionError, OSError): return
        try: self.wfile.write(json.dumps(ask(self.server.app, r)).encode() + b"\n")
        except OSError: pass
class _Server(socketserver.ThreadingMixIn, socketserver.UnixStreamServer): daemon_threads = True

def path(cfg): return os.path.join(cfg.dir, "bot", "gate.sock")
def serve(app, p=None):
    p = p or path(app.cfg); os.makedirs(os.path.dirname(p), mode=0o700, exist_ok=True)
    if os.path.exists(p): os.unlink(p)
    old = os.umask(0o177); s = _Server(p, _Conn); os.umask(old); s.app = app; return s
