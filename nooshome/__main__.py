"""Command line. Everything that widens access is done here, by someone with a shell, never in the browser."""
import argparse, getpass, ipaddress, json, os, re, secrets, shutil, signal, sqlite3, subprocess, sys, tempfile, threading, time
from . import __version__, backup, helper, i18n
from .actions import Actions
from .auth import Auth
from .config import Config, write_private
from .db import Store
def web_dir():
    from .web import WEB
    return WEB
def out(s): print(i18n.pick(s) if isinstance(s, str) else s, flush=True)
def store(cfg): return Store(os.path.join(cfg.dir, "nooshome.db"))
def policy_file(cfg): return os.path.join(os.path.dirname(cfg.helper_socket), "policy.json")
def policy(cfg):
    try:
        with open(policy_file(cfg)) as f: return json.load(f)
    except FileNotFoundError: return {"containers": [], "units": [], "stacks": {}, "power": False}      # "desk" is added when it is first used
def app(cfg, demo=False):
    from . import web
    from .hub import Hub
    db = store(cfg); auth = Auth(db)
    if db.kv("installed") is None: db.set_kv("installed", int(time.time()))
    if demo:
        from .demo import DemoCloud, DemoHelper, DemoSource, fill
        from . import tokens
        if not db.ids: fill(db)
        tokens.demo(db); cfg.data["bots"] = [{"unit": "family-bot.service", "name": "Demo family bot", "tokens": {"type": "jsonl", "path": ""}}]
        hub = Hub(cfg, db, DemoHelper(), DemoSource()); hub.clouds = {"studio": DemoCloud(0), "club": DemoCloud(1)}
        hub.tokens.left = {"Demo": {"name": "Demo plan", "used_by": ["Demo family bot"], "total": 50_000_000, "left": 31_000_000, "ends": int(time.time()) + 27 * 86400, "t": int(time.time()), "error": None}}
    else: hub = Hub(cfg, db)
    return web.App(cfg, db, auth, hub, Actions(hub, auth))
def serve(cfg, port=None, demo=False):
    from . import web
    a = app(cfg, demo); l = cfg["listen"]; port = port or l["port"]
    if not ipaddress.ip_address(l["host"]).is_loopback: sys.exit("listen.host must be a loopback address; use 'nooshome lan enable' for the network")
    servers = [web.Server(a, (l["host"], port), ["127.0.0.1", "localhost", "[::1]", *cfg["hosts"]])]
    n, g = cfg["lan"], cfg["agents"]
    def agents():
        """The address may not exist yet, for example while a VPN starts. The console itself must not wait for it."""
        said = False
        while not a.hub.stop.is_set():
            try: s = web.AgentServer(a, (g["address"], g["port"]), web.tls_context(os.path.join(cfg.dir, "agents.crt"), os.path.join(cfg.dir, "agents.key"))); break
            except OSError as e:
                if not said: print("agent port:", type(e).__name__, e.strerror, "- trying again every 10 s", file=sys.stderr); said = True
                a.hub.stop.wait(10)
        else: return
        servers.append(s); s.serve_forever()
    if n["enabled"] and not demo: a.lan_start()
    door = None
    if cfg["bot"]["enabled"] and not demo:
        from . import gate
        door = gate.serve(a); servers.append(door)
    a.hub.start(); threads = [threading.Thread(target=s.serve_forever, daemon=True) for s in servers]
    if not demo: threads.append(threading.Thread(target=a.lan_keep, daemon=True))
    if g["enabled"] and not demo: threads.append(threading.Thread(target=agents, daemon=True))
    for t in threads: t.start()
    out(f"NoosHome {__version__}{' DEMO' if demo else ''}: http://{l['host']}:{port}")
    if a.auth.needs_owner() and demo: out("Mã tạo Owner / owner code: " + a.auth.setup_code())
    elif a.auth.needs_owner(): out("Chưa có Owner. Chạy: nooshome setup-code")
    done = threading.Event()
    for s in (signal.SIGTERM, signal.SIGINT): signal.signal(s, lambda *_: done.set())
    done.wait(); a.lan_stop(); [s.shutdown() for s in servers]; a.hub.close()
def main():
    p = argparse.ArgumentParser(prog="nooshome"); p.add_argument("--data", help="data directory (default: NOOSHOME_DATA or ~/.local/share/nooshome)"); s = p.add_subparsers(dest="cmd", required=True)
    x = s.add_parser("serve", help="run the web server and collector"); x.add_argument("--port", type=int)
    x = s.add_parser("demo", help="made-up data in a separate folder"); x.add_argument("--port", type=int, default=8786); x.add_argument("--keep", help="folder to keep the demo database in")
    s.add_parser("term", help="run the process that owns the terminals"); x = s.add_parser("terminal", help="a shell in the browser for the Owner, off by default"); x.add_argument("state", choices=["enable", "disable"])
    s.add_parser("portal-run", help="run the process that builds and runs members' apps"); x = s.add_parser("portal", help="members' apps through a portal on the internet, off by default"); x.add_argument("state", choices=["enable", "disable", "key"], help="key: print the shared key, for a pipe into the portal's settings"); x.add_argument("--url")
    x = s.add_parser("cloudflare", help="Cloudflare accounts for the web page and the Telegram bot"); x.add_argument("what", choices=["link", "add", "remove"], help="link: where to make a token; add: read it from standard input"); x.add_argument("name", nargs="?")
    s.add_parser("bot-run", help="run the Telegram bot"); x = s.add_parser("bot", help="Telegram bot, off by default"); x.add_argument("state", choices=["enable", "disable", "token", "profile", "agent-on", "agent-off"], help="agent-on: let messages start Claude Code on this machine, which reads freely and changes things only after you press a button; token: read the bot's token from standard input; profile: set its commands, description and picture"); x.add_argument("--chat", help="your own Telegram id; the bot answers nobody else")
    x = s.add_parser("noospire", help="extra page about NoosPire containers, off by default"); x.add_argument("state", choices=["enable", "disable"])
    s.add_parser("helper", help="run the helper that may use Docker"); s.add_parser("setup-code", help="one-time code for the first Owner"); s.add_parser("backup"); s.add_parser("check", help="read-only look at this machine"); s.add_parser("cost", help="storage used per day")
    x = s.add_parser("verify"); x.add_argument("file"); x = s.add_parser("restore"); x.add_argument("file"); x.add_argument("folder")
    for c in ("allow", "deny"): x = s.add_parser(c, help="edit the helper's allow list"); x.add_argument("kind", choices=["container", "unit", "stack", "power", "desk"]); x.add_argument("name", nargs="?", default=""); x.add_argument("--file")
    for c, d in (("lan", 8788), ("agents", 8789)): x = s.add_parser(c, help="network port, off by default"); x.add_argument("state", choices=["enable", "disable"]); x.add_argument("--address"); x.add_argument("--port", type=int, default=d); x.add_argument("--allow", action="append", default=[])
    x = s.add_parser("host-name", help="allow one more host name, such as a VPN name"); x.add_argument("name"); x = s.add_parser("reset-password"); x.add_argument("name")
    x = s.add_parser("watch-backup"); x.add_argument("name"); x.add_argument("path"); x.add_argument("--hours", type=float, default=48); x.add_argument("--min-bytes", type=int, default=1024)
    a = p.parse_args()
    if a.cmd == "demo":
        d = a.keep or tempfile.mkdtemp(prefix="nooshome-demo-")
        try: return serve(Config(d), a.port, True)
        finally:
            if not a.keep: shutil.rmtree(d, ignore_errors=True)
    if a.cmd == "verify":
        try: return out(json.dumps(backup.verify(a.file)))
        except backup.BackupError as e: sys.exit(i18n.pick(str(e)))
    if a.cmd == "restore":
        try: r = backup.restore(a.file, a.folder); return out(f"Đã phục hồi vào {a.folder}: {json.dumps(r)}")
        except backup.BackupError as e: sys.exit(i18n.pick(str(e)))
    cfg = Config(a.data)
    if a.cmd == "serve": serve(cfg, a.port)
    elif a.cmd == "helper":
        srv = helper.serve(cfg.helper_socket, os.path.dirname(cfg.helper_socket)); done = threading.Event()
        for g in (signal.SIGTERM, signal.SIGINT): signal.signal(g, lambda *_: done.set())
        threading.Thread(target=srv.serve_forever, daemon=True).start(); out("helper: " + cfg.helper_socket); done.wait(); os.unlink(cfg.helper_socket)
    elif a.cmd == "term":
        from . import term
        f = term.path(cfg); srv = term.serve(f); done = threading.Event()
        for g in (signal.SIGTERM, signal.SIGINT): signal.signal(g, lambda *_: done.set())
        threading.Thread(target=srv.serve_forever, daemon=True).start(); out("term: " + f); done.wait(); srv.terms.close(); os.unlink(f)
    elif a.cmd == "portal-run":
        from . import portal
        os.umask(0o077)
        if not cfg["portal"]["enabled"] or not cfg.secret("portal_key"): sys.exit("portal is off: nooshome portal enable --url https://...")
        try: portal.portal_url(cfg["portal"]["url"]); r = portal.Runner(cfg)
        except helper.Refused as e: sys.exit(i18n.pick(str(e)))
        srv = portal.serve(cfg, r); done = threading.Event()
        for g in (signal.SIGTERM, signal.SIGINT): signal.signal(g, lambda *_: done.set())
        threading.Thread(target=srv.serve_forever, daemon=True).start(); r.start(); out("portal: " + portal.path(cfg)); done.wait(); r.close(); os.unlink(portal.path(cfg))
    elif a.cmd == "portal":
        from . import portal
        if a.state == "key":
            k = cfg.secret("portal_key") or sys.exit("no key yet: nooshome portal enable --url https://...")
            sys.stdout.write(k + ("\n" if sys.stdout.isatty() else "")); return
        unit = lambda *v: subprocess.run(["systemctl", "--user", *v, "nooshome-portal"]).returncode
        if a.state == "enable":
            try: portal.portal_url(a.url or cfg["portal"]["url"])
            except helper.Refused as e: sys.exit("--url: " + i18n.pick(str(e)))
            if not cfg.secret("portal_key"): cfg.set_secret("portal_key", secrets.token_urlsafe(48))
            cfg.update({"portal": {"enabled": True, "url": (a.url or cfg["portal"]["url"]).rstrip("/")}}); r = unit("enable") or unit("restart")
        else:
            cfg.update({"portal": {"enabled": False}}); r = unit("disable", "--now")
            try: portal.Runner(cfg).stop_all()
            except (helper.Refused, portal.Later) as e: out(str(e)); r = r or 1
        out(("on" if a.state == "enable" else "off") + "\nKhởi động lại NoosHome để áp dụng. / Restart NoosHome to apply."); sys.exit(r)
    elif a.cmd == "bot-run":
        from . import bot
        if not cfg["bot"]["enabled"] or not cfg.secret("telegram_token") or not cfg["notify"]["telegram"]["chat"]: sys.exit("the bot is off: nooshome bot token, then nooshome bot enable --chat ID")
        os.umask(0o077); b = bot.Bot(cfg); done = threading.Event()
        for g in (signal.SIGTERM, signal.SIGINT): signal.signal(g, lambda *_: done.set())
        b.start(); out("bot: on"); done.wait(); b.close(); os._exit(0)      # a long poll may still be waiting for an answer
    elif a.cmd == "bot":
        from . import bot
        if a.state == "token":
            k = (getpass.getpass("Token: ") if sys.stdin.isatty() else sys.stdin.readline()).strip()
            if not re.fullmatch(r"\d{6,12}:[\w-]{30,}", k): sys.exit("this does not look like a bot token")
            try: me = bot.Telegram(k)("getMe")
            except bot.TgError as e: sys.exit(f"Telegram: {e}")
            cfg.set_secret("telegram_token", k); cfg.update({"notify": {"telegram": {"token_file": ""}}}); return out(f"@{me['username']}")
        if a.state == "profile":
            try: bot.profile(bot.Telegram(cfg.secret("telegram_token")), os.path.join(web_dir(), "bot-avatar.jpg")); return out("ok")
            except bot.TgError as e: sys.exit(f"Telegram: {e}")
        unit = lambda *v: subprocess.run(["systemctl", "--user", *v, "nooshome-bot"]).returncode
        if a.state.startswith("agent-"):
            on = a.state == "agent-on"; c = os.path.expanduser(cfg["bot"]["agent"]["command"])
            if on and not os.access(c, os.X_OK): sys.exit(f"Claude Code was not found at {c}: set bot.agent.command in config.json")
            cfg.update({"bot": {"agent": {"enabled": on}}}); return unit("try-restart")
        if a.state == "enable":
            if a.chat and not a.chat.isdigit(): sys.exit("--chat is a number: your own Telegram id")
            if not cfg.secret("telegram_token") or not (a.chat or cfg["notify"]["telegram"]["chat"]): sys.exit("first: nooshome bot token; then: nooshome bot enable --chat ID")
            cfg.update({"bot": {"enabled": True}, "notify": {"telegram": {"enabled": True, **({"chat": a.chat} if a.chat else {})}}}); r = unit("enable", "--now")
        else: cfg.update({"bot": {"enabled": False}}); r = unit("disable", "--now")
        out(("on" if a.state == "enable" else "off") + "\nKhởi động lại NoosHome để áp dụng. / Restart NoosHome to apply."); sys.exit(r)
    elif a.cmd == "cloudflare":
        from . import cloud
        c = cfg["cloudflare"]["names"]
        if a.what == "link": return out(f"Xem và quay lại bản cũ / view and roll back:\n{cloud.link()}\n\nChỉ xem / view only:\n{cloud.link(False)}\n\nTạo xong thì / then: nooshome cloudflare add TÊN")
        if not re.fullmatch(r"[a-z0-9-]{1,20}", a.name or ""): sys.exit("a short name is needed: a-z, 0-9 and -")
        if a.what == "add":
            k = (getpass.getpass("Token: ") if sys.stdin.isatty() else sys.stdin.readline()).strip()
            if not re.fullmatch(r"[\w-]{30,120}", k): sys.exit("this does not look like a Cloudflare token")
            try: l = cloud.Cloud(k).accounts()
            except helper.Refused as e: sys.exit(i18n.pick(str(e)))
            if not l: sys.exit("this token sees no account")
            cfg.set_secret("cf:" + a.name, k); cfg.update({"cloudflare": {"names": [*[x for x in c if x != a.name], a.name]}}); out("OK: " + ", ".join(x["name"] for x in l))
        else: cfg.set_secret("cf:" + a.name, ""); cfg.update({"cloudflare": {"names": [x for x in c if x != a.name]}}); out("OK")
        subprocess.run(["systemctl", "--user", "try-restart", "nooshome", "nooshome-bot"])
    elif a.cmd == "noospire": cfg.update({"noospire": a.state == "enable"}); out("Khởi động lại NoosHome để áp dụng. / Restart NoosHome to apply.")
    elif a.cmd == "terminal":
        on = a.state == "enable"; cfg.update({"terminal": {"enabled": on}}); r = subprocess.run(["systemctl", "--user", "enable" if on else "disable", "--now", "nooshome-term"]).returncode
        out(("on" if on else "off") + "\nKhởi động lại NoosHome để áp dụng. / Restart NoosHome to apply."); sys.exit(r)
    elif a.cmd == "setup-code": out(Auth(store(cfg)).setup_code())
    elif a.cmd == "backup": f = backup.create(cfg, store(cfg), policy_file(cfg)); out(f"{f}: {json.dumps(backup.verify(f))}")
    elif a.cmd in ("allow", "deny"):
        q = policy(cfg); on = a.cmd == "allow"
        if a.kind == "power": q["power"] = on
        elif not a.name: sys.exit("name?")
        elif a.kind == "stack":
            if on and not (a.file and os.path.isabs(a.file) and os.path.isfile(a.file)): sys.exit("--file needs the full path of a Compose file")
            q["stacks"].update({a.name: {"file": a.file}}) if on else q["stacks"].pop(a.name, None)
        elif a.kind == "desk":
            d = q.setdefault("desk", {})
            if not on: d.pop(a.name, None)
            elif a.file:
                with open(a.file) as f: d[a.name] = json.load(f)
                try: [helper.argv(v["run"]) for v in d[a.name]["do"].values()]
                except (helper.Refused, KeyError, TypeError, AttributeError): sys.exit('the file must look like {"name": "...", "do": {"on": {"name": "...", "run": ["program", "argument"]}}}')
            elif a.name in helper.DESK: d[a.name] = True
            else: sys.exit(f"--file is needed; built in: {', '.join(helper.DESK)}")
        else: k = a.kind + "s"; q[k] = sorted(set(q[k]) | {a.name}) if on else [n for n in q[k] if n != a.name]
        os.makedirs(os.path.dirname(policy_file(cfg)), mode=0o700, exist_ok=True); write_private(policy_file(cfg), json.dumps(q, indent=1)); out(json.dumps(q, ensure_ascii=False))
    elif a.cmd in ("lan", "agents"):
        if a.state == "disable": cfg.update({a.cmd: {"enabled": False}}); return out("off")
        try: ip = ipaddress.ip_address(a.address or ""); nets = [str(ipaddress.ip_network(n)) for n in a.allow]
        except ValueError as e: sys.exit(f"--address / --allow: {e}")
        if ip.is_unspecified or ip.is_global: sys.exit("--address must be one address of this machine inside your own network")
        if a.cmd == "lan" and not nets: sys.exit("--allow needs at least one network, such as 192.168.1.0/24")
        from .agents import fingerprint, make_cert
        crt = os.path.join(cfg.dir, a.cmd + ".crt")
        make_cert(cfg.dir, a.cmd, [str(ip)])
        with open(os.path.join(cfg.dir, a.cmd + ".addr"), "w") as f: f.write(str(ip))
        cfg.update({a.cmd: {"enabled": True, "address": str(ip), "port": a.port, **({"allow": nets} if a.cmd == "lan" else {})}}); out(f"https://{ip}:{a.port}  SHA-256 {fingerprint(crt)}\nKhởi động lại NoosHome để áp dụng. / Restart NoosHome to apply.")
    elif a.cmd == "host-name": cfg.update({"hosts": sorted({*cfg["hosts"], a.name.lower()})}); out(json.dumps(cfg["hosts"]))
    elif a.cmd == "reset-password":
        from .auth import hash_password
        pw = getpass.getpass("New password: "); db = store(cfg)
        if len(pw) < 10: sys.exit("10+")
        u = db.one("SELECT id FROM users WHERE name=?", (a.name,)) or sys.exit("no such account"); db.run("UPDATE users SET pw=? WHERE id=?", (hash_password(pw), u["id"])); db.run("DELETE FROM sessions WHERE user_id=?", (u["id"],)); out("ok")
    elif a.cmd == "watch-backup": cfg.update({"backup_watch": [w for w in cfg["backup_watch"] if w["name"] != a.name] + [{"name": a.name, "path": a.path, "max_age_h": a.hours, "min_bytes": a.min_bytes}]}); out(json.dumps(cfg["backup_watch"], ensure_ascii=False))
    elif a.cmd == "cost":
        db = store(cfg); n = db.one("SELECT count(*) n, min(t) a, max(t) b FROM raw"); d = max(1, (n["b"] or 0) - (n["a"] or 0)) / 86400; out(json.dumps({"db_bytes": db.size(), "raw_rows": n["n"], "days": round(d, 3), "raw_rows_per_day": round(n["n"] / d)}))
    elif a.cmd == "check":
        from . import host, net
        f = host.facts(); m = host.parse_meminfo(host.read("/proc/meminfo")); d, g = host.default_route(); gb = lambda n: f"{n / 1e9:.1f} GB"
        out(f"Máy: {f['hostname']}, {f['os']}, {f['cores']} luồng\nRAM khả dụng: {gb(m['available'])} / {gb(m['total'])}, swap dùng {gb(m['swap_used'])}"); [out(f"Ổ {x['mount']}: {x['pct']} %") for x in host.disks()]
        out(f"Router {g}: {net.ping(g) if g else '–'}"); out("DNS UDP: " + str(net.dns_query("127.0.0.1", "example.com")) + "\nDNS TCP: " + str(net.dns_query("127.0.0.1", "example.com", proto="tcp"))); [out(f"Lắng nghe {x['proto']} {x['address']}:{x['port']} ({x['scope']})") for x in host.sockets()]
        try: out(f"Docker: {helper.Docker()('GET', '/version')['Version']}")
        except helper.Refused as e: out(str(e))
if __name__ == "__main__":
    try: main()
    except KeyboardInterrupt: pass
