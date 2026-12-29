"""What is being worked on right now: Claude sessions, programs in terminals, and who is connected from elsewhere.
Read from /proc and from the small status files Claude Code keeps. Conversations are never read."""
import glob, json, os, re, time
from . import host
from .redact import redact

SHELLS = {"bash", "zsh", "fish", "sh", "dash", "tmux: client", "tmux", "screen", "login", "setsid", "systemd-run", "sudo", "su"}
AGENTS = {"claude": "Claude Code", "codex": "Codex", "gemini": "Gemini CLI", "aider": "Aider", "opencode": "OpenCode"}
def table(root="/proc"):
    """{pid: {ppid, pgrp, tty, front, name, ticks, start}} for every process with a terminal, and every agent."""
    out = {}
    for d in os.listdir(root):
        if not d.isdigit(): continue
        s = host.read(f"{root}/{d}/stat")
        if not s: continue
        name, f = s[s.index("(") + 1:s.rindex(")")], s[s.rindex(")") + 2:].split()
        out[int(d)] = {"pid": int(d), "name": name, "ppid": int(f[1]), "pgrp": int(f[2]), "tty": int(f[4]), "front": int(f[5]), "ticks": int(f[11]) + int(f[12]), "start": int(f[19])}
    return out
def tty_name(n):
    major, minor = n >> 8 & 0xfff, n & 0xff | n >> 12 & 0xfff00
    return f"pts/{(major - 136) * 256 + minor}" if 136 <= major <= 143 else f"tty{minor}" if major == 4 else None
def sessions(folder):
    """Claude Code's own list of open sessions: {pid: {name, status, t}}."""
    out = {}
    for f in glob.glob(os.path.join(folder, "*.json")):
        try:
            with open(f) as h: d = json.load(h)
            out[int(d["pid"])] = {"title": redact(str(d.get("name") or ""))[:120], "status": d.get("status") if d.get("status") in ("busy", "idle", "waiting", "shell") else None, "t": int(d.get("statusUpdatedAt") or d.get("updatedAt") or 0) // 1000 or None}
        except (OSError, ValueError, KeyError, TypeError): pass
    return out
def remote(text):
    """`ss -Htn state established` lines -> connections that came in to SSH: [{ip, port}]"""
    out = []
    for l in text.splitlines():
        m = re.match(r"\s*\d+\s+\d+\s+(\S+):(\d+)\s+(\S+):(\d+)", l)
        if m and m[2] == "22": out.append({"ip": m[3].strip("[]").removeprefix("::ffff:"), "port": int(m[4])})
    return out

class Working:
    def __init__(self, folder=None, root="/proc"): self.folder, self.root, self.prev, self.t = folder or os.path.expanduser("~/.claude/sessions"), root, {}, 0
    def _look(self, pid, what):
        try: return os.readlink(f"{self.root}/{pid}/{what}")
        except OSError: return None
    def sample(self, ssh=None):
        now, tab, known = time.time(), table(self.root), sessions(self.folder); tick = os.sysconf("SC_CLK_TCK"); up = float((host.read(self.root + "/uptime") or "0").split()[0]); dt = now - self.t; kids = {}
        for p in tab.values(): kids.setdefault(p["ppid"], []).append(p["pid"])
        def tree(pid):
            seen, todo = [], [pid]
            while todo: x = todo.pop(); seen.append(x); todo += [k for k in kids.get(x, []) if k not in seen]
            return seen
        def row(p, kind):
            l = tree(p["pid"]); used = sum(max(0, tab[x]["ticks"] - self.prev.get((x, tab[x]["start"]), tab[x]["ticks"])) for x in l)
            cmd = redact(host.read(f"{self.root}/{p['pid']}/cmdline").replace("\0", " ").strip())
            return {"pid": p["pid"], "kind": kind, "name": AGENTS.get(p["name"], p["name"]), "cwd": self._look(p["pid"], "cwd"), "command": cmd[:200], "seconds": max(0, round(up - p["start"] / tick)), "tty": tty_name(p["tty"]) if p["tty"] else None,
                    "cpu": round(100 * used / tick / dt, 1) if (p["pid"], p["start"]) in self.prev and dt > .5 else None, "children": len(l) - 1}
        agents, inside, jobs = [], set(), []
        for p in tab.values():
            if p["name"] in AGENTS and tab.get(p["ppid"], {}).get("name") != p["name"] and (p["tty"] or p["pid"] in known): agents.append({**row(p, "agent"), **(known.get(p["pid"]) or {"title": "", "status": None, "t": None})}); inside.update(tree(p["pid"]))
        for p in tab.values():                              # the program in front of each terminal, unless it is only a shell waiting for input
            if p["pid"] in inside or not (tty_name(p["tty"]) or "").startswith("pts") or p["pgrp"] != p["front"] or p["pid"] != p["pgrp"]: continue
            if p["name"] in SHELLS:
                k = [c for c in kids.get(p["pid"], []) if tab[c]["pgrp"] == p["pgrp"] and c not in inside and tab[c]["name"] not in SHELLS]
                if not k or p["pid"] in {tab[a["pid"]]["ppid"] for a in agents}: continue
                p = tab[k[0]]
            jobs.append(row(p, "job"))
        self.prev, self.t = {(p["pid"], p["start"]): p["ticks"] for p in tab.values()}, now
        return {"t": int(now), "agents": sorted(agents, key=lambda x: (x["status"] != "busy", x["seconds"])), "jobs": sorted(jobs, key=lambda x: x["seconds"])[:40], "ssh": remote(host.run("ss", "-Htn", "state", "established")[1] if ssh is None else ssh)}

def demo():
    n = int(time.time()); r = lambda **k: {"kind": "agent", "pid": 0, "tty": "pts/1", "children": 2, "command": "", "title": "", "status": None, "t": None, **k}
    return {"t": n, "agents": [r(pid=4101, name="Claude Code", title="Demo: fix the photo album", status="busy", t=n - 40, cwd="/home/demo/album", seconds=5400, cpu=12.5), r(pid=4102, name="Claude Code", title="Demo: write the guide", status="idle", t=n - 900, cwd="/home/demo/guide", seconds=9000, cpu=.2)],
            "jobs": [r(kind="job", pid=4203, name="npm", command="npm run dev", cwd="/home/demo/album", seconds=5000, cpu=3.1)], "ssh": [{"ip": "100.64.0.7", "port": 50122}]}
