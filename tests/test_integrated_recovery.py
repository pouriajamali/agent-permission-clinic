import json
import multiprocessing
import subprocess
import sys
import unittest
from unittest.mock import patch
import test_integrated as acceptance
from clinic.integrated import Integrated, ROOT


def operator(root, operation, point):
    x=Integrated(root)
    if operation=='revoke':x.revoke(crash_at=point)
    else:x.cancel('taskA',crash_at=point)


class IntegratedRecoveryTests(unittest.TestCase):
    setUp = acceptance.IntegratedTests.setUp
    def test_revocation_across_actual_stops(self):
        for point in ('reserve-recorded','commit-recorded'):
            with self.subTest(point=point):
                root=self.root/point;x=Integrated.create(root)
                bundle=self.root/'bundle.json';bundle.write_text(json.dumps(dict(request=self.q,proof=self.p)))
                p=subprocess.run([sys.executable,str(ROOT/'tools/integration_worker.py'),str(root),str(bundle),point],capture_output=True,text=True,timeout=60)
                self.assertEqual(91,p.returncode,p.stderr)
                x.revoke();trace=x.trace('taskA')
                self.assertEqual(600,trace['local']['reserved'])
                self.assertEqual(trace,Integrated(root).trace('taskA'))
                for saved in trace['budget_receipts']:
                    self.assertEqual(saved['raw'],x.budget.inspect(saved['id'])['receipt'])
                for worker,fence in [('worker-A',1),('worker-A',2)]:
                    with patch.object(x.store,'execute',side_effect=AssertionError('tool boundary reached')):
                        result=x.recover('taskA',worker=worker,fence=fence)
                    self.assertEqual(0,result['downstream_calls'])
                    self.assertNotIn(result['decision'],('CONSUMED','REPLAY'))
                self.assertEqual([],x.store.snapshot()['effects'])
                for _ in range(2):x.cancel('taskA')
                expected=0 if point=='reserve-recorded' else 600
                self.assertEqual(expected,x.store.snapshot()['reserved'])
                self.assertEqual(expected,x.budget.status()['quota']['usedMinor'])
                self.assertEqual(0 if point=='reserve-recorded' else 1,x.budget.status()['reconciliation']['nativeEffects'])
                self.assertEqual('REVOKED_HOLD',trace['local']['events'][-1]['event'])

    def test_revoke_and_release_interrupted_then_retried(self):
        ctx=multiprocessing.get_context('spawn')
        for point in ('revoke-before-commit','revoke-after-commit','release-observed'):
            with self.subTest(point=point):
                root=self.root/point;x=Integrated.create(root)
                self.assertEqual('RESERVED',x.run(self.q,self.p,reserve_only=True)['decision'])
                if point=='release-observed':x.revoke()
                p=ctx.Process(target=operator,args=(str(root),'cancel' if point=='release-observed' else 'revoke',point))
                p.start();p.join(30)
                if p.is_alive():p.terminate();p.join();self.fail('worker timeout')
                self.assertEqual(91,p.exitcode)
                x=Integrated(root);x.revoke()
                for _ in range(2):self.assertEqual(0,x.recover('taskA')['downstream_calls'])
                if point=='release-observed':
                    self.assertEqual(600,x.store.snapshot()['reserved'])
                    self.assertEqual(0,x.budget.status()['quota']['usedMinor'])
                for _ in range(2):self.assertEqual('RELEASED',x.cancel('taskA')['status'])
                self.assertEqual(0,x.store.snapshot()['reserved'])
                self.assertEqual(0,x.budget.status()['quota']['usedMinor'])
                events=x.trace('taskA')['local']['events']
                self.assertEqual(1,sum(e['event']=='RELEASED' for e in events))
                self.assertEqual([],x.store.snapshot()['effects'])

    def test_unknown_release_keeps_hold_and_fence(self):
        self.x.run(self.q,self.p,reserve_only=True);self.x.revoke()
        for status in ('UNKNOWN','HOLD'):
            with patch.object(self.x.budget,'apply',return_value={'status':status}):
                self.assertEqual(status,self.x.cancel('taskA')['status'])
            self.assertEqual(600,self.x.trace('taskA')['local']['reserved'])
            self.assertEqual(0,self.x.recover('taskA')['downstream_calls'])
