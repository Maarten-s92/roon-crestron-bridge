#!/usr/bin/env python3
"""Autonomic Mirage Media Server probe.

Pretends to be an Autonomic media server on this computer and logs everything a client
(Crestron Home) sends: discovery traffic (SSDP / mDNS / UDP broadcasts) and every command on
the control ports. Replies are best-effort guesses from Autonomic's public protocol docs, with
fixed demo data (no Roon connection yet). Purpose: learn exactly what Crestron Home asks for.

Usage:  python3 autonomic_probe.py [--watch 192.168.1.200] [--banner5004]
Stop with Ctrl+C. Log: autonomic_probe.log next to this script.
"""
import argparse
import datetime
import json
import re
import os
import select
import socket
import time
import struct
import sys
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
LOG_PATH = os.environ.get("BRIDGE_LOG", os.path.join(HERE, "autonomic_probe.log"))   # "" = stdout only
if not LOG_PATH and os.path.isdir("/share/roon_bridge"):
    LOG_PATH = "/share/roon_bridge/bridge.log"      # HA add-on: persistent log for bug reports
LOG_MAX_BYTES = 5 * 1024 * 1024
LOG_KEEP = 5                                        # bridge.log.1 .. bridge.log.5
_log_lock = threading.Lock()


def _rotate_log():
    try:
        if os.path.getsize(LOG_PATH) < LOG_MAX_BYTES:
            return
    except OSError:
        return
    for i in range(LOG_KEEP - 1, 0, -1):
        if os.path.exists("%s.%d" % (LOG_PATH, i)):
            os.replace("%s.%d" % (LOG_PATH, i), "%s.%d" % (LOG_PATH, i + 1))
    os.replace(LOG_PATH, LOG_PATH + ".1")


def log(kind, msg):
    now = datetime.datetime.now()
    line = "%s %-8s %s" % (now.strftime("%H:%M:%S.%f")[:-3], kind, msg)
    with _log_lock:
        print(line, flush=True)
        if LOG_PATH:
            try:
                _rotate_log()
                with open(LOG_PATH, "a", encoding="utf-8") as f:
                    f.write("%s %s\n" % (now.strftime("%Y-%m-%d"), line))
            except OSError:
                pass


def log_tail(minutes=30, max_lines=20000):
    """Log lines of the last `minutes` (current file plus .1), for /bugreport."""
    if not LOG_PATH:
        return []
    cutoff = (datetime.datetime.now() - datetime.timedelta(minutes=minutes)).strftime("%Y-%m-%d %H:%M:%S")
    lines = []
    for path in (LOG_PATH + ".1", LOG_PATH):
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                lines.extend(l for l in f if l[:19] >= cutoff)
        except OSError:
            pass
    return lines[-max_lines:]


def local_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("192.168.1.1", 9))
        return s.getsockname()[0]
    finally:
        s.close()


IP = local_ip()
SERVER_NAME = "ROON-BRIDGE"
SERVER_GUID = str(uuid.uuid5(uuid.NAMESPACE_DNS, "roon-autonomic-probe"))
HEADER = "15000000018400000000"  # 0x15 reply; byte 7 = 0 like a TSW (1 = control processor)
VERSION = "6.0.20161031.1"  # >= the minimum Crestron Home lists for Autonomic models

# Demo instances (later: one per Roon output)
INSTANCES = [
    {"id": "Player_A", "name": "Woonkamer"},
    {"id": "Player_B", "name": "Keuken"},
]

DEMO_ALBUMS = [
    ("{70c3feca-0419-d8d0-c288-86492fa9b46b}", "Amnesiac", "Radiohead"),
    ("{a7f4dc3c-12d6-a29b-85eb-b0efebbc4e1e}", "Selected Songs 1994 - 2014", "dEUS"),
    ("{f7ff33cc-00cd-4674-98c1-78604865caf2}", "A Treasury", "Nick Drake"),
]
DEMO_ARTISTS = [
    ("{14a2bbe2-4ac7-7c9c-1243-c2426e0224b4}", "Radiohead"),
    ("{f1e2ec7c-9111-7804-448a-acffc6db70da}", "dEUS"),
    ("{9612a94e-ebf4-42db-f78d-e3b5fdda903d}", "Nick Drake"),
]
DEMO_PLAYLISTS = [
    ("{31784719-599f-a40b-548d-fbd9692a7fbf}", "Roon test playlist"),
]


def status_lines(inst, reason="ReportState"):
    i = inst
    pairs = [
        ("ServerName", SERVER_NAME + "|Mirage Media Server"),
        ("InstanceName", i["name"]),
        ("Running", "True"),
        ("SupportedAudioTypes", "Flac"),
        ("MetaLabel1", ""), ("MetaData1", "Track 2 of 10"),
        ("MetaLabel2", "Artist"), ("MetaData2", "Radiohead"),
        ("MetaLabel3", "Album"), ("MetaData3", "Amnesiac"),
        ("MetaLabel4", "Track"), ("MetaData4", "Pyramid Song"),
        ("NowPlayingType", "Music"),
        ("ArtistName", "Radiohead"), ("MediaName", "Amnesiac"), ("TrackName", "Pyramid Song"),
        ("TrackDuration", "289"), ("TrackTime", "42"), ("TrackNumber", "2"),
        ("NowPlayingSrce", "Roon"),
        ("NowPlayingGuid", "{16091522-760a-42c7-ec32-468556de19e9}"),
        ("Shuffle", "False"), ("Repeat", "False"), ("QueueMode", "True"), ("TotalTracks", "10"),
        ("Volume", "20"), ("GainMode", "Variable"), ("Mute", "False"),
        ("SupportsMusic", "True"), ("SupportsRadio", "True"),
        ("SupportsPodcasts", "False"), ("SupportsAudiobooks", "False"),
        ("SupportsLiveTv", "False"), ("SupportsRecordedTv", "False"), ("SupportsEpg", "False"),
        ("SupportsMovies", "False"), ("SupportsVideos", "False"), ("SupportsPictures", "False"),
        ("SupportsVolumeUpDown", "True"), ("SupportsDirectVolume", "True"),
        ("SupportsFavorites", "True"), ("SupportsStatus", "Done"),
        ("ThumbsDown", "-1"), ("ThumbsUp", "-1"), ("Stars", "-1"),
        ("PlayState", "Paused"), ("MediaControl", "Pause"),
        ("BrowseNowPlayingAvailable", "True"),
        ("SkipNextAvailable", "True"), ("SkipPrevAvailable", "True"),
        ("PlayPauseAvailable", "True"), ("ShuffleAvailable", "True"),
        ("RepeatAvailable", "True"), ("SeekAvailable", "True"),
        ("ContextMenu", "False"), ("Back", "False"), ("Forward", "False"),
        ("IP4List", IP), ("BaseWebUrl", "http://%s:5005/" % IP),
        ("MediaArtChanged", "True"),
        ("GetStatus", "Done"),
    ]
    return ["%s %s %s=%s" % (reason, i["id"], k, v) for k, v in pairs]


class Session(object):
    def __init__(self, conn, addr, port):
        self.conn = conn
        self.addr = addr
        self.port = port
        self.instance = INSTANCES[0]
        self.xml = "None"
        self.subscribed = False

    def send(self, lines):
        if isinstance(lines, str):
            lines = [lines]
        data = "".join(l + "\r\n" for l in lines)
        for l in lines:
            log("TX:%d" % self.port, "%s <- %s" % (self.addr[0], l))
        try:
            self.conn.sendall(data.encode("utf-8"))
        except OSError as e:
            log("ERR", "send failed: %s" % e)

    # ---- list replies (text and XML mode)
    def send_list(self, tag, item_tag, caption, items, alpha=1):
        """items: list of (guid, name, extra_text_fields, xml_attrs)"""
        if self.xml.lower() in ("lists", "all"):
            out = ['<%s total="%d" start="1" more="false" art="false" alpha="%s" displayAs="List" caption="%s">'
                   % (tag, len(items), "true" if alpha else "false", caption)]
            for guid, name, _, attrs in items:
                extra = "".join(' %s="%s"' % (k, v) for k, v in attrs.items())
                out.append('<%s guid="%s" name="%s" dna="name"%s />' % (item_tag, guid, name, extra))
            out.append("</%s>" % tag)
            self.send("".join(out))
        else:
            out = ['Begin%s Total=%d Start=1 Alpha=%d Caption="%s"' % (tag, len(items), alpha, caption)]
            for guid, name, extra, _ in items:
                out.append('  %s %s "%s"%s' % (item_tag, guid, name, extra))
            out.append("End%s NoMore" % tag)
            self.send(out)

    def handle(self, line):
        parts = line.strip().split(" ", 1)
        cmd = parts[0]
        arg = parts[1].strip() if len(parts) > 1 else ""
        c = cmd.lower()
        if c in ("setclienttype", "setclientversion", "sethost", "setencoding", "setoption",
                 "setresponseeolzero", "setmusicfilter", "setradiofilter"):
            return  # accepted silently (reply format unknown)
        if c == "setxmlmode":
            self.xml = arg or "None"
            return
        if c == "ping":
            return self.send("Pong")
        # Crestron Home Commissioning (AUTONOMIC-MMS-5A_0.0.0.0.json)
        if c == "getlicensemessage":
            return self.send("Licensed for general PolyTune streaming use by Roon bridge")
        if c == "ver":
            return self.send("%s [v%s (Jan 01 2020)]" % ("Autonomic-MMS-1E" if PER_ZONE["on"] else "Autonomic-MMS-5A", VERSION))
        if c == "ipt":
            return self.send("No Entries")
        if c in ("addmaster", "remmaster"):
            log("ACTION", "%s %s" % (cmd, arg))
            dev_slot = device_for_local_ip(self.conn.getsockname()[0]) if PER_ZONE["on"] else None
            if c == "addmaster" and dev_slot is not None:
                try:
                    set_device_ipid(dev_slot, int(arg.split()[0], 16), self.addr[0])
                except (ValueError, IndexError):
                    pass
                return self.send("Ack")
            if c == "remmaster" and dev_slot is not None:
                set_device_ipid(dev_slot, None, None)
                return self.send("Ack")
            if c == "addmaster" and CIP_MASTER["ipid"] is None and not PER_ZONE["on"]:
                try:
                    CIP_MASTER["ipid"] = int(arg.split()[0], 16)
                    CIP_MASTER["host"] = self.addr[0]
                    threading.Thread(target=cip_client, args=(CIP_MASTER["ipid"], CIP_MASTER["host"]), daemon=True).start()
                except (ValueError, IndexError):
                    pass
            return self.send("Ack")
        if c == "banner":
            return self.send(self.banner())
        if c == "echo":
            return self.send(arg)
        if c == "uptime":
            return self.send("Uptime 0.01:00:00")
        if c == "setinstance":
            name = arg.strip('"')
            for inst in INSTANCES:
                if inst["id"].lower() == name.lower() or inst["name"].lower() == name.lower():
                    self.instance = inst
            if self.subscribed:
                self.send("StateChanged %s InstanceName=%s" % (self.instance["id"], self.instance["name"]))
            return
        if c in ("subscribeevents", "subscribeeventsall"):
            self.subscribed = arg.lower() != "false"
            return
        if c == "getstatus":
            return self.send(status_lines(self.instance))
        if c in ("browseinstances", "browseinstancesex", "browsesources"):
            return self.send_list("Instances", "Instance", "Instances",
                                  [(i["id"], i["name"], "", {}) for i in INSTANCES], alpha=0)
        if c == "browsealbums":
            return self.send_list("Albums", "Album", "Albums",
                                  [(g, n, ' 1 "" ""', {"hasChildren": "1"}) for g, n, _ in DEMO_ALBUMS])
        if c == "browseartists":
            return self.send_list("Artists", "Artist", "Artists",
                                  [(g, n, ' -1 "" ""', {"hasChildren": "1"}) for g, n in DEMO_ARTISTS])
        if c == "browseplaylists":
            return self.send_list("Playlists", "Playlist", "Playlists",
                                  [(g, n, " 10 1", {"hasChildren": "1"}) for g, n in DEMO_PLAYLISTS])
        if c == "browseradiosources":
            return self.send_list("RadioSources", "RadioSource", "Radio sources",
                                  [("{fbbcedb1-af64-4c3f-bfe5-000000000020}", "TuneIn Radio", "",
                                    {"browseAction": "BrowseRadioGenres"})], alpha=0)
        if c in ("browsetopmenu", "browsepicklist"):
            return self.send_list("PickList", "PickItem", "Music",
                                  [("{00000000-0000-0000-0000-000000000001}", "Albums", "", {"hasChildren": "1"}),
                                   ("{00000000-0000-0000-0000-000000000002}", "Artists", "", {"hasChildren": "1"}),
                                   ("{00000000-0000-0000-0000-000000000003}", "Playlists", "", {"hasChildren": "1"})],
                                  alpha=0)
        if c in ("browsenowplaying",):
            return self.send_list("NowPlaying", "Title", "Queue",
                                  [("{16091522-760a-42c7-ec32-468556de19e9}", "Pyramid Song",
                                    ' "00:04:49" 2 "Radiohead" "Amnesiac" 2 "" ""', {})], alpha=0)
        if c.startswith("browse"):
            return self.send_list(cmd[6:] or "List", "Item", cmd[6:], [], alpha=0)
        if c in ("play", "pause", "playpause", "stop", "skipnext", "skipprevious", "seek",
                 "setvolume", "volumeup", "volumedown", "mute", "shuffle", "repeat", "ackpickitem",
                 "recallpreset", "back") or c.startswith("play"):
            log("ACTION", "%s %s on %s" % (cmd, arg, self.instance["id"]))
            return
        log("UNKNOWN", "%s:%d unhandled command: %s" % (self.addr[0], self.port, line))

    def banner(self):
        name = SERVER_NAME
        if PER_ZONE["on"]:
            k = device_for_local_ip(self.conn.getsockname()[0])
            if k is not None:
                name = DEVICES[k]["host"]
        return ("Autonomic Controls Media Control Server version %s Release. %s" % (VERSION, name))


def tcp_server(port, banner_on_connect, bind_ip="0.0.0.0"):
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        srv.bind((bind_ip, port))
    except OSError as e:
        log("ERR", "cannot listen on TCP %s:%d: %s" % (bind_ip, port, e))
        return
    srv.listen(8)
    log("LISTEN", "TCP %s:%d" % (bind_ip, port))
    while True:
        conn, addr = srv.accept()
        threading.Thread(target=client_thread, args=(conn, addr, port, banner_on_connect), daemon=True).start()


def client_thread(conn, addr, port, banner_on_connect):
    log("CONNECT", "%s:%d -> port %d" % (addr[0], addr[1], port))
    s = Session(conn, addr, port)
    if banner_on_connect:
        s.send(s.banner())
        try:
            conn.sendall(b"MMS>")  # console-style prompt; Commissioning waits ~10 s for one after connect
            log("SEND", "%s:%d <- prompt" % (addr[0], port))
        except OSError:
            pass
    buf = b""
    try:
        while True:
            data = conn.recv(4096)
            if not data:
                break
            buf += data
            while True:
                idx = min([i for i in (buf.find(b"\r"), buf.find(b"\n"), buf.find(b"\x00")) if i >= 0] or [-1])
                if idx < 0:
                    break
                raw = buf[:idx]
                buf = buf[idx + 1:]
                if not raw.strip():
                    continue
                text = raw.decode("utf-8", "replace")
                log("RX:%d" % port, "%s -> %s" % (addr[0], text))
                s.handle(text)
            if len(buf) > 65536:
                log("RX:%d" % port, "%s -> (unterminated) %r" % (addr[0], buf[:200]))
                buf = b""
    except OSError as e:
        log("ERR", "%s: %s" % (addr[0], e))
    finally:
        conn.close()
        log("CLOSE", "%s:%d (port %d)" % (addr[0], addr[1], port))


class HttpHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def do_GET(self):
        if not self.path.startswith("/zone/status"):
            log("HTTP:%d" % self.server.server_port, "%s GET %s" % (self.client_address[0], self.path))
        else:   # polled every 2 s per zone: log once a minute per caller and zone
            key = (self.client_address[0], self.connection.getsockname()[0])
            now = time.time()
            if now - STATUS_SEEN.get(key, 0) > 60:
                STATUS_SEEN[key] = now
                log("HTTP:%d" % self.server.server_port, "%s polls status on %s" % key)
        if self.path.startswith("/getart"):
            png = (b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4"
                   b"\x89\x00\x00\x00\rIDATx\x9cc\xf8\xcf\xc0\xf0\x1f\x00\x05\x00\x01\xff\x89\x99=\x1d\x00\x00\x00\x00IEND\xaeB`\x82")
            self._reply(200, "image/png", png)
        elif self.path.startswith("/debug/") and self.client_address[0] in ("127.0.0.1",) and ROON["client"]:
            # local-only: /debug/browse?{json} or /debug/load?{json} straight to Roon (multi_session_key "debug")
            from urllib.parse import unquote
            kind, _, q = self.path[7:].partition("?")
            body = json.loads(unquote(q) or "{}")
            body.setdefault("multi_session_key", "debug")
            fn = ROON["client"].load if kind == "load" else ROON["client"].browse
            name, res = fn(**body)
            self._reply(200, "application/json", json.dumps({"name": name, "body": res}, indent=1).encode())
        elif self.path.startswith("/bugreport"):
            # LAN: /bugreport?min=30 -> recent bridge log as text; /bugreport/mark?note=... -> marker line
            from urllib.parse import urlparse, parse_qs
            u = urlparse(self.path)
            q = parse_qs(u.query)
            if u.path == "/bugreport/mark":
                note = (q.get("note") or [""])[0][:300]
                log("MARK", "=== BUG MARK from %s: %s ===" % (self.client_address[0], note))
                self._reply(200, "text/plain", b"marked\n")
            else:
                try:
                    minutes = max(1, min(24 * 60, int((q.get("min") or ["30"])[0])))
                except ValueError:
                    minutes = 30
                head = "Roon Crestron Bridge %s bug report, last %d min, %s\n" % (VERSION, minutes, datetime.datetime.now().isoformat(timespec="seconds"))
                self._reply(200, "text/plain; charset=utf-8", (head + "".join(log_tail(minutes))).encode("utf-8"))
        elif self.path.startswith("/zone/"):
            code, res = zone_api(self.connection.getsockname()[0], self.path)
            self._reply(code, "application/json", json.dumps(res).encode())
        elif self.path.startswith("/api"):
            self._reply(200, "application/json", json.dumps({"events": None, "browse": None, "messages": None}).encode())
        else:
            self._reply(200, "text/html", ("<html><body>%s Mirage Media Server %s</body></html>" % (SERVER_NAME, VERSION)).encode())

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n) if n else b""
        log("HTTP:%d" % self.server.server_port, "%s POST %s body=%r" % (self.client_address[0], self.path, body[:500]))
        self._reply(200, "text/plain", b"")

    def _reply(self, code, ctype, body):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


IDLE_OFF = {"sec": 300}   # report the "amp" off after this long without playback or Crestron command
STATUS_SEEN = {}          # (caller, zone ip) -> last time a status poll was logged
GROUP_TARGET = {}         # output_id -> output_id of the Roon zone Crestron routed it to
GROUP_LOCK = threading.Lock()
ZPOWER = {}               # k -> {"off": bool, "idle_since": float|None, "last_cmd": float}


def zone_power_state(k, state, z=None):
    """True when the zone should look switched off to Crestron Home: the room was switched off, or Roon
    has not played for IDLE_OFF seconds and Crestron sent no command in that time."""
    now = time.time()
    p = ZPOWER.setdefault(k, {"off": False, "idle_since": None, "last_cmd": now})
    if now < OFF_HOLD.get(k, 0):
        return True   # just left a group on room off: ignore Roon resuming it
    if state in ("playing", "loading"):
        p["off"], p["idle_since"] = False, None
        return False
    if p["idle_since"] is None:
        p["idle_since"] = now
    if p["off"]:
        return True
    if IDLE_OFF["sec"] > 0 and now - max(p["idle_since"], p["last_cmd"]) >= IDLE_OFF["sec"]:
        p["off"] = True
        log("ZONEAPI", "%s idle %ds -> report off" % (cname(k), IDLE_OFF["sec"]))
        ungroup_idle_zone(z)
        return True
    return False


def ungroup_idle_zone(z):
    """An idle group is switched off: split it in Roon, so the rooms are independent again the next time one
    of them plays (a stale group made Crestron Home show rooms half on/half off)."""
    outputs = [o.get("output_id") for o in (z or {}).get("outputs", []) if o.get("output_id")]
    c = ROON["client"]
    if len(outputs) < 2 or c is None:
        return
    with GROUP_LOCK:
        for o in outputs:
            GROUP_TARGET.pop(o, None)
    log("ZONEAPI", "idle group %s -> ungroup" % ", ".join(ROON["names"].get(o, o) for o in outputs))
    c.request("com.roonlabs.transport:2" + "/ungroup_outputs", {"output_ids": outputs})


OFF_GEN = {}    # k -> counter, bumped on every room on/off command (cancels a pending pause)
OFF_HOLD = {}   # k -> time until which the room is reported off whatever Roon says (after leaving a group)
HOLD_SEC = 8


def pause_after_ungroup(c, oid, k, gen):
    """After a room left a group on room off, keep its own (new) Roon zone paused for a few seconds. Roon
    resumes the ungrouped output by itself right after the ungroup, and reports a stale state meanwhile
    (seen 8 Dec 2026, Keuken/Bluesound). While this runs the room is reported off (OFF_HOLD), so Crestron
    Home does not switch it on again because it sees it playing."""
    for _ in range(HOLD_SEC):
        time.sleep(1.0)
        if OFF_GEN.get(k) != gen:
            log("ZONEAPI", "%s switched on again, pause after ungroup cancelled" % cname(k))
            return
        c.control(oid, "pause")
    log("ZONEAPI", "%s kept paused for %ds after leaving the group" % (cname(k), HOLD_SEC))


def zone_api(local_ip, path):
    """Volume API for the Crestron 'Roon Zone Volume' driver. The zone is the MMS device whose IP the
    request arrived on: /zone/status, /zone/volume?v=0..100, /zone/mute?on=0|1, /zone/power?on=0|1."""
    from urllib.parse import urlparse, parse_qs
    k = device_for_local_ip(local_ip)
    c = ROON["client"]
    oid = ROON["map"].get(k) if k is not None else None
    if c is None or oid is None:
        return 404, {"error": "no Roon zone on %s" % local_ip}
    u = urlparse(path)
    q = {a: b[0] for a, b in parse_qs(u.query).items()}
    z = c.zone_for_output(oid)
    out = None
    for o in (z or {}).get("outputs", []):
        if o.get("output_id") == oid:
            out = o
    vol = (out or {}).get("volume") or {}
    has_vol = vol.get("type") in ("number", "db") and vol.get("max") is not None
    lo, hi = vol.get("min", 0), vol.get("max", 100)
    controls = (out or {}).get("source_controls") or []
    action = u.path[len("/zone/"):]
    if action == "volume" and has_vol and "v" in q:
        rel = max(0.0, min(100.0, float(q["v"]))) / 100.0
        value = lo + rel * (hi - lo)
        step = vol.get("step") or 0
        if step:
            value = lo + round((value - lo) / step) * step
        c.request("com.roonlabs.transport:2" + "/change_volume", {"output_id": oid, "how": "absolute", "value": value})
    elif action == "volume" and "step" in q:
        c.request("com.roonlabs.transport:2" + "/change_volume", {"output_id": oid, "how": "relative_step", "value": int(q["step"])})
    elif action == "mute" and "on" in q:
        c.request("com.roonlabs.transport:2" + "/mute", {"output_id": oid, "how": "mute" if q["on"] == "1" else "unmute"})
    elif action == "power" and "on" in q:
        # Room off / other source in Crestron Home -> pause Roon (never standby: convenience_switch does
        # not reliably wake devices). Room on only clears the off state; playback starts from the player.
        p = ZPOWER.setdefault(k, {"off": False, "idle_since": None, "last_cmd": time.time()})
        OFF_GEN[k] = OFF_GEN.get(k, 0) + 1
        if q["on"] == "1":
            p["off"] = False
            OFF_HOLD.pop(k, None)
        else:
            p["off"] = True
            with GROUP_LOCK:
                GROUP_TARGET.pop(oid, None)
            if len((z or {}).get("outputs", [])) > 1:
                # grouped with other rooms: leave the group, do not pause the others. Roon can resume the
                # ungrouped output in its own new zone, so pause it once that zone exists.
                c.request("com.roonlabs.transport:2" + "/ungroup_outputs", {"output_ids": [oid]})
                OFF_HOLD[k] = time.time() + HOLD_SEC
                threading.Thread(target=pause_after_ungroup, args=(c, oid, k, OFF_GEN[k]), daemon=True).start()
            else:
                c.control(oid, "pause")   # always: the reported state can be stale
    elif action == "group":
        # Roon Matrix route: this zone's speakers listen to the Roon zone on IP 'with' (own IP or empty = own source)
        src_ip = q.get("with", "").strip()
        src_k = device_for_local_ip(src_ip) if src_ip and src_ip != local_ip else None
        src_oid = ROON["map"].get(src_k) if src_k is not None else None
        in_group = len((z or {}).get("outputs", [])) > 1
        if src_oid is None or src_oid == oid:
            with GROUP_LOCK:
                GROUP_TARGET.pop(oid, None)
            if in_group:
                c.request("com.roonlabs.transport:2" + "/ungroup_outputs", {"output_ids": [oid]})
        else:
            src_zone = c.zone_for_output(src_oid) or {}
            src_out = next((o for o in src_zone.get("outputs", []) if o.get("output_id") == src_oid), {})
            groupable = set(src_out.get("can_group_with_output_ids") or []) | {src_oid}
            if oid not in groupable:
                # Roon cannot group this output with the source (e.g. Badkamer): never let it into the
                # group list, or Roon rejects the whole group for every room (NotSupported).
                with GROUP_LOCK:
                    GROUP_TARGET.pop(oid, None)
                log("ZONEAPI", "%s cannot group with %s in Roon, ignored" % (cname(k), ROON["names"].get(src_oid, src_oid)))
                src_oid = None
        if src_oid is None or src_oid == oid:
            pass
        else:
            # Roon replaces a group with the list it gets, so always send the whole group: the source, every
            # output already in its zone and every output Crestron asked to join it (requests can arrive
            # before Roon has reported the previous join). Only outputs Roon can group with the source.
            with GROUP_LOCK:
                GROUP_TARGET[oid] = src_oid
                ids = [src_oid]
                for o in (c.zone_for_output(src_oid) or {}).get("outputs", []):
                    if o.get("output_id") not in ids:
                        ids.append(o.get("output_id"))
                for o, s in GROUP_TARGET.items():
                    if s == src_oid and o not in ids:
                        ids.append(o)
                ids = [i for i in ids if i in groupable]
            if c.zone_for_output(src_oid) is not z or z is None:
                c.request("com.roonlabs.transport:2" + "/group_outputs", {"output_ids": ids},
                          lambda name, body, n=cname(k): log("ZONEAPI", "%s group_outputs -> %s %s" % (n, name, body)))
    elif action == "power_roon" and "on" in q:
        for sc in controls:
            if q["on"] == "1":
                c.request("com.roonlabs.transport:2" + "/convenience_switch", {"output_id": oid, "control_key": sc.get("control_key")})
                break
            if sc.get("supports_standby"):
                c.request("com.roonlabs.transport:2" + "/standby", {"output_id": oid, "control_key": sc.get("control_key")})
                break
    elif action != "status":
        return 400, {"error": "unknown request"}
    if action != "status":
        ZPOWER.setdefault(k, {"off": False, "idle_since": None, "last_cmd": 0})["last_cmd"] = time.time()
        log("ZONEAPI", "%s %s" % (cname(k), path))
    now = time.time()
    if out is None and action == "status":
        # The output dropped out of Roon (player blip, Roon reconnect). Coming back online makes Crestron
        # Home "externally route" the source, turn the room on and press Play, so ride out short gaps
        # with the last known status.
        last = LAST_STATUS.get(k)
        if last and now - last[0] < STATUS_GRACE_SEC:
            if not last[2]:
                log("ZONEAPI", "%s gone from Roon, reporting last status for up to %ds" % (cname(k), STATUS_GRACE_SEC))
                LAST_STATUS[k] = (last[0], last[1], True)
            return 200, last[1]
    state = (z or {}).get("state") or "stopped"
    off = zone_power_state(k, state, z) if out is not None else False
    level = 0
    if has_vol and hi > lo:
        level = round(100.0 * (vol.get("value", lo) - lo) / (hi - lo))
    res = {"name": (out or {}).get("display_name") or control_zone_name(k) or "",
                 "online": out is not None, "hasVolume": has_vol, "volume": level,
                 "muted": bool(vol.get("is_muted")),
                 "standby": off,
                 "group": [o.get("display_name") for o in (z or {}).get("outputs", [])],
                 "canGroupWith": [ROON["names"].get(i, i) for i in (out or {}).get("can_group_with_output_ids", [])
                                  if i != oid],
                 "state": state}
    if out is not None:
        if LAST_STATUS.get(k, (0, None, False))[2]:
            log("ZONEAPI", "%s back in Roon" % cname(k))
        LAST_STATUS[k] = (now, res, False)
    return 200, res


LAST_STATUS = {}          # k -> (time, last status with the output present, gap logged)
STATUS_GRACE_SEC = 120


def http_server(port):
    try:
        httpd = ThreadingHTTPServer(("0.0.0.0", port), HttpHandler)
    except OSError as e:
        log("ERR", "cannot listen on HTTP %d: %s" % (port, e))
        return
    log("LISTEN", "HTTP %d" % port)
    httpd.serve_forever()


def mdns_questions(d):
    out = []
    try:
        qd = struct.unpack("!H", d[4:6])[0]
        i = 12
        for _ in range(qd):
            parts = []
            while d[i]:
                if d[i] & 0xC0:
                    i += 1
                    parts.append("<ptr>")
                    break
                l = d[i]
                parts.append(d[i + 1:i + 1 + l].decode("utf-8", "replace"))
                i += 1 + l
            i += 5
            out.append(".".join(parts))
    except Exception:
        pass
    return out


def discovery_listener(watch):
    socks = {}
    for grp, port in (("239.255.255.250", 1900), ("224.0.0.251", 5353)):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        if hasattr(socket, "SO_REUSEPORT"):
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
        s.bind(("", port))
        s.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP,
                     struct.pack("4s4s", socket.inet_aton(grp), socket.inet_aton("0.0.0.0")))
        socks[s] = "SSDP" if port == 1900 else "mDNS"
    # UDP ports Autonomic tools might use for broadcast discovery
    for port in (5004, 5006, 5353 + 0, 30303, 9131):
        if port == 5353:
            continue
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            if hasattr(socket, "SO_REUSEPORT"):
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
            s.bind(("", port))
            socks[s] = "UDP%d" % port
        except OSError as e:
            log("ERR", "cannot listen on UDP %d: %s" % (port, e))
    log("LISTEN", "discovery: %s (logging only traffic from %s)" % (", ".join(sorted(socks.values())), watch or "everyone"))
    last = {}
    while True:
        r, _, _ = select.select(list(socks), [], [], 1)
        for s in r:
            try:
                d, a = s.recvfrom(9000)
            except OSError:
                continue
            if watch and a[0] != watch:
                continue
            kind = socks[s]
            if kind == "SSDP":
                txt = d.decode("utf-8", "replace").replace("\r\n", " | ")
                msg = txt[:400]
            elif kind == "mDNS":
                qs = mdns_questions(d)
                if not qs:
                    continue
                msg = "query " + ", ".join(qs)
            else:
                msg = repr(d[:300])
            key = (kind, msg)
            now = datetime.datetime.now()
            if key in last and (now - last[key]).total_seconds() < 30:
                continue  # don't flood the log with repeats
            last[key] = now
            log(kind, "%s:%d %s" % (a[0], a[1], msg))


def crestron_discovery_responder(model, hostname):
    """Answers Crestron autodiscovery (UDP 41794, query type 0x14) the way Crestron devices do.

    Packet layout copied from the MC4-R's own reply (type 0x15, 394 bytes): 10-byte header,
    hostname at offset 10, version string at offset 0x10A, zero padded.
    """
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    if hasattr(socket, "SO_REUSEPORT"):
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    try:
        s.bind(("", 41794))
    except OSError as e:
        log("ERR", "cannot listen on UDP 41794: %s" % e)
        return
    mac = "%012x" % uuid.getnode()
    ver = "%s [v%s (Jan 01 2020), #%s] @E-%s" % (model, VERSION, mac[4:].upper(), mac)  # TSID must be non-zero
    reply = bytearray(394)
    reply[0:10] = bytes.fromhex(HEADER)
    reply[10:10 + len(hostname)] = hostname.encode("ascii")
    reply[0x10A:0x10A + len(ver)] = ver.encode("ascii")
    log("LISTEN", "Crestron autodiscovery UDP 41794 as %r / %r" % (hostname, ver))
    while True:
        d, a = s.recvfrom(2048)
        if a[0] == IP:
            continue
        name = d[10:0x10A].split(b"\x00")[0].decode("ascii", "replace")
        log("CRESDISC", "%s:%d type=0x%02x len=%d from %r" % (a[0], a[1], d[0], len(d), name))
        if d[0] == 0x14:
            s.sendto(bytes(reply), a)
            log("CRESDISC", "replied to %s:%d" % a)


CIP_MASTER = {"ipid": None, "host": None}


MMS_CONTROLS = 6  # MMS-5A: Main, Player A-D, USB (Crestron.SimplSharpPro.Media.AutonomicMms5a)
# Per control k (0-based), from Crestron.SimplSharpPro.Media.AutonomicMms.MakeNewControl:
#  serial in/out: CRPC = 1+k, Config = 11+k, DirectConnectInfo_FB = 40+k
#  digital: 101..111 + 100k (play, pause, stopped, rew, ff, track+, track-, shuffle, repeat, rate+, rate-), 131/132 + 100k presets
#  serial out: artwork 130+100k, now playing 131..134 + 100k; analog in preset 131+100k, analog out ff-mode 105+100k
CONTROL_NAMES = ["Main", "Player_A", "Player_B", "Player_C", "Player_D", "USB"]

# Per-zone mode: one emulated MMS-1E (1 control, joins of 'Main') per Roon output, each on its own IP alias.
PER_ZONE = {"on": False, "ips": []}
DEVICES = {}   # slot k -> {"ip", "mac", "host", "ipid", "sock", "started", "cip"}


def ctrl_off(k):
    """Control index used in join numbers (MMS-1E has only control 0)."""
    return 0 if PER_ZONE["on"] else k


def cname(k):
    if PER_ZONE["on"]:
        return control_zone_name(k) or "slot%d" % k
    return CONTROL_NAMES[k] if 0 <= k < len(CONTROL_NAMES) else "ctrl%d" % k


def cip_sock_for(k):
    if PER_ZONE["on"]:
        return DEVICES.get(k, {}).get("sock")
    return CIP_SOCK["sock"]


def direct_endpoint(k):
    if PER_ZONE["on"]:
        return DEVICES[k]["ip"], 41800
    return IP, 41800 + k


def max_slots():
    return len(PER_ZONE["ips"]) if PER_ZONE["on"] else MMS_CONTROLS


SERIAL_MODE = os.environ.get("CIP_SERIAL", "short")


def cip_serial(join, text):
    if SERIAL_MODE == "short":
        data = text.encode("utf-8")
        body = bytes([0x34]) + (join - 1).to_bytes(2, "big") + b"\x03" + data
        payload = b"\x00\x00" + bytes([len(body)]) + body
        return b"\x05" + len(payload).to_bytes(2, "big") + payload
    return cip_serial_ext(join, text)


def cip_serial_ext(join, text):
    """Extended serial (type 0x12, flags 0x07 = UTF-16LE), same format the processor uses towards us."""
    data = text.encode("utf-16-le")
    body = bytes([0x34]) + (join - 1).to_bytes(2, "big") + b"\x07" + data
    payload = b"\x00\x00" + len(body).to_bytes(2, "big") + body
    return b"\x12" + len(payload).to_bytes(2, "big") + payload


def cip_digital(join, value):
    j = join - 1
    lo = j & 0xFF
    hi = (j >> 8) & 0x7F
    if not value:
        hi |= 0x80
    payload = b"\x00\x00\x03\x00" + bytes([lo, hi])
    return b"\x05" + len(payload).to_bytes(2, "big") + payload


def describe_join(kind, join):
    if kind == "serial":
        for base, name in ((1, "CRPC"), (11, "Config"), (40, "DirectConnect")):
            if base <= join < base + MMS_CONTROLS:
                return "%s %s" % (CONTROL_NAMES[join - base], name)
    k, off = divmod(join, 100)
    if 1 <= k <= MMS_CONTROLS:
        names = {1: "Play", 2: "Pause", 3: "Stopped", 4: "Rewind", 5: "FastFwd", 6: "Track+", 7: "Track-",
                 8: "Shuffle", 9: "Repeat", 10: "RateUp", 11: "RateDown", 31: "StorePreset/Preset", 32: "RecallPreset",
                 30: "Artwork"}
        return "%s %s" % (CONTROL_NAMES[k - 1], names.get(off, "+%d" % off))
    return "?"


CIP_TRANSPORT = {1: "play", 2: "pause", 3: "stop", 6: "next", 7: "previous"}


def cip_transport(k, fn):
    """Transport press on a CIP digital join (Crestron Home pauses this way when a room switches source or
    turns off; the CRPC Pause is only used from the player screen)."""
    action = CIP_TRANSPORT.get(fn)
    c = ROON["client"]
    oid = ROON["map"].get(k) if k is not None else None
    if action is None or c is None or not oid:
        return
    log("ACTION", "%s %s (CIP join press) -> %s" % (cname(k), action, oid))
    try:
        c.control(oid, action)
    except Exception as e:      # never let a Roon error drop the CIP connection
        log("ERR", "%s %s: %s" % (cname(k), action, e))


def config_reply(k, text):
    """Answer a Config command from Crestron Home's Autonomic.dll (Global:ProvidersList etc.)."""
    t = text.strip()
    name = control_zone_name(k)
    if t == "Global:ProvidersList":
        if name is None:
            return "[Providers||]"
        return "[Providers||Roon,%s,http://%s:5005/art/roon.png,1]" % (name.replace(",", " ").replace("|", " "), IP)
    if t == "Global:AccountsList":
        return "[Accounts||Roon,Roon]"
    if t == "Global:CurrentProvider":
        return "[CurrentProvider||Roon,1]" if name is not None else "[CurrentProvider||]"
    if t.startswith("Select:"):
        # Crestron Home selects the provider when the source is routed and waits for the active-provider
        # feedback; without it the app reports "selection ... could not be confirmed".
        return "[CurrentProvider||Roon,1]" if name is not None else None
    return None


def control_zone_name(k):
    """Roon output name assigned to control k (None = control unused). Without Roon: plain 'Roon'."""
    if ROON["client"] is None or not ROON["map"]:
        return "Roon"   # Roon not known yet: never advertise an empty provider list
    oid = ROON["map"].get(k)
    if oid is None:
        return None
    for o, n, _ in ROON["client"].outputs():
        if o == oid:
            return n
    return ROON["names"].get(oid) or "Roon"


PLAYERS = {}
CIP_SOCK = {"sock": None}
ACTIVE = {}          # k -> set of DirectCrpc sessions
ROON = {"client": None, "map": {}, "names": {}, "ipids": {}, "store": None}   # map: k -> output_id (persisted)
ALL_ACTIONS = ["Play", "Pause", "Stop", "NextTrack", "PreviousTrack", "Shuffle", "Repeat", "Seek"]
STATE_MAP = {"playing": "Playing", "loading": "Playing", "paused": "Paused", "stopped": "Stopped"}
LOOP_TO_REPEAT = {"disabled": 0, "loop_one": 1, "loop": 2}
REPEAT_TO_LOOP = {0: "disabled", 1: "loop_one", 2: "loop"}


class RoonMenu:
    """Roon browse hierarchy exposed as a Crestron media player menu (IMenu) for control k.

    At the browse root a virtual first item "Search" runs Roon's global search (hierarchy "search":
    library + streaming services). While in search results self.hier is "search"; Back from the
    search root returns to the browse root.

    Roon's API shows an artist from search as only "Play Artist". For such pages the menu adds the
    artist's albums, found with a second Roon session (self.aux) that searches the artist name and opens
    the "Albums" category. Opening one of those albums makes the aux session active; Back from it
    returns to the artist page.
    """
    PAGE = 100
    GLOBAL = "__global_search__"
    LINK = re.compile(r"\[\[\d+\|([^\]]*)\]\]")   # Roon link markup "[[id|text]]"

    def __init__(self, k):
        self.k = k
        self.instance = "roonmenu:%d" % k
        self.key = "crestron-mms-%d" % k
        self.aux = self.key + "-albums"
        self.sess = self.key              # Roon session currently shown
        self.title, self.subtitle, self.count, self.level = "Roon", "", 0, 0
        self.items = {}
        self.update_count = 0
        self.lock = threading.Lock()
        self.loaded = False
        self.hier = "browse"
        self.synth = None                 # artist page with albums: {"title","subtitle","level","items","aux_level"}
        self.parent = None                # synthetic artist page to return to from an aux album
        self.busy = False
        self.artist_cache = {}            # (title, level) -> synthetic artist page, to restore on Back

    @property
    def virtual(self):
        """Number of virtual items in front of Roon's list (1 at the browse root)."""
        return 1 if self.hier == "browse" and self.level == 0 and not self.synth else 0

    def _apply_list(self, body):
        lst = (body or {}).get("list") or {}
        self.title = lst.get("title") or "Roon"
        self.subtitle = lst.get("subtitle") or ""
        self.count = int(lst.get("count") or 0)
        self.level = int(lst.get("level") or 0)
        self.items = {}
        self.update_count += 1

    def _browse(self, hier=None, sess=None, **kw):
        c = ROON["client"]
        oid = ROON["map"].get(self.k)
        if oid:
            kw["zone_or_output_id"] = oid
        kw["multi_session_key"] = sess or self.sess
        kw["hierarchy"] = hier or self.hier
        name, body = c.browse(**kw)
        log("BROWSE", "%s browse %s -> %s %s" % (cname(self.k), {x: y for x, y in kw.items() if x != "zone_or_output_id"},
                                                  name, json.dumps(body)[:300] if body else ""))
        return name, body

    def _load(self, offset, count, sess=None, hier=None, into=None):
        _, body = ROON["client"].load(offset=offset, count=count, multi_session_key=sess or self.sess,
                                      hierarchy=hier or self.hier)
        items = (body or {}).get("items") or []
        if into is None:
            for j, it in enumerate(items):
                self.items[offset + j] = it
        return items

    def _set(self, name, body):
        if name == "Success" and (body or {}).get("action") == "list":
            self._apply_list(body)
            return True
        return False

    def _reset(self):
        self.hier, self.sess, self.synth, self.parent = "browse", self.key, None, None

    def ensure(self):
        with self.lock:
            if not self.loaded and ROON["client"] is not None:
                self._reset()
                if self._set(*self._browse(pop_all=True)):
                    self.loaded = True

    def props(self):
        self.ensure()
        st = self.state()
        return {"Version": "1.0", "Language": "en", "Instance": self.instance, "Title": st["Title"],
                "Subtitle": st["Subtitle"], "ItemCnt": st["ItemCnt"], "Level": st["Level"],
                "MaxReqItems": self.PAGE,
                "ListSpecificFunctions": ["BackToTop"], "ActionsSupported": [], "ActionsAvailable": [],
                "Busy": self.busy, "ListItemIcons": True, "UpdateCount": self.update_count, "IsMenuAvailable": True,
                "StatusMsgMenu": self.status_msg()}

    def state(self):
        if self.synth:
            s = self.synth
            return {"Title": s["title"], "Subtitle": s["subtitle"], "ItemCnt": len(s["items"]),
                    "Level": s["level"], "UpdateCount": self.update_count}
        return {"Title": self._text(self.title), "Subtitle": self._text(self.subtitle).replace("0 Albums", "Artist"), "ItemCnt": self.count + self.virtual,
                "Level": self.shown_level, "UpdateCount": self.update_count}

    @property
    def shown_level(self):
        """Level reported to the app. The Crestron app counts from 1 (Level 1 = top menu, no Back button), so
        Roon level n is reported as n + 1; search results sit one level below the browse root."""
        return self.level + 1 + (1 if self.hier == "search" else 0)

    @property
    def total(self):
        return self.state()["ItemCnt"]

    def _text(self, s):
        return self.LINK.sub(r"\1", s or "")

    def _row(self, it):
        sub = self._text(it.get("subtitle"))
        if sub == "0 Albums":                   # library count only; streaming albums are not counted
            sub = "Artist"
        return {"L1": self._text(it.get("title")), "L2": sub,
                "URL": ROON["client"].image_url(it.get("image_key"), 200)}

    def get_data(self, item, count):
        """item is 1-based and includes the virtual items."""
        self.ensure()
        start = max(int(item or 1) - 1, 0)
        count = max(min(int(count or self.PAGE), self.PAGE), 1)
        with self.lock:
            if self.synth:
                return [self._row(it) for it in self.synth["items"][start:start + count]]
            v = self.virtual
            out = []
            if start < v:
                out.append({"L1": "Search", "L2": "Library, TIDAL, Qobuz", "URL": ""})
            lo, hi = max(start - v, 0), min(start + count - v, self.count)
            missing = [i for i in range(lo, hi) if i not in self.items]
            if missing:
                self._load(missing[0], missing[-1] - missing[0] + 1)
            for i in range(lo, hi):
                out.append(self._row(self.items.get(i) or {}))
            return out

    HIDDEN = {"Text": "", "TimeoutSec": 0, "UserInputRequired": "None", "InitialUserInput": "", "Show": False,
              "TextForItems": [], "LocalExit": False}

    def status_msg(self):
        return getattr(self, "status", None) or dict(self.HIDDEN)

    def _prompt(self, key, text, value="", action="Search"):
        self.pending_input = key
        self.status = {"Text": text, "TimeoutSec": 0, "UserInputRequired": "AlphaNumeric",
                       "InitialUserInput": value, "Show": True, "TextForItems": [action, "Cancel"],
                       "LocalExit": False}
        return "prompt"

    def _maybe_artist_albums(self):
        """After opening a search result: if Roon only offers "Play Artist", add the artist's albums."""
        if self.sess != self.key or self.count > 2:
            return
        first = self._load(0, self.count)
        if not any((it.get("title") or "").startswith("Play Artist") for it in first):
            return
        artist = self._text(self.title)
        name, body = self._browse(hier="search", sess=self.aux, pop_all=True, input=artist)
        if name != "Success":
            return
        cats = self._load(0, 10, sess=self.aux, hier="search", into=False)
        cat = next((c for c in cats if c.get("title") == "Albums" and c.get("item_key")), None)
        if not cat:
            return
        name, body = self._browse(hier="search", sess=self.aux, item_key=cat["item_key"])
        lst = (body or {}).get("list") or {}
        if name != "Success" or not lst.get("count"):
            return
        albums = self._load(0, min(int(lst["count"]), self.PAGE), sess=self.aux, hier="search", into=False)
        want = artist.lower()
        mine = [a for a in albums if want in self._text(a.get("subtitle")).lower()]
        log("BROWSE", "%s artist %r: %d of %d album results match" % (cname(self.k), artist, len(mine), len(albums)))
        if not mine:
            return
        self.synth = {"title": self.title, "subtitle": "%d Albums" % len(mine), "level": self.shown_level,
                      "items": first + mine, "n_main": len(first), "aux_level": int(lst.get("level") or 0)}
        self.artist_cache = {(self.hier, self.title, self.level): self.synth}
        self.update_count += 1

    def select(self, item):
        """Returns True (list changed), "prompt" (text input needed) or False."""
        with self.lock:
            if self.synth:
                i = int(item) - 1
                s = self.synth
                if not 0 <= i < len(s["items"]):
                    return False
                it = s["items"][i]
                if i < s["n_main"]:            # "Play Artist" etc. live in the main session
                    self.synth = None
                    return self._set(*self._browse(item_key=it["item_key"]))
                self.parent, self.synth, self.sess = s, None, self.aux
                return self._set(*self._browse(item_key=it["item_key"]))
            i = int(item) - 1 - self.virtual
            if i < 0:
                return self._prompt(self.GLOBAL, "Search Roon")
            if i not in self.items and i < self.count:
                # the app may select from a list it cached before our cache was reset (e.g. double BackToTop)
                self._load(i, 1)
            it = self.items.get(i)
            if not it or not it.get("item_key"):
                log("BROWSE", "%s select %d: no item (count %d)" % (cname(self.k), int(item), self.count))
                return False
            ip = it.get("input_prompt")
            if ip:
                # Library > Search only searches the library; use Roon's global search like the Roon app
                return self._prompt(self.GLOBAL, ip.get("prompt") or it.get("title") or "Search",
                                    ip.get("value") or "", ip.get("action") or "Search")
            if self._set(*self._browse(item_key=it["item_key"])):
                self._maybe_artist_albums()
                return True
            return False

    def answer(self, text):
        """User answered the text prompt; returns True if the list changed."""
        with self.lock:
            self.status = None
            key, self.pending_input = getattr(self, "pending_input", None), None
            if not key or not text:
                return False
            if key == self.GLOBAL:
                if self._set(*self._browse(hier="search", sess=self.key, pop_all=True, input=text)):
                    self.hier, self.sess, self.synth, self.parent = "search", self.key, None, None
                    return True
                return False
            return self._set(*self._browse(item_key=key, input=text))

    def back(self, top=False):
        with self.lock:
            if top or (self.hier == "search" and self.level == 0 and not self.synth and self.sess == self.key):
                self._reset()
                return self._set(*self._browse(pop_all=True))
            if self.synth:                      # leave the artist page: main session pops one level
                self.synth = None
                return self._back_main()
            if self.sess == self.aux:
                name, body = self._browse(pop_levels=1)
                lvl = int(((body or {}).get("list") or {}).get("level") or 0)
                if self.parent and lvl <= self.parent["aux_level"]:
                    self.sess, self.synth, self.parent = self.key, self.parent, None
                    self.update_count += 1
                    return True
                return self._set(name, body)
            return self._back_main()

    def _back_main(self):
        if not self._set(*self._browse(pop_levels=1)):
            return False
        cached = self.artist_cache.get((self.hier, self.title, self.level))
        if cached:                              # back from "Play Artist" actions to the artist page
            self.synth = cached
            self.update_count += 1
        return True


MENUS = {}


def roon_menu(k):
    m = MENUS.get(k)
    if m is None:
        m = MENUS[k] = RoonMenu(k)
    return m


def zone_props(k):
    """Media player properties for control k from its Roon zone (or an idle placeholder)."""
    c = ROON["client"]
    oid = ROON["map"].get(k)
    z = c.zone_for_output(oid) if (c and oid) else None
    if z is None:
        return {"PlayerState": "Stopped", "Title": "", "Artist": "", "Album": "", "AlbumArtUrl": "",
                "ElapsedSec": 0, "TrackSec": 0, "ProgressBar": False, "ActionsAvailable": [],
                "TextLines": ["", "", "", ""], "MediaReady": False}
    np = z.get("now_playing") or {}
    three = np.get("three_line") or {}
    st = z.get("settings") or {}
    acts = []
    if z.get("is_play_allowed"):
        acts.append("Play")
    if z.get("is_pause_allowed"):
        acts.append("Pause")
    acts.append("Stop")
    if z.get("is_next_allowed"):
        acts.append("NextTrack")
    if z.get("is_previous_allowed"):
        acts.append("PreviousTrack")
    acts += ["Shuffle", "Repeat"]
    if z.get("is_seek_allowed"):
        acts.append("Seek")
    title, artist, album = three.get("line1") or "", three.get("line2") or "", three.get("line3") or ""
    length = np.get("length") or 0
    return {"PlayerState": STATE_MAP.get(z.get("state"), "Stopped"),
            # the Crestron Home now-playing card shows only Artist (big) and Album (below): put title over artist
            "Title": title, "Artist": title, "Album": artist,
            "AlbumArtUrl": c.image_url(np.get("image_key")),
            "ElapsedSec": int(np.get("seek_position") or 0), "TrackSec": int(length),
            "ProgressBar": bool(length), "ActionsAvailable": acts,
            "ShuffleState": 1 if st.get("shuffle") else 0,
            "RepeatState": LOOP_TO_REPEAT.get(st.get("loop"), 0),
            "TextLines": [title, artist, album, ""], "MediaReady": bool(np),
            "PlayerName": z.get("display_name") or ""}


def refresh_control(k, push=True):
    st = player_state(k)
    new = zone_props(k)
    changes = {key: v for key, v in new.items() if st.get(key) != v}
    if not changes:
        return
    st.update(changes)
    if "Title" in changes or "TextLines" in changes:     # full now-playing text, for display debugging
        log("NOWPLAY", "%s Title=%r Artist=%r Album=%r TextLines=%r" % (
            cname(k), st.get("Title"), st.get("Artist"), st.get("Album"), st.get("TextLines")))
    if not push:
        return
    for sess in list(ACTIVE.get(k, ())):
        try:
            sess.emit("StateChanged", changes)
        except OSError:
            ACTIVE.get(k, set()).discard(sess)
    if set(changes) - {"ElapsedSec"}:
        cip_now_playing(k)


def on_roon_zones(changed_zone_ids):
    c = ROON["client"]
    for k, oid in ROON["map"].items():
        z = c.zone_for_output(oid)
        if z is None or z.get("zone_id") in changed_zone_ids:
            refresh_control(k)


def cip_now_playing(k):
    sock = cip_sock_for(k)
    if sock is None:
        return
    jb = 100 * ctrl_off(k)
    st = player_state(k)
    lines = [st.get("Title") or "", st.get("Artist") or "", st.get("Album") or "", st.get("StationName") or ""]
    try:
        for i, t in enumerate(lines):
            sock.sendall(cip_serial(131 + i + jb, t[:180]))
        sock.sendall(cip_serial(130 + jb, (st.get("AlbumArtUrl") or "")[:180]))
        ps = st.get("PlayerState")
        for off, on in ((1, ps == "Playing"), (2, ps == "Paused"), (3, ps == "Stopped"),
                        (8, bool(st.get("ShuffleState"))), (9, bool(st.get("RepeatState")))):
            sock.sendall(cip_digital(100 + off + jb, on))
    except OSError:
        pass


def player_state(k):
    st = PLAYERS.get(k)
    if st is None:
        st = {"Version": "1.0", "Instance": "roon:%d" % k, "Language": "en",
              "ActionsSupported": ["Play", "Pause", "Stop", "NextTrack", "PreviousTrack", "Shuffle", "Repeat", "Seek"],
              "ActionsAvailable": ["Play", "Pause", "Stop", "NextTrack", "PreviousTrack", "Shuffle", "Repeat", "Seek"],
              "ProviderName": "Roon", "PlayerState": "Paused", "PlayerIcon": 0,
              "PlayerName": cname(k).replace("_", " "), "MediaType": "Audio",
              "Title": "Testnummer", "Artist": "Roon via Crestron", "Album": "Proef", "Genre": "",
              "AlbumArtUrl": "http://%s:5005/art/roon.png" % IP, "StationName": "",
              "ProgressBar": True, "ElapsedSec": 0, "TrackSec": 240, "TrackNum": 1, "TrackCnt": 1,
              "NextTitle": "", "MediaReady": True, "ShuffleState": 0, "RepeatState": 0,
              "Busy": False, "StreamState": "", "StatusMsg": None,
              "TextLines": ["Testnummer", "Roon via Crestron", "Proef", ""]}
        st["PropertiesSupported"] = [n for n in st if n not in ("StatusMsg",)]
        PLAYERS[k] = st
        if ROON["client"] is not None:
            st.update(zone_props(k))
    return st


class CrpcServer:
    """Minimal CRPC (JSON-RPC 2.0 over a serial join) media player server, one per MMS control.

    Join framing seen from Crestron Home: '2' + 2 hex handle + 'c' (more follows) / 'e' (last) + 4 hex length + data.
    """
    def __init__(self, k, send):
        self.k = k
        self.join = 1 + ctrl_off(k)
        self.send_raw = send
        self.rx = {}
        self.uuid = str(uuid.uuid5(uuid.NAMESPACE_DNS, ("roon-mms1e-%d" if PER_ZONE["on"] else "roon-mms-%d") % k))
        self.instance = "roon:%d" % k

    def feed(self, text):
        if len(text) < 8 or text[0] != "2":
            log("CRPC", "%s unframed: %r" % (cname(self.k), text[:200]))
            return
        handle, flag, body = text[1:3], text[3], text[8:]
        self.rx[handle] = self.rx.get(handle, "") + body
        if flag == "e":
            msg = self.rx.pop(handle)
            self.handle_msg(handle, msg)

    def reply(self, handle, obj):
        data = json.dumps(obj, separators=(",", ":"))
        chunk = 200
        parts = [data[i:i + chunk] for i in range(0, len(data), chunk)] or [""]
        for i, part in enumerate(parts):
            flag = "e" if i == len(parts) - 1 else "c"
            self.send_raw(self.join, "2%s%s%04X%s" % (handle, flag, len(part), part))
        log("CRPC-TX", "%s %s" % (cname(self.k), data[:400]))

    def handle_msg(self, handle, msg):
        log("CRPC-RX", "%s %s" % (cname(self.k), msg[:600]))
        try:
            req = json.loads(msg)
        except ValueError:
            return
        method = req.get("method", "")
        rid = req.get("id")
        params = req.get("params") or {}
        result = None
        if method == "Crpc.Register":
            result = {"ver": "1.0", "name": "Roon MMS " + cname(self.k), "uuid": self.uuid,
                      "maxPacketSize": 65535, "encoding": "UTF-8", "format": "JSON",
                      "connections": {"symbol/json-rpc": {"ip": "0.0.0.0", "port": "0"},
                                      "cip-direct/json-rpc": {"ip": direct_endpoint(self.k)[0],
                                                              "port": str(direct_endpoint(self.k)[1])}}}
        elif method == "Crpc.GetObjects":
            result = {"objects": {"object": [{"@category": ["Media Player", "Residential"],
                                              "name": "RoonMediaPlayer", "instanceName": self.instance,
                                              "interfaces": ["IMediaPlayer"], "uuid": self.uuid},
                                             {"@category": ["Media Player", "Residential"],
                                              "name": "RoonMenu", "instanceName": "roonmenu:%d" % self.k,
                                              "interfaces": ["IMenu"],
                                              "uuid": str(uuid.uuid5(uuid.NAMESPACE_DNS, ("roonmenu1e-%d" if PER_ZONE["on"] else "roonmenu-%d") % self.k))}]}}
        elif method == "Crpc.RegisterEvent" or method == "Crpc.DeregisterEvent":
            result = {}
        elif "." in method and method.split(".", 1)[0] == self.instance:
            result = self.player_method(handle, method.split(".", 1)[1], params)
        elif "." in method and method.split(".", 1)[0] == "roonmenu:%d" % self.k:
            result = self.menu_method(handle, method.split(".", 1)[1], params)
        else:
            log("CRPC", "%s UNHANDLED method %s params %s" % (cname(self.k), method, json.dumps(params)[:300]))
        if rid is not None:
            self.reply(handle, {"jsonrpc": "2.0", "id": rid, "result": result, "error": None})

    def emit(self, ev, parameters):
        h = getattr(self, "events", {}).get(ev)
        if not h:
            return
        self.reply("00", {"jsonrpc": "2.0", "method": self.instance + ".event",
                          "params": {"ev": ev, "handle": h, "parameters": parameters}})

    def emit_menu(self, ev, parameters):
        h = getattr(self, "menu_events", {}).get(ev)
        if not h:
            return
        self.reply("00", {"jsonrpc": "2.0", "method": roon_menu(self.k).instance + ".event",
                          "params": {"ev": ev, "handle": h, "parameters": parameters}})

    def menu_method(self, handle, name, params):
        m = roon_menu(self.k)
        if name == "RegisterEvent":
            if not hasattr(self, "menu_events"):
                self.menu_events = {}
            self.menu_events[params.get("ev")] = params.get("handle")
            return {}
        if name == "DeregisterEvent":
            return {}
        if name == "GetProperty":
            props = m.props()
            pn = params.get("propName")
            return props if pn is None else {pn: props.get(pn)}
        if name == "GetData":
            return m.get_data(params.get("item"), params.get("count"))
        if name not in ("Select", "Back", "BackToTop", "Reset", "StatusMsgResponseMenu"):
            log("CRPC", "%s UNHANDLED menu method %s %s" % (cname(self.k), name, json.dumps(params)[:300]))
            return None
        # Reply at once and do the Roon work in the background, with BusyChanged around it, so the
        # app shows its busy indicator instead of an unresponsive page.
        threading.Thread(target=self._menu_work, args=(m, name, params or {}), daemon=True).start()
        return None

    def _menu_work(self, m, name, params):
        m.busy = True
        self.emit_menu("BusyChanged", {"Busy": True})
        changed = False
        try:
            if name == "Select":
                log("ACTION", "%s menu Select %s" % (cname(self.k), params))
                changed = m.select(params.get("item") or 0)
                if changed == "prompt":
                    self.emit_menu("StatusMsgMenuChanged", m.status_msg())
                    changed = False
            elif name == "Back":
                changed = m.back()
            elif name in ("BackToTop", "Reset"):
                changed = m.back(top=True)
            elif name == "StatusMsgResponseMenu":
                log("ACTION", "%s menu input %s" % (cname(self.k), json.dumps(params)[:200]))
                text = params.get("userInput") or ""
                cancelled = params.get("id") == 2  # id = pressed button (1-based TextForItems): 2 = Cancel
                self.emit_menu("StatusMsgMenuChanged", dict(m.HIDDEN))
                changed = m.answer("" if cancelled else text)
                self.emit_menu("StatusMsgMenuChanged", m.status_msg())
        except Exception as e:
            log("CRPC", "%s menu %s failed: %s" % (cname(self.k), name, e))
        finally:
            m.busy = False
        if changed:
            m.ensure()
            self.emit_menu("StateChanged", m.state())
            self.emit_menu("ListChanged", {"item": 1, "count": m.total})
        self.emit_menu("BusyChanged", {"Busy": False})

    def player_method(self, handle, name, params):
        st = player_state(self.k)
        if name == "RegisterEvent":
            if not hasattr(self, "events"):
                self.events = {}
            self.events[params.get("ev")] = params.get("handle")
            return {}
        if name == "DeregisterEvent":
            return {}
        if name == "GetProperty":
            pn = params.get("propName")
            if pn is None:
                return {k: v for k, v in st.items() if v is not None}
            return {pn: st.get(pn)}
        if name == "GetAllProperties":
            return {k: v for k, v in st.items() if v is not None}
        if name == "GetMenu":
            if ROON["client"] is None:
                return None
            return {"instanceName": roon_menu(self.k).instance}
        c = ROON["client"]
        oid = ROON["map"].get(self.k)
        if c is not None:
            log("ACTION", "%s %s %s -> %s" % (cname(self.k), name, json.dumps(params), oid))
            if not oid:
                return None
            if name in ("Play", "Pause", "Stop"):
                c.control(oid, name.lower())
            elif name == "NextTrack":
                c.control(oid, "next")
            elif name == "PreviousTrack":
                c.control(oid, "previous")
            elif name == "Seek":
                c.seek(oid, params.get("time") or 0)
                return int(params.get("time") or 0)
            elif name == "Shuffle":
                c.settings(oid, shuffle=not bool(st.get("ShuffleState")))
            elif name == "Repeat":
                c.settings(oid, loop=REPEAT_TO_LOOP[(st.get("RepeatState", 0) + 1) % 3])
            else:
                log("CRPC", "%s UNHANDLED player method %s %s" % (cname(self.k), name, json.dumps(params)[:300]))
            return None
        changes = {}
        if name == "Play":
            changes["PlayerState"] = "Playing"
        elif name in ("Pause",):
            changes["PlayerState"] = "Paused"
        elif name == "Stop":
            changes["PlayerState"] = "Stopped"
        elif name in ("NextTrack", "PreviousTrack"):
            changes["TrackNum"] = st["TrackNum"] + (1 if name == "NextTrack" else -1)
            changes["Title"] = "Testnummer %d" % changes["TrackNum"]
            changes["ElapsedSec"] = 0
        elif name == "Shuffle":
            changes["ShuffleState"] = 0 if st["ShuffleState"] else 1
        elif name == "Repeat":
            changes["RepeatState"] = (st["RepeatState"] + 1) % 3
        elif name == "Seek":
            changes["ElapsedSec"] = int(params.get("time") or 0)
        else:
            log("CRPC", "%s UNHANDLED player method %s %s" % (cname(self.k), name, json.dumps(params)[:300]))
            return None
        log("ACTION", "%s %s %s" % (cname(self.k), name, json.dumps(params)))
        st.update(changes)
        if "Title" in changes:
            st["TextLines"] = [st["Title"], st["Artist"], st["Album"], ""]
            changes["TextLines"] = st["TextLines"]
        self.emit("StateChanged", changes)
        cip_now_playing(self.k)
        return changes.get("ElapsedSec") if name == "Seek" else None


def cip_client(ipid, host, slot=None, src_ip=None):
    """Behave like an MMS after 'addmaster': connect to the processor on CIP 41794.

    5A mode: one connection carrying 6 controls. Per-zone mode (slot given): an MMS-1E for one Roon output,
    connecting from that device's own IP alias.
    """
    import struct
    ctrls = [(slot, 0)] if slot is not None else [(k, k) for k in range(MMS_CONTROLS)]   # (k, join offset)
    by_off = {off: k for k, off in ctrls}
    tag = ("%s/%s" % (src_ip, cname(slot))) if slot is not None else "5A"
    while True:
        if slot is not None and DEVICES.get(slot, {}).get("ipid") != ipid:
            log("CIP", "%s: IP-ID changed, stopping old client" % tag)
            return
        try:
            if src_ip:
                sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                sock.settimeout(10)
                sock.bind((src_ip, 0))
                sock.connect((host, 41794))
            else:
                sock = socket.create_connection((host, 41794), timeout=10)
            sock.settimeout(1.0)
            log("CIP", "%s connected to %s:41794 as IP-ID %02X" % (tag, host, ipid))
            buf = b""
            last_hb = time.time()
            registered = False
            crpc = {off: CrpcServer(k, lambda j, t: sock.sendall(cip_serial(j, t))) for k, off in ctrls}
            while True:
                if registered and time.time() - last_hb > 15:
                    sock.sendall(b"\x0d\x00\x02\x00\x00")
                    last_hb = time.time()
                try:
                    data = sock.recv(4096)
                    if not data:
                        log("CIP", "closed by processor")
                        break
                    buf += data
                except socket.timeout:
                    continue
                while len(buf) >= 3:
                    typ = buf[0]
                    ln = struct.unpack(">H", buf[1:3])[0]
                    if len(buf) < 3 + ln:
                        break
                    payload = buf[3:3 + ln]
                    buf = buf[3 + ln:]
                    if typ == 0x0E:
                        continue  # heartbeat reply
                    if typ == 0x12 and len(payload) >= 8 and payload[4] == 0x34:
                        join = ((payload[5] << 8) | payload[6]) + 1
                        flags = payload[7]
                        raw = payload[8:]
                        text = raw.decode("utf-16-le", "replace") if flags & 0x04 else raw.decode("utf-8", "replace")
                        if join - 1 in crpc:
                            crpc[join - 1].feed(text)
                            continue
                        log("CIP-SER", "%s join %d (%s) <- %r" % (tag, join, describe_join("serial", join), text))
                        if join - 11 in by_off:
                            rep = config_reply(by_off[join - 11], text)
                            if rep:
                                sock.sendall(cip_serial(join, rep))
                                log("CIP-TX", "join %d -> %r" % (join, rep))
                        continue
                    if typ == 0x05 and len(payload) >= 4:
                        dtype = payload[3]
                        if dtype == 0x34 and len(payload) >= 7:
                            join = ((payload[4] << 8) | payload[5]) + 1
                            text = payload[7:].decode("utf-8", "replace")
                            log("CIP-SER", "%s join %d (%s) <- %r" % (tag, join, describe_join("serial", join), text))
                            if join - 11 in by_off:
                                rep = config_reply(by_off[join - 11], text)
                                if rep:
                                    sock.sendall(cip_serial(join, rep))
                                    log("CIP-TX", "join %d -> %r" % (join, rep))
                            continue
                        if dtype in (0x00, 0x27) and len(payload) >= 6:
                            j = ((payload[5] & 0x7F) << 8 | payload[4]) + 1
                            val = not (payload[5] & 0x80)
                            log("CIP-DIG", "%s join %d (%s) = %s" % (tag, j, describe_join("digital", j), val))
                            if val:
                                cip_transport(by_off.get(j // 100 - 1), j % 100)
                            continue
                        if dtype == 0x03 and payload[4:5] == b"\x16":
                            log("CIP", "update request finished -> sending Ready on Config joins")
                            if slot is not None:
                                DEVICES[slot]["sock"] = sock
                            else:
                                CIP_SOCK["sock"] = sock
                            for k, off in ctrls:
                                sock.sendall(cip_serial(11 + off, "Ready"))
                                cip_now_playing(k)
                            continue
                    log("CIP-RX", "type %02X len %d: %s %r" % (typ, ln, payload.hex(), payload[:120]))
                    if typ == 0x0F:  # registration request
                        reg = bytes([0x01, 0x00, 0x0B, 0x00, 0x00, 0x00, 0x00, 0x00, ipid, 0x40, 0xFF, 0xFF, 0xF1, 0x01])
                        sock.sendall(reg)
                        log("CIP-TX", "register IP-ID %02X" % ipid)
                    elif typ == 0x02:
                        if payload[:2] == b"\xff\xff":
                            log("CIP", "%s registration REFUSED, retrying in 10 s" % tag)
                            raise OSError("registration refused")
                        else:
                            registered = True
                            log("CIP", "%s registered OK" % tag)
                            sock.sendall(b"\x05\x00\x05\x00\x00\x02\x03\x00")  # ask for update
                    elif typ == 0x0D:
                        sock.sendall(b"\x0e\x00\x02\x00\x00")
        except OSError as e:
            log("CIP", "%s error: %s" % (tag, e))
        try:
            sock.close()
        except (OSError, NameError):
            pass
        if slot is not None and DEVICES.get(slot, {}).get("sock") is not None:
            DEVICES[slot]["sock"] = None
        time.sleep(10)

class DirectCrpc(CrpcServer):
    """CRPC over the cip-direct TCP transport (Crestron.SecureCrpc.CipDirectTransport)."""
    def __init__(self, k, conn):
        CrpcServer.__init__(self, k, None)
        self.conn = conn
        self.send_lock = threading.Lock()
        ACTIVE.setdefault(k, set()).add(self)

    def reply(self, handle, obj):
        data = json.dumps(obj, separators=(",", ":")).encode("utf-8")
        payload = b"\x01" + data
        with self.send_lock:
            self.conn.sendall(b"\x14" + len(payload).to_bytes(2, "big") + payload)
        if b'"parameters":{"ElapsedSec"' not in data:
            log("DIRECT-TX", "%s %s" % (cname(self.k), data[:300].decode("utf-8", "replace")))


def raw_server(port, k=None, bind_ip="0.0.0.0"):
    """cip-direct server: CRPC over TCP, one port per MMS control (41800 + k), or 41800 on a per-zone IP."""
    if k is None:
        k = port - 41800
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        srv.bind((bind_ip, port))
    except OSError as e:
        log("ERR", "cannot listen on TCP %d: %s" % (port, e))
        return
    srv.listen(8)
    log("LISTEN", "TCP %d (cip-direct %s)" % (port, cname(k)))
    handle_counter = [0]
    while True:
        conn, addr = srv.accept()
        handle_counter[0] += 1
        def run(c=conn, a=addr, h=handle_counter[0]):
            log("DIRECT", "%s:%d -> %s" % (a[0], a[1], cname(k)))
            crpc = DirectCrpc(k, c)
            buf = b""
            try:
                while True:
                    d = c.recv(65536)
                    if not d:
                        break
                    buf += d
                    while len(buf) >= 3:
                        typ = buf[0]
                        ln = int.from_bytes(buf[1:3], "big")
                        if len(buf) < 3 + ln:
                            break
                        pl = buf[3:3 + ln]
                        buf = buf[3 + ln:]
                        if typ == 0x13:
                            log("DIRECT", "%s connect request %s name=%r" % (cname(k), pl[:10].hex(), pl[10:]))
                            c.sendall(b"\x02\x00\x04" + h.to_bytes(2, "big") + b"\x00\x7f")
                        elif typ == 0x0D:
                            c.sendall(b"\x0e\x00\x02" + pl[:2])
                        elif typ == 0x14:
                            flags, data = pl[0], pl[1:]
                            if flags != 1:
                                log("DIRECT", "%s data flags %d" % (cname(k), flags))
                            crpc.handle_msg("00", data.decode("utf-8", "replace"))
                        else:
                            log("DIRECT-RX", "%s type %02X %s" % (cname(k), typ, pl[:80].hex()))
            except OSError as e:
                log("DIRECT", "error %s" % e)
            ACTIVE.get(k, set()).discard(crpc)
            log("DIRECT", "closed %s %s" % (a[0], cname(k)))
        threading.Thread(target=run, daemon=True).start()

def device_for_local_ip(ip):
    for k, d in DEVICES.items():
        if d["ip"] == ip:
            return k
    return None


def device_hostname(k):
    import re
    name = re.sub(r"[^A-Z0-9]+", "-", (control_zone_name(k) or "ZONE").upper()).strip("-")
    return ("ROON-" + name)[:24]


def discovery_reply(k):
    d = DEVICES[k]
    ver = "Autonomic-MMS-1E [v%s (Jan 01 2020), #%s] @E-%s" % (VERSION, d["mac"][4:].upper(), d["mac"])
    reply = bytearray(394)
    reply[0:10] = bytes.fromhex(HEADER)
    reply[10:10 + len(d["host"])] = d["host"].encode("ascii")
    reply[0x10A:0x10A + len(ver)] = ver.encode("ascii")
    return bytes(reply)


def device_udp(k):
    """UDP 41794 socket bound to the device's own IP: answers unicast queries and sends broadcast replies."""
    d = DEVICES[k]
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    if hasattr(socket, "SO_REUSEPORT"):
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    s.bind((d["ip"], 41794))
    d["udp"] = s
    while True:
        try:
            pkt, a = s.recvfrom(2048)
        except OSError:
            return
        if pkt[:1] == b"\x14" and a[0] not in OWN_IPS:
            s.sendto(discovery_reply(k), a)
            log("CRESDISC", "%s (unicast) replied to %s:%d as %s" % (d["ip"], a[0], a[1], d["host"]))


OWN_IPS = set()


DISC_SEEN = {}


def per_zone_discovery():
    """Broadcast query listener for per-zone mode; every started device answers from its own IP."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    if hasattr(socket, "SO_REUSEPORT"):
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
    s.bind(("", 41794))
    log("LISTEN", "Crestron autodiscovery UDP 41794 (per-zone MMS-1E devices)")
    while True:
        pkt, a = s.recvfrom(2048)
        if a[0] in OWN_IPS or pkt[:1] != b"\x14":
            continue
        for k, d in sorted(DEVICES.items()):
            if d.get("udp") is not None:
                try:
                    d["udp"].sendto(discovery_reply(k), a)
                except OSError as e:
                    log("ERR", "discovery reply from %s: %s" % (d["ip"], e))
        now = time.time()
        if now - DISC_SEEN.get(a[0], 0) > 60:      # some apps query many times a second: log once a minute per caller
            DISC_SEEN[a[0]] = now
            log("CRESDISC", "query from %s:%d -> replied for %s (repeats from this caller not logged for 60 s)" % (a[0], a[1],
                ", ".join("%s=%s" % (d["ip"], d["host"]) for _, d in sorted(DEVICES.items()) if d.get("udp"))))


def alias_present(ip):
    try:
        t = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        t.bind((ip, 0))
        t.close()
        return True
    except OSError:
        return False


EXCLUDE = set()


def start_device(k):
    """Bring up the emulated MMS-1E for slot k on its IP alias (retries until the alias exists)."""
    if k in DEVICES and DEVICES[k].get("started"):
        return
    ip = PER_ZONE["ips"][k]
    last = int(ip.split(".")[-1])
    d = DEVICES.setdefault(k, {"ip": ip, "mac": "02524f4e%04x" % last, "ipid": None, "sock": None})
    d["host"] = device_hostname(k)
    oid = ROON["map"].get(k)
    if oid and ROON["ipids"].get(oid) is not None and d["ipid"] is None:
        d["ipid"], d["master"] = ROON["ipids"][oid]
    d["started"] = True
    OWN_IPS.add(ip)

    def run():
        while not alias_present(ip):
            log("DEVICE", "%s (%s): IP alias %s not on this host yet, retrying in 30 s" % (d["host"], cname(k), ip))
            time.sleep(30)
        threading.Thread(target=device_udp, args=(k,), daemon=True).start()
        threading.Thread(target=tcp_server, args=(5004, True, ip), daemon=True).start()
        threading.Thread(target=raw_server, args=(41800, k, ip), daemon=True).start()
        log("DEVICE", "MMS-1E %s up on %s for Roon zone %s (IP-ID %s)"
            % (d["host"], ip, cname(k), "%02X" % d["ipid"] if d["ipid"] is not None else "none yet"))
        if d["ipid"] is not None:
            threading.Thread(target=cip_client, args=(d["ipid"], d["master"], k, ip), daemon=True).start()
    threading.Thread(target=run, daemon=True).start()


def set_device_ipid(k, ipid, master):
    d = DEVICES[k]
    if d.get("ipid") == ipid:
        return
    d["ipid"], d["master"] = ipid, master
    oid = ROON["map"].get(k)
    if oid:
        if ipid is None:
            ROON["ipids"].pop(oid, None)
        else:
            ROON["ipids"][oid] = [ipid, master]
        save_controls()
    log("DEVICE", "%s (%s): IP-ID %s from %s" % (d["host"], cname(k), "%02X" % ipid if ipid is not None else "removed", master))
    if ipid is not None:
        threading.Thread(target=cip_client, args=(ipid, master, k, d["ip"]), daemon=True).start()


def save_controls():
    store = ROON["store"]
    if not store:
        return
    tmp = store + ".tmp"
    with open(tmp, "w") as f:
        json.dump({"map": {str(k): v for k, v in ROON["map"].items()}, "names": ROON["names"],
                   "ipids": ROON["ipids"]}, f, indent=1)
    os.replace(tmp, store)


def start_roon(args):
    import roon_client
    host, _, port = args.roon.partition(":")
    wanted = {}
    for part in filter(None, (p.strip() for p in args.map.split(","))):
        ctrl, _, out = part.partition("=")
        if ctrl.strip() in CONTROL_NAMES:
            wanted[CONTROL_NAMES.index(ctrl.strip())] = out.strip()
    store = args.roon_store + (".zones.json" if PER_ZONE["on"] else ".controls.json")
    ROON["store"] = store
    if os.path.exists(store):
        try:
            with open(store) as f:
                d = json.load(f)
            ROON["map"] = {int(k): v for k, v in d.get("map", {}).items()}
            ROON["names"] = d.get("names", {})
            ROON["ipids"] = d.get("ipids", {})
        except (ValueError, OSError) as e:
            log("ROON", "control map unreadable (%s), starting fresh" % e)

    save = save_controls

    def assign():
        """Give every Roon output a control slot (stable, persisted). Returns newly assigned controls."""
        c = ROON["client"]
        outs = sorted(c.outputs(), key=lambda o: o[1].lower())
        by_name = {name: oid for oid, name, _ in outs}
        new = []
        if not ROON["map"]:
            for k, name in wanted.items():
                if name in by_name:
                    ROON["map"][k] = by_name[name]
                    new.append(k)
        assigned = set(ROON["map"].values())
        for oid, name, _ in outs:
            ROON["names"][oid] = name
            if oid in assigned:
                continue
            free = [k for k in range(max_slots()) if k not in ROON["map"]]
            if not free:
                log("ROON", "no free MMS control for output %s" % name)
                continue
            ROON["map"][free[0]] = oid
            assigned.add(oid)
            new.append(free[0])
        save()
        return new

    state = {"first": True}

    def on_zones(changed):
        c = ROON["client"]
        if not c.zones:
            return
        new = assign()
        if PER_ZONE["on"]:
            for k, d in DEVICES.items():           # a zone renamed in Roon: new hostname and source name
                h = device_hostname(k)
                if d.get("host") and d["host"] != h:
                    log("DEVICE", "%s renamed to %s" % (d["host"], h))
                    d["host"] = h
                    if k not in new:
                        announce_control(k)
        if state["first"] or new:
            log("ROON", "mapping: " + ", ".join("%s=%s" % (CONTROL_NAMES[k] if not PER_ZONE["on"] else DEVICES.get(k, {}).get("ip", "slot%d" % k), control_zone_name(k))
                                               for k, _ in sorted(ROON["map"].items())))
            for k in (sorted(ROON["map"]) if state["first"] else new):
                if PER_ZONE["on"]:
                    if ROON["names"].get(ROON["map"].get(k)) in EXCLUDE:
                        log("DEVICE", "slot %d (%s) excluded, not offered" % (k, control_zone_name(k)))
                        continue
                    start_device(k)
                refresh_control(k)
                announce_control(k)
            state["first"] = False
            return
        on_roon_zones(changed)

    c = roon_client.RoonClient(host, int(port or 9330), args.roon_store, args.roon_extension, args.roon_name,
                               log, on_zones)
    ROON["client"] = c
    c.start()


def announce_control(k):
    """Make Crestron Home re-read the provider list of control k (a new Roon zone got this slot)."""
    sock = cip_sock_for(k)
    if sock is not None:
        try:
            sock.sendall(cip_serial(11 + ctrl_off(k), "Ready"))
            log("CIP-TX", "join %d -> 'Ready' (zone %s)" % (11 + ctrl_off(k), control_zone_name(k)))
        except OSError:
            pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--watch", default="192.168.1.200", help="only log discovery traffic from this IP ('' = all)")
    ap.add_argument("--banner5004", action="store_true", help="send a banner on connect to port 5004")
    ap.add_argument("--model", default="Autonomic-MMS-5A", help="model text in the Crestron discovery reply")
    ap.add_argument("--hostname", default="MMS-ROON", help="hostname in the Crestron discovery reply")
    ap.add_argument("--roon", default="", help="Roon Core host[:port] to bridge to (empty = static test data)")
    ap.add_argument("--roon-store", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "roon.store"),
                    help="key=value file holding the extension token (never logged)")
    ap.add_argument("--roon-extension", default="nl.private.crestronhome.roon.harness")
    ap.add_argument("--roon-name", default="Crestron Home (test harness)")
    ap.add_argument("--idle-off", type=int, default=300,
                    help="seconds without Roon playback before a zone reports its volume device off (0 = never)")
    ap.add_argument("--exclude", default="", help="Roon output names not offered as MMS-1E, comma separated")
    ap.add_argument("--map", default="", help="control=Roon output name, comma separated, e.g. Main=Woonkamer BS,Player_A=Keuken")
    ap.add_argument("--cip", default="", help="IP-ID (hex) to register with on CIP 41794 at --watch at start")
    ap.add_argument("--per-zone-ips", default="",
                    help="comma separated IP aliases: one emulated MMS-1E per Roon output (instead of one MMS-5A)")
    args = ap.parse_args()
    IDLE_OFF["sec"] = args.idle_off
    EXCLUDE.update(n.strip() for n in args.exclude.split(",") if n.strip())
    if args.per_zone_ips:
        PER_ZONE["on"] = True
        PER_ZONE["ips"] = [i.strip() for i in args.per_zone_ips.split(",") if i.strip()]
        OWN_IPS.add(IP)
        threading.Thread(target=per_zone_discovery, daemon=True).start()
        if args.roon:
            start_roon(args)
        log("START", "Roon bridge (per-zone MMS-1E) on %s, IP aliases %s" % (IP, ", ".join(PER_ZONE["ips"])))
        threading.Thread(target=http_server, args=(5005,), daemon=True).start()
        try:
            threading.Event().wait()
        except KeyboardInterrupt:
            log("STOP", "bye")
        return
    if args.roon:
        start_roon(args)
    if args.cip:
        CIP_MASTER["ipid"] = int(args.cip, 16)
        CIP_MASTER["host"] = args.watch
        threading.Thread(target=cip_client, args=(CIP_MASTER["ipid"], args.watch), daemon=True).start()
    threading.Thread(target=crestron_discovery_responder, args=(args.model, args.hostname), daemon=True).start()
    log("START", "Autonomic probe on %s (name %s, version %s, instances %s)"
        % (IP, SERVER_NAME, VERSION, ", ".join(i["id"] + "=" + i["name"] for i in INSTANCES)))
    threading.Thread(target=tcp_server, args=(5004, args.banner5004), daemon=True).start()
    threading.Thread(target=tcp_server, args=(5006, args.banner5004), daemon=True).start()
    threading.Thread(target=tcp_server, args=(23, True), daemon=True).start()
    threading.Thread(target=tcp_server, args=(41795, False), daemon=True).start()
    for k in range(MMS_CONTROLS):
        threading.Thread(target=raw_server, args=(41800 + k,), daemon=True).start()
    threading.Thread(target=http_server, args=(5005,), daemon=True).start()
    threading.Thread(target=http_server, args=(80,), daemon=True).start()
    threading.Thread(target=discovery_listener, args=(args.watch or None,), daemon=True).start()
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        log("STOP", "bye")


if __name__ == "__main__":
    main()
