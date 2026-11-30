import copy,json,subprocess,sys,tempfile,unittest,hashlib,sqlite3,gc
from pathlib import Path
from clinic.integrated import Integrated,fixture,ROOT,BudgetError

def request(identity='taskA',amount=600):
    return dict(request_id=identity,permission_id='permit-1',actor='agent-A',tool='synthetic-transfer',asset='LAB',unit='minor-scale2',destination='merchant-A',amount=amount)

class IntegratedTests(unittest.TestCase):
    def setUp(self):
        (ROOT/'.test-tmp').mkdir(exist_ok=True)
        self.tmp=tempfile.TemporaryDirectory(dir=ROOT/'.test-tmp');self.addCleanup(lambda:(gc.collect(),self.tmp.cleanup()))
        self.root=Path(self.tmp.name);self.x=Integrated.create(self.root/'session');self.q=request();self.p=fixture('taskA',600)

    def test_valid_replay_conflict_refund_and_bytes(self):
        y=self.x.run(self.q,self.p);self.assertEqual('CONSUMED',y['decision']);self.assertEqual('PASS',y['verification']['signature']['status'])
        self.assertEqual('REPLAY',Integrated(self.root/'session').run(self.q,self.p)['decision'])
        self.assertEqual('CONFLICT',self.x.run(dict(self.q,destination='elsewhere'),self.p)['decision'])
        self.assertEqual('REFUNDED',self.x.refund('taskA','refundA',600)['status'])
        self.assertEqual('REFUNDED',self.x.refund('taskA','refundA',600)['status'])
        self.assertEqual('REJECTED',self.x.refund('taskA','excessRefund',1)['status'])
        self.assertEqual(0,self.x.store.snapshot()['spent']);self.assertEqual(0,self.x.budget.status()['quota']['usedMinor'])
        q=request('taskB');p=fixture('taskB',600);self.assertEqual('CONSUMED',self.x.run(q,p)['decision'])
        with self.x.store.transaction() as db:
            for row in db.execute('SELECT id,raw,sha256 FROM budget_receipts'):
                self.assertEqual(row[2],hashlib.sha256(row[1].encode()).hexdigest())
                self.assertEqual(row[1],self.x.budget.inspect(row[0])['receipt'])

    def test_crypto_policy_and_unknown_fail_closed(self):
        negatives=[]
        for field,val in [('actor','other'),('tool','other'),('permission_id','other'),('asset','SYN'),('unit','credit'),('destination','other'),('amount',601)]:negatives.append((dict(self.q,**{field:val}),copy.deepcopy(self.p),1000))
        for name in ['tampered','untrusted','revoked','expired','binding','version','claim']:
            p=copy.deepcopy(self.p)
            if name=='tampered':p['token']=p['token'][:-5]+'AAAAA'
            if name=='untrusted':p['trustedKeys']=[]
            if name=='revoked':p['trustedKeys'][0]['revoked']=True
            if name=='expired':p['now']='2026-01-03T00:00:00.000Z'
            if name=='binding':p['expected']['requestId']='wrong'
            if name=='version':p['expected']['model']['version']='99'
            if name=='claim':p['claim']='quality'
            negatives.append((self.q,p,1000))
        negatives.append((self.q,self.p,2000))
        for q,p,now in negatives:
            with self.subTest(q=q,p=p.get('claim')):
                y=self.x.run(q,p,now=now);self.assertEqual(0,y['downstream_calls']);self.assertNotIn(y['decision'],('CONSUMED','REPLAY'))
        self.assertEqual([],self.x.store.snapshot()['effects']);self.assertEqual(0,self.x.budget.status()['reconciliation']['nativeEffects'])
        real=self.x.budget.apply
        for status in ['UNKNOWN','HOLD']:
            self.x.budget.apply=lambda raw,s=status: {'status':s}
            self.assertEqual(status,self.x.run(self.q,self.p)['decision'])
        self.x.budget.apply=real
        self.x.store.revoke();self.assertEqual(0,self.x.run(self.q,self.p)['downstream_calls'])
        self.assertEqual([],self.x.store.snapshot()['effects'])

    def test_actual_process_contention_and_recovery(self):
        bundles=[]
        for i in range(4):
            q=request('race'+str(i));p=fixture(q['request_id'],600);f=self.root/f'{i}.json';f.write_text(json.dumps(dict(request=q,proof=p)));bundles.append(f)
        workers=[subprocess.Popen([sys.executable,str(ROOT/'tools/integration_worker.py'),str(self.root/'session'),str(f)],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True) for f in bundles]
        results=[]
        for w in workers:
            out,err=w.communicate(timeout=60);self.assertEqual(0,w.returncode,err);results.append(json.loads(out))
        self.assertEqual(1,sum(r['decision']=='CONSUMED' for r in results));self.assertEqual(1,len(self.x.store.snapshot()['effects']))
        self.assertEqual(600,self.x.budget.status()['quota']['usedMinor'])
        duplicate=Integrated.create(self.root/'duplicates')
        f=self.root/'duplicate.json';f.write_text(json.dumps(dict(request=self.q,proof=self.p)))
        workers=[subprocess.Popen([sys.executable,str(ROOT/'tools/integration_worker.py'),str(self.root/'duplicates'),str(f)],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True) for _ in range(2)]
        for w in workers:
            out,err=w.communicate(timeout=60);self.assertEqual(0,w.returncode,err)
            self.assertIn(json.loads(out)['decision'],('CONSUMED','REPLAY','UNKNOWN'))
        self.assertIn(duplicate.recover('taskA')['decision'],('CONSUMED','REPLAY'))
        self.assertEqual(1,len(duplicate.store.snapshot()['effects']))
        self.assertEqual(1,duplicate.budget.status()['reconciliation']['nativeEffects'])
        for point in ['intent-saved','reserve-recorded','commit-recorded','consume-before-commit','consume-after-commit']:
            root=self.root/point;x=Integrated.create(root)
            f=self.root/'crash.json';f.write_text(json.dumps(dict(request=self.q,proof=self.p)))
            w=subprocess.run([sys.executable,str(ROOT/'tools/integration_worker.py'),str(root),str(f),point],capture_output=True,text=True,timeout=60)
            self.assertEqual(91,w.returncode,w.stderr)
            y=Integrated(root).recover('taskA');self.assertIn(y['decision'],('CONSUMED','REPLAY'))
            self.assertEqual(1,len(x.store.snapshot()['effects']));self.assertEqual(1,x.budget.status()['reconciliation']['nativeEffects'])

    def test_stale_worker_and_receipt_pins(self):
        for row in json.loads((ROOT/'vendor/pins.json').read_text()):self.assertEqual(row['sha256'],hashlib.sha256((ROOT/row['path']).read_bytes()).hexdigest())
        f=self.root/'stale.json';f.write_text(json.dumps(dict(request=self.q,proof=self.p)))
        w=subprocess.run([sys.executable,str(ROOT/'tools/integration_worker.py'),str(self.root/'session'),str(f),'reserve-recorded'],capture_output=True,text=True,timeout=60)
        self.assertEqual(91,w.returncode,w.stderr)
        self.x.store.take_over('taskA',worker='new')
        self.assertEqual('STALE_WORKER',self.x.run(self.q,self.p)['decision'])
        self.assertEqual(600,self.x.budget.status()['quota']['usedMinor'])
        self.assertEqual(0,self.x.budget.status()['reconciliation']['nativeEffects'])
        self.assertEqual('CONSUMED',self.x.run(self.q,self.p,worker='new',fence=2)['decision'])

    def test_release_and_refund_interruption(self):
        self.assertEqual('RESERVED',self.x.run(self.q,self.p,reserve_only=True)['decision'])
        self.assertEqual('RELEASED',self.x.cancel('taskA')['status'])
        self.assertEqual(0,self.x.store.snapshot()['reserved'])
        self.assertEqual(0,self.x.budget.status()['quota']['usedMinor'])
        self.assertEqual(0,self.x.recover('taskA')['downstream_calls'])
        q=request('refundTask');p=fixture('refundTask',600);self.assertEqual('CONSUMED',self.x.run(q,p)['decision'])
        f=self.root/'refund.json';f.write_text(json.dumps(dict(request=q,proof=p)))
        w=subprocess.run([sys.executable,str(ROOT/'tools/integration_worker.py'),str(self.root/'session'),str(f),'refund-observed'],capture_output=True,text=True,timeout=60)
        self.assertEqual(91,w.returncode,w.stderr)
        self.assertEqual(600,self.x.store.snapshot()['spent']);self.assertEqual(0,self.x.budget.status()['quota']['usedMinor'])
        self.assertEqual('REFUNDED',self.x.refund('refundTask','crashRefund',600)['status'])
        self.assertEqual(0,self.x.store.snapshot()['spent'])
