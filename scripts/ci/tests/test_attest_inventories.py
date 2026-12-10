#!/usr/bin/env python3
"""Negative controls for the T1 item 1/2/9/10 attestations (issue #387).

The committed tree always passes these checks, so the proof that editing an
inventoried file makes CI fail has to live here: each test copies the files the
attestations read into a temp tree, mutates one, and requires the check to
fail naming the right thing. Also covers the design-netlist freshness lock.

Run directly (`python3 scripts/ci/tests/test_attest_inventories.py`) or via
`npm run test:unit`.
"""

from __future__ import annotations

import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

CI_DIR = Path(__file__).resolve().parents[1]
REAL_ROOT = CI_DIR.parents[1]

sys.path.insert(0, str(CI_DIR))
from script_module import load_script_module  # noqa: E402


def load(name: str):
    return load_script_module(CI_DIR / f"{name}.py", name)


attest = load("attest_inventories")
netlists = load("design_netlists")
pins = load("check_signoff_pins")


PDK_COMMIT = "f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7"


def copy_inputs(dest: Path) -> None:
    """Copy exactly what the attestation scripts read (no sim records, no layout)."""
    shutil.copytree(REAL_ROOT / "design", dest / "design")
    shutil.copytree(REAL_ROOT / "signoff", dest / "signoff")
    shutil.copytree(
        REAL_ROOT / "sim", dest / "sim",
        ignore=shutil.ignore_patterns("records", "netlist-snapshots", "corners", "parasitics-snapshot", "build", "__pycache__"),
    )
    (dest / "scripts" / "ci").mkdir(parents=True)
    for name in ("check_signoff_freshness.py", "design_netlists.py", "mos_flavour.py", "artifact_store.py"):
        shutil.copy(CI_DIR / name, dest / "scripts" / "ci" / name)
    (dest / ".github" / "workflows").mkdir(parents=True)
    for name in ("ci.yml", "pdk-smoke.yml"):
        shutil.copy(REAL_ROOT / ".github/workflows" / name, dest / ".github/workflows" / name)
    for name in ("README.md", "LICENSE", "package.json"):
        shutil.copy(REAL_ROOT / name, dest / name)
    gds = dest / attest.ROUTED_GDS
    gds.parent.mkdir(parents=True)
    shutil.copy(REAL_ROOT / attest.ROUTED_GDS, gds)


class AttestTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        copy_inputs(self.root)
        saved = (attest.REPO_ROOT, attest.ATTEST, attest.MANIFEST, attest.PINNED_INPUTS)
        attest.REPO_ROOT = self.root
        attest.ATTEST = self.root / "signoff" / "attest"
        attest.MANIFEST = self.root / "signoff" / "block-manifest.json"
        attest.PINNED_INPUTS = self.root / "signoff" / "pinned-inputs.json"
        saved_nl = (netlists.REPO_ROOT, netlists.DESIGN, netlists.NETLIST_DIR, netlists.LOCK)
        netlists.REPO_ROOT = self.root
        netlists.DESIGN = self.root / "design"
        netlists.NETLIST_DIR = self.root / "design" / "netlist"
        netlists.LOCK = netlists.NETLIST_DIR / "netlist.lock.json"
        saved_pins = (pins.REPO_ROOT, pins.MANIFEST, pins.PINNED_INPUTS)
        pins.REPO_ROOT = self.root
        pins.MANIFEST = attest.MANIFEST
        pins.PINNED_INPUTS = attest.PINNED_INPUTS

        def restore() -> None:
            attest.REPO_ROOT, attest.ATTEST, attest.MANIFEST, attest.PINNED_INPUTS = saved
            netlists.REPO_ROOT, netlists.DESIGN, netlists.NETLIST_DIR, netlists.LOCK = saved_nl
            pins.REPO_ROOT, pins.MANIFEST, pins.PINNED_INPUTS = saved_pins

        self.addCleanup(restore)

    def run_attest(self) -> tuple[int, str]:
        err = io.StringIO()
        with redirect_stdout(io.StringIO()), redirect_stderr(err):
            import sys

            argv, sys.argv = sys.argv, ["attest_inventories.py"]
            try:
                code = attest.main()
            finally:
                sys.argv = argv
        return code, err.getvalue()

    def run_pins(self) -> tuple[int, str]:
        err = io.StringIO()
        with redirect_stdout(io.StringIO()), redirect_stderr(err):
            code = pins.main()
        return code, err.getvalue()

    def run_lock(self) -> tuple[int, str]:
        err = io.StringIO()
        with redirect_stdout(io.StringIO()), redirect_stderr(err):
            code = netlists.check_lock()
        return code, err.getvalue()


class CommittedStateTest(AttestTestCase):
    def test_committed_tree_passes_every_check(self) -> None:
        self.assertEqual(self.run_attest()[0], 0)
        self.assertEqual(self.run_lock()[0], 0)
        # The temp tree omits the DRC/ERC/sim artifacts of the other items, so
        # the pin check as a whole fails here; only items 1/2/9/10 must be clean.
        _, err = self.run_pins()
        for item in ("1", "2", "9", "10"):
            self.assertNotIn(f"item {item}:", err)


class SchematicsListTest(unittest.TestCase):
    """The item-1 cell list is the netlist generator's own tuple (issue #885):
    one object, not a hand-mirrored copy, so a cell added to design_netlists
    cannot be left out of the item-1 inventory silently."""

    def test_item_1_inventory_iterates_the_netlist_generators_tuple(self) -> None:
        self.assertIs(attest.SCHEMATICS, netlists.SCHEMATICS)


class UntrackedStateTest(AttestTestCase):
    """The inventory is a function of tracked files, not of local scratch dirs."""

    def setUp(self) -> None:
        super().setUp()
        git = ["git", "-C", str(self.root)]
        subprocess.run([*git, "init", "-q"], check=True)
        subprocess.run([*git, "add", "-A"], check=True)

    def test_untracked_sim_directory_does_not_change_the_inventory(self) -> None:
        self.assertEqual(self.run_attest()[0], 0)
        (self.root / "sim" / "build").mkdir()
        (self.root / "sim" / "build" / "scratch.spice").write_text("* scratch\n")
        (self.root / "sim" / "untracked-bench").mkdir()
        (self.root / "sim" / "untracked-bench" / "experiment.json").write_text("{}\n")
        code, err = self.run_attest()
        self.assertEqual(code, 0, err)

    def test_tracking_a_new_testbench_directory_still_fails(self) -> None:
        new = self.root / "sim" / "brand-new-bench"
        new.mkdir()
        (new / "experiment.json").write_text("{}\n")
        subprocess.run(["git", "-C", str(self.root), "add", "-A"], check=True)
        code, err = self.run_attest()
        self.assertEqual(code, 1)
        self.assertIn("testbench-inventory.json: stale", err)

    def test_untracked_bin_module_and_pycache_do_not_change_the_inventory(self) -> None:
        self.assertEqual(self.run_attest()[0], 0)
        (self.root / "sim" / "bin" / "scratch_module.py").write_text("# scratch\n")
        pycache = self.root / "sim" / "bin" / "__pycache__"
        pycache.mkdir(exist_ok=True)
        (pycache / "sim_common.cpython-311.pyc").write_bytes(b"\x00")
        code, err = self.run_attest()
        self.assertEqual(code, 0, err)


class HarnessScopeTest(AttestTestCase):
    """The item-9 harness list is every sim/bin/*.py module, derived (issue
    #602), plus the shared helpers under scripts/ci/ that sim/bin imports."""

    def test_every_bin_module_is_inventoried_as_harness(self) -> None:
        roles = {e["path"]: e["role"] for e in attest.testbench_inventory()["harness"]}
        for module in (self.root / "sim" / "bin").glob("*.py"):
            path = module.relative_to(self.root).as_posix()
            self.assertEqual(roles.pop(path, None), "harness", path)
        self.assertEqual(
            roles,
            {
                "sim/pdk.json": "pdk-pin",
                "sim/spiceinit": "harness",
                "scripts/ci/mos_flavour.py": "harness",
                "scripts/ci/artifact_store.py": "harness",
            },
        )

    def test_editing_the_shared_mos_helper_fails(self) -> None:
        # Only the helper changes: the consumer sim/bin/post_layout_spice.py
        # (issue #816; post_layout_common.py before it) is untouched, yet the
        # item-9 inventory must report stale evidence.
        helper = self.root / "scripts" / "ci" / "mos_flavour.py"
        original = helper.read_text()
        helper.write_text(original + "\n# edited\n")
        code, err = self.run_attest()
        helper.write_text(original)
        self.assertEqual(code, 1)
        self.assertIn("testbench-inventory.json: stale", err)

    def test_editing_the_shared_artifact_store_publisher_fails(self) -> None:
        # Only the publisher changes: every sim/bin module that publishes
        # through it (issue #848) is untouched, yet the item-9 inventory must
        # report stale evidence.
        helper = self.root / "scripts" / "ci" / "artifact_store.py"
        original = helper.read_text()
        helper.write_text(original + "\n# edited\n")
        code, err = self.run_attest()
        helper.write_text(original)
        self.assertEqual(code, 1)
        self.assertIn("testbench-inventory.json: stale", err)

    def test_editing_a_shared_bin_module_fails(self) -> None:
        for name in ("batch_sim.py", "post_layout_common.py", "post_layout_spice.py", "injector_common.py"):
            with self.subTest(name=name):
                module = self.root / "sim" / "bin" / name
                original = module.read_text()
                module.write_text(original + "\n# edited\n")
                code, err = self.run_attest()
                module.write_text(original)
                self.assertEqual(code, 1)
                self.assertIn("testbench-inventory.json: stale", err)


class NegativeControlTest(AttestTestCase):
    def test_editing_a_schematic_fails_attest_and_netlist_lock(self) -> None:
        sch = self.root / "design" / "error_amp.sch"
        sch.write_text(sch.read_text() + "\n* edited\n")
        code, err = self.run_attest()
        self.assertEqual(code, 1)
        self.assertIn("design-sources.inventory.json: stale", err)
        code, err = self.run_lock()
        self.assertEqual(code, 1)
        self.assertIn("design/error_amp.sch changed", err)

    def test_regenerating_attestation_alone_does_not_hide_a_stale_netlist(self) -> None:
        sch = self.root / "design" / "error_amp.sch"
        sch.write_text(sch.read_text() + "\n* edited\n")
        attest.sys.argv = ["attest_inventories.py", "--write"]
        try:
            with redirect_stdout(io.StringIO()):
                attest.main()
        finally:
            attest.sys.argv = ["attest_inventories.py"]
        self.assertEqual(self.run_attest()[0], 0)
        self.assertEqual(self.run_lock()[0], 1)

    def test_editing_a_netlist_by_hand_fails_the_lock(self) -> None:
        net = self.root / "design" / "netlist" / "bandgap_core.spice"
        net.write_text(net.read_text() + "* hand edit\n")
        self.assertEqual(self.run_lock()[0], 1)

    def test_editing_a_testbench_fails(self) -> None:
        bench = next((self.root / "sim").glob("*/testbench/*.sch"))
        bench.write_text(bench.read_text() + "\n* edited\n")
        code, err = self.run_attest()
        self.assertEqual(code, 1)
        self.assertIn("testbench-inventory.json: stale", err)

    def test_adding_a_testbench_directory_fails(self) -> None:
        new = self.root / "sim" / "brand-new-bench"
        new.mkdir()
        (new / "experiment.json").write_text("{}\n")
        code, err = self.run_attest()
        self.assertEqual(code, 1)
        self.assertIn("testbench-inventory.json: stale", err)

    def test_editing_pdk_pin_fails(self) -> None:
        pdk = self.root / "sim" / "pdk.json"
        pdk.write_text(pdk.read_text().replace(PDK_COMMIT, "0" * 40))
        self.assertEqual(self.run_attest()[0], 1)

    def test_editing_ci_workflow_or_readme_fails(self) -> None:
        for name in (".github/workflows/ci.yml", ".github/workflows/pdk-smoke.yml", "README.md"):
            with self.subTest(name=name):
                path = self.root / name
                original = path.read_text()
                path.write_text(original + "\n# edited\n")
                code, err = self.run_attest()
                self.assertEqual(code, 1)
                self.assertIn("repo-hygiene.inventory.json: stale", err)
                path.write_text(original)

    def test_removing_the_pdk_smoke_workflow_fails_loudly(self) -> None:
        workflow = self.root / ".github" / "workflows" / "pdk-smoke.yml"
        workflow.unlink()
        with self.assertRaises(FileNotFoundError) as caught:
            self.run_attest()
        self.assertIn(".github/workflows/pdk-smoke.yml", str(caught.exception))

    def test_editing_the_routed_gds_fails_the_pin_check(self) -> None:
        gds = self.root / attest.ROUTED_GDS
        gds.write_bytes(gds.read_bytes() + b"\0")
        code, err = self.run_pins()
        self.assertEqual(code, 1)
        self.assertIn("item 2", err)

    def test_editing_an_inventory_by_hand_fails_the_pin_check(self) -> None:
        inv = self.root / "signoff" / "attest" / "repo-hygiene.inventory.json"
        inv.write_text(inv.read_text() + " ")
        code, err = self.run_pins()
        self.assertEqual(code, 1)
        self.assertIn("item 10", err)


class NetlistNormalizeTest(unittest.TestCase):
    """normalize() rewrites every `** sch_path:` / `** sym_path:` line, not just line 0.

    xschem stamps the absolute path of every schematic it expands, including
    the subcircuits reached through a symbol, so a netlist committed from one
    checkout fails --check-regen on every other checkout unless each of those
    lines is made repo-relative (issue #790).
    """

    PATH_PREFIXES = ("** sch_path: ", "** sym_path: ")

    HIERARCHICAL = (
        "** sch_path: {root}/design/bandgap_core.sch\n"
        "**.subckt bandgap_core VOUT GDRV VDD VSS\n"
        "* expanding   symbol:  design/error_amp.sym # of pins=6\n"
        "** sym_path: {root}/design/error_amp.sym\n"
        "** sch_path: {root}/design/error_amp.sch\n"
        ".subckt error_amp VINP VINN AOUT ITAIL VDD VSS\n"
        ".ends\n"
        ".end\n"
    )

    def test_hierarchical_paths_are_identical_across_checkout_roots(self) -> None:
        outputs = {
            netlists.normalize(
                self.HIERARCHICAL.format(root=root), "bandgap_core", repo_root=Path(root)
            )
            for root in ("/checkout-a/sky130-bandgap", "/checkout-b/sky130-bandgap")
        }
        self.assertEqual(len(outputs), 1)
        (text,) = outputs
        self.assertEqual(
            text.splitlines()[0:1] + text.splitlines()[3:5],
            [
                "** sch_path: design/bandgap_core.sch",
                "** sym_path: design/error_amp.sym",
                "** sch_path: design/error_amp.sch",
            ],
        )
        self.assertNotIn("/checkout-", text)

    def test_already_relative_hierarchical_paths_pass_through(self) -> None:
        text = self.HIERARCHICAL.format(root="/checkout-a/sky130-bandgap")
        relative = text.replace("/checkout-a/sky130-bandgap/", "")
        self.assertEqual(
            netlists.normalize(relative, "bandgap_core", repo_root=Path("/checkout-a/sky130-bandgap")),
            relative,
        )

    def test_absolute_path_outside_the_checkout_is_rejected(self) -> None:
        for prefix in self.PATH_PREFIXES:
            with self.subTest(prefix=prefix):
                text = self.HIERARCHICAL.format(root="/checkout-a/sky130-bandgap").replace(
                    f"{prefix}/checkout-a/sky130-bandgap/design/error_amp",
                    f"{prefix}/elsewhere/design/error_amp",
                )
                with self.assertRaises(ValueError) as caught:
                    netlists.normalize(text, "bandgap_core", repo_root=Path("/checkout-a/sky130-bandgap"))
                self.assertIn("absolute", str(caught.exception))
                self.assertIn("error_amp", str(caught.exception))

    def test_committed_netlists_carry_no_absolute_paths(self) -> None:
        for path in sorted((REAL_ROOT / "design" / "netlist").glob("*.spice")):
            for number, line in enumerate(path.read_text().splitlines(), start=1):
                for prefix in self.PATH_PREFIXES:
                    if line.startswith(prefix):
                        self.assertFalse(
                            os.path.isabs(line[len(prefix):]), f"{path.name}:{number}: {line}"
                        )

    def test_strips_leading_klt_netlist_inputs_comment(self) -> None:
        root = Path("/checkout-a/sky130-bandgap")
        without_inputs = self.HIERARCHICAL.format(root=root)
        with_inputs = (
            '** klt-netlist-inputs: {"pdk_variant": "sky130A", "rcfile": "xschemrc", "xschem_version": "3.4.7"}\n'
            + without_inputs
        )
        self.assertEqual(
            netlists.normalize(with_inputs, "bandgap_core", repo_root=root),
            netlists.normalize(without_inputs, "bandgap_core", repo_root=root),
        )


if __name__ == "__main__":
    unittest.main()
