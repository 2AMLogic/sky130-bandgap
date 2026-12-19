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

| Candidate | Box TC | Corners clearing `< 50 ppm/°C` | Accuracy row, 1.176–1.224 V | Supply current on corners within the accuracy window | Estimated addition |
|---|---|---|---|---|---|
| `unit-pair` [record](../../sim/tc-curvature-candidates/records/20261219-223436-efe6d058-unit-pair-output-voltage-tc.md) | 81.81–84.72 ppm/°C at 45 corners | 0 of 45 | 45 pass, 1.1942–1.2139 V | peak 32.55–33.22 µA, ΔIq −0.42 to +0.54 µA | 211.34 µm² |
| `mixed-r1` [record](../../sim/tc-curvature-candidates/records/20261219-223436-efe6d058-mixed-r1-output-voltage-tc.md) | 26.65–40.82 ppm/°C at 33 corners, 12 off | 33 of 45 | 33 pass, 1.2018–1.2147 V | peak 32.89–33.87 µA, ΔIq −0.42 to +1.25 µA | 69.24 µm² |
| `hot-pnp` [record](../../sim/tc-curvature-candidates/records/20261219-223436-efe6d058-hot-pnp-output-voltage-tc.md) | 102.52–135.54 ppm/°C at 33 corners, 12 off | 0 of 45 | 33 pass, 1.1907–1.2178 V | peak 42.68–47.24 µA, ΔIq ≈0 to +14.42 µA | 117.12 µm² |

Stock, same bench and matrix: 142.44–158.97 ppm/°C, 0 of 45, 1.1860–1.2178 V,
20.08–32.82 µA (the TC record above and
`sim/quiescent-current/records/20261112-074405-f9871d93.md`). Peak current
is the maximum over the temperature sweep. ΔIq (`iq_delta_ua`) compares
candidate and stock at matching process, supply and outer temperature.
Including the failed sweeps, raw ΔIq ranges from −3,469.15 to +3,505.29 µA
for `mixed-r1` and reaches +354.65 µA for `hot-pnp`. The two positive
extremes occur at 2.97 V, respectively at `tt` / −40 °C and `ss` / 125 °C.

Box TC per corner in ppm/°C. Each cell covers the three outer temperatures,
which give identical TC at that process and supply. **off** flags a sweep
with a non-physical voltage. The adjacent number is the raw `tc_ppm`,
unusable as a physical TC. All three corners of a flagged cell retain their
FAIL grade. [`mixed-r1` raw readings](../../sim/tc-curvature-candidates/records/20261219-223436-efe6d058-mixed-r1-output-voltage-tc.json),
[`hot-pnp` raw readings](../../sim/tc-curvature-candidates/records/20261219-223436-efe6d058-hot-pnp-output-voltage-tc.json).

| Process | Supply | `unit-pair` | `mixed-r1` | `hot-pnp` |
|---|---|---|---|---|
| `tt` | 2.97 V | 83.65 | off 4,904,532 | off 4,570.477 |
| `tt` | 3.30 V | 83.74 | 33.97 | 122.14 |
| `tt` | 3.63 V | 83.76 | 33.97 | 122.14 |
| `ss` | 2.97 V | 82.96 | off 14,700.77 | off 5,044.627 |
| `ss` | 3.30 V | 83.04 | off 241,456.7 | 126.67 |
| `ss` | 3.63 V | 83.02 | 40.82 | 126.66 |
| `ff` | 2.97 V | 84.36 | 27.88 | off 5,558.841 |
| `ff` | 3.30 V | 84.44 | 27.93 | 119.26 |
| `ff` | 3.63 V | 84.43 | 27.93 | 119.25 |
| `sf` | 2.97 V | 81.81 | off 2,311,903 | 102.52 |
| `sf` | 3.30 V | 81.91 | 26.65 | 102.63 |
| `sf` | 3.63 V | 81.94 | 26.67 | 102.66 |
| `fs` | 2.97 V | 84.65 | 38.57 | off 5,681.349 |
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

Removing the emission-coefficient mismatch cuts the box by about 45 %.
In a local ngspice 47 replay at `tt`, 3.30 V, VREF starts at 1.211327 V
at −40 °C, peaks at 1.212835 V at −7 °C and ends at 1.196090 V at 125 °C.
The cold-to-hot drop is 15.237 mV. The 16.745 mV peak-to-minimum span
sets the 83.74 ppm/°C box TC.

### `mixed-r1`: four of seven R1 units replaced by one xhigh-poly resistor

Best box at `sf` (26.65 ppm/°C, 3.30 V), worst on the operating point at
`ss` (40.82 ppm/°C, 3.63 V). All 15 corners at 3.63 V pass every check.

The 12 failing corners are `tt` and `sf` at 2.97 V and `ss` at 2.97 V and
3.30 V. Each sweep contains a non-physical voltage and fails the accuracy
and TC rows. The six local [branch probes](../../sim/tc-curvature-candidates/probes/20261219-mixed-r1-branch/README.md)
cover the three process points at 2.97 V.

- At `ss`, the pinned sweep gives 4.084 V at 125 °C. A separate operating-point
  solve recovers 1.203642 V at exactly 125 °C. The other failed sweep points
  at 92, 103 and 114 °C remain unverified.
- At `tt`, the original sweep gives −978.144 V at −40 °C. Continuation from
  −29 °C gives 1.210745 V at −40.5 °C and skips −40 °C itself.
- At `sf`, both the original sweep and continuation give −461.107 V at 4 °C
  despite physical voltages on either side.

None of these probes covers the `ss` failure at 3.30 V (−46.893 V). They
recover one exact failed temperature and leave the other failures open.

### `hot-pnp`: one small PNP from VOUT through three resistor units into VA

Best box at `sf` (102.52 ppm/°C), worst at `fs` (135.54 ppm/°C). Every
corner fails the TC row; the accuracy row passes where the sweep stays on
the operating point. At 2.97 V the sweep leaves it for `tt`, `ss`, `ff` and
`fs` (`vref_max` 2.11–2.33 V, supply current up to 438 µA).

On the 33 corners within the accuracy window, box TC falls by
23.4–39.9 ppm/°C relative to stock and hot supply current rises by
10.4–14.4 µA, about 2.2–2.8 ppm/°C per additional µA.

## Decision

**No candidate is recommended for design-in.** As measured, none clears
`< 50 ppm/°C` at 45 of 45 corners with the accuracy row intact, so the
study's stop rule applies: record it and do not extend the search here. No
regression bench was run, because only survivors get one, and no design-in
follow-up is filed.

**Rows 3a and 3b stay the disclosed FAIL DR-009 made them.** This record
flips nothing: under `klt signoff --manifest` they grade `met` only after a
design-in lands and passes the schematic and the extracted-layout evidence.

**Next lever: the resistor-TC compensation of `mixed-r1`.** Its estimated
addition is 69.24 µm², and it clears the TC row at 33 of 45 corners. A
design-in recommendation would require both checks below.

1. Establish the intended operating point at the unresolved temperatures and
   measure TC on that branch across all 45 corners. The available probes
   establish neither full-corner operation nor a bench-only remedy.
2. The independent resistor-TC check the sizing record already requires: the
   single-length experiment disagreed with the xhigh-poly model card's
   temperature coefficient, and this variant's result rests on that card.

**Fallback lever: the identical-unit pair with a re-null.** Estimate the
ratio change at fixed branch current using the same `tt`, 3.30 V replay.
On the [candidate netlist](../../sim/tc-curvature-candidates/netlist-snapshots/20261219-223436-efe6d058-unit-pair-output-voltage-tc.spice),
run the pinned `dc temp -40 125 11` sweep and print the drop across R1,
`v(xbg.vb) - v(xbg.vbq)`, along with `v(vref)`. R1's drop rises from
48.1954 mV at −40 °C to 82.8100 mV at 125 °C. With `K = R2/R1`, a change
ΔK adds approximately ΔK × V(R1) to VREF. Equalizing the endpoints gives
ΔK ≈ 15.237 / (82.8100 − 48.1954) = 0.440. One coarse R2 unit adds 1/7
to K, so this takes `n_r2` from 51 to about 54.

Interpolating the 26 and 37 °C samples gives V(R1) = 62.447 mV and VREF =
1.211882 V at 27 °C. The continuous-ratio estimate is then 1.211882 V +
0.440 × 0.062447 V ≈ 1.2394 V, about 15.4 mV above the 1.224 V ceiling at
this corner. Equal endpoints alone do not establish a passing box TC.

For a footprint estimate, suppose the CTAT current is reduced enough to
restore the original 27 °C VREF. The 27.5 mV shift above implies a current
reduction factor `f ≈ exp(27.5 / (1.028 × 25.86)) ≈ 2.81` using the
[sizing record](../../sim/tc-curvature-candidates/records/20261120-sizing.md)'s
PNP approximation (voltages in mV). R1 then grows from 7 to 7f equivalent
coarse units. With the netlist's initial K ≈ 7.773, each R2 leg grows from
7K to 7f(K + ΔK) such units. Together the three legs add about 227 units.
The [September R2 array](../../layout/bandgap-core/reports/20260923-070209-dbd57a9/res_r2.gen.json)
occupies 75.58 × 13.60 µm for 98 coarse units, or about 10.49 µm²/unit.
The estimated resistor addition is **2,380 µm²**, or **2,590 µm² including
the unit pair** (about 87 % of current headroom before routing and packing).
Current scaling, integer sizing and full-corner performance would need
verification on a revised circuit.

## Alternatives considered

- **Recommend `mixed-r1` now on its 33 on-branch corners.** Rejected. The
  bound requires 45 of 45; 12 corners are measured FAILs, whatever their
  cause.
- **Spend the one allowed revision on `unit-pair`.** The first-order endpoint
  re-null exceeds the accuracy ceiling at `tt`, 3.30 V. A lower branch
  current would require sizing and measuring a different operating point.
- **Spend it on `hot-pnp`.** Not spent. Closing the remaining 85.5 ppm/°C at
  `fs` needs roughly 31–39 µA more hot current on top of the 43.12 µA it
  already draws there, for about 74–82 µA against the `< 50 µA` row.
- **Spend it on `mixed-r1`.** The 33 passing corners support investigating
  resistor compensation. The probes recover one `ss` point and leave the
  remaining failed temperatures unresolved, so the evidence does not yet
  identify a circuit revision.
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
- All three screened footprints fit the remaining 2,972.972 µm². The
  measured TC of `unit-pair` and `hot-pnp` exceeds the limit even on sweeps
  within the accuracy window. For `mixed-r1`, 33 corners pass and 12 fail.
  Its electrical operation across the full matrix remains unverified.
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
