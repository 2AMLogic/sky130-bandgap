# Work Log Archive — 2026-10

Sections moved byte-for-byte from [WORK_LOG.md](../WORK_LOG.md) by `loom-daemon work-docs archive`.

### 2026-10-20

- **PR #403**: chore: remove stale tracked manifest.json.tmp and gitignore it
- **PR #402**: ci: pin signoff job Python to 3.11
- **PR #397**: feat(sim): batch backend for psrr-dc and quiescent-current; hold meas benches on runner klt
- **Issue #401** (closed): CI: signoff job red on main — klayout sdist build on unpinned python 3.x
- **Issue #400** (closed): Remove stale tracked .loom/manifest.json.tmp (interrupted-install leftover)
- **PR #373**: build(sim): re-pin PDK to open_pdks f6eeac7 via ciel with SOURCES revision check
- **Issue #369** (closed): Re-pin open_pdks to f6eeac7 (ciel) — fleet retires volare c6d73a3

### 2026-10-17

- **PR #385**: refactor(layout): move shared constants to layout_common to break bus_routing import cycle
- **Issue #384** (closed): Break gen_bandgap_routed <-> bus_routing import cycle: drop sys.modules alias and deferred imports
- **PR #380**: refactor(sim): share corner_id/matrix/band-min loader/run_all across psrr-injector scripts
- **Issue #379** (closed): Dedup corner_id/matrix/band-min loader/run_all between the two psrr-injector sim scripts

### 2026-10-16

- **PR #375**: Bump Repo Skills 0.24.1 -> 0.24.3

### 2026-10-15

- **PR #371**: docs(spec): DR-020 MPC2-on-VSENSE injector screen and mpc2_vs bench variants
- **PR #365**: docs(sim): shard batch PSRR screen requests and record mngq failing the 60 dB floor
- **PR #366**: feat(sim): shard batch requests over remote.hosts to fit the fleet job ceiling
- **Issue #364** (closed): sim: shard PSRR injector screen batch requests across remote hosts (15-unit requests exceed the 3600 s fleet job ceiling)
- **PR #362**: feat(sim): run the PSRR injector screen on the batch fleet
- **Issue #361** (closed): Make the PSRR injector candidate screen submittable via the klt sim batch path
- **PR #360**: docs(sim): record three-high injector stack failing startup-stability at 125C (DR-018)
- **PR #358**: docs(sim): VBE-raised NG clamp restores window-edge eviction current (DR-017)
- **PR #357**: docs(sim): record MNG clamp eviction-loss mechanism and add per-node injector probe mode
- **PR #356**: docs(sim): MNG clamp and weak reference stack fail injector eviction floor at 27C corners (DR-015)
- **PR #354**: sim: route startup-stability 45-corner matrix through Spot batch; live run 45/45 PASS (#320)
- **Issue #320** (closed): Route startup-stability’s full 45-corner regression through the Spot batch backend
- **PR #353**: Bump Repo Skills 0.19.5 -> 0.24.1
- **PR #352**: loom: unpin verdict-staleness-guard.sh and forge-helpers test (2am#4345 Q7)
- **PR #351**: ci(pdk-smoke): build xschem 3.4.7 from source -- apt's 3.4.4 leaves sky130 expr() attrs unevaluated (nightly red 74/74)

### 2026-10-08

- **PR #348**: README: complete Layout tree (#344)
- **Issue #344** (closed): README Layout section omits signoff, CI scripts, docs, ratification and reuse lock
- **PR #347**: sim/README: move per-bench record history out of runner-bypass table (#339)
- **Issue #339** (closed): sim/README.md experiments table embeds per-bench current-record verdicts that go stale
- **PR #346**: ci: widen syntax and JSON lint coverage (#343)
- **Issue #343** (closed): Widen CI syntax and JSON lint coverage beyond hand-listed files
- **PR #345**: reuse: record error_amp as kept in-tree via DR-014
- **Issue #337** (closed): Resolve reuse.lock.json error_amp 'evaluate' entry now that sky130-opamp has answered
- **PR #342**: signoff: single source of truth for klt grader pin (#338)
- **Issue #338** (closed): Consolidate duplicated klt grader pin and identity assertion into one source of truth
- **Issue #334** (closed): Qualify untrimmed 3-sigma accuracy separately from the Monte Carlo sanity floor
- **PR #340**: sim: derived DR-005 3-sigma qualification of untrimmed MC, separate from sanity floor (#334)
- **Issue #333** (closed): Grade the literal DR-005 trim range separately from DR-002 engineering checks
- **PR #336**: Grade literal DR-005 trim range separately from DR-002 engineering checks (#333)
- **Issue #327** (closed): Refresh trim-network evidence (trim-lsb-chained bench) against the current n_r2=51 design
- **PR #331**: Refresh trim-lsb-chained evidence at n_r2=51 (all DR-002 criteria PASS)
- **PR #329**: docs: compact README status scoreboard (8 spec rows)
- **Issue #328** (closed): README status narrative is a hand-maintained changelog that contradicts itself (seven vs eight spec rows)
- **PR #326**: sim: route startup-stability matrix through klt sim batch backend (#320; live run blocked by fleet klt pin)

### 2026-10-03

- **PR #322**: sim(psrr-injector-candidates): m_ref/m_pnp knobs closed for the hot corner; DR-013 (#315 partial)

### 2026-10-02

- **PR #321**: sim(psrr-injector-candidates): screen non-resize injector PSRR fixes; the three-high stack dies on startup margin
- **Issue #318** (closed): Dedup load_base_body(): run_psrr_injector_attribution.py reimplements sim_common's canonical helper
- **PR #319**: refactor(psrr-injector-attribution): delegate base-body load to sim_common's canonical helper
- **PR #317**: docs(report): transcribe #306's measured MPC1/MPC2 attribution into characterization rows 4b/4d/4e
- **PR #316**: sim(psrr-injector-attribution): identify MPC1/MPC2 as dominant PSRR contributor (#306)

### 2026-10-01

- **Issue #313** (closed): Dedup csv_list/csv_floats: post_layout_common.py reimplements corner-run.py's CSV parsers
- **PR #314**: Dedup csv_list/csv_floats: route post_layout_common.py through sim_common.py

