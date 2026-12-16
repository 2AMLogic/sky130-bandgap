#!/usr/bin/env python3
"""`post_layout_runner.resolve_record_claim_and_title()` -- the rule deciding
what `claim`/`title` an `extracted`-provenance record carries (issue #299) --
plus the two other mislabeling guards that sit beside it in the per-bench
runner (issue #803 split the runner out of `post_layout_common.py`):
`check_claim_matches_lvs_verdict()` (issue #621) and the `__main__` dispatch
`main_wrapper()`.

Every branch of `resolve_record_claim_and_title` is a MISLABELING guard, and
mislabeling is the exact failure issue #16's own history warns against: a
"post-layout" record that is really a relabeled schematic run. The guards
therefore have to be exercisable without a PDK, ngspice or `klt` on PATH --
not first met at the moment a record is being written into `sim/`'s
append-only evidence.

Two manifest shapes exist:

  * WRAPPING -- the post-layout bench reuses its schematic-level sibling's
    manifest unchanged, so that manifest's own provenance sentence has to be
    split off and replaced. Five of the seven post-layout benches.
  * OWN-MANIFEST (issue #299) -- the post-layout bench carries its own
    `experiment.json`, already written for the extracted DUT, because its
    schematic-level sibling's measurement set cannot be reused at all.
    `sim/startup-stability-post-layout/` and `sim/startup-ramp-post-layout/`.
"""

from __future__ import annotations

import contextlib
import io
import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

SIM_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SIM_DIR / "bin"))

import post_layout_runner as plr  # noqa: E402


class _Boom(RuntimeError):
    """Stand-in for `cr.HarnessError`, which needs `corner-run.py` loaded."""


#: The `cr` `main_wrapper()` reads its `HarnessError` from; a stand-in, since
#: `main_wrapper` takes the class from whatever `cr` it is handed.
CR = SimpleNamespace(HarnessError=_Boom)

RECORD_ID = "20260101-000000-abcdefg"


WRAPPED_RAW = {
    "title": "Startup: supply-ramp transient startup time",
    "claim": (
        "spec/topology-survey.md Startup row -- the startup-TIME half. Measures "
        "design/bandgap_core.sch + design/startup_injector.sch ..."
    ),
    "provenance": "schematic",
}

OWN_RAW = {
    "title": "Startup: ... of the COMPOSED LAYOUT CELL -- POST-LAYOUT (extracted netlist)",
    "claim": "spec/topology-survey.md Startup row ... the ROUTED, LVS-clean layout ...",
    "provenance": "extracted",
}


def resolve(**kwargs):
    base = dict(
        slug="a-post-layout",
        wrapped_experiment="a-post-layout",
        raw=OWN_RAW,
        fallback_title="a-post-layout",
        claim_tail=None,
        claim_split=None,
        error=_Boom,
    )
    base.update(kwargs)
    return plr.resolve_record_claim_and_title(**base)


class TestWrappingShape(unittest.TestCase):
    def test_the_schematic_provenance_tail_is_replaced(self) -> None:
        claim, title, owns = resolve(
            slug="startup-ramp-post-layout",
            wrapped_experiment="startup-ramp",
            raw=WRAPPED_RAW,
            claim_tail="Measures the ROUTED layout ...",
        )
        self.assertFalse(owns)
        self.assertNotIn("design/bandgap_core.sch", claim)
        self.assertTrue(claim.endswith("Measures the ROUTED layout ..."))
        self.assertTrue(claim.startswith("spec/topology-survey.md Startup row"))
        self.assertTrue(title.endswith("-- POST-LAYOUT (extracted netlist)"))

    def test_a_claim_split_that_does_not_occur_is_refused(self) -> None:
        with self.assertRaises(_Boom) as caught:
            resolve(
                slug="startup-ramp-post-layout",
                wrapped_experiment="startup-ramp",
                raw=WRAPPED_RAW,
                claim_tail="...",
                claim_split="Substantiates that ",
            )
        self.assertIn("schematic-level provenance sentence verbatim", str(caught.exception))


class TestOwnManifestShape(unittest.TestCase):
    def test_claim_and_title_are_used_verbatim(self) -> None:
        claim, title, owns = resolve()
        self.assertTrue(owns)
        self.assertEqual(claim, OWN_RAW["claim"])
        self.assertEqual(title, OWN_RAW["title"])

    def test_no_post_layout_suffix_is_appended_twice(self) -> None:
        _claim, title, _owns = resolve()
        self.assertEqual(title.count("POST-LAYOUT (extracted netlist)"), 1)

    def test_wrapping_somebody_elses_manifest_verbatim_is_refused(self) -> None:
        """The whole point of the own-manifest shape is that the claim is
        already written for the extracted DUT. Using another bench's claim
        verbatim would put its schematic-level sentence into an
        extracted-provenance record -- the mislabeling issue #16 guards
        against."""
        with self.assertRaises(_Boom) as caught:
            resolve(slug="startup-ramp-post-layout", wrapped_experiment="startup-ramp")
        self.assertIn("supply a claim_tail instead", str(caught.exception))

    def test_a_schematic_provenance_manifest_is_refused(self) -> None:
        with self.assertRaises(_Boom) as caught:
            resolve(raw=WRAPPED_RAW | {"title": "x"})
        self.assertIn("provenance", str(caught.exception))

    def test_claim_split_with_no_claim_tail_is_refused(self) -> None:
        with self.assertRaises(_Boom) as caught:
            resolve(claim_split="Measures ")
        self.assertIn("meaningless", str(caught.exception))


class TestClaimMatchesLvsVerdict(unittest.TestCase):
    """Moved here from `test_post_layout_input_resolution.py` when #803
    moved the guard itself: it sits beside `resolve_record_claim_and_title`
    in the runner, and reads the `layout_lvs` block
    `layout_record_lvs_status()` (still in `post_layout_common.py`) wrote."""

    def _provenance(self, mismatch_count):
        return {
            "layout_record_id": RECORD_ID,
            "layout_lvs": {"status": "mismatch", "mismatch_count": mismatch_count},
        }

    def test_an_lvs_clean_claim_against_a_mismatching_record_is_refused(self) -> None:
        with self.assertRaises(ValueError) as caught:
            plr.check_claim_matches_lvs_verdict(
                "a-bench",
                "Measures the ROUTED, LVS-clean bandgap-core layout (issue #62) ...",
                self._provenance(5),
                ValueError,
            )
        self.assertIn("a-bench", str(caught.exception))
        self.assertIn(RECORD_ID, str(caught.exception))
        self.assertIn("mismatch_count=5", str(caught.exception))

    def test_a_claim_without_the_assertion_passes_on_the_same_record(self) -> None:
        plr.check_claim_matches_lvs_verdict(
            "a-bench",
            "Measures the ROUTED bandgap-core layout (LVS verdict cited under "
            "'Netlist provenance') ...",
            self._provenance(5),
            ValueError,
        )

    def test_the_assertion_passes_only_on_a_clean_verdict(self) -> None:
        plr.check_claim_matches_lvs_verdict(
            "a-bench",
            "Measures the ROUTED, LVS-clean bandgap-core layout ...",
            self._provenance(0),
            ValueError,
        )

    def test_a_record_with_no_verdict_has_nothing_to_contradict(self) -> None:
        plr.check_claim_matches_lvs_verdict(
            "a-bench",
            "Measures the ROUTED, LVS-clean bandgap-core layout ...",
            {"layout_record_id": RECORD_ID, "layout_lvs": None},
            ValueError,
        )


class TestMainWrapper(unittest.TestCase):
    """`main_wrapper()` is the `if __name__ == "__main__":` body every
    `sim/*-post-layout/run_*.py` shares. It hands `run` to
    `sim_common.run_cli()` (issue #753; #803 replaced the hand-rolled copy)
    with BOTH harness exception classes this family raises -- the caller's
    `cr.HarnessError` and `PostLayoutError` -- so either becomes
    `<prog>: error: <msg>` on stderr and exit status 1, the runner's own
    return value is the exit status, and anything else is a bug that
    surfaces as a traceback."""

    ARGV = ["/fixture/sim/a-post-layout/run_post_layout_a.py", "--dry-run"]

    def main(self, run) -> tuple:
        """Run `plr.main_wrapper(CR, run)` with `sys.argv` and the streams
        captured; returns (exit status, stderr). Anything that is not a
        `SystemExit` propagates untouched."""
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(sys, "argv", self.ARGV), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            with self.assertRaises(SystemExit) as caught:
                plr.main_wrapper(CR, run)
        self.assertEqual(out.getvalue(), "")
        return caught.exception.code, err.getvalue()

    def test_a_harness_error_exits_1_naming_the_script(self) -> None:
        def run(argv: list[str]) -> int:
            raise CR.HarnessError("klt (klayout-tools) not found on PATH")

        code, err = self.main(run)
        self.assertEqual(code, 1)
        self.assertEqual(
            err, "run_post_layout_a.py: error: klt (klayout-tools) not found on PATH\n"
        )

    def test_a_post_layout_error_is_reported_the_same_way(self) -> None:
        def run(argv: list[str]) -> int:
            raise plr.PostLayoutError("no LATEST pointer at layout/bandgap-core/reports/LATEST")

        code, err = self.main(run)
        self.assertEqual(code, 1)
        self.assertEqual(
            err,
            "run_post_layout_a.py: error: no LATEST pointer at "
            "layout/bandgap-core/reports/LATEST\n",
        )

    def test_the_runners_exit_status_is_passed_through(self) -> None:
        seen = {}

        def run(argv: list[str]) -> int:
            seen["argv"] = argv
            return 2

        code, _err = self.main(run)
        self.assertEqual(code, 2)
        self.assertEqual(seen["argv"], ["--dry-run"])

    def test_anything_else_propagates_as_a_bug(self) -> None:
        def run(argv: list[str]) -> int:
            raise ValueError("a genuine bug")

        with self.assertRaises(ValueError):
            plr.main_wrapper(CR, run)


class TestTheTwoRestructuredBenchesUseTheOwnManifestShape(unittest.TestCase):
    """A committed-state check, deliberately: issue #299's whole point is that
    these two benches must NOT reuse their schematic-level sibling's manifest,
    and must NOT instantiate a separate `design/startup_injector.sym` alongside
    an extracted body that already contains one."""

    BENCHES = ("startup-stability-post-layout", "startup-ramp-post-layout")

    def test_each_carries_its_own_extracted_provenance_manifest(self) -> None:
        for slug in self.BENCHES:
            with self.subTest(slug=slug):
                raw = json.loads((SIM_DIR / slug / "experiment.json").read_text())
                self.assertEqual(raw["slug"], slug)
                self.assertEqual(raw["provenance"], "extracted")

    def test_no_testbench_instantiates_a_separate_startup_injector(self) -> None:
        for slug in self.BENCHES:
            with self.subTest(slug=slug):
                raw = json.loads((SIM_DIR / slug / "experiment.json").read_text())
                sch = (SIM_DIR / slug / raw["schematic"]).read_text()
                instances = [
                    ln for ln in sch.splitlines() if ln.startswith("C {design/")
                ]
                self.assertTrue(instances, "testbench instantiates no design/ symbol")
                self.assertTrue(
                    all("design/bandgap_core.sym" in ln for ln in instances),
                    f"{slug}: only design/bandgap_core.sym may be instantiated; "
                    "the extracted composed cell already contains the injector",
                )

    def test_no_control_dependent_measurement_survives(self) -> None:
        """The six stability + two ramp measurements that are differences
        against a bare-core control instance. The drawn cell has an injector,
        so none of them has a post-layout meaning -- see either manifest's own
        'DROPPED MEASUREMENTS' note for where those claims still live."""
        dropped = {
            "imin_off_bare",
            "i_off_bare",
            "ncross_bare",
            "dvref",
            "i_standing",
            "i_su_standing",
            "vref_n",
            "gn_n",
        }
        for slug in self.BENCHES:
            with self.subTest(slug=slug):
                raw = json.loads((SIM_DIR / slug / "experiment.json").read_text())
                names = {m["name"] for m in raw["measurements"]}
                self.assertEqual(names & dropped, set())


class TestStartupTimeClaimNamesTheDrawnInjector(unittest.TestCase):
    """`sim/startup-time-post-layout`'s claim states which injector devices the
    composed cell draws, and a claim is frozen into an append-only record. The
    list is rendered from the one inventory the guards check against, not
    hand-kept: a hand-kept one read "six devices" while the cell drew eleven."""

    def _expected(self) -> list[str]:
        import post_layout_spice

        return [
            name
            for name, _cls in post_layout_spice.injector_inventory(
                post_layout_spice.LEVEL_FLAG_PINS
            )
        ]

    def test_the_runner_renders_the_claim_from_the_inventory(self) -> None:
        sys.path.insert(0, str(SIM_DIR / "startup-time-post-layout"))
        import run_post_layout_startup_time as bench

        expected = self._expected()
        head, _sep, tail = bench.CLAIM_TAIL.partition("design/startup_injector.sch -- ")
        self.assertTrue(_sep, "claim no longer names the injector schematic")
        listed = tail.split("),", 1)[0] + ")"
        self.assertEqual(listed, f"{len(expected)} devices ({', '.join(expected)})")

    def test_the_newest_record_carries_every_inventory_device(self) -> None:
        records = sorted((SIM_DIR / "startup-time-post-layout" / "records").glob("*.json"))
        claim = json.loads(records[-1].read_text())["experiment"]["claim"]
        for name in self._expected():
            with self.subTest(device=name):
                self.assertIn(name, claim)
        self.assertNotIn("six devices", claim)


if __name__ == "__main__":
    unittest.main()
