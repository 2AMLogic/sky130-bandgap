#!/usr/bin/env python3
"""layout/bin/bus_routing.py -- issue #221: the routing primitives split out
of `gen_bandgap_routed.py`'s own section of the same name (that file's
lines 1502-3631 as of the split, marked off by its own section banners --
see that file's docstring item 5 and 13 for why this concern exists). Pure
move, verbatim (including comments); no behavior change.

Since issue #847 this is the guarded met1/met2 routing layer and nothing
else: the hop, channel, escape and chain primitives every route is drawn
with (`_draw_guarded`, `_connect`, `free_channels`, `_channel_paths`,
`_draw_guarded_met2`/`_met2_drop`/`_connect_met2`, `_chain_orders`,
`_draw_chain`). The device-specific intra-block bussing that used to sit at
the top of this file and at its very bottom (`bus_res_series`,
`bus_bjt_parallel`, `bus_mos_comb` and the `_draw_intra_block_busses`
dispatch over them) is now `intra_block_bussing.py`, one layer up, which
imports `_connect`, `_connect_path` and `_draw_guarded` from here; the
inter-block netlist tables, the per-net router, the rip-up-and-reroute
repair pass and the whole-cell order-search overlay (`INTER_BLOCK_MET1`,
`route_inter_block_nets`, `build_bus_overlay`, ...) are two layers up in
`inter_block_routing.py` (issue #818). This module imports nothing from
either, so it stays importable -- and unit-testable,
`layout/tests/test_met2_escape.py` -- without the bussing or netlist
layers. The two schematic-to-port declarations that used to live here
(`MOS_HALVES`, `trim_tap_port`) moved down into `layout_common.py` in
#818, so `routed_record.py` no longer imports the router.

`gen_bandgap_routed.py` never calls into this module directly (it reaches
the routing through `inter_block_routing.build_bus_overlay`); everything
here is a constant or helper for `intra_block_bussing.py` and
`inter_block_routing.py`.
"""

from __future__ import annotations

import sys
from collections import Counter
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import met1_bus  # noqa: E402  -- local module, resolved from this script's dir

from layout_common import RING_MARGIN_UM  # noqa: E402


# ---------------------------------------------------------------------------
# Guarded met1/met2 routing primitives: hop, channel, escape and chain
# ---------------------------------------------------------------------------
#: How many parallel tracks :func:`free_channels` offers per placement channel,
#: and their pitch (um). One track per channel is what the previous increment
#: had, and it meant a channel could carry exactly one node.
CHANNEL_TRACKS = 4
CHANNEL_TRACK_PITCH_UM = 1.2
#: How far (um) the first track sits from the block edge it is derived from.
#: Must clear that block's own comb escape stubs (`MOS_ESCAPE_UM`, in
#: `intra_block_bussing.py`), or the nearest track lands exactly on the stub
#: ends and every path through it is rejected -- which is precisely what a
#: first cut did, with the track offset and the stub length both 1.2 um.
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
DETOUR_OFFSETS_UM = [
    sign * 0.4 * step for step in range(1, 121) for sign in (1.0, -1.0)
]


#: The blocker reported for repair. Each veto updates it, and an exhausted
#: met1 search restores the vertical-first elbow's blocker for compatibility.
_LAST_BLOCKER: list[str] = []

#: How many times each net vetoed a candidate path during the *current*
#: :func:`_connect` call (reset there, tallied by :func:`_draw_guarded`).
#: `_LAST_BLOCKER` depends on path order and can name a minor contributor
#: to the congestion. That made a hop's own "blocked_by" attribution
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


def _met1_signature(
    points: list[tuple[float, float]],
) -> tuple[Any, ...]:
    """The ordered, grid-snapped met1 rectangles `_draw_guarded` would emit
    for `points`, plus the wire count -- mirrors `Met1Bus.hseg`/`vseg`, so two
    paths share a signature only if drawing them is indistinguishable."""
    h = met1_bus.WIRE_WIDTH_UM / 2.0
    snap = met1_bus.snap_to_grid
    rects: list[tuple[float, float, float, float]] = []
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        if x0 == x1:
            if y0 == y1:
                continue
            raw = (x0 - h, min(y0, y1), x0 + h, max(y0, y1))
        else:
            raw = (min(x0, x1), y0 - h, max(x0, x1), y0 + h)
        rects.append(tuple(snap(v) for v in raw))  # type: ignore[arg-type]
    return (tuple(rects), len(rects))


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
    # Exhausted met1 searches used to end by retrying the vertical-first elbow.
    # Repair still needs that blocker even when a later detour hits another net.
    vertical_elbow_blocker = _LAST_BLOCKER[0]
    for points in _channel_paths(a, b, channels or {}):
        if _draw_guarded(bus, net, points):
            return {
                "detour_um": None,
                "via_channel": True,
                "points": [[round(x, 3), round(y, 3)] for x, y in points],
            }
    # Z-detour candidates already rejected on this hop, keyed by orientation and
    # emitted geometry (see `_met1_signature`). Rows 1/3 and columns 2/4 can
    # describe the same wire; a rejected twin cannot clear on a second try.
    rejected_z: set[tuple[Any, ...]] = set()
    for offset in DETOUR_OFFSETS_UM:
        # Z-detours on both an intermediate row (mid_y) and an
        # intermediate column (mid_x), taken from either end -- a lane
        # that is congested next to the source is often free next to the
        # destination.
        candidates = [
            [(ax, ay), (ax, ay + offset), (bx, ay + offset), (bx, by)],
            [(ax, ay), (ax + offset, ay), (ax + offset, by), (bx, by)],
            [(ax, ay), (ax, by + offset), (bx, by + offset), (bx, by)],
            [(ax, ay), (bx + offset, ay), (bx + offset, by), (bx, by)],
        ]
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
        z_orientation = {id(candidates[-4]): "row", id(candidates[-3]): "col",
                         id(candidates[-2]): "row", id(candidates[-1]): "col"}
        for points in candidates:
            key = None
            orientation = z_orientation.get(id(points))
            if orientation is not None:
                key = (orientation, *_met1_signature(points))
                if key in rejected_z:
                    continue
            if _draw_guarded(bus, net, points):
                return {
                    "detour_um": offset,
                    "points": [[round(x, 3), round(y, 3)] for x, y in points],
                }
            if key is not None:
                rejected_z.add(key)
    _LAST_BLOCKER[0] = vertical_elbow_blocker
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
                    # `blocked_by` preserves the historical repair target.
                    "blocked_by_counts": dict(_BLOCKER_COUNTS.most_common()),
                }
            )
            continue
        hop.update({"from": first["name"], "to": second["name"], "routed": True})
        hops.append(hop)
    return hops, routed
