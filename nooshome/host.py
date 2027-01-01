"""Read this machine's own counters. Parsers take text so tests can feed them saved samples."""
import collections, glob, json, os, re, shutil, socket, struct, subprocess, time
from .i18n import L

def read(path, default=""):
    try:
        with open(path) as f: return f.read()
    except OSError: return default

def run(*args, timeout=8):
    try:
        r = subprocess.run(args, capture_output=True, text=True, errors="replace", timeout=timeout, stdin=subprocess.DEVNULL); return r.returncode, r.stdout, r.stderr
    except (OSError, subprocess.TimeoutExpired) as e: return 127, "", str(e)

def parse_meminfo(text):
    m = {l.split(":")[0]: int(l.split()[1]) * 1024 for l in text.splitlines() if ":" in l}
    cache = m.get("Buffers", 0) + m.get("Cached", 0) + m.get("SReclaimable", 0) - m.get("Shmem", 0)   # shared memory cannot be dropped
    total = m["MemTotal"]
    return {"total": total, "available": m["MemAvailable"], "free": m["MemFree"], "cache": max(0, cache), "used": max(0, total - m["MemFree"] - max(0, cache)),
            "swap_total": m.get("SwapTotal", 0), "swap_used": m.get("SwapTotal", 0) - m.get("SwapFree", 0)}

def parse_cpu(text):
    """Per line: (total, idle, iowait) ticks. The first entry is the whole machine."""
    out = []
    for l in text.splitlines():
        if not l.startswith("cpu"): break
        v = [int(x) for x in l.split()[1:9]]; out.append((sum(v), v[3], v[4]))
    return out

def cpu_rates(a, b):
    out = []
    for x, y in zip(a, b):
        d = y[0] - x[0]
        out.append(None if d <= 0 else (round(100 * (1 - (y[1] + y[2] - x[1] - x[2]) / d), 1), round(max(0, 100 * (y[2] - x[2]) / d), 1)))
    return out

def rate(old, new, seconds):
    """Bytes per second between two counter readings. None when the counter went backwards (reset)."""
    return None if old is None or new is None or seconds <= 0 or new < old else (new - old) / seconds

def parse_psi(text):
    m = re.search(r"some avg10=([\d.]+)", text); return float(m[1]) if m else None

VIRTUAL = re.compile(r"^(lo|veth|br-|docker|virbr|vmnet|tun|tap|wg|tailscale|zt|cni|flannel|dummy|bond_)")
def interfaces():
    """Physical cards carry real traffic; Docker bridges repeat the same bytes and are kept apart."""
    out = {}
    for d in glob.glob("/sys/class/net/*"):
        n = os.path.basename(d); phys = os.path.exists(d + "/device") and not VIRTUAL.match(n)
        out[n] = {"rx": int(read(d + "/statistics/rx_bytes", "0") or 0), "tx": int(read(d + "/statistics/tx_bytes", "0") or 0), "physical": phys,
                  "kind": "wifi" if os.path.isdir(d + "/wireless") else "ethernet" if phys else "virtual", "up": read(d + "/operstate").strip() == "up", "mac": read(d + "/address").strip()}
    return out

def card_bytes(names):
    """Two numbers for the fast speed reading: bytes in and out over the given cards."""
    rx = tx = 0
    for l in read("/proc/net/dev").splitlines()[2:]:
        n, _, v = l.partition(":"); v = v.split()
        if n.strip() in names: rx += int(v[0]); tx += int(v[8])
    return rx, tx
def wifi_dns(dev):
    """DNS servers the router gave this machine, so what other devices at home get too."""
    return [x for x in re.split(r"[\s|]+", run("nmcli", "-g", "IP4.DNS", "device", "show", dev)[1]) if re.fullmatch(r"[\d.]+", x)][:2] if dev else []

def default_route():
    for l in read("/proc/net/route").splitlines()[1:]:
        f = l.split()
        if f[1] == "00000000" and int(f[3], 16) & 2: return f[0], socket.inet_ntoa(struct.pack("<I", int(f[2], 16)))
    return None, None

DISKS = "/run/nooshome-disks/disks.json"
def smart():
    """Health of the disks from the optional root job (deploy/measure-disks.sh), or None when it is not installed or stopped long ago."""
    try: j = json.loads(read(DISKS)); return j["disks"] if time.time() - j["t"] < 4 * 3600 else None
    except (ValueError, KeyError, TypeError): return None
def addresses():
    c, o, _ = run("ip", "-j", "addr")
    try: return [{"dev": i["ifname"], "ip": a["local"], "prefix": a["prefixlen"], "scope": a.get("scope")} for i in json.loads(o) for a in i.get("addr_info", [])]
    except (ValueError, KeyError): return []

def disks():
    seen, out = set(), []
    for l in read("/proc/self/mounts").splitlines():
        dev, mnt, fs = l.split()[:3]; mnt = mnt.replace("\\040", " ")
        if not dev.startswith("/dev/") or fs in ("squashfs", "iso9660") or dev.startswith("/dev/loop") or dev in seen: continue
        seen.add(dev)
        try: s = os.statvfs(mnt)
        except OSError: continue
        total = s.f_blocks * s.f_frsize
        if total: out.append({"mount": mnt, "dev": dev, "fs": fs, "total": total, "free": s.f_bavail * s.f_frsize, "used": (s.f_blocks - s.f_bfree) * s.f_frsize,
            "pct": round(100 * (s.f_blocks - s.f_bfree) / (s.f_blocks - s.f_bfree + s.f_bavail), 1), "inodes": round(100 * (1 - s.f_ffree / s.f_files), 1) if s.f_files else None})
    return out

def disk_io():
    r = w = 0
    for l in read("/proc/diskstats").splitlines():
        f = l.split()
        if re.fullmatch(r"nvme\d+n\d+|sd[a-z]+|vd[a-z]+|mmcblk\d+", f[2]): r += int(f[5]) * 512; w += int(f[9]) * 512
    return r, w

def temperature():
    for h in sorted(glob.glob("/sys/class/hwmon/hwmon*")):
        if read(h + "/name").strip() in ("coretemp", "k10temp", "zenpower", "cpu_thermal"):
            v = read(h + "/temp1_input").strip()
            if v: return round(int(v) / 1000, 1)

def power():
    o = {"ac": None, "battery": None, "charging": None}
    for d in glob.glob("/sys/class/power_supply/*"):
        t = read(d + "/type").strip()
        if t in ("Mains", "USB") and read(d + "/online").strip(): o["ac"] = bool(o["ac"]) or read(d + "/online").strip() == "1"
        if t == "Battery" and read(d + "/scope").strip() != "Device" and read(d + "/capacity").strip(): o["battery"] = int(read(d + "/capacity")); o["charging"] = read(d + "/status").strip() != "Discharging"
    return o

def lid_policy():
    v = {"HandleLidSwitch": "suspend", "HandleLidSwitchExternalPower": None, "IdleAction": "ignore"}
    for p in ["/usr/lib/systemd/logind.conf", "/etc/systemd/logind.conf", *sorted(glob.glob("/usr/lib/systemd/logind.conf.d/*.conf")), *sorted(glob.glob("/etc/systemd/logind.conf.d/*.conf"))]:
        for l in read(p).splitlines():
            m = re.match(r"\s*(\w+)\s*=\s*(\S+)", l)
            if m and m[1] in v: v[m[1]] = m[2]
    v["HandleLidSwitchExternalPower"] = v["HandleLidSwitchExternalPower"] or v["HandleLidSwitch"]; return v

def facts():
    osr = dict(l.split("=", 1) for l in read("/etc/os-release").splitlines() if "=" in l); m = re.search(r"model name\s*: (.*)", read("/proc/cpuinfo"))
    return {"hostname": socket.gethostname(), "model": read("/sys/class/dmi/id/product_name").strip(), "cpu": re.sub(r"\(R\)|\(TM\)|CPU|@.*", "", m[1] if m else "").replace("  ", " ").strip(),
            "cores": os.cpu_count(), "os": osr.get("PRETTY_NAME", "").strip('"'), "kernel": os.uname().release, "boot": int(re.search(r"btime (\d+)", read("/proc/stat"))[1]),
            "container": os.path.exists("/.dockerenv") or os.path.exists("/run/.containerenv"), "gpu": gpu_note(), "smart": L("chưa bật, xem hướng dẫn", "not set up, see the guide")}
def gpu_note():
    if not shutil.which("nvidia-smi"): return None
    c, o, _ = run("nvidia-smi", "--query-gpu=name,memory.used,memory.total,utilization.gpu", "--format=csv,noheader,nounits", timeout=5)
    f = [x.strip() for x in o.splitlines()[0].split(",")] if c == 0 and o.strip() else None
    return {"name": f[0], "vram_used": int(f[1]) << 20, "vram_total": int(f[2]) << 20, "util": float(f[3])} if f and f[1].isdigit() else None

def updates():
    n = re.findall(r"^(\d+) ", read("/var/lib/update-notifier/updates-available"), re.M)
    return {"available": int(n[0]) if n else None, "reboot": os.path.exists("/run/reboot-required")}

JOB = re.compile(r"(?i)jupyter|ipykernel|torchrun|accelerate|deepspeed|(?:^|[/_\s-])(?:train|finetune|fine_tune)(?:ing)?(?:[_.\s-]|$)|ollama|llama")
def job_kind(name, cmdline):
    """The command line is looked at here and thrown away; only the label is kept."""
    if re.search(r"(?i)jupyter|ipykernel", cmdline): return "jupyter"
    if not re.match(r"(?i)python|torchrun|accelerate|ollama|llama", name): return None
    return "training" if JOB.search(cmdline) else "python" if name.lower().startswith("python") else None

def owner_of(cgroup):
    m = re.search(r"docker[-/]([0-9a-f]{64})", cgroup)
    if m: return {"container": m[1][:12]}
    m = re.findall(r"/([\w@.:\\-]+\.service)", cgroup)
    return {"unit": m[-1]} if m else {}

class Processes:
    def __init__(self): self.prev, self.t, self.tick, self.page = {}, 0, os.sysconf("SC_CLK_TCK"), os.sysconf("SC_PAGE_SIZE"); self.cache = {}
    def sample(self, top=10):
        now, t, rows = {}, time.time(), []
        for d in os.listdir("/proc"):
            if not d.isdigit(): continue
            p = "/proc/" + d; s = read(p + "/stat")
            if not s: continue
            name, f = s[s.index("(") + 1:s.rindex(")")], s[s.rindex(")") + 2:].split(); start = f[19]; key = (d, start)
            m = read(p + "/statm").split()
            if len(m) < 3 or m[1] == "0": continue
            ticks = int(f[11]) + int(f[12]); io = re.findall(r"^(?:read|write)_bytes: (\d+)", read(p + "/io"), re.M); io = sum(map(int, io)) if io else None
            now[key] = (ticks, io); old = self.prev.get(key); dt = t - self.t
            if key not in self.cache: self.cache[key] = (job_kind(name, read(p + "/cmdline").replace("\0", " ")), owner_of(read(p + "/cgroup")))
            job, own = self.cache[key]
            rows.append({"pid": int(d), "name": name, "mem": max(0, int(m[1]) - int(m[2])) * self.page, "shared": int(m[2]) * self.page, "cpu": round(100 * (ticks - old[0]) / self.tick / dt, 1) if old and dt > 0 else None,
                         "io": round((io - old[1]) / dt) if old and io is not None and old[1] is not None and dt > 0 else None, "job": job, "start": int(start) // self.tick, **own})
        self.prev, self.t = now, t; self.cache = {k: v for k, v in self.cache.items() if k in now}
        keep = {}
        for k in ("mem", "cpu", "io"):
            for r in sorted((r for r in rows if r[k]), key=lambda r: -r[k])[:top]: keep[r["pid"]] = r
        for r in rows:
            if r["job"] in ("jupyter", "training"): keep[r["pid"]] = r
        return {"count": len(rows), "top": sorted(keep.values(), key=lambda r: -r["mem"])}

class HostSampler:
    """Turns counters into rates. After sleep or a long pause the first reading only sets a new baseline."""
    def __init__(self, step): self.step, self.last = step, None
    def sample(self):
        t = time.time(); cpu = parse_cpu(read("/proc/stat")); net = interfaces(); io = disk_io(); mem = parse_meminfo(read("/proc/meminfo"))
        old = self.last; gap = t - old["t"] if old else 0; ok = old and 0 < gap < self.step * 4
        self.last = {"t": t, "cpu": cpu, "net": net, "io": io}
        rates = cpu_rates(old["cpu"], cpu) if ok else []
        for n, i in net.items():
            o = old["net"].get(n) if ok else None
            i["rx_rate"], i["tx_rate"] = (rate(o["rx"], i["rx"], gap), rate(o["tx"], i["tx"], gap)) if o else (None, None)
        dev, gw = default_route(); vm = read("/proc/vmstat"); oom = re.search(r"^oom_kill (\d+)", vm, re.M)
        return {"t": int(t), "gap": round(gap) if old and not ok else 0, "cpu": rates[0][0] if rates and rates[0] else None, "iowait": rates[0][1] if rates and rates[0] else None, "cores": [r[0] if r else None for r in rates[1:]],
                "load": [round(x, 2) for x in os.getloadavg()], "mem": mem, "psi": {k: parse_psi(read(f"/proc/pressure/{k}")) for k in ("cpu", "memory", "io")}, "oom": int(oom[1]) if oom else None,
                "disks": disks(), "io": {"read": rate(old["io"][0], io[0], gap) if ok else None, "write": rate(old["io"][1], io[1], gap) if ok else None},
                "net": net, "route": {"dev": dev, "gateway": gw}, "temp": temperature(), "power": power(), "uptime": int(float(read("/proc/uptime", "0").split()[0]))}

def series(s):
    """Flatten a sample into stored series. Mount points and cards keep their own names."""
    m = s["mem"]; o = {"cpu": s["cpu"], "iowait": s["iowait"], "load": s["load"][0], "ram.available": m["available"], "ram.used": m["used"], "ram.cache": m["cache"], "swap": m["swap_used"],
         "psi.cpu": s["psi"]["cpu"], "psi.memory": s["psi"]["memory"], "psi.io": s["psi"]["io"], "io.read": s["io"]["read"], "io.write": s["io"]["write"], "temp": s["temp"], "battery": s["power"]["battery"]}
    for n, i in s["net"].items():
        if i["physical"] and (i["up"] or i["rx_rate"]): o[f"if.{n}.rx"], o[f"if.{n}.tx"] = i["rx_rate"], i["tx_rate"]
    return o

def neighbours():
    """What the kernel already knows (ARP and NDP). Nothing is scanned."""
    c, o, _ = run("ip", "-j", "neigh"); out = []
    try: rows = json.loads(o or "[]")
    except ValueError: return out
    for r in rows:
        if r.get("lladdr") and r.get("state") and not VIRTUAL.match(r["dev"]) and r["lladdr"] != "00:00:00:00:00:00":
            out.append({"ip": r["dst"], "mac": r["lladdr"].lower(), "dev": r["dev"], "fresh": bool({"REACHABLE", "DELAY", "PROBE", "PERMANENT"} & set(r["state"])), "source": "NDP" if ":" in r["dst"] else "ARP"})
    return out

def sockets():
    out = []
    for proto in ("t", "u"):
        for l in run("ss", "-Hln" + proto + "p")[1].splitlines():
            f = l.split()
            if len(f) < 5: continue
            a, _, p = f[3].rpartition(":"); m = re.search(r'\(\("([^"]+)",pid=(\d+)', l); addr = a.split("%")[0].strip("[]")
            if p.isdigit(): out.append({"proto": "tcp" if proto == "t" else "udp", "address": addr, "port": int(p), "process": m[1] if m else None, "scope": scope_of(addr)})
    return out
def scope_of(a):
    if a in ("*", "0.0.0.0", "::"): return "all"
    if a.startswith("127.") or a == "::1": return "loopback"
    return "vpn" if re.match(r"100\.(6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.|fd7a:115c", a) else "lan"

UNIT_KEYS = "Id,Description,ActiveState,SubState,UnitFileState,ActiveEnterTimestampMonotonic,ControlGroup,NRestarts,LoadState,Result,ExecMainStatus,CPUUsageNSec"
SYSTEM_UNITS = ["docker.service", "AdGuardHome.service", "systemd-resolved.service", "NetworkManager.service", "ssh.service", "tailscaled.service", "cron.service", "rustdesk.service", "warp-svc.service"]
def units():
    d = os.path.expanduser("~/.config/systemd/user"); mine = sorted(f for f in (os.listdir(d) if os.path.isdir(d) else []) if f.endswith(".service") and "@." not in f)
    up = float(read("/proc/uptime", "0").split()[0]); out = []
    for scope, names in (("user", mine), ("system", SYSTEM_UNITS)):
        if not names: continue
        c, o, _ = run("systemctl", *(["--user"] if scope == "user" else []), "show", *names, "-p", UNIT_KEYS)
        for b in o.strip().split("\n\n"):
            u = dict(l.split("=", 1) for l in b.splitlines() if "=" in l)
            if not u.get("Id") or u.get("LoadState") != "loaded": continue
            m = re.search(r"^anon (\d+)", read(f"/sys/fs/cgroup{u.get('ControlGroup') or '/none'}/memory.stat"), re.M); a = int(u.get("ActiveEnterTimestampMonotonic") or 0) / 1e6
            out.append({"id": u["Id"], "scope": scope, "description": u.get("Description"), "state": u.get("ActiveState"), "sub": u.get("SubState"), "enabled": u.get("UnitFileState") == "enabled",
                        "since": round(up - a) if a and u.get("ActiveState") == "active" else None, "mem": int(m[1]) if m else None, "restarts": int(u.get("NRestarts") or 0), "result": u.get("Result"), "cpu_ns": int(n) if (n := u.get("CPUUsageNSec", "")).isdigit() and int(n) < 1 << 63 else None})
    return out
def timers():
    out = []
    for scope in ("user", "system"):
        c, o, _ = run("systemctl", *(["--user"] if scope == "user" else []), "list-timers", "--all", "--output=json")
        try: out += [{"unit": t["unit"], "activates": t.get("activates"), "next": (t.get("next") or 0) // 1000000 or None, "last": (t.get("last") or 0) // 1000000 or None, "scope": scope} for t in json.loads(o or "[]")]
        except (ValueError, KeyError, TypeError): pass
    return out
