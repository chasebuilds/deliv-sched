# deliv-sched

[![ci](https://github.com/chasebuilds/deliv-sched/actions/workflows/ci.yml/badge.svg)](https://github.com/chasebuilds/deliv-sched/actions/workflows/ci.yml)

deliv-sched is a small, dependency-free Python tool that books inbound delivery appointments onto warehouse dock doors. You give it doors, carriers, appointment requests, labor and facility rules as CSV and TOML; it assigns each request a door and a start time that respect door type, door hours, the receiving cutoff, gaps between trucks, crew limits and holidays, then tells you which requests did not fit and the exact reason, how likely each truck is to run into detention and what that costs, and what an extra door or longer hours would buy you. It exists because the hard part of dock scheduling is not drawing a calendar, it is explaining why a load was refused and what a truck sitting in the yard costs, and that should be checkable by hand.

![Overview of the HTML report in light mode](docs/overview-light.png)

## Quickstart

Python 3.11 or newer. No runtime dependencies.

```
pip install -e .
deliv-sched demo --out demo-out
deliv-sched schedule --input examples/demo/inputs --out out
deliv-sched check --input examples/demo/inputs --schedule out/schedule.csv
deliv-sched whatif --input examples/demo/inputs --add-door type=both,palletized=yes,floor=yes
```

`demo` writes the synthetic inputs to `demo-out/inputs/` and every report next to them. Open `demo-out/report.html` in a browser; it is one self-contained file with no external assets.

| Command | What it does | Exit code |
|---|---|---|
| `schedule -i DIR [-o OUT] [--json] [--no-local-search]` | build a schedule, print the summary, optionally write all reports | 0, or 2 on bad input |
| `check -i DIR -s FILE [--json]` | validate an existing `po,door,start,end` CSV against the rules | 0 clean, 1 violations, 2 bad input |
| `whatif -i DIR [--add-door SPEC] [--extend-hours MIN] [-o OUT] [--json]` | compare the baseline with more capacity (default: one flexible door and +120 min) | 0, or 2 |
| `demo -o OUT` | write the fictional demo inputs and every output | 0 |

Reports written with `-o`: `schedule.csv`, `unscheduled.csv`, `utilization.csv`, `schedule.json`, `summary.txt`, `report.html`, plus `whatif.csv` and `whatif.txt` from `whatif`.

## Input formats

An input directory holds four files. Times are `HH:MM` on a single operating day (`00:00` to `24:00`).

`docks.csv`

| column | meaning |
|---|---|
| `door` | door id, unique |
| `type` | `dry`, `reefer` or `both` |
| `palletized`, `floor_loaded` | `yes`/`no`: which load types the door can unload |
| `open`, `close` | door hours |

`carriers.csv`: `carrier`, `free_time_minutes` (minutes before detention starts), `detention_rate_per_hour` (dollars).

`requests.csv`

| column | meaning |
|---|---|
| `po` | purchase order, unique |
| `carrier` | must match `carriers.csv` |
| `window_start`, `window_end` | requested window; the whole unload must fit inside it |
| `load_type` | `palletized` or `floor` (`floor_loaded` and `floor-loaded` are accepted) |
| `pallets`, `cases` | pallets for palletized loads, cases for floor-loaded loads |
| `reefer` | `yes` needs a `reefer` or `both` door; `no` needs `dry` or `both` |
| `priority` | 1 is the most important; any whole number 1 or higher |

`facility.toml`

```toml
[facility]
name = "Example Distribution Center (fictional)"
date = "2026-03-02"            # operating day
holidays = ["2026-12-25"]      # if date is listed, nothing is booked

[rules]
min_gap_minutes = 15           # idle time between two trucks at one door
max_concurrent_unloads = 6     # site-wide cap on simultaneous unloads
slot_minutes = 15              # start-time grid; must divide 1440
last_start = "19:30"           # receiving cutoff: no unload starts later
checkin_minutes = 15           # gate and paperwork time counted in dwell
risk_margin_minutes = 30       # "at risk" if dwell is this close to free time

[labor]
pallet_setup_minutes = 15
minutes_per_pallet = 2.5
floor_setup_minutes = 20
floor_minutes_per_100_cases = 4.0
reefer_extra_minutes = 10      # temperature check on reefer loads

[[labor.shifts]]               # crews add up where shifts overlap
name = "day"
start = "06:00"
end = "14:00"
crews = 5
```

Every input error names the file and line, for example `requests.csv:2: load_type must be palletized or floor, got 'boxed'`.

## How it schedules

Each unload takes one crew and one door for its whole duration. A placement is feasible when:

- the door type matches (reefer vs dry, palletized vs floor-loaded),
- the start sits on the slot grid, the unload fits inside both the request window and the door hours, and the start is no later than `last_start`,
- no other appointment on the door is closer than `min_gap_minutes`,
- at every minute of the unload, concurrent unloads stay at or below `min(max_concurrent_unloads, crews on shift)`.

The objective is lexicographic: schedule as many priority 1 requests as possible, then priority 2, and so on; then minimize total expected detention cost; then finish the last unload as early as possible (then the sum of end times).

1. **Greedy with priority.** Requests are taken in order of priority, then latest feasible start (tightest deadline first), then window start, then PO. Each gets the cheapest feasible spot: least expected detention, then earliest start, then the least flexible door (so a `both` door stays free for loads that need it), then file order.
2. **Local improvement.** Deterministic first-improvement moves, repeated until a full round finds nothing better (at most 10 rounds): *insert* an unscheduled request where one now fits, *bump* (put an unscheduled request in, take out one of equal or lower priority, try to re-place it elsewhere), *shift* (re-place one appointment at its best spot), *swap* (exchange the doors of two appointments). A move is kept only if the objective key gets strictly better.
3. **Exact check on tiny cases.** `deliv_sched.exact.solve_exact` enumerates every feasible schedule for instances of up to 6 requests. The tests run it on 40 seeded tiny instances: the heuristic is always feasible, never beats the exact optimum (which would mean a bug), always schedules the same number of top-priority loads, and matches the exact objective on 39 of 40 (the test allows down to 36 so a harmless tie-break change does not fail it).

Everything is deterministic: no clock, no hashing, and the seeded tests use `random.Random(seed)`.

### Why a request is unscheduled

Reasons are checked in this order against the final schedule, and the first that applies is reported with a detail line.

| reason | meaning |
|---|---|
| `holiday` | the operating date is in `holidays` |
| `no_compatible_door` | no door has the right temperature type and load type |
| `window_too_short` | the window is shorter than the unload time |
| `outside_hours` | no grid start fits inside both the window and any compatible door's hours |
| `after_cutoff` | fitting starts exist, but all are after `last_start` |
| `no_labor_shift` | every fitting start overlaps minutes with zero crews on shift |
| `labor_cap` | at least one start has a free door but would exceed the concurrent unload limit |
| `doors_full` | every fitting start overlaps another appointment or its gap |

## Unload time and detention formulas

```
palletized minutes   = pallet_setup_minutes + ceil(pallets x minutes_per_pallet)
floor-loaded minutes = floor_setup_minutes + ceil(cases x floor_minutes_per_100_cases / 100)
reefer loads add       reefer_extra_minutes

wait   = door start - window start          (the driver checks in when the window opens)
dwell  = checkin_minutes + wait + unload minutes
over   = max(0, dwell - carrier free time)
cost   = over / 60 x detention rate per hour, rounded half-up to cents
risk   = likely   if over > 0
         at_risk  if dwell > free time - risk_margin_minutes
         ok       otherwise
```

Rates are parsed as decimals, so `30 x 0.1` is exactly 3 and never rounds up to 4.

## Hand-worked examples

All three come from the demo schedule (`examples/demo/schedule.csv`) with the demo labor settings above. `tests/test_readme.py` recomputes each number with the engine and fails if this section drifts.

**PO-48137**, palletized, 24 pallets, dry, carrier Mock Motor Lines (free time 120 min, $60.00/h), window 15:30-20:30, booked on D01 at 18:45.

- unload = 15 + ceil(24 x 2.5) = 15 + 60 = **75 min**
- wait = 18:45 - 15:30 = 195 min
- dwell = 15 + 195 + 75 = 285 min; over = 285 - 120 = 165 min
- cost = 165 / 60 x $60.00 = **$165.00**, risk `likely`

**PO-48121**, palletized reefer, 28 pallets, carrier Sample Cold Chain (free time 90 min, $95.00/h), window 10:00-15:00, booked on D06 at 11:00.

- unload = 15 + ceil(28 x 2.5) + 10 = 15 + 70 + 10 = **95 min**
- wait = 60 min; dwell = 15 + 60 + 95 = 170 min; over = 170 - 90 = 80 min
- cost = 80 / 60 x $95.00 = $126.666... = **$126.67**

**PO-48120**, floor-loaded, 2,400 cases, carrier Imaginary Express (free time 120 min, $70.00/h), window 13:30-16:00, booked on D05 at 13:30.

- unload = 20 + ceil(2400 x 4.0 / 100) = 20 + 96 = **116 min**
- wait = 0; dwell = 15 + 0 + 116 = 131 min; over = 11 min
- cost = 11 / 60 x $70.00 = $12.833... = **$12.83**. A long floor-loaded unload can earn detention even with no wait at all.

## Sample output

`deliv-sched schedule --input examples/demo/inputs` prints (this block is checked against real output by the tests):

<!-- summary:start -->
```
Schedule summary
Facility: Example Distribution Center (fictional)
Date: 2026-03-02 (Monday)
Requests: 60, scheduled: 45, unscheduled: 15
  priority 1: 12 of 14 scheduled
  priority 2: 22 of 28 scheduled
  priority 3: 11 of 18 scheduled
Expected detention: $946.16 on 17 load(s) likely; 13 more at risk
Last unload ends: 20:22
Door utilization during open hours: 42.1%
Local search moves: insert 1, bump 4, shift 0, swap 3

Unscheduled (15):
  PO-48132  P1  window_too_short    window 07:30-09:00 is 90 min, unload needs 96 min
  PO-48159  P1  no_labor_shift      every fitting start (4) overlaps minutes with no crew on shift
  PO-48105  P2  labor_cap           5 door-free start(s) blocked by the concurrent unload limit (lower of the rule cap 6 and crews on shift)
  PO-48113  P2  doors_full          all 3 fitting start(s) on D06, D07, D08 overlap another appointment or its 15 min gap
  PO-48116  P2  doors_full          all 14 fitting start(s) on D04, D05 overlap another appointment or its 15 min gap
  PO-48133  P2  doors_full          all 6 fitting start(s) on D04, D05 overlap another appointment or its 15 min gap
  PO-48155  P2  no_compatible_door  needs a reefer door that takes floor-loaded loads; none of 8 doors match
  PO-48156  P2  window_too_short    window 10:00-10:45 is 45 min, unload needs 85 min
  PO-48112  P3  doors_full          all 3 fitting start(s) on D04 overlap another appointment or its 15 min gap
  PO-48122  P3  labor_cap           8 door-free start(s) blocked by the concurrent unload limit (lower of the rule cap 6 and crews on shift)
  PO-48149  P3  labor_cap           1 door-free start(s) blocked by the concurrent unload limit (lower of the rule cap 6 and crews on shift)
  PO-48152  P3  doors_full          all 42 fitting start(s) on D06, D07, D08 overlap another appointment or its 15 min gap
  PO-48157  P3  outside_hours       a 40 min unload cannot fit inside both the window 22:15-23:45 and door hours (D01 06:00-22:00, D02 06:00-22:00, D03 06:00-22:00, D04 06:00-22:00, D08 06:00-22:00)
  PO-48158  P3  after_cutoff        earliest fitting start 19:45 is after the last allowed start 19:30
  PO-48160  P3  doors_full          all 16 fitting start(s) on D04, D05 overlap another appointment or its 15 min gap

Conflicts: none
```
<!-- summary:end -->

`deliv-sched whatif --input examples/demo/inputs` prints:

<!-- whatif:start -->
```
What-if comparison
scenario      scheduled  P1  P2  P3  detention  likely  last end  util %
baseline      45/60      12  22  11  $946.16    17      20:22     42.1
add_door      49/60      12  25  12  $1,729.16  23      20:43     40.8
extend_hours  48/60      12  23  13  $1,622.49  20      20:45     39.6

  baseline: inputs as given
  add_door: add door NEW1 (both, pallet/floor, 05:00-22:00)
  extend_hours: extend door close, last start and latest shift by 120 min
```
<!-- whatif:end -->

More capacity books more trucks, so total detention goes up: the extra loads are the ones that waited longest for a slot. Compare cost per scheduled load, not the total.

The HTML report has a per-door timeline (open `report.html#dark-timeline` to land on it in dark mode), hourly utilization for every door plus crews, a detention table with the math for each flagged truck, unscheduled reasons, conflicts and the what-if table.

![Door timeline in dark mode](docs/timeline-dark.png)

## Demo data

`deliv-sched demo` and `examples/demo/` come from a seeded generator (`deliv_sched.demo`, seed 20260302): a fictional "Example Distribution Center (fictional)" with 8 doors (3 dry pallet-only, 1 dry pallet and floor, 1 dry floor-only with short hours, 2 reefer, 1 `both`), 8 carriers with obviously made-up names, 54 random requests and 6 hand-built ones that each show a failure reason. The tests regenerate everything and compare it with the committed files; `python scripts/regen_examples.py` rewrites `examples/demo/` and `docs/example-report.html` after an intended change.

## Development

```
pip install -e . pytest ruff
ruff check .
python -m pytest
```

The suite checks every hard rule on every schedule it produces (including 60 seeded random instances with an independent checker), each unscheduled reason and each `check` violation code, the detention math, the CLI end to end, determinism, the committed examples, and repo hygiene.

## Honest limits

- The scheduler is a heuristic. It is exact-checked only on tiny instances; on realistic sizes it can leave a request out that a smarter solver (MIP or constraint programming) would fit. On the 40 tiny test instances it misses the exact optimum once, on detention cost.
- One operating day, one door per unload, one crew per unload, fixed unload rates. No yard, no drop trailers, no early or late arrivals, no multi-day carry-over.
- Detention assumes the driver checks in when the requested window opens. Real contracts bill in increments, pause clocks, and differ by carrier; this is an estimate, not an invoice.
- All data here is synthetic. The facility, carriers and POs are made up.
- Not affiliated with, or modeled on, any WMS, yard management or dock-scheduling vendor.
- This is a planning model for exploration, not operational, legal or contractual advice.

## Related projects

- [route-opt](https://github.com/chasebuilds/route-opt): multi-vehicle routing with time windows
- [sched-solve](https://github.com/chasebuilds/sched-solve): staff shift scheduler

## License

MIT. See [LICENSE](LICENSE).
