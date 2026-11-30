# DR-023: MiM-overlay feasibility, question 2 — a drawn `cap_mim`'s plates must *both* reach a named net

- **Status**: proposed (harness-semantics record, not a spec change — no
  target-spec row is set, changed or relaxed, and no committed record or
  `sim/` evidence is edited).
- **Date**: 2026-11-29
- **Decided by**: Loom Builder agent (issue #777), proposing per CLAUDE.md.
  The option itself (issue #777's option (a), `all(...)`) was chosen at
  curation and approved on Champion promotion.
- **Numbering note**: `DR-022` is held by open PR #509 (`feature/issue-368`,
  "... (DR-022)") as of 2026-11-29, so this record takes `DR-023` rather
  than collide with it at merge time — the failure mode
  `./.loom/scripts/check-dr-duplicate-numbers.sh` exists for (#126).

## Context

`layout/bin/measure_mim_overlay_feasibility.py` is the re-runnable
measurement of whether the amp's compensation cap (MCC) could be realized
as a `cap_mim` overlay (issue #62's operator ruling, 2026-08-11; see
`layout/matching-plan.md` Section 7bb-1). Its question 2 is "Can a drawn
MiM cap's plates reach a named net?", answered by the probe's
`cap_terminals_reach_a_labelled_net`, which `verdict()` turns into
`mim_terminals_connectable` and thence into `feasible`.

That flag was `any(...)` over the probe's two labelled nets
(`terminals_named = bool(nets_found)`). #779 (issue #775) added the
per-net record `labelled_nets_found` and fixed Section 3's prose only,
deliberately leaving the flag — and so `verdict()`, the summary row and
`## Consequence` — for this decision. After #779, one and the same one-net
payload read: Section 3, "only `PLATE_LO` ... reaches the extracted
netlist"; summary row, "**yes**"; `## Consequence`, "a drawn MiM's plates
can be wired, so MCC could be drawn as a `cap_mim`" (issue #777). A
`cap_mim` with one plate on a named net is not a usable capacitor — it is
the floating two-terminal device the overlay branch exists to avoid. A
`klt` pin bump that lands `met3` connectivity without the top-plate cut
(klayout-tools#775) would produce exactly this payload, so it is the case
the harness is re-runnable for.

## Decision

Question 2's gate is `all(...)` over `PROBE_LABELLED_NETS` (`PLATE_LO`,
`PLATE_HI`):

1. `probe_connectivity()` writes `cap_terminals_reach_a_labelled_net` as
   `all(...)` over the two nets.
2. `verdict()` scores `mim_terminals_connectable` — and therefore
   `feasible` — off the per-net record `labelled_nets_found`, not off the
   flag. A payload written under the earlier `any(...)` meaning therefore
   cannot carry a one-net probe to FEASIBLE; a payload that predates the
   per-net key names no nets and scores no.
3. `render_record()` reads the same record: the summary row follows the
   verdict (**no**), Section 3's sentence is routed by which nets are named
   (both / only `X` reaches and `Y` does not / neither), and
   `## Consequence` takes the ruling's **fallback** branch, naming the net
   that did not reach.

Effect on committed evidence: none. The only committed record,
`layout/bandgap-core/mim-overlay-feasibility/20260806-094830-90ef982/feasibility.json`,
has `cap_terminals_reach_a_labelled_net: false`, no `labelled_nets_found`
and `mim_terminals_connectable: false`; re-derived under this record it is
unchanged (`test_the_committed_records_verdict_is_unchanged`). Only a
future one-net payload changes reading, from FEASIBLE to INFEASIBLE.

## Alternatives considered

- **(b) Keep `any(...)` and reword the summary row and `## Consequence` to
  "one plate"** — rejected at curation: question 2 says "plates" and the
  `## Consequence` says "plates can be wired"; a selector that passes on one
  plate no longer matches its own question, and would open the overlay
  branch off an unwireable cap.
- **Change only the probe, leaving `verdict()` on the flag** — rejected: a
  payload written between #779 and this record carries a flag set by one
  net, and `render_record()` would still open the overlay branch off it.
  The per-net record is the evidence; the flag is its summary.
- **A "partial" verdict tier or a new flag** — rejected as out of scope
  (issue #777): it adds a branch the ruling does not have. The partial case
  is reported in prose off the per-net record and scores INFEASIBLE.

## Spec lines affected

None. No row of the target-spec table (`README.md`) is set, changed or
scoped by this record. The change is confined to the harness's question-2
gate in `layout/bin/measure_mim_overlay_feasibility.py`
(`probe_connectivity()`, `verdict()`, `render_record()`), with its unit
coverage in `layout/tests/test_mim_overlay_feasibility.py`. DR-007's
ratified Area row and its fallback disposition are untouched: the committed
record reads INFEASIBLE before and after.

## Consequences

- A re-run of the harness under a `klt` pin that connects only one plate
  reports **INFEASIBLE** on the fallback branch and names the missing plate,
  instead of FEASIBLE. That is the intended reading; the schematic-side gate
  (Section 5) is unchanged and still stands ahead of `klt lvs` regardless.
- Two-net and zero-net payloads render byte-identically to before this
  record, with identical verdicts (checked against the previous harness on
  two-net payloads across the DRC and area variants, and on zero-net payloads
  in both the committed shape and the shape the probe writes now).
- `cap_terminals_reach_a_labelled_net` means different things across
  harness versions: in a `feasibility.json` written before this record a
  `true` flag means "at least one net" unless `labelled_nets_found` names
  both. The field is kept so the record shape does not change; it is now
  redundant with the per-net record.
- No harness re-run is part of this record;
  `layout/bandgap-core/mim-overlay-feasibility/` stays append-only with its
  single committed record.
