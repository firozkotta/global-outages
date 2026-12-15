import copy
from datetime import timedelta
import io
import json
import os
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlparse

from scripts import connectivity, radar
from scripts.scan import iso, date
from tests.test_scan import NOW, SETTINGS
from tests.test_alerts import snapshot, evaluate, CONFIG

SOURCE = next(s for s in SETTINGS['connectivity_sources'] if s['adapter']=='radar')


def event(**changes):
    return {'id':'123','eventType':'OUTAGE','startDate':iso(NOW-timedelta(hours=1)),
            'endDate':None,'locations':['US'],'asns':[64500],
            'asnsDetails':[{'asn':'64500','name':'Example network'}],
            'outage':{'outageType':'REGIONAL','outageCause':'POWER_OUTAGE'},
            'scope':'Example region','description':'Source description','linkedUrl':'https://example.com/report',**changes}


def body(rows):
    return json.dumps({'success':True,'errors':[],'result':{'annotations':rows}}).encode()


def collect(rows, previous=None, now=NOW):
    return connectivity.collect_source(SOURCE, SETTINGS, previous, now, lambda url:body(rows))


def alert_snapshot(source, now=NOW):
    snap=snapshot([],now=now);snap['connectivity_sources']=[source];return snap


class RadarParsingTests(unittest.TestCase):
    def test_documented_schema_preserves_scope_and_deduplicates(self):
        state=collect([event(),event()])
        self.assertEqual(state['availability'],'available')
        self.assertEqual(len(state['observations']),1)
        row=state['observations'][0]
        self.assertEqual((row['id'],row['locations'],row['asns'],row['networks']),('radar:123',['US'],[64500],['Example network']))
        self.assertEqual((row['confidence'],row['severity']),('radar_reported','unknown'))
        self.assertNotIn('health',state)

    def test_ended_maintenance_and_other_annotations_are_distinct(self):
        cases=[({},'radar_outage'),({'endDate':iso(NOW)},'radar_ended'),
               ({'outage':{'outageCause':'MAINTENANCE','outageType':'NETWORK'}},'radar_maintenance'),
               ({'eventType':'ANOMALY','outage':None},'radar_annotation')]
        for changes,expected in cases:
            self.assertEqual(radar.annotation(event(**changes),SOURCE,NOW)['signal'],expected)

    def test_platform_names_do_not_require_geography(self):
        platform=event(scope=None,locations=[],asns=[],asnsDetails=[],origins=['example-platform'],originsDetails=[{'origin':'example-platform','name':'Example platform'}])
        row=radar.annotation(platform,SOURCE,NOW)
        self.assertEqual(row['name'],'Example platform');self.assertEqual(row['services'],['Example platform'])
        self.assertEqual(row['locations'],[])
        without_origin={**platform,'origins':[],'originsDetails':[],'description':'Reported platform outage'}
        self.assertEqual(radar.annotation(without_origin,SOURCE,NOW)['name'],'Reported platform outage')
        network=event(scope=None,locations=[])
        self.assertEqual(radar.annotation(network,SOURCE,NOW)['name'],'Example network')

    def test_bad_lifecycle_and_schema_fail_closed(self):
        missing_end=event();del missing_end['endDate']
        cases=[event(id=None),event(locations=['invalid']),event(asns=['64500']),event(startDate='bad'),
               event(endDate='bad'),event(startDate=iso(NOW+timedelta(hours=1))),
               event(endDate=iso(NOW-timedelta(hours=2))),event(outage=[]),missing_end]
        for row in cases:
            with self.subTest(row=row):
                result=collect([row]);self.assertEqual(result['availability'],'unavailable');self.assertEqual(result['observations'],[])
        for payload in ({'success':False,'errors':[{'message':'secret-sentinel'}]}, {'success':True,'result':{}}, {'success':True,'errors':[{'message':'secret-sentinel'}],'result':{'annotations':[]}}):
            state=connectivity.collect_source(SOURCE,SETTINGS,None,NOW,lambda url:json.dumps(payload))
            self.assertEqual(state['availability'],'unavailable');self.assertNotIn('secret-sentinel',json.dumps(state))

    def test_content_is_plain_text_and_unsafe_url_removed(self):
        row=radar.annotation(event(scope='<b>Region</b><script>evil()</script>',description='<img onerror="evil()">text',linkedUrl='javascript:evil()'),SOURCE,NOW)
        self.assertEqual(row['name'],'Region');self.assertEqual(row['description'],'text');self.assertEqual(row['url'],SOURCE['url'])

    def test_bounded_offset_pagination_repeated_pages_and_conflicts(self):
        source={**SOURCE,'page_size':1,'max_pages':2};calls=[]
        def fetch(url):
            calls.append(parse_qs(urlparse(url).query));return body([event(id=str(len(calls)))])
        rows,warnings,details=radar.collect(source,fetch,NOW)
        self.assertEqual([c['offset'] for c in calls],[['0'],['1']]);self.assertEqual(len(rows),2)
        self.assertIn('limit',warnings[0]);self.assertFalse(details['complete_window'])
        self.assertEqual(calls[0]['dateStart'],[iso(NOW-timedelta(days=30))])
        repeated=radar.collect(source,lambda url:body([event()]),NOW)
        self.assertEqual(len(repeated[0]),1);self.assertIn('repeated',repeated[1][0])
        conflicting=Mock(side_effect=[body([event()]),body([event(endDate=iso(NOW))])])
        with self.assertRaises(radar.SchemaError):radar.collect(source,conflicting,NOW)

    def test_empty_success_and_missing_record_are_not_recovery(self):
        old=collect([event()]);state=collect([],old,NOW+timedelta(minutes=15))
        self.assertEqual(state['availability'],'available');self.assertTrue(state['observations'][0]['stale'])
        counts=connectivity.history_sample([state],NOW)['sources'][0]
        self.assertEqual((counts['attention'],counts['missing']),(0,1))
        self.assertEqual(collect([])['observations'],[])

    def test_failure_preserves_last_success_but_never_freshness(self):
        old=collect([event()])
        state=connectivity.collect_source(SOURCE,SETTINGS,old,NOW+timedelta(minutes=15),Mock(side_effect=TimeoutError('secret-sentinel')))
        self.assertEqual(state['availability'],'stale');self.assertEqual(state['last_success_at'],old['last_success_at'])
        self.assertEqual(state['observations'],old['observations']);self.assertNotIn('secret-sentinel',json.dumps(state))

    def test_30_day_retention_expires_missing_and_closed_old_records(self):
        old=collect([event()]);state=collect([],old,NOW+timedelta(days=31))
        self.assertEqual(state['observations'],[])
        expired=event(startDate=iso(NOW-timedelta(days=40)),endDate=iso(NOW-timedelta(days=31)))
        self.assertEqual(collect([expired])['observations'],[])
        ongoing=event(startDate=iso(NOW-timedelta(days=40)))
        self.assertEqual(len(collect([ongoing])['observations']),1)

    def test_missing_secret_and_destination_validation(self):
        with patch.dict(os.environ,{},clear=True):
            state=connectivity.collect_source(SOURCE,SETTINGS,None,NOW)
        self.assertEqual(state['availability'],'unavailable');self.assertIn('token is not configured',state['error'])
        for changes in ({'endpoint':'https://example.com/'},{'window_days':90},{'max_pages':100}):
            with self.assertRaises(ValueError):connectivity.validate_sources([{**SOURCE,**changes}])


class RadarTransportTests(unittest.TestCase):
    def fetch(self, opener, sleep=None):
        with patch.dict(os.environ,{radar.TOKEN_ENV:'secret-sentinel'}):
            return radar.authenticated_fetch(SETTINGS,opener=opener,sleep=sleep or Mock())

    def test_token_only_in_header_and_exact_host_no_redirect(self):
        opener=Mock(return_value=io.BytesIO(body([])));fetch=self.fetch(opener)
        url=radar.ENDPOINT+'?limit=1';fetch(url)
        req=opener.call_args.args[0]
        self.assertEqual(req.get_header('Authorization'),'Bearer secret-sentinel');self.assertNotIn('secret-sentinel',req.full_url)
        for bad in ('https://evil.example/?x=1',radar.ENDPOINT+'.evil?limit=1'):
            with self.assertRaises(radar.RadarError):fetch(bad)
        self.assertEqual(opener.call_count,1)
        self.assertIsNone(radar.NoRedirect().redirect_request(None,None,302,'redirect',{},'https://evil.example/'))

    def test_auth_errors_do_not_retry_or_expose_body(self):
        for code in (401,403,302):
            opener=Mock(side_effect=HTTPError(radar.ENDPOINT,code,'secret-sentinel',{},io.BytesIO(b'secret-sentinel')))
            with self.assertRaises(radar.RadarError) as err:self.fetch(opener)(radar.ENDPOINT+'?limit=1')
            self.assertEqual(opener.call_count,1);self.assertNotIn('secret-sentinel',str(err.exception))

    def test_transient_retry_is_bounded_and_errors_are_safe(self):
        sleep=Mock();opener=Mock(side_effect=[TimeoutError('secret-sentinel'),io.BytesIO(body([]))])
        self.assertEqual(self.fetch(opener,sleep)(radar.ENDPOINT+'?limit=1'),body([]));self.assertEqual(opener.call_count,2)
        bad=Mock(side_effect=URLError('secret-sentinel'))
        with self.assertRaises(radar.RadarError) as err:self.fetch(bad)(radar.ENDPOINT+'?limit=1')
        self.assertEqual(bad.call_count,SETTINGS['retries']+1);self.assertNotIn('secret-sentinel',str(err.exception))

    def test_long_backoff_is_saved_and_respected_across_scans(self):
        opener=Mock(side_effect=HTTPError(radar.ENDPOINT,429,'limited',{'Retry-After':'3600'},None))
        fetch=self.fetch(opener);now=radar.datetime.now(radar.UTC)
        state=connectivity.collect_source(SOURCE,SETTINGS,None,now,fetch)
        self.assertGreater(date(state['retry_not_before']),now);self.assertEqual(opener.call_count,1)
        skipped=Mock();again=connectivity.collect_source(SOURCE,SETTINGS,state,now+timedelta(minutes=15),skipped)
        skipped.assert_not_called();self.assertEqual(again['retry_not_before'],state['retry_not_before'])


class RadarAlertTests(unittest.TestCase):
    def test_new_report_dedup_and_explicit_end(self):
        state=evaluate(alert_snapshot(collect([event()])))
        self.assertEqual(state['outbox'][0]['category'],'radar');self.assertEqual(state['outbox'][0]['severity'],'unknown')
        same=evaluate(alert_snapshot(collect([event(description='Updated prose')])),state)
        self.assertEqual(same['outbox'],state['outbox'])
        ended=evaluate(alert_snapshot(collect([event(endDate=iso(NOW))])),same)
        self.assertEqual([e['type'] for e in ended['outbox']],['open','recovery'])
        self.assertIn('Radar supplied end time',ended['outbox'][-1]['detail'])

    def test_no_alert_for_history_maintenance_anomaly_or_unknown_scope(self):
        for row in (event(endDate=iso(NOW)),event(eventType='ANOMALY'),event(outage={'outageCause':'MAINTENANCE','outageType':'REGIONAL'}),event(outage=None)):
            self.assertEqual(evaluate(alert_snapshot(collect([row])))['outbox'],[])

    def test_failed_stale_or_absent_evidence_never_closes_alert(self):
        old=collect([event()]);state=evaluate(alert_snapshot(old))
        for source in ({**old,'availability':'stale'},collect([],old),collect([])):
            after=evaluate(alert_snapshot(source),state)
            self.assertEqual(after['outbox'],state['outbox']);self.assertTrue(after['entities']['intelligence:radar:123']['active'])

    def test_reclassification_withdraws_without_recovery(self):
        state=evaluate(alert_snapshot(collect([event()])))
        changed=evaluate(alert_snapshot(collect([event(eventType='ANOMALY')])),state)
        self.assertEqual(changed['outbox'][-1]['type'],'withdrawn')

    def test_routing_and_bounded_reminders(self):
        snap=alert_snapshot(collect([event()]))
        self.assertEqual(evaluate(snap,config={**CONFIG,'radar_outage_alerts':False})['outbox'],[])
        self.assertEqual(evaluate(snap,config={**CONFIG,'radar_outage_types':['NATIONWIDE']})['outbox'],[])
        state=evaluate(snap)
        for hours in (4,8,12):
            now=NOW+timedelta(hours=hours);state=evaluate(alert_snapshot(collect([event()],now=now),now),state,now)
        self.assertEqual([e['type'] for e in state['outbox']],['open','reminder','reminder'])

    def test_radar_label_attribution_and_malformed_evidence(self):
        from scripts.alert_github import render
        snap=alert_snapshot(collect([event()]))
        rendered=render(evaluate(snap)['outbox'],CONFIG)
        self.assertIn('RADAR-REPORTED',rendered);self.assertIn('CC BY-NC 4.0',rendered)
        snap['connectivity_sources'][0]['observations'][0]['severity']='critical'
        with self.assertRaises(ValueError):evaluate(snap)


if __name__=='__main__':unittest.main()
