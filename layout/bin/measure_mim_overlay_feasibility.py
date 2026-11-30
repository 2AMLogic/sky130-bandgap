#!/usr/bin/env python3
"""layout/bin/measure_mim_overlay_feasibility.py -- measure whether the amp's
compensation cap (MCC) can be realized as a `cap_mim` overlay above the
composed `bandgap-core` cell, instead of drawn in-plane as the PMOS-as-cap
`design/error_amp.sch` states.

Why this exists
---------------
Issue #62's operator ruling (2026-08-11) requires MCC to be *realized* --
it sets the amp's dominant pole (`cc_mcc` = 21.04..21.56 pF across all 45
corners of `sim/error-amp-loop/`), so leaving it undrawn means the fabricated
block is a different, uncompensated circuit from the one that passed sim. The
ruling's *preferred* realization is a MiM-cap overlay, because a MiM sits in
upper metal and can overlay the existing active/poly layout at ~zero
incremental footprint, closing LVS while holding the ratified area budget.
Its fallback is drawing MCC as the MOS cap it already is, plus a decision
record re-budgeting the area.

Which branch applies is a *measurement*, not a judgement call, and this
harness is that measurement. It answers three questions, in the order that
matters:

1. **Is the overlay area there?** How much of the composed cell's own
   footprint is clear of the MiM stack's layers (`met3`/`met4` conductors and
   the `capm`/`capm2` top-plate marks), and how much would a MiM of the
   measured `cc_mcc` need at this deck's own capacitance coefficients?
2. **Can a drawn MiM cap be connected?** A cap whose plates cannot join
   `VDD`/`GDRV` is not a realization of MCC -- it is a floating two-terminal
   device that makes `mismatch_count` worse. Probed by building a minimal
   MiM-over-labelled-metal layout and running the same `klt extract --deck
   sky130` the flow runs.
3. **Would the drawn MiM geometry be DRC-checked?** Probed from `klt drc`'s
   own `coverage` block, not assumed.

Question 2 is measured against *this repo's pinned* `klt`
(`layout/requirements.txt`), which is the build every record here is produced
with -- and it is the question upstream is actively moving on
(klayout-tools#619/#621 made met3/met4 connectivity levels; #775 asks for the
`top_plate_via` that would finish the top plate). So a future pin bump could
flip question 2's answer.

**It would not flip the conclusion**, because there is a fourth gate this
harness deliberately does not try to measure with a probe -- it is a
documented fact about the design, not about the tool. `klt lvs` compares the
drawn cell against `reference.spice`, which transcribes
`design/bandgap_core.sch` + `design/error_amp.sch`, and MCC is stated there
as `MMCC VDD GDRV VDD VDD pfet L=20U W=30U m=16`. A `cap_mim` in the layout
does not match a `pfet` in the reference -- realizing MCC as a MiM would
require *changing the schematic*, which (a) contradicts issue #9's ratified
acceptance criterion restricting this cell to
`sky130_fd_pr__nfet_g5v0d10v5`/`pfet_g5v0d10v5` (the reason
`design/error_amp.sch` says `cap_mim_m3_*` is "deliberately not used"),
(b) invalidates the 45-corner loop-stability evidence in
`sim/error-amp-loop/`, which measures `cc_mcc` for *this* device at every PVT
point, and (c) is a change to a closed cell that issue #62's own operator
ruling put outside this issue's scope. See this harness's rendered record.

Relationship to `layout/matching-plan.md` Section 7bb
-----------------------------------------------------
Section 7bb reaches the same verdict from a hand-built three-geometry `klt
draw` reproduction across two `klt` pins, and its tooling evidence is the
stronger of the two -- this harness deliberately does not duplicate it. What
this adds is the part that was prose there and is a *number* here, produced
by running rather than by asserting:

* the MiM-clear overlay area, measured off the composed GDS itself;
* the plate area a replacement would need, solved from the deck's own
  two-term capacitance law at the **measured** `cc_mcc` (Section 7bb and the
  ruling both size from the ~29 pF analytic `Cox*W*L`, ~35% above what
  `sim/error-amp-loop/` measures);
* the DRC-coverage gap on the MiM layers (filed as klayout-tools#776);
* and, most usefully, re-runnability: klayout-tools#775 is the fix that
  would flip the tooling half of this answer, so the next pin bump can
  re-measure in one command instead of re-deriving the argument.

It is deliberately NOT part of `run-bandgap-routed-flow.sh`'s gate: it draws
nothing into the cell, changes nothing, and writes only its own append-only
evidence directory.

Usage
-----
    layout/.venv/bin/python layout/bin/measure_mim_overlay_feasibility.py \\
        --record layout/bandgap-core/reports/<record-id> \\
        --out-dir layout/bandgap-core/mim-overlay-feasibility/<record-id>

Requires `layout/.venv` (see `setup-venv.sh`): it imports `klayout.db` to
measure drawn area and to synthesize the connectivity probe, and shells out
to the same pinned `klt` the flow uses.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from layout_common import run_klt_json  # noqa: E402

if TYPE_CHECKING:  # pragma: no cover -- typing only
    import klayout.db as kdb

#: The MiM stack layers sky130's curated extraction deck names, as
#: `(gds_label, (layer, datatype), role)`. Transcribed from
#: `klayout_tools.decks.sky130.EXTRACTION_DECK.capacitors` -- both entries'
#: `top_plate`/`bottom_plate` -- so this harness measures against the deck the
#: flow actually runs, not a hand-copied layer table.
MIM_STACK_LAYERS: tuple[tuple[str, tuple[int, int], str], ...] = (
    ("70/20", (70, 20), "met3.drawing (cap_mim bottom plate)"),
    ("89/44", (89, 44), "capm.drawing (cap_mim top plate)"),
    ("71/20", (71, 20), "met4.drawing (cap_mim_m4 bottom plate)"),
    ("97/44", (97, 44), "capm2.drawing (cap_mim_m4 top plate)"),
)

#: The subset of `MIM_STACK_LAYERS` that `probe_connectivity()` actually
#: draws into the probe GDS (the `cap_mim` stack, not `cap_mim_m4`). The DRC
#: coverage record describes *that* GDS, so only these layers can ever be
#: reported as checked or unchecked; the other two are "not drawn in the
#: probe" whatever the composed cell or the deck says.
PROBED_MIM_LAYERS: frozenset[str] = frozenset({"70/20", "89/44"})

#: File name of the connectivity probe GDS, shared by the function that
#: writes it and the one that sends it to `klt drc`.
PROBE_GDS_NAME = "mim_connectivity_probe.gds"

PROBE_LABELLED_NETS: tuple[str, ...] = ("PLATE_LO", "PLATE_HI")

#: `EXTRACTION_DECK.capacitors[*]`'s tt-corner coefficients (both sky130 MiM
#: stacks share them): C = area_cap_f_um2 * A + perim_cap_f_um * P.
AREA_CAP_F_UM2 = 2.0e-15
PERIM_CAP_F_UM = 1.9e-16

#: MCC's measured gate capacitance, in farads, across the 45 PVT corners of
#: `sim/error-amp-loop/records/20260803-085320-e599e30.md` (`cc_mcc`). The
#: *max* is the sizing target: a replacement compensation cap that is smaller
#: than the one the loop-stability record measured is not a like-for-like
#: substitution.
CC_MCC_MIN_F = 2.10357e-11
CC_MCC_MAX_F = 2.15618e-11

#: The analytic `Cox*W*L*m` figure the operator ruling and
#: `layout/matching-plan.md` Section 7bb size MCC's replacement from (~29
#: pF). Not a sizing target -- kept so `render_record()` can say, per record,
#: whether sizing from it instead of the measured value would change the
#: answer to question 1.
ANALYTIC_CC_MCC_F = 29e-12


def _square_plate_side_um(target_f: float) -> float:
    """Side length (um) of the square MiM plate that reaches `target_f`.

    Solves `AREA_CAP_F_UM2 * s^2 + PERIM_CAP_F_UM * 4s = target_f` -- the
    deck's own two-term law, not the area term alone, so the number is not
    quietly optimistic by the perimeter/fringe contribution.
    """
    a = AREA_CAP_F_UM2
    b = 4.0 * PERIM_CAP_F_UM
    c = -target_f
    return (-b + math.sqrt(b * b - 4.0 * a * c)) / (2.0 * a)


def _layer_area_um2(layout: kdb.Layout, layer: tuple[int, int]) -> float:
    """Merged drawn area (um^2) of one layer across the whole layout."""
    import klayout.db as kdb

    index = layout.find_layer(layer[0], layer[1])
    if index is None:
        return 0.0
    region = kdb.Region()
    for cell in layout.top_cells():
        region.insert(cell.begin_shapes_rec(index))
    region.merge()
    return region.area() * layout.dbu * layout.dbu


def measure_overlay_area(gds_path: Path, label: str | None = None) -> dict[str, Any]:
    """Question 1: how much of the composed cell's footprint is MiM-clear?"""
    import klayout.db as kdb

    layout = kdb.Layout()
    layout.read(str(gds_path))
    tops = layout.top_cells()
    if len(tops) != 1:
        raise SystemExit(
            f"{gds_path}: expected exactly one top cell, found {len(tops)}"
        )
    bbox = tops[0].dbbox()
    footprint_um2 = bbox.width() * bbox.height()
    occupied = [
        {
            "layer": label,
            "role": role,
            "drawn_area_um2": _layer_area_um2(layout, layer),
        }
        for label, layer, role in MIM_STACK_LAYERS
    ]
    occupied_um2 = sum(entry["drawn_area_um2"] for entry in occupied)
    return {
        "gds": label or str(gds_path),
        "top_cell": tops[0].name,
        "bbox_um": {
            "x0": bbox.left, "y0": bbox.bottom,
            "x1": bbox.right, "y1": bbox.top,
        },
        "footprint_um2": footprint_um2,
        "mim_stack_layers": occupied,
        "occupied_um2": occupied_um2,
        "available_overlay_um2": footprint_um2 - occupied_um2,
    }


def measure_required_area() -> dict[str, Any]:
    """Question 1's other half: how much plate does a MiM MCC need?"""
    rows = []
    for label, target in (
        ("cc_mcc min (sim/error-amp-loop, 45 corners)", CC_MCC_MIN_F),
        ("cc_mcc max (sim/error-amp-loop, 45 corners)", CC_MCC_MAX_F),
    ):
        side = _square_plate_side_um(target)
        rows.append(
            {
                "basis": label,
                "target_f": target,
                "square_plate_side_um": side,
                "plate_area_um2": side * side,
            }
        )
    return {
        "area_cap_f_um2": AREA_CAP_F_UM2,
        "perim_cap_f_um": PERIM_CAP_F_UM,
        "variants": rows,
    }


def _labelled_nets_found(netlist: str) -> list[str]:
    """Which of `PROBE_LABELLED_NETS` appear in `netlist`, in draw order.

    This is the per-net record: `_both_plates_on_labelled_nets()` turns it
    into question 2's flag, and `render_record()` reads it to say *which*
    plate reached a net and which did not.
    """
    return [label for label in PROBE_LABELLED_NETS if label in netlist]


def _recorded_labelled_nets(connectivity: dict[str, Any]) -> list[str]:
    """Which of `PROBE_LABELLED_NETS` the payload's per-net record names, in
    draw order.

    Empty for a payload that predates `labelled_nets_found` -- the shape the
    one committed record has -- so such a payload carries no evidence that
    both plates reached, and `verdict()` scores it accordingly.
    """
    found = connectivity.get("labelled_nets_found") or []
    return [label for label in PROBE_LABELLED_NETS if label in found]


def _both_plates_on_labelled_nets(found: list[str]) -> bool:
    """Question 2's connectivity gate, and the meaning of
    `cap_terminals_reach_a_labelled_net`: `all(...)` over
    `PROBE_LABELLED_NETS` (issue #777, DR-023).

    A MiM cap with one plate on a named net is no more a realization of MCC
    than one with none, so a single net is a partial result that fails the
    gate. Before issue #777 the flag was `any(...)` over the two nets, and a
    one-net probe read FEASIBLE.
    """
    return all(label in found for label in PROBE_LABELLED_NETS)


def _missing_labelled_nets(found: list[str]) -> list[str]:
    """The nets of `PROBE_LABELLED_NETS` absent from `found`, in draw order."""
    return [label for label in PROBE_LABELLED_NETS if label not in found]


def probe_connectivity(klt: str, work_dir: Path) -> dict[str, Any]:
    """Question 2: does a drawn MiM cap's terminals reach a named net?

    Builds the most favourable possible case -- a `capm` top plate over a
    `met3` bottom plate that *overlaps two labelled met2 wires* -- and reads
    back what `klt extract --deck sky130` makes of it. If the plates joined
    the deck's connectivity graph anywhere, this is the layout where it would
    show.
    """
    import klayout.db as kdb

    work_dir.mkdir(parents=True, exist_ok=True)
    gds_path = work_dir / PROBE_GDS_NAME
    repo_root = Path(__file__).resolve().parents[2]

    layout = kdb.Layout()
    layout.dbu = 0.005
    top = layout.create_cell("mim_connectivity_probe")
    met2 = layout.layer(69, 20)
    met2_pin = layout.layer(69, 5)
    met3 = layout.layer(70, 20)
    capm = layout.layer(89, 44)
    # Two labelled met2 wires standing in for VDD / GDRV.
    top.shapes(met2).insert(kdb.DBox(0.0, 0.0, 20.0, 5.0))
    top.shapes(met2_pin).insert(
        kdb.DText("PLATE_LO", kdb.DTrans(kdb.DVector(10.0, 2.5)))
    )
    top.shapes(met2).insert(kdb.DBox(0.0, 10.0, 20.0, 15.0))
    top.shapes(met2_pin).insert(
        kdb.DText("PLATE_HI", kdb.DTrans(kdb.DVector(10.0, 12.5)))
    )
    # A met3 bottom plate laid directly over both, and a capm top plate.
    top.shapes(met3).insert(kdb.DBox(0.0, 0.0, 20.0, 15.0))
    top.shapes(capm).insert(kdb.DBox(2.0, 2.0, 18.0, 13.0))
    layout.write(str(gds_path))

    extract = run_klt_json(
        klt, "extract", str(gds_path), "--deck", "sky130",
        "--top", "mim_connectivity_probe",
    )
    (work_dir / "extract.json").write_text(json.dumps(extract, indent=2) + "\n")
    # `klt extract` writes its own `.spice` next to the input GDS, which is
    # already inside `work_dir` -- read it rather than writing a second copy.
    netlist_path = Path(extract["netlist_path"])
    netlist = netlist_path.read_text() if netlist_path.exists() else ""

    device_counts = extract.get("device_counts", {})
    recognised = sum(
        count for name, count in device_counts.items() if "cap_mim" in name
    )
    # The probe's own labelled nets are the thing to look for. Both plates
    # have to carry one for the cap to be wireable: one net is a partial
    # result (a met3-connectivity pin bump without the top-plate cut), not a
    # pass, so the flag is `all(...)` over the two (issue #777).
    nets_found = _labelled_nets_found(netlist)
    terminals_named = _both_plates_on_labelled_nets(nets_found)
    try:
        gds_label = str(gds_path.relative_to(repo_root))
    except ValueError:
        gds_label = str(gds_path)
    return {
        "gds": gds_label,
        "device_counts": device_counts,
        "cap_devices_recognised": recognised,
        "labelled_nets_drawn": list(PROBE_LABELLED_NETS),
        "cap_terminals_reach_a_labelled_net": terminals_named,
        "labelled_nets_found": nets_found,
        "extracted_netlist": netlist,
    }


def probe_drc_coverage(klt: str, gds_path: Path) -> dict[str, Any]:
    """Question 3: does the curated DRC deck check MiM geometry at all?"""
    drc = run_klt_json(klt, "drc", str(gds_path), "--deck", "sky130", allow_exit=(0, 3))
    coverage = drc.get("coverage", {})
    violations = drc.get("violations", [])
    violation_count = (
        len(violations) if isinstance(violations, list) else int(violations)
    )
    unchecked = set(coverage.get("layers_in_stream_without_rules", []))
    mim_unchecked = [
        {"layer": label, "role": role}
        for label, _, role in MIM_STACK_LAYERS
        if label in unchecked
    ]
    return {
        "status": drc.get("status"),
        "violation_count": violation_count,
        "deck_layers": coverage.get("deck_layers", []),
        "layers_in_stream_without_rules": sorted(unchecked),
        "mim_layers_without_rules": mim_unchecked,
    }


def verdict(
    overlay: dict[str, Any], required: dict[str, Any], connectivity: dict[str, Any]
) -> dict[str, Any]:
    worst = max(row["plate_area_um2"] for row in required["variants"])
    area_ok = overlay["available_overlay_um2"] >= worst
    # Scored off the per-net record, not the flag: before issue #777 the flag
    # was `any(...)`, so a payload written then could set it off one net. A
    # payload that predates the record names no nets and scores no.
    found = _recorded_labelled_nets(connectivity)
    connect_ok = _both_plates_on_labelled_nets(found)
    return {
        "overlay_area_sufficient": area_ok,
        "required_plate_area_um2": worst,
        "available_overlay_um2": overlay["available_overlay_um2"],
        "mim_terminals_connectable": connect_ok,
        "feasible": area_ok and connect_ok,
    }


def _drc_rule_state(label: str, drc: dict[str, Any]) -> str:
    """Section 4 table cell for one MiM stack layer, read off `klt drc`'s own
    `coverage` block about the *probe* GDS -- never off the composed cell's
    drawn area, which is a different layout from the one that was checked.

    `layers_in_stream_without_rules` is the stream minus `deck_layers`, so a
    probed layer is either listed there (no rule) or covered; the two
    unprobed layers are known to the payload only through `deck_layers`.
    """
    if label in {e["layer"] for e in drc["mim_layers_without_rules"]}:
        return "**no** (in stream, no rule)"
    if label in PROBED_MIM_LAYERS:
        return "yes"
    deck_layers = set(drc.get("deck_layers") or [])
    if not deck_layers:
        return "not drawn in the probe"
    covered = "yes" if label in deck_layers else "no"
    return f"not drawn in the probe (deck rule: {covered})"


def _drc_verdict_paragraph(drc: dict[str, Any]) -> str:
    """Section 4's closing paragraph, from this run's `status`,
    `violation_count` and uncovered MiM layers -- not a fixed "clean verdict
    over rule-less layers" narrative, which was true of one `klt` pin.

    Same discipline as `measure_fixed_offset_variants.py`: a future re-run
    against a deck that gained the MiM rules must not leave the stale claim
    behind.
    """
    unchecked = [e["layer"] for e in drc["mim_layers_without_rules"]]
    listed = ", ".join(f"`{label}`" for label in unchecked)
    status, count = drc["status"], drc["violation_count"]
    opening = (
        "`klt drc --deck sky130` on the probe reports "
        f"`status={status}`, `violations={count}` -- "
    )
    own_checker = (
        "need this repo's own rule checker alongside it, the way "
        "`layout/bin/met2_drc.py` covers the met2 escape plane."
    )
    clean = status == "clean" and count == 0
    if clean and unchecked:
        return opening + (
            "a clean verdict that says nothing about the MiM geometry on "
            f"{listed}, because the curated deck has no rule for those "
            f"layers. A MiM overlay would therefore {own_checker}"
        )
    if clean:
        return opening + (
            "and every MiM layer drawn in the probe carries a curated rule, "
            "so this clean verdict does cover the probe's MiM geometry. That "
            "is a statement about this minimal probe, not about a real MCC "
            "overlay, whose geometry still has to be checked once drawn."
        )
    if status == "violations":
        head = opening + (
            "the curated rules did run against the probe's MiM geometry and "
            "flagged it; this is not a clean verdict."
        )
    else:
        head = opening + (
            "not an unconditional clean verdict, so the probe's MiM geometry "
            "is not established as DRC-clean."
        )
    if unchecked:
        head += (
            f" The deck carries no rule for {listed} as drawn in the probe, "
            f"so a MiM overlay would still {own_checker}"
        )
    return head


def _sizing_correction_clause(available: float, measured: float) -> str:
    """Section 2's closing clause: whether sizing from the measured `cc_mcc`
    rather than the analytic figure changes question 1's answer *for this
    cell*, which depends on how much overlay area this cell actually has."""
    analytic_um2 = _square_plate_side_um(ANALYTIC_CC_MCC_F) ** 2
    if available >= measured and available >= analytic_um2:
        return (
            "Either way the answer to question 1 is the same (both fit), "
            "which is why this correction changes nothing about the verdict "
            "-- but a future revisit should size from the measured number."
        )
    if available >= measured:
        return (
            "That correction matters here: the overlay area clears the "
            f"measured target ({available:,.0f} um^2 clear vs "
            f"{measured:,.0f} um^2) but not the analytic one "
            f"({analytic_um2:,.0f} um^2), so question 1 answers yes only "
            "because the replacement is sized from the measured number."
        )
    return (
        "The overlay area here clears neither target "
        f"({available:,.0f} um^2 clear vs {measured:,.0f} um^2 "
        f"measured and {analytic_um2:,.0f} um^2 analytic), so the correction "
        "changes nothing about question 1's answer -- but a future revisit "
        "should still size from the measured number."
    )


def _connected_nets_sentence(connectivity: dict[str, Any]) -> str:
    """Section 3's closing sentence for a probe whose per-net record or flag
    says a labelled net reached the netlist; the caller handles the probe
    for which neither does.

    Which plates reached is read off the per-net record, and question 2 is
    `all(...)` over it (issue #777): one net is a partial result that fails
    the gate, and a payload whose record does not name both cannot say
    "Both" -- the flag alone once meant `any(...)`.
    """
    found = _recorded_labelled_nets(connectivity)
    if _both_plates_on_labelled_nets(found):
        return (
            "Both plates carry the labelled nets, so a MiM MCC could be "
            "wired to `VDD`/`GDRV` and the overlay branch is open."
        )
    if found:
        reached, missing = found[0], _missing_labelled_nets(found)[0]
        return (
            f"**Only `{reached}` of the two labelled nets reaches the "
            f"extracted netlist; `{missing}` does not.** A MiM MCC wired to "
            "`VDD`/`GDRV` needs both plates on named nets, and this probe "
            "shows one, so question 2 reads **no**: "
            "`cap_terminals_reach_a_labelled_net` is `all(...)` over the two "
            "nets, and one plate on a net is a partial result, not a "
            "wireable cap."
        )
    return (
        "**This payload does not establish that the two plates both carry "
        "a labelled net.** `cap_terminals_reach_a_labelled_net` is set, but "
        "the per-net record does not name both `PLATE_LO` and `PLATE_HI`, "
        "and before issue #777 the flag was `any(...)` over the two nets, so "
        "one net could have set it. Question 2 reads **no** off this payload."
    )


def render_record(payload: dict[str, Any]) -> str:
    overlay = payload["overlay_area"]
    required = payload["required_plate"]
    connectivity = payload["connectivity_probe"]
    drc = payload["drc_coverage"]
    v = payload["verdict"]
    lines: list[str] = []
    a = lines.append
    a(f"# MiM-overlay feasibility for MCC: {payload['record_id']}")
    a("")
    a(
        "Measured answer to issue #62's operator ruling (2026-08-11), whose "
        "primary branch is \"realize MCC as a `cap_mim` overlay\" and whose "
        "fallback is \"draw MCC as the MOS cap it is, and re-budget the "
        "area\". Which branch applies is decided here, by measurement."
    )
    a("")
    a(f"**Verdict: MiM overlay is {'FEASIBLE' if v['feasible'] else 'INFEASIBLE'}.**")
    a("")
    a("| Question | Answer |")
    a("| --- | --- |")
    a(
        "| Is the overlay area there? | "
        f"{'**yes**' if v['overlay_area_sufficient'] else '**no**'} -- "
        f"{overlay['available_overlay_um2']:,.0f} um^2 clear vs "
        f"{v['required_plate_area_um2']:,.0f} um^2 needed |"
    )
    a(
        "| Can a drawn MiM cap's plates reach a named net? | "
        f"{'**yes**' if v['mim_terminals_connectable'] else '**no**'} -- see "
        "the connectivity probe below |"
    )
    a(
        "| Is drawn MiM geometry DRC-checked? | "
        f"{'**no**' if drc['mim_layers_without_rules'] else '**yes**'} -- "
        f"{len(drc['mim_layers_without_rules'])} of "
        f"{len(MIM_STACK_LAYERS)} MiM stack layers carry no curated rule "
        f"(probe `klt drc`: `status={drc['status']}`, "
        f"`violations={drc['violation_count']}`) |"
    )
    a("")
    a("## 1. Overlay area available above the composed cell")
    a("")
    a(f"Measured from `{overlay['gds']}` (top cell `{overlay['top_cell']}`).")
    a("")
    a("| Layer | Role | Drawn area |")
    a("| --- | --- | --- |")
    for entry in overlay["mim_stack_layers"]:
        a(
            f"| `{entry['layer']}` | {entry['role']} | "
            f"{entry['drawn_area_um2']:,.1f} um^2 |"
        )
    a("")
    a(
        f"Composed-cell footprint **{overlay['footprint_um2']:,.0f} um^2**, of "
        f"which **{overlay['occupied_um2']:,.1f} um^2** carries MiM-stack "
        f"geometry, leaving **{overlay['available_overlay_um2']:,.0f} um^2** "
        "clear. "
        + (
            "The cell draws on none of the MiM-stack layers above, so the "
            "whole footprint is available to an overlay in principle."
            if overlay["occupied_um2"] == 0
            else "The MiM-stack geometry the cell already draws is excluded "
            "from that figure."
        )
    )
    a("")
    a("## 2. Plate area a MiM MCC would need")
    a("")
    a(
        "At this deck's own tt-corner coefficients "
        f"(`area_cap_f_um2={required['area_cap_f_um2']:.2e}`, "
        f"`perim_cap_f_um={required['perim_cap_f_um']:.2e}`), solving "
        "`C = area*A + perim*P` for a square plate:"
    )
    a("")
    a("| Sizing basis | Target C | Square plate | Plate area |")
    a("| --- | --- | --- | --- |")
    for row in required["variants"]:
        a(
            f"| {row['basis']} | {row['target_f'] * 1e12:.2f} pF | "
            f"{row['square_plate_side_um']:.1f} x "
            f"{row['square_plate_side_um']:.1f} um | "
            f"{row['plate_area_um2']:,.0f} um^2 |"
        )
    a("")
    a(
        "**The sizing target is the measured capacitance, not the analytic "
        "one.** The operator ruling and `layout/matching-plan.md` Section 7bb "
        "both size this from a ~29 pF figure, which is `Cox*W*L*m` on the "
        "device's drawn gate area. `design/error_amp.sch` says explicitly "
        "that MCC's capacitance is *measured, not computed from Cox*W*L*, "
        "and `sim/error-amp-loop/`'s 45-corner run measures `cc_mcc` at "
        f"{CC_MCC_MIN_F * 1e12:.2f}-{CC_MCC_MAX_F * 1e12:.2f} pF -- the "
        "value the loop-stability result actually depends on. Sizing a "
        "replacement to the analytic number would over-build it by ~35%. "
        + _sizing_correction_clause(
            overlay["available_overlay_um2"], v["required_plate_area_um2"]
        )
    )
    a("")
    a("## 3. Connectivity probe (the decisive one)")
    a("")
    a(
        "A MiM cap whose plates cannot join `VDD` and `GDRV` is not a "
        "realization of MCC -- it is a floating two-terminal device, and "
        "adding one makes `klt lvs`'s `mismatch_count` *worse*, not zero. "
        "This probe is the most favourable case that can be drawn: a `capm` "
        "top plate over a `met3` bottom plate laid directly over two "
        "labelled met2 wires."
    )
    a("")
    recognised = connectivity["cap_devices_recognised"]
    a(
        f"`klt extract --deck sky130` recognises "
        f"**{recognised}** MiM cap device(s) "
        f"(`device_counts={json.dumps(connectivity['device_counts'])}`) -- "
        + (
            "so recognition is not the gap. The extracted netlist is:"
            if recognised > 0
            else "so recognition is the first gap: the deck does not turn "
            "the drawn `capm`-over-`met3` stack into a `cap_mim` device at "
            "all. The extracted netlist is:"
        )
    )
    a("")
    a("```spice")
    a(connectivity["extracted_netlist"].rstrip())
    a("```")
    a("")
    # A one-net probe is a partial result, not "neither": the per-net record
    # routes it to the sentence that names the net, whatever the flag says.
    found = _recorded_labelled_nets(connectivity)
    if found or connectivity["cap_terminals_reach_a_labelled_net"]:
        a(_connected_nets_sentence(connectivity))
    else:
        a(
            "**Neither plate carries either labelled net.** "
            + (
                "Neither `PLATE_LO` nor `PLATE_HI` appears on the extracted "
                "capacitor's terminals: they are anonymous, isolated nodes. "
                if recognised > 0
                else "With no capacitor extracted there is no terminal to "
                "carry `PLATE_LO` or `PLATE_HI`. "
            )
            + "That is all this probe establishes, and it establishes less "
            "than a statement about the deck: the probe lays `met3` directly "
            "over the two labelled `met2` wires with no `via2` (`69/44`) cut "
            "between them, so under the pinned `klt`'s deck this netlist is "
            "consistent both with the plates sitting outside the deck's "
            "connectivity graph and with the missing cut alone. Which levels "
            "`EXTRACTION_DECK.metals` lists has to be read off the pinned "
            "build, not inferred from this result."
        )
    a("")
    a("## 4. DRC coverage of the MiM stack")
    a("")
    a("| Layer | Role | Curated rule? |")
    a("| --- | --- | --- |")
    for label, _, role in MIM_STACK_LAYERS:
        a(f"| `{label}` | {role} | {_drc_rule_state(label, drc)} |")
    a("")
    a(_drc_verdict_paragraph(drc))
    a("")
    a("## 5. The gate this harness does not probe (and why it decides)")
    a("")
    a(
        "Questions 2 and 3 are measured against **this repo's pinned `klt`** "
        "(`layout/requirements.txt`) -- the build every record here is "
        "produced with. Upstream is moving on exactly this: "
        "klayout-tools#619 (merged via #621) made met3/met4 real "
        "connectivity levels, which fixes the *bottom* plate, and #775 asks "
        "for the `top_plate_via`/`top_plate_via_metal` pairing that would "
        "finish the top one. A future pin bump can flip question 2's answer, "
        "and this harness is re-runnable precisely so that it is re-measured "
        "rather than assumed."
    )
    a("")
    lvs_gate = (
        "`klt lvs` compares the drawn cell against `reference.spice`, which "
        "transcribes design/bandgap_core.sch + design/error_amp.sch, and MCC "
        "is stated there as `MMCC VDD GDRV VDD VDD pfet L=20U W=30U m=16`. "
        "**A `cap_mim` in the layout does not match a `pfet` in the "
        "reference** -- it would be an unmatched layout device *and* an "
        "unmatched reference device, i.e. `mismatch_count` 1 -> 2, not "
        "1 -> 0. Realizing MCC as a MiM therefore requires changing the "
        "schematic, and three ratified things say no:"
    )
    a(
        (
            "It would not flip the conclusion. "
            if not v["feasible"]
            else "This run's verdict is **FEASIBLE**, but that does not by "
            "itself realize MCC: `verdict()` scores area and extraction "
            "connectivity only, and the schematic-side gate is a separate "
            "one. "
        )
        + lvs_gate
    )
    a("")
    a(
        "1. **Issue #9's device menu.** Its acceptance criteria restrict this "
        "cell to `sky130_fd_pr__nfet_g5v0d10v5`/`pfet_g5v0d10v5`. "
        "design/error_amp.sch cites that restriction by name as the reason "
        "`cap_mim_m3_*` is \"deliberately not used\"."
    )
    a(
        "2. **The 45-corner loop-stability evidence.** "
        "`sim/error-amp-loop/` measures `cc_mcc` (21.04-21.56 pF) for *this* "
        "device at every PVT point and asserts a floor on it. A different "
        "device -- different C(V) behaviour, different parasitics -- would "
        "need that whole corner set re-run before the amp could be called "
        "stable again."
    )
    a(
        "3. **Issue #62's own operator ruling**, which put changes to the "
        "closed amp cell (and the #9/loop-stability re-verification they "
        "drag in) explicitly outside this issue's scope."
    )
    a("")
    a("## Consequence")
    a("")
    if v["feasible"]:
        drc_open = bool(drc["mim_layers_without_rules"]) or (
            drc["status"] == "violations"
        )
        a(
            "Both feasibility gates this harness scores (questions 1 and 2) "
            "answer yes"
            + (
                ", but question 3 does not: DRC coverage of the MiM stack "
                "is not clean, so drawn MiM geometry is not yet "
                "rule-checked"
                if drc_open
                else ""
            )
            + ", so the "
            "ruling's **overlay** branch is open as far as this harness "
            "goes: the area is there and a drawn MiM's plates can be wired, "
            "so MCC could be drawn as a `cap_mim` over the existing layout "
            "and hold the ratified area budget. Section 5's schematic-side "
            "gate is not measured here and still stands before that closes "
            "`klt lvs`."
        )
    else:
        area_ok = v["overlay_area_sufficient"]
        connect_ok = v["mim_terminals_connectable"]
        found = _recorded_labelled_nets(connectivity)
        partial = ""
        if not connect_ok and found:
            missing = _missing_labelled_nets(found)[0]
            partial = (
                f"only `{found[0]}` of the two labelled nets reaches the "
                f"extracted netlist and `{missing}` does not, so one plate "
                "could be wired and not both; "
            )
        a(
            "The ruling's **fallback** branch applies. "
            f"The area {'is' if area_ok else 'is not'} there (question 1); "
            f"the connectivity {'is' if connect_ok else 'is not'} "
            "(question 2); "
            + partial
            + (
                "and even when upstream finishes closing that, the "
                "schematic-side gate (Section 5) stands. "
                if not connect_ok
                else "and the schematic-side gate (Section 5) stands "
                "regardless. "
            )
            + "MCC is drawn as the MOS cap "
            "`design/error_amp.sch` already specifies -- which is what issue "
            "#9's ratified device menu requires, what keeps the drawn cell "
            "the same circuit the 45-corner loop-stability record measured, "
            "and what lets `klt lvs` reach `mismatch_count: 0` against an "
            "unedited reference -- and the area it costs is re-budgeted "
            "through the Area-row decision record `spec/decision-records/` "
            "carries for it (`DR-007-mcc-area-budget.md`). See "
            "`layout/matching-plan.md` Section 7bb for the same conclusion "
            "reached independently, with a three-geometry `klt draw` "
            "reproduction this harness's single probe deliberately does not "
            "repeat."
        )
    a("")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--record", required=True, type=Path,
        help="a layout/bandgap-core/reports/<record-id> directory",
    )
    parser.add_argument(
        "--out-dir", required=True, type=Path,
        help="evidence directory to write (created if missing)",
    )
    parser.add_argument(
        "--klt", default=str(Path(__file__).resolve().parents[1] / ".venv/bin/klt"),
        help="path to the pinned klt executable",
    )
    args = parser.parse_args(argv)

    record_dir = args.record.resolve()
    gds_path = record_dir / "bandgap_core_routed.gds"
    if not gds_path.exists():
        raise SystemExit(f"{gds_path}: not found (is --record a routed record?)")
    out_dir = args.out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    # Record the path the way a reader can re-run it: relative to the repo
    # root when it lives inside the checkout, absolute only when it does not.
    repo_root = Path(__file__).resolve().parents[2]
    try:
        gds_label = str(gds_path.relative_to(repo_root))
    except ValueError:
        gds_label = str(gds_path)
    overlay = measure_overlay_area(gds_path, gds_label)
    required = measure_required_area()
    connectivity = probe_connectivity(args.klt, out_dir)
    drc = probe_drc_coverage(args.klt, out_dir / PROBE_GDS_NAME)

    payload: dict[str, Any] = {
        "record_id": record_dir.name,
        "overlay_area": overlay,
        "required_plate": required,
        "connectivity_probe": connectivity,
        "drc_coverage": drc,
    }
    payload["verdict"] = verdict(overlay, required, connectivity)

    (out_dir / "feasibility.json").write_text(json.dumps(payload, indent=2) + "\n")
    (out_dir / "record.md").write_text(render_record(payload))
    print(f"measure_mim_overlay_feasibility.py: wrote {out_dir}/record.md")
    print(
        "  verdict: "
        f"{'FEASIBLE' if payload['verdict']['feasible'] else 'INFEASIBLE'} "
        f"(area_ok={payload['verdict']['overlay_area_sufficient']}, "
        f"connectable={payload['verdict']['mim_terminals_connectable']})"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
