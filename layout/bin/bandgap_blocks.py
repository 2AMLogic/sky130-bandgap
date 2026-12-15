"""Schematic sizing and ordered block definitions for the routed bandgap floorplan."""

from __future__ import annotations

from typing import Any

from layout_common import (
    AMP_M_CC,
    MOS_VOLTAGE_FLAVOUR,
    N_R1,
    N_R2_COARSE,
    N_R2_TRIM_CODES,
    N_R2_TRIM_UNITS,
    R2_LEG_SPEC_UM,
    R_LSEG_TRIM_UM,
    R_LSEG_UM,
    SCH_N_R2,
)

# ---------------------------------------------------------------------------
# Schematic parameters, transcribed from design/bandgap_core.sch's CORE_PARAMS
# and design/error_amp.sch. Every block's generator params below are derived
# from these, so a schematic parameter change is a one-line edit here.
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
# own SU_PARAMS block and its eleven device cards (issue #285 drew the first
# six; issue #315 added DR-022's level flag). Until #285 the injector was
# drawn only as a schematic and the composed cell shipped without it, which
# is what made row 8e of design/block-characterization-report.md a
# by-construction FAIL and what made every post-layout row a measurement of
# a circuit the schematic rows do not describe. See
# layout/generator-notes.md#startup-injector-note.
# ---------------------------------------------------------------------------
#: MPC1/MPC2, the two-high PMOS reference fed *from* GDRV (`.param m_ref=1`,
#: W=1 L=20 each). Both are `pfet_g5v0d10v5` with their bulk on VDD. Since
#: DR-020 (issue #315) MPC2's gate is VSENSE, not its own drain, so the two
#: no longer form a diode-connected pair; they share one n-well with MFL
#: (below) as three units of one `mos_array`.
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
#: DR-022's level flag (issue #315), W=1 throughout and no multiplicity
#: parameter in the schematic, i.e. drawn 1:1. MFL (pfet, L=20) is the
#: always-on load of the VSENSE-gated ratioed inverter MFI; MFP/MFN (L=0.5)
#: restore its output FL to the full-swing flag FH; MNF (nfet, L=20) clamps
#: NG to VSS once FH is high.
SU_W_FLAG_UM = 1.0
SU_L_FLAG_LONG_UM = 20.0
SU_L_FLAG_UM = 0.5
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
    # --- design/startup_injector.sch (issue #285; level flag issue #315) ---
    # All injector blocks share row 3 with `amp_cc` rather than opening a
    # row of their own, and that is an AREA decision, not a routing one: row 3
    # is 63.38 um tall (amp_cc sets it) and, before #315, 102 um narrower than
    # the widest row, so blocks whose tallest is MNS's 48.82 um fit inside the
    # height the floorplan already pays for. A sixth row would have cost
    # ROW_MARGIN_UM + 48.82 um of new height across the cell's full width --
    # ~21,000 um^2, which lands the composed cell over DR-007's 80,000 um^2
    # budget. Widening one existing row costs ~4,000 um^2 instead. See
    # layout/generator-notes.md#startup-injector-note for the generator
    # choice and layout/generator-notes.md#startup-composed-note for what
    # drawing them changes about the evidence.
    #
    # The nine blocks declare one `cluster` so `place_blocks` separates them
    # by CLUSTER_MARGIN_UM instead of BLOCK_MARGIN_UM. At klt 0.10.0 the
    # eleven-device row was 387.55 um wide at the 16 um margin -- 128 um of
    # it the cluster's own eight gaps against 71.5 um of devices -- which is
    # over DR-007's budget on its own once #924 compacts row 0 (a 299.55 um
    # row 3 composes to 77,027 um^2 at the committed height). The cluster's
    # edge to `amp_cc` keeps BLOCK_MARGIN_UM.
    {
        "id": "su_clamp",
        "cluster": "startup_injector",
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
        "cluster": "startup_injector",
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
        "cluster": "startup_injector",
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
        # Three pfet W=1 L=20 units in one n-well, row-major bottom to top:
        # U0 = MPC1 (S=GDRV D=NC1 G=NC1), U1 = MPC2 (S=NC1 D=NG G=VOUT),
        # U2 = MFL (S=VDD D=FL G=VSS). Until issue #315 this was a
        # `diff_pair` whose comb bussed MPC1/MPC2's three nodes; DR-020 moved
        # MPC2's gate to VSENSE and DR-022 added MFL, which is a fourth node
        # on MPC2's 1 um device row -- more lanes than bus_mos_comb can pack
        # at MOS_LANE_PITCH_UM, and the exact refusal that floor exists to
        # raise. Every terminal is a contacted li1 pad instead
        # (`gate_contact`), reached by the general router exactly like the
        # injector's other single-device blocks; the shared guard ring is
        # the n-well tap (bulk) of all three. NC1 is routed as a net of this
        # block alone and deliberately left unlabelled.
        "id": "su_ref",
        "cluster": "startup_injector",
        "row": 3,
        "generator": "mos_array",
        "params": {
            "w_um": SU_W_REF_UM,
            "l_um": SU_L_REF_UM,
            "rows": 3,
            "cols": 1,
            "dummy": 0,
            "topology": "array",
            "flavor": "pfet",
            "voltage_flavor": MOS_VOLTAGE_FLAVOUR,
            "gate_contact": True,
            "add_guard_ring": True,
            "ring_gap_side": "W",
            "ring_gap_um": 2.0,
        },
        "matched_group_label": "MPC1/MPC2 (two-high PMOS reference, fed from "
        "GDRV; MPC2 gated by VOUT since DR-020) + MFL (level-flag load)",
        "real_target": f"m_ref={M_SU_REF}, W={SU_W_REF_UM:.0f} "
        f"L={SU_L_REF_UM:.0f} each (design/startup_injector.sch); drawn 1:1 "
        "as three units of one pfet array sharing an n-well -- U0 MPC1, "
        "U1 MPC2, U2 MFL. Same unit device, same bulk (VDD), no matching "
        "claim between them: since DR-020 the two halves of the reference "
        "are not a diode-connected pair, so #285's `diff_pair` had nothing "
        "left to match. NC1 is the node between MPC1's drain/gate and MPC2's "
        "source and never leaves this block",
    },
    {
        "id": "su_flag_in",
        "cluster": "startup_injector",
        "row": 3,
        "generator": "mos_array",
        "params": {
            "w_um": SU_W_FLAG_UM,
            "l_um": SU_L_FLAG_UM,
            "rows": 1,
            "cols": 1,
            "dummy": 0,
            "flavor": "nfet",
            "voltage_flavor": MOS_VOLTAGE_FLAVOUR,
            "gate_contact": True,
        },
        "matched_group_label": "MFI (level-flag ratioed-inverter NMOS)",
        "real_target": f"W={SU_W_FLAG_UM:.0f} L={SU_L_FLAG_UM:.1f} "
        "(design/startup_injector.sch); drawn 1:1 as a single unit device "
        "(D=FL G=VOUT S=VSS). MFI and MFN share this W/L and nothing else, "
        "and are drawn as two single-unit blocks rather than one two-unit "
        "array: a 1x2 array interleaves their S/D pads (S D S D) on one row "
        "and leaves FL and VSS as unescapable interior pads 0.4 um apart, "
        "while a 2x1 stack puts MFI's VSENSE gate exit between MFN's and "
        "its own VSS source exits, cutting the VSS link in two",
    },
    {
        "id": "su_flag_inv",
        "cluster": "startup_injector",
        "row": 3,
        "generator": "mos_array",
        "params": {
            "w_um": SU_W_FLAG_UM,
            "l_um": SU_L_FLAG_UM,
            "rows": 1,
            "cols": 1,
            "dummy": 0,
            "flavor": "nfet",
            "voltage_flavor": MOS_VOLTAGE_FLAVOUR,
            "gate_contact": True,
        },
        "matched_group_label": "MFN (level-flag restoring-inverter NMOS)",
        "real_target": f"W={SU_W_FLAG_UM:.0f} L={SU_L_FLAG_UM:.1f} "
        "(design/startup_injector.sch); drawn 1:1 as a single unit device "
        "(D=FH G=FL S=VSS) -- the NMOS half of the restoring inverter whose "
        "PMOS half is `su_flag_restore`; see `su_flag_in` for why the two "
        "flag NMOS halves are not one array",
    },
    {
        "id": "su_flag_restore",
        "cluster": "startup_injector",
        "row": 3,
        "generator": "mos_array",
        "params": {
            "w_um": SU_W_FLAG_UM,
            "l_um": SU_L_FLAG_UM,
            "rows": 1,
            "cols": 1,
            "dummy": 0,
            "flavor": "pfet",
            "voltage_flavor": MOS_VOLTAGE_FLAVOUR,
            "gate_contact": True,
            "add_guard_ring": True,
            "ring_gap_side": "W",
            "ring_gap_um": 2.0,
        },
        "matched_group_label": "MFP (level-flag restoring-inverter PMOS)",
        "real_target": f"W={SU_W_FLAG_UM:.0f} L={SU_L_FLAG_UM:.1f} "
        "(design/startup_injector.sch); drawn 1:1 as a single pfet unit "
        "(D=FH G=FL S=VDD) in its own n-well -- the guard ring is that "
        "well's tap, i.e. the bulk terminal the reference states on VDD",
    },
    {
        "id": "su_nf",
        "cluster": "startup_injector",
        "row": 3,
        "generator": "mos_array",
        "params": {
            "w_um": SU_W_FLAG_UM,
            "l_um": SU_L_FLAG_LONG_UM,
            "rows": 1,
            "cols": 1,
            "dummy": 0,
            "flavor": "nfet",
            "voltage_flavor": MOS_VOLTAGE_FLAVOUR,
            "gate_contact": True,
        },
        "matched_group_label": "MNF (level-flag NG clamp NMOS, DR-022)",
        "real_target": f"W={SU_W_FLAG_UM:.0f} L={SU_L_FLAG_LONG_UM:.0f} "
        "(design/startup_injector.sch); drawn 1:1 as a single unit device "
        "(D=NG G=FH S=VSS) -- it pairs with nothing else in the cell",
    },
    {
        "id": "su_inj",
        "cluster": "startup_injector",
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
