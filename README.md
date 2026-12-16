# Global Outage Command Center

**Live dashboard: https://firozkotta.github.io/global-outages/**

A static, dark-mode command center for official cloud, SaaS, network and enterprise
service status. Python 3.12 is scheduled every 15 minutes using GitHub Actions. The browser
checks the latest published JSON every 60 seconds. No server, paid API or Python
package installation is required. The optional Cloudflare Radar integration uses
a free read-only API token stored in GitHub Actions secrets; other feeds are public.

Production scans run in GitHub's cloud, independently of your laptop. GitHub cron
is best effort: a 17-hour scheduling gap was observed on December 15–16, 2026.
An optional Cloudflare watchdog can recover overdue scans independently of that
scheduler. **It requires one-time activation**; see
[unattended scheduling, recovery and verification](docs/scheduling.md).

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
- Independent connectivity section with RIPE Atlas, IODA and Cloudflare Radar.
  Radar includes location/network search, lifecycle filters and source attribution.
  Independent evidence never inflates provider counts.
- GitHub notification inbox for major/critical/unrated confirmed incidents,
  recoveries, source failures and overdue scans; durable deduplication and retries.
  Email/mobile delivery depends on your GitHub settings. See
  [notification setup, rules and limitations](docs/notifications.md).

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

**Provider health comes from provider publications. Independent measurements
have their own limited scope.** Failed requests, malformed responses and stale snapshots never count as
operational. “No incidents reported” from a limited feed is not a healthy-service
guarantee. Confirmed means published by the provider, not independently measured.

## Provider registry and verified endpoints

Configuration: [`config/providers.json`](config/providers.json). Endpoints were
checked with real HTTP requests and their schemas parsed on **2026-12-14**.
All 25 providers are configured. Akamai, Twilio, Salesforce and MongoDB Cloud were
added using their official public APIs, without credentials or paid access.
Okta's documented RSS host failed DNS resolution locally and remains explicitly
unavailable until a scan succeeds. The deployed snapshot reports the latest result
from its runner; the committed bootstrap snapshot can predate registry additions.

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
| Google Workspace | [incidents.json](https://www.google.com/appsstatus/dashboard/incidents.json) | Public Gmail, Drive, Meet, Calendar and other Workspace products; [documented JSON schema](https://www.google.com/appsstatus/dashboard/incidents.schema.json) |
| Anthropic · Claude | [summary.json](https://status.claude.com/api/v2/summary.json) | Public Claude services; [API documentation](https://status.claude.com/api) |
| Stripe | [summary.json](https://www.stripestatus.com/api/v2/summary.json) | Public payments services and scheduled maintenance; [API documentation](https://www.stripestatus.com/api) |
| DigitalOcean | [summary.json](https://status.digitalocean.com/api/v2/summary.json) | Cloud services and regional components; [API documentation](https://status.digitalocean.com/api) |
| Akamai | [summary.json](https://www.akamaistatus.com/api/v2/summary.json) | Public CDN, edge and security incidents; customer-only details and the separate Akamai Cloud / Linode feed are excluded; [API documentation](https://www.akamaistatus.com/api) |
| Twilio | [summary.json](https://status.twilio.com/api/v2/summary.json) | Communications, authentication and reported carrier connectivity; separate SendGrid and Segment feeds are excluded; [API documentation](https://status.twilio.com/api) |
| Salesforce | [active incidents](https://api.status.salesforce.com/v1/incidents/active), [active maintenance](https://api.status.salesforce.com/v1/maintenances/preview?isActive=true) | Public Trust incidents, service/instance keys and active maintenance previews; [API documentation](https://api.status.salesforce.com/v1/docs/) |
| MongoDB Cloud | [summary.json](https://status.mongodb.com/api/v2/summary.json) | Public Atlas and Cloud services, not self-hosted installations or individual customer clusters; [API documentation](https://status.mongodb.com/api) |

Statuspage-compatible adapters also fetch `/api/v2/incidents.json?page=N`, with a
configurable maximum of four pages. Duplicates are merged by provider incident ID
and latest update. Repeated/unsupported pagination and history failures appear as
provider warnings. Current state remains available if optional history fails; when
summary omits incidents, the incident endpoint is mandatory.

Salesforce uses a dedicated Trust API adapter. It reads active incidents and
active maintenance previews, then backfills `/v1/incidents` with an explicit
30-day `startTime`, 100 records per page and the same configured page limit.
Current-feed failures retain last successful data as stale; optional history
failures or truncated/repeated pagination produce visible warnings. Historical
Active entries absent from the current feed cannot resurrect an outage.
Severity comes from open impact records (all impacts for a resolved incident),
with missing/unrecognized severity left unknown. Instance IDs remain service
labels, not inferred geography. Maintenance uses the source lifecycle; planned
end times never establish recovery. The full future maintenance calendar and
tenant-specific health are outside this integration's scope. Empty public feeds
mean “No incidents reported,” not “Operational.”

All four additions use the existing notification rules automatically: confirmed
critical, major and unrated incidents qualify; minor incidents and scheduled
maintenance do not trigger outage alerts. Akamai explicitly marks some security
notices with `impact: none`; its registry setting classifies those as informational
advisories, excluding them from outage counts and alerts. Missing severity remains
unrated. Public-feed coverage does not guarantee
visibility into every customer-specific failure.

Datadog's former Statuspage JSON endpoint returned HTTP 403; the implementation
uses its current [documented public RSS](https://docs.datadoghq.com/incident_response/status_pages/subscriptions/).
Okta's `/rss` route requires authentication and is not used as a workaround.

### NIST NVD security intelligence

The **Security** view collects the [NVD CVE API](https://nvd.nist.gov/developers/vulnerabilities)
using the repository Actions secret `NVD_API_KEY`. Only the collection step receives
the key; it is sent in the `apiKey` HTTP header to the fixed NVD endpoint. Redirects
are refused, errors are sanitized, and the browser only reads published JSON.
The key is never written to a public snapshot, artifact or repository file.

`config/providers.json` controls `nvd`: enabled, 120-minute collection interval,
180-minute freshness threshold, a rolling 30-day modification window, 500 rows per
page and at most four pages per query. Three queries collect CVSS v3 critical,
CVSS v4 critical and `hasKev` matches. Requests are serialized with at least 6.1
seconds between attempts, bounded retries and a 15-minute or server-directed
cooldown after failure. The normal 15-minute outage scan reuses the NVD cache until
its next collection is due. History is retained by NVD modification time, so old
CVEs with recent updates can appear; this is not a list of newly discovered bugs.

Each CVE includes source descriptions, publication/modification timestamps, all
reported CVSS assessments, available product/CPE applicability, references and KEV
annotations. The displayed CVSS prefers the newest version, then Primary, with
NVD preferred within that rank; attribution and other scores remain visible.
“Critical assessment” means at least one reported assessment is critical. Missing
scores stay unknown. Filtering/enrichment can omit newly published or otherwise
unmatched CVEs. These are global records, with **no asset inventory, installed
version or tenant matching**, and never affect outage summaries or health status.

Clickable **Critical, High, Medium, Low, None and Unrated** cards filter by the
displayed assessment's source-supplied severity. A CVE belongs to one category;
an alternative critical assessment remains visible as a separate badge and under
**Show → Any critical assessment**. Missing or unrecognized severity labels stay
Unrated. Known exploitation does not automatically change a CVSS category.
Lower-severity categories only cover records returned by the critical/KEV queries;
these counts are not a census of all NVD vulnerabilities.

The security timeline offers **24 hours, 7 days and 30 days**, based on **NVD last
modified**, **Published** or **Added to KEV**. Select a chart bar or its accessible
table row to inspect that time bucket; select it again or clear the selection to
return. Search, KEV and severity filters combine, and records can sort by severity,
newest date or oldest date. Severity-card counts follow search/Show/time selections
before applying the severity filter. A dedicated reset affects only security.

Timestamp windows end at the last successful **NVD** collection, so ordinary outage
scans do not move their boundaries. Publication dates older than the selected
period and missing KEV dates are explicitly counted outside the plotted results.
KEV dates have day precision: its periods use 1/7/30 UTC calendar days, and those
source dates never shift to the previous day in a western timezone. Other CVE
timestamps include the year and honor the local/UTC switch. This is a timeline of
the latest reported dates for retained records, not a complete modification audit
trail, a remediation tracker or proof of exposure. Stale collections remain marked.

Collection must complete all three queries. Invalid/incomplete pages, exhausted
page limits, authorization errors and failed requests retain last-success data as
stale. A failed source never becomes an empty successful feed. Rejected records
are excluded, and cache reuse does not advance the last-success timestamp.

`config/notifications.json` enables `nvd_kev_alerts`. The first fresh import seeds
a persistent baseline without historical notifications. Later newly observed KEV
entries added on or after the baseline date and within the 30-day notification
window send one **SECURITY · KNOWN EXPLOITED**
notification through the existing GitHub inbox. Date-only source fields cannot
establish intra-day ordering. Old KEV entries that are merely reanalyzed and
critical-only CVEs do not alert. No reminders or remediation/recovery claims are
inferred from disappearance. NVD collection failures use the existing source-health
alerts with NVD's own freshness threshold. KEV information is relayed by NVD;
the direct CISA catalog, EPSS and news feeds are not integrated in this change.

This product uses data from the NVD API but is not endorsed or certified by the NVD.

### Independent connectivity evidence

[`scripts/connectivity.py`](scripts/connectivity.py) collects these sources using
the same bounded request policy and worker pool. Configuration is under
`connectivity_sources`, separate from `providers`. Each feed has its own collection
state, last success, errors, attribution and original links. Provider summary cards,
filters, charts, exports and scan coverage remain scoped to provider publications.

**RIPE Atlas — integrated and verified with real public results.** Reads existing
[public probes](https://atlas.ripe.net/api/v2/probes/) and
[latest measurement results](https://atlas.ripe.net/docs/apis/rest-api-manual/measurements/results-and-latest/).
No account, API key, new measurement or probe administration is involved. Three
recent results per probe are read for two existing IPv4 ICMP ping measurements:
[1001 / K-root](https://atlas.ripe.net/measurements/1001/) and
[1009 / A-root](https://atlas.ripe.net/measurements/1009/). This tests sampled paths
to those targets, not DNS queries, general internet access or application uptime.

The fixed panel consists of three public probes on different reported IPv4 ASNs
in each of six countries, selected on 2026-12-14:

| Country | Probe IDs |
|---|---|
| United States | 28, 32, 202 |
| Brazil | 6349, 6410, 6602 |
| Germany | 555, 706, 882 |
| South Africa | 3454, 6569, 6779 |
| India | 385, 2501, 6953 |
| Australia | 203, 1000, 1002 |

Probe IDs stay fixed across scans; disconnected probes are not silently replaced
with connected ones. Country/ASN metadata is refreshed, and probes that cease to
be public are treated as missing. Raw source addresses are not published. Evidence
expires after **20 minutes**, even when its API request succeeds. Repeated no-reply
observations require three distinct fresh samples spanning at least four minutes
at **both** targets. They are labeled **suspected path disruptions**, never country
outages. Single-target loss, mixed replies, missing samples and stale evidence are
shown separately. ICMP filtering, a probe's local network or an individual target
can affect results. This small panel is not representative global coverage.

**IODA — integrated; live collection verified on December 15, 2026 UTC.**
The [public API](https://api.ioda.inetintel.cc.gatech.edu/v2/) initially timed out;
a later production scan collected 100 observations and displayed the result-limit
warning. Failures remain unavailable or stale, never operational. The parser follows the official
[API implementation](https://github.com/InetIntel/ioda-api) and is covered by schema
and failure tests. Each scan requests `/v2/outages/events` with `format=ioda`,
`entityType=country`, Unix `from`/`until` timestamps for the last 24 hours, and at
most two pages of 50 events. Limits or repeated pages produce coverage warnings.
Detector events remain **suspected**, with raw detector scores, original links and
source-supplied start/end times. Missing times are not invented; an empty result
does not establish connectivity. No geographic outage is inferred from a failed API.

**Cloudflare Radar — authenticated, optional integration.**
[`scripts/radar.py`](scripts/radar.py) reads the official
[`/radar/annotations/outages` API](https://developers.cloudflare.com/radar/investigate/outages/).
It queries a fixed 30-day interval with at most three pages of 100 records and
shows any incomplete-window warning. Annotation IDs are deduplicated. Locations,
ASNs, network names, scope, reported cause, start/end dates and original links are
preserved; narratives become plain text. Outages, ended reports, maintenance and
other annotations stay distinct. Missing end times do not prove current impact.
Radar does not supply provider severity, so no Critical/Major severity is invented.

Earlier records missing from a successful subsequent response remain visible as
stale for up to 30 days. Disappearance never implies recovery. Failed or rejected
requests retain the last successful collection as stale; missing credentials are
explicitly unavailable. `Retry-After` delays longer than a short request retry are
persisted across scans. Empty responses are not evidence of healthy connectivity.

Create a token with **Account → Radar → Read**, then store it as the repository
Actions secret **`CLOUDFLARE_RADAR_API_TOKEN`**. Account API tokens are supported by
Cloudflare. Only the main-branch scan step receives the token; the frontend and
notification job never receive it. Authorization is sent only to the fixed
Cloudflare endpoint, redirects are refused, and raw error bodies are not published.
Local scans work without the token and report Radar unavailable (or stale if cached).
Store any local credential in your shell environment, never in config or data files.

Radar reports have separate GitHub notifications for configured outage scopes;
explicit end reports close only previously alerted records. Other annotations and
maintenance do not create outage alerts. See [notification rules](docs/notifications.md).
Data is attributed to Cloudflare Radar, with a link to **CC BY-NC 4.0** and a note
that it was normalized. This license permits attributed noncommercial use; see
[Cloudflare's data license](https://developers.cloudflare.com/radar/).

Live verification: the [December 15, 2026 deployment](https://github.com/firozkotta/global-outages/actions/runs/49439760311)
authenticated successfully and published **11 Radar records** at `01:37:15Z`,
without a pagination warning. All 11 supplied end times, including the Meta
platform report; no historical outage was sent as a newly active alert. This is a
point-in-time verification, not a claim that the source will always remain available.

`data/status.json` includes `connectivity_sources` and `connectivity_history`.
The latter retains 30 days of per-scan collection and observation counts, separate
from incident history. These counts are available in JSON; the incident chart
does not chart measurements. Failed collections retain the last successful evidence
as stale, with attention/missing counts left unknown in the new history sample.

### Extended intelligence integration status

These services are linked in the dashboard. Radar collection health appears in
the independent evidence section; the other services remain unintegrated.
No access restriction is bypassed, and no unofficial proxy or HTML scraping is used.

| Source | Finding | Links |
|---|---|---|
| Downdetector | Commercial Enterprise access and credentials required | [Website](https://downdetector.com/) · [API](https://downdetectorapi.com/) |
| ThousandEyes Internet Outages Map | Map is public; API requires a bearer credential and account entitlements | [Map](https://www.thousandeyes.com/outages/) · [API](https://developer.cisco.com/docs/thousandeyes/getting-started/) |
| Cloudflare Radar | Integrated through a free Radar Read token; collection health shown separately | [Outage center](https://radar.cloudflare.com/outage-center) · [API setup](https://developers.cloudflare.com/radar/get-started/first-request/) |
| StatusGator | Not integrated; organization/admin-issued API token needed. Free tier permits 3 monitors | [Plans](https://statusgator.com/plans) · [API v3](https://statusgator.com/api/v3/docs) |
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

Actions supplies an ephemeral `GITHUB_TOKEN`. No PAT is required. The optional
Radar secret is scoped to the collection step and is never committed or published.
[`test.yml`](.github/workflows/test.yml) runs Python/browser
checks on pushes and PRs; scheduled scans run lightweight Python checks only.

The separate [notification workflow](.github/workflows/notifications.yml) runs
after scan/deploy and on its own 15-minute schedule. It has job-scoped
`contents: write` for the independent `outage-alerts` ledger and `issues: write`
for the alert inbox. It checks public snapshot age and can report missed scanner
runs, but it still shares GitHub as a dependency. No notification credentials
are added to the site or its JSON data. A labeled delivery test can be dispatched
with `gh workflow run notifications.yml --ref main -f send_test=true`.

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
- No crowdsourced feed is connected. Independent detector/path observations are
  unconfirmed and excluded from provider outage counts. This does not provide
  comprehensive worldwide ISP/country outage detection. Additional intelligence
  services are linked with explicit access requirements.
