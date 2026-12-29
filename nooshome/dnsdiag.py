"""Why does the phone still show ads? gather() measures, conclude() only reasons about evidence."""
import ipaddress, secrets, time
from concurrent.futures import ThreadPoolExecutor
from . import net
from .adguard import AdGuardError
from .i18n import L

SERVER = L("đo trên máy chạy NoosHome", "measured on the NoosHome machine")
PHONE = L("đo từ điện thoại, đọc trong Query Log", "from the phone, read in the Query Log")
NAMES = {1: L("AdGuard Home chạy ở đâu, nghe ở đâu", "Where AdGuard Home runs and listens"), 2: L("AdGuard và cổng 53 có trả lời không", "Do AdGuard and port 53 answer"), 3: L("Thiết bị được cấp DNS nào", "Which DNS devices are given"),
         4: L("Truy vấn từ chính điện thoại", "A query from the phone itself"), 5: L("Nếu không thấy truy vấn", "If the query is missing"), 6: L("Bộ lọc xử lý truy vấn thế nào", "What the filter did with it"), 7: L("Kết luận", "Conclusion")}

def new_token(domain): return f"nh-{secrets.token_hex(5)}.{domain.strip('.').lower()}"
def valid_domain(d):
    d = d.strip(".").lower(); p = d.split("."); return len(d) <= 200 and len(p) >= 2 and all(x and len(x) <= 63 and x.replace("-", "a").isalnum() and x.isascii() and x[0] != "-" for x in p)

def gather(inp, sockets, containers, unit_active, adguard, router, own_ips, ask=net.dns_query):
    """inp: client, dns_ip, adguard_ip, adguard_port, token (made earlier), started, ad_domain"""
    now = int(time.time()); ip, port, lan = inp["adguard_ip"], int(inp["adguard_port"]), inp["dns_ip"]; probe = inp.get("probe_domain") or "example.com"
    cts = [c for c in containers or [] if "adguard" in (c["image"] + c["name"]).lower() and c["state"] == "running"]
    with ThreadPoolExecutor(4) as ex: jobs = {(k, p): ex.submit(ask, a, probe, n, p) for k, a, n in (("direct", ip, port), ("lan", lan, 53)) for p in ("udp", "tcp")}      # together, so four timeouts take as long as one
    ev = {"t": now, "input": inp, "native": bool(unit_active), "container": {"name": cts[0]["name"], "ports": cts[0]["ports"]} if cts else None,
          "sockets": [s for s in sockets if s["port"] in (53, port)], **{k: {p: jobs[k, p].result() for p in ("udp", "tcp")} for k in ("direct", "lan")},
          "router_is_dns": lan == router.get("gateway"), "dhcp": router.get("dhcp_dns") or [], "dhcp_source": router.get("source"), "forward": None, "phone": None, "log": None, "filter": None, "protection": None}
    try:
        info = adguard.log_info() if adguard else None; ev["log"] = {"enabled": info.get("enabled", True), "anonymous": bool(info.get("anonymize_client_ip"))} if info else {"enabled": None, "anonymous": None} if adguard else None
        if adguard:
            ev["protection"] = bool(adguard.status()["protection_enabled"])
            if ev["lan"]["udp"]["ok"] or ev["lan"]["tcp"]["ok"]:       # a name nobody else asks for: proves which way port 53 leads
                name = new_token(probe); ask(lan, name, 53, "udp" if ev["lan"]["udp"]["ok"] else "tcp"); time.sleep(.6); ev["forward"] = any((x["name"] or "").lower().rstrip(".") == name for x in adguard.log(name))
            if inp.get("token"):
                hits = [x for x in adguard.log(inp["token"]) if (x["name"] or "").lower().rstrip(".") == inp["token"] and x["client"] not in own_ips]
                ev["phone"] = {"seen": bool(hits), "hit": hits[-1] if hits else None, "from_router": bool(hits) and hits[-1]["client"] == router.get("gateway"), "matches_client": bool(hits) and hits[-1]["client"] == inp.get("client")}
            if inp.get("ad_domain"): ev["filter"] = adguard.check(inp["ad_domain"])
    except AdGuardError as e: ev["log_error"] = str(e)
    return ev

def _r(q):
    if q["ok"]: return L(f"trả lời hợp lệ, {q['ms']} ms", f"valid answer, {q['ms']} ms")
    return net.REASON.get(q.get("error"), L(f"lỗi {q.get('rcode') or q.get('error')}", f"error {q.get('rcode') or q.get('error')}"))
def _j(*x): return L(" ".join(i.split("\x1f")[0] for i in x if i), " ".join(i.split("\x1f")[-1] for i in x if i))

def conclude(ev):
    i, steps = ev["input"], []; port = int(i["adguard_port"]); d, l = ev["direct"], ev["lan"]; at = f"{i['adguard_ip']}:{port}"; lan = f"{i['dns_ip']}:53"
    def step(n, state, result, certainty, source, where=SERVER, missing="", fix="", again=""): steps.append({"id": n, "name": NAMES[n], "state": state, "result": result, "certainty": certainty, "source": source, "where": where, "t": ev["t"], "missing": missing, "fix": fix, "recheck": again})
    # 1. where it runs. A listening socket is not yet a working DNS server.
    socks = ev["sockets"]; sc = {s["scope"] for s in socks if s["port"] == port}; words = ", ".join(sorted({f"{s['address']}:{s['port']}/{s['proto']}" for s in socks})) or "–"
    kind = L(f"Chạy trong container {ev['container']['name']}.", f"Runs in container {ev['container']['name']}.") if ev["container"] else L("Chạy native qua systemd.", "Runs natively under systemd.") if ev["native"] else L("Chưa xác định được cách chạy.", "How it runs is unknown.")
    only_loop = bool(sc) and sc <= {"loopback"}
    step(1, "bad" if only_loop else "ok" if sc else "unknown", _j(kind, L(f"Đang lắng nghe: {words}.", f"Listening on: {words}."), L("Cổng này chỉ mở trong chính máy, thiết bị khác không vào được.", "That port is open inside this machine only, other devices cannot reach it.") if only_loop else ""), "high" if sc else "low", "ss, Docker, systemd",
         missing="" if sc else L("Không thấy socket ở cổng AdGuard trên máy này", "No socket on the AdGuard port on this machine"), fix=L(f"Cho AdGuard nghe trên IP LAN {i['dns_ip']} ở cổng 53, sau khi kiểm tra không trùng dịch vụ khác", f"Let AdGuard listen on the LAN address {i['dns_ip']} port 53, after checking nothing else uses it") if only_loop else "", again="ss -lntup")
    # 2. valid answers, UDP and TCP apart
    dok, lok = [d[p]["ok"] for p in ("udp", "tcp")], [l[p]["ok"] for p in ("udp", "tcp")]
    path = L("Đã chứng minh cổng 53 dẫn tới AdGuard.", "Port 53 is proven to lead to AdGuard.") if ev["forward"] else L("Cổng 53 trả lời, nhưng truy vấn thử không xuất hiện trong AdGuard.", "Port 53 answers, but the test query did not show up in AdGuard.") if ev["forward"] is False else ""
    half = lok[0] != lok[1] or dok[0] != dok[1]
    step(2, "ok" if all(dok) and all(lok) and ev["forward"] else "warn" if any(lok) and any(dok) else "bad", _j(*(L(f"{a} UDP: {_r(q['udp']).split(chr(31))[0]}. TCP: {_r(q['tcp']).split(chr(31))[0]}.", f"{a} UDP: {_r(q['udp']).split(chr(31))[-1]}. TCP: {_r(q['tcp']).split(chr(31))[-1]}.") for a, q in ((at, d), (lan, l))), path), "high", L("Gói DNS thật", "Real DNS packets"),
         missing=L("Chưa đo từ một máy khác trong Wi-Fi, tường lửa có thể vẫn chặn", "Not measured from another device on the Wi-Fi, a firewall may still block it"),
         fix=L("Mở cả UDP và TCP cho cổng 53", "Open both UDP and TCP on port 53") if half else "" if any(lok) else L(f"Điện thoại hỏi DNS ở cổng 53. Cần AdGuard nghe ở {lan}, hoặc một DNS forwarder từ 53 sang {port} cho cả UDP và TCP", f"Phones ask DNS on port 53. AdGuard must listen on {lan}, or a DNS forwarder must pass 53 to {port} for both UDP and TCP"), again=f"dig @{i['dns_ip']} example.com; dig +tcp @{i['dns_ip']} example.com")
    # 3. DHCP hands out an address only, never a port
    dh = ev["dhcp"]; right = i["dns_ip"] in dh
    step(3, "ok" if dh and set(dh) == {i["dns_ip"]} else "warn" if right else "bad" if dh else "unknown", L(f"DNS được cấp: {', '.join(dh)}.", f"DNS handed out: {', '.join(dh)}.") if dh else L("Chưa đọc được DNS mà router cấp.", "The DNS handed out by the router is not known yet."), ("high" if ev["dhcp_source"] == "openwrt" else "medium") if dh else "none", {"openwrt": "OpenWrt API", "manual": L("Bạn khai báo", "Entered by you")}.get(ev["dhcp_source"], "–"), where=L("cấu hình router", "router settings"),
         missing=L("DNS cấp qua IPv6 (RA/RDNSS, DHCPv6) chưa kiểm tra", "DNS given over IPv6 (RA/RDNSS, DHCPv6) is not checked") if dh else L("Cần xem trang LAN/DHCP của router, hoặc khai báo trong Cài đặt", "Look at the router's LAN/DHCP page, or enter it in Settings"),
         fix="" if dh and set(dh) == {i["dns_ip"]} else L(f"Đặt DNS trong DHCP của router thành {i['dns_ip']} và chỉ một địa chỉ đó. DHCP không ghi được số cổng", f"Set the router's DHCP DNS to {i['dns_ip']} and only that one. DHCP cannot carry a port number"), again=L("Tắt bật Wi-Fi trên điện thoại rồi xem DNS trong chi tiết mạng", "Turn the phone's Wi-Fi off and on, then read DNS in the network details"))
    # 4. only the phone can prove what the phone does
    ph, lg = ev["phone"], ev["log"]; can = lg is not None and lg["enabled"] is not False and not ev.get("log_error"); seen = bool(ph and ph["seen"])
    if not can: step(4, "unknown", ev.get("log_error") or (L("Query Log của AdGuard đang tắt.", "AdGuard's Query Log is off.") if lg else L("Chưa kết nối API AdGuard nên không đọc được Query Log.", "The AdGuard API is not connected, so the Query Log cannot be read.")), "none", "Query Log", PHONE, L("Không thể biết truy vấn của điện thoại có đến hay không", "Whether the phone's query arrives cannot be known"), L("Kết nối AdGuard Home trong Cài đặt và bật Query Log", "Connect AdGuard Home in Settings and turn the Query Log on"))
    elif not i.get("token"): step(4, "unknown", L("Chưa tạo truy vấn thử trên điện thoại.", "No test query from the phone yet."), "none", "Query Log", PHONE, L("Chưa có bằng chứng từ điện thoại", "No evidence from the phone"), L("Tạo tên miền thử rồi mở nó trên điện thoại qua Wi-Fi", "Make a test name and open it on the phone over Wi-Fi"))
    elif seen:
        h = ph["hit"]; who = L("Nguồn đúng là IP điện thoại.", "The source is the phone's address.") if ph["matches_client"] else L("Nguồn là router, nên không biết thiết bị nào đã hỏi.", "The source is the router, so the asking device is unknown.") if ph["from_router"] else L("IP nguồn đang bị ẩn.", "Source addresses are hidden.") if lg["anonymous"] else L("IP nguồn khác IP bạn nhập.", "The source differs from the address you entered.")
        step(4, "ok" if ph["matches_client"] else "warn", _j(L(f"Đã thấy {h['name']} lúc {h['time']} từ {h['client']}.", f"Saw {h['name']} at {h['time']} from {h['client']}."), who), "high" if ph["matches_client"] else "medium", "Query Log", PHONE)
    else: step(4, "bad", L("Chưa thấy truy vấn thử của điện thoại trong Query Log.", "The phone's test query is not in the Query Log."), "medium", "Query Log", PHONE, L("Cache DNS hoặc log ghi trễ có thể làm lỡ một lần thử", "A DNS cache or a late log can hide one try"), L("Tạo tên mới rồi thử lại, mỗi tên chỉ dùng một lần", "Make a new name and try again, use each name once"))
    # 5. guesses are labelled as guesses
    if seen: step(5, "skip", L("Không cần: truy vấn đã đến AdGuard.", "Not needed: the query reached AdGuard."), "high", "Query Log", PHONE)
    else: step(5, "todo", L("Các khả năng sau là giả thuyết, chưa kiểm chứng.", "These are guesses, not verified."), "low", L("Kinh nghiệm chung", "General knowledge"), L("cần bạn xem trên điện thoại", "you need to look on the phone"),
        fix=L("Xem lần lượt: đang dùng dữ liệu di động hay Wi-Fi khách; Private DNS của Android; Secure DNS của trình duyệt; VPN; DNS thứ hai do router cấp", "Check in turn: mobile data or guest Wi-Fi; Android Private DNS; the browser's Secure DNS; a VPN; a second DNS from the router"))
    # 6. the filter
    f = ev["filter"]; h = ph["hit"] if seen else None
    if ev["protection"] is False: step(6, "bad", L("AdGuard đang tạm tắt bộ lọc.", "AdGuard's protection is off."), "high", "AdGuard API", fix=L("Bật lại Protection trong AdGuard Home", "Turn Protection back on in AdGuard Home"))
    elif f: step(6, "ok" if f["blocked"] else "warn", L(f"{f['name']}: {'bị chặn' if f['blocked'] else 'được cho qua bởi allowlist' if f['allowed'] else 'không khớp bộ lọc nào'}. Rule: {', '.join(f['rules']) or 'không có'}.", f"{f['name']}: {'blocked' if f['blocked'] else 'let through by the allowlist' if f['allowed'] else 'matches no filter'}. Rule: {', '.join(f['rules']) or 'none'}."), "high", "AdGuard API",
        missing=L("Cấu hình riêng cho từng client có thể cho kết quả khác", "Per-client settings may give another result"), fix=L("Gỡ rule ngoại lệ nếu bạn không cần nó", "Remove the exception rule if you do not need it") if f["allowed"] else "" if f["blocked"] else L("Thêm bộ lọc hoặc rule cho tên miền này", "Add a list or a rule for this name"))
    else: step(6, "unknown", L("Chưa kiểm tra tên miền quảng cáo nào.", "No ad domain was checked."), "none", "AdGuard API", missing=L("Cần một tên miền quảng cáo bạn thấy, và kết nối API", "Needs an ad domain you saw, and the API connected"))
    # 7. the verdict follows the evidence that exists, nothing more
    works = any(dok)
    if seen and ev["protection"] is False: v = ("bad", L("Điện thoại đã đi qua AdGuard, nhưng bộ lọc đang tắt.", "The phone does use AdGuard, but protection is off."), "high")
    elif seen and f and f["allowed"]: v = ("warn", L(f"Điện thoại đã đi qua AdGuard. {f['name']} vẫn hiện vì có rule cho phép.", f"The phone does use AdGuard. {f['name']} still shows because a rule allows it."), "high")
    elif seen and f and not f["blocked"]: v = ("warn", L(f"Điện thoại đã đi qua AdGuard. Chưa bộ lọc nào chặn {f['name']}.", f"The phone does use AdGuard. No list blocks {f['name']} yet."), "high")
    elif seen: v = ("ok", L("Điện thoại đã đi qua AdGuard. Quảng cáo còn lại có thể nằm chung tên miền với nội dung, lọc DNS không tách được. YouTube là ví dụ, nên đừng dùng nó làm phép thử duy nhất.", "The phone does use AdGuard. Ads left over may share a name with the content, which DNS filtering cannot split. YouTube is an example, so do not use it as the only test."), "high" if ph["matches_client"] else "medium")
    elif not works: v = ("bad", L(f"AdGuard không trả lời DNS ở {at}. Sửa chỗ này trước.", f"AdGuard does not answer DNS at {at}. Fix this first."), "high")
    elif not any(lok): v = ("bad", L(f"AdGuard trả lời ở {at}, nhưng {lan} không trả lời. Điện thoại hỏi DNS ở cổng 53 của địa chỉ được cấp, nên chưa thể dùng AdGuard theo đường này.", f"AdGuard answers at {at}, but {lan} does not. Phones ask port 53 of the address they were given, so they cannot use AdGuard this way yet."), "high")
    elif ev["forward"] is False: v = ("warn", L(f"{lan} có trả lời nhưng chưa dẫn tới AdGuard, nên quảng cáo không bị lọc.", f"{lan} answers but does not lead to AdGuard, so ads are not filtered."), "medium")
    elif ph and not seen and can: v = ("warn", L("Đường DNS ở máy chủ đã tốt, nhưng chưa thấy truy vấn của điện thoại. Nhiều khả năng điện thoại dùng DNS khác.", "The DNS path at the server is fine, but no query from the phone was seen. The phone probably uses another DNS."), "medium")
    else: v = ("unknown", L("Đường DNS ở máy chủ trả lời được. Chưa có bằng chứng từ điện thoại nên chưa kết luận được.", "The DNS path at the server answers. Without evidence from the phone there is no conclusion yet."), "low")
    step(7, v[0], v[1], v[2], L("Tổng hợp các bước trên", "All steps above"), fix=next((s["fix"] for s in steps if s["state"] in ("bad", "warn") and s["fix"]), "") or next((s["fix"] for s in steps if s["fix"]), ""), again=L("Chạy lại toàn bộ các bước", "Run every step again"))
    return steps
