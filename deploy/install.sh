#!/bin/bash
# Install for the current user. No sudo, no network port beyond 127.0.0.1:8787.
set -eu
D="$(dirname "$(dirname "$(readlink -f "$0")")")"; U="$HOME/.config/systemd/user"
python3 -c 'import sys; sys.exit(sys.version_info < (3, 12))' || { echo "Cần Python 3.12 trở lên / Python 3.12 or newer is needed"; exit 1; }
if ss -Hltn "sport = :8787" | grep -q . && ! systemctl --user -q is-active nooshome; then echo "Cổng 8787 đang bận / port 8787 is in use"; exit 1; fi
mkdir -p "$U"; for s in nooshome-helper nooshome-term nooshome-portal nooshome-bot nooshome; do sed "s|@DIR@|$D|" "$D/deploy/$s.service" > "$U/$s.service"; done
systemctl --user daemon-reload; systemctl --user enable -q nooshome-helper nooshome; systemctl --user restart nooshome-helper nooshome; systemctl --user try-restart nooshome-portal nooshome-bot
for i in $(seq 20); do curl -fs -o /dev/null http://127.0.0.1:8787/api/me && break; sleep .5; done
curl -fs -o /dev/null http://127.0.0.1:8787/api/me || { echo "Chưa chạy được / did not start"; journalctl --user -u nooshome -n 15 --no-pager; exit 1; }
echo "NoosHome: http://127.0.0.1:8787"; echo "Tạo tài khoản đầu tiên / first account: $D/nooshome.sh setup-code"
