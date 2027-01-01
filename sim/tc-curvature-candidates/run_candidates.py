#!/usr/bin/env python3
"""Screen one TC variant with the pinned output-voltage-tc bench on batch.

Run each variant once. For survivors, repeat with --bench psrr-dc and
--bench startup-stability. --dry-run prepares requests without submitting;
--wait-for-capacity SECONDS lengthens the per-job wait on a saturated fleet.
--key-corners runs the five-corner subset first and adds its stop rule;
--reverse walks the same temperature grid from 125 C.
Exit 0 means the selected bench passed, 2 a measured failure, 1 a run error.
"""

import argparse
import json
import math
import sys
from functools import partial
from pathlib import Path

HERE = Path(__file__).resolve().parent
SIM = HERE.parent
sys.path.insert(0, str(SIM / "bin"))
sys.path.insert(0, str(HERE / "qualification"))

import batch_sim
import qualify_mixed_r1 as qualify
import res_array_common
import sim_common

cr = sim_common.load_corner_run()
SNAPSHOTS = {
    "output-voltage-tc": "20261112-072452-f9871d93",
    "psrr-dc": "20261112-073424-f9871d93",
    "startup-stability": "20261111-234331-ebc9a64b",
}
VARIANTS = ("unit-pair", "mixed-r1", "hot-pnp", "renull-divider")
SMALL = "sky130_fd_pr__pnp_05v5_W0p68L0p68"
Q2 = (
    "XQ2 VSS VSS VBQ sky130_fd_pr__pnp_05v5_W3p40L3p40 m='n_pnp_ptat' mult='n_pnp_ptat'"
)
R1 = "XR1 R1_HD2 VB VSS sky130_fd_pr__res_high_po W='r_w' L='r_lseg*n_r1-n_r1_ov*r_ov_seg' mult=1 m=1"
MPOUT = (
    "XMPOUT VOUT GDRV VDD VDD sky130_fd_pr__pfet_g5v0d10v5 L=2 W=8 nf=1 ad=2.32 as=2.32 "
    "pd=16.58 ps=16.58 nrd=0.03625 nrs=0.03625 sa=0 sb=0 sd=0 mult='m_out' m='m_out'"
)
R2_LEGS = [
    f"XR2{leg} R2{leg}_HD2 VOUT VSS sky130_fd_pr__res_high_po W='r_w' "
    "L='r_lseg*n_r2+r_lseg_trim*n_r2_trim-n_r2_ov*r_ov_seg' mult=1 m=1"
    for leg in "AB"
]
# renull-divider (issue #1029). Each R2 leg is 55 coarse + 22 fine units, which
# the core's own parameters express as n_r2 = 55 + 22 * r_lseg_trim / r_lseg.
# The output divider is DIVIDER_UNITS[0] units from the regulated node to the
# tap and DIVIDER_UNITS[1] from the tap to ground, all of one 1 x 5 um geometry.
RENULL_R2_UNITS = {"coarse": 55, "fine": 22}
DIVIDER_UNITS = (14, 246)
DIVIDER_UNIT_UM = 5
# Variants whose TC records carry the per-sample operating-point check: the
# head-chain replica counts (the netlist's n_*_ov) that scale each leg's drop
# to one unit, and the nodes checked against the rails beside the tap.
OPERATING_POINT = {
    "renull-divider": {"head": {"r1": 6, "r2a": 76, "r2b": 76}, "nodes": ("vcore",)}
}
TEMP_GRID = range(-40, 125 + 1, 11)
DIRECTIONS = {"forward": TEMP_GRID, "reverse": TEMP_GRID[::-1]}
# Key-corner screen (issue #1029). The temperature sweep is inside the deck,
# so one outer temperature covers each process/supply pair.
KEY_CORNERS = (("tt", 3.3), ("sf", 3.3), ("fs", 3.3), ("ff", 2.97), ("fs", 2.97))
KEY_TEMP_C = 27
STOP_TC_PPM = 45.0
KEY_REASON = (
    "Key-corner screen before the 45-corner matrix (issue #1029): tt, sf and fs at "
    "3.30 V, ff and fs at 2.97 V, one outer temperature each because the "
    "temperature sweep is inside the deck. Stop rule: the screen stops if any "
    f"corner reads tc_stop_ppm >= {STOP_TC_PPM:g} ppm/degC or has a sample off "
    "the regulated operating point (samples_on_branch below 16)."
)
IQ_RECORD = SIM / "quiescent-current/records/20261112-074405-f9871d93.json"
WAIT_S = 600
TIMEOUT_S = 150  # baseline worst engine times: 20.7 s TC, 26.8 s startup


def submit_for(wait_s):
    """The `klt sim` runner for one capacity-wait budget, in seconds."""
    return partial(batch_sim.run_klt, wait_for_capacity=wait_s)


submit = submit_for(WAIT_S)


def snapshot(bench):
    return SIM / bench / "netlist-snapshots" / (SNAPSHOTS[bench] + ".spice")


def variant_body(base, variant):
    """Edit only the exact device/parameter cards in the archived core."""
    if variant == "unit-pair":
        edits = {Q2: [f"XQ2 VSS VSS VBQ {SMALL} m=80 mult=80"]}
    elif variant == "mixed-r1":
        edits = {
            ".param n_r1=7": [".param n_r1=3"],
            R1: [
                R1.replace("R1_HD2 VB ", "R1_HD2 MIX "),
                "XTC_R1 MIX VB VSS sky130_fd_pr__res_xhigh_po W=1 L=3.77 mult=1 m=1",
            ],
        }
    elif variant == "hot-pnp":
        edits = {
            Q2: [
                Q2,
                *res_array_common.chain_lines("TC_RE", "VOUT", "TC_E", [5] * 3, "VSS"),
                f"XTC_Q VSS VA TC_E {SMALL} m=1 mult=1",
            ]
        }
    elif variant == "renull-divider":
        # The subcircuit's VOUT pin becomes the divider tap, so every bench
        # grades (and the startup injector senses) the scaled output. The
        # regulated node moves to the internal net VCORE. Its .nodeset is a
        # DC-solver seed like the testbench's own seed on the tap. Without it
        # the tt / 3.30 V sweep falls back to gmin stepping 9 times instead of
        # once and lands within 1 uV of the same 16 points
        # (probes/20270101-renull-divider).
        to_core = lambda card: card.replace(" VOUT ", " VCORE ")
        top, bottom = ([DIVIDER_UNIT_UM] * n for n in DIVIDER_UNITS)
        edits = {
            ".param n_r2=51": [".param n_r2=57.2"],
            ".param n_r2_fine=20": [f".param n_r2_fine={RENULL_R2_UNITS['fine']}"],
            MPOUT: [to_core(MPOUT)],
            R2_LEGS[0]: [to_core(R2_LEGS[0])],
            R2_LEGS[1]: [
                to_core(R2_LEGS[1]),
                *res_array_common.chain_lines("TC_DT", "VCORE", "VOUT", top, "VSS"),
                *res_array_common.chain_lines("TC_DB", "VOUT", "VSS", bottom, "VSS"),
                ".nodeset v(VCORE)=1.268",
            ],
        }
    else:
        raise ValueError(f"unknown variant {variant}")
    for card in edits:
        if base.count(card) != 1:
            raise ValueError(f"expected exactly one core card: {card}")
    return [line for original in base for line in edits.get(original, [original])]


def sample_vectors(index, nodes=()):
    """Per-sample circuit quantities; index 0..15 is the sweep position.

    The leg currents are evidenced by the head-chain drops of the chained
    resistor model (`v(vbq) - v(r1_hd2)` and the two R2 equivalents): each is
    the leg current times a known multiple of one unit replica, so equal drops
    in proportion mean equal leg currents. The E-source branch vectors
    themselves (`e.xbg.er1_hd#branch`) carry three-part hierarchical names that
    `klt sim` reads as step references and refuses, so they stay local-only.
    `nodes` names further core nodes to record, such as a variant's own
    regulated node.
    """
    out = [
        cr.Measurement(f"vref_s{index}", f"v(vref)[{index}]", "V"),
        cr.Measurement(f"iq_s{index}", f"-i(v1)[{index}]*1e6", "uA"),
        cr.Measurement(
            f"loop_gap_s{index}", f"abs(v(xbg.va)[{index}]-v(xbg.vb)[{index}])", "V"
        ),
        cr.Measurement(
            f"vbe_gap_s{index}", f"v(xbg.va)[{index}]-v(xbg.vbq)[{index}]", "V"
        ),
    ]
    for node in ("va", "vb", "vbq", *nodes):
        out.append(cr.Measurement(f"{node}_s{index}", f"v(xbg.{node})[{index}]", "V"))
    for leg, node, gate in (("r1", "vbq", "r1_hd2"), ("r2a", "va", "r2a_hd2"), ("r2b", "vb", "r2b_hd2")):
        out.append(
            cr.Measurement(
                f"head_{leg}_s{index}",
                f"v(xbg.{node})[{index}]-v(xbg.{gate})[{index}]",
                "V",
            )
        )
    return out


def branch_measurements(nodes=()):
    """Per-sample vectors, then sweep-wide extremes that flag a corner even if
    the per-index expressions cannot be evaluated."""
    out = []
    for index in range(len(TEMP_GRID)):
        out += sample_vectors(index, nodes)
    out += [
        cr.Measurement("va_min", "minimum(v(xbg.va))", "V"),
        cr.Measurement("vb_max", "maximum(v(xbg.vb))", "V"),
        cr.Measurement("vbq_min", "minimum(v(xbg.vbq))", "V"),
        cr.Measurement("loop_gap_max", "maximum(abs(v(xbg.va)-v(xbg.vb)))", "V"),
    ]
    return out


def add_operating_point(results, check, direction):
    """Grade each corner's 16 samples with the qualification's five circuit
    checks. A sample off the regulated operating point is a non-physical
    solver result, not a measurement, so it fails the corner and is named."""
    for row in results:
        samples = qualify.record_samples(row, direction, check["nodes"])
        off = []
        for temperature_c, sample in zip(TEMP_GRID, samples):
            failed = qualify.branch_checks(
                sample, row["supply_v"], check["head"], check["nodes"]
            )["failed"]
            if failed:
                off.append({"temperature_c": temperature_c, "failed": failed})
        row["operating_point"] = {"on_branch": len(samples) - len(off), "off_branch": off}
        row["measurements"].append(
            {
                "name": "samples_on_branch",
                "unit": "",
                "expr": "samples passing rails, supply_delivers, loop_balanced, "
                "legs_equal and pnp_forward",
                "value": len(samples) - len(off),
                "min": len(samples),
                "max": len(samples),
                "pass": not off,
                "reason": "; ".join(
                    f"non-physical sample at {s['temperature_c']} C ({', '.join(s['failed'])})"
                    for s in off
                ),
            }
        )
        row["pass"] = row["pass"] and not off


def experiment(bench, direction="forward", key_corners=False):
    exp = cr.load_experiment(SIM / bench)
    if bench != "output-voltage-tc" and (direction != "forward" or key_corners):
        raise ValueError("--key-corners and --reverse apply to output-voltage-tc only")
    if bench == "output-voltage-tc":
        # The ratified upper limits are strict. The shared grader uses <=.
        upper = math.nextafter(50.0, -math.inf)
        next(m for m in exp.measurements if m.name == "tc_ppm").max = upper
        exp.raw["deck"]["analyses"].append("meas dc supply27 FIND i(v1) AT=27")
        exp.measurements += [
            cr.Measurement("iq_peak_ua", "-minimum(i(v1))*1e6", "uA", max=upper),
            cr.Measurement("iq_floor_ua", "-maximum(i(v1))*1e6", "uA", min=1),
            cr.Measurement("iq_cold_ua", "-i(v1)[0]*1e6", "uA"),
            cr.Measurement("iq_27_ua", "-supply27*1e6", "uA"),
            cr.Measurement("iq_hot_ua", "-i(v1)[15]*1e6", "uA"),
        ]
        grid = DIRECTIONS[direction]
        exp.raw["deck"]["analyses"][0] = f"dc temp {grid[0]} {grid[-1]} {grid.step}"
        for m in exp.measurements:
            if m.name in ("iq_cold_ua", "iq_hot_ua"):
                edge = TEMP_GRID[0] if m.name == "iq_cold_ua" else TEMP_GRID[-1]
                m.expr = f"-i(v1)[{grid.index(edge)}]*1e6"
        if key_corners:
            tc = next(m for m in exp.measurements if m.name == "tc_ppm")
            stop = math.nextafter(STOP_TC_PPM, -math.inf)
            exp.measurements.append(cr.Measurement("tc_stop_ppm", tc.expr, tc.unit, max=stop))
            matrix = [cr.Corner(process, KEY_TEMP_C, supply) for process, supply in KEY_CORNERS]
        else:
            matrix, _ = cr.build_matrix(exp, cr.parse_args([str(exp.dir)]), cr.load_pin())
    else:
        # One/two binding points cannot grade the stock full-matrix spreads.
        exp.raw["spread_checks"] = []
        if bench == "psrr-dc":
            matrix = [cr.Corner("sf", -40, 2.97)]  # lowest psrr_band_min
            for m in exp.measurements:
                if m.name in ("psrr_dc", "psrr_1k", "psrr_band_min"):
                    m.min = math.nextafter(60.0, math.inf)
        else:
            # Smallest traversal current and largest injector standing current.
            matrix = [cr.Corner("ss", 125, 2.97), cr.Corner("ff", 125, 3.63)]
            # The manifest self-checks the XREF clamp of issue #908 through its
            # VPREF probe. A pinned snapshot without that clamp has nothing to
            # read, and the check would fail every corner as "not found".
            if "VPREF " not in snapshot(bench).read_text():
                exp.measurements = [m for m in exp.measurements if "i(vpref)" not in m.expr]
    return exp, matrix


def requests(exp, matrix, body, path, wait_s=WAIT_S):
    return batch_sim.build_groups(
        exp,
        cr.load_pin(),
        matrix,
        body,
        cr.SPICEINIT_FILE.read_text(),
        path,
        TIMEOUT_S,
        capacity_wait_s=wait_s,
        runner_version_check="enforce",
        poll_interval_s=30,
        enforce_job_ceiling=True,
    )


def add_current_delta(results, baseline_ua):
    """Compare cold, room (interpolated), or hot supply current at the same PVT."""
    names = {-40: "iq_cold_ua", 27: "iq_27_ua", 125: "iq_hot_ua"}
    for row in results:
        name = names[row["temperature_c"]]
        current = next(m["value"] for m in row["measurements"] if m["name"] == name)
        stock = baseline_ua[row["corner_id"]]
        row["measurements"].append(
            {
                "name": "iq_delta_ua",
                "unit": "uA",
                "expr": f"{name} - {stock:g} uA (archived stock operating point)",
                "value": None if current is None else current - stock,
                "min": None,
                "max": None,
                "pass": current is not None,
                "reason": "" if current is not None else "missing candidate current",
            }
        )


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("variant", choices=VARIANTS)
    parser.add_argument("--bench", choices=SNAPSHOTS, default="output-voltage-tc")
    parser.add_argument("--backend", choices=["batch"], default="batch")
    parser.add_argument(
        "--wait-for-capacity",
        type=int,
        default=WAIT_S,
        metavar="SECONDS",
        help="per-job wait for fleet capacity (default: %(default)s; a saturated "
        "shared fleet refused 8 of 9 jobs after it on 2026-12-19)",
    )
    parser.add_argument(
        "--key-corners",
        action="store_true",
        help="output-voltage-tc only: the five key corners, with the stop rule",
    )
    parser.add_argument(
        "--reverse",
        action="store_true",
        help="output-voltage-tc only: walk the temperature grid from 125 C down",
    )
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    direction = "reverse" if args.reverse else "forward"
    exp, matrix = experiment(args.bench, direction, args.key_corners)
    tc_bench = args.bench == "output-voltage-tc"
    check = OPERATING_POINT.get(args.variant) if tc_bench else None
    if check:
        exp.measurements += branch_measurements(check["nodes"])
    base = snapshot(args.bench)
    body = variant_body(cr.netlist_body(base), args.variant)
    stamp, git, now = sim_common.new_record_id()
    record_id = f"{stamp}-{args.variant}-{args.bench}"
    record_id += "-key-corners" * args.key_corners + "-reverse" * args.reverse
    work = (
        cr.BUILD_DIR / HERE.name / ("preview" if args.dry_run else "runs") / record_id
    )
    if args.dry_run:
        for group in requests(exp, matrix, body, work, wait_s=args.wait_for_capacity):
            print(f"{group.request_path} ({len(group.corners)} corners)")
        return 0

    pin = cr.load_pin()
    pdk = sim_common.check_pdk_and_ngspice(pin, False, require_ngspice=False)
    records, _, corners, md, js, net = sim_common.setup_record_paths(HERE, record_id)
    work.mkdir(parents=True, exist_ok=False)
    local_tools = cr.tool_versions() | {"klt": cr.first_line(["klt", "--version"])}

    def execute(points, logs):
        results, blockers, extra = batch_sim.execute(
            exp,
            pin,
            pdk,
            points,
            body,
            cr.SPICEINIT_FILE.read_text(),
            work,
            logs,
            cr.REPO_ROOT,
            TIMEOUT_S,
            cr.evaluate_measurements,
            local_tools,
            capacity_wait_s=args.wait_for_capacity,
            enforce_job_ceiling=True,
            runner=submit_for(args.wait_for_capacity),
        )

        if check:
            add_operating_point(results, check, direction)
        if tc_bench:
            base_iq = json.loads(IQ_RECORD.read_text())
            baseline = {
                row["corner_id"]: m["value"] * 1e6
                for row in base_iq["corners"]
                for m in row["measurements"]
                if m["name"] == "iq" and m["pass"]
            }
            add_current_delta(results, baseline)
            extra["iq_baseline_record"] = str(IQ_RECORD.relative_to(cr.REPO_ROOT))
        return results, blockers, extra

    subset = not tc_bench or args.key_corners
    source = str(base.relative_to(cr.REPO_ROOT))
    _, passed = sim_common.run_matrix_and_write_record(
        cr,
        exp=exp,
        matrix=matrix,
        is_subset=subset,
        subset_reason=KEY_REASON
        if args.key_corners
        else "Binding baseline corners for the survivor regression."
        if subset
        else "",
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
        args=argparse.Namespace(author=None, supersedes=None, timeout=TIMEOUT_S),
        experiment_fields={
            "slug": HERE.name,
            "title": f"{args.variant} on {args.bench}",
            "claim": f"Candidate {args.variant} measured on the {args.bench} bench",
            "provenance": "schematic-level SPICE variant of the archived netlist",
            "provenance_source": source,
            "statistical_convention": exp.raw["statistical_convention"],
        },
        links={
            "testbench": source,
            "manifest": str((exp.dir / "experiment.json").relative_to(cr.REPO_ROOT)),
        },
        record_extra={"variant": args.variant, "bench": args.bench}
        | ({"direction": direction} if tc_bench else {}),
        execute_matrix=execute,
    )
    return 0 if passed else 2


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except (cr.HarnessError, batch_sim.BatchError, ValueError) as err:
        sys.exit(f"TC screen: {err}")
