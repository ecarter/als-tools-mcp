"""Hermetic tests for the als-tools core (no real .als fixture required)."""

import gzip
import xml.etree.ElementTree as ET

from als_tools import als, preset_decode

MINIMAL_ALS = """<?xml version="1.0" encoding="UTF-8"?>
<Ableton MajorVersion="5" MinorVersion="12.0_12402" Creator="Ableton Live 12.4.2">
 <LiveSet>
  <Tracks>
   <MidiTrack Id="8">
    <Name>
     <EffectiveName Value="Bass" />
     <UserName Value="Bass" />
     <Annotation Value="" />
    </Name>
    <DeviceChain><DeviceChain><Devices>
     <InstrumentGroupDevice Id="1"><UserName Value="Basic Sub Sine" /></InstrumentGroupDevice>
    </Devices></DeviceChain></DeviceChain>
   </MidiTrack>
  </Tracks>
 </LiveSet>
</Ableton>
"""


def _write_als(tmp_path, text=MINIMAL_ALS):
    p = tmp_path / "t.als"
    with gzip.open(p, "wb") as fh:
        fh.write(text.encode("utf-8"))
    return str(p)


def test_load_tracks_and_rack_preset(tmp_path):
    root = als.load(_write_als(tmp_path))
    trs = als.tracks(root)
    assert len(trs) == 1
    assert als.track_name(trs[0]) == "Bass"
    info = preset_decode.decode_device(als.instrument_device(trs[0]),
                                       rack_tags=als.RACK_TAGS)
    assert info["resolved_plugin"] == "Instrument Rack"
    assert info["preset_name"] == "Basic Sub Sine"
    assert info["confidence"] == "high"


def test_rename_roundtrip(tmp_path):
    p = _write_als(tmp_path)
    root = als.load(p)
    als.set_track_name(als.tracks(root)[0], "Sub [Bass] - Rack")
    als.save(root, p)
    # reopens, parses, and both name fields updated
    root2 = als.load(p)
    tr = als.tracks(root2)[0]
    assert als.track_name(tr) == "Sub [Bass] - Rack"
    assert tr.find("./Name/UserName").get("Value") == "Sub [Bass] - Rack"
    # header preserved
    with gzip.open(p, "rb") as fh:
        assert fh.read().startswith(b'<?xml version="1.0" encoding="UTF-8"?>')


def test_encoding_sniff_hex_and_base64():
    import base64
    assert preset_decode._decode_state_text("48656c6c6f") == b"Hello"      # hex
    assert preset_decode._decode_state_text(
        base64.b64encode(b"\x00\x01binary").decode()) == b"\x00\x01binary"  # b64


def test_serum_json_high_confidence():
    blob = b'...{"presetName":"LD - Soul Swagger","presetAuthor":"Tunecraft"}...'
    r = preset_decode._serum(blob)
    assert r["preset_name"] == "LD - Soul Swagger"
    assert r["preset_author"] == "Tunecraft"
    assert r["confidence"] == "high"
    assert preset_decode._serum(b'{"component":"processor"}') is None  # hand-built


def test_nks_first_string_skips_containers():
    parts = ["Empty Multi", "Sensual Background", "Native Instruments"]
    blob = b"".join(s.encode("utf-16-le") + b"\x00\x00" for s in parts)
    r = preset_decode._nks(blob)
    assert r["preset_name"] == "Sensual Background"
    assert r["confidence"] == "heuristic"


def test_nks_skips_kontakt_default_marker():
    # "New (default)" is Kontakt's empty-instrument slot, not a preset.
    parts = ["New (default)", "Native Instruments"]
    blob = b"".join(s.encode("utf-16-le") + b"\x00\x00" for s in parts)
    assert preset_decode._nks(blob) is None
    # a version string alone is not a preset either
    ver = "6.6.1.139".encode("utf-16-le") + b"\x00\x00"
    assert preset_decode._nks(ver) is None


def test_normalize_plugin_strips_arch_suffix():
    assert preset_decode.normalize_plugin("Serum_x64") == "Serum"
    assert preset_decode.normalize_plugin("Instascale x64") == "Instascale"
    assert preset_decode.normalize_plugin("Kontakt 8") == "Kontakt 8"
