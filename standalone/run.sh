#!/bin/sh
# Runs the Roon <-> Crestron Home bridge without Home Assistant (Linux or macOS, Python 3.8+).
# Needs root for the IP aliases:  sudo ./run.sh [bridge.conf]
# Stop with Ctrl+C; the IP aliases are removed again.
set -e
HERE="$(cd "$(dirname "$0")" && pwd)"
CONF="${1:-$HERE/bridge.conf}"
[ -f "$CONF" ] || { echo "No $CONF - copy bridge.conf.example to bridge.conf and edit it."; exit 1; }
. "$CONF"

APP="${APP:-$HERE/../bridge}"
[ -f "$APP/autonomic_probe.py" ] || APP="$HERE"          # Docker image: code next to run.sh
case "$STATE_DIR" in /*) ;; *) STATE_DIR="$HERE/$STATE_DIR" ;; esac
mkdir -p "$STATE_DIR"
OS="$(uname -s)"

if [ -z "$INTERFACE" ]; then
  if [ "$OS" = "Darwin" ]; then
    INTERFACE="$(route -n get default | awk '/interface:/ {print $2}')"
  else
    INTERFACE="$(ip route show default | awk '/default/ {print $5; exit}')"
  fi
fi

add_ips() {
  for ip in $(echo "$ZONE_IPS" | tr ',' ' '); do
    if [ "$OS" = "Darwin" ]; then
      ifconfig "$INTERFACE" alias "$ip" netmask 255.255.255.255
    else
      ip addr add "$ip/32" dev "$INTERFACE" 2>/dev/null || echo "$ip already on $INTERFACE"
    fi
  done
}
del_ips() {
  for ip in $(echo "$ZONE_IPS" | tr ',' ' '); do
    if [ "$OS" = "Darwin" ]; then
      ifconfig "$INTERFACE" -alias "$ip" 2>/dev/null || true
    else
      ip addr del "$ip/32" dev "$INTERFACE" 2>/dev/null || true
    fi
  done
}

echo "Adding zone IPs on $INTERFACE: $ZONE_IPS"
add_ips
trap 'del_ips; kill $PID 2>/dev/null; exit 0' TERM INT

BRIDGE_LOG="$STATE_DIR/bridge.log" python3 -u -B "$APP/autonomic_probe.py" \
  --watch "$CRESTRON_PROCESSOR" \
  --per-zone-ips "$ZONE_IPS" \
  --roon "$ROON_CORE" \
  --roon-store "$STATE_DIR/roon.store" \
  --map "$ZONE_MAP" \
  --exclude "$EXCLUDE" \
  --idle-off "$IDLE_OFF_SECONDS" &
PID=$!
wait $PID
del_ips
