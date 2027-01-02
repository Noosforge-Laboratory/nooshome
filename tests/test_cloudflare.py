import time, unittest
from util import AppCase
from nooshome import cloud, gate
from nooshome.demo import DemoCloud
from nooshome.helper import Refused
A = "1" * 32
class Broken(DemoCloud):
    def accounts(self): raise Refused("expired")
class Page(AppCase):
    def setUp(self): super().setUp(); self.hub.clouds = {"studio": DemoCloud(0), "club": DemoCloud(1)}; self.c = self.user("boss"); self.old = self.hub.clouds["studio"].live["shop"][1]
    def ask(self, **a): return self.c("POST", "/api/plan", {"kind": "cloudflare", "target": f"studio/{A}/shop", "verb": "rollback", "args": {"version": self.old}, **a})
    def test_overview(self):
        for s, n in (("24h", 24), ("7d", 7), ("30d", 30)):
            code, d = self.c("GET", f"/api/cloudflare?span={s}"); self.assertEqual((code, [x["name"] for x in d["accounts"]], d["limit"]), (200, ["studio", "club"], 100000))
            a = d["accounts"][0]; self.assertEqual(len(a["chart"]), n); self.assertEqual(a["requests"], sum(w["requests"] for w in a["workers"])); self.assertEqual(a["errors"], sum(w["errors"] for w in a["workers"])); self.assertEqual(len(a["workers"]), 4)
        self.assertEqual(self.c("GET", "/api/cloudflare?span=9y")[0], 400)
    def test_chart_has_every_request_once(self):
        now = 1798837200 + 1234; c = DemoCloud(0); d = cloud.report({"studio": c}, "7d", now)["accounts"][0]["chart"]; z = now // 86400 * 86400; self.assertEqual([x[0] for x in d], [z - 86400 * k for k in range(6, -1, -1)])
        self.assertEqual(sum(x[1] + x[2] for x in d), sum(u["requests"] for k, u in c.usage(A, z - 6 * 86400, hourly=True).items() if k < z + 86400))
    def test_one_bad_token_hides_nothing(self): self.hub.clouds["club"] = Broken(1); d = self.c("GET", "/api/cloudflare")[1]["accounts"]; self.assertEqual([(x["name"], x["error"]) for x in d], [("studio", None), ("club", "expired")])
    def test_kept_for_a_minute(self):
        n = []; f = DemoCloud.accounts; self.hub.clouds["studio"].accounts = lambda: n.append(1) or f(self.hub.clouds["studio"])
        for _ in range(3): self.c("GET", "/api/cloudflare")
        self.assertEqual(len(n), 1); self.hub.cf["24h"]["t"] -= 61; self.c("GET", "/api/cloudflare"); self.assertEqual(len(n), 2)
    def test_nothing_connected(self): self.hub.clouds = {}; self.assertEqual(self.c("GET", "/api/cloudflare")[1]["accounts"], [])
    def test_owner_only(self):
        o = self.user("oper")
        for p in ("/api/cloudflare", f"/api/cloudflare/studio/{A}/shop"): self.assertEqual(o("GET", p)[0], 403)
        self.assertEqual(o("POST", "/api/plan", {"kind": "cloudflare", "target": f"studio/{A}/shop", "verb": "rollback", "args": {"version": self.old}})[0], 403)
        self.assertIn("error", gate.ask(self.app, {"method": "GET", "path": "/api/cloudflare"}))
    def test_worker(self):
        d = self.c("GET", f"/api/cloudflare/studio/{A}/shop")[1]; self.assertEqual(len(d["deployments"]), 3); self.assertGreater(d["usage"]["requests"], 0)
        for p in (f"nobody/{A}/shop", "studio/xyz/shop", f"studio/{A}/sh.op"): self.assertEqual(self.c("GET", "/api/cloudflare/" + p)[0], 403)
    def test_roll_back_and_audit(self):
        self.c("GET", "/api/cloudflare"); code, p = self.ask(); self.assertEqual(code, 200); live = self.hub.clouds["studio"].live["shop"]; self.assertNotEqual(live[0], self.old)
        self.assertEqual(self.c("POST", f"/api/plan/{p['id']}/run")[0], 200); self.assertEqual(self.wait(self.c, p["id"])["status"], "done"); self.assertEqual(live[0], self.old); self.assertEqual(self.hub.cf, {})
        self.assertEqual(self.c("POST", f"/api/plan/{p['id']}/run")[0], 403); self.assertEqual(self.db.q("SELECT action,resource FROM audit WHERE action='cloudflare.rollback'"), [{"action": "cloudflare.rollback", "resource": "shop"}])
    def test_not_after_someone_deployed(self):
        p = self.ask()[1]; live = self.hub.clouds["studio"].live["shop"]; live.insert(0, "f" * 8 + "-0000-4000-8000-" + "0" * 12); self.c("POST", f"/api/plan/{p['id']}/run"); self.assertEqual(self.wait(self.c, p["id"])["status"], "failed"); self.assertNotEqual(live[0], self.old)
    def test_only_versions_that_were_live(self):
        for a in ({"args": {"version": "0" * 36}}, {"args": {}}, {"args": {"version": self.hub.clouds["studio"].live["shop"][0]}}, {"verb": "deploy"}, {"target": f"studio/{A}/../x"}, {"target": "studio"}): self.assertEqual(self.ask(**a)[0], 403, a)
