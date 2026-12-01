#!/usr/bin/env python3
"""layout/bin/routed_record.py -- issue #227: the record.md scoreboard
renderer split out of `gen_bandgap_routed.py`'s own Step 10 ("Record"), the
same shape of move #223 already made for that file's bus/routing logic
(`bus_routing.py`). Pure move, verbatim (including comments); no behavior
change -- `render_record()`'s inputs are exactly the values `main()`'s Step
10 already had fully computed in hand, and its output is byte-identical
`record.md` content for the same inputs.

`render_record` is the only symbol `gen_bandgap_routed.py` calls from
outside this module; `RecordResult` is its return type, carrying both the
rendered markdown text and the handful of scoreboard booleans/counts that
`main()`'s own `flow_gate()` call still needs (the other `flow_gate` inputs
-- `met1_conflicts`, `merged_pin_names`, `met1_split_routed`, `met2_drc`'s
own status -- are already in `main()`'s hands before Step 10 runs, so they
are not round-tripped through here).

Issue #781 finished that split. Through #384 this module still imported 18
symbols back from `gen_bandgap_routed.py` -- `BLOCKS`, the sizing constants
and every `*_NOTE` the record interpolates -- so `gen_bandgap_routed.main()`
had to defer its own `from routed_record import render_record` into the
function body. Those symbols now live with their owners: the record-only
notes and helpers here, the sizing constants this module and `BLOCKS` share
in `layout_common.py`, and `BLOCKS` itself arrives as `render_record()`'s
`blocks` argument. Issue #818 closed the last edge: `MOS_HALVES` and
`trim_tap_port`, the two schematic-to-port declarations this module reads,
moved from `bus_routing.py` into `layout_common.py`, so this module no
longer loads the router it used to import in full for those two names. The
routed flow's import graph is therefore strictly acyclic,

                          +-> routed_gates -----------------------------+
    layout_common <-------+-> routed_record ----------------------------+-> gen_bandgap_routed
                          +-> bus_routing -> inter_block_routing -------+

and this module never imports `gen_bandgap_routed` or either routing
module (`layout/tests/test_import_graph.py` keeps it so).
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "ci"))

import met1_bus  # noqa: E402  -- local module, resolved from this script's dir
from layout_common import (  # noqa: E402
    AMP_M_CC,
    MOS_HALVES,
    N_R2_COARSE,
    N_R2_TRIM_CODES,
    N_R2_TRIM_UNITS,
    R_LSEG_TRIM_UM,
    R_LSEG_UM,
    git_repo_state,
    klt_version,
    r2_leg_length,
    schematic_net_coverage,
    trim_tap_port,
)
from mos_flavour import HVI_MOS_MODELS  # noqa: E402  -- shared with sim/ (issue #727)


@dataclass(frozen=True)
class RecordResult:
    """`render_record()`'s return value.

    `text` is the full rendered `record.md` content (already written to
    disk by `render_record` itself); the rest are the scoreboard values
    `main()`'s own `flow_gate()` call needs and that this function is the
    one place that computes.
    """

    text: str
    drc_clean: bool
    within_budget: bool
    full_scale_ladder: bool
    r2_leg_matches: bool
    all_classes: bool
    pin_count: int
    flavour_clean: bool = True
    hv_clean: bool = True
    erc_clean: bool = True


#: DR-007's ratified Area limit, `< 0.08 mm^2`, strict: relaxed from 0.05
#: to fit the drawn MCC cap (operator-ratified, #62). One number feeds both
#: the `within_budget` comparison and every figure the record prints for it.
AREA_BUDGET_MM2 = 0.08
AREA_BUDGET_UM2 = AREA_BUDGET_MM2 * 1000.0 * 1000.0

#: Layout database units per micron (1 dbu = 1 nm, the KLayout default every
#: cell here is drawn on). The area verdict is taken on integer dbu so it does
#: not depend on where the box sits: float subtraction of translated
#: coordinates can land a hair under the exact figure.
DBU_PER_UM = 1000
AREA_BUDGET_DBU2 = round(AREA_BUDGET_UM2 * DBU_PER_UM * DBU_PER_UM)


def area_within_budget(bbox: dict[str, Any]) -> tuple[float, bool]:
    """Return (area in um^2, strictly under the budget), compared in exact dbu."""
    width = round(bbox["x1"] * DBU_PER_UM) - round(bbox["x0"] * DBU_PER_UM)
    height = round(bbox["y1"] * DBU_PER_UM) - round(bbox["y0"] * DBU_PER_UM)
    area_dbu2 = width * height
    return area_dbu2 / (DBU_PER_UM * DBU_PER_UM), area_dbu2 < AREA_BUDGET_DBU2


def fmt_area_um2(area_um2: float) -> str:
    """Whole um^2 when exact, else enough decimals to verify a near-limit verdict."""
    if area_um2 == int(area_um2):
        return f"{int(area_um2):,}"
    return f"{area_um2:,.6f}".rstrip("0")


def lvs_findings(
    lvs: dict[str, Any], extract: dict[str, Any], amp_census: dict[str, Any] | None
) -> list[str]:
    """Render this run's LVS findings and the independent PDK-bound census."""
    devices = lvs.get("counts", {}).get("devices", {})
    lines = [
        f"`klt extract` reported {extract.get('device_count')} drawn devices. "
        f"The LVS comparison counted {devices.get('layout')} layout devices "
        f"and matched {devices.get('matched')} to the reference.",
        "",
    ]
    findings = Counter(
        (item["category"], item["severity"]) for item in lvs.get("mismatches", [])
    )
    for (category, severity), count in sorted(findings.items()):
        lines.append(f"- `{category}` — {count} {severity}{'s' if count != 1 else ''}.")
    if amp_census is not None:
        if findings:
            lines.append("")
        if amp_census["clean"]:
            lines.append(
                f"The PDK-bound terminal census places all {AMP_M_CC} MCC fingers "
                "on GDRV (gate) and VDD (both diffusions and bulk)."
            )
        else:
            lines.append("The amplifier terminal census failed. See [the census](amp-terminal-census.json).")
    return lines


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
    "is filed upstream as 2AMLogic/klayout-tools#7061."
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

#: The sky130 poly-resistor device class design/bandgap_core.sch specifies
#: (`sky130_fd_pr__res_high_po`), as the extraction deck's
#: `ResistorDevice.name` reports it -- the class the record's device-class
#: table and criterion 3 read. Its `klt gen res_array` `flavor` spelling
#: (`RES_FLAVOR`) stays in gen_bandgap_routed.py, which draws it.
RES_CLASS = "res_high_po"


def trim_tap_ladder(reports: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """Every trim code the drawn metal option can select, per code, with the
    leg length that code yields -- read off the block's own reported ports.

    This is the whole ladder, not just its endpoints, because the ladder's
    *direction* is the thing DR-002 constrains and a two-row table cannot
    show a direction. Code 0 is the far end of the fine chain and yields the
    schematic's own `L` exactly; code -k skips the last k fine units and
    yields `L - k` um. `certified` is DR-002's own range (0..-16): the drawn
    ladder can express four codes past it (-17..-20, down to the bare coarse
    leg), and they are listed **flagged**, not silently offered, because
    spec/decision-records/DR-002-trim-network-scoping.md certifies the
    monotonic operating point only over 0..-16 (issue #46,
    sim/trim-range-monotonicity/).

    Every port index is validated against the block's own reported ports, so
    a count-constant change fails loudly here instead of silently
    mislabelling a tap.

    These are **not** emitted as `pins[]` entries -- they are reported into
    the record as documentation of where the metal option lands. See
    INTERNAL_NODE_LABEL_NOTE: every one of these taps sits on a node interior
    to the schematic's own `R2A`/`R2B` device, and promoting an interior node
    to a top-level pin is what was splitting those two devices on the layout
    side.
    """

    bid = "res_trim"
    available = {p["name"] for p in reports[bid]["ports"]}
    coarse_um = R_LSEG_UM * N_R2_COARSE
    rows: list[dict[str, Any]] = []
    for k in range(N_R2_TRIM_UNITS + 1):
        ports: dict[str, str] = {}
        for leg, name in ((0, "A"), (1, "B")):
            port = trim_tap_port(leg, -k)
            if port not in available:
                raise KeyError(f"block '{bid}' has no trim-tap port '{port}'")
            ports[name] = port
        rows.append(
            {
                "code": -k,
                "block": bid,
                "ports": ports,
                "leg_um": coarse_um + R_LSEG_TRIM_UM * (N_R2_TRIM_UNITS - k),
                "certified": k <= N_R2_TRIM_CODES,
            }
        )
    return rows


#: The escape plane's two layers, in the (gds-label, role-layer-tuple) shape
#: `drc.json["coverage"]["layers_in_stream_without_rules"]` reports them.
ESCAPE_PLANE_LAYERS: tuple[tuple[str, tuple[int, int]], ...] = (
    ("68/44", met1_bus.VIA1_LAYER),
    ("69/20", met1_bus.MET2_LAYER),
)


def met2_drc_coverage_note(unchecked: list[str]) -> str:
    """record.md's prose for the "does `klt drc` see the escape plane"
    question, driven by `drc.json`'s own `coverage.layers_in_stream_without_rules`
    rather than a hardcoded claim.

    A pure function of that one list -- not inlined at the call site -- for
    the same reason as :func:`flow_gate`: it is unit-testable without a
    `klt` install, and it is the one place this flow used to state, as fact,
    that `klt drc`'s curated sky130 deck "carries no met2.*/via.* rule at
    all" unconditionally. That was true through issue #62's twenty-third
    increment; klayout-tools#513 (merged via #515) added the met2/via1
    width, spacing and enclosure rules, so the correct claim now depends on
    what this run's own `coverage` block says, not on a fixed increment-era
    fact -- a stale hardcoded version of this text once printed "does not
    check any of this geometry" one sentence before quoting a `coverage`
    list that named *neither* escape-plane layer as unchecked, contradicting
    itself in the same paragraph.
    """
    escape_unchecked = [
        gds for gds, layer in ESCAPE_PLANE_LAYERS
        if f"{layer[0]}/{layer[1]}" in unchecked
    ]
    if escape_unchecked:
        return (
            "**`klt drc` does not fully check this geometry, and says so.** "
            "The curated sky130 deck's `coverage` block "
            "(klayout-tools#189) lists this run's unchecked stream layers as "
            f"`{', '.join(unchecked) or '--'}`, which includes "
            f"**{', '.join(escape_unchecked)}** of the escape plane's two "
            "layers (`via.drawing` 68/44, `met2.drawing` 69/20) -- so its "
            "`violation_count` above is *silent* about at least one of them "
            "rather than clean about it. This flow checks them itself "
            "against the installed sky130A PDK's own source deck "
            "(`libs.tech/klayout/drc/sky130A_mr.drc`: `m2.1`, `m2.2`, "
            "`m2.6`, `via.1a`, `via.2`, `via.4a`/`via.5a`, `m2.4`/`m2.5`) "
            "in `layout/bin/met2_drc.py`, and gates on it -- see the met2 "
            "DRC row in Results and [`met2-drc.json`](met2-drc.json)."
        )
    return (
        "**`klt drc` now checks this geometry, and says so.** `drc.json`'s "
        "own `coverage` block (klayout-tools#189) confirms neither "
        "escape-plane layer (`via.drawing` 68/44, `met2.drawing` 69/20) is "
        f"in this run's unchecked-layer list (`{', '.join(unchecked) or '--'}`), "
        "and at this flow's pinned `klayout-tools==0.8.0` the curated "
        "deck's met2/via1 rule set includes the min-area rule "
        "(`met2.area.1`, `m2.6`) alongside the width, spacing and enclosure "
        "rules klayout-tools#513 (merged via #515) added. "
        "`layout/bin/met2_drc.py` still re-checks the full sky130A "
        "source-deck rule set independently -- this plane is the "
        "flow's own hand-drawn geometry, so a curated-deck regression is "
        "caught here rather than at a tool upgrade. It applies a stricter "
        "enclosure bar than the source deck (0.085 um on every edge, not "
        "two adjacent edges), so a fully covered via can pass the curated "
        "deck and fail this check; and it adds the one "
        "check `klt drc` at the pinned build passes clean: an orphan via1 "
        "cut with no metal on one side (`via.4a_a`/`m2.4_a`; upstream "
        "klayout-tools#5737 closed that gap after 0.8.0). See the met2 "
        "DRC row in Results and [`met2-drc.json`](met2-drc.json)."
    )


def render_record(
    *,
    args: argparse.Namespace,
    cell: str,
    klt: str,
    out_dir: Path,
    compose: dict[str, Any],
    drc: dict[str, Any],
    met2_drc: dict[str, Any],
    extract: dict[str, Any],
    lvs: dict[str, Any],
    lvs_combined: dict[str, Any],
    lvs_plain: dict[str, Any],
    inner_compose: dict[str, Any],
    met1_routes: list[dict[str, Any]],
    met1_conflicts: list[Any],
    met1_components: dict[str, int],
    met1_split_routed: dict[str, int],
    merged_pin_names: list[str],
    blocks: list[dict[str, Any]],
    reports: dict[str, dict[str, Any]],
    bus_summary: dict[str, Any],
    gds_digest: str = "",
    flavour: dict[str, Any] | None = None,
    hv_drc: dict[str, Any] | None = None,
    erc: dict[str, Any] | None = None,
    amp_census: dict[str, Any] | None = None,
) -> RecordResult:
    """Render the acceptance-criteria scoreboard + prose record.md.

    Extracted verbatim from `gen_bandgap_routed.main()`'s own Step 10
    ("Record") -- see that function's docstring history and issue #227.
    Every parameter here is a value `main()` already has fully computed by
    the time it reaches Step 10; this function adds no new computation over
    devices/nets/etc. beyond what the record text itself states.

    `blocks` is the flow's `BLOCKS` table, which `gen_bandgap_routed.py`
    owns; it arrives as an argument rather than by import so this module
    never depends on the generator (issue #781). The record reads three
    things from it: the ladder unit counts, the block count in the Flow
    section and the Blocks table.
    """
    composed_bbox = compose["bbox_um"]
    composed_area_um2, within_budget = area_within_budget(composed_bbox)

    sha, branch, dirty = git_repo_state(args.repo_root)
    klt_ver = klt_version(klt)

    drc_clean = drc.get("status") == "clean"
    device_counts = extract.get("device_counts", {})
    routed_nets = [r for r in met1_routes if r["routed"]]
    unrouted = [r["net"] for r in met1_routes if not r["routed"]]
    labelled_pins = [p for p in inner_compose.get("pins", []) if p.get("labelled")]
    trim_taps = trim_tap_ladder(reports)
    r2_length = r2_leg_length()
    pin_count = extract.get("pin_count", 0)
    lvs_clean = lvs.get("status") == "match"
    classes_present = {
        "pnp": device_counts.get("pnp", 0) > 0,
        "nfet": device_counts.get("nfet", 0) > 0,
        "pfet": device_counts.get("pfet", 0) > 0,
        # `res_high_po` since 2AMLogic/klayout-tools#463 (merged via #475) --
        # the schematic's own flavour, drawable at last. The base
        # `res_generic_po` counts too: the class the layout should carry is
        # whichever flavour it drew, and neither is "plain interconnect".
        "resistor": (
            device_counts.get(RES_CLASS, 0) > 0
            or device_counts.get("res_generic_po", 0) > 0
        ),
    }
    all_classes = all(classes_present.values())
    block_params = {b["id"]: b["params"] for b in blocks}
    r2_units = block_params["res_r2"]["num"]
    trim_units = block_params["res_trim"]["num"]
    full_scale_ladder = (
        r2_units == 2 * N_R2_COARSE and trim_units == 2 * N_R2_TRIM_UNITS
    )

    # Criterion 1 is scored against design/bandgap_core.sch's own inter-block
    # node list, NOT against this flow's `connectivity[]` declaration.
    coverage = schematic_net_coverage(met1_routes)
    fully_drawn = [c for c in coverage if c["status"] == "drawn"]
    full_connectivity = len(fully_drawn) == len(coverage) and not unrouted

    lines: list[str] = []
    a = lines.append
    a(f"# Bandgap-core routed layout record: {args.record_id}")
    a("")
    a(
        "Routed-and-extracted successor to the issue #15 placement-only "
        "floorplan skeleton (`layout/bandgap-core/reports/` earlier records). "
        "Read `layout/matching-plan.md` for the matching rationale this "
        "layout implements; this record is the measured evidence, not the "
        "rationale."
    )
    a("")
    a("## Acceptance-criteria scoreboard (issue #62)")
    a("")
    a("| # | Criterion | Status | Evidence |")
    a("| --- | --- | --- | --- |")
    a(
        f"| 1 | Full inter-block routing | "
        f"{'MET' if full_connectivity else 'PARTIAL'} | "
        f"{len(fully_drawn)}/{len(coverage)} **schematic** inter-block nets "
        f"fully drawn ({len(routed_nets)}/{len(met1_routes)} "
        f"declared met1 nets routed, {len(unrouted)} unrouted) -- see "
        "\"Schematic inter-block nets\" below |"
    )
    a(
        f"| 2 | Resistor ladder at real unit count | "
        f"{'MET' if full_scale_ladder and r2_length['matches'] else 'NOT MET'} | "
        f"`res_r2` num={r2_units} (= 2 legs x {N_R2_COARSE} coarse "
        f"{R_LSEG_UM:.0f}um units) + `res_trim` num={trim_units} (= 2 legs x "
        f"{N_R2_TRIM_UNITS} fine {R_LSEG_TRIM_UM:.1f}um units) = "
        f"{r2_length['drawn_um']:.0f} um/leg at DR-002 code 0, against "
        f"design/bandgap_core.sch's `r_lseg*n_r2` = "
        f"{r2_length['spec_um']:.0f} um (delta "
        f"{r2_length['delta_um']:+.0f} um); composed bbox "
        f"{fmt_area_um2(composed_area_um2)} um^2 vs {AREA_BUDGET_UM2:,.0f} um^2 budget |"
    )
    a(
        f"| 3 | Extract: correct device classes + promoted pins | "
        f"{'MET' if all_classes and pin_count > 0 else 'PARTIAL'} | "
        f"device_counts={json.dumps(device_counts)}, pin_count={pin_count} |"
    )
    a(
        f"| 4 | `klt lvs` clean | {'MET' if lvs_clean else 'NOT MET'} | "
        f"status={lvs.get('status')}, mismatch_count={lvs.get('mismatch_count')} |"
    )
    a(
        "| 5 | Blocking `klt` gaps filed as friction | MET | every gap this "
        "flow ever named as *blocking* is now CLOSED upstream and this "
        "record is the re-run "
        "against them: 2AMLogic/klayout-tools#461 via #474, #462 via #471, "
        "#463 via #475, #454 via #468, #470 via #481, #490 via #495, #491 "
        "via #494, #492 via #497/#498, #504 via #505, and -- turned on by "
        "the nineteenth increment -- **#508 via #511** (sky130's curated "
        "deck gains met2 as a third connectivity level, which is what makes "
        "criterion 1's escape plane real connectivity rather than inert "
        "geometry; see layout/generator-notes.md#routing-plane-note / "
        "#met2-escape-note). "
        "2AMLogic/klayout-tools#506 (the generic arity reconciliation #505 "
        "deferred, filed by the fifteenth increment) has since closed as "
        "COMPLETED too -- this flow never needed it, because its own "
        "reference can state the bulk net directly. **Every gap this flow "
        "has ever filed as blocking is now closed upstream.** Two "
        "non-blocking gaps were filed by the nineteenth increment: "
        "**klayout-tools#513** is the flip side of #511 -- the curated "
        "sky130 **DRC** deck was not extended alongside the extraction "
        "deck, so `klt drc` returns violation_count=0 on any met2 geometry "
        "whatsoever, and this flow checks the plane itself instead "
        "(`layout/bin/met2_drc.py`, gated; see the met2 DRC row in "
        "Results). **klayout-tools#514** is the labelling gap "
        "INTERNAL_NODE_LABEL_NOTE describes: there is no way to name a net "
        "without promoting it to a pin, and a pin on a node interior to a "
        "schematic device silently blocks `combine_devices` with nothing "
        "attributing the resulting mismatches to it. The twenty-first "
        "increment filed no new gap (the PNP `ae`/`pe`/`ne` fix was a "
        "`reference.spice` transcription fix, needing no new `klt` "
        "capability). **This (twenty-third) increment picks up "
        "2AMLogic/klayout-tools#518 via #519 and #521 via #526** (the "
        "`res_high_po` fixed head/end-resistance term, and the fix that "
        "makes it reach the written netlist `klt lvs` compares) and, "
        "having measured that picking them up does not close AC4's "
        "resistor cause, files one new non-blocking gap: "
        "**klayout-tools#559** -- `ResistorDevice.fixed_offset_ohm` is "
        "charged once per drawn primitive, not once per logical device, "
        "so `combine_devices` folding a caller's own multi-primitive series "
        "decomposition (this flow's trim-tap ladder) sums it once per "
        "primitive instead of once for the schematic-level device. **This "
        "(twenty-eighth) increment bumps the klt pin past #583 (which closed "
        "#559 by deferring that correction until after `combine_devices()` "
        "folds) and #587 (which made the deferral reachable from this flow's "
        "own pre-extracted request shape, closing #585/#586 -- the real "
        "blocker was a case-sensitive device-class lookup that missed the "
        "`NetlistSpiceReader`-uppercased `RES_HIGH_PO` name, NOT "
        "`layout.deck` being ignored on that shape: `layout_deck` resolves "
        "unconditionally in `run_lvs`).** The once-per-combined-device "
        "correction is therefore reachable now, and is measured with "
        "`layout/bin/measure_fixed_offset_variants.py` across all four "
        "accounting combinations (`layout/bandgap-core/"
        "fixed-offset-variants/<record-id>/`). It is **deliberately NOT "
        "adopted**, and at this repo's current state adopting it would be a "
        "measured REGRESSION rather than a neutral choice: since issue #108 "
        "settled `reference.spice` on the CHAINED value this flow's own "
        "multi-primitive decomposition sums to, the shipped per-primitive "
        "accounting is the only variant that matches at all -- #587's own "
        "defer-plus-deck pairing takes `mismatch_count` 1 -> 4 and "
        "`devices.matched` 15 -> 12. DR-003's ratified finding points the "
        "same way: this layout physically pays the head resistance once per "
        "separately-contacted instance, so re-reporting each leg at the "
        "single-device value would state a resistance the fabricated cell "
        "does not have. See "
        "layout/generator-notes.md#res-head-resistance-note, DR-003 and "
        "layout/matching-plan.md Section 7z |"
    )
    flavour_clean = bool((flavour or {}).get("clean"))
    hv_clean = bool((hv_drc or {}).get("clean"))
    erc_clean = bool((erc or {}).get("clean"))
    a(
        f"| 6 | Thick-oxide MOS: flavour bound + HV-legal (issue #620) | "
        f"{'MET' if flavour_clean and hv_clean and erc_clean else 'NOT MET'} | "
        f"raw PDK-bound extraction binds "
        f"{json.dumps((flavour or {}).get('observed', {}))} to the 5 V "
        f"wrappers against the schematic's "
        f"{json.dumps((flavour or {}).get('expected', {}))} fingers; HV "
        f"rule group on the pinned PDK's FEOL-enabled source deck: "
        f"{(hv_drc or {}).get('hv_violation_count', 0)} violations, "
        f"{(hv_drc or {}).get('hv_categories_declared_count', 0)} HV "
        f"categories declared, enclosure control "
        f"{'passed' if (hv_drc or {}).get('control', {}).get('passed') else 'FAILED'}; "
        f"supply/tie ERC on this GDS "
        f"{'PASS' if erc_clean else 'FAIL'} (negative control included) -- "
        f"see \"Thick-oxide geometry and flavour binding\" below |"
    )
    a("")
    a(f"- [{'x' if drc_clean else ' '}] DRC on the composed, routed layout is clean")
    a(
        f"- [{'x' if within_budget else ' '}] Composed bbox area "
        f"({fmt_area_um2(composed_area_um2)} um^2) is within the "
        f"< {AREA_BUDGET_MM2:g} mm^2 ({AREA_BUDGET_UM2:,.0f} um^2) budget, "
        f"**at the real full-length ladder count** "
        f"({r2_units} coarse + {trim_units} fine units)"
    )
    a("")
    a("## Flow")
    a("")
    a(f"1. `klt gen` once per matched device group ({len(blocks)} blocks).")
    a(
        "2. `klt draw` once, for the whole cell: every intra-block bus and "
        "every inter-block net, on met1 over mcon -- plus, for the hops met1 "
        "has no corridor for, a met2 escape over `via.drawing` "
        "(layout/generator-notes.md#met2-escape-note) -- and one met1 net "
        "label per *schematic* node. "
        "`bandgap_core_bus.draw.json`, summarised in `bus-summary.json`."
    )
    a(
        "3. `klt gen-compose` with `placement.strategy: \"explicit\"`, an "
        "empty `connectivity[]` (routing is drawn above) and an empty "
        "`pins[]` -- every pin this cell promotes is now a net label from "
        "step 2, and the four trim-tap pin entries earlier records carried "
        "are gone (INTERNAL_NODE_LABEL_NOTE). `compose.request.json`."
    )
    a(
        "3b. `klt draw` once more, for the thick-oxide legality overlay: "
        "hvi/nwell/npc markers that put the `voltage_flavor='hvi'` blocks' "
        "own geometry past the pinned PDK's enclosure thresholds (issue "
        "#620; HV_FIXUP_NOTE below). `bandgap_core_hv_fixup.draw.json`."
    )
    a("4. `klt drc <composed> --deck sky130`.")
    a(
        "4b. `layout/bin/met2_drc.py <composed>` -- the escape plane's own "
        "DRC: an independent cross-check of the full sky130A source-deck "
        "threshold set plus orphan-via detection, on top of the curated "
        "deck step 4 runs."
    )
    a(
        "4c. `klt drc <composed> --engine klayout --deck-file "
        "sky130A.feol.lydrc` -- the pinned PDK's own source deck with its "
        "FEOL group enabled, negative enclosure control included: the one "
        "deck that carries the hvi/npc/nwell rules 5 V geometry must "
        "satisfy (issue #620)."
    )
    a(f"5. `klt extract <composed> --deck sky130 --top {cell}`.")
    a(
        "5b. `klt extract <composed> --deck sky130 --pdk sky130A --top "
        f"{cell}` -- the PDK-bound run whose raw X cards name the wrapper "
        "each MOS finger bound; the flavour gate reads it (issue #620)."
    )
    a(
        "5c. `klt erc <composed>` twice -- the supply spec and the "
        "swapped-tie negative control, with this GDS's own well boxes "
        "re-derived into both specs (issue #620)."
    )
    a(
        "6. `klt lvs` against the xschem-derived reference netlist (issue "
        "#8), twice -- with and without `options.combine_devices`."
    )
    a("7. `klt render` for the visual check below.")
    a("")
    a("## Device-half binding")
    a("")
    a(
        "A `klt gen diff_pair` reports its two transistors as two port "
        "families (`M1_*`/`M2_*`, or `Q1_*`/`Q2_*` when `mirror` is false). "
        "Which family is which schematic device is *this flow's* choice, not "
        "the generator's -- the halves are geometrically interchangeable. "
        "Until this increment that choice was never made: every net picked "
        "whichever candidate pad sat nearest its own centroid, independently. "
        "Two consequences were live in the previous record. `PN` took a "
        "finger of the same amp_pmirr half the `AOUT` label named, so MP3's "
        "drain and MP4's drain were the same physical transistor; and "
        "amp_nload's `D1` route and `D1_GATE` label disagreed about which "
        "half is MN1. Neither is visible to DRC or to the drawn-short check "
        "-- every terminal involved is legal, well-separated metal."
    )
    a("")
    a("| block | port family | schematic device | drain pad | source pad |")
    a("| --- | --- | --- | --- | --- |")
    for bid, entry in MOS_HALVES.items():
        for device, half in entry["devices"].items():
            a(
                f"| `{bid}` | `{half}_*` | `{device}` | "
                f"`{half}_*{entry['drain_suffix']}` | "
                f"`{half}_*{entry['source_suffix']}` |"
            )
    a("")
    a(
        "Every routed terminal and every gate pin label now resolves through "
        "that table (`mos_terminal()` / `bulk_terminal()`), so a node can "
        "only land on the transistor the schematic names."
    )
    a("")
    a("## Blocks")
    a("")
    a("| id | generator | matched group | real target |")
    a("| --- | --- | --- | --- |")
    for block in blocks:
        a(
            f"| `{block['id']}` | `{block['generator']}` | "
            f"{block['matched_group_label']} | {block['real_target']} |"
        )
    a("")
    a(f"Note: {MCC_AREA_UM2_NOTE}")
    a("")
    a("## Intra-block busses drawn on met1")
    a("")
    a(
        "Each matched group's units are tied into the node the schematic "
        "says they form, on met1 over mcon -- the sky130 extraction deck's "
        "own second conductor and via (`metals = (li1, met1, met2)`, "
        "`vias = (mcon, via)` since klayout-tools#511; met2 is reserved for "
        "the inter-block escape plane above and no intra-block bus uses "
        "it). This flow draws them itself from each block's "
        "reported `ports[]` (MET1_BUS_NOTE). That is what turns a "
        "100-segment coarse ladder (and its 40-segment fine trim ladder) "
        "into two real series resistors, an 8-unit PNP "
        "array into one real m=8 device, and -- new in this increment -- "
        "each split MOS group's 4 to 32 fingers into the single m=N "
        "transistor the schematic names."
    )
    a("")
    a("| block | bus | detail |")
    a("| --- | --- | --- |")
    for bid, entry in bus_summary.items():
        if bid.startswith("_"):
            continue
        if entry["kind"] == "res_series":
            a(
                f"| `{bid}` | {entry['legs']} interdigitated series "
                f"string(s) | {len(entry['links'])} unit-to-unit met1 links |"
            )
        elif entry["kind"] == "mos_comb":
            detail = "; ".join(
                f"`{r['net']}` = {r['pads']} finger pads"
                + (f" ({r['gate_contacts']} gate contacts)"
                   if r["gate_contacts"] else "")
                + f" joined on the {r['spine_side']} spine"
                for r in entry["nets"]
            )
            a(f"| `{bid}` | split-device finger bus | {detail} |")
        else:
            detail = "; ".join(
                f"`{r['net']}` = {r['pads']} pads on {r['columns']} columns"
                for r in entry["nets"]
            )
            a(f"| `{bid}` | parallel unit bus | {detail} |")
    a("")
    a(
        f"Drawn-short / spacing proof: every met1 rectangle carries the "
        f"electrical node it belongs to, and **{len(met1_conflicts)}** pairs "
        "of rectangles belonging to *different* nodes come within the deck's "
        "0.14 um `met1.space.1` clearance. The flow fails on any nonzero "
        "count -- a drawn short the DRC deck happens not to model would "
        "otherwise read as connectivity."
    )
    a("")
    a(
        "Split-node proof (the inverse check): every node's own met1 is "
        "counted into connected components, and **"
        f"{len(met1_split_routed)}** of the nodes this router reports as "
        "fully routed are drawn in more than one piece"
        + (
            " ("
            + ", ".join(
                f"`{net}` = {n} pieces"
                for net, n in sorted(met1_split_routed.items())
            )
            + ")"
            if met1_split_routed
            else ""
        )
        + ". The flow fails on any nonzero count. A node drawn as two islands "
        "that never touch is not a connected node, and unlike a drawn short "
        "*nothing downstream reports it*: DRC sees two legal wires, `klt "
        "extract` sees two anonymous nets with nothing in `warnings[]`, and "
        "the coverage table below scores this flow's own hop bookkeeping "
        "rather than the geometry, so it would still call the node drawn. "
        "Nodes that came up a hop short are excluded on purpose -- they are "
        "*supposed* to be in more than one piece, and the coverage table "
        "already says so. Their piece counts, and every other node's, are in "
        "`bus-summary.json`'s `_components`"
        + (
            ": "
            + ", ".join(
                f"`{net}` = {n}"
                for net, n in sorted(met1_components.items())
                if n != 1
            )
            if any(n != 1 for n in met1_components.values())
            else " (every node is a single piece)"
        )
        + "."
    )
    a("")
    a(
        "Label-collision proof: **"
        f"{len(merged_pin_names)}** extracted net(s) carry more than one "
        "label"
        + (f" ({', '.join('`' + n + '`' for n in merged_pin_names)})"
           if merged_pin_names else "")
        + ". This is the pad-side counterpart of the check above and is "
        "gated the same way. A `pins[]` entry labels a *port*, i.e. a pad, so "
        "a label placed on a pad another node's metal already contacts does "
        "not name its own node -- it renames that node, and `klt extract` "
        "emits the result as a single net called `A|B` with nothing in "
        "`warnings[]` and DRC still clean. The previous increment's composed "
        "layout shipped exactly that: `VOUT`'s label sat on "
        "`core_mirror.M2_1_D`, which is MPAMP's drain and the pad the drawn "
        "`TAIL` net contacts, so its extracted netlist contained a net named "
        "`TAIL|VOUT` -- the layout asserting that the reference output and "
        "the amp tail are one node. The pin selector and the router now "
        "share one claimed-pad set, and this line is the proof. Filed "
        "upstream as 2AMLogic/klayout-tools#470 (the silence, not the "
        "collision, is the tool gap)."
    )
    a("")
    a("## Inter-block nets drawn on met1")
    a("")
    a("| net | terminals | routed | plane | schematic node |")
    a("| --- | --- | --- | --- | --- |")
    for route in met1_routes:
        met2_hops = sum(1 for h in route.get("hops", []) if h.get("met2"))
        plane = "met1" if not met2_hops else f"met1 + met2 x{met2_hops}"
        a(
            f"| `{route['net']}` | "
            f"{' + '.join(f'`{t}`' for t in route['terminals'])} | "
            f"{'yes' if route['routed'] else 'NO'} | {plane} | "
            f"{route['schematic']} |"
        )
    a("")
    met2_hop_rows = [
        (route["net"], hop)
        for route in met1_routes
        for hop in route.get("hops", [])
        if hop.get("met2")
    ]
    a("### The met2 escape plane")
    a("")
    a(
        f"**{len(met2_hop_rows)}** of this cell's inter-block hops are drawn "
        "on met2 rather than met1, each entered and left through a via1 "
        "stack (met1 pad + `via.drawing` cut + met2 pad). met1 on this "
        "floorplan carries both every block's intra-block bus and every "
        "inter-block net, and the hops below had no met1 corridor at any "
        "lane, margin, block placement or search depth this repo can set -- "
        "layout/matching-plan.md Sections 7d-7o are the exhausted list. met2 "
        "is a genuinely independent conductor, and became one for sky130's "
        "curated deck only with 2AMLogic/klayout-tools#508 (merged via "
        "#511); before that its `metal2` role resolved to the same met1 "
        "layer this flow's own bussing already occupies. The escape is tried "
        "**strictly last**, after every met1 elbow, channel path and "
        "Z-detour has been drawn and rolled back, so met1 remains the "
        "primary plane -- see layout/generator-notes.md#met2-escape-note."
    )
    a("")
    if met2_hop_rows:
        a("| net | hop | via1 drops (um) | met2 path |")
        a("| --- | --- | --- | --- |")
        for net, hop in met2_hop_rows:
            drops = " -> ".join(
                f"({d[0]}, {d[1]})" for d in hop.get("via1_drops", [])
            )
            a(
                f"| `{net}` | `{hop['from']}` -> `{hop['to']}` | {drops} | "
                f"{len(hop.get('points', []))}-point |"
            )
        a("")
    unchecked = drc.get("coverage", {}).get("layers_in_stream_without_rules", [])
    a(met2_drc_coverage_note(unchecked))
    a("")
    a("## Thick-oxide geometry and flavour binding (issue #620)")
    a("")
    a(
        "The schematic specifies 5 V thick-oxide MOS devices "
        "(`*_g5v0d10v5`) for a 3.3 V +/-10% supply (DR-005); through the "
        "previous record this layout drew every one of them as thin-oxide "
        "1.8 V geometry, and nothing could see the difference -- the "
        "curated deck binds both flavours to the same generic class, and "
        "its DRC ruleset carries no hvi/npc/nwell rule at all. Three "
        "checks close that now, all gated (`mos_flavour_bound`, "
        "`hv_drc_clean`, `erc_supply_clean`)."
    )
    a("")
    if flavour is not None:
        a("### Flavour: raw PDK-bound extraction vs. the schematic's fingers")
        a("")
        a(
            "A separate `klt extract --pdk sky130A` binds every extracted "
            "device to the PDK wrapper its geometry implies and writes the "
            "binding as raw subckt-wrapper `X` cards -- before any "
            "translation to the generic classes the LVS path compares "
            "(which stays on the step-5 extract, unchanged). Expected "
            "counts are summed from `reference.spice`'s own `m=` per "
            "polarity, not asserted:"
        )
        a("")
        a("| polarity | 5 V wrapper card | expected fingers | observed |")
        a("| --- | --- | --- | --- |")
        obs = flavour.get("observed", {})
        for polarity, model in HVI_MOS_MODELS.items():
            a(
                f"| {polarity} | `{model}` | "
                f"{flavour.get('expected', {}).get(polarity)} | "
                f"{obs.get(polarity, 0)} |"
            )
        a("")
        a(
            "Unexpected MOS wrapper cards: "
            f"`{json.dumps(flavour.get('unexpected_mos_models', {})) or 'none'}`."
            " A single wrong card fails the gate twice over -- its "
            "polarity comes up one short and the census gains an "
            "unexpected model -- so one thin-oxide card among 72 correct "
            "ones cannot pass. The negative control (the original "
            "thin-oxide GDS's raw extraction binding 19 + 54 `*_01v8` "
            "cards) is pinned in "
            "`layout/tests/test_routed_flow_gates.py`."
        )
        a("")
    if hv_drc is not None:
        a("### HV legality: the pinned PDK's own source deck, FEOL on")
        a("")
        a(
            f"The pinned sky130A deck's HVI/HVDIFFTAP/HVPOLY/HVNTM checks "
            "ship gated behind `FEOL = false`; the working copy this run "
            "built flips only that switch "
            f"(`{Path(hv_drc.get('deck', {}).get('source', '')).name}`, "
            "source sha256 "
            f"`{hv_drc.get('deck', {}).get('source_sha256', '')[:16]}…` -> "
            f"copy sha256 "
            f"`{hv_drc.get('deck', {}).get('feol_copy_sha256', '')[:16]}…`, "
            "in the artifact store). "
            f"{hv_drc.get('hv_categories_declared_count', 0)} HV rule "
            "categories are declared by the run "
            "(`coverage.rule_categories`), the enclosure control "
            f"(the raw `{hv_drc.get('control', {}).get('block')}` "
            "generator output, no overlay) "
            + (
                "produced the required "
                f"{', '.join(hv_drc.get('control', {}).get('required_categories', []))} "
                "markers"
                if hv_drc.get("control", {}).get("passed")
                else "**FAILED to produce its markers**"
            )
            + ", and the composed GDS reports **"
            f"{hv_drc.get('hv_violation_count', 0)}** HV violations: "
            f"`{json.dumps(hv_drc.get('hv_violations', {})) or 'none'}`."
        )
        a("")
        a(
            f"Non-HV findings from the same run are reported, never gated "
            "here: "
            f"{hv_drc.get('non_hv_violation_count', 0)} markers across "
            "categories the curated deck either already reports or the "
            "generator geometry triggers independent of the thick-oxide "
            "change (full per-category counts in `hv-drc.json`). "
            f"Note: {HV_FIXUP_NOTE}"
        )
        a("")
    if erc is not None:
        a("### Supply/tie ERC on this exact GDS")
        a("")
        counts = erc.get("well_box_count", {})
        a(
            "The two specs `layout/bin/run-erc-supply-flow.sh` invokes, "
            "run here against the exact composed GDS (sha256 "
            f"`{erc.get('gds_sha256', '')[:16]}…`). Their `ties[]` carry "
            "absolute well boxes of the pre-thick-oxide GDS, so both were "
            "re-derived from this GDS's merged 64/20 region -- "
            f"{counts.get('VDD', 0)} PMOS-body wells on `VDD`, "
            f"{counts.get('VSS', 0)} PNP base tubs on `VSS` "
            "(boxes in `erc-verdict.json`; derived specs in the artifact "
            "store). Gated with `erc_supply_record`'s own item-11 gate:"
        )
        a("")
        a("| run | verdict | detail |")
        a("| --- | --- | --- |")
        for kind, label in (
            ("supply", "supply spec"),
            ("negative_control", "swapped-tie control"),
        ):
            entry = erc.get(kind, {})
            a(
                f"| {label} | {'**PASS**' if entry.get('passed') else '**FAIL**'} | "
                f"`erc_status` {entry.get('erc_status')}, "
                f"{entry.get('finding_count')} findings, exit "
                f"{entry.get('exit')}"
                + (
                    "; " + "; ".join(entry.get("reasons", []))
                    if entry.get("reasons")
                    else ""
                )
                + " |"
            )
        a("")
    a("## Schematic inter-block nets: drawn vs. labelled only")
    a("")
    a(
        "The table above counts this flow's own routing declaration. This "
        "one counts what issue #62 actually asks for: every node of "
        "design/bandgap_core.sch (+ design/error_amp.sch) that joins devices "
        "in different blocks, and whether drawn metal joins **all** the "
        "blocks the schematic says it reaches. "
        "Every one of these nodes is *expressible*: MOS gates are contactable "
        "(layout/generator-notes.md#mos-gate-note), the resistor blocks "
        "carry the schematic's own flavour "
        "(layout/generator-notes.md#res-flavor-note), and -- new in this "
        "increment -- a hop that met1 has no corridor for can escape onto "
        "met2 (layout/generator-notes.md#met2-escape-note). A row that is "
        "not `drawn` would therefore be "
        "this flow's own router failing on a floorplan that can express the "
        "node, not a capability being waited on."
    )
    a("")
    a("| schematic net | reaches (blocks) | joined by drawn metal | not drawn | status |")
    a("| --- | --- | --- | --- | --- |")
    for row in coverage:
        a(
            f"| `{row['net']}` | {', '.join(f'`{b}`' for b in row['blocks'])} | "
            f"{', '.join(f'`{b}`' for b in row['joined']) or '--'} | "
            f"{', '.join(f'`{b}`' for b in row['missing']) or '--'} | "
            f"**{row['status']}** |"
        )
    a("")
    a(
        f"**{len(fully_drawn)} of {len(coverage)} schematic inter-block nets "
        "are fully drawn.** Criterion 1 is scored PARTIAL, not MET, whenever "
        "that count is short"
        + (" -- it is not short here." if full_connectivity else ".")
        + " `VSS` reaches four blocks here, not the seven "
        "an earlier record listed: the three resistor blocks' `res_high_po` "
        "bulk terminals are on this node in the schematic and now resolve "
        "to the same real, drawn `VSS` net the rest of the row does "
        "(SUBSTRATE_NET_NOTE) -- but `res_array` draws no bulk-terminal pad "
        "inside those three blocks, so there is nothing for this router to "
        "target and counting them as routing targets would be scoring "
        "against an impossible bar rather than a missed one."
    )
    a("")
    a("## Promoted top-level pins")
    a("")
    a(
        f"`klt gen-compose` labelled {len(labelled_pins)}/"
        f"{len(inner_compose.get('pins', []))} requested `pins[]` ports; "
        f"`klt extract` promoted **{pin_count}** top-level pins "
        "(the #15 skeleton promoted `pin_count: 0`)."
    )
    a("")
    a("| net | port | labelled |")
    a("| --- | --- | --- |")
    for pin in inner_compose.get("pins", []):
        a(
            f"| `{pin['net']}` | {pin['block']}.{pin['port']} | "
            f"{'yes' if pin.get('labelled') else 'no'} |"
        )
    a("")
    a(
        "Four labels the previous records carried are **gone** from this "
        "list, and their absence is one of this increment's two substantive "
        "changes: `TRIM_A`, `TRIM_B`, `TRIM_A_CODE_0` and `TRIM_B_CODE_0`. "
        f"{INTERNAL_NODE_LABEL_NOTE}"
    )
    a("")
    a("### DR-002 trim-ladder taps (documented, not pinned)")
    a("")
    a(
        "Every code the drawn metal option can select, with the divider-leg "
        "length it yields. Each tap is located and validated against the "
        "block's own reported ports every run -- a count-constant change "
        "fails the flow loudly here rather than silently mislabelling a tap "
        "-- and the lengths below are computed from the tap index, not "
        "asserted, so the table *is* the demonstration that the ladder runs "
        "downward: code -k yields exactly `spec - k` um. Taps are reported "
        "into this record instead of into `pins[]` for the reason above."
    )
    a("")
    a(
        f"Codes outside DR-002's certified 0..-{N_R2_TRIM_CODES} range are "
        "drawn (the ladder is a metal option, so its physical taps exist "
        "whether or not a code is certified) and are marked "
        "**out-of-certified-range** below. "
        "`spec/decision-records/DR-002-trim-network-scoping.md` certifies the "
        "operating point over 0..-16 only; issue #46 and "
        "`sim/trim-range-monotonicity/` are the corner evidence for the "
        "boundary. Selecting one of the flagged taps is out of spec, not a "
        "wider trim range."
    )
    a("")
    a("| DR-002 code | leg A port | leg B port | leg length | certified |")
    a("| --- | --- | --- | --- | --- |")
    for tap in trim_taps:
        a(
            f"| `{tap['code']:d}` | {tap['block']}.{tap['ports']['A']} | "
            f"{tap['block']}.{tap['ports']['B']} | {tap['leg_um']:.0f} um | "
            f"{'yes' if tap['certified'] else '**no -- out of certified range**'} |"
        )
    a("")
    a("### Drawn vs. specified R2 leg length")
    a("")
    a(
        "The divider legs are the one place where the layout's own geometry "
        "constants can disagree with design/bandgap_core.sch's `CORE_PARAMS` "
        "without anything else in this flow noticing -- `klt lvs` can only "
        "report a resistor's *value*, and only once the two sides pair at "
        "all, which they did not until the nineteenth increment. This row "
        "states the comparison in the units the schematic itself specifies, "
        "unconditionally, from this flow's own constants. **It is a gated "
        "condition** (`r2_leg_length_matches`), not merely a reported one, "
        "since issue #91."
    )
    a("")
    a("| quantity | value |")
    a("| --- | --- |")
    a(
        f"| `res_r2` coarse leg (drawn) | {r2_length['coarse_um']:.0f} um "
        f"({N_R2_COARSE} x {R_LSEG_UM:.0f} um) |"
    )
    a(
        f"| `res_trim` fine leg at code 0 (drawn) | "
        f"{r2_length['trim_um']:.0f} um ({N_R2_TRIM_UNITS} x "
        f"{R_LSEG_TRIM_UM:.1f} um) |"
    )
    a(f"| **total drawn** | **{r2_length['drawn_um']:.0f} um** |")
    a(
        f"| schematic `L = r_lseg*n_r2 + r_lseg_trim*n_r2_trim` | "
        f"{r2_length['spec_um']:.0f} um |"
    )
    a(f"| delta | {r2_length['delta_um']:+.0f} um |")
    a(
        f"| effective DR-002 trim code | "
        f"**{r2_length['effective_trim_code']:+d}** |"
    )
    a("")
    if r2_length["matches"]:
        a(f"**How this came to be a gated row.** {RES_TRIM_LENGTH_NOTE}")
    else:
        a(
            "**REGRESSION.** The drawn leg no longer reproduces the "
            "schematic's specified length, and the flow's "
            "`r2_leg_length_matches` gate has failed on it. "
            f"{RES_TRIM_LENGTH_NOTE}"
        )
    a("")
    a("## Results")
    a("")
    a("| Stage | Status | Detail |")
    a("| --- | --- | --- |")
    a(
        f"| met1 routing | {'routed' if not unrouted else 'partial'} | "
        f"nets={len(met1_routes)}, unrouted={len(unrouted)}, "
        f"drawn-short conflicts={len(met1_conflicts)}, "
        f"split routed nodes={len(met1_split_routed)} |"
    )
    a(f"| DRC | {drc.get('status')} | violation_count={drc.get('violation_count')} |")
    a(
        f"| met2 DRC (this repo's own) | {met2_drc.get('status')} | "
        f"violation_count={met2_drc.get('violation_count')}, "
        f"via1 cuts={met2_drc.get('counts', {}).get('via1_cuts')}, "
        f"met2 polygons={met2_drc.get('counts', {}).get('met2_polygons')} |"
    )
    if hv_drc is not None:
        a(
            f"| HV DRC (PDK source deck, FEOL on) | "
            f"{hv_drc.get('status')} | HV violations="
            f"{hv_drc.get('hv_violation_count')}, non-HV markers="
            f"{hv_drc.get('non_hv_violation_count')}, control "
            f"{'passed' if hv_drc.get('control', {}).get('passed') else 'FAILED'} |"
        )
    if flavour is not None:
        a(
            f"| MOS flavour (raw PDK-bound extract) | "
            f"{'bound' if flavour.get('clean') else 'MISMATCH'} | "
            f"observed={json.dumps(flavour.get('observed', {}))} vs "
            f"expected={json.dumps(flavour.get('expected', {}))}, "
            f"unexpected={json.dumps(flavour.get('unexpected_mos_models', {}))} |"
        )
    if erc is not None:
        a(
            f"| supply/tie ERC (this repo's own) | "
            f"{'clean' if erc.get('clean') else 'FAIL'} | "
            f"wells VDD/VSS="
            f"{erc.get('well_box_count', {}).get('VDD')}/"
            f"{erc.get('well_box_count', {}).get('VSS')}, negative control "
            f"{'flagged every well' if erc.get('negative_control', {}).get('passed') else 'FAILED'} |"
        )
    a(
        f"| extract | ok | device_count={extract.get('device_count')}, "
        f"device_counts={json.dumps(device_counts)}, pin_count={pin_count} |"
    )
    a(
        f"| LVS | {lvs.get('status')} | mismatch_count="
        f"{lvs.get('mismatch_count')} |"
    )
    if not drc_clean:
        a("")
        a("### DRC violations")
        a("")
        for v in drc.get("violations", [])[:50]:
            a(f"- {v}")
    a("")
    a("### Extracted device classes vs. the #15 skeleton")
    a("")
    a("| class | this record | #15 skeleton |")
    a("| --- | --- | --- |")
    a(f"| `pnp` | {device_counts.get('pnp', 0)} | 0 |")
    a(f"| `nfet` | {device_counts.get('nfet', 0)} | 0 |")
    a(f"| `pfet` | {device_counts.get('pfet', 0)} | 68 |")
    a(f"| `{RES_CLASS}` | {device_counts.get(RES_CLASS, 0)} | 67 (as `res_generic_po`) |")
    a(f"| promoted pins | {pin_count} | 0 |")
    a("")
    a("### LVS mismatch analysis")
    a("")
    a("| run | `combine_devices` | status | mismatches |")
    a("| --- | --- | --- | --- |")
    for label, response in (
        ("combined", lvs_combined),
        ("uncombined", lvs_plain),
    ):
        detail = response.get("error") or response.get("mismatch_count")
        a(
            f"| {label} | {response.get('combine_devices')} | "
            f"{response.get('status')} | {detail} |"
        )
    a("")
    if lvs_combined.get("status") == "error":
        a(
            "The combined run **aborted inside KLayout**: "
            f"`{lvs_combined.get('error')}`. `klt lvs` propagates that as an "
            "unhandled traceback rather than its documented error envelope, "
            "so the scoreboard above reads the uncombined run. Filed as "
            "friction; nothing about the layout changes either way."
        )
        a("")
    lvs_counts = lvs.get("counts", {})
    lvs_nets = lvs_counts.get("nets", {})
    lvs_devices = lvs_counts.get("devices", {})
    lvs_pins = lvs_counts.get("pins", {})
    a("| | layout | reference | matched |")
    a("| --- | --- | --- | --- |")
    for label, block in (
        ("nets", lvs_nets),
        ("devices", lvs_devices),
        ("pins", lvs_pins),
    ):
        a(
            f"| {label} | {block.get('layout')} | {block.get('reference')} | "
            f"{block.get('matched')} |"
        )
    a("")
    lines.extend(lvs_findings(lvs, extract, amp_census))
    a("")
    a("### Changes in earlier layout records")
    a("")
    a(
        "- **The R2 divider legs draw the length the schematic specifies.** "
        f"{RES_TRIM_LENGTH_NOTE}"
    )
    a(
        "- **Every schematic inter-block node is now joined across every "
        "block it reaches.** Through the seventeenth increment, "
        "`D1`/`GDRV`/`VSS` were split in the layout where the reference has "
        "one node, and PRs #75-#88 are an exhaustive negative-result "
        "sequence on every met1-side lever (search depth, channel-search "
        "window, row-0 margin, row-0 re-placement, a genuine 2D row split, "
        "and klayout-tools#454/#468's `metal2` role). The cause was never "
        "any of those: it was that sky130's curated deck had only one "
        "routing plane above the device pads, and this flow's own bussing "
        "already occupied it. Retired by 2AMLogic/klayout-tools#508 (merged "
        "via #511) plus the escape router built on it -- see \"The met2 "
        "escape plane\" above. `net.split` and `net.merged` are both **0** "
        "in that comparison; they were previously 10 and 3."
    )
    a(
        "- **The trim ladder's nodes no longer split R2A/R2B into unpairable "
        f"pieces.** {INTERNAL_NODE_LABEL_NOTE}"
    )
    a(
        "- **The substrate net is now real, drawn connectivity, not a "
        f"declaration.** {SUBSTRATE_NET_NOTE} No `hints.same_nets` entry is "
        "sent (`SUBSTRATE_SAME_NETS` is empty); the correspondence this "
        "flow previously had to *state* is now something `klt lvs` "
        "*discovers* from the drawn geometry on its own."
    )
    a(f"- **Array dummies are now correctly excluded from the comparison.** {DUMMY_DEVICE_NOTE}")
    a(
        "- **The resistor device-class arity mismatch is fixed, not just "
        f"diagnosed.** {RES_BULK_ARITY_NOTE}"
    )
    a(
        "- **The PNP `ae`/`pe`/`ne` transcription gap is fixed.** "
        f"{PNP_EMITTER_GEOMETRY_NOTE}"
    )
    a(
        "- **`res_high_po`'s per-instance head-resistance value gap is "
        "closed** (issue #108). The finding at "
        "layout/generator-notes.md#res-head-resistance-note still "
        "holds -- this flow's own multi-primitive R2A/R2B/R1 decomposition "
        "genuinely pays the fixed per-instance offset once per drawn "
        "primitive, not once per logical device -- but `reference.spice` "
        "previously stated design/bandgap_core.sch's single-device "
        "approximation (`380 + 325*L` once per leg), which is not what "
        "`klt lvs`'s own `combine_devices` sums the layout side to. This "
        "increment settles that transcription-convention question by "
        "stating the CHAINED value instead "
        "(layout/generator-notes.md#res-resize-note and "
        "reference.spice's own RESISTOR VALUE CONVENTION note), computed "
        "from the same real `sky130_fd_pr__res_high_po` model constants "
        "layout/generator-notes.md#res-head-resistance-note cites -- "
        "exactly reproducing what "
        "`combine_devices` sums the layout side to. Measured: `R1`/`R2A`/"
        "`R2B` all move from `device.property` mismatches to full matches, "
        "`mismatch_count` moving from 4 (pre-resize) to 1 in the issue #108 comparison."
    )
    a(
        "- **The R2 leg is drawn one coarse unit longer (issue #178).** "
        f"{RES_HEAD_SIZING_NOTE}"
    )
    a("")
    a("## Visual verification")
    a("")
    a("![routed overview](renders/overview.png)")
    a("")
    a("## What this record does NOT claim")
    a("")
    if full_connectivity:
        a(
            "- **Fully inter-block routed, but not on one plane.** All "
            f"{len(fully_drawn)}/{len(coverage)} schematic inter-block nets "
            "are joined across every block they reach -- and "
            f"{len(met2_hop_rows)} of the hops that get them there are drawn "
            "on met2, not met1. That plane's DRC rules are checked by "
            "`klt drc` itself (klayout-tools#513, merged via #515, started "
            "the set; `met2.area.1`, `m2.6`, is in it at the pinned "
            "0.8.0), and re-checked independently -- orphan vias "
            "(`via.4a_a`/`m2.4_a`) included -- by this repo's own "
            "`layout/bin/met2_drc.py` against the installed PDK's source "
            "rules. The connectivity itself is the extractor's, "
            "since klayout-tools#511 made met2 a level of the curated "
            "extraction deck's own graph."
        )
    else:
        a(
            "- **Not fully inter-block routed either.** "
            f"{len(fully_drawn)}/{len(coverage)} schematic inter-block nets "
            "are joined across every block they reach. The rest are "
            "*partial*, not absent: each is drawn between the blocks the "
            "router could reach and stops where it could not, which the "
            "coverage table names per row."
        )
    a(
        "- **The PNP devices are drawn geometry recognised by the deck, not "
        "vendor `pnp_05v5` cell instances.** `klt gen bjt_array` draws a "
        "matching-faithful floorplan from base layers by design (its own "
        "generator note says so), and since upstream klayout-tools#440 it "
        "draws sky130's bipolar marker and per-unit well tap itself -- which "
        "makes the geometry *extract* as `pnp`, not a SPICE-model-exact "
        "device. PR #64's local recognition overlay is retired here."
    )
    a(
        "- **Array dummies are excluded, and the substrate correspondence "
        "is real drawn connectivity -- both new this increment.** The "
        f"`pnp` and `{RES_CLASS}` counts above already exclude each "
        f"array's dummy edge units ({extract.get('dummy_devices_dropped', 0)} "
        "dropped this run); see \"Changes in earlier layout records\" above "
        "for both."
    )
    a("")
    a("## Provenance")
    a("")
    a(f"- Record ID: `{args.record_id}`")
    if gds_digest:
        a(f"- Composed GDS sha256: `{gds_digest}`")
    a(f"- `klt` version: `{klt_ver}` (pinned, see `layout/requirements.txt`)")
    a(
        "- KLayout engine version: "
        f"`{drc.get('provenance', {}).get('klayout_version')}`"
    )
    a(f"- Repo state: `{sha}` on `{branch}`" + (" (dirty)" if dirty else ""))
    a("")
    a("## Links")
    a("")
    a("- [`compose.request.json`](compose.request.json), [`compose.json`](compose.json)")
    a(
        "- [`drc.json`](drc.json), [`met2-drc.json`](met2-drc.json), "
        "[`extract.json`](extract.json), "
        "[`lvs.combined.json`](lvs.combined.json), [`lvs.json`](lvs.json)"
    )
    a(
        "- [`hv-drc.json`](hv-drc.json), [`flavour.json`](flavour.json), "
        "[`amp-terminal-census.json`](amp-terminal-census.json), "
        "[`erc.json`](erc.json), "
        "[`erc.negative-control.json`](erc.negative-control.json), "
        "[`erc-verdict.json`](erc-verdict.json), "
        "[`nwell-boxes.json`](nwell-boxes.json) -- the PDK-bound extract, "
        "the derived ERC specs and the FEOL deck copy live in the artifact "
        "store with the rest of the raw outputs"
    )
    a("- [`bus-summary.json`](bus-summary.json)")
    a(f"- [`{cell}.extract.spice`]({cell}.extract.spice), [`reference.spice`](reference.spice)")
    a(f"- [`{cell}.gds`]({cell}.gds)")
    a("- [`render.json`](render.json), [`renders/overview.png`](renders/overview.png)")
    a("")

    text = "\n".join(lines)
    (out_dir / "record.md").write_text(text)
    return RecordResult(
        text=text,
        drc_clean=drc_clean,
        within_budget=within_budget,
        full_scale_ladder=full_scale_ladder,
        r2_leg_matches=r2_length["matches"],
        all_classes=all_classes,
        pin_count=pin_count,
        flavour_clean=flavour_clean,
        hv_clean=hv_clean,
        erc_clean=erc_clean,
    )

