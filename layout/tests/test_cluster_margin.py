#!/usr/bin/env python3
"""Unit coverage for the startup-injector cluster's placement gap (issue #315).

`place_blocks()` separates two blocks that declare the same `cluster` by
`CLUSTER_MARGIN_UM` and every other same-row pair by `BLOCK_MARGIN_UM`.
The lever exists for one reason: at klayout-tools 0.10.0 the eleven-device
block table's row 3 is 387.55 um wide at the flat 16 um margin, 128 um of
it the cluster's own eight gaps against 71.5 um of devices, and a cell whose
widest row is that one composes to about 98,200 um^2 -- over DR-007's
80,000 um^2 with no help from row 0 (#924 compacts row 0; it cannot make
this row narrower).

These tests pin:

* the gap rule on synthetic tables -- cluster pairs take the cluster margin,
  a cluster's edge to the block after it and every untagged pair take the
  block margin, and the gaps of other rows do not move;
* which blocks carry the tag on the real table -- exactly the nine injector
  blocks, contiguous in row 3, never `amp_cc`;
* the measured budget arithmetic -- row 3's block sizes at the pinned `klt`
  are transcribed below, and a cell whose widest row is row 3 must compose
  under the limit at `CLUSTER_MARGIN_UM` and over it at `BLOCK_MARGIN_UM`.

Standard library only, no ``klt`` install or PDK, matching every other test
under ``layout/tests/``. Run directly, or via::

    npm run test:unit
    python3 -m unittest discover --start-directory layout/tests
"""

from __future__ import annotations

import pathlib
import sys
import unittest
from unittest import mock

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "layout" / "bin"))

import gen_bandgap_routed  # noqa: E402
import routed_record  # noqa: E402
from bandgap_blocks import BLOCKS  # noqa: E402

place_blocks = gen_bandgap_routed.place_blocks
block_gap = gen_bandgap_routed.block_gap

#: The tag the injector blocks carry, and the nine blocks that carry it.
CLUSTER = "startup_injector"
CLUSTER_BLOCKS = (
    "su_clamp",
    "su_sense",
    "pnp_su",
    "su_ref",
    "su_flag_in",
    "su_flag_inv",
    "su_flag_restore",
    "su_nf",
    "su_inj",
)

#: Row 3's ten blocks as `klt gen` reports them at klayout-tools 0.10.0 with
#: the `sim/pdk.json` PDK pin (f6eeac7), width x height in um. Same table as
#: the `20261215-044523-41d3ac6d` record's Blocks section; regenerate with
#: `layout/bin/gen_bandgap_routed.py`'s `klt_gen` per block.
ROW3_SIZE_UM = {
    "su_clamp": (2.20, 5.48),
    "su_sense": (1.70, 49.48),
    "pnp_su": (13.55, 4.31),
    "su_ref": (23.64, 9.96),
    "su_flag_in": (1.70, 2.48),
    "su_flag_inv": (1.70, 2.48),
    "su_flag_restore": (4.14, 4.92),
    "su_nf": (21.20, 2.48),
    "su_inj": (1.70, 11.48),
    "amp_cc": (172.02, 64.34),
}

#: The committed eleven-device record's composed height (inner 220.61 um +
#: the guard ring's 10.125 um per side) and the per-side ring margin itself,
#: transcribed from `layout/bandgap-core/reports/20261215-044523-41d3ac6d`:
#: inner 397.12 x 220.61 um, outer (-10.125, -10.125, 407.245, 230.735).
RING_MARGIN_PER_SIDE_UM = 10.125
COMPOSED_HEIGHT_UM = 220.61 + 2 * RING_MARGIN_PER_SIDE_UM


def _reports(sizes: dict[str, tuple[float, float]]) -> dict[str, dict]:
    return {
        bid: {"bbox_um": {"x0": 0.0, "y0": 0.0, "x1": w, "y1": h}}
        for bid, (w, h) in sizes.items()
    }


def _row3_table(gap_for: dict[str, str | None]) -> list[dict]:
    return [{"id": bid, "row": 3, **({"cluster": c} if c else {})} for bid, c in gap_for.items()]


def _row_width(origins: dict, reports: dict, ids: list[str]) -> float:
    return max(origins[i]["x"] + reports[i]["bbox_um"]["x1"] for i in ids) - min(
        origins[i]["x"] for i in ids
    )


class BlockGapTest(unittest.TestCase):
    def test_same_cluster_takes_the_cluster_margin(self) -> None:
        a = {"id": "a", "cluster": CLUSTER}
        b = {"id": "b", "cluster": CLUSTER}
        self.assertEqual(block_gap(a, b), gen_bandgap_routed.CLUSTER_MARGIN_UM)
        self.assertEqual(block_gap(b, a), gen_bandgap_routed.CLUSTER_MARGIN_UM)

    def test_different_clusters_take_the_block_margin(self) -> None:
        self.assertEqual(
            block_gap({"id": "a", "cluster": "x"}, {"id": "b", "cluster": "y"}),
            gen_bandgap_routed.BLOCK_MARGIN_UM,
        )

    def test_an_untagged_block_belongs_to_no_cluster(self) -> None:
        tagged = {"id": "a", "cluster": CLUSTER}
        self.assertEqual(block_gap(tagged, {"id": "b"}), gen_bandgap_routed.BLOCK_MARGIN_UM)
        self.assertEqual(block_gap({"id": "b"}, tagged), gen_bandgap_routed.BLOCK_MARGIN_UM)
        self.assertEqual(block_gap({"id": "a", "cluster": None}, tagged),
                         gen_bandgap_routed.BLOCK_MARGIN_UM)

    def test_the_cluster_margin_is_narrower_than_the_block_margin(self) -> None:
        self.assertLess(
            gen_bandgap_routed.CLUSTER_MARGIN_UM, gen_bandgap_routed.BLOCK_MARGIN_UM
        )


class PlaceBlocksClusterGapTest(unittest.TestCase):
    def setUp(self) -> None:
        self.sizes = {"a": (2.0, 3.0), "b": (3.0, 4.0), "c": (1.0, 5.0), "d": (10.0, 2.0)}
        self.reports = _reports(self.sizes)

    def _origins(self, table: list[dict]) -> dict:
        return place_blocks(table, self.reports)

    def _gaps(self, origins: dict, ids: list[str]) -> list[float]:
        return [
            origins[n]["x"] - (origins[p]["x"] + self.sizes[p][0])
            for p, n in zip(ids, ids[1:])
        ]

    def test_cluster_neighbours_take_the_cluster_margin(self) -> None:
        table = _row3_table({"a": CLUSTER, "b": CLUSTER, "c": CLUSTER, "d": None})
        gaps = self._gaps(self._origins(table), ["a", "b", "c", "d"])
        self.assertEqual(gaps[:2], [gen_bandgap_routed.CLUSTER_MARGIN_UM] * 2)
        self.assertEqual(gaps[2], gen_bandgap_routed.BLOCK_MARGIN_UM)

    def test_a_cluster_split_by_an_untagged_block_keeps_block_margins_across_it(self) -> None:
        table = _row3_table({"a": CLUSTER, "b": None, "c": CLUSTER, "d": CLUSTER})
        gaps = self._gaps(self._origins(table), ["a", "b", "c", "d"])
        self.assertEqual(gaps[0], gen_bandgap_routed.BLOCK_MARGIN_UM)
        self.assertEqual(gaps[1], gen_bandgap_routed.BLOCK_MARGIN_UM)
        self.assertEqual(gaps[2], gen_bandgap_routed.CLUSTER_MARGIN_UM)

    def test_an_untagged_row_is_unchanged_by_a_cluster_elsewhere(self) -> None:
        plain = [{"id": "a", "row": 0}, {"id": "d", "row": 0}]
        clustered = [{"id": "a", "row": 0}, {"id": "d", "row": 0},
                     {"id": "b", "row": 1, "cluster": CLUSTER},
                     {"id": "c", "row": 1, "cluster": CLUSTER}]
        origins = place_blocks(clustered, self.reports)
        self.assertEqual(origins["a"], place_blocks(plain, self.reports)["a"])
        self.assertEqual(origins["d"], place_blocks(plain, self.reports)["d"])


class InjectorClusterTableTest(unittest.TestCase):
    def test_exactly_the_nine_injector_blocks_declare_the_cluster(self) -> None:
        tagged = [b["id"] for b in BLOCKS if b.get("cluster") is not None]
        self.assertEqual(tuple(tagged), CLUSTER_BLOCKS)
        self.assertTrue(all(b["cluster"] == CLUSTER for b in BLOCKS if "cluster" in b))

    def test_the_cluster_is_contiguous_in_row_three_and_excludes_amp_cc(self) -> None:
        row3 = [b["id"] for b in BLOCKS if b["row"] == 3]
        first = row3.index(CLUSTER_BLOCKS[0])
        self.assertEqual(tuple(row3[first : first + len(CLUSTER_BLOCKS)]), CLUSTER_BLOCKS)
        self.assertNotIn("amp_cc", CLUSTER_BLOCKS)
        self.assertEqual(row3[-1], "amp_cc")


class InjectorClusterBudgetTest(unittest.TestCase):
    def _row3_width(self, gap: float) -> float:
        table = _row3_table({**{bid: CLUSTER for bid in CLUSTER_BLOCKS}, "amp_cc": None})
        with mock.patch.object(
            gen_bandgap_routed, "CLUSTER_MARGIN_UM", gap
        ):
            origins = place_blocks(table, _reports(ROW3_SIZE_UM))
        return _row_width(origins, _reports(ROW3_SIZE_UM), list(ROW3_SIZE_UM))

    def _composed_area(self, row_width: float) -> tuple[float, bool]:
        m = RING_MARGIN_PER_SIDE_UM
        return routed_record.area_within_budget(
            {"x0": -m, "y0": -m, "x1": row_width + m, "y1": COMPOSED_HEIGHT_UM - m}
        )

    def test_row3_at_the_cluster_margin_is_the_measured_width(self) -> None:
        self.assertAlmostEqual(self._row3_width(gen_bandgap_routed.CLUSTER_MARGIN_UM), 299.55)

    def test_row3_at_the_flat_block_margin_is_the_over_budget_width(self) -> None:
        self.assertAlmostEqual(self._row3_width(gen_bandgap_routed.BLOCK_MARGIN_UM), 387.55)

    def test_a_cell_whose_widest_row_is_row3_fits_the_budget_at_the_cluster_margin(self) -> None:
        area, within = self._composed_area(self._row3_width(gen_bandgap_routed.CLUSTER_MARGIN_UM))
        self.assertTrue(within, f"row 3 composes to {area:,.0f} um^2")

    def test_the_same_cell_is_over_budget_at_the_flat_block_margin(self) -> None:
        area, within = self._composed_area(self._row3_width(gen_bandgap_routed.BLOCK_MARGIN_UM))
        self.assertFalse(within, f"row 3 composes to {area:,.0f} um^2")


if __name__ == "__main__":
    unittest.main()
