#!/usr/bin/env python3
"""Coverage for `sim/trim-lsb-extracted/` (issue #1010).

No fleet, ngspice or PDK needed: the tap map is built on the tracked
extraction snapshot, and the negative controls work on in-memory copies of the
netlist and tap map. Measured values come from the committed record.
"""

from __future__ import annotations

import copy
import json
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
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
# the complete, monotonic measurement the negative control is built on; later records may be neither
CONTROL_RECORD = RECORDS / "20261229-225455-c140771d.json"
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

    def test_opposite_terminal_of_the_tap_unit_fails(self):
        bad = copy.deepcopy(self.tap_map)
        tap = bad["taps"][-16]["A"]
        unit = self.tap_map["chains"]["A"][tap["position"]]
        self.assertEqual(tap["unit"], unit["unit"])
        tap["node"] = unit["vout_node"]
        tap["net"] = pl.net_of(unit["vout_node"])
        with self.assertRaisesRegex(pl.TapMapError, "codes -16 -> -15 leg A: differ by 2 fine units"):
            self.check(bad)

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

    def test_request_digests_match_emitted_inputs(self):
        body = ["* VREF in µV", ".save i(v1)", *self.body]
        pdk = mock.Mock(variant="sky130A")
        with (
            tempfile.TemporaryDirectory() as tmp,
            mock.patch.object(rt, "SUPPLIES", (3.30,)),
            mock.patch.object(pl, "CODES", (-1,)),
        ):
            path, hashes, digests = pl.write_request(body, self.tap_map, pdk, Path(tmp), pl.DECK_TIMEOUT_S)
            request = json.loads(path.read_text())
            name = rt.Job(pl.CONFIG, 3.30, -1).name
            netlist = Path(tmp) / name / "netlist.cir"
            self.assertEqual(hashes, {name: pl.batch_sim.sha256_file(netlist)})
            text = netlist.read_bytes().decode("utf-8")
            self.assertIn("* VREF in µV\n", text)
            self.assertNotIn("\r", text)
            for process, entry in zip(rt.PROCESSES, request["decks"], strict=True):
                self.assertEqual(entry["id"], pl.unit_id(3.30, -1, process))
                untagged = pl.deck_text(process, pl.WORKER_LIB)
                expected = pl.inputs_digest(text, untagged, request["options"]["ngspice_init"])
                self.assertEqual(digests[entry["id"]], expected)
                deck = (Path(tmp) / entry["deck"]).read_text()
                self.assertEqual(deck, pl.deck_text(process, pl.WORKER_LIB, expected))


class CollectionTest(unittest.TestCase):
    """What the runner accepts from a fleet job, on synthetic reports."""

    UID = pl.unit_id(3.30, 0, "tt")

    def outdir(self, stdout: str) -> Path:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        out = Path(tmp.name)
        (out / self.UID).mkdir()
        (out / self.UID / "stdout.bin").write_text(stdout)
        return out

    def test_job_from_other_inputs_is_refused(self):
        mine = pl.inputs_digest("netlist", "deck", [])
        other = pl.inputs_digest("netlist, other supply source", "deck", [])
        self.assertIn(f"echo {pl.INPUTS_TAG} {mine}", pl.deck_text("tt", "lib", mine))
        report = {"units": [{"id": self.UID, "status": "pass"}]}
        pl.check_job_inputs(report, self.outdir(f"{pl.INPUTS_TAG} {mine}\n"), {self.UID: mine}, attached=True)
        for stdout, status in ((f"{pl.INPUTS_TAG} {other}\n", "pass"), (f"{pl.INPUTS_TAG} {other}\n", "timeout"),
                               ("", "pass"), ("", "timeout")):
            report["units"][0]["status"] = status
            with self.assertRaises(pl.batch_sim.BatchError):
                pl.check_job_inputs(report, self.outdir(stdout), {self.UID: mine}, attached=True)
        # a fresh submission's timed-out unit may have lost its buffered output; its inputs are known
        pl.check_job_inputs(report, self.outdir(""), {self.UID: mine}, attached=False)

    def run_batch(self, status: str, code: str) -> dict:
        report = {"units": [{"id": self.UID, "status": status, "diagnostics": [{"code": code}]}]}
        done = subprocess.CompletedProcess([], 1, stdout=json.dumps(report), stderr="")
        with mock.patch.object(pl.subprocess, "run", return_value=done):
            return pl.run_batch(self.outdir("") / "request.json", None)

    def test_all_timed_out_is_graded_ungraded(self):
        report = self.run_batch("timeout", "timeout")
        _results, missing, _shas = pl.fold_results(report, self.outdir(""))
        self.assertEqual(len(missing), 255)
        checks = rt.evaluate({}, missing, lumped_crosscheck=False)
        self.assertEqual(len(checks), 75)
        self.assertTrue(all(c["detail"].startswith("UNGRADED") for c in checks))

    def test_job_level_failure_is_an_error(self):
        for code in ("batch_job_failed", "batch_job_timeout", "batch_poll_timeout"):
            with self.assertRaises(pl.batch_sim.BatchError):
                self.run_batch("error", code)

    def test_zero_volt_collapse_is_graded(self):
        stdout = "".join(f"{name} = 0.0\n" for name, _ in rt.MEASUREMENTS)
        report = {"units": [{"id": self.UID, "status": "pass"}]}
        results, _missing, _shas = pl.fold_results(report, self.outdir(stdout))
        (value,) = results.values()
        self.assertIsNone(value["tc_ppm"])
        grid = {(pl.CONFIG, p, v, c): value for p in rt.PROCESSES for v in rt.SUPPLIES for c in rt.CHAINED_CODES}
        failed = [c["name"] for c in rt.evaluate(grid, lumped_crosscheck=False) if not c["pass"]]
        self.assertEqual(sum(n.startswith("collapse_free[") for n in failed), 15)


@unittest.skipUnless(CONTROL_RECORD.is_file(), "no post-layout trim record yet (issue #1010)")
class MonotonicGraderNegativeControlTest(unittest.TestCase):
    """Swap codes -7 and -8 and drive the DR-002 grader itself to FAIL.

    Each netlist built from the swapped map is identical to one the real run
    simulated, so its measured value is looked up by netlist, not by label.
    """

    def graded(self, results: dict) -> list[dict]:
        checks = rt.evaluate(results, lumped_crosscheck=False)
        return [c for c in checks if c["name"].startswith("monotonic[")]

    def test_swapped_taps_fail_monotonicity(self):
        record = json.loads(CONTROL_RECORD.read_text())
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
