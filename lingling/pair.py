"""Pairing links for another device."""

import json
import os
import shutil
import subprocess
import sys
import time
import uuid
from pathlib import Path
from urllib.parse import urlsplit

from . import data_dir, lock, qr, settings

LOOPBACK = ("localhost", "127.0.0.1", "::1", "[::1]")

HELP = f"""print a one-time link for another device

    {settings.APP} pair                link to the chat in the running window
    {settings.APP} pair --tailscale    serve the window's port on your tailnet
    {settings.APP} pair --url URL      use URL instead of the loopback address
    {settings.APP} pair --qr           print a QR code for the link
    {settings.APP} pair --no-qr        print only the link

the {settings.APP} window creates the link on request. it opens once, expires
after a few minutes, and shows the same session the window has open. the link
works in a browser or the OpenCode app, but the server listens on this machine
only. --tailscale puts Tailscale Serve in front of the port and prints the
https link for your tailnet; --url does the same for a tunnel or proxy you run
yourself. a QR code goes under the link on a terminal, so the OpenCode app can
scan it; --no-qr leaves it out.
"""


def _reply(folder):
    try:
        with open(Path(folder) / settings.PAIR_RESULT, encoding="utf-8") as file:
            item = json.load(file)
    except (OSError, ValueError):
        return None

    return item if isinstance(item, dict) else None


def _ask(folder, ident):
    path = Path(folder) / settings.PAIR_NAME
    tmp = str(path) + settings.TMP_SUFFIX

    with open(tmp, "w", encoding="utf-8") as file:
        json.dump({"id": ident, "time": time.time()}, file)

    os.replace(tmp, path)


def _clear(folder):
    for name in (settings.PAIR_NAME, settings.PAIR_RESULT):
        try:
            (Path(folder) / name).unlink()
        except OSError:
            pass


def _state(folder):
    try:
        item = json.loads(
            (Path(folder) / settings.PAIR_SERVE).read_text(encoding="utf-8")
        )
    except (OSError, ValueError):
        return {}

    return item if isinstance(item, dict) else {}


def _save(folder, host, port):
    path = Path(folder) / settings.PAIR_SERVE
    tmp = str(path) + settings.TMP_SUFFIX

    try:
        with open(tmp, "w", encoding="utf-8") as file:
            json.dump({"host": str(host or ""), "port": int(port)}, file)
        os.replace(tmp, path)
    except OSError:
        pass


def _wait(folder, ident):
    end = time.monotonic() + settings.PAIR_WAIT

    while time.monotonic() < end:
        item = _reply(folder)

        if item is not None and str(item.get("id", "")) == ident:
            return item

        time.sleep(settings.PAIR_POLL)

    return None


def _base(text):
    text = str(text or "").strip().rstrip("/")

    if not text:
        return ""

    if "://" not in text:
        text = "http://" + text

    return text.rstrip("/")


def _links(item, base):
    code = str(item.get("code", "")).strip()

    if not code:
        return []

    if base:
        return [base.rstrip("/") + "/auth/connect/" + code]

    urls = [str(url).rstrip("/") for url in item.get("urls") or [] if url]

    return [url + "/auth/connect/" + code for url in urls]


def _port(item):
    for url in item.get("urls") or []:
        try:
            port = urlsplit(str(url)).port
        except ValueError:
            continue

        if port:
            return port

    return 0


def _loopback(links):
    if not links:
        return False

    for link in links:
        try:
            host = urlsplit(link).hostname or ""
        except ValueError:
            return False

        if host not in LOOPBACK:
            return False

    return True


def _minutes(item):
    try:
        seconds = float(item.get("expires_in", 0))
    except (TypeError, ValueError):
        return 0

    if seconds <= 0:
        return 0

    return max(1, int(round(seconds / settings.SECONDS_MINUTE)))


def _sudo():
    if os.name == "nt":
        return ""

    return shutil.which(settings.SUDO) or ""


def _prime(sudo):
    # then Serve can start without asking again
    try:
        subprocess.run([sudo, "-v"], timeout=settings.TAILSCALE_WAIT)
    except (OSError, subprocess.SubprocessError):
        pass


def _try_serve(argv):
    try:
        proc = subprocess.Popen(
            argv,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
    except OSError as exc:
        return str(exc)

    try:
        out, err = proc.communicate(timeout=settings.TAILSCALE_SERVE)
    except subprocess.TimeoutExpired:
        # then Serve is waiting for the tailnet to turn it on
        proc.kill()
        out, err = proc.communicate()

        return (err or out or "").strip() or "tailscale serve did not finish"

    if proc.returncode == 0:
        return ""

    return (err or out or "").strip() or "tailscale serve failed"


def _served(port):
    binary = shutil.which(settings.TAILSCALE) or settings.TAILSCALE
    needle = "127.0.0.1:" + str(port)

    try:
        proc = subprocess.run(
            [binary, "serve", "status", "--json"],
            capture_output=True,
            text=True,
            timeout=settings.TAILSCALE_WAIT,
        )
    except (OSError, subprocess.SubprocessError):
        return False

    return needle in (proc.stdout or "")


def _serve(port):
    binary = shutil.which(settings.TAILSCALE)

    if not binary:
        raise RuntimeError(settings.TAILSCALE + " is not installed")

    target = "http://127.0.0.1:" + str(port)
    serve = [binary, "serve", "--bg", "--yes", target]
    error = _try_serve(serve)

    if not error and _served(port):
        return

    if "not enabled" in error.lower():
        raise RuntimeError(error)

    sudo = _sudo()

    if sudo:
        _prime(sudo)
        after = _try_serve([sudo, *serve])

        if not after and _served(port):
            return

        error = error or after

    raise RuntimeError(error or "tailscale serve did not take the port")


def _address():
    binary = shutil.which(settings.TAILSCALE) or settings.TAILSCALE

    try:
        proc = subprocess.run(
            [binary, "status", "--json"],
            capture_output=True,
            text=True,
            timeout=settings.TAILSCALE_WAIT,
        )
        data = json.loads(proc.stdout or "{}")
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise RuntimeError("could not read the tailscale address: " + str(exc))

    name = str((data.get("Self") or {}).get("DNSName") or "").strip().rstrip(".")

    if not name:
        raise RuntimeError("tailscale is not connected -- run: tailscale up")

    return "https://" + name


def _follow_port(folder):
    for _ in range(max(1, settings.PAIR_FOLLOW)):
        ident = uuid.uuid4().hex

        try:
            _ask(folder, ident)
        except OSError:
            return 0

        item = _wait(folder, ident)

        if item is not None:
            port = _port(item)

            if port:
                return port

    return 0


def follow(folder):
    # then a restart keeps the tailnet address on the window it serves
    data = _state(folder)

    try:
        old = int(data.get("port") or 0)
    except (TypeError, ValueError):
        return

    if not old or not _served(old):
        return

    if (Path(folder) / settings.PAIR_NAME).exists():
        return

    port = _follow_port(folder)

    if not port or port == old:
        return

    try:
        _serve(port)
    except RuntimeError:
        return

    _save(folder, str(data.get("host") or ""), port)


def _flags(args):
    url = ""
    tailscale = False
    code = None
    rest = list(args)

    while rest:
        head = rest.pop(0)

        if head in ("--url", "-u"):
            if not rest:
                return None

            url = _base(rest.pop(0))

            if not url:
                return None

            continue

        if head == "--tailscale":
            tailscale = True
            continue

        if head == "--qr":
            code = True
            continue

        if head == "--no-qr":
            code = False
            continue

        return None

    if url and tailscale:
        return None

    return url, tailscale, code


def command(args):
    if args and args[0] in ("--help", "-h"):
        print(HELP)
        return 0

    flags = _flags(args)

    if flags is None:
        print(
            settings.APP + ": could not read the options -- try: "
            + settings.APP + " pair --help"
        )
        return 1

    base, tailscale, code = flags
    folder = data_dir()
    other = lock.claim(folder)

    if not other:
        lock.release(folder)
        print(settings.APP + " is not running -- start it first: " + settings.APP)
        return 1

    if other < 0:
        print(settings.APP + ": could not check the running session -- try again")
        return 1

    ident = uuid.uuid4().hex

    _clear(folder)

    try:
        _ask(folder, ident)
    except OSError as exc:
        print(settings.APP + ": could not ask for a link: " + str(exc))
        return 1

    item = _wait(folder, ident)

    _clear(folder)

    if item is None:
        print(settings.APP + ": the OpenCode window did not answer -- try again")
        return 1

    error = str(item.get("error", "")).strip()

    if error:
        print(settings.APP + ": could not create a link: " + error)
        return 1

    port = _port(item)

    if tailscale:
        if not port:
            print(settings.APP + ": the OpenCode window returned no port")
            return 1

        try:
            _serve(port)
            base = _address()
            _save(folder, base, port)
        except RuntimeError as exc:
            print(settings.APP + ": could not serve the link: " + str(exc))
            return 1

    links = _links(item, base)

    if not links:
        print(settings.APP + ": the OpenCode window returned no link")
        return 1

    print(settings.APP + ": open this link on the device you want to pair:")
    for link in links:
        print("  " + link)

    if code is not False and (code or sys.stdout.isatty()):
        try:
            print()
            qr.show(links[0])
            print()
        except ValueError:
            if code:
                print(settings.APP + ": the link is too long for a QR code")

    minutes = _minutes(item)
    tail = "the link works once"
    if minutes:
        tail += " and expires in " + str(minutes) + " minutes"

    print(settings.APP + ": " + tail)

    if tailscale:
        print(
            settings.APP + ": tailscale forwards " + base
            + " to 127.0.0.1:" + str(port)
        )
    elif not base and _loopback(links):
        print(
            settings.APP
            + ": that address reaches this machine only -- use --tailscale or "
            + "--url to pair another device"
        )

    return 0
