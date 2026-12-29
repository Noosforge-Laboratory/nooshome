import json, os, socket, subprocess, sys, tempfile, threading, time, unittest
from util import *
from nooshome import agents, helper
from nooshome.i18n import pick
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "agent"))
import nooshome_agent as agent
class Fixture(unittest.TestCase):
    """Rules of the helper, checked against a stand-in for Docker."""
    def setUp(self):
        self.t = tempfile.TemporaryDirectory(); self.calls = []; self.j = {"Id": "a" * 64, "Name": "/web", "Image": "sha256:" + "b" * 64, "State": {"Status": "running", "StartedAt": "2026-01-01T00:00:00Z"}}
        def docker(m, u, **k): self.calls.append((m, u)); return self.j if "/json" in u else None
        self.h = helper.Helper(self.t.name, docker)
    def tearDown(self): self.t.cleanup()
    def allow(self, *n): json.dump({"containers": list(n)}, open(self.h.policy_path, "w"))
    def act(self, **k): return self.h.handle({"op": "act", "kind": "container", "target": "a" * 12, "verb": "restart", "expect": self.h.op_state({"kind": "container", "target": "a" * 12})["fp"], "exec_id": "x" * 20, **k})
    def posts(self): return [c for c in self.calls if c[0] == "POST"]
    def test_not_allowed_then_allowed_once(self):
        self.assertIn("error", self.act()); self.allow("web"); self.assertIn("result", self.act()); self.assertIn("error", self.act()); self.assertEqual(len(self.posts()), 1); self.assertIn("error", helper.Helper(self.t.name, self.h.docker).handle({"op": "act", "kind": "container", "target": "a" * 12, "verb": "restart", "expect": self.h.op_state({"kind": "container", "target": "a" * 12})["fp"], "exec_id": "x" * 20})); self.assertEqual(len(self.posts()), 1)
    def test_state_changed_after_preview(self): self.allow("web"); f = self.h.op_state({"kind": "container", "target": "a" * 12})["fp"]; self.j["State"]["StartedAt"] = "2026-01-02T00:00:00Z"; self.assertIn("đổi", pick(self.act(expect=f)["error"])); self.assertEqual(self.posts(), [])
    def test_closed_list(self):
        self.allow("web")
        for r in ({"op": "exec"}, {"op": "act", "kind": "container", "target": "a" * 12, "verb": "kill"}, {"op": "logs", "id": "../../x"}, {"op": "_claim"}, {"op": "stack_apply", "name": "x"}, {"op": "power", "verb": "reboot", "exec_id": "y" * 20}, {}): self.assertIn("error", self.h.handle(r), r)
        self.assertEqual(self.posts(), [])
    def test_other_user_is_ignored(self):
        p = os.path.join(self.t.name, "s"); s = helper.serve(p, self.t.name); threading.Thread(target=s.serve_forever, daemon=True).start(); self.assertEqual(helper.Client(p).call("hello")["policy"]["containers"], []); json.dump({"web_uids": [1]}, open(self.h.policy_path, "w"))
        with self.assertRaises(helper.HelperDown): helper.Client(p).call("hello")
        self.assertEqual(os.stat(p).st_mode & 0o77, 0); s.shutdown(); s.server_close()
    def test_no_docker(self): self.assertIn("Docker", pick(helper.Helper(self.t.name, helper.Docker("/nonexistent")).handle({"op": "containers"})["error"]))
SOCK = "/var/run/docker.sock"; IMAGE = "python:3.12-slim-bookworm"; D = ["docker", "-H", "unix://" + SOCK]
def ready(): return os.environ.get("NOOSHOME_DOCKER_TEST") == "1" and os.access(SOCK, os.W_OK)
@unittest.skipUnless(ready(), "set NOOSHOME_DOCKER_TEST=1 to use temporary containers")
class RealDocker(unittest.TestCase):
    """Only containers and tags made here, named nooshome-test-*."""
    def test_restart_stop_logs(self):
        n = f"nooshome-test-{os.getpid()}"; subprocess.run([*D, "run", "-d", "--network", "none", "--name", n, IMAGE, "python", "-uc", "import time\nprint('start password=hunter2')\ntime.sleep(600)"], check=True, capture_output=True)
        try:
            with tempfile.TemporaryDirectory() as t:
                h = helper.Helper(t); json.dump({"containers": [n]}, open(h.policy_path, "w")); time.sleep(1); c = next(x for x in h.op_containers({}) if x["name"] == n); self.assertTrue(c["allowed"]); self.assertNotIn("hunter2", str(h.op_logs({"id": c["id"]}))); self.assertIn("start", str(h.op_logs({"id": c["id"]})))
                for i, (verb, want) in enumerate((("restart", "running"), ("stop", "exited"), ("start", "running"))): f = h.op_state({"kind": "container", "target": c["id"]})["fp"]; r = h.handle({"op": "act", "kind": "container", "target": c["id"], "verb": verb, "expect": f, "exec_id": f"test-{i}-" + "x" * 16}); self.assertEqual(r.get("result", r).get("state"), want, r)
        finally: subprocess.run([*D, "rm", "-f", n], capture_output=True)
    def test_stack_update_rolls_back(self):
        n = f"nooshome-test-s{os.getpid()}"; img = n + ":1"
        with tempfile.TemporaryDirectory() as t:
            f = os.path.join(t, "c.yaml"); open(f, "w").write(f"services:\n  a:\n    image: {img}\n    network_mode: none\n    entrypoint: [python, -c, 'import time; time.sleep(600)']\n    stop_grace_period: 1s\n"); subprocess.run([*D, "tag", IMAGE, img], check=True); up = [*D, "compose", "-p", n, "-f", f]
            try:
                subprocess.run([*up, "up", "-d", "--pull", "never"], check=True, capture_output=True); h = helper.Helper(t); json.dump({"stacks": {n: {"file": f}}}, open(h.policy_path, "w")); p = h.op_stack_plan({"name": n}); self.assertFalse(p["services"][0]["image_change"]); old = p["services"][0]["now"]
                bad = subprocess.run([*D, "images", "-q", "node:26-bookworm-slim"], capture_output=True, text=True).stdout.split()
                if not bad: self.skipTest("needs a second local image")
                subprocess.run([*D, "tag", bad[0], img], check=True); p = h.op_stack_plan({"name": n}); self.assertTrue(p["services"][0]["image_change"]); r = h.handle({"op": "stack_apply", "name": n, "expect": p["fp"], "exec_id": "stack-" + "x" * 16})["result"]; self.assertEqual((r["ok"], r["rolled_back"]), (False, True), r); now = h.op_stack_plan({"name": n})["services"][0]; self.assertEqual((now["now"], now["state"]), (old, "running"))
            finally: subprocess.run([*up, "down", "-t", "1"], capture_output=True); subprocess.run([*D, "rmi", img], capture_output=True)
class AgentLink(AppCase):
    def test_pair_push_revoke_reconnect(self):
        d = self.tmp.name; crt, key = agents.make_cert(d, "agents", ["127.0.0.1"]); fp = agents.fingerprint(crt); s = web.AgentServer(self.app, ("127.0.0.1", 0), web.tls_context(crt, key)); threading.Thread(target=s.serve_forever, daemon=True).start(); addr = f"127.0.0.1:{s.server_port}"; ag = self.hub.agents; agent.CONF = os.path.join(d, "agent.json"); code = ag.pairing("box", addr, fp)
        with self.assertRaises(SystemExit): agent.pair(code[:-4] + "0000")
        agent.pair(code)
        with self.assertRaises(SystemExit): agent.pair(code)
        cfg = json.load(open(agent.CONF)); self.assertEqual(os.stat(agent.CONF).st_mode & 0o77, 0); m = agent.Sampler(); m.sample(); time.sleep(.3); self.assertEqual(agent.push(cfg, m.sample()), 200); a = ag.list()[0]; self.assertGreater(a["info"]["last"]["ram.total"], 0); self.assertEqual(agent.push({**cfg, "key": "wrong"}, {}), 403)
        self.db.run("UPDATE agents SET seen=seen-1000"); self.hub.do_agents(); self.assertEqual({i["rule"] for i in self.hub.alerts.open() if i["state"] == "firing"} & {"agent_lost"}, {"agent_lost"}); self.assertEqual(agent.push(cfg, m.sample()), 200); self.assertTrue(self.db.one("SELECT 1 FROM events WHERE kind='agent' AND level='ok'")); self.hub.do_agents()
        b = b'{"metrics":{"cpu":5000,"evil":1}}'; t = str(int(time.time())); g = agents.sign(cfg["key"], t, "n1", b); ag.push(cfg["id"], t, "n1", g, b); self.assertEqual(ag.list()[0]["info"]["last"], {}); self.assertRaises(agents.AgentError, ag.push, cfg["id"], t, "n1", g, b); t = str(int(time.time()) - 900); self.assertRaises(agents.AgentError, ag.push, cfg["id"], t, "n2", agents.sign(cfg["key"], t, "n2", b), b)
        ag.revoke(cfg["id"]); self.assertEqual(agent.push(cfg, m.sample()), 403); s.shutdown(); s.server_close()
    def test_problems_per_machine(self):
        """Another machine's trouble raises the same alerts, clears on its own, and never hides behind a lost connection."""
        ag = self.hub.agents; add = lambda i, n: self.db.run("INSERT INTO agents(id,name,os,key,created,seen) VALUES(?,?,'Linux','k',0,?)", (i, n, int(time.time()))); add("a1", "nas"); add("a2", "pi"); n = [0]
        def push(i, **d): n[0] += 1; b = json.dumps(d).encode(); t = str(int(time.time())); ag.push(i, t, f"n{n[0]}", agents.sign("k", t, f"n{n[0]}", b), b); self.hub.do_agents()
        found = lambda: {(i["rule"], i["target"]) for i in self.hub.alerts.open() if '"agent"' in i["evidence"]}
        push("a1", metrics={"cpu": 99, "ram.total": 100, "ram.available": 5, "temp": 50}, disks=[{"mount": "/", "total": 10, "free": 1, "pct": 91}, {"mount": "/ok", "pct": 5}, {"mount": "/evil", "pct": 9999}, "x"], failed=["a.service"], containers=[{"name": "db", "state": "running", "unhealthy": True}, {"name": "ok", "state": "running", "unhealthy": "yes"}])
        want = {("cpu_high", "nas · CPU"), ("ram_low", "nas · RAM"), ("disk_full", "nas · /"), ("unit_failed", "nas · a.service"), ("container_unhealthy", "nas · db")}; self.assertEqual(found(), want); info = ag.list()[0]["info"]; self.assertEqual([d["mount"] for d in info["disks"]], ["/", "/ok"]); self.assertEqual(info["last"]["temp"], 50)
        self.db.run("UPDATE agents SET seen=seen-1000 WHERE id='a1'"); self.hub.do_agents(); self.assertEqual(found(), want | {("agent_lost", "nas")}); import nooshome.alerts as al; old, al.CLEAR = al.CLEAR, 0
        try:
            push("a2", metrics={"cpu": 1}, disks="bad", failed=None, containers=None); self.assertEqual(found(), want | {("agent_lost", "nas")}); push("a1", metrics={"cpu": 5}, failed=["a.service"]); self.assertEqual(found(), {("unit_failed", "nas · a.service")}); ag.revoke("a1"); self.hub.do_agents(); self.assertEqual(found(), set())
        finally: al.CLEAR = old
    def test_names_stay_apart(self):
        ag = self.hub.agents; names = []
        for _ in range(3): ag.pair(ag.pairing("box", "x", "f").split("|")[2], "Linux")
        self.assertEqual([a["name"] for a in ag.list()], ["box", "box 2", "box 3"]); ag.revoke(ag.list()[0]["id"]); ag.pair(ag.pairing("box", "x", "f").split("|")[2], "Linux"); self.assertEqual([a["name"] for a in ag.list() if not a["revoked"]], ["box", "box 2", "box 3"])
    def test_what_the_agent_reads(self):
        x = agent.Sampler().sample(); self.assertLess(len(json.dumps(x)), 16384); self.assertTrue(x["disks"]); self.assertTrue(all(0 <= d["pct"] <= 100 for d in x["disks"])); self.assertIn("failed", x); from nooshome.agents import details; self.assertEqual(len(details(x)["disks"]), len(x["disks"]))
        worst = {"disks": [{"mount": "/" + "d" * 60, "total": 1 << 50, "free": 1 << 49, "pct": 50.1}] * 12, "failed": ["s" * 60] * 20, "containers": [{"name": "c" * 60, "state": "running", "unhealthy": False}] * 80}; self.assertLess(len(json.dumps(worst)), 15000)
    def test_windows_contract(self):
        class W:
            n = 0
            def cpu(self): self.n += 1; return self.n * 1000, self.n * 750
            def mem(self): return 16 << 30, 8 << 30
            def net(self): return None
            def uptime(self): return 5.0
        s = agent.Sampler(W()); s.sample(); x = s.sample(); self.assertEqual(x["metrics"]["cpu"], 25.0); self.assertNotIn("net.rx", x["metrics"]); self.assertIsNone(x["failed"]); self.assertNotIn("containers", x)
class Lan(AppCase):
    def test_https_and_network_limit(self):
        import ssl, urllib.request
        s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); self.cfg.update({"lan": {"enabled": True, "address": "127.0.0.1", "port": p, "allow": ["127.0.0.0/8"]}}); self.app.lan_start(); self.assertTrue(self.app.lan, self.app.lan_error); ctx = ssl.create_default_context(cafile=os.path.join(self.tmp.name, "lan.crt")); r = urllib.request.urlopen(f"https://127.0.0.1:{p}/api/me", context=ctx, timeout=5); self.assertEqual(r.status, 200); r.close()
        q = urllib.request.Request(f"https://127.0.0.1:{p}/api/login", json.dumps({"name": "boss", "password": PW}).encode(), {"Origin": f"https://127.0.0.1:{p}", "Content-Type": "application/json"}); r = urllib.request.urlopen(q, context=ctx, timeout=5); self.assertIn("Secure", r.headers["Set-Cookie"]); r.close(); self.app.lan.nets = [__import__("ipaddress").ip_network("10.9.9.0/24")]
        with self.assertRaises(urllib.error.HTTPError) as e: urllib.request.urlopen(f"https://127.0.0.1:{p}/", context=ctx, timeout=5)
        self.assertEqual(e.exception.code, 403); e.exception.close(); self.app.lan_stop(); self.assertFalse(self.app.lan_info()["listening"])
    def test_waits_for_the_address(self):
        """After a power cut NoosHome may start before the network card has its address."""
        import errno
        from unittest import mock
        from nooshome import web
        real, ready = web.Server, threading.Event()
        def late(*x):
            if not ready.is_set(): raise OSError(errno.EADDRNOTAVAIL, "no address yet")
            return real(*x)
        s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); self.cfg.update({"lan": {"enabled": True, "address": "127.0.0.1", "port": p, "allow": ["127.0.0.0/8"]}})
        events = lambda: [e["level"] for e in self.db.q("SELECT level FROM events WHERE kind='lan' ORDER BY id")]
        with mock.patch.object(web, "Server", late):
            self.app.lan_start(); self.assertFalse(self.app.lan); t = threading.Thread(target=self.app.lan_keep, args=(0.05,), daemon=True); t.start(); time.sleep(0.4)
            self.assertFalse(self.app.lan); self.assertEqual(events(), ["bad"]); ready.set(); end = time.time() + 5
            while events() != ["bad", "ok"] and time.time() < end: time.sleep(0.05)
        self.assertTrue(self.app.lan_info()["listening"]); self.assertIsNone(self.app.lan_error); self.assertEqual(events(), ["bad", "ok"])
        self.cfg.update({"lan": {"enabled": False}}); self.app.lan_stop(); time.sleep(0.3); self.assertFalse(self.app.lan); self.hub.stop.set(); t.join(5); self.assertFalse(t.is_alive())
    def test_demo_opens_nothing(self): self.assertEqual(self.user("boss")("POST", "/api/lan", {"enabled": True})[0], 409)
class Live(AppCase):
    def test_every_second_only_while_a_page_is_open(self):
        n = lambda: self.db.one("SELECT count(*) n FROM raw")["n"]; self.db.flush(); before = n(); calls = []
        self.src.live_sample = lambda: calls.append(1) or {**self.src.host_sample(), "cpu": 42.5}
        self.hub.do_live(); self.assertEqual(calls, []); q = self.hub.subscribe(); self.hub.do_live(); self.assertEqual(self.hub.data("host")["cpu"], 42.5); self.assertIn(b"event: host", q.get(timeout=1))
        self.db.flush(); self.assertEqual(n(), before)          # history keeps its own pace
        real = self.src.host_sample; self.src.host_sample = lambda: {**real(), "t": int(time.time()) + 5}
        self.hub.do_host(); self.assertEqual(self.hub.data("host")["cpu"], 42.5); self.db.flush(); self.assertGreater(n(), before)
        self.hub.live_at -= 10; self.src.live_sample = lambda: {**self.src.host_sample(), "cpu": None}; self.hub.do_live(); self.assertEqual(self.hub.data("host")["cpu"], 42.5)
        self.src.host_sample = lambda: {**real(), "cpu": 7.0}; self.hub.do_host(); self.assertEqual(self.hub.data("host")["cpu"], 7.0)
class Automation(AppCase):
    def rule(self, mode): self.db.run("INSERT INTO automations(name,container,failures,mode,cooldown) VALUES('r','cookbook',2,?,1800)", (mode,))
    def test_suggest_only(self): self.rule("suggest"); [self.hub.automate() for _ in range(5)]; self.assertTrue(self.helper.s["cookbook"].get("bad")); self.assertEqual(self.db.one("SELECT count(*) n FROM events WHERE kind='automation'")["n"], 1)
    def test_auto_once(self): self.hub.stop.wait = lambda s: False; self.rule("auto"); [self.hub.automate() for _ in range(2)]; self.assertFalse(self.helper.s["cookbook"].get("bad")); self.helper.s["cookbook"]["bad"] = True; [self.hub.automate() for _ in range(5)]; self.assertTrue(self.helper.s["cookbook"].get("bad")); self.assertEqual(self.db.one("SELECT count(*) n FROM audit WHERE actor='automation'")["n"], 1)
if __name__ == "__main__": unittest.main()
