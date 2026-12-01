"""Targeted diagnostic analyses on top of Arccos + GC3 data.

Four functions, one per analysis the Targeted_Diagnostics notebook drives:

  approach_band_deepdive(data, lo=125, hi=150)
      Slice approach shots in a yardage band, summarise by club / lie / wind.
      Default window targets the 125-150 yd leak found in earlier analysis.

  putt_make_by_distance(data, bands=...)
      Make-% per putt-distance band, with shot count and Tour benchmark.
      First-putt-only: subsequent putts on the same hole are excluded so
      tap-ins don't inflate the short-band numbers.

  lie_penalty_matrix(data)
      Per-club Smart Distance by lie (tee / fairway / rough / sand). Derived
      from clubs.csv terrain columns. Shows what missing the fairway costs.

  twin_oaks_hole_heatmap(data, course_name="Twin Oaks GC")
      Per-hole average score-to-par and SG contribution at your most-played
      course. Identifies nemesis holes vs scoring opportunities.

  range_vs_course_7i(data, gc3)
      Compare GC3 range 7-iron distribution to on-course 7-iron from Arccos.

  range_vs_course(data, club_map, gc3, smash_floor)
      Generalised best-shots vs course comparison across any clubs.
      Defines "best shots" as solid-contact shots (smash ≥ floor) and
      compares their p80 carry to Arccos on-course median/p80.

  green_miss_direction(data, recent_n=10)
      Arccos' own missed-green side shares (short/long/left/right): overall,
      recent vs earlier, and per course.

  approach_depth(data, min_start_yd=50, reach_margin_yd=10)
      Per-shot GPS depth (short/long of pin) and lateral error for approaches
      going for the green, by club / distance band / lie. Splits each miss
      into club choice (Smart Distance vs yardage) and strike (distance
      travelled vs Smart Distance).

All functions return DataFrames sized for direct display in a notebook.
Plotting is left to the caller so the diagnostics module stays render-free.
"""
from __future__ import annotations

import glob
import re
from pathlib import Path

import numpy as np
import pandas as pd

# arccos/diagnostics.py -> repo root is two levels up.
_REPO_ROOT = Path(__file__).resolve().parent.parent
_DEFAULT_GC3_GLOB = str(_REPO_ROOT / "data" / "sessions" / "session_summary*.csv")

# Roughly PGA Tour averages for make %, used as the benchmark overlay in
# putt_make_by_distance. Source: Mark Broadie published putting stats.
TOUR_MAKE_PCT = {
    "0-3 ft": 99, "3-5 ft": 88, "5-8 ft": 58, "8-12 ft": 33,
    "12-18 ft": 17, "18-25 ft": 8, "25-35 ft": 4, "35+ ft": 2,
}
PUTT_BAND_BINS = [0, 3, 5, 8, 12, 18, 25, 35, 999]
PUTT_BAND_LABELS = list(TOUR_MAKE_PCT.keys())


def approach_band_deepdive(data, lo: float = 125, hi: float = 150) -> dict:
    """Slice approach shots in [lo, hi] yd. Returns dict of summary tables."""
    s = data.shots_in_bag()
    s = s[(s["category_approx"] == "approach")
          & s["start_dist_to_pin_yd"].between(lo, hi)
          & s["sg_shot_approx"].notna()].copy()

    # Join round-level weather + map to display labels.
    bag = data.paired_bag.set_index("shots_csv_label")
    label_map = bag["label"].to_dict()
    s["display_club"] = s["club"].map(lambda c: label_map.get(c, c))

    rounds_weather = data.rounds[["round_id", "wind_mph", "wind_dir", "temp_f"]]
    s = s.merge(rounds_weather, on="round_id", how="left")

    # By club
    by_club = (s.groupby("display_club")
               .agg(shots=("sg_shot_approx", "size"),
                    avg_sg=("sg_shot_approx", "mean"),
                    median_proximity_ft=("end_dist_to_pin_yd",
                                         lambda x: x.median() * 3))
               .round(2).sort_values("shots", ascending=False))

    # By lie
    by_lie = (s.groupby("lie_approx")
              .agg(shots=("sg_shot_approx", "size"),
                   avg_sg=("sg_shot_approx", "mean"))
              .round(2).sort_values("shots", ascending=False))

    # By wind bucket
    s["wind_bucket"] = pd.cut(s["wind_mph"], bins=[0, 5, 10, 15, 99],
                              labels=["calm <5", "5-10", "10-15", "15+"],
                              include_lowest=True)
    by_wind = (s.groupby("wind_bucket", observed=True)
               .agg(shots=("sg_shot_approx", "size"),
                    avg_sg=("sg_shot_approx", "mean"))
               .round(2))

    return {
        "by_club": by_club,
        "by_lie": by_lie,
        "by_wind": by_wind,
        "n_total": len(s),
        "total_sg_lost": round(s["sg_shot_approx"].sum(), 1),
    }


def putt_make_by_distance(data) -> pd.DataFrame:
    """Make-% per first-putt distance band, vs PGA Tour benchmark."""
    s = data.shots
    putts = s[s["is_putt"].astype(bool)].copy()
    # Filter out Arccos's phantom 0-distance "putts" — these are logging
    # artifacts where the ball was already at the hole; they distort the
    # short-putt make-% calculation.
    putts = putts[putts["start_dist_to_pin_yd"] > 0.2]
    # Keep first putt per (round, hole) only — distance to pin at start.
    first = (putts.sort_values(["round_id", "hole_id", "shot_num"])
             .groupby(["round_id", "hole_id"]).first().reset_index())
    # Putt distance is measured in feet in Arccos (start_dist_to_pin_yd
    # holds yards; convert by ×3).
    first["distance_ft"] = first["start_dist_to_pin_yd"] * 3
    first["band"] = pd.cut(first["distance_ft"], bins=PUTT_BAND_BINS,
                           labels=PUTT_BAND_LABELS, right=False)

    # A first putt is "made" iff it's the only putt on the hole.
    putts_per_hole = (putts.groupby(["round_id", "hole_id"])["shot_num"].count()
                     .reset_index().rename(columns={"shot_num": "n_putts"}))
    first = first.merge(putts_per_hole, on=["round_id", "hole_id"])
    first["made"] = (first["n_putts"] == 1).astype(int)

    summary = (first.groupby("band", observed=True)
               .agg(attempts=("made", "size"),
                    makes=("made", "sum"))
               .reset_index())
    summary["band"] = summary["band"].astype(str)  # drop categorical for arithmetic
    summary["make_pct"] = (summary["makes"] / summary["attempts"] * 100).round(1)
    summary["tour_pct"] = summary["band"].map(TOUR_MAKE_PCT)
    summary["gap_vs_tour"] = (summary["make_pct"] - summary["tour_pct"]).round(1)
    return summary


def lie_penalty_matrix(data) -> pd.DataFrame:
    """Per-club Smart Distance by lie. Penalty = lie distance - fairway distance.

    Pulls from clubs.csv terrain columns, filtered to currently-paired clubs.
    Clubs that share a label (only with an older clubs.csv lacking
    `club_type`, where every wedge reads "Wedge") get their Smart Distance
    appended so they stay distinguishable.
    """
    paired_ids = set(data.paired_bag["shots_csv_label"].dropna().tolist())
    c = data.clubs[data.clubs["club"].isin(paired_ids)].copy()

    cols = ["tee_yd", "fairway_yd", "rough_yd", "sand_yd"]
    have = [col for col in cols if col in c.columns]

    # Build display label. For unique club labels, use the bag's friendly
    # label. For shared labels (the 3 wedges), append smart_distance so
    # they're distinguishable.
    bag_counts = data.paired_bag["shots_csv_label"].value_counts()
    label_lookup = data.paired_bag.drop_duplicates(
        "shots_csv_label", keep="first").set_index("shots_csv_label")["label"]

    def _display(row):
        lbl = row["club"]
        friendly = label_lookup.get(lbl, lbl)
        if bag_counts.get(lbl, 0) > 1:
            sd = row.get("smart_distance_yd")
            return f"{friendly} ({sd:.0f} yd)" if pd.notna(sd) else friendly
        return friendly

    c["display_club"] = c.apply(_display, axis=1)

    # For non-duplicate labels, keep only the highest-usage row (in case
    # the puller emitted multiple sensor rows). For duplicates (wedges),
    # keep all rows since each row is a distinct sensor.
    c = c.sort_values("usage_count", ascending=False)
    c["is_dup_label"] = c["club"].map(bag_counts).fillna(0) > 1
    unique_rows = c[~c["is_dup_label"]].drop_duplicates("club", keep="first")
    dup_rows = c[c["is_dup_label"]].drop_duplicates("display_club", keep="first")
    c = pd.concat([unique_rows, dup_rows])

    out = c[["display_club"] + have + ["usage_count"]].copy()
    out = out.rename(columns={
        "tee_yd": "From tee (yd)",
        "fairway_yd": "From fairway (yd)",
        "rough_yd": "From rough (yd)",
        "sand_yd": "From sand (yd)",
        "usage_count": "n shots",
    })
    if "From fairway (yd)" in out.columns and "From rough (yd)" in out.columns:
        out["Rough penalty (yd)"] = (out["From fairway (yd)"]
                                     - out["From rough (yd)"]).round(0)
    return out.sort_values("From tee (yd)", ascending=False, na_position="last")


def _signed(val: str | float) -> float | None:
    """Parse GC3 direction-suffixed values like '27.1 R' -> +27.1, '1.2 L' -> -1.2."""
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return None
    s = str(val).strip()
    m = re.match(r"(-?\d+\.?\d*)\s*([RL]?)", s)
    if not m:
        return None
    num = float(m.group(1))
    if m.group(2) == "L":
        num = -num
    return num


def load_gc3_sessions(pattern: str | None = None) -> pd.DataFrame:
    """Load all GC3 session CSVs into a unified DataFrame.

    Default location: data/sessions/ at the repo root. Override with the
    `pattern` argument to point elsewhere.

    Each CSV has 2 header rows (golfer name + club tag), so we skip them.
    Direction-suffixed numeric columns (Offline, Curve, Launch Direction,
    Side Spin) are parsed into signed floats: Right = +, Left = −.
    """
    if pattern is None:
        pattern = _DEFAULT_GC3_GLOB
    files = sorted(glob.glob(pattern))
    if not files:
        return pd.DataFrame()
    frames = []
    for f in files:
        try:
            # FSX export format: line 1 = golfer name + "Shot Analysis",
            # line 2 = blank, line 3 = "<club>,", line 4 = column headers,
            # line 5+ = data. Header row has a leading empty cell for shot
            # number, which produces an "Unnamed: 0" column.
            df = pd.read_csv(f, skiprows=3)
            df = df.loc[:, ~df.columns.str.startswith("Unnamed")]
            df["__session_file"] = f
            frames.append(df)
        except Exception:
            continue
    if not frames:
        return pd.DataFrame()
    gc = pd.concat(frames, ignore_index=True)
    # Parse direction-suffixed columns into signed floats.
    for col in ("Offline", "Curve", "Launch Direction", "Side Spin"):
        if col in gc.columns:
            gc[col + "_signed"] = gc[col].apply(_signed)
    return gc


def range_vs_course_7i(data, gc3: pd.DataFrame | None = None) -> dict:
    """Compare GC3 range 7-iron distribution to on-course 7-iron from Arccos.

    Returns a dict with stats and the raw distributions ready for plotting.

    Important: GC3 'Carry' is launch-monitor carry distance (no roll).
    Arccos 'shot_distance_yd' is on-course TOTAL distance (carry + roll).
    For irons, roll is typically 5-10 yd; the model-comparable column is
    GC3 'Total' rather than 'Carry'. Both are reported below.
    """
    if gc3 is None:
        gc3 = load_gc3_sessions()

    gc3_carry = gc3["Carry"].dropna() if not gc3.empty else pd.Series([], dtype=float)
    gc3_total = gc3["Total"].dropna() if not gc3.empty else pd.Series([], dtype=float)
    gc3_offline = (gc3["Offline_signed"].dropna()
                   if "Offline_signed" in gc3.columns else pd.Series([], dtype=float))

    # Arccos 7-iron shots — current bag only, recent rounds.
    s = data.shots_in_bag()
    arc_7i = s[(s["club"] == "7 Iron") & (s["shot_distance_yd"] > 0)
               & ~s["is_putt"].astype(bool)]
    arc_dist = arc_7i["shot_distance_yd"].dropna()

    def _stats(series: pd.Series, label: str) -> dict:
        if series.empty:
            return {"label": label, "n": 0}
        return {
            "label": label,
            "n": int(len(series)),
            "mean": round(series.mean(), 1),
            "std": round(series.std(), 1),
            "p20": round(series.quantile(0.2), 1),
            "median": round(series.median(), 1),
            "p80": round(series.quantile(0.8), 1),
            "min": round(series.min(), 1),
            "max": round(series.max(), 1),
        }

    return {
        "gc3_carry_stats": _stats(gc3_carry, "GC3 carry (yd, range, no roll)"),
        "gc3_total_stats": _stats(gc3_total, "GC3 total (yd, range, modeled roll)"),
        "arc_total_stats": _stats(arc_dist, "Arccos total (yd, course)"),
        "gc3_offline_stats": _stats(gc3_offline, "GC3 offline (yd, +R/-L)"),
        "gc3_carry": gc3_carry,
        "gc3_total": gc3_total,
        "gc3_offline": gc3_offline,
        "arc_total": arc_dist,
    }


def range_vs_course(
    data,
    club_map: dict | None = None,
    gc3: pd.DataFrame | None = None,
    smash_floor: dict | None = None,
) -> dict:
    """Compare GC3 best shots to on-course Arccos actuals for any set of clubs.

    "Best shots" = solid-contact shots (smash ≥ smash_floor) from GC3 sessions.
    Captures what the golfer CAN do vs what they typically produce on course.

    Parameters
    ----------
    club_map : {GC3 label → Arccos club name}, e.g.
               {'Dr': 'Driver', '5i': '5 Iron', '7i': '7 Iron'}
               Defaults to all clubs present in GC3 sessions that have
               an Arccos counterpart.
    gc3 : pre-loaded GC3 DataFrame (calls load_gc3_sessions() if None).
    smash_floor : {GC3 label → float} minimum smash factor for "solid contact".
                  Defaults: Driver 1.30, irons 1.25. Shots below the floor are
                  counted separately as "mishits" but excluded from the best-shot
                  comparison so a single popup doesn't drag down the pool.

    Returns
    -------
    dict keyed by GC3 label, each value is a sub-dict:
        arc_club          : Arccos club string
        smash_threshold   : float applied
        n_all / n_solid / n_mishit : shot counts
        gc3_all           : _stats dict for all GC3 carry values
        gc3_solid_carry   : _stats dict for solid-contact GC3 carry
        arc_total         : _stats dict for Arccos on-course total distance
        gap_p50           : GC3 solid p50 carry − Arccos p50 total
        gap_p80           : GC3 solid p80 carry − Arccos p80 total
        potential_note    : human-readable verdict
        _gc3_all_series / _gc3_solid_series / _arc_series : raw pd.Series for plotting
    """
    if gc3 is None:
        gc3 = load_gc3_sessions()

    _DEFAULT_MAP = {
        "Dr":  "Driver",
        "5i":  "5 Iron",
        "6i":  "6 Iron",
        "7i":  "7 Iron",
        "8i":  "8 Iron",
        "9i":  "9 Iron",
        "PW":  "Pitching Wedge",
    }
    if club_map is None:
        available = set(gc3["Club"].unique()) if not gc3.empty else set()
        club_map = {k: v for k, v in _DEFAULT_MAP.items() if k in available}

    _DEFAULT_SMASH = {"Dr": 1.30, "default": 1.25}
    if smash_floor:
        _DEFAULT_SMASH.update(smash_floor)

    s = data.shots_in_bag()

    def _stats(series: pd.Series, label: str) -> dict:
        if series.empty:
            return {"label": label, "n": 0}
        return {
            "label": label,
            "n": int(len(series)),
            "mean": round(series.mean(), 1),
            "std": round(series.std(), 1),
            "p20": round(series.quantile(0.20), 1),
            "p50": round(series.quantile(0.50), 1),
            "p80": round(series.quantile(0.80), 1),
            "min": round(series.min(), 1),
            "max": round(series.max(), 1),
        }

    results = {}

    for gc3_club, arc_club in club_map.items():
        club_gc3 = gc3[gc3["Club"] == gc3_club].copy()
        if club_gc3.empty:
            continue

        threshold = _DEFAULT_SMASH.get(gc3_club, _DEFAULT_SMASH["default"])

        has_smash = "Smash Factor" in club_gc3.columns
        solid_mask = (club_gc3["Smash Factor"] >= threshold) if has_smash else pd.Series(True, index=club_gc3.index)

        gc3_all_carry    = club_gc3["Carry"].dropna()
        gc3_solid_carry  = club_gc3.loc[solid_mask, "Carry"].dropna()
        gc3_mishit_carry = club_gc3.loc[~solid_mask, "Carry"].dropna() if has_smash else pd.Series(dtype=float)

        arc_shots = s[
            (s["club"] == arc_club)
            & (s["shot_distance_yd"] > 30)
            & ~s["is_putt"].astype(bool)
        ]
        arc_dist = arc_shots["shot_distance_yd"].dropna()

        # Gap: GC3 solid carry vs Arccos course total.
        # On-course total ≈ carry + roll. For a like-for-like comparison we note
        # that GC3 "Carry" understates on-course total by ~8-10 yd (irons) or
        # ~20-25 yd (driver) under typical fairway conditions.
        # We report the raw gap (which will be negative for irons) so the caller
        # can apply their own roll estimate if desired.
        g50 = round(gc3_solid_carry.quantile(0.50) - arc_dist.quantile(0.50), 1) if (len(gc3_solid_carry) and len(arc_dist)) else None
        g80 = round(gc3_solid_carry.quantile(0.80) - arc_dist.quantile(0.80), 1) if (len(gc3_solid_carry) and len(arc_dist)) else None

        if g50 is not None:
            is_driver = gc3_club in ("Dr", "Driver")
            roll_adj = 22 if is_driver else 8
            adj_gap = round(gc3_solid_carry.quantile(0.50) + roll_adj - arc_dist.quantile(0.50), 1)
            if adj_gap > 10:
                note = f"⚠️  Potential gap: +{adj_gap} yd vs course median — range carry + roll exceeds on-course average. Improvement possible."
            elif adj_gap > 0:
                note = f"✅ On track: +{adj_gap} yd vs course median — range translates well to course."
            else:
                note = f"✅ On-course distance matches or exceeds range ({adj_gap} yd) — course conditions or shot selection may differ."
        else:
            note = "Insufficient data for comparison."

        results[gc3_club] = {
            "arc_club": arc_club,
            "smash_threshold": threshold,
            "n_all": int(len(gc3_all_carry)),
            "n_solid": int(len(gc3_solid_carry)),
            "n_mishit": int(len(gc3_mishit_carry)),
            "gc3_all": _stats(gc3_all_carry, f"GC3 all shots — carry (yd)"),
            "gc3_solid_carry": _stats(gc3_solid_carry, f"GC3 solid contact (smash≥{threshold}) — carry (yd)"),
            "arc_total": _stats(arc_dist, f"Arccos on-course total (yd)"),
            "gap_p50": g50,
            "gap_p80": g80,
            "potential_note": note,
            "_gc3_all_series": gc3_all_carry,
            "_gc3_solid_series": gc3_solid_carry,
            "_arc_series": arc_dist,
        }

    return results


def twin_oaks_hole_heatmap(data, course_name: str = "Twin Oaks GC") -> pd.DataFrame:
    """Per-hole avg score-to-par + SG contribution at your most-played course.

    Pulls from data.round_dash[rid]['overall']['holeScores'] across all
    rounds matching the course name. holes.csv would also work but the
    dash data is per-round which makes the average easier to compute.
    """
    rounds_at_course = data.rounds[
        data.rounds["course"].fillna("").str.contains(course_name, case=False, regex=False)
    ]
    rids = rounds_at_course["round_id"].tolist()

    rows = []
    for rid in rids:
        dash = data.round_dash.get(int(rid)) or data.round_dash.get(rid)
        if not dash:
            continue
        for hs in dash.get("overall", {}).get("holeScores", []) or []:
            rows.append({
                "round_id": rid,
                "hole_id": hs.get("holeId"),
                "par": hs.get("par"),
                "shots": hs.get("noOfShots"),
                "net_score": hs.get("netScore"),  # score relative to par
            })
    if not rows:
        return pd.DataFrame()

    df = pd.DataFrame(rows)
    summary = (df.groupby("hole_id")
               .agg(rounds=("round_id", "nunique"),
                    par=("par", "first"),
                    avg_to_par=("net_score", "mean"),
                    median_to_par=("net_score", "median"),
                    bogey_or_worse_pct=("net_score", lambda x: (x >= 1).mean() * 100),
                    double_or_worse_pct=("net_score", lambda x: (x >= 2).mean() * 100),
                    par_or_better_pct=("net_score", lambda x: (x <= 0).mean() * 100),
                    worst_to_par=("net_score", "max"),
                    best_to_par=("net_score", "min"))
               .round(1).sort_index())
    # Rank by both average AND median+frequency so we can flag holes where
    # the average understates the typical pain (occasional par drags it down
    # while most rounds are double-bogey or worse — see hole 3 vs hole 1).
    summary["avg_rank"] = summary["avg_to_par"].rank(ascending=False, method="min").astype(int)
    summary["double_rank"] = summary["double_or_worse_pct"].rank(ascending=False, method="min").astype(int)
    # Composite nemesis score: average of the two ranks (lower = worse hole).
    summary["nemesis_rank"] = ((summary["avg_rank"] + summary["double_rank"]) / 2).rank(method="min").astype(int)
    return summary


# ── Approach misses: short / long / left / right ────────────────────────────
_YD_PER_M = 1.0936133
_MISS_SIDES = ["short", "long", "left", "right"]
APPROACH_BANDS = [50, 75, 100, 125, 150, 175, 200, 999]
APPROACH_BAND_LABELS = ["50-75", "75-100", "100-125", "125-150",
                        "150-175", "175-200", "200+"]


def green_miss_direction(data, recent_n: int = 10) -> pd.DataFrame:
    """Arccos' own missed-green side counts (round_dash approach.gir *Raw).

    Rows: all rounds, the last `recent_n`, the rounds before those, then each
    course with >= 3 rounds. Side columns are % of missed greens.
    """
    r = data.rounds.sort_values("date")
    cols = [f"green_miss_{side}" for side in _MISS_SIDES]

    def row(sub: pd.DataFrame) -> dict:
        t = sub[cols].sum()
        n = int(t.sum())
        out = {"rounds": len(sub), "missed_greens": n}
        out.update({f"{side} %": round(100 * t[f"green_miss_{side}"] / n) if n else None
                    for side in _MISS_SIDES})
        return out

    rows = {"All rounds": row(r),
            f"Last {recent_n}": row(r.tail(recent_n)),
            f"Before last {recent_n}": row(r.iloc[:-recent_n])}
    for course, sub in r.groupby("course"):
        if len(sub) >= 3:
            rows[course] = row(sub)
    return pd.DataFrame.from_dict(rows, orient="index")


def approach_depth(data, min_start_yd: float = 50, reach_margin_yd: float = 10,
                   always_reach_yd: float = 100, min_shots: int = 10) -> dict:
    """Where approach shots finish relative to the pin, from shot GPS.

    depth_yd    past (+) or short (-) of the pin, along the start->pin line
    lateral_yd  right (+) or left (-) of that line

    Keeps approaches from >= min_start_yd that were going for the green, not
    laying up: anything inside always_reach_yd, or beyond it with the pin
    within the club's Smart Distance + reach_margin_yd.
    For clubs with a unique Smart Distance, depth splits exactly into
      club_choice = smart_distance - distance to pin
      strike      = distance travelled toward the pin - smart_distance
    Clubs that share a label get depth only. That only happens with an older
    shots.csv that lacks `club_type` (all wedges then read as "Wedge").
    """
    s = data.shots_in_bag()
    s = s[(s["category_approx"] == "approach")
          & (s["start_dist_to_pin_yd"] >= min_start_yd)]
    s = s.merge(data.holes[["round_id", "hole_id", "pin_lat", "pin_lng"]],
                on=["round_id", "hole_id"])
    s = s.dropna(subset=["start_lat", "start_lng", "end_lat", "end_lng",
                         "pin_lat", "pin_lng"]).copy()

    # Flat local frame centred on the pin, in yards (fine at hole scale).
    k = np.cos(np.radians(s["pin_lat"]))

    def xy(lat, lng):
        return ((lng - s["pin_lng"]) * 111_320 * k * _YD_PER_M,
                (lat - s["pin_lat"]) * 110_540 * _YD_PER_M)

    sx, sy = xy(s["start_lat"], s["start_lng"])
    ex, ey = xy(s["end_lat"], s["end_lng"])
    dist = np.hypot(sx, sy)
    ux, uy = -sx / dist, -sy / dist                 # unit vector start -> pin
    s["depth_yd"] = ex * ux + ey * uy
    s["lateral_yd"] = ex * uy - ey * ux

    bag = data.paired_bag
    labels = bag.drop_duplicates("shots_csv_label").set_index("shots_csv_label")["label"]
    unique_sd = (bag[~bag["shots_csv_label"].duplicated(keep=False)]
                 .set_index("shots_csv_label")["smart_distance_yd"])
    reach = bag.groupby("shots_csv_label")["smart_distance_yd"].max()
    candidates = s
    start = s["start_dist_to_pin_yd"]
    s = s[(start <= always_reach_yd)
          | (start <= s["club"].map(reach) + reach_margin_yd)].copy()

    s["display_club"] = s["club"].map(labels).fillna(s["club"])
    s["smart_distance_yd"] = s["club"].map(unique_sd)
    s["travel_yd"] = s["start_dist_to_pin_yd"] + s["depth_yd"]
    s["club_choice_yd"] = s["smart_distance_yd"] - s["start_dist_to_pin_yd"]
    s["strike_yd"] = s["travel_yd"] - s["smart_distance_yd"]
    s["band"] = pd.cut(s["start_dist_to_pin_yd"], APPROACH_BANDS,
                       labels=APPROACH_BAND_LABELS, right=False)

    def pct_short(x):
        return round(100 * (x < 0).mean())

    by_club = (s.groupby("display_club")
               .agg(shots=("depth_yd", "size"),
                    smart_distance_yd=("smart_distance_yd", "first"),
                    plays_as_yd=("travel_yd", "median"),
                    median_depth_yd=("depth_yd", "median"),
                    pct_short=("depth_yd", pct_short),
                    club_choice_yd=("club_choice_yd", "median"),
                    strike_yd=("strike_yd", "median"),
                    median_lateral_yd=("lateral_yd", "median")))
    by_club = (by_club[by_club["shots"] >= min_shots]
               .round(1)
               .sort_values("smart_distance_yd", ascending=False, na_position="last"))
    by_club.loc[by_club["smart_distance_yd"].isna(), "plays_as_yd"] = np.nan

    by_band = (s.groupby("band", observed=True)
               .agg(shots=("depth_yd", "size"),
                    median_depth_yd=("depth_yd", "median"),
                    pct_short=("depth_yd", pct_short),
                    median_lateral_yd=("lateral_yd", "median"),
                    median_proximity_yd=("end_dist_to_pin_yd", "median"))
               .round(1))

    by_lie = (s.dropna(subset=["strike_yd"]).groupby("lie_approx")
              .agg(shots=("strike_yd", "size"),
                   strike_yd=("strike_yd", "median"),
                   pct_short=("depth_yd", pct_short))
              .round(1).sort_values("shots", ascending=False))

    # Cross-check the geometry: classify every approach (layups included, as
    # Arccos counts every missed green) that finished > 12 yd from the pin by
    # its dominant miss axis, and compare with Arccos' own per-round counts.
    far = candidates[candidates["end_dist_to_pin_yd"] > 12]
    side = np.where(far["depth_yd"].abs() >= far["lateral_yd"].abs(),
                    np.where(far["depth_yd"] < 0, "short", "long"),
                    np.where(far["lateral_yd"] < 0, "left", "right"))
    gps = pd.Series(side).value_counts(normalize=True).reindex(_MISS_SIDES, fill_value=0)
    arc = green_miss_direction(data).loc["All rounds", [f"{x} %" for x in _MISS_SIDES]]
    validation = pd.DataFrame({"GPS, this analysis %": (100 * gps).round().values,
                               "Arccos green misses %": arc.values}, index=_MISS_SIDES)

    return {
        "shots": s,
        "by_club": by_club,
        "by_band": by_band,
        "by_lie": by_lie,
        "validation": validation,
        "n_total": len(s),
        "n_layups_excluded": len(candidates) - len(s),
        "median_depth_yd": round(s["depth_yd"].median(), 1),
        "pct_short": pct_short(s["depth_yd"]),
        "median_club_choice_yd": round(s["club_choice_yd"].median(), 1),
        "median_strike_yd": round(s["strike_yd"].median(), 1),
    }
