#!/usr/bin/env python3
"""Attribute the graph-mode record's VREF delta to interconnect nets (issue #990).

Read-only analysis of a committed graph-mode record (default
`records/20261227-192431-333be490/`); it never writes into the record. The
axis of every comparison is the netlist variant -- which nets keep their
parasitic cards -- never the corner: GDS, PDK, device cards, capacitors and
bias are identical in every variant of one table.

    attribute_nets.py groups  [--record DIR] [--json]   # pure Python: cards -> groups, leg link totals
    attribute_nets.py nominal [--record DIR] [--json] [--at-corner --process P --temperature T --supply V]
                                                       # op probes at ONE operating point (default tt/27C/3.30V),
                                                       # one sequential local `ngspice -b` per variant (a debug
                                                       # probe, not a grid)
    attribute_nets.py bench   [--record DIR] [--json] [--process tt --supply 3.30]
                                                       # ONE corner of the bench's own deck per variant
                                                       # (vref_27/min/max; sequential local, debug probe)
    attribute_nets.py sweep   --out DIR [--record DIR] [--supplies 3.30] [--variants a,b]
                                                       # the same variants on the batch fleet through the
                                                       # output-voltage-tc bench (vref_27/min/max per corner)
    attribute_nets.py replay --out DIR                     # rebuild a finished sweep's document from its reports
    attribute_nets.py render --out sweep.json             # markdown for a sweep or bench document

A variant "contracts" a set of nets: every parasitic `R` card of those nets
is removed and its endpoints merged into the net's hub node, so the devices,
capacitors and substrate tie stay. `no:<G>` contracts group G only (its
marginal effect is `full - no:<G>`); `only:<G>` contracts everything else
(its standalone effect is `only:<G> - none`). The two R2 legs' links are one
group (`R2_links`): a one-legged contraction moves the operating point by
tens of mV in its own right (+79 mV with R2A's links out, -137 mV with R2B's),
so it is not a small perturbation and neither row is a link "contribution";
a drawn change to the inter-unit links applies to both legs together.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "bin"))
import attribute_delta as ad  # noqa: E402
import sim_common  # noqa: E402
import pexlib  # noqa: E402

DEFAULT_RECORD = HERE / "records" / "20261227-192431-333be490"
# The pre-manifest sweep used the same pinned PDK as #613's post-layout control.
LEGACY_MODEL_RECORD = HERE.parent / "output-voltage-tc-post-layout/records/20261227-191637-333be490.json"
LEG_PINS = ("VB", "VBQ", "VA", "VOUT")
#: leg name -> (start pin, end pin) of the chain, as the extracted units are wired
LEGS = {"R1": ("VB", "VBQ"), "R2A": ("VOUT", "VA"), "R2B": ("VOUT", "VB")}
AMP_NETS = ("D1", "D2", "PN", "TAIL")
_INJECTOR_NETS = ("NE", "NG", "FL", "FH")
_UNIT_RE = re.compile(
    r"^(X\$\d+)\s+(\S+)\s+(\S+)\s+\S+\s+sky130_fd_pr__res_high_po\s+l=([0-9.]+)\s+w=([0-9.]+)\s*$"
)
_TERM_RE = re.compile(r"__t\d+$")


def unescape(node: str) -> str:
    return node.replace("\\", "")


def base_net(node: str) -> str:
    """`\\$10__t0` -> `$10`: the hub a terminal node hangs off."""
    return _TERM_RE.sub("", unescape(node))


def parasitic_cards(text: str) -> list[tuple[str, str, str, float]]:
    """Every interconnect `R` card: (name, a, b, ohms), continuations joined."""
    cards = []
    for ln in pexlib._join_continuations(text):
        s = ln.strip()
        if s.startswith("R") and not s.startswith("Rvsubs"):
            name, a, b, val = s.split()[:4]
            if base_net(a) != base_net(b):
                raise pexlib.PexNativeError(f"parasitic card {name} spans two nets: {a} {b}")
            cards.append((name, a, b, float(val)))
    return cards


def resistor_units(text: str) -> dict[str, tuple[str, str, float]]:
    """PDK-bound `res_high_po` cards: name -> (top net, bottom net, drawn l)."""
    units = {}
    for ln in pexlib._join_continuations(text):
        m = _UNIT_RE.match(ln.strip())
        if m:
            name, a, b, length, _w = m.groups()
            units[name] = (base_net(a), base_net(b), float(length))
    return units


def chain_nets(units: dict, start: str, end: str) -> list[str]:
    """Internal nets of the unit chain from pin `start` to pin `end`, in order."""
    by_net: dict[str, list[str]] = {}
    for name, (a, b, _l) in units.items():
        by_net.setdefault(a, []).append(name)
        by_net.setdefault(b, []).append(name)
    for first in by_net[start]:
        chain, prev, net = [first], first, units[first][0] if units[first][1] == start else units[first][1]
        seen = {first}
        while net != end:
            nxt = [u for u in by_net[net] if u not in seen]
            if len(nxt) != 1:
                break
            seen.add(nxt[0])
            chain.append(nxt[0])
            net = units[nxt[0]][0] if units[nxt[0]][1] == net else units[nxt[0]][1]
        if net == end:
            nets, node = [], start
            for name in chain:
                other = units[name][0] if units[name][1] == node else units[name][1]
                if other != end:
                    nets.append(other)
                node = other
            return nets
    raise pexlib.PexNativeError(f"no resistor chain from {start} to {end}")


def classify(text: str) -> dict[str, list[str]]:
    """Group name -> nets: the three chains' internal links, the leg pins, the
    rails, the error amp, the gate drive, and everything else (the injector)."""
    units = resistor_units(text)
    nets = {base_net(a) for _n, a, _b, _v in parasitic_cards(text)}
    groups = {f"{leg}_links": chain_nets(units, *pins) for leg, pins in LEGS.items()}
    links = {n for v in groups.values() for n in v}
    for pin in LEG_PINS:
        groups[pin] = [pin]
    for rail in ("VDD", "VSS"):
        groups[rail] = [rail] if rail in nets else []
    groups["amp"] = [n for n in AMP_NETS if n in nets]
    groups["GDRV"] = ["GDRV"] if "GDRV" in nets else []
    named = set(LEG_PINS) | set(AMP_NETS) | set(_INJECTOR_NETS) | {"GDRV", "VDD", "VSS"} | links
    groups["injector"] = sorted(nets - named, key=lambda s: (len(s), s))
    missing = set(_INJECTOR_NETS) & nets
    groups["injector"] = sorted(set(groups["injector"]) | missing, key=lambda s: (len(s), s))
    unknown = nets - named - set(groups["injector"])
    if unknown:
        raise pexlib.PexNativeError(f"nets classified nowhere: {sorted(unknown)}")
    return groups


def expand(groups: dict[str, list[str]], name: str) -> list[str]:
    """Resolve a variant's group name (`R2_links`, `legpins`, `rest`, ...) to nets."""
    aliases = {
        "R2_links": ["R2A_links", "R2B_links"],
        "links": ["R1_links", "R2A_links", "R2B_links"],
        "legpins": list(LEG_PINS),
        "rails": ["VDD", "VSS"],
        "rest": ["amp", "GDRV", "injector"],
        "all": list(groups),
    }
    out: list[str] = []
    for g in aliases.get(name, [name]):
        if g not in groups:
            raise pexlib.PexNativeError(f"unknown group {g!r} (known: {sorted(groups)})")
        out.extend(groups[g])
    return out


def contract(text: str, nets: set[str]) -> str:
    """Remove the parasitic cards of `nets` and merge every node of each of
    those nets -- its hub and all its terminals, on device and capacitor cards
    too -- into one node, so no device terminal is left open."""
    nodes: dict[str, set[str]] = {}
    out = []
    for ln in pexlib._join_continuations(text):
        toks = ln.strip().split()
        if toks and toks[0][0] == "R" and not toks[0].startswith("Rvsubs") and base_net(toks[1]) in nets:
            nodes.setdefault(base_net(toks[1]), set()).update(toks[1:3])
            continue
        if toks and toks[0][0] in "XC":
            # node tokens are whole words; a model name or `key=value` never
            # carries a `__t<n>` suffix or equals an internal net's `\$n`
            for t in toks[1:]:
                if base_net(t) in nets and (t.startswith("\\") or "__t" in t or t == base_net(t)):
                    nodes.setdefault(base_net(t), set()).add(t)
        out.append(ln)
    # the hub is the net's own node where the netlist names one (the port of
    # a reduced network, the `\$n` of a scalar); otherwise the first terminal
    rename = {n: next((h for h in ns if h == base_net(h)), sorted(ns)[0])
              for net, ns in nodes.items() if net in nets for n in ns}
    renamed = []
    for ln in out:
        s = ln.strip()
        if s and s[0] in "XC":
            toks = s.split()
            ln = " ".join([toks[0]] + [rename.get(t, t) for t in toks[1:]])
        renamed.append(ln)
    return "\n".join(renamed) + "\n"


def variants(text: str) -> dict[str, dict]:
    """Variant name -> `{"contract": nets, "scale": {net: factor}}`. `schematic`
    is handled by the caller. `scale:<G>=<f>` keeps group G's cards at f times
    their extracted resistance (a what-if for a routing change)."""
    groups = classify(text)
    everything = {n for v in groups.values() for n in v}
    names = ["legpins", "R1_links", "R2_links", "links", "rails", "rest"]
    fine = ["VB", "VBQ", "VA", "VOUT", "VSS", "VDD"]
    out = {"full": {"contract": set(), "scale": {}}, "none": {"contract": set(everything), "scale": {}}}
    for g in names + fine:
        out[f"no:{g}"] = {"contract": set(expand(groups, g)), "scale": {}}
    for g in names:
        out[f"only:{g}"] = {"contract": everything - set(expand(groups, g)), "scale": {}}
    return out


_SCALE_RE = re.compile(r"^scale:([A-Za-z0-9_]+=[0-9.]+(?:\+[A-Za-z0-9_]+=[0-9.]+)*)$")


def plan(text: str, name: str) -> dict:
    """Resolve one variant name against the record's netlist. `scale:` takes
    one or more `group=factor` terms joined by `+`."""
    m = _SCALE_RE.match(name)
    if m:
        groups = classify(text)
        scale: dict[str, float] = {}
        for term in m.group(1).split("+"):
            g, f = term.split("=")
            scale.update({n: float(f) for n in expand(groups, g)})
        return {"contract": set(), "scale": scale}
    try:
        return variants(text)[name]
    except KeyError:
        if name.startswith("no:"):  # any finer group, e.g. one R2 leg's links alone
            return {"contract": set(expand(classify(text), name[3:])), "scale": {}}
        raise pexlib.PexNativeError(f"unknown variant {name!r}") from None


def scale_cards(text: str, scale: dict[str, float]) -> str:
    """Multiply the parasitic cards of each named net by its factor."""
    out = []
    for ln in pexlib._join_continuations(text):
        s = ln.strip()
        if s.startswith("R") and not s.startswith("Rvsubs") and base_net(s.split()[1]) in scale:
            name, a, b, val = s.split()[:4]
            ln = f"{name} {a} {b} {float(val) * scale[base_net(a)]:.9g}"
        out.append(ln)
    return "\n".join(out) + "\n"


def build(text: str, variant: dict) -> str:
    """The extracted netlist with `variant` applied (contract, then scale)."""
    if variant["contract"]:
        text = contract(text, variant["contract"])
    if variant["scale"]:
        text = scale_cards(text, variant["scale"])
    return text


# --------------------------------------------------------------------------
# groups table
# --------------------------------------------------------------------------


def leg_pairs(text: str, groups: dict) -> dict:
    """Effective resistance of each leg pin's written network between the two
    terminals that carry the leg current, plus the chain link totals."""
    cards = parasitic_cards(text)
    by_net: dict[str, list[tuple]] = {}
    for name, a, b, v in cards:
        by_net.setdefault(base_net(a), []).append((a, b, v))
    units = resistor_units(text)
    term_of = {}
    for ln in pexlib._join_continuations(text):
        m = re.match(r"^(X\$\d+)\s+(\S+)\s+(\S+)\s", ln.strip())
        if m and m.group(1) in units:
            term_of[m.group(1)] = (m.group(2), m.group(3))
    out = {}
    for leg, (start, end) in LEGS.items():
        links = groups[f"{leg}_links"]
        out[f"{leg}_links"] = {
            "n_nets": len(links),
            "link_ohm_min": min(sum(c[2] for c in by_net[n]) for n in links) if links else None,
            "link_ohm_max": max(sum(c[2] for c in by_net[n]) for n in links) if links else None,
            "link_ohm_total": sum(sum(c[2] for c in by_net[n]) for n in links),
        }
    # the resistor terminals of each leg pin net carry its DC current
    res_terms = {}
    for name, (a, b, _l) in units.items():
        for net, node in zip((a, b), term_of.get(name, (None, None))):
            if net in LEG_PINS:
                res_terms.setdefault(net, []).append((name, node))
    for pin, nets in (("VB", ("R2B", "R1")), ("VBQ", ("R1",)), ("VA", ("R2A",)), ("VOUT", ("R2A", "R2B"))):
        terms = res_terms.get(pin, [])
        edges = [(a, b, v) for a, b, v in by_net.get(pin, [])]
        pairs = []
        for i in range(len(terms)):
            for j in range(i + 1, len(terms)):
                try:
                    pairs.append({"units": [terms[i][0], terms[j][0]],
                                  "ohm": round(ad.effective_resistance(edges, terms[i][1], terms[j][1]), 2)})
                except ValueError as exc:
                    pairs.append({"units": [terms[i][0], terms[j][0]], "error": str(exc)})
        out[pin] = {"n_cards": len(by_net.get(pin, [])), "resistor_terminals": [t[0] for t in terms],
                    "resistor_nodes": [t[1] for t in terms], "pairs": pairs}
        emitters = emitter_nodes(text, pin)
        if emitters and len(terms) == 1:
            # one resistor terminal feeding an emitter group: the group figure
            # is a solve with all emitters tied (equipotential), which is NOT a
            # terminal pair and so is not an entry of the pair matrix
            tied = [(TIED if a in emitters else a, TIED if b in emitters else b, v) for a, b, v in edges]
            out[pin]["emitter_group"] = {
                "nodes": emitters,
                "tied_ohm": round(ad.effective_resistance(tied, terms[0][1], TIED), 2),
                "pair_ohm": [round(ad.effective_resistance(edges, terms[0][1], e), 2) for e in emitters],
            }
    return out


TIED = "emitters_tied"


def emitter_nodes(text: str, pin: str) -> list[str]:
    """The nodes of net `pin` that are PNP emitters (third node of the card)."""
    out = []
    for ln in pexlib._join_continuations(text):
        toks = ln.split()
        if len(toks) > 4 and toks[0].startswith("X") and "pnp_05v5" in toks[4] and base_net(toks[3]) == pin:
            out.append(toks[3])
    return out


def run_groups(text: str) -> dict:
    groups = classify(text)
    cards = parasitic_cards(text)
    by_net: dict[str, float] = {}
    for _n, a, _b, v in cards:
        by_net[base_net(a)] = by_net.get(base_net(a), 0.0) + v
    table = {g: {"n_nets": len(ns), "n_cards": sum(1 for _n, a, _b, _v in cards if base_net(a) in set(ns)),
                 "cards_ohm_sum": round(sum(by_net.get(n, 0.0) for n in ns), 1), "nets": ns}
             for g, ns in groups.items()}
    return {"n_interconnect_cards": len(cards), "groups": table, "legs": leg_pairs(text, groups)}


# --------------------------------------------------------------------------
# nominal single-point probe (local, sequential)
# --------------------------------------------------------------------------


def ordered_names(ext: str, names: list[str] | None) -> list[str]:
    """`schematic` first, then the requested variants (validated up front)."""
    table = variants(ext)
    if names is None:
        return ["schematic"] + list(table)
    seen: set[str] = set()
    ordered = []
    for n in names:
        if n not in seen and n != "schematic":
            plan(ext, n)  # raises on an unknown name before anything runs
            ordered.append(n)
            seen.add(n)
    return ["schematic"] + ordered


def pinned_pdk(*, require_ngspice: bool = True):
    pin = sim_common.load_corner_run().load_pin()
    pdk = sim_common.check_pdk_and_ngspice(pin, False, require_ngspice=require_ngspice)
    if pdk.variant != pin["variant"]:
        raise pexlib.PexNativeError(f"expected PDK {pin['variant']}, found {pdk.variant}")
    return pdk


def run_nominal(record: Path, names: list[str] | None = None,
                corner: tuple[str, float, float] | None = None) -> dict:
    pdk = pinned_pdk()
    ext = (record / "extracted.spice").read_text()
    ref = pexlib.record_reference(record).read_text()
    ordered = ordered_names(ext, names)
    root = Path(tempfile.mkdtemp(prefix="attr-nets-"))
    c = corner or (ad.PROBE_CORNER[0], 27.0, ad.PROBE_CORNER[1])
    results: dict[str, dict] = {}
    for name in ordered:
        if name == "schematic":
            block, sha, contracted = pexlib.side_block("schematic", ref), None, []
        else:
            p = plan(ext, name)
            text = build(ext, p)
            block, sha, contracted = pexlib.side_block("extracted", text), pexlib.sha256_text(text), sorted(p["contract"])
        vals = ad.probe_block(block, pdk, root / name.replace(":", "_"), name, c)
        vals.update(variant_sha256=sha, contracted_nets=contracted)
        results[name] = vals
    return {"corner": dict(zip(("process", "temp_c", "supply_v"), c)), "results": results}


# --------------------------------------------------------------------------
# one corner of the bench deck, locally (the graded observables at one corner)
# --------------------------------------------------------------------------


def variant_body(ext: str, ref: str, name: str) -> list[str]:
    if name == "schematic":
        block = pexlib.side_block("schematic", ref)
    else:
        block = pexlib.side_block("extracted", build(ext, plan(ext, name)))
    return pexlib.dut_body(block)


def run_bench(record: Path, names: list[str] | None, corner: tuple[str, float]) -> dict:
    """vref_27 / vref_min / vref_max of each variant at ONE (process, supply)
    corner, from the output-voltage-tc bench's own deck (its in-deck
    temperature sweep): one sequential local `ngspice -b` per variant, the same
    path `measure_command.py` takes with `PEX_NATIVE_BACKEND=local`. The
    multi-corner matrix is `sweep`'s job."""

    cr = sim_common.load_corner_run()
    pdk = pinned_pdk()
    exp = add_temperature_samples(cr, cr.load_experiment(pexlib.EXPERIMENT_JSON.parent))
    ext = (record / "extracted.spice").read_text()
    ref = pexlib.record_reference(record).read_text()
    ordered = ordered_names(ext, names)
    root = Path(tempfile.mkdtemp(prefix="attr-bench-"))
    results: dict[str, dict] = {}
    for name in ordered:
        deck = cr.build_deck(exp, pdk, cr.Corner(corner[0], 27.0, corner[1]), variant_body(ext, ref, name) + [""])
        log, rc, timed_out = sim_common.run_ngspice(root / name.replace(":", "_"), "deck", deck, 1800)
        if timed_out or rc != 0:
            raise pexlib.PexNativeError(f"bench {name}: ngspice rc {rc}, timed_out={timed_out}\n{log[-1500:]}")
        vals = cr.parse_measurements(log)
        results[name] = {k: vals.get(k) for k in ("vref_27", "vref_min", "vref_max", "tc_ppm")}
        results[name]["vref_t"] = [vals.get(k) for k in SAMPLES]
        if results[name]["vref_27"] is None or None in results[name]["vref_t"]:
            raise pexlib.PexNativeError(f"bench {name}: no measurements parsed\n{log[-1500:]}")
    return {"corner": {"process": corner[0], "temp_c": 27.0, "supply_v": corner[1]}, "results": results}


# --------------------------------------------------------------------------
# corner sweep on the batch fleet
# --------------------------------------------------------------------------


def reserve_sweep(out: Path):
    """Claim an empty output directory before writing the first batch input."""
    out.mkdir(parents=True, exist_ok=True)
    if not any(out.iterdir()):
        try:
            return (out / "sweep-inputs.json").open("x")
        except FileExistsError:
            pass  # Another run claimed the empty directory first.
    raise pexlib.PexNativeError(f"sweep: output directory {out} is in use or nonempty; choose an empty directory")


def run_sweep(record: Path, out: Path, supplies: list[float], processes: list[str], names: list[str] | None,
              capacity_wait_s: float) -> dict:
    import batch_sim

    cr = sim_common.load_corner_run()
    pdk = pinned_pdk(require_ngspice=False)
    exp = add_temperature_samples(cr, cr.load_experiment(pexlib.EXPERIMENT_JSON.parent))
    ext = (record / "extracted.spice").read_text()
    ref = pexlib.record_reference(record).read_text()
    ordered = ordered_names(ext, names)
    # Only the variant prefix contains a colon. Keep decimal points, equals
    # signs, underscores and plus signs so each requested spelling has its own deck.
    labels = {name.replace(":", "_", 1): name for name in ordered}
    supplies = list(dict.fromkeys(supplies))
    if len({f"{v:.2f}" for v in supplies}) != len(supplies):
        raise pexlib.PexNativeError("sweep: requested supplies share a two-decimal corner ID")
    matrix = [cr.Corner(p, 27.0, v) for v in supplies for p in processes]
    spiceinit = cr.SPICEINIT_FILE.read_text()
    groups = []
    deck_hashes = {}
    with reserve_sweep(out) as manifest:
        for directory, name in labels.items():
            staged = batch_sim.build_groups(
                exp, pdk.pin, matrix, variant_body(ext, ref, name), spiceinit, out / directory,
                batch_sim.POST_LAYOUT_BATCH_TIMEOUT_S, enforce_job_ceiling=True,
                capacity_wait_s=capacity_wait_s, runner_version_check="warn", poll_interval_s=30.0,
            )
            groups.extend(staged)
            deck_hashes[name] = {f"{g.supply_v:.2f}": pexlib.sha256_file(g.netlist_path) for g in staged}
        lib_sha = pexlib.sha256_file(pdk.lib_file)
        inputs = {"version": 2, "variants": labels, "supplies": supplies,
                  "models_lib_sha256": lib_sha, "netlist_sha256": deck_hashes}
        manifest.write(json.dumps(inputs, indent=2) + "\n")
    outcomes = batch_sim.collect(groups)
    return sweep_doc([
        (labels[o.group.dir.parent.name], o.group.supply_v, o.report, o.group.request, o.group.netlist_path)
        for o in outcomes
    ], deck_hashes, lib_sha)


OBSERVABLES = ("vref_27", "vref_min", "vref_max", "tc_ppm")
#: the bench's in-deck sweep, `dc temp -40 125 11`
TEMPS = tuple(range(-40, 126, 11))
SAMPLES = tuple(f"vref_t{i}" for i in range(len(TEMPS)))


def add_temperature_samples(cr, exp):
    """Also read VREF at each of the bench's 16 sweep temperatures, so variants
    can be compared at one temperature (vref_min/max of two variants need not
    occur at the same one). Extra measurements only: circuit and sweep are the
    bench's."""
    deck = dict(exp.raw.get("deck") or {})
    deck["analyses"] = list(deck["analyses"]) + [
        f"meas dc vt{i} FIND v(vref) AT={t}" for i, t in enumerate(TEMPS)]
    exp.raw = {**exp.raw, "deck": deck}
    exp.measurements = list(exp.measurements) + [
        cr.Measurement(name=n, expr=f"vt{i}", unit="V") for i, n in enumerate(SAMPLES)]
    return exp


def check_worker_models(report: dict, pin: dict, lib_sha: str, context: str) -> None:
    """Verify the model library and executed PDK for each job contributing corners."""
    import batch_sim

    env = report["environment"]
    if not isinstance(lib_sha, str) or not re.fullmatch(r"[0-9a-f]{64}", lib_sha):
        raise pexlib.PexNativeError(f"{context}: missing or invalid expected models_lib_sha256")
    if env.get("models_lib_sha256") != lib_sha:
        raise pexlib.PexNativeError(f"{context}: client models_lib_sha256 differs from the expected {lib_sha!r}")
    remote = env.get("remote") or {}
    jobs = batch_sim.fleet_jobs(remote)
    if not jobs or any(not job.get("job_id") for job in jobs):
        raise pexlib.PexNativeError(f"{context}: missing fleet worker evidence")
    stamp = f"open_pdks {pin['open_pdks_commit']}"
    for job in jobs:
        worker = f"{context}, worker {job.get('job_id')}"
        digest = job.get("runner_models_lib_sha256")
        status = (job.get("models_lib_comparison") or {}).get("status")
        if digest != lib_sha or status != "match":
            raise pexlib.PexNativeError(
                f"{worker}: runner_models_lib_sha256 {digest!r}, comparison {status!r}, expected {lib_sha}")
        worker_env = job.get("worker_environment") or {}
        pdk = worker_env.get("pdk") or {}
        if (pdk.get("variant") != pin["variant"] or pdk.get("stamp_scope") != "executed"
                or stamp not in (pdk.get("stamp_text") or "").splitlines()
                or (worker_env.get("pdk_stamp_comparison") or {}).get("status") == "mismatch"):
            raise pexlib.PexNativeError(f"{worker}: expected executed {pin['variant']} at {stamp}")
    if isinstance(remote.get("fleet"), list) or remote.get("corner_ids") is not None:
        covered = sorted(cid for job in jobs for cid in job.get("corner_ids") or [])
        if covered != sorted(c["corner_id"] for c in report["corners"]):
            raise pexlib.PexNativeError(f"{context}: fleet worker evidence does not cover the reported corners")


def sweep_doc(rows: list[tuple[str, float, dict, dict, Path]], deck_hashes: dict[str, dict[str, str]],
              lib_sha: str | None = None) -> dict:
    """Fold (variant, supply, klt report, request, deck) rows into the sweep document."""
    import batch_sim

    pin = sim_common.load_corner_run().load_pin()
    if lib_sha is None:
        lib_sha = json.loads(LEGACY_MODEL_RECORD.read_text())["execution"]["local_pinned_lib_sha256"]
    corners: dict[str, dict[str, dict]] = {}
    for name, supply, report, request, deck in rows:
        context = f"sweep {name} {supply:.2f} V"
        digest = (report.get("environment") or {}).get("netlist_sha256")
        expected_sha = deck_hashes.get(name, {}).get(f"{supply:.2f}")
        saved_sha = pexlib.sha256_file(deck) if deck.is_file() else None
        if not expected_sha or saved_sha != expected_sha or digest != expected_sha:
            raise pexlib.PexNativeError(
                f"{context}: expected netlist_sha256 {expected_sha!r}, saved deck {saved_sha!r}, report {digest!r}")
        check_worker_models(report, pin, lib_sha, context)
        expected = sorted((p, t) for p in request["corners"]["process"] for t in request["corners"]["temperature_c"])
        got = sorted((kc["process"], kc["temperature_c"]) for kc in report["corners"])
        if got != expected:
            raise pexlib.PexNativeError(f"sweep {name} {supply:.2f} V: corners {got}, requested {expected}")
        requested = request.get("analysis_steps", [request])
        sampled = any(m["name"] == SAMPLES[0] for step in requested for m in step.get("measurements", []))
        required = OBSERVABLES + ("n_temp_points",) + (SAMPLES if sampled else ())
        for kc in report["corners"]:
            values = batch_sim.corner_values(kc, request)
            cid = sim_common.corner_id(kc["process"], 27.0, supply)
            # "fail" is a completed simulation outside its limits and counts
            missing = [k for k in required if values.get(k) is None]
            if (kc.get("status") not in ("pass", "fail") or missing
                    or any(step.get("status") != "ok" for step in kc.get("steps") or [])
                    or values["n_temp_points"] != len(TEMPS)):
                raise pexlib.PexNativeError(
                    f"sweep {name} {cid}: incomplete (status {kc.get('status')!r}, missing {missing}, "
                    f"n_temp_points {values.get('n_temp_points')})")
            row = {
                "job_ids": batch_sim.fleet_job_ids((report.get("environment") or {}).get("remote")),
                **{k: values[k] for k in OBSERVABLES},
            }
            if sampled:
                row["vref_t"] = [values[k] for k in SAMPLES]
            corners.setdefault(name, {})[cid] = row
    require_same_corners(corners)
    return {"corners": corners}


def require_same_corners(corners: dict[str, dict]) -> None:
    """Every variant covers the corners the schematic does, each with all three
    voltages: a range over a partial set must never read as the full one."""
    reference = set(corners.get("schematic", {}))
    if not reference:
        raise pexlib.PexNativeError("sweep: no schematic corners")
    for name, by in corners.items():
        if set(by) != reference:
            raise pexlib.PexNativeError(
                f"sweep {name}: corners differ from the schematic's "
                f"(missing {sorted(reference - set(by))}, extra {sorted(set(by) - reference)})")
        for cid, row in by.items():
            if any(row.get(k) is None for k in ("vref_27", "vref_min", "vref_max")):
                raise pexlib.PexNativeError(f"sweep {name} {cid}: missing a measurement")


def legacy_deck_hashes(record: Path, groups: list[tuple[str, float, Path]]) -> dict[str, dict[str, str]]:
    """Older runs have no deck pins. Rebuild the expected circuits from the source record."""
    import batch_sim

    cr = sim_common.load_corner_run()
    exp = cr.load_experiment(pexlib.EXPERIMENT_JSON.parent)
    ext = (record / "extracted.spice").read_text()
    ref = pexlib.record_reference(record).read_text()
    supplies_by_name: dict[str, list[float]] = {}
    for name, supply, _ in groups:
        supplies_by_name.setdefault(name, []).append(supply)
    hashes = {}
    for name, supplies in supplies_by_name.items():
        body = variant_body(ext, ref, name)
        hashes[name] = {}
        for supply in supplies:
            # Only supply enters netlist.cir. KLT applies process and temperature in the worker deck.
            deck = batch_sim.netlist_text(exp, cr.Corner("tt", 27, supply), body)
            hashes[name][f"{supply:.2f}"] = pexlib.sha256_text(deck)
    return hashes


def replay(out: Path, record: Path = DEFAULT_RECORD) -> dict:
    """Rebuild a finished sweep's document from the reports and requests a
    `sweep --out DIR` left behind, without resubmitting anything."""
    directories = {p.name: p for p in sorted(out.iterdir()) if p.is_dir()}
    manifest = out / "sweep-inputs.json"
    lib_sha = None
    deck_hashes = None
    if manifest.is_file():
        try:
            inputs = json.loads(manifest.read_text())
        except json.JSONDecodeError as err:
            raise pexlib.PexNativeError(f"replay: incomplete or invalid {manifest}") from err
        lib_sha = inputs.get("models_lib_sha256") or ""
        version = inputs.get("version", 1)
        if version == 2:
            deck_hashes = inputs.get("netlist_sha256")
            if not isinstance(deck_hashes, dict) or not all(isinstance(v, dict) for v in deck_hashes.values()):
                raise pexlib.PexNativeError("replay: expected a netlist_sha256 map in sweep-inputs.json")
        elif version != 1:
            raise pexlib.PexNativeError(f"replay: unsupported sweep manifest version {version!r}")
        groups = []
        for directory, name in inputs["variants"].items():
            if directory not in directories or name.replace(":", "_", 1) != directory:
                raise pexlib.PexNativeError(f"replay: missing or mislabeled variant directory {directory!r}")
            for supply in inputs["supplies"]:
                groups.append((name, supply, directories[directory] / f"v{supply:.2f}"))
    else:
        if any(directory.startswith("scale_") for directory in directories):
            raise pexlib.PexNativeError("replay: scaled variants need sweep-inputs.json to verify their names")
        try:
            groups = [(_variant_name(directory), float(group.name.removeprefix("v")), group)
                      for directory, variant in directories.items()
                      for group in sorted(variant.iterdir()) if group.is_dir()]
        except ValueError as err:
            raise pexlib.PexNativeError(f"replay: invalid supply directory under {out}: {err}") from err
    rows = []
    for name, supply, group in groups:
        report, request = group / "klt-report.json", group / "request.json"
        if not (report.is_file() and request.is_file()):
            raise pexlib.PexNativeError(f"replay: {group} has no klt-report.json + request.json")
        rows.append((name, supply, json.loads(report.read_text()), json.loads(request.read_text()),
                     group / "netlist.cir"))
    if not rows:
        raise pexlib.PexNativeError(f"replay: no variant directories under {out}")
    if deck_hashes is None:
        deck_hashes = legacy_deck_hashes(record, groups)
    return sweep_doc(rows, deck_hashes, lib_sha)


# --------------------------------------------------------------------------
# markdown
# --------------------------------------------------------------------------


def md_nominal(res: dict) -> str:
    s = res["results"]["schematic"]["VREF"]
    full = res["results"].get("full", {}).get("VREF")  # absent from a --variants subset
    rows = ["| variant | nets contracted | VREF (V) | vs schematic (mV) | vs full (mV) |", "|---|---|---:|---:|---:|"]
    for name, v in res["results"].items():
        if name == "schematic":
            n = "all (reference netlist)"
        elif name.startswith("scale:"):
            n = "none (cards rescaled)"
        else:
            n = f"{len(v['contracted_nets'])} nets"
        vs_full = "—" if full is None else f"{1e3 * (v['VREF'] - full):+.3f}"
        rows.append(f"| `{name}` | {n} | {v['VREF']:.6f} | {1e3 * (v['VREF'] - s):+.3f} | {vs_full} |")
    return "\n".join(rows)


def _variant_name(key: str) -> str:
    """Directory label -> variant name (`no_legpins` -> `no:legpins`)."""
    for prefix in ("no:", "only:", "scale:"):
        if key.startswith(prefix):
            return key
    for prefix in ("no_", "only_"):
        if key.startswith(prefix):
            return prefix[:-1] + ":" + key[len(prefix):]
    return key


def md_sweep(res: dict) -> str:
    """Per variant, the signed vref_27 / vref_min / vref_max shift against the
    schematic variant at the same corner (range over the swept corners);
    each process and supply against the schematic and the full extraction;
    full and schematic against the row 1b window and the item 7 delta limits;
    and, where the sweep carries temperature samples, same-temperature
    marginals."""
    corners = {_variant_name(k): v for k, v in res["corners"].items()}
    require_same_corners(corners)
    schem = corners["schematic"]
    full = corners.get("full")
    observables = OBSERVABLES[:3]
    mv = lambda xs: " / ".join(f"{1e3 * x:+.3f}" for x in xs)  # noqa: E731
    rows = ["| variant | vref_27 Δ (mV) | vref_min Δ (mV) | vref_max Δ (mV) |", "|---|---:|---:|---:|"]
    for name, by in corners.items():
        if name == "schematic":
            continue
        cells = []
        for obs in observables:
            d = [1e3 * (by[c][obs] - schem[c][obs]) for c in by]
            cells.append(f"{min(d):+.3f} … {max(d):+.3f}")
        rows.append(f"| `{name}` | " + " | ".join(cells) + " |")
    for cid in sorted(schem):
        process, _, supply = cid.rsplit("_", 2)
        supply = supply.removesuffix("v")
        rows += ["", f"| variant | {process} / {supply} V vref_27 | vref_min | vref_max | Δ vs schematic "
                     "(27/min/max, mV) | Δ vs full (mV) |", "|---|---:|---:|---:|---:|---:|"]
        for name, by in corners.items():
            v = [by[cid][o] for o in observables]
            vs_full = mv(x - full[cid][o] for x, o in zip(v, observables)) if full else "—"
            rows.append(f"| `{name}` | " + " | ".join(f"{x:.6f}" for x in v)
                        + f" | {mv(x - schem[cid][o] for x, o in zip(v, observables))} | {vs_full} |")
        if full and "vref_t" in full[cid]:
            rows += ["", md_same_temperature(corners, cid)]
    if full:
        rows += ["", md_limits(schem, full)]
    return "\n".join(rows)


def md_limits(schem: dict, full: dict) -> str:
    """Row 1b (absolute window, `output-voltage-tc` manifest) and item 7 (delta
    limits, `delta-limits.json`) for the full extraction, corner by corner."""
    manifest = json.loads(pexlib.EXPERIMENT_JSON.read_text())["measurements"]
    window = {m["name"]: (m["min"], m["max"]) for m in manifest if m["name"].startswith("vref_")}
    limits = {"vref_27": 0.005, "vref_min": 0.010, "vref_max": 0.010}
    rows = ["| corner | observable | schematic (V) | full (V) | row 1b window | Δ (mV) | item 7 limit (mV) |",
            "|---|---|---:|---:|---|---:|---|"]
    for cid in sorted(full):
        for obs, limit in limits.items():
            lo, hi = window[obs]
            v, delta = full[cid][obs], full[cid][obs] - schem[cid][obs]
            rows.append(f"| {cid} | {obs} | {schem[cid][obs]:.6f} | {v:.6f} | "
                        f"{lo}–{hi} {'PASS' if lo <= v <= hi else 'FAIL'} | {1e3 * delta:+.3f} | "
                        f"{1e3 * limit:g} {'PASS' if abs(delta) <= limit else 'FAIL'} |")
    return "\n".join(rows)


def md_same_temperature(corners: dict, cid: str) -> str:
    """Differences taken at ONE temperature (`full − no:<G>`, `full −
    schematic`), at full's extrema, both sweep ends and near 27 degC, plus
    where each variant's own minimum and maximum fall."""
    for name, by in corners.items():
        samples = by[cid].get("vref_t") or []
        if len(samples) != len(TEMPS) or None in samples:
            raise pexlib.PexNativeError(f"sweep {name} {cid}: incomplete temperature samples")
    full = corners["full"][cid]["vref_t"]
    extrema = {full.index(min(full)), full.index(max(full))}
    picks = sorted(extrema | {TEMPS.index(t) for t in (-40, 26, 125)})
    rows = [f"| {cid}, same temperature (mV) | " + " | ".join(f"{TEMPS[i]} °C" for i in picks)
            + " | range over 16 points | own min at | own max at |",
            "|---|" + "---:|" * (len(picks) + 3)]
    for name, by in corners.items():
        v = by[cid]["vref_t"]
        if name == "full":
            label, d = "full − schematic", [a - b for a, b in zip(v, corners["schematic"][cid]["vref_t"])]
        elif name.startswith("no:"):
            label, d = f"full − `{name}`", [a - b for a, b in zip(full, v)]
        else:
            label, d = f"`{name}`", None
        cells = ([f"{1e3 * d[i]:+.3f}" for i in picks] + [f"{1e3 * min(d):+.3f} … {1e3 * max(d):+.3f}"]
                 if d else ["—"] * (len(picks) + 1))
        rows.append(f"| {label} | " + " | ".join(cells)
                    + f" | {TEMPS[v.index(min(v))]} °C | {TEMPS[v.index(max(v))]} °C |")
    return "\n".join(rows)


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=("groups", "nominal", "bench", "sweep", "replay", "render"))
    ap.add_argument("--record", type=Path, default=DEFAULT_RECORD)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--variants", help="comma-separated subset of variant names")
    ap.add_argument("--out", type=Path, help="sweep: new or empty directory for the batch requests and reports")
    ap.add_argument("--supplies", default="3.30", help="sweep: comma-separated supply voltages")
    ap.add_argument("--processes", default=",".join(pexlib.PROCESSES), help="sweep: comma-separated processes")
    ap.add_argument("--at-corner", action="store_true",
                    help="nominal: probe one other operating point instead of tt/27C/3.30V (still one op per variant)")
    ap.add_argument("--process", default="tt")
    ap.add_argument("--temperature", type=float, default=27.0)
    ap.add_argument("--supply", type=float, default=3.30)
    args = ap.parse_args(argv)
    names = args.variants.split(",") if args.variants else None
    if args.cmd == "groups":
        result = run_groups((args.record / "extracted.spice").read_text())
        if args.json:
            print(json.dumps(result, indent=2, sort_keys=True))
            return 0
        print("| group | nets | cards | card sum (ohm) |")
        print("|---|---:|---:|---:|")
        for g, t in result["groups"].items():
            print(f"| `{g}` | {t['n_nets']} | {t['n_cards']} | {t['cards_ohm_sum']:.1f} |")
        print(f"\n{result['n_interconnect_cards']} interconnect cards.\n")
        print(json.dumps(result["legs"], indent=1, sort_keys=True))
        return 0
    if args.cmd == "nominal":
        result = run_nominal(args.record, names,
                             (args.process, args.temperature, args.supply) if args.at_corner else None)
        if args.json:
            print(json.dumps(result, indent=2, sort_keys=True))
        else:
            print(md_nominal(result))
        return 0
    if args.cmd == "replay":
        if not args.out:
            ap.error("replay needs --out DIR (a finished sweep's directory)")
        print(json.dumps(replay(args.out, args.record), indent=2, sort_keys=True))
        return 0
    if args.cmd == "render":
        if not args.out:
            ap.error("render needs --out sweep.json")
        print(render(json.loads(args.out.read_text())))
        return 0
    if args.cmd == "bench":
        result = run_bench(args.record, names, (args.process, args.supply))
        if args.json:
            print(json.dumps(result, indent=2, sort_keys=True))
        else:
            print(render(result))
        return 0
    if not args.out:
        ap.error("sweep needs --out DIR")
    wait = float(os.environ.get("PEX_NATIVE_CAPACITY_WAIT_S", "600"))
    result = run_sweep(args.record, args.out, [float(x) for x in args.supplies.split(",")],
                       args.processes.split(","), names, wait)
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


def render(doc: dict) -> str:
    """Markdown for a finished `sweep` document (`sweep.json`) or a one-corner
    `bench` document (`bench-*.json`)."""
    if "results" in doc:
        c = doc["corner"]
        cid = sim_common.corner_id(c["process"], c["temp_c"], c["supply_v"])
        doc = {"corners": {k: {cid: v} for k, v in doc["results"].items()}}
    return md_sweep(doc)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
