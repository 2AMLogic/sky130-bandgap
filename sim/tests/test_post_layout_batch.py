#!/usr/bin/env python3
"""Coverage for the post-layout benches' `--backend batch` path (issue #396):
`batch_sim.build_groups(..., gate_slug=<post-layout slug>)`, the
`post_layout_runner` flag set, and the runner's testbench selection (issue
#942). Needs no PDK, ngspice, klt or network: the requests are built from each
bench's manifest and a stand-in extracted body.
"""

from __future__ import annotations

import ast
import contextlib
import importlib.util
import io
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

SIM_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SIM_DIR / "bin"))

import batch_sim  # noqa: E402
import post_layout_runner as plr  # noqa: E402
import sim_common  # noqa: E402

cr = sim_common.load_corner_run()
PIN = json.loads((SIM_DIR / "pdk.json").read_text())
SPICEINIT = (SIM_DIR / "spiceinit").read_text()
BODY = ["V1 VDD 0 'vsup'", "XBG VREF GDRV VDD 0 bandgap_core", ".subckt bandgap_core a b c d", ".ends"]

# slug -> the manifest directory its runner wraps (or owns)
MANIFEST = {
    "psrr-dc-post-layout": "psrr-dc",
    "quiescent-current-post-layout": "quiescent-current",
    "startup-stability-post-layout": "startup-stability-post-layout",
    "startup-ramp-post-layout": "startup-ramp-post-layout",
    "startup-time-post-layout": "startup-time",
    "line-regulation-post-layout": "line-regulation",
    "output-voltage-tc-post-layout": "output-voltage-tc",
}


def matrix(exp):
    c = exp.raw["corners"]
    return [
        cr.Corner(p, float(t), float(v))
        for p in c["process"]
        for t in c["temperature_c"]
        for v in c["supply_v"]
    ]


class PostLayoutBatchRequests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def groups(self, slug):
        exp = cr.load_experiment(SIM_DIR / MANIFEST[slug])
        return exp, batch_sim.build_groups(
            exp, PIN, matrix(exp), BODY, SPICEINIT, self.tmp / slug, 60,
            capacity_wait_s=60, runner_version_check="enforce", poll_interval_s=30,
            gate_slug=slug,
        )

    def test_enabled_benches_build_one_request_per_supply(self):
        """Every enabled post-layout bench builds real (non-dry-run) requests.

        Since issue #510 that is all seven, including the four whose `meas`
        cards make the request a single `analysis_steps[]` step -- so the
        measurement list is read from whichever of the two shapes the request
        carries.
        """
        for slug in sorted(batch_sim.POST_LAYOUT_BATCH_ENABLED_SLUGS):
            with self.subTest(slug=slug):
                exp, groups = self.groups(slug)
                self.assertEqual(
                    sorted(g.supply_v for g in groups),
                    sorted({c.supply_v for c in matrix(exp)}),
                )
                self.assertEqual(sum(len(g.corners) for g in groups), len(matrix(exp)))
                stepped = slug in batch_sim.POST_LAYOUT_STEP_REQUEST_SLUGS
                for g in groups:
                    self.assertEqual(g.request["backend"], "batch")
                    if stepped:
                        (step,) = g.request["analysis_steps"]
                        self.assertNotIn("analysis", g.request)
                        # the manifest's own measurements ride along with the
                        # translated `meas` cards, in manifest order
                        names = [m["name"] for m in step["measurements"]]
                        self.assertEqual(
                            [n for n in names if n in {m.name for m in exp.measurements}],
                            [m.name for m in exp.measurements],
                        )
                    else:
                        self.assertEqual(
                            [m["name"] for m in g.request["measurements"]],
                            [m.name for m in exp.measurements],
                        )
                    text = g.netlist_path.read_text()
                    self.assertIn(f".param vsup={g.supply_v}", text)
                    self.assertIn("XBG VREF GDRV VDD 0 bandgap_core", text)
                    self.assertNotIn(".lib", text)  # klt adds it per process corner

    def test_analysis_kinds(self):
        kinds = {
            "psrr-dc-post-layout": "ac",
            "quiescent-current-post-layout": "op",
            "startup-stability-post-layout": "dc",
            "startup-ramp-post-layout": "tran",
            "startup-time-post-layout": "tran",
            "line-regulation-post-layout": "dc",
            "output-voltage-tc-post-layout": "dc",
        }
        self.assertEqual(set(kinds), set(batch_sim.POST_LAYOUT_BATCH_ENABLED_SLUGS))
        for slug, kind in kinds.items():
            with self.subTest(slug=slug):
                _exp, groups = self.groups(slug)
                request = groups[0].request
                analysis = (
                    request["analysis_steps"][0]["analysis"]
                    if "analysis_steps" in request
                    else request["analysis"]
                )
                self.assertEqual(analysis["kind"], kind)

    def test_meas_benches_are_enabled_for_real_runs(self):
        """Issue #510: the four `analysis_steps` benches run for real.

        They needed `allow_step_requests=True` (i.e. `--dry-run`) while the
        fleet runner rejected the shape; a real run must now pass the gate
        without it, and the request must still be the single-step form.
        """
        for slug in sorted(batch_sim.POST_LAYOUT_STEP_REQUEST_SLUGS):
            with self.subTest(slug=slug):
                batch_sim.require_batch_enabled(slug, batch_sim.POST_LAYOUT_BATCH_ENABLED_SLUGS)
                _exp, groups = self.groups(slug)  # no allow_step_requests
                for g in groups:
                    self.assertEqual(len(g.request["analysis_steps"]), 1)
                    self.assertEqual(g.request["analysis_steps"][0]["name"], batch_sim.STEP_NAME)

    def test_the_refusal_mechanism_is_kept_but_empty(self):
        """The mechanism stays for the next unsupported request shape (#510),
        with no entries: a refused slug is still named with its reason and
        still admitted by `--dry-run`."""
        self.assertEqual(batch_sim.POST_LAYOUT_BATCH_REFUSALS, {})
        patched = {"made-up-post-layout": "the runner cannot do X yet"}
        with unittest.mock.patch.object(batch_sim, "POST_LAYOUT_BATCH_REFUSALS", patched):
            with self.assertRaises(batch_sim.BatchError) as cm:
                batch_sim.require_batch_enabled(
                    "made-up-post-layout", batch_sim.POST_LAYOUT_BATCH_ENABLED_SLUGS
                )
            self.assertIn("the runner cannot do X yet", str(cm.exception))
            batch_sim.require_batch_enabled(
                "made-up-post-layout",
                batch_sim.POST_LAYOUT_BATCH_ENABLED_SLUGS,
                dry_run=True,
            )

    def test_meas_benches_dry_run_as_one_analysis_step(self):
        for slug in sorted(batch_sim.POST_LAYOUT_STEP_REQUEST_SLUGS):
            with self.subTest(slug=slug):
                exp = cr.load_experiment(SIM_DIR / MANIFEST[slug])
                groups = batch_sim.build_groups(
                    exp, PIN, matrix(exp), BODY, SPICEINIT, self.tmp / slug, 60,
                    capacity_wait_s=60, runner_version_check="enforce", poll_interval_s=30,
                    gate_slug=slug, allow_step_requests=True,
                )
                self.assertEqual(
                    sorted(g.supply_v for g in groups), sorted({c.supply_v for c in matrix(exp)})
                )
                for g in groups:
                    self.assertNotIn("analysis", g.request)
                    (step,) = g.request["analysis_steps"]
                    spice = [m["name"] for m in step["measurements"] if "spice" in m]
                    self.assertEqual(
                        spice,
                        [e.split()[2] for e in exp.raw["deck"]["analyses"] if e.startswith("meas ")],
                    )
                    self.assertTrue(
                        {m.name for m in exp.measurements}
                        <= {m["name"] for m in step["measurements"]}
                    )

    def test_every_post_layout_bench_is_enabled_or_refused(self):
        self.assertEqual(
            set(MANIFEST),
            batch_sim.POST_LAYOUT_BATCH_ENABLED_SLUGS | set(batch_sim.POST_LAYOUT_BATCH_REFUSALS),
        )
        # Issue #510: nothing is refused any more, and the step-request set is
        # a request-shape marker, not a hold-back list.
        self.assertEqual(set(batch_sim.POST_LAYOUT_BATCH_REFUSALS), set())
        self.assertLessEqual(
            batch_sim.POST_LAYOUT_STEP_REQUEST_SLUGS, batch_sim.POST_LAYOUT_BATCH_ENABLED_SLUGS
        )
        self.assertEqual(set(MANIFEST), set(batch_sim.POST_LAYOUT_BATCH_ENABLED_SLUGS))

    def test_unknown_post_layout_slug_is_refused(self):
        with self.assertRaises(batch_sim.BatchError):
            batch_sim.require_batch_enabled("nope-post-layout", batch_sim.POST_LAYOUT_BATCH_ENABLED_SLUGS)

    def test_gate_slug_none_keeps_the_pre_layout_gate(self):
        exp = cr.load_experiment(SIM_DIR / "error-amp-loop")
        with self.assertRaises(batch_sim.BatchError):
            batch_sim.build_groups(
                exp, PIN, matrix(exp), BODY, SPICEINIT, self.tmp / "x", 60,
                capacity_wait_s=60, runner_version_check="enforce", poll_interval_s=30,
            )


class PostLayoutArgs(unittest.TestCase):
    def test_default_backend_is_local_with_300s_timeout(self):
        a = plr.parse_post_layout_args([])
        self.assertEqual((a.backend, a.timeout), ("local", 300))

    def test_batch_backend_defaults_to_the_post_layout_fleet_timeout(self):
        """Issue #510: the post-layout path has its own fleet budget. The
        pre-layout `DEFAULT_BATCH_TIMEOUT_S` (10 800 s, sized for a ~6.4 ks
        homotopy DC corner in #320) cannot fit the fleet's whole-job ceiling at
        any shard count, so it is not the default here."""
        a = plr.parse_post_layout_args(["--backend", "batch"])
        self.assertEqual(a.timeout, batch_sim.POST_LAYOUT_BATCH_TIMEOUT_S)
        self.assertLess(a.timeout, batch_sim.DEFAULT_BATCH_TIMEOUT_S)
        self.assertLessEqual(
            batch_sim.job_bound_s(1, a.timeout), batch_sim.FLEET_JOB_CEILING_S
        )

    def test_explicit_timeout_wins(self):
        a = plr.parse_post_layout_args(["--backend", "batch", "--timeout", "90"])
        self.assertEqual(a.timeout, 90)


class PostLayoutJobCeiling(unittest.TestCase):
    """Issue #510: a post-layout batch request's job bound must fit the fleet's
    `max_job_seconds`, and a `--timeout` that cannot be made to fit must fail
    loudly instead of riding klt's warning into a job that is killed at the
    ceiling with every unit reported `batch_job_timeout`."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def build(self, slug, timeout_s, **kw):
        exp = cr.load_experiment(SIM_DIR / MANIFEST[slug])
        return batch_sim.build_groups(
            exp, PIN, matrix(exp), BODY, SPICEINIT, self.tmp / slug, timeout_s,
            capacity_wait_s=60, runner_version_check="enforce", poll_interval_s=30,
            gate_slug=slug, **kw,
        )

    def test_full_matrix_requests_fit_the_ceiling_at_the_default_timeout(self):
        for slug in sorted(batch_sim.POST_LAYOUT_BATCH_ENABLED_SLUGS):
            with self.subTest(slug=slug):
                groups = self.build(
                    slug, batch_sim.POST_LAYOUT_BATCH_TIMEOUT_S, enforce_job_ceiling=True
                )
                for g in groups:
                    units = len(g.corners)
                    hosts = g.request["remote"]["hosts"]
                    self.assertLessEqual(hosts, units)  # klt rejects hosts > units
                    bound = batch_sim.job_bound_s(
                        units, g.request["options"]["timeout_s"], hosts
                    )
                    self.assertLessEqual(bound, batch_sim.FLEET_JOB_CEILING_S)

    def test_over_ceiling_timeout_is_refused(self):
        groups_err = None
        for timeout_s in (
            batch_sim.DEFAULT_BATCH_TIMEOUT_S,
            batch_sim.FLEET_JOB_CEILING_S - batch_sim.FLEET_JOB_OVERHEAD_S + 1,
        ):
            with self.subTest(timeout_s=timeout_s):
                with self.assertRaises(batch_sim.BatchError) as cm:
                    self.build("startup-time-post-layout", timeout_s, enforce_job_ceiling=True)
                groups_err = str(cm.exception)
                self.assertIn("whole-job ceiling", groups_err)
        self.assertIn(str(batch_sim.POST_LAYOUT_BATCH_TIMEOUT_S), groups_err)

    def test_the_largest_fitting_timeout_is_accepted(self):
        self.build(
            "startup-time-post-layout",
            batch_sim.FLEET_JOB_CEILING_S - batch_sim.FLEET_JOB_OVERHEAD_S,
            enforce_job_ceiling=True,
        )

    def test_dry_run_requests_are_checked_too(self):
        """A `--dry-run` that printed an over-ceiling request would present it
        as a valid request to submit by hand."""
        with self.assertRaises(batch_sim.BatchError):
            self.build(
                "startup-time-post-layout",
                batch_sim.DEFAULT_BATCH_TIMEOUT_S,
                allow_step_requests=True,
                enforce_job_ceiling=True,
            )

    def test_pre_layout_path_keeps_its_own_budget(self):
        """Out of scope for #510: the pre-layout benches' 10 800 s default was
        measured from a ~6.4 ks corner (#320) and is not ceiling-enforced."""
        exp = cr.load_experiment(SIM_DIR / "psrr-dc")
        batch_sim.build_groups(
            exp, PIN, matrix(exp), BODY, SPICEINIT, self.tmp / "pre",
            batch_sim.DEFAULT_BATCH_TIMEOUT_S,
            capacity_wait_s=60, runner_version_check="enforce", poll_interval_s=30,
        )

    def test_job_bound_matches_klts_serial_formula(self):
        # klt: timeout_s x ceil(units / hosts) + overhead
        self.assertEqual(batch_sim.job_bound_s(15, 600), 600 * 5 + 120)
        self.assertEqual(batch_sim.job_bound_s(15, 600, 1), 600 * 15 + 120)
        self.assertEqual(batch_sim.job_bound_s(1, 10800), 10800 + 120)
        self.assertEqual(batch_sim.shard_hosts(15, 600), 3)


class PostLayoutBatchWiring(unittest.TestCase):
    """`run_post_layout_experiment()` under `--backend batch`, end to end with
    the layout inputs stubbed (issue #720). The dry-run preview is the shared
    printer's output and nothing else, and a real run hands
    `run_matrix_and_write_record()` the shared executor
    (`batch_sim.make_matrix_executor()`) wired to this path's own policy: the
    variant-resolved pin, the bench's gate slug and the job ceiling -- the
    arguments the private closure passed, so the record is unchanged.

    The runner resolves everything under its module-level `SIM_DIR` /
    `REPO_ROOT`, so the test stands a scratch tree in for them: the wrapped
    manifest is reached through a symlink, which keeps the record's
    repo-relative paths computable without writing under the real `sim/`.
    """

    SLUG = "psrr-dc-post-layout"
    WRAPPED = "psrr-dc"
    CLAIM_TAIL = "Measures the fixture claim against the routed layout."
    LAYOUT_PROVENANCE = {
        "layout_record_id": "20260101-000000-abcdef12",
        "layout_gds_source": {"kind": "fixture"},
        "layout_gds": "layout/fixture.gds",
        "parasitics_snapshot": {"source": "fixture"},
        "layout_lvs": {},
    }

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.sim = self.tmp / "sim"
        self.sim.mkdir()
        (self.sim / self.WRAPPED).symlink_to(SIM_DIR / self.WRAPPED, target_is_directory=True)
        shutil.copyfile(SIM_DIR / "spiceinit", self.sim / "spiceinit")
        self.here = self.sim / self.SLUG
        self.here.mkdir()
        self.pdk = SimpleNamespace(
            matches_pin=True, variant="sky130A", dir=self.tmp / "pdk" / "sky130A",
            installed_commit=PIN["open_pdks_commit"],
        )
        self.out = io.StringIO()
        self.captured = {}
        self.calls = []

        def fake_record(module, **kwargs):
            self.captured["module"] = module
            self.captured["kwargs"] = kwargs
            return {}, True

        def fake_execute(*args, **kwargs):
            self.calls.append((args, kwargs))
            return ([], [], {})

        for patcher in (
            mock.patch.object(plr, "SIM_DIR", self.sim),
            mock.patch.object(plr, "REPO_ROOT", self.tmp),
            mock.patch.object(plr, "shutil", SimpleNamespace(
                which=lambda name: f"/fixture/bin/{name}", copyfile=shutil.copyfile,
            )),
            mock.patch.object(plr, "build_extracted_body", lambda *a, **k: (BODY, self.LAYOUT_PROVENANCE)),
            mock.patch.object(cr, "resolve_pdk", lambda pin: self.pdk),
            mock.patch.object(cr, "git_state", lambda: {"sha": "abc1234", "branch": "t", "dirty": False}),
            mock.patch.object(cr, "tool_versions", lambda: {"ngspice": "fixture"}),
            mock.patch.object(cr, "first_line", lambda cmd: f"fixture {cmd[0]}"),
            mock.patch.object(sim_common, "run_matrix_and_write_record", fake_record),
            mock.patch.object(batch_sim, "execute", fake_execute),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def run_bench(self, argv):
        with contextlib.redirect_stdout(self.out):
            return plr.run_post_layout_experiment(
                cr, here=self.here, slug=self.SLUG, wrapped_experiment=self.WRAPPED,
                claim_tail=self.CLAIM_TAIL,
                argv=argv, temp_override=None, subset_reason="",
            )

    def run_dir(self):
        record_id = re.search(r"^record id\s+: (\S+)$", self.out.getvalue(), re.M).group(1)
        return self.sim / "build" / self.SLUG / record_id

    def test_dry_run_prints_the_shared_preview_and_writes_nothing_under_the_bench(self):
        seen = {}
        real = batch_sim.print_batch_dry_run

        def spy(groups):
            seen["groups"] = groups
            real(groups)

        with mock.patch.object(batch_sim, "print_batch_dry_run", spy):
            self.assertEqual(self.run_bench(["--backend", "batch", "--dry-run"]), 0)
        run_dir = self.run_dir()
        supplies = list(dict.fromkeys(c.supply_v for c in matrix(cr.load_experiment(self.sim / self.WRAPPED))))
        self.assertEqual(
            [g.request_path for g in seen["groups"]],
            [run_dir / "batch" / f"v{v:.2f}" / "request.json" for v in supplies],
        )
        # the dry-run request keeps this path's own gate and ceiling checks
        for g in seen["groups"]:
            self.assertEqual(g.request["backend"], "batch")
        _head, marker, preview = self.out.getvalue().partition("\n-- batch requests")
        self.assertTrue(marker)
        expected = io.StringIO()
        with contextlib.redirect_stdout(expected):
            real(seen["groups"])
        self.assertEqual(marker + preview, expected.getvalue())
        self.assertEqual(list(self.here.iterdir()), [])
        self.assertEqual(self.calls, [])
        self.assertNotIn("execute_matrix", self.captured)

    def test_a_real_run_hands_run_matrix_the_shared_executor_on_this_paths_inputs(self):
        self.assertEqual(self.run_bench(["--backend", "batch"]), 0)
        self.assertIs(self.captured["module"], cr)
        exp = cr.load_experiment(self.sim / self.WRAPPED)
        corners_dir = self.here / "corners" / self.run_dir().name
        self.assertEqual(self.calls, [])
        self.assertEqual(self.captured["kwargs"]["execute_matrix"](matrix(exp), corners_dir), ([], [], {}))
        self.assertEqual(self.calls, [((
            exp, {**PIN, "variant": "sky130A"}, self.pdk, matrix(exp), BODY, SPICEINIT,
            self.run_dir() / "batch", corners_dir, self.tmp,
            batch_sim.POST_LAYOUT_BATCH_TIMEOUT_S, cr.evaluate_measurements,
            {"ngspice": "fixture", "klt": "fixture klt"},
        ), {
            "capacity_wait_s": sim_common.DEFAULT_BATCH_CAPACITY_WAIT_S,
            "runner_version_check": sim_common.DEFAULT_BATCH_RUNNER_VERSION_CHECK,
            "gate_slug": self.SLUG, "enforce_job_ceiling": True,
        })])
        # the record still names the variant-resolved pin's unresolved twin
        self.assertEqual(self.captured["kwargs"]["pin"], PIN)
        self.assertEqual(self.captured["kwargs"]["args"].timeout, batch_sim.POST_LAYOUT_BATCH_TIMEOUT_S)

    def test_a_pdk_mismatch_is_refused_through_sim_common_with_the_short_hint(self) -> None:
        """Issue #803: the PDK-pin / ngspice precondition is
        `sim_common.check_pdk_and_ngspice()`, not a private copy -- the
        one-line `verbose=False` form this path always printed -- and it
        fires before the layout inputs or the wrapped manifest are read."""
        self.pdk.matches_pin = False
        self.pdk.installed_commit = "f" * 40
        with self.assertRaises(cr.HarnessError) as caught:
            self.run_bench(["--backend", "batch", "--dry-run"])
        self.assertEqual(
            str(caught.exception),
            f"installed PDK sky130A is open_pdks {'f' * 40}, but sim/pdk.json pins "
            f"{PIN['open_pdks_commit']} (use --allow-pdk-mismatch to override)",
        )
        self.assertEqual(self.captured, {})
        self.assertEqual(self.calls, [])

    def test_allow_pdk_mismatch_lets_the_same_run_proceed(self) -> None:
        self.pdk.matches_pin = False
        self.assertEqual(
            self.run_bench(["--backend", "batch", "--dry-run", "--allow-pdk-mismatch"]), 0
        )
        self.assertNotIn("execute_matrix", self.captured)

    def test_the_preconditions_and_the_main_dispatch_are_sim_commons(self) -> None:
        """`co_names` is the attribute names a function body references, so
        this fails the day the PDK/ngspice block or the `__main__` dispatch is
        spelled out again in the runner (same technique as
        `test_batch_cli_flags.MatrixRunnerDelegationTests`)."""
        self.assertIn(
            "check_pdk_and_ngspice", plr.run_post_layout_experiment.__code__.co_names
        )
        self.assertIn("run_cli", plr.main_wrapper.__code__.co_names)


class PostLayoutTestbenchSelection(unittest.TestCase):
    """Issue #942: the testbench an extracted run netlists is the selected
    manifest's own `schematic` -- what `build_extracted_body()` receives, what
    the record cites under `links.testbench`, and what its `provenance_source`
    sentence names -- for both manifest shapes. The runner takes no schematic
    argument, so a wrapper has nothing to hand it beside a manifest that was
    re-pointed.

    The seven real wrappers are driven through their own `run()`, the way
    their `__main__` dispatches, with the layout inputs stubbed and the
    runner's module-level `SIM_DIR` / `REPO_ROOT` stood in for by a scratch
    tree (the `PostLayoutBatchWiring` technique).
    """

    LAYOUT_PROVENANCE = {
        "layout_record_id": "20260101-000000-abcdef12",
        "layout_gds_source": {"kind": "fixture"},
        "layout_gds": "layout/fixture.gds",
        "parasitics_snapshot": {"source": "fixture"},
        "layout_lvs": {},
    }
    #: `provenance_source` up to the phrase that names the testbench.
    PROVENANCE_HEAD = (
        "layout/fixture.gds via `klt extract --parasitics` "
        "(layout record 20260101-000000-abcdef12), translated by "
        "sim/bin/post_layout_common.py, "
    )
    WRAPPED_TAIL = "wrapped over the unmodified "
    OWN_TAIL = "over this bench's own "

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.sim = self.tmp / "sim"
        self.sim.mkdir()
        shutil.copyfile(SIM_DIR / "spiceinit", self.sim / "spiceinit")
        self.pdk = SimpleNamespace(
            matches_pin=True, variant="sky130A", dir=self.tmp / "pdk" / "sky130A",
            installed_commit=PIN["open_pdks_commit"],
        )
        self.extract = mock.Mock(return_value=(BODY, self.LAYOUT_PROVENANCE))
        self.captured = {}

        def fake_record(module, **kwargs):
            self.captured.update(kwargs)
            return {}, True

        fixture_shutil = SimpleNamespace(
            which=lambda name: f"/fixture/bin/{name}", copyfile=shutil.copyfile,
        )
        for patcher in (
            mock.patch.object(plr, "SIM_DIR", self.sim),
            mock.patch.object(plr, "REPO_ROOT", self.tmp),
            # Both lookups: the runner's `klt` and sim_common's `ngspice`.
            mock.patch.object(plr, "shutil", fixture_shutil),
            mock.patch.object(sim_common, "shutil", fixture_shutil),
            mock.patch.object(plr, "build_extracted_body", self.extract),
            # the two own-manifest benches declare `requires_drawn_injector`
            mock.patch.object(plr, "require_layout_draws_injector", lambda slug: None),
            mock.patch.object(cr, "resolve_pdk", lambda pin: self.pdk),
            mock.patch.object(cr, "git_state", lambda: {"sha": "abc1234", "branch": "t", "dirty": False}),
            mock.patch.object(cr, "tool_versions", lambda: {"ngspice": "fixture"}),
            mock.patch.object(cr, "first_line", lambda cmd: f"fixture {cmd[0]}"),
            mock.patch.object(sim_common, "run_matrix_and_write_record", fake_record),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    @staticmethod
    def wrapper(slug: str):
        """The bench's own `sim/<slug>/run_*.py`, loaded as a module."""
        (path,) = (SIM_DIR / slug).glob("run_*.py")
        spec = importlib.util.spec_from_file_location(f"wrapper_{slug.replace('-', '_')}", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def run_bench(self, slug: str) -> int:
        with contextlib.redirect_stdout(io.StringIO()):
            return self.wrapper(slug).run([])

    def link_manifest(self, name: str) -> None:
        """Stand the real `sim/<name>/` in for the scratch tree's copy."""
        (self.sim / name).symlink_to(SIM_DIR / name, target_is_directory=True)

    def netlisted(self) -> str:
        """The repository-relative testbench the runner handed `build_extracted_body()`."""
        return self.extract.call_args.args[4]

    def assertTestbench(self, path: str, tail: str) -> None:
        self.assertEqual(self.netlisted(), path)
        self.assertEqual(self.captured["links"]["testbench"], path)
        provenance = self.captured["experiment_fields"]["provenance_source"]
        self.assertEqual(provenance, self.PROVENANCE_HEAD + tail + path)

    def test_a_wrapped_bench_netlists_and_cites_its_manifests_testbench(self):
        self.link_manifest("psrr-dc")
        self.assertEqual(self.run_bench("psrr-dc-post-layout"), 0)
        self.assertTestbench("sim/psrr-dc/testbench/tb_vref_psrr.sch", self.WRAPPED_TAIL)
        self.assertEqual(self.captured["links"]["manifest"], "sim/psrr-dc/experiment.json")

    def test_an_own_manifest_bench_netlists_and_cites_its_own_testbench(self):
        self.link_manifest("startup-ramp-post-layout")
        self.assertEqual(self.run_bench("startup-ramp-post-layout"), 0)
        self.assertTestbench(
            "sim/startup-ramp-post-layout/testbench/tb_startup_ramp_pl.sch", self.OWN_TAIL
        )
        self.assertEqual(
            self.captured["links"]["manifest"], "sim/startup-ramp-post-layout/experiment.json"
        )

    def test_every_bench_hands_over_the_testbench_its_manifest_resolves_to(self):
        """All seven manifests, resolved paths compared: what each wrapper's
        run hands `build_extracted_body()` resolves to its manifest's own
        `exp.schematic`, and the record cites the same path."""
        for slug, manifest in MANIFEST.items():
            with self.subTest(bench=slug):
                self.link_manifest(manifest)
                self.assertEqual(self.run_bench(slug), 0)
                exp = cr.load_experiment(SIM_DIR / manifest)
                handed = self.netlisted()
                self.assertEqual(handed, str(exp.schematic.relative_to(SIM_DIR.parent)))
                self.assertEqual((SIM_DIR.parent / handed).resolve(), exp.schematic)
                self.assertEqual(self.captured["links"]["testbench"], handed)
                self.assertTrue(
                    self.captured["experiment_fields"]["provenance_source"].endswith(handed)
                )

    def test_a_manifest_re_pointed_at_another_testbench_is_what_gets_netlisted(self):
        """The manifest is the only declaration left: re-pointing it at
        another existing testbench moves the netlisted file and the record
        with it, so nothing can stay behind on the old one."""
        manifest_dir = self.sim / "psrr-dc"
        (manifest_dir / "testbench").mkdir(parents=True)
        raw = json.loads((SIM_DIR / "psrr-dc" / "experiment.json").read_text())
        raw["schematic"] = "testbench/tb_repointed.sch"
        (manifest_dir / "experiment.json").write_text(json.dumps(raw))
        (manifest_dir / "testbench" / "tb_repointed.sch").write_text(
            "XBG VREF GDRV VDD 0 bandgap_core\n"
        )
        self.assertEqual(self.run_bench("psrr-dc-post-layout"), 0)
        self.assertTestbench("sim/psrr-dc/testbench/tb_repointed.sch", self.WRAPPED_TAIL)

    def test_every_bench_hands_the_extraction_mode_to_the_snapshot_resolver(self):
        """Issue #613: `--resistance-network` on any of the seven wrappers
        reaches `build_extracted_body()` as graph mode, so every bench given
        the flag resolves the same graph-derived snapshot; without it the
        historical star mode is handed over, unchanged."""
        for slug, manifest in MANIFEST.items():
            with self.subTest(bench=slug):
                self.link_manifest(manifest)
                self.extract.reset_mock()
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(self.wrapper(slug).run([]), 0)
                self.assertEqual(
                    self.extract.call_args.kwargs.get("extraction_mode"), "star"
                )
                self.extract.reset_mock()
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(self.wrapper(slug).run(["--resistance-network"]), 0)
                self.assertEqual(
                    self.extract.call_args.kwargs.get("extraction_mode"), "graph"
                )

    def test_the_record_names_the_graph_extraction_and_its_extractor(self):
        """A graph-mode record's `provenance_source` cites the pex extraction
        and the klt release that wrote the snapshot, not the star model, and
        its claim -- every manifest's claim names the star extraction it was
        written for -- says the same."""
        self.link_manifest("psrr-dc")
        provenance = dict(self.LAYOUT_PROVENANCE)
        provenance["parasitics_snapshot"] = {
            "source": "fixture", "extraction_mode": "graph", "klt_version": "0.10.1",
        }
        self.extract.return_value = (BODY, provenance)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(
                self.wrapper("psrr-dc-post-layout").run(["--resistance-network"]), 0
            )
        source = self.captured["experiment_fields"]["provenance_source"]
        self.assertIn(
            "layout/fixture.gds via `klt pex --extract-only --resistance-graph "
            "--resistance-network` (klt 0.10.1) (layout record 20260101-000000-abcdef12)",
            source,
        )
        self.assertNotIn("klt extract --parasitics", source)
        self.assertNotIn(
            "klt extract --parasitics", self.captured["experiment_fields"]["claim"]
        )
        self.assertIn("--resistance-network", self.captured["experiment_fields"]["claim"])
        # Star mode (the default) keeps the manifests' wording verbatim.
        self.assertEqual(self.run_bench("psrr-dc-post-layout"), 0)
        self.assertIn("klt extract --parasitics", self.captured["experiment_fields"]["claim"])


class ModuleBoundaryTest(unittest.TestCase):
    """Issue #803: the runner and its two runner-only imports left
    `post_layout_common.py`, so the extraction/translation layer's other
    consumers (`sim/pex-native/`, `scripts/ci/tests/test_mos_flavour.py`)
    no longer pull in `argparse` or `batch_sim` to reach it. Issue #816 put a
    leaf under it and made the layering one-way end to end:

        post_layout_spice  <-  post_layout_common  <-  post_layout_runner

    The AST checks see a module's own import statements only; the
    fresh-interpreter probes see what a sibling pulls in transitively."""

    @staticmethod
    def _imports(path: Path) -> set[str]:
        """Top-level names a module imports, from its own import statements."""
        imported = set()
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Import):
                imported |= {alias.name.split(".")[0] for alias in node.names}
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".")[0])
        return imported

    @staticmethod
    def _fresh_import_loads(module: str, *path_dirs: Path) -> set[str]:
        """Modules a FRESH interpreter has loaded after `import module` (with
        `path_dirs` prepended to `sys.path`): every `.py` stem under `sim/bin`,
        `sim/pex-native` and `scripts/ci` found in `sys.modules`."""
        roots = [str(SIM_DIR / "bin"), str(SIM_DIR / "pex-native"), str(SIM_DIR.parent / "scripts" / "ci")]
        probe = (
            "import sys\n"
            + "".join(f"sys.path.insert(0, {str(d)!r})\n" for d in path_dirs)
            + f"import {module}\n"
            "import pathlib\n"
            "names = {p.stem for r in %r for p in pathlib.Path(r).glob('*.py')}\n"
            "print(sorted(n for n in sys.modules if n in names))\n" % roots
        )
        out = subprocess.run(
            [sys.executable, "-c", probe], capture_output=True, text=True, check=True
        )
        return set(ast.literal_eval(out.stdout))

    def test_the_extraction_layer_imports_neither_argparse_nor_batch_sim(self) -> None:
        imported = self._imports(SIM_DIR / "bin" / "post_layout_common.py")
        self.assertNotIn("argparse", imported)
        self.assertNotIn("batch_sim", imported)
        self.assertNotIn("post_layout_runner", imported)

    def test_the_extraction_layer_no_longer_imports_mos_flavour_directly(self) -> None:
        """Issue #816: the gate's delegates moved to `post_layout_spice`, so
        the layout-record layer has no reason to import the shared gate."""
        imported = self._imports(SIM_DIR / "bin" / "post_layout_common.py")
        self.assertNotIn("mos_flavour", imported)

    def test_the_extraction_layer_does_not_import_the_sim_harness(self) -> None:
        """Issue #938: the snapshot resolver takes the caller's resolved
        open_pdks revision as a required keyword, so the layout-input layer
        no longer reaches into `sim_common` for the harness's `SOURCES`
        reader."""
        imported = self._imports(SIM_DIR / "bin" / "post_layout_common.py")
        self.assertNotIn("sim_common", imported)

    def test_the_extraction_layer_takes_exactly_the_spice_layers_seam(self) -> None:
        tree = ast.parse((SIM_DIR / "bin" / "post_layout_common.py").read_text())
        (seam,) = [
            node for node in tree.body if isinstance(node, ast.ImportFrom)
            and node.module == "post_layout_spice"
        ]
        self.assertEqual(
            sorted(alias.name for alias in seam.names),
            [
                "PostLayoutError",
                "bound_mos_wrapper_census",
                "build_core_wrapper",
                "check_parasitics_mos_flavour",
                "extract_subckt_block",
                "injector_cards",
                "injector_inventory",
                "parse_subckt_ports",
                "spice_device_class_census",
                "spice_parasitic_card_census",
                "strip_schematic_subckts",
                "translate_extracted_netlist",
            ],
        )

    def test_the_spice_leaf_imports_only_stdlib_and_the_shared_flavour_gate(self) -> None:
        self.assertEqual(
            self._imports(SIM_DIR / "bin" / "post_layout_spice.py"),
            {"__future__", "re", "sys", "pathlib", "mos_flavour"},
        )

    def test_the_runner_takes_exactly_the_extraction_layers_seam(self) -> None:
        tree = ast.parse((SIM_DIR / "bin" / "post_layout_runner.py").read_text())
        (seam,) = [
            node for node in tree.body if isinstance(node, ast.ImportFrom)
            and node.module == "post_layout_common"
        ]
        self.assertEqual(
            sorted(alias.name for alias in seam.names),
            [
                "EXTRACTION_MODE_GRAPH",
                "EXTRACTION_MODE_STAR",
                "PostLayoutError",
                "REPO_ROOT",
                "SIM_DIR",
                "build_extracted_body",
                "require_layout_draws_injector",
            ],
        )
        for name in ("parse_post_layout_args", "resolve_record_claim_and_title",
                     "check_claim_matches_lvs_verdict", "run_post_layout_experiment",
                     "main_wrapper"):
            self.assertIn(
                name, {n.name for n in tree.body if isinstance(n, ast.FunctionDef)}, name
            )

    def test_importing_the_spice_leaf_loads_no_layout_or_runner_module(self) -> None:
        """`import post_layout_spice` must load neither `post_layout_common`
        (layout records, artifact store, `klt extract --parasitics` snapshots)
        nor `post_layout_runner`, `sim_common`, `batch_sim` or
        `content_hash` -- only the shared flavour gate beside itself."""
        loaded = self._fresh_import_loads("post_layout_spice", SIM_DIR / "bin")
        self.assertEqual(loaded, {"post_layout_spice", "mos_flavour"})

    def test_importing_the_extraction_layer_loads_no_sim_harness_module(self) -> None:
        """`import post_layout_common` loads the SPICE leaf, the shared
        flavour gate and `content_hash` only -- not `sim_common`, nor the
        artifact-store and script-module helpers it pulls in (issue #938)."""
        loaded = self._fresh_import_loads("post_layout_common", SIM_DIR / "bin")
        self.assertEqual(
            loaded, {"post_layout_common", "post_layout_spice", "mos_flavour", "content_hash"}
        )

    def test_importing_measure_command_loads_neither_post_layout_module(self) -> None:
        """`sim/pex-native/measure_command.py` reaches the translator through
        `post_layout_spice` and the harness through `sim_common` directly, so
        the `klt pex --measure-command` hook no longer loads
        `post_layout_common` (or the runner) to translate a netlist."""
        loaded = self._fresh_import_loads(
            "measure_command", SIM_DIR / "bin", SIM_DIR / "pex-native"
        )
        self.assertNotIn("post_layout_common", loaded)
        self.assertNotIn("post_layout_runner", loaded)
        self.assertLessEqual(
            {"measure_command", "pexlib", "post_layout_spice", "mos_flavour",
             "sim_common", "batch_sim", "content_hash"},
            loaded,
        )

    def test_the_spice_leaf_owns_the_translator_and_nothing_layout_facing(self) -> None:
        import post_layout_spice

        for name in ("translate_extracted_netlist", "bound_mos_wrapper_census",
                     "check_parasitics_mos_flavour", "extract_subckt_block",
                     "parse_subckt_ports", "build_core_wrapper", "strip_schematic_subckts",
                     "injector_inventory", "injector_cards"):
            self.assertTrue(callable(getattr(post_layout_spice, name, None)), name)
        for name in ("resolve_latest_layout", "layout_record_lvs_status",
                     "resolve_parasitics_snapshot", "build_extracted_body",
                     "run_klt_extract_parasitics"):
            self.assertFalse(hasattr(post_layout_spice, name), name)

    def test_the_error_class_is_one_object_across_the_three_modules(self) -> None:
        """`post_layout_common` re-exports `post_layout_spice.PostLayoutError`
        and the runner re-exports it again, so an `except PostLayoutError`
        written against any of the three catches what the others raise."""
        import post_layout_common
        import post_layout_spice

        self.assertIs(post_layout_spice.PostLayoutError, post_layout_common.PostLayoutError)
        self.assertIs(post_layout_spice.PostLayoutError, plr.PostLayoutError)


if __name__ == "__main__":
    unittest.main()
