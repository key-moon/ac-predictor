from dataclasses import dataclass, fields
from datetime import datetime, timezone
from typing import List, Literal
from ac_predictor_crawler.logger import logger
from ac_predictor_crawler.requests import get_atcodersession

@dataclass
class HistoryRecord:
  IsRated: bool
  Place: int
  OldRating: int
  NewRating: int
  Performance: int
  InnerPerformance: int
  ContestScreenName: str
  ContestName: str
  ContestNameEn: str
  EndTime: datetime

_HISTORY_FIELDS = frozenset(field.name for field in fields(HistoryRecord))

def _hook(obj):
  if "IsRated" not in obj: return obj
  # AtCoder can add fields (e.g. StartTime) without changing the data we need.
  data = {key: value for key, value in obj.items() if key in _HISTORY_FIELDS}
  data["EndTime"] = datetime.strptime(data["EndTime"], "%Y-%m-%dT%H:%M:%S%z")
  return HistoryRecord(**data)

def get_history(user_screen_name: str, contest_type: Literal["algorithm", "heuristic"]) -> List[HistoryRecord]:
  session = get_atcodersession()
  res = session.get(f"/users/{user_screen_name}/history/json", params={ "contestType":  contest_type })
  if not res.ok:
    logger.error(f"failed to get history ({res.reason}), {user_screen_name=}")
    exit(1)
  return res.json(object_hook=_hook)
