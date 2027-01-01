#!/bin/bash
# sudo bash measure-disks.sh        -> read the health of the disks (SMART) once an hour
# sudo bash measure-disks.sh undo   -> remove it
# Installs one small root job. It opens no port, has no network access, and only NoosHome's user may read its numbers.
set -u
[ "$(id -u)" = 0 ] || { echo "Cần chạy bằng sudo / run with sudo"; exit 1; }
D="$(dirname "$(readlink -f "$0")")"; U=${SUDO_USER:-}; L=/usr/local/lib/nooshome; S=/etc/systemd/system/nooshome-disks; J=/run/nooshome-disks/disks.json
undo() { systemctl disable --now nooshome-disks.timer >/dev/null 2>&1; systemctl stop nooshome-disks.service >/dev/null 2>&1; rm -f "$S.service" "$S.timer" "$L/disks.py" "$J"; rmdir "$L" /run/nooshome-disks 2>/dev/null; systemctl daemon-reload; }
if [ "${1:-}" = undo ]; then undo; echo "Đã gỡ / removed"; exit; fi
[ -n "$U" ] && [ "$U" != root ] || { echo "Chạy bằng sudo từ tài khoản của bạn / run with sudo from your own account"; exit 1; }
[ -x /usr/sbin/smartctl ] || { echo "Cần cài trước / install first: sudo apt install smartmontools"; exit 1; }
# The job must never run a file that a normal program could change, so a root-owned copy is used.
install -d -o root -g root -m 755 "$L"; install -o root -g root -m 755 "$D/disks.py" "$L/disks.py"
cat > "$S.service" <<EOF
[Unit]
Description=NoosHome disk health (SMART)
[Service]
Type=oneshot
ExecStart=$L/disks.py
Group=$(id -gn "$U")
RuntimeDirectory=nooshome-disks
RuntimeDirectoryMode=0750
RuntimeDirectoryPreserve=yes
TimeoutStartSec=300
Nice=10
NoNewPrivileges=yes
PrivateNetwork=yes
ProtectHome=yes
ProtectSystem=strict
PrivateTmp=yes
RestrictAddressFamilies=AF_UNIX
EOF
cat > "$S.timer" <<EOF
[Unit]
Description=NoosHome disk health, once an hour
[Timer]
OnBootSec=2min
OnUnitActiveSec=1h
[Install]
WantedBy=timers.target
EOF
systemctl daemon-reload; systemctl enable --now nooshome-disks.timer >/dev/null 2>&1
if systemctl start nooshome-disks.service && [ -s "$J" ]; then echo "Xong / Done:"; head -c 600 "$J"; echo; exit 0; fi
echo "Không đọc được, đang gỡ / could not read, removing"; journalctl -u nooshome-disks -n 15 --no-pager; undo; exit 1
