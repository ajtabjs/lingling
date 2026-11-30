import os
import shutil
import tempfile
import tomllib
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from . import settings


def _source_version():
    path = Path(__file__).resolve().parents[1] / "pyproject.toml"

    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))["project"]["version"]
    except Exception:
        return "0+unknown"


try:
    __version__ = version(settings.PACKAGE)
except PackageNotFoundError:
    __version__ = _source_version()


def _temp_dir():
    return Path(tempfile.gettempdir()) / (settings.APP + settings.DATA_SUFFIX)


def _home_dir():
    return Path(settings.DATA_HOME).expanduser() / settings.APP


def _live(folder):
    # a session lock held by a running lingling
    try:
        pid = int(
            (Path(folder) / settings.SESSION_LOCK).read_text(encoding="utf-8").strip()
        )
    except (OSError, ValueError):
        return False

    try:
        os.kill(pid, 0)
    except OSError:
        return False

    return True


def data_dir() -> Path:
    # env override
    override = os.environ.get("LINGLING_DATA_DIR")
    if override:
        return Path(override)

    # windows keeps the profile in temp; posix needs a folder that survives a
    # reboot, so the temp profile is carried over once.
    if os.name == "nt":
        return _temp_dir()

    folder = _home_dir()
    legacy = _temp_dir()

    if not folder.exists() and legacy.is_dir() and not _live(legacy):
        try:
            folder.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(legacy), str(folder))
        except OSError:
            pass

    return folder
