#!/usr/bin/python3 -I
"""Runs as a small root service: counts bytes per program, TCP and UDP (so QUIC too), with the kernel's own tracing.
Only sizes are read, never content or addresses. Result: /run/nooshome-meter/apps.json, replaced every 2 seconds.
meter.py --script prints the tracing program."""
import json, os, re, signal, subprocess, sys, time
OUT = "/run/nooshome-meter/apps.json"
SK = "args.sk->__sk_common"
# Loopback, Docker bridges (172.16/12) and VPN peers (100.64/10, fd7a:115c) are left out: those bytes cross no network card, or are counted again in the VPN program.
PICK = f"""  $d = (uint32){SK}.skc_daddr; $skip = 0;
  if ({SK}.skc_family == 10) {{
    $w0 = (uint32){SK}.skc_v6_daddr.in6_u.u6_addr32[0]; $w2 = (uint32){SK}.skc_v6_daddr.in6_u.u6_addr32[2]; $d = (uint32){SK}.skc_v6_daddr.in6_u.u6_addr32[3];
    if ($w2 != 0xffff0000) {{
      if ($w0 == 0x5c117afd) {{ $skip = 1; }}
      if ($w0 == 0 && $d == 0x01000000) {{ $skip = 1; }}
      $d = 0;
    }}
  }}
  $a = $d & 0xff; $b = ($d >> 8) & 0xff;
  if ($a == 127) {{ $skip = 1; }}
  if ($a == 172 && $b >= 16 && $b < 32) {{ $skip = 1; }}
  if ($a == 100 && $b >= 64 && $b < 128) {{ $skip = 1; }}
"""
def probe(f, m, cond="", after=""): return f"fexit:vmlinux:{f} {{\n{PICK}  if ($skip == 0 && retval > 0{cond}) {{ @{m}[pid] = sum(retval); }}\n{after}}}\n"
NO_PEEK = " && (args.flags & 0x2002) == 0"      # MSG_PEEK and MSG_ERRQUEUE reads would count twice
SCRIPT = (probe("tcp_sendmsg", "tx") + probe("udp_sendmsg", "tx", after="  @inner[tid] = 1;\n") + "fentry:vmlinux:udpv6_sendmsg { @inner[tid] = 0; }\n"
          + probe("udpv6_sendmsg", "tx", " && @inner[tid] == 0") + "".join(probe(f, "rx", NO_PEEK) for f in ("tcp_recvmsg", "udp_recvmsg", "udpv6_recvmsg"))
          + "interval:s:2 { printf(\"tick\\n\"); print(@rx); print(@tx); clear(@rx); clear(@tx); clear(@inner); }\n")
def name(pid, seen):
    """Program name, or docker:<id> for anything inside a container."""
    try:
        with open(f"/proc/{pid}/cgroup") as f: c = re.search(r"docker[-/]([0-9a-f]{64})", f.read())
        with open(f"/proc/{pid}/comm") as f: seen[pid] = "docker:" + c[1][:12] if c else f.read().strip()
    except OSError: pass
    return seen.get(pid, "")
def add(total, line, seen):
    """One line of bpftrace JSON holds what passed in the last 2 seconds."""
    try: m = json.loads(line)
    except ValueError: return False
    if m.get("type") not in ("map", "stats"): return False
    for k, side in (("@rx", 0), ("@tx", 1)):
        for pid, n in (m["data"].get(k) or {}).items(): total.setdefault(name(pid, seen), [0, 0])[side] += int(n)
    return "@tx" in m["data"]
def main():
    if "--script" in sys.argv: print(SCRIPT); return
    p = subprocess.Popen(["/usr/bin/bpftrace", "-q", "-B", "line", "-f", "json", "-e", SCRIPT], stdout=subprocess.PIPE, text=True, env={"PATH": "/usr/sbin:/usr/bin", "BPFTRACE_MAX_MAP_KEYS": "8192"})
    signal.signal(signal.SIGTERM, lambda *_: (p.terminate(), sys.exit(0))); total, seen, run, wrote = {}, {}, str(int(time.time())), 0
    for line in p.stdout:
        add(total, line, seen); now = time.time()
        if now - wrote < 1: continue
        wrote = now; tmp = OUT + ".tmp"
        with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o640), "w") as f: json.dump({"t": round(now, 1), "run": run, "apps": total}, f)
        os.replace(tmp, OUT)
        if len(seen) > 2000: seen = {k: v for k, v in seen.items() if os.path.exists("/proc/" + k)}
    sys.exit(p.wait() or 1)
if __name__ == "__main__": main()
