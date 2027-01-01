"""The divider-tap trim moves the tap only, and its study withholds a pass on
incomplete evidence (issue #1031)."""

import copy
import json
import re
import sys
import unittest
from fractions import Fraction
from pathlib import Path

SIM = Path(__file__).resolve().parents[1]
BENCH = SIM / "divider-tap-trim"
sys.path.insert(0, str(BENCH))
import run_divider_tap_trim as tap
import stock_r2_trim_tc as stock
import study

RECORDS = BENCH / "records"


def record(suffix):
    (path,) = RECORDS.glob(f"*-{suffix}.json")
    return json.loads(path.read_text())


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
        for suffix, pin_code in (("pin-c0", 0), ("pin-cn1", -1), ("pin-cp26", 26), ("pin-cn26", -26)):
            with self.subTest(pin_code=pin_code):
                (snapshot,) = (BENCH / "netlist-snapshots").glob(f"*-{suffix}.spice")
                self.assertEqual(snapshot.read_text(),
                                 "\n".join(tap.ladder_body(base, pin_code)) + "\n.end\n")
                self.assertEqual(record(suffix)["ladder"]["pin_code"], pin_code)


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
        cls.full = [record("pin-c0"), record("pin-cn1")]
        cls.pins = [record("pin-cp26"), record("pin-cn26")]
        cls.study = study.grade(cls.full, cls.pins)

    def test_committed_study_is_what_the_records_grade_to(self):
        committed = record("study")
        fresh = json.loads(json.dumps(self.study))
        for name in ("corners", "dr005", "dr002", "dtc", "pin_checks", "reference_delta",
                     "metal_stage_k", "ladder", "overall_pass", "evidence_complete"):
            with self.subTest(name=name):
                self.assertEqual(fresh[name], committed[name])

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
        s, text = record("study"), (BENCH / "README.md").read_text()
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

    def test_a_missing_reading_withholds_the_pass(self):
        def drop(full):
            corner = next(c for c in full[1]["corners"] if study.key(c) == ("ff", 2.97))
            next(m for m in corner["measurements"] if m["name"] == "tapmax_cp7")["value"] = None
        s = self.mutated(drop)
        self.assertFalse(s["overall_pass"])
        self.assertEqual(s["incomplete_corners"], ["ff_2.97v"])
        self.assertIn("code +7 has no reading", s["corners"]["ff_2.97v"]["problems"])
        self.assertEqual(s["dr005"]["overall"], "INSUFFICIENT_EVIDENCE")
        self.assertFalse(any(c["pass"] for c in s["dr002"]["checks"] if c["name"].endswith("[ff_2.97v]")))
        self.assertIn("ff_2.97v", study.render(s | {"record_id": "x", "sources": record("study")["sources"],
                                                    "fleet_use": record("study")["fleet_use"]}))

    def test_an_off_branch_sample_withholds_the_pass(self):
        def collapse(full):
            corner = next(c for c in full[0]["corners"] if study.key(c) == ("fs", 2.97))
            corner["operating_point"] = {"on_branch": 15, "off_branch": [
                {"temperature_c": 125, "failed": ["loop_balanced"]}]}
        s = self.mutated(collapse)
        self.assertFalse(s["overall_pass"])
        self.assertEqual(s["corners"]["fs_2.97v"]["problems"],
                         ["state a: off the operating point at 125 C (loop_balanced)"])

    def test_a_reversed_step_fails_the_trim_row(self):
        def swap(full):
            corner = next(c for c in full[0]["corners"] if study.key(c) == ("tt", 3.3))
            by_name = {m["name"]: m for m in corner["measurements"]}
            by_name["tap27_cp2"]["value"] = by_name["tap27_cn2"]["value"]
        s = self.mutated(swap)
        self.assertEqual(s["dr005"]["overall"], "FAIL")
        self.assertFalse(next(c for c in s["dr002"]["checks"] if c["name"] == "monotonic[tt_3.30v]")["pass"])


if __name__ == "__main__":
    unittest.main()
