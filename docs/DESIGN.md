# Roon (and later BluOS) in Crestron Home – design

> **Proof of concept / beta for personal use.** This project is *vibecoded*: written largely by an AI
> assistant (Claude) in conversation, tested only in one house. It emulates an Autonomic MMS and relies on
> undocumented Crestron behaviour. No warranty, not affiliated with Crestron, Autonomic or Roon Labs, and
> any Crestron Home update may break it. Use at your own risk.

Status 2026-11-27. The prototype (`autonomic_probe.py`, Python) works live: every Roon output appears as
its own emulated Autonomic MMS-1E. Crestron Home shows native now playing, cover art, transport, seek,
browse and search.

## 1. Findings that constrain the design

| Question | Answer | Evidence |
|---|---|---|
| Can a driver on the processor provide native media (browse in the Crestron media browser)? | **No.** `ICrpcMediaSource` lives only in Crestron's internal DevKit (Sonos, Autonomic). The public SDK has no equivalent. `ICRPCMediaPlayer` in RADCommon is an empty marker. | Crestron.Tools.Runtime.Drivers.DevKit.dll, RADCommon.dll |
| Can the MMS emulation run on any Crestron processor (Crestron Home or a SIMPL# Pro program on a CP4/MC4)? | **No, not usefully.** UDP/TCP 41794 belong to the processor's own CIP stack, so it cannot answer discovery as another device. A processor has a single LAN IP, and commissioning identifies a device only by `IP:5004`. At best that gives one MMS-5A (6 fixed sources), if manual add by IP works at all. | AUTONOMIC-MMS-1E commissioning profile |
| Can a processor driver serve a web UI? | Yes: `TcpServerWrapper` / `SecureTcpServerWrapper` in the SDK. | Crestron.DeviceDrivers.SDK.dll |
| How do multi-zone streamers (NAD CI 580, 4 outputs) work with Bluesound? | Ultamation's BluOS Source driver runs **on the processor**. You add it once per output with the same IP and a user attribute "output (1-4)". BluOS exposes each output on its own port (11000, 11010, 11020, 11030). This works because the processor connects *to* the player. A native MMS works the other way round: the device is commissioned by IP and connects back to the processor. | Ultamation.Ccd.BluOSSource.dat (port 11000, userAttribute "Specify the output (1-4)") |

Conclusion: **native media needs a small external bridge with its own IP addresses**. Volume and status can
live on the processor through the public SDK.

## 2. Architecture

```
            Roon Core (and/or BluOS players)
               ▲                    ▲
     browse/transport          volume/mute
               │                    │
  ┌────────────┴─────────┐  ┌───────┴─────────────────────┐
  │ Media bridge (HA app) │  │ Processor: Roon platform     │
  │  • 1 MMS-1E per zone  │  │ driver (SDK, net47)          │
  │  • own IP per zone    │  │  • child per output:         │
  │  • web UI             │  │    volume / mute / standby   │
  └────────────┬─────────┘  └───────┬─────────────────────┘
               │ CIP + cip-direct    │
               └──────► Crestron Home ◄
```

### Part A – media bridge (native source), external
- **Host: Home Assistant add-on.** It runs with host networking and `NET_ADMIN` and adds its zone IPs to
  the interface itself (`ip addr add`). No sudo, it survives restarts, and HA's add-on UI (ingress) shows
  the web UI. There is no Crestron processor involved, so C# is not needed.
- **Language:** Python 3, standard library only (as in the prototype), packaged as an add-on image. The
  Python prototype is refactored into modules instead of rewritten.
- **Devices:** one MMS-1E per zone, keyed by a stable id (Roon `output_id`, BluOS `ip:port`). The IP comes
  from a configured pool and is checked with ARP before use. The IP, IP-ID and master are persisted per
  zone, and devices reconnect on restart.
- **Backends:** a backend interface with zones, now playing, transport, volume, a browse tree and search
  prompts.
  - **Roon:** first.
  - **BluOS:** later. It uses HTTP on port 11000 + 10·(output-1), and `/Browse` maps onto the same
    menu/search model. A CI 580 simply becomes four zones, so four MMS-1E devices.
- **Modules:**
  - `mms_cip`: CIP client and joins.
  - `mms_crpc`: IMediaPlayer, IMenu, StatusMsgMenu search popup.
  - `mms_device`: discovery, port 5004 commissioning, IP pool.
  - `backend_roon` (from `roon_client.py`), later `backend_bluos`.
  - `web`.

### Web UI of the bridge ("dynamic like Roon")
1. **Status:** backend connected (Roon extension approved?), processor reachable.
2. **Zones:** every discovered zone with:
   - an **"Offer in Crestron Home"** toggle. New zones show as *"New – available"* and only get an IP and
     appear in Rescan after you enable them;
   - IP, hostname, IP-ID, state (not added / online / offline) and last now playing.
3. **IP pool:** range and exclusions.
4. **Log:** recent lines, secrets filtered.

### Part B – processor driver (volume)
- **A platform driver**, building on `Platform_Roon_RoonCore_IP`. It has one Roon connection and one
  extension approval, with a child per output. The children already implement `audioLevel:*` (relative
  volume, mute, press-and-hold ramp). Change: the child role becomes an audio destination/amplifier
  (volume, mute, standby). Browse and transport go to the bridge.
- **Fallback:** an "IP + zone name" single-device driver, if platform children turn out awkward as
  destinations.
- Outputs without volume control (Zolder, Diretta) get mute only, or are not created.
- **Optional:** a small status page that links to the bridge web UI.

## 3. Scope: proof of concept
- Beta for personal use. Sharing is possible later, as-is, with the disclaimer at the top.
- Everything in English: code, UI strings, docs and the Roon extension name. Replace the
  "Crestron Home (test harness)" extension with a definitive name; this needs a one-time approval in Roon.
- **Artefacts:** an HA add-on repository for the bridge, and a `.pkg` for the platform driver (C#, because
  that part does run on the processor).

## 4. Open decisions
1. Final IP pool: .241–.249 is used now; reserve it in the router (HA must be on the same LAN).
2. Order of work: remaining live tests with the prototype on the Mac, then the HA add-on.

## 5. Still to test with the prototype
- Add the five MMS-1E devices one by one.
- Play from browse and search ("Play Now").
- A new zone appearing dynamically.
- Restart of the bridge and of the processor.
