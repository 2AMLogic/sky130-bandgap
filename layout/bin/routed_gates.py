#!/usr/bin/env python3
"""layout/bin/routed_gates.py -- issue #799: the routed flow's verification
gates, split out of `gen_bandgap_routed.py` -- the same shape of move #221
made for that file's bus/routing logic (`bus_routing.py`) and #227 for its
Step 10 record renderer (`routed_record.py`). Issue #860 moved the physical
5 V thick-oxide GDS legality overlay, HV source-deck DRC runner and
merged-n-well supply/tie ERC runner out into the sibling `hv_legality.py`
and shared `run_venv_script()` in `layout_common.py`.

What lives here is everything that *judges* the composed layout rather than
*draws* it:

* the flow's own honesty gates -- `assert_no_merged_pin_names()` /
  `merged_pin_names_from_extract()` (label collisions),
  `split_routed_nets()` (a node the router calls routed whose met1 is in
  two pieces) and `run_met2_drc()` (the escape plane against sky130's
  source rules);
* the PDK-bound SPICE netlist checks -- `run_pdk_bound_extract()`,
  `expected_mos_fingers()`, `check_amp_terminal_census()` (issue #669), and
  the four-name `mos_flavour` re-export;
* `flow_gate()`, the named-condition composition that is the flow's exit
  status, and `sha256_of()`, the bare-hex hashing delegate.

`gen_bandgap_routed.main()` calls the gates and `flow_gate()` from here,
and nothing here calls back into it. See `layout/tests/test_import_graph.py`
for the routed flow's full layer diagram and executable import-graph checks.

`routed_gates`, `hv_legality`, `routed_record`, `bandgap_blocks` and the
routing chain are siblings above `layout_common`: this module never imports
`hv_legality`, `gen_bandgap_routed`, `routed_record`, `bandgap_blocks` or
any routing module. Its own dependencies are `layout_common`
(`run_klt_json`, `run_venv_script`) and the repo-owned
`scripts/ci/mos_flavour.py` and `scripts/ci/content_hash.py` (never
`met1_bus` or `erc_supply_record`). It re-exports `mos_flavour`'s four
shared names (`HVI_MOS_MODELS`, `X_CARD_MODEL_FIELD`, `check_mos_flavour`,
`raw_mos_card_counts`) for the generator's `main()` and the tests -- the
re-export `gen_bandgap_routed.py` carried since issue #727.

Standard library only, like every other script under `layout/bin/`:
`met2_drc.py`'s `klayout.db` need is shelled out to the layout venv's
interpreter through `layout_common.run_venv_script()` (issues #804, #860).
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "ci"))
from content_hash import sha256_file  # noqa: E402  -- repo-owned helper
from layout_common import (  # noqa: E402
    run_klt_json,
    run_venv_script,
)
from mos_flavour import (  # noqa: E402  -- repo-owned helper, shared with sim/ (issue #727)
    HVI_MOS_MODELS,  # noqa: F401  -- re-exported, see the module docstring
    X_CARD_MODEL_FIELD,
    check_mos_flavour,  # noqa: F401  -- re-exported, see the module docstring
    raw_mos_card_counts,  # noqa: F401  -- re-exported, see the module docstring
)


def assert_no_merged_pin_names(netlist_path: Path) -> list[str]:
    """Fail the flow on any extracted net whose name is two pin names joined
    by `|` -- KLayout's notation for "two labels, one net".

    Returns the offending names (empty is the only acceptable result). A
    merged name always means the layout asserted an equality between two
    schematic nodes that the schematic does not contain, which is a worse
    error than an open node and is invisible to both DRC and the drawn-short
    check (the shapes involved are legal and well separated -- it is the
    *labels* that collide).
    """
    merged = sorted(
        {
            token
            for token in re.findall(r"[A-Za-z_$][\w$|\\]*", netlist_path.read_text())
            if "|" in token
        }
    )
    return merged


def merged_pin_names_from_extract(extract: dict[str, Any]) -> list[str]:
    """The label-collision gate as seen through a record's committed
    `extract.json`, for store-backed records whose netlist bytes git does
    not keep (issue #440 ruling).

    `klt extract` leaves two independent traces of "two labels, one net":
    the `merged_net_labels` list (current schema only; never observed
    populated in the tree), and the merged name in `nets[].name`. The two
    writers disagree on notation: the netlist carries `A|B` (what
    :func:`assert_no_merged_pin_names` scans for) but `extract.json` carries
    `A,B` -- measured on every collided record in the tree (e.g.
    `20260804-012421-1a97bf5`: `TAIL,VOUT`) and on none of the clean ones.
    Both separators are flagged so neither writer's convention is assumed.

    Returns the offending names (empty is the only acceptable result).
    Raises ValueError when the dict carries no usable signal -- neither a
    `merged_net_labels` list nor at least one labelled (non-`$N`) entry in
    `nets[]`: an extract that cannot say anything about label collisions
    must fail the gate, not silently pass it.
    """
    merged_labels = extract.get("merged_net_labels")
    nets = extract.get("nets")
    net_names = [
        str(net.get("name", ""))
        for net in (nets if isinstance(nets, list) else [])
        if isinstance(net, dict)
    ]
    has_labelled_net = any(
        name and not name.startswith("$") for name in net_names
    )
    if not isinstance(merged_labels, list) and not has_labelled_net:
        raise ValueError(
            "extract.json carries neither a merged_net_labels list nor any "
            "labelled nets[] entry -- no label-collision signal to assert on "
            f"(keys: {sorted(extract)})"
        )
    names: set[str] = set()
    if isinstance(merged_labels, list):
        names.update(str(label) for label in merged_labels if str(label).strip())
    names.update(name for name in net_names if "|" in name or "," in name)
    return sorted(names)


def split_routed_nets(
    routes: list[dict[str, Any]], components: dict[str, int]
) -> dict[str, int]:
    """Every node the router reports as fully `routed` whose drawn met1 is
    nonetheless in more than one piece, as `{net: piece count}`.

    `Met1Bus.components()` counts the connected components of each node's own
    met1. One is the only honest answer for a node this router claims it
    joined end to end -- two means the flow drew a node it *believes* is one
    conductor as two islands that never touch, which is the exact inverse of
    the drawn-short failure and is invisible to every downstream check: DRC
    sees two legal wires, `klt extract` sees two anonymous nets with nothing
    in `warnings[]`, and the coverage table -- which scores the router's own
    hop bookkeeping, not the geometry -- still reports the node as drawn.

    Restricted to `routed` nodes on purpose. A node that came up a hop short
    is *supposed* to be in more than one piece; gating on it would only
    re-report what the coverage table already says, and would make this check
    fire on every partial run instead of on the bug it exists to catch.
    """
    return {
        route["net"]: components[route["net"]]
        for route in routes
        if route.get("routed") and components.get(route["net"], 1) != 1
    }


def run_met2_drc(
    klt: str, gds_path: Path, top: str, out_dir: Path
) -> dict[str, Any]:
    """Run `layout/bin/met2_drc.py` on the composed GDS and persist its report.

    Exit 3 is a recorded result, not a crash: the script exits 0 clean and 3
    with violations, and writes `met2-drc.json` either way.
    """
    return run_venv_script(
        klt,
        "met2_drc.py",
        str(gds_path),
        "--top",
        top,
        out_path=out_dir / "met2-drc.json",
        allow_exit=(0, 3),
    )


def flow_gate(
    *,
    drc_clean: bool,
    within_budget: bool,
    full_scale_ladder: bool,
    r2_leg_matches: bool,
    all_classes: bool,
    pin_count: int,
    met1_conflicts: list[Any],
    merged_pin_names: list[str],
    split_routed: dict[str, int],
    met2_drc_clean: bool = True,
    mos_flavour_clean: bool = True,
    hv_drc_clean: bool = True,
    erc_supply_clean: bool = True,
    amp_terminals_named: bool = True,
) -> dict[str, bool]:
    """The flow's pass/fail gate, as a named condition per row.

    Kept a pure function of already-measured values (rather than an inline
    boolean at the end of :func:`main`) for two reasons: the composition is
    then unit-testable without a `klt` install or a PDK -- see
    `layout/tests/test_routed_flow_gates.py` -- and a failing run can name
    *which* condition failed instead of only reporting exit 1.

    What is deliberately NOT in here: `klt lvs`-clean and schematic-net
    coverage. Schematic-net coverage is recorded as a measured number in
    record.md's own scoreboard instead of gated, for the same
    hides-the-evidence reason given below. `klt lvs`-clean was historically
    blocked by upstream `klt` gaps as well
    (layout/generator-notes.md#mos-gate-note,
    layout/generator-notes.md#res-flavor-note), but no longer is: since
    `MCC` was drawn as the `amp_cc` block
    (layout/generator-notes.md#mcc-mim-infeasible-note) every gap this
    flow ever named as blocking has been closed upstream. What keeps
    `lvs_clean` out of this gate is only that gating on it alongside
    `within_budget` would make a budget-only regression harder to tell
    apart from an LVS regression at a glance. The recorded verdict moves
    from increment to increment, so it is the generated record.md's to
    state, never this docstring's. The Area budget
    is DR-007's ratified one (`spec/decision-records/DR-007-mcc-area-budget.md`),
    applied by `routed_record.render_record`. Wiring `lvs_clean` in is left
    as a follow-up.

    The four that ARE gated and are not about the tool's own verdicts --
    `no_drawn_shorts`, `no_merged_pin_names`, `no_split_routed_nets` and
    `met2_drc_clean` -- are this flow's own honesty checks. The first two
    catch a way the layout could claim connectivity the schematic does not
    contain (through metal, and through a pin label respectively); the third
    catches the inverse, a node this flow's own bookkeeping calls routed
    while the drawn metal is still in two pieces (see
    :func:`split_routed_nets`); the fourth re-checks the met2 escape plane
    against sky130's own source DRC rules, independently of the curated deck
    `drc_clean` above reports on -- which at this flow's pinned
    `klayout-tools==0.8.0` has rules for the plane's quantities, `met2.area.1`
    (`m2.6`) included (layout/generator-notes.md#met2-escape-note), but
    is laxer on enclosure than this check's 0.085 um on every edge, and
    passes an orphan via1 cut clean, which this check catches. None of the
    first three is visible to `klt drc` at all.

    `r2_leg_length_matches` is the fifth of that kind, and the newest (issue
    #91). `full_scale_ladder` above only checks that the ladder is drawn at
    its real unit *count*; it says nothing about the resulting *length*,
    which is what design/bandgap_core.sch actually specifies and what sets
    K = R2/R1. The 286-um-vs-270-um defect issue #91 fixed passed
    `full_scale_ladder` for nineteen increments, and `r2_leg_length()`'s
    verdict reached only record.md's table -- reported, never gated. It is
    gated here so the same class of regression fails the flow.
    """
    return {
        "drc_clean": drc_clean,
        "met2_drc_clean": met2_drc_clean,
        "within_budget": within_budget,
        "full_scale_ladder": full_scale_ladder,
        "r2_leg_length_matches": r2_leg_matches,
        "device_classes_present": all_classes,
        "pins_promoted": pin_count > 0,
        "no_drawn_shorts": not met1_conflicts,
        "no_merged_pin_names": not merged_pin_names,
        "no_split_routed_nets": not split_routed,
        # Issue #620: the schematic's MOS cards are all 5 V thick-oxide
        # devices, so the layout must bind every finger to the matching
        # `*_g5v0d10v5` wrapper in a PDK-bound extraction -- one thin-oxide
        # card among 73 correct ones fails this row (see check_mos_flavour).
        "mos_flavour_bound": mos_flavour_clean,
        # The HV rule group of the pinned PDK's own source deck (FEOL on),
        # run with a failing enclosure control: zero applicable HV
        # violations on the composed GDS (see hv_legality.run_hv_drc).
        "hv_drc_clean": hv_drc_clean,
        # Supply/n-well-tie ERC on this exact GDS, gated exactly like
        # run-erc-supply-flow.sh gates it, negative control included (see
        # hv_legality.run_supply_erc).
        "erc_supply_clean": erc_supply_clean,
        # Issue #669: every amp_pmirr / amp_cc PFET card's terminals sit on
        # the labelled net the schematic states, none on an unnamed island
        # (see check_amp_terminal_census).
        "amp_terminals_named": amp_terminals_named,
    }


# ---------------------------------------------------------------------------
# Thick-oxide flavour gate (issue #620): the raw, pre-translation output of
# a PDK-bound extraction must bind every schematic MOS finger to the 5 V
# wrapper card of its polarity.
# ---------------------------------------------------------------------------
#: `M<name> d g s b <model> [param=val ...]` -- the model field of a
#: reference M card, 0-based index 5.
M_CARD_MODEL_FIELD = 5


def expected_mos_fingers(reference_text: str) -> dict[str, int]:
    """Sum the parallel multiplier `m` of every MOS card, per polarity.

    The reference netlist is the schematic-side truth: each `M` card states
    one device's polarity (its model name) and its finger count (`m=`,
    default 1). Summing per polarity gives exactly the number of unit
    devices the layout must draw -- for this reference, 19 NFET and 54 PFET
    fingers (16 of the PFET fingers are MMCC, the compensation cap). A
    layout that binds a different number of raw wrapper cards is a layout
    that changed multiplicity, whatever its schematic transcription says.
    """
    counts = {"nfet": 0, "pfet": 0}
    for line in reference_text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("*") or stripped[0] not in "Mm":
            continue
        tokens = stripped.split()
        if len(tokens) <= M_CARD_MODEL_FIELD:
            continue
        model = tokens[M_CARD_MODEL_FIELD]
        if model not in counts:
            continue
        m = 1
        for token in tokens[M_CARD_MODEL_FIELD + 1 :]:
            key, _, value = token.partition("=")
            if key.lower() == "m" and value:
                try:
                    m = int(float(value))
                except ValueError:
                    m = 1
        counts[model] += m
    return counts


#: Expected terminal census of the error amplifier's two PMOS groups whose
#: fingers a split VDD trunk strands (issue #669). Keyed by the PDK-bound
#: card's (L, W) in um; each entry is `(diffusion pair, gate, bulk, cards)`
#: per distinct terminal signature, the diffusion pair unordered. Transcribed
#: from `layout/bandgap-core/reference.spice` (MCC m=16; MP3/MP4 m=8 each).
AMP_PFET_CENSUS: dict[tuple[float, float], list[tuple[tuple[str, str], str, str, int]]] = {
    (20.0, 30.0): [(("VDD", "VDD"), "GDRV", "VDD", 16)],
    (20.0, 6.0): [
        (("PN", "VDD"), "PN", "VDD", 8),
        (("GDRV", "VDD"), "PN", "VDD", 8),
    ],
}


def check_amp_terminal_census(netlist_text: str) -> dict[str, Any]:
    """Score every amp_cc / amp_pmirr PFET card's terminals against the
    schematic's named nets in the raw PDK-bound extraction.

    A card whose gate, bulk or diffusion sits on an unnamed island (`$12`,
    `\\$179`), or on the wrong named net, is reported in `bad_cards`; a
    signature whose card count differs from the schematic's is reported in
    `count_mismatches`. Passes only when both are empty -- a missing card
    fails the count, a mis-wired one fails the signature.
    """
    observed: dict[tuple[float, float], dict[tuple[Any, ...], int]] = {}
    for line in netlist_text.replace("\n+", " ").splitlines():
        tokens = line.strip().split()
        if (
            len(tokens) <= X_CARD_MODEL_FIELD
            or tokens[0][0] not in "Xx"
            or "pfet" not in tokens[X_CARD_MODEL_FIELD]
        ):
            continue
        params = {
            k.upper(): v
            for k, _, v in (t.partition("=") for t in tokens[X_CARD_MODEL_FIELD + 1 :])
        }
        try:
            key = (float(params["L"]), float(params["W"]))
        except (KeyError, ValueError):
            continue
        if key not in AMP_PFET_CENSUS:
            continue
        sig = (tuple(sorted((tokens[1], tokens[3]))), tokens[2], tokens[4])
        observed.setdefault(key, {})
        observed[key][sig] = observed[key].get(sig, 0) + 1
    bad_cards: list[dict[str, Any]] = []
    count_mismatches: list[dict[str, Any]] = []
    for key, expected in AMP_PFET_CENSUS.items():
        allowed = {(tuple(sorted(d)), g, b): n for d, g, b, n in expected}
        seen = observed.get(key, {})
        for sig, n in seen.items():
            if sig not in allowed:
                bad_cards.append(
                    {"L": key[0], "W": key[1], "diffusion": list(sig[0]),
                     "gate": sig[1], "bulk": sig[2], "cards": n}
                )
        for sig, n in allowed.items():
            if seen.get(sig, 0) != n:
                count_mismatches.append(
                    {"L": key[0], "W": key[1], "diffusion": list(sig[0]),
                     "gate": sig[1], "bulk": sig[2],
                     "expected": n, "observed": seen.get(sig, 0)}
                )
    return {
        "clean": not bad_cards and not count_mismatches,
        "bad_cards": bad_cards,
        "count_mismatches": count_mismatches,
    }


def run_pdk_bound_extract(
    klt: str, gds_path: str, top: str, out_dir: Path, cell: str
) -> tuple[str, dict[str, Any]]:
    """Run the PDK-bound extraction whose raw netlist the flavour gate reads.

    A separate run from the curated-deck extraction the flow's LVS uses:
    `--pdk` is what makes `klt extract` bind devices to the PDK's own
    wrapper cards (the curated run's generic `nfet`/`pfet` M cards carry no
    flavour and never could). The generic extract stays the LVS input;
    nothing about it changes.
    """
    netlist_path = out_dir / f"{cell}.pdk.spice"
    extract = run_klt_json(
        klt,
        "extract",
        gds_path,
        "--deck",
        "sky130",
        "--pdk",
        "sky130A",
        "--top",
        top,
        "-o",
        str(netlist_path),
    )
    (out_dir / "extract.pdk.json").write_text(
        json.dumps(extract, indent=2) + "\n"
    )
    return netlist_path.read_text(), extract


def sha256_of(path: str | Path) -> str:
    """Bare sha256 of a file, via the repo's one implementation.

    `scripts/ci/content_hash.py` owns every SHA-256 call site (issue #538
    consolidated ten drifting copies into it), so this delegates rather
    than re-implementing -- the digest convention (bare hex here, the
    `sha256:`-tagged form where a contract needs it) stays visible in the
    helper's name at the call site.
    """
    return sha256_file(str(path))

