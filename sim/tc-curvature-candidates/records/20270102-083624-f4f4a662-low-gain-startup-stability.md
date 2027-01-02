# Record 20270102-083624-f4f4a662-low-gain-startup-stability

- **Record ID**: 20270102-083624-f4f4a662-low-gain-startup-stability
- **Experiment**: `tc-curvature-candidates` — low-gain on startup-stability
- **Claim**: Issue #956 variant low-gain measured on the startup-stability bench
- **Netlist provenance**: schematic-level SPICE variant of the archived netlist (`sim/startup-stability/netlist-snapshots/20261215-005818-7aa95ae9.spice`)
- **PDK**: sky130A @ open_pdks `f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7` (matches sim/pdk.json pin); models `/home/ubuntu/.ciel/sky130A/libs.tech/combined/sky130.lib.spice`
- **Tools**: ngspice-47 (remote, batch fleet c7i.4xlarge/m6i.4xlarge; not the dispatch host's ngspice); XSCHEM V3.4.7; Linux 7.0.0-1021-aws x86_64
- **Jobs**: n/a (corners executed on the batch fleet; see Execution)
- **Repo state**: `f4f4a662` on `feature/issue-956` (working tree dirty at run time)
- **Corner matrix run**:
  - Process: ss, ff
  - Temperature: 125 °C
  - Supply: 2.97 V, 3.63 V
  - 2 corner point(s) executed
  - Explicit point list (not the full cross product of the axes above): `ss_125c_2.97v`, `ff_125c_3.63v`
  - **Subset of the full PVT matrix.** Reason: Binding baseline corners for the survivor regression.
- **Statistical convention**: N/A (corner-matrix claim, not a distribution claim)
- **Result**:
  - ss_125c_2.97v: PASS (ncross_su=1; alpha_eq=0.59761; itrav_min=0.000323096A; imin_off_su=0.000934279A; imin_off_bare=4.59199e-12A; i_off_su=0.00140797A; i_off_bare=1.93848e-10A; i_on_su=-0.000457774A; i_su_standing=2.00056e-06A; i_standing=2.00336e-06A; dvref=6.38627e-05V; vref_dut=1.19936V; vgdrv_dut=1.77757V; isup_dut=3.65334e-05A; ncross_bare=1.00001; i_ref_clamp=-0A)
  - ff_125c_3.63v: PASS (ncross_su=1; alpha_eq=0.697211; itrav_min=1.07745e-06A; imin_off_su=0.00196839A; imin_off_bare=2.52065e-12A; i_off_su=0.00261385A; i_off_bare=1.99318e-10A; i_on_su=-0.000778041A; i_su_standing=3.79928e-06A; i_standing=3.81269e-06A; dvref=0.000318691V; vref_dut=1.19897V; vgdrv_dut=2.5348V; isup_dut=3.77546e-05A; ncross_bare=1.00001; i_ref_clamp=-0A)
  - **Overall: PASS**
- **Execution**: klt sim --backend batch (2am EDA batch fleet, Spot); submitted 2027-01-02T08:36:27Z, collected 2027-01-02T08:40:14Z; submit-to-collect wall **227.5 s**
  - Remote engine: ngspice 47 on c7i.4xlarge, m6i.4xlarge (AMI None); remote model library matches the pinned local library: **yes** (sha256 `48de7c677e2c6e7d...`)
  - Per-corner remote engine time: min 4.6 s, median 14.6 s, max 14.6 s, sum 19.2 s (compute cost, not wall time)
  - Job `klt-sim-80e71deb15101933e5453c0f5b92` (supply 2.97 V): klt status pass, c7i.4xlarge spot None, wall 196.2 s = job 18 s + queue/provision/transfer 178.2 s
  - Job `klt-sim-7ee3bc7b23e5d38bcaaa556d8cf1` (supply 3.63 V): klt status pass, m6i.4xlarge spot None, wall 227.5 s = job 29 s + queue/provision/transfer 198.5 s
  - elapsed_s per corner is the remote engine wall clock reported by klt (runtime_s). job_elapsed_s is the fleet harness's own job time. queue_provision_and_transfer_s = submit-to-collect wall minus job_elapsed_s (S3 upload, Spot acquisition/boot, polling granularity, download).
- **Links**:
  - Testbench: `sim/startup-stability/netlist-snapshots/20261215-005818-7aa95ae9.spice`
  - Netlist snapshot: `sim/tc-curvature-candidates/netlist-snapshots/20270102-083624-f4f4a662-low-gain-startup-stability.spice`
  - Raw per-corner logs: `sim/tc-curvature-candidates/corners/20270102-083624-f4f4a662-low-gain-startup-stability/`
  - Machine-readable record: `sim/tc-curvature-candidates/records/20270102-083624-f4f4a662-low-gain-startup-stability.json`
  - Experiment manifest: `sim/startup-stability/experiment.json`
- **Timestamp / author**: 2027-01-02T08:36:24Z, 313063438+loom-fleet-dispatch[bot]@users.noreply.github.com
- **Supersedes**: (none)

Written by `sim/bin/corner-run.py`. Append-only: never edit this file — a correction is a new record with a `Supersedes` field (see `sim/README.md`).
