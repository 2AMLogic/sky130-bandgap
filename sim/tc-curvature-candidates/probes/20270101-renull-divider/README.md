# renull-divider probes, 2027-01-01

Four single-corner ngspice runs on the dispatch host for issue #1029, run one
at a time. They are builder probes, not graded records: each deck is one
corner run by hand, which the shared-host rule allows. The graded results are
the batch records under [`../../records/`](../../records/).

`netlist.cir` is not committed. `build_netlist.sh` rebuilds it from the
committed netlist snapshot of the key-corner record
`20270101-150248-38428088-renull-divider-output-voltage-tc-key-corners`, with
the request header `sim/bin/batch_sim.py` writes for 3.30 V. Its sha256 is
`4a1f71d512d24fbab426104c0a3ceb2509116ec14bc3902dceb885971515719d`.
The script also writes `netlist_no_seed.cir`, the same netlist without the
variant's `.nodeset v(VCORE)=1.268` line. `.spiceinit` is a copy of
`sim/spiceinit`.

## Reproduce

The decks name the pinned PDK install from `sim/pdk.json` (`~/.ciel`,
open_pdks `f6eeac7`) by its absolute path on the dispatch host. Substitute it
if the PDK lives elsewhere, rebuild the netlist, then run each deck from this
directory:

```sh
./build_netlist.sh
ngspice -b ll_330_iq.cir
ngspice -b tt_330_tap_load.cir
ngspice -b tt_330_seed.cir
ngspice -b tt_330_no_seed.cir
```

Host: ngspice-47 on Linux.

## `ll_330_iq.cir`: supply current with the smallest resistors

`ll` is the low-sheet-resistance corner. It is not in the pinned
output-voltage-tc matrix, whose five process corners all use nominal
resistors, so this run is the only reading of the candidate's supply current
there. The deck is the bench's own `dc temp -40 125 11` sweep.

| Quantity | `ll`, 3.30 V |
|---|---:|
| peak supply current (125 °C) | 46.349 µA |
| `vref_27` | 1.201277 V |
| VREF minimum to maximum | 1.194849 to 1.201437 V |
| box TC | 33.237 ppm/°C |
| largest error-amp input gap | 0.204 mV |

All 16 points are at the regulated operating point: the core node stays
between 1.2628 and 1.2698 V.

## `tt_330_tap_load.cir`: the divider tap under DC load

Three analyses on one circuit at `tt`, 3.30 V.

1. **Output resistance.** At 27 °C a test current drawn from the tap is
   stepped from 0 to 2 µA. VREF falls by 13.2475 mV per 0.5 µA at every
   step, so the tap's DC output resistance is **26.49 kΩ**. The core node
   moves by +0.10 mV over the same 2 µA.
2. **Open-tap control.** The temperature sweep with the tap open reads
   `vref_27` 1.200308 V, 31.6528 ppm/°C and 39.549 µA peak, the same as the
   `tt` / 3.30 V corner of the batch record.
3. **500 kΩ from the tap to ground.** The same sweep under load:

| Quantity | open tap | 500 kΩ load | change |
|---|---:|---:|---:|
| `vref_27` | 1.200308 V | 1.139904 V | −60.404 mV |
| VREF minimum | 1.194288 V | 1.131548 V | −62.740 mV |
| VREF maximum | 1.200557 V | 1.140492 V | −60.065 mV |
| box TC | 31.653 ppm/°C | 47.552 ppm/°C | +15.899 ppm/°C |
| peak supply current | 39.549 µA | 45.897 µA | +6.347 µA |

With the load attached the whole sweep is below the 1.176 V floor of the
ratified accuracy window. The largest error-amp input gap under load is
0.203 mV, so the loop stays in regulation: the shift is the divider's own
output resistance, not a loss of the operating point.

## `tt_330_seed.cir` and `tt_330_no_seed.cir`: the solver seed

The variant adds `.nodeset v(VCORE)=1.268` on the regulated node, beside the
testbench's own seed on VREF. The two decks run the bench's temperature sweep
at `tt`, 3.30 V with and without that line.

| Quantity | with the seed | without it |
|---|---:|---:|
| gmin-stepping fallbacks in the 16-point sweep | 1 | 9 |
| `vref_27` | 1.200308 V | 1.200308 V |
| VREF minimum to maximum | 1.194288 to 1.200557 V | 1.194288 to 1.200557 V |
| box TC | 31.65280 ppm/°C | 31.65284 ppm/°C |
| peak supply current | 39.549 µA | 39.549 µA |

The 16 printed VREF, regulated-node and supply-current values agree within
1 µV: one VREF value (103 °C) and one regulated-node value (59 °C) differ in
the last printed digit. The seed changes how the solver reaches the operating
point, not which point it reaches.
