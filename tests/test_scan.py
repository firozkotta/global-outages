import copy
from datetime import datetime, timedelta, timezone
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock
from urllib.error import HTTPError, URLError

from scripts import scan

NOW = datetime(2026, 12, 14, 17, 0, tzinfo=timezone.utc)
SETTINGS = json.loads((scan.ROOT / "config/providers.json").read_text())
PROVIDER = next(p for p in SETTINGS["providers"] if p["id"] == "github")


def raw_incident(**changes):
    item = {"id":"test-one", "name":"Test service disruption", "status":"investigating", "impact":"major", "created_at":"2026-12-14T12:00:00Z", "updated_at":"2026-12-14T14:00:00Z", "components":[{"name":"API", "status":"partial_outage"}], "incident_updates":[{"body":"A provider update", "created_at":"2026-12-14T14:00:00Z"}]}
    item.update(changes)
    return item


def summary(incidents=None, **changes):
    obj = {"status":{"indicator":"none"}, "components":[{"name":"API", "status":"operational"}], "incidents":incidents or [], "scheduled_maintenances":[]}
    obj.update(changes)
    return obj


def fetcher(current, history=None):
    return lambda url: json.dumps({"incidents":history or []} if "incidents.json" in url else current).encode()


def rss(items):
    return ("<rss><channel><title>Official test feed</title>" + items + "</channel></rss>").encode()


def rss_item(guid="abc", title="Active- Azure DNS", description="Investigating", when="Mon, 14 Dec 2026 12:00:00 GMT", extra="", link="https://example.com/incidents/one"):
    return f"<item><guid>{guid}</guid><title>{title}</title><description>{description}</description><pubDate>{when}</pubDate><link>{link}</link>{extra}</item>"


class SourceFailureTests(unittest.TestCase):
    def test_valid_empty_statuspage_is_operational(self):
        state = scan.collect_provider(PROVIDER, SETTINGS, None, NOW, fetcher(summary()))
        self.assertEqual((state["availability"], state["health"]), ("available", "operational"))

    def test_initial_network_failure_is_never_operational(self):
        state = scan.collect_provider(PROVIDER, SETTINGS, None, NOW, Mock(side_effect=URLError("network")))
        self.assertEqual(state["availability"], "unavailable")
        self.assertEqual(state["health"], "unknown")
        self.assertIsNone(state["last_success_at"])

    def test_failed_request_preserves_success_as_stale(self):
        previous = scan.collect_provider(PROVIDER, SETTINGS, None, NOW, fetcher(summary([raw_incident()])))
        state = scan.collect_provider(PROVIDER, SETTINGS, previous, NOW+timedelta(minutes=15), Mock(side_effect=TimeoutError()))
        self.assertEqual(state["availability"], "stale")
        self.assertEqual(state["last_success_at"], previous["last_success_at"])
        self.assertTrue(state["incidents"][0]["stale"])
        self.assertFalse(previous["incidents"][0]["stale"])

    def test_stale_healthy_provider_excluded_from_operational_count(self):
        old = scan.collect_provider(PROVIDER, SETTINGS, None, NOW, fetcher(summary()))
        failed = scan.collect_provider(PROVIDER, SETTINGS, old, NOW, Mock(side_effect=TimeoutError()))
        out, _ = scan.assemble(SETTINGS, [failed], {}, {}, NOW)
        self.assertEqual(out["summary"]["operational"], 0)
        self.assertEqual(out["summary"]["unavailable"], 1)
        self.assertEqual(out["scan_status"], "failed")

    def test_invalid_schemas_fail_closed(self):
        for payload in ({}, [], {"status":{"indicator":"none"}}, summary(status={"indicator":"new-value"}), summary(components=[{"name":"API"}]), summary(incidents="oops")):
            with self.subTest(payload=payload):
                state = scan.collect_provider(PROVIDER, SETTINGS, None, NOW, fetcher(payload))
                self.assertEqual(state["availability"], "unavailable")

    def test_html_instead_of_json_is_unavailable(self):
        state = scan.collect_provider(PROVIDER, SETTINGS, None, NOW, lambda url: b"<html>Captcha</html>")
        self.assertEqual(state["availability"], "unavailable")

    def test_history_failure_does_not_erase_valid_current_incidents(self):
        def fetch(url):
            if "incidents.json" in url: raise TimeoutError()
            return json.dumps(summary([raw_incident()])).encode()
        state = scan.collect_provider(PROVIDER, SETTINGS, None, NOW, fetch)
        self.assertEqual(state["availability"], "available")
        self.assertEqual(len(state["incidents"]), 1)
        self.assertTrue(state["warnings"])

    def test_summary_without_incidents_requires_history(self):
        obj = summary(); del obj["incidents"]
        def fetch(url):
            if "incidents.json" in url: raise TimeoutError()
            return json.dumps(obj).encode()
        state = scan.collect_provider(PROVIDER, SETTINGS, None, NOW, fetch)
        self.assertEqual(state["availability"], "unavailable")

    def test_transient_requests_have_bounded_retries(self):
        opener = Mock(side_effect=URLError("offline")); sleeper=Mock()
        with self.assertRaises(URLError): scan.request(PROVIDER["endpoint"], SETTINGS, opener, sleeper)
        self.assertEqual(opener.call_count, SETTINGS["retries"]+1)
        self.assertEqual(sleeper.call_count, SETTINGS["retries"])

    def test_authentication_errors_are_not_retried(self):
        for code in (401, 403, 404):
            opener=Mock(side_effect=HTTPError(PROVIDER["endpoint"], code, "Denied", {}, None)); sleeper=Mock()
            with self.assertRaises(HTTPError): scan.request(PROVIDER["endpoint"], SETTINGS, opener, sleeper)
            self.assertEqual(opener.call_count, 1)
            sleeper.assert_not_called()

    def test_transient_failure_then_success(self):
        opener=Mock(side_effect=[TimeoutError(), io.BytesIO(b'{"ok":true}')])
        self.assertEqual(scan.request(PROVIDER["endpoint"], SETTINGS, opener, Mock()), b'{"ok":true}')

    def test_oversized_response_rejected(self):
        with self.assertRaises(scan.SchemaError): scan.request(PROVIDER["endpoint"], SETTINGS, lambda *a, **k: io.BytesIO(b'x'*(scan.MAX_BYTES+1)))


class NormalizationTests(unittest.TestCase):
    def test_akamai_explicit_no_impact_is_advisory_but_missing_impact_is_unrated(self):
        provider = next(p for p in SETTINGS["providers"] if p["id"] == "akamai")
        for impact, kind, severity in (("none", "advisory", "info"), (None, "incident", "unknown"), ("major", "incident", "major")):
            state = scan.collect_provider(provider, SETTINGS, None, NOW, fetcher(summary([raw_incident(impact=impact)], status={"indicator":"none"})))
            row = state["incidents"][0]
            self.assertEqual((row["kind"], row["severity"]), (kind, severity))
            self.assertEqual(state["health"], "advisory" if kind == "advisory" else "incident")

    def test_duplicates_merge_latest_update_and_earliest_start(self):
        first = scan.statuspage_incident(PROVIDER, raw_incident())
        latest = scan.statuspage_incident(PROVIDER, raw_incident(status="resolved", updated_at="2026-12-14T16:00:00Z", created_at="2026-12-14T13:00:00Z"))
        for rows in ([first,latest], [latest,first]):
            merged=scan.deduplicate(rows)
            self.assertEqual(len(merged), 1)
            self.assertEqual(merged[0]["status"], "resolved")
            self.assertEqual(merged[0]["started_at"], "2026-12-14T12:00:00Z")

    def test_same_source_id_on_different_providers_is_distinct(self):
        other = {**PROVIDER,"id":"other"}
        self.assertNotEqual(scan.statuspage_incident(PROVIDER,raw_incident())["id"],scan.statuspage_incident(other,raw_incident())["id"])

    def test_distinct_ids_with_identical_titles_are_not_collapsed(self):
        self.assertEqual(len(scan.deduplicate([scan.statuspage_incident(PROVIDER,raw_incident()),scan.statuspage_incident(PROVIDER,raw_incident(id="second"))])),2)

    def test_maintenance_is_separate_from_outage_severity(self):
        item=scan.statuspage_incident(PROVIDER,raw_incident(status="scheduled",scheduled_for="2026-12-15T00:00:00Z",impact="critical"))
        self.assertEqual((item["kind"],item["severity"],item["start_basis"]),("maintenance","info","scheduled"))

    def test_missing_severity_is_not_fabricated(self):
        self.assertEqual(scan.statuspage_incident(PROVIDER,raw_incident(impact=None))["severity"],"unknown")

    def test_latest_update_selected_by_time_not_array_order(self):
        item=scan.statuspage_incident(PROVIDER,raw_incident(incident_updates=[{"body":"old","created_at":"2026-12-14T12:00:00Z"},{"body":"new","created_at":"2026-12-14T14:00:00Z"}]))
        self.assertEqual(item["latest_update"],"new")

    def test_statuspage_monitoring_still_active_if_global_indicator_is_none(self):
        state=scan.collect_provider(PROVIDER,SETTINGS,None,NOW,fetcher(summary([raw_incident(status="monitoring")])))
        self.assertEqual(state["health"],"incident")

    def test_hashicorp_filter_excludes_unrelated_products(self):
        p=next(p for p in SETTINGS["providers"] if p["id"]=="terraform")
        obj=summary([raw_incident(name="Vault outage")],components=[{"name":"HCP API","status":"operational"}],status={"indicator":"critical"})
        state=scan.collect_provider(p,SETTINGS,None,NOW,fetcher(obj))
        self.assertEqual(state["health"],"operational")
        self.assertEqual(state["incidents"],[])

    def test_external_html_and_unsafe_links_are_sanitized(self):
        item=scan.statuspage_incident(PROVIDER,raw_incident(name="<img src=x onerror=alert(1)>API",shortlink="javascript:alert(1)",incident_updates=[{"body":"<script>bad()</script><p>Safe &amp; sound</p>"}]))
        self.assertEqual(item["title"],"API")
        self.assertEqual(item["latest_update"],"Safe & sound")
        self.assertEqual(item["url"],PROVIDER["url"])

    def test_timezone_normalization(self):
        self.assertEqual(scan.stamp("2026-12-14T09:00:00-08:00"),"2026-12-14T17:00:00Z")
        self.assertEqual(scan.stamp("Mon, 14 Dec 2026 09:00:00 PST"),"2026-12-14T17:00:00Z")
        self.assertIsNone(scan.stamp("not a date"))


class FeedTests(unittest.TestCase):
    def provider(self, adapter):
        return next(p for p in SETTINGS["providers"] if p["adapter"]==adapter)

    def test_empty_rss_never_implies_operational(self):
        self.assertEqual(scan.collect_rss(self.provider("azure_rss"),rss(""))[1],"no_reported_incidents")

    def test_html_or_entity_feed_rejected(self):
        for payload in (b'<html/>',b'<!DOCTYPE rss [<!ENTITY x "hi">]><rss/>'):
            with self.assertRaises(scan.SchemaError):scan.collect_rss(self.provider("rss"),payload)

    def test_missing_rss_date_rejected(self):
        with self.assertRaises(scan.SchemaError):scan.collect_rss(self.provider("rss"),rss(rss_item(when="")))

    def test_aws_repeated_stream_updates_deduplicated(self):
        body=rss(rss_item(guid="https://status.aws.amazon.com/#ec2-us-east-1_1",title="Service disruption: Test")+rss_item(guid="https://status.aws.amazon.com/#ec2-us-east-1_2",title="Service disruption: Test",when="Mon, 14 Dec 2026 13:00:00 GMT"))
        items,health,_,_=scan.collect_rss(self.provider("aws_rss"),body)
        self.assertEqual(len(items),1)
        self.assertEqual(items[0]["regions"],["us-east-1"])
        self.assertEqual(items[0]["services"],["ec2"])
        self.assertEqual(items[0]["updated_at"],"2026-12-14T13:00:00Z")

    def test_microsoft_service_state_is_read(self):
        items,health,_,_=scan.collect_rss(self.provider("microsoft_rss"),rss(rss_item(extra="<status>ServiceDegradation</status>")))
        self.assertEqual(health,"incident")
        self.assertEqual(items[0]["severity"],"unknown")

    def test_microsoft_available_banner_is_not_an_incident(self):
        items,health,_,_=scan.collect_rss(self.provider("microsoft_rss"),rss(rss_item(extra="<status>Available</status>")))
        self.assertEqual(items,[])
        self.assertEqual(health,"no_reported_incidents")

    def test_datadog_latest_label_wins_over_old_resolved_text(self):
        body=rss(rss_item(description="Dec 14, 12:00 UTC Investigating - renewed impact. Dec 13, 10:00 UTC Resolved - previous issue."))
        item=scan.collect_rss(self.provider("datadog_rss"),body)[0][0]
        self.assertTrue(item["active"])
        self.assertEqual(item["status"],"investigating")

    def test_fastly_update_guids_deduplicated_by_incident_url(self):
        body=rss(rss_item(guid="/1/1",description="Investigating")+rss_item(guid="/1/2",description="This incident is resolved.",when="Mon, 14 Dec 2026 13:00:00 GMT"))
        items=scan.collect_rss(self.provider("fastly_rss"),body)[0]
        self.assertEqual(len(items),1)
        self.assertFalse(items[0]["active"])

    def test_fastly_completed_maintenance_not_an_outage(self):
        item=scan.collect_rss(self.provider("fastly_rss"),rss(rss_item(title="Rome Maintenance",description="The scheduled maintenance has been completed.")))[0][0]
        self.assertEqual((item["status"],item["kind"],item["active"]),("completed","maintenance",False))

    def test_ambiguous_rss_is_not_confirmed_active_outage(self):
        item=scan.collect_rss(self.provider("rss"),rss(rss_item(description="The issue is not resolved.")))[0][0]
        self.assertEqual(item["status"],"unknown")

    def test_slack_notice_is_an_advisory(self):
        item=scan.slack_incident(self.provider("slack"),{"id":123,"title":"Planned update","type":"notice","status":"active","notes":[]})
        self.assertEqual(item["kind"],"advisory")

    def test_google_schema_must_contain_lifecycle(self):
        with self.assertRaises(scan.SchemaError):scan.collect_google(self.provider("google"),b'[{"id":"bad","begin":"2026-12-14T00:00:00Z"}]')

    def test_google_preserves_structured_geography(self):
        obj=[{"id":"g1","begin":"2026-12-14T12:00:00Z","end":None,"external_desc":"Test incident","severity":"medium","currently_affected_locations":[{"title":"London (europe-west2)"}]}]
        item=scan.collect_google(self.provider("google"),json.dumps(obj).encode())[0][0]
        self.assertEqual(item["regions"],["London (europe-west2)"])
        self.assertEqual(item["severity"],"major")

    def test_workspace_explicit_lifecycle_without_end(self):
        provider = next(p for p in SETTINGS['providers'] if p['id']=='google-workspace')
        for status, active in [('SERVICE_DISRUPTION',True), ('SERVICE_OUTAGE',True), ('AVAILABLE',False)]:
            row = {'id':'workspace-1','begin':'2026-12-14T12:00:00Z','most_recent_update':{'status':status,'text':'Update'},'external_desc':'Workspace incident','affected_products':[{'title':'Gmail'}],'uri':'incidents/workspace-1'}
            item = scan.collect_google(provider, json.dumps([row]))[0][0]
            self.assertEqual(item['active'], active)
            self.assertIsNone(item['ended_at'])
            self.assertEqual(item['services'], ['Gmail'])
            self.assertEqual(item['url'], 'https://www.google.com/appsstatus/dashboard/incidents/workspace-1')
            self.assertEqual(item['provider_id'], 'google-workspace')


class HistoryTests(unittest.TestCase):
    def test_suspected_reports_do_not_inflate_confirmed_summary(self):
        state=scan.collect_provider(PROVIDER,SETTINGS,None,NOW,fetcher(summary([raw_incident(impact="critical")])))
        state["incidents"][0]["confidence"]="suspected"
        out,history=scan.assemble(SETTINGS,[state],{},{},NOW)
        self.assertEqual(out["summary"]["critical"],0)
        self.assertEqual(history["snapshots"][0]["critical"],0)
        self.assertEqual(out["incidents"][0]["confidence"],"suspected")

    def test_next_scan_matches_offset_cron(self):
        self.assertEqual(scan.iso(scan.next_scan(NOW, SETTINGS)),"2026-12-14T17:07:00Z")
        self.assertEqual(scan.iso(scan.next_scan(NOW.replace(minute=52), SETTINGS)),"2026-12-14T18:07:00Z")

    def test_old_closed_events_expire_but_ongoing_events_survive(self):
        old=scan.statuspage_incident(PROVIDER,raw_incident(created_at="2026-10-01T00:00:00Z",updated_at="2026-10-01T00:00:00Z"))
        closed={**old,"id":"closed","active":False,"status":"resolved","ended_at":"2026-11-13T00:00:00Z"}
        boundary={**closed,"id":"boundary","ended_at":scan.iso(NOW-timedelta(days=30))}
        self.assertEqual({i["id"] for i in scan.retain([old,closed,boundary],NOW,30)},{old["id"],"boundary"})

    def test_ambiguous_old_events_expire(self):
        item=scan.incident(PROVIDER,"old","Old unverified item",started_at="2026-10-01T00:00:00Z",updated_at="2026-10-01T00:00:00Z")
        self.assertEqual(scan.retain([item],NOW,30),[])

    def test_disappearing_event_is_not_assumed_resolved(self):
        old=scan.statuspage_incident(PROVIDER,raw_incident())
        state=scan.collect_provider(PROVIDER,SETTINGS,None,NOW,fetcher(summary()))
        out,h=scan.assemble(SETTINGS,[state],{},{"incidents":[old]},NOW)
        self.assertEqual(h["incidents"][0]["status"],"no_longer_reported")
        self.assertIsNone(h["incidents"][0]["ended_at"])

    def test_repeated_scans_do_not_duplicate_incidents_or_same_timestamp(self):
        state=scan.collect_provider(PROVIDER,SETTINGS,None,NOW,fetcher(summary([raw_incident()])))
        out,h=scan.assemble(SETTINGS,[state],{},{},NOW)
        out,h=scan.assemble(SETTINGS,[state],out,h,NOW)
        self.assertEqual(len(h["incidents"]),1)
        self.assertEqual(len(h["snapshots"]),1)

    def test_snapshot_retention(self):
        state=scan.collect_provider(PROVIDER,SETTINGS,None,NOW,fetcher(summary()))
        _,h=scan.assemble(SETTINGS,[state],{},{"snapshots":[{"at":scan.iso(NOW-timedelta(days=31))}]},NOW)
        self.assertEqual(len(h["snapshots"]),1)

    def test_success_recovers_stale_incident(self):
        good=scan.collect_provider(PROVIDER,SETTINGS,None,NOW,fetcher(summary([raw_incident()])))
        old=copy.deepcopy(good);old["availability"]="stale";old["incidents"][0]["stale"]=True
        recovered=scan.collect_provider(PROVIDER,SETTINGS,old,NOW,fetcher(summary([raw_incident()])))
        self.assertEqual(recovered["availability"],"available")
        self.assertFalse(recovered["incidents"][0]["stale"])

    def test_atomic_storage_roundtrip_and_corrupt_state_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"data.json";scan.atomic_json(path,{"unicode":"✓"})
            self.assertEqual(scan.load_json(path,{}),{"unicode":"✓"})
            path.write_text("broken")
            with self.assertRaises(json.JSONDecodeError):scan.load_json(path,{})

    def test_registry_has_every_requested_provider(self):
        scan.validate_config(SETTINGS)
        self.assertEqual(len(SETTINGS["providers"]),25)
        self.assertTrue({'google-workspace','claude','stripe','digitalocean','akamai','twilio','salesforce','mongodb'} <= {p['id'] for p in SETTINGS['providers']})
        self.assertEqual(len(SETTINGS["external_sources"]),5)


if __name__ == "__main__":
    unittest.main()
