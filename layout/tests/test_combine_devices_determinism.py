#!/usr/bin/env python3
"""Unit coverage for `layout/bin/measure_combine_devices_determinism.py` (#288)
and for the two `layout_common` helpers it shares with
`measure_fixed_offset_variants.py` (#758).

The harness exists to answer one question that a signoff claim rests on: does
this block's committed `klt lvs` request reproduce the *same* verdict on
repeated runs of the same build? Three parts of it are this file's business,
because each can be wrong in a way that looks like a clean answer:

1. **The isolating variant must differ from the baseline in exactly one
   field.** `max_attempts_1` is only a control if it carries the committed
   request's `options.combine_devices`, `hints`, `engine` and tops through
   unchanged and adds only `combine_devices_max_attempts`. A variant that
   quietly dropped `combine_devices` would compare two different questions and
   the harness would still print a tidy table.

2. **The rendered conclusion must be derived from this run's tallies.** A
   fixed narrative ("still nondeterministic") would outlive the upstream fix
   and become a false claim in a committed evidence record -- the same
   discipline `measure_fixed_offset_variants.py` adopted after its own verdict
   changed once.

3. **The `klt_pin` provenance field must name the pinned build.** Both
   measurement harnesses used to carry an inline copy of the
   `layout/requirements.txt` reader that only knew the `klayout-tools @
   git+...` form, so when #448 moved the pin to `klayout-tools==0.8.0` every
   new record was stamped `"klt_pin": ""` -- and rendered as empty backticks
   in `record.md` -- without anything failing. The reader and the `_require()`
   input guard now live in `layout_common` and are covered here.

`klayout_tools` is imported lazily inside the harness's measurement functions,
so this file runs on a plain interpreter with no layout venv and no `klt` --
same convention as `test_mim_overlay_feasibility.py`.

    python3 -m unittest discover --start-directory layout/tests
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "layout" / "bin"))

import layout_common  # noqa: E402
import measure_combine_devices_determinism as cdt  # noqa: E402
import measure_fixed_offset_variants as fov  # noqa: E402

COMMITTED_REQUEST = {
    "schema": "klt.lvs.request/1",
    "engine": "klayout",
    "layout": {"netlist": "cell.extract.spice", "top": "cell"},
    "reference": {"netlist": "reference.spice", "top": "cell_ref"},
    "hints": {"same_nets": []},
    "options": {"combine_devices": True},
}


def _row(label, *, supported=True, tally=None, trials=100, detail=None):
    if not supported:
        return {"variant": label, "supported": False, "detail": detail, "trials": 0}
    counts = dict(tally or {})
    total = sum(counts.values())
    return {
        "variant": label,
        "supported": True,
        "trials": trials,
        "deterministic": len(counts) == 1,
        "mismatch_counts": counts,
        "statuses": {},
        "category_totals": {},
        "clean_fraction": counts.get("0", 0) / total if total else None,
    }


def _payload(rows):
    return {
        "record_id": "r",
        "source_record": "layout/bandgap-core/reports/r",
        "request": "layout/bandgap-core/reports/r/lvs.combined.request.json",
        "repo_sha": "0" * 40,
        "klt_pin": "klayout-tools @ git+https://example.invalid@deadbeef",
        "klt_version": {"version": "0.0.0", "module_location": "x", "lvs_module_sha256": "y"},
        "python_version": "3.12.0",
        "trials": 100,
        "variants": rows,
    }


class VariantRequestIsAControl(unittest.TestCase):
    def _build(self, max_attempts):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            record = work / "record"
            record.mkdir()
            path = cdt._variant_request(
                COMMITTED_REQUEST, record, max_attempts, work, "v"
            )
            return json.loads(path.read_text()), record

    def test_carries_every_other_field_through_verbatim(self):
        built, _record = self._build(1)
        self.assertEqual(built["schema"], COMMITTED_REQUEST["schema"])
        self.assertEqual(built["engine"], COMMITTED_REQUEST["engine"])
        self.assertEqual(built["hints"], COMMITTED_REQUEST["hints"])
        self.assertEqual(built["layout"]["top"], COMMITTED_REQUEST["layout"]["top"])
        self.assertEqual(
            built["reference"]["top"], COMMITTED_REQUEST["reference"]["top"]
        )
        self.assertIs(
            built["options"]["combine_devices"],
            True,
            "the variant dropped options.combine_devices -- it would then measure "
            "a different question than the committed request",
        )

    def test_adds_only_the_retry_budget(self):
        built, _record = self._build(1)
        self.assertEqual(
            set(built["options"]) - set(COMMITTED_REQUEST["options"]),
            {"combine_devices_max_attempts"},
        )
        self.assertEqual(built["options"]["combine_devices_max_attempts"], 1)

    def test_omits_the_budget_when_none_requested(self):
        built, _record = self._build(None)
        self.assertNotIn("combine_devices_max_attempts", built["options"])

    def test_netlist_paths_are_absolute_against_the_record(self):
        """A copy written outside the record cannot keep relative netlist paths."""
        built, record = self._build(1)
        for side in ("layout", "reference"):
            netlist = Path(built[side]["netlist"])
            self.assertTrue(netlist.is_absolute())
            self.assertEqual(netlist.parent, record.resolve())

    def test_does_not_mutate_the_committed_request(self):
        before = json.dumps(COMMITTED_REQUEST, sort_keys=True)
        self._build(1)
        self.assertEqual(json.dumps(COMMITTED_REQUEST, sort_keys=True), before)


class ConclusionIsDerivedNotAsserted(unittest.TestCase):
    def test_flaky_build_is_reported_as_not_deterministic(self):
        text = " ".join(
            cdt._conclusion_lines(
                _payload(
                    [
                        _row("as_committed", tally={"0": 76, "12": 24}),
                        _row("max_attempts_1", tally={"0": 100}),
                    ]
                )
            )
        )
        self.assertIn("not deterministic", text)
        self.assertIn("76.0% clean", text)
        self.assertIn("restores determinism", text)

    def test_a_fixed_build_does_not_leave_a_stale_broken_claim(self):
        """The reason this harness renders prose instead of asserting it."""
        text = " ".join(
            cdt._conclusion_lines(
                _payload(
                    [
                        _row("as_committed", tally={"0": 100}),
                        _row("max_attempts_1", tally={"0": 100}),
                    ]
                )
            )
        )
        self.assertIn("**deterministic**", text)
        self.assertNotIn("not deterministic", text)
        self.assertIn("not perturbing this compare", text)

    def test_unsupported_isolating_variant_is_disclosed_not_dropped(self):
        text = " ".join(
            cdt._conclusion_lines(
                _payload(
                    [
                        _row("as_committed", tally={"0": 100}),
                        _row(
                            "max_attempts_1",
                            supported=False,
                            detail="this build predates the retry entirely",
                        ),
                    ]
                )
            )
        )
        self.assertIn("predates the retry entirely", text)

    def test_still_flaky_with_the_budget_pinned_reopens_the_question(self):
        """The isolating control failing to isolate must not read as success."""
        text = " ".join(
            cdt._conclusion_lines(
                _payload(
                    [
                        _row("as_committed", tally={"0": 70, "12": 30}),
                        _row("max_attempts_1", tally={"0": 70, "12": 30}),
                    ]
                )
            )
        )
        self.assertIn("also** nondeterministic", text)
        self.assertNotIn("restores determinism", text)


class RenderedRecordSurfacesTheTally(unittest.TestCase):
    def test_table_marks_a_nondeterministic_variant(self):
        text = cdt._render_record(
            _payload(
                [
                    _row("as_committed", tally={"0": 76, "12": 24}),
                    _row("max_attempts_1", tally={"0": 100}),
                ]
            )
        )
        self.assertIn("| `as_committed` | build default | **NO** | 76x `0`, 24x `12` |", text)
        self.assertIn("| `max_attempts_1` | 1 | **yes** | 100x `0` |", text)

    def test_unsupported_variant_renders_as_unsupported(self):
        text = cdt._render_record(
            _payload(
                [
                    _row("as_committed", tally={"0": 100}),
                    _row("max_attempts_1", supported=False, detail="no retry budget"),
                ]
            )
        )
        self.assertIn("unsupported by this build", text)


class ProvenanceRecordsIdentityNotLocation(unittest.TestCase):
    """`design-evidence-tiers.md`: repo-relative paths only, never absolute."""

    def test_committed_records_name_no_absolute_module_path(self):
        root = REPO_ROOT / "layout" / "bandgap-core" / "combine-determinism"
        records = sorted(root.glob("*/determinism*.json"))
        self.assertTrue(records, "no committed combine-determinism records found")
        for record in records:
            with self.subTest(record=record.name):
                location = json.loads(record.read_text())["klt_version"]["module_location"]
                self.assertFalse(
                    Path(location).is_absolute(),
                    "a machine-local absolute path was recorded into permanent "
                    "evidence; record identity (lvs_module_sha256) instead",
                )


def _fake_repo(tmp: str, requirements: str | None) -> Path:
    """A stand-in repo root holding nothing but `layout/requirements.txt`."""
    root = Path(tmp)
    if requirements is not None:
        (root / "layout").mkdir()
        (root / "layout" / "requirements.txt").write_text(requirements)
    return root


class KltRequirementsPinReader(unittest.TestCase):
    """`layout_common.klt_requirements_pin()`, the one reader behind both
    harnesses' `klt_pin` provenance field."""

    def test_the_committed_pin_is_read_rather_than_empty(self):
        """The regression #758 fixes: #448 switched the committed pin to the
        `==` form and the old inline readers, which only knew `@`, returned
        "" against it -- silently, so nothing failed."""
        pin = layout_common.klt_requirements_pin(REPO_ROOT)
        self.assertRegex(pin, r"^klayout-tools(==| @)\S+")

    def test_pypi_release_pin(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _fake_repo(tmp, "klayout-tools==0.8.0\n")
            self.assertEqual(layout_common.klt_requirements_pin(root), "klayout-tools==0.8.0")

    def test_direct_reference_pin(self):
        line = "klayout-tools @ git+https://example.invalid/klt.git@deadbeef"
        with tempfile.TemporaryDirectory() as tmp:
            root = _fake_repo(tmp, line + "\n")
            self.assertEqual(layout_common.klt_requirements_pin(root), line)

    def test_skips_comments_blanks_and_other_packages(self):
        text = (
            "# Pinned klayout-tools build.\n"
            "# klayout-tools @ git+https://example.invalid/klt.git@old\n"
            "\n"
            "   \n"
            "klayout==0.9.0\n"
            "klayout-tools-extra==1.0\n"
            "  klayout-tools==0.8.0  \n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = _fake_repo(tmp, text)
            self.assertEqual(layout_common.klt_requirements_pin(root), "klayout-tools==0.8.0")

    def test_a_commented_out_pin_alone_is_not_a_pin(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _fake_repo(tmp, "# klayout-tools==0.8.0\n")
            self.assertEqual(layout_common.klt_requirements_pin(root), "")

    def test_a_missing_requirements_file_reads_as_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(layout_common.klt_requirements_pin(_fake_repo(tmp, None)), "")


class RequireFileGuard(unittest.TestCase):
    """`layout_common.require_file()`, the CLI input guard both harnesses
    share (deduped from two identical `_require()` helpers)."""

    def test_returns_the_path_when_it_is_a_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "reference.spice"
            path.write_text(".end\n")
            self.assertIs(
                layout_common.require_file(path, "reference netlist", prog="x.py"), path
            )

    def test_a_missing_path_exits_with_the_program_prefixed_message(self):
        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / "cell.gds"
            with self.assertRaises(SystemExit) as raised:
                layout_common.require_file(missing, "layout GDS", prog="measure_x.py")
        self.assertEqual(
            str(raised.exception), f"measure_x.py: layout GDS not found: {missing}"
        )

    def test_a_directory_is_not_a_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(SystemExit):
                layout_common.require_file(Path(tmp), "layout GDS", prog="x.py")


class MissingInputsExitBeforeMeasuring(unittest.TestCase):
    """Moving the guard into `layout_common` must leave each harness's own
    error message byte-for-byte intact, and fire before anything is written."""

    def test_combine_harness_names_the_missing_committed_request(self):
        with tempfile.TemporaryDirectory() as tmp:
            record = (Path(tmp) / "record").resolve()
            out_dir = Path(tmp) / "out"
            with self.assertRaises(SystemExit) as raised:
                cdt.main(["--record", str(record), "--out-dir", str(out_dir)])
            self.assertFalse(out_dir.exists())
        self.assertEqual(
            str(raised.exception),
            "measure_combine_devices_determinism.py: committed LVS request not found: "
            f"{record / cdt.REQUEST_NAME}",
        )

    def test_fixed_offset_harness_names_the_missing_gds(self):
        with tempfile.TemporaryDirectory() as tmp:
            record = (Path(tmp) / "record").resolve()
            out_dir = Path(tmp) / "out"
            with self.assertRaises(SystemExit) as raised:
                fov.main(["--record", str(record), "--out-dir", str(out_dir)])
            self.assertFalse(out_dir.exists())
        self.assertEqual(
            str(raised.exception),
            f"measure_fixed_offset_variants.py: layout GDS not found: {record / f'{fov.CELL}.gds'}",
        )

    def test_fixed_offset_harness_names_the_missing_primary_netlist(self):
        """The last of its three guards: gds and reference present."""
        with tempfile.TemporaryDirectory() as tmp:
            record = (Path(tmp) / "record").resolve()
            record.mkdir()
            (record / f"{fov.CELL}.gds").write_bytes(b"")
            (record / "reference.spice").write_text(".end\n")
            with self.assertRaises(SystemExit) as raised:
                fov.main(["--record", str(record), "--out-dir", str(Path(tmp) / "out")])
        self.assertEqual(
            str(raised.exception),
            "measure_fixed_offset_variants.py: primary extracted netlist not found: "
            f"{record / f'{fov.CELL}.extract.spice'}",
        )


class KltPinProvenanceIsReadFromRequirements(unittest.TestCase):
    """End to end through each harness's `main()`, measurement functions
    stubbed so no `klayout_tools` is needed: the payload's `klt_pin` and the
    `record.md` line rendered from it name the requirements pin."""

    PIN = "klayout-tools==0.8.0"

    def test_combine_harness_stamps_the_pypi_form_pin(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _fake_repo(tmp, f"# pin\n{self.PIN}\n")
            record = root / "record"
            record.mkdir()
            (record / cdt.REQUEST_NAME).write_text(json.dumps(COMMITTED_REQUEST))
            rows = {label: _row(label, tally={"0": 1}, trials=1) for label, _ in cdt.VARIANTS}
            with redirect_stdout(StringIO()), mock.patch.multiple(
                cdt,
                git=mock.Mock(return_value="0" * 40),
                _supports_max_attempts=mock.Mock(return_value=(True, "")),
                _run_variant=mock.Mock(
                    side_effect=lambda *, label, request_path, trials: rows[label]
                ),
                _klt_identity=mock.Mock(return_value={"version": "0"}),
            ):
                rc = cdt.main(
                    [
                        "--record",
                        str(record),
                        "--out-dir",
                        str(root / "out"),
                        "--repo-root",
                        str(root),
                        "--trials",
                        "1",
                    ]
                )
            payload = json.loads((root / "out" / "determinism.json").read_text())
            record_md = (root / "out" / "record.md").read_text()
        self.assertEqual(rc, 0)
        self.assertEqual(payload["klt_pin"], self.PIN)
        self.assertIn(f"`layout/requirements.txt` pin: `{self.PIN}`", record_md)

    def test_fixed_offset_harness_stamps_the_pypi_form_pin(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _fake_repo(tmp, f"# pin\n{self.PIN}\n")
            record = root / "record"
            record.mkdir()
            for name in (f"{fov.CELL}.gds", "reference.spice", f"{fov.CELL}.extract.spice"):
                (record / name).write_text("")
            rows = {
                label: {
                    "variant": label,
                    "extraction_fixed_offset": "deferred" if defer else "per_primitive",
                    "lvs_layout_deck": fov.DECK if deck else None,
                    "mismatch_count": 0,
                    "devices_matched": 15,
                    "resistor_r": {},
                }
                for label, defer, deck in fov.VARIANTS
            }
            with redirect_stdout(StringIO()), mock.patch.multiple(
                fov,
                git=mock.Mock(return_value="0" * 40),
                _run_variant=mock.Mock(side_effect=lambda *, label, **_: rows[label]),
            ):
                rc = fov.main(
                    [
                        "--record",
                        str(record),
                        "--out-dir",
                        str(root / "out"),
                        "--repo-root",
                        str(root),
                    ]
                )
            payload = json.loads((root / "out" / "variants.json").read_text())
            record_md = (root / "out" / "record.md").read_text()
        self.assertEqual(rc, 0)
        self.assertEqual(payload["klt_pin"], self.PIN)
        self.assertIn(f"`klt` pin: `{self.PIN}`", record_md)


if __name__ == "__main__":
    unittest.main()
