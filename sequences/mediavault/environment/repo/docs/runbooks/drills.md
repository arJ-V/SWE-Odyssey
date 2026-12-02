# Drills

To rehearse failures without breaking anything real, the pipeline honours three tags on an
asset's original object in `mv-ingest`. They are read by `common/drills.py`.

| Tag | Effect |
|---|---|
| `mv-fail=<kind>` (several kinds joined with `+`) | Rendering that kind fails for this asset |
| `mv-render-delay=<seconds>` | Every render of this asset waits that long first (at most 30) |
| `mv-probe-hold=<seconds>` | The probe waits that long after inspecting the object, before it records anything (at most 30) |
| `mv-probe-hold=@<epoch seconds>` | The probe waits until that moment instead (at most 30 s), so that several probes go on together |

A tag set while the object is uploaded takes effect on the first run; a tag added or removed
later takes effect on the next render. The acceptance checks that run after a deployment use
these tags too, so the switches have to keep working in every code path that renders or probes.

Setting the tags:

- at upload: `POST /assets` accepts `"drill": {"mv-fail": "waveform"}`; the answer's
  `upload.headers` then carries an `x-amz-tagging` header that the client sends with the bytes
  (`python3 tools/upload.py ... --drill mv-fail=waveform`). Single-part uploads only.
- later: `python3 tools/drill.py --asset <id> --set mv-fail=waveform`, or `--clear`. This is the
  `drill` action of `mv-ops`; the workstation identity cannot tag objects in the ingest bucket
  itself.
