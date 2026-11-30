"""Linux port checks."""

import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from lingling import route, settings, tunnel

FAILS = []
FOLDERS = []


def check(name, ok, detail=""):
    mark = "  [PASS] " if ok else "  [FAIL] "
    line = mark + name + (("   " + detail) if detail else "")
    print(line)
    if not ok:
        FAILS.append(name)


def main():
    print("=== linux port ===")
    check("posix tunnel path", tunnel.POSIX)
    check("guard script", (ROOT / "lingling" / "_linux_guard.py").is_file())
    check("interface name", 0 < len(settings.INTERFACE) <= 15,
          settings.INTERFACE)
    check("wg-quick setting", bool(settings.WG_QUICK))
    check("ip setting", bool(settings.IP))
    check("sudo setting", bool(settings.SUDO))

    root = tempfile.mkdtemp(prefix="ll-linux-")
    FOLDERS.append(root)
    env = route._env(root, "http://127.0.0.1:1")
    check("db override", env.get("OPENCODE_DB") == str(
        Path(root).joinpath(*settings.OPENCODE_DB)), str(env.get("OPENCODE_DB")))
    check("auto rescue exported", env.get("LINGLING_RESCUE_AUTO")
          == settings.RESCUE_AUTO, str(env.get("LINGLING_RESCUE_AUTO")))
    check("rescue gap exported", env.get("LINGLING_RESCUE_GAP")
          == str(settings.RESCUE_GAP), str(env.get("LINGLING_RESCUE_GAP")))

    guard = (ROOT / "lingling" / "_linux_guard.py").read_text(encoding="utf-8")
    check("guard takes an interface", "sys.argv[6]" in guard)
    check("guard uses the interface", 'dev {interface}' in guard)
    source = (ROOT / "lingling" / "tunnel.py").read_text(encoding="utf-8")
    check("tunnel passes the interface", "settings.INTERFACE" in source)

    tui = (ROOT / "lingling" / "plug" / "tui.ts").read_text(encoding="utf-8")
    check("plugin reads auto flag", "LINGLING_RESCUE_AUTO" in tui)
    check("plugin skips confirm", "if (autoRescue)" in tui)
    check("plugin reads rescue gap", "LINGLING_RESCUE_GAP" in tui)
    check("plugin holds a retried turn", "retryAt(info)" in tui)
    check("plugin waits out a wall", "await pause(context, nextID)" in tui)
    check("auto rescue defaults on", settings.RESCUE_AUTO not in
          ("0", "false", "no", "off"), settings.RESCUE_AUTO)

    print()
    if FAILS:
        print("failed: " + ", ".join(FAILS))
        return 1

    print("linux checks passed")
    return 0


if __name__ == "__main__":
    code = 1

    try:
        code = main()
    finally:
        for folder in FOLDERS:
            shutil.rmtree(folder, ignore_errors=True)

    raise SystemExit(code)
