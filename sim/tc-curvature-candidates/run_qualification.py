#!/usr/bin/env python3
"""Replay the mixed-r1 TC screen on batch with per-sample branch evidence.

Each corner runs the pinned output-voltage-tc temperature sweep in one
direction (`forward` is the bench's own `dc temp -40 125 11`, `reverse` the
same grid walked from 125 C) and carries the screen's measurements plus, for
every one of the 16 samples, the circuit quantities the qualification checker
uses to tell the intended operating branch from an accepted alternative
solution: the error-amp input gap, the emitter-voltage gap, the three leg
currents and the node voltages that leave the rails on the alternative branch.

The records are evidence, not screen grades: `qualify_mixed_r1.py` reads them.
Exit 0 means the selected direction's screen limits passed, 2 a measured
failure, 1 a run error.
"""

import argparse
import json
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "bin"))

import batch_sim
import run_candidates as rc
import sim_common

cr = rc.cr
SNAPSHOT = HERE / "netlist-snapshots" / "20261219-223436-efe6d058-mixed-r1-output-voltage-tc.spice"
TEMP_GRID = rc.TEMP_GRID
DIRECTIONS = rc.DIRECTIONS
HEAD_MULT = {"r1": 2, "r2a": 68, "r2b": 68}  # the snapshot's n_*_ov replica counts
SAMPLES = len(TEMP_GRID)
sample_vectors = rc.sample_vectors
branch_measurements = rc.branch_measurements


def experiment(direction):
    exp, matrix = rc.experiment("output-voltage-tc", direction)
    exp.measurements += branch_measurements()
    return exp, matrix


SUBSET_REASON = (
    "Reverse replay of the sweeps that carry an invalid sample in the original "
    "screen, at one outer temperature: the in-deck temperature sweep is the "
    "same deck at every outer temperature (forward replay of all 45 corners)."
)
BASELINE = HERE / "records" / "20261219-223436-efe6d058-mixed-r1-output-voltage-tc.json"


def failing_sweeps():
    """(process, supply) pairs whose original screen corners failed."""
    record = json.loads(BASELINE.read_text())
    out = set()
    for corner in record["corners"]:
        if not corner["pass"]:
            out.add((corner["process"], corner["supply_v"]))
    return out


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("direction", choices=sorted(DIRECTIONS))
    parser.add_argument("--wait-for-capacity", type=int, default=rc.WAIT_S, metavar="SECONDS")
    parser.add_argument(
        "--failing-only",
        action="store_true",
        help="replay only the (process, supply) sweeps that carry an invalid sample in "
        "the original screen, at one outer temperature; the in-deck sweep is the "
        "same at every outer temperature",
    )
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    exp, matrix = experiment(args.direction)
    subset = args.failing_only
    if subset:
        matrix = [
            cr.Corner(process, -40, supply)
            for process, supply in sorted(failing_sweeps())
        ]
    base = SNAPSHOT
    body = cr.netlist_body(base)
    stamp, git, now = sim_common.new_record_id()
    record_id = f"{stamp}-mixed-r1-qualified-{args.direction}-output-voltage-tc"
    work = cr.BUILD_DIR / HERE.name / ("preview" if args.dry_run else "runs") / record_id
    if args.dry_run:
        for group in rc.requests(exp, matrix, body, work, wait_s=args.wait_for_capacity):
            print(f"{group.request_path} ({len(group.corners)} corners)")
        return 0

    pin = cr.load_pin()
    pdk = sim_common.check_pdk_and_ngspice(pin, False, require_ngspice=False)
    records, _, corners, md, js, net = sim_common.setup_record_paths(HERE, record_id)
    work.mkdir(parents=True, exist_ok=False)
    local_tools = cr.tool_versions() | {"klt": cr.first_line(["klt", "--version"])}

    def execute(points, logs):
        return batch_sim.execute(
            exp, pin, pdk, points, body, cr.SPICEINIT_FILE.read_text(), work, logs,
            cr.REPO_ROOT, rc.TIMEOUT_S, cr.evaluate_measurements, local_tools,
            capacity_wait_s=args.wait_for_capacity, enforce_job_ceiling=True,
            runner=rc.submit_for(args.wait_for_capacity),
        )

    source = str(base.relative_to(cr.REPO_ROOT))
    _, passed = sim_common.run_matrix_and_write_record(
        cr,
        exp=exp,
        matrix=matrix,
        is_subset=subset,
        subset_reason=SUBSET_REASON if subset else "",
        pdk=pdk,
        pin=pin,
        body=body,
        run_dir=work,
        corners_dir=corners,
        records_dir=records,
        record_md=md,
        record_json=js,
        snapshot=net,
        record_id=record_id,
        git_info=git,
        now=now,
        args=argparse.Namespace(author=None, supersedes=None, timeout=rc.TIMEOUT_S),
        experiment_fields={
            "slug": HERE.name,
            "title": f"mixed-r1 qualified replay, {args.direction} sweep",
            "claim": "Per-sample branch evidence for the pinned mixed-r1 TC sweep; "
            "qualification evidence, not a screen grade",
            "provenance": "schematic-level replay of the archived mixed-r1 netlist",
            "provenance_source": source,
            "statistical_convention": exp.raw["statistical_convention"],
        },
        links={
            "testbench": source,
            "manifest": str((exp.dir / "experiment.json").relative_to(cr.REPO_ROOT)),
        },
        record_extra={"variant": "mixed-r1", "direction": args.direction, "bench": "output-voltage-tc"},
        execute_matrix=execute,
    )
    return 0 if passed else 2


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except (cr.HarnessError, batch_sim.BatchError, ValueError) as err:
        sys.exit(f"TC qualification replay: {err}")
