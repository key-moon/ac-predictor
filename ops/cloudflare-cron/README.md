# AC Predictor Cron

The Worker has no HTTP route. It dispatches only these existing workflows on
the master branch. All expressions are UTC and match the former scheduler.

| UTC | Workflow |
|---|---|
| Every hour at :27 and :57 | APerformance |
| Daily 00:00 | Update results and ratings |
| Saturday 00:05 | Refresh results and ratings |

## Controlled cutover

1. Merge the workflow changes with `CLOUDFLARE_CRON_ACTIVE` unset. Scheduled
   GitHub runs and manual runs remain available.
2. Use a GitHub fine-grained token limited to the **key-moon/ac-predictor**
   repository and **Actions: Read and write**, with a recorded expiry. The
   Worker doesn't need Contents write, the AtCoder cookie, or the data deploy
   key. Store the token as the encrypted Workers secret `GITHUB_ACTIONS_TOKEN`.
   Never commit it, pass it as a CLI argument, or put it in a plain variable.
3. In this directory, run `npx wrangler@4 deploy` and, if it hasn't been set,
   `npx wrangler@4 secret put GITHUB_ACTIONS_TOKEN` (interactive input).
   Verify that an actual scheduled invocation creates a successful
   `dispatch-probe` workflow run, with the scheduled UTC time in its title.
   In probe mode no data repo or AtCoder credential is used.
4. Redeploy using `npx wrangler@4 deploy --var DISPATCH_MODE:live`.
   Verify an externally dispatched run has a successful crawler/data checkout
   and, when a rated contest is in the relevant window, that public APerf JSON
   is fresh. Until then the GitHub schedule is still the fallback.
5. Set the GitHub repository Actions variable
   `CLOUDFLARE_CRON_ACTIVE=true`. This skips GitHub's built-in scheduled
   crawler jobs but keeps direct manual dispatch available.

Workers logs report GitHub dispatch acceptance, not crawler completion.
Verify the Actions job and existing Healthchecks checks for that. GitHub
still controls the runner queue; a successful dispatch is not an exact-time
start guarantee. Worker trigger changes may take up to 15 minutes to
propagate.

If the Cloudflare scheduler or token fails, remove or set
`CLOUDFLARE_CRON_ACTIVE=false` first, then redeploy the Worker in probe mode
(or disable its triggers). To rotate the token set the new Worker secret,
verify a dispatch, then revoke the old token. When redeploying in production,
always pass the live-mode override; the checked-in default is probe.

## Data checkout

Git records the data repository at depth one and without tags. The current
file snapshot is still required; APerformance reads past contests' cached
results, not just this contest's file. Scheduled crawler jobs share a single
data-writer queue and do not pull/rebase another copy before pushing. Pushes
are always fast-forward; if an outside writer wins the race, rerun the
failed job from the latest snapshot rather than forcing a push.
