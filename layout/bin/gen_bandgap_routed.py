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

The verification gates `main()` calls once the cell is composed live in
`routed_gates.py` since issue #799: the label-collision, split-node, met2,
MOS-flavour and amp-terminal-census gates, and `flow_gate()`, the
named-condition composition that is this flow's exit status. The physical
5 V thick-oxide GDS legality overlay, HV source-deck DRC runner and
merged-n-well supply/tie ERC runner (`build_hv_fixup_overlay`, `run_hv_drc`,
`run_supply_erc`) live in sibling `hv_legality.py` since issue #860 and read
the block table as an argument (`blocks=BLOCKS`) the same way
`routed_record.py` does. They moved out as a pure relocation -- no gate
condition, overlay geometry or written record changed.

The driver reads the floorplan from `bandgap_blocks`, which depends only on
`layout_common`. It passes the block table to routing, verification and
record rendering. `layout/tests/test_import_graph.py` checks these imports.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
# Keep the generator's original floorplan and sizing imports available to callers.
from bandgap_blocks import (  # noqa: F401
    AMP_M_IN,
    AMP_M_NMIRR,
    AMP_M_PMIRR,
    BLOCKS,
    M_OUT,
    M_SU_CLAMP,
    M_SU_INJ,
    M_SU_REF,
    M_SU_SENSE,
    N_PNP_CTAT,
    N_PNP_PTAT,
    N_PNP_SU,
    R_W_UM,
    RES_FLAVOR,
    SU_L_CLAMP_UM,
    SU_L_FLAG_LONG_UM,
    SU_L_FLAG_UM,
    SU_L_INJ_UM,
    SU_L_REF_UM,
    SU_L_SENSE_UM,
    SU_W_CLAMP_UM,
    SU_W_FLAG_UM,
    SU_W_INJ_UM,
    SU_W_REF_UM,
    SU_W_SENSE_UM,
)
from hv_legality import (  # noqa: E402
    build_hv_fixup_overlay,
    run_hv_drc,
    run_supply_erc,
)
from inter_block_routing import build_bus_overlay  # noqa: E402
from layout_common import (  # noqa: E402, F401
    AMP_M_CC,
    MOS_VOLTAGE_FLAVOUR,
    N_R1,
    N_R2_COARSE,
    N_R2_TRIM_CODES,
    N_R2_TRIM_UNITS,
    R2_LEG_SPEC_UM,
    R_LSEG_TRIM_UM,
    R_LSEG_UM,
    RING_MARGIN_UM,
    SCH_N_R2,
    klt_gen,
    run_klt_json,
    write_synthetic_gen_report,
)
from routed_gates import (  # noqa: E402
    assert_no_merged_pin_names,
    check_amp_terminal_census,
    check_mos_flavour,
    expected_mos_fingers,
    flow_gate,
    run_met2_drc,
    run_pdk_bound_extract,
    sha256_of,
    split_routed_nets,
)
from routed_record import render_record  # noqa: E402

# ---------------------------------------------------------------------------
# Floorplan geometry constants (um)
# ---------------------------------------------------------------------------

BLOCK_MARGIN_UM = 16.0  # clearance between blocks placed side by side in a row
#: Clearance between two blocks that declare the same `cluster` (issue #315).
#: On the pre-R1-fold floorplan at klt 0.10.0, 5 um was the smallest
#: tested injector gap that routed all 18 nets in the first pass.
#: Row 3 measures 299.55 um at this gap. See matching-plan.md Section 7ll.
CLUSTER_MARGIN_UM = 5.0
ROW_MARGIN_UM = 22.0  # clearance between stacked rows
RING_WIDTH_UM = 2.0
RING_CONTACTS_PER_SIDE = 8
ROUTE_WIDTH_UM = 0.5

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
# Placement
# ---------------------------------------------------------------------------
def block_gap(prev_block: dict[str, Any], block: dict[str, Any]) -> float:
    """Clearance in um between two blocks placed side by side in a row.

    Two blocks that declare the same `cluster` take `CLUSTER_MARGIN_UM`; every
    other pair, including a cluster's edge to the block after it, takes
    `BLOCK_MARGIN_UM`. A block without a `cluster` key belongs to none.
    """
    cluster = block.get("cluster")
    if cluster is not None and cluster == prev_block.get("cluster"):
        return CLUSTER_MARGIN_UM
    return BLOCK_MARGIN_UM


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
    has somewhere to go. Neighbours in a row are separated by
    :func:`block_gap`.

    Every number is derived from the blocks' own reported `bbox_um`, never a
    hardcoded coordinate -- so this recomputes correctly if a BLOCKS entry's
    params change.
    """
    rows: dict[int, list[str]] = {}
    alignments: dict[str, str] = {}
    by_id = {block["id"]: block for block in blocks}
    for block in blocks:
        rows.setdefault(block["row"], []).append(block["id"])
        alignments[block["id"]] = block.get("align", "center")

    row_geometry: dict[int, dict[str, float]] = {}
    for row_index, ids in rows.items():
        width = sum(
            reports[bid]["bbox_um"]["x1"] - reports[bid]["bbox_um"]["x0"] for bid in ids
        )
        width += sum(block_gap(by_id[prev], by_id[cur]) for prev, cur in zip(ids, ids[1:]))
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
        for position, bid in enumerate(ids):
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
            if position + 1 < len(ids):
                x_cursor += block_width + block_gap(by_id[bid], by_id[ids[position + 1]])
        y_cursor += row_height + ROW_MARGIN_UM

    return origins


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
# Flow driver
# ---------------------------------------------------------------------------
def _compose_routed_inner(
    klt: str,
    out_dir: Path,
    pdk: str,
    inner_cell: str,
    reports: dict[str, dict[str, Any]],
    origins: dict[str, dict[str, float]],
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Compose the matched groups with the bus and thick-oxide overlays (steps 3–4)."""
    pdk_info = reports[BLOCKS[0]["id"]]["pdk"]
    bus, bus_summary = build_bus_overlay(klt, out_dir, pdk_info, BLOCKS, reports, origins)
    hv_fixup = build_hv_fixup_overlay(klt, out_dir, pdk_info, reports, origins, blocks=BLOCKS)

    # Both overlays are drawn in floorplan coordinates. The enclosing ring's bbox
    # would veto routes as an obstacle here, so it gets its own compose pass.
    inner_ids = [block["id"] for block in BLOCKS]
    inner_origins = {bid: origins[bid] for bid in inner_ids}
    for overlay in (bus, hv_fixup):
        bid = overlay["cell_name"]
        inner_ids.append(bid)
        inner_origins[bid] = {"x": 0.0, "y": 0.0}
    inner = compose_inner(klt, out_dir, pdk, inner_cell, inner_ids, inner_origins)
    return inner, bus_summary


def _compose_outer_with_guard_ring(
    klt: str,
    out_dir: Path,
    pdk: str,
    cell: str,
    inner_cell: str,
    inner_compose: dict[str, Any],
) -> dict[str, Any]:
    """Generate the outer guard ring and align its reported center with the content (step 5)."""
    # The outer pass places the composed inner cell through its generator report.
    write_synthetic_gen_report(
        out_dir,
        generator="gen-compose",
        cell_name=inner_compose["cell_name"],
        gds_path=inner_compose["gds_path"],
        pdk=inner_compose["pdk"],
        bbox_um=inner_compose["bbox_um"],
    )
    content_bbox = inner_compose["bbox_um"]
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
    ring_origin = {
        "x": (content_bbox["x0"] + content_bbox["x1"]) / 2.0
        - (ring_bbox["x0"] + ring_bbox["x1"]) / 2.0,
        "y": (content_bbox["y0"] + content_bbox["y1"]) / 2.0
        - (ring_bbox["y0"] + ring_bbox["y1"]) / 2.0,
    }

    return run_explicit_compose(
        klt,
        out_dir,
        pdk,
        cell,
        [inner_cell, "guard_ring_outer"],
        {
            inner_cell: {"x": 0.0, "y": 0.0},
            "guard_ring_outer": ring_origin,
        },
    )


def _run_drc_checks(
    klt: str, out_dir: Path, pdk: str, cell: str, gds_path: str
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Check the curated deck, met2/via1 geometry, and the PDK's HV rules (step 6)."""
    drc = run_klt_json(klt, "drc", gds_path, "--deck", "sky130", allow_exit=(0, 3))
    (out_dir / "drc.json").write_text(json.dumps(drc, indent=2) + "\n")
    met2_drc = run_met2_drc(klt, Path(gds_path), cell, out_dir)
    hv_drc = run_hv_drc(klt, gds_path, out_dir, pdk, blocks=BLOCKS)
    return drc, met2_drc, hv_drc


class _ExtractionChecks(NamedTuple):
    extract: dict[str, Any]
    merged_pin_names: list[str]
    flavour: dict[str, Any]
    amp_census: dict[str, Any]
    erc: dict[str, Any]


def _run_extract_and_checks(
    klt: str,
    out_dir: Path,
    cell: str,
    gds_path: str,
    reference: Path,
    repo_root: Path,
    reports: dict[str, dict[str, Any]],
    origins: dict[str, dict[str, float]],
) -> _ExtractionChecks:
    """Extract the LVS input, check device and terminal labels, and run supply ERC (step 7)."""
    netlist = out_dir / f"{cell}.extract.spice"
    extract = run_klt_json(
        klt, "extract", gds_path, "--deck", "sky130", "--top", cell, "-o", str(netlist)
    )
    (out_dir / "extract.json").write_text(json.dumps(extract, indent=2) + "\n")
    merged_pin_names = assert_no_merged_pin_names(netlist)

    # Only the PDK-bound extraction identifies the oxide flavour of each MOS finger.
    pdk_netlist_text, pdk_extract = run_pdk_bound_extract(klt, gds_path, cell, out_dir, cell)
    expected_fingers = expected_mos_fingers(reference.read_text())
    flavour = check_mos_flavour(pdk_netlist_text, expected_fingers)
    flavour["expected_source"] = str(reference)
    flavour["extract"] = {
        "device_count": pdk_extract.get("device_count"),
        "device_counts": pdk_extract.get("device_counts"),
    }
    (out_dir / "flavour.json").write_text(json.dumps(flavour, indent=2) + "\n")
    amp_census = check_amp_terminal_census(pdk_netlist_text)
    (out_dir / "amp-terminal-census.json").write_text(json.dumps(amp_census, indent=2) + "\n")

    erc = run_supply_erc(klt, gds_path, out_dir, repo_root, reports, origins, blocks=BLOCKS)
    return _ExtractionChecks(extract, merged_pin_names, flavour, amp_census, erc)


_LVS_REFERENCE_NAME = "reference.spice"

#: The one class the combined compare scopes by parameter: a deck-typed
#: `res_high_po` compares `R`, `L` and `W`, and `R` cannot pair (see
#: :func:`_run_lvs`).
_LVS_RESISTOR_SCOPE = {"res_high_po": ["L", "W"]}


def _run_lvs(
    klt: str, out_dir: Path, cell: str, tag: str, *, combine: bool, from_netlist: bool = False
) -> dict[str, Any]:
    """Write and run one LVS request, recording tool errors alongside completed comparisons."""
    # `layout.deck` on the pre-extracted netlist is what reads the bulk-bearing
    # `res_high_po` `X` cards back as resistor devices; without it every card
    # degrades to an undefined subcircuit and the compare matches nothing. The
    # same deck also charges one more fixed-offset head term per folded chain,
    # on top of the per-primitive heads already written into each `r`, so `R`
    # reads the chained value plus one head and is scoped out of the combined
    # compare in favour of the `L`/`W` the reference cards state.
    layout_spec: dict[str, Any] = (
        {"netlist": f"{cell}.extract.spice", "top": cell, "deck": "sky130"}
        if from_netlist
        else {"file": f"{cell}.gds", "deck": "sky130", "top": cell}
    )
    options: dict[str, Any] = {"combine_devices": combine}
    if combine:
        options["compare_parameters"] = dict(_LVS_RESISTOR_SCOPE)
    request = {
        "schema": "klt.lvs.request/1",
        "engine": "klayout",
        "layout": layout_spec,
        "reference": {"netlist": _LVS_REFERENCE_NAME, "top": "bandgap_core"},
        "hints": {"same_nets": SUBSTRATE_SAME_NETS},
        "options": options,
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


def _run_lvs_pair(
    klt: str, out_dir: Path, cell: str, reference: Path
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Compare with and without device combination against the staged reference (step 8)."""
    (out_dir / _LVS_REFERENCE_NAME).write_text(reference.read_text())
    # KLayout can abort when combining inline-extracted bipolar arrays.
    # Prefer the SPICE round trip and retry inline only if that comparison errors.
    combined = _run_lvs(klt, out_dir, cell, ".combined", combine=True, from_netlist=True)
    if combined.get("status") == "error":
        combined = _run_lvs(klt, out_dir, cell, ".combined", combine=True)
    plain = _run_lvs(klt, out_dir, cell, "", combine=False)
    return combined, plain


def _render_layout(klt: str, out_dir: Path, gds_path: str) -> None:
    render = run_klt_json(
        klt,
        "render",
        gds_path,
        "-o",
        str(out_dir / "renders"),
        "--width",
        "1600",
        "--height",
        "900",
    )
    (out_dir / "render.json").write_text(json.dumps(render, indent=2) + "\n")


def _parse_args() -> argparse.Namespace:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-dir", required=True, type=Path)
    ap.add_argument("--record-id", required=True)
    ap.add_argument("--repo-root", required=True, type=Path)
    ap.add_argument("--klt", required=True)
    ap.add_argument("--pdk-variant", required=True)
    ap.add_argument("--reference", required=True, type=Path)
    return ap.parse_args()


def main() -> int:
    args = _parse_args()
    out_dir: Path = args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    klt = args.klt
    pdk = args.pdk_variant
    cell = "bandgap_core_routed"

    reports = {block["id"]: klt_gen(klt, pdk, out_dir, block) for block in BLOCKS}
    origins = place_blocks(BLOCKS, reports)
    inner_cell = f"{cell}_inner"
    inner_compose, bus_summary = _compose_routed_inner(
        klt, out_dir, pdk, inner_cell, reports, origins
    )
    met1_routes = bus_summary["_inter_block"]
    met1_conflicts = bus_summary["_conflicts"]
    met1_components = bus_summary["_components"]
    met1_split_routed = split_routed_nets(met1_routes, met1_components)

    compose = _compose_outer_with_guard_ring(klt, out_dir, pdk, cell, inner_cell, inner_compose)
    gds_path = compose["gds_path"]
    drc, met2_drc, hv_drc = _run_drc_checks(klt, out_dir, pdk, cell, gds_path)
    checks = _run_extract_and_checks(
        klt, out_dir, cell, gds_path, args.reference, args.repo_root, reports, origins
    )
    lvs_combined, lvs_plain = _run_lvs_pair(klt, out_dir, cell, args.reference)
    lvs = lvs_combined if lvs_combined.get("status") != "error" else lvs_plain
    _render_layout(klt, out_dir, gds_path)

    record = render_record(
        args=args,
        cell=cell,
        klt=klt,
        out_dir=out_dir,
        compose=compose,
        drc=drc,
        met2_drc=met2_drc,
        extract=checks.extract,
        lvs=lvs,
        lvs_combined=lvs_combined,
        lvs_plain=lvs_plain,
        inner_compose=inner_compose,
        met1_routes=met1_routes,
        met1_conflicts=met1_conflicts,
        met1_components=met1_components,
        met1_split_routed=met1_split_routed,
        merged_pin_names=checks.merged_pin_names,
        blocks=BLOCKS,
        reports=reports,
        bus_summary=bus_summary,
        gds_digest=sha256_of(gds_path),
        flavour=checks.flavour,
        hv_drc=hv_drc,
        erc=checks.erc,
        amp_census=checks.amp_census,
    )
    print(record.text)

    # LVS is recorded separately so a budget failure remains distinguishable.
    gate = flow_gate(
        drc_clean=record.drc_clean,
        within_budget=record.within_budget,
        full_scale_ladder=record.full_scale_ladder,
        r2_leg_matches=record.r2_leg_matches,
        all_classes=record.all_classes,
        pin_count=record.pin_count,
        met1_conflicts=met1_conflicts,
        merged_pin_names=checks.merged_pin_names,
        split_routed=met1_split_routed,
        met2_drc_clean=met2_drc.get("status") == "clean",
        mos_flavour_clean=checks.flavour["clean"],
        hv_drc_clean=hv_drc["clean"],
        erc_supply_clean=checks.erc["clean"],
        amp_terminals_named=checks.amp_census["clean"],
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
