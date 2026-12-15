"""Independent evidence, kept outside provider incidents and operational counts.

Only existing public measurements are read. No probes or measurements are created.
RIPE Atlas raw source addresses are deliberately omitted from published snapshots.
"""
from __future__ import annotations

import copy
from datetime import datetime, timedelta
import hashlib
import json
import math
from urllib.parse import urlencode, quote

try:
    from . import radar
    from .scan import SchemaError, UTC, clean, date, error_text, iso, json_object, request, require_list, safe_url
except ImportError:
    import radar
    from scan import SchemaError, UTC, clean, date, error_text, iso, json_object, request, require_list, safe_url


def number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def epoch(value):
    if not number(value) or value <= 0:
        raise SchemaError("Invalid measurement timestamp")
    try:
        return datetime.fromtimestamp(value, UTC)
    except (ValueError, OverflowError, OSError) as exc:
        raise SchemaError("Invalid measurement timestamp") from exc


def atlas_rows(body, measurement, probe_ids):
    obj = json.loads(body)
    # The live API returns a list; newer docs also describe per-probe dictionaries.
    if isinstance(obj, dict):
        if any(not str(key).isdigit() or int(key) not in probe_ids or not isinstance(rows, list) for key, rows in obj.items()):
            raise SchemaError("Invalid Atlas result envelope")
        obj = [row for rows in obj.values() for row in rows]
    if not isinstance(obj, list):
        raise SchemaError("Expected Atlas measurement results")
    groups = {probe: {} for probe in probe_ids}
    for row in obj:
        if not isinstance(row, dict) or row.get("prb_id") not in groups or row.get("msm_id") != measurement["id"] or row.get("type") != "ping" or row.get("af") != 4 or row.get("dst_addr") != measurement["target_ip"]:
            raise SchemaError("Atlas result does not match configured probe, target or measurement")
        epoch(row.get("timestamp"))
        sent, received = row.get("sent"), row.get("rcvd")
        # A structured measurement error is missing evidence, never packet loss.
        if row.get("error") or not number(sent) or sent <= 0 or not number(received) or not 0 <= received <= sent:
            row = {**row, "sent": None, "rcvd": None}
        groups[row["prb_id"]][row["timestamp"]] = row
    return groups


def atlas_target(rows, measurement, source, now):
    samples = sorted(rows.values(), key=lambda row: row["timestamp"], reverse=True)[:source["versions"]]
    cutoff = now - timedelta(minutes=source["evidence_max_age_minutes"])
    fresh = [r for r in samples if cutoff <= epoch(r["timestamp"]) <= now + timedelta(minutes=2) and r["sent"] is not None]
    latest = samples[0] if samples else None
    latest_is_fresh = latest is not None and latest in fresh
    signal = "missing" if latest is None or latest["sent"] is None else "stale"
    if latest_is_fresh:
        if latest["rcvd"] == latest["sent"]:
            signal = "replies_observed"
        elif latest["rcvd"]:
            signal = "partial_replies"
        else:
            # Require distinct time samples over at least one normal four-minute interval.
            repeated = len(fresh) == source["versions"] and all(r["rcvd"] == 0 for r in fresh) and fresh[0]["timestamp"] - fresh[-1]["timestamp"] >= 240
            signal = "repeated_no_reply" if repeated else "no_reply"
    avg = latest.get("avg") if latest_is_fresh else None
    return {
        "measurement_id": measurement["id"], "target": measurement["name"], "signal": signal,
        "observed_at": iso(epoch(latest["timestamp"])) if latest else None,
        "samples": len(fresh), "sent": latest["sent"] if latest_is_fresh else None,
        "received": latest["rcvd"] if latest_is_fresh else None,
        "avg_rtt_ms": round(avg, 2) if number(avg) and avg >= 0 and latest["rcvd"] else None,
        "url": f"https://atlas.ripe.net/measurements/{measurement['id']}/",
    }


def collect_atlas(source, fetch, now):
    ids = source["probe_ids"]
    query = urlencode({"id__in": ",".join(map(str, ids)), "page_size": 100})
    meta = json_object(fetch(source["endpoint"] + "probes/?" + query))
    probes = require_list(meta, "results")
    if meta.get("next") or any(not isinstance(p, dict) or p.get("id") not in ids for p in probes):
        raise SchemaError("Atlas probe filter or metadata pagination changed")
    if len({p["id"] for p in probes}) != len(probes):
        raise SchemaError("Duplicate Atlas probe metadata")
    probes = {p["id"]: p for p in probes if p.get("is_public") is True}
    results = []
    for measurement in source["measurements"]:
        query = urlencode({"probe_ids": ",".join(map(str, ids)), "versions": source["versions"]})
        body = fetch(source["endpoint"] + f"measurements/{measurement['id']}/latest/?" + query)
        results.append(atlas_rows(body, measurement, ids))
    observations = []
    for probe_id in ids:
        probe = probes.get(probe_id, {})
        targets = [atlas_target(group[probe_id], measurement, source, now) for measurement, group in zip(source["measurements"], results)] if probe else []
        states = [target["signal"] for target in targets]
        if not targets or any(s in {"missing", "stale"} for s in states):
            signal = "missing" if not targets or "missing" in states else "stale"
        elif all(s == "repeated_no_reply" for s in states):
            signal = "repeated_no_reply"
        elif all(s == "replies_observed" for s in states):
            signal = "replies_observed"
        else:
            signal = "partial_replies"
        country = probe.get("country_code")
        if country is not None and (not isinstance(country, str) or len(country) != 2 or not country.isalpha()):
            raise SchemaError("Invalid Atlas country metadata")
        asn = probe.get("asn_v4")
        observations.append({
            "id": f"atlas:{probe_id}", "probe_id": probe_id, "country_code": country,
            "asn": asn if isinstance(asn, int) and asn > 0 else None,
            "signal": signal, "confidence": "suspected" if signal == "repeated_no_reply" else "measured",
            "observed_at": min((t["observed_at"] for t in targets if t["observed_at"]), default=None),
            "targets": targets, "url": f"https://atlas.ripe.net/probes/{probe_id}/",
        })
    return observations, [], {"probe_count": len(ids), "targets": [m["name"] for m in source["measurements"]], "evidence_max_age_minutes": source["evidence_max_age_minutes"]}


def ioda_event(row, source, now):
    if not isinstance(row, dict) or not isinstance(row.get("entity"), dict):
        raise SchemaError("Invalid IODA event")
    entity = row["entity"]
    if entity.get("type") != "country" or not isinstance(entity.get("code"), str) or len(entity["code"]) != 2 or not entity["code"].isalpha() or not entity.get("name"):
        raise SchemaError("IODA event does not match country scope")
    if not isinstance(row.get("datasource"), str) or not isinstance(row.get("method"), str) or not number(row.get("score")) or row["score"] < 0:
        raise SchemaError("Invalid IODA detector fields")
    start = epoch(row["from"]) if row.get("from") else None
    end = epoch(row["until"]) if row.get("until") else None
    if (start and end and end < start) or (start and start > now + timedelta(minutes=5)) or (end and end > now + timedelta(minutes=5)):
        raise SchemaError("Invalid IODA event times")
    identity = f"{entity['code']}:{row['datasource']}:{row['method']}:{row.get('from') or 'unknown'}:{row.get('until') if not start else ''}"
    return {
        "id": "ioda:" + hashlib.sha256(identity.encode()).hexdigest()[:20],
        "country_code": entity["code"].upper(), "name": clean(entity["name"], 120),
        "signal": "detected" if not end else "ended", "confidence": "suspected",
        "started_at": iso(start) if start else None, "ended_at": iso(end) if end else None,
        "observed_at": iso(now), "datasource": clean(row["datasource"], 100), "method": clean(row["method"], 100),
        "score": row["score"], "url": source["url"] + "country/" + quote(entity["code"]),
    }


def collect_ioda(source, fetch, now):
    events, warnings = {}, []
    for page in range(1, source["max_pages"] + 1):
        query = urlencode({"from": int((now-timedelta(hours=source["window_hours"])).timestamp()), "until": int(now.timestamp()), "entityType": "country", "format": "ioda", "limit": source["page_size"], "page": page})
        obj = json_object(fetch(source["endpoint"] + "?" + query))
        if obj.get("error") or obj.get("type") != "outages.events":
            raise SchemaError("IODA returned an error or an unexpected envelope")
        rows = require_list(obj, "data")
        current = [ioda_event(row, source, now) for row in rows]
        if current and all(row["id"] in events for row in current):
            warnings.append("IODA repeated a page; event window may be incomplete.")
            break
        events.update((row["id"], row) for row in current)
        if len(rows) < source["page_size"]:
            break
        if page == source["max_pages"]:
            warnings.append("IODA event window reached the configured result limit.")
    return sorted(events.values(), key=lambda e: e.get("started_at") or "", reverse=True), warnings, {"window_hours": source["window_hours"]}


def collect_source(source, settings, previous, now, fetch=None):
    state = {key: source[key] for key in ("id", "name", "adapter", "endpoint", "url", "scope", "docs", "attribution")}
    state.update(checked_at=iso(now), last_success_at=None, availability="unavailable", observations=[], warnings=[], error=None, details={})
    try:
        if source["adapter"] == "radar":
            if previous and date(previous.get("retry_not_before")) and now < date(previous["retry_not_before"]):
                raise radar.RadarError("Radar collection is waiting for the API retry delay", previous["retry_not_before"])
            fetch = fetch or radar.authenticated_fetch(settings)
        else:
            fetch = fetch or (lambda url: request(url, settings))
        collector = {"atlas": collect_atlas, "ioda": collect_ioda, "radar": radar.collect}[source["adapter"]]
        state["observations"], state["warnings"], state["details"] = collector(source, fetch, now)
        if source["adapter"] == "radar" and previous:
            current = {row["id"] for row in state["observations"]}
            retained = [{**copy.deepcopy(row), "stale":True} for row in previous.get("observations", []) if row["id"] not in current and (date(row.get("ended_at") or row.get("observed_at")) or now-timedelta(days=31)) >= now-timedelta(days=30)]
            state["observations"].extend(retained)
            if retained: state["warnings"].append("Some earlier Radar records were not returned in this scan; their last known evidence is stale, not recovered.")
        state.update(availability="available", last_success_at=iso(now))
    except Exception as exc:
        if previous and previous.get("last_success_at"):
            for key in ("last_success_at", "observations", "details", "warnings"):
                state[key] = copy.deepcopy(previous.get(key, [] if key in {"observations", "warnings"} else {}))
            state["availability"] = "stale"
        if source["adapter"] == "radar":
            state["error"] = str(exc) if isinstance(exc, radar.RadarError) else "Radar response could not be validated; no new connectivity assessment is available"
            if isinstance(exc, radar.RadarError) and exc.retry_not_before:
                state["retry_not_before"] = exc.retry_not_before
        else:
            state["error"] = error_text(exc)
    return state


def validate_sources(sources):
    if len(sources) > 5 or len({s["id"] for s in sources}) != len(sources):
        raise ValueError("Connectivity source IDs must be unique; maximum five sources")
    for source in sources:
        if source["adapter"] not in {"atlas", "ioda", "radar"} or any(not safe_url(source[key]) for key in ("endpoint", "url", "docs")):
            raise ValueError("Invalid connectivity source")
        if source["adapter"] == "atlas":
            ids = source["probe_ids"]
            if not 1 <= len(ids) <= 50 or len(set(ids)) != len(ids) or any(not isinstance(i, int) or isinstance(i, bool) or i <= 0 for i in ids):
                raise ValueError("Use 1–50 distinct public Atlas probe IDs")
            if not 2 <= len(source["measurements"]) <= 3 or not 3 <= source["versions"] <= 5 or not 10 <= source["evidence_max_age_minutes"] <= 30:
                raise ValueError("Unsafe Atlas evidence bounds")
            if len({m["id"] for m in source["measurements"]}) != len(source["measurements"]) or len({m["target_ip"] for m in source["measurements"]}) != len(source["measurements"]):
                raise ValueError("Atlas targets must be distinct")
        elif source["adapter"] == "radar":
            if source["endpoint"] != radar.ENDPOINT or source["window_days"] != 30 or not 1 <= source["max_pages"] <= 3 or not 1 <= source["page_size"] <= 100:
                raise ValueError("Unsafe Radar destination or query bounds")
        elif not 1 <= source["window_hours"] <= 24 or not 1 <= source["max_pages"] <= 3 or not 1 <= source["page_size"] <= 100:
            raise ValueError("Unsafe IODA query bounds")


def history_sample(states, now):
    return {"at": iso(now), "sources": [{
        "id": state["id"], "availability": state["availability"],
        "observations": len(state["observations"]),
        "attention": sum(row["signal"] in {"repeated_no_reply", "detected", "radar_outage"} and not row.get("stale") for row in state["observations"]) if state["availability"] == "available" else None,
        "missing": sum(row["signal"] in {"missing", "stale"} or row.get("stale",False) for row in state["observations"]) if state["availability"] == "available" else None,
    } for state in states]}


def retain_history(history, states, now, days=30):
    cutoff = now - timedelta(days=days)
    samples = {sample["at"]: sample for sample in history if date(sample.get("at")) and cutoff <= date(sample["at"]) <= now}
    samples[iso(now)] = history_sample(states, now)
    return sorted(samples.values(), key=lambda sample: sample["at"])
