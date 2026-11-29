#!/usr/bin/env bash
# layout/bin/run-bandgap-routed-flow.sh -- issue #62's routed-layout flow:
# generate the matched device groups at their real schematic counts, place
# them, draw real inter-block routing and top-level pins via
# `klt gen-compose`'s connectivity[]/pins[], then run `klt drc`, `klt extract`
# and `klt lvs` against the xschem-derived reference netlist and fail the
# flow on any non-clean gated result.
#
# Mirrors the evidence-record convention of run-bandgap-floorplan-flow.sh,
# the #15 placement-only DRC flow this one supersedes, removed in #217 (#215)
# -- its one historical record is left in place as append-only evidence, and
# this flow writes new records alongside it.
#
# Usage:
#   layout/bin/setup-venv.sh          # once, or after bumping requirements.txt
#   layout/bin/run-bandgap-routed-flow.sh
#
# Raw outputs (GDS, .gen.json, extract/LVS payloads, renders) are staged in the
# git-ignored layout/bandgap-core/staging/<record-id>/ and stored in the fleet
# artifact store (manifests/artifacts/layout-bandgap-core-<record-id>.manifest.json,
# issue #426); the summary files below are committed under reports/<record-id>/
# and therefore excluded from the store and its manifest -- rule 4 of
# scripts/ci/check_artifact_manifests.py forbids storing bytes that are also
# committed (issue #657). Needs $KLT_ARTIFACT_BROKER and a `klt` with
# `artifact put` on PATH; without them the flow exits before writing anything
# (no local fallback). `reports/LATEST` is no longer updated.
#
# Requires: layout/.venv (see setup-venv.sh) and a resolvable sky130A PDK
# install (same pin as sim/pdk.json; `ciel enable --pdk-family sky130 <sha>`).
#
# Gate (the script's exit status): DRC clean, composed area within the
# < 0.08 mm^2 (DR-007) budget *at the real ladder count* (2 legs x 49
# coarse + 2 legs x 20 fine units -- `N_R2_COARSE`/`N_R2_TRIM_UNITS` in
# layout/bin/layout_common.py), every expected device class
# (`pnp`/`nfet`/`pfet`/`res_high_po`) present in the extracted netlist, and
# a non-zero promoted `pin_count`; plus, since issue #620: every MOS finger
# bound to its 5 V thick-oxide wrapper in a raw PDK-bound extraction, zero
# applicable HV violations from the pinned PDK's FEOL-enabled source deck
# (negative enclosure control included), and the supply/tie ERC gate
# passing on the exact composed GDS. `klt lvs` is recorded but NOT gated:
# it has not been blocked upstream since `MCC` was drawn as the `amp_cc`
# block (layout/generator-notes.md#mcc-mim-infeasible-note) -- `lvs_clean`
# is simply not wired into the exit status, so a budget-only regression
# stays distinguishable from an LVS regression at a glance. See
# `flow_gate`'s docstring in layout/bin/gen_bandgap_routed.py and the
# generated record.md for the recorded verdict.
set -euo pipefail

LAYOUT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
REPO_ROOT="$(cd "$LAYOUT_DIR/.." && pwd)"
CELL_DIR="$LAYOUT_DIR/bandgap-core"
KLT="$LAYOUT_DIR/.venv/bin/klt"
PDK_VARIANT=sky130A

# Fail closed before creating any directory (issue #426).
python3 "$LAYOUT_DIR/bin/publish_layout_evidence.py" check || exit 1

if [[ ! -x "$KLT" ]]; then
  echo "run-bandgap-routed-flow.sh: $KLT not found -- run layout/bin/setup-venv.sh first" >&2
  exit 1
fi

if ! "$KLT" pdk find --pdk "$PDK_VARIANT" >/dev/null; then
  echo "run-bandgap-routed-flow.sh: no resolvable $PDK_VARIANT PDK -- see sim/pdk.json for the pin" >&2
  exit 1
fi

TS_UTC="$(date -u +%Y%m%d-%H%M%S)"
SHORT_SHA="$(git -C "$REPO_ROOT" rev-parse --short HEAD)"
RECORD_ID="${TS_UTC}-${SHORT_SHA}"
OUT_DIR="$CELL_DIR/staging/$RECORD_ID"
SUMMARY_DIR="$CELL_DIR/reports/$RECORD_ID"
mkdir -p "$OUT_DIR"
echo "run-bandgap-routed-flow.sh: record $RECORD_ID -> $OUT_DIR"

set +e
python3 "$LAYOUT_DIR/bin/gen_bandgap_routed.py" \
  --out-dir "$OUT_DIR" --record-id "$RECORD_ID" --repo-root "$REPO_ROOT" \
  --klt "$KLT" --pdk-variant "$PDK_VARIANT" \
  --reference "$CELL_DIR/reference.spice"
STATUS=$?
set -e

# Summary files: copied verbatim into the committed reports/<record-id>/ after
# publish, so they are excluded from the artifact store and its manifest (the
# single list drives both the --exclude passes and the copy loop, issue #657).
SUMMARY_FILES=(record.md drc.json extract.json lvs.json lvs.combined.json
               met2-drc.json hv-drc.json flavour.json amp-terminal-census.json erc.json
               erc.negative-control.json erc-verdict.json nwell-boxes.json)
EXCLUDE_ARGS=()
for f in "${SUMMARY_FILES[@]}"; do
  EXCLUDE_ARGS+=(--exclude "$f")
done

# Store the raw outputs, then commit only the summary. A publish failure
# leaves the staged files in place and nothing under reports/.
python3 "$LAYOUT_DIR/bin/publish_layout_evidence.py" publish "$OUT_DIR" \
  --bench layout-bandgap-core --run-id "$RECORD_ID" "${EXCLUDE_ARGS[@]}" || exit 1

mkdir -p "$SUMMARY_DIR"
for f in "${SUMMARY_FILES[@]}"; do
  [[ -f "$OUT_DIR/$f" ]] && cp "$OUT_DIR/$f" "$SUMMARY_DIR/$f"
done

echo "run-bandgap-routed-flow.sh: done (exit $STATUS). See $SUMMARY_DIR/record.md"
exit "$STATUS"
