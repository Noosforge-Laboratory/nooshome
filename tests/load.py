"""Measure CPU and memory of a running NoosHome: python3 tests/load.py MINUTES PID [PID...]"""
import json, os, sys, time
def pss(p): return sum(int(l.split()[1]) for l in open(f"/proc/{p}/smaps_rollup") if l.startswith("Pss:")) * 1024
def rss(p): return int(open(f"/proc/{p}/statm").read().split()[1]) * os.sysconf("SC_PAGE_SIZE")
def cpu(p): f = open(f"/proc/{p}/stat").read().rsplit(")", 1)[1].split(); return (int(f[11]) + int(f[12]) + int(f[13]) + int(f[14])) / os.sysconf("SC_CLK_TCK")      # children too: ip, ss, ping
m, pids = float(sys.argv[1]), sys.argv[2:]; t, c = time.time(), {p: cpu(p) for p in pids}; peak = {p: [0, 0] for p in pids}
while time.time() - t < m * 60:
    time.sleep(5)
    for p in pids: peak[p] = [max(peak[p][0], rss(p)), max(peak[p][1], pss(p))]
d = time.time() - t; o = {p: {"cpu_pct_of_one_core": round(100 * (cpu(p) - c[p]) / d, 2), "rss_peak_mb": round(peak[p][0] / 1e6, 1), "pss_peak_mb": round(peak[p][1] / 1e6, 1)} for p in pids}
print(json.dumps({"minutes": round(d / 60, 1), "processes": o, "total_cpu": round(sum(x["cpu_pct_of_one_core"] for x in o.values()), 2), "total_rss_mb": round(sum(x["rss_peak_mb"] for x in o.values()), 1), "load_average": os.getloadavg()}))
