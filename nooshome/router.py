"""Router adapters. Each one says what it can read and write; nothing is assumed."""
import http.client, json, re, time, urllib.parse
from .i18n import L

class RouterError(Exception): pass
class ManualRouter:
    kind = "manual"
    def __init__(self, cfg): self.cfg = cfg
    def capabilities(self): return {"read": ["dhcp_dns"] if self.cfg.get("dhcp_dns") else [], "write": []}
    def snapshot(self): return {"t": int(time.time()), "source": "manual", "wan": None, "leases": [], "clients": [], "dhcp_dns": self.cfg.get("dhcp_dns") or []}
class OpenWrtRouter:
    """ubus over HTTP (rpcd + uhttpd-mod-ubus). What works depends on the rights of the account used."""
    kind = "openwrt"; ZERO = "0" * 32
    def __init__(self, cfg, password=""): self.cfg, self.pw, self.sid, self.n = cfg, password, None, 0; self.u = urllib.parse.urlsplit(cfg["url"])
    def _rpc(self, sid, obj, method, args):
        self.n += 1; c = (http.client.HTTPSConnection if self.u.scheme == "https" else http.client.HTTPConnection)(self.u.hostname, self.u.port, timeout=6)
        try: c.request("POST", "/ubus", json.dumps({"jsonrpc": "2.0", "id": self.n, "method": "call", "params": [sid, obj, method, args]}), {"Content-Type": "application/json"}); r = json.loads(c.getresponse().read(2_000_000))
        except (OSError, ValueError, http.client.HTTPException): raise RouterError(L("Router không trả lời", "The router does not answer"))
        finally: c.close()
        if "error" in r: return r["error"].get("code", -1), None
        x = r.get("result") or [-1]; return x[0], x[1] if len(x) > 1 else {}
    def call(self, obj, method, args=None):
        for again in (0, 1):
            if not self.sid:
                c, d = self._rpc(self.ZERO, "session", "login", {"username": self.cfg.get("user") or "root", "password": self.pw})
                if c or not d.get("ubus_rpc_session"): raise RouterError(L("Router không nhận tên hoặc mật khẩu", "The router refused the name or password"))
                self.sid = d["ubus_rpc_session"]
            c, d = self._rpc(self.sid, obj, method, args or {})
            if c == -32002 or c == 6 and not again: self.sid = None; continue
            break
        if c: raise RouterError(L(f"Router từ chối {obj}.{method}", f"The router refused {obj}.{method}"))
        return d
    def capabilities(self): return {"read": ["wan", "leases", "wifi", "dhcp_dns"], "write": ["pause"] if self.cfg.get("allow_write") else []}
    def snapshot(self):
        o = {"t": int(time.time()), "source": "openwrt", "wan": None, "leases": [], "clients": [], "dhcp_dns": [], "errors": []}
        def part(f):
            try: f()
            except RouterError as e: o["errors"].append(str(e))
        def wan():
            w = self.call("network.interface.wan", "status"); dev = w.get("l3_device") or w.get("device"); s = self.call("network.device", "status", {"name": dev}).get("statistics", {}) if dev else {}
            o["wan"] = {"up": w.get("up"), "uptime": w.get("uptime"), "rx": s.get("rx_bytes"), "tx": s.get("tx_bytes"), "dns": w.get("dns-server") or []}
        def leases(): o["leases"] = [{"mac": x.get("macaddr", "").lower(), "ip": x.get("ipaddr"), "hostname": x.get("hostname") or "", "expires": x.get("expires")} for x in self.call("luci-rpc", "getDHCPLeases").get("dhcp_leases") or []]
        def opt():
            for x in self.call("uci", "get", {"config": "dhcp", "type": "dhcp"}).get("values", {}).values():
                for y in x.get("dhcp_option") or []:
                    if str(y).startswith("6,"): o["dhcp_dns"] += str(y).split(",")[1:]
        def wifi():
            for dev in self.call("iwinfo", "devices").get("devices") or []:
                ssid = self.call("iwinfo", "info", {"device": dev}).get("ssid") or ""
                for x in self.call("iwinfo", "assoclist", {"device": dev}).get("results") or []: o["clients"].append({"mac": x["mac"].lower(), "signal": x.get("signal"), "ssid": ssid, "link": "wifi", "rx": (x.get("rx") or {}).get("bytes"), "tx": (x.get("tx") or {}).get("bytes")})
        for f in (wan, leases, opt, wifi): part(f)
        return o
    def pause(self, mac):
        if not re.fullmatch(r"([0-9a-f]{2}:){5}[0-9a-f]{2}", mac): raise RouterError(L("MAC không hợp lệ", "Bad MAC address"))
        if "pause" not in self.capabilities()["write"]: raise RouterError(L("Chưa bật quyền ghi vào router", "Writing to the router is off"))
        sec = "nooshome_" + mac.replace(":", ""); self.call("uci", "add", {"config": "firewall", "type": "rule", "name": sec, "values": {"name": sec, "src": "lan", "dest": "wan", "src_mac": mac, "proto": "all", "target": "REJECT", "family": "any"}}); self._apply(); return sec
    def resume(self, sec):
        if not re.fullmatch(r"nooshome_[0-9a-f]{12}", sec): raise RouterError(L("Rule không do NoosHome tạo", "Not a NoosHome rule"))
        self.call("uci", "delete", {"config": "firewall", "section": sec}); self._apply()
    def paused(self): return sorted(k for k in self.call("uci", "get", {"config": "firewall", "type": "rule"}).get("values", {}) if k.startswith("nooshome_"))
    def _apply(self): self.call("uci", "commit", {"config": "firewall"}); self.call("rc", "init", {"name": "firewall", "action": "reload"})
def make(cfg, password=""): return OpenWrtRouter(cfg, password) if cfg.get("type") == "openwrt" and cfg.get("url") else ManualRouter(cfg)
