"""Optional outgoing messages. Off by default, small text, short queue, limited retries."""
import http.client, json, os, time, urllib.parse
from .i18n import pick
class Notifier:
    def __init__(self, cfg, db): self.cfg, self.db = cfg, db
    def push(self, kind, inc):
        n = self.cfg["notify"]; who = inc["target"] or ""
        if any(who == m or who.startswith(m + " ") for m in n["mute"]): return   # still on the Incidents page
        text = ("[OK] " if kind == "resolved" else "[!] ") + pick(inc["title"]) + (f" ({who})" if who else "") + (f": {pick(inc['value'])}" if kind != "resolved" and inc.get("value") else "")
        for ch in ("telegram", "webhook"):
            if n[ch]["enabled"]: self.db.run("INSERT INTO outbox(t,channel,body,next) VALUES(?,?,?,0)", (int(time.time()), ch, text[:300]))
        self.db.run("DELETE FROM outbox WHERE id NOT IN (SELECT id FROM outbox ORDER BY id DESC LIMIT 100)")
    def flush(self):
        now = int(time.time())
        for m in self.db.q("SELECT * FROM outbox WHERE next<=? ORDER BY id LIMIT 5", (now,)):
            try: self._send(m["channel"], m["body"]); self.db.run("DELETE FROM outbox WHERE id=?", (m["id"],))
            except (OSError, ValueError, http.client.HTTPException):
                if m["tries"] >= 8: self.db.run("DELETE FROM outbox WHERE id=?", (m["id"],)); self.db.event("warn", "notify", f"{m['channel']}: ✕", source="nooshome")
                else: self.db.run("UPDATE outbox SET tries=tries+1, next=? WHERE id=?", (now + 30 * 2 ** m["tries"], m["id"]))
    def _token(self):
        f = self.cfg["notify"]["telegram"].get("token_file")
        if not f: return self.cfg.secret("telegram_token")
        with open(os.path.expanduser(f)) as h: return h.read().strip()
    def _send(self, ch, text):
        if ch == "telegram": url, body = f"https://api.telegram.org/bot{self._token()}/sendMessage", {"chat_id": self.cfg["notify"]["telegram"]["chat"], "text": text}
        else: url, body = self.cfg["notify"]["webhook"]["url"], {"source": "nooshome", "text": text}
        u = urllib.parse.urlsplit(url); c = (http.client.HTTPSConnection if u.scheme == "https" else http.client.HTTPConnection)(u.hostname, u.port, timeout=8)
        try:
            c.request("POST", u.path or "/", json.dumps(body), {"Content-Type": "application/json"})
            if c.getresponse().status >= 300: raise ValueError("refused")
        finally: c.close()
