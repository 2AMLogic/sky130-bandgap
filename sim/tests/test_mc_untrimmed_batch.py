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

import dataclasses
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
import klt_yield_common  # noqa: E402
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
    #: This bench's own flags, in `--help` order: the two batch-only ones
    #: (issue #577), then the yield campaign's (issue #435).
    BENCH_FLAGS = [
        ["--batch-max-concurrent-jobs"],
        ["--batch-resume"],
        ["--yield-campaign"],
        ["--samples-at"],
        ["--negative-control-samples"],
    ]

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


class YieldCampaign(_UntrimmedBench, unittest.TestCase):
    """`--yield-campaign` (issue #435): the `all` point per temperature at its
    own N, each beside a seeded negative control, and nothing else -- so a
    campaign sized for `klt yield`'s sample-size verdict does not also draw
    the contributor-breakdown points at full N."""

    CONTROL = klt_yield_common.NEGATIVE_CONTROL_ROLE
    BY_TEMP = {-40.0: 11000, 27.0: 4000, 125.0: 5000}
    #: Draw counts of the synthetic record's `all` points (cheap, and visibly
    #: different per temperature); its controls draw 20 each.
    N_BY_TEMP = {-40.0: 40, 27.0: 20, 125.0: 30}
    TEMPLATE = "20261214-053054-83424b7a"

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.points = self.R.build_campaign_points(self.BY_TEMP, 300)
        self.groups = self.R.build_batch_groups(
            self.PIN, self.BODY, self.points, self.SPICEINIT, Path(self._tmp.name), self.ARGS
        )

    @staticmethod
    def _samples(count, vout):
        return [{"vout": vout, "vgdrv": 2.0} for _ in range(count)]

    def _campaign_record(self, nominal_vouts, control_vouts):
        """A full campaign record: the newest committed batch record's
        envelope fields around six synthetic points, exactly as `main()`
        assembles one (`evaluate()` per point, the cross-point checks,
        `yield_campaign_block()`). `nominal_vouts` / `control_vouts` hold one
        list of VOUT values per temperature, cycled to each point's N."""
        template = json.loads((BENCH_DIR / "records" / f"{self.TEMPLATE}.json").read_text())
        points = [
            dataclasses.replace(
                p, samples=self.N_BY_TEMP[p.temp_c] if p.role == "mismatch" else 20
            )
            for p in self.points
        ]
        results, ordered = {}, []
        for point in points:
            pattern = (control_vouts if point.role == self.CONTROL else nominal_vouts)[
                self.R.TEMPS_C.index(point.temp_c)
            ]
            converged, excluded = [], []
            for k in range(point.samples):
                vout = pattern[k % len(pattern)]
                target = converged if 0.9 <= vout <= 1.5 else excluded
                target.append({"vout": vout, "vgdrv": 2.0})
            res = self.R.evaluate(point, converged, excluded)
            results[point.corner_id] = res
            ordered.append(res)
        cross = self.R.negative_control_checks(results)
        cross += self.R.convergence_check(
            results.get(self.R.corner_id_for(27.0)), template["execution"]
        )
        record = dict(template)
        record["points"] = ordered
        record["cross_point_checks"] = cross
        record["overall_pass"] = all(p["pass"] for p in ordered) and all(c["pass"] for c in cross)
        record["statistics"] = dict(template["statistics"], n_samples=20)
        record["experiment"] = dict(
            template["experiment"],
            yield_campaign=self.R.yield_campaign_block(self.N_BY_TEMP, 20),
        )
        return record

    def test_three_all_points_then_a_control_beside_each(self):
        roles = [p.role for p in self.points]
        self.assertEqual(roles, ["mismatch"] * 3 + [self.CONTROL] * 3)
        # The nominal points ARE `build_points()`'s `all` points -- same id,
        # section, seed and config -- so every reader of this bench resolves a
        # campaign record's draws exactly as it resolves a default record's.
        default = {p.corner_id: p for p in self.R.build_points(4000)}
        for p, n in zip(self.points[:3], (11000, 4000, 5000)):
            with self.subTest(point=p.corner_id):
                self.assertIn(p.corner_id, default)
                twin = default[p.corner_id]
                self.assertEqual(
                    (p.section, p.seed, p.config, p.temp_c, p.mismatch_factor),
                    (twin.section, twin.seed, "all", twin.temp_c, 1.0),
                )
                self.assertEqual(p.samples, n)
        for nominal, control in zip(self.points[:3], self.points[3:]):
            with self.subTest(point=control.corner_id):
                self.assertEqual(
                    control.corner_id,
                    klt_yield_common.negative_control_corner_id_for(control.temp_c),
                )
                self.assertEqual(
                    (control.seed, control.section, control.config, control.temp_c),
                    (nominal.seed, nominal.section, nominal.config, nominal.temp_c),
                )
                self.assertEqual(control.samples, 300)
                self.assertEqual(
                    control.mismatch_factor, klt_yield_common.NEGATIVE_CONTROL_MISMATCH_FACTOR
                )
                # a known-bad variant: the defect must make the design worse
                self.assertGreater(control.mismatch_factor, 1.0)

    def test_the_control_netlist_differs_by_exactly_the_mismatch_scale(self):
        nominal = self.groups[1].netlist_path.read_text().splitlines()  # 27 C, all
        control = self.groups[4].netlist_path.read_text().splitlines()  # 27 C, negctl
        self.assertEqual(control[:-1], nominal)
        self.assertEqual(control[-1], ".param mismatch_factor=3")
        for g in self.groups[:3]:
            self.assertNotIn("mismatch_factor", g.netlist_path.read_text())

    def test_the_local_deck_carries_the_same_scale_after_the_lib_include(self):
        pdk = SimpleNamespace(lib_file=Path("/pdk/sky130.lib.spice"))
        # equal N, so the `.control` loop's `nruns` is not what is compared
        control = dataclasses.replace(self.points[4], samples=20)
        nominal_point = dataclasses.replace(self.points[1], samples=20)
        lines = self.R.build_deck(pdk, control, self.BODY).splitlines()
        lib = lines.index('.lib "/pdk/sky130.lib.spice" tt_mm')
        self.assertEqual(lines[lib + 1], ".param mismatch_factor=3")
        nominal = self.R.build_deck(pdk, nominal_point, self.BODY).splitlines()
        self.assertNotIn(".param mismatch_factor=3", nominal)
        self.assertNotIn("mismatch_factor", "\n".join(nominal))
        # everything but the header's point line and the one inserted line is
        # the nominal deck
        self.assertEqual(lines[2 : lib + 1] + lines[lib + 2 :], nominal[2:])

    def test_a_campaign_request_is_sized_like_any_other(self):
        for g, p in zip(self.groups, self.points):
            with self.subTest(point=p.corner_id):
                req = g.request
                self.assertEqual(
                    req["monte_carlo"], {"n": p.samples, "seed": p.seed, "vary": "mismatch"}
                )
                self.assertEqual(req["corners"], {"process": ["tt_mm"], "temperature_c": [int(p.temp_c)]})
                self.assertEqual([m["name"] for m in req["measurements"]], list(self.R.VECTORS))
                hosts = req["remote"]["hosts"]
                self.assertLessEqual(hosts, p.samples)
                self.assertLessEqual(
                    mc_batch.mc_job_bound_s(p.samples, req["options"]["timeout_s"], hosts),
                    batch_sim.FLEET_JOB_CEILING_S,
                )
        self.assertEqual(
            self.groups[0].request["remote"]["hosts"],
            mc_batch.mc_shard_hosts(11000, mc_batch.MC_BATCH_TIMEOUT_S),
        )
        self.assertEqual(self.groups[3].request["remote"]["hosts"], 1)

    def test_the_default_point_list_is_untouched_by_the_campaign(self):
        default = self.R.build_points(300)
        self.assertEqual(len(default), 14)
        self.assertEqual([p.role for p in default].count(self.CONTROL), 0)
        self.assertEqual({p.mismatch_factor for p in default}, {1.0})

    def test_campaign_flags_mean_nothing_without_the_campaign(self):
        for argv in (["--samples-at=-40=11000"], ["--negative-control-samples", "20"]):
            with self.subTest(argv=argv):
                with self.assertRaises(cr.HarnessError):
                    self.R.check_campaign_flags(self.R.parse_args(argv))
        self.assertEqual(self.R.check_campaign_flags(self.R.parse_args([])), ({}, self.R.N_SAMPLES))

    def test_samples_at_overrides_only_the_named_temperature(self):
        args = self.R.parse_args(
            ["--yield-campaign", "--samples", "4000", "--samples-at=-40=11000",
             "--samples-at=125=5000"]
        )
        self.assertEqual(
            self.R.check_campaign_flags(args), (self.BY_TEMP, self.R.N_SAMPLES)
        )
        args = self.R.parse_args(["--yield-campaign", "--negative-control-samples", "20"])
        self.assertEqual(
            self.R.check_campaign_flags(args),
            ({t: self.R.N_SAMPLES for t in self.R.TEMPS_C}, 20),
        )

    def test_near_axis_overrides_schedule_the_declared_draw_counts(self):
        args = self.R.parse_args([
            "--yield-campaign", "--samples-at=-40.0000000001=13000",
            "--samples-at=26.9999999999=4000", "--samples-at=125.0000000001=5000",
        ])
        by_temp, control = self.R.check_campaign_flags(args)
        scheduled = {
            f"{p.temp_c:g}": p.samples
            for p in self.R.build_campaign_points(by_temp, control) if p.role == "mismatch"
        }
        declared = self.R.yield_campaign_block(by_temp, control)["samples_by_temperature"]
        self.assertEqual(scheduled, declared)
        self.assertEqual(scheduled, {"-40": 13000, "27": 4000, "125": 5000})

    def test_a_malformed_samples_at_or_control_count_is_refused(self):
        for bad in ("-40", "abc=10", "-20=100", "-40=5", "27=abc", "27=10=3"):
            with self.subTest(samples_at=bad):
                args = self.R.parse_args(["--yield-campaign", f"--samples-at={bad}"])
                with self.assertRaises(cr.HarnessError):
                    self.R.check_campaign_flags(args)
        args = self.R.parse_args(["--yield-campaign", "--negative-control-samples", "2"])
        with self.assertRaises(cr.HarnessError):
            self.R.check_campaign_flags(args)

    def test_a_control_point_is_not_held_to_the_yield_floor(self):
        # 10 draws: 4 in the window, 6 out of it but still on the operating
        # solution -- a 40 % yield, which fails `yield_ge_50pct` on a nominal
        # point and is the control's whole purpose.
        point = dataclasses.replace(self.points[3], samples=10)
        draws = self._samples(4, 1.20) + self._samples(6, 1.30)
        control = self.R.evaluate(point, draws, [])
        nominal = self.R.evaluate(dataclasses.replace(self.points[0], samples=10), draws, [])
        names = lambda res: [c["name"] for c in res["checks"]]  # noqa: E731
        self.assertIn("yield_ge_50pct", names(nominal))
        self.assertNotIn("yield_ge_50pct", names(control))
        self.assertEqual(
            names(control), ["sample_count", "mc_solve_yield", "sigma_nonzero[vout]"]
        )
        self.assertTrue(control["pass"])
        self.assertFalse(nominal["pass"])
        self.assertEqual(control["mismatch_factor"], 3.0)
        self.assertEqual(control["spec_yield"], 0.4)

    def test_negative_control_checks_compare_each_control_with_its_nominal(self):
        def results(nominal_vouts, control_vouts):
            out = {}
            for point in self.points:
                pattern = control_vouts if point.role == self.CONTROL else nominal_vouts
                draws = [
                    {"vout": pattern[k % len(pattern)], "vgdrv": 2.0} for k in range(20)
                ]
                out[point.corner_id] = self.R.evaluate(
                    dataclasses.replace(point, samples=20), draws, []
                )
            return out

        nominal = [1.200, 1.210, 1.195, 1.205]
        degraded = self.R.negative_control_checks(results(nominal, [1.20, 1.30, 1.25, 1.19]))
        self.assertEqual(
            [c["name"] for c in degraded],
            [f"negative_control_degraded[vout,{t:g}C]" for t in self.R.TEMPS_C],
        )
        for check in degraded:
            self.assertTrue(check["pass"], check["detail"])
            self.assertIn(".param mismatch_factor=3", check["detail"])
            self.assertIn("`negative_control.verdict`", check["detail"])
        # the same deck at the same scale is not a degraded design
        for check in self.R.negative_control_checks(results(nominal, nominal)):
            self.assertFalse(check["pass"])
        self.assertEqual(self.R.negative_control_checks({}), [])

    def test_a_campaign_record_renders_only_what_the_campaign_ran(self):
        nominal = ([1.20] * 19 + [1.30], [1.20] * 20, [1.20] * 18 + [1.30] * 2)
        control = ([1.30] * 12 + [1.20] * 8, [1.30] * 10 + [1.20] * 10, [1.30] * 11 + [1.20] * 9)
        md = self.R.render_record(self._campaign_record(nominal, control))
        for default_only in (
            "Contributor isolation: 4 configs",
            "one MC-off control point",
            "Contributor breakdown (PNP vs. resistor",
            "Isolation-bounded check",
            "Decomposition closure",
            "MC-off control**",
            "Second-seed point**",
            "second-seed point uses",
        ):
            with self.subTest(default_only=default_only):
                self.assertNotIn(default_only, md)
        for campaign_text in (
            "Points: the `all` config only",
            "6 Monte Carlo points executed: 3 `all` points (N = 40 at -40 °C, N = 20 at "
            "27 °C, N = 30 at 125 °C) and 3 negative-control points (N = 20 each).",
            "as listed per point above",
            f"Reproducible: klt `monte_carlo` seed {self.R.SEED_A}",
            "`all (negative control, mismatch x3)`",
            "## Negative control (the seeded known-bad variant `klt yield` grades)",
            ".param mismatch_factor=3",
            "negative_control_degraded[vout,-40C]",
            "## Controls",
            "Every yield here is of draws that reached the operating solution",
        ):
            with self.subTest(campaign_text=campaign_text):
                self.assertIn(campaign_text, md)
        # the outcome clause follows the recorded check: 3 controls degraded
        self.assertEqual(md.count("- **Negative control** ("), 3)
        self.assertIn("is below the nominal point's", md)
        self.assertNotIn("**FAIL**: its yield", md)
        # and the whole point list is in the table, controls included
        for p in self.points:
            self.assertIn(f"`{p.corner_id}`", md)

    def test_a_control_that_did_not_degrade_renders_as_a_failure(self):
        same = ([1.20] * 20, [1.20] * 20, [1.20] * 20)
        record = self._campaign_record(same, same)
        md = self.R.render_record(record)
        self.assertIn("**FAIL**: its yield, 100.00%, is not below the nominal point's 100.00%", md)
        self.assertIn("`negative_control_degraded[vout,27C]`", md)
        self.assertFalse(record["overall_pass"])

    def test_the_campaign_block_round_trips_through_the_emitters_reader(self):
        record = self._campaign_record(([1.20] * 20,) * 3, ([1.30] * 20,) * 3)
        declaration, controls = klt_yield_common.negative_control_points(record)
        self.assertEqual(declaration, record["experiment"]["yield_campaign"]["negative_control"])
        self.assertEqual(
            sorted(controls),
            sorted(klt_yield_common.negative_control_corner_id_for(t) for t in self.R.TEMPS_C),
        )
        for point in controls.values():
            self.assertEqual(point["role"], self.CONTROL)
            self.assertEqual(
                point["mismatch_factor"], declaration["mismatch_factor"]
            )
        # the block is what a record JSON holds: string keys, plain numbers
        json.dumps(record)
        self.assertEqual(
            record["experiment"]["yield_campaign"]["samples_by_temperature"],
            {"-40": 40, "27": 20, "125": 30},
        )


class SharedHelpers(_UntrimmedBench, mc_batch_shared.SharedHelpersMixin, unittest.TestCase):
    """The report helpers, the collector and the seed-contract predicates are
    `mc_batch`'s for this runner too (issues #514, #522, #533); this bench's
    `BatchRequests` no longer carries the guard, so it no longer materializes
    its requests just to call `shard_loss()` on an in-memory dict."""


if __name__ == "__main__":
    unittest.main()
