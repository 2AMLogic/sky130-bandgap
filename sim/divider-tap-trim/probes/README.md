# divider-tap-trim probes, 2027-01-01

Six single-corner ngspice runs on the dispatch host for issue #1031, run one
at a time. They are builder probes, not graded records: each deck is one
corner run by hand, which the shared-host rule allows. Five feed one
calculation, the metal-stage K sizing in the study record under
[`../records/`](../records/). The sixth backs one design choice in
[`../README.md`](../README.md).

## `k_*.cir`: one fine R2 unit and box TC

How far one fine R2 unit moves the box TC of the #1029 core. Each deck is the
committed renull-divider netlist at `tt`, 3.30 V on the bench's own
`dc temp -40 125 11` sweep, with the core's own `n_r2_trim` set to a different
value. `n_r2_trim` adds that many 0.5 µm fine units to each R2 leg; 0 is the
reference, and negative values remove units.

| Deck | `n_r2_trim` | VREF at 27 °C (V) | Regulated node at 27 °C (V) | Box TC (ppm/°C) | Change from 0 (ppm/°C) |
|---|---:|---:|---:|---:|---:|
| `k_m7.cir` | −7 | 1.184369 | 1.251772 | 57.730 | +26.078 |
| `k_m1.cir` | −1 | 1.198031 | 1.266211 | 34.057 | +2.404 |
| `k_p0.cir` | 0 | 1.200308 | 1.268618 | 31.653 | 0 |
| `k_p1.cir` | +1 | 1.202585 | 1.271024 | 33.562 | +1.910 |
| `k_p7.cir` | +7 | 1.216246 | 1.285464 | 46.408 | +14.755 |

- **The reference sits at the null.** Box TC rises on both sides of
  `n_r2_trim` = 0, by 1.9 ppm/°C for one unit more and 2.4 ppm/°C for one
  unit fewer.
- **Away from the null one unit costs more.** Units 2 to 7 average
  2.14 ppm/°C each upward and 3.95 ppm/°C each downward.
- **One unit moves the regulated node by 2.41 mV** and the tap by 2.28 mV.
- **`k_p0.cir` is the control.** It reproduces the `tt` / 3.30 V corner of the
  reference batch record (1.200308 V, 31.6528 ppm/°C).

The loop stays in regulation in all five: the largest error-amp input gap is
0.190 to 0.191 mV.

**Limits.** One process corner and one supply. Positive `n_r2_trim` is not a
certified trim direction (DR-002 records hot-corner collapses at `ff` and `fs`
/ 2.97 V for the stock core); these probes read `tt` only and say nothing
about those corners.

## `units.cir`: does a half-value unit track a whole one?

Resistors alone at `tt`, W = 1 µm, 1 µA through each, swept from −40 to
125 °C. It compares the two ways to build the ladder's half step against one
5 µm unit.

| Element | At −40 °C (Ω) | At 26 °C (Ω) | At 125 °C (Ω) | Ratio to one 5 µm unit, −40 to 125 °C |
|---|---:|---:|---:|---|
| One 5 µm unit | 1,955.24 | 2,002.98 | 2,108.60 | 1 |
| Two 5 µm units in parallel | 977.62 | 1,001.49 | 1,054.30 | 0.5000 throughout |
| One 1.9155 µm unit | 981.88 | 1,001.56 | 1,045.09 | 0.5022 falling to 0.4956 |
| One 0.5 µm unit (the core's fine unit) | 535.20 | 542.00 | 557.03 | 0.2737 falling to 0.2642 |

- **The parallel pair tracks exactly.** Its ratio to one unit is 0.5 at all 16
  temperatures.
- **A short unit does not.** A 1.9155 µm unit equals half a 5 µm unit at 27 °C
  (1,001.92 Ω against 2,003.86 Ω), but the ratio moves by 1.3 % over the
  sweep. The model's head and end resistance has a different temperature
  coefficient from its body, and a short unit is mostly head and end.
- **Units interpolated at 27 °C:** 2,003.86 Ω for 5 µm and 542.12 Ω for 0.5 µm,
  the values the study's sizing uses.

## Reproduce

`netlist_k*.cir` are not committed. `build_netlists.sh` rebuilds them from the
committed netlist snapshot of the key-corner record
`20270101-150248-38428088-renull-divider-output-voltage-tc-key-corners`, with
the request header `sim/bin/batch_sim.py` writes for 3.30 V and the one
`.param n_r2_trim` line edited. `.spiceinit` is a copy of `sim/spiceinit`.

The decks name the pinned PDK install from `sim/pdk.json` (`~/.ciel`,
open_pdks `f6eeac7`) by its absolute path on the dispatch host. Substitute it
if the PDK lives elsewhere, then run each deck from this directory:

```sh
./build_netlists.sh
ngspice -b k_m7.cir
ngspice -b k_m1.cir
ngspice -b k_p0.cir
ngspice -b k_p1.cir
ngspice -b k_p7.cir
ngspice -b units.cir
```

`units.cir` needs no netlist rebuild.

Host: ngspice-47 on Linux. `sha256sum` of the rebuilt netlists:

```
458498d818fff181d042128bc0eece8a205ef86968e5499b906c9e57a80ae0d1  netlist_k-1.cir
1ff9fda4751c2f39c52f15c9422a7411b474b383a3d1ec075e017c84b7e0b6b4  netlist_k-7.cir
7c31a673f916026f31f4cacbb0aaa928e7ceafadbed45ac2ad78aacb880481df  netlist_k0.cir
6439a14faaba954dcb24d7d33352d7cf5191a757fbdc24df5618aaa9537e9c55  netlist_k1.cir
e1d13abdc5d036a1cd4bcb87c1367e17cae7a9c3c294c28fff822212c69daecf  netlist_k7.cir
```
