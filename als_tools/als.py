"""Core .als reader/writer — gzip + XML, offline, stdlib only.

An Ableton Live Set (.als) is a gzipped UTF-8 XML document. This module is the
general-purpose engine: load it, walk its tracks and devices, read/rename track
names, and write it back out byte-faithfully enough for Live to reopen. It knows
nothing about recovery or any single workflow — higher layers (preset decoding,
the MCP tools) build on it.
"""

from __future__ import annotations

import gzip
import xml.etree.ElementTree as ET

# Live's own header, reproduced verbatim on write (ElementTree would otherwise
# emit a single-quoted, lowercase-encoding declaration Live is fussier about).
XML_DECL = '<?xml version="1.0" encoding="UTF-8"?>\n'

# Track element tags that occupy a numbered slot in Live's track list. Returns
# (ReturnTrack) and the master are intentionally excluded so indices line up
# with the live LOM / ableton-mcp `set_track_name` 1-based ordering.
TRACK_TAGS = ("MidiTrack", "AudioTrack", "GroupTrack")

# Device tags that are instrument racks (name lives in UserName, no plugin blob).
RACK_TAGS = (
    "InstrumentGroupDevice",
    "InstrumentVector",
    "DrumGroupDevice",
)


def load(path):
    """Parse a gzipped .als and return its XML root element."""
    with gzip.open(path, "rb") as fh:
        return ET.fromstring(fh.read())


def save(root, path):
    """Serialize an XML root back to a gzipped .als at `path`.

    Uses Live's exact XML declaration and UTF-8. ElementTree preserves attribute
    order (CPython 3.8+), which Live tolerates; it does not preserve insignificant
    whitespace, which Live ignores. Always verify a rewritten Set opens in Live
    before trusting the round-trip on an irreplaceable project.
    """
    body = ET.tostring(root, encoding="unicode")
    with gzip.open(path, "wb") as fh:
        fh.write((XML_DECL + body).encode("utf-8"))


def tracks(root):
    """Ordered list of numbered tracks (MIDI/audio/group), left-to-right."""
    container = root.find(".//Tracks")
    if container is None:
        return []
    return [t for t in list(container) if t.tag in TRACK_TAGS]


def track_name(track):
    el = track.find("./Name/EffectiveName")
    return el.get("Value") if el is not None else ""


def set_track_name(track, new_name):
    """Rename a track in-place. Sets both UserName (the authoritative user label)
    and EffectiveName (what most readers display) so the change is consistent."""
    name_el = track.find("./Name")
    if name_el is None:
        raise ValueError("track has no <Name> element")
    changed = False
    for tag in ("UserName", "EffectiveName"):
        el = name_el.find(tag)
        if el is not None:
            el.set("Value", new_name)
            changed = True
    if not changed:
        raise ValueError("track <Name> has no UserName/EffectiveName to set")


def instrument_device(track):
    """First device in the track's main chain (the sound source), or None.

    Returns the raw XML element so callers can pull plugin identity or decode the
    preset blob from it.
    """
    chain = track.find("./DeviceChain/DeviceChain/Devices")
    if chain is None:
        return None
    for dev in list(chain):
        return dev  # first device = instrument slot
    return None


def devices(track):
    """All devices in the track's main chain, in order."""
    chain = track.find("./DeviceChain/DeviceChain/Devices")
    return list(chain) if chain is not None else []
