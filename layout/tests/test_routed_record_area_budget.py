#!/usr/bin/env python3
"""Unit coverage for the routed-layout record's Area budget line (issue #724).

`routed_record.render_record()` computes the flow's `within_budget` verdict
and prints the limit it compared against in two places: scoreboard row 2 and
the checklist. Through the 20261124-181030-d436ab4c record those disagreed.
The comparison used 80,000 um^2, inclusively, so exactly 80,000 passed; the
checklist printed the superseded `< 0.05 mm^2` right beside that 80,000 um^2
figure, so a reader working from the mm^2 value would call a passing cell a
failure.

DR-007 ratifies `< 0.08 mm^2`, strict. These tests drive the real
`render_record()` with synthetic composed bboxes and read the returned
verdict and the rendered checklist *together*, so the two cannot drift apart
again:

* 79,999 um^2 passes; 80,000 and 80,001 um^2 fail -- each by the verdict and
  by the checklist mark, which must always agree;
* the recorded 75,481 um^2 composed bbox still passes;
* the first record at `klayout-tools==0.10.0` (issue #924), on the floorplan
  compacted for that pin, marks its 75,813.0936 um^2 passing under the same
  strict limit -- the block table it replaced measured 100,527.74 um^2 there;
* the record states one limit, in both units, and never the superseded one.

The limit is transcribed here from
`spec/decision-records/DR-007-mcc-area-budget.md` rather than imported from
the renderer, so the test can disagree with it.

Standard library only, no ``klt`` install or PDK, matching every other test
under ``layout/tests/``. Run directly, or via::

    npm run test:unit
    python3 -m unittest discover --start-directory layout/tests
"""

from __future__ import annotations

import argparse
import pathlib
import re
import sys
import tempfile
import unittest
from unittest import mock

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "layout" / "bin"))

import layout_common  # noqa: E402
import routed_record  # noqa: E402
from bandgap_blocks import BLOCKS  # noqa: E402  -- resolved from layout/bin, above

#: DR-007's ratified Area limit, `< 0.08 mm^2`, in the two units the record
#: prints it in.
LIMIT_MM2 = "0.08"
LIMIT_UM2 = 80_000

#: The committed record issue #724 cites: its composed bbox measured
#: 75,481 um^2, and its checklist printed two different limits for it.
_RECORDED_RECORD = (
    REPO_ROOT
    / "layout"
    / "bandgap-core"
    / "reports"
    / "20261124-181030-d436ab4c"
    / "record.md"
)
#: The first record made at `klayout-tools==0.10.0` (issue #924), on the
#: floorplan compacted for that pin's longer resistor unit: the block table
#: as it stood through the record above measured 100,527.74 um^2 there.
_COMPACTED_RECORD = (
    REPO_ROOT
    / "layout"
    / "bandgap-core"
    / "reports"
    / "20261215-062033-d4a5be64"
    / "record.md"
)
#: The same table, unfolded, at the 0.10.0 block sizes (issue #924's
#: reproduction): what the compacted record has to be under.
_UNCOMPACTED_AREA_UM2 = 100_527.7382

_CHECKLIST_LINE = "Composed bbox area"
_LIMIT_RE = re.compile(
    r"is within the < (\d+(?:\.\d+)?) mm\^2 \(([\d,]+) um\^2\) budget"
)
_RECORDED_AREA_RE = re.compile(r"Composed bbox area \(([\d,]+) um\^2\)")
_RECORDED_AREA_DECIMAL_RE = re.compile(
    r"Composed bbox area \(([\d,]+(?:\.\d+)?) um\^2\)"
)
_SUPERSEDED_RE = re.compile(r"0\.05 mm\^2|50,000 um\^2")


class RoutedRecordAreaBudgetTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.out_dir = pathlib.Path(self._tmp.name)

    # --- harness -----------------------------------------------------------

    @staticmethod
    def _res_trim_report() -> dict[str, dict[str, object]]:
        """A `res_array` report stub carrying exactly the ports the real
        `res_trim` block reports for `2 * N_R2_TRIM_UNITS` fine units, which
        is all `render_record()` needs from `reports` to draw its tap
        table."""
        num = 2 * layout_common.N_R2_TRIM_UNITS
        return {
            "res_trim": {
                "ports": [
                    {"name": f"R{i}_{end}"} for i in range(num) for end in ("A", "B")
                ]
            }
        }

    def _render(
        self, area_um2: float, bbox: dict[str, float] | None = None
    ) -> routed_record.RecordResult:
        """Run the real `render_record()` over a composed bbox of exactly
        `area_um2`.

        Only the two environment lookups are stubbed (git state, ``klt``
        version); every other input is an empty run, so the Area verdict and
        the lines that state it are produced by the code under test from the
        one bbox this test sets.
        """
        compose = {
            "bbox_um": bbox
            or {"x0": 0.0, "y0": 0.0, "x1": float(area_um2), "y1": 1.0}
        }
        with (
            mock.patch.object(
                routed_record,
                "git_repo_state",
                lambda root: ("0" * 40, "test", False),
            ),
            mock.patch.object(
                routed_record, "klt_version", lambda klt: "klt-not-required-in-test"
            ),
        ):
            result = routed_record.render_record(
                args=argparse.Namespace(record_id="area-budget", repo_root=REPO_ROOT),
                cell="bandgap_core_routed",
                klt="klt-not-required-in-test",
                out_dir=self.out_dir,
                compose=compose,
                drc={},
                met2_drc={},
                extract={},
                lvs={},
                lvs_combined={},
                lvs_plain={},
                inner_compose={},
                met1_routes=[],
                met1_conflicts=[],
                met1_components={},
                met1_split_routed={},
                merged_pin_names=[],
                # The flow's real block table, as `main()` passes it (issue
                # #781): `render_record()` takes `blocks` as an argument
                # rather than importing the generator for it.
                blocks=BLOCKS,
                reports=self._res_trim_report(),
                bus_summary={},
            )
        self.assertEqual((self.out_dir / "record.md").read_text(), result.text)
        return result

    @staticmethod
    def _checklist_line(text: str) -> str:
        lines = [line for line in text.splitlines() if line.startswith("- [")]
        matching = [line for line in lines if _CHECKLIST_LINE in line]
        if len(matching) != 1:
            raise AssertionError(f"expected one checklist area line, got {matching!r}")
        return matching[0]

    def _assert_verdict_and_mark(self, area_um2: int, within: bool) -> None:
        """The returned verdict and the rendered checklist mark agree."""
        result = self._render(area_um2)
        line = self._checklist_line(result.text)
        self.assertIs(result.within_budget, within)
        self.assertEqual(line.startswith("- [x] "), within, line)
        self.assertEqual(line.startswith("- [ ] "), not within, line)
        self.assertIn(f"({area_um2:,} um^2)", line)
        self.assertIn(f"< {LIMIT_MM2} mm^2 ({LIMIT_UM2:,} um^2)", line)

    # --- the strict boundary -----------------------------------------------

    def test_just_under_the_limit_passes(self) -> None:
        self._assert_verdict_and_mark(LIMIT_UM2 - 1, within=True)

    def test_exactly_the_limit_fails(self) -> None:
        """DR-007's row is `< 0.08 mm^2`, strict. The comparison used to be
        inclusive, so a composed cell of exactly 80,000 um^2 -- at the limit,
        not under it -- passed."""
        self._assert_verdict_and_mark(LIMIT_UM2, within=False)

    def test_just_over_the_limit_fails(self) -> None:
        self._assert_verdict_and_mark(LIMIT_UM2 + 1, within=False)

    def test_exact_limit_box_fails_wherever_it_sits(self) -> None:
        """256 x 312.5 um is exactly 80,000 um^2. Translating it must not let
        float subtraction (256.02 - 0.02 -> 255.99999999999997) slip it under."""
        for x0 in (0.0, 0.02, 123.457):
            with self.subTest(x0=x0):
                bbox = {"x0": x0, "y0": 0.0, "x1": x0 + 256.0, "y1": 312.5}
                result = self._render(0, bbox)
                line = self._checklist_line(result.text)
                self.assertIs(result.within_budget, False, line)
                self.assertTrue(line.startswith("- [ ] "), line)

    def test_fractional_pass_prints_enough_precision_to_verify(self) -> None:
        """79,999.7997 um^2 passes, and neither line may round it to 80,000."""
        bbox = {"x0": 0.0, "y0": 0.0, "x1": 250.015, "y1": 319.98}
        result = self._render(0, bbox)
        line = self._checklist_line(result.text)
        self.assertIs(result.within_budget, True, line)
        self.assertIn("(79,999.7997 um^2)", line)
        row_2 = [r for r in result.text.splitlines() if r.startswith("| 2 | Resistor ladder")]
        self.assertEqual(len(row_2), 1)
        self.assertIn("79,999.7997 um^2 vs 80,000 um^2 budget |", row_2[0])

    # --- the recorded case -------------------------------------------------

    def test_the_recorded_composed_bbox_still_passes(self) -> None:
        """The 20261124-181030-d436ab4c record measured 75,481 um^2 and marked
        it passing. That verdict must survive the strict comparison, and the
        line must now name the limit it was actually compared against."""
        recorded = _RECORDED_RECORD.read_text()
        match = _RECORDED_AREA_RE.search(recorded)
        self.assertIsNotNone(match, "committed record lost its area line")
        assert match is not None
        area_um2 = int(match.group(1).replace(",", ""))
        self.assertEqual(area_um2, 75_481)
        self._assert_verdict_and_mark(area_um2, within=True)

    def test_the_compacted_records_area_passes_and_the_uncompacted_did_not(self) -> None:
        """Issue #924. The first record at `klayout-tools==0.10.0` is on the
        compacted floorplan; its checklist must mark the area passing and
        name the same strict limit, its composed bbox must be under that
        limit with the full-precision figure printed, and the block table it
        replaced measured over the limit at the same pin."""
        recorded = _COMPACTED_RECORD.read_text()
        line = self._checklist_line(recorded)
        self.assertTrue(line.startswith("- [x] "), line)
        self.assertIn(f"< {LIMIT_MM2} mm^2 ({LIMIT_UM2:,} um^2)", line)
        self.assertIsNone(_SUPERSEDED_RE.search(recorded), recorded)
        match = _RECORDED_AREA_DECIMAL_RE.search(line)
        self.assertIsNotNone(match, line)
        assert match is not None
        area_um2 = float(match.group(1).replace(",", ""))
        self.assertLess(area_um2, LIMIT_UM2)
        self.assertGreater(area_um2, 75_481)
        self.assertGreater(_UNCOMPACTED_AREA_UM2, LIMIT_UM2)
        # The record's own provenance pins the tool the figure was measured
        # at, so the compaction and the unit pitch that forced it stay tied.
        self.assertIn("`klt 0.10.0`", recorded)
        # The composed bbox the record's `compose.json` reports, re-scored
        # by the gate's own function, reproduces the printed figure.
        bbox = {"x0": -10.125, "y0": -10.125, "x1": 304.635, "y1": 230.735}
        scored_um2, within = routed_record.area_within_budget(bbox)
        self.assertTrue(within)
        self.assertAlmostEqual(scored_um2, area_um2, places=4)
        result = self._render(0, bbox)
        self.assertIs(result.within_budget, True)

    # --- one limit, both units ----------------------------------------------

    def test_the_record_states_one_limit_in_both_units(self) -> None:
        text = self._render(75_481).text
        match = _LIMIT_RE.search(self._checklist_line(text))
        self.assertIsNotNone(match, self._checklist_line(text))
        assert match is not None
        mm2, um2 = match.group(1), int(match.group(2).replace(",", ""))
        self.assertEqual(mm2, LIMIT_MM2)
        self.assertEqual(um2, LIMIT_UM2)
        self.assertEqual(float(mm2) * 1000.0 * 1000.0, um2)

        row_2 = [
            row for row in text.splitlines() if row.startswith("| 2 | Resistor ladder")
        ]
        self.assertEqual(len(row_2), 1)
        self.assertTrue(row_2[0].endswith(f"vs {LIMIT_UM2:,} um^2 budget |"), row_2[0])

    def test_the_superseded_limit_appears_nowhere_in_the_record(self) -> None:
        text = self._render(75_481).text
        self.assertIsNone(_SUPERSEDED_RE.search(text), text)


if __name__ == "__main__":
    unittest.main()
