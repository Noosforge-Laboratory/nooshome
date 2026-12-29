import time, unittest
from util import *
from nooshome import db, ports, traffic
SS = '''ESTAB 0 0 192.168.1.5:40208 1.2.3.4:443 users:(("chrome",pid=77,fd=31)) cubic bytes_sent:120 bytes_acked:100 bytes_received:5000 segs_out:1
ESTAB 0 0 [::ffff:192.168.1.5]:8788 [::ffff:192.168.1.9]:5000 cubic bytes_acked:7
ESTAB 0 0 127.0.0.1:1 127.0.0.1:2 users:(("x",pid=1,fd=3)) bytes_acked:999999 bytes_received:999999
TIME-WAIT 0 0 192.168.1.5:1 1.2.3.4:443
'''
class Usage(unittest.TestCase):
    def setUp(self): self.tmp = tempfile.TemporaryDirectory(); self.p = os.path.join(self.tmp.name, "x.db"); self.s = db.Store(self.p); self.t = traffic.Traffic(self.s); self.now = int(time.time())
    def tearDown(self): self.s.close(); self.tmp.cleanup()
    def rows(self, kind): self.t.flush(); return {r["name"]: (r["rx"], r["tx"]) for r in self.s.q("SELECT name,sum(rx) rx,sum(tx) tx FROM usage WHERE kind=? GROUP BY name", (kind,))}
    def test_parse(self):
        r = traffic.parse_ss(SS); self.assertEqual(len(r), 3); self.assertEqual((r[0]["app"], r[0]["rx"], r[0]["tx"], r[0]["peer"], r[0]["port"]), ("chrome", 5000, 100, "1.2.3.4", 443)); self.assertEqual((r[1]["local"], r[1]["peer"], r[1]["app"], r[1]["rx"]), ("192.168.1.5", "192.168.1.9", "", 0))
    def test_programs_skip_loopback_and_old_bytes(self):
        own = {"192.168.1.5"}; self.t.programs(traffic.parse_ss(SS), own, self.now); self.assertEqual(self.rows("app"), {}); self.assertIsNone(self.t.live[0]["rx_rate"])
        more = SS.replace("bytes_received:5000", "bytes_received:6000") + 'ESTAB 0 0 192.168.1.5:9 5.6.7.8:443 users:(("git",pid=9,fd=1)) bytes_acked:10 bytes_received:400\n'
        self.t.programs(traffic.parse_ss(more), own, self.now + 10); self.assertEqual(self.rows("app"), {"chrome": (1000, 0), "git": (400, 10)}); self.assertEqual(self.t.live[0], {"name": "chrome", "conns": 1, "rx_rate": 100, "tx_rate": 0})
    def test_counter_baseline_and_reset(self):
        c = lambda rx, tx: self.t.count("if", {"w": ("w", rx, tx)}, self.now); c(10**9, 5); self.assertEqual(self.rows("if"), {}); c(10**9 + 500, 25); c(40, 3); self.assertEqual(self.rows("if"), {"w": (540, 23)}); self.assertEqual(self.t.today(self.now), {"rx": 540, "tx": 23})
    def test_restart_keeps_counting_once(self):
        c = lambda t, rx: t.count("if", {"w": ("w", rx, 0)}, self.now); c(self.t, 100); c(self.t, 300); self.t.flush(); t = traffic.Traffic(self.s); t.restore(self.now - 9000, self.now); c(t, 350); t.flush(); self.assertEqual(self.rows("if")["w"][0], 250)
        t = traffic.Traffic(self.s); t.restore(self.now - 9000, self.now + 7200); c(t, 9999); t.flush(); self.assertEqual(self.rows("if")["w"][0], 250)
        t = traffic.Traffic(self.s); t.restore(self.now + 5, self.now + 60); c(t, 70); t.flush(); self.assertEqual(self.rows("if")["w"][0], 320)
    def test_meter_counts_everything_once(self):
        own = {"192.168.1.5"}; f = traffic.parse_ss(SS); m = lambda run, **a: {"run": run, "apps": {k.replace("docker_", "docker:"): v for k, v in a.items()}}; go = lambda x, t: self.t.programs(f, own, self.now + t, x, {"abc": "web"})
        go(m("1", chrome=[9000, 10], docker_abc=[5, 5]), 0); self.assertEqual(self.rows("app"), {}); go(m("1", chrome=[9500, 30], docker_abc=[105, 5], new=[7, 0]), 2)
        self.assertEqual(self.rows("app"), {"chrome": (500, 20), "container web": (100, 0), "new": (7, 0)}); self.assertEqual((self.t.live[0]["name"], self.t.live[0]["rx_rate"]), ("chrome", 250)); self.assertTrue(self.t.exact)
        go(m("2", chrome=[40, 0]), 4); self.assertEqual(self.rows("app")["chrome"], (500, 20)); go(m("2", chrome=[90, 0]), 6); self.assertEqual(self.rows("app")["chrome"], (550, 20))
    def test_meter_output(self):
        import importlib.util; sp = importlib.util.spec_from_file_location("meter", os.path.join(os.path.dirname(__file__), "..", "deploy", "meter.py")); mt = importlib.util.module_from_spec(sp); sp.loader.exec_module(mt); tot, me = {}, str(os.getpid())
        self.assertFalse(mt.add(tot, '{"type": "attached_probes", "data": {"probes": 8}}', {})); mt.add(tot, json.dumps({"type": "map", "data": {"@rx": {me: 100, "999999999": 5}}}), {}); self.assertTrue(mt.add(tot, json.dumps({"type": "map", "data": {"@tx": {me: 7}}}), {})); mt.add(tot, "noise", {}); self.assertEqual(sorted(tot.values()), [[5, 0], [100, 7]])
    def test_backfill_from_history(self):
        h = self.now // 3600 * 3600 - 7200
        for t in range(h, h + 3600, 5): self.s.add(t, {"if.w.rx": 100, "if.w.tx": 10}, 5)
        self.s.flush(); self.s.rollup(self.now); self.t = traffic.Traffic(self.s); self.assertEqual(self.rows("if"), {"w": (360000, 36000)})
    def test_report_periods(self):
        n = traffic.midnight(1_800_000_000) + 12 * 3600
        for d, v in ((0, 5), (1, 7), (40, 11)): self.t.add("if", "w", v, 1, n - d * 86400)
        r = self.t.report("7d", n); self.assertEqual([x[1] for x in r["rows"]], [None] * 5 + [7, 5]); self.assertEqual((r["totals"]["today"]["rx"], r["totals"]["yesterday"]["rx"], r["totals"]["week"]["rx"]), (5, 7, 12)); self.assertEqual(r["heat"]["cells"][6 * 24 + 12], 6); self.assertIsNone(r["wan"])
        y = self.t.report("12m", n)["rows"]; self.assertEqual(len(y), 12); self.assertEqual(sum(x[1] or 0 for x in y), 23); self.assertEqual([len(self.t.report(s, n)["rows"]) for s in ("24h", "30d")], [24, 30])
    def test_retention(self):
        for d in (1, 100, 500): self.t.add("if", "w", 1, 1, self.now - d * 86400); self.t.add("app", "a", 1, 1, self.now - d * 86400)
        self.t.flush(); self.s.prune(self.now); self.assertEqual({k: self.s.one("SELECT count(*) n FROM usage WHERE kind=?", (k,))["n"] for k in ("if", "app")}, {"if": 2, "app": 1})
class Api(AppCase):
    def test_roles_and_shape(self):
        self.hub.do_traffic(); v = self.user("view"); o = self.user("oper"); s, r = v("GET", "/api/traffic?span=24h"); self.assertEqual((s, len(r["rows"]), len(r["heat"]["cells"])), (200, 24, 168)); self.assertEqual(v("GET", "/api/traffic?span=9y")[0], 400); self.assertEqual(v("GET", "/api/connections")[0], 403)
        r = o("GET", "/api/connections")[1]; self.assertEqual(r["count"], 5); self.assertNotIn("203.0.113", json.dumps(self.hub.data("traffic"))); self.assertNotIn("203.0.113", json.dumps(self.db.q("SELECT * FROM usage")))
class PortsAndBlocking(AppCase):
    def test_ports(self):
        self.hub.do_docker(); self.hub.do_ports(); d = self.user("view")("GET", "/api/state")[1]["sections"]["ports"]["data"]; r = {(x["proto"], x["port"]): x for x in d["rows"]}
        self.assertTrue(r["tcp", 22]["wifi"]); self.assertIn("SSH", r["tcp", 22]["why"]); self.assertFalse(r["tcp", 631]["wifi"]); self.assertEqual(r["tcp", 8100]["container"], "photos-web"); self.assertIsNone(r["tcp", 8080]["why"])
    def test_links(self):
        self.hub.do_docker(); self.hub.do_ports(); self.hub.do_links(); d = {x["port"]: x for x in self.user("view")("GET", "/api/state")[1]["sections"]["links"]["data"]}
        self.assertEqual(set(d), {631, 8080, 8100}); self.assertEqual([(u["where"], u["url"]) for u in d[8100]["urls"]], [("here", "http://localhost:8100/"), ("internet", "https://demo-server.example.ts.net/")]); self.assertEqual(d[8100]["name"], "photos-web")
    def test_links_ask_once_and_merge(self):
        from nooshome import links
        asked = []; mk = lambda p, a, s, n="nooshome": {"proto": "tcp", "port": p, "temp": False, "name": n, "program": "python3", "pid": 5, "addresses": a, "scopes": s, "container": None, "why": None, "since": 1}
        k = links.Links(lambda a, p: asked.append((a, p)) or {"scheme": "https" if p == 2 else "http", "code": 404 if p == 3 else 200, "title": ""}, lambda: '{"Web":{"h.ts.net:8444":{"Handlers":{"/":{"Proxy":"unix:/run/x/tram.sock"}}}}}')
        rows = [mk(1, ["127.0.0.1"], ["loopback"]), mk(2, ["10.0.0.5"], ["lan"]), mk(3, ["*"], ["all"], "x"), mk(22, ["*"], ["all"], "ssh")]; l = k.sample(rows, ["10.0.0.5"], ["100.64.0.9"], 9000); k.sample(rows, ["10.0.0.5"], [], 9060)
        self.assertEqual(asked, [("127.0.0.1", 1), ("10.0.0.5", 2), ("127.0.0.1", 3)]); self.assertEqual([(x["name"], x["root"], [u["url"] for u in x["urls"]]) for x in l], [("Local Host", True, ["https://h.ts.net:8444/"]), ("NoosHome", True, ["http://localhost:1/", "https://10.0.0.5:2/"]), ("x", False, ["http://localhost:3/", "http://10.0.0.5:3/", "http://100.64.0.9:3/"])])
        k.sample([{**rows[0], "pid": 6}], [], [], 9070); self.assertEqual(len(asked), 4); self.assertEqual(links.served("oops"), [])
    def test_scopes_and_grouping(self):
        x = "udp UNCONN 0 0 {}:{} 0.0.0.0:* users:((\"p\",pid=1,fd=1)) cgroup:/user.slice/user@1000.service/a.scope"; l = ports.Ports().sample((), {"192.168.1.5"}, "\n".join(x.format(a, p) for a, p in (("0.0.0.0", 40001), ("0.0.0.0", 40002), ("239.255.255.250", 3702), ("172.17.0.1", 3702), ("192.168.1.5", 9), ("100.70.1.1%tailscale0", 10), ("[::1]", 11))))
        self.assertEqual([(r["port"], r["scopes"], len(r["ports"])) for r in l], [(9, ["lan"], 1), (40001, ["all"], 2), (10, ["vpn"], 1), (11, ["loopback"], 1), (3702, ["docker"], 1)])
    def test_new_port_makes_one_event(self):
        base = self.src.ports([], set()); self.src.ports = lambda c, k: base; [self.hub.do_ports() for _ in range(4)]; more = base + [{**base[0], "port": 9999, "wifi": True, "temp": False}]; self.src.ports = lambda c, k: more; self.hub.do_ports(); self.src.ports = lambda c, k: base; self.hub.do_ports(); self.src.ports = lambda c, k: more; self.hub.do_ports()
        self.assertEqual(len(self.db.q("SELECT * FROM events WHERE kind='port'")), 1)
    def test_blocking_without_login(self):
        self.hub.do_adblock(); self.assertEqual([(x["who"], x["blocked"], x["asked"]) for x in self.hub.data("adblock")], [("here", 3, 3), ("wifi", 3, 3)])
        self.src.ask = lambda s, n, p=53: {"ok": n == "example.com", "answers": []}; self.hub.do_adblock(); self.assertEqual(self.hub.data("adblock")[0]["asked"], 0)
    def test_speed_and_pause(self):
        self.hub.do_speed(); self.assertEqual(len(self.hub.speed), 0); self.hub.speed_last = (time.time() - 2, 0, 0, ["eth0"]); self.src.card_bytes = lambda n: (4000, 200); self.hub.do_speed(); p = self.user("view")("GET", "/api/speed")[1]["rows"][-1]; self.assertAlmostEqual(p[1], 2000, delta=60); self.assertAlmostEqual(p[2], 100, delta=5)
        self.hub.speed_last = (time.time() - 500, 0, 0, ["eth0"]); self.hub.do_speed(); self.assertIsNone(self.hub.speed[-1][1])
if __name__ == "__main__": unittest.main()
