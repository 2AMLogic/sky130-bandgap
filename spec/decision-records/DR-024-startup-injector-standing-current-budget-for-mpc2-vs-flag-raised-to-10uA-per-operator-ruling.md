# DR-024: Startup-injector standing-current budget for `mpc2_vs_flag` — `i_su_standing` and `i_standing` limits raised to 10 uA

- **Status**: proposed; **held for operator review** (this edits a measurement limit). DR-006's `>= 60 dB`
  PSRR floor, the `itrav_min >= 1e-9 A` floor and the `dvref` bound are **not** changed.
- **Date**: 2026-12-10 (all numbers under open_pdks `f6eeac7`).
- **Decided by**: operator ruling on #368, option `a`, 2026-12-09 (round `20261209-r33`, `r33-q65`):
  "proceed with a decision record ruling on the standing-current budget for the flag candidate".
  The ruling gives no numeric limits; the values below were derived by Loom Builder agent (issue #368)
  from the measurements, by the rule stated in the issue (smallest round value covering the 45-corner
  worst case, margin shown). The operator reviews them on the PR.
- **Continues**: [DR-022](DR-022-startup-injector-level-flag-clamp-clears-psrr-but-fails-startup-stability-standing-current-and-latched-revision-loses-eviction.md).

## Context

DR-022: `mpc2_vs_flag` clears `psrr_band_min >= 65.6 dB` at all 45 corners and the window-edge eviction
floor, but its always-on flag load `XMFL` conducts through `XMFI` while the core runs, so the injector's
ground-return current (`i_su_standing`) is 2-6 uA against a `<= 0.2 uA` limit, and `i_standing` against
`<= 1 uA`. The one allowed revision (`mpc2_vs_flaglatch`) fixed standing current but lost `tt/27/2.97`
eviction (1.3e-11 A). The standing-current budget is small against the core (about 25-40 uA of supply
current; `isup_dut` here is 23.8-36.4 uA), so 2-6 uA is roughly 6-20 % of it — that is the cost the
operator accepted by ruling `a`. No ratified spec row binds these two measurements
(`sim/signoff-envelopes/startup-stability.8a.klt-sim.json`); they are bounds in
`sim/startup-stability/experiment.json`.

## Measurement (all 45 corners, `mpc2_vs_flag` applied to `design/startup_injector.sch`, reverted afterwards)

Evidence, all under `sim/startup-stability/records/` (append-only):

- `20261210-000404-5da803f7` — full 45-corner batch run, candidate applied. 44 corners measured; `sf/-40/3.30`
  lost to `batch_no_capacity` after the 600 s wait.
- `20261210-001806-5da803f7` — single-corner local re-measure of `sf/-40/3.30` (allowed: single unit).
  Same netlist, same pin; the solver is deterministic (see the reproduction note on `-001956`).
- `20261210-001847-5da803f7`, `20261210-001910-5da803f7` — single-corner re-checks of `fs/125/3.30` and
  `fs/125/3.63` (the `dvref` re-check noted in PR #509).
- `20261210-001956-5da803f7` — second full batch attempt **after** the limits below were written into
  `experiment.json`. The fleet refused 7 corners (`batch_no_capacity`), so it is a 38-corner partial record;
  all 38 shared corners reproduce the first run's values exactly (no differing `i_su_standing`, `i_standing`,
  `itrav_min`, `dvref`). Under the new limits 36 of those 38 pass; the two that fail are the `fs/125` corners
  below. No local grid was run.

Per-corner values (union of `-000404` and `-001806`; every one of the 45 corners measured,
`ncross_su = 1` at every corner):

| corner | `i_su_standing` (uA) | `i_standing` (uA) | `itrav_min` (A) | `dvref` (mV) | `ncross_bare` |
|---|---|---|---|---|---|
| `tt_-40c_2.97v` | 3.187 | 3.187 | 2.691e-04 | 0.000 | 1 |
| `tt_-40c_3.30v` | 4.248 | 4.248 | 3.905e-04 | 0.000 | 1 |
| `tt_-40c_3.63v` | 5.429 | 5.429 | 5.778e-04 | 0.001 | 1 |
| `tt_27c_2.97v` | 2.606 | 2.606 | 4.645e-09 | 0.001 | 1 |
| `tt_27c_3.30v` | 3.427 | 3.426 | 7.461e-09 | -0.035 | 1 |
| `tt_27c_3.63v` | 4.343 | 4.343 | 3.885e-05 | 0.018 | 1 |
| `tt_125c_2.97v` | 2.173 | 2.181 | 5.890e-09 | 0.172 | 1 |
| `tt_125c_3.30v` | 2.813 | 2.823 | 7.150e-08 | 0.220 | 1 |
| `tt_125c_3.63v` | 3.528 | 3.537 | 3.402e-07 | 0.197 | 1 |
| `ss_-40c_2.97v` | 2.925 | 2.925 | 4.494e-04 | 0.000 | 1 |
| `ss_-40c_3.30v` | 3.919 | 3.919 | 5.088e-04 | 0.000 | 1 |
| `ss_-40c_3.63v` | 5.026 | 5.027 | 6.855e-04 | 0.003 | 1 |
| `ss_27c_2.97v` | 2.395 | 2.395 | 4.580e-07 | 0.001 | 1 |
| `ss_27c_3.30v` | 3.164 | 3.164 | 2.096e-07 | 0.001 | 1 |
| `ss_27c_3.63v` | 4.022 | 4.023 | 2.585e-04 | 0.001 | 1 |
| `ss_125c_2.97v` | 2.001 | 2.005 | 1.871e-09 | 0.090 | 1 |
| `ss_125c_3.30v` | 2.600 | 2.625 | 2.311e-08 | 0.536 | 1 |
| `ss_125c_3.63v` | 3.270 | 3.275 | 1.722e-07 | 0.113 | 1 |
| `ff_-40c_2.97v` | 3.465 | 3.465 | 1.350e-04 | 0.000 | 1 |
| `ff_-40c_3.30v` | 4.596 | 4.596 | 2.699e-04 | 0.001 | 1 |
| `ff_-40c_3.63v` | 5.852 | 5.852 | 4.561e-04 | 0.001 | 1 |
| `ff_27c_2.97v` | 2.829 | 2.829 | 6.569e-09 | 0.003 | 1 |
| `ff_27c_3.30v` | 3.704 | 3.701 | 1.496e-08 | -0.068 | 1 |
| `ff_27c_3.63v` | 4.678 | 4.680 | 1.899e-07 | 0.041 | 1 |
| `ff_125c_2.97v` | 2.356 | 2.372 | 2.549e-08 | 0.349 | 1 |
| `ff_125c_3.30v` | 3.038 | 3.029 | 1.927e-07 | -0.212 | 1 |
| `ff_125c_3.63v` | 3.799 | 3.819 | 5.954e-07 | 0.415 | 3 |
| `sf_-40c_2.97v` | 2.910 | 2.910 | 5.023e-04 | 0.000 | 1 |
| `sf_-40c_3.30v` | 3.926 | 3.926 | 4.595e-04 | 0.000 | 1 |
| `sf_-40c_3.63v` | 5.061 | 5.062 | 5.927e-04 | 0.001 | 1 |
| `sf_27c_2.97v` | 2.394 | 2.394 | 1.760e-08 | 0.006 | 1 |
| `sf_27c_3.30v` | 3.182 | 3.183 | 2.147e-08 | 0.008 | 1 |
| `sf_27c_3.63v` | 4.064 | 4.080 | 3.743e-08 | 0.305 | 1 |
| `sf_125c_2.97v` | 2.018 | 2.052 | 6.278e-09 | 0.720 | 1 |
| `sf_125c_3.30v` | 2.635 | 2.673 | 1.660e-08 | 0.819 | 1 |
| `sf_125c_3.63v` | 3.328 | 3.371 | 1.777e-07 | 0.922 | 1 |
| `fs_-40c_2.97v` | 3.480 | 3.480 | 2.017e-04 | 0.000 | 1 |
| `fs_-40c_3.30v` | 4.587 | 4.587 | 3.733e-04 | -0.007 | 1 |
| `fs_-40c_3.63v` | 5.813 | 5.813 | 5.961e-04 | 0.001 | 1 |
| `fs_27c_2.97v` | 2.829 | 2.829 | 1.198e-06 | 0.001 | 1 |
| `fs_27c_3.30v` | 3.684 | 3.684 | 6.634e-04 | 0.001 | 1 |
| `fs_27c_3.63v` | 4.633 | 4.633 | 9.709e-04 | 0.001 | 1 |
| `fs_125c_2.97v` | 2.340 | 2.325 | 4.933e-08 | -0.325 | 1 |
| `fs_125c_3.30v` | 3.003 | -358.192 | 3.288e-07 | -1984.500 | 3 |
| `fs_125c_3.63v` | 3.742 | -459.971 | 7.795e-07 | -2315.440 | 3 |

Worst cases over the 45 corners:

- `i_su_standing`: max **5.852 uA** (`ff/-40/3.63`), min 2.001 uA (`ss/125/2.97`).
- `i_standing`: max **5.852 uA** (`ff/-40/3.63`). Its minimum, -459.97 uA at `fs/125/3.63`, is not a
  standing current (see below).
- `itrav_min`: min **1.871e-9 A** (`ss/125/2.97`) — the 1e-9 A floor holds at all 45 corners (1.87x margin).
- `ncross_su = 1` at all 45 corners (single-equilibrium claim holds).

## Decision

Each new limit is the smallest round value that covers the 45-corner worst case with margin:

| limit | old | worst case | candidate round values | **new** | margin |
|---|---|---|---|---|---|
| `i_su_standing` max | 2e-7 A | 5.852e-6 A | 6e-6 (1.03x, too thin), 8e-6 (1.37x), **1e-5 (1.71x)** | **1e-5 A** | 1.71x |
| `i_standing` max | 1e-6 A | 5.852e-6 A (same corner; it is the same current seen through the supply difference) | as above | **1e-5 A** | 1.71x |

Arithmetic: 1e-5 / 5.852e-6 = 1.709. 6e-6 leaves 1.03x, no allowance for any corner the matrix does not contain; 8e-6 gives 1.37x but is not a round value in the decade scheme the other limits use (1e-6, 2e-7, 1e-9); 1e-5 is the smallest round value with a margin above 1.5x. The 1.5x threshold is the Builder's choice and is the number the operator should confirm or change on review. Lower bounds
(`i_su_standing` min -1e-12 A, `i_standing` min -1e-6 A) are unchanged. 10 uA is about 20 % of the
< 50 uA Iq budget; the DR records that cost rather than hiding it.

Changed in `sim/startup-stability/experiment.json`: `i_su_standing.max`, `i_standing.max`, and a pointer
in each note. `git diff` shows no other limit touched.

## Open problem: `fs/125/3.30` and `fs/125/3.63` still fail (not fixed here, not in scope)

With the new limits 43 of 45 corners pass. The two that do not, `fs/125/3.30` and `fs/125/3.63`, fail
`dvref` (-1.98 V, -2.32 V) and `i_standing` (-0.36 mA, -0.46 mA) — the cross-checks that difference the DUT
against the **bare control instance**. At both, `ncross_bare = 3` and the control converged to its railed
branch (the DUT is fine: `vref_dut` 1.186 V, `ncross_su = 1`, `i_su_standing` 3.0 / 3.7 uA, and `itrav_min`
is far above its floor). This reproduces deterministically on the local single-corner runs and on the batch
runs, so it is not a flaky shard. The pre-candidate baseline `20261111-234331-ebc9a64b` passed these corners
because the control happened to settle on the intended branch there; the control is the same circuit, so the
DUT/injector netlist change moves the DC solver's landing point for the control (`dc_homotopy_recovery`
diagnostic). It is a measurement-harness weakness at two hot, fast-NMOS/slow-PMOS corners, not an injector cost.
Fixing it (stronger `.nodeset` seeding on the control, or a control that is not sensitive to the DUT's netlist)
is a testbench change that this issue does not authorise and the issue forbids relaxing `dvref`, so
`startup-stability` is **not** 45/45 against the new limits. The operator should decide whether #315 may
proceed on this evidence or whether a testbench fix is filed first.

## What happens next

#315 certification and layout resume after this DR lands and the operator accepts the limits above and the
two-corner control artefact. The 60 dB PSRR floor, `itrav_min`, and `dvref` remain exactly as ratified.
`design/startup_injector.sch` is **unchanged** in this PR; applying `mpc2_vs_flag` to it belongs to #315.
Fleet note: `-001956` was cut short by fleet capacity; the 45-corner claim rests on `-000404` + `-001806`,
whose per-corner numbers `-001956` reproduces bit-for-bit on the 38 corners it did measure.

## Alternatives considered

- **6e-6 or 8e-6 A**: thinner margin; rejected as above.
- **Keep 0.2 uA / 1 uA**: the ruling rejects this (option `a`).
- **Re-run the lost corners on a larger local grid**: rejected (host rules).

## Spec lines affected

None in `spec/`; `sim/startup-stability/experiment.json` limits `i_su_standing.max` and `i_standing.max`.
