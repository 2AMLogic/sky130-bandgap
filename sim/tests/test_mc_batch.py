#!/usr/bin/env python3
"""Coverage for `sim/bin/mc_batch.py` -- the Monte Carlo layer on top of the
Spot-batch execution boundary (issue #808): one `klt sim` Monte Carlo
request per point, the flag block both Monte Carlo runners share, the
`--dry-run` short-circuit (`handle_mc_dry_run()`, moved here from
`mc_common.py` by issue #811) and the batch `--dry-run` printer. Until #808
this lived in `batch_sim.py`; it moved out along a one-way edge (`mc_batch`
-> `batch_sim`, never back), which `ModuleBoundary` below holds in place --
together with `mc_common.py`'s own freedom from the fleet code, which that
move completed.

What stays elsewhere, deliberately: the request shape each bench builds from
its committed netlist and the collector driven through hand-built klt
reports (`test_amp_offset_mc_batch.py`, `test_mc_untrimmed_batch.py` and
their `mc_batch_shared.py` mixins), and the generic shard budget
(`test_batch_sim.py::ShardCount`).

No fleet, no ngspice, no PDK needed.
"""

from __future__ import annotations

import argparse
import ast
import contextlib
import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

SIM_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SIM_DIR / "bin"))

import batch_sim  # noqa: E402
import mc_batch  # noqa: E402
import sim_common  # noqa: E402

PIN = json.loads((SIM_DIR / "pdk.json").read_text())

class MonteCarloGroupCeiling(unittest.TestCase):
    """`build_mc_group()` sizes `remote.hosts` from the sample count, and
    refuses a per-sample budget no split can bring under the fleet's whole-job
    ceiling -- before it writes anything (issue #528).

    An MC request's units are its `monte_carlo.n` draws, so the per-point
    budget the runners used locally is `n` times the bound klt enforces: at
    3600 s even one sample is over the ceiling, which is how three committed
    runs asked for 280 Spot hosts and lost ~175 shards each.
    """

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def build(self, timeout_s, samples=300, out=None, hosts=None):
        return mc_batch.build_mc_group(
            "mc-point", out or self.tmp, "* netlist\n", PIN, "tt_mm", 27.0, 3.3,
            samples, 20260803, [{"name": "vout", "expr": "v(vref)"}], "",
            timeout_s, capacity_wait_s=60, runner_version_check="enforce",
            poll_interval_s=30, hosts=hosts,
        )

    def test_sized_budget_shards_instead_of_one_host_per_sample(self):
        g = self.build(mc_batch.MC_BATCH_TIMEOUT_S)
        self.assertEqual(g.request["remote"]["hosts"], 1)
        self.assertEqual(g.request["monte_carlo"]["n"], 300)
        self.assertEqual(g.request["options"]["max_workers"], mc_batch.MC_JOB_WORKERS)
        self.assertEqual(
            g.request["batch"]["job_timeout_s"],
            mc_batch.mc_job_bound_s(300, mc_batch.MC_BATCH_TIMEOUT_S, 1),
        )
        self.assertLessEqual(g.request["batch"]["job_timeout_s"], batch_sim.FLEET_JOB_CEILING_S)

    def test_over_ceiling_budget_is_refused_naming_bound_ceiling_and_a_fit(self):
        for timeout_s in (3600, 7200, batch_sim.DEFAULT_BATCH_TIMEOUT_S):
            with self.subTest(timeout_s=timeout_s):
                with self.assertRaises(batch_sim.BatchError) as cm:
                    self.build(timeout_s)
                msg = str(cm.exception)
                self.assertIn("mc-point --timeout", msg)
                self.assertIn(f"{timeout_s + batch_sim.FLEET_JOB_OVERHEAD_S}s", msg)
                self.assertIn(f"{batch_sim.FLEET_JOB_CEILING_S}s", msg)
                self.assertIn("3480s", msg)

    def test_the_refusal_hint_names_the_mc_default_not_the_post_layout_one(self):
        with self.assertRaises(batch_sim.BatchError) as cm:
            self.build(3600)
        msg = str(cm.exception)
        self.assertIn(f"Monte Carlo batch default is {mc_batch.MC_BATCH_TIMEOUT_S}s", msg)
        self.assertNotIn("post-layout", msg)

    def test_nothing_is_written_when_the_budget_is_refused(self):
        out = self.tmp / "refused"
        with self.assertRaises(batch_sim.BatchError):
            self.build(3600, out=out)
        self.assertFalse(out.exists())

    def test_boundary_budget_is_accepted_and_one_second_over_is_not(self):
        limit = batch_sim.FLEET_JOB_CEILING_S - batch_sim.FLEET_JOB_OVERHEAD_S
        g = self.build(limit, out=self.tmp / "ok")
        self.assertEqual(g.request["remote"]["hosts"], 38)  # one round of 8 per job
        self.assertEqual(g.request["batch"]["job_timeout_s"], batch_sim.FLEET_JOB_CEILING_S)
        with self.assertRaises(batch_sim.BatchError):
            self.build(limit + 1, out=self.tmp / "no")

    def test_a_small_sample_count_is_sized_too(self):
        g = self.build(mc_batch.MC_BATCH_TIMEOUT_S, samples=20, out=self.tmp / "small")
        self.assertEqual(g.request["remote"]["hosts"], 1)

    def test_one_host_requests_automatic_sizing(self):
        g = self.build(90, samples=305, hosts=1)
        self.assertEqual(g.request["remote"]["hosts"], 2)
        self.assertEqual(g.request["batch"]["job_timeout_s"], 1920)

    def test_explicit_split_honors_requested_hosts(self):
        g = self.build(90, samples=300, hosts=2)
        self.assertEqual(g.request["remote"]["hosts"], 2)
        self.assertEqual(g.request["batch"]["job_timeout_s"], 1830)

    def test_explicit_split_refuses_first_sample_over_capacity_before_writing(self):
        g = self.build(90, samples=608, hosts=2)
        self.assertEqual(g.request["remote"]["hosts"], 2)
        self.assertEqual(g.request["batch"]["job_timeout_s"], 3540)

        out = self.tmp / "refused"
        with self.assertRaisesRegex(batch_sim.BatchError, r"3630s.*3600s"):
            self.build(90, samples=609, hosts=2, out=out)
        self.assertFalse(out.exists())


class MonteCarloCli(unittest.TestCase):
    """The command-line half both Monte Carlo runners share (issue #653):
    `add_mc_batch_args()` / `parse_mc_args()` for the flag block and the
    backend-dependent `--timeout` default, and `print_mc_batch_dry_run()` for
    the batch `--dry-run` output. Until they moved here, `run_amp_offset_mc.py`
    and `run_mc_untrimmed.py` each carried a byte-for-byte copy of both, so
    #528's `--timeout` wording and #544's `add_batch_args()` call each had to
    be edited twice.

    The oracle is the pre-#653 block rebuilt straight from the `sim_common`
    primitives the two runners used to call themselves, so a change to the
    wording fails here rather than silently in two benches' `--help`.
    """

    LOCAL_TIMEOUT_S = 7200

    def reference_parser(self, *, samples_default=300, local_timeout_s=LOCAL_TIMEOUT_S):
        """The block exactly as both runners spelled it before #653."""
        p = argparse.ArgumentParser(prog="run_mc.py", add_help=False)
        sim_common.add_common_args(
            p, timeout_default=None, samples_default=samples_default,
            timeout_help=(
                "ngspice timeout in seconds. Locally this bounds one point (the whole "
                f"`.control` loop over its samples; default {local_timeout_s}). With "
                "--backend batch it becomes the request's per-SAMPLE budget (default "
                f"{mc_batch.MC_BATCH_TIMEOUT_S}); a value whose per-shard job bound cannot "
                f"fit the fleet's whole-job ceiling ({batch_sim.FLEET_JOB_CEILING_S} s, i.e. "
                f"more than {batch_sim.FLEET_JOB_CEILING_S - batch_sim.FLEET_JOB_OVERHEAD_S} s "
                "per sample) is an error, not a warning"
            ),
        )
        sim_common.add_batch_args(
            p,
            backend_help=(
                "where the points run (default: local ngspice `.control` loops). 'batch' builds "
                "one `klt sim` Monte Carlo request per point for the Spot batch fleet, collects "
                "the per-sample reports and writes the normal record; `--dry-run` prints the "
                "requests instead. A submit/collect failure is an error -- it never falls back "
                "to a local run"
            ),
        )
        return p

    def block(self, *, samples_default=300, local_timeout_s=LOCAL_TIMEOUT_S):
        """The same block, as the shared helper registers it."""
        p = argparse.ArgumentParser(prog="run_mc.py", add_help=False)
        mc_batch.add_mc_batch_args(
            p, samples_default=samples_default, local_timeout_s=local_timeout_s
        )
        return p

    def parse(self, argv, *, p=None, local_timeout_s=LOCAL_TIMEOUT_S):
        return mc_batch.parse_mc_args(
            p or self.block(), argv, local_timeout_s=local_timeout_s
        )

    def test_help_is_the_pre_dedup_block_word_for_word(self):
        for samples_default in (300, 20):
            with self.subTest(samples_default=samples_default):
                self.assertEqual(
                    self.block(samples_default=samples_default).format_help(),
                    self.reference_parser(samples_default=samples_default).format_help(),
                )

    def test_both_shared_flags_are_registered_by_sim_common_not_copied(self):
        """Delegation, not a copy: `--batch-capacity-wait-s` and
        `--batch-runner-version-check` are declared in `sim_common` alone
        (`test_batch_cli_flags.NoHandRolledCopiesTests`), so the block must
        hand the caller's parser to both primitives, with the runners' text."""
        with mock.patch.object(sim_common, "add_common_args",
                               wraps=sim_common.add_common_args) as common, \
                mock.patch.object(sim_common, "add_batch_args",
                                  wraps=sim_common.add_batch_args) as batch:
            p = self.block()
        self.assertIs(common.call_args.args[0], p)
        self.assertIs(batch.call_args.args[0], p)
        reference = {a.dest: a for a in self.reference_parser()._actions}
        self.assertEqual(common.call_args.kwargs, {
            "timeout_default": None, "samples_default": 300,
            "timeout_help": reference["timeout"].help,
        })
        self.assertEqual(batch.call_args.kwargs, {"backend_help": reference["backend"].help})

    def test_the_timeout_help_names_the_benchs_own_local_default(self):
        for local_timeout_s in (3600, 7200):
            with self.subTest(local_timeout_s=local_timeout_s):
                text = " ".join(self.block(local_timeout_s=local_timeout_s).format_help().split())
                other = 7200 if local_timeout_s == 3600 else 3600
                # Anchored on the --timeout sentence: --batch-capacity-wait-s
                # also prints a "(default ...)" and its 3600 is not this one.
                self.assertIn(f"over its samples; default {local_timeout_s})", text)
                self.assertNotIn(f"over its samples; default {other})", text)
                self.assertIn(f"per-SAMPLE budget (default {mc_batch.MC_BATCH_TIMEOUT_S})", text)

    def test_defaults_are_what_both_runners_always_had(self):
        args = self.parse([])
        self.assertEqual(args.samples, 300)
        self.assertEqual(args.backend, "local")
        self.assertEqual(args.timeout, self.LOCAL_TIMEOUT_S)
        self.assertIsInstance(args.batch_capacity_wait_s, float)
        self.assertEqual(args.batch_runner_version_check, "enforce")
        self.assertEqual(
            (args.author, args.supersedes, args.allow_pdk_mismatch, args.dry_run),
            ("", "", False, False),
        )

    def test_timeout_default_follows_the_backend_and_an_explicit_value_wins(self):
        # Batch and local mean different things by --timeout (issue #528).
        self.assertEqual(self.parse(["--backend", "batch"]).timeout, mc_batch.MC_BATCH_TIMEOUT_S)
        self.assertEqual(self.parse(["--backend", "local"]).timeout, self.LOCAL_TIMEOUT_S)
        self.assertEqual(self.parse(["--timeout", "900"]).timeout, 900)
        self.assertEqual(self.parse(["--backend", "batch", "--timeout", "900"]).timeout, 900)

    def test_a_flag_added_between_the_block_and_the_parse_still_parses(self):
        # monte-carlo-untrimmed's shape: its own --batch-resume goes after the block.
        p = self.block()
        p.add_argument("--batch-resume", action="store_true")
        args = self.parse(["--backend", "batch", "--batch-resume"], p=p)
        self.assertIs(args.batch_resume, True)
        self.assertEqual(args.timeout, mc_batch.MC_BATCH_TIMEOUT_S)

    def mc_groups(self, out):
        """Two real MC requests, as a runner's `build_batch_groups()` hands
        them to the printer."""
        return [
            mc_batch.build_mc_group(
                label, out, "* netlist\n", PIN, "tt_mm", 27.0, 3.3, 300, seed,
                [{"name": "vout", "expr": "v(vref)"}], "", mc_batch.MC_BATCH_TIMEOUT_S,
                capacity_wait_s=60, runner_version_check="enforce", poll_interval_s=30,
            )
            for label, seed in (("tt_mm_27c_3.30v", 20260803), ("tt_mm_27c_3.30v_seed-b", 20260804))
        ]

    def test_dry_run_prints_the_list_then_the_first_request_then_the_notice(self):
        for slug in ("error-amp-offset-mc", "monte-carlo-untrimmed"):
            with self.subTest(slug=slug), tempfile.TemporaryDirectory() as tmp:
                first, second = self.mc_groups(Path(tmp))
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    mc_batch.print_mc_batch_dry_run([first, second], slug)
                self.assertEqual(out.getvalue(), (
                    "\n-- batch requests (one klt sim Monte Carlo request per point) --\n"
                    f"  {first.request_path}  (n=300 seed=20260803 vary=mismatch)\n"
                    f"  {second.request_path}  (n=300 seed=20260804 vary=mismatch)\n"
                    f"\n-- request for {first.label} --\n"
                    f"{first.request_path.read_text()}\n"
                    f"(dry run: nothing submitted, nothing written under sim/{slug}/)\n"
                ))

    def test_dry_run_writes_nothing(self):
        # The notice says nothing is written; hold the printer to it.
        with tempfile.TemporaryDirectory() as tmp:
            groups = self.mc_groups(Path(tmp))
            root = Path(tmp)
            before = {p: p.stat().st_mtime_ns for p in root.rglob("*")}
            with contextlib.redirect_stdout(io.StringIO()):
                mc_batch.print_mc_batch_dry_run(groups, "error-amp-offset-mc")
            after = {p: p.stat().st_mtime_ns for p in root.rglob("*")}
        self.assertEqual(after, before)


def _point(cid: str = "tt_mm_27c_3.30v", *, role: str = "mismatch") -> SimpleNamespace:
    return SimpleNamespace(
        corner_id=cid,
        section="tt_mm",
        temp_c=27.0,
        seed=20260803,
        samples=10,
        role=role,
        purpose="unit test point",
    )


class HandleMcDryRunTests(unittest.TestCase):
    """The `--dry-run` short-circuit both batch-capable runners share, which
    `mc_common.py` carried until issue #811 -- its one reason to import the
    fleet request/collection code -- and `mc_batch.py` carries now beside the
    printer it delegates to."""

    def test_returns_false_and_does_nothing_when_dry_run_is_false(self) -> None:
        args = SimpleNamespace(dry_run=False, backend="local")
        build_groups = mock.Mock()
        build_deck = mock.Mock()
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            handled = mc_batch.handle_mc_dry_run(
                args,
                slug="error-amp-offset-mc",
                pin={},
                pdk=SimpleNamespace(),
                body=[],
                points=[_point()],
                build_dir=Path("/tmp/unused"),
                build_batch_groups=build_groups,
                build_deck=build_deck,
                control_block=lambda p: ".control",
                deck_head_lines=8,
            )
        self.assertFalse(handled)
        build_groups.assert_not_called()
        build_deck.assert_not_called()
        self.assertEqual(buf.getvalue(), "")

    def test_batch_dry_run_builds_groups_and_delegates_to_shared_printer(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            req_path = tmp_path / "req.json"
            req_path.write_text('{"backend": "batch"}\n')
            group = SimpleNamespace(
                label="tt_mm_27c_3.30v",
                request_path=req_path,
                request={"monte_carlo": {"n": 10, "seed": 20260803, "vary": "mismatch"}},
            )
            seen = {}

            def fake_build_groups(pin, body, points, spiceinit, batch_dir, args):
                seen["pin"] = pin
                seen["body"] = body
                seen["points"] = points
                seen["spiceinit"] = spiceinit
                seen["batch_dir"] = batch_dir
                seen["args"] = args
                return [group]

            args = SimpleNamespace(dry_run=True, backend="batch")
            pts = [_point()]
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                handled = mc_batch.handle_mc_dry_run(
                    args,
                    slug="error-amp-offset-mc",
                    pin={"family": "sky130"},
                    pdk=SimpleNamespace(),
                    body=["* body"],
                    points=pts,
                    build_dir=tmp_path,
                    build_batch_groups=fake_build_groups,
                    build_deck=mock.Mock(side_effect=AssertionError("should not build local deck")),
                    control_block=mock.Mock(side_effect=AssertionError("should not build control")),
                    deck_head_lines=8,
                )
            self.assertTrue(handled)
            self.assertEqual(seen["batch_dir"], tmp_path / "batch")
            self.assertEqual(seen["spiceinit"], sim_common.SPICEINIT_FILE.read_text())
            out = buf.getvalue()
            self.assertIn("-- batch requests (one klt sim Monte Carlo request per point) --", out)
            self.assertIn("-- request for tt_mm_27c_3.30v --", out)
            self.assertIn("(dry run: nothing submitted, nothing written under sim/error-amp-offset-mc/)", out)

    def test_local_dry_run_preserves_deck_head_line_count(self) -> None:
        deck_lines = [f"* line {i}" for i in range(1, 15)]
        deck_text = "\n".join(deck_lines)
        for head_lines, slug in ((8, "error-amp-offset-mc"), (10, "monte-carlo-untrimmed")):
            with self.subTest(head_lines=head_lines, slug=slug):
                args = SimpleNamespace(dry_run=True, backend="local")
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    handled = mc_batch.handle_mc_dry_run(
                        args,
                        slug=slug,
                        pin={},
                        pdk=SimpleNamespace(),
                        body=[],
                        points=[_point()],
                        build_dir=Path("/tmp/unused"),
                        build_batch_groups=mock.Mock(side_effect=AssertionError("no batch")),
                        build_deck=lambda pdk, pt, body: deck_text,
                        control_block=lambda pt: ".control\nquit\n.endc",
                        deck_head_lines=head_lines,
                    )
                self.assertTrue(handled)
                expected = "\n".join([
                    "",
                    "-- deck head + control block for the first point --",
                    *deck_lines[:head_lines],
                    "...",
                    ".control",
                    "quit",
                    ".endc",
                    f"(dry run: nothing written under sim/{slug}/)",
                    "",
                ])
                self.assertEqual(buf.getvalue(), expected)


#: The Monte Carlo layer, whole: one constant and fifteen functions that
#: `batch_sim.py` carried until #808 and `mc_batch.py` carries now -- plus
#: `handle_mc_dry_run`, which `mc_common.py` carried until #811.
MC_SYMBOLS = (
    "MC_BATCH_TIMEOUT_S",
    "build_mc_group",
    "build_mc_batch_groups",
    "add_mc_batch_args",
    "parse_mc_args",
    "handle_mc_dry_run",
    "print_mc_batch_dry_run",
    "samples_from_report",
    "shard_loss",
    "record_tools",
    "samples_path",
    "collect_mc_batch",
    "is_batch",
    "seed_mechanism",
    "seed_label",
    "seed_convention",
)


class ModuleBoundary(unittest.TestCase):
    """The split is a one-way edge: `mc_batch` depends on `batch_sim` and
    `sim_common`, `mc_common` on `sim_common` alone, and `batch_sim` on
    neither it nor any other `sim/bin` sibling -- so the PVT-corner boundary
    stays importable without the Monte Carlo layer, the layer can never reach
    back into it (issue #808), and the local-only Monte Carlo consumers can
    import `mc_common` without the fleet code (issue #811). Before the split
    `batch_sim.py` was the one module every batch path went through, so an
    MC-only edit could still move the hash of a file the PVT and post-layout
    benches import."""

    @staticmethod
    def _sibling_imports(module_path: Path) -> set[str]:
        """The `sim/bin/*.py` modules `module_path` imports, by top-level name."""
        names: set[str] = set()
        for node in ast.walk(ast.parse(module_path.read_text())):
            if isinstance(node, ast.Import):
                names.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                names.add(node.module.split(".")[0])
        siblings = {p.stem for p in (SIM_DIR / "bin").glob("*.py")}
        return names & siblings

    def test_the_mc_layer_is_mc_batchs_and_gone_from_batch_sim(self):
        for name in MC_SYMBOLS:
            with self.subTest(name=name):
                self.assertTrue(hasattr(mc_batch, name), f"mc_batch.{name} is missing")
                self.assertFalse(hasattr(batch_sim, name), f"batch_sim.{name} survived the split")

    def test_batch_sim_imports_no_sim_bin_sibling(self):
        self.assertEqual(self._sibling_imports(SIM_DIR / "bin" / "batch_sim.py"), set())

    def test_mc_batch_imports_only_batch_sim_and_sim_common_from_sim_bin(self):
        self.assertEqual(
            self._sibling_imports(SIM_DIR / "bin" / "mc_batch.py"),
            {"batch_sim", "sim_common"},
        )

    def test_mc_common_imports_only_sim_common_from_sim_bin(self):
        # `import mc_batch` for `handle_mc_dry_run()` was the one edge, and it
        # defeated the isolation above: `mc_common` is what the local-only
        # consumers (`sim/pnp-mismatch`, `emit_klt_yield.py`,
        # `qualify_dr005.py`) import (issue #811).
        self.assertEqual(self._sibling_imports(SIM_DIR / "bin" / "mc_common.py"), {"sim_common"})

    @staticmethod
    def _fresh_import_loads(module: str, *path_dirs: Path) -> set[str]:
        """The `sim/bin` modules a FRESH interpreter has loaded after
        `import module` (with `path_dirs` prepended to `sys.path`). The AST
        checks see a module's own import statements only; a fleet module
        reached through a sibling shows up here and nowhere else."""
        probe = (
            "import sys\n"
            + "".join(f"sys.path.insert(0, {str(d)!r})\n" for d in path_dirs)
            + f"import {module}\n"
            "names = {p.stem for p in __import__('pathlib').Path(%r).glob('*.py')}\n"
            "print(sorted(n for n in sys.modules if n in names))\n" % str(SIM_DIR / "bin")
        )
        out = subprocess.run(
            [sys.executable, "-c", probe], capture_output=True, text=True, check=True
        )
        return set(ast.literal_eval(out.stdout))

    def test_importing_mc_common_loads_neither_mc_batch_nor_batch_sim(self):
        self.assertEqual(self._fresh_import_loads("mc_common", SIM_DIR / "bin"), {"mc_common", "sim_common"})


if __name__ == "__main__":
    unittest.main()
