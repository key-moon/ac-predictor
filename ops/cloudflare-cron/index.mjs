import { planAt } from "./schedule.mjs";

const WORKFLOW_URL = "https://api.github.com/repos/key-moon/ac-predictor/actions/workflows/crawler.yaml/dispatches";
const CONTESTS_URL = "https://data.ac-predictor.com/contest-details.json";

async function loadContests(fetchImpl) {
  const response = await fetchImpl(CONTESTS_URL, {
    headers: { Accept: "application/json", "User-Agent": "ac-predictor-cloudflare-cron" },
    redirect: "manual",
    signal: AbortSignal.timeout(10_000),
  });
  if (!response.ok) throw new Error(`Contest metadata fetch failed: ${response.status}`);
  try {
    return await response.json();
  } catch {
    throw new Error("Contest metadata is invalid JSON");
  }
}

export async function dispatch(event, env, fetchImpl = fetch) {
  const mode = env.DISPATCH_MODE;
  if (!["probe", "live"].includes(mode)) throw new Error("Invalid dispatch mode");
  if (!env.GITHUB_ACTIONS_TOKEN) throw new Error("Missing GitHub Actions token binding");

  const plan = await planAt(event.scheduledTime, mode === "probe" ? null : () => loadContests(fetchImpl));
  const scheduledAt = new Date(event.scheduledTime).toISOString();
  if (plan === null) return { scheduledAt, mode, status: "skipped" };
  const response = await fetchImpl(WORKFLOW_URL, {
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
      inputs: {
        ...plan,
        probe: mode === "probe",
        scheduled_at: scheduledAt,
      },
    }),
    redirect: "manual",
    signal: AbortSignal.timeout(15_000),
  });
  if (!response.ok) {
    const requestId = response.headers.get("x-github-request-id") ?? "unavailable";
    throw new Error(`GitHub dispatch failed: ${response.status} (${requestId})`);
  }
  const result = response.status === 204 ? null : await response.json().catch(() => null);
  const runId = result?.workflow_run_id;
  return { ...plan, scheduledAt, mode, status: response.status,
    workflow_run_id: Number.isSafeInteger(runId) ? runId : null };

}

export default {
  async scheduled(event, env) {
    console.log(JSON.stringify({ cron: event.cron, scheduledTime: event.scheduledTime }));
    console.log(JSON.stringify(await dispatch(event, env)));
  },
};
