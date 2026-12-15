"""Cloudflare Radar public annotations; credentials remain in the collector only."""
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime
import json
import math
import os
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, build_opener, HTTPRedirectHandler

try:
    from .scan import SchemaError, UTC, clean, date, iso, safe_url
except ImportError:
    from scan import SchemaError, UTC, clean, date, iso, safe_url

ENDPOINT = "https://api.cloudflare.com/client/v4/radar/annotations/outages"
TOKEN_ENV = "CLOUDFLARE_RADAR_API_TOKEN"
OUTAGE_TYPES = {"NATIONWIDE", "REGIONAL", "NETWORK", "PLATFORM"}


class RadarError(Exception):
    """Contains only fixed public messages, never response bodies or credentials."""
    def __init__(self, message, retry_not_before=None):
        super().__init__(message)
        self.retry_not_before = retry_not_before


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def authenticated_fetch(settings, *, opener=None, sleep=time.sleep):
    token = os.environ.get(TOKEN_ENV, "").strip()
    if not token:
        raise RadarError("Radar token is not configured in the scanner environment")
    open_request = opener or build_opener(NoRedirect()).open

    def fetch(url):
        if not url.startswith(ENDPOINT + "?"):
            raise RadarError("Radar request destination is not allowed")
        for attempt in range(settings["retries"] + 1):
            try:
                req = Request(url, headers={"Authorization":"Bearer " + token, "Accept":"application/json", "User-Agent":"GlobalOutages/1.0"})
                with open_request(req, timeout=settings["timeout_seconds"]) as response:
                    body = response.read(4 * 1024 * 1024 + 1)
                    if len(body) > 4 * 1024 * 1024:
                        raise RadarError("Radar response exceeded the size limit")
                    return body
            except (HTTPError, URLError, TimeoutError, ConnectionError) as exc:
                retryable = not isinstance(exc, HTTPError) or exc.code in {408, 429, 500, 502, 503, 504}
                delay = min(2 ** attempt, 4)
                if isinstance(exc, HTTPError):
                    if exc.code in {401, 403}:
                        raise RadarError("Radar authorization failed; check token validity and Radar Read permission") from None
                    retry_after = exc.headers.get("Retry-After") if exc.headers else None
                    if retry_after:
                        now = datetime.now(UTC)
                        try:
                            delay = float(retry_after)
                        except ValueError:
                            try: delay = (parsedate_to_datetime(retry_after) - now).total_seconds()
                            except (ValueError, TypeError): delay = 900
                        if not math.isfinite(delay) or delay > 7 * 86400: delay = 86400
                        if delay > 4:
                            raise RadarError("Radar rate limit or service backoff; collection will retry after the requested delay", iso(now + timedelta(seconds=delay))) from None
                        delay = max(1, delay)
                if not retryable or attempt == settings["retries"]:
                    message = f"Radar API returned HTTP {exc.code}" if isinstance(exc, HTTPError) else "Radar request timed out or connection failed"
                    raise RadarError(message) from None
                sleep(delay)
        raise RadarError("Radar request failed")
    return fetch


def annotation(row, source, now):
    if not isinstance(row, dict) or not isinstance(row.get("id"), (str, int)) or isinstance(row["id"], bool) or not str(row["id"]).strip():
        raise SchemaError("Radar annotation requires a stable ID")
    if not isinstance(row.get("eventType"), str) or not row["eventType"] or "endDate" not in row:
        raise SchemaError("Radar annotation lifecycle is missing")
    start, end = date(row.get("startDate")), date(row.get("endDate"))
    if start is None or (row["endDate"] is not None and end is None) or start > now + timedelta(minutes=2) or (end and (end < start or end > now + timedelta(minutes=2))):
        raise SchemaError("Invalid Radar annotation times")
    locations, asns = row.get("locations"), row.get("asns")
    if not isinstance(locations, list) or any(not isinstance(c, str) or len(c) != 2 or not c.isascii() or not c.isalpha() for c in locations):
        raise SchemaError("Invalid Radar location list")
    if not isinstance(asns, list) or any(type(a) is not int or not 0 < a <= 4294967295 for a in asns):
        raise SchemaError("Invalid Radar network list")
    outage = {} if row.get("outage") is None else row["outage"]
    if not isinstance(outage, dict): raise SchemaError("Invalid Radar outage metadata")
    kind = row["eventType"]
    cause, scope = clean(outage.get("outageCause"), 100), clean(outage.get("outageType"), 100)
    signal = "radar_ended" if end else "radar_outage" if kind == "OUTAGE" else "radar_annotation"
    if cause == "MAINTENANCE": signal = "radar_maintenance"
    names = row.get("asnsDetails") or []
    if not isinstance(names, list): raise SchemaError("Invalid Radar network metadata")
    networks = [clean(a.get("name"), 150) for a in names if isinstance(a, dict) and str(a.get("asn")) in {str(n) for n in asns} and a.get("name")]
    origins, origin_details = row.get("origins") or [], row.get("originsDetails") or []
    if not isinstance(origins, list) or any(not isinstance(o, str) for o in origins) or not isinstance(origin_details, list):
        raise SchemaError("Invalid Radar platform metadata")
    services = [clean(o.get("name") or o.get("origin"), 150) for o in origin_details if isinstance(o, dict) and o.get("origin") in origins]
    services = sorted(set(services or [clean(o, 150) for o in origins]))
    title = clean(row.get("scope"),250) or " / ".join(services or networks) or ", ".join(sorted(set(locations))) or clean(row.get("description"),180) or "Scope not specified"
    return {"id":"radar:" + str(row["id"]), "source_id":str(row["id"]), "event_type":kind,
            "signal":signal, "confidence":"radar_reported", "severity":"unknown",
            "name":title[:250], "services":services,
            "description":clean(row.get("description"), 1500), "locations":sorted(set(c.upper() for c in locations)),
            "asns":sorted(set(asns)), "networks":networks, "outage_type":scope or "UNKNOWN", "cause":cause or "UNKNOWN",
            "started_at":iso(start), "ended_at":iso(end) if end else None, "observed_at":iso(now),
            "url":safe_url(row.get("linkedUrl"), source["url"]), "stale":False}


def collect(source, fetch, now):
    events, warnings = {}, []
    for page in range(source["max_pages"]):
        query = urlencode({"dateStart":iso(now - timedelta(days=source["window_days"])), "dateEnd":iso(now),
                           "limit":source["page_size"], "offset":page * source["page_size"], "format":"json"})
        obj = json.loads(fetch(source["endpoint"] + "?" + query))
        if not isinstance(obj, dict) or obj.get("success") is not True or obj.get("errors") or not isinstance(obj.get("result"), dict) or not isinstance(obj["result"].get("annotations"), list):
            raise SchemaError("Radar returned an error or unexpected envelope")
        rows = obj["result"]["annotations"]
        if len(rows) > source["page_size"]: raise SchemaError("Radar exceeded the requested page size")
        current = [annotation(row, source, now) for row in rows]
        if current and all(events.get(row["id"]) == row for row in current):
            warnings.append("Radar repeated a page; the event window may be incomplete.")
            break
        for row in current:
            if row["id"] in events and events[row["id"]] != row:
                raise SchemaError("Radar returned conflicting records for the same event")
            # A range query can overlap an older ongoing event; retain those,
            # but never retain a closed event older than the configured window.
            if not row["ended_at"] or date(row["ended_at"]) >= now - timedelta(days=source["window_days"]):
                events[row["id"]] = row
        if len(rows) < source["page_size"]: break
        if page == source["max_pages"] - 1:
            warnings.append("Radar event window reached the configured result limit; coverage may be incomplete.")
    return sorted(events.values(), key=lambda r:r["started_at"], reverse=True), warnings, {"window_days":source["window_days"], "result_limit":source["page_size"] * source["max_pages"], "complete_window":not warnings}
