#!/usr/bin/env python3
"""layout/tests/test_lvs_resistor_recovery.py -- the record ``reports/LATEST``
names must carry a combined `klt lvs` that actually compared the resistors.

Before issue #315's forty-second increment every record since the 0.8.0 pin
bump carried the same `lvs.combined.json`: `mismatch_count` 5, nothing
matched. Since klayout-tools#1157 `klt extract` writes a bulk-bearing drawn
resistor as an `X` card, and the pre-extracted `{netlist, top}` request shape
gave `klt lvs` no deck to read it back with, all 145 `res_high_po` cards
degraded to undefined subcircuits and the comparer matched 0 of 27 devices --
so no record in that window verified the injector, or anything else, by LVS.

The shipped request now names `layout.deck`, which recovers the cards, and
scopes `res_high_po` to `L`/`W`: with the deck present the series fold
charges one more fixed-offset head term per chain, so `R` reads the chained
value plus one head and cannot pair against `reference.spice`'s CHAINED value
(DR-003). `R` is therefore excluded and disclosed; `L`/`W` are compared.

Both tests read the committed tree fresh, so a record published with the bare
request shape, or a reference whose resistor cards drop their geometry, fails
here without a `klt` install. Standard library plus the flow's own constants.
Run directly, or via::

    npm run test:unit
    python3 -m unittest discover --start-directory layout/tests
"""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]

sys.path.insert(0, str(REPO_ROOT / "layout" / "bin"))

import bandgap_blocks  # noqa: E402
import layout_common  # noqa: E402
import measure_fixed_offset_variants as variants  # noqa: E402
import routed_record  # noqa: E402

REPORTS = REPO_ROOT / "layout" / "bandgap-core" / "reports"
REFERENCE = REPO_ROOT / "layout" / "bandgap-core" / "reference.spice"

#: One leg's drawn primitive count: `res_r2` plus `res_trim`, and `res_r1`.
R2_CHAIN = layout_common.N_R2_COARSE + layout_common.N_R2_TRIM_UNITS
R1_CHAIN = layout_common.N_R1
R2_LENGTH_UM = layout_common.N_R2_COARSE * layout_common.R_LSEG_UM + (
    layout_common.N_R2_TRIM_UNITS * layout_common.R_LSEG_TRIM_UM
)
R1_LENGTH_UM = layout_common.N_R1 * layout_common.R_LSEG_UM

def _um(token: str) -> float:
    """Read a reference geometry explicitly stated in microns, e.g. `255U`."""
    if not token.upper().endswith("U"):
        raise ValueError(f"expected a micron suffix in {token!r}")
    return float(token[:-1])


def _resistor_cards(text: str) -> dict[str, dict[str, float]]:
    """Every `R` card by name with its class, L and W (um)."""
    out: dict[str, dict[str, float]] = {}
    for line in text.splitlines():
        fields = line.split("*", 1)[0].split()
        if fields and fields[0][:1].upper() == "R" and len(fields[0]) > 1:
            params = dict(tok.split("=", 1) for tok in fields[6:] if "=" in tok)
            out[fields[0][1:]] = {
                "cls": fields[5].lower(),
                "l": _um(params["L"]),
                "w": _um(params["W"]),
            }
    return out


class TestLatestRecordLvs(unittest.TestCase):
    """The record ``reports/LATEST`` names must have compared every device."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.latest_id = (REPORTS / "LATEST").read_text().strip()
        cls.lvs = json.loads(
            (REPORTS / cls.latest_id / "lvs.combined.json").read_text()
        )

    def _coverage(self, name: str) -> dict[str, object]:
        for entry in self.lvs["device_parameter_coverage"]:
            if entry["class"].lower() == name:
                return entry
        self.fail(f"record {self.latest_id}: no {name} coverage entry")

    def test_combined_compare_matches_with_every_device_paired(self) -> None:
        self.assertEqual(self.lvs["status"], "match")
        self.assertEqual(self.lvs["error_count"], 0)
        for kind in ("nets", "devices"):
            counts = self.lvs["counts"][kind]
            self.assertEqual(
                counts["matched"], counts["layout"], f"{kind}: layout side unmatched"
            )
            self.assertEqual(
                counts["matched"], counts["reference"], f"{kind}: reference side unmatched"
            )
        self.assertEqual(self.lvs["counts"]["pins"]["matched"], self.lvs["counts"]["pins"]["layout"])
        self.assertEqual(self.lvs["body_verification"]["status"], "verified")
        for entry in self.lvs["mismatches"]:
            self.assertEqual(entry["severity"], "warning", entry["category"])

    def test_resistors_are_recovered_and_scoped_to_geometry(self) -> None:
        echo = self.lvs["options"]
        self.assertEqual(echo["combine_devices"], True)
        self.assertEqual(echo["compare_parameters"], {"res_high_po": ["L", "W"]})
        self.assertEqual(self.lvs["provenance"]["deck"]["name"], "sky130")
        res = self._coverage("res_high_po")
        self.assertEqual((res["layout_devices"], res["reference_devices"]), (3, 3))
        self.assertEqual(res["compared"], ["L", "W"])
        excluded = {p["parameter"]: p["reason"] for p in res["not_compared"]}
        self.assertEqual(excluded.get("R"), "compare_parameters")
        folds = sorted(
            m["details"]["folded_primitives"]
            for m in self.lvs["mismatches"]
            if m["category"] == "device.series_fold_offset_absorbed"
        )
        self.assertEqual(folds, sorted([R1_CHAIN, R2_CHAIN, R2_CHAIN]))

    def test_injector_classes_pair_one_for_one(self) -> None:
        for name in ("nfet", "pfet"):
            entry = self._coverage(name)
            self.assertEqual(entry["layout_devices"], entry["reference_devices"], name)


class TestReferenceResistorGeometry(unittest.TestCase):
    """`reference.spice`'s R cards state the drawn leg geometry the compare reads."""

    def test_geometry_requires_a_micron_suffix(self) -> None:
        self.assertEqual(_um("35U"), 35)
        for wrong_units in ("35", "35P"):
            with self.subTest(wrong_units=wrong_units), self.assertRaises(ValueError):
                _um(wrong_units)

    def test_resistor_cards_carry_the_drawn_length_and_width(self) -> None:
        cards = _resistor_cards(REFERENCE.read_text())
        self.assertEqual(sorted(cards), ["R1", "R2A", "R2B"])
        for name in ("R2A", "R2B"):
            self.assertEqual(cards[name]["l"], R2_LENGTH_UM, name)
        self.assertEqual(cards["R1"]["l"], R1_LENGTH_UM)
        for name, card in cards.items():
            self.assertEqual(card["w"], bandgap_blocks.R_W_UM, name)
            self.assertEqual(card["cls"], "res_high_po", name)


def _excluded_response() -> dict:
    path = REPORTS / "20261215-112700-c25182b6" / "lvs.combined.json"
    return json.loads(path.read_text())


class TestResistorScopeCaveat(unittest.TestCase):
    """record.md's "does NOT claim" line follows the report's own entries."""

    def test_states_the_exclusion_and_the_folded_chain_counts(self) -> None:
        line = routed_record.resistor_scope_caveat(_excluded_response())
        self.assertIsNotNone(line)
        assert line is not None
        self.assertIn("does not verify the `res_high_po` value `R`", line)
        self.assertIn("scopes the class to `L`, `W`", line)
        self.assertIn("agree", line)
        self.assertIn(f"fold {R1_CHAIN}, {R2_CHAIN}, {R2_CHAIN} primitives", line)

    def test_length_mismatch_reports_the_scope_and_failed_comparison(self) -> None:
        response = _excluded_response()
        response["status"] = "mismatch"
        response["mismatches"].append({
            "category": "device.property",
            "device": {"class": "res_high_po", "reference": "R1"},
            "property": {"name": "l_um", "layout": 35, "reference": 70},
        })
        line = routed_record.resistor_scope_caveat(response)
        self.assertIn("scopes the class to `L`, `W`", line)
        self.assertIn("mismatch", line)
        self.assertNotIn("agree", line)
        self.assertNotIn("verifies on these devices", line)

    def test_no_exclusion_makes_no_claim(self) -> None:
        folds = [
            m for m in _excluded_response()["mismatches"]
            if m["category"] == "device.series_fold_offset_absorbed"
        ]
        for response in ({"mismatches": []}, {"mismatches": folds}):
            self.assertIsNone(routed_record.resistor_scope_caveat(response))


class TestFixedOffsetVariants(unittest.TestCase):
    def test_scoped_match_does_not_verify_resistance(self) -> None:
        result = variants._variant_result("primary_deck", False, True, _excluded_response())
        self.assertFalse(result["resistor_r_matched"])

    def test_table_distinguishes_unverified_reported_and_matched_resistances(self) -> None:
        report = REPORTS / "20261215-084825-6bf2f3db" / "lvs.combined.json"
        no_deck = json.loads(report.read_text())
        matched = {
            "status": "match",
            "mismatch_count": 0,
            "counts": {"devices": {"matched": 3}},
            "device_parameter_coverage": [{
                "class": "res_high_po", "layout_devices": 3, "reference_devices": 3,
                "compared": ["R", "L", "W"],
            }],
        }
        one_difference = {
            **matched,
            "status": "mismatch",
            "mismatch_count": 1,
            "counts": {"devices": {"matched": 2}},
            "mismatches": [{
                "category": "device.property",
                "device": {"reference": "R2B"},
                "property": {"name": "r", "layout": 109410.31, "reference": 109030.60},
            }],
        }
        rows = [
            variants._variant_result("primary_nodeck", False, False, no_deck),
            variants._variant_result("primary_deck", False, True, one_difference),
            variants._variant_result("deferred_nodeck", True, False, no_deck),
            variants._variant_result("deferred_deck", True, True, matched),
        ]
        record = variants._render_record({
            "variants": rows, "reference_r": {"R2B": 109030.60}, "record_id": "test",
            "source_record": "test", "repo_sha": "test", "klt_pin": "test",
        })
        table = {line.split("`")[1]: line for line in record.splitlines() if line.startswith("| `")}
        for label in ("primary_nodeck", "deferred_nodeck"):
            self.assertIn("| 0 | unverified | unverified | unverified |", table[label])
        self.assertIn("| 2 | unverified | 109,410.310000 | unverified |", table["primary_deck"])
        self.assertIn("| 3 | matched | matched | matched |", table["deferred_deck"])
        conclusion = record.split("## Conclusion recorded by this run")[1]
        self.assertIn("unscoped `primary_deck`", conclusion)
        self.assertIn("shipped L/W-only comparison", conclusion)


if __name__ == "__main__":
    unittest.main()
