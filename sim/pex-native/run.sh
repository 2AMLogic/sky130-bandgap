#!/usr/bin/env bash
# Native `klt pex` pilot on the pinned klt (issue #335). From a clean checkout:
#
#   sim/pex-native/run.sh [STAMP] [--critical-net NET]... [--distributed-rc] [--resistance-graph [--resistance-network]] [--allow-pdk-mismatch]
#
# Extracts the routed cell with the PINNED klt (uvx, never the host tool),
# refuses mismatched inputs, then runs `klt pex --measure-command`. The 15-corner
# fan-out goes to the batch fleet from inside measure_command.py; a failed
# submit fails this script -- it is never retried locally.
#
# Optional extraction-model flags (issue #541): --critical-net takes ONE net per
# flag (repeat the flag; klt never splits on commas, so `VB,VBQ` is one literal
# net name that matches nothing -- refused here) and --distributed-rc swaps the
# star parasitic model for a distributed ladder on the named nets. For graph
# resistance use --resistance-graph; add --resistance-network to write the
# reduced multi-terminal networks. Both klt pex steps receive the same flags
# so the graded and comparable netlists come
# from the same extraction, and are recorded in the record's inputs.json. With
# no flags the klt pex argv is exactly what it always was, plus the pinned PDK
# binding flags (issue #614): --pdk/--pdk-root resolve the same variant and
# open_pdks revision sim/pdk.json pins ($PDK/$PDK_ROOT override, enforced
# against SOURCES before creating the record unless --allow-pdk-mismatch is
# given), so device cards come out bound to their PDK subcircuits -- resistors
# as sky130_fd_pr__res_high_po with geometry and bulk (temperature-behaved,
# retiring the hand fixed-R rewrite), PNPs as the fixed macros, MOS as the
# flavour-keyed wrappers (see sim/bin/post_layout_spice.py's bound-dialect
# notes for the MOS class).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
# The klt pin comes from layout/requirements.txt, the layout flow's single
# source of truth, so a deliberate bump there reaches both `uvx --from` calls
# and the recorded `klt_pin` together (issue #776). It is read by
# layout_common.klt_requirements_pin(), the one reader the layout/bin harnesses
# share (issue #758; issue #778 retired this script's inline copy of it). That
# reader returns "" rather than exiting for a missing file or no active
# requirement, so the refusal stays here, ahead of `uvx` and the record
# directory, still naming the file.
KLT_PIN="$(python3 -I - "$ROOT" <<'PY'
import sys
from pathlib import Path

root = Path(sys.argv[1])
sys.path.insert(0, str(root / "layout" / "bin"))
import layout_common

requirements = root / "layout" / "requirements.txt"
if not requirements.is_file():
    print(f"refusing: {requirements} not found -- it must hold the klayout-tools pin "
          "both uvx calls and the record's klt_pin are taken from", file=sys.stderr)
    sys.exit(1)
pin = layout_common.klt_requirements_pin(root)
if not pin:
    print(f"refusing: no active klayout-tools requirement in {requirements} -- expected a "
          "non-comment line such as klayout-tools==0.10.0", file=sys.stderr)
    sys.exit(1)
print(pin)
PY
)"
if [[ $# -gt 0 && "$1" != --* ]]; then STAMP="$1"; shift; else
  STAMP="$(date -u +%Y%m%d-%H%M%S)-$(git -C "$ROOT" rev-parse --short HEAD)"; fi
CRITICAL_NETS=()
DISTRIBUTED_RC=0
RESISTANCE_GRAPH=0
RESISTANCE_NETWORK=0
ALLOW_PDK_MISMATCH=0
case "${PEX_NATIVE_ALLOW_PDK_MISMATCH:-}" in
  1|true|TRUE|yes|YES) ALLOW_PDK_MISMATCH=1 ;;
esac
while [[ $# -gt 0 ]]; do
  case "$1" in
    --critical-net)
      case "${2:-}" in
        *,*) echo "refusing: '$2' -- one net per --critical-net flag (klt does not split on \
commas; pass --critical-net VB --critical-net VBQ)" >&2; exit 1 ;;
        "")  echo "refusing: --critical-net needs a value" >&2; exit 1 ;;
      esac
      CRITICAL_NETS+=("$2"); shift 2 ;;
    --distributed-rc) DISTRIBUTED_RC=1; shift ;;
    --resistance-graph) RESISTANCE_GRAPH=1; shift ;;
    --resistance-network) RESISTANCE_NETWORK=1; shift ;;
    --allow-pdk-mismatch) ALLOW_PDK_MISMATCH=1; shift ;;
    *) echo "refusing: unknown argument '$1' (usage: run.sh [STAMP] [--critical-net NET]... [--distributed-rc] [--resistance-graph [--resistance-network]] [--allow-pdk-mismatch])" >&2; exit 1 ;;
  esac
done
[[ $DISTRIBUTED_RC -eq 1 && ${#CRITICAL_NETS[@]} -eq 0 ]] && \
  { echo "refusing: --distributed-rc requires at least one --critical-net NET" >&2; exit 1; }
if (( RESISTANCE_NETWORK && ! RESISTANCE_GRAPH )); then
  echo "refusing: --resistance-network requires --resistance-graph" >&2; exit 1
fi
if (( DISTRIBUTED_RC && RESISTANCE_GRAPH )); then
  echo "refusing: --distributed-rc is incompatible with --resistance-graph" >&2; exit 1
fi
EXTRACT_FLAGS=()
for net in "${CRITICAL_NETS[@]}"; do EXTRACT_FLAGS+=(--critical-net "$net"); done
[[ $DISTRIBUTED_RC -eq 1 ]] && EXTRACT_FLAGS+=(--distributed-rc)
(( RESISTANCE_GRAPH )) && EXTRACT_FLAGS+=(--resistance-graph)
(( RESISTANCE_NETWORK )) && EXTRACT_FLAGS+=(--resistance-network)
OUT="$ROOT/sim/pex-native/records/$STAMP"

[[ -e "$OUT" ]] && { echo "refusing: $OUT exists (records are append-only)" >&2; exit 1; }

# PDK model binding and revision gate (issue #614): resolve $PDK/$PDK_ROOT and
# verify SOURCES matches sim/pdk.json's open_pdks_commit before creating $OUT
# or invoking either extraction, matching sim_common.check_pdk_and_ngspice.
PDK_OUT="$(python3 -I - "$ROOT/sim/bin" "$ALLOW_PDK_MISMATCH" <<'PY'
import sys
sys.path.insert(0, sys.argv[1])
import sim_common

cr = sim_common.load_corner_run()
try:
    pdk = sim_common.check_pdk_and_ngspice(
        cr.load_pin(), sys.argv[2] == "1", require_ngspice=False
    )
except cr.HarnessError as exc:
    print(f"refusing: {exc}", file=sys.stderr)
    sys.exit(1)
print(pdk.variant)
print(pdk.root)
PY
)"
readarray -t PDK_LINES <<< "$PDK_OUT"
PDK_VARIANT="${PDK_LINES[0]}"
PDK_ROOT_PATH="${PDK_LINES[1]}"
EXTRACT_FLAGS+=(--pdk "$PDK_VARIANT" --pdk-root "$PDK_ROOT_PATH")

python3 -I "$ROOT/sim/pex-native/compose_reference.py" --check \
  || { echo "reference is stale: run sim/pex-native/compose_reference.py" >&2; exit 1; }

# Use the same manifest entry and digest check as the post-layout benches.
LAYOUT_OUT="$(python3 -I - "$ROOT/sim/bin" <<'PYTHON'
import json, sys
sys.path.insert(0, sys.argv[1])
import post_layout_common as plc

try:
    layout_id, _, gds, source = plc.resolve_latest_layout(plc.LAYOUT_BANDGAP_CORE_DIR)
except plc.PostLayoutError as exc:
    sys.exit(str(exc))
print(layout_id)
print(gds)
print(json.dumps(source))
PYTHON
)"
readarray -t LAYOUT_LINES <<< "$LAYOUT_OUT"
LAYOUT_ID="${LAYOUT_LINES[0]}"
GDS="${LAYOUT_LINES[1]}"
REF="$(python3 -I "$ROOT/sim/pex-native/check_inputs.py" reference --gds "$GDS")"
FLAVOUR="$ROOT/layout/bandgap-core/reports/$LAYOUT_ID/flavour.json"
# The raw MOS wrapper census is part of the resistance-graph gate: a missing
# flavour.json must not silently skip it (issue #903).
if (( RESISTANCE_GRAPH )) && [[ ! -f "$FLAVOUR" ]]; then
  echo "refusing: --resistance-graph needs the MOS wrapper census but layout record $LAYOUT_ID has no flavour.json ($FLAVOUR)" >&2
  exit 1
fi
mkdir -p "$(dirname "$OUT")"
mkdir "$OUT"

# 1. extract with the pin, then check reference/extracted comparability.
uvx --from "$KLT_PIN" klt pex --extract-only --deck sky130 --top bandgap_core_routed \
  --outdir "$OUT/extract" -o "$OUT/extracted.spice" --format json "${EXTRACT_FLAGS[@]}" "$GDS" \
  > "$OUT/extract-only.json" || [[ $? -eq 4 ]]
CHECK_INPUTS=(python3 -I "$ROOT/sim/pex-native/check_inputs.py" inputs --reference "$REF" --extracted "$OUT/extracted.spice")
if (( RESISTANCE_GRAPH )); then
  "${CHECK_INPUTS[@]}" --flavour "$FLAVOUR" > "$OUT/mos-flavour.json"
else
  "${CHECK_INPUTS[@]}"
fi

# Save the input hashes before deciding whether this extraction can be measured.
python3 -I - "$ROOT/scripts/ci" "$OUT" "$GDS" "$REF" "$KLT_PIN" "$LAYOUT_ID" "$DISTRIBUTED_RC" "$RESISTANCE_GRAPH" "$RESISTANCE_NETWORK" "$ALLOW_PDK_MISMATCH" "${LAYOUT_LINES[2]}" "${CRITICAL_NETS[@]}" <<'PY'
import json, sys
ci_dir, out, gds, ref, pin, layout, dist, graph, network, allow_mismatch, source_json, *nets = sys.argv[1:]
sys.path.insert(0, ci_dir)
from content_hash import sha256_file
record = {"klt_pin": pin, "layout_record": layout, "gds_sha256": sha256_file(gds), "reference_sha256": sha256_file(ref),
          "extracted_sha256": sha256_file(out + "/extracted.spice"),
          "delta_limits_sha256": sha256_file(out + "/../../delta-limits.json")}
source = json.loads(source_json)
if source["kind"] == "artifact-store":
    record["gds_source"] = {key: source[key] for key in ("manifest", "entry", "sha256")}
if nets or dist == "1" or graph == "1":
    record["extraction_flags"] = {"critical_nets": nets, "distributed_rc": dist == "1"}
if graph == "1":
    record["extraction_flags"]["resistance_graph"] = True
if network == "1":
    record["extraction_flags"]["resistance_network"] = True
if allow_mismatch == "1":
    record["allow_pdk_mismatch"] = True
with open(out + "/inputs.json", "w") as handle:
    json.dump(record, handle, indent=2, sort_keys=True)
PY

if (( RESISTANCE_NETWORK )); then
  python3 -I "$ROOT/sim/pex-native/check_inputs.py" network --report "$OUT/extract-only.json"
fi

# 2. native pex, command-measured. rc 0/3/4 all carry a report (3 = failed deltas).
export PEX_NATIVE_BACKEND=batch PEX_NATIVE_CAPACITY_WAIT_S=600
if [[ $ALLOW_PDK_MISMATCH -eq 1 ]]; then
  export PEX_NATIVE_ALLOW_PDK_MISMATCH=1
else
  unset PEX_NATIVE_ALLOW_PDK_MISMATCH
fi
set +e
uvx --from "$KLT_PIN" klt pex --deck sky130 --top bandgap_core_routed \
  --measure-command "python3 -I $ROOT/sim/pex-native/measure_command.py" \
  --reference-netlist "$REF" --measure-timeout-s 7200 \
  --outdir "$OUT/pex" -o "$OUT/pex-netlist.spice" --format json "${EXTRACT_FLAGS[@]}" "$GDS" \
  > "$OUT/pex-stdout.json" 2> "$OUT/pex-stderr.txt"
rc=$?
set -e
echo "$rc" > "$OUT/pex.rc"

[[ $rc -eq 0 || $rc -eq 3 ]] || { echo "klt pex exited $rc; see $OUT/pex-stderr.txt" >&2; exit "$rc"; }
