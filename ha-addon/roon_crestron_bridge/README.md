# Roon Crestron Bridge (Home Assistant add-on)

**Vibecoded proof of concept for private use.** Not supported by Roon Labs, Crestron or Autonomic.

The add-on runs `autonomic_probe.py`: one emulated Autonomic MMS-1E per Roon output, each on its own
IP alias, so Crestron Home sees every Roon zone as a native media player. The same IPs serve the
zone volume API (port 5005) for the "Roon Zone Volume" Crestron driver.

## Layout on Home Assistant
- `/addons/roon_bridge/` – this add-on (config.yaml, Dockerfile, run.sh)
- `/addons/roon_bridge/app/` – the bridge code (`autonomic_probe.py`, `roon_client.py`)
- `/share/roon_bridge/roon.store` – Roon pairing token (secret, keep out of git)
- `/share/roon_bridge/roon.store.zones.json` – zone mapping and the Crestron IP-IDs per zone (without it the zones register without IP-ID and Crestron Home shows them offline)

## Update
Copy new `.py` files to `/addons/roon_bridge/app/` and restart the add-on (`hassio.addon_restart`,
addon `local_roon_crestron_bridge`). No rebuild is needed.

## Network
The add-on uses the host network and adds the zone IPs as /32 aliases on the default interface at
start (removed on stop). The same IPs must not be in use anywhere else.
