# AC Predictor Cron

The Worker has no HTTP route. It dispatches only these existing workflows on
the master branch. All expressions are UTC and match the former scheduler.

| UTC | Workflow |
|---|---|
| Every hour at :27 and :57 | APerformance |
| Daily 00:00 | Update results and ratings |
| Saturday 00:05 | Refresh results and ratings |

## Controlled cutover

1. In GitHub repository Settings → Secrets and variables → Actions, add:
   - Repository variable `CLOUDFLARE_ACCOUNT_ID`: the target Cloudflare account.
   - Repository secret `CLOUDFLARE_API_TOKEN`: deploy permission for Workers in
     that Cloudflare account only. Create with Workers Scripts Edit (or Workers
     Admin at the product scope for account-owned granular tokens when the
     Worker does not yet exist). A token for this Worker alone suffices for
     later updates. Do not use the Global API Key.
   - Repository secret `AC_PREDICTOR_DISPATCH_TOKEN`: GitHub fine-grained
     token for **key-moon/ac-predictor** only, with **Actions: Read and write**.
     Record its expiry. The deploy workflow installs it as the encrypted Worker
     secret `GITHUB_ACTIONS_TOKEN`. No Contents write, AtCoder cookie, or data
     deploy key is given to the Worker.
2. Merge the workflow changes with `CLOUDFLARE_CRON_ACTIVE` unset. This launches
   **Deploy AC Predictor Cron** in `probe` mode; the original GitHub schedule
   still runs. If the secrets are registered after the merge, run that deployment
   workflow manually from master with `mode=probe`.
3. Verify an actual scheduled invocation creates a successful
   `dispatch-probe` workflow run, with the scheduled UTC time in its title.
   Probe mode never accesses the data repo or AtCoder credentials.
4. Run **Deploy AC Predictor Cron** from master with `mode=live`.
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
(or disable its triggers). To rotate the token,
update the repository secret and redeploy in the current mode. Verify a
dispatch before revoking the old token. Pushes to master that change Worker
code/config or its deployment workflow use live mode once
`CLOUDFLARE_CRON_ACTIVE=true`. Manual deploys default to probe, and are
prevented from resetting a live Worker to probe until the fallback is enabled.

## Data checkout

Git records the data repository at depth one and without tags. The current
file snapshot is still required; APerformance reads past contests' cached
results, not just this contest's file. Scheduled crawler jobs share a single
data-writer queue and do not pull/rebase another copy before pushing. Pushes
are always fast-forward; if an outside writer wins the race, rerun the
failed job from the latest snapshot rather than forcing a push.
