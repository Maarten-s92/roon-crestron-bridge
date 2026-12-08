# Roon ↔ Crestron Home bridge

**Vibecoded proof of concept for private use.** Not supported by Roon Labs, Crestron or Autonomic.
Use at your own risk.

Native Roon in Crestron Home, without a Roon driver from Crestron:

- **Bridge** (`bridge/`, runs as a Home Assistant add-on): emulates one Autonomic MMS-1E media server
  per Roon output, each on its own IP alias. Crestron Home adds them as normal Autonomic sources with
  browse, search, transport and now playing. Every IP also serves a small zone API on port 5005
  (status, power, volume, mute, grouping).
- **Roon – Matrix AV** (`drivers/AvSwitcher_Roon_Matrix_IP`): a classic AV Switcher driver.
  Crestron Home routes "Player n" to "Output n"; the bridge turns a route into a Roon group.
- **Roon Zone Volume** (`drivers/AvReceiver_Roon_ZoneVolume_IP`): per-room volume, mute and power
  on a Roon output through the zone API.

## Layout
| Path | What |
|------|------|
| `bridge/autonomic_probe.py` | MMS-1E emulation, Crestron discovery/CIP/CRPC, zone API, bug-report endpoints |
| `bridge/roon_client.py` | Minimal Roon extension client (browse, transport, zones, grouping) |
| `bridge/bugreport.sh` | Collects bridge and processor logs for an issue (macOS) |
| `ha-addon/roon_crestron_bridge/` | Home Assistant local add-on (config, Dockerfile, run.sh) |
| `drivers/` | Crestron Home drivers (.NET Framework 4.7, Crestron DevKit 30.0.9) |
| `docs/` | Design notes and test log |

## Install (short)
1. Copy `ha-addon/roon_crestron_bridge/` to `/addons/roon_bridge/` on Home Assistant and the files of
   `bridge/` to `/addons/roon_bridge/app/`. Install the local add-on, set the options and start it.
2. Approve "Roon Crestron Bridge" in Roon > Settings > Extensions.
3. In Crestron Home, add the discovered Autonomic MMS sources (one per Roon zone).
4. Build the drivers (`dotnet build -c Release` in each driver folder), import the `.pkg` in
   Crestron Home and add the Matrix AV and Zone Volume devices with the zone IPs.

## Updating the bridge
Copy the new `.py` files to `/addons/roon_bridge/app/` and restart the add-on. No rebuild is needed.
Crestron Home reconnects to the sources within about a minute.

## Reporting bugs and feedback
Use **Issues** > *New issue* and pick "Bug report" or "Feedback / idea". For a bug, attach logs:

- Right after the bug, mark the moment from any device on the LAN:
  `http://<zone ip>:5005/bugreport/mark?note=what-happened`
- Get the bridge log of the last 30 minutes: `http://<zone ip>:5005/bugreport?min=30`
- Or run `bridge/bugreport.sh "short description" 15` on a Mac with SSH access to the processor. It
  collects the bridge log, processor errors and the relevant processor log lines in one folder.

The bridge keeps its log in `/share/roon_bridge/bridge.log` (5 files of 5 MB). It never logs the Roon
token. Check logs for anything private before attaching them to a public issue.
