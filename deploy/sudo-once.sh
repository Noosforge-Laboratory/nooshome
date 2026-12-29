#!/bin/bash
# sudo bash sudo-once.sh        -> the three steps that need root, each of which undoes itself if its own check fails:
#   1. lan-dns.sh  AdGuard answers phones on the home Wi-Fi, firewall opened for the home network only
#   2. harden.sh   NoosHome's web part can no longer see Docker or the home folder
#   3. Tailscale   https://<this machine>:8445 for your own devices only (not Funnel)
# sudo bash sudo-once.sh undo   -> all three back
set -u
[ "$(id -u)" = 0 ] || { echo "Cần chạy bằng sudo / run with sudo"; exit 1; }
D="$(dirname "$(readlink -f "$0")")"; r=0
if [ "${1:-}" = undo ]; then tailscale serve --https=8445 off; bash "$D/harden.sh" undo; bash "$D/lan-dns.sh" undo; exit; fi
echo "== 1/3 DNS + Wi-Fi"; bash "$D/lan-dns.sh" || r=1
echo "== 2/3 Docker"; bash "$D/harden.sh" || r=1
echo "== 3/3 Tailscale"; if tailscale serve --bg --https=8445 http://127.0.0.1:8787 >/dev/null; then echo OK; else echo "Bỏ qua Tailscale / skipped"; r=1; fi
exit $r
