"""Bounded NVD CVE collection; credentials never enter published data or errors."""
import copy
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime
import hashlib
import json
import math
import os
import re
import time
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, build_opener, HTTPRedirectHandler

try:
    from .scan import UTC, clean, date, iso, safe_url, stamp
except ImportError:
    from scan import UTC, clean, date, iso, safe_url, stamp

ENDPOINT = "https://services.nvd.nist.gov/rest/json/cves/2.0"
CVE = re.compile(r"CVE-\d{4}-\d{4,19}\Z")
NOTICE = "This product uses data from the NVD API but is not endorsed or certified by the NVD."
QUERIES = (("cvssV3Severity", "CRITICAL"), ("cvssV4Severity", "CRITICAL"), ("hasKev", ""))


class NvdError(Exception):
    def __init__(self, message, retry_at=None):
        super().__init__(message)
        self.retry_at = retry_at


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def validate_config(config):
    if not isinstance(config, dict) or not isinstance(config.get("enabled"), bool):
        raise ValueError("Invalid NVD configuration")
    for key, low, high in (("refresh_minutes",120,1440), ("stale_after_minutes",180,2880), ("page_size",1,500), ("max_pages",1,4)):
        if type(config.get(key)) is not int or not low <= config[key] <= high:
            raise ValueError("Invalid NVD collection bound: " + key)
    if config.get("window_days") != 30 or config["stale_after_minutes"] <= config["refresh_minutes"]:
        raise ValueError("Invalid NVD retention or freshness policy")


def authenticated_fetch(settings, *, token=None, opener=None, sleep=time.sleep, monotonic=time.monotonic):
    key = (os.environ.get("NVD_API_KEY", "") if token is None else token).strip()
    if not key:
        raise NvdError("NVD API key is not configured in the scanner environment")
    open_request = opener or build_opener(NoRedirect()).open
    last_request = None

    def fetch(url):
        nonlocal last_request
        if not url.startswith(ENDPOINT + "?"):
            raise NvdError("NVD request destination is not allowed")
        for attempt in range(settings["retries"] + 1):
            if last_request is not None:
                sleep(max(0, 6.1 - (monotonic() - last_request)))
            last_request = monotonic()
            try:
                req = Request(url, headers={"apiKey":key, "Accept":"application/json", "User-Agent":"GlobalOutages/1.0"})
                with open_request(req, timeout=settings["timeout_seconds"]) as response:
                    body = response.read(8 * 1024 * 1024 + 1)
                if len(body) > 8 * 1024 * 1024:
                    raise NvdError("NVD response exceeded the size limit")
                return body
            except HTTPError as exc:
                if exc.code in {401, 403}:
                    raise NvdError("NVD authorization failed; verify the API key is activated and valid") from None
                if exc.code == 429:
                    # Defer to a later scan rather than tying up the scanner.
                    retry = exc.headers.get("Retry-After", "") if exc.headers else ""
                    try:
                        retry_at = datetime.now(UTC) + timedelta(seconds=min(max(int(retry), 900), 86400))
                    except ValueError:
                        try: retry_at = parsedate_to_datetime(retry).astimezone(UTC)
                        except (ValueError, TypeError, OverflowError): retry_at = None
                    raise NvdError("NVD rate limit reached; collection will retry later", retry_at) from None
                if exc.code not in {408, 500, 502, 503, 504} or attempt == settings["retries"]:
                    raise NvdError(f"NVD request failed (HTTP {exc.code})") from None
            except NvdError:
                raise
            except Exception:
                if attempt == settings["retries"]:
                    raise NvdError("NVD connection failed or timed out") from None
        raise NvdError("NVD request failed")
    return fetch


def objects(value):
    if not isinstance(value, list) or any(not isinstance(v, dict) for v in value):
        raise NvdError("NVD returned an invalid record array")
    return value


def normalize(raw):
    if not isinstance(raw, dict) or not CVE.fullmatch(str(raw.get("id", ""))) or not date(raw.get("published")) or not date(raw.get("lastModified")) or not isinstance(raw.get("vulnStatus"), str):
        raise NvdError("NVD returned an invalid CVE identity or lifecycle")
    metrics = raw.get("metrics", {})
    if not isinstance(metrics, dict): raise NvdError("NVD returned invalid CVSS metrics")
    assessments = []
    for name, version in (("cvssMetricV40","4.0"),("cvssMetricV31","3.1"),("cvssMetricV30","3.0"),("cvssMetricV2","2.0")):
        for metric in objects(metrics.get(name, [])):
            data = metric.get("cvssData", {})
            if not isinstance(data, dict): raise NvdError("NVD returned invalid CVSS data")
            score = data.get("baseScore")
            if type(score) not in {int, float} or not math.isfinite(score) or not 0 <= score <= 10:
                raise NvdError("NVD returned an invalid CVSS score")
            severity = str(data.get("baseSeverity") or metric.get("baseSeverity") or "unknown").lower()
            if severity not in {"critical","high","medium","low","none","unknown"}: severity = "unknown"
            assessments.append({"version":version,"score":score,"severity":severity,"source":clean(metric.get("source"),200),
                                "type":clean(metric.get("type"),30),"vector":clean(data.get("vectorString"),300)})
    # Display the newest version, Primary before Secondary, with source explicit.
    assessments.sort(key=lambda a: (-float(a["version"]), a["type"] != "Primary", a["source"] != "nvd@nist.gov", a["source"]))
    selected = assessments[0] if assessments else None
    products, criteria = set(), set()
    for group in objects(raw.get("affected", [])):
        for affected in objects(group.get("affectedData", [])):
            vendor, product = clean(affected.get("vendor"),100), clean(affected.get("product"),200)
            if product.lower() not in {"", "n/a", "unknown", "unspecified"}:
                products.add((vendor + " · " if vendor.lower() not in {"", "n/a", "unknown"} else "") + product)

    def walk(nodes):
        for node in objects(nodes):
            for match in objects(node.get("cpeMatch", [])):
                value = match.get("criteria")
                if match.get("vulnerable") is True and isinstance(value, str) and value.startswith("cpe:2.3:"):
                    # Display exact applicability expressions; don't claim an asset match.
                    bounds = [f"{key}={clean(match[key],100)}" for key in ("versionStartIncluding","versionStartExcluding","versionEndIncluding","versionEndExcluding") if match.get(key)]
                    criteria.add(clean(value,500) + (" · " + ", ".join(bounds) if bounds else ""))
            if "nodes" in node: walk(node["nodes"])
    walk(raw.get("configurations", []))
    descriptions = objects(raw.get("descriptions", []))
    description = next((v.get("value") for v in descriptions if v.get("lang") == "en"), "No English description supplied.")
    references = []
    for ref in objects(raw.get("references", [])):
        url = safe_url(ref.get("url"))
        if url and url not in references: references.append(url)
    kev_date = raw.get("cisaExploitAdd")
    if kev_date is not None and not date(kev_date): raise NvdError("NVD returned an invalid KEV date")
    return {"id":raw["id"],"url":"https://nvd.nist.gov/vuln/detail/"+raw["id"],"description":clean(description),
            "published_at":stamp(raw["published"]),"modified_at":stamp(raw["lastModified"]),"analysis_status":clean(raw["vulnStatus"],80),
            "severity":selected["severity"] if selected else "unknown", "cvss":selected,"assessments":assessments,
            "critical_reported":any(a["severity"] == "critical" for a in assessments),
            "known_exploited":bool(kev_date),"kev_added_at":stamp(kev_date),
            "required_action":clean(raw.get("cisaRequiredAction")),"kev_due_date":clean(raw.get("cisaActionDue"),30),
            "products":sorted(products),"applicability":sorted(criteria),"references":references[:15]}


def collect(config, settings, previous, now, fetch=None):
    validate_config(config)
    signature = hashlib.sha256(json.dumps(config, sort_keys=True).encode()).hexdigest()[:16]
    cutoff = now - timedelta(days=config["window_days"])
    if previous and previous.get("config_signature") == signature and date(previous.get("next_check_at")) and now < date(previous["next_check_at"]):
        state = copy.deepcopy(previous)
        state["records"] = [r for r in state["records"] if date(r["modified_at"]) >= cutoff]
        return state
    state = {"id":"nvd","name":"NIST NVD","adapter":"nvd","url":"https://nvd.nist.gov/","endpoint":ENDPOINT,
             "scope":"Critical CVSS v3/v4 matches and KEV entries modified within 30 days, as returned by NVD filters. Global coverage; no inventory or tenant matching. Missing enrichment can limit discovery.",
             "attribution":NOTICE,"availability":"unavailable","last_attempt_at":iso(now),"last_success_at":None,
             "next_check_at":iso(now+timedelta(minutes=15)),"stale_after_minutes":config["stale_after_minutes"],
             "refresh_minutes":config["refresh_minutes"],"config_signature":signature,"error":None,"warnings":[],"records":[],"query_counts":{}}
    try:
        fetch = fetch or authenticated_fetch(settings)
        merged = {}
        for key, value in QUERIES:
            offset, seen, expected_total = 0, set(), None
            for page in range(config["max_pages"]):
                params = {key:value,"lastModStartDate":iso(cutoff),"lastModEndDate":iso(now),"resultsPerPage":config["page_size"],"startIndex":offset}
                obj = json.loads(fetch(ENDPOINT + "?" + urlencode(params)))
                if not isinstance(obj, dict) or any(type(obj.get(k)) is not int or obj[k] < 0 for k in ("totalResults","startIndex","resultsPerPage")) or obj["startIndex"] != offset:
                    raise NvdError("NVD pagination metadata is invalid")
                total = obj["totalResults"]
                if expected_total is not None and total != expected_total:
                    raise NvdError("NVD results changed during pagination; retaining the previous collection")
                expected_total = total
                rows = objects(obj.get("vulnerabilities"))
                if len(rows) != obj["resultsPerPage"] or offset+len(rows) > total or (not rows and offset < total):
                    raise NvdError("NVD returned an incomplete page")
                for wrapper in rows:
                    row = normalize(wrapper.get("cve"))
                    if row["id"] in seen: raise NvdError("NVD repeated records during pagination")
                    seen.add(row["id"])
                    old = merged.get(row["id"])
                    if old is None or row["modified_at"] >= old["modified_at"]: merged[row["id"]] = row
                offset += len(rows)
                if offset >= total: break
                if page+1 == config["max_pages"]:
                    raise NvdError("NVD page limit reached; collection is incomplete")
            state["query_counts"][key] = total
        state["records"] = sorted((r for r in merged.values() if date(r["modified_at"]) >= cutoff and r["analysis_status"].lower() != "rejected"), key=lambda r:r["modified_at"], reverse=True)
        state.update(availability="available",last_success_at=iso(now),next_check_at=iso(now+timedelta(minutes=config["refresh_minutes"])))
    except Exception as exc:
        if previous and previous.get("last_success_at"):
            for key in ("last_success_at","records","query_counts"):
                state[key] = copy.deepcopy(previous.get(key, [] if key=="records" else {}))
            state["records"] = [r for r in state["records"] if date(r["modified_at"]) >= cutoff]
            state["availability"] = "stale"
        state["error"] = str(exc) if isinstance(exc,NvdError) else "NVD returned invalid or unavailable data"
        if isinstance(exc,NvdError) and exc.retry_at and exc.retry_at > date(state["next_check_at"]): state["next_check_at"] = iso(exc.retry_at)
    return state
