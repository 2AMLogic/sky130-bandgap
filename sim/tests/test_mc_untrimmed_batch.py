#!/usr/bin/env python3
"""Coverage for `sim/monte-carlo-untrimmed/run_mc_untrimmed.py --backend batch`
(issue #398): each `Point` becomes one `klt sim` Monte Carlo request instead of
a `setseed` / `reset` / `dowhile` ngspice loop, and the `config` axis (which
mismatch coefficients are zeroed) rides in the request's netlist.

The bench-independent half of this coverage -- the request-shape, budget, seed
wording and collector tests of the ONE `mc_batch` collector both MC benches
drive -- lives in `mc_batch_shared.py` (issues #536, #759); only what reads
this bench's own constants stays here.

No ngspice, no fleet: the tests build requests from the committed netlist
snapshot and read them back.
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

SIM_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SIM_DIR / "bin"))
sys.path.insert(0, str(SIM_DIR / "tests"))
sys.path.insert(0, str(SIM_DIR / "monte-carlo-untrimmed"))

import batch_sim  # noqa: E402
import mc_batch  # noqa: E402
import mc_batch_shared  # noqa: E402
import sim_common  # noqa: E402

cr = sim_common.load_corner_run()
BENCH_DIR = SIM_DIR / "monte-carlo-untrimmed"
R = mc_batch_shared._load_runner(BENCH_DIR / "run_mc_untrimmed.py", "mc_untrimmed")
BODY = mc_batch_shared.latest_snapshot_body(BENCH_DIR)


class _UntrimmedBench:
    """What the shared mixins read: this bench's runner, directory and deck
    constants."""

    R = R
    BENCH_DIR = BENCH_DIR
    PIN = mc_batch_shared.PIN
    BODY = BODY
    SPICEINIT = mc_batch_shared.SPICEINIT
    ARGS = mc_batch_shared.DEFAULT_ARGS
    MISMATCH_COUNT = len(R.TEMPS_C) * len(R.CONFIGS)


class BatchRequests(_UntrimmedBench, mc_batch_shared.BatchRequestsShared, unittest.TestCase):
    def test_max_concurrent_jobs_is_passed_through(self):
        # The default-off half lives in the shared fixture (issue #577); only
        # this bench's argparse defines the flag, so the pass-through half
        # stays bench-local.
        args = SimpleNamespace(**vars(self.ARGS), batch_max_concurrent_jobs=20)
        with tempfile.TemporaryDirectory() as tmp:
            groups = self.R.build_batch_groups(self.PIN, self.BODY, self.points, self.SPICEINIT,
                                               Path(tmp), args)
            for g in groups:
                self.assertEqual(g.request["batch"]["max_concurrent_jobs"], 20)
                self.assertEqual(json.loads(g.request_path.read_text()), g.request)

    def test_resume_reaches_the_klt_command_line(self):
        # The default-off half lives in the shared fixture (issue #577); only
        # this bench's argparse defines the flag, so the pass-through half
        # stays bench-local.
        args = SimpleNamespace(**vars(self.ARGS), batch_resume=True)
        with tempfile.TemporaryDirectory() as tmp:
            groups = self.R.build_batch_groups(self.PIN, self.BODY, self.points[:1],
                                               self.SPICEINIT, Path(tmp), args)
            self.assertTrue(groups[0].resume)
            self.assertEqual(json.loads(groups[0].request_path.read_text()), groups[0].request)
            for group, expect in ((groups[0], True), (self.groups[0], False)):
                with mock.patch.object(batch_sim.subprocess, "run") as run:
                    run.return_value = SimpleNamespace(returncode=2, stdout="", stderr="")
                    batch_sim.run_klt(group, klt="klt")
                self.assertEqual("--resume" in run.call_args.args[0], expect)

    def test_resume_is_rejected_for_non_batch_backends(self):
        with self.assertRaises(cr.HarnessError):
            R.check_batch_only_flags(SimpleNamespace(backend="local", batch_resume=True))
        R.check_batch_only_flags(SimpleNamespace(backend="batch", batch_resume=True))
        R.check_batch_only_flags(SimpleNamespace(backend="local", batch_resume=False))

    def test_config_axis_zeroes_exactly_that_configs_coefficients(self):
        for g, p in zip(self.groups, self.points):
            with self.subTest(point=p.corner_id):
                overrides = {
                    ln.split("=")[0].split()[1]
                    for ln in g.netlist_path.read_text().splitlines()
                    if ln.startswith(".param sw_mm_") and ln.endswith("=0")
                }
                self.assertEqual(overrides, set(R.CONFIGS[p.config]))

    def test_overrides_follow_the_circuit_body(self):
        # klt writes `.lib <section>` before `.include netlist`, so a trailing
        # `.param <coeff>=0` is the last definition, as in the local deck.
        lines = self.groups[1].netlist_path.read_text().splitlines()  # config=pnp
        first = next(i for i, ln in enumerate(lines) if ln.startswith(".param sw_mm_"))
        self.assertTrue(any(ln.startswith("XBG ") for ln in lines[:first]))

    def test_netlist_drops_save_lib_and_temp(self):
        text = self.groups[0].netlist_path.read_text()
        self.assertIn(f".param vsup={R.SUPPLY_V}", text)
        self.assertIn(".nodeset v(vref)=1.2 v(gdrv)=2.2", text)
        self.assertIn("XBG VREF GDRV VDD 0 bandgap_core", text)
        self.assertIn(".save i(v1)", "\n".join(BODY))  # the snapshot has one to drop
        for banned in (".save", ".lib", ".temp", ".control"):
            self.assertNotIn(banned, text)


class OverCeilingBudgetIsRefused(_UntrimmedBench, mc_batch_shared.OverCeilingBudgetShared,
                                 unittest.TestCase):
    LOCAL_TIMEOUT_S = 3600


class TimeoutDefaultFollowsTheBackend(_UntrimmedBench, mc_batch_shared.TimeoutDefaultShared,
                                      unittest.TestCase):
    LOCAL_TIMEOUT_S = 3600


class CliBlock(_UntrimmedBench, mc_batch_shared.CliBlockShared, unittest.TestCase):
    LOCAL_TIMEOUT_S = 3600
    BENCH_FLAGS = [["--batch-max-concurrent-jobs"], ["--batch-resume"]]

    def test_the_bench_flags_still_parse_after_the_shared_block(self):
        # Only this bench's argparse defines the two flags (issue #577); the
        # shared block must neither swallow them nor change their defaults.
        args = self.R.parse_args(
            ["--backend", "batch", "--batch-max-concurrent-jobs", "20", "--batch-resume"]
        )
        self.assertEqual(args.batch_max_concurrent_jobs, 20)
        self.assertIs(args.batch_resume, True)
        self.assertEqual(args.timeout, mc_batch.MC_BATCH_TIMEOUT_S)
        plain = self.R.parse_args(["--backend", "batch"])
        self.assertIsNone(plain.batch_max_concurrent_jobs)
        self.assertIs(plain.batch_resume, False)


class BatchCollection(_UntrimmedBench, mc_batch_shared.BatchCollectionShared,
                      unittest.TestCase):
    BENCH_NAME = "monte-carlo-untrimmed"
    REPORT_STEP = 1e-3

    @staticmethod
    def _report_measurements(k, step):
        return [
            {"name": "vout", "value": 1.2 + step}, {"name": "vgdrv", "value": 2.0 + step},
        ]

    def test_samples_sidecar_keeps_this_benchs_config_axis(self):
        """`config` is this bench's extra per-point field; the shared collector
        takes it through `extra_fields` and keeps it in its historical place,
        right after `section` (issue #522)."""
        self._run(lambda p: self._report(p, lib_sha=self.sha))
        point = self.points[0]
        written = json.loads(mc_batch.samples_path(self.corners_dir, point.corner_id).read_text())
        self.assertEqual(written["config"], point.config)
        self.assertEqual(list(written)[:3], ["point", "section", "config"])

    def test_emit_klt_yield_reads_batch_samples_when_no_log(self):
        self._run(lambda p: self._report(p, lib_sha=self.sha, drop={0}))
        import emit_klt_yield as E
        cid = E.corner_id_for(27.0)
        vout = E.load_vout_samples(self.corners_dir / f"{cid}.log")
        self.assertEqual(len(vout), 19)  # the dropped draw is absent, the rest converged


class SeedWording(_UntrimmedBench, mc_batch_shared.SeedWordingShared, unittest.TestCase):
    """The shared tests cover the seed lines both benches render. This bench's
    record also carries a convergence table whose prose names the seeding
    mechanism, and a batch record that says `setseed` there -- "ngspice draws
    sequentially per `setseed`" -- names a mechanism that did not run (issue
    #523). The local wording is unchanged byte for byte."""

    def test_local_convergence_note_is_unchanged_byte_for_byte(self):
        for execution in (None, {}, self.LOCAL):
            with self.subTest(execution=execution):
                self.assertEqual(
                    R.convergence_sequence_note(execution),
                    "ngspice draws sequentially per `setseed`, so the first K samples of "
                    "the full run are identical to what a standalone K-sample run would "
                    "produce \u2014 this is a real convergence trend, not a re-simulation "
                    "at each row")

    def test_batch_convergence_note_never_says_setseed(self):
        note = R.convergence_sequence_note(self.BATCH)
        self.assertNotIn("setseed", note)
        self.assertIn("monte_carlo", note)

    def test_batch_convergence_note_claims_only_the_verified_property(self):
        """The rows are prefixes of one `monte_carlo.sample_index`-ordered draw
        sequence -- that much `mc_batch.samples_from_report()` guarantees. That
        a standalone K-sample request reproduces the first K draws of an
        N-sample one is a local `setseed` property this repo has not shown for
        klt's derived per-sample seeds, so the batch wording must not claim it."""
        note = R.convergence_sequence_note(self.BATCH)
        self.assertIn("sample_index", note)
        self.assertIn("not a re-simulation at each row", note)
        self.assertIn("not known to reproduce these same first K draws", note)
        clause = R.convergence_sequence_clause({"backend": "batch"}, 300, 100)
        self.assertNotIn("identical to a standalone", clause)
        self.assertEqual(
            R.convergence_sequence_clause(None, 300, 100),
            "same seed stream, the 300-sample run's first 100 draws are identical "
            "to a standalone 100-sample run")

    def test_sample_count_sufficient_detail_follows_the_backend(self):
        """The check detail is stored in the record JSON, so a committed record
        replays whatever was written at run time; only the generator can be
        fixed, and only for the next record."""
        point = {"convergence": [{"n": 100, "sigma": 0.008, "mean": 1.2},
                                 {"n": 300, "sigma": 0.0081, "mean": 1.2}]}
        local = R.convergence_check(point, None)[0]["detail"]
        batch = R.convergence_check(point, self.BATCH)[0]["detail"]
        self.assertIn("same seed stream, the 300-sample run's first 100 draws are "
                      "identical to a standalone 100-sample run", local)
        self.assertNotIn("identical to a standalone", batch)
        self.assertIn("ordered by sample_index", batch)
        # everything outside the mechanism clause is untouched
        self.assertIn("relative change", batch)
        self.assertIn("Full checkpoint series: N=100", batch)

    def test_a_batch_record_renders_the_convergence_draw_order(self):
        md = R.render_record(self._record("batch"))
        self.assertIn("`monte_carlo.sample_index` fixes the draw order", md)

    def test_a_local_record_renders_the_sequential_setseed_claim(self):
        md = R.render_record(self._record(None))
        self.assertIn("ngspice draws sequentially per `setseed`", md)


class CommittedRecordsAreNotRewritten(_UntrimmedBench, mc_batch_shared.CommittedRecordsShared,
                                      unittest.TestCase):
    """Rendering a committed untrimmed record writes nothing back."""


class SharedHelpers(_UntrimmedBench, mc_batch_shared.SharedHelpersMixin, unittest.TestCase):
    """The report helpers, the collector and the seed-contract predicates are
    `mc_batch`'s for this runner too (issues #514, #522, #533); this bench's
    `BatchRequests` no longer carries the guard, so it no longer materializes
    its requests just to call `shard_loss()` on an in-memory dict."""


if __name__ == "__main__":
    unittest.main()
