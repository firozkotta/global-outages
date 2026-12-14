# Global Outage Command Center

**Live dashboard: https://firozkotta.github.io/global-outages/**

A static, dark-mode command center for official cloud, SaaS, network and enterprise
service status. Python 3.12 scans every 15 minutes using GitHub Actions. The browser
checks the latest published JSON every 60 seconds. No server, paid API, Python
package installation or provider credentials required.

## Dashboard

- Critical, major and minor active incidents, explicitly operational providers,
  and unavailable sources (including stale sources).
- Search incidents, providers and affected services; filter by provider, category,
  severity and geography where a source explicitly supplies it.
- Separate active-incident, maintenance, advisory, unverified and history views.
- Start/report time, elapsed time, affected services, latest update and original
  source links. Local timestamps by default; UTC toggle and UTC on hover.
- Provider health matrix with expandable coverage, freshness, errors and component
  status. Source availability is separate from service health.
- 24-hour, 7-day and 30-day incident charts with an accessible data table.
- Latest scan attempt, last successful scan, coverage and next expected scan.

### Investigation tools

- Select a summary card to inspect its severity or provider health group. The card
  stays highlighted and moves focus to the matching section; updates preserve
  the buttons so a refresh cannot discard an in-progress click.
- Star providers in the health matrix and switch to **My watchlist** to focus the
  timeline, chart and matrix. The watchlist stays in your browser's local storage.
  Global summary cards always describe all providers.
- Sort records by severity, latest update or earliest start. Updates have a visible
  preview; expand any record to read the full update and all affected services.
- Select a chart bar (or its accessible table row) to inspect records started or
  first reported in that bucket. Chart windows end at the snapshot timestamp, so
  counts stay consistent while the snapshot is unchanged.
- **Copy view link** copies a URL preserving filters, tab, sorting, time selection and
  watchlist scope. Shared watchlist IDs are in the URL; visiting a link does not
  overwrite the recipient's saved watchlist unless they edit it.
- **Export JSON** downloads every matching record, including those beyond the
  first page, with source links, snapshot time and current stale indicators.
- The 24-hour scan strip shows observed collection coverage and hours with no
  recorded scans. It is not an uptime percentage or a guarantee of four scans per
  hour. Hours before collection began are marked separately.

**This aggregates provider publications; it is not a distributed availability
probe.** Failed requests, malformed responses and stale snapshots never count as
operational. “No incidents reported” from a limited feed is not a healthy-service
guarantee. Confirmed means published by the provider, not independently measured.

## Provider registry and verified endpoints

Configuration: [`config/providers.json`](config/providers.json). Endpoints were
checked with real HTTP requests and their schemas parsed on **2026-12-14**.
All 17 providers are configured; 16 returned usable data locally. Okta's documented
RSS host failed DNS resolution locally and remains explicitly unavailable until a
scan succeeds. The deployed snapshot reports the latest result from its runner.

| Provider | Public endpoint | Coverage |
|---|---|---|
| AWS | [all.rss](https://status.aws.amazon.com/rss/all.rss) | Public service/region event streams |
| Microsoft Azure | [status/feed](https://rssfeed.azure.status.microsoft/en-us/status/feed/) | Broad public incidents |
| Google Cloud | [incidents.json](https://status.cloud.google.com/incidents.json) | Public JSON history, products and structured regions |
| Microsoft 365 | [feed/mac](https://status.cloud.microsoft/api/feed/mac) | Limited public/admin-center notifications |
| HCP Terraform | [summary.json](https://status.hashicorp.com/api/v2/summary.json) | Terraform and shared HCP Portal/API; unrelated products excluded |
| GitHub | [summary.json](https://www.githubstatus.com/api/v2/summary.json) | Public services, components and incidents |
| Cloudflare | [summary.json](https://www.cloudflarestatus.com/api/v2/summary.json) | Public services, network components and maintenance |
| Atlassian Jira | [summary.json](https://jira-software.status.atlassian.com/api/v2/summary.json) | Jira Software Cloud |
| Atlassian Confluence | [summary.json](https://confluence.status.atlassian.com/api/v2/summary.json) | Confluence Cloud |
| Datadog | [history.rss](https://status.datadoghq.com/history.rss) | **US1 only**; latest 20 notices |
| Okta | [OktaTrustRSS](https://feeds.feedburner.com/OktaTrustRSS) | [Officially documented RSS](https://developer.okta.com/docs/concepts/monitor/); locally unreachable |
| Slack | [current](https://slack-status.com/api/v2.0.0/current), [history](https://slack-status.com/api/v2.0.0/history) | Status API; notices separate from incidents |
| Zoom | [summary.json](https://status.zoom.us/api/v2/summary.json) | Public services and maintenance |
| OpenAI | [summary.json](https://status.openai.com/api/v2/summary.json) | Public aggregate service status |
| Docker | [summary.json](https://www.dockerstatus.com/api/v2/summary.json) | Public services; incident endpoint required when summary omits incidents |
| Snowflake | [summary.json](https://status.snowflake.com/api/v2/summary.json) | Public services and regional components |
| Fastly | [rss](https://www.fastlystatus.com/rss/) | Public StatusCast updates; private security/account updates excluded |

Statuspage-compatible adapters also fetch `/api/v2/incidents.json?page=N`, with a
configurable maximum of four pages. Duplicates are merged by provider incident ID
and latest update. Repeated/unsupported pagination and history failures appear as
provider warnings. Current state remains available if optional history fails; when
summary omits incidents, the incident endpoint is mandatory.

Datadog's former Statuspage JSON endpoint returned HTTP 403; the implementation
uses its current [documented public RSS](https://docs.datadoghq.com/incident_response/status_pages/subscriptions/).
Okta's `/rss` route requires authentication and is not used as a workaround.

### Additional sources investigated — not integrated

These services are linked in the dashboard and excluded from source-success and
operational counts. No restricted API, unofficial proxy or HTML scraping is used.

| Source | Finding | Links |
|---|---|---|
| Downdetector | Commercial Enterprise access and credentials required | [Website](https://downdetector.com/) · [API](https://downdetectorapi.com/) |
| ThousandEyes Internet Outages Map | Map is public; API requires a bearer credential and account entitlements | [Map](https://www.thousandeyes.com/outages/) · [API](https://developer.cisco.com/docs/thousandeyes/getting-started/) |
| Cloudflare Radar | Free API with an account and Radar Read token; no token configured | [Outage center](https://radar.cloudflare.com/outage-center) · [API setup](https://developers.cloudflare.com/radar/get-started/first-request/) |
| StatusGator | Organization account and administrator-issued bearer token required | [Website](https://statusgator.com/) · [API v3](https://statusgator.com/api/v3/docs) |
| IsDown | API key and Enterprise plan per published quick start | [Website](https://isdown.app/) · [Requirements](https://dev.isdown.app/quick-start) |

## Run locally

The scanner requires **Python 3.12** and outbound HTTPS. It uses only the standard
library and does not alter existing Python environments.

```sh
python3 scripts/scan.py
python3 -m unittest discover -s tests -v
python3 scripts/build.py
python3 -m http.server 8765 --bind 127.0.0.1
```

Open `http://127.0.0.1:8765/`. A `file://` page cannot fetch JSON in most browsers.
The `dist/` Pages artifact contains only `index.html`, `assets/`, `data/status.json`
and `.nojekyll`; it excludes configuration, history storage, tests and source code.
Deployed script and stylesheet URLs include content versions to avoid reusing old
assets after an update. Reload an already-open tab to load a new interface release;
**Refresh data** updates the snapshot only.

Optional browser checks (Node.js 22+; dependencies are repository-local):

```sh
npm ci --ignore-scripts
npx playwright install chromium
npm run check
npm run test:browser
```

Playwright checks desktop/mobile layout, filtering, chart ranges, UTC switching,
failed refresh, failed first load, stale snapshots, safe rendering and 60-second
refresh. It also covers watchlist persistence, share links, export completeness,
chart investigation, sorting, scan gaps and confirmed-versus-suspected counts.
It starts/stops a local server automatically. To test the live site, set
`DASHBOARD_URL=https://firozkotta.github.io/global-outages/`.

## Collection and data contract

1. Eight workers request official HTTPS feeds with a 15-second socket timeout and
   at most one retry. Only transient errors are retried with capped backoff;
   401/403/404 are not retried. Responses are limited to 8 MiB. The Actions job has
   an overall timeout.
2. Adapters validate required response shapes. HTML, empty responses, malformed
   JSON/XML and unknown structured component states fail closed.
3. Incidents have provider-scoped IDs, UTC ISO dates, plain-text content and HTTPS
   links. Statuspage severity is preserved. Google high/medium/low maps to
   critical/major/minor; AWS disruption/degradation to major/minor; Slack
   outage/incident to major/minor. Other missing severities remain **unrated**.
4. AWS aggregate RSS has per-update GUIDs, so ongoing updates are grouped by
   service/region stream. This is a public stream summary, not a complete AWS
   event history. Fastly updates are grouped by incident URL. Distinct incident
   IDs with identical titles remain separate. Cross-provider incidents are never
   merged based merely on coincident timing.
5. RSS lifecycle uses explicit source-specific labels and completion phrases.
   Ambiguous records appear as **Unverified**. Microsoft's `Available` banner is
   not an incident. Disappearance becomes **No longer reported**, not an invented
   resolution/end time.
6. Failed providers retain their last successful active records and components
   with `availability: stale`, an error and the original `last_success_at`. Without
   an earlier success, availability is `unavailable`. Browser freshness expires
   after 45 minutes even if Actions stops. Failed browser refresh removes
   operational claims and retains the snapshot as stale.
7. JSON is written atomically per file. Closed records and scan samples expire
   after 30 days. Known ongoing incidents/upcoming maintenance survive until
   closed/withdrawn. Ambiguous old records expire after 30 days. Prior versions can
   remain in Git history; this is application retention, not a Git erasure promise.

`data/status.json` is a self-contained versioned snapshot containing scan metadata,
providers, incidents, scan samples and external-source notes. `data/history.json`
is the persistence ledger. The browser fetches only the self-contained snapshot,
avoiding inconsistent cross-file reads. Committed bootstrap data is real; fabricated
test scenarios are confined to `tests/`.

## GitHub Actions and deployment

[`scan-deploy.yml`](.github/workflows/scan-deploy.yml) runs on main pushes, manual
dispatch and `7,22,37,52 * * * *` UTC: every 15 minutes, away from the busiest hour
boundary. GitHub scheduling is best effort; runs can be delayed/skipped and public
repository schedules can be disabled after inactivity. The dashboard displays
overdue/stale states; its next expected scan is not a guarantee.

The collector restores JSON from a separate **`outage-data`** branch, scans,
validates the static artifact, and commits state there with a normal nonforce push.
History survives fresh runners without rewriting application commits on `main`.
Restore failures stop the workflow instead of silently resetting history. Only a
missing branch on first deployment uses the committed bootstrap data. Concurrency
serializes collection and deployment.

The deploy job uses the existing GitHub Pages Actions configuration and
`github-pages` environment. Official actions are pinned to immutable commit SHAs.
Permissions are scoped per job:

- Collector: `contents: write`, for persisting `outage-data`.
- Deployer: `pages: write`, `id-token: write`; no contents write.
- Tests: `contents: read`; no deploy/repository mutation privileges.

Actions supplies an ephemeral `GITHUB_TOKEN`. No PAT or provider credential is
required or committed. [`test.yml`](.github/workflows/test.yml) runs Python/browser
checks on pushes and PRs; scheduled scans run lightweight Python checks only.

```sh
gh workflow run scan-deploy.yml --ref main
gh run list --workflow scan-deploy.yml --limit 5
```

Provider failures are published as failure states. Code/configuration/storage
failures stop deployment and preserve the previous site. Fully failed scans do not
advance `last_successful_scan`; `last_complete_scan` tracks full-source success
separately from partial success.

## Security, accessibility and limits

- Python strips external HTML. Browser rendering uses `textContent`, never
  `innerHTML`. Links are HTTPS-only. XML entity/DOCTYPE declarations are rejected.
  A restrictive CSP prevents third-party scripts.
- No analytics, runtime CDN dependencies, remote fonts or mandatory subscriptions.
- Responsive navigation, labeled controls, visible keyboard focus, semantic
  headings, text-based status labels, reduced-motion support and chart data tables.
- Geography currently comes from Google structured locations and AWS region IDs.
  It is not guessed from narratives or presumed global. Other provider service
  names/text can identify affected locations without a structured geography filter.
- RSS first-report time may be the earliest update still in the feed, not actual
  impact start. Elapsed time is labeled accordingly; missing end times do not
  produce invented durations.
- History is limited to provider publication windows. Cloudflare may ignore
  pagination; Datadog returns only 20 notices. Thirty-day retention does not promise
  complete 30-day history on day one. Charts count records, not uptime or SLA.
- Microsoft 365/Azure public feeds omit tenant-specific health. AWS account events,
  Datadog sites other than US1, Fastly private updates and customer-managed
  Jira/Confluence are outside this configuration.
- No crowdsourced feed is connected; suspected outages are not invented. This
  does not provide comprehensive worldwide ISP/country outage detection. Additional
  intelligence services are linked with explicit access requirements.
