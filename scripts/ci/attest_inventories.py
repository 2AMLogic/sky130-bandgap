#!/usr/bin/env python3
"""Build and verify the artifact-anchored T1 attestations for items 1, 2, 9, 10.

`klt signoff` 0.7.0 has no verb for T1 items 1 (Design sources), 2 (Layout),
9 (Testbenches shipped) and 10 (Repo hygiene). It grades them `met` only for a
generic envelope that declares `t1_item`, pins the audited artifact by path and
content hash (`provenance.input`), and is cited by a manifest entry pinning the
same hash (klayout-tools#2718). `klt signoff --attest` (klayout-tools#2844) is
not in 0.7.0, so this script produces that generic form itself; switch to the
verb when a release carries it.

What it writes (all under signoff/attest/, plus the manifest pins):

  item 1   design-sources.inventory.json   .sch/.sym sources + derived netlists
  item 9   testbench-inventory.json        every runnable testbench + cold start
  item 10  repo-hygiene.inventory.json     README, LICENSE, both CI workflows,
                                            the commands of the push/PR one
  item 2   (no inventory)                  the envelope pins the routed GDS
  item-{1,2,9,10}.evidence.json            the envelopes `klt signoff` grades

Every inventory lists its files with `content_hash`; the envelope pins the
inventory's own hash, and signoff/block-manifest.json pins the same value, so
the chain is: manifest pin == envelope pin == sha256(inventory) and each
inventory entry == sha256(file). Editing any inventoried file breaks the second
link, and this script's default (check) mode fails naming the file.

Modes:
  --write   rebuild everything from the tree (signoff/regenerate.sh step 1)
  (default) rebuild in memory and require the committed bytes to match
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

# `content_hash` is a sibling; scripts/ci/tests/* load this file by path, so
# sys.path[0] is not this directory and the insert above is load-bearing.
from content_hash import sha256_file_tagged, sha256_text, tagged  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[2]
ATTEST = REPO_ROOT / "signoff" / "attest"
MANIFEST = REPO_ROOT / "signoff" / "block-manifest.json"
PINNED_INPUTS = REPO_ROOT / "signoff" / "pinned-inputs.json"

ROUTED_GDS = (
    "layout/bandgap-core/reports/20260923-070209-dbd57a9/bandgap_core_routed.gds"
)
SCHEMATICS = ("bandgap_core", "error_amp", "startup_injector")

RED = "\033[31m"
RESET = "\033[0m"

SWITCH_NOTE = (
    "Produced by scripts/ci/attest_inventories.py in the artifact-anchored "
    "generic form klt 0.7.0 grades; replace with `klt signoff --attest` once a "
    "klayout-tools release carries it (klayout-tools#2844)."
)


def dump(document: dict) -> str:
    return json.dumps(document, indent=2) + "\n"


def tracked(pattern: str) -> list[str]:
    """Repo-relative files matching a glob, sorted (the tree, not git: offline)."""
    return sorted(
        p.relative_to(REPO_ROOT).as_posix()
        for p in REPO_ROOT.glob(pattern)
        if p.is_file()
    )


def entries(roles: list[tuple[str, str]]) -> list[dict]:
    seen: set[str] = set()
    out = []
    for path, role in roles:
        if path in seen:
            continue
        seen.add(path)
        out.append(
            {"path": path, "role": role, "content_hash": sha256_file_tagged(REPO_ROOT / path)}
        )
    return out


def klt_version() -> str:
    text = (REPO_ROOT / "scripts/ci/check_signoff_freshness.py").read_text()
    return re.search(r'^KLT_VERSION = "([^"]+)"', text, re.M).group(1)


def design_sources() -> dict:
    roles = []
    for name in SCHEMATICS:
        roles += [(f"design/{name}.sch", "schematic"), (f"design/{name}.sym", "symbol")]
    for name in SCHEMATICS:
        roles.append((f"design/netlist/{name}.spice", "derived-netlist"))
    roles.append(("design/netlist/netlist.lock.json", "netlist-freshness-lock"))
    roles.append(("scripts/ci/design_netlists.py", "netlist-generator-and-checker"))
    return {
        "schema_version": 1,
        "t1_item": 1,
        "description": (
            "Design sources: the xschem schematics/symbols of the three cells and "
            "the netlists derived from them. netlist.lock.json records, per "
            "netlist, the schematic hash it was derived from, so a schematic edit "
            "without regenerating its netlist fails the freshness check."
        ),
        "files": entries(roles),
        "checks": [
            {
                "id": "netlist-freshness-lock",
                "command": "python3 scripts/ci/design_netlists.py --check-lock",
                "needs": "python3 only",
                "ci_job": "checks",
            },
            {
                "id": "netlist-regeneration",
                "command": "python3 scripts/ci/design_netlists.py --check-regen",
                "needs": "xschem 3.4.7, the pinned sky130 PDK, klt netlist",
                "ci_job": "pdk-smoke",
            },
        ],
    }


def tracked_under(subdir: str) -> set[Path] | None:
    """Absolute paths git tracks under `subdir`, or None outside a git checkout.

    The inventory must not depend on untracked or ignored local state (e.g. a
    sim/build/ scratch directory left by a harness run), so the sim/ walk is
    restricted to tracked files whenever git can answer. The negative-control
    tests run on a plain copied tree with no .git; they have no untracked
    state, so the filesystem walk is the correct fallback there.
    """
    if not (REPO_ROOT / ".git").exists():
        return None
    try:
        out = subprocess.run(
            ["git", "-C", str(REPO_ROOT), "ls-files", "-z", "--", subdir],
            check=True, capture_output=True,
        ).stdout
    except (OSError, subprocess.CalledProcessError):
        return None
    return {REPO_ROOT / name for name in out.decode().split("\0") if name}


def testbench_dirs() -> tuple[list[dict], list[str]]:
    """Per-harness-directory rows, plus record-only directories (no bench)."""
    rows, record_only = [], []
    git_files = tracked_under("sim")

    def is_tracked(path: Path) -> bool:
        return git_files is None or path in git_files

    for directory in sorted(p for p in (REPO_ROOT / "sim").iterdir() if p.is_dir()):
        name = directory.name
        if name in ("bin", "tests"):
            continue
        if git_files is not None and not any(
            f.is_relative_to(directory) for f in git_files
        ):
            continue  # untracked/ignored scratch directory, not part of the tree
        experiment = directory / "experiment.json"
        runners = sorted(p for p in directory.glob("run_*.py") if is_tracked(p))
        benches = sorted(p for p in directory.glob("testbench/*.sch") if is_tracked(p))
        has_experiment = experiment.is_file() and is_tracked(experiment)
        if not (has_experiment or runners):
            record_only.append(f"sim/{name}")
            continue
        files = [(p.relative_to(REPO_ROOT).as_posix(), "testbench") for p in benches]
        files += [(p.relative_to(REPO_ROOT).as_posix(), "runner") for p in runners]
        if has_experiment:
            files.insert(0, (f"sim/{name}/experiment.json", "experiment"))
            command = f"python3 sim/bin/corner-run.py sim/{name}"
        else:
            command = f"python3 sim/{name}/{runners[0].name}"
        rows.append({"directory": f"sim/{name}", "cold_start": command, "files": files})
    return rows, record_only


# Helpers outside sim/bin that sim/bin modules import, so editing one must
# move the item-9 hash like editing the harness: the post-layout harness
# census and scorer (scripts/ci/mos_flavour.py), and the artifact-store
# publisher every harness publishes through (scripts/ci/artifact_store.py,
# issue #848).
HARNESS_SHARED_HELPERS = ("scripts/ci/mos_flavour.py", "scripts/ci/artifact_store.py")


def harness_roles() -> list[tuple[str, str]]:
    """The shared harness: the PDK pin, the ngspice config, every sim/bin/*.py and the
    HARNESS_SHARED_HELPERS they import from outside sim/bin.

    The module list is derived from the tree -- git-tracked files only, so
    local scratch under sim/bin/ cannot move the inventory -- rather than
    hard-coded: bench families keep growing sibling shared modules
    (post_layout_common.py, injector_common.py), and a literal list left each
    new one outside the item-9 freshness gate (issue #602). pdk-env.sh is
    shell setup, not a bench driver; per-bench runners are inventoried under
    `testbenches`.
    """
    git_files = tracked_under("sim/bin")
    roles = [("sim/pdk.json", "pdk-pin"), ("sim/spiceinit", "harness")]
    roles += [(path, "harness") for path in HARNESS_SHARED_HELPERS]
    for path in sorted((REPO_ROOT / "sim" / "bin").glob("*.py")):
        if not path.is_file() or (git_files is not None and path not in git_files):
            continue
        roles.append((path.relative_to(REPO_ROOT).as_posix(), "harness"))
    return roles


def testbench_inventory() -> dict:
    rows, record_only = testbench_dirs()
    pdk = json.loads((REPO_ROOT / "sim/pdk.json").read_text())
    harness = entries(harness_roles())
    benches = []
    for row in rows:
        benches.append(
            {
                "directory": row["directory"],
                "cold_start": row["cold_start"],
                "files": entries(row["files"]),
            }
        )
    return {
        "schema_version": 1,
        "t1_item": 9,
        "description": (
            "Testbenches shipped: every sim/ directory that carries a runnable "
            "testbench (an experiment.json for sim/bin/corner-run.py, or a "
            "run_*.py entry point), with its cold-start command, and the PDK "
            "revision and tool versions the results were produced under. "
            "Directories that only hold derived records (no bench of their own) "
            "are listed in `record_only_directories` rather than silently omitted."
        ),
        "pdk": {
            "pin_file": "sim/pdk.json",
            "family": pdk["family"],
            "variant": pdk["variant"],
            "open_pdks_commit": pdk["open_pdks_commit"],
            "install_command": pdk["install_command"],
            "note": (
                "Records the revision in force when this inventory was written. "
                "A PDK re-pin (#369) or requalification (#370) changes "
                "sim/pdk.json; this inventory then goes stale and must be "
                "regenerated."
            ),
        },
        "tools": {
            "xschem": "3.4.7 (built from source by .github/workflows/pdk-smoke.yml)",
            "ngspice": "see the `tools` block of each sim/*/records/*.json",
            "klayout-tools": klt_version(),
            "python": "3.9+, standard library only (sim/README.md)",
        },
        "harness": harness,
        "testbenches": benches,
        "record_only_directories": record_only,
    }


def repo_hygiene() -> dict:
    workflow = (REPO_ROOT / ".github/workflows/ci.yml").read_text()
    triggers = [t for t in ("push", "pull_request") if re.search(rf"^\s+{t}:", workflow, re.M)]
    commands = re.findall(r"^\s+run:\s+(\S.*)$", workflow, re.M)
    return {
        "schema_version": 1,
        "t1_item": 10,
        "description": (
            "Repo hygiene: README, LICENSE, and the two CI workflows -- "
            ".github/workflows/ci.yml, which runs on every push/PR, and "
            ".github/workflows/pdk-smoke.yml, the opt-in PDK-gated job that "
            "builds the xschem the item-9 tool versions record and runs the "
            "item-1 netlist regeneration check -- with the commands ci.yml runs."
        ),
        "files": entries(
            [
                ("README.md", "readme"),
                ("LICENSE", "license"),
                (".github/workflows/ci.yml", "ci-workflow"),
                (".github/workflows/pdk-smoke.yml", "pdk-smoke-workflow"),
                ("package.json", "ci-entry-points"),
            ]
        ),
        "ci": {
            "workflow": ".github/workflows/ci.yml",
            "runs_on": triggers,
            "single_line_commands": commands,
            "entry_point": "npm run check:ci (package.json)",
        },
    }


def inventory_passes(inventory: dict | None) -> bool:
    """Mechanical verdict: the inventory is non-empty and every row has its anchors.

    Item 2 has no inventory (the envelope pins the GDS, whose existence
    sha256_file_tagged already asserted by reading it), so it passes by construction.
    """
    if inventory is None:
        return True
    if "testbenches" in inventory:
        return bool(inventory["testbenches"]) and all(
            row["files"] and all(f["content_hash"] for f in row["files"])
            for row in inventory["testbenches"]
        )
    return bool(inventory.get("files"))


def envelope(item: int, summary: str, source: str, anchor: str, anchor_hash: str,
             inventory: dict | None) -> dict:
    return {
        "schema_version": 1,
        "kind": "generic",
        "t1_item": item,
        "status": "pass" if inventory_passes(inventory) else "fail",
        "summary": summary,
        "source": source,
        "provenance": {
            "input": {"path": {"path": anchor, "scope": "repo"}, "content_hash": anchor_hash}
        },
        "note": SWITCH_NOTE,
    }


def build() -> dict[Path, str]:
    """Every generated file, as {path: text}."""
    out: dict[Path, str] = {}
    inventories = {
        1: ("design-sources.inventory.json", design_sources()),
        9: ("testbench-inventory.json", testbench_inventory()),
        10: ("repo-hygiene.inventory.json", repo_hygiene()),
    }
    summaries = {
        1: "Design sources: schematics, symbols and derived netlists, each hash-pinned.",
        9: "Testbenches shipped: every runnable testbench with its cold-start command and the PDK/tool pins.",
        10: "Repo hygiene: README, LICENSE, both CI workflows and the commands ci.yml runs.",
    }
    pins: dict[int, tuple[str, str]] = {}
    for item, (filename, inventory) in inventories.items():
        path = ATTEST / filename
        text = dump(inventory)
        out[path] = text
        rel = path.relative_to(REPO_ROOT).as_posix()
        digest = tagged(sha256_text(text))
        pins[item] = (rel, digest)
        out[ATTEST / f"item-{item}.evidence.json"] = dump(
            envelope(item, summaries[item], rel, rel, digest, inventory)
        )
    gds_hash = sha256_file_tagged(REPO_ROOT / ROUTED_GDS)
    pins[2] = (ROUTED_GDS, gds_hash)
    out[ATTEST / "item-2.evidence.json"] = dump(
        envelope(
            2,
            "Layout: the committed routed GDS, regenerated by "
            "layout/bin/run-bandgap-routed-flow.sh (DRC/ERC cited by items 3 and 11 "
            "pin this same stream).",
            "layout/bin/run-bandgap-routed-flow.sh",
            ROUTED_GDS,
            gds_hash,
            None,
        )
    )

    manifest = json.loads(MANIFEST.read_text())
    for item, (_, digest) in pins.items():
        manifest["evidence"][str(item)] = {
            "file": f"signoff/attest/item-{item}.evidence.json",
            "content_hash": digest,
        }
    manifest["evidence"] = dict(sorted(manifest["evidence"].items(), key=lambda kv: int(kv[0])))
    out[MANIFEST] = dump(manifest)

    declared = json.loads(PINNED_INPUTS.read_text())
    declared["pins"] = [p for p in declared["pins"] if str(p["item"]) not in {"1", "2", "9", "10"}]
    notes = {
        1: "design-sources.inventory.json; every listed file is re-hashed by scripts/ci/attest_inventories.py.",
        2: "the routed GDS item 3 and item 11 also pin; generator layout/bin/run-bandgap-routed-flow.sh.",
        9: "testbench-inventory.json; every listed file is re-hashed by scripts/ci/attest_inventories.py. Pins the PDK revision from sim/pdk.json (#369/#370 will move it).",
        10: "repo-hygiene.inventory.json; every listed file is re-hashed by scripts/ci/attest_inventories.py.",
    }
    for item, (rel, _) in pins.items():
        declared["pins"].append({"item": str(item), "describes": rel, "note": notes[item]})
    declared["pins"].sort(key=lambda p: (int(p["item"]), p.get("index", -1)))
    out[PINNED_INPUTS] = dump(declared)
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()

    ATTEST.mkdir(parents=True, exist_ok=True)
    expected = build()
    if args.write:
        for path, text in expected.items():
            path.write_text(text)
        print(f"wrote {len(expected)} attestation files")
        return 0

    errors = []
    for path, text in expected.items():
        rel = path.relative_to(REPO_ROOT).as_posix()
        if not path.is_file():
            errors.append(f"{rel}: missing")
        elif path.read_text() != text:
            errors.append(f"{rel}: stale against the tree")
    stale_inventories = sorted(
        p.relative_to(REPO_ROOT).as_posix()
        for p in ATTEST.glob("*.inventory.json")
        if p not in expected
    )
    errors += [f"{p}: not produced by this script" for p in stale_inventories]
    if errors:
        print(f"{RED}T1 attestation check FAILED:{RESET}", file=sys.stderr)
        for error in errors:
            print(f"  - {error}", file=sys.stderr)
        print(
            "\nAn inventoried file (or a testbench/GDS/CI workflow) changed, or one "
            "was added, without the attestation being rebuilt. If the change is "
            "intended: ./signoff/regenerate.sh (or `python3 "
            "scripts/ci/attest_inventories.py --write`), then commit.",
            file=sys.stderr,
        )
        return 1
    print(f"T1 attestations current: {len(expected)} generated files match the tree")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
