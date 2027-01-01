#!/usr/bin/env python3
"""Magnitude-only trim at the renull-divider's output tap (issue #1031).

The DR-002 trim changes both R2 legs, hence the PTAT gain K = R2/R1, and box
TC moves with every code (`stock_r2_trim_tc.py`). This bench leaves the #1029
core alone (K = 8.707 at every code) and moves the tap of its output divider.

Ladder. The #1029 divider is 260 identical `res_high_po` units (W = 1 um,
L = 5 um) in series, and one unit is 4.88 mV at the tap: over DR-005's 3 mV
step. The proposal keeps those 260 units and adds one half-value element, two
of the same units in parallel, at each end of the chain. A metal strap shorts
one of the two pairs:

    VCORE -[pair]- 260 units in series, tap after j of them -[pair]- VSS
          state a: top pair strapped, bottom pair in circuit
          state b: top pair in circuit, bottom pair strapped

The chain is 260.5 units in either state, so the core sees one load at every
code, and the tap sits (521 - h)/521 of the way up with h = 2j (state a) or
2j + 1 (state b): half-unit steps from whole units. Code c is h = 28 - c;
code 0 is the reference tap (j = 14) in state a. Codes run -26..+26.

One deck reads every code of its state. Nothing is attached to the tap in
this bench except the solver seed on the pin, so the chain's whole-unit nodes
are the unloaded taps. `--pin-code` says which code the graded VREF pin is
wired to; its parity picks the state. Pin 0 and pin -1 together cover all 53
codes. A deck with the pin moved to an end code is the check that a chain
node reads what the pin would.

    run_divider_tap_trim.py --pin-code 0            # state a, 15 corners
    run_divider_tap_trim.py --pin-code -1           # state b, 15 corners
    run_divider_tap_trim.py --pin-code 26 --supply 2.97   # pin check, 5 corners
    run_divider_tap_trim.py --pin-code 0 --dry-run  # write requests, submit nothing

Each run writes one batch record; `study.py` grades the set. Exit 0 means the
record passed, 2 a measured failure, 1 a run error. Nothing runs locally.
"""

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SIM = HERE.parent
sys.path.insert(0, str(SIM / "bin"))
sys.path.insert(0, str(SIM / "tc-curvature-candidates"))
sys.path.insert(0, str(SIM / "tc-curvature-candidates" / "qualification"))

import batch_sim
import res_array_common
import run_candidates as screen
import sim_common

cr = sim_common.load_corner_run()

SLUG = HERE.name
BENCH = "output-voltage-tc"
PROCESSES = ("tt", "ss", "ff", "sf", "fs")
SUPPLIES = (2.97, 3.3, 3.63)
OUTER_TEMP_C = 27  # the -40..125 C sweep is inside the deck
SERIES_UNITS = sum(screen.DIVIDER_UNITS)  # 260, the #1029 chain
UNIT_UM = screen.DIVIDER_UNIT_UM
UNIT = f"sky130_fd_pr__res_high_po W=1.0 L={UNIT_UM} mult=1 m=1"
HALF_STEPS = 2 * SERIES_UNITS + 1  # 521: the chain in half units, one pair in circuit
CODE0_H = 2 * screen.DIVIDER_UNITS[0]  # 28: code 0 is the reference tap, state a
MAX_CODE = 26
CODES = tuple(range(-MAX_CODE, MAX_CODE + 1))
CHECK = screen.OPERATING_POINT["renull-divider"]
SEED = ".nodeset v(VCORE)=1.268"  # the card the reference divider precedes


def position(code):
    """`(state, j)` for a code: which pair is in circuit and how many series
    units sit above the tap."""
    if code not in CODES:
        raise ValueError(f"code {code} is outside {CODES[0]}..{CODES[-1]}")
    h = CODE0_H - code
    return ("a" if h % 2 == 0 else "b"), h // 2


def ratio(code):
    """Ideal tap ratio to the regulated node, identical units."""
    return (HALF_STEPS - (CODE0_H - code)) / HALF_STEPS


def state_codes(state):
    """The codes one deck reads, most positive first."""
    return tuple(c for c in reversed(CODES) if position(c)[0] == state)


def code_tag(code):
    """`c0`, `cp26`, `cn26`: a measurement-name-safe code label."""
    return "c0" if code == 0 else f"c{'p' if code > 0 else 'n'}{abs(code)}"


def tap_node(code, pin_code):
    """The top-level vector that carries `code` in the deck whose pin is at
    `pin_code`. Both must be codes of one state."""
    state, j = position(code)
    pin_state, pin_j = position(pin_code)
    if state != pin_state:
        raise ValueError(f"code {code} is not in the state of pin code {pin_code}")
    if j == pin_j:
        return "vref"
    return f"xbg.tc_dt_n{j}" if j < pin_j else f"xbg.tc_db_n{j - pin_j}"


def ladder_body(base, pin_code):
    """The reference netlist with its divider replaced by the ladder, the pin
    wired to `pin_code`. Every other card is the reference's own."""
    state, pin_j = position(pin_code)
    top, bottom = ("VCORE", "TC_BOT") if state == "a" else ("TC_TOP", "VSS")
    ladder = [
        # A strapped pair has both terminals on one net: the metal short.
        *(f"XTC_PT_{i} VCORE {top} VSS {UNIT}" for i in range(2)),
        *res_array_common.chain_lines("TC_DT", top, "VOUT", [UNIT_UM] * pin_j, "VSS"),
        *res_array_common.chain_lines(
            "TC_DB", "VOUT", bottom, [UNIT_UM] * (SERIES_UNITS - pin_j), "VSS"
        ),
        *(f"XTC_PB_{i} {bottom} VSS VSS {UNIT}" for i in range(2)),
    ]
    if base.count(SEED) != 1 or sum(c.startswith("XTC_D") for c in base) != SERIES_UNITS:
        raise ValueError("the base is not the renull-divider reference netlist")
    kept = [card for card in base if not card.startswith("XTC_D")]
    at = kept.index(SEED)
    return kept[:at] + ladder + kept[at:]


def reference_body():
    """The #1029 renull-divider netlist, as its own runner builds it."""
    return screen.variant_body(cr.netlist_body(screen.snapshot(BENCH)), "renull-divider")


def tap_measurements(pin_code):
    """Per code of the deck: the tap at 27 C (linear between the sweep's 26 C
    and 37 C points, indices 6 and 7), and its minimum and maximum."""
    out = []
    for code in state_codes(position(pin_code)[0]):
        node, tag = tap_node(code, pin_code), code_tag(code)
        out += [
            cr.Measurement(f"tap27_{tag}", f"v({node})[6]+(v({node})[7]-v({node})[6])/11", "V"),
            cr.Measurement(f"tapmin_{tag}", f"minimum(v({node}))", "V"),
            cr.Measurement(f"tapmax_{tag}", f"maximum(v({node}))", "V"),
        ]
    return out


def experiment(pin_code, supplies=SUPPLIES):
    """The pinned TC bench as the reference screen runs it, plus the taps and
    the per-sample operating-point vectors. The 1.20 V +/-2 % window is the
    untrimmed row, so it grades the pin at code 0 only."""
    exp, _ = screen.experiment(BENCH)
    if pin_code != 0:
        for m in exp.measurements:
            if m.name in ("vref_27", "vref_min", "vref_max"):
                m.min = m.max = None
    exp.measurements += tap_measurements(pin_code) + screen.branch_measurements(CHECK["nodes"])
    return exp, [cr.Corner(p, OUTER_TEMP_C, s) for s in supplies for p in PROCESSES]


def subset_reason(pin_code, supplies):
    reason = (
        "The box-method TC needs the -40..125 degC excursion swept inside the deck, so the "
        "outer temperature axis is one point; the three outer temperatures of the reference "
        "screen returned the same sweep."
    )
    if len(supplies) < len(SUPPLIES):
        reason += (
            f" Pin check at {', '.join(f'{s:.2f} V' for s in supplies)} only: the pin is wired "
            f"to code {pin_code:+d} to compare it with the chain node that carries that code "
            "in the full-matrix record."
        )
    return reason


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--pin-code", type=int, required=True, choices=CODES, metavar="CODE",
                        help="the code the VREF pin is wired to; its parity picks the state")
    parser.add_argument("--supply", type=float, action="append", choices=SUPPLIES,
                        help="run this supply only (repeatable); default all three")
    parser.add_argument("--backend", choices=["batch"], default="batch")
    parser.add_argument("--wait-for-capacity", type=int, default=screen.WAIT_S, metavar="SECONDS")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    supplies = tuple(args.supply or SUPPLIES)
    state, pin_j = position(args.pin_code)
    exp, matrix = experiment(args.pin_code, supplies)
    body = ladder_body(reference_body(), args.pin_code)
    stamp, git, now = sim_common.new_record_id()
    record_id = f"{stamp}-pin-{code_tag(args.pin_code)}"
    work = cr.BUILD_DIR / SLUG / ("preview" if args.dry_run else "runs") / record_id
    if args.dry_run:
        for group in screen.requests(exp, matrix, body, work, wait_s=args.wait_for_capacity):
            print(f"{group.request_path} ({len(group.corners)} corners)")
        return 0

    pin = cr.load_pin()
    pdk = sim_common.check_pdk_and_ngspice(pin, False, require_ngspice=False)
    records, _, corners, md, js, net = sim_common.setup_record_paths(HERE, record_id)
    work.mkdir(parents=True, exist_ok=False)
    local_tools = cr.tool_versions() | {"klt": cr.first_line(["klt", "--version"])}

    def execute(points, logs):
        results, blockers, extra = batch_sim.execute(
            exp, pin, pdk, points, body, cr.SPICEINIT_FILE.read_text(), work, logs,
            cr.REPO_ROOT, screen.TIMEOUT_S, cr.evaluate_measurements, local_tools,
            capacity_wait_s=args.wait_for_capacity, enforce_job_ceiling=True,
            runner=screen.submit_for(args.wait_for_capacity),
        )
        screen.add_operating_point(results, CHECK, "forward")
        base_iq = json.loads(screen.IQ_RECORD.read_text())
        screen.add_current_delta(results, {
            row["corner_id"]: m["value"] * 1e6
            for row in base_iq["corners"] for m in row["measurements"]
            if m["name"] == "iq" and m["pass"]
        })
        extra["iq_baseline_record"] = str(screen.IQ_RECORD.relative_to(cr.REPO_ROOT))
        return results, blockers, extra

    source = str(screen.snapshot(BENCH).relative_to(cr.REPO_ROOT))
    _, passed = sim_common.run_matrix_and_write_record(
        cr, exp=exp, matrix=matrix, is_subset=True,
        subset_reason=subset_reason(args.pin_code, supplies), pdk=pdk, pin=pin, body=body,
        run_dir=work, corners_dir=corners, records_dir=records, record_md=md, record_json=js,
        snapshot=net, record_id=record_id, git_info=git, now=now,
        args=argparse.Namespace(author=None, supersedes=None, timeout=screen.TIMEOUT_S),
        experiment_fields={
            "slug": SLUG,
            "title": f"divider-tap trim, state {state}, pin at code {args.pin_code:+d}, on {BENCH}",
            "claim": "Divider-tap trim on the #1029 renull-divider, core unchanged (issue "
                     f"#1031): every state-{state} code read on the {BENCH} bench",
            "provenance": "schematic-level SPICE variant of the archived netlist",
            "provenance_source": source,
            "statistical_convention": exp.raw["statistical_convention"],
        },
        links={"testbench": source,
               "manifest": str((exp.dir / "experiment.json").relative_to(cr.REPO_ROOT))},
        record_extra={
            "variant": "divider-tap", "bench": BENCH, "direction": "forward",
            "ladder": {"state": state, "pin_code": args.pin_code, "pin_units_above": pin_j,
                       "codes": list(state_codes(state))},
        },
        execute_matrix=execute,
    )
    return 0 if passed else 2


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except (cr.HarnessError, batch_sim.BatchError, ValueError) as err:
        sys.exit(f"divider-tap trim: {err}")
