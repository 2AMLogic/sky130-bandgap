#!/usr/bin/env python3
"""layout/bin/gen_bandgap_routed.py -- issue #62: route the bandgap-core
floorplan skeleton to real inter-block connectivity, extract it, and LVS it
against the xschem-derived reference netlist.

Standard library only (matches sim/bin/corner-run.py's and
layout/bin/render-record.py's convention). Invoked by
layout/bin/run-bandgap-routed-flow.sh, which supplies
--out-dir/--record-id/--klt/--pdk-variant the same way
run-bandgap-floorplan-flow.sh used to invoke gen_bandgap_floorplan.py.

This is the routed successor to gen_bandgap_floorplan.py, the #15
placement-only DRC flow this one supersedes, removed in #217 (#215) -- its
one historical record is left in place as append-only evidence. Relative to
that skeleton, this flow draws real inter-block metal (met1, escaping to
met2 where met1 congestion forces it -- see
layout/generator-notes.md#met2-escape-note), draws and
busses each matched device group (resistor ladders, MOS combs, PNP arrays --
see MET1_BUS_NOTE / layout/generator-notes.md#mos-gate-note), promotes
gate-only and trim-tap nodes
through top-level pins, and runs `klt extract` + `klt lvs` against the
xschem-derived reference netlist, recording the result rather than skipping
it as not-yet-meaningful.

The `*_NOTE` constants the record interpolates (SUBSTRATE_NET_NOTE,
DUMMY_DEVICE_NOTE, INTERNAL_NODE_LABEL_NOTE, RES_TRIM_LENGTH_NOTE,
RES_BULK_ARITY_NOTE, RES_HEAD_SIZING_NOTE, MCC_AREA_UM2_NOTE,
PNP_EMITTER_GEOMETRY_NOTE, HV_FIXUP_NOTE) each carry the inline rationale
for one specific design or tool-capability decision. They live in
`routed_record.py` next to the renderer that reads them -- their only
reader since issue #227 moved Step 10 out, although until issue #781 they
stayed here and `routed_record.py` imported them back. The notes the record
cites by name without interpolating are anchored sections in
`layout/generator-notes.md` instead (issue #552).

`layout/matching-plan.md` is the single source of truth for this flow's
design history -- every increment since issue #62 (device recognition,
metal planes, resistor/PNP LVS-model transcription fixes, trim-ladder
resizes, and the current disclosed-mismatch state) is recorded there, in
more depth and kept current, rather than duplicated here.

The verification gates, the thick-oxide legality overlay and the DRC/ERC
runners `main()` calls once the cell is composed live in `routed_gates.py`
since issue #799: the label-collision, split-node, met2, MOS-flavour,
HV-DRC, supply-ERC and amp-terminal-census gates, and `flow_gate()`, the
named-condition composition that is this flow's exit status. They moved out
as a pure relocation -- no gate condition, overlay geometry or written
record changed -- and read the block table as an argument (`blocks=BLOCKS`)
the same way `routed_record.py` does.

The routed flow's import graph is strictly acyclic (issue #384, completed
by issue #781, and with the routing layer split in two by issue #818;
`layout/tests/test_import_graph.py` keeps it so):

                          +-> routed_gates -----------------------------+
    layout_common <-------+-> routed_record ----------------------------+-> gen_bandgap_routed
                          +-> bus_routing -> inter_block_routing -------+

Each module imports only from the modules below it. So this module
imports `render_record` and the gates at the top of the module rather than
deferring them inside `main()`, neither `routed_record.py` nor
`routed_gates.py` ever imports this one back, and the one thing both still
need from here -- `BLOCKS` -- reaches them as `render_record(blocks=BLOCKS)`
and `run_hv_drc(..., blocks=BLOCKS)`. The sizing constants that `BLOCKS`
draws and the record also states (`R_LSEG_UM`, `R_LSEG_TRIM_UM`,
`N_R2_TRIM_CODES`, `AMP_M_CC`, the `SCH_*` leg specification) live in
`layout_common.py` beside `N_R1`/`N_R2_COARSE`/`N_R2_TRIM_UNITS`, for the
same reason.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from inter_block_routing import build_bus_overlay  # noqa: E402
from layout_common import (  # noqa: E402
    AMP_M_CC,
    N_R1,
    N_R2_COARSE,
    N_R2_TRIM_CODES,
    N_R2_TRIM_UNITS,
    R2_LEG_SPEC_UM,
    RING_MARGIN_UM,
    R_LSEG_TRIM_UM,
    R_LSEG_UM,
    SCH_N_R2,
    klt_gen,
    run_klt_json,
    write_synthetic_gen_report,
)
from routed_gates import (  # noqa: E402
    MOS_VOLTAGE_FLAVOUR,
    assert_no_merged_pin_names,
    build_hv_fixup_overlay,
    check_amp_terminal_census,
    check_mos_flavour,
    expected_mos_fingers,
    flow_gate,
    run_hv_drc,
    run_met2_drc,
    run_pdk_bound_extract,
    run_supply_erc,
    sha256_of,
    split_routed_nets,
)
from routed_record import render_record  # noqa: E402

# ---------------------------------------------------------------------------
# Floorplan geometry constants (um)
# ---------------------------------------------------------------------------

BLOCK_MARGIN_UM = 16.0  # clearance between blocks placed side by side in a row
ROW_MARGIN_UM = 22.0  # clearance between stacked rows
RING_WIDTH_UM = 2.0
RING_CONTACTS_PER_SIDE = 8
ROUTE_WIDTH_UM = 0.5

# ---------------------------------------------------------------------------
# Schematic parameters, transcribed from design/bandgap_core.sch's CORE_PARAMS
# and design/error_amp.sch. Every block's generator params below are derived
# from these, so a schematic parameter change is a one-line edit here.
#
# The exceptions are the constants routed_record.py states as well:
# R_LSEG_UM, R_LSEG_TRIM_UM, N_R2_TRIM_CODES, SCH_* and R2_LEG_SPEC_UM
# (the R2 leg specification) and AMP_M_CC live in layout_common.py beside
# N_R1/N_R2_COARSE/N_R2_TRIM_UNITS, and RES_CLASS, which only the record
# reads, lives in routed_record.py -- neither may import this module
# (issue #781).
# ---------------------------------------------------------------------------
N_PNP_CTAT = 8
N_PNP_PTAT = 8
#: The sky130 poly-resistor flavour design/bandgap_core.sch specifies
#: (`sky130_fd_pr__res_high_po`), as the `klt gen res_array` `flavor` param
#: names it and as the extraction deck's `ResistorDevice.name` reports it.
RES_FLAVOR = "high"
R_W_UM = 1.0
M_OUT = 2
#: Halved 16 -> 8 by issue #170 (DR-008 Option B): design/error_amp.sch's
#: `.param amp_m_in=8` -- the amp's own PSRR-band margin increase that
#: absorbs the routed layout's measured -4.05 dB post-layout PSRR shift
#: (DR-008). Smaller input pair means less capacitive loading on D1/D2,
#: which raises the amplifier's own non-dominant-pole frequency and with it
#: psrr_band_min at every schematic-level PVT corner (62.6-66.7 dB baseline
#: -> 70.2-81.5 dB); see error_amp.sch's own header for the full rationale
#: and the levers that were tried and empirically rejected first.
AMP_M_IN = 8
AMP_M_NMIRR = 4
AMP_M_PMIRR = 8

# ---------------------------------------------------------------------------
# Startup-injector parameters, transcribed from design/startup_injector.sch's
# own SU_PARAMS block and its six device cards (issue #285). Until this
# increment the injector was drawn only as a schematic and the composed cell
# shipped without it, which is what made row 8e of
# design/block-characterization-report.md a by-construction FAIL and what
# made every post-layout row a measurement of a circuit the schematic rows do
# not describe. See layout/generator-notes.md#startup-injector-note.
# ---------------------------------------------------------------------------
#: MPC1/MPC2, the two-high diode-connected PMOS reference fed *from* GDRV
#: (`.param m_ref=1`, W=1 L=20 each). Both are `pfet_g5v0d10v5` with their
#: bulk on VDD, so they are one matched pair in one n-well -- exactly the
#: shape `klt gen diff_pair` draws, and the only injector devices that pair
#: at all (every other one has its own W/L).
SU_W_REF_UM = 1.0
SU_L_REF_UM = 20.0
M_SU_REF = 1
#: MNS, the sense NMOS whose gate is the core's own VOUT (`.param
#: m_sense=1`, W=48 L=0.5).
SU_W_SENSE_UM = 48.0
SU_L_SENSE_UM = 0.5
M_SU_SENSE = 1
#: MNI, the injector NMOS that evicts the degenerate state by pulling GDRV
#: down (`.param m_inj=1`, W=10 L=0.5).
SU_W_INJ_UM = 10.0
SU_L_INJ_UM = 0.5
M_SU_INJ = 1
#: MNC, the railed-branch clamp (issue #52; `.param m_clamp=1`, W=4 L=1).
SU_W_CLAMP_UM = 4.0
SU_L_CLAMP_UM = 1.0
M_SU_CLAMP = 1
#: QS, the diode-connected PNP that references MNS's release threshold to a
#: VBE (`.param m_pnp=8`) -- the same `pnp_05v5_W0p68L0p68` unit device the
#: core's CTAT array uses, at the same 8-unit count, so it is drawn with the
#: identical `bjt_array` params as `pnp_ctat`.
N_PNP_SU = 8

# ---------------------------------------------------------------------------
# Block definitions. Each maps to one `klt gen` call. `row` groups blocks into
# stacked bands; blocks within a row are placed left-to-right in the order
# listed. Relative to gen_bandgap_floorplan.py's BLOCKS this list differs in
# exactly three ways, each of them load-bearing for this issue:
#
#   * `res_r2` is at its real full-length count (96 coarse units, still 10
#     rows; with `res_trim`'s 40 fine units that is the schematic's 250
#     um/leg, the issue #106/#112-repartitioned sizing -- was 92 coarse
#     units before, and 100 coarse units/270 um-leg before that (issue
#     #99/#108), same 10-row fold every time).
#   * every guard/collector ring is back **on**, each with a routing opening
#     (upstream klayout-tools#441's `ring_gap_side`), retiring the PR #64
#     trade-off recorded in layout/matching-plan.md Section 5a.
#   * each block declares the intra-block `bus` its matched group needs, drawn
#     on met1 (MET1_BUS_NOTE). A block with no `bus` entry is one whose units
#     cannot be bussed at all today -- every MOS group, for the gate-contact
#     reason in layout/generator-notes.md#mos-gate-note.
# ---------------------------------------------------------------------------
BLOCKS: list[dict[str, Any]] = [
    {
        "id": "pnp_ctat",
        "row": 0,
        "align": "bottom",
        "generator": "bjt_array",
        "params": {
            "emitter_um": 0.68,
            "rows": 2,
            "cols": 4,
            "dummy": 1,
            "ratio": 8,
            "topology": "common_centroid",
            "add_collector_ring": True,
            "ring_gap_side": "N",
            "ring_gap_um": 2.0,
        },
        "bus": {"kind": "bjt_parallel", "nets": {"_E": "VA", "_B": "VSS"}},
        "matched_group_label": "Q1 (CTAT PNP, small unit W0p68L0p68)",
        "real_target": f"m={N_PNP_CTAT} sky130_fd_pr__pnp_05v5_W0p68L0p68 "
        "(design/bandgap_core.sch); drawn 1:1 (8 real units, 2x4 "
        "common-centroid)",
    },
    {
        "id": "res_r2",
        "row": 0,
        "generator": "res_array",
        "params": {
            "length_um": R_LSEG_UM,
            "width_um": R_W_UM,
            "spacing_um": 0.5,
            "flavor": RES_FLAVOR,
            "num": 2 * N_R2_COARSE,
            "dummy": 2,
            # Kept at 10 (unchanged from the pre-resize 100-unit count),
            # empirically re-verified against both the issue #108 resize's
            # 92-unit count and (this increment, issue #112) the 96-unit
            # count DR-002's r_lseg_trim revision forces, rather than
            # re-derived from a divisibility rule each time. `res_array`'s
            # `rows` fold (2AMLogic/klayout-tools#415/#418) does NOT require
            # an exact divisor of `num` -- klt happily folds a remainder into
            # a shorter last row -- but this repo's OWN `bus_res_series`
            # (below), which draws the fold-TURN met1 jumper at each row
            # boundary as a hand-routed corner hop, is not guaranteed
            # fold-shape-agnostic: at the 92-unit count, re-running the full
            # routed flow at every divisor of 92 (2, 4, 23, 46) put the
            # composed cell over the 50,000 um^2 budget in every case, and a
            # scan of nearby non-divisor counts found two (9, 11) where a
            # subset of leg-1 fold-turn hops fail to route (bus-summary.json's
            # `res_r2.links` reports `"routed": false`), splitting R2B's
            # series chain and taking `klt lvs`'s `mismatch_count` from 1 to
            # 15-18 -- a real connectivity defect, not a value mismatch. 10
            # was re-verified clean at 92 (issue #108) and, this increment,
            # re-verified again at the new 96-unit count: all 94 fold-turn
            # links route with zero failures, zero drawn-short conflicts,
            # DRC clean, and `mismatch_count=1` (just the deliberately-
            # undrawn MMCC); the composed cell lands at 45,968 um^2, matching
            # every prior increment's figure exactly (the 4 extra coarse
            # units' length is offset by the fine ladder's 40 units each
            # shrinking 0.5 um). See
            # layout/generator-notes.md#res-resize-note for why N_R2_COARSE
            # first moved (issue #99/#108) and
            # layout/generator-notes.md#res-trim-lsb-note for why it
            # moved again (issue #106/#112).
            "rows": 10,
        },
        "bus": {"kind": "res_series", "legs": 2},
        "matched_group_label": "R2A/R2B interdigitated ladder (K = R2/R1 divider)",
        "real_target": f"{N_R2_COARSE} coarse {R_LSEG_UM:.0f}um segments PER "
        f"LEG x 2 legs = {2 * N_R2_COARSE} total = "
        f"{R_LSEG_UM * N_R2_COARSE:.0f} um/leg, the coarse part of "
        f"design/bandgap_core.sch's {R2_LEG_SPEC_UM:.0f} um "
        f"(`r_lseg*n_r2` at n_r2={SCH_N_R2}); the remaining "
        f"{R_LSEG_TRIM_UM * N_R2_TRIM_UNITS:.0f} um is `res_trim`'s fine "
        "ladder, so the trim taps subtract from the specified length instead "
        "of adding to it (issue #91). The skeleton's 16-unit reduction is "
        "closed by `res_array`'s `rows` fold parameter "
        "(2AMLogic/klayout-tools#415, merged via #418)",
    },
    {
        "id": "res_trim",
        "row": 0,
        "align": "top",
        "generator": "res_array",
        "params": {
            "length_um": R_LSEG_TRIM_UM,
            "width_um": R_W_UM,
            "spacing_um": 0.5,
            "flavor": RES_FLAVOR,
            "num": 2 * N_R2_TRIM_UNITS,
            "dummy": 2,
            "rows": 4,
        },
        "bus": {"kind": "res_series", "legs": 2},
        "matched_group_label": "Downward-only trim ladder taps (both legs)",
        "real_target": f"{N_R2_TRIM_UNITS} fine {R_LSEG_TRIM_UM:.1f}um units "
        f"PER LEG x 2 legs = {2 * N_R2_TRIM_UNITS} unit taps, the fine part "
        f"of the same {R2_LEG_SPEC_UM:.0f} um leg -- code 0 puts all "
        f"{N_R2_TRIM_UNITS} in circuit and code -k skips k of them, so the "
        f"ladder spans 0..-{N_R2_TRIM_UNITS} of which DR-002 certifies "
        f"0..-{N_R2_TRIM_CODES} (design/bandgap_core.sch CORE_PARAMS, "
        "DR-002); drawn 1:1",
    },
    {
        "id": "res_r1",
        "row": 0,
        "align": "top",
        "generator": "res_array",
        "params": {
            "length_um": R_LSEG_UM,
            "width_um": R_W_UM,
            "spacing_um": 0.5,
            "flavor": RES_FLAVOR,
            "num": N_R1,
            "dummy": 2,
            "rows": 1,
        },
        "bus": {"kind": "res_series", "legs": 1},
        "matched_group_label": "R1 (dVBE-to-current leg)",
        "real_target": f"n_r1={N_R1} unit segments (design/bandgap_core.sch); "
        "drawn 1:1",
    },
    {
        "id": "pnp_ptat",
        "row": 0,
        "align": "bottom",
        "generator": "bjt_array",
        "params": {
            "emitter_um": 3.40,
            "rows": 2,
            "cols": 4,
            "dummy": 1,
            "ratio": 8,
            "topology": "common_centroid",
            "add_collector_ring": True,
            "ring_gap_side": "N",
            "ring_gap_um": 2.0,
        },
        "bus": {"kind": "bjt_parallel", "nets": {"_E": "VBQ", "_B": "VSS"}},
        "matched_group_label": "Q2 (PTAT PNP, large unit W3p40L3p40)",
        "real_target": f"m={N_PNP_PTAT} sky130_fd_pr__pnp_05v5_W3p40L3p40 "
        "(design/bandgap_core.sch); drawn 1:1 (8 real units, 2x4 "
        "common-centroid)",
    },
    {
        "id": "core_mirror",
        "row": 1,
        "generator": "diff_pair",
        "params": {
            "w_um": 8.0,
            "l_um": 2.0,
            "splits": M_OUT,
            "flavor": "pfet",
            "voltage_flavor": MOS_VOLTAGE_FLAVOUR,
            "mirror": True,
            "add_guard_ring": True,
            "ring_gap_side": "W",
            "ring_gap_um": 2.0,
        },
        "bus": {
            "kind": "mos_comb",
            "spine_side": "W",
            "nets": [
                {"net": "VDD",
                 "terminals": [("MPOUT", "source"), ("MPAMP", "source")]},
                {"net": "GDRV",
                 "terminals": [("MPOUT", "gate"), ("MPAMP", "gate")]},
                {"net": "TAIL", "terminals": [("MPAMP", "drain")]},
                {"net": "VOUT", "terminals": [("MPOUT", "drain")]}
            ],
        },
        "matched_group_label": "MPOUT/MPAMP (core PMOS output/bias mirror)",
        "real_target": f"m_out=m_ampbias={M_OUT}, W=8 L=2 "
        "(design/bandgap_core.sch); drawn 1:1",
    },
    {
        "id": "amp_input_pair",
        "row": 1,
        "generator": "diff_pair",
        "params": {
            "w_um": 20.0,
            "l_um": 10.0,
            "splits": AMP_M_IN,
            "flavor": "pfet",
            "voltage_flavor": MOS_VOLTAGE_FLAVOUR,
            "mirror": False,
            "add_guard_ring": True,
            "ring_gap_side": "W",
            "ring_gap_um": 2.0,
        },
        "bus": {
            "kind": "mos_comb",
            "spine_side": "W",
            "nets": [
                {"net": "D1", "terminals": [("MP1", "drain")]},
                {"net": "D2", "terminals": [("MP2", "drain")]},
                {"net": "VB", "terminals": [("MP1", "gate")]},
                {"net": "VA", "terminals": [("MP2", "gate")]},
                {"net": "TAIL",
                 "terminals": [("MP1", "source"), ("MP2", "source")]}
            ],
        },
        "matched_group_label": "MP1/MP2 (amp PMOS input pair)",
        "real_target": f"amp_m_in={AMP_M_IN}, W=20 L=10 "
        "(design/error_amp.sch); drawn 1:1 -- the dominant mismatch "
        "contributor per layout/matching-plan.md Section 1",
    },
    {
        "id": "amp_nload",
        "row": 1,
        "generator": "diff_pair",
        "params": {
            "w_um": 8.0,
            "l_um": 20.0,
            "splits": AMP_M_NMIRR,
            "flavor": "nfet",
            "voltage_flavor": MOS_VOLTAGE_FLAVOUR,
            "mirror": True,
            "add_guard_ring": True,
            "ring_gap_side": "W",
            "ring_gap_um": 2.0,
        },
        "bus": {
            "kind": "mos_comb",
            "spine_side": "E",
            "nets": [
                {"net": "D1",
                 "terminals": [("MN1", "drain"), ("MN1", "gate")]},
                {"net": "D2",
                 "terminals": [("MN2", "drain"), ("MN2", "gate")]},
                {"net": "VSS",
                 "terminals": [("MN1", "source"), ("MN2", "source")]}
            ],
        },
        "matched_group_label": "MN1/MN2 (amp NMOS diode loads)",
        "real_target": f"amp_m_nmirr={AMP_M_NMIRR}, W=8 L=20 "
        "(design/error_amp.sch); drawn 1:1",
    },
    {
        "id": "amp_pmirr",
        "row": 2,
        "generator": "diff_pair",
        "params": {
            "w_um": 6.0,
            "l_um": 20.0,
            "splits": AMP_M_PMIRR,
            "flavor": "pfet",
            "voltage_flavor": MOS_VOLTAGE_FLAVOUR,
            "mirror": True,
            "add_guard_ring": True,
            "ring_gap_side": "W",
            "ring_gap_um": 2.0,
        },
        "bus": {
            "kind": "mos_comb",
            "spine_side": "W",
            "nets": [
                {"net": "GDRV", "terminals": [("MP4", "drain")]},
                {"net": "PN",
                 "terminals": [("MP3", "drain"), ("MP3", "gate"),
                               ("MP4", "gate")]},
                {"net": "VDD",
                 "terminals": [("MP3", "source"), ("MP4", "source")]}
            ],
        },
        "matched_group_label": "MP3/MP4 (amp PMOS mirror)",
        "real_target": f"amp_m_pmirr={AMP_M_PMIRR}, W=6 L=20 "
        "(design/error_amp.sch); drawn 1:1",
    },
    {
        "id": "amp_nmirr",
        "row": 2,
        "generator": "diff_pair",
        "params": {
            "w_um": 8.0,
            "l_um": 20.0,
            "splits": AMP_M_NMIRR,
            "flavor": "nfet",
            "voltage_flavor": MOS_VOLTAGE_FLAVOUR,
            "mirror": True,
            "add_guard_ring": True,
            "ring_gap_side": "W",
            "ring_gap_um": 2.0,
        },
        "bus": {
            "kind": "mos_comb",
            "spine_side": "E",
            "nets": [
                {"net": "GDRV", "terminals": [("MN3", "drain")]},
                {"net": "PN", "terminals": [("MN4", "drain")]},
                {"net": "D1", "terminals": [("MN3", "gate")]},
                {"net": "D2", "terminals": [("MN4", "gate")]},
                {"net": "VSS",
                 "terminals": [("MN3", "source"), ("MN4", "source")]}
            ],
        },
        "matched_group_label": "MN3/MN4 (amp NMOS mirror outputs)",
        "real_target": f"amp_m_nmirr={AMP_M_NMIRR}, W=8 L=20 "
        "(design/error_amp.sch); drawn 1:1",
    },
    # --- design/startup_injector.sch (issue #285) ---------------------------
    # All five injector blocks share row 3 with `amp_cc` rather than opening a
    # row of their own, and that is an AREA decision, not a routing one: row 3
    # is 63.38 um tall (amp_cc sets it) and 102 um narrower than the widest
    # row, so five blocks whose tallest is MNS's 48.82 um fit inside the
    # height the floorplan already pays for. A sixth row would have cost
    # ROW_MARGIN_UM + 48.82 um of new height across the cell's full width --
    # ~21,000 um^2, which lands the composed cell over DR-007's 80,000 um^2
    # budget. Widening one existing row costs ~4,000 um^2 instead. See
    # layout/generator-notes.md#startup-injector-note for the generator
    # choice and layout/generator-notes.md#startup-composed-note for what
    # drawing them changes about the evidence.
    {
        "id": "su_clamp",
        "row": 3,
        "align": "bottom",
        "generator": "mos_array",
        "params": {
            "w_um": SU_W_CLAMP_UM,
            "l_um": SU_L_CLAMP_UM,
            "rows": 1,
            "cols": 1,
            "dummy": 0,
            "flavor": "nfet",
            "voltage_flavor": MOS_VOLTAGE_FLAVOUR,
            "gate_contact": True,
        },
        "matched_group_label": "MNC (railed-branch clamp NMOS, issue #52)",
        "real_target": f"m_clamp={M_SU_CLAMP}, W={SU_W_CLAMP_UM:.0f} "
        f"L={SU_L_CLAMP_UM:.0f} (design/startup_injector.sch); drawn 1:1 as "
        "a single unit device -- it pairs with nothing else in the cell",
    },
    {
        "id": "su_sense",
        "row": 3,
        "generator": "mos_array",
        "params": {
            "w_um": SU_W_SENSE_UM,
            "l_um": SU_L_SENSE_UM,
            "rows": 1,
            "cols": 1,
            "dummy": 0,
            "flavor": "nfet",
            "voltage_flavor": MOS_VOLTAGE_FLAVOUR,
            "gate_contact": True,
        },
        "matched_group_label": "MNS (VBE-referenced sense NMOS)",
        "real_target": f"m_sense={M_SU_SENSE}, W={SU_W_SENSE_UM:.0f} "
        f"L={SU_L_SENSE_UM:.1f} (design/startup_injector.sch); drawn 1:1 as "
        "a single unit device, gate on the core's own VOUT (the schematic's "
        "VSENSE input)",
    },
    {
        "id": "pnp_su",
        "row": 3,
        "align": "bottom",
        "generator": "bjt_array",
        "params": {
            "emitter_um": 0.68,
            "rows": 2,
            "cols": 4,
            "dummy": 1,
            "ratio": 8,
            "topology": "common_centroid",
            "add_collector_ring": True,
            "ring_gap_side": "N",
            "ring_gap_um": 2.0,
        },
        "bus": {"kind": "bjt_parallel", "nets": {"_E": "NE", "_B": "VSS"}},
        "matched_group_label": "QS (startup threshold PNP, small unit "
        "W0p68L0p68)",
        "real_target": f"m_pnp={N_PNP_SU} sky130_fd_pr__pnp_05v5_W0p68L0p68 "
        "(design/startup_injector.sch); drawn 1:1 (8 real units, 2x4 "
        "common-centroid) -- the identical unit device and count as "
        "`pnp_ctat`, so it is drawn with identical params",
    },
    {
        "id": "su_ref",
        "row": 3,
        "generator": "diff_pair",
        "params": {
            "w_um": SU_W_REF_UM,
            "l_um": SU_L_REF_UM,
            "splits": M_SU_REF,
            "flavor": "pfet",
            "voltage_flavor": MOS_VOLTAGE_FLAVOUR,
            "mirror": True,
            "add_guard_ring": True,
            "ring_gap_side": "W",
            "ring_gap_um": 2.0,
        },
        "bus": {
            "kind": "mos_comb",
            "spine_side": "W",
            "nets": [
                {"net": "NC1",
                 "terminals": [("MPC1", "drain"), ("MPC1", "gate"),
                               ("MPC2", "source")]},
                {"net": "NG",
                 "terminals": [("MPC2", "drain"), ("MPC2", "gate")]},
                # GDRV last, so it is the node that also gets a spine-side
                # escape (it has the most partners off this block). At
                # `splits=1` each device is a single unit in a single device
                # row, so this block's three nodes never put more than two
                # lanes in the same 1 um row -- see the per-row dense rank in
                # bus_mos_comb and MOS_LANE_PITCH_UM.
                {"net": "GDRV", "terminals": [("MPC1", "source")]},
            ],
        },
        "matched_group_label": "MPC1/MPC2 (two-high diode-connected PMOS "
        "reference, fed from GDRV)",
        "real_target": f"m_ref={M_SU_REF}, W={SU_W_REF_UM:.0f} "
        f"L={SU_L_REF_UM:.0f} each (design/startup_injector.sch); drawn 1:1 "
        "-- the injector's only matched pair, and the only one of its six "
        "devices a `diff_pair` can express. NC1, the node between the two "
        "diodes, is entirely internal to this block and is drawn by its own "
        "intra-block comb",
    },
    {
        "id": "su_inj",
        "row": 3,
        "generator": "mos_array",
        "params": {
            "w_um": SU_W_INJ_UM,
            "l_um": SU_L_INJ_UM,
            "rows": 1,
            "cols": 1,
            "dummy": 0,
            "flavor": "nfet",
            "voltage_flavor": MOS_VOLTAGE_FLAVOUR,
            "gate_contact": True,
        },
        "matched_group_label": "MNI (degenerate-state eviction NMOS)",
        "real_target": f"m_inj={M_SU_INJ}, W={SU_W_INJ_UM:.0f} "
        f"L={SU_L_INJ_UM:.1f} (design/startup_injector.sch); drawn 1:1 as a "
        "single unit device",
    },
    {
        "id": "amp_cc",
        "row": 3,
        "generator": "diff_pair",
        "params": {
            "w_um": 30.0,
            "l_um": 20.0,
            "splits": AMP_M_CC // 2,
            "flavor": "pfet",
            "voltage_flavor": MOS_VOLTAGE_FLAVOUR,
            "mirror": True,
            "add_guard_ring": True,
            "ring_gap_side": "W",
            "ring_gap_um": 2.0,
        },
        "bus": {
            "kind": "mos_comb",
            "spine_side": "W",
            "nets": [
                {"net": "VDD",
                 "terminals": [("MCC_A", "drain"), ("MCC_A", "source"),
                               ("MCC_B", "drain"), ("MCC_B", "source")]},
                {"net": "GDRV",
                 "terminals": [("MCC_A", "gate"), ("MCC_B", "gate")]},
            ],
        },
        "matched_group_label": "MCC (amp Miller compensation cap, "
        "PMOS-as-capacitor)",
        "real_target": f"amp_m_cc={AMP_M_CC}, W=30 L=20 "
        "(design/error_amp.sch); drawn as two mult="
        f"{AMP_M_CC // 2} groups (`MCC_A`/`MCC_B`) tied identically to "
        "VDD (drain+source) and GDRV (gate) so `combine_devices` folds "
        f"them into the schematic's single m={AMP_M_CC} device -- see "
        "layout/generator-notes.md#mcc-mim-infeasible-note for why a "
        "`cap_mim` overlay (the "
        "operator's primary-path ruling on issue #62) cannot close this "
        "device instead",
    },
]

#: Empty since issue #62's fourteenth increment (see SUBSTRATE_NET_NOTE).
#: Through the thirteenth increment this named a `hints.same_nets`
#: declaration (`[["vsubs", "VSS"]]`) because sky130's curated deck
#: synthesized an undrawable `vsubs` net and no drawn shape could join it.
#: klayout-tools#495 (picked up at the fourteenth increment's `klt` pin
#: bump) resolves the deck's substrate identity to a real drawn tap when one
#: is present -- and this layout already draws one, wired to `VSS` -- so the
#: layout side no longer has a `vsubs` net at all. Leaving the stale
#: declaration in `hints.same_nets` after that pin bump is not a no-op: `klt
#: lvs` hard-errors with `hints.same_nets: layout net 'vsubs' not found`
#: instead of running, which is what shipping the pin bump without this
#: change produced (see this increment's own PR description for the
#: measurement). Kept as a named, typed constant (rather than deleted
#: outright) so a future floorplan revision that stops drawing every
#: substrate tap has an obvious place to reintroduce the declaration, with a
#: test that would catch the regression before a flow run does.
SUBSTRATE_SAME_NETS: list[list[str]] = []


# ---------------------------------------------------------------------------
# klt drivers
# ---------------------------------------------------------------------------
# run_klt_json() and klt_gen() live in layout_common.py (issue #169) --
# imported above.


def run_explicit_compose(
    klt: str,
    out_dir: Path,
    pdk: str,
    cell_name: str,
    block_ids: list[str],
    origins: dict[str, dict[str, float]],
    *,
    tag: str = "",
    extra_request: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Run one explicit-placement `klt gen-compose` pass and record it.

    The request both compose passes share (issue #804): every block in
    `block_ids` placed by `origins` under the "explicit" strategy, composed
    into `<cell_name>.gds`. Written as `compose<tag>.request.json` and the
    response as `compose<tag>.json`; `tag` is ".inner" for the routed inner
    pass and "" for the outer guard-ring pass. `extra_request` are further
    top-level request keys, inserted between `placement` and `options` --
    only the inner pass carries any (`connectivity`, `pins`, `routing`).

    Exit 3 is allowed: "partial success: `unrouted_nets[]` non-empty" is a
    result this flow records, and the split-node gate judges, rather than a
    crash. Resolves `run_klt_json` through this module's namespace, which
    is what the tests patch.
    """
    request = {
        "schema": "klt.gen_compose.request/1",
        "pdk": {"variant": pdk},
        "blocks": [
            {
                "id": bid,
                "generator_report": str((out_dir / f"{bid}.gen.json").resolve()),
            }
            for bid in block_ids
        ],
        "placement": {
            "strategy": "explicit",
            "order": block_ids,
            "origins_um": origins,
        },
        **(extra_request or {}),
        "options": {
            "cell_name": cell_name,
            "output": str((out_dir / f"{cell_name}.gds").resolve()),
        },
    }
    request_path = out_dir / f"compose{tag}.request.json"
    request_path.write_text(json.dumps(request, indent=2) + "\n")
    compose = run_klt_json(klt, "gen-compose", str(request_path), allow_exit=(0, 3))
    (out_dir / f"compose{tag}.json").write_text(json.dumps(compose, indent=2) + "\n")
    return compose


# ---------------------------------------------------------------------------
# Intra-block bussing / inter-block routing
# ---------------------------------------------------------------------------
# Moved to bus_routing.py (issue #221), whose inter-block half moved on to
# inter_block_routing.py (issue #818); see those docstrings for what moved.


# ---------------------------------------------------------------------------
# Placement
# ---------------------------------------------------------------------------
def place_blocks(
    blocks: list[dict[str, Any]], reports: dict[str, dict[str, Any]]
) -> dict[str, dict[str, float]]:
    """Compute an `origins_um` dict for `gen-compose`'s "explicit" strategy.

    Rows are stacked bottom-to-top in `row` order and each row's blocks are
    laid out left-to-right, **vertically centered on the row's own midline**
    rather than bottom-aligned. That centering is what makes an inter-block
    route feasible at all: `klt gen-compose` routes a west-facing `_S`/`_A`
    port to an east-facing `_D`/`_B` port through a single jog, and rejects
    the route outright when the jog would cross a third block's bbox. Rows
    are also spaced with a wide ROW_MARGIN_UM channel so a cross-row route
    has somewhere to go.

    Every number is derived from the blocks' own reported `bbox_um`, never a
    hardcoded coordinate -- so this recomputes correctly if a BLOCKS entry's
    params change.
    """
    rows: dict[int, list[str]] = {}
    alignments: dict[str, str] = {}
    for block in blocks:
        rows.setdefault(block["row"], []).append(block["id"])
        alignments[block["id"]] = block.get("align", "center")

    row_geometry: dict[int, dict[str, float]] = {}
    for row_index, ids in rows.items():
        width = sum(
            reports[bid]["bbox_um"]["x1"] - reports[bid]["bbox_um"]["x0"] for bid in ids
        )
        width += BLOCK_MARGIN_UM * (len(ids) - 1)
        height = max(
            reports[bid]["bbox_um"]["y1"] - reports[bid]["bbox_um"]["y0"] for bid in ids
        )
        row_geometry[row_index] = {"width": width, "height": height}

    overall_width = max(g["width"] for g in row_geometry.values())

    origins: dict[str, dict[str, float]] = {}
    y_cursor = 0.0
    for row_index in sorted(rows):
        ids = rows[row_index]
        row_width = row_geometry[row_index]["width"]
        row_height = row_geometry[row_index]["height"]
        x_cursor = (overall_width - row_width) / 2.0  # center this row
        for bid in ids:
            bbox = reports[bid]["bbox_um"]
            block_width = bbox["x1"] - bbox["x0"]
            block_height = bbox["y1"] - bbox["y0"]
            # Vertical alignment within the row's band. "center" (the
            # default) keeps a west/east port pair between two neighbours on
            # a short jog. "top"/"bottom" exist for one specific, load-bearing
            # reason: a `bjt_array`'s only ports face *north*, so a route into
            # one must descend onto the array from above -- which the router
            # only accepts when the other end's port sits at a y *above* the
            # array's top edge. Pushing the PNP arrays to the bottom of their
            # band and their partner resistor block to the top is what makes
            # that vertical approach legal instead of a rejected
            # plow-through-the-interior backbone.
            align = alignments.get(bid, "center")
            if align == "bottom":
                y_offset = y_cursor
            elif align == "top":
                y_offset = y_cursor + (row_height - block_height)
            else:
                y_offset = y_cursor + (row_height - block_height) / 2.0
            origins[bid] = {"x": x_cursor - bbox["x0"], "y": y_offset - bbox["y0"]}
            x_cursor += block_width + BLOCK_MARGIN_UM
        y_cursor += row_height + ROW_MARGIN_UM

    return origins


# ---------------------------------------------------------------------------
# Verification gates, thick-oxide legality overlay, DRC/ERC runners
# ---------------------------------------------------------------------------
# Moved to routed_gates.py (issue #799); see its docstring for what moved.


def compose_inner(
    klt: str,
    out_dir: Path,
    pdk: str,
    cell_name: str,
    block_ids: list[str],
    origins: dict[str, dict[str, float]],
) -> dict[str, Any]:
    """Compose the placed blocks plus the met1 bus/route overlay into one cell.

    `connectivity[]` is deliberately **empty**. PR #64 asked `gen-compose`'s
    router to draw the inter-block nets on li1 and used the router itself as
    the routability oracle; this increment draws them on met1 instead (see
    INTER_BLOCK_MET1), for two reasons that both bite at once:

    * a met1 wire crosses a block without touching the li1 pads inside it, so
      a net between non-adjacent blocks -- `VOUT`, the third leg of the VDD
      trunk -- becomes drawable at all; and
    * with the per-matched-group guard rings switched back on (upstream
      klayout-tools#441), the li1 router rejects every route to a non-tap
      port on a ringed block except through that block's single ring opening,
      so li1 routing and per-group rings remain effectively exclusive. On
      met1 the ring is simply a layer below.

    `pins[]` is deliberately **empty** too. The eight MOS-gate labels it used
    to carry are drawn metal now (klayout-tools#461): each of those nodes
    carries its own schematic name in the bus overlay, and a `pins[]` entry
    here would draw a *second* label on a pad the route already owns -- the
    exact `TAIL|VOUT` rename the label-collision gate
    (:func:`assert_no_merged_pin_names`) exists to catch. The trim ladder's
    read-only probe taps are the one remaining kind of nameable node, and
    they are deliberately NOT folded into `pins[]` either -- see
    INTERNAL_NODE_LABEL_NOTE and the record's own trim-tap table.

    Returns the compose response, as `run_explicit_compose` (issue #804)
    writes and runs it -- the same runner the outer guard-ring pass uses,
    with only these three inner-pass keys differing.
    """

    return run_explicit_compose(
        klt,
        out_dir,
        pdk,
        cell_name,
        block_ids,
        origins,
        tag=".inner",
        extra_request={
            "connectivity": [],
            "pins": [],
            "routing": {"layer_role": "metal", "width_um": ROUTE_WIDTH_UM},
        },
    )



# ---------------------------------------------------------------------------
# Record
# ---------------------------------------------------------------------------
def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-dir", required=True, type=Path)
    ap.add_argument("--record-id", required=True)
    ap.add_argument("--repo-root", required=True, type=Path)
    ap.add_argument("--klt", required=True)
    ap.add_argument("--pdk-variant", required=True)
    ap.add_argument("--reference", required=True, type=Path)
    args = ap.parse_args()

    out_dir: Path = args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    klt = args.klt
    pdk = args.pdk_variant
    cell = "bandgap_core_routed"

    # --- 1. Generate every matched-group block -------------------------------
    reports: dict[str, dict[str, Any]] = {}
    for block in BLOCKS:
        reports[block["id"]] = klt_gen(klt, pdk, out_dir, block)

    # --- 2. Place on an explicit 2D grid ------------------------------------
    # (PR #64's step 2 -- a `klt draw` PNP device-recognition overlay -- is
    # gone: 2AMLogic/klayout-tools#440 makes `klt gen bjt_array` draw sky130's
    # bipolar marker and each unit's well tap itself, so the workaround is
    # retired rather than carried. The PNP device count below now comes from
    # the generator's own geometry.)
    origins = place_blocks(BLOCKS, reports)
    all_origins: dict[str, dict[str, float]] = dict(origins)

    # --- 3. Intra-block busses on met1 (MET1_BUS_NOTE) ----------------------
    bus_report, bus_summary = build_bus_overlay(
        klt, out_dir, reports[BLOCKS[0]["id"]]["pdk"], BLOCKS, reports, origins
    )
    overlays: dict[str, dict[str, Any]] = {"bus": bus_report}
    all_origins[bus_report["cell_name"]] = {"x": 0.0, "y": 0.0}

    # --- 3b. Thick-oxide legality overlay (issue #620) ---------------------
    # Drawn after the bus overlay so both sit at absolute floorplan
    # coordinates and are composed into the inner cell together. Not part
    # of the bus: these shapes carry no electrical node -- they are the
    # hvi/nwell/npc markers that make the generators' thick-oxide geometry
    # PDK-legal (HV_FIXUP_NOTE).
    hv_fixup_report = build_hv_fixup_overlay(
        klt, out_dir, reports[BLOCKS[0]["id"]]["pdk"], reports, origins, blocks=BLOCKS
    )
    overlays["hv_fixup"] = hv_fixup_report
    all_origins[hv_fixup_report["cell_name"]] = {"x": 0.0, "y": 0.0}

    # --- 4. Route the inner cell (blocks + overlays, no ring) ---------------
    # The cell-level guard ring is deliberately composed in a *second* pass
    # below rather than in this one. `klt gen-compose`'s obstacle check
    # treats every placed block's bbox as a routing obstacle, and a ring that
    # encloses the whole floorplan reports exactly that bbox -- so composing
    # it alongside the routed blocks vetoes every inter-block net ("backbone
    # crosses ... through unrelated block 'guard_ring_outer''s bbox"). Two
    # passes keep the ring and the routing compatible; the same two-pass
    # shape gen_bandgap_floorplan.py already used for its own inner/outer
    # composition.
    inner_cell = f"{cell}_inner"
    inner_ids = [b["id"] for b in BLOCKS] + [
        o["cell_name"] for o in overlays.values()
    ]
    inner_origins = {bid: all_origins[bid] for bid in inner_ids}
    inner_compose = compose_inner(
        klt,
        out_dir,
        pdk,
        inner_cell,
        inner_ids,
        inner_origins,
    )
    met1_routes = bus_summary["_inter_block"]
    met1_conflicts = bus_summary["_conflicts"]
    met1_components = bus_summary["_components"]
    met1_split_routed = split_routed_nets(met1_routes, met1_components)

    # A hand-written `generator_report` for the routed inner cell so the
    # second pass can place it: `gen-compose`'s own response already carries
    # everything the contract needs from a block (`cell_name`, `gds_path`,
    # `bbox_um`) except `ports[]`, which the outer pass never routes to.
    write_synthetic_gen_report(
        out_dir,
        generator="gen-compose",
        cell_name=inner_compose["cell_name"],
        gds_path=inner_compose["gds_path"],
        pdk=inner_compose["pdk"],
        bbox_um=inner_compose["bbox_um"],
    )
    content_bbox = inner_compose["bbox_um"]

    # --- 5. Guard ring, sized/centered on the composed content --------------
    content_width = content_bbox["x1"] - content_bbox["x0"]
    content_height = content_bbox["y1"] - content_bbox["y0"]
    inner_width_um = content_width + 2 * RING_MARGIN_UM
    inner_height_um = content_height + 2 * RING_MARGIN_UM
    ring_report = klt_gen(
        klt,
        pdk,
        out_dir,
        {
            "id": "guard_ring_outer",
            "generator": "guard_ring",
            "params": {
                "inner_width_um": inner_width_um,
                "inner_height_um": inner_height_um,
                "ring_width_um": RING_WIDTH_UM,
                "contacts_per_side": RING_CONTACTS_PER_SIDE,
                "add_well": False,
            },
        },
    )
    ring_bbox = ring_report["bbox_um"]
    all_origins["guard_ring_outer"] = {
        "x": (content_bbox["x0"] + content_bbox["x1"]) / 2.0
        - (ring_bbox["x0"] + ring_bbox["x1"]) / 2.0,
        "y": (content_bbox["y0"] + content_bbox["y1"]) / 2.0
        - (ring_bbox["y0"] + ring_bbox["y1"]) / 2.0,
    }

    compose = run_explicit_compose(
        klt,
        out_dir,
        pdk,
        cell,
        [inner_cell, "guard_ring_outer"],
        {
            inner_cell: {"x": 0.0, "y": 0.0},
            "guard_ring_outer": all_origins["guard_ring_outer"],
        },
    )

    # --- 6. DRC -------------------------------------------------------------
    drc = run_klt_json(
        klt, "drc", compose["gds_path"], "--deck", "sky130", allow_exit=(0, 3)
    )
    (out_dir / "drc.json").write_text(json.dumps(drc, indent=2) + "\n")

    # --- 6b. met2 DRC: independent cross-check plus orphan-via detection --
    # `klt drc --deck sky130` above has met2/via1 rules at the pinned
    # klayout-tools==0.8.0, `met2.area.1` (`m2.6`) included -- but is laxer
    # on enclosure than this module (a fully covered via can pass it and
    # fail here) and passes an orphan via1 cut clean; the escape plane is
    # this flow's own hand-drawn geometry. This module re-checks the full
    # sky130A source-deck rule set independently, enclosure at the stricter
    # 0.085 um on every edge (plus the orphan-via
    # `via.4a_a`/`m2.4_a` checks) so the escape plane's evidence never
    # depends on the curated deck alone. See
    # layout/generator-notes.md#met2-escape-note and layout/bin/met2_drc.py.
    met2_drc = run_met2_drc(klt, Path(compose["gds_path"]), cell, out_dir)

    # --- 6c. HV DRC on the pinned PDK's own source deck (issue #620) --------
    # The curated deck above carries no hvi/npc/nwell rule, so it is silent
    # about the one thing thick-oxide geometry must satisfy. This runs the
    # PDK's source deck with FEOL enabled and gates on the HV rule group,
    # with the raw injector NMOS as the failing enclosure control. Gated:
    # a 5 V device that violates its own oxide rules is not a 5 V device.
    hv_drc = run_hv_drc(klt, compose["gds_path"], out_dir, pdk, blocks=BLOCKS)

    # --- 7. Extract ---------------------------------------------------------
    extract = run_klt_json(
        klt,
        "extract",
        compose["gds_path"],
        "--deck",
        "sky130",
        "--top",
        cell,
        "-o",
        str(out_dir / f"{cell}.extract.spice"),
    )
    (out_dir / "extract.json").write_text(json.dumps(extract, indent=2) + "\n")

    # Label-collision proof, the pin-label counterpart of the drawn-short
    # proof above. The drawn-short check reasons about met1 *rectangles*; a
    # pin label collides through the pad underneath instead, so it is invisible
    # there and to DRC. Any `A|B` net name in the extracted netlist means two
    # labels landed on one net, i.e. the layout asserted that two schematic
    # nodes are the same node. Gated, never warned.
    merged_pin_names = assert_no_merged_pin_names(
        out_dir / f"{cell}.extract.spice"
    )

    # --- 7b. PDK-bound extraction + flavour gate (issue #620) ---------------
    # A second, separate extraction (`--pdk`), whose raw X cards name the
    # PDK wrapper each device bound -- the one place the oxide flavour is
    # observable. Every schematic MOS finger must bind to the 5 V wrapper
    # of its polarity; a single thin-oxide card among correct ones fails.
    # The curated extraction above stays the LVS input, unchanged.
    pdk_netlist_text, pdk_extract = run_pdk_bound_extract(
        klt, compose["gds_path"], cell, out_dir, cell
    )
    expected_fingers = expected_mos_fingers(args.reference.read_text())
    flavour = check_mos_flavour(pdk_netlist_text, expected_fingers)
    flavour["expected_source"] = str(args.reference)
    flavour["extract"] = {
        "device_count": pdk_extract.get("device_count"),
        "device_counts": pdk_extract.get("device_counts"),
    }
    (out_dir / "flavour.json").write_text(json.dumps(flavour, indent=2) + "\n")
    amp_census = check_amp_terminal_census(pdk_netlist_text)
    (out_dir / "amp-terminal-census.json").write_text(
        json.dumps(amp_census, indent=2) + "\n"
    )

    # --- 7c. Supply/tie ERC on this exact GDS (issue #620) ------------------
    # The two specs run-erc-supply-flow.sh invokes, with the well boxes
    # this GDS draws (the committed spec's boxes describe the pre-HVI
    # GDS). Gated with erc_supply_record's own item-11 gate, negative
    # control included.
    erc = run_supply_erc(
        klt,
        compose["gds_path"],
        out_dir,
        args.repo_root,
        reports,
        origins,
        blocks=BLOCKS,
    )

    # --- 8. LVS against the xschem-derived reference ------------------------
    # Run it twice, and record both: `options.combine_devices` is what makes
    # the drawn busses above pay off (it folds the layout's series ladder
    # segments and parallel array units into the lumped devices the schematic
    # states, on both sides), but KLayout's own `Netlist.combine_devices()`
    # can abort on a bipolar array -- "Internal error: Terminal still
    # connected after removing device in device combination" -- and `klt lvs`
    # propagates that as an unhandled traceback rather than its documented
    # error envelope. Recording the uncombined run alongside it means a
    # future upstream fix changes a number in the record instead of
    # resurrecting a flow that stopped running.
    reference_name = "reference.spice"
    (out_dir / reference_name).write_text(args.reference.read_text())

    def run_lvs(tag: str, combine: bool, from_netlist: bool = False) -> dict[str, Any]:
        # The pre-extracted (`from_netlist`) shape reads the once-per-primitive
        # `{cell}.extract.spice` and deliberately does NOT name `layout.deck`.
        # Naming the deck here would make `klt lvs` apply the resistor
        # `fixed_offset_ohm` correction once per post-combine device instead
        # (klayout-tools#559/#585/#586 via #583/#587). Measured under all four
        # accounting variants by layout/bin/measure_fixed_offset_variants.py:
        # doing so is a REGRESSION here, `mismatch_count` 1 -> 4 and
        # `devices.matched` 15 -> 12, because `reference.spice` states the
        # CHAINED value this flow's own multi-primitive decomposition sums to
        # (issue #108) -- and because DR-003 ratified, with independent
        # real-SPICE evidence, that the chained array physically pays the
        # head/end resistance once per separately-contacted instance, so the
        # once-per-device value would state a resistance the fabricated cell
        # does not have. See
        # layout/generator-notes.md#res-head-resistance-note, DR-003 and
        # layout/matching-plan.md Section 7z.
        layout_spec: dict[str, Any] = (
            {"netlist": f"{cell}.extract.spice", "top": cell}
            if from_netlist
            else {"file": f"{cell}.gds", "deck": "sky130", "top": cell}
        )
        request = {
            "schema": "klt.lvs.request/1",
            "engine": "klayout",
            "layout": layout_spec,
            "reference": {"netlist": reference_name, "top": "bandgap_core"},
            "hints": {"same_nets": SUBSTRATE_SAME_NETS},
            "options": {"combine_devices": combine},
        }
        request_path = out_dir / f"lvs{tag}.request.json"
        request_path.write_text(json.dumps(request, indent=2) + "\n")
        try:
            response = run_klt_json(klt, "lvs", str(request_path), allow_exit=(0, 3))
        except RuntimeError as exc:
            response = {
                "status": "error",
                "mismatch_count": None,
                "error": str(exc).splitlines()[-1],
                "combine_devices": combine,
            }
        response.setdefault("combine_devices", combine)
        (out_dir / f"lvs{tag}.json").write_text(json.dumps(response, indent=2) + "\n")
        return response

    # The combined run reads the *already written* extracted netlist rather
    # than re-extracting inline. Same netlist either way, but KLayout's
    # `Netlist.combine_devices()` aborts ("Internal error: Terminal still
    # connected after removing device in device combination", terminal `E`)
    # on the inline-extracted form of this cell, while the identical netlist
    # round-tripped through SPICE combines cleanly -- so the SPICE form is
    # the one that can actually be compared. Filed as friction.
    lvs_combined = run_lvs(".combined", True, from_netlist=True)
    if lvs_combined.get("status") == "error":
        lvs_combined = run_lvs(".combined", True)
    lvs_plain = run_lvs("", False)
    lvs = lvs_combined if lvs_combined.get("status") != "error" else lvs_plain

    # --- 9. Render ----------------------------------------------------------
    render = run_klt_json(
        klt,
        "render",
        compose["gds_path"],
        "-o",
        str(out_dir / "renders"),
        "--width",
        "1600",
        "--height",
        "900",
    )
    (out_dir / "render.json").write_text(json.dumps(render, indent=2) + "\n")

    # --- 10. Record ---------------------------------------------------------
    record = render_record(
        args=args,
        cell=cell,
        klt=klt,
        out_dir=out_dir,
        compose=compose,
        drc=drc,
        met2_drc=met2_drc,
        extract=extract,
        lvs=lvs,
        lvs_combined=lvs_combined,
        lvs_plain=lvs_plain,
        inner_compose=inner_compose,
        met1_routes=met1_routes,
        met1_conflicts=met1_conflicts,
        met1_components=met1_components,
        met1_split_routed=met1_split_routed,
        merged_pin_names=merged_pin_names,
        blocks=BLOCKS,
        reports=reports,
        bus_summary=bus_summary,
        gds_digest=sha256_of(compose["gds_path"]),
        flavour=flavour,
        hv_drc=hv_drc,
        erc=erc,
        amp_census=amp_census,
    )
    print(record.text)

    # The flow's own gate: DRC must be clean, the ladder must be at full
    # scale *and* draw the leg length design/bandgap_core.sch specifies
    # (issue #91), every device class must extract, and pins must be
    # promoted.
    # LVS-clean is NOT gated here. Nothing upstream blocks it any more (the
    # MOS-gate gap layout/generator-notes.md#mos-gate-note once did);
    # `lvs_clean` is simply not wired into the exit status, so a budget-only
    # regression stays distinguishable from an LVS regression, and the record
    # above states the verdict `klt lvs` did report explicitly rather than
    # silently passing.
    # The drawn-short check IS gated: a met1 rectangle of one node touching
    # another node's is a short, and a short that reads as connectivity is
    # exactly the false evidence this flow must never produce. So is the
    # label-collision check, which catches the same failure arriving through a
    # pad rather than through metal (see assert_no_merged_pin_names). So is
    # the split-node check, the inverse of the drawn-short one: a node this
    # router reports as fully routed whose metal is still in two pieces (see
    # split_routed_nets).
    # Issue #620 adds three gates: every MOS finger must bind its 5 V
    # wrapper (flavour), the HV rule group must be clean on the composed
    # GDS with a failing control (hv_drc), and the supply/tie ERC must
    # pass on this exact GDS (erc).
    gate = flow_gate(
        drc_clean=record.drc_clean,
        within_budget=record.within_budget,
        full_scale_ladder=record.full_scale_ladder,
        r2_leg_matches=record.r2_leg_matches,
        all_classes=record.all_classes,
        pin_count=record.pin_count,
        met1_conflicts=met1_conflicts,
        merged_pin_names=merged_pin_names,
        split_routed=met1_split_routed,
        met2_drc_clean=met2_drc.get("status") == "clean",
        mos_flavour_clean=flavour["clean"],
        hv_drc_clean=hv_drc["clean"],
        erc_supply_clean=erc["clean"],
        amp_terminals_named=amp_census["clean"],
    )
    failed = [name for name, passed in gate.items() if not passed]
    if failed:
        print(
            "gen_bandgap_routed.py: FAILED gate conditions: " + ", ".join(failed),
            file=sys.stderr,
        )
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
