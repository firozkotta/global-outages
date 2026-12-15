import copy
from datetime import datetime, timedelta
import io
import json
from pathlib import Path
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlparse

from scripts import nvd, scan, alert_rules, alert_github

SETTINGS = json.loads((scan.ROOT/'config/providers.json').read_text())
CONFIG = SETTINGS['nvd']
ALERT_CONFIG = json.loads((scan.ROOT/'config/notifications.json').read_text())
NOW = datetime(2026,12,15,3,tzinfo=scan.UTC)


def raw(**changes):
    row = {'id':'CVE-2026-12345','published':'2026-12-01T00:00:00','lastModified':'2026-12-14T12:00:00','vulnStatus':'Analyzed',
           'descriptions':[{'lang':'en','value':'A <b>test</b> vulnerability<script>bad()</script>.'}],
           'metrics':{'cvssMetricV31':[{'source':'nvd@nist.gov','type':'Primary','cvssData':{'baseScore':9.8,'baseSeverity':'CRITICAL','vectorString':'CVSS:3.1/AV:N','version':'3.1'}}]},
           'affected':[{'source':'vendor','affectedData':[{'vendor':'Example','product':'Server'}]}],
           'configurations':[{'nodes':[{'cpeMatch':[{'vulnerable':True,'criteria':'cpe:2.3:a:example:server:*:*:*:*:*:*:*:*','versionEndExcluding':'2.0'}]}]}],
           'references':[{'url':'javascript:bad()'},{'url':'https://example.com/advisory'}]}
    row.update(changes);return row


def response(rows, offset=0, total=None):
    return json.dumps({'startIndex':offset,'resultsPerPage':len(rows),'totalResults':len(rows) if total is None else total,'vulnerabilities':[{'cve':r} for r in rows]}).encode()


def fetcher(rows=None):
    return lambda url: response(rows or [])


def source(rows=None, now=NOW, previous=None):
    return nvd.collect(CONFIG,SETTINGS,previous,now,fetcher(rows))


def snapshot(nvd_source, now=NOW):
    p={'id':'example','name':'Example','url':'https://example.com','availability':'available','last_success_at':scan.iso(now),'components':[]}
    return {'schema_version':1,'generated_at':scan.iso(now),'providers':[p],'incidents':[],'security_sources':[nvd_source]}


def alerts(src, old=None, now=NOW):
    return alert_rules.evaluate(snapshot(src,now),old or alert_rules.initial_state(),ALERT_CONFIG,now)


class NvdTests(unittest.TestCase):
    def test_schema_sanitization_product_applicability_and_references(self):
        r=nvd.normalize(raw())
        self.assertEqual(r['id'],'CVE-2026-12345')
        self.assertNotIn('bad()',r['description'])
        self.assertEqual(r['references'],['https://example.com/advisory'])
        self.assertEqual(r['products'],['Example · Server'])
        self.assertIn('versionEndExcluding=2.0',r['applicability'][0])
        self.assertEqual(r['modified_at'],'2026-12-14T12:00:00Z')
        self.assertFalse(r['known_exploited'])

    def test_cvss_version_and_primary_preference_keep_other_assessments(self):
        r=raw();r['metrics']['cvssMetricV40']=[{'source':'cna','type':'Secondary','cvssData':{'baseScore':8,'baseSeverity':'HIGH'}},
                                           {'source':'primary','type':'Primary','cvssData':{'baseScore':7.5,'baseSeverity':'HIGH'}}]
        row=nvd.normalize(r)
        self.assertEqual(row['cvss']['version'],'4.0')
        self.assertEqual(row['cvss']['source'],'primary')
        self.assertEqual(row['severity'],'high')
        self.assertTrue(row['critical_reported'])
        self.assertEqual(len(row['assessments']),3)

    def test_missing_cvss_stays_unknown_and_kev_is_source_assertion(self):
        row=nvd.normalize(raw(metrics={},cisaExploitAdd='2026-12-14',cisaRequiredAction='Apply vendor updates'))
        self.assertIsNone(row['cvss']);self.assertEqual(row['severity'],'unknown')
        self.assertTrue(row['known_exploited']);self.assertFalse(row['critical_reported'])

    def test_invalid_identity_dates_metrics_and_kev_fail_closed(self):
        for changes in ({'id':'not-cve'},{'published':'broken'},{'cisaExploitAdd':'broken'},{'metrics':[]},{'descriptions':'html'}):
            with self.subTest(changes=changes):
                self.assertEqual(source([raw(**changes)])['availability'],'unavailable')
        r=raw();r['metrics']['cvssMetricV31'][0]['cvssData']['baseScore']=float('nan')
        self.assertEqual(source([r])['availability'],'unavailable')

    def test_duplicate_queries_merge_cve_by_latest_revision(self):
        count=0
        def fetch(url):
            nonlocal count
            count+=1
            return response([raw(lastModified=f'2026-12-14T1{count}:00:00')])
        s=nvd.collect(CONFIG,SETTINGS,None,NOW,fetch)
        self.assertEqual(len(s['records']),1)
        self.assertEqual(s['records'][0]['modified_at'],'2026-12-14T13:00:00Z')

    def test_thirty_day_window_rejects_old_and_rejected_records(self):
        s=source([raw(),raw(id='CVE-2026-11111',lastModified='2026-10-01T00:00:00'),raw(id='CVE-2026-22222',vulnStatus='Rejected')])
        self.assertEqual([r['id'] for r in s['records']],['CVE-2026-12345'])

    def test_cache_obeys_two_hour_cadence_without_refreshing_last_success(self):
        old=source([raw()]);fetch=Mock(side_effect=AssertionError('unexpected request'))
        s=nvd.collect(CONFIG,SETTINGS,old,NOW+timedelta(minutes=119),fetch)
        self.assertEqual(s['last_success_at'],old['last_success_at']);fetch.assert_not_called()
        fetch=Mock(return_value=response([]))
        nvd.collect(CONFIG,SETTINGS,old,NOW+timedelta(minutes=120),fetch)
        self.assertEqual(fetch.call_count,3)

    def test_changed_configuration_invalidates_cache(self):
        old=source([raw()]);fetch=Mock(return_value=response([]))
        nvd.collect({**CONFIG,'page_size':100},SETTINGS,old,NOW,fetch)
        self.assertEqual(fetch.call_count,3)

    def test_failure_retains_last_success_and_redacts_unexpected_errors(self):
        old=source([raw()]);fetch=Mock(side_effect=ValueError('secret-placeholder'))
        s=nvd.collect(CONFIG,SETTINGS,old,NOW+timedelta(hours=2),fetch)
        self.assertEqual(s['availability'],'stale');self.assertEqual(s['records'],old['records'])
        self.assertNotIn('secret-placeholder',json.dumps(s))
        self.assertEqual(s['last_success_at'],old['last_success_at'])

    def test_partial_collection_never_overwrites_success(self):
        old=source([raw()]);fetch=Mock(side_effect=[response([]),TimeoutError('secret')])
        s=nvd.collect(CONFIG,SETTINGS,old,NOW+timedelta(hours=2),fetch)
        self.assertEqual(s['availability'],'stale');self.assertEqual(len(s['records']),1)

    def test_pagination_and_window_parameters(self):
        urls=[]
        def fetch(url):
            q=parse_qs(urlparse(url).query,keep_blank_values=True);urls.append(q)
            offset=int(q['startIndex'][0]);return response([raw(id=f'CVE-2026-{10000+offset}')],offset,2)
        s=nvd.collect({**CONFIG,'page_size':1},SETTINGS,None,NOW,fetch)
        self.assertEqual(len(s['records']),2);self.assertEqual(len(urls),6)
        self.assertEqual(urls[0]['lastModStartDate'],[scan.iso(NOW-timedelta(days=30))])
        self.assertEqual(urls[1]['startIndex'],['1'])

    def test_page_limit_repeated_records_and_inconsistent_totals_fail_closed(self):
        cfg={**CONFIG,'page_size':1,'max_pages':1}
        self.assertEqual(nvd.collect(cfg,SETTINGS,None,NOW,lambda _:response([raw()],0,2))['availability'],'unavailable')
        for second in (response([raw()],1,2),response([raw(id='CVE-2026-11111')],1,3),response([],1,2)):
            fetch=Mock(side_effect=[response([raw()],0,2),second])
            self.assertEqual(nvd.collect(CONFIG,SETTINGS,None,NOW,fetch)['availability'],'unavailable')

    def test_empty_success_does_not_claim_operational(self):
        s=source();self.assertEqual(s['availability'],'available');self.assertEqual(s['records'],[])
        self.assertNotIn('health',s)

    def test_missing_key_and_destination_validation(self):
        with self.assertRaises(nvd.NvdError):nvd.authenticated_fetch(SETTINGS,token='')
        fetch=nvd.authenticated_fetch(SETTINGS,token='test-secret')
        for url in ('https://example.com/?token=x',nvd.ENDPOINT+'.evil?x=y'):
            with self.assertRaises(nvd.NvdError):fetch(url)

    def test_key_header_only_bounded_retry_and_request_spacing(self):
        opener=Mock(side_effect=[TimeoutError('test-secret'),io.BytesIO(b'{}'),io.BytesIO(b'{}')]);sleep=Mock()
        fetch=nvd.authenticated_fetch(SETTINGS,token='test-secret',opener=opener,sleep=sleep,monotonic=lambda:0)
        fetch(nvd.ENDPOINT+'?x=1');fetch(nvd.ENDPOINT+'?x=2')
        self.assertEqual(opener.call_count,3);self.assertEqual(sleep.call_count,2)
        for call in opener.call_args_list:
            req=call.args[0];self.assertEqual(req.get_header('Apikey'),'test-secret');self.assertNotIn('test-secret',req.full_url)

    def test_auth_failures_do_not_retry_or_expose_response(self):
        for code in (401,403,400,302):
            opener=Mock(side_effect=HTTPError(nvd.ENDPOINT,code,'test-secret',{},None))
            fetch=nvd.authenticated_fetch(SETTINGS,token='test-secret',opener=opener)
            with self.assertRaises(nvd.NvdError) as ctx:fetch(nvd.ENDPOINT+'?x=1')
            self.assertNotIn('test-secret',str(ctx.exception));self.assertEqual(opener.call_count,1)
        self.assertIsNone(nvd.NoRedirect().redirect_request(None,None,302,'',{},'https://example.com/'))

    def test_rate_limit_defers_and_size_is_bounded(self):
        opener=Mock(side_effect=HTTPError(nvd.ENDPOINT,429,'private',{'Retry-After':'3600'},None))
        fetch=nvd.authenticated_fetch(SETTINGS,token='test-secret',opener=opener)
        with self.assertRaises(nvd.NvdError) as ctx:fetch(nvd.ENDPOINT+'?x=1')
        self.assertIsNotNone(ctx.exception.retry_at);self.assertEqual(opener.call_count,1)
        fetch=nvd.authenticated_fetch(SETTINGS,token='test-secret',opener=Mock(return_value=io.BytesIO(b'x'*(8*1024*1024+1))))
        with self.assertRaises(nvd.NvdError):fetch(nvd.ENDPOINT+'?x=1')

    def test_first_import_is_notification_baseline_without_historical_flood(self):
        s=alerts(source([raw(cisaExploitAdd='2026-12-15')]))
        self.assertEqual(s['outbox'],[]);self.assertIn('nvd',s['security_baselines'])

    def test_new_kev_only_not_critical_only_and_deduplicated(self):
        baseline=alerts(source())
        later=NOW+timedelta(hours=2)
        src=source([raw(cisaExploitAdd='2026-12-15'),raw(id='CVE-2026-23456')],later)
        state=alerts(src,baseline,later)
        self.assertEqual(len(state['outbox']),1);self.assertEqual(state['outbox'][0]['category'],'security')
        self.assertEqual(state['outbox'][0]['title'],'CVE-2026-12345')
        self.assertEqual(len(alerts(src,state,later+timedelta(minutes=15))['outbox']),1)
        body=alert_github.render(state['outbox'],ALERT_CONFIG)
        self.assertIn('SECURITY · KNOWN EXPLOITED',body);self.assertIn('CVE publication time:',body)
        self.assertNotIn('NEW · CRITICAL',body)

    def test_old_kev_newly_modified_and_future_dates_do_not_alert(self):
        baseline=alerts(source());later=NOW+timedelta(hours=2)
        s=alerts(source([raw(cisaExploitAdd='2020-01-01'),raw(id='CVE-2026-23456',cisaExploitAdd='2027-01-01')],later),baseline,later)
        self.assertEqual(s['outbox'],[])

    def test_stale_and_unavailable_cannot_baseline_or_notify(self):
        for availability in ('stale','unavailable'):
            src=source([raw(cisaExploitAdd='2026-12-15')]);src['availability']=availability
            state=alerts(src)
            self.assertNotIn('nvd',state.get('security_baselines',{}));self.assertEqual(state['outbox'],[])

    def test_nvd_has_its_own_freshness_window(self):
        src=source([raw()]);later=NOW+timedelta(minutes=150)
        self.assertEqual(alerts(src,now=later)['outbox'],[])
        state=alerts(src,now=NOW+timedelta(minutes=181))
        state=alerts(src,state,NOW+timedelta(minutes=196))
        self.assertTrue(any(e['category']=='source' and e['provider']=='NIST NVD' for e in state['outbox']))

    def test_disappearance_does_not_imply_remediation_or_recovery(self):
        baseline=alerts(source());later=NOW+timedelta(hours=2)
        state=alerts(source([raw(cisaExploitAdd='2026-12-15')],later),baseline,later)
        state=alerts(source([],later+timedelta(hours=2)),state,later+timedelta(hours=2))
        self.assertEqual([e['type'] for e in state['outbox']],['open'])

    def test_old_post_baseline_kev_cannot_realert_after_dedup_retention(self):
        baseline=alerts(source());later=NOW+timedelta(days=60)
        r=raw(cisaExploitAdd='2026-12-16',lastModified=scan.iso(later))
        state=alerts(source([r],later),baseline,later)
        self.assertFalse(any(e['category']=='security' for e in state['outbox']))

    def test_invalid_configuration_rejected(self):
        for change in ({'refresh_minutes':15},{'max_pages':5},{'window_days':90},{'page_size':1000}):
            with self.assertRaises(ValueError):nvd.validate_config({**CONFIG,**change})


if __name__=='__main__':unittest.main()
