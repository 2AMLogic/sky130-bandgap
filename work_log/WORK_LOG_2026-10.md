# Work Log Archive — 2026-10

Sections moved byte-for-byte from [WORK_LOG.md](../WORK_LOG.md) by `loom-daemon work-docs archive`.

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

