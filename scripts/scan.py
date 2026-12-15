#!/usr/bin/env python3
"""Collect official public status feeds. Python 3.12; standard library only.

Provider availability and service health are separate states. Invalid data can
never produce an operational provider. No source HTML is rendered by the client.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import copy
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
import hashlib
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
import socket
import tempfile
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlparse
from urllib.request import Request, urlopen
import xml.etree.ElementTree as ET

UTC = timezone.utc
ROOT = Path(__file__).resolve().parents[1]
MAX_BYTES = 8 * 1024 * 1024
CLOSED = {"resolved", "completed", "postmortem", "no_longer_reported"}
SEVERITIES = {"critical", "major", "minor", "unknown", "info"}


class SchemaError(ValueError):
    pass


def iso(value: datetime) -> str:
    return value.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def date(value) -> datetime | None:
    if not value or not isinstance(value, str):
        return None
    try:
        result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        try:
            result = parsedate_to_datetime(value)
        except (ValueError, TypeError, OverflowError):
            return None
    return result.replace(tzinfo=UTC) if result.tzinfo is None else result.astimezone(UTC)


def stamp(value) -> str | None:
    parsed = date(value)
    return iso(parsed) if parsed else None


class PlainText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "iframe"}:
            self.hidden += 1
        if tag in {"p", "div", "br", "li", "h1", "h2", "h3"}:
            self.parts.append(" ")

    def handle_endtag(self, tag):
        if tag in {"script", "style", "iframe"}:
            self.hidden = max(0, self.hidden - 1)
        self.parts.append(" ")

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def clean(value, limit=6000) -> str:
    parser = PlainText()
    parser.feed(str(value or ""))
    return re.sub(r"\s+", " ", "".join(parser.parts)).strip()[:limit]


def safe_url(value, fallback="") -> str:
    value = str(value or "").strip()
    parsed = urlparse(value)
    return value if parsed.scheme == "https" and parsed.hostname and not parsed.username else fallback


def request(url, settings, opener=urlopen, sleep=time.sleep):
    """Retry only transient errors; never bypass a 401 or 403."""
    if not safe_url(url):
        raise ValueError("Only public HTTPS endpoints are supported")
    for attempt in range(settings["retries"] + 1):
        try:
            req = Request(url, headers={"User-Agent": "GlobalOutages/1.0 (+https://github.com/firozkotta/global-outages)", "Accept": "application/json, application/rss+xml, application/atom+xml, application/xml, text/xml"})
            with opener(req, timeout=settings["timeout_seconds"]) as response:
                body = response.read(MAX_BYTES + 1)
                if len(body) > MAX_BYTES:
                    raise SchemaError("Response exceeds 8 MiB limit")
                if not body.strip():
                    raise SchemaError("Empty response")
                return body
        except (HTTPError, URLError, TimeoutError, socket.timeout, ConnectionError) as exc:
            retryable = not isinstance(exc, HTTPError) or exc.code in {408, 429, 500, 502, 503, 504}
            if not retryable or attempt >= settings["retries"]:
                raise
            sleep(min(2 ** attempt, 4))
    raise RuntimeError("Retry loop exhausted")


def json_object(body):
    obj = json.loads(body)
    if not isinstance(obj, dict):
        raise SchemaError("Expected JSON object")
    return obj


def require_list(obj, key):
    if key not in obj or not isinstance(obj[key], list):
        raise SchemaError(f"Missing or invalid {key} array")
    return obj[key]


def incident(provider, source_id, title, **kwargs):
    if not source_id or not title:
        raise SchemaError("Incident missing stable ID or title")
    item = {
        "id": provider["id"] + ":" + hashlib.sha256(str(source_id).encode()).hexdigest()[:20],
        "source_id": str(source_id), "provider_id": provider["id"],
        "provider": provider["name"], "category": provider["category"],
        "title": clean(title, 500), "kind": "incident", "confidence": "confirmed",
        "status": "unknown", "severity": "unknown", "active": True,
        "started_at": None, "start_basis": "not_provided", "updated_at": None,
        "ended_at": None, "services": [], "regions": [], "latest_update": "",
        "url": provider["url"], "stale": False,
    }
    item.update(kwargs)
    item["url"] = safe_url(item["url"], provider["url"])
    item["latest_update"] = clean(item["latest_update"])
    item["services"] = sorted(set(clean(s, 200) for s in item["services"] if s))
    item["regions"] = sorted(set(clean(s, 200) for s in item["regions"] if s))
    return item


def statuspage_incident(p, raw):
    if not isinstance(raw, dict) or raw.get("status") not in {"investigating", "identified", "monitoring", "resolved", "postmortem", "scheduled", "in_progress", "verifying", "completed"}:
        raise SchemaError("Invalid Statuspage incident")
    status = raw["status"]
    maintenance = status in {"scheduled", "in_progress", "verifying", "completed"} or bool(raw.get("scheduled_for"))
    updates = raw.get("incident_updates") or []
    latest = max(updates, key=lambda u: stamp(u.get("display_at") or u.get("created_at")) or "", default={})
    components = raw.get("components") or []
    if not isinstance(components, list) or any(not isinstance(c, dict) for c in components):
        raise SchemaError("Invalid incident components")
    raw_impact = raw.get("impact")
    advisory = not maintenance and p.get("no_impact_is_advisory", False) and raw_impact == "none"
    severity = raw_impact if raw_impact in SEVERITIES else "unknown"
    return incident(p, raw.get("id"), raw.get("name"),
                    status=status, active=status not in CLOSED,
                    kind="maintenance" if maintenance else "advisory" if advisory else "incident",
                    severity="info" if maintenance or advisory else severity,
                    started_at=stamp(raw.get("scheduled_for") or raw.get("started_at") or raw.get("created_at")),
                    start_basis="scheduled" if maintenance else ("source_start" if raw.get("started_at") else "reported"),
                    updated_at=stamp(raw.get("updated_at") or latest.get("created_at")),
                    ended_at=stamp(raw.get("resolved_at") or (raw.get("scheduled_until") if status == "completed" else None)),
                    services=[c.get("name") for c in components],
                    latest_update=latest.get("body", "No narrative update supplied."),
                    url=raw.get("shortlink") or urljoin(p["url"], "incidents/" + str(raw.get("id"))))


def in_scope(p, raw):
    pattern = p.get("incident_pattern")
    return not pattern or bool(re.search(pattern, str(raw.get("name", "")) + " " + " ".join(c.get("name", "") for c in raw.get("components", []) or []), re.I))


def collect_statuspage(p, settings, fetch):
    obj = json_object(fetch(p["endpoint"]))
    if not isinstance(obj.get("status"), dict) or obj["status"].get("indicator") not in {"none", "minor", "major", "critical", "maintenance"}:
        raise SchemaError("Invalid Statuspage status indicator")
    components = require_list(obj, "components")
    if any(not isinstance(c, dict) or not c.get("name") or c.get("status") not in {"operational", "degraded_performance", "partial_outage", "major_outage", "under_maintenance"} for c in components):
        raise SchemaError("Invalid component status")
    if "incidents" in obj:
        require_list(obj, "incidents")
    rows = list(obj.get("incidents", [])) + obj.get("scheduled_maintenances", [])
    warnings = []
    history_ids = set()
    history_url = p["endpoint"].replace("summary.json", "incidents.json")
    cutoff = datetime.now(UTC) - timedelta(days=settings["retention_days"])
    for page in range(1, settings["max_history_pages"] + 1):
        try:
            history = require_list(json_object(fetch(history_url + f"?page={page}")), "incidents")
            if not history:
                break
            ids = {i["id"] for i in history}
            if ids <= history_ids:
                warnings.append("History endpoint does not paginate; available source window only.")
                break
            history_ids |= ids
            # Summary is the authoritative current snapshot; duplicates are merged by update time.
            rows.extend(history)
            dates = [date(i.get("created_at")) for i in history]
            if any(d and d < cutoff for d in dates) or len(history) < 50:
                break
            if page == settings["max_history_pages"]:
                warnings.append("Historical backfill reached the configured page limit.")
        except Exception as exc:
            if "incidents" not in obj:
                raise SchemaError("Summary omits incidents and required incident endpoint failed") from exc
            warnings.append("History unavailable: " + error_text(exc))
            break
    filtered = [statuspage_incident(p, row) for row in rows if in_scope(p, row)]
    if p.get("component_pattern"):
        components = [c for c in components if re.search(p["component_pattern"], c["name"], re.I)]
        if not components and not filtered:
            raise SchemaError("Configured product scope no longer matches source schema")
    component_health = any(c["status"] not in {"operational", "under_maintenance"} for c in components)
    active = [i for i in deduplicate(filtered) if i["active"]]
    health = "incident" if any(i["kind"] == "incident" for i in active) or component_health else "operational"
    if health == "operational" and (any(i["kind"] == "maintenance" for i in active) or any(c["status"] == "under_maintenance" for c in components)):
        health = "maintenance"
    if health == "operational" and any(i["kind"] == "advisory" for i in active):
        health = "advisory"
    if not p.get("component_pattern") and obj["status"]["indicator"] not in {"none", "maintenance"}:
        health = "incident"
    return filtered, health, [{"name": clean(c["name"], 200), "status": c["status"]} for c in components], warnings


def collect_google(p, body):
    rows = json.loads(body)
    if not isinstance(rows, list):
        raise SchemaError("Expected Google incident array")
    items = []
    for row in rows:
        if not isinstance(row, dict) or not date(row.get("begin")):
            raise SchemaError("Invalid Google incident lifecycle")
        update = row.get("most_recent_update") or {}
        # Workspace may omit end on an open event; require an explicit source status.
        if "end" not in row and update.get("status") not in {"SERVICE_DISRUPTION", "SERVICE_OUTAGE", "AVAILABLE"}:
            raise SchemaError("Invalid Google incident lifecycle")
        if row.get("end") and not date(row["end"]):
            raise SchemaError("Invalid Google incident end time")
        closed = bool(row.get("end")) or update.get("status") == "AVAILABLE"
        locations = row.get("currently_affected_locations") or row.get("previously_affected_locations") or []
        items.append(incident(p, row.get("id"), row.get("external_desc"),
            status="resolved" if closed else "investigating", active=not closed,
            severity={"high":"critical", "medium":"major", "low":"minor"}.get(row.get("severity"), "unknown"),
            started_at=stamp(row["begin"]), start_basis="source_start", ended_at=stamp(row.get("end")),
            updated_at=stamp(row.get("modified")), latest_update=update.get("text", ""),
            services=[s.get("title") for s in row.get("affected_products", [])],
            regions=[s.get("title") for s in locations], url=urljoin(p["url"], row.get("uri", ""))))
    return items, "incident" if any(i["active"] for i in items) else "no_reported_incidents", [], []


def slack_incident(p, row):
    if row.get("status") not in {"active", "resolved"}:
        raise SchemaError("Unknown Slack lifecycle")
    notes = row.get("notes") or []
    latest = max(notes, key=lambda n: stamp(n.get("date_created")) or "", default={})
    kind = {"notice":"advisory", "maintenance":"maintenance"}.get(row.get("type"), "incident")
    return incident(p, row.get("id"), row.get("title"), status=row["status"],
        active=row["status"] != "resolved", kind=kind,
        severity={"outage":"major", "incident":"minor"}.get(row.get("type"), "info" if kind != "incident" else "unknown"),
        started_at=stamp(row.get("date_created")), start_basis="reported", updated_at=stamp(row.get("date_updated")),
        ended_at=stamp(row.get("date_updated")) if row["status"] == "resolved" else None,
        services=row.get("services") or [], latest_update=latest.get("body", ""), url=row.get("url"))


def collect_slack(p, settings, fetch):
    obj = json_object(fetch(p["endpoint"]))
    if obj.get("status") not in {"ok", "active"}:
        raise SchemaError("Unknown Slack status")
    rows = require_list(obj, "active_incidents")
    warnings = []
    items = [slack_incident(p, row) for row in rows]
    health = "incident" if any(i["kind"] == "incident" for i in items) else ("advisory" if items else "operational")
    if obj["status"] == "active" and not items:
        health = "unknown"
    try:
        history = json.loads(fetch(p["history_endpoint"]))
        if not isinstance(history, list):
            raise SchemaError("Expected Slack history array")
        items.extend(slack_incident(p, row) for row in history)
    except Exception as exc:
        warnings.append("History unavailable: " + error_text(exc))
    return items, health, [], warnings


def rss_lifecycle(adapter, title, description, raw_status, category):
    text = (title + " " + description).lower()
    kind = "maintenance" if category == "maintenance" or re.search(r"\bmaintenance\b", title, re.I) or re.search(r"\bscheduled maintenance\b", description[:150], re.I) else "incident"
    if adapter == "microsoft_rss":
        states = {"ServiceOperational":"resolved", "ServiceDegradation":"investigating", "ServiceInterruption":"investigating", "RestoringService":"monitoring", "ExtendedRecovery":"monitoring", "Investigating":"investigating"}
        return states.get(raw_status, "unknown"), kind, "unknown"
    if adapter == "azure_rss":
        if re.match(r"active\s*[-:]", title, re.I):
            return "investigating", kind, "unknown"
        if re.match(r"(?:resolved|mitigated)\s*[-:]", title, re.I):
            return "resolved", kind, "unknown"
    if adapter == "aws_rss":
        if re.match(r"(?:service is operating normally|resolved)", title, re.I):
            return "resolved", kind, "unknown"
        if re.match(r"service (disruption|degradation|impact):", title, re.I):
            severity = "major" if title.lower().startswith("service disruption:") else "minor" if title.lower().startswith("service degradation:") else "unknown"
            return "investigating", kind, severity
    if adapter == "datadog_rss":
        # Parse the first (latest) labeled update, never an older 'resolved' note.
        found = re.search(r"\b(Resolved|Investigating|Identified|Monitoring|Scheduled|In progress|Completed)\s*-", description[:300], re.I)
        if found:
            status = found.group(1).lower().replace(" ", "_")
            return status, "maintenance" if status in {"scheduled", "in_progress", "completed"} else kind, "unknown"
    if adapter == "fastly_rss":
        if re.search(r"\b(?:the|this) scheduled maintenance has been completed\b", description, re.I):
            return "completed", "maintenance", "info"
        if title.lower().startswith(("upcoming", "rescheduled:", "changes to", "[action required]")):
            return "active", "advisory", "info"
        # Only explicit completion phrases; don't interpret 'not resolved' as resolved.
        if re.search(r"\b(?:(?:this incident|this event|the issue) (?:has been|is) resolved|service has been fully restored|services .* have been fully restored|resolved this issue, and no impact remains)\b", description, re.I):
            return "resolved", kind, "unknown"
        if title.lower().startswith("retrospective:"):
            return "resolved", kind, "unknown"
    if kind == "maintenance":
        return "scheduled", kind, "info"
    return "unknown", kind, "unknown"


def collect_rss(p, body):
    if b"<!DOCTYPE" in body.upper() or b"<!ENTITY" in body.upper():
        raise SchemaError("XML document type/entity declarations are not permitted")
    root = ET.fromstring(body)
    channel = root.find("channel")
    if root.tag != "rss" or channel is None or not channel.findtext("title"):
        raise SchemaError("Expected RSS channel, not HTML or an error page")
    items = []
    adapter = p["adapter"]
    for row in channel.findall("item"):
        # Microsoft's informational banner is not a tenant-wide health signal.
        if adapter == "microsoft_rss" and row.findtext("status") == "Available":
            continue
        title, body_text = clean(row.findtext("title"), 500), clean(row.findtext("description"))
        link, guid = row.findtext("link"), row.findtext("guid")
        published = stamp(row.findtext("pubDate"))
        if not published:
            raise SchemaError("RSS item missing valid pubDate")
        source_id = guid or link
        status, kind, severity = rss_lifecycle(adapter, title, body_text, row.findtext("status"), row.findtext("category"))
        services, regions = [], []
        if adapter == "aws_rss":
            # AWS publishes multiple entries per ongoing service/region stream.
            stream = re.search(r"#(.+)_\d+$", guid or "")
            if stream:
                source_id = stream.group(1)
                region = re.search(r"((?:us|eu|ap|sa|ca|me|af|il|mx)-(?:gov-)?[a-z]+-\d+)", source_id)
                regions = [region.group(1)] if region else []
                services = [source_id[:region.start()].rstrip("-")] if region else [source_id]
                link = guid
        elif adapter in {"fastly_rss", "datadog_rss"}:
            source_id = link or guid
        if adapter == "azure_rss":
            services = [re.sub(r"^(?:Active|Resolved|Mitigated)\s*[-:]\s*", "", title, flags=re.I)]
        items.append(incident(p, source_id, title, status=status, kind=kind, severity=severity,
            active=status not in CLOSED, started_at=published, start_basis="reported",
            updated_at=published, ended_at=published if status in CLOSED else None,
            services=services, regions=regions, latest_update=body_text, url=link))
    items = deduplicate(items)
    active = [i for i in items if i["active"]]
    health = "incident" if any(i["kind"] == "incident" and i["status"] != "unknown" for i in active) else "no_reported_incidents"
    if any(i["status"] == "unknown" for i in active):
        health = "unknown" if health != "incident" else health
    if health == "no_reported_incidents" and active:
        health = "maintenance" if any(i["kind"] == "maintenance" for i in active) else "advisory"
    return items, health, [], []


def deduplicate(items):
    merged = {}
    for raw in items:
        item = copy.deepcopy(raw)
        old = merged.get(item["id"])
        if old:
            earliest = min(filter(None, [old.get("started_at"), item.get("started_at")]), default=None)
            if (old.get("updated_at") or "") > (item.get("updated_at") or ""):
                item = old
            item["started_at"] = earliest
        merged[item["id"]] = item
    return list(merged.values())


def error_text(exc):
    if isinstance(exc, HTTPError):
        return f"HTTP {exc.code} from public feed"
    if isinstance(exc, (TimeoutError, socket.timeout)):
        return "Source request timed out"
    if isinstance(exc, URLError):
        return "Source connection failed: " + clean(exc.reason, 150)
    return type(exc).__name__ + ": " + clean(exc, 180)


def collect_provider(p, settings, previous, now, fetch=None):
    state = {k: p[k] for k in ("id", "name", "category", "url", "endpoint", "adapter", "scope")}
    state.update({"checked_at": iso(now), "availability": "available", "last_success_at": iso(now), "error": None, "warnings": [], "components": [], "health": "unknown", "incidents": []})
    started = time.monotonic()
    fetch = fetch or (lambda url: request(url, settings))
    try:
        if p["adapter"] == "statuspage":
            result = collect_statuspage(p, settings, fetch)
        elif p["adapter"] == "slack":
            result = collect_slack(p, settings, fetch)
        elif p["adapter"] == "google":
            result = collect_google(p, fetch(p["endpoint"]))
        elif p["adapter"] == "salesforce":
            try:
                from .salesforce import collect
            except ImportError:
                from salesforce import collect
            result = collect(p, settings, fetch, now)
        else:
            result = collect_rss(p, fetch(p["endpoint"]))
        state["incidents"], state["health"], state["components"], state["warnings"] = result
        state["incidents"] = deduplicate(state["incidents"])
    except Exception as exc:
        # Retain the last successful payload, but never retain its availability.
        if previous and previous.get("last_success_at"):
            for key in ("last_success_at", "components", "incidents", "health"):
                state[key] = copy.deepcopy(previous.get(key))
            state["availability"] = "stale"
            for item in state["incidents"] or []:
                item["stale"] = True
        else:
            state.update(availability="unavailable", last_success_at=None, health="unknown")
        state["error"] = error_text(exc)
    state["latency_ms"] = round((time.monotonic() - started) * 1000)
    return state


def retain(items, now, days):
    cutoff = now - timedelta(days=days)
    # Ongoing incidents survive the history window. Closed events expire by end,
    # or last source update if the provider never published an end time.
    return [i for i in items if (i.get("active") and i.get("status") != "unknown") or (date(i.get("ended_at") or i.get("updated_at") or i.get("started_at")) or datetime.min.replace(tzinfo=UTC)) >= cutoff]


def assemble(settings, states, previous, history, now):
    old_items = {i["id"]: copy.deepcopy(i) for i in history.get("incidents", [])}
    for state in states:
        current_ids = {i["id"] for i in state["incidents"]}
        for item in old_items.values():
            if item["provider_id"] != state["id"]:
                continue
            item["stale"] = state["availability"] != "available"
            if item["active"] and item["id"] not in current_ids and state["availability"] == "available":
                # Disappearance is not proof of resolution. Preserve that distinction.
                item.update(active=False, status="no_longer_reported", ended_at=None)
        for item in state["incidents"]:
            prior = old_items.get(item["id"], {})
            item["first_seen_at"] = prior.get("first_seen_at", iso(now))
            item["last_seen_at"] = iso(now) if state["availability"] == "available" else prior.get("last_seen_at")
            if prior.get("started_at") and item.get("start_basis") == "reported":
                item["started_at"] = min(prior["started_at"], item["started_at"] or prior["started_at"])
            old_items[item["id"]] = item
        state["incidents"] = retain(state["incidents"], now, settings["retention_days"])
    items = sorted(retain(list(old_items.values()), now, settings["retention_days"]), key=lambda i: i.get("updated_at") or "", reverse=True)
    # Provider snapshots need only active incidents for failure recovery; history
    # stores the closed records. Avoid quadratic duplication of large feeds.
    for state in states:
        state["incidents"] = [i for i in state["incidents"] if i["active"]]
    available = sum(s["availability"] == "available" for s in states)
    countable = [i for i in items if i["active"] and not i["stale"] and i["kind"] == "incident" and i["status"] != "unknown" and i.get("confidence") == "confirmed"]
    counts = {level: sum(i["severity"] == level for i in countable) for level in ("critical", "major", "minor", "unknown")}
    counts.update(operational=sum(s["availability"] == "available" and s["health"] == "operational" for s in states), unavailable=len(states)-available)
    scan_id = iso(now)
    snapshot = {"at": scan_id, **counts, "available_sources": available, "total_sources": len(states)}
    cutoff = now - timedelta(days=settings["retention_days"])
    snapshots = [s for s in history.get("snapshots", []) if date(s.get("at")) and date(s["at"]) >= cutoff and s["at"] != scan_id]
    snapshots.append(snapshot)
    output = {
        "schema_version": 1, "scan_id": scan_id, "generated_at": scan_id,
        "last_successful_scan": scan_id if available else previous.get("last_successful_scan"),
        "last_complete_scan": scan_id if available == len(states) else previous.get("last_complete_scan"),
        "scan_status": "complete" if available == len(states) else "partial" if available else "failed",
        "next_expected_scan": iso(next_scan(now, settings)),
        "stale_after_minutes": settings["stale_after_minutes"], "retention_days": settings["retention_days"],
        "collection_started_at": history.get("collection_started_at", scan_id),
        "summary": counts, "providers": states, "incidents": items,
        "external_sources": settings.get("external_sources", []), "snapshots": snapshots,
    }
    return output, {"schema_version": 1, "scan_id": scan_id, "collection_started_at": output["collection_started_at"], "incidents": items, "snapshots": snapshots}


def next_scan(now, settings):
    interval = settings["scan_interval_minutes"]
    offset = settings.get("schedule_offset_minutes", 0)
    next_minute = ((int(now.timestamp()) // 60 - offset) // interval + 1) * interval + offset
    return datetime.fromtimestamp(next_minute * 60, UTC)


def load_json(path, default):
    if not path.exists():
        return default
    # A corrupt saved state must fail loudly rather than silently erase history.
    return json.loads(path.read_text())


def atomic_json(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as handle:
        json.dump(obj, handle, ensure_ascii=False, separators=(",", ":"))
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())
        temp = handle.name
    os.replace(temp, path)


def validate_config(settings):
    providers = settings["providers"]
    if not providers or len({p["id"] for p in providers}) != len(providers):
        raise ValueError("Provider IDs must be unique and nonempty")
    if not 1 <= settings["max_workers"] <= 32 or not 0 <= settings["retries"] <= 3 or not 1 <= settings["timeout_seconds"] <= 60:
        raise ValueError("Unsafe concurrency, retry or timeout configuration")
    if not 1 <= settings["max_history_pages"] <= 10 or settings["retention_days"] != 30:
        raise ValueError("Use 1–10 history pages and 30-day retention")
    for p in providers:
        if not safe_url(p["endpoint"]) or not safe_url(p["url"]):
            raise ValueError("Provider endpoints and links must use HTTPS")
        if p["adapter"] not in {"statuspage", "google", "slack", "salesforce", "rss", "aws_rss", "azure_rss", "microsoft_rss", "datadog_rss", "fastly_rss"}:
            raise ValueError("Unknown provider adapter")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=ROOT / "config/providers.json")
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data")
    args = parser.parse_args()
    settings = load_json(args.config, {})
    validate_config(settings)
    try:
        from . import connectivity, nvd
    except ImportError:
        import connectivity, nvd
    connectivity.validate_sources(settings.get("connectivity_sources", []))
    if settings.get("nvd"): nvd.validate_config(settings["nvd"])
    previous = load_json(args.data_dir / "status.json", {})
    history = load_json(args.data_dir / "history.json", {})
    cached = {p["id"]: p for p in previous.get("providers", [])}
    evidence_cached = {s["id"]: s for s in previous.get("connectivity_sources", [])}
    security_cached = {s["id"]: s for s in previous.get("security_sources", [])}
    now = datetime.now(UTC)
    with concurrent.futures.ThreadPoolExecutor(max_workers=settings["max_workers"]) as pool:
        provider_jobs = [pool.submit(collect_provider, p, settings, cached.get(p["id"]), now) for p in settings["providers"]]
        evidence_jobs = [pool.submit(connectivity.collect_source, s, settings, evidence_cached.get(s["id"]), now) for s in settings.get("connectivity_sources", [])]
        security_job = pool.submit(nvd.collect, settings["nvd"], settings, security_cached.get("nvd"), now) if settings.get("nvd",{}).get("enabled") else None
        states = [job.result() for job in provider_jobs]
        evidence = [job.result() for job in evidence_jobs]
        security = [security_job.result()] if security_job else []
    # Timestamp completion, not the start of a potentially slow scan.
    finished = datetime.now(UTC)
    evidence_history = connectivity.retain_history(history.get("connectivity_history", []), evidence, finished, settings["retention_days"])
    output, history = assemble(settings, states, previous, history, finished)
    output.update(connectivity_sources=evidence, connectivity_history=evidence_history, security_sources=security)
    history["connectivity_history"] = evidence_history
    atomic_json(args.data_dir / "history.json", history)
    atomic_json(args.data_dir / "status.json", output)
    for state in states:
        print(f"{state['id']:16} {state['availability']:12} {state['health']:22} {len(state['incidents']):3} active | {state['error'] or '; '.join(state['warnings']) or 'OK'}")
    for state in evidence:
        print(f"{state['id']:16} {state['availability']:12} independent evidence    {len(state['observations']):3} rows | {state['error'] or '; '.join(state['warnings']) or 'OK'}")
    for state in security:
        print(f"{state['id']:16} {state['availability']:12} security intelligence   {len(state['records']):3} CVEs | {state['error'] or 'OK'}")
    print(f"Scan {output['scan_status']}: {len(output['incidents'])} retained incidents; {output['generated_at']}")
    # Source failures are published as data. Code/config/storage failures still
    # exit nonzero, and therefore cannot replace a working Pages deployment.


if __name__ == "__main__":
    main()
