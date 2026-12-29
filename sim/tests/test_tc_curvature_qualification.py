"""The mixed-r1 qualification must tell an alternative DC solution from a
measured failure, and must not claim a TC over an unresolved sample."""

import argparse
import json
import os
import sys
import unittest
from tempfile import TemporaryDirectory
from unittest.mock import patch
from pathlib import Path

SIM = Path(__file__).resolve().parents[1]
CANDIDATES = SIM / "tc-curvature-candidates"
sys.path.insert(0, str(CANDIDATES / "qualification"))
sys.path.insert(0, str(CANDIDATES))

import qualify_mixed_r1 as q
import run_qualification as replay
import resistor_check as resistor

FORWARD = CANDIDATES / "records" / "20261220-043645-9e1f89d7-mixed-r1-qualified-forward-output-voltage-tc.json"
INVALID = {
    "tt_-40c_2.97v": [0],
    "sf_125c_2.97v": [4],
    "ss_27c_2.97v": [12, 13, 14, 15],
    "ss_-40c_3.30v": [2],
}
ARCHIVED = {  # corner, index: (vref V, supply current uA) as the original screen recorded them
    ("tt_-40c_2.97v", 0): (-978.144, 3525.92),
    ("sf_125c_2.97v", 4): (-461.107, 3762.65),
    ("ss_27c_2.97v", 12): (4.130922, -3433.53),
    ("ss_27c_2.97v", 13): (4.115642, -3434.60),
    ("ss_27c_2.97v", 14): (4.100017, -3435.62),
    ("ss_27c_2.97v", 15): (4.084056, -3436.60),
    ("ss_-40c_3.30v", 2): (-46.893, 4256.69),
}


def latest(suffix):
    paths = sorted((CANDIDATES / "qualification" / "records").glob(f"*{suffix}.json"))
    if not paths:
        raise AssertionError(f"no qualification record matching *{suffix}")
    return json.loads(paths[-1].read_text())


def forward_sweeps():
    return q.load_replay(FORWARD)[0]


def valid_sample(supply_v=2.97, vref=1.208922, iq_ua=20.0638):
    """One on-branch sample in the probe (local) evidence format."""
    return {
        "vref": vref, "iq_ua": iq_ua, "va": 0.836636, "vb": 0.836729, "vbq": 0.787929,
        "leg_r1": 3.53188, "leg_r2a": 3.53277, "leg_r2b": 3.53188,
        "loop_gap": abs(0.836636 - 0.836729), "vbe_gap": 0.836636 - 0.787929,
    }


def alternative_sample(supply_v=2.97):
    """The structure of every archived alternative solution: a node far outside
    the rails, the loop open and the legs carrying different currents."""
    return {
        "vref": -978.144, "iq_ua": 3525.92, "va": -978.144, "vb": -1353.57, "vbq": 0.943285,
        "leg_r1": 3524.72, "leg_r2a": -0.0078, "leg_r2b": 3524.72,
        "loop_gap": 375.42, "vbe_gap": -979.087,
    }


class BranchCheckTests(unittest.TestCase):
    def test_archived_alternative_solutions_are_flagged(self):
        sweeps = forward_sweeps()
        flagged = 0
        for corner, indexes in INVALID.items():
            _, supply_v = q.sweep_of(corner)
            samples = sweeps[corner]
            for index in range(q.SAMPLES):
                sample = samples[index]
                if index in indexes:
                    self.assertFalse(q.on_branch(sample, supply_v), (corner, index))
                    self.assertIn("rails", q.branch_checks(sample, supply_v)["failed"])
                    self.assertAlmostEqual(sample["vref"], ARCHIVED[(corner, index)][0], places=5)
                    self.assertAlmostEqual(sample["iq_ua"], ARCHIVED[(corner, index)][1], places=2)
                else:
                    self.assertTrue(q.on_branch(sample, supply_v), (corner, index))
        for corner_id, samples in sweeps.items():
            _, supply_v = q.sweep_of(corner_id)
            flagged += sum(not q.on_branch(s, supply_v) for s in samples)
        # 7 unique probe targets, 21 invalid corner-samples across the matrix.
        self.assertEqual(flagged, 21)
        self.assertEqual(len(q.invalid_samples(sweeps)), 7)
        corners = json.loads(FORWARD.read_text())["corners"]
        self.assertEqual(len(corners), 45)
        self.assertEqual(
            sum(
                not q.on_branch(sample, q.sweep_of(c["corner_id"])[1])
                for c in corners
                for sample in q.record_samples(c)
            ),
            21,
        )

    def test_checks_pass_the_regulated_state_in_either_evidence_format(self):
        local = valid_sample()
        self.assertTrue(q.on_branch(local, 2.97))
        batch = {
            "vref": 1.208922, "iq_ua": 20.0638, "va": 0.836636, "vb": 0.836729, "vbq": 0.787929,
            "loop_gap": 9.33735e-05, "vbe_gap": 0.0487069,
            "head_r1": -0.00374243, "head_r2a": -0.127274, "head_r2b": -0.127243,
        }
        self.assertTrue(q.on_branch(batch, 2.97))
        for sample in (local, batch):
            drops = list(q.unit_drops(sample).values())
            self.assertLess((max(drops) - min(drops)) / max(drops), 5e-4)

    def test_thresholds_sit_between_the_regulated_state_and_the_alternative(self):
        sweeps = forward_sweeps()
        gaps, spreads, vbes, vbe_gaps = [], [], [], []
        for corner_id, samples in sweeps.items():
            _, supply_v = q.sweep_of(corner_id)
            for sample in samples:
                if q.on_branch(sample, supply_v):
                    gaps.append(sample["loop_gap"])
                    vbes += [sample["va"], sample["vbq"]]
                    vbe_gaps.append(sample["vbe_gap"])
        drops = q.unit_drops(valid_sample())
        spreads.append((max(drops.values()) - min(drops.values())) / max(drops.values()))
        self.assertLess(max(gaps) * 20, q.LOOP_GAP_MAX_V)
        self.assertLess(max(spreads) * 50, q.LEG_MATCH)
        self.assertLess(q.VBE_MIN_V, min(vbes))
        self.assertGreater(q.VBE_MAX_V, max(vbes))
        self.assertGreater(q.VBE_GAP_MAX_V, max(vbe_gaps))
        for limit in q.LIMITS.values():
            for threshold in (q.LOOP_GAP_MAX_V, q.LEG_MATCH, q.VBE_GAP_MAX_V):
                self.assertNotEqual(limit, threshold)

    def test_each_failed_check_names_a_circuit_property(self):
        failed = q.branch_checks(alternative_sample(), 2.97)
        self.assertEqual(set(failed["failed"]), {"rails", "loop_balanced", "legs_equal", "pnp_forward"})
        negative_supply = dict(valid_sample(), iq_ua=-3433.53)
        self.assertEqual(q.branch_checks(negative_supply, 2.97)["failed"], ["supply_delivers"])


class ResolutionTests(unittest.TestCase):
    def resolved(self, statuses, **overrides):
        samples = []
        for index, status in enumerate(statuses):
            vref = 1.208922 - 0.0004 * index
            samples.append(dict(
                status=status, source="test", index=index, temperature_c=q.GRID[index],
                sample=dict(valid_sample(vref=vref), **overrides),
            ))
        return samples

    def test_status_prefers_pinned_evidence_and_keeps_open_samples_visible(self):
        forward = [valid_sample() for _ in q.GRID]
        forward[4] = alternative_sample()
        probes = {4: [
            {"recipe": "relaxed_from_below", "tolerance": "relaxed", "on_branch": True, "sample": valid_sample()},
            {"recipe": "op_nodeset", "tolerance": "pinned", "on_branch": False, "sample": alternative_sample()},
        ]}
        rows = q.resolve(forward, None, probes, 2.97)
        self.assertEqual(rows[4]["status"], "relaxed_only")
        self.assertEqual(rows[4]["source"], "relaxed_from_below")
        probes[4].append({"recipe": "cont_from_above", "tolerance": "pinned", "on_branch": True, "sample": valid_sample()})
        rows = q.resolve(forward, None, probes, 2.97)
        self.assertEqual((rows[4]["status"], rows[4]["source"]), ("recovered", "cont_from_above"))
        rows = q.resolve(forward, None, {}, 2.97)
        self.assertEqual(rows[4]["status"], "unresolved")
        self.assertEqual(rows[4]["forward_sample"]["vref"], -978.144)

    def test_reverse_sweep_recovers_a_sample(self):
        forward = [valid_sample() for _ in q.GRID]
        forward[0] = alternative_sample()
        reverse = [valid_sample() for _ in q.GRID]
        rows = q.resolve(forward, reverse, {}, 2.97)
        self.assertEqual((rows[0]["status"], rows[0]["source"]), ("recovered", "reverse"))

    def test_tc_is_claimed_only_over_sixteen_resolved_samples(self):
        clean = q.corner_verdict(self.resolved(["valid"] * 16), False)
        self.assertTrue(clean["tc_claim"])
        self.assertEqual(clean["grade"], "pass")
        for open_status in ("relaxed_only", "unresolved"):
            statuses = ["valid"] * 15 + [open_status]
            verdict = q.corner_verdict(self.resolved(statuses), False)
            self.assertFalse(verdict["tc_claim"])
            self.assertEqual(verdict["grade"], "unresolved")
            self.assertNotIn("quantities", verdict)
            self.assertEqual(verdict["unresolved_samples"], [{"temperature_c": 125, "status": open_status}])

    def test_valid_branch_outside_the_limits_is_a_measured_failure(self):
        hot = self.resolved(["valid"] * 16, vref=1.30)
        self.assertEqual(q.corner_verdict(hot, False)["grade"], "measured_fail")
        thirsty = self.resolved(["valid"] * 16, iq_ua=60.0)
        self.assertEqual(q.corner_verdict(thirsty, False)["grade"], "measured_fail")
        vrefs = [1.20 + 0.01 * (i % 2) for i in range(16)]
        curved = [dict(s, sample=dict(valid_sample(vref=vrefs[i]))) for i, s in enumerate(self.resolved(["valid"] * 16))]
        self.assertEqual(q.corner_verdict(curved, False)["grade"], "measured_fail")

    def test_screen_reproduces_the_bench_definitions(self):
        vrefs = [1.20 + 1e-5 * i for i in range(16)]
        quantities = q.screen(vrefs, [20.0] * 16)
        self.assertAlmostEqual(quantities["tc_ppm"], 1e-5 * 15 / (quantities["vref_27"] * 165) * 1e6)
        self.assertAlmostEqual(quantities["vref_27"], 1.20 + 1e-5 * 6.0909090909)
        self.assertEqual(quantities["iq_peak_ua"], 20.0)

    def test_reverse_record_is_reindexed_onto_the_temperature_grid(self):
        corner = {"measurements": [{"name": f"vref_s{i}", "value": float(q.SAMPLES - 1 - i)} for i in range(16)]}
        rows = q.record_samples(corner, "reverse")
        self.assertEqual([r["vref"] for r in rows], [float(i) for i in range(16)])
        corner["measurements"] = [{"name": f"vref_s{i}", "value": float(i)} for i in range(16)]
        self.assertEqual([r["vref"] for r in q.record_samples(corner)], [float(i) for i in range(16)])


class QualificationRegressionTests(unittest.TestCase):
    def test_check_keeps_each_outer_corner_and_refuses_same_second_overwrite(self):
        record = json.loads(FORWARD.read_text())
        # The first outer corner has lost its measurements. The same process
        # and supply at the other two outer temperatures are still complete.
        next(c for c in record["corners"] if c["corner_id"] == "ff_-40c_2.97v")["measurements"] = []
        record["corners"] = [c for c in record["corners"] if c["corner_id"] != "ff_27c_3.30v"]
        changed = next(c for c in record["corners"] if c["corner_id"] == "ff_-40c_3.63v")
        next(m for m in changed["measurements"] if m["name"] == "vref_s0")["value"] = 1.30
        directory = Path(self.enterContext(TemporaryDirectory()))
        forward = directory / "forward.json"
        forward.write_text(json.dumps(record))
        output = directory / "records"
        stamp = q.sim_common.new_record_id()
        args = argparse.Namespace(forward=forward, reverse=None, probes=None)
        with patch.object(q, "RECORDS", output), patch.object(q.sim_common, "new_record_id", return_value=stamp):
            self.assertEqual(q.cmd_check(args), 0)
            first = {p.name: p.read_bytes() for p in output.iterdir()}
            # A second invocation with the complete input must refuse to
            # replace the first pair, including under a fixed timestamp.
            args.forward = FORWARD
            with self.assertRaises(FileExistsError):
                q.cmd_check(args)
            self.assertEqual({p.name: p.read_bytes() for p in output.iterdir()}, first)
        result = json.loads(next(output.glob("*.json")).read_text())
        rows = {row["corner_id"]: row for row in result["sweeps"]}
        self.assertEqual(len(rows), 45)
        for corner_id in ("ff_-40c_2.97v", "ff_27c_3.30v"):
            self.assertEqual(rows[corner_id]["verdict"]["grade"], "unresolved")
            self.assertFalse(rows[corner_id]["verdict"]["tc_claim"])
        self.assertEqual(rows["ff_27c_2.97v"]["verdict"]["grade"], "pass")
        self.assertEqual(rows["ff_-40c_3.63v"]["verdict"]["grade"], "measured_fail")
        self.assertEqual(rows["ff_-40c_3.63v"]["samples"][0]["sample"]["vref"], 1.30)
        self.assertEqual(rows["ff_27c_3.63v"]["verdict"]["grade"], "pass")
        self.assertEqual(result["summary"]["missing_forward_corners"], ["ff_27c_3.30v"])

    def test_local_grid_with_off_branch_or_missing_temperature_has_no_tc(self):
        # Both the stock control and card sensitivity use this classifier.
        columns = {
            vector: [value] * q.SAMPLES for vector, value in zip(
                q.WR_VECTORS, [1.2, -20e-6, 0.8, 0.8001, 0.75, -3e-6, -3e-6, -3e-6]
            )
        }
        clean = q.local_grid_samples(q.GRID, columns, 3.30, "test")
        self.assertTrue(q.corner_verdict(clean, None)["tc_claim"])
        columns["v(xbg.vb)"][0] = 0.85
        off_branch = q.local_grid_samples(q.GRID, columns, 3.30, "test")
        self.assertEqual(off_branch[0]["status"], "unresolved")
        verdict = q.corner_verdict(off_branch, None)
        self.assertFalse(verdict["tc_claim"])
        self.assertNotIn("quantities", verdict)
        columns["v(xbg.vb)"][0] = 0.8001
        for scale in (q.GRID[:-1], q.GRID[:-1] + [126], q.GRID[:-1] + [114]):
            with self.subTest(scale=scale):
                rows = q.local_grid_samples(scale, columns, 3.30, "test")
                self.assertFalse(q.corner_verdict(rows, None)["tc_claim"])

    def test_control_rejects_unknown_or_mismatched_pdk_before_simulation(self):
        directory = Path(self.enterContext(TemporaryDirectory()))
        pin = q.cr.load_pin()
        pdk_dir = directory / pin["variant"]
        lib = pdk_dir / pin["ngspice_lib"]
        lib.parent.mkdir(parents=True)
        lib.touch()
        with (
            patch.dict(os.environ, {"PDK_ROOT": str(directory), "PDK": pin["variant"]}),
            patch.object(q, "DECKS", directory / "probes"),
            patch.object(q, "RECORDS", directory / "records"),
            patch.object(q, "run_probe") as simulate,
        ):
            for revision in ("unknown", "a" * 40):
                with self.subTest(revision=revision):
                    if revision != "unknown":
                        (pdk_dir / "SOURCES").write_text(f"open_pdks {revision}\n")
                    with self.assertRaisesRegex(q.cr.HarnessError, f"open_pdks {revision}, but"):
                        q.main(["control"])
                    simulate.assert_not_called()
                    self.assertFalse(q.DECKS.exists())
                    self.assertFalse(q.RECORDS.exists())

    def test_control_and_sensitivity_commands_withhold_off_branch_tc(self):
        directory = Path(self.enterContext(TemporaryDirectory()))
        pin = {"variant": "sky130A", "open_pdks_commit": "test-pin"}
        pdk = argparse.Namespace(installed_commit="test-pin", matches_pin=True, lib_file="test.lib")
        columns = {
            vector: [value] * q.SAMPLES for vector, value in zip(
                q.WR_VECTORS, [1.2, -20e-6, 0.8, 0.8001, 0.75, -3e-6, -3e-6, -3e-6]
            )
        }
        columns["v(xbg.vb)"][0] = 0.85
        with (
            patch.object(q, "pdk_and_tools", return_value=(pin, pdk, {})),
            patch.object(q, "DECKS", directory / "probes"),
            patch.object(q, "RECORDS", directory / "records"),
            patch.object(q, "run_probe", return_value=(0, "")),
            patch.object(q, "parse_wrdata", return_value=(q.GRID, columns)),
        ):
            self.assertEqual(q.cmd_control(None), 0)
            self.assertEqual(resistor.main(["--processes", "tt"]), 0)
        control = json.loads(next((directory / "records").glob("*qualification-control.json")).read_text())
        sensitivity = json.loads(next((directory / "records").glob("*xhigh-resistor-tc.json")).read_text())["sensitivity"]
        for result in (control, sensitivity):
            self.assertEqual(result["off_branch_samples_c"], [-40])
            self.assertFalse(result["verdict"]["tc_claim"])
            self.assertEqual(result["verdict"]["grade"], "unresolved")
        self.assertNotIn("screen", sensitivity)


class RecipeTests(unittest.TestCase):
    def analysis_lines(self, control):
        return [line for line in control if line.split()[0] in ("op", "dc")]

    def test_every_recipe_is_one_analysis_from_the_nodeset(self):
        for temp_c, valid_supply in ((-40, 3.30), (4, 3.30), (-18, 3.63), (92, 3.30), (125, 3.63), (27, 3.30)):
            for name, kind, control, target in q.recipes(temp_c, 2.97, valid_supply):
                with self.subTest(temp_c=temp_c, recipe=name):
                    self.assertEqual(len(self.analysis_lines(control)), 1)
                    self.assertEqual(kind in ("pinned", "relaxed"), True)
                    if name == "op_nodeset":
                        self.assertIsNone(target)
                        self.assertEqual(control, [f"set temp = {temp_c:g}", "op"])
                    else:
                        self.assertIsNotNone(target)
                        self.assertNotIn("alter", " ".join(control))

    def test_edge_samples_have_no_grid_neighbour_on_the_outer_side(self):
        names = {r[0] for r in q.recipes(-40, 2.97, 3.30)}
        self.assertNotIn("cont_from_below", names)
        self.assertIn("fine_from_colder", names)
        self.assertIn("relaxed_from_above", names)
        names = {r[0] for r in q.recipes(125, 2.97, None)}
        self.assertNotIn("cont_from_above", names)
        self.assertNotIn("supply_from_valid", names)

    def test_relaxed_recipes_change_only_the_tolerances(self):
        for name, kind, control, _ in q.recipes(4, 2.97, 3.30):
            if kind == "relaxed":
                self.assertEqual(control[:3], ["set reltol=0.001", "set abstol=1e-12", "set vntol=1e-06"])
        self.assertEqual(q.tolerance_lines("pinned"), ["set reltol=1e-06", "set abstol=1e-15", "set vntol=1e-09"])

    def test_wrdata_round_trip_keeps_signs_and_units(self):
        text = " temp-sweep v(vref) v1#branch v(xbg.va) v(xbg.vb) v(xbg.vbq) " + " ".join(q.LEGS.values()) + "\n"
        text += " -40 1.2 -2e-5 0.8 0.9 0.7 -3e-06 -3.1e-06 -3.2e-06\n"
        path = Path(self.enterContext(__import__("tempfile").TemporaryDirectory())) / "wr.txt"
        path.write_text(text)
        scale, columns = q.parse_wrdata(path)
        row = q.wr_row(columns, 0)
        self.assertEqual(scale, [-40.0])
        self.assertEqual(row["iq_ua"], 20.0)
        self.assertAlmostEqual(row["loop_gap"], 0.1)
        self.assertAlmostEqual(row["vbe_gap"], 0.1)
        self.assertEqual(row["leg_r1"], 3.0)
        self.assertEqual(q.wr_row(columns, 3), {})


class EvidenceTests(unittest.TestCase):
    def test_committed_check_record_matches_the_original_screen(self):
        record = latest("qualification-check")
        original = json.loads(q.BASELINE.read_text())
        harness = {}
        for corner in original["corners"]:
            harness[corner["corner_id"]] = {m["name"]: m["value"] for m in corner["measurements"]}
        self.assertEqual(record["summary"]["sweeps"], 45)
        self.assertEqual(record["summary"]["sweeps_with_unresolved_samples"], 12)
        self.assertEqual(record["summary"]["missing_forward_corners"], [])
        self.assertEqual(record["summary"]["outer_corners_with_open_samples"], 12)
        for row in record["sweeps"]:
            key = row["corner_id"]
            quantities = row["verdict"].get("quantities")
            if quantities:
                self.assertEqual(row["verdict"]["original_pass"], True)
                self.assertEqual(row["verdict"]["grade"], "pass")
                # klt reports each sample to 7 significant digits (about 1 uV), so a
                # TC rebuilt from them meets the bench's full-precision tc_ppm to
                # 0.01 ppm/degC, the others to their own resolution.
                self.assertAlmostEqual(quantities["tc_ppm"], harness[key]["tc_ppm"], delta=0.01)
                for name in ("vref_27", "vref_min", "vref_max"):
                    self.assertAlmostEqual(quantities[name], harness[key][name], delta=1e-6)
                self.assertAlmostEqual(quantities["iq_peak_ua"], harness[key]["iq_peak_ua"], delta=1e-3)
            else:
                self.assertEqual(row["verdict"]["original_pass"], False)
                self.assertEqual(row["verdict"]["grade"], "unresolved")
        open_samples = {
            (row["process"], row["supply_v"], s["temperature_c"]): s["status"]
            for row in record["sweeps"] for s in row["samples"] if s["status"] not in q.RESOLVED_STATUSES
        }
        self.assertEqual(open_samples, {
            ("sf", 2.97, 4): "relaxed_only",
            ("ss", 2.97, 92): "unresolved",
            ("ss", 3.30, -18): "relaxed_only",
            ("tt", 2.97, -40): "unresolved",
        })

    def test_probes_record_accounts_for_every_invalid_sample(self):
        probes = latest("qualification-probes")
        expected = sorted(f"{p}_{s:.2f}v_{t:g}c" for p, s, t in q.invalid_samples(forward_sweeps()))
        self.assertEqual(sorted(probes["results"]), expected)
        self.assertTrue(probes["pdk"]["matches_pin"])
        for key, block in probes["results"].items():
            recipes = [a["recipe"] for a in block["attempts"]]
            self.assertIn("reverse_sweep", recipes)
            self.assertIn("op_nodeset", recipes)
            for attempt in block["attempts"]:
                if attempt["row_at_target"]:
                    self.assertEqual(attempt["on_branch"], all(attempt["checks"].values()))
                else:
                    self.assertFalse(attempt["on_branch"])
                    self.assertIn("no row", attempt["failed_checks"])

    def test_probe_diagnostics_match_each_independent_log(self):
        record = latest("qualification-probes")
        directory = q.DECKS / record["record_id"]
        for block in record["results"].values():
            for attempt in block["attempts"]:
                log = (directory / attempt["log"]).read_text()
                self.assertEqual(attempt["ngspice"], q.block_status(log.splitlines()))
                self.assertEqual(attempt["ngspice_exit"], 0)
        attempts = {a["recipe"]: a for a in record["results"]["ss_2.97v_92c"]["attempts"]}
        expected = {"reverse_sweep": 22, "supply_through_target": 46, "relaxed_from_above": 2}
        self.assertEqual({name: attempts[name]["ngspice"]["gmin_stepping_notes"] for name in expected}, expected)

    def test_control_is_a_valid_branch_that_fails_the_limits(self):
        control = latest("qualification-control")
        self.assertEqual(control["off_branch_samples_c"], [])
        self.assertEqual(control["rows_returned"], 16)
        self.assertEqual(control["verdict"]["grade"], "measured_fail")
        self.assertFalse(control["verdict"]["limits"]["tc_ppm"])
        self.assertGreater(control["verdict"]["quantities"]["tc_ppm"], q.LIMITS["tc_ppm_max"])

    def test_resistor_record_separates_card_from_simulator(self):
        record = latest("xhigh-resistor-tc")
        self.assertTrue(record["pdk"]["matches_pin"])
        for process, entry in record["measured"].items():
            self.assertEqual(entry["rows"], 16)
            for bias in ("3.5ua", "4.5ua", "5.5ua", "10ua"):
                self.assertLess(abs(entry[f"xh_l3p77_{bias}"]["tc_cold_hot_ppm"]), 50)
                self.assertLess(abs(entry[f"xh_l3p77_{bias}"]["r27_ohm"] - entry["xh_l3p77_3.5ua"]["r27_ohm"]), 1.0)
            self.assertLess(entry["card_l3p77_5ua"]["tc_cold_hot_ppm"], -2000)
            self.assertLess(entry["novoltco_l3p77_5ua"]["tc_cold_hot_ppm"], -2000)
            self.assertGreater(entry["high_po_l5_5ua"]["tc_cold_hot_ppm"], 300)
            flat = entry["mechanism_voltco"]
            self.assertAlmostEqual(flat["r_cold_ohm"], 1000.0)
            self.assertAlmostEqual(flat["r_hot_ohm"], 1000.0)
            self.assertGreater(entry["mechanism_literal"]["r_cold_ohm"], entry["mechanism_literal"]["r_hot_ohm"])
        sensitivity = record["sensitivity"]
        self.assertEqual(sensitivity["on_branch_samples"], 16)
        self.assertGreater(sensitivity["screen"]["tc_ppm"], 10 * record["candidate_tc_ppm_tt_3.30v"])


class BatchRequestTests(unittest.TestCase):
    def test_replay_carries_the_pinned_sweep_and_per_sample_evidence(self):
        exp, matrix = replay.experiment("forward")
        self.assertEqual(exp.raw["deck"]["analyses"][0], "dc temp -40 125 11")
        self.assertEqual(len(matrix), 45)
        names = [m.name for m in exp.measurements]
        for index in range(16):
            for prefix in ("vref", "iq", "loop_gap", "vbe_gap", "va", "vb", "vbq", "head_r1", "head_r2a", "head_r2b"):
                self.assertIn(f"{prefix}_s{index}", names)
        self.assertIn("loop_gap_max", names)
        reverse, _ = replay.experiment("reverse")
        self.assertEqual(reverse.raw["deck"]["analyses"][0], "dc temp 125 -40 -11")

    def test_batch_request_binds_current_to_both_sweep_endpoints(self):
        body = replay.cr.netlist_body(replay.SNAPSHOT)
        directory = Path(self.enterContext(TemporaryDirectory()))
        for direction, cold_row, hot_row in (("forward", 0, 15), ("reverse", 15, 0)):
            with self.subTest(direction=direction):
                exp, matrix = replay.experiment(direction)
                (group,) = replay.rc.requests(exp, matrix[:1], body, directory / direction)
                measures = group.request["analysis_steps"][0]["measurements"]
                expressions = {m["name"]: m["expr"] for m in measures if "expr" in m}
                self.assertEqual(expressions["iq_cold_ua"], f"-i(v1)[{cold_row}]*1e6")
                self.assertEqual(expressions["iq_hot_ua"], f"-i(v1)[{hot_row}]*1e6")

    def test_request_expressions_avoid_three_part_branch_vectors(self):
        exp, _ = replay.experiment("forward")
        for m in exp.measurements:
            self.assertNotRegex(m.expr, r"#[bB]ranch")
            self.assertNotRegex(m.expr, r"\be\.xbg\.")
        self.assertEqual(replay.HEAD_MULT, {"r1": 2, "r2a": 68, "r2b": 68})

    def test_failing_only_subset_is_the_original_failing_sweeps(self):
        self.assertEqual(replay.failing_sweeps(), {("ss", 2.97), ("ss", 3.3), ("sf", 2.97), ("tt", 2.97)})
        self.assertIn("same deck at every outer temperature", replay.SUBSET_REASON)


if __name__ == "__main__":
    unittest.main()
