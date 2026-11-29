#!/usr/bin/env python3
"""Unit coverage for `sim_common.py::write_record()` (issue #754).

`write_record()` is the publish-before-write record tail five bespoke
`sim/*/run_*.py` runners hand-rolled identically until #754 --
`run_pnp_mismatch.py`, `run_res_array_head_resistance.py`,
`run_res_array_resize.py`, `run_trim_lsb_chained.py` and `run_trim_sweep.py`:
`publish_run_evidence()` -> mkdir -> write `record.json`/`record.md` ->
print the closing summary -> `return 0 if overall else 2`. `sim/` records
are append-only evidence, so the order is the point: a store failure must
leave no record behind, and that invariant was maintained by hand in five
places.

Properties pinned:

  * `publish` runs first and exactly once, with `corners_dir`, before any
    directory or file is created; a failing `publish` propagates and leaves
    no record;
  * `publish` is a required keyword and is the caller's own callable -- each
    runner passes its module-level `publish_run_evidence`, the seam that
    `test_res_array_head_resistance_determination.py`,
    `test_res_array_resize_determination.py` and
    `test_trim_range_monotonicity_narrative.py` patch on the runner;
  * the JSON bytes are `json.dumps(record, indent=2, sort_keys=...,
    default=...)` plus a newline, i.e. each caller's serialization unchanged:
    `default=str` stringifies what the stdlib default rejects, and
    `sort_keys=False` keeps insertion order;
  * the Markdown bytes are `md_text` verbatim;
  * the exit code is 0 for PASS and 2 for FAIL;
  * the summary is byte-for-byte what the runners printed -- a blank line,
    `record  :`, `json    :`, optionally `logs    :`, `overall :` -- with
    every path relative to `REPO_DIR`;
  * `record_paths` is consumed exactly as `setup_record_paths()` returns it,
    snapshot shape or not;
  * all five runners bind the shared function and no longer inline the tail.
"""

from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SIM_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SIM_DIR / "bin"))
sys.path.insert(0, str(SIM_DIR.parent / "scripts" / "ci"))

import sim_common  # noqa: E402
from script_module import load_script_module  # noqa: E402

cr = sim_common.load_corner_run()

#: The five runners whose hand-rolled tail `write_record()` replaced, under
#: the module names the existing replay tests already load them as.
RUNNERS = {
    "run_pnp_mismatch": SIM_DIR / "pnp-mismatch" / "run_pnp_mismatch.py",
    "run_res_array_head_resistance": (
        SIM_DIR / "res-array-head-resistance" / "run_res_array_head_resistance.py"
    ),
    "run_res_array_resize": SIM_DIR / "res-array-resize" / "run_res_array_resize.py",
    "run_trim_lsb_chained": SIM_DIR / "trim-lsb-chained" / "run_trim_lsb_chained.py",
    "run_trim_sweep": SIM_DIR / "trim-range-monotonicity" / "run_trim_sweep.py",
}

#: The tail each of the five carried inline, byte-identically, until #754.
INLINE_TAIL = (
    "publish_run_evidence(corners_dir)",
    "records_dir.mkdir(parents=True, exist_ok=True)",
    'print(f"overall : {',
)

RECORD = {"record_id": "r1", "zeta": 1, "alpha": {"b": 2, "a": [3, "x"]}, "overall_pass": True}


def setup_paths(bench: Path, record_id: str = "r1", *, with_snapshot: bool = True):
    """The real `setup_record_paths()` tuple for a bench directory, so the
    consumer is exercised against the producer's shape rather than a hand
    copy of it. `require_artifact_store()` is the only part stubbed (it wants
    `klt` and `$KLT_ARTIFACT_BROKER`); the append-only guard runs for real,
    which is why every call needs a fresh bench directory."""
    with mock.patch.object(sim_common, "require_artifact_store"):
        return sim_common.setup_record_paths(bench, record_id, with_snapshot=with_snapshot)


class WriteRecordTestCase(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.bench = self.root / "sim" / "benchx"
        self.bench.mkdir(parents=True)
        # The summary prints repo-relative paths: point REPO_DIR at the temp
        # tree so nothing is ever written inside the real repo.
        patcher = mock.patch.object(sim_common, "REPO_DIR", self.root)
        patcher.start()
        self.addCleanup(patcher.stop)

    def fresh_bench(self, tag: str) -> None:
        """A new bench directory (the append-only guard refuses a re-run)."""
        self.bench = self.root / "sim" / f"benchx-{tag}"
        self.bench.mkdir()

    def write(self, record, *, overall=True, publish=None, md_text="# record\n", **kwargs):
        """`write_record()` on the current bench, with the order of the
        publish / mkdir / write calls recorded. Returns
        `(rc, stdout, events, paths)`; `events` are `(kind, path)` tuples."""
        paths = setup_paths(self.bench)
        events: list[tuple[str, object]] = []
        real_mkdir, real_write_text = Path.mkdir, Path.write_text

        def spy_mkdir(path, *a, **k):
            events.append(("mkdir", path))
            return real_mkdir(path, *a, **k)

        def spy_write_text(path, data, *a, **k):
            events.append(("write", path))
            return real_write_text(path, data, *a, **k)

        def spy_publish(corners_dir):
            events.append(("publish", corners_dir))
            return publish(corners_dir) if publish is not None else None

        out = io.StringIO()
        with mock.patch.object(Path, "mkdir", spy_mkdir), \
                mock.patch.object(Path, "write_text", spy_write_text), \
                contextlib.redirect_stdout(out):
            rc = sim_common.write_record(
                paths, record, md_text, overall=overall, publish=spy_publish, **kwargs
            )
        return rc, out.getvalue(), events, paths


class PublishFirstTests(WriteRecordTestCase):
    def test_publish_runs_first_once_with_corners_dir_before_any_write(self) -> None:
        rc, _, events, paths = self.write(RECORD)
        records_dir, _, corners_dir, record_md, record_json, _ = paths
        self.assertEqual(rc, 0)
        self.assertEqual(events, [
            ("publish", corners_dir),
            ("mkdir", records_dir),
            ("write", record_json),
            ("write", record_md),
        ])

    def test_nothing_exists_when_publish_runs(self) -> None:
        seen = {}

        def publish(corners_dir):
            seen["corners_dir"] = corners_dir
            seen["records_dir"] = (self.bench / "records").exists()
            seen["json"] = (self.bench / "records" / "r1.json").exists()
            seen["md"] = (self.bench / "records" / "r1.md").exists()

        self.write(RECORD, publish=publish)
        self.assertEqual(seen, {
            "corners_dir": self.bench / "corners" / "r1",
            "records_dir": False,
            "json": False,
            "md": False,
        })

    def test_a_failing_publish_leaves_no_record(self) -> None:
        paths = setup_paths(self.bench)
        out = io.StringIO()
        with mock.patch.object(Path, "mkdir", side_effect=AssertionError("mkdir before publish")), \
                mock.patch.object(Path, "write_text", side_effect=AssertionError("write before publish")), \
                contextlib.redirect_stdout(out), \
                self.assertRaises(cr.HarnessError):
            sim_common.write_record(
                paths, RECORD, "# record\n", overall=True,
                publish=mock.Mock(side_effect=cr.HarnessError("store failed")),
            )
        self.assertFalse((self.bench / "records").exists())
        self.assertEqual(out.getvalue(), "")

    def test_publish_is_a_required_keyword(self) -> None:
        paths = setup_paths(self.bench)
        with self.assertRaisesRegex(TypeError, "publish"):
            sim_common.write_record(paths, RECORD, "# record\n", overall=True)
        self.assertFalse((self.bench / "records").exists())


class OutputTests(WriteRecordTestCase):
    def test_json_bytes_are_indented_sorted_and_newline_terminated(self) -> None:
        _, _, _, (_, _, _, record_md, record_json, _) = self.write(RECORD)
        self.assertEqual(
            record_json.read_bytes(), (json.dumps(RECORD, indent=2, sort_keys=True) + "\n").encode()
        )

    def test_markdown_bytes_are_md_text_verbatim(self) -> None:
        md_text = "# r1\n\nsome `code`\n"
        _, _, _, (_, _, _, record_md, _, _) = self.write(RECORD, md_text=md_text)
        self.assertEqual(record_md.read_bytes(), md_text.encode())

    def test_default_str_stringifies_what_the_stdlib_default_rejects(self) -> None:
        record = {"record_id": "r1", "pdk": {"root": Path("/nonexistent-pdk")}}
        with self.assertRaises(TypeError):
            self.write(record)
        self.assertFalse((self.bench / "records" / "r1.json").exists())
        self.assertFalse((self.bench / "records" / "r1.md").exists())

        self.fresh_bench("default-str")
        _, _, _, (_, _, _, _, record_json, _) = self.write(record, default=str)
        self.assertEqual(json.loads(record_json.read_text())["pdk"]["root"], "/nonexistent-pdk")

    def test_sort_keys_false_keeps_insertion_order(self) -> None:
        record = {"zeta": 1, "alpha": 2}
        _, _, _, (_, _, _, _, record_json, _) = self.write(record, sort_keys=False)
        self.assertEqual(record_json.read_text(), json.dumps(record, indent=2) + "\n")
        self.assertLess(record_json.read_text().index('"zeta"'), record_json.read_text().index('"alpha"'))


class ExitCodeTests(WriteRecordTestCase):
    def test_returns_zero_on_pass_and_two_on_fail(self) -> None:
        for overall, expected in ((True, 0), (False, 2)):
            with self.subTest(overall=overall):
                self.fresh_bench(f"overall-{overall}")
                rc, *_ = self.write(RECORD, overall=overall)
                self.assertEqual(rc, expected)


class SummaryTests(WriteRecordTestCase):
    def test_prints_record_json_logs_and_overall(self) -> None:
        _, out, _, _ = self.write(RECORD, overall=True)
        self.assertEqual(out, (
            "\n"
            "record  : sim/benchx/records/r1.md\n"
            "json    : sim/benchx/records/r1.json\n"
            "logs    : sim/benchx/corners/r1/\n"
            "overall : PASS\n"
        ))

    def test_fail_verdict_reads_FAIL_in_the_summary(self) -> None:
        _, out, _, _ = self.write(RECORD, overall=False)
        self.assertEqual(out.splitlines()[-1], "overall : FAIL")

    def test_print_logs_false_drops_the_logs_line(self) -> None:
        # What `run_res_array_resize.py` and `run_trim_lsb_chained.py` print.
        _, out, _, _ = self.write(RECORD, print_logs=False)
        self.assertEqual(out, (
            "\n"
            "record  : sim/benchx/records/r1.md\n"
            "json    : sim/benchx/records/r1.json\n"
            "overall : PASS\n"
        ))
        self.assertNotIn("logs", out)


class RecordPathsShapeTests(WriteRecordTestCase):
    def test_consumes_the_setup_record_paths_tuple_for_both_snapshot_shapes(self) -> None:
        for with_snapshot in (True, False):
            with self.subTest(with_snapshot=with_snapshot):
                self.fresh_bench(f"snapshot-{with_snapshot}")
                with mock.patch.object(sim_common, "require_artifact_store"):
                    paths = sim_common.setup_record_paths(
                        self.bench, "r1", with_snapshot=with_snapshot
                    )
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    rc = sim_common.write_record(
                        paths, RECORD, "# record\n", overall=True, publish=lambda corners_dir: None
                    )
                self.assertEqual((rc, out.getvalue().splitlines()[1]), (
                    0, "record  : sim/benchx-snapshot-" + str(with_snapshot) + "/records/r1.md",
                ))
                self.assertTrue((self.bench / "records" / "r1.json").is_file())


class FiveRunnersUseItTests(unittest.TestCase):
    """The five bespoke runners bind the shared `write_record()` and no
    longer carry the inline publish-then-write tail it replaced."""

    def test_each_runner_binds_the_shared_write_record(self) -> None:
        for name, path in RUNNERS.items():
            with self.subTest(runner=name):
                rt = load_script_module(path, name)
                self.assertIs(rt.write_record, sim_common.write_record)

    def test_no_runner_still_inlines_the_tail(self) -> None:
        for name, path in RUNNERS.items():
            with self.subTest(runner=name):
                source = path.read_text()
                for needle in INLINE_TAIL:
                    self.assertFalse(needle in source, f"{path}: still inlines {needle!r}")

    def test_each_runner_hands_in_its_own_publish_run_evidence(self) -> None:
        # `publish=publish_run_evidence` is evaluated on the runner at call
        # time, which is what keeps `mock.patch.object(rt, "publish_run_evidence")`
        # -- the replay tests' seam -- in front of the real artifact store.
        for name, path in RUNNERS.items():
            with self.subTest(runner=name):
                self.assertIn("publish=publish_run_evidence", path.read_text())


if __name__ == "__main__":
    unittest.main()
