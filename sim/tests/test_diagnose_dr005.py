#!/usr/bin/env python3
"""Unit coverage for `sim/monte-carlo-untrimmed/diagnose_dr005.py` (issue #956)."""

from __future__ import annotations

import json
import math
import random
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parents[2]
HARNESS_DIR = REPO_ROOT / "sim" / "monte-carlo-untrimmed"
sys.path.insert(0, str(HARNESS_DIR))
import diagnose_dr005 as d  # noqa: E402

LO, HI = d.RATIFIED_VREF_WINDOW_V
WIDTH_MV = (HI - LO) * 1e3
CAMPAIGN = "20261219-163028-d45bfd82"
ORIGINAL_ID = f"{CAMPAIGN}-{d.SUFFIX}"
PRIOR_ID = f"{ORIGINAL_ID}-r3"
CORRECTED_ID = f"{ORIGINAL_ID}-r5"
COMMITTED = HARNESS_DIR / "records" / f"{CORRECTED_ID}.json"


def normalish(n: int = 1000, scale: float = 0.01) -> list[float]:
    """A reproducible near-normal sample: the Mersenne Twister behind a fixed seed."""
    rng = random.Random(20261219)
    return [scale * rng.gauss(0.0, 1.0) for _ in range(n)]


class ShapeTests(unittest.TestCase):
    def test_symmetric_sample_has_near_zero_skew_and_matching_robust_sigma(self) -> None:
        s = normalish()
        r = d.shape_stats(s)
        self.assertEqual(r["n"], 1000)
        self.assertLess(abs(r["skew"]), 0.3)
        self.assertAlmostEqual(r["sigma_iqr_v"], r["sigma_v"], delta=0.05 * r["sigma_v"])
        self.assertAlmostEqual(r["sigma_mad_v"], r["sigma_v"], delta=0.05 * r["sigma_v"])
        self.assertAlmostEqual(r["sigma_trimmed_1pct_v"], r["sigma_v"], delta=0.10 * r["sigma_v"])

    def test_low_side_shoulder_reads_as_negative_skew_and_inflates_sample_sigma(self) -> None:
        s = normalish() + [-0.06] * 20
        r = d.shape_stats(s)
        self.assertEqual(r["n"], 1020)
        self.assertLess(r["skew"], -0.5)
        self.assertGreater(r["sigma_v"], 1.2 * r["sigma_iqr_v"])
        self.assertGreater(r["sigma_v"], 1.2 * r["sigma_mad_v"])
        self.assertLess(r["sigma_trimmed_2pct_v"], r["sigma_v"])
        self.assertGreater(r["n_below_2p5sd"], r["normal_expect_per_tail_2p5sd"])
        self.assertLessEqual(r["n_above_2p5sd"], 2)
        self.assertAlmostEqual(r["normal_expect_per_tail_2p5sd"], 1020 * math.erfc(2.5 / math.sqrt(2)) / 2)

    def test_trimmed_stdev_drops_fraction_from_each_end(self) -> None:
        s = [0.0] * 198 + [10.0, 10.0]
        self.assertEqual(d.trimmed_stdev(s, 0.01), 0.0)
        self.assertGreater(d.trimmed_stdev(s, 0.0), 0.0)
        self.assertEqual(d.trimmed_stdev([1.0], 0.5), 0.0)


class FrontierTests(unittest.TestCase):
    S7 = {-40.0: 0.007, 27.0: 0.007, 125.0: 0.007}

    def test_flat_centred_mean_fits_at_the_current_spread(self) -> None:
        means = {-40.0: 1.200, 27.0: 1.200, 125.0: 1.200}
        r = d.sigma_scale_frontier(means, self.S7, (LO, HI))
        self.assertTrue(r["feasible"])
        self.assertTrue(r["fits_at_current_spread"])
        self.assertAlmostEqual(r["sigma_scale_max"], 24.0 / 21.0, places=9)
        lo, hi = r["recentre_interval_v"]
        self.assertAlmostEqual(lo, -0.003, places=12)
        self.assertAlmostEqual(hi, +0.003, places=12)
        self.assertAlmostEqual(r["recentre_v"], 0.0, places=12)
        self.assertEqual(r["excess_at_current_spread_mv"], 0.0)

    def test_span_wider_than_the_window_is_infeasible_at_zero_spread(self) -> None:
        means = {-40.0: 1.230, 27.0: 1.200, 125.0: 1.170}
        r = d.sigma_scale_frontier(means, self.S7, (LO, HI))
        self.assertFalse(r["feasible"])
        self.assertFalse(r["fits_at_current_spread"])
        self.assertIsNone(r["sigma_scale_max"])
        self.assertIsNone(d.centring_interval(means, self.S7, (LO, HI), 0.0))

    def test_campaign_shaped_curves_close_form_and_identity(self) -> None:
        means = {-40.0: 1.218, 27.0: 1.210, 125.0: 1.186}
        r = d.sigma_scale_frontier(means, self.S7, (LO, HI))
        self.assertTrue(r["feasible"])
        self.assertFalse(r["fits_at_current_spread"])
        self.assertAlmostEqual(r["sigma_scale_max"], (48.0 - 32.0) / 42.0, places=9)
        self.assertAlmostEqual(r["all_contributors_area_factor"], (42.0 / 16.0) ** 2, places=6)
        self.assertAlmostEqual(r["recentre_v"], -0.002, places=9)
        self.assertAlmostEqual(r["excess_at_current_spread_mv"], 26.0, places=9)
        self.assertAlmostEqual(r["mean_range_mv"], 32.0, places=9)
        self.assertAlmostEqual(r["binding_mean_difference_mv"], 32.0, places=9)
        dem = d.window_demand(means, self.S7, (LO, HI))
        self.assertEqual((dem["t_low_c"], dem["t_high_c"]), (125.0, -40.0))
        self.assertAlmostEqual(dem["mean_span_mv"], 32.0, places=9)
        self.assertAlmostEqual(dem["spread_pair_mv"], 42.0, places=9)
        self.assertAlmostEqual(dem["demand_mv"], 74.0, places=9)
        self.assertAlmostEqual(dem["excess_mv"], 26.0, places=9)
        self.assertTrue(dem["extremes_are_mean_min_max"])
        self.assertAlmostEqual(dem["excursion_share"], 32.0 / 74.0, places=12)
        self.assertAlmostEqual(dem["spread_share"], 42.0 / 74.0, places=12)

    def test_middle_temperature_can_bind_the_upper_limit(self) -> None:
        means = {-40.0: 1.218, 27.0: 1.216, 125.0: 1.186}
        sig = {-40.0: 0.001, 27.0: 0.009, 125.0: 0.001}
        self.assertEqual(d.binding_temperatures(means, sig, (LO, HI)), (125.0, 27.0))
        dem = d.window_demand(means, sig, (LO, HI))
        self.assertFalse(dem["extremes_are_mean_min_max"])
        self.assertAlmostEqual(dem["mean_span_mv"], 30.0, places=9)
        result = d.sigma_scale_frontier(means, sig, (LO, HI))
        self.assertAlmostEqual(result["mean_range_mv"], 32.0, places=9)
        self.assertAlmostEqual(result["binding_mean_difference_mv"], 30.0, places=9)
        self.assertAlmostEqual(dem["spread_pair_mv"], 30.0, places=9)
        self.assertAlmostEqual(dem["excess_mv"], 12.0, places=9)

    def test_result_is_independent_of_dictionary_order(self) -> None:
        a = {-40.0: 1.218, 27.0: 1.210, 125.0: 1.186}
        b = {125.0: 1.186, -40.0: 1.218, 27.0: 1.210}
        self.assertEqual(d.window_demand(a, self.S7, (LO, HI)), d.window_demand(b, self.S7, (LO, HI)))
        self.assertEqual(d.sigma_scale_frontier(a, self.S7, (LO, HI)), d.sigma_scale_frontier(b, self.S7, (LO, HI)))


class MeanShiftTests(unittest.TestCase):
    def test_delta_standard_error_and_z(self) -> None:
        r = d.mean_shift(1.218468, 0.006660, 9710, 1.216902)
        self.assertAlmostEqual(r["delta_mv"], 1.566, places=9)
        self.assertAlmostEqual(r["se_mv"], 6.660 / math.sqrt(9710), places=9)
        self.assertAlmostEqual(r["z"], 1.566 / (6.660 / math.sqrt(9710)), places=6)
        self.assertTrue(r["significant"])

    def test_shift_inside_two_standard_errors_is_not_flagged(self) -> None:
        self.assertFalse(d.mean_shift(1.210449, 0.0071108, 5000, 1.210323)["significant"])


class ContributorTests(unittest.TestCase):
    def test_variance_shares_sum_to_one_and_centred_margin_is_reported(self) -> None:
        pts = {t: {"budget": {"terms_v": {"amp": 0.006, "ptat": 0.0015, "ctat": 0.0002, "resistor": 0.002},
                               "predicted_sigma_vout_v": math.sqrt(0.006 ** 2 + 0.0015 ** 2 + 0.0002 ** 2 + 0.002 ** 2),
                               "measured_sigma_vout_v": 0.007},
                   "stats": {"vout": {"mean": 1.21, "sigma": 0.007, "n": 300}},
                   "excluded_samples": 0, "parsed_samples": 300} for t in d.TEMPS_C}
        rows = d.contributor_rows(pts)
        self.assertEqual([r["temperature_c"] for r in rows], list(d.TEMPS_C))
        r = rows[1]
        self.assertAlmostEqual(sum(r["variance_share"].values()), 1.0, places=12)
        self.assertAlmostEqual(r["variance_share"]["amp"], 0.036 / 0.04229, places=9)
        self.assertAlmostEqual(r["three_sigma_v"], 0.021, places=12)
        self.assertAlmostEqual(r["centred_margin_mv"], 3.0, places=9)
        self.assertTrue(r["fits_centred"])


class CurveTests(unittest.TestCase):
    def _record(self, tt_min=1.186357) -> dict:
        corners = []
        for proc in ("tt", "ss"):
            for supply in (3.3, 2.97):
                for outer in (-40.0, 27.0, 125.0):
                    corners.append({"process": proc, "supply_v": supply, "temperature_c": outer,
                                    "measurements": [
                                        {"name": "vref_27", "value": 1.210323 + 0.001 * (outer == 27)},
                                        {"name": "vref_min", "value": tt_min if proc == "tt" else -46.893},
                                        {"name": "vref_max", "value": 1.216902},
                                        {"name": "tc_ppm", "value": 33.97 if proc == "tt" else 241456.7}]})
        return {"variant": "x", "corners": corners}

    def test_corner_curve_selects_process_supply_and_outer_temperature(self) -> None:
        c = d.corner_curve(self._record(), "tt", 3.3, 27.0)
        self.assertAlmostEqual(c["vref_27_v"], 1.211323, places=12)
        self.assertAlmostEqual(c["min_v"], 1.186357, places=12)
        self.assertAlmostEqual(c["max_v"], 1.216902, places=12)
        self.assertAlmostEqual(c["tc_ppm"], 33.97, places=9)
        self.assertTrue(c["on_branch"])
        self.assertIsNone(d.corner_curve(self._record(), "ff", 3.3, 27.0))

    def test_off_branch_sweep_is_flagged_not_graded(self) -> None:
        c = d.corner_curve(self._record(tt_min=-46.893), "tt", 3.3, 27.0)
        self.assertFalse(c["on_branch"])
        cov = d.candidate_coverage(self._record())
        self.assertEqual(cov["n_corners"], 12)
        self.assertEqual(cov["on_branch_n"], 6)
        self.assertEqual(cov["tc_clear_n"], 6)
        self.assertEqual(cov["n_points"], 4)
        self.assertEqual(cov["on_branch_points"], 2)

    def test_nodeset_is_read_from_the_testbench_text(self) -> None:
        self.assertEqual(d.read_nodeset("* prose\n.nodeset v(vref)=1.2 v(gdrv)=2.2\n* end\n"),
                         {"vref_v": 1.2, "gdrv_v": 2.2})
        self.assertIsNone(d.read_nodeset("* none here\n"))

    def test_amplifier_offset_area_is_read_from_the_cited_netlist(self) -> None:
        source = json.loads(COMMITTED.read_text())["source"]
        area = d.load_sources(source)["amp_area"]
        self.assertEqual(area["per_group_um2"], {"input_pair": 3200.0, "nmos_load_mirror": 2560.0,
                                                 "pmos_mirror": 1920.0})
        self.assertEqual(area["total_um2"], 7680.0)
        self.assertNotIn("XMCC", area["per_device_um2"])

    def test_box_tc_matches_the_corner_bench_normalisation(self) -> None:
        self.assertAlmostEqual(d.box_tc_ppm((1.216902 - 1.186357) * 1e3, 1.210323), 152.95, places=2)


class CommittedRecordTests(unittest.TestCase):
    """The committed diagnosis re-derives byte-for-byte from the sources it cites."""

    def setUp(self) -> None:
        self.rec = json.loads(COMMITTED.read_text())

    def test_analysis_reproduces_from_cited_sources(self) -> None:
        src = self.rec["source"]
        # A later checkout may change or remove every live design and decision file.
        prior = json.loads(COMMITTED.with_name(f"{PRIOR_ID}.json").read_text())["source"]
        live = {REPO_ROOT / item["path"] for item in
                [prior["amplifier_netlist"], src["tc_decision_record"], *prior["nodeset_testbenches"].values()]}
        read_bytes = Path.read_bytes

        def append_only_inputs(path: Path) -> bytes:
            self.assertNotIn(path, live)
            return read_bytes(path)

        with patch.object(Path, "read_bytes", append_only_inputs):
            fresh = d.analyse(d.load_sources(src))
        self.assertEqual(json.loads(json.dumps(fresh)), self.rec["analysis"])

    def test_every_cited_source_hash_matches_its_recorded_bytes(self) -> None:
        from content_hash import sha256_bytes
        src = self.rec["source"]
        cited = [src[k] for k in ("campaign_record", "klt_yield_input", "qualification_record",
                                  "budget_record", "corner_record", "tc_decision_record")]
        cited += src["tc_candidate_records"] + list(src["run_netlist_snapshots"].values())
        for item in cited:
            self.assertEqual(sha256_bytes(d.cited_bytes(item)), item["sha256"], item["path"])

    def test_damaged_snapshot_fails_before_analysis(self) -> None:
        src = self.rec["source"]
        src["run_netlist_snapshots"]["campaign_deck"]["sha256"] = "0" * 64
        with self.assertRaisesRegex(SystemExit, "SHA-256.*netlist-snapshots"):
            d.load_sources(src)

    def test_wrong_saved_deck_fails_before_analysis(self) -> None:
        src = self.rec["source"]
        src["run_netlist_snapshots"]["campaign_deck"] = src["run_netlist_snapshots"]["sibling_deck"]
        with self.assertRaisesRegex(SystemExit, "cited deck does not match"):
            d.load_sources(src)

    def test_previous_diagnosis_still_replays_from_its_citations(self) -> None:
        previous = json.loads(COMMITTED.with_name(f"{PRIOR_ID}.json").read_text())
        fresh = d.analyse(d.load_sources(previous["source"]))
        self.assertEqual(json.loads(json.dumps(fresh)), previous["analysis"])
        self.assertEqual(d.render_md(previous), COMMITTED.with_name(f"{PRIOR_ID}.md").read_text())

    def test_previous_citation_can_read_the_blob_at_its_revision(self) -> None:
        # HEAD is present even in a shallow checkout. Use an append-only file
        # so this test does not depend on the current amplifier or testbenches.
        item = self.rec["source"]["campaign_record"]
        with patch.object(Path, "read_bytes", return_value=b"later edit"):
            recovered = d.cited_bytes(item, "HEAD")
        self.assertEqual(recovered, (REPO_ROOT / item["path"]).read_bytes())

    def test_baseline_matches_the_committed_qualification(self) -> None:
        a = self.rec["analysis"]
        self.assertTrue(a["baseline"]["matches_qualification"])
        self.assertEqual(a["baseline"]["verdicts"]["spec"], "FAIL")
        for row, t in zip(a["baseline"]["temperatures"], (-40.0, 27.0, 125.0)):
            self.assertEqual(row["temperature_c"], t)
            self.assertEqual(row["spec"], "FAIL")

    def test_demand_excess_equals_the_qualification_reported_excesses(self) -> None:
        a = self.rec["analysis"]
        dem = a["demand"]
        self.assertTrue(dem["extremes_are_mean_min_max"])
        self.assertAlmostEqual(dem["excess_mv"], a["baseline"]["reported_excess_sum_mv"], places=6)

    def test_campaign_target_closes_the_campaign_window(self) -> None:
        a = self.rec["analysis"]
        ident = a["identification"]
        campaign, stock = a["frontier"][:2]
        factor = ident["sigma_scale_at_campaign_span"]
        self.assertEqual(factor, campaign["sigma_scale_max"])
        self.assertAlmostEqual(factor, 0.378184, places=6)
        self.assertAlmostEqual(ident["campaign_box_tc_ppm"], 160.5, places=1)
        self.assertAlmostEqual(ident["all_contributors_area_factor_at_campaign_span"], 1 / factor ** 2)
        means = {r["temperature_c"]: r["mean_v"] for r in a["baseline"]["temperatures"]}
        sigmas = {r["temperature_c"]: r["sigma_v"] for r in a["baseline"]["temperatures"]}
        for scale, expected_demand in ((factor, 48.0), (stock["sigma_scale_max"], 49.51)):
            demand = d.window_demand(means, {t: s * scale for t, s in sigmas.items()}, (LO, HI))
            self.assertAlmostEqual(demand["demand_mv"], expected_demand, places=2)

    def test_pair_limits_allow_a_curve_peaking_at_room_temperature(self) -> None:
        a = self.rec["analysis"]
        means = {-40.0: 1.1961, 27.0: 1.2025, 125.0: 1.2000}
        sigmas = {r["temperature_c"]: r["sigma_v"] for r in a["baseline"]["temperatures"]}
        limits = {tuple(p["temperatures_c"]): p["max_abs_mean_difference_mv"]
                  for p in a["identification"]["mean_pair_limits_at_campaign_spread"]}
        self.assertEqual(set(limits), {(-40, 27), (-40, 125), (27, 125)})
        for (t, u), bound in limits.items():
            self.assertAlmostEqual(bound, WIDTH_MV - 3000 * (sigmas[t] + sigmas[u]))
            self.assertLess(1000 * abs(means[t] - means[u]), bound)
        for t, mean in means.items():
            self.assertGreaterEqual(mean - 3 * sigmas[t], LO)
            self.assertLessEqual(mean + 3 * sigmas[t], HI)
        span = 1000 * (max(means.values()) - min(means.values()))
        self.assertGreater(span, limits[-40, 125])
        self.assertAlmostEqual(d.box_tc_ppm(span, means[27]), 32.26, places=2)
        self.assertIn("A curve peaking at 27 C", d.render_md(self.rec))

    def test_candidate_points_and_area_scenario(self) -> None:
        a = self.rec["analysis"]
        curves = {row["curve"]: row for row in a["frontier"]}
        unit = curves["unit-pair"]
        self.assertEqual(unit["means_v"], {"-40.0": 1.211327, "27.0": 1.211883, "125.0": 1.196090})
        self.assertAlmostEqual(unit["mean_range_mv"], 15.793)
        self.assertAlmostEqual(unit["sweep_span_mv"], 16.745)
        ident = a["identification"]
        self.assertEqual(ident["best_screened_candidate"], "mixed-r1")
        self.assertEqual(ident["best_candidate_voltage_basis"], d.EXTREMA_SCENARIO)
        self.assertAlmostEqual(ident["best_curve_spread_cut"], 0.022426, places=6)
        self.assertAlmostEqual(ident["best_curve_recentre_mv"], -7.7038, places=4)
        self.assertAlmostEqual(ident["best_curve_all_contributors_area_factor"], 1.046406, places=6)
        self.assertAlmostEqual(ident["best_curve_amp_only_excess_at_same_area_factor_mv"], 0.133, places=3)

    def test_legacy_campaign_uses_recorded_excluded_counts(self) -> None:
        src = d.gather("20260817-121131-d7d85b6", d.DEFAULT_BUDGET_RECORD, d.DEFAULT_CORNER_RECORD,
                       d.DEFAULT_TC_RECORDS)
        data = d.load_sources(src)
        self.assertEqual([data["samples"][t]["censored"] for t in d.TEMPS_C], [62, 0, 0])
        with self.assertRaisesRegex(SystemExit, r"PDK mismatch:.*f6eeac7d.*c6d73a35"):
            d.analyse(data)

    def test_rendering_uses_the_comparison_records_installed_revision(self) -> None:
        src = d.gather("20260817-121131-d7d85b6", "20260817-130441-aa5324e", "20260817-015751-13476b7", ())
        self.rec["source"] = src
        self.rec["analysis"] = d.analyse(d.load_sources(src))
        self.assertTrue(self.rec["analysis"]["baseline"]["matches_qualification"])
        self.rec["determination"] = d.determination(self.rec)
        self.assertIn("sky130A `c6d73a35", d.render_md(self.rec))

    def test_record_never_claims_conformance(self) -> None:
        rec = self.rec
        md = d.render_md(rec)
        self.assertIn("FAIL", rec["determination"])
        self.assertNotIn("row 1c PASS", rec["determination"])
        ident = rec["analysis"]["identification"]
        self.assertEqual(ident["row_1c_verdict"], "FAIL")
        self.assertFalse(ident["qualified"])
        self.assertEqual(ident["primary_target"], "mean excursion")
        self.assertLess(ident["best_curve_sigma_scale_max"], 1.0)
        cold = rec["analysis"]["censoring"]["per_temperature"][0]
        self.assertLess(cold["upper_margin_iqr_mv"], 0.0)
        self.assertLess(cold["upper_margin_trimmed_2pct_mv"], 0.0)
        self.assertLess(abs(cold["upper_margin_trimmed_2pct_mv"]), abs(cold["upper_margin_iqr_mv"]))
        self.assertIn("Candidate scenario (assumed endpoint pairing)", md)
        self.assertIn("13.9 mV outside", md)
        self.assertIn("60.30 expected each", md)
        self.assertEqual(md.count("31.05 expected each"), 2)
        self.assertIn(d.append_only_notice("sim/monte-carlo-untrimmed/diagnose_dr005.py"), md)

    def test_rendering_the_committed_record_is_byte_identical(self) -> None:
        committed_md = COMMITTED.with_suffix(".md").read_text()
        self.assertEqual(d.render_md(self.rec), committed_md)


class MintTests(unittest.TestCase):
    def test_fresh_mint_uses_saved_decks_after_committed_design_edits(self) -> None:
        committed = json.loads(COMMITTED.read_text())
        source = committed["source"]
        previous = json.loads(COMMITTED.with_name(f"{PRIOR_ID}.json").read_text())["source"]
        evidence = [source[k] for k in ("campaign_record", "qualification_record", "klt_yield_input",
                                        "budget_record", "corner_record", "tc_decision_record")]
        evidence += source["tc_candidate_records"] + list(source["run_netlist_snapshots"].values())
        live = {**previous["nodeset_testbenches"], "amp": previous["amplifier_netlist"]}
        modules = [
            "sim/monte-carlo-untrimmed/diagnose_dr005.py",
            "sim/monte-carlo-untrimmed/qualify_dr005.py",
            "sim/monte-carlo-untrimmed/klt_yield_common.py",
            "sim/bin/sim_common.py", "sim/bin/mc_common.py",
            "scripts/ci/content_hash.py", "scripts/ci/artifact_store.py", "scripts/ci/script_module.py",
        ]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for item in evidence + list(live.values()):
                path = root / item["path"]
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(d.cited_bytes(item))
            for name in modules:
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(REPO_ROOT / name, path)

            def git(*args: str) -> str:
                return subprocess.check_output(
                    ["git", "-c", "user.name=Diagnosis test", "-c", "user.email=diagnosis@example.invalid",
                     "-c", "commit.gpgsign=false", *args], cwd=root, text=True).strip()

            git("init", "-q")
            git("add", ".")
            git("commit", "-qm", "Historical evidence")
            for key, old, new in (
                ("campaign_deck", ".nodeset v(vref)=1.2 v(gdrv)=2.2", ".nodeset v(vref)=1.2 v(gdrv)=2.1"),
                ("sibling_deck", ".nodeset v(vref)=1.2 v(gdrv)=2.0", ".nodeset v(vref)=1.2 v(gdrv)=1.9"),
                ("amp", ".param amp_m_in=8", ".param amp_m_in=9"),
            ):
                path = root / live[key]["path"]
                original = path.read_text()
                self.assertIn(old, original)
                path.write_text(original.replace(old, new))
            git("add", ".")
            git("commit", "-qm", "Later design edits")
            head = git("rev-parse", "HEAD")

            fresh_id = "diagnosis-after-design-edit"
            subprocess.run([sys.executable, str(root / modules[0]), CAMPAIGN, "--diagnosis-id", fresh_id],
                           cwd=root, check=True, capture_output=True, text=True)
            output = root / "sim" / "monte-carlo-untrimmed" / "records" / f"{fresh_id}.json"
            fresh = json.loads(output.read_text())
            self.assertEqual(fresh["git_sha"], head)
            self.assertEqual(fresh["source_revision"], head)
            for key in ("source", "analysis", "determination", "conventions"):
                self.assertEqual(fresh[key], committed[key], key)
            censoring = fresh["analysis"]["censoring"]
            self.assertEqual(censoring["campaign_deck_nodeset"], {"vref_v": 1.2, "gdrv_v": 2.2})
            self.assertEqual(censoring["sibling_deck_nodeset"], {"vref_v": 1.2, "gdrv_v": 2.0})
            self.assertEqual(fresh["analysis"]["identification"]["amplifier_offset_area_um2"], 7680.0)
            md = output.with_suffix(".md").read_text()
            self.assertIn(".nodeset v(vref)=1.2 v(gdrv)=2.2", md)
            self.assertIn("v(vref)=1.2 v(gdrv)=2.0", md)
            self.assertIn("7680 um^2 of drawn gate area in the campaign's saved netlist snapshot", md)
            self.assertIn("nodeset gdrv = 2.2 V", fresh["determination"])

    def test_mint_refuses_to_overwrite(self) -> None:
        with self.assertRaisesRegex(SystemExit, "exists"):
            d.mint(CAMPAIGN)

    def test_mint_appends_another_diagnosis_of_the_same_campaign(self) -> None:
        source = json.loads(COMMITTED.read_text())["source"]
        with tempfile.TemporaryDirectory(dir=d.HERE) as tmp, patch.object(d, "HERE", Path(tmp)):
            records = Path(tmp) / "records"
            records.mkdir()
            original = records / f"{ORIGINAL_ID}.json"
            original.write_text("original")
            with patch.object(d, "gather", return_value=source):
                md_path, json_path = d.mint(CAMPAIGN, supersedes=ORIGINAL_ID, diagnosis_id=CORRECTED_ID)
                self.assertEqual(json_path.stem, CORRECTED_ID)
                self.assertEqual(json.loads(json_path.read_text())["supersedes"], ORIGINAL_ID)
                self.assertIn(f"**Supersedes**: {ORIGINAL_ID}", md_path.read_text())
                self.assertEqual(original.read_text(), "original")
                with self.assertRaisesRegex(SystemExit, "exists"):
                    d.mint(CAMPAIGN, supersedes=ORIGINAL_ID, diagnosis_id=CORRECTED_ID)


if __name__ == "__main__":
    unittest.main()
