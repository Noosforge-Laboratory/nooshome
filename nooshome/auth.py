"""Accounts, one-time owner setup, sessions, login limits. scrypt and secrets from the standard library."""
import base64, collections, hashlib, hmac, re, secrets, threading, time
from .i18n import L

ROLES = {"viewer": 1, "operator": 2, "owner": 3}
SESSION_AGE, IDLE = 14 * 86400, 3 * 86400
class AuthError(Exception): pass
class Locked(AuthError): pass

def digest(s): return hashlib.sha256(s.encode()).hexdigest()
def hash_password(pw, salt=None):
    salt = salt or secrets.token_bytes(16); h = hashlib.scrypt(pw.encode(), salt=salt, n=2 ** 14, r=8, p=1, dklen=32)
    return "scrypt$14$8$1$" + base64.b64encode(salt).decode() + "$" + base64.b64encode(h).decode()
def check_password(pw, stored):
    _, n, r, p, salt, h = stored.split("$"); got = hashlib.scrypt(pw.encode(), salt=base64.b64decode(salt), n=2 ** int(n), r=int(r), p=int(p), dklen=32)
    return hmac.compare_digest(got, base64.b64decode(h))
DUMMY = hash_password(secrets.token_hex(8))

class Auth:
    def __init__(self, store): self.db, self.fails, self.lock = store, collections.defaultdict(list), threading.Lock()
    def needs_owner(self): return not self.db.one("SELECT 1 FROM users WHERE role='owner' AND disabled=0")
    def setup_code(self):
        if not self.needs_owner(): raise AuthError(L("Đã có Owner, không cần mã nữa", "An Owner already exists, no code is needed"))
        code = "-".join(secrets.token_hex(2) for _ in range(4)); self.db.set_kv("setup", {"code": digest(code), "expires": int(time.time()) + 1800, "tries": 0}); return code
    def setup(self, code, name, pw):
        with self.lock:
            s = self.db.kv("setup")
            if not self.needs_owner(): raise AuthError(L("Đã có Owner", "An Owner already exists"))
            if not s or s["expires"] < time.time() or s["tries"] >= 10: raise AuthError(L("Mã đã hết hạn. Tạo mã mới bằng lệnh setup-code", "The code has expired. Make a new one with the setup-code command"))
            if not hmac.compare_digest(s["code"], digest(code.strip().lower())): s["tries"] += 1; self.db.set_kv("setup", s); raise AuthError(L("Mã không đúng", "Wrong code"))
            uid = self.create(name, pw, "owner"); self.db.run("DELETE FROM kv WHERE k='setup'"); return uid
    def create(self, name, pw, role):
        name = name.strip()
        if not re.fullmatch(r"[\w.@-]{2,40}", name): raise AuthError(L("Tên cần 2 đến 40 ký tự, không có dấu cách", "The name needs 2 to 40 characters and no spaces"))
        if len(pw) < 10: raise AuthError(L("Mật khẩu cần ít nhất 10 ký tự", "The password needs at least 10 characters"))
        if role not in ROLES: raise AuthError(L("Vai trò không hợp lệ", "Unknown role"))
        if self.db.one("SELECT 1 FROM users WHERE name=?", (name,)): raise AuthError(L("Tên này đã có", "This name is taken"))
        return self.db.run("INSERT INTO users(name,role,pw,created) VALUES(?,?,?,?)", (name, role, hash_password(pw), int(time.time())))[1]
    def _limited(self, key, limit, now):
        self.fails[key] = [t for t in self.fails[key] if t > now - 900]; return len(self.fails[key]) >= limit
    def login(self, name, pw, ip, agent=""):
        now = time.time(); keys = (("u", name.lower()), 6), (("ip", ip), 20)
        with self.lock:
            if any(self._limited(k, n, now) for k, n in keys): raise Locked(L("Sai quá nhiều lần. Thử lại sau 15 phút", "Too many wrong tries. Try again in 15 minutes"))
            for k, _ in keys: self.fails[k].append(now)           # counted first, so parallel guesses are limited too
        u = self.db.one("SELECT * FROM users WHERE name=? AND disabled=0", (name,)); good = check_password(pw, u["pw"] if u else DUMMY)
        if not (u and good): raise AuthError(L("Sai tên hoặc mật khẩu", "Wrong name or password"))
        with self.lock:
            self.fails.pop(keys[0][0], None)
            if self.fails[keys[1][0]]: self.fails[keys[1][0]].pop()
        token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(24)
        self.db.run("INSERT INTO sessions VALUES(?,?,?,?,?,?,?,?)", (digest(token), u["id"], csrf, int(now), int(now), int(now) + SESSION_AGE, agent[:160], ip)); return token
    def confirm(self, u, pw):
        """The password again, for an account that is already signed in. Wrong tries are limited like a login."""
        now, k = time.time(), ("again", u["id"])
        with self.lock:
            if self._limited(k, 6, now): raise Locked(L("Sai quá nhiều lần. Thử lại sau 15 phút", "Too many wrong tries. Try again in 15 minutes"))
            self.fails[k].append(now)
        if not check_password(pw, self.db.one("SELECT pw FROM users WHERE id=?", (u["id"],))["pw"]): raise AuthError(L("Mật khẩu không đúng", "Wrong password"))
        with self.lock: self.fails.pop(k, None)
    def session(self, token):
        if not token: return None
        now = int(time.time()); d = digest(token)
        s = self.db.one("SELECT s.token sid,s.csrf,s.seen,u.id,u.name,u.role FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token=? AND s.expires>? AND s.seen>? AND u.disabled=0", (d, now, now - IDLE))
        if s and now - s["seen"] > 300: self.db.run("UPDATE sessions SET seen=? WHERE token=?", (now, d))
        return s
    def logout(self, sid): self.db.run("DELETE FROM sessions WHERE token=?", (sid,))
    def grants(self, uid): return {r["resource"] for r in self.db.q("SELECT resource FROM grants WHERE user_id=?", (uid,))}
    def may_act(self, uid, resource):
        """Asked again right before every execution, so a right taken away in between stops the action."""
        u = self.db.one("SELECT role FROM users WHERE id=? AND disabled=0", (uid,))
        return bool(u) and (u["role"] == "owner" or u["role"] == "operator" and resource in self.grants(uid))
