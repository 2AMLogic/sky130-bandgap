# `sim/pex-native` — native `klt pex` pilot (issue #335)

One bench (output-voltage TC, spec rows 1a/1b), injector-inclusive composed cell,
klt pinned by `layout/requirements.txt` (`uvx`). Reproduce from a clean checkout:
`sim/pex-native/run.sh` (15 corners x 2 sides go to the batch fleet; a failed
submit fails the run, nothing is retried locally). Then
`grade_deltas.py records/<stamp>/pex-stdout.json` applies `delta-limits.json`.

| File | Role |
|---|---|
| `delta-limits.json` | pilot delta limits, committed before any result |
| `reference/bandgap_core_composed.spice` | generated flat schematic reference with the routed cell's 15 pins (`compose_reference.py [--check]`) |
| `reference/gds-references.json` | maps the routed GDS SHA-256 to the SHA-256 of its matching schematic snapshot |
| `measure_command.py` | `klt pex --measure-command` hook; `PEX_NATIVE_BACKEND=local` runs ONE probe corner only |
| `check_inputs.py` / `pexlib.py` | refuses pin mismatch, injector-less reference, incomplete matrix |
| `records/` | append-only runs: klt report (`pex-stdout.json`), `inputs.json` hashes, per-job fleet receipts |

Before extraction, `run.sh` hashes the selected GDS and resolves its entry in
`reference/gds-references.json` to `reference/<schematic-sha256>.spice`.
The September and November layouts both use the six-device injector. Their
matching reference is pinned in the pilot and resistance-network records.
The December eleven-device layout (DR-022, record `20261215-084825-6bf2f3db`,
GDS SHA-256 `bbc68720…`) promotes `FL` and `FH` beside the thirteen pins and is
bound to the 15-pin composed reference (`c178e808…`).
For a new layout, commit its matching schematic snapshot and add the digest
pair. An unknown GDS or a missing or corrupt snapshot stops the run before
fleet submission. For an archived comparison, `attribute_delta.py` and
`geometry_probe.py` use the selected record's own `inputs.json` reference pin.

The injector check reads its device inventory from the layout side. A cell
promoting `FL`/`FH` must find DR-022's eleven devices in its reference, any
other the original six (`pexlib.check_reference`; the inventory and both card
dialects live in `sim/bin/post_layout_spice.py`, shared with the post-layout
startup benches' guard).

The hook passes the extracted netlist directly to `post_layout_spice.translate_extracted_netlist`.
For unbound klt 0.8.0 resistors (`X$n … res_high_po r=V`), the translator emits
a two-terminal `R$n` card at the extracted resistance. When the hook finds any
of these generic X cards, their count must equal the translator's total resistor
count. The translator also accepts the legacy `R$n … res_high_po` syntax.

Since issue #614, `run.sh` extracts with the pinned `--pdk sky130A`. Bound
resistors keep their bulk terminal, `sky130_fd_pr__res_high_po` model and drawn
geometry. The PNP macros and MOS wrappers are described in the 2026-11-20 section below.

`pex-netlist.spice` in a record is klt's `-o` file: with klt 0.8.0 it holds the extracted SPICE netlist, not a JSON report (written before the final stdout report);
`pex-stdout.json` is the complete report.

## Graph-resistance extraction on the active layout (#613)

Run `sim/pex-native/run.sh <new-stamp> --resistance-graph --resistance-network`.
The runner resolves the GDS named by `layout/bandgap-core/reports/LATEST` and
checks store-backed bytes against the record's manifest. It checks the raw MOS
wrappers against `flavour.json` and reads the resistor-leg networks from the
extractor's report before submitting the two 15-corner matrices. The pin it
extracts with is `layout/requirements.txt`'s, which is also what the post-layout
benches' graph-mode snapshot key carries (`sim/bin/post_layout_common.py`,
`resolve_parasitics_snapshot(extraction_mode="graph")`).

### Wheel qualification (2026-12-27, klt 0.10.1 on `20261215-112700-c25182b6`)

The published `klayout-tools==0.10.1` wheel (release tag `v0.10.1`, commit
`fcfe97c4`, KLayout 0.30.14) was qualified by extraction on the layout `LATEST`
selects, `20261215-112700-c25182b6`: store-backed GDS SHA-256 `bbc68720…`
(`manifests/artifacts/layout-bandgap-core-20261215-112700-c25182b6.manifest.json`),
PDK binding `sky130A` at open_pdks `f6eeac7`, deck `sky130` released at
`parasitic_corner: nominal`, `r_cut_ohm: null` (each landing takes the deck's
characterized per-cut value, klayout-tools#6917). One extraction takes about
17.5 minutes of single-core CPU on this GDS.

The raw extraction bound all 22 NFET and 56 PFET fingers to the 5 V wrappers
`flavour.json` expects (`mos-flavour.json`: clean). The per-card class census
is 22 `nfet`, 56 `pfet`, 24 `pnp`, 145 `res_high_po` over 247 devices and
158 nets.

| Resistor-leg net | Graph terminals | Written to SPICE |
|---|---:|---|
| VB | 10 | Reduced network, 45 pair resistors |
| VBQ | 9 | Reduced network, 36 pair resistors |
| VA | 17 | Reduced network, 136 pair resistors |
| VOUT | 8 | Reduced network, 28 pair resistors |

Across 158 nets klt wrote 11 reduced networks, 142 graph-derived two-terminal
scalar resistances and 5 legacy stars. No resistor-leg net is among the
fallbacks; each net's disposition and reason are in
`extraction.resistance_graph.nets[].network` of the record's `extract-only.json`:

| Net | Fallback reason |
|---|---|
| VDD, VSS | `graph_too_large` |
| FH, NG, $179 | `terminal_mismatch` |

### Native 15-corner record on the graph-derived netlist (2026-12-27)

Record `records/20261227-192431-333be490/` is the measurement the qualification
gates: both graph flags on the pinned 0.10.1 wheel, the same GDS (netlist
SHA-256 `cfe7ad44…`, byte-identical to the qualification extraction and to the
post-layout benches' shared snapshot), PDK binding and reference as above,
15 corners on the batch fleet, 0 errored rows. It supersedes
`records/20261120-pdk-bound/` as item 7's citation.

**Outcome: item 7 stays `unmet`; the sign of the error flipped.** Against
`delta-limits.json` (unchanged) `grade_deltas.py` finds 45 of 45 deltas out of
limit (`graded-deltas.json`):

| Observable | Limit | Extracted minus schematic, 15 corners | Pilot star model (`20261120-pdk-bound`) |
|---|---:|---:|---:|
| `vref_27` | 5 mV | +16.7 to +17.0 mV | -27.4 to -28.0 mV |
| `vref_min` | 10 mV | +20.8 to +21.3 mV | -22.3 to -35.3 mV |
| `vref_max` | 10 mV | +14.5 to +15.1 mV | -22.3 to -35.3 mV |

A first run of the 15-corner command (`--resistance-graph --resistance-network`,
started 18:18 UTC) lost one extracted-leg shard to fleet capacity
(`lost_shard`: `batch-fleet-provision.sh` exit 75 at `ff_27c_3.63v`) and
graded 42 of 42 measured deltas out of limit by the same margins; it was
replaced by the complete record above before anything was committed.

### What accounts for the nominal offset?

The [simulated schematic](records/20261227-192431-333be490/pex/measure/schematic/measure-schematic/v3.30/netlist.cir#L44)
models repeated resistor heads on **all three legs**. Each main resistor
has a shortened body. A replica (e.g. `XR1_HD`) and a controlled source
(`ER1_HD`) repeat the replica drop for the remaining contacts. Counting
only the three main cards omits that compensation.

At TT, 27 °C and 3.30 V, the local ngspice operating-point probe gave:

| Circuit | VREF | Difference from schematic |
|---|---:|---:|
| Schematic | 1.210337 V | 0 |
| Extracted as published | 1.227175 V | +16.838 mV |
| Extracted with all 2,434 interconnect resistors contracted | 1.210337 V | 0 to displayed precision |
| Extracted with only VB, VBQ, VA and VOUT contracted (245 resistors) | 1.237931 V | +27.594 mV |

To reproduce, use `attribute_delta.probe_block` with `pexlib.side_block` on
the record's pinned reference and `extracted.spice`. For each control,
merge the endpoints of each selected R card into one node and remove that
card before translation. Keep every device, capacitor and `Rvsubs_dctie`.
These are single-point diagnostics. The 15-corner table above comes from
the original temperature sweeps.

At this bias the interconnect accounts for the offset. Shorting the four
leg nets alone **raises** VREF by 10.756 mV, so their voltage drops partly
compensate the effect of the other nets. The next section isolates those
other nets and their interactions (#990).

### Net attribution of the graph-mode residual (2026-12-27, issue #990)

Record `records/20261227-215532-5edaade6/` (`attribute_nets.py`, unit tests
`sim/tests/test_pex_native.py::AttributeNets`). Read-only over the #613
record: same GDS, PDK, device cards, capacitors and reference in every row;
the only axis is which nets keep their parasitic cards. A variant
**contracts** a set of nets (removes their `R` cards and merges every node of
the net into one), or rescales a group's cards (`scale:<G>=<f>`).

    python3 -I sim/pex-native/attribute_nets.py groups                   # cards -> groups (pure Python)
    python3 -I sim/pex-native/attribute_nets.py nominal [--variants a,b]  # one op point, one sequential local
                                                                         # `ngspice -b` per variant (debug probe)
    python3 -I sim/pex-native/attribute_nets.py bench [--process P --supply V]
                                                                         # one corner of the bench deck per variant
    python3 -I sim/pex-native/attribute_nets.py sweep --out DIR           # the same variants on the batch fleet
                                                                         # through the output-voltage-tc bench
    python3 -I sim/pex-native/attribute_nets.py replay --out DIR          # rebuild sweep.json from DIR's reports
    python3 -I sim/pex-native/attribute_nets.py render --out FILE.json    # markdown for a sweep/bench document

Give each sweep an empty output directory. The command reserves it before
staging the first deck. A second invocation using the same directory exits
before it can overwrite a pending request. Before submission, `sweep-inputs.json`
records the requested names and directories, the supplies, the SHA-256 of the
deck for each variant at each supply, and the pinned client model-library digest.
For example, `scale:links=.5` and `scale:links=5` have separate decks.

Each corner uses the 600 s post-layout budget. All five default processes at
one supply fit on one worker with a 3,120 s bound under the 3,600 s fleet
ceiling. A sharded run (for example, all seven processes in `sim/pdk.json`)
requires a KLT receipt that lists each worker's `corner_ids`. The pinned
0.10.1 client omitted those IDs in the sharded #613 receipt. Its model
evidence cannot establish which worker simulated each corner.

During collection and replay, the saved deck and the report must both match
the digest for the requested variant and supply. For runs that predate deck
digests, replay regenerates the expected decks from the source record. Pass
`replay --record DIR` if the sweep used a different record from the default.

`nominal`, `bench` and `sweep` all require the PDK variant and open_pdks
revision in `sim/pdk.json`. Collection and replay also verify every worker's
executed variant, revision, model-library digest and comparison status.
For the archived sweep that predates the manifest, the expected library
digest comes from the independently recorded #613 post-layout control
(`sim/output-voltage-tc-post-layout/records/20261227-191637-333be490.json`).
Replay rejects old scaled directories with ambiguous names such as `scale_links_5`.
`render` reads a saved summary. To verify the raw fleet evidence, run
`replay` first and render its output.

`no:<G>` contracts group G alone (marginal effect = `full − no:<G>`);
`only:<G>` contracts everything else (standalone effect = `only:<G> −
schematic`). The two R2 legs' links are one group, `R2_links`: a one-legged
change is not a small perturbation that isolates a leg. Contracting R2A's
links alone reads +78.893 mV and R2B's alone −136.673 mV (`no:R2A_links`,
`no:R2B_links`, same operating point, GDRV still ≈ 2.05 V), i.e. the loop
settles at a different current (the hub-to-emitter `dVBE` reads 68.8 / 55.9 mV
against 62.3 mV) rather than at the schematic's, so neither row is a link
"contribution". A drawn change to the inter-unit links applies to both legs
together, which is what `R2_links` varies.

| group | nets | cards | conducting resistance |
|---|---:|---:|---|
| `R1_links` (VB→VBQ chain) | 6 | 12 | 2435.7 Ω total, 405.6–407.9 Ω per link |
| `R2A_links` (VOUT→VA chain) | 68 | 136 | 28127.0 Ω total, 408.3–535.0 Ω per link |
| `R2B_links` (VOUT→VB chain) | 68 | 136 | 27973.9 Ω total, 408.3–502.1 Ω per link |
| `VB` | 1 | 45 | R2B's last unit ↔ R1's first unit: 453.45 Ω |
| `VBQ` | 1 | 36 | R1's last unit ↔ the eight Q2 emitters: 246.0 Ω with the emitters tied (253–262 Ω to each one) |
| `VA` | 1 | 136 | R2A's last unit ↔ the eight Q1 emitters: 336.9 Ω with the emitters tied (345–348 Ω to each one) |
| `VOUT` | 1 | 28 | R2A top ↔ R2B top: 435.49 Ω; MPOUT drain ↔ a top: 480–494 Ω; the pin hangs 1.4–2.1 kΩ off the current path (560–565 Ω to the tops, 431–440 Ω to the drains) |
| `VDD`, `VSS` (legacy stars) | 2 | 347 | rails |
| `amp` (`D1 D2 PN TAIL`), `GDRV`, `injector` (`NE NG FL FH $179`) | 10 | 1558 | gates, mirror nodes, startup |

The `VB` and `VOUT` figures are terminal-pair values: nodal solves of the
written cards that equal the extractor's `pair_resistance_ohm` entry at those
two terminals (the matrix is indexed like the net's `terminals` list, not like
the SPICE `__t<n>` suffix). `VA` and `VBQ` have one resistor terminal feeding
eight emitters. Each resistor-to-emitter value is likewise a matrix entry
(345–348 Ω and 253–262 Ω). The 336.9 Ω and 246.0 Ω "tied" figures are **not**
entries of the matrix: they are solves with the eight emitters forced to one
potential, an approximation of the parallel group that is used for scale only
and enters no variant. `groups --json` reports both (`emitter_group`), and the
unit test checks the named terminals. The pair values sit where the #573
geometry check put the "with the two 152 Ω licon cuts" branch (399–405 Ω)
rather than the "without" one (95–101 Ω).

**Nominal attribution (tt / 27 °C / 3.30 V op, `nominal.json`).** The four
controls of the previous section reproduce to the microvolt (`schematic`
1.210337 V, `full` +16.838 mV, `none` 0.000 mV, `no:legpins` +27.594 mV).

| group | marginal: `full − no:<G>` | standalone: `only:<G> − schematic` |
|---|---:|---:|
| chain links, 142 nets (2435.7 + 28127.0 + 27973.9 Ω) | | **+27.735** |
| … `R1_links` | −91.575 | −77.397 |
| … `R2_links` | +102.545 | +123.796 |
| leg pins `VB VBQ VA VOUT` | −10.756 | −11.671 |
| … `VB` / `VBQ` / `VA` / `VOUT` | −6.571 / −8.068 / +2.443 / +1.477 | |
| rails `VDD VSS` | −0.084 | −0.095 |
| rest (`amp`, `GDRV`, `injector`; 1558 cards) | −0.052 | −0.058 |
| total | | +16.838 |

The rails, the error amp, the gate drive and the injector (1,558 of the
2,434 cards) sum to −0.136 mV marginal and −0.153 mV standalone. The
interactions do not add linearly, because VREF ≈ VBE + ΔVBE·(1 + R2/R1) is a
ratio:

* links ↔ everything else: +16.838 − (+27.735 − 11.817) = **+0.920 mV**;
* inside the links: +27.735 − (−77.397 + 123.796) = **−18.664 mV** (the R1
  links raise R1 and cut the branch current, −77 mV alone; the R2 links
  raise K, +124 mV alone; together they read +27.7 mV, not their sum);
* over all five groups: 16.838 − 34.575 = **−17.737 mV**.

**What the 410 Ω links are.** On 141 of the 142 link nets the extractor's
graph scalar exceeds its conductor series sum (`legacy_resistance_ohm`) by
283.2–283.3 Ω; the exception, `$107`, differs by 291.6 Ω (502.078 against
210.480 Ω). The series sum grows with routing length (≈ 114.8 Ω + 1.04 Ω/µm
over terminal pitches of 2.6–110 µm, r = 0.88). The likely reading is that the
graph path enters each unit through its own poly head and licon
(klayout-tools#7029 describes that path population), while the bound PDK card
already carries a head/contact element: `sky130_fd_pr__res_high_po` is one
`rhead` per device in series with `rbody` (DR-003). **How much of the 283 Ω
duplicates that element has not been measured.** The excess is a difference
between two extraction methods, which also differ in their sheet estimates
(the two nominal poly cuts in the deck total 304 Ω), and the model element's
value depends on bias and temperature (a TT / 27 °C, W = 1 µm, L = 5 µm, 1 µA
probe gives 299.47 Ω across it). Contracting whole nets establishes that the
result is sensitive to the link interconnect, not how much of that
interconnect is duplicated. The terminal-convention question is filed as
klayout-tools#11573.

**What-if probes (same operating point).** Rescaling a group's cards is not a
layout change, nor a model of moving the resistor terminals: each row is only
the circuit's response to the stated scaling.

| variant | VREF vs schematic |
|---|---:|
| `scale:links=0.5` | +3.748 mV |
| `scale:links=0.25` | −3.686 mV |
| `scale:links=0.1` | −8.475 mV (approaches `only:legpins`, −11.7 mV) |
| `scale:legpins=0.2` | +25.402 mV |
| `scale:links=0.1+legpins=0.2` | **+0.734 mV** |

**Temperature extrema and process (batch fleet, `sweep.json`, `sweep.md`).**
Eleven variants × five processes at 3.30 V through the output-voltage-tc
bench (its in-deck −40…125 °C sweep), 55 rows, 0 errored, one `klt sim`
request per variant (`--wait-for-capacity 600`). The `schematic` and `full`
controls reproduce the #613 record's `graded-deltas.json` to the microvolt at
every shared corner (`full` tt: +16.837 / +20.922 / +14.688 mV), and the tt
rows equal a local run of the same bench deck (`bench-tt.json`).

`vref_min` and `vref_max` are each variant's own extremum, and **two variants
need not reach it at the same temperature** (`full` is lowest at 125 °C,
`no:R1_links` at −40 °C). The next table is what the grader compares
(extremum against extremum); it is not a physical contribution at any one
temperature. Signed shifts against the schematic variant at the same process,
range over the five:

| variant | `vref_27` Δ | `vref_min` Δ | `vref_max` Δ |
|---|---:|---:|---:|
| `full` | +16.738 … +17.038 | +20.820 … +21.283 | +14.508 … +15.069 |
| `none` (all 2,434 cards contracted) | +0.000 | +0.004 | +0.000 |
| `no:legpins` | +27.394 … +27.851 | +34.213 … +34.839 | +23.848 … +24.766 |
| `no:R1_links` | +107.358 … +109.497 | +114.601 … +118.632 | +103.319 … +108.433 |
| `no:R2_links` | −86.455 … −84.967 | −108.849 … −106.939 | −69.389 … −68.161 |
| `no:rails` | +16.824 … +17.134 | +20.932 … +21.412 | +14.575 … +15.143 |
| `no:rest` | +16.791 … +17.089 | +20.890 … +21.351 | +14.553 … +15.113 |
| `only:legpins` | −11.793 … −11.551 | −14.760 … −14.452 | −9.830 … −9.581 |
| `only:R1_links` | −78.094 … −76.711 | −98.216 … −96.444 | −62.781 … −61.631 |
| `only:R2_links` | +122.550 … +125.070 | +127.007 … +130.982 | +122.354 … +127.584 |

**Same-temperature attribution (tt).** The [sampled bench record](records/20261227-233621-3ac6dc4a/)
contains all 16 VREF readings per circuit and supply. For all three supplies,
the full extraction peaks at −18 °C and reaches its minimum at 125 °C. Each
entry below subtracts the indicated circuit from the full extraction at the
**same sample**, in mV. The 27 °C column uses the bench's interpolated
`vref_27` between 26 and 37 °C.

| supply | full minus | −40 °C | −18 °C (full peak) | 27 °C | 125 °C (full minimum) |
|---|---|---:|---:|---:|---:|
| 2.97 V | schematic | +13.850 | +14.902 | +16.835 | +20.913 |
| | `no:R1_links` | −73.311 | −79.711 | −91.573 | −114.301 |
| | `no:R2_links` | +82.140 | +89.258 | +102.541 | +128.810 |
| | `no:legpins` | −8.581 | −9.340 | −10.756 | −13.499 |
| 3.30 V | schematic | +13.853 | +14.905 | +16.837 | +20.922 |
| | `no:R1_links` | −73.311 | −79.711 | −91.573 | −114.297 |
| | `no:R2_links` | +82.143 | +89.261 | +102.542 | +128.813 |
| | `no:legpins` | −8.580 | −9.340 | −10.756 | −13.499 |
| 3.63 V | schematic | +13.855 | +14.907 | +16.839 | +20.930 |
| | `no:R1_links` | −73.313 | −79.713 | −91.575 | −114.297 |
| | `no:R2_links` | +82.147 | +89.265 | +102.545 | +128.821 |
| | `no:legpins` | −8.581 | −9.340 | −10.756 | −13.498 |

At 3.30 V all five −40 °C samples agree with `extrema-cold.json` to the
displayed microvolt (full 1.230332 V, schematic 1.216479 V). The difference
between +14.905 mV at −18 °C and the grader's +14.688 mV comes from the
schematic reaching its own maximum at −29 °C. The R1 contraction even moves
the maximum to 125 °C, so comparing maxima gives −90.180 mV for R1 versus
−79.711 mV at the full circuit's peak. For the smaller rails / rest groups,
the 3.30 V operating points give −0.055 / −0.040 mV at −40 °C,
−0.084 / −0.053 mV at 27 °C and −0.114 / −0.069 mV at 125 °C.

**Both limits.** Row 1b is the absolute window 1.176–1.224 V; item 7 allows
|Δ| of 5 / 10 / 10 mV on `vref_27` / `vref_min` / `vref_max`. They disagree:
at tt / 3.30 V the extracted `vref_min`, 1.207473 V, passes row 1b while its
+20.922 mV delta fails item 7. Every process at 3.30 V is tabulated in
`records/20261227-230521-56fdf057/limits.md`.

**Supply coverage.** For the full extraction, the #613 record gives all
five processes at all three supplies:

| supply | `vref_27` Δ (mV) | `vref_min` Δ (mV) | `vref_max` Δ (mV) | row 1b FAIL corners: 27 / min / max (full extraction) |
|---|---:|---:|---:|---|
| 2.97 V | +16.735 … +17.034 | +20.814 … +21.259 | +14.506 … +15.065 | 5 of 5 / 0 of 5 / 5 of 5 |
| 3.30 V | +16.738 … +17.038 | +20.820 … +21.283 | +14.508 … +15.069 | 5 of 5 / 0 of 5 / 5 of 5 |
| 3.63 V | +16.740 … +17.041 | +20.824 … +21.304 | +14.509 … +15.071 | 5 of 5 / 0 of 5 / 5 of 5 |

At tt, the measured R1, R2 and leg-pin shifts each vary by at most 0.011 mV
across supply at the full circuit's peak, minimum and 27 °C. Temperature
changes the R2 shift by about 40 mV from peak to minimum. The five-process
group comparison covers 3.30 V. The [three TT benches](records/20261227-233621-3ac6dc4a/)
include the absolute voltages and signed shifts against both controls at
27 °C and at each variant's own extrema.

**Disposition: extractor convention first, then one bounded iteration.**
The residual is set by the resistor-chain interconnect. A per-unit head/contact
term that the device model may already carry is the leading hypothesis for
part of it, not a measured duplication. Before any drawn-ladder or
schematic-reference change, the resistor terminal convention in the extractor
should be settled (klayout-tools#11573: start a bound device's graph terminal
at the contacted end, or document that the body-edge convention is intended).
No VREF is predicted for moving the terminals: that needs a measurement or
calculation of which conductor and contact resistance moves. If the
convention changes, re-run `sim/pex-native/run.sh --resistance-graph
--resistance-network`, the six post-layout benches and `signoff/regenerate.sh`
and read the result. If it stands, the candidate iteration is a drawn-ladder
change, not a reference change: reducing link resistance (e.g. a second poly
contact per unit end). The scaling probes give +3.7 mV at 0.5× links, −3.7 mV
at 0.25× and −8.5 mV at 0.1×, so the target is a window rather than a floor;
what a particular drawn change achieves has to be re-extracted. Adding a
per-link term to the DR-003 chain model is deliberately not the first step: its
independent evidence would be the extractor's own numbers, and it needs a spec
decision record.

### Earlier extractions (kept for the comparison)

The [2026-12-11 extraction](records/20261211-resistance-network/extract-only.json)
used klt 0.10.0 and the pinned sky130A models on layout
`20261124-181030-d436ab4c` (GDS SHA-256 `407a2c17…`). The raw extraction bound
all 19 NFET and 54 PFET fingers to their expected 5 V wrappers. KLayout 0.30.14
and the release-tested 0.30.13 produced byte-identical extracted SPICE
(SHA-256 `98a02d19…`). Across 156 nets, klt wrote 3 reduced networks, 142
graph-derived two-terminal resistances and 11 legacy networks. `VB`, `VA` and
`VOUT` were legacy stars (`terminal_mismatch`): the eight MOS gates and two
resistor terminals attach to ten star arms on `VB`. The runner stopped before
fleet submission, which is why the 0.10.0 pin never produced a record.

A source build of tag `v0.10.1` (commit `fcfe97c4`) on KLayout 0.30.13 wrote
45 pair resistors on VB, 36 on VBQ, 136 on VA and 15 on VOUT on the same GDS
([tagged-source extraction summary](records/20261211-v0.10.1-tag/graph-summary.json));
the published wheel above reproduces that on the active layout.

## Pilot delta attribution (2026-11-07, issue #486)

Why `records/20261106-pilot/` fails every `vref_27` delta (tt / 27 °C / 3.30 V:
−27.753 mV against a 5 mV limit). Reproduce every number below with
`python3 -I sim/pex-native/attribute_delta.py all` (`legs` is pure Python;
`rtc` is one `ngspice -b`; `probe` is five sequential single-corner local
`ngspice -b` runs — no grid). The record, `delta-limits.json` and the design are
unchanged. klt 0.8.0 extraction, `extracted.spice` as committed.

**Answer.** The delta is **not** a normaliser effect and is **not** the old
2 × 229.7 Ω star. It is series parasitic resistance in the resistor legs that
shifts the divider ratio K = R2B/R1 from 7.773 to 7.377 (−5.1 %). 89 % of the
−27.8 mV is that K change; the rest is the lower branch current moving VB.

### Leg resistance (resistor-only subset: 145 `X$n … res_high_po` + 800 `R` cards)

| leg | units | device sum (Ω) | extracted incl. parasitics (Ω) | delta | internal-link parasitic (Ω) | pin-net arms (Ω) |
|---|---|---|---|---|---|---|
| `R1` (VB→VBQ) | 7 | 14026.89 | 15863.8 | +13.1 % | 612.3 | 1224.7 |
| `R2A` (VOUT→VA) | 69 | 109030.60 | 116902.3 | +7.2 % | 7276.6 | 595.1 |
| `R2B` (VOUT→VB) | 69 | 109030.60 | 117021.4 | +7.3 % | 7192.6 | 798.2 |

K = R2B/R1: device 7.7730, extracted 7.3766 (−5.10 %). The earlier post-layout
bench (900 `R` cards, klt 0.5.0) had +32 % / +29.5 % / +29.7 % and K −1.9 %.

* **Per-link parasitic.** 142 chain-internal links: min / median / max
  102.0 / 105.3 / 187.3 Ω (≈ 52.7 Ω per terminal arm). **The 2 × 229.7 Ω star is
  gone** (0 of 142 within 5 % of 459.5 Ω) (klt 0.8.0 here; the earlier figure was from klt 0.5.0 — which change removed it was not bisected).
* **What is left in R1.** Of R1's +1837 Ω, 1224.7 Ω are the star arms of the two
  *pin nets* it ends on: `RVB_t9` 1136.4 Ω (`VB__t9`) and `RVBQ_t8` 88.3 Ω
  (`VBQ__t8`) — `grep -E '^R(VB_t9|VBQ_t8) ' records/20261106-pilot/extracted.spice`.
  The same two arms on R2 are ≈ 0.7 % of a 109 kΩ leg, which is why R1 moves
  +13.1 % and R2 +7.2 %. "pin-net arms" is the part of the hub-to-hub
  resistance not explained by device values or internal links.

### Resistor value and temperature behaviour (normaliser check)

At the tt corner, `rtc` compares the schematic's `sky130_fd_pr__res_high_po`
model with the fixed `R` card that the shared translator emits for an unbound device.

| resistor (Ω) | −40 °C | 27 °C | 125 °C |
|---|---|---|---|
| model W=1 L=5 | 1955.241 | 2003.843 | 2108.601 |
| fixed 2003.841367 | 2003.843 | 2003.843 | 2003.843 |
| model W=1 L=0.5 | 535.200 | 542.120 | 557.032 |
| fixed 542.118769 | 542.120 | 542.120 | 542.120 |
| schematic R1 leg | 13686.687 | 14026.898 | 14760.213 |
| schematic R2A = R2B leg | 106510.905 | 109030.566 | 114462.182 |

**The normaliser preserves the value at 27 °C (to 2 mΩ) and does not preserve
temperature behaviour**: the rewritten card is a plain resistor with no TC, while
the model rises +5.2 % from 27 to 125 °C and falls −2.4 % to −40 °C. It cannot be
account for the ≈ 27.7 mV mean `vref_27` delta (see the paired measurements below), and the
like-for-like gap it described **is closed on the graded path since issue #614**
(2026-11-20): `run.sh` extracts with `--pdk`, the extracted side's 145 resistors
are the PDK model itself (the same numbers as the "model" rows above, re-probed
at the 0.8.0 pin on the bound card `sky130_fd_pr__res_high_po l=5 w=1`:
1955.24 / 2003.84 / 2108.60 Ω at −40 / 27 / 125 °C, tt), and the fixed-card
rewrite no longer runs for new records. What is left of the limitation, and
deliberately so: the **MOS class stays hand-translated** — the layout draws no
`hvi` marker, so klt's binding picks the thin-oxide `_01v8` pair while the
design instantiates `g5v0d10v5` (#619; the binding override and LVS flavour
gaps are klayout-tools#6965 / #6966) — and this historical `rtc` table plus
`attribute_delta.py` still describe the pre-#614 records they were measured on.

### Probe tt / 27 °C / 3.30 V (V)

Five variants of the same cell, each one local `ngspice -b` op: `schematic`
(reference), `extracted` (what the pilot grades), `extracted_model_R` (extracted
netlist, PDK-model resistors instead of fixed-R cards), `array_parasitics_only`
(parasitic `R` cards not on a resistor terminal shorted to 1 mΩ), `no_parasitics`
(all parasitic `R` cards shorted).

| node | schematic | extracted | extracted_model_R | array_parasitics_only | no_parasitics |
|---|---|---|---|---|---|
| `VREF` | 1.210747 | 1.182993 | 1.182993 | 1.181651 | 1.210638 |
| `VA` | 0.726301 | 0.723126 | 0.723126 | 0.722901 | 0.726294 |
| `VB` | 0.726473 | 0.723291 | 0.723291 | 0.723060 | 0.726454 |
| `VBQ` | 0.664171 | 0.660972 | 0.660972 | 0.660893 | 0.664165 |
| `ΔVBE = VB − VBQ` | 0.062302 | 0.062319 | 0.062319 | 0.062167 | 0.062289 |

### Attribution of the −27.754 mV

The divider gives `VREF = VB + K·ΔVBE` (checks to < 1 µV on both sides), so
`ΔVREF = ΔVB + (K_e − K_s)·ΔVBE_s + K_e·(ΔVBE_e − ΔVBE_s)`:

| share | mV |
|---|---|
| total (extracted − schematic) | −27.754 |
| K-ratio change at fixed ΔVBE | −24.694 |
| branch-current change (VB falls −3.18 mV as R1 rises) | −3.182 |
| ΔVBE change × K | +0.122 |
| **unexplained** | **0.000** (identity closes; < 1 µV) |
| normaliser (extracted − extracted_model_R) | 0.000 |
| memo: resistor-array parasitics (`array_parasitics_only` − `no_parasitics`) | −28.987 |
| memo: all other-net parasitics (`extracted` − `array_parasitics_only`) | +1.342 |
| memo: `no_parasitics` − `schematic` (device-level differences) | −0.109 |

### Disposition

Answered 2026-11-15 by the distributed-RC rerun below (issue #541): the 1136 Ω /
88 Ω pin-net arms are **not** a star-allocation artefact. Re-allocating the same
total VB/VBQ resistance as a ladder moves the tt `vref_27` delta from −27.753 mV
to −28.493 mV — nothing survives *removal* of the star allocation because there
was nothing to remove: ~103 % of the delta is still there, so it tracks the
nets' conserved **total** R, not how that R is split over terminals. Details and
limits: see the next section. No klayout-tools gap is filed (no defect is
shown); not done: changing limits or `n_r2` (out of scope).

## Distributed-RC rerun (2026-11-15, issue #541)

The experiment the pilot's Disposition named, now run: `run.sh
20261115-distributed-rc-r2 --critical-net VB --critical-net VBQ
--distributed-rc` (repeated flags — klt never splits a comma-joined value).
Same pin (klt 0.8.0), same `delta-limits.json` (both records' `inputs.json`
carry the same `delta_limits_sha256`), same GDS and reference hashes, batch
fleet, 15 corners × 2 sides, receipts committed under the record. The record
proves the ladder applied by both checks: `extraction.distributed_rc == true`,
`extraction.critical_nets == ["VB","VBQ"]`, and 7 `RVB_seg` cards whose both
nodes are `VB__t<n>` leg nets (the pilot has 0 — a silently-unmatched net name
cannot produce them). Segment sums conserve the star totals exactly: VB
5114.5 Ω (9 segments; the middle leg is the net itself, feeding `RVB_seg4
VB__t5 VB` / `RVB_seg5 VB VB__t6`), VBQ 199.5 Ω (8 segments). First attempt
`20261115-distributed-rc/` lost two schematic-side 2.97 V shards to an S3
upload failure (`lost_shard`, 10 of 75 rows errored, `pex.rc` 4); it is kept
as append-only evidence of that transient, and the r2 record is the graded one.

Reproduce the tables: `python3 -I sim/pex-native/attribute_delta.py all
--record sim/pex-native/records/20261115-distributed-rc-r2` (same budget as the
pilot's: `legs` pure Python, `rtc` one `ngspice -b`, `probe` five sequential
single-corner runs — no grid).

### Leg resistance

| leg | units | device sum (ohm) | extracted incl. parasitics (ohm) | delta | internal-link parasitic (ohm) | pin-net/other (ohm) |
|---|---|---|---|---|---|---|
| `R1` (VB->VBQ) | 7 | 14026.89 | 17479.2 | +24.6 % | 612.3 | 2840.0 |
| `R2A` (VOUT->VA) | 69 | 109030.60 | 116902.3 | +7.2 % | 7276.6 | 595.1 |
| `R2B` (VOUT->VB) | 69 | 109030.60 | 118121.8 | +8.3 % | 7192.6 | 1898.6 |

K = R2B/R1: device 7.7730, extracted 6.7579 (-13.06 %).
142 chain-internal links: 102.0 / 105.3 / 187.3 ohm (min/median/max); 0 within 5 % of the old 2 x 229.7 = 459.5 ohm star.

The leg table's `K_extracted` is a **two-terminal network** value. On this
record it is not the divider's operating point: a ladder net is shared by more
than one current path, so leg K (−13.06 %) and operating K (−5.05 %, below)
differ — under the pilot's star model the two coincided (7.3766 both ways),
which is why the pilot's identity closed and this one does not. The probe's
`schematic` column and every `rtc` number are unchanged from the pilot's section
(same schematic netlist, same zero normaliser); the extracted columns move with
the extraction, which is the result reported below. `attribute_delta.py` now
prints the operating K so the two records are comparable on that line. The
`array_parasitics_only` memo
is likewise not apples-to-apples across the two records: the ablation classifies
a card by whether either node is a resistor-array terminal, and a mid-chain
ladder segment between two non-array terminals shorts where the star arm
carried no current.

### Probe tt / 27 C / 3.30 V (V)

| node | schematic | extracted | extracted_model_R | array_parasitics_only | no_parasitics |
|---|---|---|---|---|---|
| `VREF` | 1.210747 | 1.182253 | 1.182253 | 1.181781 | 1.210673 |
| `VA` | 0.726301 | 0.723085 | 0.723085 | 0.722908 | 0.726296 |
| `VB` | 0.726473 | 0.723249 | 0.723249 | 0.723071 | 0.726460 |
| `VBQ` | 0.664171 | 0.661059 | 0.661059 | 0.661033 | 0.664167 |
| `dVBE` | 0.062302 | 0.062190 | 0.062190 | 0.062038 | 0.062293 |

K schematic (model R2B/R1 at 27 C) = 7.7730

K operating ((VREF-VB)/dVBE): schematic 7.7730, extracted 7.3807 (-5.05 %) -- the leg-network K above equals this only under the star model.

### Attribution

| share of extracted - schematic `VREF` | mV |
|---|---|
| total | -28.494 |
| K-ratio change at fixed dVBE | -63.243 |
| branch-current change (shift of VB) | -3.224 |
| dVBE change x K | -0.758 |
| unexplained (identity residual) | +38.732 |
| normaliser (extracted vs model-R, measured) | +0.000 |
| memo: resistor-array parasitics | -28.892 |
| memo: all other-net parasitics | +0.472 |
| memo: no-parasitic extracted - schematic | -0.074 |

(The −63.243 mV K-ratio share and the +38.732 mV residual are the leg-network
K artefact described above — the identity closes exactly when recomputed with
the operating K: −3.224 mV + (7.3807 − 7.7730)·62.302 mV + 7.3807·(−0.112 mV)
≈ −28.49 mV.)

### What the rerun settles

**Star allocation is not the cause.** tt / 27 °C / 3.30 V `vref_27` delta:
−27.753 mV (star, pilot) → −28.493 mV (ladder, this record, unchanged limits).
Removing the star allocation recovered nothing — the delta is 0.740 mV *worse*
under the ladder — so the failing deltas track the nets' **total** R, which the
ladder conserves, not its allocation across terminals. On the operating-K view
the two records agree: −5.10 % (star) vs −5.05 % (ladder).

Two limits on that statement:

* **Not a physicality verdict.** `--distributed-rc` conserves each net's total
  R exactly (VB 5114.5 Ω, VBQ 199.5 Ω, both models). Whether 5114.5 Ω is the
  physically right total for VB's routing is untouched by this record; the
  extractor's own netlist header calls the ladder "still an approximation
  (terminal position is a device-placement proxy, not true per-segment routing
  geometry)". Answering that needs per-segment routing geometry or
  `--resistance-graph` (refused together with `--distributed-rc` on this pin) —
  answered afterwards in `records/20261116-geometry-r/` (#573, section
  "Geometry check of the VB/VBQ totals" below); this record is unchanged.
* **Mixed-model K.** Only VB and VBQ moved to a ladder. VOUT (979.6 Ω, 6
  terminals) and VA (5206.2 Ω, 17 terminals) stay star-modelled: R2A is
  bit-identical across the two records (116902.3 Ω), while R1 (VB→VBQ ends) and
  R2B (VB end) changed. The new K is computed from a netlist whose critical
  nets are laddered and whose remaining nets are star-modelled.

No klayout-tools gap is filed: the result does not show star allocation is the
cause, so no defect is demonstrated — the pilot Disposition's "modelling
approximation" note stands, now with the allocation term measured as ≈ 0.

## Geometry check of the VB/VBQ totals (2026-11-16, issue #573)

Record `records/20261116-geometry-r/` (`geometry_resistance.py`, `geometry_probe.py`,
unit test `test_geometry_resistance.py`; input hashes in `inputs.json`, GDS sha256
`311c0f14…`, klt pin not used for the numbers). `klt pex --resistance-graph` was
**not** the route: on the 0.8.0 pin it is usable with `--extract-only` but all 156
nets report `resistance_source: legacy` (VB 5114.5357 Ω unchanged).

**Verdict: extractor approximation (disclose) — not a layout change.**

* Why 5114.5 Ω: klt charges every conductor fragment of a net **in series**.
  VB's fragments are 8 li1 straps (0.24 × 10.45 µm, ≈ 43.5 sq × 12.8 Ω ≈ 557 Ω each)
  that tie 8 pfet gates to the met1 trunk, plus 2 short resistor-head stubs.
  The gate straps carry no DC current, yet they are 4.5 kΩ of the 5.1 kΩ.
  Only VB__t8 and VB__t9 (the two `res_high_po` terminals) carry current, and the
  ladder puts seg8 = 998.987 Ω between them.
* Geometry path between those two terminals (poly head to body edge + li1 + mcon
  + met1 trunk, 2-D grid solve per fragment at 40 / 20 nm pitch; sky130A.tech
  `allpolynonres` 48.2, `allli` 12.8, `allm1` 0.125 Ω/sq, mcon 9.3 Ω/cut, poly
  licon `pc,xpc` 152 Ω/cut): **≈ 95–101 Ω without licon, ≈ 399–405 Ω with the
  two 152 Ω licon cuts**. Whether the resistor model's head term already contains
  the licon is not established, so both are reported; discretisation spread
  between the two pitches is ≈ 6 %; the licon question dominates the uncertainty.
  Branch treatment: the trunk is a tree, only the terminal-to-terminal path is
  summed; gate straps are dead branches at DC.
* VBQ: head arm + met1 to the emitter plates ≈ 50–52 Ω (≈ 202–204 Ω with the
  licon) against 199.5 Ω extracted — VBQ's total is **consistent** with
  geometry within that uncertainty (emitter-plate li1/licon spreading not modelled).
* Effect on the failing row (`geometry_probe.py 95 399`, copy of the r2 extraction,
  tt / 27 °C / 3.30 V, one `ngspice -b` per value, record untouched):

| `RVB_seg8` | `vref_27` delta vs schematic |
|---|---|
| 998.987 Ω (record) | −28.494 mV |
| 399 Ω (geometry, with licon) | −8.855 mV |
| 95 Ω (geometry, no licon) | +1.695 mV |

  So one mis-sized ladder segment explains ≈ 20–30 mV of the −28.5 mV, and the
  limit is 5 mV. Not re-graded at the time: other corners, other rows, and the
  star-modelled VA/VOUT nets. 2AMLogic/klayout-tools#5894 documented the over-count.
  Issue #613 is the re-extraction with graph-derived resistance and the signoff
  re-run; its outcome (the `-28 mV` gone, a `+17 mV` residual in its place) is in
  the graph-resistance section at the top of this file.

## PDK-bound re-run (2026-11-20, issue #614)

Record `records/20261120-pdk-bound/` used the same GDS, reference netlist and
`delta-limits.json` as the pilot. Their hashes match in the two `inputs.json`
files. The `extracted_sha256` values differ. Both runs used pinned klt 0.8.0
and the batch fleet. For the bound run, `run.sh` passed `--pdk sky130A` and
`--pdk-root` to both `klt pex` steps. Device cards therefore come out PDK-bound instead
of generic: 145 × `sky130_fd_pr__res_high_po l=.. w=..` (bulk terminal and
drawn geometry kept, model temperature behaviour live), 24 × the two fixed PNP
macros (16 small + 8 large — the same split the hand `AE` threshold made), and
73 × MOS wrappers. The parasitic network is bit-identical to the pilot's
(total R 179145.6648 Ω). The hook passed the bound resistors through, and the
record's `pex-stdout.json` carries `provenance.pdk` for the first time.

**The MOS class is the one hand translation kept** (issue step 4): the routed
GDS draws no `hvi` (75/20) geometry, so klt's flavour-keyed binding writes the
thin-oxide `_01v8` pair for all 73 MOS while the design instantiates
`g5v0d10v5`. Simulating `_01v8` as-drawn would swap the extracted side to a
different oxide flavour than the schematic side — a far larger like-for-like
artefact than the one this re-run removes. The bound MOS cards are rewritten
to `g5v0d10v5` (geometry preserved; the `nrd`/`nrs = 0.29/W` and
`sa=sb=sd=0` terms the generic path adds are kept, since the bound card
carries neither and the PDK wrapper's own `nrd/nrs` default differs from the
design's convention). Layout finding: #619; tool gaps: klayout-tools#6965
(binding has no flavour override) and #6966 (LVS collapses flavours, which is
how the missing marker passed LVS).

### Per-observable movement (pilot → bound, 15 corners)

| observable | pilot (fixed-R extracted side) | bound (model-R extracted side) | movement |
|---|---|---|---|
| `vref_27` delta | −28.196…−27.216 mV (mean −27.747) | −28.041…−27.352 mV (mean −27.745) | −0.153 to +0.155 mV across paired corners, mean +0.0011 mV |
| `vref_min` delta | −33.310…−32.065 mV (mean −32.741) | −35.308…−33.529 mV (mean −34.876) | mean −2.135 mV |
| `vref_max` delta | −23.859…−22.744 mV (mean −23.119) | −23.362…−22.283 mV (mean −22.561) | mean +0.558 mV |
| box TC, extracted side | 136.5…212.0 ppm/°C (mean 199.6) | 145.0…226.8 ppm/°C (mean 213.4) | mean +13.8 ppm/°C |

The deltas compare extracted VREF with schematic VREF for each observable.
At TT and 3.30 V the bound extracted sweep reached its maximum of 1.194683 V
at −40 °C and its minimum of 1.151732 V at 125 °C. The schematic box TC spans
85.5…158.5 ppm/°C in both records. All 45 graded deltas exceed their limits in
the bound run (`graded-deltas.json`). The ≈ −27.7 mV mean `vref_27` delta
is tracked in #573 and klayout-tools#5894. The pilot and the other
pre-#614 records are untouched; `attribute_delta.py` still reads them by
default (its `legs` parser expects the `res_high_po r=` dialect and does not
parse bound records).
