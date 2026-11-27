"""Manual handoff requests."""

import json
import os
import sqlite3
from pathlib import Path

from . import data_dir, lock, settings

HELP = f"""request a handoff of the latest chat

    {settings.APP} handoff                 hand off the latest chat
    {settings.APP} handoff <sessionID>     hand off one session

the OpenCode window started by {settings.APP} picks the request up and opens
a fresh session with the conversation copied in.
"""


def _database(folder):
    return Path(folder).joinpath(settings.UI_DIR, *settings.OPENCODE_DB)


def _latest(folder):
    path = _database(folder)

    try:
        con = sqlite3.connect(
            f"file:{path}?mode=ro", uri=True, timeout=settings.WATCH_TIMEOUT
        )
    except sqlite3.Error:
        return ""

    try:
        row = con.execute(
            "select id from session_v2 "
            "where parent_id is null "
            "and (title is null or title not like ?) "
            "order by time_updated desc limit 1",
            (settings.NAME + " summary%",),
        ).fetchone()
        return str(row[0]) if row else ""
    except sqlite3.Error:
        return ""
    finally:
        con.close()


def _request(folder, session):
    item = {
        "sessionID": session,
        "messageID": "",
        "size": 0,
        "error": "",
    }
    path = Path(folder) / settings.RECOVER_NAME
    tmp = str(path) + settings.TMP_SUFFIX

    with open(tmp, "w", encoding="utf-8") as file:
        json.dump(item, file)

    os.replace(tmp, path)


def command(args):
    if args and args[0] in ("--help", "-h"):
        print(HELP)
        return 0

    folder = data_dir()
    other = lock.claim(folder)

    if not other:
        lock.release(folder)
        print(settings.APP + " is not running -- start it first: " + settings.APP)
        return 1

    if other < 0:
        print(settings.APP + ": could not check the running session -- try again")
        return 1

    session = args[0] if args else _latest(folder)

    if not session:
        print(settings.APP + ": no chat found to hand off -- pass a session id")
        return 1

    try:
        _request(folder, session)
    except OSError as exc:
        print(settings.APP + ": could not request the handoff: " + str(exc))
        return 1

    print(settings.APP + ": handoff requested for " + session)
    print(settings.APP + ": the OpenCode window picks it up in a few seconds")
    return 0
