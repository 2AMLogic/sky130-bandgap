#!/usr/bin/env python3
"""layout/bin/hv_legality.py -- issue #860: the routed flow's physical 5 V
thick-oxide (`hvi`) GDS legality overlay, HV source-deck DRC runner, and
merged-n-well supply/tie ERC runner, split out of `routed_gates.py` as an
independent sibling directly above `layout_common`. Pure move, verbatim
(including comments); no overlay geometry, `klt` invocation, JSON schema or
gate condition changes.

What lives here is the cohesive three-step physical thick-oxide GDS layer
of issue #620:

* the legality overlay drawn into the inner cell before composition --
  the HV/nwell/npc constants, `mos_hvi_blocks()`, and
  `build_hv_fixup_overlay()`;
* the pinned PDK source-deck HV DRC runner with its failing enclosure
  control -- `HV_RULE_PREFIXES`, `HV_DRC_CONTROL_BLOCK`,
  `HV_DRC_CONTROL_CATEGORIES`, `hv_drc_control_shapes()`,
  `pdk_klayout_dir()`, `score_hv_rule_counts()`, and `run_hv_drc()`;
* the merged-n-well supply/tie ERC runner on the exact composed GDS --
  `classify_well_boxes()` and `run_supply_erc()`.

`gen_bandgap_routed.main()` calls `build_hv_fixup_overlay()`, `run_hv_drc()`
and `run_supply_erc()` from here, passing the block table as an argument
(`blocks=BLOCKS`) the same way `routed_record.render_record()` receives it.
See `layout/tests/test_import_graph.py` for the routed flow's full layer
diagram and executable import-graph checks.

`hv_legality`, `routed_gates`, `routed_record`, `bandgap_blocks` and the
routing chain are siblings above `layout_common`: this module never imports
`routed_gates`, `bandgap_blocks`, `routed_record`, `gen_bandgap_routed` or
any routing module. Its own dependencies are `layout_common`
(`MOS_VOLTAGE_FLAVOUR`, `klt_draw_overlay`, `klt_gen`, `run_klt_json`,
`run_venv_script`), the leaf helpers `met1_bus` and `erc_supply_record`
under `layout/bin/`, and the repo-owned `scripts/ci/content_hash.py`.

Standard library only, like every other script under `layout/bin/`: reading
merged 64/20 n-well boxes (`gds_layer_boxes.py`) is shelled out to the
layout venv's `klayout.db` interpreter through
`layout_common.run_venv_script()`.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "ci"))
import met1_bus  # noqa: E402  -- local module, resolved from this script's dir
from content_hash import sha256_file  # noqa: E402  -- repo-owned helper
from erc_supply_record import (  # noqa: E402  -- local leaf module
    gate_negative_control,
    gate_supply_report,
    gate_tie_report,
)
from layout_common import (  # noqa: E402
    MOS_VOLTAGE_FLAVOUR,
    klt_draw_overlay,
    klt_gen,
    run_klt_json,
    run_venv_script,
)

# ---------------------------------------------------------------------------
# Thick-oxide (5 V) device flavour (issue #620). DR-005 runs the block from
# 3.3 V +/-10% and every schematic MOS card is a `*_g5v0d10v5` (5 V
# thick-oxide) device -- through the thirty-sixth increment this layout drew
# every one of them as thin-oxide 1.8 V geometry, and nothing checked the
# difference: the curated deck's extraction binds both flavours to the same
# generic `nfet`/`pfet` class, so LVS passed either way. The floorplan and the legality
# overlay (:func:`build_hv_fixup_overlay` -- see HV_FIXUP_NOTE) share the
# `voltage_flavor` marker through layout_common. The PDK-bound flavour
# gate uses `check_mos_flavour` with its wrapper table
# (`HVI_MOS_MODELS`) and `X`-card model field (`X_CARD_MODEL_FIELD`), shared
# with the post-layout gate through `scripts/ci/mos_flavour.py` (issue #727).
# ---------------------------------------------------------------------------
#: Margins of the legality overlay (:func:`build_hv_fixup_overlay`), all
#: derived from the pinned PDK's own source-deck thresholds -- see
#: HV_FIXUP_NOTE for why each is what it is.
#: hvi/nwell rect margin around each MOS block's own reported bbox (um):
#: puts the drawn hvi 0.35+ beyond every diff/tap edge (hvdifftap.22 needs
#: 0.18, hvdifftap.19 needs 0.33 from the tap ring once hvi covers the
#: nwell), and keeps the enlarged pfet nwell 0.4 beyond its tap ring.
HVI_FIXUP_MARGIN_UM = 0.2
#: npc square half-side margin around each `mos_array` gate-contact licon
#: (um): the generator draws a 0.36 um npc over the 0.17 um licon (0.095
#: enclosure); the deck's `licon.15` wants 0.1. A 0.11 margin (0.39 square)
#: clears it and still lands inside the 0.42 um poly landing pad.
NPC_GATE_ENCLOSURE_UM = 0.11

#: Rule-category prefixes of the sky130A source deck's HV group -- the
#: categories the flow's HV DRC step (:func:`run_hv_drc`) gates on. Every
#: rule that names hvi (75/20) or its well/tap/poly interactions lands in
#: one of these (`hvi.*`, `hvdifftap.*`, `hvnwell.*`/`hvnwel.*`,
#: `hvpoly.*`, `hvntm.*`); the rest of the FEOL group the run *reports*
#: but does not gate on, exactly like the curated deck's own findings.
HV_RULE_PREFIXES: tuple[str, ...] = (
    "hvi.",
    "hvdifftap.",
    "hvnwell.",
    "hvnwel.",
    "hvpoly.",
    "hvntm.",
)
#: The isolated enclosure control :func:`run_hv_drc` rebuilds from the
#: `blocks` table it is handed and feeds `klt drc --negative-control`: a
#: `klt draw` fixture (:func:`hv_drc_control_shapes`) carrying the raw
#: injector NMOS's own reported bbox on `hvi` (75/20) and a diffusion
#: rectangle HV_DRC_CONTROL_ENCLOSURE_UM inside it on every side -- 0.03 um
#: short of `hvdifftap.22`. A run whose control comes back clean has not
#: executed the HV group and must not be trusted.
#:
#: Through `klt` 0.8.0 the raw generator output played this role unaided:
#: its un-corrected hvi marker sat 0.15 um off its diffusion. 0.10.0 sizes
#: the marker to the rule (0.18 um), so the raw block came back with zero
#: markers and the deck run aborted `negative_control_failed` (issue #924).
#: The shortfall is now drawn rather than inherited from the generator, so
#: the control keeps failing whatever a later pin does to the marker.
HV_DRC_CONTROL_BLOCK = "su_inj"
HV_DRC_CONTROL_CATEGORIES = ("hvdifftap.22",)
#: sky130 `diff.drawing`: the layer the control's shortfall is drawn on --
#: `hvdifftap.22` is `hvi.enclosing(diff + tap, 0.18)`.
DIFF_LAYER = [65, 20]
#: The hvi enclosure (um) the control draws its diffusion at: the 0.15 um
#: `klt gen mos_array` gave its 75/20 marker at every pin through 0.8.0,
#: 0.03 um short of `hvdifftap.22`'s 0.18 um.
HV_DRC_CONTROL_ENCLOSURE_UM = 0.15


# ---------------------------------------------------------------------------
# Thick-oxide legality overlay (issue #620) -- see HV_FIXUP_NOTE.
# ---------------------------------------------------------------------------
#: sky130 layers the overlay draws (same `[layer, datatype]` list shape
#: `klt draw` params and met1_bus use).
HVI_LAYER = [75, 20]
NWELL_LAYER = [64, 20]
NPC_LAYER = [95, 20]


def mos_hvi_blocks(blocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Every MOS block drawn at the thick-oxide flavour (issue #620)."""
    return [
        b
        for b in blocks
        if b["generator"] in ("mos_array", "diff_pair")
        and b["params"].get("voltage_flavor") == MOS_VOLTAGE_FLAVOUR
    ]


def build_hv_fixup_overlay(
    klt: str,
    out_dir: Path,
    pdk_info: dict[str, Any],
    reports: dict[str, dict[str, Any]],
    origins: dict[str, dict[str, float]],
    blocks: list[dict[str, Any]],
) -> dict[str, Any]:
    """Draw the thick-oxide legality overlay for every `hvi` MOS block.

    One `klt draw` cell (`bandgap_core_hv_fixup`), composed into the inner
    cell alongside the bus overlay at origin (0,0) with shapes in absolute
    floorplan coordinates. Three shape families only, all derived from the
    blocks' own reported bboxes/ports (never a hand-placed coordinate), all
    snapped to the 5 nm grid -- see HV_FIXUP_NOTE for the threshold each
    one closes:

    * `hvi` (75/20) at each block's placed bbox + HVI_FIXUP_MARGIN_UM;
    * the same rect on `nwell` (64/20) for the pfet blocks, whose tap
      rings the hvi covers;
    * `npc` (95/20) at 2*NPC_GATE_ENCLOSURE_UM + met1_bus.LICON_UM around each
      `mos_array` gate-contact licon (the `U<i>_G` ports).

    Returns a `klt gen`-shaped report with a degenerate bbox, for the same
    reason :meth:`met1_bus.Met1Bus.emit` declares one: a real bbox would
    make `gen-compose`'s router treat the whole floorplan as an obstacle.
    Both overlays draw and declare through `layout_common.klt_draw_overlay`
    (issue #804); this one keeps no `klt draw` report of its own.
    """
    cell_name = "bandgap_core_hv_fixup"
    shapes: list[dict[str, Any]] = []
    summary: list[dict[str, Any]] = []
    for block in mos_hvi_blocks(blocks):
        bid = block["id"]
        bbox = reports[bid]["bbox_um"]
        ox, oy = origins[bid]["x"], origins[bid]["y"]
        x0, y0 = met1_bus.snap_to_grid(
            bbox["x0"] + ox - HVI_FIXUP_MARGIN_UM
        ), met1_bus.snap_to_grid(bbox["y0"] + oy - HVI_FIXUP_MARGIN_UM)
        x1, y1 = met1_bus.snap_to_grid(
            bbox["x1"] + ox + HVI_FIXUP_MARGIN_UM
        ), met1_bus.snap_to_grid(bbox["y1"] + oy + HVI_FIXUP_MARGIN_UM)
        entry: dict[str, Any] = {
            "block": bid,
            "hvi_rect_um": [x0, y0, x1, y1],
            "nwell_rect_um": None,
            "npc_squares_um": [],
        }
        shapes.append({"layer": HVI_LAYER, "rect_um": [x0, y0, x1, y1]})
        if block["params"]["flavor"] == "pfet":
            # The pfet tap ring must end up inside hvi AND inside an nwell
            # that encloses it by 0.33 (hvdifftap.19/.20) -- the generator's
            # own nwell is 0.2 short, so the overlay extends it by the same
            # rect. The generator's nwell merges with this on 64/20.
            shapes.append({"layer": NWELL_LAYER, "rect_um": [x0, y0, x1, y1]})
            entry["nwell_rect_um"] = [x0, y0, x1, y1]
        if block["generator"] == "mos_array":
            half = met1_bus.LICON_UM / 2.0 + NPC_GATE_ENCLOSURE_UM
            for port in reports[bid]["ports"]:
                if not port["name"].endswith("_G"):
                    continue
                px = met1_bus.snap_to_grid(port["x_um"] + ox)
                py = met1_bus.snap_to_grid(port["y_um"] + oy)
                entry["npc_squares_um"].append(
                    [px - half, py - half, px + half, py + half]
                )
                shapes.append(
                    {
                        "layer": NPC_LAYER,
                        "rect_um": [px - half, py - half, px + half, py + half],
                    }
                )
        summary.append(entry)

    report = klt_draw_overlay(
        klt,
        out_dir,
        cell_name=cell_name,
        pdk=pdk_info,
        shapes=shapes,
        labels=[],
        note="thick-oxide legality overlay (issue #620)",
        extra={"shape_count": len(shapes), "blocks": summary},
    )
    (out_dir / f"{cell_name}.summary.json").write_text(
        json.dumps(summary, indent=2) + "\n"
    )
    return report


# ---------------------------------------------------------------------------
# HV DRC (issue #620): the pinned PDK's own source deck with FEOL enabled,
# the HV rule group gated, the raw generator output as the failing control.
# ---------------------------------------------------------------------------
def pdk_klayout_dir(klt: str, pdk: str) -> Path:
    """`libs.tech/klayout` of the PDK install `klt pdk find` resolves."""
    info = run_klt_json(klt, "pdk", "find", "--pdk", pdk)
    klayout = Path(info["assets"]["klayout"])
    if not klayout.is_dir():
        raise RuntimeError(
            f"pdk find resolved no klayout assets for {pdk} "
            f"(got {klayout})"
        )
    return klayout


def score_hv_rule_counts(rule_counts: dict[str, int]) -> dict[str, Any]:
    """Split one DRC run's per-category counts into HV vs rest (issue #620).

    Pure function of the report's own `rule_counts` so the gate is
    unit-testable without a PDK: `hv_violations` is the HV-prefixed subset
    (only categories with markers), `non_hv_violation_count` sums the rest,
    and `clean` means zero HV markers -- the non-HV FEOL/BEOL findings are
    reported exactly like the curated deck's, never gated here.
    """
    hv = {
        cat: n
        for cat, n in sorted(rule_counts.items())
        if cat.startswith(HV_RULE_PREFIXES)
    }
    non_hv = sum(
        n
        for cat, n in rule_counts.items()
        if not cat.startswith(HV_RULE_PREFIXES)
    )
    return {
        "hv_violations": hv,
        "hv_violation_count": sum(hv.values()),
        "non_hv_violation_count": non_hv,
        "clean": not hv,
    }


def hv_drc_control_shapes(bbox: dict[str, float]) -> list[dict[str, Any]]:
    """The negative control's `klt draw` shapes for one block's reported bbox.

    `bbox` is a `voltage_flavor='hvi'` block's own reported `bbox_um` --
    for the injector NMOS, its 75/20 marker's footprint, the outermost
    shape the generator draws. The control puts that footprint on `hvi` and
    a diffusion rectangle HV_DRC_CONTROL_ENCLOSURE_UM inside it on every
    side, which is the enclosure shortfall `hvdifftap.22` exists to flag.
    Pure, so the shape is unit-testable without a PDK or a `klt`.
    """
    e = HV_DRC_CONTROL_ENCLOSURE_UM
    return [
        {
            "layer": HVI_LAYER,
            "rect_um": [bbox["x0"], bbox["y0"], bbox["x1"], bbox["y1"]],
        },
        {
            "layer": DIFF_LAYER,
            "rect_um": [
                bbox["x0"] + e,
                bbox["y0"] + e,
                bbox["x1"] - e,
                bbox["y1"] - e,
            ],
        },
    ]


def run_hv_drc(
    klt: str,
    gds_path: str,
    out_dir: Path,
    pdk: str,
    blocks: list[dict[str, Any]],
) -> dict[str, Any]:
    """Run the HV rule group on the composed GDS, with a failing control.

    The curated deck `klt drc --deck sky130` runs carries no hvi/npc/nwell
    rule at all (its coverage block lists 75/20 among the stream layers it
    has no rules for), so thick-oxide legality is invisible to step 6. This
    step runs the *pinned PDK's own source deck* with its FEOL group
    enabled -- the HVI/HVDIFFTAP/HVPOLY/HVNTM checks the stock deck gates
    behind `FEOL = false` -- and gates on the HV subset. Two things make a
    zero-marker verdict evidence rather than an absence:

    * `--negative-control`: the injector NMOS's own reported bbox on `hvi`
      with a diffusion 0.15 um inside it (regenerated from `blocks` every
      run, before any overlay is composed -- see HV_DRC_CONTROL_BLOCK) must
      produce `hvdifftap.22` markers, the enclosure failure the legality
      overlay exists to fix. A deck run that cannot fail has not run.
    * the report's own `coverage.rule_categories` must declare the HV
      categories, so a deck revision that silently dropped the group fails
      the gate instead of passing it.

    ``--top`` is deliberately not passed: `--negative-control` reruns the
    deck on the control with identical options, and the control's top cell
    is not the composed cell's name. Both streams have exactly one top
    cell (the flow composes one; `klt gen`/`klt draw` emit one), so
    omitting it checks the same thing.
    """
    deck_src = pdk_klayout_dir(klt, pdk) / "drc" / f"{pdk}.lydrc"
    if not deck_src.is_file():
        raise RuntimeError(f"no PDK DRC deck at {deck_src}")
    deck_text = deck_src.read_text()
    # FEOL    = false -> true: only the value of the deck's own switch
    # changes, so the copy stays the pinned deck in every other respect.
    feol_deck_text, n = re.subn(
        r"(?m)^(FEOL\s*=\s*)false", r"\g<1>true", deck_text, count=1
    )
    if n != 1:
        raise RuntimeError(
            f"{deck_src} carries no 'FEOL = false' assignment to enable"
        )
    deck_copy = out_dir / "sky130A.feol.lydrc"
    deck_copy.write_text(feol_deck_text)

    control_block = next(b for b in blocks if b["id"] == HV_DRC_CONTROL_BLOCK)
    control_id = f"{HV_DRC_CONTROL_BLOCK}_hvi_control"
    raw_report = klt_gen(
        klt,
        pdk,
        out_dir,
        {
            "id": control_id,
            "generator": control_block["generator"],
            "params": dict(control_block["params"]),
        },
    )
    raw_gds = str((out_dir / f"{control_id}.gds").resolve())
    shapes = hv_drc_control_shapes(raw_report["bbox_um"])
    fixture_id = f"{control_id}_shortfall"
    klt_draw_overlay(
        klt,
        out_dir,
        cell_name=fixture_id,
        pdk=raw_report["pdk"],
        shapes=shapes,
        labels=[],
        note=(
            "HV DRC negative control (issue #620): hvi enclosure "
            f"{HV_DRC_CONTROL_ENCLOSURE_UM} um, short of hvdifftap.22"
        ),
    )
    control_gds = str((out_dir / f"{fixture_id}.gds").resolve())

    report = run_klt_json(
        klt,
        "drc",
        gds_path,
        "--engine",
        "klayout",
        "--deck-file",
        str(deck_copy),
        "--pdk",
        pdk,
        "--min-klayout-version",
        "0.30.12",
        "--negative-control",
        control_gds,
        "--negative-control-categories",
        ",".join(HV_DRC_CONTROL_CATEGORIES),
        allow_exit=(0, 3),
    )
    declared = set(report.get("coverage", {}).get("rule_categories", []))
    hv_declared = sorted(c for c in declared if c.startswith(HV_RULE_PREFIXES))
    control = report.get("negative_control", {})
    control_ok = control.get("status") == "passed" and all(
        cat in (control.get("rules_found") or [])
        for cat in HV_DRC_CONTROL_CATEGORIES
    )
    scores = score_hv_rule_counts(report.get("rule_counts", {}))
    verdict = {
        "deck": {
            "source": str(deck_src),
            "source_sha256": sha256_file(deck_src),
            "feol_enabled_copy": str(deck_copy),
            "feol_copy_sha256": sha256_file(deck_copy),
        },
        "control": {
            "block": HV_DRC_CONTROL_BLOCK,
            "generator_output": raw_gds,
            "gds": control_gds,
            "enclosure_um": HV_DRC_CONTROL_ENCLOSURE_UM,
            "shapes": shapes,
            "required_categories": list(HV_DRC_CONTROL_CATEGORIES),
            "report": control,
            "passed": control_ok,
        },
        "hv_categories_declared": hv_declared,
        "hv_categories_declared_count": len(hv_declared),
        "rule_counts": report.get("rule_counts", {}),
        "provenance": report.get("provenance", {}),
        **scores,
        "status": "clean" if scores["clean"] else "violations",
        "clean": scores["clean"] and control_ok and bool(hv_declared),
    }
    (out_dir / "hv-drc.json").write_text(json.dumps(verdict, indent=2) + "\n")
    return verdict


# ---------------------------------------------------------------------------
# Supply/tie ERC on the exact composed GDS (issue #620) -- the two specs
# run-erc-supply-flow.sh invokes, with the well boxes this GDS actually has.
# ---------------------------------------------------------------------------
def classify_well_boxes(
    boxes: list[dict[str, Any]],
    vdd_points: list[tuple[float, float]],
    vss_points: list[tuple[float, float]],
) -> dict[str, list[list[float]]]:
    """Assign each merged n-well box to the tie net owning its block.

    A box is a VDD well iff it contains the centre of one of the pfet MOS
    blocks (their drawn wells, which the legality overlay extends), and a
    VSS well iff it contains the centre of one of the PNP arrays' bboxes
    (their base tubs) -- the same five + three split the committed supply
    spec encodes for the pre-HVI GDS. A well matched by neither or by both
    is an error, not a guess: the tie declaration must account for every
    well the GDS draws.
    """
    assigned: dict[str, list[list[float]]] = {"VDD": [], "VSS": []}
    for box in boxes:
        x0, y0, x1, y1 = box["bbox_um"]
        vdd = any(
            x0 <= px <= x1 and y0 <= py <= y1 for px, py in vdd_points
        )
        vss = any(
            x0 <= px <= x1 and y0 <= py <= y1 for px, py in vss_points
        )
        if vdd and not vss:
            assigned["VDD"].append(box["bbox_um"])
        elif vss and not vdd:
            assigned["VSS"].append(box["bbox_um"])
        else:
            raise RuntimeError(
                f"n-well box [{x0}, {y0}, {x1}, {y1}] matched "
                f"{'both' if vdd and vss else 'neither'} tie nets"
            )
    return assigned


def run_supply_erc(
    klt: str,
    gds_path: str,
    out_dir: Path,
    repo_root: Path,
    reports: dict[str, dict[str, Any]],
    origins: dict[str, dict[str, float]],
    blocks: list[dict[str, Any]],
) -> dict[str, Any]:
    """Run the two supply specs on the exact composed GDS and gate them.

    `layout/bin/run-erc-supply-flow.sh` runs `klt erc` with
    `erc-supply-spec.json` and the swapped-net
    `erc-nwell-tie-spec.negative-control.json` -- but their `ties[]` carry
    the *previous* GDS's absolute well boxes, and this flow's HVI overlay
    enlarges the five PMOS wells, so those boxes would mis-describe this
    GDS. Both specs are therefore re-derived into the record: same
    stackup/nets/ties, with `well_requires_boxes` read back from this
    GDS's merged 64/20 region (via `gds_layer_boxes.py`, the same
    venv-klayout shell-out pattern `met2_drc.py` uses) and classified per
    tie net. Gating is erc_supply_record's own -- the same gate the
    committed item-11 evidence passes, negative control included.
    """
    boxes_path = out_dir / "nwell-boxes.json"
    boxes = run_venv_script(
        klt,
        "gds_layer_boxes.py",
        gds_path,
        "--layer",
        "64",
        "--datatype",
        "20",
        out_path=boxes_path,
    )["shapes"]

    def block_centre(bid: str) -> tuple[float, float]:
        bbox = reports[bid]["bbox_um"]
        return (
            (bbox["x0"] + bbox["x1"]) / 2.0 + origins[bid]["x"],
            (bbox["y0"] + bbox["y1"]) / 2.0 + origins[bid]["y"],
        )

    vdd_points = [
        block_centre(b["id"])
        for b in mos_hvi_blocks(blocks)
        if b["params"]["flavor"] == "pfet"
    ]
    vss_points = [
        block_centre(b["id"]) for b in blocks if b["generator"] == "bjt_array"
    ]
    assigned = classify_well_boxes(boxes, vdd_points, vss_points)

    cell_dir = repo_root / "layout" / "bandgap-core"
    specs: dict[str, dict[str, Any]] = {}
    for kind, src_name, out_name in (
        ("supply", "erc-supply-spec.json", "erc-supply-spec.this-gds.json"),
        (
            "negative_control",
            "erc-nwell-tie-spec.negative-control.json",
            "erc-nwell-tie-spec.negative-control.this-gds.json",
        ),
    ):
        spec = json.loads((cell_dir / src_name).read_text())
        for tie in spec.get("ties", []):
            # Key the boxes by the net the tie's NAME declares, never its
            # `net` field: the negative-control spec is the supply spec
            # with the `net` fields swapped on the SAME boxes (its ties
            # are named `swapped_<net>_boxes_to_<other>`), so keying by
            # `net` there would hand each tie the other net's real boxes
            # and the control would pass instead of flag every well. The
            # first VDD/VSS token of the name is the box class in both
            # specs' naming convention.
            name_net = next(
                (
                    token.upper()
                    for token in tie["name"].split("_")
                    if token.upper() in assigned
                ),
                None,
            )
            if name_net is None:
                raise RuntimeError(
                    f"tie '{tie['name']}' names no VDD/VSS box class"
                )
            tie["well_requires_boxes"] = assigned[name_net]
        spec_path = out_dir / out_name
        spec_path.write_text(json.dumps(spec, indent=2) + "\n")
        specs[kind] = {"spec": spec, "path": spec_path, "source": src_name}

    verdict: dict[str, Any] = {
        "gds": str(gds_path),
        "gds_sha256": sha256_file(gds_path),
        "well_boxes": assigned,
        "well_box_count": {net: len(v) for net, v in assigned.items()},
    }
    overall_ok = True
    for kind in ("supply", "negative_control"):
        payload_path = out_dir / (
            "erc.json" if kind == "supply" else "erc.negative-control.json"
        )
        proc = subprocess.run(
            [
                klt,
                "erc",
                gds_path,
                str(specs[kind]["path"]),
                "--deck",
                "sky130",
                "--pdk",
                "sky130",
                "--format",
                "json",
            ],
            check=False,
            capture_output=True,
            text=True,
        )
        if proc.returncode not in (0, 3, 4):
            raise RuntimeError(
                f"klt erc ({kind}) exited {proc.returncode}:\n"
                f"{proc.stderr[-2000:]}"
            )
        payload_path.write_text(proc.stdout)
        report = json.loads(proc.stdout)
        if kind == "supply":
            ok, reasons = gate_supply_report(report, Path(gds_path))
            tie_ok, tie_reasons = gate_tie_report(report)
            ok = ok and tie_ok
            reasons = reasons + tie_reasons
        else:
            well_shapes = sum(len(v) for v in assigned.values())
            ok, reasons = gate_negative_control(report, well_shapes)
        verdict[kind] = {
            "spec_source": specs[kind]["source"],
            "spec_derived": str(specs[kind]["path"]),
            "report": payload_path.name,
            "exit": proc.returncode,
            "passed": ok,
            "reasons": reasons,
            "erc_status": report.get("erc_status"),
            "finding_count": report.get("erc_finding_count"),
        }
        overall_ok = overall_ok and ok
    verdict["clean"] = overall_ok
    (out_dir / "erc-verdict.json").write_text(
        json.dumps(verdict, indent=2) + "\n"
    )
    return verdict
