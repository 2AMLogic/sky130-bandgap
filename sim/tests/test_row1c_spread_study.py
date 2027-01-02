"""The issue #956 spread study must edit exactly the archived decks, grade a
sweep that left the operating point as a failure, and project the window from
committed evidence the same way the issue's reviewers did."""

import contextlib
import copy
import glob
import io
import json
import math
import re
import shlex
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "row1c-spread-study"))
import project_spread as ps
import row1c_common as c
import run_offset_gain as og
import run_variant_tc as vt

RECORDS = SIM / "row1c-spread-study/records"


def gain_record():
    paths = sorted(glob.glob(str(RECORDS / "*-offset-gain.json")))
    return Path(paths[-1]) if paths else None


def tc_record():
    paths = sorted(glob.glob(str(RECORDS / "*-low-gain-tc.json")))
    return Path(paths[-1]) if paths else None


class DeckEditTests(unittest.TestCase):
    def test_the_offset_source_sits_in_front_of_the_amplifier_once_per_design(self):
        for name in ("stock", "renull-divider", "low-gain-f22"):
            with self.subTest(design=name):
                body = c.with_offset_source(c.design_body(name))
                self.assertEqual(body.count(c.VOS_CARD), 1)
                self.assertEqual(body.count(c.AMP_CARD_VOS), 1)
                self.assertFalse(any(ln == c.AMP_CARD for ln in body))
                at = body.index(c.AMP_CARD_VOS)
                self.assertEqual(body[at - 1], c.VOS_CARD)
                # everything else is the archived deck, in order
                restored = [c.AMP_CARD if ln == c.AMP_CARD_VOS else ln for ln in body if ln != c.VOS_CARD]
                self.assertEqual(restored, c.design_body(name))

    def test_a_deck_without_the_stock_amplifier_card_is_refused(self):
        base = c.stock_body()
        with self.assertRaises(ValueError):
            c.with_offset_source([ln for ln in base if ln != c.AMP_CARD])
        with self.assertRaises(ValueError):
            c.with_offset_source(c.with_offset_source(base))

    def test_the_renull_divider_deck_is_the_archived_record_netlist(self):
        body = c.renull_body()
        self.assertIn(".param n_r2=57.2", body)
        self.assertEqual(sum(ln.startswith("XTC_D") for ln in body), 260)
        self.assertFalse(any(ln == c.AMP_CARD_VOS for ln in body))

    def test_low_gain_centrings_change_only_the_fine_ladder(self):
        base = c.low_gain_body(22)
        for fine in (20, 21, 23):
            body = c.low_gain_body(fine)
            keep = lambda b: [ln for ln in b if not ln.startswith((".param n_r2=", ".param n_r2_fine="))]  # noqa: E731
            self.assertEqual(keep(body), keep(base))
            self.assertIn(f".param n_r2_fine={fine}", body)
            self.assertIn(f".param n_r2={66 + fine * 0.1:g}", body)

    def test_head_counts_follow_each_design(self):
        self.assertEqual(c.head_mult("stock"), {"r1": 6, "r2a": 68, "r2b": 68})
        self.assertEqual(c.head_mult("renull-divider"), {"r1": 6, "r2a": 76, "r2b": 76})
        self.assertEqual(c.head_mult("low-gain-f22"), {"r1": 11, "r2a": 87, "r2b": 87})
        with self.assertRaises(ValueError):
            c.head_mult("large-pair")

    def test_the_tc_request_is_the_bench_without_its_meas_cards(self):
        exp = c.tc_experiment()
        analysis, lets, cards = c.batch_sim.split_analyses(exp.raw["deck"]["analyses"])
        self.assertEqual((analysis, lets, cards), ({"kind": "dc", "args": "temp -40 125 11"}, {}, []))
        by_name = {m.name: m for m in exp.measurements}
        self.assertEqual(by_name["vref_27"].expr, c.VREF27)
        self.assertEqual(by_name["iq_27_ua"].expr, f"-{c.IQ27}*1e6")
        self.assertIn("165", by_name["tc_ppm"].expr)
        self.assertTrue(by_name["tc_ppm"].max < 50.0 and by_name["vref_min"].min == 1.176)
        self.assertTrue(by_name["iq_peak_ua"].max < 50.0)
        names = [m["name"] for m in c.tc_measurements(exp)]
        self.assertEqual(len(names), len(set(names)), "no duplicate measurement")

    def test_gain_measurements_read_three_sweep_points_and_the_gain(self):
        for name in ("stock", "low-gain-f22"):
            ms = c.gain_measurements(name)
            names = [m.name for m in ms]
            self.assertEqual(len(names), len(set(names)))
            self.assertEqual(names[:3], ["vref_k0", "va_k0", "vb_k0"])
            core = next(m for m in ms if m.name == "core_k1")
            self.assertEqual(core.expr, f"{c.core_node(name)}[1]")
            self.assertEqual(ms[-3].expr, "(v(vref)[2]-v(vref)[0])/1e-3")


class GainGradingTests(unittest.TestCase):
    def readings(self, name, gain, step=0.5e-3):
        base = {"vref": 1.2, "va": 0.7, "vb": 0.7, "vbq": 0.64, "gdrv": 1.8, "tail": 1.9, "core": 1.25, "iq": 34.0}
        mult = c.head_mult(name)
        values = {}
        for k, vos in enumerate(c.VOS_VALUES_V):
            values.update({f"{n}_k{k}": v for n, v in base.items()})
            values[f"vref_k{k}"] = base["vref"] + gain * vos
            for leg in ("r1", "r2a", "r2b"):
                values[f"head_{leg}_k{k}"] = -5e-6 * mult[leg] * 542.0
        values.update({"gain_vv": gain, "gain_lo_vv": gain * 1.001, "gain_hi_vv": gain * 0.999})
        return values

    def test_a_regulated_probe_grads_and_passes_its_checks(self):
        row = og.gain_row("low-gain-f22", 27, self.readings("low-gain-f22", 7.358), "pass", [])
        self.assertAlmostEqual(row["gain_vv"], 7.358, places=9)
        self.assertTrue(all(ch["pass"] for ch in row["checks"]), row["checks"])
        self.assertEqual([p["verdict"] for p in row["points"]], ["regulated"] * 3)

    def test_quantized_readings_still_agree_with_klt(self):
        values = self.readings("stock", 9.916895)
        for k in range(3):  # klt prints seven significant digits
            values[f"vref_k{k}"] = float(f"{values[f'vref_k{k}']:.6f}")
        row = og.gain_row("stock", 27, values, "pass", [])
        self.assertTrue(all(ch["pass"] for ch in row["checks"]), row["checks"])

    def test_a_missing_reading_is_not_a_gain(self):
        values = self.readings("stock", 9.9)
        del values["vref_k2"]
        row = og.gain_row("stock", 27, values, "pass", [])
        self.assertIsNone(row["gain_vv"])
        self.assertFalse(all(ch["pass"] for ch in row["checks"]))

    def test_an_off_branch_point_fails_the_row(self):
        values = self.readings("stock", 9.9)
        values["gdrv_k2"] = 3.3 - 1.9  # mirror drive over its limit
        row = og.gain_row("stock", 27, values, "pass", [])
        self.assertEqual(row["points"][2]["verdict"], "off_branch")
        self.assertIn("mirror_drive", row["points"][2]["failed"])
        self.assertFalse(next(ch for ch in row["checks"] if ch["name"] == "operating_point")["pass"])

    def test_archived_readings_come_from_the_records_at_3_30_v(self):
        ren = og.archived_vref("renull-divider")
        self.assertEqual(set(ren), {("tt", t, 3.3) for t in (-40, 27, 125)})
        self.assertAlmostEqual(ren[("tt", 27, 3.3)], 1.200308, places=6)
        stock = og.archived_vref("stock")
        self.assertAlmostEqual(stock[("tt", 125, 3.3)], 1.186357, places=6)


class ProjectionTests(unittest.TestCase):
    def test_chained_gains_reproduce_the_issue_table(self):
        self.assertAlmostEqual(ps.k_and_tap("stock")[0], 7.7730, places=4)
        self.assertAlmostEqual(ps.k_and_tap("renull-divider")[0] * ps.k_and_tap("renull-divider")[1], 8.2386, places=4)
        self.assertAlmostEqual(ps.k_and_tap("low-gain-f22")[1], 75 / 79, places=12)

    def test_the_pdk_mismatch_model_on_each_chain(self):
        self.assertAlmostEqual(ps.unit_sigma(1.0, 5.0) / ps.unit_r(5.0), 0.01225, places=4)
        self.assertTrue(3.8e-3 < math.hypot(ps.leg_sigma("low-gain-f22", "r1") / ps.k_and_tap("low-gain-f22")[2],
                                            ps.leg_sigma("low-gain-f22", "r2") / ps.k_and_tap("low-gain-f22")[3])
                        < math.hypot(ps.leg_sigma("stock", "r1") / ps.k_and_tap("stock")[2],
                                     ps.leg_sigma("stock", "r2") / ps.k_and_tap("stock")[3]) < 5.0e-3)
        self.assertEqual(ps.divider_sigma("stock", 1.2)["sigma_v"], 0.0)
        self.assertTrue(0.15e-3 < ps.divider_sigma("renull-divider", 1.2)["sigma_v"] < 0.3e-3)
        self.assertTrue(0.4e-3 < ps.divider_sigma("low-gain-f22", 1.2)["sigma_v"] < 0.7e-3)

    def test_a_chained_leg_has_the_spread_of_its_series_units(self):
        """The replica (mult = n) drops one unit and its VCVS adds `n - 1` times
        that drop, so the n replaced units spread as n independent ones."""
        for name in ("stock", "renull-divider", "low-gain-f22"):
            deck = c.design_body(name)
            for leg, tag in (("r1", "1"), ("r2", "2A"), ("r2", "2B")):
                with self.subTest(design=name, leg=tag):
                    n_ov = f"n_r{tag[0]}_ov"
                    self.assertTrue(any(ln.startswith(f"XR{tag}_HD ") and f"mult='{n_ov}' m=1" in ln for ln in deck))
                    self.assertTrue(any(ln.startswith(f"ER{tag}_HD ") and ln.endswith(f"'{n_ov}-1'") for ln in deck))
                    n = c.head_mult(name)["r1" if leg == "r1" else "r2a"]
                    ch = ps.CHAIN[name]
                    length = 5.0 * ch["r1"] if leg == "r1" else 5.0 * ch["r2"][0] + 0.5 * ch["r2"][1]
                    body = ps.unit_sigma(1.0, length - n * ps.REPLICA_UM)
                    series = math.sqrt(body ** 2 + sum(ps.unit_sigma(1.0, ps.REPLICA_UM) ** 2 for _ in range(int(n))))
                    self.assertAlmostEqual(ps.leg_sigma(name, leg), series, places=9)

    def test_a_partial_grid_is_not_projected(self):
        sigma, share = ps.load_spread()
        means = {point: 1.2 for point in ps.GRID_POINTS}
        gains = {(d, t): 9.9 for d in ("stock", "low-gain-f22") for t in c.GAIN_TEMPS_C}
        dvbe = {k: 0.07 for k in gains}
        for bad in ({k: v for k, v in means.items() if k[0] != "ff"}, means | {("ff", 27): float("nan")}):
            with self.assertRaisesRegex(ValueError, "not projectable"):
                ps.project("low-gain-f22", bad, gains, sigma, share, dvbe)

    def test_renull_divider_under_the_provisional_gains_reproduces_the_reviewed_width(self):
        """The champion's reproduction: 53.36 mV, lower -4.87 mV at fs / 125 C,
        upper -0.49 mV at sf / 27 C, with the provisional gains."""
        sigma, share = ps.load_spread()
        gains = {("stock", t): g for t, g in ps.PROVISIONAL["stock"].items()}
        gains.update({("renull-divider", t): g for t, g in ps.PROVISIONAL["renull-divider"].items()})
        v = ps.project("renull-divider", ps.renull_means(), gains, sigma, share,
                       {("stock", -40): 0.06, ("stock", 27): 0.06, ("stock", 125): 0.06,
                        ("renull-divider", -40): 0.07, ("renull-divider", 27): 0.07, ("renull-divider", 125): 0.07})
        s = v["summary"]["primary"]
        self.assertAlmostEqual(s["width_v"] * 1e3, 53.36, delta=0.02)
        self.assertEqual(s["limiting_lower"]["point"], ["fs", 125])
        self.assertAlmostEqual(s["limiting_lower"]["margin_v"] * 1e3, -4.87, delta=0.02)
        self.assertEqual(s["limiting_upper"]["point"], ["sf", 27])
        self.assertAlmostEqual(s["limiting_upper"]["margin_v"] * 1e3, -0.49, delta=0.02)
        self.assertFalse(s["fits"])
        self.assertAlmostEqual(s["excess_v"] * 1e3, 5.36, delta=0.02)

    def test_a_width_is_invariant_under_a_common_shift(self):
        sigma, share = ps.load_spread()
        means = {point: 1.2 for point in ps.GRID_POINTS}
        gains = {("stock", t): 9.9 for t in (-40, 27, 125)}
        gains.update({("low-gain-f22", t): 7.35 for t in (-40, 27, 125)})
        dvbe = {k: 0.07 for k in gains}
        a = ps.project("low-gain-f22", means, gains, sigma, share, dvbe)
        b = ps.project("low-gain-f22", {k: v + 0.004 for k, v in means.items()}, gains, sigma, share, dvbe)
        self.assertAlmostEqual(a["summary"]["primary"]["width_v"], b["summary"]["primary"]["width_v"], places=12)
        self.assertAlmostEqual(b["summary"]["primary"]["best_common_shift_v"] * 1e3,
                               a["summary"]["primary"]["best_common_shift_v"] * 1e3 - 4.0, places=9)

    def test_area_additions_fit_the_headroom(self):
        low = ps.area_addition("low-gain-f22")
        self.assertEqual(low["items"]["q2_large_units"]["count"], 16)
        self.assertEqual(low["items"]["r1_units"]["count"], 5)
        self.assertEqual(low["items"]["divider_units"]["count"], 79)
        self.assertLess(low["total_um2"], low["headroom_um2"])
        ren = ps.area_addition("renull-divider")
        self.assertTrue(2800 < ren["total_um2"] < 3000)


class CommittedRecordTests(unittest.TestCase):
    """Run only once the study's own records exist; they are the evidence."""

    def test_offset_gain_record_passed_and_matches_the_provisional_gains(self):
        path = gain_record()
        if path is None:
            self.skipTest("no offset-gain record committed yet")
        rec = json.loads(path.read_text())
        self.assertTrue(rec["overall_pass"], rec["overall_blockers"])
        rows = {(r["design"], r["temperature_c"]): r for r in rec["corners"]}
        self.assertEqual(len(rows), 9)
        for (design, temp), row in rows.items():
            self.assertEqual([p["verdict"] for p in row["points"]], ["regulated"] * 3)
            prov = ps.PROVISIONAL.get(design, {}).get(temp)
            if prov is not None:
                self.assertLess(abs(row["gain_vv"] - prov) / prov, 0.02, (design, temp))
        self.assertTrue(all(abs(r["vos0_minus_archived_v"]) <= 5e-5 for r in rec["corners"]
                            if r["vos0_minus_archived_v"] is not None and r["design"] == "renull-divider"))

    def test_low_gain_tc_record_passed_every_sweep(self):
        path = tc_record()
        if path is None:
            self.skipTest("no low-gain TC record committed yet")
        rec = json.loads(path.read_text())
        self.assertTrue(rec["overall_pass"], rec["overall_blockers"])
        self.assertEqual(sorted(rec["settings"]), sorted(c.LOW_GAIN_CENTRINGS))
        for s in rec["settings"].values():
            self.assertEqual(len(s["corners"]), 5)
            self.assertTrue(all(cn["grade"] == "pass" and not cn["flagged"] for cn in s["corners"]))

    def test_the_projection_from_the_committed_records_fits_both_ways(self):
        gain, tc = gain_record(), tc_record()
        if gain is None or tc is None:
            self.skipTest("study records not committed yet")
        sigma, share, gains, dvbe, _, tc_rec, _ = ps.load_inputs(gain, tc)
        means = ps.low_gain_means(tc_rec)
        best = None
        self.assertEqual(len(means["f22"]), 15)
        for label in c.LOW_GAIN_CENTRINGS:
            v = ps.project(c.low_gain_name(c.LOW_GAIN_CENTRINGS[label]), means[label], gains, sigma, share, dvbe,
                           gain_name=ps.GAIN_DESIGN)
            best = v if best is None or v["summary"]["primary"]["worst_margin_v"] > best["summary"]["primary"]["worst_margin_v"] else best
        for label in ("primary", "refined"):
            self.assertTrue(best["summary"][label]["fits"], (label, best["summary"][label]))
            self.assertGreater(best["summary"][label]["worst_margin_v"], 2e-3, label)
        self.assertAlmostEqual(best["sigma_k_over_k_stock"], 0.004980, places=6)
        self.assertAlmostEqual(best["sigma_k_over_k"], 0.003870, places=6)
        self.assertAlmostEqual(best["summary"]["refined"]["width_v"] * 1e3, 39.119, places=3)
        self.assertAlmostEqual(best["summary"]["refined"]["worst_margin_v"] * 1e3, 4.204, places=3)
        ren = ps.project("renull-divider", ps.renull_means(), gains, sigma, share, dvbe)["summary"]
        self.assertFalse(ren["primary"]["fits"])
        self.assertLess(ren["primary"]["worst_margin_v"], 0.0)
        self.assertGreater(ren["refined"]["width_v"], ren["primary"]["width_v"] * 0.98)

    def test_the_offset_gain_is_positive_as_documented(self):
        """VOS sits with its positive node on the amplifier input, and every
        measured gain is positive."""
        self.assertEqual(c.VOS_CARD, "VOS AMPVA VA DC 0")
        rec = json.loads(gain_record().read_text())
        self.assertTrue(all(row["gain_vv"] > 0 for row in rec["corners"]))


class ReplayInputTests(unittest.TestCase):
    """A failed or incomplete record never reaches the projection."""

    def replay(self, which, edit):
        paths = {"gain": gain_record(), "tc": tc_record()}
        rec = json.loads(paths[which].read_text())
        edit(rec)
        with tempfile.TemporaryDirectory() as tmp:
            paths[which] = Path(tmp) / "record.json"
            paths[which].write_text(json.dumps(rec))
            with self.assertRaisesRegex(ValueError, "not projectable"):
                ps.main(["--gain", str(paths["gain"]), "--tc", str(paths["tc"]), "--check", "--out", "x"])

    def test_the_reviewed_missing_sweep_is_refused(self):
        def drop(rec, flag=True):
            s = rec["settings"]["f22"]
            s["corners"] = [cn for cn in s["corners"] if cn["process"] != "ff"]
            if flag:
                rec["overall_blockers"], rec["overall_pass"] = ["f22 / ff: no result returned"], False
        self.replay("tc", drop)
        self.replay("tc", lambda rec: drop(rec, flag=False))

    def test_bad_tc_records_are_refused(self):
        for name, edit in {
            "duplicate sweep": lambda r: r["settings"]["f22"]["corners"].append(copy.deepcopy(r["settings"]["f22"]["corners"][0])),
            "missing setting": lambda r: r["settings"].pop("f20"),
            "wrong supply": lambda r: r["settings"]["f22"]["corners"][0].update(supply_v=2.97),
            "failed sweep": lambda r: r["settings"]["f22"]["corners"][0].update(grade="fail"),
            "inconclusive sweep": lambda r: r["settings"]["f22"]["corners"][0].update(klt_status="inconclusive"),
            "blocker": lambda r: r["execution"]["blockers"].append("x"),
            "remote PDK": lambda r: r["execution"].update(remote_pdk_matches_pin=False),
        }.items():
            with self.subTest(name):
                self.replay("tc", edit)

    def test_bad_gain_records_are_refused(self):
        for name, edit in {
            "record failed": lambda r: r.update(overall_pass=False),
            "blocker": lambda r: r["overall_blockers"].append("x"),
            "local PDK": lambda r: r["pdk"].update(matches_pin=False),
            "remote PDK": lambda r: r["execution"].update(remote_pdk_matches_pin=False),
            "missing row": lambda r: r["corners"].pop(),
            "duplicate row": lambda r: r["corners"].append(copy.deepcopy(r["corners"][0])),
            "off branch": lambda r: r["corners"][0]["points"][2].update(verdict="off_branch"),
            "failed check": lambda r: r["corners"][0]["checks"][0].update({"pass": False}),
            "inconclusive": lambda r: r["corners"][0].update(klt_status="inconclusive"),
            "no gain": lambda r: r["corners"][0].update(gain_vv=None),
        }.items():
            with self.subTest(name):
                self.replay("gain", edit)


class CollectionTests(unittest.TestCase):
    """Both fleet runners block a corner that did not complete, whatever it read."""

    def run_main(self, module, readings, spoil=None):
        """`module.main()` on a mocked fleet returning `readings(label, corner)`;
        `spoil` edits the first corner. Returns the record it would write."""
        written = {}

        def fleet(group):
            corners = [{"process": k.process, "temperature_c": k.temp_c, "status": "pass", "diagnostics": [],
                        "measurements": [{"name": n, "value": v} for n, v in readings(group.label, k).items()]}
                       for k in group.corners]
            if spoil and group.label == first[0]:
                corners[0].update(spoil)
            report = {"status": "pass", "corner_count": len(corners), "corners": corners,
                      "environment": {"engine_version": "47", "models_lib_sha256": lib_sha,
                                      "remote": {"job_id": f"job-{group.label}"}}}
            return c.batch_sim.GroupOutcome(group, "t0", "t1", 1.0, 4 if spoil else 0, report, None)

        def capture(paths, snapshots, record, md_text, runner):
            written.update(record=record, md=md_text)
            return 0 if record["overall_pass"] else 2

        first = [og.PROBED[0] if module is og else next(iter(c.LOW_GAIN_CENTRINGS))]
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "lib").write_text("models")
            lib_sha = c.batch_sim.sha256_file(tmp / "lib")
            pdk = types.SimpleNamespace(lib_file=tmp / "lib")
            fields = {"variant": "sky130A", "installed_commit": "x", "pinned_commit": "x", "matches_pin": True,
                      "root": str(tmp), "lib_file": str(tmp / "lib")}
            with mock.patch.object(c, "preflight", lambda: (c.cr.load_pin(), pdk)), \
                    mock.patch.object(c, "record_paths", lambda *a: (tmp, tmp, tmp / "corners", tmp / "r.md", tmp / "r.json", None)), \
                    mock.patch.object(c.rc, "submit_for", lambda wait: fleet), \
                    mock.patch.object(c.cr, "BUILD_DIR", tmp / "build"), \
                    mock.patch.object(c, "write_batch_log", lambda *a, **k: None), \
                    mock.patch.object(c, "tools_block", lambda *a: {"ngspice": "x", "xschem": "x", "platform": "x", "klt": "x"}), \
                    mock.patch.object(c.sim_common, "pdk_record_fields", lambda *a: fields), \
                    mock.patch.object(c.sim_common, "render_pdk_tools_repo_state", lambda r: []), \
                    mock.patch.object(c, "write_study_record", capture), \
                    contextlib.redirect_stdout(io.StringIO()):
                written["exit"] = module.main([])
        return written

    @staticmethod
    def gain_readings(label, corner):
        rows = {(r["design"], r["temperature_c"]): r for r in json.loads(gain_record().read_text())["corners"]}
        row = rows[(label, corner.temp_c)]
        values = {f"{n}_k{k}": p[n] for k, p in enumerate(row["points"]) for n in c.SAMPLE_NAMES}
        return values | {n: row[f"klt_{n}"] for n in ("gain_vv", "gain_lo_vv", "gain_hi_vv")}

    INCOMPLETE = (
        {"status": "inconclusive"},
        {"diagnostics": [{"code": "timeout", "severity": "warning", "message": "m"}]},
        {"diagnostics": [{"code": "lost_shard", "severity": "warning", "message": "m"}]},
        {"diagnostics": [{"code": "x", "severity": "error", "message": "m"}]},
    )

    def test_the_recorded_gain_readings_pass(self):
        out = self.run_main(og, self.gain_readings)
        self.assertEqual((out["exit"], out["record"]["overall_blockers"]), (0, []))
        for label in og.PROBED:
            self.assertIn(f"`job-{label}`", out["md"])

    def test_an_incomplete_gain_corner_blocks_the_record(self):
        for spoil in self.INCOMPLETE:
            with self.subTest(spoil=spoil):
                out = self.run_main(og, self.gain_readings, spoil)
                self.assertEqual(out["exit"], 2)
                self.assertEqual(len(out["record"]["execution"]["blockers"]), 1)
                self.assertIn("stock / tt / -40 C", out["record"]["execution"]["blockers"][0])

    def test_an_incomplete_tc_corner_blocks_the_record(self):
        # The flat readings fail the grading too; only the collection blockers name a temperature.
        names = [m["name"] for m in c.tc_measurements(c.tc_experiment())]
        readings = lambda label, corner: dict.fromkeys(names, 1.2)  # noqa: E731
        collection = lambda out: [b for b in out["record"]["overall_blockers"] if " / 27 C: " in b]  # noqa: E731
        self.assertEqual(collection(self.run_main(vt, readings)), [])
        for spoil in self.INCOMPLETE:
            with self.subTest(spoil=spoil):
                out = self.run_main(vt, readings, spoil)
                self.assertEqual(out["exit"], 2)
                self.assertEqual(len(collection(out)), 1)
                self.assertTrue(collection(out)[0].startswith("f20 / tt / 27 C: "))


class AppendOnlyTests(unittest.TestCase):
    def test_a_labeled_snapshot_collision_stops_before_submission(self):
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(c.sim_common, "require_artifact_store", lambda: None):
            here = Path(tmp)
            c.record_paths(here, "id", og.PROBED)
            old = here / "netlist-snapshots/id-stock.spice"
            old.parent.mkdir()
            old.write_text("original")
            with self.assertRaisesRegex(c.cr.HarnessError, "append-only"):
                c.record_paths(here, "id", og.PROBED)
            self.assertEqual(old.read_text(), "original")

    def test_no_evidence_file_is_overwritten(self):
        for name in ("netlist-snapshots/id-stock.spice", "records/id.json", "records/id.md"):
            with self.subTest(name), tempfile.TemporaryDirectory() as tmp, \
                    mock.patch.object(c.sim_common, "publish_run_evidence") as publish:
                here = Path(tmp)
                old = here / name
                old.parent.mkdir()
                old.write_text("original")
                paths = (here / "records", here / "netlist-snapshots", here / "corners", here / "records/id.md",
                         here / "records/id.json", None)
                with self.assertRaisesRegex(c.cr.HarnessError, "append-only"):
                    c.write_study_record(paths, [("stock", ["* deck"])], {"record_id": "id", "overall_pass": True}, "# x", "r")
                publish.assert_not_called()
                # a file that appears after the check is refused by the create itself
                with self.assertRaisesRegex(c.cr.HarnessError, "append-only"):
                    c.write_new(old, "new")
                self.assertEqual(old.read_text(), "original")

    def test_the_projection_does_not_overwrite_a_record(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(ps, "HERE", Path(tmp)):
            old = Path(tmp) / "records/id.md"
            old.parent.mkdir()
            old.write_text("original")
            with self.assertRaisesRegex(c.cr.HarnessError, "append-only"):
                ps.main(["--gain", str(gain_record()), "--tc", str(tc_record()), "--out", "id"])
            self.assertEqual(old.read_text(), "original")
            self.assertFalse((Path(tmp) / "records/id.json").exists())


class RecordLinkTests(unittest.TestCase):
    def test_rendered_links_resolve_from_the_record_directory(self):
        gain, tc = json.loads(gain_record().read_text()), json.loads(tc_record().read_text())
        for text in (og.render(gain), vt.render(tc)):
            links = re.findall(r"\]\(([^)]+)\)", text)
            self.assertGreaterEqual(len(links), 4)
            for link in links:
                self.assertTrue((RECORDS / link).is_file(), link)
            for job in re.findall(r'"job_id": "(klt-sim-[0-9a-f]+)"', json.dumps((gain if text.startswith("# amp") else tc)["execution"])):
                self.assertIn(job, text)


class ReadmeTests(unittest.TestCase):
    README = SIM / "row1c-spread-study/README.md"

    def test_the_offline_projection_command_runs_as_written(self):
        block = re.search(r"## Replay\n\n```sh\n(.*?)```", self.README.read_text(), re.S).group(1)
        lines = [ln for ln in block.replace("\\\n", " ").splitlines() if "project_spread.py" in ln]
        self.assertEqual(len(lines), 1)
        argv = shlex.split(lines[0], comments=True)[2:]
        self.assertIn("--check", argv)
        argv = [str(SIM.parent / a) if a.startswith("sim/") else a for a in argv]
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertFalse(ps.main(argv))
        self.assertIn("chosen: f22", out.getvalue())
        self.assertRegex(out.getvalue(), r"low-gain-f22 +primary +width +38\.667 mV fits=True")
        self.assertRegex(out.getvalue(), r"low-gain-f22 +refined +width +39\.119 mV fits=True")

    def test_the_cited_projection_is_the_one_that_supersedes_the_rest(self):
        records = {p.stem: json.loads(p.read_text()) for p in RECORDS.glob("*-projection.json")}
        current, = set(records) - {r.get("supersedes") for r in records.values()}
        self.assertIn(f"records/{current}.md", self.README.read_text())
        self.assertIn(f"{current}.md", (SIM.parent / "design/block-characterization-report.md").read_text())
        text = (RECORDS / f"{current}.md").read_text()
        links = re.findall(r"\]\(([^)]+)\)", text)
        self.assertEqual(len(links), 5)
        self.assertTrue(all((RECORDS / link).is_file() for link in links), links)
        rows = {v["design"]: v["summary"] for v in records[current]["variants"]}
        for design in ("renull-divider", "low-gain-f22"):
            for label in ("primary", "refined"):
                self.assertIn(f"{rows[design][label]['width_v'] * 1e3:.3f}", self.README.read_text())

    def test_the_startup_currents_match_the_record(self):
        text = " ".join(self.README.read_text().split())
        bullet = text[text.index("- **`startup-stability`**"):text.index("- **Area**")]
        path, = (SIM / "tc-curvature-candidates/records").glob("20270102-083624-*-low-gain-startup-stability.md")
        for corner, quoted in (("ss_125c_2.97v", ("323 uA", "2.0 uA")), ("ff_125c_3.63v", ("1.08 uA", "3.8 uA"))):
            row = next(ln for ln in path.read_text().splitlines() if ln.strip().startswith(f"- {corner}: PASS"))
            for name, shown in zip(("itrav_min", "i_su_standing"), quoted):
                amps = float(re.search(rf"\b{name}=([-+0-9.e]+)A", row).group(1))
                value = shown.split()[0]
                digits = len(value.partition(".")[2])
                self.assertEqual(f"{amps * 1e6:.{digits}f}", value, (corner, name))
                self.assertIn(shown, bullet)


if __name__ == "__main__":
    unittest.main()
