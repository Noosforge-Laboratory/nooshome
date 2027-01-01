"""Alert rules and incidents: watching -> firing -> acknowledged -> resolved. Missing data never resolves or fires."""
import json, time
from .i18n import L

RULES = {   # threshold and time can be changed by the owner
    "cpu_high": (L("CPU cao kéo dài", "CPU high for a while"), 90, 300), "ram_low": (L("RAM khả dụng thấp", "Little RAM available"), 10, 180), "disk_full": (L("Ổ đĩa sắp đầy", "Disk almost full"), 85, 60),
    "disk_health": (L("Ổ đĩa có dấu hiệu hỏng", "A disk shows signs of failing"), 90, 0), "internet_down": (L("Mất Internet", "Internet is down"), 7, 0), "gateway_down": (L("Không tới được router", "Router unreachable"), 7, 0), "dns_down": (L("DNS không phân giải được", "DNS does not resolve"), 7, 0),
    "service_down": (L("Dịch vụ không trả lời", "Service does not answer"), 3, 0), "container_restarts": (L("Container khởi động lại nhiều lần", "Container keeps restarting"), 3, 0), "container_unhealthy": (L("Container không khỏe", "Container is unhealthy"), 1, 60),
    "unit_failed": (L("Dịch vụ systemd bị lỗi", "A systemd unit failed"), 1, 0), "oom": (L("Máy hết RAM, có process bị dừng", "Out of memory, a process was killed"), 1, 0), "device_new": (L("Thiết bị mới trong mạng", "New device on the network"), 1, 0),
    "agent_lost": (L("Mất kết nối agent", "Agent connection lost"), 180, 0), "backup_late": (L("Backup quá hạn", "Backup is overdue"), 1, 0), "cert_soon": (L("Chứng chỉ sắp hết hạn", "Certificate expires soon"), 14, 0),
    "source_lost": (L("Mất dữ liệu đo", "Measurements are missing"), 1, 0), "job_gone": (L("Tác vụ training biến mất", "A training job disappeared"), 1, 0),
    "bot_down": (L("Bot không chạy", "A bot is not running"), 1, 120), "tokens_low": (L("Gói token sắp hết", "Token plan almost used up"), 10, 0), "plan_ends": (L("Gói token sắp hết hạn", "Token plan ends soon"), 3, 0),
}
OFF = {"job_gone"}; COOLDOWN, CLEAR, QUEUE = 600, 30, 100
TZ = 7 * 3600      # Asia/Ho_Chi_Minh has no daylight saving time

def in_window(m, now):
    """True while a weekly maintenance time is running. It may pass midnight; days count from Monday = 0 and name the day it starts."""
    t = now + TZ; day, minute = t // 86400, t % 86400 // 60
    return any(str((d + 3) % 7) in m["days"] and m["start"] <= minute + 1440 * (day - d) < m["start"] + m["minutes"] for d in (day, day - 1))

class Alerts:
    def __init__(self, db, notify=None):
        self.db, self.notify, self.since, self.clear = db, notify or (lambda kind, inc: None), {}, {}
        self.rules = {k: {"id": k, "name": n, "threshold": t, "seconds": s, "enabled": k not in OFF} for k, (n, t, s) in RULES.items()}
        for r in db.q("SELECT id,body FROM rules"):
            if r["id"] in self.rules: self.rules[r["id"]].update(json.loads(r["body"]))
    def set_rule(self, rid, threshold=None, seconds=None, enabled=None):
        r = self.rules[rid]
        if threshold is not None: r["threshold"] = float(threshold)
        if seconds is not None: r["seconds"] = max(0, min(int(seconds), 86400))
        if enabled is not None: r["enabled"] = bool(enabled)
        self.db.run("INSERT INTO rules VALUES(?,?) ON CONFLICT(id) DO UPDATE SET body=excluded.body", (rid, json.dumps({k: r[k] for k in ("threshold", "seconds", "enabled")})))
    def open(self): return self.db.q("SELECT * FROM incidents WHERE state!='resolved' ORDER BY state='watching', start DESC")
    def silenced(self, rule, target, now): return any(in_window(m, now) for m in self.db.q("SELECT * FROM maintenance WHERE rule='*' OR rule=?", (rule,))) or bool(self.db.one("SELECT 1 FROM silences WHERE start<=? AND end>? AND (rule='*' OR rule=?) AND (target='*' OR target=?)", (now, now, rule, target)))
    def tell(self, inc, now):
        """Send the first message for an incident once. During a silence it waits: what is still broken afterwards is reported then."""
        if inc["told"] or self.silenced(inc["rule"], inc["target"], now): return
        self.db.run("UPDATE incidents SET told=1 WHERE id=?", (inc["id"],)); self.notify("firing", inc)
    def late(self, now=None):
        """Incidents that began during a silence that is now over."""
        now = int(now or time.time())
        for i in self.db.q("SELECT * FROM incidents WHERE state='firing' AND told=0"): self.tell(i, now)
    def observe(self, rule, target, bad, value="", evidence=None, now=None, title=""):
        """bad: True, False, or None when the measurement itself is missing."""
        now = int(now or time.time()); r = self.rules[rule]; key = (rule, target)
        if bad is None: self.since.pop(key, None) if not self._inc(rule, target) else None; self.clear.pop(key, None); return
        inc = self._inc(rule, target)
        if not r["enabled"]: bad = False
        if bad:
            self.clear.pop(key, None); start = self.since.setdefault(key, now); ev = json.dumps(evidence or {}, ensure_ascii=False)
            if not inc:
                old = self.db.one("SELECT * FROM incidents WHERE rule=? AND target=? AND state='resolved' AND fired IS NOT NULL AND ended>? ORDER BY id DESC LIMIT 1", (rule, target, now - COOLDOWN))
                if old and now - start >= r["seconds"]: self.db.run("UPDATE incidents SET state='firing', ended=NULL, value=?, evidence=? WHERE id=?", (value, ev, old["id"])); return   # flapping: same incident, no second message
                self.db.run("INSERT INTO incidents(rule,target,title,state,start,value,evidence) VALUES(?,?,?,'watching',?,?,?)", (rule, target, title or r["name"], start, value, ev)); inc = self._inc(rule, target)
            elif inc["value"] != value: self.db.run("UPDATE incidents SET value=? WHERE id=?", (value, inc["id"]))
            if inc["state"] == "watching" and now - inc["start"] >= r["seconds"]:
                self.db.run("UPDATE incidents SET state='firing', fired=?, evidence=?, told=0 WHERE id=?", (now, ev, inc["id"])); inc = self._inc(rule, target); self.db.event("bad", "incident", inc["title"], value, source=target, ref=f"incident:{inc['id']}", t=now); self.tell(inc, now)
        else:
            self.since.pop(key, None)
            if not inc: return
            if inc["state"] == "watching": self.db.run("DELETE FROM incidents WHERE id=?", (inc["id"],)); return
            first = self.clear.setdefault(key, now)
            if now - first >= CLEAR:
                self.clear.pop(key, None); self.db.run("UPDATE incidents SET state='resolved', ended=? WHERE id=?", (first, inc["id"])); self.db.event("ok", "recovery", inc["title"], L("Đã hồi phục", "Recovered"), source=target, ref=f"incident:{inc['id']}", t=now)
                if inc["told"] and not self.silenced(rule, target, now): self.notify("resolved", {**inc, "ended": first})
    def once(self, rule, target, title, value="", evidence=None, now=None):
        """For things that happen rather than last. Stays open until someone acknowledges it."""
        now = int(now or time.time())
        if not self.rules[rule]["enabled"] or self._inc(rule, target): return
        i = self.db.run("INSERT INTO incidents(rule,target,title,state,start,fired,value,evidence,told) VALUES(?,?,?,'firing',?,?,?,?,0)", (rule, target, title, now, now, value, json.dumps(evidence or {}, ensure_ascii=False)))[1]
        self.db.event("warn", "incident", title, value, source=target, ref=f"incident:{i}", t=now)
        self.tell(self.db.one("SELECT * FROM incidents WHERE id=?", (i,)), now)
    def _inc(self, rule, target): return self.db.one("SELECT * FROM incidents WHERE rule=? AND target=? AND state!='resolved'", (rule, target))
    def ack(self, iid, actor):
        i = self.db.one("SELECT * FROM incidents WHERE id=? AND state='firing'", (iid,))
        if not i: return False
        done = i["rule"] in ("device_new", "oom", "job_gone"); now = int(time.time())
        self.db.run("UPDATE incidents SET state=?, acked=?, ended=? WHERE id=?", ("resolved" if done else "acked", now, now if done else None, iid)); return True
