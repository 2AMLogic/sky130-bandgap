#!/usr/bin/env python3
"""Screen the large-unit 1:8 PNP pair of issue #1030 on batch.

`large_pair.py` holds the circuit edit. This runner measures one variant on
one bench and, for the temperature-sweep benches, appends a per-sample
operating-point check next to the batch record:

    run_large_pair.py large-pair --bench key-corners      # the five key sweeps
    run_large_pair.py large-pair --bench output-voltage-tc  # survivors: 45 corners
    run_large_pair.py large-pair --bench psrr-dc
    run_large_pair.py large-pair --bench startup-stability

`large-pair` is the candidate: the edited core, its output divider and the
stock startup injector, whose clamp removes the core's high-current state.
`large-pair-bare` drops the injector. `stock-k` and `stock-k-injector` are the
unedited core without and with it, the regression pair for the remedy.
Exit 0 means the batch grades and every operating-point check passed, 2 a
measured failure, 1 a run error. --dry-run prepares requests without
submitting.
"""

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SIM = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(SIM / "bin"))

import batch_sim  # noqa: E402
import large_pair as lp  # noqa: E402
import run_candidates as rc  # noqa: E402
import sim_common  # noqa: E402

cr = rc.cr
SNAPSHOTS = {
    "output-voltage-tc": SIM / "output-voltage-tc/netlist-snapshots/20261112-072452-f9871d93.spice",
    "psrr-dc": SIM / "psrr-dc/netlist-snapshots/20261112-073424-f9871d93.spice",
    # The December snapshot: it carries VPREF (`i_ref_clamp`) and the current injector.
    "startup-stability": SIM / "startup-stability/netlist-snapshots/20261215-005818-7aa95ae9.spice",
}
BENCHES = ("key-corners", *SNAPSHOTS)
KEY_SWEEPS = (("tt", 3.3), ("sf", 3.3), ("fs", 3.3), ("ff", 2.97), ("fs", 2.97))
KEY_OUTER_C = 27  # the in-deck sweep is the same deck at every outer temperature
VARIANTS = {
    "large-pair": {"edit": {}, "injector": True},
    "large-pair-bare": {"edit": {}, "injector": False},
    "stock-k": {"edit": None, "injector": False},
    "stock-k-injector": {"edit": None, "injector": True},
}
CORE_INSTANCE = "XBG VREF GDRV VDD 0 bandgap_core"
INJECTOR_INSTANCE = "XSU GDRV VREF VDD 0 startup_injector"
SAMPLES = 16
GRID = [-40 + 11 * i for i in range(SAMPLES)]
VSPAN = 165.0
N_R2_FINE = 20
LIMITS = {"tc_ppm_lt": 50.0, "vref_v": sim_common.RATIFIED_VREF_WINDOW_V, "iq_peak_ua_lt": 50.0}

# Operating-point checks. None reads a screen limit; README "Operating-point
# checks" in the probe directory gives the measured values on both branches.
RAIL_TOL_V = 0.05
LOOP_GAP_MAX_V = 5e-3  # regulated <= 0.2 mV, high-current state 146-149 mV
LEG_MATCH = 0.02
VBE_RANGE_V = (0.2, 1.2)
VBE_GAP_MAX_V = 0.2
DRIVE_MAX_V = 1.8  # VDD - GDRV: regulated <= 1.5 V, high-current state 2.24 V
HEADROOM_MIN_V = 0.5  # VDD - core output: regulated >= 1.7 V, high-current state 0.14 V


def injector_subckt():
    """The stock `startup_injector` block of the pinned startup snapshot."""
    lines = cr.netlist_body(SNAPSHOTS["startup-stability"])
    start = lines.index(next(ln for ln in lines if ln.startswith(".subckt startup_injector ")))
    return lines[start : lines.index(".ends", start) + 1]


def variant_body(bench, variant):
    """The bench's pinned snapshot with the variant's cards."""
    spec = VARIANTS[variant]
    base = cr.netlist_body(SNAPSHOTS["output-voltage-tc" if bench == "key-corners" else bench])
    out = base if spec["edit"] is None else lp.body(base, **spec["edit"])
    if spec["injector"] and bench != "startup-stability":  # that bench draws its own
        if out.count(CORE_INSTANCE) != 1:
            raise ValueError(f"expected exactly one core instance: {CORE_INSTANCE}")
        at = out.index(CORE_INSTANCE) + 1
        out = out[:at] + [INJECTOR_INSTANCE] + out[at:] + injector_subckt()
    return out


def core_node(variant):
    """The core's own output: VCORE behind the divider, else the VOUT pin."""
    return "v(vref)" if VARIANTS[variant]["edit"] is None else "v(xbg.vcore)"


def head_mult(variant):
    """Replica counts behind each head-chain drop (`n_r1_ov`, `n_r2_ov`)."""
    n_r2 = 51 if VARIANTS[variant]["edit"] is None else lp.N_R2
    r2 = n_r2 - 0.5 * N_R2_FINE / lp.UNIT_UM + N_R2_FINE - 1
    return {"r1": lp.N_R1 - 1, "r2a": r2, "r2b": r2}


def sample_measurements(variant):
    """Eleven circuit quantities per sweep sample, then sweep-wide guards
    that fail the batch record itself when a sample leaves regulation."""
    core = core_node(variant)
    out = []
    for i in range(SAMPLES):
        vectors = {
            "vref": "v(vref)", "va": "v(xbg.va)", "vb": "v(xbg.vb)", "vbq": "v(xbg.vbq)",
            "gdrv": "v(gdrv)", "tail": "v(xbg.tail)", "core": core,
        }
        out += [cr.Measurement(f"{name}_s{i}", f"{expr}[{i}]", "V") for name, expr in vectors.items()]
        out.append(cr.Measurement(f"iq_s{i}", f"-i(v1)[{i}]*1e6", "uA"))
        for leg, node, far in (("r1", "vbq", "r1_hd2"), ("r2a", "va", "r2a_hd2"), ("r2b", "vb", "r2b_hd2")):
            out.append(cr.Measurement(f"head_{leg}_s{i}", f"v(xbg.{node})[{i}]-v(xbg.{far})[{i}]", "V"))
    out += [
        cr.Measurement("loop_gap_max", "maximum(abs(v(xbg.va)-v(xbg.vb)))", "V", max=LOOP_GAP_MAX_V),
        cr.Measurement("drive_max", "maximum(v(vdd)-v(gdrv))", "V", max=DRIVE_MAX_V),
        cr.Measurement("headroom_min", f"minimum(v(vdd)-{core})", "V", min=HEADROOM_MIN_V),
    ]
    return out


def experiment(bench, variant):
    """The pinned bench, its matrix and the reason it is a subset (or '')."""
    if bench in ("key-corners", "output-voltage-tc"):
        exp, matrix = rc.experiment("output-voltage-tc")
        exp.measurements += sample_measurements(variant)
        if bench == "key-corners":
            matrix = [cr.Corner(process, KEY_OUTER_C, supply) for process, supply in KEY_SWEEPS]
            return exp, matrix, (
                "Issue #1030 key-corner screen: five process/supply sweeps at one outer "
                "temperature; the in-deck -40..125 C sweep is the same deck at every outer temperature."
            )
        return exp, matrix, ""
    exp, matrix = rc.experiment(bench)
    if bench == "startup-stability":
        # run_candidates drops the manifest's XREF-clamp self-check when its own
        # pinned startup snapshot has no VPREF probe. This runner pins the
        # December snapshot, which has the probe, so the check stays graded.
        if "VPREF " not in SNAPSHOTS[bench].read_text():
            raise cr.HarnessError(f"{SNAPSHOTS[bench].name} has no VPREF probe for i_ref_clamp")
        kept = {m.name: m for m in exp.measurements}
        exp.measurements = [kept.get(m.name, m) for m in cr.load_experiment(exp.dir).measurements]
    return exp, matrix, "Binding baseline corners for the survivor regression."


# --------------------------------------------------------------------------
# per-sample operating-point check
# --------------------------------------------------------------------------


def operating_point(sample, supply_v, mult):
    """Checks for one sample (`sample` maps plain names to V or uA)."""
    if any(v is None for v in sample.values()):
        return {"verdict": "missing", "failed": sorted(k for k, v in sample.items() if v is None)}
    legs = [abs(sample[f"head_{leg}"]) / mult[leg] for leg in ("r1", "r2a", "r2b")]
    nodes = [sample[k] for k in ("vref", "va", "vb", "vbq", "gdrv", "tail", "core")]
    checks = {
        "rails": all(-RAIL_TOL_V <= v <= supply_v + RAIL_TOL_V for v in nodes),
        "supply_delivers": sample["iq"] > 0,
        "loop_balanced": abs(sample["va"] - sample["vb"]) <= LOOP_GAP_MAX_V,
        "legs_equal": max(legs) > 0 and max(legs) - min(legs) <= LEG_MATCH * max(legs),
        "pnp_forward": all(VBE_RANGE_V[0] < sample[k] < VBE_RANGE_V[1] for k in ("va", "vbq"))
        and 0 < sample["va"] - sample["vbq"] < VBE_GAP_MAX_V,
        "mirror_drive": supply_v - sample["gdrv"] <= DRIVE_MAX_V,
        "output_headroom": supply_v - sample["core"] >= HEADROOM_MIN_V,
    }
    failed = [name for name, ok in checks.items() if not ok]
    return {"verdict": "off_branch" if failed else "regulated", "failed": failed}


def grade_corner(corner, mult):
    """Screen grade for one sweep, rebuilt from its own per-sample values."""
    values = {m["name"]: m["value"] for m in corner.get("measurements", [])}
    names = ("vref", "iq", "va", "vb", "vbq", "gdrv", "tail", "core", "head_r1", "head_r2a", "head_r2b")
    samples = [{n: values.get(f"{n}_s{i}") for n in names} for i in range(SAMPLES)]
    points = [operating_point(s, corner["supply_v"], mult) for s in samples]
    out = {
        "corner_id": corner["corner_id"],
        "process": corner["process"],
        "supply_v": corner["supply_v"],
        "outer_temperature_c": corner["temperature_c"],
        "samples": [
            {"temperature_c": t, **p, **{k: s[k] for k in ("vref", "iq", "gdrv", "tail", "core")},
             "loop_gap": None if None in (s["va"], s["vb"]) else abs(s["va"] - s["vb"])}
            for t, s, p in zip(GRID, samples, points)
        ],
        "flagged": [{"temperature_c": t, **p} for t, p in zip(GRID, points) if p["verdict"] != "regulated"],
        "batch_pass": bool(corner.get("pass")),
    }
    vrefs, iqs = [s["vref"] for s in samples], [s["iq"] for s in samples]
    if None in vrefs or None in iqs:
        return out | {"grade": "no_claim", "reasons": ["missing samples"]}
    vref27 = vrefs[6] + (27 - GRID[6]) / (GRID[7] - GRID[6]) * (vrefs[7] - vrefs[6])
    lo, hi = LIMITS["vref_v"]
    out |= {
        "vref_min": min(vrefs), "vref_27": vref27, "vref_max": max(vrefs),
        "tc_ppm": (max(vrefs) - min(vrefs)) / (vref27 * VSPAN) * 1e6, "iq_peak_ua": max(iqs),
    }
    reasons = []
    if out["flagged"]:
        reasons.append(f"{len(out['flagged'])} sample(s) off the regulated branch")
    if not out["tc_ppm"] < LIMITS["tc_ppm_lt"]:
        reasons.append("box TC")
    if not (lo <= out["vref_min"] and out["vref_max"] <= hi):
        reasons.append("VREF window")
    if not out["iq_peak_ua"] < LIMITS["iq_peak_ua_lt"]:
        reasons.append("peak Iq")
    if not reasons and not out["batch_pass"]:
        reasons.append("the batch record fails this sweep")  # e.g. its sample-count guard
    return out | {"grade": "fail" if reasons else "pass", "reasons": reasons}


def check_markdown(check):
    lines = [
        f"# Operating-point check: `{check['variant']}` on `{check['bench']}`",
        "",
        f"Derived from batch record [`{check['source_record']}`]({check['source_record']}.md). "
        f"Verdict: **{'PASS' if check['pass'] else 'FAIL'}** "
        f"({sum(c['grade'] == 'pass' for c in check['corners'])} of {len(check['corners'])} sweeps pass).",
        "",
        "Limits: box TC < 50 ppm/°C, VREF within 1.176–1.224 V at every sample, peak Iq < 50 µA. "
        "A sample is `regulated` when all seven checks hold: nodes within 50 mV of the rails, supply "
        f"current out of V1, |VA − VB| ≤ {LOOP_GAP_MAX_V * 1e3:g} mV, the three leg currents within "
        f"{LEG_MATCH:.0%}, both emitter junctions forward (0.2–1.2 V, 0 < VA − VBQ < 0.2 V), "
        f"VDD − GDRV ≤ {DRIVE_MAX_V:g} V and VDD − core output ≥ {HEADROOM_MIN_V:g} V. "
        "Any missing or off-branch sample fails its sweep.",
        "",
        "| Sweep | VREF min | VREF 27 °C | VREF max | Box TC (ppm/°C) | Peak Iq (µA) | Regulated samples | Grade |",
        "|---|---:|---:|---:|---:|---:|---:|---|",
    ]
    for c in check["corners"]:
        ok = SAMPLES - len(c["flagged"])
        if "tc_ppm" in c:
            nums = f"{c['vref_min']:.6f} | {c['vref_27']:.6f} | {c['vref_max']:.6f} | {c['tc_ppm']:.2f} | {c['iq_peak_ua']:.2f}"
        else:
            nums = "– | – | – | – | –"
        grade = c["grade"] + (f" ({'; '.join(c['reasons'])})" if c["reasons"] else "")
        lines.append(f"| `{c['corner_id']}` | {nums} | {ok} of {SAMPLES} | {grade} |")
    flagged = [(c["corner_id"], f) for c in check["corners"] for f in c["flagged"]]
    lines += ["", "## Flagged samples", ""]
    if flagged:
        lines += ["| Sweep | Sample (°C) | Verdict | Failed checks |", "|---|---:|---|---|"]
        lines += [f"| `{cid}` | {f['temperature_c']} | {f['verdict']} | {', '.join(f['failed'])} |" for cid, f in flagged]
    else:
        lines.append("None: every sample of every sweep is on the regulated branch.")
    r = check["regulated_ranges"]
    lines += [
        "",
        "## Measured ranges over the regulated samples",
        "",
        f"|VA − VB| {r['loop_gap_mv'][0]:.3f}–{r['loop_gap_mv'][1]:.3f} mV, "
        f"VDD − GDRV {r['drive_v'][0]:.3f}–{r['drive_v'][1]:.3f} V, "
        f"VDD − core output {r['headroom_v'][0]:.3f}–{r['headroom_v'][1]:.3f} V.",
        "",
    ]
    return "\n".join(lines)


def write_check(record_json, variant, bench):
    """Append `<record id>-check.{json,md}` beside the batch record."""
    record = json.loads(record_json.read_text())
    corners = [grade_corner(c, head_mult(variant)) for c in record["corners"]]
    good = [(c["supply_v"], s) for c in corners for s in c["samples"] if s["verdict"] == "regulated"]
    span = lambda xs: [min(xs), max(xs)] if xs else [float("nan")] * 2  # noqa: E731
    check = {
        "source_record": record_json.stem,
        "variant": variant,
        "bench": bench,
        "limits": LIMITS,
        "pass": all(c["grade"] == "pass" for c in corners),
        "regulated_ranges": {
            "loop_gap_mv": span([s["loop_gap"] * 1e3 for _, s in good]),
            "drive_v": span([v - s["gdrv"] for v, s in good]),
            "headroom_v": span([v - s["core"] for v, s in good]),
        },
        "corners": corners,
    }
    for suffix, text in ((".json", json.dumps(check, indent=1, sort_keys=True) + "\n"), (".md", check_markdown(check))):
        path = record_json.with_name(record_json.stem + "-check" + suffix)
        if path.exists():
            raise cr.HarnessError(f"refusing to overwrite {path}")
        path.write_text(text)
    return check


# --------------------------------------------------------------------------
# batch run
# --------------------------------------------------------------------------


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("variant", choices=VARIANTS)
    parser.add_argument("--bench", choices=BENCHES, default="key-corners")
    parser.add_argument("--wait-for-capacity", type=int, default=rc.WAIT_S, metavar="SECONDS")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    exp, matrix, subset_reason = experiment(args.bench, args.variant)
    body = variant_body(args.bench, args.variant)
    stamp, git, now = sim_common.new_record_id()
    record_id = f"{stamp}-{args.variant}-{args.bench}"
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

    sources = [SNAPSHOTS["output-voltage-tc" if args.bench == "key-corners" else args.bench]]
    if VARIANTS[args.variant]["injector"] and args.bench != "startup-stability":
        sources.append(SNAPSHOTS["startup-stability"])
    source = " + ".join(str(p.relative_to(cr.REPO_ROOT)) for p in sources)
    _, passed = sim_common.run_matrix_and_write_record(
        cr, exp=exp, matrix=matrix, is_subset=bool(subset_reason), subset_reason=subset_reason,
        pdk=pdk, pin=pin, body=body, run_dir=work, corners_dir=corners, records_dir=records,
        record_md=md, record_json=js, snapshot=net, record_id=record_id, git_info=git, now=now,
        args=argparse.Namespace(author=None, supersedes=None, timeout=rc.TIMEOUT_S),
        experiment_fields={
            "slug": HERE.name,
            "title": f"{args.variant} on {args.bench}",
            "claim": f"Issue #1030 variant {args.variant} measured on the {args.bench} bench",
            "provenance": "schematic-level SPICE variant of the archived netlist",
            "provenance_source": source,
            "statistical_convention": exp.raw["statistical_convention"],
        },
        links={
            "testbench": str(sources[0].relative_to(cr.REPO_ROOT)),
            "manifest": str((exp.dir / "experiment.json").relative_to(cr.REPO_ROOT)),
        },
        record_extra={"variant": args.variant, "bench": args.bench},
        execute_matrix=execute,
    )
    if args.bench in ("key-corners", "output-voltage-tc"):
        check = write_check(js, args.variant, args.bench)
        print(f"operating-point check: {'PASS' if check['pass'] else 'FAIL'}")
        passed = passed and check["pass"]
    return 0 if passed else 2


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except (cr.HarnessError, batch_sim.BatchError, ValueError) as err:
        sys.exit(f"large-pair screen: {err}")
