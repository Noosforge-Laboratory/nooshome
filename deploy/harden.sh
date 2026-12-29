#!/bin/bash
# sudo bash harden.sh        -> run the web part as a locked-down system service that cannot see Docker or your home folder
# sudo bash harden.sh undo   -> back to the user service
set -u
[ "$(id -u)" = 0 ] && [ -n "${SUDO_USER:-}" ] || { echo "Chạy bằng sudo / run with sudo"; exit 1; }
D="$(dirname "$(dirname "$(readlink -f "$0")")")"; I=$(id -u "$SUDO_USER"); H=$(getent passwd "$SUDO_USER" | cut -d: -f6); S=/etc/systemd/system/nooshome-web.service; X="$H/.local/share/nooshome"
me() { sudo -u "$SUDO_USER" XDG_RUNTIME_DIR=/run/user/$I systemctl --user "$@"; }
up() { for i in $(seq 20); do curl -fs -o /dev/null http://127.0.0.1:8787/api/me && return 0; sleep .5; done; return 1; }
undo() { systemctl disable --now nooshome-web 2>/dev/null; rm -f "$S"; systemctl daemon-reload; me enable --now nooshome; }
if [ "${1:-}" = undo ]; then undo; up && echo "Đã trở lại / back"; exit; fi
cat > "$S" <<U
[Unit]
Description=NoosHome web, without access to Docker
After=network-online.target user@$I.service
Wants=network-online.target user@$I.service
[Service]
User=$SUDO_USER
WorkingDirectory=$D
ExecStart=/usr/bin/python3 -m nooshome serve
Environment=PYTHONDONTWRITEBYTECODE=1
Restart=always
RestartSec=5
TimeoutStopSec=20
MemoryMax=250M
CPUWeight=30
TasksMax=120
UMask=0077
NoNewPrivileges=yes
CapabilityBoundingSet=
ProtectSystem=strict
ProtectHome=tmpfs
BindReadOnlyPaths=$D
BindPaths=$X
InaccessiblePaths=-/run/docker.sock -/run/user/$I -/run/dbus -/run/containerd
PrivateTmp=yes
PrivateDevices=yes
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectControlGroups=yes
RestrictSUIDSGID=yes
RestrictNamespaces=yes
LockPersonality=yes
RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6 AF_NETLINK
[Install]
WantedBy=multi-user.target
U
me disable --now nooshome; systemctl daemon-reload; systemctl enable -q nooshome-web; systemctl restart nooshome-web
up || { echo "Không chạy được, đang hoàn tác / failed, undoing"; journalctl -u nooshome-web -n 10 --no-pager; undo; exit 1; }
P=$(systemctl show -p MainPID --value nooshome-web); nsenter -t "$P" -m test -S /run/docker.sock && { echo "Vẫn thấy Docker, đang hoàn tác / Docker still visible, undoing"; undo; exit 1; }
echo "Xong. Phần web không còn thấy Docker. / Done. The web part cannot see Docker."
