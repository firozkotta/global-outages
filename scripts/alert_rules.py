"""Pure alert transitions. Public evidence only; channel delivery is separate.

The durable outbox is saved before attempting delivery. Recovery requires explicit
source evidence. Failed/missing samples never constitute service recovery.
"""
from __future__ import annotations

import copy
from datetime import timedelta
import hashlib
import json
import re

try:
    from .scan import clean, date, iso, safe_url
except ImportError:
    from scan import clean, date, iso, safe_url


def initial_state():
    return {"schema_version": 1, "last_snapshot_at": None, "last_evaluated_at": None,
            "entities": {}, "source_failures": {}, "outbox": [], "deliveries": [],
            "channel_state": {}, "inflight": None, "last_delivery_at": None, "last_error": None}


def validate_state(state):
    if not isinstance(state, dict) or state.get("schema_version") != 1:
        raise ValueError("Invalid notification ledger; refusing to discard deduplication state")
    for key, expected in (("entities", dict), ("source_failures", dict), ("outbox", list), ("deliveries", list), ("channel_state", dict)):
        if not isinstance(state.get(key), expected):
            raise ValueError("Invalid notification ledger")
    if len({e["id"] for e in state["outbox"]}) != len(state["outbox"]):
        raise ValueError("Duplicate outbox event IDs")
    if not isinstance(state.get("security_baselines",{}),dict) or any(not date(value) for value in state.get("security_baselines",{}).values()):
        raise ValueError("Invalid security notification baseline")
    return state


def validate_config(config):
    if not isinstance(config.get("nvd_kev_alerts", False), bool):
        raise ValueError("Invalid NVD alert policy")
    if not isinstance(config.get("enabled"), bool) or config.get("channel") not in {"unconfigured", "github"}:
        raise ValueError("Invalid notification channel")
    if config["enabled"] and config["channel"] == "unconfigured":
        raise ValueError("A destination is required before notifications can be enabled")
    if not config.get("incident_severities") or not set(config["incident_severities"]) <= {"critical", "major", "minor", "unknown"}:
        raise ValueError("Invalid notification severity selection")
    if not isinstance(config.get("provider_ids"), list):
        raise ValueError("Invalid provider routing")
    if not isinstance(config.get("radar_outage_alerts", False), bool) or not isinstance(config.get("radar_outage_types", []), list) or not set(config.get("radar_outage_types", [])) <= {"NATIONWIDE", "REGIONAL", "NETWORK", "PLATFORM"}:
        raise ValueError("Invalid Radar alert routing")
    for key, low, high in (("source_failure_scans", 1, 10), ("source_failure_minutes", 15, 1440),
                          ("snapshot_overdue_minutes", 20, 1440), ("reminder_hours", 1, 72),
                          ("max_reminders", 0, 10), ("max_events_per_delivery", 1, 20),
                          ("max_deliveries_per_run", 1, 5), ("request_timeout_seconds", 1, 30),
                          ("request_attempts", 1, 3)):
        value = config.get(key)
        if type(value) is not int or not low <= value <= high:
            raise ValueError(f"Invalid notification bound: {key}")
    if config.get("retention_days") != 30:
        raise ValueError("Notification history retention must be 30 days")
    if any(not safe_url(config.get(key)) for key in ("snapshot_url", "dashboard_url")):
        raise ValueError("Notification links must use HTTPS")


def validate_snapshot(snapshot, now):
    if not isinstance(snapshot, dict) or snapshot.get("schema_version") != 1 or not date(snapshot.get("generated_at")):
        raise ValueError("Invalid published snapshot")
    if date(snapshot["generated_at"]) > now + timedelta(minutes=2):
        raise ValueError("Published snapshot is from the future")
    if not isinstance(snapshot.get("providers"), list) or not snapshot["providers"] or not isinstance(snapshot.get("incidents"), list):
        raise ValueError("Invalid published source or incident list")
    providers = snapshot["providers"]
    security = snapshot.get("security_sources", [])
    if not isinstance(security, list): raise ValueError("Invalid security source list")
    for source in security:
        if not isinstance(source, dict) or source.get("id") != "nvd" or not isinstance(source.get("name"),str) or source.get("availability") not in {"available","stale","unavailable"} or type(source.get("stale_after_minutes")) is not int or not 180 <= source["stale_after_minutes"] <= 2880 or not isinstance(source.get("records"),list):
            raise ValueError("Invalid NVD source")
        for row in source["records"]:
            if not isinstance(row,dict) or not re.fullmatch(r"CVE-\d{4}-\d{4,19}",str(row.get("id",""))) or not isinstance(row.get("known_exploited"),bool) or not date(row.get("published_at")) or not date(row.get("modified_at")) or (row["known_exploited"] and not date(row.get("kev_added_at"))) or (row.get("cvss") is not None and not isinstance(row["cvss"],dict)):
                raise ValueError("Invalid NVD vulnerability")
    connectivity = snapshot.get("connectivity_sources", [])
    if not isinstance(connectivity, list):
        raise ValueError("Invalid connectivity source list")
    for source in providers + connectivity:
        if not isinstance(source, dict) or not isinstance(source.get("id"), str) or not isinstance(source.get("name"), str) or source.get("availability") not in {"available", "stale", "unavailable"}:
            raise ValueError("Invalid source identity or availability")
        if source.get("adapter") == "radar":
            if not isinstance(source.get("observations"), list): raise ValueError("Invalid Radar observations")
            for row in source["observations"]:
                if not isinstance(row, dict) or not isinstance(row.get("id"), str) or not row["id"].startswith("radar:") or row.get("confidence") != "radar_reported" or row.get("severity") != "unknown" or row.get("signal") not in {"radar_outage", "radar_ended", "radar_maintenance", "radar_annotation"} or not isinstance(row.get("locations"), list) or not isinstance(row.get("asns"), list) or not date(row.get("started_at")) or (row.get("ended_at") is not None and not date(row["ended_at"])):
                    raise ValueError("Invalid Radar annotation")
    ids = {p["id"] for p in providers}
    if len(ids) != len(providers) or any(p.get("availability") not in {"available", "stale", "unavailable"} or not isinstance(p.get("components"), list) for p in providers):
        raise ValueError("Invalid published provider state")
    if any(not isinstance(c, dict) or not isinstance(c.get("name"), str) or c.get("status") not in {"operational", "degraded_performance", "partial_outage", "major_outage", "under_maintenance"} for p in providers for c in p["components"]):
        raise ValueError("Invalid published component state")
    if any(not isinstance(i, dict) or i.get("provider_id") not in ids or not i.get("id") or not isinstance(i.get("active"), bool) or not isinstance(i.get("status"), str) or i.get("severity") not in {"critical", "major", "minor", "unknown", "info"} for i in snapshot["incidents"]):
        raise ValueError("Invalid published incident state")
    return snapshot


def enqueue(state, key, event_type, payload, now, entity):
    entity["sequence"] = entity.get("sequence", 0) + 1
    identity = f"{key}:{entity.get('cycle', 0)}:{entity['sequence']}:{event_type}:{iso(now)}"
    event = {"id": hashlib.sha256(identity.encode()).hexdigest()[:32], "entity_key": key,
             "type": event_type, "created_at": iso(now), **copy.deepcopy(payload)}
    state["outbox"].append(event)
    entity["last_event_at"] = iso(now)
    return event


def transition(state, key, active, payload, now, config, *, signature=None, close_type="recovery", remind=True):
    entity = state["entities"].setdefault(key, {"active": False, "cycle": 0, "sequence": 0, "reminders": 0})
    entity["last_observed_at"] = iso(now)
    if active and not entity["active"]:
        entity.update(active=True, cycle=entity["cycle"]+1, reminders=0, signature=signature)
        enqueue(state, key, "open", payload, now, entity)
    elif not active and entity["active"]:
        enqueue(state, key, close_type, payload, now, entity)
        entity.update(active=False, signature=signature)
    elif active and signature is not None and signature != entity.get("signature"):
        enqueue(state, key, "update", payload, now, entity)
        entity["signature"] = signature
    elif active and remind and entity["reminders"] < config["max_reminders"] and date(entity.get("last_event_at")) and now-date(entity["last_event_at"]) >= timedelta(hours=config["reminder_hours"]):
        enqueue(state, key, "reminder", payload, now, entity)
        entity["reminders"] += 1


def fresh(source, now, max_age=45):
    at = date(source.get("last_success_at"))
    return source.get("availability") == "available" and at is not None and -timedelta(minutes=2) <= now-at <= timedelta(minutes=max_age)


def incident_payload(item):
    return {"category": "incident", "title": clean(item.get("title"), 300),
            "provider": clean(item.get("provider"), 120), "severity": item.get("severity", "unknown"),
            "status": clean(item.get("status"), 80), "source_url": safe_url(item.get("url")),
            "source_updated_at": item.get("updated_at"), "started_at": item.get("started_at"),
            "detail": clean(item.get("latest_update"), 900)}


def evaluate(snapshot, previous, config, now, *, snapshot_error=None, workflow_failure=None):
    """Return new state without network or filesystem mutations."""
    validate_config(config)
    state = copy.deepcopy(validate_state(previous))
    state["last_evaluated_at"] = iso(now)
    if snapshot is not None:
        validate_snapshot(snapshot, now)
        if date(state.get("last_snapshot_at")) and date(snapshot["generated_at"]) < date(state["last_snapshot_at"]):
            snapshot, snapshot_error = None, "Published server returned an older snapshot"
    public = {"category":"monitor", "provider":"Dashboard monitor", "severity":"major",
              "source_url":config["dashboard_url"], "status":"unknown"}
    transition(state, "monitor:publication", snapshot is None,
               {**public, "title":"Published snapshot unavailable" if snapshot is None else "Published snapshot access restored",
                "detail":snapshot_error or "A valid public snapshot is readable again; provider health is evaluated separately."}, now, config)
    scan_at = date(snapshot["generated_at"]) if snapshot else date(state.get("last_snapshot_at"))
    overdue = scan_at is None or now-scan_at > timedelta(minutes=config["snapshot_overdue_minutes"])
    transition(state, "monitor:scan", overdue,
               {**public, "title":"Provider scans are overdue" if overdue else "Provider scans resumed",
                "detail":f"Last published scan: {iso(scan_at) if scan_at else 'unknown'}. Expected cadence is 15 minutes; alert threshold is {config['snapshot_overdue_minutes']} minutes. Service health is not established by a missed scan."}, now, config)
    if workflow_failure:
        transition(state, "monitor:workflow", True,
                   {**public, "title":"Scan or deployment workflow failed", "detail":workflow_failure}, now, config)
    elif snapshot and not overdue and state["entities"].get("monitor:workflow", {}).get("active") and date(snapshot["generated_at"]) > date(state["entities"]["monitor:workflow"]["last_observed_at"]):
        transition(state, "monitor:workflow", False, {**public, "title":"A new scan was published after the workflow failure", "detail":"A newer valid snapshot is publicly accessible."}, now, config)
    if snapshot:
        new_scan = snapshot["generated_at"] != state.get("last_snapshot_at")
        sources = snapshot["providers"] + snapshot.get("connectivity_sources", []) + snapshot.get("security_sources", [])
        for source in sources:
            key = "source:" + source["id"]
            failure = state["source_failures"].setdefault(key, {"count":0, "since":None})
            good = fresh(source, now, source.get("stale_after_minutes",45) if source.get("id")=="nvd" else 45)
            if good:
                failure.update(count=0, since=None)
                transition(state, key, False, {"category":"source", "provider":source["name"], "severity":"info", "status":"available", "title":"Source collection restored", "source_url":safe_url(source.get("url")), "detail":"Collection succeeded. This is not a statement that the provider's services recovered."}, now, config)
            elif new_scan:
                failure["count"] += 1
                failure["since"] = failure["since"] or iso(now)
            # A stale global snapshot produces one monitor alert, not a flood of per-source alerts.
            elapsed = now-date(failure["since"]) if failure["since"] else timedelta(0)
            if not overdue and not good and (failure["count"] >= config["source_failure_scans"] or elapsed >= timedelta(minutes=config["source_failure_minutes"])):
                transition(state, key, True, {"category":"source", "provider":source["name"], "severity":"major", "status":source["availability"], "title":"Source data unavailable or stale", "source_url":safe_url(source.get("url")), "detail":f"{failure['count']} distinct failed scans. Last success: {source.get('last_success_at') or 'none'}. {clean(source.get('error'), 240)} Service health is unknown."}, now, config)
        if not overdue:
            if config.get("nvd_kev_alerts", False):
                evaluate_nvd(snapshot.get("security_sources", []), state, config, now)
            if config.get("radar_outage_alerts", False):
                for source in snapshot.get("connectivity_sources", []):
                    if source.get("adapter") != "radar" or not fresh(source, now): continue
                    for row in source["observations"]:
                        if row.get("stale"): continue
                        key = "intelligence:" + row["id"]
                        tracked = state["entities"].get(key, {}).get("active", False)
                        place = ", ".join(row["locations"] + [f"AS{a}" for a in row["asns"]]) or "Location not specified"
                        payload = {"category":"radar", "provider":"Cloudflare Radar", "severity":"unknown",
                                   "title":clean(row.get("name"),250), "status":row["signal"], "source_url":source["url"],
                                   "started_at":row["started_at"], "detail":f"Radar-reported evidence; not a provider-confirmed incident. Scope: {row.get('outage_type', 'UNKNOWN')}; locations/networks: {place}; reported cause: {row.get('cause', 'UNKNOWN')}. {clean(row.get('description'),700)} Attribution: Cloudflare Radar, CC BY-NC 4.0 (https://creativecommons.org/licenses/by-nc/4.0/)."}
                        is_outage = row.get("event_type") == "OUTAGE" and row.get("cause") != "MAINTENANCE"
                        if is_outage and row["signal"] == "radar_outage" and row["ended_at"] is None and (tracked or row.get("outage_type") in config.get("radar_outage_types", [])):
                            payload["detail"] += " No end has been supplied by Radar; this is not an independent liveness check."
                            transition(state,key,True,payload,now,config,signature=row.get("outage_type", "UNKNOWN")+":"+row.get("cause", "UNKNOWN"))
                        elif tracked and is_outage and row["signal"] == "radar_ended" and row["ended_at"]:
                            payload["detail"] += " Radar supplied end time: " + row["ended_at"]
                            transition(state,key,False,payload,now,config)
                        elif tracked and not is_outage:
                            payload["detail"] += " Radar reclassified this record; service recovery is unconfirmed."
                            transition(state,key,False,payload,now,config,close_type="withdrawn")
            providers = {p["id"]:p for p in snapshot["providers"]}
            relevant = set()
            for item in snapshot["incidents"]:
                if config["provider_ids"] and item["provider_id"] not in config["provider_ids"]:
                    continue
                if not fresh(providers[item["provider_id"]], now) or item.get("stale") or item.get("kind") != "incident" or item.get("confidence") != "confirmed":
                    continue
                key = "incident:" + item["id"]
                tracked = state["entities"].get(key, {}).get("active", False)
                eligible = item.get("severity") in config["incident_severities"]
                payload = incident_payload(item)
                if item["active"] and item["status"] != "unknown" and (eligible or tracked):
                    relevant.add(item["provider_id"])
                    transition(state, key, True, payload, now, config, signature=(item["severity"]+":"+item["status"]), remind=eligible)
                elif tracked and item["status"] in {"resolved", "postmortem"} and not item["active"]:
                    transition(state, key, False, payload, now, config)
                elif tracked and item["status"] == "no_longer_reported":
                    payload["detail"] = "The source no longer lists this incident. Recovery has NOT been confirmed. " + payload["detail"]
                    transition(state, key, False, payload, now, config, close_type="withdrawn")
            for provider in providers.values():
                if (config["provider_ids"] and provider["id"] not in config["provider_ids"]) or not fresh(provider, now):
                    continue
                for component in provider["components"]:
                    key = "component:" + provider["id"] + ":" + component["name"]
                    tracked = state["entities"].get(key, {}).get("active", False)
                    active = component["status"] == "major_outage"
                    payload = {"category":"component", "provider":provider["name"], "title":clean(component["name"], 200), "severity":"major", "status":component["status"], "source_url":safe_url(provider["url"]), "detail":"Provider component status. This observation is not a separately published incident."}
                    if active and (provider["id"] not in relevant or tracked):
                        transition(state, key, True, payload, now, config)
                    elif tracked and component["status"] == "operational":
                        transition(state, key, False, payload, now, config)
        state["last_snapshot_at"] = snapshot["generated_at"]
    cutoff = now-timedelta(days=config["retention_days"])
    pending = {e["entity_key"] for e in state["outbox"]}
    state["entities"] = {key:value for key,value in state["entities"].items() if value["active"] or key in pending or (date(value.get("last_observed_at")) or now) >= cutoff}
    state["deliveries"] = [d for d in state["deliveries"] if date(d.get("accepted_at")) and date(d["accepted_at"]) >= cutoff]
    return state


def evaluate_nvd(sources, state, config, now):
    """Baseline first import; never alert on old KEV entries merely reanalyzed."""
    baselines = state.setdefault("security_baselines", {})
    for source in sources:
        if not fresh(source, now, source["stale_after_minutes"]): continue
        initial = source["id"] not in baselines
        baseline = baselines.setdefault(source["id"], source["last_success_at"])
        if not date(baseline): raise ValueError("Invalid security notification baseline")
        for row in source["records"]:
            if not row["known_exploited"]: continue
            key = "security:nvd:" + row["id"]
            if key in state["entities"]:
                state["entities"][key]["last_observed_at"] = iso(now)
                continue
            # Date-only KEV additions on the baseline date may arrive later.
            # Existing rows are seeded now; older additions never cause new alerts.
            oldest_new = max(date(baseline).date(), (now-timedelta(days=config["retention_days"])).date())
            if initial or date(row["kev_added_at"]).date() < oldest_new:
                state["entities"][key] = {"active":False,"cycle":0,"sequence":0,"last_observed_at":iso(now)}
                continue
            if date(row["kev_added_at"]).date() > now.date(): continue
            score = row.get("cvss")
            assessment = f"CVSS {score.get('version')}: {score.get('score')} ({score.get('severity')}); source {score.get('source')}." if score else "CVSS not supplied."
            payload = {"category":"security","provider":"NIST NVD","severity":"info","status":"known_exploited",
                       "title":row["id"],"source_url":row["url"],"published_at":row["published_at"],
                       "detail":f"Newly observed KEV addition via NVD; added {row['kev_added_at']}. {assessment} {clean(row.get('description'),450)} Guidance: {clean(row.get('required_action'),250)} Known exploitation does not establish exposure or compromise in your environment. This is a security advisory, not an outage."}
            entity = {"active":False,"cycle":1,"sequence":0,"last_observed_at":iso(now)}
            state["entities"][key] = entity
            enqueue(state,key,"open",payload,now,entity)


def enqueue_test(state, test_id, now, dashboard_url):
    key = "test:" + str(test_id)
    if key not in state["entities"]:
        entity = {"active":False, "cycle":1, "sequence":0, "last_observed_at":iso(now)}
        state["entities"][key] = entity
        enqueue(state, key, "test", {"category":"test", "provider":"Notification delivery test", "severity":"info", "title":"TEST — not an outage", "status":"test", "source_url":dashboard_url, "detail":"This explicitly labeled test verifies the alert delivery pipeline. No incident data was created or changed."}, now, entity)


def batch_id(events):
    return hashlib.sha256(json.dumps([e["id"] for e in events], separators=(",", ":")).encode()).hexdigest()[:32]
