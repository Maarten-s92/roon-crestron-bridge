#!/bin/sh
# Starts the Roon <-> Crestron Home bridge. The Python code is read from /addons/roon_bridge/app,
# so an update is: copy the new .py files there and restart the add-on (no rebuild).
set -e
OPT=/data/options.json
opt() { jq -r ".$1" "$OPT"; }

APP=/addons/roon_bridge/app
STATE=/share/roon_bridge
mkdir -p "$STATE"

IFACE="$(opt interface)"
if [ -z "$IFACE" ]; then
  IFACE="$(ip route show default | awk '/default/ {print $5; exit}')"
fi
ZONE_IPS="$(opt zone_ips)"

add_ips() {
  for ip in $(echo "$ZONE_IPS" | tr ',' ' '); do
    ip addr add "$ip/32" dev "$IFACE" 2>/dev/null && echo "added $ip on $IFACE" || echo "$ip already on $IFACE"
  done
}
del_ips() {
  for ip in $(echo "$ZONE_IPS" | tr ',' ' '); do
    ip addr del "$ip/32" dev "$IFACE" 2>/dev/null || true
  done
}

add_ips
trap 'del_ips; kill $PID 2>/dev/null; exit 0' TERM INT

BRIDGE_LOG="" python3 -u -B "$APP/autonomic_probe.py" \
  --watch "$(opt crestron_processor)" \
  --per-zone-ips "$ZONE_IPS" \
  --roon "$(opt roon_core)" \
  --roon-store "$STATE/roon.store" \
  --map "$(opt zone_map)" \
  --exclude "$(opt exclude)" \
  --idle-off "$(opt idle_off_seconds)" &
PID=$!
wait $PID
del_ips
