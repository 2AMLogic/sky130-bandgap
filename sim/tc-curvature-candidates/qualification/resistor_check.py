#!/usr/bin/env python3
"""Independent temperature-coefficient check of the mixed-r1 xhigh-poly unit.

The `mixed-r1` candidate replaces four of seven R1 units with one
`sky130_fd_pr__res_xhigh_po` W=1 L=3.77 um resistor. Its simulated TC
correction rests on how ngspice evaluates that model's temperature
dependence. This deck measures the unit alone, at the R1-leg bias the valid
operating points use (3.5 to 5.8 uA across the resolved samples of the
qualification probes; 10 uA is a 2x voltco check), against three controls:

- `card`: ideal resistors with the model card's own head and body values and
  its own `tc1`/`tc2`, i.e. what the card says the unit should do.
- `novoltco`: the card's subcircuit copied with the body's node-voltage
  dependence removed, keeping its `.model resbody` card.
- `mechanism`: #25's three ideal resistors on one `.model` card, written as a
  literal, a constant expression and a voltage-dependent expression.

A second deck puts the card-faithful unit into the candidate in place of the
PDK one (one corner, tt / 3.30 V) to show what the discrepancy does to the
compensation. Both are evidence for issue #958; neither edits the pinned PDK,
the tracked core or the candidate snapshot.
"""

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import qualify_mixed_r1 as q  # noqa: E402

sim_common, cr = q.sim_common, q.cr
BIASES_A = (3.5e-6, 4.5e-6, 5.5e-6, 10e-6)
CARD_HEAD = "188.2/((1-0.056+2*sw_polycd)-0.0672*max(0.69-1,0)+1.41)*sw_poly_head_res"
CARD_BODY = "sw_sky130_fd_pr__res_xhigh_po_rs*(3.77-0.0592)/(1-0.056+2*sw_polycd)"
BODY_TC1 = "{-1.47e-3-5e-7*sw_sky130_fd_pr__res_xhigh_po_rs}"


def deck_resistor(pdk_lib, process, out_path, wr_path):
    lines = [f".lib {pdk_lib} {process}"]
    for bias in BIASES_A:
        tag = f"{bias * 1e6:g}"
        lines += [
            f"Xxh{tag} NX{tag} 0 0 sky130_fd_pr__res_xhigh_po W=1 L=3.77 mult=1 m=1",
            f"Ixh{tag} 0 NX{tag} {bias:g}",
        ]
    lines += [
        "Xhp NHP 0 0 sky130_fd_pr__res_high_po W=1 L=5 mult=1 m=1",
        "Ihp 0 NHP 5e-6",
        f"Rcard_b NC NCB card_body r='{CARD_BODY}'",
        f"Rcard_h NCB NCH card_head r='{CARD_HEAD}'",
        f"Rcard_h2 NCH 0 card_head r='{CARD_HEAD}'",
        "Icard 0 NC 5e-6",
        "Xnv NNV 0 0 xhigh_novoltco_copy",
        "Inv 0 NNV 5e-6",
        "Rtclit TC_LIT 0 tcprobe_r r=1000",
        "Itclit 0 TC_LIT 1u",
        "Rtcexpr TC_EXPR 0 tcprobe_r r='1000*1.0'",
        "Itcexpr 0 TC_EXPR 1u",
        "Rtcbeh TC_BEH 0 tcprobe_r r='1000*(1+1e-12*abs(v(TC_BEH,0)))'",
        "Itcbeh 0 TC_BEH 1u",
        ".model tcprobe_r r tc1=-1.47e-3 tc2=2.7e-6 tnom=25",
        f".model card_body r tc1={BODY_TC1} tc2=2.7e-6 tnom=25",
        ".model card_head r tc1=-4.3e-4 tc2=-1.3e-5 tnom=25",
        ".model novoltco_body r tc1=" + BODY_TC1 + " tc2=2.7e-6 tnom=25",
        ".model novoltco_head r tc1=-4.3e-4 tc2=-1.3e-5 tnom=25",
        ".subckt xhigh_novoltco_copy r0 r1 sub",
        f".param nv_rhead = {{{CARD_HEAD}}}",
        f".param nv_rbody = {{{CARD_BODY}}}",
        "rend1 r0 t1 novoltco_head r={nv_rhead}",
        "rend2 t2 r1 novoltco_head r={nv_rhead}",
        "rbody t1 t2 novoltco_body r={nv_rbody}",
        ".ends xhigh_novoltco_copy",
        ".temp -40",
        ".control",
        f"dc temp -40 125 11",
        "set wr_singlescale",
        "set wr_vecnames",
        f"wrdata {wr_path} " + " ".join(
            [f"v(NX{b * 1e6:g})" for b in BIASES_A] + ["v(NHP)", "v(NC)", "v(NNV)", "v(TC_LIT)", "v(TC_EXPR)", "v(TC_BEH)"]
        ),
        "quit",
        ".endc",
        ".end",
        "",
    ]
    Path(out_path).write_text("\n".join(lines))


def tc_metrics(ohms):
    """Box-style TC in ppm/degC over -40..125 C against the 27 C value, plus the
    27 -> 125 C chord, from 16 grid values."""
    r27 = q.interpolated_vref27(ohms)
    return {
        "r27_ohm": r27,
        "tc_box_ppm": (max(ohms) - min(ohms)) / (r27 * q.VSPAN) * 1e6,
        "tc_cold_hot_ppm": (ohms[-1] - ohms[0]) / (r27 * q.VSPAN) * 1e6,
        "tc_27_hot_ppm": (ohms[-1] - r27) / (r27 * (125 - 27)) * 1e6,
        "r_cold_ohm": ohms[0],
        "r_hot_ohm": ohms[-1],
    }


def deck_sensitivity(pdk_lib, netlist, out_path, wr_path):
    body = q.SNAPSHOT.read_text().splitlines()
    card = next(l for l in body if l.startswith("XTC_R1 "))
    lines = [
        "* sensitivity probe: mixed-r1 with the card-faithful xhigh unit in place of the PDK one (tt, 3.30 V)",
        f".lib {pdk_lib} tt",
        f".param tc_rhead={CARD_HEAD}",
        f".param tc_rbody={CARD_BODY}",
        f".model tc_body r tc1={BODY_TC1} tc2=2.7e-6 tnom=25",
        ".model tc_head r tc1=-4.3e-4 tc2=-1.3e-5 tnom=25",
        ".param vsup=3.3",
        ".option wnflag=1",
        ".option reltol=1e-6",
        ".option vntol=1e-9",
        ".option abstol=1e-15",
    ]
    for line in body[:-1]:
        if line == card:
            lines += [
                "Rtc_h1 MIX XTC1 tc_head r={tc_rhead}",
                "Rtc_b XTC1 XTC2 tc_body r={tc_rbody}",
                "Rtc_h2 XTC2 VB tc_head r={tc_rhead}",
            ]
        else:
            lines.append(line)
    lines += [
        ".temp -40", ".control", "save all", "set wr_singlescale", "set wr_vecnames",
        "dc temp -40 125 11", f"wrdata {wr_path} " + " ".join(q.WR_VECTORS), "quit", ".endc", ".end", "",
    ]
    Path(out_path).write_text("\n".join(lines))


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--processes", nargs="+", default=["tt", "ll", "hh"])
    args = parser.parse_args(argv)
    pin, pdk, versions = q.pdk_and_tools()
    sim_common.check_pdk_and_ngspice(pin, False, require_ngspice=False)
    stamp, git, now = sim_common.new_record_id()
    run_id = f"{stamp}-mixed-r1-xhigh-resistor-tc"
    out_dir = q.DECKS / run_id
    out_dir.mkdir(parents=True, exist_ok=False)
    (out_dir / ".spiceinit").write_text("set num_threads=1\n" + (q.SIM / "spiceinit").read_text())
    names = [f"xh_l3p77_{b * 1e6:g}ua" for b in BIASES_A] + ["card_l3p77_5ua", "novoltco_l3p77_5ua", "high_po_l5_5ua"]
    measured = {}
    for process in args.processes:
        deck = out_dir / f"resistor_{process}.cir"
        wr = out_dir / f"resistor_{process}.txt"
        deck_resistor(pdk.lib_file, process, deck, wr)
        rc_, _ = q.run_probe(deck, out_dir, out_dir / f"resistor_{process}.ngspice.out")
        scale, columns = q.parse_wrdata(wr)
        currents = list(BIASES_A) + [5e-6] * 2 + [5e-6]
        vectors = [f"v(NX{b * 1e6:g})" for b in BIASES_A] + ["v(NC)", "v(NNV)", "v(NHP)"]
        entry = {"ngspice_exit": rc_, "rows": len(scale)}
        for name, vector, current in zip(names, vectors, currents):
            if vector in columns and len(columns[vector]) == q.SAMPLES:
                entry[name] = tc_metrics([v / current for v in columns[vector]])
        for name, vector in zip(("mechanism_literal", "mechanism_expression", "mechanism_voltco"), ("v(TC_LIT)", "v(TC_EXPR)", "v(TC_BEH)")):
            if vector in columns:
                entry[name] = {"r27_ohm": q.interpolated_vref27([v / 1e-6 for v in columns[vector]]),
                               "r_cold_ohm": columns[vector][0] / 1e-6, "r_hot_ohm": columns[vector][-1] / 1e-6}
        measured[process] = entry
    netlist = out_dir / "netlist_3.30v.cir"
    deck_sensitivity(pdk.lib_file, netlist, out_dir / "sensitivity_tt_3.30v.cir", out_dir / "sensitivity_tt_3.30v.txt")
    rc_, _ = q.run_probe(out_dir / "sensitivity_tt_3.30v.cir", out_dir, out_dir / "sensitivity_tt_3.30v.ngspice.out")
    scale, columns = q.parse_wrdata(out_dir / "sensitivity_tt_3.30v.txt")
    samples = q.local_grid_samples(scale, columns, 3.30, "card_sensitivity")
    verdict = q.corner_verdict(samples, None)
    sensitivity = {
        "ngspice_exit": rc_, "rows": len(scale),
        "on_branch_samples": sum(s["status"] == "valid" for s in samples),
        "off_branch_samples_c": [s["temperature_c"] for s in samples if s["status"] != "valid"],
        "vref_by_temperature": [[s["temperature_c"], s["sample"].get("vref")] for s in samples],
        "iq_ua_by_temperature": [[s["temperature_c"], s["sample"].get("iq_ua")] for s in samples],
        "samples": samples,
        "verdict": verdict,
    }
    if verdict["tc_claim"]:
        sensitivity["screen"] = verdict["quantities"]
    baseline = json.loads(q.BASELINE.read_text())
    stock_tc = next(m["value"] for c in baseline["corners"] if c["corner_id"] == "tt_27c_3.30v" for m in c["measurements"] if m["name"] == "tc_ppm")
    record = {
        "record_id": run_id,
        "timestamp": now.isoformat(timespec="seconds"),
        "git": git,
        "tools": versions,
        "pdk": {"variant": pin["variant"], "open_pdks_commit": pin["open_pdks_commit"],
                "installed_commit": pdk.installed_commit, "matches_pin": pdk.matches_pin,
                "lib": str(pdk.lib_file)},
        "dut": {"model": "sky130_fd_pr__res_xhigh_po", "w_um": 1.0, "l_um": 3.77,
                "bias_a": list(BIASES_A),
                "bias_basis": "R1-leg current 3.5-5.8 uA over the on-branch samples of the qualification probes; 10 uA is a voltco check"},
        "reference_record": "sim/resistor-tc-single-length/records/20260731-073440-3dfe830.md (ngspice-46, open_pdks c6d73a35)",
        "measured": measured,
        "sensitivity": sensitivity,
        "candidate_tc_ppm_tt_3.30v": stock_tc,
    }
    q.write_record(record, render_md(record))
    print(f"records/{run_id}.md")
    return 0


def render_md(record):
    m = record["measured"]
    lines = [
        f"# mixed-r1 xhigh-poly resistor TC {record['record_id']}",
        "",
        "Generated by `sim/tc-curvature-candidates/qualification/resistor_check.py`.",
        "",
        f"- Tools: {record['tools'].get('ngspice', '?').split(':')[0].strip()}; open_pdks `{record['pdk']['open_pdks_commit'][:7]}` "
        f"(installed `{record['pdk']['installed_commit'][:7]}`, matches pin: {record['pdk']['matches_pin']})",
        f"- DUT: `{record['dut']['model']}` W=1 L=3.77 um at {', '.join(f'{b * 1e6:g}' for b in record['dut']['bias_a'])} uA",
        "",
        "| Process | DUT | R(27 C) ohm | R(-40 C) ohm | R(125 C) ohm | TC box ppm/degC | TC -40->125 ppm/degC | TC 27->125 ppm/degC |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for process, entry in sorted(m.items()):
        for name in sorted(entry):
            if name.startswith(("ngspice", "rows", "mechanism")):
                continue
            t = entry[name]
            lines.append(
                f"| {process} | {name} | {t['r27_ohm']:.4f} | {t['r_cold_ohm']:.4f} | {t['r_hot_ohm']:.4f} | "
                f"{t['tc_box_ppm']:.1f} | {t['tc_cold_hot_ppm']:.1f} | {t['tc_27_hot_ppm']:.1f} |"
            )
    lines += ["", "Mechanism control (#25's three ideal resistors on one `.model` card, R in ohm at -40 / 27 / 125 C):", ""]
    for process, entry in sorted(m.items()):
        for name in ("mechanism_literal", "mechanism_expression", "mechanism_voltco"):
            if name in entry:
                t = entry[name]
                lines.append(f"- {process} `{name}`: {t['r_cold_ohm']:.3f} / {t['r27_ohm']:.3f} / {t['r_hot_ohm']:.3f}")
    s = record["sensitivity"]
    lines += [
        "",
        "## Compensation sensitivity (tt / 3.30 V, pinned sweep, xhigh unit replaced by the card-faithful one)",
        "",
        f"- Samples on the intended branch: {s['on_branch_samples']} of {s['rows']}"
        + (f"; off-branch at {', '.join(f'{t:g}' for t in s['off_branch_samples_c'])} C" if s["off_branch_samples_c"] else ""),
    ]
    if "screen" in s:
        sc = s["screen"]
        lines += [
            f"- VREF: {sc['vref_min']:.6f} to {sc['vref_max']:.6f} V, 27 C {sc['vref_27']:.6f} V; peak Iq {sc['iq_peak_ua']:.3f} uA",
            f"- Box TC {sc['tc_ppm']:.2f} ppm/degC against {record['candidate_tc_ppm_tt_3.30v']:.2f} ppm/degC for the committed candidate "
            "(PDK model as ngspice evaluates it) at the same corner.",
        ]
    else:
        lines.append("- TC claim withheld: the complete temperature grid is not on the intended branch.")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except (q.cr.HarnessError, ValueError, OSError) as err:
        sys.exit(f"resistor check: {err}")
