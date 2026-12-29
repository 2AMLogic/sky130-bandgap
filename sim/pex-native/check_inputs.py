#!/usr/bin/env python3
"""Refuse a native-pex pilot whose inputs or result cannot be compared (issue #335).

    check_inputs.py reference --gds routed.gds
    check_inputs.py inputs  --reference REF.spice --extracted X.spice [--flavour flavour.json]
    check_inputs.py network --report extract-only.json
    check_inputs.py matrix  --measurements measurement-doc.json

Exit 0 ok; 1 refused (reason on stderr).
"""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pexlib
import post_layout_common
from post_layout_spice import PostLayoutError, check_parasitics_mos_flavour


def check_leg_networks(report):
    """Gate the fleet run on the resistance model actually written to SPICE.

    Which nets must take a graph-derived network, and which dispositions
    count, is `post_layout_common.leg_networks_fallbacks()` -- the rule the
    post-layout snapshot qualification applies to the same report (issue
    #613), so the two paths cannot drift. This wrapper adds what the native
    CLI refuses on its own: a malformed `nets[]` entry, refused with a
    diagnostic rather than a traceback (issue #995).
    """
    extraction = report["extraction"]
    graph = extraction.get("resistance_graph", {})
    nets = graph.get("nets", [])
    checked_nets = []
    for entry in nets:
        if not isinstance(entry, dict) or not isinstance(entry.get("net"), str):
            raise pexlib.PexNativeError(f"invalid resistance_graph.nets entry: {entry!r}")
        network = entry.get("network") or {}
        if not isinstance(network, dict):
            raise pexlib.PexNativeError(
                f"{entry['net']}: invalid resistance_graph network: {entry['network']!r}"
            )
        # The shared helper counts written modes using dictionary keys. An
        # array or object is an unreported disposition for qualification,
        # but its net and fallback reason must still reach the shared rule.
        if isinstance(network.get("written"), (list, dict)):
            entry = dict(entry, network=dict(network, written=None))
        checked_nets.append(entry)
    if checked_nets != nets:
        # Keep the caller's extraction report intact.
        graph = dict(graph, nets=checked_nets)
        extraction = dict(extraction, resistance_graph=graph)
        report = dict(report, extraction=extraction)
    failures = post_layout_common.leg_networks_fallbacks(report)
    if failures:
        raise pexlib.PexNativeError(
            "resistor-leg nets lack graph-derived resistance: " + ", ".join(failures)
        )


def main(argv):
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("reference", help="resolve the schematic bound to this GDS")
    r.add_argument("--gds", type=Path, required=True)
    a = sub.add_parser("inputs")
    a.add_argument("--reference", type=Path, required=True)
    a.add_argument("--extracted", type=Path, required=True)
    a.add_argument(
        "--flavour",
        type=Path,
        help="check raw MOS wrappers against the layout record and print the census",
    )
    n = sub.add_parser("network")
    n.add_argument("--report", type=Path, required=True)
    b = sub.add_parser("matrix")
    b.add_argument("--measurements", type=Path, required=True)
    args = ap.parse_args(argv)
    try:
        if args.cmd == "reference":
            print(pexlib.layout_reference(args.gds))
            return 0
        if args.cmd == "inputs":
            inputs = args.extracted.parent / "inputs.json"
            if inputs.is_file():
                pins = json.loads(inputs.read_text())
                for name, path in (("reference", args.reference), ("extracted", args.extracted)):
                    if pexlib.sha256_file(path) != pins.get(f"{name}_sha256"):
                        raise pexlib.PexNativeError(f"{name} differs from the input pinned by {inputs}")
            raw = args.extracted.read_text()
            pexlib.check_reference(args.reference.read_text(), raw)
            if args.flavour:
                expected = json.loads(args.flavour.read_text())["expected"]
                census = check_parasitics_mos_flavour(
                    raw, expected, args.flavour.parent.name
                )
                print(json.dumps(census, indent=2))
                return 0
        elif args.cmd == "network":
            check_leg_networks(json.loads(args.report.read_text()))
        else:
            pexlib.check_matrix(json.loads(args.measurements.read_text()))
    except (pexlib.PexNativeError, PostLayoutError) as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 1
    print("ok")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
