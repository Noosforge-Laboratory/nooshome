import json, os, sqlite3, tempfile, time, unittest
from util import *
from nooshome import tokens
def reply(i, out, model="claude-opus-5-6", t=None, cwd="/srv/x", **k): return json.dumps({"type": "assistant", "cwd": cwd, "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(t or time.time())), "message": {"id": i, "model": model, "content": "TOP SECRET", "usage": {"input_tokens": 2, "cache_creation_input_tokens": 30, "cache_read_input_tokens": 400, "output_tokens": out}}, **k}) + "\n"
class Counting(unittest.TestCase):
    def setUp(self): self.t = tempfile.TemporaryDirectory(); self.addCleanup(self.t.cleanup); self.db = Store(self.t.name + "/x.db"); self.addCleanup(self.db.close); self.f = self.t.name + "/p"; os.makedirs(self.f + "/a/sub")
    def write(self, text, name="a/1.jsonl", mode="a"):
        with open(f"{self.f}/{name}", mode) as h: h.write(text)
    def total(self, x): x.collect(); r = x.report("7d")["total"]; return r["n"], r["fresh"], r["cw"], r["cr"], r["out"]
    def test_each_reply_once(self):
        x = tokens.Tokens(self.db, folder=self.f); self.write(reply("m1", 5) + reply("m1", 50) + reply("s", 9, "<synthetic>") + '{"type":"user","message":{"usage":1,"x":"assistant"}}\nnot json "usage" "assistant"\n')
        self.assertEqual(self.total(x), (1, 2, 30, 400, 50)); self.assertEqual(self.total(x), (1, 2, 30, 400, 50))
        self.write(reply("m1", 50) + reply("m2", 1), "a/sub/copy.jsonl"); self.assertEqual(self.total(x), (2, 4, 60, 800, 51), "a resumed session repeats old replies")
        line = reply("m3", 7); self.write(line[:40]); self.assertEqual(self.total(x)[0], 2); self.write(line[40:]); self.assertEqual(self.total(x)[0], 3, "a half-written line is read when it is complete")
        os.remove(self.f + "/a/1.jsonl"); self.assertEqual(self.total(x)[0], 3, "numbers outlive the log"); self.write(reply("m4", 1), mode="w"); self.assertEqual(self.total(x)[0], 4)
        self.write(reply("old", 1, t=time.time() - 20 * 86400)); self.assertEqual(self.total(x)[0], 4); self.assertEqual(x.report("30d")["total"]["n"], 5)
        self.assertNotIn("SECRET", "\n".join(self.db.con.iterdump()))
    def test_bots(self):
        p = self.t.name + "/bot.db"; c = sqlite3.connect(p); c.execute("CREATE TABLE llm_use(day,requests,usd,tokens_in,tokens_out)"); day = time.strftime("%Y-%m-%d"); c.execute("INSERT INTO llm_use VALUES(?,3,0.5,100,20)", (day,)); c.commit()
        j = self.t.name + "/u.jsonl"; row = {"t": time.time(), "model": "claude-haiku-5-5", "input": 1, "cache_write": 2, "cache_read": 3, "output": 4}
        with open(j, "w") as h: h.write((json.dumps(row) + "\n") * 2)
        x = tokens.Tokens(self.db, [{"name": "A", "unit": "a.service", "tokens": {"type": "sqlite", "path": p}}, {"name": "B", "unit": "b.service", "tokens": {"type": "jsonl", "path": j}}, {"name": "C", "unit": "c.service"}, {"name": "D", "unit": "d.service", "tokens": {"type": "sqlite", "path": self.t.name + "/none.db"}}], self.f)
        self.assertEqual(self.total(x), (5, 102, 4, 6, 28)); c.execute("UPDATE llm_use SET requests=4,tokens_in=150"); c.commit(); c.close(); self.assertEqual(self.total(x), (6, 152, 4, 6, 28))
        self.assertEqual(x.errors, {"D": "OperationalError"}); self.assertFalse(os.path.exists(self.t.name + "/none.db")); self.assertEqual(x.today()["A"]["usd"], .5); self.assertEqual({w["who"]: w["n"] for w in x.report("7d")["who"]}, {"A": 4, "B": 2})
class Plans(unittest.TestCase):
    def test_left(self):
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup); db = Store(t.name + "/x.db"); self.addCleanup(db.close); seen = []; ans = [200, {"tokens_total": 50, "tokens_remaining": 31, "expires_at": "2027-01-27T13:55:16.419Z"}]
        with open(t.name + "/k", "w") as h: h.write("sk-secret\n")
        g = FakeHTTP(lambda m, p, b, h: seen.append((p, h.get("Authorization"))) or tuple(ans)); self.addCleanup(g.close); x = tokens.Tokens(db, folder=t.name, plans=[{"name": "G", "url": g.url + "/v1/usage", "key_file": t.name + "/k"}, {"name": "H", "url": "http://evil.example/", "key_file": t.name + "/k"}])
        x.ask_plans(); x.ask_plans(); self.assertEqual(seen, [("/v1/usage", "Bearer sk-secret")], "asked once in ten minutes"); a = x.left["G"]; self.assertEqual((a["total"], a["left"], a["ends"], a["error"]), (50, 31, 1801058116, None)); self.assertEqual(x.left["H"]["error"], "ValueError"); self.assertNotIn("sk-secret", json.dumps(x.left))
        ans[:] = [500, {}]; x.asked -= 700; x.ask_plans(); self.assertEqual((x.left["G"]["left"], x.left["G"]["error"]), (31, "HTTP 500"))
        ans[:] = [200, {"tokens_total": "x", "tokens_remaining": 1}]; x.asked -= 700; x.ask_plans(); self.assertEqual((x.left["G"]["left"], x.left["G"]["error"]), (31, "ValueError"))
class Warn(AppCase):
    def body(self): return [r["body"] for r in self.db.q("SELECT body FROM outbox ORDER BY id")]
    def setUp(self):
        super().setUp(); self.addCleanup(setattr, self.src, "demo", True); self.src.demo = False; self.cfg.data["notify"]["telegram"] = {"enabled": True, "chat": "1", "token_file": self.tmp.name + "/tok"}; self.db.run("DELETE FROM outbox")
    def test_plan(self):
        now = time.time(); p = {"name": "G", "total": 100, "left": 50, "ends": now + 9 * 86400}; self.hub.tokens.left = {"G": p, "H": {"name": "H", "error": "HTTP 500"}}; self.hub.check_plans(); self.assertEqual(self.body(), [])
        p["left"] = 9; p["ends"] = now + 2.5 * 86400; self.hub.check_plans(); self.hub.check_plans(); self.assertEqual(self.body(), ["[!] Gói token sắp hết (G): còn 9.0 %", "[!] Gói token sắp hết hạn (G): còn 2 ngày"])
    def test_bot(self):
        self.cfg.data["bots"] = [{"unit": "a.service", "name": "A"}]; u = {"id": "a.service", "scope": "user", "state": "activating", "result": ""}; self.src.units = lambda: [dict(u)]; self.hub.alerts.set_rule("bot_down", seconds=0); self.hub.do_units(); self.assertEqual(self.body(), ["[!] Bot không chạy (A): activating"])
        u["state"] = "active"; self.hub.do_units(); self.hub.alerts.clear["bot_down", "A"] -= 40; self.hub.do_units(); self.assertEqual(self.body()[1:], ["[OK] Bot không chạy (A)"])
    def test_mute_and_token_file(self):
        self.cfg.data["notify"]["mute"] = ["win"]; n = self.hub.notifier
        for t in ("win", "win · RAM", "winter"): n.push("firing", {"title": "x", "target": t, "value": ""})
        self.assertEqual(self.body(), ["[!] x (winter)"]); open(self.tmp.name + "/tok", "w").write("12:ab\n"); self.assertEqual(n._token(), "12:ab"); os.remove(self.tmp.name + "/tok"); n.flush(); self.assertEqual(self.db.one("SELECT tries FROM outbox")["tries"], 1, "a missing file is tried again")
class Page(AppCase):
    def test_who_may_read(self):
        self.assertEqual(self.user("view")("GET", "/api/bots")[0], 403); self.assertEqual(Client(self.base)("GET", "/api/bots")[0], 401); c = self.user("oper"); tokens.demo(self.db); s, d = c("GET", "/api/bots?span=7d"); self.assertEqual((s, len(d["days"])), (200, 7)); self.assertGreater(d["total"]["n"], 0); self.assertEqual(c("GET", "/api/bots?span=9y")[0], 400)
    def test_unit_cpu(self):
        u = {"id": "a.service", "scope": "user", "state": "active", "result": ""}; self.src.units = lambda: [dict(u, cpu_ns=n)]; n = 0; self.hub.do_units(); self.assertIsNone(self.hub.data("units")["units"][0]["cpu"]); t = self.hub.unit_cpu["user", "a.service"][0]
        self.hub.unit_cpu["user", "a.service"] = (t - 10, 0); n = 10 ** 9; self.hub.do_units(); x = self.hub.data("units")["units"][0]; self.assertAlmostEqual(x["cpu"], 10, delta=1); self.assertNotIn("cpu_ns", x)
if __name__ == "__main__": unittest.main()
