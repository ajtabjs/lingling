"""Lane backends.

A lane is either a local IPv6 address owned by the tunnel, or an upstream
SOCKS5 relay. The relay form exists for hosts where no tunnel can be built:
the lane label carries a per-lane token, and Tor turns that token into its
own circuit, so every label is a different exit address.
"""

import socket
import struct
import subprocess
import time
from pathlib import Path

from . import settings
from .pool import Pool

ROUTES = {}
STARTED = {}
DEAD = {}


def _split(value):
    return [item.strip() for item in value.split(",") if item.strip()]


class LanePool:
    def __init__(self, prefix, upstreams=None):
        if upstreams is None:
            upstreams = _split(settings.LANE_UPSTREAM)

        self.upstreams = []
        self.native = []

        for index, row in enumerate(upstreams):
            tag = "u" + str(index + 1)
            self.upstreams.append((tag, row))
            for step in range(1, settings.LANE_COUNT + 1):
                label = tag + "#" + str(step)
                ROUTES[label] = (row, label)

        if not self.upstreams:
            self.native = Pool(prefix).lanes
            for lane in self.native:
                ROUTES[lane] = (None, lane)

    @property
    def lanes(self):
        if not self.upstreams:
            return list(self.native)
        return list(ROUTES)


def upstream_for(lane):
    row = ROUTES.get(lane)
    if row is None:
        return None
    return row[0]


def ensure(upstreams=None):
    """Start a local relay when the configured one is not listening yet."""
    rows = _split(settings.LANE_UPSTREAM) if upstreams is None else upstreams

    for row in rows:
        host, port = _address(row)
        if host not in ("127.0.0.1", "localhost", "::1"):
            continue
        if not port or _open(host, port):
            continue
        if port != settings.TOR_PORT or not settings.TOR:
            continue
        if STARTED.get("tor"):
            return

        STARTED["tor"] = True
        folder = Path(settings.TOR_DATA)
        folder.mkdir(parents=True, exist_ok=True)
        args = [
            settings.TOR,
            "--SocksPort", host + ":" + str(port),
            "--DataDirectory", str(folder),
            "--Log", "notice file " + str(folder / "tor.log"),
            "--MaxCircuitDirtiness", str(int(settings.TOR_DIRTY)),
        ]

        try:
            subprocess.Popen(
                args,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
        except OSError:
            STARTED["tor"] = False
            return

        deadline = time.time() + settings.TOR_READY

        while time.time() < deadline:
            if _open(host, port):
                return
            time.sleep(settings.TUNNEL_POLL)


def _open(host, port):
    try:
        with socket.create_connection((host, port), timeout=2):
            return True
    except OSError:
        return False


def _address(row):
    body = row.split("://", 1)[-1]
    body = body.split("@", 1)[-1].split("/", 1)[0]
    host, _, port = body.rpartition(":")

    if not host:
        return body, 0

    return host.strip("[]"), int(port) if port.isdigit() else 0


def note(lane, sock):
    if upstream_for(lane):
        return "relay"
    return "ipv6" if sock.family == socket.AF_INET6 else "ipv4"


def connect(lane, host, port):
    row = upstream_for(lane)

    if row:
        return _relay(row, lane, host, port)

    return _native(lane, host, port)


def _relay(row, token, host, port):
    upstream, upstream_port = _address(row)

    if not upstream_port:
        raise OSError("lane relay needs host:port: " + row)

    sock = socket.create_connection(
        (upstream, upstream_port), timeout=settings.LANE_TIMEOUT
    )
    sock.settimeout(settings.LANE_TIMEOUT)

    try:
        _greet(sock, token)
        name = host.encode("idna") if host.isascii() else host.encode()

        if len(name) > 255:
            raise OSError("host too long")

        sock.sendall(
            b"\x05\x01\x00\x03" + bytes([len(name)]) + name
            + struct.pack(">H", port)
        )
        head = _read(sock, 4)

        if head[1]:
            raise OSError("relay refused: " + str(head[1]))

        width = {1: 4, 4: 16}.get(head[3])
        if width:
            _read(sock, width + 2)
        else:
            _read(sock, _read(sock, 1)[0] + 2)
    except Exception:
        sock.close()
        raise

    sock.settimeout(None)
    return sock


def _greet(sock, token):
    sock.sendall(b"\x05\x01\x02")
    head = _read(sock, 2)

    if head[1] == 0:
        return
    if head[1] != 2:
        raise OSError("relay rejected the methods")

    user = token.encode()[:255]
    secret = settings.LANE_SECRET.encode()[:255]
    sock.sendall(
        b"\x01" + bytes([len(user)]) + user + bytes([len(secret)]) + secret
    )

    if _read(sock, 2)[1]:
        raise OSError("relay rejected the lane token")


def _read(sock, size):
    data = b""

    while len(data) < size:
        part = sock.recv(size - len(data))
        if not part:
            raise OSError("relay closed the handshake")
        data += part

    return data


def _native(lane, host, port):
    infos = socket.getaddrinfo(host, port, socket.AF_UNSPEC, socket.SOCK_STREAM)
    fault = None
    mode = settings.LANE_BIND

    if mode != "off" and DEAD.get(lane):
        # A lane that already failed to pass traffic on this host is not
        # worth another timeout; fall back to the default source.
        mode = "off"

    for family, kind, proto, _, addr in infos:
        if family != socket.AF_INET6:
            continue

        sock = socket.socket(family, kind, proto)

        try:
            if mode == "freebind":
                sock.setsockopt(socket.IPPROTO_IPV6, settings.IPV6_FREEBIND, 1)
                sock.bind((lane, 0))
            elif mode == "strict":
                sock.bind((lane, 0))

            sock.settimeout(settings.LANE_PROBE)
            sock.connect(addr)
            sock.settimeout(None)
            return sock
        except OSError as exc:
            fault = exc
            sock.close()

    if fault:
        if mode != "off" and lane not in DEAD:
            DEAD[lane] = True
            return _native(lane, host, port)

        raise fault

    raise OSError("no ipv6 address")
