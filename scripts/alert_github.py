"""GitHub issue inbox with receipt verification and retry deduplication.

Creation is reconciled after ambiguous network failures before retrying. Outbox
batches have stable markers; a restarted run checks existing comments first.
"""
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import json
import math
import re
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, build_opener, HTTPRedirectHandler

try:
    from .alert_rules import batch_id
    from .scan import clean, safe_url
except ImportError:
    from alert_rules import batch_id
    from scan import clean, safe_url

INBOX_MARKER = "<!-- global-outages-notifications:v1 -->"
SENDER = "github-actions[bot]"


class DeliveryError(Exception):
    """Only safe, fixed error messages may be exposed in the public ledger."""
    def __init__(self, message, retry_after_seconds=None):
        super().__init__(message)
        self.retry_after_seconds = retry_after_seconds


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def markdown(value, limit=900):
    value = clean(value, limit).replace("@", "@\u200b")
    return re.sub(r"([\\`*_{}\[\]()<>#!|])", r"\\\1", value)


def render(events, config):
    types = {"open":"NEW", "update":"UPDATE", "recovery":"RECOVERY", "withdrawn":"WITHDRAWN — recovery unconfirmed", "reminder":"REMINDER", "test":"TEST — not an outage"}
    body = [f"@{config['recipient']} — Global Outage Command Center", "",
            f"{len(events)} alert event(s). Times are UTC. Provider reports, Radar intelligence, security advisories and collection-health alerts are separate evidence types; none independently proves user impact.", ""]
    for event in events:
        severity = "UNRATED — review needed" if event["severity"] == "unknown" else event["severity"].upper()
        origin = " · RADAR-REPORTED" if event.get("category") == "radar" else ""
        if event.get("category") == "security": severity = "SECURITY · KNOWN EXPLOITED"
        body += [f"### {types[event['type']]} · {severity}{origin}",
                 f"**{markdown(event['provider'],120)}: {markdown(event['title'],300)}**", "",
                 f"Status: {markdown(event['status'],80)} · Observed by monitor: {event['created_at']}", ""]
        if event.get("started_at"):
            body += [f"Source start/report time: {markdown(event['started_at'],80)}", ""]
        if event.get("published_at"):
            body += [f"CVE publication time: {markdown(event['published_at'],80)}", ""]
        body += [markdown(event.get("detail")), ""]
        url = safe_url(event.get("source_url"))
        if url:
            # Angle destination syntax plus encoding prevents source text from injecting markup.
            url = url.replace("<", "%3C").replace(">", "%3E").replace("\n", "").replace("\r", "")
            body += [f"[Original source](<{url}>)", ""]
    body += [f"[Open dashboard]({config['dashboard_url']})", "",
             "No longer reported is not a confirmed recovery. Source-restored alerts concern data collection only.",
             f"<!-- outage-alert-batch:{batch_id(events)} -->"]
    return "\n".join(body)


class Client:
    def __init__(self, token, config, opener=None, sleep=time.sleep):
        if not token:
            raise DeliveryError("GitHub notification token is not configured")
        if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", config["repository"]) or not re.fullmatch(r"[A-Za-z0-9-]{1,39}", config["recipient"]):
            raise DeliveryError("Invalid GitHub notification destination")
        self.token, self.config = token, config
        self.opener = opener or build_opener(NoRedirect()).open
        self.sleep = sleep
        self.base = "https://api.github.com/repos/" + config["repository"]

    def call(self, method, suffix, payload=None):
        data = json.dumps(payload).encode() if payload is not None else None
        req = Request(self.base+suffix, data=data, method=method, headers={"Authorization":"Bearer "+self.token, "Accept":"application/vnd.github+json", "X-GitHub-Api-Version":"2022-11-28", "Content-Type":"application/json", "User-Agent":"GlobalOutagesAlerts/1.0"})
        with self.opener(req, timeout=self.config["request_timeout_seconds"]) as response:
            raw = response.read(4*1024*1024+1)
            if len(raw)>4*1024*1024:
                raise DeliveryError("GitHub notification response exceeded the size limit")
            return json.loads(raw)

    def retry_delay(self, exc, attempt):
        if isinstance(exc, HTTPError):
            if exc.code not in {408, 429, 500, 502, 503, 504}:
                raise DeliveryError(f"GitHub notification rejected with HTTP {exc.code}") from None
            value = exc.headers.get("Retry-After", "") if exc.headers else ""
            if value:
                try:
                    seconds = float(value)
                except ValueError:
                    try: seconds = (parsedate_to_datetime(value)-datetime.now(timezone.utc)).total_seconds()
                    except (ValueError, TypeError): seconds = 60
                if not math.isfinite(seconds) or seconds > 7*86400:
                    raise DeliveryError("GitHub returned an invalid retry delay; delivery remains queued") from None
                if seconds > 20:
                    raise DeliveryError("GitHub requested a longer retry delay; delivery remains queued", retry_after_seconds=seconds) from None
                return max(1, seconds)
        return min(2**attempt, 8)

    def read(self, suffix):
        for attempt in range(self.config["request_attempts"]):
            try:
                return self.call("GET", suffix)
            except (HTTPError, URLError, TimeoutError, ConnectionError) as exc:
                delay = self.retry_delay(exc, attempt)
                if attempt+1 >= self.config["request_attempts"]:
                    raise DeliveryError("GitHub notification read failed after bounded retries") from None
                self.sleep(delay)
        raise DeliveryError("GitHub notification read failed")

    def find_inbox(self):
        for page in range(1, 6):
            rows = self.read(f"/issues?state=all&per_page=100&page={page}&sort=updated&direction=desc")
            if not isinstance(rows, list): raise DeliveryError("Invalid GitHub issue list")
            for row in rows:
                if not row.get("pull_request") and row.get("user", {}).get("login") == SENDER and INBOX_MARKER in (row.get("body") or ""):
                    return row
            if len(rows) < 100: return None
        raise DeliveryError("Inbox search exceeded its limit; refusing to create a duplicate")

    def ensure_inbox(self, state, persist):
        number = state["channel_state"].get("issue_number")
        if number:
            row = self.read(f"/issues/{number}")
            if row.get("user", {}).get("login") != SENDER or INBOX_MARKER not in (row.get("body") or ""):
                raise DeliveryError("Configured notification inbox marker is missing")
            return number
        for attempt in range(self.config["request_attempts"]):
            existing = self.find_inbox()
            try:
                row = existing or self.call("POST", "/issues", {"title":"Global outage alerts", "body":f"{INBOX_MARKER}\n\nAutomated outage, recovery and monitoring alerts for this repository.\n\nAssigned recipient: @{self.config['recipient']}. Subscribe to this issue for updates. Email/mobile delivery depends on your GitHub notification settings.\n\nOnly public source evidence is posted here. Test messages are explicitly labeled. Closing this inbox does not disable the workflow; edit config/notifications.json to pause delivery.", "assignees":[self.config["recipient"]]})
                if type(row.get("number")) is not int or not row.get("html_url"):
                    raise DeliveryError("GitHub did not return an inbox receipt")
                state["channel_state"].update(issue_number=row["number"], issue_url=row["html_url"])
                persist()
                return row["number"]
            except (HTTPError, URLError, TimeoutError, ConnectionError) as exc:
                delay = self.retry_delay(exc, attempt)
                if attempt+1 >= self.config["request_attempts"]:
                    raise DeliveryError("GitHub inbox creation is unconfirmed; retry will reconcile existing issues") from None
                self.sleep(delay)
        raise DeliveryError("GitHub inbox unavailable")

    def find_receipt(self, number, marker, oldest_event_at):
        issue = self.read(f"/issues/{number}")
        total = issue.get("comments")
        if type(total) is not int or total < 0:
            raise DeliveryError("Invalid GitHub inbox comment count")
        # Pending batches are delivered oldest first. Check the newest 500 comments;
        # only this serialized workflow should post automated batches to the inbox.
        last = max(1, (total+99)//100)
        oldest_loaded = None
        for page in range(last, max(0, last-5), -1):
            rows = self.read(f"/issues/{number}/comments?per_page=100&page={page}")
            if not isinstance(rows, list): raise DeliveryError("Invalid GitHub comment list")
            for row in rows:
                created = row.get("created_at")
                if created: oldest_loaded = min(oldest_loaded or created, created)
                if row.get("user", {}).get("login") == SENDER and marker in (row.get("body") or ""):
                    return row
        if last > 5 and (not oldest_loaded or oldest_loaded > oldest_event_at):
            raise DeliveryError("Receipt search window is incomplete; refusing a potentially duplicate delivery")
        return None

    def send(self, number, events):
        marker = f"<!-- outage-alert-batch:{batch_id(events)} -->"
        body = render(events, self.config)
        for attempt in range(self.config["request_attempts"]):
            found = self.find_receipt(number, marker, min(event["created_at"] for event in events))
            if found:
                return {"id":str(found["id"]), "url":found["html_url"], "reconciled":True}
            try:
                result = self.call("POST", f"/issues/{number}/comments", {"body":body})
                if type(result.get("id")) is not int or not result.get("html_url"):
                    raise DeliveryError("GitHub did not return a notification receipt")
                verified = self.read(f"/issues/comments/{result['id']}")
                if verified.get("user", {}).get("login") != SENDER or marker not in (verified.get("body") or ""):
                    raise DeliveryError("GitHub notification receipt verification failed")
                return {"id":str(result["id"]), "url":result["html_url"], "reconciled":False}
            except (HTTPError, URLError, TimeoutError, ConnectionError) as exc:
                delay = self.retry_delay(exc, attempt)
                if attempt+1 >= self.config["request_attempts"]:
                    raise DeliveryError("GitHub delivery is unconfirmed; queued batch will be reconciled before retry") from None
                self.sleep(delay)
        raise DeliveryError("GitHub notification delivery failed")
