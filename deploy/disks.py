#!/usr/bin/python3 -I
"""Runs as root for a moment every hour: asks each disk for its own health report (SMART) and keeps a short summary.
Reads only, starts no self-test, and does not wake a sleeping disk. Serial numbers are not kept. Result: /run/nooshome-disks/disks.json"""
import json, os, subprocess, sys, time
OUT = "/run/nooshome-disks/disks.json"
def ask(*a):
    try: return json.loads(subprocess.run(["/usr/sbin/smartctl", "--json", *a], capture_output=True, timeout=60).stdout)
    except (OSError, ValueError, subprocess.TimeoutExpired): return {}
def summary(name, j):
    """None when the disk gave no report (asleep, or it has no SMART)."""
    passed = (j.get("smart_status") or {}).get("passed")
    if passed is None: return None
    o = {"name": name, "model": str(j.get("model_name") or "")[:60], "passed": bool(passed), "temp": (j.get("temperature") or {}).get("current"), "hours": (j.get("power_on_time") or {}).get("hours"), "wear": None, "bad": 0, "warning": False}
    n = j.get("nvme_smart_health_information_log")
    if n: o["wear"], o["bad"], o["warning"] = n.get("percentage_used"), n.get("media_errors") or 0, bool(n.get("critical_warning"))
    for a in (j.get("ata_smart_attributes") or {}).get("table") or []:
        if a.get("id") in (197, 198): o["bad"] = max(o["bad"], (a.get("raw") or {}).get("value") or 0)       # sectors that cannot be read now
        if a.get("id") in (177, 231, 233) and o["wear"] is None and isinstance(a.get("value"), int) and 0 < a["value"] <= 100: o["wear"] = 100 - a["value"]
    return o
def main():
    try:
        with open(OUT) as f: old = {d["name"]: d for d in json.load(f)["disks"]}
    except (OSError, ValueError, KeyError, TypeError): old = {}
    now, out = int(time.time()), []
    for d in ask("--scan").get("devices") or []:
        s = summary(d["name"], ask("-n", "standby", "-i", "-H", "-A", "-d", d.get("type", "auto"), d["name"]))
        if s: out.append({**s, "t": now})
        elif d["name"] in old: out.append(old[d["name"]])          # asleep: the last report still counts, with its own time
    tmp = OUT + ".tmp"; fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o640)
    with os.fdopen(fd, "w") as f: json.dump({"t": now, "disks": out}, f)
    os.replace(tmp, OUT)
if __name__ == "__main__": main()
