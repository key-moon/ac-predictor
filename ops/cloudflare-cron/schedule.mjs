// All recurrence rules live here. Cloudflare supplies a ten-minute heartbeat.
// Use the scheduled minute even when Cloudflare fires several seconds late.
const HOUR = 3600;
const DAY = 24 * HOUR;
const LEAD = 5 * HOUR;

function isRated(contest) {
  return Array.isArray(contest.ratedrange)
    && contest.ratedrange.length === 2
    && contest.ratedrange.every(Number.isFinite)
    && contest.ratedrange[0] <= contest.ratedrange[1];
}

// Manual preparation without explicit IDs selects the entire active window.
export function selectContests(contests, time, includeLong = true) {
  if (!Array.isArray(contests)) throw new Error("Contest metadata is not an array");
  const now = time / 1000;
  if (!contests.some((c) => Number.isFinite(c.startTime) && c.startTime >= now + 7 * DAY)) {
    throw new Error("Contest metadata does not have enough future coverage");
  }
  const selected = new Set();
  for (const c of contests) {
    if (!isRated(c) || !Number.isFinite(c.startTime) || !Number.isFinite(c.duration)) continue;
    if (now < c.startTime - LEAD || now >= c.startTime + c.duration) continue;
    if (!includeLong && c.contestType === "heuristic" && c.duration > DAY) continue;
    if (typeof c.contestScreenName !== "string" || !/^[a-z0-9_-]+$/i.test(c.contestScreenName)) {
      throw new Error("Invalid contest identifier");
    }
    selected.add(c.contestScreenName);
  }
  return [...selected];
}

export async function planAt(scheduledTime, loadContests) {
  const minute = new Date(scheduledTime);
  minute.setUTCSeconds(0, 0);
  // 00:00 UTC is 09:00 JST on the same weekday. Saturday replaces the daily sync.
  if (minute.getUTCHours() === 0 && minute.getUTCMinutes() === 0) {
    return { plan: "sync-results", use_cached_results: minute.getUTCDay() !== 6 };
  }
  const includeLong = minute.getUTCMinutes() === 10;
  if (!includeLong && minute.getUTCMinutes() !== 40) return null;
  if (!loadContests) return { plan: "prepare-contests" }; // Dispatch probe
  const selected = selectContests(await loadContests(), minute.getTime(), includeLong);
  return selected.length ? { plan: "prepare-contests", contest: selected.join(",") } : null;
}
