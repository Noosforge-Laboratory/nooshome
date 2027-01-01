import http.client, time, unittest, urllib.request
from util import *
from nooshome import net
from nooshome.i18n import pick
def page(base, path="/status", **h):
    try:
        with urllib.request.urlopen(urllib.request.Request(base + path, headers=h), timeout=10) as r: return r.status, r.read().decode()
    except urllib.error.HTTPError as e:
        with e: return e.code, e.read().decode()
class Keyword(unittest.TestCase):
    def test_page_must_contain_it(self):
        f = FakeHTTP(lambda *a: (200, "<h1>Xin chào</h1>".encode()))
        try:
            self.assertTrue(net.check("http", f.url, "Xin chào")["ok"]); self.assertTrue(net.check("http", f.url)["ok"]); r = net.check("http", f.url, "Tạm biệt"); self.assertFalse(r["ok"]); self.assertIn("Tạm biệt", pick(r["error"])); self.assertIsNotNone(r["ms"])
        finally: f.close()
    def test_error_page_stays_an_http_error(self):
        f = FakeHTTP(lambda *a: (500, b"hello"))
        try: self.assertEqual(net.check("http", f.url, "hello")["error"], "HTTP 500")
        finally: f.close()
    def test_only_the_first_megabyte_is_read(self):
        f = FakeHTTP(lambda *a: (200, b"x" * 3_000_000 + b"END"))
        try: self.assertFalse(net.check("http", f.url, "END")["ok"])
        finally: f.close()
class Uptime(AppCase):
    def test_share_of_answered_checks_ignores_gaps(self):
        now = int(time.time()); self.db.add(now - 7000, {"up.svc.1": 1}, 30)
        for i in range(200): self.db.add(now - 6900 + 30 * i, {"up.svc.1": int(i >= 20)}, 30)
        self.assertAlmostEqual(self.db.uptime("up.svc.1", 86400), 100 * 181 / 201, delta=.1); self.assertIsNone(self.db.uptime("up.svc.2", 86400))
        self.db.flush(); self.db.rollup(); self.assertAlmostEqual(self.db.uptime("up.svc.1", 30 * 86400), 100 * 181 / 201, delta=.1)
class Status(AppCase):
    def add(self): self.boss = self.user("boss"); self.ids = [self.boss("POST", "/api/services", {"name": n, "type": "https", "target": f"https://{t}.example/"})[1]["id"] for n, t in (("Photos <b>", "photos-secret"), ("Private", "private-secret"))]; self.hub.do_services()
    def on(self): self.assertEqual(self.boss("POST", "/api/settings", {"status": {"enabled": True, "title": "Home"}})[0], 200)
    def test_off_by_default_and_only_chosen_names(self):
        self.add(); self.assertEqual(page(self.base)[0], 404); self.on(); c, b = page(self.base); self.assertEqual(c, 200); self.assertNotIn("Photos", b)
        self.assertEqual(self.boss("PATCH", f"/api/services/{self.ids[0]}", {"shown": True})[0], 200); b = page(self.base, "/status?lang=en")[1]; self.assertIn("Photos &lt;b&gt;", b); self.assertIn("All services are running", b)
        for x in ("Private", "secret", "example", "demo-server", "<script"): self.assertNotIn(x, b)
        self.assertIn("Mọi dịch vụ", page(self.base, **{"Accept-Language": "vi-VN"})[1])
    def test_a_new_service_makes_no_claim_about_the_past(self): self.add(); u = self.hub.data("services")[0]["uptime"]; self.assertEqual((u["day"], u["week"], u["month"]), (100, None, None))
    def test_down_then_too_old_is_unknown(self):
        self.add(); self.on(); self.boss("PATCH", f"/api/services/{self.ids[0]}", {"shown": True}); self.src.check = lambda k, t, w="": {"ok": False, "ms": None, "error": "secret-reason"}; [self.hub.do_services() for _ in range(3)]; b = page(self.base, "/status?lang=en")[1]
        self.assertIn("1 service down", b); self.assertIn("ongoing", b); self.assertNotIn("secret-reason", b); self.hub.state["services"]["t"] -= 3600; b = page(self.base, "/status?lang=en")[1]; self.assertIn("No recent measurements", b); self.assertIn("Unknown", b)
    def test_rights_and_bad_input(self):
        self.add(); o = self.user("oper"); self.assertEqual(o("PATCH", f"/api/services/{self.ids[0]}", {"shown": True})[0], 403); self.assertEqual(self.boss("PATCH", "/api/services/999", {"shown": True})[0], 404)
        self.assertEqual(self.boss("POST", "/api/services", {"name": "x", "type": "tcp", "target": "a.example:22", "keyword": "hi"})[0], 400); self.assertEqual(self.boss("PATCH", f"/api/services/{self.ids[0]}", {"keyword": "ok"})[0], 200); self.assertEqual(self.db.one("SELECT keyword FROM services WHERE id=?", (self.ids[0],))["keyword"], "ok")
    def test_other_host_names_are_refused(self):
        self.add(); self.on(); c = http.client.HTTPConnection("127.0.0.1", self.srv.server_port, timeout=5); c.request("GET", "/status", headers={"Host": "evil.example"}); self.assertEqual(c.getresponse().status, 403); c.close()
if __name__ == "__main__": unittest.main()
