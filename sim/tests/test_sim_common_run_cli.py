#!/usr/bin/env python3
"""Unit coverage for `sim_common.py::run_cli()` (issue #753).

`run_cli()` is the one `if __name__ == "__main__"` dispatch eight runners
hand-rolled byte-identically until #753 (`corner-run.py` plus the seven
`sim/*/run_*.py` benches whose `main()` raises `cr.HarnessError`), and that
`mc_common.run_cli()` now delegates to. Every copy did the same three things:
`sys.exit(main(sys.argv[1:]))`, turn a `HarnessError` into
`<prog>: error: <msg>` on stderr with exit code 1, and let everything else
(`--help`'s `SystemExit`, a genuine bug) propagate untouched.

Properties pinned:

  * the exit code is whatever `main` returns, passed through `sys.exit`;
  * `argv=None` means `sys.argv[1:]`; an explicit `argv` is handed over as is;
  * a `HarnessError` prints `<prog>: error: <msg>` on stderr (no `prog`, no
    prefix -- what the Monte Carlo runners print) and exits 1; stdout stays
    empty and non-`HarnessError` exceptions are not intercepted;
  * the class that is caught is the caller's. Python matches `except` by class
    identity, and a script run as `__main__` owns a *different*
    `HarnessError` object than the copy `sim_common._cr()` loads under
    `corner_run` (the #267 contract), so `corner-run.py` passes its own class
    through `error=`. The default is the shared `corner_run` copy's class,
    which is what the other seven runners and `mc_common` raise.
"""

from __future__ import annotations

import contextlib
import io
import sys
import unittest
from pathlib import Path
from unittest import mock

SIM_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SIM_DIR / "bin"))
sys.path.insert(0, str(SIM_DIR.parent / "scripts" / "ci"))

import mc_common  # noqa: E402
import sim_common  # noqa: E402
from script_module import load_script_module  # noqa: E402

cr = sim_common.load_corner_run()


def run_cli(*args, **kwargs):
    """`sim_common.run_cli()` with stdout/stderr captured; returns
    (code, stdout, stderr).

    `code` is the `SystemExit` status (`None` when `main` returned `None`,
    i.e. exit status 0). Anything that is not a `SystemExit` propagates
    out of this helper untouched, so a test can `assertRaises` on it."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            sim_common.run_cli(*args, **kwargs)
        except SystemExit as exit_:
            return exit_.code, out.getvalue(), err.getvalue()
    return None, out.getvalue(), err.getvalue()


class ExitCodePassthroughTests(unittest.TestCase):
    def test_returns_main_exit_code_through_sys_exit(self) -> None:
        for code in (0, 2, 3):
            with self.subTest(code=code):
                self.assertEqual(run_cli(lambda argv: code, [])[0], code)

    def test_main_returning_none_exits_with_status_zero(self) -> None:
        code, _, _ = run_cli(lambda argv: None, [])
        self.assertIsNone(code)

    def test_system_exit_raised_by_main_propagates_untouched(self) -> None:
        # argparse's `--help` / usage error path: `SystemExit` is a
        # `BaseException`, never mistaken for a `HarnessError`.
        def main(argv):
            raise SystemExit(3)

        code, out, err = run_cli(main, [])
        self.assertEqual(code, 3)
        self.assertEqual((out, err), ("", ""))

    def test_non_harness_exception_propagates_unchanged(self) -> None:
        # A genuine bug must still surface as a traceback, not be flattened
        # into an operator-facing `error:` line.
        def main(argv):
            raise ValueError("not a harness problem")

        with self.assertRaises(ValueError):
            sim_common.run_cli(main, [])

    def test_prints_nothing_itself_on_success(self) -> None:
        code, out, err = run_cli(lambda argv: 0, [])
        self.assertEqual((code, out, err), (0, "", ""))


class ArgvTests(unittest.TestCase):
    def test_explicit_argv_is_handed_to_main_as_is(self) -> None:
        main = mock.Mock(return_value=0)
        run_cli(main, ["--quick", "sim/pdk-smoke"])
        main.assert_called_once_with(["--quick", "sim/pdk-smoke"])

    def test_none_means_sys_argv_without_the_program_name(self) -> None:
        main = mock.Mock(return_value=0)
        with mock.patch.object(sys, "argv", ["corner-run.py", "--print-env", "x"]):
            run_cli(main)
        main.assert_called_once_with(["--print-env", "x"])

    def test_none_with_a_bare_invocation_is_an_empty_argv(self) -> None:
        main = mock.Mock(return_value=0)
        with mock.patch.object(sys, "argv", ["run_trim_sweep.py"]):
            run_cli(main, None)
        main.assert_called_once_with([])

    def test_empty_list_argv_is_not_replaced_by_sys_argv(self) -> None:
        main = mock.Mock(return_value=0)
        with mock.patch.object(sys, "argv", ["prog", "--flag"]):
            run_cli(main, [])
        main.assert_called_once_with([])


class HarnessErrorTests(unittest.TestCase):
    def raising(self, exc: BaseException, argv=None, **kwargs):
        def main(argv_):
            raise exc

        return run_cli(main, argv, **kwargs)

    def test_without_prog_the_line_has_no_prefix(self) -> None:
        # The Monte Carlo runners' wording (`mc_common.run_cli`).
        code, out, err = self.raising(cr.HarnessError("bad input"))
        self.assertEqual(code, 1)
        self.assertEqual(out, "")
        self.assertEqual(err, "error: bad input\n")

    def test_prog_prefixes_the_line(self) -> None:
        code, out, err = self.raising(
            cr.HarnessError("--jobs is a local-concurrency flag"), prog="corner-run"
        )
        self.assertEqual(code, 1)
        self.assertEqual(out, "")
        self.assertEqual(err, "corner-run: error: --jobs is a local-concurrency flag\n")

    def test_prog_may_be_a_file_name(self) -> None:
        # The two PSRR injector benches prefix with their `SCRIPT` constant,
        # which carries the `.py` suffix; the prefix is never normalised.
        _, _, err = self.raising(cr.HarnessError("x"), prog="run_psrr_injector_attribution.py")
        self.assertEqual(err, "run_psrr_injector_attribution.py: error: x\n")

    def test_empty_prog_means_no_prefix(self) -> None:
        _, _, err = self.raising(cr.HarnessError("x"), prog="")
        self.assertEqual(err, "error: x\n")

    def test_multiline_message_is_printed_verbatim_with_one_trailing_newline(self) -> None:
        _, _, err = self.raising(cr.HarnessError("line one\nline two"))
        self.assertEqual(err, "error: line one\nline two\n")

    def test_harness_error_subclass_is_caught(self) -> None:
        class Specific(cr.HarnessError):
            pass

        code, _, err = self.raising(Specific("specific"))
        self.assertEqual((code, err), (1, "error: specific\n"))

    def test_a_strand_of_stderr_output_from_main_precedes_the_error_line(self) -> None:
        def main(argv):
            print("progress", file=sys.stderr)
            raise cr.HarnessError("stopped")

        _, _, err = run_cli(main, [], prog="corner-run")
        self.assertEqual(err, "progress\ncorner-run: error: stopped\n")


class CaughtClassTests(unittest.TestCase):
    """`except` matches by identity: the caller's `HarnessError` is caught."""

    def setUp(self) -> None:
        # A second execution of corner-run.py mints a second `HarnessError`
        # class -- exactly what running the script as `__main__` does, since
        # that process's own class is not the one `sim_common._cr()` loads
        # under `corner_run`.
        self.other = load_script_module(sim_common.BIN_DIR / "corner-run.py", "corner_run_second_copy")
        self.addCleanup(sys.modules.pop, "corner_run_second_copy", None)
        self.assertIsNot(self.other.HarnessError, cr.HarnessError)

    def test_default_catches_the_shared_corner_run_class(self) -> None:
        code, _, err = run_cli(mock.Mock(side_effect=cr.HarnessError("shared")), [])
        self.assertEqual((code, err), (1, "error: shared\n"))

    def test_default_does_not_catch_a_differently_loaded_harness_error(self) -> None:
        def main(argv):
            raise self.other.HarnessError("other copy")

        with self.assertRaises(self.other.HarnessError):
            sim_common.run_cli(main, [], prog="corner-run")

    def test_error_selects_the_class_caught(self) -> None:
        def main(argv):
            raise self.other.HarnessError("other copy")

        code, _, err = run_cli(main, [], prog="corner-run", error=self.other.HarnessError)
        self.assertEqual((code, err), (1, "corner-run: error: other copy\n"))

    def test_error_is_not_widened_to_the_default_class(self) -> None:
        class Own(RuntimeError):
            pass

        def main(argv):
            raise cr.HarnessError("shared copy, not the caller's class")

        with self.assertRaises(cr.HarnessError):
            sim_common.run_cli(main, [], error=Own)

    def test_error_may_be_any_exception_class_the_caller_owns(self) -> None:
        class Own(RuntimeError):
            pass

        code, _, err = run_cli(mock.Mock(side_effect=Own("own")), [], prog="p", error=Own)
        self.assertEqual((code, err), (1, "p: error: own\n"))

    def test_default_class_is_not_resolved_when_error_is_given(self) -> None:
        # `corner-run.py` as `__main__` must not get a second copy of itself
        # exec'd just to learn a class it then does not use.
        with mock.patch.object(sim_common, "_cr", side_effect=AssertionError("_cr() called")):
            code, _, err = run_cli(mock.Mock(side_effect=ValueError("bug")), [], error=ValueError)
        self.assertEqual(code, 1)


class CornerRunAndMcCommonWiringTests(unittest.TestCase):
    def test_mc_common_run_cli_delegates_to_sim_common_run_cli_without_prog(self) -> None:
        main = mock.Mock(return_value=0)
        with mock.patch.object(sim_common, "run_cli", return_value=None) as shared:
            mc_common.run_cli(main, ["--samples", "40"])
        shared.assert_called_once_with(main, ["--samples", "40"])

    def test_mc_common_run_cli_forwards_none_argv_as_none(self) -> None:
        main = mock.Mock(return_value=0)
        with mock.patch.object(sim_common, "run_cli", return_value=None) as shared:
            mc_common.run_cli(main)
        shared.assert_called_once_with(main, None)

    def test_mc_common_run_cli_end_to_end_keeps_its_unprefixed_line(self) -> None:
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as exit_:
            mc_common.run_cli(mock.Mock(side_effect=cr.HarnessError("bad input")), [])
        self.assertEqual(exit_.exception.code, 1)
        self.assertEqual(err.getvalue(), "error: bad input\n")

    def test_corner_run_passes_its_own_harness_error_class(self) -> None:
        # `corner-run.py` is the one runner whose `main()` raises a bare
        # `HarnessError` (its own module-level class), so its `__main__` block
        # must name that class through `error=` rather than rely on the
        # shared default.
        source = (sim_common.BIN_DIR / "corner-run.py").read_text()
        tail = source[source.index('if __name__ == "__main__":'):]
        self.assertIn('sim_common.run_cli(main, prog="corner-run", error=HarnessError)', tail)
        self.assertNotIn("except HarnessError", tail)


if __name__ == "__main__":
    unittest.main()
