# C9 Clutch Replay

A 60–90 second flick/reaction trainer for the **Cloud9 x JetBrains: Sky's The Limit
Hackathon 2026** (Category 3 — Event Mini Game).

**The idea:** every round is a real Cloud9 clutch reconstructed from official GRID
match data. Targets appear where the real enemies were, at the real inter-kill
intervals from the match feed — and your flick times are scored against the real
pro's recorded kill timings in a "You vs the Pro" panel.

- Mouse-only, no tutorial needed. One session under 90 seconds.
- Booth-ready: clean reset between players, fully offline after load
  (local leaderboard and booth mode land in Week 2).
- Original title, artwork and presentation. No Riot map, agent or weapon names,
  no Riot art. Not endorsed by Riot Games.

## Status — Week 1 (2026-12-09)

Playable one-round prototype: pick one of 12 clutch moments, flick the targets,
see your times against the pro's.

**Moments are synthetic placeholders for now.** The real GRID extraction
(`tools/extract_moments.py`) is written but not yet run — processing the GRID
starter repository needs an explicit go-ahead that is still pending. When it
runs, `data/moments.json` is replaced with real aggregates and the prototype
badge comes off. See `tools/extract_README.md`.

## Run it

Static site, no build step. Serve the project root:

```bash
python3 -m http.server 8000
# open http://localhost:8000
```

Live demo: deployed on Cloudflare Pages (URL in the repo About section once live).

## Project layout

```
index.html                  Game (single file: HTML + CSS + JS, Canvas)
assets/                     Generated-image assets (map, target sprite, cover)
data/moments.json           Clutch moments (aggregates: positions + timings)
design-system/              UI/UX Pro Max design system (tokens + MASTER.md)
tools/extract_moments.py    GRID clutch extractor (NOT RUN — needs approval)
tools/deploy-pages.py       Cloudflare Pages deploy (Direct Upload API)
.idea/                      JetBrains Rider project files
.junie/                     Junie guidelines
```

## Tools

- **IDE of record: JetBrains Rider** (`.idea/` committed as evidence; Junie
  guidelines in `.junie/`). Week 1 code was authored with Codex CLI on a
  headless VM; Junie / JetBrains Air sessions run on the developer workstation
  from Week 2 — the workflow story is recorded in `AI_SHOWCASE.md` (Week 4).
- **Design system:** UI/UX Pro Max (`design-system/c9-clutch-replay/MASTER.md`).
- **Data:** official GRID match data, licensed for this hackathon only.
  Never committed — see `.gitignore` and the pre-push check in
  `tools/extract_README.md`. Match data provided by GRID.

## Licence

MIT — see [LICENSE](LICENSE). Game art in `assets/` is original, generated for
this project.
