#!/usr/bin/env python3
"""Import-graph guard for `layout/bin`'s routed-flow modules (issue #781).

The routed flow is layered, and the layering is what keeps each module
importable (and unit-testable without `klt` or a PDK) on its own:

    layout_common  <-  bus_routing  <-  routed_record  <-  gen_bandgap_routed

Each module imports only from the modules to its left. Issue #384 stated
that invariant in `layout_common.py` after breaking the
`gen_bandgap_routed <-> bus_routing` cycle, but the other half of it was
still violated: `routed_record.py` imported 18 symbols back from
`gen_bandgap_routed.py`, so `gen_bandgap_routed.main()` had to defer its own
`from routed_record import render_record` into the function body and alias
`__main__` under the module's name to stop the back-import executing the
file a second time. Issue #781 moved those symbols to their owners and
promoted the deferred import to module level.

The check is AST-based over the source files, so it needs no `klt` install,
and it walks every import statement at any depth -- a deferred import inside
a function, the shape the cycle hid behind, is found and flagged as
not-top-level. A second, runtime check imports `routed_record` in a fresh
interpreter and asserts the generator was never loaded as a side effect.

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

#: The four layered modules in dependency order: module `i` may import only
#: from modules `0..i-1` here. The leaf helpers `met1_bus` (and, for the
#: generator, `mos_flavour`) import none of these, so they sit outside the
#: table.
LAYERS = ("layout_common", "bus_routing", "routed_record", "gen_bandgap_routed")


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

    def test_routed_record_imports_alone_without_the_generator(self) -> None:
        """Runtime half of the invariant: a fresh interpreter importing
        `routed_record` must not load `gen_bandgap_routed` as a side
        effect. The source scan above sees what the file says; this sees
        what the import machinery actually did."""
        code = (
            "import sys; "
            f"sys.path.insert(0, {str(BIN_DIR)!r}); "
            "import routed_record; "
            "sys.exit(1 if 'gen_bandgap_routed' in sys.modules else 0)"
        )
        proc = subprocess.run(
            [sys.executable, "-B", "-c", code], capture_output=True, text=True
        )
        self.assertEqual(
            proc.returncode,
            0,
            "importing routed_record pulled in gen_bandgap_routed:\n"
            + proc.stdout
            + proc.stderr,
        )


if __name__ == "__main__":
    unittest.main()
