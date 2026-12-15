import copy
from datetime import datetime, timedelta
import json
from pathlib import Path
import unittest
from urllib.parse import parse_qs, urlparse

from scripts import alert_rules, salesforce, scan

SETTINGS = json.loads((Path(__file__).resolve().parents[1] / "config/providers.json").read_text())
PROVIDER = next(p for p in SETTINGS["providers"] if p["id"] == "salesforce")
NOW = datetime(2026, 12, 15, 2, tzinfo=scan.UTC)


def record(**changes):
    row = {"id":123, "status":"Active", "type":"Degradation", "serviceKeys":["Example Service"],
           "instanceKeys":["USA123"], "createdAt":"2026-12-14T01:00:00Z", "updatedAt":"2026-12-14T03:00:00Z",
           "IncidentImpacts":[{"startTime":"2026-12-14T00:00:00Z", "endTime":None, "type":"performanceDegradation", "severity":"minor"}],
           "IncidentEvents":[{"createdAt":"2026-12-14T02:00:00Z", "message":"Investigating <b>delays</b>.<script>bad()</script>"}],
           "timeline":[]}
    row.update(changes)
    return row


def maintenance(**changes):
    row = {"id":123, "name":"Example maintenance", "plannedStartTime":"2026-12-13T00:00:00Z",
           "plannedEndTime":"2026-12-13T01:00:00Z", "serviceKeys":["Example Service"], "instanceKeys":["USA123"],
           "message":{"eventStatus":"ongoing", "availability":"generallyAvailable"}}
    row.update(changes)
    return row


def fetcher(active=None, history=None, maint=None, history_error=False, maintenance_error=False):
    def fetch(url):
        if "/maintenances/" in url:
            if maintenance_error: raise TimeoutError()
            value = maint or []
        elif url.endswith("/active"):
            value = active or []
        else:
            if history_error: raise TimeoutError()
            value = history or []
        return json.dumps(value).encode()
    return fetch


class SalesforceTests(unittest.TestCase):
    def collect(self, **kwargs):
        return scan.collect_provider(PROVIDER, SETTINGS, None, NOW, fetcher(**kwargs))

    def test_explicit_severity_start_services_sanitization_and_links(self):
        row = salesforce.parse_incident(PROVIDER, record())
        self.assertEqual(row["severity"], "minor")
        self.assertEqual(row["started_at"], "2026-12-14T00:00:00Z")
        self.assertEqual(row["start_basis"], "source_start")
        self.assertEqual(row["services"], ["Example Service", "Instance USA123"])
        self.assertEqual(row["regions"], [])
        self.assertEqual(row["latest_update"], "Investigating delays .")
        self.assertEqual(row["url"], "https://status.salesforce.com/incidents/123")

    def test_current_impact_severity_excludes_ended_major_impact(self):
        raw = record()
        raw["IncidentImpacts"].append({**raw["IncidentImpacts"][0], "endTime":"2026-12-14T01:00:00Z", "severity":"major"})
        self.assertEqual(salesforce.parse_incident(PROVIDER, raw)["severity"], "minor")
        raw["IncidentImpacts"][1]["endTime"] = None
        self.assertEqual(salesforce.parse_incident(PROVIDER, raw)["severity"], "major")

    def test_missing_or_unrecognized_severity_stays_unknown(self):
        for value in (None, "severe"):
            raw = record(type="Disruption")
            raw["IncidentImpacts"][0]["severity"] = value
            self.assertEqual(salesforce.parse_incident(PROVIDER, raw)["severity"], "unknown")
        raw["IncidentImpacts"].append({**raw["IncidentImpacts"][0], "severity":"minor"})
        self.assertEqual(salesforce.parse_incident(PROVIDER, raw)["severity"], "unknown")

    def test_information_is_not_an_outage(self):
        raw = record(); raw["IncidentImpacts"][0]["severity"] = "info"
        row = salesforce.parse_incident(PROVIDER, raw)
        self.assertEqual(row["kind"], "advisory")
        self.assertEqual(self.collect(active=[raw])["health"], "advisory")

    def test_explicit_resolution_uses_actual_end(self):
        raw = record(status="Resolved")
        raw["IncidentImpacts"][0]["endTime"] = "2026-12-14T04:00:00Z"
        row = salesforce.parse_incident(PROVIDER, raw)
        self.assertFalse(row["active"])
        self.assertEqual(row["ended_at"], "2026-12-14T04:00:00Z")
        self.assertEqual(row["status"], "resolved")

    def test_missing_status_derives_only_from_impact_lifecycle(self):
        raw = record(); del raw["status"]
        self.assertTrue(salesforce.parse_incident(PROVIDER, raw)["active"])
        raw["IncidentImpacts"][0]["endTime"] = "2026-12-14T04:00:00Z"
        self.assertFalse(salesforce.parse_incident(PROVIDER, raw)["active"])
        raw["IncidentImpacts"] = []
        self.assertEqual(salesforce.parse_incident(PROVIDER, raw)["status"], "unknown")

    def test_malformed_current_data_cannot_produce_operational(self):
        for changes in ({"status":"New lifecycle"}, {"status":"Resolved"}, {"serviceKeys":"Example"},
                        {"id":None}, {"IncidentImpacts":[{"startTime":"bad", "type":"x"}]}, {"timeline":["bad"]}):
            with self.subTest(changes=changes):
                state = self.collect(active=[record(**changes)])
                self.assertEqual(state["availability"], "unavailable")
                self.assertEqual(state["health"], "unknown")

    def test_latest_timeline_and_event_order_does_not_depend_on_array_order(self):
        raw = record(timeline=[{"createdAt":"2026-12-14T04:00:00Z", "content":"Latest"},
                               {"createdAt":"2026-12-14T01:00:00Z", "content":"Older"}])
        self.assertEqual(salesforce.parse_incident(PROVIDER, raw)["latest_update"], "Latest")

    def test_empty_feeds_never_establish_operational(self):
        self.assertEqual(self.collect()["health"], "no_reported_incidents")
        self.assertEqual(self.collect()["availability"], "available")

    def test_history_failure_keeps_current_with_warning(self):
        state = self.collect(active=[record()], history_error=True)
        self.assertEqual(state["availability"], "available")
        self.assertEqual(len(state["incidents"]), 1)
        self.assertIn("History unavailable", state["warnings"][0])

    def test_current_or_maintenance_failure_preserves_last_success_as_stale(self):
        previous = self.collect(active=[record()])
        def fail(_): raise TimeoutError()
        for fetch in (fail, fetcher(maintenance_error=True)):
            state = scan.collect_provider(PROVIDER, SETTINGS, previous, NOW, fetch)
            self.assertEqual(state["availability"], "stale")
            self.assertTrue(state["incidents"][0]["stale"])
            self.assertEqual(state["last_success_at"], previous["last_success_at"])

    def test_active_and_history_duplicates_use_latest_update(self):
        older = record(updatedAt="2026-12-14T01:00:00Z", IncidentEvents=[])
        state = self.collect(active=[record()], history=[older, older])
        self.assertEqual(len(state["incidents"]), 1)
        self.assertEqual(state["incidents"][0]["updated_at"], "2026-12-14T03:00:00Z")

    def test_history_cannot_resurrect_absent_active_incident(self):
        state = self.collect(history=[record()])
        self.assertEqual(state["incidents"], [])
        self.assertEqual(state["health"], "no_reported_incidents")

    def test_history_query_window_and_page_bound(self):
        urls = []
        def fetch(url):
            urls.append(url)
            if "/incidents?" not in url: return b"[]"
            offset = int(parse_qs(urlparse(url).query)["offset"][0])
            return json.dumps([record(id=offset+i+1) for i in range(100)]).encode()
        _, _, _, warnings = salesforce.collect(PROVIDER, SETTINGS, fetch, NOW)
        queries = [parse_qs(urlparse(u).query) for u in urls if "/incidents?" in u]
        self.assertEqual([q["offset"] for q in queries], [["0"], ["100"], ["200"], ["300"]])
        self.assertEqual(queries[0]["startTime"], [scan.iso(NOW-timedelta(days=30))])
        self.assertIn("page limit", warnings[0])

    def test_repeated_history_pages_stop_with_warning(self):
        state = self.collect(history=[record(id=i+1) for i in range(100)])
        self.assertIn("repeated a page", state["warnings"][0])

    def test_overdue_maintenance_is_not_assumed_completed(self):
        row = salesforce.parse_maintenance(PROVIDER, maintenance())
        self.assertTrue(row["active"])
        self.assertEqual(row["status"], "in_progress")
        self.assertEqual(row["kind"], "maintenance")
        self.assertEqual(row["severity"], "info")
        self.assertEqual(row["start_basis"], "scheduled")
        self.assertIsNone(row["ended_at"])
        self.assertIsNone(row["updated_at"])
        self.assertNotEqual(row["id"], salesforce.parse_incident(PROVIDER, record())["id"])

    def test_scheduled_and_completed_maintenance_have_distinct_lifecycle(self):
        for event, status, active in (("confirmed","scheduled",True), ("completed","completed",False), ("canceled","no_longer_reported",False)):
            row = salesforce.parse_maintenance(PROVIDER, maintenance(message={"eventStatus":event}))
            self.assertEqual((row["status"], row["active"]), (status, active))
            self.assertIsNone(row["ended_at"])

    def test_retention_keeps_ongoing_and_expires_old_closed(self):
        old = record(updatedAt="2026-10-01T02:00:00Z", IncidentEvents=[])
        old["IncidentImpacts"][0]["startTime"] = "2026-10-01T00:00:00Z"
        closed = copy.deepcopy(old); closed.update(id=124, status="Resolved")
        closed["IncidentImpacts"][0]["endTime"] = "2026-10-01T01:00:00Z"
        state = self.collect(active=[old], history=[closed])
        result, _ = scan.assemble(SETTINGS, [state], {}, {}, NOW)
        self.assertEqual([i["source_id"] for i in result["incidents"]], ["123"])

    def test_new_providers_use_existing_notification_rules(self):
        config = json.loads((scan.ROOT / "config/notifications.json").read_text())
        for provider_id in ("akamai", "twilio", "salesforce", "mongodb"):
            p = next(p for p in SETTINGS["providers"] if p["id"] == provider_id)
            row = salesforce.parse_incident(p, record())
            row["severity"] = "major"
            state = {**p, "availability":"available", "last_success_at":scan.iso(NOW), "components":[], "warnings":[], "incidents":[row], "health":"incident"}
            snapshot, _ = scan.assemble(SETTINGS, [state], {}, {}, NOW)
            result = alert_rules.evaluate(snapshot, alert_rules.initial_state(), config, NOW)
            self.assertTrue(any(e["type"] == "open" and e["provider"] == p["name"] for e in result["outbox"]))


if __name__ == "__main__":
    unittest.main()
