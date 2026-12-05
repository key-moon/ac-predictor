// Preserve the existing UTC schedule; this Worker never reads contest data.
const workflows = new Map([
  ["27,57 * * * *", "10-update-aperfs.yaml"],
  ["0 0 * * *", "11-update-caches.yaml"],
  ["5 0 * * SAT", "12-refresh-caches.yaml"],
]);

export async function dispatch(event, env, fetchImpl = fetch) {
  const workflow = workflows.get(event.cron.toUpperCase());
  if (!workflow) throw new Error("Unexpected Cloudflare Cron expression");
  const mode = env.DISPATCH_MODE;
  if (!["probe", "live"].includes(mode)) throw new Error("Invalid dispatch mode");
  if (!env.GITHUB_ACTIONS_TOKEN) throw new Error("Missing GitHub Actions token binding");

  const scheduledAt = new Date(event.scheduledTime).toISOString();
  const response = await fetchImpl(
    `https://api.github.com/repos/key-moon/ac-predictor/actions/workflows/${workflow}/dispatches`,
    {
      method: "POST",
      headers: {
        Accept: "application/vnd.github+json",
        Authorization: `Bearer ${env.GITHUB_ACTIONS_TOKEN}`,
        "Content-Type": "application/json",
        "User-Agent": "ac-predictor-cloudflare-cron",
        "X-GitHub-Api-Version": "2026-03-10",
      },
      body: JSON.stringify({
        ref: "master",
        inputs: { probe: mode === "probe", scheduled_at: scheduledAt },
      }),
      redirect: "error",
      signal: AbortSignal.timeout(15_000),
    },
  );
  // A request can be accepted even if the response is lost. Don't blindly
  // resend a POST; use the observable scheduled_at run title to investigate.
  if (!response.ok) {
    const requestId = response.headers.get("x-github-request-id") ?? "unavailable";
    throw new Error(`GitHub dispatch failed: ${response.status} (${requestId})`);
  }
  return { workflow, scheduledAt, mode, status: response.status };
}

export default {
  async scheduled(event, env) {
    console.log(JSON.stringify(await dispatch(event, env)));
  },
};
