"""Preview -> check rights -> confirm -> run once -> look again -> write the audit line."""
import hashlib, json, os, re, secrets, threading, time
from .adguard import AdGuardError
from . import cloud
from .helper import Refused
from .i18n import L
from .router import RouterError
TTL = 120
class Denied(Exception): pass
VERB = {"start": L("Khởi động", "Start"), "stop": L("Dừng", "Stop"), "restart": L("Khởi động lại", "Restart")}
def both(f): return L(f(0), f(1))
def half(s, i): return s.split("\x1f")[i] if "\x1f" in s else s
def mix(a, b): return both(lambda i: f"{half(a, i)} {half(b, i)}")
def rules_fp(r): return hashlib.sha256("\n".join(r).encode()).hexdigest()[:20]

class Actions:
    def __init__(self, hub, auth):
        self.hub, self.db, self.auth, self.busy, self.lock = hub, hub.db, auth, set(), threading.Lock()
        for p in self.db.q("SELECT * FROM plans WHERE status='running'"):     # interrupted by a restart: report, never repeat
            self.db.run("UPDATE plans SET status='unknown', done=?, result=? WHERE id=?", (int(time.time()), L("NoosHome bị ngắt khi đang chạy. Hãy xem trạng thái hiện tại", "NoosHome was interrupted during the action. Check the current state"), p["id"])); self.db.audit(p["actor"], f"{p['kind']}.{p['verb']}", p["target"], result="unknown")
    def resource(self, kind, target, name=""): return {"container": f"container:{name}", "unit": f"unit:{target}", "adguard": "adguard", "device": "router"}.get(kind, "owner-only")
    def preview(self, user, kind, target, verb, args=None):
        args = args or {}; target = str(target)[:200]; f = getattr(self, "pre_" + kind, None) if kind in ("container", "unit", "adguard", "device", "stack", "power", "desk", "cloudflare") else None
        if not f: raise Denied(L("Thao tác không được hỗ trợ", "Unsupported action"))
        info = f(target, verb, args)
        if not self.auth.may_act(user["id"], info["resource"]): raise Denied(L("Tài khoản của bạn chưa được cấp quyền này", "Your account does not have this right"))
        pid = secrets.token_hex(16); now = int(time.time()); self.db.run("INSERT INTO plans VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)", (pid, now, now + TTL, user["id"], user["name"], kind, target, verb, json.dumps({**args, "_": info}), info["fp"], "previewed", None, None))
        return {"id": pid, "expires": now + TTL, **{k: info[k] for k in ("title", "lines", "undo", "name")}, "resource": info["resource"], "ask": info.get("ask", True)}
    # ---- previews
    def pre_container(self, t, verb, a):
        if verb not in VERB: raise Denied(L("Thao tác không được hỗ trợ", "Unsupported action"))
        s = self.hub.helper.call("state", kind="container", target=t); cts = (self.hub.data("docker") or {}).get("containers", []); me = next((c for c in cts if c["id"] == t[:12]), {}); n = s["name"]
        dep = [c["name"] for c in cts if c is not me and c["project"] and c["project"] == me.get("project") and me.get("service") in c.get("depends", [])]; svc = [x["name"] for x in self.hub.data("services") or [] if x["container"] == n]
        lines = [L(f"Trạng thái hiện tại: {s['state']}", f"Current state: {s['state']}")]
        if verb != "start": lines.append(L("Kết nối đang mở sẽ bị ngắt. Container có 20 giây để tự đóng", "Open connections will drop. The container gets 20 seconds to close"))
        if dep: lines.append(L("Container phụ thuộc: ", "Containers that depend on it: ").replace("\x1f", ", ".join(dep) + "\x1f") + ", ".join(dep))
        if svc: lines.append(L(f"Dịch vụ bị ảnh hưởng: {', '.join(svc)}", f"Services affected: {', '.join(svc)}"))
        if not me.get("allowed"): lines.append(L("Container này chưa nằm trong danh sách cho phép của helper", "This container is not on the helper's allow list yet"))
        return {"resource": self.resource("container", t, n), "fp": s["fp"], "name": n, "title": mix(VERB[verb], n), "lines": lines, "undo": mix(VERB["start"] if verb == "stop" else VERB["restart"], n)}
    def pre_unit(self, t, verb, a):
        if verb not in VERB: raise Denied(L("Thao tác không được hỗ trợ", "Unsupported action"))
        s = self.hub.helper.call("state", kind="unit", target=t, scope=a.get("scope", "user")); return {"resource": self.resource("unit", t), "fp": s["fp"], "name": t, "title": mix(VERB[verb], t), "lines": [L(f"Trạng thái hiện tại: {s['state']}", f"Current state: {s['state']}")], "undo": mix(VERB["start"], t)}
    def _ag(self):
        a = self.hub.src.adguard()
        if not a: raise Refused(L("Chưa kết nối AdGuard Home", "AdGuard Home is not connected"))
        return a
    def pre_adguard(self, t, verb, a):
        g = self._ag(); base = {"resource": "adguard", "name": "AdGuard Home"}
        if verb == "pause":
            m = int(a.get("minutes", 0))
            if m not in (5, 15, 30): raise Denied(L("Chỉ có thể tạm dừng 5, 15 hoặc 30 phút", "Pausing is limited to 5, 15 or 30 minutes"))
            return {**base, "fp": str(g.status()["protection_enabled"]), "title": L(f"Tạm dừng lọc quảng cáo {m} phút", f"Pause ad filtering for {m} minutes"), "lines": [L("Mọi thiết bị dùng AdGuard sẽ thấy quảng cáo", "Every device using AdGuard will see ads"), L("AdGuard tự bật lại khi hết giờ, kể cả lúc NoosHome tắt", "AdGuard turns itself back on, even if NoosHome is off")], "undo": L("Bấm Bật lại ngay", "Press Resume now")}
        if verb == "resume": return {**base, "fp": str(g.status()["protection_enabled"]), "title": L("Bật lại lọc quảng cáo", "Resume ad filtering"), "lines": [], "undo": ""}
        if verb == "set_upstreams":
            new = [str(x).strip() for x in a.get("upstreams") or [] if str(x).strip()][:8]; old = g.upstreams()
            if not new or any(len(x) > 200 or not re.fullmatch(r"(?:(?:https|tls|quic|h3|tcp|udp)://)?[\w.\[\]:/-]+", x) for x in new): raise Denied(L("Địa chỉ DNS không hợp lệ", "Bad DNS address"))
            a["upstreams"], a["old"] = new, old; return {**base, "fp": rules_fp(old), "title": L("Đổi máy chủ DNS phía trên của AdGuard", "Change AdGuard's upstream DNS"), "lines": ["− " + x for x in old if x not in new] + ["+ " + x for x in new if x not in old] + [L("Thử từng máy chủ trước. Nếu sau đó DNS lỗi thì tự trả lại như cũ", "Each server is tested first. If DNS then fails, the old list is put back")], "undo": L(f"Đặt lại: {', '.join(old)}", f"Set back to: {', '.join(old)}")}
        rule = str(a.get("rule", "")).strip(); rules = g.rules()
        if verb not in ("add_rule", "remove_rule") or not 2 <= len(rule) <= 500 or re.search(r"[\r\n\x00]", rule): raise Denied(L("Rule không hợp lệ", "Bad rule"))
        if verb == "add_rule" and rule in rules: raise Denied(L("Rule này đã có", "This rule already exists"))
        if verb == "remove_rule" and rule not in rules: raise Denied(L("Không thấy rule này", "Rule not found"))
        add = verb == "add_rule"; return {**base, "fp": rules_fp(rules), "title": L("Thêm rule" if add else "Gỡ rule", "Add a rule" if add else "Remove a rule"), "lines": [("+ " if add else "− ") + rule, L(f"Số rule: {len(rules)} → {len(rules) + (1 if add else -1)}", f"Rules: {len(rules)} → {len(rules) + (1 if add else -1)}")], "undo": mix(L("Gỡ rule", "Remove") if add else L("Thêm lại rule", "Add back"), rule)}
    def pre_device(self, t, verb, a):
        r = self.hub.src.router(); d = next((x for x in self.hub.data("devices") or [] if str(x["id"]) == t), None)
        if not d or not d["mac"]: raise Denied(L("Không thấy thiết bị", "Device not found"))
        if verb == "wake":
            if not self.hub.home_cards(): raise Denied(L("Máy này chưa nối mạng trong nhà", "This machine is not on a home network"))
            return {"resource": "wake", "fp": "", "name": d["name"] or d["mac"], "title": mix(L("Bật máy", "Wake"), d["name"] or d["mac"]), "lines": [f"MAC {d['mac']}", L("Gửi một gói tin Wake-on-LAN trong mạng nhà", "Sends one Wake-on-LAN packet on the home network"), L("Máy đó phải bật Wake-on-LAN trong BIOS và cắm dây mạng. Gói tin không có hồi âm, nên NoosHome chỉ biết máy đã lên khi thấy nó trong mạng", "That machine needs Wake-on-LAN on in its BIOS and usually a cable. The packet gets no answer, so NoosHome only knows it worked when the machine shows up on the network")], "undo": ""}
        if verb == "resume": return {"resource": "router", "fp": "", "name": d["name"] or d["mac"], "title": L("Mở lại Internet cho thiết bị", "Turn Internet back on for the device"), "lines": [], "undo": ""}
        if verb != "pause" or "pause" not in r.capabilities()["write"]: raise Denied(L("Router này chưa hỗ trợ hoặc chưa bật quyền ghi", "This router does not support it, or writing is off"))
        m = int(a.get("minutes", 0)); ips = {i["ip"] for i in d["ips"]}; own = {x["ip"] for x in (self.hub.data("net") or {}).get("addresses", [])}; prot = set(self.hub.cfg["protect"]) | own | {self.hub.cfg["adguard"]["dns_address"], a.get("_client", "")} | set((self.hub.data("router") or {}).get("dhcp_dns", []))
        if d["gateway"] or ips & prot or d["mac"] in prot: raise Denied(L("Đây là router, DNS hoặc máy quản trị nên không thể tạm dừng", "This is the router, DNS or an admin machine, so it cannot be paused"))
        if m not in (15, 30, 60, 120): raise Denied(L("Thời gian không hợp lệ", "Bad duration"))
        return {"resource": "router", "fp": "", "name": d["name"] or d["mac"], "title": mix(L(f"Tạm dừng Internet {m} phút:", f"Pause Internet for {m} minutes:"), d["name"] or d["mac"]), "lines": [f"MAC {d['mac']}", L("Tạo một rule tường lửa riêng trên router, tự gỡ khi hết giờ", "Creates one firewall rule on the router, removed when time is up")], "undo": L("Bấm Mở lại Internet", "Press Turn back on")}
    def pre_stack(self, t, verb, a):
        if verb != "update": raise Denied(L("Thao tác không được hỗ trợ", "Unsupported action"))
        p = self.hub.helper.call("stack_plan", timeout=60, name=t); lines = []
        for s in p["services"]: lines.append(f"{s['service']}: {s['now'] or '–'} → {s['target'] or '?'}" + (" *" if s["image_change"] or s["config_change"] or s["new"] else ""))
        vol = sorted({v for s in p["services"] for v in s["volumes"] if v}); lines += [L(f"Nên backup trước: {', '.join(vol)}", f"Back up first: {', '.join(vol)}")] if vol else []; lines += [L(f"Service bị bỏ khỏi file, sẽ không tự xóa: {', '.join(p['removed'])}", f"Services gone from the file, not removed: {', '.join(p['removed'])}")] if p["removed"] else []
        return {"resource": "owner-only", "fp": p["fp"], "name": t, "title": mix(L("Cập nhật stack", "Update stack"), t), "lines": lines + [L("Dùng image đã tải sẵn, không tự tải thêm. Lỗi thì quay về image cũ", "Uses images already downloaded, pulls nothing. On failure it goes back to the old images")], "undo": L("Tự quay về image cũ nếu lỗi", "Goes back to the old images on failure")}
    def pre_power(self, t, verb, a):
        if verb not in ("reboot", "poweroff"): raise Denied(L("Thao tác không được hỗ trợ", "Unsupported action"))
        if not self.hub.cfg["power"]["schedule_enabled"]: raise Denied(L("Hẹn giờ nguồn điện đang tắt trong Cài đặt", "Power scheduling is off in Settings"))
        at = int(a.get("at", 0)); now = int(time.time())
        if not now + 60 <= at <= now + 7 * 86400: raise Denied(L("Hãy chọn giờ cách hiện tại từ 1 phút đến 7 ngày", "Pick a time between 1 minute and 7 days from now"))
        up = [c["name"] for c in (self.hub.data("docker") or {}).get("containers", []) if c["state"] == "running"]; dns = any(s["port"] == 53 and s["scope"] in ("lan", "all") for s in (self.hub.data("net") or {}).get("sockets", []))
        return {"resource": "owner-only", "fp": "", "name": "host", "title": L("Khởi động lại máy" if verb == "reboot" else "Tắt máy", "Reboot the machine" if verb == "reboot" else "Shut the machine down"), "lines": [L(f"{len(up)} container đang chạy sẽ dừng: {', '.join(up[:8])}", f"{len(up)} running containers will stop: {', '.join(up[:8])}"), *([L("Máy này đang làm DNS cho mạng nội bộ. Các thiết bị sẽ mất DNS", "This machine serves DNS to the network. Devices will lose DNS")] if dns else []), L("NoosHome cũng dừng theo", "NoosHome stops too")], "undo": L("Hủy được trước giờ hẹn", "Can be cancelled before the time")}
    def pre_desk(self, t, verb, a):
        """Sound, lights and other switches of this machine. What exists, and the command behind it, is in the helper's own policy file."""
        d = next((x for x in self.hub.helper.call("desk_list", timeout=20) if x["id"] == t), None); v = next((x for x in d["verbs"] if x["id"] == verb), None) if d else None
        if not v: raise Denied(L("Thao tác không được hỗ trợ", "Unsupported action"))
        return {"resource": "owner-only", "fp": "", "name": d["name"], "title": mix(both(lambda i: half(d["name"], i) + ":"), v["name"]), "lines": [L(f"Trạng thái hiện tại: {half(d['state'], 0)}", f"Current state: {half(d['state'], 1)}")] if d["state"] else [], "undo": "", "ask": v["ask"]}
    def _worker(self, t):
        n, acc, w = (t.split("/") + ["", ""])[:3]; c = self.hub.clouds.get(n)
        if not c or not re.fullmatch(r"[0-9a-f]{32}", acc) or not re.fullmatch(r"[\w-]{1,80}", w): raise Denied(L("Không thấy Worker này", "Worker not found"))
        return c, acc, w
    def pre_cloudflare(self, t, verb, a):
        """Back to a version that was live before. Nothing new is ever deployed from here."""
        if verb != "rollback": raise Denied(L("Thao tác không được hỗ trợ", "Unsupported action"))
        c, acc, w = self._worker(t); d = c.deployments(acc, w); v = str(a.get("version")); cur = d[0]["versions"] if d else []
        if cur == [(v, 100)] or not any(x["versions"] == [(v, 100)] for x in d[1:]): raise Denied(L("Không quay về bản này được", "This version cannot be restored"))
        return {"resource": "owner-only", "fp": cloud.live(d), "name": w, "title": L(f"Đưa {w} về bản {v[:8]}", f"Roll {w} back to {v[:8]}"), "lines": [L(f"Đang chạy: {cur[0][0][:8]}", f"Running now: {cur[0][0][:8]}"), L("Người đang dùng trang thấy thay đổi ngay", "Visitors see the change at once"), L("Dữ liệu D1, KV, R2 giữ nguyên, không quay lại theo", "Data in D1, KV and R2 stays as it is")], "undo": L(f"Chọn lại bản {cur[0][0][:8]}", f"Pick {cur[0][0][:8]} again")}
    # ---- running
    def run(self, user, pid):
        p = self.db.one("SELECT * FROM plans WHERE id=? AND user_id=?", (pid, user["id"])); now = int(time.time())
        if not p: raise Denied(L("Không thấy bản xem trước", "Preview not found"))
        if p["expires"] < now and p["status"] == "previewed": raise Denied(L("Bản xem trước đã hết hạn", "The preview has expired"))
        info = json.loads(p["args"])["_"]
        if not self.auth.may_act(user["id"], info["resource"]): self.db.run("UPDATE plans SET status='denied' WHERE id=? AND status='previewed'", (pid,)); self.db.audit(user["name"], f"{p['kind']}.{p['verb']}", info["name"], result="denied"); raise Denied(L("Quyền của bạn đã bị thu hồi", "Your right was taken away"))
        key = (p["kind"], p["target"])
        with self.lock:
            if key in self.busy: raise Denied(L("Đối tượng này đang có thao tác khác", "Another action is running on this target"))
            if self.db.run("UPDATE plans SET status='running' WHERE id=? AND status='previewed'", (pid,))[0] != 1: raise Denied(L("Lệnh này đã được xác nhận trước đó", "This action was already confirmed"))
            self.busy.add(key)
        threading.Thread(target=self._go, args=(p, info, key), daemon=True).start(); return {"id": pid, "status": "running"}
    def _go(self, p, info, key):
        status, text = "failed", ""
        try: text = getattr(self, "do_" + p["kind"])(p, json.loads(p["args"])) or L("Đã kiểm tra lại, đúng như mong đợi", "Checked again, as expected"); status = "done"
        except (Refused, AdGuardError, RouterError) as e: text = str(e)
        except Exception as e: text = L(f"Lỗi {type(e).__name__}", f"Error {type(e).__name__}")
        finally:
            with self.lock: self.busy.discard(key)
        a = json.loads(p["args"]); a.pop("_"); a.pop("_client", None)
        self.db.run("UPDATE plans SET status=?, result=?, done=? WHERE id=?", (status, text, int(time.time()), p["id"])); self.db.audit(p["actor"], f"{p['kind']}.{p['verb']}", info["name"], json.dumps(a, ensure_ascii=False) if a else "", text if status == "done" else f"failed: {text}", info["undo"])
        self.db.event("ok" if status == "done" else "bad", "action", info["title"], text, source=p["actor"]); self.hub.publish("plan", {"id": p["id"], "status": status, "result": text})
    def get(self, user, pid):
        p = self.db.one("SELECT id,status,result FROM plans WHERE id=? AND user_id=?", (pid, user["id"]))
        if not p: raise Denied(L("Không thấy bản xem trước", "Preview not found"))
        return p
    def _act(self, p, a):
        h = self.hub.helper; scope = a.get("scope", "user"); t0 = time.time(); h.call("act", timeout=75, kind=p["kind"], target=p["target"], verb=p["verb"], scope=scope, expect=p["expect"], exec_id=p["id"]); want_up = p["verb"] != "stop"; good = 0; s = {}
        while time.time() - t0 < 95:
            s = h.call("state", kind=p["kind"], target=p["target"], scope=scope); up = s["state"] in ("running", "active") and (p["kind"] == "unit" or s["health"] in (None, "healthy")); good = good + 1 if up == want_up else 0
            if good >= 3: return L(f"Đã kiểm tra lại: {s['state']}", f"Checked again: {s['state']}")
            if time.time() - t0 > 30 and s.get("health") != "starting": break
            time.sleep(1)
        raise Refused(L(f"Lệnh đã chạy nhưng trạng thái hiện là {s.get('state')} {s.get('health') or ''}", f"The command ran but the state is {s.get('state')} {s.get('health') or ''}"))
    do_container = do_unit = _act
    def do_adguard(self, p, a):
        g = self._ag(); v = p["verb"]
        if v in ("pause", "resume"):
            g.pause(a["minutes"]) if v == "pause" else g.resume(); s = g.status()
            if bool(s["protection_enabled"]) != (v == "resume"): raise Refused(L("AdGuard không đổi trạng thái", "AdGuard did not change state"))
            if v == "pause" and not s.get("protection_disabled_duration"): g.resume(); raise Refused(L("AdGuard không nhận hẹn giờ bật lại nên đã bật lại ngay", "AdGuard did not accept the timer, so filtering was turned back on"))
        elif v == "set_upstreams":
            if rules_fp(g.upstreams()) != p["expect"]: raise Refused(L("Cấu hình đã đổi sau khi xem trước", "The settings changed after the preview"))
            bad = g.test_upstreams(a["upstreams"])
            if bad: raise Refused(L(f"Chưa đổi gì. Máy chủ không trả lời: {', '.join(bad)}", f"Nothing was changed. No answer from: {', '.join(bad)}"))
            g.set_upstreams(a["upstreams"]); time.sleep(.5)
            if not any(self.hub.src.dns()["ok"] for _ in range(3)): g.set_upstreams(a["old"]); raise Refused(L("DNS lỗi sau khi đổi nên đã trả lại như cũ", "DNS failed after the change, so the old list was put back"))
        else:
            r = g.rules()
            if rules_fp(r) != p["expect"]: raise Refused(L("Danh sách rule đã đổi sau khi xem trước", "The rules changed after the preview"))
            new = r + [a["rule"].strip()] if v == "add_rule" else [x for x in r if x != a["rule"].strip()]; g.set_rules(new)
            if g.rules() != new: raise Refused(L("AdGuard lưu rule khác với yêu cầu", "AdGuard stored different rules"))
        self.hub.do_adguard()
    def do_device(self, p, a):
        if p["verb"] == "wake":
            d = self.db.one("SELECT mac FROM devices WHERE id=?", (int(p["target"]),))
            if not d or not self.hub.src.wake(d["mac"], self.hub.home_cards()): raise Refused(L("Không gửi được gói tin", "The packet could not be sent"))
            return L("Đã gửi. Máy có thể mất vài phút để khởi động", "Sent. The machine may need a few minutes to start")
        r = self.hub.src.router(); d = self.db.one("SELECT * FROM devices WHERE id=?", (int(p["target"]),))
        if p["verb"] == "pause":
            until = int(time.time()) + int(a["minutes"]) * 60; ref = "nooshome_" + d["mac"].replace(":", ""); self.db.run("INSERT INTO router_pauses(mac,until,actor,ref) VALUES(?,?,?,?)", (d["mac"], until, p["actor"], ref)); r.pause(d["mac"])      # recorded first, so it is always undone
            if ref not in r.paused(): raise Refused(L("Router chưa lưu rule", "The router did not keep the rule"))
        else:
            x = self.db.one("SELECT * FROM router_pauses WHERE mac=? AND active=1", (d["mac"],))
            if x: r.resume(x["ref"]); self.db.run("UPDATE router_pauses SET active=0 WHERE mac=?", (d["mac"],))
        self.hub.devices_out()
    def do_stack(self, p, a):
        r = self.hub.helper.call("stack_apply", timeout=260, name=p["target"], expect=p["expect"], exec_id=p["id"])
        if not r["ok"]: raise Refused(L("Cập nhật lỗi, đã quay về image cũ", "The update failed and was rolled back") if r["rolled_back"] else L("Cập nhật lỗi và không quay lại được, cần xem tay", "The update failed and could not be rolled back, look at it by hand"))
    def do_desk(self, p, a): r = self.hub.helper.call("desk", timeout=45, target=p["target"], verb=p["verb"], exec_id=p["id"]); return r["state"] or r["out"] or L("Đã làm", "Done")
    def do_cloudflare(self, p, a):
        c, acc, w = self._worker(p["target"]); v = a["version"]
        if cloud.live(c.deployments(acc, w)) != p["expect"]: raise Refused(L("Worker vừa có bản khác được đưa lên, nên chưa làm gì", "Someone deployed in the meantime, so nothing was done"))
        c.roll(acc, w, v); self.hub.cf.clear()
        if c.deployments(acc, w)[0]["versions"] != [(v, 100)]: raise Refused(L("Cloudflare đã nhận nhưng chưa thấy đổi, hãy xem lại sau ít phút", "Cloudflare accepted it but the change is not visible yet, look again in a few minutes"))
        return L(f"Đang chạy bản {v[:8]}", f"Now running {v[:8]}")
    def do_power(self, p, a): self.db.run("INSERT INTO power_jobs(verb,at,actor,state) VALUES(?,?,?,'waiting')", (p["verb"], max(int(a["at"]), int(time.time()) + 60), p["actor"])); self.hub.upkeep(); return L("Đã hẹn giờ, còn hủy được", "Scheduled, can still be cancelled")
