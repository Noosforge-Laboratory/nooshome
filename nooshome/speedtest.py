"""Internet speed, measured against Cloudflare's public speed test. Runs only when someone asks, and moves about 100 MB at most."""
import http.client, os, threading, time, urllib.parse

URL = "https://speed.cloudflare.com"; DOWN, UP, SECONDS, LINES = 75_000_000, 25_000_000, 8, 4
PIECE = 25_000_000                                              # Cloudflare answers 403 for sizes other than its own (10 MB, 25 MB, ...). Reading stops at DOWN
def _open(url):
    u = urllib.parse.urlsplit(url); return (http.client.HTTPSConnection if u.scheme == "https" else http.client.HTTPConnection)(u.hostname, u.port, timeout=10)
def latency(url=URL, n=6):
    """Milliseconds for a tiny request on a connection that is already open: the middle one of a few."""
    c = _open(url); ms = []
    try:
        for i in range(n + 1):
            t = time.perf_counter(); c.request("GET", "/__down?bytes=0", headers={"User-Agent": "nooshome"}); r = c.getresponse(); r.read()
            if r.status != 200: raise OSError(f"HTTP {r.status}")
            if i: ms.append((time.perf_counter() - t) * 1000)      # the first one also opens the connection
    finally: c.close()
    return round(sorted(ms)[len(ms) // 2], 1)
def _run(work, limit, seconds):
    """Several connections at once. The first second is left out: connections start slowly and would pull the number down."""
    lock, got, marks, bad = threading.Lock(), [0], [], []; start = time.monotonic(); end = start + seconds
    def more(n):
        """Count n bytes. False when it is time to stop."""
        with lock: got[0] += n; marks.append((time.monotonic(), got[0])); return got[0] < limit and time.monotonic() < end
    def one():
        try: work(more)
        except (OSError, http.client.HTTPException) as e: bad.append(e)
    l = [threading.Thread(target=one, daemon=True) for _ in range(LINES)]; [t.start() for t in l]; [t.join(seconds + 12) for t in l]
    if not marks: raise bad[0] if bad else OSError("no data")
    a = next((m for m in marks if m[0] >= start + 1), marks[0]); b = marks[-1]
    if b[0] - a[0] < .5: a = (start, 0)                             # very fast or very small: use everything
    return {"mbps": round((b[1] - a[1]) * 8 / max(.001, b[0] - a[0]) / 1e6, 1), "bytes": got[0]}
def download(url=URL, limit=DOWN, seconds=SECONDS):
    def work(more):
        c = _open(url)
        try:
            c.request("GET", f"/__down?bytes={PIECE}", headers={"User-Agent": "nooshome"}); r = c.getresponse()
            if r.status != 200: raise OSError(f"HTTP {r.status}")
            while (b := r.read(65536)) and more(len(b)): pass
        finally: c.close()
    return _run(work, limit, seconds)
def upload(url=URL, limit=UP, seconds=SECONDS):
    chunk = os.urandom(65536)
    def work(more):
        c = _open(url)
        try:
            go = True
            while go:                                               # several small requests: one big one could not be stopped cleanly
                def body():
                    nonlocal go
                    for _ in range(16):
                        yield chunk
                        if go: go = more(len(chunk))
                c.request("POST", "/__up", body(), {"Content-Length": str(16 * len(chunk)), "Content-Type": "application/octet-stream", "User-Agent": "nooshome"}, encode_chunked=False); r = c.getresponse(); r.read()
                if r.status != 200: raise OSError(f"HTTP {r.status}")
        finally: c.close()
    return _run(work, limit, seconds)
def run(url=URL, say=lambda part, r: None):
    out = {"ms": latency(url)}; say("ms", out); out["down"] = download(url); say("down", out); out["up"] = upload(url); return {**out, "t": int(time.time())}
