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

## `20261215-044523-41d3ac6d.topology.spice`

This fixture comes from the curated-deck extraction of routed record
`20261215-044523-41d3ac6d`. It retains the top-level pins and every device's
terminal nets and model, plus MOS `L` and `W` and PNP `AE`. The injector test
uses those fields to identify each device, check connectivity against
`reference.spice`, and check that NC1 has no other connections. The full
extraction is recorded in the [artifact manifest](../../../manifests/artifacts/layout-bandgap-core-20261215-044523-41d3ac6d.manifest.json).

To regenerate, run from the repository root with `KLT_ARTIFACT_BROKER`
configured. The filter joins the pin-list continuation and selects the
topology fields from the archived card format.

```bash
raw_dir=$(mktemp -d)
manifest=manifests/artifacts/layout-bandgap-core-20261215-044523-41d3ac6d.manifest.json
sha256=e17056a031e14ad03aa101c2f52a6b218af9c9f00adefc166f3100ab124c5d34
klt artifact get "$manifest#$sha256" -o "$raw_dir/raw.spice" &&
awk '
    /^\.SUBCKT / { header = $0; next }
    header && /^\+/ { header = header substr($0, 2); next }
    header { print header; header = "" }
    /^M/ { NF = 8; print }
    /^Q/ { NF = 6; print }
    /^X/ { NF = 5; print }
    /^\.ENDS / { print }
' "$raw_dir/raw.spice" > layout/tests/fixtures/20261215-044523-41d3ac6d.topology.spice
```
