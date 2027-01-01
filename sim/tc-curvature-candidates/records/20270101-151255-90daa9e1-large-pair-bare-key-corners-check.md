# Operating-point check: `large-pair-bare` on `key-corners`

Derived from batch record [`20270101-151255-90daa9e1-large-pair-bare-key-corners`](20270101-151255-90daa9e1-large-pair-bare-key-corners.md). Verdict: **FAIL** (4 of 5 sweeps pass).

Limits: box TC < 50 ppm/°C, VREF within 1.176–1.224 V at every sample, peak Iq < 50 µA. A sample is `regulated` when all seven checks hold: nodes within 50 mV of the rails, supply current out of V1, |VA − VB| ≤ 5 mV, the three leg currents within 2%, both emitter junctions forward (0.2–1.2 V, 0 < VA − VBQ < 0.2 V), VDD − GDRV ≤ 1.8 V and VDD − core output ≥ 0.5 V. Any missing or off-branch sample fails its sweep.

| Sweep | VREF min | VREF 27 °C | VREF max | Box TC (ppm/°C) | Peak Iq (µA) | Regulated samples | Grade |
|---|---:|---:|---:|---:|---:|---:|---|
| `tt_27c_3.30v` | 1.195733 | 1.200001 | 1.200116 | 22.14 | 41.17 | 16 of 16 | pass |
| `sf_27c_3.30v` | 1.193118 | 1.197599 | 1.197740 | 23.39 | 41.06 | 16 of 16 | pass |
| `fs_27c_3.30v` | 1.196804 | 1.200965 | 1.201068 | 21.52 | 41.26 | 16 of 16 | pass |
| `ff_27c_2.97v` | 1.195017 | 1.199261 | 1.199371 | 22.00 | 40.74 | 16 of 16 | pass |
| `fs_27c_2.97v` | 1.196793 | 1.200960 | 2.754719 | 7862.02 | 312.32 | 15 of 16 | fail (1 sample(s) off the regulated branch; box TC; VREF window; peak Iq) |

## Flagged samples

| Sweep | Sample (°C) | Verdict | Failed checks |
|---|---:|---|---|
| `fs_27c_2.97v` | 125 | off_branch | loop_balanced, legs_equal, mirror_drive, output_headroom |

## Measured ranges over the regulated samples

|VA − VB| 0.108–0.201 mV, VDD − GDRV 1.089–1.438 V, VDD − core output 1.735–2.073 V.
