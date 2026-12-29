import os, socket, threading, time, unittest
from util import *
class Access(AppCase):
    def test_roles(self):
        n = Client(self.base)
        for p in ("state", "history", "audit", "users", "logs", "settings", "stream"): self.assertEqual(n("GET", "/api/" + p)[0], 401, p)
        v = self.user("view"); self.assertEqual(v("GET", "/api/state")[0], 200)
        for m, p in (("GET", "logs"), ("GET", "audit"), ("GET", "users"), ("GET", "settings"), ("GET", "lan"), ("POST", "lan"), ("POST", "plan"), ("POST", "services"), ("PATCH", "devices/1"), ("POST", "wizard/run"), ("POST", "backup"), ("POST", "rules/cpu_high"), ("POST", "power/cancel"), ("GET", "adguard/log"), ("POST", "agents/pair")): self.assertEqual(v(m, "/api/" + p, {} if m != "GET" else None)[0], 403, p)
        o = self.user("oper")
        for m, p in (("POST", "users"), ("POST", "settings"), ("POST", "lan"), ("GET", "audit"), ("POST", "services")): self.assertEqual(o(m, "/api/" + p, {} if m != "GET" else None)[0], 403, p)
    def test_csrf_origin_host(self):
        c = self.user("boss"); b = {"minutes": 30}; self.assertEqual(c("POST", "/api/silences", b, Origin="http://evil.example")[0], 403); self.assertEqual(c("POST", "/api/silences", b, X_CSRF="wrong")[0], 403); self.assertEqual(c("GET", "/api/state", Host="evil.example")[0], 403); self.assertEqual(c("POST", "/api/silences", b, Content_Type="text/plain")[0], 415); self.assertEqual(c("POST", "/api/silences", b)[0], 200)
    def test_login_limit(self):
        c = Client(self.base); r = [c("POST", "/api/login", {"name": "boss", "password": "wrong"})[0] for _ in range(7)]; self.assertEqual(r[:6], [403] * 6); self.assertEqual(r[6], 429); self.assertEqual(c.login("boss")[0], 429)
    def test_setup_code_once(self):
        self.db.run("DELETE FROM users"); code = self.auth.setup_code(); c = Client(self.base); self.assertEqual(c("POST", "/api/setup", {"code": "bad", "name": "a1", "password": PW})[0], 403); self.assertEqual(c("POST", "/api/setup", {"code": code, "name": "a1", "password": PW})[0], 200); self.assertEqual(c("POST", "/api/setup", {"code": code, "name": "a2", "password": PW})[0], 403); self.assertNotIn(code, str(self.db.q("SELECT * FROM kv")))
    def test_disable_ends_session(self):
        b, v = self.user("boss"), self.user("view"); i = self.db.one("SELECT id FROM users WHERE name='view'")["id"]; self.assertEqual(b("PATCH", f"/api/users/{i}", {"disabled": True})[0], 200); self.assertEqual(v("GET", "/api/state")[0], 401)
    def test_cannot_change_own_role(self): b = self.user("boss"); i = self.db.one("SELECT id FROM users WHERE name='boss'")["id"]; self.assertEqual(b("PATCH", f"/api/users/{i}", {"role": "viewer"})[0], 400)
    def test_static_paths(self):
        import http.client
        for p in ("/../nooshome/auth.py", "/%2e%2e/secrets.json", "/secrets.json", "/.gitignore", "//etc/passwd"): c = http.client.HTTPConnection("127.0.0.1", self.srv.server_port); c.request("GET", p); self.assertEqual(c.getresponse().status, 404, p); c.close()
    def test_page_needs_no_internet(self):
        import re
        d = web.WEB
        for f in ("index.html", "app.js", "viz.js", "base.js", "app.css", "fonts.css"): self.assertFalse(re.findall(r"(?:src|href)=[\"']https?://|url\(https?:|import .* from [\"']https?:", open(os.path.join(d, f)).read()), f)
    def test_double_confirm_runs_once(self):
        b = self.user("boss"); n = []; real = self.helper.call
        def call(op, timeout=0, **a):
            if op == "act": n.append(a); time.sleep(.3)
            return real(op, timeout, **a)
        self.helper.call = call; i = next(c["id"] for c in self.hub.data("docker")["containers"] if c["name"] == "home-git"); p = b("POST", "/api/plan", {"kind": "container", "target": i, "verb": "restart"})[1]; r = []; ts = [threading.Thread(target=lambda: r.append(b("POST", f"/api/plan/{p['id']}/run", {})[0])) for _ in range(6)]; [t.start() for t in ts]; [t.join() for t in ts]; self.assertEqual(sorted(r), [200] + [403] * 5); self.assertEqual(self.wait(b, p["id"])["status"], "done"); self.assertEqual(len(n), 1); self.assertTrue(self.db.one("SELECT 1 FROM audit WHERE action='container.restart' AND actor='boss'"))
    def test_revoked_after_preview(self):
        o = self.user("oper"); uid = self.db.one("SELECT id FROM users WHERE name='oper'")["id"]; i = next(c["id"] for c in self.hub.data("docker")["containers"] if c["name"] == "home-git"); body = {"kind": "container", "target": i, "verb": "stop"}; self.assertEqual(o("POST", "/api/plan", body)[0], 403); self.db.run("INSERT INTO grants VALUES(?,?)", (uid, "container:home-git")); p = o("POST", "/api/plan", body)[1]; self.db.run("DELETE FROM grants"); self.assertEqual(o("POST", f"/api/plan/{p['id']}/run", {})[0], 403); self.assertEqual(self.helper.s["home-git"]["state"], "running"); self.assertEqual(self.db.one("SELECT result FROM audit ORDER BY id DESC LIMIT 1")["result"], "denied")
    def test_other_users_plan_and_expiry(self):
        b = self.user("boss"); p = b("POST", "/api/plan", {"kind": "adguard", "verb": "pause", "args": {"minutes": 5}})[1]; self.assertEqual(self.user("oper")("POST", f"/api/plan/{p['id']}/run", {})[0], 403); self.db.run("UPDATE plans SET expires=1"); self.assertEqual(b("POST", f"/api/plan/{p['id']}/run", {})[0], 403)
    def test_interrupted_plan_is_not_repeated(self):
        self.db.run("INSERT INTO plans VALUES('p1',1,9999999999,1,'boss','container','x','restart','{}','','running',NULL,NULL)"); Actions(self.hub, self.auth); self.assertEqual(self.db.one("SELECT status FROM plans")["status"], "unknown")
    def test_adguard_pause_rules_upstream(self):
        b = self.user("boss"); self.assertEqual(b("POST", "/api/plan", {"kind": "adguard", "verb": "pause", "args": {"minutes": 600}})[0], 403); p = b("POST", "/api/plan", {"kind": "adguard", "verb": "pause", "args": {"minutes": 15}})[1]; b("POST", f"/api/plan/{p['id']}/run", {}); self.assertEqual(self.wait(b, p["id"])["status"], "done"); self.assertFalse(self.src.ag.on()); self.assertGreater(self.hub.data("adguard")["resume_in"], 880)
        p = b("POST", "/api/plan", {"kind": "adguard", "verb": "add_rule", "args": {"rule": "||new.example^"}})[1]; self.src.ag.user_rules.append("||someone.else^"); b("POST", f"/api/plan/{p['id']}/run", {}); self.assertEqual(self.wait(b, p["id"])["status"], "failed"); self.assertNotIn("||new.example^", self.src.ag.user_rules)
        old = self.src.ag.upstreams(); self.src.dns = lambda: {"ok": False}; p = b("POST", "/api/plan", {"kind": "adguard", "verb": "set_upstreams", "args": {"upstreams": ["9.9.9.9"]}})[1]; b("POST", f"/api/plan/{p['id']}/run", {}); self.assertEqual(self.wait(b, p["id"])["status"], "failed"); self.assertEqual(self.src.ag.upstreams(), old)
    def test_router_pause_protects_gateway_and_resumes_after_restart(self):
        b = self.user("boss"); d = {x["mac"]: x["id"] for x in self.hub.data("devices")}; self.assertEqual(b("POST", "/api/plan", {"kind": "device", "target": d["24:00:00:00:00:01"], "verb": "pause", "args": {"minutes": 30}})[0], 403); p = b("POST", "/api/plan", {"kind": "device", "target": d["24:00:00:00:00:22"], "verb": "pause", "args": {"minutes": 30}})[1]; b("POST", f"/api/plan/{p['id']}/run", {}); self.assertEqual(self.wait(b, p["id"])["status"], "done"); self.assertEqual(len(self.src.rt.rules), 1); self.db.run("UPDATE router_pauses SET until=1"); h = Hub(self.cfg, self.db, self.helper, self.src); h.do_due(); self.assertEqual(self.src.rt.rules, set())
    def test_power_locked_by_default(self): self.assertEqual(self.user("boss")("POST", "/api/plan", {"kind": "power", "verb": "reboot", "args": {"at": int(time.time()) + 300}})[0], 403)
    def test_logs_and_settings_hide_secrets(self):
        self.cfg.set_secret("adguard_password", "S3cretValue99"); b = self.user("boss"); self.assertNotIn("abc123secret", str(b("GET", "/api/logs?kind=container&id=000000000001"))); self.assertNotIn("S3cretValue99", str(b("GET", "/api/settings"))); self.assertEqual(os.stat(self.cfg.secret_path).st_mode & 0o77, 0)
    def test_stream_ends_after_logout(self):
        c = self.user("view"); r = c.o.open(self.base + "/api/stream", timeout=20); self.hub.do_host(); got = b"".join(r.readline() for _ in range(3)); self.assertIn(b"retry", got); r.close()
    def test_unknown_input(self):
        b = self.user("boss")
        for p, x in (("/api/plan", {"kind": "exec", "verb": "sh"}), ("/api/plan", {"kind": "container", "target": "../x", "verb": "restart"}), ("/api/services", {"name": "x", "type": "https", "target": "file:///etc/passwd"}), ("/api/services", {"name": "x", "type": "tcp", "target": "x"}), ("/api/wizard/run", {"dns_ip": "8.8.8.8", "adguard_ip": "127.0.0.1", "adguard_port": 53}), ("/api/automations", {"container": "adguardhome", "mode": "auto"})): self.assertIn(b("POST", p, x)[0], (400, 403, 502), x)
if __name__ == "__main__": unittest.main()
