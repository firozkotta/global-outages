import copy
from datetime import timedelta
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
from contextlib import redirect_stdout
from urllib.error import HTTPError

from scripts import alert_rules as rules
from scripts import alert_github as github
from scripts import notify
from scripts.scan import iso
from tests.test_scan import NOW

CONFIG = json.loads((Path(__file__).resolve().parents[1]/'config/notifications.json').read_text())


def incident(**changes):
    return {'id':'github:one','provider_id':'github','provider':'GitHub','kind':'incident',
            'confidence':'confirmed','status':'investigating','active':True,'severity':'critical',
            'title':'API unavailable','latest_update':'Investigating failures','stale':False,
            'url':'https://www.githubstatus.com/incidents/one','updated_at':iso(NOW),
            'started_at':iso(NOW-timedelta(minutes=10)),**changes}


def snapshot(items=None, now=NOW, **provider_changes):
    return {'schema_version':1,'generated_at':iso(now),
            'providers':[{'id':'github','name':'GitHub','availability':'available','last_success_at':iso(now),
                          'components':[],'url':'https://www.githubstatus.com/',**provider_changes}],
            'incidents':items if items is not None else [incident()], 'connectivity_sources':[]}


def evaluate(snap=None, old=None, now=NOW, config=None, **kw):
    return rules.evaluate(snap if snap is not None else snapshot(), old or rules.initial_state(), config or CONFIG, now, **kw)


class AlertRuleTests(unittest.TestCase):
    def test_major_critical_and_unrated_are_routed_without_invented_severity(self):
        for severity, expected in [('critical',1),('major',1),('unknown',1),('minor',0),('info',0)]:
            with self.subTest(severity=severity):
                out=evaluate(snapshot([incident(severity=severity)]))['outbox']
                self.assertEqual(len(out),expected)
                if out:self.assertEqual(out[0]['severity'],severity)

    def test_maintenance_suspected_and_unknown_lifecycle_are_not_confirmed_alerts(self):
        for changes in ({'kind':'maintenance'},{'confidence':'suspected'},{'status':'unknown'},{'stale':True}):
            self.assertEqual(evaluate(snapshot([incident(**changes)]))['outbox'],[])

    def test_repeat_scans_and_narrative_only_updates_are_deduplicated(self):
        state=evaluate()
        original=copy.deepcopy(state)
        again=evaluate(snapshot([incident(latest_update='New prose')],now=NOW+timedelta(minutes=15)),state,NOW+timedelta(minutes=15))
        self.assertEqual(again['outbox'],state['outbox'])
        self.assertEqual(state,original)

    def test_severity_upgrade_and_lifecycle_update_generate_events(self):
        state=evaluate(snapshot([incident(severity='minor')]))
        state=evaluate(old=state,now=NOW+timedelta(minutes=1))
        self.assertEqual([e['type'] for e in state['outbox']],['open'])
        state=evaluate(snapshot([incident(status='monitoring')]),state,NOW+timedelta(minutes=2))
        self.assertEqual([e['type'] for e in state['outbox']],['open','update'])

    def test_explicit_resolution_only_for_previously_alerted_incident(self):
        closed=snapshot([incident(active=False,status='resolved')])
        self.assertEqual(evaluate(closed)['outbox'],[])
        state=evaluate(closed,evaluate(),NOW+timedelta(minutes=1))
        self.assertEqual([e['type'] for e in state['outbox']],['open','recovery'])
        self.assertEqual(len(evaluate(closed,state,NOW+timedelta(minutes=2))['outbox']),2)

    def test_failed_source_and_stale_record_do_not_trigger_recovery(self):
        state=evaluate()
        for changes in ({'availability':'stale'},{}):
            closed=incident(active=False,status='resolved',stale=not changes)
            after=evaluate(snapshot([closed],**changes),state,NOW+timedelta(minutes=1))
            self.assertEqual([e['type'] for e in after['outbox']],['open'])

    def test_disappearance_and_withdrawal_are_not_recovery(self):
        state=evaluate()
        missing=evaluate(snapshot([]),state,NOW+timedelta(minutes=1))
        self.assertEqual(len(missing['outbox']),1)
        removed=evaluate(snapshot([incident(active=False,status='no_longer_reported')]),state,NOW+timedelta(minutes=1))
        self.assertEqual(removed['outbox'][-1]['type'],'withdrawn')
        self.assertIn('NOT been confirmed',removed['outbox'][-1]['detail'])

    def test_reopened_incident_gets_a_new_episode(self):
        state=evaluate(snapshot([incident(active=False,status='resolved')]),evaluate(),NOW+timedelta(minutes=1))
        state=evaluate(old=state,now=NOW+timedelta(minutes=2))
        self.assertEqual([e['type'] for e in state['outbox']],['open','recovery','open'])
        self.assertEqual(len({e['id'] for e in state['outbox']}),3)

    def test_component_only_outage_has_separate_label_and_explicit_recovery(self):
        major=[{'name':'API','status':'major_outage'}]
        state=evaluate(snapshot([],components=major))
        self.assertEqual(state['outbox'][0]['category'],'component')
        partial=evaluate(snapshot([],components=[{'name':'API','status':'partial_outage'}]),state,NOW+timedelta(minutes=1))
        self.assertEqual(len(partial['outbox']),1)
        healthy=evaluate(snapshot([],components=[{'name':'API','status':'operational'}]),partial,NOW+timedelta(minutes=2))
        self.assertEqual(healthy['outbox'][-1]['type'],'recovery')
        self.assertEqual(len(evaluate(snapshot(components=major))['outbox']),1)

    def test_source_failure_needs_distinct_scans_and_restoration_is_collection_only(self):
        bad=snapshot([],availability='unavailable',last_success_at=None,error='Unavailable')
        state=evaluate(bad)
        self.assertEqual(state['outbox'],[])
        state=evaluate(bad,state,NOW+timedelta(minutes=1))
        self.assertEqual(state['source_failures']['source:github']['count'],1)
        bad['generated_at']=iso(NOW+timedelta(minutes=15))
        state=evaluate(bad,state,NOW+timedelta(minutes=15))
        self.assertEqual(state['outbox'][0]['category'],'source')
        state=evaluate(snapshot([],now=NOW+timedelta(minutes=30)),state,NOW+timedelta(minutes=30))
        self.assertEqual(state['outbox'][-1]['type'],'recovery')
        self.assertIn('not a statement',state['outbox'][-1]['detail'])

    def test_overdue_scan_does_not_create_per_provider_failure_flood(self):
        state=evaluate(snapshot(),now=NOW+timedelta(minutes=50))
        self.assertEqual(len(state['outbox']),1)
        self.assertEqual(state['outbox'][0]['entity_key'],'monitor:scan')
        resumed=evaluate(snapshot([],now=NOW+timedelta(minutes=51)),state,NOW+timedelta(minutes=51))
        self.assertEqual(resumed['outbox'][-1]['type'],'recovery')

    def test_failed_snapshot_preserves_incident_and_never_recovers_it(self):
        state=rules.evaluate(None,evaluate(),CONFIG,NOW+timedelta(minutes=1),snapshot_error='HTTP failure')
        self.assertTrue(state['entities']['incident:github:one']['active'])
        self.assertEqual(state['outbox'][-1]['entity_key'],'monitor:publication')
        self.assertNotIn('recovery',[e['type'] for e in state['outbox']])

    def test_older_snapshot_is_rejected_and_future_time_fails_validation(self):
        older=snapshot(now=NOW-timedelta(minutes=5))
        state=evaluate(older,evaluate(),NOW+timedelta(minutes=1))
        self.assertEqual(state['last_snapshot_at'],iso(NOW))
        self.assertEqual(state['outbox'][-1]['entity_key'],'monitor:publication')
        with self.assertRaises(ValueError):evaluate(snapshot(now=NOW+timedelta(minutes=10)))

    def test_reminders_are_bounded_and_require_fresh_evidence(self):
        state=evaluate()
        for hours in (4,8,12):
            now=NOW+timedelta(hours=hours)
            state=evaluate(snapshot(now=now),state,now)
        self.assertEqual([e['type'] for e in state['outbox']],['open','reminder','reminder'])

    def test_provider_routing_does_not_disable_monitoring_health(self):
        state=evaluate(config={**CONFIG,'provider_ids':['stripe']})
        self.assertEqual(state['outbox'],[])
        overdue=evaluate(old=state,now=NOW+timedelta(minutes=50),config={**CONFIG,'provider_ids':['stripe']})
        self.assertEqual(overdue['outbox'][0]['category'],'monitor')

    def test_delivery_test_is_explicit_and_idempotent(self):
        state=rules.initial_state()
        for _ in range(2):rules.enqueue_test(state,'run-123',NOW,CONFIG['dashboard_url'])
        self.assertEqual(len(state['outbox']),1)
        self.assertEqual(state['outbox'][0]['type'],'test')
        self.assertIn('not an outage',state['outbox'][0]['title'])

    def test_retention_preserves_pending_events_and_active_entities(self):
        state=evaluate()
        state['deliveries']=[{'accepted_at':iso(NOW-timedelta(days=31))},{'accepted_at':iso(NOW-timedelta(days=30))}]
        state['entities']['old']={'active':False,'last_observed_at':iso(NOW-timedelta(days=31))}
        after=evaluate(old=state)
        self.assertEqual(len(after['deliveries']),1)
        self.assertNotIn('old',after['entities'])
        self.assertEqual(after['outbox'],state['outbox'])

    def test_invalid_configuration_and_state_fail_closed(self):
        for config in ({**CONFIG,'enabled':True,'channel':'unconfigured'},{**CONFIG,'max_events_per_delivery':100},{**CONFIG,'incident_severities':['made-up']}):
            with self.assertRaises(ValueError):rules.validate_config(config)
        with self.assertRaises(ValueError):rules.validate_state({'schema_version':1})

    def test_workflow_failure_recovers_only_after_a_newer_public_scan(self):
        state=evaluate(snapshot([]),workflow_failure='Deployment failed')
        self.assertEqual(state['outbox'][-1]['entity_key'],'monitor:workflow')
        same=evaluate(snapshot([]),state,NOW+timedelta(minutes=1))
        self.assertTrue(same['entities']['monitor:workflow']['active'])
        newer=evaluate(snapshot([],now=NOW+timedelta(minutes=15)),same,NOW+timedelta(minutes=15))
        self.assertFalse(newer['entities']['monitor:workflow']['active'])
        self.assertEqual(newer['outbox'][-1]['type'],'recovery')

    def test_independent_source_failure_is_collection_alert_not_country_outage(self):
        snap=snapshot([])
        snap['connectivity_sources']=[{'id':'ioda','name':'IODA','availability':'unavailable','last_success_at':None,'url':'https://ioda.inetintel.cc.gatech.edu/','observations':[]}]
        state=evaluate(snap)
        snap['generated_at']=iso(NOW+timedelta(minutes=15))
        state=evaluate(snap,state,NOW+timedelta(minutes=15))
        self.assertEqual(len(state['outbox']),1)
        self.assertEqual(state['outbox'][0]['category'],'source')

    def test_invalid_component_or_connectivity_schema_is_rejected(self):
        bad=snapshot([]);bad['connectivity_sources']='bad'
        with self.assertRaises(ValueError):rules.validate_snapshot(bad,NOW)
        with self.assertRaises(ValueError):rules.validate_snapshot(snapshot([],components=[{'name':'API'}]),NOW)

    def test_repeated_unavailable_snapshot_does_not_repeat_alert(self):
        first=rules.evaluate(None,rules.initial_state(),CONFIG,NOW,snapshot_error='unavailable')
        second=rules.evaluate(None,first,CONFIG,NOW+timedelta(minutes=15),snapshot_error='unavailable')
        self.assertEqual(first['outbox'],second['outbox'])


class OutboxTests(unittest.TestCase):
    def test_save_frozen_batch_before_send_and_receipt_before_removal(self):
        state=evaluate()
        checkpoints=[]
        persist=lambda:checkpoints.append(copy.deepcopy(state))
        client=Mock()
        client.ensure_inbox.return_value=1
        def send(number, events):
            self.assertEqual(checkpoints[-1]['inflight']['event_ids'],[e['id'] for e in events])
            self.assertEqual(len(state['outbox']),1)
            return {'id':'42','url':'https://github.com/firozkotta/global-outages/issues/1#issuecomment-42'}
        client.send.side_effect=send
        notify.deliver_pending(state,client,CONFIG,persist,NOW)
        self.assertEqual(state['outbox'],[])
        self.assertIsNone(state['inflight'])
        self.assertEqual(state['deliveries'][0]['receipt']['id'],'42')

    def test_failed_delivery_stays_queued_and_retry_batch_is_stable(self):
        state=evaluate()
        client=Mock();client.ensure_inbox.return_value=1;client.send.side_effect=github.DeliveryError('Temporarily unavailable')
        with self.assertRaises(github.DeliveryError):notify.deliver_pending(state,client,CONFIG,lambda:None,NOW)
        original=copy.deepcopy(state['inflight'])
        rules.enqueue_test(state,'later',NOW,CONFIG['dashboard_url'])
        self.assertEqual(len(state['outbox']),2)
        client.send.side_effect=None;client.send.return_value={'id':'42','url':'https://github.com/firozkotta/global-outages/issues/1#issuecomment-42'}
        notify.deliver_pending(state,client,{**CONFIG,'max_deliveries_per_run':1},lambda:None,NOW)
        self.assertEqual(state['deliveries'][0]['batch_id'],original['id'])
        self.assertEqual(len(state['outbox']),1)
        self.assertEqual(state['outbox'][0]['type'],'test')

    def test_checkpoint_failure_prevents_send(self):
        client=Mock();client.ensure_inbox.return_value=1
        with self.assertRaises(OSError):notify.deliver_pending(evaluate(),client,CONFIG,Mock(side_effect=OSError()),NOW)
        client.send.assert_not_called()

    def test_no_receipt_never_marks_delivered(self):
        state=evaluate();client=Mock();client.ensure_inbox.return_value=1;client.send.return_value={}
        with self.assertRaises(github.DeliveryError):notify.deliver_pending(state,client,CONFIG,lambda:None,NOW)
        self.assertEqual(len(state['outbox']),1)
        self.assertIsNone(state['last_delivery_at'])


class FakeGitHub:
    def __init__(self):
        self.issue=None;self.comments=[];self.posts=0;self.fail_after_comment=False;self.fail_after_issue=False

    def open(self, request, timeout):
        url=request.full_url.split('/repos/firozkotta/global-outages')[-1]
        method=request.get_method()
        payload=json.loads(request.data) if request.data else None
        if method=='GET' and url.startswith('/issues?'):
            result=[self.issue] if self.issue else []
        elif method=='POST' and url=='/issues':
            self.issue={**payload,'number':1,'html_url':'https://github.com/firozkotta/global-outages/issues/1','user':{'login':github.SENDER},'comments':0}
            if self.fail_after_issue:self.fail_after_issue=False;raise TimeoutError('Token must not leak')
            result=self.issue
        elif method=='GET' and url=='/issues/1':result={**self.issue,'comments':len(self.comments)}
        elif method=='GET' and '/issues/1/comments?' in url:result=self.comments
        elif method=='POST' and url=='/issues/1/comments':
            self.posts+=1
            result={**payload,'id':100+self.posts,'html_url':f'https://github.com/firozkotta/global-outages/issues/1#issuecomment-{100+self.posts}','user':{'login':github.SENDER}}
            self.comments.append(result)
            if self.fail_after_comment:self.fail_after_comment=False;raise TimeoutError('Token must not leak')
        elif method=='GET' and url.startswith('/issues/comments/'):
            result=next(row for row in self.comments if str(row['id'])==url.split('/')[-1])
        else:raise AssertionError((method,url))
        return io.BytesIO(json.dumps(result).encode())


class GitHubDeliveryTests(unittest.TestCase):
    def client(self, fake):return github.Client('test-secret-token',CONFIG,opener=fake.open,sleep=lambda _:None)

    def test_server_accepts_then_connection_drops_without_duplicate_post(self):
        fake=FakeGitHub();client=self.client(fake);state=evaluate()
        client.ensure_inbox(state,lambda:None)
        fake.fail_after_comment=True
        receipt=client.send(1,state['outbox'])
        self.assertEqual(fake.posts,1)
        self.assertTrue(receipt['reconciled'])
        self.assertEqual(client.send(1,state['outbox'])['id'],receipt['id'])
        self.assertEqual(fake.posts,1)

    def test_inbox_creation_is_reconciled_after_lost_response(self):
        fake=FakeGitHub();fake.fail_after_issue=True;state=evaluate()
        self.assertEqual(self.client(fake).ensure_inbox(state,lambda:None),1)
        self.assertEqual(state['channel_state']['issue_number'],1)

    def test_spoofed_receipt_from_other_user_is_not_accepted(self):
        fake=FakeGitHub();client=self.client(fake);state=evaluate();client.ensure_inbox(state,lambda:None)
        fake.comments.append({'id':99,'html_url':'https://github.com/example','body':github.render(state['outbox'],CONFIG),'user':{'login':'someone-else'}})
        receipt=client.send(1,state['outbox'])
        self.assertFalse(receipt['reconciled'])
        self.assertEqual(fake.posts,1)

    def test_auth_failure_is_not_retried_or_exposed_with_token(self):
        opener=Mock(side_effect=HTTPError('https://example.com/test-secret-token',401,'secret-token',{},None))
        client=github.Client('test-secret-token',CONFIG,opener=opener,sleep=Mock())
        with self.assertRaises(github.DeliveryError) as raised:client.read('/issues')
        self.assertNotIn('secret-token',str(raised.exception))
        self.assertEqual(opener.call_count,1)

    def test_rate_limit_honors_short_delay_and_defers_long_delay(self):
        client=github.Client('token',CONFIG,opener=Mock(),sleep=Mock())
        self.assertEqual(client.retry_delay(HTTPError('url',429,'limit',{'Retry-After':'7'},None),0),7)
        with self.assertRaises(github.DeliveryError) as raised:client.retry_delay(HTTPError('url',429,'limit',{'Retry-After':'600'},None),0)
        self.assertEqual(raised.exception.retry_after_seconds,600)

    def test_untrusted_source_cannot_inject_mentions_or_markdown(self):
        state=evaluate(snapshot([incident(title='@everyone [click](https://evil.example) <img src=x>',latest_update='@someone **urgent**')]))
        body=github.render(state['outbox'],CONFIG)
        self.assertNotIn('@everyone',body)
        self.assertNotIn('@someone',body)
        self.assertNotIn('<img',body)
        self.assertIn('@firozkotta',body)
        self.assertIn('outage-alert-batch:',body)

    def test_no_redirects_forward_authorization_to_other_hosts(self):
        self.assertIsNone(github.NoRedirect().redirect_request(None,None,302,'redirect',{},'https://evil.example'))


class NotificationCommandTests(unittest.TestCase):
    def test_preview_does_not_persist_or_send(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);feed=root/'snapshot.json';state=root/'state.json'
            feed.write_text(json.dumps(snapshot()))
            with patch('sys.argv',['notify','--snapshot',str(feed),'--state-file',str(state)]), patch.object(notify,'Client') as client, patch.object(notify,'Ledger') as ledger, redirect_stdout(io.StringIO()):
                self.assertEqual(notify.main(),0)
            self.assertFalse(state.exists());client.assert_not_called();ledger.assert_not_called()

    def test_long_retry_delay_is_persisted_and_next_run_does_not_send_early(self):
        with tempfile.TemporaryDirectory() as directory:
            state=Path(directory)/'state.json'
            ledger=Mock();client=Mock();client.ensure_inbox.return_value=1
            client.send.side_effect=github.DeliveryError('Rate limited; queued',retry_after_seconds=3600)
            with patch('sys.argv',['notify','--deliver','--state-file',str(state)]), patch.dict(os.environ,{'GITHUB_REPOSITORY':CONFIG['repository'],'GITHUB_TOKEN':'do-not-store-this-token','GITHUB_STEP_SUMMARY':''}), patch.object(notify,'Ledger',return_value=ledger), patch.object(notify,'Client',return_value=client) as constructor, patch.object(notify,'request',return_value=json.dumps(snapshot()).encode()), redirect_stdout(io.StringIO()):
                self.assertEqual(notify.main(),1)
                saved=json.loads(state.read_text())
                self.assertTrue(saved['outbox']);self.assertTrue(saved['retry_not_before'])
                self.assertNotIn('do-not-store-this-token',state.read_text())
                calls=constructor.call_count
                self.assertEqual(notify.main(),0)
                self.assertEqual(constructor.call_count,calls)


if __name__=='__main__':unittest.main()
