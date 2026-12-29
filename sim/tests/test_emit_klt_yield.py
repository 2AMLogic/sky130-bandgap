#!/usr/bin/env python3
"""Unit coverage for `sim/monte-carlo-untrimmed/emit_klt_yield.py` (issue #288).

Three things this file guards, all of which were real defects rather than
hypothetical ones:

1. **The `klt yield` invocation must name the sample set relative to the repo
   root, from the repo root.** `klt yield` copies the path it was invoked with
   verbatim into its report's own `samples` field, so an absolute invocation
   path becomes an absolute, machine-local path baked into permanent,
   append-only evidence -- unresolvable (and so uncitable from
   `signoff/block-manifest.json`) anywhere else. That is exactly what happened
   to `records/20260817-121131-d7d85b6-klt-yield.json`, which is why T1 item 6
   sat `unmet` with real evidence on disk. A one-line path fix with no test is
   a one-line path regression waiting to happen, so the invocation is asserted
   here directly.

2. **A re-mint must never overwrite committed evidence.** `records/*` is
   append-only (`sim/README.md`): a correction mints a new record naming the
   prior one via **Supersedes**, it does not edit one. `--envelope-id` is the
   mode that does that, and it must refuse rather than clobber.

3. **The renderers state only what is on file or what the caller said**
   (issue #708). `render_klt_yield_section` used to diagnose, from nothing
   but two absent files, that `klt` was "not available" and pinned at a
   frozen version, and to point at "Cpk figures below" that it rendered
   *above* -- so every `#444` batch-smoke record, written on a host where
   `klt` *is* on PATH, carried a false claim. `render_remint_note` hardcoded
   issue #288's one-off story ("the superseded envelope's ... absolute,
   machine-local path", "figures unchanged") into every re-mint, including
   ones with no superseded envelope at all, and `main` only ever looked for
   the source record's own envelope, never a newer re-mint of it.

4. **A bare re-run must not either (issue #713).** The collision check used to
   guard only the `--envelope-id` path, so `emit_klt_yield.py <record_id>` on
   a record that already had an envelope rewrote it -- and the record pair --
   in place, exit 0, nothing on stderr.

Plus a standing check on the committed evidence itself: every `*-klt-yield.json`
in the records tree must name a repo-relative `samples` document that actually
exists -- except the one pre-fix envelope, which is named explicitly here so
that a *new* leak cannot hide behind the grandfathered one.

And an import boundary (issue #811): `emit_klt_yield.py` and
`qualify_dr005.py` are offline readers, so importing either must load neither
the fleet request/collection modules nor the runner -- `LocalOnlyImportBoundary`
probes each in a fresh interpreter.
"""

from __future__ import annotations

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
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[2]
SIM_BIN_DIR = REPO_ROOT / "sim" / "bin"
HARNESS_DIR = REPO_ROOT / "sim" / "monte-carlo-untrimmed"
RECORDS_DIR = HARNESS_DIR / "records"

sys.path.insert(0, str(HARNESS_DIR))
import emit_klt_yield  # noqa: E402
import klt_yield_common  # noqa: E402
# The runner is the subject of `RenderKltYieldSection` below. It is imported
# here rather than reached through `emit_klt_yield`, which since issue #811
# loads it lazily inside `main()`'s record-completion branch only.
import run_mc_untrimmed  # noqa: E402

#: The one envelope minted before issue #288's fix. Its `samples` field
#: records an absolute path from the machine that produced it. It is
#: deliberately NOT repaired -- evidence records are append-only -- so it is
#: named here as a closed set of one rather than letting the check below be
#: weakened to "some envelopes may leak".
GRANDFATHERED_ABSOLUTE_SAMPLES = {"20260817-121131-d7d85b6-klt-yield.json"}


class RunKltYieldInvocation(unittest.TestCase):
    """`run_klt_yield` must invoke `klt yield` repo-relatively, from the root."""

    def _capture(self, sample_set_path: Path) -> tuple[list[str], Path]:
        captured: dict[str, object] = {}

        def fake_run(argv, **kwargs):
            captured["argv"] = argv
            captured["cwd"] = kwargs.get("cwd")
            return subprocess.CompletedProcess(argv, 0, stdout="{}", stderr="")

        real_run = emit_klt_yield.subprocess.run
        emit_klt_yield.subprocess.run = fake_run
        try:
            emit_klt_yield.run_klt_yield(sample_set_path)
        finally:
            emit_klt_yield.subprocess.run = real_run
        return list(captured["argv"]), Path(str(captured["cwd"]))

    def test_sample_set_path_is_repo_relative(self):
        target = RECORDS_DIR / "20260817-121131-d7d85b6-klt-yield-input.json"
        argv, _cwd = self._capture(target)
        self.assertEqual(argv[:2], ["klt", "yield"])
        path_arg = argv[2]
        self.assertFalse(
            Path(path_arg).is_absolute(),
            f"klt yield was invoked with an absolute path ({path_arg}); it echoes "
            "that path into the evidence record's own `samples` field",
        )
        self.assertEqual(
            path_arg,
            "sim/monte-carlo-untrimmed/records/"
            "20260817-121131-d7d85b6-klt-yield-input.json",
        )

    def test_invoked_from_repo_root(self):
        """The relative path above is only meaningful with a matching cwd."""
        target = RECORDS_DIR / "20260817-121131-d7d85b6-klt-yield-input.json"
        argv, cwd = self._capture(target)
        self.assertEqual(cwd.resolve(), REPO_ROOT)
        self.assertTrue(
            (cwd / argv[2]).is_file(),
            "the path handed to klt yield does not resolve against the cwd it "
            "was handed with -- the two must be changed together",
        )


class RemintIsAppendOnly(unittest.TestCase):
    """`--envelope-id` must refuse to overwrite an existing record."""

    def test_refuses_to_clobber_an_existing_envelope(self):
        with tempfile.TemporaryDirectory() as tmp:
            # Point the module's records dir at a scratch copy so the test
            # cannot touch committed evidence even if it misbehaves.
            scratch = Path(tmp)
            (scratch / "records").mkdir()
            (scratch / "records" / "20260101-000000-abc1234.json").write_text("{}\n")
            (scratch / "records" / "20260202-000000-def5678-klt-yield.json").write_text(
                "{}\n"
            )
            real_here = emit_klt_yield.HERE
            emit_klt_yield.HERE = scratch
            try:
                with contextlib.redirect_stderr(io.StringIO()) as err:
                    rc = emit_klt_yield.main(
                        [
                            "20260101-000000-abc1234",
                            "--envelope-id",
                            "20260202-000000-def5678",
                        ]
                    )
            finally:
                emit_klt_yield.HERE = real_here
            self.assertIn("append-only", err.getvalue())
            self.assertEqual(rc, 1)
            self.assertEqual(
                (scratch / "records" / "20260202-000000-def5678-klt-yield.json").read_text(),
                "{}\n",
                "an existing envelope was overwritten; records/* is append-only",
            )

    def test_rejects_a_malformed_envelope_id(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            emit_klt_yield.main(
                ["20260817-121131-d7d85b6", "--envelope-id", "not-a-record-id"]
            )


#: A stand-in `klt yield --format json` payload: just the fields the emitter
#: reads back after the run (issue #713's regression fixture).
FAKE_KLT_YIELD = json.dumps(
    {
        "samples": "sim/monte-carlo-untrimmed/records/-klt-yield-input.json",
        "status": "ok",
        "measurement_count": 1,
        "source": {"sample_count": 4},
        "measurements": [
            {
                "name": "vout_all_27c",
                "n": 4,
                "yield": {
                    "empirical": {
                        "estimate": 1.0,
                        "confidence_interval": {"low": 1.0, "high": 1.0},
                        "confidence": 0.95,
                    }
                },
                "capability": {"cpk": 1.0},
            }
        ],
    }
)


class BareEmissionIsAppendOnly(unittest.TestCase):
    """A bare `emit_klt_yield.py <record_id>` must refuse to rewrite an envelope.

    Issue #713: the collision check used to run only on the `--envelope-id`
    path, so a second bare run on a record that already had an envelope
    rewrote `<record_id>-klt-yield{-input}.json` *and* the record pair in
    place -- exit 0, nothing on stderr. That is the in-place rewrite of
    signoff-cited evidence that `sim/README.md`'s append-only rule exists to
    prevent. The fixture is the signoff-cited record itself, copied into a
    scratch tree, so the test can let a misbehaving emitter go all the way to
    its writes without committed evidence ever being at risk.
    """

    RECORD = "20260817-121131-d7d85b6"
    INPUT = f"{RECORD}-klt-yield-input.json"
    ENVELOPE = f"{RECORD}-klt-yield.json"
    NEW_ID = "20990101-000000-0000713"

    def _scratch(self, root: Path, *envelope_files: str) -> Path:
        """A scratch tree holding the real record pair plus the named envelope
        files, and synthetic converged corner samples so that an emission
        which *does* go ahead has everything it needs to reach its writes --
        the regression must fail because bytes changed, not because some
        unrelated input was missing."""
        records = root / "records"
        records.mkdir()
        for name in (f"{self.RECORD}.json", f"{self.RECORD}.md", *envelope_files):
            shutil.copy2(RECORDS_DIR / name, records / name)
        corners = root / "corners" / self.RECORD
        corners.mkdir(parents=True)
        for t in emit_klt_yield.TEMPS_C:
            (corners / f"{emit_klt_yield.corner_id_for(t)}.samples.json").write_text(
                json.dumps({"samples": [{"vout": 1.2, "vgdrv": 2.0}] * 4})
            )
        return records

    @staticmethod
    def _tree(root: Path) -> dict[str, bytes]:
        return {
            str(p.relative_to(root)): p.read_bytes()
            for p in sorted(root.rglob("*"))
            if p.is_file()
        }

    def _run(self, root: Path, argv: list[str]) -> tuple[int, str, str, set[str]]:
        """`main(argv)` against the scratch tree with `klt` present and `klt
        yield` stubbed, so a run that is *not* refused goes all the way to
        its writes. Returns `(rc, stdout, stderr, stages that ran)`."""
        ran: set[str] = set()

        def fake_which(name: str) -> str:
            ran.add("which")
            return "/fake/bin/klt"

        def fake_klt_yield(sample_set_path: Path) -> subprocess.CompletedProcess[str]:
            ran.add("klt_yield")
            return subprocess.CompletedProcess([], 0, stdout=FAKE_KLT_YIELD + "\n", stderr="")

        real_here, real_which, real_run = (
            emit_klt_yield.HERE,
            emit_klt_yield.shutil.which,
            emit_klt_yield.run_klt_yield,
        )
        emit_klt_yield.HERE = root
        emit_klt_yield.shutil.which = fake_which
        emit_klt_yield.run_klt_yield = fake_klt_yield
        out, err = io.StringIO(), io.StringIO()
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                rc = emit_klt_yield.main(argv)
        finally:
            emit_klt_yield.HERE = real_here
            emit_klt_yield.shutil.which = real_which
            emit_klt_yield.run_klt_yield = real_run
        return rc, out.getvalue(), err.getvalue(), ran

    def test_bare_rerun_refuses_and_rewrites_nothing(self):
        """The issue #713 regression: record plus envelope already on disk."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._scratch(root, self.INPUT, self.ENVELOPE)
            before = self._tree(root)
            rc, _out, err, ran = self._run(root, [self.RECORD])
            self.assertEqual(rc, 1)
            self.assertIn("append-only", err)
            self.assertIn(self.INPUT, err)
            self.assertIn("--envelope-id <new_id>", err)
            self.assertIn("delete the uncommitted file", err)
            # Refused before the `klt` probe and before any write -- the
            # record pair's re-render included.
            self.assertEqual(ran, set())
            self.assertEqual(self._tree(root), before, "a bare re-run wrote something")

    def test_envelope_alone_is_a_collision(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._scratch(root, self.ENVELOPE)
            before = self._tree(root)
            rc, _out, err, ran = self._run(root, [self.RECORD])
            self.assertEqual(rc, 1)
            self.assertIn(self.ENVELOPE, err)
            self.assertNotIn(self.INPUT, err)
            self.assertEqual(ran, set())
            self.assertEqual(self._tree(root), before)

    def test_input_sidecar_alone_is_a_collision(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._scratch(root, self.INPUT)
            before = self._tree(root)
            rc, _out, err, ran = self._run(root, [self.RECORD])
            self.assertEqual(rc, 1)
            self.assertIn(self.INPUT, err)
            self.assertNotIn(self.ENVELOPE, err)
            self.assertEqual(ran, set())
            self.assertEqual(self._tree(root), before)

    def test_first_emission_proceeds_as_before(self):
        """No envelope on disk: the guard stays out of the way, and the bare
        emission still writes the envelope and completes the record pair."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            records = self._scratch(root)
            rc, out, err, ran = self._run(root, [self.RECORD])
            self.assertEqual(rc, 0, err)
            self.assertEqual(ran, {"which", "klt_yield"})
            for name in (self.INPUT, self.ENVELOPE):
                self.assertTrue((records / name).is_file(), f"{name} was not written")
            self.assertIn("record updated:", out)

    def test_the_advised_remint_under_a_new_id_succeeds(self):
        """The refusal points at `--envelope-id <new_id>`: following it must
        mint the new envelope beside the old one and touch nothing else."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            records = self._scratch(root, self.INPUT, self.ENVELOPE)
            before = self._tree(root)
            rc, _out, err, ran = self._run(root, [self.RECORD, "--envelope-id", self.NEW_ID])
            self.assertEqual(rc, 0, err)
            self.assertEqual(ran, {"which", "klt_yield"})
            for name in (
                f"{self.NEW_ID}-klt-yield-input.json",
                f"{self.NEW_ID}-klt-yield.json",
                f"{self.NEW_ID}-klt-yield.md",
            ):
                self.assertTrue((records / name).is_file(), f"{name} was not written")
            after = self._tree(root)
            for path, content in before.items():
                self.assertEqual(after[path], content, f"{path} was rewritten by a re-mint")


class CommittedEnvelopesArePortable(unittest.TestCase):
    """Every committed yield envelope but the grandfathered one is portable."""

    def test_samples_paths_are_repo_relative_and_resolve(self):
        envelopes = sorted(RECORDS_DIR.glob("*-klt-yield.json"))
        self.assertTrue(envelopes, "no klt yield envelopes found to check")
        checked = 0
        for envelope in envelopes:
            if envelope.name in GRANDFATHERED_ABSOLUTE_SAMPLES:
                continue
            with self.subTest(envelope=envelope.name):
                samples = json.loads(envelope.read_text()).get("samples")
                self.assertIsInstance(samples, str)
                self.assertFalse(
                    Path(samples).is_absolute(),
                    f"{envelope.name} records an absolute `samples` path, which "
                    "klt signoff cannot resolve on any other machine",
                )
                self.assertTrue(
                    (REPO_ROOT / samples).is_file(),
                    f"{envelope.name}'s `samples` path does not resolve from the "
                    "repo root",
                )
                checked += 1
        self.assertGreater(checked, 0, "every envelope was grandfathered")

    def test_grandfathered_envelope_is_still_the_leaking_one(self):
        """Guards the exemption itself: it must stay a statement of fact.

        If the pre-fix envelope were ever repaired in place (violating the
        append-only rule) or re-minted under the same name, this exemption
        would silently start excusing a compliant file -- and the next real
        leak could then be added to the set without anyone noticing.
        """
        for name in GRANDFATHERED_ABSOLUTE_SAMPLES:
            path = RECORDS_DIR / name
            self.assertTrue(path.is_file(), f"{name} is missing; evidence is append-only")
            samples = json.loads(path.read_text()).get("samples")
            self.assertTrue(
                Path(samples).is_absolute(),
                f"{name} no longer leaks an absolute path -- drop it from "
                "GRANDFATHERED_ABSOLUTE_SAMPLES rather than leaving a dead exemption",
            )


#: A minimal `klt yield --format json` payload: just the fields the renderers
#: read. Shape per the committed envelopes under records/.
PAYLOAD = {
    "samples": "sim/monte-carlo-untrimmed/records/20260923-062524-1e38c62-klt-yield-input.json",
    "status": "reported",
    "measurement_count": 1,
    "source": {"kind": "sample-set", "sample_count": 4},
    "measurements": [
        {
            "name": "vout_all_27c",
            "n": 4,
            "yield": {
                "empirical": {"estimate": 0.75, "confidence_interval": {"low": 0.3, "high": 0.95}}
            },
            "capability": {"cpk": 0.4},
            "sample_size": {"verdict": "insufficient"},
            "warnings": ["only 4 samples"],
        }
    ],
    "warnings": [],
}

SOURCE_RECORD = "20260817-121131-d7d85b6"
FIRST_REMINT = "20260923-062524-1e38c62"
SECOND_REMINT = "20261128-120000-abcdef1"
OTHER_RECORD = "20261104-192509-4193f7c5"

#: Prose `render_klt_yield_section` used to hardcode into its no-envelope
#: branch. None of it follows from two absent files, so none may come back.
SECTION_FROZEN_CLAIMS = (
    "0.2.0",
    "not on PATH",
    "not available",
    "figures below",
    "Clopper-Pearson",
    "Cpk",
    "has not been run",
    "exited non-zero",
)

#: Issue #288's one-off re-mint story, which `render_remint_note` used to
#: hardcode into every note regardless of what was on file or why.
NOTE_FROZEN_CLAIMS = (
    "0.2.0",
    "not on PATH",
    "absolute, machine-local",
    "figures unchanged",
    "Why re-minted",
    "#288",
    "stays committed",
)


def _scratch_harness(testcase: unittest.TestCase) -> Path:
    """A stand-in for ``emit_klt_yield.HERE``: a scratch dir holding an empty
    ``records/``, removed after the test."""
    tmp = tempfile.TemporaryDirectory()
    testcase.addCleanup(tmp.cleanup)
    (Path(tmp.name) / "records").mkdir()
    return Path(tmp.name)


def _write_envelope(records: Path, envelope_id: str) -> None:
    (records / f"{envelope_id}-klt-yield-input.json").write_text("{}\n")
    (records / f"{envelope_id}-klt-yield.json").write_text(json.dumps(PAYLOAD) + "\n")


def _write_remint_note(records: Path, envelope_id: str, source: str, **kwargs) -> str:
    """Write ``<envelope_id>-klt-yield.md`` with the real renderer, so the
    provenance line `latest_prior_envelope` parses is the one actually minted."""
    note = emit_klt_yield.render_remint_note(
        envelope_id=envelope_id, record_id=source, payload=PAYLOAD, **kwargs
    )
    (records / f"{envelope_id}-klt-yield.md").write_text(note)
    return note


class RenderKltYieldSection(unittest.TestCase):
    """`run_mc_untrimmed.render_klt_yield_section` must not diagnose from absent files."""

    def _render(self, scratch: Path, record_id: str) -> str:
        with mock.patch.object(run_mc_untrimmed, "HERE", scratch):
            return "\n".join(run_mc_untrimmed.render_klt_yield_section(record_id))

    def test_no_envelope_states_what_is_missing_and_nothing_more(self):
        section = self._render(_scratch_harness(self), SOURCE_RECORD)
        for claim in SECTION_FROZEN_CLAIMS:
            with self.subTest(claim=claim):
                self.assertNotIn(claim, section)
        self.assertIn(f"`{SOURCE_RECORD}-klt-yield-input.json` is missing", section)
        self.assertIn(f"`{SOURCE_RECORD}-klt-yield.json` is missing", section)
        # The empirical yield table is rendered above this section; the old
        # text pointed readers "below" for figures that were never there.
        self.assertIn("yield figures in the table above", section)
        self.assertIn("ngspice empirical in-window fractions", section)
        self.assertIn("Both files are needed to display the `klt yield` cross-check", section)

    def test_present_envelope_renders_the_klt_figures(self):
        scratch = _scratch_harness(self)
        _write_envelope(scratch / "records", SOURCE_RECORD)
        section = self._render(scratch, SOURCE_RECORD)
        self.assertIn("Machine-checkable envelope emitted by", section)
        self.assertIn(
            "| `vout_all_27c` | 4 | 0.7500 | [0.3000, 0.9500] | 0.4000 | insufficient |",
            section,
        )
        self.assertIn("only 4 samples", section)
        self.assertNotIn("is missing", section)

    def test_input_only_reports_the_missing_envelope(self):
        scratch = _scratch_harness(self)
        (scratch / "records" / f"{SOURCE_RECORD}-klt-yield-input.json").write_text("{}\n")
        section = self._render(scratch, SOURCE_RECORD)
        self.assertIn(f"`{SOURCE_RECORD}-klt-yield-input.json` is present", section)
        self.assertIn(f"`{SOURCE_RECORD}-klt-yield.json` is missing", section)

    def test_envelope_only_reports_the_missing_input(self):
        scratch = _scratch_harness(self)
        (scratch / "records" / f"{SOURCE_RECORD}-klt-yield.json").write_text(json.dumps(PAYLOAD))
        section = self._render(scratch, SOURCE_RECORD)
        self.assertIn(f"`{SOURCE_RECORD}-klt-yield-input.json` is missing", section)
        self.assertIn(f"`{SOURCE_RECORD}-klt-yield.json` is present", section)

    def test_foreign_envelope_is_neither_displayed_nor_linked(self):
        scratch = _scratch_harness(self)
        records = scratch / "records"
        _write_envelope(records, OTHER_RECORD)
        _write_remint_note(records, OTHER_RECORD, SOURCE_RECORD, superseded=None)
        section = self._render(scratch, OTHER_RECORD)
        self.assertIn(SOURCE_RECORD, section)
        self.assertNotIn("vout_all_27c", section)
        with mock.patch.object(run_mc_untrimmed, "HERE", scratch):
            self.assertEqual(run_mc_untrimmed.klt_yield_links(OTHER_RECORD), [])


class RenderRemintNote(unittest.TestCase):
    """`render_remint_note` must not narrate a story it was not told."""

    def _render(self, **kwargs) -> str:
        return emit_klt_yield.render_remint_note(
            envelope_id=SECOND_REMINT, record_id=SOURCE_RECORD, payload=PAYLOAD, **kwargs
        )

    def test_without_superseded_envelope_invents_neither_one_nor_a_reason(self):
        note = self._render(superseded=None)
        self.assertIn("- **Supersedes**: (none", note)
        self.assertIn("- **Reason**: No reason given.\n", note)
        for claim in NOTE_FROZEN_CLAIMS:
            with self.subTest(claim=claim):
                self.assertNotIn(claim, note)
        # The old note described "the superseded envelope" two lines under
        # "Supersedes: (none)" -- a contradiction, not a breadcrumb.
        self.assertNotIn("superseded envelope", note)
        self.assertIn("| `vout_all_27c` | 4 | 0.7500 | [0.3000, 0.9500] | 0.4000 |", note)
        self.assertIn("`klt yield`'s output for this invocation", note)

    def test_with_a_portable_superseded_envelope_names_it_and_asserts_nothing_else(self):
        superseded = RECORDS_DIR / f"{FIRST_REMINT}-klt-yield.json"
        note = self._render(superseded=superseded)
        self.assertIn(f"- **Supersedes**: `{FIRST_REMINT}-klt-yield.json`", note)
        self.assertIn("this invocation leaves it untouched", note)
        for claim in NOTE_FROZEN_CLAIMS:
            with self.subTest(claim=claim):
                self.assertNotIn(claim, note)

    def test_reason_is_the_callers_verbatim(self):
        why = "klt bumped; the capability block's field set changed"
        note = self._render(superseded=None, reason=why)
        self.assertIn(f"- **Reason**: {why}", note)
        self.assertNotIn("No reason given.", note)

    def test_multiline_reason_stays_one_list_item(self):
        note = self._render(superseded=None, reason="klt bumped,\n  re-graded")
        self.assertIn("- **Reason**: klt bumped, re-graded\n", note)

    def test_blank_reason_reads_as_none_given(self):
        note = self._render(superseded=None, reason="  \n")
        self.assertIn("- **Reason**: No reason given.\n", note)

    def test_both_given(self):
        superseded = RECORDS_DIR / f"{FIRST_REMINT}-klt-yield.json"
        note = self._render(superseded=superseded, reason="klt bumped")
        self.assertIn(f"- **Supersedes**: `{FIRST_REMINT}-klt-yield.json`", note)
        self.assertIn("- **Reason**: klt bumped\n", note)


class LatestPriorEnvelope(unittest.TestCase):
    """A re-mint supersedes the newest envelope for its source record."""

    def _latest(self, scratch: Path, record_id: str):
        with mock.patch.object(emit_klt_yield, "HERE", scratch):
            return emit_klt_yield.latest_prior_envelope(record_id)

    def test_none_when_no_envelope_was_ever_minted(self):
        self.assertIsNone(self._latest(_scratch_harness(self), SOURCE_RECORD))

    def test_resolves_the_historical_issue_288_remint(self):
        scratch = _scratch_harness(self)
        records = scratch / "records"
        for name in (
            f"{SOURCE_RECORD}-klt-yield.json",
            f"{FIRST_REMINT}-klt-yield.json",
            f"{FIRST_REMINT}-klt-yield.md",
        ):
            shutil.copyfile(RECORDS_DIR / name, records / name)
        self.assertEqual(
            self._latest(scratch, SOURCE_RECORD), records / f"{FIRST_REMINT}-klt-yield.json"
        )

    def test_falls_back_to_the_source_records_own_envelope(self):
        scratch = _scratch_harness(self)
        _write_envelope(scratch / "records", SOURCE_RECORD)
        own = scratch / "records" / f"{SOURCE_RECORD}-klt-yield.json"
        self.assertEqual(self._latest(scratch, SOURCE_RECORD), own)

    def test_prefers_the_newest_remint_of_the_same_source_record(self):
        scratch = _scratch_harness(self)
        records = scratch / "records"
        _write_envelope(records, SOURCE_RECORD)
        _write_envelope(records, FIRST_REMINT)
        _write_remint_note(
            records,
            FIRST_REMINT,
            SOURCE_RECORD,
            superseded=records / f"{SOURCE_RECORD}-klt-yield.json",
        )
        self.assertEqual(
            self._latest(scratch, SOURCE_RECORD), records / f"{FIRST_REMINT}-klt-yield.json"
        )

    def test_two_remints_resolve_to_the_later(self):
        scratch = _scratch_harness(self)
        records = scratch / "records"
        for envelope_id in (SOURCE_RECORD, FIRST_REMINT, SECOND_REMINT):
            _write_envelope(records, envelope_id)
        _write_remint_note(records, FIRST_REMINT, SOURCE_RECORD, superseded=None)
        _write_remint_note(
            records,
            SECOND_REMINT,
            SOURCE_RECORD,
            superseded=records / f"{FIRST_REMINT}-klt-yield.json",
        )
        self.assertEqual(
            self._latest(scratch, SOURCE_RECORD), records / f"{SECOND_REMINT}-klt-yield.json"
        )

    def test_ignores_remints_of_other_source_records(self):
        scratch = _scratch_harness(self)
        records = scratch / "records"
        _write_envelope(records, OTHER_RECORD)
        _write_envelope(records, FIRST_REMINT)
        _write_remint_note(
            records,
            FIRST_REMINT,
            OTHER_RECORD,
            superseded=records / f"{OTHER_RECORD}-klt-yield.json",
        )
        self.assertIsNone(self._latest(scratch, SOURCE_RECORD))

    def test_a_note_without_its_envelope_is_not_a_candidate(self):
        scratch = _scratch_harness(self)
        records = scratch / "records"
        _write_envelope(records, SOURCE_RECORD)
        _write_remint_note(records, FIRST_REMINT, SOURCE_RECORD, superseded=None)
        self.assertEqual(
            self._latest(scratch, SOURCE_RECORD), records / f"{SOURCE_RECORD}-klt-yield.json"
        )

    def test_note_takes_precedence_over_a_colliding_source_id(self):
        scratch = _scratch_harness(self)
        records = scratch / "records"
        _write_envelope(records, OTHER_RECORD)
        _write_remint_note(records, OTHER_RECORD, SOURCE_RECORD, superseded=None)
        self.assertEqual(
            self._latest(scratch, SOURCE_RECORD), records / f"{OTHER_RECORD}-klt-yield.json"
        )
        self.assertIsNone(self._latest(scratch, OTHER_RECORD))


class RemintMainWiring(unittest.TestCase):
    """`main` feeds `--envelope-id` re-mints the newest prior envelope and the
    caller's `--reason`, driving a fake `klt` so nothing touches committed
    evidence or needs the real tool."""

    def _remint(self, scratch: Path, argv: list[str]) -> int:
        out, err = io.StringIO(), io.StringIO()
        fake = subprocess.CompletedProcess([], 0, stdout=json.dumps(PAYLOAD) + "\n", stderr="")
        patches = (
            mock.patch.object(emit_klt_yield, "HERE", scratch),
            mock.patch.object(emit_klt_yield.shutil, "which", return_value="/usr/bin/klt"),
            mock.patch.object(
                emit_klt_yield, "build_sample_set", return_value={"measurements": []}
            ),
            mock.patch.object(emit_klt_yield, "run_klt_yield", return_value=fake),
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(err),
        )
        with contextlib.ExitStack() as stack:
            for patch in patches:
                stack.enter_context(patch)
            return emit_klt_yield.main(argv)

    def _scratch(self) -> Path:
        scratch = _scratch_harness(self)
        (scratch / "records" / f"{SOURCE_RECORD}.json").write_text("{}\n")
        return scratch

    def test_note_names_the_newest_prior_envelope_and_the_reason(self):
        scratch = self._scratch()
        records = scratch / "records"
        _write_envelope(records, SOURCE_RECORD)
        _write_envelope(records, FIRST_REMINT)
        _write_remint_note(records, FIRST_REMINT, SOURCE_RECORD, superseded=None)
        rc = self._remint(
            scratch, [SOURCE_RECORD, "--envelope-id", SECOND_REMINT, "--reason", "klt bumped"]
        )
        self.assertEqual(rc, 0)
        note = (records / f"{SECOND_REMINT}-klt-yield.md").read_text()
        self.assertIn(f"- **Supersedes**: `{FIRST_REMINT}-klt-yield.json`", note)
        self.assertIn("- **Reason**: klt bumped\n", note)
        for claim in NOTE_FROZEN_CLAIMS:
            with self.subTest(claim=claim):
                self.assertNotIn(claim, note)
        minted = (records / f"{SECOND_REMINT}-klt-yield.json").read_text()
        self.assertEqual(minted, json.dumps(PAYLOAD) + "\n")

    def test_note_without_reason_or_prior_envelope_says_so(self):
        scratch = self._scratch()
        rc = self._remint(scratch, [SOURCE_RECORD, "--envelope-id", SECOND_REMINT])
        self.assertEqual(rc, 0)
        note = (scratch / "records" / f"{SECOND_REMINT}-klt-yield.md").read_text()
        self.assertIn("- **Supersedes**: (none", note)
        self.assertIn("- **Reason**: No reason given.\n", note)

    def test_invalid_remint_leaves_source_evidence_intact(self):
        scratch = _scratch_harness(self)
        records = scratch / "records"
        for suffix in (".json", ".md", "-klt-yield-input.json", "-klt-yield.json"):
            name = f"{SOURCE_RECORD}{suffix}"
            shutil.copyfile(RECORDS_DIR / name, records / name)

        original = {p.name: p.read_bytes() for p in records.iterdir()}
        for envelope_id in (SOURCE_RECORD, "", SECOND_REMINT + "\n"):
            with self.subTest(envelope_id=envelope_id):
                argv = [SOURCE_RECORD, "--envelope-id", envelope_id, "--reason", "regrade"]
                with self.assertRaises(SystemExit) as cm:
                    self._remint(scratch, argv)
                self.assertEqual(cm.exception.code, 2)
                self.assertEqual({p.name: p.read_bytes() for p in records.iterdir()}, original)

    def test_another_source_reserves_its_id_before_it_has_an_envelope(self):
        for suffixes in ((".json", ".md"), (".json",), (".md",)):
            with self.subTest(suffixes=suffixes):
                scratch = _scratch_harness(self)
                records = scratch / "records"
                names = [f"{SOURCE_RECORD}.json", f"{SOURCE_RECORD}.md"]
                names.extend(OTHER_RECORD + suffix for suffix in suffixes)
                for name in names:
                    shutil.copyfile(RECORDS_DIR / name, records / name)
                before = {p.name: p.read_bytes() for p in records.iterdir()}
                rc = self._remint(scratch, [SOURCE_RECORD, "--envelope-id", OTHER_RECORD])
                self.assertEqual(rc, 1)
                self.assertEqual({p.name: p.read_bytes() for p in records.iterdir()}, before)

    def test_ordinary_emission_preserves_a_foreign_remint(self):
        scratch = _scratch_harness(self)
        records = scratch / "records"
        for suffix in (".json", ".md"):
            name = OTHER_RECORD + suffix
            shutil.copyfile(RECORDS_DIR / name, records / name)
        _write_envelope(records, OTHER_RECORD)
        _write_remint_note(records, OTHER_RECORD, SOURCE_RECORD, superseded=None)
        before = {p.name: p.read_bytes() for p in records.iterdir()}
        self.assertEqual(self._remint(scratch, [OTHER_RECORD]), 1)
        self.assertEqual({p.name: p.read_bytes() for p in records.iterdir()}, before)

    def test_reason_without_envelope_id_is_a_usage_error(self):
        """Without `--envelope-id` no note is written, so a reason would be
        silently dropped -- refuse instead."""
        with contextlib.redirect_stderr(io.StringIO()) as err:
            with self.assertRaises(SystemExit) as cm:
                emit_klt_yield.main([SOURCE_RECORD, "--reason", "klt bumped"])
        self.assertEqual(cm.exception.code, 2)
        self.assertIn("--reason", err.getvalue())


class CensoredAndNegativeControl(unittest.TestCase):
    """The sample set declares what the record holds (issue #435): each
    measurement's count of draws that never reached the operating solution
    (``censored``), and -- for a yield campaign -- the seeded negative control
    the record declares, read back from the record's own control points.

    A `klt yield` envelope is graded on its own self-report, so a control that
    is dropped, invented, or declared for a variant that is not degraded would
    turn a graded verdict into a fiction; these tests keep the three apart."""

    RECORD = "20270101-000000-0000435"
    SCALE = klt_yield_common.NEGATIVE_CONTROL_MISMATCH_FACTOR
    IN_WINDOW, OUT_OF_WINDOW, NOT_OPERATING = 1.20, 1.30, 0.0

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.records = self.root / "records"
        self.records.mkdir()
        self.corners = self.root / "corners" / self.RECORD
        self.corners.mkdir(parents=True)
        self.description = klt_yield_common.negative_control_description()
        # `build_sample_set()` reads `HERE / "corners"`: point it at the scratch tree
        # for the whole test, so a direct call cannot touch committed evidence.
        self.addCleanup(setattr, emit_klt_yield, "HERE", emit_klt_yield.HERE)
        emit_klt_yield.HERE = self.root

    def _write_point(self, corner_id: str, vouts: list[float]) -> None:
        (self.corners / f"{corner_id}.samples.json").write_text(
            json.dumps({"samples": [{"vout": v, "vgdrv": 2.0} for v in vouts]})
        )

    def _write_record(self, *, control_points: bool, declaration: dict | None) -> dict:
        points = [
            {
                "corner_id": emit_klt_yield.corner_id_for(t),
                "role": "mismatch",
                "temperature_c": t,
                "mismatch_factor": 1.0,
            }
            for t in emit_klt_yield.TEMPS_C
        ]
        if control_points:
            points += [
                {
                    "corner_id": klt_yield_common.negative_control_corner_id_for(t),
                    "role": klt_yield_common.NEGATIVE_CONTROL_ROLE,
                    "temperature_c": t,
                    "mismatch_factor": self.SCALE,
                }
                for t in emit_klt_yield.TEMPS_C
            ]
        record = {"record_id": self.RECORD, "points": points, "links": {}, "experiment": {}}
        if declaration is not None:
            record["experiment"]["yield_campaign"] = {"negative_control": declaration}
        (self.records / f"{self.RECORD}.json").write_text(json.dumps(record))
        (self.records / f"{self.RECORD}.md").write_text("# stand-in record\n")
        return record

    def _declaration(self, **overrides) -> dict:
        return {
            "mismatch_factor": self.SCALE,
            "description": self.description,
            "samples": 6,
            **overrides,
        }

    def _write_campaign_draws(self, nominal, control) -> None:
        for t in emit_klt_yield.TEMPS_C:
            self._write_point(emit_klt_yield.corner_id_for(t), nominal)
            self._write_point(klt_yield_common.negative_control_corner_id_for(t), control)

    def _run_main(self, argv: list[str]) -> tuple[int, str, set[str]]:
        """`main(argv)` against the scratch tree with `klt` present and `klt
        yield` stubbed; returns ``(rc, stderr, stages that ran)``."""
        ran: set[str] = set()

        def fake_klt_yield(sample_set_path: Path) -> subprocess.CompletedProcess[str]:
            ran.add("klt_yield")
            return subprocess.CompletedProcess([], 0, stdout=FAKE_KLT_YIELD + "\n", stderr="")

        real = emit_klt_yield.HERE, emit_klt_yield.shutil.which, emit_klt_yield.run_klt_yield
        emit_klt_yield.HERE = self.root
        emit_klt_yield.shutil.which = lambda name: "/fake/bin/klt"
        emit_klt_yield.run_klt_yield = fake_klt_yield
        out, err = io.StringIO(), io.StringIO()
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                    mock.patch.object(run_mc_untrimmed, "klt_yield_links", return_value=[]), \
                    mock.patch.object(run_mc_untrimmed, "render_record", return_value="# r\n"):
                rc = emit_klt_yield.main(argv)
        finally:
            emit_klt_yield.HERE, emit_klt_yield.shutil.which, emit_klt_yield.run_klt_yield = real
        return rc, err.getvalue(), ran

    def test_every_measurement_declares_its_censored_count(self):
        self._write_record(control_points=False, declaration=None)
        for t in emit_klt_yield.TEMPS_C:
            self._write_point(emit_klt_yield.corner_id_for(t), [self.IN_WINDOW] * 7 + [self.NOT_OPERATING] * 3)
        doc = emit_klt_yield.build_sample_set(self.RECORD, self._write_record(control_points=False, declaration=None))
        self.assertEqual([m["name"] for m in doc["measurements"]],
                         [emit_klt_yield.measurement_name(t) for t in emit_klt_yield.TEMPS_C])
        for m in doc["measurements"]:
            with self.subTest(measurement=m["name"]):
                self.assertEqual((len(m["samples"]), m["censored"]), (7, 3))
                self.assertEqual(set(m["samples"]), {self.IN_WINDOW})
                self.assertEqual(m["limits"], {"min": 1.176, "max": 1.224})
                self.assertNotIn("negative_control", m)

    def test_a_campaign_record_declares_the_control_it_carries(self):
        record = self._write_record(control_points=True, declaration=self._declaration())
        self._write_campaign_draws(
            [self.IN_WINDOW] * 7 + [self.NOT_OPERATING] * 3,
            [self.IN_WINDOW] * 2 + [self.OUT_OF_WINDOW] * 4,
        )
        doc = emit_klt_yield.build_sample_set(self.RECORD, record)
        for m in doc["measurements"]:
            with self.subTest(measurement=m["name"]):
                control = m["negative_control"]
                self.assertEqual(control["samples"], [self.IN_WINDOW] * 2 + [self.OUT_OF_WINDOW] * 4)
                self.assertEqual(control["censored"], 0)
                # the description is the record's own statement, verbatim
                self.assertEqual(control["description"], self.description)
                self.assertIn(".param mismatch_factor=3", control["description"])
                self.assertEqual(m["censored"], 3)

    def test_a_control_with_non_operating_draws_declares_them_censored(self):
        record = self._write_record(control_points=True, declaration=self._declaration())
        self._write_campaign_draws(
            [self.IN_WINDOW] * 4,
            [self.IN_WINDOW] * 2 + [self.OUT_OF_WINDOW] * 2 + [self.NOT_OPERATING] * 2,
        )
        control = emit_klt_yield.build_sample_set(self.RECORD, record)["measurements"][0]["negative_control"]
        self.assertEqual((len(control["samples"]), control["censored"]), (4, 2))

    def test_read_draws_counts_what_it_excludes_on_both_sample_files(self):
        self._write_point("c", [self.IN_WINDOW, self.NOT_OPERATING, self.OUT_OF_WINDOW, 0.5])
        source, data, converged, censored = klt_yield_common.read_draws(self.corners / "c.log")
        self.assertEqual(source.name, "c.samples.json")
        self.assertEqual(converged, [self.IN_WINDOW, self.OUT_OF_WINDOW])
        self.assertEqual(censored, 2)
        self.assertEqual(klt_yield_common.read_sample_file(self.corners / "c.log"), (source, data, converged))
        self.assertEqual(emit_klt_yield.load_vout_samples(self.corners / "c.log"), converged)
        log = self.corners / "d.log"
        log.write_text(
            "vout = 1.200000\nvgdrv = 2.000000\nvout = 0.000000\nvgdrv = 0.000000\n"
            "vout = 1.300000\nvgdrv = 2.000000\n"
        )
        self.assertEqual(klt_yield_common.read_draws(log)[2:], ([1.2, 1.3], 1))

    def test_a_campaign_that_does_not_carry_its_control_is_refused(self):
        declared = self._declaration()
        cases = {
            "no control points": self._write_record(control_points=False, declaration=declared),
            "scale of one is not a known-bad variant": self._write_record(
                control_points=True, declaration=self._declaration(mismatch_factor=1.0)
            ),
            "control points at another scale": self._write_record(
                control_points=True, declaration=self._declaration(mismatch_factor=4.0)
            ),
            "no description": self._write_record(
                control_points=True, declaration=self._declaration(description="")
            ),
            "control missing a temperature": {
                **self._write_record(control_points=True, declaration=declared),
                "points": self._write_record(control_points=True, declaration=declared)["points"][:-1],
            },
        }
        self._write_campaign_draws([self.IN_WINDOW] * 4, [self.OUT_OF_WINDOW] * 4)
        for why, record in cases.items():
            with self.subTest(why=why):
                with self.assertRaises(ValueError):
                    emit_klt_yield.build_sample_set(self.RECORD, record)

    def test_main_refuses_and_writes_nothing_for_a_campaign_without_its_control(self):
        self._write_record(control_points=False, declaration=self._declaration())
        for t in emit_klt_yield.TEMPS_C:
            self._write_point(emit_klt_yield.corner_id_for(t), [self.IN_WINDOW] * 4)
        before = sorted(p.relative_to(self.root).as_posix() for p in self.root.rglob("*") if p.is_file())
        rc, err, ran = self._run_main([self.RECORD])
        self.assertEqual(rc, 1)
        self.assertIn("no negative-control point for", err)
        self.assertEqual(ran, set(), "klt yield was invoked on a record with no control to declare")
        self.assertEqual(
            sorted(p.relative_to(self.root).as_posix() for p in self.root.rglob("*") if p.is_file()),
            before,
        )

    def test_a_record_without_a_campaign_declares_no_control_in_main(self):
        self._write_record(control_points=False, declaration=None)
        for t in emit_klt_yield.TEMPS_C:
            self._write_point(emit_klt_yield.corner_id_for(t), [self.IN_WINDOW] * 4)
        rc, err, ran = self._run_main([self.RECORD])
        self.assertEqual((rc, ran), (0, {"klt_yield"}), err)
        written = json.loads((self.records / f"{self.RECORD}-klt-yield-input.json").read_text())
        for m in written["measurements"]:
            self.assertEqual(m["censored"], 0)
            self.assertNotIn("negative_control", m)


class RenderNegativeControlRows(unittest.TestCase):
    """`render_negative_control_rows()`: nothing for an envelope that declares
    no control (so older records re-render as written), and the verdict with
    its figures for one that does."""

    @staticmethod
    def _measurement(control):
        return {"name": "vout_all_27c", "negative_control": control}

    def test_no_declared_control_renders_nothing(self):
        for payload in ({}, {"measurements": []},
                        {"measurements": [{"name": "vout_all_27c", "negative_control": None}]},
                        {"measurements": [self._measurement({})]}):
            with self.subTest(payload=payload):
                self.assertEqual(klt_yield_common.render_negative_control_rows(payload), [])

    def test_a_declared_control_renders_its_verdict_with_its_figures(self):
        control = {
            "description": "the same deck with mismatch at 3x the PDK sigma",
            "n": 300,
            "verdict": "detected",
            "nominal_empirical_estimate": 0.9567,
            "yield": {"empirical": {"estimate": 0.5, "confidence_interval": {"low": 0.44, "high": 0.56}}},
        }
        rows = klt_yield_common.render_negative_control_rows(
            {"measurements": [self._measurement(control)]}
        )
        # separated from the measurement table it follows by a blank line
        self.assertEqual(rows[0], "")
        text = "\n".join(rows)
        self.assertIn("| `vout_all_27c` | 300 | 0.5000 | [0.4400, 0.5600] | 0.9567 | detected |", text)
        self.assertIn("- Control variant: the same deck with mismatch at 3x the PDK sigma.", text)
        self.assertIn("`detected` means the control's yield is lower with a confidence interval clear", text)
        # a not_detected control is rendered as that verdict, with the same figures
        control["verdict"] = "not_detected"
        text = "\n".join(klt_yield_common.render_negative_control_rows({"measurements": [self._measurement(control)]}))
        self.assertIn("| `vout_all_27c` | 300 | 0.5000 | [0.4400, 0.5600] | 0.9567 | not_detected |", text)

    def test_a_not_applicable_control_prints_its_reason_and_no_figures(self):
        control = {"verdict": "not_applicable", "reason": "defect is one-sided"}
        rows = klt_yield_common.render_negative_control_rows(
            {"measurements": [self._measurement(control)]}
        )
        self.assertIn("| `vout_all_27c` | not applicable | | | | not_applicable |", "\n".join(rows))
        self.assertIn("- `vout_all_27c` is exempt because: defect is one-sided", rows)


class LocalOnlyImportBoundary(unittest.TestCase):
    """`emit_klt_yield` and `qualify_dr005` are offline readers: importing
    either must load neither the fleet request/collection modules nor the
    runner.

    `qualify_dr005.py`'s docstring promises stdlib + the sibling sample loader
    + `content_hash` + `RATIFIED_VREF_WINDOW_V` only, and `mc_batch.py`'s that
    its separation from `mc_common.py` keeps the local-only consumers free of
    the fleet code. Until issue #811 two top-level edges defeated both:
    `emit_klt_yield` imported `run_mc_untrimmed` (for `render_record`, which
    one branch of `main()` needs) and `mc_common` imported `mc_batch` (for
    `handle_mc_dry_run`), so either reader loaded all seven harness modules.
    Each probe runs in a FRESH interpreter: this process has the runner
    loaded for `RenderKltYieldSection`."""

    #: The modules an offline reader must never pull in: the Spot-batch
    #: request/collection layer and the runner that drives it.
    FLEET = ("mc_batch", "batch_sim", "corner_run", "run_mc_untrimmed")

    def _fleet_loaded_by(self, module: str) -> list[str]:
        probe = (
            "import sys\n"
            f"sys.path.insert(0, {str(SIM_BIN_DIR)!r})\n"
            f"sys.path.insert(0, {str(HARNESS_DIR)!r})\n"
            f"import {module}\n"
            f"print(sorted(n for n in sys.modules if n in {self.FLEET!r}))\n"
        )
        out = subprocess.run(
            [sys.executable, "-c", probe], capture_output=True, text=True, check=True
        )
        return ast.literal_eval(out.stdout)

    def test_importing_either_offline_reader_loads_no_fleet_module(self):
        for module in ("emit_klt_yield", "qualify_dr005"):
            with self.subTest(module=module):
                self.assertEqual(self._fleet_loaded_by(module), [])


if __name__ == "__main__":
    unittest.main()
