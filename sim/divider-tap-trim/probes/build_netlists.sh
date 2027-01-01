#!/bin/sh
# Rebuild the probe netlists: the committed renull-divider key-corner snapshot
# with the 3.30 V request header sim/bin/batch_sim.py writes, at five values of
# the core's own fine-trim count n_r2_trim (fine R2 units added to each leg).
set -eu
cd "$(dirname "$0")"
SNAP=../../tc-curvature-candidates/netlist-snapshots/20270101-150248-38428088-renull-divider-output-voltage-tc-key-corners.spice
for k in -7 -1 0 1 7; do
  {
    echo "* probe rebuild of the renull-divider 3.30 V request netlist, n_r2_trim=$k"
    echo ".param vsup=3.3"
    echo ".option wnflag=1"
    echo ".option reltol=1e-6"
    echo ".option vntol=1e-9"
    echo ".option abstol=1e-15"
    sed '$d' "$SNAP" | sed "s/^\.param n_r2_trim=0\$/.param n_r2_trim=$k/"
  } > "netlist_k$k.cir"
  grep -c "^\.param n_r2_trim=$k\$" "netlist_k$k.cir" > /dev/null
done
sha256sum netlist_k*.cir
