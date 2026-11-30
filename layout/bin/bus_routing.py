#!/usr/bin/env python3
"""layout/bin/bus_routing.py -- issue #221: intra-block bussing and
inter-block routing, split out of `gen_bandgap_routed.py`'s own section of
the same name (that file's lines 1502-3631 as of the split, marked off by
its own section banners -- see that file's docstring item 5 and 13 for why
this concern exists). Pure move, verbatim (including comments); no behavior
change.

Since issue #818 this is the lower of the two routing layers. It keeps the
intra-block bussing (`bus_res_series`, `bus_bjt_parallel`, `bus_mos_comb`
and the `_draw_intra_block_busses` dispatch over them) and the guarded
met1/met2 hop, channel and chain primitives every route is drawn with
(`_draw_guarded`, `_connect`, `free_channels`, `_channel_paths`,
`_draw_guarded_met2`/`_met2_drop`/`_connect_met2`, `_chain_orders`,
`_draw_chain`). The inter-block netlist tables, the per-net router, the
rip-up-and-reroute repair pass and the whole-cell order-search overlay
(`INTER_BLOCK_MET1`, `route_inter_block_nets`, `build_bus_overlay`, ...)
moved one layer up into `inter_block_routing.py`, which imports the
primitives it needs from here; this module imports nothing from it, so it
stays importable -- and unit-testable, `layout/tests/test_met2_escape.py`
-- without the netlist layer. The two schematic-to-port declarations that
used to live here (`MOS_HALVES`, `trim_tap_port`) moved down into
`layout_common.py`, so `routed_record.py` no longer imports the router.

`gen_bandgap_routed.py` no longer calls into this module directly (it
reaches the routing through `inter_block_routing.build_bus_overlay`);
everything here is a constant or helper for the intra-block bussing and for
`inter_block_routing.py`.
"""

from __future__ import annotations

import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import met1_bus  # noqa: E402  -- local module, resolved from this script's dir

from layout_common import MOS_HALVES, RING_MARGIN_UM  # noqa: E402


# ---------------------------------------------------------------------------
# Intra-block bussing (met1 over mcon -- see met1_bus.py and MET1_BUS_NOTE)
# ---------------------------------------------------------------------------
#: Vertical offset (um) between the two interdigitated legs' met1 lanes inside
#: a shared resistor array. A `res_array` terminal pad is `width_um` tall, so
#: +-RES_LANE_OFFSET_UM must stay inside +-width_um/2 while leaving the two
#: lanes more than the deck's 0.14 um `met1.space.1` apart (0.5 - 0.24 = 0.26).
RES_LANE_OFFSET_UM = 0.25
#: Clearance (um) between a `bjt_array`'s outermost unit row and the emitter /
#: base collection trunk drawn beyond it. Any value > 0 keeps the two trunks
#: outside every riser's span, which is what makes the bus crossing-free.
BJT_TRUNK_CLEARANCE_UM = 1.0


def _ports_by_name(report: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {p["name"]: p for p in report["ports"]}


def bus_res_series(
    bus: "met1_bus.Met1Bus",
    block_id: str,
    report: dict[str, Any],
    origin: dict[str, float],
    legs: int,
) -> list[dict[str, Any]]:
    """Chain a `res_array`'s unit segments into `legs` interdigitated series
    strings, one met1 lane per leg.

    Leg `l` owns unit indices `l, l + legs, l + 2*legs, ...` -- i.e. the two
    divider legs are interdigitated unit-by-unit across the array, which is
    the arrangement layout/matching-plan.md asks for and which the #15/#64
    layouts declared but never made electrically real (nothing joined the
    units at all). Each consecutive pair in a leg is joined `R<i>_B` ->
    `R<j>_A` on that leg's own lane, offset from the pads' centre line so the
    two legs' wires never share a track. Every coordinate comes from the
    generator's own reported `ports[]`.

    Returns one record per drawn link, for the evidence record.
    """
    ports = _ports_by_name(report)
    count = sum(1 for name in ports if name.endswith("_A"))
    bbox = {
        "x0": report["bbox_um"]["x0"] + origin["x"],
        "x1": report["bbox_um"]["x1"] + origin["x"],
    }
    links: list[dict[str, Any]] = []
    for leg in range(legs):
        indices = list(range(leg, count, legs))
        lane = (leg - (legs - 1) / 2.0) * (2 * RES_LANE_OFFSET_UM)
        for src, dst in zip(indices, indices[1:]):
            a = ports[f"R{src}_B"]
            b = ports[f"R{dst}_A"]
            ax = float(a["x_um"]) + origin["x"]
            ay = float(a["y_um"]) + origin["y"] + lane
            bx = float(b["x_um"]) + origin["x"]
            by = float(b["y_um"]) + origin["y"] + lane
            # Each series link is its own electrical node (the two unit
            # resistors it joins are in series, not shorted), so it is tagged
            # separately for the drawn-short check.
            net_id = f"{block_id}:leg{leg}:{src}-{dst}"
            bus.net(net_id)
            bus.via(ax, ay)
            bus.via(bx, by)
            # Routed, not hardcoded: a same-row link is one straight segment
            # on the leg's own lane, but a fold turn puts both legs' links in
            # the same corner, so the router has to be free to pick a
            # different jog lane for the second one.
            hop = None
            if abs(ay - by) > 1e-6:
                # A boustrophedon fold turn: both legs' links land in the same
                # corner of the array, and the row band between them is full
                # of the other leg's lane wires. Take the turn *outside* the
                # array instead, on a per-leg vertical lane in the placement
                # channel the floorplan already leaves there.
                side = 1.0 if (ax + bx) / 2.0 > (bbox["x0"] + bbox["x1"]) / 2.0 else -1.0
                for step in (1.0, 1.8, 2.6):
                    turn_x = (
                        (bbox["x1"] if side > 0 else bbox["x0"])
                        + side * (step + leg * 0.6)
                    )
                    hop = _connect_path(
                        bus,
                        net_id,
                        [(ax, ay), (turn_x, ay), (turn_x, by), (bx, by)],
                    )
                    if hop:
                        break
            if hop is None:
                hop = _connect(bus, net_id, (ax, ay), (bx, by))
            links.append(
                {
                    "leg": leg,
                    "from": f"R{src}_B",
                    "to": f"R{dst}_A",
                    "routed": hop is not None,
                }
            )
    return links


def bus_bjt_parallel(
    bus: "met1_bus.Met1Bus",
    nets: dict[str, str],
    report: dict[str, Any],
    origin: dict[str, float],
) -> list[dict[str, Any]]:
    """Tie a `bjt_array`'s unit emitters into one node and its unit base ties
    into another.

    `bjt_array` reports every unit's emitter pad on one set of x columns and
    every unit's base tie on a second, interleaved set, with the units stacked
    in rows. So each column gets a riser joining its own pads, the emitter
    risers collect on a trunk drawn *above* the top row and the base risers on
    a trunk *below* the bottom row. Because every emitter riser stops below
    the base trunk and every base riser stops above the emitter trunk, no two
    wires of the two nets ever cross -- the bus needs no jogs and no second
    via level.

    Returns one record per net, for the evidence record.
    """
    ports = _ports_by_name(report)

    def collect(suffix: str) -> dict[float, list[float]]:
        columns: dict[float, list[float]] = {}
        for name, port in ports.items():
            if not name.startswith("Q") or not name.endswith(suffix):
                continue
            columns.setdefault(
                round(float(port["x_um"]) + origin["x"], 4), []
            ).append(float(port["y_um"]) + origin["y"])
        return columns

    records: list[dict[str, Any]] = []
    emitters = collect("_E")
    bases = collect("_B")
    all_ys = [y for ys in emitters.values() for y in ys] + [
        y for ys in bases.values() for y in ys
    ]
    top_trunk = max(all_ys) + BJT_TRUNK_CLEARANCE_UM
    bottom_trunk = min(all_ys) - BJT_TRUNK_CLEARANCE_UM

    for suffix, columns, trunk_y in (
        ("_E", emitters, top_trunk),
        ("_B", bases, bottom_trunk),
    ):
        if not columns:
            continue
        bus.net(nets[suffix])
        for x, ys in sorted(columns.items()):
            for y in ys:
                bus.via(x, y)
            bus.vseg(x, min(ys + [trunk_y]), max(ys + [trunk_y]))
        xs = sorted(columns)
        bus.hseg(min(xs), max(xs), trunk_y)
        records.append(
            {
                "terminal": suffix.lstrip("_"),
                "net": nets[suffix],
                "columns": len(columns),
                "pads": sum(len(v) for v in columns.values()),
                "trunk_y_um": round(trunk_y, 3),
                "trunk_x0_um": round(min(xs), 3),
                "trunk_x1_um": round(max(xs), 3),
            }
        )
    return records


# ---------------------------------------------------------------------------
# MOS finger bussing (the payoff of 2AMLogic/klayout-tools#461 / #474)
# ---------------------------------------------------------------------------
#: Clearance (um) between a MOS block's own bbox and the innermost of the
#: vertical spines `bus_mos_comb` runs beside it.
MOS_SPINE_CLEARANCE_UM = 0.6
#: Centre-to-centre pitch (um) between adjacent spines. A met1 wire is
#: `met1_bus.WIRE_WIDTH_UM` (0.24) wide and the deck's `met1.space.1` is 0.14,
#: so 0.4 is the tightest legal pitch.
MOS_SPINE_PITCH_UM = 0.4
#: Minimum centre-to-centre pitch (um) between the horizontal *trunk lanes*
#: `bus_mos_comb` packs inside one device row, for the same reason as
#: MOS_SPINE_PITCH_UM above: 0.24 um of met1 plus the deck's 0.14 um
#: `met1.space.1` is 0.38, so 0.4 is the tightest legal pitch.
#:
#: The lane spacing was derived purely from the device row's own height
#: (`band_height / (lanes + 1)`) until issue #285. That is fine for every
#: block drawn before it -- the narrowest device row in this cell is 6 um
#: (amp_pmirr, W=6) carrying 3 lanes, i.e. 1.5 um of pitch, and the tightest
#: of all is amp_nmirr's 8 um row carrying 5 lanes at 1.33 um -- so this
#: floor is a no-op on all of them and the flow reproduces byte-identically.
#: It is not fine for the startup injector's MPC1/MPC2 reference, whose
#: devices are W=1: three lanes in a 1 um row derives a 0.25 um pitch, and
#: the result was 6 drawn-short conflicts and 7 `met1.space.1` violations --
#: a geometry the drawn-short check caught and DRC confirmed, but which the
#: old formula had no way to refuse. A floor makes the failure mode "raise
#: before drawing" instead of "draw a short".
MOS_LANE_PITCH_UM = 0.4
#: Distances (um) past the block edge a comb's escape stub is tried at, nearest
#: first. Several, because two neighbouring blocks' escape stubs share the
#: placement channel between them and can land on the same track.
#:
#: Deliberately **short**. A block's escape stubs fan out at every one of its
#: lane heights, so together they are a wall across the channel for anything
#: trying to pass vertically. At 4 um into a 12 um channel, two facing blocks'
#: fans met in the middle and sealed it -- which is what left `GDRV` and the
#: `D1`/`D2` pair unroutable with every ordering the search tried. Keeping the
#: fans hugging their own block leaves the middle of each placement channel
#: open, which is what those channels are for.
MOS_ESCAPE_UM = (1.2, 1.6, 2.0, 0.8, 2.4)


def _mos_rows(
    report: dict[str, Any], origin: dict[str, float]
) -> list[tuple[float, float]]:
    """The `diff_pair`'s device rows, bottom-first, as (y0, y1) diffusion
    bands in composed-cell coordinates.

    Derived from the generator's own reported source/drain ports -- each is
    reported at its pad's centre with `width_um` equal to the device width,
    i.e. the pad's full height -- never from a re-read of the block's GDS or
    from re-deriving the generator's placement arithmetic here.
    """
    bands: dict[float, tuple[float, float]] = {}
    for port in report["ports"]:
        layer = port.get("layer") or {}
        if [layer.get("layer"), layer.get("datatype")] != met1_bus.LI1_LAYER:
            continue
        # `TAP_S` is a guard-ring tap, not a device pad, and would otherwise
        # look like a third (zero-height) device row.
        if not re.fullmatch(r"[MQ]\d+_\d+_[SD]", port["name"]):
            continue
        centre = float(port["y_um"]) + origin["y"]
        half = float(port["width_um"]) / 2.0
        bands[round(centre, 4)] = (centre - half, centre + half)
    return [bands[key] for key in sorted(bands)]


def _band_index(bands: list[tuple[float, float]], y: float) -> int:
    """Which device row a port at `y` belongs to.

    A source/drain port sits at its band's centre; a gate port sits on the
    landing pad just above its band's top edge, and below the next band's
    bottom edge -- so "the last band whose bottom edge is at or below y" is
    the right rule for both, and needs no per-port-kind special case.
    """
    index = 0
    for i, (y0, _) in enumerate(bands):
        if y >= y0 - 1e-6:
            index = i
    return index


def mos_group_pads(
    block_id: str,
    report: dict[str, Any],
    origin: dict[str, float],
    device: str,
    terminal: str,
) -> list[tuple[str, float, float, bool]]:
    """Every finger pad of one schematic device's one terminal, as
    `(port_name, x, y, is_gate)` in composed-cell coordinates.

    Unlike the previous increment's centroid-nearest single-pad pick, this
    returns *all* of them: bussing every finger of a split group into one
    node is what lets `klt lvs`'s `combine_devices` collapse them into the
    `m=N` device the schematic states. The half binding still goes through
    MOS_HALVES, so a node can only land on the transistor the schematic
    names (layout/generator-notes.md#mos-half-note).
    """
    entry = MOS_HALVES[block_id]
    half = entry["devices"][device]
    if terminal == "gate":
        suffix = "_G"
        want_layer = [66, 20]  # poly.drawing -- where a gate port is reported
    elif terminal in ("drain", "source"):
        suffix = entry[f"{terminal}_suffix"]
        want_layer = met1_bus.LI1_LAYER
    else:
        raise ValueError(
            f"{block_id}.{device}: unknown terminal {terminal!r} "
            "(want 'drain', 'source' or 'gate')"
        )
    pads: list[tuple[str, float, float, bool]] = []
    for port in report["ports"]:
        name = port["name"]
        if not name.startswith(f"{half}_") or not name.endswith(suffix):
            continue
        layer = port.get("layer") or {}
        if [layer.get("layer"), layer.get("datatype")] != want_layer:
            continue
        pads.append(
            (
                name,
                float(port["x_um"]) + origin["x"],
                float(port["y_um"]) + origin["y"],
                terminal == "gate",
            )
        )
    if not pads:
        raise KeyError(
            f"{block_id}.{device}: no '{suffix}' ports on half {half}"
        )
    return pads


def bus_mos_comb(
    bus: "met1_bus.Met1Bus",
    block_id: str,
    report: dict[str, Any],
    origin: dict[str, float],
    spine_side: str,
    groups: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Bus every finger of every schematic device in one MOS block, one comb
    per electrical node, and return each node's off-block escape points.

    See layout/generator-notes.md#mos-comb-note for why the trunks run
    inside the device rows. The rest
    of the structure exists to make the whole comb set **planar on one metal
    layer**, which is the only way it can be drawn at all without a second
    routing metal the extraction deck would model:

    * a node's lane index is its position in `groups`;
    * in the **bottom** row lanes descend with that index and in the **top**
      row they ascend, so node `k`'s row-to-row span is strictly inside node
      `k+1`'s;
    * every spine sits on `spine_side`, ordered outward by the same index, so
      an outer node's trunk always passes an inner node's spine strictly
      above or below that spine -- never through it;
    * every escape leaves on the **opposite** side, as a straight
      continuation of the node's own trunk. That side carries no spines at
      all, so the escapes are parallel horizontal lines at distinct y and
      cannot cross each other either.

    The last point is what a first cut of this function got wrong: with the
    connection point taken on the spine itself, an inner node was walled in
    by every outer node's spine and six of the twelve schematic nets could
    not be routed out of their own block. Mixing spine sides within one block
    does not fix it -- the nesting order that keeps a west escape clear is
    exactly the one that blocks an east escape -- so the side is a per-block
    choice, made where the block's neighbours are.

    The drawn-short check in `met1_bus.Met1Bus.conflicts` is the proof of all
    of the above, not this docstring.
    """
    bands = _mos_rows(report, origin)
    if len(bands) != 2:
        raise ValueError(
            f"block '{block_id}': bus_mos_comb needs exactly two device rows "
            f"(the lane nesting above assumes it); found {len(bands)}"
        )
    if spine_side not in ("W", "E"):
        raise ValueError(f"block '{block_id}': spine_side must be 'W' or 'E'")
    bbox = report["bbox_um"]
    west = bbox["x0"] + origin["x"]
    east = bbox["x1"] + origin["x"]
    lanes = len(groups)
    #: Escape side: the block edge the trunks continue past, and the sign of
    #: "outward" there.
    edge_x = east if spine_side == "W" else west
    outward = 1.0 if spine_side == "W" else -1.0

    records: list[dict[str, Any]] = []
    # Each node's pads, resolved once up front, so a *row* can be lane-indexed
    # by the nodes that actually reach into it rather than by every node on the
    # block. The two indices agree -- and this whole pre-pass is a no-op --
    # whenever every node has pads in both rows, which is true of every block
    # drawn with `splits >= 2`: `diff_pair` interleaves both devices' units
    # into both rows in a cross-quad, so each node is present in both. It is
    # NOT true at `splits=1` (the injector's MPC1/MPC2 reference, issue #285),
    # where each device is a single unit in a single row: there, three nodes
    # on the block means at most two in any one row, and lane-indexing by the
    # block-wide position would leave a gap wide enough to push the outermost
    # lane past the row's own edge.
    #
    # Ordering -- not just count -- is what the comb's planarity argument
    # rests on (see this function's docstring), so the per-row index is a
    # *dense rank* of the block-wide order, never a re-ordering of it: node
    # k's lane stays strictly nearer the row gap than node k+1's in every row
    # both appear in, which is what keeps an outer node's trunk clear of an
    # inner node's spine.
    group_pads: list[list[tuple[str, float, float, bool]]] = []
    for spec in groups:
        pads_of: list[tuple[str, float, float, bool]] = []
        for device, terminal in spec["terminals"]:
            pads_of.extend(
                mos_group_pads(block_id, report, origin, device, terminal)
            )
        group_pads.append(pads_of)
    band_members: list[list[int]] = [
        [
            gi
            for gi, pads_of in enumerate(group_pads)
            if any(_band_index(bands, p[2]) == bi for p in pads_of)
        ]
        for bi in range(len(bands))
    ]

    for index, spec in enumerate(groups):
        net = spec["net"]
        offset = MOS_SPINE_CLEARANCE_UM + index * MOS_SPINE_PITCH_UM
        spine_x = west - offset if spine_side == "W" else east + offset

        pads = group_pads[index]

        bus.net(net)
        lane_ys: list[float] = []
        escapes: list[tuple[str, float, float]] = []
        gates = 0
        for band_index, (y0, y1) in enumerate(bands):
            in_band = [p for p in pads if _band_index(bands, p[2]) == band_index]
            if not in_band:
                continue
            # Lanes are spread across the row's own height, but never closer
            # than met1 can legally be drawn (MOS_LANE_PITCH_UM). A row too
            # short to hold its own lanes at that pitch is refused here
            # rather than drawn as a short: the shapes would be legal metal
            # belonging to two different nodes, which is exactly the class of
            # error `Met1Bus.conflicts` exists to catch after the fact.
            members = band_members[band_index]
            band_lanes = len(members)
            rank = members.index(index)
            step = max((y1 - y0) / (band_lanes + 1), MOS_LANE_PITCH_UM)
            if band_lanes * step > (y1 - y0) + 1e-9:
                raise ValueError(
                    f"block '{block_id}': device row {band_index} is "
                    f"{y1 - y0:.3f} um tall, too short for {band_lanes} bus "
                    f"lanes at the {MOS_LANE_PITCH_UM} um minimum met1 pitch "
                    f"({band_lanes * step:.3f} um needed). Move a node off "
                    "this block's comb onto a direct pad terminal, or draw "
                    "the group with more device width."
                )
            lane_y = (
                y1 - (rank + 1) * step
                if band_index == 0
                else y0 + (rank + 1) * step
            )
            lane_ys.append(lane_y)
            xs = [spine_x, edge_x]
            for _name, px, py, is_gate in in_band:
                if is_gate:
                    bus.gate_contact(px, py, lane_y)
                    gates += 1
                bus.via(px, lane_y)
                xs.append(px)
            bus.hseg(min(xs), max(xs), lane_y)
            # The escape stub is the only part of a comb that leaves the
            # block's own footprint on the escape side, so it is the only part
            # that can meet a *neighbouring* block's comb. Drawn guarded, and
            # tried at a few lengths: a stub that cannot be placed at all
            # leaves the terminal at the block edge rather than failing the
            # whole comb.
            # The outermost node -- and only it -- can also escape on the
            # spine side: nothing of this block's is drawn beyond its own
            # spine, so extending its trunk past it crosses nothing. Every
            # inner node is walled in by the outer spines, which is why the
            # `groups` order is load-bearing: put the node whose partner
            # blocks lie on the spine side last.
            sides = [(edge_x, outward, "far")]
            if index == lanes - 1:
                sides.append((spine_x, -outward, "spine"))
            for from_x, direction, tag in sides:
                reach = from_x
                for distance in MOS_ESCAPE_UM:
                    target = from_x + direction * distance
                    if _draw_guarded(
                        bus, net, [(from_x, lane_y), (target, lane_y)]
                    ):
                        reach = target
                        break
                escapes.append(
                    (f"{block_id}:{net}:{tag}{band_index}", reach, lane_y)
                )
        if not lane_ys:  # pragma: no cover -- every device has pads in both rows
            raise ValueError(f"block '{block_id}' net {net}: no pads found")
        if len(lane_ys) > 1:
            bus.vseg(spine_x, min(lane_ys), max(lane_ys))
        records.append(
            {
                "net": net,
                "spine_side": spine_side,
                "terminals": [f"{d}.{t}" for d, t in spec["terminals"]],
                "pads": len(pads),
                "gate_contacts": gates,
                "spine_x_um": round(spine_x, 3),
                "escapes": [
                    [name, round(x, 3), round(y, 3)] for name, x, y in escapes
                ],
            }
        )
    return records


#: How many parallel tracks :func:`free_channels` offers per placement channel,
#: and their pitch (um). One track per channel is what the previous increment
#: had, and it meant a channel could carry exactly one node.
CHANNEL_TRACKS = 4
CHANNEL_TRACK_PITCH_UM = 1.2
#: How far (um) the first track sits from the block edge it is derived from.
#: Must clear that block's own comb escape stubs (MOS_ESCAPE_UM), or the
#: nearest track lands exactly on the stub ends and every path through it is
#: rejected -- which is precisely what a first cut did, with the track offset
#: and the stub length both 1.2 um.
CHANNEL_TRACK_OFFSET_UM = 3.0
#: How many tracks near each endpoint :func:`_channel_paths` draws from. Every
#: block edge contributes tracks, so the full set is ~90 per axis and using all
#: of it would mean tens of thousands of candidate paths per hop; a route's
#: useful turn is near one of its own ends.
#:
#: A first cut instead kept a global "best 26" ordered by how many block bboxes
#: each track crosses. That silently threw away every usable track: the only
#: tracks crossing *no* block on this floorplan are the ones outside the whole
#: cell, so the 26 survivors were all at x < 0 or x > 300 and the placement
#: channels between neighbours -- the entire point of the exercise -- never
#: appeared in a candidate path.
CHANNEL_NEAR_TRACKS = 8
#: How many tracks near each endpoint the double-dogleg path family draws from.
#: Squared into the candidate count, so smaller still.
CHANNEL_DOGLEG_TRACKS = 5

#: Detour lanes (um, relative to the straight elbow) the router below tries
#: when a direct elbow would collide with an already-drawn net. Small, ordered
#: outward: the first that clears wins, so a route only detours as far as it
#: must.
DETOUR_OFFSETS_UM = [0.0] + [
    sign * 0.4 * step for step in range(1, 121) for sign in (1.0, -1.0)
]


#: The node that vetoed the most recent rolled-back path, so a hop that never
#: routes can say *what* stopped it instead of only that it failed.
_LAST_BLOCKER: list[str] = []

#: How many times each net vetoed a candidate path during the *current*
#: :func:`_connect` call (reset there, tallied by :func:`_draw_guarded`).
#: `_LAST_BLOCKER` alone is order-dependent -- it is whichever candidate
#: happened to be tried last, not the net actually responsible for most of
#: the congestion -- which made a hop's own "blocked_by" attribution
#: misleading on a floorplan where *several* nets contest the same corridor
#: (issue #62's `matching-plan.md` Section 7g: the three still-unrouted
#: schematic hops are each rejected by 3 to 20 distinct already-drawn nets --
#: including, for `VSS`, thirteen segments of the resistor ladder's own
#: intra-block bus -- not by the single net their old `blocked_by` value
#: named, which in two of the three cases is not even the largest
#: contributor). `_connect`'s caller surfaces this as
#: `blocked_by_counts` on a failed hop, ordered most-frequent first, so a
#: future increment reading the record does not have to re-run a standalone
#: diagnostic to see that.
_BLOCKER_COUNTS: "Counter[str]" = Counter()


def _draw_guarded(
    bus: "met1_bus.Met1Bus", net: str, points: list[tuple[float, float]]
) -> bool:
    """Draw an orthogonal met1 polyline, rolling it back if it would collide.

    Returns True when the path was kept. "Collide" means any new rectangle
    coming within the deck's `met1.space.1` clearance of an already-drawn
    rectangle belonging to a *different* electrical node -- i.e. a drawn short
    or a spacing violation. Rolling back rather than drawing-and-reporting is
    what lets the caller try the next detour lane.
    """
    shape_mark = len(bus.shapes)
    rect_mark = len(bus.met1_rects)
    # Restored on rollback along with the geometry: without it `wire_count`
    # tallies every *attempted* segment, including the tens of thousands a
    # congested hop's search draws and takes straight back, so the report's
    # `met1_wire_count` describes the search rather than the layout.
    wire_mark = bus.wire_count
    bus.net(net)
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        if x0 != x1 and y0 != y1:
            raise ValueError("path segments must be orthogonal")
        if x0 == x1:
            bus.vseg(x0, y0, y1)
        else:
            bus.hseg(x0, x1, y0)
    eps = 0.14 - 1e-9
    for _, ax0, ay0, ax1, ay1 in bus.met1_rects[rect_mark:]:
        for net_b, bx0, by0, bx1, by1 in bus.met1_near(ax0, ay0, ax1, ay1, eps):
            if net_b == net:
                # Same node: touching or overlapping is the normal case (every
                # elbow shares a corner with its own next segment, every via
                # pad sits under its own wire). *Near but not touching* is
                # different -- it is a notch, and `met1.space.1` applies to two
                # edges of one net exactly as it does to two nets. This is what
                # a first cut of the multi-track channel search shipped: DRC
                # caught one 0.12 um same-net gap that this check, looking only
                # at other nodes, had waved through.
                if ax0 <= bx1 and bx0 <= ax1 and ay0 <= by1 and by0 <= ay1:
                    continue
            del bus.shapes[shape_mark:]
            bus.truncate_met1(rect_mark)
            bus.wire_count = wire_mark
            _LAST_BLOCKER.clear()
            _LAST_BLOCKER.append(net_b)
            _BLOCKER_COUNTS[net_b] += 1
            return False
    return True


def _connect_path(
    bus: "met1_bus.Met1Bus", net: str, points: list[tuple[float, float]]
) -> dict[str, Any] | None:
    """Try one explicit orthogonal path; return its record, or None if it
    would collide with another node."""
    if not _draw_guarded(bus, net, points):
        return None
    return {"points": [[round(x, 3), round(y, 3)] for x, y in points]}


def free_channels(
    reports: dict[str, dict[str, Any]],
    origins: dict[str, dict[str, float]],
) -> dict[str, list[float]]:
    """Candidate vertical and horizontal tracks the open-channel router may
    cross the floorplan on.

    met1 sits above every block's li1, so a *block* is not an obstacle to this
    router -- only another node's already-drawn met1 is. The placement gaps are
    still the right lanes to prefer, because that is where the previously-drawn
    nets are sparsest: BLOCK_MARGIN_UM/ROW_MARGIN_UM exist precisely to leave
    them empty.

    Derived **per block edge**, not from the union of every block's span. The
    union is what a first cut used, and on this floorplan it is nearly useless:
    the row-1 and row-2 blocks overlap in x with the row-0 blocks, so merging
    every span collapses ten blocks into two x intervals and leaves exactly two
    usable vertical tracks -- both outside the whole cell. The 12 um channels
    the placement deliberately leaves *between* neighbours in a row disappear
    from the candidate set entirely, and six schematic nets were reported
    unroutable as a direct result. Each block edge contributes its own tracks
    here, so those channels are back.

    Duplicates are dropped and the result is ordered by how many blocks a track
    passes over, fewest first, so a hop tries the genuinely free lanes before
    the ones that only look free.
    """
    spans: dict[str, list[tuple[float, float]]] = {"x": [], "y": []}
    for bid, report in reports.items():
        bbox = report["bbox_um"]
        if bbox["x1"] - bbox["x0"] <= 0 or bbox["y1"] - bbox["y0"] <= 0:
            continue  # the zero-area bus overlay is not a block
        spans["x"].append((bbox["x0"] + origins[bid]["x"], bbox["x1"] + origins[bid]["x"]))
        spans["y"].append((bbox["y0"] + origins[bid]["y"], bbox["y1"] + origins[bid]["y"]))

    lanes: dict[str, list[float]] = {}
    for axis, intervals in spans.items():
        candidates: list[float] = []
        for lo, hi in intervals:
            for step in range(CHANNEL_TRACKS):
                out = CHANNEL_TRACK_OFFSET_UM + step * CHANNEL_TRACK_PITCH_UM
                candidates.append(round(lo - out, 3))
                candidates.append(round(hi + out, 3))
        # The margins outside the content are lanes too, and are the only way
        # out for a terminal boxed in at a corner of the floorplan.
        margin = RING_MARGIN_UM / 2.0
        outer_lo = min(lo for lo, _ in intervals) - margin
        outer_hi = max(hi for _, hi in intervals) + margin
        for step in range(CHANNEL_TRACKS):
            candidates.append(round(outer_lo + step * CHANNEL_TRACK_PITCH_UM, 3))
            candidates.append(round(outer_hi - step * CHANNEL_TRACK_PITCH_UM, 3))

        seen: set[float] = set()
        unique = [t for t in candidates if not (t in seen or seen.add(t))]
        unique.sort()
        lanes[axis] = unique
    return lanes


def _channel_paths(
    a: tuple[float, float],
    b: tuple[float, float],
    channels: dict[str, list[float]],
) -> list[list[tuple[float, float]]]:
    """Paths that leave the source into a free channel, cross on a free band,
    and drop into the destination -- the shape a route across the whole
    floorplan actually needs, which no elbow or single-jog Z can express."""
    (ax, ay), (bx, by) = a, b
    all_xs = channels.get("x", [])
    all_ys = channels.get("y", [])

    def near(tracks: list[float], *values: float, limit: int) -> list[float]:
        chosen: list[float] = []
        for value in values:
            for track in sorted(tracks, key=lambda t: abs(t - value))[:limit]:
                if track not in chosen:
                    chosen.append(track)
        return chosen

    xs = near(all_xs, ax, bx, limit=CHANNEL_NEAR_TRACKS)
    ys = near(all_ys, ay, by, limit=CHANNEL_NEAR_TRACKS)
    paths: list[list[tuple[float, float]]] = []
    for cx in xs:
        for cy in ys:
            paths.append([(ax, ay), (cx, ay), (cx, cy), (bx, cy), (bx, by)])
            paths.append([(ax, ay), (ax, cy), (cx, cy), (cx, by), (bx, by)])
    # Double-dogleg: leave the source on one track, cross on a band, and come
    # in to the destination on a *different* track. The single-track forms
    # above cannot express "the lane that gets me out is not the lane that
    # gets me in", which is exactly what a hop between two blocks whose
    # escapes face opposite ways needs -- `D1` and `D2` (amp_nmirr's west fan
    # to amp_input_pair's east fan) have no other shape available at all.
    # Bounded by only offering the tracks nearest each end.
    near_a = near(all_xs, ax, limit=CHANNEL_DOGLEG_TRACKS)
    near_b = near(all_xs, bx, limit=CHANNEL_DOGLEG_TRACKS)
    for cy in ys:
        for cx1 in near_a:
            for cx2 in near_b:
                if cx1 == cx2:
                    continue
                paths.append(
                    [(ax, ay), (cx1, ay), (cx1, cy), (cx2, cy), (cx2, by), (bx, by)]
                )
    near_a_y = near(all_ys, ay, limit=CHANNEL_DOGLEG_TRACKS)
    near_b_y = near(all_ys, by, limit=CHANNEL_DOGLEG_TRACKS)
    for cx in xs:
        for cy1 in near_a_y:
            for cy2 in near_b_y:
                if cy1 == cy2:
                    continue
                paths.append(
                    [(ax, ay), (ax, cy1), (cx, cy1), (cx, cy2), (bx, cy2), (bx, by)]
                )
    # Sort by length: a channel pair that happens to sit near both ends is a
    # short detour and should be preferred over one that crosses the cell.
    paths.sort(
        key=lambda p: sum(
            abs(q[0] - r[0]) + abs(q[1] - r[1]) for q, r in zip(p, p[1:])
        )
    )
    return paths


def _connect(
    bus: "met1_bus.Met1Bus",
    net: str,
    a: tuple[float, float],
    b: tuple[float, float],
    channels: dict[str, list[float]] | None = None,
) -> dict[str, Any] | None:
    """Join two met1 points, trying elbows, then floorplan channels, then
    Z-detours, until one clears."""
    _BLOCKER_COUNTS.clear()
    (ax, ay), (bx, by) = a, b
    for points in (
        [(ax, ay), (bx, ay), (bx, by)],
        [(ax, ay), (ax, by), (bx, by)],
    ):
        if _draw_guarded(bus, net, points):
            return {
                "detour_um": 0.0,
                "points": [[round(x, 3), round(y, 3)] for x, y in points],
            }
    for points in _channel_paths(a, b, channels or {}):
        if _draw_guarded(bus, net, points):
            return {
                "detour_um": None,
                "via_channel": True,
                "points": [[round(x, 3), round(y, 3)] for x, y in points],
            }
    for offset in DETOUR_OFFSETS_UM:
        candidates = [
            [(ax, ay), (bx, ay), (bx, by)],  # horizontal first
            [(ax, ay), (ax, by), (bx, by)],  # vertical first
        ]
        if offset:
            # Z-detours on both an intermediate row (mid_y) and an
            # intermediate column (mid_x), taken from either end -- a lane
            # that is congested next to the source is often free next to the
            # destination.
            candidates = [
                [(ax, ay), (ax, ay + offset), (bx, ay + offset), (bx, by)],
                [(ax, ay), (ax + offset, ay), (ax + offset, by), (bx, by)],
                [(ax, ay), (ax, by + offset), (bx, by + offset), (bx, by)],
                [(ax, ay), (bx + offset, ay), (bx + offset, by), (bx, by)],
            ] + candidates
            # Four-segment escapes: leave the source's own column, cross on a
            # free row, drop on a column shifted clear of the destination
            # block's other escape stubs, then come in. The three-segment
            # forms above cannot express "clear of both ends at once", which
            # is what a net crossing a whole 100 um array needs.
            for shift in (1.2, -1.2, 2.4, -2.4, 3.6, -3.6):
                candidates = [
                    [
                        (ax, ay),
                        (ax, ay + offset),
                        (bx + shift, ay + offset),
                        (bx + shift, by),
                        (bx, by),
                    ],
                    [
                        (ax, ay),
                        (ax + shift, ay),
                        (ax + shift, by + offset),
                        (bx, by + offset),
                        (bx, by),
                    ],
                ] + candidates
        for points in candidates:
            if _draw_guarded(bus, net, points):
                return {
                    "detour_um": offset,
                    "points": [[round(x, 3), round(y, 3)] for x, y in points],
                }
    # Last resort: lift the hop onto the met2 escape plane. Deliberately last,
    # not first -- see layout/generator-notes.md#met2-escape-note.
    if MET2_ESCAPE_ENABLED:
        return _connect_met2(bus, net, a, b)
    return None


#: Whether :func:`_connect` may fall back to the met2 escape plane. Always
#: True in the flow; the met1-only router tests flip it off so they can keep
#: asserting what the *met1* search does when it runs out of corridor, which
#: is a different question from what the whole router does.
MET2_ESCAPE_ENABLED = True

#: Lateral offsets (um) a met2 escape tries for its via1 drop point when the
#: hop's own endpoint has no room for the 0.32 um met1 landing pad the via
#: stack needs. Each is reached by a short guarded met1 stub from the endpoint,
#: so the drop still lands on the net's own metal.
MET2_DROP_OFFSETS_UM = (0.0, 0.4, -0.4, 0.8, -0.8, 1.6, -1.6)
#: Intermediate-lane offsets (um) a met2 Z-detour tries when neither plain
#: L-shape clears an already-drawn met2 wire of another node.
MET2_DETOUR_OFFSETS_UM = (0.0, 1.2, -1.2, 3.0, -3.0, 6.0, -6.0)


def _draw_guarded_met2(
    bus: "met1_bus.Met1Bus", net: str, points: list[tuple[float, float]]
) -> bool:
    """:func:`_draw_guarded`, on the met2 escape plane.

    Same contract, same rollback, different plane and threshold (sky130's
    `m2.2`, 0.14 um). It has to exist separately rather than be a parameter of
    the met1 version because the two planes are independent conductors: met2
    crossing over another node's met1 is ordinary routing, and that is the
    whole reason this escape hatch works.
    """
    shape_mark = len(bus.shapes)
    rect_mark = len(bus.met2_rects)
    # Restored on rollback along with the geometry, for the same reason
    # _draw_guarded's wire_mark is: without it `met2_wire_count` would tally
    # every attempted segment rather than the ones that survive.
    wire_mark = bus.met2_wire_count
    bus.net(net)
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        if x0 != x1 and y0 != y1:
            raise ValueError("path segments must be orthogonal")
        if x0 == x1:
            bus.vseg2(x0, y0, y1)
        else:
            bus.hseg2(x0, x1, y0)
    eps = met1_bus.MET2_SPACE_UM - 1e-9
    for _, ax0, ay0, ax1, ay1 in bus.met2_rects[rect_mark:]:
        for net_b, bx0, by0, bx1, by1 in bus.met2_near(ax0, ay0, ax1, ay1, eps):
            if net_b == net:
                # Same-node notch check, identical in intent to _draw_guarded's.
                if ax0 <= bx1 and bx0 <= ax1 and ay0 <= by1 and by0 <= ay1:
                    continue
            del bus.shapes[shape_mark:]
            bus.truncate_met2(rect_mark)
            bus.met2_wire_count = wire_mark
            _LAST_BLOCKER.clear()
            _LAST_BLOCKER.append(net_b)
            _BLOCKER_COUNTS[f"met2:{net_b}"] += 1
            return False
    return True


def _met2_drop(
    bus: "met1_bus.Met1Bus", net: str, x: float, y: float
) -> tuple[float, float] | None:
    """Place a via1 stack on this net's own met1 at or near `(x, y)`.

    Returns the drop point actually used, or None if no offset had room. The
    via stack's met1 landing pad (0.32 um, sized by `via.4a`/`via.5a`) is
    wider than the 0.24 um wire that reaches it, so it can foul a neighbour
    the wire itself cleared; the offsets walk the pad along a short guarded
    met1 stub until one fits, rather than declaring the hop unroutable
    because its exact endpoint was 0.04 um too tight.

    Checks the whole via1 stack against a foreign node before committing an
    offset, not just the met1 half of it: the met2 landing pad (`m2.4`/
    `m2.5`) and the via1 cut itself (`via.2`) can each foul a neighbour the
    met1 pad clears. `conflicts()` and `met2_drc.py` both still gate the
    flow, so an unchecked stack could never *ship*, but it could turn a
    backtrackable case into a hard flow failure instead of trying the next
    offset -- the same reason the met1 pad is checked here rather than left
    to those later gates.

    A landing pad is also rejected when it *notches its own node's* metal --
    the rule :func:`_draw_guarded` already applies to wires, applied here to
    the pad. It is not redundant with that check, because the pad is 0.32 um
    where the stub reaching it is 0.24: the pad overhangs its own stub by
    0.04 um on each side, and that overhang can sit inside `met1.space.1` of
    a wire of the same net that the stub itself cleared by overlapping it.
    `met1.space.1` does not care whose net the two edges belong to; only
    *touching* is exempt. Found by exactly that shape -- one 0.12 um same-net
    gap between a drop pad and its own net's wire, invisible to
    `conflicts()` (which compares different nets only) and reported by
    `klt drc` alone (issue #91's re-run).
    """
    half = met1_bus.MET1_VIA1_LANDING_UM / 2.0
    eps = 0.14 - 1e-9
    met2_half = met1_bus.MET2_LANDING_UM / 2.0
    met2_eps = met1_bus.MET2_SPACE_UM - 1e-9
    via1_gap = met1_bus.VIA1_UM + met1_bus.VIA1_SPACE_UM - 1e-9

    def _pad_fouled(
        near: Any,  # the met1_near/met2_near generators of (net, x0, y0, x1, y1)
        x0: float,
        y0: float,
        x1: float,
        y1: float,
    ) -> str | None:
        """The first neighbour this pad may not sit next to, if any: another
        node at all, or its own node *without* touching (a notch)."""
        for net_b, bx0, by0, bx1, by1 in near:
            if net_b != net:
                return net_b
            if not (x0 <= bx1 and bx0 <= x1 and y0 <= by1 and by0 <= y1):
                return f"{net_b} (same-node notch)"
        return None

    for axis in ("x", "y"):
        for offset in MET2_DROP_OFFSETS_UM:
            dx, dy = (offset, 0.0) if axis == "x" else (0.0, offset)
            if offset == 0.0 and axis == "y":
                continue  # already tried as the x-axis zero offset
            px, py = x + dx, y + dy
            mark = bus.mark()
            if offset != 0.0 and not _draw_guarded(bus, net, [(x, y), (px, py)]):
                bus.restore(mark)
                continue
            # Does the wider landing pad itself fit, on either plane -- and
            # does the via1 cut itself clear another node's cut?
            fouled = False
            blocker = _pad_fouled(
                bus.met1_near(px - half, py - half, px + half, py + half, eps),
                px - half, py - half, px + half, py + half,
            )
            if blocker is not None:
                fouled = True
                _BLOCKER_COUNTS[f"met2drop:{blocker}"] += 1
            if not fouled:
                blocker = _pad_fouled(
                    bus.met2_near(
                        px - met2_half, py - met2_half,
                        px + met2_half, py + met2_half, met2_eps,
                    ),
                    px - met2_half, py - met2_half,
                    px + met2_half, py + met2_half,
                )
                if blocker is not None:
                    fouled = True
                    _BLOCKER_COUNTS[f"met2drop:{blocker}"] += 1
            if not fouled:
                for net_b, vx, vy in bus.via1_xy:
                    if (
                        net_b != net
                        and abs(px - vx) < via1_gap
                        and abs(py - vy) < via1_gap
                    ):
                        fouled = True
                        _BLOCKER_COUNTS[f"met2drop:{net_b}"] += 1
                        break
            if fouled:
                bus.restore(mark)
                continue
            bus.net(net)
            bus.via1(px, py)
            return (px, py)
    return None


def _connect_met2(
    bus: "met1_bus.Met1Bus",
    net: str,
    a: tuple[float, float],
    b: tuple[float, float],
) -> dict[str, Any] | None:
    """Join two met1 points by going *up*: via1 at each end, met2 in between.

    met1 on this floorplan is one shared plane carrying both every block's
    intra-block bus and every inter-block net, and three schematic hops have
    no corridor left on it at any lane, margin or placement this repo can set
    (`layout/matching-plan.md` Sections 7d-7o). met2 is a genuinely separate
    conductor -- new to sky130's curated deck with klayout-tools#511 -- so a
    hop lifted onto it crosses the congestion instead of competing with it.

    Returns a hop record with `met2: True`, or None if even the escape plane
    could not be reached (no room for a via1 landing pad at an endpoint) or
    could not be crossed (another node's met2 escape already in the way).
    """
    mark = bus.mark()
    (ax, ay), (bx, by) = a, b
    drop_a = _met2_drop(bus, net, ax, ay)
    if drop_a is None:
        bus.restore(mark)
        return None
    drop_b = _met2_drop(bus, net, bx, by)
    if drop_b is None:
        bus.restore(mark)
        return None
    (px, py), (qx, qy) = drop_a, drop_b
    met2_mark = bus.mark()
    for offset in MET2_DETOUR_OFFSETS_UM:
        if offset == 0.0:
            candidates = [
                [(px, py), (qx, py), (qx, qy)],
                [(px, py), (px, qy), (qx, qy)],
            ]
        else:
            candidates = [
                [(px, py), (px, py + offset), (qx, py + offset), (qx, qy)],
                [(px, py), (px + offset, py), (px + offset, qy), (qx, qy)],
            ]
        for points in candidates:
            if _draw_guarded_met2(bus, net, points):
                return {
                    "detour_um": offset,
                    "met2": True,
                    "via1_drops": [
                        [round(px, 3), round(py, 3)],
                        [round(qx, 3), round(qy, 3)],
                    ],
                    "points": [[round(x, 3), round(y, 3)] for x, y in points],
                }
        bus.restore(met2_mark)
    bus.restore(mark)
    return None


def _chain_orders(points: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """Candidate visit orders for one node's terminals, best-guess first.

    Column-major and row-major sorts cover the two trunk shapes this floorplan
    actually has; the nearest-neighbour chains (one per possible starting
    terminal) cover the rest, and are what turns a supply trunk that has to
    visit three rows into a sequence of short hops. Duplicates are dropped so
    a two-terminal net still costs exactly one attempt.
    """
    orders: list[list[dict[str, Any]]] = [
        sorted(points, key=lambda p: (p["x"], p["y"])),
        sorted(points, key=lambda p: (p["y"], p["x"])),
    ]
    for start in range(len(points)):
        remaining = list(points)
        chain = [remaining.pop(start)]
        while remaining:
            here = chain[-1]
            nxt = min(
                remaining,
                key=lambda p: abs(p["x"] - here["x"]) + abs(p["y"] - here["y"]),
            )
            remaining.remove(nxt)
            chain.append(nxt)
        orders.append(chain)
    seen: set[tuple[int, ...]] = set()
    unique: list[list[dict[str, Any]]] = []
    for order in orders:
        key = tuple(id(p) for p in order)
        if key in seen:
            continue
        seen.add(key)
        unique.append(order)
    return unique


#: How many nearest already-connected terminals a `tree=True`
#: :func:`_draw_chain` tries to attach a new terminal to before giving up.
TREE_MAX_ATTACH = 3


def _draw_chain(
    bus: "met1_bus.Met1Bus",
    net: str,
    plan: list[dict[str, Any]],
    channels: dict[str, list[float]] | None = None,
    tree: bool = False,
) -> tuple[list[dict[str, Any]], bool]:
    """Draw one node's vias, escape stubs and chain hops in `plan` order.

    `tree=True` joins each terminal to the *nearest already-connected*
    terminal that a path exists to, instead of strictly to its predecessor
    (:data:`TREE_MAX_ATTACH` nearest tried). An open chain loses everything
    behind one unroutable hop; a tree lets a terminal that cannot reach its
    chain neighbour attach to another member of the same node.

    Every point's `x`/`y` is reset from its `pad` before drawing, so a plan
    can be retried after an earlier one moved a terminal onto its escape stub.
    """
    bus.net(net)
    for point in plan:
        point["x"], point["y"] = point["pad"]
        if point["via"]:
            bus.via(point["x"], point["y"])
    # Draw each escape stub first, so the open-channel router below works
    # from points that are already outside their block.
    for point in plan:
        point.pop("escaped", None)
        if "escape" not in point:
            continue
        ex, ey = point["escape"]
        if _draw_guarded(bus, net, [(point["x"], point["y"]), (ex, ey)]):
            point["x"], point["y"] = ex, ey
            point["escaped"] = True

    hops: list[dict[str, Any]] = []
    routed = True
    if tree:
        pairs = []
    else:
        pairs = list(zip(plan, plan[1:]))
    for idx, second in enumerate(plan[1:], start=1) if tree else ():
        # Terminals before `idx` are already one connected piece (each was
        # attached below, or the hop failed and the plan is unrouted).
        near = sorted(
            plan[:idx],
            key=lambda p: abs(p["x"] - second["x"]) + abs(p["y"] - second["y"]),
        )[:TREE_MAX_ATTACH]
        attached = None
        attempts: list[dict[str, Any]] = []
        for first in near:
            hop = _connect(
                bus, net, (first["x"], first["y"]),
                (second["x"], second["y"]), channels,
            )
            if hop is not None:
                hop.update(
                    {"from": first["name"], "to": second["name"], "routed": True}
                )
                hops.append(hop)
                attached = first
                break
            # Capture this parent's blockers before the next _connect
            # clears the counts for its own attempt.
            attempts.append(
                {
                    "from": first["name"],
                    "blocked_by": _LAST_BLOCKER[0] if _LAST_BLOCKER else None,
                    "blocked_by_counts": dict(_BLOCKER_COUNTS.most_common()),
                }
            )
        if attached is None:
            routed = False
            last = attempts[-1]
            hops.append(
                {
                    # The final parent attempted, so the name and the blocker
                    # fields beside it describe the same attempt -- what
                    # _repair_unrouted_hops reads to pick its retry target.
                    "from": last["from"],
                    "to": second["name"],
                    "routed": False,
                    "blocked_by": last["blocked_by"],
                    "blocked_by_counts": last["blocked_by_counts"],
                    "attempts": attempts,
                }
            )
    for first, second in pairs:
        hop = _connect(
            bus, net, (first["x"], first["y"]), (second["x"], second["y"]),
            channels,
        )
        if hop is None:
            routed = False
            hops.append(
                {
                    "from": first["name"],
                    "to": second["name"],
                    "routed": False,
                    "blocked_by": _LAST_BLOCKER[0] if _LAST_BLOCKER else None,
                    # Every net that vetoed at least one candidate path this
                    # hop tried, most-frequent first -- see _BLOCKER_COUNTS.
                    # `blocked_by` above is kept unchanged (the last-tried
                    # veto, not necessarily the dominant one) for backward
                    # compatibility with existing readers/tests.
                    "blocked_by_counts": dict(_BLOCKER_COUNTS.most_common()),
                }
            )
            continue
        hop.update({"from": first["name"], "to": second["name"], "routed": True})
        hops.append(hop)
    return hops, routed


def _draw_intra_block_busses(
    bus: "met1_bus.Met1Bus",
    blocks: list[dict[str, Any]],
    reports: dict[str, dict[str, Any]],
    origins: dict[str, dict[str, float]],
) -> dict[str, Any]:
    """Draw every block's own intra-block bus into `bus` and return the
    per-block summary :func:`route_inter_block_nets` reads trunk/comb escape
    points from.

    Split out of :func:`build_bus_overlay` so both the order-search loop and
    the one-shot repair redraw after it (see that function's own comment) can
    build a fresh `(bus, summary)` pair from the same block list without
    duplicating this dispatch table.
    """
    summary: dict[str, Any] = {}
    for block in blocks:
        spec = block.get("bus")
        if not spec:
            continue
        bid = block["id"]
        if spec["kind"] == "res_series":
            summary[bid] = {
                "kind": "res_series",
                "legs": spec["legs"],
                "links": bus_res_series(
                    bus, bid, reports[bid], origins[bid], spec["legs"]
                ),
            }
        elif spec["kind"] == "bjt_parallel":
            summary[bid] = {
                "kind": "bjt_parallel",
                "nets": bus_bjt_parallel(
                    bus, spec["nets"], reports[bid], origins[bid]
                ),
            }
        elif spec["kind"] == "mos_comb":
            summary[bid] = {
                "kind": "mos_comb",
                "nets": bus_mos_comb(
                    bus, bid, reports[bid], origins[bid],
                    spec["spine_side"], spec["nets"],
                ),
            }
        else:  # pragma: no cover -- BLOCKS is a literal table
            raise ValueError(f"unknown bus kind {spec['kind']!r} on block {bid}")
    return summary
