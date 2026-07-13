"""Preset-name decoding from device state blobs.

The live LOM (and every socket-based Ableton MCP) can only tell you a device's
*plugin* name — never the *preset* loaded into it. That information lives only in
the saved .als, inside each device's opaque serialized state, in a different
format per vendor. This module is the dispatch table that turns those blobs into
preset names, with an honest confidence tier (it never fabricates a name for a
hand-built patch).

Encoding: Live stores state as hex (NI plugins here) OR base64 (Serum's VST3
chunk). We sniff per element; getting it wrong decodes to silent garbage.

Handlers
  serum_json    Serum 2 VST3 -> "presetName"/"presetAuthor" in an XferJson chunk
  nks_utf16     Battery / Kontakt / KK-hosted -> NKS metadata, UTF-16LE, first
                non-container string is the preset
  massivex_zlib Massive X (direct) -> zlib-compressed key/value tree, meta/name
  rack_username instrument racks -> the rack's UserName

Confidence
  high      structured field parsed unambiguously (Serum JSON, rack name)
  heuristic positional/first-string extraction (NKS, Massive X) -- usually right,
            can misfire on unusual metadata ordering
  none      no preset stored (hand-built / init patch) -- reported as such
"""

from __future__ import annotations

import base64
import binascii
import re
import zlib

STATE_TAGS = ("ProcessorState", "Buffer", "PluginState")

# NI container/wrapper/default names that appear in NKS metadata but are NOT a
# loaded preset. Matched case-insensitively. "New (default)" is Kontakt's empty
# instrument slot; treating it as a preset is a false positive.
_CONTAINERS = {
    "empty multi", "multis", "kontakt", "battery", "reaktor", "multi",
    "new (default)", "new", "default", "(default)", "init", "-- init --",
    "empty", "<empty>",
    # vendor strings that sit in NKS metadata but are never a preset name
    "native instruments", "native instruments gmbh", "xfer records",
}

# Known instrument products, for resolving what a Komplete Kontrol wrapper hosts
# when the class-UID decode is unhelpful.
_PRODUCTS = ("Massive X", "Massive", "Kontakt", "Serum 2", "Serum", "Battery",
             "Reaktor", "FM8", "Absynth")

_KK_HOST_RE = re.compile(rb":VST3:INSTR:([0-9A-Fa-f]{16,})")
# The plugin name is the trailing lowercase-started run of the decoded class UID
# ("VSTNiK8kontakt 8" -> "kontakt 8"), skipping the uppercase vendor prefix.
_NAME_TAIL_RE = re.compile(r"([a-z][a-z]{2,}(?:\s+[0-9A-Za-z]+)*)\s*$")
_SERUM_NAME_RE = re.compile(rb'"presetName"\s*:\s*"([^"]{1,120})"')
_SERUM_AUTHOR_RE = re.compile(rb'"presetAuthor"\s*:\s*"([^"]{0,120})"')


# ---------------------------------------------------------------------------
# blob extraction
# ---------------------------------------------------------------------------

def _decode_state_text(text):
    """Decode one state element's text, sniffing hex vs base64."""
    raw = re.sub(r"\s", "", text or "")
    if not raw:
        return b""
    if re.fullmatch(r"[0-9A-Fa-f]+", raw) and len(raw) % 2 == 0:
        try:
            return binascii.unhexlify(raw)
        except (binascii.Error, ValueError):
            pass
    try:
        return base64.b64decode(raw)
    except (binascii.Error, ValueError):
        return b""


def device_state(dev):
    """Concatenated, decoded serialized-state bytes for a plugin device."""
    out = bytearray()
    for el in dev.iter():
        if el.tag in STATE_TAGS and el.text and el.text.strip():
            out += _decode_state_text(el.text)
    return bytes(out)


def _utf16_strings(blob, minlen=3):
    return [m.decode("utf-16-le") for m in
            re.findall((rb"(?:[\x20-\x7e]\x00){%d,}" % minlen), blob)]


# ---------------------------------------------------------------------------
# per-vendor handlers -> dict | None
# ---------------------------------------------------------------------------

def _serum(blob):
    m = _SERUM_NAME_RE.search(blob)
    if not m:
        return None  # processor-only chunk -> hand-built, no preset
    a = _SERUM_AUTHOR_RE.search(blob)
    return {
        "preset_name": m.group(1).decode("latin-1"),
        "preset_author": (a.group(1).decode("latin-1") or None) if a else None,
        "source": "serum_json",
        "confidence": "high",
    }


def _nks(blob):
    names = [s.strip() for s in _utf16_strings(blob)
             if re.search(r"[A-Za-z]{3}", s)]
    names = [s for s in names
             if not s.startswith("\\") and s.lower() not in _CONTAINERS]
    if not names:
        return None
    return {"preset_name": names[0], "source": "nks_utf16", "confidence": "heuristic"}


def _massive_x(blob):
    i = blob.find(b"x\x9c")
    if i < 0:
        return None
    try:
        d = zlib.decompressobj()
        inf = d.decompress(blob[i:]) + d.flush()
    except zlib.error:
        return None
    for key in (b"meta/unit0/patchName", b"meta/name"):
        j = inf.find(key)
        if j < 0:
            continue
        # Only the immediate value counts. If the first printable run after the
        # key is another path/param token, the patch name is empty (hand-built).
        run = re.search(rb"[\x20-\x7e]{2,60}", inf[j + len(key): j + len(key) + 64])
        if not run:
            continue
        val = run.group(0).decode("latin-1").strip()
        if "/" in val or val.startswith(("meta", "root")) or val in ("On", "Off"):
            return None
        if len(val) >= 4 and re.search(r"[A-Za-z]", val):
            return {"preset_name": val, "source": "massivex_zlib",
                    "confidence": "heuristic"}
        return None
    return None  # empty patchName -> hand-built


def _kk_inner_plugin(blob):
    """What a Komplete Kontrol wrapper is actually hosting."""
    m = _KK_HOST_RE.search(blob)
    if m:
        try:
            ascii_ = binascii.unhexlify(m.group(1)).decode("latin-1")
            runs = re.findall(r"[\x20-\x7e]{3,}", ascii_)
            if runs:
                tail = _NAME_TAIL_RE.search(runs[-1])
                if tail:
                    return tail.group(1).strip().title()
        except (binascii.Error, ValueError):
            pass
    # fallback: a known product string in the NKS metadata
    text = "\n".join(_utf16_strings(blob))
    for prod in _PRODUCTS:
        if prod in text:
            return prod
    return None


# ---------------------------------------------------------------------------
# dispatch
# ---------------------------------------------------------------------------

def plugin_name(dev):
    for path in (".//Vst3PluginInfo/Name", ".//VstPluginInfo/PlugName"):
        el = dev.find(path)
        if el is not None and el.get("Value"):
            return el.get("Value")
    return None


def normalize_plugin(name):
    """Canonicalize a display plugin name: drop the VST2 architecture suffix
    ("Serum_x64" -> "Serum", "Instascale x64" -> "Instascale")."""
    if not name:
        return name
    return re.sub(r"[ _]x64$", "", name).strip()


def rack_name(dev):
    el = dev.find("./UserName")
    return el.get("Value") if el is not None and el.get("Value") else None


def decode_device(dev, rack_tags=()):
    """Resolve (plugin, resolved_plugin, preset_name, preset_author, source,
    confidence) for a device element. Never raises; returns None if the device
    is not an instrument we recognize.
    """
    out = {
        "plugin": None,
        "resolved_plugin": None,
        "preset_name": None,
        "preset_author": None,
        "source": None,
        "confidence": "none",
    }

    if dev.tag in rack_tags:
        name = rack_name(dev)
        out.update(plugin="Instrument Rack", resolved_plugin="Instrument Rack")
        if name:
            out.update(preset_name=name, source="rack_username", confidence="high")
        return out

    pname = plugin_name(dev)
    if not pname:
        return None
    out.update(plugin=pname, resolved_plugin=pname)
    blob = device_state(dev)

    result = None
    if pname.startswith("Serum"):
        result = _serum(blob)
    elif pname == "Komplete Kontrol":
        out["resolved_plugin"] = _kk_inner_plugin(blob) or "Komplete Kontrol"
        result = _serum(blob) or _nks(blob)
    elif pname.startswith("Massive X"):
        result = _massive_x(blob) or _nks(blob)
    elif pname.startswith(("Battery", "Kontakt", "Reaktor", "FM8", "Absynth", "Massive")):
        result = _nks(blob)
    else:
        result = _serum(blob) or _nks(blob)  # generic best-effort

    if result:
        out.update(result)
    out["resolved_plugin"] = normalize_plugin(out["resolved_plugin"])
    return out
