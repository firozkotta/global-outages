"""Salesforce Trust public API; no authentication or tenant-specific data.

The live API adds status/type/severity fields to its documented impact records.
Keep unknown severity explicit and never infer geographic scope from instance IDs.
"""
from datetime import timedelta
import json
from urllib.parse import urlencode

try:
    from .scan import SchemaError, clean, date, deduplicate, error_text, incident, iso, stamp
except ImportError:
    from scan import SchemaError, clean, date, deduplicate, error_text, incident, iso, stamp

PAGE_SIZE = 100


def rows(body):
    result = json.loads(body)
    if not isinstance(result, list) or any(not isinstance(r, dict) or type(r.get("id")) is not int or r["id"] <= 0 for r in result):
        raise SchemaError("Invalid Salesforce record array")
    return result


def array(raw, key, item_type):
    value = raw.get(key, [])
    if not isinstance(value, list) or any(not isinstance(v, item_type) for v in value):
        raise SchemaError("Invalid Salesforce " + key)
    return value


def services(raw):
    return array(raw, "serviceKeys", str) + ["Instance " + v for v in array(raw, "instanceKeys", str)]


def parse_incident(p, raw):
    impacts = array(raw, "IncidentImpacts", dict)
    for impact in impacts:
        if not date(impact.get("startTime")) or not isinstance(impact.get("type"), str):
            raise SchemaError("Invalid Salesforce impact start/type")
        if impact.get("endTime") is not None and not date(impact["endTime"]):
            raise SchemaError("Invalid Salesforce impact end")
        if date(impact.get("endTime")) and date(impact["endTime"]) < date(impact["startTime"]):
            raise SchemaError("Salesforce impact ends before it starts")
    open_impacts = [i for i in impacts if not i.get("endTime")]
    status = raw.get("status")
    if status is None:
        status = "Active" if open_impacts else "Resolved" if impacts else "Unknown"
    if status not in {"Active", "Resolved", "Unknown"}:
        raise SchemaError("Unrecognized Salesforce incident lifecycle")
    if status == "Resolved" and open_impacts:
        raise SchemaError("Resolved Salesforce incident has open impacts")
    active = status != "Resolved"
    severity_values = {i.get("severity", "unknown") for i in (open_impacts if active else impacts)}
    # Unknown impacts remain unrated unless a known major/critical impact already
    # establishes alert-level severity. Never promote a degradation by its title.
    severity = next((s for s in ("critical", "major") if s in severity_values), None)
    if severity is None:
        severity = "minor" if severity_values == {"minor"} else "info" if severity_values == {"info"} else "unknown"
    events = array(raw, "IncidentEvents", dict)
    timeline = array(raw, "timeline", dict)
    updates = events + timeline
    latest = max(updates, key=lambda v: stamp(v.get("createdAt")) or "", default={})
    start = min((stamp(i["startTime"]) for i in impacts), default=None)
    end = max((stamp(i["endTime"]) for i in impacts if i.get("endTime")), default=None) if not active else None
    keys = array(raw, "serviceKeys", str)
    title = f"{clean(raw.get('type') or 'Service incident', 80)} — {', '.join(keys) or 'Salesforce'} (#{raw['id']})"
    return incident(p, raw["id"], title, status=status.lower(), active=active,
                    kind="advisory" if severity == "info" else "incident", severity=severity,
                    started_at=start or stamp(raw.get("createdAt")), start_basis="source_start" if start else "reported" if date(raw.get("createdAt")) else "not_provided",
                    ended_at=end, updated_at=max(filter(None, [stamp(raw.get("updatedAt"))] + [stamp(v.get("updatedAt") or v.get("createdAt")) for v in updates]), default=None),
                    services=services(raw), latest_update=latest.get("message") or latest.get("content") or "No narrative update supplied.",
                    url=p["url"].rstrip("/") + "/incidents/" + str(raw["id"]))


def parse_maintenance(p, raw):
    message = raw.get("message")
    if not isinstance(message, dict) or message.get("eventStatus") not in {"confirmed", "ongoing", "completed", "canceled", "cancelled"}:
        raise SchemaError("Invalid Salesforce maintenance lifecycle")
    status = {"confirmed":"scheduled", "ongoing":"in_progress", "completed":"completed", "canceled":"no_longer_reported", "cancelled":"no_longer_reported"}[message["eventStatus"]]
    if not date(raw.get("plannedStartTime")):
        raise SchemaError("Missing Salesforce maintenance schedule")
    # A planned end is not evidence of completion. Even overdue maintenance
    # remains source-reported until its lifecycle changes or it disappears.
    narrative = f"Source status: {message['eventStatus']}. Availability: {clean(message.get('availability')) or 'not supplied'}."
    if stamp(raw.get("plannedEndTime")):
        narrative += f" Planned end: {stamp(raw['plannedEndTime'])}."
    narrative += " Actual start/end times are not supplied by this preview feed."
    return incident(p, "maintenance:" + str(raw["id"]), raw.get("name") or "Scheduled maintenance",
                    kind="maintenance", severity="info", status=status, active=status in {"scheduled", "in_progress"},
                    started_at=stamp(raw["plannedStartTime"]), start_basis="scheduled", services=services(raw),
                    latest_update=narrative, url=p["url"].rstrip("/") + "/maintenances/" + str(raw["id"]))


def collect(p, settings, fetch, now):
    base = p["endpoint"].removesuffix("/incidents/active")
    current = [parse_incident(p, r) for r in rows(fetch(p["endpoint"]))]
    # The current incident and active maintenance requests are both mandatory.
    # Either failure goes through the scanner's last-success/stale fallback.
    maintenance = [parse_maintenance(p, r) for r in rows(fetch(base + "/maintenances/preview?isActive=true"))]
    warnings, history, seen = [], [], set()
    for page in range(settings["max_history_pages"]):
        query = urlencode({"startTime":iso(now - timedelta(days=settings["retention_days"])),
                           "limit":PAGE_SIZE, "offset":page * PAGE_SIZE, "sort":"updatedAt", "order":"DESC"})
        try:
            raw = rows(fetch(base + "/incidents?" + query))
            parsed = [parse_incident(p, r) for r in raw]
            ids = {r["id"] for r in raw}
            if raw and ids <= seen:
                warnings.append("Salesforce history repeated a page; backfill is incomplete.")
                break
            seen |= ids
            history.extend(parsed)
            if len(raw) < PAGE_SIZE:
                break
            if page + 1 == settings["max_history_pages"]:
                warnings.append("Salesforce history reached the configured page limit; backfill may be incomplete.")
        except Exception as exc:
            warnings.append("History unavailable: " + error_text(exc))
            break
    current_ids = {i["id"] for i in current}
    # Historical records alone cannot establish current impact. This also avoids
    # resurrecting old Active entries absent from the authoritative active feed.
    history = [i for i in history if not i["active"] or i["id"] in current_ids]
    items = deduplicate(history + current + maintenance)
    active = [i for i in items if i["active"]]
    health = "no_reported_incidents"
    if any(i["kind"] == "incident" for i in active):
        health = "incident"
    elif any(i["kind"] == "maintenance" for i in active):
        health = "maintenance"
    elif active:
        health = "advisory"
    return items, health, [], warnings
