"""Optional outgoing messages. Off by default, small text, short queue, limited retries."""
import http.client, json, os, time, urllib.parse
from .i18n import L, pick
SERIOUS = {"disk_full", "disk_health", "internet_down", "gateway_down", "dns_down", "service_down", "bot_down", "oom"}      # sent in quiet hours too
TZ = 7 * 3600
def quiet_end(q, now):
    """The moment the quiet hours end, or 0 outside them. They may pass midnight."""
    if not q["enabled"] or q["from"] == q["to"]: return 0
    day = (now + TZ) // 86400 * 86400 - TZ; h = (now + TZ) % 86400 / 3600; a, b = q["from"], q["to"]
    return day + b * 3600 if (a <= h < b if a < b else h < b) else day + 86400 + b * 3600 if a > b and h >= a else 0
CHANNELS = ("telegram", "webhook", "ntfy", "discord")
def discord_url(v): u = urllib.parse.urlsplit(v); return u.scheme == "https" and u.netloc in ("discord.com", "discordapp.com") and u.path.startswith("/api/webhooks/")
class Notifier:
    def __init__(self, cfg, db): self.cfg, self.db = cfg, db
    def enabled(self): return [ch for ch in CHANNELS if self.cfg["notify"][ch]["enabled"]]
    def push(self, kind, inc):
        n = self.cfg["notify"]; who = inc["target"] or ""
        if any(who == m or who.startswith(m + " ") for m in n["mute"]): return   # still on the Incidents page
        text = ("[OK] " if kind == "resolved" else "[!] ") + pick(inc["title"]) + (f" ({who})" if who else "") + (f": {pick(inc['value'])}" if kind != "resolved" and inc.get("value") else "")
        now = int(time.time()); later = 0 if inc.get("rule") in SERIOUS else quiet_end(n["quiet"], now)
        if kind == "resolved":                                       # it began and ended while the message was still waiting: nothing to wake up for
            first = "[!]" + text[4:][:280]
            if self.db.run("DELETE FROM outbox WHERE next>? AND tries=0 AND substr(body,1,?)=?", (now, len(first), first))[0]: return
        for ch in self.enabled(): self.db.run("INSERT INTO outbox(t,channel,body,next) VALUES(?,?,?,?)", (now, ch, text[:300], later))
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
    def test(self):
        """Send one message to every channel that is on, now. The reason never contains the address: it may hold a secret."""
        out = {}
        for ch in self.enabled():
            try: self._send(ch, pick(L("Tin thử từ NoosHome", "Test message from NoosHome"))); out[ch] = None
            except ValueError as e: out[ch] = str(e) if str(e).startswith("HTTP ") else L("chưa điền đủ", "not filled in")
            except (OSError, http.client.HTTPException) as e: out[ch] = type(e).__name__
        return out
    def _request(self, ch, text):
        n = self.cfg["notify"][ch]; js = {"Content-Type": "application/json"}
        if ch == "telegram": return f"https://api.telegram.org/bot{self._token()}/sendMessage", json.dumps({"chat_id": n["chat"], "text": text, **({"reply_markup": {"inline_keyboard": [[{"text": pick(L("🚨 Xem sự cố", "🚨 Incidents"), self.cfg["bot"]["lang"]), "callback_data": "n:inc"}, {"text": pick(L("🔕 Im 1 giờ", "🔕 Silence 1 h"), self.cfg["bot"]["lang"]), "callback_data": "sil:60"}]]}} if self.cfg["bot"]["enabled"] else {})}), js
        if ch == "discord": return self.cfg.secret("discord_url"), json.dumps({"content": text, "allowed_mentions": {"parse": []}}), js      # a container called @everyone must not call everyone
        if ch == "ntfy": tok = self.cfg.secret("ntfy_token"); return n["url"], text.encode(), {"Content-Type": "text/plain; charset=utf-8", "Title": "NoosHome", "Priority": "default" if text.startswith("[OK]") else "high", **({"Authorization": "Bearer " + tok} if tok else {})}
        return n["url"], json.dumps({"source": "nooshome", "text": text}), js
    def _send(self, ch, text):
        url, body, headers = self._request(ch, text); u = urllib.parse.urlsplit(url)
        if not u.hostname: raise ValueError("address")
        c = (http.client.HTTPSConnection if u.scheme == "https" else http.client.HTTPConnection)(u.hostname, u.port, timeout=8)
        try:
            c.request("POST", (u.path or "/") + ("?" + u.query if u.query else ""), body, headers); s = c.getresponse().status
            if s >= 300: raise ValueError(f"HTTP {s}")
        finally: c.close()
