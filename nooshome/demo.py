"""A made-up home for trying the interface. It has its own database and never touches a real system."""
import hashlib, json, math, random, time
from .adguard import AdGuardError
from .helper import Refused, fingerprint
from .i18n import L
from . import helper as real
from .ports import Ports
from .links import Links
GB = 1 << 30
DEMO_PORTS = """udp UNCONN 0 0 192.168.50.10:53 0.0.0.0:* cgroup:/system.slice/AdGuardHome.service
tcp LISTEN 0 9 192.168.50.10:53 0.0.0.0:* cgroup:/system.slice/AdGuardHome.service
tcp LISTEN 0 9 0.0.0.0:22 0.0.0.0:* cgroup:/system.slice/ssh.socket
tcp LISTEN 0 9 127.0.0.1:8100 0.0.0.0:* cgroup:/system.slice/docker.service
tcp LISTEN 0 9 127.0.0.1:631 0.0.0.0:* cgroup:/system.slice/cups.service
udp UNCONN 0 0 0.0.0.0:41641 0.0.0.0:* cgroup:/system.slice/tailscaled.service
tcp LISTEN 0 9 127.0.0.1:8080 0.0.0.0:* users:(("demo",pid=1,fd=3))
"""
CT = [("photos-web", "photos", 420, 3, ["photos-db"]), ("photos-db", "photos", 310, 1.4, []), ("photos-ml", "photos", 890, 9, ["photos-db"]), ("media-server", "media", 640, 12, []), ("media-index", "media", 180, 2, ["media-server"]), ("notes-app", "notes", 150, .8, ["notes-db"]), ("notes-db", "notes", 96, .5, []), ("home-git", "tools", 210, 1.1, []), ("cookbook", "tools", 88, .3, [])]
def wave(t, period=86400, phase=0): return .5 + .5 * math.sin(2 * math.pi * (t / period + phase))
def host_sample(t):
    r = random.Random(int(t) // 5); busy = wave(t, phase=.1) ** 3; cpu = 7 + 38 * busy + r.random() * 9; av = 5.4 * GB - 2.6 * GB * busy + r.random() * .2 * GB; cache = 3.9 * GB; tot = 16 * GB; rx = 2e5 + 6e6 * busy * r.random(); tx = 6e4 + 8e5 * busy * r.random()
    return {"t": int(t), "gap": 0, "cpu": round(cpu, 1), "iowait": round(r.random() * 3, 1), "cores": [round(max(0, min(100, cpu + r.uniform(-9, 14))), 1) for _ in range(8)], "load": [round(cpu / 14, 2), round(cpu / 15, 2), round(cpu / 16, 2)], "mem": {"total": tot, "available": int(av), "free": int(av - cache * .8), "cache": int(cache), "used": int(tot - av - cache * .2), "swap_total": 4 * GB, "swap_used": int(.3 * GB)},
            "psi": {"cpu": round(busy * 3, 2), "memory": 0.0, "io": round(r.random(), 2)}, "oom": 0, "disks": [{"mount": "/", "dev": "/dev/demo1", "fs": "ext4", "total": 512 * 10**9, "free": 210 * 10**9, "used": 302 * 10**9, "pct": 59.0, "inodes": 12.0}, {"mount": "/data", "dev": "/dev/demo2", "fs": "ext4", "total": 4000 * 10**9, "free": 420 * 10**9, "used": 3580 * 10**9, "pct": 89.5, "inodes": 4.0}],
            "io": {"read": 4e6 * busy, "write": 1.5e6 * r.random()}, "net": {"eth0": {"rx": int(t) * 800000, "tx": int(t) * 90000, "physical": True, "kind": "ethernet", "up": True, "mac": "02:00:00:00:00:01", "rx_rate": rx, "tx_rate": tx}}, "route": {"dev": "eth0", "gateway": "192.168.50.1"}, "temp": round(41 + cpu / 3, 1), "power": {"ac": True, "battery": 97, "charging": True}, "uptime": int(t % 900000)}
class DemoCloud:
    """Two made-up Cloudflare accounts. Going back to an older version works, but only in memory."""
    names = (("shop", "blog", "api", "old-landing"), ("signup", "club-site"))
    def __init__(self, i): self.i, self.live = i, {w: [f"{k + 1:08x}-0000-4000-8000-{i:012x}" for k in (2, 1, 0)] for w in self.names[i]}
    def accounts(self): return [{"id": str(self.i + 1) * 32, "name": ("Studio", "Club")[self.i]}]
    def workers(self, acc): return [{"name": w, "deployed": int(time.time()) - 86400 * (k + 1) * 3} for k, w in enumerate(sorted(self.live))]
    def databases(self, acc): return [{"name": ("orders", "members")[self.i], "size": (48, 3)[self.i] * 10**6}]
    def deployments(self, acc, w): return [{"t": int(time.time()) - 86400 * (k * 4 + 3), "versions": [(v, 100)], "note": ("Faster search", "New footer", "First version")[min(k, 2)], "source": "wrangler"} for k, v in enumerate(self.live.get(w, []))]
    def roll(self, acc, w, v): self.live[w].insert(0, v)
    def usage(self, acc, since, worker=None, hourly=False):
        out = {}; now = time.time()
        for t in range(int(since) // 3600 * 3600, int(now), 3600):
            for k, w in enumerate(self.names[self.i]):
                n = 0 if w == "old-landing" else int((900 - 260 * k) * (.2 + wave(t, phase=.1)) / (self.i * 3 + 1)); bad = n // 90 if w == "api" else 0
                if not n or (worker and w != worker): continue
                o = out.setdefault(t if hourly else w, {"requests": 0, "errors": 0, "cpu": 0}); o["requests"] += n; o["errors"] += bad; o["cpu"] = max(o["cpu"], 4000 + 2500 * k)
        return out
class FakeAdGuard:
    def __init__(self): self.user_rules, self.until = ["||ads.example^", "@@||cdn.example^"], 0
    def on(self): return time.time() >= self.until
    def status(self): return {"protection_enabled": self.on(), "version": "demo", "protection_disabled_duration": max(0, int((self.until - time.time()) * 1000))}
    def summary(self):
        now = int(time.time()); q = [int(200 + 900 * wave(now - (23 - i) * 3600, phase=.1)) for i in range(24)]
        return {"t": now, "version": "demo", "protection": self.on(), "resume_in": round(self.until - now) if not self.on() else None, "dns_port": 53, "dns_addresses": ["192.168.50.10"], "queries": sum(q), "blocked": int(sum(q) * .17), "avg_ms": 11.2, "unit": "hours", "series": q, "blocked_series": [int(x * .17) for x in q], "upstreams": [["https://dns.quad9.net/dns-query", 18.4], ["1.1.1.1:53", 9.7]], "filtering": True, "lists": [{"name": "AdGuard DNS filter", "enabled": True, "rules": 61234, "updated": None}, {"name": "Demo list", "enabled": False, "rules": 1200, "updated": None}], "rules": len(self.user_rules)}
    def rules(self): return list(self.user_rules)
    asked = ()
    def set_rules(self, r): self.user_rules = list(r)
    def check(self, n): b = f"||{n}^" in self.user_rules or n.startswith("ads."); a = f"@@||{n}^" in self.user_rules; return {"name": n, "reason": "NotFilteredWhiteList" if a else "FilteredBlackList" if b else "NotFilteredNotFound", "rules": [f"@@||{n}^"] if a else [f"||{n}^"] if b else [], "blocked": b and not a, "allowed": a}
    ups = ["https://dns.quad9.net/dns-query", "1.1.1.1"]
    def upstreams(self): return list(self.ups)
    def test_upstreams(self, l): return {}
    def set_upstreams(self, l): self.ups = list(l)
    def pause(self, m): self.until = time.time() + m * 60
    def resume(self): self.until = 0
    def log_info(self): return {"enabled": True, "anonymize_client_ip": False}
    def log(self, s="", limit=50):
        now = time.time(); rows = [(n, "192.168.50.10", "NotFilteredNotFound") for n in self.asked] + [("photos.example", "192.168.50.21", "NotFilteredNotFound"), ("ads.example", "192.168.50.22", "FilteredBlackList"), ("cdn.example", "192.168.50.21", "NotFilteredWhiteList")]; return [{"time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now - i * 7)), "name": rows[i % len(rows)][0], "type": "A", "client": rows[i % len(rows)][1], "client_name": "", "reason": rows[i % len(rows)][2], "rules": [], "status": "NOERROR", "ms": "1.2"} for i in range(30) if s in rows[i % len(rows)][0]]
class FakeRouter:
    kind = "demo"
    def __init__(self): self.rules = set()
    def capabilities(self): return {"read": ["wan", "leases", "wifi", "dhcp_dns"], "write": ["pause"]}
    def snapshot(self):
        t = int(time.time()); return {"t": t, "source": "demo", "wan": {"up": True, "uptime": t % 500000, "rx": t * 900000, "tx": t * 90000, "dns": ["192.0.2.1"]}, "leases": [{"mac": m, "ip": i, "hostname": h, "expires": 3000} for m, i, h in DEV], "clients": [{"mac": DEV[1][0], "signal": -52, "ssid": "Demo", "link": "wifi"}], "dhcp_dns": ["192.168.50.10"], "errors": []}
    def pause(self, mac): s = "nooshome_" + mac.replace(":", ""); self.rules.add(s); return s
    def resume(self, s): self.rules.discard(s)
    def paused(self): return sorted(self.rules)
DEV = [("24:00:00:00:00:01", "192.168.50.1", "router"), ("02:00:00:00:00:21", "192.168.50.21", "phone"), ("24:00:00:00:00:22", "192.168.50.22", "tv"), ("24:00:00:00:00:23", "192.168.50.23", "laptop")]
MACHINES = [("d00000000001", "nas", "Linux", 6, 8, [("/", 120, 38.0), ("/tank", 8000, 91.2)], [], ["backup", "media-sync", "photos-copy"]), ("d00000000002", "desktop", "Windows", 22, 32, [("C:\\", 1000, 64.0)], None, None), ("d00000000003", "garden-pi", "Linux", 4, 2, [("/", 32, 41.0)], ["sensor.service"], None)]
def machine_sample(i, t):
    _, _, os_, cpu, gb, *_ = MACHINES[i]; r = random.Random(int(t) // 30 + i * 7919); b = wave(t, phase=.1 + i * .2) ** 2
    return {"cpu": round(cpu * (.6 + 2 * b) + r.random() * 3, 1), "ram.total": gb * GB, "ram.available": int(gb * GB * (.55 - .25 * b + r.random() * .02)), "disk.pct": MACHINES[i][5][0][2], "net.rx": int(4e5 * b * r.random() + 2e3), "net.tx": int(9e4 * b * r.random() + 9e2), **({} if os_ == "Windows" else {"temp": round(39 + 14 * b + i, 1)})}
TOML = '[app]\nkind = "node"\ninstall = ["npm ci"]\nbuild = ["npm run build"]\nstart = "node server.js"\n'
class DemoPortal:
    """Same calls as the portal runner, but it only changes this list."""
    def __init__(self):
        now = int(time.time()); sha = lambda n: hashlib.sha1(f"demo {n}".encode()).hexdigest()
        def app(name, by, status, ago, manifest, message, error=None, public=False):
            live = status == "running"; return {"name": name, "repo": name, "org": "example-org", "by": by, "uid": 1000 + len(name), "status": status, "sha": sha(name), "error": error, "public": public, "live": live, "approved": status not in ("waiting", "refused"), "at": now - ago, "manifest": manifest, "commit": {"sha": sha(name), "message": message, "author": by, "at": now - ago - 1500}}
        self.apps = [app("book-club", "linh-demo", "waiting", 600, TOML, "Add the reading list page\n\nMembers can vote for the next book."), app("bus-times", "sam-demo", "waiting", 7200, '[app]\nkind = "python"\ninstall = ["pip install -r requirements.txt --target /app/lib"]\nstart = "PYTHONPATH=/app/lib python app.py"\n', "Read the timetable from a file"),
            app("event-map", "linh-demo", "running", 90000, TOML, "Show rooms on the map", public=True), app("quiz-night", "an-demo", "running", 200000, TOML, "Shuffle the questions", error=L("Bản mới build lỗi, bản cũ vẫn đang chạy", "The new version did not build, the old one is still running")), app("style-guide", "sam-demo", "building", 60, '[app]\nkind = "static"\nbuild = ["npm run build"]\nfolder = "dist"\n', "New colours"),
            app("seat-finder", "an-demo", "failed", 5000, TOML, "Use the new API", error=L("App không trả lời trong 60 giây", "The app did not answer within 60 seconds")), app("old-poll", "sam-demo", "stopped", 900000, TOML, "Close the poll")]
    def call(self, op, timeout=0, name="", **a):
        if op == "list": return {"connected": True, "url": "https://portal.example", "limits": {"running": 2, "memory_mb": 512}, "apps": [dict(x) for x in self.apps]}
        x = next((x for x in self.apps if x["name"] == name), None)
        if not x: raise Refused(L("Không thấy app này", "App not found"))
        if op == "logs": return "".join(f"{time.strftime('%H:%M:%S', time.gmtime(x['at'] + i))} demo {name}: request {i} finished in {i % 7 + 3} ms\n" for i in range(40))
        if op == "approve":
            if a["sha"] != x["commit"]["sha"]: raise Refused(L("Code đã đổi, hãy xem lại", "The code changed, look again"))
            x.update(approved=True, status="running", live=True)
        elif op == "remove": self.apps.remove(x)
        elif op == "public": x["public"] = a["on"]
        else: x.update(status={"refuse": "refused", "stop": "stopped"}.get(op, "running"), live=op in ("start", "redeploy"), error=None)
        x["at"] = int(time.time()); return {"ok": True}
class DemoSource:
    demo = True
    def machines(self, db):
        """Fresh numbers for the made-up machines. The last one went quiet, to show what that looks like."""
        now = int(time.time())
        for i, (aid, name, os_, _, _, disks, failed, cts) in enumerate(MACHINES[:2]):
            s = machine_sample(i, now); info = {"hostname": name, "os": os_ + (" 11" if os_ == "Windows" else " 6.8"), "uptime": str(now % 900000), "last": s, "disks": [{"mount": m, "total": g * 10**9, "free": int(g * 1e9 * (1 - p / 100)), "pct": p} for m, g, p in disks], "failed": failed, "containers": None if cts is None else [{"name": c, "state": "running", "unhealthy": False} for c in cts]}
            if db.run("UPDATE agents SET seen=?, info=? WHERE id=?", (now, json.dumps(info), aid))[0]: db.add(now, {f"agent.{aid}.{k}": v for k, v in s.items()}, 30)
    def __init__(self): self.ag, self.rt, self.po = FakeAdGuard(), FakeRouter(), DemoPortal()
    def ask(self, server, name, port=53, proto="udp", timeout=3): self.ag.asked = (*self.ag.asked[-9:], name); return {"server": server, "port": port, "proto": proto, "name": name, "ok": True, "ms": 6.2 if proto == "udp" else 8.9, "rcode": "NOERROR", "answers": ["0.0.0.0" if "google" in name or "doubleclick" in name else "203.0.113.7"]}      # the demo sends no packet
    def facts(self): return {"hostname": "demo-server", "model": "Demo", "cpu": "Demo CPU", "cores": 8, "os": "Ubuntu 24.04 LTS", "kernel": "demo", "boot": int(time.time()) - 500000, "container": False, "gpu": None, "smart": L("Dữ liệu demo", "Demo data")}
    def host_sample(self): return host_sample(time.time())
    def processes(self): t = time.time(); return {"count": 214, "top": [{"pid": 1000 + i, "name": n, "mem": int(m * 1e6), "shared": 10**6, "cpu": round(c * (1 + .3 * math.sin(t / 9 + i)), 1), "io": int(c * 1e4), "job": j, "start": 5, "container": None, "unit": None} for i, (n, m, c, j) in enumerate([("photos-ml", 890, 9, None), ("media", 640, 12, None), ("python3", 520, 71, "training"), ("postgres", 310, 1.4, None), ("jupyter-lab", 240, .4, "jupyter"), ("dockerd", 130, .7, None)])]}
    def neighbours(self): return [{"ip": i, "mac": m, "dev": "eth0", "fresh": True, "source": "ARP"} for m, i, _ in DEV]
    def sockets(self): return [{"proto": p, "address": "192.168.50.10", "port": 53, "process": "AdGuardHome", "scope": "lan"} for p in ("tcp", "udp")] + [{"proto": "tcp", "address": "127.0.0.1", "port": 8080, "process": "demo", "scope": "loopback"}]
    def smart(self): now = int(time.time()); return [{"name": "/dev/nvme0", "model": "Demo SSD 1TB", "passed": True, "temp": 41, "hours": 9120, "wear": 12, "bad": 0, "warning": False, "t": now}, {"name": "/dev/sda", "model": "Demo HDD 8TB", "passed": True, "temp": 36, "hours": 31000, "wear": None, "bad": 8, "warning": False, "t": now}]
    def wake(self, mac, cards): self.woken = (mac, cards); return len(cards)
    def addresses(self): return [{"dev": "eth0", "ip": "192.168.50.10", "prefix": 24, "scope": "global"}]
    def card_bytes(self, names): self.c = getattr(self, "c", [0, 0]); r = random.Random(); self.c = [self.c[0] + int(2e6 * r.random()), self.c[1] + int(4e5 * r.random())]; return tuple(self.c)
    def wifi_dns(self, dev): return ["192.168.50.10"]
    def firewall(self): return True
    def ports(self, cts, cards): return Ports().sample(cts, {"192.168.50.10"}, DEMO_PORTS)
    def meter(self): return None
    def links(self, rows, lan, vpn): return Links(lambda a, p: {8100: {"scheme": "http", "code": 200, "title": "Photos"}, 8080: {"scheme": "http", "code": 200, "title": "Demo"}, 631: {"scheme": "http", "code": 200, "title": "CUPS"}}.get(p), lambda: '{"Web":{"demo-server.example.ts.net:443":{"Handlers":{"/":{"Proxy":"http://127.0.0.1:8100"}}}},"AllowFunnel":{"demo-server.example.ts.net:443":true}}').sample(rows, lan, vpn)
    def flows(self): t = int(time.time()); return [{"key": f"d{i}", "local": "192.168.50.10", "lport": str(40000 + i), "peer": p, "port": 443, "app": n, "pid": 2000 + i, "rx": (t % 86400) * r, "tx": (t % 86400) * s} for i, (n, p, r, s) in enumerate([("photos-sync", "203.0.113.20", 420000, 9000), ("browser", "198.51.100.7", 160000, 12000), ("browser", "198.51.100.9", 30000, 2000), ("backup", "203.0.113.44", 900, 52000), ("", "192.0.2.15", 4000, 700)])]
    def units(self): return [{"id": n, "scope": "system", "description": n, "state": s, "sub": "running", "enabled": True, "since": 50000, "mem": 4 * 10**7, "restarts": 0, "result": "success"} for n, s in (("AdGuardHome.service", "active"), ("docker.service", "active"))] + [{"id": "family-bot.service", "scope": "user", "description": "Demo family bot", "state": "active", "sub": "running", "enabled": True, "since": 260000, "mem": 6 * 10**7, "restarts": 1, "result": "success", "cpu": 2.4}]
    def timers(self): return [{"unit": "backup.timer", "activates": "backup.service", "next": int(time.time()) + 9000, "last": int(time.time()) - 70000, "scope": "system"}]
    def updates(self): return {"available": 6, "reboot": False}
    def lid(self): return {"HandleLidSwitch": "suspend", "HandleLidSwitchExternalPower": "ignore", "IdleAction": "ignore"}
    def ping(self, ip): return {"ok": True, "ms": round(1 + random.random(), 2), "error": None}
    def dns(self): return {"ok": True, "ms": round(6 + random.random() * 9, 1), "error": None, "server": "192.168.50.10", "port": 53, "rcode": "NOERROR", "answers": ["192.0.2.7"]}
    def check(self, kind, target, keyword=""): bad = "cookbook" in target; return {"ok": not bad, "ms": None if bad else round(14 + random.random() * 20, 1), "code": 502 if bad else 200, "cert": int(time.time()) + (9 if "photos" in target else 60) * 86400 if kind == "https" else None, "error": "HTTP 502" if bad else None}
    def adguard(self): return self.ag
    def router(self): return self.rt
class DemoHelper:
    """Same interface as the real helper, but it only changes this dictionary."""
    def __init__(self): now = int(time.time()); self.s = {n: {"state": "running", "started": now - 90000 - i * 7000} for i, (n, *_) in enumerate(CT)}; self.s["cookbook"]["bad"] = True; self.io = {}
    def call(self, op, timeout=0, **a):
        t = time.time(); ids = {f"{i + 1:012x}": n for i, (n, *_) in enumerate(CT)}
        if op == "hello": return {"docker": {"ok": True, "version": "demo", "api": "demo"}, "policy": {"containers": list(self.s), "units": [], "stacks": ["photos"], "power": False}}
        if op == "containers":
            out = []
            for i, (n, p, mem, cpu, dep) in enumerate(CT):
                s = self.s[n]; on = s["state"] == "running"; k = 1 + .25 * math.sin(t / 60 + i); out.append({"id": f"{i + 1:012x}", "name": n, "image": f"demo/{n}:1.{i}", "state": s["state"], "status": "demo", "project": p, "service": n, "health": "unhealthy" if s.get("bad") and on else "healthy" if on else None, "shares_net": False, "ports": [["127.0.0.1", 8100 + i, 80, "tcp"]] if not n.endswith("db") else [], "allowed": True, "restarts": 0, "exit": 0, "oom": False, "started": s["started"], "finished": None, "mem_limit": 2 * GB if n == "photos-ml" else None, "cpus": None, "policy": "unless-stopped", "networks": [p + "_default"], "volumes": [n + "-data"] if n.endswith("db") else [], "image_id": f"{i + 1:012x}", "depends": dep, **({"cpu": round(cpu * k, 1), "mem": int(mem * k * 1e6), "mem_cache": 10**7, "rx": int(t * (i + 1) * 9000), "tx": int(t * (9 - i) * 4000)} if on else {})})
            return out
        if op == "storage": return {"t": int(t), "layers": 14 * 10**9, "containers": 3 * 10**8, "cache": 2 * 10**9, "images": [{"id": f"{i + 1:012x}", "tag": f"demo/{n}:1.{i}", "size": m * 3 * 10**6, "used": 1, "created": int(t) - 9 * 10**6} for i, (n, _, m, *_) in enumerate(CT)], "volumes": [{"name": n + "-data", "size": 5 * 10**8, "used_by": [n]} for n in ("photos-db", "notes-db")], "networks": [{"name": p + "_default", "driver": "bridge", "internal": False} for p in ("photos", "media", "notes", "tools")]}
        if op == "noospire": return None
        if op in ("logs", "unit_logs"): return [[t - (40 - i) * 3, x] for i, x in enumerate(real.redact(f"INFO demo request {i} finished in {i % 7 + 3} ms" if i % 9 else "WARNING demo retry, token=abc123secret") for i in range(40)) if t - (40 - i) * 3 > a.get("since", 0)]
        if op == "stack_plan": return {"name": a["name"], "services": [{"service": "photos-web", "image": "demo/photos-web:1.1", "now": "000000000001", "target": "0000000000a1", "state": "running", "image_change": True, "config_change": False, "new": False, "volumes": [], "health": True}, {"service": "photos-db", "image": "demo/photos-db", "now": "000000000002", "target": "000000000002", "state": "running", "image_change": False, "config_change": False, "new": False, "volumes": ["photos-db-data"], "health": True}], "removed": [], "fp": "demo", "rollback": True}
        if op == "stack_apply": time.sleep(1); return {"ok": True, "rolled_back": False}
        if op in ("state", "act") and a.get("kind") == "container":
            n = ids.get(a["target"]); s = self.s.get(n)
            if not s: raise Refused(L("Không thấy container", "Container not found"))
            if op == "act": s["state"] = "exited" if a["verb"] == "stop" else "running"; s["started"] = int(t); s.pop("bad", None)
            return {"name": n, "state": s["state"], "health": "unhealthy" if s.get("bad") else "healthy" if s["state"] == "running" else None, "fp": fingerprint(n, s["state"], s["started"])}
        raise Refused(L("Demo không làm thao tác này", "The demo does not do this"))
def fill(db, step=5):
    """A week of made-up history, with a sleeping gap, so that ranges and breaks can be seen."""
    from . import host
    now = int(time.time()) // 60 * 60; rows = {"roll_1m": [], "roll_1h": []}; gap = lambda t: 2 * 86400 < now - t < 2 * 86400 + 5 * 3600; want = {}
    for size, table, days in ((60, "roll_1m", 7), (3600, "roll_1h", 30)):
        for t in range((now - days * 86400) // size * size, now // size * size, size if size == 3600 else 300):
            if gap(t): continue
            v = host.series(host_sample(t)); b = wave(t, phase=.1); r = random.Random(t); v.update({"net.dns": 6 + 12 * b * r.random(), "net.gateway": 1 + r.random(), "net.https": 18 + 9 * r.random(), "up.dns": 1, "up.gateway": 1, "up.internet": 1})
            for n, _, mem, cpu, _ in CT: v[f"ct.{n}.mem"] = mem * 1e6 * (1 + .2 * b); v[f"ct.{n}.cpu"] = cpu * (1 + b)
            for i, m in enumerate(MACHINES): v.update({f"agent.{m[0]}.{k}": x for k, x in machine_sample(i, t).items()})
            for k, x in v.items():
                if x is None: continue
                own = 30 if k.startswith(("net.", "up.", "agent.")) else 10 if k.startswith("ct.") else step
                for m in range(5 if size == 60 else 1): rows[table].append((db.sid(k, own), t + m * 60, x * .93, x * 1.06, x, size // own, size // own))
    with db.lock:
        db.con.execute("BEGIN")
        for table, r in rows.items(): db.con.executemany(f"INSERT OR REPLACE INTO {table} VALUES(?,?,?,?,?,?,?)", r)
        db.con.execute("COMMIT")
    raw = []
    for t in range(now - 6 * 3600, now, 15):
        for k, x in host.series(host_sample(t)).items():
            if x is not None: raw.append((db.sid(k, step), t, x))
        if t % 30 == 0: r = random.Random(t); raw += [(db.sid(k, 30), t, v) for k, v in (("net.dns", 6 + 9 * r.random()), ("net.gateway", 1 + r.random()), ("net.https", 18 + 9 * r.random()), ("up.dns", 1), ("up.gateway", 1), ("up.internet", 1))] + [(db.sid(f"ct.{n}.{k}", 10), t + d, v * (1 + .2 * r.random())) for n, _, mem, cpu, _ in CT for k, v in (("mem", mem * 1e6), ("cpu", cpu), ("rx", cpu * 2e3), ("tx", cpu * 1e3)) for d in (0, 10, 20)] + [(db.sid(f"agent.{m[0]}.{k}", 30), t, v) for i, m in enumerate(MACHINES) if i < 2 or t < now - 2400 for k, v in machine_sample(i, t).items()]
    with db.lock: db.con.execute("BEGIN"); db.con.executemany("INSERT OR REPLACE INTO raw VALUES(?,?,?)", raw); db.con.execute("COMMIT")
    db.set_kv("rolled_roll_1m", now); db.set_kv("rolled_roll_1h", now // 3600 * 3600)
    use = []
    for t in range((now - 60 * 86400) // 3600 * 3600, now // 3600 * 3600, 3600):
        if gap(t): continue
        r = random.Random(t); b = wave(t, phase=.1) ** 2 * (1.5 if t // 86400 % 7 in (2, 3) else 1); rx, tx = int(3e9 * b * r.random() + 2e7), int(4e8 * b * r.random() + 4e6); use.append((t, "if", "eth0", rx, tx)); use.append((t, "wan", "wan", rx * 3, tx * 2))
        use += [(t, "app", n, int(rx * p), int(tx * q)) for n, p, q in (("photos-sync", .46, .1), ("browser", .27, .16), ("backup", .01, .52), ("", .02, .02))] + [(t, "ct", n, int(rx * .02 * (9 - i)), int(tx * .02 * (i + 1))) for i, (n, *_) in enumerate(CT)]
    with db.lock: db.con.execute("BEGIN"); db.con.executemany("INSERT OR REPLACE INTO usage VALUES(?,?,?,?,?)", use); db.con.execute("COMMIT")
    for n, kind, target, ct in (("Photos", "https", "https://photos.example/", "photos-web"), ("Media", "http", "http://media.example/", "media-server"), ("Cookbook", "http", "http://cookbook.example/", "cookbook"), ("Notes", "http", "http://notes.example/", "notes-app")): db.run("INSERT INTO services(name,type,target,host,container,shown,created) VALUES(?,?,?,?,?,?,?)", (n, kind, target, "demo-server", ct, int(n != "Notes"), now))
    db.run("INSERT INTO incidents(rule,target,title,state,start,fired,ended,value,evidence) VALUES('dns_down','dns',?,'resolved',?,?,?,'','{}')", (L("DNS không phân giải được", "DNS does not resolve"), now - 30000, now - 29900, now - 28500))
    for i, (aid, name, os_, _, _, disks, failed, _) in enumerate(MACHINES): db.run("INSERT OR IGNORE INTO agents(id,name,os,key,created,seen,info) VALUES(?,?,?,'demo',?,?,?)", (aid, name, os_, now - 40 * 86400, now - 2400, json.dumps({"hostname": name, "os": os_ + " 6.8", "uptime": "812000", "last": machine_sample(i, now - 2400), "disks": [{"mount": m, "total": g * 10**9, "free": int(g * 1e9 * (1 - p / 100)), "pct": p} for m, g, p in disks], "failed": failed, "containers": None})))
    for n, user, h in (("nas", "admin", "192.168.50.30"), ("garden-pi", "pi", "192.168.50.31")): db.run("INSERT INTO ssh_hosts(name,user,host,created) VALUES(?,?,?,?)", (n, user, h, now))
