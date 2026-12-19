# mixed-r1 branch probes, 2026-12-19

Six single-corner ngspice runs that investigate three failing 2.97 V sweeps in the
`mixed-r1` record
[20261219-223436-efe6d058-mixed-r1-output-voltage-tc](../../records/20261219-223436-efe6d058-mixed-r1-output-voltage-tc.md).
They are a builder diagnosis, not a graded record: each deck is one corner run
by hand on the dispatch host, which the shared-host rule allows for a debug
probe. DR-026's candidate table uses the batch records.

`netlist.cir` is not committed: its bytes are the 2.97 V request netlist of
that record's `mixed-r1` run, which lives in the fleet artifact store (sha256
`3977137a2af6d184e74dca1965543e9f1081d033d2edfac317dfc1e09fb05d00`, the
`netlist_sha256` in the fleet's `batch-receipt.json`). `build_netlist.sh`
rebuilds it from the committed netlist snapshot with the request header
`sim/bin/batch_sim.py` writes; the result differs from the stored file only
in its first comment line. Each `*_sweep.cir` deck is the fleet's klt corner
deck for that corner with the PDK and netlist paths made local and its
measurement block reduced to two prints; each other deck changes one thing,
named in its header. `.spiceinit` is the per-corner init klt wrote.

## Reproduce

The decks name the pinned PDK install from `sim/pdk.json` (`~/.ciel`,
open_pdks `f6eeac7`) by its absolute path on the dispatch host. Substitute it
if the PDK lives elsewhere, rebuild the netlist, then run each deck from this
directory:

```sh
./build_netlist.sh
ngspice -b tt_n40_sweep.cir
```

Host: ngspice-47 on Linux; the fleet's report for the same run names ngspice
47. Each `*_sweep.cir` deck reproduces its corner's off-branch value from the
record exactly (-9.78144e+02 V at `tt`, -4.61107e+02 V at `sf`, 4.130922e+00 V
at `ss`), which is the check that both solvers saw the same circuit.

## What the pinned sweep measured at the failing 2.97 V corners

The pinned bench sweeps `dc temp -40 125 11` from a cold start seeded by the
testbench's `.nodeset`. At a failing corner one or more sweep points land on a
non-physical solution:

| corner | deck | off-branch point(s) | off-branch reading |
|---|---|---|---|
| `tt`, -40 C outer | `tt_n40_sweep.cir` | index 0 (-40 C) | -978.144 V, 3.526 mA out of the supply |
| `sf`, -40 C outer | `sf_n40_sweep.cir` | index 4 (4 C) | -461.107 V, 3.763 mA out of the supply |
| `ss`, 125 C outer | `ss_125_sweep.cir` | index 12 to 15 (92 C to 125 C) | 4.131 V falling to 4.084 V, 3.434 mA into the supply |

The remaining points of each sweep are on the physical branch: `tt` 1.2117 V
at -29 C to 1.2054 V at 92 C and 1.2076 V at 125 C; `sf` 1.2111 V at -40 C,
1.2133 V at -7 C and 1.2104 V at 125 C; `ss` 1.2089 V at -40 C to 1.2023 V at
81 C.

## Is the physical operating point there?

| deck | change against the sweep deck | `v(vref)` | `i(v1)` |
|---|---|---|---|
| `tt_n40_cold_steps.cir` | starts at -29 C, the nearest on-branch point, and steps down 11.5 C | 1.210745 V at -40.5 C, 1.209175 V at -52 C | -20.288 uA, -19.241 uA |
| `ss_125_op.cir` | `op` at 125 C instead of the sweep | 1.203642 V | -33.411 uA |
| `sf_4c_steps.cir` | starts at -7 C and takes two 5.5 C steps to 4 C | -1.5 C: 1.213254 V; 4 C: -461.107 V | -1.5 C: -23.742 uA; 4 C: -3.763 mA |

- `tt`, -40 C: the continuation finds physical voltages at -40.5 C and
  -52 C. It skips the failed temperature of exactly -40 C.
- `ss`, 125 C: the separate operating-point solve recovers this exact point.
  It does not test the other failed sweep points at 92, 103 and 114 C.
- `sf`, 4 C: not established. The neighbours at -1.5 C and 15 C are on-branch
  and bracket about 1.213 V. The continuation returns -461.107 V at 4 C. Finer 1.1 C
  steps reach 2.9 C (1.213174 V) and fail at 4.0 C, an 11 C step from 15 C
  fails, and `op` at 4 C fails from the testbench seed and with
  `.option itl1=1000`. Those three extra tries are not kept as files.

The probes establish that the pinned sweep missed a physical operating
point at `ss` / 125 C / 2.97 V. The causes of the other failed points,
including the unprobed `ss` sweep at 3.30 V, remain open. All 12 failing
corners keep their batch grades.

Two further probes that are not kept as files: the same `tt` corner swept
from 125 C down to -40 C in one step also lands on -978.144 V, and a plain
`op` at -40 C from the `.nodeset` seed does too.
