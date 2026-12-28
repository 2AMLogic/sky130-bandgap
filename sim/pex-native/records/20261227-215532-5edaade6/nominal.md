Operating point: tt / 27 C / 3.30 V (op)

| variant | nets contracted | VREF (V) | vs schematic (mV) | vs full (mV) |
|---|---|---:|---:|---:|
| `full` | 0 nets | 1.227175 | +16.838 | +0.000 |
| `no:R1_links` | 6 nets | 1.318750 | +108.413 | +91.575 |
| `no:R2_links` | 136 nets | 1.124630 | -85.707 | -102.545 |
| `no:VA` | 1 nets | 1.224732 | +14.395 | -2.443 |
| `no:VB` | 1 nets | 1.233746 | +23.409 | +6.571 |
| `no:VBQ` | 1 nets | 1.235243 | +24.906 | +8.068 |
| `no:VDD` | 1 nets | 1.227243 | +16.906 | +0.068 |
| `no:VOUT` | 1 nets | 1.225698 | +15.361 | -1.477 |
| `no:VSS` | 1 nets | 1.227191 | +16.854 | +0.016 |
| `no:legpins` | 4 nets | 1.237931 | +27.594 | +10.756 |
| `no:links` | 142 nets | 1.198520 | -11.817 | -28.655 |
| `no:rails` | 2 nets | 1.227259 | +16.922 | +0.084 |
| `no:rest` | 10 nets | 1.227227 | +16.890 | +0.052 |
| `none` | 158 nets | 1.210337 | +0.000 | -16.838 |
| `only:R1_links` | 152 nets | 1.132940 | -77.397 | -94.235 |
| `only:R2_links` | 22 nets | 1.334133 | +123.796 | +106.958 |
| `only:legpins` | 154 nets | 1.198666 | -11.671 | -28.509 |
| `only:links` | 16 nets | 1.238072 | +27.735 | +10.897 |
| `only:rails` | 156 nets | 1.210242 | -0.095 | -16.933 |
| `only:rest` | 148 nets | 1.210279 | -0.058 | -16.896 |
| `scale:legpins=0.2` | none (cards rescaled) | 1.235739 | +25.402 | +8.564 |
| `scale:links=0.1` | none (cards rescaled) | 1.201862 | -8.475 | -25.313 |
| `scale:links=0.1+legpins=0.2` | none (cards rescaled) | 1.211071 | +0.734 | -16.104 |
| `scale:links=0.25` | none (cards rescaled) | 1.206651 | -3.686 | -20.524 |
| `scale:links=0.5` | none (cards rescaled) | 1.214085 | +3.748 | -13.090 |
| `schematic` | all (reference netlist) | 1.210337 | +0.000 | -16.838 |

marginal = full - no:<G>; standalone = only:<G> - schematic

| group | marginal (mV) | standalone (mV) |
|---|---:|---:|
| R1_links | -91.575 | -77.397 |
| R2_links | +102.545 | +123.796 |
| legpins | -10.756 | -11.671 |
| rails | -0.084 | -0.095 |
| rest | -0.052 | -0.058 |
| VB | -6.571 | |
| VBQ | -8.068 | |
| VA | +2.443 | |
| VOUT | +1.477 | |
| VSS | -0.016 | |
| VDD | -0.068 | |

total +16.838; sum of standalone +34.575; interaction -17.737
links alone +27.735; everything else alone -11.817; links x rest interaction +0.920
within links: both +27.735 - (R1 -77.397 + R2 +123.796) = -18.664
