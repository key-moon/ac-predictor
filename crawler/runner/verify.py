"""Validate the exact data commit, Pages run and public APerf separately."""
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import time
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError


def ready(raw, expected):
    data = json.loads(raw)
    if not isinstance(data, dict) or not data or not all(
            user and type(v) in (int, float) and math.isfinite(v) for user, v in data.items()):
        raise ValueError("Invalid APerf")
    if hashlib.sha256(raw).digest() != hashlib.sha256(expected).digest():
        raise ValueError("Stale or mismatched APerf")
    return len(data)


def pages_runs(url):
    token = os.environ.get("GH_TOKEN")
    headers = {"User-Agent": "ac-predictor-pages", "Accept": "application/vnd.github+json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    try:
        with urlopen(Request(url, headers=headers), timeout=10) as response:
            return json.load(response)["workflow_runs"]
    except HTTPError as err:
        if not token or err.code not in (401, 403, 404):
            raise
        print("Pages authenticated API", err.code, "retrying public API", flush=True)
        del headers["Authorization"]
        with urlopen(Request(url, headers=headers), timeout=10) as response:
            return json.load(response)["workflow_runs"]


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
        if not deployed:
            try:
                for item in pages_runs(url):
                    if item["head_sha"] == sha and item["name"] == "pages build and deployment":
                        print(f"Pages {item['id']} {item['status']} {item['conclusion']}", flush=True)
                        deployed = item["conclusion"] == "success"
                        break
            except (ValueError, URLError, TimeoutError) as err:
                print("Pages API", type(err).__name__, getattr(err, "code", ""), flush=True)
        for key in list(expected):
            try:
                with urlopen(f"https://data.ac-predictor.com/{key}.json", timeout=15) as response:
                    if response.status != 200:
                        raise ValueError("HTTP error")
                    count = ready(response.read(), expected[key])
                print(f"public ready {key} HTTP 200, {count} entries, exact match", flush=True)
                del expected[key]
            except (ValueError, URLError, TimeoutError) as err:
                print(key, type(err).__name__, getattr(err, "code", ""), flush=True)
        if deployed and not expected:
            return
    raise SystemExit(f"Readiness unconfirmed: Pages={deployed}, pending={list(expected)}")


if __name__ == "__main__":
    check(Path(sys.argv[1]), sys.argv[2:])
