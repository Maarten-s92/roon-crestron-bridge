# Zolder (Logeerkamer) does not turn off by itself: findings and steps

Status: 4 December 2026.

## What is going on

1. **The bridge works.** After 5 minutes of pause it reports Zolder as `standby: true` (off). The processor polls that status every few seconds.
2. **The Logeerkamer uses a generic amplifier "AMp" as Room Audio.** A generic amp has no power feedback, so Crestron Home never learns that the room is off.
3. **The Roon Matrix driver has been stuck since the hot update of 30 November.** The processor log of 2 December 12:09 shows:
   `ProducerConsumerQueue "52846|Roon Matrix" is disposed and cannot queue any new work`
   As a result the route Zolder → AMp timed out. This is the same error as after the previous update; only a **program restart** clears it.
4. **The Zolder Roon source is on matrix input 5**, Keuken on input 1 and "Player A" on input 3. Matrix 0.1.4 assumed input n belongs to zone n, so input 5 grouped Zolder with the **Macbook** instead of Zolder itself.
5. On 3 December at 03:02 the Logeerkamer did turn off. That happened because the bridge was briefly offline, not because of the standby report.

## What was done

- **Matrix 0.1.5** built and uploaded to the processor (`/user/ThirdPartyDrivers/Import/`). It adds one optional setting, **Input IP addresses**: the Roon player IP on each matrix input. Leave it empty to keep the old behaviour (input n = zone n).
- Nothing was changed in the Crestron Home configuration.

## What you need to do (about 10 minutes)

### Step 1: Restart the program
This activates the matrix as version 0.1.5. Last time it took about 15 minutes until everything was back online.

### Step 2: Set the matrix inputs
Roon Matrix → settings → step "Zones" → **Input IP addresses**. Enter the IPs in input order 1, 2, 3, ... Example for the current wiring, where `-` means "no Roon zone of its own":

```
192.168.1.242,192.168.1.243,-,192.168.1.246,192.168.1.245
```

| Input | Player | IP |
|---|---|---|
| 1 | Keuken | 192.168.1.242 |
| 2 | Badkamer (?) | 192.168.1.243 |
| 3 | Player A (no per-zone player) | - |
| 4 | Diretta (?) | 192.168.1.246 |
| 5 | Zolder | 192.168.1.245 |

Rows marked (?) are not verified. Check them in your configuration.

Alternative: connect the Zolder source to input 3 instead, so the input order matches the zone order and this setting is not needed.

### Step 3: Replace "AMp" with the Zone Volume driver (this fixes power-off)
The Zone Volume driver already has an input ("From Roon"), so it can take the place of the generic amp. No new driver is needed.

1. Add a device: **Roon → Zone Volume**, name e.g. "Zolder Vol", IP **192.168.1.245**, port 5005.
2. Connect **Roon Matrix "Zone 3 Output"** to the **"From Roon"** input of Zolder Vol.
3. In the Logeerkamer, set **Room Audio** to "Zolder Vol" instead of "AMp".
4. Remove "AMp" afterwards (or leave it unused).

### Step 4: Test
1. Play something on Zolder in Roon. The Logeerkamer turns on.
2. Pause and wait 5 minutes. The Logeerkamer should now turn off by itself.
3. Group the Logeerkamer with the Keuken in Crestron Home. Zolder and Keuken should then play together in Roon.

If the room does not turn off in test 2, the explanation above is wrong and needs more investigation. If it does, apply the same pattern to the other rooms behind the matrix.

## Matrix 0.3.0 (routing only) — clean reinstall

Built on 4 December 2026 (`AvReceiver_Roon_Matrix_IP.pkg`, 12777 bytes), placed in `/user/ThirdPartyDrivers/Import/`. Replaces 0.1.x and 0.2.0.

- The matrix only routes. Routing input "Player X" to "Player Y Output" groups player Y with player X in Roon. Routing an output back to its own player ungroups it.
- No volume, mute or power in the matrix. Every room behind the matrix gets a **Roon Zone Volume** device as Room Audio. Zone Volume reports the room off after 5 minutes idle, and on room off it pauses Roon, or ungroups the room if it is grouped.
- Settings: **Player 1 … Player 8 IP address**, one field each; leave unused ones empty. Player n is input "Player n" and output "Player n Output".
- A route the bridge does not accept (for example during a bridge restart) is kept and sent again until it succeeds.
- Connector ids changed (`player-n-input` / `player-n-output`), so 0.3.0 is a **clean reinstall**, not an update.

### Reinstall steps
1. Note the current matrix connections and which rooms use the matrix.
2. Remove the Roon Matrix device (and the old generic amps you are replacing).
3. Add the Roon Matrix device again (driver 0.3.0). Bridge IP: the HA host, port 5005.
4. Fill in the player IPs:

| Player | Roon zone | IP |
|---|---|---|
| 1 | Keuken | 192.168.1.242 |
| 2 | Badkamer | 192.168.1.243 |
| 3 | Zolder | 192.168.1.245 |
| 4 | Diretta | 192.168.1.246 |
| 5 | Macbook | 192.168.1.247 |

5. Connect the Roon source of each player to input "Player n".
6. Per room: add a Roon Zone Volume device (IP of that room's player, port 5005), connect "Player n Output" to its "From Roon" input, and make it the room's Room Audio.
7. Restart the program.
8. Test on Zolder: play, pause, wait 5 minutes → room off. Then group Logeerkamer with Keuken.

### Installer note: tidy sources per room
Crestron Home offers every matrix input as a source in every room behind the matrix. To keep the room UI clean, remove the sources a room does not need (Room → Sources), usually leaving only that room's own Roon player.

**Open test:** (on 30 Nov, restricting Allowed Sources per room seemed to stop grouping.) Does grouping still work after removing sources? Group the Logeerkamer with the Keuken while the Logeerkamer no longer lists the Keuken source. Expected: Crestron Home still routes Keuken's input to "Player 3 Output" and Roon groups Zolder with Keuken. If not, a room must keep the sources it should be able to join.

### Test checklist (0.3.0)
- [ ] Matrix online; processor log shows `Players: 1=... 2=...`
- [ ] Each room: source on → room on, Roon plays on that room's player
- [x] Zolder: pause, wait 5 minutes → Logeerkamer turns off by itself
- [x] Room off while playing → Roon pauses
- [x] Group Logeerkamer with Keuken → Zolder and Keuken play together in Roon
- [x] Ungroup (room off or own source) → Zolder leaves the group, Keuken keeps playing
- [ ] Grouping still works with the unused sources removed from the rooms
- [ ] Input order in Crestron Home shows Player 1..8 in order after the clean install
- [ ] Bridge restart while a route is pending → route is sent once the bridge is back

## Notes
- Every hot update of the Matrix driver puts it in the "disposed" state. A program restart is needed after each matrix update.
- Around 03:00 the bridge sometimes goes offline briefly (probably an HA backup or update). Rooms with a Roon source turn off at that moment.

## Matrix 0.3.1 and 0.3.2 (5 December 2026)

- **0.3.1:** every output is its own sub-entity (like a zone of a multi-zone receiver). Without it (0.3.0) Crestron Home treated the matrix as one zone and grouped every room behind it ("Keuken + 3").
- **0.3.2:** only players with an IP address get an input and output (unused Player 6–8 disappear). It also named them after their Roon zone; that proved confusing, because the matrix screen lists inputs and outputs in wiring order, not player order.
- **0.3.3:** fixed numbered names: input **"Player n"**, output **"Output n"**, matching the "Player n IP address" setting. Ids are unchanged, so this is an **update**, not a reinstall. A program restart is still needed after the update.
- **Wiring check:** all Roon sources show as "Roon – Player A Analog Audio" in the matrix screen. Open each link to check that input "Player n" comes from the Roon device with the IP of setting Player n.
- **Bridge fix (deployed 5 Dec):** a player that Roon cannot group with the source is left out of the group instead of making the whole group fail. **Badkamer can never group in Roon** (its "can group with" list is empty); grouping it is ignored.

### Processor access
An SSH key (`~/.ssh/crestron_mc4r`, host alias `mc4r` in `~/.ssh/config`) is added to the `admin` user with `ADDPUBKEYtouser`, so logs can be read without typing a password. Remove it with the processor's user management if no longer wanted.

### Idle-off also ungroups (bridge, 7 December 2026)
When a grouped zone has not played for 5 minutes, the bridge reports it off **and splits the group in Roon**. Before this, a group survived the idle-off, so the next play in one room also played in the other while Crestron Home showed that room off (rooms "half on", app crashes). Tested: Keuken + Zolder paused → split after 5 minutes.
