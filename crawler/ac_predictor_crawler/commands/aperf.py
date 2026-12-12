from typing import List, Mapping
from tqdm import  tqdm
from argparse import ArgumentParser, Namespace
from ac_predictor_crawler.client.history import get_history
from ac_predictor_crawler.client.results import get_results

from ac_predictor_crawler.logger import logger
from ac_predictor_crawler.client.standings import get_standings
from ac_predictor_crawler.commands.subcommand import SubCommand
from ac_predictor_crawler.config import get_repository
from ac_predictor_crawler.domain.rating import calc_aperf

def _initializer(parser: ArgumentParser):
  parser.add_argument("contest", action="store")
  parser.add_argument("--refresh", dest="use_aperf_cache", action="store_false")
  parser.add_argument("--use-standings-cache", dest="use_standings_cache", action="store_true")
  parser.add_argument("--use-results-cache", dest="use_results_cache", action="store_true")

def _handler(res: Namespace):
  repo = get_repository()
  contest_screen_name = res.contest

  if res.use_standings_cache:
    standings = repo.get_standings(contest_screen_name)
  else:
    standings = get_standings(contest_screen_name)

  if res.use_aperf_cache:
    try:
      aperfs = repo.get_aperfs(contest_screen_name)
    except FileNotFoundError:
      logger.warn("aperfs cache not found")
      aperfs = {}
  else:
    aperfs = {}

  contests = repo.get_contests()
  this_info = [contest for contest in contests if contest.contest_screen_name == contest_screen_name][0]
  histories: Mapping[str, List[int]] = {}

  inaccurate_users = set()

  affective_contests = [contest for contest in contests if contest.contest_type == this_info.contest_type and contest.is_rated() and contest.start_time < this_info.start_time]
  logger.debug(f'{len(affective_contests)=}')
  missing_users = set([data["UserScreenName"] for data in standings["StandingsData"] if data["IsRated"] and data["UserScreenName"] not in aperfs])
  print(f"standings={len(standings['StandingsData'])} missing={len(missing_users)}")
  if not missing_users:
    return
  logger.info("gathering histories from results...")
  for contest in tqdm(sorted(affective_contests, key=lambda contest: contest.start_time)):
    if res.use_results_cache:
      results = repo.get_results(contest.contest_screen_name)
    else:
      results = get_results(contest.contest_screen_name)
    bound_performance = max([result.performance for result in results] + [-1])
    if bound_performance % 100 != 0:
      bound_performance = None
    for result in results:
      if not result.is_rated: continue
      if result.user_screen_name not in missing_users: continue
      if result.user_screen_name not in histories: histories[result.user_screen_name] = []

      if result.inner_performance is not None:
        histories[result.user_screen_name].append(result.inner_performance)
      else:
        histories[result.user_screen_name].append(result.performance)
        if result.performance == bound_performance:
          inaccurate_users.add(result.user_screen_name)

  for user in inaccurate_users:
    del histories[user]

  missing_users.difference_update(histories.keys())
  logger.info("gathering histories...")

  history_required = []
  for standingsData in tqdm(standings["StandingsData"]):
    user_screen_name = standingsData["UserScreenName"]
    if user_screen_name not in missing_users: continue
    if standingsData["UserIsDeleted"]: continue
    if standingsData["Competitions"] == 0: continue
    history_required.append(user_screen_name)

  print(f"local={len(histories)} history_required={len(history_required)}")
  for user_screen_name in tqdm(history_required):
    history = get_history(user_screen_name, this_info.contest_type)

    valid_contests = [record for record in history if record.IsRated and record.EndTime < this_info.start_time]
    if len(valid_contests) == 0: continue
    valid_contests.sort(key=lambda x: x.EndTime)
    histories[user_screen_name] = list(map(lambda x: x.InnerPerformance, valid_contests))

  logger.info(f"gathering histories from results...")
  aperfs.update({ key: calc_aperf(history) for key, history in histories.items() })
  if not aperfs:
    raise ValueError("Empty APerf")
  repo.store_aperfs(contest_screen_name, aperfs)

aperfs_command = SubCommand(
  "aperfs",
  _initializer,
  _handler,
  description="get aperfs"
)
