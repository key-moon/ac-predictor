"""Validate the exact data commit, Pages run and public APerf separately."""
import hashlib
import json
import math
from pathlib import Path
import subprocess
import sys
import time
from urllib.request import urlopen
from urllib.error import HTTPError, URLError


def ready(raw, expected):
    data = json.loads(raw)
    if not isinstance(data, dict) or not data or not all(
            user and type(v) in (int, float) and math.isfinite(v) for user, v in data.items()):
        raise ValueError("Invalid APerf")
    if hashlib.sha256(raw).digest() != hashlib.sha256(expected).digest():
        raise ValueError("Stale or mismatched APerf")
    return len(data)


def check(root, targets):
    def git(*args):
        return subprocess.check_output(["git", "-C", root, *args])
    sha = git("rev-parse", "HEAD").decode().strip()
    print(f"data_sha={sha}", flush=True)
    expected = {key: git("show", f"{sha}:{key}.json") for key in targets}
    url = f"https://api.github.com/repos/key-moon/ac-predictor-data/actions/runs?head_sha={sha}&event=dynamic"
    deployed = False
    for attempt in range(16):
        if attempt:
            time.sleep(20)
        try:
            if not deployed:
                with urlopen(url, timeout=10) as response:
                    runs = json.load(response)["workflow_runs"]
                for item in runs:
                    if item["head_sha"] == sha and item["name"] == "pages build and deployment":
                        print(f"Pages {item['id']} {item['status']} {item['conclusion']}", flush=True)
                        deployed = item["conclusion"] == "success"
                        break
            for key in list(expected):
                with urlopen(f"https://data.ac-predictor.com/{key}.json", timeout=15) as response:
                    if response.status != 200:
                        raise ValueError("HTTP error")
                    count = ready(response.read(), expected[key])
                print(f"public ready {key} HTTP 200, {count} entries, exact match", flush=True)
                del expected[key]
            if deployed and not expected:
                return
        except (ValueError, URLError, TimeoutError) as err:
            print(type(err).__name__, getattr(err, "code", ""), flush=True)
    raise SystemExit(f"Readiness unconfirmed: Pages={deployed}, pending={list(expected)}")


if __name__ == "__main__":
    check(Path(sys.argv[1]), sys.argv[2:])
