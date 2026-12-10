#!/usr/bin/env python3
"""Unit coverage for `layout/bin/measure_mim_overlay_feasibility.py`.

The harness answers a question that decides a *spec* outcome — whether the
amp's compensation cap can be realized as a `cap_mim` overlay (holding the
ratified Area budget) or has to be drawn in-plane (forcing a budget
relaxation). Two of its three answers come straight from `klt`; the third,
"how much plate would a MiM MCC need", is arithmetic this file owns, and a
sign or term error in it would silently move the verdict.

The failure mode worth guarding is specific: dropping the perimeter term
would make every required-area figure *smaller*, i.e. bias the harness
toward reporting "feasible". So the tests below check the two-term law
against the area-only approximation explicitly, rather than just checking
that the function returns a plausible number.

The second failure mode, added with issue #751, is a record whose prose
contradicts its own payload: `render_record()` used to narrate one `klt`
pin's answers (a 0.2.0 deck with no MiM rules, plates that never reach a
net) as unconditional fact, and read "was this layer drawn?" off the composed
cell instead of the probe. The `TestRenderRecord*` classes below feed it the
payload shapes a pin bump can produce and check every narrative claim is
derived from the numbers next to it.

The third, added with issue #777, is the same contradiction one level up:
the connectivity flag behind question 2 was `any(...)` over the two labelled
nets, so a one-net probe read FEASIBLE -- summary row "yes", `## Consequence`
"plates can be wired" -- while Section 3 correctly said one net reached. The
flag is now `all(...)`, and `TestVerdict` and `TestRenderRecordConsequence`
pin a one-net payload to the fallback branch on every section at once.

`klayout` is imported lazily inside the harness's two geometry functions, so
this file runs on a plain interpreter with no layout venv and no PDK — same
convention as `test_met2_drc.py`'s import guard, reached differently.

    python3 -m unittest discover --start-directory layout/tests
"""

from __future__ import annotations

import inspect
import json
import sys
import unittest
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "layout" / "bin"))

import measure_mim_overlay_feasibility as mim  # noqa: E402

#: The committed record's `drc_coverage` block
#: (`layout/bandgap-core/mim-overlay-feasibility/20260806-094830-90ef982/`),
#: produced under the 0.2.0-era deck: no rule for `70/20`/`89/44`.
DRC_020: dict[str, Any] = {
    "status": "clean",
    "violation_count": 0,
    "deck_layers": [
        "65/20", "66/20", "66/44", "67/20", "67/44", "68/20", "68/44",
        "69/20",
    ],
    "layers_in_stream_without_rules": ["69/5", "70/20", "89/44"],
    "mim_layers_without_rules": [
        {"layer": "70/20", "role": "met3.drawing (cap_mim bottom plate)"},
        {"layer": "89/44", "role": "capm.drawing (cap_mim top plate)"},
    ],
}

#: `coverage.deck_layers` under the pinned `klayout-tools==0.8.0`, transcribed
#: from `layout/bandgap-core/reports/20261124-181030-d436ab4c/drc.json`: all
#: four MiM stack layers carry a curated rule, so on the probe's stream only
#: the met2 pin layer is left without one.
DECK_080_LAYERS = [
    "18/20", "19/44", "61/20", "64/13", "64/18", "64/20", "65/20", "65/44",
    "66/20", "66/44", "67/20", "67/44", "68/20", "68/44", "69/20", "69/44",
    "70/20", "70/44", "71/20", "71/44", "72/20", "74/21", "74/22", "75/20",
    "76/20", "76/44", "78/44", "79/20", "80/20", "81/125", "82/64", "86/20",
    "89/44", "92/44", "93/44", "94/20", "95/20", "97/44", "124/20", "125/20",
    "125/44",
]
DRC_080: dict[str, Any] = {
    "status": "clean",
    "violation_count": 0,
    "deck_layers": DECK_080_LAYERS,
    "layers_in_stream_without_rules": ["69/5"],
    "mim_layers_without_rules": [],
}

NO_RULE = "**no** (in stream, no rule)"
OWN_CHECKER = "own rule checker"


def _payload(
    drc: dict[str, Any] | None = None,
    connectivity: dict[str, Any] | None = None,
    overlay: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """A `feasibility.json` payload in the committed record's shape, with the
    named sections shallow-merged over it. The verdict is recomputed through
    `verdict()` every time, so these tests drive the same branch selector a
    real run does."""
    base_overlay: dict[str, Any] = {
        "gds": (
            "layout/bandgap-core/reports/20260806-094830-90ef982/"
            "bandgap_core_routed.gds"
        ),
        "top_cell": "bandgap_core_routed",
        "bbox_um": {"x0": 0, "y0": 0, "x1": 214.0, "y1": 214.845},
        "footprint_um2": 45967.692,
        "mim_stack_layers": [
            {"layer": label, "role": role, "drawn_area_um2": 0.0}
            for label, _, role in mim.MIM_STACK_LAYERS
        ],
        "occupied_um2": 0.0,
        "available_overlay_um2": 45967.692,
    }
    base_connectivity: dict[str, Any] = {
        "gds": (
            "layout/bandgap-core/mim-overlay-feasibility/"
            "20260806-094830-90ef982/mim_connectivity_probe.gds"
        ),
        "device_counts": {"sky130_fd_pr__model__cap_mim": 1},
        "cap_devices_recognised": 1,
        "labelled_nets_drawn": ["PLATE_LO", "PLATE_HI"],
        "cap_terminals_reach_a_labelled_net": False,
        "extracted_netlist": (
            "* extracted by klt extract --deck sky130\n\n"
            "* cell mim_connectivity_probe\n.SUBCKT mim_connectivity_probe\n"
            "* device instance $1 r0 *1 10,7.5 sky130_fd_pr__model__cap_mim\n"
            "C$1 \\$3 \\$4 3.6226e-13 sky130_fd_pr__model__cap_mim\n"
            ".ENDS mim_connectivity_probe\n"
        ),
    }
    payload: dict[str, Any] = {
        "record_id": "20260806-094830-90ef982",
        "overlay_area": {**base_overlay, **(overlay or {})},
        "required_plate": mim.measure_required_area(),
        "connectivity_probe": {**base_connectivity, **(connectivity or {})},
        "drc_coverage": {**DRC_020, **(drc or {})},
    }
    payload["verdict"] = mim.verdict(
        payload["overlay_area"],
        payload["required_plate"],
        payload["connectivity_probe"],
    )
    return payload


def _section(record: str, heading: str) -> str:
    """The body of the `## <heading>` section, up to the next `## ` heading."""
    start = record.index(f"\n## {heading}") + 1
    end = record.find("\n## ", start)
    return record[start:] if end < 0 else record[start:end]


def _state(record: str, layer: str) -> str:
    """The `Curated rule?` cell of Section 4's row for `layer`."""
    rows = [
        line
        for line in _section(record, "4.").splitlines()
        if line.startswith(f"| `{layer}` |")
    ]
    if len(rows) != 1:
        raise AssertionError(
            f"expected one Section 4 row for {layer}, got {rows!r}"
        )
    return rows[0].rsplit("|", 2)[-2].strip()


class TestSquarePlateSizing(unittest.TestCase):
    """`_square_plate_side_um()` inverts the deck's own two-term
    capacitance law, `C = area_cap*A + perim_cap*P`."""

    def _capacitance_of(self, side_um: float) -> float:
        return (
            mim.AREA_CAP_F_UM2 * side_um * side_um
            + mim.PERIM_CAP_F_UM * 4.0 * side_um
        )

    def test_the_solved_side_reproduces_the_target_capacitance(self) -> None:
        for target in (1e-12, mim.CC_MCC_MIN_F, mim.CC_MCC_MAX_F, 1e-10):
            side = mim._square_plate_side_um(target)
            self.assertAlmostEqual(
                self._capacitance_of(side) / target, 1.0, places=9,
                msg=f"round-trip failed at {target} F",
            )

    def test_the_perimeter_term_is_actually_carried(self) -> None:
        """Dropping it would understate the plate a MiM needs — an error
        that biases this harness toward reporting the overlay feasible."""
        target = mim.CC_MCC_MAX_F
        two_term = mim._square_plate_side_um(target)
        area_only = (target / mim.AREA_CAP_F_UM2) ** 0.5
        self.assertLess(
            two_term, area_only,
            "a plate sized with the fringe term must be smaller than one "
            "sized on area alone; got the reverse",
        )
        self.assertGreater(area_only - two_term, 0.05)

    def test_a_larger_target_needs_a_larger_plate(self) -> None:
        self.assertLess(
            mim._square_plate_side_um(mim.CC_MCC_MIN_F),
            mim._square_plate_side_um(mim.CC_MCC_MAX_F),
        )

    def test_the_sizing_target_is_the_measured_capacitance(self) -> None:
        """`design/error_amp.sch` states MCC's capacitance is measured, not
        computed from `Cox*W*L`; `sim/error-amp-loop/` measures 21.04–21.56
        pF across 45 corners. Guarding the constants keeps a future edit
        from quietly reverting to the ~29 pF analytic figure the operator
        ruling used, which would over-size a replacement by ~35%."""
        self.assertAlmostEqual(mim.CC_MCC_MIN_F, 21.0357e-12, places=15)
        self.assertAlmostEqual(mim.CC_MCC_MAX_F, 21.5618e-12, places=15)
        self.assertLess(mim.CC_MCC_MIN_F, mim.CC_MCC_MAX_F)


class TestDeckCoefficients(unittest.TestCase):
    """The coefficients and layer table are transcribed from
    `klayout_tools.decks.sky130.EXTRACTION_DECK`; they are checked here so a
    silent drift shows up as a test failure rather than as a quietly
    different answer in a record."""

    def test_the_capacitance_coefficients_match_the_curated_deck(self) -> None:
        self.assertEqual(mim.AREA_CAP_F_UM2, 2.0e-15)
        self.assertEqual(mim.PERIM_CAP_F_UM, 1.9e-16)

    def test_both_mim_stacks_are_covered_top_and_bottom(self) -> None:
        layers = {label: layer for label, layer, _ in mim.MIM_STACK_LAYERS}
        self.assertEqual(
            layers,
            {
                "70/20": (70, 20),   # met3.drawing  -- cap_mim bottom
                "89/44": (89, 44),   # capm.drawing  -- cap_mim top
                "71/20": (71, 20),   # met4.drawing  -- cap_mim_m4 bottom
                "97/44": (97, 44),   # capm2.drawing -- cap_mim_m4 top
            },
        )

    def test_every_layer_label_matches_its_own_layer_tuple(self) -> None:
        for label, (layer, datatype), _ in mim.MIM_STACK_LAYERS:
            self.assertEqual(label, f"{layer}/{datatype}")


class TestLabelledNetsFound(unittest.TestCase):
    """`_labelled_nets_found()` is the per-net record behind
    `cap_terminals_reach_a_labelled_net`: which of the probe's two labelled
    nets appear in the extracted netlist. The flag is `all(...)` over it
    (issue #777, DR-023), so Section 3 can say which plate reached a net and
    the verdict stops passing a probe that names only one."""

    #: `PLATE_HI` is written first in the both-nets text on purpose: the
    #: record must follow the probe's draw order, not the netlist's.
    NETLISTS: dict[str, str] = {
        "neither": "*.SUBCKT p\nC$1 \\$3 \\$4 3.6e-13 cap_mim\n.ENDS p\n",
        "only PLATE_LO": (
            "*.SUBCKT p\nC$1 PLATE_LO \\$4 3.6e-13 cap_mim\n.ENDS p\n"
        ),
        "only PLATE_HI": (
            "*.SUBCKT p\nC$1 \\$3 PLATE_HI 3.6e-13 cap_mim\n.ENDS p\n"
        ),
        "both": "*.SUBCKT p\nC$1 PLATE_HI PLATE_LO 3.6e-13 cap_mim\n.ENDS p\n",
    }

    def test_each_payload_shape_records_its_own_nets(self) -> None:
        expected = {
            "neither": [],
            "only PLATE_LO": ["PLATE_LO"],
            "only PLATE_HI": ["PLATE_HI"],
            "both": ["PLATE_LO", "PLATE_HI"],
        }
        for name, netlist in self.NETLISTS.items():
            with self.subTest(netlist=name):
                self.assertEqual(
                    mim._labelled_nets_found(netlist), expected[name]
                )

    def test_the_record_is_in_draw_order_not_netlist_order(self) -> None:
        netlist = self.NETLISTS["both"]
        self.assertLess(netlist.index("PLATE_HI"), netlist.index("PLATE_LO"))
        self.assertEqual(
            mim._labelled_nets_found(netlist), ["PLATE_LO", "PLATE_HI"]
        )

    def test_the_flag_is_all_over_the_nets(self) -> None:
        """`verdict()` scores question 2 off this record, and a cap with one
        plate on a net is no more wireable than one with none: the flag is
        true only when both labelled nets appear (issue #777, DR-023)."""
        expected = {
            "neither": False,
            "only PLATE_LO": False,
            "only PLATE_HI": False,
            "both": True,
        }
        for name, netlist in self.NETLISTS.items():
            with self.subTest(netlist=name):
                found = mim._labelled_nets_found(netlist)
                self.assertEqual(
                    mim._both_plates_on_labelled_nets(found), expected[name]
                )
                self.assertEqual(
                    mim._both_plates_on_labelled_nets(found),
                    all(
                        label in netlist
                        for label in ("PLATE_LO", "PLATE_HI")
                    ),
                )
        self.assertFalse(mim._both_plates_on_labelled_nets(["PLATE_LO"]))

    def test_the_committed_records_verdict_is_unchanged(self) -> None:
        """The committed record predates the per-net key. Re-deriving its
        flag from its own netlist under the `all(...)` meaning, and its
        verdict from its own inputs, must give exactly what it was recorded
        with: the probe found no net, so tightening the flag from `any(...)`
        moves no committed verdict (issue #777)."""
        recorded = json.loads(
            (
                REPO_ROOT
                / "layout/bandgap-core/mim-overlay-feasibility"
                / "20260806-094830-90ef982/feasibility.json"
            ).read_text()
        )
        connectivity = recorded["connectivity_probe"]
        self.assertNotIn("labelled_nets_found", connectivity)
        found = mim._labelled_nets_found(connectivity["extracted_netlist"])
        self.assertEqual(found, [])
        self.assertEqual(
            mim._both_plates_on_labelled_nets(found),
            connectivity["cap_terminals_reach_a_labelled_net"],
        )
        self.assertFalse(recorded["verdict"]["mim_terminals_connectable"])
        self.assertEqual(
            mim.verdict(
                recorded["overlay_area"],
                recorded["required_plate"],
                connectivity,
            ),
            recorded["verdict"],
        )


class TestVerdict(unittest.TestCase):
    """`verdict()` is the branch selector between the operator ruling's two
    paths, so both of its inputs have to be able to veto on their own -- and
    the connectivity input is scored off the per-net record, `all(...)` over
    both labelled nets (issue #777), not off the flag alone."""

    @staticmethod
    def _connectivity(found: list[str], flag: bool) -> dict[str, Any]:
        return {
            "cap_terminals_reach_a_labelled_net": flag,
            "labelled_nets_found": found,
        }

    @classmethod
    def _verdict(cls, available: float, needed: float, connectable: bool):
        return mim.verdict(
            {"available_overlay_um2": available},
            {"variants": [{"plate_area_um2": needed}]},
            cls._connectivity(
                list(mim.PROBE_LABELLED_NETS) if connectable else [],
                connectable,
            ),
        )

    def _one_net_verdict(self, found: list[str], flag: bool) -> dict[str, Any]:
        return mim.verdict(
            {"available_overlay_um2": 45968.0},
            {"variants": [{"plate_area_um2": 10742.0}]},
            self._connectivity(found, flag),
        )

    def test_feasible_needs_both_area_and_connectivity(self) -> None:
        v = self._verdict(45968.0, 10742.0, True)
        self.assertTrue(v["mim_terminals_connectable"])
        self.assertTrue(v["feasible"])

    def test_one_net_is_not_connectable_whichever_plate_it_is(self) -> None:
        """A `cap_mim` with one plate on a named net is still a floating
        device as far as MCC is concerned. The flag a #779-era harness wrote
        off that one net was `any(...)`, so it is set; it must not carry the
        probe to FEASIBLE, and the clear flag the probe writes now agrees."""
        for found in (["PLATE_LO"], ["PLATE_HI"]):
            for flag in (True, False):
                with self.subTest(found=found, flag=flag):
                    v = self._one_net_verdict(found, flag)
                    self.assertTrue(v["overlay_area_sufficient"])
                    self.assertFalse(v["mim_terminals_connectable"])
                    self.assertFalse(v["feasible"])

    def test_a_bare_flag_cannot_establish_both_plates(self) -> None:
        """A payload that predates `labelled_nets_found` carries no evidence
        that both plates reached, so its flag alone scores no."""
        for flag in (True, False):
            with self.subTest(flag=flag):
                v = mim.verdict(
                    {"available_overlay_um2": 45968.0},
                    {"variants": [{"plate_area_um2": 10742.0}]},
                    {"cap_terminals_reach_a_labelled_net": flag},
                )
                self.assertFalse(v["mim_terminals_connectable"])
                self.assertFalse(v["feasible"])

    def test_zero_nets_stay_infeasible_whatever_the_flag_says(self) -> None:
        for flag in (True, False):
            with self.subTest(flag=flag):
                v = self._one_net_verdict([], flag)
                self.assertFalse(v["mim_terminals_connectable"])

    def test_connectivity_alone_vetoes_it(self) -> None:
        v = self._verdict(45968.0, 10742.0, False)
        self.assertTrue(v["overlay_area_sufficient"])
        self.assertFalse(v["feasible"])

    def test_area_alone_vetoes_it(self) -> None:
        v = self._verdict(5000.0, 10742.0, True)
        self.assertTrue(v["mim_terminals_connectable"])
        self.assertFalse(v["feasible"])

    def test_the_worst_case_variant_sets_the_requirement(self) -> None:
        """Sizing to the smallest corner would under-build the replacement,
        so the requirement is the max across variants, not the first."""
        v = mim.verdict(
            {"available_overlay_um2": 11000.0},
            {"variants": [
                {"plate_area_um2": 10479.0},
                {"plate_area_um2": 10742.0},
            ]},
            {"cap_terminals_reach_a_labelled_net": True},
        )
        self.assertEqual(v["required_plate_area_um2"], 10742.0)

    def test_an_exactly_sufficient_area_counts_as_sufficient(self) -> None:
        self.assertTrue(
            self._verdict(10742.0, 10742.0, True)["overlay_area_sufficient"]
        )


class TestRenderRecordDrcCoverage(unittest.TestCase):
    """Question 3's table and paragraph must describe what `klt drc` said
    about the *probe* GDS. The old lookup asked the composed cell whether it
    drew each layer -- it draws none of them -- so the two layers the probe
    did draw read as 'not drawn in the probe', and the paragraph called every
    result a clean verdict over rule-less layers."""

    def test_the_020_baseline_keeps_its_story(self) -> None:
        record = mim.render_record(_payload())
        self.assertEqual(_state(record, "70/20"), NO_RULE)
        self.assertEqual(_state(record, "89/44"), NO_RULE)
        section = _section(record, "4.")
        self.assertIn(
            "`status=clean`, `violations=0` -- a clean verdict that says "
            "nothing about the MiM geometry on `70/20`, `89/44`, because the "
            "curated deck has no rule for those layers.",
            section,
        )
        self.assertIn(OWN_CHECKER, section)
        self.assertIn(
            "| Is drawn MiM geometry DRC-checked? | **no** -- 2 of 4 MiM "
            "stack layers carry no curated rule",
            record,
        )

    def test_a_deck_covering_the_probed_layers_reads_yes(self) -> None:
        """The `klayout-tools==0.8.0` shape: the layers the probe drew carry
        rules, so they must read `yes`, never 'not drawn in the probe'."""
        record = mim.render_record(_payload(drc=DRC_080))
        for layer in ("70/20", "89/44"):
            with self.subTest(layer=layer):
                self.assertEqual(_state(record, layer), "yes")
        section = _section(record, "4.")
        self.assertNotIn("no rule for those layers", section)
        self.assertNotIn(OWN_CHECKER, section)
        self.assertIn(
            "every MiM layer drawn in the probe carries a curated rule",
            section,
        )
        self.assertIn(
            "| Is drawn MiM geometry DRC-checked? | **yes** -- 0 of 4 MiM "
            "stack layers carry no curated rule",
            record,
        )

    def test_unprobed_layers_say_so_and_carry_the_decks_verdict(self) -> None:
        """`71/20`/`97/44` are never drawn by the probe; `deck_layers` is the
        only thing the payload knows about them, and it is now read."""
        record = mim.render_record(_payload(drc=DRC_080))
        for layer in ("71/20", "97/44"):
            with self.subTest(layer=layer):
                self.assertEqual(
                    _state(record, layer),
                    "not drawn in the probe (deck rule: yes)",
                )
        record = mim.render_record(_payload())
        self.assertEqual(
            _state(record, "71/20"), "not drawn in the probe (deck rule: no)"
        )

    def test_a_missing_deck_layers_list_leaves_the_rows_bare(self) -> None:
        record = mim.render_record(_payload(drc={"deck_layers": []}))
        self.assertEqual(_state(record, "71/20"), "not drawn in the probe")
        self.assertEqual(_state(record, "70/20"), NO_RULE)

    def test_violations_are_not_described_as_a_clean_verdict(self) -> None:
        drc = {**DRC_080, "status": "violations", "violation_count": 3}
        section = _section(mim.render_record(_payload(drc=drc)), "4.")
        self.assertIn("`status=violations`, `violations=3`", section)
        self.assertNotIn("clean verdict that", section)
        self.assertIn("this is not a clean verdict", section)

    def test_violations_with_uncovered_layers_keep_both_facts(self) -> None:
        drc = {**DRC_020, "status": "violations", "violation_count": 2}
        section = _section(mim.render_record(_payload(drc=drc)), "4.")
        self.assertIn("this is not a clean verdict", section)
        self.assertIn(OWN_CHECKER, section)
        self.assertNotIn("clean verdict that", section)

    def test_no_status_but_clean_is_called_clean(self) -> None:
        for status in ("clean_partial", "not_checked"):
            with self.subTest(status=status):
                drc = {**DRC_080, "status": status}
                section = _section(mim.render_record(_payload(drc=drc)), "4.")
                self.assertIn(f"`status={status}`", section)
                self.assertNotIn(
                    "clean verdict",
                    section.replace("not an unconditional clean verdict", ""),
                )

    def test_the_summary_row_carries_the_probe_status(self) -> None:
        drc = {**DRC_080, "status": "violations", "violation_count": 3}
        record = mim.render_record(_payload(drc=drc))
        self.assertIn(
            "| Is drawn MiM geometry DRC-checked? | **yes** -- 0 of 4 MiM "
            "stack layers carry no curated rule (probe `klt drc`: "
            "`status=violations`, `violations=3`) |",
            record,
        )


class TestRenderRecordAreaProse(unittest.TestCase):
    """Sections 1 and 2 narrated facts about one cell (nothing on the MiM
    stack; room for even the analytic plate) as if they held for every GDS."""

    def test_the_whole_footprint_clause_needs_an_empty_mim_stack(self) -> None:
        record = mim.render_record(_payload())
        self.assertIn(
            "The cell draws on none of the MiM-stack layers above, so the "
            "whole footprint is available to an overlay in principle.",
            _section(record, "1."),
        )
        drawn = [
            {**entry, "drawn_area_um2": 1200.0}
            if entry["layer"] == "70/20" else entry
            for entry in _payload()["overlay_area"]["mim_stack_layers"]
        ]
        section = _section(
            mim.render_record(_payload(overlay={
                "mim_stack_layers": drawn,
                "occupied_um2": 1200.0,
                "available_overlay_um2": 44767.692,
            })),
            "1.",
        )
        self.assertNotIn("whole footprint is available", section)
        self.assertIn("already draws is excluded from that figure", section)

    def test_the_both_fit_clause_needs_room_for_both_plates(self) -> None:
        section = _section(mim.render_record(_payload()), "2.")
        self.assertIn(
            "Either way the answer to question 1 is the same (both fit), "
            "which is why this correction changes nothing about the verdict",
            section,
        )

    def test_room_for_the_measured_plate_only_says_so(self) -> None:
        """12,000 um^2 clears the ~21.5 pF measured plate but not the ~29 pF
        analytic one, so the correction *is* what lets question 1 say yes."""
        payload = _payload(overlay={"available_overlay_um2": 12000.0})
        self.assertTrue(payload["verdict"]["overlay_area_sufficient"])
        section = _section(mim.render_record(payload), "2.")
        self.assertNotIn("(both fit)", section)
        self.assertNotIn("changes nothing about the verdict", section)
        self.assertIn("clears the measured target", section)
        self.assertIn("but not the analytic one", section)

    def test_room_for_neither_plate_says_so(self) -> None:
        payload = _payload(overlay={"available_overlay_um2": 5000.0})
        self.assertFalse(payload["verdict"]["overlay_area_sufficient"])
        section = _section(mim.render_record(payload), "2.")
        self.assertNotIn("(both fit)", section)
        self.assertIn("clears neither target", section)

    def test_the_analytic_figure_is_the_matching_plan_one(self) -> None:
        self.assertAlmostEqual(mim.ANALYTIC_CC_MCC_F, 29e-12, places=20)
        self.assertGreater(
            mim._square_plate_side_um(mim.ANALYTIC_CC_MCC_F) ** 2,
            mim._square_plate_side_um(mim.CC_MCC_MAX_F) ** 2,
        )


class TestRenderRecordConnectivityProse(unittest.TestCase):
    """Section 3 asserted recognition and narrated the 0.2.0 deck's metal
    list as present-tense fact, whatever the probe's own numbers said."""

    UNRECOGNISED = {"cap_devices_recognised": 0, "device_counts": {}}

    def test_a_recognised_cap_keeps_recognition_is_not_the_gap(self) -> None:
        self.assertIn(
            "-- so recognition is not the gap.",
            _section(mim.render_record(_payload()), "3."),
        )

    def test_zero_recognised_devices_make_recognition_the_gap(self) -> None:
        payload = _payload(connectivity=self.UNRECOGNISED)
        section = _section(mim.render_record(payload), "3.")
        self.assertNotIn("recognition is not the gap", section)
        self.assertIn("recognition is the first gap", section)

    def test_an_unconnected_cap_does_not_assert_the_metal_list(self) -> None:
        """The probe draws `met3` straight over `met2` with no `via2` cut, so
        its negative result cannot say which levels `EXTRACTION_DECK.metals`
        lists -- only that neither labelled net reached a terminal."""
        section = _section(mim.render_record(_payload()), "3.")
        self.assertIn(
            "Neither `PLATE_LO` nor `PLATE_HI` appears on the extracted "
            "capacitor's terminals",
            section,
        )
        self.assertNotIn(
            "`EXTRACTION_DECK.metals` is `(li1, met1, met2)`", section
        )
        self.assertNotIn("not a probe artifact", section)
        self.assertNotIn("unreachable by construction", section)
        self.assertIn("no `via2` (`69/44`) cut", section)

    def test_an_unrecognised_probe_has_no_terminals(self) -> None:
        payload = _payload(connectivity={
            **self.UNRECOGNISED,
            "extracted_netlist": (
                "* extracted by klt extract --deck sky130\n"
                ".SUBCKT mim_connectivity_probe\n"
                ".ENDS mim_connectivity_probe\n"
            ),
        })
        section = _section(mim.render_record(payload), "3.")
        self.assertNotIn("anonymous, isolated nodes", section)
        self.assertIn("no terminal to carry", section)

    CONNECTED = {"cap_terminals_reach_a_labelled_net": True}

    def test_both_nets_found_keeps_the_both_plates_sentence(self) -> None:
        payload = _payload(connectivity={
            **self.CONNECTED,
            "labelled_nets_found": ["PLATE_LO", "PLATE_HI"],
        })
        section = _section(mim.render_record(payload), "3.")
        self.assertIn(
            "Both plates carry the labelled nets, so a MiM MCC could be "
            "wired to `VDD`/`GDRV` and the overlay branch is open.",
            section,
        )
        self.assertNotIn("Only `", section)

    def test_one_net_found_names_it_and_never_says_both(self) -> None:
        """A pin bump that lands `met3` connectivity without the top-plate
        cut gives a netlist with one labelled net. Section 3 may not turn
        one plate into "Both plates" -- and since issue #777 it must not
        fall into "Neither plate" once the `all(...)` flag clears: the
        per-net record, not the flag, routes the sentence, whichever value
        a harness wrote the flag with."""
        for found, missing in (
            ("PLATE_LO", "PLATE_HI"),
            ("PLATE_HI", "PLATE_LO"),
        ):
            for flag in (True, False):
                with self.subTest(found=found, flag=flag):
                    payload = _payload(connectivity={
                        "cap_terminals_reach_a_labelled_net": flag,
                        "labelled_nets_found": [found],
                    })
                    self.assertFalse(
                        payload["verdict"]["mim_terminals_connectable"]
                    )
                    section = _section(mim.render_record(payload), "3.")
                    self.assertIn(
                        f"**Only `{found}` of the two labelled nets reaches "
                        f"the extracted netlist; `{missing}` does not.**",
                        section,
                    )
                    self.assertIn("question 2 reads **no**", section)
                    self.assertIn("is `all(...)` over the two nets", section)
                    self.assertNotIn("`any(...)`", section)
                    self.assertNotIn("Both plates", section)
                    self.assertNotIn("overlay branch is open", section)
                    self.assertNotIn("Neither plate", section)

    def test_no_per_net_record_cannot_say_both(self) -> None:
        """A payload written before the per-net key existed, or one whose
        record disagrees with its flag, supports "a labelled net" only."""
        for extra in ({}, {"labelled_nets_found": []}):
            with self.subTest(extra=extra):
                payload = _payload(connectivity={**self.CONNECTED, **extra})
                section = _section(mim.render_record(payload), "3.")
                self.assertIn(
                    "does not establish that the two plates both carry a "
                    "labelled net",
                    section,
                )
                self.assertNotIn("Both plates", section)
                self.assertNotIn("Only `", section)
                self.assertNotIn("Neither plate", section)


class TestRenderRecordConsequence(unittest.TestCase):
    """Section 5 and `## Consequence` assumed the verdict is always
    INFEASIBLE, and numbered the questions wrong while doing so. A
    "connectable" payload names both labelled nets: since issue #777 the
    verdict is scored off the per-net record, so a bare flag no longer
    reaches the FEASIBLE branch."""

    CONNECTABLE = {
        "cap_terminals_reach_a_labelled_net": True,
        "labelled_nets_found": ["PLATE_LO", "PLATE_HI"],
    }

    def test_a_feasible_verdict_is_not_told_it_changes_nothing(self) -> None:
        payload = _payload(connectivity=self.CONNECTABLE)
        self.assertTrue(payload["verdict"]["mim_terminals_connectable"])
        self.assertTrue(payload["verdict"]["feasible"])
        record = mim.render_record(payload)
        self.assertIn("**Verdict: MiM overlay is FEASIBLE.**", record)
        self.assertNotIn("It would not flip the conclusion.", record)
        section = _section(record, "5.")
        self.assertIn("scores area and extraction connectivity only", section)
        self.assertIn(
            "**A `cap_mim` in the layout does not match a `pfet` in the "
            "reference**",
            section,
        )
        consequence = _section(record, "Consequence")
        self.assertIn("**overlay** branch is open", consequence)
        self.assertIn("Section 5's schematic-side gate", consequence)
        self.assertNotIn("**fallback**", consequence)
        # DRC_020 leaves question 3 at **no**: prose must not claim every
        # measured question answered yes.
        self.assertIn("| Is drawn MiM geometry DRC-checked? | **no**", record)
        self.assertNotIn("Every question this harness measures", consequence)
        self.assertIn("question 3 does not", consequence)

    def test_a_clean_drc_does_not_add_the_question_3_caveat(self) -> None:
        drc = {
            "status": "clean",
            "violation_count": 0,
            "mim_layers_without_rules": [],
        }
        record = mim.render_record(
            _payload(connectivity=self.CONNECTABLE, drc=drc)
        )
        consequence = _section(record, "Consequence")
        self.assertNotIn("question 3 does not", consequence)
        self.assertIn("Both feasibility gates", consequence)

    def test_violations_status_also_gets_the_question_3_caveat(self) -> None:
        drc = {
            "status": "violations",
            "violation_count": 2,
            "mim_layers_without_rules": [],
        }
        record = mim.render_record(
            _payload(connectivity=self.CONNECTABLE, drc=drc)
        )
        self.assertIn(
            "question 3 does not", _section(record, "Consequence")
        )

    def test_the_infeasible_consequence_names_what_failed(self) -> None:
        record = mim.render_record(_payload())
        self.assertIn(
            "It would not flip the conclusion.", _section(record, "5.")
        )
        consequence = _section(record, "Consequence")
        self.assertIn("The ruling's **fallback** branch applies.", consequence)
        self.assertIn(
            "The area is there (question 1); the connectivity is not "
            "(question 2)",
            consequence,
        )
        self.assertIn(
            "the schematic-side gate (Section 5) stands", consequence
        )
        self.assertNotIn("(question 3)", consequence)
        self.assertNotIn("(question 5)", consequence)

    def test_an_area_only_veto_does_not_say_the_area_is_there(self) -> None:
        payload = _payload(
            overlay={"available_overlay_um2": 5000.0},
            connectivity=self.CONNECTABLE,
        )
        self.assertFalse(payload["verdict"]["overlay_area_sufficient"])
        self.assertTrue(payload["verdict"]["mim_terminals_connectable"])
        consequence = _section(mim.render_record(payload), "Consequence")
        self.assertNotIn("The area is there", consequence)
        self.assertIn(
            "The area is not there (question 1); the connectivity is "
            "(question 2)",
            consequence,
        )
        self.assertIn("The ruling's **fallback** branch applies.", consequence)
        self.assertNotIn(
            "even when upstream finishes closing that", consequence
        )

    def test_a_one_net_probe_takes_the_fallback_on_every_section(self) -> None:
        """Issue #777: Section 3 said one net reached while the summary row
        and `## Consequence` followed the `any(...)` flag into "plates can
        be wired". All three now read off the per-net record: the row says
        no, the Consequence takes the fallback branch and names the net
        that did not reach, and nothing in the record claims both plates --
        whichever value a harness wrote the flag with."""
        row = (
            "| Can a drawn MiM cap's plates reach a named net? | **no** -- "
            "see the connectivity probe below |"
        )
        for found, missing in (
            ("PLATE_LO", "PLATE_HI"),
            ("PLATE_HI", "PLATE_LO"),
        ):
            for flag in (True, False):
                with self.subTest(found=found, flag=flag):
                    payload = _payload(connectivity={
                        "cap_terminals_reach_a_labelled_net": flag,
                        "labelled_nets_found": [found],
                    })
                    self.assertFalse(payload["verdict"]["feasible"])
                    record = mim.render_record(payload)
                    self.assertIn(
                        "**Verdict: MiM overlay is INFEASIBLE.**", record
                    )
                    self.assertIn(row, record)
                    self.assertIn(
                        f"Only `{found}` of the two labelled nets",
                        _section(record, "3."),
                    )
                    consequence = _section(record, "Consequence")
                    self.assertIn(
                        "The ruling's **fallback** branch applies.",
                        consequence,
                    )
                    self.assertIn(
                        "the connectivity is not (question 2)", consequence
                    )
                    self.assertIn(
                        f"only `{found}` of the two labelled nets reaches "
                        f"the extracted netlist and `{missing}` does not",
                        consequence,
                    )
                    self.assertIn(
                        "even when upstream finishes closing that",
                        consequence,
                    )
                    for text in (
                        "overlay branch is open",
                        "plates can be wired",
                        "Both plates",
                        "Neither plate",
                    ):
                        self.assertNotIn(text, record)

    def test_area_short_and_one_net_names_both_gaps(self) -> None:
        """The edge the issue's test plan names: with the area short as
        well, the fallback consequence reports both failed gates and still
        names the plate that did not reach."""
        payload = _payload(
            overlay={"available_overlay_um2": 5000.0},
            connectivity={
                "cap_terminals_reach_a_labelled_net": True,
                "labelled_nets_found": ["PLATE_LO"],
            },
        )
        consequence = _section(mim.render_record(payload), "Consequence")
        self.assertIn(
            "The area is not there (question 1); the connectivity is not "
            "(question 2)",
            consequence,
        )
        self.assertIn("`PLATE_HI` does not", consequence)

    def test_a_zero_net_record_renders_like_the_committed_shape(self) -> None:
        """A zero-net payload's verdict and record are unchanged: the
        per-net record the probe writes now (`[]`) renders byte-identically
        to the committed record's shape, which predates the key."""
        legacy = mim.render_record(_payload())
        modern = mim.render_record(
            _payload(connectivity={"labelled_nets_found": []})
        )
        self.assertEqual(modern, legacy)
        self.assertIn("Neither plate", _section(legacy, "3."))
        self.assertNotIn("Only `", legacy)


class TestProbePlumbing(unittest.TestCase):
    """`probe_connectivity()` needs `klayout`, so what can be checked offline
    is the contract the rest of the script relies on."""

    def test_the_probed_layers_are_the_two_the_probe_draws(self) -> None:
        self.assertEqual(mim.PROBED_MIM_LAYERS, frozenset({"70/20", "89/44"}))
        self.assertLessEqual(
            mim.PROBED_MIM_LAYERS,
            {label for label, _, _ in mim.MIM_STACK_LAYERS},
        )

    def test_no_machine_local_path_is_plumbed_through_the_record(self) -> None:
        """`gds_abs` serialised an absolute worktree path into
        `feasibility.json` solely so `main()` could find a file whose
        location it already knew."""
        self.assertNotIn("gds_abs", inspect.getsource(mim))

    def test_the_probe_file_name_is_shared_by_writer_and_reader(self) -> None:
        self.assertEqual(mim.PROBE_GDS_NAME, "mim_connectivity_probe.gds")
        self.assertIn(
            "work_dir / PROBE_GDS_NAME",
            inspect.getsource(mim.probe_connectivity),
        )
        self.assertIn("out_dir / PROBE_GDS_NAME", inspect.getsource(mim.main))

    def test_the_recorded_nets_are_the_two_the_probe_draws(self) -> None:
        self.assertEqual(mim.PROBE_LABELLED_NETS, ("PLATE_LO", "PLATE_HI"))
        source = inspect.getsource(mim.probe_connectivity)
        for label in mim.PROBE_LABELLED_NETS:
            with self.subTest(label=label):
                self.assertIn(f'kdb.DText("{label}"', source)
        self.assertIn(
            '"labelled_nets_drawn": list(PROBE_LABELLED_NETS)', source
        )

    def test_the_probe_records_which_nets_were_found(self) -> None:
        source = inspect.getsource(mim.probe_connectivity)
        self.assertIn("nets_found = _labelled_nets_found(netlist)", source)
        self.assertIn(
            "terminals_named = _both_plates_on_labelled_nets(nets_found)",
            source,
        )
        self.assertIn('"labelled_nets_found": nets_found', source)


if __name__ == "__main__":
    unittest.main()
