"""The divider-tap trim moves the tap only, and its study withholds a pass on
incomplete evidence (issue #1031)."""

import copy
import json
import re
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from fractions import Fraction
from io import StringIO
from pathlib import Path
from unittest.mock import patch

SIM = Path(__file__).resolve().parents[1]
BENCH = SIM / "divider-tap-trim"
sys.path.insert(0, str(BENCH))
import run_divider_tap_trim as tap
import stock_r2_trim_tc as stock
import study

RECORDS = BENCH / "records"
STUDY = RECORDS / "20270101-171408-d7254c07-study.json"
PIN_IDS = {
    0: "20270101-170234-66a3d7cb-pin-c0",
    -1: "20270101-170236-66a3d7cb-pin-cn1",
    26: "20270101-170239-66a3d7cb-pin-cp26",
    -26: "20270101-170242-66a3d7cb-pin-cn26",
}


def pin_record(code):
    return json.loads((RECORDS / f"{PIN_IDS[code]}.json").read_text())


def measurement(record, name, process="fs", supply=2.97):
    corner = next(c for c in record["corners"] if study.key(c) == (process, supply))
    return next(m for m in corner["measurements"] if m["name"] == name)


class LadderTests(unittest.TestCase):
    def test_codes_are_half_unit_steps_around_the_reference_tap(self):
        self.assertEqual(tap.position(0), ("a", tap.screen.DIVIDER_UNITS[0]))
        self.assertEqual(len(tap.CODES), 53)
        self.assertEqual(len(tap.state_codes("a")), 27)
        self.assertEqual(len(tap.state_codes("b")), 26)
        for code in tap.CODES:
            state, j = tap.position(code)
            # Units below the tap, plus the bottom pair (half a unit) in state a.
            below = Fraction(tap.SERIES_UNITS - j) + (Fraction(1, 2) if state == "a" else 0)
            self.assertEqual(below / Fraction(tap.HALF_STEPS, 2), Fraction(493 + code, 521))
            self.assertAlmostEqual(tap.ratio(code), (493 + code) / 521, places=15)
        with self.assertRaises(ValueError):
            tap.position(27)

    def test_only_the_divider_differs_from_the_reference_netlist(self):
        base = tap.reference_body()
        core = [card for card in base if not card.startswith("XTC_D")]
        for pin_code in (0, -1, 26, -26):
            with self.subTest(pin_code=pin_code):
                body = tap.ladder_body(base, pin_code)
                ladder = [card for card in body if card.startswith("XTC_")]
                self.assertEqual([card for card in body if not card.startswith("XTC_")], core)
                self.assertEqual(len(ladder), tap.SERIES_UNITS + 4)
                self.assertTrue(all(card.endswith(tap.UNIT) for card in ladder))
                state, pin_j = tap.position(pin_code)
                nodes = {card.split()[0]: card.split()[1:3] for card in ladder}
                strapped, live = ("XTC_PT_0", "XTC_PB_0") if state == "a" else ("XTC_PB_0", "XTC_PT_0")
                self.assertEqual(len(set(nodes[strapped])), 1)
                self.assertEqual(len(set(nodes[live])), 2)
                self.assertEqual(nodes[f"XTC_DT_{pin_j - 1}"][1], "VOUT")
                self.assertEqual(nodes["XTC_DB_0"][0], "VOUT")

    def test_a_base_without_the_reference_divider_is_refused(self):
        base = [card for card in tap.reference_body() if not card.startswith("XTC_DB_245 ")]
        with self.assertRaises(ValueError):
            tap.ladder_body(base, 0)

    def test_every_code_of_a_deck_reads_its_own_chain_node(self):
        self.assertEqual(tap.tap_node(0, 0), "vref")
        self.assertEqual(tap.tap_node(26, 0), "xbg.tc_dt_n1")
        self.assertEqual(tap.tap_node(-26, 0), "xbg.tc_db_n13")
        self.assertEqual(tap.tap_node(-1, -1), "vref")
        self.assertEqual(tap.tap_node(0, 26), "xbg.tc_db_n13")
        with self.assertRaises(ValueError):
            tap.tap_node(1, 0)
        for pin_code in (0, -1, 26, -26):
            codes = tap.state_codes(tap.position(pin_code)[0])
            self.assertEqual(len({tap.tap_node(c, pin_code) for c in codes}), len(codes))

    def test_the_untrimmed_window_grades_the_pin_at_code_0_only(self):
        window = lambda exp: {m.name: (m.min, m.max) for m in exp.measurements
                              if m.name in ("vref_27", "vref_min", "vref_max")}
        exp, matrix = tap.experiment(0)
        self.assertEqual(set(window(exp).values()), {(1.176, 1.224)})
        self.assertEqual(len(matrix), 15)
        exp, matrix = tap.experiment(26, (2.97,))
        self.assertEqual(set(window(exp).values()), {(None, None)})
        self.assertEqual(len(matrix), 5)
        self.assertLess(next(m for m in exp.measurements if m.name == "tc_ppm").max, 50.0)

    def test_committed_snapshots_are_what_the_runner_builds(self):
        base = tap.reference_body()
        for pin_code, record_id in PIN_IDS.items():
            with self.subTest(pin_code=pin_code):
                snapshot = BENCH / "netlist-snapshots" / f"{record_id}.spice"
                self.assertEqual(snapshot.read_text(),
                                 "\n".join(tap.ladder_body(base, pin_code)) + "\n.end\n")
                self.assertEqual(pin_record(pin_code)["ladder"]["pin_code"], pin_code)

    def test_cold_start_defaults_to_the_code_zero_matrix(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(tap.cr, "BUILD_DIR", Path(tmp)):
            with redirect_stdout(StringIO()):
                self.assertEqual(tap.main(["--dry-run"]), 0)
            requests = list(Path(tmp).rglob("request.json"))
            self.assertEqual(len(requests), len(tap.SUPPLIES))
            for request in requests:
                self.assertIn("-pin-c0/", request.as_posix())
                self.assertEqual(json.loads(request.read_text())["corners"]["process"], list(tap.PROCESSES))


class UnitProbeTests(unittest.TestCase):
    def test_the_pair_tracks_a_unit_and_a_short_unit_does_not(self):
        out = (BENCH / "probes" / "units.ngspice.out").read_text()
        read = lambda label: float(re.search(rf"^{re.escape(label)} = (\S+)$", out, re.M).group(1))
        self.assertEqual(read("minimum(pair_ratio)"), 0.5)
        self.assertEqual(read("maximum(pair_ratio)"), 0.5)
        low, high = read("minimum(half_ratio)"), read("maximum(half_ratio)")
        self.assertGreater((high - low) / 0.5, 0.01)
        text = " ".join((BENCH / "README.md").read_text().split())
        self.assertIn(f"from {high:.4f} at −40 °C to {low:.4f} at 125 °C, a {(high - low) / 0.5 * 100:.1f} % drift", text)


class StockComparisonTests(unittest.TestCase):
    def test_every_downward_code_raises_the_stock_box_tc(self):
        processes = stock.comparison()["processes"]
        means = {k: round(v["mean_dtc_per_down_step_ppm"], 2) for k, v in processes.items()}
        self.assertEqual(means, {"tt": 6.26, "sf": 6.03, "fs": 6.29})
        for entry in processes.values():
            self.assertEqual([row["code"] for row in entry["codes"]], list(range(0, -17, -1)))
            self.assertGreater(entry["min_dtc_per_down_step_ppm"], 0)


class StudyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.full = [pin_record(0), pin_record(-1)]
        cls.pins = [pin_record(26), pin_record(-26)]
        cls.committed = json.loads(STUDY.read_text())
        cls.study = study.grade(cls.full, cls.pins)

    def test_committed_study_is_what_the_records_grade_to(self):
        fresh = json.loads(json.dumps(self.study))
        for name in ("corners", "dr005", "dr002", "dtc", "pin_checks", "reference_delta",
                     "metal_stage_k", "ladder", "overall_pass", "evidence_complete"):
            with self.subTest(name=name):
                self.assertEqual(fresh[name], self.committed[name])
        self.assertEqual(study.fleet_use(self.full + self.pins), self.committed["fleet_use"])

    def test_every_code_is_graded_and_the_trim_row_passes(self):
        s = self.study
        self.assertTrue(s["overall_pass"])
        self.assertEqual(s["n_readings"], 15 * 53)
        self.assertEqual(s["dr005"]["overall"], "PASS")
        for corner in s["dr005"]["corners"].values():
            self.assertGreaterEqual(corner["up_mv"], 60)
            self.assertGreaterEqual(corner["down_mv"], 60)
            self.assertLessEqual(corner["max_step_mv"], 3)
            self.assertEqual(corner["effective_codes"], 53)
        self.assertEqual(len(s["dr002"]["checks"]), 15 * 5)

    def test_tap_codes_do_not_move_box_tc_by_a_resolvable_amount(self):
        dtc = self.study["dtc"]
        self.assertFalse(dtc["resolved"])
        self.assertLess(dtc["worst_abs_ppm"]["value"], dtc["resolution_ppm"])
        # The R2 trim it is compared with moves box TC by several ppm/degC per code.
        self.assertGreater(min(self.study["stock_r2_trim"].values()), 100 * dtc["resolution_ppm"])

    def test_the_pin_reads_what_its_chain_node_reads(self):
        for check in self.study["pin_checks"]:
            with self.subTest(pin_code=check["pin_code"]):
                self.assertEqual(check["readings_compared"], 5 * 27)
                self.assertEqual(check["problems"], [])
                self.assertLessEqual(check["worst_dv_uv"], 1.0)
                self.assertLess(check["worst_dtc_ppm"], self.study["dtc"]["resolution_ppm"])

    def test_code_0_differs_from_the_reference_by_the_ratio_only(self):
        ratio = self.study["ladder"]["codes"]
        for cid, delta in self.study["reference_delta"].items():
            with self.subTest(corner=cid):
                v0 = self.study["corners"][cid]["codes"][0]["tap_27"]
                ideal = v0 * (1 - ratio["reference_ratio"] / ratio["code0_ratio"]) * 1e3
                self.assertAlmostEqual(delta["dv27_mv"], ideal, delta=0.002)
                self.assertLess(abs(delta["dtc_ppm"]), self.study["dtc"]["resolution_ppm"])
                self.assertLess(abs(delta["dvcore27_uv"]), 2)

    def test_the_pin_interpolation_is_the_manifest_s_own_27_c_reading(self):
        for rec in self.full + self.pins:
            tag = tap.code_tag(rec["ladder"]["pin_code"])
            for corner in rec["corners"]:
                v = study.values(corner)
                self.assertEqual(v[f"tap27_{tag}"], v["vref_27"])
                self.assertEqual((v[f"tapmin_{tag}"], v[f"tapmax_{tag}"]), (v["vref_min"], v["vref_max"]))

    def test_readme_quotes_the_committed_study(self):
        s, text = self.committed, (BENCH / "README.md").read_text()
        q, k = s["dr005"]["requirements"], s["metal_stage_k"]
        near = k["renulled_core_tt_3v3"]
        deltas = s["reference_delta"].values()
        lo, hi = (lambda key, fmt: format(min(d[key] for d in deltas), fmt),
                  lambda key, fmt: format(max(d[key] for d in deltas), fmt))
        quoted = [
            f"is {s['dtc']['worst_abs_ppm']['value']:.4f} ppm/°C",
            f"resolution of {s['dtc']['resolution_ppm']:.3f} ppm/°C",
            f"{s['tc_ppm_range'][0]:.2f} to {s['tc_ppm_range'][1]:.2f} ppm/°C at every code",
            f"{q['range_up']['worst_mv']:.2f} mV up, {q['range_down']['worst_mv']:.2f} mV down",
            f"{q['resolution']['worst_mv']:.3f} mV largest step",
            f"{q['code_coverage']['worst_codes']} levels ({q['code_coverage']['worst_bits']:.2f} bits)",
            f"{sum(c['pass'] for c in s['dr002']['checks'])} of {len(s['dr002']['checks'])} pass",
            f"{lo('dv27_mv', '+.3f')} to {hi('dv27_mv', '+.3f')} mV",
            f"{lo('diq27_na', '.1f')} to {hi('diq27_na', '.1f')} nA".replace("-", "−"),
            f"{s['ladder']['area_um2']['ladder']:,.1f} |",
            f"{k['fine_ohm']:.2f} Ω",
            f"{k['stock']['dtc_per_unit_ppm'][0]:.2f} to {k['stock']['dtc_per_unit_ppm'][1]:.2f} ppm/°C per increment",
            f"{near['dtc_per_unit_ppm']['up_1']:.1f} ppm/°C up and {near['dtc_per_unit_ppm']['down_1']:.1f} ppm/°C down",
            f"read {near['tc_at_plus_7_ppm']:.1f} ppm/°C",
            f"recover {near['tc_correction_ppm']:.1f} ppm/°C",
            f"leave {near['residual_over_correction_ppm'][0]:.1f} to {near['residual_over_correction_ppm'][1]:.1f} ppm/°C",
            f"{s['fleet_use']['total']['jobs']} Spot jobs, {s['fleet_use']['total']['corner_runs']} corner runs, "
            f"{s['fleet_use']['total']['engine_s']:.1f} s",
            f"records/{s['record_id']}.md",
        ]
        flat = " ".join(text.split())
        for phrase in quoted:
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, flat)
        tt = s["corners"]["tt_3.30v"]["codes"]
        for code in (26, 25, 2, 1, 0, -1, -2, -25, -26):
            self.assertIn(f"{tt[str(code)]['tap_27']:.6f} V", text)

    def mutated(self, edit):
        full = copy.deepcopy(self.full)
        edit(full)
        return study.grade(full, self.pins)

    def assert_ungraded(self, result, affected):
        self.assertFalse(result["overall_pass"])
        self.assertFalse(result["evidence_complete"])
        self.assertEqual(result["incomplete_corners"], sorted(affected))
        self.assertEqual(result["dr005"]["overall"], "INSUFFICIENT_EVIDENCE")
        self.assertFalse(result["dr002"]["overall_pass"])
        for cid, row in result["dr005"]["corners"].items():
            self.assertEqual(row["complete"], cid not in affected)
            for check in result["dr002"]["checks"]:
                if check["name"].endswith(f"[{cid}]"):
                    self.assertEqual(check["pass"], cid not in affected)

    def replay(self, full, pins, repeat_flag=False):
        """Both CLI modes on copies outside the repository:
        (exit code, strict JSON, [printed, saved Markdown], CSV rows).
        `repeat_flag` gives each pin check a `--pin-check` of its own."""
        def no_constant(token):
            raise AssertionError(f"{token} is not strict JSON")
        with tempfile.TemporaryDirectory() as tmp:
            repo, outside = Path(tmp) / "repo", Path(tmp) / "outside"
            (repo / "records").mkdir(parents=True)
            outside.mkdir()
            paths = [outside / f"{r['record_id']}.json" for r in full + pins]
            for path, record in zip(paths, full + pins, strict=True):
                path.write_text(json.dumps(record))
            groups = [[p] for p in paths[2:]] if repeat_flag else [paths[2:]] if pins else []
            args = [*map(str, paths[:2]), *(a for group in groups for a in ("--pin-check", *map(str, group)))]
            with patch.object(study, "HERE", repo), patch.object(study, "REPO", repo):
                with redirect_stdout(StringIO()) as printed:
                    code = study.main([*args, "--print"])
                self.assertEqual(list((repo / "records").iterdir()), [])
                with redirect_stdout(StringIO()) as written:
                    self.assertEqual(study.main(args), code)
            base = repo / written.getvalue().strip()
            saved, md = base.with_suffix(".json").read_text(), base.with_suffix(".md").read_text()
            rows = Path(f"{base}-codes.csv").read_text().splitlines()
            self.assertEqual(len(rows), 796)
            for text in (printed.getvalue(), saved, md):
                self.assertNotIn(tmp, text)
                self.assertNotIn(str(SIM.parent), text)
            return code, json.loads(saved, parse_constant=no_constant), [printed.getvalue(), md], rows[1:]

    def test_external_inputs_are_named_by_identity_not_location(self):
        code, s, texts, _ = self.replay(self.full, self.pins)
        self.assertEqual(code, 0)
        inputs = s["sources"]["full_matrix"] + s["sources"]["pin_checks"]
        self.assertEqual([i["json"] for i in inputs], [f"{PIN_IDS[c]}.json" for c in (0, -1, 26, -26)])
        for entry in inputs:
            self.assertTrue(entry["external"])
            self.assertRegex(entry["sha256"], r"^[0-9a-f]{64}$")
        for text in texts:
            self.assertIn("is not in this repository", text)
            self.assertIn(f"\n  {PIN_IDS[0]}.json \\\n", text)
        inside = study.source(RECORDS / f"{PIN_IDS[0]}.json")
        self.assertEqual(inside, self.committed["sources"]["full_matrix"][0])

    def test_a_reading_must_be_positive_and_inside_its_sweep(self):
        row = lambda v_27, v_min, v_max: {"tap_27": v_27, "tap_min": v_min, "tap_max": v_max}
        # One step of the reported seventh digit either side is rounding.
        for good in (row(1.2, 1.19, 1.21), row(1.200001, 1.19, 1.2), row(1.199999, 1.2, 1.21)):
            self.assertIsNone(study.reading_problem(good))
            self.assertIsNotNone(study.box_tc(good))
        for bad in (row(1.200002, 1.19, 1.2), row(1.199998, 1.2, 1.21), row(1.2, 1.21, 1.19),
                    row(1.217653, 1.217654, 1.217652), row(0.0, 0.0, 1.2), row(-1.2, -1.21, -1.19),
                    row(1.2, None, 1.21)):
            self.assertIsNotNone(study.reading_problem(bad), bad)
            self.assertIsNone(study.box_tc(bad))

    def test_invalid_readings_are_withheld_and_saved_as_strict_json(self):
        nan, inf = float("nan"), float("inf")
        cases = ((-1, {"tapmin_cp7": "tapmax_cp7", "tapmax_cp7": "tapmin_cp7"}, "code +7 reads"),
                 (-1, {"tapmax_cp7": nan}, "code +7 has no reading"),
                 (-1, {"tapmin_cp7": -inf}, "code +7 has no reading"),
                 (-1, {"tap27_cp7": -1.2}, "code +7 is not positive"),
                 (-1, {"vcore_s3": nan}, "-7 C (rails)"),
                 (26, {"tapmax_cp2": nan}, "code +2 has no reading"),
                 (26, {"vref_max": nan}, "pin +26 has no reading"),
                 (26, {"tc_ppm": nan}, "pin +26 has no reading"))
        for pin_code, edits, problem in cases:
            with self.subTest(pin_code=pin_code, edits=edits):
                rec = pin_record(pin_code)
                new = {n: measurement(rec, v)["value"] if isinstance(v, str) else v for n, v in edits.items()}
                for name, value in new.items():
                    measurement(rec, name)["value"] = value
                full = [self.full[0], rec] if pin_code == -1 else self.full
                code, s, texts, rows = self.replay(full, [rec] if pin_code == 26 else self.pins)
                self.assertEqual(code, 2)
                self.assert_ungraded(s, ["fs_2.97v"])
                self.assertIn(problem, " ".join(s["corners"]["fs_2.97v"]["problems"]))
                for text in texts:
                    self.assertIn(problem, text)
                    self.assertNotRegex(text, r"(?i)\b(nan|inf)\b")
                lost = [r.split(",")[:2] for r in rows if r.split(",")[7] == ""]
                self.assertEqual(lost, [["fs_2.97v", "7"]] if "cp7" in "".join(edits) else [])
                self.assertEqual(s["n_readings"], 795 - len(lost))

    def test_nonfinite_durations_are_unknown(self):
        rec = pin_record(0)
        rec["execution"]["submit_to_collect_wall_s"] = float("nan")
        rec["execution"]["jobs"][0]["job_elapsed_s"] = float("inf")
        rec["corners"][0]["elapsed_s"] = float("nan")
        use = study.fleet_use([rec])
        self.assertEqual([use["records"][0][k] for k in ("engine_s", "job_s", "submit_to_collect_s")], [None] * 3)
        self.assertIsNone(use["total"]["job_wall_bound_s"])

    def test_gaps_are_checked_against_the_node_voltages(self):
        # (sample edits as offsets from VA or as values, failed check, conflict)
        cases = (({"vb_s15": ("va_s15", 0.008)}, "loop_balanced", "loop_gap"),
                 ({"vb_s15": ("va_s15", -0.008)}, "loop_balanced", "loop_gap"),
                 ({"loop_gap_s15": 0.008}, "loop_balanced", "loop_gap"),
                 ({"loop_gap_s15": 0.002}, None, "loop_gap"),
                 ({"vbq_s15": ("va_s15", 0.010)}, "pnp_forward", "vbe_gap"),
                 ({"vbe_gap_s15": 0.25}, "pnp_forward", "vbe_gap"),
                 ({"vbe_gap_s15": 0.09}, None, "vbe_gap"))
        for pin_code in (-1, 26):
            for edits, failed, gap in cases:
                with self.subTest(pin_code=pin_code, edits=edits):
                    rec = pin_record(pin_code)
                    for name, value in edits.items():
                        if isinstance(value, tuple):
                            value = measurement(rec, value[0])["value"] + value[1]
                        measurement(rec, name)["value"] = value
                    full = [self.full[0], rec] if pin_code == -1 else self.full
                    s = study.grade(full, [rec] if pin_code == 26 else self.pins)
                    self.assert_ungraded(s, ["fs_2.97v"])
                    text = study.render(self.committed | s)
                    self.assertIn(f"{gap} at 125 C is recorded as", text)
                    self.assertEqual(f"off the operating point at 125 C ({failed})" in text, failed is not None)
                    self.assertNotIn("480 full-matrix samples passes", text)

    def test_committed_gaps_agree_with_the_node_voltages(self):
        for rec in self.full + self.pins:
            for corner in rec["corners"]:
                v = study.values(corner)
                for i in range(study.SAMPLES):
                    va = v[f"va_s{i}"]
                    self.assertAlmostEqual(v[f"loop_gap_s{i}"], abs(va - v[f"vb_s{i}"]), delta=1e-7)
                    self.assertAlmostEqual(v[f"vbe_gap_s{i}"], va - v[f"vbq_s{i}"], delta=1e-7)

    def test_the_pin_summary_must_match_its_own_samples(self):
        rec = pin_record(-1)
        measurement(rec, "vref_s15")["value"] = 0.7
        s = study.grade([self.full[0], rec], self.pins)
        self.assert_ungraded(s, ["fs_2.97v"])
        self.assertIn("the VREF pin disagrees with its own samples", " ".join(s["corners"]["fs_2.97v"]["problems"]))

    def assert_replay_withholds(self, pin_code, edits, problems):
        """Edit one deck at fs / 2.97 V, then replay it through both CLI modes."""
        rec = pin_record(pin_code)
        for name, value in edits.items():
            measurement(rec, name)["value"] = value
        full = [rec if pin_code == c else r for c, r in zip((0, -1), self.full, strict=True)]
        code, s, texts, _ = self.replay(full, [rec] if pin_code == 26 else self.pins)
        self.assertEqual(code, 2)
        self.assert_ungraded(s, ["fs_2.97v"])
        self.assertIsNone(s["reference_delta"]["fs_2.97v"])
        for text in (" ".join(s["corners"]["fs_2.97v"]["problems"]), *texts):
            for problem in problems:
                self.assertIn(problem, text)
            self.assertNotIn("480 full-matrix samples passes", text)

    def test_every_tap_stays_between_its_neighbours_on_the_divider(self):
        cases = ((-1, {"tapmax_cp7": 3.4}, ["code +7 has a sweep maximum of 3.400000 V"]),
                 (-1, {"tapmax_cp25": 1.28}, ["code +25 has a sweep maximum of 1.280000 V", "the regulated node"]),
                 (-1, {"tapmin_cp7": 0.1}, ["of code +7, the next node up"]),
                 (-1, {"tapmin_cn25": -0.1}, ["VSS has a sweep minimum", "-0.100000 V of code -25"]),
                 (-1, {"tap27_cp7": 1.217653, "tapmin_cp7": 1.217654, "tapmax_cp7": 1.217652},
                  ["code +7 reads a sweep minimum of 1.217654 V above its maximum of 1.217652 V"]),
                 (-1, {"vcore_s15": 0.0}, ["the VREF pin at 125 C reads 1.191942 V", "0.000000 V of the regulated node"]),
                 (26, {"vcore_s15": 0.0}, ["the VREF pin at 125 C reads"]))
        for pin_code, edits, problems in cases:
            with self.subTest(pin_code=pin_code, edits=edits):
                self.assert_replay_withholds(pin_code, edits, problems)

    def test_codes_swapped_within_one_deck_are_not_a_measurement(self):
        def swap(full):
            for name in ("tap27", "tapmin", "tapmax"):
                up, down = (measurement(full[0], f"{name}_{tag}") for tag in ("cp2", "cn2"))
                up["value"], down["value"] = down["value"], up["value"]
        self.assert_ungraded(self.mutated(swap), ["fs_2.97v"])

    def test_a_large_possible_tc_change_is_still_reported(self):
        rec = pin_record(-1)
        measurement(rec, "tapmax_cp7")["value"] += 0.002
        code, s, texts, _ = self.replay([self.full[0], rec], self.pins)
        self.assertEqual(code, 0)
        self.assertTrue(s["evidence_complete"])
        worst = s["dtc"]["worst_abs_ppm"]
        self.assertEqual((worst["corner_id"], worst["code"]), ("fs_2.97v", 7))
        self.assertGreater(worst["value"], 9)
        for text in texts:
            self.assertIn("above the 0.034 ppm/°C this bench resolves", text)

    def test_sweep_wide_extremes_must_match_the_samples(self):
        over = "loop_gap_max is 8.0000 mV, over the 5 mV loop_balanced limit"
        cases = ((-1, {"loop_gap_max": 0.008}, [over, "loop_gap_max is recorded as 8.0000 mV, but the samples give"]),
                 (26, {"loop_gap_max": 0.008}, [over]),
                 (-1, {"loop_gap_max": 0.002}, ["loop_gap_max is recorded as 2.0000 mV"]),
                 (-1, {"loop_gap_max": None}, ["loop_gap_max has no reading"]),
                 (-1, {"va_min": 0.1}, ["va_min is recorded as 100.0000 mV"]),
                 (-1, {"vb_max": 3.4}, ["vb_max is recorded as 3400.0000 mV"]),
                 (-1, {"vbq_min": 0.1}, ["vbq_min is recorded as 100.0000 mV"]))
        for pin_code, edits, problems in cases:
            with self.subTest(pin_code=pin_code, edits=edits):
                self.assert_replay_withholds(pin_code, edits, problems)

    def test_current_summaries_must_match_the_samples(self):
        negative = "iq_floor_ua is -1.00000 µA, which fails supply_delivers"
        cases = ((-1, {"iq_floor_ua": -1.0}, [negative, "iq_floor_ua is recorded as -1.00000 µA, but the samples give 27.97560 µA"]),
                 (26, {"iq_floor_ua": -1.0}, [negative]),
                 (0, {"iq_27_ua": -1.0}, ["iq_27_ua is recorded as -1.00000 µA"]),
                 (0, {"iq_peak_ua": 51.0}, ["iq_peak_ua is recorded as 51.00000 µA"]),
                 (-1, {"iq_cold_ua": -1.0}, ["iq_cold_ua is recorded as -1.00000 µA"]),
                 (26, {"iq_hot_ua": -1.0}, ["iq_hot_ua is recorded as -1.00000 µA"]))
        for pin_code, edits, problems in cases:
            with self.subTest(pin_code=pin_code, edits=edits):
                self.assert_replay_withholds(pin_code, edits, problems)

    def test_committed_current_summaries_agree_with_the_samples(self):
        for rec in self.full + self.pins:
            for corner in rec["corners"]:
                v = study.values(corner)
                iq = [v[f"iq_s{i}"] for i in range(study.SAMPLES)]
                self.assertEqual([v[f"iq_{k}_ua"] for k in ("peak", "floor", "cold", "hot")],
                                 [max(iq), min(iq), iq[0], iq[-1]])
                self.assertAlmostEqual(v["iq_27_ua"], study.at_27(iq[6], iq[7]), delta=1e-5)

    def test_a_repeated_pin_check_flag_keeps_every_record(self):
        code, s, _, _ = self.replay(self.full, self.pins, repeat_flag=True)
        self.assertEqual(code, 0)
        self.assertEqual(s["pin_checks"], self.committed["pin_checks"])
        self.assertEqual([i["json"] for i in s["sources"]["pin_checks"]], [f"{PIN_IDS[c]}.json" for c in (26, -26)])
        bad = pin_record(26)
        measurement(bad, "loop_gap_max")["value"] = 0.008
        for repeat_flag in (False, True):
            with self.subTest(repeat_flag=repeat_flag):
                code, s, texts, _ = self.replay(self.full, [bad, self.pins[1]], repeat_flag)
                self.assertEqual(code, 2)
                self.assert_ungraded(s, ["fs_2.97v"])
                self.assertEqual(sum(p["readings_compared"] for p in s["pin_checks"]), 270)
                for text in texts:
                    self.assertIn(f"pin check {PIN_IDS[26]}: loop_gap_max is 8.0000 mV", text)

    def test_a_sweep_wide_loop_violation_counts_inside_the_reporting_margin(self):
        rec = pin_record(-1)
        v = lambda name: measurement(rec, name)["value"]
        measurement(rec, "vb_s15")["value"] = v("va_s15") - 0.0049998
        measurement(rec, "loop_gap_s15")["value"] = 0.0049998
        measurement(rec, "vb_max")["value"] = max(v(f"vb_s{i}") for i in range(study.SAMPLES))
        for gap_max, graded in ((0.0049998, True), (0.0050004, False)):
            with self.subTest(gap_max=gap_max):
                measurement(rec, "loop_gap_max")["value"] = gap_max
                s = study.grade([self.full[0], rec], self.pins)
                if graded:
                    self.assertTrue(s["overall_pass"], s["corners"]["fs_2.97v"]["problems"])
                else:
                    self.assert_ungraded(s, ["fs_2.97v"])
                    self.assertEqual(s["corners"]["fs_2.97v"]["problems"],
                                     ["state b: loop_gap_max is 5.0004 mV, over the 5 mV loop_balanced limit"])

    def test_batch_blockers_apply_to_the_corners_of_each_record(self):
        for code in (0, 26):
            with self.subTest(pin_code=code):
                bad = pin_record(code)
                bad.update(overall_pass=False, overall_blockers=["remote model library sha256 mismatch"])
                full = [bad, self.full[1]] if code == 0 else self.full
                pins = [bad] if code == 26 else self.pins
                s = study.grade(full, pins)
                self.assert_ungraded(s, [f"{c['process']}_{c['supply_v']:.2f}v" for c in bad["corners"]])
                self.assertIn("remote model library sha256 mismatch", study.render(self.committed | s))

    def test_flat_corner_matrices_cannot_pass_even_if_every_code_is_present(self):
        full, pins = copy.deepcopy((self.full, self.pins))
        exp = tap.cr.load_experiment(SIM / tap.BENCH)
        for rec in full + pins:
            for corner in rec["corners"]:
                corner["measurements"] = rec["corners"][0]["measurements"]
            rec["spread_checks"] = tap.cr.spread_checks(exp, rec["corners"])
            self.assertFalse(rec["spread_checks"][0]["pass"])
            rec["overall_pass"] = False
        s = study.grade(full, pins)
        self.assertEqual(s["n_readings"], 795)
        self.assert_ungraded(s, self.study["corners"])
        self.assertIsNone(s["dtc"]["worst_abs_ppm"])
        self.assertTrue(all(p["problems"] for p in s["pin_checks"]))
        self.assertIn("spread below min_spread", study.render(self.committed | s))

    def test_recorded_spread_failure_survives_a_passing_recheck(self):
        pin = pin_record(26)
        pin["spread_checks"][0].update({"pass": False, "reason": "failed at collection"})
        pin["overall_pass"] = False
        s = study.grade(self.full, [pin])
        self.assert_ungraded(s, [f"{p}_2.97v" for p in tap.PROCESSES])
        self.assertIn("failed at collection", study.render(self.committed | s))

    def test_a_measured_current_limit_failure_does_not_erase_trim_evidence(self):
        def over_limit(full):
            corner = full[0]["corners"][0]
            hot = {m["name"]: m for m in corner["measurements"] if m["name"] in ("iq_s15", "iq_hot_ua", "iq_peak_ua")}
            for m in hot.values():
                m["value"] = 51.0
            hot["iq_peak_ua"].update({"reason": "above max 50", "pass": False})
            corner["pass"] = full[0]["overall_pass"] = False
        s = self.mutated(over_limit)
        self.assertTrue(s["evidence_complete"])
        self.assertEqual(s["dr005"]["overall"], "PASS")
        self.assertTrue(s["dr002"]["overall_pass"])

    def test_missing_current_only_removes_its_own_reference_delta(self):
        cid = "tt_2.97v"
        for name, field in (("iq_peak_ua", "diq_peak_na"), ("iq_27_ua", "diq27_na")):
            with self.subTest(name=name):
                rec = pin_record(0)
                next(m for m in rec["corners"][0]["measurements"] if m["name"] == name)["value"] = None
                s = study.grade([rec, self.full[1]], self.pins)
                self.assertTrue(s["overall_pass"])
                expected = self.study["reference_delta"][cid] | {field: None}
                self.assertEqual(s["reference_delta"][cid], expected)
                text = study.render(self.committed | s)
                row = next(line for line in text.splitlines() if line.startswith(f"| `{cid}` |"))
                self.assertIn(f"| {expected['dv27_mv']:+.3f} | {expected['dtc_ppm']:+.4f} |", row)
                self.assertEqual(row.count("n/a"), 1)
                self.assertEqual(row.split("|")[-2 if field == "diq_peak_na" else -3].strip(), "n/a")

    def test_the_two_matrix_pins_are_required_in_either_order(self):
        with self.assertRaisesRegex(ValueError, "pin 0"):
            study.grade([self.pins[0], self.full[1]], [])
        odd = pin_record(-1)
        odd["ladder"]["pin_code"] = 25
        with self.assertRaisesRegex(ValueError, "pin -1"):
            study.grade([self.full[0], odd], [])
        self.assertEqual(study.grade(self.full[::-1], [])["reference_delta"], self.study["reference_delta"])

    def test_a_contradictory_pin_check_disqualifies_only_that_corner(self):
        pin = pin_record(26)
        for m in pin["corners"][0]["measurements"]:
            if m["name"] in ("tap27_cp26", "tapmin_cp26", "tapmax_cp26", "vref_27", "vref_min", "vref_max"):
                m["value"] -= 0.010
        s = study.grade(self.full, [pin])
        self.assert_ungraded(s, ["tt_2.97v"])
        check = s["pin_checks"][0]
        self.assertAlmostEqual(check["worst_dv_uv"], 10000)
        self.assertIn("tt_2.97v", " ".join(check["problems"]))
        self.assertIn("+26", " ".join(s["corners"]["tt_2.97v"]["problems"]))

    def test_a_pin_check_cannot_silently_skip_requested_corners(self):
        pin = pin_record(26)
        pin["corners"].pop(0)
        self.assert_ungraded(study.grade(self.full, [pin]), ["tt_2.97v"])
        pin["corners"].clear()
        s = study.grade(self.full, [pin])
        self.assert_ungraded(s, [f"{p}_2.97v" for p in tap.PROCESSES])
        self.assertIsNone(s["pin_checks"][0]["worst_dv_uv"])
        self.assertIn("| +26 | 5 | 0 | n/a | n/a |", study.render(self.committed | s))

    def test_pin_check_includes_the_actual_pin_and_other_taps_at_bench_resolution(self):
        for name, delta, valid in (("vref_27", 1e-6, True), ("vref_27", 10e-6, False),
                                   ("tc_ppm", 0.1, False), ("tapmin_cp2", 10e-6, False)):
            with self.subTest(name=name, delta=delta):
                pin = pin_record(26)
                next(m for m in pin["corners"][0]["measurements"] if m["name"] == name)["value"] += delta
                s = study.grade(self.full, [pin])
                if valid:
                    self.assertTrue(s["overall_pass"])
                else:
                    self.assert_ungraded(s, ["tt_2.97v"])

    def test_cli_reports_incomplete_evidence_when_code_zero_is_unavailable(self):
        exp, matrix = tap.experiment(0)
        home = next(c for c in matrix if (c.process, c.supply_v) == ("tt", 3.3))
        for failure in ("tapmax_c0", "tap27_c0", "missing corner"):
            with self.subTest(failure=failure), tempfile.TemporaryDirectory() as tmp:
                rec = pin_record(0)
                index = next(i for i, c in enumerate(rec["corners"]) if c["corner_id"] == home.id)
                if failure == "missing corner":
                    rec["corners"][index] = tap.batch_sim.synthetic_failure(
                        exp, home, tap.screen.TIMEOUT_S, "no result returned", tap.cr.evaluate_measurements, None)
                    rec["overall_blockers"] = [f"{home.id}: no result returned"]
                else:
                    measurements = rec["corners"][index]["measurements"]
                    next(m for m in measurements if m["name"] == failure)["value"] = (
                        0.0 if failure == "tap27_c0" else None)
                rec["overall_pass"] = False
                path = Path(tmp) / "missing.json"
                path.write_text(json.dumps(rec))
                run = subprocess.run(
                    [sys.executable, "-B", BENCH / "study.py", path, RECORDS / f"{PIN_IDS[-1]}.json", "--print"],
                    capture_output=True, text=True)
                self.assertEqual(run.returncode, 2, run.stderr)
                self.assertIn("Evidence is INCOMPLETE", run.stdout)
                self.assertIn("INSUFFICIENT_EVIDENCE", run.stdout)
                self.assertIn("tt_3.30v` | not graded", run.stdout)
                self.assertRegex(run.stdout, r"\| \+1 \| b \| .* \| n/a \|")
                if failure == "missing corner":
                    self.assertIn("no result returned", run.stdout)

    def test_missing_job_time_does_not_hide_known_engine_time(self):
        rec = pin_record(0)
        rec["execution"]["jobs"][1]["job_elapsed_s"] = None
        use = study.fleet_use([rec, self.full[1]])
        self.assertIsNone(use["records"][0]["job_s"])
        self.assertIsNone(use["total"]["job_s"])
        self.assertAlmostEqual(use["total"]["engine_s"], 57.2 + 54.1)
        self.assertIsNone(use["total"]["job_wall_bound_s"])

    def test_cli_reports_poll_timeout_without_job_timing_in_both_modes(self):
        pin = pin_record(26)
        exp, matrix = tap.experiment(26, (2.97,))
        job, = pin["execution"]["jobs"]
        job["job_elapsed_s"] = None
        job["remote"] = {"state": "running"}
        # Batch sums only the engine times it has seen, even if none arrived.
        pin["execution"]["corner_runtime_sum_s"] = 0
        timeout = {"status": "error", "diagnostics": [
            {"severity": "error", "code": "batch_poll_timeout", "message": "job still running"}]}
        pin["corners"] = [tap.batch_sim.corner_result(
            exp, c, timeout, tap.screen.TIMEOUT_S, tap.cr.evaluate_measurements, job, "") for c in matrix]
        tap.screen.add_operating_point(pin["corners"], tap.CHECK, "forward")
        pin["spread_checks"] = tap.cr.spread_checks(exp, pin["corners"])
        pin["overall_pass"] = False

        code, s, texts, _ = self.replay(self.full, [pin])
        self.assertEqual(code, 2)
        self.assert_ungraded(s, [f"{p}_2.97v" for p in tap.PROCESSES])
        fleet = s["fleet_use"]
        for row in (fleet["records"][-1], fleet["total"]):
            self.assertIsNone(row["job_s"])
            self.assertIsNone(row["engine_s"])
        self.assertIsNone(fleet["total"]["job_wall_bound_s"])
        for text in texts:
            self.assertIn("Evidence is INCOMPLETE", text)
            self.assertIn("batch_poll_timeout", text)
            self.assertIn(f"| `{PIN_IDS[26]}` | 1 | 5 | n/a | n/a |", text)
            self.assertIn("| **Total** | 7 | 35 | n/a | n/a |", text)
            self.assertNotIn("instance-hour", text)

    def test_a_missing_reading_withholds_the_pass(self):
        def drop(full):
            corner = next(c for c in full[1]["corners"] if study.key(c) == ("ff", 2.97))
            next(m for m in corner["measurements"] if m["name"] == "tapmax_cp7")["value"] = None
        s = self.mutated(drop)
        self.assert_ungraded(s, ["ff_2.97v"])
        self.assertIn("code +7 has no reading", s["corners"]["ff_2.97v"]["problems"])
        self.assertIn("ff_2.97v", study.render(self.committed | s))

    def test_an_off_branch_sample_withholds_the_pass(self):
        def collapse(full):
            corner = next(c for c in full[0]["corners"] if study.key(c) == ("fs", 2.97))
            corner["operating_point"] = {"on_branch": 15, "off_branch": [
                {"temperature_c": 125, "failed": ["loop_balanced"]}]}
        s = self.mutated(collapse)
        self.assertFalse(s["overall_pass"])
        self.assertEqual(s["corners"]["fs_2.97v"]["problems"],
                         ["state a: off the operating point at 125 C (loop_balanced)"])

    def test_reported_sample_failure_survives_a_passing_recheck(self):
        rec = pin_record(-1)
        summary = next(m for m in rec["corners"][0]["measurements"] if m["name"] == "samples_on_branch")
        summary.update({"pass": False, "value": 15, "reason": "non-physical sample at 26 C (legs_equal)"})
        s = study.grade([self.full[0], rec], self.pins)
        self.assert_ungraded(s, ["tt_2.97v"])
        self.assertIn(summary["reason"], study.render(self.committed | s))

    def test_recheck_operating_point_despite_passing_summary(self):
        for code, name, value, failed in ((-1, "iq_s15", None, "supply_delivers"),
                                           (-1, "loop_gap_s15", 0.008, "loop_balanced"),
                                           (26, "vcore_s15", 3.3, "rails")):
            with self.subTest(code=code, name=name):
                rec = pin_record(code)
                corner = next(c for c in rec["corners"] if study.key(c) == ("fs", 2.97))
                measurements = corner["measurements"]
                m = next(m for m in measurements if m["name"] == name)
                if value is None:
                    measurements.remove(m)
                else:
                    m["value"] = value
                full = [self.full[0], rec] if code == -1 else self.full
                s = study.grade(full, [rec] if code == 26 else self.pins)
                self.assert_ungraded(s, ["fs_2.97v"])
                self.assertIn(f"125 C ({failed})", " ".join(s["corners"]["fs_2.97v"]["problems"]))
                text = study.render(self.committed | s)
                self.assertIn(f"125 C ({failed})", text)
                self.assertNotIn("480 full-matrix samples passes", text)

    def test_regulation_checks_each_deck_peak_independently(self):
        for code, state, factor in ((-1, "b", 0.85), (0, "a", 0.85), (0, "a", 1.05)):
            with self.subTest(state=state, factor=factor):
                rec = pin_record(code)
                corner = next(c for c in rec["corners"] if study.key(c) == ("fs", 2.97))
                for m in corner["measurements"]:
                    if m["name"].startswith(("vcore_s", "vref_", "tap27_", "tapmin_", "tapmax_")):
                        m["value"] *= factor
                other = self.full[0 if code == -1 else 1]
                s = study.grade([rec, other], [])
                self.assertTrue(s["evidence_complete"])
                self.assertFalse(s["dr002"]["overall_pass"])
                reg = next(c for c in s["dr002"]["checks"] if c["name"] == "regulation[fs_2.97v]")
                self.assertFalse(reg["pass"])
                self.assertIn(f"state {state}", reg["detail"])
                self.assertIn(f"{1.269178 * factor:.6f} V", reg["detail"])
                self.assertIn(reg["detail"], study.render(self.committed | s))

    def test_a_reversed_step_fails_the_trim_row(self):
        def shift(full):
            # State b regulating 0.3 % high puts each odd code above the next
            # even one. Both decks are still valid sweeps of a divider.
            corner = next(c for c in full[1]["corners"] if study.key(c) == ("tt", 3.3))
            for m in corner["measurements"]:
                if m["name"].startswith(("vcore_s", "vref_", "tap27_", "tapmin_", "tapmax_")):
                    m["value"] *= 1.003
        s = self.mutated(shift)
        self.assertTrue(s["evidence_complete"])
        self.assertEqual(s["dr005"]["overall"], "FAIL")
        self.assertFalse(next(c for c in s["dr002"]["checks"] if c["name"] == "monotonic[tt_3.30v]")["pass"])


if __name__ == "__main__":
    unittest.main()
