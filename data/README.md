# data/ — real-world inputs

Everything in this folder comes from the real world, not from a simulation.
Nothing here may be invented. If a value is not measured yet, it is marked as a
placeholder in the file itself.

| Folder    | What goes here                                                        | In git? | Filled in |
|-----------|-----------------------------------------------------------------------|---------|-----------|
| `osm/`    | The frozen OpenStreetMap snapshot of downtown DeLand, plus its provenance file (`.meta.json`: source, download time, fingerprint) | yes | M1 |
| `counts/` | Traffic counts as CSV: FDOT counts and your own video counts; `counts/hand_tally/` holds your hand counts that check the automatic ones | yes | M2, M6 |
| `videos/` | Your intersection videos (only the filming guide `README.md` is committed) | **no** | M6 |
| `video_setup/` | One JSON file per video: its counting lines (pixels) and the time of its first frame | yes | M6 |
| `events/` | The size of a big Stetson event (M5; still a PLACEHOLDER) | yes | M5 |

Why videos are not committed: they are large, and they can show faces and
licence plates. Only the aggregated counts (numbers, no images) are published.

OpenStreetMap data is © OpenStreetMap contributors and is available under the
Open Database License (ODbL). The attribution is repeated in the main README.
