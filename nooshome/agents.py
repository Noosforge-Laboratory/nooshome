"""Other machines. The agent checks our certificate fingerprint; we check a per-agent signature on every message."""
import hashlib, hmac, json, os, re, secrets, ssl, subprocess, threading, time
from .auth import digest
from .i18n import L
class AgentError(Exception): pass
METRICS = {"cpu": (0, 100), "ram.available": (0, 1 << 50), "ram.total": (0, 1 << 50), "disk.pct": (0, 100), "net.rx": (0, 1 << 40), "net.tx": (0, 1 << 40)}
def make_cert(directory, name, addresses, days=825):
    """Self-signed certificate made with the openssl command."""
    crt, key = os.path.join(directory, name + ".crt"), os.path.join(directory, name + ".key"); san = ",".join(("IP:" if re.fullmatch(r"[\d.]+|[0-9a-f:]+", a) else "DNS:") + a for a in addresses)
    old = os.umask(0o077)
    try: subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes", "-days", str(days), "-subj", "/CN=NoosHome", "-addext", "subjectAltName=" + san, "-keyout", key, "-out", crt], check=True, capture_output=True, timeout=30)
    finally: os.umask(old)
    return crt, key
def fingerprint(crt):
    with open(crt) as f: return hashlib.sha256(ssl.PEM_cert_to_DER_cert(f.read())).hexdigest()
def sign(key, t, nonce, body): return hmac.new(key.encode(), f"{t}\n{nonce}\n".encode() + body, hashlib.sha256).hexdigest()
class Agents:
    def __init__(self, db): self.db, self.nonces, self.lock, self.fails = db, {}, threading.Lock(), []
    def pairing(self, name, address, fp):
        code = secrets.token_hex(8); self.db.run("DELETE FROM pairings WHERE expires<?", (int(time.time()),)); self.db.run("INSERT INTO pairings VALUES(?,?,?,0)", (digest(code), name.strip()[:40] or "agent", int(time.time()) + 600)); return f"nh1|{address}|{code}|{fp}"
    def pair(self, code, osname):
        now = int(time.time())
        with self.lock:
            self.fails = [t for t in self.fails if t > now - 600]
            if len(self.fails) >= 10: raise AgentError("locked")
            n, _ = self.db.run("UPDATE pairings SET used=1 WHERE code=? AND used=0 AND expires>?", (digest(str(code)), now))       # one winner, even with two tries at once
            if n != 1: self.fails.append(now); raise AgentError(L("Mã ghép nối sai, đã dùng hoặc hết hạn", "The pairing code is wrong, used or expired"))
        p = self.db.one("SELECT name FROM pairings WHERE code=?", (digest(str(code)),)); i, key = secrets.token_hex(6), secrets.token_urlsafe(32)
        self.db.run("INSERT INTO agents(id,name,os,key,created,seen) VALUES(?,?,?,?,?,?)", (i, p["name"], str(osname)[:20], key, now, now)); self.db.event("info", "agent", L(f"Đã ghép nối máy {p['name']}", f"Paired machine {p['name']}"), source=i); return {"id": i, "key": key}
    def push(self, aid, t, nonce, mac, body):
        a = self.db.one("SELECT * FROM agents WHERE id=?", (str(aid),))
        if not a or not hmac.compare_digest(sign(a["key"], t, nonce, body), str(mac)): raise AgentError("signature")
        if a["revoked"]: raise AgentError("revoked")
        now = int(time.time())
        if not re.fullmatch(r"\d{1,12}", str(t)) or abs(now - int(t)) > 120: raise AgentError("clock")
        with self.lock:
            self.nonces = {k: v for k, v in self.nonces.items() if v > now - 300}
            if (aid, nonce) in self.nonces: raise AgentError("replay")
            self.nonces[(aid, nonce)] = now
        d = json.loads(body); values = {}
        for k, v in (d.get("metrics") or {}).items():
            if k in METRICS and isinstance(v, (int, float)) and METRICS[k][0] <= v <= METRICS[k][1]: values[k] = v
        info = {k: str((d.get("info") or {}).get(k, ""))[:80] for k in ("hostname", "os", "uptime")}; info["last"] = values
        if a["seen"] and now - a["seen"] > 180: self.db.event("ok", "agent", L(f"Máy {a['name']} kết nối lại", f"Machine {a['name']} is back"), source=aid)
        self.db.run("UPDATE agents SET seen=?, info=? WHERE id=?", (now, json.dumps(info), aid)); self.db.add(now, {f"agent.{aid}.{k}": v for k, v in values.items()}, 30); return sign(a["key"], str(now), nonce, b"ok"), now
    def list(self): return [{"id": a["id"], "name": a["name"], "os": a["os"], "created": a["created"], "seen": a["seen"], "revoked": bool(a["revoked"]), "info": json.loads(a["info"])} for a in self.db.q("SELECT * FROM agents ORDER BY revoked, name")]
    def revoke(self, aid): return self.db.run("UPDATE agents SET revoked=1 WHERE id=? AND revoked=0", (aid,))[0] == 1
