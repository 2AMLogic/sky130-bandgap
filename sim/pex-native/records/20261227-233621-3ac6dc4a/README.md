# TT supply and temperature probes for #990

Each `bench-tt-*.json` contains the schematic, full extraction and three
contractions at the supply in its filename. The 16-element `vref_t` arrays
are VREF in volts from −40 through 125 °C in 11 °C steps. The 27 °C result
is a separate interpolated measurement. The deck records supply, process and
the 27 °C corner label in `corner`.

These are sequential local ngspice debug probes. The fleet client required
a provisioning script unavailable in this checkout and returned no reports.
The earlier fleet attempt is documented in
[the capacity record](../20261227-230521-56fdf057/fleet-attempt.md).
The simulations used the pinned PDK and the bench at the input commit in
[inputs.json](inputs.json). The current renderer also displays the full
circuit's sampled extrema.

To reproduce an individual diagnostic, set `V` to 2.97, 3.30 or 3.63 and
use a fresh output directory.

```sh
python3 -I sim/pex-native/attribute_nets.py bench --process tt --supply "$V" \
    --variants full,no:R1_links,no:R2_links,no:legpins --json > "bench-tt-$V.json"
python3 -I sim/pex-native/attribute_nets.py render --out "bench-tt-$V.json"
```

The rendered voltage table gives each variant minus schematic and minus
full at 27 °C and at its own minimum and maximum. The temperature table
uses full minus each contracted variant at the same temperature. The
controls reproduce all 18 TT voltages in the [graph-mode comparison](../20261227-192431-333be490/graded-deltas.json).
At 3.30 V all five variants also reproduce the three voltage readings
in the [fleet sweep](../20261227-215532-5edaade6/sweep.json).
