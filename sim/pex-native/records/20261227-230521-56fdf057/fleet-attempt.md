# Supply sweep attempt, 2026-12-27: no result

`attribute_nets.py sweep --processes tt --supplies 2.97,3.30,3.63 --variants
full,no:R1_links,no:R2_links,no:legpins,no:rails,no:rest` (21 requests, batch
backend, 600 s capacity wait).

20 requests exited 1 without launching: the fleet's shared caps
(`BATCH_MAX_CONCURRENT_INSTANCES=50`, `BATCH_MAX_VCPU=640`) were full. One
(`no:legpins` at 3.63 V) returned a report, which is not a comparison on its
own and is not recorded. Nothing was run locally in its place. The group
attribution at 2.97 V and 3.63 V is therefore **not measured**.
