#!/bin/bash
# sudo bash lan-dns.sh        -> phones on the home Wi-Fi can use AdGuard on this machine, and open NoosHome
# sudo bash lan-dns.sh undo   -> back to how it was
# Opens ports for the home network only, never for the Internet. The router's DHCP is not touched.
set -u
Y=${ADGUARD_YAML:-/opt/AdGuardHome/AdGuardHome.yaml}; B=$Y.before-lan; C=/etc/sysctl.d/60-nooshome.conf; M=/etc/nooshome-lan
edit() { python3 -I - "$Y" "$1" <<'P'
import re, sys
p, ip = sys.argv[1:]; t = open(p).read(); m = re.search(r"(?m)^dns:\n(?:[ #].*\n|\n)*?  bind_hosts:\n((?:\s*- .*\n)+)", t)
if not m: sys.exit("bind_hosts?")
if re.search(r"-\s*[\"']?(0\.0\.0\.0|%s|::)[\"']?\s*$" % re.escape(ip), m[1], re.M): sys.exit(0)
ind = re.match(r"\s*", m[1])[0]; t = t[:m.end(1)] + f"{ind}- {ip}\n" + t[m.end(1):]; open(p, "w").write(t)
P
}
unedit() { python3 -I - "$Y" "$1" <<'P'
import re, sys
p, ip = sys.argv[1:]; t = open(p).read(); m = re.search(r"(?m)^dns:\n(?:[ #].*\n|\n)*?  bind_hosts:\n((?:\s*- .*\n)+)", t)
if m: open(p, "w").write(t[:m.start(1)] + re.sub(r"(?m)^\s*- [\"']?%s[\"']?\s*\n" % re.escape(ip), "", m[1]) + t[m.end(1):])
P
}
[ "${1:-}" = unedit-only ] && { unedit "$2"; exit; }
[ "${1:-}" = edit-only ] && { edit "$2"; exit; }
[ "$(id -u)" = 0 ] || { echo "Cần chạy bằng sudo / run with sudo"; exit 1; }
ask() { python3 -I - "$1" "$2" <<'P'
import socket, struct, sys
q = b"\x12\x34\x01\0\0\1\0\0\0\0\0\0\7example\3com\0\0\1\0\1"
try:
    if sys.argv[2] == "udp": s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.settimeout(4); s.sendto(q, (sys.argv[1], 53)); r = s.recv(4096)
    else: s = socket.create_connection((sys.argv[1], 53), 4); s.sendall(struct.pack(">H", len(q)) + q); r = s.recv(4096)[2:]
except OSError: sys.exit(1)
sys.exit(0 if r[:2] == b"\x12\x34" and r[3] & 15 == 0 else 1)
P
}
try() { for i in $(seq 8); do ask "$1" "$2" && return 0; sleep 2; done; return 1; }
undo() {
  if [ -f "$M" ]; then . "$M"; for p in 53/udp 53/tcp 8788/tcp; do ufw delete allow from "$NET" to "$IP" port "${p%/*}" proto "${p#*/}" >/dev/null 2>&1; done; fi
  # Only the added address is taken out again, so rules and settings made since are kept.
  if [ -f "$M" ]; then systemctl stop AdGuardHome; unedit "$IP"; systemctl start AdGuardHome; fi
  rm -f "$C" "$M"; sysctl -q -w net.ipv4.ip_nonlocal_bind=0
}
if [ "${1:-}" = undo ]; then undo; try 127.0.0.1 udp && echo "Đã hoàn tác / undone" || echo "Đã hoàn tác nhưng DNS chưa trả lời / undone, DNS not answering yet"; exit; fi
[ -f "$Y" ] || { echo "Không thấy $Y"; exit 1; }; [ ! -e "$M" ] || { echo "Đã cài rồi. Muốn làm lại thì chạy undo trước. / Already done, run undo first."; exit 1; }
DEV=$(ip -4 route show default | awk '{print $5; exit}'); IP=$(ip -4 -o addr show dev "$DEV" scope global | awk '{print $4; exit}'); NET=$(python3 -I -c 'import ipaddress,sys; n=ipaddress.ip_interface(sys.argv[1]); sys.exit(1) if not n.is_private else print(n.network)' "$IP") || { echo "Không thấy mạng nội bộ"; exit 1; }; IP=${IP%/*}
ss -Hlun "sport = :53" | grep -qF "$IP:53" && { echo "Cổng 53 ở $IP đã có chương trình khác dùng / port 53 is taken"; exit 1; }
printf 'IP=%s\nNET=%s\n' "$IP" "$NET" > "$M"
# AdGuard starts before Wi-Fi has an address. Without this it would fail at boot and this laptop would lose DNS too.
echo "net.ipv4.ip_nonlocal_bind=1" > "$C"; sysctl -q -p "$C"
systemctl stop AdGuardHome; cp -p "$Y" "$B"; edit "$IP" || { echo "Không sửa được cấu hình, đang hoàn tác"; undo; exit 1; }; systemctl start AdGuardHome
for a in "127.0.0.1 udp" "$IP udp" "$IP tcp"; do try $a || { echo "Không trả lời ở $a, đang hoàn tác / no answer, undoing"; undo; exit 1; }; done
if ufw status | grep -q "Status: active"; then for p in 53/udp 53/tcp 8788/tcp; do ufw allow from "$NET" to "$IP" port "${p%/*}" proto "${p#*/}" comment nooshome >/dev/null || { echo "Tường lửa lỗi, đang hoàn tác"; undo; exit 1; }; done; fi
echo "Xong. AdGuard trả lời ở $IP:53 cho mạng $NET. / Done."
echo "Bước cuối trên router: đặt DNS trong DHCP thành $IP, và giữ cố định IP này cho laptop. / Last step on the router: set the DHCP DNS to $IP and reserve that address for this laptop."
