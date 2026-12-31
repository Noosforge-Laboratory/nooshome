import json, socket, unittest
from util import *
from nooshome import net
class Packet(unittest.TestCase):
    def test_what_is_sent(self):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.bind(("", 0)); s.settimeout(3)
        try: self.assertEqual(net.wake("aa:bb:cc:00:11:22", [("127.0.0.1", 8)], s.getsockname()[1]), 1); self.assertEqual(s.recv(200), b"\xff" * 6 + bytes.fromhex("aabbcc001122") * 16)
        finally: s.close()
    def test_an_address_that_is_gone_sends_nothing(self): self.assertEqual(net.wake("aa:bb:cc:00:11:22", [("203.0.113.9", 24)], 9999), 0)
class Wake(AppCase):
    def setUp(self): super().setUp(); self.d = next(x for x in self.hub.data("devices") if x["mac"] and not x["gateway"]); self.plan = {"kind": "device", "target": self.d["id"], "verb": "wake"}
    def test_preview_sends_nothing_then_only_real_cards(self):
        b = self.user("boss"); p = b("POST", "/api/plan", self.plan)[1]; self.assertFalse(hasattr(self.src, "woken")); b("POST", f"/api/plan/{p['id']}/run", {}); r = self.wait(b, p["id"]); self.assertEqual(r["status"], "done"); self.assertEqual(self.src.woken, (self.d["mac"], [("192.168.50.10", 24)])); self.assertTrue(self.db.one("SELECT 1 FROM audit WHERE action='device.wake'"))
        self.src.addresses = lambda: [{"dev": "docker0", "ip": "172.17.0.1", "prefix": 16, "scope": "global"}]; self.assertEqual(b("POST", "/api/plan", self.plan)[0], 403)
    def test_operator_needs_the_right(self):
        b, o = self.user("boss"), self.user("oper"); self.assertEqual(o("POST", "/api/plan", self.plan)[0], 403); i = next(u["id"] for u in b("GET", "/api/users")[1] if u["name"] == "oper")
        self.assertEqual(b("PATCH", f"/api/users/{i}", {"grants": ["wake"]})[0], 200); self.assertEqual(o("POST", "/api/plan", self.plan)[0], 200); self.assertEqual(o("POST", "/api/plan", {**self.plan, "verb": "resume"})[0], 403)
if __name__ == "__main__": unittest.main()
