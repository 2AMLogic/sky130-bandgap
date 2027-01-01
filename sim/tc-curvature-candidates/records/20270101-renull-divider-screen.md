# renull-divider TC screen, 2027-01-01

Issue #1029. Schematic-level screen of one TC candidate: `K = R2/R1` re-nulled
at the core's own zero-slope point, and the output scaled back to 1.20 V by a
resistor divider of identical units.

## Result

**The candidate passes the pinned 45-corner output-voltage-tc bench at every
corner: 31.23–37.94 ppm/°C against the `< 50 ppm/°C` row, with VREF and
supply current inside their rows. Both survivor regressions pass at their
binding corners.** The scaled output cannot drive the README's rated DC load;
see "The tap under load".

| Step | Record | Result |
|---|---|---|
| Key-corner screen, 5 corners | [20270101-150248-…-key-corners](20270101-150248-38428088-renull-divider-output-voltage-tc-key-corners.md) | 5 of 5 pass. The 45 ppm/°C stop rule did not fire. |
| Same 5 corners, sweep walked from 125 °C | [20270101-150254-…-key-corners-reverse](20270101-150254-38428088-renull-divider-output-voltage-tc-key-corners-reverse.md) | 5 of 5 pass, on the same branch as the forward sweep |
| Pinned 45-corner bench | [20270101-151754-…-output-voltage-tc](20270101-151754-bd32e103-renull-divider-output-voltage-tc.md) | 45 of 45 pass |
| `psrr-dc`, 1 corner | [20270101-153246-…-psrr-dc](20270101-153246-020035a2-renull-divider-psrr-dc.md) | 1 of 1 passes |
| `startup-stability`, 2 corners | [20270101-153250-…-startup-stability](20270101-153250-020035a2-renull-divider-startup-stability.md) | 2 of 2 pass |

This is a screen, not a design-in. Nothing here edits
`design/bandgap_core.sch`, a ratified row or limit, or an existing record.

## The candidate

Runner: `python3 sim/tc-curvature-candidates/run_candidates.py renull-divider`.
It edits the archived stock netlist
`sim/output-voltage-tc/netlist-snapshots/20261112-072452-f9871d93.spice`; the
edited netlist is committed with each record.

- **R2 legs: 55 coarse + 22 fine units each** (stock: 49 + 20), written as
  `n_r2=57.2`, `n_r2_fine=22`. R1 stays at 7 coarse units. With the per-unit
  values in the snapshot's comments (379.705 Ω per instance plus
  324.827 Ω/µm), R2 is 122.14 kΩ and R1 is 14.03 kΩ, so `K` = 8.707 against
  the stock 7.773.
- **Divider: 14 + 246 units of one geometry**, `res_high_po` W = 1 µm,
  L = 5 µm, the core's own coarse unit. Fourteen units run from the regulated
  node to the tap and 246 from the tap to ground: 521.0 kΩ in total and a
  ratio of 246/260 = 0.9462.
- **The tap is the graded `VREF`.** The core subcircuit's output pin becomes
  the tap, so all three benches read the divided output, and the startup
  injector senses it. The regulated node is internal and sits at
  1.2618–1.2708 V across the 45 corners.
- **One solver seed is added**, `.nodeset v(VCORE)=1.268`, beside the bench's
  own seed on `VREF`. It does not select the result: at `tt` / 3.30 V the
  sweep without it falls back to gmin stepping 9 times instead of once and
  agrees within 1 µV at all 16 samples
  ([local probe pair](../probes/20270101-renull-divider/README.md)).

The divider is `res_high_po`, so the `res_xhigh_po` hot-current correction of
the issue's constraint 5 does not apply.

## Key-corner screen

Batch fleet, ngspice 47, open_pdks `f6eeac7`. One outer temperature per
corner: the bench sweeps −40 to 125 °C inside the deck.

| Corner | Box TC (ppm/°C) | `vref_27` (V) | VREF min–max (V) | Peak supply current (µA) | Samples at the operating point |
|---|---:|---:|---:|---:|---:|
| `tt`, 3.30 V | 31.65 | 1.2003 | 1.1943–1.2006 | 39.55 | 16 of 16 |
| `sf`, 3.30 V | 37.89 | 1.2023 | 1.1949–1.2024 | 39.70 | 16 of 16 |
| `fs`, 3.30 V | 34.03 | 1.2005 | 1.1941–1.2008 | 39.57 | 16 of 16 |
| `ff`, 2.97 V | 32.64 | 1.2001 | 1.1939–1.2003 | 39.17 | 16 of 16 |
| `fs`, 2.97 V | 33.96 | 1.2005 | 1.1941–1.2008 | 39.56 | 16 of 16 |

**Stop rule: not fired.** No corner reads 45 ppm/°C or more, and no sample
leaves the operating point.

### Per-sample operating-point check

Each of the 16 samples of a sweep is held to the five circuit checks of the
`mixed-r1` qualification (`qualification/README.md`, "Branch checks"):
`rails`, `supply_delivers`, `loop_balanced`, `legs_equal` and `pnp_forward`.
Two things differ for this variant. The head-chain multipliers are its own
unit counts minus one (6 for R1, 76 for each R2 leg), and `rails` also covers
the regulated node. A sample that fails a check is a non-physical solver
result; it fails its corner and the record names it. The count is the graded
`samples_on_branch` measurement, and the per-sample values are in each
record's JSON.

### Reverse sweep

The trim history (DR-002) reports an operating-point collapse above about
123 °C at `ff` and `fs` / 2.97 V once R2 grows, so the hot end of those two
corners is the place a fold would show. The second record walks the same grid
from 125 °C down to −40 °C.

| Corner | Sample | Forward VREF (V) | Reverse VREF (V) | Regulated node (V) | Error-amp input gap (mV) |
|---|---|---:|---:|---:|---:|
| `ff`, 2.97 V | 114 °C | 1.194348 | 1.194348 | 1.262319 | 0.189 |
| `ff`, 2.97 V | 125 °C | 1.194504 | 1.194504 | 1.262484 | 0.195 |
| `fs`, 2.97 V | 114 °C | 1.194111 | 1.194111 | 1.262068 | 0.192 |
| `fs`, 2.97 V | 125 °C | 1.194235 | 1.194235 | 1.262199 | 0.199 |

**Same branch.** At all five corners and all 16 samples the two directions
return the same VREF, regulated-node voltage and supply current to the seven
digits klt reports. `sim/tests/test_tc_curvature_candidates.py` checks this
against the two committed records.

## 45-corner bench

Graded at every corner against the ratified rows: box TC `< 50 ppm/°C`, VREF
1.176–1.224 V over the whole sweep, supply current `< 50 µA`. The three outer
temperatures return the same sweep for each process and supply, so the 45
corners are 15 distinct traces.

| Process | Supply | Box TC (ppm/°C) | `vref_27` (V) | VREF min–max (V) | Peak supply current (µA) |
|---|---|---:|---:|---:|---:|
| `tt` | 2.97 V | 31.68 | 1.2003 | 1.1943–1.2006 | 39.54 |
| `tt` | 3.30 V | 31.65 | 1.2003 | 1.1943–1.2006 | 39.55 |
| `tt` | 3.63 V | 31.65 | 1.2003 | 1.1943–1.2006 | 39.55 |
| `ss` | 2.97 V | 31.23 | 1.2006 | 1.1947–1.2009 | 39.51 |
| `ss` | 3.30 V | 31.31 | 1.2006 | 1.1947–1.2009 | 39.23 |
| `ss` | 3.63 V | 31.30 | 1.2007 | 1.1947–1.2009 | 38.92 |
| `ff` | 2.97 V | 32.64 | 1.2001 | 1.1939–1.2003 | 39.17 |
| `ff` | 3.30 V | 32.61 | 1.2001 | 1.1939–1.2003 | 39.17 |
| `ff` | 3.63 V | 32.61 | 1.2001 | 1.1939–1.2004 | 39.17 |
| `sf` | 2.97 V | 37.94 | 1.2023 | 1.1948–1.2024 | 39.68 |
| `sf` | 3.30 V | 37.89 | 1.2023 | 1.1949–1.2024 | 39.70 |
| `sf` | 3.63 V | 37.88 | 1.2023 | 1.1949–1.2024 | 39.71 |
| `fs` | 2.97 V | 33.96 | 1.2005 | 1.1941–1.2008 | 39.56 |
| `fs` | 3.30 V | 34.03 | 1.2005 | 1.1941–1.2008 | 39.57 |
| `fs` | 3.63 V | 34.03 | 1.2005 | 1.1941–1.2009 | 39.56 |

| Row | Limit | Candidate, 45 corners | Smallest margin | Stock core |
|---|---|---|---|---|
| Box TC | `< 50 ppm/°C` | 31.23–37.94 | 12.06 ppm/°C at `sf`, 2.97 V | 142.44–158.97, 0 of 45 pass |
| VREF over the sweep | 1.176–1.224 V | 1.1939–1.2024 V | 17.9 mV to the floor at `ff`, 2.97 V | 1.1860–1.2178 V |
| Supply current | `< 50 µA` | peak 38.92–39.71 µA | 10.29 µA at `sf`, 3.63 V | peak 32.82 µA |

Stock figures are from
[the stock TC record](../../output-voltage-tc/records/20261112-072452-f9871d93.md)
and [the stock Iq record](../../quiescent-current/records/20261112-074405-f9871d93.md).
At `tt` / 3.30 V the sweep's peak-to-peak VREF falls from 30.5 mV to 6.3 mV.

**Failing samples: none.** All 720 samples (45 corners × 16) pass the five
operating-point checks, and no corner fails a limit, so there is no sample to
classify as physical or non-physical.

## Survivor regressions

Both run at the corners the runner already defines as binding for the stock
core, on the runner's pinned snapshots with the same netlist edit. Stock
values are from the records those snapshots belong to
([PSRR](../../psrr-dc/records/20261112-073424-f9871d93.md),
[startup](../../startup-stability/records/20261111-234331-ebc9a64b.md)).

### `psrr-dc` at `sf`, −40 °C, 2.97 V: PASS

| Measurement | Limit | Candidate | Stock |
|---|---|---:|---:|
| `psrr_dc` (0.1 Hz) | > 60 dB | 98.19 dB | 91.26 dB |
| `psrr_1k` | > 60 dB | 66.50 dB | 67.34 dB |
| `psrr_band_min` (0.1 Hz–1 kHz) | > 60 dB | 66.50 dB | 67.34 dB |
| `psrr_1m` | none | 14.56 dB | 15.87 dB |

Rejection at 1 kHz is 0.84 dB lower than stock and keeps 6.50 dB of margin.

### `startup-stability` at `ss`, 125 °C, 2.97 V and `ff`, 125 °C, 3.63 V: PASS

| Measurement | Limit | `ss` candidate | `ss` stock | `ff` candidate | `ff` stock |
|---|---|---:|---:|---:|---:|
| `ncross_su` (operating points) | exactly 1 | 1 | 1 | 1 | 1 |
| `itrav_min` | ≥ 1 nA | 4.67 nA | 6.77 nA | 1,168 nA | 947 nA |
| `alpha_eq` | 0.2–0.74 | 0.590 | 0.602 | 0.689 | 0.697 |
| `i_su_standing` | ≤ 10 µA | 0.55 nA | 0.56 nA | 70.8 nA | 85.8 nA |
| `dvref` | ±20 mV | +0.08 mV | +0.09 mV | +11.15 mV | +14.66 mV |
| `vref_dut` | 1.1–1.3 V | 1.1950 V | 1.1868 V | 1.2057 V | 1.2009 V |
| `isup_dut` | 5–50 µA | 39.52 µA | 32.56 µA | 39.80 µA | 33.13 µA |

- **The smallest traversal current at `ss` falls by 31 %**, from 6.77 nA to
  4.67 nA against the 1 nA floor. This is the margin that rules out a stalled
  start, and it is the regression's closest result.
- **With the injector attached, the tap sits 11.15 mV above the bare core's
  at `ff`, 125 °C, 3.63 V.** The TC bench measures the core without the
  injector, as the stock TC record does.
- **One manifest measurement is not graded.** `i_ref_clamp` reads the probe of
  the bare-reference clamp added by issue #908, and the runner's pinned
  startup snapshot predates that clamp, so there is nothing to read. The other
  15 manifest measurements are graded at their manifest limits. The runner
  now drops a measurement only when its probe is absent from the pinned
  snapshot.
- **The pinned startup snapshot has an older injector.** It is the snapshot of
  2026-11-11, without the level-flag devices that
  `design/startup_injector.sch` has now. The regression says the candidate
  does not break that bench; it is not a measurement on the current injector.

## Supply current

The divider and the larger R2 add 6.81–7.32 µA to the stock supply current at
the same process, temperature and supply (`iq_delta_ua` in the 45-corner
record).

The five process corners of the pinned bench all use nominal resistors. At
the low-sheet-resistance corner, one local run
([`ll_330_iq.cir`](../probes/20270101-renull-divider/README.md)) reads:

| Quantity | `ll`, 3.30 V |
|---|---:|
| peak supply current | **46.35 µA** |
| `vref_27` | 1.2013 V |
| VREF min–max | 1.1948–1.2014 V |
| box TC | 33.24 ppm/°C |

That leaves 3.65 µA to the `< 50 µA` row. `ll` was run at one supply only,
and `hh` was not run.

## Area estimate

Footprints before routing and packing, at DR-026's 10.49 µm² per coarse unit,
against the 2,972.972 µm² of headroom DR-026 records.

| Addition | Units | Area (µm²) |
|---|---:|---:|
| Divider | 260 coarse | 2,727.0 |
| Extra R2 coarse units (6 per leg) | 12 coarse | 125.9 |
| Extra R2 fine units (2 per leg) | 4 fine | not sized; at most 42.0 if each took a coarse footprint |
| **Total** | | **2,852.9 to 2,894.9** |

That is **96.0–97.4 % of the headroom**, with nothing left for routing,
packing or the buffer named below. Fewer, longer divider units would save
area, and fewer units of the same length would raise the supply current.

## The tap under load

One local run at `tt` / 3.30 V
([`tt_330_tap_load.cir`](../probes/20270101-renull-divider/README.md)):

- **Output resistance of the tap: 26.49 kΩ** at 27 °C, from a 0 to 2 µA test
  current.
- **500 kΩ from the tap to ground moves `vref_27` by −60.40 mV**, from
  1.2003 V to 1.1399 V. Over the sweep the loaded tap reads 1.1315–1.1405 V,
  all of it below the 1.176 V floor. Box TC rises to 47.55 ppm/°C and peak
  supply current to 45.90 µA. The loop stays in regulation.

**The README's DC-load rating does not carry over to this candidate.** That
rating (500 kΩ or more, VREF within 1 mV) was measured on the stock core,
whose output is the regulated node. Holding 1 mV at 500 kΩ needs about
0.4 kΩ at the tap. The follow-up is an output buffer after the tap. It is not
designed or screened here, and the README is unchanged.

## What this screen does not show

- **Startup on the current injector.** The regression's snapshot carries the
  older injector, and it covers two corners and the DC picture only.
- **Mismatch.** No Monte Carlo was run. The divider ratio and the re-nulled
  `K` both rest on unit matching.
- **Resistor skew.** One local `ll` run at one supply; `hh` is not run.
- **Trim.** The fine ladder has 22 units instead of 20. Trim range and step
  are not re-measured (#1031).
- **Layout.** No layout exists for the added units, and no extracted result
  is claimed for row 3b.
- **PSRR and startup at other corners.** Each regression runs at the runner's
  binding corners for the stock core, which need not be the binding corners
  of this candidate.

## Fleet use

All multi-corner runs went through `klt sim --backend batch` with
`--wait-for-capacity 600`: 10 jobs on c7i.4xlarge and m6i.4xlarge Spot
instances, 58 corner runs, 220.8 s of engine time and 272 s of job time in
total. The records do not report a billed cost. The jobs' submit-to-collect
times sum to 7,042 s (1.96 h), most of it queueing and provisioning. Charging
all of that as instance time keeps the whole issue under its $3 budget at any
price below $1.53 per instance-hour. No re-size was needed.
