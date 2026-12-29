#!/bin/sh
set -eu
cd "$(dirname "$0")"
{
  echo "* probe rebuild of the mixed-r1 2.97 V request netlist; the header is sim/bin/batch_sim.py netlist_text()"
  echo ".param vsup=2.97"
  echo ".option wnflag=1"
  echo ".option reltol=1e-6"
  echo ".option vntol=1e-9"
  echo ".option abstol=1e-15"
  sed '$d' ../../netlist-snapshots/20261219-223436-efe6d058-mixed-r1-output-voltage-tc.spice
} > netlist.cir
sha256sum netlist.cir
