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
        self.now = datetime(2026, 12, 12, 12, 10, tzinfo=timezone.utc)
        self.tick = int(self.now.timestamp())
        self.contests = [SimpleNamespace(contest_screen_name=name, is_rated=lambda: True,
                        start_time=self.now - timedelta(minutes=10),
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
            return self.m.process("update-aperfs", "abc488,other", tick, self.now)
        with patch.object(self.m, "commit_and_push") as push, patch.object(self.m, "run", fake), patch("time.sleep"):
            with self.assertRaisesRegex(RuntimeError, "other"):
                run(self.tick)
            self.assertEqual(push.call_count, 1)
            self.assertTrue(run(self.tick))
            self.assertFalse(run(self.tick - 1800))
            self.assertFalse(run(self.tick))
            same_minute = self.now.replace(second=52)
            self.assertFalse(run(self.m.scheduled_time(same_minute.isoformat(), same_minute)))
            self.assertEqual(names, ["abc488"] + ["other"] * 4)
            self.assertEqual(push.call_count, 2)
            self.assertTrue(run(self.tick + 1800))

    def test_only_requested_targets_run_and_expired_dispatches_skip(self):
        with patch.object(self.m, "commit_and_push"), patch.object(self.m, "retry") as retry:
            with self.assertRaises(ValueError):
                self.m.process("update-aperfs", None, self.tick, self.now)
            with self.assertRaises(ValueError):
                self.m.process("update-aperfs", "abc488,invalid", self.tick, self.now)
            self.assertTrue(self.m.process("update-aperfs", "abc488,abc488", self.tick, self.now))
            self.assertFalse(self.m.process("update-aperfs", "other", self.tick, self.contests[1].end_time))
            self.assertEqual([c.args[-1] for c in retry.call_args_list], ["abc488"])
            self.assertTrue(self.m.process("update-aperfs", "other", None, self.contests[1].end_time))

    def test_daily_and_weekly_share_one_sync_slot(self):
        with patch.object(self.m, "commit_and_push"), patch.object(self.m, "retry") as retry:
            self.assertTrue(self.m.process("refresh-results", None, self.tick, self.now))
            self.assertFalse(self.m.process("crawl-results", None, self.tick, self.now))
            self.assertFalse(self.m.process("refresh-results", None, self.tick, self.now))
            self.assertTrue(self.m.process("crawl-results", None, self.tick+86400, self.now))
            self.assertFalse(self.m.process("refresh-results", None, self.tick, self.now))
            self.assertEqual([c.args[0] for c in retry.call_args_list],
                             ["contests", "ratings", "ratings"] * 2)

    def test_weekly_refetches_cached_results_before_both_ratings(self):
        for name in ("abc487", "ahc075", "abc486", "unrated"):
            self.contests.append(SimpleNamespace(contest_screen_name=name,
                is_rated=lambda n=name: n != "unrated", end_time=self.now))
        for name in ("abc487", "ahc075"):
            self.m.repository.store_results(name, [])
        for plan, tick, names in (("crawl-results", self.tick-86400, ["abc486"]),
                                  ("refresh-results", self.tick, ["abc487", "ahc075", "abc486"])):
            with patch.object(self.m, "commit_and_push") as push, patch.object(self.m, "retry") as retry:
                self.assertTrue(self.m.process(plan, None, tick, self.now))
                self.assertFalse(self.m.process(plan, None, tick, self.now))
                self.assertEqual([c.args for c in retry.call_args_list], [
                    ("contests",), *(("results", name) for name in names),
                    ("ratings", "--use-results-cache", "algorithm"),
                    ("ratings", "--use-results-cache", "heuristic")])
                push.assert_called_once()

    def test_failed_refresh_does_not_publish_partial_results_or_mark_done(self):
        for c in self.contests:
            c.end_time = self.now
        calls = []
        def fake(args, check):
            calls.append(args[-1])
            if args[-1] == "other":
                raise subprocess.CalledProcessError(1, args)
        with patch.object(self.m, "commit_and_push") as push, patch.object(self.m, "run", fake), patch("time.sleep"):
            with self.assertRaises(subprocess.CalledProcessError):
                self.m.process("refresh-results", None, self.tick, self.now)
            self.assertFalse(self.m.state_path.exists())
            push.assert_not_called()
            self.assertEqual(calls, ["contests", "abc488", "other", "other", "other"])

    def test_empty_refresh_cannot_erase_existing_results(self):
        from ac_predictor_crawler.commands import results
        from ac_predictor_crawler.domain.result import Result
        contest = SimpleNamespace(contest="abc487")
        previous = [Result(True, 1, 100, 150, 500, "user", None)]
        self.m.repository.store_results(contest.contest, previous)
        with patch.object(results, "get_repository", return_value=self.m.repository), \
                patch.object(results, "get_results", return_value=[]):
            with self.assertRaises(ValueError):
                results._handler(contest)
            self.assertEqual(self.m.repository.get_results(contest.contest), previous)
            empty = SimpleNamespace(contest="wtf22-day1")
            self.m.repository.store_results(empty.contest, [])
            results._handler(empty)
            self.assertEqual(self.m.repository.get_results(empty.contest), [])

    def test_readiness_requires_matching_nonempty_numeric_map(self):
        valid = b'{"u": 1.2}'
        self.assertEqual(ready(valid, valid), 1)
        for bad in (b'{}', b'[]', b'{"u": true}', b'{"u": NaN}', b'{"u": 7}', b'<html>'):
            with self.assertRaises(ValueError):
                ready(bad, valid)

    def test_pages_denial_does_not_suppress_public_check(self):
        import io
        from urllib.error import HTTPError
        from runner.verify import check
        events = []
        def fetch(req, timeout):
            if isinstance(req, str):
                self.assertTrue(req.startswith("https://data.ac-predictor.com/"))
                events.append("public")
                result = io.BytesIO(b'{"u": 1}')
                result.status = 200
                return result
            self.assertEqual(req.host, "api.github.com")
            events.append(req.get_header("Authorization"))
            if len(events) <= 2:
                raise HTTPError(req.full_url, 403, "Forbidden", {}, None)
            return io.BytesIO(b'{"workflow_runs":[{"head_sha":"abc","name":"pages build and deployment",'
                              b'"id":1,"status":"completed","conclusion":"success"}]}')
        with patch.dict(os.environ, GH_TOKEN="test"), patch("runner.verify.urlopen", fetch), \
                patch("subprocess.check_output", side_effect=[b"abc", b'{"u": 1}']), patch("time.sleep"):
            check(".", ["aperfs/abc488"])
        self.assertEqual(events, ["Bearer test", None, "public", "Bearer test"])
