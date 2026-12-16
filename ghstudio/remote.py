"""Phones and tablets: a small web page, served by GH Studio on the church Wi-Fi, to watch and control it.

Off until it's switched on in Setup. A 6-digit PIN (shown in Setup) lets a phone in; the phone then gets a
random sign-in token that it sends with every request. Nothing leaves the local network: the page is
served from this computer and only answers addresses on the same network.

The web server runs on its own threads. Everything that touches GH Studio (the mixer, the transport, the
session) happens on the Qt main thread: commands are queued to it, and the state the phones read is a
snapshot the main thread refreshes a few times a second.
"""
from __future__ import annotations

import hmac
import ipaddress
import json
import secrets
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from PySide6.QtCore import QObject, QSettings, Signal, Qt, QTimer
from PySide6.QtWidgets import QCheckBox, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QFrame, QWidget

from . import __version__
from . import cqcontrol as cq
from . import theme
from .remote_page import PAGE

PORTS = range(8080, 8091)
MIXES = list(cq.MIXES)                 # Main LR, Out 1-6, FX 1-4: the outputs a phone can send to and control
MIX_COLORS = {"Main LR": "#e6edf3", "Out 1": "#6cb6ff", "Out 2": "#6cb6ff", "Out 3": "#39c5bb",
              "Out 4": "#39c5bb", "Out 5": "#b083f0", "Out 6": "#b083f0", "FX 1": "#57ab5a",
              "FX 2": "#57ab5a", "FX 3": "#57ab5a", "FX 4": "#57ab5a"}
N_BUTTONS = 3
INPUTS = list(cq.SOURCES)              # inputs 1-16, ST 1, ST 2, USB, BT and FX returns 1-4
SRC = {s.key: s for s in INPUTS}
MAX_BODY = 8192
TOKEN_LIFE = 7 * 24 * 3600          # a phone stays signed in for a week unless locked or the PIN changes
IP_FAILS, IP_LOCK = 5, 300           # 5 wrong PINs from one phone: that phone waits 5 minutes
ALL_FAILS, ALL_WINDOW = 20, 600      # 20 wrong PINs in 10 minutes from anywhere: everyone waits 5 minutes
ACTIVE = 15                          # a phone that asked in the last 15 s counts as connected


def new_pin() -> str:
    return f"{secrets.randbelow(1_000_000):06d}"


def lan_address() -> str:
    """This computer's address on the local network (the one phones should open)."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.connect(("10.255.255.255", 1))       # no packet is sent; this just picks the network card
            ip = s.getsockname()[0]
        finally:
            s.close()
        if ip and not ip.startswith("127."):
            return ip
    except OSError:
        pass
    try:
        for ip in socket.gethostbyname_ex(socket.gethostname())[2]:
            if not ip.startswith("127."):
                return ip
    except OSError:
        pass
    return "127.0.0.1"


def _host_ok(host: str) -> bool:
    """Only answer requests addressed to an IP address or this computer's own name. This stops a web page
    on the internet from reaching GH Studio through a phone's browser with a look-alike name."""
    host = (host or "").strip().lower()
    if not host:
        return False
    if host.startswith("["):                        # [ipv6]:port
        host = host[1:].split("]")[0]
    elif host.count(":") == 1:
        host = host.split(":")[0]
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        pass
    names = {"localhost"}
    try:
        n = socket.gethostname().lower()
        names |= {n, n + ".local", n + ".lan", n + ".home"}
    except OSError:
        pass
    return host in names


def _local_client(ip: str) -> bool:
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return False
    if a.version == 6 and a.ipv4_mapped:
        a = a.ipv4_mapped
    shared = a.version == 4 and a in ipaddress.ip_network("100.64.0.0/10")     # some routers use these
    return a.is_private or a.is_loopback or a.is_link_local or shared


class _Auth:
    """The PIN, the signed-in phones and the wrong-PIN lockouts. Used from the server threads."""

    def __init__(self, pin: str):
        self.lock = threading.Lock()
        self.pin = pin
        self.tokens: dict[str, dict] = {}
        self.fails: dict[str, list] = {}         # ip -> [count, locked_until]
        self.all_fails: list[float] = []
        self.all_locked_until = 0.0

    def set_pin(self, pin: str):
        with self.lock:
            self.pin = pin
            self.tokens.clear()

    def sign_out_all(self):
        with self.lock:
            self.tokens.clear()

    def login(self, ip: str, pin: str) -> tuple[str | None, str]:
        now = time.monotonic()
        with self.lock:
            if now < self.all_locked_until:
                return None, "Too many wrong PINs. Wait a few minutes and try again."
            f = self.fails.get(ip)
            if f and now < f[1]:
                return None, "Too many wrong PINs from this phone. Wait 5 minutes and try again."
            if isinstance(pin, str) and len(pin) == 6 and pin.isdigit() and hmac.compare_digest(pin, self.pin):
                self.fails.pop(ip, None)
                tok = secrets.token_urlsafe(24)
                self.tokens[tok] = {"ip": ip, "seen": now, "made": now}
                if len(self.tokens) > 30:            # keep the newest 30
                    for old in sorted(self.tokens, key=lambda t: self.tokens[t]["seen"])[:-30]:
                        del self.tokens[old]
                return tok, ""
            f = self.fails.setdefault(ip, [0, 0.0])
            f[0] += 1
            if f[0] >= IP_FAILS:
                f[0], f[1] = 0, now + IP_LOCK
            self.all_fails = [t for t in self.all_fails if now - t < ALL_WINDOW] + [now]
            if len(self.all_fails) >= ALL_FAILS:
                self.all_fails = []
                self.all_locked_until = now + IP_LOCK
            return None, "That PIN didn't work."

    def check(self, tok: str | None) -> bool:
        if not tok:
            return False
        now = time.monotonic()
        with self.lock:
            for t, info in list(self.tokens.items()):
                if now - info["made"] > TOKEN_LIFE:
                    del self.tokens[t]
            for t, info in self.tokens.items():
                if hmac.compare_digest(t, tok):
                    info["seen"] = now
                    return True
        return False

    def logout(self, tok: str | None):
        with self.lock:
            for t in list(self.tokens):
                if tok and hmac.compare_digest(t, tok):
                    del self.tokens[t]

    def active(self) -> int:
        now = time.monotonic()
        with self.lock:
            return sum(1 for i in self.tokens.values() if now - i["seen"] < ACTIVE)


class _Handler(BaseHTTPRequestHandler):
    server_version = "GHStudio"
    sys_version = ""
    protocol_version = "HTTP/1.1"
    timeout = 20

    def log_message(self, *a):          # keep the console quiet
        pass

    def _send(self, code: int, body: bytes, ctype: str = "application/json", extra=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, code: int, obj):
        self._send(code, json.dumps(obj, separators=(",", ":")).encode())

    def _allowed(self) -> bool:
        if not _local_client(self.client_address[0]) or not _host_ok(self.headers.get("Host", "")):
            self._json(403, {"error": "Not allowed."})
            return False
        return True

    def _body(self):
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = -1
        if n < 0 or n > MAX_BODY:
            self._json(413, {"error": "Too large."})
            return None
        raw = self.rfile.read(n) if n else b""
        try:
            data = json.loads(raw or b"{}")
        except (ValueError, UnicodeDecodeError):
            self._json(400, {"error": "Bad request."})
            return None
        if not isinstance(data, dict):
            self._json(400, {"error": "Bad request."})
            return None
        return data

    def do_GET(self):
        if not self._allowed():
            return
        srv: RemoteServer = self.server.owner
        path = self.path.split("?")[0]
        if path in ("/", "/index.html"):
            csp = ("default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
                   "connect-src 'self'; img-src 'self' data:; base-uri 'none'; form-action 'none'; "
                   "frame-ancestors 'none'")
            self._send(200, PAGE.encode("utf-8"), "text/html; charset=utf-8", {"Content-Security-Policy": csp})
        elif path == "/api/state":
            if not srv.auth.check(self.headers.get("X-GH-Token")):
                self._json(401, {"error": "Sign in."})
                return
            srv.touch()
            self._send(200, srv.snapshot)
        else:
            self._json(404, {"error": "Not found."})

    do_HEAD = do_GET

    def do_POST(self):
        if not self._allowed():
            return
        srv: RemoteServer = self.server.owner
        path = self.path.split("?")[0]
        if (self.headers.get("Content-Type") or "").split(";")[0].strip() != "application/json":
            self._json(415, {"error": "Bad request."})
            return
        data = self._body()
        if data is None:
            return
        if path == "/api/login":
            tok, err = srv.auth.login(self.client_address[0], data.get("pin"))
            if tok:
                srv.run_on_main({"action": "refresh"}, wait=False)
                self._json(200, {"token": tok})
            else:
                self._json(403, {"error": err})
            return
        tok = self.headers.get("X-GH-Token")
        if not srv.auth.check(tok):
            self._json(401, {"error": "Sign in."})
            return
        if path == "/api/logout":
            srv.auth.logout(tok)
            self._json(200, {"ok": True})
        elif path == "/api/cmd":
            self._json(200, srv.run_on_main(data))
        else:
            self._json(404, {"error": "Not found."})

    def do_OPTIONS(self):                 # no cross-site requests
        self._json(405, {"error": "Not allowed."})


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False
    request_queue_size = 32


class RemoteServer(QObject):
    """Serves the phone page and carries out what the phones ask, on the main thread."""
    _queued = Signal(object)
    changed = Signal()                     # started, stopped, PIN changed

    def __init__(self, app, parent=None):
        super().__init__(parent)
        self.app = app                     # the MainWindow
        self.qs = QSettings("Greater Heights", "GH Studio")
        pin = str(self.qs.value("remote/pin", "") or "")
        if not (len(pin) == 6 and pin.isdigit()):
            pin = new_pin()
            self.qs.setValue("remote/pin", pin)
        self.auth = _Auth(pin)
        self.httpd: _Server | None = None
        self.thread: threading.Thread | None = None
        self.port = 0
        self.address = ""
        self.error = ""
        self.snapshot = b"{}"
        self._last_ask = 0.0
        self._btn_muted: dict[int, list[str]] = {}       # which inputs a mute button turned off
        self._track_lv: list[float] = []
        self._in_lv: list[float] = []
        self._queued.connect(self._do, Qt.QueuedConnection)

    # -------------------------------------------------------------- on / off
    @property
    def running(self) -> bool:
        return self.httpd is not None

    @property
    def pin(self) -> str:
        return self.auth.pin

    def url(self) -> str:
        return f"http://{self.address}:{self.port}" if self.running else ""

    def start(self) -> bool:
        if self.running:
            return True
        self.error = ""
        last = None
        for port in PORTS:
            try:
                self.httpd = _Server(("0.0.0.0", port), _Handler)
                self.port = port
                break
            except OSError as e:
                last = e
        if self.httpd is None:
            self.error = f"Couldn't start: {last}"
            self.changed.emit()
            return False
        self.httpd.owner = self
        self.address = lan_address()
        self.thread = threading.Thread(target=self.httpd.serve_forever, kwargs={"poll_interval": 0.3},
                                       daemon=True, name="GH Studio phones")
        self.thread.start()
        self.refresh_snapshot()
        self.changed.emit()
        return True

    def stop(self):
        if self.httpd is not None:
            h = self.httpd
            self.httpd = None
            threading.Thread(target=lambda: (h.shutdown(), h.server_close()), daemon=True).start()
        self.auth.sign_out_all()
        self.changed.emit()

    def change_pin(self):
        pin = new_pin()
        self.qs.setValue("remote/pin", pin)
        self.auth.set_pin(pin)              # signs every phone out
        self.changed.emit()

    def touch(self):
        self._last_ask = time.monotonic()

    def connected_count(self) -> int:
        return self.auth.active() if self.running else 0

    # -------------------------------------------------------------- commands (server thread -> main thread)
    def run_on_main(self, cmd: dict, wait: bool = True) -> dict:
        box = {"done": threading.Event(), "result": {"ok": True}}
        self._queued.emit((cmd, box))
        if wait and not box["done"].wait(4.0):
            return {"ok": True, "message": "Sent. GH Studio is busy on the laptop."}
        return box["result"]

    def _do(self, item):
        cmd, box = item
        try:
            box["result"] = self.handle(cmd)
        except Exception as e:                 # never let a phone break the app
            box["result"] = {"ok": False, "message": f"That didn't work: {e}"}
        finally:
            box["done"].set()
        self.refresh_snapshot()

    def handle(self, cmd: dict) -> dict:
        """Carry out one command from a phone. Runs on the main thread."""
        from .engine import STOPPED, PLAYING, RECORDING
        app, eng = self.app, self.app.engine
        a = cmd.get("action")
        live = app.live
        if a == "refresh":
            self._request_mixer()
            return {"ok": True}
        if a == "play":
            if eng.state == RECORDING:
                return {"ok": False, "message": "GH Studio is recording. Stop the recording first."}
            if eng.state == STOPPED and not eng.ready:
                return {"ok": False, "message": "The audio isn't running on the laptop. Check the USB cable."}
            app.toggle_play()
            return {"ok": True}
        if a == "stop":
            app.stop()
            return {"ok": True}
        if a == "start":
            if eng.state == RECORDING:
                return {"ok": False, "message": "Can't move while recording."}
            app.go_start()
            return {"ok": True}
        if a == "record":
            if eng.state == RECORDING:
                return {"ok": True}
            s = app.session
            if s is None:
                return {"ok": False, "message": "No session is open on the laptop."}
            if not eng.ready:
                return {"ok": False, "message": "The audio isn't running on the laptop. Check the USB cable."}
            if not any(t.armed for t in s.tracks):
                return {"ok": False, "message": "No tracks have R (record) turned on. Turn it on on the laptop."}
            if s.samplerate != eng.samplerate and s.length > 0:
                return {"ok": False, "message": "This session uses another sample rate. Start a new session on "
                                                "the laptop to record."}
            if eng.state == PLAYING:
                eng.stop()
            app.toggle_record()
            if eng.state != RECORDING:
                return {"ok": False, "message": "Recording didn't start. Check the laptop."}
            return {"ok": True}

        # ---- mixer
        if a in ("fader", "mute", "mutebtn"):
            if not live.conn.connected:
                return {"ok": False, "message": "GH Studio isn't connected to the CQ."}
        if a == "fader":
            mix = cmd.get("mix", "Main LR")
            if mix not in MIXES:
                return {"ok": False, "message": "Unknown output."}
            param = self._param(cmd.get("ch"), mix, mute=False)
            if param is None:
                return {"ok": False, "message": "Unknown fader."}
            db = cmd.get("db")
            if db is not None:
                try:
                    db = max(cq.MIN_DB, min(cq.MAX_DB, float(db)))
                except (TypeError, ValueError):
                    return {"ok": False, "message": "Bad level."}
            live.send(param, cq.db_to_value(db))
            return {"ok": True}
        if a == "mute":
            mix = cmd.get("mix", "Main LR")
            if mix not in MIXES:
                return {"ok": False, "message": "Unknown output."}
            param = self._param(cmd.get("ch"), mix, mute=True)
            if param is None:
                return {"ok": False, "message": "Unknown mute."}
            live.send(param, cq.mute_value(bool(cmd.get("on"))))
            return {"ok": True}
        if a == "mutebtn":
            n = self._btn_n(cmd)
            if n is None:
                return {"ok": False, "message": "Unknown button."}
            keys = self.button(n)["inputs"]
            if not keys:
                return {"ok": False, "message": "Choose the inputs for this button first (Edit)."}
            if self._button_on(n):
                for k in self._btn_muted.pop(n, None) or keys:
                    live.send(cq.mute_param(SRC[k]), cq.mute_value(False))
            else:
                was_on = [k for k in keys if not self._muted(k)]
                self._btn_muted[n] = was_on
                for k in was_on:
                    live.send(cq.mute_param(SRC[k]), cq.mute_value(True))
            return {"ok": True}
        if a == "mutebtn_set":
            n = self._btn_n(cmd)
            if n is None:
                return {"ok": False, "message": "Unknown button."}
            name = str(cmd.get("name") or "").strip()[:16]
            ins = cmd.get("inputs") or []
            if not isinstance(ins, list):
                return {"ok": False, "message": "Bad inputs."}
            ins = [k for k in SRC if k in ins]
            self.qs.setValue(f"remote/buttons/{n}/name", name)
            self.qs.setValue(f"remote/buttons/{n}/inputs", ",".join(ins))
            self._btn_muted.pop(n, None)
            return {"ok": True}
        if a == "output_name":
            mix = cmd.get("mix")
            if mix not in MIXES:
                return {"ok": False, "message": "Unknown output."}
            self.qs.setValue(f"remote/outputs/{mix}", str(cmd.get("name") or "").strip()[:16])
            return {"ok": True}
        return {"ok": False, "message": "Unknown command."}

    # -------------------------------------------------------------- helpers
    @staticmethod
    def _btn_n(cmd):
        n = cmd.get("n")
        return n if isinstance(n, int) and 1 <= n <= N_BUTTONS else None

    @staticmethod
    def _param(ch, mix, mute):
        """ch is "master" (the output's own fader or mute) or an input's key such as "ip3" or "st1"."""
        if ch == "master":
            return cq.master_mute_param(mix) if mute else cq.master_level_param(mix)
        src = SRC.get(ch) if isinstance(ch, str) else None
        if src is None:
            return None
        return cq.mute_param(src) if mute else cq.level_param(src, mix)

    def _muted(self, k) -> bool:
        return bool(self.app.live.conn.values.get(cq.mute_param(SRC[k]), 0))

    def button(self, n) -> dict:
        raw = str(self.qs.value(f"remote/buttons/{n}/inputs", "") or "")
        got = {x.strip() for x in raw.split(",")}
        ins = [k for k in SRC if k in got]
        return {"n": n, "name": str(self.qs.value(f"remote/buttons/{n}/name", "") or ""), "inputs": ins}

    def _button_on(self, n) -> bool:
        ins = self.button(n)["inputs"]
        return bool(ins) and all(self._muted(k) for k in ins)

    def output_name(self, mix) -> str:
        return str(self.qs.value(f"remote/outputs/{mix}", "") or "")

    def _remote_params(self):
        ps = []
        for mix in MIXES:
            ps.append(cq.master_level_param(mix))
            mm = cq.master_mute_param(mix)
            if mm is not None:
                ps.append(mm)
            for src in INPUTS:
                p = cq.level_param(src, mix)
                if p is not None:
                    ps.append(p)
        ps += [cq.mute_param(src) for src in INPUTS]
        return sorted(set(ps))

    def _request_mixer(self):
        if self.app.live.conn.connected:
            self.app.live.request_all()      # covers every output, and keeps them in sync

    # -------------------------------------------------------------- state the phones read
    def feed_levels(self, ins, trs):
        """Called every tick with the meters; keeps the loudest since the last snapshot."""
        if not self.running:
            return
        ins = [float(x) for x in ins[:16]]
        if len(self._in_lv) != len(ins):
            self._in_lv = ins
        else:
            self._in_lv = [max(a, b) for a, b in zip(self._in_lv, ins)]
        trs = [float(x) for x in trs]
        if len(self._track_lv) != len(trs):
            self._track_lv = trs
        else:
            self._track_lv = [max(a, b) for a, b in zip(self._track_lv, trs)]

    def wanted(self) -> bool:
        return self.running and time.monotonic() - self._last_ask < 5

    def refresh_snapshot(self):
        """Build the JSON the phones read. Main thread."""
        if not self.running:
            return
        from .engine import STOPPED, PLAYING, RECORDING
        from .widgets import fmt_time
        app, eng, live = self.app, self.app.engine, self.app.live
        s = app.session
        sr = eng.samplerate or 48000
        vals = live.conn.values
        connected = bool(live.conn.connected)
        cq_audio = eng.ready and eng.device is not None and not eng.device.is_demo
        ins = self._in_lv
        self._in_lv = []
        trs = self._track_lv
        self._track_lv = []

        def db(param):
            v = vals.get(param)
            if v is None:
                return None
            d = cq.value_to_db(v)
            return None if d is None else round(d, 1)

        state = {RECORDING: "recording", PLAYING: "playing"}.get(eng.state, "stopped")
        tracks = []
        armed = 0
        if s is not None:
            for i, t in enumerate(s.tracks):
                armed += bool(t.armed)
                if eng.state != STOPPED and not (eng.state == RECORDING and t.armed):
                    lv = trs[i] if i < len(trs) else 0.0
                else:
                    lv = ins[t.input_channel] if t.input_channel < len(ins) else 0.0
                col = live.track_color(t.input_channel) or "#7cc8ef"
                tracks.append({"name": t.name, "color": col, "armed": bool(t.armed), "level": round(lv, 4)})
        inputs = []
        for i, src in enumerate(INPUTS):
            st = live.strips.get(src.key)
            inputs.append({"key": src.key, "badge": str(i + 1) if i < 16 else src.label,
                           "name": st.label() if st else src.label, "color": st.color() if st else "#7cc8ef",
                           "mute": bool(vals.get(cq.mute_param(src), 0)),
                           "level": round(ins[i], 4) if cq_audio and i < 16 and i < len(ins) else None})
        mixes = []
        for mix in MIXES:
            mm = cq.master_mute_param(mix)
            levels = []
            for src in INPUTS:
                p = cq.level_param(src, mix)
                levels.append(False if p is None else db(p))      # False: this input can't feed this output
            mixes.append({"key": mix, "name": self.output_name(mix), "color": MIX_COLORS[mix],
                          "db": db(cq.master_level_param(mix)), "has_mute": mm is not None,
                          "mute": bool(vals.get(mm, 0)) if mm else False, "levels": levels})
        buttons = []
        for n in range(1, N_BUTTONS + 1):
            b = self.button(n)
            b["on"] = connected and self._button_on(n)
            buttons.append(b)
        if eng.state == RECORDING:
            info = f"Recording {armed} tracks"
        elif not eng.ready:
            info = "Audio isn't running on the laptop"
        elif s is None:
            info = "No session open"
        else:
            info = f"{armed} tracks armed · ready to record"
        try:
            host = socket.gethostname()
        except OSError:
            host = "GH Studio"
        snap = {"version": __version__, "host": host, "session": s.name if s else "", "state": state,
                "time": fmt_time(eng.position, sr),
                "rec_time": fmt_time(eng.rec_frames, sr, ms=False) if eng.state == RECORDING else "",
                "info": info, "ready": bool(eng.ready), "armed": armed, "tracks": tracks,
                "mixer": {"connected": connected, "inputs": inputs, "mixes": mixes},
                "buttons": buttons}
        self.snapshot = json.dumps(snap, separators=(",", ":")).encode()


class RemotePanel(QFrame):
    """The "Phones and tablets" card on the Setup page."""

    def __init__(self, server: RemoteServer, parent=None):
        super().__init__(parent)
        self.server = server
        self.setObjectName("card")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 12, 16, 14)
        lay.setSpacing(8)
        title = QLabel("PHONES AND TABLETS")
        title.setObjectName("section")
        lay.addWidget(title)
        self.switch = QCheckBox("Let phones and tablets on this Wi-Fi control GH Studio")
        self.switch.setStyleSheet(f"QCheckBox {{ color:{theme.TEXT}; font-weight:600; }}")
        self.switch.toggled.connect(self._toggled)
        lay.addWidget(self.switch)

        self.details = QWidget()
        dl = QHBoxLayout(self.details)
        dl.setContentsMargins(0, 4, 0, 4)
        dl.setSpacing(18)

        def well(label):
            box = QVBoxLayout()
            box.setSpacing(3)
            cap = QLabel(label)
            cap.setStyleSheet(f"color:{theme.MUTED}; font-size:10px; font-weight:700; letter-spacing:1px;")
            val = QLabel()
            val.setTextInteractionFlags(Qt.TextSelectableByMouse)
            val.setStyleSheet(f"background:{theme.INSET}; border:1px solid {theme.BORDER_2}; border-radius:6px;"
                              f" padding:6px 12px; color:#7ee787; font-family:{theme.MONO}; font-size:17px;")
            box.addWidget(cap)
            box.addWidget(val)
            dl.addLayout(box)
            return val

        self.addr = well("OPEN THIS ON THE PHONE")
        self.pin = well("PIN")
        col = QVBoxLayout()
        col.addStretch(1)
        self.new_pin = QPushButton("New PIN")
        self.new_pin.setToolTip("Make a new PIN. Every phone that's signed in has to type the new one.")
        self.new_pin.clicked.connect(self.server.change_pin)
        col.addWidget(self.new_pin)
        dl.addLayout(col)
        dl.addStretch(1)
        lay.addWidget(self.details)
        self.status = QLabel()
        self.status.setStyleSheet(f"color:{theme.MUTED};")
        lay.addWidget(self.status)
        hint = QLabel("The phone must be on the same Wi-Fi as this laptop. The first time, Windows may ask whether "
                      "GH Studio can use the network: allow it on private networks (and set the church Wi-Fi to "
                      "Private in Windows if phones can't connect). Anyone with the PIN can change the live sound, "
                      "so share it only with your team. New PIN signs every phone out.")
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        lay.addWidget(hint)

        self.server.changed.connect(self.refresh)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._count)
        self.timer.start(2000)
        on = self.server.qs.value("remote/enabled", False) in (True, "true", "1", 1)
        self.switch.setChecked(on)
        self.refresh()

    def _toggled(self, on):
        self.server.qs.setValue("remote/enabled", bool(on))
        if on:
            self.server.start()
        else:
            self.server.stop()

    def refresh(self):
        srv = self.server
        on = srv.running
        self.details.setVisible(on)
        if on:
            self.addr.setText(srv.url())
            self.pin.setText(f"{srv.pin[:3]} {srv.pin[3:]}")
        elif srv.error:
            self.status.setText(srv.error)
        self._count()

    def _count(self):
        srv = self.server
        if not srv.running:
            if not srv.error:
                self.status.setText("Off. Turn it on to use GH Studio from a phone or tablet.")
            return
        n = srv.connected_count()
        self.status.setText("No phones connected yet." if n == 0 else
                            f"{n} phone{'s' if n != 1 else ''} or tablet{'s' if n != 1 else ''} connected.")
