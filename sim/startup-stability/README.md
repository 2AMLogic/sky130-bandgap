# `startup-stability` — record index

Records here are append-only (`sim/README.md`); this index is not a substitute
for that convention, it is a pointer added *alongside* the records so a reader
who lists `records/` does not attribute an old record's numbers to the current
design. Same purpose and format as `sim/output-voltage-tc/README.md` (issue
#55); this one exists because of issue #52.

**Read this before citing any record here.** Three different circuits have been
measured under this slug. Only the newest one is the design in `design/`.

| Record | Design measured | Status |
|---|---|---|
| `20260803-114600-e599e30` | Pre-#41 amp (`amp_m_in=2`) + injector without `MNC` | Superseded. Launched concurrently with `-114658` on one machine; 9 of 12 corners timed out from the contention. |
| `20260803-114658-e599e30` | Pre-#41 amp (`amp_m_in=2`) + injector without `MNC` | Superseded. The other half of that concurrent pair; same 9 timeouts. |
| `20260803-124600-e599e30` | Pre-#41 amp (`amp_m_in=2`) + injector without `MNC` | Superseded. 11 of 12 corners; `ff/125 °C/3.63 V` was killed by an external `SIGKILL` at sweep point 230/251. **Source of the retired "3.2 mV" `dvref` figure** that `design/startup_injector.sch` used to carry — retired, not superseded: the amplifier it was measured on was replaced by issue #9 / PR #41. |
| `20260803-144531-544cc5e` | **Shipped-at-the-time amp (`amp_m_in=16`) + injector without `MNC`** | Regression evidence, kept deliberately. Single corner (`ff/125 °C/3.63 V`), `Overall: FAIL`. Documents the issue-#52 railed branch: `ncross_su=3`, core+injector railed at 3.48 V against 1.17 V on the bare-core control, `isup_dut` 542 µA against a 50 µA budget. Its `dvref=2.31 V` is the signature of that failure, **not** an injector cost — do not quote it. |
| `20260803-144658-4226657` | Same as above | Regression evidence, kept deliberately. Independent re-run of `-144531` with the hardened runner one commit later; identical numbers, which is what rules the harness change out as the cause. |
| `20260803-204236-f41373d` | **Shipped design: `amp_m_in=16` + injector WITH the issue-#52 railed-branch clamp `MNC`** | **Current record. `Overall: PASS`** — the first PASS this experiment has recorded. 12 corners, `ncross_su=1` at every one, `itrav_min` ≥ 6.4 nA, `isup_dut` 24.2–39.1 µA against the < 50 µA Iq budget. **`dvref` worst case `+8.70 mV` at `ff/125 °C/3.63 V`** (range −0.14 … +8.70 mV) — this is the figure issue #11 subtracts. Supersedes `20260803-144658-4226657`. |

## Update (2026-09-10, issue #279): newest record is `20260909-232410-e8e2e46`

This index table predates the DR-003 chained-array resistor resize (issue
#193, `n_r2` 50 → 51) and was already one generation behind it
(`20260815-032111-001d1b7`, itself superseded, is not listed above). Rather
than reconstruct the full intervening history here, this pointer names only
the current record: `sim/startup-stability/records/20260909-232410-e8e2e46.md`,
re-run against the post-#193 design, `Overall: PASS`, 45/45 corners,
`ncross_su=1` at every corner (the single-equilibrium claim holds). `dvref`
worst case is now **+14.66 mV** at `ff/125 °C/3.63 V` (up from +8.70 mV
pre-#193) — see `sim/startup-stability-post-layout/README.md`'s dated update
for why this now leaves comparatively thin headroom against the ±20 mV bound
on the post-layout extracted netlist.

## Update (2026-10-08, issue #320): batch execution path

The 45-corner matrix can be run on the Spot batch fleet with
`sim/bin/corner-run.py sim/startup-stability --backend batch` (details and
current status in `sim/README.md`, "Batch backend"). The scientific content --
251-point sweep, measurements, limits, spread checks -- is unchanged, and the
manifest was not edited. Batch-produced records (both `Supersedes: 20260909-232410-e8e2e46`):

| Record | Result |
|---|---|
| `20261015-021355-ff69193` | **Failed run, kept as evidence.** All 45 corners FAIL in ~14 s each: the dispatch host's xschem 3.4.4 leaves the sky130 symbols' `expr('...')` instance parameters unevaluated and the fleet's ngspice rejected them (`Undefined parameter [expr]`). Fixed by `resolve_xschem_expr()` in `corner-run.py`, which reproduces the historical (xschem 3.4.7) netlist byte-for-byte. Not a design result. |
| `20261015-022916-ff69193` | **`Overall: PASS`, 45/45**, `ncross_su=1` at every corner, spread checks pass, remote model library sha256 matches the pin. `dvref` worst case, per-corner cost and wall time are in the record's `Execution` block; see `sim/README.md`, "Batch backend", for the comparison with `20260909-232410-e8e2e46`. |

## What changed between the last two vintages

The two `-1445xx` records are not a harness problem and were not caused by the
injector. Driving `GDRV` low over-drives the amplifier tail (the tail comes
from the core's `MPAMP`, whose gate *is* `GDRV`); the amplifier's folding node
`PN` collapses toward `VSS`; `MN4` falls into deep triode while `MN3` does not;
and the output current of `design/error_amp.sch` changes **sign**. The core+amp
loop therefore has a genuine second stable equilibrium at `GDRV ≈ 0.78 V` with
`VOUT` railed near the supply.

The evidence that it is the core+amp loop and not the injector is in the
current record itself: `ncross_bare`, measured on the **bare-core control
instance with no injector attached**, reads `3` at `tt`, `ss` and `ff` /
125 °C / 3.63 V while `ncross_su` reads `1` at all twelve corners. The gap
between those two numbers is exactly what `MNC` in
`design/startup_injector.sch` contributes.

## Reading `Supersedes` here

`Supersedes` alone does not read cleanly for this slug — `-114600` and
`-114658` are a concurrent pair that correct nothing, and `-124600`'s
`Supersedes` field names only one of the two. `sim/startup-stability/experiment.json`
carries the full record-chain note; this table is the short form.

## Update (2026-10-15, issue #315): three-high stack candidate

| Record | Result |
|---|---|
| `20261015-133821-9f956c4` | **Design measured: shipped injector + `MPC3` (three-high reference stack), not landed in `design/`.** `Overall: FAIL`, 35/45; `ncross_su=1` everywhere, the 10 failures are 125 °C eviction-margin misses (see DR-018). Kept as evidence; **not** the design in `design/`. The newest record for the shipped design remains `20261015-022916-ff69193`. |

## Update (2026-12-13, issue #908): `XREF` deadband branch-selection clamp (`BREF_HI` / `BREF_LO` + `VPREF` / `i_ref_clamp`)

Under open_pdks `f6eeac7` with the temporary `mpc2_vs_flag` candidate (DR-024), the unseeded `XDUT + XSU` instance triggers ngspice dynamic gmin stepping at `fs/125 °C/3.30 V` and `fs/125 °C/3.63 V`. Because all four instances share one coupled DC matrix, ngspice's global initial shunt conductance pulls the free-running bare reference `XREF`'s high-impedance `GR` node below the bare core's unstable separatrix (~1.00–1.21 V, where `ncross_bare = 3`) onto its stable railed equilibrium (`VREFR ≈ 3.17–3.50 V`, `GR ≈ 0.86–0.90 V`), bypassing `.nodeset v(VREFR)=1.2 v(GR)=2.2`.

`tb_startup_stability.sch` now guards `XREF`'s `GR` node (only — `XDUT` stays unseeded and `XSWN` stays bare) with two `C1`-smooth `uramp^2` deadband current sources (`BREF_HI` for `V(VREFR) - V(GR) > 0.5 V`, `BREF_LO` for `V(VREFR) < 0.8 V` and `V(GR) > 1.2 V`) wired through a 0 V probe `VPREF` graded by `i_ref_clamp` (`±1 pA`, actual `0 A`). Both sources vanish identically throughout `0.8 V <= V(VREFR) <= V(GR) + 0.5 V` and never connect to `VDDB`.

| Record | Design measured | Status |
|---|---|---|
| `20261213-022514-8591e5b1` | Temporary `mpc2_vs_flag` (pre-fix testbench, 2-corner subset `fs/125 °C/3.30,3.63 V`) | Before-fix reproduction (`Overall: FAIL`). Reproduces `dvref = -1.9845 V / -2.31544 V` and `i_standing = -358.192 uA / -459.971 uA` on the Spot batch fleet. |
| `20261213-022925-8591e5b1` | Temporary `mpc2_vs_flag` (post-fix testbench, same 2-corner subset) | After-fix 2-corner verification: both corners **PASS** (`dvref = +53.9 uV / +59.2 uV`, `i_standing = +3.006 uA / +3.745 uA`, `i_ref_clamp = 0 A`, `ncross_bare = 3.00001`). Overall fails only the 2-point `vref_dut` spread check. |
| `20261213-023115-8591e5b1` | Temporary `mpc2_vs_flag` (post-fix testbench, full 45-corner PVT matrix) | **`Overall: PASS`, 45/45**, all original assertions + DR-024 limits + `i_ref_clamp = 0 A` everywhere. `design/startup_injector.sch` remains unchanged (shipped design verified 45/45 PASS via `--no-record`, newest committed shipped-design record remains `20261111-234331-ebc9a64b`). |

## Update (2026-12-15, issue #315): the level flag is landed; newest record is `20261215-005818-7aa95ae9`

DR-022's `mpc2_vs_flag` (MPC2's gate on VSENSE, the MFL/MFI/MFP/MFN level
flag and the MNF clamp) is now in `design/startup_injector.sch`, so the
design in `design/` is the circuit the record above measured on a temporary
netlist. `20261215-005818-7aa95ae9` re-ran the full 45-corner matrix on the
committed schematic (batch backend, ngspice-47, open_pdks `f6eeac7`, the
#908 testbench fix and the DR-024 limits): **`Overall: PASS`, 45/45**, and
its 45 per-corner lines are identical to `20261213-023115-8591e5b1`'s, so
the committed schematic reproduces the candidate bit for bit. It supersedes
that record. `dvref` on this circuit is -0.33 … +0.92 mV (the diode-connected
stack's +8.70 / +14.66 mV figures above belong to the earlier design and are
not carried forward); `i_su_standing` is 2.0-5.9 uA, inside DR-024's 10 uA.
