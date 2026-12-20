# signoff/ — the block's graded T1 state

This directory is the **verdict of record** for this block's gap to T1
("sim-validated", the `klt signoff --manifest` tier-verdict report) —
the state issue #175's ten-item checklist re-read (2026-08-15) and the
README's "T1/bronze checklist" paragraph used to hand-carry. Both are
retained unchanged as the dated snapshots they are; from this manifest's
merge onward, the checklist state lives here and is re-derived, not
re-read by hand. That hand-read is also now stale by construction: the
checklist grew an eleventh item ("Power delivery (structural)",
klayout-tools#2025, 2026-09-17) after #175 was written, so a ten-item
re-read cannot even enumerate today's row set.

| File | What it is |
|---|---|
| `block-manifest.json` | The block manifest: this block's declared `kind` and, per T1 item, the evidence envelope cited behind it, each pinned to a `content_hash` of the committed artifact it grades. This is the file the fleet roll-up (2AMLogic/2am#956) consumes. |
| `signoff-report.json` | The committed `klt signoff --manifest block-manifest.json --format json` output — the graded per-item `met`/`unmet` table with a `reason` on every `unmet` row. Regenerate with `./signoff/regenerate.sh`. |
| `regenerate.sh` | Refreshes the item-8 evidence pin, rebuilds the item 1/2/9/10 attestations, re-mints the item-5 envelopes, re-grades the manifest with the pinned released klt (overwriting `signoff-report.json`), and re-verifies every pin against the artifact it describes. Stage the item-5 inputs before running it — see "Regenerating the evidence record". |
| `pinned-inputs.json` | Per pinned citation, **where in this repo the artifact that pin describes actually lives**. Neither the manifest nor the evidence envelopes hold that: a `content_hash` is the hash of the artifact the envelope *describes*, and the envelope's own path field may be absolute and machine-local (item 3's is). `scripts/ci/check_signoff_pins.py` needs it to re-hash the artifact — see "What `klt signoff` cannot check" below. |
| (item 6's citation) | Lives outside this directory, under [`sim/monte-carlo-untrimmed/records/`](../sim/monte-carlo-untrimmed/records/), because it is produced by a simulation harness (`sim/monte-carlo-untrimmed/emit_klt_yield.py`) rather than hand-assembled here. Its pinned `content_hash` is the hash of the **sample-set document** the report names in its own `samples` field, not of the report file — that is the input hash `klt signoff` computes for a `klt yield` envelope, which carries no `provenance` block of its own, so `pinned-inputs.json` names that same sample-set document. |
| (item 11's citation) | Lives outside this directory, under [`layout/bandgap-core/erc/`](../layout/bandgap-core/erc/README.md), because it is produced by a layout flow (`layout/bin/run-erc-supply-flow.sh`) rather than hand-assembled here. That flow re-points this manifest's item-11 entry at each new record it writes (`layout/bin/erc_signoff_citation.py`); re-grading is still `./signoff/regenerate.sh`'s job. Item 11 is the one T1 item whose `evidence` entry is a JSON **array** — the `klt erc` supply run plus item 4's own LVS report. |
| `evidence/characterization.generic.json` | The hand-rolled `kind: generic` envelope (issue #1152's item-8-only wrapper) asserting the aggregated [`design/block-characterization-report.md`](../design/block-characterization-report.md), pinned to that report's own `content_hash`. |
| `attest/` | The artifact-anchored attestations for T1 items **1, 2, 9 and 10** (issue #387): `design-sources.inventory.json`, `testbench-inventory.json` and `repo-hygiene.inventory.json` list the audited files with `content_hash`, and `item-{1,2,9,10}.evidence.json` are the `kind: generic` envelopes the manifest cites. Item 2 has no inventory: its envelope pins the routed GDS itself. All nine files are derived from the tree by `scripts/ci/attest_inventories.py`; never hand-edit them. See "Items 1, 2, 9 and 10" below. |
| `../design/netlist/` | The SPICE netlists derived from `design/*.sch` (item 1), plus `netlist.lock.json` recording the schematic hash each was derived from. Written by `scripts/ci/design_netlists.py --write`. |

CI checks this directory in **two** places, and they catch different things:

| CI job | Check | Catches |
|---|---|---|
| `signoff` | `scripts/ci/check-signoff-freshness.sh` — re-grades the manifest with the pinned released klt and requires byte-identical output to the committed `signoff-report.json` | an edited/re-pointed evidence envelope, a manifest or vendored-checklist edit, a grader that renders differently |
| `checks` | `scripts/ci/check_signoff_pins.py` (via `npm run check:ci`; stdlib-only, no klt/PDK) — re-hashes the committed artifact behind every `content_hash` | **a change to the artifact a pin describes** (the routed GDS behind items 3/11, the characterization report behind item 8) |

The fix for either is the same: stage the inputs the report pins,
`./signoff/regenerate.sh`, then commit the refreshed report together with
those inputs — the order is load-bearing, see "Regenerating the evidence
record" below. A *merge* conflict in the pinned files is the one case that
sequence cannot run through on its own — see "Resolving a pin conflict"
below.

### What `klt signoff` cannot check, and why the pin check exists

**Items 3 and 8** cite envelopes that record their own
`provenance.input.content_hash`, and their `content_hash` in
`block-manifest.json` is copied from that recorded value — it pins the
artifact the envelope **describes**, not the envelope file. When `klt signoff`
grades that kind of citation it compares the manifest pin against the
*recorded* hash and stops there; it never opens the artifact. The committed
report says so itself: `citation.input_verified` is `null` on both of those
rows.

So for items 3 and 8 the manifest and the envelope can keep agreeing with each
other while the artifact they both claim to describe has moved on, and a pure
re-grade renders byte-identically:

- **item 3** — the DRC envelope records its input as an absolute path into the
  worktree that produced it (`/Users/…/.loom/worktrees/issue-178/…`), which
  resolves on no other machine. Filed upstream as
  [klayout-tools#2340](https://github.com/2AMLogic/klayout-tools/issues/2340).
  Rewrite `bandgap_core_routed.gds` and the render does not change.
- **item 8** — the generic envelope is hand-rolled and never re-derived at
  grading time. Edit `design/block-characterization-report.md` and, again, the
  render does not change.

**Item 6** cites a `klt yield` report. This report
carries no `provenance` block *at all*, so there is no recorded hash to
compare against — `klt signoff` opens and hashes the sample-set document the
report names in its own `samples` field instead.

What a re-grade does and does not catch therefore **inverts** for item 6. The
manifest pins
`sha256(sim/monte-carlo-untrimmed/records/20261219-163028-d45bfd82-klt-yield-input.json)`
and `klt signoff` hashes that same document at grading time, so editing it
stops the computed hash matching the pin and
`scripts/ci/check-signoff-freshness.sh`'s byte-identical re-grade **fails** —
unlike items 3 and 8, where the same edit is invisible. That is also why the
`samples` value has to stay **repo-relative** (issue #288): `klt signoff`
resolves it from the directory grading runs in, so an absolute, machine-local
path resolves nowhere else and the row silently loses this check. What
`check_signoff_pins.py` adds for item 6 is not a hash the re-grade misses but
coverage the re-grade cannot give: it runs klt-free and PDK-free in the
`checks` job, and it re-hashes the artifact at the repo-relative path declared
in `pinned-inputs.json`. With no envelope-recorded hash to compare against,
item 6 is verified on two of the three legs below rather than three.

**What item 6 means (and does not).** Item 6 is an *evidence-existence* check: a committed, pinned `klt yield`
envelope exists. The native envelope declares no `target_yield`, so its status can only be `reported`, never
failed, and `met` says nothing about accuracy conformance. Output-accuracy conformance is graded separately by the
derived DR-005 qualification
`sim/monte-carlo-untrimmed/records/20261219-163028-d45bfd82-dr005-qualification.json`
using the method established in #334. The campaign's mean ± 3σ exceeds the ratified window at each temperature
(**FAIL**). [#956](https://github.com/2AMLogic/sky130-bandgap/issues/956) tracks remediation. The failure's cause and the identified correction are the separate derived diagnosis
`sim/monte-carlo-untrimmed/records/20261219-163028-d45bfd82-dr005-diagnosis.json`: a joint failure of the mean's temperature excursion and the mismatch spread, with the
excursion the primary correction target and the correction identified, not qualified. This record supersedes
`20260817-121131-d7d85b6-dr005-qualification.json`. The ≥50 % harness sanity floor supplies the third verdict. None of the three substitutes for another.

**What the cited envelope declares about itself.** Since issue #435 the citation is the campaign
`20261219-163028-d45bfd82`, graded on its own self-report. Every measurement's
`sample_size.verdict` is `sufficient` (n = 9 710 / 5 000 / 5 000 against `required_n`
5 915 / 1 046 / 2 854 at −40 / 27 / 125 °C, at the default ±0.01 confidence half-width, which was
not loosened), and each declares a seeded negative control -- the same deck at the same seed with
every device family's mismatch at 3× the PDK sigma -- that `klt yield` grades `detected` (control
yield 49.00% / 63.67% / 65.67% against nominal 80.99% / 97.20% / 91.92%; the control's interval is
clear of the nominal's at every temperature). Each measurement also declares its `censored` count of
that never reached the operating solution (3 290 of 13 000 at −40 °C, none at the other two):
the yield is of the draws that did, and `klt yield` says so in the envelope's own warnings. The
superseded 838-sample re-mint `20260923-062524-1e38c62` stays committed, untouched and no longer cited.

`check_signoff_pins.py` closes that gap by asserting a three-way agreement per
pin: **manifest pin == `sha256` of the committed artifact == the hash the
cited envelope recorded**. `pinned-inputs.json` supplies the missing piece —
the artifact's repo-relative path — and must stay 1:1 with the manifest's
pinned citations: a new pinned citation with no entry there fails the check,
as does an entry for a citation that no longer exists. That is deliberate;
adding a citation should require saying what its hash describes.

Item 11's second citation is item 4's `lvs.combined.json`, and it is pinned like item 4's: both entries carry the report's own `provenance.input.content_hash` (the `klt lvs` 0.7.0 report records the hash of the pre-extracted layout netlist it compared), and `pinned-inputs.json` names that committed `bandgap_core_routed.extract.spice` for both (`item 4`, `item 11[1]`). `layout/bin/erc_signoff_citation.py` re-points item 11's LVS half at whatever report item 4 cites, so the two cannot drift apart, and refuses a report that records no input hash.

## Grader distribution discipline

Regeneration and CI grade with the **released PyPI registry wheel** of
the pinned `klayout-tools` release (`KLT_VERSION` in
`scripts/ci/check_signoff_freshness.py`; it is the first to natively
grade item 11 — `build_t1_item_count: 11` in the committed report), never
whatever `klt` is already on the host. Under the same version string a
`uv tool install git+...` snapshot or a full-checkout install can grade
differently (observed live across the fleet for 0.5.0: an 11-item-era
full-repo install under the name "0.5.0" next to the v0.5.0 tag snapshot
whose bundled checklist predates item 11 entirely,
klayout-tools#2216). The released wheel reports the git tag it was built
from (`klt version --format json` → `git_tag: v<pin>`, `is_release: true`);
`regenerate.sh` and the freshness check both assert that identity before
grading, through one shared implementation (`check_signoff_freshness.py
--assert-grader [KLT]`). The version pin lives in exactly one place,
`KLT_VERSION` in `scripts/ci/check_signoff_freshness.py`; the CI `signoff`
job and `regenerate.sh` read it via `--print-version`. To bump the grader,
edit that one constant.

**Checklist doc (`--tiers-doc`) decision, 0.6.0 → 0.7.0 (issue #387).** The
grader is now graded against the checklist **bundled with the pinned wheel**
(`source_doc: docs/design-evidence-tiers.md` in the report), not a vendored copy.
The vendored `signoff/design-evidence-tiers.md` (upstream `08825416`) predated the
0.7.0 text for items 1, 2, 9 and 10 (klayout-tools#2718 added the artifact-anchored
generic form), so passing it with `--tiers-doc` would have graded those rows against
the old "no verb, any passing envelope" wording. Grading without the flag renders the
same 11-item T1 skeleton, so the flag and the vendored file were dropped.

**Rows whose verdict moved with the 0.7.0 re-grade** (3/11 → 6/11 met; item 4 then moved to met, 7/11, with issue #388; item 11 then moved to met, 8/11, with issue #389; item 6 then moved back to met, 9/11, with issue #435):

| Item | 0.6.0 | 0.7.0 | Cause |
|---|---|---|---|
| 1, 2, 9, 10 | unmet `no_evidence` | **met** | the attestations below |
| 6 | met | unmet `undersized_sample` | not caused by this change to the evidence: 0.7.0 grades the `klt yield` report's own `sample_size.verdict` (klayout-tools#2467), and the committed report's verdict is `insufficient` on a measurement. `sim/` records are append-only, so the row is reported as graded; closing it needs a larger campaign, tracked separately. **Moved back to `met` on 2026-12-19 (issue #435):** the manifest now cites the sufficiently sized campaign `20261219-163028-d45bfd82` with a detected negative control -- see the item-6 row below. |

## Block kind: `analog`

The manifest's `kind` is **`analog`** — this block is a single bandgap
voltage-reference core with no digital/synthesized partition, so it
satisfies only the Analog column of items 1, 2, 5, 7, and 11. Nothing in
this repo warrants `mixed-signal` today.

## The verdict, row by row

`klt signoff` renders every T1 item either `met` (a cited, freshly-pinned,
passing check backs it) or `unmet` with a `reason`. Today's committed
verdict is **9/11 met** — an honest mechanical reading, not a hand-read: it
is a mechanical reading, not a hand-read, and a manifest that renders a row
`unmet` with a stated reason (items 5 and 7) is worth more than prose nobody
re-verifies.

**A row can get better without getting to `met`, and that is visible here.**
Item 11 moved from `no_evidence` (nothing existed) to
`supply_spec_disclosed_tool_limitation` (the supply half computed and passing,
the missing-tie half blocked by a named, filed upstream tool gap) when issue
#281 landed, and to **`met`** when issue #389 declared real n-well `ties[]` on
klt 0.7.0. The `reason` moves are what say what would close a row.

**And a row can get *worse* without the artifact changing, which is why item
4 stayed `unmet` for as long as it did.** Issue #288 investigated the
`mismatch_count` 0 -> 12 diagnostic and found it was not a version-to-version
regression: on the then-installed `klt` build (0.5.0 snapshot) the verdict was
*nondeterministic* (762/1000 clean, 238/1000 a false `mismatch`) while the
committed `0` reproduced 1000/1000 on the build `layout/requirements.txt`
pins. That measurement is retained in
`layout/bandgap-core/combine-determinism/20260923-062919-1e38c62/`; the
upstream tool gap is klayout-tools#2374 (closed); the disposition is
`layout/matching-plan.md` Section 7ff. Issue #388 re-measured on the released
0.7.0 wheel and the false `mismatch` is gone (see the item-4 row), which is
what let the row close.

| Item | Verdict today | Why — and what would change it |
|---|---|---|
| 1 — Design sources | **met** | Cites `signoff/attest/item-1.evidence.json`, an artifact-anchored generic envelope pinning `signoff/attest/design-sources.inventory.json`: [`design/bandgap_core.sch`](../design/bandgap_core.sch), `error_amp.sch`, `startup_injector.sch` with their `.sym` symbols, and the three netlists derived from them in [`design/netlist/`](../design/netlist/). Each netlist is bound to the hash of the schematic it was derived from (`netlist.lock.json`), so a schematic edit without regenerating its netlist fails CI (`design_netlists.py --check-lock`, and `--check-regen` against a fresh `klt netlist` in the `pdk-smoke` job). Netlists are xschem 3.4.7 output (CI's pinned build; 3.4.4 leaves `expr()` unevaluated) with the machine-local `** sch_path:` / `** sym_path:` lines rewritten repo-relative, because `klt netlist --check` otherwise reports `drifted` on every other checkout (klayout-tools#3010, fix not yet released). |
| 2 — Layout | **met** | Cites `signoff/attest/item-2.evidence.json`, which pins the committed routed GDS `layout/bandgap-core/reports/20260923-070209-dbd57a9/bandgap_core_routed.gds` directly (the same stream items 3 and 11 pin), generated by `layout/bin/run-bandgap-routed-flow.sh`. `met` attests that this stream is the committed layout, not that it is LVS-clean (item 4) or free of rule gaps (see item 3). |
| 3 — DRC clean | **met** | Cites `layout/bandgap-core/reports/20260923-070209-dbd57a9/drc.json` — `status: clean`, `violation_count: 0`, `provenance.input.content_hash` pinning the committed `bandgap_core_routed.gds` byte-for-byte (independently re-verified: `sha256sum` of that GDS matches the pinned hash). Coverage disclosure, read from the report rather than assumed (this envelope predates the `deck_scope` field, so only two of the three item-3 disclosure fields are available): `rules_skipped` is empty, but `coverage.layers_in_stream_without_rules` is **not** — 8 layers this stream draws (`64/20`, `65/44`, `66/13`, `68/5`, `82/44`, `83/20`, `86/20`, `94/20`) carry no rule in the curated sky130 deck this run used. A "clean" from a deck with disclosed holes is disclosed here, not hidden. |
| 4 — LVS clean | **met** | Cites `layout/bandgap-core/reports/20261022-070000-e6e4be0/lvs.combined.json` (issue #388), produced by the released `klayout-tools` 0.7.0 wheel (`provenance.klt_version: 0.7.0`, KLayout 0.30.12) from the unmodified committed `lvs.combined.request.json`, with the request, `bandgap_core_routed.extract.spice` and `reference.spice` copied byte-for-byte from the item-2/3 record `20260923-070209-dbd57a9` into the new record so it is self-contained. `status: match`, `error_count: 0`; nets 14/14, devices 22/22, pins 13 matched. Its `provenance.input.content_hash` (`sha256:29937be4…`, the extract netlist) is non-null and pinned in the manifest; `klt signoff` re-hashes it (`input_verified: true`). The earlier `20260923-070209-dbd57a9`/`20260817-020222-13476b7` **LVS** reports (0.2.0, `provenance.input: null`) are untouched, append-only evidence and are no longer cited **by item 4**. **Determinism**: `layout/bandgap-core/combine-determinism/20261022-070000-e6e4be0/` repeats the same request 1000 times in-process under the 0.7.0 wheel, for both the as-committed build default and `combine_devices_max_attempts: 1`: 1000/1000 `status: match` in each, identical findings every time. The 238/1000 false `mismatch` seen on the 0.5.0 snapshot (klayout-tools#2374) does not occur on 0.7.0, so the verdict is citable. **Disclosures read from the report, not assumed.** (a) `mismatch_count` is 1 and `error_count` is 0: the one entry is a *warning*, `device.geometry_not_compared` for `RES_HIGH_PO` — KLayout declares a resistor's `A`/`L`/`P`/`W` secondary, so only `R` took part in the compare and the resistors' drawn geometry is **not** verified by this LVS (3 layout / 3 reference combined devices); it appears in all 1000 repeats and is not a flake (the determinism harness's `clean_fraction` of 0 reflects that warning, not a mismatch). The committed request is not changed to name `options.compare_parameters`, which would be a different, stricter claim than the one this row makes. (b) `power_connectivity.status` is `unchecked`, expected: the reference is a plain-element SPICE netlist (`reference.form: plain-element`) whose supplies take part in the ordinary compare. (c) `body_verification.status` is `unchecked`: the request is the pre-extracted-netlist form with no extraction deck, so nothing in this run says anything about device bodies / well taps either way. |
| 5 — Full corner verification vs a ratified spec | unmet `check_failed` | Cites 14 `klt sim`-shaped envelopes under [`sim/signoff-envelopes/`](../sim/signoff-envelopes/), one per (bench, ratified spec row), with `spec_rows."5"` declared in the manifest. **Route taken: wrap the existing corner records without re-simulating** (`sim/signoff-envelopes/emit_klt_sim_envelopes.py`, re-run by `regenerate.sh`): re-simulating every row would run on the batch fleet and collide with the open_pdks re-pin (#370/#395). Each envelope transcribes its record's values, limits and verdicts verbatim, tags measurements with `spec_row`, is pinned (`provenance.input.content_hash`) to the netlist snapshot the record simulated, and discloses in `mint` that it was minted, not produced by a live `klt sim` run. The minter refuses a record whose limit differs from the ratified bound. Record choice is mechanical: the newest multi-point record of each bench (so `startup-stability` is minted from the newest record `20261111-234331-ebc9a64b`, which passes — the same record the characterization report now cites, superseding `20261015-133821-9f956c4`). Graded failing rows: **1b** (post-layout `vref_min`), **3a/3b** (temperature coefficient, DR-009), **4b** (post-layout PSRR, #368). Covered and passing: 1a, 4a, 5a, 5c, 6a, 6b, 8a, 8b, 8c, 8d. Declared `gap`s: **1c** (Monte Carlo distribution row, graded by item 6), **2** (trim: code-sweep checks, not a corner table), **7** (area, a layout measurement). Not bound to any row and so left out of the envelopes (still in the records): measurement-validity guards, the bare-core control measurements, `vref_spread`/`t_abs_s`, and the `startup-time*` benches. Needs klt 0.8.0 (the grader pin moved from 0.7.0 for `spec_rows` / multi-citation item 5); no other item's verdict moved. Closes when the failing rows are fixed (#368/#315, DR-009) or re-minted under the #370 pin. |
| 6 — Statistical claims carry Monte Carlo evidence | **met** | Moved back from `unmet` `undersized_sample` on 2026-12-19 (issue #435). Cites `sim/monte-carlo-untrimmed/records/20261219-163028-d45bfd82-klt-yield.json` (pinned to the sample-set document named in its `samples` field; minted by `emit_klt_yield.py` through `klt yield` 0.10.0 with the `yield` extra, from record `20261219-163028-d45bfd82`): the `all`-config untrimmed-Vref mismatch campaign on the batch fleet, 13 000 draws at −40 °C and 5 000 each at 27 °C and 125 °C, of which 9 710 / 5 000 / 5 000 reached the operating solution. Sized from the superseded envelope's own `required_n`: every measurement reads `sample_size.verdict: sufficient` (observed CI half-width 0.0079 / 0.0047 / 0.0077 against the 0.01 target, which was not loosened), and each declares a seeded negative control graded `detected` (the same deck and seed with every device family's mismatch at 3× the PDK sigma: control yield 49.00% / 63.67% / 65.67% against nominal 80.99% / 97.20% / 91.92%). Empirical yield of the draws that reached the operating solution, against the ratified ±2 % window: 80.99% [80.19%, 81.76%]; 97.20% [96.70%, 97.64%]; 91.92% [91.13%, 92.66%] at −40 / 27 / 125 °C. The 3 290 cold draws that did not reach it are declared `censored` -- a startup observation (issue #10), not a mismatch one -- and `klt yield` flags the −40 °C set as not normal, so its parametric yield and Cpk there are indicative only. The 838-sample re-mint `20260923-062524-1e38c62` and the N = 20 smoke record `20261214-053054-83424b7a` stay committed untouched and are no longer cited by item 6. `met` says the Monte Carlo evidence is sufficiently sized and detects a degraded design; it is not an accuracy-conformance verdict (see "What item 6 means" above). |
| 7 — Post-layout verification | unmet `check_failed` | Cites `sim/pex-native/records/20261120-pdk-bound/pex-stdout.json` (pinned klt 0.8.0, `--measure-command` + `--reference-netlist`, injector-inclusive composed cell, 15/15 corners, batch fleet; **PDK-bound extraction** since issue #614 — `--pdk sky130A`, resistors as `sky130_fd_pr__res_high_po` with bulk/geometry/temperature behaviour, MOS kept on the local `g5v0d10v5` translation because the layout draws no `hvi` marker, #619) — the native `klt pex` `delta[]` shape, the *only* evidence kind this item accepts. **The row is cited while failing, and that is the point**: every pre-declared pilot delta exceeds its limit (`vref_27` −27.2…−28.2 mV against 5 mV; 45 of 45 graded deltas out of limit — `n_exceeded: 45`, `n_within: 0` in `sim/pex-native/records/20261106-pilot/graded-deltas.json`, limits in `sim/pex-native/delta-limits.json`), so the pinned grader renders `check_failed` — **not** `met`, and no longer `no_evidence`. **2026-11-14 (issue #542):** the manifest and pin wiring for this failing, command-measured report — which this row used to defer as an untested step — has now been done and measured. The pinned klayout-tools 0.8.0 **registry wheel** accepts the citation and grades it (exit 3, the documented “ran, at least one T1 item unmet”); `signoff/pinned-inputs.json` pins the record to the routed GDS its `provenance.input.content_hash` names (`role: layout` — the same stream items 2, 3 and 11 pin); and `scripts/ci/check_signoff_pins.py` re-hashes 25/25. The earlier `no_evidence` understated what this repo holds: the evidence exists and fails its declared limits, which is a different and more useful verdict than none. The T1 count is unchanged at 8 of 11 — this row was unmet before and is unmet now, for a better stated reason. **Body-bias disclosure, as the item's note requires** — read directly off `pex-stdout.json`, because the graded row exposes neither `citation` nor a `detail` block (`citation: null`, and no `detail` key at all; `citation.body_bias` is populated only on a `met` row — filed generically as klayout-tools#5692, which reproduces on current upstream as well as on the pinned wheel): `body_bias.status` is `"biased"`, `unbiased_device_count` is `0`, and `unbiased_nets` / `unbiased_pmos_body_nets` are both empty. The pilot's post-layout numbers **were** measured on a properly-biased netlist, so the deltas above are a statement about the extracted netlist's parasitics, not about a device body left with no DC bias path. `sim/output-voltage-tc-post-layout/parasitics-snapshot/*/bandgap_core_routed.pex.json` is still not citable here — it is a `klt extract --parasitics` output (`status: "extracted"`, no `delta[]`/`reference_netlist`/`corner_count`), and citing it would render `wrong_kind` at best. The row moves to `met` when the deltas come inside their limits; re-extraction at the #370 pin is **#540**, and a `--critical-net`/`--distributed-rc` second record investigating *why* they fail is **#541**. **2026-11-20 (issue #614):** the citation moved from `records/20261106-pilot/` to the PDK-bound record `records/20261120-pdk-bound/` (same GDS/reference/limits; `graded-deltas.json` there: `n_exceeded: 45`, `n_within: 0` — verdict unchanged `check_failed`, as this issue intended). The re-run closes the temperature-flat-resistor like-for-like gap the pilot's README disclosed: `vref_min` delta mean −32.741 → −34.876 mV, `vref_max` −23.119 → −22.561 mV, extracted-side box TC 136.5–212.0 → 145.0–226.8 ppm/degC, `vref_27` ≈ unchanged (−27.747 → −27.745 mV). Item 5's rows 1b/3b were re-minted from the same flag change's bench record (`sim/output-voltage-tc-post-layout/records/20261120-230509-7d59542`). The body-bias disclosure above was re-read off the new report: `body_bias.status` `"biased"`, `unbiased_device_count` 0. |
| 8 — Characterization report | **met** | Cites `signoff/evidence/characterization.generic.json` — a hand-rolled `kind: generic` envelope (the one item this wrapper is allowed to satisfy) asserting [`design/block-characterization-report.md`](../design/block-characterization-report.md): the aggregated, current, per-ratified-spec-row roll-up across corners, with disclosed FAILs (box-method TC, post-layout output accuracy, startup-time/-ramp, Trim) stated plainly rather than summarized away. The envelope's `provenance.input.content_hash` pins that report; `regenerate.sh` step 1 refreshes it mechanically whenever the report changes. |
| 9 — Testbenches shipped | **met** | Cites `signoff/attest/item-9.evidence.json`, pinning `testbench-inventory.json`: every `sim/` directory with an `experiment.json` or a `run_*.py` entry point, its testbench `.sch` and runner files each hash-pinned, the cold-start command (`python3 sim/bin/corner-run.py sim/<dir>` or the directory's runner), the PDK pin (`sim/pdk.json`, open_pdks `f6eeac7d…`) and tool versions. Directories that only hold derived records are listed under `record_only_directories`, not omitted. The harness scope is every git-tracked `sim/bin/*.py` module (derived by the generator from the tree, not a hard-coded list, plus `sim/pdk.json` and `sim/spiceinit`), so a new or edited shared bench module moves the item-9 hash (#602). `met` attests the testbenches are shipped and pinned, not that every cold start was re-run for this change. |
| 10 — Repo hygiene | **met** | Cites `signoff/attest/item-10.evidence.json`, pinning `repo-hygiene.inventory.json`: the root [`README.md`](../README.md), `LICENSE`, `.github/workflows/ci.yml` (triggers on push and pull_request), `.github/workflows/pdk-smoke.yml` and `package.json`, with the commands `ci.yml` runs. **Why `pdk-smoke.yml` is pinned here (issue #791).** Until #786 the PDK-gated smoke job lived in `ci.yml`, so its definition was covered by `ci.yml`'s hash; the split moved it into a workflow no attestation anchored, while the item-9 tool versions (`xschem`, built from source by `pdk-smoke.yml`) and item 1's `netlist-regeneration` check (`ci_job: pdk-smoke`) still cite it. Editing it -- the xschem tarball pin, the `ciel` pin, the PDK commit, the job steps -- failed nothing in the `checks` job. Widening what this item attests is a signoff decision rather than a trigger fix, so it was left out of #786 and is recorded here rather than in `spec/decision-records`: no spec value moved. The inventory's `ci` block still describes `ci.yml` alone; `pdk-smoke.yml` is pinned as a file (`role: pdk-smoke-workflow`), not as the every-push workflow. |
| 11 — Power delivery (structural) | **met** | Cites `layout/bandgap-core/erc/20261022-072429-9eb67913/erc.20260923-070209-dbd57a9.json` (pinned to the routed GDS's own `content_hash`, `input_verified: true`; produced by klt 0.7.0, pin in `layout/requirements-erc.txt`) **plus** item 4's `lvs.combined.json` (the pinned 0.7.0 report `20261022-070000-e6e4be0`, issue #388), the two-part citation item 11's analog column requires. The **supply half**: `VDD` and `VSS` each resolve to exactly one electrical island, zero `erc.unconnected_net`, zero `erc.supply_short`. The **tie half** (issue #389, clearing the old `supply_spec_disclosed_tool_limitation` / klayout-tools#2339 disclosure): two real `ties[]` entries, `nwell_tie_vdd` (5 wells) and `nwell_tie_vss` (3 wells), scoped per well class with `well_requires_boxes`, both in `erc_coverage.checked`, `skipped` empty, zero `erc.missing_tie`, no `ties_disclosure`. **Disclosed, as the report states it**: because the class of each well rests on the caller's boxes, both ties are listed in `power_delivery.ties_checked_by_well_assertion`; the grader does not verify the box assignment. The falsifiability evidence is the negative control committed in the same record (`erc.negative-control-nwell-swapped.20260923-070209-dbd57a9.json`: the same boxes declared to the opposite net, 8 of 8 wells flagged `erc.missing_tie`). The n-well count is 8 shapes (5 + 3), not the 4 + 2 earlier text under-counted. A ninth nwell shape added to the layout would match neither box list and would not be checked. Structural only: IR drop and EM are outside the item. The LVS half carries the same item-4 disclosures (`RES_HIGH_PO` geometry not compared; `body_verification` unchecked). The older records' reports (klt 0.6.0, `ties_disclosure`) are untouched append-only evidence. |

## Items 1, 2, 9 and 10: artifact-anchored attestations

These four items have no `klt` verb, and until klayout-tools#2718 the grader accepted
any passing envelope for them with no topical check, so this manifest left them
**uncited by deliberate choice** (citing an unrelated passing envelope to turn a row
green is the anti-pattern the manifest exists to prevent). Two things changed upstream:

- **klayout-tools#2718** (in 0.7.0): items 1, 2, 9 and 10 accept only a generic
  envelope that declares `t1_item`, pins the audited artifact by `provenance.input`
  path and `content_hash`, and is cited by a manifest entry pinning the same hash.
  The row is `met` only while the artifact still re-hashes to that value, and the
  citation carries an `artifact_binding` block saying what was bound.
- **klayout-tools#2844** adds `klt signoff --attest {1,9,10} --inventory <file>` to
  derive that envelope's status mechanically. **It is not in 0.7.0** (`klt signoff
  --help` on the pinned wheel has no `--attest`). `scripts/ci/attest_inventories.py`
  therefore writes the generic form itself; switch to the verb once a klayout-tools
  release carries it.

The chain for items 1, 9 and 10 is `manifest pin == envelope pin == sha256(inventory)`,
and every inventory entry `== sha256(file)`. `check_signoff_pins.py` verifies the
first link (offline, `checks` job) and `attest_inventories.py` (default mode, same
job, via `npm run check:signoff-pins`) rebuilds the inventories from the tree and
fails naming the stale one, so **editing any inventoried file, or adding a testbench
directory, fails CI** until `./signoff/regenerate.sh` is run and the result committed.
`scripts/ci/tests/test_attest_inventories.py` holds the negative controls. Item 2 skips
the inventory: its envelope pins the routed GDS, which `check_signoff_pins.py` re-hashes.

## Regenerating the evidence record

The order is **stage the inputs, regenerate, then stage the generated files
and commit them together with the inputs**:

```sh
git add sim/<bench>/records/<record>.json sim/<bench>/netlist-snapshots/<snapshot>.spice
./signoff/regenerate.sh
git add signoff/ sim/signoff-envelopes/
git commit
```

**Stage every new or changed item-5 corner record** (`sim/<bench>/records/*.json`)
**and its referenced netlist snapshot** (`sim/<bench>/netlist-snapshots/*.spice`)
before regeneration. Step 1c reads the newest corner records and pins the
snapshot bytes in the working tree. In step 2, `klt signoff` uses the Git
index to determine whether the snapshot path is tracked (klayout-tools#5857).

- A new, untracked snapshot grades `input_verified: null`. If you then
  commit that snapshot with the report, CI can verify the pin and grades it
  `true`.
- For a tracked snapshot, the grader hashes the working-tree bytes. An
  unstaged edit grades `true` if you re-mint the envelope against it.
  If you omit that edit from the commit, CI hashes the older bytes and
  grades the same citation `false`.

The local freshness check can pass in both cases because it sees the same
files and index as regeneration. Staging the intended record and snapshot
first puts those bytes in the commit with the generated files, so CI can
reproduce the local result.

If the freshness check reports `T1 item 5 (Full corner verification vs a
ratified spec): same verdict, citation drifted` after regeneration, use
`git status` and `git diff --cached` to check which inputs are staged
(issue #941, PR #939). Stage any missing inputs or edits, run
`./signoff/regenerate.sh` again, then stage and commit the generated files
with the inputs. If the intended inputs are already committed, start at
the regeneration step.

Exit code 3 (`tier: null`, some item `unmet`) is a **successful grader
run** — it is not an error; only exit 1 (manifest/doc/flag parse failure)
is. Gate on the payload, never the exit code (`klayout-tools`
`docs/cli/signoff.md` → "Exit codes and errors").

Regenerate whenever:

- a citation is added, removed, or its pinned artifact changes (the
  committed record and the manifest must tell the same story),
- a corner bench lands a new record (item 5 re-mints from the newest one:
  stage the record and its netlist snapshot first, as above),
- the klt pin is bumped,
- an inventoried file changes (a schematic, testbench, `sim/pdk.json`, the README, the CI workflow), or
- `design/netlist/` is refreshed after a schematic edit (`scripts/ci/design_netlists.py --write`, needs xschem 3.4.7 and the pinned PDK, then `./signoff/regenerate.sh`).

## Resolving a pin conflict

Any two changes that touch a pinned input (`sim/bin/**`, `scripts/ci/**`, a
testbench, a schematic, the CI workflow, …) each rewrite the same
`content_hash` lines under `signoff/`, so whichever lands second conflicts on
merge even though the code itself merges cleanly (issue #770: three consecutive
conflicts on PR #733, each costing a Doctor repair, a CI run and a re-review of
already-approved code). The conflict lands in some subset of these four
files:

| File | Who writes it |
|---|---|
| `attest/testbench-inventory.json` | `scripts/ci/attest_inventories.py --write` (step 1b) — every line is generator output |
| `attest/item-9.evidence.json` | same — every line is generator output |
| `block-manifest.json` | **mixed**: steps 1/1b/1c rewrite the item 1/2/5/8/9/10 pins; the item 3/4/6/7/11 citations, `block` and `kind` are written by hand or by other flows (`layout/bin/erc_signoff_citation.py`) and are only *preserved*, never re-derived, by regeneration |
| `signoff-report.json` | `klt signoff` (step 2) — every line is grader output |

The pins are **never hand-merged**. Neither side's hash is right — each
describes a pre-merge tree — and the only correct value is the one
`regenerate.sh` derives from the merged tree. So "resolving" means: keep git's
merge result (every cleanly merged edit from both parents), take either side of
each conflicting hash line just to get valid JSON, and let `regenerate.sh`
overwrite it:

```sh
git merge origin/main
git diff --name-only --diff-filter=U   # only the files above; code, docs or
                                       # signoff/README.md conflicting is a real
                                       # conflict — resolve that by hand first
T="$(mktemp -d)"
for f in $(git diff --name-only --diff-filter=U); do
  git show ":1:$f" > "$T/base"; git show ":2:$f" > "$T/ours"; git show ":3:$f" > "$T/theirs"
  git merge-file --ours "$T/ours" "$T/base" "$T/theirs"   # our side of each hunk (the side is irrelevant), clean merges from both kept
  cp "$T/ours" "$f" && git add "$f"
done
./signoff/regenerate.sh                # re-derives every pin from the merged tree, re-grades, re-verifies
npm run check:signoff-pins             # must pass before the merge is committed
git add signoff/ && git commit --no-edit
```

`signoff/pinned-inputs.json` can conflict the same way and takes the same
treatment. If step 1b's `design_netlists.py --check-lock` fails, a schematic
changed without its netlist: run `scripts/ci/design_netlists.py --write` (needs
xschem 3.4.7 and the pinned PDK), then `regenerate.sh` again.

Measured on the PR #733 incident (head `efddae92` onto main `68bb7d8c`,
2026-11-29): every conflict hunk in the four files was a single `content_hash`
line, `sim/bin/post_layout_common.py` auto-merged, and regeneration changed
exactly 10 lines versus the marker-resolved files — all of them `content_hash`
values. A second `regenerate.sh` run on the result left `git status` and
`git diff` empty.

**Never take a whole file blindly.** `git checkout --ours -- <file>` (or
`--theirs`) discards every cleanly merged edit in that file, and for the mixed
files regeneration cannot bring them back: `attest_inventories.py --write`
reads the item 11 citation from the manifest on disk and keeps it, so a
citation main re-pointed (as `ed876fe4` did) is silently reverted,
`check:signoff-pins` still passes (the older record exists and pins the same
GDS), and a second `regenerate.sh` run shows no diff — nothing detects the
loss. Reproduced on a scratch merge of a main that carried both a `sim/bin`
change and an item 11 re-point into PR #733's head: markers-only resolution
kept the new citation in the manifest and the re-graded report; whole-file
`--ours` on the manifest lost it with the pin check green and the second run
clean. A whole-file checkout is allowed only after `git diff :2:<file> :3:<file>`
shows that **every** difference between the two versions is a value
`regenerate.sh` rewrites — always the case for the three fully generated files,
never to be assumed for `block-manifest.json` or `pinned-inputs.json`.

**Step 2 needs the network.** `regenerate.sh` installs the pinned
`klayout-tools` wheel from the PyPI registry into a throwaway venv (see
"Grader distribution discipline" — it deliberately refuses any `klt` already on
PATH). Steps 1, 1b and 1c are offline: run them by hand (step 1 is the inline
Python block in the script; 1b and 1c are
`python3 scripts/ci/design_netlists.py --check-lock`,
`python3 scripts/ci/attest_inventories.py --write` and
`python3 sim/signoff-envelopes/emit_klt_sim_envelopes.py --write`) and every
pin is right while the item 11 citation is still preserved — but
`signoff-report.json` can only be produced by the grader. It then stays stale,
and CI's `signoff` job fails closed on the byte-compare (`T1 item 9 … same
verdict, citation drifted`). Do not hand-edit the report or grade it with a
non-registry `klt`: the merge has to be finished from a host that can reach
the registry.

## Fleet context

The fleet roll-up that consumes this manifest is `2AMLogic/2am#956`
(`klt signoff --fleet`). This repo's `block` value (`sky130-bandgap`) is
that roll-up's identity for this row.
