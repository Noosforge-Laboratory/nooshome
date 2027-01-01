#!/bin/bash
# Lets your own account start, stop and restart a few system services, and reboot or shut down, without a password,
# so that the buttons of the Telegram bot work. Run once:  sudo bash deploy/bot-rights.sh
# Take it back:  sudo bash deploy/bot-rights.sh undo
# This holds for every program that runs as you, not only for NoosHome.
set -eu
[ "$(id -u)" = 0 ] || { echo "Chạy với sudo / run with sudo"; exit 1; }
F=/etc/polkit-1/rules.d/49-nooshome-bot.rules; W="${SUDO_USER:-}"
if [ "${1:-}" = undo ]; then rm -f "$F"; echo "Đã gỡ / removed"; exit 0; fi
[[ "$W" =~ ^[a-z_][a-z0-9_-]*$ ]] && [ "$W" != root ] || { echo "Chạy bằng sudo từ tài khoản của bạn / use sudo from your own account"; exit 1; }
L=""; for u in rustdesk warp-svc AdGuardHome; do if systemctl cat "$u.service" >/dev/null 2>&1; then L="$L\"$u.service\", "; fi; done
T=$(mktemp); trap 'rm -f "$T"' EXIT
cat > "$T" <<J
// Written by NoosHome, deploy/bot-rights.sh
polkit.addRule(function (action, subject) {
    if (subject.user !== "$W") return;
    var units = [${L%, }], power = ["reboot", "reboot-multiple-sessions", "power-off", "power-off-multiple-sessions"];
    if (action.id === "org.freedesktop.systemd1.manage-units" && units.indexOf(action.lookup("unit")) >= 0 && ["start", "stop", "restart"].indexOf(action.lookup("verb")) >= 0
        && !(action.lookup("unit") === "AdGuardHome.service" && action.lookup("verb") === "stop")) return polkit.Result.YES;
    for (var i = 0; i < power.length; i++) if (action.id === "org.freedesktop.login1." + power[i]) return polkit.Result.YES;
});
J
install -m 644 "$T" "$F"; echo "Đã cấp quyền cho / rights given to $W: ${L%, } + reboot, poweroff"
