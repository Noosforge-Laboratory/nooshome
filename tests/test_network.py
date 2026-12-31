import copy, json, os, socket, socketserver, struct, tempfile, threading, time, unittest
from util import *
from nooshome import dnsdiag, helper, net
from nooshome.adguard import AdGuard, AdGuardError
from nooshome.i18n import pick
from nooshome.router import OpenWrtRouter, RouterError
OK = {"ok": True, "ms": 2, "rcode": "NOERROR", "answers": ["1.2.3.4"]}; NO = {"ok": False, "error": "refused", "ms": None, "answers": []}
def evidence(**k):
    e = {"t": 1, "input": {"client": "192.168.1.50", "dns_ip": "192.168.1.10", "adguard_ip": "192.168.1.10", "adguard_port": 100, "token": "nh-x.example.com", "ad_domain": ""}, "native": True, "container": None, "sockets": [{"proto": "udp", "address": "0.0.0.0", "port": 100, "scope": "all"}], "direct": {"udp": OK, "tcp": OK}, "lan": {"udp": OK, "tcp": OK}, "router_is_dns": False, "dhcp": [], "dhcp_source": "manual", "forward": True, "phone": {"seen": False, "hit": None}, "log": {"enabled": True, "anonymous": False}, "filter": None, "protection": True}; e.update(k); return e
def run(**k): s = dnsdiag.conclude(evidence(**k)); return s, {x["id"]: x for x in s}
HIT = {"name": "nh-x.example.com", "time": "10:00", "client": "192.168.1.50"}; SEEN = {"seen": True, "hit": HIT, "matches_client": True, "from_router": False}
class Wizard(unittest.TestCase):
    def test_only_port_100(self): _, s = run(lan={"udp": NO, "tcp": NO}, forward=None); self.assertEqual(s[2]["state"], "bad"); self.assertIn("53", pick(s[7]["result"])); self.assertIn("forwarder", pick(s[7]["fix"])); self.assertEqual(s[7]["state"], "bad")
    def test_forwarder_works(self): _, s = run(); self.assertEqual(s[2]["state"], "ok"); self.assertNotEqual(s[7]["state"], "bad")
    def test_udp_only(self): _, s = run(lan={"udp": OK, "tcp": NO}); self.assertEqual(s[2]["state"], "warn"); self.assertIn("UDP", pick(s[2]["fix"]))
    def test_no_phone_evidence(self): e = evidence(phone=None); e["input"]["token"] = ""; s = {x["id"]: x for x in dnsdiag.conclude(e)}; self.assertEqual(s[4]["state"], "unknown"); self.assertEqual(s[7]["state"], "unknown"); self.assertIn("Chưa có bằng chứng", pick(s[7]["result"]))
    def test_phone_missing_is_a_guess(self): _, s = run(); self.assertEqual(s[5]["certainty"], "low"); self.assertEqual(s[7]["state"], "warn")
    def test_allowlisted(self): _, s = run(phone=SEEN, filter={"name": "ads.example", "blocked": False, "allowed": True, "rules": ["@@||ads.example^"]}); self.assertEqual(s[4]["state"], "ok"); self.assertIn("rule cho phép", pick(s[7]["result"])); self.assertEqual(s[7]["certainty"], "high")
    def test_router_hides_client(self): _, s = run(phone={"seen": True, "hit": {**HIT, "client": "192.168.1.1"}, "matches_client": False, "from_router": True}); self.assertEqual(s[4]["state"], "warn"); self.assertIn("router", pick(s[4]["result"]))
    def test_loopback_only(self): _, s = run(sockets=[{"proto": "udp", "address": "127.0.0.1", "port": 100, "scope": "loopback"}]); self.assertEqual(s[1]["state"], "bad")
    def test_every_step_has_source_time_and_place(self):
        for x in run()[0]: self.assertTrue(x["source"] and x["t"] and x["where"] and x["certainty"])
class Udp(socketserver.BaseRequestHandler):
    def handle(self): d, s = self.request; s.sendto(d[:2] + b"\x81\x80" + d[4:6] + b"\0\1\0\0\0\0" + d[12:] + b"\xc0\x0c\0\1\0\1\0\0\0\x3c\0\4\0\0\0\0", self.client_address)
class RealPackets(unittest.TestCase):
    def test_udp_answers_tcp_refused(self):
        s = socketserver.ThreadingUDPServer(("127.0.0.1", 0), Udp); threading.Thread(target=s.serve_forever, daemon=True).start(); p = s.server_address[1]; u = net.dns_query("127.0.0.1", "ads.example", p); self.assertTrue(u["ok"]); self.assertTrue(net.blocked(u)); t = net.dns_query("127.0.0.1", "ads.example", p, "tcp", 1); self.assertEqual((t["ok"], t["error"]), (False, "refused")); s.shutdown(); s.server_close()
    def test_silent_port_is_not_dns(self):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.bind(("127.0.0.1", 0)); self.assertEqual(net.dns_query("127.0.0.1", "a.example", s.getsockname()[1], timeout=.3)["error"], "timeout"); s.close()
class Verdicts(AppCase):
    def net(self, gw, dns, web): self.src.ping = lambda ip: {"ok": gw, "ms": 1, "error": None}; self.src.dns = lambda: {"ok": dns, "ms": 1, "error": None, "server": "x"}; self.src.check = lambda k, t: {"ok": web, "ms": 1, "error": None}; [self.hub.do_net() for _ in range(7)]; return self.hub.data("net")["verdict"], {i["rule"] for i in self.hub.alerts.open() if i["state"] == "firing"} & {"dns_down", "gateway_down", "internet_down"}
    def test_gateway_ok_dns_fails(self): self.assertEqual(self.net(True, False, False), ("dns", {"dns_down"}))
    def test_gateway_fails(self): self.assertEqual(self.net(False, True, False), ("gateway", {"gateway_down"}))
    def test_ping_blocked_is_not_an_outage(self): self.assertEqual(self.net(False, True, True)[0], "ok")
    def test_internet_only(self): self.assertEqual(self.net(True, True, False), ("internet", {"internet_down"}))
    def test_under_a_minute_is_not_an_outage(self): self.src.dns = lambda: {"ok": False, "ms": None, "error": "timeout", "server": "x"}; [self.hub.do_net() for _ in range(6)]; self.assertFalse([i for i in self.hub.alerts.open() if i["rule"] == "dns_down" and i["state"] == "firing"])
    def test_dns_fine_one_app_stopped(self):
        self.db.run("INSERT INTO services(name,type,target,container) VALUES('Git','http','http://git.example/','home-git'),('Notes','http','http://notes.example/','notes-app')"); self.helper.s["home-git"]["state"] = "exited"; self.hub.do_docker(); self.src.check = lambda k, t: {"ok": "git" not in t, "ms": 5, "error": "refused" if "git" in t else None}; [self.hub.do_services() for _ in range(3)]; f = [i for i in self.hub.alerts.open() if i["rule"] == "service_down"]; self.assertEqual([i["target"] for i in f], ["Git"]); self.assertIn("home-git", f[0]["value"]); self.assertNotIn("dns_down", {i["rule"] for i in self.hub.alerts.open()})
class LostSources(AppCase):
    def test_docker_permission_lost(self):
        def call(op, **k): raise helper.Refused("Không có quyền vào Docker\x1fNo permission to use Docker")
        self.helper.call = call; self.hub.do_docker(); s = self.hub.state["docker"]; self.assertEqual(s["kind"], "permission"); self.assertTrue(s["data"]); self.assertEqual({i["rule"] for i in self.hub.alerts.open() if i["target"] == "docker"}, {"source_lost"}); c = self.user("view"); self.assertEqual(c("GET", "/api/state")[0], 200); self.hub.do_host(); self.assertIsNone(self.hub.state["host"]["error"])
    def test_adguard_wrong_password_and_changed_api(self):
        for code, body, kind in ((401, b"", "auth"), (200, {"new": 1}, "api"), (200, b"<html>", "api"), (404, b"", "api")):
            f = FakeHTTP(lambda *a: (code, body)); self.src.adguard = lambda: AdGuard(f.url, "a", "b"); self.hub.do_adguard(); s = self.hub.state["adguard"]; self.assertEqual(s["kind"], kind); self.assertIn("AdGuard", s["error"]); f.close()
        self.src.adguard = lambda: AdGuard("http://127.0.0.1:1"); self.hub.do_adguard(); self.assertEqual(self.hub.state["adguard"]["kind"], "down"); self.assertIsNone(self.hub.state["net"]["error"])
    def test_router_without_device_stats(self):
        from nooshome.router import ManualRouter
        self.src.router = lambda: ManualRouter({"dhcp_dns": []}); self.hub.router_api = None; self.hub.do_router(); r = self.hub.data("router"); self.assertIsNone(r["wan"]); self.assertEqual(r["capabilities"], {"read": [], "write": []}); self.hub.do_devices(); self.assertTrue(self.hub.data("devices"))
class Ubus:
    def __init__(self, deny=()): self.fw, self.deny = {}, set(deny)
    def __call__(self, m, p, b, h):
        q = json.loads(b); sid, o, f, a = q["params"]; k = f"{o}.{f}"; r = [0, {}]
        if k == "session.login": r = [0, {"ubus_rpc_session": "s" * 32}] if a["password"] == "right" else [6]
        elif sid != "s" * 32: return 200, {"id": 1, "error": {"code": -32002}}
        elif k in self.deny: r = [6]
        elif k == "network.interface.wan.status": r = [0, {"up": True, "uptime": 50, "l3_device": "wan", "dns-server": ["1.1.1.1"]}]
        elif k == "network.device.status": r = [0, {"statistics": {"rx_bytes": 100, "tx_bytes": 50}}]
        elif k == "luci-rpc.getDHCPLeases": r = [0, {"dhcp_leases": [{"macaddr": "AA:BB:CC:00:00:01", "ipaddr": "192.168.1.20", "hostname": "tv"}]}]
        elif k == "uci.get": r = [0, {"values": {"lan": {"dhcp_option": ["6,192.168.1.10"]}}}] if a["config"] == "dhcp" else [0, {"values": self.fw}]
        elif k == "iwinfo.devices": r = [0, {"devices": []}]
        elif k == "uci.add": self.fw[a["name"]] = a["values"]
        elif k == "uci.delete": self.fw.pop(a["section"], None)
        return 200, {"id": 1, "result": r}
class OpenWrt(unittest.TestCase):
    def test_read_write_and_partial_rights(self):
        u = Ubus(); f = FakeHTTP(u); r = OpenWrtRouter({"url": f.url, "user": "x", "allow_write": True}, "right"); s = r.snapshot(); self.assertEqual((s["wan"]["rx"], s["leases"][0]["hostname"], s["dhcp_dns"], s["errors"]), (100, "tv", ["192.168.1.10"], [])); k = r.pause("aa:bb:cc:00:00:01"); self.assertEqual(r.paused(), [k]); r.resume(k); self.assertEqual(r.paused(), [])
        for bad in ("lan", "nooshome_x; rm"): self.assertRaises(RouterError, r.resume, bad)
        u.deny = {"luci-rpc.getDHCPLeases"}; s = r.snapshot(); self.assertEqual(s["leases"], []); self.assertEqual(len(s["errors"]), 1); self.assertTrue(s["wan"]); self.assertRaises(RouterError, OpenWrtRouter({"url": f.url, "allow_write": False}, "right").pause, "aa:bb:cc:00:00:01"); self.assertTrue(OpenWrtRouter({"url": f.url}, "wrong").snapshot()["errors"]); f.close()
BIN = os.environ.get("ADGUARD_BIN", "/opt/AdGuardHome/AdGuardHome")
class RealAdGuard(unittest.TestCase):
    """A second, throw-away AdGuard Home on its own ports. The installed one is not contacted."""
    def test_against_the_real_program(self):
        import subprocess
        if not os.access(BIN, os.X_OK): self.skipTest("AdGuard Home program not found")
        def free():
            s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p
        with tempfile.TemporaryDirectory() as d:
            w, n = free(), free(); up = socketserver.ThreadingUDPServer(("127.0.0.1", 0), Udp); threading.Thread(target=up.serve_forever, daemon=True).start()
            open(d + "/a.yaml", "w").write(f"http:\n  address: 127.0.0.1:{w}\nusers: []\ndns:\n  bind_hosts: [127.0.0.1]\n  port: {n}\n  upstream_dns: ['127.0.0.1:{up.server_address[1]}']\n  bootstrap_dns: ['127.0.0.1:{up.server_address[1]}']\nfiltering:\n  protection_enabled: true\n  filtering_enabled: true\nuser_rules: ['||ads.example^']\nfilters: []\nquerylog:\n  enabled: true\nschema_version: 29\n"); p = subprocess.Popen([BIN, "-c", d + "/a.yaml", "-w", d, "--no-check-update"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                a = AdGuard(f"http://127.0.0.1:{w}")
                for _ in range(60):
                    try: a.summary(); break
                    except AdGuardError: time.sleep(.25)
                s = a.summary(); self.assertTrue(s["protection"]); self.assertEqual(a.rules(), ["||ads.example^"])
                for proto in ("udp", "tcp"): self.assertTrue(net.blocked(net.dns_query("127.0.0.1", "ads.example", n, proto)))
                c = a.check("ads.example"); self.assertTrue(c["blocked"]); a.set_rules(["||ads.example^", "@@||ads.example^"]); self.assertTrue(a.check("ads.example")["allowed"]); a.pause(5); self.assertFalse(a.status()["protection_enabled"]); self.assertGreater(a.summary()["resume_in"], 290); a.resume(); self.assertTrue(a.status()["protection_enabled"])
                tok = dnsdiag.new_token("example.com"); net.dns_query("127.0.0.1", tok, n); time.sleep(.5); self.assertEqual(a.log(tok)[0]["name"], tok); self.assertEqual(len(a.upstreams()), 1); self.assertIsNotNone(a.log_info())
                a.call("POST", "protection", {"enabled": False, "duration": 1500}); time.sleep(2.2); self.assertTrue(a.status()["protection_enabled"], "resumes by itself")
            finally: p.terminate(); p.wait(10); up.shutdown(); up.server_close()
if __name__ == "__main__": unittest.main()
