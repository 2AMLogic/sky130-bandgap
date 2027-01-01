# Operating-point check: `stock-k-injector` on `key-corners`

Derived from batch record [`20270101-152550-90daa9e1-stock-k-injector-key-corners`](20270101-152550-90daa9e1-stock-k-injector-key-corners.md). Verdict: **FAIL** (0 of 5 sweeps pass).

Limits: box TC < 50 ppm/°C, VREF within 1.176–1.224 V at every sample, peak Iq < 50 µA. A sample is `regulated` when all seven checks hold: nodes within 50 mV of the rails, supply current out of V1, |VA − VB| ≤ 5 mV, the three leg currents within 2%, both emitter junctions forward (0.2–1.2 V, 0 < VA − VBQ < 0.2 V), VDD − GDRV ≤ 1.8 V and VDD − core output ≥ 0.5 V. Any missing or off-branch sample fails its sweep.

| Sweep | VREF min | VREF 27 °C | VREF max | Box TC (ppm/°C) | Peak Iq (µA) | Regulated samples | Grade |
|---|---:|---:|---:|---:|---:|---:|---|
| `tt_27c_3.30v` | 1.186551 | 1.210324 | 1.216902 | 151.98 | 35.49 | 16 of 16 | fail (box TC) |
| `sf_27c_3.30v` | 1.189881 | 1.212085 | 1.217572 | 138.46 | 35.48 | 16 of 16 | fail (box TC) |
| `fs_27c_3.30v` | 1.186081 | 1.210559 | 1.217780 | 158.70 | 35.69 | 16 of 16 | fail (box TC) |
| `ff_27c_2.97v` | 1.186523 | 1.210071 | 1.216484 | 150.06 | 34.73 | 16 of 16 | fail (box TC) |
| `fs_27c_2.97v` | 1.186079 | 1.210551 | 1.217767 | 158.65 | 35.02 | 16 of 16 | fail (box TC) |

## Flagged samples

None: every sample of every sweep is on the regulated branch.

## Measured ranges over the regulated samples

|VA − VB| 0.093–0.253 mV, VDD − GDRV 1.049–1.395 V, VDD − core output 1.752–2.114 V.
