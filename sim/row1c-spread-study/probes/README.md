# issue #956 probe netlists

`build_probes.py` rebuilds `netlist_injector.cir` (the low-gain core with the
stock November startup injector, the circuit of the 45-corner injector record)
and `netlist_bare.cir` (the same core without it) from committed snapshots, with
the 3.30 V request header `sim/bin/batch_sim.py` writes. Neither is committed
(see `.gitignore`); `.spiceinit` is a copy of `sim/spiceinit`.

```sh
python3 build_probes.py
```
