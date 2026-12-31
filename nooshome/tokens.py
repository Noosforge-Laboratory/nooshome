"""How many Claude tokens this machine uses: Claude Code's own log files, plus the bots named in the settings.
Only the counters, the model, the folder and the time are kept. The text of a conversation is never stored or shown."""
import datetime, glob, hashlib, json, os, sqlite3, time, urllib.error, urllib.request

SPANS = {"7d": 7, "30d": 30, "90d": 90}
SUMS = "count(*) n, sum(fresh) fresh, sum(cw) cw, sum(cr) cr, sum(out) out"
ZERO = {"n": 0, "fresh": 0, "cw": 0, "cr": 0, "out": 0}
CODE = "Claude Code"
def key(who, s): return int.from_bytes(hashlib.blake2b(f"{who}\0{s}".encode(), digest_size=8).digest(), "big", signed=True)
def count(v): return v if isinstance(v, int) and not isinstance(v, bool) and 0 <= v < 1 << 50 else 0
def stamp(s):
    if isinstance(s, (int, float)): return int(s)
    return int(datetime.datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp())
def claude_code(line, pos):
    """One line of a Claude Code log -> a row, or None. The same reply is written several times while it grows, always with the same id."""
    if b'"usage"' not in line or b'"assistant"' not in line: return None
    d = json.loads(line); m = d.get("message")
    if d.get("type") != "assistant" or not isinstance(m, dict) or not isinstance(m.get("usage"), dict) or not m.get("id") or str(m.get("model", "<")).startswith("<"): return None
    u = m["usage"]; return key(CODE, m["id"]), stamp(d["timestamp"]), CODE, str(m["model"])[:80], str(d.get("cwd") or "")[:300], count(u.get("input_tokens")), count(u.get("cache_creation_input_tokens")), count(u.get("cache_read_input_tokens")), count(u.get("output_tokens"))
def plain(name):
    """A bot that writes one JSON object per call: {"t", "model", "input", "cache_write", "cache_read", "output"}."""
    def f(line, pos):
        d = json.loads(line); return key(name, f"{pos} {d['t']}"), stamp(d["t"]), name, str(d.get("model") or "")[:80], "", *(count(d.get(k)) for k in ("input", "cache_write", "cache_read", "output"))
    return f

class Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a): return None               # the key is only for the address in the settings
def plan(p):
    """Ask a gateway how many tokens are left. The key is read from its own file each time and is never stored or shown."""
    if not p["url"].startswith(("https://", "http://127.0.0.1:")): raise ValueError("https only")
    with open(os.path.expanduser(p["key_file"])) as f: k = f.read().strip()
    with urllib.request.build_opener(Stay).open(urllib.request.Request(p["url"], headers={"Authorization": "Bearer " + k, "User-Agent": "NoosHome"}), timeout=15) as r: d = json.loads(r.read(20000))
    total, left = d["tokens_total"], d["tokens_remaining"]
    if not all(isinstance(x, int) and not isinstance(x, bool) for x in (total, left)): raise ValueError("bad answer")
    try: ends = stamp(d["expires_at"])
    except (KeyError, ValueError, TypeError, AttributeError): ends = None
    return {"total": total, "left": left, "ends": ends}

class Tokens:
    def __init__(self, db, bots=(), folder=None, plans=()): self.plans, self.left, self.asked = plans, {}, 0; self.db, self.bots, self.folder = db, bots, folder or os.path.expanduser("~/.claude/projects"); self.errors = {}; self.ready = False
    def _file(self, path, parse):
        """Read what was added since last time. A last line that is still being written waits for the next round."""
        st = os.stat(path); old = self.db.one("SELECT * FROM llm_files WHERE path=?", (path,)); pos = old["pos"] if old and old["ino"] == st.st_ino and old["pos"] <= st.st_size else 0
        if old and pos == st.st_size: return
        rows = []
        with open(path, "rb") as f:
            f.seek(pos)
            for line in f:
                if not line.endswith(b"\n"): break
                try: r = parse(line, pos)
                except (ValueError, KeyError, TypeError, AttributeError, OverflowError): r = None
                if r: rows.append(r)
                pos += len(line)
        with self.db.lock:
            c = self.db.con; c.execute("BEGIN")
            try:
                c.executemany("INSERT INTO llm(id,t,who,model,folder,fresh,cw,cr,out) VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET fresh=max(fresh,excluded.fresh),cw=max(cw,excluded.cw),cr=max(cr,excluded.cr),out=max(out,excluded.out)", rows)
                c.execute("INSERT INTO llm_files VALUES(?,?,?) ON CONFLICT(path) DO UPDATE SET pos=excluded.pos,ino=excluded.ino", (path, pos, st.st_ino)); c.execute("COMMIT")
            except BaseException: c.execute("ROLLBACK"); raise
    def _daily(self, name, path):
        """A bot that already keeps daily totals in its own database: llm_use(day, requests, usd, tokens_in, tokens_out). Opened read-only."""
        con = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=3)
        try: rows = con.execute("SELECT day,requests,tokens_in,tokens_out,usd FROM llm_use").fetchall()
        finally: con.close()
        for d, n, i, o, usd in rows: self.db.run("INSERT OR REPLACE INTO llm_day VALUES(?,?,?,?,?,?)", (d, name, n, i, o, usd))
    def collect(self, stop=lambda: False):
        for p in glob.glob(os.path.join(self.folder, "**", "*.jsonl"), recursive=True):
            if stop(): return
            try: self._file(p, claude_code)
            except OSError: pass                              # cleaned up while we were looking
        for b in self.bots:
            k = b.get("tokens")
            if not k: continue
            name, path = b["name"], os.path.expanduser(k["path"])
            try:
                if k["type"] == "sqlite": self._daily(name, path)
                elif os.path.exists(path): self._file(path, plain(name))
                self.errors.pop(name, None)
            except (OSError, sqlite3.Error) as e: self.errors[name] = type(e).__name__
        self.db.run("DELETE FROM llm WHERE t<?", (int(time.time()) - 400 * 86400,)); self.ready = True
    def ask_plans(self):
        """Every 10 minutes. A failed question keeps the last answer and its time."""
        if time.monotonic() - self.asked < 600 and self.asked: return
        self.asked = time.monotonic()
        for p in self.plans:
            old = self.left.get(p["name"], {})
            try: new = {**plan(p), "t": int(time.time()), "error": None}
            except (OSError, ValueError, KeyError, TypeError) as e: new = {**old, "error": f"HTTP {e.code}" if isinstance(e, urllib.error.HTTPError) else type(e).__name__}
            self.left[p["name"]] = {"name": p["name"], "used_by": p.get("used_by", []), **new}
    # ---- reading
    def today(self):
        d = time.strftime("%Y-%m-%d"); t = int(time.mktime(time.strptime(d, "%Y-%m-%d"))); out = {r.pop("who"): r for r in self.db.q(f"SELECT who,{SUMS} FROM llm WHERE t>=? GROUP BY who", (t,))}
        for r in self.db.q("SELECT * FROM llm_day WHERE day=?", (d,)): out[r["who"]] = {**ZERO, "n": r["n"], "fresh": r["tin"], "out": r["tout"], "usd": r["usd"]}
        return out
    def report(self, span):
        n = SPANS[span]; first = datetime.date.today() - datetime.timedelta(n - 1); a = first.isoformat(); t = int(time.mktime(first.timetuple()))
        days = {(first + datetime.timedelta(i)).isoformat(): dict(ZERO) for i in range(n)}; who = {r["who"]: r for r in self.db.q(f"SELECT who,{SUMS} FROM llm WHERE t>=? GROUP BY who", (t,))}
        def add(x, r):
            for k in ZERO: x[k] += r[k]
        for r in self.db.q(f"SELECT date(t,'unixepoch','localtime') day,{SUMS} FROM llm WHERE t>=? GROUP BY day", (t,)):
            if r["day"] in days: add(days[r["day"]], r)
        for r in self.db.q("SELECT * FROM llm_day WHERE day>=?", (a,)):
            x = {"n": r["n"], "fresh": r["tin"], "cw": 0, "cr": 0, "out": r["tout"]}; w = who.setdefault(r["who"], {"who": r["who"], **ZERO, "usd": 0, "mixed": True}); add(w, x); w["usd"] = w.get("usd", 0) + r["usd"]
            if r["day"] in days: add(days[r["day"]], x)
        total = dict(ZERO)
        for w in who.values(): add(total, w)
        since = self.db.one("SELECT min(t) t FROM llm")["t"]; top = lambda c: self.db.q(f"SELECT {c} name,{SUMS} FROM llm WHERE t>=? AND {c}<>'' GROUP BY {c} ORDER BY sum(fresh)+sum(cw)+sum(out) DESC LIMIT 8", (t,))
        return {"span": span, "ready": self.ready, "since": since, "total": total, "days": [{"day": d, **x} for d, x in days.items()], "who": sorted(who.values(), key=lambda w: -(w["fresh"] + w["cw"] + w["out"])), "models": top("model"), "folders": top("folder"), "errors": self.errors}

def demo(db):
    """Made-up calls for the demo and the tests."""
    now = int(time.time())
    for i in range(40 * 6):
        who, model, folder = [(CODE, "claude-opus-5-6", "/home/demo/album"), (CODE, "claude-sonnet-5-6", "/home/demo/guide"), ("Demo family bot", "claude-haiku-5-5", "")][i % 3]; k = 3000 + (i * 7919) % 9000
        db.run("INSERT OR REPLACE INTO llm VALUES(?,?,?,?,?,?,?,?,?)", (key("demo", str(i)), now - i * 14400, who, model, folder, k * 3, k * 40, k * 900, k * 9))
