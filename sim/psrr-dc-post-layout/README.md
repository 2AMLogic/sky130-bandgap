# `psrr-dc-post-layout` — divergence finding

Post-layout (`provenance: extracted`) re-run of `sim/psrr-dc`'s power-supply
rejection ratio claim against the routed `layout/bandgap-core/`
GDS (issue #62), for issue #16. Records here are append-only and are **new**
evidence — they neither overwrite nor retire `sim/psrr-dc/`'s schematic-level
records.

This file exists because issue #16 requires any divergence from the
schematic-level result to be **documented as a finding, not reconciled
away**. In the original issue #16 record the divergence changed the pass/fail verdict at most
corners: 34 of 45 flip from PASS (schematic) to FAIL (post-layout) on the
`psrr_1k`/`psrr_band_min` DC-1 kHz band-floor measurements. It is written
alongside the record, not into it, for the same reason
`sim/quiescent-current-post-layout/README.md` exists: the record format has
no field for a cross-record investigation.

## Standing result on layout record `20261215-112700-c25182b6` (issue #315, item 4)

Record [`records/20261216-121758-ae4c8352`](records/20261216-121758-ae4c8352.md)
(supersedes `20261215-091421-17093ac6`) — measured on layout record
`20261215-112700-c25182b6`, the DR-022 eleven-device cell named by
`reports/LATEST` (GDS SHA-256 `bbc68720a98d…`, the same stream the superseded
record measured; its combined LVS report is `status: match`, and the
`mismatch_count: 5` the record carries is the drawn resistors' `R` value,
which the compare excludes in favour of their documented `L`/`W`
(klayout-tools#9923)). The parasitics
snapshot is `52318dd5…` (819 R + 158 C) at `parasitics.model_revision` 4,
extracted by `klt 0.10.6.dev83+g7c53cedc8851` after klayout-tools#9918 closed
(PR #9922). **Overall: PASS 45/45.** `psrr_band_min` 66.02–80.13 dB.

| Measurement | Post-layout range | Limit | Corners passing |
|---|---|---|---|
| `psrr_dc` (0.1 Hz edge) | 67.44 … 126.82 dB | ≥ 60 dB | 45 / 45 |
| `psrr_1k` (1 kHz edge) | 66.02 … 80.13 dB | ≥ 60 dB | 45 / 45 |
| `psrr_band_min` (DC-1 kHz interior floor, issue #127) | 66.02 … 80.13 dB | ≥ 60 dB | 45 / 45 |
| `psrr_1m` (1 MHz spot, informational) | 13.78 … 14.81 dB | none (stretch) | n/a |
| `n_ac_points` / `f_dc` / `f_1k` / `f_1m` (index guards) | all in-window | — | 45 / 45 |

The binding corner is `sf, 125 °C, 3.63 V` at 66.02 dB, 6.02 dB above DR-006's
floor; next are `sf, 125 °C, 3.30 V` (66.96 dB) and `sf, 125 °C, 2.97 V`
(67.77 dB). `psrr_1k` equals `psrr_band_min` at 44 of the 45 corners; at
`ss, 125 °C, 3.63 V` the band minimum (74.73 dB) sits 0.07 dB below the 1 kHz
edge, an interior dip the band guard catches and the edge measurement does not.

**Against the superseded record**, every corner is higher: +0.28 to +18.28 dB
(median +1.62). `ss, 27 °C, 3.30 V`, the one miss, moves 59.89 → 78.17 dB. It is
the only verdict that changes.

**Against schematic row 4d** (`sim/psrr-dc-with-injector/records/20261215-033954-f5ce18be.md`,
the same circuit with no extraction step): post-layout is higher at every
corner, by 0.38 to 5.60 dB (median 2.13). No corner differs in verdict and the
binding corner is the same one (65.64 dB schematic, 66.02 dB post-layout). The
extracted DUT therefore no longer loses rejection relative to its schematic;
what it still carries is a lower operating point, below.

**What the fixed extraction changed on this GDS.** Between the superseded
record's snapshot (`e8e827f8…`, revision 3) and this one (`52318dd5…`,
revision 4), the 819 resistors, 380 capacitors and 247 device cards are the
same cards with the same count, every net total is unchanged
(`total_resistance_ohm` 956 081.2388, `total_capacitance_ff` 2290.262409), and
135 of the 819 star-leg resistors take a new value on 10 nets (`D1`, `D2`,
`FH`, `FL`, `GDRV`, `NG`, `PN`, `VB`, `VOUT`, `$179`). The gate-poly share of a
net's resistance now stays on its gate legs: R1's head on `VB` (`VB__t9`) reads
16.28 → 1.42 kΩ and the resistor array's other `VB` terminal 9.64 → 0.84 kΩ,
while the eight gate legs on `VB` rise to 3.2–10.7 kΩ.

**The extracted DUT now regulates near its intended point, and still below it.**
`vref_nom` at 3.30 V, from `sim/line-regulation-post-layout/records/20261216-122107-ae4c8352.md`
and its bare-core schematic baseline `sim/line-regulation/records/20261112-071544-f9871d93.md`:

| corner | post-layout `vref_nom` | schematic | difference |
| --- | ---: | ---: | ---: |
| tt, −40 °C, 3.30 V | 1.18551 V | 1.2165 V | −2.55 % |
| tt, 27 °C, 3.30 V | 1.17100 V | 1.2103 V | −3.25 % |
| ss, 27 °C, 3.30 V | 1.17098 V | 1.2107 V | −3.28 % |
| ss, 125 °C, 3.30 V | 1.13633 V | 1.1867 V | −4.24 % |
| ff, 125 °C, 3.30 V | 1.13721 V | 1.1862 V | −4.13 % |
| sf, 125 °C, 3.30 V | 1.14002 V | 1.1891 V | −4.12 % |

Across the 15 corners the deficit is 2.52–4.24 %, smallest at −40 °C and
largest at 125 °C. That is where the earlier "non-gate arms scaled to their
net's metal share" probe (next section) landed: within 1.5 mV at its four
probed corners and 1.0 dB on `psrr_dc` at `ss, 27 °C` (87.21 dB probed, 86.18 dB
recorded). The residual is the metal routing resistance the star model still
places in series with the drawn resistors, not a collapsed DUT.

## Previous standing result on the eleven-device layout record (issue #315): extraction superseded

Record [`records/20261215-091421-17093ac6`](records/20261215-091421-17093ac6.md)
(supersedes `20261124-181909-d436ab4c`) — measured on layout record
`20261215-084825-6bf2f3db`, the DR-022 eleven-device cell inside DR-007's
budget, the first post-layout record on the `mpc2_vs_flag` injector
(PDK-bound parasitics snapshot `e8e827f8…`, 819 R + 158 C). **Overall: FAIL
44/45.** `psrr_band_min` 59.89–75.41 dB. The one failing corner is
`ss, 27 °C, 3.30 V`, where `psrr_dc` reads 59.89 dB, 0.11 dB under the floor
and 10 dB below the same corner's 1 kHz value. Against the six-device
layout record (18/45, 22.15 dB worst) the injector's collapse is gone: 44
corners clear 60 dB and the 1 kHz column sits −5.5…+1.1 dB from the
schematic's row 4d.

**DR-006 post-layout qualification remains open because the extracted DUT
operates below the schematic reference voltage.** At tt/27 °C/3.30 V the extracted netlist gives
`vref` 0.966 V where the schematic gives 1.210 V, and draws 15.0 µA where
the schematic draws 29.4 µA. Layout `20261124-181030-d436ab4c` also showed
a low output after its VDD route was repaired. The earlier layout
`20261121-082021-3f43042b` had a split VDD route and its output followed the supply.

The table gives local ngspice-47 probes at **3.30 V** with the pinned sky130A
models, the bench options and `sim/spiceinit`. The voltage columns are five
sampled operating points. The 45-corner fleet record grades the PSRR sweep.

| netlist | tt/−40 °C `vref` | tt/27 °C | ss/27 °C | ss/125 °C | ff/125 °C | `psrr_dc` at ss/27 °C |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| as extracted | 1.023482 V | 0.966084 V | 0.965400 V | 0.872546 V | 0.875537 V | 59.89 dB |
| all 819 star arms ideally shorted | 1.216479 V | 1.210337 V | 1.210711 V | 1.186760 V | 1.186570 V | 89.24 dB |
| non-gate arms scaled to their net's metal share | 1.183970 V | 1.169529 V | 1.169512 V | 1.135001 V | 1.135810 V | 87.21 dB |
| schematic (row 4d) | 1.216479 V | 1.210337 V | 1.210711 V | 1.186756 V | 1.186566 V | 89.24 dB |

For the ideal-short probe, start with the bench's `20261215-091421-17093ac6.spice`
netlist snapshot. Replace each star-arm terminal node with its hub node and
remove the 819 corresponding resistor cards. Keep the drawn resistor devices,
substrate tie and capacitances. The resulting `vref` agrees with row 4d's
`20261215-004930-7aa95ae9.spice` snapshot to within 4 µV at the five sampled
points. For the metal-share probe, scale each non-gate arm resistance by the
fraction of its hub's reported resistance in metal layers and keep gate arms
at their extracted values.

`klt extract --parasitics` reports one
series resistance per net and distributes it as a star over the net's
terminals, and on this layout that resistance is gate poly:
`parasitics.nets[]` reads poly 50.7 kΩ of 55.5 kΩ on `VB`, 102.0 of
110.2 kΩ on `D1`, 204.0 of 209.8 kΩ on `PN`. Each gate stripe is a dead-end
conductor at DC, but the star partitions the full total over every
terminal: the R1 head on `VB` gets a 16.3 kΩ arm in series with a 14.0 kΩ
resistor, and the trim-ladder head 9.6 kΩ. K = R2/R1 follows `vref` down.
The same `klt` build (0.10.6.dev2) on the thin-oxide record
`20260923-070209-dbd57a9` reports poly 0.43 kΩ on `VB` and 1.14 kΩ on that head.
Filed as klayout-tools#9918; the graph-based extraction that would replace
the star is #613's, and `--resistance-graph` did not finish within 900 s on
this cell.

Qualifying the eleven-device layout requires an extraction that recovers
the intended operating point and a fresh PSRR matrix on that extraction.
Schematic row 4d supplies the current DR-006 pass for this circuit.

## Previous standing result: the thick-oxide layout record (issue #621, superseded)

Record [`records/20261124-153804-39a20d81`](records/20261124-153804-39a20d81.md)
(supersedes `20261115-185945-d4ae166e`) — measured on layout record
`20261121-082021-3f43042b` (#620's thick-oxide GDS, store-backed, resolved through
its artifact manifest; PDK-bound parasitics snapshot shared with the other six
benches, pex spice sha256 `b4e37d42…`). **Overall: FAIL 45/45.** `psrr_dc`
−3.56 to +0.27 dB and `psrr_1m` 0.30–3.71 dB: with the output riding the
supply there is no rejection left to measure.

The dominant cause is the record's incomplete VDD routing, not the oxide
geometry: its `bus-summary.json` states `VDD` has 2 drawn components (the
inter-block table marks VDD `routed: NO`), and the extraction strands
`amp_pmirr` n-well/gate fingers and 11/16 `amp_cc` VDD-spine fingers on
floating islands, so the error amplifier cannot regulate — `vref` rides
`VDD − 0.24…0.3 V` at every corner. A DC repair probe (islands tied to VDD)
moves `vref_27` 3.06 → 1.00 V at tt/27 °C/3.30 V, confirming causality. The
layout-side fix is tracked in #669; the flavour gate on this snapshot is
clean (19 nfet + 54 pfet `g5v0d10v5` wrappers).

## What the record says

Record `20260812-011520-5df01bf` — full 45-point PVT matrix, **no** collapsed
axis, `Overall: FAIL`.

| Measurement | Post-layout (extracted) range | Limit | Corners passing |
|---|---|---|---|
| `psrr_dc` (0.1 Hz edge) | 78.66 … 136.48 dB | ≥ 60 dB | 45 / 45 |
| `psrr_1k` (1 kHz edge) | 58.27 … 62.55 dB | ≥ 60 dB | 11 / 45 |
| `psrr_band_min` (DC-1 kHz interior floor, issue #127) | 58.27 … 62.55 dB | ≥ 60 dB | 11 / 45 |
| `psrr_1m` (1 MHz spot, informational) | 7.85 … 9.13 dB | none (stretch, out of scope wave 1) | n/a |
| `n_ac_points` / `f_dc` / `f_1k` / `f_1m` (index guards) | all in-window | — | 45 / 45 |

On this circuit `psrr_1k == psrr_band_min` at every one of the 45 corners
(the band floor sits at the 1 kHz edge, same monotonic-rolloff pattern the
schematic-level bench's own notes document), so the two measurements track
identically here — the extraction has not introduced an interior dip that
the two-edge check would have missed.

Every index guard, the `n_ac_points` guard, and the 45-point matrix all
resolved cleanly (no ngspice failures, no timeouts) — the FAIL verdict is a
real measured degradation, not a harness/translation failure. The
corner-sensitivity spread check (`psrr_dc` must move ≥ 0.5 dB across the
matrix; observed spread 57.8 dB) also passes, ruling out a dead/uncorner'd
run.

## The divergence

Closest schematic-level reference: `sim/psrr-dc/records/20260811-230151-84ef136`
(same bench, same manifest, same measurement expressions; `design/bandgap_core.sch`
at the current chained-array sizing).

| | schematic `psrr_band_min` range | post-layout `psrr_band_min` range |
|---|---|---|
| min .. max across 45 corners | 62.65 … 66.73 dB | 58.27 … 62.55 dB |

The schematic-level record already had thin margin above the 60 dB floor
(2.65 … 6.73 dB) — DR-006/issue #127's own notes call this out as the
motivation for the band-interior guard in the first place. Post-layout
shifts the whole distribution down by enough to cross the floor at most
corners.

Per-corner delta (`psrr_band_min` post-layout minus schematic, same 45
corner IDs in both records — same-corner comparison, not just same range):

| | value |
|---|---|
| min delta | −4.65 dB (`ss_-40c_3.63v`) |
| max delta | −3.43 dB (`ff_125c_3.63v`) |
| mean delta | **−4.05 dB** |
| population stdev of delta | **0.36 dB** |

That is a strikingly *tight* distribution — the shift is close to a constant
number of dB regardless of process corner, temperature, or supply. Contrast
with `psrr_dc` (the 0.1 Hz edge): its per-corner delta ranges from −25.0 dB
to **+48.5 dB**, because the DC point sits on the steep, highly
corner-sensitive part of the loop-gain-dominated low-frequency response
(the schematic-level record itself already shows `psrr_dc` swinging
80.98 … 136.48 dB corner to corner) — a poor place to look for a stable
signature. `psrr_band_min` (near 1 kHz) is much more diagnostic precisely
*because* it is stable: a near-constant dB offset across every PVT axis is
the signature of a fixed linear network added in the signal path (a
corner-independent R/C), not of a corner-dependent device effect (e.g. a
gain or transconductance shift, which would track process/temperature the
way `psrr_dc` does).

## Attributed cause: extracted VDD/VSS-path parasitics sit directly in the measured transfer function

This is the mechanistic difference from `sim/quiescent-current-post-layout/`'s
finding (R1 growing 55%, a *second-order* effect on the DC bias point that
Iq happens to be sensitive to via `1/R1`): PSRR's own measurement **is** the
small-signal supply-to-VREF transfer function, `-db(v(vref))` under a 1 V AC
excitation directly on the supply. Any parasitic impedance the extraction
adds between the supply pins and the circuitry that sets the rejection
(the PTAT/CTAT core and the error-amplifier's own supply-referenced nodes)
is therefore *in series with the signal path this bench characterizes*, not
a bias-point side effect — consistent with this bench's own claim tail
calling that out as the reason to expect PSRR to be the spec line most
exposed to extraction among the three post-layout benches run so far.

The shared `klt extract --parasitics` snapshot for this layout record
(`sim/output-voltage-tc-post-layout/parasitics-snapshot/20260811-221633-a0ee5e7/`,
reused unchanged by this bench — see `links`/`layout_provenance` in the
record's `.json` twin) reports **813 R + 151 C elements, 264.3 kΩ / 1.55 pF
aggregate** across the whole extracted netlist, star-connected per net
exactly as `sim/quiescent-current-post-layout/README.md` describes for the
same snapshot. A constant ~4 dB rejection loss at 1 kHz is consistent in
order of magnitude with an added real pole from that network sitting in the
supply-referenced bias path (a ~4 dB loss at a fixed frequency is what a
roughly-doubling of an existing pole's corner frequency looks like on a
single-pole rolloff, and the schematic-level PSRR curve's own ~9 dB/decade
observed slope between the 0.1 Hz and 1 kHz measurement points is close to
single-pole behavior) — but this record does not isolate *which* specific
net's R or C in the 813/151-element network is the dominant contributor, the
same kind of open item `sim/quiescent-current-post-layout/README.md` flagged
for its own R1-attribution (there, nodal analysis of the two relevant
resistor legs was tractable because Iq depends on two specific nets; PSRR's
small-signal transfer function depends on the whole network's loading of the
amplifier's loop, which is not reducible to two legs by inspection). Left as
an open item below rather than asserted past what this record supports.

## The spec line itself is not settled either way

DR-005 (amended by DR-006) ratifies the PSRR target at `> 60 dB` DC-1 kHz.
This post-layout record shows the routed layout, as currently drawn, **fails**
that target at 34 of 45 PVT corners by a small margin (worst corner
58.27 dB, 1.73 dB below the floor). This is a genuine finding about the
current routing, not an artifact to explain away — CLAUDE.md's own
instruction is that agents do not relax a ratified spec to make results
pass. Whether the fix is a routing change (shorter/wider VDD/VSS legs to the
amplifier, keeping this bench's exposed nets lower-impedance) or a
design-level rejection margin increase is a follow-up call, not this
record's.

## Follow-up: the routing-fix path is closed (issue #140)

Issue #140 picked up the "Whether the fix is a routing change... or a
design-level rejection margin increase" question this record left open and
ran the sensitivity sweep the "Known gaps" item below called for (against a
real corner deck extracted from this record, perturbed directly in
ngspice — no layout regeneration needed to test the hypothesis). Two
findings that sharpen the mechanism above:

1. **The dominant parasitic resistance is on the amplifier's own internal
   nodes** (`GDRV`/`PN`/`TAIL`/`VA`/`VB`/`VBQ`/`D1`/`D2`'s own routing, plus
   ~200 anonymous internal nets), **not the VDD/VSS supply rails** this
   record's mechanism section hypothesized. Scaling only the 11 named
   top-level pins' star-R resistors by 10x (an extreme, non-physical
   reduction) moved `tt_27c_3.30v`'s `psrr_band_min` by only +0.07 dB;
   scaling the internal-node resistors by the same 10x moved it by
   +2.03 dB.
2. **A routing-width fix does not close the gap even at the actually-tested
   DRC-clean layout.** Raising `gen_bandgap_routed.py`'s `ROUTE_WIDTH_UM`
   0.5 → 0.65 µm (+30%, verified DRC-clean and LVS-match, no bbox area
   change) — replayed as a 0.769x scale on this record's own extracted
   star-R network — still leaves the worst corner (`sf_-40c_2.97v`,
   58.27 dB baseline) 1.23 dB short of the 60 dB floor, and even an
   unrealistic >3x width increase (0.3x scale) falls 0.14 dB short there.
   The unphysical zero-resistance limit only asymptotes to ~60.3–60.5 dB at
   that corner — a ceiling too thin to trust across the corner axes this
   45-point matrix doesn't cover (mismatch, `ll`/`hh`).

Full sensitivity data, the harness-fragility side finding (raising
`ROUTE_WIDTH_UM` also changes `klt extract --parasitics`'s pin-promotion
behavior on `vsubs`, breaking `post_layout_common.py`'s fixed 11-pin
`core_port_order` assumption), and the two disposition options this leaves
(amend DR-006's floor, or fund a schematic-level amplifier PSRR margin
increase) are in
[`spec/decision-records/DR-008-psrr-post-layout-margin-proposal.md`](../../spec/decision-records/DR-008-psrr-post-layout-margin-proposal.md)
(**proposed**, not ratified — issue #140 is routed to the operator to pick
a disposition, not resolved by this finding alone).

No new record is appended to `sim/psrr-dc-post-layout/records/` by this
follow-up: no design or layout change was kept (the `ROUTE_WIDTH_UM` change
above was evaluated and reverted, not committed), so a re-run would
reproduce this same FAIL record's numbers, not new evidence. This record
(`20260812-011520-5df01bf`) remains the current, valid measurement of the
layout as drawn.

### Second follow-up (2026-08-14): the harness-fragility gap above is closed, and the routing-fix path is confirmed on real-pipeline evidence

Per the operator's ruling on issue #140 to re-attempt the routing fix with
a guardrail against touching the spec if it still falls short, DR-008
gained an addendum: the `ROUTE_WIDTH_UM` 0.65 µm layout above was
regenerated and run through the REAL end-to-end post-layout harness (not
just the resistor-scaling proxy) for the first time. `sim/bin/post_layout_common.py`'s
fixed 11-pin `core_port_order` assumption named above is now fixed
generically (`parse_subckt_ports()` reads the actual `.SUBCKT` header a
given run's own extraction declares, no-op-verified against the current
11-pin layout across all seven `sim/*-post-layout/` benches) -- but doing
so exposed a second, independent problem: the widened layout's real
extracted network fails ngspice's DC operating-point solver at every one
of the 45 corners (`singular matrix`, gmin/source stepping all fail), so
no converged, trustworthy `psrr_band_min` number came out of it either way.
Combined with the resistor-scaling proxy's own ceiling (short of the floor
even at the unphysical zero-resistance limit), the routing-fix path is
closed on two independent grounds now, not one. Still no new
`sim/psrr-dc-post-layout/records/` entry: a non-converged run has no
trustworthy measurement to append. See DR-008's addendum for the full
mechanism and evidence.

### Resolution (2026-08-14, issue #170): DR-008 Option B closes the divergence — 45/45 PASS

The operator's Option B ruling on DR-008 (schematic-level amplifier PSRR
margin increase, DR-006's floor unchanged) is implemented by issue #170:
`design/error_amp.sch`'s `amp_m_in` halved 16 → 8 (see that schematic's own
header for the circuit-level rationale — the input pair's own capacitive
loading of the D1/D2 diode-load nodes, not the mirror devices, turned out
to be the dominant contributor to the sensitivity Finding 1 above
localized to the amplifier's internal nodes).

New layout record `layout/bandgap-core/reports/20260815-034022-001d1b7`
(re-routed and re-extracted at the new sizing, DRC clean, **LVS clean**,
within the area budget) and new post-layout record
`sim/psrr-dc-post-layout/records/20260815-034139-001d1b7`: **45/45 PASS**,
`psrr_band_min` 72.31–93.74 dB, worst corner `sf_125c_2.97v` at 72.31 dB —
12.31 dB above the 60 dB floor. The FAIL record this README documents
(`20260812-011520-5df01bf`) is **not edited or retired** per `sim/README.md`'s
append-only rule — it remains the accurate measurement of the pre-#170
design, and the divergence it found is now closed by a design change, not
reconciled away.

Notably the post-layout shift on the new design is *positive* (mean
+3.10 dB across the 45-corner matrix, vs. this same design's own
schematic-level `sim/psrr-dc/records/20260815-020301-001d1b7`) rather than
the −4.05 ± 0.36 dB this README's own analysis measured on the pre-#170
design — consistent with, not contrary to, the "Attributed cause" section
above: a smaller input pair carries less of its own routing/parasitic
loading at the sensitive internal nodes, so the post-layout cost this
README root-caused shrinks along with the device that was carrying it.

Full ratification evidence, the offset-budget cost this change is traded
against, and the regression accounting across every other bench:
[`spec/decision-records/DR-008-psrr-post-layout-margin-proposal.md`](../../spec/decision-records/DR-008-psrr-post-layout-margin-proposal.md)'s
"Ratification (2026-08-14)" section.

## Update (2026-09-10, issue #279): re-run against the post-#193 chained-array design — the shift direction changed again

Issue #279 re-ran this bench (and its schematic-level sibling) against the
current design after issue #193 changed `design/bandgap_core.sch`'s resistor
network (chained-array model, `n_r2` 50 → 51). New records:
`sim/psrr-dc/records/20260909-232410-e8e2e46.md` (schematic, supersedes
`20260815-020301-001d1b7`) and
`sim/psrr-dc-post-layout/records/20260909-232410-e8e2e46.md` (post-layout,
supersedes `20260815-034139-001d1b7`), both against the routed layout report
`layout/bandgap-core/reports/20260817-020222-13476b7/`.

Both records are `Overall: PASS 45/45`, comfortably clear of the ratified
`> 60 dB` DC–1 kHz floor: schematic `psrr_band_min` 67.34–75.18 dB, post-layout
66.30–75.54 dB (binding corner `sf, −40 °C, 2.97 V` in both). The spec verdict
does not change and margin remains ample.

**The extraction-driven shift itself flipped again.** The "Resolution
(2026-08-14, issue #170)" section above measured a **+3.10 dB** mean positive
shift (post-layout better than schematic) on the design current at that time
(post-#170 amplifier resize, pre-#193 resistor-array resize). Recomputing the
same per-corner delta on this cycle's paired records gives a **mean of
−0.50 dB** (std dev 0.37 dB, range −1.04 to +0.52 dB across the 45 corners) —
i.e. a small, near-neutral shift, slightly negative on average rather than the
previously-documented positive one. Neither shift threatens the floor (this
cycle's worst-case margin is 6.30 dB above 60 dB), so this is a *magnitude and
sign* finding, not a spec-conformance one. Consistent with this README's own
"Attributed cause" section: the resistor-array resize changes the same
extracted parasitic network (R1/R2A/R2B chain topology) that section already
identifies as the dominant contributor, so a further design change to that
network changing the shift's sign again is unsurprising rather than a new
mechanism.

Per this repo's append-only convention, the "Resolution" and prior sections
above are left exactly as written — this is a dated addendum, not a rewrite.

## Known gaps (not closed by this record)

- The mechanism above is a scale/order-of-magnitude argument from the
  network's aggregate R/C totals and the single-pole shape of the existing
  schematic-level curve, not a per-net attribution the way
  `sim/quiescent-current-post-layout/README.md` achieved for R1 (that
  analysis had two specific legs to inspect; this one would need either a
  sensitivity sweep of the extracted network's dominant nets or a
  reduced-order model of the amplifier's loop with the extracted parasitics
  folded in — a nontrivial follow-up, **narrowed but not fully closed** by
  the "Follow-up" section above: the dominant resistance is now localized
  to the internal-node class, but the specific worst-offender net(s), and
  the capacitive network's own role — reducing star-C by 10x measurably
  *worsened* `psrr_band_min` in a spot check, the opposite of a simple
  single-pole story — remain open; see DR-008's "Known gaps" for the exact
  numbers).
- No mid-band frequency points beyond the 8 measurement expressions
  (`psrr_dc`/`f_dc`/`psrr_1k`/`f_1k`/`psrr_band_min`/`psrr_1m`/`f_1m`/
  `n_ac_points`) are recorded per corner — the full 71-point AC sweep is not
  itself saved to the corner logs (only the deck and these evaluated
  scalars, following `sim/psrr-dc/`'s own manifest), so a shape comparison
  of the whole rolloff (not just the two edges) between the two records
  would need a re-run with `write`/vector dump added to the deck.

## Experiment description and record history

Moved verbatim from the "Experiments that do not go through the corner runner" table in `sim/README.md` (issue #339). The newest entry under `records/` is authoritative for the current verdict; the text below was written when the cited records were current.

**Post-layout (`provenance: extracted`) re-run of `sim/psrr-dc`'s PSRR claim (issue #16)**, same extracted-layout DUT body as the two rows above, wrapping `sim/psrr-dc/testbench/tb_vref_psrr.sch` unmodified. Runs the FULL 45-point matrix (the AC sweep lives entirely inside the deck, so no PVT axis is collapsed). Its `README.md` carries the divergence finding required by issue #16 — post-layout `psrr_band_min`/`psrr_1k` (the DC-1 kHz band floor, issue #127) drops by a tight, near-constant 4.05 dB ± 0.36 dB across every one of the 45 corners regardless of process/temperature/supply, flipping 34/45 corners from PASS to FAIL against the ratified > 60 dB floor (schematic-level margin was already thin, 62.65-66.73 dB). Attributed to the extracted VDD/VSS-path parasitics sitting directly in the small-signal supply-to-VREF transfer function this bench measures — unlike Iq, where the same parasitic network is only a second-order bias-point effect — though the finding does not isolate which specific net's R or C in the shared 813 R + 151 C snapshot dominates
