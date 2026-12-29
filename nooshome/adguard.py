"""AdGuard Home admin API. The admin address and the DNS address are separate settings."""
import base64, http.client, json, time, urllib.parse
from .i18n import L

class AdGuardError(Exception):
    def __init__(self, kind, text): super().__init__(text); self.kind = kind
class AdGuard:
    def __init__(self, url, user="", password="", timeout=6): self.u, self.user, self.pw, self.timeout = urllib.parse.urlsplit(url), user, password, timeout
    def call(self, method, path, body=None, limit=5_000_000):
        cls = http.client.HTTPSConnection if self.u.scheme == "https" else http.client.HTTPConnection; c = cls(self.u.hostname, self.u.port, timeout=self.timeout); h = {}
        if self.user: h["Authorization"] = "Basic " + base64.b64encode(f"{self.user}:{self.pw}".encode()).decode()
        if body is not None: h["Content-Type"] = "application/json"
        try: c.request(method, self.u.path.rstrip("/") + "/control/" + path, None if body is None else json.dumps(body), h); r = c.getresponse(); b = r.read(limit)
        except (OSError, http.client.HTTPException): raise AdGuardError("down", L("AdGuard Home không trả lời", "AdGuard Home does not answer"))
        finally: c.close()
        if r.status in (401, 403): raise AdGuardError("auth", L("AdGuard Home không nhận tên hoặc mật khẩu", "AdGuard Home refused the name or password"))
        if r.status == 429: raise AdGuardError("limit", L("AdGuard Home đang khóa tạm vì sai nhiều lần", "AdGuard Home is locked for a while after wrong tries"))
        if r.status >= 400: raise AdGuardError("api", L(f"AdGuard Home trả HTTP {r.status}, có thể API đã đổi", f"AdGuard Home answered HTTP {r.status}, its API may have changed"))
        if not b.strip(): return None
        try: return json.loads(b)
        except ValueError:
            if method == "POST": return None
            raise AdGuardError("api", L("AdGuard Home trả dữ liệu lạ, có thể API đã đổi", "AdGuard Home sent unexpected data, its API may have changed"))
    def _need(self, d, *keys):
        if not isinstance(d, dict) or any(k not in d for k in keys): raise AdGuardError("api", L("Thiếu trường quen thuộc trong API AdGuard Home", "Expected fields are missing from the AdGuard Home API"))
        return d
    def status(self): return self._need(self.call("GET", "status"), "protection_enabled", "version")
    def summary(self):
        s = self.status(); d = self._need(self.call("GET", "stats"), "num_dns_queries", "num_blocked_filtering"); f = self._need(self.call("GET", "filtering/status"), "enabled"); left = s.get("protection_disabled_duration") or 0
        up = [(k, round(v * 1000, 1)) for x in d.get("top_upstreams_avg_time") or [] for k, v in x.items()]
        return {"t": int(time.time()), "version": s["version"], "protection": bool(s["protection_enabled"]), "resume_in": round(left / 1000) if left else None, "dns_port": s.get("dns_port"), "dns_addresses": s.get("dns_addresses") or [],
                "queries": d["num_dns_queries"], "blocked": d["num_blocked_filtering"], "avg_ms": round(d.get("avg_processing_time", 0) * 1000, 1), "unit": d.get("time_units"), "series": d.get("dns_queries") or [], "blocked_series": d.get("blocked_filtering") or [],
                "upstreams": up[:6], "filtering": bool(f["enabled"]), "lists": [{"name": x.get("name"), "enabled": x.get("enabled"), "rules": x.get("rules_count"), "updated": x.get("last_updated")} for x in f.get("filters") or []], "rules": len(f.get("user_rules") or [])}
    def rules(self): return list(self._need(self.call("GET", "filtering/status"), "enabled").get("user_rules") or [])
    def set_rules(self, rules): self.call("POST", "filtering/set_rules", {"rules": rules})
    def check(self, name): 
        r = self._need(self.call("GET", "filtering/check_host?name=" + urllib.parse.quote(name)), "reason"); return {"name": name, "reason": r["reason"], "rules": [x.get("text") for x in r.get("rules") or []], "blocked": r["reason"].startswith("Filtered"), "allowed": r["reason"] == "NotFilteredWhiteList"}
    def pause(self, minutes): self.call("POST", "protection", {"enabled": False, "duration": minutes * 60000})     # AdGuard itself turns it back on, even if NoosHome is off
    def resume(self): self.call("POST", "protection", {"enabled": True, "duration": 0})
    def upstreams(self): return list(self._need(self.call("GET", "dns_info"), "upstream_dns")["upstream_dns"] or [])
    def test_upstreams(self, l): return {k: v for k, v in (self.call("POST", "test_upstream_dns", {"upstream_dns": l}) or {}).items() if v != "OK"}
    def set_upstreams(self, l): self.call("POST", "dns_config", {"upstream_dns": l})
    def log_info(self):
        try: return self.call("GET", "querylog/config")
        except AdGuardError as e:
            if e.kind != "api": raise
            return None
    def log(self, search="", limit=50):
        d = self._need(self.call("GET", "querylog?" + urllib.parse.urlencode({"search": search, "limit": max(1, min(limit, 200))})), "data")
        return [{"time": x.get("time"), "name": (x.get("question") or {}).get("name"), "type": (x.get("question") or {}).get("type"), "client": x.get("client"), "client_name": (x.get("client_info") or {}).get("name") or "", "reason": x.get("reason"), "rules": [r.get("text") for r in x.get("rules") or []], "status": x.get("status"), "ms": x.get("elapsedMs")} for x in d["data"] or []]
    def clients(self): return self.call("GET", "clients") or {}
