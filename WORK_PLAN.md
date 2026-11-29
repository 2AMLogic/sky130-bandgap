# Work Plan

<!-- guide:plan-body:start -->
_Generated: 2026-11-29T04:22:03Z (snapshot; compare against live labels)_
## Operator Attention: Merge-Risk-Hold Pileup

Judge-approved PRs under a hold (`loom:blocked` or `loom:operator`) — only a human merge decision is missing.

- **#715**: chore: resync installed Loom surfaces *(held)*

## Very Important

`loom:very-important` (one counts per workspace); every stage takes these first.

- **#621**: Re-extract and rerun the seven post-layout benches on the verified thick-oxide GDS *(held)*

## Important

`loom:important`; taken before unlabelled work.

- **#306**: Reduce the startup injector's supply-dependent GDRV load so PSRR clears DR-006's 60 dB floor (design cause confirmed by #300) *(held)*
- **#315**: Complete #306's circuit fix (startup injector PSRR) and the post-fix layout cycle *(held)*
- **#368**: Design a state-dependent startup-injector reference-stack element that clears the 60 dB PSRR floor at ff/125/3.63 and sf/27/2.97 *(held)*
- **#435**: T1 item 6 (Monte Carlo): mint a sufficiently sized untrimmed-Vref klt yield campaign with a declared negative control *(held)*
- **#444**: monte-carlo-untrimmed: real-fleet smoke run of --backend batch (AC4 of #437) *(held)*
- **#750**: CI's `pull_request: labeled` trigger restarts the full run on every Loom label change, starving the Judge CI gate

## Ready

Human-approved issues (`loom:issue`) ready for implementation — excluding held (`loom:blocked`/`loom:operator`/`loom:frozen`), `loom:building`, and issues closed by an open `loom:pr` PR (listed under Approved).

- **#750**: CI's `pull_request: labeled` trigger restarts the full run on every Loom label change, starving the Judge CI gate

## In Progress

Issues currently being built (`loom:building`).

- **#717**: Share the duplicated dry_run, explore, and load_base_body blocks in injector_common.py
- **#725**: Share the render_record `## Checks` + footer boilerplate still private to the non-MC bench runners
- **#730**: Remove hardcoded record artifacts and unconditional prose from sim/monte-carlo-untrimmed/qualify_dr005.py
- **#731**: routed_record.py renders the flavour table from its own copy of the polarity-to-wrapper mapping
- **#732**: test_klt_generated_deck_matches_the_local_deck fails on dispatch hosts running klt 0.9.3.dev (repo pins 0.8.0)
- **#740**: Carry the superseded record ID into both untrimmed DR-005 qualification outputs
- **#741**: Make untrimmed DR-005 coverage and determination text reflect the computed verdict
- **#746**: Deduplicate single-corner probe execution and private coupling between sim/pex-native/attribute_delta.py and geometry_probe.py
- **#758**: Deduplicate klt_pin reader and _require() across measure_combine_devices_determinism.py and measure_fixed_offset_variants.py
- **#759**: Lift duplicated SeedWording, SharedHelpers, and BatchRequests assertions into sim/tests/mc_batch_shared.py
- **#760**: Deduplicate offline replay_main(), FAKE_PDK, and check_map/detail_map across three sim/tests/ narrative suites
- **#770**: signoff/ content-hash pins cannot text-merge: any two PRs touching sim/bin/** serialize (3 conflict cycles on PR #733)
- **#781**: Break gen_bandgap_routed <-> routed_record import cycle and move record-only prose/helpers out of gen_bandgap_routed.py

## PRs Awaiting Review

PRs waiting on Judge (`loom:review-requested`).

- **#509**: sim: record level-flag injector fails startup-stability standing current; latched revision loses eviction (DR-022)
- **#718**: refactor: dedupe dry_run/explore/load_base_body into injector_common *(held)*
- **#736**: refactor(sim): share the append-only record footer via sim_common.append_only_notice()

## Approved (Awaiting Merge)

PRs that passed review and are queued for Champion auto-merge (`loom:pr`).

- **#715**: chore: resync installed Loom surfaces *(held)*
- **#734**: refactor(layout): render flavour table from HVI_MOS_MODELS
- **#737**: fix(sim): skip klt deck-fidelity test when host klt differs from pin
- **#744**: feat: carry --supersedes into untrimmed DR-005 qualification outputs
- **#749**: fix(sim): hash the sample file qualify_dr005.py reads and thread --supersedes
- **#761**: fix(sim): name sanity/evidence verdicts in DR-005 determination
- **#762**: refactor(sim): extract the offline replay_main() harness to sim/tests/replay_shared.py
- **#763**: refactor(sim): lift duplicated MC batch test fixtures and assertions into mc_batch_shared
- **#764**: refactor(sim): share one single-corner probe helper between attribute_delta and geometry_probe
- **#766**: refactor(layout): dedupe klt_pin reader and _require() guard into layout_common
- **#772**: docs(signoff): add a recipe for resolving content-hash pin conflicts

## Proposed

Issues carrying `loom:curated`.

- **#306**: Reduce the startup injector's supply-dependent GDRV load so PSRR clears DR-006's 60 dB floor (design cause confirmed by #300) *(curated)* *(held)*
- **#315**: Complete #306's circuit fix (startup injector PSRR) and the post-fix layout cycle *(curated)* *(held)*
- **#368**: Design a state-dependent startup-injector reference-stack element that clears the 60 dB PSRR floor at ff/125/3.63 and sf/27/2.97 *(curated)* *(held)*
- **#370**: Re-qualify reference records under open_pdks f6eeac7 (follow-up to #369) *(curated)* *(held)*
- **#432**: Follow-on from PR #431: first live routed-flow run with artifact broker *(curated)* *(held)*
- **#435**: T1 item 6 (Monte Carlo): mint a sufficiently sized untrimmed-Vref klt yield campaign with a declared negative control *(curated)* *(held)*
- **#444**: monte-carlo-untrimmed: real-fleet smoke run of --backend batch (AC4 of #437) *(curated)* *(held)*
- **#615**: T1 item 5 rows 3a/3b: schematic-level study of which temperature-coefficient correction fits the remaining area (the roadmap's "question first") *(curated)* *(held)*
- **#621**: Re-extract and rerun the seven post-layout benches on the verified thick-oxide GDS *(curated)* *(held)*
- **#725**: Share the render_record `## Checks` + footer boilerplate still private to the non-MC bench runners *(curated)*
- **#728**: matching-plan Section 6 and the routed-flow header still state the superseded 50,000 um^2 area budget *(curated)*
- **#730**: Remove hardcoded record artifacts and unconditional prose from sim/monte-carlo-untrimmed/qualify_dr005.py *(curated)*
- **#731**: routed_record.py renders the flavour table from its own copy of the polarity-to-wrapper mapping *(curated)*
- **#732**: test_klt_generated_deck_matches_the_local_deck fails on dispatch hosts running klt 0.9.3.dev (repo pins 0.8.0) *(curated)*
- **#740**: Carry the superseded record ID into both untrimmed DR-005 qualification outputs *(curated)*
- **#741**: Make untrimmed DR-005 coverage and determination text reflect the computed verdict *(curated)*
- **#750**: CI's `pull_request: labeled` trigger restarts the full run on every Loom label change, starving the Judge CI gate *(curated)*
- **#770**: signoff/ content-hash pins cannot text-merge: any two PRs touching sim/bin/** serialize (3 conflict cycles on PR #733) *(curated)*
- **#777**: measure_mim_overlay_feasibility.py: summary row and ## Consequence follow the any(...) flag, so a one-net probe still reads "plates can be wired" *(curated)*

## Proposed (Architect / Hermit)

- **#645**: Remove repeated direct-elbow attempts from the met1 detour search *(hermit)* *(held)*
- **#693**: Remove the redundant resistor rewrite from the native PEX measurement hook *(hermit)* *(held)*
- **#700**: Retire the unusable --n-r2 override in the chained trim runner *(hermit)* *(held)*

## Epics

_None._

## Backlog Balance

| Bucket | Count |
|------|-------|
| Operator merge-risk holds | 1 |
| Very important | 1 |
| Important | 6 |
| Ready (`loom:issue`, net of holds/building/merge-pending) | 1 |
| In Progress (`loom:building`) | 13 |
| PRs awaiting review | 3 |
| Approved PRs awaiting merge | 11 |
| Curated | 19 |
| Architect / Hermit proposals | 3 |
| Active epics | 0 |
<!-- guide:plan-body:end -->
