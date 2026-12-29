"""Which ports are open on this machine, which program opened each one, what for, and who could reach it. Nothing is probed: the kernel's own list is read."""
import os, re, time
from . import host
from .i18n import L
MULTICAST = re.compile(r"^(22[4-9]|23\d)\.|^ff", re.I)
S = {   # (unit or program, port or None) -> purpose; the first match wins
 ("AdGuardHome", 53): L("Trả lời DNS và chặn quảng cáo", "Answers DNS and blocks ads"), ("AdGuardHome", None): L("Trang quản trị AdGuard Home", "AdGuard Home admin page"),
 ("systemd-resolved", None): L("Bộ phân giải DNS có sẵn của Ubuntu", "Ubuntu's built-in DNS resolver"), ("ssh", None): L("Đăng nhập máy từ xa bằng SSH", "Remote login over SSH"),
 ("gnome-remote-desktop", None): L("Điều khiển màn hình từ xa (RDP) của Ubuntu", "Ubuntu's remote desktop (RDP)"), ("rustdesk", None): L("Điều khiển máy từ xa bằng RustDesk", "Remote control with RustDesk"),
 ("tailscaled", 41641): L("Đường nối VPN Tailscale", "Tailscale VPN link"), ("tailscaled", None): L("Trang riêng mở qua Tailscale, hoặc cổng nội bộ của nó", "A private page served over Tailscale, or its internal port"),
 ("app-dev.lizardbyte.app.Sunshine", 47990): L("Trang cài đặt Sunshine", "Sunshine settings page"), ("app-dev.lizardbyte.app.Sunshine", None): L("Sunshine gửi màn hình cho Moonlight", "Sunshine streams the screen to Moonlight"),
 ("nooshome", None): L("Trang NoosHome này", "This NoosHome page"), ("tram", None): L("Trang Local Host cũ", "The older Local Host page"),
 ("avahi-daemon", None): L("Tìm thiết bị trong mạng nhà (mDNS)", "Finds devices at home (mDNS)"), ("cups", None): L("Máy in", "Printing"), ("chrony", None): L("Đồng bộ giờ", "Clock sync"),
 ("gvfs-daemon", None): L("Trình quản lý file tìm máy Windows trong mạng", "The file manager looks for Windows machines"), ("adb", None): L("Nối điện thoại Android để gỡ lỗi (ADB)", "Android phone debugging (ADB)"),
 ("chrome", 5353): L("Chrome tìm TV và loa để truyền hình", "Chrome looks for TVs and speakers to cast to"), ("claude", None): L("Claude Code, chỉ dùng trong máy", "Claude Code, used inside this machine")}

def purpose(unit, app, port):
    names = [re.sub(r"\.(service|socket|scope)$", "", unit or ""), app or ""]
    for (n, p), why in S.items():
        if n in names and p in (port, None): return why
def scope(addr, dev, cards):
    if addr in ("*", "0.0.0.0", "::"): return "all"
    if addr.startswith("127.") or addr == "::1": return "loopback"
    if host.scope_of(addr) == "vpn" or dev.startswith("tailscale"): return "vpn"
    return "lan" if addr in cards or dev in cards else "docker"
def parse(text, cards):
    out = []
    for l in text.splitlines():
        f = l.split()
        if len(f) < 6: continue
        a, _, p = f[4].rpartition(":"); addr, _, dev = a.partition("%"); addr = addr.strip("[]"); dev = dev.strip("]")
        if not p.isdigit() or MULTICAST.match(addr): continue
        u = re.search(r'users:\(\("([^"]+)",pid=(\d+)', l); g = re.search(r"cgroup:(\S+)", l); unit = re.findall(r"/([^/]+\.(?:service|socket|scope))(?=/|$)", g[1]) if g else []; unit = unit[-1] if unit else ""
        out.append({"proto": f[0], "port": int(p), "address": addr, "scope": scope(addr, dev, cards), "app": u[1] if u else "", "pid": int(u[2]) if u else None, "unit": "" if re.match(r"user@\d+\.service$", unit) else unit, "user": "--user" if g and "/user@" in g[1] else ""})
    return out
def started(pid):
    s = host.read(f"/proc/{pid}/stat")
    return int(time.time() - float(host.read("/proc/uptime").split()[0]) + int(s[s.rindex(")") + 2:].split()[19]) / os.sysconf("SC_CLK_TCK")) if s else None
class Ports:
    def __init__(self): self.units = {}
    def unit(self, name, user):
        """Main process and description. systemd tells this to everyone, root's services included."""
        k = (name, user); t, v = self.units.get(k, (0, None))
        if time.time() - t > 300 or (v[0] and not os.path.exists(f"/proc/{v[0]}")):
            o = dict(l.split("=", 1) for l in host.run("systemctl", *([user] if user else []), "show", name, "-p", "MainPID,Description")[1].splitlines() if "=" in l); v = (int(o.get("MainPID") or 0) or None, o.get("Description", "")); self.units[k] = (time.time(), v)
        return v
    def sample(self, containers=(), cards=(), text=None):
        rows = {}; published = {(p[1], p[3]): (c["name"], p[2]) for c in containers for p in c.get("ports") or [] if p[1]}
        for s in parse(host.run("ss", "-HlntupeO")[1] if text is None else text, set(cards)):
            main, about = self.unit(s["unit"], s["user"]) if s["unit"].endswith((".service", ".socket")) and text is None else (None, "")
            box = published.get((s["port"], s["proto"])) if s["unit"] == "docker.service" or s["app"] == "docker-proxy" else None
            why = L(f"Container {box[0]}, cổng trong {box[1]}", f"Container {box[0]}, inner port {box[1]}") if box else purpose(s["unit"], s["app"], s["port"]) or about or None
            who = re.sub(r"\.(service|socket)$", "", s["unit"]) if s["unit"].endswith((".service", ".socket")) else s["app"]; temp = s["proto"] == "udp" and s["port"] >= 32768 and s["port"] != 41641
            r = rows.setdefault((s["proto"], 0 if temp else s["port"], who), {"proto": s["proto"], "port": s["port"], "ports": [], "temp": temp, "name": who, "program": s["app"], "pid": s["pid"] or main, "unit": s["unit"], "why": why, "container": box and box[0], "addresses": [], "scopes": []})
            for k, v in (("ports", s["port"]), ("addresses", s["address"]), ("scopes", s["scope"])):
                if v not in r[k]: r[k].append(v)
        for r in rows.values(): r["ports"].sort(); r["since"] = started(r["pid"]) if r["pid"] else None; r["wifi"] = bool({"all", "lan"} & set(r["scopes"]))
        return sorted(rows.values(), key=lambda r: (not r["wifi"], r["temp"], r["proto"], r["port"]))
def firewall():
    m = re.search(r"^ENABLED=(\w+)", host.read("/etc/ufw/ufw.conf"), re.M); return None if not m else m[1].lower() == "yes"
