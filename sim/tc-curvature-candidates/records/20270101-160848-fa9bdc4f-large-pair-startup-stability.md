# Record 20270101-160848-fa9bdc4f-large-pair-startup-stability

- **Record ID**: 20270101-160848-fa9bdc4f-large-pair-startup-stability
- **Experiment**: `tc-curvature-candidates` — large-pair on startup-stability
- **Claim**: Issue #1030 variant large-pair measured on the startup-stability bench
- **Netlist provenance**: schematic-level SPICE variant of the archived netlist (`sim/startup-stability/netlist-snapshots/20261215-005818-7aa95ae9.spice`)
- **PDK**: sky130A @ open_pdks `f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7` (matches sim/pdk.json pin); models `/home/ubuntu/.ciel/sky130A/libs.tech/combined/sky130.lib.spice`
- **Tools**: ngspice-47 (remote, batch fleet m6i.4xlarge; not the dispatch host's ngspice); XSCHEM V3.4.7; Linux 7.0.0-1021-aws x86_64
- **Jobs**: n/a (corners executed on the batch fleet; see Execution)
- **Repo state**: `fa9bdc4f` on `feature/issue-1030` (clean working tree)
- **Corner matrix run**:
  - Process: ss, ff
  - Temperature: 125 °C
  - Supply: 2.97 V, 3.63 V
  - 2 corner point(s) executed
  - Explicit point list (not the full cross product of the axes above): `ss_125c_2.97v`, `ff_125c_3.63v`
  - **Subset of the full PVT matrix.** Reason: Binding baseline corners for the survivor regression.
- **Statistical convention**: N/A (corner-matrix claim, not a distribution claim)
- **Result**:
  - ss_125c_2.97v: PASS (ncross_su=1; alpha_eq=0.589641; itrav_min=0.000326526A; imin_off_su=0.00093428A; imin_off_bare=4.59222e-12A; i_off_su=0.00140797A; i_off_bare=1.93848e-10A; i_on_su=-0.000472448A; i_su_standing=2.00056e-06A; i_standing=2.00492e-06A; dvref=8.45368e-05V; vref_dut=1.1969V; vgdrv_dut=1.74646V; isup_dut=4.31403e-05A; ncross_bare=1.00001; i_ref_clamp=-0A)
  - ff_125c_3.63v: PASS (ncross_su=1; alpha_eq=0.689243; itrav_min=8.26591e-07A; imin_off_su=0.00196842A; imin_off_bare=2.52065e-12A; i_off_su=0.00261386A; i_off_bare=1.99318e-10A; i_on_su=-0.000801663A; i_su_standing=3.79926e-06A; i_standing=3.82063e-06A; dvref=0.000428763V; vref_dut=1.19563V; vgdrv_dut=2.50338V; isup_dut=4.4567e-05A; ncross_bare=3.00001; i_ref_clamp=-0A)
  - **Overall: PASS**
- **Execution**: klt sim --backend batch (2am EDA batch fleet, Spot); submitted 2027-01-01T16:09:37Z, collected 2027-01-01T16:23:07Z; submit-to-collect wall **810.0 s**
  - Remote engine: ngspice 47 on m6i.4xlarge (AMI None); remote model library matches the pinned local library: **yes** (sha256 `48de7c677e2c6e7d...`)
  - Per-corner remote engine time: min 5.4 s, median 10.9 s, max 10.9 s, sum 16.4 s (compute cost, not wall time)
  - Job `klt-sim-c17ff213e3f55a95ebff6dc9cb38` (supply 2.97 V): klt status pass, m6i.4xlarge spot None, wall 810.0 s = job 18 s + queue/provision/transfer 792.0 s
  - Job `klt-sim-62e55858ce6e5c773b422b2d6e62` (supply 3.63 V): klt status pass, m6i.4xlarge spot None, wall 483.4 s = job 24 s + queue/provision/transfer 459.4 s
  - elapsed_s per corner is the remote engine wall clock reported by klt (runtime_s). job_elapsed_s is the fleet harness's own job time. queue_provision_and_transfer_s = submit-to-collect wall minus job_elapsed_s (S3 upload, Spot acquisition/boot, polling granularity, download).
- **Links**:
  - Testbench: `sim/startup-stability/netlist-snapshots/20261215-005818-7aa95ae9.spice`
  - Netlist snapshot: `sim/tc-curvature-candidates/netlist-snapshots/20270101-160848-fa9bdc4f-large-pair-startup-stability.spice`
  - Raw per-corner logs: `sim/tc-curvature-candidates/corners/20270101-160848-fa9bdc4f-large-pair-startup-stability/`
  - Machine-readable record: `sim/tc-curvature-candidates/records/20270101-160848-fa9bdc4f-large-pair-startup-stability.json`
  - Experiment manifest: `sim/startup-stability/experiment.json`
- **Timestamp / author**: 2027-01-01T16:08:48Z, 313063438+loom-fleet-dispatch[bot]@users.noreply.github.com
- **Supersedes**: (none)

Written by `sim/bin/corner-run.py`. Append-only: never edit this file — a correction is a new record with a `Supersedes` field (see `sim/README.md`).
