#!/usr/bin/env python3
"""Unit coverage for `sim_common.new_record_id()` (issue #752).

`new_record_id()` is the one `<date>-<time>-<sha>` record-id stamp every
record-producing runner mints a record with. Until #752 it lived in
`injector_common.py` (the psrr-injector family's sibling module), the TC
candidate runner imported it across families, and eight other runners each
hand-rolled the same three lines (`cr.git_state()`, one aware UTC
`datetime.now()`, the f-string). It now lives in `sim_common`, next to the
`setup_record_paths()` that consumes the id, and `injector_common` re-exports
it so the psrr-injector benches and their tests keep importing it from there.

Properties pinned:

  * the return shape is `(record_id, git_info, now)`;
  * `record_id` is exactly the returned timestamp as `YYYYMMDD-HHMMSS`, a
    hyphen, and the returned SHA -- one timestamp reading, one git reading;
  * `now` is timezone-aware UTC;
  * `git_info` is whatever `corner-run.py`'s `git_state()` returned, complete
    and unfiltered, for a clean and for a dirty tree alike;
  * the git state is read at call time through the shared `corner_run`
    module, which is the module object `injector_common._cr()` returns -- so
    the psrr-injector tests' existing `git_state` mock still controls it;
  * `injector_common.new_record_id` IS `sim_common.new_record_id`.
"""

from __future__ import annotations

import re
import sys
import unittest
from datetime import timedelta, timezone
from pathlib import Path
from unittest import mock

SIM_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SIM_DIR / "bin"))
sys.path.insert(0, str(SIM_DIR.parent / "scripts" / "ci"))

import injector_common  # noqa: E402
import sim_common  # noqa: E402

#: What `corner-run.py::git_state()` returns for a clean checkout, and for
#: a dirty one on a branch (the three keys it always carries).
CLEAN = {"sha": "abc1234", "branch": "main", "dirty": False}
DIRTY = {"sha": "def5678", "branch": "feature/x", "dirty": True}

#: `<YYYYMMDD>-<HHMMSS>-<short sha>`
RECORD_ID_RE = re.compile(r"^\d{8}-\d{6}-[0-9a-f]{7,40}$")


class NewRecordIdTests(unittest.TestCase):
    def call(self, git_info):
        """`sim_common.new_record_id()` with `git_state` returning `git_info`;
        returns `((record_id, git_info, now), the mock)`."""
        cr = sim_common.load_corner_run()
        with mock.patch.object(cr, "git_state", return_value=git_info) as git_state:
            result = sim_common.new_record_id()
        return result, git_state

    def test_returns_id_git_info_and_one_aware_utc_timestamp(self):
        (record_id, git_info, now), git_state = self.call(CLEAN)

        self.assertEqual(git_state.call_count, 1)
        self.assertIs(git_info, CLEAN)
        self.assertEqual(now.tzinfo, timezone.utc)
        self.assertEqual(now.utcoffset(), timedelta(0))
        self.assertEqual(record_id, f"{now:%Y%m%d}-{now:%H%M%S}-{git_info['sha']}")

    def test_id_is_date_time_sha(self):
        (record_id, _git_info, now), _ = self.call(CLEAN)

        self.assertRegex(record_id, RECORD_ID_RE)
        date, time_, sha = record_id.split("-")
        self.assertEqual(date, f"{now:%Y%m%d}")
        self.assertEqual(time_, f"{now:%H%M%S}")
        self.assertEqual(sha, CLEAN["sha"])

    def test_clean_and_dirty_git_metadata_pass_through_complete(self):
        for git_info in (CLEAN, DIRTY):
            with self.subTest(git_info=git_info):
                (record_id, returned, now), _ = self.call(git_info)
                self.assertIs(returned, git_info)
                self.assertEqual(
                    returned, {"sha": git_info["sha"], "branch": git_info["branch"], "dirty": git_info["dirty"]}
                )
                self.assertEqual(record_id, f"{now:%Y%m%d}-{now:%H%M%S}-{git_info['sha']}")

    def test_reads_git_state_at_call_time(self):
        cr = sim_common.load_corner_run()
        with mock.patch.object(cr, "git_state", side_effect=[CLEAN, DIRTY]) as git_state:
            first = sim_common.new_record_id()
            second = sim_common.new_record_id()

        self.assertEqual(git_state.call_count, 2)
        self.assertIs(first[1], CLEAN)
        self.assertTrue(first[0].endswith("-abc1234"), first[0])
        self.assertIs(second[1], DIRTY)
        self.assertTrue(second[0].endswith("-def5678"), second[0])

    def test_injector_git_state_mock_still_controls_the_result(self):
        # The psrr-injector tests patch `git_state` on `injector_common._cr()`;
        # that is the module object the shared helper reads at call time.
        self.assertIs(injector_common._cr(), sim_common.load_corner_run())
        with mock.patch.object(injector_common._cr(), "git_state", lambda: CLEAN):
            record_id, git_info, now = injector_common.new_record_id()
        self.assertIs(git_info, CLEAN)
        self.assertEqual(record_id, f"{now:%Y%m%d}-{now:%H%M%S}-abc1234")

    def test_injector_common_reexports_the_same_function(self):
        self.assertIs(injector_common.new_record_id, sim_common.new_record_id)


if __name__ == "__main__":
    unittest.main()
