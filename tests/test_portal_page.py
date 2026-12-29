import json, os, socketserver, threading, unittest
from util import *
SHA = "a1" * 20
class Runner(socketserver.ThreadingUnixStreamServer):
    """Stands in for the portal process: remembers each call and gives a prepared answer."""
    daemon_threads = True
    def __init__(self, path):
        self.calls, self.answer = [], {}
        class H(socketserver.StreamRequestHandler):
            def handle(s): r = json.loads(s.rfile.readline()); s.server.calls.append(r); a = s.server.answer.get(r["op"], {"result": {"ok": True}}); s.wfile.write(json.dumps(a).encode() + b"\n")
        super().__init__(path, H)
class Page(AppCase):
    def setUp(self):
        super().setUp(); d = os.path.join(self.cfg.dir, "portal"); os.makedirs(d); self.r = Runner(os.path.join(d, "portal.sock")); threading.Thread(target=self.r.serve_forever, daemon=True).start(); self.cfg.data["portal"] = {"enabled": True, "url": "https://portal.example"}; self.src.demo = False
    def tearDown(self): self.src.demo = True; self.r.shutdown(); self.r.server_close(); super().tearDown()
    def audit(self): return [(r["actor"], r["action"], r["resource"], r["change"], r["result"]) for r in self.db.q("SELECT * FROM audit WHERE action LIKE 'portal.%' ORDER BY id")]
    def test_only_the_owner(self):
        every = [("GET", "/api/portal"), ("GET", "/api/portal/quiz/logs")] + [("POST", f"/api/portal/quiz/{v}") for v in web.PORTAL_VERBS]; body = lambda m: None if m == "GET" else {"sha": SHA, "on": True}
        for who, code in ((self.user("view"), 403), (self.user("oper"), 403), (Client(self.base), 401)):
            for m, p in every: self.assertEqual(who(m, p, body(m))[0], code, p)
        self.assertEqual((self.r.calls, self.audit()), ([], []))
    def test_other_sites_are_refused(self):
        c = self.user("boss"); p = "/api/portal/quiz/approve"
        for h in ({"X_CSRF": "bad"}, {"X_CSRF": ""}, {"Origin": "http://evil.example"}): self.assertEqual(c("POST", p, {"sha": SHA}, **h)[0], 403, h)
        self.assertEqual(c("POST", p, {"sha": SHA}, Content_Type="text/plain")[0], 415); self.assertEqual(self.r.calls, [])
    def test_list_and_log(self):
        self.r.answer = {"list": {"result": {"connected": True, "url": "https://portal.example", "limits": {"running": 2, "memory_mb": 512}, "apps": []}}, "logs": {"result": {"text": "<b>hi</b>"}}}; c = self.user("boss")
        self.assertEqual(c("GET", "/api/portal"), (200, {**self.r.answer["list"]["result"], "enabled": True})); self.assertEqual(c("GET", "/api/portal/quiz/logs"), (200, {"text": "<b>hi</b>"})); self.assertEqual(self.r.calls[1], {"op": "logs", "name": "quiz"})
        self.r.answer["logs"] = {"result": "plain"}; self.assertEqual(c("GET", "/api/portal/quiz/logs")[1], {"text": "plain"})
    def test_actions_reach_the_runner(self):
        c = self.user("boss")
        for v in web.PORTAL_VERBS: self.assertEqual(c("POST", f"/api/portal/quiz/{v}", {"sha": SHA, "on": False, "name": "other", "op": "remove"}), (200, {"ok": True}))
        self.assertEqual(self.r.calls, [{"op": v, "name": "quiz", **({"sha": SHA} if v == "approve" else {"on": False} if v == "public" else {})} for v in web.PORTAL_VERBS])
        self.assertEqual([x[:3] + x[4:] for x in self.audit()], [("boss", "portal." + v, "quiz", "ok") for v in web.PORTAL_VERBS]); self.assertIn(SHA, self.audit()[0][3])
    def test_bad_input_never_reaches_the_runner(self):
        c = self.user("boss")
        for v in ("list", "logs", "destroy", "Approve"): self.assertEqual(c("POST", f"/api/portal/quiz/{v}", {})[0], 400, v)
        for n in ("Quiz", "q", "1quiz", "a.b", "a_b", "..", "a" * 32, "-ab"): self.assertEqual([c("POST", f"/api/portal/{n}/stop", {})[0], c("GET", f"/api/portal/{n}/logs")[0]], [400, 400], n)
        for n in ("a%2Fb", "quiz%0a", "a/../b"): self.assertIn(c("POST", f"/api/portal/{n}/stop", {})[0], (400, 404), n)
        for b in ({}, {"sha": ""}, {"sha": "abc"}, {"sha": SHA.upper()}, {"sha": SHA + "\n"}, {"sha": None}, {"sha": [SHA]}): self.assertEqual(c("POST", "/api/portal/quiz/approve", b)[0], 400, b)
        for b in ({}, {"on": 1}, {"on": "false"}): self.assertEqual(c("POST", "/api/portal/quiz/public", b)[0], 400, b)
        self.assertEqual((self.r.calls, self.audit()), ([], []))
    def test_runner_says_no(self):
        self.r.answer["approve"] = {"error": "Code đã đổi\x1fThe code changed, look again"}; c = self.user("boss"); r = c("POST", "/api/portal/quiz/approve", {"sha": SHA})
        self.assertEqual(r, (409, {"error": "Code đã đổi\x1fThe code changed, look again"})); self.assertEqual(self.audit()[0][4], "refused: The code changed, look again")
    def test_down_and_off(self):
        self.r.shutdown(); self.r.server_close(); c = self.user("boss"); self.assertEqual(c("GET", "/api/portal"), (200, {"enabled": True, "down": True})); self.assertEqual(c("POST", "/api/portal/quiz/stop", {})[0], 503); self.assertEqual(c("GET", "/api/portal/quiz/logs")[0], 503); self.assertEqual(self.audit()[0][4], "no answer")
        self.cfg.data["portal"]["enabled"] = False; self.assertEqual(c("GET", "/api/portal"), (200, {"enabled": False, "url": "https://portal.example"})); self.assertEqual(c("POST", "/api/portal/quiz/stop", {})[0], 409)
        self.cfg.data.pop("portal"); self.assertEqual(c("GET", "/api/portal"), (200, {"enabled": False, "url": ""}))
    def test_demo_uses_no_socket(self):
        self.src.demo = True; c = self.user("boss"); get = lambda: {a["name"]: a for a in c("GET", "/api/portal")[1]["apps"]}; w = get()["book-club"]; do = lambda n, v, **b: c("POST", f"/api/portal/{n}/{v}", b)[0]
        self.assertEqual((w["status"], do("book-club", "approve", sha=SHA)), ("waiting", 409)); self.assertEqual(do("book-club", "approve", sha=w["commit"]["sha"]), 200); self.assertEqual(get()["book-club"]["status"], "running")
        self.assertEqual([do("bus-times", "refuse"), do("event-map", "public", on=False), do("event-map", "stop"), do("old-poll", "start"), do("seat-finder", "remove"), do("missing", "stop")], [200] * 5 + [409]); a = get()
        self.assertEqual((a["bus-times"]["status"], a["event-map"]["public"], a["event-map"]["status"], a["old-poll"]["status"], "seat-finder" in a), ("refused", False, "stopped", "running", False)); self.assertIn("demo quiz-night", c("GET", "/api/portal/quiz-night/logs")[1]["text"]); self.assertEqual(self.r.calls, [])
if __name__ == "__main__": unittest.main()
