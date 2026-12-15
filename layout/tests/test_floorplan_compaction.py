#!/usr/bin/env python3
"""Offline coverage for issue #924's routed floorplan compaction.

The six-device placement inputs reproduce the floorplan before and after
R1's fold at the measured block sizes. The eleven-device area failure is
checked against its committed handoff record. The live resistor arrays
must retain the device and matching settings used for the compacted run.
"""

from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "layout" / "bin"))

from bandgap_blocks import BLOCKS  # noqa: E402
import gen_bandgap_routed  # noqa: E402

# DR-007's strict area limit, in um^2.
LIMIT_UM2 = 80_000

# Six-device placement from records 20261124-181030-d436ab4c (before) and
# 20261215-062033-d4a5be64 (after). Keep these rows independent of BLOCKS so
# repacking the eleven-device layout does not change the historical inputs.
_COMPACTED_ROWS = (
    ("pnp_ctat", "res_r2", "res_trim", "pnp_ptat"),
    ("core_mirror", "amp_input_pair", "amp_nload", "res_r1"),
    ("amp_pmirr", "amp_nmirr"),
    ("su_clamp", "su_sense", "pnp_su", "su_ref", "su_inj", "amp_cc"),
)
_UNCOMPACTED_ROWS = (
    ("pnp_ctat", "res_r2", "res_trim", "res_r1", "pnp_ptat"),
    ("core_mirror", "amp_input_pair", "amp_nload"),
    _COMPACTED_ROWS[2],
    _COMPACTED_ROWS[3],
)

# Measured (width, height) in um from klt gen with sky130A (open_pdks
# f6eeac7). The 0.8.0 sizes are for the unfolded R1.
_COMPACTED_SIZES_0100 = {
    "pnp_ctat": (13.55, 4.31),
    "res_r2": (117.84, 26.00),
    "res_trim": (63.84, 10.40),
    "res_r1": (58.92, 5.20),
    "pnp_ptat": (29.87, 9.75),
    "core_mirror": (8.58, 20.34),
    "amp_input_pair": (92.02, 44.34),
    "amp_nload": (86.65, 19.93),
    "amp_pmirr": (172.02, 16.34),
    "amp_nmirr": (86.65, 19.93),
    "su_clamp": (2.20, 5.48),
    "su_sense": (1.70, 49.48),
    "pnp_su": (13.55, 4.31),
    "su_ref": (23.34, 6.34),
    "su_inj": (1.70, 11.48),
    "amp_cc": (172.02, 64.34),
}
_UNCOMPACTED_SIZES_0100 = {**_COMPACTED_SIZES_0100, "res_r1": (108.02, 2.60)}
_UNCOMPACTED_SIZES_0800 = {
    "pnp_ctat": (13.55, 4.31),
    "res_r2": (75.36, 26.00),
    "res_trim": (21.36, 10.40),
    "res_r1": (69.08, 2.60),
    "pnp_ptat": (29.87, 9.75),
    "core_mirror": (8.32, 20.08),
    "amp_input_pair": (91.76, 44.08),
    "amp_nload": (86.65, 19.93),
    "amp_pmirr": (171.76, 16.08),
    "amp_nmirr": (86.65, 19.93),
    "su_clamp": (2.14, 5.42),
    "su_sense": (1.64, 49.42),
    "pnp_su": (13.55, 4.31),
    "su_ref": (23.08, 6.08),
    "su_inj": (1.64, 11.42),
    "amp_cc": (171.76, 64.08),
}

_BLOCK_GAP_UM = 16.0
_ROW_GAP_UM = 22.0
# Total outer growth on each axis, including grid snapping at 0.10.0.
_RING_GROWTH_UM = 20.25

_HANDOFF_RECORD = (
    REPO_ROOT / "layout" / "bandgap-core" / "reports" / "20261215-063342-e752a1eb" / "record.md"
)
_RECORDED_AREA_RE = re.compile(r"Composed bbox area \(([\d,]+(?:\.\d+)?) um\^2\)")


def _place(
    rows: tuple[tuple[str, ...], ...], sizes: dict[str, tuple[float, float]]
) -> tuple[float, float]:
    """Return the placed envelope. Alignment within a row leaves its span unchanged."""
    blocks = [
        {"id": block_id, "row": row}
        for row, block_ids in enumerate(rows)
        for block_id in block_ids
    ]
    reports = {
        block_id: {"bbox_um": {"x0": 0.0, "y0": 0.0, "x1": width, "y1": height}}
        for block_id, (width, height) in sizes.items()
    }
    with mock.patch.multiple(
        gen_bandgap_routed, BLOCK_MARGIN_UM=_BLOCK_GAP_UM, ROW_MARGIN_UM=_ROW_GAP_UM
    ):
        origins = gen_bandgap_routed.place_blocks(blocks, reports)
    left = min(origin["x"] for origin in origins.values())
    right = max(origin["x"] + sizes[block_id][0] for block_id, origin in origins.items())
    bottom = min(origin["y"] for origin in origins.values())
    top = max(origin["y"] + sizes[block_id][1] for block_id, origin in origins.items())
    return right - left, top - bottom


def _outer_area_um2(width: float, height: float) -> float:
    return (width + _RING_GROWTH_UM) * (height + _RING_GROWTH_UM)


class TestSixDeviceFloorplanArea(unittest.TestCase):
    def test_compacted_table_places_inside_the_budget_at_klt_0100(self) -> None:
        width, height = _place(_COMPACTED_ROWS, _COMPACTED_SIZES_0100)
        self.assertAlmostEqual(width, 294.51, places=6)
        self.assertAlmostEqual(height, 220.61, places=6)
        self.assertLess(_outer_area_um2(width, height), LIMIT_UM2)

    def test_uncompacted_table_is_over_the_budget_at_klt_0100(self) -> None:
        width, height = _place(_UNCOMPACTED_ROWS, _UNCOMPACTED_SIZES_0100)
        self.assertAlmostEqual(width, 397.12, places=6)
        self.assertAlmostEqual(height, 220.61, places=6)
        self.assertGreater(_outer_area_um2(width, height), LIMIT_UM2)

    def test_uncompacted_table_was_inside_the_budget_at_klt_0800(self) -> None:
        width, height = _place(_UNCOMPACTED_ROWS, _UNCOMPACTED_SIZES_0800)
        self.assertAlmostEqual(width, 293.81, places=6)
        self.assertAlmostEqual(height, 220.09, places=6)
        self.assertLess(_outer_area_um2(width, height), LIMIT_UM2)


class TestElevenDeviceHandoffRecord(unittest.TestCase):
    def test_the_handoff_record_marks_only_the_area_gate_open(self) -> None:
        recorded = _HANDOFF_RECORD.read_text()
        unchecked = [line for line in recorded.splitlines() if line.startswith("- [ ] ")]
        self.assertEqual(len(unchecked), 1, unchecked)
        match = _RECORDED_AREA_RE.search(unchecked[0])
        self.assertIsNotNone(match, unchecked[0])
        assert match is not None
        area_um2 = float(match.group(1).replace(",", ""))
        self.assertEqual(area_um2, 98_222.708)
        self.assertGreater(area_um2, LIMIT_UM2)
        self.assertIn(f"< 0.08 mm^2 ({LIMIT_UM2:,} um^2)", unchecked[0])
        self.assertIn("`klt 0.10.0`", recorded)


class TestCompactionKeepsTheDevices(unittest.TestCase):
    def test_resistor_array_parameters_and_series_legs(self) -> None:
        # Unit sizes, counts, dummies and series leg counts are from the
        # original six-device tree (346e1d32). R1 folds to two rows in #924.
        expected = {
            "res_r1": {"length_um": 5.0, "num": 7, "rows": 2, "legs": 1},
            "res_r2": {"length_um": 5.0, "num": 98, "rows": 10, "legs": 2},
            "res_trim": {"length_um": 0.5, "num": 40, "rows": 4, "legs": 2},
        }
        blocks = {block["id"]: block for block in BLOCKS}
        for block_id, values in expected.items():
            with self.subTest(block=block_id):
                block = blocks[block_id]
                self.assertEqual(block["generator"], "res_array")
                self.assertEqual(
                    block["params"],
                    {
                        "length_um": values["length_um"],
                        "width_um": 1.0,
                        "spacing_um": 0.5,
                        "flavor": "high",
                        "num": values["num"],
                        "dummy": 2,
                        "rows": values["rows"],
                    },
                )
                self.assertEqual(block["bus"], {"kind": "res_series", "legs": values["legs"]})

    def test_res_r1_is_bottom_aligned_with_the_amp_input_pair(self) -> None:
        blocks = {block["id"]: block for block in BLOCKS}
        r1 = blocks["res_r1"]
        # VB joins the amp comb in the same row. VBQ approaches the
        # north-facing PNP ports from the row above.
        self.assertEqual(r1["row"], blocks["amp_input_pair"]["row"])
        self.assertGreater(r1["row"], blocks["pnp_ptat"]["row"])
        self.assertEqual(r1["align"], "bottom")


if __name__ == "__main__":
    unittest.main()
