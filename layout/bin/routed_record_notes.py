"""layout/bin/routed_record_notes.py -- the static prose `routed_record.py`
interpolates verbatim into `record.md` (issue #833).

Pure string constants, no imports: a leaf of the routed flow's import graph,
so `routed_record.py` can shrink to the code that renders the record. Nothing
here is computed; edit the wording here and the next run's record carries it.
"""

# The notes below moved here verbatim from gen_bandgap_routed.py by issue
# #781: none of them had a code use there, `render_record()` being their only
# reader. Their own section header is kept as it was.
# ---------------------------------------------------------------------------
# Friction notes (upstream tool gaps this script works around or is limited
# by). Each is filed at 2AMLogic/klayout-tools per CLAUDE.md's protocol as a
# generic tool-gap description; the design-specific consequence lives here,
# in layout/generator-notes.md (the notes the record cites by anchor rather
# than interpolating) and in layout/matching-plan.md, never in that tracker.
# ---------------------------------------------------------------------------
#: Historical note, kept for context: through issue #62's thirteenth
#: increment, sky130's curated extraction deck had no NMOS-body or
#: resistor-bulk layer to derive from drawn geometry -- `extract.py`
#: registered an *empty* `nfet_body` region, wired it into every nfet's `W`
#: terminal, every `bulk_to_substrate` resistor's `W` terminal and every
#: bipolar's collector, and then `connect_global`'d it to the deck's
#: synthesized `vsubs` net, which no drawn shape could ever join. The
#: correspondence to the schematic's real `VSS` had to be declared via
#: `hints.same_nets` instead.
#:
#: 2AMLogic/klayout-tools#490 (merged via #495, picked up in issue #62's
#: fourteenth increment) resolves the body/bulk/collector terminal to a real
#: drawn `tap.drawing` ring outside `nwell` when one is present and
#: contacted -- and this layout already draws exactly that shape (both NMOS
#: groups' substrate guard-ring taps and both PNP base ties, wired to `VSS`
#: by this flow). Once any such tap is drawn anywhere in the design, sky130's
#: single shared `deck.substrate_net` global identity resolves to that real
#: net everywhere it is used, not just at the tap itself -- confirmed by
#: reading the extracted netlist back: every nfet's `b` terminal and every
#: `res_high_po`'s `w` terminal now read `VSS`, not `vsubs`. There is no
#: longer a `vsubs` net in this layout's extracted netlist at all, so
#: `SUBSTRATE_SAME_NETS` is empty -- declaring a correspondence for a net
#: that no longer exists is not a no-op, it is a hard `klt lvs` error
#: (`hints.same_nets: layout net 'vsubs' not found`), which is exactly what
#: shipping the klt pin bump without this change produced.
SUBSTRATE_NET_NOTE = (
    "Through issue #62's thirteenth increment, sky130's curated extraction "
    "deck had no NMOS-body or resistor-bulk layer to derive from drawn "
    "geometry and tied every such terminal to a synthesized, undrawable "
    "`vsubs` global (2AMLogic/klayout-tools#490). Resolved via #495 "
    "(picked up this flow's fourteenth increment): a real drawn substrate "
    "tap -- which this layout already draws, wired to `VSS` -- now resolves "
    "the whole design's substrate identity to the real `VSS` net directly. "
    "Verified by reading the extracted netlist: every nfet body and every "
    "`res_high_po` bulk terminal reads `VSS`, not `vsubs`."
)
DUMMY_DEVICE_NOTE = (
    "Through issue #62's thirteenth increment: 2AMLogic/klayout-tools#462 "
    "(merged via #471) extended `klt extract`'s dummy-device suppression "
    "from MOS gates to resistors and bipolars, which was only the "
    "extractor half of the gap. The other half was open on sky130: the "
    "suppression keyed off `ExtractionDeck.dummy`, and the sky130 curated "
    "deck declared no `dummy` layer at all, no `klt gen` generator drew "
    "one, and `klt extract` exposed no override -- so there was no layer "
    "for a layout to mark its dummies with, and every matched array's "
    "dummy edge units extracted as ordinary devices with no schematic "
    "counterpart. Resolved via 2AMLogic/klayout-tools#491 (merged via #494, "
    "picked up in this flow's fourteenth increment): sky130's curated deck "
    "now declares a `dummy` marker layer, and `mos_array`/`res_array`/ "
    "`bjt_array` draw it over each array's own `dummy_cells` footprint, so "
    "`klt extract` correctly drops them. Verified: `extract.json`'s "
    "`dummy_devices_dropped` is non-zero and `pnp`/`res_high_po` device "
    "counts dropped accordingly, with no change to the drawn GDS geometry "
    "-- a dummy unit has no schematic counterpart by construction (it "
    "exists only for layout-matching symmetry), so this is a strictly "
    "*more* correct comparison, not a number chased by hiding matching "
    "geometry."
)
#: Why no resistor could be paired by `klt lvs` at all, whatever the routing
#: did -- found while isolating issue #72's 0/0 correspondence regression and
#: filed as 2AMLogic/klayout-tools#504 (closed via #505) and, for the generic
#: reconciliation #505 deferred, as #506 (closed as COMPLETED -- see below).
#: **Fixed** on this flow's own side in issue #62's sixteenth increment --
#: kept as a historical note plus the fix.
RES_BULK_ARITY_NOTE = (
    "The sky130 deck marks `res_high_po` `bulk_to_substrate`, so `klt "
    "extract` writes a **three-node** R card "
    "(`R<name> <a> <b> <bulk> <value> <model>`), which KLayout's SPICE "
    "reader turns into `DeviceClassResistorWithBulk` (terminals A/B/W). "
    "Through issue #62's fifteenth increment, `reference.spice` carried "
    "only a **two-node** R card (`R<name> <a> <b> <value> <model>`), which "
    "the same reader turns into the incompatible `DeviceClassResistor` "
    "(terminals A/B) -- same model name on both sides, different terminal "
    "count, so `NetlistComparer` could not pair them regardless of value. "
    "2AMLogic/klayout-tools#505 (merged) added a dedicated "
    "`device.class_arity` mismatch category for exactly this shape, "
    "diagnostic only -- it does not itself make the two classes match, and "
    "the generic reconciliation #504 proposed (a request-side hint "
    "normalizing the reference class's implicit bulk terminal, or the "
    "symmetric layout-side drop) was left unimplemented, filed by the "
    "fifteenth increment as 2AMLogic/klayout-tools#506, since closed as "
    "COMPLETED (`reference.device_bulk` now exists upstream). "
    "**Fixed in the sixteenth increment, without needing #506**: "
    "`reference.spice`'s `R2A`/`R2B`/"
    "`R1` cards now carry the bulk node too (`VSS`), because "
    "design/bandgap_core.sch's own schematic wires it there on every one of "
    "them (`r2ab`/`r2bb`/`r1b` lab_pins) and the checked-in xschem netlist "
    "`reference.spice` already cites as its source states it directly "
    "(`XR2A VA VOUT VSS sky130_fd_pr__res_high_po ...`) -- this was a "
    "transcription gap in `reference.spice`, not an invented connection, so "
    "fixing it is not the reference-edit-to-accommodate-the-layout this "
    "flow refuses elsewhere. That distinction is the whole reason #506 was "
    "not needed here and is still a valid ask elsewhere: #506 asks `klt` to "
    "reconcile the arity when the reference genuinely does *not* wire the "
    "bulk net and so cannot state it; this reference always could, and the "
    "fifteenth increment's premise that a reference edit was the only other "
    "option and one this flow refuses was wrong for this device only. "
    "Verified directly with "
    "`klayout.db.NetlistSpiceReader`: `reference.spice` now registers "
    "`RES_HIGH_PO` as `DeviceClassResistorWithBulk`, the same class the "
    "layout side registers. Confirmed to change nothing else: rerunning "
    "the full flow after the fix reproduces byte-identical "
    "`mismatch_count`, `category_counts`, and the identical "
    "`device.unmatched` entry list -- the arity mismatch was real and is "
    "now retired, but was never the operative blocker for these three "
    "devices; layout/generator-notes.md#res-trim-topology-note's "
    "structural gap is. See "
    "layout/matching-plan.md Section 7n."
)
#: Fixed in issue #62's twenty-first increment: the same transcription-gap shape
#: RES_BULK_ARITY_NOTE closed for the resistor bulk terminal, applied to the
#: PNP pair's emitter geometry.
PNP_EMITTER_GEOMETRY_NOTE = (
    "`klt lvs`'s SPICE reader recognises `AE`/`PE`/`AB`/`PB`/`AC`/`PC`/`NE` "
    "on a `Q` card (KLayout's `DeviceClassBJT3Transistor` parameter set) but "
    "has no notion of a `M`/`mult` field for that class at all -- unlike "
    "`DeviceClassMOS3Transistor`, where a bare `m=` folds directly into `W` "
    "at read time (confirmed directly with `klayout.db.NetlistSpiceReader`), "
    "a Q-card's `m=8` is silently dropped and every unstated parameter "
    "defaults to its class default (`AE`/`PE`/`AB`/`PB`/`AC`/`PC` = 0, "
    "`NE` = 1). That is exactly the shape `klt lvs` reported before this fix: "
    "`ne` 8 (layout) vs 1 (reference), plus zero-valued `ae`/`pe`/`ab`/`pb`/"
    "`ac`/`pc`. `AE`/`PE` are knowable independent of this repo's own layout "
    "generator: the instantiated model name IS the vendor's geometry "
    "declaration. `sky130_fd_pr__pnp_05v5_W0p68L0p68`/`_W3p40L3p40` are "
    "SkyWater's own fixed, non-parametric macro cells -- "
    "`sky130_fd_pr/pnp_05v5.sym`'s netlist format is "
    "`... sky130_fd_pr__@model m=@m`, with no W/L/area argument at all, and "
    "the corresponding `.subckt`s in "
    "libs.ref/sky130_fd_pr/spice/sky130_fd_pr__pnp_05v5_W*.model.spice take "
    "only `Collector Base Emitter` plus a `mult` param; every geometry-"
    "dependent SPICE parameter (`is`/`bf`/...) is baked into that specific "
    "model's own cards. The vendor's own naming convention states the "
    "emitter's W and L directly, so the standard SPICE rectangular-junction "
    "formulae give `AE = W*L`, `PE = 2*(W+L)` per unit, and the schematic's "
    "own `m='n_pnp_ctat'`/`m='n_pnp_ptat'` (= 8, design/bandgap_core.sch "
    "lines 186-187) states the parallel count, which `klt lvs`'s "
    "`combine_devices` sums into `AE`/`PE` (not just `NE`) when it folds the "
    "layout's own 8 parallel unit devices into one -- confirmed directly "
    "against this flow's own combined-LVS device table, where the layout's "
    "post-fold Q1 reads `AE=3.6992 PE=21.76 NE=8` and Q2 reads "
    "`AE=92.48 PE=108.8 NE=8`, i.e. exactly `8 * unit_AE` / `8 * unit_PE`, "
    "not the unscaled per-unit value: Q1 (W0p68L0p68) unit AE = "
    "0.68*0.68 = 0.4624 um^2, unit PE = 2*(0.68+0.68) = 2.72 um, x8 = "
    "3.6992 um^2 / 21.76 um; Q2 (W3p40L3p40) unit AE = 3.40*3.40 = 11.56 "
    "um^2, unit PE = 2*(3.40+3.40) = 13.6 um, x8 = 92.48 um^2 / 108.8 um. "
    "`AB`/`PB`/`AC`/`PC` (base/collector area/perimeter) are deliberately "
    "left unstated (0, the class default): unlike the emitter, base/"
    "collector geometry is not part of the vendor's fixed macro at all -- "
    "this layout does not instantiate `sky130_fd_pr__pnp_05v5_W*` as a "
    "vendor cell; `klt gen bjt_array` draws a matching-faithful floorplan "
    "from base layers (this record's own \"What this record does NOT "
    "claim\" section), so the drawn base/collector geometry is this "
    "repository's own generator's choice, not something "
    "design/bandgap_core.sch's `model=pnp_05v5_W*` name declares or could "
    "ever declare -- stating a value here would mean deriving it from the "
    "layout to make the comparison pass, the workaround "
    "RES_BULK_ARITY_NOTE's own convention refuses. Measured effect: fixing "
    "only `AE`/`PE`/`NE` (leaving `AB`/`PB`/`AC`/`PC` unstated) drops "
    "`mismatch_count` 18 -> 4 and removes every mismatch on both PNP "
    "devices, all seven parameters, not just the three this fix states -- "
    "because KLayout's own `NetlistComparer` decides whether a matched "
    "device pair has a property difference using only that device class's "
    "`is_primary` parameters (`AE` and `NE` for `DeviceClassBJT3Transistor`, "
    "confirmed directly via `parameter_definitions()`'s own `is_primary` "
    "flag); once those two agree, `PE`/`AB`/`PB`/`AC`/`PC` are never "
    "compared at all, so this is not evidence that the base/collector "
    "geometry also matches -- it does not, on either device -- only that "
    "the tool's own equivalence check does not exercise it. See "
    "layout/matching-plan.md Section 7s."
)
#: Why the trim ladder's nodes were unpairable, isolated in issue #62's
#: eighteenth increment by removing four labels and re-running `klt lvs`
#: against the otherwise-identical extracted netlist.
INTERNAL_NODE_LABEL_NOTE = (
    "A labelled met1 net is promoted by `klt extract` to a **top-level "
    "pin**, and `klt lvs`'s `combine_devices` will not fold a series chain "
    "through a pinned node -- folding one away would delete an externally "
    "visible port. This flow labelled every declared inter-block net plus "
    "four trim taps, including `TRIM_A`/`TRIM_B` (the junction between "
    "`res_r2`'s leg and `res_trim`'s leg) and "
    "`TRIM_A_CODE_0`/`TRIM_B_CODE_0`. Every one of those four sits on a node "
    "*interior to the schematic's own R2A/R2B device*, which at DR-002's "
    "code 0 the schematic does not have at all -- so each leg's series chain "
    "was pinned into three pieces on the layout side and none of the three "
    "could pair with the reference's single R2A/R2B, and the resulting "
    "orphan nodes dragged `VBQ`, `R1` and `Q2` out of correspondence with "
    "them. Measured in isolation before being fixed: re-running `klt lvs` on "
    "the identical extracted netlist with only those four pins removed took "
    "`mismatch_count` 26 -> 18 and `device.unmatched` 13 -> **1** (the "
    "then-undrawn `MCC`), with `net.unmatched` going 6 -> 0. Fixed "
    "here by not labelling a net declared `internal` to a schematic device, "
    "and by reporting the trim taps into the record instead of into `pins[]` "
    "-- the taps are still documented, they are just no longer asserted to "
    "be device-level ports of this cell."
)
#: The genuine circuit defect the nineteenth increment's LVS clean-up
#: exposed, and how the twentieth (issue #91) closed it.
RES_TRIM_LENGTH_NOTE = (
    "With INTERNAL_NODE_LABEL_NOTE's pins removed the comparer paired R2A "
    "and R2B and reported a *value* difference -- the first time this flow "
    "had been able to see one on these devices: layout 91,462.8 ohm against "
    "the reference's 88,130 ohm. 91,462.8 / 319.8 ohm-per-square = **286 "
    "squares**, i.e. a 286 um drawn leg where design/bandgap_core.sch's "
    "`L = r_lseg*n_r2 + r_lseg_trim*n_r2_trim` at `n_r2=54, r_lseg=5, "
    "n_r2_trim=0` states 270 um. The 16 um was exactly `res_trim`'s 16 x 1 "
    "um leg, which the layout wired in series *after* a full-length 270 um "
    "`res_r2` leg: the drawn cell sat at trim code **+16**, and DR-002 "
    "rejects every positive code outright (issue #46 found n_r2=55, i.e. "
    "+5 um, already collapses the operating point at the ff/2.97 V and "
    "fs/2.97 V hot corners; sim/trim-range-monotonicity/ finds +1/+2 "
    "collapse too). Worse than the 5.9% value error: with the ladder wired "
    "after the full leg, *every* tap moved the leg further up from 270, so "
    "the drawn ladder could not express any of the 16 downward codes DR-002 "
    "certifies. A real layout-vs-schematic defect, not an LVS bookkeeping "
    "artifact. **Fixed in issue #91** by re-decomposing the leg instead of "
    "extending it: `res_r2` draws 50 coarse 5 um units (250 um) and "
    "`res_trim` the remaining 20 fine 1 um units (20 um), so the code-0 tap "
    "-- the far end of the fine chain, which is what `VA`/`VB` join -- is "
    "exactly 270 um and code -k skips k fine units for 270-k um. 50/20 is "
    "the minimal integral decomposition that keeps 270 um and still reaches "
    "DR-002's -16 (51 coarse + 15 fine also totals 270 but stops at -15). "
    "The drawn ladder spans 0..-20; -17..-20 are physically drawn but "
    "flagged out-of-certified-range in the tap table above, not offered as "
    "valid codes. `r2_leg_length()` now reports `matches: true` and is a "
    "**gated** flow condition (`r2_leg_length_matches`) rather than a "
    "recorded number, so this cannot silently regress. See "
    "layout/matching-plan.md Section 7r."
)
#: Why n_r2 moved again, 50 -> 51, and why N_R2_COARSE followed it 48 -> 49.
#: Not a layout-side finding -- transcribes issue #178's schematic-side
#: sizing decision, which is itself a consequence of finally MODELLING the
#: chained topology layout/generator-notes.md#res-head-resistance-note
#: quantifies instead of sizing around it.
RES_HEAD_SIZING_NOTE = (
    "DR-003 (layout/generator-notes.md#res-head-resistance-note) "
    "established that this flow's drawn "
    "decomposition pays the model card's per-instance head/end resistance "
    "once per separately-contacted primitive, and issue #99 resized n_r2 "
    "54 -> 50 so the DRAWN part's K = R2/R1 landed in spec. What it did "
    "NOT do was model that chain in design/bandgap_core.sch, whose "
    "XR1/XR2A/XR2B lines stayed single-device -- so the schematic-level "
    "harness simulated a K about 9% below the drawn part's and read "
    "VOUT(27 degC) ~1.165 V, ~36 mV low. Issue #178 closes that: the "
    "schematic now carries an EXACT lumped equivalent of the N-instance "
    "chain (a body device plus a replica whose drop is multiplied by N-1, "
    "verified identical to an explicit 143-instance chain to 7 significant "
    "figures over the whole -40..125 degC sweep), and with one model "
    "describing both representations n_r2 was re-derived against DR-005's "
    "RATIFIED +/-2 % untrimmed accuracy row (1.176-1.224 V) rather than "
    "the superseded draft +/-1 % window: n_r2=50 leaves vref_min ~1.3 mV "
    "under the floor at every corner, n_r2=52 puts vref_max over the "
    "ceiling at 6 of 15 (process, supply) points, and n_r2=51 sits inside "
    "with 10.0 mV bottom / 6.2 mV top margin at all 15 while cutting box "
    "TC from 175-182 to 142-159 ppm/degC. n_r1 stays at 7 for "
    "layout/generator-notes.md#res-resize-note's reason (branch current, "
    "hot-corner headroom); no "
    "operating-point collapse is seen at ff/2.97 V or fs/2.97 V at either "
    "n_r2=51 or 52. Drawn-side consequence, and the only one: holding "
    "`5*N_R2_COARSE + 0.5*N_R2_TRIM_UNITS == 5*SCH_N_R2` at the new "
    "SCH_N_R2=51 moves N_R2_COARSE 48 -> 49 (255 um/leg). The fine "
    "ladder's unit count, DR-002's certified 0..-16 downward range and "
    "every other drawn parameter are untouched. Evidence: "
    "sim/output-voltage-tc/records/ (45-point PVT, schematic) and "
    "sim/output-voltage-tc-post-layout/records/ (extracted)."
)

HV_FIXUP_NOTE = (
    "The pinned `klt`'s `voltage_flavor='hvi'` marker is necessary for a "
    "5 V device but not sufficient for a legal one, and the overlay this "
    "flow draws is what makes the geometry PDK-legal. Measured on the "
    "isolated blocks with the pinned PDK's own source deck (FEOL enabled, "
    "issue #620): the generator draws its 75/20 `hvi` marker 0.15 um past "
    "each block's diffusion -- 0.03 um short of `hvdifftap.22` (min. hvi "
    "enclosure of diff or tap, 0.18 um); on the PMOS blocks the marker "
    "additionally fails `hvdifftap.17` (0.15 < 0.33 hvnwell enclosure of "
    "diff) and `hvdifftap.20` (0.30 < 0.43 hvnwell spacing to the well "
    "tap ring), and no hvi shape alone can fix those two -- the tap ring "
    "either sits inside hvi (then `hvdifftap.19` binds and the generator's "
    "nwell, only 0.2 um beyond the ring, fails its 0.33 um enclosure) or "
    "outside it (then `.20` binds). `mos_array`'s own gate contact draws "
    "its 95/20 npc with 0.095 um enclosure where `licon.15` wants 0.1. "
    "The overlay therefore draws, per MOS block: an `hvi` rect at the "
    "block's reported bbox + 0.2 um (covering diff, poly, implant and the "
    "tap ring with margin over every threshold above), the *same* rect on "
    "64/20 `nwell` for the pfet blocks (extending the generator's well "
    "0.4 um past the ring, which is what closes `.19`/`.20` without "
    "moving a device), and a 0.39 um npc square over each `mos_array` "
    "gate licon (0.11 enclosure, still inside the 0.42 um poly landing "
    "pad). Verified per block type against the FEOL-enabled deck: zero "
    "HV-category markers on every corrected block. The generator-side "
    "half of this (markers sized to the PDK's own enclosure thresholds) "
    "is filed upstream as 2AMLogic/klayout-tools#7061. Re-measured at "
    "the 0.10.0 pin (issue #924): the generator now sizes its markers to "
    "those thresholds -- 0.18 um of hvi past the diffusion -- and every "
    "raw MOS block, PMOS included, comes back with zero HV-category "
    "markers on the same deck, so the overlay is no longer what makes "
    "the geometry legal at this pin. It is kept unchanged rather than "
    "retired: the flow does not branch on the `klt` version, and the "
    "overlay is what kept the cell legal at the earlier pins its "
    "committed records were made at."
)

MCC_AREA_UM2_NOTE = (
    "MCC (amp compensation cap, amp_m_cc=16 x W=30 x L=20 = 9600 um^2 "
    "analytic) is now drawn, as of issue #62's thirtieth increment -- see "
    "the `amp_cc` block above and "
    "layout/generator-notes.md#mcc-mim-infeasible-note for why it is a "
    "MOS-as-capacitor block rather than a cap_mim overlay. Drawing it is why "
    "the Area budget was relaxed to DR-007's ratified limit "
    "(spec/decision-records/DR-007-mcc-area-budget.md); see this record's "
    "own `within_budget` gate result"
)
