"""Terminals. A separate process that owns the shells, so restarting the web server does not end them.
It listens on a private Unix socket for this user only. The web server decides who may ask (Owner, password again).
Each shell runs in its own systemd scope, outside this service's memory limit."""
import base64, fcntl, json, os, pty, re, secrets, select, shutil, signal, socketserver, struct, subprocess, sys, termios, threading, time
from .helper import Refused
from .i18n import L

MAX, KEEP = 8, 400_000                                     # shells at once, bytes of output kept for each
def size(v, low, high):
    v = int(v)
    if not low <= v <= high: raise Refused(L("Kích thước không hợp lệ", "Bad size"))
    return v

def ssh_command(user, host, port):
    """The program and its arguments, never a shell line. Nothing here can become an ssh option."""
    user, host = str(user or ""), str(host)
    if not re.fullmatch(r"([A-Za-z_][\w.-]{0,31})?", user, re.A) or not re.fullmatch(r"[A-Za-z0-9:][\w.:-]{0,252}", host, re.A): raise Refused(L("Tên đăng nhập hoặc địa chỉ SSH không hợp lệ", "Bad SSH user name or address"))
    return ["ssh", "-p", str(size(port, 1, 65535)), "-o", "ServerAliveInterval=30", "--", f"{user}@{host}" if user else host]

class Shell:
    def __init__(self, cols, rows, name, command=None, label=""):
        self.label = label; self.id, self.name, self.t, self.code = secrets.token_hex(6), name, int(time.time()), None
        self.buf, self.start, self.more = bytearray(), 0, threading.Condition()       # start: position in the stream of buf[0]
        self.unit = f"nooshome-term-{self.id}"; self.master, slave = pty.openpty(); os.set_blocking(self.master, False); self.resize(cols, rows)
        env = {k: v for k, v in os.environ.items() if not re.match(r"(NOOSHOME|PYTHON|INVOCATION_ID|JOURNAL_STREAM|MEMORY_PRESSURE|SYSTEMD_|MANAGERPID|LISTEN_|NOTIFY_)", k)}
        env.update(TERM="xterm-256color", COLORTERM="truecolor"); sh = env.get("SHELL") or "/bin/bash"
        scope = ["systemd-run", "--user", "--scope", "-q", "--collect", "-p", "SendSIGHUP=yes", "-p", "TimeoutStopSec=3", "--unit", self.unit] if shutil.which("systemd-run") and os.path.exists(os.path.join(env.get("XDG_RUNTIME_DIR") or "/-", "systemd/private")) else []; self.scoped = bool(scope)
        try: self.p = subprocess.Popen(["setsid", "-c", *scope, *(command or [sh, "-l"])], stdin=slave, stdout=slave, stderr=slave, env=env, cwd=os.path.expanduser("~"), umask=0o022)
        except OSError: os.close(self.master); raise Refused(L("Không mở được shell", "Could not start a shell"))
        finally: os.close(slave)
        threading.Thread(target=self._pump, daemon=True).start()
    def _pump(self):
        while True:
            try: select.select([self.master], [], []); b = os.read(self.master, 65536)
            except BlockingIOError: continue
            except OSError: b = b""                         # Linux reports EIO when the last program has closed the terminal
            if not b: break
            with self.more:
                self.buf += b; cut = len(self.buf) - KEEP
                if cut > 0: del self.buf[:cut]; self.start += cut
                self.more.notify_all()
        code = self.p.wait()
        with self.more: self.code = code; self.more.notify_all()
    def read(self, at, wait):
        end = time.monotonic() + wait
        with self.more:
            while self.code is None and at >= self.start + len(self.buf):
                left = end - time.monotonic()
                if left <= 0: break
                self.more.wait(left)
            last = self.start + len(self.buf); lost = at < self.start or at > last; at = self.start if lost else at
            b = bytes(self.buf[at - self.start:at - self.start + 131072]); return {"data": base64.b64encode(b).decode(), "at": at + len(b), "reset": lost, "code": self.code if at + len(b) == last else None}
    def write(self, b):
        if self.code is not None: raise Refused(L("Phiên này đã kết thúc", "This session has ended"))
        end = time.monotonic() + 5
        while b:
            try: b = b[os.write(self.master, b):]
            except BlockingIOError:
                if time.monotonic() > end: raise Refused(L("Chương trình trong terminal không nhận phím", "The program in the terminal is not reading input"))
                time.sleep(.01)
            except OSError: raise Refused(L("Phiên này đã kết thúc", "This session has ended"))
    def resize(self, cols, rows): fcntl.ioctl(self.master, termios.TIOCSWINSZ, struct.pack("HHHH", size(rows, 2, 400), size(cols, 10, 600), 0, 0))
    def front(self):
        """What is running in front: the shell itself, or the program started in it."""
        try:
            g = os.tcgetpgrp(self.master)
            with open(f"/proc/{g}/comm") as f: n = f.read().strip()
            return {"program": n, "cwd": os.readlink(f"/proc/{g}/cwd")}
        except (OSError, ValueError): return {"program": None, "cwd": None}
    def info(self): return {"id": self.id, "name": self.name, "label": self.label, "t": self.t, "code": self.code, **(self.front() if self.code is None else {"program": None, "cwd": None})}
    def close(self):
        if self.code is None:
            if self.scoped: subprocess.run(["systemctl", "--user", "stop", self.unit + ".scope"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20)
            for s in (signal.SIGHUP, signal.SIGKILL):
                try: self.p.wait(1); break
                except subprocess.TimeoutExpired:
                    try: os.killpg(self.p.pid, s)
                    except ProcessLookupError: break

class Terms:
    def __init__(self, command=None): self.all, self.lock, self.command = {}, threading.Lock(), command
    def get(self, a):
        s = self.all.get(str(a.get("id", "")))
        if not s: raise Refused(L("Không thấy phiên terminal này", "Unknown terminal session"))
        return s
    def op_list(self, a): return [s.info() for s in list(self.all.values())]
    def op_open(self, a): return self.start(a, self.command)
    def op_ssh(self, a): return self.start(a, ssh_command(a.get("user"), a["host"], a.get("port", 22)), str(a.get("label", ""))[:40])       # its own word: an older process refuses it instead of opening a local shell
    def start(self, a, command, label=""):
        with self.lock:
            for k in [k for k, s in self.all.items() if s.code is not None]: self._drop(k)
            if len(self.all) >= MAX: raise Refused(L(f"Tối đa {MAX} terminal cùng lúc", f"{MAX} terminals at most"))
            s = Shell(a.get("cols", 80), a.get("rows", 24), str(a.get("name", ""))[:40], command, label); self.all[s.id] = s; return {"id": s.id}
    def op_read(self, a): return self.get(a).read(max(0, int(a.get("at", 0))), min(20, max(0, float(a.get("wait", 0)))))
    def op_write(self, a): self.get(a).write(base64.b64decode(a["data"], validate=True)); return True
    def op_resize(self, a): self.get(a).resize(a["cols"], a["rows"]); return True
    def op_close(self, a): s = self.get(a); s.close(); self._drop(s.id); return True
    def _drop(self, k):
        s = self.all.pop(k, None)
        if s:
            try: os.close(s.master)
            except OSError: pass
    def close(self):
        l = [threading.Thread(target=s.close) for s in list(self.all.values())]
        for x in l: x.start()
        for x in l: x.join(15)
    def handle(self, r):
        f = getattr(self, "op_" + str(r.get("op")), None) if re.fullmatch(r"[a-z]{2,10}", str(r.get("op"))) else None
        if not f: return {"error": L("Lệnh không có trong danh sách", "Operation not on the list")}
        try: return {"result": f(r)}
        except Refused as e: return {"error": str(e)}
        except (KeyError, TypeError, ValueError, OSError, subprocess.SubprocessError) as e: print("term", r.get("op"), type(e).__name__, file=sys.stderr); return {"error": L("Terminal gặp lỗi", "The terminal hit an error")}

class _Conn(socketserver.StreamRequestHandler):
    timeout = 10
    def handle(self):
        import socket
        if struct.unpack("3i", self.request.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))[1] != os.getuid(): return
        try: r = json.loads(self.rfile.readline(200_000)); assert isinstance(r, dict)
        except (ValueError, AssertionError, OSError): return
        try: self.wfile.write(json.dumps(self.server.terms.handle(r)).encode() + b"\n")
        except OSError: pass
class _Server(socketserver.ThreadingMixIn, socketserver.UnixStreamServer): daemon_threads = True

def path(cfg): return os.path.join(cfg.dir, "term", "term.sock")
def serve(p, command=None):
    os.makedirs(os.path.dirname(p), mode=0o700, exist_ok=True)
    if os.path.exists(p): os.unlink(p)
    old = os.umask(0o177); s = _Server(p, _Conn); os.umask(old); s.terms = Terms(command); return s
