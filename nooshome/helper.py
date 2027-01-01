"""The only process that may touch Docker, systemd or power. It listens on a private Unix socket,
answers a short closed list of operations, and checks its own policy file again before acting.
The web server has no Docker access and cannot send commands or paths here."""
import calendar, hashlib, http.client, json, os, re, socket, socketserver, struct, subprocess, sys, threading, time
from . import host
from .config import write_private
from .i18n import L
from .redact import redact

VERBS = ("start", "stop", "restart")
SINK = "@DEFAULT_AUDIO_SINK@"; NIGHT = ["org.gnome.settings-daemon.plugins.color", "night-light-enabled"]
DESK = {     # switches that need no setting up. Others are written in the policy file, each with its own fixed command
    "volume": {"name": L("Âm lượng", "Volume"), "state": ["wpctl", "get-volume", SINK], "do": {"down": {"name": "− 10 %", "run": ["wpctl", "set-volume", SINK, "10%-"]}, "up": {"name": "+ 10 %", "run": ["wpctl", "set-volume", "-l", "1", SINK, "10%+"]}, "mute": {"name": L("Tắt/mở tiếng", "Mute on/off"), "run": ["wpctl", "set-mute", SINK, "toggle"]}}},
    "night": {"name": "Night Light", "state": ["gsettings", "get", *NIGHT], "do": {"on": {"name": L("Bật", "On"), "run": ["gsettings", "set", *NIGHT, "true"]}, "off": {"name": L("Tắt", "Off"), "run": ["gsettings", "set", *NIGHT, "false"]}}},
    "screen": {"name": L("Màn hình", "Screen"), "do": {"lock": {"name": L("Khoá", "Lock"), "run": ["gdbus", "call", "--session", "--dest", "org.gnome.ScreenSaver", "--object-path", "/org/gnome/ScreenSaver", "--method", "org.gnome.ScreenSaver.Lock"]}}},
}
def argv(v):
    if not isinstance(v, list) or not v or not all(isinstance(x, str) and x for x in v): raise Refused(L("Lệnh trong file chính sách không đúng", "Bad command in the policy file"))
    return [os.path.expanduser(x) if x.startswith("~/") else x for x in v]
class Refused(Exception): pass

class DockerHTTP(http.client.HTTPConnection):
    def __init__(self, path, timeout): super().__init__("docker", timeout=timeout); self.path = path
    def connect(self): self.sock = socket.socket(socket.AF_UNIX); self.sock.settimeout(self.timeout); self.sock.connect(self.path)

class Docker:
    def __init__(self, path="/var/run/docker.sock"): self.path = path
    def __call__(self, method, url, timeout=8, raw=False, limit=4_000_000):
        c = DockerHTTP(self.path, timeout)
        try:
            c.request(method, url, headers={"Content-Length": "0"} if method == "POST" else {}); r = c.getresponse(); b = r.read(limit)
        except PermissionError: raise Refused(L("Không có quyền vào Docker", "No permission to use Docker"))
        except FileNotFoundError: raise Refused(L("Không thấy Docker trên máy này", "Docker was not found on this machine"))
        except (TimeoutError, socket.timeout): raise Refused(L("Docker trả lời quá chậm", "Docker took too long to answer"))
        except (OSError, http.client.HTTPException): raise Refused(L("Docker không trả lời", "Docker does not answer"))
        finally: c.close()
        if r.status >= 400:
            try: m = json.loads(b).get("message", "")
            except ValueError: m = ""
            raise Refused(redact(m)[:200] or f"Docker HTTP {r.status}")
        return b if raw else json.loads(b) if b.strip() else None

def frames(b):
    out, i = [], 0
    while i + 8 <= len(b) and b[i] in (0, 1, 2) and b[i + 1:i + 4] == b"\0\0\0":
        n = int.from_bytes(b[i + 4:i + 8], "big"); out.append(b[i + 8:i + 8 + n]); i += 8 + n
    return (b"".join(out) if out else b).decode(errors="replace")
def when(s):
    m = re.match(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)", s or ""); t = calendar.timegm(time.strptime(m[1], "%Y-%m-%dT%H:%M:%S")) if m else 0; return t if t > 0 else None
def fingerprint(*parts): return hashlib.sha256("|".join(map(str, parts)).encode()).hexdigest()[:20]

class Helper:
    def __init__(self, directory, docker=None, runner=None):
        self.dir = directory; os.makedirs(directory, mode=0o700, exist_ok=True)
        self.policy_path = os.path.join(directory, "policy.json"); self.ledger_path = os.path.join(directory, "executed.json")
        self.docker = docker or Docker(); self.exec = runner or self._exec; self.lock = threading.Lock(); self.cpu = {}; self.details = {}; self.seen = (0, None)
        try:
            with open(self.ledger_path) as f: self.ledger = json.load(f)
        except (OSError, ValueError): self.ledger = {}
    @staticmethod
    def _exec(args, timeout=60):
        r = subprocess.run(args, capture_output=True, text=True, errors="replace", timeout=timeout, stdin=subprocess.DEVNULL); return r.returncode, r.stdout, r.stderr
    def policy(self):
        p = {"containers": [], "units": [], "stacks": {}, "power": False, "desk": {}, "web_uids": [os.getuid()]}
        try:
            with open(self.policy_path) as f: p.update(json.load(f))
        except FileNotFoundError: pass
        return p
    # ---- reading
    def op_hello(self, a):
        p = self.policy()
        try: v = self.docker("GET", "/version"); d = {"ok": True, "version": v.get("Version"), "api": v.get("ApiVersion")}
        except Refused as e: d = {"ok": False, "error": str(e)}
        return {"docker": d, "policy": {"containers": p["containers"], "units": p["units"], "stacks": sorted(p["stacks"]), "power": p["power"]}}
    def _detail(self, i, status):
        """Inspect is only repeated when a container changed or after a minute."""
        old = self.details.get(i)
        if old and old["key"] == status and time.time() - old["t"] < 60: return old
        j = self.docker("GET", f"/containers/{i}/json"); s, hc = j["State"], j["HostConfig"]; labels = j["Config"].get("Labels") or {}
        d = {"key": status, "t": time.time(), "restarts": j.get("RestartCount", 0), "exit": s.get("ExitCode"), "oom": bool(s.get("OOMKilled")), "started": when(s.get("StartedAt")), "finished": when(s.get("FinishedAt")),
             "mem_limit": hc.get("Memory") or None, "cpus": round(hc["NanoCpus"] / 1e9, 2) if hc.get("NanoCpus") else None, "policy": (hc.get("RestartPolicy") or {}).get("Name"),
             "networks": sorted((j.get("NetworkSettings") or {}).get("Networks") or {}), "volumes": [m["Name"] for m in j.get("Mounts") or [] if m.get("Type") == "volume"], "image_id": j["Image"][7:19],
             "depends": [x.split(":")[0] for x in labels.get("com.docker.compose.depends_on", "").split(",") if x], "fp": fingerprint(j["Id"], s.get("Status"), s.get("StartedAt"), j["Image"])}
        self.details[i] = d; return d
    def op_containers(self, a):
        p = self.policy(); out = []; ids = set()
        for c in self.docker("GET", "/containers/json?all=1"):
            lab = c.get("Labels") or {}; i = c["Id"][:12]; ids.add(i); name = c["Names"][0].lstrip("/"); st = c["Status"]
            o = {"id": i, "name": name, "image": c["Image"].split("@")[0], "state": c["State"], "status": st, "project": lab.get("com.docker.compose.project", ""), "service": lab.get("com.docker.compose.service", name),
                 "health": "unhealthy" if "unhealthy" in st else "healthy" if "(healthy)" in st else "starting" if "health: starting" in st else None, "shares_net": (c.get("HostConfig") or {}).get("NetworkMode", "").startswith("container:"),
                 "ports": sorted({(q.get("IP", ""), q["PublicPort"], q["PrivatePort"], q["Type"]) for q in c.get("Ports", []) if q.get("PublicPort")}), "allowed": name in p["containers"]}
            try:
                d = self._detail(i, c["State"] + str(o["health"]) + str(c.get("Created"))); o.update({k: v for k, v in d.items() if k not in ("key", "t", "fp")})
            except Refused: pass
            if c["State"] == "running":
                try:
                    s = self.docker("GET", f"/containers/{i}/stats?stream=false&one-shot=true"); m = s.get("memory_stats") or {}; u = s["cpu_stats"]; cur = (u["cpu_usage"]["total_usage"], u.get("system_cpu_usage", 0)); q = self.cpu.get(i); self.cpu[i] = cur
                    if q and cur[1] > q[1] and cur[0] >= q[0]: o["cpu"] = round((cur[0] - q[0]) / (cur[1] - q[1]) * u.get("online_cpus", 1) * 100, 1)
                    ms = m.get("stats") or {}; o["mem"] = max(0, m.get("usage", 0) - ms.get("inactive_file", 0)); o["mem_cache"] = ms.get("inactive_file", 0)
                    n = s.get("networks") or {}; o["rx"], o["tx"] = (sum(v["rx_bytes"] for v in n.values()), sum(v["tx_bytes"] for v in n.values())) if n else (None, None)
                except (Refused, KeyError): pass
            out.append(o)
        self.cpu = {k: v for k, v in self.cpu.items() if k in ids}; self.details = {k: v for k, v in self.details.items() if k in ids}; return out
    def op_storage(self, a):
        j = self.docker("GET", "/system/df", timeout=60); im, bc = j.get("Images") or [], j.get("BuildCache") or []; names = {}
        for c in j.get("Containers") or []:
            for m in c.get("Mounts") or []:
                if m.get("Type") == "volume": names.setdefault(m["Name"], []).append(c["Names"][0].lstrip("/"))
        nets = [{"name": n["Name"], "driver": n["Driver"], "internal": n.get("Internal", False)} for n in self.docker("GET", "/networks")]
        return {"t": int(time.time()), "layers": j.get("LayersSize") or 0, "containers": sum(c.get("SizeRw", 0) for c in j.get("Containers") or []), "cache": sum(b.get("Size", 0) for b in bc if not b.get("Shared")),
                "images": sorted(({"id": i["Id"][7:19], "tag": (i.get("RepoTags") or ["<none>"])[0], "size": i["Size"], "used": i.get("Containers", 0), "created": i.get("Created")} for i in im), key=lambda x: -x["size"])[:100],
                "volumes": [{"name": v["Name"], "size": (v.get("UsageData") or {}).get("Size", 0), "used_by": names.get(v["Name"], [])} for v in j.get("Volumes") or []][:100], "networks": nets[:100]}
    def _cid(self, i):
        if not re.fullmatch(r"[0-9a-f]{12,64}", str(i)): raise Refused(L("Mã container không hợp lệ", "Bad container id"))
        return i
    def op_logs(self, a):
        tail = max(1, min(int(a.get("tail", 200)), 1000)); q = f"stdout=1&stderr=1&timestamps=1&tail={tail}"
        for k in ("since", "until"):
            if a.get(k): q += f"&{k}={float(a[k]):.3f}"
        return self._lines(frames(self.docker("GET", f"/containers/{self._cid(a['id'])}/logs?{q}", raw=True, timeout=12)))
    @staticmethod
    def _lines(text):
        out = []; text = redact(text)                       # before splitting, so multi-line keys are caught too
        for l in text.splitlines()[-1000:]:
            m = re.match(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(\.\d+)?\S* ?(.*)", l); out.append([when(m[1]) + float((m[2] or ".0")[:7]), m[3][:2000]] if m else [None, l[:2000]])
        return out
    def op_units(self, a):
        if time.time() - self.seen[0] > 5: self.seen = (time.time(), {"units": host.units(), "timers": host.timers()})
        return self.seen[1]
    def _unit(self, a):
        u = str(a.get("id", ""))
        for x in host.units():
            if x["id"] == u and x["scope"] == a.get("scope", "user"): return x
        raise Refused(L("Không thấy dịch vụ này", "Unknown service"))
    def op_unit_logs(self, a):
        u = self._unit(a); args = ["journalctl", *(["--user"] if u["scope"] == "user" else []), "-u", u["id"], "-n", str(max(1, min(int(a.get("tail", 200)), 1000))), "--no-pager", "-q", "-o", "short-iso-precise", "--utc"]
        if a.get("since"): args += ["--since", f"@{float(a['since']):.3f}"]
        if a.get("until"): args += ["--until", f"@{float(a['until']):.3f}"]
        return self._lines(self.exec(args, 12)[1])
    def op_noospire(self, a):
        """What the NoosPire containers report about themselves in their own logs and process list."""
        c = {x["Names"][0].lstrip("/"): x for x in self.docker("GET", "/containers/json?all=1")}; ap, rn = c.get("noospire-app-app-1"), c.get("noospire-runner-runner-1")
        if not ap and not rn: return None
        now = int(time.time()); o = {"t": now, "app": None, "runner": None}
        def recent(x): return self._lines(frames(self.docker("GET", f"/containers/{x['Id'][:12]}/logs?stdout=1&stderr=1&timestamps=1&since={now - 3600}&tail=1000", raw=True, timeout=12)))
        if ap:
            r = {"running": ap["State"] == "running", "tick": None, "errors": 0}
            if r["running"]:
                for t, l in recent(ap):
                    if l.startswith("cron "): r["tick"] = int(t)
                    elif re.search(r"\b(error|exception|unhandled)\b", l, re.I): r["errors"] += 1
            o["app"] = r
        if rn:
            r = {"running": rn["State"] == "running", "healthy": "unhealthy" not in rn["Status"], "warnings": 0, "last_warning": None, "scan": None}
            if r["running"]:
                for t, l in recent(rn):
                    if t and re.search(r"\b(WARNING|ERROR|CRITICAL)\b", l): r["warnings"] += 1; r["last_warning"] = int(t)
                for q in self.docker("GET", f"/containers/{rn['Id'][:12]}/top?ps_args=-eo%20pid,etimes,args").get("Processes") or []:
                    s = " ".join(q[2:]); m = re.search(r"(?:^|/|\s)(nuclei|zap|testssl|trivy|nmap)\b", s[:400])
                    if m and "noospire_runner" not in s: u = re.search(r"https?://([\w.-]+)", s); r["scan"] = {"engine": m[1], "target": u[1] if u else None, "seconds": int(q[1])}; break
            o["runner"] = r
        return o
    # ---- acting
    def _state(self, kind, target, scope="user"):
        if kind == "container":
            j = self.docker("GET", f"/containers/{self._cid(target)}/json"); s = j["State"]
            return {"name": j["Name"].lstrip("/"), "state": s.get("Status"), "health": (s.get("Health") or {}).get("Status"), "started": when(s.get("StartedAt")), "exit": s.get("ExitCode"), "fp": fingerprint(j["Id"], s.get("Status"), s.get("StartedAt"), j["Image"])}
        if kind == "unit":
            u = self._unit({"id": target, "scope": scope}); return {"name": u["id"], "state": u["state"], "health": u["result"], "fp": fingerprint(u["id"], u["scope"], u["state"], u["restarts"])}
        raise Refused(L("Loại đối tượng không được hỗ trợ", "Unsupported kind of target"))
    def op_state(self, a): return self._state(a["kind"], a["target"], a.get("scope", "user"))
    def _claim(self, a):
        x = str(a.get("exec_id", ""))
        if not re.fullmatch(r"[\w-]{16,64}", x): raise Refused(L("Thiếu mã thực thi", "Missing execution id"))
        if x in self.ledger: raise Refused(L("Lệnh này đã chạy rồi", "This action has already run"))
        self.ledger = dict(list(self.ledger.items())[-999:]); self.ledger[x] = int(time.time()); write_private(self.ledger_path, json.dumps(self.ledger))   # written before acting: at most once
    def op_act(self, a):
        kind, target, verb = a.get("kind"), str(a.get("target", "")), a.get("verb")
        if verb not in VERBS: raise Refused(L("Thao tác không được hỗ trợ", "Unsupported action"))
        with self.lock:
            s = self._state(kind, target, a.get("scope", "user")); p = self.policy()
            if s["name"] not in p["containers" if kind == "container" else "units"]: raise Refused(L(f"{s['name']} chưa có trong danh sách cho phép", f"{s['name']} is not on the allow list"))
            if s["fp"] != a.get("expect"): raise Refused(L("Trạng thái đã đổi sau khi xem trước. Hãy xem lại", "The state changed after the preview. Look again"))
            self._claim(a)
            if kind == "container": self.docker("POST", f"/containers/{target}/{verb}" + ("?t=20" if verb != "start" else ""), timeout=60)
            else:
                c, o, e = self.exec(["systemctl", *(["--user"] if a.get("scope", "user") == "user" else []), "--no-ask-password", verb, target], 60)
                if c and re.search(r"(?i)authentication|access denied|not permitted", e): raise Refused(L("Máy chưa cấp quyền này cho bạn. Chạy một lần: sudo bash deploy/bot-rights.sh", "This right has not been given yet. Run once: sudo bash deploy/bot-rights.sh"))
                if c: raise Refused(redact(e)[:200] or f"systemctl: {c}")
            return self._state(kind, target, a.get("scope", "user"))
    # ---- stacks the owner registered on the command line
    def _stack(self, name):
        s = self.policy()["stacks"].get(name)
        if not s: raise Refused(L("Stack này chưa được đăng ký", "This stack is not registered"))
        return ["docker", "-H", "unix://" + getattr(self.docker, "path", "/var/run/docker.sock"), "compose", "-p", name, "-f", s["file"]], s
    def op_stack_plan(self, a):
        name = str(a.get("name", "")); base, s = self._stack(name); c, o, e = self.exec(base + ["config", "--format", "json"], 30)
        if c: raise Refused(L("File Compose có lỗi", "The Compose file has an error"))
        cur = {}
        for x in self.docker("GET", "/containers/json?all=1"):
            l = x.get("Labels") or {}
            if l.get("com.docker.compose.project") == name: cur[l.get("com.docker.compose.service")] = {"image": x["Image"], "id": x["ImageID"][7:19], "hash": l.get("com.docker.compose.config-hash"), "state": x["State"]}
        have = dict(l.split() for l in self.exec(base + ["config", "--hash", "*"], 30)[1].splitlines() if len(l.split()) == 2); rows = []
        for svc, d in json.loads(o).get("services", {}).items():
            ref = d.get("image") or f"{name}-{svc}"
            try: new = self.docker("GET", f"/images/{ref}/json")["Id"][7:19]
            except Refused: new = None
            old = cur.get(svc); rows.append({"service": svc, "image": ref, "now": old and old["id"], "target": new, "state": old and old["state"], "image_change": bool(old and new and old["id"] != new), "config_change": bool(old and have.get(svc) and old["hash"] != have[svc]), "new": not old,
                "volumes": [v.get("source") for v in d.get("volumes") or [] if v.get("type") == "volume"], "health": bool(d.get("healthcheck"))})
        return {"name": name, "services": rows, "removed": sorted(set(cur) - {r["service"] for r in rows}), "fp": fingerprint(json.dumps(rows, sort_keys=True), json.dumps(have, sort_keys=True)), "rollback": all(r["now"] for r in rows)}
    def op_stack_apply(self, a):
        with self.lock:
            p = self.op_stack_plan(a); base, _ = self._stack(p["name"])
            if p["fp"] != a.get("expect"): raise Refused(L("Stack đã đổi sau khi xem trước. Hãy xem lại", "The stack changed after the preview. Look again"))
            self._claim(a); c, o, e = self.exec(base + ["up", "-d", "--pull", "never", "--wait", "--wait-timeout", "60"], 120)
            if c == 0: return {"ok": True, "rolled_back": False}
            back = all(r["now"] for r in p["services"])
            if back:
                for r in p["services"]:
                    if r["image_change"]: self.docker("POST", "/images/{}/tag?repo={}&tag={}".format(r["now"], *(r["image"].rsplit(":", 1) if ":" in r["image"].rsplit("/", 1)[-1] else (r["image"], "latest"))))
                back = self.exec(base + ["up", "-d", "--pull", "never", "--wait", "--wait-timeout", "60"], 120)[0] == 0
            return {"ok": False, "rolled_back": back, "error": redact(e)[-300:]}
    def op_power(self, a):
        if not self.policy()["power"]: raise Refused(L("Tắt và khởi động lại máy đang bị khóa", "Shutdown and reboot are locked"))
        if a.get("verb") not in ("reboot", "poweroff"): raise Refused(L("Thao tác không được hỗ trợ", "Unsupported action"))
        self._claim(a); c, _, e = self.exec(["systemctl", "--no-ask-password", a["verb"]], 20)
        if c and re.search(r"(?i)authentication|access denied|not permitted", e): raise Refused(L("Máy chưa cấp quyền này cho bạn. Chạy một lần: sudo bash deploy/bot-rights.sh", "This right has not been given yet. Run once: sudo bash deploy/bot-rights.sh"))
        if c: raise Refused(redact(e)[:200])
        return {"ok": True}
    # ---- the desk: sound, lights and other switches. Nothing from the request becomes part of a command
    def _desk(self):
        out = {}
        for k, v in (self.policy()["desk"] or {}).items():
            d = DESK.get(k) if v is True else v
            if isinstance(d, dict) and isinstance(d.get("do"), dict): out[k] = d
        return out
    def _desk_state(self, d):
        if not d.get("state"): return ""
        try: c, o, e = self.exec(argv(d["state"]), 4)
        except (OSError, subprocess.SubprocessError, Refused): return "?"
        t = (redact(o).strip().splitlines() or [""])[0][:80]; m = re.fullmatch(r"Volume: ([\d.]+)( \[MUTED\])?", t)
        if m: n = round(float(m[1]) * 100); return L(f"{n} %, đang tắt tiếng", f"{n} %, muted") if m[2] else f"{n} %"
        return {"true": L("Bật", "On"), "false": L("Tắt", "Off"), "active": L("Bật", "On"), "inactive": L("Tắt", "Off"), "": "?"}.get(t, t)
    def op_desk_list(self, a):
        return [{"id": k, "group": str(d.get("group") or ""), "name": str(d.get("name") or k)[:60], "state": self._desk_state(d), "verbs": [{"id": v, "name": str(x.get("name") or v)[:40], "ask": bool(x.get("ask"))} for v, x in d["do"].items()]} for k, d in self._desk().items()]
    def op_desk(self, a):
        with self.lock:
            d = self._desk().get(str(a.get("target"))); v = d["do"].get(str(a.get("verb"))) if d else None
            if not v: raise Refused(L("Thao tác này không có trong danh sách cho phép", "This is not on the allow list"))
            run = argv(v.get("run")); self._claim(a)
            try: c, o, e = self.exec(run, 30)
            except FileNotFoundError: raise Refused(L(f"Máy chưa có {os.path.basename(run[0])}", f"{os.path.basename(run[0])} is not installed"))
            except subprocess.TimeoutExpired: raise Refused(L("Lệnh chạy quá lâu", "The command took too long"))
            if c: raise Refused(redact((e or o).strip())[-200:] or f"exit {c}")
            return {"state": self._desk_state(d), "out": (redact(o).strip().splitlines() or [""])[0][:200]}
    def handle(self, req):
        f = getattr(self, "op_" + str(req.get("op", "")), None) if re.fullmatch(r"[a-z_]{2,20}", str(req.get("op", ""))) else None
        if not f: return {"error": L("Lệnh không có trong danh sách", "Operation not on the list")}
        try: return {"result": f(req)}
        except Refused as e: return {"error": str(e)}
        except (KeyError, TypeError, ValueError, OSError, subprocess.TimeoutExpired) as e:
            print("helper", req.get("op"), type(e).__name__, file=sys.stderr); return {"error": L("Helper không xử lý được yêu cầu", "The helper could not handle the request")}

class _Conn(socketserver.StreamRequestHandler):
    timeout = 10
    def handle(self):
        uid = struct.unpack("3i", self.request.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))[1]
        if uid not in self.server.helper.policy()["web_uids"]: return
        try: req = json.loads(self.rfile.readline(20000)); assert isinstance(req, dict)
        except (ValueError, AssertionError, OSError): return
        self.wfile.write(json.dumps(self.server.helper.handle(req)).encode() + b"\n")
class _Server(socketserver.ThreadingMixIn, socketserver.UnixStreamServer): daemon_threads = True

def serve(path, directory, mode=0o600):
    os.makedirs(os.path.dirname(path), mode=0o750, exist_ok=True)
    if os.path.exists(path): os.unlink(path)
    old = os.umask(0o177); s = _Server(path, _Conn); os.umask(old); os.chmod(path, mode); s.helper = Helper(directory); return s

class Client:
    """Used by the web server. Any failure becomes HelperDown, never a hang."""
    def __init__(self, path): self.path = path
    def call(self, op, timeout=15, **args):
        s = socket.socket(socket.AF_UNIX); s.settimeout(timeout)
        try:
            s.connect(self.path); s.sendall(json.dumps({"op": op, **args}).encode() + b"\n"); b = bytearray()
            while x := s.recv(262144): b += x
            r = json.loads(b)
        except (OSError, ValueError): raise HelperDown(L("Helper chưa chạy hoặc không trả lời", "The helper is not running or does not answer"))
        finally: s.close()
        if "error" in r: raise Refused(r["error"])
        return r["result"]
class HelperDown(Refused): pass
