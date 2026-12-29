#!/usr/bin/env python3
"""NoosHome agent: one file, standard library only, for Linux and Windows. It sends measurements and accepts no commands.
Sent: CPU, memory, disks, temperature, network speed, names of failed services, names and states of containers.
  nooshome_agent.py pair 'nh1|address:port|code|fingerprint'
  nooshome_agent.py run | once"""
import glob, hashlib, hmac, http.client, json, os, platform, secrets, shutil, socket, ssl, subprocess, sys, time
CONF = os.environ.get("NOOSHOME_AGENT") or os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~/.config"), "nooshome-agent.json")
def connect(address, fp):
    h, _, p = address.rpartition(":"); ctx = ssl.create_default_context(); ctx.check_hostname = False; ctx.verify_mode = ssl.CERT_NONE      # the exact certificate is compared below, before anything is sent
    c = http.client.HTTPSConnection(h.strip("[]"), int(p), timeout=10, context=ctx); c.connect()
    if not hmac.compare_digest(hashlib.sha256(c.sock.getpeercert(True)).hexdigest(), fp): c.close(); raise SystemExit("Server certificate does not match the pairing code. Nothing was sent.")
    return c
def sign(key, t, nonce, body): return hmac.new(key.encode(), f"{t}\n{nonce}\n".encode() + body, hashlib.sha256).hexdigest()
def pair(code):
    v, address, secret, fp = code.strip().split("|")
    if v != "nh1": raise SystemExit("Unknown pairing code")
    c = connect(address, fp); c.request("POST", "/pair", json.dumps({"code": secret, "os": platform.system()})); r = c.getresponse(); d = json.loads(r.read()); c.close()
    if r.status != 200: raise SystemExit(str(d.get("error")).replace("\x1f", " / "))
    os.makedirs(os.path.dirname(CONF), exist_ok=True)
    with os.fdopen(os.open(CONF, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f: json.dump({"address": address, "fingerprint": fp, **d}, f)
    print("Paired:", d["id"])
def read(p):
    try:
        with open(p) as f: return f.read().strip()
    except OSError: return ""
class DockerSocket(http.client.HTTPConnection):
    def connect(self): self.sock = socket.socket(socket.AF_UNIX); self.sock.settimeout(5); self.sock.connect("/var/run/docker.sock")
class Linux:
    def cpu(self): v = [int(x) for x in open("/proc/stat").readline().split()[1:9]]; return sum(v), v[3] + v[4]
    def mem(self): m = {l.split(":")[0]: int(l.split()[1]) * 1024 for l in open("/proc/meminfo")}; return m["MemTotal"], m["MemAvailable"]
    def net(self):
        r = t = 0
        for n in os.listdir("/sys/class/net"):
            d = "/sys/class/net/" + n
            if os.path.exists(d + "/device"): r += int(open(d + "/statistics/rx_bytes").read()); t += int(open(d + "/statistics/tx_bytes").read())
        return r, t
    def uptime(self): return float(open("/proc/uptime").read().split()[0])
    def temp(self):
        for h in sorted(glob.glob("/sys/class/hwmon/hwmon*")):
            v = read(h + "/temp1_input") if read(h + "/name") in ("coretemp", "k10temp", "zenpower", "cpu_thermal") else ""
            if v: return round(int(v) / 1000, 1)
    def disks(self):
        seen, out = set(), []
        for l in read("/proc/self/mounts").splitlines():
            dev, mnt, fs = l.split()[:3]
            if dev.startswith("/dev/") and not dev.startswith("/dev/loop") and fs not in ("squashfs", "iso9660") and dev not in seen: seen.add(dev); out.append(mnt.replace("\\040", " "))
        return out
    def services(self):
        """Names of failed services only. None when this machine has no systemd."""
        try: r = subprocess.run(["systemctl", "list-units", "--type=service", "--state=failed", "--plain", "--no-legend", "--no-pager"], capture_output=True, text=True, timeout=8, stdin=subprocess.DEVNULL)
        except (OSError, subprocess.TimeoutExpired): return None
        return [l.split()[0] for l in r.stdout.splitlines() if l.strip()] if r.returncode == 0 else None
    def containers(self):
        """One read-only question to Docker, if this user may ask it. None when it may not."""
        c = DockerSocket("localhost", timeout=5)
        try:
            c.request("GET", "/containers/json?all=1"); r = c.getresponse(); l = json.loads(r.read())
            return [{"name": x["Names"][0].lstrip("/"), "state": x["State"], "unhealthy": "(unhealthy)" in x.get("Status", "")} for x in l] if r.status == 200 else None
        except (OSError, ValueError, KeyError, IndexError, http.client.HTTPException): return None
        finally: c.close()
class Windows:
    def __init__(self):
        import ctypes; self.c = ctypes; self.k = ctypes.windll.kernel32
    def cpu(self):
        c = self.c; a, b, d = c.c_ulonglong(), c.c_ulonglong(), c.c_ulonglong(); self.k.GetSystemTimes(c.byref(a), c.byref(b), c.byref(d)); return b.value + d.value, a.value       # kernel time already contains idle time
    def mem(self):
        c = self.c
        class M(c.Structure): _fields_ = [("n", c.c_ulong), ("load", c.c_ulong)] + [(x, c.c_ulonglong) for x in ("total", "avail", "pt", "pa", "vt", "va", "x")]
        m = M(); m.n = c.sizeof(M); self.k.GlobalMemoryStatusEx(c.byref(m)); return m.total, m.avail
    def net(self): return None
    def uptime(self): self.k.GetTickCount64.restype = self.c.c_ulonglong; return self.k.GetTickCount64() / 1000
    def disks(self): m = self.k.GetLogicalDrives(); return [d for d in (chr(65 + i) + ":\\" for i in range(26) if m >> i & 1) if self.k.GetDriveTypeW(d) == 3]       # 3: fixed disk
class Sampler:
    def __init__(self, source=None): self.s = source or (Windows() if os.name == "nt" else Linux()); self.last = None
    def sample(self):
        now, cpu, net = time.monotonic(), self.s.cpu(), self.s.net(); total, avail = self.s.mem(); d = shutil.disk_usage(os.environ.get("SystemDrive", "C:") + "\\" if os.name == "nt" else "/"); o = {"ram.total": total, "ram.available": avail, "disk.pct": round(100 * d.used / d.total, 1)}
        if self.last:
            t, c, n = self.last; dt = now - t
            if cpu[0] > c[0]: o["cpu"] = round(max(0, min(100, 100 * (1 - (cpu[1] - c[1]) / (cpu[0] - c[0])))), 1)
            if net and n and dt > 0 and net[0] >= n[0] and net[1] >= n[1]: o["net.rx"], o["net.tx"] = round((net[0] - n[0]) / dt), round((net[1] - n[1]) / dt)
        self.last = now, cpu, net; more = lambda k: getattr(self.s, k, lambda: None)(); temp = more("temp"); out = {"metrics": o, "info": {"hostname": platform.node(), "os": f"{platform.system()} {platform.release()}", "uptime": round(self.s.uptime())}, "disks": [], "failed": None}
        failed = more("services"); out["failed"] = None if failed is None else failed[:20]
        if temp is not None: o["temp"] = temp
        for m in (more("disks") or [])[:12]:
            try: d = shutil.disk_usage(m)
            except OSError: continue
            if d.total: out["disks"].append({"mount": m, "total": d.total, "free": d.free, "pct": round(100 * d.used / max(1, d.used + d.free), 1)})
        ct = more("containers")
        if ct is not None: out["containers"] = sorted(ct, key=lambda x: (not x["unhealthy"], x["state"] != "running", x["name"]))[:80]
        return out
def push(cfg, data):
    b = json.dumps(data).encode(); t, nonce = str(int(time.time())), secrets.token_hex(12); c = connect(cfg["address"], cfg["fingerprint"])
    try:
        c.request("POST", "/push", b, {"X-Agent": cfg["id"], "X-Time": t, "X-Nonce": nonce, "X-Sign": sign(cfg["key"], t, nonce, b)}); r = c.getresponse(); r.read()
        if r.status == 200 and not hmac.compare_digest(r.headers.get("X-Sign", ""), sign(cfg["key"], r.headers.get("X-Time", ""), nonce, b"ok")): raise SystemExit("The server could not prove that it knows this agent")
        return r.status
    finally: c.close()
def main():
    a = sys.argv[1:] or ["help"]
    if a[0] == "pair" and len(a) == 2: return pair(a[1])
    if a[0] not in ("run", "once"): return print(__doc__)
    with open(CONF) as f: cfg = json.load(f)
    s = Sampler(); s.sample(); wait = 30
    while True:
        time.sleep(1 if a[0] == "once" else wait)
        try:
            code = push(cfg, s.sample()); wait = 30
            if code == 403: print("Refused: revoked, or the clock is wrong", file=sys.stderr); wait = 300
        except OSError as e: print("offline:", type(e).__name__, file=sys.stderr); code = 0; wait = min(300, wait * 2)
        if a[0] == "once": return print(code)
if __name__ == "__main__": main()
