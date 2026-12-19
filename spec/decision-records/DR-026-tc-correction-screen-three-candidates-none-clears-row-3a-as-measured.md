# DR-026: TC-correction screen for rows 3a/3b — none of three schematic candidates clears the row as measured

- **Status**: proposed. A study record under issue #615: it edits no ratified
  row, limit or area target, and it starts no design-in. DR-025 is claimed by
  open PR #948, so this record takes the next number.
- **Date**: 2026-12-19 (all numbers under open_pdks `f6eeac7`).
- **Decided by**: drafted by Loom Builder agent (issue #615). DR-009 left
  curvature correction as "later, deliberately deferred work" to be scoped by
  Curator/Champion; issue #615 is that scope.
- **Relates to**: [DR-005](DR-005-ratify-target-spec.md) (the `< 50 ppm/°C`
  and 1.20 V ±2 % rows this screen is graded against), [DR-007](DR-007-mcc-area-budget.md)
  (the 80,000 µm² budget), [DR-009](DR-009-tc-floor-disposition-defer-curvature-correction.md)
  (the deferral and the exhausted `R2/R1` lever), issue #46 (the
  emission-coefficient root cause).

## Context

Rows 3a (schematic) and 3b (post-layout) fail the ratified `< 50 ppm/°C` box
row at every corner: 142.44–158.97 ppm/°C at 45 schematic corners
(`sim/output-voltage-tc/records/20261112-072452-f9871d93.md`) and 651–797
ppm/°C at 15 extracted corners
(`sim/output-voltage-tc-post-layout/records/20261124-181216-d436ab4c.md`).
DR-009 kept the row as a disclosed FAIL. The roadmap's question for this work
was which temperature-coefficient correction fits the area left under
DR-007.

The [sizing record](../../sim/tc-curvature-candidates/records/20261120-sizing.md)
(PR #616) did everything except measure: it sized three schematic variants,
estimated each footprint and ran the sibling check. No 2AMLogic sibling builds
a curvature or emission-coefficient correction that could be taken by pinned
reference. GF180's pinned model cards set `nf = 1` for both PNPs, so the
emission-coefficient term DR-009 root-caused on sky130 is absent there, which
is why a resistor re-null sufficed on that PDK. This study adds nothing to
that check and did not repeat the GF180 comparison. This record is the
measurement and the disposition it leads to.

## Measurement

Three batch records, one per candidate, each the pinned `sim/output-voltage-tc`
bench on the archived core netlist with only the named device and parameter
cards edited: 5 processes × 3 outer temperatures × 3 supplies, every corner
sweeping −40…125 °C in 16 points. Each candidate's record is the append-only
evidence for its row; `klt artifact verify` passes on each manifest.

| Candidate | Box TC | Corners clearing `< 50 ppm/°C` | Accuracy row, 1.176–1.224 V | Supply current | Estimated addition |
|---|---|---|---|---|---|
| `unit-pair` [record](../../sim/tc-curvature-candidates/records/20261219-223436-efe6d058-unit-pair-output-voltage-tc.md) | 81.81–84.72 ppm/°C at 45 corners | 0 of 45 | passes at 45: 1.1942–1.2139 V | peak 32.55–33.22 µA, within 0.55 µA of stock | 211.34 µm² |
| `mixed-r1` [record](../../sim/tc-curvature-candidates/records/20261219-223436-efe6d058-mixed-r1-output-voltage-tc.md) | 26.65–40.82 ppm/°C at 33 corners; off the operating point at 12 | 33 of 45 | passes at those 33: 1.2018–1.2147 V | peak 32.89–33.87 µA, within 1.25 µA of stock | 69.24 µm² |
| `hot-pnp` [record](../../sim/tc-curvature-candidates/records/20261219-223436-efe6d058-hot-pnp-output-voltage-tc.md) | 102.52–135.54 ppm/°C at 33 corners; off the operating point at 12 | 0 of 45 | passes at those 33: 1.1907–1.2178 V | peak 42.68–47.24 µA, up to 14.42 µA over stock | 117.12 µm² |

Stock, same bench and matrix: 142.44–158.97 ppm/°C, 0 of 45, 1.1860–1.2178 V,
20.08–32.82 µA (the TC record above and
`sim/quiescent-current/records/20261112-074405-f9871d93.md`). "Within" is the
matching-temperature change against that archived stock operating point,
which each record carries as `iq_delta_ua`.

Box TC per corner in ppm/°C. The three outer temperatures of a process and
supply give identical values, so each cell is three corners.

| Process | Supply | `unit-pair` | `mixed-r1` | `hot-pnp` |
|---|---|---|---|---|
| `tt` | 2.97 V | 83.65 | off | off |
| `tt` | 3.30 V | 83.74 | 33.97 | 122.14 |
| `tt` | 3.63 V | 83.76 | 33.97 | 122.14 |
| `ss` | 2.97 V | 82.96 | off | off |
| `ss` | 3.30 V | 83.04 | off | 126.67 |
| `ss` | 3.63 V | 83.02 | 40.82 | 126.66 |
| `ff` | 2.97 V | 84.36 | 27.88 | off |
| `ff` | 3.30 V | 84.44 | 27.93 | 119.26 |
| `ff` | 3.63 V | 84.43 | 27.93 | 119.25 |
| `sf` | 2.97 V | 81.81 | off | 102.52 |
| `sf` | 3.30 V | 81.91 | 26.65 | 102.63 |
| `sf` | 3.63 V | 81.94 | 26.67 | 102.66 |
| `fs` | 2.97 V | 84.65 | 38.57 | off |
| `fs` | 3.30 V | 84.72 | 38.63 | 135.54 |
| `fs` | 3.63 V | 84.71 | 38.61 | 135.53 |

Area: the additions are the sizing record's device footprints before routing
and packing, sized against the 9,640 µm² left by the September layout.
`layout/bandgap-core/reports/LATEST` now selects `20261215-112700-c25182b6`,
whose composed bbox is 77,027.028 µm², so the headroom is 2,972.972 µm² and
each addition still fits; `unit-pair` is the largest at 7 % of it.

### `unit-pair`: Q2 rebuilt from 80 small units (1:10)

Worst box at `fs` (84.72 ppm/°C, 3.30 V), best at `sf` (81.81 ppm/°C,
2.97 V). Every corner fails the TC row and no corner fails any other. The
27 °C output is 1.2098–1.2129 V, where stock is 1.2101–1.2121 V.

Removing the emission-coefficient mismatch at its source cuts the box by
about 45 % and leaves a first-order residual: the output still falls toward
hot (at `tt`, 3.30 V: 1.2128 V cold, 1.1961 V hot).

### `mixed-r1`: four of seven R1 units replaced by one xhigh-poly resistor

Best box at `sf` (26.65 ppm/°C, 3.30 V), worst on the operating point at
`ss` (40.82 ppm/°C, 3.63 V). All 15 corners at 3.63 V pass every check.

The 12 failing corners are `tt` and `sf` at 2.97 V and `ss` at 2.97 V and
3.30 V. They are not near-misses: each has a sweep point on a non-physical
solution (−978.144 V, −461.107 V, −46.893 V or 4.131 V, with 3.4 to 4.3 mA
through the supply), so the box and the accuracy readings are void there and
the corner is a measured FAIL. The
[branch probes](../../sim/tc-curvature-candidates/probes/20261219-mixed-r1-branch/README.md)
(six single-corner local runs, not records) reproduce three of those corners
exactly and find the reference's operating point at `tt` / −40 °C and `ss` /
125 °C. At `sf` / 4 °C, 2.97 V nothing converged at the off-branch point
while both neighbours are on the operating point.

### `hot-pnp`: one small PNP from VOUT through three resistor units into VA

Best box at `sf` (102.52 ppm/°C), worst at `fs` (135.54 ppm/°C). Every
corner fails the TC row; the accuracy row passes where the sweep stays on
the operating point. At 2.97 V the sweep leaves it for `tt`, `ss`, `ff` and
`fs` (`vref_max` 2.11–2.33 V, supply current up to 438 µA).

The added emitter current buys 23.4–39.9 ppm/°C for 10.4–14.4 µA more hot
supply current, about 2.2–2.8 ppm/°C per µA.

## Decision

**No candidate is recommended for design-in.** As measured, none clears
`< 50 ppm/°C` at 45 of 45 corners with the accuracy row intact, so the
study's stop rule applies: record it and do not extend the search here. No
regression bench was run, because only survivors get one, and no design-in
follow-up is filed.

**Rows 3a and 3b stay the disclosed FAIL DR-009 made them.** This record
flips nothing: under `klt signoff --manifest` they grade `met` only after a
design-in lands and passes the schematic and the extracted-layout evidence.

**Next lever: the resistor-TC compensation of `mixed-r1`.** It is the only
one of the three that reaches the row, at 69.24 µm². Two gates stand before
it can be recommended:

1. A TC measurement that stays on the operating point at all 45 corners. The
   pinned sweep does not on this netlist. That is a change to how a signoff
   bench sweeps, so it needs its own issue; this study changed no tracked
   bench.
2. The independent resistor-TC check the sizing record already requires: the
   single-length experiment disagreed with the xhigh-poly model card's
   temperature coefficient, and this variant's result rests on that card.

**Fallback lever: the identical-unit pair with a re-null.** A first-order
null at the stock branch current needs about +0.50 on `R2/R1` (`n_r2` near
54), which puts the 27 °C output at 1.240–1.244 V, 16–20 mV over the
accuracy ceiling: the wall DR-009 found for the stock pair. It fits only
with the CTAT-leg current cut about threefold so VBE drops by 30 mV. On the
sizing record's numbers and the September R2 group's bounding box
(`layout/bandgap-core/reports/20260923-070209-dbd57a9/res_r2.gen.json`) that
is roughly 250 more resistor unit-lengths across R1 and both R2 legs, about
2,650 µm² or 89 % of the 2,972.972 µm² headroom before routing and packing.
This is a first-order estimate from the two endpoints of each measured
curve, not a sized variant.

## Alternatives considered

- **Recommend `mixed-r1` now on its 33 on-branch corners.** Rejected. The
  bound requires 45 of 45; 12 corners are measured FAILs, whatever their
  cause.
- **Spend the one allowed revision on `unit-pair`.** Not spent. A ratio
  revision alone cannot reach the row inside the accuracy window (the
  numbers under "Fallback lever"), and a new operating point is the
  follow-up's work, not a screen.
- **Spend it on `hot-pnp`.** Not spent. Closing the remaining 85.5 ppm/°C at
  `fs` needs roughly 31–39 µA more hot current on top of the 43.12 µA it
  already draws there, for about 74–82 µA against the `< 50 µA` row.
- **Spend it on `mixed-r1`.** Not spent. Its box already clears the row at
  every process and supply where the sweep stays on the operating point, and
  its failures are in how the solver finds a sweep point, not a sizing error
  a circuit edit can target.
- **Re-sweep the 24 off-branch corners with a seeded or finer testbench.**
  Not done. `sim/output-voltage-tc` is the tracked bench behind the
  `output-voltage-tc.3a` envelope; a local re-sweep would be evidence no
  record can carry.

## Spec lines affected

None. DR-005's `Temp coefficient (−40…125 °C) | < 50 ppm/°C (box method)`
row, its `Output reference` and `Iq` rows, and DR-007's area budget are
unchanged. No envelope, no existing record and `design/bandgap_core.sch` are
edited.

## Consequences

- Item 5 of the T1 checklist keeps failing rows 1b, 3a, 3b and 8d; nothing in
  `signoff/signoff-report.json` changes.
- The roadmap's area question is answered: all three corrections fit the
  remaining 2,972.972 µm², and area was not what stopped any of them. What
  stopped them is the accuracy ceiling (a pure ratio re-null), the
  supply-current row (a hot-current correction) and the measurement itself
  (the one candidate that works electrically).
- The pinned TC bench can return a non-physical solution and still grade the
  corner as an ordinary limit failure: 24 of the 135 candidate corners carry
  one. The stock record's 45 corners carry none. A later screen on a
  modified core should read its failing corners for this before reading them
  as an electrical result.
- The three append-only records and their artifact manifests are new
  evidence; nothing earlier is invalidated.
- Fleet note for whoever re-runs the screen: the first submission lost 8 of
  9 jobs to `batch_no_capacity` after the 600 s wait on a saturated shared
  fleet. The runner now takes `--wait-for-capacity` (default unchanged at
  600 s); the recorded runs used 4800 s.
