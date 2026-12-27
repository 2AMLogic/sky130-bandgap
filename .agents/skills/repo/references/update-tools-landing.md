# `/repo:update-tools` Reference — Landing (step 5)

Companion to `commands/repo/update-tools.md` (steps 4–5). Read item 1 in step 4, before applying the update, then finish the remaining landing procedure in step 5. The default landing behavior and explicit confirmation for pushing the `tooling/…` branch stay inline in the command.

## Land Loom output mode

When step 4 used Loom's output mode, inspect and stage the changes in
`$LOOM_STAGE`. Check that the index is clean before staging. Use only the
verified paths from the updater's printed `git --literal-pathspecs add`
allowlist. Review the full staged diff in `$LOOM_STAGE` with
`git diff --cached`, and use `git diff --cached --numstat` for the flagged
paths described in item 2. Reapply any confirmed local patches there and
repeat the review before committing. If the updater reported no managed
output and the staging checkout is clean, remove that worktree and report
the no-op. Check the install metadata before claiming that the requested
version is current.

Set `MSG` to `chore(loom): resync installed Loom to v<new>` as in item 3.
After reviewing the staged paths and metadata, run this block. It uses the
detached staging worktree for the commit and transfers the reviewed commit
to the branch selected in step 4.

```bash
[ "$(git -C "$LOOM_STAGE" rev-parse HEAD)" = "$LOOM_BASE" ] || exit 1
LOOM_TREE="$(git -C "$LOOM_STAGE" write-tree)" || exit 1
[ "$LOOM_TREE" != "$(git -C "$LOOM_STAGE" rev-parse 'HEAD^{tree}')" ] || exit 1
git -C "$LOOM_STAGE" commit -m "$MSG" || exit 1
LOOM_COMMIT="$(git -C "$LOOM_STAGE" rev-parse HEAD)" || exit 1
[ "$(git -C "$LOOM_STAGE" rev-parse "$LOOM_COMMIT^")" = "$LOOM_BASE" ] || exit 1
[ "$(git -C "$LOOM_STAGE" rev-parse "$LOOM_COMMIT^{tree}")" = "$LOOM_TREE" ] || exit 1

[ "$(git -C "$LAND" symbolic-ref HEAD)" = "$LOOM_BRANCH" ] || exit 1
[ "$(git -C "$LAND" rev-parse HEAD)" = "$LOOM_BASE" ] || exit 1
LAND_STATUS="$(git -C "$LAND" status --porcelain)" || exit 1
[ -z "$LAND_STATUS" ] || exit 1
git -C "$LAND" merge --ff-only "$LOOM_COMMIT" || exit 1
[ "$(git -C "$LAND" rev-parse HEAD)" = "$LOOM_COMMIT" ] || exit 1
git -C "$LAND" worktree remove "$LOOM_STAGE" || exit 1
rmdir "$LOOM_STAGE_ROOT"
```

If the branch moved or the landing failed, preserve the staging worktree
and report the failure. After landing, read `$LAND/.loom/install-metadata.json`
and confirm the installed version. If cleanup fails after the fast-forward,
report the landed commit and the staging path. A tooling-branch push and PR
still require the confirmation in item 3.

## Direct updates

1. **Isolate the installer's footprint.** Snapshot `$LAND`'s working tree
   *before* running the installer so a pre-existing dirty tree is never folded
   into the update commit. **Use a literal, spelled-out scratch path — never a
   `$(mktemp)`-assigned shell variable — as the `>` redirect target.** In a
   Loom-managed repo the destructive-write guard denies a write whose target
   is an unexpanded shell variable outright, because it cannot statically
   resolve where the write lands (fail-closed, #4921/#4178); a literal path
   sidesteps that ambiguity entirely, so do not "clean this back up" into
   `$pre`/`$post`/`$changed` variables for readability. Prefer the session's
   own scratchpad directory when the agent has one; otherwise spell out a
   `/tmp/...` path directly:

   In step 4, after confirmation and before applying each tool's update, run:

   ```bash
   git -C "$LAND" status --porcelain | sed 's/^...//' | sort > /tmp/update-tools-pre.txt
   ```

   After the updater runs, continue in step 5 with the saved pre-update list:

   ```bash
   git -C "$LAND" status --porcelain | sed 's/^...//' | sort > /tmp/update-tools-post.txt
   # Paths the installer actually changed = post minus pre:
   comm -13 /tmp/update-tools-pre.txt /tmp/update-tools-post.txt > /tmp/update-tools-changed.txt
   # Stage ONLY those paths — never `git add -A`:
   git -C "$LAND" add -- $(cat /tmp/update-tools-changed.txt)
   ```

   Stage **only** those paths — the block's last line — never
   `git add -A`. If `/tmp/update-tools-changed.txt` is empty the installer was
   a no-op (that `add` then stages nothing) — report "already current" and
   skip the commit for that tool.

   **This recipe is unchanged whether step 4 ran a resync or a full installer
   re-run for a `layout_version` bump** — `post − pre` captures whatever the
   installer actually touched either way, moved/new/rewired files included; a
   real Repo Skills `layout_version` re-run staged 39 files this way with no
   change to the recipe itself.

2. **Cross-check the flagged set before committing.** Staging is the last point
   at which a dropped repo-local patch is still cheap to recover, so show the
   per-file diffstat and the net line delta of everything the installer
   touched:

   ```bash
   git -C "$LAND" diff --stat --cached -- $(cat /tmp/update-tools-changed.txt)
   # Net line delta per changed file (added - removed), most-negative first —
   # a resync that dropped a local patch shows up as a large negative number:
   git -C "$LAND" diff --numstat --cached -- $(cat /tmp/update-tools-changed.txt) \
     | awk '{printf "%+d\t%s\n", $(1) - $(2), $(3)}' | sort -n
   ```

   **Any file from step 4's `LOCAL MODIFICATIONS` set whose net delta is
   negative must be called out by name in the landing summary** — e.g.
   `roles/guide.md: -81 lines — flagged local modification was overwritten;
   re-apply before committing`. Never let it land silently. If the operator
   chose *apply and re-patch*, re-apply the patch **now**, before the commit,
   and re-run the two commands above until that file is no longer
   net-negative; if the patch will not re-apply cleanly, stop and report
   rather than committing the loss.

   A net-negative file that was **not** in the flagged set is normally a
   genuine upstream trim — mention it in the summary, but it needs no action.
   If step 4 flagged nothing, say so explicitly ("no repo-local modifications
   flagged") so the absence is a reported result rather than an unasked
   question.

3. **Commit + land on the checkout step 4 selected — without ever committing
   straight to the default branch.**

   A confirmed bump is safe to fast-forward-merge into *local* `$DEFAULT` on an
   unprotected repo (the `default` shape, unchanged below). But when
   `<this-repo>`'s default branch carries a PR-required ruleset or legacy
   branch protection, that local merge is a dead end: the resulting commit
   cannot be pushed straight to `$DEFAULT`, and the only way out by hand is to
   cherry-pick it onto a fresh branch off `origin/$DEFAULT`, open a PR, and
   reset local `$DEFAULT` afterwards (repo#530). That is why step 4 selected
   the checkout *before* the update ran: on the `tooling` shape the updater,
   the footprint snapshot and the commit all happen in the worktree, so
   neither local `$DEFAULT` nor the feature branch the run started on is ever
   written to. Exactly one of the three blocks below fires, keyed on
   `$LAND_SHAPE`:

   ```bash
   MSG="chore(tooling): update <tool> <old>→<new>"
   # Commit-drift update (version identical on both sides): <old>→<new> would
   # read "0.9.0→0.9.0" and say nothing. Use the installed commits instead:
   #   chore(tooling): update <tool> 0.9.0 (abc1234→def5678)
   #
   # Loom is the exception — use its own recognized subject (see below):
   #   MSG="chore(loom): resync installed Loom to v<new>"
   ```

   **Loom's commit subject is not negotiable.** Loom's
   `resync-installed.sh` local-divergence guard trusts an installed file only
   when its last commit subject matches `RESYNC_COMMIT_SUBJECT_RE`, and the
   generic `chore(tooling): update …` subject does not match. Commit a Loom
   update with a subject that does, and every other tool keeps the generic one:

   | Tool | `$MSG` |
   |------|--------|
   | Loom | `chore(loom): resync installed Loom to v<new>` |
   | Repo Skills, Anvil, kicad-tools | `chore(tooling): update <tool> <old>→<new>` |

   `<new>` must be a plain `X.Y.Z` — the regex is end-anchored, so nothing but
   an optional ` (#N)` may follow it. This also covers the commit-drift case:
   if Loom's version is identical on both sides, still emit the `v<new>` form,
   because the regex has no sha form. (Companion issue proposing a
   content-based guard: rjwalters/loom#12618.)

   **Shape `default` — unprotected, and on the default branch — the original
   flow, unchanged:**

   ```bash
   if [ "$LAND_SHAPE" = "default" ]; then
     # On the default branch, and it takes a plain push: commit on a
     # short-lived branch, then fast-forward merge it in — lands on the
     # default branch without a straight-to-main commit.
     tmp="tooling/update-<tool>-<new>"
     git -C "$LAND" checkout -b "$tmp"
     git -C "$LAND" commit -m "$MSG"
     git -C "$LAND" checkout "$DEFAULT"
     git -C "$LAND" merge --ff-only "$tmp"
     git -C "$LAND" branch -d "$tmp"
   fi
   ```

   **Shape `feature` — on a feature branch, and no `--branch` was passed:**

   ```bash
   if [ "$LAND_SHAPE" = "feature" ]; then
     # Commit here and report where it landed — do NOT switch branches
     # mid-session and disturb the user's working state.
     git -C "$LAND" commit -m "$MSG"
     echo "Landed the update on '$CUR' (not '$DEFAULT') — you are on a feature branch."
   fi
   ```

   An explicit `--branch` never reaches this block: step 4 routed it to the
   `tooling` shape whatever the current branch is (repo#1404).

   **Shape `tooling` — the default branch is protected, or `--branch` forced
   it from either branch:**

   ```bash
   if [ "$LAND_SHAPE" = "tooling" ]; then
     git -C "$LAND" commit -m "$MSG"
     echo "Landed on '$BRANCH' in $LAND instead of '$CUR' ($PROTECTION_SOURCE)."
   fi
   ```

   Fast-forward-merging into local `$DEFAULT` here would be worse than useless
   — the commit would exist only where the operator cannot push it, and
   recovering means exactly the manual cherry-pick-and-reset repo#530
   describes. Skipping straight to a branch avoids ever creating that
   unpushable commit.

   **Pushing the `tooling/…` branch and opening the PR happens only on
   explicit operator confirmation — never automatically:**

   ```bash
   # $BRANCH here is the name re-derived from $WT in step 4 — the actual local
   # branch — so this pushes the right refspec on both worktree paths. Using
   # the requested `tooling/update-…` name on the worktree.sh path would fail
   # with `src refspec … does not match any`, since the branch there is
   # `feature/tooling/update-…`.
   git -C "$WT" push -u origin "$BRANCH"
   gh pr create --head "$BRANCH" --base "$DEFAULT" --title "$MSG" \
     --body "Automated tool bump via /repo:update-tools (Safety Rule 5 carve-out)."
   ```

   This is a **narrow carve-out of Safety Rule 5** ("never push"), scoped to
   the `tooling/…` branch alone, confirmed by the operator each time — not a
   repeal of the rule. Rule 5's prohibition on pushing `$DEFAULT` itself is
   unchanged: nothing in this path ever pushes `$DEFAULT`, protected or not.

4. **Report** the resulting commit (`git -C "$LAND" log --oneline -1`), the
   flagged-set outcome from item 2, which `$LAND_SHAPE` was taken and why
   (`default` / `feature` / `tooling` — on `tooling`, quote
   `$PROTECTION_SOURCE` as the detector set it, e.g. "ruleset rule(s):
   pull_request", and name `$BRANCH`, the branch actually landed on, which
   the `worktree.sh` path `feature/`-prefixes), and — for the two shapes that
   stop at a local commit (`default`, `feature`) — a reminder that it has
   **not** been pushed (run `git push` explicitly to share it). The `tooling`
   shape's PR, once opened, is already shared; report its URL instead of a
   push reminder.
