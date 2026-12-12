const WORKFLOW_URL = "https://api.github.com/repos/key-moon/ac-predictor/actions/workflows/crawler.yaml/dispatches";
const CONTESTS_URL = "https://data.ac-predictor.com/contest-details.json";
const PREPARE_CRON = "*/5 * * * *";
const DAILY_CRON = "0 0 * * *";
const WEEKLY_CRON = "10 0 * * SAT";
const FIVE_HOURS = 5 * 60 * 60;
const FUTURE_COVERAGE = 7 * 24 * 60 * 60;

function isRated(contest) {
  return Array.isArray(contest.ratedrange)
    && contest.ratedrange.length === 2
    && contest.ratedrange.every(Number.isFinite)
    && contest.ratedrange[0] <= contest.ratedrange[1];
}

export function selectContests(contests, scheduledTime) {
  if (!Array.isArray(contests)) throw new Error("Contest metadata is not an array");
  const now = scheduledTime / 1000;
  if (!contests.some((contest) => Number.isFinite(contest.startTime)
      && contest.startTime >= now + FUTURE_COVERAGE)) {
    throw new Error("Contest metadata does not have enough future coverage");
  }
  return contests.filter((contest) => isRated(contest)
    && typeof contest.contestScreenName === "string"
    && Number.isFinite(contest.startTime)
    && Number.isFinite(contest.duration)
    && contest.startTime - FIVE_HOURS <= now
    && now <= contest.startTime + contest.duration)
    .map((contest) => contest.contestScreenName);
}

async function planFor(event, mode, fetchImpl) {
  const cron = event.cron.toUpperCase();
  if (cron === DAILY_CRON) {
    return { plan: "sync-results", ratings_only: false };
  }
  if (cron === WEEKLY_CRON) return { plan: "sync-results", ratings_only: true };
  if (cron !== PREPARE_CRON) throw new Error("Unexpected Cloudflare Cron expression");
  if (mode === "probe") return { plan: "prepare-contests", ratings_only: false };

  const minute = new Date(event.scheduledTime).getUTCMinutes() % 30;
  if (minute !== 5 && minute !== 10) return null;
  const response = await fetchImpl(CONTESTS_URL, {
    headers: { Accept: "application/json", "User-Agent": "ac-predictor-cloudflare-cron" },
    redirect: "error",
    signal: AbortSignal.timeout(10_000),
  });
  if (!response.ok) throw new Error(`Contest metadata fetch failed: ${response.status}`);
  let contests;
  try {
    contests = await response.json();
  } catch {
    throw new Error("Contest metadata is invalid JSON");
  }
  const selected = selectContests(contests, event.scheduledTime);
  if (selected.length === 0) return null;
  // Five minutes after a normal slot, recover missing initial publication.
  // Reuse the slot in the writer to avoid duplicate work during Pages lag.
  if (minute === 10) {
    let missing = false;
    for (const name of selected) {
      if (!/^[a-z0-9_-]+$/i.test(name)) throw new Error("Invalid contest identifier");
      const check = await fetchImpl("https://data.ac-predictor.com/aperfs/" + name + ".json", {
        method: "HEAD", redirect: "error", signal: AbortSignal.timeout(10_000),
      });
      if (check.status === 404) { missing = true; break; }
      if (!check.ok) throw new Error("APerf check failed: " + check.status);
    }
    if (!missing) return null;
  }
  return { plan: "prepare-contests", ratings_only: false, selected };
}

export async function dispatch(event, env, fetchImpl = fetch) {
  const mode = env.DISPATCH_MODE;
  if (!["probe", "live"].includes(mode)) throw new Error("Invalid dispatch mode");
  if (!env.GITHUB_ACTIONS_TOKEN) throw new Error("Missing GitHub Actions token binding");

  const plan = await planFor(event, mode, fetchImpl);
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
        plan: plan.plan,
        ratings_only: plan.ratings_only,
        probe: mode === "probe",
        scheduled_at: scheduledAt,
      },
    }),
    redirect: "error",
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
