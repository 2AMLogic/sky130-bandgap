#!/usr/bin/env python3
"""Import-graph guard for `layout/bin`'s routed-flow modules (issues #781,
#799, #818, #847, #860) and for the `layout/bin` <-> `sim/bin` boundary (#848).

The routed flow is layered, and the layering is what keeps each module
importable (and unit-testable without `klt` or a PDK) on its own:

                          +-> bandgap_blocks --------------------------------------------+
                          +-> hv_legality -----------------------------------------------+
                          +-> routed_gates ----------------------------------------------+
    layout_common --------+-> routed_record ---------------------------------------------+-> gen_bandgap_routed
                          +-> bus_routing -> intra_block_bussing -> inter_block_routing -+

Arrows run left-to-right in layer order (lower to higher), not just
nearest-neighbor edges: each module imports only from lower layers along
its branch (and `layout_common`), never from a layer to its right or from
a sibling branch. In particular, `inter_block_routing` imports both
`intra_block_bussing` and primitives directly from `bus_routing`.

Issue #384 stated that acyclic invariant in `layout_common.py` after
breaking the `gen_bandgap_routed <-> bus_routing` cycle, but the other
half of it was still violated: `routed_record.py` imported 18 symbols back
from `gen_bandgap_routed.py`, so `gen_bandgap_routed.main()` had to defer
its own `from routed_record import render_record` into the function body
and alias `__main__` under the module's name to stop the back-import
executing the file a second time. Issue #781 moved those symbols to their
owners and promoted the deferred import to module level. Issue #799 split
the verification gates out the same way, into `routed_gates.py`, which
sits beside the routing chain: the generator imports both, and neither
imports the other or the generator.

Issue #818 closed the two remaining cross-cutting edges. `routed_record.py`
read `MOS_HALVES` and `trim_tap_port` -- pure schematic-to-port declarations
with no routing in them -- out of the router, and so loaded all of
`bus_routing.py` for two names; they now live in `layout_common.py` and
`routed_record.py` imports no router at all. And the inter-block netlist,
per-net router, rip-up repair and order-search overlay moved out of
`bus_routing.py` into `inter_block_routing.py`, one layer above the
hop/channel/chain primitives in `bus_routing.py` that it calls -- so
`bus_routing.py` stays importable (and unit-testable, `test_met2_escape.py`)
without the netlist layer.

Issue #847 finished the routing chain. `bus_routing.py` still held two
layers, with the device bussing split around the router: the res/bjt/mos
generators at its top and the `_draw_intra_block_busses` dispatch at its
bottom. Both are now `intra_block_bussing.py`, between the two: it imports
`_connect`, `_connect_path` and `_draw_guarded` from `bus_routing` and
nothing from the layer above it, while `inter_block_routing.py` imports
device bussing (`RES_LANE_OFFSET_UM`, `_draw_intra_block_busses`,
`_ports_by_name`) from `intra_block_bussing` and primitives directly from
`bus_routing` (`_chain_orders`, `_draw_chain`, `free_channels`). All edges
among the three run upward in the `bus_routing` -> `intra_block_bussing` ->
`inter_block_routing` layer order, so each stays importable without the
layers above it.

Issue #848 closed the last cross-tree edge. `publish_layout_evidence.py`
(issue #426) imported `sim_common` out of `sim/bin` to reach the
artifact-store publisher, so the layout flow loaded the whole sim harness for
three names -- the one `layout/bin` -> `sim/bin` import left after #538, #555
and #727 made `scripts/ci/` the home for helpers both trees use. The
publisher now lives in `scripts/ci/artifact_store.py`, and
`CrossTreeBoundaryTest` holds the line: an AST scan of every `layout/bin/*.py`
for an import of any `sim/bin/*.py` module, plus a fresh-interpreter check
that importing `publish_layout_evidence` loads none of them.

Issue #860 separated the physical 5 V thick-oxide GDS legality overlay,
HV source-deck DRC runner and merged-n-well supply/tie ERC runner out of
`routed_gates.py` into `hv_legality.py`, and moved the shared layout-venv
subprocess wrapper `run_venv_script()` into `layout_common.py`. `hv_legality`
and `routed_gates` are independent siblings directly above `layout_common`:
neither imports the other, and importing `routed_gates` no longer pulls in
`met1_bus` or `erc_supply_record`.

The check is AST-based over the source files, so it needs no `klt` install,
and it walks every import statement at any depth -- a deferred import inside
a function, the shape the cycle hid behind, is found and flagged as
not-top-level. A second, runtime check imports `bandgap_blocks`,
`hv_legality`, `routed_record`, `routed_gates`, `bus_routing` and
`intra_block_bussing` each in a fresh interpreter and asserts the generator
and every sibling or routing module above each were never loaded as a side
effect.

Standard library only (`unittest`), matching every other test under
`layout/tests/`. Run directly, or via:

    npm run test:unit
    python3 -m unittest discover --start-directory layout/tests
"""

from __future__ import annotations

import ast
import subprocess
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
BIN_DIR = REPO_ROOT / "layout" / "bin"

#: Each module may import only from earlier layers. The block specification,
#: HV legality layer, gates, renderer, and the bus_routing ->
#: intra_block_bussing -> inter_block_routing chain are siblings. The leaf
#: helpers these import (`met1_bus`, `erc_supply_record`, `mos_flavour`,
#: `content_hash`) sit outside the table: none of them imports anything in
#: it except `met1_bus`'s `layout_common`.
LAYERS = (
    "layout_common",
    "bandgap_blocks",
    "hv_legality",
    "routed_gates",
    "routed_record",
    "bus_routing",
    "intra_block_bussing",
    "inter_block_routing",
    "gen_bandgap_routed",
)

#: The three modules that route: the guarded hop/channel/chain primitives,
#: the per-device intra-block bussing above them (issue #847), and the
#: inter-block netlist / repair / order-search layer on top.
ROUTER_MODULES = ("bus_routing", "intra_block_bussing", "inter_block_routing")

#: The pure schematic-to-port declarations `routed_record.py` and the router
#: modules read. They carry no routing logic, so they belong to the bottom
#: layer; where they live is what lets `routed_record.py` stop importing the
#: router (issue #818).
SHARED_PORT_DECLARATIONS = ("MOS_HALVES", "trim_tap_port")


def sim_bin_module_names() -> tuple[str, ...]:
    """Every module name a `layout/bin/*.py` file could import out of
    `sim/bin`: the sim harness's own module stems, derived from the tree so a
    new harness module is covered without editing this test."""
    return tuple(sorted(p.stem for p in (REPO_ROOT / "sim" / "bin").glob("*.py")))


def imports_of(module: str) -> list[tuple[str, int, bool]]:
    """Every import in `layout/bin/<module>.py` as `(module, line, top_level)`.

    `top_level` is whether the statement sits directly in the module body
    rather than inside a function; the name is the imported module's first
    component, so `from x.y import z` reports `x`.
    """
    tree = ast.parse((BIN_DIR / f"{module}.py").read_text(encoding="utf-8"))
    top_level_ids = {id(node) for node in tree.body}
    found: list[tuple[str, int, bool]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                name = alias.name.split(".")[0]
                found.append((name, node.lineno, id(node) in top_level_ids))
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            name = node.module.split(".")[0]
            found.append((name, node.lineno, id(node) in top_level_ids))
    return found


def top_level_definitions(module: str) -> set[str]:
    """Names bound directly in `layout/bin/<module>.py`'s module body by an
    assignment, an annotated assignment, a def or a class -- imports aside."""
    tree = ast.parse((BIN_DIR / f"{module}.py").read_text(encoding="utf-8"))
    names: set[str] = set()
    for node in tree.body:
        if isinstance(node, ast.Assign):
            names.update(t.id for t in node.targets if isinstance(t, ast.Name))
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names.add(node.target.id)
        elif isinstance(node, (ast.FunctionDef, ast.ClassDef)):
            names.add(node.name)
    return names


def names_imported_from(module: str, source: str) -> set[str]:
    """The names in `layout/bin/<module>.py`'s top-level
    `from <source> import ...` statements."""
    tree = ast.parse((BIN_DIR / f"{module}.py").read_text(encoding="utf-8"))
    return {
        alias.name
        for node in tree.body
        if isinstance(node, ast.ImportFrom) and node.module == source
        for alias in node.names
    }


def assert_imports_alone_without(
    case: unittest.TestCase, module: str, forbidden: tuple[str, ...]
) -> None:
    """Runtime half of an invariant: a fresh interpreter importing `module`
    from `layout/bin` must load none of `forbidden` as a side effect. The
    source scans see what the files say; this sees what the import machinery
    actually did."""
    code = (
        "import sys; "
        f"sys.path.insert(0, {str(BIN_DIR)!r}); "
        f"import {module}; "
        f"loaded = [m for m in {forbidden!r} if m in sys.modules]; "
        "sys.exit(1 if loaded else 0)"
    )
    proc = subprocess.run(
        [sys.executable, "-B", "-c", code], capture_output=True, text=True
    )
    case.assertEqual(
        proc.returncode,
        0,
        f"importing {module} pulled in a module it must not load:\n"
        + proc.stdout
        + proc.stderr,
    )


class LayeredImportGraphTest(unittest.TestCase):
    def test_each_layer_imports_only_from_layers_below_it(self) -> None:
        """The acyclic invariant, one subTest per module: any edge to a
        module at or above its own layer is a cycle-in-waiting, and a module
        importing at its own level (a sibling back-edge) is the shape #781
        removed."""
        for index, module in enumerate(LAYERS):
            allowed = set(LAYERS[:index])
            with self.subTest(module=module, allowed=sorted(allowed)):
                bad = [
                    (name, line)
                    for name, line, _ in imports_of(module)
                    if name in LAYERS and name not in allowed
                ]
                self.assertEqual(
                    bad,
                    [],
                    f"{module}.py imports outside its layer: {bad} "
                    f"(allowed: {sorted(allowed) or 'nothing'})",
                )

    def test_routed_record_does_not_import_gen_bandgap_routed(self) -> None:
        """The specific back-edge #781 removed, named on its own so a
        regression reads as that and not as an anonymous layer violation."""
        edges = [
            line
            for name, line, _ in imports_of("routed_record")
            if name == "gen_bandgap_routed"
        ]
        self.assertEqual(edges, [], "routed_record.py imports gen_bandgap_routed")

    def test_routed_record_imports_neither_router_module(self) -> None:
        """The edge #818 removed, named on its own for the same reason:
        `routed_record.py` used to read two port declarations out of
        `bus_routing.py`, which put the whole router below the record
        renderer."""
        edges = sorted(
            {name for name, _, _ in imports_of("routed_record")}
            & set(ROUTER_MODULES)
        )
        self.assertEqual(edges, [], "routed_record.py imports a router module")

    def test_shared_port_declarations_live_in_layout_common_only(self) -> None:
        """`MOS_HALVES` and `trim_tap_port` are defined in `layout_common.py`
        -- the bottom layer, importable from everywhere -- and in neither
        router module: a copy left behind in a router would let the
        `routed_record` back-edge return unremarked, and two copies of the
        half binding are exactly the two-nodes-on-one-transistor error
        layout/generator-notes.md#mos-half-note exists for."""
        self.assertEqual(
            top_level_definitions("layout_common") & set(SHARED_PORT_DECLARATIONS),
            set(SHARED_PORT_DECLARATIONS),
        )
        for module in ROUTER_MODULES:
            with self.subTest(module=module):
                self.assertEqual(
                    top_level_definitions(module) & set(SHARED_PORT_DECLARATIONS),
                    set(),
                    f"{module}.py still defines a shared port declaration",
                )

    def test_routed_record_reads_the_shared_port_declarations_from_layout_common(
        self,
    ) -> None:
        """... and `routed_record.py` takes them from there, in a top-level
        import, so the record renderer's own dependency on them is stated
        where it is satisfied."""
        self.assertTrue(
            set(SHARED_PORT_DECLARATIONS)
            <= names_imported_from("routed_record", "layout_common"),
            "routed_record.py does not import MOS_HALVES and trim_tap_port "
            "from layout_common at module level",
        )

    def test_routed_gates_does_not_import_gen_bandgap_routed(self) -> None:
        """The gates split (issue #799) must not bring the back-edge back:
        `routed_gates` judges already-measured outputs and netlists, never
        importing from the generator's namespace."""
        edges = [
            line
            for name, line, _ in imports_of("routed_gates")
            if name == "gen_bandgap_routed"
        ]
        self.assertEqual(edges, [], "routed_gates.py imports gen_bandgap_routed")

    def test_routed_gates_imports_no_routing_module(self) -> None:
        """The gates sit directly above `layout_common`, beside `hv_legality`,
        `routed_record`, `bandgap_blocks` and the routing modules rather than
        on top of them: a gate that imported a sibling could not be
        unit-tested without it."""
        edges = sorted(
            {name for name, _, _ in imports_of("routed_gates")}
            & set(ROUTER_MODULES + ("routed_record", "hv_legality", "bandgap_blocks"))
        )
        self.assertEqual(edges, [], "routed_gates.py imports a sibling or routing module")

    def test_hv_legality_does_not_import_gen_bandgap_routed(self) -> None:
        """The HV legality split (issue #860) reads the block table as an
        argument, never from the generator's namespace."""
        edges = [
            line
            for name, line, _ in imports_of("hv_legality")
            if name == "gen_bandgap_routed"
        ]
        self.assertEqual(edges, [], "hv_legality.py imports gen_bandgap_routed")

    def test_hv_legality_imports_no_sibling_or_routing_module(self) -> None:
        """`hv_legality` sits directly above `layout_common` as an
        independent sibling of `routed_gates`, `bandgap_blocks`,
        `routed_record` and the routing chain (issue #860)."""
        edges = sorted(
            {name for name, _, _ in imports_of("hv_legality")}
            & set(ROUTER_MODULES + ("routed_record", "routed_gates", "bandgap_blocks"))
        )
        self.assertEqual(edges, [], "hv_legality.py imports a sibling or routing module")

    def test_generator_imports_render_record_at_module_level(self) -> None:
        """`gen_bandgap_routed.py` imports `render_record` at the top of the
        module -- the deferred `main()`-local import was only ever a
        workaround for the back-edge, and a deferred import is how a cycle
        hides from a top-level-only scan."""
        routed_record_imports = [
            (line, top)
            for name, line, top in imports_of("gen_bandgap_routed")
            if name == "routed_record"
        ]
        self.assertTrue(
            routed_record_imports,
            "gen_bandgap_routed.py no longer imports routed_record",
        )
        self.assertTrue(
            all(top for _, top in routed_record_imports),
            f"routed_record is still imported inside a function: "
            f"{routed_record_imports}",
        )
        tree = ast.parse(
            (BIN_DIR / "gen_bandgap_routed.py").read_text(encoding="utf-8")
        )
        names = {
            alias.name
            for node in tree.body
            if isinstance(node, ast.ImportFrom) and node.module == "routed_record"
            for alias in node.names
        }
        self.assertIn(
            "render_record", names, "no top-level `from routed_record import ...`"
        )

    def test_generator_imports_routed_gates_at_module_level(self) -> None:
        """`gen_bandgap_routed.py` imports the gates from `routed_gates` at
        the top of the module, the same way it imports `render_record`
        (issue #799) -- a deferred import is how a cycle hides from a
        top-level-only scan."""
        gates_imports = [
            (line, top)
            for name, line, top in imports_of("gen_bandgap_routed")
            if name == "routed_gates"
        ]
        self.assertTrue(
            gates_imports,
            "gen_bandgap_routed.py no longer imports routed_gates",
        )
        self.assertTrue(
            all(top for _, top in gates_imports),
            f"routed_gates is still imported inside a function: {gates_imports}",
        )
        tree = ast.parse(
            (BIN_DIR / "gen_bandgap_routed.py").read_text(encoding="utf-8")
        )
        names = {
            alias.name
            for node in tree.body
            if isinstance(node, ast.ImportFrom) and node.module == "routed_gates"
            for alias in node.names
        }
        self.assertIn(
            "flow_gate",
            names,
            "no top-level `from routed_gates import ...` of flow_gate",
        )

    def test_generator_imports_hv_legality_at_module_level(self) -> None:
        """`gen_bandgap_routed.py` imports the thick-oxide overlay, HV DRC
        and supply ERC runners from `hv_legality` at the top of the module
        (issue #860) -- never through a deferred import."""
        hv_imports = [
            (line, top)
            for name, line, top in imports_of("gen_bandgap_routed")
            if name == "hv_legality"
        ]
        self.assertTrue(
            hv_imports,
            "gen_bandgap_routed.py no longer imports hv_legality",
        )
        self.assertTrue(
            all(top for _, top in hv_imports),
            f"hv_legality is still imported inside a function: {hv_imports}",
        )
        names = names_imported_from("gen_bandgap_routed", "hv_legality")
        self.assertTrue(
            {"build_hv_fixup_overlay", "run_hv_drc", "run_supply_erc"} <= names,
            f"missing top-level `from hv_legality import ...` names: {sorted(names)}",
        )

    def test_generator_imports_build_bus_overlay_from_inter_block_routing_at_module_level(
        self,
    ) -> None:
        """The generator reaches the routing layer only through its top: the
        order-search overlay, in `inter_block_routing` since issue #818,
        imported at module level like `render_record` and the gates. The
        generator has no business reaching past it into the hop primitives
        (`bus_routing`), which is what the old direct import did."""
        overlay_imports = [
            (line, top)
            for name, line, top in imports_of("gen_bandgap_routed")
            if name == "inter_block_routing"
        ]
        self.assertTrue(
            overlay_imports,
            "gen_bandgap_routed.py no longer imports inter_block_routing",
        )
        self.assertTrue(
            all(top for _, top in overlay_imports),
            f"inter_block_routing is still imported inside a function: "
            f"{overlay_imports}",
        )
        self.assertIn(
            "build_bus_overlay",
            names_imported_from("gen_bandgap_routed", "inter_block_routing"),
            "no top-level `from inter_block_routing import ...` of "
            "build_bus_overlay",
        )

    def _assert_imports_alone_without(
        self, module: str, forbidden: tuple[str, ...]
    ) -> None:
        assert_imports_alone_without(self, module, forbidden)

    def test_bandgap_blocks_imports_alone(self) -> None:
        dependencies = {name for name, _, _ in imports_of("bandgap_blocks")}
        self.assertEqual(dependencies - sys.stdlib_module_names, {"layout_common"})
        self._assert_imports_alone_without(
            "bandgap_blocks",
            ("gen_bandgap_routed", "hv_legality", "routed_gates", "routed_record")
            + ROUTER_MODULES,
        )

    def test_generator_reexports_the_block_specification(self) -> None:
        definitions = {name for name in top_level_definitions("bandgap_blocks") if name.isupper()}
        self.assertIn("BLOCKS", definitions)
        generator_imports = names_imported_from("gen_bandgap_routed", "bandgap_blocks")
        self.assertLessEqual(definitions, generator_imports)
        self.assertIn("MOS_VOLTAGE_FLAVOUR", top_level_definitions("layout_common"))
        for module in ("bandgap_blocks", "hv_legality"):
            with self.subTest(module=module):
                self.assertIn("MOS_VOLTAGE_FLAVOUR", names_imported_from(module, "layout_common"))
        self.assertNotIn(
            "MOS_VOLTAGE_FLAVOUR",
            names_imported_from("routed_gates", "layout_common"),
        )

    def test_routed_record_imports_alone_without_the_generator_or_router(self) -> None:
        """A fresh interpreter importing `routed_record` must load neither
        the generator nor any router module as a side effect (#781's
        generator edge, #818's router edge)."""
        self._assert_imports_alone_without(
            "routed_record", ("gen_bandgap_routed", "hv_legality") + ROUTER_MODULES
        )

    def test_routed_gates_imports_alone_without_the_generator_or_router(self) -> None:
        """Runtime half of the gates and HV-legality splits (issues #799,
        #860): a fresh interpreter importing `routed_gates` must load none
        of the generator, the routing modules, `routed_record`,
        `hv_legality`, `met1_bus`, or `erc_supply_record` as a side
        effect."""
        self._assert_imports_alone_without(
            "routed_gates",
            ("gen_bandgap_routed",)
            + ROUTER_MODULES
            + ("routed_record", "hv_legality", "met1_bus", "erc_supply_record"),
        )

    def test_hv_legality_imports_alone_without_the_generator_gates_or_router(
        self,
    ) -> None:
        """Runtime half of the HV-legality split (issue #860): a fresh
        interpreter importing `hv_legality` must load none of the
        generator, `routed_gates`, `bandgap_blocks`, `routed_record`, or
        any routing module as a side effect."""
        self._assert_imports_alone_without(
            "hv_legality",
            ("gen_bandgap_routed",)
            + ROUTER_MODULES
            + ("routed_record", "routed_gates", "bandgap_blocks"),
        )

    def test_bus_routing_imports_alone_without_the_layers_above_it(self) -> None:
        """Runtime half of the #818 and #847 splits: the hop/channel/chain
        primitives must stay importable on their own, without the device
        bussing or the netlist layer that sit above them -- that is what
        lets the met1/met2 escape tests (`test_met2_escape.py`) load the
        router without the inter-block tables."""
        self._assert_imports_alone_without(
            "bus_routing",
            ("intra_block_bussing", "inter_block_routing", "gen_bandgap_routed"),
        )

    def test_intra_block_bussing_imports_alone_without_the_layers_above_it(
        self,
    ) -> None:
        """Runtime half of the #847 split: a fresh interpreter importing
        `intra_block_bussing` must load neither the netlist layer nor the
        generator as a side effect -- the device bussing is drawn before
        any inter-block net is routed, and must not depend on it."""
        self._assert_imports_alone_without(
            "intra_block_bussing", ("inter_block_routing", "gen_bandgap_routed")
        )

    def test_intra_block_bussing_imports_the_hop_primitives_from_bus_routing_at_module_level(
        self,
    ) -> None:
        """The #847 edge, named on its own: the device bussing reaches the
        router only through `_connect`, `_connect_path` and `_draw_guarded`,
        taken from `bus_routing` at the top of the module -- never through
        the netlist layer, which reaches the bussing from above."""
        hop_imports = [
            (line, top)
            for name, line, top in imports_of("intra_block_bussing")
            if name == "bus_routing"
        ]
        self.assertTrue(
            hop_imports,
            "intra_block_bussing.py no longer imports bus_routing",
        )
        self.assertTrue(
            all(top for _, top in hop_imports),
            f"bus_routing is still imported inside a function: {hop_imports}",
        )
        names = names_imported_from("intra_block_bussing", "bus_routing")
        self.assertEqual(
            names,
            {"_connect", "_connect_path", "_draw_guarded"},
            "the bussing layer's seam on the hop primitives widened: it now "
            "takes other names from (or no longer takes these from) bus_routing",
        )


class CrossTreeBoundaryTest(unittest.TestCase):
    """No `layout/bin/*.py` module imports from `sim/bin`: the boundary #538,
    #555 and #727 drew around `scripts/ci/`, whose last edge -- the publisher
    `publish_layout_evidence.py` reached through `sim_common` for -- #848
    removed."""

    def test_no_layout_bin_module_imports_from_sim_bin(self) -> None:
        """The source half: every import statement in every `layout/bin/*.py`
        file, at any depth, checked against the sim harness's module names --
        so a deferred `import sim_common` inside a function is caught like a
        top-level one, and a new harness module is covered by name."""
        sim_bin = set(sim_bin_module_names())
        bad = [
            f"{module.stem}.py:{line}: imports {name}"
            for module in sorted(BIN_DIR.glob("*.py"))
            for name, line, _ in imports_of(module.stem)
            if name in sim_bin
        ]
        self.assertEqual(
            bad,
            [],
            "layout/bin imports from sim/bin; a helper both trees need lives in "
            "scripts/ci/ (issue #848):\n  " + "\n  ".join(bad),
        )

    def test_publish_layout_evidence_imports_alone_without_sim_bin(self) -> None:
        """The runtime half: the one layout CLI that used to reach into
        `sim/bin` for the publisher (issue #426) now loads no sim harness
        module as a side effect."""
        assert_imports_alone_without(
            self, "publish_layout_evidence", sim_bin_module_names()
        )


if __name__ == "__main__":
    unittest.main()
