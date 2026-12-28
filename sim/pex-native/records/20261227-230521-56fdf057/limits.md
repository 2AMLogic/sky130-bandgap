Full extraction against row 1b and item 7, rendered from `../20261227-215532-5edaade6/sweep.json` (3.30 V).

| corner | observable | schematic (V) | full (V) | row 1b window | Δ (mV) | item 7 limit (mV) |
|---|---|---:|---:|---|---:|---|
| ff_27c_3.30v | vref_27 | 1.210079 | 1.226817 | 1.176–1.224 FAIL | +16.738 | 5 FAIL |
| ff_27c_3.30v | vref_min | 1.186566 | 1.207409 | 1.176–1.224 PASS | +20.843 | 10 FAIL |
| ff_27c_3.30v | vref_max | 1.216497 | 1.231132 | 1.176–1.224 FAIL | +14.635 | 10 FAIL |
| fs_27c_3.30v | vref_27 | 1.210560 | 1.227348 | 1.176–1.224 FAIL | +16.788 | 5 FAIL |
| fs_27c_3.30v | vref_min | 1.186081 | 1.206901 | 1.176–1.224 PASS | +20.820 | 10 FAIL |
| fs_27c_3.30v | vref_max | 1.217780 | 1.232288 | 1.176–1.224 FAIL | +14.508 | 10 FAIL |
| sf_27c_3.30v | vref_27 | 1.212085 | 1.229123 | 1.176–1.224 FAIL | +17.038 | 5 FAIL |
| sf_27c_3.30v | vref_min | 1.189881 | 1.211164 | 1.176–1.224 PASS | +21.283 | 10 FAIL |
| sf_27c_3.30v | vref_max | 1.217572 | 1.232641 | 1.176–1.224 FAIL | +15.069 | 10 FAIL |
| ss_27c_3.30v | vref_27 | 1.210699 | 1.227648 | 1.176–1.224 FAIL | +16.949 | 5 FAIL |
| ss_27c_3.30v | vref_min | 1.186756 | 1.207791 | 1.176–1.224 PASS | +21.035 | 10 FAIL |
| ss_27c_3.30v | vref_max | 1.217457 | 1.232203 | 1.176–1.224 FAIL | +14.746 | 10 FAIL |
| tt_27c_3.30v | vref_27 | 1.210325 | 1.227162 | 1.176–1.224 FAIL | +16.837 | 5 FAIL |
| tt_27c_3.30v | vref_min | 1.186551 | 1.207473 | 1.176–1.224 PASS | +20.922 | 10 FAIL |
| tt_27c_3.30v | vref_max | 1.216902 | 1.231590 | 1.176–1.224 FAIL | +14.688 | 10 FAIL |

By supply, from `../20261227-192431-333be490/graded-deltas.json` (range over five processes).

| supply | `vref_27` Δ (mV) | `vref_min` Δ (mV) | `vref_max` Δ (mV) | row 1b FAIL corners: 27 / min / max (full extraction) |
|---|---:|---:|---:|---|
| 2.97 V | +16.735 … +17.034 | +20.814 … +21.259 | +14.506 … +15.065 | 5 of 5 / 0 of 5 / 5 of 5 |
| 3.30 V | +16.738 … +17.038 | +20.820 … +21.283 | +14.508 … +15.069 | 5 of 5 / 0 of 5 / 5 of 5 |
| 3.63 V | +16.740 … +17.041 | +20.824 … +21.304 | +14.509 … +15.071 | 5 of 5 / 0 of 5 / 5 of 5 |
