"""How much the network carried: hourly totals per card, program and container. Remote addresses are shown live and never stored."""
import json, re, threading, time
from . import host
HOUR, DAY, TZ = 3600, 86400, 7 * 3600
SPANS = {"24h": 24, "7d": 7, "30d": 30, "12m": 12}
LINE = re.compile(r"^(\S+)\s+\d+\s+\d+\s+(\S+)\s+(\S+)")

def split(a):
    ip, _, port = a.rpartition(":"); ip = ip.strip("[]").split("%")[0]
    return ip[7:] if ip.startswith("::ffff:") else ip, port
def parse_ss(text):
    """One entry per TCP connection with the bytes the kernel counted for it since it opened."""
    out = []
    for l in text.splitlines():
        m = LINE.match(l)
        if not m or m[1] in ("LISTEN", "TIME-WAIT", "UNCONN"): continue
        (ip, port), (peer, pport) = split(m[2]), split(m[3]); u = re.search(r'users:\(\("([^"]+)",pid=(\d+)', l); n = lambda k: int(x[1]) if (x := re.search(rf"\b{k}:(\d+)", l)) else 0
        out.append({"key": f"{m[2]}|{m[3]}", "local": ip, "lport": port, "peer": peer, "port": int(pport) if pport.isdigit() else 0, "app": u[1] if u else "", "pid": int(u[2]) if u else None, "rx": n("bytes_received"), "tx": n("bytes_acked")})
    return out
METER = "/run/nooshome-meter/apps.json"
def meter():
    """Totals from the optional root service (deploy/measure-apps.sh), or None when it is not running."""
    try: m = json.loads(host.read(METER)); return m if abs(time.time() - m["t"]) < 12 else None
    except (ValueError, KeyError, TypeError): return None
def connections(): return parse_ss(host.run("ss", "-HtinpO")[1])

class Traffic:
    def __init__(self, db):
        self.db, self.lock, self.buf, self.base, self.flows, self.t, self.live, self.open, self.exact = db, threading.RLock(), {}, {}, None, 0, [], [], False
        if not db.one("SELECT 1 FROM usage LIMIT 1"): self.backfill()
    def backfill(self):
        """Hours measured before this table existed, from the stored averages."""
        done = self.db.kv("rolled_roll_1h", 0)
        for table, cond in (("roll_1h", "x.t<?"), ("roll_1m", "x.t>=?")):
            for r in self.db.q(f"SELECT s.name, x.t/3600*3600 h, sum(x.av*x.n*s.step) v FROM {table} x JOIN series s ON s.id=x.k WHERE s.name LIKE 'if.%' AND {cond} GROUP BY s.name, h", (done,)):
                self.add("if", r["name"][3:-3], *((r["v"], 0) if r["name"].endswith(".rx") else (0, r["v"])), r["h"])
        self.flush()
    def add(self, kind, name, rx, tx, t):
        if rx or tx:
            with self.lock: b = self.buf.setdefault((int(t) // HOUR * HOUR, kind, name), [0, 0]); b[0] += rx; b[1] += tx
    def flush(self):
        with self.lock:
            rows = [(t, k, n, round(v[0]), round(v[1])) for (t, k, n), v in self.buf.items()]; self.buf = {}
            if rows:
                with self.db.lock: self.db.con.execute("BEGIN"); self.db.con.executemany("INSERT INTO usage VALUES(?,?,?,?,?) ON CONFLICT DO UPDATE SET rx=rx+excluded.rx, tx=tx+excluded.tx", rows); self.db.con.execute("COMMIT")
            if self.base: self.db.set_kv("traffic_base", {"t": int(time.time()), "base": self.base})      # saved with the totals, so nothing is counted twice
    # ---- counters that only grow (cards, containers, router)
    def restore(self, boot, now):
        """Bytes that passed while NoosHome was restarting still count, if the break was under an hour."""
        s = self.db.kv("traffic_base")
        if not s or now - s["t"] > HOUR: return
        if boot <= s["t"]: self.base = {k: {n: tuple(v) for n, v in d.items()} for k, d in s["base"].items()}
        elif now - boot < HOUR: self.base = {"if": {n: (0, 0) for n in s["base"].get("if", {})}}
    def count(self, kind, values, now, into=None):
        """values: key -> (name, rx, tx). A first reading only sets the baseline; a smaller one means the counter restarted at zero."""
        with self.lock:
            old = self.base.get(kind, {}); new = {}
            for k, (name, rx, tx) in values.items():
                if rx is None or tx is None: continue
                new[k] = (rx, tx); o = old.get(k)
                if o: self.add(into or kind, name, rx - o[0] if rx >= o[0] else rx, tx - o[1] if tx >= o[1] else tx, now)
            self.base[kind] = new
    # ---- programs
    def programs(self, conns, own, now, meter=None, boxes=()):
        """own: addresses of the real network cards. Loopback, Docker and VPN flows would be counted twice, so they are left out."""
        conns = [c for c in conns if c["local"] in own]; new = {}; apps = {}; rows = []; dt = now - self.t
        for c in conns:
            o = (self.flows or {}).get(c["key"]); rx, tx = c["rx"], c["tx"]; new[c["key"]] = (rx, tx); a = apps.setdefault(c["app"], [0, 0, 0]); a[2] += 1
            if self.flows is None: d = (0, 0)                          # opened before we looked: unknown when those bytes passed
            else: d = (rx - o[0], tx - o[1]) if o and rx >= o[0] and tx >= o[1] else (rx, tx)
            a[0] += d[0]; a[1] += d[1]; ok = self.flows is not None and dt > 0; rows.append({k: c[k] for k in ("app", "pid", "peer", "port", "rx", "tx")} | {"rx_rate": round(d[0] / dt) if ok else None, "tx_rate": round(d[1] / dt) if ok else None})
        self.exact = meter is not None
        if meter:                                                  # every socket was counted, so the per-connection numbers above are only shown
            label = lambda n: "container " + boxes.get(n[7:], n[7:]) if n.startswith("docker:") else n
            vals = {}; last = self.base.get("meter", {})
            for n, (rx, tx) in meter["apps"].items(): vals[f"{meter['run']}|{n}"] = (label(n), rx, tx)
            rows_ = {n: [0, 0, apps[n][2]] for n in apps if n}
            for k, (n, rx, tx) in vals.items():
                o = last.get(k) or ((0, 0) if self.flows is not None and any(x.startswith(meter["run"] + "|") for x in last) else (rx, tx)); r = rows_.setdefault(n, [0, 0, 0]); r[0] += rx - o[0]; r[1] += tx - o[1]
                with self.lock: self.base.setdefault("meter", {}).setdefault(k, o)
            self.count("meter", vals, now, "app"); apps = rows_
        else:
            for n, (rx, tx, _) in apps.items(): self.add("app", n, rx, tx, now)
        ready = self.flows is not None and dt > 0; self.live = sorted(({"name": n, "conns": v[2], "rx_rate": round(v[0] / dt) if ready else None, "tx_rate": round(v[1] / dt) if ready else None} for n, v in apps.items()), key=lambda x: -((x["rx_rate"] or 0) + (x["tx_rate"] or 0)))
        self.open = sorted(rows, key=lambda r: (-((r["rx_rate"] or 0) + (r["tx_rate"] or 0)), -(r["rx"] + r["tx"]))); self.flows, self.t = new, now
    # ---- reading
    def total(self, a, b, kind="if"):
        r = self.db.one("SELECT sum(rx) rx, sum(tx) tx, count(DISTINCT t) h FROM usage WHERE kind=? AND t>=? AND t<?", (kind, a, b)); return {"rx": r["rx"] or 0, "tx": r["tx"] or 0} if r["h"] else None
    def today(self, now):
        a = midnight(now)
        with self.lock: v = self.total(a, now + HOUR) or {"rx": 0, "tx": 0}; more = [b for (t, k, _), b in self.buf.items() if k == "if" and t >= a]
        return {"rx": v["rx"] + round(sum(b[0] for b in more)), "tx": v["tx"] + round(sum(b[1] for b in more))}
    def report(self, span, now=None):
        now = int(now or time.time()); self.flush(); today = midnight(now); edges = []
        if span == "24h": h = now // HOUR * HOUR; edges = [h - i * HOUR for i in range(23, -1, -1)] + [h + HOUR]
        elif span == "12m":
            y, m = time.gmtime(now + TZ)[:2]; edges = [month_start(y, m - i) for i in range(11, -2, -1)]
        else: edges = [today - i * DAY for i in range(SPANS[span] - 1, -1, -1)] + [today + DAY]
        a, b = edges[0], edges[-1]; rows = []; wan = []
        for kind, out in (("if", rows), ("wan", wan)):
            hours = self.db.q("SELECT t, sum(rx) rx, sum(tx) tx FROM usage WHERE kind=? AND t>=? AND t<? GROUP BY t ORDER BY t", (kind, a, b)); i = 0
            for lo, hi in zip(edges, edges[1:]):
                v = [0, 0, 0]
                while i < len(hours) and hours[i]["t"] < hi: v[0] += hours[i]["rx"]; v[1] += hours[i]["tx"]; v[2] += 1; i += 1
                out.append([lo, v[0], v[1], v[2]] if v[2] else [lo, None, None, 0])
        top = lambda kind: self.db.q("SELECT name, sum(rx) rx, sum(tx) tx FROM usage WHERE kind=? AND t>=? AND t<? GROUP BY name ORDER BY sum(rx+tx) DESC LIMIT 12", (kind, a, b))
        y, m = time.gmtime(now + TZ)[:2]; first = lambda k: self.db.one("SELECT min(t) t FROM usage WHERE kind=?", (k,))["t"]; start = today - 6 * DAY
        cells = {r["t"]: r["v"] for r in self.db.q("SELECT t, sum(rx+tx) v FROM usage WHERE kind='if' AND t>=? GROUP BY t", (start,))}
        return {"now": now, "span": span, "end": b, "exact": self.exact, "rows": rows, "wan": wan if any(r[3] for r in wan) else None, "all": self.total(a, b), "apps": top("app"), "apps_since": first("app"), "containers": top("ct"), "since": first("if"),
                "totals": {"today": self.total(today, b + DAY), "yesterday": self.total(today - DAY, today), "week": self.total(start, now + HOUR), "month": self.total(month_start(y, m), now + HOUR)},
                "heat": {"start": start, "cells": [cells.get(start + i * HOUR) for i in range(168)]}}
def midnight(t): return (int(t) + TZ) // DAY * DAY - TZ
def month_start(y, m):
    import calendar
    y, m = y + (m - 1) // 12, (m - 1) % 12 + 1; return calendar.timegm((y, m, 1, 0, 0, 0)) - TZ
