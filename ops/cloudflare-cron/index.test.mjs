import { test } from "node:test";
import assert from "node:assert/strict";
import { dispatch, selectContests } from "./index.mjs";

const scheduledTime = Date.parse("2026-12-12T12:05:00Z");
const env = { GITHUB_ACTIONS_TOKEN: "fake-token", DISPATCH_MODE: "live" };
const future = {
  contestScreenName: "future", startTime: scheduledTime / 1000 + 8 * 86400,
  duration: 6000, ratedrange: [-10000, 1999],
};
const abc488 = {
  contestScreenName: "abc488", startTime: scheduledTime / 1000 - 5 * 60,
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
  const result = await dispatch({ cron: "*/5 * * * *", scheduledTime }, env, async () => {
    calls += 1;
    return new Response(JSON.stringify([future]), { status: 200 });
  });
  assert.equal(calls, 1);
  assert.equal(result.status, "skipped");
});

test("dispatches prepare once when a contest needs work", async () => {
  let calls = 0;
  const result = await dispatch({ cron: "*/5 * * * *", scheduledTime }, env, async (url, options) => {
    calls += 1;
    if (calls === 1) {
      assert.equal(url, "https://data.ac-predictor.com/contest-details.json");
      return new Response(JSON.stringify([future, abc488]), { status: 200 });
    }
    return githubResponse({ plan: "prepare-contests", probe: false })(url, options);
  });
  assert.equal(calls, 2);
  assert.deepEqual(result.selected, ["abc488"]);
});

test("dispatches incremental and full refresh plans", async () => {
  const weekday = Date.parse("2026-12-11T00:00:00Z");
  const daily = await dispatch({ cron: "0 0 * * *", scheduledTime: weekday }, env,
    githubResponse({ plan: "sync-results", use_cached_results: true, probe: false }, weekday));
  const saturday = Date.parse("2026-12-19T00:10:00Z");
  const weekly = await dispatch({ cron: "10 0 * * SAT", scheduledTime: saturday }, env,
    githubResponse({ plan: "sync-results", use_cached_results: false, probe: false }, saturday));
  assert.equal(daily.status, 204);
  assert.equal(weekly.status, 204);
});

test("Saturday still refreshes metadata and missing results before full refresh", async () => {
  const saturday = Date.parse("2026-12-19T00:00:00Z");
  const result = await dispatch({ cron: "0 0 * * *", scheduledTime: saturday }, env,
    githubResponse({ plan: "sync-results", use_cached_results: true, probe: false }, saturday));
  assert.equal(result.status, 204);
});

test("probe reaches unified workflow without reading contest metadata", async () => {
  const probeEnv = { ...env, DISPATCH_MODE: "probe" };
  const result = await dispatch({ cron: "*/5 * * * *", scheduledTime }, probeEnv,
    githubResponse({ plan: "prepare-contests", probe: true }));
  assert.equal(result.status, 204);
});

test("fails closed on stale metadata and redacts GitHub error body", async () => {
  await assert.rejects(
    dispatch({ cron: "*/5 * * * *", scheduledTime }, env,
      async () => new Response(JSON.stringify([abc488]), { status: 200 })),
    { message: "Contest metadata does not have enough future coverage" },
  );
  await assert.rejects(
    dispatch({ cron: "10 0 * * SAT", scheduledTime }, env,
      async () => new Response("fake-token", { status: 403 })),
    { message: "GitHub dispatch failed: 403 (unavailable)" },
  );
});

test("links dispatch response to the scheduled event without logging other fields", async () => {
  const r = await dispatch({ cron: "*/5 * * * *", scheduledTime }, { ...env, DISPATCH_MODE: "probe" },
    async () => Response.json({ workflow_run_id: 12345, extra: "private" }));
  assert.equal(r.workflow_run_id, 12345);
  assert.equal(r.scheduledAt, new Date(scheduledTime).toISOString());
  assert.ok(!JSON.stringify(r).includes("private"));
});

test("pre-start catch-up dispatches only for a missing publication", async () => {
  for (const offset of [55, 50, 45, 40, 35]) for (const status of [200, 404]) {
    const time = scheduledTime - offset * 60000;
    let posts = 0;
    const result = await dispatch({ cron: "*/5 * * * *", scheduledTime: time }, env, async (url, options) => {
      if (options.method === "HEAD") {
        assert.equal(url, "https://data.ac-predictor.com/aperfs/abc488.json");
        return new Response(null, { status });
      }
      if (options.method === "POST") {
        ++posts;
        return Response.json({ workflow_run_id: 42 });
      }
      return Response.json([abc488, future]);
    });
    assert.equal(posts, status === 404 ? 1 : 0);
    assert.equal(result.status, status === 404 ? 200 : "skipped");
  }
});

test("Worker never follows a redirect from metadata, public APerf or GitHub", async () => {
  for (const method of ["GET", "HEAD", "POST"]) {
    const time = scheduledTime + 300000;
    await assert.rejects(dispatch({ cron: "*/5 * * * *", scheduledTime: time }, env,
      async (url, options) => {
        assert.equal(options.redirect, "manual");
        if ((options.method || "GET") === method) return Response.redirect("https://example.org/", 302);
        if (options.method === "HEAD") return new Response(null, { status: 404 });
        return Response.json([abc488, future]);
      }), /failed: 302/);
  }
});
