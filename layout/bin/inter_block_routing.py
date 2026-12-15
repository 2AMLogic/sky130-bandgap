#!/usr/bin/env python3
"""layout/bin/inter_block_routing.py -- issue #818: the inter-block routing
layer, split out of `bus_routing.py` (issue #221 had moved both routing
layers into that file together out of `gen_bandgap_routed.py`; since issue
#847 the intra-block bussing is `intra_block_bussing.py` and
`bus_routing.py` keeps only the guarded met1/met2 hop, channel and chain
primitives). Pure move, verbatim (including comments) apart from the two
inline duplications the same issue removed -- a route-scoring block
`build_bus_overlay` carried twice, now `_score_routes` -- with no behavior
change: the drawn geometry and `bus-summary.json` are byte-identical.

What lives here, bottom to top:

* the schematic-to-block netlist declarations -- `INTER_BLOCK_MET1` (every
  inter-block node the flow draws on met1, most-constrained-first) and
  `BLOCK_INTERNAL_COMB_NETS` (the comb nodes that correctly have no route)
  -- with the terminal constructors that build them (`bulk_terminal`,
  `mos_comb`, `mos_unit`) and the router's two tuning constants
  (`BLOCK_ESCAPE_UM`, `ROUTE_ORDER_PASSES`);
* the per-net router: `route_inter_block_nets` and `_route_one_net`, which
  resolve each declared terminal to a pad, a trunk or a comb escape
  (`_candidate_assignments` enumerates the choice) and draw the node with
  `bus_routing._draw_chain`;
* the rip-up-and-reroute repair pass, `_repair_unrouted_hops` /
  `_replay_tail`;
* `build_bus_overlay`, the whole-cell order search the generator calls:
  every declared intra-block bus plus every inter-block net into one
  `klt draw` overlay cell, each pass scored by `_score_routes`.

`build_bus_overlay` is the only symbol `gen_bandgap_routed.py` calls from
here (`route_inter_block_nets`, though one of the span's two originally
named entry points, is called only from within `build_bus_overlay`).

Imports only the standard library, `met1_bus`, `layout_common`
(`INTER_BLOCK_MET1`'s sizing constants and `trim_tap_port`, the schematic
coverage scoring, `MET1_BUS_NOTE`) and the two routing layers below it --
`bus_routing` (the chain primitives) and `intra_block_bussing` (the
per-block bussing `build_bus_overlay` draws first) -- never the generator,
the record or the gates (`layout/tests/test_import_graph.py` keeps it so).
"""

from __future__ import annotations

import itertools
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import met1_bus  # noqa: E402  -- local module, resolved from this script's dir
from bus_routing import (  # noqa: E402
    _chain_orders,
    _draw_chain,
    free_channels,
)
from intra_block_bussing import (  # noqa: E402
    RES_LANE_OFFSET_UM,
    _draw_intra_block_busses,
    _ports_by_name,
)
from layout_common import (  # noqa: E402
    MET1_BUS_NOTE,
    N_R1,
    N_R2_COARSE,
    schematic_net_coverage,
    trim_tap_port,
)


#: How far outside a block's own bbox (um) an inter-block route's escape stub
#: lands. Must clear the fold-turn lanes `bus_res_series` draws just outside a
#: folded array, and stay well inside the BLOCK_MARGIN_UM placement channel.
BLOCK_ESCAPE_UM = 4.0
#: How many rip-up-and-reorder passes the inter-block router gets before it
#: reports whatever it has. Each pass is a full redraw from scratch. Lower
#: than the 40 an earlier increment used: each pass now searches candidate
#: assignments and chain orders as well as paths, so a pass is much more
#: thorough and far fewer of them are worth paying for.
ROUTE_ORDER_PASSES = 14


#: A `diff_pair`'s guard ring carries the block's bulk tie -- an n-well tap on
#: a pfet group (klayout-tools#421's fix gates the well tie on
#: `flavor == "pfet"`) and a p-substrate tap on an nfet group -- and reports it
#: as `TAP_N`/`TAP_S`/`TAP_E` on li1. The reference netlist puts every MOS
#: bulk terminal on a supply (`... VDD VDD pfet` / `... VSS VSS nfet`), so
#: leaving these unconnected is not a neutral omission: it leaves each group's
#: bulk as an anonymous floating net in the extracted netlist. They are
#: contactable ordinary li1 pads -- nothing about
#: layout/generator-notes.md#mos-gate-note applies -- and are drawn from
#: this increment on.
#:
#: All three taps are offered as *candidates*, not just `TAP_S`. Pinning every
#: block to its south tap was the previous increment's choice ("it faces the
#: free band below each row"), and it is what left `VDD` two hops short: from
#: `core_mirror.TAP_S`, at the bottom edge of a 8 x 19 um block, the only ways
#: out cross that block's own comb escape stubs, and from `amp_pmirr.TAP_S` the
#: south tap of `amp_input_pair` is on the far side of the whole input pair.
#: Both blocks have taps that are *not* boxed in -- their north taps face the
#: free band the amp PMOS mirror already routes along, and `core_mirror.TAP_E`
#: sits 1.6 um clear of that block's own VDD comb escape row -- so which tap
#: to take is a routing choice like any other and belongs to the candidate
#: search, not to this table. The search takes `TAP_N` on both, and `VDD`
#: routes end to end; every PMOS bulk then extracts onto `VDD` instead of onto
#: an anonymous floating net, which is what `klt lvs` needs before it can seed
#: any correspondence at all (issue #72). Cost: `bulk` terminals lose their
#: fixed position and join the `_candidate_assignments` enumeration.
BULK_TAP_PORTS = ("TAP_S", "TAP_N", "TAP_E")


def bulk_terminal(block: str) -> dict[str, Any]:
    """The guard-ring bulk tap of one MOS group, as a supply-net terminal.

    No escape stub: unlike a resistor row-end, a ring tap already sits on the
    block's outer edge facing open floorplan, so the general router can leave
    from the pad itself.
    """
    return {"block": block, "ports": list(BULK_TAP_PORTS), "escape": False}


def mos_comb(block: str, net: str) -> dict[str, Any]:
    """One INTER_BLOCK_MET1 terminal naming the off-block connection point of
    a MOS block's already-drawn comb for `net` (see :func:`bus_mos_comb`).

    A MOS terminal is no longer a single pad. Every finger of the schematic
    device is bussed inside its own block, so what the inter-block router has
    to reach is that comb's spine -- one point per node per block, already on
    met1, with no via and no pad claim of its own.
    """
    return {"block": block, "comb": (block, net)}


def mos_unit(
    block: str,
    terminal: str,
    escape: bool = True,
    unit: int = 0,
    escape_dir: str | None = None,
) -> dict[str, Any]:
    """One INTER_BLOCK_MET1 terminal naming a single-unit `mos_array` block's
    own source/drain/gate pad -- the startup injector's MNS/MNI/MNC (issue
    #285, layout/generator-notes.md#startup-injector-note) and, since issue
    #315, every level-flag device and the MPC1/MPC2 reference.

    A one-unit array has nothing to bus, so unlike :func:`mos_comb` there is
    no spine to reach: the generator's `U0_S`/`U0_D`/`U0_G` pads *are* the
    node's only geometry, and each is a plain li1 pad the general router vias
    down to. `gate_contact` in the block's own params is what makes `U0_G`
    one of them rather than the bare poly a `diff_pair` reports
    (layout/generator-notes.md#mos-gate-note). `unit` selects which unit of a
    multi-unit array (`U<unit>_...`, row-major bottom to top) the terminal is
    on; the block table's `real_target` states which schematic device each
    unit is.
    """
    suffix = {"drain": "D", "source": "S", "gate": "G"}[terminal]
    terminal_spec: dict[str, Any] = {
        "block": block, "port": f"U{unit}_{suffix}", "escape": escape,
    }
    if escape_dir is not None:
        # Which way the escape stub leaves. Unset, the resolver picks the
        # nearer block edge (west for a west-half pad, east for an east-half
        # one), which for a `mos_array` gate pad -- always at the block's
        # centre x -- is a floating-point coin flip between the two. Set it
        # where a centre pad's partners all lie one way (issue #315's level
        # flag: VOUT reaches every MFI/MPC2 gate from the west).
        if escape_dir not in ("W", "E"):
            raise ValueError(f"{block}.{terminal}: escape_dir must be 'W' or 'E'")
        terminal_spec["escape_dir"] = escape_dir
    return terminal_spec


#: Schematic nodes whose every terminal lives inside ONE block's own comb, so
#: they are complete the moment `bus_mos_comb` draws them and correctly have
#: no INTER_BLOCK_MET1 entry.
#:
#: Declared rather than inferred. "A comb node that no inter-block route names
#: is a typo" was a true invariant for every block drawn before issue #285 and
#: `layout/tests/test_bus_routing.py` asserts it, so a node that really
#: is block-internal has to say so here instead of quietly weakening the
#: check: an un-declared comb net is still a typo, and still fails that test.
#: These nets get no met1 label either (labels come from INTER_BLOCK_MET1), so
#: they extract as anonymous nets and `klt lvs` pairs them topologically --
#: which is the right outcome for a node no post-layout testbench needs to
#: address by name.
#:
#: Empty since issue #315: the one entry it had was `su_ref`'s NC1, and
#: `su_ref` is a `mos_array` now (see the block table), so NC1 is drawn by
#: the general router from INTER_BLOCK_MET1's own `NC1` entry instead -- still
#: unlabelled, via that entry's `internal` key, for the same reason as above.
BLOCK_INTERNAL_COMB_NETS: dict[str, set[str]] = {}

#: The bandgap core's inter-block nodes that this flow draws on met1.
#:
#: This is now the *complete* node list of design/bandgap_core.sch (with
#: design/error_amp.sch expanded): with MOS gates contactable
#: (layout/generator-notes.md#mos-gate-note)
#: every schematic node is expressible, so nothing is omitted here and scored
#: as "labelled only" in the coverage table below.
#:
#: Every terminal is one of three things: a `comb` point, i.e. the spine of a
#: MOS block's already-drawn finger bus (:func:`bus_mos_comb`); the met1 trunk
#: an intra-block bus already drew for the same node (`trunk`, the PNP
#: arrays); or a named li1 pad on a resistor block, contacted through an mcon.
#: Ordered most-constrained-first. A net that has to cross a 100 um array to
#: reach its other end has exactly one free band to do it in; a short hop
#: between neighbouring blocks has many. Routing the long ones first is what
#: keeps a later short hop from walling off the only corridor an earlier one
#: needed -- the ordering is load-bearing, not cosmetic (and the order search
#: in :func:`build_bus_overlay` rotates it anyway).
#:
#: "Constrained" is about how many ways a net can be drawn, not how long it
#: is. The injector's own nodes (NC1, FL, FH, NE, NG) come first since issue
#: #315: they join pads that sit 0.9 um apart on 1.7 um wide `mos_array`
#: blocks, so there is one legal drawing and the supply/output trunks, which
#: now each own a pad in that same cluster, have to route around THEM -- the
#: reverse order (trunks first) filled the cluster with trunk metal reaching
#: its own pads and left the local nets with no way in (measured: 0 of the
#: 14 search passes closed, >50 min of search). The trunks keep their
#: relative order below.
INTER_BLOCK_MET1: list[dict[str, Any]] = [
    # --- design/startup_injector.sch's own inter-block nodes (issue #285) ---
    # NC1, the node between MPC1's drain/gate and MPC2's source, has no
    # partner outside `su_ref`, but since issue #315 made that block a
    # `mos_array` nothing inside it busses the node either, so the general
    # router draws it from this entry. `internal` keeps it unlabelled, as it
    # was as a comb net: a labelled met1 net is promoted to a top-level pin,
    # and a pin on a node no post-layout testbench addresses is nothing but
    # a port the comparer has to preserve (INTERNAL_NODE_LABEL_NOTE).
    {
        "net": "NC1",
        "internal": "MPC1/MPC2",
        "terminals": [
            mos_unit("su_ref", "drain", unit=0, escape=False),
            mos_unit("su_ref", "gate", unit=0, escape=False),
            mos_unit("su_ref", "source", unit=1, escape=False),
        ],
        "schematic": "MPC1's diode-connected drain/gate and MPC2's source -- "
        "the node between the two halves of the PMOS reference",
    },
    {
        "net": "FL",
        "terminals": [
            mos_unit("su_ref", "drain", unit=2, escape_dir="E"),
            mos_unit("su_flag_in", "drain", escape_dir="E"),
            mos_unit("su_flag_inv", "gate", escape_dir="W"),
            mos_unit("su_flag_restore", "gate", escape_dir="W"),
        ],
        "schematic": "the ratioed inverter's output: MFL's drain over MFI's "
        "drain, and the gates of the MFP/MFN inverter that restores it to FH",
    },
    {
        "net": "FH",
        "terminals": [
            mos_unit("su_flag_restore", "drain", escape_dir="E"),
            mos_unit("su_flag_inv", "drain", escape_dir="E"),
            mos_unit("su_nf", "gate", escape_dir="W"),
        ],
        "schematic": "the restored level flag: MFP's drain over MFN's drain, "
        "gating MNF -- 0 V through the startup traverse window, VDD once "
        "the core runs",
    },
    {
        "net": "NG",
        "terminals": [
            mos_unit("su_ref", "drain", unit=1, escape_dir="E"),
            mos_unit("su_sense", "drain"),
            mos_unit("su_inj", "gate"),
            # MNF, DR-022's level-flag clamp (issue #315), pulls this node
            # to VSS once the core runs.
            mos_unit("su_nf", "drain", escape_dir="E"),
        ],
        "schematic": "MPC2's drain, MNS's drain, MNI's gate and MNF's drain "
        "-- the injector's internal gate-drive node, held high by the PMOS "
        "reference while the core is dead, pulled down by MNS once VOUT "
        "clears a VBE and clamped to VSS by MNF once the level flag is high",
    },
    {
        "net": "NE",
        "terminals": [
            mos_unit("su_sense", "source"),
            {"trunk": ("pnp_su", "NE")},
        ],
        "schematic": "MNS's source on QS's emitter -- the diode-connected "
        "PNP that references the release threshold to a VBE instead of to a "
        "MOS threshold alone",
    },
    # --- DR-022's level flag (issue #315) ----------------------------------
    {
        "net": "VA",
        "terminals": [
            {"block": "res_trim", "port": trim_tap_port(0, 0), "leg": 0},
            {"trunk": ("pnp_ctat", "VA")},
            mos_comb("amp_input_pair", "VA"),
        ],
        "schematic": "the R2A leg's low end (at trim code 0, the far end of "
        "its fine ladder) to Q1's emitter bus and MP2's gate -- the amp's "
        "VINN node",
    },
    {
        "net": "TRIM_A",
        "internal": "R2A",
        "terminals": [
            {"block": "res_r2", "port": f"R{2 * N_R2_COARSE - 2}_B", "leg": 0},
            {"block": "res_trim", "port": "R0_A", "leg": 0},
        ],
        "schematic": "R2A's coarse 240 um into leg A of the fine trim ladder "
        "that carries the leg's last 10 um (DR-002, downward-only)",
    },
    {
        "net": "VOUT",
        "terminals": [
            mos_comb("core_mirror", "VOUT"),
            {"block": "res_r2", "port": "R0_A", "leg": 0},
            {"block": "res_r2", "port": "R1_A", "leg": 1},
            # The startup injector's VSENSE input (issue #285). It is not a
            # node of its own in the composed cell: design/startup_injector.
            # sym's VSENSE pin is driven by the core's VOUT, so MNS's and
            # MNC's gates land on this net directly. Since DR-020/DR-022
            # (issue #315) so do MPC2's gate (su_ref unit 1) and the level
            # flag's input MFI (`su_flag_in`).
            mos_unit("su_sense", "gate"),
            mos_unit("su_clamp", "gate"),
            mos_unit("su_ref", "gate", unit=1, escape_dir="W"),
            mos_unit("su_flag_in", "gate", escape_dir="W"),
        ],
        "schematic": "MPOUT's drain and the high ends of both divider legs "
        "-- the reference output -- plus the startup injector's VSENSE "
        "input (MNS's, MNC's, MPC2's and MFI's gates)",
    },
    {
        "net": "TRIM_B",
        "internal": "R2B",
        "terminals": [
            {"block": "res_r2", "port": f"R{2 * N_R2_COARSE - 1}_B", "leg": 1},
            {"block": "res_trim", "port": "R1_A", "leg": 1},
        ],
        "schematic": "R2B's coarse 240 um into leg B of the same fine ladder",
    },
    {
        "net": "VB",
        "terminals": [
            {"block": "res_trim", "port": trim_tap_port(1, 0), "leg": 1},
            {"block": "res_r1", "port": "R0_A"},
            mos_comb("amp_input_pair", "VB"),
        ],
        "schematic": "the R2B leg's low end (at trim code 0, the far end of "
        "its fine ladder) to R1's head and MP1's gate -- the amp's VINP node",
    },
    {
        "net": "VBQ",
        "terminals": [
            {"block": "res_r1", "port": f"R{N_R1 - 1}_B"},
            {"trunk": ("pnp_ptat", "VBQ")},
        ],
        "schematic": "R1's tail to Q2's emitter bus",
    },
    {
        "net": "VDD",
        "terminals": [
            mos_comb("core_mirror", "VDD"),
            mos_comb("amp_pmirr", "VDD"),
            mos_comb("amp_cc", "VDD"),
            bulk_terminal("core_mirror"),
            bulk_terminal("amp_input_pair"),
            bulk_terminal("amp_pmirr"),
            bulk_terminal("amp_cc"),
            # Startup injector (issue #285): MNC's drain, and the n-well tap
            # of the MPC1/MPC2 pair (both diodes' bulk is VDD in
            # design/startup_injector.sch, not their own sources). Since
            # issue #315 that tap is su_ref's ring, shared by MFL, whose
            # source is on VDD too; MFP (su_flag_restore) brings its own
            # well and tap.
            mos_unit("su_clamp", "drain"),
            bulk_terminal("su_ref"),
            mos_unit("su_ref", "source", unit=2),
            mos_unit("su_flag_restore", "source"),
            bulk_terminal("su_flag_restore"),
        ],
        "schematic": "VDD trunk: MPOUT/MPAMP and MP3/MP4 sources, MCC's "
        "drain+source (it is wired D=S=B=VDD, a MOS capacitor) -- every "
        "finger of all five, not one pad per block -- plus each PMOS "
        "group's n-well guard-ring tap (the reference's pfet bulk "
        "terminal), and the startup injector's MNC drain, the MPC1/MPC2/MFL "
        "n-well tap and MFL/MFP sources and MFP's n-well tap",
    },
    {
        "net": "VSS",
        "terminals": [
            mos_comb("amp_nload", "VSS"),
            mos_comb("amp_nmirr", "VSS"),
            bulk_terminal("amp_nload"),
            bulk_terminal("amp_nmirr"),
            {"trunk": ("pnp_ctat", "VSS")},
            {"trunk": ("pnp_ptat", "VSS")},
            # Startup injector (issue #285): MNI's source and QS's
            # base/collector tie. The single-unit `mos_array` NMOS blocks
            # draw no guard ring of their own, so their *body* terminals are
            # not routed here -- they resolve to this same drawn VSS net
            # through the design's substrate identity (SUBSTRATE_NET_NOTE),
            # exactly as the reference's `VSS` bulk node says they should.
            mos_unit("su_inj", "source"),
            {"trunk": ("pnp_su", "VSS")},
            # Level flag (issue #315): MFL's gate (the always-on load's
            # gate sits on VSS), MFI's and MFN's sources, MNF's source.
            mos_unit("su_ref", "gate", unit=2, escape_dir="E"),
            mos_unit("su_flag_in", "source"),
            # Route to MFN's source pad directly. Its 4 um west escape and
            # the adjacent VSS jog enclosed a 0.1376 um^2 met1 hole on the
            # folded-R1, 5 um cluster floorplan (sky130 m1.7 minimum 0.14).
            mos_unit("su_flag_inv", "source", escape=False),
            mos_unit("su_nf", "source"),
        ],
        "schematic": "VSS trunk: every finger of all four amp NMOS sources "
        "(MN1-MN4), both NMOS groups' substrate guard-ring taps, both "
        "core PNP base ties (the diode-connected PNPs' base sits on VSS), "
        "and the startup injector's MNI/MFI/MFN/MNF sources, MFL's gate and "
        "QS base tie",
    },
    {
        "net": "TAIL",
        "terminals": [
            mos_comb("core_mirror", "TAIL"),
            mos_comb("amp_input_pair", "TAIL"),
        ],
        "schematic": "MPAMP drain to the amp input pair's common source",
    },
    {
        "net": "GDRV",
        "terminals": [
            mos_comb("amp_pmirr", "GDRV"),
            mos_comb("amp_nmirr", "GDRV"),
            mos_comb("core_mirror", "GDRV"),
            mos_comb("amp_cc", "GDRV"),
            # Startup injector (issue #285). GDRV is the node the whole cell
            # exists to move: MPC1's source feeds the reference FROM it,
            # MNI's drain evicts the degenerate state by pulling it down,
            # and MNC's source is the railed-branch clamp's low side.
            mos_unit("su_ref", "source", unit=0),
            mos_unit("su_inj", "drain"),
            mos_unit("su_clamp", "source"),
        ],
        "schematic": "the amp's output -- MP4's and MN3's drains -- the "
        "core mirror's gate drive, MCC's gate (the compensation cap "
        "sits from AOUT/GDRV to VDD), and the startup injector's MPC1 "
        "source / MNI drain / MNC source: one node in the schematic and "
        "one drawn node in the layout",
    },
    {
        "net": "D1",
        "terminals": [
            mos_comb("amp_input_pair", "D1"),
            mos_comb("amp_nload", "D1"),
            mos_comb("amp_nmirr", "D1"),
        ],
        "schematic": "MP1's drain, MN1's diode-connected drain/gate, and "
        "MN3's gate",
    },
    {
        "net": "D2",
        "terminals": [
            mos_comb("amp_input_pair", "D2"),
            mos_comb("amp_nload", "D2"),
            mos_comb("amp_nmirr", "D2"),
        ],
        "schematic": "MP2's drain, MN2's diode-connected drain/gate, and "
        "MN4's gate",
    },
    {
        "net": "PN",
        "terminals": [
            mos_comb("amp_pmirr", "PN"),
            mos_comb("amp_nmirr", "PN"),
        ],
        "schematic": "MN4's drain, MP3's diode-connected drain/gate, and "
        "MP4's gate",
    },
]


# ---------------------------------------------------------------------------
# Per-net routing and the rip-up-and-reroute repair pass
# ---------------------------------------------------------------------------


#: How many candidate assignments (which escape / which pad each terminal
#: takes) the router tries per node before settling for the best partial.
CANDIDATE_ASSIGNMENTS = 3
#: How many candidates per terminal feed that enumeration.
CANDIDATES_PER_TERMINAL = 3


def _candidate_assignments(
    points: list[dict[str, Any]], cx: float, cy: float
) -> list[tuple[list[dict[str, Any]], list[tuple[str, str]]]]:
    """Candidate `(resolved terminals, pad claims)` pairs for one node,
    best-guess first.

    Each terminal that offers a choice contributes its
    CANDIDATES_PER_TERMINAL nearest options (nearest to the node's own
    centroid); the assignments are then enumerated in increasing total
    "rank", so the all-nearest assignment is first and the search degrades
    gracefully from there. Pad claims are returned rather than applied,
    because only the assignment that is finally kept may claim a pad.
    """
    options: list[list[dict[str, Any] | None]] = []
    for point in points:
        if "candidates" not in point:
            options.append([None])
            continue
        ordered = sorted(
            point["candidates"], key=lambda c: abs(c[1] - cx) + abs(c[2] - cy)
        )[:CANDIDATES_PER_TERMINAL]
        options.append(list(ordered))

    indices = [range(len(o)) for o in options]
    combos = sorted(
        itertools.product(*indices), key=lambda combo: (sum(combo), combo)
    )[:CANDIDATE_ASSIGNMENTS]

    assignments: list[tuple[list[dict[str, Any]], list[tuple[str, str]]]] = []
    for combo in combos:
        resolved: list[dict[str, Any]] = []
        claims: list[tuple[str, str]] = []
        for point, choice, option in zip(points, combo, options):
            if "candidates" not in point:
                resolved.append(dict(point))
                continue
            name, x, y = option[choice]
            if point.get("claims_pad", True):
                claims.append((point["block"], name))
                name = f"{point['block']}.{name}"
            resolved.append(
                {
                    "block": point["block"],
                    "name": name,
                    "x": x,
                    "y": y,
                    "via": point["via"],
                }
            )
        assignments.append((resolved, claims))
    return assignments


#: How many of a blocking net's own "next-best" fully-routed solutions the
#: rip-up-and-reroute repair pass (:func:`_repair_unrouted_hops`) will force
#: before giving up on freeing one specific hop through it.
REPAIR_MAX_SKIPS_PER_NET = 3
#: Hard ceiling on repair attempts per :func:`route_inter_block_nets` call
#: (`repair=True`), so a genuine capacity deadlock -- no alternative routing
#: of the blocker exists at all -- costs a bounded number of tail replays
#: rather than looping. Each attempt redraws at most `len(sequence)` nets, the
#: same cost as one more :data:`ROUTE_ORDER_PASSES` pass, so this bounds the
#: repair pass to a small, fixed multiple of one order-search pass.
REPAIR_MAX_ATTEMPTS = 8


def _pad_port(
    terminal: dict[str, Any],
    reports: dict[str, dict[str, Any]],
    origins: dict[str, dict[str, float]],
) -> tuple[str, str, float, float]:
    """The floorplan position of one fixed named-pad terminal: `(block, name,
    x, y)`, with the resistor-lane offset `leg` terminals carry applied."""
    bid = terminal["block"]
    port = _ports_by_name(reports[bid])[terminal["port"]]
    lane = 0.0
    if "leg" in terminal:
        lane = (terminal["leg"] - 0.5) * (2 * RES_LANE_OFFSET_UM)
    return (
        bid,
        f"{bid}.{terminal['port']}",
        float(port["x_um"]) + origins[bid]["x"],
        float(port["y_um"]) + origins[bid]["y"] + lane,
    )


def _reserve_terminal_pads(
    bus: "met1_bus.Met1Bus",
    sequence: list[str],
    specs: dict[str, dict[str, Any]],
    reports: dict[str, dict[str, Any]],
    origins: dict[str, dict[str, float]],
) -> None:
    """Contact every fixed named-pad terminal of `sequence` before any net
    routes, so each pad is an obstacle for every *other* net from the start.

    Without this a net routed early can draw straight across a later net's
    terminal pad: the wire search sees only drawn metal, and the later net's
    own via is then placed, unguarded, on top of it. `conflicts()` reports the
    short afterwards, but by then the order search has spent a whole pass on
    a drawing that can never be kept (issue #315: the level-flag cluster's
    S/D pads all sit on one 1.7 um row, and two of fourteen passes ended in
    exactly this drawn short). The via is the same one `_draw_chain` places
    for the terminal later -- same net, same position -- so that call becomes
    the `Met1Bus.via` same-position no-op, and the drawn geometry is
    unchanged apart from its order in the overlay.
    """
    for net_name in sequence:
        bus.net(specs[net_name]["net"])
        for terminal in specs[net_name]["terminals"]:
            if "port" in terminal:
                _, _, px, py = _pad_port(terminal, reports, origins)
                bus.via(px, py)


def _route_one_net(
    bus: "met1_bus.Met1Bus",
    net_name: str,
    specs: dict[str, dict[str, Any]],
    reports: dict[str, dict[str, Any]],
    origins: dict[str, dict[str, float]],
    trunks: dict[tuple[str, str], tuple[float, float]],
    combs: dict[tuple[str, str], list[tuple[str, float, float]]],
    used_ports: set[tuple[str, str]],
    channels: dict[str, list[float]],
    skip_first: int = 0,
) -> dict[str, Any]:
    """Draw one INTER_BLOCK_MET1 node into `bus` and report what was drawn.

    This is :func:`route_inter_block_nets`'s original per-net loop body,
    split out so :func:`_repair_unrouted_hops` can redraw a single net in
    isolation. `skip_first` forces the search past this net's own first
    `skip_first` fully-routed candidate assignment/chain-order solutions --
    i.e. asks "what is this net's *next*-best routing against the same
    already-drawn geometry?" instead of its greedy first pick.
    `skip_first=0` (the default, used by every call in the plain forward
    pass below) reproduces the original loop body exactly.
    """
    spec = specs[net_name]
    net = spec["net"]
    points: list[dict[str, Any]] = []
    for terminal in spec["terminals"]:
        if "trunk" in terminal:
            x, y = trunks[tuple(terminal["trunk"])]
            points.append(
                {
                    "block": terminal["trunk"][0],
                    "name": f"{terminal['trunk'][0]}:{net} trunk",
                    "x": x,
                    "y": y,
                    "via": False,
                }
            )
            continue
        if "comb" in terminal:
            # Already met1, already contacted: the comb drew every finger's
            # via itself, so this terminal is a point on drawn metal and
            # claims no pad the pin selector could collide with. Both of
            # the comb's row escapes are offered; the resolver below takes
            # whichever sits nearer the rest of the node.
            points.append(
                {
                    "block": terminal["comb"][0],
                    "candidates": combs[tuple(terminal["comb"])],
                    "via": False,
                    "claims_pad": False,
                }
            )
            continue
        bid = terminal["block"]
        if "ports" in terminal:
            # Several *named* pads of one block, any one of which satisfies
            # this terminal -- the guard-ring bulk taps (BULK_TAP_PORTS).
            # The names are given explicitly, because the taps of one ring
            # do not share a facing (`TAP_S` faces 270 deg, `TAP_N` 90,
            # `TAP_E` 0) and picking one facing is exactly the pinning this
            # shape exists to undo.
            by_name = _ports_by_name(reports[bid])
            candidates = [
                (
                    pname,
                    float(by_name[pname]["x_um"]) + origins[bid]["x"],
                    float(by_name[pname]["y_um"]) + origins[bid]["y"],
                )
                for pname in terminal["ports"]
                if pname in by_name and (bid, pname) not in used_ports
            ]
            if not candidates:
                raise KeyError(
                    f"net {net}: block {bid} has none of the ports "
                    f"{terminal['ports']} free"
                )
            points.append({"block": bid, "candidates": candidates, "via": True})
            continue
        if "port" in terminal:
            bid, name, px, py = _pad_port(terminal, reports, origins)
            # Escape hatch: a multi-row resistor array's rows are packed
            # end to end with its own series-chain lanes, so any path
            # that tries to cross the block collides with them. A
            # chain-end terminal sits at a row end, though, and the track
            # straight out of that row end is free by construction -- so
            # every route to one of these starts by leaving the block
            # sideways at the terminal's own y, and the general router
            # only has to solve the open-channel part.
            bbox = reports[bid]["bbox_um"]
            west = bbox["x0"] + origins[bid]["x"]
            east = bbox["x1"] + origins[bid]["x"]
            if terminal.get("escape_dir") == "W":
                outward = west - BLOCK_ESCAPE_UM
            elif terminal.get("escape_dir") == "E":
                outward = east + BLOCK_ESCAPE_UM
            else:
                outward = east + BLOCK_ESCAPE_UM if px > (west + east) / 2.0 else west - BLOCK_ESCAPE_UM
            point = {
                "block": bid,
                "name": name,
                "x": px,
                "y": py,
                "via": True,
                "fixed": True,
            }
            if terminal.get("escape", True):
                point["escape"] = (outward, py)
            points.append(point)
            used_ports.add((bid, terminal["port"]))
            continue
        raise ValueError(f"net {net}: unrecognised terminal spec {terminal!r}")

    # Resolve each block terminal to the candidate port nearest the net's
    # other terminals -- shortest wire, from the block's own geometry.
    anchors = [
        (p["x"], p["y"]) for p in points if "x" in p
    ] or [
        (sum(c[1] for c in p["candidates"]) / len(p["candidates"]),
         sum(c[2] for c in p["candidates"]) / len(p["candidates"]))
        for p in points if "candidates" in p
    ]
    cx = sum(a[0] for a in anchors) / len(anchors)
    cy = sum(a[1] for a in anchors) / len(anchors)

    # Which candidate each terminal takes is a *choice*, and the nearest
    # one is only a first guess. A comb offers two or four escapes (one
    # per device row, plus the spine side for the outermost node) and a
    # split MOS group offers several pads; picking centroid-nearest once
    # and never revisiting it is what left `D1`/`TAIL`/`VOUT` reported
    # unroutable while a perfectly good path existed off the *other*
    # escape of the same comb. So the assignments are enumerated too,
    # nearest-first, and the first that routes completely wins (unless
    # `skip_first` asks for it to be passed over).
    best_score: tuple[int, int] | None = None
    best_plan: list[dict[str, Any]] = []
    best_tree = False
    best_claims: list[tuple[str, str]] = []
    hops: list[dict[str, Any]] = []
    routed = False
    skipped = 0
    for assignment in _candidate_assignments(points, cx, cy):
        resolved, claims = assignment
        for point in resolved:
            # The pad each terminal contacts, kept separate from `x`/`y`
            # because drawing an escape stub moves the latter. A retried
            # chain order has to start from the pad again, not from
            # wherever the previous attempt left the terminal.
            point["pad"] = (point["x"], point["y"])
        # The terminals of one node are joined as an open chain, so the
        # order they are visited in *is* the wire plan: a chain that
        # zig-zags across the floorplan asks the open-channel router for
        # corridors that a chain visiting the same terminals in a
        # friendlier order never needs.
        orders = _chain_orders(resolved)
        # Tree attachment is the fallback when no open chain routes: the same
        # visit orders, but each terminal may join any nearer member.
        plans = [(p, False) for p in orders] + [(p, True) for p in orders]
        chain_routed = False
        for plan, as_tree in plans:
            if as_tree and chain_routed:
                # A chain already routed this assignment (and was only passed
                # over by `skip_first`); a tree is purely a fallback, so it
                # must not mint extra "next solutions" for the repair pass.
                break
            mark = bus.mark()
            hops, routed = _draw_chain(bus, net, plan, channels, tree=as_tree)
            score = (0 if routed else 1, sum(1 for h in hops if not h["routed"]))
            accept = routed and skipped >= skip_first
            if accept or best_score is None or score < best_score:
                best_plan, best_tree = plan, as_tree
                best_claims, best_score = claims, score
                label_point = resolved[0]
            if accept:
                break  # geometry for the winning plan stays on the bus
            bus.restore(mark)
            if routed:
                # A skipped chain suppresses the tree fallback for this
                # assignment. A skipped tree leaves later tree orders eligible.
                chain_routed = not as_tree
                skipped += 1
                routed = False
        if routed:
            break
    if not routed:
        # Every plan was rolled back (or, with `skip_first` set and nothing
        # surviving past it, only ever scored and rolled back). Redraw the
        # best one so the geometry on the bus is the geometry the report
        # below describes.
        hops, routed = _draw_chain(bus, net, best_plan, channels, tree=best_tree)
    used_ports.update(best_claims)
    # One label per net, on drawn metal, so `klt extract` promotes it as a
    # named top-level pin. Deliberately one and only one: two labels with
    # the same text on two *disconnected* pieces of metal would merge them
    # into one extracted net and manufacture connectivity that was never
    # drawn.
    #
    # ... and deliberately *none* for a node the schematic does not have.
    # A labelled met1 net is promoted to a top-level pin, and a pin is a
    # node the comparer must preserve, so labelling an internal node of a
    # schematic device splits that device in two on the layout side and
    # nothing can pair either half. See INTERNAL_NODE_LABEL_NOTE.
    if not spec.get("internal"):
        bus.label(net, label_point["x"], label_point["y"])
    return {
        "net": net,
        "routed": routed,
        "internal_to": spec.get("internal"),
        "schematic": spec["schematic"],
        "terminals": [p["name"] for p in best_plan],
        "blocks": sorted({p["block"] for p in best_plan}),
        "hops": hops,
    }


def _replay_tail(
    bus: "met1_bus.Met1Bus",
    sequence: list[str],
    from_index: int,
    specs: dict[str, dict[str, Any]],
    reports: dict[str, dict[str, Any]],
    origins: dict[str, dict[str, float]],
    trunks: dict[tuple[str, str], tuple[float, float]],
    combs: dict[tuple[str, str], list[tuple[str, float, float]]],
    used_ports: set[tuple[str, str]],
    channels: dict[str, list[float]],
    marks: list[tuple[int, ...]],
    port_snapshots: list[set[tuple[str, str]]],
    results: list[dict[str, Any]],
    skip_counts: dict[str, int],
) -> None:
    """Roll `bus` back to just before `sequence[from_index]` and redraw every
    net from there to the end of `sequence`, each with its current
    `skip_counts` entry.

    Every net at or after `from_index` sees the *replayed* geometry of every
    net before it, so the forward pass's own invariant -- a net only ever
    sees already-final geometry -- holds after a repair exactly as it does
    on the first pass. `marks`/`port_snapshots`/`results` are updated in
    place so a further repair attempt (or a revert back to this same point)
    can build on the new state.
    """
    bus.restore(marks[from_index])
    used_ports.clear()
    used_ports.update(port_snapshots[from_index])
    for j in range(from_index, len(sequence)):
        marks[j] = bus.mark()
        port_snapshots[j] = set(used_ports)
        results[j] = _route_one_net(
            bus, sequence[j], specs, reports, origins, trunks, combs,
            used_ports, channels, skip_first=skip_counts.get(sequence[j], 0),
        )


def _repair_unrouted_hops(
    bus: "met1_bus.Met1Bus",
    sequence: list[str],
    specs: dict[str, dict[str, Any]],
    reports: dict[str, dict[str, Any]],
    origins: dict[str, dict[str, float]],
    trunks: dict[tuple[str, str], tuple[float, float]],
    combs: dict[tuple[str, str], list[tuple[str, float, float]]],
    used_ports: set[tuple[str, str]],
    channels: dict[str, list[float]],
    marks: list[tuple[int, ...]],
    port_snapshots: list[set[tuple[str, str]]],
    results: list[dict[str, Any]],
) -> None:
    """Rip up and reroute the net that blocked a still-unrouted hop, in
    place, when doing so frees it without costing more than it buys.

    The order-search in :func:`build_bus_overlay` already retries a *whole*
    redraw with a different net order when something fails -- a coarse,
    whole-cell form of rip-up. What that cannot express is "net J's own
    greedy first solution happens to sit exactly where net K's one remaining
    hop needs to go, and no reordering changes that, because J is drawn
    before K in every order that still satisfies J's own prerequisites" --
    which is exactly the pattern issue #62's last increment measured: the
    same net, on every one of :data:`ROUTE_ORDER_PASSES` orderings, comes up
    one hop short.

    This targets exactly that case: it finds a still-unrouted hop, reads
    which net's already-drawn geometry blocked it
    (:data:`_LAST_BLOCKER`, recorded per hop by :func:`_draw_chain`), and --
    when that net is itself one of this call's own already-routed nets and
    is drawn earlier in `sequence` -- rolls `bus` back to just before it and
    replays the rest of `sequence` (:func:`_replay_tail`) with it forced
    past its first `skip_first` solutions (:func:`_route_one_net`). Kept
    only if the total number of unrouted hops drops and no new drawn-short
    conflict appears; reverted and blacklisted otherwise, so a genuine
    capacity deadlock -- no alternative routing of the blocker exists at all
    -- costs :data:`REPAIR_MAX_SKIPS_PER_NET` bounded attempts, not an
    unbounded search.
    """
    skip_counts: dict[str, int] = {}
    # (blocker, failing net) pairs already tried past their skip budget with
    # no improvement -- never retried, so a genuine deadlock cannot loop.
    exhausted: set[tuple[str, str]] = set()
    net_index = {name: i for i, name in enumerate(sequence)}

    def score() -> tuple[int, int]:
        conflicts = len(bus.conflicts())
        unrouted = sum(1 for r in results for h in r["hops"] if not h["routed"])
        return (conflicts, unrouted)

    for _ in range(REPAIR_MAX_ATTEMPTS):
        target: tuple[str, str] | None = None
        for r in results:
            if r["routed"]:
                continue
            for h in r["hops"]:
                if h["routed"]:
                    continue
                blocker = h.get("blocked_by")
                if (
                    blocker is None
                    or blocker not in net_index
                    or net_index[blocker] >= net_index[r["net"]]
                    or (blocker, r["net"]) in exhausted
                ):
                    continue
                target = (r["net"], blocker)
                break
            if target:
                break
        if target is None:
            return  # nothing left this pass can attribute to a rippable net

        failing_net, blocker = target
        blocker_i = net_index[blocker]
        skip_counts[blocker] = skip_counts.get(blocker, 0) + 1
        if skip_counts[blocker] > REPAIR_MAX_SKIPS_PER_NET:
            skip_counts[blocker] -= 1
            exhausted.add((blocker, failing_net))
            continue

        before = score()
        _replay_tail(
            bus, sequence, blocker_i, specs, reports, origins, trunks, combs,
            used_ports, channels, marks, port_snapshots, results, skip_counts,
        )
        if score() < before:
            continue  # improvement kept; look for the next repairable failure
        # No better (or worse, e.g. a new drawn-short conflict): put the
        # blocker back to its previous choice and never retry this pair.
        skip_counts[blocker] -= 1
        _replay_tail(
            bus, sequence, blocker_i, specs, reports, origins, trunks, combs,
            used_ports, channels, marks, port_snapshots, results, skip_counts,
        )
        exhausted.add((blocker, failing_net))


def route_inter_block_nets(
    bus: "met1_bus.Met1Bus",
    reports: dict[str, dict[str, Any]],
    origins: dict[str, dict[str, float]],
    bus_summary: dict[str, Any],
    order: list[str] | None = None,
    repair: bool = False,
) -> list[dict[str, Any]]:
    """Draw every INTER_BLOCK_MET1 node on met1 and report what was drawn.

    Terminals are ordered left-to-right and joined as a chain, each hop routed
    by :func:`_connect`. A hop that no candidate path can place without
    colliding is reported `routed: false` rather than drawn -- the flow gates
    on that, so an undrawn node can never be mistaken for a drawn one.

    `repair=True` runs :func:`_repair_unrouted_hops` after the forward pass
    below (unused by :func:`build_bus_overlay`'s order-search loop, which
    calls this `ROUTE_ORDER_PASSES` times and would multiply the repair cost
    by as many; used once, after that loop picks its winning order, on a
    fresh redraw of just that order -- see build_bus_overlay's own comment).
    `repair=False` (the default) makes this function behave exactly as it
    did before the repair pass existed.
    """
    channels = free_channels(reports, origins)
    trunks: dict[tuple[str, str], tuple[float, float]] = {}
    combs: dict[tuple[str, str], list[tuple[str, float, float]]] = {}
    for bid, entry in bus_summary.items():
        if entry.get("kind") == "bjt_parallel":
            for record in entry["nets"]:
                trunks[(bid, record["net"])] = (
                    record["trunk_x1_um"],
                    record["trunk_y_um"],
                )
        elif entry.get("kind") == "mos_comb":
            for record in entry["nets"]:
                combs[(bid, record["net"])] = [
                    (name, x, y) for name, x, y in record["escapes"]
                ]

    # A port may terminate at most one node: two nodes contacting the same
    # pad would be a short that neither DRC nor the drawn-short check can
    # see (they would be one net by construction).
    used_ports: set[tuple[str, str]] = set()
    specs = {spec["net"]: spec for spec in INTER_BLOCK_MET1}
    sequence = order or [spec["net"] for spec in INTER_BLOCK_MET1]
    _reserve_terminal_pads(bus, sequence, specs, reports, origins)

    # A restore point and the port-claim state captured *before* each net is
    # drawn, so a repair attempt can roll back to exactly one net's start and
    # replay forward -- see _repair_unrouted_hops / _replay_tail. Cheap to
    # keep even when `repair` is False: each entry is a handful of ints and a
    # small set.
    marks: list[tuple[int, ...]] = []
    port_snapshots: list[set[tuple[str, str]]] = []
    results: list[dict[str, Any]] = []
    for net_name in sequence:
        marks.append(bus.mark())
        port_snapshots.append(set(used_ports))
        results.append(
            _route_one_net(
                bus, net_name, specs, reports, origins, trunks, combs,
                used_ports, channels,
            )
        )

    if repair and any(not r["routed"] for r in results):
        _repair_unrouted_hops(
            bus, sequence, specs, reports, origins, trunks, combs,
            used_ports, channels, marks, port_snapshots, results,
        )

    return results


def _score_routes(
    bus: "met1_bus.Met1Bus",
    order: list[str],
    routes: list[dict[str, Any]],
) -> tuple[tuple[int, int, int, int], dict[str, Any], list[dict[str, Any]]]:
    """Score one whole-cell routing attempt and describe it for the record.

    Returns `(score, attempt, conflicts)`. `attempt` is the
    `_route_order_attempts[]` row `build_bus_overlay` records for this pass
    (in the key order the committed records carry); `conflicts` is the bus's
    drawn-short list, handed back so the caller need not rescan the bus for
    `summary["_conflicts"]`.

    The score is by what issue #62 actually asks for -- schematic nodes
    joined across every block they reach -- not by this flow's own net
    count. Two orderings can route the same number of nets and be worth very
    different amounts: a node that is one block short of complete coverage
    buys nothing, a node that completes one buys a criterion-1 row.
    Ordered: no drawn shorts first, then schematic coverage, then raw drawn
    connectivity -- losing a four-terminal supply trunk is worse than losing
    a two-terminal signal net even when both leave the coverage table
    unchanged -- then fewest failed nets.

    Both of `build_bus_overlay`'s passes score through here, the order
    search and the one repair redraw after it; until issue #818 each carried
    its own verbatim copy of this block.
    """
    failed = [r["net"] for r in routes if not r["routed"]]
    conflicts = bus.conflicts()
    drawn = sum(
        1
        for row in schematic_net_coverage(routes)
        if row["status"] == "drawn"
    )
    hops_routed = sum(
        1 for r in routes for h in r["hops"] if h.get("routed")
    )
    attempt = {
        "order": list(order),
        "failed": failed,
        "conflicts": len(conflicts),
        "schematic_nets_drawn": drawn,
        "hops_routed": hops_routed,
    }
    score = (len(conflicts), -drawn, -hops_routed, len(failed))
    return score, attempt, conflicts


def build_bus_overlay(
    klt: str,
    out_dir: Path,
    pdk_info: dict[str, Any],
    blocks: list[dict[str, Any]],
    reports: dict[str, dict[str, Any]],
    origins: dict[str, dict[str, float]],
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Draw every declared intra-block bus into one `klt draw` overlay cell.

    Returns `(generator_report, summary)`.
    """
    base = [spec["net"] for spec in INTER_BLOCK_MET1]
    # Seed the search with every rotation of the declared order, so no single
    # net is permanently first (or permanently last) just because of where it
    # sits in a table written for readability.
    pending = [base[k:] + base[:k] for k in range(len(base))]
    seen: set[tuple[str, ...]] = set()
    attempts: list[dict[str, Any]] = []
    best: tuple[Any, ...] | None = None
    for _ in range(ROUTE_ORDER_PASSES):
        if not pending:
            break
        order = pending.pop(0)
        if tuple(order) in seen:
            continue
        seen.add(tuple(order))
        bus = met1_bus.Met1Bus()
        summary = _draw_intra_block_busses(bus, blocks, reports, origins)

        routes = route_inter_block_nets(bus, reports, origins, summary, order)
        score, attempt, conflicts = _score_routes(bus, order, routes)
        failed = attempt["failed"]
        attempts.append(attempt)
        if best is None or score < best[0]:
            best = (score, bus, summary, routes, conflicts, list(order))
        if not failed and not conflicts:
            break
        # Rip up and retry with the nets that lost moved to the front. This
        # router is greedy, so which net claims a corridor first decides
        # whether a later one has anywhere to go; retrying with the losers
        # promoted is the cheapest correct answer to that, and it keeps the
        # ordering out of the hands of a hand-tuned constant that a future
        # parameter change would silently invalidate.
        pending.append(failed + [net for net in order if net not in failed])

    # Keep the *best* pass, not the last: the reorder heuristic can cycle,
    # and a later pass is not automatically an improvement.
    assert best is not None
    _, bus, summary, routes, conflicts, chosen_order = best

    # --- rip-up-and-reroute repair pass ------------------------------------
    # The order-search above is a coarse, whole-cell form of rip-up: retry
    # everything with a different net order. It cannot express "net J's own
    # greedy solution sits exactly where net K's one remaining hop needs to
    # go, and no order changes that because J must still be drawn before K"
    # -- which is what issue #62's own record showed: the same net, on every
    # one of ROUTE_ORDER_PASSES orderings, came up exactly one hop short (see
    # _repair_unrouted_hops). Rebuild the winning order on a fresh bus once
    # more, this time with `repair=True`, so route_inter_block_nets can rip
    # up and retry the specific net named as each remaining hop's blocker.
    # Every input here is deterministic (no randomness anywhere in this
    # module), so this reproduces `bus`/`routes` byte-for-byte before repair
    # does anything -- this can only match or improve the order-search's own
    # winner, never regress it.
    if any(not r["routed"] for r in routes):
        repaired_bus = met1_bus.Met1Bus()
        repaired_summary = _draw_intra_block_busses(repaired_bus, blocks, reports, origins)
        repaired_routes = route_inter_block_nets(
            repaired_bus, reports, origins, repaired_summary, chosen_order,
            repair=True,
        )
        repaired_score, repaired_attempt, repaired_conflicts = _score_routes(
            repaired_bus, chosen_order, repaired_routes
        )
        if repaired_score < best[0]:
            bus, summary, routes, conflicts = (
                repaired_bus, repaired_summary, repaired_routes, repaired_conflicts,
            )
        attempts.append(
            {
                **repaired_attempt,
                "repair_pass": True,
                "kept": repaired_score < best[0],
            }
        )

    summary["_inter_block"] = routes
    summary["_route_order_attempts"] = attempts
    summary["_route_order_used"] = chosen_order

    # --- drawn-short / spacing proof --------------------------------------
    # Every met1 rectangle carries the electrical node it belongs to, so two
    # nodes' wires touching is detectable *here*, not left to be discovered
    # as a mystery LVS merge. Empty is the only acceptable result, and the
    # flow's exit status gates on it.
    summary["_conflicts"] = conflicts

    # --- split-node proof (the opposite failure) ---------------------------
    # `conflicts()` catches two *different* nodes' metal touching. This
    # catches one node's own metal NOT touching: a net drawn as two pieces
    # that never meet is not a connected node, and nothing downstream reports
    # it -- `klt extract` simply sees two anonymous nets and DRC sees two
    # legal wires. Recorded per net, and gated only for the nets this router
    # claims it fully routed (see :func:`split_routed_nets`): a net that came
    # up a hop short is *expected* to be in more than one piece, and is
    # already scored as such in the coverage table.
    summary["_components"] = bus.components()

    report = bus.emit(klt, out_dir, "bandgap_core_bus", pdk_info, MET1_BUS_NOTE)
    (out_dir / "bus-summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    return report, summary
