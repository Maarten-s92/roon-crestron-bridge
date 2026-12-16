"""Minimal Roon extension client (websocket + MOO), standard library only.

Only what the MMS bridge needs: registry, transport (zones, control, seek, settings).
The extension token is read from / written to a key=value store file and never logged.
"""
import base64
import json
import os
import socket
import struct
import threading
import time

REGISTRY = "com.roonlabs.registry:1"
TRANSPORT = "com.roonlabs.transport:2"
BROWSE = "com.roonlabs.browse:1"
PING = "com.roonlabs.ping:1"
STATUS = "com.roonlabs.status:1"


class KvStore:
    def __init__(self, path):
        self.path = path
        self.values = {}
        if os.path.exists(path):
            with open(path) as f:
                for line in f:
                    line = line.rstrip("\n")
                    if "=" in line:
                        k, v = line.split("=", 1)
                        self.values[k] = v

    def get(self, key):
        return self.values.get(key)

    def set(self, key, value):
        self.values[key] = value
        tmp = self.path + ".tmp"
        with open(tmp, "w") as f:
            for k, v in self.values.items():
                f.write("%s=%s\n" % (k, v))
        os.replace(tmp, self.path)


IDLE_SEC = 30


class WebSocket:
    def __init__(self, host, port, path="/api"):
        self.sock = socket.create_connection((host, port), timeout=10)
        key = base64.b64encode(os.urandom(16)).decode()
        req = ("GET %s HTTP/1.1\r\nHost: %s:%d\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
               "Sec-WebSocket-Key: %s\r\nSec-WebSocket-Version: 13\r\n\r\n" % (path, host, port, key))
        self.sock.sendall(req.encode())
        resp = b""
        while b"\r\n\r\n" not in resp:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise OSError("websocket handshake closed")
            resp += chunk
        head, self.buf = resp.split(b"\r\n\r\n", 1)
        if b" 101 " not in head.split(b"\r\n")[0]:
            raise OSError("websocket handshake failed: %r" % head[:80])
        # never block forever: a half-open connection (core restarted without FIN) must be detected
        self.sock.settimeout(IDLE_SEC)
        try:
            self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        except OSError:
            pass
        self.pinged = False
        self.lock = threading.Lock()

    def _read(self, n):
        while len(self.buf) < n:
            try:
                chunk = self.sock.recv(65536)
            except socket.timeout:
                # idle: probe the core once with a websocket ping, give up if it stays silent
                if self.pinged:
                    raise OSError("no data from Roon core for %ds (dead connection)" % (2 * IDLE_SEC))
                self.pinged = True
                self.send(b"alive?", 0x9)
                continue
            if not chunk:
                raise OSError("websocket closed")
            self.pinged = False
            self.buf += chunk
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def send(self, data, opcode=2):
        hdr = bytearray([0x80 | opcode])
        n = len(data)
        if n < 126:
            hdr.append(0x80 | n)
        elif n < 65536:
            hdr.append(0x80 | 126)
            hdr += struct.pack(">H", n)
        else:
            hdr.append(0x80 | 127)
            hdr += struct.pack(">Q", n)
        mask = os.urandom(4)
        hdr += mask
        masked = bytes(b ^ mask[i & 3] for i, b in enumerate(data))
        with self.lock:
            self.sock.sendall(bytes(hdr) + masked)

    def recv(self):
        """Returns one complete message (bytes); handles ping/close and fragmentation."""
        message = b""
        while True:
            b0, b1 = self._read(2)
            opcode = b0 & 0x0F
            n = b1 & 0x7F
            if n == 126:
                n = struct.unpack(">H", self._read(2))[0]
            elif n == 127:
                n = struct.unpack(">Q", self._read(8))[0]
            mask = self._read(4) if b1 & 0x80 else None
            payload = self._read(n)
            if mask:
                payload = bytes(b ^ mask[i & 3] for i, b in enumerate(payload))
            if opcode == 0x9:
                self.send(payload, 0xA)
                continue
            if opcode == 0xA:
                continue
            if opcode == 0x8:
                raise OSError("websocket close")
            message += payload
            if b0 & 0x80:
                return message

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass


class RoonClient:
    """Keeps a connection to one Roon Core and a live zone table.

    on_zones(changed_zone_ids) is called from the reader thread after every zone update.
    """
    def __init__(self, host, port, store_path, extension_id, display_name, log, on_zones=None):
        self.host, self.port = host, port
        self.store = KvStore(store_path)
        self.extension_id, self.display_name = extension_id, display_name
        self.log = log
        self.on_zones = on_zones
        self.ws = None
        self.req_id = 0
        self.pending = {}
        self.zones = {}
        self.connected = False
        self.lock = threading.Lock()

    def start(self):
        threading.Thread(target=self._run, daemon=True).start()

    # ---- MOO -----------------------------------------------------------
    def _send(self, verb, name, body, req_id):
        data = json.dumps(body, separators=(",", ":")).encode() if body is not None else b""
        head = "MOO/1 %s %s\nRequest-Id: %d\n" % (verb, name, req_id)
        if data:
            head += "Content-Length: %d\nContent-Type: application/json\n" % len(data)
        self.ws.send(head.encode() + b"\n" + data)

    def request(self, service_method, body=None, callback=None):
        with self.lock:
            self.req_id += 1
            rid = self.req_id
            if callback:
                self.pending[rid] = callback
        try:
            self._send("REQUEST", service_method, body, rid)
        except (OSError, AttributeError) as e:
            self.log("ROON", "send failed: %s" % e)
        return rid

    @staticmethod
    def _parse(msg):
        head, _, data = msg.partition(b"\n\n")
        lines = head.decode("utf-8", "replace").split("\n")
        first = lines[0].split(" ", 2)
        hdrs = {}
        for l in lines[1:]:
            if ":" in l:
                k, v = l.split(":", 1)
                hdrs[k.strip().lower()] = v.strip()
        body = None
        if data:
            try:
                body = json.loads(data.decode("utf-8"))
            except ValueError:
                body = None
        return first[1] if len(first) > 1 else "", first[2] if len(first) > 2 else "", hdrs, body

    # ---- main loop -----------------------------------------------------
    def _run(self):
        while True:
            try:
                self.ws = WebSocket(self.host, self.port)
                self.log("ROON", "connected to %s:%d" % (self.host, self.port))
                self.request(REGISTRY + "/info", None, self._on_info)
                while True:
                    self._dispatch(self.ws.recv())
            except OSError as e:
                self.log("ROON", "disconnected: %s" % e)
            self.connected = False
            if self.ws:
                self.ws.close()
            with self.lock:
                self.pending.clear()
            time.sleep(5)

    def _dispatch(self, msg):
        verb, name, hdrs, body = self._parse(msg)
        rid = int(hdrs.get("request-id", "0") or 0)
        if verb == "REQUEST":
            if name.startswith(PING):
                self._send("COMPLETE", "Success", None, rid)
            elif name.startswith(STATUS + "/subscribe_status"):
                self._send("CONTINUE", "Subscribed", {"message": "Crestron MMS bridge", "is_error": False}, rid)
            else:
                self._send("COMPLETE", "InvalidRequest", {"error": "unknown request"}, rid)
            return
        cb = self.pending.get(rid)
        if verb == "COMPLETE":
            self.pending.pop(rid, None)
        if cb:
            try:
                cb(name, body)
            except Exception as e:  # never let a handler kill the reader
                self.log("ROON", "handler error %s: %s" % (name, e))

    def _on_info(self, name, body):
        core_id = (body or {}).get("core_id")
        self.core_id = core_id
        token = self.store.get("token." + core_id) if core_id else None
        reg = {"extension_id": self.extension_id, "display_name": self.display_name,
               "display_version": "0.1", "publisher": "Crestron Home Roon driver", "email": "n/a",
               "required_services": [TRANSPORT, BROWSE], "optional_services": [],
               "provided_services": [PING, STATUS]}
        if token:
            reg["token"] = token
        self.log("ROON", "registering with %s %s%s" % ((body or {}).get("display_name"),
                 (body or {}).get("display_version"), "" if token else " (needs approval in Roon > Extensions)"))
        self.request(REGISTRY + "/register", reg, self._on_register)

    def _on_register(self, name, body):
        if name != "Registered":
            self.log("ROON", "register reply: %s" % name)
            return
        tok = (body or {}).get("token")
        if tok and self.core_id and self.store.get("token." + self.core_id) != tok:
            self.store.set("token." + self.core_id, tok)
        self.connected = True
        self.log("ROON", "registered")
        self.request(TRANSPORT + "/subscribe_zones", {"subscription_key": 1}, self._on_zones)

    def _on_zones(self, name, body):
        body = body or {}
        changed = set()
        if name == "Subscribed":
            self.zones = {z["zone_id"]: z for z in body.get("zones", [])}
            changed = set(self.zones)
        else:
            for z in body.get("zones_added", []) + body.get("zones_changed", []):
                self.zones[z["zone_id"]] = z
                changed.add(z["zone_id"])
            for zid in body.get("zones_removed", []):
                self.zones.pop(zid, None)
                changed.add(zid)
            for s in body.get("zones_seek_changed", []):
                z = self.zones.get(s.get("zone_id"))
                if z is not None and z.get("now_playing") is not None:
                    z["now_playing"]["seek_position"] = s.get("seek_position")
                    changed.add(z["zone_id"])
        if changed and self.on_zones:
            self.on_zones(changed)

    def request_sync(self, service_method, body=None, timeout=10.0):
        """Blocking request; returns (name, body) or (None, None) on timeout."""
        ev = threading.Event()
        box = {}

        def cb(name, b):
            box["r"] = (name, b)
            ev.set()
        self.request(service_method, body, cb)
        if not ev.wait(timeout):
            return None, None
        return box["r"]

    def browse(self, **body):
        body.setdefault("hierarchy", "browse")
        return self.request_sync(BROWSE + "/browse", body)

    def load(self, **body):
        body.setdefault("hierarchy", "browse")
        return self.request_sync(BROWSE + "/load", body)

    # ---- helpers -------------------------------------------------------
    def zone_for_output(self, output_id):
        for z in self.zones.values():
            for o in z.get("outputs", []):
                if o.get("output_id") == output_id:
                    return z
        return None

    def outputs(self):
        out = []
        for z in self.zones.values():
            for o in z.get("outputs", []):
                out.append((o.get("output_id"), o.get("display_name"), z.get("display_name")))
        return out

    def control(self, target, control):
        self.request(TRANSPORT + "/control", {"zone_or_output_id": target, "control": control})

    def seek(self, target, seconds):
        self.request(TRANSPORT + "/seek", {"zone_or_output_id": target, "how": "absolute", "seconds": int(seconds)})

    def settings(self, target, **kw):
        body = {"zone_or_output_id": target}
        body.update(kw)
        self.request(TRANSPORT + "/change_settings", body)

    def image_url(self, image_key, size=500):
        if not image_key:
            return ""
        return "http://%s:%d/api/image/%s?scale=fit&width=%d&height=%d&format=image/jpeg" % (
            self.host, self.port, image_key, size, size)
