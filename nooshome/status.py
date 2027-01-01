"""The status page: read only, no sign-in, off by default. It shows the services the owner chose, by name, and nothing else:
no address, no error text, no host name. The page has no script; it reloads itself once a minute."""
import html, time


STYLE = """:root{--bg:#F1EEE7;--ink:#232323;--dim:#5b5a56;--rule:#c9c5ba;--good:#1c6b45;--bad:#8f4a00;color-scheme:light dark}
@media(prefers-color-scheme:dark){:root{--bg:#191919;--ink:#F1EEE7;--dim:#a9a69d;--rule:#45443f;--good:#5cc795;--bad:#ffb04d}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:400 16px/1.5 "Geist",system-ui,sans-serif}main{max-width:720px;margin:0 auto;padding:48px 20px}
h1{font-size:32px;line-height:1.15;font-weight:500;margin:0 0 6px;overflow-wrap:anywhere}h2{font-size:18px;font-weight:600;margin:36px 0 8px}p{margin:0}small,.dim{color:var(--dim);font-size:14px}a{color:inherit}
ul{list-style:none;margin:28px 0 0;padding:0;border-top:1px solid var(--rule)}li{border-bottom:1px solid var(--rule);padding:14px 0}.top{display:flex;gap:16px;justify-content:space-between}.top b{font-weight:600;overflow-wrap:anywhere}
.ok{color:var(--good)}.bad{color:var(--bad);font-weight:600}.state{white-space:nowrap}"""

def rows(hub, now=None):
    """What may be shown. A measurement that is too old is reported as unknown, never as fine."""
    now = int(now or time.time()); s = hub.state.get("services") or {}; fresh = s.get("t") and now - s["t"] <= 3 * (s.get("step") or 30) + 15
    return [{"id": x["id"], "name": x["name"], "ok": x["ok"] if fresh else None, "uptime": x["uptime"]} for x in s.get("data") or [] if x["shown"]]

def page(hub, lang, now=None):
    now = int(now or time.time()); i = 0 if lang == "vi" else 1; e = html.escape; w = lambda vi, en: (vi, en)[i]; l = rows(hub, now); ids = {f"service:{x['id']}": x["name"] for x in l}
    clock = lambda t: time.strftime("%d/%m %H:%M", time.gmtime(t + 7 * 3600)); pct = lambda v: "–" if v is None else (f"{v:g}".replace(".", ",") if i == 0 else f"{v:g}") + " %"
    down, blind = [x for x in l if x["ok"] is False], [x for x in l if x["ok"] is None]
    head = w("Chưa có dịch vụ nào trên trang này", "No services on this page yet") if not l else w("Chưa có số đo mới", "No recent measurements") if blind else w(f"{len(down)} dịch vụ đang lỗi", f"{len(down)} service{'s' if len(down) > 1 else ''} down") if down else w("Mọi dịch vụ đang chạy", "All services are running")
    state = {True: ("ok", w("Đang chạy", "Running")), False: ("bad", w("Đang lỗi", "Down")), None: ("dim", w("Chưa rõ", "Unknown"))}
    items = "".join(f'<li><div class="top"><b>{e(x["name"])}</b><span class="state {state[x["ok"]][0]}">{state[x["ok"]][1]}</span></div><small>{w("24 giờ", "24 hours")} {pct(x["uptime"]["day"])} · {w("7 ngày", "7 days")} {pct(x["uptime"]["week"])} · {w("30 ngày", "30 days")} {pct(x["uptime"]["month"])}</small></li>' for x in l)
    past = [o for o in hub.db.q("SELECT subject,start,end FROM outages WHERE subject LIKE 'service:%' AND (end IS NULL OR end>?) ORDER BY start DESC LIMIT 200", (now - 7 * 86400,)) if o["subject"] in ids][:10]
    log = "".join(f'<li><b>{e(ids[o["subject"]])}</b><br><small>{clock(o["start"])} → {clock(o["end"]) if o["end"] else w("đang diễn ra", "ongoing")}</small></li>' for o in past)
    return f"""<!doctype html><html lang="{w("vi", "en")}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta http-equiv="refresh" content="60"><meta name="robots" content="noindex"><title>{e(hub.cfg["status"]["title"] or w("Trạng thái dịch vụ", "Service status"))}</title><link rel="icon" href="/icon.svg"><link rel="stylesheet" href="/fonts.css"><style>{STYLE}</style></head><body><main><small>{e(hub.cfg["status"]["title"] or w("Trạng thái dịch vụ", "Service status"))}</small><h1>{head}</h1><p class="dim">{w("Xem lúc", "Seen at")} {clock(now)} · <a href="/status?lang={w("en", "vi")}">{w("English", "Tiếng Việt")}</a></p>{f"<ul>{items}</ul>" if l else ""}{f"<h2>{w('Lỗi trong 7 ngày qua', 'Problems in the last 7 days')}</h2><ul>{log}</ul>" if log else ""}</main></body></html>""".encode()
