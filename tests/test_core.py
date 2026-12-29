import json, os, sqlite3, subprocess, tempfile, time, unittest
from util import *
from nooshome import backup, db, host, net, story
from nooshome.alerts import CLEAR, Alerts
from nooshome.i18n import pick
from nooshome.redact import redact
class Host(unittest.TestCase):
    def test_large_cache_is_not_low_memory(self):
        m = host.parse_meminfo("MemTotal: 16000000 kB\nMemFree: 300000 kB\nMemAvailable: 12000000 kB\nBuffers: 200000 kB\nCached: 12500000 kB\nSReclaimable: 300000 kB\nShmem: 500000 kB\nSwapTotal: 0 kB\nSwapFree: 0 kB\n")
        self.assertEqual(m["available"], 12000000 * 1024); self.assertEqual(m["cache"], 12500000 * 1024); self.assertEqual(m["used"], 3200000 * 1024); self.assertGreater(m["available"] / m["total"], .1)
    def test_counter_reset_and_gap(self):
        self.assertIsNone(host.rate(5000, 10, 5)); self.assertEqual(host.rate(1000, 6000, 5), 1000); self.assertIsNone(host.rate(None, 5, 5)); self.assertIsNone(host.cpu_rates([(100, 50, 0)], [(90, 40, 0)])[0])
        s = host.HostSampler(5); s.sample(); s.last["t"] -= 400; x = s.sample(); self.assertIsNone(x["cpu"]); self.assertGreater(x["gap"], 300); self.assertIsNone(x["io"]["read"])
    def test_matches_free(self):
        got = host.parse_meminfo(host.read("/proc/meminfo")); f = {l.split()[0]: l.split() for l in subprocess.run(["free", "-b"], capture_output=True, text=True).stdout.splitlines()[1:]} if __import__("shutil").which("free") else None
        if not f: self.skipTest("free is not installed")
        self.assertEqual(got["total"], int(f["Mem:"][1])); self.assertLess(abs(got["available"] - int(f["Mem:"][6])), 3e8)
    def test_disk_matches_df(self):
        d = {x["mount"]: x for x in host.disks()}
        for m, x in list(d.items())[:2]: p = subprocess.run(["df", "--output=pcent", m], capture_output=True, text=True).stdout.split()[-1]; self.assertLessEqual(abs(x["pct"] - int(p.strip("%"))), 1.1)
    def test_virtual_cards_not_counted(self):
        for n in ("docker0", "br-12", "vethab", "tailscale0", "lo"): self.assertTrue(host.VIRTUAL.match(n))
    def test_job_label_keeps_no_command_line(self):
        self.assertEqual(host.job_kind("python3", "python3 train.py --token abc"), "training"); self.assertEqual(host.job_kind("python3", "python3 -m jupyter lab"), "jupyter"); self.assertIsNone(host.job_kind("bash", "bash train.sh")); self.assertNotIn("cmdline", json.dumps(host.Processes().sample()))
class History(unittest.TestCase):
    def setUp(self): self.t = tempfile.TemporaryDirectory(); self.p = os.path.join(self.t.name, "x.db"); self.s = db.Store(self.p)
    def tearDown(self): self.s.close(); self.t.cleanup()
    def test_gap_stays_null_and_survives_restart(self):
        now = int(time.time()) // 300 * 300; a = now - 7200
        for t in range(a, now, 5):
            if not a + 1800 <= t < a + 3600: self.s.add(t, {"cpu": 50 if t < a + 1800 else 10, "none": None}, 5)
        self.s.flush(); self.s.rollup(now); self.s.close(); self.s = db.Store(self.p); r = self.s.range(["cpu", "none"], a, now, 300)
        rows = r["cpu"]["rows"]; self.assertEqual([x[1] for x in rows if a + 1800 <= x[0] < a + 3600], [None] * 6); self.assertEqual(rows[0][1:], [50, 50, 50, 60, 60]); self.assertEqual(r["none"]["rows"], []); d = self.s.range(["cpu"], now - 86400, now, 300)["cpu"]["rows"]; self.assertEqual(sum(x[4] for x in d), 1080); self.assertIn(None, [x[1] for x in d])
    def test_rollup_min_max_and_retention(self):
        now = int(time.time()) // 3600 * 3600; a = now - 40 * 86400; self.s.add(a, {"cpu": 1}, 5)
        for i, t in enumerate(range(now - 3600, now, 5)): self.s.add(t, {"cpu": i % 100}, 5)
        self.s.flush(); self.s.rollup(now + 120); h = self.s.one("SELECT * FROM roll_1h ORDER BY t DESC LIMIT 1"); self.assertEqual((h["lo"], h["hi"], h["n"], h["want"]), (0, 99, 720, 720)); self.s.rollup(now + 120); self.assertEqual(self.s.one("SELECT count(*) n FROM roll_1h WHERE t=?", (now - 3600,))["n"], 1); self.s.prune(now); self.assertEqual(self.s.one("SELECT min(t) t FROM raw")["t"], now - 3600); self.assertIsNone(self.s.one("SELECT 1 FROM roll_1h WHERE t<?", (now - 30 * 86400,)))
    def test_migration_from_first_version(self):
        p = os.path.join(self.t.name, "old.db"); c = sqlite3.connect(p, isolation_level=None); db.migrate(c, 1); c.execute("INSERT INTO events(t,level,kind,title) VALUES(1,'info','x','kept')"); c.close(); s = db.Store(p); self.assertEqual(s.one("SELECT title FROM events")["title"], "kept"); s.one("SELECT * FROM agents"); s.close()
    def test_newer_database_is_refused(self):
        p = os.path.join(self.t.name, "new.db"); c = sqlite3.connect(p); c.execute("PRAGMA user_version=99"); c.commit(); c.close()
        with self.assertRaises(RuntimeError): db.Store(p)
class AlertFlow(unittest.TestCase):
    def setUp(self): self.t = tempfile.TemporaryDirectory(); self.s = db.Store(os.path.join(self.t.name, "x.db")); self.sent = []; self.a = Alerts(self.s, lambda k, i: self.sent.append((k, i["rule"])))
    def tearDown(self): self.s.close(); self.t.cleanup()
    def test_one_message_and_one_recovery(self):
        t = 1_000_000
        for i in range(0, 400, 5): self.a.observe("cpu_high", "host", True, "95 %", now=t + i)
        self.assertEqual(self.sent, [("firing", "cpu_high")])
        for i in range(400, 500, 5): self.a.observe("cpu_high", "host", False, now=t + i)
        self.assertEqual(self.sent, [("firing", "cpu_high"), ("resolved", "cpu_high")]); i = self.s.one("SELECT * FROM incidents"); self.assertEqual((i["state"], i["ended"]), ("resolved", t + 400))
    def test_short_spike_is_silent(self):
        for i, b in enumerate([True] * 20 + [False] * 20): self.a.observe("cpu_high", "host", b, now=1000 + i * 5)
        self.assertEqual(self.sent, []); self.assertEqual(self.s.q("SELECT * FROM incidents"), [])
    def test_missing_data_does_not_resolve(self):
        self.a.observe("dns_down", "dns", True, now=1000); [self.a.observe("dns_down", "dns", None, now=1000 + i * 30) for i in range(1, 20)]; self.assertEqual(self.a.open()[0]["state"], "firing")
    def test_flapping_reopens_without_message(self):
        self.a.observe("dns_down", "dns", True, now=1000); self.a.observe("dns_down", "dns", False, now=1010); self.a.observe("dns_down", "dns", False, now=1010 + CLEAR); self.a.observe("dns_down", "dns", True, now=1100); self.assertEqual(len(self.sent), 2); self.assertEqual(self.s.one("SELECT count(*) n FROM incidents")["n"], 1); self.assertEqual(self.a.open()[0]["state"], "firing")
    def test_silence(self): self.s.run("INSERT INTO silences(rule,target,start,end) VALUES('*','*',0,9999999999)"); self.a.observe("dns_down", "dns", True, now=1000); self.assertEqual(self.sent, []); self.assertEqual(self.a.open()[0]["state"], "firing")
    def test_state_kept_after_restart(self): self.a.observe("dns_down", "dns", True, now=1000); b = Alerts(self.s, lambda k, i: self.sent.append(k)); b.observe("dns_down", "dns", True, now=1100); self.assertEqual(len(self.sent), 1)
class Redaction(unittest.TestCase):
    def test_samples(self):
        for s, bad in (("Authorization: Bearer abc.def.ghi", "abc.def"), ("password=hunter2 ok", "hunter2"), ('{"api_key": "sk-ant-aaaaaaaaaaaaaaaaaaaa"}', "aaaa"), ("postgres://u:p4ss@db/x", "p4ss"), ("Set-Cookie: sid=abcd1234; Path=/", "abcd1234"), ("eyJhbGciOiJIUzI1.eyJzdWIiOiIx.sig", "eyJhbG"), ("-----BEGIN PRIVATE KEY-----\nMIIabc\n-----END PRIVATE KEY-----", "MIIabc"), ("ghp_abcdefghijklmnopqrst1234", "abcdefgh"), ("DATABASE_URL=mysql://x", "mysql")): self.assertNotIn(bad, redact(s), s)
        self.assertEqual(redact("GET /index 200 in 12 ms"), "GET /index 200 in 12 ms"); self.assertNotIn("\x1b", redact("\x1b[31mred\x1b[0m"))
class Backups(AppCase):
    def test_restore_and_damage(self):
        self.cfg.set_secret("adguard_password", "S3cretValue99"); self.auth.login("boss", PW, "x"); self.db.event("info", "x", "mark"); p = backup.create(self.cfg, self.db); d = os.path.join(self.tmp.name, "out"); r = backup.restore(p, d); self.assertEqual(r["users"], 3); s = db.Store(os.path.join(d, "nooshome.db")); self.assertTrue(s.one("SELECT 1 FROM events WHERE title='mark'")); self.assertFalse(s.one("SELECT 1 FROM sessions")); s.close()
        import tarfile
        with tarfile.open(p) as t: self.assertNotIn(b"S3cretValue99", b"".join(t.extractfile(m).read() for m in t))
        self.assertEqual(os.stat(p).st_mode & 0o77, 0)
        with self.assertRaises(backup.BackupError): backup.restore(p, d)
        b = bytearray(open(p, "rb").read())
        for at in (len(b) // 2, len(b) - 6):
            c = bytearray(b); c[at] ^= 0xFF; q = p + ".bad"; open(q, "wb").write(c)
            with self.assertRaises(backup.BackupError): backup.verify(q)
        open(p + ".cut", "wb").write(b[:len(b) // 3])
        with self.assertRaises(backup.BackupError): backup.verify(p + ".cut")
class Story(AppCase):
    def test_says_how_much_was_measured(self): self.db.add(time.time() - 60, {"cpu": 5, "ram.available": 4e9, "up.internet": 1}, 5); s = story.build(self.hub); self.assertIn("%", pick(s["note"])); self.assertLess(s["coverage"], .1); self.assertEqual(len(story.calendar(self.hub)["cells"]), 168)
    def test_empty_database_makes_no_claims(self): self.db.buf.clear(); s = story.build(self.hub); self.assertNotIn("host", s); self.assertNotIn("net", s)
class Dns(unittest.TestCase):
    def test_wrong_id_is_rejected(self):
        q = net.dns_build("a.example")
        with self.assertRaises(ValueError): net.dns_parse(q, b"\0\0" + q[2:])
if __name__ == "__main__": unittest.main()
