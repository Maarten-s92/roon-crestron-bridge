#!/bin/sh
# Collects a bug report for the Roon <-> Crestron Home bridge into ~/Diretta/bugreports/<timestamp>/:
#   bridge.log    - bridge log of the last N minutes (from the HA add-on, http://<zone ip>:5005/bugreport)
#   processor.err - recent errors from the MC4-R ("err" over SSH, needs the mc4r key)
#   processor.log - processor diagnostic log lines of the last N minutes, Roon/media related
#   note.txt      - what went wrong (first argument)
# Usage:  bugreport.sh "Keuken: screen closes when selecting Roon" [minutes, default 15]
# Mark the moment of a bug from any device on the LAN first, so it is easy to find:
#   http://192.168.1.242:5005/bugreport/mark?note=keuken-crash
set -u
NOTE="${1:-no description}"
MIN="${2:-15}"
BRIDGE="${BRIDGE_IP:-192.168.1.242}"
OUT="$HOME/Diretta/bugreports/$(date +%Y-%m-%d_%H%M%S)"
mkdir -p "$OUT"
printf '%s\n%s\n' "$(date)" "$NOTE" > "$OUT/note.txt"

curl -s -m 20 "http://$BRIDGE:5005/bugreport?min=$MIN" > "$OUT/bridge.log" || echo "bridge not reachable" > "$OUT/bridge.log"

ssh -o BatchMode=yes -o ConnectTimeout=8 mc4r "err" > "$OUT/processor.err" 2>&1 || true

DIAG="$(date +%Y-%m-%d).log"
TMP="$OUT/.diag"
if sftp -o BatchMode=yes "mc4r:/rm/SeawolfDiagnostic/$DIAG" "$TMP" >/dev/null 2>&1; then
  CUT="$(date -v-"$MIN"M +%H:%M:%S)"
  awk -v cut="$CUT" 'match($0, /\[[0-9][0-9]:[0-9][0-9]:[0-9][0-9]\]/) { t = substr($0, RSTART + 1, 8); if (t >= cut) print }' "$TMP" \
    | grep -iE 'roon|media|matrix|autonomic|error|exception|ClientDisconnect|RegisterClient' \
    | grep -v 'GetAllDoorStates' > "$OUT/processor.log"
  rm -f "$TMP"
else
  echo "diagnostic log not available" > "$OUT/processor.log"
fi

echo "$OUT"
wc -l "$OUT"/*.log "$OUT/processor.err" | sed 's/^/  /'
