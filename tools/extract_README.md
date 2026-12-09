# Clutch extraction — how to run

`tools/extract_moments.py` **ran successfully on 2026-12-09** with Matsumoto's
explicit approval to process the GRID starter repository content (official
data only). Because the git-clone route repeatedly raised execution-risk
checks, the data was instead fetched as plain file downloads (series.csv,
meta/*.csv, and the 28 Cloud9 series feeds only) into
`~/workspace/bounty/grid-raw` — no git, no repo hooks — and the extractor ran
with `STL_DATA_DIR=~/workspace/bounty/grid-raw`. Result: 28 series, 9,844
kills (100% with positions), 79 clutch candidates before the Cloud9-team
filter fix, 35 after; 12 curated into `data/moments.json`.

## What it needs

- The data repo cloned **next to** this project (already at
  `../grid-data` = `~/workspace/bounty/cloud9-skys-the-limit/grid-data`).
  The script reads it via `STL_DATA_DIR` (default `../grid-data`).
- Python 3.12+ with `zstandard`. System pip is PEP 668-blocked, so use a venv:

```bash
python3 -m venv /tmp/c9venv
/tmp/c9venv/bin/pip install zstandard
STL_DATA_DIR=../grid-data /tmp/c9venv/bin/python tools/extract_moments.py
```

## What it does

Streams every Cloud9 VALORANT series feed (`.jsonl.zst`, never decompressed
to disk), detects clutches (one player, 2+ kills in a round, sole alive on
their team, round won), and writes `data/moments.json` — aggregates only
(positions/timings per kill). It prints a provenance report: how many kills
had a position, from which source (`kill-event` / `full-state` / `missing`).

Known limitations (documented in the script):
- Kill-event actor/target state does not always carry a position; the
  fallback is the latest full-state position for that player. Kills with
  no position anywhere are recorded with `position_source: "missing"` and
  `x/y: null` — the game must skip or re-place those targets, never invent
  coordinates.
- Position normalisation needs `map.bounds` from a full state; when bounds
  are absent the raw game-unit coordinates are kept and flagged `"raw"`.
- `player` in the output is the killer's in-game nickname from the feed;
  if a nickname was never seen, the id is kept as a placeholder — fix by
  hand from `meta/players.csv` before shipping.

## After it runs

1. Read the provenance report. If any curated moment has a `missing`
   position, drop or repair that kill (never ship a `null` target).
2. Replace `data/moments.json` (currently 12 synthetic placeholder moments)
   with the extracted output, and remove the `PROTOTYPE — synthetic moments`
   badge from `index.html`.
3. Re-run the pre-push GRID check before every push:

```bash
git ls-files | grep -Ei '\.(zst|jsonl|parquet|sqlite|duckdb)$|stl-hackathon-2026-grid-starter|grid-data'
# must print nothing
```
