import argparse
from datetime import datetime, timedelta, timezone
import json
import math
import os
from pathlib import Path
from subprocess import CalledProcessError, check_output, run
import time

from ac_predictor_crawler.repository.filerepository import FileRepository

repository_path = Path(os.environ["REPOSITORY_PATH"]).resolve()
repository = FileRepository(str(repository_path))
state_path = repository_path / "crawler-state.json"


def git(*args):
    return check_output(["git", "-C", str(repository_path), *args], text=True).strip()


def init_repository():
    if git("rev-parse", "--is-shallow-repository") != "true":
        raise RuntimeError("A dedicated depth-one data checkout is required")
    if git("status", "--porcelain", "-uall"):
        raise RuntimeError("Refusing dirty checkout")


def commit_and_push():
    if git("status", "--porcelain", "-uall"):
        git("add", "--", ".")
        run_id = os.environ.get("GITHUB_RUN_ID", "local")
        git("commit", "-m", f"[auto] crawler run {run_id}")
        # Never rebase, fetch more history, force push, reset or clean.
        git("push", "origin", "HEAD:refs/heads/master")
    print("data_sha=" + git("rev-parse", "HEAD"), flush=True)


def retry(*args, verify=None):
    for attempt, level in enumerate(("--quiet", "--normal", "--normal")):
        try:
            run(["ac-predictor-crawler", level, *args], check=True)
            if verify:
                verify()
            return
        except (CalledProcessError, ValueError, FileNotFoundError):
            if attempt == 2:
                raise
            time.sleep(2 ** attempt)


def validate_aperfs(name):
    values = repository.get_aperfs(name)
    if not (isinstance(values, dict) and values and all(
            user and type(v) in (int, float) and math.isfinite(v)
            for user, v in values.items())):
        raise ValueError("Invalid or empty APerf")
    print(f"aperfs/{name}.json entries={len(values)}")


def scheduled_time(value, now):
    if not value:
        return None
    tick = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if tick.tzinfo is None or tick > now + timedelta(minutes=1):
        raise ValueError("Invalid scheduled_at")
    return int(tick.replace(second=0, microsecond=0).timestamp())


def process(operation, contest, tick, now):
    # The writer lock covers checkout through push. Persist success per phase
    # and contest in the same commit, so retries can finish partial batches.
    done = json.loads(state_path.read_text()) if state_path.exists() else {}
    def due(key):
        return tick is None or done.get(key, 0) < tick

    completed = []
    failures = []
    if operation == "update-aperfs":
        # The Worker selects the batch. A delayed scheduled run must not update
        # a finished contest, but explicit manual recovery is still allowed.
        rated = {c.contest_screen_name: c for c in repository.get_contests() if c.is_rated()}
        targets = dict.fromkeys((contest or "").split(","))
        if not targets.keys() <= rated.keys():
            raise ValueError("Missing, unknown or unrated contest")
        for name in targets:
            if tick is not None and now >= rated[name].end_time:
                continue
            key = "aperfs/" + name
            if not due(key):
                continue
            path = repository_path / (key + ".json")
            previous = path.read_bytes() if path.exists() else None
            try:
                retry("aperfs", "--use-results-cache", name, verify=lambda: validate_aperfs(name))
            except (CalledProcessError, ValueError, FileNotFoundError):
                if previous is None:
                    path.unlink(missing_ok=True)
                else:
                    path.write_bytes(previous)
                failures.append(name)
                continue
            completed.append(key)
    elif due("sync-results"):
        if operation not in ("crawl-results", "refresh-results"):
            raise ValueError("Unsupported operation")
        retry("contests")
        targets = [c.contest_screen_name for c in repository.get_contests()
                   if c.is_rated() and c.end_time <= now
                   and (operation == "refresh-results" or not repository.has_results(c.contest_screen_name))]
        print(f"{operation}: fetching {len(targets)} contests", flush=True)
        for name in targets:
            retry("results", name)
        # Only publish after fetching the entire batch and rebuilding both ratings.
        for kind in ("algorithm", "heuristic"):
            retry("ratings", "--use-results-cache", kind)
        completed.append("sync-results")

    if completed:
        if tick is not None:
            done.update({key: tick for key in completed})
            state_path.write_text(json.dumps(done, sort_keys=True, indent=2) + "\n")
        commit_and_push()
        if os.environ.get("GITHUB_OUTPUT"):
            with open(os.environ["GITHUB_OUTPUT"], "a") as out:
                print("targets=" + " ".join(k for k in completed if k.startswith("aperfs/")), file=out)
    if failures:
        raise RuntimeError("Failed after retries: " + ", ".join(failures))
    return bool(completed)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("operation", choices=["update-aperfs", "crawl-results", "refresh-results"])
    parser.add_argument("--contest")
    args = parser.parse_args()
    if args.contest and args.operation != "update-aperfs":
        parser.error("--contest requires update-aperfs")
    init_repository()
    now = datetime.now(timezone.utc)
    tick = scheduled_time(os.environ.get("SCHEDULED_AT"), now)
    if not process(args.operation, args.contest, tick, now):
        print("No due work")
        raise SystemExit(75)
