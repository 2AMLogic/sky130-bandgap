#!/usr/bin/env python3
"""layout/bin/intra_block_bussing.py -- issue #847: the intra-block bussing
layer, split out of `bus_routing.py`. Issue #221 had moved it there together
with the guarded met1/met2 hop, channel and chain primitives, out of
`gen_bandgap_routed.py`, and issue #818 lifted the inter-block netlist
overlay above both into `inter_block_routing.py` -- which left
`bus_routing.py` holding two layers, and physically splitting this one
around the other: the three device bussing generators sat at its top, the
`_draw_intra_block_busses` dispatch over them 697 lines further down, with
the whole hop/channel/chain router in between. Pure move, verbatim
(including comments); no behavior change.

What lives here, bottom to top:

* the intra-block bussing constants -- `RES_LANE_OFFSET_UM`,
  `BJT_TRUNK_CLEARANCE_UM`, `MOS_SPINE_CLEARANCE_UM`,
  `MOS_SPINE_PITCH_UM`, `MOS_LANE_PITCH_UM`, `MOS_ESCAPE_UM` -- the
  `_ports_by_name` helper, and the three per-device bussing generators:
  `bus_res_series` (a `res_array`'s interdigitated series strings),
  `bus_bjt_parallel` (a `bjt_array`'s emitter/base trunks) and
  `bus_mos_comb` (the planar MOS finger comb, with `_mos_rows`,
  `_band_index` and `mos_group_pads`);
* `_draw_intra_block_busses`, the dispatch over them that
  `inter_block_routing.build_bus_overlay` builds a fresh `(bus, summary)`
  pair from, both in its order-search loop and in the one-shot repair
  redraw after it.

Imports only the standard library, `met1_bus`, `layout_common`
(`MOS_HALVES`, the schematic-to-port half binding `mos_group_pads` resolves
pads through) and the three guarded hop primitives this layer's generators
call -- `_connect` and `_connect_path` (inside `bus_res_series`) and
`_draw_guarded` (inside `bus_mos_comb`) -- from `bus_routing`, one layer
below. It imports nothing from `inter_block_routing` or the generator, so
the routing chain stays a strictly one-way, independently importable DAG
(`layout/tests/test_import_graph.py` keeps it so):

    met1_bus + layout_common -> bus_routing (hop/channel/chain primitives)
        -> intra_block_bussing (res/bjt/mos device bussing)
        -> inter_block_routing (netlist overlay) -> gen_bandgap_routed
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import met1_bus  # noqa: E402  -- local module, resolved from this script's dir
from bus_routing import (  # noqa: E402
    _connect,
    _connect_path,
    _draw_guarded,
)
from layout_common import MOS_HALVES  # noqa: E402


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
