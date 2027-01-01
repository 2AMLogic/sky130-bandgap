# Record 20270101-153250-020035a2-renull-divider-startup-stability

- **Record ID**: 20270101-153250-020035a2-renull-divider-startup-stability
- **Experiment**: `tc-curvature-candidates` — renull-divider on startup-stability
- **Claim**: Candidate renull-divider measured on the startup-stability bench
- **Netlist provenance**: schematic-level SPICE variant of the archived netlist (`sim/startup-stability/netlist-snapshots/20261111-234331-ebc9a64b.spice`)
- **PDK**: sky130A @ open_pdks `f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7` (matches sim/pdk.json pin); models `/home/ubuntu/.ciel/sky130A/libs.tech/combined/sky130.lib.spice`
- **Tools**: ngspice-47 (remote, batch fleet m6i.4xlarge; not the dispatch host's ngspice); XSCHEM V3.4.7; Linux 7.0.0-1021-aws x86_64
- **Jobs**: n/a (corners executed on the batch fleet; see Execution)
- **Repo state**: `020035a2` on `feature/issue-1029` (clean working tree)
- **Corner matrix run**:
  - Process: ss, ff
  - Temperature: 125 °C
  - Supply: 2.97 V, 3.63 V
  - 2 corner point(s) executed
  - Explicit point list (not the full cross product of the axes above): `ss_125c_2.97v`, `ff_125c_3.63v`
  - **Subset of the full PVT matrix.** Reason: Binding baseline corners for the survivor regression.
- **Statistical convention**: N/A (corner-matrix claim, not a distribution claim)
- **Result**:
  - ss_125c_2.97v: PASS (ncross_su=1; alpha_eq=0.589641; itrav_min=4.66915e-09A; imin_off_su=3.65148e-05A; imin_off_bare=4.59222e-12A; i_off_su=0.00039159A; i_off_bare=1.93848e-10A; i_on_su=-0.000450022A; i_su_standing=5.49909e-10A; i_standing=4.80472e-09A; dvref=8.21198e-05V; vref_dut=1.19498V; vgdrv_dut=1.7537V; isup_dut=3.95178e-05A; ncross_bare=1.00001)
  - ff_125c_3.63v: PASS (ncross_su=1; alpha_eq=0.689243; itrav_min=1.16814e-06A; imin_off_su=0.000780322A; imin_off_bare=2.52065e-12A; i_off_su=0.0015288A; i_off_bare=1.99318e-10A; i_on_su=-0.000768041A; i_su_standing=7.07824e-08A; i_standing=6.29734e-07A; dvref=0.011145V; vref_dut=1.20565V; vgdrv_dut=2.50788V; isup_dut=3.98022e-05A; ncross_bare=3.00001)
  - **Overall: PASS**
- **Execution**: klt sim --backend batch (2am EDA batch fleet, Spot); submitted 2027-01-01T15:32:57Z, collected 2027-01-01T15:44:43Z; submit-to-collect wall **705.9 s**
  - Remote engine: ngspice 47 on m6i.4xlarge (AMI None); remote model library matches the pinned local library: **yes** (sha256 `48de7c677e2c6e7d...`)
  - Per-corner remote engine time: min 8.9 s, median 24.1 s, max 24.1 s, sum 32.9 s (compute cost, not wall time)
  - Job `klt-sim-62aedfb7d2054d7735185204de64` (supply 2.97 V): klt status pass, m6i.4xlarge spot None, wall 705.9 s = job 37 s + queue/provision/transfer 668.9 s
  - Job `klt-sim-e91a392c8149b769bca18057a15b` (supply 3.63 V): klt status pass, m6i.4xlarge spot None, wall 533.8 s = job 22 s + queue/provision/transfer 511.8 s
  - elapsed_s per corner is the remote engine wall clock reported by klt (runtime_s). job_elapsed_s is the fleet harness's own job time. queue_provision_and_transfer_s = submit-to-collect wall minus job_elapsed_s (S3 upload, Spot acquisition/boot, polling granularity, download).
- **Links**:
  - Testbench: `sim/startup-stability/netlist-snapshots/20261111-234331-ebc9a64b.spice`
  - Netlist snapshot: `sim/tc-curvature-candidates/netlist-snapshots/20270101-153250-020035a2-renull-divider-startup-stability.spice`
  - Raw per-corner logs: `sim/tc-curvature-candidates/corners/20270101-153250-020035a2-renull-divider-startup-stability/`
  - Machine-readable record: `sim/tc-curvature-candidates/records/20270101-153250-020035a2-renull-divider-startup-stability.json`
  - Experiment manifest: `sim/startup-stability/experiment.json`
- **Timestamp / author**: 2027-01-01T15:32:50Z, 313063438+loom-fleet-dispatch[bot]@users.noreply.github.com
- **Supersedes**: (none)

Written by `sim/bin/corner-run.py`. Append-only: never edit this file — a correction is a new record with a `Supersedes` field (see `sim/README.md`).
