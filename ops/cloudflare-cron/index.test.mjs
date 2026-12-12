import { test } from "node:test";
import assert from "node:assert/strict";
import { dispatch } from "./index.mjs";
import { planAt, selectContests } from "./schedule.mjs";

const scheduledTime = Date.parse("2026-12-12T12:10:00Z");
const env = { GITHUB_ACTIONS_TOKEN: "fake-token", DISPATCH_MODE: "live" };
const future = {
  contestScreenName: "future", startTime: scheduledTime / 1000 + 8 * 86400,
  duration: 6000, ratedrange: [-10000, 1999],
};
const abc488 = {
  contestScreenName: "abc488", contestType: "algorithm", startTime: scheduledTime / 1000 - 10 * 60,
  duration: 6000, ratedrange: [-10000, 1999],
};

function githubResponse(expectedInputs, expectedTime = scheduledTime) {
  return async (url, options) => {
    assert.equal(url, "https://api.github.com/repos/key-moon/ac-predictor/actions/workflows/crawler.yaml/dispatches");
    assert.equal(options.method, "POST");
    assert.equal(options.headers.Authorization, "Bearer fake-token");
    assert.deepEqual(JSON.parse(options.body), {
      ref: "master", inputs: { ...expectedInputs, scheduled_at: new Date(expectedTime).toISOString() },
    });
    return new Response(null, { status: 204 });
  };
}

test("selects rated contests in the five-hour/running window", () => {
  const selected = selectContests([
    future, abc488,
    { ...abc488, contestScreenName: "unrated", ratedrange: [1, 0] },
    { ...abc488, contestScreenName: "old", startTime: scheduledTime / 1000 - 7200 },
  ], scheduledTime);
  assert.deepEqual(selected, ["abc488"]);
});

test("skips prepare dispatch when no contest needs work", async () => {
  let calls = 0;
  const result = await dispatch({ scheduledTime }, env, async () => {
    calls += 1;
    return new Response(JSON.stringify([future]), { status: 200 });
  });
  assert.equal(calls, 1);
  assert.equal(result.status, "skipped");
});

test("dispatches prepare once when a contest needs work", async () => {
  let calls = 0;
  const result = await dispatch({ scheduledTime }, env, async (url, options) => {
    calls += 1;
    if (calls === 1) {
      assert.equal(url, "https://data.ac-predictor.com/contest-details.json");
      return new Response(JSON.stringify([future, abc488]), { status: 200 });
    }
    return githubResponse({ plan: "prepare-contests", contest: "abc488", probe: false })(url, options);
  });
  assert.equal(calls, 2);
  assert.equal(result.contest, "abc488");
});

test("exactly one results sync per day at 09:00 JST, full only on Saturday", async () => {
  const start = Date.parse("2026-12-13T00:00:52Z"); // Sunday, with Cloudflare jitter
  const syncs = [];
  for (let offset = 0; offset < 7 * 1440; offset += 10) {
    const time = start + offset * 60000;
    const plan = await planAt(time, () => [{ ...future, startTime: time / 1000 + 8 * 86400 }]);
    if (plan) syncs.push([offset, plan]);
  }
  assert.deepEqual(syncs, Array.from({ length: 7 }, (_, day) => [
    day * 1440, { plan: "sync-results", use_cached_results: day !== 6 },
  ]));
  for (const [offset, plan] of syncs) {
    const time = start + offset * 60000;
    const result = await dispatch({ scheduledTime: time }, env, githubResponse({ ...plan, probe: false }, time));
    assert.equal(result.status, 204);
  }
});

test("one mixed batch at :10, no long heuristic contest at :40", async () => {
  const short = { ...abc488, contestType: "heuristic", contestScreenName: "short", duration: 86400 };
  const long = { ...short, contestScreenName: "long", duration: 86401 };
  const contests = [future, abc488, short, long, abc488];
  for (const [offset, ids] of [[0, "abc488,short,long"], [30, "abc488,short"], [60, "abc488,short,long"]]) {
    const time = scheduledTime + offset * 60000 + 52000;
    let posts = 0;
    await dispatch({ scheduledTime: time }, env, (url, options) => {
      if (options.method !== "POST") return Response.json(contests);
      posts++;
      return githubResponse({ plan: "prepare-contests", contest: ids, probe: false }, time)(url, options);
    });
    assert.equal(posts, 1);
  }
  assert.equal(await planAt(scheduledTime + 30 * 60000, () => [future, long]), null);
});

test("the window includes five hours before start and excludes the end", async () => {
  const now = scheduledTime / 1000;
  const at = (startTime) => planAt(scheduledTime + 52000, () => [future, { ...abc488, startTime }]);
  assert.equal(await at(now + 18001), null);
  assert.equal((await at(now + 18000)).contest, "abc488");
  assert.equal((await at(now - 5999)).contest, "abc488");
  assert.equal(await at(now - 6000), null);
});

test("probe reaches unified workflow without reading contest metadata", async () => {
  const probeEnv = { ...env, DISPATCH_MODE: "probe" };
  const result = await dispatch({ scheduledTime }, probeEnv,
    githubResponse({ plan: "prepare-contests", probe: true }));
  assert.equal(result.status, 204);
});

test("fails closed on stale metadata and redacts GitHub error body", async () => {
  await assert.rejects(
    dispatch({ scheduledTime }, env,
      async () => new Response(JSON.stringify([abc488]), { status: 200 })),
    { message: "Contest metadata does not have enough future coverage" },
  );
  await assert.rejects(
    dispatch({ scheduledTime: Date.parse("2026-12-19T00:00:00Z") }, env,
      async () => new Response("fake-token", { status: 403 })),
    { message: "GitHub dispatch failed: 403 (unavailable)" },
  );
});

test("links dispatch response to the scheduled event without logging other fields", async () => {
  const r = await dispatch({ scheduledTime }, { ...env, DISPATCH_MODE: "probe" },
    async () => Response.json({ workflow_run_id: 12345, extra: "private" }));
  assert.equal(r.workflow_run_id, 12345);
  assert.equal(r.scheduledAt, new Date(scheduledTime).toISOString());
  assert.ok(!JSON.stringify(r).includes("private"));
});

test("off-slot ticks do no I/O even when the initial publication is missing", async () => {
  for (const minute of [0, 5, 15, 20, 30, 35, 50, 55]) {
    const time = scheduledTime + (minute - 10) * 60000;
    const result = await dispatch({ scheduledTime: time }, env, () => assert.fail("unexpected request"));
    assert.equal(result.status, "skipped");
  }
});

test("Worker never follows a redirect from metadata or GitHub", async () => {
  for (const method of ["GET", "POST"]) {
    await assert.rejects(dispatch({ scheduledTime }, env,
      async (url, options) => {
        assert.equal(options.redirect, "manual");
        if ((options.method || "GET") === method) return Response.redirect("https://example.org/", 302);
        return Response.json([abc488, future]);
      }), /failed: 302/);
  }
});
