from datetime import timedelta
import os
import time
from typing import Iterable

from tqdm import tqdm
from subprocess import check_output, run

from ac_predictor_crawler.config import get_repository
from ac_predictor_crawler.repository.filerepository import FileRepository
from ac_predictor_crawler.domain.contestinfo import ContestInfo
import argparse

RETRY_COUNT = 3
GRACE_PERIOD = 60 * 60 # 1 hour

LEVEL = ["--quiet", "--normal", "--verbose"]

repository_path = os.environ["REPOSITORY_PATH"]
repository = FileRepository(repository_path)
fresh_ci_checkout = os.environ.get("AC_PREDICTOR_FRESH_CHECKOUT") == "1"

def get_dirty_files():
  print('[+] acquiring dirty files...')
  out = check_output(["git", "-C", repository_path, "status", "--porcelain=v1", "-uall"])
  dirty_files = [l.strip().split(maxsplit=1)[-1].decode() for l in out.strip().splitlines()]
  return dirty_files

def reset_and_clean():
  print("[+] cleaning...")
  run(["git", "-C", repository_path, "reset", "--hard"], check=True)
  run(["git", "-C", repository_path, "clean", "-fd"], check=True)

def pull():
  print("[+] syncing...")
  run(["git", "-C", repository_path, "pull", "--ff-only"], check=True)

def commit_and_push(overwrite=False):
  if len(get_dirty_files()):
    print("[+] commiting changes and syncing...")
    run(["git", "-C", repository_path, "add", "."], check=True)
    run(["git", "-C", repository_path, "commit", "-m", f"[auto] refresh caches"], check=True)
    if not fresh_ci_checkout:
      run(["git", "-C", repository_path, "pull", "--rebase"] + (["-X", "theirs"] if overwrite else []), check=True)
    # Checkout is serialized in Actions. If a writer outside Actions advances
    # the remote, reject the push and rerun from a fresh snapshot.
    run(["git", "-C", repository_path, "push"], check=True)
  else:
    print("[+] no file changed")

def update_contests():
  print("[+] updating contests...")
  for retry in range(RETRY_COUNT):
    try:
      run(["ac-predictor-crawler", LEVEL[retry], "contests"], check=True)
    except KeyboardInterrupt:
      raise KeyboardInterrupt()
    except:
      print("[*] update failed")
      continue
    break
  else:
    raise Exception("request failed")

def update_results(contests: Iterable[ContestInfo]):
  print("[+] refreshing results caches...")
  for contest in tqdm(contests):
    assert contest.is_rated() and contest.is_over()
    contest_screen_name = contest.contest_screen_name
    for retry in range(RETRY_COUNT):
      try:
        run(["ac-predictor-crawler", LEVEL[retry], "results", contest_screen_name], check=True)
      except KeyboardInterrupt:
        raise KeyboardInterrupt()
      except:
        print("[*] result crawling failed", contest_screen_name)
        continue
      break
    else:
      raise Exception("request failed")

def update_ratings():
  print("[+] calculating ratings...")
  for contest_type in ["algorithm", "heuristic"]:
    for retry in range(RETRY_COUNT):
      try:
        run(["ac-predictor-crawler", LEVEL[retry], "ratings", "--use-results-cache", contest_type], check=True)
      except KeyboardInterrupt:
        raise KeyboardInterrupt()
      except:
        print("[*] rating calculation failed", contest_type)
        continue
      break
    else:
      raise Exception("request failed")

def update_aperfs(contests: Iterable[ContestInfo]):
  print("[+] calculating aperfs...")
  failures = []
  for contest in tqdm(contests):
    if not contest.is_rated(): continue
    for retry in range(RETRY_COUNT):
      try:
        run(["ac-predictor-crawler", LEVEL[retry], "aperfs", "--use-results-cache", contest.contest_screen_name], check=True)
      except KeyboardInterrupt:
        raise KeyboardInterrupt()
      except:
        print("[*] aperf calculation failed", contest.contest_screen_name)
        continue
      break
    else:
      failures.append(contest.contest_screen_name)
  return failures

def init_repository():
  dirty_files = get_dirty_files()
  if dirty_files:
    print("[+] repository is dirty")
    for file in dirty_files:
      real_path = os.path.join(repository_path, file)
      last_updated = os.path.getmtime(real_path)
      elapsed = time.time() - os.path.getmtime(real_path)
      print(f"[*] {file} (last updated: {time.ctime(last_updated)}, {elapsed/60:.3f} mins ago)")
      if GRACE_PERIOD <= elapsed:
        print("[!] grace period over")
        exit(1)
    print("[+] assuming that previous job is not over")
    exit(0)

  if not fresh_ci_checkout:
    pull()

def do_crawl_results(refresh=False):
  init_repository()

  try:
    update_contests()
    contests = filter(lambda c: c.is_rated() and c.is_over(), repository.get_contests())
    if not refresh:
      contests = filter(lambda c: not repository.has_results(c.contest_screen_name), contests)
    update_results(list(contests))
    update_ratings()
    commit_and_push(overwrite=refresh) # refresh takes too long, so we definetly don't want to lose the data
  finally:
    reset_and_clean()

def do_refresh_results():
  do_crawl_results(refresh=True)

def do_update_aperfs(contest_screen_name=None):
  init_repository()

  try:
    update_contests()
    contests = repository.get_contests()
    if contest_screen_name:
      update_required = [c for c in contests if c.contest_screen_name == contest_screen_name]
      if not update_required:
        raise ValueError(f"unknown contest: {contest_screen_name}")
      if not update_required[0].is_rated():
        raise ValueError(f"contest is not rated: {contest_screen_name}")
    else:
      update_required = filter(lambda c: (c.has_start_within(timedelta(hours=5)) or c.is_running()) and c.is_rated(), contests)
    failures = update_aperfs(list(update_required))
    commit_and_push()
    if failures:
      raise Exception(f"aperf update failed after retries: {', '.join(failures)}")
  finally:
    reset_and_clean()

def main():
  parser = argparse.ArgumentParser(description="AC Predictor Crawler")
  subparsers = parser.add_subparsers(title="subcommands", dest="subcommand")

  subparsers.add_parser("crawl-results", help="Crawl and update results").set_defaults(handler=do_crawl_results)
  subparsers.add_parser("refresh-results", help="Refresh results").set_defaults(handler=do_refresh_results)
  aperfs_parser = subparsers.add_parser("update-aperfs", help="Update aperfs")
  aperfs_parser.add_argument("--contest", help="Update only this contest")
  aperfs_parser.set_defaults(handler=do_update_aperfs)

  args = parser.parse_args()

  if hasattr(args, "handler"):
    if args.subcommand == "update-aperfs":
      args.handler(args.contest)
    else:
      args.handler()
  else:
    parser.print_help()
