#!/usr/bin/env python3
"""Project the DR-005 row 1c untrimmed spread of `renull-divider` and the
`low-gain` variant from committed evidence only (issue #956).

Everything here is a pure function of committed records; nothing is
simulated. A reader reproduces every number with

    python3 sim/row1c-spread-study/project_spread.py --gain <offset-gain record json> \\
        --tc <low-gain-tc record json> --out <record id>

Inputs and what each supplies:

- the December qualification record: the campaign's sample sigma of VREF at
  -40 / 27 / 125 C (`tt_mm`, 3.30 V);
- the r5 diagnosis record: the offset budget's variance shares per
  contributor and temperature (`amp`, `ptat`, `ctat`, `resistor`);
- the offset-gain record: `dVREF/dVOS` of stock, `renull-divider` and
  `low-gain-f22` at `tt`, 3.30 V, -40 / 27 / 125 C, and each probe's
  operating point (VA - VBQ is the pair's dVBE);
- the archived 45-corner `renull-divider` TC record: its deterministic VREF
  at every process and the three temperatures at 3.30 V (mean proxy);
- the low-gain TC record: the same for the variant at four centring settings.

Projection (the issue's comparison). With sigma(T) the campaign spread,
f(T) the amplifier's share of its variance, G the measured offset gain and
B = K x tap the gain a resistor-ratio error reaches the output through,

    sigma'(T) = sigma(T) * sqrt(f(T) * (G/Gstock)^2 + (1 - f(T)) * (B/Bstock)^2)

independent terms, the intrinsic amplifier and Q1 mismatch unchanged, one
spread per temperature across processes, divider mismatch neglected.

Per-contributor projection (the sensitivity). The same campaign sigma split
by the budget's shares, each term carried through its own gain: the amplifier
offset and the pair's dVBE mismatch both enter the loop equation exactly as
VOS does (gain G/Gstock), the Q2 V_EB term reaches the tap at unity times the
tap ratio, the resistor-ratio term is `dVBE * K * tap * sigma(K)/K` with
sigma(K)/K from the PDK's own mismatch coefficients on each design's chained
legs, and the divider's tap-ratio mismatch is a new term.

Window 1.176-1.224 V. Deterministic VREF is the mean proxy; bounds are
mean +/- 3 sigma'; both signed margins are reported for all 15 process x
temperature points at 3.30 V, at one realizable centring per variant.
"""

import argparse
import json
import math
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import row1c_common as c  # noqa: E402

cr, sim_common, sha256_file = c.cr, c.sim_common, c.batch_sim.sha256_file
QUALIFICATION = c.SIM / "monte-carlo-untrimmed/records/20261219-163028-d45bfd82-dr005-qualification.json"
R5 = c.SIM / "monte-carlo-untrimmed/records/20261219-163028-d45bfd82-dr005-diagnosis-r5.json"
RENULL_TC = c.RENULL_SNAPSHOT.parent.parent / "records" / (c.RENULL_SNAPSHOT.stem + ".json")
RATIFIED_WINDOW = sim_common.RATIFIED_VREF_WINDOW_V
RUNNER = "sim/row1c-spread-study/project_spread.py"
PROVISIONAL = {"stock": {-40: 9.87, 27: 9.92, 125: 9.95},
               "renull-divider": {-40: 10.23, 27: 10.28, 125: 10.31}}
DEVIATION_FLAG = 0.02
# The gain was measured once for the variant, at this fine-unit count; one fine unit
# moves K by 0.38 % and the gain by under 0.3 %.
GAIN_DESIGN = c.low_gain_name(22)
GAIN_DESIGNS = ("stock", "renull-divider", GAIN_DESIGN)
GRID_POINTS = [(p, t) for p in c.PROCESSES for t in c.GAIN_TEMPS_C]
# The routed chain's own per-instance terms (stock snapshot, SIZING note).
HEAD_OHM, BODY_OHM_PER_UM = 379.705, 324.827
# The PDK's res_high_po model (models_resistors.spice, models_global.spice, nominal
# corner): rhead = 345.8312 / (weff + 0.1558), rbody = 325 * leff / weff, and the
# local-mismatch coefficients 6.3 % / sqrt(w * mult) on rhead and 2.06 % / sqrt(w * l
# * mult) on rbody, with weff = w - 0.0672 * max(0.69 - w, 0) - 0.001, leff = l + 0.247.
RHEAD_PS, RBODY_SQ, WEFF_FIX, LEFF_FIX = 345.8312, 325.0, 0.001, 0.247
MM_HEAD, MM_BODY = 0.063, 0.0206
REPLICA_UM = 0.5
# Footprints before routing and packing: generator bounding boxes of the stock groups
# (20261120-sizing.md) and DR-026's 10.49 um^2 per coarse resistor unit.
PNP_LARGE_UM2 = 29.26 * 9.14 / 8
COARSE_UNIT_UM2 = 10.49
HEADROOM_UM2 = 2972.972
CHAIN = {  # R1 coarse units, R2 coarse + fine units per leg, divider (top, bottom) units
    "stock": {"r1": 7, "r2": (49, 20), "divider": None, "w": 1.0, "l": 5.0},
    "renull-divider": {"r1": 7, "r2": (55, 22), "divider": (14, 246), "w": 1.0, "l": 5.0},
}
for _f in c.LOW_GAIN_CENTRINGS.values():
    CHAIN[c.low_gain_name(_f)] = {"r1": c.lg.N_R1, "r2": (c.lg.R2_COARSE, _f), "divider": (c.lg.DIV_TOP, c.lg.DIV_BOTTOM),
                                  "w": c.lg.DIV_W_UM, "l": c.lg.DIV_L_UM}


def load_spread():
    """The campaign sigma and the budget's variance shares per temperature."""
    qual = json.loads(QUALIFICATION.read_text())
    sigma = {int(t["temperature_c"]): t["sigma_v"] for t in qual["qualification"]["temperatures"]}
    r5 = json.loads(R5.read_text())
    share = {int(t["temperature_c"]): t["variance_share"] for t in r5["analysis"]["contributors"]}
    if set(sigma) != set(c.GAIN_TEMPS_C) or set(share) != set(sigma):
        raise ValueError("the qualification and diagnosis records do not cover -40 / 27 / 125 C")
    return sigma, share


def require(ok, what):
    if not ok:
        raise ValueError(f"not projectable: {what}")


def require_passing(name, rec):
    """A record whose own verdict, blockers or PDK check failed is no input."""
    require(rec["overall_pass"] is True and not rec["overall_blockers"] and not rec["execution"]["blockers"],
            f"{name}: the record did not pass: {rec['overall_blockers'] or rec['execution']['blockers']}")
    require(rec["pdk"]["matches_pin"] is True and rec["execution"]["remote_pdk_matches_pin"] is True,
            f"{name}: the PDK does not match the pin")


def require_exactly(name, keys, expected):
    require(len(keys) == len(expected) and set(keys) == set(expected),
            f"{name}: got {sorted(keys)}, expected one each of {sorted(expected)}")


def finite(x):
    return isinstance(x, (int, float)) and math.isfinite(x)


def check_gain_record(rec):
    require_passing("offset gain", rec)
    require_exactly("offset gain", [(r["design"], r["process"], r["temperature_c"], r["supply_v"]) for r in rec["corners"]],
                    [(d, "tt", t, c.SUPPLY_V) for d in GAIN_DESIGNS for t in c.GAIN_TEMPS_C])
    for r in rec["corners"]:
        where = f"offset gain {r['design']} / {r['temperature_c']} C"
        require(r["klt_status"] == "pass" and all(ch["pass"] for ch in r["checks"]), f"{where}: a check failed")
        require([p["vos_v"] for p in r["points"]] == list(c.VOS_VALUES_V)
                and all(p["verdict"] == "regulated" for p in r["points"]), f"{where}: not regulated at every VOS")
        require(finite(r["gain_vv"]) and r["gain_vv"] > 0, f"{where}: gain {r['gain_vv']}")


def check_tc_record(rec):
    require_passing("low-gain TC", rec)
    require_exactly("low-gain TC settings", [(k, s["fine_units"]) for k, s in rec["settings"].items()],
                    c.LOW_GAIN_CENTRINGS.items())
    for label, s in rec["settings"].items():
        require(s["pass"] is True, f"low-gain TC {label}: the setting did not pass")
        require_exactly(f"low-gain TC {label}", [(cn["process"], cn["supply_v"]) for cn in s["corners"]],
                        [(p, c.SUPPLY_V) for p in c.PROCESSES])
        for cn in s["corners"]:
            require(cn["grade"] == "pass" and cn["bench_pass"] is True and cn["klt_status"] == "pass" and not cn["flagged"],
                    f"low-gain TC {label} / {cn['process']}: sweep grade {cn['grade']}, not a mean proxy")


def check_renull_record(rec):
    require_passing("renull-divider TC", rec)
    rows = [r for r in rec["corners"] if r["supply_v"] == c.SUPPLY_V]
    require_exactly("renull-divider TC", [(r["process"], r["temperature_c"]) for r in rows],
                    [(p, t) for p in c.PROCESSES for t in c.GAIN_TEMPS_C])
    require(all(r["pass"] is True for r in rows), "renull-divider TC: a 3.30 V corner failed")


def load_inputs(gain_json, tc_json):
    """Everything the projection reads: the spread inputs above, the measured
    gains with each probe's dVBE, and the two study records. Both records must
    be complete and passing."""
    sigma, share = load_spread()
    gain = json.loads(Path(gain_json).resolve().read_text())
    check_gain_record(gain)
    gains, dvbe = {}, {}
    for row in gain["corners"]:
        key = (row["design"], int(row["temperature_c"]))
        gains[key] = row["gain_vv"]
        zero = next(p for p in row["points"] if p["vos_v"] == 0.0)
        dvbe[key] = zero["va"] - zero["vbq"]
    tc = json.loads(Path(tc_json).resolve().read_text())
    check_tc_record(tc)
    paths = {"qualification": QUALIFICATION, "diagnosis_r5": R5, "offset_gain": Path(gain_json).resolve(),
             "low_gain_tc": Path(tc_json).resolve(), "renull_tc": RENULL_TC}
    return sigma, share, gains, dvbe, gain, tc, {k: {"path": str(p.relative_to(cr.REPO_ROOT)), "sha256": sha256_file(p)}
                                                for k, p in paths.items()}


def unit_r(length_um):
    return HEAD_OHM + BODY_OHM_PER_UM * length_um


def k_and_tap(name):
    ch = CHAIN[name]
    r1 = ch["r1"] * unit_r(5.0)
    r2 = ch["r2"][0] * unit_r(5.0) + ch["r2"][1] * unit_r(REPLICA_UM)
    tap = 1.0 if not ch["divider"] else ch["divider"][1] / sum(ch["divider"])
    return r2 / r1, tap, r1, r2


def pdk_parts(w, l):
    weff = w - 0.0672 * max(0.69 - w, 0.0) - WEFF_FIX
    return RHEAD_PS / (weff + 0.1558), RBODY_SQ * (l + LEFF_FIX) / weff


def unit_sigma(w, l, mult=1.0):
    """One `res_high_po` instance's 1-sigma mismatch in ohms (PDK model)."""
    head, body = pdk_parts(w, l)
    return math.hypot(head * MM_HEAD / math.sqrt(w * mult), body * MM_BODY / math.sqrt(w * l * mult))


def leg_sigma(name, leg):
    """sigma of one chained leg as the netlist models it: the body device plus
    the replica of the other n = N - 1 units. The leg carries the replica's own
    drop plus the series VCVS's n - 1 copies of it: n times one mismatch draw,
    whose sigma is a unit's over sqrt(n)."""
    ch = CHAIN[name]
    n = (ch["r1"] if leg == "r1" else ch["r2"][0] + ch["r2"][1]) - 1  # n_*_ov
    body_l = 5.0 * (ch["r1"] if leg == "r1" else ch["r2"][0] + ch["r2"][1] * REPLICA_UM / 5.0) - n * REPLICA_UM
    return math.hypot(unit_sigma(1.0, body_l), n * unit_sigma(1.0, REPLICA_UM, n))


def divider_sigma(name, vref):
    """sigma of the tap ratio (relative) and of VREF at the tap, from N_top and
    N_bottom separately contacted identical units in series."""
    ch = CHAIN[name]
    if not ch["divider"]:
        return {"sigma_rel": 0.0, "sigma_v": 0.0, "top": None, "bottom": None}
    top, bottom = ch["divider"]
    w, l = ch["w"], ch["l"]
    head, body = pdk_parts(w, l)
    r_unit = head + body
    s_top, s_bottom = unit_sigma(w, l) / (math.sqrt(top) * r_unit), unit_sigma(w, l) / (math.sqrt(bottom) * r_unit)
    tap = bottom / (top + bottom)
    rel = (1.0 - tap) * math.hypot(s_top, s_bottom)
    return {"sigma_rel": rel, "sigma_v": vref * rel, "top": s_top, "bottom": s_bottom, "unit_ohm": r_unit}


def renull_means():
    """`{(process, temperature): VREF}` of the archived 45-corner record at 3.30 V.
    The three outer temperatures return the same sweep; the record's 27 C
    reading is the chord between its 26 C and 37 C samples."""
    data = json.loads(RENULL_TC.read_text())
    check_renull_record(data)
    out, sweep = {}, {}
    for row in data["corners"]:
        if row["supply_v"] != c.SUPPLY_V:
            continue
        v = {m["name"]: m["value"] for m in row["measurements"]}
        sweep.setdefault(row["process"], []).append((row["temperature_c"], v["vref_s0"], v["vref_27"], v["vref_s15"]))
    for process, rows in sweep.items():
        for k in range(1, 4):
            if max(r[k] for r in rows) - min(r[k] for r in rows) > 2e-6:
                raise ValueError(f"renull-divider {process}: outer temperatures disagree by more than 2 uV")
        cold, room, hot = rows[0][1:]
        out.update({(process, -40): cold, (process, 27): room, (process, 125): hot})
    return out


def low_gain_means(tc):
    """`{setting: {(process, temperature): VREF}}` from the variant TC record."""
    out = {}
    for label, s in tc["settings"].items():
        means = {}
        for cn in s["corners"]:
            samples = {sp["temperature_c"]: sp["vref"] for sp in cn["samples"]}
            means.update({(cn["process"], -40): samples[-40], (cn["process"], 27): cn["vref_27"],
                          (cn["process"], 125): samples[125]})
        out[label] = means
    return out


def project(name, means, gains, sigma, share, dvbe, stock_name="stock", gain_name=None):
    """The 15-point table of one variant at one centring, both projections.
    `gain_name` is the design the gain was measured on when it differs."""
    require_exactly(f"{name} mean proxies", list(means), GRID_POINTS)
    require(all(finite(v) for v in means.values()), f"{name}: a mean proxy is not a number")
    gain_name = gain_name or name
    k, tap, r1, r2 = k_and_tap(name)
    ks, taps, r1s, r2s = k_and_tap(stock_name)
    s_k = math.hypot(leg_sigma(name, "r1") / r1, leg_sigma(name, "r2") / r2)
    s_ks = math.hypot(leg_sigma(stock_name, "r1") / r1s, leg_sigma(stock_name, "r2") / r2s)
    rows = []
    for (process, temp), mu in sorted(means.items(), key=lambda kv: (kv[0][1], kv[0][0])):
        g_ratio = gains[(gain_name, temp)] / gains[(stock_name, temp)]
        b_ratio = k * tap / (ks * taps)
        s = sigma[temp]
        sigma_primary = s * math.sqrt(share[temp]["amp"] * g_ratio ** 2 + (1.0 - share[temp]["amp"]) * b_ratio ** 2)
        g_res = dvbe[(gain_name, temp)] * k * tap * s_k / (dvbe[(stock_name, temp)] * ks * s_ks)
        terms = {
            "amp": s * math.sqrt(share[temp]["amp"]) * g_ratio,
            "ptat": s * math.sqrt(share[temp]["ptat"]) * g_ratio,
            "ctat": s * math.sqrt(share[temp]["ctat"]) * tap,
            "resistor": s * math.sqrt(share[temp]["resistor"]) * g_res,
            "divider": divider_sigma(name, mu)["sigma_v"],
        }
        sigma_refined = math.sqrt(sum(t * t for t in terms.values()))
        row = {"process": process, "temperature_c": temp, "mean_v": mu, "campaign_sigma_v": s,
               "gain_ratio": g_ratio, "b_ratio": b_ratio, "resistor_gain_ratio": g_res}
        for label, sg in (("primary", sigma_primary), ("refined", sigma_refined)):
            row[label] = {"sigma_v": sg, "lower_v": mu - 3 * sg, "upper_v": mu + 3 * sg,
                          "margin_lower_v": mu - 3 * sg - RATIFIED_WINDOW[0], "margin_upper_v": RATIFIED_WINDOW[1] - (mu + 3 * sg)}
        row["refined_terms_v"] = terms
        rows.append(row)
    summary = {}
    for label in ("primary", "refined"):
        lo = min(rows, key=lambda r: r[label]["margin_lower_v"])
        hi = min(rows, key=lambda r: r[label]["margin_upper_v"])
        width = max(r[label]["upper_v"] for r in rows) - min(r[label]["lower_v"] for r in rows)
        summary[label] = {
            "width_v": width, "excess_v": width - (RATIFIED_WINDOW[1] - RATIFIED_WINDOW[0]),
            "fits": all(r[label]["margin_lower_v"] >= 0 and r[label]["margin_upper_v"] >= 0 for r in rows),
            "limiting_lower": {"point": [lo["process"], lo["temperature_c"]], "margin_v": lo[label]["margin_lower_v"]},
            "limiting_upper": {"point": [hi["process"], hi["temperature_c"]], "margin_v": hi[label]["margin_upper_v"]},
            "worst_margin_v": min(lo[label]["margin_lower_v"], hi[label]["margin_upper_v"]),
            "best_common_shift_v": ((RATIFIED_WINDOW[0] - min(r[label]["lower_v"] for r in rows))
                                    + (RATIFIED_WINDOW[1] - max(r[label]["upper_v"] for r in rows))) / 2,
        }
    return {"design": name, "gain_design": gain_name, "k": k, "tap": tap, "b": k * tap,
            "sigma_k_over_k": s_k, "sigma_k_over_k_stock": s_ks,
            "divider": divider_sigma(name, sum(means.values()) / len(means)), "rows": rows, "summary": summary}


def area_addition(name):
    """Footprint the variant adds to the stock core, before routing and packing."""
    ch, st = CHAIN[name], CHAIN["stock"]
    out = {}
    if name.startswith("low-gain"):
        out["q2_large_units"] = {"count": c.lg.Q2_UNITS - 8, "um2": (c.lg.Q2_UNITS - 8) * PNP_LARGE_UM2}
    out["r1_units"] = {"count": ch["r1"] - st["r1"], "um2": (ch["r1"] - st["r1"]) * COARSE_UNIT_UM2}
    coarse = 2 * (ch["r2"][0] - st["r2"][0])
    fine = 2 * (ch["r2"][1] - st["r2"][1])
    out["r2_coarse_units"] = {"count": coarse, "um2": coarse * COARSE_UNIT_UM2}
    out["r2_fine_units"] = {"count": fine, "um2": fine * COARSE_UNIT_UM2,
                            "note": "not sized; each charged a coarse unit's footprint"}
    if ch["divider"]:
        units = sum(ch["divider"])
        length_factor = (ch["l"] + 8.6) / (5.0 + 8.6)  # DR-026's 13.60 um pitch for 5 um units
        out["divider_units"] = {"count": units, "um2": units * COARSE_UNIT_UM2 * length_factor,
                                "note": f"{ch['w']:g} x {ch['l']:g} um units charged DR-026's per-unit "
                                        f"footprint scaled by unit length ({length_factor:.3f})"}
    total = sum(v["um2"] for v in out.values())
    return {"items": out, "total_um2": total, "headroom_um2": HEADROOM_UM2,
            "fraction": total / HEADROOM_UM2, "remaining_um2": HEADROOM_UM2 - total,
            "excluded": "routing, packing, and any output buffer"}


def fmt(x, unit="mV", digits=3):
    if x is None:
        return "-"
    return f"{x * 1e3:.{digits}f}" if unit == "mV" else f"{x:.{digits}g}"


def render(rec):
    L = [f"# {rec['experiment']['title']}", "",
         *sim_common.render_record_id_experiment(rec["record_id"], c.SLUG, rec["experiment"]["title"]),
         f"- **Claim**: {rec['experiment']['claim']}",
         f"- **Supersedes**: {rec['supersedes'] or '(none)'}"
         + (f" -- {rec['supersedes_reason']}" if rec["supersedes_reason"] else ""), "",
         f"Minted by `sim/row1c-spread-study/project_spread.py` from committed records only "
         f"(sha256 of each input in the JSON). Deterministic VREF is the mean proxy; sigma is the "
         f"December campaign's sample sigma scaled by the measured offset gains. **No Monte Carlo was run.** "
         f"Row 1c stays a measured FAIL.", ""]
    L += ["## Offset gain, measured", "",
          "`dVREF/dVOS = (VREF(+0.5 mV) - VREF(-0.5 mV)) / 1 mV` at `tt`, 3.30 V (record "
          f"`{rec['inputs']['offset_gain']['path']}`, each deck with its archived 2.2 V GDRV seed and "
          "`reltol=1e-6`; the earlier probe description named a 2.0 V seed and is not replayed). "
          "Provisional gains are the issue's inputs.", "",
          "| Design | T (C) | dVREF/dVOS (V/V) | Provisional (V/V) | Deviation | dVBE (mV) |", "|---|---:|---:|---:|---:|---:|"]
    for g in rec["gain"]:
        dev = None if g["provisional_vv"] is None else (g["gain_vv"] - g["provisional_vv"]) / g["provisional_vv"]
        L.append(f"| `{g['design']}` | {g['temperature_c']} | {g['gain_vv']:.6f} | "
                 f"{'-' if g['provisional_vv'] is None else format(g['provisional_vv'], '.2f')} | "
                 f"{'n/a (new)' if dev is None else f'{dev * 100:+.3f} %' + (' **(> 2 %)**' if abs(dev) > DEVIATION_FLAG else '')} | "
                 f"{g['dvbe_v'] * 1e3:.3f} |")
    L += ["", "Deviations over 2 % from the provisional gains: " + (rec["gain_deviation_note"] or "none") + ".", "",
          "## Chained-unit gains", "",
          "`K = R2/R1` from the per-instance terms 379.705 ohm + 324.827 ohm/um on each leg's units; "
          "`B = K x tap` is the resistor-ratio term's gain.", "",
          "| Variant | R1 units | R2 units per leg | Divider | K | tap | B | B/Bstock | G/Gstock (-40 / 27 / 125 C) | sigma(K)/K |",
          "|---|---:|---|---|---:|---:|---:|---:|---|---:|"]
    for v in rec["variants"]:
        ratios = " / ".join(f"{r['gain_ratio']:.4f}" for r in sorted(v["rows"], key=lambda r: r["temperature_c"]) if r["process"] == "tt")
        div = f"{v['design']}"
        L.append(f"| `{v['design']}` | {CHAIN[v['design']]['r1']} | {CHAIN[v['design']]['r2'][0]} + {CHAIN[v['design']]['r2'][1]} | "
                 f"{v['divider_units']} | {v['k']:.4f} | {v['tap']:.5f} | {v['b']:.4f} | {v['rows'][0]['b_ratio']:.4f} | {ratios} | {v['sigma_k_over_k'] * 1e3:.2f}e-3 |")
    L += ["", "## Result", "",
          "| Variant | Centring | Projection | Width (mV) | Excess over 48 mV | Fits window | Limiting lower | Limiting upper | Worst margin (mV) | Best common shift (mV) |",
          "|---|---|---|---:|---:|---|---|---|---:|---:|"]
    for v in rec["variants"]:
        for label in ("primary", "refined"):
            s = v["summary"][label]
            excess = fmt(max(s["excess_v"], 0.0)) + (f" ({fmt(-s['excess_v'])} inside)" if s["fits"] else "")
            L.append(f"| `{v['design']}` | {v['centring']} | {label} | {fmt(s['width_v'])} | {excess} | "
                     f"{'yes' if s['fits'] else 'no'} | `{s['limiting_lower']['point'][0]}` / {s['limiting_lower']['point'][1]} C: {fmt(s['limiting_lower']['margin_v'])} | "
                     f"`{s['limiting_upper']['point'][0]}` / {s['limiting_upper']['point'][1]} C: {fmt(s['limiting_upper']['margin_v'])} | "
                     f"{fmt(s['worst_margin_v'])} | {fmt(s['best_common_shift_v'])} |")
    L += ["", rec["determination"], ""]
    for v in rec["variants"]:
        L += [f"## `{v['design']}` at {v['centring']}: the 15 points at 3.30 V", "",
              "Mean proxy: deterministic VREF; sigma: campaign sigma scaled; bounds mean +/- 3 sigma. "
              "Margins are signed against 1.176 V and 1.224 V.", "",
              "| Process | T (C) | Mean proxy (V) | sigma' primary (mV) | Mean - 3sigma' (V) | Mean + 3sigma' (V) | Margin lower (mV) | Margin upper (mV) | sigma' refined (mV) | Margin lower (mV) | Margin upper (mV) |",
              "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
        for r in sorted(v["rows"], key=lambda r: (c.PROCESSES.index(r["process"]), r["temperature_c"])):
            p, q = r["primary"], r["refined"]
            L.append(f"| `{r['process']}` | {r['temperature_c']} | {r['mean_v']:.7f} | {fmt(p['sigma_v'])} | {p['lower_v']:.7f} | "
                     f"{p['upper_v']:.7f} | {fmt(p['margin_lower_v'])} | {fmt(p['margin_upper_v'])} | {fmt(q['sigma_v'])} | "
                     f"{fmt(q['margin_lower_v'])} | {fmt(q['margin_upper_v'])} |")
        L.append("")
    L += ["## Equations and assumptions", "",
          "1. **Primary projection** (the issue's comparison): `sigma'(T) = sigma(T) * sqrt(f(T) * (G/Gstock)^2 + "
          "(1 - f(T)) * (B/Bstock)^2)` with sigma the qualification record's `sigma_v`, f the r5 `variance_share.amp`, "
          "G the measured `dVREF/dVOS` of each design at the same temperature, and B = K x tap from the chained units. "
          "Independent terms; intrinsic amplifier and Q1 mismatch unchanged; one spread per temperature across "
          "processes; divider mismatch neglected.",
          "2. **Per-contributor projection**: the same sigma split by the budget's shares (`amp`, `ptat`, `ctat`, "
          "`resistor`) and each term carried through its own gain relative to stock. The amplifier offset and the "
          "pair's dVBE mismatch enter the loop equation exactly as VOS does, so both take G/Gstock. The Q2 V_EB "
          "term takes the tap ratio. The resistor-ratio term is `dVBE * K * tap * sigma(K)/K` with dVBE from each "
          "probe's operating point (VA - VBQ at VOS = 0) and sigma(K)/K from the PDK's mismatch coefficients "
          "(6.3 %/sqrt(w*mult) on the head, 2.06 %/sqrt(w*l*mult) on the body) on each design's chained legs as the "
          "netlist models them: the body device plus N-1 times the drop of one mult = N-1 replica (its own drop and the "
          "VCVS's N-2 copies, one mismatch draw). The divider's tap-ratio mismatch, "
          "(1 - tap) * sigma_unit/R_unit * hypot(1/sqrt(N_top), 1/sqrt(N_bottom)), is a new term the primary projection omits.",
          "3. **Centring**: one realizable setting per variant for all 15 points, no trim and no per-corner or "
          "per-temperature shift. `renull-divider` is taken as archived (55 coarse + 22 fine R2 units, 14 + 246 "
          "divider). The low-gain variant's lever is its R2 fine-unit count; the setting with the largest worst "
          f"margin is `{rec['chosen']}`. The width, `max(mean + 3sigma') - min(mean - 3sigma')`, is invariant "
          "under a common shift; the best common shift is reported for information.",
          "4. **Sources of spread**: sigma is the `tt_mm` campaign's sample sigma (N = 9,710 of 13,000 converged at "
          "-40 C, 5,000 at 27 C and 125 C); the process axis enters only through the deterministic mean proxies. "
          "The variant's own PNP mismatch is assumed unchanged because Q1 keeps its eight small units; its larger "
          "Q2 (24 units against 8) can only lower that term. No joint process x mismatch evidence exists.", ""]
    L += ["## Area estimate", "", "| Variant | Addition | Count | Area (um^2) |", "|---|---|---:|---:|"]
    for v in rec["variants"]:
        a = v["area"]
        for key, item in a["items"].items():
            if item["count"] == 0:
                continue
            L.append(f"| `{v['design']}` | {key} | {item['count']} | {item['um2']:.1f} |")
        L.append(f"| `{v['design']}` | **total** | | **{a['total_um2']:.1f}** of {a['headroom_um2']:.3f} "
                 f"({a['fraction'] * 100:.1f} %), {a['remaining_um2']:.1f} left |")
    L += ["", "Footprints before routing and packing: 33.42 um^2 per large PNP unit (the 29.26 x 9.14 um group "
          "over 8 units), DR-026's 10.49 um^2 per coarse resistor unit, fine units charged the same, divider "
          "units charged DR-026's per-unit footprint scaled by unit length. Excluded: routing, packing and "
          "any output buffer.", "", "## Inputs", "", *(f"- `{k}`: [`{v['path']}`]({c.record_link(v['path'], HERE / 'records')}) "
          f"sha256 `{v['sha256']}`" for k, v in rec["inputs"].items()), ""]
    return "\n".join(L)


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--gain", required=True, help="the offset-gain record json")
    parser.add_argument("--tc", required=True, help="the low-gain TC record json")
    parser.add_argument("--out", required=True, help="record id of the projection record to write")
    parser.add_argument("--supersedes", default="", help="record id this projection corrects")
    parser.add_argument("--supersedes-reason", default="", help="what it corrects, one sentence")
    parser.add_argument("--check", action="store_true", help="print the summaries and write nothing")
    args = parser.parse_args(argv)
    sigma, share, gains, dvbe, gain_rec, tc_rec, inputs = load_inputs(args.gain, args.tc)
    means = {"renull-divider": renull_means(), **low_gain_means(tc_rec)}
    variants = [project("renull-divider", means["renull-divider"], gains, sigma, share, dvbe)]
    candidates = []
    for label, fine in c.LOW_GAIN_CENTRINGS.items():
        name = c.low_gain_name(fine)
        v = project(name, means[label], gains, sigma, share, dvbe, gain_name=GAIN_DESIGN)
        v["label"], v["fine"] = label, fine
        candidates.append(v)
    chosen = max(candidates, key=lambda v: (v["summary"]["primary"]["worst_margin_v"], -v["fine"]))
    variants.append(chosen)
    others = [v for v in candidates if v is not chosen]
    gain_rows = []
    for (design, temp), g in sorted(gains.items(), key=lambda kv: (kv[0][0], kv[0][1])):
        prov = PROVISIONAL.get(design, {}).get(temp)
        gain_rows.append({"design": design, "temperature_c": temp, "gain_vv": g, "provisional_vv": prov,
                          "dvbe_v": dvbe[(design, temp)]})
    flagged = [g for g in gain_rows if g["provisional_vv"] is not None
               and abs(g["gain_vv"] - g["provisional_vv"]) / g["provisional_vv"] > DEVIATION_FLAG]
    note = ("; ".join(f"`{g['design']}` at {g['temperature_c']} C" for g in flagged) if flagged else "none")
    for v in variants:
        v["centring"] = ("as archived: R2 55 + 22 fine units, divider 14 + 246" if v["design"] == "renull-divider"
                         else f"R2 66 + {v['fine']} fine units per leg (setting `{v['label']}`)")
        v["divider_units"] = "none" if not CHAIN[v["design"]]["divider"] else " + ".join(str(n) for n in CHAIN[v["design"]]["divider"])
        v["area"] = area_addition(v["design"])
    for v in others:
        v["centring"] = f"R2 66 + {v['fine']} fine units per leg (setting `{v['label']}`)"
        v["divider_units"] = " + ".join(str(n) for n in CHAIN[v["design"]]["divider"])
    best = chosen
    p, q = best["summary"]["primary"], best["summary"]["refined"]
    ren = variants[0]["summary"]["primary"]
    determination = (
        f"**Determination.** `renull-divider` as archived projects a width of {fmt(ren['width_v'])} mV "
        f"({fmt(ren['excess_v'])} mV over the 48 mV window; limiting points `{ren['limiting_lower']['point'][0]}` / "
        f"{ren['limiting_lower']['point'][1]} C at {fmt(ren['limiting_lower']['margin_v'])} mV and "
        f"`{ren['limiting_upper']['point'][0]}` / {ren['limiting_upper']['point'][1]} C at {fmt(ren['limiting_upper']['margin_v'])} mV); "
        f"a common shift cannot remove the excess. The best variant tried is `{best['design']}` at {best['centring']}: "
        f"projected width {fmt(p['width_v'])} mV under the issue's formula and {fmt(q['width_v'])} mV under the "
        f"per-contributor projection, worst signed margin {fmt(p['worst_margin_v'])} mV and {fmt(q['worst_margin_v'])} mV. "
        + ("Both projections fit the window at this one setting." if p["fits"] and q["fits"] else
           "Not every projection fits the window at this setting." if p["fits"] else
           f"The variant does not fit: {fmt(p['excess_v'])} mV over the window under the issue's formula.")
        + " Whether this is a projected fit also depends on the electrical, loading and area checks in the README; "
          "row 1c remains a measured FAIL and a qualification campaign needs its own authorization."
    )
    record = {
        "record_id": args.out, "supersedes": args.supersedes or None, "supersedes_reason": args.supersedes_reason or None,
        "kind": "projection", "author": "loom builder (issue #956)",
        "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "git": cr.git_state(),
        "experiment": {"slug": c.SLUG, "title": "Projected untrimmed 3-sigma spread of renull-divider and the low-gain variant (issue #956)",
                       "claim": "Offline projection of the DR-005 row 1c window demand at 3.30 V for renull-divider and "
                                "the low-gain variant at one realizable centring each, from the December campaign sigma, "
                                "the r5 variance shares, measured offset gains and deterministic mean proxies. Not a "
                                "qualification; row 1c stays a measured FAIL.",
                       "statistical_convention": "mean +/- 3 sigma with sigma scaled per temperature; one spread across "
                                                 "processes; independent terms; no joint process x mismatch coverage",
                       "window_v": list(RATIFIED_WINDOW), "provisional_gains_vv": PROVISIONAL,
                       "campaign_sigma_v": {str(t): s for t, s in sigma.items()},
                       "variance_share": {str(t): s for t, s in share.items()},
                       "chain_model": {"head_ohm": HEAD_OHM, "body_ohm_per_um": BODY_OHM_PER_UM,
                                       "pdk_mismatch": {"head": MM_HEAD, "body": MM_BODY, "rhead_ps": RHEAD_PS,
                                                        "rbody_sq": RBODY_SQ, "weff_fix": WEFF_FIX, "leff_fix": LEFF_FIX}}},
        "inputs": inputs, "gain": gain_rows, "gain_deviation_note": note, "chosen": best["label"],
        "variants": variants, "other_centrings": others,
        "centrings_tried": {v["label"]: {"worst_margin_primary_v": v["summary"]["primary"]["worst_margin_v"],
                                         "worst_margin_refined_v": v["summary"]["refined"]["worst_margin_v"]}
                            for v in candidates},
        "determination": determination,
        "links": {"offset_gain_record": inputs["offset_gain"]["path"], "low_gain_tc_record": inputs["low_gain_tc"]["path"],
                  "readme": "sim/row1c-spread-study/README.md"},
    }
    if args.check:
        for v in variants:
            for label in ("primary", "refined"):
                s = v["summary"][label]
                print(f"{v['design']:16s} {label:8s} width {s['width_v'] * 1e3:7.3f} mV fits={s['fits']} "
                      f"worst {s['worst_margin_v'] * 1e3:+6.3f} mV  lo {s['limiting_lower']['point']} hi {s['limiting_upper']['point']}")
        print("chosen:", best["label"], "| gain deviations:", note)
        return 0
    records_dir = HERE / "records"
    md, js = records_dir / f"{args.out}.md", records_dir / f"{args.out}.json"
    c.refuse_existing((md, js))
    c.write_new(js, json.dumps(record, indent=2, sort_keys=True, allow_nan=False) + "\n")
    c.write_new(md, render(record).rstrip("\n") + "\n" + sim_common.append_only_notice(RUNNER) + "\n")
    print(f"record  : {md.relative_to(cr.REPO_ROOT)}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except (cr.HarnessError, ValueError, KeyError) as err:
        sys.exit(f"projection: {err}")
