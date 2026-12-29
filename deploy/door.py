"""The only way into a member's app. It runs in its own container that shares the app's empty network,
listens on a Unix socket and passes bytes to 127.0.0.1:PORT, both ways. It reads nothing of what it carries."""
import os, socket, sys, threading

def pump(a, b, both):
    """One direction. The end of one side is passed on; the other direction may still have bytes to deliver."""
    try:
        while d := a.recv(65536): b.sendall(d)
        b.shutdown(socket.SHUT_WR)
    except OSError:
        for s in both:
            try: s.shutdown(socket.SHUT_RDWR)
            except OSError: pass
def carry(c, port, slots):
    try:
        with c:
            c.settimeout(60)
            with socket.create_connection(("127.0.0.1", port), 10) as s:
                s.settimeout(60); t = threading.Thread(target=pump, args=(s, c, (s, c)), daemon=True); t.start(); pump(c, s, (s, c)); t.join()
    except OSError: pass
    finally: slots.release()
def main(path, port=8080):
    threading.stack_size(256 * 1024); slots = threading.BoundedSemaphore(32)
    if os.path.lexists(path): os.unlink(path)
    l = socket.socket(socket.AF_UNIX); os.umask(0o177); l.bind(path); l.listen(64)
    while True:
        slots.acquire(); c, _ = l.accept()
        try: threading.Thread(target=carry, args=(c, port, slots), daemon=True).start()
        except RuntimeError: c.close(); slots.release()
if __name__ == "__main__": main(sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 8080)
