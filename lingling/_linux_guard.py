"""Privileged Linux tunnel lifecycle; run by sudo with an isolated Python.

    sudo python3 -E -P -B _linux_guard.py PARENT PAYLOAD STATUS STOP LOG INTERFACE

PARENT is the lingling pid to watch, PAYLOAD a 0600 JSON file holding the
WireGuard config and lane addresses, STATUS the state file read by lingling,
and STOP a file whose appearance ends the session. INTERFACE names the
WireGuard link and defaults to ``lingling``. The interface is always brought
down before this process exits, including on SIGTERM.
"""

import ipaddress
import json
import os
import select
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

SYSTEM_PATH = "/usr/sbin:/usr/bin:/sbin:/bin"
INTERFACE = "lingling"
TIMEOUT = 120
POLL = 0.25
REFUSED = {"preup", "postup", "predown", "postdown", "saveconfig"}


def run(argv, data=None):
    """Run a command in a fixed root environment, capturing stderr."""
    with subprocess.Popen(
        argv,
        env={"PATH": SYSTEM_PATH, "LC_ALL": "C",
             "WG_ENDPOINT_RESOLUTION_RETRIES": "3"},
        text=True,
        stdin=subprocess.PIPE if data is not None else subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    ) as proc:
        try:
            _, error = proc.communicate(data, timeout=TIMEOUT)
        except subprocess.TimeoutExpired:
            # Terminate first so wg-quick's rollback trap can run.
            proc.terminate()
            try:
                proc.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.communicate()
            raise RuntimeError(Path(argv[0]).name + " timed out") from None

    if proc.returncode:
        raise RuntimeError(error.strip() or Path(argv[0]).name + " failed")


def clean(text):
    """Reject WireGuard options that would run shell commands as root."""
    body = []

    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        key, sep, _ = line.partition("=")
        if sep and key.strip().lower() in REFUSED:
            raise RuntimeError("unsupported WireGuard option: " + key.strip())
        body.append(line)

    return "\n".join(body) + "\n"


def write_status(path, state, note=""):
    tmp = path + ".tmp"
    try:
        Path(tmp).write_text(
            json.dumps({"state": state, "note": note, "at": time.time()}),
            encoding="utf-8",
        )
        os.replace(tmp, path)
    except OSError:
        pass


def main():
    if len(sys.argv) < 6:
        print("usage: _linux_guard.py PARENT PAYLOAD STATUS STOP LOG [INTERFACE]")
        return 2

    status, stop_file, log_path = sys.argv[3], sys.argv[4], sys.argv[5]
    interface = sys.argv[6] if len(sys.argv) > 6 else INTERFACE
    payload_path = sys.argv[2]

    stopping = False

    def stop(_signum, _frame):
        nonlocal stopping
        stopping = True

    for signum in (signal.SIGHUP, signal.SIGINT, signal.SIGTERM):
        signal.signal(signum, stop)

    parent = None
    folder = None
    config = None
    wg = ""
    active = False
    note = ""

    try:
        try:
            parent = os.pidfd_open(int(sys.argv[1]))
        except (AttributeError, OSError):
            parent = None

        try:
            payload = json.loads(Path(payload_path).read_text(encoding="utf-8"))
        finally:
            try:
                Path(payload_path).unlink()
            except OSError:
                pass

        text = clean(payload["config"])
        rows = [str(ipaddress.IPv6Address(row)) for row in payload["lanes"]]

        if payload.get("noroot"):
            # No root: there is no interface to build and no /128 to add.
            # Report ready so the proxy can run against the native stack.
            try:
                with open(log_path, "a", encoding="utf-8") as file:
                    file.write(
                        "no-root: skipped wireguard, " + str(len(rows))
                        + " lane(s) unused\n"
                    )
            except OSError:
                pass

            write_status(status, "ready")
            while not stopping and not os.path.exists(stop_file):
                if parent is not None:
                    if select.select([parent], [], [], POLL)[0]:
                        break
                else:
                    try:
                        os.kill(int(sys.argv[1]), 0)
                    except OSError:
                        break
                    time.sleep(POLL)

            write_status(status, "stopped")
            return 0

        wg = shutil.which("wg-quick", path=SYSTEM_PATH) or ""
        ip = shutil.which("ip", path=SYSTEM_PATH) or ""
        if not wg or not ip:
            raise RuntimeError("install wireguard-tools and iproute2 first")

        folder = Path(tempfile.mkdtemp(prefix="lingling-", dir="/run"))
        config = folder / (interface + ".conf")
        fd = os.open(config, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "w", encoding="ascii") as file:
            file.write(text)

        # Clear a tunnel left behind by a crash. The interface name is ours,
        # and its addresses, routes and wg state all go with the link.
        probe = subprocess.run(
            [ip, "link", "show", "dev", interface],
            env={"PATH": SYSTEM_PATH, "LC_ALL": "C"},
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        if probe.returncode == 0:
            run([ip, "link", "delete", "dev", interface])

        run([wg, "up", str(config)])
        # Mark active only after a successful up: wg-quick rolls a failed up
        # back, so downing then would hit an interface we do not own.
        active = True

        batch = "".join(
            f"address add {row}/128 dev {interface} nodad noprefixroute\n"
            for row in rows
        )
        run([ip, "-6", "-batch", "-"], batch)

        write_status(status, "ready")
        while not stopping and not os.path.exists(stop_file):
            if parent is not None:
                if select.select([parent], [], [], POLL)[0]:
                    break
            else:
                try:
                    os.kill(int(sys.argv[1]), 0)
                except OSError:
                    break
                time.sleep(POLL)
    except Exception as exc:
        note = str(exc)
        write_status(status, "error", note)
    finally:
        retain = False
        if active:
            try:
                run([wg, "down", str(config)])
            except Exception as exc:
                retain = True
                write_status(status, "error", "cleanup: " + str(exc))
                print(
                    "lingling: tunnel cleanup failed: " + str(exc) + "\n"
                    "lingling: retry with: sudo " + wg + " down " + str(config),
                    file=sys.stderr,
                    flush=True,
                )
            else:
                write_status(status, "error" if note else "stopped", note)
        if config is not None and not retain:
            shutil.rmtree(folder, ignore_errors=True)
        if parent is not None:
            os.close(parent)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
