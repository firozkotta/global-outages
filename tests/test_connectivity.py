import copy
from datetime import timedelta
import json
import unittest
from unittest.mock import Mock

from scripts import connectivity as c
from tests.test_scan import NOW, SETTINGS

ATLAS = next(s for s in SETTINGS['connectivity_sources'] if s['adapter'] == 'atlas')
IODA = next(s for s in SETTINGS['connectivity_sources'] if s['adapter'] == 'ioda')


def result(measurement, offset=0, received=3, **changes):
    row = {'prb_id':28, 'msm_id':measurement['id'], 'type':'ping', 'af':4,
           'dst_addr':measurement['target_ip'], 'timestamp':int(NOW.timestamp())-offset,
           'sent':3, 'rcvd':received, 'avg':15.25 if received else -1,
           'from':'192.0.2.100', 'src_addr':'192.0.2.101'}
    return {**row, **changes}


def atlas_fetch(received=3, second=None, public=True, offsets=(0,240,480)):
    def fetch(url):
        if 'probes/?' in url:
            data = {'next':None, 'results':[{'id':28, 'country_code':'US', 'asn_v4':22773, 'is_public':public}]}
        else:
            measurement = next(m for m in ATLAS['measurements'] if f"/{m['id']}/" in url)
            replies = received if second is None or measurement == ATLAS['measurements'][0] else second
            data = [result(measurement, offset, replies) for offset in offsets]
        return json.dumps(data).encode()
    return fetch


def event(**changes):
    return {'entity':{'type':'country','code':'US','name':'United States'}, 'datasource':'bgp',
            'method':'median', 'score':10.5, 'from':int(NOW.timestamp())-3600, **changes}


def ioda_fetch(rows):
    return lambda url: json.dumps({'type':'outages.events','error':None,'data':rows}).encode()


class AtlasTests(unittest.TestCase):
    def test_live_list_and_documented_dict_deduplicate_same_sample(self):
        m = ATLAS['measurements'][0]
        row = result(m)
        for body in ([row, row], {'28':[row, row]}):
            rows = c.atlas_rows(json.dumps(body), m, ATLAS['probe_ids'])
            self.assertEqual(len(rows[28]), 1)
            target = c.atlas_target(rows[28], m, ATLAS, NOW)
            self.assertEqual(target['signal'], 'replies_observed')
            self.assertEqual(target['avg_rtt_ms'], 15.25)

    def test_wrong_target_probe_or_schema_rejected(self):
        m = ATLAS['measurements'][0]
        for body in ({'error':'bad'}, [result(m, dst_addr='192.0.2.1')], [result(m, prb_id=999999)], [result(m, type='dns')], [result(m, timestamp='wrong')]):
            with self.subTest(body=body), self.assertRaises(c.SchemaError):
                c.atlas_rows(json.dumps(body), m, ATLAS['probe_ids'])

    def test_only_repeated_failure_at_both_targets_is_suspected(self):
        states = c.collect_source(ATLAS, SETTINGS, None, NOW, atlas_fetch(0))
        row = states['observations'][0]
        self.assertEqual((row['signal'], row['confidence']), ('repeated_no_reply','suspected'))
        for fetch in (atlas_fetch(0, second=3), atlas_fetch(0, offsets=(0,)), atlas_fetch(0, offsets=(0,60,120))):
            row = c.collect_source(ATLAS, SETTINGS, None, NOW, fetch)['observations'][0]
            self.assertEqual(row['confidence'], 'measured')
            self.assertNotEqual(row['signal'], 'repeated_no_reply')

    def test_missing_and_private_probes_remain_missing(self):
        for public in (True, False):
            state = c.collect_source(ATLAS, SETTINGS, None, NOW, atlas_fetch(public=public))
            self.assertEqual(state['availability'], 'available')
            self.assertEqual(len(state['observations']), 18)
            self.assertEqual(sum(r['signal']=='missing' for r in state['observations']), 17 if public else 18)
            if not public:
                self.assertEqual(state['observations'][0]['targets'], [])

    def test_stale_and_future_measurements_do_not_establish_current_replies(self):
        for offsets in ((1800,2040,2280),(-600,-360,-120)):
            row = c.collect_source(ATLAS, SETTINGS, None, NOW, atlas_fetch(offsets=offsets))['observations'][0]
            self.assertEqual(row['signal'], 'stale')
            self.assertTrue(all(t['received'] is None for t in row['targets']))

    def test_measurement_error_is_missing_evidence_not_packet_loss(self):
        m = ATLAS['measurements'][0]
        rows = c.atlas_rows(json.dumps([result(m, received=0, error='network unavailable')]), m, ATLAS['probe_ids'])
        target = c.atlas_target(rows[28], m, ATLAS, NOW)
        self.assertEqual(target['signal'], 'missing')
        self.assertIsNone(target['received'])

    def test_no_raw_probe_addresses_published(self):
        state = c.collect_source(ATLAS, SETTINGS, None, NOW, atlas_fetch())
        text = json.dumps(state)
        for forbidden in ('192.0.2.100','192.0.2.101','src_addr','dst_addr'):
            self.assertNotIn(forbidden, text)

    def test_invalid_metadata_fails_source(self):
        fetch = Mock(return_value=b'{"next":"next-page","results":[]}')
        state = c.collect_source(ATLAS, SETTINGS, None, NOW, fetch)
        self.assertEqual(state['availability'], 'unavailable')
        self.assertEqual(state['observations'], [])


class IodaTests(unittest.TestCase):
    def test_real_schema_open_ended_and_unknown_start(self):
        rows = [event(), event(until=int(NOW.timestamp())-120), event(**{'from':None})]
        out = [c.ioda_event(row, IODA, NOW) for row in rows]
        self.assertEqual([r['signal'] for r in out], ['detected','ended','detected'])
        self.assertEqual(out[0]['id'], out[1]['id'])
        self.assertIsNone(out[2]['started_at'])
        self.assertTrue(all(r['confidence']=='suspected' for r in out))

    def test_deduplication_prefers_last_record_for_same_detector_event(self):
        state = c.collect_source(IODA, SETTINGS, None, NOW, ioda_fetch([event(),event(until=int(NOW.timestamp())-120)]))
        self.assertEqual(len(state['observations']), 1)
        self.assertEqual(state['observations'][0]['signal'], 'ended')

    def test_empty_results_are_not_operational(self):
        state = c.collect_source(IODA, SETTINGS, None, NOW, ioda_fetch([]))
        self.assertEqual(state['availability'], 'available')
        self.assertEqual(state['observations'], [])
        self.assertNotIn('health', state)

    def test_invalid_fields_fail_closed(self):
        for bad in (event(score=float('nan')), event(score=-1), event(entity={'type':'asn','code':'123','name':'ASN'}), event(until=int(NOW.timestamp())-7200), event(**{'from':int(NOW.timestamp())+1000})):
            with self.subTest(bad=bad):
                state = c.collect_source(IODA, SETTINGS, None, NOW, ioda_fetch([bad]))
                self.assertEqual(state['availability'], 'unavailable')
        for bad in ({'type':'outages.events','error':'timeout','data':[]},{'type':'other','data':[]},{'type':'outages.events','data':{}}):
            state = c.collect_source(IODA, SETTINGS, None, NOW, lambda url: json.dumps(bad))
            self.assertEqual(state['availability'], 'unavailable')

    def test_bounded_pagination_reports_incomplete_window(self):
        source = {**IODA, 'page_size':1, 'max_pages':2}
        calls = []
        def fetch(url):
            calls.append(url)
            return ioda_fetch([event(**{'from':int(NOW.timestamp())-len(calls)*3600})])(url)
        state = c.collect_source(source, SETTINGS, None, NOW, fetch)
        self.assertEqual(len(calls), 2)
        self.assertEqual(len(state['observations']), 2)
        self.assertIn('limit', state['warnings'][0])
        self.assertIn('format=ioda', calls[0])
        self.assertIn('entityType=country', calls[0])
        repeated = c.collect_source(source, SETTINGS, None, NOW, ioda_fetch([event()]))
        self.assertEqual(len(repeated['observations']), 1)
        self.assertIn('repeated', repeated['warnings'][0])


class EvidencePersistenceTests(unittest.TestCase):
    def test_failed_request_retains_last_success_without_current_claims(self):
        old = c.collect_source(ATLAS, SETTINGS, None, NOW, atlas_fetch(0))
        state = c.collect_source(ATLAS, SETTINGS, old, NOW+timedelta(minutes=15), Mock(side_effect=TimeoutError()))
        self.assertEqual(state['availability'], 'stale')
        self.assertEqual(state['last_success_at'], old['last_success_at'])
        self.assertEqual(state['observations'], old['observations'])
        self.assertIsNone(c.history_sample([state], NOW)['sources'][0]['attention'])
        state['observations'].clear()
        self.assertEqual(len(old['observations']), 18)

    def test_first_failure_is_unavailable(self):
        state = c.collect_source(IODA, SETTINGS, None, NOW, Mock(side_effect=TimeoutError()))
        self.assertEqual(state['availability'], 'unavailable')
        self.assertIsNone(state['last_success_at'])

    def test_30_day_retention_deduplicates_and_rejects_future_samples(self):
        old = [{'at':c.iso(NOW-timedelta(days=days)), 'sources':[]} for days in (31,30,1,1,-1)]
        old.append({'at':'invalid','sources':[]})
        retained = c.retain_history(old, [], NOW)
        self.assertEqual(len(retained), 3)
        self.assertEqual(retained[0]['at'], c.iso(NOW-timedelta(days=30)))
        self.assertEqual(retained, c.retain_history(retained, [], NOW))

    def test_registry_bounds_and_distinct_targets(self):
        c.validate_sources(SETTINGS['connectivity_sources'])
        for changes in ({'probe_ids':[28,28]}, {'versions':1}, {'evidence_max_age_minutes':500}, {'measurements':[ATLAS['measurements'][0]]*2}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                c.validate_sources([{**copy.deepcopy(ATLAS), **changes}])


if __name__ == '__main__':
    unittest.main()
