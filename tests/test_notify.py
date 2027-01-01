import json, unittest
from util import *
from nooshome.i18n import pick
INC = {"title": "Dịch vụ không trả lời\x1fService does not answer", "target": "@everyone"}
class Channels(AppCase):
    def setUp(self): super().setUp(); self.got = []; self.code = 200; self.f = FakeHTTP(lambda m, p, b, h: (self.got.append((m, p, b.decode(), dict(h))), (self.code, b""))[1])
    def tearDown(self): self.f.close(); super().tearDown()
    def test_ntfy_message(self):
        self.cfg.update({"notify": {"ntfy": {"enabled": True, "url": self.f.url + "/topic?x=1"}}}); self.cfg.set_secret("ntfy_token", "tk_1"); n = self.hub.notifier; n.push("firing", INC); n.push("resolved", INC); n.flush(); a, b = self.got
        self.assertEqual(a[:2], ("POST", "/topic?x=1")); self.assertIn("(@everyone)", a[2]); self.assertEqual((a[3]["Authorization"], a[3]["Priority"], b[3]["Priority"]), ("Bearer tk_1", "high", "default")); self.assertEqual(self.db.q("SELECT * FROM outbox"), [])
    def test_discord_never_mentions_anyone(self):
        self.cfg.update({"notify": {"discord": {"enabled": True}}}); self.cfg.set_secret("discord_url", self.f.url + "/api/webhooks/1/x"); self.hub.notifier.push("firing", INC); self.hub.notifier.flush(); d = json.loads(self.got[0][2]); self.assertEqual(d["allowed_mentions"], {"parse": []}); self.assertIn("@everyone", d["content"])
    def test_a_refused_message_is_kept_for_later(self):
        self.code = 500; self.cfg.update({"notify": {"webhook": {"enabled": True, "url": self.f.url}}}); self.hub.notifier.push("firing", INC); self.hub.notifier.flush(); self.assertEqual(self.db.one("SELECT tries FROM outbox")["tries"], 1)
    def test_test_button(self):
        b, o = self.user("boss"), self.user("oper"); self.assertEqual(b("POST", "/api/notify/test", {})[0], 409); self.src.demo = False; self.assertEqual(o("POST", "/api/notify/test", {})[0], 403); self.assertEqual(b("POST", "/api/notify/test", {}), (200, {}))
        self.cfg.update({"notify": {"ntfy": {"enabled": True, "url": self.f.url + "/t"}, "webhook": {"enabled": True, "url": "http://127.0.0.1:1/secret"}, "discord": {"enabled": True}}}); r = b("POST", "/api/notify/test", {})[1]; self.assertIsNone(r["ntfy"]); self.assertEqual(r["webhook"], "ConnectionRefusedError"); self.assertIn("not filled in", r["discord"])
        self.code = 404; self.assertEqual(b("POST", "/api/notify/test", {})[1]["ntfy"], "HTTP 404")
class Settings(AppCase):
    def test_secrets_are_checked_and_never_shown(self):
        b = self.user("boss"); n = {"telegram": {"enabled": False, "chat": ""}, "webhook": {"enabled": False, "url": ""}, "ntfy": {"enabled": True, "url": "https://ntfy.example/t"}, "discord": {"enabled": True}}
        for bad in ("http://discord.com/api/webhooks/1/x", "https://discord.com.evil.example/api/webhooks/1/x", "https://evil.example/api/webhooks/1/x", "https://discord.com/login"): self.assertEqual(b("POST", "/api/settings", {"notify": n, "discord_url": bad})[0], 400, bad)
        self.assertFalse(self.cfg["notify"]["discord"]["enabled"]); self.assertEqual(b("POST", "/api/settings", {"notify": n, "ntfy_token": "a\r\nX: 1"})[0], 400)
        c, r = b("POST", "/api/settings", {"notify": n, "discord_url": "https://discord.com/api/webhooks/1/hush", "ntfy_token": "tk_hush"}); self.assertEqual(c, 200); self.assertNotIn("hush", json.dumps(r)); self.assertTrue(r["secrets"]["discord_url"] and r["secrets"]["ntfy_token"])
        n.pop("ntfy"); self.assertEqual(b("POST", "/api/settings", {"notify": n})[1]["notify"]["ntfy"]["url"], "https://ntfy.example/t")
if __name__ == "__main__": unittest.main()
