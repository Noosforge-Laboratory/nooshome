#!/bin/bash
# Removes the services and keeps the data (~/.local/share/nooshome).
set -u
systemctl --user disable --now nooshome nooshome-helper nooshome-term nooshome-portal nooshome-bot 2>/dev/null; rm -f "$HOME/.config/systemd/user/nooshome.service" "$HOME/.config/systemd/user/nooshome-helper.service" "$HOME/.config/systemd/user/nooshome-term.service" "$HOME/.config/systemd/user/nooshome-portal.service" "$HOME/.config/systemd/user/nooshome-bot.service"; systemctl --user daemon-reload
# Members' apps are containers of their own and would go on running.
command -v docker >/dev/null && docker --context default ps -aq --filter label=nooshome.portal=1 | xargs -r docker --context default rm -f >/dev/null
[ -e /etc/systemd/system/nooshome-disks.timer ] && echo "Còn việc đọc ổ đĩa / disk job left: sudo bash deploy/measure-disks.sh undo"
echo "Đã gỡ dịch vụ. Dữ liệu còn ở / data kept in: ${NOOSHOME_DATA:-$HOME/.local/share/nooshome}"
