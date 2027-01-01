# Large-pair hot-state probes, 2027-01-01

Issue #1030. Replayable decks for the second DC state of the large-unit 1:8
PNP pair at `fs` / 2.97 V above about 118 °C, and three decks that check the
choice of `n_r2` and one that loads the scaled output. The diagnosis they support is
[records/20270101-large-pair-hot-state-diagnosis.md](../../records/20270101-large-pair-hot-state-diagnosis.md).
They are a builder diagnosis on one corner, not a graded record. The graded
circuit is measured on the batch fleet by `../../run_large_pair.py`.

## Circuits

All three are the pinned snapshot
`sim/output-voltage-tc/netlist-snapshots/20261112-072452-f9871d93.spice` with
the cards of [`large_pair.py`](../../large_pair.py):

| Name | Circuit |
|---|---|
| `unscaled` | one `W3p40L3p40` Q1, `n_r2=63`, no divider (the issue's starting point) |
| `scaled` | the same core with the 4 + 140 unit output divider, bare |
| `scaled_injector` | `scaled` with the stock `startup_injector` on GDRV and the scaled output: the candidate as graded |

The GDRV-forced decks apply the same cards to
`sim/startup-stability/netlist-snapshots/20261215-005818-7aa95ae9.spice`, and
the supply-ramp deck to
`sim/startup-ramp/netlist-snapshots/20261215-031003-e2b3227c.spice`. Both
benches carry a bare core and a core with the injector side by side.

The TC-bench netlists add three 0 V sources as current probes: the output
device's drain, the tail device's drain and the amplifier's supply pin. Total
supply current is their sum plus the injector's. The leg currents are the
branch currents of the chained-resistor model's gain sources. Seeds, forcing
sources, the kick source and the probes exist only in these decks.

## Decks

Every deck is one ngspice process at `fs` / 2.97 V, except the three
re-null decks and the load deck at `tt` / 3.30 V.

| Decks | Analysis |
|---|---|
| `<circuit>_sweep_up`, `_sweep_down` | `dc temp 110 125 1` and `dc temp 125 110 -1` from the bench's own `.nodeset v(vref)=1.2 v(gdrv)=2.2` |
| `<circuit>_op_pinned`, `_op_regulated`, `_op_high` | an independent `op` at each of 110…125 °C after `reset`, from the bench seed, a regulated-state seed and a high-current-state seed |
| `scaled_gdrv`, `unscaled_gdrv` | `dc valpha 0 1 0.004` at 110, 115, 118, 120, 122 and 125 °C: GDRV forced from 0 to VDD; each zero of the forcing current is a DC solution of the closed loop |
| `scaled_ramp` | the pinned startup-ramp bench at 125 °C: 1 ms ramp, 1 µs ramp and a 1 ns step from GDRV = VDD |
| `scaled_kick`, `scaled_injector_kick` | supply on and regulated, then 500 µA pulled out of GDRV from 101 to 300 µs and released; 3 ms |
| `renull_n62`, `_n63`, `_n64` | the candidate as graded with `n_r2` 62, 63 and 64 at `tt` / 3.30 V: the bench's own `dc temp -40 125 11` |
| `load_500k` | the candidate as graded at `tt` / 3.30 V / 27 °C: `op` with 500 kΩ from the scaled output to ground, then with the load removed |

The regulated and high seeds are the 115 °C and 125 °C rows of the bare
circuits' own `_sweep_up` traces (`SEEDS` in `probe.py`).

## Reproduce

```sh
cd sim/tc-curvature-candidates/probes/20270101-large-pair-hot-state
python3 probe.py build          # netlists (git-ignored) and decks
ngspice -b scaled_sweep_up.cir > scaled_sweep_up.ngspice.out 2>&1   # one deck at a time
python3 probe.py summarize      # summary.json from the logs and traces
python3 probe.py report         # the record's tables
```

`.spiceinit` is the per-corner init the fleet's klt writes. The decks name the
pinned PDK (`sim/pdk.json`, open_pdks `f6eeac7`) under `~/.ciel`; set
`PDK_ROOT` before `build` if it lives elsewhere. Host: ngspice-47 on Linux.
The `*.txt` traces are git-ignored; `summary.json` holds every operating
point, crossing and log count read from them. The GDRV decks take about nine
minutes each on a loaded dispatch host, the rest under a minute.

Cross-checks against other evidence: `unscaled_sweep_up` gives 1.231830 V at
114 °C and 2.864438 V, 302.57 µA, GDRV 0.741 V and VB − VA = +149.0 mV at
125 °C, the figures in the issue. `scaled_injector_sweep_up` at 125 °C
(1.196949 V, 43.593 µA) equals the last sample of the fleet's `fs` / 2.97 V
sweep of the candidate.

## Operating-point checks

`run_large_pair.py` grades every sweep sample with seven checks. Four are
DR-026's qualification checks; three separate the regulated branch from this
high-current state. Regulated ranges are the 1039 samples that pass the checks
in this study's 5 fleet check files of 2027-01-01 (`records/20270101-*-check.json`).
High-current values are the 56
operating points these probes returned on that state.

| Check | Threshold | Regulated | High-current state |
|---|---|---|---|
| `loop_balanced`: abs(VA − VB) | ≤ 5 mV | 0.093–0.267 mV | 144.9–149.0 mV |
| `mirror_drive`: VDD − GDRV | ≤ 1.8 V | 1.049–1.440 V | 2.089–2.238 V |
| `output_headroom`: VDD − core output | ≥ 0.5 V | 1.735–2.403 V | 0.106–0.150 V |
| `legs_equal`: the three leg currents, signed | all into the PNPs, within 2 % | within 0.03 % (probes) | 6.5 % apart |

`rails`, `supply_delivers` and `pnp_forward` are unchanged from
[`qualification/README.md`](../../qualification/README.md). The high-current
state is inside the rails and delivers current, so those three do not flag it.
None of the seven reads a screen limit.

## Two ngspice behaviours the decks depend on

- `dc temp` does not continue from the previous point. The up and down sweeps
  return the same operating point at every temperature, including the ones on
  the other branch.
- `reset` re-reads the deck's `.temp`. A `set temp` issued before it is lost,
  so the `op` decks set the temperature after `reset`. Each log's
  `Doing analysis at TEMP =` lines show the 16 temperatures.
