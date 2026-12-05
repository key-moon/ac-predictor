import { test } from "node:test";
import assert from "node:assert/strict";
import { dispatch } from "./index.mjs";

const scheduledTime = Date.parse("2026-12-05T12:27:00Z");
const dispatches = [
  ["27,57 * * * *", "10-update-aperfs.yaml"],
  ["0 0 * * *", "11-update-caches.yaml"],
  ["5 0 * * sat", "12-refresh-caches.yaml"],
];

for (const [cron, workflow] of dispatches) {
  test(`routes ${cron} to ${workflow}`, async () => {
    for (const mode of ["probe", "live"]) {
      const r = await dispatch({ cron, scheduledTime }, {
        GITHUB_ACTIONS_TOKEN: "fake-token",
        DISPATCH_MODE: mode,
      }, async (url, options) => {
        assert.equal(url, `https://api.github.com/repos/key-moon/ac-predictor/actions/workflows/${workflow}/dispatches`);
        assert.equal(options.method, "POST");
        assert.equal(options.redirect, "error");
        assert.equal(options.headers.Authorization, "Bearer fake-token");
        assert.deepEqual(JSON.parse(options.body), {
          ref: "master",
          inputs: { probe: mode === "probe", scheduled_at: "2026-12-05T12:27:00.000Z" },
        });
        return new Response(null, { status: 204 });
      });
      assert.equal(r.workflow, workflow);
      assert.equal(r.status, 204);
    }
  });
}

test("fails closed and redacts upstream error body", async () => {
  const [cron] = dispatches[0];
  const env = { DISPATCH_MODE: "probe", GITHUB_ACTIONS_TOKEN: "fake-token" };
  for (const [event, setup] of [
    [{ cron: "* * * * *", scheduledTime }, env],
    [{ cron, scheduledTime }, { ...env, DISPATCH_MODE: "" }],
    [{ cron, scheduledTime }, { ...env, GITHUB_ACTIONS_TOKEN: "" }],
  ]) {
    let called = false;
    await assert.rejects(dispatch(event, setup, async () => { called = true; }));
    assert.equal(called, false);
  }
  await assert.rejects(dispatch({ cron, scheduledTime }, env,
    async () => new Response("fake-token", { status: 403 })),
  { message: "GitHub dispatch failed: 403 (unavailable)" });
});
