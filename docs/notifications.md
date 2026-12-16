Global Outages notifications

The first supported destination is the repository's
[**Global outage alerts** GitHub issue](https://github.com/firozkotta/global-outages/issues/1),
assigned to `firozkotta`. The notification workflow posts grouped
updates and mentions that recipient. Email and mobile delivery depend on the
recipient's GitHub notification settings; API acceptance does not prove human
receipt. Slack, Teams, Telegram, SMTP and SMS are not implemented in this release.
No provider API key, PAT, server or paid subscription is required.

Configuration: [`config/notifications.json`](../config/notifications.json).
Set `enabled` to `false` to pause sending. Closing the inbox issue does not pause
the workflow. Existing queued events remain in the ledger and may be delivered
after re-enabling. Review the queue before resuming after a long pause.

**Default rules**

| Event | Behavior |
|---|---|
| Active confirmed incident | Alert for Critical, Major and Unrated source severity; omit maintenance, advisories, Minor and unverified lifecycle records |
| First enabled scan | Alert for currently active eligible incidents; do not replay resolved historical incidents |
| Meaningful update | Alert when the status or severity of an already tracked incident changes; narrative-only updates do not send a new alert |
| Explicit recovery | Alert only when a previously tracked incident becomes resolved/postmortem in a fresh successful source snapshot |
| Incident withdrawn | State “recovery unconfirmed”; disappearance is never a recovery |
| Component-only major outage | Alert when the provider reports `major_outage` and no eligible incident already covers that provider; keep component evidence distinct from published incidents |
| Radar outage annotation | Separate RADAR-REPORTED / UNRATED alert for a fresh OUTAGE annotation with no end supplied and a configured scope; never increments provider incident counts |
| Radar end / reclassification | An explicit end closes a previously alerted outage; reclassification to other evidence withdraws it with recovery unconfirmed. Missing or stale records never close alerts |
| Source failure | Alert after two distinct failed scans, or the configured failure duration; connectivity feed failures are source failures, not country outages |
| Source restored | Say collection recovered; do not imply the provider's services recovered |
| Overdue scan | Alert when the published scan is older than 45 minutes; suppress the resulting flood of individual stale-source alerts |
| Published snapshot unavailable | Alert if the public JSON cannot be fetched or validated; retain existing tracked incidents |
| Scan/deployment workflow failure | Alert on a failed/timed-out/cancelled main-branch Scan and deploy run; recovery requires a newer successfully published snapshot |
| Unresolved reminder | Repeat at most twice, spaced at least four hours apart; incident reminders require fresh evidence |
| Manual test | Clearly label “TEST — not an outage”; no fabricated incident enters the dashboard data |

Unrated is not an invented Critical classification. This includes serious source
reports whose feed lacks a usable severity field. Set `incident_severities` and
`provider_ids` to adjust routing. Empty `provider_ids` monitors all configured
providers; source and monitor-health alerts remain enabled across the deployment.
Repeated source checks against the same snapshot do not increment failure counts.
Independent Atlas path observations are not sent as provider-confirmed outages.
Radar alerts use `radar_outage_alerts` and `radar_outage_types`, independently of
provider routing. Defaults cover NATIONWIDE, REGIONAL, NETWORK and PLATFORM reports.
Radar supplies no provider severity; these remain Unrated, with source attribution
and a CC BY-NC 4.0 license link. Narrative-only updates are suppressed; a scope or
cause change sends an update. The existing reminder limits apply. Maintenance and
other annotation types are not outage alerts. Source-restored messages concern
collection only. No Cloudflare credential is needed by the notification workflow.

**Delivery and persistence**

[`notifications.yml`](../.github/workflows/notifications.yml) runs after Scan and
deploy completes, on manual dispatch, and at `12,27,42,57 * * * *` UTC. Its separate
schedule allows it to detect a missed scanner run when GitHub Actions itself is
functioning. Both workflows still depend on GitHub. A full GitHub outage, disabled
Actions or delayed/dropped schedules can prevent the monitor from notifying you.
This is not an independent always-on heartbeat service.

An optional [Cloudflare watchdog](scheduling.md) can independently request scans
and overdue-alert checks when GitHub's scheduled triggers stop arriving. It needs
separate activation and credentials. Alert execution and issue delivery still
depend on GitHub; the watchdog does not create an independent email/SMS channel.

The alert workflow uses a separate **`outage-alerts`** branch containing
`notifications.json`. It stores tracked state, pending events, in-flight batch IDs
and verified delivery receipts. It never modifies `main` or `outage-data`. The
workflow serializes ledger writers, uses normal nonforce pushes and fails closed
if existing state cannot be restored. The ledger and alert issue are public: only
already-public outage information, safe operational errors and GitHub receipt links
are stored. Credentials are never included in them or the Pages artifact.

The queue is saved before sending, and a batch's membership stays fixed across
retries. Each batch has a stable marker. A retry reconciles comments previously
posted by `github-actions[bot]` before sending again, including when the server
accepted a request but the connection dropped before the client saw the response.
Comments from other users cannot forge delivery receipts. A successful POST is
read back and verified before the queue is cleared. If saving the receipt fails,
the next run can recover it from the inbox marker.

Requests have timeouts and bounded retries. Nontransient HTTP failures are not
retried immediately. Longer `Retry-After` delays are persisted as a “not before”
time across workflow runs. Pending delivery is visible in the workflow summary;
a failed delivery remains queued and fails its workflow step. The destination
can still reject or delay a message, so this is not a guarantee of exactly-once
email/mobile delivery. Inbox/comment edits or deletion can also prevent receipt
reconciliation. Do not manually edit machine markers.

At most three batches of ten events are sent per execution. This bounds notification
bursts; additional events remain queued. Delivery history and inactive tracked
state expire after 30 days. Pending events are never silently removed by retention.
Git branch history and GitHub issue comments have their own longer retention.

**Run and verify**

Preview local data without sending or writing notification state:

```sh
python3 scripts/notify.py --snapshot data/status.json
python3 -m unittest discover -s tests -p 'test_alert*.py' -v
```

The default CLI mode is read-only preview. Actual delivery requires `--deliver`,
an enabled configuration, an ephemeral workflow token and the expected repository
environment. It always fetches the published snapshot rather than accepting a
local replacement for live delivery.

Dispatch a labeled live delivery test:

```sh
gh workflow run notifications.yml --ref main -f send_test=true
```

Dispatch a normal check without a test:

```sh
gh workflow run notifications.yml --ref main
```

The test also evaluates real current conditions. If real alerts are pending, the
same digest can contain both real events and the separately labeled test event.
Repeating the same workflow run ID does not create another copy of that test.

In the workflow summary, verify the inbox link, pending count, any safe error and
the last verified channel-acceptance time. Verify the test comment in the issue,
then check your personal GitHub notification inbox and email/mobile settings.
Successful issue delivery is only the first verification layer; the workflow
cannot prove that a notification was read or reached an external mailbox.

**Permissions and recovery**

The notification job alone receives `contents: write` for its ledger and
`issues: write` for its inbox. No repository-wide default write permission is set.
The `workflow_run` trigger accepts this repository's main branch, checks out the
trusted current main branch, and does not execute triggering artifacts or code.
The token remains in the workflow environment; redirects cannot forward it to
another host. External narratives are escaped and cannot inject mentions.

If the ledger becomes corrupt, the workflow stops rather than silently resetting
deduplication. If an inbox is removed or its marker edited, delivery fails and
retains the queue. Restore/reconcile state explicitly; deleting the ledger can
cause active incidents to alert again. Existing issue URLs and receipts can be
used to recover the inbox and pending batch state.

Notification tests cover lifecycle transitions, source freshness, withdrawal,
component-only outages, routing, reminder limits, retention, corrupt state,
checkpoint failures, stable retry batches, timeouts after server acceptance,
receipt spoofing, rate limits, credential redaction and content escaping.

**Deployment verification — 2026-12-15 UTC**

- Implementation commit: `0b74e63`.
- [Application checks](https://github.com/firozkotta/global-outages/actions/runs/49434237715):
  99 Python tests and 42 desktop/mobile browser tests passed.
- [Pages deployment](https://github.com/firozkotta/global-outages/actions/runs/49434237718)
  succeeded. Dashboard and public JSON returned HTTP 200. Published scan:
  `2026-12-15T01:01:10Z`, with 20 of 21 provider feeds available.
- [Manual delivery test](https://github.com/firozkotta/global-outages/actions/runs/49434286527)
  posted an explicitly labeled test and detected the overdue snapshot. The issue
  was assigned to `firozkotta`; GitHub's notification API confirmed a mention
  notification for that account. External email/mobile receipt was not verified.
- [Automatic post-deployment evaluation](https://github.com/firozkotta/global-outages/actions/runs/49434500344)
  delivered scan recovery, source-availability warnings, and current provider-reported
  Critical/Major incidents. Source failures were not represented as service outages.
- [Normal repeat check](https://github.com/firozkotta/global-outages/actions/runs/49434640364)
  evaluated the same snapshot successfully without adding a comment or delivery
  receipt. Both verified deliveries remained unchanged; the queue was empty.

Recurring schedule execution was not established during this verification. A gap
from `2026-12-14T19:38:06Z` to `2026-12-15T01:01:10Z` was observed between published
scans, despite the active scheduled workflow configuration. Its cause was not
established. Manual execution and the completion trigger are verified; do not
interpret that evidence as a guaranteed 15-minute unattended alerting service.

Relevant platform documentation:
[GitHub notification configuration](https://docs.github.com/en/account-and-profile/managing-subscriptions-and-notifications-on-github/setting-up-notifications/configuring-notifications),
[issue comments API](https://docs.github.com/en/rest/issues/comments#create-an-issue-comment),
[scheduled workflow limitations](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule).
