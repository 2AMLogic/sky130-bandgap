#!/usr/bin/env python3
"""Unit coverage for scripts/ci/mos_flavour.py (issue #727).

Three jobs, matching the three ways the consolidated gate could fail:

1. **The helper is right on its own.** The census and the scorer are checked
   directly, on netlists small enough to read: the model name is the sixth
   token, unbound and non-MOS cards are not counted, and a single wrong card
   fails twice over (a short polarity AND an unexpected model) while the total
   MOS count still agrees. The committed thin-oxide extraction in
   `layout/tests/fixtures/` is the real-data negative control.
2. **Both consumers delegate.** `gen_bandgap_routed` re-exports the four
   names (pinned by identity); `post_layout_common`'s two public entry
   points route through the shared functions (pinned by patching) while
   keeping their record-scoped `PostLayoutError`.
3. **A copy cannot quietly regrow.** The guard tests fail on any other
   non-test module that `def`s one of the shared functions, binds the wrapper
   table as a dict, assigns its own `X_CARD_MODEL_FIELD`, or repeats the
   census's wrapper-membership test -- the four pieces the two gates used to
   keep in parallel.

Run directly (`python3 scripts/ci/tests/test_mos_flavour.py`) or via
`npm run test:unit`.
"""

from __future__ import annotations

import ast
import re
import sys
import unittest
from importlib import import_module
from pathlib import Path
from unittest import mock

CI_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = CI_DIR.parents[1]

sys.path.insert(0, str(CI_DIR))
import mos_flavour  # noqa: E402
from mos_flavour import (  # noqa: E402
    HVI_MOS_MODELS,
    X_CARD_MODEL_FIELD,
    check_mos_flavour,
    raw_mos_card_counts,
)

#: Trees whose non-test Python is expected to score MOS flavour through
#: `mos_flavour`, and the one module allowed to own the shared gate.
SCANNED_TREES = ("sim", "layout", "scripts")
CANONICAL = "scripts/ci/mos_flavour.py"

#: The committed raw PDK-bound extraction of the original thin-oxide GDS
#: (see `layout/tests/fixtures/README.md`): 19 + 54 `*_01v8` MOS cards and
#: not one 5 V card.
THIN_OXIDE_FIXTURE = "layout/tests/fixtures/20260923-070209-dbd57a9.pdk-extract.spice"

NFET_HVI = "sky130_fd_pr__nfet_g5v0d10v5"
PFET_HVI = "sky130_fd_pr__pfet_g5v0d10v5"
NFET_THIN = "sky130_fd_pr__nfet_01v8"

VERDICT_KEYS = {
    "clean",
    "expected",
    "observed",
    "unexpected_mos_models",
    "mismatches",
}


def _raw_netlist(nfet_hvi: int, pfet_hvi: int, extra: str = "") -> str:
    lines = [f"X$N{i} VSS GDRV VSS VSS {NFET_HVI} L=0.5 W=10" for i in range(nfet_hvi)]
    lines += [f"X$P{i} VDD GDRV VDD VDD {PFET_HVI} L=20 W=30" for i in range(pfet_hvi)]
    lines.append(extra)
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# 1. the helper, on its own
# ---------------------------------------------------------------------------


class RawMosCardCountsTest(unittest.TestCase):
    def test_the_table_names_one_5v_wrapper_per_polarity(self) -> None:
        self.assertEqual(
            HVI_MOS_MODELS, {"nfet": NFET_HVI, "pfet": PFET_HVI}
        )

    def test_the_model_is_the_sixth_token_of_an_x_card(self) -> None:
        """`X<name> d g s b <model> ...` -- 0-based index 5."""
        self.assertEqual(X_CARD_MODEL_FIELD, 5)
        good = f"X$1 VSS GDRV VSS VSS nfet {NFET_HVI}=1\n"
        self.assertEqual(raw_mos_card_counts(good), {})
        self.assertEqual(raw_mos_card_counts("X$1 D G S B\n"), {})

    def test_counts_x_cards_per_wrapper_model(self) -> None:
        text = _raw_netlist(2, 1) + (
            f"x$LOW VSS GDRV VSS VSS {NFET_HVI} L=0.5 W=10\n"
            f"X$T0 VSS GDRV VSS VSS {NFET_THIN} L=0.5 W=10\n"
        )
        self.assertEqual(
            raw_mos_card_counts(text), {NFET_HVI: 3, PFET_HVI: 1, NFET_THIN: 1}
        )

    def test_ignores_every_card_that_is_not_an_x_card(self) -> None:
        text = (
            "M$1 D1 D2 GDRV VSS nfet L=2 W=8\n"
            "R$98 VA VB 2003.8 res_high_po\n"
            "Q$1 (C=VSS,B=VSS,E=VA) sky130_fd_pr__pnp_05v5\n"
            f"* X$9 VSS GDRV VSS VSS {NFET_HVI} L=0.5 W=10\n"
            f"+ {NFET_HVI}\n"
        )
        self.assertEqual(raw_mos_card_counts(text), {})

    def test_resistor_and_pnp_wrappers_are_not_counted(self) -> None:
        """A PDK-bound extraction also emits `X` cards for resistors and
        PNPs; `*fet*` keeps the census MOS-only."""
        counts = raw_mos_card_counts(
            "X$1 VOUT TRIM_A VSS l=5 w=1.05 N=1\n"
            "+ sky130_fd_pr__res_high_po\n"
            "X$2 (C=VSS,B=VSS,E=VA) sky130_fd_pr__pnp_05v5_W0p68L0p68\n"
        )
        self.assertEqual(counts, {})

    def test_empty_text_censuses_to_nothing(self) -> None:
        self.assertEqual(raw_mos_card_counts(""), {})


class CheckMosFlavourTest(unittest.TestCase):
    EXPECTED = {"nfet": 19, "pfet": 54}

    def test_the_verdict_carries_exactly_the_five_recorded_keys(self) -> None:
        verdict = check_mos_flavour(_raw_netlist(19, 54), self.EXPECTED)
        self.assertEqual(set(verdict), VERDICT_KEYS)

    def test_all_fingers_on_the_5v_wrappers_pass(self) -> None:
        verdict = check_mos_flavour(_raw_netlist(19, 54), self.EXPECTED)
        self.assertTrue(verdict["clean"], verdict)
        self.assertEqual(verdict["observed"], {"nfet": 19, "pfet": 54})
        self.assertEqual(verdict["unexpected_mos_models"], {})
        self.assertEqual(verdict["mismatches"], {})

    def test_the_expected_block_is_echoed_as_a_copy(self) -> None:
        verdict = check_mos_flavour(_raw_netlist(19, 54), self.EXPECTED)
        self.assertEqual(verdict["expected"], self.EXPECTED)
        self.assertIsNot(verdict["expected"], self.EXPECTED)

    def test_a_single_wrong_card_fails_twice_over(self) -> None:
        """19 + 54 = 73 MOS cards either way: one nfet on the thin-oxide
        wrapper must leave its polarity one short AND surface as an
        unexpected model -- the hole a total-count check would leave open."""
        text = _raw_netlist(18, 54, f"X$BAD VSS GDRV VSS VSS {NFET_THIN} L=0.5 W=10")
        self.assertEqual(sum(raw_mos_card_counts(text).values()), 73)
        verdict = check_mos_flavour(text, self.EXPECTED)
        self.assertFalse(verdict["clean"])
        self.assertEqual(
            verdict["mismatches"], {"nfet": {"expected": 19, "observed": 18}}
        )
        self.assertEqual(verdict["unexpected_mos_models"], {NFET_THIN: 1})

    def test_a_missing_card_and_an_extra_card_each_fail(self) -> None:
        short = check_mos_flavour(_raw_netlist(18, 54), self.EXPECTED)
        self.assertEqual(
            short["mismatches"], {"nfet": {"expected": 19, "observed": 18}}
        )
        self.assertEqual(short["unexpected_mos_models"], {})
        long = check_mos_flavour(_raw_netlist(20, 54), self.EXPECTED)
        self.assertEqual(
            long["mismatches"], {"nfet": {"expected": 19, "observed": 20}}
        )

    def test_the_committed_thin_oxide_extraction_fails(self) -> None:
        """Real-data negative control: the raw extraction of the layout that
        motivated the gate binds zero 5 V cards."""
        netlist = (REPO_ROOT / THIN_OXIDE_FIXTURE).read_text()
        verdict = check_mos_flavour(netlist, self.EXPECTED)
        self.assertFalse(verdict["clean"])
        self.assertEqual(verdict["observed"], {"nfet": 0, "pfet": 0})
        self.assertEqual(
            verdict["unexpected_mos_models"],
            {"sky130_fd_pr__nfet_01v8": 19, "sky130_fd_pr__pfet_01v8": 54},
        )
        self.assertEqual(
            verdict["mismatches"],
            {
                "nfet": {"expected": 19, "observed": 0},
                "pfet": {"expected": 54, "observed": 0},
            },
        )


# ---------------------------------------------------------------------------
# 2. both consumers delegate to the one implementation
# ---------------------------------------------------------------------------


class LayoutConsumerDelegatesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        sys.path.insert(0, str(REPO_ROOT / "layout" / "bin"))
        cls.gen = import_module("gen_bandgap_routed")

    def test_reexports_the_shared_table_and_field(self) -> None:
        self.assertIs(self.gen.HVI_MOS_MODELS, HVI_MOS_MODELS)
        self.assertEqual(self.gen.X_CARD_MODEL_FIELD, X_CARD_MODEL_FIELD)

    def test_reexports_the_shared_census_and_scorer(self) -> None:
        self.assertIs(self.gen.raw_mos_card_counts, raw_mos_card_counts)
        self.assertIs(self.gen.check_mos_flavour, check_mos_flavour)


class SimConsumerDelegatesTest(unittest.TestCase):
    EXPECTED = {"nfet": 19, "pfet": 54}
    RECORD_ID = "20260101-000000-abcdefg"

    @classmethod
    def setUpClass(cls) -> None:
        sys.path.insert(0, str(REPO_ROOT / "sim" / "bin"))
        cls.plc = import_module("post_layout_common")

    def test_the_private_copies_are_gone(self) -> None:
        for name in ("_HVI_MOS_WRAPPER_MODELS", "_X_CARD_MODEL_FIELD"):
            self.assertFalse(hasattr(self.plc, name), name)

    def test_the_census_routes_through_the_shared_census(self) -> None:
        sentinel = {NFET_HVI: 1}
        with mock.patch.object(
            self.plc, "raw_mos_card_counts", return_value=sentinel
        ) as shared:
            self.assertIs(self.plc.bound_mos_wrapper_census("X text"), sentinel)
        shared.assert_called_once_with("X text")

    def test_the_gate_routes_through_the_shared_scorer(self) -> None:
        verdict = {"clean": True}
        with mock.patch.object(
            self.plc, "check_mos_flavour", return_value=verdict
        ) as shared:
            self.assertIs(
                self.plc.check_parasitics_mos_flavour(
                    "X text", self.EXPECTED, self.RECORD_ID
                ),
                verdict,
            )
        shared.assert_called_once_with("X text", self.EXPECTED)

    def test_an_unclean_verdict_raises_the_record_scoped_error(self) -> None:
        verdict = {
            "clean": False,
            "expected": self.EXPECTED,
            "observed": {"nfet": 18, "pfet": 54},
            "unexpected_mos_models": {NFET_THIN: 1},
            "mismatches": {"nfet": {"expected": 19, "observed": 18}},
        }
        with mock.patch.object(self.plc, "check_mos_flavour", return_value=verdict):
            with self.assertRaises(self.plc.PostLayoutError) as caught:
                self.plc.check_parasitics_mos_flavour(
                    "X text", self.EXPECTED, self.RECORD_ID
                )
        message = str(caught.exception)
        self.assertIn(self.RECORD_ID, message)
        self.assertIn("flavour.json", message)
        self.assertIn(f"unexpected wrapper models {{{NFET_THIN!r}: 1}}", message)

    def test_the_public_verdict_is_the_shared_verdict(self) -> None:
        text = _raw_netlist(19, 54)
        self.assertEqual(
            self.plc.bound_mos_wrapper_census(text), raw_mos_card_counts(text)
        )
        self.assertEqual(
            self.plc.check_parasitics_mos_flavour(text, self.EXPECTED, self.RECORD_ID),
            check_mos_flavour(text, self.EXPECTED),
        )


# ---------------------------------------------------------------------------
# 3. the copies cannot regrow
# ---------------------------------------------------------------------------


def tracked_python() -> list[Path]:
    """Non-test `.py` files under the scanned trees (the tree, not git: offline)."""
    out: list[Path] = []
    for tree in SCANNED_TREES:
        for p in sorted((REPO_ROOT / tree).rglob("*.py")):
            rel = p.relative_to(REPO_ROOT).as_posix()
            if "/tests/" in f"/{rel}" or p.name.startswith("test_"):
                continue
            if "/.venv/" in f"/{rel}":
                continue
            out.append(p)
    return out


#: The names only `mos_flavour` may bind, with or without a private underscore.
GUARDED_DEFS = re.compile(r"_?(?:raw_mos_card_counts|check_mos_flavour)")
GUARDED_FIELD = re.compile(r"_?X_CARD_MODEL_FIELD")

#: The census's wrapper-membership test -- the one line a hand-rolled copy of
#: the parser would carry verbatim.
CENSUS_IDIOM = '"sky130_fd_pr__" in'


def shared_gate_bindings(source: str) -> dict[str, list[int]]:
    """Line numbers where `source` binds a piece of the shared gate."""
    found: dict[str, list[int]] = {"def": [], "table": [], "field": [], "idiom": []}
    wrapper_models = set(HVI_MOS_MODELS.values())
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if GUARDED_DEFS.fullmatch(node.name):
                found["def"].append(node.lineno)
        elif isinstance(node, ast.Dict):
            values = {
                v.value
                for v in node.values
                if isinstance(v, ast.Constant) and isinstance(v.value, str)
            }
            if wrapper_models <= values:
                found["table"].append(node.lineno)
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if any(
                isinstance(t, ast.Name) and GUARDED_FIELD.fullmatch(t.id)
                for t in targets
            ):
                found["field"].append(node.lineno)
    for lineno, line in enumerate(source.splitlines(), start=1):
        if CENSUS_IDIOM in line:
            found["idiom"].append(lineno)
    return found


def offenders(kind: str) -> list[str]:
    out: list[str] = []
    for path in tracked_python():
        rel = path.relative_to(REPO_ROOT).as_posix()
        if rel == CANONICAL:
            continue
        lines = shared_gate_bindings(path.read_text())[kind]
        out += [f"{rel}:{lineno}" for lineno in lines]
    return out


class SharedGateCannotRegrowTest(unittest.TestCase):
    def test_the_guard_recognises_the_canonical_bindings(self) -> None:
        found = shared_gate_bindings((REPO_ROOT / CANONICAL).read_text())
        self.assertEqual(len(found["def"]), 2, found)
        self.assertEqual(len(found["table"]), 1, found)
        self.assertEqual(len(found["field"]), 1, found)
        self.assertEqual(len(found["idiom"]), 1, found)

    def test_the_guard_spots_a_regrown_copy_under_any_name(self) -> None:
        regrown = (
            f"_WRAPPER_TABLE = {HVI_MOS_MODELS!r}\n"
            "_X_CARD_MODEL_FIELD = 5\n"
            "def _census(netlist_text):\n"
            f'    return 1 if {CENSUS_IDIOM} netlist_text else 0\n'
            "def check_mos_flavour(netlist_text, expected):\n"
            "    return {}\n"
            "X_CARD_MODEL_FIELD: int = 5\n"
        )
        found = shared_gate_bindings(regrown)
        self.assertEqual(found["def"], [5], found)
        self.assertEqual(found["table"], [1], found)
        self.assertEqual(found["field"], [2, 7], found)
        self.assertEqual(found["idiom"], [4], found)

    def test_the_guard_leaves_an_aliased_reexport_alone(self) -> None:
        """`from mos_flavour import X_CARD_MODEL_FIELD` is not a binding of a
        copy; only an in-tree assignment or `def` is."""
        consumer = (
            "from mos_flavour import (\n"
            "    HVI_MOS_MODELS,\n"
            "    X_CARD_MODEL_FIELD,\n"
            "    check_mos_flavour,\n"
            ")\n"
            "def check_parasitics_mos_flavour(pex_text, expected):\n"
            "    return check_mos_flavour(pex_text, expected)\n"
        )
        self.assertEqual(
            shared_gate_bindings(consumer),
            {"def": [], "table": [], "field": [], "idiom": []},
        )

    def test_no_other_module_defines_the_shared_functions(self) -> None:
        found = offenders("def")
        self.assertEqual(
            found,
            [],
            "these redefine a function that scripts/ci/mos_flavour.py owns "
            "(issue #727 consolidated the layout and post-layout copies); "
            "import it instead:\n  " + "\n  ".join(found),
        )

    def test_the_wrapper_model_table_is_confined(self) -> None:
        """A dict carrying both wrapper names under any variable name. The
        tuple-of-pairs rendering copy in `layout/bin/routed_record.py` is
        presentation-only and tracked separately (#731)."""
        found = offenders("table")
        self.assertEqual(
            found,
            [],
            "these bind a dict carrying the whole 5 V MOS wrapper table outside "
            "scripts/ci/mos_flavour.py; import HVI_MOS_MODELS instead:\n  "
            + "\n  ".join(found),
        )

    def test_the_x_card_field_index_is_confined(self) -> None:
        found = offenders("field")
        self.assertEqual(
            found,
            [],
            "these assign their own X_CARD_MODEL_FIELD outside "
            "scripts/ci/mos_flavour.py; import it instead:\n  " + "\n  ".join(found),
        )

    def test_the_census_idiom_is_confined(self) -> None:
        found = offenders("idiom")
        self.assertEqual(
            found,
            [],
            "these repeat the MOS wrapper-membership test outside "
            "scripts/ci/mos_flavour.py -- a hand-rolled copy of the census; "
            "import raw_mos_card_counts instead:\n  " + "\n  ".join(found),
        )


if __name__ == "__main__":
    unittest.main()
