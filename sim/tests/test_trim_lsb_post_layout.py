#!/usr/bin/env python3
"""Coverage for `sim/trim-lsb-extracted/` (issue #1010).

No fleet, ngspice or PDK needed: the tap map is built on the tracked
extraction snapshot, and the negative controls work on in-memory copies of the
netlist and tap map. Measured values come from the committed record.
"""

from __future__ import annotations

import copy
import json
import sys
import unittest
from pathlib import Path

SIM_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SIM_DIR / "bin"))
sys.path.insert(0, str(SIM_DIR.parent / "scripts" / "ci"))

import post_layout_spice as pls  # noqa: E402
from script_module import load_script_module  # noqa: E402

pl = load_script_module(
    SIM_DIR / "trim-lsb-extracted" / "run_trim_lsb_post_layout.py", "run_trim_lsb_post_layout"
)
rt = pl.rt

SNAPSHOT = (
    SIM_DIR / "psrr-dc-post-layout" / "parasitics-snapshot"
    / "20261215-112700-c25182b6-pdk-klt0.10.1-graph" / "bandgap_core_routed.pex.spice"
)
RECORDS = SIM_DIR / "trim-lsb-extracted" / "records"
SIZING = rt.read_design_sizing()


def extracted_body() -> list[str]:
    translated, _ = pls.translate_extracted_netlist(SNAPSHOT.read_text())
    return pls.extract_subckt_block(translated, "bandgap_core_routed").splitlines()


def swapped(tap_map: dict, a: int, b: int) -> dict:
    out = copy.deepcopy(tap_map)
    out["taps"][a], out["taps"][b] = out["taps"][b], out["taps"][a]
    return out


class TapMapTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.body = extracted_body()
        cls.tap_map = pl.build_tap_map(cls.body, SIZING)

    def check(self, tap_map=None, body=None):
        pl.check_tap_map(body or self.body, tap_map or self.tap_map, SIZING)

    def test_extraction_gives_the_layout_ladder(self):
        self.check()
        for code in rt.CHAINED_CODES:
            taps = self.tap_map["taps"][code]
            self.assertEqual(taps["A"]["layout_port"], f"res_trim.R{38 + 2 * code}_B")
            self.assertEqual(taps["B"]["layout_port"], f"res_trim.R{39 + 2 * code}_B")

    def test_absent_tap_fails(self):
        bad = copy.deepcopy(self.tap_map)
        del bad["taps"][-5]["A"]
        with self.assertRaisesRegex(pl.TapMapError, "no tap"):
            self.check(bad)
        bad = copy.deepcopy(self.tap_map)
        bad["taps"][-5]["A"]["node"] = "nowhere"
        with self.assertRaisesRegex(pl.TapMapError, "absent from the netlist"):
            self.check(bad)

    def test_two_codes_on_one_node_fails(self):
        bad = copy.deepcopy(self.tap_map)
        bad["taps"][-5] = copy.deepcopy(bad["taps"][-4])
        with self.assertRaisesRegex(pl.TapMapError, "same node"):
            self.check(bad)

    def test_swapped_taps_fail_the_structural_check(self):
        with self.assertRaisesRegex(pl.TapMapError, "fine units, expected 1"):
            self.check(swapped(self.tap_map, -7, -8))

    def test_shorted_unit_fails(self):
        unit = self.tap_map["chains"]["A"][7]
        body = [
            line.replace(unit["end_node"], unit["vout_node"]) if line.startswith(unit["unit"] + " ") else line
            for line in self.body
        ]
        with self.assertRaisesRegex(pl.TapMapError, "shorted"):
            self.check(body=body)
        with self.assertRaisesRegex(pl.TapMapError, "shorted"):
            pl.build_tap_map(body, SIZING)

    def test_code_bodies(self):
        self.assertEqual(pl.body_at_code(self.body, self.tap_map, 0), self.body)
        moved = pl.body_at_code(self.body, self.tap_map, -16)
        for leg in ("A", "B"):
            drawn = self.tap_map["chains"][leg][-1]["end_node"]
            self.assertFalse([l for l in moved if not l.startswith("*") and drawn in l.split()])
            self.assertEqual(sum(f"trimend_{leg}" in l.split() for l in moved), 1)


@unittest.skipUnless(any(RECORDS.glob("*.json")), "no post-layout trim record yet (issue #1010)")
class MonotonicGraderNegativeControlTest(unittest.TestCase):
    """Swap codes -7 and -8 and drive the DR-002 grader itself to FAIL.

    Each netlist built from the swapped map is identical to one the real run
    simulated, so its measured value is looked up by netlist, not by label.
    """

    def graded(self, results: dict) -> list[dict]:
        checks = rt.evaluate(results, lumped_crosscheck=False)
        return [c for c in checks if c["name"].startswith("monotonic[")]

    def test_swapped_taps_fail_monotonicity(self):
        record = json.loads(sorted(p for p in RECORDS.glob("*.json"))[-1].read_text())
        measured = rt.parse_results_json(record["results"])
        body = extracted_body()
        tap_map = pl.build_tap_map(body, SIZING)
        simulated = {"\n".join(pl.body_at_code(body, tap_map, c)): c for c in rt.CHAINED_CODES}
        bad = swapped(tap_map, -7, -8)
        source = {c: simulated["\n".join(pl.body_at_code(body, bad, c))] for c in rt.CHAINED_CODES}
        self.assertEqual((source[-7], source[-8]), (-8, -7))
        results = {(cfg, p, v, c): measured[(cfg, p, v, source[c])] for (cfg, p, v, c) in measured}

        self.assertTrue(all(c["pass"] for c in self.graded(measured)))
        graded = self.graded(results)
        self.assertEqual(len(graded), len(rt.PROCESSES) * len(rt.SUPPLIES))
        for check in graded:
            self.assertFalse(check["pass"], check["name"])
            self.assertIn("code -8 -> -7", check["detail"])


if __name__ == "__main__":
    unittest.main()
