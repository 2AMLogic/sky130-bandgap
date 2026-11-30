#!/usr/bin/env python3
"""Unit coverage for the CI workflow's merge-queue readiness and trigger split
(issues #609, #786).

This repo's required checks (ruleset `required-checks`) are the two contexts
reported by the `checks` and `signoff` jobs of .github/workflows/ci.yml. When
the repo joins a merge queue, GitHub fires `merge_group` (`checks_requested`)
events instead of `pull_request` ones -- so the workflow must declare the
`merge_group` trigger, and every required job must run on it. The failure
mode the queue punishes hardest is silent: a job whose `if:` evaluates false
on a merge_group run is *skipped*, and a skipped required check can stall or
wedge the queue entry rather than fail it loudly.

The PDK-gated smoke job lives in its own workflow,
.github/workflows/pdk-smoke.yml. It is opt-in -- nightly, manual dispatch, or
the `run-pdk-smoke` label -- and that label is why *some* workflow has to
listen for PR `labeled` events. While the listener sat in ci.yml, every label
write on a PR (Loom's lifecycle labels included) re-ran `checks` and `signoff`
at an unchanged head, flipping a green PR back to pending under the Judge and
bouncing the review (issues #783, #786).

What this file pins against the committed workflows:

  1. `merge_group` is declared as a trigger of ci.yml, unfiltered (no
     branches/paths/types) -- without it the operator's `repo-ruleset-policy.py
     --merge-queue-repo` verdict stays `queue=REFUSED`.
  2. `checks` and `signoff` carry no job-level `if:` at all, so nothing can
     evaluate false on a queue entry.
  3. ci.yml never fires on a label event: its `pull_request` types are exactly
     the ones that follow a new head or a (re)opened PR, so no label write can
     re-run the required jobs (issue #786).
  4. `pdk-smoke` lives only in pdk-smoke.yml, which declares the `schedule`
     and `workflow_dispatch` triggers and PR `labeled` + `synchronize`. Its
     `if:` runs for those events and, on a PR, only when the PR carries
     `run-pdk-smoke` and the event is not some other label being written. The
     expression never admits a merge_group event and the file does not declare
     that trigger: the job pulls a ~1 GB PDK, which must not run on every
     queue entry (issue #609).

Both workflows are parsed with a small indentation walker (stdlib only -- CI
installs no PyYAML). Every invariant lives in one function,
`assert_triggers_split(ci_text, pdk_smoke_text)`, so the negative controls
below can feed it mutated copies of the real workflows and watch it fail: the
committed repo state never exhibits these regressions, so -- as in
test_check_signoff_pins.py -- the cases that prove the guard works cannot live
in the repo's own files.

Run directly (`python3 scripts/ci/tests/test_ci_workflow_triggers.py`) or via
`npm run test:unit`.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
CI_WORKFLOW_PATH = REPO_ROOT / ".github" / "workflows" / "ci.yml"
PDK_SMOKE_WORKFLOW_PATH = REPO_ROOT / ".github" / "workflows" / "pdk-smoke.yml"

# The jobs whose contexts the repo's ruleset marks required (issue #609).
REQUIRED_QUEUE_JOBS = ("checks", "signoff")

# pdk-smoke is opt-in by design; its `if:` must never admit a queue entry.
OPT_IN_JOB = "pdk-smoke"
OPT_IN_LABEL = "run-pdk-smoke"
OPT_IN_WORKFLOW = "pdk-smoke.yml"

# PR event types that fire without a new head: a label write on an unchanged
# head must not re-run the required jobs (issue #786).
LABEL_EVENT_TYPES = frozenset({"labeled", "unlabeled"})
# The PR event types ci.yml must keep running on: a new head, or a (re)opened PR.
REQUIRED_PR_TYPES = frozenset({"opened", "synchronize", "reopened"})


def _section_lines(text: str, key: str) -> list[tuple[int, str]]:
    """Return (indent, stripped content) for each non-blank, non-comment line
    inside the body of a top-level `key:` block, in file order. The walk stops
    at the next zero-indent line (the next top-level key)."""
    lines = text.splitlines()
    start = None
    for i, line in enumerate(lines):
        if re.match(rf"^{re.escape(key)}:\s*(#.*)?$", line):
            start = i + 1
            break
    assert start is not None, f"no top-level `{key}:` block found"
    body: list[tuple[int, str]] = []
    for line in lines[start:]:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        indent = len(line) - len(line.lstrip())
        if indent == 0:
            break
        body.append((indent, line.strip()))
    return body


def triggers(text: str) -> dict[str, list[str]]:
    """Map each `on:` trigger to its child lines (empty list = bare trigger)."""
    result: dict[str, list[str]] = {}
    current: str | None = None
    for indent, content in _section_lines(text, "on"):
        if indent <= 2:
            current = content.partition(":")[0].strip()
            result[current] = []
        elif current is not None:
            result[current].append(content)
    return result


def pull_request_types(text: str) -> set[str]:
    """The `types:` list of the `pull_request` trigger (empty for a bare trigger)."""
    types: set[str] = set()
    for line in triggers(text).get("pull_request", []):
        match = re.match(r"types:\s*\[(.*)\]\s*$", line)
        if match:
            types |= {t.strip().strip("'\"") for t in match.group(1).split(",") if t.strip()}
    return types


def job_ifs(text: str) -> dict[str, str | None]:
    """Map each top-level job key to its job-level `if:` expression.

    Block scalars (`if: >-`) are folded with their continuation lines. `None`
    means the job has no `if:` at all.
    """
    result: dict[str, str | None] = {}
    current: str | None = None
    in_if = False
    for indent, content in _section_lines(text, "jobs"):
        if indent <= 2:
            current = content.rstrip(":").strip()
            result[current] = None
            in_if = False
        elif indent == 4 and current is not None:
            if content.startswith("if:"):
                result[current] = content.partition(":")[2].strip()
                in_if = True
            else:
                in_if = False
        elif indent > 4 and current is not None and in_if:
            result[current] += "\n" + content
    return result


def assert_triggers_split(ci_text: str, pdk_smoke_text: str) -> None:
    """Raise AssertionError unless the two workflows keep the required checks
    and the label listener apart."""
    trig = triggers(ci_text)
    assert "merge_group" in trig, (
        "ci.yml must declare the merge_group trigger: GitHub's merge queue "
        "fires merge_group (checks_requested) events, and without the "
        "trigger the queue has no checks to await "
        "(repo-ruleset-policy.py: queue=REFUSED ... no merge_group; "
        "issue #609)"
    )
    assert trig["merge_group"] == [], (
        "merge_group must stay unfiltered (no branches/paths/types): the "
        "queue's entries must reach every required job (issue #609)"
    )
    jobs = job_ifs(ci_text)
    for job in REQUIRED_QUEUE_JOBS:
        assert job in jobs, f"required job `{job}` missing from ci.yml"
        assert jobs[job] is None, (
            f"required job `{job}` must not carry a job-level `if:`: one "
            "that evaluates false on a merge_group run would silently drop "
            "the required check, not pass it (issue #609)"
        )
    assert OPT_IN_JOB not in jobs, (
        f"`{OPT_IN_JOB}` must live only in {OPT_IN_WORKFLOW}: a copy in ci.yml "
        "would run the ~1 GB PDK job on every push of a labelled PR on top of "
        "the one started there (issue #786)"
    )

    ci_types = pull_request_types(ci_text)
    assert not (LABEL_EVENT_TYPES & ci_types), (
        f"ci.yml must not listen for label events (found {sorted(LABEL_EVENT_TYPES & ci_types)} "
        f"in pull_request.types): every label write would re-run the required "
        "`checks` and `signoff` jobs at an unchanged head and flip a green PR "
        "back to pending under the Judge; the `run-pdk-smoke` listener belongs "
        f"to {OPT_IN_WORKFLOW} (issue #786)"
    )
    assert REQUIRED_PR_TYPES <= ci_types, (
        f"ci.yml must keep running on {sorted(REQUIRED_PR_TYPES)} (missing "
        f"{sorted(REQUIRED_PR_TYPES - ci_types)}): they are the PR events that "
        "deliver a new head or a (re)opened PR to the required jobs (issue #786)"
    )

    opt_trig = triggers(pdk_smoke_text)
    for name in ("schedule", "workflow_dispatch"):
        assert name in opt_trig, (
            f"{OPT_IN_WORKFLOW} must declare the `{name}` trigger: the nightly "
            "cron and manual dispatch are two of the job's three entry points "
            "(issue #786)"
        )
    assert "merge_group" not in opt_trig, (
        f"{OPT_IN_WORKFLOW} must not declare merge_group: the job pulls a "
        "~1 GB PDK and is not a required queue context (issue #609)"
    )
    opt_types = pull_request_types(pdk_smoke_text)
    assert {"labeled", "synchronize"} <= opt_types, (
        f"{OPT_IN_WORKFLOW} must listen for PR `labeled` (adding "
        f"`{OPT_IN_LABEL}` starts the job) and `synchronize` (a later push to a "
        f"PR carrying it re-runs the job); missing "
        f"{sorted({'labeled', 'synchronize'} - opt_types)} (issue #786)"
    )
    assert "unlabeled" not in opt_types, (
        f"{OPT_IN_WORKFLOW} must not listen for `unlabeled`: removing the label "
        "starts nothing (issue #786)"
    )
    opt_in_if = job_ifs(pdk_smoke_text).get(OPT_IN_JOB)
    assert opt_in_if, (
        f"`{OPT_IN_JOB}` must keep its opt-in `if:`; without one it would "
        "run on every PR push (issue #609)"
    )
    assert "merge_group" not in opt_in_if, (
        f"`{OPT_IN_JOB}` must stay opt-in (nightly/dispatch/label only): "
        "admitting merge_group would run its ~1 GB PDK job on every queue "
        "entry (issue #609)"
    )
    for event in ("schedule", "workflow_dispatch"):
        assert f"github.event_name == '{event}'" in opt_in_if, (
            f"`{OPT_IN_JOB}` must run on `{event}` events (issue #786)"
        )
    assert (
        f"contains(github.event.pull_request.labels.*.name, '{OPT_IN_LABEL}')"
        in opt_in_if
    ), (
        f"`{OPT_IN_JOB}` must require the PR to carry `{OPT_IN_LABEL}`: without "
        "it every PR push would pull the ~1 GB PDK (issue #786)"
    )
    assert "github.event.action != 'labeled'" in opt_in_if and (
        f"github.event.label.name == '{OPT_IN_LABEL}'" in opt_in_if
    ), (
        f"`{OPT_IN_JOB}` must treat `labeled` differently from `synchronize`: "
        f"only a `labeled` event whose label is `{OPT_IN_LABEL}` may start the "
        "job. Without that guard, writing any other label onto a PR that "
        "already carries the opt-in label starts the ~1 GB PDK job "
        "(issue #786)"
    )


class TriggerSplitTest(unittest.TestCase):
    """Committed state passes; mutated regressions fail (issues #609, #786)."""

    def setUp(self) -> None:
        self.ci = CI_WORKFLOW_PATH.read_text()
        self.pdk_smoke = PDK_SMOKE_WORKFLOW_PATH.read_text()

    def assert_ci_mutation_fails(self, mutated: str) -> None:
        self.assertNotEqual(mutated, self.ci, "mutation changed nothing")
        with self.assertRaises(AssertionError):
            assert_triggers_split(mutated, self.pdk_smoke)

    def assert_pdk_smoke_mutation_fails(self, mutated: str) -> None:
        self.assertNotEqual(mutated, self.pdk_smoke, "mutation changed nothing")
        with self.assertRaises(AssertionError):
            assert_triggers_split(self.ci, mutated)

    def test_committed_workflows_pass(self) -> None:
        assert_triggers_split(self.ci, self.pdk_smoke)

    # --- ci.yml: merge-queue readiness (issue #609) ------------------------

    def test_removing_merge_group_trigger_fails(self) -> None:
        self.assert_ci_mutation_fails(re.sub(r"(?m)^  merge_group:\n", "", self.ci))

    def test_filtering_merge_group_trigger_fails(self) -> None:
        self.assert_ci_mutation_fails(
            self.ci.replace("  merge_group:\n", "  merge_group:\n    branches: [main]\n")
        )

    def test_if_on_required_job_fails(self) -> None:
        self.assert_ci_mutation_fails(
            self.ci.replace(
                "jobs:\n"
                "  checks:\n"
                "    name: Repo checks (headless, no PDK)\n",
                "jobs:\n"
                "  checks:\n"
                "    name: Repo checks (headless, no PDK)\n"
                "    if: github.event_name == 'pull_request'\n",
            )
        )

    # --- ci.yml: no label listener (issue #786) ----------------------------

    def test_label_event_in_ci_pull_request_types_fails(self) -> None:
        for event in sorted(LABEL_EVENT_TYPES):
            with self.subTest(event=event):
                self.assert_ci_mutation_fails(
                    self.ci.replace(
                        "    types: [opened, synchronize, reopened]\n",
                        f"    types: [opened, synchronize, reopened, {event}]\n",
                    )
                )

    def test_dropping_required_pr_event_from_ci_fails(self) -> None:
        for event in sorted(REQUIRED_PR_TYPES):
            with self.subTest(event=event):
                rest = sorted(REQUIRED_PR_TYPES - {event})
                self.assert_ci_mutation_fails(
                    self.ci.replace(
                        "    types: [opened, synchronize, reopened]\n",
                        f"    types: [{', '.join(rest)}]\n",
                    )
                )

    def test_pdk_smoke_job_back_in_ci_fails(self) -> None:
        self.assert_ci_mutation_fails(
            self.ci.replace(
                "\njobs:\n",
                f"\njobs:\n  {OPT_IN_JOB}:\n"
                "    if: github.event_name == 'schedule'\n",
            )
        )

    # --- pdk-smoke.yml: opt-in only (issues #609, #786) --------------------

    def test_pdk_smoke_if_admitting_merge_group_fails(self) -> None:
        self.assert_pdk_smoke_mutation_fails(
            self.pdk_smoke.replace(
                "github.event_name == 'schedule' ||",
                "github.event_name == 'merge_group' ||\n"
                "      github.event_name == 'schedule' ||",
            )
        )

    def test_pdk_smoke_merge_group_trigger_fails(self) -> None:
        self.assert_pdk_smoke_mutation_fails(
            self.pdk_smoke.replace("\njobs:\n", "\n  merge_group:\n\njobs:\n")
        )

    def test_removing_pdk_smoke_if_fails(self) -> None:
        self.assert_pdk_smoke_mutation_fails(
            re.sub(
                r"(?m)^    if: >-\n"
                r"(^      .*\n)+",
                "",
                self.pdk_smoke,
                count=1,
            )
        )

    def test_pdk_smoke_ungated_label_fails(self) -> None:
        self.assert_pdk_smoke_mutation_fails(
            self.pdk_smoke.replace(
                " &&\n"
                f"       (github.event.action != 'labeled' || "
                f"github.event.label.name == '{OPT_IN_LABEL}'))",
                ")",
            )
        )

    def test_removing_labeled_from_pdk_smoke_pull_request_fails(self) -> None:
        self.assert_pdk_smoke_mutation_fails(
            self.pdk_smoke.replace(
                "    types: [labeled, synchronize]\n", "    types: [synchronize]\n"
            )
        )

    def test_unlabeled_in_pdk_smoke_pull_request_fails(self) -> None:
        self.assert_pdk_smoke_mutation_fails(
            self.pdk_smoke.replace(
                "    types: [labeled, synchronize]\n",
                "    types: [labeled, unlabeled, synchronize]\n",
            )
        )

    def test_removing_scheduled_or_dispatch_trigger_fails(self) -> None:
        for trigger in ("schedule", "workflow_dispatch"):
            with self.subTest(trigger=trigger):
                self.assert_pdk_smoke_mutation_fails(
                    re.sub(
                        rf"(?m)^  {trigger}:.*\n(    .*\n)*", "", self.pdk_smoke, count=1
                    )
                )


if __name__ == "__main__":
    unittest.main()
