# Unattended scans and recovery

The laptop and browser do not run the production collector. GitHub-hosted runners
collect the feeds and deploy Pages. Closing the laptop cannot stop them. Browser
refresh only downloads the latest published snapshot; it cannot start a scan.

## December 16, 2026 investigation

Both scanner and notification workflows were enabled. The successful scheduled
scans at **2026-12-15 13:30 UTC** and **2026-12-16 06:45 UTC** were **17 hours
15 minutes apart**, despite the configured 15-minute cron. The notification cron
also had long gaps. No local computer was involved in these executions.

- [Earlier scheduled scan](https://github.com/firozkotta/global-outages/actions/runs/49551555958)
- [Later scheduled scan](https://github.com/firozkotta/global-outages/actions/runs/49737648743)
- [Manual recovery and deployment](https://github.com/firozkotta/global-outages/actions/runs/49763064783)

The recovery published a real scan timestamped **2026-12-16 09:23:13 UTC**.
Public JSON and desktop/mobile browser checks returned HTTP 200. This proves
recovery, not reliable unattended scheduling. The exact cause of the missing
GitHub triggers is not established. GitHub documents that scheduled events can
be [delayed or dropped](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule).

## Independent watchdog — activation required

**Code and deployment workflow are supplied; the Cloudflare service is not active
until the setup and verification below are completed.** Native GitHub schedules
continue to operate without this optional integration.

[`watchdog/worker.mjs`](../watchdog/worker.mjs) runs on Cloudflare rather than the
GitHub scheduler. Every five minutes it reads the small public
[`data/heartbeat.json`](https://firozkotta.github.io/global-outages/data/heartbeat.json).
The heartbeat preserves the scanner's timestamp; rebuilding a stale snapshot
does not make it fresh. It is deployed in the same Pages artifact as `status.json`.

- Below 20 minutes old: take no action. A fresh heartbeat only means a scan ran;
  individual unavailable feeds remain unavailable.
- At least 20 minutes old, missing, malformed or unreachable: request the existing
  **Scan and deploy** workflow on `main`.
- Older than 45 minutes, or unreadable: also request **Outage notifications**,
  even if scan dispatch fails. Its existing ledger and alert rules control delivery.
- Before either dispatch, inspect that workflow's five latest main-branch runs.
  Skip when an active run is present, or any attempt began less than ten minutes
  ago. GitHub's workflow concurrency groups also serialize state writers.
- Timeouts, bounded response bodies and fixed HTTPS destinations limit requests.
  Redirects cannot forward credentials. There is no public dispatch route.
  Logs contain timing and action outcomes, never credentials or API response bodies.

If native scheduling stops, the backup normally notices after **20–25 minutes**,
plus GitHub runner/deployment time. This is a recovery target, not a strict
15-minute guarantee. Native GitHub cron remains configured every 15 minutes.

### Set up once

Use the existing Cloudflare account. An email address matching GitHub is not
required. This creates one Worker named **global-outages-watchdog**, with one
five-minute Cron Trigger (288 invocations/day). It needs no domain, paid plan,
KV database or external server. Cloudflare's current
[Free limits](https://developers.cloudflare.com/workers/platform/limits/) include
100,000 daily requests and five cron triggers per account; other Workers share
those limits. Do not enable a paid plan to follow these instructions.

In the repository's [Actions secrets and variables settings](https://github.com/firozkotta/global-outages/settings/secrets/actions), add:

| Type | Name | Value and permission |
|---|---|---|
| Repository secret | `CLOUDFLARE_WORKERS_API_TOKEN` | A Cloudflare custom API token with **Account → Workers Scripts → Edit**, limited to the selected account. This is separate from the existing Radar Read token. |
| Repository secret | `WATCHDOG_GITHUB_TOKEN` | A [fine-grained GitHub token](https://github.com/settings/personal-access-tokens/new), owner `firozkotta`, **only `global-outages` selected**, **Actions: Read and write**. Metadata read is automatic. Contents/Issues/Administration write permissions are unnecessary. Set an expiration and rotate it before then. |
| Repository variable | `CLOUDFLARE_ACCOUNT_ID` | The selected Cloudflare account's 32-character account ID. This is not an email or zone ID. |

Do not paste tokens into chat or commit them. `CLOUDFLARE_RADAR_API_TOKEN` and
`NVD_API_KEY` stay as they are. The existing `gh` login token is not copied into
Cloudflare. A repository-scoped Actions credential is required because GitHub
[`workflow_dispatch`](https://docs.github.com/en/rest/actions/workflows#create-a-workflow-dispatch-event)
requires Actions write permission, and a job's temporary token cannot power a
long-lived external scheduler.

Run **Actions → Deploy independent watchdog → Run workflow → main**:

```sh
gh workflow run watchdog-deploy.yml --repo firozkotta/global-outages --ref main
```

The manually dispatched workflow installs a pinned Wrangler version, tests the
recovery rules, validates the bundle, and deploys code plus the GitHub credential
as an encrypted Worker secret. Its own GitHub token has only contents read. The
Cloudflare deployment credential is not a Worker binding. Local development and
normal Pages deployment need none of these new credentials.

### Verify activation

1. Check that **Deploy independent watchdog** succeeded. This proves upload only.
2. In Cloudflare **Workers & Pages → global-outages-watchdog → Settings → Triggers**,
   confirm `*/5 * * * *`. Cloudflare says cron changes may take
   [up to 15 minutes to propagate](https://developers.cloudflare.com/workers/configuration/cron-triggers/).
3. Inspect at least two **scheduled** invocations in Worker logs/observability.
   They should show `heartbeat.state: fresh` or a clear recovery outcome.
4. During an actual overdue interval, verify `scan-deploy.yml: dispatched`, the
   resulting GitHub **workflow_dispatch** run and successful Pages deployment,
   then a newer public heartbeat and the next Worker check reporting `fresh`.
   Do not fabricate stale production data or disable native scheduling to test it.
5. Keep the laptop closed for a subsequent interval and check timestamps again.
   Until this evidence exists, do not describe unattended recovery as verified.

`already_running` means GitHub is still executing/queuing a scan. `cooldown` means
a recent attempt is being given time to finish. `failed` means GitHub access,
rate limits, authentication, malformed responses or network access prevented
recovery. Such failures mark the Worker invocation as failed. Inspect token expiry
and the GitHub run queue; never hide the problem by extending freshness limits.

### Limits and maintenance

The trigger is independent; the scanner, deployment and notification destination
still depend on GitHub. A GitHub-wide execution/API outage can defeat recovery and
alert delivery. Cloudflare outages, account limits, disabled cron triggers and
expired tokens can also interrupt this watchdog. No independent email/SMS channel
is added. Exactly-once dispatch is not promised during concurrent invocations or
GitHub API visibility delays; workflow concurrency and existing incident/alert
deduplication protect durable state.

Changes to Worker code require rerunning **Deploy independent watchdog**; normal
Pages deployments do not update Cloudflare. Rotate secrets in repository settings
and rerun it. To pause the watchdog, remove its Cloudflare Cron Trigger; native
GitHub schedules remain. Redeploying the Worker restores the configured trigger.

Tests need no credentials:

```sh
node --test tests/watchdog.test.mjs
python3 -m unittest tests.test_build -v
cd watchdog
npm ci --ignore-scripts
npm run check
```
