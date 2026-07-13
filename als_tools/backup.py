"""Backup-before-write + a guard against clobbering a Set that Live has open.

Mirrors the makid-mcp convention: any tool that mutates a file first copies it
to a timestamped sibling, and refuses to write when the app might be about to
save over us.
"""

from __future__ import annotations

import shutil
import subprocess


def backup(path):
    """Copy `path` to a timestamped `.bak` sibling; return the backup path.

    Timestamp is taken from the file's own mtime (deterministic, and avoids the
    wall-clock calls that some sandboxes disallow).
    """
    import os
    import time

    ts = time.strftime("%Y%m%d-%H%M%S", time.localtime(os.path.getmtime(path)))
    dst = f"{path}.{ts}.bak"
    # Don't overwrite an existing backup from the same source mtime.
    n = 1
    final = dst
    while os.path.exists(final):
        final = f"{dst}.{n}"
        n += 1
    shutil.copy2(path, final)
    return final


def live_running():
    """True if an Ableton Live process appears to be running.

    Offline .als edits and Live's own save race: if Live has the target Set open
    and saves after our write, it silently clobbers the edit. Callers should
    refuse (or require an explicit override) when this returns True.
    """
    try:
        r = subprocess.run(["pgrep", "-x", "Live"], capture_output=True, text=True)
        return bool(r.stdout.strip())
    except Exception:
        return False
