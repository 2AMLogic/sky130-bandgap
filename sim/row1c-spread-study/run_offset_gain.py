#!/usr/bin/env python3
"""Deterministic amplifier-offset gain, the issue #956 spread study's input.

For each circuit (`stock`, the archived `renull-divider`, and the `low-gain`
variant of `low_gain.py`) one deck puts a series voltage source in front of
the error amplifier's VA input and sweeps it over -0.5, 0 and +0.5 mV
(`dc v.xbg.vos -0.5m 0.5m 0.5m`, the source sits inside the `bandgap_core`
subcircuit) at `tt`, 3.30 V and -40 / 27 / 125 C. The signed gain is
`dVREF/dVOS = (VREF(+0.5 mV) - VREF(-0.5 mV)) / 1 mV` in V/V. A positive VOS
adds to what the amplifier sees at VA; the loop answers by raising `I * R1`,
so the output rises and the signed gain is positive.

Solver settings are the pinned TC bench's own (`reltol=1e-6`, `vntol=1e-9`,
`abstol=1e-15`, `wnflag=1`, `sim/spiceinit`), and each deck keeps its archived
`.nodeset` (GDRV seeded at 2.2 V). Every sweep point is held to the shared
seven-check operating-point test (`run_large_pair.operating_point`); the
point at VOS = 0 is also compared with the archived record of the same
corner, which is the same circuit without the source.

Every design is one labeled `klt sim --backend batch --wait-for-capacity 600`
request, all submitted together and written as one record. Nothing runs
locally.

    run_offset_gain.py --dry-run    # write the requests, submit nothing
    run_offset_gain.py              # submit, collect, write the record

Exit 0 means every operating point is regulated and every check passed, 2 a
measured failure, 1 a run error.
"""

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import row1c_common as c  # noqa: E402

batch_sim, cr, sim_common = c.batch_sim, c.cr, c.sim_common
rl = c.rl
TITLE = "amplifier-offset gain at tt, 3.30 V, -40 / 27 / 125 C (issue #956)"
RUNNER = "sim/row1c-spread-study/run_offset_gain.py"
PROBED = ("stock", "renull-divider", c.low_gain_name(22))
ARCHIVED = {
    "stock": c.SIM / "output-voltage-tc/records/20261112-072452-f9871d93.json",
    "renull-divider": c.SIM / "tc-curvature-candidates/records/20270101-151754-bd32e103-renull-divider-output-voltage-tc.json",
}
# The archived reading at each probe temperature. The renull-divider record
# carries per-sample VREF. The stock record carries only the sweep's extremes
# and the 27 C chord: its minimum is the 125 C sample, but its maximum is not
# the -40 C sample (the stock curve peaks above -40 C), so that one is an
# informational proxy and not a check.
ARCHIVED_NAME = {
    "renull-divider": {-40: "vref_s0", 27: "vref_27", 125: "vref_s15"},
    "stock": {-40: "vref_max", 27: "vref_27", 125: "vref_min"},
}
ARCHIVED_CHECKED = {("stock", -40): False}
# The archived 27 C reading is a chord interpolation over 11 C (up to ~15 uV
# on the stock curve); -40 C and 125 C are exact sweep points.
ARCHIVED_TOLERANCE_V = {-40: 20e-6, 27: 50e-6, 125: 20e-6}
# klt reports a reading to 7 significant digits, so a gain recomputed from two
# VREF readings is quantized to +-1e-3 V/V, and `reltol=1e-6` on a 1.2 V node
# (~1.2 uV) leaves ~2e-3 of noise on a half-step gain over 0.5 mV.
GAIN_AGREEMENT = 2e-3  # |klt gain_vv - recomputed|, V/V
LINEARITY_MAX = 5e-3  # |klt gain_lo_vv - klt gain_hi_vv| / |klt gain_vv|


def archived_vref(design):
    """`{(process, temp, supply): V}` at 3.30 V from the design's own record."""
    data = json.loads(ARCHIVED[design].read_text())
    out = {}
    for row in data["corners"]:
        values = {m["name"]: m["value"] for m in row["measurements"]}
        if row["supply_v"] != c.SUPPLY_V or row["process"] != "tt":
            continue
        for temp in c.GAIN_TEMPS_C:
            name = ARCHIVED_NAME[design][temp]
            if name in values:
                out[(row["process"], temp, row["supply_v"])] = values[name]
    return out


def gain_row(design, temp, values, klt_status, diagnostics):
    """One (design, temperature): readings, gain, operating points, checks."""
    readings = {f"vref_{tag}": values.get(f"vref_k{k}") for k, tag in enumerate(("m", "0", "p"))}
    points = []
    for k in range(3):
        s = c.sample(values, k)
        verdict = rl.operating_point(s, c.SUPPLY_V, c.head_mult(design))
        points.append({"vos_v": c.VOS_VALUES_V[k], **verdict, **{n: s[n] for n in c.SAMPLE_NAMES}})
    gain = None if None in (readings["vref_p"], readings["vref_m"]) else (readings["vref_p"] - readings["vref_m"]) / 1e-3
    lo = None if None in (readings["vref_0"], readings["vref_m"]) else (readings["vref_0"] - readings["vref_m"]) / 0.5e-3
    hi = None if None in (readings["vref_0"], readings["vref_p"]) else (readings["vref_p"] - readings["vref_0"]) / 0.5e-3
    checks = []
    regulated = all(p["verdict"] == "regulated" for p in points)
    checks.append({"name": "operating_point", "pass": regulated,
                   "detail": "; ".join(f"VOS={p['vos_v'] * 1e3:+.1f} mV: {p['verdict']}" for p in points)})
    klt_gain, klt_lo, klt_hi = (values.get(n) for n in ("gain_vv", "gain_lo_vv", "gain_hi_vv"))
    agree = gain is not None and klt_gain is not None and abs(klt_gain - gain) <= GAIN_AGREEMENT
    checks.append({"name": "klt_gain_agrees", "pass": agree,
                   "detail": f"klt gain_vv={klt_gain} vs {'none' if gain is None else format(gain, '.6f')} from the "
                             f"readings (quantization bound {GAIN_AGREEMENT:g} V/V)"})
    linear = None not in (klt_gain, klt_lo, klt_hi) and klt_gain != 0 and abs(klt_lo - klt_hi) / abs(klt_gain) <= LINEARITY_MAX
    checks.append({"name": "linear_over_pm0.5mV", "pass": linear,
                   "detail": f"klt half-step gains lo={klt_lo}, hi={klt_hi} (bound {LINEARITY_MAX:g} relative, "
                             "the reltol=1e-6 noise on 0.5 mV)"})
    positive = gain is not None and gain > 0
    checks.append({"name": "sign_convention", "pass": positive,
                   "detail": "dVREF/dVOS > 0: a positive source at VA raises the output" if positive else f"gain={gain}"})
    return {
        "design": design, "process": "tt", "temperature_c": temp, "supply_v": c.SUPPLY_V,
        "klt_status": klt_status, "diagnostics": diagnostics,
        "vref_v": readings, "gain_vv": gain, "gain_abs_vv": None if gain is None else abs(gain),
        "gain_lo_vv": lo, "gain_hi_vv": hi,
        "klt_gain_vv": klt_gain, "klt_gain_lo_vv": klt_lo, "klt_gain_hi_vv": klt_hi,
        "points": points, "checks": checks,
    }


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--wait-for-capacity", type=int, default=c.WAIT_S, metavar="SECONDS")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    pin, pdk = c.preflight()
    spiceinit = c.spiceinit()
    stamp, git, now = sim_common.new_record_id()
    record_id = f"{stamp}-offset-gain"
    work = cr.BUILD_DIR / c.SLUG / ("preview" if args.dry_run else "runs") / record_id
    corners = [cr.Corner("tt", t, c.SUPPLY_V) for t in c.GAIN_TEMPS_C]
    bodies = {name: c.with_offset_source(c.design_body(name)) for name in PROBED}
    groups = [
        c.labeled_group(name, work / name, bodies[name], corners, c.gain_analysis(),
                        c.request_measurements(c.gain_measurements(name)), pin, spiceinit)
        for name in PROBED
    ]
    if args.dry_run:
        return c.dry_run(groups)
    records, snapshots_dir, corners_dir, md, js, _ = sim_common.setup_record_paths(HERE, record_id)
    values, klt_corners, blockers, execution = c.run_labeled(
        groups, corners_dir, record_id, pdk, c.rc.submit_for(args.wait_for_capacity))

    rows, archived = [], {name: archived_vref(name) for name in PROBED if name in ARCHIVED}
    for name in PROBED:
        for temp in c.GAIN_TEMPS_C:
            key = ("tt", float(temp), c.SUPPLY_V, name)
            values_k = values.get(key, {})
            row = gain_row(name, temp, values_k, klt_corners.get(key, {}).get("status"),
                           klt_corners.get(key, {}).get("diagnostics") or [])
            ref = archived.get(name, {}).get(("tt", temp, c.SUPPLY_V))
            row["archived_vref_v"] = ref
            delta = None if None in (ref, row["vref_v"]["vref_0"]) else row["vref_v"]["vref_0"] - ref
            row["vos0_minus_archived_v"] = delta
            tolerance = ARCHIVED_TOLERANCE_V[temp]
            ok = delta is not None and abs(delta) <= tolerance
            if (name, temp) in ARCHIVED_CHECKED and not ARCHIVED_CHECKED[(name, temp)]:
                row["checks"].append({"name": "vos0_against_archived_proxy", "pass": True, "informational": True,
                                      "detail": f"VREF(VOS=0) - archived sweep maximum = {delta} V: the archived stock record has no -40 C sample"})
            elif name in ARCHIVED:
                row["checks"].append({"name": "vos0_reproduces_archived", "pass": ok,
                                      "detail": f"VREF(VOS=0) - archived = {delta} V (tolerance {tolerance:g} V at {temp:g} C)"})
            rows.append(row)
            for check in row["checks"]:
                if not check["pass"]:
                    blockers.append(f"{name} / {temp:g} C: {check['name']}: {check['detail']}")
    record = {
        "record_id": record_id, "timestamp": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "git": git,
        "experiment": {
            "slug": c.SLUG, "title": TITLE,
            "claim": "Deterministic amplifier-offset gain dVREF/dVOS of stock, renull-divider and "
                     "low-gain-f22 at tt, 3.30 V and -40 / 27 / 125 C, the input of the issue #956 "
                     "spread projection. Not a Monte Carlo and not a qualification.",
            "provenance": "schematic-level SPICE of committed netlist snapshots; the probe adds one "
                          "series source in front of the amplifier's VA input",
            "provenance_source": [str(p.relative_to(cr.REPO_ROOT)) for p in (c.STOCK_SNAPSHOT, c.RENULL_SNAPSHOT)],
            "statistical_convention": "N/A (deterministic probe; the gain scales the December "
                                      "campaign's mismatch spread in project_spread.py)",
            "vos_sweep": c.VOS_SWEEP, "vos_values_v": list(c.VOS_VALUES_V),
            "gain_definition": "dVREF/dVOS = (VREF(+0.5 mV) - VREF(-0.5 mV)) / 1 mV, signed; the "
                               "amplifier senses v(AMPVA) = v(VA) + VOS (the series source is "
                               "inside the bandgap_core subcircuit, swept as v.xbg.vos)",
            "solver": {"options": c.tc_experiment().raw["deck"]["options"],
                       "spiceinit": "sim/spiceinit", "nodeset": "each deck's archived .nodeset (GDRV 2.2 V)",
                       "pinned_bench": "sim/output-voltage-tc/experiment.json"},
            "designs": {name: {"source": str((c.STOCK_SNAPSHOT if name != "renull-divider" else c.RENULL_SNAPSHOT).relative_to(cr.REPO_ROOT)),
                               "head_mult": c.head_mult(name),
                               "edit": None if name in ARCHIVED else "low_gain.py body(r2=(66, 22))"}
                        for name in PROBED},
        },
        "pdk": sim_common.pdk_record_fields(pdk, pin), "tools": c.tools_block(pdk, pin, execution), "jobs": None,
        "execution": execution, "corners": rows,
        "links": {"projection": "sim/row1c-spread-study/README.md",
                  "stock_record": str(ARCHIVED["stock"].relative_to(cr.REPO_ROOT)),
                  "renull_record": str(ARCHIVED["renull-divider"].relative_to(cr.REPO_ROOT)),
                  "generator": "sim/row1c-spread-study/run_offset_gain.py"},
        "overall_blockers": blockers,
    }
    record["overall_pass"] = not blockers and all(ch["pass"] for r in rows for ch in r["checks"])
    return c.write_study_record((records, snapshots_dir, corners_dir, md, js, None),
                                [(name, bodies[name]) for name in PROBED], record, render(record), RUNNER)


def render(r):
    e = r["experiment"]
    L = [f"# {e['title']}", "",
         *sim_common.render_record_id_experiment(r["record_id"], c.SLUG, e["title"]),
         f"- **Claim**: {e['claim']}", f"- **Provenance**: {e['provenance']}",
         f"- **Gain definition**: {e['gain_definition']}", "",
         f"- **Sweep**: `{e['vos_sweep']}` V at {c.SUPPLY_V:.2f} V, `tt`; solver options "
         f"{', '.join(e['solver']['options'])}; {e['solver']['nodeset']}.", "",
         *sim_common.render_pdk_tools_repo_state(r), "",
         "## Readings", "",
         "| Design | T (C) | VREF(-0.5 mV) (V) | VREF(0) (V) | VREF(+0.5 mV) (V) | dVREF/dVOS (V/V) | |gain| (V/V) | gain lo | gain hi | Regulated | VREF(0) - archived (uV) |",
         "|---|---:|---:|---:|---:|---:|---:|---:|---:|---|---:|"]
    for row in r["corners"]:
        v = row["vref_v"]
        f = lambda x, d=9: "-" if x is None else f"{x:.{d}g}"  # noqa: E731
        reg = f"{sum(p['verdict'] == 'regulated' for p in row['points'])} of 3"
        delta = row["vos0_minus_archived_v"]
        L.append(f"| `{row['design']}` | {row['temperature_c']} | {f(v['vref_m'])} | {f(v['vref_0'])} | {f(v['vref_p'])} | "
                 f"{f(row['gain_vv'], 7)} | {f(row['gain_abs_vv'], 7)} | {f(row['gain_lo_vv'], 7)} | {f(row['gain_hi_vv'], 7)} | "
                 f"{reg} | {'n/a' if delta is None else f'{delta * 1e6:+.3f}'} |")
    L += ["", "## Checks", ""]
    for row in r["corners"]:
        for ch in row["checks"]:
            tag = "INFO" if ch.get("informational") else ("PASS" if ch["pass"] else "FAIL")
            L.append(f"- {tag} `{row['design']}` / {row['temperature_c']} C -- {ch['name']}: {ch['detail']}")
    L += ["", "## Operating point at each sweep point", "",
          "Seven checks per point (`run_large_pair.operating_point`): rails, supply current, loop "
          "balance, equal legs, forward PNPs, mirror drive, output headroom.", "",
          "| Design | T (C) | VOS (mV) | VA (V) | VB (V) | VBQ (V) | core (V) | Iq (uA) | verdict |",
          "|---|---:|---:|---:|---:|---:|---:|---:|---|"]
    for row in r["corners"]:
        for p in row["points"]:
            L.append(f"| `{row['design']}` | {row['temperature_c']} | {p['vos_v'] * 1e3:+.1f} | {f(p['va'], 7)} | {f(p['vb'], 7)} | "
                     f"{f(p['vbq'], 7)} | {f(p['core'], 7)} | {f(p['iq'], 6)} | {p['verdict']} |")
    L += ["", "## Execution", "",
          f"{r['execution']['mechanism']}; {r['execution']['requests']} requests submitted together, each with "
          f"--wait-for-capacity {r['execution']['capacity_wait_s']}. Engine time "
          f"{r['execution']['corner_runtime_sum_s']} s over 9 corner runs; job time "
          f"{r['execution']['job_elapsed_sum_s']} s.", "",
          *batch_sim.md_job_ids(r["execution"]["jobs"][0]).splitlines(), ""]
    if r["overall_blockers"]:
        L += ["## Blockers", "", *(f"- {b}" for b in r["overall_blockers"]), ""]
    L += ["## Links", "", *(f"- [{k}]({v})" for k, v in r["links"].items()), "",
          f"**Overall: {'PASS' if r['overall_pass'] else 'FAIL'}**", ""]
    return "\n".join(L)


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except (cr.HarnessError, batch_sim.BatchError, ValueError) as err:
        sys.exit(f"offset-gain probe: {err}")
