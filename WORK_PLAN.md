# Work Plan

<!-- guide:plan-body:start -->
_Generated: 2026-12-22T07:38:19Z (snapshot; compare against live labels)_
## Operator Attention: Merge-Risk-Hold Pileup

Judge-approved PRs under a hold (`loom:blocked` or `loom:operator`) — a human merge decision, or the prerequisite shown, is missing.

- **#966**: Bump Repo Skills 0.29.20 -> 0.29.29 *(held: champion merge-risk hold)*

## Very Important

`loom:very-important` (one counts per workspace); every stage takes these first.

- **#621**: Re-extract and rerun the seven post-layout benches on the verified thick-oxide GDS *(held)*

## Important

`loom:important`; taken before unlabelled work.

- **#613**: T1 item 7 and item 5 row 1b: re-extract with graph-derived net resistance once klt writes it, then re-run pex-native and the post-layout benches
- **#940**: Post-layout startup time exceeds 1 ms at sf, -40 C, 2.97 V: the GDRV net's parasitic capacitance

## Ready

Human-approved issues (`loom:issue`) ready for implementation — excluding held (`loom:blocked`/`loom:operator`/`loom:frozen`), `loom:building`, and issues with an open linked PR (native admission `OPEN_PR`; listed under Issues with Open PRs).

_None._

## Issues with Open PRs (Not Dispatchable)

`loom:issue` issues an open linked PR already holds — native admission would refuse them (`OPEN_PR`); listed with the PR and its stage, not counted above.

_None._

## In Progress

Issues currently being built (`loom:building`).

- **#940**: Post-layout startup time exceeds 1 ms at sf, -40 C, 2.97 V: the GDRV net's parasitic capacitance

## PRs Awaiting Review

PRs waiting on Judge (`loom:review-requested`).

- **#948**: fix: narrow the startup sense transistor for cold acquisition *(held)*

## Approved (Awaiting Merge)

PRs that passed review (`loom:pr`); unmarked PRs are queued for Champion auto-merge, PRs marked `*(held …)*` are not (the hold decides).

- **#966**: Bump Repo Skills 0.29.20 -> 0.29.29 *(held: champion merge-risk hold)*

## Proposed

Issues carrying `loom:curated`.

- **#613**: T1 item 7 and item 5 row 1b: re-extract with graph-derived net resistance once klt writes it, then re-run pex-native and the post-layout benches *(curated)*
- **#621**: Re-extract and rerun the seven post-layout benches on the verified thick-oxide GDS *(curated)* *(held)*
- **#940**: Post-layout startup time exceeds 1 ms at sf, -40 C, 2.97 V: the GDRV net's parasitic capacitance *(curated)*
- **#956**: Remediate the DR-005 row 1c untrimmed 3σ accuracy failure *(curated)* *(held)*

## Proposed (Architect / Hermit)

- **#967**: Require the resolved PDK variant in post-layout snapshot lookup *(hermit)* *(held)*

## Epics

_None._

## Backlog Balance

| Bucket | Count |
|------|-------|
| Operator merge-risk holds | 1 |
| Very important | 1 |
| Important | 2 |
| Ready (`loom:issue`, net of holds/building/open-linked-PRs) | 0 |
| In Progress (`loom:building`) | 1 |
| Held, no other bucket | 1 |
| PRs awaiting review | 1 |
| Approved PRs awaiting merge | 1 |
| Curated | 4 |
| Architect / Hermit proposals | 1 |
| Active epics | 0 |
<!-- guide:plan-body:end -->
