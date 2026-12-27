# Work Plan

<!-- guide:plan-body:start -->
_Generated: 2026-12-27T21:37:23Z (snapshot; compare against live labels)_
## Operator Attention: Merge-Risk-Hold Pileup

Judge-approved PRs under a hold (`loom:blocked` or `loom:operator`) — a human merge decision, or the prerequisite shown, is missing.

_None._

## Very Important

`loom:very-important` (one counts per workspace); every stage takes these first.

_None._

## Important

`loom:important`; taken before unlabelled work.

- **#613**: T1 item 7 and item 5 row 1b: re-extract with graph-derived net resistance once klt writes it, then re-run pex-native and the post-layout benches
- **#940**: Post-layout startup time exceeds 1 ms at sf, -40 C, 2.97 V: the GDRV net's parasitic capacitance
- **#990**: Row 1b / item 7: isolate the interconnect contributions to the +17 mV VREF offset and iterate once *(held)*

## Ready

Human-approved issues (`loom:issue`) ready for implementation — excluding held (`loom:blocked`/`loom:operator`/`loom:frozen`), `loom:building`, and issues with an open linked PR (native admission `OPEN_PR`; listed under Issues with Open PRs).

_None._

## Issues with Open PRs (Not Dispatchable)

`loom:issue` issues an open linked PR already holds — native admission would refuse them (`OPEN_PR`); listed with the PR and its stage, not counted above.

_None._

## In Progress

Issues currently being built (`loom:building`).

- **#613**: T1 item 7 and item 5 row 1b: re-extract with graph-derived net resistance once klt writes it, then re-run pex-native and the post-layout benches
- **#940**: Post-layout startup time exceeds 1 ms at sf, -40 C, 2.97 V: the GDRV net's parasitic capacitance

## PRs Awaiting Review

PRs waiting on Judge (`loom:review-requested`).

- **#948**: fix: narrow the startup sense transistor for cold acquisition *(held)*
- **#991**: Re-extract with graph-derived net resistance on klt 0.10.1 and re-measure items 5 and 7 (#613)

## Approved (Awaiting Merge)

PRs that passed review (`loom:pr`); unmarked PRs are queued for Champion auto-merge, PRs marked `*(held …)*` are not (the hold decides).

_None._

## Proposed

Issues carrying `loom:curated`.

- **#613**: T1 item 7 and item 5 row 1b: re-extract with graph-derived net resistance once klt writes it, then re-run pex-native and the post-layout benches *(curated)*
- **#940**: Post-layout startup time exceeds 1 ms at sf, -40 C, 2.97 V: the GDRV net's parasitic capacitance *(curated)*
- **#956**: Remediate the DR-005 row 1c untrimmed 3σ accuracy failure *(curated)* *(held)*

## Proposed (Architect / Hermit)

- **#987**: Remove the stale generated-reference preflight from native PEX *(hermit)* *(held)*

## Epics

_None._

## Backlog Balance

| Bucket | Count |
|------|-------|
| Operator merge-risk holds | 0 |
| Very important | 0 |
| Important | 3 |
| Ready (`loom:issue`, net of holds/building/open-linked-PRs) | 0 |
| In Progress (`loom:building`) | 2 |
| Held, no other bucket | 1 |
| PRs awaiting review | 2 |
| Approved PRs awaiting merge | 0 |
| Curated | 3 |
| Architect / Hermit proposals | 1 |
| Active epics | 0 |
<!-- guide:plan-body:end -->
