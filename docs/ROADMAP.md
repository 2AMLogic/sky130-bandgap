# Roadmap

A bandgap voltage reference on the sky130 open PDK, designed and verified by AI
agents with xschem, ngspice and klayout-tools (`klt`); this file says where the
block stands and what work comes next.

**Status as of 2026-12-25**, with every figure read from `main` @ `64a21ab7`.
The graded verdict of record is
[`signoff/signoff-report.json`](../signoff/signoff-report.json) and the per-row
detail is in
[`design/block-characterization-report.md`](../design/block-characterization-report.md);
this file only summarizes them. The T1 gap tracker is #436.

## Where it stands

Layout-complete, not spec-conformant. `klt signoff` (pinned klayout-tools
0.10.0, `layout/requirements.txt`) grades **9 of 11 T1 items `met`**:

| T1 item | Verdict | Evidence |
|---|---|---|
| 1 Design sources | met | [`signoff/attest/item-1.evidence.json`](../signoff/attest/item-1.evidence.json) |
| 2 Layout | met | [`signoff/attest/item-2.evidence.json`](../signoff/attest/item-2.evidence.json) |
| 3 DRC clean | met | [`drc.json`](../layout/bandgap-core/reports/20260923-070209-dbd57a9/drc.json); 8 rule-free layers disclosed in [`signoff/README.md`](../signoff/README.md) |
| 4 LVS clean | met | [`lvs.combined.json`](../layout/bandgap-core/reports/20261022-070000-e6e4be0/lvs.combined.json), 22/22 devices |
| 5 Full corner verification | unmet, `check_failed` | 14 envelopes in `sim/signoff-envelopes/`; rows 1b, 3a, 3b and 8d fail |
| 6 Monte Carlo | met | [`klt-yield.json`](../sim/monte-carlo-untrimmed/records/20261219-163028-d45bfd82-klt-yield.json): sample size sufficient on every measurement, negative control detected |
| 7 Post-layout verification | unmet, `check_failed` | [`pex-stdout.json`](../sim/pex-native/records/20261120-pdk-bound/pex-stdout.json); 45 of 45 graded deltas out of limit |
| 8 Characterization report | met | `design/block-characterization-report.md` |
| 9 Testbenches shipped | met | [`signoff/attest/item-9.evidence.json`](../signoff/attest/item-9.evidence.json) |
| 10 Repo hygiene | met | [`signoff/attest/item-10.evidence.json`](../signoff/attest/item-10.evidence.json) |
| 11 Power delivery (structural) | met | [`erc.20260923-070209-dbd57a9.json`](../layout/bandgap-core/erc/20261022-072429-9eb67913/erc.20260923-070209-dbd57a9.json) |

The failing item-5 rows, in the repo's own row numbering:

- **1b**, post-layout `vref_min` 0.920–0.946 V, below the 1.176 V floor at all
  15 corners, with `vref_27` at 1.002–1.007 V
  ([`20261124-181216-d436ab4c`](../sim/output-voltage-tc-post-layout/records/20261124-181216-d436ab4c.md)).
- **3a**, schematic box TC 142.44–158.97 ppm/°C at all 45 corners, against
  `< 50 ppm/°C`
  ([`20261112-072452-f9871d93`](../sim/output-voltage-tc/records/20261112-072452-f9871d93.md)).
- **3b**, post-layout box TC 650.7–796.9 ppm/°C at all 15 corners (the row-1b
  record).
- **8d**, post-layout startup ramp: `t_start_s` was not found in the ngspice
  output at all 15 corners at 125 °C, so the envelope fails 15 of 45 corners
  and the record's own verdict is FAIL 45/45
  ([`20261124-181545-d436ab4c`](../sim/startup-ramp-post-layout/records/20261124-181545-d436ab4c.md)).

Row **4b** passes: post-layout PSRR is 66.02–80.13 dB against the 60 dB floor
at 45 of 45 corners
([`20261216-121758-ae4c8352`](../sim/psrr-dc-post-layout/records/20261216-121758-ae4c8352.md)).

The graded rows are not all measured on one cell. Rows 1b, 3b and 8d are
measured on layout record `20261124-181030-d436ab4c`, row 4b on the
eleven-device record `20261215-112700-c25182b6` that `LATEST` selects, and
items 2, 3 and 11 cite the September record `20260923-070209-dbd57a9`.

Three more ratified rows fail outside the report's `failed_rows`:

- **1c**, untrimmed 3σ accuracy: mean ± 3σ falls outside 1.176–1.224 V at
  −40, 27 and 125 °C. The upper bound is 14.4 mV and 7.8 mV above the ceiling
  at −40 °C and 27 °C, and the lower bound is 11.8 mV below the floor at
  125 °C, on 9 710 / 5 000 / 5 000 converged draws
  ([qualification record](../sim/monte-carlo-untrimmed/records/20261219-163028-d45bfd82-dr005-qualification.md)).
  Item 5 declares this row a gap and item 6 grades the Monte Carlo evidence
  sufficient; the row itself fails.
- **2**, trim: the DR-005 qualification fails on range (0 mV up and
  38.46–38.75 mV, 3.2 %, down, against 60 mV each way) and on code coverage
  (17 codes, 4.09 bits, against 32 codes). Resolution passes, at 0.2025 %
  against 0.25 %
  ([`20261112-224417-24a14a1`](../sim/trim-lsb-chained/records/20261112-224417-24a14a1.md)).
  Item 5 declares this row a gap.
- **8e**, post-layout startup time: `sf, −40 °C, 2.97 V` starts in 1.4075 ms
  against `< 1 ms`, the one miss in 45 corners
  ([`20261216-122308-ae4c8352`](../sim/startup-time-post-layout/records/20261216-122308-ae4c8352.md)).
  The `startup-time` benches are bound to no signoff envelope.

Item 7's cited record has every graded delta out of limit: `vref_27` is
27.4–28.0 mV lower extracted than schematic at every corner, against a 5 mV
limit, and `vref_min` and `vref_max` are 22.3–35.3 mV lower, against 10 mV
([`graded-deltas.json`](../sim/pex-native/records/20261120-pdk-bound/graded-deltas.json)).
The graph-resistance work on that gap has reached this point:

- At the 0.10.0 pin, with `--resistance-graph --resistance-network`, klt wrote
  a reduced network for `VBQ` and fell back to a legacy star on `VB`, `VA` and
  `VOUT`
  ([`20261211-resistance-network`](../sim/pex-native/records/20261211-resistance-network/extract-only.json)).
- A source build of the `v0.10.1` tag wrote reduced networks on all four
  ([`20261211-v0.10.1-tag`](../sim/pex-native/records/20261211-v0.10.1-tag/graph-summary.json)).
- The upstream fix ([klayout-tools#6899](https://github.com/2AMLogic/klayout-tools/issues/6899))
  and its release tracker ([klayout-tools#9388](https://github.com/2AMLogic/klayout-tools/issues/9388))
  are closed and 0.10.1 is published on PyPI, but the pin is still 0.10.0
  (`layout/requirements.txt`, `scripts/ci/check_signoff_freshness.py`).

Neither extraction is a measurement, and both ran on layout record
`20261124-181030-d436ab4c`, not on the record `LATEST` selects. That is the
first step of #613.

## Now

1. **Re-extract with graph-derived net resistance, then re-measure the
   post-layout rows on it (#613).** It covers item 7, row 1b and the
   post-layout re-measurement of rows 3b, 4b, 5c, 6b, 8b and 8d on one
   snapshot. The upstream fix is released, so the first step is open: qualify
   the published 0.10.1-or-later wheel on the layout `LATEST` selects, then
   bump the pin, in its own PR if another grade moves. The native 15-corner
   record and the bench re-runs then need a fleet worker with the
   `batch-runner-submit` profile. Done when the signoff report is regenerated
   from those records, with any remaining out-of-limit delta or failing row
   attributed and a bounded follow-up filed per cause.
2. **Make post-layout startup time pass at `sf, −40 °C, 2.97 V` (#940).** This
   is row 8e of the characterization report, `sim/startup-time-post-layout`,
   not signoff row 8d. PR #948 (draft) narrows the startup sense transistor
   and reports the corner passing on a local extraction that is not a
   published record; the standing verdict is FAIL 44/45. It waits on a fleet
   host with the artifact broker and the `batch-runner-submit` profile to
   publish the layout record and the 45-corner bench records.

Rows 8d and 8e are different benches on different cells. Row 8d is
`sim/startup-ramp-post-layout`, measured on the six-device layout
`20261124-181030-d436ab4c`, and it is the one with a signoff envelope. Row 8e
is `sim/startup-time-post-layout`, measured on the eleven-device layout
`20261215-112700-c25182b6`. Clearing #940 does not by itself clear row 8d.

The two Now items interact: #940's fix redraws the cell, so a post-layout row
that #613 re-measures on today's layout describes an older cell once #940
lands.

## Blocked and waiting

| Item | Waiting on |
|---|---|
| Row 1c, untrimmed 3σ accuracy (#956) | The operator's ruling, which follows a ranked decision block from Curator that is not yet published. The block ranks three paths: authorize a qualification Monte Carlo campaign for a corrected design, record the row as a measured FAIL that trim must cover, or another lever. No compute is authorized before the ruling. The diagnosis names the mean's cold-to-hot excursion as the primary correction target ([`…-dr005-diagnosis-r5`](../sim/monte-carlo-untrimmed/records/20261219-163028-d45bfd82-dr005-diagnosis-r5.md)), and the `mixed-r1` scenario it screens rests on the lever in the next row. |
| Rows 3a/3b, temperature coefficient | A direction decision; nothing is filed. Both rows stay the disclosed FAIL of [DR-009](../spec/decision-records/DR-009-tc-floor-disposition-defer-curvature-correction.md). [DR-026](../spec/decision-records/DR-026-tc-correction-screen-three-candidates-none-clears-row-3a-as-measured.md) screened three schematic corrections and none clears `< 50 ppm/°C` at 45 of 45 corners. Its next lever, `mixed-r1`, was then replayed sample by sample (#958, closed) and stays unqualified: 12 of 45 corners make no TC claim, and the xhigh-poly resistor the compensation rests on reads −17.6 ppm/°C under ngspice against −2357 ppm/°C for a card-faithful copy, with which the candidate's box TC at `tt`, 3.30 V is 648 against 34 ppm/°C ([qualification](../sim/tc-curvature-candidates/qualification/README.md), [resistor record](../sim/tc-curvature-candidates/qualification/records/20261220-054624-c5401f39-mixed-r1-xhigh-resistor-tc.md)). |

Issues outside this lane, such as repo hygiene, are filed and dispatched
separately and are not tracked here.

## Later

- **Post-layout trim check.** A `trim-lsb-chained` run on the extracted chain.
  Nothing blocks it and no issue is filed; the README lists it as not done.
- **Monte Carlo breakdown under the current PDK pin.** The PNP, resistor and
  MOS contributor breakdown, the MC-off control and the second-seed check
  still rest on the 2026-08-17 record
  ([`20260817-121131-d7d85b6`](../sim/monte-carlo-untrimmed/records/20260817-121131-d7d85b6.md)).
  Re-running them needs a fleet submit that no issue carries.
- **Trim range.** The ratified row asks for ±5 %; the design trims 3.2 % down
  and nothing up. Re-sizing the network waits on the "magnitude only"
  question below.

## Not planned

- Relaxing a ratified spec row to make a result pass (`CLAUDE.md`). A failing
  row stays a disclosed FAIL until the design changes or a decision record
  changes the spec.
- The stretch targets in the README's spec table, the 1.8 V-core variant
  included.

## Open direction questions

These are for the operator; agents do not settle them.

1. **Trim, "magnitude only."** [DR-005](../spec/decision-records/DR-005-ratify-target-spec.md#L41)
   ratifies "range ≥ ±5%, resolution ≤ 0.25%/step (≥5 bits equiv.), magnitude
   only". Does "magnitude only" allow a one-sided trim, so that only one
   direction must reach 5 %? The trim record reads the row as both directions
   and leaves the question open. The range verdict is the same either way,
   because the 3.2 % downward range is itself below 5 %.
2. **Row 1c.** Which of the three ranked paths to take, as described under
   "Blocked and waiting".
3. **Rows 3a/3b.** Whether to direct a further TC-correction scope after
   DR-026 and #958, or to keep carrying the FAIL. DR-009 deferred that scope
   to operator direction.
