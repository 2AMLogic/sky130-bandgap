# Work Plan

<!-- guide:plan-body:start -->
_Generated: 2026-12-29T21:43:13Z (snapshot; compare against live labels)_
## Operator Attention: Merge-Risk-Hold Pileup

Judge-approved PRs under a hold (`loom:blocked` or `loom:operator`) — a human merge decision, or the prerequisite shown, is missing.

_None._

## Very Important

`loom:very-important` (one counts per workspace); every stage takes these first.

_None._

## Important

`loom:important`; taken before unlabelled work.

- **#940**: Post-layout startup time exceeds 1 ms at sf, -40 C, 2.97 V: the GDRV net's parasitic capacitance
- **#1003**: Re-measure post-layout vref once a klayout-tools release with the resistor terminal-convention fix (#11573) can be pinned

## Ready

Human-approved issues (`loom:issue`) ready for implementation — excluding held (`loom:blocked`/`loom:operator`/`loom:frozen`), `loom:building`, and issues with an open linked PR (native admission `OPEN_PR`; listed under Issues with Open PRs).

- **#1010**: Measure the fine-trim steps on the extracted layout

## Issues with Open PRs (Not Dispatchable)

`loom:issue` issues an open linked PR already holds — native admission would refuse them (`OPEN_PR`); listed with the PR and its stage, not counted above.

_None._

## In Progress

Issues currently being built (`loom:building`).

- **#940**: Post-layout startup time exceeds 1 ms at sf, -40 C, 2.97 V: the GDRV net's parasitic capacitance

## PRs Awaiting Review

PRs waiting on Judge (`loom:review-requested`).

_None._

## Approved (Awaiting Merge)

PRs that passed review (`loom:pr`); unmarked PRs are queued for Champion auto-merge, PRs marked `*(held …)*` are not (the hold decides), and PRs marked `*(draft: not queued)*` are drafts the Champion queue skips.

_None._

## Proposed

Issues carrying `loom:curated`.

- **#940**: Post-layout startup time exceeds 1 ms at sf, -40 C, 2.97 V: the GDRV net's parasitic capacitance *(curated)*
- **#956**: Remediate the DR-005 row 1c untrimmed 3σ accuracy failure *(curated)* *(held)*
- **#1003**: Re-measure post-layout vref once a klayout-tools release with the resistor terminal-convention fix (#11573) can be pinned *(curated)*
- **#1010**: Measure the fine-trim steps on the extracted layout *(curated)*
- **#1011**: Re-run the Monte Carlo contributor breakdown on the current PDK pin *(curated)* *(held)*

## Proposed (Architect / Hermit)

- **#987**: Remove the stale generated-reference preflight from native PEX *(hermit)* *(held)*
- **#1009**: Use one Monte Carlo draw reader for yield and DR-005 qualification *(hermit)*
- **#1012**: Remove the test-only reference_states_injector wrapper *(hermit)*

## Epics

_None._

## Backlog Balance

| Bucket | Count |
|------|-------|
| Operator merge-risk holds | 0 |
| Very important | 0 |
| Important | 2 |
| Ready (`loom:issue`, net of holds/building/open-linked-PRs) | 1 |
| In Progress (`loom:building`) | 1 |
| Held, no other bucket | 1 |
| PRs awaiting review | 0 |
| Approved PRs awaiting merge | 0 |
| Curated | 5 |
| Architect / Hermit proposals | 3 |
| Active epics | 0 |
<!-- guide:plan-body:end -->
