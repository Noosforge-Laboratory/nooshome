#!/bin/sh
# Egress sidecar for local CI jobs. It runs in its own network namespace, which the job container joins
# (--network container:<this>). The job has no NET_ADMIN and cannot change these rules.
# Policy is an allow-list (default: reject):
#   * loopback and replies to connections the job opened
#   * NO DNS at all (port 53 is closed, so DNS cannot be used as a tunnel). The registry names reach the job
#     through --add-host entries that the bot resolved on the host and put on this container.
#   * RFC 1918, loopback, link-local, CGNAT (100.64/10, Tailscale), benchmark, documentation, multicast,
#     reserved ranges are rejected FIRST (so even a wrong address list cannot open a path to the host or LAN)
#   * TCP 443 only to the public IPv4 addresses in CI_ALLOW_IPS (the registry addresses)
#   * IPv6 is rejected; nothing may connect in from outside
set -eu
PRIV="0.0.0.0/8, 10.0.0.0/8, 100.64.0.0/10, 127.0.0.0/8, 169.254.0.0/16, 172.16.0.0/12, 192.0.0.0/24, 192.0.2.0/24, 192.168.0.0/16, 198.18.0.0/15, 198.51.100.0/24, 203.0.113.0/24, 224.0.0.0/4, 240.0.0.0/4"
IPS=$(echo "${CI_ALLOW_IPS:-}" | tr ',' ' ' | tr -s ' ' | sed 's/^ //; s/ $//')
for ip in $IPS; do
  echo "$ip" | grep -Eq '^([0-9]{1,3}\.){3}[0-9]{1,3}$' || { echo "egress: bad address $ip" >&2; exit 1; }
done
[ -n "$IPS" ] || { echo "egress: CI_ALLOW_IPS is empty" >&2; exit 1; }
ELS=$(echo "$IPS" | tr ' ' '\n' | sort -u | paste -sd, -)
RULES=/tmp/egress.nft
{
  echo "table inet noospire_ci"
  echo "delete table inet noospire_ci"
  echo "table inet noospire_ci {"
  echo "  set allow4 { type ipv4_addr; elements = { $ELS }; }"
  echo "  chain output {"
  echo "    type filter hook output priority 0; policy drop;"
  echo "    oif \"lo\" accept"
  echo "    ct state established,related accept"
  echo "    ip daddr { $PRIV } counter reject with icmpx admin-prohibited"
  echo "    ip daddr @allow4 tcp dport 443 accept"
  echo "    counter reject with icmpx admin-prohibited"
  echo "  }"
  echo "  chain input {"
  echo "    type filter hook input priority 0; policy drop;"
  echo "    iif \"lo\" accept"
  echo "    ct state established,related accept"
  echo "  }"
  echo "}"
} > "$RULES"
nft -f "$RULES"
nft list table inet noospire_ci
touch /tmp/egress.ready
echo "egress policy applied (allowed: $ELS)"
trap 'exit 0' TERM INT
while :; do sleep 30 & wait $!; done
