#!/usr/bin/env python3
"""Unit coverage for `sim/monte-carlo-untrimmed/qualify_dr005.py` (issue #334)."""

from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
HARNESS_DIR = REPO_ROOT / "sim" / "monte-carlo-untrimmed"
sys.path.insert(0, str(HARNESS_DIR))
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
    lo, hi = q.eky.OPERATING_VOUT_V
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
            "points": [{"corner_id": q.eky.corner_id_for(t), "config": "all", "section": "tt_mm",
                        "role": "mismatch", "temperature_c": t, "requested_samples": self.N + 1}
                       for t in q.eky.TEMPS_C]}))

    def _base(self, kind: str) -> dict[float, float]:
        return self.LOG_BASE if kind == "log" else self.BATCH_BASE

    def _corner_file(self, t: float, kind: str) -> Path:
        return self.here / "corners" / self.RID / (q.eky.corner_id_for(t) + (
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
        self.assertEqual(sorted(src["logs"]), sorted(q.eky.corner_id_for(t) for t in q.eky.TEMPS_C))
        for t, kind in kind_of.items():
            cid, path = q.eky.corner_id_for(t), self._corner_file(t, kind)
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
        for t in q.eky.TEMPS_C:
            self._write(t, "batch")
        md, js = q.mint(self.RID)
        self.assertEqual(js, self.here / "records" / f"{self.RID}-{q.SUFFIX}.json")
        self.assertEqual(md, js.with_suffix(".md"))
        rec = json.loads(js.read_text())
        self._assert_provenance(rec["source"], {t: "batch" for t in q.eky.TEMPS_C})
        for row in rec["qualification"]["temperatures"]:
            expected = self._expected(row["temperature_c"], "batch")
            self.assertEqual(row["converged_n"], len(expected))
            self.assertEqual((row["sample_min_v"], row["sample_max_v"]), (min(expected), max(expected)))

    def test_log_is_preferred_when_both_files_exist(self) -> None:
        for t in q.eky.TEMPS_C:
            for kind in self.KINDS:
                self._write(t, kind)
        per_temp, src = q.collect(self.RID)
        kind_of = {t: "log" for t in q.eky.TEMPS_C}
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
            q.eky.load_vout_samples(self._corner_file(125.0, "log"))
        with self.assertRaises(SystemExit) as via_collect:
            q.collect(self.RID)
        self.assertEqual(str(via_collect.exception), str(direct.exception))
        self.assertIn("missing corner log", str(via_collect.exception))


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

    def test_mint_refuses_to_overwrite(self) -> None:
        with self.assertRaises(SystemExit):
            q.mint(self.RID)


if __name__ == "__main__":
    unittest.main()
