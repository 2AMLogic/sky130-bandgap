#!/usr/bin/env python3
"""Screen the large-unit 1:8 PNP pair of issue #1030 on batch.

`large_pair.py` holds the circuit edit. This runner measures one variant on
one bench. For the temperature-sweep benches it grades every sample's
operating point before the batch record is written, so that record carries the
verdict, and appends the per-sample check next to it:

    run_large_pair.py large-pair --bench key-corners      # the five key sweeps
    run_large_pair.py large-pair --bench output-voltage-tc  # survivors: 45 corners
    run_large_pair.py large-pair --bench psrr-dc
    run_large_pair.py large-pair --bench startup-stability

`large-pair` is the candidate: the edited core, its output divider and the
stock startup injector, whose clamp removes the core's high-current state.
`large-pair-bare` drops the injector. `stock-k` and `stock-k-injector` are the
unedited core without and with it, the regression pair for the remedy. The
startup bench draws its own injector and grades only the core behind it, so it
refuses the variants without one.
`low-gain` and `low-gain-bare` are the same two configurations of issue #956's
variant (`low_gain.py`): a larger Q2, a smaller K and a narrow-unit divider.
Exit 0 means the batch grades and every operating-point check passed, 2 a
measured failure, 1 a run error. --dry-run prepares requests without
submitting.
"""

import argparse
import json
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SIM = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(SIM / "bin"))

import batch_sim  # noqa: E402
import large_pair as lp  # noqa: E402
import low_gain as lg  # noqa: E402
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
    "low-gain": {"edit": {}, "injector": True, "core": lg, "issue": 956},
    "low-gain-bare": {"edit": {}, "injector": False, "core": lg, "issue": 956},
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
    if bench == "startup-stability" and not spec["injector"]:
        raise ValueError(
            f"{variant} has no startup-stability run: the bench grades the core with the "
            "injector attached and only records its bare replica (ncross_bare)"
        )
    base = cr.netlist_body(SNAPSHOTS["output-voltage-tc" if bench == "key-corners" else bench])
    out = base if spec["edit"] is None else spec.get("core", lp).body(base, **spec["edit"])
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
    if "core" in VARIANTS[variant]:
        return VARIANTS[variant]["core"].head_counts()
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
                f"Issue #{VARIANTS[variant].get('issue', 1030)} key-corner screen: five process/supply sweeps at one outer "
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
    # Signed, positive into the PNPs: a reversed leg is not an equal one.
    legs = rc.qualify.unit_drops(sample, mult).values()
    nodes = [sample[k] for k in ("vref", "va", "vb", "vbq", "gdrv", "tail", "core")]
    checks = {
        "rails": all(-RAIL_TOL_V <= v <= supply_v + RAIL_TOL_V for v in nodes),
        "supply_delivers": sample["iq"] > 0,
        "loop_balanced": abs(sample["va"] - sample["vb"]) <= LOOP_GAP_MAX_V,
        "legs_equal": min(legs) > 0 and max(legs) - min(legs) <= LEG_MATCH * max(legs),
        "pnp_forward": all(VBE_RANGE_V[0] < sample[k] < VBE_RANGE_V[1] for k in ("va", "vbq"))
        and 0 < sample["va"] - sample["vbq"] < VBE_GAP_MAX_V,
        "mirror_drive": supply_v - sample["gdrv"] <= DRIVE_MAX_V,
        "output_headroom": supply_v - sample["core"] >= HEADROOM_MIN_V,
    }
    failed = [name for name, ok in checks.items() if not ok]
    return {"verdict": "off_branch" if failed else "regulated", "failed": failed}


def reading(value):
    """A finite number, or None: a NaN or infinity is not a measurement."""
    return value if value is not None and math.isfinite(value) else None


def grade_corner(corner, mult):
    """Screen grade for one sweep, rebuilt from its own per-sample values.
    A quantity the samples cannot give is None, never a number."""
    values = {m["name"]: reading(m["value"]) for m in corner.get("measurements", [])}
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
        **dict.fromkeys(("vref_min", "vref_27", "vref_max", "tc_ppm", "iq_peak_ua")),
    }
    vrefs, iqs = [s["vref"] for s in samples], [s["iq"] for s in samples]
    if None in vrefs or None in iqs:
        return out | {"grade": "no_claim", "reasons": ["missing samples"]}
    vref27 = vrefs[6] + (27 - GRID[6]) / (GRID[7] - GRID[6]) * (vrefs[7] - vrefs[6])
    lo, hi = LIMITS["vref_v"]
    out |= {
        "vref_min": min(vrefs), "vref_27": vref27, "vref_max": max(vrefs),
        "tc_ppm": (max(vrefs) - min(vrefs)) / (vref27 * VSPAN) * 1e6 if vref27 > 0 else None,
        "iq_peak_ua": max(iqs),
    }
    reasons = []
    if out["flagged"]:
        reasons.append(f"{len(out['flagged'])} sample(s) off the regulated branch")
    if out["tc_ppm"] is None:
        reasons.append("box TC unavailable (VREF at 27 °C is not positive)")
    elif not out["tc_ppm"] < LIMITS["tc_ppm_lt"]:
        reasons.append("box TC")
    if not (lo <= out["vref_min"] and out["vref_max"] <= hi):
        reasons.append("VREF window")
    if not out["iq_peak_ua"] < LIMITS["iq_peak_ua_lt"]:
        reasons.append("peak Iq")
    if not reasons and not out["batch_pass"]:
        reasons.append("the batch record fails this sweep")  # e.g. its sample-count guard
    return out | {"grade": "fail" if reasons else "pass", "reasons": reasons}


def grade_rows(rows, variant):
    """Fold the screen grade into the batch rows before they are recorded, so
    the record's verdict and the check's cannot differ."""
    for row in rows:
        graded = grade_corner(row, head_mult(variant))
        flagged, reasons = graded["flagged"], graded["reasons"]
        on_branch = SAMPLES - len(flagged)
        row["operating_point"] = {"on_branch": on_branch, "off_branch": flagged}
        for name, expr, value, want, reason in (
            ("samples_on_branch", "samples passing all seven operating-point checks", on_branch, SAMPLES,
             "; ".join(f"{f['verdict']} at {f['temperature_c']} C"
                       + (f" ({', '.join(f['failed'])})" if f["verdict"] == "off_branch" else "") for f in flagged)),
            ("screen_failures", "screen grade rebuilt from the samples", len(reasons), 0, "; ".join(reasons)),
        ):
            row["measurements"].append({
                "name": name, "unit": "", "expr": expr, "value": value, "min": want, "max": want,
                "pass": value == want, "reason": reason,
            })
        row["pass"] = graded["grade"] == "pass"


def fmt(value, digits):
    return "–" if value is None else f"{value:.{digits}f}"


def check_markdown(check):
    lines = [
        f"# Operating-point check: `{check['variant']}` on `{check['bench']}`",
        "",
        f"Derived from batch record [`{check['source_record']}`]({check['source_record']}.md). "
        f"Verdict: **{'PASS' if check['pass'] else 'FAIL'}** "
        f"({sum(c['grade'] == 'pass' for c in check['corners'])} of {len(check['corners'])} sweeps pass).",
        "",
        *(f"- Batch record blocker: {b}" for b in check["record_blockers"]),
        *([""] if check["record_blockers"] else []),
        "Limits: box TC < 50 ppm/°C, VREF within 1.176–1.224 V at every sample, peak Iq < 50 µA. "
        "A sample is `regulated` when all seven checks hold: nodes within 50 mV of the rails, supply "
        f"current out of V1, |VA − VB| ≤ {LOOP_GAP_MAX_V * 1e3:g} mV, the three leg currents into the "
        f"PNPs and within {LEG_MATCH:.0%}, both emitter junctions forward (0.2–1.2 V, 0 < VA − VBQ < 0.2 V), "
        f"VDD − GDRV ≤ {DRIVE_MAX_V:g} V and VDD − core output ≥ {HEADROOM_MIN_V:g} V. "
        "Any missing or off-branch sample fails its sweep.",
        "",
        "| Sweep | VREF min | VREF 27 °C | VREF max | Box TC (ppm/°C) | Peak Iq (µA) | Regulated samples | Grade |",
        "|---|---:|---:|---:|---:|---:|---:|---|",
    ]
    for c in check["corners"]:
        ok = SAMPLES - len(c["flagged"])
        nums = " | ".join(
            fmt(c[k], d) for k, d in (("vref_min", 6), ("vref_27", 6), ("vref_max", 6), ("tc_ppm", 2), ("iq_peak_ua", 2))
        )
        grade = c["grade"] + (f" ({'; '.join(c['reasons'])})" if c["reasons"] else "")
        lines.append(f"| `{c['corner_id']}` | {nums} | {ok} of {SAMPLES} | {grade} |")
    flagged = [(c["corner_id"], f) for c in check["corners"] for f in c["flagged"]]
    lines += ["", "## Flagged samples", ""]
    if flagged:
        lines += ["| Sweep | Sample (°C) | Verdict | Failed checks |", "|---|---:|---|---|"]
        lines += [f"| `{cid}` | {f['temperature_c']} | {f['verdict']} | {', '.join(f['failed'])} |" for cid, f in flagged]
    else:
        lines.append("None: every sample of every sweep is on the regulated branch.")
    ranges = [
        f"{label} {r[0]:.3f}–{r[1]:.3f} {unit}"
        for label, key, unit in (
            ("|VA − VB|", "loop_gap_mv", "mV"), ("VDD − GDRV", "drive_v", "V"), ("VDD − core output", "headroom_v", "V"),
        )
        if (r := check["regulated_ranges"][key])
    ]
    lines += [
        "",
        "## Measured ranges over the regulated samples",
        "",
        ", ".join(ranges) + "." if ranges else "Unavailable: no sample is on the regulated branch.",
        "",
    ]
    return "\n".join(lines)


def write_check(record_json, variant, bench):
    """Append `<record id>-check.{json,md}` beside the batch record. The check
    passes only if that record does."""
    record = json.loads(record_json.read_text())
    corners = [grade_corner(c, head_mult(variant)) for c in record["corners"]]
    good = [(c["supply_v"], s) for c in corners for s in c["samples"] if s["verdict"] == "regulated"]
    span = lambda xs: [min(xs), max(xs)] if xs else None  # noqa: E731
    blockers = list(record.get("overall_blockers") or [])
    blockers += [
        f"corner-sensitivity check on `{s['measurement']}`: {s['reason']}"
        for s in record.get("spread_checks") or [] if not s["pass"]
    ]
    check = {
        "source_record": record_json.stem,
        "variant": variant,
        "bench": bench,
        "limits": LIMITS,
        "pass": record["overall_pass"] and not blockers and all(c["grade"] == "pass" for c in corners),
        "record_pass": record["overall_pass"],
        "record_blockers": blockers,
        "regulated_ranges": {
            "loop_gap_mv": span([s["loop_gap"] * 1e3 for _, s in good]),
            "drive_v": span([v - s["gdrv"] for v, s in good]),
            "headroom_v": span([v - s["core"] for v, s in good]),
        },
        "corners": corners,
    }
    for suffix, text in ((".json", json.dumps(check, indent=1, sort_keys=True, allow_nan=False) + "\n"), (".md", check_markdown(check))):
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
        rows, blockers, extra = batch_sim.execute(
            exp, pin, pdk, points, body, cr.SPICEINIT_FILE.read_text(), work, logs,
            cr.REPO_ROOT, rc.TIMEOUT_S, cr.evaluate_measurements, local_tools,
            capacity_wait_s=args.wait_for_capacity, enforce_job_ceiling=True,
            runner=rc.submit_for(args.wait_for_capacity),
        )
        if args.bench in ("key-corners", "output-voltage-tc"):
            grade_rows(rows, args.variant)
        return rows, blockers, extra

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
            "claim": f"Issue #{VARIANTS[args.variant].get('issue', 1030)} variant {args.variant} measured on the {args.bench} bench",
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
