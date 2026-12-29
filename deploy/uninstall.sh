#!/bin/bash
# Removes the services and keeps the data (~/.local/share/nooshome).
set -u
systemctl --user disable --now nooshome nooshome-helper nooshome-term 2>/dev/null; rm -f "$HOME/.config/systemd/user/nooshome.service" "$HOME/.config/systemd/user/nooshome-helper.service" "$HOME/.config/systemd/user/nooshome-term.service"; systemctl --user daemon-reload
echo "Đã gỡ dịch vụ. Dữ liệu còn ở / data kept in: ${NOOSHOME_DATA:-$HOME/.local/share/nooshome}"
