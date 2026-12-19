# Test fixtures (layout)

Tool output and derived fixtures let the unit gates run without a `klt`
install or a PDK. The source and regeneration commands are recorded below.

## `20260923-070209-dbd57a9.pdk-extract.spice`

The raw, pre-translation PDK-bound extraction of the committed thin-oxide
GDS `layout/bandgap-core/reports/20260923-070209-dbd57a9/
bandgap_core_routed.gds` (sha256
`311c0f14cdd85aa5255018c590cbe755e31fd1ac81e04895d6302fea2146aae9`).
Issue #620's flavour gate must FAIL on it: every MOS card binds a
1.8 V wrapper (19 `sky130_fd_pr__nfet_01v8` + 54
`sky130_fd_pr__pfet_01v8`), none the 5 V `*_g5v0d10v5` cards the schematic
specifies. Reproduce with klt 0.8.0 and the `sim/pdk.json` PDK pin:

```bash
klt extract <that .gds> --deck sky130 --top bandgap_core_routed \
  --pdk sky130A -o raw.spice --format json > /dev/null
```

Card *models* are stable across hosts; the anonymous `$N` net names are not
(`klt extract`'s own docs say so) -- which is why the gate counts models
and never diffs netlist text.

## `dr025-injector.topology.spice`

This fixture retains the top-level pins, device terminals, MOS dimensions
and PNP emitter areas from the DR-025 layout's curated-deck extraction.
The locally generated GDS had SHA-256
`38363ff187f0c4d1f1287a754694e765206aff1a178a2e42698c66976e779e39`.
Regenerate with the routed layout flow, using the raw extraction in its
staging directory as input. Anonymous net names and device order can vary.

```bash
awk '
    /^\.SUBCKT / { header = $0; next }
    header && /^\+/ { header = header substr($0, 2); next }
    header { print header; header = "" }
    /^M/ { NF = 8; print }
    /^Q/ { NF = 6; print }
    /^X/ { NF = 5; print }
    /^\.ENDS / { print }
' "$staging_dir/bandgap_core_routed.extract.spice" > layout/tests/fixtures/dr025-injector.topology.spice
```
