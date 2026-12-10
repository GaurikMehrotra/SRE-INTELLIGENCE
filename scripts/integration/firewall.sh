#!/bin/sh
# Usage: firewall.sh up|down   (root; Linux iptables)
# Lets processes running as nobody (uid 65534, the sandboxed observability tools) talk only to the
# local integration ports on 127.0.0.1, and rejects everything else they send, IPv4 and IPv6.
set -eu
C="-m comment --comment sentinel-obs"
U="-m owner --uid-owner 65534"
case "${1:-}" in
up)
  iptables -A OUTPUT -o lo $U -m state --state ESTABLISHED,RELATED $C -j ACCEPT
  # Demo services, collector/self metrics, Prometheus, Alertmanager, Tempo/Loki gRPC, worker metrics, health.
  iptables -A OUTPUT -o lo -d 127.0.0.1 -p tcp $U -m multiport \
    --dports 8080:8086,8888,9090,9093,9095,9096,9100,13133 $C -j ACCEPT
  # Loki, Tempo, OTLP in, OTLP to Tempo, memberlist, SENTINEL API (Alertmanager webhook).
  iptables -A OUTPUT -o lo -d 127.0.0.1 -p tcp $U -m multiport \
    --dports 3100,3200,4317,4318,4417,4418,7946,8000 $C -j ACCEPT
  iptables -A OUTPUT $U $C -j REJECT
  ip6tables -A OUTPUT $U $C -j REJECT
  ;;
down)
  for t in iptables ip6tables; do
    $t -S OUTPUT | grep -- '--comment sentinel-obs' | sed 's/^-A /-D /' | while read -r rule; do
      eval "$t $rule"
    done
  done
  ;;
*) echo "usage: $0 up|down" >&2; exit 2 ;;
esac
