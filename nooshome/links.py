"""Every web page this machine serves, with the addresses that open it. Only this machine's own open TCP ports are asked, one GET each, and again when the program restarts or after an hour."""
import http.client, json, re, ssl, time
from . import host
from .i18n import L
SKIP = {"ssh", "sshd", "gnome-remote-desktop", "rustdesk", "adb", "claude", "chrome", "systemd-resolved", "tailscaled"}      # not web pages, or listed from tailscale itself
KNOWN = {("AdGuardHome", None): "AdGuard Home", ("nooshome", None): "NoosHome", ("tram", None): "Local Host", ("cups", 631): L("Máy in (CUPS)", "Printers (CUPS)"), ("sunshine", 47990): "Sunshine"}
def web(address, port, timeout=2):
    """{"scheme","code","title"} when a web server answers there, else None. No redirects are followed."""
    for scheme in ("http", "https"):
        c = http.client.HTTPConnection(address, port, timeout=timeout) if scheme == "http" else http.client.HTTPSConnection(address, port, timeout=timeout, context=ssl._create_unverified_context())
        try:
            c.request("GET", "/", headers={"User-Agent": "NoosHome", "Accept": "text/html"}); r = c.getresponse(); kind = r.getheader("Content-Type") or ""
            body = r.read(65536).decode("utf-8", "replace") if "html" in kind else ""; m = re.search(r"<title[^>]*>([^<]{1,120})", body, re.I)
            if r.status == 400 and scheme == "http": continue                                       # a TLS port answers plain HTTP like this
            return {"scheme": scheme, "code": r.status, "title": m[1].strip() if m else ""}
        except (OSError, http.client.HTTPException, ValueError): continue
        finally: c.close()
    return None
def served(text):
    """`tailscale serve status --json` -> [{url, target, public}]"""
    try: d = json.loads(text or "{}")
    except ValueError: return []
    out = []
    for hp, w in (d.get("Web") or {}).items():
        name, _, port = hp.rpartition(":"); tls = ((d.get("TCP") or {}).get(port) or {}).get("HTTPS", True)
        for path, h in (w.get("Handlers") or {}).items():
            if h.get("Proxy"): out.append({"url": f"{'https' if tls else 'http'}://{name}{'' if port == ('443' if tls else '80') else ':' + port}{path}", "target": h["Proxy"], "public": bool((d.get("AllowFunnel") or {}).get(hp))})
    return out
class Links:
    def __init__(self, probe=web, serve=None): self.probe, self.cache = probe, {}; self.serve = serve or (lambda: host.run("tailscale", "serve", "status", "--json")[1])
    def ask(self, r, now):
        k = (r["port"], r["name"], r["pid"]); t, v = self.cache.get(k, (0, None))
        if now - t > 3600:
            a = next((x for x in r["addresses"] if x in ("*", "0.0.0.0", "::", "127.0.0.1")), None); v = self.probe("127.0.0.1" if a else r["addresses"][0], r["port"]); self.cache[k] = (now, v)
        return v
    def sample(self, rows, lan, vpn, now=None):
        """rows: from Ports. lan, vpn: this machine's own addresses there."""
        now = now or time.time(); out = []; shares = served(self.serve()); own = {"lan": lan, "vpn": vpn}
        live = [r for r in rows if r["proto"] == "tcp" and not r["temp"] and r["name"] not in SKIP and r["program"] not in SKIP]
        for r in live:
            w = self.ask(r, now); share = [s for s in shares if re.search(rf"^https?://(127\.0\.0\.1|localhost):{r['port']}(/|$)", s["target"])]
            if not w or r["name"].endswith("Sunshine") and r["port"] != 47990: continue             # its other ports speak Moonlight's own protocol
            u = lambda h: f"{w['scheme']}://{'[' + h + ']' if ':' in h else h}:{r['port']}/"; urls = []; everywhere = "all" in r["scopes"]
            if everywhere or "loopback" in r["scopes"]: urls.append({"where": "here", "url": u("localhost")})
            for s in ("lan", "vpn"):
                for ip in dict.fromkeys([a for a in own[s] if ":" not in a] if everywhere else [a for a in r["addresses"] if ":" not in a and a in own[s]]): urls.append({"where": s, "url": u(ip)})
            urls += [{"where": "internet" if s["public"] else "vpn", "url": s["url"]} for s in share]
            app = "sunshine" if r["name"].endswith("Sunshine") else r["name"]
            if urls: out.append({"name": r["container"] or KNOWN.get((app, r["port"])) or KNOWN.get((app, None)) or w["title"] or app, "title": w["title"], "why": r["why"], "port": r["port"], "program": app, "root": w["code"] not in (404, 410), "code": w["code"], "container": r["container"], "since": r["since"], "urls": urls})
        for s in shares:                                                                              # shared from a Unix socket, so no port of its own
            if s["target"].startswith("unix:"):
                n = s["target"].rsplit("/", 1)[-1].removesuffix(".sock"); out.append({"name": KNOWN.get((n, None)) or n, "title": "", "why": None, "port": None, "program": n, "root": True, "code": None, "container": None, "since": None, "urls": [{"where": "internet" if s["public"] else "vpn", "url": s["url"]}]})
        one = {}
        for x in out:                                                                                 # one page on two ports is one entry
            k = x["container"] or (x["program"], str(x["name"])); y = one.setdefault((k, x["root"], x["port"] if x["container"] else 0), x)
            if y is not x: y["urls"] += [u for u in x["urls"] if u not in y["urls"]]
        for x in one.values(): x["urls"].sort(key=lambda u: ("here", "lan", "vpn", "internet").index(u["where"]))
        out = list(one.values()); self.cache = {k: v for k, v in self.cache.items() if k in {(r["port"], r["name"], r["pid"]) for r in live}}
        return sorted(out, key=lambda x: (not x["root"], str(x["name"]).lower()))
