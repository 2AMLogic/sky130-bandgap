#!/usr/bin/env python3
"""Decks and summary for the large-pair hot-state diagnosis (issue #1030).

    probe.py build      # write the netlists (git-ignored) and the decks
    ngspice -b <deck>.cir > <deck>.ngspice.out 2>&1    # one deck at a time
    probe.py summarize  # parse the logs and traces into summary.json
    probe.py report     # the record's tables, as Markdown

Every deck is one process corner (`fs`) at 2.97 V: a single-corner probe on
the dispatch host. The netlists are the pinned snapshots with the candidate's
cards (`../../large_pair.py`) plus 0 V ammeters on the output device, the
tail device and the amplifier's supply pin. Forcing sources, seeds and
ammeters exist only here; the graded circuit has none of them.
"""

import json
import os
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
CANDIDATES = HERE.parents[1]
SIM = CANDIDATES.parent
sys.path.insert(0, str(CANDIDATES))

import run_large_pair as screen  # noqa: E402

cr = screen.cr
lp = screen.lp
PROCESS, SUPPLY_V = "fs", 2.97
TEMPS = list(range(110, 126))
GDRV_TEMPS = (110, 115, 118, 120, 122, 125)
RAMP_SNAPSHOT = SIM / "startup-ramp/netlist-snapshots/20261215-031003-e2b3227c.spice"
PINNED_SEED = ".nodeset v(vref)=1.2 v(gdrv)=2.2"
# Seeds, copied from this probe set's own `*_sweep_up` traces: the regulated
# state at 115 C and the high-current state at 125 C of each bare circuit.
SEEDS = {
    "unscaled": {
        "regulated": "v(vref)=1.231744 v(gdrv)=1.926413 v(xbg.va)=0.5594227 v(xbg.vb)=0.559596 v(xbg.tail)=1.802959",
        "high": "v(vref)=2.864438 v(gdrv)=0.7407016 v(xbg.va)=0.5837766 v(xbg.vb)=0.7328019 v(xbg.tail)=2.337581",
    },
    "scaled": {
        "regulated": "v(vref)=1.19779 v(xbg.vcore)=1.232013 v(gdrv)=1.868597 v(xbg.va)=0.5594358 v(xbg.vb)=0.5596323 v(xbg.tail)=1.829517",
        "high": "v(vref)=2.754719 v(xbg.vcore)=2.833425 v(gdrv)=0.732466 v(xbg.va)=0.5832855 v(xbg.vb)=0.7294275 v(xbg.tail)=2.339144",
    },
}
# With the injector attached the bare scaled circuit's two states are the seeds.
SEEDS["scaled_injector"] = SEEDS["scaled"]
AMMETERS = {
    "XMPOUT ": ("VDD VDD ", 1, "NIOUT", "VIOUT NIOUT {node} 0"),
    "XMPAMP TAIL ": ("", 1, "NITAIL", "VITAIL NITAIL TAIL 0"),
    "XAMP VB VA GDRV TAIL VDD VSS error_amp": ("", 5, "NIAMP", "VIAMP VDD NIAMP 0"),
}
TC_VECTORS = {
    "vref": "v(vref)", "core": "{core}", "gdrv": "v(gdrv)", "va": "v(xbg.va)", "vb": "v(xbg.vb)",
    "vbq": "v(xbg.vbq)", "tail": "v(xbg.tail)", "i_supply": "v1#branch", "i_out": "v.xbg.viout#branch",
    "i_tail": "v.xbg.vitail#branch", "i_amp": "v.xbg.viamp#branch", "i_leg_a": "e.xbg.er2a_hd#branch",
    "i_leg_b": "e.xbg.er2b_hd#branch", "i_leg_r1": "e.xbg.er1_hd#branch",
}
GDRV_VECTORS = {
    "alpha": "v(alpha)", "if_injector": "ifsu", "if_bare": "ifbare", "vref_injector": "v(vrefw)",
    "vref_bare": "v(vrefn)", "va_bare": "v(xswn.va)", "vb_bare": "v(xswn.vb)", "tail_bare": "v(xswn.tail)",
    "i_supply_injector": "v3#branch", "i_supply_bare": "v4#branch",
}
CIRCUITS = {"unscaled": {"divider": None}, "scaled": {}, "scaled_injector": {}}
RENULL_N_R2 = (62, 63, 64)
RENULL_CORNER = ("tt", 3.3)
KICK_CARD = "IKICK GDRV 0 pwl(0 0 100u 0 101u 500u 300u 500u 301u 0)"
KICK_STARTS = {"scaled": "regulated", "scaled_injector": "pinned"}
KICK_READS_S = {"before": 90e-6, "held_low": 290e-6, "released_10us": 311e-6, "end": 3e-3}


def with_ammeters(body, core):
    """Break three branches of the core with 0 V sources (current probes)."""
    out, hit = [], 0
    for line in body:
        for start, (_, field, node, meter) in AMMETERS.items():
            if line.startswith(start):
                parts = line.split()
                parts[field] = node
                out += [" ".join(parts), meter.format(node=core)]
                hit += 1
                break
        else:
            out.append(line)
    if hit != len(AMMETERS):
        raise ValueError(f"expected {len(AMMETERS)} ammeter cards, edited {hit}")
    return out


def tc_netlist(circuit, seed, supply_v=SUPPLY_V, **edit):
    base = cr.netlist_body(screen.SNAPSHOTS["output-voltage-tc"])
    body = lp.body(base, **(CIRCUITS[circuit] | edit))
    if circuit == "scaled_injector":
        at = body.index(screen.CORE_INSTANCE) + 1
        body = body[:at] + [screen.INJECTOR_INSTANCE] + body[at:] + screen.injector_subckt()
    body = with_ammeters(body, "VOUT" if circuit == "unscaled" else "VCORE")
    if body.count(PINNED_SEED) != 1:
        raise ValueError("pinned seed card not found")
    if seed != "pinned":
        body[body.index(PINNED_SEED)] = ".nodeset " + SEEDS[circuit][seed]
    head = [f"* {circuit} TC bench, {seed} seed", f".param vsup={supply_v}",
            ".option wnflag=1", ".option reltol=1e-6", ".option vntol=1e-9", ".option abstol=1e-15"]
    return "\n".join(head + body) + "\n"


def bench_netlist(snapshot, circuit):
    body = lp.body(cr.netlist_body(snapshot), **CIRCUITS[circuit])
    params = [".param t_slow=1e-3", ".param t_fast=1e-6"] if snapshot == RAMP_SNAPSHOT else []
    return "\n".join([f"* {circuit} {snapshot.parent.parent.name}", f".param vsup={SUPPLY_V}", *params, ".option wnflag=1"] + body) + "\n"


def deck(title, netlist, control, temp=125, cards=(), corner=(PROCESS, SUPPLY_V)):
    lib = Path(os.environ.get("PDK_ROOT", Path.home() / ".ciel")) / "sky130A/libs.tech/combined/sky130.lib.spice"
    return "\n".join([
        f"* large-pair hot-state probe: {corner[0]}, {corner[1]} V, {title}",
        "* generated by probe.py build; see README.md",
        f".lib {lib} {corner[0]}", f".include {netlist}", *cards, f".temp {temp}", ".control",
        "save all", "set wr_singlescale", "set wr_vecnames", *control, "quit", ".endc", ".end", "",
    ])


def build():
    decks = {}
    for circuit in CIRCUITS:
        core = "v(vref)" if circuit == "unscaled" else "v(xbg.vcore)"
        vectors = " ".join(TC_VECTORS.values()).format(core=core)
        for seed in ("pinned", "regulated", "high"):
            (HERE / f"tc_{circuit}.{seed}.net.cir").write_text(tc_netlist(circuit, seed))
            ops = []
            for t in TEMPS:
                # `reset` re-reads the deck's own `.temp`, so the temperature is set after it.
                ops += ["reset", "save all", f"set temp = {t}", "op", f"wrdata {circuit}_op_{seed}_{t}.txt {vectors}"]
            decks[f"{circuit}_op_{seed}"] = deck(
                f"{circuit}, independent op at each of {TEMPS[0]}..{TEMPS[-1]} C from the {seed} seed",
                f"tc_{circuit}.{seed}.net.cir", ops)
        for name, sweep in (("up", "dc temp 110 125 1"), ("down", "dc temp 125 110 -1")):
            decks[f"{circuit}_sweep_{name}"] = deck(
                f"{circuit}, `{sweep}` from the pinned seed", f"tc_{circuit}.pinned.net.cir",
                [sweep, f"wrdata {circuit}_sweep_{name}.txt {vectors}"])
    for circuit in ("unscaled", "scaled"):
        (HERE / f"su_{circuit}.net.cir").write_text(bench_netlist(screen.SNAPSHOTS["startup-stability"], circuit))
        sweeps = []
        for t in GDRV_TEMPS:
            sweeps += [f"set temp = {t}", "dc valpha 0 1 0.004", "let ifsu = -i(vpsw)", "let ifbare = -i(vpsn)",
                       f"wrdata {circuit}_gdrv_{t}.txt {' '.join(GDRV_VECTORS.values())}"]
        decks[f"{circuit}_gdrv"] = deck(
            f"{circuit}, GDRV forced 0..VDD on the startup-stability bench (bare core and core + injector)",
            f"su_{circuit}.net.cir", sweeps)
    ramp_vectors = "v(vrefs) v(vreff) v(vrefg) v(vrefn) v(gs) v(gf) v(gg) v(gn) vslow#branch vfast#branch vdeg#branch vdegn#branch"
    (HERE / "ramp_scaled.net.cir").write_text(bench_netlist(RAMP_SNAPSHOT, "scaled"))
    decks["scaled_ramp"] = deck(
        "scaled, pinned startup-ramp bench", "ramp_scaled.net.cir",
        ["tran 200n 2.5m uic", "linearize", f"wrdata scaled_ramp.txt {ramp_vectors}"])
    # Supply on and regulated, then GDRV pulled low for 200 us and released.
    for circuit, seed in KICK_STARTS.items():
        decks[f"{circuit}_kick"] = deck(
            f"{circuit}, regulated at t = 0 ({seed} seed), {KICK_CARD.split(' ', 3)[3]} from GDRV to ground",
            f"tc_{circuit}.{seed}.net.cir",
            ["tran 1u 3m", "linearize", f"wrdata {circuit}_kick.txt v(vref) v(gdrv) v1#branch"], cards=[KICK_CARD])
    # Re-null check, the only decks off the fs / 2.97 V corner: the candidate
    # as graded at tt / 3.30 V with one coarse unit fewer and one more per leg.
    for n_r2 in RENULL_N_R2:
        (HERE / f"renull_n{n_r2}.net.cir").write_text(tc_netlist("scaled_injector", "pinned", RENULL_CORNER[1], n_r2=n_r2))
        decks[f"renull_n{n_r2}"] = deck(
            f"candidate with n_r2={n_r2}, the pinned `dc temp -40 125 11`", f"renull_n{n_r2}.net.cir",
            ["dc temp -40 125 11", f"wrdata renull_n{n_r2}.txt v(vref) v1#branch v(xbg.va) v(xbg.vb)"],
            temp=27, corner=RENULL_CORNER)
    # The scaled output is an unbuffered tap: one operating point with the
    # 500 kohm load of sim/load-regulation on it, then with the load removed.
    decks["load_500k"] = deck(
        "candidate as graded, 27 C, 500 kohm from the scaled output to ground, then open",
        "renull_n63.net.cir",
        ["op", "wrdata load_500k_loaded.txt v(vref) v(xbg.vcore) v1#branch", "alter rload = 1e15", "op",
         "wrdata load_500k_open.txt v(vref) v(xbg.vcore) v1#branch"],
        temp=27, cards=["RLOAD VREF 0 500k"], corner=RENULL_CORNER)
    for name, text in decks.items():
        (HERE / f"{name}.cir").write_text(text)
    print(f"{len(decks)} decks in {HERE.relative_to(cr.REPO_ROOT)}")


# --------------------------------------------------------------------------
# summary
# --------------------------------------------------------------------------


def table(path, names):
    """Rows of one `wrdata` file as dicts under plain names."""
    rows = [line.split() for line in path.read_text().splitlines() if line.strip()]
    data = [[float(x) for x in row] for row in rows[1:]]
    return [dict(zip(["scale", *names], row)) for row in data]


def state(row):
    """One TC-bench operating point in V and uA, with its branch."""
    ua = lambda k: abs(row[k]) * 1e6  # noqa: E731
    out = {k: row[k] for k in ("vref", "core", "gdrv", "va", "vb", "vbq", "tail")}
    out |= {"vb_minus_va_mv": (row["vb"] - row["va"]) * 1e3, "iq_ua": ua("i_supply"), "i_out_ua": ua("i_out"),
            "i_tail_ua": ua("i_tail"), "i_amp_mirrors_ua": ua("i_amp"), "i_leg_a_ua": ua("i_leg_a"),
            "i_leg_b_ua": ua("i_leg_b"), "i_leg_r1_ua": ua("i_leg_r1")}
    out["i_divider_ua"] = out["i_out_ua"] - out["i_leg_a_ua"] - out["i_leg_b_ua"]
    out["i_injector_ua"] = out["iq_ua"] - out["i_out_ua"] - out["i_tail_ua"] - out["i_amp_mirrors_ua"]
    gap, drive, headroom = abs(out["vb_minus_va_mv"]) * 1e-3, SUPPLY_V - out["gdrv"], SUPPLY_V - out["core"]
    on = gap <= screen.LOOP_GAP_MAX_V and drive <= screen.DRIVE_MAX_V and headroom >= screen.HEADROOM_MIN_V
    off = gap > screen.LOOP_GAP_MAX_V and drive > screen.DRIVE_MAX_V and headroom < screen.HEADROOM_MIN_V
    out["branch"] = "regulated" if on else "high_current" if off else "other"
    return out


def crossings(rows, key):
    """Zero crossings of one forcing current along the GDRV sweep."""
    out = []
    for a, b in zip(rows, rows[1:]):
        if (a[key] < 0) != (b[key] < 0):
            f = a[key] / (a[key] - b[key])
            at = {k: a[k] + f * (b[k] - a[k]) for k in a}
            side = "injector" if key == "if_injector" else "bare"
            out.append({
                "gdrv": at["alpha"] * SUPPLY_V, "vref": at[f"vref_{side}"], "iq_ua": abs(at[f"i_supply_{side}"]) * 1e6,
                "kind": "stable" if a[key] < 0 else "unstable",
            })
    return out


def log_notes(name):
    text = (HERE / f"{name}.ngspice.out").read_text()
    return {
        "gmin_stepping_notes": text.count("Starting dynamic gmin stepping"),
        "source_stepping_notes": len(re.findall(r"[Ss]ource stepping", text)),
        "diagnostics": sorted({ln.strip() for ln in text.splitlines() if re.search(r"Error|singular|onverg|aborted", ln)}),
    }


def summarize():
    out = {"process": PROCESS, "supply_v": SUPPLY_V, "tc_bench": {}, "gdrv_sweep": {}, "ramp": {}, "kick": {}, "renull": {}, "load_500k": {},
           "renull_corner": {"process": RENULL_CORNER[0], "supply_v": RENULL_CORNER[1]}}
    names = list(TC_VECTORS)
    for circuit in CIRCUITS:
        entry = out["tc_bench"][circuit] = {}
        for sweep in ("up", "down"):
            rows = table(HERE / f"{circuit}_sweep_{sweep}.txt", names)
            entry[f"sweep_{sweep}"] = {
                "log": log_notes(f"{circuit}_sweep_{sweep}"),
                "points": [{"temperature_c": round(r["scale"]), **state(r)} for r in rows],
            }
        for seed in ("pinned", "regulated", "high"):
            entry[f"op_{seed}"] = {
                "log": log_notes(f"{circuit}_op_{seed}"),
                "points": [{"temperature_c": t, **state(table(HERE / f"{circuit}_op_{seed}_{t}.txt", names)[0])} for t in TEMPS],
            }
    for circuit in ("unscaled", "scaled"):
        entry = out["gdrv_sweep"][circuit] = {"log": log_notes(f"{circuit}_gdrv"), "temperatures": {}}
        for t in GDRV_TEMPS:
            rows = table(HERE / f"{circuit}_gdrv_{t}.txt", list(GDRV_VECTORS))
            # Where the bare core keeps its extra states: GDRV 0.6..1.1 V.
            window = [r for r in rows if 0.6 <= r["alpha"] * SUPPLY_V <= 1.1]
            entry["temperatures"][str(t)] = {
                "bare": crossings(rows, "if_bare"), "injector": crossings(rows, "if_injector"),
                "bare_force_nearest_zero_in_window_ua": min(abs(r["if_bare"]) for r in window) * 1e6,
                "injector_force_max_in_window_ua": max(r["if_injector"] for r in window) * 1e6,
            }
    ramp_names = ["vref_slow", "vref_fast", "vref_degenerate", "vref_bare", "g_slow", "g_fast", "g_degenerate",
                  "g_bare", "i_slow", "i_fast", "i_degenerate", "i_bare"]
    rows = table(HERE / "scaled_ramp.txt", ramp_names)
    out["ramp"] = {
        "log": log_notes("scaled_ramp"), "t_end_s": rows[-1]["scale"],
        "final": {k: (abs(v) * 1e6 if k.startswith("i_") else v) for k, v in rows[-1].items() if k != "scale"},
        "vref_peak": {k: max(r[k] for r in rows) for k in ramp_names[:4]},
    }
    for circuit in KICK_STARTS:
        rows = table(HERE / f"{circuit}_kick.txt", ["vref", "gdrv", "i_supply"])
        at = lambda when: min(rows, key=lambda r: abs(r["scale"] - when))  # noqa: E731
        out["kick"][circuit] = {"log": log_notes(f"{circuit}_kick"), "card": KICK_CARD} | {
            name: {"t_s": at(when)["scale"], "vref": at(when)["vref"], "gdrv": at(when)["gdrv"],
                   "iq_ua": abs(at(when)["i_supply"]) * 1e6}
            for name, when in KICK_READS_S.items()
        }
    for n_r2 in RENULL_N_R2:
        rows = table(HERE / f"renull_n{n_r2}.txt", ["vref", "i_supply", "va", "vb"])
        vrefs = [r["vref"] for r in rows]
        vref27 = vrefs[6] + (27 - 26) / 11 * (vrefs[7] - vrefs[6])
        out["renull"][str(n_r2)] = {
            "samples": len(rows), "vref_min": min(vrefs), "vref_27": vref27, "vref_max": max(vrefs),
            "tc_ppm": (max(vrefs) - min(vrefs)) / (vref27 * 165) * 1e6,
            "iq_peak_ua": max(abs(r["i_supply"]) for r in rows) * 1e6,
            "loop_gap_max_mv": max(abs(r["va"] - r["vb"]) for r in rows) * 1e3,
        }
    reads = {k: table(HERE / f"load_500k_{k}.txt", ["vref", "core", "i_supply"])[0] for k in ("loaded", "open")}
    out["load_500k"] = {k: {"vref": r["vref"], "core": r["core"], "iq_ua": abs(r["i_supply"]) * 1e6} for k, r in reads.items()}
    out["load_500k"]["shift_mv"] = (reads["loaded"]["vref"] - reads["open"]["vref"]) * 1e3
    (HERE / "summary.json").write_text(json.dumps(out, indent=1, sort_keys=True) + "\n")
    print("summary.json written")


def report():
    """Markdown tables of summary.json, for the diagnosis record."""
    s = json.loads((HERE / "summary.json").read_text())
    recipes = ("sweep_up", "sweep_down", "op_pinned", "op_regulated", "op_high")
    cell = lambda q: f"{q['branch'].replace('_current', '')} {q['vref']:.4f} V / {q['gdrv']:.3f} V / {q['iq_ua']:.2f} µA"  # noqa: E731
    for circuit, entry in s["tc_bench"].items():
        print(f"\n### `{circuit}`: VREF / GDRV / Iq by recipe\n")
        print("| °C | `dc temp 110 125 1` | `dc temp 125 110 -1` | `op`, pinned seed | `op`, regulated seed | `op`, high seed |")
        print("|---:|---|---|---|---|---|")
        for i, t in enumerate(TEMPS):
            down = next(q for q in entry["sweep_down"]["points"] if q["temperature_c"] == t)
            row = [entry["sweep_up"]["points"][i], down, *(entry[f"op_{seed}"]["points"][i] for seed in ("pinned", "regulated", "high"))]
            print(f"| {t} | " + " | ".join(cell(q) for q in row) + " |")
        notes = ", ".join(f"{r} {entry[r]['log']['gmin_stepping_notes']}" for r in recipes)
        print(f"\ngmin-stepping notes per deck: {notes}.")
    print("\n### Branch returned by each recipe, 110–125 °C\n")
    print("| Circuit | Recipe | Regulated (°C) | High-current, GDRV below 0.8 V (°C) | High-current, GDRV above 0.8 V (°C) | gmin-stepping notes |")
    print("|---|---|---|---|---|---:|")
    spans = lambda ts: ", ".join(f"{a}–{b}" if a != b else f"{a}" for a, b in ts) or "–"  # noqa: E731

    def runs(temps):
        out = []
        for t in sorted(temps):
            if out and t == out[-1][1] + 1:
                out[-1][1] = t
            else:
                out.append([t, t])
        return out

    for circuit, entry in s["tc_bench"].items():
        for recipe in recipes:
            pts = entry[recipe]["points"]
            groups = [
                [q["temperature_c"] for q in pts if q["branch"] == "regulated"],
                [q["temperature_c"] for q in pts if q["branch"] == "high_current" and q["gdrv"] < 0.8],
                [q["temperature_c"] for q in pts if q["branch"] == "high_current" and q["gdrv"] >= 0.8],
            ]
            assert sum(map(len, groups)) == len(pts), "a point is on neither branch"
            print(f"| `{circuit}` | `{recipe}` | " + " | ".join(spans(runs(g)) for g in groups)
                  + f" | {entry[recipe]['log']['gmin_stepping_notes']} |")
    print("\n### Branch states\n")
    keys = (("vref", "VREF (V)", 6), ("core", "core output (V)", 6), ("gdrv", "GDRV (V)", 6), ("va", "VA (V)", 6),
            ("vb", "VB (V)", 6), ("vb_minus_va_mv", "VB − VA (mV)", 3), ("tail", "tail (V)", 6), ("iq_ua", "total Iq (µA)", 2),
            ("i_out_ua", "output device (µA)", 2), ("i_tail_ua", "tail device (µA)", 2),
            ("i_amp_mirrors_ua", "amplifier mirrors (µA)", 2), ("i_leg_a_ua", "leg A = Q1 emitter (µA)", 3),
            ("i_leg_b_ua", "leg B = Q2 emitters (µA)", 3), ("i_divider_ua", "divider (µA)", 3), ("i_injector_ua", "injector (µA)", 3))
    picks = (("unscaled", "regulated", 125), ("unscaled", "high", 125), ("scaled", "regulated", 125), ("scaled", "high", 125),
             ("scaled", "regulated", 118), ("scaled", "high", 118), ("scaled_injector", "pinned", 125))
    cols = [next(q for q in s["tc_bench"][c][f"op_{seed}"]["points"] if q["temperature_c"] == t) for c, seed, t in picks]
    print("| Quantity | " + " | ".join(f"`{c}`, {seed} seed, {t} °C" for c, seed, t in picks) + " |")
    print("|---|" + "---:|" * len(picks))
    print("| branch | " + " | ".join(q["branch"] for q in cols) + " |")
    for key, label, digits in keys:
        print(f"| {label} | " + " | ".join(f"{q[key] + 0.0:.{digits}f}" for q in cols) + " |")
    print("\n### GDRV-forced sweep: zero crossings of the forcing current\n")
    print("| Circuit | °C | Bare core: solutions | Bare: smallest abs. forcing current, GDRV 0.6–1.1 V (µA) "
          "| Core + injector: solutions | Injector: largest forcing current, GDRV 0.6–1.1 V (µA) |")
    print("|---|---:|---|---:|---|---:|")
    point = lambda c: f"{c['kind']} at {c['gdrv']:.3f} V (VREF {c['vref']:.4f} V, {c['iq_ua']:.1f} µA)"  # noqa: E731
    for circuit, entry in s["gdrv_sweep"].items():
        for t, row in entry["temperatures"].items():
            print(f"| `{circuit}` | {t} | {len(row['bare'])}: " + "; ".join(point(c) for c in row["bare"])
                  + f" | {row['bare_force_nearest_zero_in_window_ua']:.3f} | {len(row['injector'])}: "
                  + "; ".join(point(c) for c in row["injector"]) + f" | {row['injector_force_max_in_window_ua']:.1f} |")
    print("\n### Supply-ramp transient (scaled, 125 °C)\n")
    print("| Instance | VREF at 2.5 ms (V) | GDRV at 2.5 ms (V) | Supply current at 2.5 ms (µA) | VREF peak (V) |")
    print("|---|---:|---:|---:|---:|")
    f = s["ramp"]["final"]
    for inst, label in (("slow", "core + injector, 1 ms ramp"), ("fast", "core + injector, 1 µs ramp"),
                        ("degenerate", "core + injector, 1 ns step, GDRV at VDD"), ("bare", "bare core, 1 ns step, GDRV at VDD")):
        print(f"| {label} | {f['vref_' + inst]:.6f} | {f['g_' + inst]:.4f} | {f['i_' + inst]:.2f} | {s['ramp']['vref_peak']['vref_' + inst]:.4f} |")
    print("\n### GDRV kick transient (scaled, 125 °C)\n")
    print("| Circuit | Before the kick (90 µs) | Held low (290 µs) | 10 µs after release (311 µs) | End (3 ms) |")
    print("|---|---|---|---|---|")
    for circuit, entry in s["kick"].items():
        print(f"| `{circuit}` | " + " | ".join(
            f"VREF {entry[k]['vref']:.4f} V, GDRV {entry[k]['gdrv']:.3f} V, {entry[k]['iq_ua']:.2f} µA"
            for k in KICK_READS_S) + " |")


    print("\n### Re-null check (candidate as graded, tt / 3.30 V)\n")
    print("| n_r2 | VREF min (V) | VREF 27 °C (V) | VREF max (V) | Box TC (ppm/°C) | Peak Iq (µA) | Largest abs(VA − VB) (mV) |")
    print("|---:|---:|---:|---:|---:|---:|---:|")
    for n_r2, row in s["renull"].items():
        print(f"| {n_r2} | {row['vref_min']:.6f} | {row['vref_27']:.6f} | {row['vref_max']:.6f} | {row['tc_ppm']:.2f} "
              f"| {row['iq_peak_ua']:.2f} | {row['loop_gap_max_mv']:.3f} |")


if __name__ == "__main__":
    {"build": build, "summarize": summarize, "report": report}[sys.argv[1]]()
