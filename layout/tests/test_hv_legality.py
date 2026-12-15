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
  or ambiguous boxes;
* `hv_legality.hv_drc_control_shapes()` and the `--negative-control` wiring
  of `hv_legality.run_hv_drc()` (issue #924) -- the HV DRC control is a
  drawn 0.15 um hvi enclosure, fed to the deck in place of the raw
  generator block, and a deck run that does not flag it fails the gate.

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
import tempfile
import unittest
from pathlib import Path
from unittest import mock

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
        """The isolated injector control's own marker shape: `hvdifftap.22`
        (hvi enclosure of diffusion) markers plus non-HV findings. This is
        the failing-enclosure shape the flow's negative control must
        produce (from a drawn 0.15 um shortfall since issue #924)."""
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


# ---------------------------------------------------------------------------
# The HV DRC negative control (issue #924): through klt 0.8.0 the raw
# injector block failed `hvdifftap.22` by itself (its hvi marker sat 0.15 um
# off the diffusion); 0.10.0 sizes the marker to the rule, so the control now
# draws the shortfall itself and must keep failing whatever the pin does.
# ---------------------------------------------------------------------------
#: The raw `su_inj` block's reported bbox at klt 0.10.0: its 75/20 marker is
#: the outermost shape the generator draws.
_RAW_SU_INJ_BBOX_0100 = {"x0": -0.18, "y0": -0.18, "x1": 1.52, "y1": 11.3}
#: The same block at klt 0.8.0, where the marker sat 0.15 um off the diffusion.
_RAW_SU_INJ_BBOX_0800 = {"x0": -0.15, "y0": -0.15, "x1": 1.49, "y1": 11.27}
#: `hvdifftap.22`: min. hvi enclosure of diff or tap.
_HVDIFFTAP_22_UM = 0.18


def _enclosures(hvi: list[float], diff: list[float]) -> tuple[float, ...]:
    """The hvi's enclosure of the diffusion on its west, south, east and north sides."""
    return (diff[0] - hvi[0], diff[1] - hvi[1], hvi[2] - diff[2], hvi[3] - diff[3])


class TestHvDrcControlShapes(unittest.TestCase):
    """`hv_drc_control_shapes()` is the drawn shortfall the HV deck must flag."""

    def test_hvi_is_the_raw_blocks_own_footprint(self) -> None:
        hvi, _ = hv_legality.hv_drc_control_shapes(_RAW_SU_INJ_BBOX_0100)
        self.assertEqual(hvi["layer"], hv_legality.HVI_LAYER)
        self.assertEqual(hvi["layer"], [75, 20])
        self.assertEqual(
            hvi["rect_um"],
            [_RAW_SU_INJ_BBOX_0100[k] for k in ("x0", "y0", "x1", "y1")],
        )

    def test_diffusion_is_inset_by_the_control_enclosure_on_every_side(self) -> None:
        _, diff = hv_legality.hv_drc_control_shapes(_RAW_SU_INJ_BBOX_0100)
        e = hv_legality.HV_DRC_CONTROL_ENCLOSURE_UM
        self.assertEqual(diff["layer"], hv_legality.DIFF_LAYER)
        self.assertEqual(diff["layer"], [65, 20])
        self.assertEqual(
            diff["rect_um"],
            [_RAW_SU_INJ_BBOX_0100["x0"] + e, _RAW_SU_INJ_BBOX_0100["y0"] + e,
             _RAW_SU_INJ_BBOX_0100["x1"] - e, _RAW_SU_INJ_BBOX_0100["y1"] - e],
        )

    def test_every_side_is_short_of_hvdifftap_22_at_either_pin(self) -> None:
        """The 0.8.0 generator's marker was 0.15 um off its diffusion and the
        0.10.0 one is 0.18 um off; the control must fail `hvdifftap.22`
        regardless of which pin drew the footprint it is handed."""
        for bbox in (_RAW_SU_INJ_BBOX_0800, _RAW_SU_INJ_BBOX_0100):
            with self.subTest(bbox=bbox):
                hvi, diff = hv_legality.hv_drc_control_shapes(bbox)
                for enclosure in _enclosures(hvi["rect_um"], diff["rect_um"]):
                    self.assertAlmostEqual(
                        enclosure, hv_legality.HV_DRC_CONTROL_ENCLOSURE_UM
                    )
                    self.assertGreater(enclosure, 0.0)
                    self.assertLess(enclosure, _HVDIFFTAP_22_UM)


class TestRunHvDrcControl(unittest.TestCase):
    """`run_hv_drc()` hands `klt drc --negative-control` the drawn shortfall,
    not the raw generator block, and gates on what the deck reports for it."""

    def _run(self, control_report: dict[str, object]) -> tuple[dict[str, object], object, object]:
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            (out_dir / "drc").mkdir()
            (out_dir / "drc" / "sky130A.lydrc").write_text("FEOL    = false # stock\n")
            (out_dir / "su_inj_hvi_control.gds").write_bytes(b"raw")
            (out_dir / "composed.gds").write_bytes(b"composed")
            deck_report = {
                "coverage": {"rule_categories": ["hvdifftap.22"]},
                "negative_control": control_report,
                "rule_counts": {},
                "provenance": {},
            }
            drawn: dict[str, object] = {}
            drc_calls: list[tuple[str, ...]] = []

            def fake_draw(klt, out_dir, *, cell_name, pdk, shapes, labels, note, **_):
                drawn.update(cell_name=cell_name, shapes=shapes, labels=labels, pdk=pdk)
                (out_dir / f"{cell_name}.gds").write_bytes(b"shortfall")
                return {"cell_name": cell_name}

            with (
                mock.patch.object(hv_legality, "pdk_klayout_dir", return_value=out_dir),
                mock.patch.object(
                    hv_legality, "klt_gen",
                    return_value={"bbox_um": _RAW_SU_INJ_BBOX_0100, "pdk": {"name": "sky130A"}},
                ) as gen,
                mock.patch.object(hv_legality, "klt_draw_overlay", side_effect=fake_draw),
                mock.patch.object(hv_legality, "run_klt_json", side_effect=lambda klt, *a, **k: (drc_calls.append(a), deck_report)[1]),
            ):
                verdict = hv_legality.run_hv_drc("klt", "composed.gds", out_dir, "sky130A", BLOCKS)
            return verdict, (gen, drawn, drc_calls), out_dir

    def test_the_control_fed_to_the_deck_is_the_drawn_shortfall(self) -> None:
        verdict, (gen, drawn, drc_calls), out_dir = self._run(
            {"status": "passed", "rules_found": ["hvdifftap.22"]}
        )
        su_inj = next(b for b in BLOCKS if b["id"] == "su_inj")
        self.assertEqual(
            gen.call_args.args[3],
            {"id": "su_inj_hvi_control", "generator": su_inj["generator"],
             "params": su_inj["params"]},
        )
        self.assertEqual(drawn["cell_name"], "su_inj_hvi_control_shortfall")
        self.assertEqual(
            drawn["shapes"], hv_legality.hv_drc_control_shapes(_RAW_SU_INJ_BBOX_0100)
        )
        self.assertEqual(drawn["labels"], [])
        args = drc_calls[0]
        self.assertEqual(args[args.index("--negative-control") + 1], str(out_dir / "su_inj_hvi_control_shortfall.gds"))
        self.assertEqual(args[args.index("--negative-control-categories") + 1], "hvdifftap.22")
        self.assertEqual(
            verdict["control"]["generator_output"],
            str(out_dir / "su_inj_hvi_control.gds"),
        )
        self.assertEqual(verdict["control"]["enclosure_um"], 0.15)
        self.assertTrue(verdict["control"]["passed"])
        self.assertTrue(verdict["clean"])

    def test_a_control_the_deck_does_not_flag_fails_the_gate(self) -> None:
        """The 0.10.0 failure mode: the raw block's markers are gone, the deck
        run reports no `hvdifftap.22`, and the clean verdict must not stand."""
        verdict, _, _ = self._run({"status": "failed", "rules_found": []})
        self.assertFalse(verdict["control"]["passed"])
        self.assertFalse(verdict["clean"])


if __name__ == "__main__":
    unittest.main()
