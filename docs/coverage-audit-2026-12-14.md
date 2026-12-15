Global Outage Command Center — coverage audit, 14 December 2026

**Finding: majority coverage of worldwide critical outages is not established.**

The dashboard has a useful foundation of public provider reports, especially AWS,
Azure and Google Cloud. Provider presence does not prove coverage of all that
provider's products, regions or customers. There is no defined global incident
denominator or independent recall benchmark against which to claim a majority.
Cloud market share, feed availability and outage-detection coverage are different
measurements.

This audit inspected the registry, normalization and frontend logic at commit
`51edd7b`, and the public snapshot collected at **2026-12-14 19:38:06 UTC**,
retrieved at approximately 20:02 UTC. The figures below describe that snapshot;
they are not continuing statements about current service health.

**Measured coverage**

- 21 configured provider integrations; 20 successfully collected and one
  unavailable (Okta returned a response that was not valid RSS).
- 247 retained records: 192 incidents, 52 maintenance records and three advisories.
  Five incidents were active and confirmed in the snapshot.
- 45 of the 192 incident records had unknown severity. This does not imply that
  those incidents were critical; it means severity cannot be inferred from the
  stored label alone.
- 245 of all 247 records had no normalized structured geography. Some source
  component names and narratives still contain location information.
- RIPE Atlas covers 18 fixed public probes in six countries, testing IPv4 ping to
  two root-server targets. At collection, 15 probes had replies to both targets,
  one had mixed evidence and two had stale evidence. Measurements expire after
  20 minutes independently of successful feed collection. This is not consumer
  application, DNS-query, mobile-carrier or representative country-wide monitoring.
- IODA remained unavailable. Cloudflare Radar, ThousandEyes, Downdetector,
  StatusGator and IsDown were not connected.
- Stored collection began on 14 December at 17:19 UTC, with eight scan samples.
  Feed backfill supplies older incident records, but is not evidence of 30 days
  of continuous monitoring. The observed gap from 18:29:47 to 19:38:06 was
  **68 minutes 19 seconds**; its cause was not established by this audit.

Source: [published snapshot](https://firozkotta.github.io/global-outages/data/status.json),
[registry](../config/providers.json), [scanner](../scripts/scan.py),
[frontend](../assets/app.js).

**Coverage by area**

These assessments concern the configured scope. Missing names are examples of
important gaps, not an exhaustive list or a ranked global market census.

| Area | Current coverage | Important gaps |
|---|---|---|
| Cloud infrastructure | AWS, Azure, Google Cloud, DigitalOcean public reports | Oracle OCI, IBM Cloud, Alibaba Cloud, Tencent Cloud, OVHcloud and other regional providers; account/project-specific incidents |
| Internet delivery and DNS | Cloudflare and Fastly provider status; small Atlas probe sample | Akamai, additional DNS providers/registrars, backbone/transit failures, mobile/broadband carriers and country disruptions |
| Identity and security | Okta configured but currently unusable; limited indirect Microsoft coverage | Auth0, Duo, Zscaler, Prisma Access, broader Entra health and security-agent/update disruptions |
| Enterprise productivity and business applications | Limited Microsoft 365 public feed; Workspace, Jira, Confluence, Slack and Zoom | Salesforce core services, ServiceNow, SAP, Workday, Adobe; fuller Teams/Exchange/SharePoint tenant health |
| Consumer platforms | No dedicated consumer-platform integrations | Meta apps, Apple/iCloud, YouTube consumer service, X, TikTok, Discord, Telegram and other large consumer services |
| Payments and commerce | Stripe | PayPal/Braintree, Adyen, Shopify, card networks, bank and regional payment-rail disruptions |
| Developer, hosting and data services | GitHub, Docker, Terraform and Snowflake | GitLab, Bitbucket, npm, Vercel, Netlify, MongoDB Atlas, Databricks, Confluent and other database/hosting platforms |
| Communications APIs and email delivery | Slack and Zoom collaboration services | Twilio/SendGrid, Vonage, Sinch and carrier-specific SMS/voice failures |
| AI and observability | OpenAI, Claude, Datadog US1; some cloud-hosted AI services through cloud reports | Other Datadog sites, other observability services, and explicit verification of Gemini/AI Studio and other AI product scopes |

Corporate ownership and hosting relationships do not provide incident coverage:
Slack does not cover Salesforce CRM; AWS does not cover every hosted application;
Google Cloud does not establish YouTube consumer availability; an Okta feed does
not automatically cover Auth0; Jira/Confluence do not cover all Atlassian products.

**Detection and interpretation gaps**

1. **The Critical tile is not an exhaustive list of high-impact outages.**
   Statuspage incident impact and Google severity are normalized into the existing
   labels. AWS RSS disruption maps to Major and degradation to Minor; its adapter
   does not produce Critical. Azure, Microsoft 365, Datadog RSS and Fastly incidents
   lack a reliable critical-severity mapping and can remain Unrated. Unknown
   lifecycle records are shown under Unverified. Component-only service problems
   can change the provider matrix without creating a countable incident record.
   Preserve source severity, but add a separate, explained investigation priority
   based on affected services, regions and corroboration. Do not manufacture
   provider-confirmed critical severity.

2. **Official reports are incomplete and can arrive after impact begins.**
   Azure explicitly reserves its public page for broad incidents and other
   exceptional cases. Microsoft 365 tenant health requires authorized Graph access.
   Public provider reports alone cannot verify every user experience. Optional
   tenant integrations should have an appropriate private view and must not publish
   tenant-specific information by default.
   [Azure publication scope](https://learn.microsoft.com/en-us/azure/service-health/azure-status-overview),
   [Microsoft Graph service health](https://learn.microsoft.com/en-us/graph/api/resources/service-communications-api-overview?view=graph-rest-1.0).

3. **Timeliness is best effort.**
   Detection includes provider publication delay, the nominal 15-minute polling
   interval, execution/deployment time and possible scheduler delays. Browser
   refresh every 60 seconds does not scan providers. The recorded 68-minute gap
   warrants investigation. GitHub documents delayed and potentially dropped
   scheduled jobs. Collection and hosting also share GitHub as a dependency, so
   a GitHub incident can impair this monitor. Add scan-age alerting and assess
   redundancy if guaranteed response time becomes a requirement.
   [GitHub schedule behavior](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule).

4. **Country and carrier coverage is very limited.**
   IODA is currently unusable; the small Atlas panel cannot substitute for broad
   internet measurements. Cloudflare provider status is separate from Radar.
   Restore IODA if possible, add Radar with a read-only token, and expand independent
   measurement coverage transparently. Radar itself observes traffic through
   Cloudflare and is not an exhaustive internet census.
   [Radar access and scope](https://developers.cloudflare.com/radar/get-started/first-request/).

5. **The dashboard is passive and lacks event correlation.**
   It has no configured critical-event notification delivery. It does not group
   related downstream provider reports into one larger event, infer causation, or
   systematically compare them with an independent incident benchmark. A provider
   incident count is not a count of distinct global root-cause events. A severe
   endpoint software update incident may also require official advisory evidence
   beyond cloud status feeds; an advisory alone is not proof of an outage.

**Feasibility of useful additions**

| Candidate | Evidence checked during this audit | Integration assessment |
|---|---|---|
| Akamai | Official API documentation; summary endpoint returned HTTP 200 with components and incidents | Practical public integration; classify security advisories separately from service outages |
| Twilio | Official API documentation; summary returned HTTP 200 with components and incidents | Practical public integration; scope includes SendGrid and Segment components; individual carrier notices do not imply a global outage |
| Duo | Official API documentation; summary returned HTTP 200 with components and incident array | Practical public integration; preserve deployment/component scope |
| Oracle OCI | Official documentation provides RSS subscription and status JSON | Documented route; incident-feed schema still needs live validation |
| Auth0 | Official page/support documentation exposes public-cloud RSS subscription with scope considerations | Validate regional/tenant selection before implementation |
| Vercel and MongoDB | Official public status API documentation verified | Good next public-feed candidates; live schema checks still required |
| Salesforce | Trust API documentation found; sampled `/v1/instances/status` request returned HTTP 400 | Important target, but request/API requirements need resolution before claiming it is ready |
| Meta | Official business-status page verified | Important gap; supported automatic feed not validated here; business status is not comprehensive consumer-app monitoring |
| Apple, PayPal, Adyen, ServiceNow, SAP, regional carriers | Coverage gaps identified; selected official status pages reviewed | Validate supported feeds, licensing, account scope and access individually; do not assume a public page supplies a public API |
| Cloudflare Radar | Official documentation requires an account token with Radar Read permission | No token configured; remains not integrated; review applicable usage terms |

Official sources:
[Akamai API](https://www.akamaistatus.com/api),
[Twilio API](https://status.twilio.com/api),
[Duo API](https://status.duo.com/api),
[OCI status documentation](https://docs.oracle.com/en-us/iaas/Content/General/Concepts/status-service.htm),
[Auth0 subscriptions](https://support.auth0.com/center/s/article/How-to-subscribe-to-service-status-updates),
[Vercel API](https://www.vercel-status.com/api),
[MongoDB API](https://status.mongodb.com/api),
[Salesforce API documentation](https://api.status.salesforce.com/v1/docs/),
[Meta business status](https://metastatus.com/),
[Apple system status](https://www.apple.com/support/systemstatus/),
[Adyen status scope](https://status.adyen.com/).

**Recommended sequence**

1. Repair existing coverage and interpretation first: investigate Okta and IODA
   failures and scan gaps; clearly label feed freshness as configured-feed health;
   surface major, unrated and component-only disruptions alongside Critical.
2. Add infrastructure and access dependencies: Akamai, Duo, Twilio/SendGrid, OCI
   and Auth0. Add Salesforce, Meta and payment services as their supported feeds
   are validated. Prioritize actual impact and dependency role over provider count.
3. Add broader network evidence through Radar and recovered IODA; expand regional
   cloud, carrier and probe coverage. Maintain separate measured/suspected labels.
4. Add the next SaaS/data/developer services, scoped by product and region rather
   than brand alone; then add notification delivery and evidence-based correlation.
5. Define a critical-service catalog and a high-impact incident criterion. Over
   at least 30 days, compare capture against independently verified incidents for
   that catalog. Report detected/eligible events, detection latency, missed events,
   false positives, source availability and geographic scope separately. Only then
   make a numeric coverage claim, limited to the stated benchmark.

This is an audit and recommendation. No provider integration, severity rule,
workflow or deployed application behavior was changed as part of this audit.
