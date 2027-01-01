# Large-pair hot state at `fs` / 2.97 V: diagnosis, 2027-01-01

Issue #1030, acceptance criterion 1. The circuit is the pinned
`sim/output-voltage-tc` snapshot with one `W3p40L3p40` Q1 and `n_r2=63`
(`unscaled`), the same with the 4 + 140 unit output divider (`scaled`), and
`scaled` with the stock startup injector (`scaled_injector`, the candidate).
Decks, logs and the machine-readable summary are in
[probes/20270101-large-pair-hot-state/](../probes/20270101-large-pair-hot-state/README.md).
Based on sky130-bandgap `9c42b8d3`; ngspice-47 on the dispatch host,
open_pdks `f6eeac7` (matches `sim/pdk.json`), one process corner (`fs`) at
2.97 V throughout. These are single-corner probes, not graded records.

## Result

1. **The bare core has three DC solutions above a fold temperature.** The
   GDRV-forced sweep shows one solution at 115 °C and three at 118 °C for
   `scaled`; one at 118 °C and three at 120 °C for `unscaled`. Two are stable
   (the regulated state and a high-current state), one is unstable between
   them.
2. **The regulated branch does not end.** Seeded on it, an independent `op`
   converges to the regulated state at every temperature from 110 to 125 °C
   without gmin stepping. The pinned sweep leaves it through solver branch
   selection: from the bench's two-node seed, 9 or 10 of the 16 solves fall
   back to gmin stepping, and the solver returns one of the two high-current
   solutions at every temperature from the fold upward.
3. **The high-current state is reachable and latches in the bare core.**
   Pulled there by a 200 µs disturbance on GDRV at 125 °C, `scaled` stays at
   2.7547 V and 312.32 µA after release.
4. **With the stock injector the state does not exist.** `scaled_injector`
   has one DC solution at every probed temperature, every seed and sweep
   direction returns the regulated state, three supply-ramp starts settle on
   it, and the same disturbance recovers to it.
5. Output scaling does not remove the state. It moves the fold about 2 °C
   colder.

## Sweep against independent solves and both seeds

Each cell lists the temperatures at which a recipe returned each branch.
The two stable solutions and the unstable one are told apart by GDRV; the
GDRV sweep below places the unstable solution above 0.8 V and the stable
high-current one below it. `sweep_up` is `dc temp 110 125 1`, `sweep_down`
is `dc temp 125 110 -1`, both from the bench seed. Each `op_*` row is 16
independent solves after `reset`. The per-temperature values are under
`tc_bench` in `summary.json`.

| Circuit | Recipe | Regulated (°C) | High-current, GDRV below 0.8 V (°C) | High-current, GDRV above 0.8 V (°C) | gmin-stepping notes |
|---|---|---|---|---|---:|
| `scaled` | `sweep_up` | 110–117 | 118–122, 125 | 123–124 | 9 |
| `scaled` | `sweep_down` | 110–117 | 118–122, 125 | 123–124 | 9 |
| `scaled` | `op_pinned` | 110–117 | 118–122, 124–125 | 123 | 9 |
| `scaled` | `op_regulated` | 110–125 | – | – | 0 |
| `scaled` | `op_high` | 110–117 | 118–125 | – | 7 |
| `scaled_injector` | `sweep_up` | 110–125 | – | – | 7 |
| `scaled_injector` | `sweep_down` | 110–125 | – | – | 7 |
| `scaled_injector` | `op_pinned` | 110–125 | – | – | 8 |
| `scaled_injector` | `op_regulated` | 110–125 | – | – | 0 |
| `scaled_injector` | `op_high` | 110–125 | – | – | 12 |
| `unscaled` | `sweep_up` | 110–119 | 120–122, 124–125 | 123 | 9 |
| `unscaled` | `sweep_down` | 110–119 | 120–122, 124–125 | 123 | 9 |
| `unscaled` | `op_pinned` | 110–119 | 120–122, 124–125 | 123 | 10 |
| `unscaled` | `op_regulated` | 110–125 | – | – | 0 |
| `unscaled` | `op_high` | 110–119 | 120–125 | – | 10 |

- `sweep_up` and `sweep_down` agree at every temperature on every circuit:
  `dc temp` solves each point afresh, so neither is a continuation.
- From the bench seed the solver returns the unstable solution at 123 °C
  (and for `scaled`, in the sweeps, at 124 °C): 2.7430 V, GDRV 0.873 V and
  297.89 µA for `scaled` at 123 °C.
- Seeded on the high-current state, the bare circuits return it only from
  the fold upward (118 °C `scaled`, 120 °C `unscaled`). Below the fold the
  same seed returns the regulated state.

## The two stable states, and where the current goes

Total supply current is the output device plus the tail device plus the
amplifier's two mirror branches (plus the injector). Leg A is Q1's emitter
current. The divider current is the output device's current less the two
legs.

| Quantity | `unscaled`, regulated seed, 125 °C | `unscaled`, high seed, 125 °C | `scaled`, regulated seed, 125 °C | `scaled`, high seed, 125 °C | `scaled`, regulated seed, 118 °C | `scaled`, high seed, 118 °C | `scaled_injector`, pinned seed, 125 °C |
|---|---:|---:|---:|---:|---:|---:|---:|
| branch | regulated | high_current | regulated | high_current | regulated | high_current | regulated |
| VREF (V) | 1.230825 | 2.864438 | 1.196902 | 2.754719 | 1.197534 | 2.752907 | 1.196949 |
| core output (V) | 1.230825 | 2.864438 | 1.231099 | 2.833425 | 1.231749 | 2.831561 | 1.231148 |
| GDRV (V) | 1.937241 | 0.740702 | 1.879554 | 0.732466 | 1.871880 | 0.775917 | 1.879544 |
| VA (V) | 0.541029 | 0.583777 | 0.541043 | 0.583285 | 0.553930 | 0.595800 | 0.541045 |
| VB (V) | 0.541208 | 0.732802 | 0.541245 | 0.729427 | 0.554128 | 0.741770 | 0.541251 |
| VB − VA (mV) | 0.179 | 149.025 | 0.202 | 146.142 | 0.198 | 145.970 | 0.206 |
| tail (V) | 1.777631 | 2.337581 | 1.804143 | 2.339144 | 1.821915 | 2.331695 | 1.804151 |
| total Iq (µA) | 29.23 | 302.57 | 41.25 | 312.32 | 40.88 | 310.26 | 43.59 |
| output device (µA) | 9.87 | 31.57 | 13.93 | 40.48 | 13.81 | 40.44 | 13.93 |
| tail device (µA) | 9.67 | 146.12 | 13.65 | 146.81 | 13.52 | 144.29 | 13.65 |
| amplifier mirrors (µA) | 9.69 | 124.88 | 13.68 | 125.02 | 13.55 | 125.53 | 13.68 |
| leg A = Q1 emitter (µA) | 4.935 | 16.318 | 4.937 | 16.099 | 4.869 | 16.061 | 4.938 |
| leg B = Q2 emitters (µA) | 4.934 | 15.252 | 4.936 | 15.054 | 4.868 | 15.013 | 4.936 |
| divider (µA) | 0.000 | 0.000 | 4.054 | 9.332 | 4.074 | 9.365 | 4.055 |
| injector (µA) | -0.000 | 0.000 | -0.000 | 0.000 | -0.000 | -0.000 | 2.340 |

At 125 °C the `scaled` high-current state draws 271.07 µA more than the
regulated one: 133.17 µA in the tail device, 111.34 µA in the amplifier
mirrors and 26.56 µA in the output device (11.16 µA in leg A, 10.12 µA in
leg B, 5.28 µA in the divider). GDRV sits 2.24 V below the supply, the
output device is in triode with 0.14 V across it, and the amplifier inputs
are 146 mV apart. The amplifier cannot restore the loop from there.

## DC solutions by temperature

GDRV is forced from 0 to VDD in 251 steps on the startup-stability bench,
which holds a bare core and a core with the injector. A zero of the forcing
current is a DC solution of the closed loop. `stable` means the circuit
pushes GDRV back toward the crossing from both sides, with GDRV taken as the
slow node (it carries the compensation capacitor). The window columns read
the forcing current over GDRV = 0.6–1.1 V, where the extra solutions lie. A
negative forcing current means the circuit pulls GDRV up.

| Circuit | °C | Bare core: solutions | Bare: smallest abs. forcing current, GDRV 0.6–1.1 V (µA) | Core + injector: solutions | Injector: largest forcing current, GDRV 0.6–1.1 V (µA) |
|---|---:|---|---:|---|---:|
| `scaled` | 110 | 1: stable at 1.863 V (VREF 1.1979 V, 40.4 µA) | 0.816 | 1: stable at 1.863 V (VREF 1.1979 V, 42.8 µA) | -53.3 |
| `scaled` | 115 | 1: stable at 1.869 V (VREF 1.1973 V, 40.7 µA) | 0.261 | 1: stable at 1.869 V (VREF 1.1973 V, 43.1 µA) | -51.8 |
| `scaled` | 118 | 3: stable at 0.777 V (VREF 2.7528 V, 310.2 µA); unstable at 0.814 V (VREF 2.7497 V, 306.1 µA); stable at 1.872 V (VREF 1.1969 V, 40.9 µA) | 0.019 | 1: stable at 1.872 V (VREF 1.1970 V, 43.2 µA) | -51.0 |
| `scaled` | 120 | 3: stable at 0.755 V (VREF 2.7541 V, 311.8 µA); unstable at 0.845 V (VREF 2.7464 V, 302.1 µA); stable at 1.874 V (VREF 1.1969 V, 41.0 µA) | 0.015 | 1: stable at 1.874 V (VREF 1.1969 V, 43.3 µA) | -50.4 |
| `scaled` | 122 | 3: stable at 0.744 V (VREF 2.7545 V, 312.2 µA); unstable at 0.864 V (VREF 2.7441 V, 299.2 µA); stable at 1.876 V (VREF 1.1970 V, 41.1 µA) | 0.035 | 1: stable at 1.876 V (VREF 1.1971 V, 43.4 µA) | -49.9 |
| `scaled` | 125 | 3: stable at 0.733 V (VREF 2.7547 V, 312.3 µA); unstable at 0.888 V (VREF 2.7411 V, 295.5 µA); stable at 1.880 V (VREF 1.1965 V, 41.2 µA) | 0.045 | 1: stable at 1.880 V (VREF 1.1965 V, 43.6 µA) | -49.1 |
| `unscaled` | 110 | 1: stable at 1.921 V (VREF 1.2315 V, 28.3 µA) | 1.017 | 1: stable at 1.921 V (VREF 1.2315 V, 30.7 µA) | -72.8 |
| `unscaled` | 115 | 1: stable at 1.927 V (VREF 1.2313 V, 28.6 µA) | 0.450 | 1: stable at 1.927 V (VREF 1.2313 V, 31.0 µA) | -71.1 |
| `unscaled` | 118 | 1: stable at 1.930 V (VREF 1.2306 V, 28.8 µA) | 0.139 | 1: stable at 1.930 V (VREF 1.2307 V, 31.1 µA) | -70.0 |
| `unscaled` | 120 | 3: stable at 0.776 V (VREF 2.8633 V, 300.7 µA); unstable at 0.820 V (VREF 2.8604 V, 296.0 µA); stable at 1.932 V (VREF 1.2305 V, 28.9 µA) | 0.001 | 1: stable at 1.932 V (VREF 1.2305 V, 31.3 µA) | -69.4 |
| `unscaled` | 122 | 3: stable at 0.756 V (VREF 2.8641 V, 302.0 µA); unstable at 0.847 V (VREF 2.8580 V, 292.3 µA); stable at 1.934 V (VREF 1.2306 V, 29.0 µA) | 0.043 | 1: stable at 1.934 V (VREF 1.2306 V, 31.4 µA) | -68.7 |
| `unscaled` | 125 | 3: stable at 0.741 V (VREF 2.8644 V, 302.5 µA); unstable at 0.875 V (VREF 2.8554 V, 288.2 µA); stable at 1.937 V (VREF 1.2306 V, 29.2 µA) | 0.057 | 1: stable at 1.937 V (VREF 1.2307 V, 31.6 µA) | -67.8 |

The bare core's forcing current approaches zero in the window before the
fold (0.816 µA at 110 °C, 0.261 µA at 115 °C for `scaled`). With the
injector the circuit pulls GDRV up by at least 49.1 µA (`scaled`) and
67.8 µA (`unscaled`) everywhere in the window. That current is the
injector's MNC clamp (issue #52), whose gate is the output and whose source
is GDRV.

## Reachability

The pinned startup-ramp bench at 125 °C on `scaled`:

| Instance | VREF at 2.5 ms (V) | GDRV at 2.5 ms (V) | Supply current at 2.5 ms (µA) | VREF peak (V) |
|---|---:|---:|---:|---:|
| core + injector, 1 ms ramp | 1.196949 | 1.8795 | 43.59 | 1.2017 |
| core + injector, 1 µs ramp | 1.196949 | 1.8795 | 43.59 | 1.9866 |
| core + injector, 1 ns step, GDRV at VDD | 1.196949 | 1.8795 | 43.59 | 1.8896 |
| bare core, 1 ns step, GDRV at VDD | 0.000003 | 2.9476 | 0.00 | 0.2533 |

The three starts with the injector end on the regulated operating point
(1.196949 V, 43.59 µA, the `scaled_injector` DC value). VREF overshoots to
1.99 V on the 1 µs ramp and 1.89 V on the 1 ns step before settling. The bare
core started at GDRV = VDD stays in the zero-current state, which is the
bench's control.

A supply step cannot start the core at low GDRV, because the compensation
capacitor carries GDRV up with the rail. The kick decks instead start from
the regulated state with the supply on and pull 500 µA out of GDRV from 101
to 300 µs:

| Circuit | Before the kick (90 µs) | Held low (290 µs) | 10 µs after release (311 µs) | End (3 ms) |
|---|---|---|---|---|
| `scaled` | VREF 1.1969 V, GDRV 1.880 V, 41.25 µA | VREF 2.8052 V, GDRV -0.536 V, 376.06 µA | VREF 2.7547 V, GDRV 0.732 V, 312.34 µA | VREF 2.7547 V, GDRV 0.732 V, 312.32 µA |
| `scaled_injector` | VREF 1.1969 V, GDRV 1.880 V, 43.59 µA | VREF 2.7926 V, GDRV -0.043 V, 787.90 µA | VREF 1.1969 V, GDRV 1.880 V, 43.59 µA | VREF 1.1969 V, GDRV 1.880 V, 43.59 µA |

The kick drives the bare core's GDRV below ground (−0.54 V), which is a
property of the forcing, not an operating condition. The readings that
matter are after release: the bare core is in the high-current state 10 µs
after release and still there at 3 ms, and the core with the injector is
back on the regulated point 10 µs after release.

## Unresolved

- The fold temperature is bracketed, not located: between 115 and 118 °C for
  `scaled` and between 118 and 120 °C for `unscaled`, at `fs` / 2.97 V only.
  No other process, supply or mismatch draw was probed here.
- The stability labels assume GDRV is the slowest node. The kick transient
  supports that for the high-current state at 125 °C; the unstable solution
  was not tested in time domain.
- The transients cover 125 °C and one disturbance. They show that the bare
  core's state can be entered and held. They do not bound which disturbances
  enter it.
- With the injector, "one DC solution" rests on the 251-point GDRV sweep at
  six temperatures and on every seeded solve returning the regulated state.
  It is evidence at this corner, not a proof over PVT. The key-corner and
  45-corner screens check every sweep sample for the state instead.
