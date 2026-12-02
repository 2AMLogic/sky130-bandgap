#!/usr/bin/env python3
"""Offline unit coverage for `layout/bin/hv_legality.py` (issues #620, #860).

Exercises the pure thick-oxide legality, HV source-deck DRC scoring, and
merged-n-well supply/tie ERC classification helpers extracted out of
`routed_gates.py` into `hv_legality.py`:

* `hv_legality.mos_hvi_blocks()` -- every MOS block in `bandgap_blocks.BLOCKS`
  declares the 5 V thick-oxide flavour;
* `hv_legality.score_hv_rule_counts()` -- splits one source-deck DRC run's
  per-category counts into the gated HV rule prefixes vs reported non-HV
  findings;
* `hv_legality.classify_well_boxes()` -- assigns each merged 64/20 n-well
  box to the tie net (`VDD`/`VSS`) owning its block, raising on unmatched
  or ambiguous boxes.

Subprocess/wrapper coverage for `build_hv_fixup_overlay()` and
`run_supply_erc()` lives alongside `layout_common.klt_draw_overlay()` and
`layout_common.run_venv_script()` in `layout/tests/test_klt_shared_wrappers.py`.

Standard library only (`unittest`), matching every other test under
`layout/tests/`. Run directly, or via:

    npm run test:unit
    python3 -m unittest discover --start-directory layout/tests
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "layout" / "bin"))

from bandgap_blocks import BLOCKS  # noqa: E402  -- resolved from layout/bin, above
import hv_legality  # noqa: E402


class TestMosHviBlocks(unittest.TestCase):
    """`mos_hvi_blocks()` selects every thick-oxide MOS block from the
    floorplan specification (`bandgap_blocks.BLOCKS`)."""

    def test_every_hvi_block_declares_the_flavour(self) -> None:
        """Every MOS block (core, amplifier including the PMOS compensation
        capacitor, startup injector, both polarities) draws the thick-oxide
        flavour; a block added without it is a 1.8 V device in a 5 V
        schematic."""
        hvi = hv_legality.mos_hvi_blocks(BLOCKS)
        self.assertEqual(
            {b["id"] for b in hvi},
            {
                "core_mirror", "amp_input_pair", "amp_nload", "amp_pmirr",
                "amp_nmirr", "amp_cc", "su_clamp", "su_sense", "su_ref",
                "su_inj",
            },
        )
        for block in hvi:
            with self.subTest(block=block["id"]):
                self.assertIn(block["params"]["flavor"], ("nfet", "pfet"))


# ---------------------------------------------------------------------------
# Gate 6 (issue #620): the HV rule group of the pinned PDK's own source
# deck, zero applicable violations on the composed GDS.
# ---------------------------------------------------------------------------
class TestHvRuleScoring(unittest.TestCase):
    """`score_hv_rule_counts()` splits one DRC run's per-category counts
    into the HV group (gated) and the rest (reported), so a thick-oxide
    enclosure violation fails the flow while the same run's pre-existing
    non-HV FEOL findings stay evidence, not gate rows.
    """

    def test_su_inj_shaped_counts_are_not_clean(self) -> None:
        """The isolated injector control's own marker shape: three
        `hvdifftap.22` (hvi enclosure of diffusion) plus non-HV findings.
        This is the failing-enclosure shape the flow's negative control
        must produce from the raw generator output."""
        scored = hv_legality.score_hv_rule_counts(
            {"hvdifftap.22": 3, "licon.15": 4}
        )
        self.assertFalse(scored["clean"])
        self.assertEqual(scored["hv_violation_count"], 3)
        self.assertEqual(scored["hv_violations"], {"hvdifftap.22": 3})
        self.assertEqual(scored["non_hv_violation_count"], 4)

    def test_non_hv_findings_alone_are_clean(self) -> None:
        """The composed cell's pre-existing FEOL/BEOL findings (licon,
        rpm, OFFGRID, ...) are the same findings the curated deck reports
        or the generator geometry triggers regardless of oxide flavour --
        they do not gate this check."""
        scored = hv_legality.score_hv_rule_counts(
            {"licon.1": 2676, "rpm.2": 120, "ct_OFFGRID": 240}
        )
        self.assertTrue(scored["clean"])
        self.assertEqual(scored["non_hv_violation_count"], 3036)

    def test_every_hv_prefix_is_gated(self) -> None:
        """hvi.*, hvdifftap.*, hvnwell.*/hvnwel.*, hvpoly.*, hvntm.* --
        one marker in any of them is a violation."""
        for cat in (
            "hvi.1", "hvi.2", "hvdifftap.19", "hvnwell.8", "hvnwel.9",
            "hvpoly.13", "hvntm.3",
        ):
            with self.subTest(category=cat):
                self.assertFalse(
                    hv_legality.score_hv_rule_counts({cat: 1})["clean"]
                )

    def test_empty_counts_are_clean(self) -> None:
        scored = hv_legality.score_hv_rule_counts({})
        self.assertTrue(scored["clean"])
        self.assertEqual(scored["hv_violations"], {})


class TestWellBoxClassification(unittest.TestCase):
    """`classify_well_boxes()` assigns the composed GDS's merged n-wells to
    the tie nets that own them, for the ERC specs re-derived per run. A
    well matched by neither net (or both) is an error -- a tie declaration
    that guessed would silently under-report exactly the way the ERC
    negative control exists to catch."""

    BOXES = [
        {"bbox_um": [0.0, 0.0, 10.0, 10.0]},
        {"bbox_um": [20.0, 0.0, 30.0, 10.0]},
        {"bbox_um": [40.0, 0.0, 50.0, 10.0]},
    ]

    def test_vdd_and_vss_points_split_the_wells(self) -> None:
        assigned = hv_legality.classify_well_boxes(
            self.BOXES,
            vdd_points=[(5.0, 5.0), (25.0, 5.0)],
            vss_points=[(45.0, 5.0)],
        )
        self.assertEqual(len(assigned["VDD"]), 2)
        self.assertEqual(len(assigned["VSS"]), 1)

    def test_a_well_matching_neither_net_raises(self) -> None:
        with self.assertRaises(RuntimeError):
            hv_legality.classify_well_boxes(
                self.BOXES, vdd_points=[(5.0, 5.0)], vss_points=[(25.0, 5.0)]
            )

    def test_a_well_matching_both_nets_raises(self) -> None:
        with self.assertRaises(RuntimeError):
            hv_legality.classify_well_boxes(
                self.BOXES,
                vdd_points=[(5.0, 5.0), (25.0, 5.0), (45.0, 5.0)],
                vss_points=[(5.0, 5.0), (25.0, 5.0), (45.0, 5.0)],
            )


if __name__ == "__main__":
    unittest.main()
