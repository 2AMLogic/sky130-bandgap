# issue #956 probe netlists

`build_probes.py` rebuilds `netlist_injector.cir` (the low-gain core with the
stock December startup injector, `20261215-005818-7aa95ae9.spice`, the circuit
of the 45-corner injector record)
and `netlist_bare.cir` (the same core without it) from committed snapshots, with
the 3.30 V request header `sim/bin/batch_sim.py` writes, and copies
`sim/spiceinit` to `.spiceinit`. None of the three is committed (see
`.gitignore`). The decks name the pinned PDK install from `sim/pdk.json`
(`~/.ciel`, open_pdks `f6eeac7`) by its absolute path on the dispatch host;
substitute it if the PDK lives elsewhere. Each is one corner run, one at a
time:

```sh
python3 build_probes.py
ngspice -b ll_330_iq.cir
ngspice -b hh_330_iq.cir
ngspice -b tt_330_tap_load.cir
```

`*.ngspice.out` are the committed runs (ngspice-47 on Linux, 2027-01-02).
The comment in `hh_330_iq.cir` calls `hh` the smallest resistors. It is the
largest: `hh` draws 33.07 uA and `ll` 43.13 uA.
