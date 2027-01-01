# Operating-point check: `large-pair` on `key-corners`

Derived from batch record [`20270101-154806-90daa9e1-large-pair-key-corners`](20270101-154806-90daa9e1-large-pair-key-corners.md). Verdict: **PASS** (5 of 5 sweeps pass).

Limits: box TC < 50 ppm/°C, VREF within 1.176–1.224 V at every sample, peak Iq < 50 µA. A sample is `regulated` when all seven checks hold: nodes within 50 mV of the rails, supply current out of V1, |VA − VB| ≤ 5 mV, the three leg currents within 2%, both emitter junctions forward (0.2–1.2 V, 0 < VA − VBQ < 0.2 V), VDD − GDRV ≤ 1.8 V and VDD − core output ≥ 0.5 V. Any missing or off-branch sample fails its sweep.

| Sweep | VREF min | VREF 27 °C | VREF max | Box TC (ppm/°C) | Peak Iq (µA) | Regulated samples | Grade |
|---|---:|---:|---:|---:|---:|---:|---|
| `tt_27c_3.30v` | 1.195733 | 1.200003 | 1.200118 | 22.15 | 44.00 | 16 of 16 | pass |
| `sf_27c_3.30v` | 1.193119 | 1.197606 | 1.197763 | 23.50 | 43.74 | 16 of 16 | pass |
| `fs_27c_3.30v` | 1.196804 | 1.200965 | 1.201069 | 21.52 | 44.26 | 16 of 16 | pass |
| `ff_27c_2.97v` | 1.195017 | 1.199263 | 1.199375 | 22.02 | 43.11 | 16 of 16 | pass |
| `fs_27c_2.97v` | 1.196793 | 1.200961 | 1.201066 | 21.56 | 43.59 | 16 of 16 | pass |

## Flagged samples

None: every sample of every sweep is on the regulated branch.

## Measured ranges over the regulated samples

|VA − VB| 0.108–0.257 mV, VDD − GDRV 1.089–1.438 V, VDD − core output 1.735–2.073 V.
