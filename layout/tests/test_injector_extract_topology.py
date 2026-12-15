#!/usr/bin/env python3
"""Offline unit coverage for the composed cell's startup injector (issue #315).

`layout/tests/fixtures/20261215-044523-41d3ac6d.topology.spice` preserves the
pins and device connectivity from the eleven-device routed record's
curated-deck extraction. These tests read it against
`layout/bandgap-core/reference.spice` and check the one thing
that record's own `klt lvs` rows cannot establish at the pinned build
(the comparer stops at "circuit could not be matched to a counterpart" on
the committed six-device record too): that every one of DR-022's eleven
injector devices is drawn, once, with the connectivity the schematic
certifies -- MPC2's gate on VOUT, the MFL/MFI ratioed inverter, the
MFP/MFN restoring inverter, and the MNF clamp on NG.
The QS check also compares each drawn emitter area against the reference.

Card order is D G S B for every M card and C B E for every Q card, on both
sides. Labelled nets keep their names on the layout side (a met1 label is
promoted to a top-level pin); NC1 is deliberately unlabelled
(`INTERNAL_NODE_LABEL_NOTE`), so it is resolved structurally -- as the
source of the one W=1 L=20 pfet whose gate is VOUT, i.e. MPC2 -- and never
by its anonymous `$N` name, which `klt extract` does not keep stable.

Standard library only (`unittest`), matching every other test under
`layout/tests/`. Run directly, or via:

    npm run test:unit
    python3 -m unittest discover --start-directory layout/tests
"""

from __future__ import annotations

import re
import unittest
from collections import Counter
from decimal import Decimal
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]

REFERENCE = REPO_ROOT / "layout" / "bandgap-core" / "reference.spice"
TOPOLOGY = (
    REPO_ROOT / "layout" / "tests" / "fixtures"
    / "20261215-044523-41d3ac6d.topology.spice"
)

#: The schematic names of design/startup_injector.sch's ten MOS devices and
#: the net each one's four terminals sit on (QS, its PNP, is the eleventh
#: device). NC1 is the only net no met1 label names, so it is the only entry
#: resolved from the extraction.
INJECTOR: dict[str, tuple[str, str, str, str]] = {
    "MPC1": ("NC1", "NC1", "GDRV", "VDD"),
    "MPC2": ("NG", "VOUT", "NC1", "VDD"),
    "MNS": ("NG", "VOUT", "NE", "VSS"),
    "MNI": ("GDRV", "NG", "VSS", "VSS"),
    "MNC": ("VDD", "VOUT", "GDRV", "VSS"),
    "MFL": ("FL", "VSS", "VDD", "VDD"),
    "MFI": ("FL", "VOUT", "VSS", "VSS"),
    "MFP": ("FH", "FL", "VDD", "VDD"),
    "MFN": ("FH", "FL", "VSS", "VSS"),
    "MNF": ("NG", "FH", "VSS", "VSS"),
}

_SCALE = {"T": 1e6, "G": 1e3, "K": 1e-3, "M": 1e-6, "U": 1.0, "N": 1e-3, "P": 1e-6, "F": 1e-9}


def _um(token: str) -> float:
    """`20U` -> 20.0, `0.5U` -> 0.5 (microns); a bare number is already um."""
    m = re.fullmatch(r"([0-9.]+)([A-Za-z]*)", token)
    if m is None:
        raise ValueError(token)
    return float(m.group(1)) * _SCALE.get(m.group(2).upper(), 1.0)


def _area_um2(token: str) -> Decimal:
    """Read the Q cards' AE in square microns (1 µm² = 1e-12 m²)."""
    if not token.upper().endswith("P"):
        raise ValueError(f"expected a pico-scaled emitter area, got {token!r}")
    return Decimal(token[:-1])


def _cards(text: str, prefix: str) -> list[dict[str, str]]:
    """Every `prefix` card as its whitespace-split fields, comments dropped."""
    cards = []
    for line in text.splitlines():
        line = line.split("*", 1)[0].strip()
        if line[:1].upper() == prefix and line[1:2] not in ("", " "):
            cards.append({"fields": line.split()})
    return cards


def _mos(text: str) -> list[dict[str, object]]:
    """Every M card: name, class, L, W (um) and its D G S B nets."""
    out = []
    for card in _cards(text, "M"):
        f = card["fields"]
        params = dict(tok.split("=", 1) for tok in f[6:] if "=" in tok)
        out.append(
            {
                "name": f[0],
                "nets": tuple(f[1:5]),
                "cls": f[5].lower(),
                "l": _um(params["L"]),
                "w": _um(params["W"]),
            }
        )
    return out


def _key(card: dict[str, object]) -> tuple[object, object, object]:
    return (card["cls"], card["l"], card["w"])


class TestInjectorExtractTopology(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        reference = REFERENCE.read_text()
        cls.reference = _mos(reference)
        cls.reference_pnp_cards = _cards(reference, "Q")
        cls.topology = TOPOLOGY.read_text()
        cls.extract = _mos(cls.topology)
        cls.pnp_cards = _cards(cls.topology, "Q")
        cls.resistor_cards = _cards(cls.topology, "X")
        # The injector's (class, L, W) shapes: no core or amplifier card
        # shares one, so each key selects exactly the injector's own cards.
        cls.by_name = {c["name"]: c for c in cls.reference if c["name"].startswith("M")}
        cls.shapes = Counter(_key(cls.by_name["M" + name]) for name in INJECTOR)

    def _injector_cards(self, cards: list[dict[str, object]]) -> list[dict[str, object]]:
        return [c for c in cards if _key(c) in self.shapes]

    def test_the_fixture_preserves_the_extracted_device_counts(self) -> None:
        self.assertEqual(Counter(c["cls"] for c in self.extract), {"nfet": 22, "pfet": 56})
        self.assertEqual(Counter(c["fields"][4] for c in self.pnp_cards), {"pnp": 24})
        self.assertEqual(len(self.resistor_cards), 145)

    def test_the_reference_states_eleven_injector_devices(self) -> None:
        """Ten MOS cards here; QS, the diode-connected startup PNP, is the
        eleventh device and has its own test below."""
        self.assertEqual(len(INJECTOR), 10)
        for name, nets in INJECTOR.items():
            with self.subTest(device=name):
                self.assertEqual(self.by_name["M" + name]["nets"], nets)

    def test_every_injector_device_is_drawn_once_with_its_schematic_nets(self) -> None:
        """The ten MOS cards of the extraction, terminal for terminal."""
        drawn = self._injector_cards(self.extract)
        self.assertEqual(len(drawn), len(INJECTOR))
        # NC1 is whatever net MPC2's source landed on: the one W=1 L=20
        # pfet gated by VOUT.
        mpc2 = [
            c for c in drawn
            if _key(c) == ("pfet", 20.0, 1.0) and c["nets"][1] == "VOUT"
        ]
        self.assertEqual(len(mpc2), 1, mpc2)
        nc1 = mpc2[0]["nets"][2]
        expected = Counter(
            _key(self.by_name["M" + name]) + tuple(nc1 if n == "NC1" else n for n in nets)
            for name, nets in INJECTOR.items()
        )
        actual = Counter(_key(c) + c["nets"] for c in drawn)
        self.assertEqual(actual, expected)

    def test_nc1_is_unlabelled_and_stays_inside_the_injector(self) -> None:
        """NC1 is the node between MPC1 and MPC2 and nowhere else: an
        anonymous net, named by no top-level pin, touching no other card."""
        subckt = next(
            line for line in self.topology.splitlines()
            if line.upper().startswith(".SUBCKT")
        )
        pins = set(subckt.split()[2:])
        self.assertEqual(len(pins), 15)
        self.assertTrue({"FL", "FH"} <= pins, pins)
        drawn = self._injector_cards(self.extract)
        mpc1 = [c for c in drawn if _key(c) == ("pfet", 20.0, 1.0) and c["nets"][1] != "VOUT" and c["nets"][1] == c["nets"][0]]
        mpc2 = [c for c in drawn if _key(c) == ("pfet", 20.0, 1.0) and c["nets"][1] == "VOUT"]
        self.assertEqual(len(mpc1), 1)
        self.assertEqual(len(mpc2), 1)
        nc1 = mpc2[0]["nets"][2]
        self.assertEqual(mpc1[0]["nets"][:2], (nc1, nc1))
        self.assertTrue(nc1.startswith("\\$") or nc1.startswith("$"), nc1)
        self.assertNotIn(nc1, pins)
        # the third W=1 L=20 pfet is MFL, on FL/VSS/VDD/VDD
        mfl = [c for c in drawn if _key(c) == ("pfet", 20.0, 1.0) and c not in mpc1 and c not in mpc2]
        self.assertEqual([c["nets"] for c in mfl], [("FL", "VSS", "VDD", "VDD")])
        self.assertEqual(sum(c["nets"].count(nc1) for c in self.extract), 3)
        for card in self.pnp_cards + self.resistor_cards:
            with self.subTest(card=card["fields"][0]):
                self.assertNotIn(nc1, card["fields"][1:4])

    def test_qs_reference_matches_the_eight_drawn_emitters(self) -> None:
        """QS's combined reference card describes eight unit PNPs on NE."""
        reference_qs = [
            card["fields"] for card in self.reference_pnp_cards
            if card["fields"][0].upper() == "QQS"
        ]
        self.assertEqual(len(reference_qs), 1, "expected exactly one QQS reference card")
        _, collector, base, emitter, model, *parameters = reference_qs[0]
        self.assertEqual((collector, base, emitter, model.lower()), ("VSS", "VSS", "NE", "pnp"))
        params = dict(parameter.upper().split("=", 1) for parameter in parameters)
        emitter_count = int(params["NE"])
        total_area = _area_um2(params["AE"])
        self.assertEqual(emitter_count, 8)
        self.assertEqual(total_area, Decimal("3.6992"))
        unit_area = total_area / emitter_count

        mns = [c for c in self.extract if _key(c) == ("nfet", 0.5, 48.0)]
        self.assertEqual(len(mns), 1)
        ne = mns[0]["nets"][2]
        self.assertEqual(ne, emitter)
        drawn_qs = [card["fields"] for card in self.pnp_cards if card["fields"][3] == ne]
        self.assertEqual(len(drawn_qs), emitter_count)
        for name, drawn_collector, drawn_base, _, drawn_model, *parameters in drawn_qs:
            with self.subTest(card=name):
                self.assertEqual(
                    (drawn_collector, drawn_base, drawn_model.lower()),
                    (collector, base, model.lower()),
                )
                params = dict(parameter.upper().split("=", 1) for parameter in parameters)
                self.assertEqual(_area_um2(params["AE"]), unit_area)


if __name__ == "__main__":
    unittest.main()
