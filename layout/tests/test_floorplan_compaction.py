#!/usr/bin/env python3
"""Offline unit coverage for the routed floorplan's area compaction (issue #924).

`klayout-tools` 0.10.0 grew `res_array`'s `high`-flavour unit pitch
6.28 -> 9.82 um (the end pads now extend 2.16 um along the body axis for
`licon.1c`/`li.5`), and with the block table unchanged the composed cell
measured 100,528 um^2 -- over DR-007's ratified 80,000 um^2, which is not
this repo's to relax. The compaction moves `res_r1` out of row 0: its seven
units fold into two rows and the block takes the east end of row 1, the
width row 1 had spare under row 3. Every device size, count, orientation
and series order is unchanged.

These tests pin that at the block-table level, without `klt` or a PDK:

* the real `place_blocks()` on the recorded 0.10.0 block sizes places the
  committed table inside DR-007's budget (294.51 x 220.61 um of placed
  blocks), while the pre-compaction table at the same sizes is over it and
  the pre-compaction table at the 0.8.0 sizes -- the last under-budget
  record -- is inside it, so the test states the regression and its fix
  together;
* the resistor blocks keep their schematic unit sizes, counts, flavour and
  dummy structure; only `res_r1`'s fold changed, and the `res_r2` /
  `res_trim` folds whose routing the record verified are untouched;
* `res_r1` sits last in row 1 and bottom-aligned, the placement its two
  nets (`VB`, `VBQ`) were verified against.

Standard library only (`unittest`), matching every other test under
`layout/tests/`. Run directly, or via::

    npm run test:unit
    python3 -m unittest discover --start-directory layout/tests
"""

from __future__ import annotations

import copy
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "layout" / "bin"))

from bandgap_blocks import BLOCKS  # noqa: E402  -- resolved from layout/bin, above
import gen_bandgap_routed  # noqa: E402
import layout_common  # noqa: E402

#: DR-007's ratified Area limit, `< 0.08 mm^2`, strict, in um^2.
LIMIT_UM2 = 80_000

#: Each block's reported `(width, height)` in um at the two `klt` pins this
#: issue compares, measured with `klt gen` on the pinned sky130A install
#: (`open_pdks f6eeac7`): 0.10.0 (`layout/requirements.txt`) for the committed
#: table, and 0.8.0 for the table as it stood through record
#: `20261124-181030-d436ab4c`. `res_r1` is listed per fold.
SIZES_0100 = {
    "pnp_ctat": (13.55, 4.31),
    "res_r2": (117.84, 26.00),
    "res_trim": (63.84, 10.40),
    "res_r1_rows_1": (108.02, 2.60),
    "res_r1_rows_2": (58.92, 5.20),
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
SIZES_0800 = {
    "pnp_ctat": (13.55, 4.31),
    "res_r2": (75.36, 26.00),
    "res_trim": (21.36, 10.40),
    "res_r1_rows_1": (69.08, 2.60),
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

#: The guard-ring pass adds this much to the placed blocks' extent on every
#: side: `RING_MARGIN_UM` of clearance plus the 2 um ring itself.
_RING_GROWTH_UM = 2 * (layout_common.RING_MARGIN_UM + gen_bandgap_routed.RING_WIDTH_UM)


def _pre_compaction_table() -> list[dict]:
    """The block table as it stood through record 20261124-181030-d436ab4c:
    `res_r1` a single-row string at the east end of row 0, top-aligned."""
    table = copy.deepcopy(BLOCKS)
    res_r1 = next(b for b in table if b["id"] == "res_r1")
    table.remove(res_r1)
    res_r1["row"], res_r1["align"], res_r1["params"]["rows"] = 0, "top", 1
    table.insert([b["id"] for b in table].index("pnp_ptat"), res_r1)
    return table


def _place(
    blocks: list[dict], sizes: dict[str, tuple[float, float]]
) -> tuple[float, float]:
    """The `(width, height)` of the placed blocks' envelope under the real
    `place_blocks()`, with every block reported at its recorded size."""
    reports = {}
    for block in blocks:
        key = block["id"]
        if key == "res_r1":
            key = f"res_r1_rows_{block['params']['rows']}"
        w, h = sizes[key]
        reports[block["id"]] = {"bbox_um": {"x0": 0.0, "y0": 0.0, "x1": w, "y1": h}}
    origins = gen_bandgap_routed.place_blocks(blocks, reports)
    left = min(origins[b["id"]]["x"] for b in blocks)
    right = max(
        origins[b["id"]]["x"] + reports[b["id"]]["bbox_um"]["x1"] for b in blocks
    )
    bottom = min(origins[b["id"]]["y"] for b in blocks)
    top = max(
        origins[b["id"]]["y"] + reports[b["id"]]["bbox_um"]["y1"] for b in blocks
    )
    return right - left, top - bottom


def _outer_area_um2(width: float, height: float) -> float:
    return (width + _RING_GROWTH_UM) * (height + _RING_GROWTH_UM)


class TestCompactedFloorplanArea(unittest.TestCase):
    def test_every_block_has_a_recorded_size(self) -> None:
        """The size tables cover what the tests place: the committed table
        at 0.10.0, and the pre-compaction table at both pins."""
        for blocks, sizes in (
            (BLOCKS, SIZES_0100),
            (_pre_compaction_table(), SIZES_0100),
            (_pre_compaction_table(), SIZES_0800),
        ):
            for block in blocks:
                key = block["id"]
                if key == "res_r1":
                    key = f"res_r1_rows_{block['params']['rows']}"
                with self.subTest(sizes=id(sizes), block=key):
                    self.assertIn(key, sizes)

    def test_the_committed_table_places_inside_the_budget_at_klt_0100(self) -> None:
        """The compacted table at the sizes the pinned `klt` reports: the
        placed-block envelope is 294.51 x 220.61 um (the record's inner
        compose bbox) and the ringed cell is inside DR-007's limit."""
        width, height = _place(BLOCKS, SIZES_0100)
        self.assertAlmostEqual(width, 294.51, places=6)
        self.assertAlmostEqual(height, 220.61, places=6)
        self.assertLess(_outer_area_um2(width, height), LIMIT_UM2)

    def test_the_pre_compaction_table_is_over_the_budget_at_klt_0100(self) -> None:
        """The regression this issue closes: the same devices, the same
        rows, and the 0.10.0 unit pitch take row 0 to 397.12 um and the
        ringed cell past DR-007's limit."""
        width, height = _place(_pre_compaction_table(), SIZES_0100)
        self.assertAlmostEqual(width, 397.12, places=6)
        self.assertAlmostEqual(height, 220.61, places=6)
        self.assertGreater(_outer_area_um2(width, height), LIMIT_UM2)

    def test_the_pre_compaction_table_was_inside_the_budget_at_klt_0800(self) -> None:
        """The last under-budget record (75,481 um^2) is explained by the
        same table at the 0.8.0 sizes -- row 0 at 273.22 um, narrower than
        row 3's 293.81 um, which set the cell's width -- so the regression
        is the pin's unit pitch and nothing else."""
        table = _pre_compaction_table()
        width, height = _place(table, SIZES_0800)
        self.assertAlmostEqual(width, 293.81, places=6)
        self.assertAlmostEqual(height, 220.09, places=6)
        self.assertLess(_outer_area_um2(width, height), LIMIT_UM2)
        rows: dict[int, list[dict]] = {}
        for block in table:
            rows.setdefault(block["row"], []).append(block)
        row_0 = sum(
            SIZES_0800[b["id"] if b["id"] != "res_r1" else "res_r1_rows_1"][0]
            for b in rows[0]
        ) + gen_bandgap_routed.BLOCK_MARGIN_UM * (len(rows[0]) - 1)
        self.assertAlmostEqual(row_0, 273.22, places=6)

    def test_the_compaction_leaves_the_height_and_narrows_row_0(self) -> None:
        """Only row 0's width moves: the block changes rows, it does not
        open one, so the stacked-row height is what it was."""
        before_w, before_h = _place(_pre_compaction_table(), SIZES_0100)
        after_w, after_h = _place(BLOCKS, SIZES_0100)
        self.assertAlmostEqual(before_h, after_h, places=6)
        self.assertLess(after_w, before_w)


class TestCompactionKeepsTheDevices(unittest.TestCase):
    """Device sizes, counts, matching structure and the verified folds."""

    @staticmethod
    def _block(block_id: str) -> dict:
        return next(b for b in BLOCKS if b["id"] == block_id)

    def test_res_r1_keeps_every_unit_parameter_and_only_its_fold_changes(self) -> None:
        before = next(b for b in _pre_compaction_table() if b["id"] == "res_r1")
        after = self._block("res_r1")
        self.assertEqual(after["generator"], before["generator"])
        self.assertEqual(after["bus"], before["bus"])
        for key in ("length_um", "width_um", "spacing_um", "flavor", "num", "dummy"):
            with self.subTest(param=key):
                self.assertEqual(after["params"][key], before["params"][key])
        self.assertEqual(after["params"]["num"], layout_common.N_R1)
        self.assertEqual(after["params"]["length_um"], layout_common.R_LSEG_UM)
        self.assertEqual(after["params"]["rows"], 2)
        self.assertEqual(before["params"]["rows"], 1)

    def test_the_verified_res_r2_and_res_trim_folds_are_untouched(self) -> None:
        """The R2 ladder's 10-row fold and the fine ladder's 4-row fold are
        the ones every record since issue #62 routed clean; the compaction
        does not re-derive them."""
        before = {b["id"]: b for b in _pre_compaction_table()}
        for block_id in ("res_r2", "res_trim"):
            with self.subTest(block=block_id):
                self.assertEqual(self._block(block_id), before[block_id])

    def test_res_r1_takes_the_east_end_of_row_1_bottom_aligned(self) -> None:
        """Row 1 is the row with width to spare under row 3, its east end
        faces `pnp_ptat` across the row channel (the only approach the
        array's north-facing ports accept for `VBQ`), and the bottom
        alignment keeps `VB`'s hop to `res_trim` short."""
        rows: dict[int, list[str]] = {}
        for block in BLOCKS:
            rows.setdefault(block["row"], []).append(block["id"])
        self.assertEqual(rows[1], ["core_mirror", "amp_input_pair", "amp_nload", "res_r1"])
        self.assertEqual(self._block("res_r1")["align"], "bottom")
        self.assertNotIn("res_r1", rows[0])
        self.assertEqual(rows[0], ["pnp_ctat", "res_r2", "res_trim", "pnp_ptat"])

    def test_row_3_still_carries_the_startup_blocks_with_amp_cc(self) -> None:
        """The startup injector's five blocks stay in `amp_cc`'s row rather
        than opening a fifth row (layout/bin/bandgap_blocks.py, the row-3
        note): a fifth row costs more height across the cell's full width
        than the compaction saves."""
        rows: dict[int, list[str]] = {}
        for block in BLOCKS:
            rows.setdefault(block["row"], []).append(block["id"])
        self.assertEqual(sorted(rows), [0, 1, 2, 3])
        self.assertEqual(
            rows[3],
            ["su_clamp", "su_sense", "pnp_su", "su_ref", "su_inj", "amp_cc"],
        )


if __name__ == "__main__":
    unittest.main()
