# sky130-bandgap

A bandgap voltage reference on the [sky130](https://github.com/google/skywater-pdk)
open PDK, designed end-to-end by AI agents driving
[klayout-tools](https://github.com/2AMLogic/klayout-tools) and the open-source
xschem + ngspice analog flow.

![fleet burndown](https://raw.githubusercontent.com/2AMLogic/2am/main/fleet-metrics/charts/sky130-bandgap.svg)

**Status: active development, not spec-conformant.** The routed bandgap core
passes DRC, HV DRC and supply/tie ERC. All 18 declared met1 nets are routed, and
the amplifier terminal census is clean. LVS with device combination reports
`match`, with five non-error entries.
[Layout record](layout/bandgap-core/reports/20261215-112700-c25182b6/record.md)

**Post-layout `vref` reads high.** In the netlist extracted from that layout
(a model, not silicon), `vref` at 27 °C is **1.2268–1.2291 V** across 15 process
and supply corners, about 2 % above the 1.20 V nominal. Over −40…125 °C,
`vref_min` is 1.2069–1.2113 V, `vref_max` is 1.2311–1.2327 V and box TC is
105–125 ppm/°C. Spec row 1b (1.176–1.224 V) still **fails 15/15**, on the high
side. [Output-voltage and TC record](sim/output-voltage-tc-post-layout/records/20261227-191637-333be490.md)

The earlier 1.002–1.007 V reading is superseded. That shortfall was an
extraction artifact, from how `klt`'s scalar per-net resistance was spread over
terminals (single-corner probes in [#974](https://github.com/2AMLogic/sky130-bandgap/issues/974);
graph-based re-extraction in [#613](https://github.com/2AMLogic/sky130-bandgap/issues/613) / [PR #991](https://github.com/2AMLogic/sky130-bandgap/pull/991)).
The remaining +17 mV against the schematic is attributed to resistor-chain
interconnect; how much of it is a head/contact term counted twice is an
unconfirmed hypothesis
([pex-native attribution](sim/pex-native/README.md)). The extractor's resistor
terminal convention ([klayout-tools#11573](https://github.com/2AMLogic/klayout-tools/issues/11573)) has not been re-measured
here; [#1003](https://github.com/2AMLogic/sky130-bandgap/issues/1003) tracks that. Treat 1.227–1.229 V as the current
extracted reading, not a settled silicon expectation.

The output-voltage/TC and both startup-timing post-layout benches (ramp and
time) report an overall failure. The block has yet to reach tape-out or silicon
measurement.

The table combines the schematic verdicts in section 2 of the
[characterization report](design/block-characterization-report.md) with the
post-layout measurements. Rows for other benches may cite earlier records.

| Spec row | Verdict | Where |
|---|---|---|
| Output reference, ±2% untrimmed | Schematic **PASS 45/45**; mismatch MC graded on three separate layers — evidence **present**, ≥50% harness sanity floor **PASS** (81–97% yield inside the window; 9 710 / 5 000 / 5 000 converged draws at −40 / 27 / 125 °C on the 2026-12-19 campaign under the `f6eeac7` pin), **DR-005 3σ spec FAIL** (mean±3σ falls outside [1.176, 1.224] V at all three temperatures; `tt_mm` is local-mismatch only, no joint process×mismatch evidence; see `sim/monte-carlo-untrimmed/records/20261219-163028-d45bfd82-dr005-qualification.md`; failure diagnosis and correction scenarios: `sim/monte-carlo-untrimmed/records/20261219-163028-d45bfd82-dr005-diagnosis-r5.md`). Post-layout (extracted, not silicon) **FAIL 15/15**, high: `vref_27` 1.2268–1.2291 V, `vref_min`/`vref_max` 1.2069–1.2113 / 1.2311–1.2327 V | report rows 1a–1c. [Output and TC](sim/output-voltage-tc-post-layout/records/20261227-191637-333be490.md) |
| Trim | Two layers, graded separately. **DR-002 engineering checks: PASS** (schematic-level, 15/15 corners) — monotonic, downward span 38.46–38.75 mV, LSB 2.404–2.422 mV/code (≤ 3.000), re-derived at the current `n_r2=51` design. **DR-005 ratified-spec qualification: FAIL** — range ≥ ±5% not demonstrated (0 mV up, 38.46–38.75 mV = 3.2% down, vs 60 mV each way; DR-002 certifies downward trim only), ≥ 5-bit coverage not demonstrated (17 codes = 4.09 bits); resolution ≤ 0.25%/step passes (0.2025%). The "magnitude only" wording is undefined in DR-005 (narrow operator question disclosed, range not waived). **Post-layout (extracted layout, codes other than 0 constructed): DR-002 FAIL on LSB** — span 55.44–56.25 mV, monotonic 15/15, mean step (span/16) 3.465–3.516 mV against ≤ 3.000 mV (FAIL 15/15); see the record's stated extraction limits | report row 2; `sim/trim-lsb-chained/records/20261008-163545-ffa415c-dr005-qualification.md`, `sim/trim-lsb-extracted/records/20261229-225455-c140771d.md` |
| Temp coefficient, `< 50 ppm/°C` | **FAIL at every corner**. Schematic box TC is 142–159 ppm/°C. The extracted layout reads 105–125 ppm/°C across 15 corners. | report rows 3a–3b. [DR-009](spec/decision-records/DR-009-tc-floor-disposition-defer-curvature-correction.md), [Output and TC](sim/output-voltage-tc-post-layout/records/20261227-191637-333be490.md) |
| PSRR, `> 60 dB` DC–1 kHz | The bare-core schematic **passes 45/45** corners. With the level-flag injector, the schematic **passes 45/45** (worst 65.64 dB) and its eleven-device layout **passes 45/45** (worst 66.02 dB). On the earlier diode-connected injector the schematic failed 24/45 and its layout 27/45. | report rows 4a, 4b and 4d. [DR-022](spec/decision-records/DR-022-startup-injector-level-flag-clamp-clears-psrr-but-fails-startup-stability-standing-current-and-latched-revision-loses-eviction.md), [Post-layout PSRR record](sim/psrr-dc-post-layout/records/20261216-121758-ae4c8352.md) |
| Supply, 3.3 V ±10% | Schematic operability and line regulation **PASS**. On the eleven-device layout the post-layout sweep measures 0.0034–0.031 %/V; line regulation **passes 15/15** (0.026–0.231 mV against 48 mV). Four 125 °C corners miss the bench’s 1.14 V nominal-output sanity floor by 2.8–3.9 mV, so the record reads 11/15. | report rows 5–5c. [Line regulation](sim/line-regulation-post-layout/records/20261216-122107-ae4c8352.md) |
| Iq, `< 50 µA` | Schematic **PASS 45/45**. Extracted Iq is 10.16–18.32 µA across all 45 corners. The bench records **15/45 failures** on its separate 1 V reference-voltage floor. | report rows 6a–6c. [Quiescent current](sim/quiescent-current-post-layout/records/20261124-181542-d436ab4c.md) |
| Area, `< 0.08 mm²` | **PASS**. The routed cell occupies 75,481 µm². | report row 7. [DR-007](spec/decision-records/DR-007-mcc-area-budget.md), [layout record](layout/bandgap-core/reports/20261124-181030-d436ab4c/record.md) |
| Startup, self-starting `< 1 ms` | Schematic self-starting **PASS 45/45** on the level-flag injector; the schematic ramp checks pass 45/45. On its eleven-device layout the startup-time bench **fails 1/45**: `sf, −40 °C, 2.97 V` starts in 1.41 ms, which a single-corner probe attributes to the `GDRV` net's parasitic capacitance. Ramp and stability have not been re-measured on that layout (six-device layout: ramp fails 45/45, stability fails 8/8). | report rows 8a–8e. [DR-010](spec/decision-records/DR-010-startup-ramp-vref-spread-settling-tail.md), [time](sim/startup-time-post-layout/records/20261216-122308-ae4c8352.md), [ramp](sim/startup-ramp-post-layout/records/20261124-181545-d436ab4c.md), [stability](sim/startup-stability-post-layout/records/20261124-182029-d436ab4c.md) |

LVS determinism, the `combine_devices` resistor accounting, the `MCC` cap and
the pinned `klt` build are explained in
[`layout/README.md`](layout/README.md#routing-the-core-and-closing-on-lvs-issue-62)
and `layout/matching-plan.md` (Sections 7bb/7cc/7ff); the `klt` pin is
`klayout-tools==0.8.0` (`layout/requirements.txt`), and
[klayout-tools#2374](https://github.com/2AMLogic/klayout-tools/issues/2374)
no longer holds it back: the 1000-repeat re-measure in
`layout/bandgap-core/combine-determinism/20261022-070000-e6e4be0/` shows the
combine nondeterminism does not occur from 0.7.0 on.
What remains: curvature correction (the TC row stays a disclosed FAIL until it
lands), the injector PSRR fix, and the operator tier award.

**The T1/bronze checklist state is graded, not hand-read**:
[`signoff/README.md`](signoff/README.md) — this block's machine-graded
gap-to-T1 tracker, an eleven-row `klt signoff --manifest` verdict — is the
current verdict of record (today: **9/11 T1 items graded `met`**; see that
file's row-by-row table for why each remaining row is `unmet` and what would
close it) — no bronze/T1 claim is made here.

**Built agent-native.** Every schematic, testbench, decision record, and
line of documentation in this repo was produced by AI agents working from
a ratified spec and an append-only evidence trail — not human-authored
work that agents merely assisted with. Verification is the product: every
claim traces to a testbench result recorded under PVT corners in `sim/`.
Where the agents hit friction with the open-source tooling — most often
[klayout-tools](https://github.com/2AMLogic/klayout-tools), the layout /
DRC / LVS driver — that friction gets filed as a public issue against the
tool itself, so the fix benefits everyone using sky130, not just this repo.

## Target specification (ratified — see [DR-005](spec/decision-records/DR-005-ratify-target-spec.md), issue #1; PSRR row amended by [DR-006](spec/decision-records/DR-006-psrr-frequency-qualification.md), issue #123)

| Parameter | Target | Stretch |
|---|---|---|
| Output reference | 1.20 V ±2% untrimmed (3σ, mismatch MC N≥300 + process corners, −40…125 °C) | ±0.5% trimmed (3σ, 1-point trim) |
| Trim | 1-point resistor trim (binary-weighted segments, `res_high_po`), range ≥ ±5%, resolution ≤ 0.25%/step (≥5 bits equiv.), magnitude only, at 27 °C | — |
| Temp coefficient (−40…125 °C) | < 50 ppm/°C (box method) | < 20 ppm/°C (curvature correction) |
| PSRR | > 60 dB DC–1 kHz | > 30 dB @ 1 MHz |
| Supply | 3.3 V ±10% | 1.8 V-core Banba variant |
| Iq | < 50 µA | < 20 µA |
| Area | < 0.08 mm² (DR-007; relaxed from 0.05 to fit the drawn `MCC` cap) | — |
| Startup | self-starting, < 1 ms | — |

Port parity note: spec mirrors gf180-bandgap deliberately — same block,
two PDKs is the portability proof. The PSRR row is stated in the same
frequency-qualified form gf180-bandgap uses (`> 60 dB DC–1 kHz` target,
`> 30 dB @ 1 MHz` stretch) as of DR-006 — closing the one deferred
port-parity gap DR-005 flagged.

## Not for 1.8 V supplies

**Do not select this block for a 1.8 V ±10% (1.62–1.98 V) rail, including for
operation from −40 to 125 °C.** The reason is the supply voltage: the only
supply range this block supports is **2.97–3.63 V** (3.3 V ±10%), as scoped by
[DR-001](spec/decision-records/DR-001-supply-flavor-scope.md). A 1.8 V
reference would be a separate proposal, with no delivery commitment.

## DC load on VREF

**A 600 kΩ divider from VREF to ground (about 2 µA) is within the supported
load, at schematic level.** The supported steady-state load is **500 kΩ or
more to ground** (at most about 2.45 µA), with VREF moving **no more than
1 mV** from its open-circuit value.

This is a characterized rating from simulation. It is not a row of the
ratified target table below and does not change that table.

Measured over 45 points (tt/ss/ff/sf/fs × −40/27/125 °C × 2.97/3.30/3.63 V),
with each loaded value compared to the unloaded value at the same point. "Core"
is `design/bandgap_core.sch`; "with injector" adds
`design/startup_injector.sch`.

| Circuit | Load | VREF range (V) | Worst shift from unloaded | Worst-shift corner |
|---|---|---|---|---|
| Core | none | 1.18603–1.21754 | — | — |
| Core | 600 kΩ | 1.18614–1.21763 | +0.122 mV | sf, 125 °C, 2.97 V |
| Core | 500 kΩ | 1.18616–1.21764 | +0.147 mV | sf, 125 °C, 2.97 V |
| With injector | none | 1.18608–1.21755 | — | — |
| With injector | 600 kΩ | 1.18619–1.21763 | +0.110 mV | fs, 125 °C, 2.97 V |
| With injector | 500 kΩ | 1.18621–1.21764 | +0.133 mV | fs, 125 °C, 2.97 V |

No unloaded point fails: all are inside 1.176–1.224 V, and so are all loaded
points. Per-corner values:
[load-regulation record](sim/load-regulation/records/20261228-221204-b9809c90.md).

Not covered, so do not rely on it:

- **The drawn layout.** Load was not simulated on the extracted netlist, whose
  unloaded output is already outside the target, on the high side (see Status
  above).
- **Anything but the DC operating point.** Startup, load steps, loop stability,
  noise and PSRR with a load attached are unmeasured.
- **Mismatch and component spread.** No Monte Carlo, no `ll`/`hh` resistor
  corners, ideal load resistor, trim code 0 only.
- **Loads below 500 kΩ, capacitive loads, and current sourced into VREF.**

## Environment setup

Bootstrapping the open-source flow (xschem + ngspice + sky130 PDK via
ciel) on a dev machine, plus a smoke test proving the toolchain works
end-to-end: see [`docs/environment-setup.md`](docs/environment-setup.md).

Where the block stands and what work comes next:
[`docs/ROADMAP.md`](docs/ROADMAP.md) (the verdict of record remains
`signoff/signoff-report.json`).

Operating the AI agent fleet against this repo — in particular keeping a
dispatch host's checkout current so agents do not run stale role
definitions: see
the fleet's private operations runbooks (the host-hygiene note that used to live here was moved out on 2026-08-21 — it is about the dispatch hosts, not this design).

## Layout

```
spec/          ratified spec + decision records
design/        schematics / netlists (xschem)
sim/           testbenches + PVT corner results (ngspice)
layout/        GDS + DRC/LVS reports (klayout-tools driven)
signoff/       machine-graded T1 signoff report, pinned inputs, manifest, regenerate script
scripts/       CI check scripts (scripts/ci/: signoff pin and freshness checks)
docs/          environment setup
ratification/  ee-key and market-key ratification rubrics
measurements/  silicon characterization (empty until tape-out; only a .gitkeep today)
reuse.lock.json  reuse-lock bookkeeping against the sibling opamp repo
WORK_PLAN.md   guide-generated work plan (do not hand-edit)
WORK_LOG.md    guide-generated log of merged PRs and closed issues (do not hand-edit)
package.json   npm scripts for lint, test and CI checks
loom.sh        convenience wrapper to start the Loom daemon
CLAUDE.md      agent instructions
LICENSE        Apache License 2.0
.gitattributes, .gitignore  git configuration
```

## History

This repo was developed privately from its first commit (2026-07-28) and
opened to the public on 2026-07-31. The full git history was kept intact
through that transition rather than squashed or rewritten, because evidence
records under `sim/*/records/` cite commit SHAs as provenance — rewriting
history would invalidate those citations.

## License

Apache License 2.0 — see [LICENSE](LICENSE).
