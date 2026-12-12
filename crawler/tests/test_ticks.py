import importlib
import os
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from runner.verify import ready


class TickTest(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        (root / "aperfs").mkdir()
        with patch.dict(os.environ, REPOSITORY_PATH=temp.name):
            from runner import main
            self.m = importlib.reload(main)
        self.now = datetime(2026, 12, 12, 12, 5, tzinfo=timezone.utc)
        self.tick = int(self.now.timestamp())
        self.contests = [SimpleNamespace(contest_screen_name=name, is_rated=lambda: True,
                        start_time=self.now - timedelta(minutes=5),
                        end_time=self.now + timedelta(minutes=95)) for name in ("abc488", "other")]
        self.m.repository.get_contests = lambda: self.contests

    def test_duplicate_delayed_and_partial_batches(self):
        names = []
        def fake(args, check):
            name = args[-1]
            names.append(name)
            if name == "other" and names.count(name) <= 3:
                raise subprocess.CalledProcessError(1, args)
            self.m.repository.store_aperfs(name, {"u": 123})
        def run(tick):
            return self.m.process("update-aperfs", None, tick, self.now)
        with patch.object(self.m, "commit_and_push") as push, patch.object(self.m, "run", fake), patch("time.sleep"):
            with self.assertRaisesRegex(RuntimeError, "other"):
                run(self.tick)
            self.assertEqual(push.call_count, 1)
            self.assertTrue(run(self.tick))
            self.assertFalse(run(self.tick - 1800))
            self.assertFalse(run(self.tick))
            for offset in [1, 300, 345, 600, 1500, 1799]:
                self.assertFalse(run(self.tick + offset))
            self.assertEqual(names, ["abc488"] + ["other"] * 4)
            self.assertEqual(push.call_count, 2)
            self.assertTrue(run(self.tick + 1800))

    def test_overlapping_plans_have_independent_progress(self):
        with patch.object(self.m, "commit_and_push"), patch.object(self.m, "retry") as retry:
            for plan in ("ratings-only", "crawl-results"):
                self.assertTrue(self.m.process(plan, None, self.tick, self.now))
                self.assertFalse(self.m.process(plan, None, self.tick, self.now))
                self.assertFalse(self.m.process(plan, None, self.tick-1, self.now))
            self.assertEqual([c.args[0] for c in retry.call_args_list],
                             ["ratings", "ratings", "contests", "ratings", "ratings"])

    def test_readiness_requires_matching_nonempty_numeric_map(self):
        valid = b'{"u": 1.2}'
        self.assertEqual(ready(valid, valid), 1)
        for bad in (b'{}', b'[]', b'{"u": true}', b'{"u": NaN}', b'{"u": 7}', b'<html>'):
            with self.assertRaises(ValueError):
                ready(bad, valid)
