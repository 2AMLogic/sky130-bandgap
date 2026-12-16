#!/usr/bin/env python3
"""Unit coverage for `sim/monte-carlo-untrimmed/qualify_dr005.py` (issue #334)."""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[2]
HARNESS_DIR = REPO_ROOT / "sim" / "monte-carlo-untrimmed"
sys.path.insert(0, str(HARNESS_DIR))
import emit_klt_yield as eky  # noqa: E402
import qualify_dr005 as q  # noqa: E402

LO, HI = q.RATIFIED_VREF_WINDOW_V


def draws(mean: float, half: float, n: int) -> list[float]:
    """n values symmetric about mean with sample sigma close to half/3-ish; exact list used verbatim."""
    step = 2 * half / (n - 1)
    return [mean - half + i * step for i in range(n)]


def temps(sets: dict[float, list[float]], req: int = 300) -> list[dict]:
    return [{"temperature_c": t, "requested_n": req, "samples": s} for t, s in sets.items()]


class GradeTests(unittest.TestCase):
    def test_yield_above_floor_but_three_sigma_outside_fails(self) -> None:
        # 70 % tightly inside, 30 % just outside: yield >50 %, sigma large
        s = [1.20] * 210 + [1.24] * 45 + [1.16] * 45
        r = q.grade_temperature(27.0, 300, s)
        self.assertGreater(r["yield_empirical"], 0.5)
        self.assertEqual(r["harness_sanity"], "PASS")
        self.assertFalse(r["three_sigma_inside_window"])
        self.assertEqual(r["spec"], "FAIL")

    def test_shifted_mean_fails_even_with_small_sigma(self) -> None:
        s = [1.2215 + 0.0001 * ((i % 5) - 2) for i in range(300)]
        # sigma ~ 0.14 mV -> 3 sigma ~ 0.4 mV, but mean 1.2215 + ... upper ~1.2219 passes; shift further
        s = [v + 0.0035 for v in s]
        r = q.grade_temperature(27.0, 300, s)
        self.assertEqual(r["spec"], "FAIL")
        self.assertLess(r["margin_upper_mv"], 0)

    def test_tight_centered_sufficient_n_passes_at_temperature_level(self) -> None:
        s = [1.2 + 0.001 * ((i % 7) - 3) for i in range(300)]
        r = q.grade_temperature(27.0, 300, s)
        self.assertEqual(r["spec"], "PASS")
        self.assertEqual(r["yield_empirical"], 1.0)
        self.assertEqual(r["yield_ci95"][1], 1.0)

    def test_exact_boundary_passes_and_epsilon_beyond_fails(self) -> None:
        import statistics
        base = [-1.0, 1.0] * 150  # mean 0, sample sigma s0
        s0 = statistics.stdev(base)
        # scale so that mean + 3 sigma == HI exactly (to floating point): use mean=1.2, half=0.024
        scale = 0.024 / (3 * s0)
        edge = [1.2 + v * scale for v in base]
        r = q.grade_temperature(27.0, 300, edge, window=(1.2 - 0.0240001, 1.2 + 0.0240001))
        self.assertEqual(r["spec"], "PASS")
        r = q.grade_temperature(27.0, 300, edge, window=(1.2 - 0.0239, 1.2 + 0.0239))
        self.assertEqual(r["spec"], "FAIL")
        # inclusive comparison itself
        r = q.grade_temperature(27.0, 300, [1.2] * 300, window=(1.2, 1.2))
        self.assertEqual(r["spec"], "PASS")
        self.assertEqual(r["in_window_n"], 300)

    def test_sanity_floor_boundary_is_inclusive(self) -> None:
        s = [1.2] * 150 + [1.3] * 150
        self.assertEqual(q.grade_temperature(27.0, 300, s)["harness_sanity"], "PASS")
        s = [1.2] * 149 + [1.3] * 151
        self.assertEqual(q.grade_temperature(27.0, 300, s)["harness_sanity"], "FAIL")

    def test_too_few_converged_samples_cannot_pass_but_can_fail(self) -> None:
        tight = [1.2 + 0.0005 * ((i % 5) - 2) for i in range(299)]
        r = q.grade_temperature(27.0, 300, tight)
        self.assertEqual(r["spec"], "INSUFFICIENT_EVIDENCE")
        self.assertFalse(r["n_sufficient"])
        wide = [1.2, 1.25] * 100
        self.assertEqual(q.grade_temperature(27.0, 300, wide)["spec"], "FAIL")

    def test_degenerate_samples_are_insufficient(self) -> None:
        for s in (None, [], [1.2]):
            self.assertEqual(q.grade_temperature(27.0, 300, s)["spec"], "INSUFFICIENT_EVIDENCE")

    def test_clopper_pearson_known_values(self) -> None:
        lo, hi = q.clopper_pearson(189, 238)  # matches committed klt envelope
        self.assertAlmostEqual(lo, 0.7371161, places=5)
        self.assertAlmostEqual(hi, 0.8436333, places=5)
        self.assertEqual(q.clopper_pearson(0, 10)[0], 0.0)
        self.assertEqual(q.clopper_pearson(10, 10)[1], 1.0)


class ComposeTests(unittest.TestCase):
    good = [1.2 + 0.001 * ((i % 7) - 3) for i in range(300)]

    def test_all_good_still_not_pass_without_joint_coverage(self) -> None:
        rec = q.qualify(temps({-40.0: self.good, 27.0: self.good, 125.0: self.good}))
        self.assertEqual(rec["verdicts"]["spec"], "INSUFFICIENT_EVIDENCE")
        self.assertEqual(rec["verdicts"]["harness_sanity"], "PASS")
        rec = q.qualify(temps({-40.0: self.good, 27.0: self.good, 125.0: self.good}),
                        joint_process_mismatch_available=True)
        self.assertEqual(rec["verdicts"]["spec"], "PASS")

    def test_missing_temperature_is_insufficient_not_pass(self) -> None:
        rec = q.qualify(temps({27.0: self.good, 125.0: self.good}), joint_process_mismatch_available=True)
        self.assertEqual(rec["verdicts"]["spec"], "INSUFFICIENT_EVIDENCE")
        self.assertEqual(rec["verdicts"]["evidence_existence"], "INCOMPLETE")

    def test_fail_dominates_insufficient(self) -> None:
        rec = q.qualify(temps({27.0: [1.2, 1.25] * 150, 125.0: self.good[:10]}))
        self.assertEqual(rec["verdicts"]["spec"], "FAIL")

    def test_sanity_pass_and_spec_fail_are_distinct_fields(self) -> None:
        s = [1.20] * 210 + [1.24] * 45 + [1.16] * 45
        rec = q.qualify(temps({-40.0: s, 27.0: s, 125.0: s}), joint_process_mismatch_available=True)
        self.assertEqual(rec["verdicts"]["harness_sanity"], "PASS")
        self.assertEqual(rec["verdicts"]["spec"], "FAIL")

    def test_missing_pair_changes_only_evidence_existence(self) -> None:
        sets = temps({-40.0: self.good, 27.0: self.good, 125.0: self.good})
        with_pair = q.qualify(sets)
        without = q.qualify(sets, klt_yield_pair_available=False)
        self.assertEqual(with_pair["verdicts"]["evidence_existence"], "PRESENT")
        self.assertEqual(without["verdicts"]["evidence_existence"], "INCOMPLETE")
        for key in ("harness_sanity", "spec"):
            self.assertEqual(without["verdicts"][key], with_pair["verdicts"][key])
        without["verdicts"]["evidence_existence"] = "PRESENT"
        self.assertEqual(without, with_pair)


class ProseTests(unittest.TestCase):
    """`conventions()`/`determination()` prose follows the evidence it describes (issue #748).

    Both were unconditional. The conventions said joint process x mismatch
    coverage was UNAVAILABLE whatever `joint_process_mismatch_available` said;
    the determination never named missing joint coverage as the cause of an
    INSUFFICIENT_EVIDENCE verdict and closed with "separate follow-up work"
    even on PASS.
    """

    RID = "20260817-121131-d7d85b6"
    REC = HARNESS_DIR / "records" / f"{RID}-{q.SUFFIX}.json"
    JOINT_ONLY_CAUSE = ("Joint process x mismatch coverage is UNAVAILABLE in the committed evidence; a spec PASS "
                        "is therefore unreachable on it even though every temperature's 3-sigma bounds fit.")
    FOLLOW_UP = ("Circuit correction or broader Monte Carlo (joint process x mismatch, more converged draws) is "
                 "separate follow-up work; DR-005 is not relaxed by this record.")

    def qualify_all(self, **flags: bool) -> dict:
        """Every temperature: 300 converged in-window draws, PASS at the temperature level."""
        return q.qualify(temps({t: draws(1.2, 0.003, 300) for t in eky.TEMPS_C}), **flags)

    def test_committed_fail_record_prose_is_unchanged(self) -> None:
        committed = json.loads(self.REC.read_text())
        qual = committed["qualification"]
        self.assertEqual(qual["verdicts"]["spec"], "FAIL")
        self.assertFalse(qual["joint_process_mismatch_available"])
        self.assertEqual(q.conventions(qual), committed["conventions"])
        self.assertEqual(q.determination(qual), committed["determination"])

    def test_available_joint_coverage_replaces_the_unavailable_bullet(self) -> None:
        unavailable = q.conventions(self.qualify_all())
        available = q.conventions(self.qualify_all(joint_process_mismatch_available=True))
        self.assertEqual(len(available), len(unavailable))
        self.assertEqual(available[:3] + available[4:], unavailable[:3] + unavailable[4:])
        self.assertTrue(available[3].startswith(
            "Joint process x mismatch coverage is AVAILABLE in the committed evidence "
            "(joint_process_mismatch_available = True)"))
        self.assertNotIn("UNAVAILABLE", available[3])
        self.assertNotIn("unreachable", available[3])

    def test_joint_only_insufficient_evidence_names_the_missing_coverage(self) -> None:
        rec = self.qualify_all()
        self.assertEqual(rec["verdicts"]["spec"], "INSUFFICIENT_EVIDENCE")
        s = q.determination(rec)
        self.assertIn(self.JOINT_ONLY_CAUSE, s)
        self.assertIn(self.FOLLOW_UP, s)
        self.assertNotIn("extends outside the window", s)
        self.assertNotIn("Below the required converged N", s)

    def test_short_n_is_not_named_as_a_joint_only_cause(self) -> None:
        rec = q.qualify(temps({-40.0: draws(1.2, 0.003, 300), 27.0: draws(1.2, 0.003, 10),
                               125.0: draws(1.2, 0.003, 300)}))
        self.assertEqual(rec["verdicts"]["spec"], "INSUFFICIENT_EVIDENCE")
        s = q.determination(rec)
        self.assertIn("Below the required converged N: 27 C (10).", s)
        self.assertNotIn(self.JOINT_ONLY_CAUSE, s)

    def test_pass_omits_the_follow_up_work_sentence(self) -> None:
        rec = self.qualify_all(joint_process_mismatch_available=True)
        self.assertEqual(rec["verdicts"]["spec"], "PASS")
        s = q.determination(rec)
        self.assertNotIn("follow-up work", s)
        self.assertNotIn("Circuit correction", s)
        self.assertTrue(s.endswith("DR-005 is not relaxed by this record."))


class SideVerdictProseTests(unittest.TestCase):
    """The harness-sanity and evidence-existence wording follows the computed verdicts (issue #741).

    `determination()` closed with one fixed phrase -- the >=50 % harness sanity floor
    and the T1 item 6 evidence-existence verdict "are unchanged and do not imply spec
    conformance" -- without reading either verdict, so a FAIL or an INCOMPLETE read as
    unchanged. Each verdict is now named with its value, except harness sanity PASS with
    evidence PRESENT: that is the committed record's combination, which keeps the wording
    it was minted with (`records/` is append-only).
    """

    GOOD = {t: draws(1.2, 0.003, 300) for t in eky.TEMPS_C}
    FAILING = [1.2] * 149 + [1.3] * 151
    COMMITTED = ("PASS", "PRESENT")
    COMMITTED_WORDING = ("The >=50 % harness sanity floor and the T1 item 6 evidence-existence verdict are "
                         "unchanged and do not imply spec conformance.")

    def qualifications(self) -> dict[tuple[str, str], dict]:
        """One qualification per reachable (harness sanity, evidence existence) pair."""
        good = temps(self.GOOD)
        failing = temps({t: self.FAILING for t in eky.TEMPS_C})
        return {
            ("PASS", "PRESENT"): q.qualify(good),
            ("PASS", "INCOMPLETE"): q.qualify(good, klt_yield_pair_available=False),
            ("FAIL", "PRESENT"): q.qualify(failing),
            ("FAIL", "INCOMPLETE"): q.qualify(failing, klt_yield_pair_available=False),
            ("INSUFFICIENT_EVIDENCE", "PRESENT"): q.qualify(temps({**self.GOOD, eky.TEMPS_C[-1]: [1.2]})),
            ("INSUFFICIENT_EVIDENCE", "INCOMPLETE"): q.qualify(
                temps({t: self.GOOD[t] for t in eky.TEMPS_C[:-1]})),
        }

    def test_the_committed_combination_keeps_its_minted_wording(self) -> None:
        for joint in (False, True):
            with self.subTest(joint_process_mismatch_available=joint):
                rec = q.qualify(temps(self.GOOD), joint_process_mismatch_available=joint)
                s = q.determination(rec)
                self.assertIn(self.COMMITTED_WORDING, s)
                self.assertNotIn("harness sanity floor verdict", s)

    def test_every_other_combination_names_each_verdict(self) -> None:
        for (sanity, evidence), rec in self.qualifications().items():
            if (sanity, evidence) == self.COMMITTED:
                continue
            with self.subTest(harness_sanity=sanity, evidence_existence=evidence):
                self.assertEqual((rec["verdicts"]["harness_sanity"], rec["verdicts"]["evidence_existence"]),
                                 (sanity, evidence))
                s = q.determination(rec)
                self.assertIn(f"The >=50 % harness sanity floor verdict ({sanity}) and the T1 item 6 "
                              f"evidence-existence verdict ({evidence}) do not imply spec conformance.", s)
                self.assertNotIn("are unchanged", s)

    def test_failed_harness_sanity_determination_in_full(self) -> None:
        rec = self.qualifications()[("FAIL", "PRESENT")]
        self.assertEqual(
            q.determination(rec),
            "DR-005 spec verdict on the committed evidence: **FAIL**. "
            "Mean +/- 3 sigma extends outside the window at -40 C, 27 C, 125 C. "
            "The >=50 % harness sanity floor verdict (FAIL) and the T1 item 6 evidence-existence verdict "
            "(PRESENT) do not imply spec conformance. "
            "Circuit correction or broader Monte Carlo (joint process x mismatch, more converged draws) is "
            "separate follow-up work; DR-005 is not relaxed by this record.")

    def test_module_docstring_conditions_the_unreachable_pass_on_joint_coverage(self) -> None:
        doc = " ".join(q.__doc__.split())
        self.assertIn("When joint process x mismatch coverage is unavailable", doc)
        self.assertNotIn("No joint process x mismatch evidence exists", doc)


def input_json(envelope_id: str) -> str:
    return json.dumps({"measurements": [], "envelope_id": envelope_id}) + "\n"


def envelope_json(envelope_id: str) -> str:
    return json.dumps(
        {
            "samples": f"records/{envelope_id}-klt-yield-input.json",
            "status": "ok",
            "measurement_count": 0,
            "source": {"sample_count": 0},
            "measurements": [],
        }
    ) + "\n"


def remint_note(envelope_id: str, source: str) -> str:
    return eky.render_remint_note(
        envelope_id=envelope_id, record_id=source, payload=json.loads(envelope_json(envelope_id)),
        superseded=None,
    )


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def evidence_row(md: str) -> str:
    [row] = [line for line in md.splitlines() if line.startswith("| evidence existence |")]
    return row


class MintEvidenceTests(unittest.TestCase):
    """`mint()` cites only the `klt yield` pair derived from the record it qualifies (issue #739).

    `mint()` stamped one hard-coded sample-set input -- the issue-#288 re-mint
    of `20260817-121131-d7d85b6` -- into every record, and graded
    `evidence_existence` from converged draws alone, so a record with no
    envelope of its own was published `PRESENT` citing another record's input.
    Each test mints into a scratch harness tree (`records/`, `corners/`).
    """

    RECORD = "20260803-142259-544cc5e"
    OTHER = "20260817-121131-d7d85b6"
    REMINT = "20260923-062524-1e38c62"
    PRESENT_ROW = (
        "| evidence existence | **PRESENT** | committed samples and `klt yield` envelope exist "
        "(T1 item 6; says nothing about conformance) |"
    )
    NO_PAIR = f"no complete `klt yield` input/envelope pair for source record `{RECORD}`"
    TAIL = " (T1 item 6; says nothing about conformance) |"

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name).resolve()
        saved = q.HERE, q.REPO_ROOT

        def restore() -> None:
            q.HERE, q.REPO_ROOT = saved

        self.addCleanup(restore)
        q.HERE = self.root
        q.REPO_ROOT = self.root
        self.records = self.root / "records"
        self.records.mkdir()

    def source(self, record_id: str, *, no_draws_at: tuple[float, ...] = ()) -> None:
        """A record whose corner logs hold 300 draws each -- all at 0.0 V, outside
        the operating window and so converged-none, at ``no_draws_at``."""
        points = [
            {
                "config": "all",
                "section": "tt_mm",
                "role": "mismatch",
                "corner_id": eky.corner_id_for(t),
                "temperature_c": t,
                "requested_samples": 300,
            }
            for t in eky.TEMPS_C
        ]
        self.records.joinpath(f"{record_id}.json").write_text(json.dumps({"points": points}))
        corners = self.root / "corners" / record_id
        corners.mkdir(parents=True)
        for t in eky.TEMPS_C:
            vout = 0.0 if t in no_draws_at else 1.2
            log = f"vout = {vout:e}\nvgdrv = 2.0\n" * 300
            corners.joinpath(f"{eky.corner_id_for(t)}.log").write_text(log)

    def write(self, name: str, text: str) -> Path:
        path = self.records / name
        path.write_text(text)
        return path

    def pair(self, envelope_id: str) -> tuple[Path, Path]:
        inp = self.write(f"{envelope_id}-klt-yield-input.json", input_json(envelope_id))
        env = self.write(f"{envelope_id}-klt-yield.json", envelope_json(envelope_id))
        return inp, env

    def remint(self, envelope_id: str, source: str) -> tuple[Path, Path]:
        self.write(f"{envelope_id}-klt-yield.md", remint_note(envelope_id, source))
        return self.pair(envelope_id)

    def mint(self, record_id: str = RECORD) -> tuple[dict, str]:
        md, js = q.mint(record_id)
        return json.loads(js.read_text()), md.read_text()

    def citation(self, path: Path) -> dict:
        return {"path": path.relative_to(self.root).as_posix(), "sha256": digest(path)}

    def assert_incomplete(self, rec: dict, md: str, *gaps: str) -> None:
        self.assertEqual(rec["qualification"]["verdicts"]["evidence_existence"], "INCOMPLETE")
        self.assertEqual(
            evidence_row(md), f"| evidence existence | **INCOMPLETE** | {'; '.join(gaps)}{self.TAIL}"
        )

    def assert_cli_supersedes(self, expected: str | None, *args: str) -> None:
        self.source(self.RECORD)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(q.main([self.RECORD, *args]), 0)
        record = self.records / f"{self.RECORD}-{q.SUFFIX}.json"
        self.assertEqual(json.loads(record.read_text())["supersedes"], expected)
        self.assertIn(f"- **Supersedes**: {expected or '(none specified)'}",
                      record.with_suffix(".md").read_text().splitlines())

    def test_cli_records_superseded_qualification(self) -> None:
        prior = f"{self.OTHER}-{q.SUFFIX}"
        self.assert_cli_supersedes(prior, "--supersedes", prior)

    def test_cli_without_supersedes_records_none(self) -> None:
        self.assert_cli_supersedes(None)

    def test_cli_empty_supersedes_records_none(self) -> None:
        self.assert_cli_supersedes(None, "--supersedes", "")

    def test_direct_pair_is_cited(self) -> None:
        self.source(self.RECORD)
        inp, env = self.pair(self.RECORD)
        rec, md = self.mint()
        self.assertEqual(rec["source"]["klt_yield_input"], self.citation(inp))
        self.assertEqual(rec["source"]["klt_yield_envelope"], self.citation(env))
        self.assertEqual(rec["qualification"]["verdicts"]["evidence_existence"], "PRESENT")
        self.assertEqual(evidence_row(md), self.PRESENT_ROW)

    def test_re_mint_is_cited_over_the_direct_pair(self) -> None:
        self.source(self.RECORD)
        self.pair(self.RECORD)
        inp, env = self.remint(self.REMINT, self.RECORD)
        rec, md = self.mint()
        self.assertEqual(rec["source"]["klt_yield_input"], self.citation(inp))
        self.assertEqual(rec["source"]["klt_yield_envelope"], self.citation(env))
        self.assertEqual(rec["qualification"]["verdicts"]["evidence_existence"], "PRESENT")
        self.assertEqual(evidence_row(md), self.PRESENT_ROW)

    def test_newest_matching_re_mint_is_cited(self) -> None:
        self.source(self.RECORD)
        self.remint(self.REMINT, self.RECORD)
        inp, env = self.remint("20261001-000000-0000001", self.RECORD)
        rec, _ = self.mint()
        self.assertEqual(rec["source"]["klt_yield_input"], self.citation(inp))
        self.assertEqual(rec["source"]["klt_yield_envelope"], self.citation(env))

    def test_equal_timestamps_are_broken_by_the_full_id(self) -> None:
        self.source(self.RECORD)
        self.remint("20990101-000000-aaaaaaa", self.RECORD)
        _inp, env = self.remint("20990101-000000-bbbbbbb", self.RECORD)
        rec, _ = self.mint()
        self.assertEqual(rec["source"]["klt_yield_envelope"], self.citation(env))

    def test_no_pair_omits_both_citations(self) -> None:
        self.source(self.RECORD)
        rec, md = self.mint()
        self.assertNotIn("klt_yield_input", rec["source"])
        self.assertNotIn("klt_yield_envelope", rec["source"])
        self.assert_incomplete(rec, md, self.NO_PAIR)

    def test_another_records_re_mint_is_not_cited(self) -> None:
        self.source(self.RECORD)
        self.pair(self.OTHER)
        self.remint(self.REMINT, self.OTHER)
        rec, md = self.mint()
        self.assertNotIn("klt_yield_input", rec["source"])
        self.assertNotIn("klt_yield_envelope", rec["source"])
        for foreign in (self.OTHER, self.REMINT):
            self.assertNotIn(foreign, json.dumps(rec) + md)
        self.assert_incomplete(rec, md, self.NO_PAIR)

    def test_source_record_match_is_exact(self) -> None:
        self.source(self.RECORD)
        lookalikes = (f"{self.RECORD}0", f"0{self.RECORD}", f"{self.RECORD}-dr005-qualification")
        for i, lookalike in enumerate(lookalikes):
            self.remint(f"20990101-00000{i}-aaaaaaa", lookalike)
        rec, md = self.mint()
        self.assertNotIn("klt_yield_input", rec["source"])
        self.assert_incomplete(rec, md, self.NO_PAIR)

    def test_partial_pairs_are_not_cited(self) -> None:
        """A re-mint whose `klt yield` never wrote its envelope; an envelope with no input."""
        self.source(self.RECORD)
        self.write(f"{self.REMINT}-klt-yield.md", remint_note(self.REMINT, self.RECORD))
        self.write(f"{self.REMINT}-klt-yield-input.json", input_json(self.REMINT))
        self.write(f"{self.RECORD}-klt-yield.json", envelope_json(self.RECORD))
        rec, md = self.mint()
        self.assertNotIn("klt_yield_input", rec["source"])
        self.assertNotIn("klt_yield_envelope", rec["source"])
        self.assert_incomplete(rec, md, self.NO_PAIR)

    def test_partial_re_mint_falls_back_to_the_direct_pair(self) -> None:
        self.source(self.RECORD)
        inp, env = self.pair(self.RECORD)
        self.write(f"{self.REMINT}-klt-yield.md", remint_note(self.REMINT, self.RECORD))
        self.write(f"{self.REMINT}-klt-yield-input.json", input_json(self.REMINT))
        rec, md = self.mint()
        self.assertEqual(rec["source"]["klt_yield_input"], self.citation(inp))
        self.assertEqual(rec["source"]["klt_yield_envelope"], self.citation(env))
        self.assertEqual(rec["qualification"]["verdicts"]["evidence_existence"], "PRESENT")
        self.assertEqual(evidence_row(md), self.PRESENT_ROW)

    def test_missing_draws_with_a_complete_pair_is_incomplete(self) -> None:
        self.source(self.RECORD, no_draws_at=(-40.0,))
        inp, env = self.pair(self.RECORD)
        rec, md = self.mint()
        self.assertEqual(rec["source"]["klt_yield_input"], self.citation(inp))
        self.assertEqual(rec["source"]["klt_yield_envelope"], self.citation(env))
        self.assert_incomplete(rec, md, "no converged samples at -40 C")

    def test_row_names_every_gap(self) -> None:
        self.source(self.RECORD, no_draws_at=(-40.0, 125.0))
        rec, md = self.mint()
        self.assertNotIn("klt_yield_input", rec["source"])
        self.assert_incomplete(
            rec, md, "no converged samples at -40 C, 125 C", self.NO_PAIR
        )


def spread(base: float, n: int) -> list[float]:
    """n converged draws straddling base; distinct per base, so a log and a sidecar never share draws.
    Rounded to the microvolt so a draw survives the log's and the JSON's text form unchanged."""
    return [round(base + 0.001 * ((i % 5) - 2), 6) for i in range(n)]


def stored_converged(path: Path) -> list[float]:
    """The converged vout draws held by a corner file, read without the loader."""
    if path.suffix == ".log":
        values = [float(line[len("vout = "):]) for line in path.read_text().splitlines()
                  if line.startswith("vout = ")]
    else:
        values = [s["vout"] for s in json.loads(path.read_text())["samples"]]
    lo, hi = eky.OPERATING_VOUT_V
    return [v for v in values if lo <= v <= hi]


class SampleProvenanceTests(unittest.TestCase):
    """`collect()` digests the file the loader read for each temperature (issue #738).

    `eky.load_vout_samples()` reads a corner's `.log`, or the
    `<corner_id>.samples.json` a `--backend batch` run wrote when there is no
    log. `collect()` hashed the `.log` unconditionally, so every batch record
    died on `FileNotFoundError` before `mint()` could qualify it. Each fixture
    temperature gets its own file layout, and the log and the sidecar hold
    DIFFERENT draws, so a digest naming one file while the draws came from the
    other cannot pass. `q.HERE`/`q.REPO_ROOT` point at a scratch tree, so no
    test can write into the append-only `records/`.
    """

    RID = "20991231-000000-0000738"
    N = 6
    KINDS = ("log", "batch")
    LOG_BASE = {-40.0: 1.200, 27.0: 1.202, 125.0: 1.204}
    BATCH_BASE = {-40.0: 1.210, 27.0: 1.212, 125.0: 1.214}

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.here = self.root / "sim" / "monte-carlo-untrimmed"
        real = q.HERE, q.REPO_ROOT
        q.HERE, q.REPO_ROOT = self.here, self.root

        def restore() -> None:
            q.HERE, q.REPO_ROOT = real

        self.addCleanup(restore)
        (self.here / "corners" / self.RID).mkdir(parents=True)
        (self.here / "records").mkdir()
        (self.here / "records" / f"{self.RID}.json").write_text(json.dumps({
            "points": [{"corner_id": eky.corner_id_for(t), "config": "all", "section": "tt_mm",
                        "role": "mismatch", "temperature_c": t, "requested_samples": self.N + 1}
                       for t in eky.TEMPS_C]}))

    def _base(self, kind: str) -> dict[float, float]:
        return self.LOG_BASE if kind == "log" else self.BATCH_BASE

    def _corner_file(self, t: float, kind: str) -> Path:
        return self.here / "corners" / self.RID / (eky.corner_id_for(t) + (
            ".log" if kind == "log" else ".samples.json"))

    def _expected(self, t: float, kind: str) -> list[float]:
        return spread(self._base(kind)[t], self.N)

    def _write(self, t: float, kind: str) -> None:
        """One non-converged draw (0 V, outside the operating window the loader
        filters on) followed by N converged ones."""
        draws = [0.0, *self._expected(t, kind)]
        if kind == "log":
            self._corner_file(t, kind).write_text(
                "".join(f"vout = {v:.6e}\nvgdrv = 2.000000e+00\n" for v in draws))
        else:
            self._corner_file(t, kind).write_text(
                json.dumps({"samples": [{"vout": v, "vgdrv": 2.0} for v in draws]}))

    def _assert_provenance(self, src: dict, kind_of: dict[float, str]) -> None:
        """Every `source.logs[corner_id]` names -- repo-relative -- and digests the
        selected file, and that file holds exactly the converged draws."""
        self.assertEqual(sorted(src["logs"]), sorted(eky.corner_id_for(t) for t in eky.TEMPS_C))
        for t, kind in kind_of.items():
            cid, path = eky.corner_id_for(t), self._corner_file(t, kind)
            self.assertEqual(src["logs"][cid]["path"],
                             f"sim/monte-carlo-untrimmed/corners/{self.RID}/{path.name}", f"{t:g} C")
            self.assertEqual(src["logs"][cid]["sha256"],
                             hashlib.sha256(path.read_bytes()).hexdigest(), f"{t:g} C")
            self.assertEqual(stored_converged(path), self._expected(t, kind), f"{t:g} C")

    def _assert_draws(self, per_temp: list[dict], kind_of: dict[float, str]) -> None:
        for row in per_temp:
            t = row["temperature_c"]
            self.assertEqual(row["samples"], self._expected(t, kind_of[t]), f"{t:g} C")
            self.assertEqual(row["requested_n"], self.N + 1)

    def test_batch_only_mint_completes_and_digests_the_samples_file(self) -> None:
        for t in eky.TEMPS_C:
            self._write(t, "batch")
        md, js = q.mint(self.RID)
        self.assertEqual(js, self.here / "records" / f"{self.RID}-{q.SUFFIX}.json")
        self.assertEqual(md, js.with_suffix(".md"))
        rec = json.loads(js.read_text())
        self._assert_provenance(rec["source"], {t: "batch" for t in eky.TEMPS_C})
        for row in rec["qualification"]["temperatures"]:
            expected = self._expected(row["temperature_c"], "batch")
            self.assertEqual(row["converged_n"], len(expected))
            self.assertEqual((row["sample_min_v"], row["sample_max_v"]), (min(expected), max(expected)))

    def test_log_is_preferred_when_both_files_exist(self) -> None:
        for t in eky.TEMPS_C:
            for kind in self.KINDS:
                self._write(t, kind)
        per_temp, src = q.collect(self.RID)
        kind_of = {t: "log" for t in eky.TEMPS_C}
        self._assert_provenance(src, kind_of)
        self._assert_draws(per_temp, kind_of)

    def test_each_temperature_resolves_its_own_file(self) -> None:
        self._write(-40.0, "batch")
        self._write(27.0, "log")
        for kind in self.KINDS:
            self._write(125.0, kind)
        per_temp, src = q.collect(self.RID)
        kind_of = {-40.0: "batch", 27.0: "log", 125.0: "log"}
        self._assert_provenance(src, kind_of)
        self._assert_draws(per_temp, kind_of)

    def test_missing_corner_raises_the_loader_error(self) -> None:
        for t in (-40.0, 27.0):
            self._write(t, "batch")
        with self.assertRaises(SystemExit) as direct:
            eky.load_vout_samples(self._corner_file(125.0, "log"))
        with self.assertRaises(SystemExit) as via_collect:
            q.collect(self.RID)
        self.assertEqual(str(via_collect.exception), str(direct.exception))
        self.assertIn("missing corner log", str(via_collect.exception))

    def test_corner_file_replaced_after_its_parse_does_not_reach_the_digest(self) -> None:
        """The digest covers the bytes the draws were parsed from (issue #944).

        `collect()` parsed a corner file, then opened it again to hash it, so
        a file replaced in the working tree between the two reads left an
        append-only record citing the replacement's digest beside the
        original's draws. Here the cold corner's sidecar is replaced on disk
        the moment its original bytes have been parsed; the record must still
        cite the original, and the replacement must differ from it."""
        for t in eky.TEMPS_C:
            self._write(t, "batch")
        path = self._corner_file(-40.0, "batch")
        original = digest(path)
        replacement = json.dumps({"samples": [{"vout": v, "vgdrv": 2.0} for v in spread(1.3, self.N)]})
        real_loads = json.loads

        def loads_then_replace(text: str):
            parsed = real_loads(text)
            path.write_text(replacement)
            return parsed

        with mock.patch.object(q.klt_yield_common, "json", wraps=json) as loader_json:
            loader_json.loads.side_effect = loads_then_replace
            per_temp, src = q.collect(self.RID)
        self.assertEqual(path.read_text(), replacement)
        cid = eky.corner_id_for(-40.0)
        self.assertEqual(src["logs"][cid]["path"],
                         f"sim/monte-carlo-untrimmed/corners/{self.RID}/{path.name}")
        self.assertEqual(src["logs"][cid]["sha256"], original)
        self.assertNotEqual(src["logs"][cid]["sha256"], digest(path))
        self._assert_provenance(src, {27.0: "batch", 125.0: "batch"})
        self._assert_draws(per_temp, {t: "batch" for t in eky.TEMPS_C})


class CommittedRecordTests(unittest.TestCase):
    RID = "20260817-121131-d7d85b6"
    REC = HARNESS_DIR / "records" / f"{RID}-{q.SUFFIX}.json"

    def test_recompute_matches_committed_klt_envelope_and_record(self) -> None:
        per_temp, src = q.collect(self.RID)
        env = json.loads((HARNESS_DIR / "records" / "20260923-062524-1e38c62-klt-yield.json").read_text())
        res = q.qualify(per_temp)
        for row, m in zip(res["temperatures"], env["measurements"]):
            self.assertEqual(row["converged_n"], m["n"])
            self.assertAlmostEqual(row["mean_v"], m["distribution"]["mean"], places=9)
            self.assertAlmostEqual(row["sigma_v"], m["distribution"]["stddev"], places=9)
            emp = m["yield"]["empirical"]
            self.assertAlmostEqual(row["yield_empirical"], emp["estimate"], places=9)
            self.assertAlmostEqual(row["yield_ci95"][0], emp["confidence_interval"]["low"], places=5)
            self.assertAlmostEqual(row["yield_ci95"][1], emp["confidence_interval"]["high"], places=5)
        self.assertEqual(res["verdicts"]["harness_sanity"], "PASS")
        self.assertEqual(res["verdicts"]["spec"], "FAIL")
        committed = json.loads(self.REC.read_text())
        self.assertEqual(committed["qualification"], json.loads(json.dumps(res)))
        self.assertEqual(committed["source"]["logs"], src["logs"])

    def test_klt_yield_pair_resolves_a_re_mint_of_the_record(self) -> None:
        """On the committed tree the rule lands on the re-mint the record cites, or a newer one."""
        inp, env = q.klt_yield_pair(self.RID)
        self.assertEqual(inp.name.split("-klt-yield")[0], env.name.split("-klt-yield")[0])
        self.assertGreaterEqual(env.name, "20260923-062524-1e38c62-klt-yield.json")
        self.assertFalse(Path(json.loads(env.read_text())["samples"]).is_absolute())

    def test_mint_refuses_to_overwrite(self) -> None:
        with self.assertRaises(SystemExit):
            q.mint(self.RID)


class MintSupersedesTests(unittest.TestCase):
    RID = "20991231-000000-0000740"
    PRIOR = "20260817-121131-d7d85b6-dr005-qualification"

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(dir=REPO_ROOT, prefix="qualify-dr005-")
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        records = self.tmp / "records"
        records.mkdir()
        corners = self.tmp / "corners" / self.RID
        corners.mkdir(parents=True)
        points = []
        for t in eky.TEMPS_C:
            corner_id = eky.corner_id_for(t)
            (corners / f"{corner_id}.log").write_text(
                "".join(f"vout = {v:.9e}\nvgdrv = 2.0e+00\n" for v in draws(1.2, 0.003, 300)))
            points.append({"corner_id": corner_id, "role": "mismatch", "config": "all",
                           "section": "tt_mm", "temperature_c": t, "requested_samples": 300})
        (records / f"{self.RID}.json").write_text(json.dumps({"points": points}))
        self.addCleanup(setattr, q, "HERE", q.HERE)
        q.HERE = self.tmp

    def outputs(self) -> tuple[dict, str]:
        out_json = self.tmp / "records" / f"{self.RID}-{q.SUFFIX}.json"
        return json.loads(out_json.read_text()), out_json.with_suffix(".md").read_text()

    def test_cli_stamps_supersedes_in_both_outputs(self) -> None:
        with mock.patch("builtins.print"):
            rc = q.main([self.RID, "--supersedes", self.PRIOR])
        self.assertEqual(rc, 0)
        rec, md = self.outputs()
        self.assertEqual(rec["supersedes"], self.PRIOR)
        self.assertIn(f"- **Supersedes**: {self.PRIOR}", md.splitlines())
        self.assertNotIn("first DR-005", md)

    def test_cli_omission_leaves_supersedes_unspecified(self) -> None:
        with mock.patch("builtins.print"):
            rc = q.main([self.RID])
        self.assertEqual(rc, 0)
        rec, md = self.outputs()
        self.assertIsNone(rec["supersedes"])
        self.assertIn("- **Supersedes**: (none specified)", md.splitlines())
        self.assertNotIn("first DR-005", md)

    def test_mint_callers_may_omit_supersedes_and_keep_positional_author(self) -> None:
        q.mint(self.RID, "test author")
        rec, md = self.outputs()
        self.assertEqual(rec["author"], "test author")
        self.assertIsNone(rec["supersedes"])
        self.assertIn("- **Supersedes**: (none specified)", md.splitlines())

    def test_collision_refuses_to_overwrite_either_output(self) -> None:
        out_json = self.tmp / "records" / f"{self.RID}-{q.SUFFIX}.json"
        out_md = out_json.with_suffix(".md")
        for existing, other in ((out_json, out_md), (out_md, out_json)):
            with self.subTest(existing=existing.suffix):
                existing.write_text("committed\n")
                with self.assertRaises(SystemExit) as cm:
                    q.main([self.RID, "--supersedes", self.PRIOR])
                self.assertIn("append-only", str(cm.exception))
                self.assertEqual(existing.read_text(), "committed\n")
                self.assertFalse(other.exists())
                existing.unlink()


if __name__ == "__main__":
    unittest.main()
