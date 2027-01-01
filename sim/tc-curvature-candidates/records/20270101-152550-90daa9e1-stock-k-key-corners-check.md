# Operating-point check: `stock-k` on `key-corners`

Derived from batch record [`20270101-152550-90daa9e1-stock-k-key-corners`](20270101-152550-90daa9e1-stock-k-key-corners.md). Verdict: **FAIL** (0 of 5 sweeps pass).

Limits: box TC < 50 ppm/°C, VREF within 1.176–1.224 V at every sample, peak Iq < 50 µA. A sample is `regulated` when all seven checks hold: nodes within 50 mV of the rails, supply current out of V1, |VA − VB| ≤ 5 mV, the three leg currents within 2%, both emitter junctions forward (0.2–1.2 V, 0 < VA − VBQ < 0.2 V), VDD − GDRV ≤ 1.8 V and VDD − core output ≥ 0.5 V. Any missing or off-branch sample fails its sweep.

| Sweep | VREF min | VREF 27 °C | VREF max | Box TC (ppm/°C) | Peak Iq (µA) | Regulated samples | Grade |
|---|---:|---:|---:|---:|---:|---:|---|
| `tt_27c_3.30v` | 1.186357 | 1.210323 | 1.216902 | 152.95 | 32.67 | 16 of 16 | fail (box TC) |
| `sf_27c_3.30v` | 1.189062 | 1.212077 | 1.217572 | 142.56 | 32.81 | 16 of 16 | fail (box TC) |
| `fs_27c_3.30v` | 1.186028 | 1.210559 | 1.217780 | 158.96 | 32.68 | 16 of 16 | fail (box TC) |
| `ff_27c_2.97v` | 1.186174 | 1.210068 | 1.216483 | 151.80 | 32.36 | 16 of 16 | fail (box TC) |
| `fs_27c_2.97v` | 1.186030 | 1.210551 | 1.217767 | 158.89 | 32.68 | 16 of 16 | fail (box TC) |

## Flagged samples

None: every sample of every sweep is on the regulated branch.

## Measured ranges over the regulated samples

|VA − VB| 0.093–0.185 mV, VDD − GDRV 1.049–1.395 V, VDD − core output 1.752–2.114 V.
