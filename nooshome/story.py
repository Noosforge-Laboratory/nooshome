"""Today's story: three conclusions from stored numbers, each with the figures behind it."""
import time
from .i18n import L
TZ = 7 * 3600
def hm(t): return time.strftime("%H:%M", time.gmtime(t + TZ))
def gb(n, i): return (f"{n / 1e9:.1f}").replace(".", "," if i == 0 else ".") + " GB"
def two(f): return L(f(0), f(1))
def build(hub, now=None):
    db = hub.db; now = int(now or time.time()); a = now - 86400; ifs = [n for n in db.ids if n.startswith("if.")]
    d = db.range(["cpu", "ram.available", "ram.used", "net.dns", "up.internet", "up.dns", *ifs], a, now, 1800); rows = lambda k: [r for r in d.get(k, {}).get("rows", []) if r[1] is not None]
    n = sum(r[4] for r in rows("cpu")); want = 86400 // hub.cfg["intervals"]["host"]; cover = min(1, n / want); out = {"t": now, "from": a, "coverage": round(cover, 3)}
    host = hub.data("host") or {}; total = (host.get("mem") or {}).get("total"); ram, cpu = rows("ram.available"), rows("cpu")
    if ram and cpu and total:
        lo = min(ram, key=lambda r: r[2]); hi = max(cpu, key=lambda r: r[1]); avg = sum(r[1] * r[4] for r in cpu) / sum(r[4] for r in cpu); pct = 100 * lo[2] / total
        head = L("RAM là thứ chật nhất, không phải CPU", "Memory is the tight spot, not the CPU") if pct < 25 and avg < 60 else L("CPU làm việc nhiều hôm nay", "The CPU worked hard today") if avg >= 60 else L("Máy còn dư sức", "The machine has room to spare")
        out["host"] = {"head": head, "text": two(lambda i: (f"RAM khả dụng xuống thấp nhất {gb(lo[2], 0)} quanh {hm(lo[0])}. CPU trung bình {avg:.0f} %, cao nhất quanh {hm(hi[0])}." if i == 0 else f"Available memory dipped to {gb(lo[2], 1)} around {hm(lo[0])}. The CPU averaged {avg:.0f} %, busiest around {hm(hi[0])}.")), "ram_low": lo[2], "ram_low_t": lo[0], "total": total, "cpu_avg": round(avg, 1), "cpu_peak_t": hi[0]}
    up = rows("up.internet"); dns = rows("net.dns"); traf = {}
    for k in ifs:
        for r in rows(k): traf.setdefault(r[0], [0, 0])[k.endswith("tx")] += r[1] * r[4] * hub.cfg["intervals"]["host"]
    if up:
        u = 100 * sum(r[1] * r[4] for r in up) / sum(r[4] for r in up); ms = sorted(r[1] for r in dns)[len(dns) // 2] if dns else None; rx, tx = (sum(v[i] for v in traf.values()) for i in (0, 1)); peak = max(traf, key=lambda t: sum(traf[t])) if traf else None
        head = L("Internet ổn định suốt thời gian đo", "Internet was steady all the time we measured") if u >= 99.9 else L("Internet có lúc chập chờn", "Internet had rough moments")
        out["net"] = {"head": head, "text": two(lambda i: (f"{u:.1f} % lần đo ra được Internet." + (f" DNS thường trả lời trong {ms:.0f} ms." if ms is not None else "") + f" Card mạng của máy nhận {gb(rx, 0)}, gửi {gb(tx, 0)}" + (f", nhiều nhất quanh {hm(peak)}." if peak else ".")) if i == 0 else (f"{u:.1f} % of checks reached the Internet." + (f" DNS usually answered in {ms:.0f} ms." if ms is not None else "") + f" This machine's network card received {gb(rx, 1)} and sent {gb(tx, 1)}" + (f", most of it around {hm(peak)}." if peak else "."))), "up": round(u, 2), "dns_ms": ms, "rx": rx, "tx": tx, "peak": peak, "traffic": [[t, round(v[0]), round(v[1])] for t, v in sorted(traf.items())]}
    inc = db.q("SELECT * FROM incidents WHERE fired IS NOT NULL AND (ended IS NULL OR ended>?) AND start<=? ORDER BY start", (a, now)); long = max(inc, key=lambda i: (i["ended"] or now) - i["start"], default=None); still = sum(i["ended"] is None for i in inc)
    if inc or cover > .02:
        m = ((long["ended"] or now) - long["start"]) // 60 if long else 0
        out["inc"] = {"head": L("Không có sự cố nào", "No incidents") if not inc else L(f"{len(inc)} sự cố, {still} còn mở", f"{len(inc)} incidents, {still} still open"), "text": two(lambda i: ("Các quy tắc cảnh báo không phát hiện gì trong 24 giờ qua." if i == 0 else "The alert rules found nothing in the last 24 hours.") if not inc else (f"Lâu nhất là “{long['title'].split(chr(31))[0]}” ({long['target']}), {m} phút." if i == 0 else f"The longest was “{long['title'].split(chr(31))[-1]}” ({long['target']}), {m} minutes.")), "count": len(inc), "open": still, "list": inc[-30:]}
    if cover < .9: out["note"] = L(f"Mới có số đo cho {cover * 100:.0f} % của 24 giờ qua, nên kết luận chỉ đúng cho phần đã đo.", f"Only {cover * 100:.0f} % of the last 24 hours was measured, so this holds for that part only.")
    return out
def calendar(hub, days=7, now=None):
    """One cell per hour: how much was measured and how many incidents touched it."""
    now = int(now or time.time()); start = (now + TZ) // 86400 * 86400 - TZ - (days - 1) * 86400; r = hub.db.range(["cpu", "ram.available"], start, now, 3600)
    get = lambda k: {x[0]: x for x in r[k]["rows"]}; c, m = get("cpu"), get("ram.available"); inc = hub.db.q("SELECT start,ended FROM incidents WHERE fired IS NOT NULL AND (ended IS NULL OR ended>?)", (start,)); out = []
    for t in range(start, start + days * 86400, 3600):
        x = c.get(t); out.append({"t": t, "future": t > now, "n": x[4] if x else 0, "want": x[5] if x else 3600 // hub.cfg["intervals"]["host"], "cpu": x[1] if x else None, "ram": m[t][2] if t in m else None, "incidents": sum(i["start"] < t + 3600 and (i["ended"] or now) >= t for i in inc) if t <= now else 0})
    return {"start": start, "days": days, "cells": out}
