# Roon Matrix (classic AV Switcher)

Vibecoded proof of concept — not supported by Roon, Crestron or Autonomic.

Same function as `AvReceiver_Roon_Matrix_IP` (routing only), but built on the classic RAD **AV Switcher** driver type.
In that type the inputs and outputs are ordered lists in the embedded JSON, so Crestron Home shows them as
Player 1..8 and Output 1..8 in that order (the entity-model matrix could not control the order).

- Routing input "Player X" to "Output Y" calls `http://<player Y IP>:5005/zone/group?with=<player X IP>` on the Roon bridge.
  Routing Output Y to its own player, or to nothing, ungroups it. Failed calls are retried.
- Device IP / port: the Roon bridge host (Home Assistant), port 5005. The TCP connection is only used for the online state.
- Settings: **Player 1..8 IP address** (user attributes). Leave unused players empty.
- Volume, mute and power: one **Roon Zone Volume** device per room, connected to "Output n".

Build: `dotnet build -c Release` (needs the SimplSharp interface dlls from the ManifestUtil package, see the csproj).

## Installer notes
- After adding the matrix, Crestron Home offers the matrix sources in the rooms again: untick the rooms/sources that should not show them, every time the matrix is (re)added.
