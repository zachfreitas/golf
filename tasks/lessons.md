# Lessons Learned

## 2026-07-10 — GC3 Notebook Cell Ordering Bug

**Issue:** `GC3_Golf_Analysis.ipynb` had cells 40–42 (which use the `comparison` variable) placed *before* cell 43 (which defines `comparison` by loading Arccos data and calling `range_vs_course`). Running the notebook caused a `NameError: name 'comparison' is not defined`.

**Fix:** Reordered cells via direct JSON manipulation — moved cells 44 (markdown header) and 43 (data loader) to before cells 40–42. Also stripped stale `execution_count` and `outputs` fields from markdown cells that were causing schema validation warnings on every run.

**How to avoid:** When adding new sections to a notebook that depend on data from another section, always place the data-loading cell *before* any cells that consume it. The "Range vs Course" section header and loader cell were appended at the end but the consuming cells were inserted mid-notebook.

## 2026-11-12 — Golf wrist terminology in swing notes

**Issue:** The 2026-10-26 phone swing notes said "lead wrist flat or slightly *cupped*". Cupped = extension, which is the exact fault Lesson 2 was fixing. The lesson notes correctly said "flat or slightly *flexed*".

**How to avoid:** Lead wrist: *cupped* = extended (bad at impact); *bowed* = flexed (target). Cross-check cue wording against the source lesson notes before handing over a condensed version.

## 2026-12-01 — Generic club labels: check raw ids and the bag first

**Issue:** I presented "Hybrid" as a club name and said the three wedges couldn't be told apart, because `shots.csv` labels them all "Wedge". The user corrected me: "Hybrid" is the 4H, and the app shows each wedge's loft. Every raw Arccos shot carries `clubType`/`clubId`; the puller's `CLUBTYPE` map was what collapsed them.

**How to avoid:** When a label looks generic ("Hybrid", "Wedge", "Club N"), check the raw round JSON for `clubType`/`clubId` and cross-reference `data/bag_inventory.csv` before presenting results or claiming a data limitation. Arccos itself sends no loft, so names come from `CLUBTYPE_OVERRIDES` in `arccos/loader.py`.

## 2026-12-23 — Verify bay-screen tile labels with physics, not position alone

**Issue:** Lessons 3–6 read the TrackMan bay screen with an assumed 8-column layout. The screen actually has 9 columns: col 0 (smash / dynamic loft) is usually hidden behind the golfer's body. Without it, row 2 cols 2–3 were labeled "AoA, face" when they are really face-to-path and AoA. The Lesson 6 gate-drill shot then looked impossible, so it was dismissed as "unreliable data on a toe hit", and a "toe gear effect" theory was built on the wrong face-to-path. The Lesson 4 "face −3.6" was really AoA.

**How to avoid:** Before using a decoded tile, check it against physics:
- smash = ball speed / club speed
- spin loft² ≈ (dyn loft − AoA)² + face-to-path²
- D-plane: spin axis ≈ atan(tan(F2P) / tan(spin loft))
- side ≈ carry · tan(launch dir) + curve

Count columns from the rightmost tile (club speed / side) using the tile spacing, rather than from the left edge. When a reading "doesn't make physical sense", suspect the labels before the data.
