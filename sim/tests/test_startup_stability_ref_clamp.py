#!/usr/bin/env python3
from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
EXP_DIR = REPO_ROOT / "sim" / "startup-stability"
SCH_PATH = EXP_DIR / "testbench" / "tb_startup_stability.sch"
MANIFEST_PATH = EXP_DIR / "experiment.json"


def _code_block_lines(sch_text: str) -> list[str]:
    match = re.search(r'name=TB_FORCE[^\n]*value="\n(.*?)\n"\}', sch_text, re.DOTALL)
    if not match:
        raise AssertionError("TB_FORCE code_shown block not found in tb_startup_stability.sch")
    return [ln.strip() for ln in match.group(1).splitlines() if ln.strip() and not ln.strip().startswith("*")]


class StartupStabilityRefClampTests(unittest.TestCase):
    def setUp(self) -> None:
        self.sch_text = SCH_PATH.read_text()
        self.code_lines = _code_block_lines(self.sch_text)
        self.manifest = json.loads(MANIFEST_PATH.read_text())
        self.by_name = {m["name"]: m for m in self.manifest["measurements"]}

    def test_dut_remains_unseeded(self) -> None:
        seed_lines = [ln for ln in self.code_lines if ln.lower().startswith((".nodeset", ".ic"))]
        self.assertTrue(seed_lines, "expected XREF .nodeset line to remain present")
        for ln in seed_lines:
            self.assertNotRegex(ln, r"(?i)\b(vrefd|gd|vdda|vssi)\b")

    def test_forced_bare_control_remains_unprotected(self) -> None:
        self.assertIn("C {design/bandgap_core.sym} 600 -800 0 0 {name=XSWN}", self.sch_text)
        for ln in self.code_lines:
            if ln.upper().startswith(("BREF_", "VPREF")):
                self.assertNotRegex(ln, r"(?i)\b(gsn|vrefn|vddd|gd|vrefd|vdda|vddb)\b")

    def test_deadband_clamp_and_probe_present_on_xref_gr(self) -> None:
        code = "\n".join(self.code_lines)
        self.assertRegex(code, r"(?m)^VPREF\s+GR\s+GRCL\s+0$")
        self.assertRegex(code, r"(?m)^BREF_HI\s+0\s+GRCL\s+I=.*uramp\(v\(VREFR\)\s*-\s*v\(GR\)\s*-\s*0\.5\)")
        self.assertRegex(code, r"(?m)^BREF_LO\s+GRCL\s+0\s+I=.*uramp\(0\.8\s*-\s*v\(VREFR\)\).*uramp\(v\(GR\)\s*-\s*1\.2\)")
        self.assertRegex(code, r"(?m)^\.save\b.*\bi\(vpref\)")

    def test_original_assertions_and_dr024_limits_preserved(self) -> None:
        expected_limits = {
            "ncross_su": (0.5, 1.5),
            "alpha_eq": (0.2, 0.74),
            "itrav_min": (1e-9, None),
            "imin_off_su": (1e-8, None),
            "imin_off_bare": (None, 1e-9),
            "i_off_su": (1e-6, None),
            "i_off_bare": (None, 1e-9),
            "i_on_su": (None, -1e-6),
            "i_su_standing": (-1e-12, 1e-5),
            "i_standing": (-1e-6, 1e-5),
            "dvref": (-0.02, 0.02),
            "vref_dut": (1.1, 1.3),
            "vgdrv_dut": (1.0, 3.2),
            "isup_dut": (5e-6, 5e-5),
            "ncross_bare": (None, None),
            "i_ref_clamp": (-1e-12, 1e-12),
        }
        for name, (lo, hi) in expected_limits.items():
            self.assertIn(name, self.by_name, f"missing measurement {name}")
            m = self.by_name[name]
            self.assertEqual(m.get("min"), lo, f"{name}.min drifted")
            self.assertEqual(m.get("max"), hi, f"{name}.max drifted")
        self.assertEqual(self.by_name["i_ref_clamp"]["expr"], "i(vpref)[0]")

    def test_clamp_behavior_in_ngspice_deadband_and_wrong_branches(self) -> None:
        ngspice = shutil.which("ngspice")
        if not ngspice:
            self.skipTest("ngspice not installed")
        clamp_cards = [ln for ln in self.code_lines if ln.upper().startswith(("VPREF", "BREF_HI", "BREF_LO"))]
        self.assertEqual(len(clamp_cards), 3)

        cases = [
            ("intended_low", 1.186, 1.573, "zero"),
            ("intended_hot_fs", 1.186, 2.583, "zero"),
            ("intended_cold", 1.217, 2.368, "zero"),
            ("railed_fs330", 3.171, 0.857, "pull_up"),
            ("railed_fs363", 3.502, 0.904, "pull_up"),
            ("degenerate_off", 0.0, 3.30, "pull_down"),
        ]
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            for label, vref_v, gr_v, mode in cases:
                deck = "\n".join([
                    f"* deadband test {label}",
                    f"VVREF VREFR 0 {vref_v}",
                    f"VGR GR 0 {gr_v}",
                    *clamp_cards,
                    ".control",
                    "op",
                    "let ic = i(vpref)",
                    "print ic",
                    "quit",
                    ".endc",
                    ".end",
                ])
                deck_path = tmp / f"{label}.cir"
                deck_path.write_text(deck)
                proc = subprocess.run(
                    [ngspice, "-b", deck_path.name],
                    cwd=tmp,
                    capture_output=True,
                    text=True,
                    check=True,
                )
                match = re.search(r"^\s*ic\s*=\s*([-+0-9.eE]+)", proc.stdout, re.MULTILINE)
                self.assertIsNotNone(match, proc.stdout + proc.stderr)
                ic = float(match.group(1))
                if mode == "zero":
                    self.assertEqual(ic, 0.0, f"{label}: expected exact 0 A, got {ic}")
                elif mode == "pull_up":
                    self.assertLess(ic, -1e-4, f"{label}: expected strong pull-up (< -100 uA into GR), got {ic}")
                elif mode == "pull_down":
                    self.assertGreater(ic, 1e-4, f"{label}: expected strong pull-down (> +100 uA out of GR), got {ic}")


if __name__ == "__main__":
    unittest.main()
