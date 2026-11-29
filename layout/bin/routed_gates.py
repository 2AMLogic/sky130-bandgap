#!/usr/bin/env python3
"""layout/bin/routed_gates.py -- issue #799: the routed flow's verification
gates, thick-oxide (5 V) legality overlay and DRC/ERC runners, split out of
`gen_bandgap_routed.py` -- the same shape of move #221 made for that file's
bus/routing logic (`bus_routing.py`) and #227 for its Step 10 record
renderer (`routed_record.py`). Pure move, verbatim (including comments); no
gate condition, overlay geometry, `klt` invocation or written record
changes.

What lives here is everything that *judges* the composed layout rather than
*draws* it:

* the flow's own honesty gates -- `assert_no_merged_pin_names()` /
  `merged_pin_names_from_extract()` (label collisions),
  `split_routed_nets()` (a node the router calls routed whose met1 is in
  two pieces) and `run_met2_drc()` (the escape plane against sky130's
  source rules);
* the thick-oxide legality overlay of issue #620 -- the HV constants,
  `mos_hvi_blocks()` and `build_hv_fixup_overlay()` -- and the gates that
  prove it: `run_pdk_bound_extract()`, `expected_mos_fingers()`,
  `check_amp_terminal_census()` (issue #669), `run_hv_drc()` with its
  failing enclosure control, and `run_supply_erc()` with
  `classify_well_boxes()`;
* `flow_gate()`, the named-condition composition that is the flow's exit
  status, and `sha256_of()`, the one hashing delegate those runners share.

`gen_bandgap_routed.main()` calls the runners and `flow_gate()` from here,
and nothing here calls back into it. The one thing this module needs from
the generator is its block table, which reaches it as an argument --
`mos_hvi_blocks(blocks)`, `build_hv_fixup_overlay(..., blocks=...)`,
`run_hv_drc(..., blocks=...)` and `run_supply_erc(..., blocks=...)` -- the
same contract `render_record(blocks=BLOCKS)` already uses. The routed
flow's import graph therefore stays strictly acyclic
(`layout/tests/test_import_graph.py` keeps it so):

                          +-> routed_gates ---------------------------+-> gen_bandgap_routed
    layout_common <-------+
                          +-> bus_routing <- routed_record -----------+

`routed_gates` and the `bus_routing <- routed_record` chain are siblings:
neither imports the other, and this module never imports
`gen_bandgap_routed`. Its own dependencies are `layout_common` (`klt_gen`,
`run_klt_json`), the leaf helpers `met1_bus` and `erc_supply_record` under
`layout/bin/`, and the repo-owned `scripts/ci/mos_flavour.py` and
`scripts/ci/content_hash.py`. It re-exports `mos_flavour`'s four shared
names (`HVI_MOS_MODELS`, `X_CARD_MODEL_FIELD`, `check_mos_flavour`,
`raw_mos_card_counts`) for the generator's `main()` and the tests -- the
re-export `gen_bandgap_routed.py` carried since issue #727.

Standard library only, like every other script under `layout/bin/`: the
two `klayout.db` needs (`met2_drc.py`, `gds_layer_boxes.py`) are shelled
out to the layout venv's interpreter rather than imported.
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
from layout_common import klt_gen, run_klt_json  # noqa: E402
from mos_flavour import (  # noqa: E402  -- repo-owned helper, shared with sim/ (issue #727)
    HVI_MOS_MODELS,  # noqa: F401  -- re-exported, see the module docstring
    X_CARD_MODEL_FIELD,
    check_mos_flavour,  # noqa: F401  -- re-exported, see the module docstring
    raw_mos_card_counts,  # noqa: F401  -- re-exported, see the module docstring
)

# ---------------------------------------------------------------------------
# Thick-oxide (5 V) device flavour (issue #620). DR-005 runs the block from
# 3.3 V +/-10% and every schematic MOS card is a `*_g5v0d10v5` (5 V
# thick-oxide) device -- through the thirty-sixth increment this layout drew
# every one of them as thin-oxide 1.8 V geometry, and nothing checked the
# difference: the curated deck's extraction binds both flavours to the same
# generic `nfet`/`pfet` class, so LVS passed either way. The constants below
# drive the first two halves of the correction: the generator flavour marker
# (every MOS block's `voltage_flavor` param) and the legality overlay
# (:func:`build_hv_fixup_overlay` -- see HV_FIXUP_NOTE). The third half, the
# PDK-bound flavour gate, is `check_mos_flavour` with its wrapper table
# (`HVI_MOS_MODELS`) and `X`-card model field (`X_CARD_MODEL_FIELD`), shared
# with the post-layout gate through `scripts/ci/mos_flavour.py` (issue #727).
# ---------------------------------------------------------------------------
#: The `klt gen` `mos_array`/`diff_pair` thick-oxide marker name on sky130.
#: Draws the 75/20 `hvi` voltage-class marker (plus the implant/npc shapes
#: the flavour needs) over each unit device; `drc_hints.voltage_flavor`
#: echoes it back and `voltage_flavor_mark_present` confirms the marker
#: landed. Both pinned-klt PCells support it (verified against klt 0.8.0).
MOS_VOLTAGE_FLAVOUR = "hvi"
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
#: The isolated enclosure control :func:`run_hv_drc` regenerates from
#: the `blocks` table it is handed and feeds `klt drc --negative-control`:
#: the raw generator output for the injector NMOS, whose un-corrected hvi
#: marker sits 0.15 um off its diffusion -- 0.03 um short of
#: `hvdifftap.22`. A run whose control comes back clean has not executed
#: the HV group and must not be trusted.
HV_DRC_CONTROL_BLOCK = "su_inj"
HV_DRC_CONTROL_CATEGORIES = ("hvdifftap.22",)


def assert_no_merged_pin_names(netlist_path: Path) -> list[str]:
    """Fail the flow on any extracted net whose name is two pin names joined
    by `|` -- KLayout's notation for "two labels, one net".

    Returns the offending names (empty is the only acceptable result). A
    merged name always means the layout asserted an equality between two
    schematic nodes that the schematic does not contain, which is a worse
    error than an open node and is invisible to both DRC and the drawn-short
    check (the shapes involved are legal and well separated -- it is the
    *labels* that collide).
    """
    merged = sorted(
        {
            token
            for token in re.findall(r"[A-Za-z_$][\w$|\\]*", netlist_path.read_text())
            if "|" in token
        }
    )
    return merged


def merged_pin_names_from_extract(extract: dict[str, Any]) -> list[str]:
    """The label-collision gate as seen through a record's committed
    `extract.json`, for store-backed records whose netlist bytes git does
    not keep (issue #440 ruling).

    `klt extract` leaves two independent traces of "two labels, one net":
    the `merged_net_labels` list (current schema only; never observed
    populated in the tree), and the merged name in `nets[].name`. The two
    writers disagree on notation: the netlist carries `A|B` (what
    :func:`assert_no_merged_pin_names` scans for) but `extract.json` carries
    `A,B` -- measured on every collided record in the tree (e.g.
    `20260804-012421-1a97bf5`: `TAIL,VOUT`) and on none of the clean ones.
    Both separators are flagged so neither writer's convention is assumed.

    Returns the offending names (empty is the only acceptable result).
    Raises ValueError when the dict carries no usable signal -- neither a
    `merged_net_labels` list nor at least one labelled (non-`$N`) entry in
    `nets[]`: an extract that cannot say anything about label collisions
    must fail the gate, not silently pass it.
    """
    merged_labels = extract.get("merged_net_labels")
    nets = extract.get("nets")
    net_names = [
        str(net.get("name", ""))
        for net in (nets if isinstance(nets, list) else [])
        if isinstance(net, dict)
    ]
    has_labelled_net = any(
        name and not name.startswith("$") for name in net_names
    )
    if not isinstance(merged_labels, list) and not has_labelled_net:
        raise ValueError(
            "extract.json carries neither a merged_net_labels list nor any "
            "labelled nets[] entry -- no label-collision signal to assert on "
            f"(keys: {sorted(extract)})"
        )
    names: set[str] = set()
    if isinstance(merged_labels, list):
        names.update(str(label) for label in merged_labels if str(label).strip())
    names.update(name for name in net_names if "|" in name or "," in name)
    return sorted(names)


def split_routed_nets(
    routes: list[dict[str, Any]], components: dict[str, int]
) -> dict[str, int]:
    """Every node the router reports as fully `routed` whose drawn met1 is
    nonetheless in more than one piece, as `{net: piece count}`.

    `Met1Bus.components()` counts the connected components of each node's own
    met1. One is the only honest answer for a node this router claims it
    joined end to end -- two means the flow drew a node it *believes* is one
    conductor as two islands that never touch, which is the exact inverse of
    the drawn-short failure and is invisible to every downstream check: DRC
    sees two legal wires, `klt extract` sees two anonymous nets with nothing
    in `warnings[]`, and the coverage table -- which scores the router's own
    hop bookkeeping, not the geometry -- still reports the node as drawn.

    Restricted to `routed` nodes on purpose. A node that came up a hop short
    is *supposed* to be in more than one piece; gating on it would only
    re-report what the coverage table already says, and would make this check
    fire on every partial run instead of on the bug it exists to catch.
    """
    return {
        route["net"]: components[route["net"]]
        for route in routes
        if route.get("routed") and components.get(route["net"], 1) != 1
    }


def run_met2_drc(
    klt: str, gds_path: Path, top: str, out_dir: Path
) -> dict[str, Any]:
    """Run `layout/bin/met2_drc.py` on the composed GDS and persist its report.

    Shelled out rather than imported because this script is deliberately
    stdlib-only (it drives `klt` as a subprocess and never imports it), while
    the met2 check needs `klayout.db`. The interpreter is taken from the same
    venv the `--klt` executable lives in, which is where `layout/bin/
    setup-venv.sh` puts both.
    """
    python = Path(klt).with_name("python")
    if not python.exists():  # pragma: no cover -- non-venv klt on PATH
        python = Path(sys.executable)
    report_path = out_dir / "met2-drc.json"
    result = subprocess.run(
        [
            str(python),
            str(Path(__file__).resolve().parent / "met2_drc.py"),
            str(gds_path),
            "--top",
            top,
            "-o",
            str(report_path),
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    if result.returncode not in (0, 3):
        raise RuntimeError(
            f"met2_drc.py failed ({result.returncode}):\n{result.stderr}"
        )
    return json.loads(report_path.read_text())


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

    params_path = out_dir / f"{cell_name}.draw.json"
    params_path.write_text(
        json.dumps({"shapes": shapes, "labels": []}, indent=2) + "\n"
    )
    gds_path = out_dir / f"{cell_name}.gds"
    run_klt_json(
        klt,
        "draw",
        "--params",
        str(params_path),
        "--cell-name",
        cell_name,
        "-o",
        str(gds_path),
    )
    report = {
        "schema_version": 1,
        "generator": "draw",
        "cell_name": cell_name,
        "gds_path": str(gds_path.resolve()),
        "pdk": pdk_info,
        "bbox_um": {"x0": 0.0, "y0": 0.0, "x1": 0.0, "y1": 0.0},
        "device_count": 0,
        "ports": [],
        "drc_hints": {
            "min_spacing_um": None,
            "matched_group_id": None,
            "snapped_to_grid": False,
            "notes": ["thick-oxide legality overlay (issue #620)"],
        },
        "warnings": [],
        "shape_count": len(shapes),
        "blocks": summary,
    }
    (out_dir / f"{cell_name}.gen.json").write_text(
        json.dumps(report, indent=2) + "\n"
    )
    (out_dir / f"{cell_name}.summary.json").write_text(
        json.dumps(summary, indent=2) + "\n"
    )
    return report


def flow_gate(
    *,
    drc_clean: bool,
    within_budget: bool,
    full_scale_ladder: bool,
    r2_leg_matches: bool,
    all_classes: bool,
    pin_count: int,
    met1_conflicts: list[Any],
    merged_pin_names: list[str],
    split_routed: dict[str, int],
    met2_drc_clean: bool = True,
    mos_flavour_clean: bool = True,
    hv_drc_clean: bool = True,
    erc_supply_clean: bool = True,
    amp_terminals_named: bool = True,
) -> dict[str, bool]:
    """The flow's pass/fail gate, as a named condition per row.

    Kept a pure function of already-measured values (rather than an inline
    boolean at the end of :func:`main`) for two reasons: the composition is
    then unit-testable without a `klt` install or a PDK -- see
    `layout/tests/test_routed_flow_gates.py` -- and a failing run can name
    *which* condition failed instead of only reporting exit 1.

    What is deliberately NOT in here: `klt lvs`-clean and schematic-net
    coverage. Schematic-net coverage is recorded as a measured number in
    record.md's own scoreboard instead of gated, for the same
    hides-the-evidence reason given below. `klt lvs`-clean was historically
    blocked by upstream `klt` gaps as well
    (layout/generator-notes.md#mos-gate-note,
    layout/generator-notes.md#res-flavor-note), but no longer is: since
    `MCC` was drawn as the `amp_cc` block
    (layout/generator-notes.md#mcc-mim-infeasible-note) every gap this
    flow ever named as blocking has been closed upstream. What keeps
    `lvs_clean` out of this gate is only that gating on it alongside
    `within_budget` would make a budget-only regression harder to tell
    apart from an LVS regression at a glance. The recorded verdict moves
    from increment to increment, so it is the generated record.md's to
    state, never this docstring's. The Area budget
    is DR-007's ratified one (`spec/decision-records/DR-007-mcc-area-budget.md`),
    applied by `routed_record.render_record`. Wiring `lvs_clean` in is left
    as a follow-up.

    The four that ARE gated and are not about the tool's own verdicts --
    `no_drawn_shorts`, `no_merged_pin_names`, `no_split_routed_nets` and
    `met2_drc_clean` -- are this flow's own honesty checks. The first two
    catch a way the layout could claim connectivity the schematic does not
    contain (through metal, and through a pin label respectively); the third
    catches the inverse, a node this flow's own bookkeeping calls routed
    while the drawn metal is still in two pieces (see
    :func:`split_routed_nets`); the fourth re-checks the met2 escape plane
    against sky130's own source DRC rules, independently of the curated deck
    `drc_clean` above reports on -- which at this flow's pinned
    `klayout-tools==0.8.0` has rules for the plane's quantities, `met2.area.1`
    (`m2.6`) included (layout/generator-notes.md#met2-escape-note), but
    is laxer on enclosure than this check's 0.085 um on every edge, and
    passes an orphan via1 cut clean, which this check catches. None of the
    first three is visible to `klt drc` at all.

    `r2_leg_length_matches` is the fifth of that kind, and the newest (issue
    #91). `full_scale_ladder` above only checks that the ladder is drawn at
    its real unit *count*; it says nothing about the resulting *length*,
    which is what design/bandgap_core.sch actually specifies and what sets
    K = R2/R1. The 286-um-vs-270-um defect issue #91 fixed passed
    `full_scale_ladder` for nineteen increments, and `r2_leg_length()`'s
    verdict reached only record.md's table -- reported, never gated. It is
    gated here so the same class of regression fails the flow.
    """
    return {
        "drc_clean": drc_clean,
        "met2_drc_clean": met2_drc_clean,
        "within_budget": within_budget,
        "full_scale_ladder": full_scale_ladder,
        "r2_leg_length_matches": r2_leg_matches,
        "device_classes_present": all_classes,
        "pins_promoted": pin_count > 0,
        "no_drawn_shorts": not met1_conflicts,
        "no_merged_pin_names": not merged_pin_names,
        "no_split_routed_nets": not split_routed,
        # Issue #620: the schematic's MOS cards are all 5 V thick-oxide
        # devices, so the layout must bind every finger to the matching
        # `*_g5v0d10v5` wrapper in a PDK-bound extraction -- one thin-oxide
        # card among 73 correct ones fails this row (see check_mos_flavour).
        "mos_flavour_bound": mos_flavour_clean,
        # The HV rule group of the pinned PDK's own source deck (FEOL on),
        # run with a failing enclosure control: zero applicable HV
        # violations on the composed GDS (see run_hv_drc).
        "hv_drc_clean": hv_drc_clean,
        # Supply/n-well-tie ERC on this exact GDS, gated exactly like
        # run-erc-supply-flow.sh gates it, negative control included (see
        # run_supply_erc).
        "erc_supply_clean": erc_supply_clean,
        # Issue #669: every amp_pmirr / amp_cc PFET card's terminals sit on
        # the labelled net the schematic states, none on an unnamed island
        # (see check_amp_terminal_census).
        "amp_terminals_named": amp_terminals_named,
    }


# ---------------------------------------------------------------------------
# Thick-oxide flavour gate (issue #620): the raw, pre-translation output of
# a PDK-bound extraction must bind every schematic MOS finger to the 5 V
# wrapper card of its polarity.
# ---------------------------------------------------------------------------
#: `M<name> d g s b <model> [param=val ...]` -- the model field of a
#: reference M card, 0-based index 5.
M_CARD_MODEL_FIELD = 5


def expected_mos_fingers(reference_text: str) -> dict[str, int]:
    """Sum the parallel multiplier `m` of every MOS card, per polarity.

    The reference netlist is the schematic-side truth: each `M` card states
    one device's polarity (its model name) and its finger count (`m=`,
    default 1). Summing per polarity gives exactly the number of unit
    devices the layout must draw -- for this reference, 19 NFET and 54 PFET
    fingers (16 of the PFET fingers are MMCC, the compensation cap). A
    layout that binds a different number of raw wrapper cards is a layout
    that changed multiplicity, whatever its schematic transcription says.
    """
    counts = {"nfet": 0, "pfet": 0}
    for line in reference_text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("*") or stripped[0] not in "Mm":
            continue
        tokens = stripped.split()
        if len(tokens) <= M_CARD_MODEL_FIELD:
            continue
        model = tokens[M_CARD_MODEL_FIELD]
        if model not in counts:
            continue
        m = 1
        for token in tokens[M_CARD_MODEL_FIELD + 1 :]:
            key, _, value = token.partition("=")
            if key.lower() == "m" and value:
                try:
                    m = int(float(value))
                except ValueError:
                    m = 1
        counts[model] += m
    return counts


#: Expected terminal census of the error amplifier's two PMOS groups whose
#: fingers a split VDD trunk strands (issue #669). Keyed by the PDK-bound
#: card's (L, W) in um; each entry is `(diffusion pair, gate, bulk, cards)`
#: per distinct terminal signature, the diffusion pair unordered. Transcribed
#: from `layout/bandgap-core/reference.spice` (MCC m=16; MP3/MP4 m=8 each).
AMP_PFET_CENSUS: dict[tuple[float, float], list[tuple[tuple[str, str], str, str, int]]] = {
    (20.0, 30.0): [(("VDD", "VDD"), "GDRV", "VDD", 16)],
    (20.0, 6.0): [
        (("PN", "VDD"), "PN", "VDD", 8),
        (("GDRV", "VDD"), "PN", "VDD", 8),
    ],
}


def check_amp_terminal_census(netlist_text: str) -> dict[str, Any]:
    """Score every amp_cc / amp_pmirr PFET card's terminals against the
    schematic's named nets in the raw PDK-bound extraction.

    A card whose gate, bulk or diffusion sits on an unnamed island (`$12`,
    `\\$179`), or on the wrong named net, is reported in `bad_cards`; a
    signature whose card count differs from the schematic's is reported in
    `count_mismatches`. Passes only when both are empty -- a missing card
    fails the count, a mis-wired one fails the signature.
    """
    observed: dict[tuple[float, float], dict[tuple[Any, ...], int]] = {}
    for line in netlist_text.replace("\n+", " ").splitlines():
        tokens = line.strip().split()
        if (
            len(tokens) <= X_CARD_MODEL_FIELD
            or tokens[0][0] not in "Xx"
            or "pfet" not in tokens[X_CARD_MODEL_FIELD]
        ):
            continue
        params = {
            k.upper(): v
            for k, _, v in (t.partition("=") for t in tokens[X_CARD_MODEL_FIELD + 1 :])
        }
        try:
            key = (float(params["L"]), float(params["W"]))
        except (KeyError, ValueError):
            continue
        if key not in AMP_PFET_CENSUS:
            continue
        sig = (tuple(sorted((tokens[1], tokens[3]))), tokens[2], tokens[4])
        observed.setdefault(key, {})
        observed[key][sig] = observed[key].get(sig, 0) + 1
    bad_cards: list[dict[str, Any]] = []
    count_mismatches: list[dict[str, Any]] = []
    for key, expected in AMP_PFET_CENSUS.items():
        allowed = {(tuple(sorted(d)), g, b): n for d, g, b, n in expected}
        seen = observed.get(key, {})
        for sig, n in seen.items():
            if sig not in allowed:
                bad_cards.append(
                    {"L": key[0], "W": key[1], "diffusion": list(sig[0]),
                     "gate": sig[1], "bulk": sig[2], "cards": n}
                )
        for sig, n in allowed.items():
            if seen.get(sig, 0) != n:
                count_mismatches.append(
                    {"L": key[0], "W": key[1], "diffusion": list(sig[0]),
                     "gate": sig[1], "bulk": sig[2],
                     "expected": n, "observed": seen.get(sig, 0)}
                )
    return {
        "clean": not bad_cards and not count_mismatches,
        "bad_cards": bad_cards,
        "count_mismatches": count_mismatches,
    }


def run_pdk_bound_extract(
    klt: str, gds_path: str, top: str, out_dir: Path, cell: str
) -> tuple[str, dict[str, Any]]:
    """Run the PDK-bound extraction whose raw netlist the flavour gate reads.

    A separate run from the curated-deck extraction the flow's LVS uses:
    `--pdk` is what makes `klt extract` bind devices to the PDK's own
    wrapper cards (the curated run's generic `nfet`/`pfet` M cards carry no
    flavour and never could). The generic extract stays the LVS input;
    nothing about it changes.
    """
    netlist_path = out_dir / f"{cell}.pdk.spice"
    extract = run_klt_json(
        klt,
        "extract",
        gds_path,
        "--deck",
        "sky130",
        "--pdk",
        "sky130A",
        "--top",
        top,
        "-o",
        str(netlist_path),
    )
    (out_dir / "extract.pdk.json").write_text(
        json.dumps(extract, indent=2) + "\n"
    )
    return netlist_path.read_text(), extract


def sha256_of(path: str | Path) -> str:
    """Bare sha256 of a file, via the repo's one implementation.

    `scripts/ci/content_hash.py` owns every SHA-256 call site (issue #538
    consolidated ten drifting copies into it), so this delegates rather
    than re-implementing -- the digest convention (bare hex here, the
    `sha256:`-tagged form where a contract needs it) stays visible in the
    helper's name at the call site.
    """
    return sha256_file(str(path))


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

    * `--negative-control`: the raw generator output for the injector NMOS
      (regenerated from `blocks` every run, before any overlay is composed)
      must produce `hvdifftap.22` markers -- the enclosure failure the
      legality overlay exists to fix. A deck run that cannot fail has not
      run.
    * the report's own `coverage.rule_categories` must declare the HV
      categories, so a deck revision that silently dropped the group fails
      the gate instead of passing it.

    ``--top`` is deliberately not passed: `--negative-control` reruns the
    deck on the control with identical options, and the control's top cell
    is not the composed cell's name. Both streams have exactly one top
    cell (the flow composes one; `klt gen` emits one), so omitting it
    checks the same thing.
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
    klt_gen(
        klt,
        pdk,
        out_dir,
        {
            "id": control_id,
            "generator": control_block["generator"],
            "params": dict(control_block["params"]),
        },
    )
    control_gds = str((out_dir / f"{control_id}.gds").resolve())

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
            "source_sha256": sha256_of(deck_src),
            "feol_enabled_copy": str(deck_copy),
            "feol_copy_sha256": sha256_of(deck_copy),
        },
        "control": {
            "block": HV_DRC_CONTROL_BLOCK,
            "gds": control_gds,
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
    python = Path(klt).with_name("python")
    if not python.exists():  # pragma: no cover -- non-venv klt on PATH
        python = Path(sys.executable)
    boxes_path = out_dir / "nwell-boxes.json"
    result = subprocess.run(
        [
            str(python),
            str(Path(__file__).resolve().parent / "gds_layer_boxes.py"),
            gds_path,
            "--layer",
            "64",
            "--datatype",
            "20",
            "-o",
            str(boxes_path),
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise RuntimeError(
            f"gds_layer_boxes.py failed ({result.returncode}):\n"
            f"{result.stderr[-2000:]}"
        )
    boxes = json.loads(boxes_path.read_text())["shapes"]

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
        "gds_sha256": sha256_of(gds_path),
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
