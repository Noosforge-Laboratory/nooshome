import base64, os, signal, socket, threading, time, unittest, urllib.request
from util import *
from nooshome import term, working
from nooshome.helper import Client as Sock, Refused
signal.signal(signal.SIGINT, signal.default_int_handler)      # a test started in the background would otherwise pass "ignore Ctrl+C" on to the shells
b64 = lambda s: base64.b64encode(s.encode()).decode()
class Term(AppCase):
    """Real shells (plain sh, no login files), a real Unix socket and real HTTP."""
    def setUp(self):
        super().setUp(); self.ts = term.serve(term.path(self.cfg), ["sh"]); threading.Thread(target=self.ts.serve_forever, daemon=True).start()
        self.cfg.data["terminal"]["enabled"] = True; self.src.demo = False
    def tearDown(self): self.src.demo = True; self.ts.terms.close(); self.ts.shutdown(); self.ts.server_close(); super().tearDown()
    def ready(self): c = self.user("boss"); self.assertEqual(c("POST", "/api/terms/unlock", {"password": PW})[0], 200); return c
    def until(self, i, word, n=60):
        for _ in range(n):
            d = base64.b64decode(self.ts.terms.op_read({"id": i, "at": 0, "wait": 0})["data"])
            if word.encode() in d: return d
            time.sleep(.1)
        self.fail(f"{word!r} not in {d!r}")
    def test_who_may_enter(self):
        for n in ("view", "oper"):
            c = self.user(n)
            for m, p in (("GET", "terms"), ("POST", "terms"), ("POST", "terms/unlock"), ("POST", "terms/0123456789ab/input"), ("DELETE", "terms/0123456789ab"), ("GET", "terms/0123456789ab/stream")): self.assertEqual(c(m, "/api/" + p, None if m == "GET" else {"password": PW})[0], 403, (n, p))
        self.assertEqual(self.user("view")("GET", "/api/working")[0], 403); self.assertEqual(Client(self.base)("GET", "/api/terms/0123456789ab/stream")[0], 401)
        c = self.user("boss"); self.assertEqual(c("POST", "/api/terms", {})[0], 423); self.assertEqual(c("GET", "/api/terms/0123456789ab/stream")[0], 423); self.assertEqual(len(self.ts.terms.all), 0)
        self.assertEqual(c("POST", "/api/terms/unlock", {"password": "wrong"})[0], 403); self.assertEqual(c("POST", "/api/terms/unlock", {"password": PW})[0], 200)
        self.assertEqual(self.user("boss")("POST", "/api/terms", {})[0], 423, "another sign-in must unlock for itself")
    def test_never_from_the_internet(self):
        c = self.ready(); i = c("POST", "/api/terms", {})[1]["id"]
        for h in ({"Tailscale_Funnel_Request": "?1"}, {"X_Forwarded_For": "8.8.8.8"}):
            for m, p in (("GET", "terms"), ("POST", "terms"), ("POST", f"terms/{i}/input"), ("GET", f"terms/{i}/stream")): self.assertEqual(c(m, "/api/" + p, None if m == "GET" else {"data": b64("x")}, **h)[0], 403, (h, p))
        self.assertEqual(c("GET", "/api/terms", X_Forwarded_For="100.72.122.1")[0], 200)
    def test_csrf_and_wrong_password_limit(self):
        c = self.ready(); self.assertEqual(c("POST", "/api/terms", {}, X_CSRF="bad")[0], 403); self.assertEqual(c("POST", "/api/terms", {}, Origin="http://evil.example")[0], 403)
        self.assertEqual([c("POST", "/api/terms/unlock", {"password": "no"})[0] for _ in range(7)][-1], 429)
    def test_off_and_demo(self):
        c = self.ready(); self.cfg.data["terminal"]["enabled"] = False; self.assertEqual(c("POST", "/api/terms", {})[0], 409); self.assertEqual(c("GET", "/api/terms")[1]["enabled"], False)
        self.cfg.data["terminal"]["enabled"] = True; self.src.demo = True; self.assertEqual(c("POST", "/api/terms", {})[0], 409); self.assertEqual(c("GET", "/api/working")[0], 200)
    def test_shell_works(self):
        c = self.ready(); i = c("POST", "/api/terms", {"cols": 91, "rows": 33})[1]["id"]; say = lambda s: self.assertEqual(c("POST", f"/api/terms/{i}/input", {"data": b64(s)})[0], 200)
        say("stty size; echo xin-chào-$((40+2))\n"); d = self.until(i, "xin-chào-42"); self.assertIn(b"33 91", d)
        self.assertEqual(c("POST", f"/api/terms/{i}/resize", {"cols": 120, "rows": 40})[0], 200); say("stty size\n"); self.until(i, "40 120")
        say("sleep 300\n"); time.sleep(.5); self.assertEqual(c("GET", "/api/terms")[1]["items"][0]["program"], "sleep"); say("\x03"); say("echo after-$((1+1))\n"); self.until(i, "after-2")
        self.assertEqual(c("POST", f"/api/terms/{i}/input", {"data": "***"})[0], 400); self.assertEqual(c("POST", f"/api/terms/{i}/resize", {"cols": 9999, "rows": 1})[0], 400)
        say("sleep 301 &\n"); time.sleep(.4); s = self.ts.terms.all[i]; self.assertEqual(c("DELETE", f"/api/terms/{i}")[0], 200); self.assertIsNotNone(s.p.poll()); self.assertEqual(self.ts.terms.all, {})
        self.assertEqual({r["action"] for r in self.db.q("SELECT action FROM audit WHERE action LIKE 'terminal%'")}, {"terminal.unlock", "terminal.open", "terminal.close"})
    def test_stream_resumes(self):
        c = self.ready(); i = c("POST", "/api/terms", {})[1]["id"]; c("POST", f"/api/terms/{i}/input", {"data": b64("echo one-$((0+1))\n")}); self.until(i, "one-1"); time.sleep(.2)
        def events(n, **h):
            out, cur = [], {}
            with c.o.open(urllib.request.Request(f"{self.base}/api/terms/{i}/stream", headers=h), timeout=15) as r:
                for l in r:
                    l = l.decode().rstrip("\n")
                    if not l and "event" in cur: out.append(cur); cur = {}
                    elif ": " in l and l[0] != ":": k, v = l.split(": ", 1); cur[k] = v
                    if len(out) == n: return out
            return out
        a = events(1)[0]; self.assertIn(b"one-1", base64.b64decode(json.loads(a["data"])["b"]))
        c("POST", f"/api/terms/{i}/input", {"data": b64("echo two-$((1+1))\nexit 3\n")}); got = events(99, **{"Last-Event-ID": a["id"]}); text = b"".join(base64.b64decode(json.loads(e["data"])["b"]) for e in got if e["event"] == "out")
        self.assertIn(b"two-2", text); self.assertNotIn(b"one-1", text); self.assertEqual((got[-1]["event"], json.loads(got[-1]["data"])["code"]), ("end", 3))
    def test_stream_stops_when_locked_or_disabled(self):
        c = self.ready(); i = c("POST", "/api/terms", {})[1]["id"]; r = c.o.open(f"{self.base}/api/terms/{i}/stream", timeout=20); self.db.run("UPDATE users SET disabled=1 WHERE name='boss'"); t = time.time(); self.assertIn(b"event: locked", r.read()); self.assertLess(time.time() - t, 13); r.close()
    def test_long_output_and_limit(self):
        c = Sock(term.path(self.cfg)); i = c.call("open")["id"]; c.call("write", id=i, data=b64("head -c 900000 /dev/zero | tr '\\0' x; echo; echo done-$((2+3))\n"))
        for _ in range(100):
            s = self.ts.terms.all[i]
            if b"done-5" in s.buf: break
            time.sleep(.1)
        self.assertLessEqual(len(s.buf), term.KEEP); r = c.call("read", id=i, at=0); self.assertTrue(r["reset"]); self.assertGreater(r["at"], 0)
        for _ in range(term.MAX - 1): c.call("open")
        with self.assertRaises(Refused): c.call("open")
    def test_ssh_to_saved_machine(self):
        """The real term process starts a stand-in named ssh, so the exact arguments can be read."""
        d = os.path.join(self.tmp.name, "bin"); os.mkdir(d); f = os.path.join(d, "ssh"); open(f, "w").write('#!/bin/sh\nprintf "[%s]" "$@"; echo; read x; echo got-$x\n'); os.chmod(f, 0o755); old = os.environ["PATH"]; os.environ["PATH"] = d + ":" + old; self.addCleanup(os.environ.update, PATH=old)
        c = self.user("boss"); i = c("POST", "/api/ssh", {"name": "nas", "host": "192.168.1.20", "user": "me", "port": 2222})[1]["id"]; self.assertEqual(c("GET", "/api/ssh")[1]["hosts"][0]["host"], "192.168.1.20"); self.assertEqual(c("POST", "/api/terms", {"host": i})[0], 423)
        for bad in ({"host": "-oProxyCommand=x"}, {"host": "a b"}, {"host": "a;id"}, {"host": ""}, {"host": "ok", "user": "-l"}, {"host": "ok", "user": "a@b"}, {"host": "ok", "port": 0}): self.assertEqual(c("POST", "/api/ssh", bad)[0], 400, bad)
        for n in ("view", "oper"): self.assertEqual([self.user(n)(m, p, b)[0] for m, p, b in (("GET", "/api/ssh", None), ("POST", "/api/ssh", {"host": "x"}), ("DELETE", f"/api/ssh/{i}", None))], [403] * 3)
        c = self.ready(); self.assertEqual(c("POST", "/api/terms", {"host": 999})[0], 404); r = c("POST", "/api/terms", {"host": i}); self.assertEqual(r[0], 200, r); s = r[1]["id"]; self.until(s, "[-p][2222][-o][ServerAliveInterval=30][--][me@192.168.1.20]"); c("POST", f"/api/terms/{s}/input", {"data": b64("yes\n")}); self.until(s, "got-yes")
        self.assertEqual(c("GET", "/api/terms")[1]["items"][0]["label"], "nas"); self.assertEqual(self.db.one("SELECT resource FROM audit WHERE action='terminal.ssh'")["resource"], "nas"); self.assertEqual(c("DELETE", f"/api/ssh/{i}")[1]["ok"], True); self.assertEqual(c("GET", "/api/ssh")[1]["hosts"], [])
        for bad in (("", "-x", 22), ("-l", "h", 22), ("", "h", 70000), ("", "h x", 22)): self.assertRaises(Refused, term.ssh_command, *bad)
    def test_socket_is_private(self): self.assertEqual(os.stat(term.path(self.cfg)).st_mode & 0o777, 0o600)
class Working(unittest.TestCase):
    def test_reads(self):
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup)
        def proc(pid, name, ppid, pgrp, tty, front, ticks, cmd):
            d = f"{t.name}/{pid}"; os.makedirs(d, exist_ok=True); f = ["S", ppid, pgrp, pgrp, tty, front] + [0] * 5 + [ticks, 0] + [0] * 6 + [500]
            with open(d + "/stat", "w") as h: h.write(f"{pid} ({name}) " + " ".join(map(str, f)))
            with open(d + "/cmdline", "w") as h: h.write(cmd.replace(" ", "\0"))
            if not os.path.islink(d + "/cwd"): os.symlink("/srv/x", d + "/cwd")
        with open(t.name + "/uptime", "w") as h: h.write("1000.0 1")
        pts = 136 << 8
        def world(k):
            proc(10, "bash", 1, 10, pts, 11, 5, "bash"); proc(11, "claude", 10, 11, pts, 11, 100 + k, "claude"); proc(12, "node", 11, 11, pts, 11, 7, "node mcp")
            proc(20, "bash", 1, 20, pts + 1, 20, 5, "bash"); proc(30, "bash", 1, 30, pts + 2, 31, 5, "bash"); proc(31, "vite", 30, 31, pts + 2, 31, 50, "vite --token=abcdef123456")
            proc(40, "bash", 1, 40, pts + 3, 40, 1, "bash run.sh"); proc(41, "python3", 40, 40, pts + 3, 40, 1, "python3 top.py")
        world(0); os.makedirs(t.name + "/s"); open(t.name + "/s/bad.json", "w").write("{")
        with open(t.name + "/s/11.json", "w") as h: json.dump({"pid": 11, "name": "Sửa ảnh", "status": "busy", "statusUpdatedAt": 5000}, h)
        w = working.Working(t.name + "/s", t.name); w.sample(""); w.t -= 1; world(50); proc(13, "node", 11, 11, pts, 11, 90000, "node new"); d = w.sample("0 0 100.1.1.1:22 100.72.1.1:5000\n0 0 1.1.1.1:443 9.9.9.9:22\n0 0 [::ffff:192.168.1.4]:22 [::ffff:192.168.1.9]:51000\n")
        self.assertEqual([(a["pid"], a["title"], a["status"], a["t"], a["children"], a["cwd"], a["tty"]) for a in d["agents"]], [(11, "Sửa ảnh", "busy", 5, 2, "/srv/x", "pts/0")]); self.assertTrue(30 < d["agents"][0]["cpu"] < 60, "a new child must not add its old CPU time")
        self.assertEqual(sorted(j["name"] for j in d["jobs"]), ["python3", "vite"]); self.assertNotIn("abcdef123456", json.dumps(d)); self.assertEqual([s["ip"] for s in d["ssh"]], ["100.72.1.1", "192.168.1.9"])
if __name__ == "__main__": unittest.main()
