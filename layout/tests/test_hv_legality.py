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

import json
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
                "su_inj", "su_flag_in", "su_flag_inv", "su_flag_restore",
                "su_nf",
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


# ---------------------------------------------------------------------------
# The HV deck's failing control (issue #620; re-derived for issue #315).
# ---------------------------------------------------------------------------
class TestHvDrcControl(unittest.TestCase):
    """`run_hv_drc()` hands the deck the control block with its `hvi` marker
    shrunk, and records how the control was derived.

    At `klayout-tools==0.10.0` the raw injector NMOS sits exactly at
    `hvdifftap.22`'s 0.18 um limit, so the unmodified block proves nothing
    about whether the deck ran its HV group.
    """

    def _run(self, tmp: str, rules_found: list[str]) -> tuple[dict, dict]:
        out_dir = Path(tmp)
        klayout = out_dir / "klayout"
        (klayout / "drc").mkdir(parents=True)
        (klayout / "drc" / "sky130A.lydrc").write_text("FEOL    = false\n")
        calls: dict[str, object] = {}

        def klt_json(klt: str, *args: str, allow_exit: tuple[int, ...] = (0,)) -> dict:
            if args[0] == "pdk":
                return {"assets": {"klayout": str(klayout)}}
            calls["drc"] = list(args)
            return {
                "coverage": {"rule_categories": ["hvi.1", "hvdifftap.22", "li.5"]},
                "rule_counts": {"li.5": 3},
                "negative_control": {"status": "passed", "rules_found": rules_found},
                "provenance": {},
            }

        def gen(klt: str, pdk: str, out: Path, block: dict) -> dict:
            (out / f"{block['id']}.gds").write_bytes(b"raw generator output")
            return {}

        def venv(klt: str, script: str, *args: str, out_path: Path) -> dict:
            calls["venv"] = [script, *args, str(out_path)]
            Path(args[1]).write_bytes(b"derived control")
            payload = {
                "layer": [75, 20],
                "size_um": -0.05,
                "shape_count": 1,
                "cells": [{"cell": "c", "shapes": 1,
                           "bbox_before_um": [-0.18, -0.18, 1.52, 11.3],
                           "bbox_after_um": [-0.13, -0.13, 1.47, 11.25]}],
            }
            Path(out_path).write_text(json.dumps(payload))
            return payload

        gds = out_dir / "routed.gds"
        gds.write_bytes(b"composed")
        with mock.patch.object(hv_legality, "run_klt_json", klt_json), \
                mock.patch.object(hv_legality, "klt_gen", gen), \
                mock.patch.object(hv_legality, "run_venv_script", venv):
            verdict = hv_legality.run_hv_drc(
                "klt", str(gds), out_dir, "sky130A", blocks=BLOCKS
            )
        return verdict, calls

    def test_the_deck_sees_the_derived_control_not_the_raw_block(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            verdict, calls = self._run(tmp, ["hvdifftap.22"])
            out_dir = Path(tmp)
            derived = str((out_dir / "su_inj_hvi_control.derived.gds").resolve())
            self.assertEqual(
                calls["venv"],
                [
                    "hv_control_break.py",
                    str(out_dir / "su_inj_hvi_control.gds"),
                    derived,
                    "--layer", "75", "--datatype", "20",
                    "--size-um", str(hv_legality.HV_DRC_CONTROL_HVI_SHRINK_UM),
                    str(out_dir / "hv-control-derivation.json"),
                ],
            )
            drc = calls["drc"]
            self.assertIsInstance(drc, list)
            self.assertEqual(drc[drc.index("--negative-control") + 1], derived)
            self.assertEqual(drc[drc.index("--negative-control-categories") + 1], "hvdifftap.22")
            self.assertEqual(
                json.loads((out_dir / "hv-drc.json").read_text()), verdict
            )
        self.assertTrue(verdict["control"]["passed"], verdict)
        self.assertTrue(verdict["clean"], verdict)
        derivation = verdict["control"]["derivation"]
        self.assertEqual(derivation["script"], "layout/bin/hv_control_break.py")
        self.assertEqual(derivation["layer"], hv_legality.HVI_LAYER)
        self.assertEqual(derivation["size_um"], -0.05)
        self.assertEqual(derivation["shape_count"], 1)

    def test_a_control_without_the_enclosure_marker_fails_the_verdict(self) -> None:
        """Shrinking the marker is what makes the control able to fail; a
        run that still reports no `hvdifftap.22` is not trusted, however
        clean the composed GDS looks."""
        with tempfile.TemporaryDirectory() as tmp:
            verdict, _ = self._run(tmp, ["licon.15"])
        self.assertEqual(verdict["hv_violation_count"], 0)
        self.assertFalse(verdict["control"]["passed"])
        self.assertFalse(verdict["clean"])

    def test_the_control_shrinks_the_marker(self) -> None:
        """The derivation must take enclosure *away*: a positive size would
        make the raw block more legal and the control could never fail."""
        self.assertLess(hv_legality.HV_DRC_CONTROL_HVI_SHRINK_UM, 0.0)
        self.assertEqual(hv_legality.HVI_LAYER, [75, 20])


class TestHvControlBreakScript(unittest.TestCase):
    """`layout/bin/hv_control_break.py` on a real GDS, under the only
    interpreter that has `klayout.db` (skipped elsewhere)."""

    def _script(self):
        try:
            import importlib.util
            spec = importlib.util.spec_from_file_location(
                "hv_control_break", REPO_ROOT / "layout" / "bin" / "hv_control_break.py"
            )
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)  # type: ignore[union-attr]
            return module
        except ImportError:
            self.skipTest("klayout.db is only importable in the layout venv")

    def test_sizes_every_shape_on_the_layer_and_reports_it(self) -> None:
        module = self._script()
        db = module.db
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "in.gds"
            dst = Path(tmp) / "out.gds"
            report = Path(tmp) / "report.json"
            layout = db.Layout()
            layout.dbu = 0.001
            top = layout.create_cell("top")
            core = layout.create_cell("core")
            top.insert(db.CellInstArray(core.cell_index(), db.Trans()))
            tap = layout.layer(65, 20)
            hvi = layout.layer(75, 20)
            core.shapes(tap).insert(db.Box(0, 0, 1340, 10000))
            # the pinned generator's raw marker: exactly `hvdifftap.22`'s 0.18 um
            core.shapes(hvi).insert(db.Box(-180, -180, 1520, 11300))
            core.shapes(hvi).insert(db.Text("note", db.Trans()))
            layout.write(str(src))

            self.assertEqual(
                module.main([str(src), str(dst), "--layer", "75", "--datatype", "20",
                             "--size-um", "-0.05", "-o", str(report)]),
                0,
            )
            payload = json.loads(report.read_text())
            self.assertEqual(payload["shape_count"], 1)
            self.assertEqual(payload["cells"][0]["cell"], "core")
            self.assertEqual(payload["cells"][0]["bbox_before_um"], [-0.18, -0.18, 1.52, 11.3])
            self.assertEqual(payload["cells"][0]["bbox_after_um"], [-0.13, -0.13, 1.47, 11.25])

            out = db.Layout()
            out.read(str(dst))
            shrunk = db.Region(
                out.begin_shapes(out.top_cell(), out.layer(75, 20))
            ).bbox()
            self.assertEqual(
                [shrunk.left * out.dbu, shrunk.bottom * out.dbu,
                 shrunk.right * out.dbu, shrunk.top * out.dbu],
                [-0.13, -0.13, 1.47, 11.25],
            )
            untouched = db.Region(
                out.begin_shapes(out.top_cell(), out.layer(65, 20))
            ).bbox()
            self.assertEqual(untouched.right * out.dbu, 1.34)

    def test_a_layer_without_shapes_is_an_error(self) -> None:
        """A control identical to its input proves nothing, so the script
        refuses to produce one."""
        module = self._script()
        db = module.db
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "in.gds"
            layout = db.Layout()
            layout.create_cell("top").shapes(layout.layer(75, 20)).insert(db.Box(0, 0, 10, 10))
            layout.write(str(src))
            self.assertEqual(
                module.main([str(src), str(Path(tmp) / "out.gds"), "--layer", "64",
                             "--datatype", "20", "--size-um", "-0.05", "-o",
                             str(Path(tmp) / "report.json")]),
                1,
            )
            self.assertFalse((Path(tmp) / "out.gds").exists())


if __name__ == "__main__":
    unittest.main()
