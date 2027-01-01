#!/bin/sh
set -eu
cd "$(dirname "$0")"
{
  echo "* probe rebuild of the renull-divider 3.30 V request netlist; the header is sim/bin/batch_sim.py netlist_text()"
  echo ".param vsup=3.3"
  echo ".option wnflag=1"
  echo ".option reltol=1e-6"
  echo ".option vntol=1e-9"
  echo ".option abstol=1e-15"
  sed '$d' ../../netlist-snapshots/20270101-150248-38428088-renull-divider-output-voltage-tc-key-corners.spice
} > netlist.cir
sha256sum netlist.cir
# the same netlist without the variant's solver seed, for tt_330_no_seed.cir
grep -v '^\.nodeset v(VCORE)' netlist.cir > netlist_no_seed.cir
sha256sum netlist_no_seed.cir
