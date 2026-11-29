#!/usr/bin/env python3
"""Coverage for `sim/error-amp-offset-mc/run_amp_offset_mc.py --backend batch`
(issues #398, #514): each `MismatchPoint` becomes one `klt sim` Monte Carlo
request instead of a `setseed` / `reset` / `dowhile` ngspice loop, and the
per-sample reports are collected back into the sample list the local path
parses out of an ngspice log.

The bench-independent half of this coverage -- the request-shape, budget, seed
wording and collector tests of the ONE `batch_sim` collector both MC benches
drive -- lives in `mc_batch_shared.py` (issues #536, #759); only what reads
this bench's own constants stays here.

No ngspice, no fleet: the tests build requests from the committed netlist
snapshot and read them back, and drive the collector with hand-built klt
reports through a stubbed `batch_sim.collect()`. The report shape those
fixtures use is taken from klt's own documented Monte Carlo report (one
`corners[]` entry per draw carrying `monte_carlo.sample_index`), NOT captured
from a real fleet run -- no real report for this bench is committed anywhere in
this repo, so these tests cannot establish that a live run parses. The first
real fleet run (issue #370) should be a small-N one for that reason.
"""

from __future__ import annotations

import contextlib
import io
import sys
import unittest
from pathlib import Path

SIM_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SIM_DIR / "bin"))
sys.path.insert(0, str(SIM_DIR / "tests"))

import mc_batch_shared  # noqa: E402
import sim_common  # noqa: E402

BENCH_DIR = SIM_DIR / "error-amp-offset-mc"
R = mc_batch_shared._load_runner(BENCH_DIR / "run_amp_offset_mc.py", "amp_offset_mc")
BODY = mc_batch_shared.latest_snapshot_body(BENCH_DIR)


class _AmpBench:
    """What the shared mixins read: this bench's runner, directory and deck
    constants."""

    R = R
    BENCH_DIR = BENCH_DIR
    PIN = mc_batch_shared.PIN
    BODY = BODY
    SPICEINIT = mc_batch_shared.SPICEINIT
    ARGS = mc_batch_shared.DEFAULT_ARGS
    MISMATCH_COUNT = len(R.TEMPS_C)
    LET_NAME_WIDTH = 5


class BatchRequests(_AmpBench, mc_batch_shared.BatchRequestsShared, unittest.TestCase):
    def test_netlist_carries_supply_and_nodeset_but_no_lib_or_temp(self):
        text = self.groups[0].netlist_path.read_text()
        self.assertIn(f".param vsup={R.SUPPLY_V}", text)
        self.assertIn(".nodeset v(vref)=1.2 v(gdrv)=2.0", text)
        self.assertIn("XBG VREF GDRV VDD 0 bandgap_core", text)
        for banned in (".lib", ".temp", ".control"):
            self.assertNotIn(banned, text)


class OverCeilingBudgetIsRefused(_AmpBench, mc_batch_shared.OverCeilingBudgetShared,
                                 unittest.TestCase):
    LOCAL_TIMEOUT_S = 7200


class TimeoutDefaultFollowsTheBackend(_AmpBench, mc_batch_shared.TimeoutDefaultShared,
                                      unittest.TestCase):
    LOCAL_TIMEOUT_S = 7200


class CliBlock(_AmpBench, mc_batch_shared.CliBlockShared, unittest.TestCase):
    LOCAL_TIMEOUT_S = 7200
    BENCH_FLAGS = []

    def test_the_flags_it_does_not_implement_are_refused(self):
        """This bench's argparse defines neither of the untrimmed bench's batch
        flags, so its `--help` advertises only what its own backend honours
        (issue #577): the shared block must not have brought them along."""
        for argv in (["--batch-resume"], ["--batch-max-concurrent-jobs", "20"]):
            with self.subTest(argv=argv), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit):
                    self.R.parse_args(argv)


class BatchCollection(_AmpBench, mc_batch_shared.BatchCollectionShared, unittest.TestCase):
    BENCH_NAME = "error-amp-offset-mc"
    REPORT_STEP = 1e-4

    @staticmethod
    def _report_measurements(k, step):
        return [
            {"name": "vos", "value": 1e-3 + step},
            {"name": "vout", "value": 1.21 + step},
            {"name": "dvbe8", "value": 63e-3 + step},
            {"name": "veb8", "value": 0.65 + step},
            {"name": "dvbe1", "value": 63e-3 + step},
            {"name": "nra", "value": 0.0},  # unused by the manifest, must be ignored
            {"name": "rra", "value": 1.0 + step},
            {"name": "rrb", "value": 2.0},
            {"name": "vgdrv", "value": 2.0 + step},
        ]

    def test_control_point_evaluates_to_sigma_zero_from_collected_samples(self):
        by_point, _ = self._run(
            lambda p: self._report(p, lib_sha=self.sha, spread=p.role != "control"))
        control = next(p for p in self.points if p.role == "control")
        samples = by_point[control.corner_id]
        for s in samples:  # the derivation `main()` applies to both backends
            s["rratio"] = s["rra"] / s["rrb"] if s["rrb"] else float("nan")
        res = R.evaluate(control, samples, [], 9.6)
        self.assertTrue(res["pass"], res["checks"])
        zeroed = [c for c in res["checks"] if c["name"].startswith("sigma_zero[")]
        self.assertEqual(len(zeroed), 6)
        self.assertTrue(all(c["pass"] for c in zeroed))


class SeedStabilityKeys(unittest.TestCase):
    """`seed_stability()` looks its two points up by corner id; if the producer
    (`build_mismatch_points`) and that lookup drift apart the seed-stability
    block silently vanishes from the record (#647)."""

    def test_lookup_keys_equal_the_producers_corner_ids(self):
        points = R.build_points(10)
        mm27 = next(p for p in points if p.role == "mismatch" and p.temp_c == 27.0)
        seed_b = next(p for p in points if p.role == "seed-check")
        self.assertEqual(mm27.corner_id, "tt_mm_27c_3.30v")
        self.assertEqual(seed_b.corner_id, "tt_mm_27c_3.30v_seed-b")
        key_a = sim_common.corner_id(R.MM_SECTION, 27.0, R.SUPPLY_V)
        self.assertEqual(key_a, mm27.corner_id)
        self.assertEqual(key_a + "_seed-b", seed_b.corner_id)

    def test_seed_stability_consumes_the_producers_ids(self):
        points = R.build_points(10)
        stats = {"stats": {n: {"sigma": 1.0, "max_abs": 2.0} for n in ("vos", "vout", "dvbe8")}}
        both = {p.corner_id: stats for p in points if p.role in ("mismatch", "seed-check")
                and (p.role == "seed-check" or p.temp_c == 27.0)}
        self.assertTrue(R.seed_stability(both))
        for missing in both:
            partial = {k: v for k, v in both.items() if k != missing}
            self.assertEqual(R.seed_stability(partial), [])


class SeedWording(_AmpBench, mc_batch_shared.SeedWordingShared, unittest.TestCase):
    """The seed wording is `batch_sim`'s and reads no amp-offset constant: the
    shared tests need only this bench's runner and committed records."""


class CommittedRecordsAreNotRewritten(_AmpBench, mc_batch_shared.CommittedRecordsShared,
                                      unittest.TestCase):
    """Rendering a committed amp-offset record writes nothing back."""


class SharedHelpers(_AmpBench, mc_batch_shared.SharedHelpersMixin, unittest.TestCase):
    """The report helpers, the collector and the seed-contract predicates are
    `batch_sim`'s for this runner too (issues #514, #522, #533)."""


if __name__ == "__main__":
    unittest.main()
