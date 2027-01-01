"""SQLite storage: migrations, batched samples, roll-ups, retention and range queries."""
import collections, json, os, sqlite3, threading, time
from .i18n import L

MIGRATIONS = [
"""
CREATE TABLE series(id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, step INTEGER NOT NULL);
CREATE TABLE raw(k INTEGER, t INTEGER, v REAL, PRIMARY KEY(k,t)) WITHOUT ROWID;
CREATE TABLE roll_1m(k INTEGER, t INTEGER, lo REAL, hi REAL, av REAL, n INTEGER, want INTEGER, PRIMARY KEY(k,t)) WITHOUT ROWID;
CREATE TABLE roll_1h(k INTEGER, t INTEGER, lo REAL, hi REAL, av REAL, n INTEGER, want INTEGER, PRIMARY KEY(k,t)) WITHOUT ROWID;
CREATE TABLE procs(t INTEGER PRIMARY KEY, body TEXT NOT NULL);
CREATE TABLE events(id INTEGER PRIMARY KEY, t INTEGER, level TEXT, kind TEXT, title TEXT, detail TEXT, source TEXT, ref TEXT);
CREATE INDEX events_t ON events(t);
CREATE TABLE kv(k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE users(id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL COLLATE NOCASE, role TEXT NOT NULL, pw TEXT NOT NULL, created INTEGER, disabled INTEGER DEFAULT 0);
CREATE TABLE grants(user_id INTEGER REFERENCES users(id) ON DELETE CASCADE, resource TEXT, PRIMARY KEY(user_id,resource));
CREATE TABLE sessions(token TEXT PRIMARY KEY, user_id INTEGER REFERENCES users(id) ON DELETE CASCADE, csrf TEXT, created INTEGER, seen INTEGER, expires INTEGER, agent TEXT, ip TEXT);
CREATE TABLE audit(id INTEGER PRIMARY KEY, t INTEGER, actor TEXT, action TEXT, resource TEXT, change TEXT, result TEXT, undo TEXT);
""",
"""
CREATE TABLE plans(id TEXT PRIMARY KEY, t INTEGER, expires INTEGER, user_id INTEGER, actor TEXT, kind TEXT, target TEXT, verb TEXT, args TEXT, expect TEXT, status TEXT, result TEXT, done INTEGER);
CREATE TABLE services(id INTEGER PRIMARY KEY, name TEXT NOT NULL, type TEXT NOT NULL, target TEXT NOT NULL, host TEXT DEFAULT '', container TEXT DEFAULT '', depends TEXT DEFAULT '[]', enabled INTEGER DEFAULT 1, created INTEGER);
CREATE TABLE outages(id INTEGER PRIMARY KEY, subject TEXT, start INTEGER, end INTEGER, reason TEXT);
CREATE INDEX outages_s ON outages(subject,start);
""",
"""
CREATE TABLE devices(id INTEGER PRIMARY KEY, mac TEXT UNIQUE, name TEXT DEFAULT '', grp TEXT DEFAULT '', known INTEGER DEFAULT 0, manual INTEGER DEFAULT 0, hostname TEXT DEFAULT '', link TEXT DEFAULT '', ssid TEXT DEFAULT '', signal INTEGER, first INTEGER, last INTEGER, source TEXT, note TEXT DEFAULT '');
CREATE TABLE sightings(device_id INTEGER REFERENCES devices(id) ON DELETE CASCADE, ip TEXT, source TEXT, first INTEGER, last INTEGER, PRIMARY KEY(device_id,ip,source));
CREATE TABLE diagnoses(id INTEGER PRIMARY KEY, t INTEGER, input TEXT, steps TEXT);
""",
"""
CREATE TABLE incidents(id INTEGER PRIMARY KEY, rule TEXT, target TEXT, title TEXT, state TEXT, start INTEGER, fired INTEGER, acked INTEGER, ended INTEGER, value TEXT, evidence TEXT);
CREATE INDEX incidents_s ON incidents(state,start);
CREATE TABLE rules(id TEXT PRIMARY KEY, body TEXT NOT NULL);
CREATE TABLE silences(id INTEGER PRIMARY KEY, rule TEXT, target TEXT, start INTEGER, end INTEGER, reason TEXT, actor TEXT);
CREATE TABLE outbox(id INTEGER PRIMARY KEY, t INTEGER, channel TEXT, body TEXT, tries INTEGER DEFAULT 0, next INTEGER);
CREATE TABLE backups(id INTEGER PRIMARY KEY, t INTEGER, path TEXT, bytes INTEGER, ok INTEGER, verified INTEGER, note TEXT);
""",
"""
CREATE TABLE agents(id TEXT PRIMARY KEY, name TEXT, os TEXT, key TEXT, created INTEGER, seen INTEGER, revoked INTEGER DEFAULT 0, info TEXT DEFAULT '{}');
CREATE TABLE pairings(code TEXT PRIMARY KEY, name TEXT, expires INTEGER, used INTEGER DEFAULT 0);
CREATE TABLE automations(id INTEGER PRIMARY KEY, name TEXT, container TEXT, failures INTEGER DEFAULT 3, mode TEXT DEFAULT 'suggest', cooldown INTEGER DEFAULT 1800, state TEXT DEFAULT '{}');
CREATE TABLE router_pauses(id INTEGER PRIMARY KEY, mac TEXT, until INTEGER, actor TEXT, ref TEXT, active INTEGER DEFAULT 1);
CREATE TABLE power_jobs(id INTEGER PRIMARY KEY, verb TEXT, at INTEGER, actor TEXT, state TEXT);
""",
"""
CREATE TABLE usage(t INTEGER, kind TEXT, name TEXT, rx INTEGER, tx INTEGER, PRIMARY KEY(kind,t,name)) WITHOUT ROWID;
""",
"""
CREATE TABLE ssh_hosts(id INTEGER PRIMARY KEY, name TEXT NOT NULL, user TEXT DEFAULT '', host TEXT NOT NULL, port INTEGER DEFAULT 22, created INTEGER);
""",
"""
CREATE TABLE llm(id INTEGER PRIMARY KEY, t INTEGER, who TEXT, model TEXT, folder TEXT, fresh INTEGER, cw INTEGER, cr INTEGER, out INTEGER);
CREATE INDEX llm_t ON llm(t);
CREATE TABLE llm_files(path TEXT PRIMARY KEY, pos INTEGER, ino INTEGER);
CREATE TABLE llm_day(day TEXT, who TEXT, n INTEGER, tin INTEGER, tout INTEGER, usd REAL, PRIMARY KEY(day,who));
""",
"""
ALTER TABLE services ADD COLUMN keyword TEXT DEFAULT '';
ALTER TABLE services ADD COLUMN shown INTEGER DEFAULT 0;
""",
"""
CREATE TABLE maintenance(id INTEGER PRIMARY KEY, name TEXT, rule TEXT, days TEXT, start INTEGER, minutes INTEGER, actor TEXT, created INTEGER);
ALTER TABLE incidents ADD COLUMN told INTEGER DEFAULT 1;
""",
]
DAY = 86400
RANGES = {"15m": (900, 5), "1h": (3600, 15), "24h": (DAY, 300), "7d": (7 * DAY, 1800), "30d": (30 * DAY, 7200)}

def migrate(con, upto=None):
    have = con.execute("PRAGMA user_version").fetchone()[0]
    if have > len(MIGRATIONS): raise RuntimeError(f"Database version {have} is newer than this program")
    for i, sql in enumerate(MIGRATIONS[have:upto], have + 1):
        con.executescript(f"BEGIN; {sql}; PRAGMA user_version={i}; COMMIT;")

class Store:
    def __init__(self, path):
        self.path = path; self.lock = threading.RLock()
        new = not os.path.exists(path)
        self.con = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        os.chmod(path, 0o600)
        if new: self.con.execute("PRAGMA auto_vacuum=INCREMENTAL")
        self.con.executescript("PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL; PRAGMA foreign_keys=ON; PRAGMA cache_size=-4000; PRAGMA journal_size_limit=8000000;")
        migrate(self.con); self.con.row_factory = sqlite3.Row
        self.ids = {r["name"]: (r["id"], r["step"]) for r in self.con.execute("SELECT * FROM series")}
        self.buf = collections.defaultdict(list)      # series id -> [(t, v)] not on disk yet
    def q(self, sql, args=()):
        with self.lock: return [dict(r) for r in self.con.execute(sql, args).fetchall()]
    def one(self, sql, args=()):
        r = self.q(sql, args); return r[0] if r else None
    def run(self, sql, args=()):
        """Returns (rows changed, last row id)."""
        with self.lock: c = self.con.execute(sql, args); return c.rowcount, c.lastrowid
    def kv(self, k, default=None):
        r = self.one("SELECT v FROM kv WHERE k=?", (k,)); return json.loads(r["v"]) if r else default
    def set_kv(self, k, v): self.run("INSERT INTO kv VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (k, json.dumps(v)))
    # ---- events and audit
    def event(self, level, kind, title, detail="", source="", ref="", t=None):
        return self.run("INSERT INTO events(t,level,kind,title,detail,source,ref) VALUES(?,?,?,?,?,?,?)", (int(t or time.time()), level, kind, title[:600], detail[:4000], source, ref))[1]
    def audit(self, actor, action, resource, change="", result="", undo=""):
        self.run("INSERT INTO audit(t,actor,action,resource,change,result,undo) VALUES(?,?,?,?,?,?,?)", (int(time.time()), actor, action, resource, change[:4000], result[:2000], undo[:1000]))
    # ---- samples
    def sid(self, name, step):
        if name not in self.ids:
            with self.lock:
                self.con.execute("INSERT OR IGNORE INTO series(name,step) VALUES(?,?)", (name, step))
                self.ids[name] = (self.con.execute("SELECT id FROM series WHERE name=?", (name,)).fetchone()[0], step)
        elif self.ids[name][1] != step:
            with self.lock: self.con.execute("UPDATE series SET step=? WHERE name=?", (step, name)); self.ids[name] = (self.ids[name][0], step)
        return self.ids[name][0]
    def add(self, t, values, step):
        """Missing values are simply not stored: a gap stays a gap, it never becomes zero."""
        with self.lock:
            for name, v in values.items():
                if v is not None: self.buf[self.sid(name, step)].append((int(t), float(v)))
    def flush(self):
        with self.lock:
            rows = [(k, t, v) for k, l in self.buf.items() for t, v in l]; self.buf.clear()
            if not rows: return 0
            self.con.execute("BEGIN"); self.con.executemany("INSERT OR REPLACE INTO raw VALUES(?,?,?)", rows); self.con.execute("COMMIT"); return len(rows)
    def rollup(self, now=None):
        """Finish every whole minute and hour not summarised yet. Runs again safely after a restart."""
        now = int(now or time.time())
        with self.lock:
            self.con.execute("BEGIN")
            for table, size, src in (("roll_1m", 60, "raw"), ("roll_1h", 3600, "roll_1m")):
                end = now // size * size - (60 if size == 3600 and now % 3600 < 60 else 0)
                end = end // size * size; start = self.kv("rolled_" + table)
                if start is None:
                    a = self.con.execute(f"SELECT min(t) FROM {src}").fetchone()[0]
                    if a is None: continue
                    start = a // size * size
                if start >= end: continue
                agg = "min(v),max(v),avg(v),count(*)" if src == "raw" else "min(lo),max(hi),sum(av*x.n)/sum(x.n),sum(x.n)"
                self.con.execute(f"INSERT OR REPLACE INTO {table} SELECT x.k, x.t/{size}*{size}, {agg}, {size}/s.step FROM {src} x JOIN series s ON s.id=x.k WHERE x.t>=? AND x.t<? GROUP BY x.k, x.t/{size}", (start, end))
                self.set_kv("rolled_" + table, end)
            self.con.execute("COMMIT")
    def prune(self, now=None, max_mb=400):
        now = int(now or time.time())
        with self.lock:
            for table, keep in (("raw", DAY), ("roll_1m", 7 * DAY), ("roll_1h", 30 * DAY)):
                self.con.execute(f"DELETE FROM {table} WHERE k IN (SELECT id FROM series) AND t<?", (now - keep,))
            for sql, keep in (("DELETE FROM procs WHERE t<?", DAY), ("DELETE FROM events WHERE t<?", 90 * DAY), ("DELETE FROM audit WHERE t<?", 365 * DAY), ("DELETE FROM plans WHERE t<?", 30 * DAY),
                              ("DELETE FROM incidents WHERE ended<?", 90 * DAY), ("DELETE FROM outages WHERE end<?", 90 * DAY), ("DELETE FROM diagnoses WHERE t<?", 30 * DAY), ("DELETE FROM sessions WHERE expires<?", 0),
                              ("DELETE FROM usage WHERE kind IN ('app','ct') AND t<?", 90 * DAY), ("DELETE FROM usage WHERE t<?", 400 * DAY)):
                self.con.execute(sql, (now - keep,))
            if self.size() > max_mb * 1_000_000:      # hard ceiling: detailed samples go first
                self.con.execute("DELETE FROM raw WHERE t<?", (now - 6 * 3600,)); self.con.execute("DELETE FROM procs WHERE t<?", (now - 6 * 3600,))
                self.event("warn", "storage", L("Dữ liệu vượt giới hạn, đã bỏ bớt mẫu chi tiết cũ hơn 6 giờ", "Storage limit reached, detailed samples older than 6 hours were dropped"), source="nooshome")
            self.con.execute("PRAGMA incremental_vacuum(2000)"); self.con.execute("PRAGMA wal_checkpoint(PASSIVE)")
    def size(self):
        with self.lock: return self.con.execute("PRAGMA page_count").fetchone()[0] * self.con.execute("PRAGMA page_size").fetchone()[0]
    def range(self, names, start, end, step):
        """Buckets [t, avg, min, max, n, expected]. Buckets without samples are null, so charts show a break."""
        out = {}; now = time.time()
        for name in names:
            if name not in self.ids: out[name] = {"step": step, "rows": []}; continue
            k, own = self.ids[name]; w = max(step, own); w = (w + own - 1) // own * own; b = {}
            def put(t, lo, hi, total, n):
                o = b.get(t); b[t] = [min(o[0], lo), max(o[1], hi), o[2] + total, o[3] + n] if o else [lo, hi, total, n]
            table = "raw" if end - start <= 6 * 3600 and start >= now - DAY else "roll_1m" if start >= now - 7 * DAY - 60 else "roll_1h"
            with self.lock:
                if table == "raw":
                    for r in self.con.execute("SELECT t/?*? a,min(v),max(v),sum(v),count(*) FROM raw WHERE k=? AND t>=? AND t<? GROUP BY a", (w, w, k, start, end)): put(*r)
                else:
                    size = 60 if table == "roll_1m" else 3600; w = max(w, size)
                    for r in self.con.execute(f"SELECT t/?*? a,min(lo),max(hi),sum(av*n),sum(n) FROM {table} WHERE k=? AND t>=? AND t<? GROUP BY a", (w, w, k, start, end)): put(*r)
                    done = self.kv("rolled_" + table) or start         # newest part has no roll-up yet
                    for r in self.con.execute("SELECT t/?*? a,min(v),max(v),sum(v),count(*) FROM raw WHERE k=? AND t>=? AND t<? GROUP BY a", (w, w, k, max(start, done), end)): put(*r)
                for t, v in self.buf.get(k, ()):
                    if start <= t < end: put(t // w * w, v, v, v, 1)
            want = max(1, w // own); rows = []; last = int(min(end, now)) // w * w
            if b:
                for t in range(int(start) // w * w, last + 1, w):
                    o = b.get(t); rows.append([t, round(o[2] / o[3], 3), round(o[0], 3), round(o[1], 3), o[3], want] if o else [t, None, None, None, 0, want])
                if rows and rows[-1][1] is None: rows.pop()        # the bucket being filled right now
            out[name] = {"step": w, "rows": rows}
        return out
    def uptime(self, name, seconds, now=None):
        """Share of checks that were answered, in percent. Time without checks (machine off) is left out, not counted as down."""
        now = int(now or time.time()); rows = [r for r in self.range([name], now - seconds, now + 1, max(60, seconds // 100))[name]["rows"] if r[4]]
        n = sum(r[4] for r in rows); return round(100 * sum(r[1] * r[4] for r in rows) / n, 2) if n else None
    def procs_at(self, t):
        r = self.one("SELECT t,body FROM procs WHERE t<=? AND t>? ORDER BY t DESC LIMIT 1", (int(t) + 30, int(t) - 180)); return {"t": r["t"], **json.loads(r["body"])} if r else None
    def close(self):
        with self.lock: self.flush(); self.con.close()
