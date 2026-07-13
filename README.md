# als-tools-mcp

Offline MCP tools for **Ableton Live Set (`.als`) files** — read, summarize,
diff, and rename tracks **without opening Live**. Standard library + FastMCP.

An `.als` is a gzipped XML document. Live's socket-based MCPs (and the Live
Object Model) can drive a *running* Set but can't tell you the **preset** loaded
in a plugin — that lives only in the saved file, in a different opaque format per
vendor. `als-tools-mcp` reads it straight off disk.

## Tools

| Tool | What it does |
|------|--------------|
| `als_read_tracks(path)` | Every track with its resolved instrument + preset name |
| `als_summary(path)` | Tempo, signature, counts, instrument/preset inventory |
| `als_rename_track(path, index, name, force=False)` | Guarded, backup-first rename (1-based index) |
| `als_diff(path_a, path_b)` | Structural diff: added/removed/renamed tracks, preset & instrument changes |

Read tools never touch the file. `als_rename_track` copies the `.als` to a
timestamped `.bak` first and **refuses to write while Live is running** (a live
save would clobber the edit) unless `force=True`.

## Preset decoding

Preset names are recovered per vendor, with an honest confidence tier:

| Source | Plugins | Confidence |
|--------|---------|------------|
| `serum_json` | Serum 2 (VST3 `XferJson` chunk) | high |
| `rack_username` | Instrument Racks | high |
| `nks_utf16` | Battery, Kontakt, Komplete-Kontrol-hosted (NKS metadata) | heuristic |
| `massivex_zlib` | Massive X (zlib key/value tree) | heuristic |
| _(none)_ | hand-built / unsaved patches | none — never fabricated |

Komplete Kontrol is resolved to what it actually hosts (e.g. `Kontakt 8`,
`Serum 2`) via the embedded VST3 class UID.

## Install / run

```sh
cd als-tools-mcp
python3 -m venv .venv && .venv/bin/pip install .
.venv/bin/als-tools-mcp            # stdio MCP server
```

> For a live-editable dev install, `pip install -e .` alone does **not** put the
> package on `sys.path` under Hatchling on Python 3.14 (metadata installs but no
> import hook). Add a source `.pth` after installing:
> `echo "$PWD" > "$(.venv/bin/python -c 'import site;print(site.getsitepackages()[0])')/als_tools_editable.pth"`

Register with Claude Code:

```sh
claude mcp add als-tools -- /path/to/als-tools-mcp/.venv/bin/als-tools-mcp
```

## Caveats

- The rewritten XML is re-serialized by ElementTree (attribute order preserved,
  insignificant whitespace not). Live reopens it fine, but **verify on an
  irreplaceable project** before trusting the round-trip.
- `.als` state reflects the last *save*; a file can lag the live session.
- NKS/Massive X extraction is positional (`heuristic`) and can misfire on unusual
  metadata ordering.

## License

MIT
