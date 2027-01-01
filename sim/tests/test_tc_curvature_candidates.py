"""The TC screen must measure a real circuit edit on each requested bench."""

import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "tc-curvature-candidates"))
import run_candidates as screen


class CandidateTests(unittest.TestCase):
    def test_each_snapshot_receives_the_same_electrical_edit(self):
        for bench in screen.SNAPSHOTS:
            base = screen.cr.netlist_body(screen.snapshot(bench))
            for variant in screen.VARIANTS:
                with self.subTest(bench=bench, variant=variant):
                    lines = screen.variant_body(base, variant)
                    self.assertNotEqual(lines, base)
                    self.assertIn(
                        "XQ1 VSS VSS VA "
                        + screen.SMALL
                        + " m='n_pnp_ctat' mult='n_pnp_ctat'",
                        lines,
                    )
                    if variant == "unit-pair":
                        self.assertIn(
                            "XQ2 VSS VSS VBQ " + screen.SMALL + " m=80 mult=80", lines
                        )
                    elif variant == "mixed-r1":
                        self.assertIn(".param n_r1=3", lines)
                        self.assertTrue(
                            any(line.startswith("XTC_R1 MIX VB VSS ") for line in lines)
                        )
                    elif variant == "hot-pnp":
                        self.assertIn(
                            "XTC_Q VSS VA TC_E " + screen.SMALL + " m=1 mult=1", lines
                        )
                    else:
                        self.assert_renull_divider(lines)

    def assert_renull_divider(self, lines):
        """Whole R2 unit counts, one divider unit geometry, and the graded pin
        on the tap with nothing else on it."""
        params = {
            name: float(value)
            for name, value in (
                line.split()[1].split("=") for line in lines if line.startswith(".param ")
            )
            if value.replace(".", "").isdigit()
        }
        fine = params["n_r2_fine"]
        coarse = params["n_r2"] - params["r_lseg_trim"] * fine / params["r_lseg"]
        self.assertAlmostEqual(coarse, screen.RENULL_R2_UNITS["coarse"], places=9)
        self.assertEqual(fine, screen.RENULL_R2_UNITS["fine"])
        head = screen.OPERATING_POINT["renull-divider"]["head"]
        self.assertAlmostEqual(coarse + fine - 1, head["r2a"], places=9)
        self.assertEqual(head, {"r1": params["n_r1"] - 1, "r2a": 76, "r2b": 76})

        units = [line.split() for line in lines if line.startswith("XTC_D")]
        self.assertEqual(len({tuple(unit[3:]) for unit in units}), 1)
        self.assertEqual(units[0][3:6], ["VSS", "sky130_fd_pr__res_high_po", "W=1.0"])
        top = [unit for unit in units if unit[0].startswith("XTC_DT_")]
        bottom = [unit for unit in units if unit[0].startswith("XTC_DB_")]
        self.assertEqual((len(top), len(bottom)), screen.DIVIDER_UNITS)
        for chain, first, last in ((top, "VCORE", "VOUT"), (bottom, "VOUT", "VSS")):
            self.assertEqual((chain[0][1], chain[-1][2]), (first, last))
            for unit, following in zip(chain, chain[1:]):
                self.assertEqual(unit[2], following[1])
        core = lines[
            lines.index(".subckt bandgap_core VOUT GDRV VDD VSS") + 1 : lines.index(
                next(line for line in lines if line.startswith(".subckt error_amp "))
            )
        ]
        on_pin = [line.split()[0] for line in core if " VOUT " in line]
        self.assertEqual(on_pin, ["XTC_DT_13", "XTC_DB_0"])
        on_core = [line.split()[0] for line in core if " VCORE " in line]
        self.assertEqual(on_core, ["XMPOUT", "XR2A", "XR2B", "XTC_DT_0"])
        self.assertIn(".nodeset v(VCORE)=1.268", core)

    def test_earlier_variants_still_produce_their_committed_netlists(self):
        base = screen.cr.netlist_body(screen.snapshot("output-voltage-tc"))
        for variant in ("unit-pair", "mixed-r1", "hot-pnp"):
            with self.subTest(variant=variant):
                committed = (
                    SIM
                    / "tc-curvature-candidates/netlist-snapshots"
                    / f"20261219-223436-efe6d058-{variant}-output-voltage-tc.spice"
                )
                self.assertEqual(
                    "\n".join(screen.variant_body(base, variant)) + "\n.end\n",
                    committed.read_text(),
                )

    def test_key_corner_screen_is_five_corners_in_two_requests_with_the_stop_rule(self):
        exp, matrix = screen.experiment("output-voltage-tc", key_corners=True)
        self.assertEqual(
            [c.id for c in matrix],
            ["tt_27c_3.30v", "sf_27c_3.30v", "fs_27c_3.30v", "ff_27c_2.97v", "fs_27c_2.97v"],
        )
        body = screen.variant_body(
            screen.cr.netlist_body(screen.snapshot(exp.slug)), "renull-divider"
        )
        with tempfile.TemporaryDirectory() as tmp:
            groups = screen.requests(exp, matrix, body, Path(tmp))
            self.assertEqual([(g.supply_v, len(g.corners)) for g in groups], [(3.3, 3), (2.97, 2)])
            for group in groups:
                self.assertEqual(group.request["batch"]["capacity_wait_s"], 600)
        passing = {"tc_ppm": 44.9, "tc_stop_ppm": 44.9}
        stopped = {"tc_ppm": 45.0, "tc_stop_ppm": 45.0}
        grade = lambda values: {
            c["name"]: c["pass"] for c in screen.cr.evaluate_measurements(exp, values)[0]
        }
        self.assertTrue(grade(passing)["tc_stop_ppm"])
        self.assertEqual(
            (grade(stopped)["tc_ppm"], grade(stopped)["tc_stop_ppm"]), (True, False)
        )
        self.assertIn("Stop rule", screen.KEY_REASON)
        full, _ = screen.experiment("output-voltage-tc")
        self.assertNotIn("tc_stop_ppm", [m.name for m in full.measurements])
        with self.assertRaises(ValueError):
            screen.experiment("psrr-dc", key_corners=True)

    def test_reverse_sweep_walks_the_same_grid_and_keeps_the_endpoint_currents(self):
        for direction, sweep, cold, hot in (
            ("forward", "dc temp -40 125 11", 0, 15),
            ("reverse", "dc temp 125 -40 -11", 15, 0),
        ):
            with self.subTest(direction=direction):
                exp, _ = screen.experiment("output-voltage-tc", direction)
                self.assertEqual(exp.raw["deck"]["analyses"][0], sweep)
                exprs = {m.name: m.expr for m in exp.measurements}
                self.assertEqual(exprs["iq_cold_ua"], f"-i(v1)[{cold}]*1e6")
                self.assertEqual(exprs["iq_hot_ua"], f"-i(v1)[{hot}]*1e6")

    def test_operating_point_check_names_each_non_physical_sample(self):
        check = screen.OPERATING_POINT["renull-divider"]
        names = {m.name for m in screen.branch_measurements(check["nodes"])}
        self.assertTrue({"vcore_s0", "vcore_s15", "head_r2b_s15", "loop_gap_max"} <= names)
        regulated = {
            "vref": 1.2003, "iq": 33.2, "loop_gap": 1.9e-4, "vbe_gap": 0.062,
            "va": 0.68, "vb": 0.68, "vbq": 0.618, "vcore": 1.2686,
            "head_r1": -6 * 2.1e-3, "head_r2a": -76 * 2.1e-3, "head_r2b": -76 * 2.1e-3,
        }

        def row(overrides):
            measurements = []
            for index in range(16):
                sample = regulated | overrides.get(index, {})
                measurements += [
                    {"name": f"{name}_s{index}", "value": value}
                    for name, value in sample.items()
                ]
            return {"supply_v": 2.97, "pass": True, "measurements": measurements}

        good = row({})
        railed_core = row({1: {"vcore": 3.5}})
        alternative = row({1: {"vref": 4.13, "iq": -3433.0, "loop_gap": 400.0}})
        for direction, temperature_c in (("forward", -29), ("reverse", 114)):
            with self.subTest(direction=direction):
                results = [dict(r, measurements=list(r["measurements"])) for r in (good, railed_core, alternative)]
                screen.add_operating_point(results, check, direction)
                counts = [r["measurements"][-1] for r in results]
                self.assertEqual([c["value"] for c in counts], [16, 15, 15])
                self.assertEqual([r["pass"] for r in results], [True, False, False])
                self.assertEqual(
                    results[1]["operating_point"]["off_branch"],
                    [{"temperature_c": temperature_c, "failed": ["rails"]}],
                )
                self.assertEqual(
                    results[2]["operating_point"]["off_branch"][0]["failed"],
                    ["rails", "supply_delivers", "loop_balanced"],
                )
                self.assertIn(f"non-physical sample at {temperature_c} C", counts[2]["reason"])
        # a leg that carries a different current is caught with this variant's counts
        uneven = row({0: {"head_r1": -6 * 2.3e-3}})
        screen.add_operating_point([uneven], check, "forward")
        self.assertEqual(uneven["operating_point"]["off_branch"][0]["failed"], ["legs_equal"])

    def test_batch_request_covers_full_grid_and_stops_at_strict_limits(self):
        exp, matrix = screen.experiment("output-voltage-tc")
        body = screen.variant_body(
            screen.cr.netlist_body(screen.snapshot(exp.slug)), "unit-pair"
        )
        with tempfile.TemporaryDirectory() as tmp:
            groups = screen.requests(exp, matrix, body, Path(tmp))
            self.assertEqual([len(g.corners) for g in groups], [15, 15, 15])
            self.assertEqual(len({c.id for g in groups for c in g.corners}), 45)
            for group in groups:
                self.assertEqual(group.request["batch"]["capacity_wait_s"], 600)
                step = group.request["analysis_steps"][0]
                names = {m["name"] for m in step["measurements"]}
                self.assertTrue(
                    {
                        "n_temp_points",
                        "iq_peak_ua",
                        "vref_min",
                        "vref_max",
                        "tc_ppm",
                        "vref_27",
                    }
                    <= names
                )
            with patch.object(
                screen.batch_sim.subprocess, "run", side_effect=OSError
            ) as run:
                screen.submit(groups[0])
                cmd = run.call_args.args[0]
                self.assertEqual(cmd[cmd.index("--wait-for-capacity") + 1], "600")
        checks, _ = screen.cr.evaluate_measurements(
            exp, {"iq_peak_ua": 50, "tc_ppm": 50}
        )
        self.assertFalse(any(c["pass"] for c in checks))

    def test_dry_run_record_id_is_the_shared_stamp_plus_variant_and_bench(self):
        """The stamp is minted by `sim_common.new_record_id()`, read through
        the module at call time (issue #752), and the screen appends its own
        `<variant>-<bench>` suffix to it."""
        stamp = (
            "20261129-012345-abc1234",
            {"sha": "abc1234", "branch": "b", "dirty": False},
            datetime(2026, 11, 29, 1, 23, 45, tzinfo=timezone.utc),
        )
        seen = []
        with patch.object(screen.sim_common, "new_record_id", lambda: stamp), patch.object(
            screen, "requests", lambda exp, matrix, body, work, **kwargs: seen.append(work) or []
        ):
            rc = screen.main(["unit-pair", "--bench", "output-voltage-tc", "--dry-run"])
        self.assertEqual(rc, 0)
        self.assertEqual(
            [work.name for work in seen], ["20261129-012345-abc1234-unit-pair-output-voltage-tc"]
        )
        seen.clear()
        with patch.object(screen.sim_common, "new_record_id", lambda: stamp), patch.object(
            screen, "requests", lambda exp, matrix, body, work, **kwargs: seen.append(work) or []
        ):
            screen.main(["renull-divider", "--key-corners", "--reverse", "--dry-run"])
        self.assertEqual(
            [work.name for work in seen],
            ["20261129-012345-abc1234-renull-divider-output-voltage-tc-key-corners-reverse"],
        )

    def test_capacity_wait_option_reaches_the_request_and_the_cli_flag(self):
        """A saturated fleet outlives the 600 s default (1 of 9 jobs admitted
        on 2026-12-19), so the wait is a knob: one value drives both the
        request's `batch.capacity_wait_s` and `--wait-for-capacity`."""
        exp, matrix = screen.experiment("output-voltage-tc")
        body = screen.variant_body(
            screen.cr.netlist_body(screen.snapshot(exp.slug)), "unit-pair"
        )
        with tempfile.TemporaryDirectory() as tmp:
            groups = screen.requests(exp, matrix, body, Path(tmp), wait_s=4800)
            for group in groups:
                self.assertEqual(group.request["batch"]["capacity_wait_s"], 4800)
            with patch.object(
                screen.batch_sim.subprocess, "run", side_effect=OSError
            ) as run:
                screen.submit_for(4800)(groups[0])
                cmd = run.call_args.args[0]
                self.assertEqual(cmd[cmd.index("--wait-for-capacity") + 1], "4800")

    def test_current_delta_uses_the_matching_temperature_and_baseline_corner(self):
        results = [
            {
                "corner_id": "tt_-40c_3.30v",
                "temperature_c": -40,
                "measurements": [
                    {"name": "iq_cold_ua", "value": 22.5},
                    {"name": "iq_peak_ua", "value": 33},
                ],
            },
            {
                "corner_id": "ss_125c_2.97v",
                "temperature_c": 125,
                "measurements": [{"name": "iq_hot_ua", "value": None}],
            },
        ]
        baseline = {"tt_-40c_3.30v": 20.5, "ss_125c_2.97v": 32}
        screen.add_current_delta(results, baseline)
        self.assertEqual(results[0]["measurements"][-1]["value"], 2)
        self.assertIsNone(results[1]["measurements"][-1]["value"])

    def test_regression_subsets_are_binding_corners_only(self):
        _, psrr = screen.experiment("psrr-dc")
        _, startup = screen.experiment("startup-stability")
        self.assertEqual([c.id for c in psrr], ["sf_-40c_2.97v"])
        self.assertEqual({c.id for c in startup}, {"ss_125c_2.97v", "ff_125c_3.63v"})

    def test_startup_regression_grades_only_probes_its_pinned_snapshot_has(self):
        """The pinned startup snapshot predates issue #908's XREF clamp, so the
        manifest's `i(vpref)` self-check has no probe there. Every other
        manifest measurement is kept, limits included."""
        exp, _ = screen.experiment("startup-stability")
        manifest = screen.cr.load_experiment(SIM / "startup-stability").measurements
        self.assertNotIn("VPREF ", screen.snapshot("startup-stability").read_text())
        self.assertEqual(
            [m.name for m in manifest if m not in exp.measurements], ["i_ref_clamp"]
        )
        self.assertEqual(exp.measurements, [m for m in manifest if m.name != "i_ref_clamp"])
        with tempfile.TemporaryDirectory() as tmp:
            clamped = Path(tmp) / "clamped.spice"
            clamped.write_text("VPREF GR GRCL 0\n")
            with patch.object(screen, "snapshot", lambda bench: clamped):
                kept, _ = screen.experiment("startup-stability")
        self.assertEqual(kept.measurements, manifest)


RECORDS = SIM / "tc-curvature-candidates" / "records"
KEY_FORWARD = "20270101-150248-38428088-renull-divider-output-voltage-tc-key-corners"
KEY_REVERSE = "20270101-150254-38428088-renull-divider-output-voltage-tc-key-corners-reverse"
FULL = "20270101-151754-bd32e103-renull-divider-output-voltage-tc"
PSRR = "20270101-153246-020035a2-renull-divider-psrr-dc"
STARTUP = "20270101-153250-020035a2-renull-divider-startup-stability"


def committed(record_id):
    return json.loads((RECORDS / f"{record_id}.json").read_text())


def values(corner):
    return {m["name"]: m["value"] for m in corner["measurements"]}


class RenullDividerEvidenceTests(unittest.TestCase):
    """The committed records say what the screen summary quotes from them."""

    def test_key_corner_record_is_a_passing_subset_and_the_stop_rule_did_not_fire(self):
        record = committed(KEY_FORWARD)
        self.assertTrue(record["matrix"]["is_subset"])
        self.assertIn("Stop rule", record["matrix"]["subset_reason"])
        self.assertEqual(
            record["matrix"]["point_ids"],
            ["tt_27c_3.30v", "sf_27c_3.30v", "fs_27c_3.30v", "ff_27c_2.97v", "fs_27c_2.97v"],
        )
        self.assertTrue(record["overall_pass"])
        self.assertEqual(record["overall_blockers"], [])
        for corner in record["corners"]:
            with self.subTest(corner=corner["corner_id"]):
                v = values(corner)
                self.assertLess(v["tc_stop_ppm"], screen.STOP_TC_PPM)
                self.assertEqual(v["tc_stop_ppm"], v["tc_ppm"])
                self.assertEqual(v["samples_on_branch"], 16)
                self.assertEqual(corner["operating_point"]["off_branch"], [])
                self.assertLess(v["iq_peak_ua"], 50)
                self.assertTrue(1.176 <= v["vref_min"] <= v["vref_27"] <= v["vref_max"] <= 1.224)
        tc = [values(c)["tc_ppm"] for c in record["corners"]]
        self.assertEqual((round(min(tc), 2), round(max(tc), 2)), (31.65, 37.89))

    def test_reverse_sweep_lands_on_the_forward_sweep_at_every_sample(self):
        forward, reverse = committed(KEY_FORWARD), committed(KEY_REVERSE)
        self.assertEqual((forward["direction"], reverse["direction"]), ("forward", "reverse"))
        self.assertTrue(reverse["overall_pass"])
        nodes = screen.OPERATING_POINT["renull-divider"]["nodes"]
        compared = []
        for up, down in zip(forward["corners"], reverse["corners"], strict=True):
            self.assertEqual(up["corner_id"], down["corner_id"])
            rising = screen.qualify.record_samples(up, "forward", nodes)
            falling = screen.qualify.record_samples(down, "reverse", nodes)
            for temperature_c, a, b in zip(screen.TEMP_GRID, rising, falling, strict=True):
                for name in ("vref", "vcore", "iq_ua", "va", "vb", "vbq"):
                    self.assertAlmostEqual(a[name], b[name], delta=1e-6 * abs(a[name]))
                if up["supply_v"] == 2.97 and temperature_c >= 114:
                    compared.append((up["process"], temperature_c))
        self.assertEqual(compared, [("ff", 114), ("ff", 125), ("fs", 114), ("fs", 125)])

    def test_full_matrix_record_passes_every_ratified_row_at_all_45_corners(self):
        record = committed(FULL)
        self.assertFalse(record["matrix"]["is_subset"])
        self.assertEqual(len({c["corner_id"] for c in record["corners"]}), 45)
        self.assertTrue(record["overall_pass"])
        self.assertEqual(record["overall_blockers"], [])
        rows = [values(c) for c in record["corners"]]
        for corner, v in zip(record["corners"], rows):
            with self.subTest(corner=corner["corner_id"]):
                self.assertTrue(corner["pass"])
                self.assertLess(v["tc_ppm"], 50)
                self.assertLess(v["iq_peak_ua"], 50)
                self.assertTrue(1.176 <= v["vref_min"] <= v["vref_27"] <= v["vref_max"] <= 1.224)
                self.assertEqual(v["samples_on_branch"], 16)
        span = lambda name: (min(v[name] for v in rows), max(v[name] for v in rows))
        self.assertEqual([round(x, 2) for x in span("tc_ppm")], [31.23, 37.94])
        self.assertEqual([round(x, 2) for x in span("iq_peak_ua")], [38.92, 39.71])
        self.assertEqual([round(x, 2) for x in span("iq_delta_ua")], [6.81, 7.32])
        self.assertEqual(
            (round(span("vref_min")[0], 4), round(span("vref_max")[1], 4)), (1.1939, 1.2024)
        )
        # one sweep per process and supply: the outer temperature does not enter it
        sweeps = {}
        for corner, v in zip(record["corners"], rows):
            trace = tuple(v[f"vref_s{i}"] for i in range(16))
            sweeps.setdefault((corner["process"], corner["supply_v"]), set()).add(trace)
        self.assertEqual((len(sweeps), {len(t) for t in sweeps.values()}), (15, {1}))

    def test_survivor_regressions_pass_at_the_binding_corners(self):
        psrr, startup = committed(PSRR), committed(STARTUP)
        for record in (psrr, startup):
            self.assertTrue(record["matrix"]["is_subset"])
            self.assertTrue(record["overall_pass"])
            self.assertEqual(record["overall_blockers"], [])
        self.assertEqual(psrr["matrix"]["point_ids"], ["sf_-40c_2.97v"])
        self.assertEqual(round(values(psrr["corners"][0])["psrr_band_min"], 2), 66.50)
        self.assertEqual(startup["matrix"]["point_ids"], ["ss_125c_2.97v", "ff_125c_3.63v"])
        slow, fast = (values(c) for c in startup["corners"])
        self.assertEqual((slow["ncross_su"], fast["ncross_su"]), (1.0, 1.0))
        self.assertEqual(round(slow["itrav_min"] * 1e9, 2), 4.67)
        self.assertEqual(round(fast["dvref"] * 1e3, 2), 11.15)
        self.assertNotIn("i_ref_clamp", slow)


if __name__ == "__main__":
    unittest.main()
