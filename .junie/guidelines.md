# Junie guidelines — C9 Clutch Replay

These are the standing conventions for AI-assisted work on this project.
Junie runs in JetBrains Rider on the developer workstation; sessions are
recorded in `AI_SHOWCASE.md` (Week 4 deliverable).

## Project facts

- Category 3 Event Mini Game for the Cloud9 x JetBrains: Sky's The Limit
  Hackathon 2026. Deadline 2027-01-13 04:00 JST.
- Stack: static HTML5/Canvas web game, no build step, deployed on Cloudflare
  Pages. Single-file `index.html` (HTML + CSS + JS) plus `assets/` and
  `data/moments.json`.
- Design system: `design-system/c9-clutch-replay/MASTER.md` + `tokens.css`
  (UI/UX Pro Max). Follow it before writing UI code. No shape-drawn in-game
  art — all visuals are generated-image assets in `assets/`.
- Differentiator: every round is a real Cloud9 clutch from official GRID data;
  the player's flick times are scored against the pro's recorded kill timings.

## Hard rules

- **Never commit GRID data.** No `.zst`, `.jsonl`, `.parquet`, `.sqlite` or
  `.duckdb` files, no `grid-data/` or `stl-hackathon-2026-grid-starter/`
  copies, no `meta/` copies. Only aggregates (`data/moments.json`) belong in
  the repo. Run the pre-push check before every push:
  `git ls-files | grep -Ei '\.(zst|jsonl|parquet|sqlite|duckdb)$|stl-hackathon-2026-grid-starter|grid-data'`
  — it must print nothing.
- **Original IP only.** Generic map labels ("Site A / Mid / Site B"). No Riot
  map, agent or weapon names, no Riot art. Cloud9 name and pro nicknames from
  the data are the only real identifiers.
- **No emojis as icons.** Inline SVG only. Buttons are real `<button>`s with
  visible focus states. Respect `prefers-reduced-motion`.
- **Booth-ready:** mouse-only controls, clean reset between players, works
  fully offline after load (no network calls during play).
- **Honesty:** never invent match data, player names or timings. Moments
  marked `synthetic: true` in `data/moments.json` are placeholders; real
  moments come only from `tools/extract_moments.py` output.
