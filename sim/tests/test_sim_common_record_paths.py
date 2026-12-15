#!/usr/bin/env python3
"""Coverage for `sim_common.check_record_paths()` (issue #932): the record-id
path construction and append-only overwrite guard shared by the two CLI
entry points -- `corner-run.py::main()` and
`post_layout_runner.run_post_layout_experiment()` -- which spelled it out
inline until #932, beside the `setup_record_paths()` the bespoke runners
have shared since #247/#248.

Why a second, broker-free entry: a bespoke runner publishes its evidence
before it writes its record, so `setup_record_paths()` probes the artifact
broker first and a missing broker costs nothing. The two entry points can
also run WITHOUT publishing -- the `--dry-run` preview, and the CI
`--no-record` liveness check `.github/workflows/pdk-smoke.yml` runs with no
broker at all -- so they take the guard without the probe. Three
implementations of one append-only policy was the drift this retired.

Properties pinned:

  * the guard alone: the six paths on an empty bench, nothing created, the
    optional-snapshot shape, and each of the four targets refused in order;
  * `setup_record_paths()` is that guard behind the broker preflight, in
    that order, for the bespoke callers -- unchanged;
  * both entry points reach the shared guard and never the broker-probing
    wrapper, and the refusal prose lives in one module;
  * each of the four collisions fails before netlisting (schematic) or
    extraction (post-layout), with nothing else written;
  * the paths handed to `run_matrix_and_write_record()` are unchanged;
  * the schematic `--no-record` path and both `--dry-run` previews run with
    the broker probe and the publisher forbidden;
  * the refusal is raised through the caller's `HarnessError`: never the
    class of a second loaded copy of `corner-run.py` (what `sim_common._cr()`
    execs when the real one runs as a script, #756), and run as a script the
    refusal is the one-line `corner-run: error:` exit, not a traceback.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

SIM_DIR = Path(__file__).resolve().parent.parent
REPO_DIR = SIM_DIR.parent
sys.path.insert(0, str(SIM_DIR / "bin"))
sys.path.insert(0, str(REPO_DIR / "scripts" / "ci"))

import post_layout_runner as plr  # noqa: E402
import sim_common  # noqa: E402
from script_module import load_script_module  # noqa: E402

cr = sim_common.load_corner_run()
PIN = json.loads((SIM_DIR / "pdk.json").read_text())
BODY = ["V1 VDD 0 'vsup'", "XBG VREF GDRV VDD 0 bandgap_core", ".subckt bandgap_core a b c d", ".ends"]

#: The refusal, after the colliding path.
REFUSAL = "already exists — sim/ is append-only, refusing to overwrite"
HOME = SIM_DIR / "bin" / "sim_common.py"

#: The four append-only targets, in the order the guard checks them.
TARGETS = ("record_md", "record_json", "snapshot", "corners_dir")

GIT_INFO = {"sha": "abc1234", "branch": "t", "dirty": False}

#: Directories of a committed bench that hold evidence; a scratch copy of
#: the bench starts without them.
EVIDENCE_DIRS = ("records", "corners", "netlist-snapshots")


class _FrozenDatetime(datetime):
    """`datetime` whose `now()` is fixed, so a runner mints a known id."""

    @classmethod
    def now(cls, tz=None):
        return datetime(2026, 1, 1, tzinfo=timezone.utc)


RECORD_ID = "20260101-000000-abc1234"


def targets(here: Path, record_id: str = RECORD_ID) -> dict[str, Path]:
    """The four append-only targets under a bench directory, in guard order."""
    return {
        "record_md": here / "records" / f"{record_id}.md",
        "record_json": here / "records" / f"{record_id}.json",
        "snapshot": here / "netlist-snapshots" / f"{record_id}.spice",
        "corners_dir": here / "corners" / record_id,
    }


def occupy(name: str, here: Path) -> Path:
    """Put prior evidence on target `name` under `here`; returns its path."""
    path = targets(here)[name]
    path.parent.mkdir(parents=True, exist_ok=True)
    if name == "corners_dir":
        path.mkdir()
        (path / "tt_27c_3.30v.log").write_text("prior evidence\n")
    else:
        path.write_text("prior evidence\n")
    return path


def listing(root: Path) -> list[str]:
    """Every path under `root`, directories marked with a trailing slash."""
    return sorted(str(p.relative_to(root)) + ("/" if p.is_dir() else "") for p in root.rglob("*"))


def forbidden(name: str):
    def refuse(*_args, **_kwargs):
        raise AssertionError(f"{name} must not be reached on this path")

    return refuse


def capture_record(captured: dict):
    """A stand-in for `run_matrix_and_write_record()` that keeps its keyword
    arguments, so the paths a runner hands the record writer can be checked."""

    def fake_record(module, **kwargs):
        captured["module"] = module
        captured.update(kwargs)
        return {}, True

    return fake_record


def second_copy_of_corner_run():
    """A second execution of `corner-run.py`: another module object, with
    another `HarnessError` class. That is what `sim_common._cr()` execs in a
    process where the real `corner-run.py` is running as `__main__` (#756).
    Registered under its own name, so the test can pop it again."""
    return load_script_module(sim_common.BIN_DIR / "corner-run.py", "corner_run_second_copy")


def scratch_bench(name: str, root: Path) -> Path:
    """A fresh scratch copy of `sim/<name>` without its evidence directories."""
    bench = root / "sim" / name
    shutil.rmtree(bench, ignore_errors=True)
    shutil.copytree(SIM_DIR / name, bench, ignore=shutil.ignore_patterns(*EVIDENCE_DIRS))
    return bench


def fake_pdk(root: Path) -> SimpleNamespace:
    """What `resolve_pdk()` returns for a PDK that matches the pin."""
    return SimpleNamespace(
        matches_pin=True, variant=PIN["variant"], dir=root / "pdk" / PIN["variant"],
        installed_commit=PIN["open_pdks_commit"], lib_file=root / "pdk" / PIN["variant"] / PIN["ngspice_lib"],
    )


# --------------------------------------------------------------------------
# the guard alone
# --------------------------------------------------------------------------


class ScratchBench(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.bench = self.root / "sim" / "benchx"
        self.bench.mkdir(parents=True)


class BrokerFreeBench(ScratchBench):
    """No broker and no publisher on any path: both are patched to fail the
    test if reached. (`KLT_ARTIFACT_BROKER` may well be set on a dispatch
    host, so an unstubbed `require_artifact_store()` that passes proves
    nothing.)"""

    def setUp(self) -> None:
        super().setUp()
        for name in ("require_artifact_store", "publish_corner_evidence"):
            patcher = mock.patch.object(sim_common, name, side_effect=forbidden(name))
            patcher.start()
            self.addCleanup(patcher.stop)


class CheckRecordPathsTests(BrokerFreeBench):
    def test_returns_the_six_paths_and_creates_nothing(self) -> None:
        self.assertEqual(
            sim_common.check_record_paths(self.bench, RECORD_ID),
            (
                self.bench / "records",
                self.bench / "netlist-snapshots",
                self.bench / "corners" / RECORD_ID,
                self.bench / "records" / f"{RECORD_ID}.md",
                self.bench / "records" / f"{RECORD_ID}.json",
                self.bench / "netlist-snapshots" / f"{RECORD_ID}.spice",
            ),
        )
        self.assertEqual(listing(self.bench), [])

    def test_without_a_snapshot_the_two_snapshot_paths_are_none_and_unguarded(self) -> None:
        occupy("snapshot", self.bench)
        self.assertEqual(
            sim_common.check_record_paths(self.bench, RECORD_ID, with_snapshot=False),
            (
                self.bench / "records",
                None,
                self.bench / "corners" / RECORD_ID,
                self.bench / "records" / f"{RECORD_ID}.md",
                self.bench / "records" / f"{RECORD_ID}.json",
                None,
            ),
        )

    def test_each_of_the_four_targets_is_refused_by_name(self) -> None:
        for name in TARGETS:
            with self.subTest(target=name):
                bench = self.root / "sim" / f"benchx-{name}"
                bench.mkdir()
                path = occupy(name, bench)
                before = listing(bench)
                with self.assertRaises(cr.HarnessError) as caught:
                    sim_common.check_record_paths(bench, RECORD_ID)
                self.assertEqual(str(caught.exception), f"{path} {REFUSAL}")
                self.assertEqual(listing(bench), before)

    def test_the_targets_are_checked_in_order_so_the_first_collision_is_named(self) -> None:
        for first in range(len(TARGETS)):
            with self.subTest(first_standing=TARGETS[first]):
                bench = self.root / "sim" / f"benchx-order-{first}"
                bench.mkdir()
                path = occupy(TARGETS[first], bench)
                for name in TARGETS[first + 1:]:
                    occupy(name, bench)
                with self.assertRaises(cr.HarnessError) as caught:
                    sim_common.check_record_paths(bench, RECORD_ID)
                self.assertEqual(str(caught.exception), f"{path} {REFUSAL}")

    def test_the_default_error_is_the_shared_corner_run_class(self) -> None:
        occupy("record_json", self.bench)
        with self.assertRaises(cr.HarnessError):
            sim_common.check_record_paths(self.bench, RECORD_ID)

    def test_error_selects_the_class_raised_without_consulting_a_loaded_copy(self) -> None:
        class Own(RuntimeError):
            pass

        path = occupy("corners_dir", self.bench)
        with mock.patch.object(sim_common, "_cr", side_effect=AssertionError("_cr() consulted")):
            with self.assertRaises(Own) as caught:
                sim_common.check_record_paths(self.bench, RECORD_ID, error=Own)
        self.assertEqual(str(caught.exception), f"{path} {REFUSAL}")


class SetupRecordPathsTests(ScratchBench):
    """The bespoke runners' entry is unchanged: broker probe first, then the
    shared guard, whose result it returns as is."""

    def probe_and_guard(self):
        """The broker probe stubbed and the shared guard wrapped (so the real
        one runs and its calls are seen); returns `(probe, guard)`."""
        probe = mock.patch.object(sim_common, "require_artifact_store")
        guard = mock.patch.object(sim_common, "check_record_paths", wraps=sim_common.check_record_paths)
        started = probe.start(), guard.start()
        self.addCleanup(probe.stop)
        self.addCleanup(guard.stop)
        return started

    def test_a_missing_broker_is_refused_before_any_path_is_checked(self) -> None:
        occupy("record_md", self.bench)
        with mock.patch.object(
            sim_common, "require_artifact_store", side_effect=sim_common.EvidenceStoreError("no broker")
        ), mock.patch.object(sim_common, "check_record_paths") as guard:
            with self.assertRaises(cr.HarnessError) as caught:
                sim_common.setup_record_paths(self.bench, RECORD_ID)
        self.assertEqual(str(caught.exception), "no broker")
        self.assertIsInstance(caught.exception.__cause__, sim_common.EvidenceStoreError)
        guard.assert_not_called()

    def test_with_a_broker_it_is_the_shared_guard_with_the_shared_class(self) -> None:
        probe, guard = self.probe_and_guard()
        result = sim_common.setup_record_paths(self.bench, RECORD_ID)
        probe.assert_called_once_with()
        guard.assert_called_once_with(self.bench, RECORD_ID, with_snapshot=True, error=cr.HarnessError)
        self.assertEqual(result, sim_common.check_record_paths(self.bench, RECORD_ID))

    def test_the_snapshot_choice_is_passed_through(self) -> None:
        occupy("snapshot", self.bench)
        _probe, guard = self.probe_and_guard()
        result = sim_common.setup_record_paths(self.bench, RECORD_ID, with_snapshot=False)
        guard.assert_called_once_with(self.bench, RECORD_ID, with_snapshot=False, error=cr.HarnessError)
        self.assertEqual((result[1], result[5]), (None, None))


class BothEntryPointsReachItTests(unittest.TestCase):
    """`co_names` is the attribute names a function body references, so each
    assertion fails the day an entry point spells the block out again (same
    technique as `test_post_layout_batch.PostLayoutBatchWiring`)."""

    MAINS = (("corner-run.py", cr.main), ("post_layout_runner.py", plr.run_post_layout_experiment))

    def test_both_mains_call_the_shared_guard(self) -> None:
        for name, main in self.MAINS:
            with self.subTest(runner=name):
                self.assertIn("check_record_paths", main.__code__.co_names)

    def test_neither_main_takes_the_broker_probing_wrapper(self) -> None:
        for name, main in self.MAINS:
            with self.subTest(runner=name):
                self.assertNotIn("setup_record_paths", main.__code__.co_names)
                self.assertNotIn("require_artifact_store", main.__code__.co_names)

    def test_the_refusal_prose_lives_only_in_sim_common(self) -> None:
        offenders = [
            str(path.relative_to(SIM_DIR))
            for path in sorted(SIM_DIR.rglob("*.py"))
            if path != HOME and path.parent != SIM_DIR / "tests" and REFUSAL in path.read_text()
        ]
        self.assertEqual(offenders, [])
        self.assertIn(REFUSAL, HOME.read_text())


# --------------------------------------------------------------------------
# corner-run.py, the schematic entry point
# --------------------------------------------------------------------------

FIXTURE_NETLIST = "* fixture netlist\nV1 VDD 0 'vsup'\nXBG VREF GDRV VDD 0 bandgap_core\n.end\n"
QUICK_IDS = ["tt_27c_3.30v", "ss_-40c_2.97v", "ff_125c_3.63v"]


class SchematicRunnerTests(BrokerFreeBench):
    """`corner-run.py::main()` against a scratch copy of `sim/pdk-smoke` (the
    bench the CI liveness check runs), with PDK resolution and netlisting
    stubbed and the record id frozen. The runner resolves everything under
    its module-level `REPO_ROOT` / `BUILD_DIR`, so both point at the scratch
    tree and nothing is ever written inside the real `sim/`."""

    EXP = "pdk-smoke"
    PREVIEW = ["--quick", "--dry-run", "--subset-reason", "harness preview"]

    def setUp(self) -> None:
        super().setUp()
        self.build = self.root / "build"
        self.out = io.StringIO()
        self.netlist = mock.Mock(side_effect=self.fake_netlist)
        for patcher in (
            mock.patch.object(cr, "REPO_ROOT", self.root),
            mock.patch.object(cr, "BUILD_DIR", self.build),
            mock.patch.object(cr, "resolve_pdk", lambda pin: fake_pdk(self.root)),
            mock.patch.object(cr, "git_state", lambda: dict(GIT_INFO)),
            mock.patch.object(cr, "datetime", _FrozenDatetime),
            mock.patch.object(cr, "netlist_with_xschem", self.netlist),
            mock.patch.object(cr, "tool_versions", lambda: {"ngspice": "fixture"}),
            mock.patch.object(cr, "first_line", lambda cmd: f"fixture {cmd[0]}"),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.fresh_experiment()

    def fresh_experiment(self) -> None:
        self.exp_dir = scratch_bench(self.EXP, self.root)

    def fake_netlist(self, schematic, out_dir, _pdk):
        produced = out_dir / (schematic.stem + ".spice")
        produced.write_text(FIXTURE_NETLIST)
        return produced

    def run_main(self, argv):
        with contextlib.redirect_stdout(self.out):
            return cr.main([str(self.exp_dir), *argv])

    def test_each_collision_fails_before_netlisting(self) -> None:
        for name in TARGETS:
            with self.subTest(target=name):
                self.fresh_experiment()
                path = occupy(name, self.exp_dir)
                before = listing(self.exp_dir)
                with self.assertRaises(cr.HarnessError) as caught:
                    self.run_main(self.PREVIEW)
                self.assertEqual(str(caught.exception), f"{path} {REFUSAL}")
                self.netlist.assert_not_called()
                self.assertFalse(self.build.exists())
                self.assertEqual(listing(self.exp_dir), before)

    def test_the_dry_run_preview_needs_no_broker(self) -> None:
        before = listing(self.exp_dir)
        self.assertEqual(self.run_main(self.PREVIEW), 0)
        self.assertIn("(dry run: nothing written under sim/<experiment>/)", self.out.getvalue())
        self.assertEqual(listing(self.exp_dir), before)

    def test_no_record_runs_the_corners_and_needs_no_broker(self) -> None:
        """The `.github/workflows/pdk-smoke.yml` invocation. Only ngspice is
        faked, so the real corner loop, measurement limits and spread check
        all run, and the run ends through the `--no-record` short-circuit."""
        decks: list[str] = []

        def fake_ngspice(cmd, cwd, timeout):
            decks.append(cmd[-1])
            vgs = 0.8 + 0.1 * len(decks)
            return f"meas_vgs = {vgs:.6e}\nmeas_isup = 1.0e-05\n", "", 0, False

        with mock.patch.object(sim_common, "_invoke_ngspice", fake_ngspice):
            rc = self.run_main(
                ["--quick", "--no-record", "--subset-reason", "CI liveness check (not a spec claim)"]
            )
        self.assertEqual(rc, 0)
        self.assertEqual(decks, [f"{corner}.deck.spice" for corner in QUICK_IDS])
        self.assertEqual(
            self.out.getvalue().splitlines()[-2:],
            ["no-record: liveness check only -- nothing published, no record written", "overall : PASS"],
        )
        self.assertEqual(listing(self.exp_dir), sorted([
            "corners/",
            f"corners/{RECORD_ID}/",
            *[f"corners/{RECORD_ID}/{corner}.log" for corner in QUICK_IDS],
            "experiment.json",
            "testbench/",
            "testbench/tb_pdk_smoke.sch",
        ]))
        self.assertTrue((self.build / self.EXP / RECORD_ID).is_dir())

    def test_the_record_writer_gets_the_paths_it_always_got(self) -> None:
        captured: dict = {}
        with mock.patch.object(sim_common, "run_matrix_and_write_record", capture_record(captured)):
            self.assertEqual(self.run_main(["--quick", "--subset-reason", "preview"]), 0)
        paths = targets(self.exp_dir)
        self.assertIs(captured["module"], cr)
        self.assertEqual(captured["record_id"], RECORD_ID)
        self.assertEqual(captured["records_dir"], self.exp_dir / "records")
        for name in ("corners_dir", "record_md", "record_json", "snapshot"):
            self.assertEqual(captured[name], paths[name], name)

    def test_the_refusal_is_the_runners_own_class_whatever_sim_common_would_load(self) -> None:
        """`except` matches by identity, and run as a script this module's
        `HarnessError` is not the class `sim_common._cr()` would exec (#756).
        With `_cr()` handing back just such a second copy, a collision must
        still raise the runner's own class -- without consulting `_cr()`."""
        other = second_copy_of_corner_run()
        self.addCleanup(sys.modules.pop, "corner_run_second_copy", None)
        path = occupy("record_md", self.exp_dir)
        with mock.patch.object(sim_common, "_cr", return_value=other) as loader:
            with self.assertRaises(cr.HarnessError) as caught:
                self.run_main(self.PREVIEW)
        loader.assert_not_called()
        self.assertNotIsInstance(caught.exception, other.HarnessError)
        self.assertEqual(str(caught.exception), f"{path} {REFUSAL}")


# --------------------------------------------------------------------------
# post_layout_runner.py, the extracted-netlist entry point
# --------------------------------------------------------------------------


class PostLayoutRunnerTests(BrokerFreeBench):
    """`run_post_layout_experiment()` with the layout inputs stubbed, the way
    `test_post_layout_batch.PostLayoutBatchWiring` stands a scratch tree in
    for the runner's module-level `SIM_DIR` / `REPO_ROOT`."""

    SLUG = "psrr-dc-post-layout"
    WRAPPED = "psrr-dc"
    WRAPPED_SCHEMATIC = "sim/psrr-dc/testbench/tb_vref_psrr.sch"
    CLAIM_TAIL = "Measures the fixture claim against the routed layout."
    LAYOUT_PROVENANCE = {
        "layout_record_id": "20260101-000000-abcdef12",
        "layout_gds_source": {"kind": "fixture"},
        "layout_gds": "layout/fixture.gds",
        "parasitics_snapshot": {"source": "fixture"},
        "layout_lvs": {},
    }

    def setUp(self) -> None:
        super().setUp()
        self.sim = self.root / "sim"
        (self.sim / self.WRAPPED).symlink_to(SIM_DIR / self.WRAPPED, target_is_directory=True)
        shutil.copyfile(SIM_DIR / "spiceinit", self.sim / "spiceinit")
        self.here = self.sim / self.SLUG
        self.here.mkdir()
        self.out = io.StringIO()
        self.extract = mock.Mock(return_value=(BODY, self.LAYOUT_PROVENANCE))
        fixture_shutil = SimpleNamespace(
            which=lambda name: f"/fixture/bin/{name}", copyfile=shutil.copyfile,
        )
        for patcher in (
            mock.patch.object(plr, "SIM_DIR", self.sim),
            mock.patch.object(plr, "REPO_ROOT", self.root),
            # Both lookups: the runner's `klt` and sim_common's `ngspice`
            # (`check_pdk_and_ngspice`) -- the headless CI host has neither.
            mock.patch.object(plr, "shutil", fixture_shutil),
            mock.patch.object(sim_common, "shutil", fixture_shutil),
            mock.patch.object(plr, "build_extracted_body", self.extract),
            mock.patch.object(cr, "resolve_pdk", lambda pin: fake_pdk(self.root)),
            mock.patch.object(cr, "git_state", lambda: dict(GIT_INFO)),
            mock.patch.object(cr, "tool_versions", lambda: {"ngspice": "fixture"}),
            mock.patch.object(cr, "first_line", lambda cmd: f"fixture {cmd[0]}"),
            mock.patch.object(sim_common, "datetime", _FrozenDatetime),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def run_bench(self, argv):
        with contextlib.redirect_stdout(self.out):
            return plr.run_post_layout_experiment(
                cr, here=self.here, slug=self.SLUG, wrapped_experiment=self.WRAPPED,
                wrapped_schematic=self.WRAPPED_SCHEMATIC, claim_tail=self.CLAIM_TAIL,
                argv=argv, temp_override=None, subset_reason="",
            )

    def fresh_bench(self) -> None:
        shutil.rmtree(self.here)
        self.here.mkdir()

    def test_each_collision_fails_before_extraction(self) -> None:
        for name in TARGETS:
            with self.subTest(target=name):
                self.fresh_bench()
                path = occupy(name, self.here)
                before = listing(self.here)
                with self.assertRaises(cr.HarnessError) as caught:
                    self.run_bench(["--dry-run"])
                self.assertEqual(str(caught.exception), f"{path} {REFUSAL}")
                self.extract.assert_not_called()
                self.assertFalse((self.sim / "build").exists())
                self.assertEqual(listing(self.here), before)

    def test_the_dry_run_preview_needs_no_broker(self) -> None:
        before = listing(self.here)
        self.assertEqual(self.run_bench(["--dry-run"]), 0)
        self.assertIn("(dry run: nothing written under sim/)", self.out.getvalue())
        self.assertEqual(listing(self.here), before)

    def test_the_record_writer_gets_the_paths_it_always_got(self) -> None:
        captured: dict = {}
        with mock.patch.object(sim_common, "run_matrix_and_write_record", capture_record(captured)):
            self.assertEqual(self.run_bench([]), 0)
        paths = targets(self.here)
        self.assertIs(captured["module"], cr)
        self.assertEqual(captured["record_id"], RECORD_ID)
        self.assertEqual(captured["records_dir"], self.here / "records")
        for name in ("corners_dir", "record_md", "record_json", "snapshot"):
            self.assertEqual(captured[name], paths[name], name)

    def test_the_refusal_is_the_runners_own_class_whatever_sim_common_would_load(self) -> None:
        """Same identity question as the schematic runner's. Here `_cr()` is
        on the path anyway -- `check_pdk_and_ngspice()` resolves the PDK
        through it -- so the second copy gets the stub the real one got, and
        the assertion is about the refusal's class alone."""
        other = second_copy_of_corner_run()
        self.addCleanup(sys.modules.pop, "corner_run_second_copy", None)
        path = occupy("record_md", self.here)
        with mock.patch.object(other, "resolve_pdk", lambda pin: fake_pdk(self.root)), \
                mock.patch.object(sim_common, "_cr", return_value=other):
            with self.assertRaises(cr.HarnessError) as caught:
                self.run_bench(["--dry-run"])
        self.assertNotIsInstance(caught.exception, other.HarnessError)
        self.assertEqual(str(caught.exception), f"{path} {REFUSAL}")


# --------------------------------------------------------------------------
# corner-run.py run as a script
# --------------------------------------------------------------------------


class RunAsScriptTests(unittest.TestCase):
    """`.github/workflows/pdk-smoke.yml` runs `python3 sim/bin/corner-run.py`,
    where `__main__.HarnessError` is not the class `sim_common._cr()` would
    exec (#756): a refusal raised through the latter escapes the `__main__`
    handler as a traceback. The script is run as `__main__` through `runpy`
    in a fresh interpreter against a pinned fake PDK, and the collision is
    planted through the only seam a script run offers -- the shared guard,
    wrapped to occupy the Markdown record it is about to check and then
    called for real."""

    def test_the_refusal_is_one_error_line_and_exit_status_1(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        exp_dir = scratch_bench("pdk-smoke", root)
        pdk_dir = root / "pdk" / PIN["variant"]
        pdk_dir.joinpath(PIN["ngspice_lib"]).parent.mkdir(parents=True)
        pdk_dir.joinpath(PIN["ngspice_lib"]).write_text("* fixture model library\n")
        pdk_dir.joinpath("SOURCES").write_text(f"open_pdks {PIN['open_pdks_commit']}\n")
        driver = root / "as_script.py"
        driver.write_text(textwrap.dedent(f"""\
            import runpy, sys
            sys.path.insert(0, {str(sim_common.BIN_DIR)!r})
            import sim_common
            real = sim_common.check_record_paths
            def collide(here, record_id, **kwargs):
                (here / "records").mkdir(parents=True, exist_ok=True)
                (here / "records" / (record_id + ".md")).write_text("prior evidence\\n")
                return real(here, record_id, **kwargs)
            sim_common.check_record_paths = collide
            sys.argv = ["corner-run.py", {str(exp_dir)!r}, "--quick", "--subset-reason", "liveness"]
            runpy.run_path({str(sim_common.BIN_DIR / "corner-run.py")!r}, run_name="__main__")
            """))
        env = {
            "PATH": os.environ.get("PATH", ""),
            "HOME": os.environ.get("HOME", ""),
            "PDK_ROOT": str(root / "pdk"),
            "COLUMNS": "100",
        }
        proc = subprocess.run(
            [sys.executable, str(driver)], capture_output=True, text=True, timeout=120,
            stdin=subprocess.DEVNULL, env=env,
        )
        (record_md,) = (exp_dir / "records").iterdir()
        self.assertEqual(proc.returncode, 1, proc.stderr)
        self.assertEqual(proc.stdout, "")
        self.assertEqual(proc.stderr, f"corner-run: error: {record_md} {REFUSAL}\n")


if __name__ == "__main__":
    unittest.main()
