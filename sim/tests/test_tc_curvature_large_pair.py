"""The large-pair screen (issue #1030) must grade the circuit it describes
and refuse to grade a sweep that left the regulated branch."""

import contextlib
import io
import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "tc-curvature-candidates"))
import large_pair as lp
import run_large_pair as screen

# fs / 2.97 V samples of the scaled bare core, from the probe set's own sweep:
# the regulated state at 115 C and the high-current state at 125 C.
REGULATED = {"vref": 1.19779, "core": 1.232013, "gdrv": 1.868597, "va": 0.5594358, "vb": 0.5596323,
             "vbq": 0.48864, "tail": 1.829517, "iq": 40.7226}
HIGH = {"vref": 2.754719, "core": 2.833425, "gdrv": 0.732466, "va": 0.5832855, "vb": 0.7294275,
        "vbq": 0.50723, "tail": 2.339144, "iq": 312.319}
MULT = screen.head_mult("large-pair")
RECORDS = SIM / "tc-curvature-candidates/records"
KEY_RECORD = RECORDS / "20270101-154806-90daa9e1-large-pair-key-corners.json"


def with_heads(sample, legs_ua=(4.84, 4.84, 4.84), unit_ohm=542.0):
    """Add head-chain drops for three leg currents (r1, r2a, r2b)."""
    drops = {f"head_{leg}": -i * 1e-6 * MULT[leg] * unit_ohm for leg, i in zip(("r1", "r2a", "r2b"), legs_ua)}
    return sample | drops


def strict_json(text):
    """`json.loads` accepts NaN and Infinity, which are not JSON."""
    def refuse(token):
        raise ValueError(f"not JSON: {token}")
    return json.loads(text, parse_constant=refuse)


def corner(samples, supply_v=2.97, passed=True):
    measurements = [
        {"name": f"{name}_s{i}", "value": value}
        for i, sample in enumerate(samples)
        for name, value in sample.items()
    ]
    return {"corner_id": "fs_27c_2.97v", "process": "fs", "supply_v": supply_v, "temperature_c": 27,
            "pass": passed, "measurements": measurements}


class CardEditTests(unittest.TestCase):
    def test_every_pinned_snapshot_receives_the_same_core_edit(self):
        for bench, path in screen.SNAPSHOTS.items():
            with self.subTest(bench=bench):
                base = screen.cr.netlist_body(path)
                body = lp.body(base)
                self.assertIn(lp.Q1_LARGE, body)
                self.assertNotIn(lp.Q1_STOCK, body)
                self.assertIn(lp.Q2, body)
                self.assertIn(".param n_r2=63", body)
                self.assertIn(".param n_r1=7", body)
                top = [ln for ln in body if ln.startswith("XDIVT_")]
                bottom = [ln for ln in body if ln.startswith("XDIVB_")]
                self.assertEqual((len(top), len(bottom)), (4, 140))
                self.assertTrue(top[0].startswith("XDIVT_0 VCORE ") and " VOUT VSS " in top[-1])
                self.assertTrue(bottom[0].startswith("XDIVB_0 VOUT ") and " VSS VSS " in bottom[-1])
                self.assertEqual(len({ln.split(" ", 3)[3] for ln in top + bottom}), 1, "identical units")
                for card in lp.CORE_OUTPUT_CARDS:
                    self.assertFalse(any(ln.startswith(card) for ln in body), card)
                self.assertEqual(sum(" VCORE " in ln for ln in body if ln.startswith(("XMPOUT", "XR2A ", "XR2B "))), 3)
                self.assertEqual(len(body), len(base) + 1 + 144)

    def test_unscaled_edit_keeps_the_output_node(self):
        base = screen.cr.netlist_body(screen.SNAPSHOTS["output-voltage-tc"])
        body = lp.body(base, divider=None)
        self.assertEqual(len(body), len(base))
        self.assertFalse(any("VCORE" in ln for ln in body))

    def test_a_body_that_is_not_the_stock_core_is_refused(self):
        base = screen.cr.netlist_body(screen.SNAPSHOTS["output-voltage-tc"])
        with self.assertRaises(ValueError):
            lp.body(lp.body(base))
        with self.assertRaises(ValueError):
            lp.body([ln for ln in base if ln != lp.Q2])

    def test_injector_is_attached_once_and_only_where_the_bench_lacks_it(self):
        stock = screen.cr.netlist_body(screen.SNAPSHOTS["output-voltage-tc"])
        self.assertEqual(screen.variant_body("key-corners", "stock-k"), stock)
        for variant in ("large-pair", "stock-k-injector"):
            body = screen.variant_body("key-corners", variant)
            self.assertEqual(body.count(screen.INJECTOR_INSTANCE), 1)
            self.assertEqual(sum(ln.startswith(".subckt startup_injector ") for ln in body), 1)
            self.assertTrue(any(ln.startswith("XMNC VDD VSENSE GDRV VSS ") for ln in body), "the clamp")
        bare = screen.variant_body("key-corners", "large-pair-bare")
        self.assertFalse(any("startup_injector" in ln for ln in bare if not ln.startswith("*")))
        startup = screen.variant_body("startup-stability", "large-pair")
        self.assertEqual(sum(ln.startswith(".subckt startup_injector ") for ln in startup), 1)
        self.assertNotIn(screen.INJECTOR_INSTANCE, startup)
        self.assertTrue(any(ln.startswith("VPREF ") for ln in startup), "i_ref_clamp probe")

    def test_replica_counts_follow_the_variant(self):
        self.assertEqual(screen.head_mult("large-pair"), {"r1": 6, "r2a": 80, "r2b": 80})
        self.assertEqual(screen.head_mult("stock-k"), {"r1": 6, "r2a": 68, "r2b": 68})


class OperatingPointTests(unittest.TestCase):
    def test_regulated_and_high_current_states_are_told_apart(self):
        good = screen.operating_point(with_heads(REGULATED), 2.97, MULT)
        self.assertEqual(good, {"verdict": "regulated", "failed": []})
        bad = screen.operating_point(with_heads(HIGH, (15.05, 16.10, 15.05)), 2.97, MULT)
        self.assertEqual(bad["verdict"], "off_branch")
        self.assertTrue({"loop_balanced", "mirror_drive", "output_headroom", "legs_equal"} <= set(bad["failed"]))

    def test_each_check_flags_on_its_own(self):
        cases = {
            "rails": {"vref": -0.2},
            "supply_delivers": {"iq": -3.0},
            "loop_balanced": {"vb": REGULATED["va"] + 0.006},
            "pnp_forward": {"vbq": REGULATED["va"] + 0.01},
            "mirror_drive": {"gdrv": 2.97 - 1.81},
            "output_headroom": {"core": 2.97 - 0.49},
        }
        for name, change in cases.items():
            with self.subTest(check=name):
                result = screen.operating_point(with_heads(REGULATED | change), 2.97, MULT)
                self.assertIn(name, result["failed"])
        uneven = screen.operating_point(with_heads(REGULATED, (4.84, 4.84, 5.0)), 2.97, MULT)
        self.assertEqual(uneven["failed"], ["legs_equal"])

    def test_a_reversed_leg_is_not_an_equal_leg(self):
        for legs in ((4.84, -4.84, 4.84), (-4.84, 4.84, 4.84), (-4.84, -4.84, -4.84)):
            with self.subTest(legs=legs):
                result = screen.operating_point(with_heads(REGULATED, legs), 2.97, MULT)
                self.assertEqual(result, {"verdict": "off_branch", "failed": ["legs_equal"]})

    def test_a_missing_value_is_not_a_verdict(self):
        result = screen.operating_point(with_heads(REGULATED) | {"tail": None}, 2.97, MULT)
        self.assertEqual(result, {"verdict": "missing", "failed": ["tail"]})


class GradeTests(unittest.TestCase):
    def sweep(self, **last):
        samples = [with_heads(REGULATED) for _ in range(screen.SAMPLES)]
        samples[-1] = samples[-1] | last
        return samples

    def test_clean_sweep_passes_and_reports_the_screen_quantities(self):
        graded = screen.grade_corner(corner(self.sweep(vref=1.1970)), MULT)
        self.assertEqual((graded["grade"], graded["flagged"]), ("pass", []))
        self.assertAlmostEqual(graded["vref_27"], 1.19779)
        self.assertAlmostEqual(graded["tc_ppm"], (1.19779 - 1.1970) / (1.19779 * 165) * 1e6)
        self.assertEqual(len(graded["samples"]), 16)
        self.assertEqual(graded["samples"][-1]["temperature_c"], 125)

    def test_one_off_branch_sample_fails_the_sweep_whatever_the_batch_said(self):
        samples = self.sweep()
        samples[-1] = with_heads(HIGH, (15.05, 16.10, 15.05))
        graded = screen.grade_corner(corner(samples, passed=True), MULT)
        self.assertEqual(graded["grade"], "fail")
        self.assertEqual([f["temperature_c"] for f in graded["flagged"]], [125])
        self.assertIn("1 sample(s) off the regulated branch", graded["reasons"])

    def test_limits_are_strict_and_the_window_is_inclusive(self):
        at_tc = 1.19779 - 50e-6 * 1.19779 * 165
        self.assertIn("box TC", screen.grade_corner(corner(self.sweep(vref=at_tc - 1e-9)), MULT)["reasons"])
        self.assertIn("peak Iq", screen.grade_corner(corner(self.sweep(iq=50.0)), MULT)["reasons"])
        self.assertEqual(screen.grade_corner(corner(self.sweep(iq=49.999)), MULT)["grade"], "pass")
        low = [s | {"vref": 1.176} for s in self.sweep()]
        self.assertEqual(screen.grade_corner(corner(low), MULT)["grade"], "pass")
        low[3] = low[3] | {"vref": 1.1759}
        self.assertIn("VREF window", screen.grade_corner(corner(low), MULT)["reasons"])

    def test_a_sweep_the_batch_record_failed_cannot_pass_here(self):
        graded = screen.grade_corner(corner(self.sweep(), passed=False), MULT)
        self.assertEqual((graded["grade"], graded["reasons"]), ("fail", ["the batch record fails this sweep"]))

    def test_missing_samples_make_no_claim(self):
        samples = self.sweep()
        samples[4] = samples[4] | {"vref": None}
        graded = screen.grade_corner(corner(samples), MULT)
        self.assertEqual(graded["grade"], "no_claim")
        self.assertEqual(graded["flagged"][0]["verdict"], "missing")
        self.assertIsNone(graded["tc_ppm"])

    def test_a_non_finite_reading_is_a_missing_one(self):
        for value in (float("nan"), float("inf")):
            graded = screen.grade_corner(corner(self.sweep(vref=value)), MULT)
            self.assertEqual(graded["grade"], "no_claim")
            self.assertEqual(graded["flagged"], [{"temperature_c": 125, "verdict": "missing", "failed": ["vref"]}])

    def test_tc_is_unavailable_without_a_positive_room_temperature_output(self):
        for level in (0.0, -1.2):
            samples = self.sweep()
            samples[6], samples[7] = samples[6] | {"vref": level}, samples[7] | {"vref": level}
            graded = screen.grade_corner(corner(samples), MULT)
            self.assertEqual(graded["grade"], "fail")
            self.assertIsNone(graded["tc_ppm"])
            self.assertTrue(any(r.startswith("box TC unavailable") for r in graded["reasons"]))

    def test_check_files_are_appended_never_overwritten(self):
        with tempfile.TemporaryDirectory() as tmp:
            record = Path(tmp) / "20270101-000000-abcdef12-large-pair-key-corners.json"
            record.write_text(json.dumps({"overall_pass": True, "corners": [corner(self.sweep())]}))
            check = screen.write_check(record, "large-pair", "key-corners")
            self.assertTrue(check["pass"])
            written = json.loads(record.with_name(record.stem + "-check.json").read_text())
            self.assertEqual(written["source_record"], record.stem)
            self.assertIn("| `fs_27c_2.97v` |", record.with_name(record.stem + "-check.md").read_text())
            with self.assertRaises(screen.cr.HarnessError):
                screen.write_check(record, "large-pair", "key-corners")


    def test_the_recorded_checks_regrade_to_the_same_result(self):
        """Every committed check, rebuilt from its record: same verdicts and numbers."""
        recorded = sorted(p for p in RECORDS.glob("*-check.json") if "large-pair" in p.name or "stock-k" in p.name)
        self.assertEqual(len(recorded), 5)
        for path in recorded:
            with self.subTest(record=path.name), tempfile.TemporaryDirectory() as tmp:
                old = json.loads(path.read_text())
                copy = Path(tmp) / f"{old['source_record']}.json"
                copy.write_bytes(path.with_name(copy.name).read_bytes())
                new = json.loads(json.dumps(screen.write_check(copy, old["variant"], old["bench"])))
                self.assertEqual(new["record_blockers"], [])
                for before, after in zip(old["corners"], new["corners"], strict=True):
                    self.assertEqual(after, after | before)
                self.assertEqual(new | {"corners": None}, new | old | {"corners": None})


class SavedVerdictTests(unittest.TestCase):
    """`main()` on a simulated batch backend that returns an edited copy of the
    recorded key-corner readings. The record, the check and the exit code must
    agree."""

    def run_main(self, edit=lambda values: None, blockers=()):
        """Run the key-corner screen with `edit` applied to the `fs_27c_2.97v`
        readings; return (exit code, record, check, record md, check md)."""
        readings = {c["corner_id"]: {m["name"]: m["value"] for m in c["measurements"]}
                    for c in json.loads(KEY_RECORD.read_text())["corners"]}
        edit(readings["fs_27c_2.97v"])

        def batch(exp, pin, pdk, points, *args, **kwargs):
            rows = []
            for point in points:
                values = {k: v for k, v in readings[point.id].items() if v is not None}
                checks, ok = screen.cr.evaluate_measurements(exp, values)
                rows.append({"corner_id": point.id, "process": point.process, "temperature_c": point.temp_c,
                             "supply_v": point.supply_v, "measurements": checks, "pass": ok,
                             "batch": {"failure": None}})
            return rows, list(blockers), {}

        stamp = ("20270101-000000-abcdef12", {"sha": "abcdef12", "branch": "b", "dirty": False},
                 datetime(2027, 1, 1, tzinfo=timezone.utc))
        pdk = SimpleNamespace(root="/pdk", variant="sky130A", installed_commit="x", matches_pin=True, lib_file="/pdk/lib")
        screen.cr.BUILD_DIR.mkdir(exist_ok=True)  # git-ignored, and inside the repo as record links require
        with tempfile.TemporaryDirectory(dir=screen.cr.BUILD_DIR) as tmp, contextlib.ExitStack() as stack:
            here = Path(tmp) / "screen"
            for target, name, value in (
                (screen, "HERE", here),
                (screen.cr, "BUILD_DIR", Path(tmp) / "build"),
                (screen.cr, "tool_versions", dict.fromkeys(("ngspice", "xschem", "platform", "python"), "x").copy),
                (screen.cr, "first_line", lambda cmd: "x"),
                (screen.batch_sim, "execute", batch),
                (screen.sim_common, "new_record_id", lambda: stamp),
                (screen.sim_common, "check_pdk_and_ngspice", lambda *a, **k: pdk),
                (screen.sim_common, "require_artifact_store", lambda: None),
                (screen.sim_common, "publish_corner_evidence", lambda *a: None),
            ):
                stack.enter_context(patch.object(target, name, value))
            stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
            code = screen.main(["large-pair", "--bench", "key-corners"])
            base = here / "records" / f"{stamp[0]}-large-pair-key-corners"
            texts = [Path(f"{base}{suffix}").read_text() for suffix in (".json", "-check.json", ".md", "-check.md")]
        return code, strict_json(texts[0]), strict_json(texts[1]), texts[2], texts[3]

    def assert_failed_everywhere(self, result):
        code, record, check, record_md, check_md = result
        self.assertEqual((code, record["overall_pass"], check["pass"]), (2, False, False))
        self.assertIn("**Overall: FAIL**", record_md)
        self.assertIn("Verdict: **FAIL**", check_md)

    def test_the_recorded_readings_pass_everywhere(self):
        code, record, check, record_md, check_md = self.run_main()
        self.assertEqual((code, record["overall_pass"], check["pass"]), (0, True, True))
        self.assertIn("**Overall: PASS**", record_md)
        self.assertIn("Verdict: **PASS**", check_md)
        self.assertEqual([c["operating_point"]["on_branch"] for c in record["corners"]], [16] * 5)

    def test_an_off_branch_leg_fails_the_record_as_well_as_the_check(self):
        for label, factor in (("reversed", -1), ("5 % high", 1.05)):
            with self.subTest(leg=label):
                result = self.run_main(lambda v: v.update(head_r2a_s15=v["head_r2a_s15"] * factor))
                self.assert_failed_everywhere(result)
                _, record, check, record_md, _ = result
                self.assertEqual([c["pass"] for c in record["corners"]], [True] * 4 + [False])
                off = [{"temperature_c": 125, "verdict": "off_branch", "failed": ["legs_equal"]}]
                self.assertEqual(record["corners"][-1]["operating_point"], {"on_branch": 15, "off_branch": off})
                self.assertEqual(check["corners"][-1]["flagged"], off)
                self.assertIn("off_branch at 125 C (legs_equal)", record_md)

    def test_a_blocked_batch_fails_the_check_as_well_as_the_record(self):
        blocker = "supply 2.97 V: remote model library sha256 differs from the pinned one"
        result = self.run_main(blockers=[blocker])
        self.assert_failed_everywhere(result)
        _, record, check, _, check_md = result
        self.assertEqual((record["overall_blockers"], check["record_blockers"]), ([blocker], [blocker]))
        self.assertEqual({c["grade"] for c in check["corners"]}, {"pass"})
        self.assertIn(f"Batch record blocker: {blocker}", check_md)

    def test_a_dead_output_at_room_temperature_is_still_reported(self):
        result = self.run_main(lambda v: v.update(vref_s6=0.0, vref_s7=0.0))
        self.assert_failed_everywhere(result)
        graded = result[2]["corners"][-1]
        self.assertIsNone(graded["tc_ppm"])
        self.assertEqual(graded["vref_27"], 0.0)
        self.assertIn("box TC unavailable (VREF at 27 °C is not positive)", graded["reasons"])

    def test_a_sweep_with_no_readings_is_still_reported(self):
        result = self.run_main(lambda v: v.clear())
        self.assert_failed_everywhere(result)
        graded = result[2]["corners"][-1]
        self.assertEqual((graded["grade"], graded["tc_ppm"], graded["vref_min"]), ("no_claim", None, None))
        self.assertEqual([f["verdict"] for f in graded["flagged"]], ["missing"] * 16)

    def test_a_check_without_one_regulated_sample_has_no_ranges(self):
        with tempfile.TemporaryDirectory() as tmp:
            record = Path(tmp) / "r.json"
            record.write_text(json.dumps({"overall_pass": False, "corners": [corner([], passed=False)]}))
            screen.write_check(record, "large-pair", "key-corners")
            written = strict_json(record.with_name("r-check.json").read_text())
            self.assertEqual(set(written["regulated_ranges"].values()), {None})
            self.assertEqual(len(written["corners"][0]["flagged"]), 16)
            self.assertIn("Unavailable: no sample", record.with_name("r-check.md").read_text())


class RequestTests(unittest.TestCase):
    def test_bare_variants_have_no_startup_run(self):
        """That bench draws its own injector, so a bare request would measure
        the injected core and earn its grade."""
        for variant in ("large-pair-bare", "stock-k"):
            for extra in ([], ["--dry-run"]):
                with self.subTest(variant=variant, extra=extra), patch.object(
                    screen.batch_sim, "execute"
                ) as execute, patch.object(screen.rc, "requests") as requests:
                    with self.assertRaisesRegex(ValueError, "no startup-stability run"):
                        screen.main([variant, "--bench", "startup-stability", *extra])
                    execute.assert_not_called()
                    requests.assert_not_called()

    def test_key_corner_request_carries_the_five_sweeps_and_the_branch_guards(self):
        exp, matrix, reason = screen.experiment("key-corners", "large-pair")
        self.assertEqual([(c.process, c.supply_v) for c in matrix], list(screen.KEY_SWEEPS))
        self.assertEqual({c.temp_c for c in matrix}, {27})
        self.assertTrue(reason)
        body = screen.variant_body("key-corners", "large-pair")
        with tempfile.TemporaryDirectory() as tmp:
            groups = screen.rc.requests(exp, matrix, body, Path(tmp))
            self.assertEqual(sorted(len(g.corners) for g in groups), [2, 3])
            for group in groups:
                self.assertEqual(group.request["batch"]["capacity_wait_s"], 600)
                step = group.request["analysis_steps"][0]
                self.assertEqual(step["analysis"], {"kind": "dc", "args": "temp -40 125 11"})
                by_name = {m["name"]: m for m in step["measurements"]}
                self.assertEqual(by_name["loop_gap_max"]["limits"], {"max": 0.005})
                self.assertEqual(by_name["drive_max"]["limits"], {"max": 1.8})
                self.assertEqual(by_name["headroom_min"]["limits"], {"min": 0.5})
                self.assertEqual(by_name["core_s15"]["expr"], "v(xbg.vcore)[15]")
                self.assertLess(by_name["tc_ppm"]["limits"]["max"], 50)
                self.assertLess(by_name["iq_peak_ua"]["limits"]["max"], 50)

    def test_stock_variants_read_the_pin_as_the_core_output(self):
        exp, _, _ = screen.experiment("key-corners", "stock-k")
        exprs = {m.name: m.expr for m in exp.measurements}
        self.assertEqual(exprs["core_s0"], "v(vref)[0]")
        self.assertEqual(exprs["headroom_min"], "minimum(v(vdd)-v(vref))")

    def test_survivor_benches_keep_their_binding_corners(self):
        _, tc, reason = screen.experiment("output-voltage-tc", "large-pair")
        self.assertEqual((len(tc), reason), (45, ""))
        _, psrr, _ = screen.experiment("psrr-dc", "large-pair")
        self.assertEqual([c.id for c in psrr], ["sf_-40c_2.97v"])
        exp, startup, _ = screen.experiment("startup-stability", "large-pair")
        self.assertEqual([c.id for c in startup], ["ss_125c_2.97v", "ff_125c_3.63v"])
        # The December snapshot has the VPREF probe, so the manifest's whole
        # list is graded, in its order, whatever run_candidates pins.
        manifest = [m.name for m in screen.cr.load_experiment(exp.dir).measurements]
        self.assertEqual([m.name for m in exp.measurements], manifest)
        self.assertIn("i_ref_clamp", manifest)


if __name__ == "__main__":
    unittest.main()
