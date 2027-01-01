# Work Log

Merged PRs and closed issues recorded by Guide. Initial history covers the
30-day window beginning 2026-09-07; earlier history remains in GitHub.

## Archives

- [2026-10](work_log/WORK_LOG_2026-10.md)
- [2026-09](work_log/WORK_LOG_2026-09.md)

## Entries

### 2027-01-01

- **PR #1032**: TC screen: renull-divider passes the pinned 45-corner bench at schematic level
- **PR #1028**: Sort the native PEX injector net group once
- **PR #1027**: refactor(sim): reuse rendered netlists for extracted trim digests
- **Issue #1029** (closed): TC screen: re-null K = R2/R1 at the core's zero-slope point and scale the output to 1.20 V with a same-flavor divider
- **Issue #1022** (closed): Compute the native PEX injector net group with one sort
- **Issue #1019** (closed): Remove redundant netlist reads from extracted trim request generation

### 2026-12-30

- **PR #1021**: sim/pex-native: remove the stale generated-reference preflight
- **PR #1020**: Remove the test-only reference_states_injector wrapper
- **PR #1018**: sim: move ngspice measurement parsing into sim_common (#1016)
- **PR #1015**: sim: post-layout fine-trim steps on the extracted chain (DR-002 LSB fails)
- **Issue #987** (closed): Remove the stale generated-reference preflight from native PEX
- **Issue #1012** (closed): Remove the test-only reference_states_injector wrapper
- **Issue #1016** (closed): Move ngspice measurement parsing into sim_common and remove the lazy runner call
- **Issue #1010** (closed): Measure the fine-trim steps on the extracted layout

### 2026-12-29

- **PR #1013**: chore(loom): resync installed Loom to v0.20.203
- **PR #1008**: docs: decline use of this reference on 1.8 V supplies
- **PR #1007**: chore(loom): resync installed Loom to v0.20.200
- **PR #1006**: chore(loom): resync installed Loom to v0.20.199
- **Issue #1000** (closed): Consumer need: a voltage reference that runs from 1.8 V, or a recorded decline

### 2026-12-28

- **PR #1005**: docs: state the DC load VREF may drive (600 kΩ is supported, schematic level)
- **PR #1004**: docs: publish the current post-layout vref and retire the superseded 1.00 V record
- **Issue #1001** (closed): Consumer need: state the DC load vref may drive (no output-load row)
- **Issue #1002** (closed): Publish the current post-layout vref (docs still cite a superseded 1.00 V record and call its cause open)
- **PR #998**: chore(loom): resync installed Loom to v0.20.196
- **PR #996**: pex-native: share the resistor-leg network rule with post-layout extraction
- **PR #997**: refactor(sim): share staged snapshot publication across post-layout extractors
- **PR #993**: pex-native: attribute the graph-mode residual to the resistor-chain interconnect (#990)
- **Issue #995** (closed): Share the resistor-leg network check between native PEX and post-layout extraction
- **Issue #994** (closed): Share atomic snapshot publication across the two post-layout extractors
- **Issue #990** (closed): Row 1b / item 7: isolate the interconnect contributions to the +17 mV VREF offset and iterate once

### 2026-12-27

- **PR #991**: Re-extract with graph-derived net resistance on klt 0.10.1 and re-measure items 5 and 7 (#613)
- **PR #988**: Bump Repo Skills 0.29.29 -> 0.31.2
- **Issue #613** (closed): T1 item 7 and item 5 row 1b: re-extract with graph-derived net resistance once klt writes it, then re-run pex-native and the post-layout benches

### 2026-12-26

- **PR #985**: chore(loom): resync installed Loom to v0.20.187
- **PR #984**: chore(loom): resync installed Loom to v0.20.186

### 2026-12-25

- **PR #983**: chore(loom): resync installed Loom to v0.20.184
- **PR #981**: refactor(sim): retire the unbound startup snapshot replay
- **PR #980**: docs: refresh ROADMAP.md to the 9-of-11 signoff report and the open work
- **Issue #976** (closed): Remove the unreachable klt-0.5.0 startup replay from post-layout snapshot lookup
- **Issue #979** (closed): Refresh docs/ROADMAP.md: its Now items are all closed and its T1 count and failing rows are out of date

### 2026-12-24

- **PR #977**: chore(loom): resync installed Loom to v0.20.176

### 2026-12-23

- **Issue #974** (closed): Post-layout Vref reads 2.6–3.5 V on every corner of the #670 runs: rule out an extraction or harness fault

### 2026-12-22

- **PR #972**: refactor(sim): require PDK variant in post-layout snapshot lookup
- **Issue #967** (closed): Require the resolved PDK variant in post-layout snapshot lookup
- **PR #970**: chore(loom): resync installed Loom to v0.20.165
- **PR #966**: Bump Repo Skills 0.29.20 -> 0.29.29
- **PR #969**: chore(loom): resync installed Loom to v0.20.164

### 2026-12-20

- **PR #965**: refactor(sim): require the extracted port order in build_core_wrapper
- **Issue #962** (closed): Require the extracted port order when building XCORE wrappers
- **PR #963**: feat(sim): qualify the mixed-r1 TC sweep sample by sample and check the xhigh-poly resistor TC
- **PR #961**: feat(sim): derive the DR-005 row 1c failure diagnosis from committed evidence
- **Issue #958** (closed): Qualify mixed-r1 TC compensation: resolve invalid sweep operating points and verify resistor TC
- **PR #957**: feat(sim): screen three TC-correction candidates at 45 corners
- **Issue #615** (closed): T1 item 5 rows 3a/3b: schematic-level study of which temperature-coefficient correction fits the remaining area (the roadmap's "question first")

### 2026-12-19

- **PR #955**: docs(spec): finish DR-021 on the yield-campaign Monte Carlo evidence
- **PR #953**: feat: mint a sized yield campaign with a negative control
- **Issue #370** (closed): Re-qualify reference records under open_pdks f6eeac7 (follow-up to #369)
- **Issue #435** (closed): T1 item 6 (Monte Carlo): mint a sufficiently sized untrimmed-Vref klt yield campaign with a declared negative control
- **PR #925**: docs(sim): record the smoke run's original fleet launch job IDs
- **Issue #444** (closed): monte-carlo-untrimmed: real-fleet smoke run of --backend batch (AC4 of #437)

### 2026-12-18

- **PR #951**: refactor(sim): require PDK revision in post-layout snapshot lookup
- **Issue #938** (closed): Require the resolved PDK revision for post-layout snapshot lookup

### 2026-12-16

- **PR #950**: Bump Repo Skills 0.27.8 -> 0.29.20
- **PR #949**: chore(loom): resync installed Loom to v0.20.144
- **PR #947**: refactor: select post-layout testbench from the experiment manifest
- **PR #946**: fix(sim): read each DR-005 corner file once for draws and digest
- **Issue #942** (closed): Use the experiment manifest for post-layout testbench selection
- **Issue #944** (closed): Read Monte Carlo corner evidence once for DR-005 qualification
- **PR #943**: docs: document staging item-5 inputs before signoff regeneration
- **PR #939**: feat(sim): post-layout benches on the revision-4 parasitics extraction
- **PR #921**: chore(loom): resync installed Loom to v0.20.136
- **Issue #941** (closed): signoff/regenerate.sh produces a stale report when its new records are not yet in the git index
- **Issue #306** (closed): Reduce the startup injector's supply-dependent GDRV load so PSRR clears DR-006's 60 dB floor (design cause confirmed by #300)
- **Issue #315** (closed): Complete #306's circuit fix (startup injector PSRR) and the post-fix layout cycle

### 2026-12-15

- **PR #936**: refactor: route four batch report decoders through corner_values
- **PR #935**: fix(layout): recover resistor devices in the combined LVS compare
- **PR #934**: refactor(sim): share the append-only record-path guard across CLIs
- **PR #931**: feat(layout): record the eleven-device cell and its post-layout PSRR evidence
- **PR #929**: feat(layout): give the startup-injector cluster its own placement gap
- **PR #928**: fix(layout): fold R1 into row 1 to fit the 0.10.0 resistor unit
- **PR #926**: feat(layout): draw the eleven-device level-flag startup injector in the composed cell
- **PR #927**: refactor: drop test-only post-layout injector lookup wrapper
- **PR #922**: feat: land the level-flag startup injector with 45/45 PSRR
- **Issue #933** (closed): Decode klt batch corner measurements in one place
- **Issue #932** (closed): Share the append-only simulation record path checks across CLI runners
- **Issue #924** (closed): layout: composed cell exceeds DR-007's area budget at klayout-tools 0.10.0 (within_budget fails on the committed block table)
- **Issue #923** (closed): Remove the test-only post-layout injector lookup wrapper

### 2026-12-14

- **PR #920**: refactor(sim): use shared sha256_file helper in native PEX runner
- **PR #918**: sim: pack a Monte Carlo point into one batch job
- **PR #917**: sim: record the complete N=20 batch smoke run (#444)
- **Issue #919** (closed): Use the shared SHA-256 helper in the native PEX runner

### 2026-12-13

- **PR #915**: refactor(pex): move side_block into pexlib to decouple diagnostics
- **Issue #914** (closed): Remove the native PEX diagnostics’ dependency on the measurement hook
- **PR #906**: chore(loom): resync installed Loom to v0.20.125
- **PR #910**: fix(sim): guard startup-stability XREF branch under homotopy
- **PR #912**: fix(sim): ignore KLT expr delimiters in deck-fidelity test
- **Issue #908** (closed): sim(startup-stability): fix bare-control railing artefact at fs/125/3.30 and fs/125/3.63 (ncross_bare = 3)
- **Issue #911** (closed): Pinned KLT output delimiters fail the batch deck-fidelity test on main

### 2026-12-12

- **PR #896**: docs(spec): DR-024 startup-injector standing-current budget for mpc2_vs_flag (operator ruling a)
- **Issue #368** (closed): Design a state-dependent startup-injector reference-stack element that clears the 60 dB PSRR floor at ff/125/3.63 and sf/27/2.97

### 2026-12-11

- **Issue #900** (closed): Deduplicate the remaining coincident Z-detour candidates in the met1 search
- **PR #904**: fix(pex): refuse resistance-graph runs without flavour.json
- **Issue #903** (closed): sim/pex-native/run.sh: a missing flavour.json silently skips the MOS wrapper census
- **PR #902**: feat(pex): qualify graph resistance before fleet measurement
- **PR #899**: perf(layout): try each direct met1 elbow once per hop
- **Issue #645** (closed): Remove repeated direct-elbow attempts from the met1 detour search

### 2026-12-10

- **PR #718**: refactor: dedupe dry_run/explore/load_base_body into injector_common
- **Issue #717** (closed): Share the duplicated dry_run, explore, and load_base_body blocks in injector_common.py
- **PR #897**: fix(ci): pin klayout-tools 0.10.0 in pdk-smoke workflow

### 2026-12-08

- **PR #895**: chore(loom): resync installed Loom to v0.20.112

### 2026-12-07

- **PR #893**: chore(loom): resync installed Loom to v0.20.108
- **PR #892**: chore(loom): resync installed Loom to v0.20.103
- **PR #509**: sim: record level-flag injector fails startup-stability standing current; latched revision loses eviction (DR-022)
- **PR #890**: refactor(sim): dedupe pexlib SPICE helpers onto post_layout_spice
- **PR #880**: chore(loom): resync installed Loom to v0.20.99
- **Issue #889** (closed): Dedupe pexlib.parse_ports()/wrapper() onto post_layout_spice's parse_subckt_ports()/build_core_wrapper() (finish #771's pex-native consolidation)
- **Issue #885** (closed): Remove attest_inventories.py's mirrored SCHEMATICS literal: import design_netlists' tuple so item 1 cannot omit a new cell silently
- **Issue #884** (closed): Parse guarded post-layout startup arguments once
- **Issue #703** (closed): Remove the zero fallback from the chained-trim model comparison
- **PR #886**: refactor(sim): parse guarded post-layout startup arguments once
- **PR #887**: fix(ci): import SCHEMATICS from design_netlists in attest_inventories
- **PR #882**: fix(sim): drop the zero fallback from the chained-trim cross-check

### 2026-12-06

- **Issue #432** (closed): Follow-on from PR #431: first live routed-flow run with artifact broker

### 2026-12-05

- **PR #878**: chore(loom): resync installed Loom to v0.20.92
- **PR #877**: Bump Repo Skills 0.27.4 -> 0.27.8

### 2026-12-04

- **PR #875**: chore(loom): resync installed Loom to v0.20.87
- **PR #872**: Bump Repo Skills 0.27.3 -> 0.27.4
- **PR #873**: chore(loom): resync installed Loom to v0.20.86
- **Issue #869** (closed): Resolve the startup layout once so extraction uses the record that passed the injector check
- **PR #870**: fix(sim): bind guarded startup runs to the checked layout record
- **PR #868**: chore(loom): resync installed Loom to v0.20.84

### 2026-12-02

- **Issue #860** (closed): Split layout/bin/routed_gates.py: extract thick-oxide GDS legality overlay, HV DRC, and supply ERC into hv_legality.py
- **PR #861**: refactor(layout): extract hv_legality.py from routed_gates.py
- **Issue #693** (closed): Remove the redundant resistor rewrite from the native PEX measurement hook
- **PR #859**: refactor(sim): translate native PEX resistor cards directly
- **Issue #700** (closed): Retire the unusable --n-r2 override in the chained trim runner
- **PR #858**: fix(sim): use schematic R2 sizing throughout the chained trim runner
- **Issue #856** (closed): Keep one routed-layout import diagram alongside the layer checks
- **PR #857**: docs(layout): consolidate routed-flow layer diagram in import test
- **Issue #848** (closed): Extract shared artifact-store publisher from sim/bin/sim_common.py into scripts/ci/ and drop layout -> sim/bin coupling
- **PR #852**: refactor: extract the artifact-store publisher into scripts/ci/artifact_store.py
- **Issue #847** (closed): Split layout/bin/bus_routing.py: extract intra-block device bussing into intra_block_bussing.py
- **PR #851**: refactor(layout): extract intra_block_bussing.py from bus_routing.py
- **Issue #844** (closed): Two more matching-plan.md pointers name gen_bandgap_routed.py for symbols that live in layout_common.py
- **PR #845**: docs: point matching plan to bus note and MOS half definitions
- **PR #842**: docs(layout): refresh matching-plan.md pointers to moved modules
- **Issue #841** (closed): Refresh layout/matching-plan.md pointers that still send readers to gen_bandgap_routed.py for the BLOCKS table
- **PR #840**: refactor(layout): extract the bandgap floorplan and split routed flow stages
- **PR #838**: docs: update routed_record.py docstring for routed_record_notes leaf
- **Issue #837** (closed): Split gen_bandgap_routed.py: extract BLOCKS spec table and decompose the 381-line main()
- **Issue #836** (closed): routed_record.py module docstring still says the *_NOTE constants live "here" after #833 moved them out
- **PR #835**: refactor: extract routed_record notes and split render_record into section helpers
- **Issue #833** (closed): Split routed_record.py: extract static record notes and decompose the 1,037-line render_record()
- **PR #831**: Bump Repo Skills 0.26.1 -> 0.27.3

### 2026-12-01

- **PR #815**: chore(loom): resync installed Loom to v0.20.59
- **Issue #750** (closed): CI's `pull_request: labeled` trigger restarts the full run on every Loom label change, starving the Judge CI gate
- **PR #822**: fix(signoff): hash-pin pdk-smoke.yml in the item-10 repo-hygiene inventory
- **Issue #791** (closed): pdk-smoke.yml is not hash-pinned by any attestation (coverage lost when the PDK job left ci.yml)
- **PR #820**: refactor(layout): extract inter_block_routing.py from bus_routing.py
- **Issue #818** (closed): Extract inter_block_routing.py from layout/bin/bus_routing.py and decouple routed_record.py from the router

### 2026-11-30

- **PR #817**: refactor(sim): split the pure SPICE-text layer out of post_layout_common.py into post_layout_spice.py
- **Issue #816** (closed): Split pure SPICE netlist translation (~410 lines) out of sim/bin/post_layout_common.py into post_layout_spice.py and drop plc.sim_common indirections
- **Issue #819** (closed): Installed .loom/docs/work-docs-archive.md diverges from upstream: 16-line section duplicated
- **Issue #786** (closed): ci.yml re-runs all CI on any label write (labeled trigger), stalling Judge verdicts
- **PR #789**: fix(ci): move pdk-smoke to its own workflow, drop labeled trigger
- **PR #795**: fix(layout): score MiM-overlay question 2 as all(...) over both plates so a one-net probe reads INFEASIBLE
- **Issue #777** (closed): measure_mim_overlay_feasibility.py: summary row and ## Consequence follow the any(...) flag, so a one-net probe still reads "plates can be wired"
- **PR #764**: refactor(sim): share one single-corner probe helper between attribute_delta and geometry_probe
- **PR #812**: refactor(sim): share klt yield helpers via klt_yield_common; move handle_mc_dry_run to mc_batch
- **PR #737**: fix(sim): skip klt deck-fidelity test when host klt differs from pin
- **PR #810**: test(layout): patch mos_flavour.HVI_MOS_MODELS in test_routed_record
- **PR #734**: refactor(layout): render flavour table from HVI_MOS_MODELS
- **PR #763**: refactor(sim): lift duplicated MC batch test fixtures and assertions into mc_batch_shared
- **PR #715**: chore: resync installed Loom surfaces
- **PR #809**: refactor(sim): split the Monte Carlo batch adapter out of batch_sim.py into mc_batch.py
- **PR #761**: fix(sim): name sanity/evidence verdicts in DR-005 determination
- **PR #762**: refactor(sim): extract the offline replay_main() harness to sim/tests/replay_shared.py
- **PR #806**: refactor(sim): split post-layout runner into post_layout_runner.py
- **PR #805**: refactor(layout): dedupe the klt draw, venv-script and gen-compose wrappers
- **Issue #746** (closed): Deduplicate single-corner probe execution and private coupling between sim/pex-native/attribute_delta.py and geometry_probe.py
- **Issue #811** (closed): Deduplicate klt yield helpers in sim/monte-carlo-untrimmed/ and drop fleet-batch imports from local MC modules
- **Issue #732** (closed): test_klt_generated_deck_matches_the_local_deck fails on dispatch hosts running klt 0.9.3.dev (repo pins 0.8.0)
- **Issue #797** (closed): test_routed_record docstring names gen_bandgap_routed as the flavour-table mapping source; the renderer imports mos_flavour
- **Issue #731** (closed): routed_record.py renders the flavour table from its own copy of the polarity-to-wrapper mapping
- **Issue #759** (closed): Lift duplicated SeedWording, SharedHelpers, and BatchRequests assertions into sim/tests/mc_batch_shared.py
- **Issue #808** (closed): Split Monte Carlo batch adapter (~400 lines) out of sim/bin/batch_sim.py into mc_batch.py
- **Issue #741** (closed): Make untrimmed DR-005 coverage and determination text reflect the computed verdict
- **Issue #760** (closed): Deduplicate offline replay_main(), FAKE_PDK, and check_map/detail_map across three sim/tests/ narrative suites
- **Issue #803** (closed): Split per-bench CLI runner (~515 lines) out of sim/bin/post_layout_common.py and deduplicate its PDK/CLI wrappers
- **Issue #804** (closed): Deduplicate klt draw overlay reports, venv-klayout shell-outs, and explicit gen-compose wrappers in layout/bin/

### 2026-11-29

- **PR #736**: refactor(sim): share the append-only record footer via sim_common.append_only_notice()
- **PR #802**: docs(scripts): name routed_gates.py as mos_flavour's four-name re-exporter
- **PR #772**: docs(signoff): add a recipe for resolving content-hash pin conflicts
- **PR #801**: refactor(layout): move flow gates and HV overlay into routed_gates.py
- **PR #794**: refactor(sim): read the pex-native klt pin through layout_common.klt_requirements_pin
- **PR #798**: refactor(sim): move Monte Carlo mismatch-only helpers from sim_common into mc_common
- **PR #785**: docs(layout): state DR-007's ratified area budget in matching-plan Section 6 and correct the routed-flow header
- **PR #796**: refactor(sim): split chained-resistor-array/trim helpers out of sim_common into res_array_common
- **PR #783**: refactor(layout): break the gen_bandgap_routed <-> routed_record import cycle
- **PR #744**: feat: carry --supersedes into untrimmed DR-005 qualification outputs
- **PR #793**: fix: rewrite every sch_path/sym_path netlist line repo-relative
- **PR #792**: docs(layout): drop the stale `mismatch_count: 0` and blocked-upstream LVS prose from gen_bandgap_routed.py
- **PR #766**: refactor(layout): dedupe klt_pin reader and _require() guard into layout_common
- **PR #749**: fix(sim): hash the sample file qualify_dr005.py reads and thread --supersedes
- **Issue #725** (closed): Share the render_record `## Checks` + footer boilerplate still private to the non-MC bench runners
- **Issue #800** (closed): mos_flavour.py docstring still credits gen_bandgap_routed.py with the four-name re-export that routed_gates.py now carries
- **Issue #770** (closed): signoff/ content-hash pins cannot text-merge: any two PRs touching sim/bin/** serialize (3 conflict cycles on PR #733)
- **Issue #799** (closed): Split routed-flow verification gates and HV legality overlay (~925 lines) from layout/bin/gen_bandgap_routed.py into a sibling module
- **Issue #778** (closed): sim/pex-native/run.sh: replace the inline klt-pin reader with layout_common.klt_requirements_pin once PR #766 lands
- **Issue #784** (closed): Move Monte Carlo mismatch-only helpers (~485 lines) from sim/bin/sim_common.py to sim/bin/mc_common.py
- **Issue #728** (closed): matching-plan Section 6 and the routed-flow header still state the superseded 50,000 um^2 area budget
- **Issue #788** (closed): Split chained resistor-array / trim helpers (~205 lines) from sim/bin/sim_common.py into a sibling module
- **Issue #781** (closed): Break gen_bandgap_routed <-> routed_record import cycle and move record-only prose/helpers out of gen_bandgap_routed.py
- **Issue #740** (closed): Carry the superseded record ID into both untrimmed DR-005 qualification outputs
- **Issue #790** (closed): Nightly PDK smoke red since at least 2026-11-23: bandgap_core netlist drifted from its schematic (--check-regen exit 3)
- **Issue #787** (closed): Stale LVS prose in gen_bandgap_routed.py: flow_gate's docstring still states mismatch_count: 0, and the gate comment still says 'blocked upstream'
- **Issue #758** (closed): Deduplicate klt_pin reader and _require() across measure_combine_devices_determinism.py and measure_fixed_offset_variants.py
- **Issue #730** (closed): Remove hardcoded record artifacts and unconditional prose from sim/monte-carlo-untrimmed/qualify_dr005.py
- **Issue #775** (closed): measure_mim_overlay_feasibility.py Section 3 says "Both plates" when only one labelled net reaches a terminal
- **PR #779**: fix(layout): record per-net MiM probe result so Section 3 says "Both plates" only off two nets
- **Issue #754** (closed): refactor(sim): share the publish-before-write record tail as sim_common.write_record()
- **PR #769**: refactor(sim): share the five runners' record tail as write_record()
- **Issue #776** (closed): sim/pex-native/run.sh hard-codes the klayout-tools pin instead of reading layout/requirements.txt
- **PR #780**: fix(sim): resolve the pex-native klt pin from layout/requirements.txt
- **Issue #767** (closed): Remove retired suffix/facing port-matching path, MOS_HALVES facing keys, and DIRECTION_EAST/WEST from layout/bin/
- **PR #773**: refactor(layout): drop the retired suffix/facing li1 port-matching path
- **Issue #771** (closed): Remove duplicated deck, batch-group, measurement-parsing, and grading logic from sim/pex-native/
- **PR #774**: refactor(sim): build pex-native decks, batch groups and grading from sim/bin helpers
- **Issue #751** (closed): Remove frozen 0.2.0 prose, wrong DRC-probe layer lookup, and gds_abs plumbing from measure_mim_overlay_feasibility.py
- **PR #765**: fix(layout): derive MiM-overlay record prose from measured payload
- **Issue #727** (closed): Deduplicate the PDK-bound MOS flavour census and scorer between gen_bandgap_routed.py and post_layout_common.py
- **PR #733**: refactor: share one MOS flavour census and scorer between the layout and post-layout gates
- **Issue #752** (closed): Share new_record_id() across simulation runners
- **PR #768**: refactor(sim): share new_record_id() from sim_common across runners
- **Issue #735** (closed): Remove dead union_bbox() helper, unused content_bbox write, and unused DIRECTION_NORTH constant from layout/bin/
- **PR #743**: refactor(layout): drop dead union_bbox(), its overwritten content_bbox write and unused DIRECTION_NORTH

### 2026-11-28

- **Issue #724** (closed): Remove the duplicate area limit from the routed-layout checklist
- **PR #729**: fix(layout): state one DR-007 area limit in the routed-layout record
- **Issue #748** (closed): Make conventions()/determination() prose conditional in qualify_dr005.py
- **PR #755**: fix: condition DR-005 record prose on joint coverage and verdict
- **Issue #753** (closed): refactor(sim): share the HarnessError CLI wrapper as sim_common.run_cli()
- **PR #757**: refactor(sim): add sim_common.run_cli for HarnessError CLI dispatch
- **Issue #738** (closed): Hash the sample file read by DR-005 qualification on batch runs
- **PR #742**: fix: hash the batch samples file DR-005 qualification reads
- **Issue #756** (closed): corner-run.py run as a script: a sim_common-raised HarnessError escapes the __main__ handler as a traceback
- **Issue #708** (closed): Remove frozen klt-yield fallback and re-mint prose from monte-carlo-untrimmed
- **PR #710**: fix(sim): state only on-file facts in the monte-carlo klt yield prose
- **Issue #739** (closed): Resolve the untrimmed DR-005 yield evidence for the source record being qualified
- **PR #745**: fix(sim): resolve the DR-005 qualification's klt yield pair per source record
- **Issue #747** (closed): Resolve per-record klt yield input/envelope in qualify_dr005.py mint()
- **Issue #722** (closed): Share duplicated Monte Carlo runner orchestration and record boilerplate in mc_common.py
- **PR #723**: refactor(sim): extract Monte Carlo runner helpers to mc_common.py

- **PR #721**: refactor(sim): share the matrix batch dry-run, executor and -j flag
- **PR #719**: fix: derive psrr-injector-candidates Claim bullet from the shown variants' edits
- **PR #712**: fix: derive psrr-injector-candidates record prose from the variants run
- **PR #704**: fix: remove the NG-only claim from the PSRR report caption
- **Issue #720** (closed): Deduplicate batch dry-run, execute_matrix, and --jobs between corner-run.py and post_layout_common.py
- **Issue #711** (closed): psrr-injector-candidates Claim bullet says "adds devices" and "NON-RESIZE" for any variant set
- **Issue #709** (closed): Remove frozen four-variant and unconditional-collapse prose from psrr-injector-candidates
- **Issue #702** (closed): Remove the incorrect NG-only claim from PSRR attribution reports
- **Issue #713** (closed): emit_klt_yield.py: a bare re-run silently clobbers a committed klt yield envelope
- **PR #714**: fix(sim): refuse a bare emit_klt_yield re-run on an existing envelope

### 2026-11-27

- **Issue #691** (closed): Remove unconditional confirmations and triplicated control prose from the Monte Carlo runners
- **PR #692**: fix(sim): derive Monte Carlo control, seed, and convergence prose from checks
- **Issue #705** (closed): Remove dead code and unconditional pass prose from erc_supply_record.py
- **PR #706**: fix: render ERC record tie and verdict prose from the gate outcomes

### 2026-11-26

- **Issue #696** (closed): Derive the DR-005 direction and range-basis notes from measured VREF
- **PR #698**: fix(sim): derive DR-005 direction and range-basis notes from measured VREF
- **Issue #694** (closed): Remove unconditional confirmations and frozen prose from sim/trim-lsb-chained
- **PR #695**: fix(sim): derive trim-lsb-chained record narrative from its verdicts
- **Issue #654** (closed): Routed flow publishes summary files to the artifact manifest before committing them, so check_artifact_manifests.py rule 4 fails every run

### 2026-11-25

- **PR #688**: fix(sim): derive trim-range-monotonicity record narrative from its measurements
- **Issue #687** (closed): Remove unconditional confirmations and frozen run-1 prose from sim/trim-range-monotonicity

### 2026-11-24

- **PR #685**: fix: report the last attempted parent on a failed tree attachment
- **Issue #683** (closed): Report the correct parent and blockers for a failed tree attachment
- **Issue #669** (closed): layout/bandgap-core: complete the VDD trunk and amp finger-bus connectivity on the thick-oxide record (floating amp_pmirr well and amp_cc spine)
- **PR #682**: fix(layout): complete the VDD trunk via tree-attach routing and re-run the post-layout benches
- **Issue #679** (closed): pdk_record_fields docstring credits sort_keys=True for writers that do not use it
- **PR #680**: docs: state sim_common key order is the byte order for two unsorted writers
- **PR #678**: refactor: dedupe PDK metadata blocks in simulation record writers
- **PR #677**: test: assert the LATEST routed record's extract netlist resolves
- **Issue #676** (closed): Deduplicate the two repeated PDK metadata blocks in simulation record writers
- **Issue #675** (closed): Headless CI no longer asserts a store-backed LATEST record has a resolvable artifact manifest
- **Issue #619** (closed): Correct the routed bandgap MOS geometry to match the schematic’s 5 V thick-oxide devices
- **PR #674**: fix: keep the label-collision gate running headless via extract.json
- **Issue #671** (closed): Label-collision gate loses its headless check of the current LATEST record once LATEST is store-backed
- **PR #670**: Re-run the seven post-layout benches on #620's thick-oxide record: verified input resolution, flavour gate, and an all-FAIL campaign dominated by the record's unrouted VDD
- **Issue #621** (closed): Re-extract and rerun the seven post-layout benches on the verified thick-oxide GDS
- **PR #663**: refactor: reuse corner-run installed_commit in post-layout snapshot lookup
- **Issue #656** (closed): Reuse the harness PDK revision reader in post-layout snapshot lookup
- **PR #666**: chore: ignore account-ranking.codex in loom-managed gitignore block
- **PR #664**: feat(layout): keep routed-flow summary files out of the artifact store
- **PR #661**: test: catch short+long add_argument forms in SharedOptionTailGuard
- **Issue #665** (closed): gitignore the daemon's account-ranking runtime state
- **Issue #657** (closed): Follow-on from PR #627: filter reports/<record-id>/ summary files out of publish
- **Issue #660** (closed): SharedOptionTailGuard: registration regex misses the short+long add_argument form
- **PR #659**: test: make SharedOptionTailGuard quote-agnostic and guard --corners repo-wide
- **PR #658**: refactor(sim): share the MC batch CLI block and dry-run print
- **PR #627**: feat(layout): draw the MOS blocks at 5 V thick-oxide and gate flavour, HV DRC and supply ERC in the routed flow
- **PR #652**: refactor(sim): share the injector runners' CLI option tail in parse_injector_args
- **PR #649**: refactor: build seed_stability keys with corner_id and pin them to the producer
- **Issue #655** (closed): Widen the psrr-injector shared-option-tail guard to all of sim/**.py, matching NoHandRolledCopiesTests
- **Issue #653** (closed): Share the duplicated Monte Carlo CLI parsing and batch dry-run blocks in batch_sim
- **Issue #620** (closed): Generate and verify the thick-oxide MOS geometry in the routed bandgap core
- **Issue #650** (closed): Share the 42-line CLI option and validation block in the two PSRR injector runners
- **Issue #647** (closed): Fold run_amp_offset_mc.py's two inlined corner-id format strings onto sim_common.corner_id

### 2026-11-23

- **Issue #638** (closed): Remove unconditional confirmation from the resistor head-resistance report
- **PR #640**: fix(sim): derive res-array-head-resistance determination from its checks
- **PR #646**: refactor: fold pex-native shims onto canonical corner-run types
- **Issue #554** (closed): Dedup pex-native's three duck-type shims onto corner-run's Corner/Experiment/Measurement dataclasses (_C has no .id, blocking batch_sim's collectors)
- **PR #644**: fix(sim): derive res-array-resize determination from its checks
- **Issue #642** (closed): Remove unconditional confirmation and duplicate check logic from sim/res-array-resize
- **PR #622**: Bind post-layout extraction to the PDK: temperature-behaved resistors on the extracted side (rows 1b/3b, item 7)
- **Issue #614** (closed): Post-layout benches simulate temperature-flat resistors: extract with klt's --pdk model binding and retire the hand resistor translation
- **Issue #633** (closed): generator-notes.md MET2_ESCAPE_NOTE: qualify the "what klt drc passes clean" sentence with the stricter-enclosure difference
- **PR #639**: docs: qualify met2 escape note's klt-drc pass-clean claim
- **Issue #545** (closed): Consolidate the VREF accuracy window: 4 copies of DR-005's ratified band under 4 names, plus 2 live gates still on the superseded draft band
- **PR #635**: refactor: consolidate DR-005's ratified VREF window into sim_common; rename the draft band DRAFT_VREF_WINDOW_V
- **Issue #636** (closed): Remove the hardcoded match narrative from trivial-cell LVS records
- **PR #637**: fix: drop hardcoded match narrative from trivial-cell records
- **PR #632**: Correct stale m2.6 / no-met2-rule prose; restate met2_drc as cross-check + orphan-via gate
- **Issue #517** (closed): Correct stale m2.6 / "no met2 rule" prose around layout/bin/met2_drc.py while keeping the full independent re-check

### 2026-11-22

- **PR #629**: refactor(layout): emit the empty inner-compose pins array directly
- **Issue #628** (closed): Remove the retired MOS gate label selector from inner compose

### 2026-11-21

- **Issue #624** (closed): Unit-test the shared resistor-chain substitution loop (sim_common.substitute_chained_arrays)
- **PR #625**: test: pin substitute_chained_arrays ordering, diagnostics, and wrapper delegation
- **Issue #617** (closed): Reuse the shared resistor-chain substitution and temperature sweep in the head-resistance bench
- **PR #623**: refactor(sim): reuse shared resistor-chain substitution and temp-sweep control in head-resistance bench

### 2026-11-20

- **PR #616**: feat: screen three bandgap temperature corrections on batch

### 2026-11-18

- **PR #610**: ci: add the merge_group trigger and gate merge-queue readiness
- **Issue #609** (closed): Merge queue: add the merge_group trigger and adapt the PR-metadata gates

### 2026-11-17

- **PR #585**: docs(signoff): sync status prose with the graded report and pins
- **Issue #543** (closed): signoff/README.md and README status text disagree with the committed signoff report and pins
- **PR #604**: fix(signoff): derive item-9 harness list from tracked sim/bin/*.py
- **Issue #602** (closed): T1 item-9 harness attestation hashes only 2 of 5 sim/bin modules; bench-family shared modules are uncovered
- **PR #567**: refactor(sim): split the psrr-injector-only surface out of sim_common into injector_common.py
- **Issue #557** (closed): Split the psrr-injector-only surface out of sim_common.py: 359 of its 1776 lines serve exactly two benches
- **PR #599**: chore(loom): resync installed Loom to v0.19.1306
- **PR #597**: fix: compare script_module origin on uncached lookups too
- **Issue #596** (closed): load_script_module(cached=False) still rebinds a name registered from a different file silently
- **PR #589**: fix: refuse an empty --variants selection in both psrr-injector benches
- **Issue #583** (closed): psrr-injector benches: --dry-run tracebacks with IndexError on an empty --variants selection
- **PR #595**: fix: refuse cross-file cache hits and clean up failed execs in load_script_module
- **Issue #592** (closed): load_script_module caches on the module name alone, so a name reused for a different file silently returns the wrong module

### 2026-11-16

- **PR #579**: chore(loom): resync installed Loom to v0.19.1302
- **PR #591**: test: run local test:unit/test:compile under the Python 3.11 CI pin
- **Issue #587** (closed): Dev hosts run Python 3.12 while CI pins 3.11, with no declared floor — newer-API use passes locally and fails in CI
- **PR #588**: feat(pex-native): geometry check shows VB total is an extractor series-sum
- **Issue #573** (closed): pex-native: settle whether VB's 5114.5 Ohm extracted total is physical (the question #541's ladder could not reach)
- **PR #582**: refactor: dedupe the 15 importlib loader copies into scripts/ci/script_module.py
- **Issue #555** (closed): Dedup the hand-rolled importlib loader: 15 copies across 13 files, only one honors the documented #267 contract
- **PR #548**: refactor(sim): one shared batch CLI flag block for all six harnesses
- **Issue #544** (closed): Dedup the batch CLI flag block onto sim_common.add_common_args() (6 harnesses, help text already drifted into 3 wordings)
- **PR #586**: docs(layout): retarget 25 stale *_NOTE citations to generator-notes anchors
- **Issue #565** (closed): Retarget the 25 stale `*_NOTE` pointers left behind by the generator-notes.md move (#552)
- **PR #584**: test: lock MC batch default-off request shape in the shared fixture
- **Issue #577** (closed): Lock amp-offset's batch-flag default-off request shape in the shared MC fixture
- **PR #581**: docs: link docs/ROADMAP.md from README and regenerate signoff attestations
- **Issue #578** (closed): docs/ROADMAP.md is not reachable from the README
- **Issue #580** (closed): Vendored Loom suite test-champion-premise-false-close.sh asserts against this repo's own CLAUDE.md and fails
- **PR #576**: refactor: share the MC batch group builder across both Monte Carlo runners
- **Issue #568** (closed): Dedup the last two duplicated MC batch helpers: batch_measurements and build_batch_groups
- **PR #575**: bench: add --dry-run to the psrr-injector-candidates batch harness
- **Issue #572** (closed): psrr-injector-candidates has no --dry-run path its sibling bench already has (plus a dead VARIANTS_BY_NAME rebinding)
- **PR #574**: sim: re-run the five post-layout benches resolving the klt 0.8.0 parasitics snapshot
- **Issue #560** (closed): Re-run the five post-layout benches that resolve the klt 0.8.0 parasitics snapshot
- **PR #569**: refactor: route qualify_dr005.py file digests through content_hash.sha256_file
- **Issue #547** (closed): Dedup the last bare file-hash copy: qualify_dr005._sha() duplicates content_hash.sha256_file()
- **PR #564**: feat(pex-native): distributed-RC record refutes the star-allocation hypothesis
- **Issue #541** (closed): pex-native: second record with --critical-net VB --critical-net VBQ --distributed-rc to split star-model allocation from the net total R
- **PR #558**: refactor(sim): store each fleet worker_environment once in a record table
- **Issue #549** (closed): batch_sim records 1149 copies of 2 distinct worker_environment blocks: 1.4 MB of redundant fleet attestation in sim/ records
- **PR #539**: docs: roadmap as of 2026-11-14

### 2026-11-15

- **PR #570**: refactor(sim): hash the trim-lsb netlist body via content_hash.sha256_text
- **Issue #562** (closed): Retire the last reachable HASHLIB_ALLOWED entry: run_trim_lsb_chained.py:270 hand-rolls content_hash.sha256_text()
- **Issue #553** (closed): Retire the two remaining HASHLIB_ALLOWED Python entries — content_hash already covers both
- **PR #566**: refactor(layout): move 13 never-loaded *_NOTE constants into anchored layout/generator-notes.md
- **Issue #552** (closed): Consolidate 13 never-loaded *_NOTE constants (299 lines) out of layout/bin: the records that cite them by name never carry their text
- **PR #563**: refactor(sim): share the MC batch-collector tests in mc_batch_shared
- **Issue #536** (closed): Share the duplicated Monte Carlo batch-collector test fixture between the two MC bench test files
- **PR #561**: refactor(tests): split test_routed_flow_gates.py into four per-concern files
- **Issue #556** (closed): test_routed_flow_gates.py: a mid-file unittest.main() hides 85 of its 142 tests from the documented direct-run path
- **PR #537**: refactor(sim): move the four batch/seed predicates into batch_sim
- **Issue #533** (closed): Share the four duplicated batch/seed predicates between the two Monte Carlo runners
- **Issue #571** (closed): No test pins the byte value of batch_sim.FLEET_JOB_OVERHEAD_S / FLEET_JOB_CEILING_S

### 2026-11-14

- **PR #559**: measure row 1b on a klt 0.8.0 extraction: the #2359 attribution is refuted
- **Issue #540** (closed): Re-extract parasitics at the pinned klt 0.8.0 and re-measure row 1b (klayout-tools#2359 is closed)
- **PR #551**: feat(signoff): cite the failing klt pex pilot for T1 item 7
- **Issue #542** (closed): T1 item 7: cite the klt pex pilot in the signoff manifest, or record why the pinned grader refuses it
- **PR #546**: refactor: one sha256 helper, with a separate name per return convention
- **Issue #538** (closed): Consolidate the 10 copies of sha256_file(): two incompatible return conventions share one name
- **PR #531**: refactor(sim): build trim-lsb-chained requests with batch_sim.build_adhoc_group
- **Issue #525** (closed): Dedup run_trim_lsb_chained.py's hand-rolled batch request onto batch_sim.build_adhoc_group (drifted: no remote.hosts, no ngspice_init)
- **PR #535**: fix(sim): refuse an over-ceiling Monte Carlo batch budget and size the MC shard count
- **Issue #528** (closed): Monte Carlo batch requests ask for one Spot host per sample, and nothing refuses a per-shard bound over the fleet ceiling
- **PR #529**: docs(spec): re-confirm the reference set and measure the MC shard loss in DR-021
- **PR #532**: refactor(sim): one Monte Carlo batch collector for both MC benches
- **Issue #522** (closed): Dedup collect_batch/record_tools/samples_path between the two Monte Carlo runners into batch_sim

### 2026-11-13

- **PR #530**: docs(layout): condense matching-plan Section 7, archive increments to a sibling file
- **Issue #499** (closed): Condense layout/matching-plan.md Section 7: ~3,500 lines of per-increment changelog
- **PR #524**: fix(sim): record every fleet job id and drop setseed wording from batch records
- **Issue #523** (closed): Batch sim records: job_id is null for sharded requests, and MC record prose says setseed on the batch path
- **PR #521**: docs: regenerate the characterization report onto the f6eeac7 records, and re-qualify error-amp-offset-mc
- **PR #520**: refactor(sim): one definition of the psrr-injector run orchestration
- **Issue #511** (closed): Dedup verify/explore/build_deck/run_point between the two psrr-injector sim scripts
- **PR #516**: sim: re-qualify the four analysis_steps post-layout benches and psrr-injector-attribution under open_pdks f6eeac7 (DR-021 slice C'+D4)
- **PR #515**: sim: collect error-amp-offset-mc batch reports into a record
- **PR #513**: docs(spec): record slice D3 dispositions in DR-021 and the stale C' batch refusal
- **PR #512**: sim: run the four analysis_steps post-layout benches on the batch fleet
- **PR #508**: sim: re-qualify psrr-injector-candidates under open_pdks f6eeac7 (DR-021 slice D2)
- **PR #507**: test: run emit_klt record-selector guard under sim/tests discovery
- **Issue #514** (closed): error-amp-offset-mc: batch collector has no open tracking issue (DR-021 cites closed #398)
- **Issue #510** (closed): sim: enable --backend batch for the four analysis_steps post-layout benches (fleet runner now accepts them)
- **Issue #506** (closed): Wire orphaned selector test into CI: sim/signoff-envelopes/test_emit_klt_sim_envelopes.py is never run

### 2026-11-12

- **PR #504**: sim: re-qualify trim-lsb-chained under open_pdks f6eeac7 (DR-021 slice D1)
- **PR #501**: sim: re-qualify three post-layout benches under open_pdks f6eeac7 (DR-021 slice C)
- **PR #500**: sim: re-qualify six pre-layout benches under open_pdks f6eeac7 (DR-021 slice B)
- **PR #498**: sim: re-qualify psrr-dc-with-injector under open_pdks f6eeac7 (DR-021 slice)
- **PR #497**: Bump Repo Skills 0.25.10 -> 0.26.1
- **PR #495**: sim: re-qualify startup-stability under open_pdks f6eeac7 (DR-021 index)

### 2026-11-11

- **PR #493**: feat(sim): enable batch backend for the four analysis_steps pre-layout benches
- **Issue #395** (closed): Enable --backend batch for remaining pre-layout corner-run benches (prereq of #370)

### 2026-11-10

- **PR #491**: chore: remove unreferenced guard-review-332 hook replay
- **Issue #485** (closed): Remove docs/guard-review-332 replay: closed one-off Loom hook review, unreferenced

### 2026-11-07

- **PR #487**: docs: attribute pex-native pilot Vref delta to resistor-leg parasitics
- **Issue #486** (closed): Attribute the pex-native pilot's −27.8 mV Vref delta by leg resistance and node voltage
- **PR #483**: Bump Repo Skills 0.25.1 -> 0.25.10

### 2026-11-06

- **PR #480**: feat: native klt pex pilot for output-voltage TC with recorded 15-corner result
- **PR #478**: fix: skip already-tracked bytes when publishing sim evidence
- **PR #477**: docs: add inert guard replay report and script for write-confinement review
- **Issue #476** (closed): publish_corner_evidence: skip staged files whose bytes are already tracked in git
- **Issue #335** (closed): Produce native klt pex comparison evidence for T1 item 7
- **Issue #332** (closed): Guard decision review: Review historical variable resolution for scoped scratch writes
- **PR #473**: chore(layout): run ERC flow from shared layout venv, drop separate klt pin
- **Issue #466** (closed): Consolidate ERC klt pin into the main layout venv (both pins now ==0.8.0)

### 2026-11-05

- **PR #471**: sim: add --batch-resume pass-through to the untrimmed MC harness
- **PR #470**: sim: add batch max-concurrent-jobs throttle and record throttled N=20 smoke attempt
- **PR #469**: sim: record second N=20 batch smoke attempt as failure evidence

### 2026-11-04

- **PR #463**: fix(sim): netlist testbenches via klt netlist instead of raw xschem
- **Issue #442** (closed): Replace raw-xschem netlist_with_xschem in corner-run.py with klt netlist
- **PR #465**: sim: record failed N=20 batch smoke run (fleet capacity losses)

