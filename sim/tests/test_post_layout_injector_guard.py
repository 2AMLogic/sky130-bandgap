#!/usr/bin/env python3
"""The guard that keeps the two post-layout startup benches pointed at the DUT
they claim to measure (issue #285, restructured by issue #299).

`sim/startup-stability-post-layout/` and `sim/startup-ramp-post-layout/` are
claims about the COMPOSED cell -- core + startup injector as drawn. Since #299
they instantiate `design/bandgap_core.sym` ALONE and rely on the extracted body
to supply the injector, so the dangerous direction is running them against a
layout record that does NOT draw it: the run would succeed, produce plausible
numbers on an unprotected core, and append them to `sim/`'s append-only
evidence as the composed cell's. `require_layout_draws_injector()` is the
structural precondition that refuses instead -- and it is also what replaced
the bare-core CONTROL instances those benches carried before #299, which the
drawn cell cannot express any more.

It is the mirror image of the pre-#299 `refuse_if_layout_draws_injector()`
guard, which existed for the opposite hazard: back when those benches wrapped
a testbench that netlisted its own `design/startup_injector.sym` instances,
running against an injector-drawing layout record would have double-counted
the injector on the DUT instances and silently made the controls
injector-equipped. Both guards exist for the same reason -- the failure they
catch is invisible in the output -- so the refusal is asserted here rather
than left to a reviewer noticing.

Since issue #315 the injector has two inventories: the six devices #285 drew
and DR-022's eleven. Which one a record must state is the record's own
promoted pins' doing (`FL`/`FH` promoted means eleven), never a count taken
from the reference's cards, so a partial DR-022 reference cannot fall back to
the six-device check. The shared inventory and its two card dialects live in
`post_layout_spice`; `sim/tests/test_pex_native.py` covers the other dialect.

Deliberately exercised against synthetic reference netlists and layout-record
directories, not the committed ones: the point is the decision function, and
pinning it to whatever `layout/bandgap-core/reports/LATEST` happens to say
today would make this test a restatement of the repo's current state instead
of a check on the rule.
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

SIM_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SIM_DIR / "bin"))

import post_layout_common as plc  # noqa: E402
from post_layout_spice import (  # noqa: E402
    INJECTOR_DEVICES_DR022,
    INJECTOR_DEVICES_ORIGINAL,
    injector_cards,
    injector_inventory,
)

#: The six device cards `layout/bandgap-core/reference.spice` states for
#: `design/startup_injector.sch`, verbatim in the card order that file uses.
INJECTOR_CARDS = """\
MMPC1 NC1  NC1  GDRV VDD pfet L=20U  W=1U  m=1
MMPC2 NG   VOUT NC1  VDD pfet L=20U  W=1U  m=1
MMNS  NG   VOUT NE   VSS nfet L=0.5U W=48U m=1
MMNI  GDRV NG   VSS  VSS nfet L=0.5U W=10U m=1
MMNC  VDD  VOUT GDRV VSS nfet L=1U   W=4U  m=1
QQS VSS VSS NE  pnp AE=3.6992P PE=21.76U NE=8
"""

#: The five DR-022 cards that file states after them (issue #315).
DR022_CARDS = """\
MMFL  FL   VSS  VDD  VDD pfet L=20U  W=1U  m=1
MMFI  FL   VOUT VSS  VSS nfet L=0.5U W=1U  m=1
MMFP  FH   FL   VDD  VDD pfet L=0.5U W=1U  m=1
MMFN  FH   FL   VSS  VSS nfet L=0.5U W=1U  m=1
MMNF  NG   FH   VSS  VSS nfet L=20U  W=1U  m=1
"""

#: A core-only reference, i.e. every pre-#285 layout record.
CORE_ONLY = """\
.subckt bandgap_core VOUT GDRV VDD VSS
MMPOUT VOUT GDRV VDD VDD pfet L=2U W=8U m=2
QQ1 VSS VSS VA  pnp AE=3.6992P PE=21.76U NE=8
.ends bandgap_core
"""

#: The pins `klt extract` promotes for the six-device composed cell, and for
#: the DR-022 cell that also promotes the level flag's two nets.
SIX_DEVICE_PINS = (
    "D1", "D2", "GDRV", "NE", "NG", "PN", "TAIL", "VA", "VB", "VBQ", "VDD", "VOUT", "VSS",
)
ELEVEN_DEVICE_PINS = (
    "D1", "D2", "FH", "FL", "GDRV", "NE", "NG", "PN", "TAIL", "VA", "VB", "VBQ", "VDD", "VOUT", "VSS",
)

SIX = INJECTOR_DEVICES_ORIGINAL
ELEVEN = INJECTOR_DEVICES_ORIGINAL + INJECTOR_DEVICES_DR022

INJECTOR_INCLUSIVE = CORE_ONLY.replace(
    ".ends bandgap_core", INJECTOR_CARDS + ".ends bandgap_core"
)
DR022_INCLUSIVE = CORE_ONLY.replace(
    ".ends bandgap_core", INJECTOR_CARDS + DR022_CARDS + ".ends bandgap_core"
)


def extract_json(pins) -> str:
    """The `extract.json` shape `klt extract --format json` writes for a cell
    promoting `pins`: one `nets[]` entry per pin, flagged and indexed."""
    return json.dumps(
        {
            "pin_count": len(pins),
            "nets": [
                {"name": pin, "pin": True, "pin_index": index}
                for index, pin in enumerate(pins)
            ],
        }
    )


class TestInventory(unittest.TestCase):
    """The one inventory both guards read, and how a cell's pins choose the
    list it is held to."""

    def test_the_original_six_and_dr022_five_are_disjoint(self) -> None:
        self.assertEqual(len(SIX), 6)
        self.assertEqual(len(INJECTOR_DEVICES_DR022), 5)
        self.assertEqual(
            {name for name, _cls in SIX} & {name for name, _cls in INJECTOR_DEVICES_DR022},
            set(),
        )

    def test_each_dialect_renders_the_same_devices(self) -> None:
        lvs = injector_cards(ELEVEN)
        pex = injector_cards(ELEVEN, "X")
        self.assertEqual(lvs[:6], ("MMPC1", "MMPC2", "MMNS", "QQS", "MMNI", "MMNC"))
        self.assertEqual(lvs[6:], ("MMFL", "MMFI", "MMFP", "MMFN", "MMNF"))
        self.assertEqual(
            pex,
            ("XMPC1", "XMPC2", "XMNS", "XQS", "XMNI", "XMNC",
             "XMFL", "XMFI", "XMFP", "XMFN", "XMNF"),
        )
        self.assertEqual([card[1:] for card in lvs], [card[1:] for card in pex])

    def test_promoting_both_flag_nets_selects_the_eleven_devices(self) -> None:
        self.assertEqual(injector_inventory(ELEVEN_DEVICE_PINS), ELEVEN)

    def test_promoting_neither_selects_the_original_six(self) -> None:
        self.assertEqual(injector_inventory(SIX_DEVICE_PINS), SIX)
        self.assertEqual(injector_inventory(()), SIX)

    def test_promoting_one_flag_net_is_refused(self) -> None:
        for keep in ("FL", "FH"):
            pins = tuple(pin for pin in ELEVEN_DEVICE_PINS if pin in SIX_DEVICE_PINS or pin == keep)
            with self.subTest(keep=keep), self.assertRaisesRegex(
                plc.PostLayoutError, "malformed"
            ):
                injector_inventory(pins)

    def test_pin_names_are_case_insensitive(self) -> None:
        self.assertEqual(injector_inventory(("fh", "fl", "VDD")), ELEVEN)


class TestReferenceStatesInjector(unittest.TestCase):
    """The card predicate read straight off a reference netlist. A record
    without a resolvable reference is `resolve_record_reference()`'s error,
    covered in `test_post_layout_input_resolution.py`; here the reference is
    always in hand and the question is only what it states."""

    def _reference(self, text: str) -> Path:
        reference = Path(tempfile.mkdtemp()) / "reference.spice"
        reference.write_text(text)
        return reference

    def test_a_core_only_reference_does_not_state_the_injector(self) -> None:
        self.assertFalse(plc.reference_states_injector(self._reference(CORE_ONLY), SIX))
        self.assertFalse(plc.reference_states_injector(self._reference(CORE_ONLY), ELEVEN))

    def test_an_injector_inclusive_reference_states_it(self) -> None:
        self.assertTrue(plc.reference_states_injector(self._reference(INJECTOR_INCLUSIVE), SIX))
        self.assertTrue(plc.reference_states_injector(self._reference(DR022_INCLUSIVE), ELEVEN))

    def test_each_inventory_holds_its_reference_to_its_own_count(self) -> None:
        """The six-device reference is not a complete eleven-device one, and
        the eleven-device reference is a complete six-device one only in the
        trivial sense that it carries all six original cards."""
        six_reference = self._reference(INJECTOR_INCLUSIVE)
        eleven_reference = self._reference(DR022_INCLUSIVE)
        self.assertEqual(
            plc.missing_injector_cards(six_reference, ELEVEN),
            ["MMFL", "MMFI", "MMFP", "MMFN", "MMNF"],
        )
        self.assertEqual(plc.missing_injector_cards(eleven_reference, SIX), [])
        self.assertEqual(plc.missing_injector_cards(eleven_reference, ELEVEN), [])

    def test_a_dr022_reference_missing_any_added_card_is_not_drawn(self) -> None:
        """Each of the five added devices, dropped on its own, leaves a
        reference that must not read as the eleven-device injector."""
        for card in injector_cards(INJECTOR_DEVICES_DR022):
            partial = "".join(
                line + "\n"
                for line in DR022_INCLUSIVE.splitlines()
                if not line.startswith(card + " ")
            )
            with self.subTest(card=card):
                self.assertEqual(plc.missing_injector_cards(self._reference(partial), ELEVEN), [card])

    def test_a_partial_transcription_is_not_treated_as_drawn(self) -> None:
        """All the cards or none: a reference carrying only some of them is a
        transcription in progress, and answering "yes, drawn" on it would let
        the guard fire on a cell whose injector is not actually complete."""
        partial = CORE_ONLY.replace(
            ".ends bandgap_core",
            "MMPC1 NC1  NC1  GDRV VDD pfet L=20U  W=1U  m=1\n.ends bandgap_core",
        )
        self.assertFalse(plc.reference_states_injector(self._reference(partial), SIX))

    def test_a_card_name_appearing_only_as_a_substring_does_not_count(self) -> None:
        """`MMNC` must not be matched inside `MMNCX`, and a mention inside a
        comment must not count as a device card -- the match is anchored to
        the start of a line and requires the card's own trailing whitespace."""
        commented = CORE_ONLY.replace(
            ".ends bandgap_core",
            "* MMPC1 MMPC2 MMNS MMNI MMNC QQS MMFL MMFI MMFP MMFN MMNF are not drawn here\n"
            "MMNCX VDD VOUT GDRV VSS nfet L=1U W=4U m=1\n"
            ".ends bandgap_core",
        )
        self.assertFalse(plc.reference_states_injector(self._reference(commented), SIX))


class TestRecordInjectorInventory(unittest.TestCase):
    """The record's own `extract.json` chooses the inventory."""

    def _record(self, pins) -> Path:
        record_dir = Path(tempfile.mkdtemp())
        (record_dir / "extract.json").write_text(extract_json(pins))
        return record_dir

    def test_a_level_flag_record_is_held_to_eleven_devices(self) -> None:
        record_dir = self._record(ELEVEN_DEVICE_PINS)
        self.assertEqual(plc.record_injector_inventory(record_dir, "r"), ELEVEN)

    def test_a_pre_dr022_record_is_held_to_six(self) -> None:
        record_dir = self._record(SIX_DEVICE_PINS)
        self.assertEqual(plc.record_injector_inventory(record_dir, "r"), SIX)

    def test_unnamed_promoted_pins_cannot_select_the_six_device_inventory(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            record = Path(tmp)
            for fields in ({}, {"name": None}, {"name": 0}, {"name": ""}, {"name": "  "}):
                data = json.loads(extract_json(ELEVEN_DEVICE_PINS))
                for net in data["nets"]:
                    if net["name"] in ("FH", "FL"):
                        del net["name"]
                        net.update(fields)
                (record / "extract.json").write_text(json.dumps(data))
                with self.subTest(fields=fields), self.assertRaisesRegex(
                    plc.PostLayoutError, "layout record r: .*promoted pin.*name"
                ):
                    plc.record_injector_inventory(record, "r")

    def test_unordered_pin_entries_are_read_in_pin_order(self) -> None:
        record_dir = self._record(list(reversed(ELEVEN_DEVICE_PINS)))
        nets = json.loads((record_dir / "extract.json").read_text())["nets"]
        for index, net in enumerate(nets):
            net["pin_index"] = len(nets) - 1 - index
        (record_dir / "extract.json").write_text(json.dumps({"nets": nets}))
        self.assertEqual(plc._record_promoted_pins(record_dir, "r"), list(ELEVEN_DEVICE_PINS))

    def test_one_flag_pin_promoted_is_refused_naming_the_record(self) -> None:
        record_dir = self._record(
            tuple(pin for pin in ELEVEN_DEVICE_PINS if pin != "FH")
        )
        with self.assertRaisesRegex(plc.PostLayoutError, "layout record r1: .*malformed"):
            plc.record_injector_inventory(record_dir, "r1")

    def test_a_record_without_extract_json_is_refused_not_guessed(self) -> None:
        record_dir = Path(tempfile.mkdtemp())
        with self.assertRaisesRegex(
            plc.PostLayoutError, "layout record r2: no extract.json"
        ):
            plc.record_injector_inventory(record_dir, "r2")

    def test_an_unreadable_extract_json_is_refused_naming_the_record(self) -> None:
        for text in ("{not json", json.dumps({"device_counts": {}}), json.dumps({"nets": []})):
            record_dir = Path(tempfile.mkdtemp())
            (record_dir / "extract.json").write_text(text)
            with self.subTest(text=text), self.assertRaisesRegex(
                plc.PostLayoutError, "layout record r3:"
            ):
                plc.record_injector_inventory(record_dir, "r3")


class TestRequireLayoutDrawsInjector(unittest.TestCase):
    """The refusal itself, driven through a synthetic `reports/LATEST` tree."""

    RECORD = "20260101-000000-abcdefg"

    def _layout_dir(self, reference_text: str, pins=SIX_DEVICE_PINS) -> Path:
        self.root = Path(tempfile.mkdtemp())
        record = self.root / "reports" / self.RECORD
        record.mkdir(parents=True)
        (record / "reference.spice").write_text(reference_text)
        (record / "extract.json").write_text(extract_json(pins))
        (record / "bandgap_core_routed.gds").write_bytes(b"")
        (self.root / "reports" / "LATEST").write_text(self.RECORD + "\n")
        return self.root

    def _run_against(self, reference_text: str, pins=SIX_DEVICE_PINS):
        saved = plc.LAYOUT_BANDGAP_CORE_DIR
        plc.LAYOUT_BANDGAP_CORE_DIR = self._layout_dir(reference_text, pins)
        try:
            return plc.require_layout_draws_injector("a-startup-bench")
        finally:
            plc.LAYOUT_BANDGAP_CORE_DIR = saved

    def _assert_selection(self, selection) -> None:
        record_dir = self.root / "reports" / self.RECORD
        self.assertEqual(selection.record_id, self.RECORD)
        self.assertEqual(selection.record_dir, record_dir)
        self.assertEqual(selection.gds, record_dir / "bandgap_core_routed.gds")
        self.assertEqual(selection.reference, record_dir / "reference.spice")
        self.assertEqual(selection.reference_source, {"kind": "in-tree"})

    def test_injector_inclusive_layout_is_allowed_through(self) -> None:
        """The pass returns the selection it checked: the record, its GDS and
        the reference the cards were found in, for the runner to extract
        from and cite (issue #869)."""
        self._assert_selection(self._run_against(INJECTOR_INCLUSIVE))

    def test_a_level_flag_layout_is_held_to_the_eleven_devices(self) -> None:
        """A record promoting FL/FH passes with all eleven cards and refuses
        with any one of them missing -- including a reference that is a
        complete six-device transcription, which is what a pre-DR-022
        reference looks like."""
        self._assert_selection(
            self._run_against(DR022_INCLUSIVE, pins=ELEVEN_DEVICE_PINS)
        )
        for card in injector_cards(INJECTOR_DEVICES_DR022):
            partial = "".join(
                line + "\n"
                for line in DR022_INCLUSIVE.splitlines()
                if not line.startswith(card + " ")
            )
            with self.subTest(card=card), self.assertRaises(plc.PostLayoutError) as caught:
                self._run_against(partial, pins=ELEVEN_DEVICE_PINS)
            message = str(caught.exception)
            self.assertIn(card, message)
            self.assertIn("11 devices", message)
        with self.assertRaises(plc.PostLayoutError) as caught:
            self._run_against(INJECTOR_INCLUSIVE, pins=ELEVEN_DEVICE_PINS)
        self.assertIn("MMFL", str(caught.exception))

    def test_core_only_layout_is_refused(self) -> None:
        """The post-#299 hazard: these benches instantiate the core symbol
        alone and expect the extracted body to supply the injector, so a
        core-only layout record would be measured -- and recorded -- as the
        composed cell."""
        with self.assertRaises(plc.PostLayoutError) as caught:
            self._run_against(CORE_ONLY)
        message = str(caught.exception)
        self.assertIn("a-startup-bench", message)
        self.assertIn("#299", message)
        self.assertIn(self.RECORD, message)
        self.assertIn("6 devices", message)

    def test_the_pre_299_guard_is_gone(self) -> None:
        """The two guards are mutually exclusive by construction -- one refuses
        exactly the layout records the other requires -- so leaving both on the
        module invites a bench calling the wrong one and refusing every layout
        record in existence."""
        self.assertFalse(hasattr(plc, "refuse_if_layout_draws_injector"))


if __name__ == "__main__":
    unittest.main()
