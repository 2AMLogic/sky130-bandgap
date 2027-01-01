#!/usr/bin/env python3
"""Box TC at every DR-002 trim code of the stock core, from the archived
chained-trim record (issue #1031).

No simulation. The archived record holds VREF at 27 C and its sweep minimum
and maximum for every code 0..-16; box TC is recomputed from those three and
checked against the record's own `tc_ppm`. The table is the comparison the
divider-tap study is read against: how much the R2 trim moves box TC per code.

    stock_r2_trim_tc.py            # mint records/<id>-stock-r2-trim-tc.{json,md}
    stock_r2_trim_tc.py --print    # print the markdown, write nothing
"""

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SIM = HERE.parent
REPO = SIM.parent
sys.path.insert(0, str(SIM / "bin"))

import batch_sim
import sim_common

SOURCE = SIM / "trim-lsb-chained/records/20261112-224417-24a14a1.json"
PROCESSES = ("tt", "sf", "fs")
SUPPLY_V = 3.3
CODES = tuple(range(0, -17, -1))
SPAN_C = 165.0
AGREE_PPM = 1e-6  # recomputed and archived box TC must agree to this


def box_tc(v_max, v_min, v_27):
    return (v_max - v_min) / (v_27 * SPAN_C) * 1e6


def comparison(source=SOURCE):
    results = json.loads(source.read_text())["results"]
    processes = {}
    for process in PROCESSES:
        rows = []
        for code in CODES:
            point = results[f"chained|{process}|{SUPPLY_V}|{code}"]
            tc = box_tc(point["vref_max"], point["vref_min"], point["vref_27"])
            if abs(tc - point["tc_ppm"]) > AGREE_PPM:
                raise ValueError(
                    f"{process} code {code}: recomputed {tc} ppm/degC, archived {point['tc_ppm']}"
                )
            rows.append({"code": code, "vref_27": point["vref_27"], "vref_min": point["vref_min"],
                         "vref_max": point["vref_max"], "tc_ppm": tc})
        steps = [b["tc_ppm"] - a["tc_ppm"] for a, b in zip(rows, rows[1:])]
        processes[process] = {
            "codes": rows,
            "tc_code0_ppm": rows[0]["tc_ppm"],
            "tc_code_n16_ppm": rows[-1]["tc_ppm"],
            "mean_dtc_per_down_step_ppm": (rows[-1]["tc_ppm"] - rows[0]["tc_ppm"]) / 16,
            "min_dtc_per_down_step_ppm": min(steps),
            "max_dtc_per_down_step_ppm": max(steps),
            "mean_step_mv": (rows[0]["vref_27"] - rows[-1]["vref_27"]) / 16 * 1000,
        }
    return {
        "source": {"json": str(source.relative_to(REPO)), "sha256": batch_sim.sha256_file(source),
                   "keys": "results['chained|<process>|3.3|<code>']"},
        "supply_v": SUPPLY_V,
        "formula": "tc_ppm = 1e6 * (vref_max - vref_min) / (165 * vref_27)",
        "processes": processes,
    }


def render(record):
    p = record["processes"]
    lines = [
        f"# Stock core: box TC at every DR-002 trim code ({record['record_id']})",
        "",
        "Issue #1031. A calculation on an archived record, not a new simulation.",
        "",
        "**Every downward code of the DR-002 trim raises the stock core's box TC, by "
        + ", ".join(f"{p[k]['mean_dtc_per_down_step_ppm']:+.2f} (`{k}`)" for k in PROCESSES)
        + " ppm/°C per code on average at 3.30 V.** The trim shortens both R2 legs, so it "
        "lowers the PTAT gain `K = R2/R1` together with VREF.",
        "",
        "| Process at 3.30 V | TC at code 0 | TC at code −16 | Mean change per downward code "
        "| Smallest and largest single step | Mean VREF step |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for k in PROCESSES:
        lines.append(
            f"| `{k}` | {p[k]['tc_code0_ppm']:.2f} | {p[k]['tc_code_n16_ppm']:.2f} | "
            f"{p[k]['mean_dtc_per_down_step_ppm']:+.2f} | "
            f"{p[k]['min_dtc_per_down_step_ppm']:+.2f} to {p[k]['max_dtc_per_down_step_ppm']:+.2f} | "
            f"{p[k]['mean_step_mv']:.3f} mV |"
        )
    lines += [
        "",
        "TC columns are box TC in ppm/°C over −40 to 125 °C. The mean change is "
        "`[TC(−16) − TC(0)] / 16`.",
        "",
        "## Box TC at each code (ppm/°C)",
        "",
        "| Code | " + " | ".join(f"`{k}`" for k in PROCESSES) + " |",
        "|---:|" + "---:|" * len(PROCESSES),
    ]
    for i, code in enumerate(CODES):
        lines.append(f"| {code} | " + " | ".join(f"{p[k]['codes'][i]['tc_ppm']:.2f}" for k in PROCESSES) + " |")
    lines += [
        "",
        "## Source and replay",
        "",
        f"- Source: `{record['source']['json']}`, `{record['source']['keys']}`, "
        f"sha256 `{record['source']['sha256']}`. It is the stock core (`n_r1=7`, `n_r2=51`) "
        "on the chained fine-trim ladder, batch fleet, 16-point sweep at 11 °C.",
        f"- Formula: `{record['formula']}`. All 51 recomputed values agree with the archived "
        f"`tc_ppm` within {AGREE_PPM:g} ppm/°C; the script stops if one does not.",
        "- The archived voltages carry six significant digits (10 µV), which is 0.05 ppm/°C "
        "on one box TC.",
        "- Replay: `python3 sim/divider-tap-trim/stock_r2_trim_tc.py --print`.",
        "",
    ]
    return "\n".join(lines)


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--print", action="store_true", dest="show")
    args = parser.parse_args(argv)
    stamp, git, now = sim_common.new_record_id()
    record = comparison() | {
        "record_id": f"{stamp}-stock-r2-trim-tc", "kind": "derived", "new_simulation": False,
        "timestamp": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "git": git,
    }
    if args.show:
        print(render(record))
        return 0
    out = HERE / "records" / record["record_id"]
    out.parent.mkdir(exist_ok=True)
    with open(f"{out}.json", "x") as fh:  # append-only: never overwrite a record
        fh.write(json.dumps(record, indent=2, sort_keys=True) + "\n")
    with open(f"{out}.md", "x") as fh:
        fh.write(render(record))
    print(out.relative_to(REPO))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
