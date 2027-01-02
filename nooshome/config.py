"""Settings on disk. Secrets live in their own file, readable by the owner only."""
import copy, json, os, threading

DEFAULTS = {
    "listen": {"host": "127.0.0.1", "port": 8787},
    "hosts": [],                                   # extra Host names allowed (VPN name, LAN name)
    "lan": {"enabled": False, "address": "", "port": 8788, "allow": []},
    "agents": {"enabled": False, "address": "", "port": 8789},
    "helper_socket": "",
    "intervals": {"host": 5, "docker": 10, "network": 10, "services": 30, "devices": 60},
    "probes": [
        {"id": "https-cloudflare", "name": "Cloudflare", "type": "https", "target": "https://cloudflare.com/cdn-cgi/trace"},
        {"id": "https-google", "name": "Google", "type": "https", "target": "https://www.google.com/generate_204"},
    ],
    "dns_name": "example.com",
    "adguard": {"url": "", "user": "", "dns_address": "127.0.0.1", "dns_port": 53},
    "router": {"type": "manual", "url": "", "user": "", "allow_write": False, "dhcp_dns": []},
    "protect": [],                                 # MAC/IP that must never be paused
    "backup": {"enabled": True, "hour": 3, "dir": "", "keep": 7},
    "backup_watch": [],                            # {"name","path","max_age_h","min_bytes"}
    "notify": {"telegram": {"enabled": False, "chat": "", "token_file": ""}, "webhook": {"enabled": False, "url": ""}, "ntfy": {"enabled": False, "url": ""}, "discord": {"enabled": False}, "mute": [], "quiet": {"enabled": False, "from": 23, "to": 7}},      # token_file: read the bot token from there; mute: machines or targets that never send a message; quiet: hours in which only serious alerts are sent, the rest waits
    "power": {"schedule_enabled": False},
    "status": {"enabled": False, "title": ""},     # /status: a read-only page that needs no sign-in and shows chosen services only
    "terminal": {"enabled": False},                # a shell in the browser, Owner only; switched on the command line
    "portal": {"enabled": False, "url": "", "org": "Noosforge-Laboratory", "max_running": 2, "memory_mb": 512, "lock_file": "~/.cache/tmp/noospire-heavy.lock"},      # members' apps; the lock is shared with the CI on this machine
    "cloudflare": {"names": [], "daily_requests": 100000},
    "bot": {"enabled": False, "lang": "vi", "digest": ["07:30", "21:00"], "agent": {"enabled": False, "command": "~/.local/bin/claude", "url": "", "key_file": "", "model": "sonnet", "folder": "~", "minutes": 10, "act_minutes": 30, "memory_mb": 1500, "deny": []}, "busy_seconds": 120, "inbox": "~/NoosHome-inbox",     # the Telegram bot; it talks to notify.telegram.chat only
            "chat": {"url": "https://api.anthropic.com", "model": "claude-sonnet-5-6", "key_file": "", "daily_tokens": 300000, "min_per_call": 0, "search": False}},      # min_per_call: some gateways charge at least this much for every call
    "bots": [],                                    # {"unit","name","tokens":{"type":"sqlite"|"jsonl","path"}}; tokens is optional, see docs/GUIDE.md
    "token_plans": [],                             # {"name","url","key_file","used_by":[]}: how much of a prepaid token plan is left, see docs/GUIDE.md
    "noospire": False,                             # extra page for people who run NoosPire on this machine
    "db_max_mb": 400,
    "timezone": "Asia/Ho_Chi_Minh",
}
INTERVAL_MIN = {"host": 2, "docker": 5, "network": 10, "services": 10, "devices": 30}

def merge(base, over):
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(base.get(k), dict): merge(base[k], v)
        else: base[k] = v
    return base

def write_private(path, text):
    tmp = f"{path}.tmp{os.getpid()}"
    with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
        f.write(text); f.flush(); os.fsync(f.fileno())
    os.replace(tmp, path)

def default_dir():
    return os.environ.get("NOOSHOME_DATA") or os.path.expanduser("~/.local/share/nooshome")

class Config:
    def __init__(self, directory=None):
        self.dir = os.path.abspath(directory or default_dir()); os.makedirs(self.dir, mode=0o700, exist_ok=True)
        self.path = os.path.join(self.dir, "config.json"); self.secret_path = os.path.join(self.dir, "secrets.json")
        self.lock = threading.RLock(); self.data = copy.deepcopy(DEFAULTS); self._secrets = {}
        for path, target in ((self.path, self.data), (self.secret_path, self._secrets)):
            if os.path.exists(path):
                with open(path) as f: merge(target, json.load(f))
        for k, low in INTERVAL_MIN.items(): self.data["intervals"][k] = max(low, int(self.data["intervals"][k]))
    def __getitem__(self, k): return self.data[k]
    @property
    def helper_socket(self):
        return self.data["helper_socket"] or os.path.join(self.dir, "helper", "helper.sock")
    @property
    def backup_dir(self): return self.data["backup"]["dir"] or os.path.join(self.dir, "backups")
    def update(self, patch):
        with self.lock:
            merge(self.data, patch); write_private(self.path, json.dumps(self.data, ensure_ascii=False, indent=2))
    def secret(self, name): return self._secrets.get(name, "")
    def set_secret(self, name, value):
        with self.lock:
            if value: self._secrets[name] = value
            else: self._secrets.pop(name, None)
            write_private(self.secret_path, json.dumps(self._secrets))
