"""Network measurements made from this machine: DNS packets, HTTPS, TCP, ping, certificates."""
import http.client, ipaddress, secrets, socket, ssl, struct, time, urllib.parse
from .host import run
from .i18n import L

RCODE = {0: "NOERROR", 1: "FORMERR", 2: "SERVFAIL", 3: "NXDOMAIN", 4: "NOTIMP", 5: "REFUSED"}
def dns_build(name, qtype=1):
    qid = secrets.token_bytes(2); q = b"".join(bytes([len(x)]) + x for x in name.rstrip(".").encode("idna").split(b".")) + b"\0"
    return qid + b"\1\0\0\1\0\0\0\0\0\0" + q + struct.pack(">HH", qtype, 1)
def _skip(b, i):
    while True:
        n = b[i]
        if n == 0: return i + 1
        if n & 0xC0: return i + 2
        i += n + 1
def dns_parse(query, b):
    if len(b) < 12 or b[:2] != query[:2] or not b[2] & 0x80: raise ValueError("not an answer to this query")
    qd, an = struct.unpack(">HH", b[4:8]); i = 12; out = []
    for _ in range(qd): i = _skip(b, i) + 4
    for _ in range(an):
        i = _skip(b, i); t, _, ttl, n = struct.unpack(">HHIH", b[i:i + 10]); i += 10
        if t == 1 and n == 4: out.append(socket.inet_ntoa(b[i:i + 4]))
        elif t == 28 and n == 16: out.append(socket.inet_ntop(socket.AF_INET6, b[i:i + 16]))
        i += n
    return {"rcode": RCODE.get(b[3] & 15, str(b[3] & 15)), "answers": out, "truncated": bool(b[2] & 2)}
def dns_query(server, name, port=53, proto="udp", timeout=3, qtype=1):
    """A real DNS question. Returns ok=False with a reason instead of raising."""
    q = dns_build(name, qtype); t = time.time(); o = {"server": server, "port": port, "proto": proto, "name": name, "t": int(t)}
    try:
        fam = socket.AF_INET6 if ":" in server else socket.AF_INET
        with socket.socket(fam, socket.SOCK_DGRAM if proto == "udp" else socket.SOCK_STREAM) as s:
            s.settimeout(timeout); s.connect((server, port))
            if proto == "udp": s.send(q); b = s.recv(4096)
            else:
                s.sendall(struct.pack(">H", len(q)) + q); f = s.makefile("rb"); n = f.read(2)
                if len(n) < 2: raise ConnectionError("closed")
                b = f.read(struct.unpack(">H", n)[0])
        r = dns_parse(q, b); return {**o, **r, "ok": r["rcode"] in ("NOERROR", "NXDOMAIN"), "ms": round((time.time() - t) * 1000, 1)}
    except (TimeoutError, socket.timeout): e = "timeout"
    except ConnectionRefusedError: e = "refused"
    except (OSError, ConnectionError): e = "unreachable"
    except (ValueError, IndexError, struct.error, UnicodeError): e = "invalid"
    return {**o, "ok": False, "error": e, "ms": None, "answers": []}
def blocked(r): return bool(r.get("ok")) and (r["rcode"] == "NXDOMAIN" or bool(r["answers"]) and all(a in ("0.0.0.0", "::") for a in r["answers"]))

def ping(ip):
    try: ipaddress.ip_address(ip)
    except ValueError: return {"ok": False, "ms": None, "error": "address"}
    c, o, _ = run("ping", "-n", "-c1", "-W2", ip, timeout=4); m = o.rpartition("time=")[2].split()[0] if "time=" in o else None
    return {"ok": c == 0, "ms": float(m) if c == 0 and m else None, "error": None if c == 0 else "no reply"}
def tcp(target, timeout=4):
    h, _, p = target.rpartition(":"); t = time.time()
    try:
        with socket.create_connection((h.strip("[]"), int(p)), timeout): return {"ok": True, "ms": round((time.time() - t) * 1000, 1), "error": None}
    except (OSError, ValueError) as e: return {"ok": False, "ms": None, "error": type(e).__name__}
PAGE_MAX = 1_000_000
def https(url, timeout=6, keyword=""):
    """Fetch a page that the owner configured. No redirects are followed. The body is read only to look for a keyword, 1 MB at most, and is not kept."""
    u = urllib.parse.urlsplit(url); t = time.time(); o = {"ok": False, "ms": None, "code": None, "cert": None, "error": None}; c = None
    try:
        if u.scheme == "https":
            ctx = ssl.create_default_context(); c = http.client.HTTPSConnection(u.hostname, u.port, timeout=timeout, context=ctx)
        else: c = http.client.HTTPConnection(u.hostname, u.port, timeout=timeout)
        c.request("GET", (u.path or "/") + ("?" + u.query if u.query else ""), headers={"User-Agent": "nooshome-check"}); r = c.getresponse(); o["code"] = r.status
        if u.scheme == "https" and c.sock:
            e = c.sock.getpeercert().get("notAfter"); o["cert"] = int(ssl.cert_time_to_seconds(e)) if e else None
        o["ok"] = r.status < 400 or r.status in (401, 403)
        if keyword and o["ok"]:
            page, end = b"", time.time() + timeout
            while len(page) < PAGE_MAX and time.time() < end and (x := r.read1(65536)): page += x
            if keyword.encode() not in page: o["ms"] = round((time.time() - t) * 1000, 1); o["error"] = L(f"trang không có chữ “{keyword}”", f"the page does not contain “{keyword}”"); o["ok"] = False; return o
        o["ms"] = round((time.time() - t) * 1000, 1); o["error"] = None if o["ok"] else f"HTTP {r.status}"
    except ssl.SSLCertVerificationError as e: o["error"] = "certificate: " + (e.verify_message or "invalid")
    except (TimeoutError, socket.timeout): o["error"] = "timeout"
    except socket.gaierror: o["error"] = "dns"
    except (OSError, http.client.HTTPException) as e: o["error"] = type(e).__name__
    finally:
        if c: c.close()
    return o
def check(kind, target, keyword=""):
    if kind in ("http", "https"): return https(target, keyword=keyword)
    if kind == "tcp": return tcp(target)
    if kind == "dns":
        server, _, name = target.partition("/"); h, _, p = server.rpartition(":") if server.count(":") == 1 else (server, "", ""); r = dns_query(h or server, name or "example.com", int(p or 53)); return {"ok": r["ok"], "ms": r["ms"], "error": r.get("error")}
    return {"ok": False, "ms": None, "error": "kind"}
def wake(mac, cards, port=9):
    """Wake-on-LAN: the machine's MAC sixteen times, sent as a broadcast on each home network. `cards` is [(own address, prefix length)]."""
    m = bytes.fromhex(mac.replace(":", "")); sent = 0
    if len(m) != 6: raise ValueError("mac")
    for ip, prefix in cards:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1); s.bind((ip, 0)); s.sendto(b"\xff" * 6 + m * 16, (str(ipaddress.ip_network(f"{ip}/{prefix}", False).broadcast_address), port)); sent += 1
        except OSError: pass
    return sent
def valid_target(kind, target):
    try:
        if kind in ("http", "https"): u = urllib.parse.urlsplit(target); return u.scheme in ("http", "https") and bool(u.hostname) and not u.username and u.port != 0
        if kind == "tcp": return 0 < int(target.rpartition(":")[2]) < 65536 and bool(target.rpartition(":")[0])
        if kind == "dns": return bool(ipaddress.ip_address(target.partition("/")[0].rpartition(":")[0] if target.partition("/")[0].count(":") == 1 else target.partition("/")[0]))
    except ValueError: pass
    return False
REASON = {"timeout": L("hết thời gian chờ", "timed out"), "refused": L("bị từ chối, không có gì lắng nghe", "refused, nothing is listening"), "unreachable": L("không tới được", "unreachable"), "invalid": L("trả lời không hợp lệ", "invalid answer"), "dns": L("không phân giải được tên", "name did not resolve")}
