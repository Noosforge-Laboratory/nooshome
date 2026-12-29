#!/bin/bash
# sudo bash measure-apps.sh        -> count every program's traffic, QUIC and containers included
# sudo bash measure-apps.sh undo   -> remove it
# Installs one small root service. It opens no port, has no network access of its own, and only NoosHome's user may read its numbers.
set -u
[ "$(id -u)" = 0 ] || { echo "Cần chạy bằng sudo / run with sudo"; exit 1; }
D="$(dirname "$(readlink -f "$0")")"; U=${SUDO_USER:-}; L=/usr/local/lib/nooshome; S=/etc/systemd/system/nooshome-meter.service; J=/run/nooshome-meter/apps.json
undo() { systemctl disable --now nooshome-meter >/dev/null 2>&1; rm -f "$S" "$L/meter.py"; rmdir "$L" 2>/dev/null; systemctl daemon-reload; }
if [ "${1:-}" = undo ]; then undo; echo "Đã gỡ / removed"; exit; fi
[ -n "$U" ] && [ "$U" != root ] || { echo "Chạy bằng sudo từ tài khoản của bạn / run with sudo from your own account"; exit 1; }
[ -x /usr/bin/bpftrace ] || { echo "Cần cài trước / install first: sudo apt install bpftrace"; exit 1; }
# The service must never run a file that a normal program could change, so a root-owned copy is used.
install -d -o root -g root -m 755 "$L"; install -o root -g root -m 755 "$D/meter.py" "$L/meter.py"
echo "Thử chương trình đo / testing…"
T=$(mktemp); if ! timeout 60 /usr/bin/bpftrace --dry-run -e "$("$L/meter.py" --script)" >"$T" 2>&1; then echo "Kernel này không chạy được, chưa cài gì. Dán phần dưới cho mình:"; head -20 "$T"; rm -f "$T"; undo; exit 1; fi; rm -f "$T"
cat > "$S" <<EOF
[Unit]
Description=NoosHome traffic meter (bytes per program)
[Service]
ExecStart=$L/meter.py
Group=$(id -gn "$U")
RuntimeDirectory=nooshome-meter
RuntimeDirectoryMode=0750
Restart=on-failure
RestartSec=20
Nice=5
MemoryMax=250M
NoNewPrivileges=yes
PrivateNetwork=yes
ProtectHome=yes
ProtectSystem=strict
PrivateTmp=yes
RestrictAddressFamilies=AF_UNIX AF_NETLINK
[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload; systemctl enable --now nooshome-meter >/dev/null 2>&1
for i in $(seq 25); do sleep 1; [ -s "$J" ] && { echo "Xong. Đang đếm theo từng app / Done, counting per program:"; head -c 300 "$J"; echo; systemctl show nooshome-meter -p MemoryCurrent; exit 0; }; done
echo "Không có số sau 25 giây, đang gỡ / no numbers, removing"; journalctl -u nooshome-meter -n 15 --no-pager; undo; exit 1
