#!/usr/bin/env python3
"""Shared helpers for post-layout (extracted-netlist) `sim/*-post-layout/`
experiment scripts (issue #16).

Three `sim/bin` modules since issue #816, each importing only the layer
below: `post_layout_spice.py` (the pure SPICE-text layer -- device-class
translation, the MOS-flavour wrapper gate, `.subckt` slicing/wrapping) <-
`post_layout_common.py` (this module: layout-record resolution, `klt
extract --parasitics`, the cross-bench snapshot lookup, `build_extracted_body`)
<- `post_layout_runner.py` (the per-bench runner, issue #803). This module
takes `PostLayoutError` and the SPICE helpers from `post_layout_spice` and
re-exports them, so existing callers keep the same names and the same
exception class.

Post-layout re-verification needs a `bandgap_core` netlist body that is
genuinely derived from the routed layout (`layout/bandgap-core/`,
issue #62) rather than `design/bandgap_core.sch` -- otherwise a "post-layout"
record would just be a relabeled schematic run, the exact failure mode
issue #16's own history (the reversed 2026-08-03 Champion promotion) warns
against. (Since issue #621 the layout inputs themselves resolve through the
record's artifact manifest when the record is store-backed -- see
`resolve_latest_layout` -- and the selected record's actual LVS verdict,
flavour gate and input digests are carried in every record's
`layout_provenance` instead of an "LVS-clean" assertion in the claim.)
Building that netlist takes three steps, each with its own
non-obvious wrinkle documented below and handled once -- step 2's
translation, with its wrinkle, in the leaf sibling
`sim/bin/post_layout_spice.py` since issue #816:

1. **Extract parasitics from the composed GDS**
   (`run_klt_extract_parasitics`): `klt extract --parasitics` writes a
   flat, device-level SPICE netlist with a real per-net star RC network
   already spliced in (one series R per device terminal to a net "hub" plus
   one lumped ground capacitance at the hub, from the deck's curated
   sheet-resistance/capacitance table) -- see `docs/cli/extract.md` in
   `2AMLogic/klayout-tools`. This is a genuinely distributed parasitic
   model, not a single lumped R+C per net.

2. **Translate the device classes to simulatable vendor models**
   (`post_layout_spice.translate_extracted_netlist`, in the leaf sibling
   module `sim/bin/post_layout_spice.py` since issue #816 together with
   the MOS-flavour wrapper gate and the `.subckt` slicing/wrapping; the
   rationale stays here with the rest of the recipe): `klt extract`'s own
   SPICE output uses generic LVS device-class placeholder model names
   (`nfet`, `pfet`, `pnp`, `res_high_po`) that are NOT names ngspice's
   sky130 model library recognizes -- they exist purely for `klt lvs`'s own
   comparator. There is no `klt` flag or documented path to a directly
   ngspice-simulatable extracted netlist. This is exactly the kind of tool
   gap CLAUDE.md's friction protocol asks to surface -- see the PR this
   module ships with for the filed issue.

   The translation is deliberately narrow, scoped to
   what THIS design's own extracted device set actually contains (verified
   empirically against `layout/bandgap-core/reports/LATEST`, not assumed):

   - `nfet`/`pfet` (M-card, `L=`/`W=`/`AS=`/`AD=`/`PS=`/`PD=` only) ->
     `X`-line instantiating `sky130_fd_pr__nfet_g5v0d10v5` /
     `..._pfet_g5v0d10v5` (the same vendor subckt `design/bandgap_core.sch`
     and `design/error_amp.sch` already instantiate) with the SAME drawn
     geometry the layout extraction reports -- real per-instance diffusion
     area/perimeter, not the schematic's formulaic approximation. Adds
     `nrd`/`nrs` at the schematic's own `0.29/W_um` convention (a
     second-order diffusion series-resistance term the extracted netlist
     does not itself carry) and pins `sa=sb=sd=0` (LOD stress off, matching
     every schematic instance) since the extraction has no stress-geometry
     data to offer instead.
   - `pnp` (Q-card, `AE=`/`PE=`/... geometry, class always `pnp`) -> `X`-line
     instantiating the real vendor macro cell. sky130's PNPs are FIXED,
     non-parametric macros (`sky130_fd_pr__pnp_05v5_W0p68L0p68` /
     `..._W3p40L3p40`) with no W/L/area argument at all -- see
     `layout/bandgap-core/reports/LATEST/record.md`'s "PNP ae/pe/ne
     transcription gap" note. This design draws exactly two unit sizes
     (`AE=0.4624` um^2 small/CTAT, `AE=11.56` um^2 large/PTAT -- 8 units
     each, confirmed by direct inspection of every extracted `Q$` line),
     so `AE` alone (a simple `< 1.0` threshold) selects the right macro;
     `AE`/`PE`/etc. are otherwise discarded (the macro does not take them).
   - `res_high_po` (3-terminal `R<name> a b bulk value res_high_po`) -> a
     plain 2-terminal `R<name> a b value` primitive, at the SAME per-unit
     value `klt extract` already resolved (independently cross-checked
     against `sim/trim-lsb-chained`'s own `HEAD_OHM`/`BODY_OHM_PER_UM`
     model: the extracted 2003.841367 ohm / 5 um coarse unit and 542.118769
     ohm / 0.5 um fine unit both reproduce that model's
     `HEAD_OHM + BODY_OHM_PER_UM * length_um` formula exactly). Dropping the
     bulk terminal loses body-effect/leakage coupling to substrate, a
     documented, deliberate first-order simplification -- the star RC
     network from step 1 already carries the dominant layout-vs-schematic
     delta (real routing parasitics), and every unit's own value already
     includes its real per-instance head resistance.
   - `vsubs` (the parasitic network's synthesized substrate/ground-plane
     net, one shunt capacitor endpoint per named net) -> tied to `VSS`
     directly (text substitution), per the same substrate-identity finding
     `layout/bandgap-core/reports/LATEST/record.md`'s SUBSTRATE_NET_NOTE
     already established for device bulk terminals: this design's real
     substrate is the drawn `VSS` net, not an independent global.

  **The PDK-bound dialect (issue #614).** Since #614 the shared path
  extracts with `--pdk <variant>`, and klt writes each device already
  bound to its PDK subcircuit; `translate_extracted_netlist` passes bound
  resistor and PNP cards through UNCHANGED (they carry the bulk terminal,
  the drawn geometry and the model's own temperature behaviour, which the
  fixed `R` card above is provably flat on -- sim/pex-native/README.md's
  "Resistor value and temperature behaviour" table) and rewrites only the
  bound MOS cards, because the binding keys the MOS flavour off the drawn
  `hvi` marker and this layout draws none, so klt binds `_01v8` while the
  design instantiates `g5v0d10v5` -- see `_X_BOUND_RES_RE`'s block comment
  (in `post_layout_spice.py`) for the full story and the filed issues.
  The native PEX hook (`sim/pex-native/pexlib.py`) also uses this translator
  for generic cards. The dialect tests read the historical unbound snapshots
  directly.

3. **A discovered ngspice/sky130-model quirk the translation works around**
   (`post_layout_spice.translate_extracted_netlist`):
   sky130's `g5v0d10v5` MOS models are BSIM4 BINNED models
   (`nhv_model.1..N` / `phv_model.1..N`, selected by `L`/`W` range). Giving
   an INSTANCE's `L=`/`W=`/`AS=`/`AD=`/`PS=`/`PD=` an explicit unit suffix
   (`L=20u`, `AS=3.36p` -- exactly the form `klt extract` writes) makes
   ngspice's bin-selection fail with "could not find a valid modelname",
   reproduced in isolation down to a single-device deck, REGARDLESS of
   nesting depth -- while the bare, suffix-less form
   (`L=20`, relying on the deck's ambient `.option scale=1e-6`, which is
   exactly how `design/bandgap_core.sch`'s own xschem netlisting writes
   every `XM*` line) resolves the identical scaled value correctly. This is
   an ngspice/sky130-PDK interaction, not a `klt` gap, so it is not filed
   upstream -- `translate_extracted_netlist` strips the suffix instead.

Callers chain these three pieces plus
`build_core_wrapper`/`strip_schematic_subckts` to produce a `bandgap_core`
netlist body that is a drop-in replacement for `design/bandgap_core.sym` in
ANY existing `sim/*/testbench/*.sch` that instantiates it (same 4-pin
interface: `VOUT GDRV VDD VSS`) -- this is what lets a follow-on increment
of issue #16 reuse this module for `psrr-dc`, `line-regulation`,
`quiescent-current`, `startup-time`, `startup-stability`, `startup-ramp`
without re-deriving any of the above.

4. **One generic per-bench runner**
   (`post_layout_runner.run_post_layout_experiment`, in the sibling module
   `sim/bin/post_layout_runner.py` since issue #803 together with the
   per-bench CLI, the claim/LVS-verdict guards and the `__main__` dispatch):
   the chaining itself, the record minting, the append-only refusal, the
   corner loop and the `provenance: extracted` record schema are IDENTICAL
   for every bench -- the only per-bench variables are the experiment slug,
   the claim sentence and whether that bench's own manifest matrix is
   collapsed on an axis the deck sweeps internally; the testbench is the
   selected manifest's own `schematic` (issue #942). So each
   `sim/<slug>-post-layout/run_*.py` is a ~40-line declaration of those
   variables, not a copy of the runner (`sim/README.md`'s "copy this script"
   note predates this distillation; copying is no longer the pattern).

   Most post-layout benches WRAP their schematic-level sibling's manifest and
   testbench unchanged, so the only variable between the two benches' records
   is the DUT body. Two of them cannot, and carry their own `experiment.json`
   + `testbench/` instead (issue #299): `sim/startup-stability-post-layout/`
   and `sim/startup-ramp-post-layout/`, whose schematic-level siblings measure
   quantities that are differences against a BARE-CORE control instance --
   and since issue #285 drew `design/startup_injector.sch` into the composed
   cell, no bare extracted core exists to be that control. Those two pass
   `claim_tail=None` and declare `requires_drawn_injector=True`, which makes
   the runner run `require_layout_draws_injector()` for them after its one
   parse of the arguments (issue #884); see `run_post_layout_experiment`'s
   own docstring.

5. **The parasitics extraction is shared across benches**
   (`resolve_parasitics_snapshot`): every post-layout record for a given
   `layout/bandgap-core/reports/<record-id>` must measure the SAME extracted
   netlist, otherwise cross-bench comparisons (Iq at the operating point
   `output-voltage-tc` reported, say) would silently be against different
   DUTs. The first bench to run for a layout record commits the snapshot
   under its own `parasitics-snapshot/<layout-record-id>-pdk/`; later benches
   find and reuse it in place rather than re-extracting a second copy.
   The extraction identity is part of that key (issue #613): a second
   extraction of the same GDS with graph-derived net resistance
   (`--resistance-network`, the pinned wheel's `klt pex --extract-only`)
   lands under `<layout-record-id>-pdk-klt<version>-graph/`, beside the
   star snapshot, and every bench resolves the same one for that identity.
"""

from __future__ import annotations

import fcntl
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "ci"))
from content_hash import sha256_file, sha256_file_tagged  # noqa: E402

from post_layout_spice import (  # noqa: E402  (importers put sim/bin on sys.path first)
    PostLayoutError,
    bound_mos_wrapper_census,
    build_core_wrapper,
    check_parasitics_mos_flavour,
    extract_subckt_block,
    injector_cards,
    injector_inventory,
    parse_subckt_ports,
    spice_device_class_census,
    spice_parasitic_card_census,
    strip_schematic_subckts,
    translate_extracted_netlist,
)


# --------------------------------------------------------------------------
# layout resolution
# --------------------------------------------------------------------------


def resolve_latest_layout(
    bandgap_core_dir: Path, cache_root: Path | None = None
) -> tuple[str, Path, Path, dict]:
    """Resolve `layout/bandgap-core/reports/LATEST` to
    (record_id, record_dir, gds, gds_source).

    Reference-only reads under `layout/` -- never writes there (issue #16's
    Affected Files scope: `layout/` is reference-only).

    The routed GDS is resolved in either of the two forms a record ships
    (issue #621): a historical in-tree record carries
    `bandgap_core_routed.gds` inside its own report directory, while a
    store-backed record (issue #440's operator ruling) keeps the bytes in
    the fleet artifact store and git keeps only the manifest -- so the GDS
    is fetched with `klt artifact get <manifest>#<entry>` into a cache under
    `sim/build/layout-artifacts/` (gitignored harness scratch), digest-
    verified against the manifest both by `klt` itself and again here. A
    missing artifact or digest mismatch raises naming the failing record,
    before any simulation is spent.

    `gds_source` records which form resolved and the durable citation (the
    manifest path, entry name and sha256 for store-backed records; the
    in-tree repo-relative path for historical ones) so a record's
    provenance can repeat the run even when the download directory differs.
    """
    latest_file = bandgap_core_dir / "reports" / "LATEST"
    if not latest_file.is_file():
        raise PostLayoutError(f"no LATEST pointer at {latest_file}")
    record_id = latest_file.read_text().strip()
    record_dir = bandgap_core_dir / "reports" / record_id
    gds, gds_source = resolve_record_gds(
        bandgap_core_dir, record_id, record_dir, cache_root=cache_root
    )
    return record_id, record_dir, gds, gds_source


def layout_artifact_manifest_relpath(record_id: str) -> str:
    """Repo-relative path of a bandgap-core record's artifact manifest
    (`manifests/artifacts/layout-bandgap-core-<record-id>.manifest.json`,
    the name `layout/`'s own flow writes)."""
    return f"manifests/artifacts/layout-bandgap-core-{record_id}.manifest.json"


def _manifest_gds_entry(manifest: dict, record_id: str) -> dict:
    """The record's own `bandgap_core_routed.gds` entry from its manifest.

    Preferred by the exact staging name
    `layout/bandgap-core/staging/<record-id>/bandgap_core_routed.gds`;
    a unique basename match is accepted so a renamed staging prefix still
    resolves. Anything else raises naming the record.
    """
    entries = manifest.get("entries")
    if not isinstance(entries, list):
        raise PostLayoutError(
            f"layout record {record_id}: artifact manifest "
            f"{layout_artifact_manifest_relpath(record_id)} has no entries[] list"
        )
    wanted = f"layout/bandgap-core/staging/{record_id}/bandgap_core_routed.gds"
    for entry in entries:
        if isinstance(entry, dict) and entry.get("name") == wanted:
            return entry
    by_basename = [
        entry
        for entry in entries
        if isinstance(entry, dict)
        and Path(str(entry.get("name", ""))).name == "bandgap_core_routed.gds"
    ]
    if len(by_basename) == 1:
        return by_basename[0]
    raise PostLayoutError(
        f"layout record {record_id}: no bandgap_core_routed.gds entry in artifact "
        f"manifest {layout_artifact_manifest_relpath(record_id)}, and no routed GDS "
        "in the record directory -- cannot resolve the layout input"
    )


def fetch_record_gds_from_store(
    repo_root: Path, record_id: str, entry: dict, cache_root: Path
) -> Path:
    """Fetch one record's routed GDS through `klt artifact get`, into
    `cache_root/<record-id>/bandgap_core_routed.gds`.

    `klt artifact get` itself refuses to write bytes whose recomputed
    sha256 does not match the manifest's; the digest is re-checked here so
    a tampered cache file that somehow landed cannot ride through either.
    A cache file whose digest no longer matches (a stale or partial
    download) is replaced via `--force` rather than trusted.
    """
    name = str(entry.get("name", ""))
    expected_sha = entry.get("sha256")
    cache = cache_root / record_id / "bandgap_core_routed.gds"
    if cache.is_file() and (expected_sha is None or sha256_file(cache) == expected_sha):
        return cache
    cache.parent.mkdir(parents=True, exist_ok=True)
    cmd = ["klt", "artifact", "get", f"{layout_artifact_manifest_relpath(record_id)}#{name}"]
    if cache.is_file():
        cmd.append("--force")
    cmd += ["-o", str(cache)]
    try:
        proc = subprocess.run(
            cmd, cwd=str(repo_root), capture_output=True, text=True, timeout=600
        )
    except FileNotFoundError as exc:
        raise PostLayoutError(f"klt not found on PATH: {exc}") from exc
    if proc.returncode != 0:
        raise PostLayoutError(
            f"layout record {record_id}: klt artifact get failed for '{name}' "
            f"(rc={proc.returncode}): {proc.stderr.strip() or proc.stdout.strip()}"
        )
    if not cache.is_file():
        raise PostLayoutError(
            f"layout record {record_id}: klt artifact get reported success for "
            f"'{name}' but no file landed at {cache}"
        )
    if expected_sha is not None:
        got = sha256_file(cache)
        if got != expected_sha:
            raise PostLayoutError(
                f"layout record {record_id}: fetched GDS digest {got} does not match "
                f"the manifest's {expected_sha} for '{name}'"
            )
    return cache


def resolve_record_gds(
    bandgap_core_dir: Path,
    record_id: str,
    record_dir: Path,
    cache_root: Path | None = None,
) -> tuple[Path, dict]:
    """Resolve one record's routed GDS: in-tree first, then the store.

    Returns (gds_path, source) where source names the form that resolved
    (see `resolve_latest_layout`). Historical in-tree records (issue #16's
    era, GDS committed beside the verdict JSONs) resolve exactly as they
    always did; store-backed records (issue #440 onward) resolve through
    the artifact manifest and need `$KLT_ARTIFACT_BROKER` reachability.
    """
    in_tree = record_dir / "bandgap_core_routed.gds"
    if in_tree.is_file():
        return in_tree, {"kind": "in-tree", "sha256": sha256_file(in_tree)}
    repo_root = bandgap_core_dir.parent.parent
    if cache_root is None:
        cache_root = SIM_DIR / "build" / "layout-artifacts"
    manifest_path = repo_root / layout_artifact_manifest_relpath(record_id)
    if not manifest_path.is_file():
        raise PostLayoutError(
            f"layout record {record_id}: no routed GDS in the record directory and no "
            f"artifact manifest at {layout_artifact_manifest_relpath(record_id)} -- a "
            "fresh checkout cannot resolve this record's layout input (historical "
            "records carry bandgap_core_routed.gds in the record directory; "
            "store-backed records need their manifest and $KLT_ARTIFACT_BROKER)"
        )
    try:
        manifest = json.loads(manifest_path.read_text())
    except json.JSONDecodeError as exc:
        raise PostLayoutError(
            f"layout record {record_id}: artifact manifest "
            f"{layout_artifact_manifest_relpath(record_id)} is not valid JSON: {exc}"
        ) from exc
    entry = _manifest_gds_entry(manifest, record_id)
    gds = fetch_record_gds_from_store(repo_root, record_id, entry, cache_root)
    try:
        cache_rel = str(gds.relative_to(repo_root))
    except ValueError:
        cache_rel = str(gds)
    source = {
        "kind": "artifact-store",
        "manifest": layout_artifact_manifest_relpath(record_id),
        "entry": entry.get("name"),
        "sha256": entry.get("sha256"),
        "size": entry.get("size"),
        "cache": cache_rel,
    }
    return gds, source


#: A companion summary's "Not stored (identical bytes are already tracked
#: in git)" row for the reference netlist:
#: `| reference.spice | <sha256> | \`<repo-relative tracked path>\` |`.
#: The tracked path and the digest the injector check verifies both come
#: from this row -- the record's own summary is the authority for which
#: committed file states its reference netlist (issue #621).
_COMPANION_REFERENCE_ROW_RE = re.compile(
    r"^\|\s*reference\.spice\s*\|\s*([0-9a-f]{64})\s*\|\s*`([^`]+)`\s*\|\s*$",
    re.M,
)


def resolve_record_reference(
    bandgap_core_dir: Path, record_id: str, record_dir: Path
) -> tuple[Path, dict]:
    """Resolve one record's reference netlist: in-tree first, then the
    tracked copy named by the record's companion artifact-store summary.

    Returns (reference_path, source). The store-backed records commit no
    `reference.spice` beside their verdicts (the bytes are unchanged and
    already tracked), so the companion summary's "Not stored" row names the
    tracked path and the sha256 it must hash to -- verified BEFORE the
    injector check reads the file, so a drifted `layout/bandgap-core/
    reference.spice` cannot silently change what `reference_states_injector`
    reports about a record.
    """
    in_tree = record_dir / "reference.spice"
    if in_tree.is_file():
        return in_tree, {"kind": "in-tree"}
    repo_root = bandgap_core_dir.parent.parent
    summary_rel = f"manifests/artifacts/layout-bandgap-core-{record_id}.md"
    summary_path = repo_root / summary_rel
    if not summary_path.is_file():
        raise PostLayoutError(
            f"no reference.spice in layout record {record_dir} and no companion "
            f"summary at {summary_rel} to resolve a tracked copy"
        )
    m = _COMPANION_REFERENCE_ROW_RE.search(summary_path.read_text())
    if not m:
        raise PostLayoutError(
            f"layout record {record_id}: companion summary {summary_rel} lists no "
            "tracked reference.spice row (expected a "
            "'| reference.spice | <sha256> | `<repo path>` |' entry)"
        )
    sha_hex, tracked = m.group(1), m.group(2)
    tracked_path = repo_root / tracked
    if not tracked_path.is_file():
        raise PostLayoutError(
            f"layout record {record_id}: tracked reference netlist {tracked} (named by "
            f"{summary_rel}) is not a file in this checkout"
        )
    got = sha256_file(tracked_path)
    if got != sha_hex:
        raise PostLayoutError(
            f"layout record {record_id}: tracked reference {tracked} hashes to {got}, "
            f"but the companion summary pins {sha_hex} -- the committed reference "
            "netlist has drifted from the one this record's verdicts were made against"
        )
    return tracked_path, {"kind": "tracked", "path": tracked, "sha256": sha_hex}


class LayoutSelection(NamedTuple):
    """One resolved read of `layout/bandgap-core/reports/LATEST`: everything a
    post-layout run learns about the selected record, resolved together so the
    record a guard checks is the record the extraction and the provenance use
    (issue #869).

    `LATEST` is a mutable pointer the layout flow advances. A run that read it
    twice -- once for a precondition, once for the extraction -- could accept
    record A and then extract and cite record B, so a run selects once and
    carries the selection through.
    """

    record_id: str
    record_dir: Path
    gds: Path
    gds_source: dict
    reference: Path
    reference_source: dict


def select_latest_layout(
    bandgap_core_dir: Path, cache_root: Path | None = None
) -> LayoutSelection:
    """Resolve `reports/LATEST` once into the record, its routed GDS and its
    reference netlist -- the selection every later step of a run uses.

    Both halves resolve in one call, in either form the record ships (in-tree
    or store-backed), so a caller that checks the reference and then extracts
    from the GDS is talking about one record however far the pointer moves in
    between (issue #869).
    """
    record_id, record_dir, gds, gds_source = resolve_latest_layout(
        bandgap_core_dir, cache_root=cache_root
    )
    reference, reference_source = resolve_record_reference(
        bandgap_core_dir, record_id, record_dir
    )
    return LayoutSelection(
        record_id, record_dir, gds, gds_source, reference, reference_source
    )


def _record_promoted_pins(record_dir: Path, record_id: str) -> list[str]:
    """The record's own promoted top-level pins, in `klt extract`'s pin order,
    read from the `extract.json` the layout flow commits beside its verdicts.

    This is the layout-side fact the injector guard chooses its expected
    inventory by (issue #315): a record that promotes the level-flag nets
    `FL` and `FH` draws DR-022's eleven-device injector, one that promotes
    neither draws the original six. A record with no `extract.json`, an
    unparseable one, or one that promotes no pin at all is an error naming
    the record -- the inventory is never guessed.
    """
    path = record_dir / "extract.json"
    if not path.is_file():
        raise PostLayoutError(
            f"layout record {record_id}: no extract.json at {path} to read the promoted "
            "pins from, so the injector inventory this record must state cannot be chosen"
        )
    try:
        data = json.loads(path.read_text())
    except json.JSONDecodeError as exc:
        raise PostLayoutError(
            f"layout record {record_id}: extract.json is not valid JSON: {exc}"
        ) from exc
    nets = data.get("nets") if isinstance(data, dict) else None
    if not isinstance(nets, list):
        raise PostLayoutError(
            f"layout record {record_id}: extract.json has no nets[] list to read pins from"
        )
    pins = sorted(
        (net for net in nets if isinstance(net, dict) and net.get("pin")),
        key=lambda net: net.get("pin_index", 0) if isinstance(net.get("pin_index"), int) else 0,
    )
    if not pins:
        raise PostLayoutError(f"layout record {record_id}: extract.json promotes no pins")
    names = []
    for pin in pins:
        name = pin.get("name")
        if not isinstance(name, str) or not name.strip():
            raise PostLayoutError(
                f"layout record {record_id}: extract.json promoted pin at index "
                f"{pin.get('pin_index')} needs a nonempty string name"
            )
        names.append(name.strip())
    return names


def record_injector_inventory(record_dir: Path, record_id: str) -> tuple[tuple[str, str], ...]:
    """The startup injector's device inventory a layout record's cell must
    state, chosen by the record's own promoted pins (issue #315).

    Eleven devices when the record promotes the DR-022 level flag (`FL` and
    `FH`), the original six when it promotes neither. The choice is made
    from the record, never from which cards its reference happens to carry:
    a partial DR-022 reference read that way would fall back to the
    six-device check and pass.
    """
    try:
        return injector_inventory(_record_promoted_pins(record_dir, record_id))
    except PostLayoutError as exc:
        prefix = f"layout record {record_id}: "
        message = str(exc)
        raise PostLayoutError(
            message if message.startswith(prefix) else prefix + message
        ) from exc


def missing_injector_cards(reference: Path, devices) -> list[str]:
    """The cards of `devices` (an `injector_inventory` tuple) that the
    resolved reference netlist `reference` does not state, in inventory order.

    Each card must start its own line and be followed by whitespace, so
    `MMNC` does not match inside `MMNCX` and a mention inside a comment does
    not count.
    """
    text = reference.read_text()
    return [
        card
        for card in injector_cards(devices)
        if not re.search(rf"^{card}\s", text, re.M)
    ]


def reference_states_injector(reference: Path, devices) -> bool:
    """True if a resolved reference netlist states every card the given
    injector device inventory draws (issue #285; DR-022's five additions
    since issue #315).

    `devices` is an `injector_inventory` tuple the caller has already chosen
    from the layout side -- `record_injector_inventory` for a record -- and
    is required, so no caller can fall back to a default list. All the cards
    or none: a reference carrying only some of them is a transcription in
    progress, and answering "yes, drawn" on it would let the guard pass a
    cell whose injector is not actually complete.
    """
    return not missing_injector_cards(reference, devices)


def require_layout_draws_injector(slug: str) -> LayoutSelection:
    """Abort a startup bench whose whole claim is about the COMPOSED cell --
    core + injector as drawn -- if the layout record under test does not draw
    the injector (issue #299). Returns the selection it checked.

    The shared runner calls this guard itself for a bench that declares
    `requires_drawn_injector=True` (issue #884) -- right after its one parse
    of the arguments, before anything else -- and hands the selection
    returned here straight to `build_extracted_body()`, so the extraction
    and the provenance use this same record, GDS and reference. Resolving
    `LATEST` a second time for the extraction is what let a pointer advanced
    after this check hand an unchecked record to `klt extract` (issue #869):
    this guard and the extraction are one selection, not two.

    How many devices the record must state is the record's own doing
    (issue #315): `record_injector_inventory` reads its promoted pins, so a
    cell that promotes the level flag `FL`/`FH` is held to DR-022's eleven
    injector devices and a pre-DR-022 record to the original six.

    This is the structural precondition that replaced the bare-core CONTROL
    instances `sim/startup-stability-post-layout/` and
    `sim/startup-ramp-post-layout/` used to carry. Until issue #285 those
    benches wrapped their schematic-level testbench unchanged: the extracted
    core swapped in for every `design/bandgap_core.sym` instance while the
    testbench's own separately netlisted `design/startup_injector.sym`
    instances stayed schematic-level, and its bare-core control instances
    stayed bare. #285 drew the injector into the composed cell, which
    falsifies both halves of that construction at once -- the DUT instances
    would carry TWO injectors and the controls would silently become
    injector-equipped, with nothing in the output saying so.

    The restructured benches (issue #299) instantiate `design/bandgap_core.sym`
    ALONE and rely on the extracted body to supply the injector, so the
    dangerous direction is now the opposite one: running them against a
    core-only layout record would quietly measure an unprotected core and
    report it as the composed cell. Hence this guard, which is the mirror image
    of the `refuse_if_layout_draws_injector()` guard it replaces.

    A missing injector would also fail those benches' own bounds
    (`imin_off_su`/`i_off_su` collapse to leakage level; `t_start_g` finds no
    VREF crossing at all) -- but a precondition that names the cause beats a
    corner matrix full of unexplained FAILs, and it fires before any ngspice
    time is spent.
    """
    selection = select_latest_layout(LAYOUT_BANDGAP_CORE_DIR)
    devices = record_injector_inventory(selection.record_dir, selection.record_id)
    missing = missing_injector_cards(selection.reference, devices)
    if not missing:
        return selection
    raise PostLayoutError(
        f"{slug}: refusing to run against layout record {selection.record_id}, whose own "
        "reference netlist does NOT state every startup injector device card this "
        f"record's promoted pins require (missing {missing} of the {len(devices)} "
        f"devices: {', '.join(name for name, _cls in devices)}). "
        "This bench's DUT is the COMPOSED cell: its testbench instantiates "
        "design/bandgap_core.sym alone and expects the extracted body to supply the "
        "injector, so running against a layout record whose injector is absent or "
        "incomplete would measure a different cell and record it as the composed "
        "cell (issue #299). Re-run against a layout record that draws the injector "
        "the record's pins declare (issue #285, DR-022), or use the schematic-level "
        "bench for a bare-core claim."
    )


def layout_record_lvs_status(record_dir: Path, record_id: str) -> dict | None:
    """Read a record's committed combined LVS verdict, for provenance and
    the claim guard. Returns None when the record predates
    `lvs.combined.json` (the field stays null, as before); a present but
    unparseable verdict is an error naming the record, not a silent null.
    """
    path = record_dir / "lvs.combined.json"
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text())
    except json.JSONDecodeError as exc:
        raise PostLayoutError(
            f"layout record {record_id}: lvs.combined.json is not valid JSON: {exc}"
        ) from exc
    if not isinstance(data, dict):
        raise PostLayoutError(
            f"layout record {record_id}: lvs.combined.json is not a JSON object"
        )
    return {
        "status": data.get("status"),
        "mismatch_count": data.get("mismatch_count"),
        "report": f"layout/bandgap-core/reports/{record_id}/lvs.combined.json",
    }


# --------------------------------------------------------------------------
# klt extract --parasitics
# --------------------------------------------------------------------------


def _has_existing_snapshot_target(path: Path) -> bool:
    """True when `path` already holds non-empty evidence (or is a file/symlink).

    An empty directory carries no snapshot evidence and may be atomically
    replaced by a fresh staged extraction; a non-empty directory, regular file,
    or symlink is preserved per `sim/`'s append-only rule.
    """
    if path.is_symlink():
        return True
    if not path.exists():
        return False
    return (not path.is_dir()) or any(path.iterdir())


def _recorded_pdk_commit(summary: dict) -> str | None:
    """Extract the `open_pdks <commit>` revision from `provenance.pdk.version`.

    `klt` joins non-empty lines of `<pdk>/SOURCES` with `"; "`. Returns None
    when `provenance.pdk.version` is absent or carries no `open_pdks` entry.
    """
    version = ((summary.get("provenance") or {}).get("pdk") or {}).get("version")
    if not isinstance(version, str):
        return None
    for entry in version.split(";"):
        fields = entry.split()
        if len(fields) >= 2 and fields[0] == "open_pdks":
            return fields[1]
    return None


def _snapshot_key_tag(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]", "_", value)


# --------------------------------------------------------------------------
# extraction identity (issue #613): star parasitics vs the graph-derived
# resistance network, at a pinned klt release
# --------------------------------------------------------------------------

#: `klt extract --parasitics --pdk`: one lumped series R per net, distributed
#: as a star across that net's device terminals. The historical snapshot mode.
EXTRACTION_MODE_STAR = "star"
#: `klt pex --extract-only --resistance-graph --resistance-network --pdk` on
#: the PINNED wheel: every multi-terminal net whose graph solved gets its
#: Kron-reduced terminal network written in place of the star.
EXTRACTION_MODE_GRAPH = "graph"
EXTRACTION_MODES = (EXTRACTION_MODE_STAR, EXTRACTION_MODE_GRAPH)

#: The nets between the resistor legs' terminals (pexlib.RESISTOR_LEG_PINS):
#: the star over-counts their dead gate straps in series, which is what the
#: graph network exists to fix, so a graph-mode snapshot that fell back to a
#: legacy star on any of them is not the qualified extraction.
RESISTOR_LEG_NETS = ("VOUT", "VA", "VB", "VBQ")
_GRAPH_NETWORK_OK = ("reduced", "scalar")

_KLT_RELEASE_PIN_RE = re.compile(r"^klayout-tools==([A-Za-z0-9][A-Za-z0-9.+!]*)\s*$")


def pinned_klt_version(repo_root: Path | None = None) -> str:
    """The release version of `layout/requirements.txt`'s active
    `klayout-tools==<version>` pin (the one reader `layout_common` serves
    the layout harnesses and `sim/pex-native/run.sh` with), or "" when the
    file names no such release requirement (absent, or a direct-reference
    pin, which names no release version to key a snapshot on)."""
    root = REPO_ROOT if repo_root is None else repo_root
    sys.path.insert(0, str(REPO_ROOT / "layout" / "bin"))
    import layout_common  # noqa: E402  (layout/'s own pin reader, issue #758)

    m = _KLT_RELEASE_PIN_RE.match(layout_common.klt_requirements_pin(root))
    return m.group(1) if m else ""


def resistance_graph_summary(report: dict) -> dict:
    """Distill `extraction.resistance_graph.nets[]` of a `klt pex` report into
    the per-mode counts and the resistor-leg nets' written networks, so a
    record's provenance can state which nets took the graph and which fell
    back, with the reason, without carrying the full pair matrices."""
    nets = ((report.get("extraction") or {}).get("resistance_graph") or {}).get("nets") or []
    by_written: dict[str, int] = {}
    for entry in nets:
        written = (entry.get("network") or {}).get("written") or "unreported"
        by_written[written] = by_written.get(written, 0) + 1
    legs = {}
    for entry in nets:
        if entry.get("net") in RESISTOR_LEG_NETS:
            network = entry.get("network") or {}
            legs[entry["net"]] = {
                "written": network.get("written"),
                "resistor_count": network.get("resistor_count"),
                "fallback_reason": network.get("fallback_reason"),
            }
    return {"net_count": len(nets), "by_written": by_written, "resistor_leg_nets": legs}


def leg_networks_fallbacks(summary: dict) -> list[str]:
    """Resistor-leg nets of a graph-mode snapshot that did not take a
    graph-derived network, each as `<net>: <reason>`, read from klt's own
    `extraction.resistance_graph.nets[]` in the snapshot summary."""
    legs = resistance_graph_summary(summary)["resistor_leg_nets"]
    failures = []
    for net in RESISTOR_LEG_NETS:
        written = (legs.get(net) or {}).get("written")
        if written not in _GRAPH_NETWORK_OK:
            reason = (legs.get(net) or {}).get("fallback_reason") or "no graph network reported"
            failures.append(f"{net}: {reason}")
    return failures


def run_klt_extract_parasitics(
    gds: Path,
    out_dir: Path,
    deck: str = "sky130",
    top: str = "bandgap_core_routed",
    timeout: int = 300,
    pdk_variant: str | None = None,
    pdk_root: str | None = None,
) -> tuple[Path, dict]:
    """Run `klt extract --parasitics` against `gds`, writing the SPICE
    netlist + JSON summary into `out_dir`. Returns (spice_path, json_dict).

    With `pdk_variant` (issue #614) the extraction also passes `--pdk` (and
    `--pdk-root` when given), so klt binds every device card to its PDK
    subcircuit (``X$.. sky130_fd_pr__res_high_po l=5 w=1`` with geometry and
    bulk terminal, the fixed PNP macros, and the ``_01v8``/``g5v0d10v5`` MOS
    wrappers by drawn flavour marker) instead of writing generic LVS class
    cards. The summary's ``provenance.pdk`` records the resolved install.

    Extraction is staged in a sibling temporary directory and atomically
    published to `out_dir` only once both `.pex.spice` and `.pex.json` are
    valid, so a failed or interrupted attempt leaves no partial or empty
    `out_dir` blocking a retry while existing non-empty evidence stays
    append-only.
    """
    if _has_existing_snapshot_target(out_dir):
        raise PostLayoutError(
            f"{out_dir} already exists and is non-empty; "
            "snapshots are append-only, refusing to overwrite"
        )
    out_dir.parent.mkdir(parents=True, exist_ok=True)
    stage_dir = Path(tempfile.mkdtemp(prefix=f".{out_dir.name}.tmp-", dir=out_dir.parent))
    spice_out = out_dir / f"{top}.pex.spice"
    try:
        spice_stage = stage_dir / f"{top}.pex.spice"
        cmd = [
            "klt",
            "extract",
            str(gds),
            "--deck",
            deck,
            "--top",
            top,
            "--parasitics",
            "--format",
            "json",
            "-o",
            str(spice_stage),
        ]
        if pdk_variant:
            cmd += ["--pdk", pdk_variant]
            if pdk_root:
                cmd += ["--pdk-root", pdk_root]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        except FileNotFoundError as exc:
            raise PostLayoutError(f"klt not found on PATH: {exc}") from exc
        if proc.returncode != 0:
            raise PostLayoutError(
                f"klt extract --parasitics failed (rc={proc.returncode})\n"
                f"  cmd: {' '.join(cmd)}\n  stdout: {proc.stdout}\n  stderr: {proc.stderr}"
            )
        if not spice_stage.is_file():
            raise PostLayoutError(f"klt extract did not produce {spice_stage}")
        try:
            summary = json.loads(proc.stdout)
        except json.JSONDecodeError as exc:
            raise PostLayoutError(
                f"klt extract --format json did not print valid JSON: {exc}"
            ) from exc
        if not isinstance(summary, dict):
            raise PostLayoutError(
                f"klt extract --format json did not print a JSON object: {type(summary).__name__}"
            )
        if summary.get("netlist_path") in (str(spice_stage), str(spice_stage.resolve())):
            summary["netlist_path"] = str(spice_out)
        json_stage = stage_dir / f"{top}.pex.json"
        json_stage.write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n")
        if _has_existing_snapshot_target(out_dir):
            raise PostLayoutError(
                f"{out_dir} appeared while extracting; "
                "snapshots are append-only, refusing to overwrite"
            )
        try:
            stage_dir.replace(out_dir)
        except OSError as exc:
            raise PostLayoutError(
                f"failed to publish parasitics snapshot to {out_dir}: {exc}"
            ) from exc
    except BaseException:
        shutil.rmtree(stage_dir, ignore_errors=True)
        raise
    return spice_out, summary


def _snapshot_pdk_matches(summary: dict, variant: str, commit: str) -> bool:
    provenance = summary.get("provenance") or {}
    pdk = provenance.get("pdk") or {}
    return (
        isinstance(pdk, dict)
        and pdk.get("name") == variant
        and commit != "unknown"
        and _recorded_pdk_commit(summary) == commit
    )


def _qualify_graph_snapshot(
    summary: dict, spice: Path, gds: Path, *, pdk_variant: str, pdk_commit: str, klt_version: str
) -> None:
    """Apply the same evidence checks before atomic publication and on every hit."""
    if not isinstance(summary, dict):
        raise PostLayoutError("expected a graph snapshot JSON object")
    provenance = summary.get("provenance") or {}
    extraction = summary.get("extraction") or {}
    if not isinstance(provenance, dict) or not isinstance(extraction, dict):
        raise PostLayoutError("invalid graph snapshot provenance or extraction")
    graph = extraction.get("resistance_graph") or {}
    if summary.get("extraction_mode") != EXTRACTION_MODE_GRAPH:
        raise PostLayoutError(f"extraction_mode={summary.get('extraction_mode')!r}, expected graph")
    if provenance.get("klt_version") != klt_version:
        raise PostLayoutError(f"klt_version={provenance.get('klt_version')!r}, expected {klt_version}")
    if not _snapshot_pdk_matches(summary, pdk_variant, pdk_commit):
        raise PostLayoutError(
            f"expected PDK {pdk_variant}@{pdk_commit}, found {provenance.get('pdk')!r}"
        )
    if not isinstance(graph, dict) or graph.get("resistance_network") is not True:
        raise PostLayoutError("missing resistance_network: true")
    cut = graph.get("r_cut_ohm", "missing")
    if cut is not None:
        raise PostLayoutError(
            f"resistance_graph.r_cut_ohm={cut!r}, expected null for the deck's characterized cuts"
        )
    nets = graph.get("nets")
    if not isinstance(nets, list) or any(
        not isinstance(net, dict) or not isinstance(net.get("network") or {}, dict)
        for net in nets
    ):
        raise PostLayoutError("invalid resistance_graph.nets")
    fallbacks = leg_networks_fallbacks(summary)
    if fallbacks:
        raise PostLayoutError(f"resistor-leg fallbacks: {', '.join(fallbacks)}")
    layout = provenance.get("input")
    if not isinstance(layout, dict) or layout.get("content_hash") != sha256_file_tagged(gds):
        raise PostLayoutError(f"provenance.input.content_hash does not match {gds}")
    if extraction.get("netlist_sha256") != sha256_file(spice):
        raise PostLayoutError(f"extraction.netlist_sha256 does not match {spice}")


def run_klt_pex_resistance_network(
    gds: Path,
    out_dir: Path,
    *,
    pdk_variant: str,
    klt_version: str,
    pdk_commit: str,
    pdk_root: str | None = None,
    deck: str = "sky130",
    top: str = "bandgap_core_routed",
    timeout: int = 3600,
) -> tuple[Path, dict]:
    """Run the PINNED wheel's `klt pex --extract-only --resistance-graph
    --resistance-network --pdk` against `gds` and publish the graph-derived
    netlist plus its report as a snapshot in `out_dir`. Returns
    (spice_path, summary).

    Graph mode (issue #613): `klt extract --parasitics` only ATTACHES the
    terminal-pair matrix to its JSON; the Kron-reduced network is written to
    SPICE by `klt pex --resistance-network` alone, so this is the one
    extraction the benches can simulate. The wheel is taken from the release
    pin (`uvx --from klayout-tools==<klt_version>`), never from the host
    tool, so the snapshot's `provenance.klt_version` is the pin by
    construction and the pin bump is what retires a snapshot.

    The pex report has no measurement leg (exit 4, `status: not_checked`) and
    carries no per-class `device_counts` or parasitic totals, so the summary
    written beside the netlist is the report plus three keys this module
    adds, all read back off the netlist klt wrote and declared under
    `snapshot_adapter.added_keys` so no reader mistakes them for klt's own:
    `extraction_mode`, `device_counts` (from klt's per-card class
    annotations, via `spice_device_class_census`) and `parasitics`
    (`r_count`/`c_count` from the cards, and the `resistance_graph`
    distillation `build_extracted_body` cites).

    Staging and publication follow `run_klt_extract_parasitics`: a failed or
    interrupted attempt leaves no partial `out_dir`, and existing non-empty
    evidence is never overwritten.
    """
    if not klt_version:
        raise PostLayoutError(
            "graph-mode extraction needs a release klt pin "
            "(klayout-tools==<version>) in layout/requirements.txt"
        )
    if _has_existing_snapshot_target(out_dir):
        raise PostLayoutError(
            f"{out_dir} already exists and is non-empty; "
            "snapshots are append-only, refusing to overwrite"
        )
    out_dir.parent.mkdir(parents=True, exist_ok=True)
    stage_dir = Path(tempfile.mkdtemp(prefix=f".{out_dir.name}.tmp-", dir=out_dir.parent))
    spice_out = out_dir / f"{top}.pex.spice"
    try:
        spice_stage = stage_dir / f"{top}.pex.spice"
        cmd = [
            "uvx",
            "--from",
            f"klayout-tools=={klt_version}",
            "klt",
            "pex",
            "--extract-only",
            "--resistance-graph",
            "--resistance-network",
            "--deck",
            deck,
            "--top",
            top,
            "--format",
            "json",
            "-o",
            str(spice_stage),
        ]
        if pdk_variant:
            cmd += ["--pdk", pdk_variant]
            if pdk_root:
                cmd += ["--pdk-root", pdk_root]
        # klt otherwise creates its work directory beside the input GDS.
        with tempfile.TemporaryDirectory(dir=stage_dir) as scratch:
            cmd.extend(["--outdir", scratch, str(gds)])
            try:
                proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
            except FileNotFoundError as exc:
                raise PostLayoutError(f"uvx not found on PATH: {exc}") from exc
        # 0 = nothing to check, 4 = `not_checked` (extract-only has no delta rows).
        if proc.returncode not in (0, 4):
            raise PostLayoutError(
                f"klt pex --extract-only --resistance-network failed (rc={proc.returncode})\n"
                f"  cmd: {' '.join(cmd)}\n  stdout: {proc.stdout[-4000:]}\n  stderr: {proc.stderr[-4000:]}"
            )
        if not spice_stage.is_file():
            raise PostLayoutError(f"klt pex --extract-only did not produce {spice_stage}")
        try:
            report = json.loads(proc.stdout)
        except json.JSONDecodeError as exc:
            raise PostLayoutError(
                f"klt pex --extract-only --format json did not print valid JSON: {exc}"
            ) from exc
        if not isinstance(report, dict):
            raise PostLayoutError(
                f"klt pex --extract-only did not print a JSON object: {type(report).__name__}"
            )
        summary = dict(report)
        summary.setdefault("extraction_mode", EXTRACTION_MODE_GRAPH)
        _qualify_graph_snapshot(
            summary, spice_stage, gds, pdk_variant=pdk_variant,
            pdk_commit=pdk_commit, klt_version=klt_version,
        )
        spice_text = spice_stage.read_text()
        parasitics = spice_parasitic_card_census(spice_text)
        parasitics["model"] = "resistance-network"
        parasitics["resistance_graph"] = resistance_graph_summary(report)
        summary["device_counts"] = spice_device_class_census(spice_text)
        summary["parasitics"] = parasitics
        summary["snapshot_adapter"] = {
            "kind": "klt-pex-extract-only",
            "added_keys": ["extraction_mode", "device_counts", "parasitics", "snapshot_adapter"],
            "note": (
                "the pex report verbatim plus the listed keys, which this repo adds from "
                "the netlist klt wrote (sim/bin/post_layout_common.py, issue #613)"
            ),
        }
        json_stage = stage_dir / f"{top}.pex.json"
        json_stage.write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n")
        if _has_existing_snapshot_target(out_dir):
            raise PostLayoutError(
                f"{out_dir} appeared while extracting; "
                "snapshots are append-only, refusing to overwrite"
            )
        try:
            stage_dir.replace(out_dir)
        except OSError as exc:
            raise PostLayoutError(
                f"failed to publish parasitics snapshot to {out_dir}: {exc}"
            ) from exc
    except BaseException:
        shutil.rmtree(stage_dir, ignore_errors=True)
        raise
    return spice_out, summary

# --------------------------------------------------------------------------
# generic per-bench post-layout runner (module docstring points 4 and 5)
# --------------------------------------------------------------------------

SIM_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = SIM_DIR.parent
LAYOUT_BANDGAP_CORE_DIR = REPO_ROOT / "layout" / "bandgap-core"

PEX_TOP = "bandgap_core_routed"
PEX_SPICE_NAME = f"{PEX_TOP}.pex.spice"
PEX_JSON_NAME = f"{PEX_TOP}.pex.json"

# The two `.subckt` blocks xschem emits for `design/bandgap_core.sym` in every
# bench that instantiates it (`bandgap_core` calls `error_amp`); both are
# replaced wholesale by the extracted layout body, which is flat.
SCHEMATIC_SUBCKTS_TO_REPLACE = ("bandgap_core", "error_amp")


def resolve_parasitics_snapshot(
    local_snapshot_root: Path,
    gds: Path,
    layout_record_id: str,
    pdk_root: str | None = None,
    pinned_variant: str | None = None,
    pinned_commit: str | None = None,
    *,
    pdk_variant: str,
    pdk_commit: str,
    extraction_mode: str = EXTRACTION_MODE_STAR,
) -> tuple[Path, dict, str]:
    """Find (or produce) the PDK-bound parasitics snapshot for one layout
    record under one extraction identity. Returns (snapshot_dir, summary,
    source).

    `pdk_variant` and `pdk_commit` are REQUIRED (keyword-only; issues #967
    and #938): the PDK variant and open_pdks revision the caller already
    resolved from the installed PDK tree (`corner-run.resolve_pdk(...)`
    `.variant` and `.installed_commit`, the latter `"unknown"` when its
    `SOURCES` is missing or unparseable). This module never reads the tree
    itself, so the layout-input layer does not import the sim harness. The
    variant and revision select the cache key and validate provenance below;
    a caller that has not resolved the PDK has no business looking for a
    PDK-bound snapshot. An omitted, `None` or empty variant fails with
    `TypeError` before any snapshot is looked up, so no snapshot is ever
    reused or extracted for an unspecified variant.

    Default resolution order, per module docstring point 5, over the PDK-BOUND
    snapshot key `<layout_record_id>-pdk` (issue #614):

    1. `<local_snapshot_root>/<layout_record_id>-pdk/` -- this bench already
       ran against this layout record (`sim/` is append-only: never re-extract
       over an existing snapshot).
    2. any sibling `sim/*/parasitics-snapshot/<layout_record_id>-pdk/` --
       another post-layout bench already extracted this exact layout record;
       reuse it IN PLACE so every post-layout record for a given layout record
       measures the same extracted netlist (and so the ~320 kB snapshot is
       committed once, not once per bench).
    3. otherwise run `klt extract --parasitics --pdk <variant>` and commit the
       result here.

    The `-pdk` suffix keeps the bound snapshot a DISTINCT append-only artifact
    from the unbound snapshots the committed records cite: reusing the bare
    `<layout_record_id>` key would either overwrite a committed snapshot
    (refused by `sim/`'s append-only rule) or silently simulate fixed
    resistor cards from an unbound netlist. The pre-#614 unbound snapshots stay where they are:
    the committed records that measured them keep pointing at them.

    `extraction_mode` extends that identity (issue #613). A snapshot is
    identified by the layout record, the PDK binding AND the extractor mode,
    so a second extraction of the same GDS is a new artifact rather than one
    the resolver can never reach:

    - `EXTRACTION_MODE_STAR` (default) is the key and the lookup above,
      unchanged; the committed `-pdk` snapshots keep resolving for the
      records that cite them.
    - `EXTRACTION_MODE_GRAPH` appends `-klt<version>-graph`, where
      `<version>` is `layout/requirements.txt`'s release pin (the wheel
      `run_klt_pex_resistance_network` extracts with), so a pin bump retires
      the key rather than silently reusing a snapshot of an older extractor.
      A hit must additionally record `extraction_mode: graph`, that same
      `provenance.klt_version`, `resistance_network: true`, the deck's
      characterized cut resistances (`r_cut_ohm: null`), and a graph-derived
      network on every resistor-leg net. The report must hash the selected
      GDS and adjacent SPICE. Benches search in the same
      order under a shared lock and the first publisher owns the snapshot;
      an invalid pair on this key blocks simulation and re-extraction.
      A pin that names no release version is refused before any lookup.
    """
    if not isinstance(pdk_commit, str):
        raise TypeError("pdk_commit must be a string (use 'unknown' for an unresolved revision)")
    if not isinstance(pdk_variant, str) or not pdk_variant.strip():
        raise TypeError(
            "pdk_variant must be a nonempty string (the resolved PDK variant, pdk.variant)"
        )
    if extraction_mode not in EXTRACTION_MODES:
        raise TypeError(
            f"extraction_mode must be one of {EXTRACTION_MODES}, not {extraction_mode!r}"
        )
    klt_version = ""
    if extraction_mode == EXTRACTION_MODE_GRAPH:
        klt_version = pinned_klt_version()
        if not klt_version:
            raise PostLayoutError(
                "graph-mode parasitics need a release klt pin "
                "(klayout-tools==<version>) in layout/requirements.txt; "
                "found none -- refusing to key a snapshot on an unidentified extractor"
            )

    # The default key `<id>-pdk` belongs to the PINNED variant and PINNED
    # revision. A snapshot is only reusable when its recorded provenance.pdk
    # matches both the variant and the caller's resolved open_pdks revision;
    # under a `PDK=<other>` or `--allow-pdk-mismatch` override the lookup
    # moves to a distinct key so committed pinned snapshots stay put and
    # unpinned runs never populate `<id>-pdk` for a later graded run.
    default_key = f"{layout_record_id}-pdk"
    key_parts = [default_key]
    if pinned_variant and pdk_variant != pinned_variant:
        key_parts.append(_snapshot_key_tag(pdk_variant))
    if pdk_commit and pinned_commit and pdk_commit != pinned_commit:
        key_parts.append(_snapshot_key_tag(pdk_commit))
    if extraction_mode == EXTRACTION_MODE_GRAPH:
        # The release version is path-safe as matched above (PEP 440 release
        # characters only), so it goes into the key verbatim: `-klt0.10.1-`.
        key_parts += [f"klt{klt_version}", extraction_mode]
    bound_key = "-".join(key_parts)

    local = local_snapshot_root / bound_key
    if extraction_mode == EXTRACTION_MODE_GRAPH:
        # Bench roots differ, so lock their common sim/ directory through
        # publication. A waiter scans only after the staged rename or cleanup.
        lock = os.open(SIM_DIR, os.O_RDONLY | os.O_DIRECTORY)
        try:
            fcntl.flock(lock, fcntl.LOCK_EX)
            candidates = set(SIM_DIR.glob(f"*/parasitics-snapshot/{bound_key}"))
            candidates.add(local)
            for candidate in sorted(candidates):
                if not _has_existing_snapshot_target(candidate):
                    continue
                try:
                    summary = json.loads((candidate / PEX_JSON_NAME).read_text())
                    _qualify_graph_snapshot(
                        summary, candidate / PEX_SPICE_NAME, gds, pdk_variant=pdk_variant,
                        pdk_commit=pdk_commit, klt_version=klt_version,
                    )
                except (OSError, ValueError, PostLayoutError) as exc:
                    raise PostLayoutError(
                        f"{candidate} is not a qualified graph snapshot: {exc}; "
                        "snapshots are append-only, refusing to extract over it"
                    ) from exc
                if candidate == local:
                    return candidate, summary, "local"
                return candidate, summary, f"reused:{candidate.relative_to(REPO_ROOT)}"

            _spice, summary = run_klt_pex_resistance_network(
                gds, local, top=PEX_TOP, pdk_variant=pdk_variant, pdk_root=pdk_root,
                klt_version=klt_version, pdk_commit=pdk_commit,
            )
            return local, summary, "extracted"
        finally:
            os.close(lock)

    if (local / PEX_SPICE_NAME).is_file() and (local / PEX_JSON_NAME).is_file():
        summary = json.loads((local / PEX_JSON_NAME).read_text())
        if _snapshot_pdk_matches(summary, pdk_variant, pdk_commit):
            return local, summary, "local"

    for candidate in sorted(SIM_DIR.glob(f"*/parasitics-snapshot/{bound_key}")):
        if (candidate / PEX_SPICE_NAME).is_file() and (candidate / PEX_JSON_NAME).is_file():
            summary = json.loads((candidate / PEX_JSON_NAME).read_text())
            if _snapshot_pdk_matches(summary, pdk_variant, pdk_commit):
                return candidate, summary, f"reused:{candidate.relative_to(REPO_ROOT)}"

    if _has_existing_snapshot_target(local):
        expected_pdk = f"{pdk_variant}@{pdk_commit}" if pdk_commit else pdk_variant
        raise PostLayoutError(
            f"{local} exists but does not match expected PDK provenance "
            f"({expected_pdk}); snapshots are append-only, refusing to extract over it"
        )
    _spice, summary = run_klt_extract_parasitics(
        gds, local, top=PEX_TOP, pdk_variant=pdk_variant, pdk_root=pdk_root
    )
    return local, summary, "extracted"


def build_extracted_body(
    cr,
    pdk,
    run_dir: Path,
    local_snapshot_root: Path,
    wrapped_schematic: str,
    layout_selection: LayoutSelection | None = None,
    extraction_mode: str = EXTRACTION_MODE_STAR,
) -> tuple[list[str], dict]:
    """Netlist the (unmodified) schematic testbench, then swap its
    `bandgap_core`/`error_amp` subckt definitions for the translated,
    extracted, parasitics-included routed layout. Returns (body, provenance).

    `layout_selection` is an already-resolved layout record: the shared
    runner passes what `require_layout_draws_injector()` checked for a bench
    that declares `requires_drawn_injector=True`, and the extraction and the
    provenance then use exactly that record, GDS and reference (issue #869).
    Without one `LATEST` is resolved here, as the benches with no record
    precondition have always done.

    `extraction_mode` selects the parasitics snapshot identity
    (`resolve_parasitics_snapshot`, issue #613); the mode, the extractor
    version and the per-net graph result are cited under
    `parasitics_snapshot` so a record states which extraction it measured.
    """
    if layout_selection is None:
        layout_selection = select_latest_layout(LAYOUT_BANDGAP_CORE_DIR)
    layout_record_id = layout_selection.record_id
    layout_record_dir = layout_selection.record_dir
    gds = layout_selection.gds
    gds_source = layout_selection.gds_source
    reference_source = layout_selection.reference_source
    pex_dir, pex_summary, pex_source = resolve_parasitics_snapshot(
        local_snapshot_root,
        gds,
        layout_record_id,
        pdk_variant=pdk.variant,
        pdk_root=str(pdk.root),
        pinned_variant=pdk.pin["variant"],
        pdk_commit=pdk.installed_commit,
        pinned_commit=pdk.pin["open_pdks_commit"],
        extraction_mode=extraction_mode,
    )
    spice_path = pex_dir / PEX_SPICE_NAME
    pex_text = spice_path.read_text()

    # Flavour gate (issue #621): score the RAW PDK-bound wrapper binding of
    # this very snapshot against the record's geometry-derived counts,
    # BEFORE translate_extracted_netlist rewrites any MOS card. Scoring
    # needs both flavour.json (issue #620 onward) and MOS wrapper cards.
    # Record why the gate could not run if either is absent.
    flavour_gate: dict = {"status": "not-gated"}
    flavour_path = layout_record_dir / "flavour.json"
    if flavour_path.is_file():
        try:
            flavour_expected = (json.loads(flavour_path.read_text()) or {}).get("expected")
        except json.JSONDecodeError as exc:
            raise PostLayoutError(
                f"layout record {layout_record_id}: flavour.json is not valid JSON: {exc}"
            ) from exc
        if isinstance(flavour_expected, dict) and bound_mos_wrapper_census(pex_text):
            flavour_gate = check_parasitics_mos_flavour(
                pex_text, flavour_expected, layout_record_id
            )
        else:
            flavour_gate = {
                "status": "not-gated",
                "reason": (
                    "snapshot carries no PDK-bound MOS wrapper cards "
                    "(legacy unbound extraction); no oxide-flavour evidence on this path"
                ),
            }
    else:
        flavour_gate = {
            "status": "not-gated",
            "reason": "record predates issue #620's flavour.json; no geometry-derived "
            "expectation to gate against",
        }

    translated, counts = translate_extracted_netlist(pex_text)

    expected = pex_summary.get("device_counts", {})
    expected_mos = expected.get("nfet", 0) + expected.get("pfet", 0)
    expected_pnp = expected.get("pnp", 0)
    expected_res = expected.get("res_high_po", 0)
    if (counts["mos"], counts["pnp"], counts["res"]) != (expected_mos, expected_pnp, expected_res):
        raise PostLayoutError(
            "translation coverage mismatch against the extraction's own device_counts: "
            f"translated mos={counts['mos']} pnp={counts['pnp']} res={counts['res']}, "
            f"extraction reports nfet+pfet={expected_mos} pnp={expected_pnp} res_high_po={expected_res} "
            "-- a device class this translator doesn't recognize may have been silently skipped"
        )

    core_block = extract_subckt_block(translated, PEX_TOP)
    core_port_order = parse_subckt_ports(core_block, PEX_TOP)
    wrapper = build_core_wrapper(core_subckt=PEX_TOP, core_port_order=core_port_order)

    testbench = REPO_ROOT / wrapped_schematic
    netlist = cr.netlist_with_xschem(testbench, run_dir, pdk)
    tb_body_text = "\n".join(cr.netlist_body(netlist))
    tb_body_text = strip_schematic_subckts(tb_body_text, SCHEMATIC_SUBCKTS_TO_REPLACE)

    body = (tb_body_text + "\n\n" + wrapper + "\n" + core_block + "\n").splitlines()

    lvs_status = layout_record_lvs_status(layout_record_dir, layout_record_id)
    parasitics_snapshot = {
        "spice": str(spice_path.relative_to(REPO_ROOT)),
        "json": str((pex_dir / PEX_JSON_NAME).relative_to(REPO_ROOT)),
        "source": pex_source,
        "extraction_mode": extraction_mode,
        "pex_spice_sha256": sha256_file(spice_path),
        "r_count": pex_summary.get("parasitics", {}).get("r_count"),
        "c_count": pex_summary.get("parasitics", {}).get("c_count"),
        "total_resistance_ohm": pex_summary.get("parasitics", {}).get("total_resistance_ohm"),
        "total_capacitance_ff": pex_summary.get("parasitics", {}).get("total_capacitance_ff"),
    }
    if extraction_mode == EXTRACTION_MODE_GRAPH:
        # Which extractor wrote it and which nets took the graph (issue #613):
        # the resolver has already refused a fallback on a resistor-leg net.
        parasitics_snapshot["klt_version"] = (pex_summary.get("provenance") or {}).get("klt_version")
        parasitics_snapshot["resistance_graph"] = (pex_summary.get("parasitics") or {}).get(
            "resistance_graph"
        )
    provenance = {
        "layout_record_id": layout_record_id,
        "layout_record": str((layout_record_dir / "record.md").relative_to(REPO_ROOT)),
        "layout_gds": str(gds.relative_to(REPO_ROOT)),
        "layout_gds_source": gds_source,
        "layout_reference": reference_source,
        "layout_lvs": lvs_status,
        "parasitics_snapshot": parasitics_snapshot,
        "mos_flavour_gate": flavour_gate,
        "device_translation_counts": counts,
        # The selected record's own combined LVS verdict (issue #621): null
        # only for records that predate lvs.combined.json.
        "lvs_mismatch_count_at_extraction": (lvs_status or {}).get("mismatch_count"),
        "core_port_order": list(core_port_order),  # as actually parsed from this run's own extraction header
    }
    return body, provenance
