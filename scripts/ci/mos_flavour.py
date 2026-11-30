#!/usr/bin/env python3
"""One PDK-bound MOS-flavour census and scorer, for both ends of the
layout-to-post-layout handoff (issue #727).

The 5 V thick-oxide flavour gate exists because the curated deck's extraction
binds both oxide flavours to the same generic `nfet`/`pfet` class, so LVS
passes either way. Only a PDK-bound `klt extract --pdk sky130A` writes down
the wrapper each device actually bound, as a raw subckt-wrapper `X` card
(`X$1 d g s b sky130_fd_pr__nfet_g5v0d10v5 L=... W=...`). Two gates read
that raw binding, on opposite sides of the handoff:

* `layout/bin/gen_bandgap_routed.py` (issue #620) scores the layout flow's
  own raw extraction against the schematic's finger counts and writes
  `flavour.json`;
* `sim/bin/post_layout_spice.py` (issue #621) re-scores the parasitics
  snapshot against `flavour.json["expected"]` before
  `translate_extracted_netlist()` rewrites a single MOS card.

Each carried a private copy of the wrapper table, the `X`-card model field
index, the census loop and the scoring body -- line-for-line identical, the
`sim/` copy documented as mirroring the `layout/` one -- and nothing tied
them together: a change to the wrapper list or the card parsing in one gate
would leave the other enforcing the old contract, silently, on the same
netlist. So the four pieces live here once:

* `HVI_MOS_MODELS` -- the wrapper card per polarity;
* `X_CARD_MODEL_FIELD` -- 0-based token index of the model name on an `X`
  card;
* `raw_mos_card_counts()` -- the census;
* `check_mos_flavour()` -- the scorer, returning the five-key verdict dict
  both gates record (`clean`, `expected`, `observed`,
  `unexpected_mos_models`, `mismatches`).

Why this directory: the same reason as `content_hash.py` (#538) and
`script_module.py` (#555) -- the direction the repo's cross-tree imports
already run. Neither tree imports from the other's `bin/`, and both already
put this directory on `sys.path`. `layout/bin/routed_gates.py` (issue #799)
re-exports the four names for `gen_bandgap_routed.main()` and the tests, as
`gen_bandgap_routed.py` did before #799 split it; `post_layout_spice.py`
(the SPICE-text layer split out of `post_layout_common.py` by issue #816)
keeps `bound_mos_wrapper_census()` and `check_parasitics_mos_flavour()` as
delegates, the latter still raising its `PostLayoutError` on an unclean
verdict.

`scripts/ci/tests/test_mos_flavour.py` pins both delegations and fails if
any other module grows a fresh copy of any of the four pieces.
"""

from __future__ import annotations

from typing import Any

#: The wrapper cards a PDK-bound `klt extract --pdk sky130A` must emit for
#: every MOS finger once the geometry is thick-oxide, by polarity -- the
#: exact model names of design/bandgap_core.sch's own device library.
HVI_MOS_MODELS: dict[str, str] = {
    "nfet": "sky130_fd_pr__nfet_g5v0d10v5",
    "pfet": "sky130_fd_pr__pfet_g5v0d10v5",
}

#: The raw-netlist model-name field of a subckt-wrapper `X` card (`X<name>
#: d g s b <model> ...`), 0-based index 5 -- the same field the issue #620
#: baseline awk reads as `$6`.
X_CARD_MODEL_FIELD = 5


def raw_mos_card_counts(netlist_text: str) -> dict[str, int]:
    """Count subckt-wrapper `X` cards per `sky130_fd_pr__*fet*` model name.

    A PDK-bound `klt extract --pdk sky130A` writes every extracted device
    as an `X` card naming the PDK wrapper it bound (`X$1 d g s b
    sky130_fd_pr__nfet_g5v0d10v5 L=... W=...`), *before* any translation to
    the generic classes the curated deck/LVS path compares -- this is the
    raw binding, which is exactly why it can see the oxide flavour the
    curated netlist cannot. Resistors and PNPs never match `*fet*`, so the
    count is a MOS-only census by construction (verified on this cell's own
    extraction: 73 fet cards, 0 other matches).
    """
    counts: dict[str, int] = {}
    for line in netlist_text.splitlines():
        stripped = line.strip()
        if not stripped or stripped[0] not in "Xx":
            continue  # '+' continuation lines never carry another card
        tokens = stripped.split()
        if len(tokens) <= X_CARD_MODEL_FIELD:
            continue
        model = tokens[X_CARD_MODEL_FIELD]
        if "sky130_fd_pr__" in model and "fet" in model:
            counts[model] = counts.get(model, 0) + 1
    return counts


def check_mos_flavour(
    netlist_text: str, expected: dict[str, int]
) -> dict[str, Any]:
    """Score the raw PDK-bound netlist against the schematic's fingers.

    Passes only when every polarity's finger count binds to the 5 V
    thick-oxide wrapper exactly and no MOS card binds anywhere else. Both
    halves are needed to catch a *single* wrong card: one thin-oxide card
    among otherwise-correct devices leaves the HVI count one short (caught
    by the exact-count comparison) and adds one unexpected model (caught by
    the census), so the failure names both.
    """
    census = raw_mos_card_counts(netlist_text)
    observed = {
        polarity: census.get(model, 0)
        for polarity, model in HVI_MOS_MODELS.items()
    }
    unexpected = {
        model: n
        for model, n in sorted(census.items())
        if model not in HVI_MOS_MODELS.values()
    }
    mismatches = {
        polarity: {
            "expected": expected[polarity],
            "observed": observed[polarity],
        }
        for polarity in HVI_MOS_MODELS
        if observed[polarity] != expected[polarity]
    }
    return {
        "clean": not mismatches and not unexpected,
        "expected": dict(expected),
        "observed": observed,
        "unexpected_mos_models": unexpected,
        "mismatches": mismatches,
    }
