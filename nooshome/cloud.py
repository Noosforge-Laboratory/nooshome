"""Cloudflare for the web page and the Telegram bot: Workers, their requests and errors, databases, and going back to an earlier version.
Each account has an API token of its own, made by the Owner with few rights. Nothing is deployed from here."""
import calendar, http.client, json, re, time, urllib.error, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor
from .helper import Refused
from .i18n import L
from .tokens import Stay

URL = "https://api.cloudflare.com/client/v4"
def link(edit=True):
    """Opens Cloudflare's own form with the few rights already ticked."""
    keys = [{"key": "workers_scripts", "type": "edit" if edit else "read"}, {"key": "account_analytics", "type": "read"}, {"key": "account_settings", "type": "read"}, {"key": "d1", "type": "read"}]
    return "https://dash.cloudflare.com/profile/api-tokens?" + urllib.parse.urlencode({"permissionGroupKeys": json.dumps(keys, separators=(",", ":")), "accountId": "*", "zoneId": "all", "name": "NoosHome" + ("" if edit else " (read only)")})
def stamp(t): return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))
def unstamp(s):
    try: return calendar.timegm(time.strptime(str(s)[:19], "%Y-%m-%dT%H:%M:%S"))
    except ValueError: return None

def load(cfg): return {n: Cloud(cfg.secret("cf:" + n)) for n in cfg["cloudflare"]["names"] if cfg.secret("cf:" + n)}
def label(n, a, l): return n if len(l) < 2 else f"{n} · {a['name'][:40]}"      # one sign-in may belong to several accounts
def today(now=None): return int(now or time.time()) // 86400 * 86400             # Cloudflare counts its days in UTC
def each(clouds, f):
    """[(token name, its accounts as (label, cloud, account, what f says), or the error)]. All at once: one after the other took 15 s with five."""
    def one(x):
        try: l = x[1].accounts(); return x[0], [(label(x[0], a, l), x[1], a, f(x[1], a)) for a in l]
        except Refused as e: return x[0], e
    with ThreadPoolExecutor(6) as p: return list(p.map(one, clouds.items()))
def live(d): return json.dumps(d[0]["versions"]) if d else ""                      # what visitors get now, to notice a change between preview and run
SPANS = {"24h": (3600, 24), "7d": (86400, 7), "30d": (86400, 30)}
def report(clouds, span, now=None):
    """Everything the web page shows. An account that fails has only its name and the error."""
    now = now or time.time(); z, n = SPANS[span]; end = (int(now) // z + 1) * z; out = []
    def f(c, a):
        b = {i: [0, 0] for i in range(end - n * z, end, z)}
        for k, u in c.usage(a["id"], end - n * z, hourly=True).items():
            if k and k // z * z in b: x = b[k // z * z]; x[0] += u["requests"] - u["errors"]; x[1] += u["errors"]
        u = c.usage(a["id"], today(now)); none = {"requests": 0, "errors": 0, "cpu": 0}
        return {"id": a["id"], "requests": sum(x["requests"] for x in u.values()), "errors": sum(x["errors"] for x in u.values()), "workers": [{**w, **u.get(w["name"], none)} for w in c.workers(a["id"])], "databases": c.databases(a["id"]), "chart": [[k, *v] for k, v in b.items()]}
    for name, got in each(clouds, f): out += [{"token": name, "name": name, "error": str(got)}] if isinstance(got, Refused) else [{"token": name, "name": l, "error": None, **x} for l, _, _, x in got]
    return {"t": int(now), "span": span, "accounts": out}

class Cloud:
    def __init__(self, token, url=URL): self._t, self.url, self.open = token, url, urllib.request.build_opener(Stay).open
    def call(self, path, body=None, timeout=20):
        try:
            with self.open(urllib.request.Request(self.url + path, None if body is None else json.dumps(body).encode(), {"Authorization": "Bearer " + self._t, "Content-Type": "application/json", "User-Agent": "nooshome"}), timeout=timeout) as r: d = json.loads(r.read(8_000_000))
        except urllib.error.HTTPError as e:
            with e:
                try: d = json.loads(e.read(100_000))
                except ValueError: d = {}
            if e.code in (401, 403): raise Refused(L("Token Cloudflare không đủ quyền hoặc đã hết hạn", "The Cloudflare token has expired or lacks a right")) from None
            raise Refused("Cloudflare: " + (self._why(d) or f"HTTP {e.code}")) from None
        except (OSError, ValueError, http.client.HTTPException) as e: raise Refused(L("Không hỏi được Cloudflare lúc này", "Cloudflare could not be reached")) from None
        if d.get("errors") or d.get("success") is False: raise Refused("Cloudflare: " + (self._why(d) or "?"))
        return d
    @staticmethod
    def _why(d): return "; ".join(str(x.get("message") or x.get("code")) for x in (d.get("errors") or [])[:3] if isinstance(x, dict))[:300]
    def pages(self, path, limit=5):
        out = []
        for n in range(1, limit + 1):
            d = self.call(f"{path}?page={n}&per_page=50"); out += d.get("result") or []
            if n >= ((d.get("result_info") or {}).get("total_pages") or 1): break
        return out
    def accounts(self): return [{"id": a["id"], "name": a["name"]} for a in self.pages("/accounts") if re.fullmatch(r"[0-9a-f]{32}", a["id"])]
    def workers(self, acc): return sorted(({"name": w["name"], "deployed": unstamp(w.get("deployed_on"))} for w in self.pages(f"/accounts/{acc}/workers/workers")), key=lambda w: w["name"])
    def databases(self, acc): return [{"name": x["name"], "size": x.get("file_size")} for x in self.pages(f"/accounts/{acc}/d1/database")]
    def deployments(self, acc, worker):
        """Newest first. The first one is what visitors get now."""
        d = self.call(f"/accounts/{acc}/workers/scripts/{urllib.parse.quote(worker, safe='')}/deployments")["result"]["deployments"]
        return [{"t": unstamp(x.get("created_on")), "versions": [(v["version_id"], v["percentage"]) for v in x["versions"]], "note": str((x.get("annotations") or {}).get("workers/message") or "")[:120], "source": x.get("source")} for x in d]
    def roll(self, acc, worker, version):
        """All traffic to a version that was live before. Without "force", so Cloudflare itself refuses when a secret has changed since."""
        if not re.fullmatch(r"[0-9a-f-]{36}", version): raise Refused("version")
        self.call(f"/accounts/{acc}/workers/scripts/{urllib.parse.quote(worker, safe='')}/deployments", {"strategy": "percentage", "versions": [{"percentage": 100, "version_id": version}], "annotations": {"workers/message": "Rollback from NoosHome"}}, 40)
    def usage(self, acc, since, worker=None, hourly=False):
        """{worker or hour: {"requests", "errors", "cpu"}}. Hours are Unix times."""
        head, more = (",$w:string!", ",scriptName:$w") if worker else ("", ""); dim = "datetimeHour" if hourly else "scriptName"
        q = "query($a:string!,$s:Time!,$e:Time!" + head + "){viewer{accounts(filter:{accountTag:$a}){workersInvocationsAdaptive(limit:5000,filter:{datetime_geq:$s,datetime_leq:$e" + more + "}){sum{requests errors} quantiles{cpuTimeP99} dimensions{" + dim + "}}}}}"
        d = self.call("/graphql", {"query": q, "variables": {"a": acc, "s": stamp(since), "e": stamp(time.time()), **({"w": worker} if worker else {})}}); out = {}
        for r in ((((d.get("data") or {}).get("viewer") or {}).get("accounts") or [{}])[0].get("workersInvocationsAdaptive") or []):
            k = r["dimensions"][dim]; k = unstamp(k) if hourly else k; o = out.setdefault(k, {"requests": 0, "errors": 0, "cpu": 0}); o["requests"] += r["sum"]["requests"]; o["errors"] += r["sum"]["errors"]; o["cpu"] = max(o["cpu"], (r.get("quantiles") or {}).get("cpuTimeP99") or 0)
        return out
