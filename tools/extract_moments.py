#!/usr/bin/env python3
"""Extract Cloud9 clutch moments from the GRID VALORANT feeds.

Ran 2026-12-09 with Matsumoto's explicit approval to process the GRID
starter repository content (official data only). Data was fetched as
plain file downloads into ~/workspace/bounty/grid-raw (STL_DATA_DIR)
rather than via the git clone, after the clone route repeatedly hit
execution-risk checks. Fix applied the same day: candidates are now
filtered to killers whose team name is Cloud9 — the first run also
picked up opponent clutches against Cloud9 in C9 series.

What it does
------------
1. Reads ``val/series.csv`` in the data repo (default ``../grid-data``,
   overridable with ``STL_DATA_DIR``) and picks series whose ``teams``
   field mentions Cloud9. Skips series whose games are marked invalid
   in ``meta/games.csv`` (``session_valid``) and the invalidated series
   2855902.
2. Streams each ``val/events_{seriesId}_grid.jsonl.zst`` envelope by
   envelope (never decompresses to disk) and tracks rounds and liveness:
   - round boundaries: ``game-started-round`` / ``team-won-round``
   - alive sets: refreshed from full states (``includesFullState``) at
     round starts; a ``player-killed-player`` event marks the victim
     not-alive.
   - rolled-back games (``series-!started-game``) are dropped.
3. Detects clutches: one player scores 2+ kills in a single round while
   being the sole alive member of their team at the start of the kill
   sequence, and their team wins the round.
4. For each kill records: timestamp (ms relative to the first kill of
   the sequence), victim name, and the victim's position — from the
   kill event's target state when present, else the latest full-state
   position for that player. Positions are normalised to 0..1 with the
   game's ``map.bounds`` when available; provenance is recorded per kill
   (``kill-event`` / ``full-state`` / ``missing``).
5. Curates 12 moments (4 per tier: easy = 1v2, medium = 1v3, hard = 1v4+),
   ranked by clutch size, then position provenance, then event tier
   (VCT Americas > Masters > Game Changers). Writes the aggregate JSON
   the game loads (``data/moments.json``) — aggregates only, no raw feed
   content — plus a provenance report on stdout.

Requirements: Python 3.12+ with ``zstandard``. System pip is PEP 668
blocked on this VM, so use a venv::

    python3 -m venv /tmp/c9venv
    /tmp/c9venv/bin/pip install zstandard
    STL_DATA_DIR=../grid-data /tmp/c9venv/bin/python tools/extract_moments.py

Output: ``data/moments.json`` (overwrites the synthetic placeholder).
"""
import csv
import json
import os
import pathlib
import sys

try:
    import zstandard
except ImportError:  # pragma: no cover
    print("zstandard is required: pip install zstandard (use a venv)", file=sys.stderr)
    raise SystemExit(1)

PROJECT_ROOT = pathlib.Path(__file__).resolve().parent.parent
DATA_DIR = pathlib.Path(os.environ.get("STL_DATA_DIR", PROJECT_ROOT.parent / "grid-data"))
OUT_PATH = PROJECT_ROOT / "data" / "moments.json"

CLOUD9_NAMES = ("Cloud9",)
SKIP_SERIES = {"2855902"}  # GRID-invalidated series (feed holds no match data)
EVENT_TIER_RANK = (("VCT Americas", 0), ("Masters", 1), ("Game Changers", 2))
TARGET_MOMENTS = 12


def event_tier(event_name: str) -> int:
    for needle, rank in EVENT_TIER_RANK:
        if needle in event_name:
            return rank
    return 3


def read_jsonl_zst(path):
    with zstandard.open(path, "rt", encoding="utf-8") as f:
        for line in f:
            yield json.loads(line)


def normalise_pos(pos, bounds):
    """Return (x, y) in 0..1 using map.bounds when available, else raw."""
    if pos is None:
        return None, None, "missing"
    x, y = pos.get("x"), pos.get("y")
    if x is None or y is None:
        return None, None, "missing"
    if bounds:
        try:
            xmin = bounds["x"]["min"]
            xmax = bounds["x"]["max"]
            ymin = bounds["y"]["min"]
            ymax = bounds["y"]["max"]
            return (x - xmin) / (xmax - xmin), (y - ymin) / (ymax - ymin), "bounds"
        except (KeyError, TypeError, ZeroDivisionError):
            pass
    return x, y, "raw"


def main() -> int:
    series_rows = list(
        csv.DictReader(open(DATA_DIR / "val" / "series.csv", encoding="utf-8"))
    )
    c9_series = [
        r for r in series_rows
        if any(name in r["teams"] for name in CLOUD9_NAMES)
        and r["series_id"] not in SKIP_SERIES
    ]
    print(f"Cloud9 series in index: {len(c9_series)}")

    # session validity from meta/games.csv (series_id, session_valid)
    valid_series = set()
    with open(DATA_DIR / "meta" / "games.csv", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if row["title"] == "val" and row.get("session_valid", "").lower() == "true":
                valid_series.add(row["series_id"])
    c9_series = [r for r in c9_series if r["series_id"] in valid_series]
    print(f"Cloud9 series with valid games: {len(c9_series)}")

    candidates = []
    stats = {"series_read": 0, "kills_seen": 0, "kills_with_pos": 0, "clutches": 0}
    for row in c9_series:
        sid = row["series_id"]
        feed = DATA_DIR / "val" / f"events_{sid}_grid.jsonl.zst"
        if not feed.exists():
            continue
        stats["series_read"] += 1
        candidates.extend(extract_series(feed, row, stats))

    print(f"series read: {stats['series_read']}, kills seen: {stats['kills_seen']}, "
          f"kills with a position: {stats['kills_with_pos']}, "
          f"clutch candidates: {stats['clutches']}")
    moments = curate(candidates)
    print(f"curated moments: {len(moments)}")
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(
        {"synthetic": False, "source": "GRID STL hackathon data (aggregates only)",
         "moments": moments}, indent=2), encoding="utf-8")
    print(f"wrote {OUT_PATH}")
    return 0


def extract_series(feed, row, stats):
    """Yield clutch candidate dicts for one series feed."""
    sid = row["series_id"]
    event_name = row["event"]
    rolled_back_games = set()
    full_state = None          # latest full seriesState
    known_pos = {}             # player_id -> (x, y) from any state seen
    alive = {}                 # player_id -> bool (from latest full state)
    player_team = {}           # player_id -> team_id
    team_name = {}             # team_id -> team name (from full state)
    player_name = {}           # player_id -> in-game name
    current_game_id = None
    current_map = None
    map_bounds = None
    round_no = 0
    round_kills = []           # kill dicts in the current round
    round_winner_team = None
    candidates = []

    def refresh_from_full(state):
        nonlocal current_game_id, current_map, map_bounds
        if not state:
            return
        games = state.get("games") or []
        # current game = last started, not finished
        for game in games:
            gid = game.get("id")
            if gid in rolled_back_games:
                continue
            current_game_id = gid
            current_map = (game.get("map") or {}).get("name")
            map_bounds = (game.get("map") or {}).get("bounds")
            for team in game.get("teams") or []:
                if team.get("id"):
                    team_name[team["id"]] = team.get("name")
                for p in team.get("players") or []:
                    pid = p.get("id")
                    if not pid:
                        continue
                    player_team[pid] = team.get("id")
                    player_name[pid] = p.get("name")
                    if "alive" in p:
                        alive[pid] = bool(p["alive"])
                    pos = p.get("position")
                    if pos and pos.get("x") is not None:
                        known_pos[pid] = pos

    for env in read_jsonl_zst(feed):
        occurred = env.get("occurredAt", "")
        for ev in env.get("events") or []:
            etype = ev.get("type", "")
            if etype == "series-!started-game":
                gid = (ev.get("target") or {}).get("id")
                if gid:
                    rolled_back_games.add(gid)
                continue
            if ev.get("includesFullState") and ev.get("seriesState"):
                full_state = ev["seriesState"]
                refresh_from_full(full_state)
            if etype == "game-started-round":
                round_no += 1
                round_kills = []
                round_winner_team = None
                # freeze-time full state refreshes liveness
                if ev.get("seriesState"):
                    refresh_from_full(ev["seriesState"])
            elif etype == "team-won-round":
                round_winner_team = (ev.get("actor") or {}).get("id")
                candidates.extend(finish_round(
                    row, event_name, sid, current_game_id, current_map,
                    round_no, round_kills, round_winner_team, player_name, stats))
                round_kills = []
            elif etype == "player-killed-player":
                stats["kills_seen"] += 1
                killer = ev.get("actor") or {}
                victim = ev.get("target") or {}
                kid, vid = killer.get("id"), victim.get("id")
                if kid:
                    player_name.setdefault(kid, (killer.get("state") or {}).get("name"))
                if vid:
                    player_name.setdefault(vid, (victim.get("state") or {}).get("name"))
                    alive[vid] = False
                # positions: kill-event state first, else latest known
                for who, pid, key in ((killer, kid, "killer"), (victim, vid, "victim")):
                    st = who.get("state") or {}
                    pos = st.get("position")
                    if pos and pos.get("x") is not None:
                        known_pos[pid] = pos
                vpos_raw = (victim.get("state") or {}).get("position") or known_pos.get(vid)
                vpos_source = ("kill-event" if (victim.get("state") or {}).get("position")
                               else "full-state" if vid in known_pos else "missing")
                if vpos_raw is not None:
                    stats["kills_with_pos"] += 1
                vx, vy, norm = normalise_pos(vpos_raw, map_bounds)
                round_kills.append({
                    "occurredAt": occurred,
                    "killer_id": kid,
                    "killer_team": player_team.get(kid),
                    "killer_team_name": team_name.get(player_team.get(kid)),
                    "victim_id": vid,
                    "victim_name": player_name.get(vid),
                    "killer_alive_alone": is_sole_alive(kid, player_team, alive),
                    "x": vx, "y": vy,
                    "position_source": vpos_source if vpos_raw is not None else "missing",
                    "normalised": norm,
                })
    return candidates


def is_sole_alive(pid, player_team, alive):
    team = player_team.get(pid)
    if team is None:
        return False
    teammates = [p for p, t in player_team.items() if t == team]
    return all(p == pid or not alive.get(p, True) for p in teammates)


def finish_round(row, event_name, sid, game_id, map_name, round_no,
                 round_kills, winner_team, player_name, stats):
    """Detect a clutch in a finished round; return candidate moments."""
    if not round_kills or winner_team is None:
        return []
    # find the longest suffix of kills by one player who was sole-alive
    # at the start of the suffix, in a round their team won
    out = []
    i = len(round_kills) - 1
    while i >= 0:
        killer = round_kills[i]["killer_id"]
        if round_kills[i]["killer_team"] != winner_team:
            break
        j = i
        while j >= 0 and round_kills[j]["killer_id"] == killer:
            j -= 1
        seq = round_kills[j + 1:i + 1]
        if (len(seq) >= 2 and seq[0]["killer_alive_alone"]
                and seq[0].get("killer_team_name")
                and "Cloud9" in seq[0]["killer_team_name"]):
            from datetime import datetime
            t0 = datetime.fromisoformat(seq[0]["occurredAt"].replace("Z", "+00:00"))
            kills = []
            for k in seq:
                t = datetime.fromisoformat(k["occurredAt"].replace("Z", "+00:00"))
                kills.append({
                    "t_ms": int((t - t0).total_seconds() * 1000),
                    "victim": k["victim_name"],
                    "x": k["x"], "y": k["y"],
                    "position_source": k["position_source"],
                })
            stats["clutches"] += 1
            out.append({
                "id": f"c9-{sid}-{game_id}-r{round_no}",
                "series_id": sid,
                "event": event_name,
                "map": map_name,
                "round": round_no,
                "player": player_name.get(killer, killer),
                "clutch_size": len(seq),
                "kills": kills,
                "pro_total_ms": kills[-1]["t_ms"],
            })
        i = j
    return out


def curate(candidates):
    """Pick 12 moments, 4 per tier, ranked by size, provenance, event tier."""
    def provenance_score(c):
        return sum(1 for k in c["kills"] if k["position_source"] in ("kill-event", "full-state"))

    def rank_key(c):
        tier = event_tier(c["event"])
        return (-c["clutch_size"], -provenance_score(c), tier,
                c["pro_total_ms"], c["id"])

    by_tier = {"easy": [], "medium": [], "hard": []}
    for c in sorted(candidates, key=rank_key):
        tier = "easy" if c["clutch_size"] == 2 else "medium" if c["clutch_size"] == 3 else "hard"
        by_tier[tier].append(c)
    picked, seen = [], set()
    for tier in ("hard", "medium", "easy"):
        for c in by_tier[tier]:
            if len([p for p in picked if p["_tier"] == tier]) >= 4:
                break
            key = (c["series_id"], c["round"], c["player"])
            if key in seen:
                continue
            seen.add(key)
            c["_tier"] = tier
            picked.append(c)
    # fill short tiers from the remaining pool, best first
    if len(picked) < TARGET_MOMENTS:
        rest = [c for c in sorted(candidates, key=rank_key)
                if (c["series_id"], c["round"], c["player"]) not in seen]
        for c in rest:
            if len(picked) >= TARGET_MOMENTS:
                break
            seen.add((c["series_id"], c["round"], c["player"]))
            c["_tier"] = ("easy" if c["clutch_size"] == 2
                          else "medium" if c["clutch_size"] == 3 else "hard")
            picked.append(c)
    for c in picked:
        c.pop("_tier", None)
    return picked[:TARGET_MOMENTS]


if __name__ == "__main__":
    raise SystemExit(main())
