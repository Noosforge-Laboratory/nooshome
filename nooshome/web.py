"""HTTP API, live stream and static files. No Docker socket and no proxying. Shells belong to the separate
terminal process (term.py); this file only decides who may reach it."""
import base64, binascii, getpass, gzip, ipaddress, json, mimetypes, os, queue, re, socket, ssl, sys, threading, time, traceback, urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from . import __version__, backup, cloud, dnsdiag, host, net, status, story, term, tokens, working
from .actions import Denied
from .adguard import AdGuardError
from .alerts import in_window
from .agents import AgentError
from .auth import ROLES, AuthError, Locked, hash_password
from .config import INTERVAL_MIN
from .db import RANGES
from .helper import Client as SocketClient, HelperDown, Refused
from .i18n import L
from .notify import discord_url
from .traffic import SPANS

WEB = os.environ.get("NOOSHOME_WEB") or os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web")
CSP = "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self'; connect-src 'self'; manifest-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
class Bad(Exception):
    def __init__(self, text, code=400): super().__init__(text); self.code = code
ROUTES = []
def route(method, path, role=None):
    def d(f): ROUTES.append((method, re.compile("^" + re.sub(r"<(\w+)>", r"(?P<\1>[\\w.@:-]{1,80})", path) + "$"), role, f)); return f
    return d
def num(v, low, high, name="value"):
    try: v = float(v)
    except (TypeError, ValueError): raise Bad(L(f"{name} không hợp lệ", f"Bad {name}"))
    if not low <= v <= high: raise Bad(L(f"{name} ngoài giới hạn", f"{name} is out of range"))
    return v
def text(v, limit, name="value"):
    if not isinstance(v, str) or len(v) > limit or re.search(r"[\x00-\x08\x0b-\x1f\x7f]", v): raise Bad(L(f"{name} không hợp lệ", f"Bad {name}"))
    return v.strip()

class App:
    def __init__(self, cfg, db, auth, hub, actions): self.cfg, self.db, self.auth, self.hub, self.actions, self.streams, self.tests, self.slow = cfg, db, auth, hub, actions, 0, {}, threading.BoundedSemaphore(4); self.lan = None; self.lan_error = None; self.lan_lock = threading.RLock(); self.open_terms, self.watching = {}, 0; self.terms = SocketClient(term.path(cfg)); self.portal = SocketClient(os.path.join(cfg.dir, "portal", "portal.sock")); self.working = working.Working()
    def lan_start(self):
        with self.lan_lock:
            if not self.lan: self._lan_open()
    def _lan_open(self):
        from .agents import make_cert
        n = self.cfg["lan"]; crt, key, tag = (os.path.join(self.cfg.dir, "lan." + x) for x in ("crt", "key", "addr")); before, self.lan_error = self.lan_error, None
        try:
            if not os.path.exists(crt) or not os.path.exists(tag) or open(tag).read() != n["address"]:
                make_cert(self.cfg.dir, "lan", [n["address"]])
                with open(tag, "w") as f: f.write(n["address"])
            self.lan = Server(self, (n["address"], n["port"]), [n["address"], *self.cfg["hosts"]], tls_context(crt, key), n["allow"]); threading.Thread(target=self.lan.serve_forever, daemon=True).start()
        except (OSError, ValueError, __import__("subprocess").SubprocessError) as e:
            self.lan = None; self.lan_error = L(f"Không mở được cổng LAN: {type(e).__name__}", f"Could not open the LAN port: {type(e).__name__}")
            if self.lan_error != before: self.db.event("bad", "lan", self.lan_error, source="nooshome")
    def lan_keep(self, every=1):
        """At boot the network card may get its address after NoosHome starts, so keep trying while the LAN port should be open."""
        while not self.hub.stop.wait(every):
            if self.cfg["lan"]["enabled"] and not self.lan:
                self.lan_start()
                if self.lan: self.db.event("ok", "lan", L("Đã mở cổng LAN", "The LAN port is open"), source="nooshome")
    def lan_stop(self):
        with self.lan_lock: s, self.lan = self.lan, None
        if s: s.shutdown(); s.server_close()
    def lan_info(self):
        from .agents import fingerprint
        n, crt = self.cfg["lan"], os.path.join(self.cfg.dir, "lan.crt"); return {**n, "listening": bool(self.lan), "error": self.lan_error, "url": f"https://{n['address']}:{n['port']}" if n["address"] else "", "fingerprint": fingerprint(crt) if os.path.exists(crt) else None}

# ---- reading
@route("GET", "/api/me")
def me(h, a, u, q, b): return {"setup": a.auth.needs_owner(), "demo": a.hub.src.demo, "noospire": bool(a.cfg["noospire"]), "version": __version__, "user": {"name": u["name"], "role": u["role"], "grants": sorted(a.auth.grants(u["id"]))} if u else None, "csrf": u["csrf"] if u else None}
@route("GET", "/api/state", "viewer")
def state(h, a, u, q, b): return {"now": int(time.time()), "sections": visible(u, a.hub.snapshot()), "incidents": a.hub.alerts.open(), "events": a.db.q("SELECT * FROM events ORDER BY t DESC, id DESC LIMIT 30")}
def visible(u, s): return s
@route("GET", "/api/history", "viewer")
def history(h, a, u, q, b):
    names = [n for n in q.get("names", "").split(",") if n][:24]; now = int(time.time())
    if q.get("start"): start = int(num(q["start"], now - 31 * 86400, now)); end = int(num(q.get("end", now), start + 60, now + 60)); step = max(5, (end - start) // 240 // 5 * 5)
    else:
        if q.get("range", "1h") not in RANGES: raise Bad(L("Khoảng thời gian không hợp lệ", "Bad range"))
        span, step = RANGES[q.get("range", "1h")]; start, end = now - span, now
    return {"start": start, "end": end, "series": a.db.range(names, start, end, step), "events": a.db.q("SELECT * FROM events WHERE t>=? AND t<=? ORDER BY t DESC LIMIT 120", (start, end))}
@route("GET", "/api/traffic", "viewer")
def traffic(h, a, u, q, b):
    if q.get("span", "7d") not in SPANS: raise Bad(L("Khoảng thời gian không hợp lệ", "Bad range"))
    return a.hub.traffic.report(q.get("span", "7d"))
@route("GET", "/api/speed", "viewer")
def speed(h, a, u, q, b): return {"step": 2, "rows": list(a.hub.speed)}
@route("GET", "/api/connections", "operator")
def connections(h, a, u, q, b): a.hub.watched = time.time() + 8; return {"t": int(a.hub.traffic.t), "rows": a.hub.traffic.open[:80], "count": len(a.hub.traffic.open)}
@route("GET", "/api/procs", "viewer")
def procs(h, a, u, q, b):
    if q.get("at"): return {"at": a.db.procs_at(num(q["at"], 0, 1e11))}
    return a.hub.sample_procs()
@route("GET", "/api/events", "viewer")
def events(h, a, u, q, b): return a.db.q("SELECT * FROM events WHERE id<? AND (?='' OR kind=?) ORDER BY id DESC LIMIT 100", (int(num(q.get("before", 1e15), 0, 1e15)), q.get("kind", ""), q.get("kind", "")))
@route("GET", "/api/incidents", "viewer")
def incidents(h, a, u, q, b): return {"open": a.hub.alerts.open(), "closed": a.db.q("SELECT * FROM incidents WHERE state='resolved' AND fired IS NOT NULL ORDER BY ended DESC LIMIT 100"), "silences": a.db.q("SELECT * FROM silences WHERE end>?", (int(time.time()),)), "maintenance": [{**m, "now": in_window(m, int(time.time()))} for m in a.db.q("SELECT * FROM maintenance ORDER BY start,id")], "rules": list(a.hub.alerts.rules.values())}
@route("GET", "/api/outages", "viewer")
def outages(h, a, u, q, b): return a.db.q("SELECT * FROM outages ORDER BY start DESC LIMIT 200")
@route("GET", "/api/story", "viewer")
def story_(h, a, u, q, b): return story.build(a.hub)
@route("GET", "/api/calendar", "viewer")
def calendar(h, a, u, q, b): return story.calendar(a.hub)
@route("GET", "/api/logs", "operator")
def logs(h, a, u, q, b):
    args = {"id": q.get("id", ""), "tail": int(num(q.get("tail", 200), 1, 1000)), **{k: num(q[k], 0, 1e11) for k in ("since", "until") if q.get(k)}}
    if q.get("kind") == "unit": return {"now": time.time(), "lines": a.hub.helper.call("unit_logs", timeout=15, scope=q.get("scope", "user"), **args)}
    return {"now": time.time(), "lines": a.hub.helper.call("logs", timeout=15, **args)}
@route("GET", "/api/audit", "owner")
def audit(h, a, u, q, b): return a.db.q("SELECT * FROM audit ORDER BY id DESC LIMIT 200")
@route("GET", "/api/desk", "owner")
def desk(h, a, u, q, b): return a.hub.helper.call("desk_list", timeout=20)
# ---- actions
@route("POST", "/api/plan", "operator")
def plan(h, a, u, q, b): return a.actions.preview(u, b.get("kind"), b.get("target", ""), b.get("verb"), {**{k: v for k, v in (b.get("args") or {}).items() if k in ("minutes", "rule", "scope", "at", "upstreams", "version")}, "_client": h.peer()})
@route("POST", "/api/plan/<pid>/run", "operator")
def run(h, a, u, q, b, pid): return a.actions.run(u, pid)
@route("GET", "/api/plan/<pid>", "operator")
def plan_get(h, a, u, q, b, pid): return a.actions.get(u, pid)
@route("POST", "/api/power/cancel", "owner")
def power_cancel(h, a, u, q, b): n = a.db.run("UPDATE power_jobs SET state='cancelled' WHERE state='waiting'")[0]; a.db.audit(u["name"], "power.cancel", "host", result=str(n)); a.hub.upkeep(); return {"cancelled": n}
@route("POST", "/api/incidents/<iid>/ack", "operator")
def ack(h, a, u, q, b, iid): ok = a.hub.alerts.ack(int(num(iid, 0, 1e12)), u["name"]); a.db.audit(u["name"], "incident.ack", iid, result=str(ok)); a.hub.incidents_changed(); return {"ok": ok}
@route("POST", "/api/silences", "operator")
def silence(h, a, u, q, b):
    m = int(num(b.get("minutes"), 5, 10080, "minutes")); r = b.get("rule") or "*"
    if r != "*" and r not in a.hub.alerts.rules: raise Bad(L("Quy tắc không tồn tại", "Unknown rule"))
    now = int(time.time()); a.db.run("INSERT INTO silences(rule,target,start,end,reason,actor) VALUES(?,?,?,?,?,?)", (r, text(b.get("target") or "*", 80), now, now + m * 60, text(b.get("reason") or "", 200), u["name"])); a.db.audit(u["name"], "silence.add", r, f"{m} min"); return {"ok": True}
@route("DELETE", "/api/silences/<i>", "operator")
def unsilence(h, a, u, q, b, i): a.db.run("DELETE FROM silences WHERE id=?", (int(num(i, 0, 1e12)),)); a.db.audit(u["name"], "silence.remove", i); return {"ok": True}
@route("POST", "/api/maintenance", "owner")
def maintenance_add(h, a, u, q, b):
    r = b.get("rule") or "*"; days = "".join(sorted({str(int(num(d, 0, 6, "days"))) for d in b.get("days") or []})); g = re.fullmatch(r"([01]\d|2[0-3]):([0-5]\d)", str(b.get("start")))
    if r != "*" and r not in a.hub.alerts.rules: raise Bad(L("Quy tắc không tồn tại", "Unknown rule"))
    if not days: raise Bad(L("Hãy chọn ít nhất một ngày", "Pick at least one day"))
    if not g: raise Bad(L("Giờ bắt đầu không hợp lệ", "Bad start time"))
    if a.db.one("SELECT count(*) n FROM maintenance")["n"] >= 20: raise Bad(L("Tối đa 20 lịch bảo trì", "20 maintenance times at most"))
    m = int(num(b.get("minutes"), 5, 1440, "minutes")); name = text(b.get("name") or "", 60); i = a.db.run("INSERT INTO maintenance(name,rule,days,start,minutes,actor,created) VALUES(?,?,?,?,?,?,?)", (name, r, days, int(g[1]) * 60 + int(g[2]), m, u["name"], int(time.time())))[1]; a.db.audit(u["name"], "maintenance.add", r, f"{name} {days} {g[0]} {m} min"); return {"id": i}
@route("DELETE", "/api/maintenance/<i>", "owner")
def maintenance_del(h, a, u, q, b, i): n = a.db.run("DELETE FROM maintenance WHERE id=?", (int(num(i, 0, 1e12)),))[0]; a.db.audit(u["name"], "maintenance.remove", i); return {"ok": bool(n)}
@route("POST", "/api/rules/<r>", "owner")
def rule(h, a, u, q, b, r):
    if r not in a.hub.alerts.rules: raise Bad(L("Quy tắc không tồn tại", "Unknown rule"))
    a.hub.alerts.set_rule(r, None if b.get("threshold") is None else num(b["threshold"], 0, 1e6), None if b.get("seconds") is None else num(b["seconds"], 0, 86400), b.get("enabled")); a.db.audit(u["name"], "rule.change", r, json.dumps(b)); return a.hub.alerts.rules[r]
# ---- services and devices
def service_fields(b):
    kind = b.get("type"); target = text(b.get("target"), 300, "target")
    if not net.valid_target(kind, target): raise Bad(L("Địa chỉ kiểm tra không hợp lệ", "Bad check address"))
    return text(b.get("name"), 60, "name") or "?", kind, target, text(b.get("host") or "", 60), text(b.get("container") or "", 80), json.dumps([text(x, 60) for x in b.get("depends") or []][:10]), keyword(kind, b)
def keyword(kind, b):
    k = text(b.get("keyword") or "", 100, "keyword")
    if k and kind not in ("http", "https"): raise Bad(L("Chỉ tìm được từ khoá trong trang http hoặc https", "A keyword only works for an http or https page"))
    return k
@route("POST", "/api/services", "owner")
def service_add(h, a, u, q, b):
    f = service_fields(b)
    if a.db.one("SELECT count(*) n FROM services")["n"] >= 60: raise Bad(L("Tối đa 60 dịch vụ", "60 services at most"))
    i = a.db.run("INSERT INTO services(name,type,target,host,container,depends,keyword,created) VALUES(?,?,?,?,?,?,?,?)", (*f, int(time.time())))[1]; a.db.audit(u["name"], "service.add", f[0], f[2]); h.later(a.hub.do_services); return {"id": i}
@route("PATCH", "/api/services/<i>", "owner")
def service_edit(h, a, u, q, b, i):
    s = a.db.one("SELECT * FROM services WHERE id=?", (int(num(i, 0, 1e12)),)); up = {}
    if not s: raise Bad(L("Không thấy dịch vụ này", "Unknown service"), 404)
    if "keyword" in b: up["keyword"] = keyword(s["type"], b)
    if "shown" in b: up["shown"] = int(bool(b["shown"]))
    if not up: raise Bad(L("Không có gì để đổi", "Nothing to change"))
    a.db.run(f"UPDATE services SET {','.join(k + '=?' for k in up)} WHERE id=?", (*up.values(), s["id"])); a.db.audit(u["name"], "service.edit", s["name"], json.dumps(up, ensure_ascii=False)); a.hub.do_services(); return {"ok": True}
@route("DELETE", "/api/services/<i>", "owner")
def service_del(h, a, u, q, b, i):
    s = a.db.one("SELECT * FROM services WHERE id=?", (int(num(i, 0, 1e12)),))
    if s: a.db.run("DELETE FROM services WHERE id=?", (s["id"],)); a.hub.alerts.observe("service_down", s["name"], False); a.hub.outage(f"service:{s['id']}", False); a.db.audit(u["name"], "service.remove", s["name"], s["target"]); h.later(a.hub.do_services)
    return {"ok": bool(s)}
@route("POST", "/api/devices", "operator")
def device_add(h, a, u, q, b):
    mac = text(b.get("mac") or "", 17).lower() or None; now = int(time.time())
    if mac and not re.fullmatch(r"([0-9a-f]{2}:){5}[0-9a-f]{2}", mac): raise Bad(L("MAC không hợp lệ", "Bad MAC address"))
    if mac and a.db.one("SELECT 1 FROM devices WHERE mac=?", (mac,)): raise Bad(L("Thiết bị này đã có", "This device already exists"))
    i = a.db.run("INSERT INTO devices(mac,name,grp,known,manual,first,source,note) VALUES(?,?,?,1,1,?,'manual',?)", (mac, text(b.get("name") or "", 60), text(b.get("grp") or "", 40), now, text(b.get("note") or "", 200)))[1]; a.db.audit(u["name"], "device.add", mac or str(i)); a.hub.devices_out(); return {"id": i}
@route("PATCH", "/api/devices/<i>", "operator")
def device_edit(h, a, u, q, b, i):
    i = int(num(i, 0, 1e12)); up = {k: text(b[k], n) for k, n in (("name", 60), ("grp", 40), ("note", 200)) if k in b}
    if "known" in b: up["known"] = int(bool(b["known"]))
    if not up or not a.db.one("SELECT 1 FROM devices WHERE id=?", (i,)): raise Bad(L("Không có gì để đổi", "Nothing to change"))
    a.db.run(f"UPDATE devices SET {','.join(k + '=?' for k in up)} WHERE id=?", (*up.values(), i)); a.db.audit(u["name"], "device.edit", str(i), json.dumps(up, ensure_ascii=False)); a.hub.devices_out(); return {"ok": True}
# ---- DNS
def ag(a):
    g = a.hub.src.adguard()
    if not g: raise Bad(L("Chưa kết nối AdGuard Home", "AdGuard Home is not connected"), 409)
    return g
@route("GET", "/api/adguard/log", "operator")
def ag_log(h, a, u, q, b): return ag(a).log(text(q.get("search", ""), 120), 80)
@route("GET", "/api/adguard/check", "viewer")
def ag_check(h, a, u, q, b):
    n = text(q.get("name", ""), 200).lower()
    if not dnsdiag.valid_domain(n): raise Bad(L("Tên miền không hợp lệ", "Bad domain name"))
    return ag(a).check(n)
@route("GET", "/api/adguard/rules", "operator")
def ag_rules(h, a, u, q, b): return ag(a).rules()
@route("GET", "/api/adguard/upstreams", "operator")
def ag_ups(h, a, u, q, b): return ag(a).upstreams()
@route("POST", "/api/lan", "owner")
def lan_set(h, a, u, q, b):
    """Owner turns HTTPS access from the home network on or off. Only this machine's own LAN address, only its own subnet."""
    if a.hub.src.demo: raise Bad(L("Demo không mở cổng mạng", "The demo opens no network port"), 409)
    if not b.get("enabled"): a.cfg.update({"lan": {"enabled": False}}); a.db.audit(u["name"], "lan.off", "nooshome"); h.later(a.lan_stop); return a.lan_info()
    dev = ((a.hub.data("host") or {}).get("route") or {}).get("dev"); x = next((x for x in a.hub.src.addresses() if x["dev"] == dev and "." in x["ip"]), None)
    if not x or not ipaddress.ip_address(x["ip"]).is_private: raise Bad(L("Không thấy địa chỉ mạng nội bộ", "No home network address found"), 409)
    a.cfg.update({"lan": {"enabled": True, "address": x["ip"], "port": a.cfg["lan"]["port"], "allow": [str(ipaddress.ip_network(f"{x['ip']}/{x['prefix']}", False))]}}); a.lan_stop(); a.lan_start(); a.db.audit(u["name"], "lan.on", x["ip"], undo="lan off"); return a.lan_info()
@route("GET", "/api/lan", "owner")
def lan_get(h, a, u, q, b): return a.lan_info()
@route("POST", "/api/wizard/token", "operator")
def wiz_token(h, a, u, q, b):
    d = text(b.get("domain") or "example.com", 200)
    if not dnsdiag.valid_domain(d): raise Bad(L("Tên miền không hợp lệ", "Bad domain name"))
    t = dnsdiag.new_token(d); a.tests = {k: v for k, v in a.tests.items() if v > time.time() - 3600}; a.tests[t] = time.time(); return {"token": t}
@route("POST", "/api/wizard/run", "operator")
def wiz_run(h, a, u, q, b):
    def ip(k, must=True):
        v = text(b.get(k) or "", 60)
        if not v and not must: return ""
        try: v = str(ipaddress.ip_address(v))
        except ValueError: raise Bad(L(f"{k} phải là địa chỉ IP", f"{k} must be an IP address"))
        x = ipaddress.ip_address(v)
        if x.is_global: raise Bad(L("Chỉ kiểm tra địa chỉ trong mạng nội bộ", "Only addresses inside your network are checked"))
        return v
    tok = b.get("token") or ""; ad = text(b.get("ad_domain") or "", 200).lower()
    if tok and tok not in a.tests: raise Bad(L("Tên miền thử đã hết hạn, hãy tạo lại", "The test name has expired, make a new one"))
    if ad and not dnsdiag.valid_domain(ad): raise Bad(L("Tên miền không hợp lệ", "Bad domain name"))
    inp = {"client": ip("client", False), "dns_ip": ip("dns_ip"), "adguard_ip": ip("adguard_ip"), "adguard_port": int(num(b.get("adguard_port"), 1, 65535, "port")), "token": tok, "ad_domain": ad}
    own = {x["ip"] for x in (a.hub.data("net") or {}).get("addresses", [])} | {"127.0.0.1", "::1"}; us = (a.hub.data("units") or {}).get("units", [])
    with a.slow: steps = dnsdiag.conclude(dnsdiag.gather(inp, a.hub.src.sockets(), (a.hub.data("docker") or {}).get("containers"), any("adguard" in x["id"].lower() and x["state"] == "active" for x in us), a.hub.src.adguard(), {**(a.hub.data("router") or {}), "gateway": ((a.hub.data("host") or {}).get("route") or {}).get("gateway")}, own, a.hub.src.ask))
    a.db.run("INSERT INTO diagnoses(t,input,steps) VALUES(?,?,?)", (int(time.time()), json.dumps(inp), json.dumps(steps, ensure_ascii=False))); return {"steps": steps}
# ---- people
@route("POST", "/api/setup")
def setup(h, a, u, q, b): a.auth.setup(str(b.get("code", "")), str(b.get("name", "")), str(b.get("password", ""))); a.db.audit(str(b.get("name")), "setup", "owner"); return h.signed_in(a.auth.login(b["name"], b["password"], h.peer(), h.headers.get("User-Agent", "")))
@route("POST", "/api/login")
def login(h, a, u, q, b): t = a.auth.login(str(b.get("name", "")), str(b.get("password", "")), h.peer(), h.headers.get("User-Agent", "")); a.db.audit(str(b.get("name")), "login", "session"); return h.signed_in(t)
@route("POST", "/api/logout", "viewer")
def logout(h, a, u, q, b): a.auth.logout(u["sid"]); h.cookie = f"nooshome=; Path=/; Max-Age=0; HttpOnly; SameSite=Strict"; return {"ok": True}
@route("POST", "/api/password", "viewer")
def password(h, a, u, q, b):
    from .auth import check_password
    if not check_password(str(b.get("old", "")), a.db.one("SELECT pw FROM users WHERE id=?", (u["id"],))["pw"]): raise Bad(L("Mật khẩu cũ không đúng", "The old password is wrong"), 403)
    if len(str(b.get("new", ""))) < 10: raise Bad(L("Mật khẩu cần ít nhất 10 ký tự", "The password needs at least 10 characters"))
    a.db.run("UPDATE users SET pw=? WHERE id=?", (hash_password(b["new"]), u["id"])); a.db.run("DELETE FROM sessions WHERE user_id=? AND token!=?", (u["id"], u["sid"])); a.db.audit(u["name"], "password", u["name"]); return {"ok": True}
@route("GET", "/api/users", "owner")
def users(h, a, u, q, b): return [{**x, "grants": sorted(a.auth.grants(x["id"])), "sessions": a.db.q("SELECT substr(token,1,12) id,created,seen,agent,ip FROM sessions WHERE user_id=?", (x["id"],))} for x in a.db.q("SELECT id,name,role,created,disabled FROM users ORDER BY id")]
@route("POST", "/api/users", "owner")
def user_add(h, a, u, q, b): i = a.auth.create(str(b.get("name", "")), str(b.get("password", "")), b.get("role")); a.db.audit(u["name"], "user.add", b["name"], b["role"]); return {"id": i}
@route("PATCH", "/api/users/<i>", "owner")
def user_edit(h, a, u, q, b, i):
    i = int(num(i, 0, 1e12)); x = a.db.one("SELECT * FROM users WHERE id=?", (i,))
    if not x: raise Bad(L("Không thấy tài khoản", "Account not found"), 404)
    if i == u["id"] and ("role" in b or "disabled" in b): raise Bad(L("Không thể tự đổi quyền của mình", "You cannot change your own role"))
    if "role" in b:
        if b["role"] not in ROLES: raise Bad(L("Vai trò không hợp lệ", "Unknown role"))
        a.db.run("UPDATE users SET role=? WHERE id=?", (b["role"], i))
    if "disabled" in b: a.db.run("UPDATE users SET disabled=? WHERE id=?", (int(bool(b["disabled"])), i))
    if "grants" in b:
        a.db.run("DELETE FROM grants WHERE user_id=?", (i,))
        for r in b["grants"][:200]:
            if not re.fullmatch(r"(container|unit):[\w.@:-]{1,100}|adguard|router|wake", str(r)): raise Bad(L("Quyền không hợp lệ", "Bad right"))
            a.db.run("INSERT OR IGNORE INTO grants VALUES(?,?)", (i, r))
    if b.get("revoke") or b.get("disabled"): a.db.run("DELETE FROM sessions WHERE user_id=?", (i,))
    a.db.audit(u["name"], "user.edit", x["name"], json.dumps({k: b[k] for k in ("role", "disabled", "grants", "revoke") if k in b})); return {"ok": True}
# ---- what is being worked on, and the terminal
@route("GET", "/api/working", "operator")
def working_(h, a, u, q, b):
    if a.hub.src.demo: return {**working.demo(), "terms": 0}
    with a.slow: d = a.working.sample()
    try: n = len(a.terms.call("list", timeout=3)) if a.cfg["terminal"]["enabled"] else 0
    except Refused: n = 0
    return {**d, "terms": n}
@route("GET", "/api/bots", "operator")
def bots_(h, a, u, q, b):
    if q.get("span", "30d") not in tokens.SPANS: raise Bad(L("Khoảng thời gian không hợp lệ", "Bad range"))
    return {"bots": [{"unit": x["unit"], "name": x["name"], "counts": bool(x.get("tokens"))} for x in a.cfg["bots"]], "today": a.hub.tokens.today(), "plans": list(a.hub.tokens.left.values()), **a.hub.tokens.report(q.get("span", "30d"))}
@route("GET", "/api/cloudflare", "owner")
def cloudflare(h, a, u, q, b):
    """Kept for a minute: each look is several questions to Cloudflare for every account."""
    s, k = q.get("span", "24h"), a.hub.cf
    if s not in cloud.SPANS: raise Bad(L("Khoảng thời gian không hợp lệ", "Bad range"))
    with a.hub.cf_lock:
        r = k.get(s)
        if not r or time.time() - r["t"] > 60: r = k[s] = cloud.report(a.hub.clouds, s)
    return {**r, "limit": a.cfg["cloudflare"]["daily_requests"]}
@route("GET", "/api/cloudflare/<name>/<acc>/<worker>", "owner")
def cloudflare_worker(h, a, u, q, b, name, acc, worker):
    c, acc, w = a.actions._worker(f"{name}/{acc}/{worker}")
    return {"name": w, "usage": c.usage(acc, time.time() - 86400, w).get(w) or {"requests": 0, "errors": 0, "cpu": 0}, "deployments": c.deployments(acc, w)}
UNLOCK = 2 * 3600                                          # seconds without a key press before the password is asked again
def term_gate(h, a, u, unlocked=True):
    """Every terminal request passes here: switched on, not from the Internet, and the password given again in this session."""
    if a.hub.src.demo: raise Bad(L("Demo không có terminal", "The demo has no terminal"), 409)
    if not a.cfg["terminal"]["enabled"]: raise Bad(L("Terminal đang tắt. Bật bằng lệnh nooshome terminal enable", "The terminal is off. Turn it on with nooshome terminal enable"), 409)
    try: far = ipaddress.ip_address(h.peer()).is_global
    except ValueError: far = True
    if far or h.headers.get("Tailscale-Funnel-Request"): raise Bad(L("Terminal không mở qua Internet", "The terminal is not available over the Internet"), 403)
    if unlocked and a.open_terms.get(u["sid"], 0) < time.time(): a.open_terms.pop(u["sid"], None); raise Bad(L("Hãy nhập lại mật khẩu để dùng terminal", "Enter your password again to use the terminal"), 423)
@route("GET", "/api/terms", "owner")
def terms(h, a, u, q, b):
    on = a.cfg["terminal"]["enabled"] and not a.hub.src.demo; o = {"enabled": on, "unlocked": False, "items": [], "user": getpass.getuser(), "saved": ssh_hosts(a), "ssh": [x["ip"] for x in a.hub.src.addresses() if ":" not in x["ip"] and (host.scope_of(x["ip"]) == "vpn" or x["dev"] == ((a.hub.data("host") or {}).get("route") or {}).get("dev"))]}
    if on: term_gate(h, a, u, False); o["unlocked"] = a.open_terms.get(u["sid"], 0) > time.time()
    if o["unlocked"]: o["items"] = a.terms.call("list", timeout=5)
    return o
@route("POST", "/api/terms/unlock", "owner")
def term_unlock(h, a, u, q, b):
    term_gate(h, a, u, False)
    try: a.auth.confirm(u, str(b.get("password", "")))
    except AuthError: a.db.audit(u["name"], "terminal.unlock", h.peer(), result="refused"); raise
    now = time.time(); a.open_terms = {**{k: v for k, v in a.open_terms.items() if v > now}, u["sid"]: now + UNLOCK}; a.db.audit(u["name"], "terminal.unlock", h.peer()); return {"ok": True}
@route("POST", "/api/terms/lock", "owner")
def term_lock(h, a, u, q, b): a.open_terms.pop(u["sid"], None); return {"ok": True}
@route("POST", "/api/terms", "owner")
def term_open(h, a, u, q, b):
    term_gate(h, a, u); size = {"cols": int(num(b.get("cols", 80), 10, 600)), "rows": int(num(b.get("rows", 24), 2, 400)), "name": u["name"]}
    if b.get("host") is None: r = a.terms.call("open", **size); a.db.audit(u["name"], "terminal.open", r["id"], h.peer()); return r
    s = a.db.one("SELECT * FROM ssh_hosts WHERE id=?", (int(num(b["host"], 0, 1e12)),))
    if not s: raise Bad(L("Không thấy máy này trong danh sách", "This machine is not on the list"), 404)
    r = a.terms.call("ssh", user=s["user"], host=s["host"], port=s["port"], label=s["name"], **size); a.db.audit(u["name"], "terminal.ssh", s["name"], h.peer()); return r
def ssh_hosts(a): return a.db.q("SELECT id,name,user,host,port FROM ssh_hosts ORDER BY name")
@route("GET", "/api/ssh", "owner")
def ssh_list(h, a, u, q, b): c = a.cfg["agents"]; return {"hosts": ssh_hosts(a), "agents": c["enabled"], "terminal": a.cfg["terminal"]["enabled"]}
@route("POST", "/api/ssh", "owner")
def ssh_add(h, a, u, q, b):
    host_, user, port = text(b.get("host"), 253, "host"), text(b.get("user") or "", 32, "user"), int(num(22 if b.get("port") in (None, "") else b["port"], 1, 65535, "port"))
    try: term.ssh_command(user, host_, port)
    except Refused as e: raise Bad(str(e))
    if a.db.one("SELECT count(*) n FROM ssh_hosts")["n"] >= 40: raise Bad(L("Tối đa 40 máy", "40 machines at most"))
    n = text(b.get("name") or "", 40, "name") or host_; i = a.db.run("INSERT INTO ssh_hosts(name,user,host,port,created) VALUES(?,?,?,?,?)", (n, user, host_, port, int(time.time())))[1]; a.db.audit(u["name"], "ssh.add", n, f"{user}@{host_}:{port}"); return {"id": i}
@route("DELETE", "/api/ssh/<i>", "owner")
def ssh_del(h, a, u, q, b, i): i = int(num(i, 0, 1e12)); s = a.db.one("SELECT * FROM ssh_hosts WHERE id=?", (i,)); a.db.run("DELETE FROM ssh_hosts WHERE id=?", (i,)); a.db.audit(u["name"], "ssh.remove", s["name"] if s else str(i)); return {"ok": bool(s)}
@route("POST", "/api/terms/<i>/input", "owner")
def term_input(h, a, u, q, b, i):
    term_gate(h, a, u)
    try: base64.b64decode(b["data"], validate=True)
    except binascii.Error: raise Bad("data")
    a.terms.call("write", id=i, data=b["data"]); a.open_terms[u["sid"]] = time.time() + UNLOCK; return {"ok": True}
@route("POST", "/api/terms/<i>/resize", "owner")
def term_resize(h, a, u, q, b, i): term_gate(h, a, u); a.terms.call("resize", id=i, cols=int(num(b.get("cols"), 10, 600)), rows=int(num(b.get("rows"), 2, 400))); return {"ok": True}
@route("DELETE", "/api/terms/<i>", "owner")
def term_close(h, a, u, q, b, i): term_gate(h, a, u); a.terms.call("close", timeout=30, id=i); a.db.audit(u["name"], "terminal.close", i); return {"ok": True}
# ---- portal: members' apps. The runner (portal.py) checks everything again; this only decides who may ask it
PORTAL_VERBS = ("approve", "refuse", "start", "stop", "redeploy", "public", "remove")
def portal_cfg(a): return a.cfg.data.get("portal") or {}
def portal_call(a, op, **args):
    if a.hub.src.demo: return a.hub.src.po.call(op, **args)
    if not portal_cfg(a).get("enabled"): raise Bad(L("Portal đang tắt. Bật bằng lệnh nooshome portal enable", "The portal is off. Turn it on with nooshome portal enable"), 409)
    return a.portal.call(op, timeout=30, **args)
PORTAL_DOWN = L("Tiến trình portal không trả lời", "The portal process does not answer")
def portal_name(n):
    if not re.fullmatch(r"[a-z][a-z0-9-]{1,30}", n): raise Bad(L("Tên app không hợp lệ", "Bad app name"))
    return n
@route("GET", "/api/portal", "owner")
def portal_list(h, a, u, q, b):
    if not a.hub.src.demo and not portal_cfg(a).get("enabled"): return {"enabled": False, "url": portal_cfg(a).get("url", "")}
    try: return {**portal_call(a, "list"), "enabled": True}
    except HelperDown: return {"enabled": True, "down": True}
@route("GET", "/api/portal/<name>/logs", "owner")
def portal_logs(h, a, u, q, b, name):
    try: r = portal_call(a, "logs", name=portal_name(name))
    except HelperDown: raise Bad(PORTAL_DOWN, 503)
    except Refused as e: raise Bad(str(e), 409)
    return {"text": r if isinstance(r, str) else r.get("text") or ""}
@route("POST", "/api/portal/<name>/<verb>", "owner")
def portal_do(h, a, u, q, b, name, verb):
    portal_name(name); args = {}
    if verb not in PORTAL_VERBS: raise Bad(L("Thao tác không hợp lệ", "Unknown action"))
    if verb == "approve":
        if not re.fullmatch(r"[0-9a-f]{40}", str(b.get("sha"))): raise Bad(L("Thiếu mã commit đã xem", "The commit you looked at is missing"))
        args["sha"] = b["sha"]
    if verb == "public":
        if not isinstance(b.get("on"), bool): raise Bad(L("Giá trị không hợp lệ", "Bad value"))
        args["on"] = b["on"]
    note = lambda result: a.db.audit(u["name"], "portal." + verb, name, json.dumps(args) if args else "", result)
    try: portal_call(a, verb, name=name, **args)
    except HelperDown: note("no answer"); raise Bad(PORTAL_DOWN, 503)      # it may still have been done, so it is written down
    except Refused as e: note("refused: " + str(e).split("\x1f")[-1]); raise Bad(str(e), 409)
    note("ok"); return {"ok": True}
# ---- settings, backups, machines, automation
def shown(a): c = a.cfg; return {**{k: c[k] for k in ("intervals", "adguard", "router", "protect", "backup", "backup_watch", "notify", "power", "probes", "dns_name", "lan", "agents", "status")}, "secrets": {k: bool(c.secret(k)) for k in ("adguard_password", "router_password", "telegram_token", "ntfy_token", "discord_url")}}
@route("GET", "/api/settings", "owner")
def settings(h, a, u, q, b): return {**shown(a), "automations": a.db.q("SELECT id,name,container,failures,mode,cooldown,state FROM automations")}
@route("POST", "/api/settings", "owner")
def settings_set(h, a, u, q, b):
    p = {}
    if "intervals" in b: p["intervals"] = {k: int(num(v, INTERVAL_MIN[k], 3600, k)) for k, v in b["intervals"].items() if k in INTERVAL_MIN}
    def url(v):
        if v and not net.valid_target("http", v): raise Bad(L("Địa chỉ web không hợp lệ", "Bad web address"))
        return v
    if "adguard" in b: x = b["adguard"]; p["adguard"] = {"url": url(text(x.get("url", ""), 200)), "user": text(x.get("user", ""), 80), "dns_address": str(ipaddress.ip_address(text(x.get("dns_address", "127.0.0.1"), 60))), "dns_port": int(num(x.get("dns_port", 53), 1, 65535))}
    if "router" in b: x = b["router"]; p["router"] = {"type": "openwrt" if x.get("type") == "openwrt" else "manual", "url": url(text(x.get("url", ""), 200)), "user": text(x.get("user", ""), 80), "allow_write": bool(x.get("allow_write")), "dhcp_dns": [str(ipaddress.ip_address(i)) for i in x.get("dhcp_dns", [])][:4]}
    if "backup" in b: p["backup"] = {"enabled": bool(b["backup"].get("enabled")), "hour": int(num(b["backup"].get("hour", 3), 0, 23)), "keep": int(num(b["backup"].get("keep", 7), 1, 90))}
    if "power" in b: p["power"] = {"schedule_enabled": bool(b["power"].get("schedule_enabled"))}
    if "status" in b: p["status"] = {"enabled": bool(b["status"].get("enabled")), "title": text(b["status"].get("title") or "", 60)}
    if "protect" in b: p["protect"] = [text(x, 60).lower() for x in b["protect"]][:50]
    if "notify" in b: n = b["notify"]; p["notify"] = {"telegram": {"enabled": bool(n["telegram"]["enabled"]), "chat": text(str(n["telegram"].get("chat", "")), 60)}, "webhook": {"enabled": bool(n["webhook"]["enabled"]), "url": url(text(n["webhook"].get("url", ""), 300))}, **({"ntfy": {"enabled": bool(n["ntfy"].get("enabled")), "url": url(text(n["ntfy"].get("url") or "", 300))}} if "ntfy" in n else {}), **({"discord": {"enabled": bool(n["discord"].get("enabled"))}} if "discord" in n else {})}
    if b.get("discord_url") and not discord_url(text(b["discord_url"], 300)): raise Bad(L("Địa chỉ webhook của Discord không hợp lệ", "Bad Discord webhook address"))
    if b.get("ntfy_token") and not re.fullmatch(r"[\w.-]{1,200}", str(b["ntfy_token"])): raise Bad(L("Token ntfy không hợp lệ", "Bad ntfy token"))
    for k in ("adguard_password", "router_password", "telegram_token", "ntfy_token", "discord_url"):
        if isinstance(b.get(k), str) and b[k]: a.cfg.set_secret(k, b[k][:300])
    a.cfg.update(p); a.db.audit(u["name"], "settings", ",".join(sorted(p)) or "secrets"); h.later(a.hub.do_adguard); h.later(a.hub.do_router); return shown(a)
@route("POST", "/api/notify/test", "owner")
def notify_test(h, a, u, q, b):
    if a.hub.src.demo: raise Bad(L("Demo không gửi tin ra ngoài", "The demo sends no messages"), 409)
    r = a.hub.notifier.test(); a.db.audit(u["name"], "notify.test", ",".join(r), result=json.dumps(r, ensure_ascii=False)); return r
@route("POST", "/api/backup", "owner")
def backup_now(h, a, u, q, b): ok = a.hub.make_backup(); a.db.audit(u["name"], "backup", "nooshome", result=str(ok)); a.hub.upkeep(); return {"ok": ok}
@route("POST", "/api/automations", "owner")
def auto_add(h, a, u, q, b):
    from .hub import CRITICAL
    n = text(b.get("container"), 80); mode = "auto" if b.get("mode") == "auto" else "suggest"
    if mode == "auto" and CRITICAL.search(n): raise Bad(L("Không tự khởi động lại DNS, router hoặc dịch vụ quan trọng", "DNS, router and critical services are never restarted automatically"))
    i = a.db.run("INSERT INTO automations(name,container,failures,mode,cooldown) VALUES(?,?,?,?,?)", (text(b.get("name") or n, 80), n, int(num(b.get("failures", 3), 2, 20)), mode, int(num(b.get("cooldown", 1800), 1800, 86400))))[1]; a.db.audit(u["name"], "automation.add", n, mode); return {"id": i}
@route("DELETE", "/api/automations/<i>", "owner")
def auto_del(h, a, u, q, b, i): a.db.run("DELETE FROM automations WHERE id=?", (int(num(i, 0, 1e12)),)); a.db.audit(u["name"], "automation.remove", i); return {"ok": True}
@route("POST", "/api/agents/pair", "owner")
def agent_pair(h, a, u, q, b):
    c = a.cfg["agents"]
    if not c["enabled"]: raise Bad(L("Cổng nhận agent đang tắt. Bật bằng lệnh nooshome agents enable", "The agent port is off. Turn it on with nooshome agents enable"), 409)
    from .agents import fingerprint
    s = a.hub.agents.pairing(text(b.get("name") or "agent", 40), f"{c['address']}:{c['port']}", fingerprint(os.path.join(a.cfg.dir, "agents.crt"))); a.db.audit(u["name"], "agent.pair", b.get("name") or ""); return {"code": s, "minutes": 10}
@route("DELETE", "/api/agents/<i>", "owner")
def agent_del(h, a, u, q, b, i): ok = a.hub.agents.revoke(i); a.db.audit(u["name"], "agent.revoke", i); a.hub.do_agents(); return {"ok": ok}

class Handler(BaseHTTPRequestHandler):
    protocol_version, server_version, sys_version = "HTTP/1.1", "NoosHome", ""; timeout = 60; cookie = None
    def log_message(self, *a): pass
    def peer(self):
        ip = self.client_address[0]; f = self.headers.get("X-Forwarded-For") if ip in ("127.0.0.1", "::1") else None; return f.split(",")[-1].strip()[:60] if f else ip.removeprefix("::ffff:")
    def later(self, f): threading.Thread(target=f, daemon=True).start()
    def secure(self): return self.server.tls or self.client_address[0] in ("127.0.0.1", "::1") and self.headers.get("X-Forwarded-Proto") == "https"
    def signed_in(self, token): self.cookie = f"nooshome={token}; Path=/; Max-Age=1209600; HttpOnly; SameSite=Strict" + ("; Secure" if self.secure() else ""); return {"ok": True}
    def token(self): m = re.search(r"(?:^|;\s*)nooshome=([\w-]{20,80})", self.headers.get("Cookie", "")); return m[1] if m else None
    def head(self, code, kind, n=None, extra=()):
        self.send_response(code)
        for k, v in (("Content-Type", kind), ("Content-Security-Policy", CSP), ("X-Content-Type-Options", "nosniff"), ("X-Frame-Options", "DENY"), ("Referrer-Policy", "no-referrer"), ("Cross-Origin-Opener-Policy", "same-origin"), ("Cross-Origin-Resource-Policy", "same-origin"), *extra): self.send_header(k, v)
        if self.cookie: self.send_header("Set-Cookie", self.cookie)
        if n is not None: self.send_header("Content-Length", str(n))
        self.end_headers()
    def body(self, code, data, kind="application/json; charset=utf-8", cache="no-store"):
        if not isinstance(data, bytes): data = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode()
        x = [("Cache-Control", cache), ("Vary", "Accept-Encoding")]
        if len(data) > 1400 and "gzip" in self.headers.get("Accept-Encoding", "") and "woff" not in kind: data = gzip.compress(data, 4); x.append(("Content-Encoding", "gzip"))
        self.head(code, kind, len(data), x)
        if self.command != "HEAD": self.wfile.write(data)
    def allowed_host(self):
        h = self.headers.get("Host", "").lower(); h = h.rsplit(":", 1)[0] if not h.endswith("]") else h; return h in self.server.names
    def go(self):
        self.cookie = None; a = self.server.app; u = urllib.parse.urlsplit(self.path)
        try:
            n = int(self.headers.get("Content-Length") or 0)
            if self.server.nets and not any(ipaddress.ip_address(self.client_address[0].removeprefix("::ffff:")) in x for x in self.server.nets): self.close_connection = True; return self.body(403, {"error": "network"})
            if not self.allowed_host(): self.close_connection = True; return self.body(403, {"error": L("Tên máy trong địa chỉ chưa được cho phép", "This host name is not allowed")})
            if n < 0 or n > 65536 or self.headers.get("Transfer-Encoding"): self.close_connection = True; return self.body(413, {"error": "size"})
            raw = self.rfile.read(n) if n else b""
            if u.path == "/status" and self.command in ("GET", "HEAD") and a.cfg["status"]["enabled"]:
                lang = urllib.parse.parse_qs(u.query).get("lang", [""])[-1] or self.headers.get("Accept-Language", "vi")[:2].lower(); return self.body(200, status.page(a.hub, "vi" if lang == "vi" else "en"), "text/html; charset=utf-8")
            if not u.path.startswith("/api/"): return self.static(u.path) if self.command in ("GET", "HEAD") else self.body(405, {"error": "method"})
            user = a.auth.session(self.token()); write = self.command not in ("GET", "HEAD")
            if write:
                o = self.headers.get("Origin")
                if not o or urllib.parse.urlsplit(o).netloc.lower() != self.headers.get("Host", "").lower(): raise Bad(L("Yêu cầu đến từ trang khác", "The request came from another site"), 403)
                if self.headers.get("Content-Type", "").split(";")[0] != "application/json": raise Bad("json", 415)
                if user and self.headers.get("X-CSRF") != user["csrf"]: raise Bad(L("Phiên đã đổi, hãy tải lại trang", "The session changed, reload the page"), 403)
            if u.path == "/api/stream": return self.stream(a, user)
            g = re.fullmatch(r"/api/terms/([0-9a-f]{12})/stream", u.path)
            if g and self.command == "GET": return self.term_stream(a, user, g[1], urllib.parse.parse_qs(u.query))
            for m, rx, role, f in ROUTES:
                g = rx.match(u.path) if m == self.command else None
                if not g: continue
                if role and not user: raise Bad(L("Hãy đăng nhập", "Please sign in"), 401)
                if role and ROLES[user["role"]] < ROLES[role]: raise Bad(L("Vai trò của bạn không được làm việc này", "Your role is not allowed to do this"), 403)
                try: b = json.loads(raw) if raw else {}
                except ValueError: raise Bad("json")
                if not isinstance(b, dict): raise Bad("json")
                return self.body(200, f(self, a, user, {k: v[-1] for k, v in urllib.parse.parse_qs(u.query).items()}, b, **g.groupdict()))
            self.body(404, {"error": L("Không có đường dẫn này", "No such path")})
        except Bad as e: self.body(e.code, {"error": str(e)})
        except Locked as e: self.body(429, {"error": str(e)})
        except AuthError as e: self.body(403, {"error": str(e)})
        except Denied as e: self.body(403, {"error": str(e)})
        except (Refused, AdGuardError, AgentError) as e: self.body(502, {"error": str(e)})
        except (BrokenPipeError, ConnectionError, TimeoutError, ssl.SSLError): self.close_connection = True
        except (KeyError, TypeError, ValueError, AttributeError) as e: print("request", u.path, traceback.format_exc(limit=2), file=sys.stderr); self.body(400, {"error": L("Dữ liệu gửi lên không hợp lệ", "The data sent is not valid")})
        except Exception as e: print("request", u.path, traceback.format_exc(limit=4), file=sys.stderr); self.body(500, {"error": L("NoosHome gặp lỗi nội bộ", "NoosHome hit an internal error")})
    do_GET = do_HEAD = do_POST = do_PATCH = do_DELETE = go
    def static(self, path):
        name = "index.html" if path == "/" else path[1:]
        if not re.fullmatch(r"[\w-]+\.(html|js|css|svg|woff2|webmanifest|png|txt)", name) or not os.path.isfile(os.path.join(WEB, name)): return self.body(404, {"error": "404"})
        with open(os.path.join(WEB, name), "rb") as f: d = f.read()
        kind = {"js": "text/javascript; charset=utf-8", "webmanifest": "application/manifest+json", "woff2": "font/woff2"}.get(name.rsplit(".", 1)[1]) or (mimetypes.guess_type(name)[0] or "text/plain") + ("; charset=utf-8" if name.endswith(("html", "css", "txt")) else ""); self.body(200, d, kind, "public, max-age=604800" if name.endswith("woff2") else "no-cache")
    def stream(self, a, user):
        """Live updates. The session is looked at again every 15 seconds, so signing out ends the stream."""
        if not user: raise Bad(L("Hãy đăng nhập", "Please sign in"), 401)
        if a.streams >= 24: raise Bad(L("Quá nhiều trang đang mở", "Too many open pages"), 503)
        a.streams += 1; q = a.hub.subscribe(); self.close_connection = True
        try:
            self.head(200, "text/event-stream; charset=utf-8", None, [("Cache-Control", "no-store"), ("X-Accel-Buffering", "no"), ("Connection", "close")]); self.wfile.write(b"retry: 3000\n\n"); self.wfile.flush(); check = time.time()
            while not q.dead and not a.hub.stop.is_set():
                try: m = q.get(timeout=10)
                except queue.Empty: m = b": alive\n\n"
                if time.time() - check > 15:
                    check = time.time()
                    if not a.auth.session(self.token()): self.wfile.write(b"event: signed-out\ndata: {}\n\n"); return
                self.wfile.write(m); self.wfile.flush()
        except OSError: pass
        finally:
            a.streams -= 1
            with a.hub.lock: a.hub.subs.discard(q)
    def term_stream(self, a, user, i, q):
        """Output of one shell. The event id is the position in the output, so a browser that reconnects misses nothing."""
        def gate(u):
            if not u: raise Bad(L("Hãy đăng nhập", "Please sign in"), 401)
            if u["role"] != "owner": raise Bad(L("Vai trò của bạn không được làm việc này", "Your role is not allowed to do this"), 403)
            term_gate(self, a, u)
        gate(user); at = self.headers.get("Last-Event-ID") or q.get("at", ["0"])[-1]; at = int(at) if re.fullmatch(r"\d{1,15}", at) else 0
        if a.watching >= 16: raise Bad(L("Quá nhiều trang đang mở", "Too many open pages"), 503)
        r = a.terms.call("read", id=i, at=at, wait=0); a.watching += 1; self.close_connection = True; checked = time.time()
        def send(event, d, n=None): self.wfile.write((f"id: {n}\n" if n is not None else "").encode() + f"event: {event}\ndata: {json.dumps(d)}\n\n".encode()); self.wfile.flush()
        try:
            self.head(200, "text/event-stream; charset=utf-8", None, [("Cache-Control", "no-store"), ("X-Accel-Buffering", "no"), ("Connection", "close")]); self.wfile.write(b"retry: 1500\n\n"); self.wfile.flush()
            while not a.hub.stop.is_set():
                if r["data"] or r["reset"]: send("out", {"b": r["data"], "reset": r["reset"]}, r["at"])
                elif r["code"] is None: self.wfile.write(b": alive\n\n"); self.wfile.flush()
                if r["code"] is not None: return send("end", {"code": r["code"]})
                if time.time() - checked > 5:
                    checked = time.time()
                    try: gate(a.auth.session(self.token()))
                    except Bad: return send("locked", {})
                try: r = a.terms.call("read", timeout=20, id=i, at=r["at"], wait=5)
                except Refused: return send("end", {"code": None})
        except OSError: pass
        finally: a.watching -= 1

class Server(ThreadingHTTPServer):
    daemon_threads = True; request_queue_size = 32
    def __init__(self, app, address, names, tls=None, nets=()):
        self.address_family = socket.AF_INET6 if ":" in address[0] else socket.AF_INET; self.app, self.tls = app, bool(tls); super().__init__(address, Handler); self.names = {n.lower() for n in names}; self.nets = [ipaddress.ip_network(n) for n in nets]; self.ctx = tls
    def handle_error(self, request, client_address): pass
    def finish_request(self, request, client_address):
        request.settimeout(30)
        if self.ctx: request = self.ctx.wrap_socket(request, server_side=True)         # handshake in the worker thread, so one slow client blocks nobody
        self.RequestHandlerClass(request, client_address, self)
def tls_context(crt, key): c = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); c.minimum_version = ssl.TLSVersion.TLSv1_2; c.load_cert_chain(crt, key); return c

class AgentHandler(BaseHTTPRequestHandler):
    """A separate port that knows two requests only: pair and push."""
    protocol_version, server_version, sys_version = "HTTP/1.1", "NoosHome", ""; timeout = 20
    def log_message(self, *a): pass
    def do_POST(self):
        ag = self.server.app.hub.agents; n = int(self.headers.get("Content-Length") or 0); code, out, extra = 404, {}, {}
        if not 0 < n <= 16384: self.close_connection = True; n = 0
        b = self.rfile.read(n) if n else b"{}"
        try:
            if self.path == "/pair": d = json.loads(b); code, out = 200, ag.pair(d["code"], d.get("os", ""))
            elif self.path == "/push": g = self.headers.get; m, t = ag.push(g("X-Agent"), g("X-Time"), g("X-Nonce", "")[:64], g("X-Sign"), b); code, out, extra = 200, {"ok": True}, {"X-Time": str(t), "X-Sign": m}
        except AgentError as e: code, out = 403, {"error": str(e)}
        except (ValueError, KeyError, TypeError, AttributeError): code, out = 400, {"error": "data"}
        d = json.dumps(out, ensure_ascii=False).encode(); self.send_response(code); self.send_header("Content-Length", str(len(d)))
        for k, v in extra.items(): self.send_header(k, v)
        self.end_headers(); self.wfile.write(d)
class AgentServer(Server):
    def __init__(self, app, address, tls): super().__init__(app, address, [], tls); self.RequestHandlerClass = AgentHandler
