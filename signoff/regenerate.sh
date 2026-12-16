#!/usr/bin/env bash
# Regenerate signoff/signoff-report.json -- the committed `klt signoff
# --manifest` tier-verdict report this repo treats as the verdict of record
# for its T1 checklist state (issue #282).
#
# Run from the repo root, in this order (stage the inputs, regenerate, then
# stage the generated files and commit them together with the inputs):
#     git add sim/<bench>/records/<record>.json sim/<bench>/netlist-snapshots/<snapshot>.spice
#     ./signoff/regenerate.sh
#     git add signoff/ sim/signoff-envelopes/
#     git commit
#
# Stage the item-5 inputs BEFORE running this script (issue #941): every
# new or changed corner record (sim/<bench>/records/*.json) and the netlist
# snapshot it references (sim/<bench>/netlist-snapshots/*.spice). Step 1c
# re-mints the item-5 envelopes from the newest records in the working
# tree, but step 2's `klt signoff` judges each citation's input by the git
# index (klayout-tools#5857): an input the index does not track grades
# `citation.input_verified: null` even while the file sits on disk, so the
# index must hold the same input bytes the envelopes pin. The local
# freshness check passes either way; CI's `signoff` job then fails the
# byte-compare with `T1 item 5: same verdict, citation drifted`. If it
# does, check the index, stage the intended inputs and run this script
# again. Full order and why: signoff/README.md, "Regenerating the evidence
# record".
#
# Grader distribution discipline (load-bearing, see signoff/README.md
# "Grader distribution discipline"): this script grades with a throwaway
# venv + the *pip registry wheel* of the pinned klayout-tools version, NOT
# whatever `klt` happens to already be on PATH. A `uv tool install
# git+https://github.com/2AMLogic/klayout-tools` snapshot or a full-checkout
# install under the same version string can grade this checklist
# differently -- observed live across the fleet for 0.5.0 (an 11-item-era
# full-repo install under the name "0.5.0" vs. the v0.5.0 tag snapshot whose
# bundled checklist predates item 11 entirely, klayout-tools#2216).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

# The pinned grader version and the released-wheel identity assertion have a
# single source of truth, shared with the CI `signoff` job:
# scripts/ci/check_signoff_freshness.py.
KLT_VERSION="$(python3 scripts/ci/check_signoff_freshness.py --print-version)"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

# 1. Refresh the generic-evidence wrapper's pinned hash of the aggregated
#    characterization report (T1 item 8 cites this wrapper; its pin is a
#    pure derivation from the report it wraps, so refreshing is mechanical).
CHAR_HASH="$(sha256sum design/block-characterization-report.md | cut -d' ' -f1)"
python3 - "$CHAR_HASH" <<'EOF'
import json
import pathlib
import sys

hash_hex = sys.argv[1]
envelope_path = pathlib.Path("signoff/evidence/characterization.generic.json")
envelope = json.loads(envelope_path.read_text())
envelope["provenance"]["input"]["content_hash"] = f"sha256:{hash_hex}"
envelope_path.write_text(json.dumps(envelope, indent=2) + "\n")

manifest_path = pathlib.Path("signoff/block-manifest.json")
manifest = json.loads(manifest_path.read_text())
manifest["evidence"]["8"]["content_hash"] = f"sha256:{hash_hex}"
manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
EOF

# 1b. Rebuild the artifact-anchored attestations for T1 items 1, 2, 9 and 10
#     (signoff/attest/*, plus their manifest and pinned-inputs entries) from
#     the tree: every inventory hash, the envelopes that pin the inventories,
#     and the manifest pins are pure derivations of committed files. Item 1's
#     derived netlists must already be fresh against their schematics --
#     refresh them with scripts/ci/design_netlists.py --write (needs xschem
#     3.4.7 and the pinned PDK) before running this.
python3 scripts/ci/design_netlists.py --check-lock
python3 scripts/ci/attest_inventories.py --write

# 1c. Re-mint the T1 item-5 `klt sim` envelopes (sim/signoff-envelopes/*) from
#     the newest multi-point corner records, plus item 5's manifest citations,
#     `spec_rows."5"` and pinned-inputs entries (issue #434). Pure derivation
#     from the records and netlist snapshots in the working tree; no
#     simulation. Step 2 grades their inputs by the git index, so those files
#     must already be staged -- see the header (issue #941).
python3 sim/signoff-envelopes/emit_klt_sim_envelopes.py --write

# 2. Grade the block manifest with the pinned registry wheel. Exit code 3 is
#    `klt signoff`'s documented "ran successfully, but at least one T1 item
#    is unmet" -- expected for this block today -- so only the other exit
#    codes (1 = bad manifest/unparseable doc, 2 = usage error) are failures.
#    The grader judges each citation's input by the git index, not the
#    working tree (klayout-tools#5857): an unstaged item-5 input grades
#    `input_verified: null` here and `true` once committed, see the header.
python3 -m venv "$WORK/venv"
"$WORK/venv/bin/pip" install --quiet "klayout-tools==$KLT_VERSION"

# The *identity* of the grading build matters as much as its version string
# -- see the module docstring above. The released registry wheel reports the
# git tag it was built from; assert it before trusting anything it grades.
python3 scripts/ci/check_signoff_freshness.py --assert-grader "$WORK/venv/bin/klt"

set +e
"$WORK/venv/bin/klt" signoff \
    --manifest signoff/block-manifest.json \
    --format json > signoff/signoff-report.json
SIGNOFF_RC=$?
set -e
if [ "$SIGNOFF_RC" -ne 0 ] && [ "$SIGNOFF_RC" -ne 3 ]; then
    echo "FATAL: klt signoff exited $SIGNOFF_RC (not a rendered tier report)" >&2
    exit "$SIGNOFF_RC"
fi

# 3. Re-verify every manifest pin against the artifact it describes. `klt
#    signoff` never opens those artifacts (it compares the pin against the
#    hash the cited envelope recorded, so `citation.input_verified` is null
#    on every row) -- so a pin can keep grading `met` while the committed
#    artifact behind it has moved on. Catch that here, at the desk, rather
#    than in CI. See scripts/ci/check_signoff_pins.py (issue #292).
python3 scripts/ci/check_signoff_pins.py

python3 - "$KLT_VERSION" <<'EOF'
import json
import sys

report = json.load(open("signoff/signoff-report.json"))
print(f"graded with klayout-tools=={sys.argv[1]} (PyPI registry wheel)")
print(f"{report['block']}: kind={report['kind']} tier={report['tier']} "
      f"T1 {report['t1_met_count']}/{report['t1_item_count']} items met")
for item in report["items"]:
    if item["tier"] == "T1":
        marker = "MET  " if item["status"] == "met" else "UNMET"
        print(f"  [{marker}] #{item['id']:<2} {item['title']}"
              f"{'' if item['status'] == 'met' else ' -- ' + str(item['reason'])}")
EOF
