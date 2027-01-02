#!/usr/bin/env python3
"""The low-gain variant's deterministic sweep at five processes, 3.30 V, at
four centring settings (issue #956 spread study).

The pinned `output-voltage-tc` bench (its 16-point -40..125 C sweep is inside
the deck, so one outer temperature per process) runs on `low_gain.py`'s edit
of the stock snapshot at `tt/ss/ff/sf/fs`, 3.30 V, for R2 = 66 coarse + 20,
21, 22 or 23 fine units per leg. One fine unit is about 2.4 mV at the tap, so
the four settings bracket the centring the projection chooses. Each sweep's
16 samples are held to the shared seven-check operating-point test with the
variant's own head-chain replica counts, and every limit-bearing measurement
is the bench's own (box TC < 50 ppm/degC, VREF 1.176-1.224 V over the sweep,
peak Iq < 50 uA).

Each setting is one labeled `klt sim --backend batch --wait-for-capacity 600`
request, all submitted together and written as one record. Nothing runs
locally.

    run_variant_tc.py --dry-run    # write the requests, submit nothing
    run_variant_tc.py              # submit, collect, write the record

Exit 0 means every sweep passes the bench and the operating-point test at
every setting, 2 a measured failure, 1 a run error.
"""

import argparse
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import row1c_common as c  # noqa: E402

batch_sim, cr, sim_common, rl = c.batch_sim, c.cr, c.sim_common, c.rl
TITLE = "low-gain variant, five processes at 3.30 V, four R2 centring settings (issue #956)"
RUNNER = "sim/row1c-spread-study/run_variant_tc.py"


def corner_row(process, name, values, exp):
    """One sweep as `run_large_pair.grade_corner` reads it: the bench's own
    graded measurements plus the per-sample vectors."""
    checks, ok = cr.evaluate_measurements(exp, values)
    row = {"corner_id": f"{process}_27c_{c.SUPPLY_V:.2f}v", "process": process,
           "supply_v": c.SUPPLY_V, "temperature_c": c.OUTER_TEMP_C, "pass": ok,
           "measurements": checks + [{"name": n, "value": v, "pass": True} for n, v in values.items()
                                      if n.endswith(tuple(f"_s{i}" for i in range(16)))]}
    return row, ok


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--wait-for-capacity", type=int, default=c.WAIT_S, metavar="SECONDS")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    pin, pdk = c.preflight()
    spiceinit = c.spiceinit()
    stamp, git, now = sim_common.new_record_id()
    record_id = f"{stamp}-low-gain-tc"
    work = cr.BUILD_DIR / c.SLUG / ("preview" if args.dry_run else "runs") / record_id
    exp = c.tc_experiment()
    corners = [cr.Corner(p, c.OUTER_TEMP_C, c.SUPPLY_V) for p in c.PROCESSES]
    measurements = c.tc_measurements(exp)  # the bench's own limits plus the 11 per-sample vectors
    bodies = {label: c.low_gain_body(fine) for label, fine in c.LOW_GAIN_CENTRINGS.items()}
    analysis = batch_sim.split_analyses(list(exp.raw["deck"]["analyses"]))[0]
    groups = [c.labeled_group(label, work / label, body, corners, analysis, measurements, pin, spiceinit)
              for label, body in bodies.items()]
    if args.dry_run:
        return c.dry_run(groups)
    records, snapshots_dir, corners_dir, md, js, _ = sim_common.setup_record_paths(HERE, record_id)
    values, klt_corners, blockers, execution = c.run_labeled(
        groups, corners_dir, record_id, pdk, c.rc.submit_for(args.wait_for_capacity))

    settings = {}
    for label, fine in c.LOW_GAIN_CENTRINGS.items():
        name = c.low_gain_name(fine)
        rows = []
        for process in c.PROCESSES:
            key = (process, float(c.OUTER_TEMP_C), c.SUPPLY_V, label)
            if key not in values:
                blockers.append(f"{label} / {process}: no result returned")
                continue
            row, ok = corner_row(process, name, values[key], exp)
            row["klt_status"] = klt_corners[key].get("status")
            graded = rl.grade_corner(row, c.head_mult(name))
            graded["bench_pass"] = ok
            graded["tc_ppm_bench"] = values[key].get("tc_ppm")
            graded["vref_27_bench"] = values[key].get("vref_27")
            graded["klt_status"] = row["klt_status"]
            rows.append(graded)
            if graded["grade"] != "pass":
                blockers.append(f"{label} / {process}: {graded['grade']}: {'; '.join(graded['reasons'])}")
        settings[label] = {"fine_units": fine, "design": name, "r2_coarse_units": c.lg.R2_COARSE,
                           "n_r1": c.lg.N_R1, "divider": [c.lg.DIV_TOP, c.lg.DIV_BOTTOM],
                           "head_mult": c.head_mult(name), "corners": rows,
                           "pass": bool(rows) and all(r["grade"] == "pass" for r in rows)}
    record = {
        "record_id": record_id, "timestamp": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "git": git,
        "experiment": {
            "slug": c.SLUG, "title": TITLE,
            "claim": "Deterministic VREF of the low-gain variant of renull-divider at tt/ss/ff/sf/fs, "
                     "3.30 V, -40..125 C in-deck sweep, at four R2 fine-unit centring settings; the "
                     "mean proxy of the issue #956 projection. Not a Monte Carlo and not a qualification.",
            "provenance": "schematic-level SPICE variant of the archived stock netlist (low_gain.py); "
                          "bare core, no startup injector, as the archived renull-divider TC record",
            "provenance_source": str(c.STOCK_SNAPSHOT.relative_to(cr.REPO_ROOT)),
            "statistical_convention": exp.raw["statistical_convention"],
            "solver": {"options": exp.raw["deck"]["options"], "spiceinit": "sim/spiceinit",
                       "nodeset": "the bench's v(vref)=1.2 v(gdrv)=2.2 and the variant's v(VCORE)=1.268",
                       "pinned_bench": "sim/output-voltage-tc/experiment.json",
                       "vref_27": "linear between the sweep's 26 C and 37 C points (indices 6, 7)"},
            "limits": rl.LIMITS, "grid_c": rl.GRID,
        },
        "pdk": sim_common.pdk_record_fields(pdk, pin), "tools": c.tools_block(pdk, pin, execution), "jobs": None,
        "execution": execution, "settings": settings,
        "links": {"projection": "sim/row1c-spread-study/README.md",
                  "variant_module": "sim/tc-curvature-candidates/low_gain.py",
                  "generator": "sim/row1c-spread-study/run_variant_tc.py",
                  "bench_manifest": "sim/output-voltage-tc/experiment.json"},
        "overall_blockers": blockers,
    }
    record["overall_pass"] = not blockers and all(s["pass"] for s in settings.values())
    return c.write_study_record((records, snapshots_dir, corners_dir, md, js, None), list(bodies.items()),
                                record, render(record), RUNNER)


def render(r):
    e = r["experiment"]
    L = [f"# {e['title']}", "",
         *sim_common.render_record_id_experiment(r["record_id"], c.SLUG, e["title"]),
         f"- **Claim**: {e['claim']}", f"- **Provenance**: {e['provenance']}",
         f"- **Source**: `{e['provenance_source']}`, edited by `low_gain.py`; solver options "
         f"{', '.join(e['solver']['options'])}; {e['solver']['nodeset']}.", "",
         *sim_common.render_pdk_tools_repo_state(r), "",
         "Each row is one in-deck -40..125 C sweep at 3.30 V. `vref_27` is linear between the 26 C "
         "and 37 C samples. Regulated: samples passing the seven operating-point checks.", ""]
    for label, s in r["settings"].items():
        L += [f"## Setting `{label}`: R2 = {s['r2_coarse_units']} coarse + {s['fine_units']} fine units per leg, "
              f"R1 = {s['n_r1']}, divider {s['divider'][0]} + {s['divider'][1]}", "",
              "| Process | VREF min (V) | VREF 27 C (V) | VREF max (V) | VREF -40 C (V) | VREF 125 C (V) | Box TC (ppm/C) | Peak Iq (uA) | Regulated | Grade |",
              "|---|---:|---:|---:|---:|---:|---:|---:|---:|---|"]
        for cn in s["corners"]:
            samples = {sp["temperature_c"]: sp["vref"] for sp in cn["samples"]}
            f = lambda x, d=7: "-" if x is None else f"{x:.{d}g}"  # noqa: E731
            L.append(f"| `{cn['process']}` | {f(cn['vref_min'])} | {f(cn['vref_27'])} | {f(cn['vref_max'])} | "
                     f"{f(samples.get(-40))} | {f(samples.get(125))} | {f(cn['tc_ppm'], 5)} | {f(cn['iq_peak_ua'], 5)} | "
                     f"{rl.SAMPLES - len(cn['flagged'])} of {rl.SAMPLES} | {cn['grade']}"
                     + (f" ({'; '.join(cn['reasons'])})" if cn["reasons"] else "") + " |")
        L.append("")
    L += ["## Execution", "",
          f"{r['execution']['mechanism']}; {r['execution']['requests']} requests submitted together, each with "
          f"--wait-for-capacity {r['execution']['capacity_wait_s']}. Engine time "
          f"{r['execution']['corner_runtime_sum_s']} s over {r['execution']['requests'] * 5} corner runs; job time "
          f"{r['execution']['job_elapsed_sum_s']} s.", "",
          *batch_sim.md_job_ids(r["execution"]["jobs"][0]).splitlines(), ""]
    for j in r["execution"]["jobs"][1:]:
        L += batch_sim.md_job_ids(j).splitlines()
    L.append("")
    if r["overall_blockers"]:
        L += ["## Blockers", "", *(f"- {b}" for b in r["overall_blockers"]), ""]
    L += ["## Links", "", *(f"- [{k}]({v})" for k, v in r["links"].items()), "",
          f"**Overall: {'PASS' if r['overall_pass'] else 'FAIL'}**", ""]
    return "\n".join(L)


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except (cr.HarnessError, batch_sim.BatchError, ValueError) as err:
        sys.exit(f"variant TC sweep: {err}")
