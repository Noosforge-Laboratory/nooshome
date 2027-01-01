"""Consistent backups of NoosHome itself (database, settings, policy). Secrets are left out on purpose."""
import gzip, hashlib, io, json, os, sqlite3, tarfile, tempfile, time
from . import __version__
from .i18n import L
class BackupError(Exception): pass
FILES = ("nooshome.db", "config.json", "policy.json", "bot.db")
def create(cfg, store, policy_path=None):
    d = cfg.backup_dir; os.makedirs(d, mode=0o700, exist_ok=True); store.flush(); t = int(time.time()); path = os.path.join(d, time.strftime("nooshome-%Y%m%d-%H%M%S", time.gmtime(t)) + f"-{os.urandom(2).hex()}.tar.gz")
    with tempfile.TemporaryDirectory(dir=d) as tmp:
        db = os.path.join(tmp, "nooshome.db"); out = sqlite3.connect(db)
        src = sqlite3.connect(f"file:{store.path}?mode=ro", uri=True); src.backup(out, pages=500, sleep=0.01); src.close()
        out.execute("DELETE FROM sessions"); out.execute("DELETE FROM kv WHERE k='setup'"); out.commit(); out.execute("PRAGMA journal_mode=DELETE"); out.close(); parts = {"nooshome.db": open(db, "rb").read(), "config.json": json.dumps(cfg.data, ensure_ascii=False).encode()}
        if policy_path and os.path.exists(policy_path): parts["policy.json"] = open(policy_path, "rb").read()
        notes = os.path.join(cfg.dir, "bot", "bot.db")              # notes and reminders of the Telegram bot
        if os.path.exists(notes):
            src = sqlite3.connect(f"file:{notes}?mode=ro", uri=True); out = sqlite3.connect(os.path.join(tmp, "bot.db")); src.backup(out); src.close(); out.execute("PRAGMA journal_mode=DELETE"); out.close(); parts["bot.db"] = open(os.path.join(tmp, "bot.db"), "rb").read()
        parts["manifest.json"] = json.dumps({"version": __version__, "t": t, "sha256": {k: hashlib.sha256(v).hexdigest() for k, v in parts.items()}}).encode()
        fd = os.open(path + ".part", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as f:
            with tarfile.open(fileobj=f, mode="w:gz", compresslevel=5) as tar:
                for k, v in parts.items(): i = tarfile.TarInfo(k); i.size, i.mtime, i.mode = len(v), t, 0o600; tar.addfile(i, io.BytesIO(v))
            f.flush(); os.fsync(f.fileno())
        os.replace(path + ".part", path)
    return path
def load(path):
    try:
        with gzip.open(path) as f:                     # read to the very end, so the gzip checksum is checked too
            while f.read(1 << 20): pass
        with tarfile.open(path, "r:gz") as tar: parts = {m.name: tar.extractfile(m).read() for m in tar if m.isfile() and m.name in (*FILES, "manifest.json")}
        man = json.loads(parts.pop("manifest.json")); sums = man["sha256"]
    except (OSError, tarfile.TarError, EOFError, KeyError, ValueError) as e: raise BackupError(L("File backup hỏng hoặc không đọc được", "The backup file is damaged or unreadable")) from e
    except Exception as e: raise BackupError(L("File backup hỏng", "The backup file is damaged")) from e      # zlib errors
    if set(sums) != set(parts) or "nooshome.db" not in parts or any(hashlib.sha256(v).hexdigest() != sums[k] for k, v in parts.items()): raise BackupError(L("Nội dung backup không khớp mã kiểm tra", "The backup does not match its checksums"))
    return man, parts
def verify(path):
    """Unpack into a throw-away folder and let SQLite check the copy."""
    with tempfile.TemporaryDirectory() as d: return restore(path, os.path.join(d, "x"))
def restore(path, target):
    man, parts = load(path)
    if os.path.exists(target) and os.listdir(target): raise BackupError(L("Thư mục phục hồi phải trống", "The restore folder must be empty"))
    os.makedirs(target, mode=0o700, exist_ok=True)
    for k, v in parts.items():
        p = os.path.join(target, {"policy.json": "helper", "bot.db": "bot"}.get(k, ""), k); os.makedirs(os.path.dirname(p), mode=0o700, exist_ok=True)
        with os.fdopen(os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f: f.write(v)
    con = sqlite3.connect(os.path.join(target, "nooshome.db"))
    try:
        if con.execute("PRAGMA integrity_check").fetchone()[0] != "ok": raise BackupError(L("Database trong backup bị lỗi", "The database in the backup is damaged"))
        return {"t": man["t"], "version": man["version"], "events": con.execute("SELECT count(*) FROM events").fetchone()[0], "users": con.execute("SELECT count(*) FROM users").fetchone()[0]}
    except sqlite3.DatabaseError as e: raise BackupError(L("Database trong backup bị lỗi", "The database in the backup is damaged")) from e
    finally: con.close()
def rotate(cfg):
    d = cfg.backup_dir; files = sorted(f for f in os.listdir(d) if f.startswith("nooshome-") and f.endswith(".tar.gz")); gone = files[:-max(1, int(cfg["backup"]["keep"]))]
    for f in gone: os.unlink(os.path.join(d, f))
    return gone
