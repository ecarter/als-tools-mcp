"""als-tools-mcp FastMCP server.

Offline tools over Ableton Live Set (.als) files:

  als_read_tracks(path)              tracks + decoded instrument/preset per track
  als_summary(path)                  tempo, counts, plugin & preset inventory
  als_rename_track(path, index, name) guarded, backup-first track rename
  als_diff(path_a, path_b)           structural diff between two Sets

Read tools never modify the file. als_rename_track backs up first and refuses to
write while Live is running unless `force=True`.
"""

from __future__ import annotations

import os

from mcp.server.fastmcp import FastMCP

from . import als, backup, preset_decode

mcp = FastMCP("als-tools-mcp")


def _instrument(track):
    """Decoded instrument/preset dict for a track's first device, or None."""
    dev = als.instrument_device(track)
    if dev is None:
        return None
    return preset_decode.decode_device(dev, rack_tags=als.RACK_TAGS)


def _read_tracks(root):
    rows = []
    for i, tr in enumerate(als.tracks(root), start=1):
        rows.append({
            "index": i,                      # 1-based, matches Live / ableton-mcp
            "name": als.track_name(tr),
            "is_midi": tr.tag == "MidiTrack",
            "kind": tr.tag,
            "instrument": _instrument(tr),
        })
    return rows


@mcp.tool()
def als_read_tracks(path: str) -> dict:
    """Read every track in a .als with its resolved instrument and preset name.

    For each track returns the track name plus an `instrument` block:
      plugin           the plugin in the chain (e.g. "Komplete Kontrol")
      resolved_plugin  what it actually hosts (e.g. "Kontakt 8", "Serum 2")
      preset_name      the loaded preset, or null if hand-built / unsaved
      preset_author    when the format stores it (Serum)
      source           how the name was recovered
      confidence       high | heuristic | none
    """
    path = os.path.expanduser(path)
    root = als.load(path)
    return {"path": path, "tracks": _read_tracks(root)}


@mcp.tool()
def als_summary(path: str) -> dict:
    """High-level overview of a Set: tempo, time signature, track/return counts,
    and an inventory of the instruments and presets in use."""
    path = os.path.expanduser(path)
    root = als.load(path)
    trs = als.tracks(root)

    # Live 12 renamed MasterTrack -> MainTrack; fall back for older Sets.
    tempo_el = (root.find(".//MainTrack//Tempo/Manual")
                or root.find(".//MasterTrack//Tempo/Manual")
                or root.find(".//Tempo/Manual"))

    instruments, presets = {}, []
    for tr in trs:
        info = _instrument(tr)
        if not info:
            continue
        rp = info.get("resolved_plugin")
        if rp:
            instruments[rp] = instruments.get(rp, 0) + 1
        if info.get("preset_name"):
            presets.append({
                "track": als.track_name(tr),
                "preset": info["preset_name"],
                "plugin": rp,
                "confidence": info["confidence"],
            })

    return {
        "path": path,
        "tempo": float(tempo_el.get("Value")) if tempo_el is not None else None,
        "track_count": len(trs),
        "return_count": len(root.findall(".//ReturnTrack")),
        "instruments": instruments,
        "presets": presets,
    }


@mcp.tool()
def als_rename_track(path: str, index: int, name: str, force: bool = False) -> dict:
    """Rename a track (1-based `index`) in a .als on disk.

    Backs the file up first. Refuses to write while Ableton Live is running
    (a live save would clobber the edit) unless `force=True`. Verify the Set
    still opens in Live after a rename on an irreplaceable project.
    """
    path = os.path.expanduser(path)
    if backup.live_running() and not force:
        return {
            "ok": False,
            "error": "Ableton Live appears to be running; a live save could "
                     "overwrite this edit. Close the Set (or pass force=true).",
        }
    root = als.load(path)
    trs = als.tracks(root)
    if not (1 <= index <= len(trs)):
        return {"ok": False, "error": f"index {index} out of range (1..{len(trs)})"}

    track = trs[index - 1]
    old = als.track_name(track)
    bak = backup.backup(path)
    als.set_track_name(track, name)
    als.save(root, path)
    return {"ok": True, "index": index, "old_name": old, "new_name": name,
            "backup": bak}


@mcp.tool()
def als_diff(path_a: str, path_b: str) -> dict:
    """Structural diff between two Sets: tempo change, tracks added/removed, and
    per-track name / instrument / preset changes (matched by track position)."""
    pa, pb = os.path.expanduser(path_a), os.path.expanduser(path_b)
    a, b = _read_tracks(als.load(pa)), _read_tracks(als.load(pb))
    by_a = {t["index"]: t for t in a}
    by_b = {t["index"]: t for t in b}

    changes = []
    for i in sorted(set(by_a) | set(by_b)):
        ta, tb = by_a.get(i), by_b.get(i)
        if ta and not tb:
            changes.append({"index": i, "change": "removed", "name": ta["name"]})
        elif tb and not ta:
            changes.append({"index": i, "change": "added", "name": tb["name"]})
        else:
            def preset(t):
                return (t["instrument"] or {}).get("preset_name")
            def instr(t):
                return (t["instrument"] or {}).get("resolved_plugin")
            if ta["name"] != tb["name"]:
                changes.append({"index": i, "change": "renamed",
                                "from": ta["name"], "to": tb["name"]})
            if preset(ta) != preset(tb):
                changes.append({"index": i, "change": "preset", "track": tb["name"],
                                "from": preset(ta), "to": preset(tb)})
            if instr(ta) != instr(tb):
                changes.append({"index": i, "change": "instrument", "track": tb["name"],
                                "from": instr(ta), "to": instr(tb)})

    return {"a": pa, "b": pb, "changes": changes}


def main():
    mcp.run()


if __name__ == "__main__":
    main()
