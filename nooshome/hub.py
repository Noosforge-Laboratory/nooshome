"""One shared collector. Every source has its own thread, so a slow or lost source never stops the others."""
import collections, glob, json, os, queue, re, shutil, sys, threading, time, traceback
from . import cloud, host, net, router as routers, backup
from .adguard import AdGuard, AdGuardError
from .agents import Agents
from .alerts import Alerts
from .helper import Client, Refused
from .i18n import L
from .notify import Notifier
from .ports import Ports, firewall
from .links import Links
from .tokens import Tokens
from .traffic import Traffic, connections, meter

class RealSource:
    demo = False
    def __init__(self, cfg): self.cfg, self.sampler, self.procs = cfg, host.HostSampler(cfg["intervals"]["host"]), host.Processes(); self.quick = host.HostSampler(cfg["intervals"]["host"]); self.scan = Ports(); self.pages = Links()
    facts = staticmethod(host.facts); neighbours = staticmethod(host.neighbours); sockets = staticmethod(host.sockets); addresses = staticmethod(host.addresses)
    flows = staticmethod(connections); meter = staticmethod(meter); card_bytes = staticmethod(host.card_bytes); wifi_dns = staticmethod(host.wifi_dns); firewall = staticmethod(firewall)
    def ports(self, cts, cards): return self.scan.sample(cts, cards)
    def links(self, rows, lan, vpn): return self.pages.sample(rows, lan, vpn)
    updates = staticmethod(host.updates); lid = staticmethod(host.lid_policy); smart = staticmethod(host.smart)
    ping = staticmethod(net.ping); check = staticmethod(net.check); wake = staticmethod(net.wake); ask = staticmethod(net.dns_query)
    def host_sample(self): return self.sampler.sample()
    def live_sample(self): return self.quick.sample()
    def processes(self): return self.procs.sample()
    def dns(self): a = self.cfg["adguard"]; return net.dns_query(a["dns_address"], self.cfg["dns_name"], a["dns_port"])
    def adguard(self):
        a = self.cfg["adguard"]; return AdGuard(a["url"], a["user"], self.cfg.secret("adguard_password")) if a["url"] else None
    def router(self): return routers.make(self.cfg["router"], self.cfg.secret("router_password"))

AD_NAMES = ("doubleclick.net", "googleadservices.com", "pagead2.googlesyndication.com")
CRITICAL = re.compile(r"(?i)adguard|pihole|dns|unbound|router|gateway|egress|tailscale|nooshome")

class Hub:
    def __init__(self, cfg, db, helper=None, source=None):
        self.cfg, self.db, self.src = cfg, db, source or RealSource(cfg); self.helper = helper or Client(cfg.helper_socket); self.agents = Agents(db)
        if not self.src.demo: self.src.units = lambda: self.helper.call("units")["units"]; self.src.timers = lambda: self.helper.call("units")["timers"]
        self.notifier = Notifier(cfg, db); self.alerts = Alerts(db, self._notify); self.state, self.lock, self.subs, self.stop = {}, threading.RLock(), set(), threading.Event()
        self.fail = collections.Counter(); self.prev_ct, self.restarts, self.jobs, self.down, self.failed_units = {}, {}, {}, {}, set(); self.oom = None; self.router_api = None; self.threads = []; self.proc_lock = threading.Lock(); self.auto_fail = collections.Counter()
        for r in db.q("SELECT * FROM outages WHERE end IS NULL"): self.down[r["subject"]] = r["id"]
        self.started = int(time.time()); self.traffic = Traffic(db); self.speed, self.speed_last, self.watched, self.ports_seen = collections.deque(maxlen=300), None, 0, None; self.live_at = 0; self.unit_cpu = {}; self.tokens = Tokens(db, cfg["bots"], plans=cfg["token_plans"]); self.uptimes, self.uptime_t = {}, 0; self.clouds = {} if self.src.demo else cloud.load(cfg); self.cf, self.cf_lock = {}, threading.Lock()
    # ---- publishing
    def _notify(self, kind, inc):
        if not self.src.demo: self.notifier.push(kind, inc)
    def put(self, name, data=None, error=None, step=60, kind="error"):
        with self.lock:
            old = self.state.get(name) or {}
            s = {"t": int(time.time()) if error is None else old.get("t"), "tried": int(time.time()), "step": step, "error": error, "kind": kind if error else None, "data": data if error is None else old.get("data")}; self.state[name] = s
        self.publish(name, s)
    def publish(self, name, body):
        with self.lock: subs = list(self.subs)
        if not subs: return
        m = f"event: {name}\ndata: {json.dumps(body, ensure_ascii=False)}\n\n".encode()
        for q in subs:
            try: q.put_nowait(m)
            except queue.Full:
                with self.lock: self.subs.discard(q)
                q.dead = True                       # a slow browser reconnects and gets a fresh snapshot
    def subscribe(self):
        q = queue.Queue(200); q.dead = False
        with self.lock: self.subs.add(q)
        return q
    def snapshot(self):
        with self.lock: return dict(self.state)
    def data(self, name): return (self.state.get(name) or {}).get("data")
    def incidents_changed(self): self.publish("incidents", {"t": int(time.time()), "data": self.alerts.open()})
    # ---- loops
    def loop(self, name, step, f, first=0):
        def go():
            if self.stop.wait(first): return
            while not self.stop.is_set():
                t = time.monotonic()
                try: f()
                except Refused as e: self.put(name, error=str(e), step=step)
                except Exception as e: self.put(name, error=L(f"Lỗi khi đo: {type(e).__name__}", f"Measuring failed: {type(e).__name__}"), step=step); print("loop", name, traceback.format_exc(limit=3), file=sys.stderr)
                if self.stop.wait(max(.5, step - (time.monotonic() - t))): return
        th = threading.Thread(target=go, name=name, daemon=True); th.start(); self.threads.append(th)
    def start(self):
        last = self.db.one("SELECT max(t) t FROM raw"); now = int(time.time())
        if last and last["t"] and now - last["t"] > 90: self.db.event("info", "gap", L("Không có số đo trong lúc NoosHome tắt", "No measurements while NoosHome was off"), L(f"{(now - last['t']) // 60} phút", f"{(now - last['t']) // 60} min"), source="nooshome", t=now)
        self.put("facts", self.src.facts(), step=86400); i = self.cfg["intervals"]; self.traffic.restore(self.data("facts")["boot"], now)
        self.loop("host", i["host"], self.do_host); self.loop("procs", 60, self.do_procs, 1); self.loop("docker", i["docker"], self.do_docker, .5); self.loop("storage", 3600, self.do_storage, 20); self.loop("units", 30, self.do_units, 1.5); self.loop("smart", 300, self.do_smart, 3)
        if not self.src.demo: self.loop("live", 1, self.do_live, 1.2)
        self.loop("net", i["network"], self.do_net, 1); self.loop("services", i["services"], self.do_services, 3); self.loop("devices", i["devices"], self.do_devices, 2); self.loop("adguard", 60, self.do_adguard, 2); self.loop("router", 60, self.do_router, 2.5)
        if not self.src.demo: self.loop("tokens", 60, self.do_tokens, 8)
        if self.cfg["noospire"]: self.loop("noospire", 60, self.do_noospire, 4)
        self.loop("agents", 30, self.do_agents, 5); self.loop("upkeep", 60, self.upkeep, 30); self.loop("timers", 2, self.do_due, 6); self.loop("traffic", 2, self.do_traffic, 3); self.loop("speed", 2, self.do_speed, 1); self.loop("ports", 30, self.do_ports, 4); self.loop("links", 60, self.do_links, 7); self.loop("adblock", 300, self.do_adblock, 5)
    def close(self):
        self.stop.set()
        for t in self.threads: t.join(1.5)
        self.traffic.flush()
        self.db.close()
    # ---- host
    def do_host(self):
        s = self.src.host_sample(); step = self.cfg["intervals"]["host"]; t = s["t"]; r = self.alerts.rules
        if s["gap"]: self.db.event("info", "gap", L("Máy vừa ngủ hoặc bộ đo bị dừng", "The machine slept or measuring paused"), L(f"Không có số đo trong {round(s['gap'] / 60, 1)} phút", f"No measurements for {round(s['gap'] / 60, 1)} min"), source="host", t=t)
        self.db.add(t, host.series(s), step); m = s["mem"]; ev = lambda name: {"series": name, "t": t}
        if time.monotonic() - self.live_at > 3: self.put("host", s, step=step)      # an open page already gets newer numbers from do_live
        self.alerts.observe("cpu_high", "host", None if s["cpu"] is None else s["cpu"] > r["cpu_high"]["threshold"], f"{s['cpu']} %", ev("cpu"), t)
        pct = round(100 * m["available"] / m["total"], 1); self.alerts.observe("ram_low", "host", pct < r["ram_low"]["threshold"], L(f"còn {pct} %", f"{pct} % left"), ev("ram.available"), t)
        for d in s["disks"]: self.alerts.observe("disk_full", d["mount"], d["pct"] > r["disk_full"]["threshold"], f"{d['pct']} %", ev("disk"), t)
        if s["oom"] is not None:
            if self.oom is not None and s["oom"] > self.oom: self.alerts.once("oom", "host", r["oom"]["name"], f"+{s['oom'] - self.oom}", ev("ram.available"), t)
            self.oom = s["oom"]
    def do_live(self):
        """The same host numbers every second while a page is open. History and alerts stay with do_host."""
        with self.lock: seen = bool(self.subs)
        if not seen: return
        s = self.src.live_sample()
        if s["cpu"] is None: return                           # first reading after a pause: no rates yet
        self.live_at = time.monotonic(); self.put("host", s, step=self.cfg["intervals"]["host"])
    def sample_procs(self):
        with self.proc_lock:
            s = self.state.get("procs")
            if s and s["t"] and time.time() - s["t"] < 4: return s
            p = self.src.processes(); self.put("procs", p, step=60); return self.state["procs"]
    def do_procs(self):
        p = self.sample_procs()["data"]; t = int(time.time()); keep = lambda k, n: sorted((x for x in p["top"] if x.get(k)), key=lambda x: -x[k])[:n]; rows = {x["pid"]: x for k in ("mem", "cpu", "io") for x in keep(k, 8)}
        self.db.run("INSERT OR REPLACE INTO procs VALUES(?,?)", (t, json.dumps({"count": p["count"], "top": [{k: v for k, v in x.items() if v is not None} for x in rows.values()]}, separators=(",", ":"))))
        now = {(x["pid"], x["start"]): x for x in p["top"] if x["job"] == "training"}
        for k, x in self.jobs.items():
            if k not in now: self.db.event("info", "job", L(f"Tác vụ {x['name']} không còn chạy", f"Job {x['name']} is no longer running"), f"PID {x['pid']}", source="host"); self.alerts.once("job_gone", f"{x['name']}:{x['pid']}", self.alerts.rules["job_gone"]["name"], x["name"])
        self.jobs = now
    def do_units(self):
        u = self.src.units(); now = time.monotonic(); seen = {}
        for x in u:
            k = (x["scope"], x["id"]); old, ns = self.unit_cpu.get(k), x.pop("cpu_ns", None); r = host.rate(old[1], ns, now - old[0]) if old else None; x["cpu"] = x.get("cpu") if r is None else round(r / 1e7, 1); seen[k] = (now, ns)
        for b in self.cfg["bots"]:                            # a bot that keeps restarting is never "failed", so look for "not active"
            s = next((x["state"] for x in u if x["scope"] == "user" and x["id"] == b["unit"]), "not found"); self.alerts.observe("bot_down", b["name"], s != "active", s)
        self.unit_cpu = seen; self.put("units", {"units": u, "timers": self.src.timers(), "updates": self.src.updates(), "lid": self.src.lid()}, step=30)
        for x in u: self.alerts.observe("unit_failed", x["id"], x["state"] == "failed", x["result"] or "")
    # ---- docker
    def do_docker(self):
        step = self.cfg["intervals"]["docker"]
        try: hello = self.helper.call("hello"); cts = self.helper.call("containers", timeout=25)
        except Refused as e:
            self.put("docker", error=str(e), step=step, kind="permission" if "quyền" in str(e) else "down")
            if self.data("docker"): self.alerts.observe("source_lost", "docker", True, str(e))
            return
        t = int(time.time()); self.alerts.observe("source_lost", "docker", False); vals = {}; seen = {}; th = self.alerts.rules["container_restarts"]["threshold"]
        for c in cts:
            n = c["name"]; old = self.prev_ct.get(n); seen[n] = {"t": t, "id": c["id"], "state": c["state"], "rx": c.get("rx"), "tx": c.get("tx"), "image": c.get("image_id")}
            if old and old["id"] == c["id"]: c["rx_rate"], c["tx_rate"] = host.rate(old["rx"], c.get("rx"), t - old["t"]), host.rate(old["tx"], c.get("tx"), t - old["t"])
            if c["state"] == "running": vals.update({f"ct.{n}.cpu": c.get("cpu"), f"ct.{n}.mem": c.get("mem"), f"ct.{n}.rx": c.get("rx_rate"), f"ct.{n}.tx": c.get("tx_rate")})
            if self.prev_ct:
                if not old: self.db.event("info", "container", L(f"Container mới: {n}", f"New container: {n}"), c["image"], source=n)
                elif old["state"] != c["state"]: self.db.event("info" if c["state"] == "running" else "warn", "container", f"{n}: {old['state']} → {c['state']}", L(f"mã thoát {c.get('exit')}", f"exit code {c.get('exit')}") if c["state"] == "exited" else "", source=n)
                elif old["image"] != c.get("image_id") and c.get("image_id"): self.db.event("info", "container", L(f"{n} đổi image", f"{n} changed image"), f"{old['image']} → {c['image_id']}", source=n)
            h = self.restarts.setdefault(n, collections.deque(maxlen=80)); h.append((t, c.get("restarts", 0)))
            while h and h[0][0] < t - 600: h.popleft()
            grew = max(0, h[-1][1] - h[0][1]) if h else 0; self.alerts.observe("container_restarts", n, grew >= th, L(f"{grew} lần trong 10 phút", f"{grew} times in 10 min"), {"container": n}); self.alerts.observe("container_unhealthy", n, c["health"] == "unhealthy", c["status"], {"container": n})
        for n in set(self.prev_ct) - set(seen):
            self.db.event("info", "container", L(f"Container đã bị xóa: {n}", f"Container removed: {n}"), source=n); self.restarts.pop(n, None)
            for rule in ("container_restarts", "container_unhealthy"): self.alerts.observe(rule, n, False)
        self.prev_ct = seen; self.db.add(t, vals, step); self.put("docker", {"version": hello["docker"].get("version"), "policy": hello["policy"], "containers": cts}, step=step)
    def do_storage(self): self.put("storage", self.helper.call("storage", timeout=70), step=3600)
    def do_smart(self):
        l = self.src.smart(); self.put("smart", l, step=300)
        for d in l or []:
            why = [x for x, on in ((L("tự báo là sắp hỏng", "reports that it is failing"), not d["passed"] or d["warning"]), (L(f"{d['bad']} lỗi đọc dữ liệu", f"{d['bad']} unreadable parts"), d["bad"]), (L(f"đã mòn {d['wear']} %", f"{d['wear']} % worn"), (d["wear"] or 0) >= self.alerts.rules["disk_health"]["threshold"])) if on]
            self.alerts.observe("disk_health", d["name"], bool(why), why[0] if why else "", {"series": "disk", "disk": d["name"]})
        self.db.add(int(time.time()), {f"smart.{d['name'].rsplit('/', 1)[-1]}.temp": d["temp"] for d in l or []}, 300)
    def check_plans(self):
        r = self.alerts.rules
        for n, p in self.tokens.left.items():
            if p.get("total") is None: continue
            pct = round(100 * p["left"] / p["total"], 1) if p["total"] else 0; self.alerts.observe("tokens_low", n, pct < r["tokens_low"]["threshold"], L(f"còn {pct} %", f"{pct} % left"))
            if p["ends"]: d = (p["ends"] - time.time()) / 86400; self.alerts.observe("plan_ends", n, d < r["plan_ends"]["threshold"], L(f"còn {max(0, int(d))} ngày", f"{max(0, int(d))} days left"))
    def do_tokens(self): self.tokens.ask_plans(); self.check_plans(); self.tokens.collect(self.stop.is_set)
    def do_noospire(self): self.put("noospire", self.helper.call("noospire", timeout=30), step=60)
    # ---- network
    def outage(self, subject, down, reason=""):
        t = int(time.time())
        if down and subject not in self.down: self.down[subject] = self.db.run("INSERT INTO outages(subject,start,reason) VALUES(?,?,?)", (subject, t, reason))[1]
        elif not down and subject in self.down: self.db.run("UPDATE outages SET end=? WHERE id=?", (t, self.down.pop(subject)))
    def streak(self, key, ok): self.fail[key] = 0 if ok else self.fail[key] + 1; return self.fail[key]
    def do_net(self):
        step = self.cfg["intervals"]["network"]; h = self.data("host") or {}; gw = (h.get("route") or {}).get("gateway"); res = {}
        def run(k, f, *a):
            try: res[k] = f(*a)
            except Exception as e: res[k] = {"ok": False, "ms": None, "error": type(e).__name__}
        jobs = [threading.Thread(target=run, args=a, daemon=True) for a in [("dns", self.src.dns), *([("gateway", self.src.ping, gw)] if gw else []), *((p["id"], self.src.check, p["type"], p["target"]) for p in self.cfg["probes"])]]
        for j in jobs: j.start()
        for j in jobs: j.join(9)
        t = int(time.time()); g = res.get("gateway"); d = res.get("dns", {"ok": False, "ms": None, "error": "timeout"}); web = [{"id": p["id"], "name": p["name"], **res.get(p["id"], {"ok": False, "ms": None, "error": "timeout"})} for p in self.cfg["probes"]]
        inet = any(p["ok"] for p in web) if web else None; r = self.alerts.rules
        gf, df = self.streak("gateway", bool(g and g["ok"])), self.streak("dns", d["ok"]); nf = self.streak("internet", inet is not False)
        self.alerts.observe("gateway_down", "router", gf >= r["gateway_down"]["threshold"], gw or L("Không có đường mặc định", "No default route"), {"series": "net.gateway", "t": t})
        self.alerts.observe("dns_down", "dns", df >= r["dns_down"]["threshold"], L(f"{df} lần liên tiếp", f"{df} in a row"), {"series": "net.dns", "t": t})
        parent = gf >= 4 or df >= 4                           # the router or DNS already explains it: no child alert
        self.alerts.observe("internet_down", "internet", None if parent else nf >= r["internet_down"]["threshold"], L(f"{nf} lần liên tiếp", f"{nf} in a row"), {"series": "net.https", "t": t})
        for k, f in (("gateway", gf), ("dns", df), ("internet", nf)): self.outage(k, f >= 7)                          # 7 checks, 10 seconds apart: one minute
        ok = [p["ms"] for p in web if p["ok"]]
        self.db.add(t, {"net.gateway": g["ms"] if g and g["ok"] else None, "net.dns": d["ms"] if d["ok"] else None, "net.https": min(ok) if ok else None, "up.gateway": int(bool(g and g["ok"])), "up.dns": int(d["ok"]), "up.internet": None if inet is None else int(inet)}, step)
        verdict = "gateway" if not (g and g["ok"]) and not inet else "dns" if not d["ok"] else "internet" if inet is False else "ok"
        self.put("net", {"gateway": {"ip": gw, **(g or {"ok": False, "ms": None, "error": "no route"})}, "dns": d, "https": web, "internet": inet, "verdict": verdict, "addresses": self.src.addresses(), "sockets": self.src.sockets()}, step=step); self.incidents_changed()
    def do_traffic(self):
        now = time.time(); h = self.data("host"); tr = self.traffic
        if not h or now - tr.t < (1.5 if now < self.watched else 9.5): return      # programs: every 10 seconds, every 2 while someone looks
        cards = {n: i for n, i in h["net"].items() if i["physical"]}; own = {a["ip"] for a in (self.data("net") or {}).get("addresses", []) if a["dev"] in cards}
        tr.count("if", {n: (n, i["rx"], i["tx"]) for n, i in cards.items()}, now)
        if (self.state.get("docker") or {}).get("error") is None: tr.count("ct", {c["id"]: (c["name"], c.get("rx"), c.get("tx")) for c in (self.data("docker") or {}).get("containers", []) if c["state"] == "running"}, now)
        wan = (self.data("router") or {}).get("wan")
        if wan and wan.get("rx") is not None: tr.count("wan", {"wan": ("wan", wan["rx"], wan["tx"])}, now)
        if own: tr.programs(self.src.flows(), own, now, self.src.meter(), {c["id"][:12]: c["name"] for c in (self.data("docker") or {}).get("containers", [])})
        if now - getattr(tr, "saved", 0) > 60: tr.flush(); tr.saved = now
        self.put("traffic", {"apps": tr.live[:12], "exact": tr.exact, "conns": len(tr.open), "today": tr.today(now), "wan": wan is not None}, step=10)
    def do_speed(self):
        """The network card every 2 seconds. Kept in memory for 10 minutes; history uses the 5-second samples."""
        cards = [n for n, i in (self.data("host") or {}).get("net", {}).items() if i["physical"]]
        if not cards: return
        t = time.time(); rx, tx = self.src.card_bytes(cards); o = self.speed_last; self.speed_last = (t, rx, tx, cards)
        if not o or o[3] != cards: return
        a, b = host.rate(o[1], rx, t - o[0]), host.rate(o[2], tx, t - o[0])
        if t - o[0] > 10 or a is None or b is None: a = b = None
        p = [round(t, 1), a and round(a), b and round(b)]; self.speed.append(p); self.publish("speed", {"t": int(t), "data": p})
    def do_ports(self):
        cards = {n for n, i in (self.data("host") or {}).get("net", {}).items() if i["physical"]}; cards |= {a["ip"] for a in (self.data("net") or {}).get("addresses", []) if a["dev"] in cards}
        l = self.src.ports((self.data("docker") or {}).get("containers", []), cards); self.put("ports", {"rows": l, "firewall": self.src.firewall()}, step=30)
        if not self.data("net") or self.fail["ports"] < 2: self.fail["ports"] += 1; return
        now = {(r["proto"], r["port"], r["name"]) for r in l if r["wifi"] and not r["temp"]}
        for p, n, who in sorted(now - self.ports_seen) if self.ports_seen is not None else (): self.db.event("warn", "port", L(f"Cổng mới mở ra mạng: {n}/{p}", f"New port open to the network: {n}/{p}"), who, source="host")
        self.ports_seen = now if self.ports_seen is None else self.ports_seen | now
    def do_links(self):
        p = self.data("ports")
        if not p: return
        cards = {n for n, i in (self.data("host") or {}).get("net", {}).items() if i["physical"]}; a = [x for x in self.src.addresses() if ":" not in x["ip"]]
        self.put("links", self.src.links(p["rows"], [x["ip"] for x in a if x["dev"] in cards], [x["ip"] for x in a if host.scope_of(x["ip"]) == "vpn"]), step=60)
    def do_adblock(self):
        """Ask for well-known ad names: a blocking DNS answers with nothing. Works without the AdGuard password."""
        a = self.cfg["adguard"]; out = []
        for who, server, port in [("here", a["dns_address"], a["dns_port"]), *(("wifi", s, 53) for s in self.src.wifi_dns((self.data("host") or {}).get("route", {}).get("dev")))]:
            real = self.src.ask(server, self.cfg["dns_name"], port); res = [self.src.ask(server, n, port) for n in AD_NAMES] if real["ok"] and real["answers"] else []
            res = [r for r in res if r["ok"]]; out.append({"who": who, "server": server, "asked": len(res), "blocked": sum(not [x for x in r["answers"] if x not in ("0.0.0.0", "::")] for r in res)})
        self.put("adblock", out, step=300)
    def do_services(self):
        rows = self.db.q("SELECT * FROM services WHERE enabled=1"); step = self.cfg["intervals"]["services"]; out = []; res = {}; th = self.alerts.rules["service_down"]["threshold"]; days = self.alerts.rules["cert_soon"]["threshold"]
        def one(s): res[s["id"]] = self.src.check(s["type"], s["target"], s["keyword"]) if s["keyword"] else self.src.check(s["type"], s["target"])
        for i in range(0, len(rows), 8):
            ts = [threading.Thread(target=one, args=(s,), daemon=True) for s in rows[i:i + 8]]
            for x in ts: x.start()
            for x in ts: x.join(9)
        now = int(time.time()); cts = {c["name"]: c for c in (self.data("docker") or {}).get("containers", [])}; vals = {}
        for s in rows:
            r = res.get(s["id"], {"ok": False, "ms": None, "error": "timeout"}); n = self.streak(f"svc{s['id']}", r["ok"]); c = cts.get(s["container"])
            why = r.get("error") or ""; why = L(f"container {c['name']} đang {c['state']}", f"container {c['name']} is {c['state']}") if c and c["state"] != "running" and not r["ok"] else why
            self.alerts.observe("service_down", s["name"], n >= th, why, {"service": s["id"]}); self.outage(f"service:{s['id']}", n >= th, why); vals[f"svc.{s['id']}"] = r["ms"] if r["ok"] else None; vals[f"up.svc.{s['id']}"] = int(r["ok"])
            if r.get("cert"): left = (r["cert"] - now) // 86400; self.alerts.observe("cert_soon", s["name"], left < days, L(f"còn {left} ngày", f"{left} days left"), {"service": s["id"]})
            out.append({**s, "depends": json.loads(s["depends"]), "ok": r["ok"], "ms": r["ms"], "error": why or None, "cert": r.get("cert"), "code": r.get("code"), "container_state": c and c["state"], "fails": n})
        self.db.add(now, vals, step)
        if now - self.uptime_t > 300 or {s["id"] for s in rows} - set(self.uptimes): self.uptime_t = now; self.uptimes = {s["id"]: {k: self.db.uptime(f"up.svc.{s['id']}", d * 86400, now) if now - (s["created"] or 0) >= least * 86400 else None for k, d, least in (("day", 1, 0), ("week", 7, 1), ("month", 30, 7))} for s in rows}
        for o in out: o["uptime"] = self.uptimes[o["id"]]
        self.put("services", out, step=step)
    # ---- devices
    def do_devices(self):
        now = int(time.time()); base = not self.db.kv("devices_seen"); rt = self.data("router") or {}; seen = [dict(x) for x in self.src.neighbours()]
        seen += [{"mac": x["mac"], "ip": x["ip"], "hostname": x["hostname"], "fresh": False, "source": "DHCP"} for x in rt.get("leases", []) if x.get("mac")]; seen += [{**x, "ip": None, "fresh": True, "source": "Wi-Fi"} for x in rt.get("clients", [])]
        for x in seen:
            d = self.db.one("SELECT * FROM devices WHERE mac=?", (x["mac"],))
            if not d:
                i = self.db.run("INSERT INTO devices(mac,first,last,source,known) VALUES(?,?,?,?,0)", (x["mac"], now, now, x["source"]))[1]; d = self.db.one("SELECT * FROM devices WHERE id=?", (i,))
                if not base: self.db.event("info", "device", L("Thấy thiết bị mới", "A new device appeared"), f"{x['ip'] or ''} {x['mac']}", source=x["source"], ref=f"device:{i}"); self.alerts.once("device_new", x["mac"], self.alerts.rules["device_new"]["name"], x["ip"] or "", {"device": i}, now)
            up = {k: x[k] for k in ("hostname", "ssid", "signal", "link") if x.get(k)}
            if x["fresh"]: up["last"] = now
            if up: self.db.run(f"UPDATE devices SET {','.join(k + '=?' for k in up)} WHERE id=?", (*up.values(), d["id"]))
            if x.get("ip"): self.db.run("INSERT INTO sightings VALUES(?,?,?,?,?) ON CONFLICT DO UPDATE SET last=CASE WHEN ? THEN excluded.last ELSE last END", (d["id"], x["ip"], x["source"], now, now, int(x["fresh"])))
        if base and seen: self.db.set_kv("devices_seen", now)
        self.devices_out()
    def devices_out(self):
        ips = collections.defaultdict(list); now = int(time.time()); pauses = {p["mac"]: p for p in self.db.q("SELECT * FROM router_pauses WHERE active=1")}
        for s in self.db.q("SELECT * FROM sightings WHERE last>? ORDER BY last DESC", (now - 7 * 86400,)): ips[s["device_id"]].append({k: s[k] for k in ("ip", "source", "last")})
        gw = ((self.data("host") or {}).get("route") or {}).get("gateway"); out = []
        for d in self.db.q("SELECT * FROM devices ORDER BY last DESC LIMIT 500"):
            m = d["mac"] or ""; out.append({**d, "ips": ips[d["id"]][:6], "random": bool(m) and m[1] in "26ae", "online": now - (d["last"] or 0) < 300, "gateway": any(i["ip"] == gw for i in ips[d["id"]]), "paused_until": pauses[m]["until"] if m in pauses else None})
        self.put("devices", out, step=self.cfg["intervals"]["devices"])
    def home_cards(self):
        """Own IPv4 addresses on real network cards: not Docker, not a VPN."""
        cards = {n for n, i in (self.data("host") or {}).get("net", {}).items() if i["physical"]}; return [(a["ip"], a["prefix"]) for a in self.src.addresses() if a["dev"] in cards and ":" not in a["ip"]]
    def do_adguard(self):
        a = self.src.adguard()
        if not a: return self.put("adguard", None, step=60)
        try: self.put("adguard", a.summary(), step=60); self.alerts.observe("source_lost", "adguard", False)
        except AdGuardError as e: self.put("adguard", error=str(e), step=60, kind=e.kind); self.alerts.observe("source_lost", "adguard", True, str(e))
    def do_router(self):
        key = json.dumps(self.cfg["router"], sort_keys=True)
        if not self.router_api or self.router_api[0] != key: self.router_api = (key, self.src.router())
        r = self.router_api[1]; s = r.snapshot(); s["capabilities"] = r.capabilities(); s["gateway"] = ((self.data("host") or {}).get("route") or {}).get("gateway"); old = self.data("router") or {}
        if s["wan"] and old.get("wan"): s["wan"]["rx_rate"], s["wan"]["tx_rate"] = (host.rate(old["wan"].get(k), s["wan"].get(k), s["t"] - old["t"]) for k in ("rx", "tx")); self.db.add(s["t"], {"wan.rx": s["wan"]["rx_rate"], "wan.tx": s["wan"]["tx_rate"]}, 60)
        self.put("router", s, step=60)
    def do_agents(self):
        if self.src.demo: self.src.machines(self.db)
        l = self.agents.list(); now = int(time.time()); r = self.alerts.rules; mine = {}
        for i in self.alerts.open(): mine.setdefault(json.loads(i["evidence"] or "{}").get("agent"), []).append((i["rule"], i["target"]))
        for a in l:
            n, lost, bad = a["name"], now - (a["seen"] or 0) > r["agent_lost"]["threshold"], {}
            if not a["revoked"]:
                if lost: bad["agent_lost", n] = L("Không còn số đo mới", "No new measurements")
                else: bad = self.agent_problems(n, a["info"])
                for (rule, target), v in bad.items(): self.alerts.observe(rule, target, True, v, {"agent": a["id"]})
            for rule, target in mine.get(a["id"], ()):          # what is no longer reported is over; a lost machine proves nothing
                if (rule, target) not in bad and (a["revoked"] or not lost): self.alerts.observe(rule, target, False)
        self.put("agents", l, step=30); self.incidents_changed(); self.automate()
    def agent_problems(self, name, info):
        """The same rules as for this machine. The target starts with the machine's name."""
        r, m, out = self.alerts.rules, info.get("last") or {}, {}; total, free = m.get("ram.total"), m.get("ram.available")
        if m.get("cpu", 0) > r["cpu_high"]["threshold"]: out["cpu_high", f"{name} · CPU"] = f"{m['cpu']} %"
        if total and free is not None and 100 * free / total < r["ram_low"]["threshold"]: p = round(100 * free / total, 1); out["ram_low", f"{name} · RAM"] = L(f"còn {p} %", f"{p} % left")
        for d in info.get("disks") or []:
            if d["pct"] > r["disk_full"]["threshold"]: out["disk_full", f"{name} · {d['mount']}"] = f"{d['pct']} %"
        for u in info.get("failed") or []: out["unit_failed", f"{name} · {u}"] = ""
        for c in info.get("containers") or []:
            if c["unhealthy"]: out["container_unhealthy", f"{name} · {c['name']}"] = c["state"]
        return out
    # ---- automation: suggests by default, acts only on rules the owner switched to auto
    def automate(self):
        cts = {c["name"]: c for c in (self.data("docker") or {}).get("containers", [])}; now = int(time.time())
        for a in self.db.q("SELECT * FROM automations WHERE mode!='off'"):
            c = cts.get(a["container"]); st = json.loads(a["state"])
            if not c or c["health"] != "unhealthy": self.auto_fail[a["id"]] = 0; continue
            self.auto_fail[a["id"]] += 1
            if self.auto_fail[a["id"]] < a["failures"] or now - st.get("last", 0) < a["cooldown"] or st.get("halted"): continue
            st["last"] = now; self.db.run("UPDATE automations SET state=? WHERE id=?", (json.dumps(st), a["id"])); self.auto_fail[a["id"]] = 0
            if a["mode"] != "auto" or CRITICAL.search(a["container"]): self.db.event("info", "automation", L(f"Đề xuất khởi động lại {c['name']}", f"Suggestion: restart {c['name']}"), a["name"], source=c["name"]); continue
            res = ""
            try:
                s = self.helper.call("state", kind="container", target=c["id"]); self.helper.call("act", timeout=70, kind="container", target=c["id"], verb="restart", expect=s["fp"], exec_id=os.urandom(12).hex())
                for _ in range(12):
                    if self.stop.wait(2.5): return
                    s = self.helper.call("state", kind="container", target=c["id"])
                    if s["state"] == "running" and s["health"] in (None, "healthy"): break
                else: raise Refused(L("Vẫn không khỏe sau khi khởi động lại", "Still unhealthy after the restart"))
                res = "ok"
            except Refused as e: res = str(e); st["halted"] = True; self.db.run("UPDATE automations SET state=? WHERE id=?", (json.dumps(st), a["id"]))
            self.db.audit("automation", "container.restart", c["name"], a["name"], res); self.db.event("ok" if res == "ok" else "bad", "automation", L(f"Đã tự khởi động lại {c['name']}", f"Restarted {c['name']} automatically") if res == "ok" else L(f"Tự động hóa dừng lại: {c['name']}", f"Automation stopped: {c['name']}"), "" if res == "ok" else res, source=c["name"])
    # ---- timed jobs that must survive a restart of the dashboard
    def do_due(self):
        now = int(time.time())
        for p in self.db.q("SELECT * FROM router_pauses WHERE active=1 AND until<=?", (now,)):
            if self.fail[f"rp{p['id']}"] and now % 30 > 1: continue
            try: self.src.router().resume(p["ref"]); self.db.run("UPDATE router_pauses SET active=0 WHERE id=?", (p["id"],)); self.db.event("ok", "router", L("Đã mở lại Internet cho thiết bị", "Internet is back on for the device"), p["mac"], source="router"); self.devices_out()
            except routers.RouterError: self.fail[f"rp{p['id']}"] += 1
        for j in self.db.q("SELECT * FROM power_jobs WHERE state='waiting' AND at<=?", (now,)):
            if now - j["at"] > 60: self.db.run("UPDATE power_jobs SET state='missed' WHERE id=?", (j["id"],)); continue
            if self.db.run("UPDATE power_jobs SET state='running' WHERE id=? AND state='waiting'", (j["id"],))[0] != 1: continue
            self.db.flush()
            try: self.helper.call("power", verb=j["verb"], exec_id=os.urandom(12).hex()); self.db.run("UPDATE power_jobs SET state='done' WHERE id=?", (j["id"],)); self.db.audit(j["actor"], "power." + j["verb"], "host", result="ok")
            except Refused as e: self.db.run("UPDATE power_jobs SET state='failed' WHERE id=?", (j["id"],)); self.db.audit(j["actor"], "power." + j["verb"], "host", result=str(e))
    def make_backup(self):
        """Copy, then prove that the copy can be opened."""
        t = int(time.time()); path = None
        try: path = backup.create(self.cfg, self.db, os.path.join(os.path.dirname(self.cfg.helper_socket), "policy.json")); v = backup.verify(path); size = os.path.getsize(path); ok, note = 1, L(f"{v['events']} sự kiện, {v['users']} tài khoản", f"{v['events']} events, {v['users']} accounts"); backup.rotate(self.cfg)
        except (backup.BackupError, OSError) as e: ok, size, note = 0, 0, str(e)
        self.db.run("INSERT INTO backups(t,path,bytes,ok,verified,note) VALUES(?,?,?,?,?,?)", (t, os.path.basename(path) if path else "", size, ok, t if ok else None, note)); self.db.event("ok" if ok else "bad", "backup", L("Đã backup NoosHome và kiểm tra bản sao", "NoosHome backup made and checked") if ok else L("Backup NoosHome lỗi", "NoosHome backup failed"), note, source="nooshome"); return bool(ok)
    def upkeep(self):
        self.db.flush(); self.db.rollup(); now = int(time.time()); r = self.fail; r["upkeep"] += 1
        if r["upkeep"] % 60 == 1: self.db.prune(max_mb=self.cfg["db_max_mb"])
        b = self.cfg["backup"]; last = self.db.one("SELECT * FROM backups WHERE ok=1 ORDER BY t DESC LIMIT 1")
        if b["enabled"] and not self.src.demo and time.gmtime(now + 7 * 3600).tm_hour == b["hour"] and (not last or now - last["t"] > 7200) and (not (x := self.db.one("SELECT max(t) t FROM backups")) or now - (x["t"] or 0) > 1200): self.make_backup()
        if b["enabled"] and not self.src.demo: self.alerts.observe("backup_late", "NoosHome", now - (last["t"] if last else self.db.kv("installed", now)) > 30 * 3600, "")
        watch = []
        for w in self.cfg["backup_watch"]:
            f = sorted(((os.path.getmtime(p), os.path.getsize(p)) for p in glob.glob(os.path.expanduser(w["path"]), recursive=True) if os.path.isfile(p)), reverse=True); good = next((x for x in f if x[1] >= w.get("min_bytes", 1)), None); late = not good or now - good[0] > w.get("max_age_h", 48) * 3600
            watch.append({"name": w["name"], "last": int(good[0]) if good else None, "bytes": good[1] if good else None, "late": late, "files": len(f)}); self.alerts.observe("backup_late", w["name"], late, "")
        disk = shutil.disk_usage(self.cfg.dir); self.put("meta", {"started": self.started, "db_bytes": self.db.size(), "series": len(self.db.ids), "backups": self.db.q("SELECT * FROM backups ORDER BY t DESC LIMIT 10"), "watch": watch, "free": disk.free, "power": self.db.q("SELECT * FROM power_jobs WHERE state='waiting'")}, step=60)
        self.alerts.late()
        if not self.src.demo: self.notifier.flush()
        self.incidents_changed()
